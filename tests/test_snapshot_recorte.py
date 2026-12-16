"""Recorte 0146: captura real de legislação e decisões sintéticas de test_r11.seed."""
import json
import sqlite3
import tarfile
import hashlib
import shutil
import sys
import gzip
import struct
from contextlib import closing

import pytest

from freoa_verifica import snapshot
from freoa_verifica.service import Verifica
from tests.test_r11 import hashes, seed, reseal, route
from tests.test_proveniencia_120 import pin


# Sintéticas: cada variante tem sentinela própria; capturas reais ficam intactas.
CANON_SQL = {
    "view": "CREATE VIEW SENT_view AS SELECT 'SENT_view'",
    "column": "ALTER TABLE work ADD COLUMN query_residue TEXT DEFAULT 'SENT_column'",
    "trigger": "CREATE TRIGGER SENT_trigger AFTER INSERT ON work BEGIN SELECT 'SENT_trigger'; END",
    "index": "CREATE INDEX SENT_index ON work(label)",
    "sql": "PRAGMA writable_schema=ON; UPDATE sqlite_master SET sql=replace(sql,'id TEXT PRIMARY KEY','id TEXT PRIMARY KEY CHECK (1 /* SENT_sql */)') WHERE name='work'",
    "user_version": "PRAGMA user_version=7251",
    "application_id": "PRAGMA application_id=7252",
    "meta": "INSERT INTO meta VALUES ('SENT_meta','SENT_meta')",
    "derived": "UPDATE meta SET value='SENT_derived' WHERE key='derived_version'",
    "applied": "UPDATE schema_version SET applied_at='SENT_applied'",
    "version": "INSERT INTO schema_version(version) VALUES (7253)",
    "work": "INSERT INTO work(id,jurisdiction,authority,kind,number,year) VALUES ('SENT_work','BR','STJ','acordao','SENT_work',2026)",
    "redaction": "INSERT INTO redaction(id,provision_id,text,text_sha256) SELECT 'SENT_redaction',id,'SENT_redaction','SENT_redaction' FROM provision LIMIT 1",
    "provision": "INSERT INTO provision(id,work_id,path) SELECT 'SENT_provision',id,'SENT_provision' FROM work LIMIT 1",
    "alias": "INSERT INTO alias(id,work_id,scheme,value) VALUES ('SENT_alias','SENT_alias','SENT_alias','SENT_alias')",
    "edition": "INSERT INTO edition(id,work_id,kind) SELECT 'SENT_edition',id,'SENT_edition' FROM work LIMIT 1",
    "source": "INSERT INTO source(id,authority,profile,hosts_json) VALUES ('senado','SENT_source','test','[]')",
    "event": "INSERT INTO event(id,provision_id,kind,state) VALUES ('SENT_event','SENT_event','revogacao','declared')",
    "null_edition": "UPDATE capture SET edition_id=NULL; INSERT INTO edition(id,work_id,kind) SELECT 'SENT_null_edition',id,'SENT_null_edition' FROM work LIMIT 1",
    "fts_redaction": "INSERT INTO fts_redaction(rowid,text,work_label,path) SELECT 7254,text,work_label,path FROM fts_redaction LIMIT 1",
    "fts_rubrica": "UPDATE fts_redaction SET rubrica='SENT_fts_rubrica'",
    "capture_procedencia": "UPDATE capture SET procedencia='SENT_capture_procedencia'",
}
CANON_VARIANTS = [*CANON_SQL, "alias_bytes", "compressed_bytes", "zst_before", "zst_after",
    "zst_tail", "zst_double", "gz_name", "gz_comment", "gz_extra", "gz_double", "gz_tail",
    "extra_db", "blob_path", "loose", "loose_dir", "key", "time", "attribution", "license", "json_space",
    "json_duplicate", "sums_line", "manifest_digest"]


def canonical_reason(variant):
    if variant in list(CANON_SQL)[:11]:
        return "esquema:"
    if variant in CANON_SQL:
        table = {"null_edition": "edition", "fts_rubrica": "fts_redaction",
                 "capture_procedencia": "capture.procedencia"}.get(variant, variant)
        return "fora_do_fechamento:" + table
    if variant.startswith(("gz_", "zst_")):
        return "involucro:"
    if variant in {"extra_db", "blob_path", "loose", "loose_dir"}:
        return "arquivo_fora_do_recorte:"
    if variant in {"sums_line", "manifest_digest"}:
        return "lacre:"
    return "manifesto:"


def seal_canonical(directory, manifest):
    """Relacra independentemente do exportador, preservando a mutação em estudo."""
    manifest["arquivos_sha256"] = {
        p.relative_to(directory).as_posix(): snapshot._sha256_file(p)
        for p in directory.rglob("*") if p.is_file()
        and p.name not in {"MANIFEST.json", "MANIFEST.sha256", "SHA256SUMS"}}
    manifest["db_sha256"] = snapshot._sha256_file(directory / manifest["db_arquivo"])
    raw = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    (directory / "MANIFEST.json").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    (directory / "MANIFEST.sha256").write_bytes((digest + "\n").encode())
    sums = {**manifest["arquivos_sha256"], "MANIFEST.json": digest}
    (directory / "SHA256SUMS").write_bytes("".join(f"{v}  {k}\n" for k, v in sorted(sums.items())).encode())


