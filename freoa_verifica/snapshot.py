"""Exportação e instalação de snapshots de corpus público."""

from __future__ import annotations

import gzip
import hashlib
import importlib
import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from uuid import uuid4
import tarfile
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from freoa_verifica import acervo, derivados
from freoa_verifica.ids import new_ulid
from freoa_verifica.trava import HomeEmUso
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.store import blobs, repo
from freoa_verifica.store.db import connect, data_home

# Autenticidade do snapshot: confiança no canal autenticado (release GitHub do
# autor rickfreoa/freoa-verifica) + attestation do GitHub Actions
# (`gh attestation verify`). Não é assinatura criptográfica própria do pacote.
AUTHENTICITY_NOTE = (
    "Checksums demonstram integridade. `vinculado: true` significa que o sha256 do snapshot "
    "consta da lista embutida no pacote; a origem do pacote se prova pela attestation do wheel "
    "(`gh attestation verify`), conferida pelo instalador quando o GitHub CLI existe. "
    "Não há assinatura própria do snapshot."
)


GITHUB_HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "api.github.com", "release-assets.githubusercontent.com"})
GITHUB_PREFIXES = {
    "github.com": ("/rickfreoa/freoa-verifica/", "/repos/rickfreoa/freoa-verifica/"),
    "api.github.com": ("/repos/rickfreoa/freoa-verifica/",),
}
GITHUB_MIMES = frozenset(
    {
        "application/octet-stream",
        "application/gzip",
        "application/zstd",
        "application/json",
        "application/zip",
        "text/plain",
        "text/html",
        "application/vnd.github+json",
    }
)

BLOB_SIZE_LIMIT = int(1.5 * 1024 * 1024 * 1024)  # 1,5 GB

SNAPSHOT_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "source": (
        "id", "authority", "profile", "hosts_json", "reuse_policy",
        "policy_version", "created_at",
    ),
    "work": (
        "id", "jurisdiction", "authority", "kind", "number", "year",
        "label", "created_at",
    ),
    "alias": (
        "id", "work_id", "scheme", "value", "origin",
        "resolution_status", "created_at",
    ),
    "edition": ("id", "work_id", "kind", "publication_date", "created_at"),
    "capture": (
        "id", "source_id", "edition_id", "url", "final_url", "fetched_at",
        "status", "headers_json", "redirects_json", "sha256", "mime",
        "size", "outcome",
        # FIX18/F-22 (0064): a releitura reproduz a interpretação original; snapshot anterior à 014 não as tem.
        "content_type", "codificacao", "origem_da_codificacao",
        "modalidade_acesso", "assistida_json",
    ),
    "extract": (
        "id", "capture_id", "parser_version", "text_sha256", "quality",
        "created_at",
    ),
    "provision": ("id", "work_id", "scope", "path", "parent_id"),
    "redaction": ("id", "provision_id", "text", "text_sha256", "created_at"),
    "occurrence": (
        "id", "redaction_id", "extract_id", "anchor_json", "editorial_json",
    ),
    "event": (
        "id", "kind", "provision_id", "redaction_id", "source_work_id",
        "publication_date", "effective_date", "effects_date", "scope_json",
        "rule", "evidence_occurrence_id", "state", "created_at",
    ),
    "relation": (
        "id", "from_edition", "to_edition", "kind", "evidence_occurrence_id",
    ),
    "proceeding": (
        "id", "court", "number", "cnj_number", "uf", "class", "created_at",
    ),
    "decision": (
        "id", "proceeding_id", "court", "class", "number", "uf", "organ",
        "rapporteur", "judgment_date", "publication_date", "kind",
        "official_id", "identity_status", "authority_attrs_json",
        "authority_label", "created_at", "nivel_prova",
    ),
    "decision_document": (
        "id", "decision_id", "capture_id", "extract_id", "kind", "text",
        "sha256", "created_at", "nivel_prova",
    ),
    "theme": ("id", "court", "number", "title", "thesis", "created_at"),
    "parsed_document": (
        "capture_id", "profile", "parser_version", "quarantined",
        "issues_json", "ambiguous_paths_json", "editorial_json",
        "model_json", "work_id", "work_date", "amending_texts_json", "events_json",
        "candidato_ao_vivo",
        # FIX19/F-24 (0065): decisão da releitura de captura cujo recibo não a tem; snapshot anterior à 015 não a tem.
        "interpretacao_codificacao", "interpretacao_origem",
        # FIX19b (0065, emenda): hashes da conferência da releitura pelo padrão da fonte; ausente antes da 016.
        "interpretacao_conferencia",
    ),
    "work_year_issue": ("work_id", "reason", "capture_id"),
    "work_status": (
        "work_id", "situacao", "texto_oficial", "ato_revogador", "data_efeito",
        "captura_id", "sha256", "lido_em",
    ),
}

