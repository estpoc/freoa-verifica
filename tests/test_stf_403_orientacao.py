"""STF 403 ao cliente identificado: `Unavailable` ganha `evidencia["orientacao"]` (texto fixo, sem nova requisição)."""

from __future__ import annotations

import json

import pytest

from freoa_verifica.assistida.indicacao import indicacao
from freoa_verifica.connectors import stf as stf_mod
from freoa_verifica.connectors.base import Candidate, Unavailable
from freoa_verifica.connectors.stf import StfConnector
from freoa_verifica.service import Verifica

URL = "https://portal.stf.jus.br/processos/listarProcessos.asp?classe=ADI&numeroProcesso=7000"
EV = {"status": 403, "url": URL, "saltos": [URL], "extra": {"a": [1]}}


def _fetch_que_levanta(monkeypatch, exc):
    chamadas: list[tuple[str, dict]] = []

    def falso(url, **kw):
        chamadas.append((url, kw))
        raise exc

    monkeypatch.setattr(stf_mod, "connector_fetch", falso)
    return chamadas


def _403(evidencia=None):
    return Unavailable("http_403", "recusa_identificado", dict(EV) if evidencia is None else evidencia)


def _cand():
    return Candidate("stf", "ADI:7000", "ADI 7000", URL, metadata={"incidente": "123"})


OPERACOES = {
    "resolve": lambda c: c.resolve({"classe": "ADI", "numero": 7000}),
    "fetch": lambda c: c.fetch(_cand()),
    "list_decisoes": lambda c: c.list_decisoes("123"),
    "list_sumulas": lambda c: c.list_sumulas(30),
    "resolve_tema": lambda c: c.resolve_tema(1),
}


def test_resolve_403_preserva_e_acrescenta_orientacao(monkeypatch):
    _fetch_que_levanta(monkeypatch, _403())
    with pytest.raises(Unavailable) as ei:
        StfConnector().resolve({"classe": "ADI", "numero": 7000})
    exc = ei.value
    assert exc.reason == "http_403" and exc.categoria == "recusa_identificado"
    assert exc.evidencia["status"] == 403 and exc.evidencia["url"] == URL
    o = exc.evidencia["orientacao"]
    assert "403" in o and "não contorna" in o and len(o) <= 240
    assert exc.classificacao()["evidencia_indisponibilidade"]["orientacao"] == o


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_todas_as_operacoes_levantam_com_orientacao(monkeypatch, operacao):
    _fetch_que_levanta(monkeypatch, _403())
    with pytest.raises(Unavailable) as ei:
        OPERACOES[operacao](StfConnector())
    assert ei.value.reason == "http_403" and ei.value.evidencia["orientacao"]


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_uma_requisicao_mesmo_ua_e_hosts(monkeypatch, operacao):
    chamadas = _fetch_que_levanta(monkeypatch, _403())
    with pytest.raises(Unavailable):
        OPERACOES[operacao](StfConnector())
    assert len(chamadas) == 1
    _, kw = chamadas[0]
    # expectativa literal, tirada de origin/main: nunca das constantes de produção que este teste confere
    assert kw["user_agent"] == "identified"
    assert set(kw["hosts"]) == {"portal.stf.jus.br", "sistemas.stf.jus.br"}
    assert "jurisprudencia.stf.jus.br" not in kw["hosts"]


@pytest.mark.parametrize("reason,categoria,esperada,ev", [
    ("http_403", "ambiental_desafio", "ambiental_desafio", {"status": 403, "marcador": "awswaf", "url": URL}),
    ("http_429", "recusa_identificado", "recusa_identificado", {"status": 429, "url": URL}),
    ("http_500", "fonte_fora", "fonte_fora", {"status": 500, "url": URL}),
    ("resposta_inesperada", None, "resposta_inesperada", {"url": URL}),
    ("resposta_invalida", None, "resposta_inesperada", {"url": URL}),
])
def test_outros_casos_passam_identicos(monkeypatch, reason, categoria, esperada, ev):
    _fetch_que_levanta(monkeypatch, Unavailable(reason, categoria, dict(ev)))
    with pytest.raises(Unavailable) as ei:
        StfConnector().resolve({"classe": "ADI", "numero": 7000})
    exc = ei.value
    assert exc.reason == reason and exc.categoria == esperada
    assert exc.evidencia == ev and "orientacao" not in exc.evidencia


@pytest.mark.parametrize("vazia", [{}, None])
def test_evidencia_vazia_ou_nula(monkeypatch, vazia):
    _fetch_que_levanta(monkeypatch, Unavailable("http_403", "recusa_identificado", vazia))
    with pytest.raises(Unavailable) as ei:
        StfConnector().resolve({"classe": "ADI", "numero": 7000})
    assert ei.value.evidencia["orientacao"] and ei.value.reason == "http_403"