def contaminate_canonical(directory, variant):
    from freoa_verifica.snapshot_recorte import limpar_espaco_livre
    manifest = json.loads((directory / "MANIFEST.json").read_bytes())
    dated = directory / manifest["db_arquivo"]
    alias = directory / "verifica.sqlite3"
    compressed = directory / manifest["db_compactado"]
    if variant in CANON_SQL:
        with closing(sqlite3.connect(dated)) as conn:
            triggers = []
            if variant in {"null_edition", "capture_procedencia"}:
                triggers = conn.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall()
                for name, _ in triggers:
                    conn.execute(f'DROP TRIGGER "{name}"')
            conn.executescript(CANON_SQL[variant])
            if variant in {"fts_redaction", "fts_rubrica"}:
                rows = conn.execute("SELECT rowid,* FROM fts_redaction ORDER BY rowid").fetchall()
                sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='fts_redaction'").fetchone()[0]
                conn.execute("DROP TABLE fts_redaction")
                conn.execute(sql)
                conn.executemany("INSERT INTO fts_redaction(rowid,text,rubrica,work_label,path) VALUES (?,?,?,?,?)", rows)
            for _, sql in triggers:
                conn.execute(sql)
            conn.commit()
            conn.execute("VACUUM")
        limpar_espaco_livre(dated)
        r6_normalize_header(dated)
        shutil.copyfile(dated, alias)
        snapshot._compress(dated, dated)
    elif variant in {"alias_bytes", "compressed_bytes"}:
        # Timestamp estrutural válido: bytes diferentes, mesmas linhas filtradas.
        from freoa_verifica.snapshot_recorte import abrir
        data = bytearray(dated.read_bytes())
        with closing(abrir(dated)) as conn:
            applied = conn.execute("SELECT applied_at FROM schema_version LIMIT 1").fetchone()[0].encode()
        offset = data.index(applied)
        data[offset:offset+4] = b"1999" if applied[:4] != b"1999" else b"2000"
        alias.write_bytes(data)
        if variant == "compressed_bytes":
            snapshot._compress(alias, dated)
            shutil.copyfile(dated, alias)
    elif variant.startswith("zst_"):
        skipped = b"\x50\x2a\x4d\x18" + struct.pack("<I", len(variant)) + variant.encode()
        compressed.unlink()
        manifest["db_compactado"] = dated.name + ".zst"
        compressed = directory / manifest["db_compactado"]
        data = bytes.fromhex("28b52ffd2000010000")
        data = {"zst_before": skipped + data, "zst_after": data + skipped,
                "zst_tail": data + b"SENT_zst_tail", "zst_double": data + data}[variant]
        compressed.write_bytes(data)
    elif variant.startswith("gz_"):
        data = compressed.read_bytes()
        end = data.index(b"\0", 10) + 1 if data[3] & 8 else 10
        body = data[end:]
        header = bytearray(data[:10])
        header[3] = {"gz_name": 8, "gz_comment": 16, "gz_extra": 4}.get(variant, 0)
        extra = {"gz_name": b"SENT_gz_name\0", "gz_comment": b"SENT_gz_comment\0",
                 "gz_extra": b"\x0d\0SENT_gz_extra"}.get(variant, b"")
        data = bytes(header) + extra + body
        if variant == "gz_double":
            data += gzip.compress(b"", mtime=0)
        if variant == "gz_tail":
            data += b"SENT_gz_tail"
        compressed.write_bytes(data)
    elif variant == "extra_db":
        shutil.copyfile(dated, directory / "SENT_extra.db")
    elif variant == "blob_path":
        blob = next(p for p in (directory / "blobs").rglob("*") if p.is_file())
        target = directory / "blobs/SENT_blob_path" / blob.name
        target.parent.mkdir()
        shutil.copyfile(blob, target)
    elif variant == "loose":
        (directory / "SENT_loose").write_bytes(b"SENT_loose")
    elif variant == "loose_dir":
        (directory / "SENT_loose_dir").mkdir()
    elif variant in {"key", "time", "attribution", "license"}:
        key = {"key": "SENT_key", "time": "gerado_em", "attribution": "atribuicoes", "license": "licenca_metadados"}[variant]
        manifest[key] = "SENT_" + variant
    seal_canonical(directory, manifest)
    if variant in {"json_space", "json_duplicate"}:
        path = directory / "MANIFEST.json"
        raw = path.read_bytes()
        raw = raw + b" " if variant == "json_space" else raw.replace(b"{", b'{"recorte":"legislacao",', 1)
        path.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        (directory / "MANIFEST.sha256").write_bytes((digest + "\n").encode())
        sums = {**manifest["arquivos_sha256"], "MANIFEST.json": digest}
        (directory / "SHA256SUMS").write_bytes("".join(f"{v}  {k}\n" for k, v in sorted(sums.items())).encode())
    if variant == "sums_line":
        path = directory / "SHA256SUMS"
        path.write_bytes(path.read_bytes() + b"SENT_sums_line\n")
    if variant == "manifest_digest":
        (directory / "MANIFEST.sha256").write_bytes(b"SENT_manifest_digest")


def canonical_format(monkeypatch, variant):
    if variant.startswith("gz_") or variant == "gz":
        monkeypatch.setitem(sys.modules, "zstandard", None)
    elif variant.startswith("zst"):
        monkeypatch.setitem(sys.modules, "zstandard", None)


@pytest.mark.parametrize("variant", CANON_VARIANTS)
@pytest.mark.parametrize("exporting", [False, True])
def test_canonical_closed_package(verifica_populada, tmp_path, monkeypatch, variant, exporting):
    from freoa_verifica import snapshot_recorte
    canonical_format(monkeypatch, variant)
    source, _, _ = verifica_populada
    original = snapshot_recorte.conferir_recorte
    dest = tmp_path / ("out.tar.gz" if exporting else "export")
    if exporting:
        def tamper(directory, conn):
            contaminate_canonical(directory, variant)
            return original(directory, conn)
        monkeypatch.setattr(snapshot_recorte, "conferir_recorte", tamper)
        result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
        assert result["status"] == "erro", result
        assert result["motivo"].startswith("recorte_violado:"), result
        assert result["motivo"].startswith("recorte_violado:" + canonical_reason(variant)), result
        assert not dest.exists()
        assert not list(tmp_path.rglob("fv-export-*"))
    else:
        assert snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")["status"] == "ok"
        contaminate_canonical(dest, variant)
        before = hashes(dest)
        result = snapshot._exigir_recorte_oficial(dest, json.loads((dest / "MANIFEST.json").read_bytes()))
        assert result is not None, variant
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        assert result["detalhe"].startswith(canonical_reason(variant)), result
        assert hashes(dest) == before


@pytest.mark.parametrize("variant", ["view", "meta", "work", "zst_after", "key"])
@pytest.mark.parametrize("mode", ["file", "url", "release"])
@pytest.mark.parametrize("accept", [False, True])
def test_canonical_install_refusal(verifica_populada, tmp_path, monkeypatch, variant, mode, accept):
    canonical_format(monkeypatch, variant)
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    contaminate_canonical(export, variant)
    origin = route(export, mode, tmp_path, monkeypatch)
    pin(monkeypatch, tmp_path / "freoa-verifica-snapshot-test.tar.gz")
    with Verifica(tmp_path / "target") as target:
        for key in ("one", "two", "three"):
            seed(target, key)
        target.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashes(target.home)
        transient = {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}
        rows = list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id")))
        staging = snapshot._new_staging
        def guarded(**kw):
            assert kw["prefix"] != "fv-snap-"
            return staging(**kw)
        monkeypatch.setattr(snapshot, "_new_staging", guarded)
        monkeypatch.setattr(snapshot, "_restore_stj_ementas", lambda *a: pytest.fail("restoration before refusal"))
        monkeypatch.setattr(snapshot.os, "replace", lambda *a: pytest.fail("swap before refusal"))
        result = snapshot.install_snapshot(target, None if mode == "url" else origin,
            url=origin if mode == "url" else None, aceitar_nao_vinculado=accept)
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        assert hashes(target.home) == before
        assert {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()} == transient
        assert list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id"))) == rows
        assert target.conn.execute("SELECT count(*) FROM decision").fetchone()[0] == 3
        assert target.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not list(tmp_path.rglob("fv-snap-*"))


