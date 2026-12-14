"""Tipos do recibo de captura (decisão 0112, item 8; relato de Estevão): um `fetched_at` fora de
texto ordenaria depois de todo texto no SQLite e passaria a ser a captura canônica do ato. Sintético."""
from __future__ import annotations

import dataclasses
import hashlib
import sqlite3

import pytest

from freoa_verifica.service import Verifica
from freoa_verifica.store.repo import save_capture
from freoa_verifica.transport import Response

CORPO = b"<html><body>Art. 1o Texto sintetico.</body></html>"
URL = "https://www.planalto.gov.br/ccivil_03/leis/l0001.htm"


def _fonte(svc):
    svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('sint','sintetico','sint','[]')")
    svc.conn.commit()


def _resp(**mudar):
    r = Response(URL, URL, 200, {}, CORPO, hashlib.sha256(CORPO).hexdigest(), "2026-12-01T00:00:00+00:00", [],
                 "text/html")
    return dataclasses.replace(r, **mudar)


@pytest.mark.parametrize("campo,valor", [
    ("fetched_at", b"2026-12-14T00:00:00+00:00"), ("fetched_at", 1797245454), ("fetched_at", None),
    ("url", URL.encode()), ("final_url", None), ("sha256", None), ("status", "200"),
    ("status", True), ("mime", b"text/html"),
])
def test_recibo_fora_do_tipo_e_recusado_e_nada_e_gravado(tmp_path, campo, valor):
    with Verifica(tmp_path) as svc:
        _fonte(svc)
        antes = svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0]
        with pytest.raises(ValueError, match=f"RECIBO_TIPO_INVALIDO:{campo}"):
            save_capture(svc.conn, _resp(**{campo: valor}), "sint", home=svc.home)
        assert svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] == antes


def test_recibo_valido_continua_gravado(tmp_path):
    with Verifica(tmp_path) as svc:
        _fonte(svc)
        cid = save_capture(svc.conn, _resp(), "sint", home=svc.home)
        row = svc.conn.execute("SELECT typeof(fetched_at) t FROM capture WHERE id=?", (cid,)).fetchone()
        assert row["t"] == "text"


def test_snapshot_com_recibo_fora_do_tipo_e_recusado(tmp_path):
    from freoa_verifica.snapshot import _merge_attach
    with Verifica(tmp_path / "origem") as origem:
        _fonte(origem)
        save_capture(origem.conn, _resp(), "sint", home=origem.home)
        # recibo fora do tipo gravado por fora de `save_capture` (home adulterado ou exportador antigo)
        cols = [r[1] for r in origem.conn.execute("PRAGMA table_info(capture)")]
        sel = ", ".join("'cap-blob'" if c == "id" else "CAST('2026-12-14T00:00:00+00:00' AS BLOB)"
                        if c == "fetched_at" else c for c in cols)
        origem.conn.execute(f"INSERT INTO capture({', '.join(cols)}) SELECT {sel} FROM capture LIMIT 1")
        origem.conn.commit()
        snap_db = origem.home / "snap.sqlite"
        dst = sqlite3.connect(snap_db)
        origem.conn.backup(dst)
        dst.close()
    with Verifica(tmp_path / "destino") as destino:
        live_db = destino.home / "verifica.sqlite3"
    with pytest.raises(ValueError, match="snapshot_recibo_tipo_invalido"):
        _merge_attach(live_db, snap_db)
