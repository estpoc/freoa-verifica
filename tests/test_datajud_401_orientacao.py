"""DataJud 401: `Unavailable` ganha `evidencia["orientacao"]` (texto fixo, sem chave, sem nova requisição)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from freoa_verifica.connectors import datajud
from freoa_verifica.connectors.base import Candidate, Unavailable
from freoa_verifica.connectors.datajud import DatajudConnector
from freoa_verifica.service import Verifica

SENTINELA = "CHAVE-SENTINELA-TESTE"
WIKI = "https://datajud-wiki.cnj.jus.br/api-publica/acesso/"
CNJ = "1000000-00.2020.8.26.0100"
URL = "https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search"


def _fetch_que_levanta(monkeypatch, exc):
    chamadas: list[str] = []

    def falso(url, **kw):
        chamadas.append(url)
        raise exc

    monkeypatch.setattr(datajud, "connector_fetch", falso)
    return chamadas


def _401(evidencia=None):
    return Unavailable("http_401", "recusa_identificado", {"status": 401, "url": URL} if evidencia is None else evidencia)


def _post401(monkeypatch, evidencia=None):
    _fetch_que_levanta(monkeypatch, _401(evidencia))
    with pytest.raises(Unavailable) as ei:
        DatajudConnector()._post("tjsp", {})
    return ei.value


def test_401_preserva_e_acrescenta_orientacao(monkeypatch):
    exc = _post401(monkeypatch)
    assert exc.reason == "http_401" and exc.categoria == "recusa_identificado"
    assert exc.evidencia["status"] == 401 and exc.evidencia["url"] == URL
    o = exc.evidencia["orientacao"]
    assert WIKI in o and "FV_DATAJUD_KEY" in o and "pode" in o and len(o) <= 200
    assert exc.classificacao()["evidencia_indisponibilidade"]["orientacao"] == o


def test_texto_igual_com_e_sem_variavel_e_sem_vazar_chave(monkeypatch):
    monkeypatch.delenv("FV_DATAJUD_KEY", raising=False)
    sem = _post401(monkeypatch)
    monkeypatch.setenv("FV_DATAJUD_KEY", SENTINELA)
    com = _post401(monkeypatch)
    assert sem.evidencia["orientacao"] == com.evidencia["orientacao"]
    for exc in (sem, com):
        saidas = (str(exc), repr(exc.evidencia), json.dumps(exc.classificacao()))
        for s in saidas:
            assert SENTINELA not in s and datajud._DEFAULT_KEY not in s and "APIKey" not in s


def test_401_uma_unica_requisicao(monkeypatch):
    chamadas = _fetch_que_levanta(monkeypatch, _401())
    with pytest.raises(Unavailable):
        DatajudConnector()._post("tjsp", {})
    assert len(chamadas) == 1


@pytest.mark.parametrize("reason,categoria", [
    ("http_403", "recusa_identificado"), ("http_429", "recusa_identificado"), ("http_500", "fonte_fora"),
    ("http_404", None), ("resposta_invalida", None), ("tribunal_invalido", None)])
def test_outros_motivos_passam_identicos(monkeypatch, reason, categoria):
    ev = {"status": 123, "url": URL}
    _fetch_que_levanta(monkeypatch, Unavailable(reason, categoria, ev))
    with pytest.raises(Unavailable) as ei:
        DatajudConnector()._post("tjsp", {})
    exc = ei.value
    assert exc.reason == reason and exc.categoria == Unavailable(reason, categoria).categoria
    assert exc.evidencia == ev and "orientacao" not in exc.evidencia


@pytest.mark.parametrize("operacao", ["search", "resolve", "fetch"])
def test_search_resolve_fetch_sob_401_levantam(monkeypatch, operacao):
    _fetch_que_levanta(monkeypatch, _401())
    c = DatajudConnector()
    cand = Candidate("datajud", "tjsp:1", "t", URL, metadata={"tribunal": "tjsp", "numeroProcesso": "1"})
    chamada = {
        "search": lambda: c.search("", tribunal="tjsp", numero=CNJ),
        "resolve": lambda: c.resolve({"tribunal": "tjsp", "numero": CNJ}),
        "fetch": lambda: c.fetch(cand),
    }[operacao]
    with pytest.raises(Unavailable) as ei:
        chamada()
    assert "orientacao" in ei.value.evidencia and ei.value.reason == "http_401"


def test_health_sob_401_nao_marca_ok_nem_zero(monkeypatch):
    _fetch_que_levanta(monkeypatch, _401())
    sondas = {p.name: p for p in DatajudConnector().health().probes}
    assert sondas["positivo"].status == "unavailable" and sondas["negativo"].status == "unavailable"


def test_servico_401_indisponivel_com_orientacao(monkeypatch, tmp_path):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    _fetch_que_levanta(monkeypatch, _401())
    tjsp = SimpleNamespace(id="tjsp", authority="TJSP", hosts=frozenset({"esaj.tjsp.jus.br"}),
                           search=lambda *a, **k: [])
    with Verifica(tmp_path) as svc:
        svc._connectors["tjsp"], svc._connectors["datajud"] = tjsp, DatajudConnector()
        status, ev = svc._confirm_cnj(SimpleNamespace(flags=[], raw=CNJ))
    assert status == "indisponivel" and status != "verified"
    assert ev["motivo"] == "http_401"
    assert "orientacao" in ev["evidencia_indisponibilidade"]


@pytest.mark.parametrize("vazia", [{}, None])
def test_evidencia_vazia_ou_nula(monkeypatch, vazia):
    _fetch_que_levanta(monkeypatch, Unavailable("http_401", "recusa_identificado", vazia))
    with pytest.raises(Unavailable) as ei:
        DatajudConnector()._post("tjsp", {})
    assert ei.value.evidencia["orientacao"] and ei.value.reason == "http_401"


def test_401_preserva_evidencia_integral_do_transporte(monkeypatch):
    # campos reais do transporte (saltos, retry_after, ...) não podem se perder no relançamento
    ev = {"status": 401, "url": URL, "saltos": [URL, URL + "?x=1"], "retry_after": "7", "extra": {"a": [1, 2]}}
    entrada = json.loads(json.dumps(ev))
    exc = _post401(monkeypatch, ev)
    assert {k: v for k, v in exc.evidencia.items() if k != "orientacao"} == entrada
    assert ev == entrada  # evidência recebida não é mutada
    assert exc.categoria == "recusa_identificado"
    assert exc.classificacao()["evidencia_indisponibilidade"] == {**entrada, "orientacao": exc.evidencia["orientacao"]}
