"""Recorte fechado de legislação (decisão 0146); nunca altera a origem."""
# Identificadores SQL e predicados abaixo provem exclusivamente das listas fechadas deste modulo.
# ruff: noqa: S608
from __future__ import annotations

import json
import sqlite3
import tempfile
import shutil
import re
import zlib
import struct
import stat
from contextlib import contextmanager, closing
from uuid import uuid4
from pathlib import Path

FONTES_DE_LEGISLACAO = frozenset({"planalto", "senado", "normas_leg", "camara_legin", "cvm_normas", "bcb"})
FONTES_FORA_DO_RECORTE = frozenset({"stj", "stf", "datajud", "tjsp", "tjdft", "tcu", "cvm_colegiado"})
COPIADA_FILTRADA = frozenset({"source", "work", "alias", "edition", "capture", "extract", "provision",
    "redaction", "occurrence", "event", "relation", "parsed_document", "work_year_issue", "work_status",
    "fts_redaction"})
VAZIA_OBRIGATORIA = frozenset({"proceeding", "decision", "decision_document", "theme", "run", "sync_state",
    "capture_marca", "decision_document_historico", "tentativa_assistida", "indice_federal", "carga_retencao",
    "cotejo_normas", "fts_decision", "fts_staging"})
SOMBRAS = frozenset(f"{fts}_{suffix}" for fts in ("fts_decision", "fts_staging", "fts_redaction")
    for suffix in ("data", "idx", "content", "docsize", "config"))
ESTRUTURAL = frozenset({"schema_version", "meta"}) | SOMBRAS

# Cada chave tem exatamente uma regra. camara_evidencias é a única opcional.
# A tabela é reproduzida na decisão 0146; nenhuma chave livre é admitida.
MANIFEST_RULES = {
    "recorte": "constante", "formato": "constante", "versao_pacote": "constante",
    "tabelas": "constante", "atribuicoes": "constante", "licenca_metadados": "constante",
    "autenticidade": "constante", "gerado_em": "forma",
    "fontes_incluidas": "recomputada", "esquema": "recomputada", "esquema_minimo": "recomputada",
    "capturas": "recomputada", "obras": "recomputada", "decisoes": "recomputada",
    "derived_version": "recomputada", "obras_ids": "recomputada", "obras_ids_sha256": "recomputada",
    "decisoes_ids_sha256": "recomputada", "hashes_blobs": "recomputada", "blob_sha256": "recomputada",
    "blobs_completos": "recomputada", "blob_refs": "recomputada", "db_sha256": "recomputada",
    "db_arquivo": "recomputada", "db_compactado": "recomputada", "inventario_colunas": "recomputada",
    "parser_version_por_capture": "recomputada", "cobertura_por_fonte": "recomputada",
    "camara_evidencias": "recomputada", "arquivos_sha256": "recomputada",
}


# (início inclusivo, fim exclusivo, bytes constantes ou regra recomputada).
# Cada byte do cabeçalho tem exatamente uma regra; tabela copiada na 0146.
HEADER_RULES = (
    (0, 16, b"SQLite format 3\0"), (16, 18, b"\x10\x00"),
    (18, 19, b"\x02"), (19, 20, b"\x02"), (20, 21, b"\0"),
    (21, 22, b"\x40"), (22, 23, b"\x20"), (23, 24, b"\x20"),
    (24, 28, b"\0\0\0\x01"), (28, 32, "paginas"),
    (32, 36, b"\0" * 4), (36, 40, b"\0" * 4), (40, 44, b"\0\0\0\x01"),
    (44, 48, b"\0\0\0\x04"), (48, 52, b"\0" * 4), (52, 56, b"\0" * 4),
    (56, 60, b"\0\0\0\x01"), (60, 64, b"\0" * 4), (64, 68, b"\0" * 4),
    (68, 72, b"\0" * 4), (72, 92, b"\0" * 20),
    (92, 96, b"\0\0\0\x01"), (96, 100, b"\0" * 4),
)


