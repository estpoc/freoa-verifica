from __future__ import annotations

import pytest

from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.stj import StjConnector

pytestmark = pytest.mark.live


def test_live_stj_positivo():
    assert StjConnector().listar_recursos("espelhos-de-acordaos-primeira-turma")


def test_live_stj_negativo():
    with pytest.raises(Unavailable):
        StjConnector().listar_recursos("fv-pacote-inexistente-xyz")


def test_live_stj_documento():
    c = StjConnector()
    resources = c.listar_recursos("espelhos-de-acordaos-primeira-turma")
    jsons = [
        r
        for r in resources
        if str(r.get("format", "")).upper() == "JSON" and str(r.get("name", "")).endswith(".json")
    ]
    assert jsons
    jsons.sort(key=lambda r: str(r.get("name") or ""), reverse=True)
    resp = c._obter(jsons[0]["url"])
    parsed = c.parse(resp)
    assert parsed.court == "STJ"