def test_evidencia_integral_preservada_e_nao_mutada(monkeypatch):
    ev = json.loads(json.dumps(EV))
    _fetch_que_levanta(monkeypatch, _403(ev))
    with pytest.raises(Unavailable) as ei:
        StfConnector().resolve({"classe": "ADI", "numero": 7000})
    assert {k: v for k, v in ei.value.evidencia.items() if k != "orientacao"} == EV
    assert ev == EV


def test_health_sob_403_nao_marca_ok(monkeypatch):
    _fetch_que_levanta(monkeypatch, _403())
    sondas = {p.name: p for p in StfConnector().health().probes}
    assert sondas["positivo"].status == "unavailable" and sondas["documento"].status == "unavailable"


def test_texto_nao_cita_via_alternativa(monkeypatch):
    _fetch_que_levanta(monkeypatch, _403())
    with pytest.raises(Unavailable) as ei:
        StfConnector().resolve({"classe": "ADI", "numero": 7000})
    o = ei.value.evidencia["orientacao"].lower()
    for proibido in ("fv sessao", "navegador", "proxy", "vpn"):
        assert proibido not in o


def test_coverage_e_listar_fontes(monkeypatch, tmp_path):
    cov = StfConnector.coverage
    assert cov["nota"] == "busca textual livre → unavailable(stf_busca_textual_sob_waf)"
    assert cov == {
        "colecoes": ["processos", "decisoes", "repercussao_geral", "sumulas", "sumulas_vinculantes"],
        "periodo": "acervo portal",
        "busca_textual": False,
        "ementa": True,
        "inteiro_teor": True,
        "atualizacao": "sob demanda",
        "nota": "busca textual livre → unavailable(stf_busca_textual_sob_waf)",
        "recusa_observada": "15, 16 e 17/12/2026: portal.stf.jus.br respondeu HTTP 403 ao cliente identificado em /processos/; "
        "consulta ao vivo pode sair unavailable(http_403); acervo local não afetado",
    }
    assert indicacao("stf", "resolve", {"em": "2026-12-16T00:00:00+00:00"}) is None
    with Verifica(tmp_path) as svc:
        stf = next(f for f in svc.listar_fontes()["fontes"] if f["id"] == "stf")
    assert stf["sessao_assistida"] == "nao_aplicavel"
    assert stf["cobertura"]["recusa_observada"] == (
        "15, 16 e 17/12/2026: portal.stf.jus.br respondeu HTTP 403 ao cliente identificado em /processos/; "
        "consulta ao vivo pode sair unavailable(http_403); acervo local não afetado"
    )


def test_servico_403_indisponivel_e_orientacao_na_saida_publica(monkeypatch, tmp_path):
    # Mapa dos caminhos (service.py não muda): `sincronizar` entrega `evidencia_indisponibilidade.orientacao`;
    # `verificar_citacao` fica `unavailable`, nunca `verified`, mas a fachada não repassa a evidência da fonte.
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    _fetch_que_levanta(monkeypatch, _403())
    with Verifica(tmp_path) as svc:
        r = svc.verificar_citacao("ADI 7000 do STF")
        assert r["identity"]["status"] == "unavailable" and r["identity"]["reason_code"] == "EVIDENCIA_INDISPONIVEL"
        sync = svc.sincronizar(fontes=["stf"], desde="ADI 7000")
    (item,) = sync["fontes"]
    assert item["status"] == "indisponivel" and item["motivo"] == "http_403"
    assert item["categoria"] == "recusa_identificado"
    assert "orientacao" in item["evidencia_indisponibilidade"]


def test_sumula_do_acervo_com_rede_em_403(monkeypatch, tmp_path):
    # Caracterização: o acervo local responde com a data da captura; a rede em 403 não vira conferência ao vivo.
    from tests.test_p5_precedentes_sumulas import _fake_stf_fetch
    from freoa_verifica.semente import SementeSync

    monkeypatch.setattr(stf_mod, "connector_fetch", _fake_stf_fetch)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    with Verifica(tmp_path) as svc:
        SementeSync(svc, rate_delay=0, max_itens=9, fontes=["stf"]).sync_stf()
        chamadas = _fetch_que_levanta(monkeypatch, _403())
        itens = svc.pesquisar_jurisprudencia("imunidade deputados estaduais", tribunais=["stf"])["itens"]
        r = svc.verificar_citacao("Súmula 3 do STF")
    assert itens and itens[0]["capture_id"] and itens[0]["rotulo_autoridade"] == "A"
    assert r["identity"]["status"] == "verified" and r["identity"]["reason_code"] == "DECISAO_CONFIRMADA_NA_CAPTURA"
    assert r["identity"]["evidence"][0]["fetched_at"] == "2026-10-18T19:00:00+00:00"  # data da captura, não de hoje
    assert chamadas == []  # nenhuma requisição ao vivo: nada foi "conferido" na fonte
    assert "orientacao" not in json.dumps(r, ensure_ascii=False, default=str)