def _conferir_cabecalho(path):
    with path.open("rb") as stream:
        header = stream.read(100)
    for start, end, rule in HEADER_RULES:
        expected = (path.stat().st_size // 4096).to_bytes(4, "big") if rule == "paginas" else rule
        if header[start:end] != expected:
            raise ValueError(f"cabecalho:{start}")


def _esquema_fechado(conn, reference, origem):
    query = "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name,tbl_name,sql"
    actual = list(map(tuple, conn.execute(query)))
    expected = list(map(tuple, reference.execute(query)))
    if actual != expected:
        difference = sorted(set(actual) ^ set(expected), key=repr)
        raise ValueError("esquema:" + difference[0][1])
    for pragma in ("user_version", "application_id"):
        if conn.execute(f"PRAGMA {pragma}").fetchone()[0] != reference.execute(f"PRAGMA {pragma}").fetchone()[0]:
            raise ValueError("esquema:" + pragma)
    keys = {r[0] for r in conn.execute("SELECT key FROM meta")}
    ref_keys = {r[0] for r in reference.execute("SELECT key FROM meta")}
    # Derivados ausentes são estado legado alcançável; só esta chave pode faltar.
    if keys - ref_keys or ref_keys - keys - {"derived_version"}:
        raise ValueError("esquema:meta")
    for key in sorted(keys - {"derived_version"}):
        if tuple(conn.execute("SELECT value,typeof(value) FROM meta WHERE key=?", (key,)).fetchone()) != tuple(
                reference.execute("SELECT value,typeof(value) FROM meta WHERE key=?", (key,)).fetchone()):
            raise ValueError("esquema:meta")
    row = conn.execute("SELECT value,typeof(value) FROM meta WHERE key='derived_version'").fetchone()
    if row and (row[1] != "text" or not re.fullmatch(r"[0-9]{1,6}", row[0])):
        raise ValueError("esquema:derived_version")
    if origem is not None:
        from freoa_verifica import derivados
        if (int(row[0]) if row else None) != derivados.versao(origem):
            raise ValueError("esquema:derived_version")
    versions = {r[0] for r in reference.execute("SELECT version FROM schema_version")}
    if {r[0] for r in conn.execute("SELECT version FROM schema_version")} != versions:
        raise ValueError("esquema:schema_version")
    for version_type, applied, applied_type in conn.execute(
            "SELECT typeof(version),applied_at,typeof(applied_at) FROM schema_version"):
        if (version_type != "integer" or applied_type != "text"
                or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", applied)):
            raise ValueError("esquema:schema_version")


def _fechamento(conn):
    from freoa_verifica.snapshot import SNAPSHOT_TABLE_COLUMNS

    for table, where in filtros(conn).items():
        total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        included = conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}').fetchone()[0]
        if total != included:
            raise ValueError("fora_do_fechamento:" + table)
        for column in (r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')):
            if column in SNAPSHOT_TABLE_COLUMNS[table]:
                continue
            # Colunas não exportadas não estão no limite de conteúdo livre.
            # A única atual é procedencia, que nasce NULL na cópia nova.
            if (table, column) != ("capture", "procedencia"):
                raise ValueError("esquema:coluna_sem_regra:" + table + "." + column)
            if conn.execute('SELECT 1 FROM capture WHERE procedencia IS NOT NULL LIMIT 1').fetchone():
                raise ValueError("fora_do_fechamento:capture.procedencia")
    # A FTS não é coluna livre inventariada: o exportador a regenera, com
    # rowids sequenciais e rubrica NULL. Inclusive estes campos são conferidos.
    wanted = [(index, text, None, label, path) for index, (text, label, path) in enumerate(conn.execute(
        "SELECT r.text, COALESCE(w.label,w.number), p.path FROM redaction r "
        "JOIN provision p ON p.id=r.provision_id JOIN work w ON w.id=p.work_id ORDER BY r.id"), 1)]
    if list(conn.execute("SELECT rowid,text,rubrica,work_label,path FROM fts_redaction ORDER BY rowid")) != wanted:
        raise ValueError("fora_do_fechamento:fts_redaction")


def _descompactar_estrito(src, dest):
    """Um membro gzip; nenhum campo auxiliar livre fora de R4.8/R6.7."""
    try:
        with src.open("rb") as stream, dest.open("wb") as output:
            if src.suffix == ".gz":
                header = stream.read(10)
                if len(header) != 10 or header[:3] != b"\x1f\x8b\x08" or header[3] not in (0, 8):
                    raise ValueError("cabecalho")
                if header[3] == 8:
                    expected = src.with_suffix("").name.encode("latin-1") + b"\0"
                    if stream.read(len(expected)) != expected:
                        raise ValueError("nome")
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
            else:
                raise ValueError("extensao")
            crc, size = 0, 0
            while not decoder.eof:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    raise ValueError("truncado")
                plain = decoder.decompress(chunk)
                output.write(plain)
                crc = zlib.crc32(plain, crc)
                size += len(plain)
            # Ler no máximo nove bytes: basta um a mais para recusar.
            rest = decoder.unused_data + stream.read(9)
            if src.suffix == ".gz":
                if rest != struct.pack("<II", crc & 0xffffffff, size & 0xffffffff):
                    raise ValueError("cauda")
    except Exception as exc:
        raise ValueError("involucro:" + src.name) from exc


def _campos_manifesto(conn, destino, manifest, evidence):
    from freoa_verifica import acervo, snapshot, __version__
    from freoa_verifica.semente import load_corpus
    from freoa_verifica.connectors import camara_evidencias

    generated = manifest.get("gerado_em")
    if not isinstance(generated, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00", generated):
        raise ValueError("manifesto:gerado_em")
    # O stamp é obtido antes da exportação; gerado_em pode cair no dia seguinte.
    dated = [p.name for p in destino.iterdir() if p.is_file()
             and re.fullmatch(r"freoa-verifica-corpus-[0-9]{8}\.db", p.name)]
    if len(dated) != 1:
        raise ValueError("manifesto:db_arquivo")
    db_name = dated[0]
    compressed = [p.name for p in destino.iterdir() if p.is_file() and p.name == db_name + ".gz"]
    if len(compressed) != 1:
        raise ValueError("manifesto:db_compactado")
    hashes = [r[0] for r in conn.execute("SELECT DISTINCT sha256 FROM capture")]
    total = sum(int(conn.execute("SELECT size FROM capture WHERE sha256=? LIMIT 1", (h,)).fetchone()[0] or 0)
                for h in hashes)
    complete = total <= snapshot.BLOB_SIZE_LIMIT
    refs = []
    if not complete:
        for h in hashes:
            row = conn.execute("SELECT c.url,c.final_url,e.text_sha256,e.parser_version FROM capture c "
                               "LEFT JOIN extract e ON e.capture_id=c.id WHERE c.sha256=? LIMIT 1", (h,)).fetchone()
            refs.append(dict(zip(("sha256", "url", "final_url", "text_sha256", "parser_version", "modo"),
                                 (h, *row, "texto_somente"))))
    fields = acervo.manifest_fields(conn, snapshot._sha256_file(destino / db_name))
    schema = [r[0] for r in conn.execute("SELECT version FROM schema_version")]
    fields.update(recorte="legislacao", formato="freoa-verifica-snapshot-1", versao_pacote=__version__,
        tabelas=list(snapshot.SNAPSHOT_TABLE_COLUMNS), atribuicoes=load_corpus().get("atribuicoes") or {},
        licenca_metadados="CC-BY-4.0", autenticidade=snapshot.AUTHENTICITY_NOTE, gerado_em=generated,
        fontes_incluidas=sorted({r[0] for r in conn.execute("SELECT source_id FROM capture")}),
        esquema=schema, esquema_minimo=max(schema) if schema else 0,
        capturas=conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0],
        obras=conn.execute("SELECT COUNT(*) FROM work").fetchone()[0],
        hashes_blobs=sorted(hashes), blob_sha256={h: h for h in hashes}, blobs_completos=complete, blob_refs=refs,
        db_arquivo=db_name, db_compactado=compressed[0],
        inventario_colunas={t: list(cols) for t, cols in snapshot.SNAPSHOT_TABLE_COLUMNS.items() if t in filtros(conn)},
        parser_version_por_capture=snapshot._parser_versions(conn), cobertura_por_fonte=snapshot._cobertura(conn))
    if evidence:
        fields["camara_evidencias"] = {
            "arquivos": sorted("camara/" + n for n in evidence),
            "termos": sorted(m.group(1) for n in evidence if (m := camara_evidencias._PADROES["termo_corpo"].fullmatch(n))),
            "ativacoes": sorted(m.group(1) for n in evidence if (m := camara_evidencias._PADROES["ativacao"].fullmatch(n))),
        }
    files = {db_name, "verifica.sqlite3", compressed[0]} | {"camara/" + n for n in evidence}
    if complete:
        files |= {f"blobs/{h[:2]}/{h[2:4]}/{h}" for h in hashes}
    fields["arquivos_sha256"] = {n: snapshot._sha256_file(snapshot._safe_file(destino, n)) for n in sorted(files)}
    return fields


def _manifesto_fechado(conn, destino, manifest, evidence):
    from freoa_verifica import snapshot
    fields = _campos_manifesto(conn, destino, manifest, evidence)
    allowed = set(fields["arquivos_sha256"]) | {"MANIFEST.json", "MANIFEST.sha256", "SHA256SUMS"}
    directories = {parent.as_posix() for name in allowed for parent in Path(name).parents
                               if parent.as_posix() != "."}
    for path in destino.rglob("*"):
        name = path.relative_to(destino).as_posix()
        if path.is_symlink() or (name not in (directories if path.is_dir() else allowed)):
            raise ValueError("arquivo_fora_do_recorte:" + name)
    for key in sorted(set(manifest) | set(fields)):
        # JSON canônico distingue também bool/int e o tipo de cada valor aninhado.
        if key not in MANIFEST_RULES or key not in manifest or key not in fields or (
                snapshot.serializar_manifesto(manifest[key]) != snapshot.serializar_manifesto(fields[key])):
            raise ValueError("manifesto:" + key)
    raw = snapshot.serializar_manifesto(manifest)
    if (destino / "MANIFEST.json").read_bytes() != raw:
        raise ValueError("manifesto:serializacao")
    seal, sums = snapshot.serializar_lacres(raw, fields["arquivos_sha256"])
    for name, expected in (("MANIFEST.sha256", seal), ("SHA256SUMS", sums)):
        if (destino / name).read_bytes() != expected:
            raise ValueError("lacre:" + name)


def classificar(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    unknown = tables - COPIADA_FILTRADA - VAZIA_OBRIGATORIA - ESTRUTURAL
    if unknown:
        raise ValueError("tabela_nao_classificada:" + sorted(unknown)[0])
    return tables


def filtros(conn):
    """Fechamento por evidência de captura; não arrasta irm?os de fonte excluída."""
    classificar(conn)
    sources = {r[0] for r in conn.execute("SELECT id FROM source UNION SELECT source_id FROM capture")}
    unknown = sources - FONTES_DE_LEGISLACAO - FONTES_FORA_DO_RECORTE
    if unknown:
        raise ValueError("fonte_nao_classificada:" + sorted(unknown)[0])
    sources_sql = ",".join("'" + s + "'" for s in sorted(FONTES_DE_LEGISLACAO))
    cap = f"SELECT id FROM capture WHERE source_id IN ({sources_sql})"
    ext = f"SELECT id FROM extract WHERE capture_id IN ({cap})"
    occ = f"SELECT id FROM occurrence WHERE extract_id IN ({ext})"
    red = f"SELECT redaction_id FROM occurrence WHERE id IN ({occ})"
    prov = (f"WITH RECURSIVE supported(id) AS (SELECT provision_id FROM redaction WHERE id IN ({red}) "
            "UNION SELECT p.parent_id FROM provision p JOIN supported s ON p.id=s.id WHERE p.parent_id IS NOT NULL) "
            "SELECT id FROM supported")
    ed = f"SELECT edition_id FROM capture WHERE id IN ({cap})"
    work = (f"SELECT work_id FROM edition WHERE id IN ({ed}) UNION "
            f"SELECT work_id FROM parsed_document WHERE capture_id IN ({cap}) UNION "
            f"SELECT work_id FROM provision WHERE id IN ({prov})")
    return {
        "source": f"id IN (SELECT source_id FROM capture WHERE id IN ({cap}))",
        "capture": f"id IN ({cap})", "extract": f"id IN ({ext})",
        "work": f"id IN ({work})", "alias": f"work_id IN ({work})", "edition": f"id IN ({ed})",
        "provision": f"id IN ({prov})", "redaction": f"id IN ({red})",
        "occurrence": f"id IN ({occ})", "parsed_document": f"capture_id IN ({cap})",
        "work_year_issue": f"capture_id IN ({cap})", "work_status": f"captura_id IN ({cap})",
        "event": f"(evidence_occurrence_id IS NULL OR evidence_occurrence_id IN ({occ})) AND provision_id IN ({prov}) "
                 f"AND (redaction_id IS NULL OR redaction_id IN ({red})) "
                 f"AND (source_work_id IS NULL OR source_work_id IN ({work}))",
        "relation": f"from_edition IN ({ed}) AND to_edition IN ({ed}) AND (evidence_occurrence_id IS NULL OR evidence_occurrence_id IN ({occ}))",
    }


def abrir(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


def _exclusao(conn):
    tables = classificar(conn)
    for table in sorted(VAZIA_OBRIGATORIA & tables):
        if conn.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone():
            raise ValueError(table)
    for table, column in (("capture", "source_id"), ("source", "id")):
        if table in tables:
            for row in conn.execute(f'SELECT DISTINCT "{column}" FROM "{table}"'):
                if row[0] not in FONTES_DE_LEGISLACAO:
                    raise ValueError("fonte:" + str(row[0]))
    # Uma FTS vazia pode conservar segmentos apagados em suas tabelas-sombra.
    for fts in ("fts_decision", "fts_staging", "fts_redaction"):
        if fts not in tables:
            if tables & {f"{fts}_{suffix}" for suffix in ("data", "idx", "content", "docsize", "config")}:
                raise ValueError("sombra_orfa:" + fts)
            continue
        with sqlite3.connect(":memory:") as clean:
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (fts,)).fetchone()[0]
            if not sql.upper().startswith("CREATE VIRTUAL TABLE") or "USING fts5" not in sql:
                raise ValueError("fts_estrutura:" + fts)
            clean.execute(sql)
            if fts == "fts_redaction":
                supported = set(conn.execute(
                    "SELECT r.text, COALESCE(w.label,w.number), p.path FROM redaction r "
                    "JOIN provision p ON p.id=r.provision_id JOIN work w ON w.id=p.work_id"))
                for row in conn.execute("SELECT text,work_label,path FROM fts_redaction"):
                    if tuple(row) not in supported:
                        raise ValueError("fts_redaction_sem_redacao")
                columns = ["rowid", *[r[1] for r in conn.execute("PRAGMA table_info(fts_redaction)")]]
                quoted = ",".join('"' + c.replace('"', '""') + '"' for c in columns)
                values = list(conn.execute("SELECT rowid,* FROM fts_redaction ORDER BY rowid"))
                clean.executemany(f'INSERT INTO fts_redaction({quoted}) VALUES ({",".join("?" for _ in columns)})', values)
                clean.commit()
            for suffix in ("data", "idx", "content", "docsize", "config"):
                name = f"{fts}_{suffix}"
                schema = conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()
                if schema != clean.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone():
                    raise ValueError("sombra_estrutura:" + name)
                if list(conn.execute(f'SELECT * FROM "{name}"')) != list(clean.execute(f'SELECT * FROM "{name}"')):
                    raise ValueError(name)
    if conn.execute("PRAGMA freelist_count").fetchone()[0] != 0:
        raise ValueError("freelist_count")
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("integrity_check")


def _paginas_sem_residuos(path, conn):
    """Produz páginas com zeros fora das estruturas vivas, sem alterar o arquivo.

    Percorre páginas B-tree e overflow a partir das raízes do esquema. As células
    delimita os bytes vivos; lacunas, fragmentos e corpo de freeblocks são livres.
    Formato não reconhecido ou página não enumerada recusa (inclusive auto-vacuum).
    """
    size = conn.execute("PRAGMA page_size").fetchone()[0]
    count = conn.execute("PRAGMA page_count").fetchone()[0]
    if path.stat().st_size != size * count:
        raise ValueError("bytes_apos_banco")
    with path.open("rb") as stream:
        header = stream.read(100)
        if header[20] or any(header[72:92]) or int.from_bytes(header[52:56], "big"):
            raise ValueError("formato_fisico_nao_admitido")
        pending = [(n, None) for n in {1, *[r[0] for r in conn.execute(
            "SELECT rootpage FROM sqlite_master WHERE rootpage>0")]}]
        pages = set()
        while pending:
            number, overflow = pending.pop()
            if number in pages or not 1 <= number <= count:
                raise ValueError("pagina_fisica_invalida")
            pages.add(number)
            stream.seek((number - 1) * size)
            page = stream.read(size)
            used = bytearray(size)

            def mark(start, end):
                if not 0 <= start <= end <= size or any(used[start:end]):
                    raise ValueError("estrutura_fisica_invalida")
                used[start:end] = b"\x01" * (end - start)

            def integer(offset, length=2):
                return int.from_bytes(page[offset:offset + length], "big")

            def varint(offset):
                value = 0
                for i in range(9):
                    byte = page[offset + i]
                    if i == 8:
                        return (value << 8) | byte, offset + 9
                    value = (value << 7) | (byte & 127)
                    if byte < 128:
                        return value, offset + i + 1
                raise ValueError("varint_invalido")  # pragma: no cover

            if overflow is not None:
                payload = min(overflow, size - 4)
                mark(0, 4 + payload)
                if overflow > payload:
                    pending.append((integer(0, 4), overflow - payload))
                elif integer(0, 4):
                    raise ValueError("overflow_excedente")
            else:
                base = 100 if number == 1 else 0
                tag = page[base]
                if tag not in (2, 5, 10, 13):
                    raise ValueError("pagina_btree_invalida")
                start = base + (12 if tag in (2, 5) else 8)
                cells = integer(base + 3)
                mark(0, start + 2 * cells)
                if tag in (2, 5):
                    pending.append((integer(base + 8, 4), None))
                for i in range(cells):
                    cell = integer(start + 2 * i)
                    if tag in (2, 5):
                        pending.append((integer(cell, 4), None))
                    end = cell + (4 if tag in (2, 5) else 0)
                    amount, end = varint(end)
                    if tag != 5:
                        if tag == 13:
                            _, end = varint(end)  # rowid
                        maximum = size - 35 if tag == 13 else ((size - 12) * 64 // 255) - 23
                        minimum = ((size - 12) * 32 // 255) - 23
                        local = amount
                        if amount > maximum:
                            local = minimum + (amount - minimum) % (size - 4)
                            if local > maximum:
                                local = minimum
                        end += local
                        if amount > maximum:
                            pending.append((integer(end, 4), amount - local))
                            end += 4
                    mark(cell, end)
                free = integer(base + 1)
                while free:
                    mark(free, free + 4)  # apenas próximo bloco e tamanho
                    free = integer(free)
            yield number, page, bytes(value if live else 0 for value, live in zip(page, used))
        if len(pages) != count:
            raise ValueError("pagina_nao_classificada")


def _conferir_bytes_livres(path, conn):
    for number, original, clean in _paginas_sem_residuos(path, conn):
        if original != clean:
            raise ValueError(f"residuo_fisico:pagina:{number}")


def limpar_espaco_livre(path):
    """Somente na fabricação da cópia: VACUUM conserva ponteiros de células antigas.

    Na conferência, somente a cópia regravada passa por esta função;
    bytes recebidos são conferidos, não corrigidos.
    """
    conn = abrir(path)
    try:
        with Path(path).open("r+b") as output:
            for number, original, clean in _paginas_sem_residuos(Path(path), conn):
                if original != clean:
                    output.seek((number - 1) * len(clean))
                    output.write(clean)
    finally:
        conn.close()


@contextmanager
def _temporario():
    # mkdir herda ACL no Windows; TemporaryDirectory usa ACL privada incompat?vel com o sandbox.
    path = Path(tempfile.gettempdir()) / ("fv-recorte-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)


def _entradas_regulares(destino):
    """Enumera sem seguir links ou junções, antes de ler evidências do pacote."""
    entries = []
    pending = list(destino.iterdir())
    while pending:
        path = pending.pop()
        name = path.relative_to(destino).as_posix()
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
            raise ValueError("arquivo_fora_do_recorte:" + name)
        entries.append(path)
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())
    ancestors = {parent for path in entries if path.is_file() for parent in path.parents}
    for path in entries:
        if path.is_dir() and path not in ancestors:
            raise ValueError("arquivo_fora_do_recorte:" + path.relative_to(destino).as_posix())
    return entries


def conferir_recorte(destino, origem_conn=None, *, manifest=None):
    """Exige R4 e R6: banco idêntico à regravação lógica canônica e gzip estrito.

    Nenhum byte físico do banco é livre; só a completude depende da origem.

    Bancos recebidos são imutáveis. Referência e descompressão ficam em temporário
    fora do home. Nada é corrigido ou normalizado no pacote conferido.
    """
    from freoa_verifica import snapshot
    from freoa_verifica.connectors import camara_evidencias

    destino = Path(destino)
    manifest = manifest if manifest is not None else json.loads((destino / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest.get("recorte") != "legislacao":
        raise ValueError("manifesto_recorte")
    if type(manifest.get("decisoes")) is not int or manifest["decisoes"] != 0:
        raise ValueError("manifesto_decisoes")
    if not isinstance(manifest.get("db_compactado"), str) or not manifest["db_compactado"].endswith(".gz"):
        raise ValueError("involucro:" + str(manifest.get("db_compactado")))
    names = {manifest["db_arquivo"], "verifica.sqlite3", manifest["db_compactado"]}
    if len(names) != 3:
        raise ValueError("manifesto:db_arquivo")
    entries = _entradas_regulares(destino)
    evidence = camara_evidencias.preparar(destino, manifest)
    allowed = names | {"MANIFEST.json", "MANIFEST.sha256", "SHA256SUMS"} | {"camara/" + n for n in evidence}
    for path in entries:
        if path.is_file():
            name = path.relative_to(destino).as_posix()
            if name not in allowed and not name.startswith("blobs/"):
                raise ValueError("arquivo_fora_do_recorte:" + name)
    expected = filtros(origem_conn) if origem_conn is not None else None
    baseline = None
    digests = []
    with _temporario() as temporary, closing(snapshot.connect(temporary / "reference.db")) as reference:
        for index, name in enumerate(sorted(names)):
            path = snapshot._safe_file(destino, name)
            if name == manifest["db_compactado"]:
                plain = Path(temporary) / f"{index}.db"
                _descompactar_estrito(path, plain)
                path = plain
            conn = abrir(path)
            try:
                _exclusao(conn)
                _conferir_bytes_livres(path, conn)
                _esquema_fechado(conn, reference, origem_conn)
                _fechamento(conn)
                _conferir_cabecalho(path)
                digests.append(snapshot._sha256_file(path))
                tables = classificar(conn)
                hashes = {r[0] for r in conn.execute("SELECT sha256 FROM capture")} if "capture" in tables else set()
                rows = {t: sorted(map(tuple, conn.execute(f'SELECT * FROM "{t}"')), key=repr)
                        for t in sorted(COPIADA_FILTRADA & tables)}
                if baseline is not None and rows != baseline:
                    raise ValueError("bancos_divergentes")
                baseline = rows
                for blob in (destino / "blobs").rglob("*"):
                    if blob.is_file() and (blob.name not in hashes or snapshot._sha256_file(blob) != blob.name):
                        raise ValueError("blob_fora_do_recorte")
                    if blob.is_file() and blob.relative_to(destino).as_posix() != f"blobs/{blob.name[:2]}/{blob.name[2:4]}/{blob.name}":
                        raise ValueError("arquivo_fora_do_recorte:" + blob.relative_to(destino).as_posix())
                for ref in manifest.get("blob_refs", []):
                    if ref.get("sha256") not in hashes:
                        raise ValueError("blob_ref_fora_do_recorte")
                if set(manifest.get("hashes_blobs", [])) - hashes or set(manifest.get("blob_sha256", {})) - hashes:
                    raise ValueError("manifesto_blobs")
                if expected is not None:
                    for table, where in expected.items():
                        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
                        original_cols = {r[1] for r in origem_conn.execute(f'PRAGMA table_info("{table}")')}
                        cols = [c for c in cols if c in original_cols and c in snapshot.SNAPSHOT_TABLE_COLUMNS[table]]
                        select = ','.join('"' + c + '"' for c in cols)
                        actual = sorted(map(tuple, conn.execute(f'SELECT {select} FROM "{table}"')), key=repr)
                        wanted = sorted(map(tuple, origem_conn.execute(f'SELECT {select} FROM "{table}" WHERE {where}')), key=repr)
                        if actual != wanted:
                            raise ValueError("completude:" + table)
            finally:
                conn.close()
        # Depois de todas as conferências por banco: preserva os detalhes da r3.
        if len(set(digests)) != 1 or digests[0] != manifest.get("db_sha256"):
            raise ValueError("manifesto:db_sha256")
        with closing(abrir(snapshot._safe_file(destino, manifest["db_arquivo"]))) as conn:
            try:
                rewritten = temporary / "canonico.db"
                snapshot.construir_banco_recorte(conn, rewritten, filtros(conn))
                if snapshot._sha256_file(rewritten) != manifest["db_sha256"]:
                    raise ValueError("forma_canonica:banco")
            except (sqlite3.Error, UnicodeError, ValueError, OSError) as exc:
                raise ValueError("forma_canonica:banco") from exc
            _manifesto_fechado(conn, destino, manifest, evidence)