# Tabelas/colunas excluídas do snapshot público
EXCLUIDAS = frozenset({"run", "sync_state", "schema_version"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _cobertura(conn: sqlite3.Connection) -> dict[str, Any]:
    from freoa_verifica.assistida.indicacao import cobertura

    out: dict[str, Any] = {}
    rows = conn.execute(
        "SELECT source_id, MIN(fetched_at), MAX(fetched_at), COUNT(*) "
        "FROM capture GROUP BY source_id"
    ).fetchall()
    for sid, mn, mx, n in rows:
        out[sid] = {
            "capturas": n,
            "acesso": cobertura(conn, sid),
            "fetched_at_min": mn,
            "fetched_at_max": mx,
        }
    return out


_em_api = importlib.import_module("freoa_verifica.store.migrations.022_caminho_vetado")._em_api


def _parser_versions(conn: sqlite3.Connection) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT capture_id, parser_version FROM parsed_document"
        ).fetchall()
        for cid, pv in rows:
            out[str(cid)] = str(pv)
    except sqlite3.Error:
        pass
    try:
        rows = conn.execute(
            "SELECT capture_id, parser_version FROM extract"
        ).fetchall()
        for cid, pv in rows:
            out.setdefault(str(cid), str(pv))
    except sqlite3.Error:
        pass
    filtrado = _sem_recibo_vetado(conn, out)
    return {} if filtrado is None else filtrado


def _ref_vetada(url, final_url) -> bool:
    return bool(_em_api(url) or _em_api(final_url))


def _sem_recibo_vetado(conn: sqlite3.Connection, mapa: dict[str, str]) -> dict[str, str] | None:
    """0106: o manifesto (saída pública) não expõe o ID de recibo em `/api/` do portal (regra `_em_api` da migração 022, URL
    inicial ou final, calculada sobre o próprio banco; o recibo segue retido no pacote). Falha fechada: se não for possível
    decidir, devolve `None` (o chamador omite o mapa inteiro)."""
    try:
        vetados = {str(r[0]) for r in conn.execute("SELECT id, url, final_url FROM capture").fetchall()
                   if _em_api(r[1]) or _em_api(r[2])}
    except sqlite3.Error:
        return None
    return {k: v for k, v in mapa.items() if k not in vetados}


def _compress(src: Path, dest_stem: Path) -> Path:
    """Compacta com zstandard se disponível, senão gzip. Retorna caminho final."""
    try:
        import zstandard as zstd  # type: ignore

        out = Path(str(dest_stem) + ".zst")
        cctx = zstd.ZstdCompressor(level=3)
        with src.open("rb") as fin, out.open("wb") as fout:
            cctx.copy_stream(fin, fout)
        return out
    except ImportError:
        out = Path(str(dest_stem) + ".gz")
        with src.open("rb") as fin, gzip.open(out, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        return out


def _decompress_to(src: Path, dest: Path) -> None:
    name = src.name.lower()
    if name.endswith(".zst"):
        import zstandard as zstd  # type: ignore

        dctx = zstd.ZstdDecompressor()
        with src.open("rb") as fin, dest.open("wb") as fout:
            dctx.copy_stream(fin, fout)
    elif name.endswith(".gz"):
        with gzip.open(src, "rb") as fin, dest.open("wb") as fout:
            shutil.copyfileobj(fin, fout)
    else:
        shutil.copy2(src, dest)


def _restore_stj_ementas(conn: sqlite3.Connection, home: Path) -> None:
    """Recupera ementas antigas substituídas pelo dispositivo na extração."""
    from freoa_verifica.texto_resposta import texto_da_resposta

    captures = conn.execute("""
        SELECT DISTINCT c.id, c.sha256, c.mime, c.headers_json, c.content_type FROM capture c
        JOIN decision_document dd ON dd.capture_id=c.id
        JOIN decision d ON d.id=dd.decision_id
        WHERE d.court='STJ' AND c.source_id='stj' AND c.mime LIKE '%json%'
    """).fetchall()
    for cap in captures:
        try:
            raw = blobs.get_blob(cap["sha256"], home=home)
        except FileNotFoundError:
            # Snapshots declaradamente sem blobs conservam somente as extrações.
            continue
        # Interpretação única pelo recibo (F-22, 0064): Content-Type persistido, o do recibo legado ou o MIME gravado.
        ctype = cap["content_type"] or json.loads(cap["headers_json"] or "{}").get("content-type") or cap["mime"]
        data = json.loads(texto_da_resposta(raw, ctype))
        records = data if isinstance(data, list) else [data]
        by_key = {}
        for item in records:
            if not isinstance(item, dict):
                raise ValueError("stj_recurso_invalido")
            key = str(item.get("id") or item.get("numeroDocumento") or "")
            if key in by_key:
                raise ValueError("stj_identidade_ambigua")
            by_key[key] = item
        rows = conn.execute("""
            SELECT DISTINCT d.id, d.official_id FROM decision d
            JOIN decision_document dd ON dd.decision_id=d.id
            WHERE dd.capture_id=? AND d.court='STJ'
        """, (cap["id"],)).fetchall()
        for decision in rows:
            item = by_key.get(decision["official_id"])
            if item is None:
                raise ValueError("stj_documento_ausente_no_recurso")
            text = item.get("ementa")
            if not text:
                continue
            if not isinstance(text, str):
                raise ValueError("stj_ementa_invalida")
            if conn.execute("""
                SELECT 1 FROM decision_document
                WHERE decision_id=? AND capture_id=? AND kind='ementa' AND text=?
            """, (decision["id"], cap["id"], text)).fetchone():
                continue
            conn.execute("""
                INSERT INTO decision_document
                    (id, decision_id, capture_id, kind, text, sha256, nivel_prova)
                VALUES (?,?,?,'ementa',?,?,'ementa_capturada')
            """, (new_ulid(), decision["id"], cap["id"], text,
                  hashlib.sha256(text.encode("utf-8")).hexdigest()))


def _staging_root(home: Path | None = None, staging_dir: str | Path | None = None) -> Path:
    configured = staging_dir or os.environ.get("FV_STAGING_DIR")
    root = Path(configured).expanduser().resolve() if configured else (home or data_home()) / "staging"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _new_staging(*, prefix: str, home: Path | None = None, staging_dir: str | Path | None = None) -> Path:
    root = _staging_root(home, staging_dir)
    # Herda as permissoes do diretorio configurado, inclusive no Windows.
    directory = root / (prefix + uuid4().hex)
    directory.mkdir()
    return directory


@contextmanager
def _temporary_staging(**kwargs):
    directory = _new_staging(**kwargs)
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def serializar_manifesto(manifest: dict) -> bytes:
    """Bytes canônicos já usados pelo exportador, inclusive no Windows."""
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")


def serializar_lacres(manifest_bytes: bytes, file_hashes: dict) -> tuple[bytes, bytes]:
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    sums = {**file_hashes, "MANIFEST.json": digest}
    sums_lines = [f"{h}  {name}" for name, h in sorted(sums.items())]
    return (digest + "\n").encode("ascii"), ("\n".join(sums_lines) + "\n").encode("utf-8")


def canonizar_banco_recorte(path: Path) -> None:
    """Canoniza apenas o arquivo fabricado, fechado e sem WAL (0146, R6.2)."""
    from freoa_verifica import snapshot_recorte

    if Path(str(path) + "-wal").exists():
        raise ValueError("forma_canonica:wal")
    snapshot_recorte.limpar_espaco_livre(path)
    with path.open("r+b") as stream:
        for offset, value in ((24, 1), (92, 1), (40, 1), (96, 0)):
            stream.seek(offset)
            stream.write(value.to_bytes(4, "big"))
    conn = snapshot_recorte.abrir(path)
    try:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("forma_canonica:integrity_check")
    finally:
        conn.close()


def construir_banco_recorte(conn, path: Path, filtros) -> dict[str, list[str]]:
    """Única regravação lógica do recorte; nunca copia registros SQLite crus."""
    out_conn = connect(path)
    inventario = {}
    try:
        derivados.definir(out_conn, derivados.versao(conn))
        # Só chaves admitidas pela referência; ausência de derived_version é legada.
        keys = [r[0] for r in out_conn.execute("SELECT key FROM meta ORDER BY key")]
        for key in keys:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            if row is not None:
                out_conn.execute("UPDATE meta SET value=? WHERE key=?", (row[0], key))
        for version, applied in conn.execute("SELECT version,applied_at FROM schema_version ORDER BY version"):
            if not isinstance(applied, str) or not re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", applied):
                raise ValueError("esquema:schema_version")
            out_conn.execute("UPDATE schema_version SET applied_at=? WHERE version=?", (applied, version))
        out_conn.commit()
        for table in SNAPSHOT_TABLE_COLUMNS:
            out_conn.execute(f"DELETE FROM {table}")  # noqa: S608 (inventário fechado)
        out_conn.commit()
        # A ordem por PK pode anteceder pais de provision; todas as FKs são
        # verificadas no commit, depois de copiar o fechamento inteiro.
        out_conn.execute("PRAGMA defer_foreign_keys=ON")
        for table, wanted in SNAPSHOT_TABLE_COLUMNS.items():
            if table not in filtros:
                continue
            info = conn.execute(f"PRAGMA table_info({table})").fetchall()
            existing = {r[1] for r in info}
            cols = [c for c in wanted if c in existing]
            inventario[table] = cols
            if not cols:
                continue
            keys = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
            order = ", ".join(keys) if keys else "rowid"
            columns = ", ".join(cols)
            rows = conn.execute(f"SELECT {columns} FROM {table} WHERE {filtros[table]} ORDER BY {order}")  # noqa: S608 (inventário fechado)
            out_conn.executemany(
                f"INSERT INTO {table}({columns}) VALUES ({','.join('?' for _ in cols)})",  # noqa: S608 (inventário fechado)
                [tuple(row) for row in rows])
        # Mesma proteção da main; não há recibos STJ no recorte de legislação.
        importlib.import_module("freoa_verifica.store.migrations.022_caminho_vetado").marcar_recibos(out_conn)
        rows = out_conn.execute(
            "SELECT r.text, COALESCE(w.label,w.number), p.path FROM redaction r "
            "JOIN provision p ON p.id=r.provision_id JOIN work w ON w.id=p.work_id ORDER BY r.id").fetchall()
        out_conn.executemany("INSERT INTO fts_redaction(text,work_label,path) VALUES (?,?,?)",
                             [tuple(row) for row in rows])
        out_conn.commit()
        out_conn.execute("VACUUM")
    finally:
        out_conn.close()
    canonizar_banco_recorte(path)
    return inventario


def export_snapshot(
    conn: sqlite3.Connection,
    home: Path,
    destino: str | Path,
    *,
    recorte: str = "completo",
    atribuicoes: dict[str, str] | None = None,
    staging_dir: str | Path | None = None,
) -> dict[str, Any]:
    from freoa_verifica import snapshot_recorte

    if recorte not in ("completo", "legislacao"):
        return {"status": "erro", "motivo": "recorte_invalido"}
    filtros = None
    if recorte == "legislacao":
        try:
            filtros = snapshot_recorte.filtros(conn)
        except ValueError as exc:
            return {"status": "erro", "motivo": str(exc)}
    from freoa_verifica.connectors.camara_descoberta import validar_acervo
    from freoa_verifica.connectors.base import Unavailable
    try:
        validar_acervo(conn, home)
        if conn.execute("SELECT 1 FROM capture WHERE source_id='camara_legin' LIMIT 1").fetchone():
            total = conn.execute("SELECT coalesce(sum(size),0) FROM (SELECT max(size) AS size FROM capture GROUP BY sha256)").fetchone()[0]
            if total > BLOB_SIZE_LIMIT:
                # O modo texto-somente não contém os corpos exigidos pelo
                # mesmo preflight na instalação. Não publicar esse snapshot.
                raise Unavailable("camara_descoberta_invalida")
    except (Unavailable, ValueError, TypeError, KeyError, StopIteration, OSError):
        return {"status": "erro", "motivo": "camara_descoberta_invalida"}
    destino = Path(destino)
    if destino.name.endswith(".tar.gz"):
        if destino.exists():
            return {"status":"erro", "motivo":"destino_existente"}
        with _temporary_staging(prefix="fv-export-", home=home, staging_dir=staging_dir) as temporary:
            directory = Path(temporary)
            result = export_snapshot(conn, home, directory, atribuicoes=atribuicoes, recorte=recorte)
            if result["status"] != "ok":
                return result
            digest = pack_snapshot(directory, destino)
            return {**result, "destino":str(destino), "asset_sha256":digest}
    if destino.exists():
        if any(destino.iterdir()):
            return {
                "status": "erro",
                "motivo": "destino_nao_vazio",
                "destino": str(destino),
            }
    else:
        destino.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    db_name = f"freoa-verifica-corpus-{stamp}.db"
    export_db = destino / db_name
    # Alias M5
    legacy_db = destino / "verifica.sqlite3"

    if filtros is not None:
        try:
            inventario = construir_banco_recorte(conn, export_db, filtros)
        except (sqlite3.Error, UnicodeError, ValueError, OSError) as exc:
            shutil.rmtree(destino)
            return {"status": "erro", "motivo": "recorte_violado:" + str(exc)}
        out_conn = snapshot_recorte.abrir(export_db)
    else:
        out_conn = connect(export_db)
        derivados.definir(out_conn, derivados.versao(conn))  # o banco exportado herda a versão da origem
        out_conn.commit()
        for t in SNAPSHOT_TABLE_COLUMNS:
            try:
                out_conn.execute(f"DELETE FROM {t}")
            except sqlite3.Error:
                pass
        out_conn.commit()

        inventario: dict[str, list[str]] = {}
        for t, wanted_cols in SNAPSHOT_TABLE_COLUMNS.items():
            if filtros is not None and t not in filtros:
                continue
            existing = {
                r[1]: r[0]
                for r in conn.execute(f"PRAGMA table_info({t})").fetchall()
            }
            cols = [c for c in wanted_cols if c in existing]
            inventario[t] = cols
            if not cols:
                continue
            col_list = ", ".join(cols)
            where = " WHERE " + filtros[t] if filtros is not None else ""
            rows = conn.execute(f"SELECT {col_list} FROM {t}{where}").fetchall()
            if not rows:
                continue
            placeholders = ",".join(["?"] * len(cols))
            out_conn.executemany(
                f"INSERT OR IGNORE INTO {t}({col_list}) VALUES ({placeholders})",
                [tuple(row) for row in rows],
            )
        from freoa_verifica.store.repo import rebuild_decision_index

        # 0106: recalcular as marcas sobre os recibos copiados, inclusive no recorte.
        from importlib import import_module
        import_module("freoa_verifica.store.migrations.022_caminho_vetado").marcar_recibos(out_conn)
        _restore_stj_ementas(out_conn, home)
        rebuild_decision_index(out_conn)
        out_conn.commit()

    dados_conn = out_conn if filtros is not None else conn

    # Blobs: se total > 1,5 GB, só texto extraído + hash + URL
    hashes = [
        r[0] for r in dados_conn.execute("SELECT DISTINCT sha256 FROM capture").fetchall()
    ]
    total_size = 0
    sizes: dict[str, int] = {}
    for h in hashes:
        row = dados_conn.execute(
            "SELECT size FROM capture WHERE sha256=? LIMIT 1", (h,)
        ).fetchone()
        sz = int(row[0]) if row and row[0] is not None else 0
        sizes[h] = sz
        total_size += sz

    blobs_completos = total_size <= BLOB_SIZE_LIMIT
    blob_dir = destino / "blobs"
    blob_dir.mkdir(exist_ok=True)
    blob_digests: dict[str, str] = {}
    blob_refs: list[dict[str, Any]] = []

    if blobs_completos:
        for h in hashes:
            try:
                data = blobs.get_blob(h, home=home)
                actual = hashlib.sha256(data).hexdigest()
                if actual != h:
                    out_conn.close()
                    return {"status": "erro", "motivo": f"blob_integridade:{h}"}
                target = blob_dir / h[:2] / h[2:4]
                target.mkdir(parents=True, exist_ok=True)
                (target / h).write_bytes(data)
                blob_digests[h] = actual
            except Exception:  # noqa: BLE001
                out_conn.close()
                return {"status": "erro", "motivo": f"blob_ausente_ou_invalido:{h}"}
    else:
        # Apenas referências: texto de extract + hash + URL
        for h in hashes:
            row = next((r for r in dados_conn.execute(
                "SELECT c.url, c.final_url, e.text_sha256, e.parser_version "
                "FROM capture c LEFT JOIN extract e ON e.capture_id=c.id "
                "WHERE c.sha256=?", (h,)) if not _ref_vetada(r[0], r[1])), None)  # 0106: nunca referência a recibo `/api/`
            if row is None:
                continue
            blob_refs.append(
                {
                    "sha256": h,
                    "url": row[0],
                    "final_url": row[1],
                    "text_sha256": row[2],
                    "parser_version": row[3],
                    "modo": "texto_somente",
                }
            )
            blob_digests[h] = h

    campos_acervo = acervo.manifest_fields(dados_conn)
    parser_versions = _parser_versions(dados_conn)
    cobertura = _cobertura(dados_conn)
    capturas = dados_conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] if filtros is not None else len(blob_digests)
    obras = dados_conn.execute("SELECT COUNT(*) FROM work").fetchone()[0]
    decisoes = dados_conn.execute("SELECT COUNT(*) FROM decision").fetchone()[0]
    fontes = sorted(r[0] for r in dados_conn.execute("SELECT DISTINCT source_id FROM capture"))
    out_conn.close()
    shutil.copy2(export_db, legacy_db)

    if filtros is not None:
        compressed = destino / (db_name + ".gz")
        with export_db.open("rb") as fin, gzip.open(compressed, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        if not any(blob_dir.iterdir()):
            blob_dir.rmdir()
    else:
        compressed = _compress(export_db, destino / db_name)
    db_sha256 = _sha256_file(export_db)

    from freoa_verifica import __version__
    from freoa_verifica.semente import load_corpus

    try:
        atrib = atribuicoes or load_corpus().get("atribuicoes") or {}
    except Exception:  # noqa: BLE001
        atrib = atribuicoes or {}

    esquema = [
        r[0] for r in conn.execute("SELECT version FROM schema_version").fetchall()
    ]

    file_hashes: dict[str, str] = {
        db_name: db_sha256,
        "verifica.sqlite3": _sha256_file(legacy_db),
        compressed.name: _sha256_file(compressed),
    }
    for f in blob_dir.rglob("*"):
        if f.is_file() and len(f.name) == 64:
            rel = f.relative_to(destino).as_posix()
            file_hashes[rel] = _sha256_file(f)

    from freoa_verifica.connectors import camara_evidencias

    try:  # termo, revisão, política, obtenções e ativação como evidência (0080 §8.4): viajam sob o inventário de hashes
        camara_hashes, camara_entrada = camara_evidencias.exportar(home, destino)
    except camara_evidencias.EvidenciaInvalida as exc:
        return {"status": "erro", "motivo": str(exc)}
    file_hashes.update(camara_hashes)

    manifest = {
        "recorte": recorte,
        **({"fontes_incluidas": fontes} if filtros is not None else {}),
        "formato": "freoa-verifica-snapshot-1",
        "gerado_em": _now(),
        "versao_pacote": __version__,
        "esquema": esquema,
        "esquema_minimo": max(esquema) if esquema else 0,
        "capturas": capturas,
        "obras": obras,
        "decisoes": decisoes,
        **{k: v for k, v in campos_acervo.items() if k not in ("obras", "decisoes", "db_sha256")},
        "hashes_blobs": sorted(blob_digests.keys()),
        "blob_sha256": blob_digests,
        "blobs_completos": blobs_completos,
        "blob_refs": blob_refs,
        "db_sha256": db_sha256,
        "db_arquivo": db_name,
        "db_compactado": compressed.name,
        "tabelas": list(SNAPSHOT_TABLE_COLUMNS.keys()),
        "inventario_colunas": inventario,
        "parser_version_por_capture": parser_versions,
        "cobertura_por_fonte": cobertura,
        "atribuicoes": atrib,
        **({"camara_evidencias": camara_entrada} if camara_entrada else {}),
        "licenca_metadados": "CC-BY-4.0",
        "autenticidade": AUTHENTICITY_NOTE,
        "arquivos_sha256": file_hashes,
    }
    manifest_path = destino / "MANIFEST.json"
    # Escrita binária evita conversão CRLF no Windows (hash divergiria).
    manifest_bytes = serializar_manifesto(manifest)
    manifest_path.write_bytes(manifest_bytes)
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    manifest_seal, sums = serializar_lacres(manifest_bytes, file_hashes)
    (destino / "MANIFEST.sha256").write_bytes(manifest_seal)
    file_hashes["MANIFEST.json"] = digest

    # SHA256SUMS
    (destino / "SHA256SUMS").write_bytes(sums)

    if filtros is not None:
        try:
            snapshot_recorte.conferir_recorte(destino, conn)
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(destino)
            return {"status": "erro", "motivo": "recorte_violado:" + str(exc)}

    return {
        "status": "ok",
        "recorte": recorte,
        "destino": str(destino),
        "manifest_sha256": digest,
        "capturas": capturas,
        "db_sha256": db_sha256,
        "db_arquivo": db_name,
        "db_compactado": compressed.name,
        "blobs_completos": blobs_completos,
        "autenticidade": AUTHENTICITY_NOTE,
    }


def _find_db(origem: Path, manifest: dict[str, Any]) -> Path:
    named = manifest.get("db_arquivo")
    path = _safe_file(origem, named)
    expected = manifest.get("db_sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("db_sha256_obrigatorio")
    inventory = manifest.get("arquivos_sha256")
    if not isinstance(inventory, dict) or inventory.get(named) != expected:
        raise ValueError("banco_fora_do_inventario")
    if not path.is_file():
        raise FileNotFoundError("banco_ausente")
    if _sha256_file(path) != expected:
        raise ValueError("db_integridade")
    return path


def _safe_file(root: Path, name: str) -> Path:
    from pathlib import PurePosixPath
    if not isinstance(name, str) or "\\" in name or ":" in name:
        raise ValueError("caminho_invalido")
    rel = PurePosixPath(name)
    if rel.is_absolute() or any(p in {"..", ".", ""} for p in name.split("/")):
        raise ValueError("caminho_externo")
    target = root / name
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("caminho_externo")
    for part in [target, *target.parents]:
        if part == root.parent:
            break
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("link_nao_permitido")
    return target


def _verify_sums(origem: Path, manifest: dict[str, Any]) -> str | None:
    try:
        _find_db(origem, manifest)
        expected = manifest["arquivos_sha256"]
        if not isinstance(expected, dict) or not expected:
            return "inventario_ausente"
        sums = {}
        for line in (origem / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            if name in sums:
                return "sums_duplicado"
            sums[name] = digest
        wanted = {**expected, "MANIFEST.json": _sha256_file(origem / "MANIFEST.json")}
        if sums != wanted:
            return "inventario_divergente"
        allowed = set(wanted) | {"SHA256SUMS", "MANIFEST.sha256"}
        for name, digest in wanted.items():
            path = _safe_file(origem, name)
            if not path.is_file():
                return f"arquivo_ausente:{name}"
            if _sha256_file(path) != digest:
                return f"sha256_divergente:{name}"
        for path in origem.rglob("*"):
            name = path.relative_to(origem).as_posix()
            _safe_file(origem, name)
            if path.is_file() and name not in allowed:
                return f"arquivo_extra:{name}"
            if path.is_dir() and name != "blobs" and not any(n.startswith(name + "/") for n in allowed):
                return f"diretorio_extra:{name}"
        if manifest.get("blobs_completos"):
            for h in manifest["hashes_blobs"]:
                name = f"blobs/{h[:2]}/{h[2:4]}/{h}"
                if expected.get(name) != h:
                    return f"blob_ausente:{h}"
        return None
    except (ValueError, KeyError, TypeError, OSError):
        return "inventario_invalido"


def _versao_derivados(conn: sqlite3.Connection, schema: str) -> int | None:
    try:
        row = conn.execute(f"SELECT value FROM {schema}.meta WHERE key='derived_version'").fetchone()
        return int(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None


def _reconstruir_derivados_substituidos(conn: sqlite3.Connection, capturas: list[str]) -> None:
    """Regrava provisions, redações e ocorrências dos documentos cujo modelo o snapshot substituiu."""
    from freoa_verifica.parsers.model import document_from_dict
    from freoa_verifica.store.repo import sincronizar_derivados

    for cid in capturas:
        row = conn.execute("SELECT model_json, work_id FROM main.parsed_document WHERE capture_id=?",
                           (cid,)).fetchone()
        if not row or not row["model_json"] or not row["work_id"]:
            continue
        ext = conn.execute("SELECT id FROM main.extract WHERE capture_id=? ORDER BY created_at DESC, id DESC LIMIT 1",
                           (cid,)).fetchone()
        sincronizar_derivados(conn, capture_id=cid, work_id=row["work_id"],
                              document=document_from_dict(json.loads(row["model_json"])),
                              extract_id=ext["id"] if ext else None)


_RECIBO_INTEGRAL = ("modalidade_acesso", "assistida_json", "final_url", "status", "headers_json", "redirects_json", "mime", "size",
                    "content_type", "codificacao", "origem_da_codificacao")
# Câmara (conferência 6): todas as colunas do recibo, exceto identidade e procedência da cópia.
_FORA_DO_RECIBO = frozenset({"id", "procedencia", "edition_id"})


def _conferir_vinculos_assistidos(conn, schema):
    from freoa_verifica.assistida.perfis import (
        conferir_recibo_assistido, conferir_referencia_assistida, identificador_presente,
    )

    if schema not in {"main", "snap"}:
        raise ValueError("schema_snapshot_invalido")
    colunas = {r[1] for r in conn.execute(f"PRAGMA {schema}.table_info(capture)")}
    if "assistida_json" not in colunas:
        return
    # Modalidade conserva a origem assistida depois de procedencia virar snapshot.
    # Legado/automático sem esses rótulos não depende da ausência de vinculo.
    for row in conn.execute(f"SELECT * FROM {schema}.capture WHERE modalidade_acesso IN ('sessao_assistida','navegador_automatizado') OR assistida_json IS NOT NULL OR (procedencia='sessao_assistida' AND modalidade_acesso IS NOT NULL)"):  # noqa: S608 -- schema fechado acima
        try:
            recibo = json.loads(row["assistida_json"])
            if row["modalidade_acesso"] == "navegador_automatizado":
                repo.conferir_recibo_navegador(row)
                continue
            v = conferir_recibo_assistido(recibo, row["source_id"], row["final_url"])
            if v is None:
                continue
            if not identificador_presente(v.get("metadados_capture_id")):
                raise ValueError
            dep = conn.execute(
                f"SELECT * FROM {schema}.capture WHERE id=?",  # noqa: S608 -- schema fechado acima; ID parametrizado
                (v["metadados_capture_id"],),
            ).fetchone()
            conferir_referencia_assistida(v, dep)
        except (ValueError, TypeError, KeyError):
            raise ValueError("snapshot_vinculo_assistido_invalido") from None


def _remapear_recibo_assistido(recibo, mapa):
    if recibo is None:
        return None
    data = json.loads(recibo)
    if "vinculo" in data:
        v = data["vinculo"]
        # Identidade original da obtenção permanece em metadados_obtencao_id;
        # somente a referência ao registro local é remapeada.
        v["metadados_capture_id"] = mapa[v["metadados_capture_id"]]
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _merge_attach(live_db: Path, snap_db: Path) -> list:
    """Anexa dados publicos, remapeando identidades naturais ja existentes."""
    conn = sqlite3.connect(str(live_db))
    conn.row_factory = sqlite3.Row
    natural = {
        "source": ("id",), "work": ("jurisdiction", "authority", "kind", "number", "year"),
        "provision": ("work_id", "scope", "path"),
        "capture": ("sha256", "url", "fetched_at"), "decision": ("court", "official_id"),
        "alias": ("scheme", "value"),
    }
    mappings = {}
    divergentes: list = []
    try:
        conn.execute("ATTACH DATABASE ? AS snap", (str(snap_db),))
        # Passe final 0083 (B2): o recebido é conferido isoladamente antes de qualquer redução;
        # referência inválida no pacote (ex.: edition_id inexistente) não é encoberta pela mesclagem.
        if conn.execute("PRAGMA snap.foreign_key_check").fetchone():
            raise ValueError("snapshot_relacoes_invalidas")
        _conferir_vinculos_assistidos(conn, "snap")
        # Tipos dos recibos recebidos: o SQLite aceita qualquer tipo, e `fetched_at` fora de texto mudaria a captura
        # canônica do ato (ordenaria depois de todo texto). Pacote com recibo fora do tipo é recusado.
        if conn.execute(
                "SELECT 1 FROM snap.capture WHERE typeof(fetched_at) != 'text' OR typeof(url) != 'text' "
                "OR typeof(sha256) != 'text' OR typeof(final_url) NOT IN ('text', 'null') LIMIT 1").fetchone():
            raise ValueError("snapshot_recibo_tipo_invalido")
        # Resolve todos os IDs de captura antes de ler recibos B; a ordem SQL
        # não garante que A venha antes de B, inclusive nas colisões naturais.
        mapa_capturas = mappings.setdefault("capture", {})
        for row in conn.execute("SELECT id,sha256,url,fetched_at FROM snap.capture"):
            existente = conn.execute(
                "SELECT id FROM main.capture WHERE sha256=? AND url=? AND fetched_at=?",
                tuple(row)[1:],
            ).fetchone()
            mapa_capturas[row["id"]] = existente[0] if existente else row["id"]
        local_dv = derivados.versao(conn)
        snap_dv = _versao_derivados(conn, "snap")
        # C6: snapshot de derivados mais novos substitui os modelos locais.
        substituir = (snap_dv or 0) > (local_dv or 0)
        substituidas: list[str] = []
        for table, columns in SNAPSHOT_TABLE_COLUMNS.items():
            no_snap = {r[1] for r in conn.execute(f"PRAGMA snap.table_info({table})")}
            columns = tuple(c for c in columns if c in no_snap)  # snapshot anterior a uma migração aditiva
            fks = conn.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            rows = conn.execute(f"SELECT {', '.join(columns)} FROM snap.{table}").fetchall()
            table_map = mappings.setdefault(table, {})
            for row in rows:
                values = dict(row)
                if table == "capture" and "assistida_json" in values:
                    values["assistida_json"] = _remapear_recibo_assistido(values["assistida_json"], mapa_capturas)
                for fk in fks:
                    values[fk[3]] = mappings.get(fk[2], {}).get(values[fk[3]], values[fk[3]])
                old_id = row["id"] if "id" in columns else None
                key = natural.get(table)
                existing = None
                if key and all(values[k] is not None for k in key):
                    where = " AND ".join(f"{k}=?" for k in key)
                    existing = conn.execute(f"SELECT * FROM main.{table} WHERE {where}",
                                            [values[k] for k in key]).fetchone()
                if existing is not None:
                    if table == "capture" and existing["source_id"] != values["source_id"]:
                        raise ValueError("conflito_identidade_captura")
                    comparar = (tuple(c for c in values if c not in _FORA_DO_RECIBO)
                                if table == "capture" and values["source_id"] == "camara_legin"
                                else _RECIBO_INTEGRAL)
                    if table == "capture" and any(
                            c in existing.keys() and existing[c] != values[c] for c in comparar
                            if c in values and not (c == "content_type" and None in (existing[c], values[c])
                                                    and values["source_id"] != "camara_legin")):
                        # Conferência 3: a mesclagem não encobre recibo divergente da mesma
                        # obtenção; recusa antes do preflight e da publicação.
                        raise ValueError("conflito_recibo_captura")
                    if old_id:
                        table_map[old_id] = existing["id"]
                    continue
                colunas = columns
                if table == "capture" and conn.execute("SELECT 1 FROM main.capture WHERE id=?",
                                                       (values["id"],)).fetchone():
                    # Conferência 4: mesma identidade com outra tripla não é ignorada em silêncio.
                    raise ValueError("conflito_identidade_captura")
                if table == "capture":
                    # C6: captura incorporada pelo snapshot (inclusive em acervo misto) é `snapshot`; a tabela é
                    # imutável (trigger), então a marca vai no INSERT. As capturas locais mantêm a sua.
                    values["procedencia"] = "snapshot"
                    colunas = columns + ("procedencia",)
                col_list = ", ".join(colunas)
                placeholders = ",".join("?" for _ in colunas)
                modo = "OR REPLACE" if table == "parsed_document" and substituir else "OR IGNORE"
                conn.execute(f"INSERT {modo} INTO main.{table}({col_list}) VALUES ({placeholders})",
                             [values[c] for c in colunas])
                if table == "parsed_document":
                    substituidas.append(values["capture_id"])
                if old_id:
                    table_map[old_id] = values["id"]
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("snapshot_relacoes_invalidas")
        _conferir_vinculos_assistidos(conn, "main")
        # 0106, item 3: a marca de recibo em caminho vetado não viaja no snapshot; é recalculada pela regra da migração 022
        # sobre todo o acervo (inclusive o que acabou de entrar), então a decisão não volta a `verified` pela importação.
        from importlib import import_module
        import_module("freoa_verifica.store.migrations.022_caminho_vetado").marcar_recibos(conn)
        from freoa_verifica.rotulos import corrigir_rotulos
        corrigir_rotulos(conn)
        if substituir:
            _reconstruir_derivados_substituidos(conn, substituidas)
        # C6: o FTS só leva as redações do modelo atual (nunca as de modelos substituídos).
        derivados.reindexar_fts(conn, divergentes)
        # Versão do home: a do snapshot só vale se nenhum modelo local ficou para trás.
        if substituir:
            chaves = {tuple(r) for r in conn.execute(
                "SELECT sha256, url, fetched_at FROM snap.capture WHERE id IN "
                "(SELECT capture_id FROM snap.parsed_document)")}
            fora = any(tuple(r) not in chaves for r in conn.execute(
                "SELECT c.sha256, c.url, c.fetched_at FROM main.parsed_document pd "
                "JOIN main.capture c ON c.id=pd.capture_id WHERE pd.model_json IS NOT NULL"))
            if not fora:
                derivados.definir(conn, snap_dv)
        elif (snap_dv or 0) < (local_dv or 0):
            derivados.definir(conn, snap_dv)  # dados de derivados antigos entraram: home volta a incompatível
        from freoa_verifica.store.repo import rebuild_decision_index
        rebuild_decision_index(conn)
        conn.commit()
        return divergentes
    finally:
        conn.close()


def _snapshots_oficiais() -> list[dict[str, Any]]:
    from importlib.resources import files
    from freoa_verifica import __version__
    import re
    # Só os números iniciais: "1.2.0rc1" e "1.2.0.dev0" contam como 1.2.0.
    version = lambda v: tuple(int(n) for n in re.findall(r"\d+", re.match(r"[\d.]+", v).group(0).strip(".")))
    entries = json.loads(files("freoa_verifica").joinpath("data/snapshots-oficiais.json").read_text(encoding="utf-8"))
    return [e for e in entries if version(e["versao_pacote_min"]) <= version(__version__)]


_PEP440 = re.compile(
    r"v?(?P<rel>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<pre_l>alpha|a|beta|b|preview|pre|c|rc)[-_.]?(?P<pre_n>\d*))?"
    r"(?:-(?P<post_i>\d+)|[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n>\d*))?"
    r"(?:[-_.]?(?P<dev_l>dev)[-_.]?(?P<dev_n>\d*))?",
    re.IGNORECASE,
)


def _versao_normalizada(v: str) -> tuple | None:
    """Forma canônica PEP 440 (sem época nem versão local), para igualdade estrita; `None` se não for PEP 440.

    `packaging` não é dependência de execução (só chega pelo pytest), então a normalização é própria e
    estrita: zeros finais do release não contam (1.4 == 1.4.0), `alpha`/`beta`/`c`/`pre` viram `a`/`b`/`rc`,
    pré, pós e dev entram na comparação. Assim 1.4.0a1, 1.4.0a2 e 1.4.0 são três versões distintas.
    """
    m = _PEP440.fullmatch(str(v).strip())
    if m is None:
        return None
    release = [int(n) for n in m["rel"].split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre = None
    if m["pre_l"]:
        letra = {"alpha": "a", "a": "a", "beta": "b", "b": "b"}.get(m["pre_l"].lower(), "rc")
        pre = (letra, int(m["pre_n"] or 0))
    post = None
    if m["post_i"] is not None:
        post = int(m["post_i"])
    elif m["post_l"]:
        post = int(m["post_n"] or 0)
    dev = int(m["dev_n"] or 0) if m["dev_l"] else None
    return (tuple(release), pre, post, dev)


def _da_versao_instalada(entry: dict[str, Any]) -> bool:
    """Entrada publicada para esta versão do pacote (sem `versao_pacote_min`, vale: lista sintética de teste).

    Exige igualdade da versão normalizada (decisão 0051, emenda 1.4.0a1): 1.4.0a2 e 1.4.0 não aceitam a
    entrada de 1.4.0a1. Versão não interpretável como PEP 440, em qualquer dos lados, não é igual.
    """
    from freoa_verifica import __version__
    minimo = entry.get("versao_pacote_min")
    if minimo is None:
        return True
    a, b = _versao_normalizada(minimo), _versao_normalizada(__version__)
    return a is not None and a == b


def _vincular(digest: str | None, aceitar: bool) -> dict[str, Any]:
    official = next((e for e in _snapshots_oficiais() if e["sha256"] == digest), None)
    if official is None and not aceitar:
        raise ValueError("SNAPSHOT_NAO_VINCULADO")
    if official is not None and not _da_versao_instalada(official):
        # Digest conhecido, mas de outra versão: não é o snapshot desta release.
        if not aceitar:
            raise ValueError("SNAPSHOT_OUTRA_VERSAO")
        official = None
    # Um snapshot oficial com derived_version anterior NÃO é compatível por
    # autenticidade: exige reconstrução no staging antes de publicar (C6).
    return {"vinculado": official is not None, "snapshot_sha256": digest,
            "snapshot_derived_version": official["derived_version"] if official else None}


def install_snapshot(
    svc: Any,
    origem: str | Path | None = None,
    *,
    url: str | None = None,
    aceitar_nao_vinculado: bool = False,
) -> dict[str, Any]:
    """Instala o snapshot com acesso exclusivo: espera as operações ativas terminarem."""
    try:
        with svc.exclusivo_home():
            return _install_snapshot(svc, origem, url=url, aceitar_nao_vinculado=aceitar_nao_vinculado)
    except (TimeoutError, HomeEmUso) as exc:
        return {"status": "erro", "motivo": str(exc)}


def _install_snapshot(
    svc: Any,
    origem: str | Path | None = None,
    *,
    url: str | None = None,
    aceitar_nao_vinculado: bool = False,
) -> dict[str, Any]:
    staging_download: Path | None = None
    vinculo: dict[str, Any] = {}
    try:
        if derivados.origem_nao_publicada(svc.conn):
            return {"status": "erro", "motivo": derivados.REASON_NAO_PUBLICADA,
                    "orientacao": "instale o snapshot em home novo"}
        if url:
            origem_path = _download_release(url, staging_dir=_staging_root(svc.home),
                                            aceitar_nao_vinculado=aceitar_nao_vinculado, vinculo=vinculo)
            staging_download = origem_path
        elif origem is not None:
            origem_path = Path(origem)
            if origem_path.is_file():
                # Autenticar e extrair a mesma cópia privada; o arquivo fornecido
                # pode ser substituído pelo chamador durante a instalação.
                staging_download = _new_staging(prefix="fv-snap-local-", home=svc.home)
                captured = staging_download / ("asset.zip" if origem_path.name.endswith(".zip") else "asset.tar.gz")
                shutil.copyfile(origem_path, captured)
                digest = _sha256_file(captured)
                vinculo.update(_vincular(digest, aceitar_nao_vinculado))
                checksum = Path(str(origem_path) + ".sha256")
                if checksum.exists():
                    expected = checksum.read_text(encoding="utf-8").split()
                    if not expected or expected[0].lower() != digest:
                        raise ValueError("asset_integridade")
                extracted = staging_download / "snap"
                extracted.mkdir()
                _extract_archive(captured, extracted)
                origem_path = extracted
            else:
                vinculo.update(_vincular(None, aceitar_nao_vinculado))
        else:
            origem_path = _download_latest_release(staging_dir=_staging_root(svc.home), vinculo=vinculo)
            staging_download = origem_path

        return _install_from_dir(svc, origem_path, vinculo=vinculo)
    except Unavailable as exc:
        return {"status": "erro", "motivo": exc.reason}
    except (ValueError, OSError, RuntimeError, tarfile.TarError) as exc:
        return {"status": "erro", "motivo": str(exc) or type(exc).__name__}
    finally:
        if staging_download is not None:
            shutil.rmtree(staging_download, ignore_errors=True)


def _download_latest_release(*, staging_dir: str | Path | None = None, vinculo: dict | None = None) -> Path:
    """Baixa o asset da release `v<__version__>` via API GitHub (hosts permitidos); nunca de release anterior."""
    from freoa_verifica import __version__
    from freoa_verifica.connectors.httputil import connector_fetch
    from freoa_verifica.texto_resposta import texto_do_response

    tag = f"v{__version__}"
    resp = connector_fetch(
        f"https://api.github.com/repos/rickfreoa/freoa-verifica/releases/tags/{tag}",
        hosts=GITHUB_HOSTS,
        path_prefixes=GITHUB_PREFIXES,
        mimes=GITHUB_MIMES,
        user_agent="identified",
        timeout=60.0,
        max_bytes=5 * 1024 * 1024,
    )
    release = json.loads(texto_do_response(resp))
    if not isinstance(release, dict):
        raise RuntimeError("releases_resposta_inesperada")
    if release.get("draft") or release.get("prerelease"):
        raise RuntimeError(f"release_nao_publicada:{tag}")
    oficiais = [e for e in _snapshots_oficiais() if _da_versao_instalada(e)]
    for asset in release.get("assets") or []:
        official = next((e for e in oficiais if e["arquivo"] == str(asset.get("name") or "")), None)
        digest = asset.get("digest")
        if official and (not digest or digest == "sha256:" + official["sha256"]):
            return _download_release(asset["browser_download_url"], staging_dir=staging_dir, vinculo=vinculo)
    raise RuntimeError(f"release_sem_asset_da_versao:{tag}")


def _download_release(url: str, *, staging_dir: str | Path | None = None,
                      aceitar_nao_vinculado: bool = False, vinculo: dict | None = None) -> Path:
    from freoa_verifica.connectors.httputil import connector_fetch
    from freoa_verifica.texto_resposta import texto_do_response

    parsed = urlparse(url)
    host = parsed.hostname or ""
    if host not in GITHUB_HOSTS:
        raise RuntimeError(f"host_nao_permitido:{host}")
    staging = _new_staging(prefix="fv-snap-dl-", staging_dir=staging_dir)
    try:
        raw = staging / "asset.tar.gz"
        resp = connector_fetch(
            url, hosts=GITHUB_HOSTS, path_prefixes=GITHUB_PREFIXES,
            mimes=frozenset({"application/octet-stream", "application/gzip"}),
            user_agent="identified", timeout=1800.0,
            max_bytes=4 * 1024**3, sink=raw,
        )
        checksum = texto_do_response(connector_fetch(
            url + ".sha256", hosts=GITHUB_HOSTS, path_prefixes=GITHUB_PREFIXES,
            mimes=GITHUB_MIMES, user_agent="identified", timeout=60, max_bytes=4096,
        )).split()
        if not checksum or not re.fullmatch(r"[0-9a-fA-F]{64}", checksum[0]) or checksum[0].lower() != resp.sha256:
            raise ValueError("asset_integridade")
        binding = _vincular(_sha256_file(raw), aceitar_nao_vinculado)
        if vinculo is not None:
            vinculo.update(binding)
        out = staging / "snap"
        out.mkdir()
        _extract_archive(raw, out)
        raw.unlink()
        # Retorna a raiz para que o chamador remova todo o temporário.
        for child in out.iterdir():
            shutil.move(str(child), staging / child.name)
        out.rmdir()
        return staging
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


ARCHIVE_SIZE_LIMIT = 2 * 1024 * 1024 * 1024


def _extract_archive(archive: Path, dest: Path) -> None:
    if archive.name.endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archive) as z:
            total = 0
            for entry in z.infolist():
                _safe_file(dest, entry.filename.rstrip("/"))
                total += entry.file_size
                if total > ARCHIVE_SIZE_LIMIT or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("entrada_nao_permitida")
            z.extractall(dest)
        return
    total = 0
    seen = set()
    with tarfile.open(archive, "r:gz") as tar:
        for entry in tar:
            name = entry.name.rstrip("/")
            target = _safe_file(dest, name)
            if name in seen or not (entry.isfile() or entry.isdir()):
                raise ValueError("entrada_nao_permitida")
            seen.add(name)
            total += entry.size
            if entry.size < 0 or total > ARCHIVE_SIZE_LIMIT:
                raise ValueError("tamanho_excedido")
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)


def pack_snapshot(directory: Path, archive: Path) -> str:
    """Empacota inventário validado e grava checksum externo do asset."""
    manifest = json.loads((directory / "MANIFEST.json").read_text(encoding="utf-8"))
    error = _verify_sums(directory, manifest)
    if error:
        raise ValueError(error)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                tar.add(path, arcname=path.relative_to(directory).as_posix(), recursive=False)
    digest = _sha256_file(archive)
    Path(str(archive) + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return digest


def _vinculo_acumulado(home: Path, novo: dict[str, Any], *, banco_tinha_dados: bool) -> dict[str, Any]:
    """Instalação é anexação: o acervo só é vinculado se já era vinculado ou se estava vazio (auditoria 1.2.0, B1).
    Manifesto da 1.1 (sem a chave) ou banco populado sem manifesto não provam vínculo."""
    if not novo.get("vinculado"):
        return dict(novo)
    try:
        anterior = json.loads((Path(home) / acervo.MANIFESTO_LOCAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        anterior = None
    if isinstance(anterior, dict) and anterior.get("vinculado") is True:
        return dict(novo)
    if anterior is None and not banco_tinha_dados:
        return dict(novo)
    motivo = ("ACERVO_CONTEM_SNAPSHOT_NAO_VINCULADO" if isinstance(anterior, dict) and anterior.get("vinculado") is False
              else "ACERVO_PREEXISTENTE_SEM_VINCULO")
    return {**novo, "vinculado": False, "vinculo_motivo": motivo}


def _exigir_recorte_oficial(origem: Path, manifest: dict) -> dict | None:
    """Gate somente leitura, preso ao vínculo do pacote, antes do staging (0146)."""
    from freoa_verifica.snapshot_recorte import conferir_recorte

    try:
        conferir_recorte(origem, manifest=manifest)
    except Exception as exc:  # noqa: BLE001
        return {"status": "erro", "motivo": "snapshot_oficial_fora_do_recorte", "detalhe": str(exc)}
    return None


def _install_from_dir(svc: Any, origem: Path, *, vinculo: dict | None = None) -> dict[str, Any]:
    origem = Path(origem)
    banco_tinha_dados = any(svc.conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                            for t in ("work", "decision", "capture"))
    if derivados.origem_nao_publicada(svc.conn):  # a instalação anexa ao banco local: não parte de banco limpo
        return {"status": "erro", "motivo": derivados.REASON_NAO_PUBLICADA,
                "orientacao": "instale o snapshot em home novo"}
    manifest_path = origem / "MANIFEST.json"
    sha_path = origem / "MANIFEST.sha256"
    if not manifest_path.is_file():
        return {"status": "erro", "motivo": "manifesto_ausente"}
    raw = manifest_path.read_text(encoding="utf-8")
    if sha_path.is_file():
        expected = sha_path.read_text(encoding="utf-8").strip().split()[0]
        got = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        if got != expected:
            return {"status": "erro", "motivo": "manifesto_integridade"}
    try:
        manifest = json.loads(raw)
    except ValueError:
        return {"status": "erro", "motivo": "manifesto_invalido"}
    sum_err = _verify_sums(origem, manifest)
    if sum_err:
        return {"status": "erro", "motivo": sum_err}
    from freoa_verifica.connectors import camara_evidencias

    try:  # evidência administrativa da Câmara conferida ANTES de qualquer mudança no home (0080 §8.4)
        camara_arquivos = camara_evidencias.preparar(origem, manifest)
    except (camara_evidencias.EvidenciaInvalida, OSError) as exc:
        return {"status": "erro", "motivo": str(exc)[:200] or "camara_evidencia_ilegivel"}

    local_schema = sorted(
        r[0] for r in svc.conn.execute("SELECT version FROM schema_version").fetchall()
    )
    snap_schema = manifest.get("esquema")
    # Aceita esquema igual ou anterior (prefixo): as migrações faltantes rodam na área de staging.
    if (not isinstance(snap_schema, list) or not snap_schema
            or sorted(snap_schema) != local_schema[:len(snap_schema)]):
        return {"status": "erro", "motivo": "esquema_incompativel",
                "detalhe": f"snapshot {snap_schema}, local {local_schema}"}

    try:
        db_src = _find_db(origem, manifest)
    except FileNotFoundError:
        return {"status": "erro", "motivo": "banco_ausente"}

    db_sha = _sha256_file(db_src)
    expected_db = manifest.get("db_sha256")
    if expected_db and db_sha != expected_db:
        return {"status": "erro", "motivo": "db_integridade"}

    if vinculo and vinculo.get("vinculado") is True:
        recusa = _exigir_recorte_oficial(origem, manifest)
        if recusa:
            return recusa

    # Mesmo volume do destino para que cada troca use rename atomico.
    staging = _new_staging(prefix="fv-snap-", home=svc.home)
    staging_db = staging / "verifica.sqlite3"
    staging_blobs = staging / "blobs"
    backup_db = svc.home / f"verifica.sqlite3.bak-{new_ulid()}"
    backup_blobs = svc.home / f"blobs.bak-{new_ulid()}"
    db_dst = svc.home / "verifica.sqlite3"
    live_blobs = svc.home / "blobs"

    db_saved = blobs_saved = db_installed = blobs_installed = False
    closed = False
    camara_pub = None
    try:
        shutil.copy2(db_src, staging_db)

        blob_map = manifest.get("blob_sha256") or {
            h: h for h in (manifest.get("hashes_blobs") or [])
        }
        src_blobs = origem / "blobs"
        if src_blobs.is_dir():
            for f in src_blobs.rglob("*"):
                if not f.is_file() or len(f.name) != 64:
                    continue
                data = f.read_bytes()
                actual = hashlib.sha256(data).hexdigest()
                expected_blob = blob_map.get(f.name)
                if expected_blob and actual != expected_blob:
                    raise ValueError(f"blob_integridade:{f.name}")
                if actual != f.name.lower():
                    raise ValueError(f"blob_nome:{f.name}")
                dest = staging_blobs / f.name[:2] / f.name[2:4]
                dest.mkdir(parents=True, exist_ok=True)
                (dest / f.name).write_bytes(data)

        # Também recupera snapshots antigos cujo índice derivado veio vazio.
        from freoa_verifica.store.repo import rebuild_decision_index
        staged_conn = connect(staging_db)
        try:
            _restore_stj_ementas(staged_conn, staging)
            rebuild_decision_index(staged_conn)
            staged_conn.commit()
        finally:
            staged_conn.close()

        # Preparar a anexacao e todas as evidencias sem escrever no destino.
        merged_db = staging / "merged.sqlite3"
        merged_conn = sqlite3.connect(str(merged_db))
        try:
            svc.conn.backup(merged_conn)
        finally:
            merged_conn.close()
        divergentes = _merge_attach(merged_db, staging_db)
        merged_blobs = staging / "merged-blobs"
        if live_blobs.is_dir():
            shutil.copytree(live_blobs, merged_blobs, copy_function=shutil.copy2)
        else:
            merged_blobs.mkdir()
        if staging_blobs.is_dir():
            for f in staging_blobs.rglob("*"):
                if not f.is_file():
                    continue
                dest = merged_blobs / f.relative_to(staging_blobs)
                if dest.exists():
                    if _sha256_file(dest) != f.name:
                        raise ValueError(f"blob_local_integridade:{f.name}")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        # C6: derivados fora da versão atual (snapshot v1.0.2, sem derived_version) são reconstruídos
        # aqui, no staging, antes da troca.
        probe = sqlite3.connect(str(merged_db))
        try:
            reconstruir = not derivados.compativel(probe)
        finally:
            probe.close()
        if reconstruir:
            rebuild = staging / "rebuild"
            rebuild.mkdir()
            os.replace(merged_db, rebuild / "verifica.sqlite3")
            os.replace(merged_blobs, rebuild / "blobs")  # troca de diretório, sem symlink
            try:
                rel = derivados.reprocessar_pasta(rebuild)
                divergentes += [d for d in rel["divergentes"] if d not in divergentes]
            finally:
                os.replace(rebuild / "verifica.sqlite3", merged_db)
                os.replace(rebuild / "blobs", merged_blobs)
        check = sqlite3.connect(str(merged_db))
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("snapshot_banco_invalido")
            if check.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("snapshot_relacoes_invalidas")
            from freoa_verifica.connectors.camara_descoberta import validar_acervo
            from freoa_verifica.connectors.base import Unavailable
            try:
                validar_acervo(check, staging, blob_dir=merged_blobs)
            except (Unavailable, ValueError, TypeError, KeyError, StopIteration, OSError) as exc:
                raise ValueError("camara_descoberta_invalida") from exc
            # C6: nunca publicar derivados abaixo da versão do código (sem rebaixamento silencioso).
            if not derivados.compativel(check):
                raise ValueError("derivados_abaixo_da_versao_atual")
        finally:
            check.close()

        # Evidência administrativa da Câmara: preflight de TODOS os conflitos e da união com o home e preparo em staging,
        # sem escrever no home. A publicação vem junto com a do banco e dos blobs e entra na mesma recuperação.
        camara_pub = camara_evidencias.Publicacao(svc.home, camara_arquivos, staging / "camara-novo").preparar()
        # So agora fechar e guardar os originais completos antes de publicar.
        svc._close_all_conns(strict=True)
        closed = True
        if db_dst.exists():
            os.replace(db_dst, backup_db)
            db_saved = True
        if live_blobs.exists():
            os.replace(live_blobs, backup_blobs)
            blobs_saved = True
        os.replace(merged_db, db_dst)
        db_installed = True
        os.replace(merged_blobs, live_blobs)
        blobs_installed = True
        camara_pub.publicar()  # aditivo e idempotente; qualquer falha daqui em diante desfaz banco, blobs e `camara/`

        svc._db_path = db_dst
        svc._clear_caches()
        svc.conn = connect(db_dst, operacional=True)
        # O manifesto de origem não pode autoafirmar vínculo com o wheel. Instalação é anexação:
        # um snapshot não vinculado anterior continua no banco, logo o "não vinculado" é permanente.
        vinculo = _vinculo_acumulado(svc.home, vinculo or {"vinculado": False}, banco_tinha_dados=banco_tinha_dados)
        manifest.update(vinculo)
        manifest["snapshot_derived_version"] = manifest.get("snapshot_derived_version") or manifest.get("derived_version")
        manifest["derived_version"] = acervo.derived_version(svc.conn)
        acervo.save_installed(svc.home, manifest)
        local_manifest = svc.home / acervo.MANIFESTO_LOCAL
        installed = json.loads(local_manifest.read_text(encoding="utf-8"))
        installed["recorte"] = manifest.get("recorte")
        local_manifest.write_bytes(json.dumps(installed, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        return {
            "status": "ok",
            "backup": str(backup_db) if backup_db.exists() else None,
            "backup_blobs": str(backup_blobs) if blobs_saved else None,
            "obras": manifest.get("obras"),
            "capturas": manifest.get("capturas"),
            "modo": "anexacao",
            **(vinculo or {"vinculado": False}),
            "divergentes": divergentes,
            "autenticidade": AUTHENTICITY_NOTE,
            **({"aviso": "derivados do snapshot em versão anterior; reconstruídos para a versão atual "
                         f"({derivados.DERIVED_VERSION}) antes de publicar"} if reconstruir else {}),
        }
    except Exception as exc:  # noqa: BLE001
        mutated = db_saved or blobs_saved or db_installed or blobs_installed or bool(camara_pub and camara_pub.alterou)
        result = {"status": "erro", "motivo": str(exc)[:200], "rollback": False}
        if not closed:
            return result
        svc._close_all_conns()
        camara_erro = None
        if camara_pub is not None:  # `camara/` volta ao que era, ainda que a restauração do banco falhe depois
            try:
                camara_pub.desfazer()
            except Exception as exc_camara:  # noqa: BLE001
                camara_erro = exc_camara
        try:
            # Remover apenas componentes novos efetivamente publicados.
            if db_installed:
                db_dst.unlink(missing_ok=True)
                for suffix in ("-wal", "-shm"):
                    Path(str(db_dst) + suffix).unlink(missing_ok=True)
            if blobs_installed:
                shutil.rmtree(live_blobs)
            if db_saved:
                os.replace(backup_db, db_dst)
            if blobs_saved:
                os.replace(backup_blobs, live_blobs)
            if camara_erro is not None:
                raise camara_erro
            result["rollback"] = mutated
        except Exception as rollback_exc:  # noqa: BLE001
            # Nao anunciar restauracao se ela falhou; preservar os backups.
            result["rollback_error"] = str(rollback_exc)[:200]
            result["backup"] = str(backup_db)
            result["backup_blobs"] = str(backup_blobs)
        svc._clear_caches()
        try:
            svc.conn = connect(db_dst, operacional=True)
        except Exception as reopen_exc:  # noqa: BLE001
            result["reopen_error"] = str(reopen_exc)[:200]
        return result
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def snapshot_info(svc: Any, origem: str | Path | None = None) -> dict[str, Any]:
    if origem is None:
        try:
            installed = json.loads((svc.home / acervo.MANIFESTO_LOCAL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            installed = {}
        return {
            "recorte": installed.get("recorte"),
            "home": str(svc.home),
            "instalado": (svc.home / acervo.MANIFESTO_LOCAL).is_file(),
            "vinculado": acervo.installed_provenance(svc.home).get("vinculado", False),
            "proveniencia": acervo.installed_provenance(svc.home),
            "derived_version": derivados.versao(svc.conn),
            "derived_version_atual": derivados.DERIVED_VERSION,
            "obras": svc.conn.execute("SELECT COUNT(*) FROM work").fetchone()[0],
            "capturas": svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0],
            "decisoes": svc.conn.execute("SELECT COUNT(*) FROM decision").fetchone()[0],
            "autenticidade": AUTHENTICITY_NOTE,
        }
    origem = Path(origem)
    manifest_path = origem / "MANIFEST.json"
    if not manifest_path.is_file():
        return {"status": "erro", "motivo": "manifesto_ausente"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(manifest, dict) and isinstance(manifest.get("blob_refs"), list):
        # 0106: pacote anterior pode trazer referência de recibo `/api/` (decidível pela própria URL da referência)
        refs = manifest["blob_refs"]
        bons = [r for r in refs if not (isinstance(r, dict) and _ref_vetada(r.get("url"), r.get("final_url")))]
        ficam = {r.get("sha256") for r in bons if isinstance(r, dict)}
        caiu = {r.get("sha256") for r in refs if r not in bons and isinstance(r, dict)} - ficam
        manifest["blob_refs"] = bons
        if isinstance(manifest.get("hashes_blobs"), list):
            manifest["hashes_blobs"] = [h for h in manifest["hashes_blobs"] if h not in caiu]
        if isinstance(manifest.get("blob_sha256"), dict):
            manifest["blob_sha256"] = {k: v for k, v in manifest["blob_sha256"].items() if k not in caiu}
    if isinstance(manifest, dict) and "parser_version_por_capture" in manifest:
        # 0106: pacote de versão anterior pode trazer ID de recibo `/api/`; o filtro vale na leitura, pelo banco do pacote
        try:
            c = sqlite3.connect(_safe_file(origem, manifest.get("db_arquivo")).resolve().as_uri() + "?mode=ro", uri=True)
            try:
                filtrado = _sem_recibo_vetado(c, dict(manifest["parser_version_por_capture"]))
                if filtrado is None:
                    manifest.pop("parser_version_por_capture")
                else:
                    manifest["parser_version_por_capture"] = filtrado
            finally:
                c.close()
        except (sqlite3.Error, OSError, ValueError, TypeError):
            manifest.pop("parser_version_por_capture")
    return manifest
