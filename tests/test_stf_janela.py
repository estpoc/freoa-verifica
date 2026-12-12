"""Coleta do STF pela API de jurisprudência, por JANELA de data (Task J3.1).

Nenhum teste faz rede: o transporte é trocado por um servidor falso que obedece ao corpo da consulta (base, faixa de data,
`search_after`, `size`) sobre os documentos das fixtures. As fixtures são SINTÉTICAS (`tests/stf_api_fixtures.py`): páginas inventadas, com o
formato do envelope que o conector lê, rotuladas `sintetica` no manifesto e sem recibo; nenhuma é captura. O esperado sai, quando possível, de
dentro da fixture; as variações (página vazia, acórdão sem texto, decisão da presidência) são montadas no teste. As asserções que citam o
conteúdo das fixtures (ex.: a súmula 919 de 1984 como a cancelada, ids de súmulas) dependem desse conteúdo.

A coleta é desligada por padrão (decisão XXXX); o fixture `api` a liga só para o teste, num `FV_HOME` temporário.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import inspect
import itertools
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from freoa_verifica import captura
from freoa_verifica.connectors import httputil, stf, stf_api, stf_portao
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.stf import StfConnector, coletar_janela
from freoa_verifica.identidade_http import USER_AGENT_IDENTIFICADO
from freoa_verifica.transport import HTTPStatusError, Response
from tests import stf_api_fixtures as fx

API = stf_api.API_URL


# -- servidor falso ---------------------------------------------------------------------------------------------------


def _envelope(hits: list[dict], total: int | None = None, relacao: str = "eq", sem_total: bool = False) -> bytes:
    contagem = {} if sem_total else {"total": {"value": len(hits) if total is None else total, "relation": relacao}}
    pagina = {"result": {"took": 1, "timed_out": False, "_shards": {"total": 5, "successful": 5, "skipped": 0, "failed": 0},
                         "hits": {**contagem, "max_score": None, "hits": hits}}, "search_id": 1}
    return json.dumps(pagina, ensure_ascii=False).encode("utf-8")


def _resposta(corpo: bytes, status: int = 200, mime: str = "application/json") -> Response:
    return Response(url=API, final_url=API, status=status, headers={"content-type": mime}, body=corpo,
                    sha256=hashlib.sha256(corpo).hexdigest(), fetched_at=datetime(2026, 12, 5, tzinfo=timezone.utc).isoformat(),
                    redirects=[], mime=mime, size=len(corpo), content_type=mime)


class ApiFalsa:
    """A API de mentira: obedece base, `search_after`, `size` e faixa de data."""

    def __init__(self, hits: list[dict], relogio: dict):
        self.hits = sorted(hits, key=lambda h: h["_id"])
        self.relogio = relogio
        self.duracao = 0.0  # tempo (do relógio falso) que cada pedido leva
        self.chamadas: list[dict] = []
        self.por_chamada: dict[int, object] = {}  # nº da chamada (1-based) -> exceção a levantar ou Response a devolver
        self.relacao = "eq"
        self.total_extra = 0  # soma ao total declarado
        self.sem_total = False
        self.total_depois = None  # total que as páginas seguintes declaram (por padrão elas não trazem total)
        self.relacao_depois = None  # `relation` do total das páginas seguintes (por padrão a mesma das demais)
        self.ignora_filtro = False  # ignora a faixa de data
        self.altera = None  # função(página) -> página, aplicada à lista de hits devolvida

    @property
    def dormidos(self) -> list[float]:
        return self.relogio["dormidos"]

    def __call__(self, url, **kw):
        self.chamadas.append({"url": url, **kw})
        self.relogio["t"] += self.duracao
        n = len(self.chamadas)
        if isinstance(self.por_chamada.get(n), Exception):
            raise self.por_chamada[n]
        if n in self.por_chamada:
            return self.por_chamada[n]
        consulta = json.loads(kw["body"])
        bool_ = consulta["query"]["bool"]
        base = next(m["term"]["base"] for m in bool_["must"] if "term" in m)
        achados = [h for h in self.hits if h["_source"]["base"] == base]
        for f in bool_["filter"]:
            if "range" in f and not self.ignora_filtro:
                (campo, faixa), = f["range"].items()
                achados = [h for h in achados if faixa["gte"] <= str(h["_source"].get(campo) or "")[:10] < faixa["lt"]]
        if consulta.get("search_after"):
            achados = [h for h in achados if h["_id"] > consulta["search_after"][0]]
        pagina = achados[: consulta["size"]]
        if self.altera:
            pagina = self.altera(pagina)
        depois = bool(consulta.get("search_after"))  # `track_total_hits` só vai na 1ª página: nas seguintes a API não conta
        extra = 0 if depois else self.total_extra  # o total só é declarado (e adulterado) na 1ª página
        sem_total = self.sem_total or (depois and self.total_depois is None)
        total = len(achados) + extra if not depois or self.total_depois is None else self.total_depois
        relacao = self.relacao_depois if depois and self.relacao_depois else self.relacao
        return _resposta(_envelope(pagina, total=total, relacao=relacao, sem_total=sem_total))


def _dias(nome: str, campo: str = "julgamento") -> list[str]:
    return sorted(h["_source"][f"{campo}_data"][:10] for h in fx.hits(nome))


def _janela(nome: str, campo: str = "julgamento") -> tuple[date, date]:
    dias = _dias(nome, campo)
    return date.fromisoformat(dias[0]), date.fromisoformat(dias[-1])


def _esperados(base: str, de: date, ate: date, campo: str = "julgamento") -> list[str]:
    return sorted(h["_id"] for h in fx.todos(base) if de.isoformat() <= h["_source"][f"{campo}_data"][:10] <= ate.isoformat())


@pytest.fixture
def ligada(monkeypatch, tmp_path):
    """Rota ligada SÓ para o teste (a constante é `False`), com o estado do portão (teto, intervalo e bloqueio) num `FV_HOME` do próprio teste."""
    monkeypatch.setenv("FV_HOME", str(tmp_path / "fv-stf"))
    monkeypatch.setattr(stf_portao, "ROTA_QUALIFICADA", True)
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: True)  # stand-in do portão de robots, que ainda não existe no código
    monkeypatch.setattr(stf_portao, "_hoje", lambda: "2026-12-05")


def _estado_do_portao() -> dict:
    return json.loads((stf_portao.PortaoApi().pasta / "api.json").read_text(encoding="utf-8"))


def _liberar_host():
    """O que o projeto faz, depois da decisão, para tirar o bloqueio: remove SÓ a chave `bloqueio` (o contador do dia fica)."""
    stf_portao.PortaoApi().liberar_bloqueio()


@pytest.fixture
def api(monkeypatch, tmp_path, ligada):
    relogio = {"t": 1000.0, "dormidos": []}
    # A captura recusa destino dentro do checkout; o temporário do teste pode cair nele (`--basetemp` no repositório). Como em
    # `test_sondas.py`, o teste trata o código como instalado (sem raiz de repositório); a proteção em si é testada abaixo, com raiz declarada.
    monkeypatch.setattr(captura, "_raiz_repo", lambda: None)
    falsa = ApiFalsa(fx.todos(), relogio)
    monkeypatch.setattr(httputil, "transport_fetch", falsa)
    monkeypatch.setattr(stf, "_relogio", lambda: relogio["t"])
    monkeypatch.setattr(stf, "_dormir", lambda s: (relogio["dormidos"].append(s), relogio.__setitem__("t", relogio["t"] + s)))
    yield falsa


def _coleta(inicio: date, fim: date, **kw):
    return list(coletar_janela(inicio, fim, **kw))


def _hit(nome: str, i: int = 0) -> dict:
    h = fx.hits(nome)[i]
    return {"id": h["_id"], "source": h["_source"], "sort": h["sort"]}


def _parse(base: str, nome: str):
    return [stf_api.parse_hit(base, {"id": h["_id"], "source": h["_source"], "sort": h["sort"]}) for h in fx.hits(nome)]


# -- consulta: só janela, nunca termo ----------------------------------------------------------------------------------


def test_consulta_pagina_por_search_after_com_sort_por_id():
    q = stf_api.montar_consulta("acordaos", desde="2031-05-06", ate="2031-05-08", depois_de="sjur400007", total=True)
    assert q["query"]["bool"]["must"] == [{"term": {"base": "acordaos"}}]
    assert q["sort"] == [{"id": "asc"}] and q["search_after"] == ["sjur400007"] and q["size"] == 250
    assert q["track_total_hits"] is True and "from" not in q
    assert "inteiro_teor_texto" in q["_source"] and not [c for c in q["_source"] if c.endswith("_html")]


def test_faixa_ate_inclusivo_vira_menor_que_o_dia_seguinte():
    q = stf_api.montar_consulta("decisoes", desde=date(2031, 5, 6), ate="2031-12-31", campo_data="publicacao")
    assert q["query"]["bool"]["filter"] == [{"range": {"publicacao_data": {
        "format": "yyyy-MM-dd", "gte": "2031-05-06", "lt": "2032-01-01"}}}]
    with pytest.raises(TypeError):  # a janela é obrigatória: não existe consulta sem `desde` e `ate`
        stf_api.montar_consulta("sumulas", desde="2031-05-06")


@pytest.mark.parametrize("kw,motivo", [
    ({"tamanho": 251}, "stf_api_size_acima_de_250"),
    ({"tamanho": 0}, "stf_api_size_invalido"),
    ({"tamanho": True}, "stf_api_size_invalido"),
    ({"campo_data": "atualizado"}, "stf_api_campo_de_data_invalido:atualizado"),
    ({"desde": "ontem"}, "stf_api_data_invalida:desde"),
    ({"ate": datetime(2026, 11, 12)}, "stf_api_data_invalida:ate"),
    ({"ate": date.max}, "stf_api_data_invalida:ate"),
    ({"depois_de": "liberdade de expressão"}, "stf_api_search_after_invalido"),
    ({"depois_de": {"match": {"x": 1}}}, "stf_api_search_after_invalido"),
    ({"depois_de": "sjur1\n"}, "stf_api_search_after_invalido"),
    ({"depois_de": ["sjur1"]}, "stf_api_search_after_invalido"),
])
def test_consulta_recusa_o_que_a_api_recusaria_ou_a_coleta_nao_admite(kw, motivo):
    with pytest.raises(stf_api.LimiteDaApi, match=motivo):
        stf_api.montar_consulta("acordaos", **{"desde": "2031-05-06", "ate": "2031-05-08", **kw})


@pytest.mark.parametrize("base", ["informativos", "novo_informativo", "outra", None])
def test_consulta_recusa_base_fora_da_coleta(base):
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_base_fora_da_coleta"):
        stf_api.montar_consulta(base, desde="2031-05-06", ate="2031-05-08")


_TERMO = {"q", "texto", "termo", "query", "busca", "text", "palavras", "expressao", "pesquisa", "consulta", "filtro"}
_CHAVES_PERMITIDAS = stf_api._TOPO | {"bool", "filter", "must", "range", "term", "format", "gte", "lt", "base", "id"} \
    | set(stf_api.CAMPOS_DATA.values())
_CLAUSULAS_DE_TEXTO = ["match", "match_phrase", "query_string", "simple_query_string", "multi_match", "wildcard", "regexp", "fuzzy",
                       "prefix"]


def _chaves(no):
    if isinstance(no, dict):
        for k, v in no.items():
            yield k
            yield from _chaves(v)
    elif isinstance(no, list):
        for v in no:
            yield from _chaves(v)


def test_assinaturas_exatas_das_portas_de_entrada_nao_aceitam_parametro_novo():
    def nomes(fn):
        return list(inspect.signature(fn).parameters)
    assert nomes(stf_api.montar_consulta) == ["base", "desde", "ate", "tamanho", "depois_de", "campo_data", "total"]
    assert nomes(StfConnector.coletar_janela) == ["self", "inicio", "fim", "bases", "campo_data"]
    assert nomes(captura._plano_stf) == ["consulta"] and captura._STF_CONSULTA == {"base", "desde", "ate", "campo_data", "tamanho"}
    kw = inspect.signature(coletar_janela).parameters  # o atalho de módulo só repassa `**kw` ao método, que tem assinatura exata
    assert list(kw) == ["inicio", "fim", "kw"] and kw["kw"].kind is inspect.Parameter.VAR_KEYWORD
    with pytest.raises(TypeError):
        coletar_janela(date(2031, 5, 6), date(2031, 5, 6), assunto="liberdade")
    with pytest.raises(TypeError):
        stf_api.montar_consulta("acordaos", desde="2031-05-06", ate="2031-05-06", assunto="liberdade")


def test_todo_parametro_str_das_portas_e_validado_contra_conjunto_ou_formato_fechado():
    d = {"desde": "2031-05-06", "ate": "2031-05-06"}
    for base in ("x", "", "Acordaos", "acordaos OR 1"):  # base: conjunto fechado
        with pytest.raises(stf_api.LimiteDaApi):
            stf_api.montar_consulta(base, **d)
    for campo in ("x", "", "julgamento_data", "publicacao OR 1"):  # campo_data: conjunto fechado
        with pytest.raises(stf_api.LimiteDaApi):
            stf_api.montar_consulta("acordaos", campo_data=campo, **d)
    for ident in ("liberdade de expressão", "a b", "", "x\n", "\u00e9", "a" * 65):  # depois_de: formato de id
        with pytest.raises(stf_api.LimiteDaApi):
            stf_api.montar_consulta("acordaos", depois_de=ident, **d)
    for dia in ("liberdade", "2031-05-6", "now", "2031-05-06T00:00", "2026-02-30"):  # datas: formato ISO válido
        for lado in ("desde", "ate"):
            with pytest.raises(stf_api.LimiteDaApi):
                stf_api.montar_consulta("acordaos", **{**d, lado: dia})
    for base in ("x", "acordaos OR 1"):  # as mesmas recusas valem na porta do conector, antes de qualquer pedido
        with pytest.raises(stf_api.LimiteDaApi):
            coletar_janela(date(2031, 5, 6), date(2031, 5, 6), bases=(base,))


def test_o_corpo_so_emite_chaves_da_lista_fechada_em_toda_combinacao_valida():
    n = 0
    for base, campo, desde, ate, depois, total, tam in itertools.product(
            stf_api.BASES, stf_api.CAMPOS_DATA, (date(2031, 5, 6),), ("2031-05-08",), (None, "sjur40013"),
            (False, True), (1, 250)):
        q = stf_api.montar_consulta(base, tamanho=tam, depois_de=depois, desde=desde, ate=ate, campo_data=campo, total=total)
        stf_api.conferir_corpo(q)
        assert set(_chaves(q)) <= _CHAVES_PERMITIDAS, set(_chaves(q)) - _CHAVES_PERMITIDAS
        n += 1
    assert n == 3 * 2 * 2 * 2 * 2


@pytest.mark.parametrize("clausula", _CLAUSULAS_DE_TEXTO)
@pytest.mark.parametrize("onde", ["must", "filter", "must_so", "topo", "dentro_do_range"])
def test_a_porta_unica_recusa_corpo_com_clausula_de_texto_e_nao_faz_pedido(api, clausula, onde):
    q = stf_api.montar_consulta("acordaos", desde="2031-05-06", ate="2031-05-08")
    c = {clausula: {"ementa_texto": "liberdade de expressão"}}
    if onde == "must":
        q["query"]["bool"]["must"].append(c)
    elif onde == "filter":
        q["query"]["bool"]["filter"].append(c)
    elif onde == "must_so":
        q["query"]["bool"]["must"] = [c]
    elif onde == "topo":
        q["query"] = {clausula: {"query": "liberdade de expressão"}}
    else:
        next(iter(q["query"]["bool"]["filter"][0]["range"].values())).update(c)
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_corpo_fora_da_lista"):
        StfConnector()._pagina_api(q)
    assert api.chamadas == []


def _faixa(q):
    return next(iter(q["query"]["bool"]["filter"][0]["range"].values()))


@pytest.mark.parametrize("mexe", [
    lambda q: _faixa(q).update(gte="liberdade de expressão"),
    lambda q: _faixa(q).update(gte={"match": {"x": "liberdade"}}),
    lambda q: _faixa(q).update(lt="now+100y"),
    lambda q: _faixa(q).update(gte="2031-05-06T00:00:00"),
    lambda q: _faixa(q).update(gte="2031-05-09", lt="2031-05-06"),
    lambda q: _faixa(q).pop("gte"),
    lambda q: _faixa(q).pop("lt"),
    lambda q: _faixa(q).update(format="strict_date"),
    lambda q: next(iter(q["query"]["bool"]["filter"][0]["range"].values())).clear() or _faixa(q),
    lambda q: q["query"]["bool"]["filter"].__setitem__(0, {"range": {"julgamento_data": {"format": "yyyy-MM-dd"}}}),
    lambda q: q["query"]["bool"].update(filter=[]),
    lambda q: q["query"]["bool"]["filter"].append(q["query"]["bool"]["filter"][0]),
    lambda q: q.update(search_after=["sjur1", "sjur2"]),
    lambda q: q.update(search_after=[]),
    lambda q: q.update(track_total_hits="true"),
    lambda q: q.update(track_total_hits=1),
    lambda q: q.update(track_total_hits=10000),
    lambda q: q.update(pesquisa="liberdade"), lambda q: q.update(**{"from": 5}), lambda q: q.update(sort=["_score"]),
    lambda q: q.update(_source=["id"]), lambda q: q.update(size=251), lambda q: q.update(search_after=["a b"]),
    lambda q: q["query"]["bool"].update(should=[{"term": {"base": "acordaos"}}]),
    lambda q: q["query"]["bool"].update(must=[{"term": {"base": "informativos"}}]),
    lambda q: q["query"]["bool"].update(must=[{"term": {"titulo": "x"}}]),
    lambda q: q["query"]["bool"].update(filter=[{"terms": {"id": ["a"]}}]),
])
def test_a_porta_unica_recusa_qualquer_outro_desvio_do_corpo(api, mexe):
    q = stf_api.montar_consulta("acordaos", desde="2031-05-06", ate="2031-05-08")
    mexe(q)
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_corpo_fora_da_lista"):
        StfConnector()._pagina_api(q)
    assert api.chamadas == []


def test_search_continua_recusando_texto_livre_e_nao_faz_pedido(api):
    with pytest.raises(Unavailable, match="stf_busca_textual_sob_waf"):
        StfConnector().search("liberdade de expressão")
    assert api.chamadas == []


def test_argumentos_invalidos_levantam_na_chamada_antes_de_qualquer_pedido(api):
    d = date(2031, 5, 6)
    for args, kw in [((d, date(2031, 5, 5)), {}), ((d, d), {"bases": ("informativos",)}), ((d, d), {"bases": ()}),
                     ((d, d), {"campo_data": "atualizado"}), ((datetime(2031, 4, 10), d), {}), ((d, None), {}),
                     ((d, date.max), {}), ((date.max, date.max), {})]:
        with pytest.raises(stf_api.LimiteDaApi):
            coletar_janela(*args, **kw)  # não é preciso consumir: a validação é na chamada
    assert api.chamadas == []


# -- leitura dos documentos -------------------------------------------------------------------------------------------


def test_acordao_com_inteiro_teor_e_variacao_sintetica_sem_texto():
    amostra = _parse("acordaos", "acordaos_rg") + _parse("acordaos", "acordaos_ado")
    for p in amostra:
        assert (p.kind, p.court, p.profile, p.metadata["documento"]) == ("acordao", "STF", "stf_api_acordao", "inteiro_teor")
        assert p.metadata["stf"]["inteiro_teor_na_api"] is True and "\r" not in p.text and p.ementa is not None
        assert p.official_id == p.metadata["stf"]["api_id"] and p.class_name and p.metadata["processo"]
        assert p.judgment_date and len(p.judgment_date) == 10
    h = fx.hits("acordaos_ado")[0]  # SINTÉTICO a partir da captura: a API também devolve acórdão sem inteiro_teor_texto
    sem = stf_api.parse_hit("acordaos", {"id": h["_id"], "source": {**h["_source"], "inteiro_teor_texto": None}, "sort": h["sort"]})
    assert sem.profile == "stf_api_acordao_ementa" and sem.metadata["integra_motivo"] == "stf_api_inteiro_teor_texto_vazio"
    assert "documento" not in sem.metadata and sem.metadata["stf"]["inteiro_teor_na_api"] is False and sem.text == ""


def test_acordao_de_controle_concentrado_traz_classe_e_numero_do_processo():
    (p,) = _parse("acordaos", "acordaos_ado")
    h = fx.hits("acordaos_ado")[0]["_source"]
    assert p.class_name == h["processo_classe_processual_unificada_classe_sigla"] and p.metadata["processo"] == str(h["processo_numero"])


def test_documentos_com_prefixo_repercussao_geral_sao_acordaos_com_identidade_propria():
    amostra = [h for h in fx.hits("acordaos_rg") if h["_id"].startswith("repercussao-geral")]
    assert amostra
    for h in amostra:
        p = stf_api.parse_hit("acordaos", {"id": h["_id"], "source": h["_source"], "sort": h["sort"]})
        assert (p.kind, p.official_id) == ("acordao", h["_id"]) and p.text and p.metadata["stf"]["api_id"] == h["_id"]
        assert p.class_name == h["_source"]["processo_classe_processual_unificada_classe_sigla"]
        assert p.metadata["processo"] == str(h["_source"]["processo_numero"])
        assert p.metadata["stf"]["tema"] == (h["_source"].get("documental_tese_tema_texto") or None)  # só o que a API traz


def test_decisao_monocratica_e_variacao_sintetica_da_presidencia():
    amostra = _parse("decisoes", "decisao_adi")
    assert all(p.kind == "decisao_monocratica" and p.ementa is None and p.rapporteur and p.text and p.organ is None for p in amostra)
    h0 = fx.hits("decisao_adi")[0]  # SINTÉTICO a partir da captura: decisão da presidência
    pres = stf_api.parse_hit("decisoes", {"id": h0["_id"], "sort": h0["sort"], "source": {
        **h0["_source"], "is_decisao_presidencia": True, "relator_decisao_nome": None, "presidente_nome": "PRESIDENTE X"}})
    assert pres.organ == "Presidência" and pres.rapporteur == "PRESIDENTE X" and pres.text
    vazia = stf_api.parse_hit("decisoes", {"id": h0["_id"], "source": {**h0["_source"], "decisao_texto": None}, "sort": h0["sort"]})
    assert vazia.text == "" and vazia.metadata["integra_motivo"] == "stf_api_decisao_texto_vazio" and "documento" not in vazia.metadata


def test_sumula_vinculante_da_fixture():
    (h,) = fx.hits("sumulas")
    p = stf_api.parse_hit("sumulas", {"id": h["_id"], "source": h["_source"], "sort": h["sort"]})
    numero = int(h["_source"]["sumula_numero"])
    assert (p.kind, p.class_name, p.profile) == ("sumula_vinculante", "Súmula Vinculante", "stf_api_sumula")
    assert h["_source"]["is_vinculante"] is True and p.kind == stf.SUMULA_BASES[26][1]  # a mesma espécie do conector do portal
    assert p.official_id == stf_api.official_id_sumula("Súmula Vinculante", numero) == f"Súmula Vinculante {numero}"
    assert p.metadata["numero"] == numero and p.ementa == f"{p.official_id}. {p.text}" and p.text


def test_sumulas_comuns_de_2003():
    ps = _parse("sumulas", "sumulas_2003")
    assert ps
    for p, h in zip(ps, fx.hits("sumulas_2003")):
        assert h["_source"]["is_vinculante"] is False
        assert (p.class_name, p.kind) == ("Súmula", stf.SUMULA_BASES[30][1]) and p.official_id == f"Súmula {int(h['_source']['sumula_numero'])}"
        assert p.metadata["situacao_precedente"] == stf_api.situacao_da_sumula(h["_source"]["situacao_sumula"])


def test_sumula_cancelada_vira_cancelada_e_as_demais_nunca_vigentes_por_silencio():
    ps = _parse("sumulas", "sumulas_1984")
    canceladas = [(p, h) for p, h in zip(ps, fx.hits("sumulas_1984")) if h["_source"]["situacao_sumula"] == "Cancelada"]
    assert canceladas
    for p, h in canceladas:
        assert p.metadata["situacao_precedente"] == {"valor": "cancelada", "texto_oficial": "Cancelada"}
    outras = [p for p, h in zip(ps, fx.hits("sumulas_1984")) if h["_source"]["situacao_sumula"] != "Cancelada"]
    assert outras and all(p.metadata["situacao_precedente"]["valor"] == "desconhecida" for p in outras)  # "Aprovada" não prova vigência


@pytest.mark.parametrize("texto,valor", [("Cancelada", "cancelada"), ("  CANCELADA ", "cancelada"),
                                         # só "Cancelada" aparece nas capturas: o resto fica desconhecido, nunca traduzido por palpite
                                         ("Superada", "desconhecida"), ("Revista", "desconhecida"), ("Revisada", "desconhecida"),
                                         (None, "desconhecida"), ("Aprovada", "desconhecida"), ("Em revisão", "desconhecida"),
                                         ("Não cancelada", "desconhecida")])
def test_situacao_da_sumula_so_por_igualdade_com_a_lista_fechada(texto, valor):
    assert stf_api.situacao_da_sumula(texto)["valor"] == valor


@pytest.mark.parametrize("ajuste", [
    {"titulo": "Súmula 59"},  # título diz comum, o flag diz vinculante
    {"titulo": "Súmula vinculante 60"},  # número do título diferente do campo
    {"sumula_numero": "059x"}, {"sumula_numero": 0}, {"titulo": "Orientação 59"}, {"is_vinculante": False},
])
def test_sumula_com_identidade_ambigua_nunca_e_aceita(ajuste):
    h = _hit("sumulas")
    h["source"] = {**h["source"], **ajuste}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("sumulas", h)
    assert ei.value.categoria == "resposta_inesperada"


@pytest.mark.parametrize("campo,valor", [("inteiro_teor_texto", 12), ("inteiro_teor_texto", [None]), ("is_repercussao_geral", 1),
                                         ("processo_numero", True), ("externo_seq_objeto_incidente", "7"), ("base", None)])
def test_campo_fora_do_esquema_e_erro_e_nao_texto(campo, valor):
    h = _hit("acordaos_rg")
    h["source"] = {**h["source"], "inteiro_teor_texto": "x", campo: valor}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("acordaos", h)
    assert ei.value.reason.startswith("stf_api_campo_invalido:")


@pytest.mark.parametrize("campo", ["julgamento_data", "publicacao_data"])
@pytest.mark.parametrize("valor", ["2031-05-99", "2026-13-01", "2026-02-30"])
def test_data_que_nao_existe_e_erro_e_nao_data(campo, valor):
    h = _hit("acordaos_rg")
    h["source"] = {**h["source"], campo: valor}
    with pytest.raises(Unavailable, match=f"stf_api_campo_invalido:{campo}"):
        stf_api.parse_hit("acordaos", h)


def test_data_com_algarismos_nao_ascii_ou_em_outro_formato_e_data_ausente():
    h = _hit("acordaos_rg")
    for v in ("٢٠٣١-٠٥-٠٦", "06/05/2031", ""):
        h2 = {**h, "source": {**h["source"], "julgamento_data": v}}
        assert stf_api.parse_hit("acordaos", h2).judgment_date is None


def test_hit_de_outra_base_ou_com_id_trocado_no_source_e_recusado():
    with pytest.raises(Unavailable, match="stf_api_campo_invalido:base"):
        stf_api.parse_hit("acordaos", _hit("decisao_adi"))
    h = _hit("acordaos_rg")
    with pytest.raises(Unavailable, match="stf_api_campo_invalido:id"):
        stf_api.parse_hit("acordaos", {**h, "id": "sjur1"})


# -- envelope ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("corpo", [
    "<!doctype html><html><body>app</body></html>", '{"detail":"Excedido o limite de 250 documentos por consulta."}', "",
    '{"result":{"hits":{"hits":{}}}}', '{"result":{"hits":{"hits":[{"_id":"a"}]}}}',
])
def test_corpo_que_nao_e_o_envelope_nunca_vira_zero_resultados(corpo):
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(corpo)
    assert ei.value.categoria == "resposta_inesperada"


@pytest.mark.parametrize("ajuste", [
    lambda p: p["result"].update(timed_out=True),
    lambda p: p["result"]["_shards"].update(failed=1),
    lambda p: p["result"]["hits"].update(total={"value": -1, "relation": "eq"}),
    lambda p: p["result"]["hits"].update(total={"value": True, "relation": "eq"}),
    lambda p: p["result"]["hits"]["hits"][0].pop("sort"),
    lambda p: p["result"]["hits"]["hits"][0].update(sort=[1.0, "x"]),
    lambda p: p["result"]["hits"]["hits"][0].update(_id="sjur1"),
    lambda p: p["result"]["hits"]["hits"][0]["_source"].update(id="sjur1"),
    lambda p: p["result"]["hits"]["hits"][0].update(sort=["sjur1"]),
    lambda p: p["result"]["hits"]["hits"][0]["_source"].pop("id"),
    lambda p: p["result"]["hits"]["hits"].append(p["result"]["hits"]["hits"][0]),
])
def test_envelope_parcial_ou_com_identidade_incoerente_e_resposta_inesperada(ajuste):
    pagina = json.loads(_envelope(fx.hits("acordaos_rg")))
    ajuste(pagina)
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.categoria == "resposta_inesperada"


@pytest.mark.parametrize("ident", ["", " x", "x y", "x\n", "a/b", "é", "x" * 65])
def test_id_com_forma_invalida_e_recusado(ident):
    h = fx.hits("acordaos_rg")[0]
    pagina = json.loads(_envelope([{**h, "_id": ident, "_source": {**h["_source"], "id": ident}, "sort": [ident]}]))
    with pytest.raises(Unavailable, match="resposta_inesperada"):
        stf_api.ler_envelope(json.dumps(pagina))


def test_prefixo_de_id_desconhecido_nao_para_a_leitura():
    h = fx.hits("acordaos_rg")[0]
    ident = "prefixo-novo123"
    env = stf_api.ler_envelope(_envelope([{**h, "_id": ident, "_source": {**h["_source"], "id": ident}, "sort": [ident]}]).decode())
    assert env.hits[0]["id"] == ident


# -- pedido: porta única, identidade do produto, ritmo ---------------------------------------------------------------


def test_post_sai_pelo_transporte_comum_com_o_user_agent_do_produto(api):
    de, ate = _janela("acordaos_rg")
    _coleta(de, ate, bases=("acordaos",))
    ch = api.chamadas[0]
    assert ch["url"] == API and ch["method"] == "POST"
    assert ch["headers"]["User-Agent"] == USER_AGENT_IDENTIFICADO and ch["headers"]["Content-Type"] == "application/json"
    assert ch["allowed_hosts"] == StfConnector.hosts and "/api/" in ch["allowed_path_prefixes"]["jurisprudencia.stf.jus.br"]
    corpo = json.loads(ch["body"])
    assert corpo["query"]["bool"]["filter"][0]["range"]["julgamento_data"]["gte"] == de.isoformat()
    assert corpo["track_total_hits"] is True and corpo["size"] == 250


def test_o_user_agent_do_stf_e_o_identificado_e_nao_ha_disfarce():
    from freoa_verifica.identidade_http import MODO_IDENTIFICADO, UA_POR_CONECTOR

    assert StfConnector.user_agent == MODO_IDENTIFICADO == UA_POR_CONECTOR["stf"]
    assert not hasattr(stf, "UA_NAVEGADOR") and "Mozilla" not in inspect.getsource(stf)


def test_nenhum_modulo_do_stf_abre_rede_por_conta_propria():
    proibidos = {"http", "urllib.request", "urllib3", "socket", "ssl", "requests", "httpx", "aiohttp"}
    for arq in (Path(stf.__file__), Path(stf_api.__file__)):
        for no in ast.walk(ast.parse(arq.read_text(encoding="utf-8"))):
            nomes = [a.name for a in no.names] if isinstance(no, ast.Import) else [no.module or ""] if isinstance(no, ast.ImportFrom) else []
            assert not {n for n in nomes if n in proibidos or n.split(".")[0] in proibidos}, (arq.name, nomes)


def _corpo_valido(depois=None):
    return stf_api.montar_consulta("acordaos", desde="2031-05-06", ate="2031-05-08", depois_de=depois)


def test_5_s_contados_do_fim_do_pedido_anterior_mesmo_se_o_pedido_demora(api):
    api.duracao = 7.0  # o pedido "demora" mais que o intervalo e AINDA ASSIM há espera depois dele
    con = StfConnector()
    con._pagina_api(_corpo_valido())
    con._pagina_api(_corpo_valido())
    assert api.dormidos == [5.0]


def test_a_espera_desconta_o_tempo_que_passou_no_relogio(api):
    con = StfConnector()
    con._pagina_api(_corpo_valido())
    api.relogio["t"] += 3.0  # 3 s fora de qualquer pedido
    con._pagina_api(_corpo_valido())
    assert api.dormidos == [2.0]
    api.relogio["t"] += 9.0  # passou do intervalo: não dorme
    con._pagina_api(_corpo_valido())
    assert api.dormidos == [2.0]


def test_o_ritmo_vale_para_todo_pedido_a_api_e_nao_so_para_o_laco_da_janela(api):
    con = StfConnector()
    con._pagina_api(_corpo_valido())
    de, ate = _janela("acordaos_rg")
    _coleta(de, ate, bases=("acordaos",))
    assert len(api.chamadas) >= 3 and len(api.dormidos) == len(api.chamadas) - 1 and set(api.dormidos) == {5.0}
    assert stf.RITMO_API_S == 5.0


def test_pedido_que_falha_tambem_conta_para_o_ritmo(api):
    api.por_chamada[1] = HTTPStatusError(503)
    con = StfConnector()
    with pytest.raises(Unavailable):
        con._pagina_api(_corpo_valido())
    con._pagina_api(_corpo_valido())
    assert api.dormidos == [5.0]


# -- janela -----------------------------------------------------------------------------------------------------------


def test_janela_devolve_so_documentos_da_janela_com_identidade_completa(api):
    de, ate = _janela("acordaos_rg")
    docs = _coleta(de, ate, bases=("acordaos",))
    assert sorted(d.metadata["stf"]["api_id"] for d in docs) == _esperados("acordaos", de, ate)
    assert all(d.kind == "acordao" and d.court == "STF" and d.official_id == d.metadata["stf"]["api_id"] for d in docs)
    assert all(de.isoformat() <= d.judgment_date <= ate.isoformat() for d in docs)
    dia = date.fromisoformat(_dias("acordaos_ado")[0])  # janela de um dia: só o que cai nela (inclusiva nas duas pontas)
    assert sorted(d.metadata["stf"]["api_id"] for d in _coleta(dia, dia, bases=("acordaos",))) == _esperados("acordaos", dia, dia)


def test_janela_percorre_as_tres_bases_por_padrao_e_pela_data_de_publicacao(api):
    todos = fx.todos()
    de = date.fromisoformat(min(h["_source"]["publicacao_data"][:10] for h in todos))
    ate = date.fromisoformat(max(h["_source"]["publicacao_data"][:10] for h in todos))
    docs = _coleta(de, ate, campo_data="publicacao")
    assert {d.kind for d in docs} == {"acordao", "decisao_monocratica", "sumula", "sumula_vinculante"} and len(docs) == len(todos)
    assert all(de.isoformat() <= d.publication_date <= ate.isoformat() for d in docs)


def test_pagina_com_todos_os_documentos_do_dia_e_total_igual(api):
    de, ate = _janela("sumulas_1984")
    n = len(fx.hits("sumulas_1984"))
    assert n > 1 and fx.pagina("sumulas_1984")["result"]["hits"]["total"] == {"value": n, "relation": "eq"}  # uma página inteira, sem corte
    docs = _coleta(de, ate, bases=("sumulas",))
    assert len(docs) == len(_esperados("sumulas", de, ate)) and len({d.official_id for d in docs}) == len(docs)
    assert len(api.chamadas) == 2  # a página de dados e a vazia que fecha a base


def test_paginacao_estavel_por_search_after_sem_perder_nem_repetir(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 5)
    de, ate = _janela("sumulas_1984")
    docs = _coleta(de, ate, bases=("sumulas",))
    esperados = _esperados("sumulas", de, ate)
    ids = [d.metadata["stf"]["api_id"] for d in docs]
    assert ids == esperados and len(set(ids)) == len(ids)
    corpos = [json.loads(c["body"]) for c in api.chamadas]
    assert "search_after" not in corpos[0] and corpos[0]["track_total_hits"] is True
    assert corpos[1]["search_after"] == [ids[4]] and corpos[1]["track_total_hits"] is False
    assert len(api.chamadas) == -(-len(ids) // 5) + 1  # a base só termina em página VAZIA


def test_janela_vazia_so_vale_com_total_zero_exato(api):
    api.por_chamada[1] = _resposta(_envelope([]))  # SINTÉTICA: janela sem documentos
    assert _coleta(date(2031, 5, 1), date(2031, 5, 2), bases=("acordaos",)) == []
    assert len(api.chamadas) == 1


@pytest.mark.parametrize("como", ["gte", "sem_total", "total_nulo", "vazia_com_total_positivo"])
def test_primeira_pagina_sem_total_exato_ou_vazia_com_total_nao_e_zero_documentos(api, como):
    if como == "gte":
        api.por_chamada[1] = _resposta(_envelope([], total=0, relacao="gte"))
    elif como == "sem_total":
        api.por_chamada[1] = _resposta(_envelope([], sem_total=True))
    elif como == "total_nulo":
        api.por_chamada[1] = _resposta(b'{"result":{"hits":{"total":null,"hits":[]}}}')
    else:
        api.por_chamada[1] = _resposta(_envelope([], total=7))
    with pytest.raises(Unavailable) as ei:
        _coleta(date(2031, 5, 1), date(2031, 5, 2), bases=("acordaos",))
    assert ei.value.categoria == "resposta_inesperada" and len(api.chamadas) == 1


def test_primeira_pagina_com_documentos_mas_total_gte_nao_entrega_nada(api):
    api.relacao, api.total_extra = "gte", 7
    de, ate = _janela("acordaos_rg")
    entregues = []
    with pytest.raises(Unavailable) as ei:
        for d in coletar_janela(de, ate, bases=("acordaos",)):
            entregues.append(d)
    assert ei.value.evidencia["marcador"] == "stf_api_total_ausente_ou_inexato" and entregues == []


def test_janela_maior_que_o_teto_de_paginas_e_recusada_antes_de_entregar_qualquer_documento(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 5)
    de, ate = _janela("sumulas_1984")
    n = len(fx.hits("sumulas_1984"))
    paginas = -(-n // 5) + 1  # páginas de dados + a vazia final
    monkeypatch.setattr(stf, "MAX_PAGINAS_JANELA", paginas - 1)
    entregues = []
    with pytest.raises(Unavailable, match="stf_api_limite_de_paginas"):
        for d in coletar_janela(de, ate, bases=("sumulas",)):
            entregues.append(d)
    assert entregues == [] and len(api.chamadas) == 1
    monkeypatch.setattr(stf, "MAX_PAGINAS_JANELA", paginas)  # no limite exato passa
    assert len(_coleta(de, ate, bases=("sumulas",))) == n


def test_confere_o_limite_inferior_da_janela_nos_documentos_devolvidos(api):
    api.ignora_filtro = True  # a API devolve tudo da base, inclusive de datas ANTES do início da janela
    dia = date.fromisoformat(_dias("sumulas_1984")[0])
    with pytest.raises(Unavailable) as ei:
        _coleta(dia.replace(year=dia.year + 1), dia.replace(year=dia.year + 40), bases=("sumulas",))
    assert ei.value.evidencia["marcador"] == "stf_api_filtro_ignorado"


def test_confere_o_limite_superior_da_janela_nos_documentos_devolvidos(api):
    api.ignora_filtro = True  # e de datas DEPOIS do fim
    dia = date.fromisoformat(_dias("sumulas_1984")[0])
    with pytest.raises(Unavailable) as ei:
        _coleta(dia.replace(year=dia.year - 40), dia.replace(year=dia.year - 1), bases=("sumulas",))
    assert ei.value.evidencia["marcador"] == "stf_api_filtro_ignorado"


def test_janela_inclui_as_duas_pontas_e_nada_alem(api):
    dia = date.fromisoformat(_dias("sumulas_1984")[0])
    um, antes, depois = timedelta(days=1), dia - timedelta(days=1), dia + timedelta(days=1)
    n = len(_esperados("sumulas", dia, dia))
    assert n > 1 and len(_coleta(dia, dia, bases=("sumulas",))) == n  # início = fim = o dia: entra
    assert len(_coleta(antes, dia, bases=("sumulas",))) == n and len(_coleta(dia, depois, bases=("sumulas",))) == n
    assert _coleta(dia + um, dia + 2 * um, bases=("sumulas",)) == [] and _coleta(dia - 2 * um, antes, bases=("sumulas",)) == []


@pytest.mark.parametrize("extra", [1, -1, 5])
def test_total_exato_que_nao_fecha_nos_dois_sentidos_e_resposta_inesperada(api, extra):
    api.total_extra = extra
    de, ate = _janela("acordaos_rg")
    with pytest.raises(Unavailable) as ei:
        _coleta(de, ate, bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_total_divergente"


def test_cursor_que_nao_avanca_para_sem_repetir_a_pagina(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 1)
    api.altera = lambda pagina: fx.hits("acordaos_rg")[:1]  # a API devolve sempre o mesmo documento
    de, ate = _janela("acordaos_rg")
    with pytest.raises(Unavailable) as ei:
        _coleta(de, ate, bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_sem_progresso" and len(api.chamadas) == 2


def test_pagina_invalida_nao_entrega_nenhum_documento_dela(api):
    def estraga(pagina):  # o segundo documento é SINTÉTICO (a fixture de repercussão geral traz um só)
        outro = json.loads(json.dumps(pagina[0]))
        outro["_id"] = outro["_source"]["id"] = "repercussao-geral99999"
        outro["sort"] = [outro["_id"]]
        outro["_source"]["inteiro_teor_texto"] = 12
        return [pagina[0], outro]
    api.altera = estraga
    api.total_extra = 1
    de, ate = _janela("acordaos_rg")
    entregues = []
    with pytest.raises(Unavailable, match="stf_api_campo_invalido"):
        for d in coletar_janela(de, ate, bases=("acordaos",)):
            entregues.append(d)
    assert entregues == []


# -- falhas: parar, nunca contornar, nunca repetir em laço ---------------------------------------------------------


def _janela_acordaos():
    de, ate = _janela("acordaos_rg")
    return list(coletar_janela(de, ate, bases=("acordaos",)))


def test_202_com_cabecalho_de_borda_e_desafio_com_motivo_proprio_e_sem_nova_tentativa(api):
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert (ei.value.reason, ei.value.categoria) == ("stf_api_desafio_waf", "ambiental_desafio") and ei.value.evidencia["status"] == 202
    assert len(api.chamadas) == 1


def test_202_com_corpo_vazio_e_desafio_sem_categoria_provada(api):
    api.por_chamada[1] = HTTPStatusError(202)
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert (ei.value.reason, ei.value.categoria) == ("stf_api_desafio_202", "resposta_inesperada") and len(api.chamadas) == 1


def test_desafio_no_meio_da_janela_para_e_mantem_o_que_ja_foi_entregue(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 2)
    api.por_chamada[2] = HTTPStatusError(202, desafio="aws_waf")
    de, ate = _janela("sumulas_1984")
    entregues = []
    with pytest.raises(Unavailable, match="stf_api_desafio_waf"):
        for d in coletar_janela(de, ate, bases=("sumulas",)):
            entregues.append(d)
    assert len(entregues) == 2 and len(api.chamadas) == 2


def test_403_e_recusa_da_fonte_e_nao_fim_da_lista(api):
    api.por_chamada[1] = HTTPStatusError(403)
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert ei.value.categoria == "recusa_identificado" and len(api.chamadas) == 1


def test_5xx_nao_e_repetido_em_laco_pelo_coletor(api):
    api.por_chamada[1] = HTTPStatusError(503)
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert ei.value.categoria == "fonte_fora" and len(api.chamadas) == 1


@pytest.mark.parametrize("corpo,mime", [(b"", "application/json"), (b"<!doctype html><html>app</html>", "text/html"),
                                        (b'{"detail":"Excedido"}', "application/json")])
def test_resposta_200_que_nao_e_o_json_esperado_e_indisponivel_e_nao_zero(api, corpo, mime):
    api.por_chamada[1] = _resposta(corpo, mime=mime)
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert ei.value.categoria == "resposta_inesperada" and len(api.chamadas) == 1


def test_200_em_html_nao_e_envelope_legivel_e_bloqueia_o_host(api):
    api.por_chamada[1] = _resposta(b"<html><script src='https://x.awswaf.com/challenge.js'></script>AwsWafIntegration</html>",
                                   mime="text/html")
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert ei.value.categoria == "resposta_inesperada" and len(api.chamadas) == 1
    assert _estado_do_portao()["bloqueio"] is not None  # resposta que não é envelope JSON legível: o host para
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        _janela_acordaos()
    assert len(api.chamadas) == 1


def test_texto_com_captcha_na_jurisprudencia_nao_e_desafio(api):
    h = json.loads(json.dumps(fx.hits("acordaos_ado")[0]))
    h["_source"]["ementa_texto"] += " CAPTCHA, verificação de segurança e reCAPTCHA no formulário."
    api.hits = [h]
    de, ate = _janela("acordaos_ado")
    (doc,) = _coleta(de, ate, bases=("acordaos",))
    assert "CAPTCHA" in doc.ementa


# -- instrumento de captura: janela, nunca termo -----------------------------------------------------------------


def test_plano_de_captura_do_stf_e_uma_pagina_por_janela():
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08", "tamanho": 3}, None)
    assert (plano["url"], plano["metodo"], plano["user_agent"]) == (API, "POST", "identified")
    (etapa,) = plano["etapas"]
    corpo = json.loads(etapa["body"])
    assert corpo["size"] == 3 and corpo["query"]["bool"]["filter"][0]["range"]["julgamento_data"]["lt"] == "2031-05-09"
    assert etapa["headers"]["Content-Type"] == "application/json" and plano["ignore_challenge_kinds"] == stf.API_IGNORA_DESAFIO
    assert plano["reclassificar"] is stf.reclassificar_api


def test_captura_do_stf_leva_o_202_ao_motivo_proprio_do_stf(api):
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    with pytest.raises(Unavailable) as ei:
        captura._buscar(plano, "identificado")
    assert ei.value.reason == "stf_api_desafio_waf"


@pytest.mark.parametrize("desde,ate", [("2031-05-08", "2031-05-07"), ("2026-02-30", "2026-03-01"), ("2031-05-06", "2026-13-01")])
def test_plano_de_captura_recusa_janela_invertida_e_data_inexistente_como_o_conector(api, desde, ate):
    with pytest.raises(stf_api.LimiteDaApi):
        captura._planejar("stf", {"base": "acordaos", "desde": desde, "ate": ate}, None)
    with pytest.raises(stf_api.LimiteDaApi):  # o conector recusa o mesmo (a data inexistente já na montagem)
        StfConnector()._pagina_api(stf_api.montar_consulta("acordaos", desde=desde, ate=ate))
    assert api.chamadas == []


def test_plano_de_captura_aceita_janela_de_um_dia():
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-06"}, None)
    faixa = json.loads(plano["etapas"][0]["body"])["query"]["bool"]["filter"][0]["range"]["julgamento_data"]
    assert (faixa["gte"], faixa["lt"]) == ("2031-05-06", "2031-05-07")


def test_plano_de_captura_chama_conferir_corpo_sobre_o_corpo_que_monta(monkeypatch):
    vistos = []
    monkeypatch.setattr(stf_api, "conferir_corpo", lambda corpo: vistos.append(corpo))
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)
    assert vistos == [plano["parametros"]]
    def recusa(corpo):
        raise stf_api.LimiteDaApi("stf_api_corpo_fora_da_lista")
    monkeypatch.setattr(stf_api, "conferir_corpo", recusa)
    with pytest.raises(stf_api.LimiteDaApi, match="corpo_fora_da_lista"):
        captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)


@pytest.mark.parametrize("consulta", [{"base": "acordaos"}, {"base": "acordaos", "desde": "2031-05-06"},
                                       {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08", "texto": "x"},
                                       {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08", "ids": ["a"]}])
def test_captura_do_stf_exige_janela_e_recusa_termo(consulta):
    with pytest.raises(ValueError):
        captura._planejar("stf", consulta, None)


# -- fixtures ---------------------------------------------------------------------------------------------------------


def test_fixtures_da_api_sao_sinteticas_sem_recibo_e_nenhuma_e_captura():
    from tests.fixture_util import load_fixture, load_meta

    meta = load_meta()
    sinteticas = {k for k in meta if k.startswith("stf_api_janela_")}
    assert sinteticas == set(fx.CHAVES.values())  # nenhuma `__captura`; chaves `stf_api_captura_*` do projeto não quebram este teste
    for chave in fx.CHAVES.values():
        e = meta[chave]
        assert e["categoria"] == "sintetica" and "recibo" in e["proposito"] and "inventad" in e["proposito"]
        assert not {"status", "capturado_em", "origem_metadados"} & set(e)
        assert (e["bytes"], e["sha256"]) == (len(load_fixture(chave)), hashlib.sha256(load_fixture(chave)).hexdigest())
    assert not [k for k, e in meta.items() if e.get("descreve") in set(fx.CHAVES.values())]


def test_fixtures_da_api_sao_inventadas_relator_de_teste_indice_sintetico_sem_partes():
    """Relatoria por rótulo neutro, partes e advogados ausentes, índice sintético: vale para TODAS as fixtures."""
    for nome in fx.CHAVES:
        hits = fx.hits(nome)
        assert hits, nome
        for h in hits:
            s = h["_source"]
            for campo in ("relator_processo_nome", "relator_acordao_nome", "relator_decisao_nome", "presidente_nome"):
                assert s.get(campo) in (None, "RELATOR DE TESTE"), (nome, campo)
            assert "partes" not in s and "advogados" not in s, nome
            assert h["_index"] == "jurisprudencia-idx-sintetico", nome


def load_fixture_texto(chave: str) -> str:
    from tests.fixture_util import load_fixture
    return load_fixture(chave).decode("utf-8")


@pytest.mark.repositorio  # lê scripts/, que a wheel não leva
def test_roteiro_de_captura_so_pede_janelas_e_o_instrumento_aceita_cada_uma(capsys):
    roteiro = _script("capturar_stf_janela")
    assert roteiro.main([]) == 0 and "--executar" in capsys.readouterr().out
    chaves = [c for c, _ in roteiro.PEDIDOS]
    assert not set(chaves) & set(fx.CHAVES.values())  # as capturas do projeto nunca colidem com as sintéticas dos testes
    assert roteiro.main(["--chave", "stf_api_captura_sumulas"]) == 0 and capsys.readouterr().out.count("stf_api_captura_sumulas") == 1
    for chave, consulta in roteiro.PEDIDOS:
        assert {"desde", "ate"} <= set(consulta)
        captura._planejar("stf", consulta, None)
        cmd = roteiro.comando(chave, consulta, Path("/tmp/saida"))
        assert "--consulta" in cmd and "identificado" in cmd


def _script(nome: str):
    import importlib.util

    raiz = Path(captura.__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(nome, raiz / "scripts" / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


# -- portão e estado ----------------------------------------------------------------------------------------


_SH = {"total": 5, "successful": 5, "skipped": 0, "failed": 0}


@pytest.mark.parametrize("shards,marcador", [
    ({**_SH, "failed": "1", "successful": 4}, "stf_api_shards_invalido"), ({**_SH, "failed": None}, "stf_api_shards_invalido"),
    ({"total": 5, "successful": 5, "skipped": 0}, "stf_api_shards_invalido"), ({**_SH, "failed": True}, "stf_api_shards_invalido"),
    ({**_SH, "failed": -1}, "stf_api_shards_invalido"), ({**_SH, "failed": 1.0}, "stf_api_shards_invalido"),
    ({**_SH, "successful": "5"}, "stf_api_shards_invalido"), ({"successful": 5, "skipped": 0, "failed": 0}, "stf_api_shards_invalido"),
    ({"total": 5, "failed": 0}, "stf_api_shards_invalido"), ({"total": 5, "successful": 5, "failed": 0}, "stf_api_shards_invalido"),
    ({**_SH, "failures": []}, "stf_api_shards_invalido"), ({**_SH, "failures": [{"reason": "x"}]}, "stf_api_shards_invalido"),
    ({"total": 0, "successful": 0, "skipped": 0, "failed": 0}, "stf_api_shards_invalido"),
    ([], "stf_api_shards_invalido"), ("ok", "stf_api_shards_invalido"), (None, "stf_api_shards_invalido"), ({}, "stf_api_shards_invalido"),
    ({"total": 5, "successful": 3, "skipped": 2, "failed": 0}, "stf_api_resposta_parcial"),
    ({"total": 5, "successful": 0, "skipped": 5, "failed": 0}, "stf_api_resposta_parcial"),
    ({"total": 5, "successful": 5, "skipped": 2, "failed": 0}, "stf_api_resposta_parcial"),
    ({"total": 5, "successful": 4, "skipped": 0, "failed": 1}, "stf_api_resposta_parcial"),
    ({"total": 5, "successful": 4, "skipped": 0, "failed": 0}, "stf_api_resposta_parcial"),
])
def test_shards_so_na_forma_fechada_e_nunca_pagina_valida(shards, marcador):
    pagina = json.loads(_envelope([] if marcador.endswith("parcial") else fx.hits("acordaos_rg"), total=0 if marcador.endswith("parcial") else None))
    pagina["result"]["_shards"] = shards
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.categoria == "resposta_inesperada" and ei.value.evidencia["marcador"] == marcador
    if marcador.endswith("invalido"):
        sem = json.loads(_envelope(fx.hits("acordaos_rg")))
        del sem["result"]["_shards"]  # sem `_shards` também não é o formato das capturas
        with pytest.raises(Unavailable) as ei:
            stf_api.ler_envelope(json.dumps(sem))
        assert ei.value.evidencia["marcador"] == "stf_api_envelope"


def test_shards_das_fixtures_passam():
    for nome in fx.CHAVES:
        assert stf_api.ler_envelope(json.dumps(fx.pagina(nome))).hits


def test_resposta_parcial_com_failed_texto_e_zero_hits_nao_vira_janela_vazia(api):
    parcial = json.loads(_envelope([], total=0))
    parcial["result"]["_shards"] = {"total": 5, "successful": 4, "failed": "1"}
    api.por_chamada[1] = _resposta(json.dumps(parcial).encode())
    with pytest.raises(Unavailable) as ei:
        _coleta(date(2031, 5, 6), date(2031, 5, 8), bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_shards_invalido" and len(api.chamadas) == 1


def test_timed_out_ausente_ou_nao_booleano_tambem_e_recusado():
    for valor in ("false", 0, None):
        pagina = json.loads(_envelope(fx.hits("acordaos_rg")))
        pagina["result"]["timed_out"] = valor
        with pytest.raises(Unavailable) as ei:
            stf_api.ler_envelope(json.dumps(pagina))
        assert ei.value.evidencia["marcador"] == "stf_api_envelope"
    pagina = json.loads(_envelope(fx.hits("acordaos_rg")))
    pagina["result"]["timed_out"] = True
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.evidencia["marcador"] == "stf_api_resposta_parcial"


def _vazio_json(**mexe) -> str:
    pagina = json.loads(_envelope([], total=0))
    for caminho, valor in mexe.items():
        alvo = pagina
        *pais, ultimo = caminho.split("__")
        for k in pais:
            alvo = alvo[k]
        alvo[ultimo] = valor
    return json.dumps(pagina)


def test_chave_duplicada_no_envelope_e_recusada_mesmo_com_o_ultimo_valor_bom():
    bom = _vazio_json()
    assert stf_api.ler_envelope(bom).hits == []
    duplicado = bom.replace('"timed_out": false', '"timed_out": true, "timed_out": false')
    assert duplicado != bom and json.loads(duplicado)["result"]["timed_out"] is False  # o json.loads comum guardaria o último
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(duplicado)
    assert ei.value.evidencia["marcador"] == "stf_api_envelope"


@pytest.mark.parametrize("onde,chave", [("", "extra"), ("result", "terminated_early"), ("result__hits", "aggregations"),
                                         ("result__hits__total", "extra")])
def test_chave_fora_do_conjunto_do_esquema_e_recusada(onde, chave):
    pagina = json.loads(_vazio_json())
    alvo = pagina
    for k in [k for k in onde.split("__") if k]:
        alvo = alvo[k]
    alvo[chave] = True
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.evidencia["marcador"] == "stf_api_envelope"


def test_chave_nova_no_hit_e_recusada_e_as_conhecidas_passam():
    pagina = json.loads(_envelope(fx.hits("acordaos_rg")))
    pagina["result"]["hits"]["hits"][0]["highlight"] = {}
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.evidencia["marcador"] == "stf_api_hit"
    for nome in fx.CHAVES:  # `_ignored`, `_index` e `_score` aparecem nas fixtures
        assert stf_api.ler_envelope(json.dumps(fx.pagina(nome)))


def test_resposta_interrompida_com_zero_hits_nao_vira_janela_vazia(api):
    api.por_chamada[1] = _resposta(_vazio_json(result__terminated_early=True).encode())
    with pytest.raises(Unavailable) as ei:
        _coleta(date(2031, 5, 6), date(2031, 5, 8), bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_envelope" and len(api.chamadas) == 1


def _acordao_minimo(**campos) -> dict:
    """Entrada MONTADA mínima (sintética, sem nome de pessoa): só o que o esquema exige mais o que o teste varia."""
    fonte = {"id": "repercussao-geral1", "base": "acordaos", "titulo": "RE 1 RG", "processo_numero": 1,
             "processo_classe_processual_unificada_classe_sigla": "RE", "processo_codigo_completo": "RE 1 RG",
             "julgamento_data": "2031-05-06", "publicacao_data": "2031-05-20", "inteiro_teor_texto": "texto"}
    fonte.update(campos)
    return {"id": fonte["id"], "source": fonte, "sort": [fonte["id"]]}


def test_indicador_de_repercussao_geral_e_o_valor_bruto_da_fonte_e_nao_leitura_do_resultado():
    for bruto in (True, False):  # o campo da fonte é publicado como veio, sob o nome do campo
        p = stf_api.parse_hit("acordaos", _acordao_minimo(is_repercussao_geral=bruto,
                                                          acordao_ata="O Tribunal reconheceu a inexistência de repercussão geral."))
        assert p.metadata["stf"]["is_repercussao_geral"] is bruto and "repercussao_geral" not in p.metadata["stf"]
    for src in (_acordao_minimo(), _acordao_minimo(is_repercussao_geral=None)):  # ausente ou nulo na fonte: ausente na saída
        assert "is_repercussao_geral" not in stf_api.parse_hit("acordaos", src).metadata["stf"]
    rg = stf_api.parse_hit("acordaos", _hit("acordaos_rg"))  # RE 9.876.543: indicador verdadeiro, valor do próprio hit
    assert rg.metadata["stf"]["is_repercussao_geral"] is True
    sem = _hit("acordaos_ado")  # a captura do ADO traz o indicador falso
    assert stf_api.parse_hit("acordaos", sem).metadata["stf"]["is_repercussao_geral"] is False


@pytest.mark.parametrize("valor", ["2031-05-06 a confirmar", "2031-05-06T00:00:00", "20310506", "2031-05-6", "06/05/2031",
                                   "2031-05-06\n", " 2031-05-06", "2031-05-06 "])
def test_data_do_indice_so_vale_inteira_e_nunca_pelo_prefixo(valor):
    h = fx.hits("acordaos_rg")[0]
    src = {**h["_source"], "julgamento_data": valor}
    assert stf_api.parse_hit("acordaos", {"id": h["_id"], "source": src, "sort": h["sort"]}).judgment_date is None


@pytest.mark.parametrize("valor", ["2031-05-06 a confirmar", "2031-05-06T00:00:00", "2031-05-06\n", "2031-05-06 "])
def test_janela_recusa_documento_cuja_data_so_casa_pelo_prefixo(api, valor):
    h = fx.hits("acordaos_rg")[0]
    api.hits = [{**h, "_source": {**h["_source"], "julgamento_data": valor}}]  # o filtro do servidor falso olha o prefixo, como o da API
    with pytest.raises(Unavailable) as ei:
        _coleta(date(2031, 5, 6), date(2031, 5, 6), bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_filtro_ignorado"


def test_data_publicada_e_a_do_indice_mesmo_quando_o_cabecalho_do_inteiro_teor_difere():
    (p,) = _parse("acordaos", "acordaos_rg")
    assert p.judgment_date == "2031-05-06"  # o índice diz 06/05
    assert "07/05/2031" in p.text[:400] and "06/05/2031" not in p.text[:400]  # o cabeçalho do inteiro teor diz 11/11


def _servidor(api, paginas: dict):
    """Servidor falso por ordem de chamada: `paginas[n]` = (hits, total)."""
    def srv(url, **kw):
        api.chamadas.append({"url": url, **kw})
        hits, total = paginas.get(len(api.chamadas), ([], 0))
        return _resposta(_envelope(hits, total=total))
    return srv


def test_pagina_com_total_menor_que_os_hits_nao_entrega_nenhum_documento(api, monkeypatch):
    h = fx.hits("acordaos_ado")[0]
    monkeypatch.setattr(httputil, "transport_fetch", _servidor(api, {1: ([h], 0)}))  # total 0, relation eq, e um hit válido
    d = date.fromisoformat(h["_source"]["julgamento_data"][:10])
    it = coletar_janela(d, d, bases=("acordaos",))
    with pytest.raises(Unavailable) as ei:
        next(it)  # nenhum documento sai antes da recusa
    assert ei.value.evidencia["marcador"] == "stf_api_total_divergente"


def test_pagina_com_mais_hits_que_o_size_nao_entrega_nenhum_documento(api, monkeypatch):
    base = fx.hits("acordaos_ado")[0]
    lista = []
    for i in range(stf.TAMANHO_PAGINA + 1):
        x = json.loads(json.dumps(base))
        x["_id"] = x["_source"]["id"] = f"sjur{i:05d}"
        x["sort"] = [x["_id"]]
        lista.append(x)
    monkeypatch.setattr(httputil, "transport_fetch", _servidor(api, {1: (lista, len(lista))}))
    d = date.fromisoformat(base["_source"]["julgamento_data"][:10])
    with pytest.raises(Unavailable) as ei:
        next(coletar_janela(d, d, bases=("acordaos",)))
    assert ei.value.evidencia["marcador"] == "stf_api_total_divergente"


def test_pagina_seguinte_curta_e_recusada_antes_de_entregar_seus_documentos(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 5)
    de, ate = _janela("sumulas_1984")
    chamada = {"n": 0}

    def altera(pagina):
        chamada["n"] += 1
        return pagina[:4] if chamada["n"] == 2 else pagina  # a 2ª página vem com 4 de 5
    api.altera = altera
    entregues = []
    with pytest.raises(Unavailable) as ei:
        for d in coletar_janela(de, ate, bases=("sumulas",)):
            entregues.append(d)
    assert ei.value.evidencia["marcador"] == "stf_api_total_divergente" and len(entregues) == 5


def test_pagina_seguinte_com_sobra_de_id_distinto_e_crescente_e_recusada_so_pela_contagem(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 2)
    a, b, c = fx.hits("sumulas_1984")[:3]
    c = json.loads(json.dumps(c))
    c["_id"] = c["_source"]["id"] = "seq-sumula99999"  # id distinto e maior que os anteriores: nenhuma outra trava pega
    c["sort"] = [c["_id"]]
    api.hits = [a, b]
    chamada = {"n": 0}

    def altera(pagina):
        chamada["n"] += 1
        return pagina + [c] if chamada["n"] == 2 else pagina  # total declarado 2: a 2ª página (esperada vazia) traz um 3º hit
    api.altera = altera
    it = coletar_janela(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",))
    dois_primeiros = sorted(fx.hits("sumulas_1984"), key=lambda h: h["_id"])[:2]  # sai da fixture gravada, não de um número fixo
    assert [next(it).official_id, next(it).official_id] == [_parse("sumulas", "sumulas_1984")[fx.hits("sumulas_1984").index(h)].official_id
                                                            for h in dois_primeiros]
    with pytest.raises(Unavailable) as ei:
        next(it)  # a segunda página
    assert ei.value.evidencia["marcador"] == "stf_api_total_divergente" and chamada["n"] == 2


@pytest.mark.parametrize("ajuste", [
    {"processo_numero": "708"},  # só o número trocado: título e código completo ainda dizem 707
    {"processo_numero": 708},
    {"processo_codigo_completo": "ADO 708 MC-Ref"},
    {"titulo": "ADO 708 MC-Ref"},
    {"processo_classe_processual_unificada_classe_sigla": "ADI"},
])
def test_numero_ou_classe_que_discordam_do_titulo_e_do_codigo_completo_recusam(ajuste):
    h = _hit("acordaos_ado")
    h["source"] = {**h["source"], **ajuste}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("acordaos", h)
    assert ei.value.categoria == "resposta_inesperada" and ei.value.evidencia["marcador"] == "stf_api_processo_divergente"


@pytest.mark.parametrize("ajuste", [
    {"titulo": "ADO nº 707 MC-Ref", "processo_codigo_completo": "ADO nº 707 MC-Ref", "processo_numero": "708"},
    {"titulo": "ADO-707 MC-Ref", "processo_codigo_completo": "ADO-707 MC-Ref", "processo_numero": "708"},
    {"titulo": "MC-Ref na ADO 707", "processo_codigo_completo": "MC-Ref na ADO 707", "processo_numero": "708"},
    {"titulo": None, "processo_codigo_completo": None, "processo_numero": "708"},
    {"titulo": "ADO 707 MC-Ref", "processo_codigo_completo": "ADO nº 707 MC-Ref"},  # só um dos dois é lido: sem conferência
    {"titulo": "ADO nº 707 MC-Ref", "processo_codigo_completo": "ADO 707 MC-Ref"},
])
def test_processo_que_titulo_e_codigo_nao_permitem_conferir_nao_tem_resposta(ajuste):
    h = _hit("acordaos_ado")
    h["source"] = {**h["source"], **ajuste}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("acordaos", h)
    assert ei.value.evidencia["marcador"] == "stf_api_processo_nao_conferido"


@pytest.mark.parametrize("numero", ["0707", "707.", "7 07", "+707", "0"])
def test_numero_do_campo_proprio_so_canonico(numero):
    h = _hit("acordaos_ado")
    h["source"] = {**h["source"], "processo_numero": numero}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("acordaos", h)
    assert ei.value.evidencia["marcador"] == "stf_api_processo_nao_canonico"


@pytest.mark.parametrize("forma", ["ADO 0707 MC-Ref", "ADO 707. MC-Ref", "ADO 7..07 MC-Ref", "ADO 7 07 MC-Ref", "ADO 707.", "ADO 7..07", "ADO 7 07"])
def test_numero_zero_a_esquerda_ou_ponto_perdido_no_titulo_nao_se_arruma(forma):
    """`ADO 707.`, `ADO 7..07` e `ADO 7 07` (com e sem sufixo) recusam; a gramática fechada não conserta nenhuma."""
    assert _recusa("acordaos", _ado(titulo=forma, processo_codigo_completo=forma)) == "stf_api_processo_nao_conferido"


def test_sigla_sai_em_maiusculas_e_a_fixture_concorda_nas_tres_fontes():
    h = _hit("acordaos_ado")
    h["source"] = {**h["source"], "titulo": "ado 707 MC-Ref", "processo_codigo_completo": "ado 707 MC-Ref",
                   "processo_classe_processual_unificada_classe_sigla": "ado"}
    p = stf_api.parse_hit("acordaos", h)
    assert (p.class_name, p.metadata["processo"]) == ("ADO", "707")
    for base, nome in (("acordaos", "acordaos_ado"), ("acordaos", "acordaos_rg"), ("decisoes", "decisao_adi")):
        p = stf_api.parse_hit(base, _hit(nome))
        assert p.class_name.isupper() and p.metadata["processo"].isdigit() and p.metadata["processo"][0] != "0"


def test_numero_da_decisao_que_discorda_do_titulo_recusa_e_o_que_concorda_passa():
    h = _hit("decisao_adi")
    assert stf_api.parse_hit("decisoes", h).metadata["processo"] == "9501"
    h["source"] = {**h["source"], "processo_numero": "7689"}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("decisoes", h)
    assert ei.value.evidencia["marcador"] == "stf_api_processo_divergente"


def test_base_repetida_em_bases_recusa_na_validacao_e_nao_faz_pedido(api):
    d = date(2027, 8, 17)
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_base_repetida"):
        coletar_janela(d, d, bases=("sumulas", "sumulas"))
    assert api.chamadas == []


_CONSULTA_CAPTURA = {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-06", "tamanho": 1}


def _captura(api, tmp_path, corpo: bytes, mime: str = "application/json", consulta=None):
    api.por_chamada[len(api.chamadas) + 1] = _resposta(corpo, mime=mime)
    destino = tmp_path / f"d{len(list(tmp_path.iterdir()))}"
    reg = captura.capturar("stf", consulta or _CONSULTA_CAPTURA, destino=destino, sonda=True, user_agent="identificado")
    return reg, destino


@pytest.mark.parametrize("corpo,mime,marcador", [
    (b"<html>CAPTCHA</html>", "text/html", "stf_api_tipo_inesperado"),
    (b'{"detail":"x"}', "application/json", "stf_api_envelope"),
    (b"", "application/json", "stf_api_envelope"),
])
def test_captura_so_grava_json_com_o_envelope_aceito_pelo_conector(api, tmp_path, corpo, mime, marcador):
    reg, destino = _captura(api, tmp_path, corpo, mime)
    assert reg.unavailable and reg.evidencia["marcador"] == marcador and reg.arquivo is None
    assert not [p for p in destino.iterdir() if not p.name.endswith(".captura.json")]  # só o registro, nenhum corpo


def test_captura_recusa_envelope_bom_com_tipo_errado_e_grava_o_aceito(api, tmp_path):
    reg, _ = _captura(api, tmp_path, _envelope(fx.hits("acordaos_rg")), "text/html")
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_tipo_inesperado"
    _liberar_host()  # resposta ilegível bloqueou o host
    reg, destino = _captura(api, tmp_path, _envelope(fx.hits("acordaos_rg")))  # o envelope aceito continua capturável
    assert not reg.unavailable and reg.arquivo and (destino / reg.arquivo).is_file()


def test_captura_nao_grava_pagina_que_a_coleta_recusaria(api, tmp_path):
    h = fx.hits("acordaos_ado")[0]
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 1}
    reg, destino = _captura(api, tmp_path, _envelope([h], total=0), consulta=consulta)  # total 0 com um hit
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_total_divergente" and reg.arquivo is None
    reg, _ = _captura(api, tmp_path, _envelope([h], total=1, relacao="gte"), consulta=consulta)
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_total_ausente_ou_inexato"
    h2 = json.loads(json.dumps(h))
    h2["_id"] = h2["_source"]["id"] = "sjur999999"
    h2["sort"] = [h2["_id"]]
    reg, _ = _captura(api, tmp_path, _envelope([h, h2], total=2), consulta=consulta)  # mais hits (2) que o `size` pedido (1)
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_total_divergente"
    fora = {"base": "acordaos", "desde": "2020-01-01", "ate": "2020-01-01", "tamanho": 1}  # documento fora da janela pedida
    reg, _ = _captura(api, tmp_path, _envelope([h], total=1), consulta=fora)
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_filtro_ignorado"
    reg, _ = _captura(api, tmp_path, _envelope([h], total=1), consulta=consulta)  # a página consistente é capturada
    assert not reg.unavailable


def test_captura_passa_pelo_mesmo_relogio_de_5_s_da_coleta(api, tmp_path):
    StfConnector()._pagina_api(_corpo_valido())
    _captura(api, tmp_path, _envelope([]))  # uma captura logo depois de um pedido da coleta: espera os 5 s
    _captura(api, tmp_path, _envelope([]))  # e outra captura logo depois da captura
    assert api.dormidos == [5.0, 5.0] and len(api.chamadas) == 3


def test_nenhum_pedido_da_api_segue_redirecionamento(api):
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)
    assert plano["max_redirects"] == 0 and plano["mimes"] == frozenset({"application/json"})
    captura._buscar(plano, "identificado")
    StfConnector()._pagina_api(_corpo_valido())
    assert [c["max_redirects"] for c in api.chamadas] == [0, 0]


def test_ritmo_entre_coletas_concorrentes_do_mesmo_processo(monkeypatch, ligada):
    import threading
    import time

    inicios, fins = [], []

    def srv(url, **kw):
        inicios.append(time.monotonic())
        time.sleep(0.05)
        fins.append(time.monotonic())
        return _resposta(_envelope([]))
    monkeypatch.setattr(httputil, "transport_fetch", srv)
    monkeypatch.setattr(stf, "_relogio", time.time)
    monkeypatch.setattr(stf, "_dormir", time.sleep)
    monkeypatch.setattr(stf, "RITMO_API_S", 0.3)
    ts = [threading.Thread(target=lambda: StfConnector()._pagina_api(_corpo_valido())) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(inicios) == 3
    inicios.sort()
    fins.sort()
    # cada pedido começa >= RITMO depois do FIM do anterior (tolerância do relógio)
    assert all(inicios[i + 1] - fins[i] >= 0.3 - 0.02 for i in range(2)), (inicios, fins)


def test_o_corpo_devolvido_nao_compartilha_a_lista_de_campos_com_o_modulo():
    q = stf_api.montar_consulta("sumulas", desde="2026-01-01", ate="2026-01-02")
    q["_source"].append("*")
    assert "*" not in stf_api.CAMPOS_FONTE["sumulas"]
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_corpo_fora_da_lista"):
        stf_api.conferir_corpo(q)  # o corpo adulterado não passa pela porta única
    outra = stf_api.montar_consulta("sumulas", desde="2026-01-01", ate="2026-01-02")
    assert "*" not in outra["_source"] and outra["_source"] is not stf_api.CAMPOS_FONTE["sumulas"]
    stf_api.conferir_corpo(outra)


@pytest.mark.parametrize("lado", ["desde", "ate"])
@pytest.mark.parametrize("valor", ["20310506", "2031-W19-2", "2031-05-06\n", "2026-1-10", "٢٠٣١-٠٥-٠٦", "2031-05-06T00:00", " 2031-05-06"])
def test_data_da_janela_so_no_formato_estrito_aaaa_mm_dd(lado, valor):
    d = {"desde": "2031-05-06", "ate": "2031-05-08"}
    with pytest.raises(stf_api.LimiteDaApi, match=f"stf_api_data_invalida:{lado}"):
        stf_api.montar_consulta("acordaos", **{**d, lado: valor})
    inicio, fim = ("2031-05-06", "2031-05-08")
    with pytest.raises(stf_api.LimiteDaApi, match="stf_api_data_invalida"):
        coletar_janela(valor if lado == "desde" else inicio, valor if lado == "ate" else fim)


def test_numero_de_sumula_gigante_e_indisponivel_e_nao_value_error():
    n = "1" * 4301
    h = _hit("sumulas")
    h["source"] = {**h["source"], "titulo": f"Súmula Vinculante {n}", "sumula_numero": n}
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit("sumulas", h)
    assert ei.value.categoria == "resposta_inesperada" and ei.value.evidencia["marcador"] == "stf_api_classe_ambigua"
    for tam in (10, 40):
        h["source"] = {**h["source"], "titulo": f"Súmula Vinculante {'7' * tam}", "sumula_numero": "7" * tam}
        with pytest.raises(Unavailable) as ei:
            stf_api.parse_hit("sumulas", h)
        assert ei.value.evidencia["marcador"] == "stf_api_classe_ambigua"


def test_decisao_sem_o_indicador_de_presidencia_nao_afirma_que_nao_e_da_presidencia():
    h = _hit("decisao_adi")
    assert stf_api.parse_hit("decisoes", h).metadata["stf"]["presidencia"] is False  # a fixture traz `false`
    for valor in (None, "ausente"):
        fonte = {k: v for k, v in h["source"].items() if k != "is_decisao_presidencia"}
        if valor is None:
            fonte["is_decisao_presidencia"] = None
        p = stf_api.parse_hit("decisoes", {**h, "source": fonte})
        assert "presidencia" not in p.metadata["stf"] and p.organ is None
    fonte = {**h["source"], "is_decisao_presidencia": True, "presidente_nome": "PRESIDENTE X"}
    p = stf_api.parse_hit("decisoes", {**h, "source": fonte})
    assert p.metadata["stf"]["presidencia"] is True and p.organ == "Presidência"


def test_total_exato_que_muda_entre_paginas_recusa_na_pagina_em_que_mudou(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 5)
    de, ate = _janela("sumulas_1984")
    n = len(fx.hits("sumulas_1984"))
    api.total_depois = n + 1  # a 2ª página declara um total exato diferente do da 1ª
    entregues = []
    with pytest.raises(Unavailable) as ei:
        for d in coletar_janela(de, ate, bases=("sumulas",)):
            entregues.append(d)
    assert ei.value.evidencia["marcador"] == "stf_api_total_mudou" and len(entregues) == 5 and len(api.chamadas) == 2
    api.chamadas.clear()
    api.total_depois = n  # o mesmo total exato nas seguintes não é mudança
    assert len(_coleta(de, ate, bases=("sumulas",))) == n


def _duas_sumulas_919(texto_b: str | None):
    a = json.loads(json.dumps(next(h for h in fx.hits("sumulas_1984") if str(h["_source"]["sumula_numero"]) == "919")))
    b = json.loads(json.dumps(a))
    b["_id"] = b["_source"]["id"] = "seq-sumula9190"  # outro id da API, maior que o primeiro, mesmo identificador jurídico
    b["sort"] = [b["_id"]]
    if texto_b is not None:
        b["_source"]["sumula_texto"] = texto_b
    return a, b


def test_mesmo_official_id_com_conteudo_diferente_na_janela_recusa(api):
    api.hits = list(_duas_sumulas_919("Texto diferente do enunciado."))
    it = coletar_janela(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",))
    with pytest.raises(Unavailable) as ei:
        next(it)  # a página inteira é recusada antes de entregar o primeiro
    assert ei.value.evidencia["marcador"] == "stf_api_identificador_repetido"


def test_mesmo_official_id_em_paginas_diferentes_com_conteudo_diferente_recusa_na_segunda(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 1)
    api.hits = list(_duas_sumulas_919("Texto diferente do enunciado."))
    it = coletar_janela(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",))
    assert next(it).official_id == "Súmula 919"
    with pytest.raises(Unavailable) as ei:
        next(it)
    assert ei.value.evidencia["marcador"] == "stf_api_identificador_repetido" and ei.value.evidencia["official_id"] == "Súmula 919"


def test_mesmo_official_id_com_o_mesmo_conteudo_nao_e_conflito(api):
    api.hits = list(_duas_sumulas_919(None))
    docs = _coleta(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",))
    assert [d.official_id for d in docs] == ["Súmula 919", "Súmula 919"]


# -- 3ª rodada, decisões 1 e 13: o processo só pela gramática fechada ----------------------------------------------------


def _ado(**campos) -> dict:
    h = _hit("acordaos_ado")
    h["source"] = {**h["source"], **campos}
    return h


def _recusa(base: str, h: dict) -> str:
    with pytest.raises(Unavailable) as ei:
        stf_api.parse_hit(base, h)
    assert ei.value.categoria == "resposta_inesperada"
    return ei.value.evidencia["marcador"]


@pytest.mark.parametrize("forma", [
    "ADO 707-708", "ADO 707/708", "ADO 707e7", "ADO 707ª", "ADO 707٣", "ADO 7.07 MC-Ref", "ADO 707. MC-Ref", "ADO 707.. MC",
    "ADO 707.", "ADO 7..07", "ADO 7 07", "ADO 7 07 MC-Ref", "ADO 0707 MC-Ref", "ADO  707 MC-Ref",
    "ADO 707 MC Ref!", "ADO 707 ٣",
])
def test_processo_fora_da_gramatica_fechada_recusa_sem_arrumar_nada_marcador_gramatica3(forma):
    """Título e código IGUAIS e fora de `SIGLA número [sufixos]`: nenhum número é lido por prefixo (nem com `processo_numero`)."""
    assert _recusa("acordaos", _ado(titulo=forma, processo_codigo_completo=forma, processo_numero="707")) == \
        "stf_api_processo_nao_conferido"


def test_titulo_e_codigo_com_sufixos_diferentes_recusam_com_o_mesmo_numero_marcador_sufixo3():
    """Caso: «ADO 707 ED» no título e «ADO 707 MC-Ref» no código (e o inteiro teor do referendo)."""
    assert _recusa("acordaos", _ado(titulo="ADO 707 ED")) == "stf_api_processo_divergente"
    assert _recusa("acordaos", _ado(processo_codigo_completo="ADO 707")) == "stf_api_processo_divergente"
    assert _recusa("acordaos", _ado(titulo="ADO 707 MC-Ref ED", processo_codigo_completo="ADO 707 ED MC-Ref")) == \
        "stf_api_processo_divergente"


def test_titulo_e_codigo_iguais_em_todas_as_fixtures_conf3():
    for base, nome in (("acordaos", "acordaos_ado"), ("acordaos", "acordaos_rg"), ("decisoes", "decisao_adi")):
        for h in fx.hits(nome):
            assert h["_source"]["titulo"] == h["_source"]["processo_codigo_completo"]
            stf_api.parse_hit(base, _hit(nome))  # e a gramática fechada aceita as três


@pytest.mark.parametrize("numero", [" 707 ", "707\n", " 707", "707 ", "٣٨", "３８"])
def test_processo_numero_nao_e_aparado_e_so_aceita_digitos_ascii_marcador_strip3(numero):
    assert _recusa("acordaos", _ado(processo_numero=numero)) == "stf_api_processo_nao_canonico"
    assert _recusa("decisoes", {**_hit("decisao_adi"), "source": {**_hit("decisao_adi")["source"], "processo_numero": numero}}) \
        == "stf_api_processo_nao_canonico"


# -- 3ª rodada, decisões 3, 4, 14 e 16: envelope, total das páginas seguintes e valores -----------------------------------


def _duas_paginas(api, monkeypatch):
    monkeypatch.setattr(stf, "TAMANHO_PAGINA", 1)
    api.hits = list(_duas_sumulas_919(None))
    return coletar_janela(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",))


@pytest.mark.parametrize("relacao,total", [("gte", 2), ("eq", 3), ("eq", 1), ("gte", 3)])
def test_total_que_vem_na_pagina_seguinte_tem_de_ser_eq_e_igual_ao_da_primeira_marcador_total3(api, monkeypatch, relacao, total):
    api.total_depois, api.relacao_depois = total, relacao
    it = _duas_paginas(api, monkeypatch)
    assert next(it).official_id == "Súmula 919"
    with pytest.raises(Unavailable) as ei:
        next(it)
    assert ei.value.evidencia["marcador"] == "stf_api_total_mudou"


@pytest.mark.parametrize("total", ["erro", 2, None, [], {"value": "2", "relation": "eq"}, {"value": 2}, {"value": 2, "relation": 1}])
def test_total_malformado_na_pagina_seguinte_nao_e_tratado_como_ausente_marcador_total3(api, monkeypatch, total):
    it = _duas_paginas(api, monkeypatch)
    assert next(it).official_id == "Súmula 919"
    h2 = api.hits[1]
    pagina = json.loads(_envelope([h2], total=2))
    pagina["result"]["hits"]["total"] = total
    api.por_chamada[2] = _resposta(json.dumps(pagina).encode())
    with pytest.raises(Unavailable) as ei:
        next(it)
    assert ei.value.evidencia["marcador"] in {"stf_api_total_mudou", "stf_api_envelope", "stf_api_total_invalido"}


def test_total_ausente_na_pagina_seguinte_continua_permitido_marcador_total3(api, monkeypatch):
    docs = list(_duas_paginas(api, monkeypatch))
    assert len(docs) == 2 and api.chamadas[1]["body"] and b"total" not in api.chamadas[1]["body"].replace(b"track_total_hits", b"")


def _mexe_pagina(**caminhos) -> str:
    """Página da ADO (um hit) com os caminhos trocados (`result__hits__max_score=...`); `__del__` no valor remove a chave."""
    pagina = fx.pagina("acordaos_ado")
    for caminho, valor in caminhos.items():
        alvo = pagina
        *pais, ultimo = caminho.split("__")
        for k in pais:
            alvo = alvo[int(k)] if isinstance(alvo, list) else alvo[k]
        if valor == "__del__":
            del alvo[ultimo]
        else:
            alvo[ultimo] = valor
    return json.dumps(pagina)


def test_a_pagina_da_ado_passa_sem_mexer_marcador_env3():
    assert len(stf_api.ler_envelope(_mexe_pagina()).hits) == 1


@pytest.mark.parametrize("caminhos", [
    {"result__hits__max_score": "__del__"}, {"result__hits__max_score": 1.5}, {"result__hits__max_score": "1"},
    {"result__hits__hits__0___index": "__del__"}, {"result__hits__hits__0___index": 7}, {"result__hits__hits__0___index": None},
    {"result__hits__hits__0___score": "__del__"}, {"result__hits__hits__0___score": 1.0},
    {"result__hits__hits__0___ignored": "x"}, {"result__hits__hits__0___ignored": [1]},
    {"search_id": "x"}, {"search_id": True}, {"search_id": None}, {"search_id": 1.5},
], ids=lambda c: "-".join(f"{k.split('__')[-1]}={v}" for k, v in c.items()))
def test_envelope_exige_o_que_o_esquema_exige_com_o_tipo_fechado_marcador_env3(caminhos):
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(_mexe_pagina(**caminhos))
    assert ei.value.categoria == "resposta_inesperada" and ei.value.evidencia["marcador"] in {"stf_api_envelope", "stf_api_hit"}


def test_pagina_vazia_sem_max_score_nao_vira_janela_vazia_marcador_env3():
    pagina = json.loads(_envelope([], total=0))
    del pagina["result"]["hits"]["max_score"]
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(json.dumps(pagina))
    assert ei.value.evidencia["marcador"] == "stf_api_envelope"


@pytest.mark.parametrize("took", [True, False, 1.5, -1, "5", None, [], {}])
def test_took_so_inteiro_nao_negativo_marcador_valores3(took):
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(_mexe_pagina(result__took=took))
    assert ei.value.evidencia["marcador"] == "stf_api_envelope"


@pytest.mark.parametrize("onde", [r'"took": \d+', r'"max_score": null', r'"search_id": \d+'])
@pytest.mark.parametrize("constante", ["NaN", "Infinity", "-Infinity"])
def test_constante_nao_finita_no_json_e_recusada_pelo_tipo_do_campo_marcador_valores3(onde, constante):
    import re
    bruto = _mexe_pagina()
    ruim = re.sub(onde, lambda m: m.group(0).split(":")[0] + ": " + constante, bruto, count=1)
    assert ruim != bruto and constante in ruim
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(ruim)
    assert ei.value.evidencia["marcador"] == "stf_api_envelope"


@pytest.mark.parametrize("abre", ["[", '{"a":', '{"result":[[', '{"result": {"hits": {"hits": ['])
def test_json_muito_profundo_recusa_como_envelope_e_nunca_levanta_recursion_marcador_valores3(abre):
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(abre * 200000)
    assert ei.value.categoria == "resposta_inesperada" and ei.value.evidencia["marcador"] == "stf_api_envelope"


def test_shards_com_chave_extra_de_valor_inteiro_recusa_pelo_conjunto_fechado_marcador_lacuna3():
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(_mexe_pagina(result___shards={"total": 5, "successful": 5, "skipped": 0, "failed": 0, "extra": 0}))
    assert ei.value.evidencia["marcador"] == "stf_api_shards_invalido"


def test_coleta_so_aceita_application_json_mesmo_com_envelope_valido_marcador_lacuna3(api):
    api.por_chamada[1] = _resposta(_envelope(fx.hits("acordaos_ado"), total=1), mime="text/html")
    with pytest.raises(Unavailable) as ei:
        _coleta(date(2031, 3, 4), date(2031, 3, 4), bases=("acordaos",))
    assert ei.value.evidencia["marcador"] == "stf_api_tipo_inesperado" and len(api.chamadas) == 1


# -- 3ª rodada, decisões 5, 2 e 8: _source fechado, teto igual na captura e consulta imutável -------------------------------


def test_o_source_das_fixtures_so_traz_chaves_pedidas_conf3():
    for nome, base in fx.BASE_DE.items():
        for h in fx.hits(nome):
            assert set(h["_source"]) <= set(stf_api.CAMPOS_FONTE[base]), nome


@pytest.mark.parametrize("chave", ["partes", "advogados", "ementa_html", "legislacao_citada", "qualquer_outra"])
def test_chave_do_source_que_nao_foi_pedida_recusa_o_hit_marcador_source3(chave):
    h = _ado(**{chave: ["Fulano de Tal"]})
    assert _recusa("acordaos", h) == "stf_api_hit"


def test_coleta_recusa_pagina_com_chave_do_source_nao_pedida_e_nao_entrega_nada_marcador_source3(api):
    def altera(pagina):
        out = json.loads(json.dumps(pagina))
        out[0]["_source"]["partes"] = ["x"]
        return out
    api.altera = altera
    d = date(2031, 3, 4)
    with pytest.raises(Unavailable) as ei:
        next(coletar_janela(d, d, bases=("acordaos",)))
    assert ei.value.evidencia["marcador"] == "stf_api_hit"


def test_captura_nao_grava_resposta_com_chave_do_source_nao_pedida_marcador_source3(api, tmp_path):
    h = json.loads(json.dumps(fx.hits("acordaos_ado")[0]))
    h["_source"]["partes"] = ["x"]
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 1}
    reg, destino = _captura(api, tmp_path, _envelope([h], total=1), consulta=consulta)
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_hit" and reg.arquivo is None
    assert not [p for p in destino.iterdir() if not p.name.endswith(".captura.json")]


def _clones_da_ado(n: int) -> list[dict]:
    base = fx.hits("acordaos_ado")[0]
    lista = []
    for i in range(n):
        x = json.loads(json.dumps(base))
        x["_id"] = x["_source"]["id"] = f"sjur{i:05d}"
        x["sort"] = [x["_id"]]
        lista.append(x)
    return lista


def test_captura_recusa_total_exato_acima_do_teto_de_paginas_como_a_coleta_marcador_teto3(api, tmp_path):
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": stf.TAMANHO_PAGINA}
    lista = _clones_da_ado(stf.TAMANHO_PAGINA)
    teto = (stf.MAX_PAGINAS_JANELA - 1) * stf.TAMANHO_PAGINA  # 99.750: o último total que a coleta admite
    reg, destino = _captura(api, tmp_path, _envelope(lista, total=teto + 1), consulta=consulta)
    assert reg.unavailable and reg.arquivo is None
    assert reg.motivo == "stf_api_limite_de_paginas"
    assert not [p for p in destino.iterdir() if not p.name.endswith(".captura.json")]
    reg, _ = _captura(api, tmp_path, _envelope(lista, total=teto), consulta=consulta)  # no teto: grava
    assert not reg.unavailable and reg.arquivo


def test_coleta_e_captura_recusam_o_mesmo_total_marcador_teto3(api, tmp_path, monkeypatch):
    lista = _clones_da_ado(stf.TAMANHO_PAGINA)
    total = stf.MAX_PAGINAS_JANELA * stf.TAMANHO_PAGINA
    api.por_chamada[1] = _resposta(_envelope(lista, total=total))
    with pytest.raises(Unavailable) as coleta:
        next(coletar_janela(date(2031, 3, 4), date(2031, 3, 4), bases=("acordaos",)))
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": stf.TAMANHO_PAGINA}
    reg, _ = _captura(api, tmp_path, _envelope(lista, total=total), consulta=consulta)
    assert coleta.value.reason == reg.motivo == "stf_api_limite_de_paginas"


def test_captura_usa_so_a_copia_da_consulta_para_pedido_recibo_e_validacao_marcador_copia3(api, tmp_path, monkeypatch):
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 1}
    h = fx.hits("acordaos_ado")[0]

    def srv(url, **kw):  # outra thread reaproveita o dicionário durante a espera/pedido e muda a janela para outro dia
        consulta["desde"] = consulta["ate"] = "2031-03-05"
        consulta["base"] = "decisoes"
        return _resposta(_envelope([h], total=1))
    monkeypatch.setattr(httputil, "transport_fetch", srv)
    reg = captura.capturar("stf", consulta, destino=tmp_path / "d", sonda=True, user_agent="identificado")
    assert not reg.unavailable and reg.arquivo  # a validação ainda é a do pedido de 02/10 acordaos
    assert reg.parametros["query"]["bool"]["filter"][0]["range"]["julgamento_data"]["gte"] == "2031-03-04"
    assert reg.parametros["query"]["bool"]["must"] == [{"term": {"base": "acordaos"}}]
    assert consulta["base"] == "decisoes"  # e a do chamador não foi tocada pela captura


# -- 3ª rodada, decisões 7 e 15: o que se retém do identificador repetido é um resumo do _source inteiro -------------------


def _sumula_919_com(**campos):
    a, b = _duas_sumulas_919(None)
    b["_source"].update(campos)
    return a, b


@pytest.mark.parametrize("campos", [
    {"situacao_sumula": "Outra situação oficial"}, {"documental_observacao_texto": "Observação diferente."},
    {"sumula_texto": "Outro enunciado."}, {"documental_publicacao_lista_texto": "Outra publicação."},
    {"processo_precedente_texto": "Outro precedente."}, {"orgao_julgador": "Outro órgão"}, {"julgamento_data": "2027-08-16"},
    {"dg_atualizado_em": "2020-01-01T00:00:00Z"}, {"ramo_direito": ["Outro ramo"]},
], ids=lambda c: next(iter(c)))
def test_mesmo_official_id_com_qualquer_campo_do_source_diferente_recusa_marcador_ident3(api, campos):
    api.hits = list(_sumula_919_com(**campos))
    it = coletar_janela(date(2027, 8, 16), date(2027, 8, 17), bases=("sumulas",))
    with pytest.raises(Unavailable) as ei:
        next(it)
    assert ei.value.evidencia["marcador"] == "stf_api_identificador_repetido"


def _envelope_de(base: str, hits: list[dict]) -> stf_api.Envelope:
    return stf_api.ler_envelope(_envelope(hits).decode())


def test_o_que_fica_retido_por_identificador_e_um_resumo_de_tamanho_fixo_marcador_mem3():
    tamanhos = []
    for n in (10, 5_000_000):  # o texto cresce 500 mil vezes; o retido não
        h = json.loads(json.dumps(fx.hits("acordaos_ado")[0]))
        h["_source"]["ementa_texto"] = "x" * n
        retido: dict = {}
        stf.conferir_pagina(_envelope_de("acordaos", [h]), base="acordaos", de="2031-03-04", ate="2031-03-04",
                            campo_data="julgamento", tamanho=250, vistos=0, total=1, cursor=None, conteudos=retido)
        (valor,) = retido.values()
        assert isinstance(valor, str) and len(valor) == 64 and set(valor) <= set("0123456789abcdef")
        tamanhos.append(len(valor))
    assert tamanhos[0] == tamanhos[1]


def test_conferir_pagina_nao_copia_o_dicionario_retido_a_cada_pagina_marcador_mem3():
    class SoConsulta(dict):
        def _nao(self, *a, **k):
            raise AssertionError("o dicionário retido foi percorrido ou copiado")
        __iter__ = keys = items = values = copy = _nao

    retido = SoConsulta({f"id{i}": "0" * 64 for i in range(5)})
    h = fx.hits("acordaos_ado")[0]
    stf.conferir_pagina(_envelope_de("acordaos", [h]), base="acordaos", de="2031-03-04", ate="2031-03-04",
                        campo_data="julgamento", tamanho=250, vistos=0, total=1, cursor=None, conteudos=retido)
    assert len(retido) == 6


# -- 3ª rodada, decisões 9 e 10: um motivo só para o desafio de borda, e o que a guarda não registra --------------------------


@pytest.mark.parametrize("texto", [" AwsWafIntegration no formulário.", " CAPTCHA e AwsWafIntegration no formulário.",
                                   " AwsWafIntegration e CAPTCHA no formulário.", " f5 /TSPD/ e AwsWafIntegration.", " x-amzn-waf-action"],
                         ids=["so_aws", "captcha_e_aws", "aws_e_captcha", "tspd_e_aws", "nome_do_cabecalho"])
def test_envelope_valido_nunca_bloqueia_por_palavras_do_conteudo(api, tmp_path, texto):
    h = json.loads(json.dumps(fx.hits("acordaos_ado")[0]))
    h["_source"]["ementa_texto"] += texto
    api.hits = [h]
    de, ate = _janela("acordaos_ado")
    (doc,) = _coleta(de, ate, bases=("acordaos",))  # a ementa pode citar qualquer marcador
    assert texto.strip() in doc.ementa and _estado_do_portao()["bloqueio"] is None
    reg, _ = _captura(api, tmp_path, _envelope([h], total=1), consulta={"base": "acordaos", "desde": de.isoformat(), "ate": ate.isoformat(), "tamanho": 3})
    assert not reg.unavailable and reg.arquivo and _estado_do_portao()["bloqueio"] is None


# -- 3ª rodada, decisão 11: a captura ADQUIRE a mesma trava da coleta -------------------------------------------------------


class _TravaQueRegistra:
    def __init__(self, eventos: list):
        self._trava = __import__("threading").Lock()
        self.eventos = eventos

    def __enter__(self):
        self._trava.acquire()
        self.eventos.append("entrou")
        return self

    def __exit__(self, *a):
        self.eventos.append("saiu")
        self._trava.release()


def test_captura_adquire_a_trava_da_coleta_entra_antes_do_pedido_e_sai_depois_marcador_trava3(api, tmp_path, monkeypatch):
    eventos: list = []
    monkeypatch.setattr(stf, "_TRAVA_API", _TravaQueRegistra(eventos))
    antigo = api.por_chamada
    api.por_chamada = _PorChamada(antigo, eventos)
    reg, _ = _captura(api, tmp_path, _envelope([]))
    assert not reg.unavailable and eventos == ["entrou", "pedido", "saiu"]


class _PorChamada(dict):
    """Anota o pedido nos eventos quando o servidor falso o atende."""

    def __init__(self, base: dict, eventos: list):
        super().__init__(base)
        self.eventos = eventos

    def get(self, chave, padrao=None):
        self.eventos.append("pedido")
        return super().get(chave, padrao)


def test_captura_fica_esperando_enquanto_a_trava_esta_tomada_marcador_trava3(api, tmp_path):
    import threading
    resultado: dict = {}

    def captura_em_outra_thread():
        resultado["reg"], _ = _captura(api, tmp_path, _envelope([]))

    with stf._TRAVA_API:  # a coleta (ou outra captura) está com a trava
        t = threading.Thread(target=captura_em_outra_thread)
        t.start()
        t.join(timeout=0.5)
        assert t.is_alive() and api.chamadas == []  # nenhum pedido sai sem a trava
    t.join(timeout=10)
    assert not t.is_alive() and len(api.chamadas) == 1 and not resultado["reg"].unavailable


def test_controle_do_teste_da_trava_um_plano_sem_ritmo_nao_entra_na_trava_marcador_trava3(api, monkeypatch):
    """Prova que o registro de entrada/saída enxerga a diferença: sem o gancho `ritmo` o pedido sai sem passar pela trava."""
    eventos: list = []
    monkeypatch.setattr(stf, "_TRAVA_API", _TravaQueRegistra(eventos))
    api.por_chamada = _PorChamada({1: _resposta(_envelope([]))}, eventos)
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)
    del plano["ritmo"]
    captura._buscar(plano, "identificado")
    assert "entrou" not in eventos and eventos == ["pedido"]


# -- 4ª rodada, decisões 2, 3 e 4: sufixos com acento, sem ponto no número, título e código crus -----------------------------


@pytest.mark.parametrize("forma,classe,numero", [
    ("Inq 9006123 AgR-sétimo", "INQ", "9006123"), ("AP 9000811 AgR-vigésimo sexto", "AP", "9000811"), ("Pet 9007731 AgR-décimo primeiro", "PET", "9007731"),
    ("RE 9000005 AgR-Ação Única", "RE", "9000005"), ("ADI 9000003 ED-ãÃéÉêÊíÍóÓôÔõÕúÚçÇàÀâÂ", "ADI", "9000003"),
])
def test_sufixo_do_processo_aceita_letras_portuguesas_com_acento_marcador_acento4(forma, classe, numero):
    p = stf_api.parse_hit("acordaos", _ado(titulo=forma, processo_codigo_completo=forma, processo_numero=numero,
                                           processo_classe_processual_unificada_classe_sigla=classe))
    assert (p.class_name, p.metadata["processo"]) == (classe, numero)


@pytest.mark.parametrize("forma", ["ADO 707 MC-Refḉ", "ADO 707 -sexto", "ADO 707 sétimo ", "ADO 707 sé\ttimo",
                                   "ADO 707 ñ", "ADO 707 AgR_sétimo"])
def test_sufixo_com_outro_alfabeto_ou_simbolo_continua_recusado_marcador_acento4(forma):
    assert _recusa("acordaos", _ado(titulo=forma, processo_codigo_completo=forma)) == "stf_api_processo_nao_conferido"


@pytest.mark.parametrize("forma", ["RE 9.654.321 RG", "RE 9.654 RG", "RE 9.6 RG"])
def test_ponto_no_numero_recusa_marcador_ponto4(forma):
    assert _recusa("acordaos", _ado(titulo=forma, processo_codigo_completo=forma, processo_numero="9876543")) == \
        "stf_api_processo_nao_conferido"


@pytest.mark.parametrize("titulo,codigo", [
    (" ADO 707 MC-Ref ", " ADO 707 MC-Ref "), ("ADO 707 MC-Ref\n", "ADO 707 MC-Ref\n"), ("ADO 707 MC-Ref\u00a0", "ADO 707 MC-Ref\u00a0"),
    ("ADO 707 MC-Ref\n", "ADO 707 MC-Ref"), ("ADO 707 MC-Ref", " ADO 707 MC-Ref"), ("ADO 707 MC-Ref", "ADO 707 MC-Ref\r"),
])
def test_titulo_e_codigo_crus_nao_sao_aparados_marcador_cru4(titulo, codigo):
    assert _recusa("acordaos", _ado(titulo=titulo, processo_codigo_completo=codigo)) in {
        "stf_api_processo_nao_conferido", "stf_api_processo_divergente"}


@pytest.mark.parametrize("campo", ["titulo", "processo_codigo_completo"])
def test_titulo_e_codigo_tem_de_ser_texto_e_lista_de_um_item_recusa_marcador_cru4(campo):
    assert _recusa("acordaos", _ado(**{campo: ["ADO 707 MC-Ref"]})) == "stf_api_campo_invalido"


# -- 4ª rodada, decisão 5: substituto UTF-16 isolado recusa o hit, sem exceção bruta ----------------------------------------


def _corpo_com_substituto(campo: str = "ementa_texto") -> bytes:
    pagina = fx.pagina("acordaos_ado")
    pagina["result"]["hits"]["hits"][0]["_source"][campo] = "antes \ud800 depois"
    return json.dumps(pagina).encode("ascii")  # ensure_ascii: o escape `\ud800` chega como texto JSON legítimo


@pytest.mark.parametrize("campo", ["ementa_texto", "titulo", "inteiro_teor_texto"])
def test_substituto_isolado_no_hit_recusa_o_hit_marcador_substituto4(campo):
    with pytest.raises(Unavailable) as ei:
        stf_api.ler_envelope(_corpo_com_substituto(campo).decode("ascii"))
    assert ei.value.evidencia["marcador"] == "stf_api_hit"


def test_substituto_isolado_na_coleta_e_na_captura_e_recusa_classificada_marcador_substituto4(api, tmp_path):
    api.por_chamada[1] = _resposta(_corpo_com_substituto())
    d = date(2031, 3, 4)
    with pytest.raises(Unavailable) as ei:
        next(coletar_janela(d, d, bases=("acordaos",)))
    assert ei.value.evidencia["marcador"] == "stf_api_hit"
    _liberar_host()  # envelope fora do esquema bloqueou o host
    consulta = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 1}
    reg, destino = _captura(api, tmp_path, _corpo_com_substituto(), consulta=consulta)
    assert reg.unavailable and reg.evidencia["marcador"] == "stf_api_hit" and reg.arquivo is None


# -- 4ª rodada, decisão 7: o mesmo limite de bytes na coleta e na captura -----------------------------------------------------


def test_captura_e_coleta_pedem_ao_transporte_o_mesmo_limite_de_bytes_marcador_bytes4(api, tmp_path):
    StfConnector()._pagina_api(_corpo_valido())
    _captura(api, tmp_path, _envelope([]))
    da_coleta, da_captura = (c["max_bytes"] for c in api.chamadas[:2])
    assert da_coleta == da_captura == stf.API_MAX_BYTES == 48 * 1024 * 1024


# -- 5ª rodada, decisão 1: relatoria da decisão monocrática ------------------------------------------------------------------


def _decisao_com(**campos):
    h0 = fx.hits("decisao_adi")[0]
    return stf_api.parse_hit("decisoes", {"id": h0["_id"], "sort": h0["sort"], "source": {**h0["_source"], **campos}})


def test_fixture_da_decisao_so_traz_o_relator_do_processo_marcador_relatoria5():
    s = fx.hits("decisao_adi")[0]["_source"]
    assert not s["relator_decisao_nome"] and not s["presidente_nome"] and s["relator_processo_nome"] and s["is_decisao_presidencia"] is False
    assert _parse("decisoes", "decisao_adi")[0].rapporteur == s["relator_processo_nome"].strip()  # a leitura da fixture não muda


@pytest.mark.parametrize("campos,esperado", [
    ({"is_decisao_presidencia": True, "relator_decisao_nome": None, "presidente_nome": None}, None),
    ({"is_decisao_presidencia": True, "relator_decisao_nome": "", "presidente_nome": ""}, None),
    ({"is_decisao_presidencia": True, "relator_decisao_nome": None, "presidente_nome": "PRESIDENTE X"}, "PRESIDENTE X"),
    ({"is_decisao_presidencia": True, "relator_decisao_nome": "AUTOR Y", "presidente_nome": "PRESIDENTE X"}, "AUTOR Y"),
    ({"is_decisao_presidencia": False, "relator_decisao_nome": "AUTOR Y"}, "AUTOR Y"),
    ({"is_decisao_presidencia": None, "relator_decisao_nome": "AUTOR Y"}, "AUTOR Y"),
])
def test_relatoria_da_decisao_nunca_cai_no_relator_do_processo_quando_e_da_presidencia_marcador_relatoria5(campos, esperado):
    p = _decisao_com(**campos)
    assert p.rapporteur == esperado
    assert p.metadata["stf"]["relator_processo"] == fx.hits("decisao_adi")[0]["_source"]["relator_processo_nome"].strip()


# -- 5ª rodada, decisão 2: súmula sem enunciado ------------------------------------------------------------------------------


def test_as_25_sumulas_das_fixtures_tem_enunciado_marcador_enunciado5():
    amostra = [h for n in ("sumulas", "sumulas_2003", "sumulas_1984") for h in fx.hits(n)]
    assert len(amostra) == 25 and all((h["_source"]["sumula_texto"] or "").strip() for h in amostra)


@pytest.mark.parametrize("texto", [None, "", "  \n ", []])
def test_sumula_sem_enunciado_recusa_o_hit_marcador_enunciado5(texto):
    (h,) = fx.hits("sumulas")
    assert _recusa("sumulas", {"id": h["_id"], "sort": h["sort"], "source": {**h["_source"], "sumula_texto": texto}}) == "stf_api_hit"


# -- 5ª rodada, decisões 3 e 4: mesmo prazo na captura e qual identificador se repetiu ----------------------------------------


def test_captura_e_coleta_pedem_ao_transporte_o_mesmo_tempo_limite_marcador_prazo5(api, tmp_path):
    StfConnector()._pagina_api(_corpo_valido())
    _captura(api, tmp_path, _envelope([]))
    da_coleta, da_captura = (c["timeout"] for c in api.chamadas[:2])
    assert da_coleta == da_captura == stf.API_TIMEOUT_S == 120.0


def test_identificador_repetido_diz_qual_official_id_marcador_ident5(api):
    api.hits = list(_duas_sumulas_919("Texto diferente do enunciado."))
    with pytest.raises(Unavailable) as ei:
        next(coletar_janela(date(2027, 8, 17), date(2027, 8, 17), bases=("sumulas",)))
    assert ei.value.evidencia["marcador"] == "stf_api_identificador_repetido" and ei.value.evidencia["official_id"] == "Súmula 919"


# -- 5ª rodada, decisões 5 e 10 ------------------------------------------------------------------------------------------------


def test_ado_com_um_rodape_de_paginacao_trocado_continua_entregue_marcador_rodape5():
    """Protege a decisão de NÃO conferir paginação: a completude do texto não é verificada (ver "O que esta coleta não confere")."""
    texto = fx.hits("acordaos_ado")[0]["_source"]["inteiro_teor_texto"]
    assert "Página 6 de 11" in texto
    p = stf_api.parse_hit("acordaos", _ado(inteiro_teor_texto=texto.replace("Página 6 de 11", "Página 6/11", 1)))
    assert p.metadata["documento"] == "inteiro_teor" and p.metadata["stf"]["inteiro_teor_na_api"] is True and "Página 6/11" in p.text


def test_sufixo_aceita_trema_marcador_trema5():
    forma = "AgR-qüinquagésimo ÜNICO"
    p = stf_api.parse_hit("acordaos", _ado(titulo=f"ADO 707 {forma}", processo_codigo_completo=f"ADO 707 {forma}"))
    assert p.metadata["processo"] == "707"


# -- 6ª rodada, decisão 1: tabela completa da relatoria {True, False, None} x nomes -------------------------------------------

_NOMES = {"so_decisao": {"relator_decisao_nome": "D"}, "so_presidente": {"presidente_nome": "P"},
          "so_relator_processo": {"relator_processo_nome": "R"}, "nenhum": {},
          "todos": {"relator_decisao_nome": "D", "presidente_nome": "P", "relator_processo_nome": "R"}}
# True: quem decidiu ou o presidente, senão ausente; False: quem decidiu, senão o relator do processo (a fixture);
# indicador ausente: só quem decidiu, senão ausente (a fonte não disse que é da Presidência, nem o relator do processo decidiu)
_ESPERADO = {
    (True, "so_decisao"): "D", (True, "so_presidente"): "P", (True, "so_relator_processo"): None, (True, "nenhum"): None, (True, "todos"): "D",
    (False, "so_decisao"): "D", (False, "so_presidente"): None, (False, "so_relator_processo"): "R", (False, "nenhum"): None, (False, "todos"): "D",
    (None, "so_decisao"): "D", (None, "so_presidente"): None, (None, "so_relator_processo"): None, (None, "nenhum"): None, (None, "todos"): "D",
}


@pytest.mark.parametrize("indicador,nomes", list(_ESPERADO), ids=lambda v: str(v))
def test_relatoria_da_decisao_tabela_completa_marcador_tabela6(indicador, nomes):
    base = {"relator_decisao_nome": None, "presidente_nome": None, "relator_processo_nome": None}
    p = _decisao_com(**{**base, **_NOMES[nomes], "is_decisao_presidencia": indicador})
    assert p.rapporteur == _ESPERADO[(indicador, nomes)]
    assert p.metadata["stf"]["relator_processo"] == _NOMES[nomes].get("relator_processo_nome")
    assert p.organ == ("Presidência" if indicador else None)


# -- 6ª rodada, decisões 2 e 8: acórdão vazio e enunciado só de espaço/largura zero ---------------------------------------------


def test_os_acordaos_das_fixtures_trazem_ementa_e_inteiro_teor_marcador_vazio6():
    for nome in ("acordaos_ado", "acordaos_rg"):
        s = fx.hits(nome)[0]["_source"]
        assert (s["ementa_texto"] or "").strip() and (s["inteiro_teor_texto"] or "").strip()


def test_nenhuma_sumula_muda_ao_tirar_espaco_e_largura_zero_marcador_vazio6():
    import re
    for n in ("sumulas", "sumulas_2003", "sumulas_1984"):
        for h in fx.hits(n):
            assert re.sub("[\\s​‌‍⁠﻿]+", "", h["_source"]["sumula_texto"])


@pytest.mark.parametrize("campos", [{"ementa_texto": None, "inteiro_teor_texto": None}, {"ementa_texto": "", "inteiro_teor_texto": ""},
                                    {"ementa_texto": " \n", "inteiro_teor_texto": None}])
def test_acordao_sem_ementa_e_sem_inteiro_teor_recusa_o_hit_marcador_vazio6(campos):
    assert _recusa("acordaos", _ado(**campos)) == "stf_api_hit"


def test_acordao_com_so_um_dos_dois_textos_segue_como_hoje_marcador_vazio6():
    so_ementa = stf_api.parse_hit("acordaos", _ado(inteiro_teor_texto=None))
    assert so_ementa.profile == "stf_api_acordao_ementa" and so_ementa.ementa
    so_integra = stf_api.parse_hit("acordaos", _ado(ementa_texto=None))
    assert so_integra.profile == "stf_api_acordao" and so_integra.text and so_integra.ementa is None


@pytest.mark.parametrize("texto", ["​", " ‌‍⁠﻿ \n", "﻿"])
def test_enunciado_so_de_largura_zero_conta_como_vazio_e_ponto_nao_marcador_vazio6(texto):
    (h,) = fx.hits("sumulas")
    assert _recusa("sumulas", {"id": h["_id"], "sort": h["sort"], "source": {**h["_source"], "sumula_texto": texto}}) == "stf_api_hit"
    ponto = stf_api.parse_hit("sumulas", {"id": h["_id"], "sort": h["sort"], "source": {**h["_source"], "sumula_texto": "."}})
    assert ponto.text == "."  # não se inventa regra de conteúdo


# -- 7ª rodada, decisões 1, 2 e 4 -----------------------------------------------------------------------------------------------

_INVISIVEL = "​﻿ ⁠‌‍\n"


def test_as_fixtures_nao_mudam_com_a_nocao_de_sem_conteudo_marcador_invisivel7():
    for nome, base, campos in (("acordaos_ado", "acordaos", ("ementa_texto", "inteiro_teor_texto")),
                               ("acordaos_rg", "acordaos", ("ementa_texto", "inteiro_teor_texto")), ("decisao_adi", "decisoes", ("decisao_texto",))):
        s = fx.hits(nome)[0]["_source"]
        assert all(s[c].strip(_INVISIVEL) for c in campos)
        p = _parse(base, nome)[0]
        assert p.metadata["documento"] == "inteiro_teor" and p.metadata["stf"]["inteiro_teor_na_api"] is True


@pytest.mark.parametrize("invisivel", ["​", "﻿", "⁠", " ‌‍\n", _INVISIVEL])
def test_inteiro_teor_so_de_caractere_invisivel_nao_promove_o_perfil_marcador_invisivel7(invisivel):
    p = stf_api.parse_hit("acordaos", _ado(inteiro_teor_texto=invisivel))
    assert p.profile == "stf_api_acordao_ementa" and p.text == "" and p.ementa
    assert "documento" not in p.metadata and p.metadata["stf"]["inteiro_teor_na_api"] is False
    assert p.metadata["integra_motivo"] == "stf_api_inteiro_teor_texto_vazio"


@pytest.mark.parametrize("invisivel", ["​", "﻿", _INVISIVEL])
def test_ementa_so_de_caractere_invisivel_conta_como_ausente_marcador_invisivel7(invisivel):
    p = stf_api.parse_hit("acordaos", _ado(ementa_texto=invisivel))
    assert p.ementa is None and p.profile == "stf_api_acordao" and p.text
    assert _recusa("acordaos", _ado(ementa_texto=invisivel, inteiro_teor_texto="﻿")) == "stf_api_hit"
    assert _recusa("acordaos", _ado(ementa_texto="​", inteiro_teor_texto=None)) == "stf_api_hit"


@pytest.mark.parametrize("invisivel", ["​", "﻿", _INVISIVEL])
def test_decisao_so_de_caractere_invisivel_nao_vira_inteiro_teor_marcador_invisivel7(invisivel):
    p = _decisao_com(decisao_texto=invisivel)
    assert p.text == "" and "documento" not in p.metadata and p.metadata["stf"]["inteiro_teor_na_api"] is False
    assert p.metadata["integra_motivo"] == "stf_api_decisao_texto_vazio"


def test_202_so_com_captcha_nao_e_diagnostico_de_waf_e_a_janela_para_marcador_202_7(api):
    api.por_chamada[1] = HTTPStatusError(202, desafio="captcha")
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert (ei.value.reason, ei.value.evidencia["marcador"]) == ("stf_api_desafio_202", "captcha") and len(api.chamadas) == 1


def test_a_leitura_das_sumulas_das_fixtures_preserva_o_enunciado_inteiro_marcador_texto7():
    import re
    for n in ("sumulas", "sumulas_2003", "sumulas_1984"):
        for h, p in zip(fx.hits(n), _parse("sumulas", n)):
            fonte = re.sub(r"\n{3,}", "\n\n", h["_source"]["sumula_texto"].replace("\r\n", "\n").replace("\r", "\n")).strip()
            assert p.text == fonte
    assert "Enunciado inventado da súmula 99" in _parse("sumulas", "sumulas")[0].text  # espaços internos preservados


@pytest.mark.parametrize("indicador,nomes,esperado", [
    (None, {"presidente_nome": "P", "relator_processo_nome": "R"}, None),
    (None, {"relator_decisao_nome": "D", "presidente_nome": "P"}, "D"),
    (None, {"relator_decisao_nome": "D", "relator_processo_nome": "R"}, "D"),
    (True, {"presidente_nome": "P", "relator_processo_nome": "R"}, "P"),
    (True, {"relator_decisao_nome": "D", "relator_processo_nome": "R"}, "D"),
    (False, {"presidente_nome": "P", "relator_processo_nome": "R"}, "R"),
    (False, {"relator_decisao_nome": "D", "presidente_nome": "P"}, "D"),
    (False, {"relator_decisao_nome": "D", "relator_processo_nome": "R"}, "D"),
])
def test_relatoria_da_decisao_pares_de_nomes_marcador_pares7(indicador, nomes, esperado):
    base = {"relator_decisao_nome": None, "presidente_nome": None, "relator_processo_nome": None}
    assert _decisao_com(**{**base, **nomes, "is_decisao_presidencia": indicador}).rapporteur == esperado


# -- 8ª rodada ---------------------------------------------------------------------------------------------------------------

def test_202_com_captcha_e_marcador_da_aws_juntos_segue_a_primeira_familia_e_fica_no_generico_marcador_202_8(api):
    from freoa_verifica.connectors.challenge import detect_challenge
    achado = detect_challenge(status=202, body="CAPTCHA AwsWafIntegration", content_type="application/json")
    assert achado is not None and achado.args[0] == "captcha"  # o detector comum devolve a PRIMEIRA família
    api.por_chamada[1] = HTTPStatusError(202, desafio=str(achado.args[0]))
    with pytest.raises(Unavailable) as ei:
        _janela_acordaos()
    assert ei.value.reason == "stf_api_desafio_202" and len(api.chamadas) == 1


@pytest.mark.parametrize("indicador,nomes,esperado", [
    (True, {"relator_decisao_nome": "D", "presidente_nome": "P"}, "D"),
    (True, {"relator_decisao_nome": "D"}, "D"),
    (True, {"presidente_nome": "P"}, "P"),
    (True, {"relator_processo_nome": "R"}, None),
    (None, {"relator_decisao_nome": "D", "presidente_nome": "P", "relator_processo_nome": "R"}, "D"),
    (None, {"presidente_nome": "P"}, None),
    (False, {"relator_decisao_nome": "D", "presidente_nome": "P", "relator_processo_nome": "R"}, "D"),
    (False, {"presidente_nome": "P"}, None),
])
def test_relatoria_da_decisao_pares_restantes_marcador_pares8(indicador, nomes, esperado):
    base = {"relator_decisao_nome": None, "presidente_nome": None, "relator_processo_nome": None}
    assert _decisao_com(**{**base, **nomes, "is_decisao_presidencia": indicador}).rapporteur == esperado


def test_a_leitura_dos_acordaos_e_da_decisao_das_fixtures_preserva_o_texto_e_a_ementa_inteiros_marcador_texto8():
    import re
    def lido(v):  # a normalização que o leitor aplica (`_texto`): quebras de linha, 3+ quebras viram 2, aparar as pontas
        return re.sub(r"\n{3,}", "\n\n", v.replace("\r\n", "\n").replace("\r", "\n")).strip()
    for nome, base, texto, ementa in (("acordaos_ado", "acordaos", "inteiro_teor_texto", "ementa_texto"),
                                      ("acordaos_rg", "acordaos", "inteiro_teor_texto", "ementa_texto"), ("decisao_adi", "decisoes", "decisao_texto", None)):
        s = fx.hits(nome)[0]["_source"]
        for p in _parse(base, nome)[:1]:
            assert p.text == lido(s[texto])
            if ementa:
                assert p.ementa == lido(s[ementa])


# -- portão da API: rota desligada, teto diário, intervalo e bloqueio persistentes (decisão XXXX, ajustes da auditoria) --------------------------


def _janela_ado():
    return date(2031, 3, 4), date(2031, 3, 4)


def _gravar_estado(**campos):
    pasta = stf_portao.PortaoApi().pasta
    pasta.mkdir(parents=True, exist_ok=True)
    estado = {"dia": "2026-12-05", "pedidos": 0, "ultimo_envio": None, "bloqueio": None, **campos}
    if estado["pedidos"] > 0 and estado["ultimo_envio"] is None:  # o portão grava o instante junto do débito
        estado["ultimo_envio"] = 1.0
    (pasta / "api.json").write_text(json.dumps(estado), encoding="utf-8")


def _desligar(monkeypatch):
    monkeypatch.setattr(stf_portao, "ROTA_QUALIFICADA", False)


def _candidato_com_url(url):
    import inspect
    from freoa_verifica.connectors.base import Candidate

    kw = {n: "x" for n, p in inspect.signature(Candidate).parameters.items() if p.default is p.empty}
    kw.update(url=url, metadata={})
    return Candidate(**kw)


def test_o_padrao_e_rota_desligada_e_nenhuma_variavel_de_ambiente_liga(monkeypatch):
    assert stf_portao.ROTA_QUALIFICADA is False  # a constante do código; só a decisão de qualificação a muda
    monkeypatch.setenv("FV_STF_API_COLETA", "ligada")
    monkeypatch.setenv("FV_STF_API_ROTA_QUALIFICADA", "1")
    assert stf_portao.ligada() is False
    with pytest.raises(Unavailable, match="stf_api_coleta_desligada"):
        stf_portao.exigir_ligada()
    monkeypatch.setattr(stf_portao, "ROTA_QUALIFICADA", "True")  # só o booleano verdadeiro liga
    assert stf_portao.ligada() is False
    monkeypatch.setattr(stf_portao, "ROTA_QUALIFICADA", True)
    assert stf_portao.ligada() is True


def test_rota_desligada_recusa_antes_de_qualquer_chamada_de_rede_nem_robots(api, monkeypatch, tmp_path):
    _desligar(monkeypatch)
    de, ate = _janela_ado()
    with pytest.raises(Unavailable) as ei:
        _coleta(de, ate, bases=("acordaos",))
    assert ei.value.reason == "stf_api_coleta_desligada"
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())  # a porta única dos pedidos, sem passar pela janela
    assert ei.value.reason == "stf_api_coleta_desligada"
    reg, destino = _captura(api, tmp_path, _envelope(fx.hits("acordaos_ado"), total=1))  # a captura por consulta passa pelo mesmo portão
    assert reg.unavailable and reg.motivo == "stf_api_coleta_desligada" and reg.arquivo is None
    assert api.chamadas == [] and api.dormidos == []  # zero chamadas ao transporte (nem robots, nem a API) e nenhuma espera
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists()  # recusar não conta pedido


_URLS_DO_HOST_DA_API = ["https://jurisprudencia.stf.jus.br/api/search/search", "https://jurisprudencia.stf.jus.br/api/x",
                        "https://jurisprudencia.stf.jus.br/robots.txt"]


@pytest.mark.parametrize("url", _URLS_DO_HOST_DA_API)
@pytest.mark.parametrize("estado", ["desligada", "ligada", "bloqueada"])
def test_captura_por_url_no_host_da_api_e_recusada_direto_sem_portao_sem_debito_sem_espera(api, monkeypatch, tmp_path, url, estado):
    if estado == "desligada":
        _desligar(monkeypatch)
    if estado == "bloqueada":
        _gravar_estado(bloqueio={"motivo": "stf_api_desafio_waf", "categoria": "ambiental_desafio", "em": "x"})
    with pytest.raises(ValueError, match="só se captura por consulta"):
        captura.capturar("stf", url=url, destino=tmp_path / "d", sonda=True, user_agent="identificado")
    assert api.chamadas == [] and api.dormidos == []
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists() or _estado_do_portao()["pedidos"] == 0  # nenhum débito


def test_captura_por_url_de_outro_host_do_stf_nao_admite_redirecionar_para_a_api(api, tmp_path):
    api.por_chamada[1] = _resposta(b"<html>ok</html>", mime="text/html")
    captura.capturar("stf", url="https://portal.stf.jus.br/processos/abaDecisoes.asp?incidente=1", destino=tmp_path / "d", sonda=True,
                     user_agent="identificado")
    assert api.chamadas and "jurisprudencia.stf.jus.br" not in api.chamadas[0]["allowed_hosts"]
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists()  # o portal não gasta o teto da API


@pytest.mark.parametrize("url", _URLS_DO_HOST_DA_API)
@pytest.mark.parametrize("estado", ["desligada", "ligada", "bloqueada"])
def test_fetch_no_host_da_api_e_recusado_direto_sem_portao_sem_debito_sem_espera(api, monkeypatch, url, estado):
    if estado == "desligada":
        _desligar(monkeypatch)
    if estado == "bloqueada":
        _gravar_estado(bloqueio={"motivo": "stf_api_desafio_waf", "categoria": "ambiental_desafio", "em": "x"})
    with pytest.raises(Unavailable, match="stf_api_fora_do_fetch"):
        StfConnector().fetch(_candidato_com_url(url))
    assert api.chamadas == [] and api.dormidos == []
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists() or _estado_do_portao()["pedidos"] == 0


def test_fetch_de_candidato_do_portal_nao_admite_redirecionar_para_o_host_da_api(api):
    api.por_chamada[1] = _resposta(b"<html>ok</html>", mime="text/html")
    StfConnector().fetch(_candidato_com_url("https://portal.stf.jus.br/processos/abaDecisoes.asp?incidente=1"))
    assert "jurisprudencia.stf.jus.br" not in api.chamadas[0]["allowed_hosts"]


def test_a_sonda_stf_acordaos_e_codigo_anterior_e_toca_o_host_da_api_sem_o_prefixo_api():
    """A sonda `stf_acordaos` (`/pages/search`) usa o MESMO host da API, mas é código anterior a este PR e não foi alterada; o portão cobre o
    prefixo `/api/` (coleta, captura por consulta e por URL e `fetch`)."""
    from freoa_verifica.sondas import FONTES_SONDA
    texto = str(FONTES_SONDA["stf_acordaos"])
    assert "jurisprudencia.stf.jus.br" in texto and "/pages/search" in texto and "/api/" not in texto


def test_ligada_explicitamente_a_coleta_funciona_e_conta_o_pedido(api):
    de, ate = _janela_ado()
    assert _esperados("acordaos", de, ate) and [d.official_id for d in _coleta(de, ate, bases=("acordaos",))]
    e = _estado_do_portao()
    assert (e["dia"], e["pedidos"], e["bloqueio"]) == ("2026-12-05", len(api.chamadas), None) and e["ultimo_envio"] is not None


def test_limites_declarados_sao_5_s_e_10_mil_pedidos_por_dia():
    assert stf.RITMO_API_S == 5.0 and stf_portao.INTERVALO_S == 5.0 and stf_portao.TETO_DIARIO == 10_000


def test_o_pedido_10001_do_dia_e_recusado_antes_da_rede_e_a_virada_do_dia_libera(api, monkeypatch):
    _gravar_estado(pedidos=stf_portao.TETO_DIARIO - 1)
    con = StfConnector()
    con._pagina_api(_corpo_valido())  # o 10.000º do dia ainda sai
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 10_000
    dormidos = list(api.dormidos)
    with pytest.raises(Unavailable) as ei:
        con._pagina_api(_corpo_valido())  # o 10.001º
    assert ei.value.reason == "stf_api_teto_diario" and ei.value.evidencia["teto"] == 10_000
    assert len(api.chamadas) == 1 and api.dormidos == dormidos and _estado_do_portao()["pedidos"] == 10_000  # nem rede, nem espera, nem débito
    de, ate = _janela_ado()
    with pytest.raises(Unavailable, match="stf_api_teto_diario"):
        _coleta(de, ate, bases=("acordaos",))
    assert len(api.chamadas) == 1
    monkeypatch.setattr(stf_portao, "_hoje", lambda: "2026-12-06")  # virou o dia
    con._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 2 and _estado_do_portao()["dia"] == "2026-12-06" and _estado_do_portao()["pedidos"] == 1


def test_o_debito_vai_para_o_dia_do_envio_e_nao_o_da_reserva(api, monkeypatch):
    """Com o intervalo ainda por correr, o envio acontece depois da espera e é debitado no dia em que sai."""
    _gravar_estado(pedidos=3, ultimo_envio=1000.0)
    api.relogio["t"] = 1001.0
    monkeypatch.setattr(stf_portao, "_hoje", lambda: "2026-12-06" if api.dormidos else "2026-12-05")  # a meia-noite UTC passa durante a espera
    StfConnector()._pagina_api(_corpo_valido())
    assert api.dormidos == [4.0] and _estado_do_portao()["dia"] == "2026-12-06" and _estado_do_portao()["pedidos"] == 1


@pytest.mark.parametrize("estado", [{"dia": "2026-12-06", "pedidos": 10_000}, {"dia": "2026-12-06", "pedidos": 3},
                                    {"dia": "2026-12-25", "pedidos": 10_000}])
def test_relogio_que_volta_nunca_reabre_o_teto(api, estado):
    _gravar_estado(**estado)  # o dia gravado é POSTERIOR ao de hoje (2026-12-05)
    with pytest.raises(Unavailable, match="stf_api_estado_invalido"):
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == [] and _estado_do_portao()["pedidos"] == estado["pedidos"]  # nada foi zerado


def test_o_teto_e_contado_pedido_a_pedido_do_zero_ao_teto(ligada):
    portao = stf_portao.PortaoApi()
    for _ in range(stf_portao.TETO_DIARIO):
        with portao.pedido(lambda: 0.0, lambda s: None, intervalo=0.0) as p:
            p.registrar_resposta(200)  # o transporte devolveu a resposta: sem esse registro o pedido bloquearia o host
    with pytest.raises(Unavailable, match="stf_api_teto_diario"):
        with portao.pedido(lambda: 0.0, lambda s: None, intervalo=0.0):
            pass
    assert _estado_do_portao()["pedidos"] == stf_portao.TETO_DIARIO


def test_duas_instancias_somam_no_mesmo_teto_e_no_mesmo_intervalo(ligada, monkeypatch):
    monkeypatch.setattr(stf_portao, "TETO_DIARIO", 6)
    a, b = stf_portao.PortaoApi(), stf_portao.PortaoApi()
    t = {"agora": 0.0, "dorme": []}

    def dormir(s):
        t["dorme"].append(s)
        t["agora"] += s
    for portao in (a, b, a, b, a, b):
        with portao.pedido(lambda: t["agora"], dormir) as p:
            p.registrar_resposta(200)
    assert t["dorme"] == [5.0] * 5  # cada instância espera o FIM do pedido da outra
    for portao in (a, b):
        with pytest.raises(Unavailable, match="stf_api_teto_diario"):
            with portao.pedido(lambda: t["agora"], dormir):
                pass


_FILHO = """
import json, sys, time
from freoa_verifica.connectors import stf, stf_portao
from freoa_verifica.connectors.base import Unavailable
stf_portao.ROTA_QUALIFICADA = True
stf_portao.PORTAO_ROBOTS = lambda: True
stf_portao.TETO_DIARIO = int(sys.argv[1])
stf.RITMO_API_S = float(sys.argv[3])
for _ in range(int(sys.argv[2])):
    try:
        with stf.ritmo_api():
            inicio = time.time()  # o "transporte falso": marca o início, leva 0,15 s e marca o fim
            time.sleep(0.15)
            fim = time.time()
            stf._pedido_ativo().registrar_resposta(200)  # o transporte falso devolveu a resposta
        print(json.dumps(["ok", inicio, fim]), flush=True)
    except Unavailable as exc:
        print(json.dumps(["recusa", exc.reason]), flush=True)
