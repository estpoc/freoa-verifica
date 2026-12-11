"""Regressão dos namespaces de manutenção; banco sintético, sem rede."""

import pytest

from freoa_verifica import bateria
from freoa_verifica.store.db import connect


@pytest.mark.parametrize("fonte", [
    "sinais:senado", "sinais:normas_leg", "sinais:cvm_normas", "rodizio",
])
def test_manutencao_nao_oculta_nem_inventa_pendencia(tmp_path, fonte):
    conn = connect(tmp_path / "bateria.sqlite3")
    try:
        conn.execute("INSERT INTO sync_state(id,fonte,chave,status) VALUES (?,?,?,?)",
                     ("manutencao", fonte, "cursor", "ativo"))
        assert bateria._sync_state_linhas(conn) == 0
        assert bateria._pendencias(conn) == []
        conn.execute("INSERT INTO sync_state(id,fonte,chave,status) VALUES (?,?,?,?)",
                     ("carga", "stj", "lote", "pendente"))
        assert bateria._sync_state_linhas(conn) == 1
        assert [(p["fonte"], p["chave"]) for p in bateria._pendencias(conn)] == [("stj", "lote")]
    finally:
        conn.close()
