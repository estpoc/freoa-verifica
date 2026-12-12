"""Fixtures da API do STF: páginas SINTÉTICAS (inventadas), com o formato de envelope que o conector lê.

Nenhuma é captura: identificadores, números de processo, nomes e textos são fictícios, e o manifesto as rotula `sintetica`, sem recibo. As
capturas oficiais são feitas pelo projeto (`scripts/capturar_stf_janela.py`). Uma página por fixture, por janela de data. O envelope de
`acordaos_rg` e de `sumulas_2003` declara mais documentos (`total`) do que o corpo traz, como uma página de uma janela maior. A página vazia não
tem fixture: os testes a montam (`_envelope([])` em `test_stf_janela.py`).
"""

from __future__ import annotations

import json

from tests.fixture_util import load_fixture

CHAVES = {
    "acordaos_rg": "stf_api_janela_acordaos_rg",
    "acordaos_ado": "stf_api_janela_acordaos_ado",
    "decisao_adi": "stf_api_janela_decisao_adi",
    "sumulas": "stf_api_janela_sumulas",
    "sumulas_2003": "stf_api_janela_sumulas_2003",
    "sumulas_1984": "stf_api_janela_sumulas_1984",
}
BASE_DE = {"acordaos_rg": "acordaos", "acordaos_ado": "acordaos", "decisao_adi": "decisoes", "sumulas": "sumulas",
           "sumulas_2003": "sumulas", "sumulas_1984": "sumulas"}


def pagina(nome: str) -> dict:
    return json.loads(load_fixture(CHAVES[nome]))


def hits(nome: str) -> list[dict]:
    return pagina(nome)["result"]["hits"]["hits"]


def todos(base: str | None = None) -> list[dict]:
    return [h for n in CHAVES if base in (None, BASE_DE[n]) for h in hits(n)]