"""


def test_dois_processos_de_verdade_somam_no_teto_e_medem_o_intervalo_do_fim_ao_inicio(ligada):
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    filhos = [subprocess.Popen([sys.executable, "-c", _FILHO, "6", "5", "0.3"], stdout=subprocess.PIPE, text=True, env=env)
              for _ in range(2)]
    saidas = [json.loads(linha) for f in filhos for linha in f.communicate(timeout=120)[0].splitlines()]
    assert all(f.returncode == 0 for f in filhos)
    pedidos = sorted((x[1], x[2]) for x in saidas if x[0] == "ok")
    recusas = [x[1] for x in saidas if x[0] == "recusa"]
    assert len(pedidos) == 6 and recusas == ["stf_api_teto_diario"] * 4  # o teto soma entre os processos
    # nunca dois pedidos juntos, e o intervalo conta do FIM de um ao INÍCIO do seguinte
    assert all(proximo[0] - anterior[1] >= 0.3 - 0.02 for anterior, proximo in zip(pedidos, pedidos[1:])), pedidos
    assert _estado_do_portao()["pedidos"] == 6


def test_bloqueio_gravado_por_um_processo_enquanto_o_outro_espera_a_trava_recusa_o_segundo_sem_rede(ligada):
    import threading

    a, b = stf_portao.PortaoApi(), stf_portao.PortaoApi()  # duas instâncias, dois descritores de arquivo: o que dois processos têm
    dentro, saiu = threading.Event(), threading.Event()
    resultado: dict = {}

    def primeiro():
        try:
            with a.pedido(lambda: 0.0, lambda s: None, intervalo=0.0):
                dentro.set()
                saiu.wait(10)
                raise Unavailable("stf_api_desafio_waf", "ambiental_desafio", {})
        except Unavailable as exc:
            resultado["a"] = exc.reason

    def segundo():
        enviou = []
        try:
            with b.pedido(lambda: 0.0, lambda s: None, intervalo=0.0):
                enviou.append(1)  # chegaria à rede
        except Unavailable as exc:
            resultado["b"] = exc.reason
        resultado["enviou"] = enviou

    ta = threading.Thread(target=primeiro)
    ta.start()
    assert dentro.wait(10)
    tb = threading.Thread(target=segundo)
    tb.start()
    time.sleep(0.3)  # o segundo está esperando a trava: não passou
    assert "b" not in resultado and "enviou" not in resultado
    saiu.set()
    ta.join(10)
    tb.join(10)
    assert resultado == {"a": "stf_api_desafio_waf", "b": "stf_api_host_bloqueado", "enviou": []}
    assert _estado_do_portao()["pedidos"] == 1  # o segundo não debitou


def test_o_estado_vindo_de_outro_processo_e_relido_a_cada_pedido(api):
    con = StfConnector()
    con._pagina_api(_corpo_valido())
    _gravar_estado(pedidos=stf_portao.TETO_DIARIO)  # outro processo gastou o resto do dia
    with pytest.raises(Unavailable, match="stf_api_teto_diario"):
        con._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


@pytest.mark.parametrize("conteudo", [b"{", b"[]", b'{"dia":"2026-12-05","pedidos":-1,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":"0","ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":true,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"bloqueio":null}',  # sem `ultimo_envio`
                                      b'{"dia":5,"pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"ontem","pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-13-45","pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":"agora","bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":-1,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":null,"bloqueio":[]}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":null,"bloqueio":null,"x":1}',
                                      b'{"dia":null,"pedidos":10000,"ultimo_envio":1.0,"bloqueio":null}',  # teto consumido sem dia
                                      b'{"dia":null,"pedidos":3,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":null,"pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"pedidos":10000,"ultimo_envio":1.0,"bloqueio":null}',  # sem a chave `dia`
                                      b'{"dia":"","pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":1.0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":1.5,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":null,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":null,"bloqueio":null,"pedido":0}',
                                      b'{"dia":"2026-12-05","pedidos":10000,"pedidos":0,"ultimo_envio":null,"bloqueio":null}',  # chave repetida
                                      b'{"dia":"2026-12-05","dia":"2026-12-06","pedidos":0,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":0,"ultimo_envio":null,"bloqueio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":1,"ultimo_envio":null,"bloqueio":null}',  # débito sem o instante do envio
                                      b'{"dia":"2026-12-05","pedidos":10000,"ultimo_envio":null,"bloqueio":null}',
                                      b'{"dia":"2026-12-05","pedidos":1,"bloqueio":null}'])
def test_estado_ilegivel_ou_fora_do_esquema_recusa_antes_da_rede(api, conteudo):
    pasta = stf_portao.PortaoApi().pasta
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "api.json").write_bytes(conteudo)
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.reason == "stf_api_estado_invalido" and api.chamadas == []
    assert (pasta / "api.json").read_bytes() == conteudo  # nada é "consertado" por cima


def test_o_debito_e_gravado_antes_de_o_envio_chegar_ao_transporte(api, monkeypatch):
    vistos = []

    def espia(url, **kw):
        vistos.append(_estado_do_portao())  # o que o disco diz no instante do envio
        return api(url, **kw)

    monkeypatch.setattr(httputil, "transport_fetch", espia)
    StfConnector()._pagina_api(_corpo_valido())
    assert vistos[0]["pedidos"] == 1 and vistos[0]["ultimo_envio"] is not None and vistos[0]["dia"] == "2026-12-05"
    assert vistos[0]["bloqueio"]["categoria"] == "pendente"  # junto do débito, antes do envio
    assert _estado_do_portao()["bloqueio"] is None  # o resultado gravado tira a marca


def test_o_prazo_do_pedido_do_portao_e_o_da_api():
    assert stf_portao.TEMPO_LIMITE_PEDIDO_S == stf.API_TIMEOUT_S


def test_falha_ao_gravar_o_fim_do_pedido_nao_e_silenciosa_e_o_proximo_recusa_sem_rede(api, monkeypatch):
    original = stf_portao.PortaoApi._gravar
    contagem = {"n": 0}

    def gravar(self, estado):
        contagem["n"] += 1
        if contagem["n"] == 2:  # 1ª: o débito (com a marca pendente) antes do envio; 2ª: o fim do pedido
            raise Unavailable("stf_api_estado_indisponivel", None, {})
        return original(self, estado)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", gravar)
    with pytest.raises(Unavailable, match="stf_api_estado_indisponivel"):  # dito, nunca engolido
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1
    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", original)
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):  # resultado não gravado = host parado
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_falha_ao_gravar_o_bloqueio_depois_do_cabecalho_waf_deixa_o_host_parado_para_o_proximo(api, monkeypatch):
    original = stf_portao.PortaoApi._gravar
    contagem = {"n": 0}

    def gravar(self, estado):
        contagem["n"] += 1
        if contagem["n"] >= 2:  # nem o bloqueio nem o fim do pedido se gravam
            raise Unavailable("stf_api_estado_indisponivel", None, {})
        return original(self, estado)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", gravar)
    api.por_chamada[1] = HTTPStatusError(200, desafio="aws_waf")
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", original)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


def test_processo_morto_depois_do_debito_deixa_o_pedido_pendente_e_o_proximo_recusa_ate_o_operador_reabrir(api, tmp_path):
    import subprocess
    codigo = ("import os\nfrom freoa_verifica.connectors import stf_portao\nstf_portao.ROTA_QUALIFICADA = True\nstf_portao.PORTAO_ROBOTS = lambda: True\nstf_portao._hoje = lambda: \"2026-12-05\"\n"
              "with stf_portao.PortaoApi().pedido(lambda: 1000.0, lambda s: None, 0.0):\n    os._exit(0)  # morre com o pedido no ar\n")
    env = {**os.environ, "FV_HOME": str(tmp_path / "fv-stf"), "PYTHONPATH": os.pathsep.join(sys.path)}
    assert subprocess.run([sys.executable, "-c", codigo], env=env, timeout=60).returncode == 0
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente" and _estado_do_portao()["pedidos"] == 1
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == []
    _liberar_host()  # o operador reabre: só a chave `bloqueio`, o contador fica
    assert _estado_do_portao()["pedidos"] == 1
    StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 2 and _estado_do_portao()["bloqueio"] is None


@pytest.mark.parametrize("resposta", [HTTPStatusError(204), HTTPStatusError(206), "204_com_envelope_valido", "206_vazio"])
def test_so_200_com_envelope_valido_e_sucesso_qualquer_outro_2xx_bloqueia_o_host(api, resposta):
    if resposta == "204_com_envelope_valido":
        resposta = _resposta(_envelope([]), status=204)
    elif resposta == "206_vazio":
        resposta = _resposta(b"", status=206)
    api.por_chamada[1] = resposta
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] != "pendente"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


@pytest.mark.parametrize("excecao", [KeyboardInterrupt, SystemExit])  # RuntimeError e afins: bloqueio real, teste abaixo
def test_interrupcao_durante_a_leitura_do_200_nao_apaga_a_marca_pendente(api, monkeypatch, excecao):
    original = stf_api.ler_envelope

    def interrompe(texto):
        raise excecao()

    monkeypatch.setattr(stf_api, "ler_envelope", interrompe)
    api.por_chamada[1] = _resposta(b'{"challenge": "captcha"}')
    with pytest.raises(excecao):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente"
    monkeypatch.setattr(stf_api, "ler_envelope", original)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):  # a janela seguinte recusa sem rede
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


def _sem_resposta_no_transporte():
    """Desfechos sem resposta HTTP lida e classificada, como o conector os recebe do transporte (acima da conversão de erros)."""
    from freoa_verifica.transport import TransportError, Timeout
    return {
        "runtime_error": RuntimeError("estado interno"),
        "key_error": KeyError("campo"),
        "unavailable_sem_causa": Unavailable("transporte_RuntimeError"),
        "dns": TransportError("falha de resolução de DNS"),  # o transporte converte até bug de resolução neste tipo
        "timeout": Timeout("Prazo de captura esgotado"),
        "fila_vazia": Timeout("Prazo de captura esgotado"),  # thread do transporte terminou sem publicar resultado: `fetch` levanta isto
    }


@pytest.mark.parametrize("caso", ["runtime_error", "key_error", "unavailable_sem_causa", "dns", "timeout", "fila_vazia"])
def test_falha_fechada_pedido_sem_resposta_bloqueia_o_host_e_a_janela_seguinte_nem_sai(api, caso):
    api.por_chamada[1] = _sem_resposta_no_transporte()[caso]
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    bloqueio = _estado_do_portao()["bloqueio"]
    assert bloqueio is not None and bloqueio["categoria"] == "sem_resposta" and bloqueio["motivo"] == ei.value.reason
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado") as proximo:
        StfConnector()._pagina_api(_corpo_valido())
    assert proximo.value.categoria is None  # bug ou rede local nunca vira "desafio da fonte"
    assert proximo.value.evidencia["bloqueio"]["categoria"] == "sem_resposta"
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1  # a janela seguinte recusou sem enviar
    _liberar_host()
    StfConnector()._pagina_api(_corpo_valido())  # o operador reabre e o envio volta
    assert len(api.chamadas) == 2


@pytest.mark.parametrize("excecao", [RuntimeError("estado interno"), KeyError("campo")])
def test_falha_fechada_excecao_que_nao_e_unavailable_dentro_do_pedido_grava_o_bloqueio_antes_de_propagar(api, monkeypatch, excecao):
    original = stf_api.ler_envelope

    def explode(texto):
        raise excecao

    monkeypatch.setattr(stf_api, "ler_envelope", explode)
    with pytest.raises(Unavailable, match="stf_api_excecao_inesperada") as erro:
        StfConnector()._pagina_api(_corpo_valido())
    assert erro.value.__cause__ is excecao  # a original vai encadeada
    assert erro.value.evidencia["tipo"] == type(excecao).__name__ and str(excecao) not in repr(erro.value.evidencia)  # só o tipo, nunca o texto livre
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"
    monkeypatch.setattr(stf_api, "ler_envelope", original)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1  # um único débito


def _parse_hit_explode(monkeypatch, excecao):
    """A injeção: a resposta é válida e o pedido termina bem; a falha vem DEPOIS, na leitura de cada documento da página."""
    original = stf_api.parse_hit

    def explode(*a, **k):
        raise excecao

    monkeypatch.setattr(stf_api, "parse_hit", explode)
    return lambda: monkeypatch.setattr(stf_api, "parse_hit", original)


_COLETA_1_DIA = dict(inicio=date(2031, 3, 4), fim=date(2031, 3, 4), bases=("acordaos",))
_CONSULTA_1_DIA = {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 1}


def _executar(caminho, api):
    """O mesmo pedido pelos dois caminhos: a coleta por janela e o que `capturar` chama (`_buscar`)."""
    if caminho == "coleta":
        return _coleta(_COLETA_1_DIA["inicio"], _COLETA_1_DIA["fim"], bases=_COLETA_1_DIA["bases"])
    api.por_chamada.setdefault(1, _resposta(_envelope([fx.hits("acordaos_ado")[0]], total=1)))
    return captura._buscar(captura._planejar("stf", _CONSULTA_1_DIA, None), "identificado")


def _seguinte(caminho, api, tmp_path):
    """A coleta/captura seguinte, sem a injeção: devolve o `Unavailable` que ela levanta."""
    with pytest.raises(Unavailable) as erro:
        if caminho == "coleta":
            _coleta(_COLETA_1_DIA["inicio"], _COLETA_1_DIA["fim"], bases=_COLETA_1_DIA["bases"])
        else:
            captura._buscar(captura._planejar("stf", _CONSULTA_1_DIA, None), "identificado")
    return erro.value


@pytest.mark.parametrize("caminho", ["coleta", "captura"])
def test_falha_fechada_excecao_na_leitura_dos_documentos_e_do_mesmo_pedido_e_bloqueia_antes_de_propagar(api, tmp_path, monkeypatch, caminho):
    """A leitura dos documentos roda DENTRO do pedido do portão: a exceção segue o caminho da falha dentro da chamada (mesmo motivo
    `stf_api_sem_resposta_<Tipo>`, mesma categoria), com a original encadeada, e o host fica bloqueado antes de propagar."""
    excecao = RuntimeError("estado interno")
    retirar = _parse_hit_explode(monkeypatch, excecao)
    with pytest.raises(Unavailable, match="stf_api_excecao_inesperada") as erro:
        _executar(caminho, api)
    assert erro.value.__cause__ is excecao
    assert erro.value.evidencia["tipo"] == "RuntimeError" and "estado interno" not in repr(erro.value.evidencia)
    estado = _estado_do_portao()
    assert estado["pedidos"] == 1
    assert estado["bloqueio"]["categoria"] == "sem_resposta" and estado["bloqueio"]["motivo"] == "stf_api_sem_resposta_RuntimeError"
    retirar()
    seguinte = _seguinte(caminho, api, tmp_path)
    assert seguinte.reason == "stf_api_host_bloqueado" and seguinte.evidencia["bloqueio"]["categoria"] == "sem_resposta"
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1  # a seguinte nem saiu


@pytest.mark.parametrize("caminho", ["coleta", "captura"])
def test_falha_fechada_falha_ao_gravar_o_bloqueio_na_leitura_dos_documentos_deixa_a_marca_pendente_barrando_o_host(
        api, tmp_path, monkeypatch, caminho):
    """Se a gravação do bloqueio falha (uma vez), a marca `pendente` continua em disco: o pedido só a limpa depois da leitura."""
    excecao = RuntimeError("estado interno")
    retirar = _parse_hit_explode(monkeypatch, excecao)
    original = stf_portao.PortaoApi._gravar_bloqueio
    falhou = []

    def grava_mal(self, motivo, categoria):
        if not falhou:
            falhou.append(motivo)
            raise OSError("disco")
        return original(self, motivo, categoria)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar_bloqueio", grava_mal)
    with pytest.raises(Unavailable, match="stf_api_excecao_inesperada") as erro:
        _executar(caminho, api)
    assert erro.value.__cause__ is excecao and falhou == ["stf_api_sem_resposta_RuntimeError"]
    assert any("falha ao gravar o desfecho do pedido" in n for n in erro.value.__notes__)
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente"
    retirar()
    seguinte = _seguinte(caminho, api, tmp_path)
    assert seguinte.reason == "stf_api_host_bloqueado" and seguinte.evidencia["bloqueio"]["categoria"] == "pendente"
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


def test_redirecionamento_302_bloqueia_o_host_porque_o_transporte_nao_devolveu_resposta(api):
    """Com `max_redirects=0` o transporte levanta `BlockedHost` SEM devolver resposta: sem prova positiva, o host para (na API JSON um redirect é anômalo)."""
    from freoa_verifica.transport import BlockedHost
    falha = BlockedHost("Limite de redirecionamentos excedido")
    falha.saltos = [{"url": API, "status": 302}]  # nem o salto registrado pelo transporte vale: a classificação não é por causa nem por texto
    api.por_chamada[1] = falha
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_redirecionamento_302_com_cabecalho_da_aws_e_desafio_provado_e_grava_ambiental_desafio(api):
    """302 com `x-amzn-waf-action` (o transporte, em modo estrito, levanta a falha de status com o desafio): resposta registrada e desafio provado."""
    api.por_chamada[1] = HTTPStatusError(302, desafio="aws_waf")
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] == "ambiental_desafio"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1  # um único envio depois de duas chamadas; o destino do redirecionamento não é consultado


def test_unavailable_http_503_forjado_sem_resposta_do_transporte_bloqueia(api):
    api.por_chamada[1] = Unavailable("http_503", None, {"status": 503})  # levantado SEM resposta: o texto e o status da exceção não provam nada
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_falha_copiada_do_cache_da_guarda_nao_libera_o_host(api):
    """1º pedido: 503 de verdade (resposta registrada) só encerra a janela. 2º, mesmo POST sob a mesma guarda: a guarda repete a falha SEM nova rede
    e SEM resposta registrada neste pedido: bloqueia."""
    from freoa_verifica.connectors.guarda import GuardaExecucao
    api.por_chamada[1] = HTTPStatusError(503)
    with GuardaExecucao().ativar():
        with pytest.raises(Unavailable, match="http_503"):
            StfConnector()._pagina_api(_corpo_valido())
        assert _estado_do_portao()["bloqueio"] is None
        with pytest.raises(Unavailable, match="http_503"):  # cópia da guarda: sem transporte
            StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"


def test_200_valido_libera_e_o_mesmo_pedido_devolvido_do_cache_da_guarda_levanta_e_bloqueia(api):
    """200 com envelope válido devolvido pelo transporte: host livre. O mesmo POST sob a mesma guarda volta do cache, sem resposta registrada: sem prova, o host para."""
    from freoa_verifica.connectors.guarda import GuardaExecucao
    with GuardaExecucao().ativar():
        StfConnector()._pagina_api(_corpo_valido())
        assert _estado_do_portao()["bloqueio"] is None and len(api.chamadas) == 1
        with pytest.raises(Unavailable, match="stf_api_sem_resposta"):
            StfConnector()._pagina_api(_corpo_valido())  # devolvido do cache: sem envio, sem prova
    assert len(api.chamadas) == 1 and _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"


def test_segunda_captura_da_mesma_consulta_sob_a_mesma_guarda_nao_gera_recibo_de_sucesso(api, tmp_path):
    """Um envio, um recibo de sucesso. A 2ª captura recebe o 200 do cache da guarda, sem resposta registrada: o pedido levanta, e nem corpo nem recibo de sucesso saem."""
    from freoa_verifica.connectors.guarda import GuardaExecucao
    corpo = _envelope(fx.hits("acordaos_rg"))
    with GuardaExecucao().ativar():
        reg1, destino1 = _captura(api, tmp_path, corpo)
        assert not reg1.unavailable and reg1.arquivo
        reg2, destino2 = _captura(api, tmp_path, corpo)
    assert len(api.chamadas) == 1
    assert reg2.unavailable and reg2.motivo == "stf_api_sem_resposta" and reg2.arquivo is None and reg2.sha256 is None
    assert not [p for p in destino2.iterdir() if not p.name.endswith(".captura.json")]  # nenhum corpo
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"


def test_sem_resposta_registrada_o_pedido_nunca_termina_normalmente(api):
    from freoa_verifica.connectors.guarda import GuardaExecucao
    with GuardaExecucao().ativar():
        StfConnector()._pagina_api(_corpo_valido())
        with pytest.raises(Unavailable, match="stf_api_sem_resposta"):
            StfConnector()._pagina_api(_corpo_valido())  # do cache: não houve envio
    assert len(api.chamadas) == 1


def test_recusa_copiada_do_cache_da_guarda_sem_resposta_grava_sem_resposta_e_nao_a_categoria_da_fonte(api):
    from freoa_verifica.connectors.guarda import GuardaExecucao
    guarda = GuardaExecucao()
    guarda.bloqueios[stf_portao.HOST] = Unavailable("http_403", "recusa_identificado", {"status": 403})  # a guarda recusa antes de chamar o transporte
    with guarda.ativar():
        with pytest.raises(Unavailable, match="http_403"):
            StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == []
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"  # nada de "recusa do identificador" sem resposta nesta chamada
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado") as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.categoria is None


def test_falha_de_gravacao_no_leitor_do_envelope_nao_mascara_o_motivo_original(api, monkeypatch):
    original = stf_portao.PortaoApi._gravar
    contagem = {"n": 0}

    def gravar(self, estado):
        contagem["n"] += 1
        if contagem["n"] >= 2:  # o débito grava; o bloqueio (feito pelo leitor do envelope) e o fim não
            raise Unavailable("stf_api_estado_indisponivel", None, {})
        return original(self, estado)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", gravar)
    api.por_chamada[1] = _resposta(b'{"detail": "x"}')  # 200 fora do esquema
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.evidencia.get("marcador") == "stf_api_envelope"  # o motivo do envelope, não o erro de gravação
    assert any("falha ao gravar" in n for n in getattr(ei.value, "__notes__", []))
    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", original)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_validacao_externa_com_erro_numa_thread_nao_altera_o_pedido_em_curso_da_outra(ligada):
    import threading
    dentro, soltar, feito = threading.Event(), threading.Event(), threading.Event()
    resultado = {}

    def pedido_em_curso():
        with stf.ritmo_api():
            stf._pedido_ativo().registrar_resposta(200)
            dentro.set()
            soltar.wait(20)

    def validacao_externa():
        dentro.wait(20)
        stf._bloquear_host(Unavailable("stf_api_envelope", "resposta_inesperada", {}))  # outra thread: portão novo, toma a trava normalmente
        feito.set()

    a = threading.Thread(target=pedido_em_curso)
    b = threading.Thread(target=validacao_externa)
    a.start(); b.start()
    assert dentro.wait(20)
    assert not feito.wait(0.5)  # a validação espera a trava do pedido: não escreve no estado dele
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente"
    soltar.set()
    a.join(20); b.join(20)
    assert feito.is_set() and not a.is_alive() and not b.is_alive()
    resultado["estado"] = _estado_do_portao()["bloqueio"]
    assert resultado["estado"]["categoria"] == "resposta_inesperada"  # depois do pedido, em ordem


def test_a_marca_de_reentrada_ja_esta_ligada_quando_a_chamada_externa_espera_a_trava(ligada, monkeypatch):
    """A marca por thread cobre a ESPERA por `_TRAVA_API`: é o que faz um tratador de sinal que reentre durante a espera ser recusado."""
    vista = []

    class TravaQueRegistra:
        def __init__(self, real):
            self.real = real

        def __enter__(self):
            vista.append(getattr(stf._ESTADO, "em_ritmo", False))  # no instante em que a thread vai esperar a trava
            return self.real.__enter__()

        def __exit__(self, *a):
            return self.real.__exit__(*a)

    monkeypatch.setattr(stf, "_TRAVA_API", TravaQueRegistra(stf._TRAVA_API))
    with stf.ritmo_api():
        stf._pedido_ativo().registrar_resposta(200)
    assert vista == [True]
    assert getattr(stf._ESTADO, "em_ritmo", False) is False  # desligada depois de soltar a trava


class _TravaSentinela:
    """Trava exclusiva destes testes no lugar de `stf._TRAVA_API`: a 2ª aquisição pela MESMA thread (reentrada às cegas) levanta na hora, em vez de pendurar."""

    def __init__(self, proibida=False):
        self.proibida = proibida  # True: qualquer toque falha (a recusa tem de vir ANTES de tocar na trava)
        self.tocada = False
        self._dono = None
        import threading
        self._real = threading.Lock()

    def __enter__(self):
        import threading
        self.tocada = True
        if self.proibida or self._dono == threading.get_ident():
            raise RuntimeError("a trava não podia ser tocada: reentrada não recusada")
        self._real.acquire()
        self._dono = threading.get_ident()
        return self

    def __exit__(self, *a):
        self._dono = None
        self._real.release()


def test_reentrada_na_mesma_thread_e_recusada_sem_esperar_a_trava(ligada, monkeypatch):
    import threading
    visto = {}
    monkeypatch.setattr(stf, "_TRAVA_API", _TravaSentinela())  # a reentrada às cegas falha na hora, sem pendurar o pytest

    def robots_que_reentra():
        try:
            with stf.ritmo_api():
                visto["entrou"] = True
        except Unavailable as exc:
            visto["motivo"] = exc.reason
            raise
        return True

    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", robots_que_reentra)

    def chamar():
        try:
            with stf.ritmo_api():
                visto["externo"] = True
        except Unavailable as exc:
            visto["externo_motivo"] = exc.reason
        except RuntimeError as exc:  # a sentinela: a reentrada não foi recusada
            visto["falha"] = str(exc)

    t = threading.Thread(target=chamar, daemon=True)
    t.start()
    t.join(30)  # prazo folgado, só para nunca pendurar
    assert not t.is_alive()
    assert visto == {"motivo": "stf_api_reentrada", "externo_motivo": "stf_api_reentrada"}
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists()  # nem débito


def test_reentrada_durante_a_espera_da_trava_e_recusada_na_hora(ligada, monkeypatch):
    """A marca por thread, ligada como faria a chamada externa em espera pela trava, faz a chamada aninhada recusar ANTES de tocar na trava
    (sentinela que falha se tocada): prova a recusa sem depender do escalonador."""
    import threading
    trava = _TravaSentinela(proibida=True)
    monkeypatch.setattr(stf, "_TRAVA_API", trava)
    resultado = {}

    def aninhada():
        stf._ESTADO.em_ritmo = True  # a chamada externa, em espera pela trava, já ligou a marca
        try:
            with stf.ritmo_api():
                resultado["admitida"] = True
        except Unavailable as exc:
            resultado["motivo"] = exc.reason
        except RuntimeError as exc:  # a sentinela foi tocada
            resultado["falha"] = str(exc)
        finally:
            stf._ESTADO.em_ritmo = False

    u = threading.Thread(target=aninhada, daemon=True)
    u.start()
    u.join(30)  # prazo folgado, só para nunca pendurar
    assert not u.is_alive()
    assert resultado == {"motivo": "stf_api_reentrada"} and trava.tocada is False
    assert not (stf_portao.PortaoApi().pasta / "api.json").exists()  # sem débito


def test_403_bloqueia_com_o_bloqueio_real_e_a_falha_de_gravacao_nao_mascara_o_motivo(api, monkeypatch):
    original = stf_portao.PortaoApi._gravar
    contagem = {"n": 0}

    def gravar(self, estado):
        contagem["n"] += 1
        if contagem["n"] >= 2:  # o débito grava; o bloqueio e o fim não
            raise Unavailable("stf_api_estado_indisponivel", None, {})
        return original(self, estado)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", gravar)
    api.por_chamada[1] = HTTPStatusError(403)
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.reason == "http_403"  # o motivo da recusa, não o erro de gravação
    assert any("falha ao gravar" in n for n in getattr(ei.value, "__notes__", []))
    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", original)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):  # a marca pendente mantém o host parado
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_403_sem_falha_de_gravacao_grava_o_bloqueio_real(api):
    api.por_chamada[1] = HTTPStatusError(403)
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    bloqueio = _estado_do_portao()["bloqueio"]
    assert bloqueio["categoria"] == "recusa_identificado"


def test_blockedhost_sem_resposta_do_servidor_bloqueia(api):
    """DNS que devolve endereço inseguro: o transporte recusa ANTES de enviar; nenhum salto respondeu."""
    from freoa_verifica.transport import BlockedHost
    api.por_chamada[1] = BlockedHost("DNS retornou endereço inseguro")
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"


def test_captura_por_consulta_tambem_falha_fechada_e_a_coleta_seguinte_recusa(api, tmp_path):
    api.por_chamada[1] = RuntimeError("estado interno")
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08", "tamanho": 3}, None)
    with pytest.raises(Unavailable):
        captura._buscar(plano, "identificado")
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


def test_falha_ao_gravar_o_bloqueio_nao_mascara_a_excecao_original_e_o_host_fica_parado(api, monkeypatch):
    original = stf_portao.PortaoApi._gravar
    contagem = {"n": 0}

    def gravar(self, estado):
        contagem["n"] += 1
        if contagem["n"] >= 2:  # o débito (1ª) grava; o bloqueio e o fim não
            raise Unavailable("stf_api_estado_indisponivel", None, {})
        return original(self, estado)

    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", gravar)
    api.por_chamada[1] = RuntimeError("estado interno")
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.reason == "transporte_RuntimeError"  # a exceção original, não a da gravação
    assert any("falha ao gravar o desfecho" in n for n in getattr(ei.value, "__notes__", []))
    monkeypatch.setattr(stf_portao.PortaoApi, "_gravar", original)
    assert _estado_do_portao()["bloqueio"]["categoria"] == "pendente"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1


# -- robots antes de ligar a rota ------------------------------------------------------------------------------------


def test_rota_qualificada_so_pode_ser_verdadeira_com_o_portao_de_robots_conectado():
    """O robots de jurisprudencia.stf.jus.br hoje serve o HTML da aplicação: ligar a rota exige antes decisão sobre robots e portão conectado
    (chamável: permite só devolvendo `True`, veta levantando `Unavailable` ou devolvendo qualquer outra coisa)."""
    assert not stf_portao.ROTA_QUALIFICADA or callable(stf_portao.PORTAO_ROBOTS)


def test_a_guarda_de_execucao_recusa_a_rota_ligada_sem_portao_de_robots_antes_da_rede(api, monkeypatch):
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", None)  # `ligada` já ligou a rota
    with pytest.raises(Unavailable, match="stf_api_robots_sem_portao"):
        StfConnector()._pagina_api(_corpo_valido())
    with pytest.raises(Unavailable, match="stf_api_robots_sem_portao"):  # o portão de estado também recusa, para qualquer chamador futuro
        with stf_portao.PortaoApi().pedido(lambda: 1000.0, lambda s: None, 0.0):
            pass
    assert api.chamadas == [] and not (stf_portao.PortaoApi().pasta / "api.json").exists()  # nem rede nem débito


def test_portao_de_robots_conectado_que_veta_a_2a_pagina_impede_o_envio_e_o_debito(api, monkeypatch):
    consultas = []

    def portao():
        consultas.append(len(api.chamadas))  # quantos envios já saíram quando o portão foi consultado
        if len(consultas) == 2:
            raise Unavailable("robots_veta", None, {})
        return True

    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", portao)
    StfConnector()._pagina_api(_corpo_valido())
    with pytest.raises(Unavailable, match="robots_veta"):
        StfConnector()._pagina_api(_corpo_valido())
    assert consultas == [0, 1] and len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1
    assert _estado_do_portao()["bloqueio"] is None  # o veto recusa antes do débito: nada pendente


def test_portao_de_robots_que_devolve_algo_em_vez_de_levantar_tambem_veta(api, monkeypatch):
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: False)
    with pytest.raises(Unavailable, match="stf_api_robots_vetado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == []

def portao_sem_return():  # o defeito do relato: função de portão que esqueceu o `return`
    pass


@pytest.mark.parametrize("retorno", [None, False, 0, 1, "sim", "True", [True], object()])
def test_so_o_retorno_explicito_true_autoriza_o_pedido_qualquer_outro_recusa_antes_da_rede_e_do_debito(api, monkeypatch, retorno):
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: retorno)
    with pytest.raises(Unavailable, match="stf_api_robots_vetado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == [] and not (stf_portao.PortaoApi().pasta / "api.json").exists()  # nem rede, nem débito
    # sem estado gravado: o veto não bloqueia o host


def test_portao_de_robots_sem_return_nao_autoriza_o_post(api, monkeypatch):
    """Cenário do relato: rota ligada, portão `def portao(): pass` e transporte falso que devolveria envelope válido: nada sai, nada é debitado."""
    api.por_chamada[1] = _resposta(_envelope(fx.hits("acordaos_rg")))
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", portao_sem_return)
    with pytest.raises(Unavailable, match="stf_api_robots_vetado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == [] and not (stf_portao.PortaoApi().pasta / "api.json").exists()  # 0 POST, 0 débito, host livre


def test_retorno_true_do_portao_de_robots_autoriza_o_pedido(api, monkeypatch):
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: True)
    StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


@pytest.mark.parametrize("excecao", [RuntimeError("falha do portao"), KeyError("campo")])
def test_excecao_inesperada_do_portao_de_robots_bloqueia_o_host_sem_debito_e_vira_unavailable(api, monkeypatch, excecao):
    def portao():
        raise excecao

    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", portao)
    with pytest.raises(Unavailable, match="stf_api_robots_excecao") as erro:
        StfConnector()._pagina_api(_corpo_valido())
    assert erro.value.__cause__ is excecao
    assert erro.value.evidencia["tipo"] == type(excecao).__name__ and str(excecao) not in repr(erro.value.evidencia)
    estado = _estado_do_portao()
    assert estado["pedidos"] == 0 and estado["bloqueio"]["motivo"] == "stf_api_robots_excecao" and estado["bloqueio"]["categoria"] == "sem_resposta"
    consultas = []
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: consultas.append(1) or True)
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):  # a janela seguinte recusa sem rede e sem nem consultar o portão
        StfConnector()._pagina_api(_corpo_valido())
    assert api.chamadas == [] and consultas == []


def test_o_portao_de_robots_so_e_consultado_depois_de_reler_bloqueio_e_teto(api, monkeypatch):
    consultas = []
    monkeypatch.setattr(stf_portao, "PORTAO_ROBOTS", lambda: consultas.append(1) or True)
    _gravar_estado(bloqueio={"motivo": "x", "categoria": "ambiental_desafio", "em": "2026-12-05T00:00:00+00:00"})
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    _liberar_host()
    _gravar_estado(pedidos=stf_portao.TETO_DIARIO, ultimo_envio=1.0)
    with pytest.raises(Unavailable, match="stf_api_teto_diario"):
        StfConnector()._pagina_api(_corpo_valido())
    assert consultas == [] and api.chamadas == []


def test_429_bloqueia_o_host_e_a_janela_seguinte_recusa_sem_rede(api):
    api.por_chamada[1] = HTTPStatusError(429)
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"]["categoria"] != "pendente"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


@pytest.mark.parametrize("status", [400, 404, 503])
def test_demais_4xx_e_5xx_comum_encerram_a_janela_sem_bloquear(api, status):
    api.por_chamada[1] = HTTPStatusError(status)
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"] is None
    StfConnector()._pagina_api(_corpo_valido())
    assert len(api.chamadas) == 2


def test_captura_le_o_envelope_e_grava_o_bloqueio_sob_a_mesma_trava_do_pedido(api, monkeypatch):
    """Uma captura recebe 200 com JSON fora do esquema; enquanto o envelope é lido, a outra janela espera a trava: 1 envio, 1 débito."""
    import threading
    original = stf_api.ler_envelope

    def lento(texto):
        time.sleep(0.6)  # a leitura acontece sob a trava: quem espera só entra depois do bloqueio gravado
        return original(texto)

    monkeypatch.setattr(stf_api, "ler_envelope", lento)
    api.por_chamada[1] = _resposta(b'{"challenge": "captcha"}')
    plano = captura._planejar("stf", {"base": "acordaos", "desde": "2031-05-06", "ate": "2031-05-08"}, None)
    resultado: dict = {}

    def primeira():
        try:
            captura._buscar(plano, "identificado")
        except Unavailable as exc:
            resultado["a"] = exc.reason

    def segunda():
        try:
            StfConnector()._pagina_api(_corpo_valido())
        except Unavailable as exc:
            resultado["b"] = exc.reason

    ta = threading.Thread(target=primeira)
    ta.start()
    while not api.chamadas:
        time.sleep(0.01)
    tb = threading.Thread(target=segunda)
    tb.start()
    ta.join(30)
    tb.join(30)
    assert resultado["b"] == "stf_api_host_bloqueado" and "a" in resultado
    assert len(api.chamadas) == 1 and _estado_do_portao()["pedidos"] == 1


def test_o_debito_fica_no_dia_em_que_o_envio_comeca_mesmo_se_a_meia_noite_passa_no_transporte(api, monkeypatch):
    """Risco residual declarado: o dia vira DENTRO do transporte e o débito já estava gravado no dia do início."""
    monkeypatch.setattr(stf_portao, "_hoje", lambda: "2026-12-06" if api.chamadas else "2026-12-05")
    StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["dia"] == "2026-12-05" and _estado_do_portao()["pedidos"] == 1


def test_estado_que_nao_pode_ser_gravado_recusa_antes_da_rede(api, monkeypatch):
    monkeypatch.setattr(stf_portao.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disco cheio")))
    with pytest.raises(Unavailable) as ei:
        StfConnector()._pagina_api(_corpo_valido())
    assert ei.value.reason == "stf_api_estado_indisponivel" and api.chamadas == []


def test_o_teto_diario_vale_tambem_para_a_captura(api, tmp_path):
    _gravar_estado(pedidos=stf_portao.TETO_DIARIO)
    reg, _ = _captura(api, tmp_path, _envelope(fx.hits("acordaos_rg")))
    assert reg.unavailable and reg.motivo == "stf_api_teto_diario" and api.chamadas == []


# -- desafio de borda: o host para (decisão 0097), de forma persistente ------------------------------------------------------------------------


def test_desafio_202_do_waf_bloqueia_o_host_e_nova_janela_recusa_antes_da_rede(api):
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    de, ate = _janela_ado()
    with pytest.raises(Unavailable, match="stf_api_desafio_waf"):
        _coleta(de, ate, bases=("acordaos",))
    assert len(api.chamadas) == 1
    bloqueio = _estado_do_portao()["bloqueio"]
    assert bloqueio["motivo"] == "stf_api_desafio_waf" and bloqueio["categoria"] == "ambiental_desafio"
    dormidos = list(api.dormidos)
    with pytest.raises(Unavailable) as ei:  # outra janela, outra chamada, sem guarda em comum: o bloqueio vem do estado
        _coleta(date(2031, 3, 5), date(2031, 3, 5), bases=("acordaos",))
    assert ei.value.reason == "stf_api_host_bloqueado" and ei.value.categoria == "ambiental_desafio"
    assert ei.value.evidencia["bloqueio"]["motivo"] == "stf_api_desafio_waf"
    assert len(api.chamadas) == 1 and api.dormidos == dormidos and _estado_do_portao()["pedidos"] == 1


def test_o_bloqueio_vale_para_outra_instancia_do_portao_e_para_a_captura(api, tmp_path):
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        with stf_portao.PortaoApi().pedido(lambda: 0.0, lambda s: None):  # "outro processo": instância nova sobre o mesmo estado
            pass
    reg, _ = _captura(api, tmp_path, _envelope(fx.hits("acordaos_rg")))
    assert reg.unavailable and reg.motivo == "stf_api_host_bloqueado" and len(api.chamadas) == 1


def test_bloqueio_na_guarda_da_chamada_alem_do_estado_persistente(api):
    from freoa_verifica.connectors.guarda import GuardaExecucao
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    with GuardaExecucao().ativar() as guarda:
        with pytest.raises(Unavailable, match="stf_api_desafio_waf"):
            StfConnector()._pagina_api(_corpo_valido())
        assert "jurisprudencia.stf.jus.br" in guarda.bloqueios
    assert _estado_do_portao()["bloqueio"] is not None


def test_cabecalho_x_amzn_waf_action_do_transporte_bloqueia_o_host_e_a_proxima_janela_nem_sai(api):
    api.por_chamada[1] = HTTPStatusError(200, desafio="aws_waf")  # o que o transporte levanta ao ver o cabeçalho, mesmo com corpo válido
    de, ate = _janela_ado()
    with pytest.raises(Unavailable) as ei:
        _coleta(de, ate, bases=("acordaos",))
    assert (ei.value.reason, ei.value.categoria) == ("stf_api_desafio_waf", "ambiental_desafio")
    assert _estado_do_portao()["bloqueio"]["motivo"] == "stf_api_desafio_waf"
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        _coleta(de, ate, bases=("acordaos",))
    assert len(api.chamadas) == 1


def test_recibo_da_captura_e_datado_no_dia_do_envio_quando_a_espera_do_ritmo_atravessa_a_meia_noite(api, monkeypatch, tmp_path):
    """O recibo é datado DENTRO do ritmo, depois da espera dos 5 s: se a espera passa da virada do dia, `capturado_em` é o dia do envio."""
    instante = {"v": datetime(2031, 5, 6, 23, 59, 58, tzinfo=timezone.utc)}

    class RelogioFalso(datetime):
        @classmethod
        def now(cls, tz=None):
            return instante["v"]

    monkeypatch.setattr(captura, "datetime", RelogioFalso)
    dormir_antes = stf._dormir

    def dormir(s):
        dormir_antes(s)
        instante["v"] += timedelta(seconds=s)  # a espera do ritmo atravessa a meia-noite

    monkeypatch.setattr(stf, "_dormir", dormir)
    api.por_chamada[1] = _resposta(_envelope(fx.hits("acordaos_rg")))
    primeira = captura.capturar("stf", _CONSULTA_CAPTURA, destino=tmp_path / "a", sonda=True, user_agent="identificado")
    assert primeira.capturado_em.startswith("2031-05-06")  # o primeiro envio não espera
    instante["v"] = datetime(2031, 5, 6, 23, 59, 59, tzinfo=timezone.utc)
    api.por_chamada[2] = _resposta(_envelope(fx.hits("acordaos_rg")))
    segunda = captura.capturar("stf", _CONSULTA_CAPTURA, destino=tmp_path / "b", sonda=True, user_agent="identificado")
    assert api.dormidos and segunda.capturado_em.startswith("2031-05-07")  # datado depois da espera, no dia do envio


def test_cabecalho_de_desafio_nao_vira_captura_e_bloqueia_o_host(api, tmp_path):
    api.por_chamada[1] = HTTPStatusError(200, desafio="aws_waf")
    reg = captura.capturar("stf", {"base": "acordaos", "desde": "2031-03-04", "ate": "2031-03-04", "tamanho": 3},
                           destino=tmp_path / "d", sonda=True, user_agent="identificado")
    assert reg.unavailable and reg.motivo == "stf_api_desafio_waf" and reg.arquivo is None
    assert _estado_do_portao()["bloqueio"]["motivo"] == "stf_api_desafio_waf"


def test_resposta_ilegivel_bloqueia_antes_de_o_envelope_ser_interpretado_de_novo(api, monkeypatch):
    """O bloqueio é gravado no ponto único de interpretação: nada mais da resposta é lido depois dele."""
    api.por_chamada[1] = _resposta(b'{"a": 1}')  # JSON legível, mas não é o envelope
    with pytest.raises(Unavailable):
        StfConnector()._pagina_api(_corpo_valido())
    assert _estado_do_portao()["bloqueio"] is not None


def test_resposta_200_sem_cabecalho_de_desafio_segue_normal(api):
    de, ate = _janela_ado()
    assert _coleta(de, ate, bases=("acordaos",)) and _estado_do_portao()["bloqueio"] is None


def _pedir_no_servidor(monkeypatch, bruto: bytes, *, estrito: bool = True, contar: bool = False, **kw):
    """Uma resposta crua num servidor local, pelo transporte REAL. `estrito` é o parâmetro que só o STF passa (padrão desligado)."""
    from freoa_verifica import transport
    from tests.test_fix10_amostra_desafio import _servidor
    from tests.test_transport import _fast_guards, _wire_local

    host = "www.planalto.gov.br"
    server = _servidor(bruto)
    _fast_guards(monkeypatch)
    _wire_local(monkeypatch, server.server_address[1])
    esperas: list[float] = []
    monkeypatch.setattr(transport, "_dormir", esperas.append)
    monkeypatch.setattr(httputil, "transport_fetch", transport.fetch)
    try:
        try:
            resp = httputil.connector_fetch(f"https://{host}/x", hosts=frozenset({host}), path_prefixes=None,
                                            mimes=frozenset({"application/json"}), reclassificar=stf.reclassificar_api,
                                            **({"waf_estrito": True} if estrito else {}), **kw)
        except Unavailable as exc:
            resp = exc
        return (resp, server.pedidos, esperas) if contar else resp
    finally:
        server.shutdown()
        server.server_close()


def _http(tipo: str, corpo: bytes, extra: str = "") -> bytes:
    return f"HTTP/1.1 200 OK\r\nContent-Type: {tipo}\r\nContent-Length: {len(corpo)}\r\n{extra}\r\n".encode() + corpo


def test_response_do_transporte_fica_igual_ao_de_antes():
    from freoa_verifica import transport
    assert "cabecalho_waf" not in {f.name for f in dataclasses.fields(transport.Response)}


_CABECALHO = "x-amzn-waf-action: challenge\r\n"
_COM_CABECALHO = {
    "json_valido": _http("application/json", b"{}", _CABECALHO),
    "corpo_vazio": _http("application/json", b"", _CABECALHO),
    "utf8_invalido": _http("application/json", b"\xff\xfe\xfa{", _CABECALHO),
    "html": _http("text/html", b"<html>app</html>", _CABECALHO),
    "mime_recusado": _http("text/plain", b"nada", _CABECALHO),
    "codificacao_recusada": _http("application/json", b"{}", "Content-Encoding: br\r\n" + _CABECALHO),
    "status_404": b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n" + _CABECALHO.encode() + b"\r\n",
    "status_202": b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\n" + _CABECALHO.encode() + b"\r\n",
}


@pytest.mark.parametrize("caso", list(_COM_CABECALHO))
def test_cabecalho_x_amzn_waf_action_em_qualquer_resposta_e_desafio_provado(monkeypatch, caso):
    exc = _pedir_no_servidor(monkeypatch, _COM_CABECALHO[caso])
    assert isinstance(exc, Unavailable) and (exc.reason, exc.categoria) == ("stf_api_desafio_waf", "ambiental_desafio")


@pytest.mark.parametrize("caso", [c for c in _COM_CABECALHO if not c.startswith("status_")])  # o desafio por status já era detectado antes
def test_sem_o_parametro_do_stf_o_transporte_mantem_o_desfecho_de_antes_para_outros_conectores(monkeypatch, caso):
    antigo = _pedir_no_servidor(monkeypatch, _COM_CABECALHO[caso], estrito=False)
    assert getattr(antigo, "reason", None) != "stf_api_desafio_waf"  # nenhum conector fora do STF ganha o desfecho novo
    if isinstance(antigo, Unavailable):
        assert antigo.categoria != "ambiental_desafio"


def _no_servidor_do_stf(monkeypatch, bruto: bytes, chamar, *, repetir: bool = True):
    """Servidor local, transporte REAL, portão ligado. Devolve (1ª exceção, 2ª exceção, envios após a 1ª, envios após a 2ª)."""
    from freoa_verifica import transport
    from tests.test_fix10_amostra_desafio import _servidor
    from tests.test_transport import _fast_guards, _wire_local

    server = _servidor(bruto)
    _fast_guards(monkeypatch)
    _wire_local(monkeypatch, server.server_address[1])
    monkeypatch.setattr(httputil, "transport_fetch", transport.fetch)
    monkeypatch.setattr(stf, "_dormir", lambda s: None)
    try:
        with pytest.raises(Unavailable) as primeira:
            chamar()
        envios = server.pedidos
        with pytest.raises(Unavailable) as segunda:
            chamar()
        return primeira.value, segunda.value, envios, server.pedidos
    finally:
        server.shutdown()
        server.server_close()


_ENVELOPE_FORA_DO_ESQUEMA = b'{"result": {"hits": "nao"}}'
_RESPOSTAS_QUE_BLOQUEIAM = {
    "cabecalho_e_corpo_vazio": (_COM_CABECALHO["corpo_vazio"], "stf_api_desafio_waf"),
    "cabecalho_e_utf8_invalido": (_COM_CABECALHO["utf8_invalido"], "stf_api_desafio_waf"),
    "html_utf16": (_http("text/html", "<html>captcha AwsWafIntegration</html>".encode("utf-16"), ""), None),
    "json_utf16_nao_decodifica": (_http("application/json", '{"x": "ação"}'.encode("utf-16-le"), ""), None),
    "json_invalido": (_http("application/json", b"{", ""), None),
    "json_que_nao_e_envelope": (_http("application/json", _ENVELOPE_FORA_DO_ESQUEMA, ""), None),
    "mime_recusado": (_http("text/html", b"<html>app</html>", ""), None),
    "202_sem_prova": (b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\n\r\n", "stf_api_desafio_202"),
}


@pytest.mark.parametrize("caso", list(_RESPOSTAS_QUE_BLOQUEIAM))
def test_resposta_que_nao_e_envelope_legivel_ou_traz_o_cabecalho_e_um_envio_e_bloqueio(ligada, monkeypatch, caso):
    bruto, motivo = _RESPOSTAS_QUE_BLOQUEIAM[caso]
    primeira, segunda, envios, total = _no_servidor_do_stf(monkeypatch, bruto, lambda: StfConnector()._pagina_api(_corpo_valido()))
    if motivo:
        assert primeira.reason == motivo
    assert envios == 1 and total == 1 and segunda.reason == "stf_api_host_bloqueado"  # um envio e bloqueio; o seguinte nem sai
    assert _estado_do_portao()["bloqueio"] is not None


def test_envelope_valido_com_marcadores_no_texto_pelo_transporte_comum_nao_bloqueia(ligada, monkeypatch):
    from freoa_verifica import transport
    from tests.test_fix10_amostra_desafio import _servidor
    from tests.test_transport import _fast_guards, _wire_local

    h = json.loads(json.dumps(fx.hits("acordaos_ado")[0]))
    h["_source"]["ementa_texto"] += " CAPTCHA, AwsWafIntegration, x-amzn-waf-action e /TSPD/ citados na ementa."
    server = _servidor(_http("application/json", _envelope([h], total=1), ""))
    _fast_guards(monkeypatch)
    _wire_local(monkeypatch, server.server_address[1])
    monkeypatch.setattr(httputil, "transport_fetch", transport.fetch)
    try:
        envelope = StfConnector()._pagina_api(_corpo_valido())
    finally:
        server.shutdown()
        server.server_close()
    assert len(envelope.hits) == 1 and _estado_do_portao()["bloqueio"] is None


def test_5xx_com_resposta_http_real_no_servidor_so_encerra_a_janela_e_o_proximo_pedido_sai(ligada, monkeypatch):
    bruto = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n"
    primeira, segunda, envios, total = _no_servidor_do_stf(monkeypatch, bruto, lambda: StfConnector()._pagina_api(_corpo_valido()))
    assert envios == 1 and total == 2 and segunda.reason != "stf_api_host_bloqueado"  # sem repetição, e sem bloqueio
    assert _estado_do_portao()["bloqueio"] is None


def test_302_real_no_transporte_verdadeiro_bloqueia_o_host(ligada, monkeypatch):
    """O 302 sem marcador chega do transporte verdadeiro como `BlockedHost` (max_redirects=0), sem resposta devolvida: o host para."""
    bruto = b"HTTP/1.1 302 Found\r\nLocation: https://jurisprudencia.stf.jus.br/outro\r\nContent-Length: 0\r\n\r\n"
    primeira, segunda, envios, total = _no_servidor_do_stf(monkeypatch, bruto, lambda: StfConnector()._pagina_api(_corpo_valido()))
    assert envios == 1 and total == 1 and segunda.reason == "stf_api_host_bloqueado"  # a 2ª janela nem chega ao servidor
    assert _estado_do_portao()["bloqueio"]["categoria"] == "sem_resposta"


def test_503_no_host_da_api_e_um_unico_envio_sem_repeticao_e_sem_espera(monkeypatch):
    bruto = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n"
    exc, pedidos, esperas = _pedir_no_servidor(monkeypatch, bruto, contar=True, repeticao=0)
    assert isinstance(exc, Unavailable) and pedidos == 1 and esperas == []
    _, padrao, _ = _pedir_no_servidor(monkeypatch, bruto, contar=True)  # prova de que o padrão do transporte REPETIRIA
    assert padrao > 1


def test_202_sem_prova_de_desafio_tambem_bloqueia_o_host(api):
    api.por_chamada[1] = HTTPStatusError(202)  # corpo vazio: sem prova de qual desafio, mas não é um envelope legível
    de, ate = _janela_ado()
    with pytest.raises(Unavailable, match="stf_api_desafio_202"):
        _coleta(de, ate, bases=("acordaos",))
    assert _estado_do_portao()["bloqueio"] is not None
    with pytest.raises(Unavailable, match="stf_api_host_bloqueado"):
        _coleta(de, ate, bases=("acordaos",))
    assert len(api.chamadas) == 1


def test_falha_comum_nao_bloqueia_o_host(api):
    api.por_chamada[1] = HTTPStatusError(503)
    de, ate = _janela_ado()
    with pytest.raises(Unavailable):
        _coleta(de, ate, bases=("acordaos",))
    assert _estado_do_portao()["bloqueio"] is None


def test_desbloquear_remove_so_o_bloqueio_e_nao_zera_o_contador(api):
    api.por_chamada[1] = HTTPStatusError(202, desafio="aws_waf")
    de, ate = _janela_ado()
    with pytest.raises(Unavailable):
        _coleta(de, ate, bases=("acordaos",))
    antes = _estado_do_portao()
    _liberar_host()
    depois = _estado_do_portao()
    assert depois["bloqueio"] is None and depois["pedidos"] >= 1
    assert (depois["dia"], depois["pedidos"], depois["ultimo_envio"]) == (antes["dia"], antes["pedidos"], antes["ultimo_envio"])
    assert _coleta(de, ate, bases=("acordaos",))
    _gravar_estado(pedidos=stf_portao.TETO_DIARIO, bloqueio={"motivo": "m", "categoria": "ambiental_desafio", "em": "x"})
    _liberar_host()  # liberar o host não reabre o teto
    with pytest.raises(Unavailable, match="stf_api_teto_diario"):
        _coleta(de, ate, bases=("acordaos",))


def test_a_protecao_do_destino_no_repositorio_continua_valendo_para_a_captura_do_stf(api, monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    (repo / "dados").mkdir(parents=True)
    monkeypatch.setattr(captura, "_raiz_repo", lambda: repo.resolve())
    with pytest.raises(ValueError, match="fora do repositório"):
        captura.capturar("stf", _CONSULTA_CAPTURA, destino=repo / "dados" / "sonda", sonda=True, user_agent="identificado")
    assert api.chamadas == []
    api.por_chamada[1] = _resposta(_envelope(fx.hits("acordaos_rg")))
    reg = captura.capturar("stf", _CONSULTA_CAPTURA, destino=tmp_path / "fora", sonda=True, user_agent="identificado")  # fora da raiz: segue
    assert not reg.unavailable


@pytest.mark.repositorio
def test_roteiro_so_grava_fora_do_repositorio_e_exige_a_saida(capsys, tmp_path, monkeypatch):
    roteiro = _script("capturar_stf_janela")
    chamados = []
    monkeypatch.setattr(roteiro.subprocess, "run", lambda *a, **k: chamados.append(a) or type("R", (), {"returncode": 0})())
    with pytest.raises(SystemExit):
        roteiro.main(["--executar"])  # sem --saida
    raiz = Path(captura.__file__).resolve().parents[1]
    assert roteiro.main(["--executar", "--saida", str(raiz / "tests" / "fixtures" / "x")]) == 2 and chamados == []
    assert "fora do repositório" in capsys.readouterr().err
    cmd = roteiro.comando("stf_api_captura_sumulas", {"base": "sumulas"}, tmp_path)
    assert "--sonda" in cmd and cmd[cmd.index("--saida") + 1] == str(tmp_path)