@pytest.mark.parametrize("codec", ["zst", "gz"])
@pytest.mark.parametrize("mode", ["file", "url", "release"])
@pytest.mark.parametrize("local_decisions", [0, 3])
def test_canonical_legitimate(verifica_populada, tmp_path, monkeypatch, codec, mode, local_decisions):
    canonical_format(monkeypatch, codec)
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    if codec == "zst":
        r6_contaminate(export, "zst_plain")
    origin = route(export, mode, tmp_path, monkeypatch)
    pin(monkeypatch, tmp_path / "freoa-verifica-snapshot-test.tar.gz")
    with Verifica(tmp_path / "target") as target:
        for key in range(local_decisions):
            seed(target, str(key))
        rows = {t: list(map(tuple, target.conn.execute(f"SELECT * FROM {t}"))) for t in ("decision", "decision_document")}
        blobs = hashes(target.home / "blobs")
        result = snapshot.install_snapshot(target, None if mode == "url" else origin, url=origin if mode == "url" else None)
        if codec == "zst":
            assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
            assert result["detalhe"].startswith("involucro:"), result
        else:
            assert result["status"] == "ok", result
            assert result["vinculado"] is (local_decisions == 0)
        for table, values in rows.items():
            assert list(map(tuple, target.conn.execute(f"SELECT * FROM {table}"))) == values
        assert all(hashes(target.home / "blobs")[k] == v for k, v in blobs.items())
        assert len(target.pesquisar_jurisprudencia("acionista", tribunais=["stj"])["itens"]) == local_decisions


def test_canonical_manifest_rule_coverage(verifica_populada, tmp_path):
    from freoa_verifica import snapshot_recorte
    source, _, _ = verifica_populada
    dest = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")["status"] == "ok"
    manifest = json.loads((dest / "MANIFEST.json").read_bytes())
    rules = snapshot_recorte.MANIFEST_RULES
    assert set(manifest) == set(rules) - {"camara_evidencias"}
    assert all(value in {"recomputada", "constante", "forma"} for value in rules.values())


SHADOWS = [f"{fts}_{suffix}" for fts in ("fts_decision", "fts_staging", "fts_redaction")
           for suffix in ("data", "idx", "content", "docsize", "config")]
R3_VARIANTS = [*("orphan:" + n for n in SHADOWS), "page_gap", "sql_deleted", "trailer",
               "camara_extra", "camara_listed", "camara_unlisted", "camara_invalid"]


def contaminate_r3(export, variant, tmp_path, bank="alias", *, all_shadows=True):
    """Mutações sintéticas de privacidade, geradas aqui; nenhuma captura real é editada."""
    if variant.startswith("orphan:") and all_shadows:
        for target in ("dated", "alias", "compressed"):
            contaminate_r3(export, variant, tmp_path, target, all_shadows=False)
        return
    manifest_path = export / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if variant.startswith("camara_"):
        name = "camara/consulta-tribunal.txt"
        if variant == "camara_invalid":
            name = "camara/obtencoes.jsonl"
        path = export / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"SENTINELA_CONSULTA_NOME_PARTE")
        if variant != "camara_unlisted":
            manifest["arquivos_sha256"][name] = snapshot._sha256_file(path)
        if variant in ("camara_listed", "camara_invalid", "camara_unlisted"):
            manifest["camara_evidencias"] = {"arquivos": [] if variant == "camara_unlisted" else [name]}
    else:
        path = export / ("verifica.sqlite3" if bank == "alias" else manifest["db_arquivo"])
        if bank == "compressed":
            path = tmp_path / "physical.db"
            snapshot._decompress_to(export / manifest["db_compactado"], path)
        with sqlite3.connect(path) as conn:
            if variant.startswith("orphan:"):
                name = variant.split(":")[1]
                conn.execute(f"DROP TABLE {name.rsplit('_', 1)[0]}")
                conn.execute(f"CREATE TABLE {name}(residuo TEXT)")
                conn.execute(f"INSERT INTO {name} VALUES ('SENTINELA_PARTE')")
                conn.commit()
                conn.execute("VACUUM")
            elif variant == "sql_deleted":
                conn.execute("PRAGMA secure_delete=OFF")
                conn.execute("INSERT INTO decision(id,court,kind) VALUES ('SENTINELA_PARTE','STJ','acordao')")
                conn.execute("DELETE FROM decision")
            root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name='decision'").fetchone()[0]
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.close()
        data = path.read_bytes()
        if variant == "page_gap":
            offset = (root - 1) * page_size + 16
            data = data[:offset] + b"SENTINELA_PARTE" + data[offset + len(b"SENTINELA_PARTE"):]
        elif variant == "trailer":
            data += b"SENTINELA_PARTE"
        path.write_bytes(data)
        with sqlite3.connect(path) as check:
            assert check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert check.execute("PRAGMA freelist_count").fetchone()[0] == 0
        check.close()
        if bank == "compressed":
            snapshot._compress(path, export / manifest["db_arquivo"])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    reseal(export)


@pytest.mark.parametrize("variant", R3_VARIANTS)
def test_r3_export_rejects_residue(verifica_populada, tmp_path, monkeypatch, variant):
    from freoa_verifica import snapshot_recorte
    original = snapshot_recorte.conferir_recorte
    def tamper(destino, conn):
        contaminate_r3(destino, variant, tmp_path)
        return original(destino, conn)
    monkeypatch.setattr(snapshot_recorte, "conferir_recorte", tamper)
    source, _, _ = verifica_populada
    dest = tmp_path / "out.tar.gz"
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result["status"] == "erro", result
    assert result["motivo"].startswith("recorte_violado:"), result
    assert not dest.exists()
    assert not list(tmp_path.rglob("fv-export-*"))


@pytest.mark.parametrize("variant", R3_VARIANTS)
@pytest.mark.parametrize("bank", ["dated", "alias", "compressed"])
def test_r3_official_gate_reads_every_bank(verifica_populada, tmp_path, variant, bank):
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    contaminate_r3(export, variant, tmp_path, bank)
    before = hashes(export)
    manifest = json.loads((export / "MANIFEST.json").read_text(encoding="utf-8"))
    result = snapshot._exigir_recorte_oficial(export, manifest)
    assert result is not None
    assert result["motivo"] == "snapshot_oficial_fora_do_recorte"
    assert hashes(export) == before
    assert not list(export.rglob("*-wal")) and not list(export.rglob("*-shm"))


@pytest.mark.parametrize("variant", ["page_gap", "orphan:fts_decision_data"])
@pytest.mark.parametrize("mode", ["file", "url", "release"])
@pytest.mark.parametrize("accept", [False, True])
def test_r3_install_refuses_before_home(verifica_populada, tmp_path, monkeypatch, variant, mode, accept):
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    contaminate_r3(export, variant, tmp_path)
    origin = route(export, mode, tmp_path, monkeypatch)
    pin(monkeypatch, tmp_path / "freoa-verifica-snapshot-test.tar.gz")
    with Verifica(tmp_path / "target") as target:
        for key in ("one", "two", "three"):
            seed(target, key)
        before = hashes(target.home)
        monkeypatch.setattr(snapshot, "_restore_stj_ementas", lambda *a: pytest.fail("reconstruction before refusal"))
        monkeypatch.setattr(snapshot.os, "replace", lambda *a: pytest.fail("swap before refusal"))
        result = snapshot.install_snapshot(target, None if mode == "url" else origin,
            url=origin if mode == "url" else None, aceitar_nao_vinculado=accept)
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        assert hashes(target.home) == before
        assert target.conn.execute("SELECT count(*) FROM decision").fetchone()[0] == 3
        assert target.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not list(tmp_path.rglob("fv-snap-*"))


@pytest.mark.parametrize("page_size", [512, 4096, 65536])
def test_physical_layout_preserves_cells_indexes_and_overflow(tmp_path, page_size):
    from freoa_verifica import snapshot_recorte as recorte
    from contextlib import closing
    path = tmp_path / "layout.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA page_size={page_size}")
        conn.execute("CREATE TABLE work(id INTEGER PRIMARY KEY, text TEXT)")
        conn.execute("CREATE INDEX text_index ON work(text)")
        rows = [(i, str(i) + "a" * (page_size + 100)) for i in range(-10, 80)]
        conn.executemany("INSERT INTO work VALUES (?,?)", rows)
        conn.commit()
        conn.execute("VACUUM")
    recorte.limpar_espaco_livre(path)
    with closing(recorte.abrir(path)) as conn:
        recorte._conferir_bytes_livres(path, conn)
        assert conn.execute("SELECT * FROM work ORDER BY id").fetchall() == rows
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_export_filters_bytes_and_preserves_legislation(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    seed(source, "SENTINELAPARTEXYZ")
    source.conn.execute("INSERT INTO proceeding(id,cnj_number) VALUES ('excluded-proceeding','SENTINELACNJ')")
    source.conn.execute("INSERT INTO theme(id,title,thesis) VALUES ('excluded-theme','SENTINELATEMA','SENTINELATESE')")
    source.conn.execute("INSERT INTO source(id,authority,profile,hosts_json) VALUES ('cvm_colegiado','CVM','test','[]')")
    from freoa_verifica.store import blobs
    cvm_body = b"SENTINELACVM"
    cvm_hash = blobs.put_blob(cvm_body, home=source.home)
    columns = [r[1] for r in source.conn.execute("PRAGMA table_info(capture)")]
    row = dict(zip(columns, source.conn.execute("SELECT * FROM capture WHERE source_id='stj'").fetchone()))
    row.update(id="excluded-cvm", source_id="cvm_colegiado", url="https://example.invalid/cvm", sha256=cvm_hash, size=len(cvm_body))
    source.conn.execute("INSERT INTO capture (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")", list(row.values()))
    source.conn.execute("INSERT INTO run(id,request_hash,request_json) VALUES ('query','hash','SENTINELAPARTEXYZ')")
    source.conn.commit()
    excluded = source.conn.execute("SELECT id,sha256 FROM capture WHERE source_id='stj'").fetchone()
    dest = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result["status"] == "ok", result
    manifest = json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["recorte"] == "legislacao"
    assert manifest["decisoes"] == 0
    assert manifest["fontes_incluidas"] == ["planalto"]
    from freoa_verifica.snapshot_recorte import abrir
    from contextlib import closing
    for name in (manifest["db_arquivo"], "verifica.sqlite3", manifest["db_compactado"]):
        path = dest / name
        if name == manifest["db_compactado"]:
            path = tmp_path / "uncompressed.db"
            snapshot._decompress_to(dest / name, path)
        with closing(abrir(path)) as conn:
            for table in ("decision", "decision_document", "proceeding", "theme", "run", "sync_state", "fts_decision", "fts_staging"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
            assert conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 1
            assert conn.execute("SELECT count(*) FROM fts_redaction WHERE fts_redaction MATCH 'alienacao'").fetchone()[0] > 0
            for table in ("work", "provision", "redaction", "event"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == source.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    archive = tmp_path / "snap.tar.gz"
    snapshot.pack_snapshot(dest, archive)
    contents = [p.read_bytes() for p in dest.rglob("*") if p.is_file()]
    with tarfile.open(archive) as tar:
        contents += [tar.extractfile(m).read() for m in tar if m.isfile()]
    contents.append((tmp_path / "uncompressed.db").read_bytes())
    for body in contents:
        for text in ("SENTINELAPARTEXYZ", "SENTINELACNJ", "SENTINELATEMA", "SENTINELATESE", "SENTINELACVM", "excluded-cvm", cvm_hash, *excluded):
            for encoding in ("utf-8", "utf-16le", "utf-16be"):
                assert text.encode(encoding) not in body


@pytest.mark.parametrize("accept", [False, True])
@pytest.mark.parametrize("mode", ["file", "url", "release"])
def test_official_complete_refused_before_staging(tmp_path, monkeypatch, accept, mode):
    export = tmp_path / "export"
    with Verifica(tmp_path / "source") as source:
        seed(source, "incoming")
        assert snapshot.export_snapshot(source.conn, source.home, export)["status"] == "ok"
    origin = route(export, mode, tmp_path, monkeypatch)
    archive = tmp_path / "freoa-verifica-snapshot-test.tar.gz"
    pin(monkeypatch, archive)
    with Verifica(tmp_path / "target") as target:
        for key in ("one", "two", "three"):
            seed(target, key)
        target.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashes(target.home)
        monkeypatch.setattr(snapshot, "_restore_stj_ementas", lambda *a: pytest.fail("reconstruction before refusal"))
        monkeypatch.setattr(snapshot.os, "replace", lambda *a: pytest.fail("swap before refusal"))
        before_transient = {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}
        rows = list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id")))
        new_staging = snapshot._new_staging
        def staging(**kw):
            assert kw["prefix"] != "fv-snap-"
            return new_staging(**kw)
        monkeypatch.setattr(snapshot, "_new_staging", staging)
        result = snapshot.install_snapshot(target, None if mode == "url" else origin,
            url=origin if mode == "url" else None, aceitar_nao_vinculado=accept)
        assert result["status"] == "erro"
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte"
        assert hashes(target.home) == before
        assert before_transient == {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}
        assert rows == list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id")))
        assert target.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert target.conn.execute("SELECT count(*) FROM decision").fetchone()[0] == 3
        assert not list(target.home.rglob("*.bak-*"))
        assert not list(tmp_path.rglob("fv-snap-*"))


def test_unknown_source_closed(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    source.conn.execute("UPDATE source SET id='unknown' WHERE id='stj'")
    source.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('unknown','x','x','[]')")
    source.conn.commit()
    result = snapshot.export_snapshot(source.conn, source.home, tmp_path / "export", recorte="legislacao")
    assert result == {"status": "erro", "motivo": "fonte_nao_classificada:unknown"}


def clone_capture(conn):
    columns = [r[1] for r in conn.execute("PRAGMA table_info(capture)")]
    row = dict(zip(columns, conn.execute("SELECT * FROM capture WHERE source_id='planalto'").fetchone()))
    row.update(id="synthetic-shared-capture", source_id="stj", url="https://example.invalid/shared")
    conn.execute("INSERT INTO capture (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")", list(row.values()))


def contaminate(export, variant, tmp_path):
    manifest_path = export / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if variant == "missing_recorte":
        manifest.pop("recorte", None)
    elif variant == "complete":
        manifest["recorte"] = "completo"
    elif variant == "manifest_decisions":
        manifest["decisoes"] = 1
    elif variant == "blob":
        (export / "blobs" / ("f" * 64)).write_bytes(b"excluded blob")
        manifest["arquivos_sha256"]["blobs/" + "f" * 64] = "pending"
    else:
        path = export / ("verifica.sqlite3" if variant == "alias" else manifest["db_arquivo"])
        if variant == "compressed":
            path = tmp_path / "mutated.db"
            snapshot._decompress_to(export / manifest["db_compactado"], path)
        conn = sqlite3.connect(path)
        try:
            if variant in ("decision", "alias", "compressed"):
                conn.execute("INSERT INTO decision(id,court,kind) VALUES ('bad','STJ','acordao')")
            elif variant == "capture":
                clone_capture(conn)
            elif variant == "run":
                conn.execute("INSERT INTO run(id,request_hash,request_json) VALUES ('bad','bad','sentinel')")
            elif variant in ("fts", "shadow"):
                conn.execute("INSERT INTO fts_decision(ementa) VALUES ('sentinel')")
                if variant == "shadow":
                    conn.execute("DELETE FROM fts_decision")
            elif variant == "unknown_table":
                conn.execute("CREATE TABLE forbidden(data TEXT)")
            elif variant == "freelist":
                conn.execute("CREATE TABLE garbage(data TEXT)")
                conn.execute("INSERT INTO garbage VALUES (?)", ("x"*50000,))
                conn.execute("DROP TABLE garbage")
            elif variant == "missing_capture":
                conn.execute("DELETE FROM capture")
            conn.commit()
        finally:
            conn.close()
        if variant == "compressed":
            snapshot._compress(path, export / manifest["db_arquivo"])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    reseal(export)


VARIANTS = ("missing_recorte", "complete", "manifest_decisions", "decision", "capture", "run",
            "fts", "shadow", "blob", "compressed", "alias", "unknown_table", "freelist")


@pytest.mark.parametrize("variant", VARIANTS)
def test_official_forged_packages_refused(verifica_populada, tmp_path, monkeypatch, variant):
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    contaminate(export, variant, tmp_path)
    archive = tmp_path / "forged.tar.gz"
    snapshot.pack_snapshot(export, archive)
    pin(monkeypatch, archive)
    with Verifica(tmp_path / "target") as target:
        for key in ("one", "two", "three"):
            seed(target, key)
        target.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashes(target.home)
        transient = {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}
        result = snapshot.install_snapshot(target, archive, aceitar_nao_vinculado=True)
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        assert hashes(target.home) == before
        assert transient == {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}


@pytest.mark.parametrize("variant", ["decision", "fts", "shadow", "blob", "capture", "unknown_table",
                                    "manifest_decisions", "freelist", "alias", "compressed", "missing_capture"])
@pytest.mark.parametrize("archive", [False, True])
def test_export_verifier_removes_partial(verifica_populada, tmp_path, monkeypatch, variant, archive):
    from freoa_verifica import snapshot_recorte
    original = snapshot_recorte.conferir_recorte
    def tamper(destino, conn):
        contaminate(destino, variant, tmp_path)
        return original(destino, conn)
    monkeypatch.setattr(snapshot_recorte, "conferir_recorte", tamper)
    source, _, _ = verifica_populada
    dest = tmp_path / ("out.tar.gz" if archive else "out")
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result["status"] == "erro"
    assert result["motivo"].startswith("recorte_violado:"), result
    assert not dest.exists()
    assert not list(tmp_path.rglob("fv-export-*"))


def test_verifier_exception_is_refusal(verifica_populada, tmp_path, monkeypatch):
    from freoa_verifica import snapshot_recorte
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    archive = tmp_path / "snap.tar.gz"
    snapshot.pack_snapshot(export, archive)
    pin(monkeypatch, archive)
    def broken(*args, **kw):
        raise RuntimeError("verification unavailable")
    monkeypatch.setattr(snapshot_recorte, "conferir_recorte", broken)
    with Verifica(tmp_path / "target") as target:
        before = hashes(target.home)
        result = snapshot.install_snapshot(target, archive)
        assert result == {"status": "erro", "motivo": "snapshot_oficial_fora_do_recorte", "detalhe": "verification unavailable"}
        assert hashes(target.home) == before


@pytest.mark.parametrize("old_version", [False, True])
def test_unbound_and_old_complete_packages(tmp_path, monkeypatch, old_version):
    export = tmp_path / "export"
    with Verifica(tmp_path / "source") as source:
        seed(source, "incoming")
        assert snapshot.export_snapshot(source.conn, source.home, export)["status"] == "ok"
    archive = tmp_path / "snap.tar.gz"
    digest = snapshot.pack_snapshot(export, archive)
    entries = [{"arquivo": archive.name, "sha256": digest, "versao_pacote_min": "0.1", "derived_version": 3}] if old_version else []
    monkeypatch.setattr(snapshot, "_snapshots_oficiais", lambda: entries)
    with Verifica(tmp_path / "target") as target:
        assert snapshot.install_snapshot(target, archive)["motivo"] == ("SNAPSHOT_OUTRA_VERSAO" if old_version else "SNAPSHOT_NAO_VINCULADO")
        result = snapshot.install_snapshot(target, archive, aceitar_nao_vinculado=True)
        assert result["status"] == "ok" and result["vinculado"] is False
        assert target.conn.execute("SELECT count(*) FROM decision").fetchone()[0] == 1


@pytest.mark.parametrize("local_decisions", [0, 3])
def test_legislation_install_preserves_local(verifica_populada, tmp_path, monkeypatch, local_decisions):
    source, _, _ = verifica_populada
    expected = source.obter_dispositivo("art. 254-A da Lei 6404/1976")
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    archive = tmp_path / "snap.tar.gz"
    snapshot.pack_snapshot(export, archive)
    pin(monkeypatch, archive)
    with Verifica(tmp_path / "target") as target:
        for key in range(local_decisions):
            seed(target, str(key))
        rows = {t: list(map(tuple, target.conn.execute(f"SELECT * FROM {t}"))) for t in ("decision", "decision_document")}
        blobs = hashes(target.home / "blobs")
        result = snapshot.install_snapshot(target, archive, aceitar_nao_vinculado=True)
        assert result["status"] == "ok", result
        assert result["vinculado"] is (local_decisions == 0)
        assert target.snapshot_info()["recorte"] == "legislacao"
        for table, values in rows.items():
            assert list(map(tuple, target.conn.execute(f"SELECT * FROM {table}"))) == values
        assert all(hashes(target.home / "blobs")[k] == v for k, v in blobs.items())
        assert len(target.pesquisar_jurisprudencia("acionista", tribunais=["stj"])["itens"]) == local_decisions
        assert target.obter_dispositivo("art. 254-A da Lei 6404/1976")["texto"] == expected["texto"]


def test_s4_two_hops(verifica_populada, tmp_path, capsys):
    from freoa_verifica import bateria
    source, _, _ = verifica_populada
    seed(source, "removed")
    export = tmp_path / "first"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    reference = tmp_path / "s4.json"
    with Verifica(tmp_path / "h0") as h0:
        assert snapshot.install_snapshot(h0, export, aceitar_nao_vinculado=True)["status"] == "ok"
        h0.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        result = bateria.executar(h0.home, gravar=reference, estrito=True, pos_instalacao=True)
        assert result["status"] == "ok", result
        second = tmp_path / "second"
        assert snapshot.export_snapshot(h0.conn, h0.home, second, recorte="legislacao")["status"] == "ok"
    with Verifica(tmp_path / "h1") as h1:
        assert snapshot.install_snapshot(h1, second, aceitar_nao_vinculado=True)["status"] == "ok"
        h1.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        result = bateria.executar(h1.home, manifesto=reference, estrito=True, pos_instalacao=True)
        assert result["status"] == "ok", result
        from freoa_verifica.cli import main
        with pytest.raises(SystemExit) as exit_code:
            main(["--home", str(h1.home), "acervo", "conferir", "--manifesto", str(reference), "--pos-instalacao", "--estrito", "--json"])
        assert exit_code.value.code == 0, capsys.readouterr().out


@pytest.mark.parametrize("mode", [None, "completo"])
def test_cli_default_and_complete(verifica_populada, tmp_path, capsys, mode):
    from freoa_verifica.cli import main
    source, _, _ = verifica_populada
    seed(source, "incoming")
    dest = tmp_path / "cli"
    args = ["--home", str(source.home), "snapshot", "export", str(dest), "--json"]
    if mode:
        args += ["--recorte", mode]
    with pytest.raises(SystemExit) as result:
        main(args)
    assert result.value.code == 0, capsys.readouterr().out
    manifest = json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["recorte"] == (mode or "legislacao")
    assert manifest["decisoes"] == (1 if mode else 0)


def test_shared_blob_kept(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    seed(source, "incoming")
    digest = source.conn.execute("SELECT sha256 FROM capture WHERE source_id='planalto'").fetchone()[0]
    clone_capture(source.conn)
    source.conn.commit()
    dest = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")["status"] == "ok"
    assert [p.name for p in (dest / "blobs").rglob("*") if p.is_file()] == [digest]


def test_mixed_work_only_copies_supported_provisions(verifica_populada, tmp_path):
    source, rw, _ = verifica_populada
    seed(source, "excluded")
    capture = source.conn.execute("SELECT id FROM capture WHERE source_id='stj'").fetchone()[0]
    source.conn.execute("INSERT INTO extract(id,capture_id,parser_version,text_sha256) VALUES ('excluded',?,'test','hash')", (capture,))
    extract = "excluded"
    source.conn.execute("INSERT INTO provision(id,work_id,path) VALUES ('private',?,'SENTINELAPATH')", (rw.work_id,))
    source.conn.execute("INSERT INTO redaction(id,provision_id,text,text_sha256) VALUES ('private','private','SENTINELATEXT','hash')")
    source.conn.execute("INSERT INTO occurrence(id,redaction_id,extract_id) VALUES ('private','private',?)", (extract,))
    source.conn.commit()
    export = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")
    assert result["status"] == "ok", result
    from freoa_verifica.snapshot_recorte import abrir
    conn = abrir(export / "verifica.sqlite3")
    try:
        assert conn.execute("SELECT 1 FROM provision WHERE id='private'").fetchone() is None
    finally:
        conn.close()


def test_events_and_relations_without_occurrence_keep_capture_dependency(verifica_populada, tmp_path):
    source, rw, _ = verifica_populada
    provision = source.conn.execute("SELECT id FROM provision LIMIT 1").fetchone()[0]
    edition = "synthetic-edition"
    source.conn.execute("INSERT INTO edition(id,work_id,kind) VALUES (?,?,'test')", (edition, rw.work_id))
    columns = [r[1] for r in source.conn.execute("PRAGMA table_info(capture)")]
    row = dict(zip(columns, source.conn.execute("SELECT * FROM capture LIMIT 1").fetchone()))
    row.update(id="synthetic-edition-capture", edition_id=edition, url="https://example.invalid/edition")
    source.conn.execute("INSERT INTO capture (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")", list(row.values()))
    source.conn.execute("INSERT INTO event(id,kind,provision_id,source_work_id,state) VALUES ('event','test',?,?,'unknown')", (provision, rw.work_id))
    source.conn.execute("INSERT INTO relation(id,from_edition,to_edition,kind) VALUES ('relation',?,?,'test')", (edition, edition))
    source.conn.commit()
    export = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")
    assert result["status"] == "ok", result
    assert json.loads((export / "MANIFEST.json").read_text(encoding="utf-8"))["capturas"] == 2
    from freoa_verifica.snapshot_recorte import abrir
    conn = abrir(export / "verifica.sqlite3")
    try:
        assert conn.execute("SELECT count(*) FROM event").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM relation").fetchone()[0] == 1
    finally:
        conn.close()


def test_auxiliary_decision_database_refused(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    conn = sqlite3.connect(export / "stj_fts.sqlite")
    conn.execute("CREATE TABLE tribunal(ementa TEXT)")
    conn.execute("INSERT INTO tribunal VALUES ('SENTINELA')")
    conn.commit()
    conn.close()
    manifest = json.loads((export / "MANIFEST.json").read_text(encoding="utf-8"))
    assert snapshot._exigir_recorte_oficial(export, manifest)["motivo"] == "snapshot_oficial_fora_do_recorte"


def test_latest_does_not_accept_unbound_option(tmp_path, monkeypatch):
    import inspect
    export = tmp_path / "export"
    with Verifica(tmp_path / "source") as source:
        seed(source, "incoming")
        assert snapshot.export_snapshot(source.conn, source.home, export)["status"] == "ok"
    route(export, "release", tmp_path, monkeypatch)
    entry = dict(snapshot._snapshots_oficiais()[0], sha256="0"*64)
    monkeypatch.setattr(snapshot, "_snapshots_oficiais", lambda: [entry])
    with Verifica(tmp_path / "target") as target:
        assert snapshot.install_snapshot(target, None, aceitar_nao_vinculado=True)["motivo"] == "SNAPSHOT_NAO_VINCULADO"
    assert "aceitar_nao_vinculado" not in inspect.signature(snapshot._download_latest_release).parameters
    entry["versao_pacote_min"] = "0.1"
    with Verifica(tmp_path / "old") as target:
        assert snapshot.install_snapshot(target, None, aceitar_nao_vinculado=True)["motivo"].startswith("release_sem_asset_da_versao:")


def test_invalid_cut_and_unknown_table(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    assert snapshot.export_snapshot(source.conn, source.home, tmp_path / "invalid", recorte="invalid")["status"] == "erro"
    source.conn.execute("CREATE TABLE unexpected(data TEXT)")
    result = snapshot.export_snapshot(source.conn, source.home, tmp_path / "unknown", recorte="legislacao")
    assert result == {"status": "erro", "motivo": "tabela_nao_classificada:unexpected"}


def test_redaction_shadow_residue_refused(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    manifest = json.loads((export / "MANIFEST.json").read_text(encoding="utf-8"))
    conn = sqlite3.connect(export / manifest["db_arquivo"])
    conn.execute("INSERT INTO fts_redaction_data(id,block) VALUES (999999,?)", (b"SENTINELAEMENTA",))
    conn.commit()
    conn.close()
    assert snapshot._exigir_recorte_oficial(export, manifest)["motivo"] == "snapshot_oficial_fora_do_recorte"


# R6: pacotes sintéticos relacrados; bytes recebidos nunca são corrigidos pelo gate.
HEADER_FIELDS = [(0,16),(16,18),(18,19),(19,20),(20,21),(21,22),(22,23),(23,24),
    (24,28),(28,32),(32,36),(36,40),(40,44),(44,48),(48,52),(52,56),(56,60),
    (60,64),(64,68),(68,72),(72,92),(92,96),(96,100)]


def r6_normalize_header(path):
    data = bytearray(path.read_bytes())
    for offset, value in ((24,1),(40,1),(92,1),(96,0)):
        data[offset:offset+4] = value.to_bytes(4, "big")
    path.write_bytes(data)


def r6_contaminate(directory, variant):
    from freoa_verifica.snapshot_recorte import limpar_espaco_livre
    manifest = json.loads((directory / "MANIFEST.json").read_bytes())
    dated = directory / manifest["db_arquivo"]
    compressed = directory / manifest["db_compactado"]
    if variant.startswith("header_"):
        offset = int(variant.split("_")[1])
        end = dict(HEADER_FIELDS)[offset]
        data = bytearray(dated.read_bytes())
        if offset in (24,40,48,92,96):
            data[offset:end] = b"SENT"
        else:
            data[offset] ^= 1
        dated.write_bytes(data)
    elif variant in ("ghost", "rowid", "varint"):
        with closing(sqlite3.connect(dated)) as conn:
            if variant == "ghost":
                sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='work'").fetchone()[0]
                conn.execute("ALTER TABLE work ADD COLUMN ghost TEXT")
                conn.execute("UPDATE work SET ghost='SENT_r6_ghost'")
                conn.execute("PRAGMA writable_schema=ON")
                conn.execute("UPDATE sqlite_master SET sql=? WHERE name='work'", (sql,))
            elif variant == "rowid":
                conn.execute("UPDATE work SET rowid=rowid+713")
            else:
                before = conn.execute("SELECT * FROM work").fetchall()
                root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name='work'").fetchone()[0]
            conn.commit()
        if variant == "varint":
            data = bytearray(dated.read_bytes())
            base = (root - 1) * 4096
            assert data[base] == 13
            assert int.from_bytes(data[base+3:base+5], "big") == 1
            cell = int.from_bytes(data[base+8:base+10], "big")
            end = base + cell
            while data[end] & 128:
                end += 1
            rowid = end + 1
            assert data[rowid] == 1
            # SENT_r6_varint: rowid 1 passa de 01 para 80 01, mesmo valor lógico.
            replacement = data[base+cell:rowid] + b"\x80" + data[rowid:base+4096]
            data[base+cell-1:base+4096] = replacement
            data[base+5:base+7] = (cell-1).to_bytes(2, "big")
            data[base+8:base+10] = (cell-1).to_bytes(2, "big")
            dated.write_bytes(data)
        with closing(sqlite3.connect(dated)) as conn:
            assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            if variant == "varint":
                assert conn.execute("SELECT * FROM work").fetchall() == before
        limpar_espaco_livre(dated)
        r6_normalize_header(dated)
    elif variant.startswith("empty_"):
        name = {"empty_root": "SENT_r6_empty", "empty_blobs": "blobs/SENT_r6_empty_blobs",
                "empty_blobs_root": "blobs"}[variant]
        (directory / name).mkdir()
    elif variant == "symlink":
        try:
            (directory / "SENT_r6_link").symlink_to(dated)
        except OSError:
            pytest.skip("plataforma sem permissao para symlink")
    elif variant == "zst_plain":
        compressed.unlink()
        manifest["db_compactado"] = dated.name + ".zst"
        compressed = directory / manifest["db_compactado"]
        # Quadro Zstandard vazio válido; não requer biblioteca para testar extensão.
        compressed.write_bytes(bytes.fromhex("28b52ffd2000010000"))
    if variant.startswith("header_") or variant in ("ghost", "rowid", "varint"):
        shutil.copyfile(dated, directory / "verifica.sqlite3")
        with gzip.open(compressed, "wb") as stream:
            stream.write(dated.read_bytes())
    seal_canonical(directory, manifest)


@pytest.mark.parametrize("variant", [*(f"header_{a}" for a,_ in HEADER_FIELDS),
    "ghost", "rowid", "varint", "empty_root", "empty_blobs", "symlink", "zst_plain"])
@pytest.mark.parametrize("exporting", [False, True])
def test_r6_closed_bytes(verifica_populada, tmp_path, monkeypatch, variant, exporting):
    from freoa_verifica import snapshot_recorte
    source, _, _ = verifica_populada
    dest = tmp_path / ("out.tar.gz" if exporting else "export")
    original = snapshot_recorte.conferir_recorte
    if exporting:
        def tamper(directory, conn):
            r6_contaminate(directory, variant)
            return original(directory, conn)
        monkeypatch.setattr(snapshot_recorte, "conferir_recorte", tamper)
        result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
        assert result["status"] == "erro", result
        assert result["motivo"].startswith("recorte_violado:"), result
        detail = result["motivo"].removeprefix("recorte_violado:")
        assert not dest.exists()
    else:
        result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
        assert result["status"] == "ok", result
        r6_contaminate(dest, variant)
        before = hashes(dest)
        result = snapshot._exigir_recorte_oficial(dest, json.loads((dest / "MANIFEST.json").read_bytes()))
        assert result is not None, variant
        assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        detail = result["detalhe"]
        assert hashes(dest) == before
    if variant in {f"header_{n}" for n in (24,40,48,92,96)}:
        assert detail == "cabecalho:" + variant.split("_")[1]
    if variant in ("ghost", "varint"):
        assert detail == "forma_canonica:banco"
    if variant.startswith("empty_") or variant == "symlink":
        assert detail.startswith("arquivo_fora_do_recorte:")
    if variant == "zst_plain":
        assert detail.startswith("involucro:")


@pytest.mark.parametrize("variant", ["header_48", "header_96", "ghost", "empty_root", "empty_blobs", "empty_blobs_root", "zst_plain"])
@pytest.mark.parametrize("mode", ["file", "url", "release"])
@pytest.mark.parametrize("accept", [False, True])
def test_r6_install_refusal(verifica_populada, tmp_path, monkeypatch, variant, mode, accept):
    # Reutiliza todas as asserções N1 e o transporte simulado da matriz anterior.
    monkeypatch.setitem(globals(), "contaminate_canonical", r6_contaminate)
    def pack_untrusted(directory, archive):
        # O empacotador de produção só leva arquivos validados. O atacante
        # fabrica seu tar diretamente, preservando também diretórios vazios.
        with tarfile.open(archive, "w:gz") as tar:
            for path in sorted(directory.rglob("*")):
                tar.add(path, arcname=path.relative_to(directory).as_posix(), recursive=False)
        digest = snapshot._sha256_file(archive)
        from pathlib import Path
        Path(str(archive) + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        return digest
    monkeypatch.setattr(snapshot, "pack_snapshot", pack_untrusted)
    source, _, _ = verifica_populada
    export = tmp_path / "export"
    if variant == "empty_blobs_root":
        with Verifica(tmp_path / "empty-source") as empty:
            assert snapshot.export_snapshot(empty.conn, empty.home, export, recorte="legislacao")["status"] == "ok"
    else:
        assert snapshot.export_snapshot(source.conn, source.home, export, recorte="legislacao")["status"] == "ok"
    r6_contaminate(export, variant)
    origin = route(export, mode, tmp_path, monkeypatch)
    pin(monkeypatch, tmp_path / "freoa-verifica-snapshot-test.tar.gz")
    with Verifica(tmp_path / "target") as target:
        for key in ("one", "two", "three"):
            seed(target, key)
        target.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashes(target.home)
        transient = {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()}
        rows = list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id")))
        staging = snapshot._new_staging
        def guarded(**kw):
            assert kw["prefix"] != "fv-snap-"
            return staging(**kw)
        monkeypatch.setattr(snapshot, "_new_staging", guarded)
        monkeypatch.setattr(snapshot, "_restore_stj_ementas", lambda *a: pytest.fail("restoration before refusal"))
        monkeypatch.setattr(snapshot.os, "replace", lambda *a: pytest.fail("swap before refusal"))
        result = snapshot.install_snapshot(target, None if mode == "url" else origin,
            url=origin if mode == "url" else None, aceitar_nao_vinculado=accept)
        if variant in ("empty_root", "empty_blobs"):
            # A proteção anterior de inventário recusa antes do gate; R6.9
            # proíbe mudar a posição do gate para substituir esse diagnóstico.
            name = "SENT_r6_empty" if variant == "empty_root" else "blobs/SENT_r6_empty_blobs"
            assert result == {"status": "erro", "motivo": "diretorio_extra:" + name}
        else:
            assert result["motivo"] == "snapshot_oficial_fora_do_recorte", result
        assert hashes(target.home) == before
        assert {p.name: p.read_bytes() for p in target.home.iterdir() if p.is_file()} == transient
        assert list(map(tuple, target.conn.execute("SELECT * FROM capture ORDER BY id"))) == rows
        assert target.conn.execute("SELECT count(*) FROM decision").fetchone()[0] == 3
        assert target.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not list(tmp_path.rglob("fv-snap-*"))


def test_r6_fixed_point(verifica_populada, tmp_path):
    from freoa_verifica import snapshot_recorte
    source, _, _ = verifica_populada
    source.conn.execute("UPDATE schema_version SET applied_at='2001-02-03 04:05:06'")
    source.conn.commit()
    dest = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result["status"] == "ok", result
    original = dest / "verifica.sqlite3"
    for index in range(2):
        output = tmp_path / f"copy{index}.db"
        with closing(snapshot_recorte.abrir(original)) as conn:
            snapshot.construir_banco_recorte(conn, output, snapshot_recorte.filtros(conn))
        assert output.read_bytes() == original.read_bytes()
        original = output
    with closing(snapshot_recorte.abrir(original)) as conn:
        assert conn.execute("SELECT DISTINCT applied_at FROM schema_version").fetchall() == [("2001-02-03 04:05:06",)]


def test_r6_header_coverage(tmp_path):
    from freoa_verifica import snapshot_recorte
    rules = snapshot_recorte.HEADER_RULES
    assert [n for start,end,_ in rules for n in range(start,end)] == list(range(100))
    path = tmp_path / "header.db"
    snapshot.connect(path).close()
    snapshot.canonizar_banco_recorte(path)
    snapshot_recorte._conferir_cabecalho(path)
    data = path.read_bytes()
    assert data[16:24] == bytes.fromhex("1000020200402020")
    for offset,value in ((44,4),(48,0),(56,1),(60,0),(68,0)):
        assert int.from_bytes(data[offset:offset+4], "big") == value


def test_r6_gzip_with_zstandard_importable(verifica_populada, tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "zstandard", SimpleNamespace())
    source, _, _ = verifica_populada
    dest = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result["status"] == "ok", result
    assert json.loads((dest / "MANIFEST.json").read_bytes())["db_compactado"].endswith(".gz")


def test_r6_invalid_timestamp_refuses_before_publication(verifica_populada, tmp_path):
    source, _, _ = verifica_populada
    source.conn.execute("UPDATE schema_version SET applied_at='SENT_r6_applied'")
    source.conn.commit()
    dest = tmp_path / "export"
    result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    assert result == {"status": "erro", "motivo": "recorte_violado:esquema:schema_version"}
    assert not dest.exists()


@pytest.mark.parametrize("exporting", [False, True])
def test_r6_empty_blobs_directory(tmp_path, monkeypatch, exporting):
    from freoa_verifica import snapshot_recorte
    original = snapshot_recorte.conferir_recorte
    dest = tmp_path / ("out.tar.gz" if exporting else "export")
    if exporting:
        def tamper(directory, conn):
            # r5 já fabricava blobs/ vazio; r6 deixa de o fabricar e de o aceitar.
            (directory / "blobs").mkdir(exist_ok=True)
            return original(directory, conn)
        monkeypatch.setattr(snapshot_recorte, "conferir_recorte", tamper)
    with Verifica(tmp_path / "empty-source") as source:
        result = snapshot.export_snapshot(source.conn, source.home, dest, recorte="legislacao")
    if exporting:
        assert result == {"status": "erro", "motivo": "recorte_violado:arquivo_fora_do_recorte:blobs"}
        assert not dest.exists()
    else:
        assert result["status"] == "ok", result
        (dest / "blobs").mkdir(exist_ok=True)
        result = snapshot._exigir_recorte_oficial(dest, json.loads((dest / "MANIFEST.json").read_bytes()))
        assert result == {"status": "erro", "motivo": "snapshot_oficial_fora_do_recorte",
                          "detalhe": "arquivo_fora_do_recorte:blobs"}
