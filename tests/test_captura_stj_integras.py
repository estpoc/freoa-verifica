"""Plano de captura `stj` para as íntegras (só duas formas de GET, nunca `/api/`) e o roteiro `capturar_stj_integras`.

Sem rede: o transporte é substituído e registra o que o instrumento lhe entregaria.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from freoa_verifica import captura
from freoa_verifica.connectors import httputil
from freoa_verifica.transport import Response
from tests.fixture_util import validar_inventario

CONJ = "a2cd85cc-1391-4ebc-aeed-a45dd75a7987"  # o conjunto das íntegras (o único que o plano aceita)
OUTRO_CONJ = "a927747a-2fc9-46f7-be25-c3f12e7d560c"  # um UUID bem formado de OUTRO conjunto do portal (espelhos)
REC = "f3eeebe9-48ef-4879-a0bf-c2ee71386695"
HOST = "dadosabertos.web.stj.jus.br"
PAGINA = {"alvo": "conjunto"}
CAMINHO_PAGINA = "/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica"


@pytest.fixture
def tmp_path():
    """Pasta temporária FORA do repositório, qualquer que seja o `--basetemp`: a proteção de produção recusa destino de
    sonda dentro do checkout, e este arquivo exercita justamente essa fronteira."""
    import shutil
    import tempfile
    raiz = Path(__file__).resolve().parents[1]
    base = Path(tempfile.mkdtemp(prefix="fv-stj-")).resolve()
    assert raiz != base and raiz not in base.parents, "TMPDIR dentro do repositório"
    try:
        yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _rec(arquivo="metadados20230518.json", conjunto=CONJ, recurso=REC):
    return {"alvo": "recurso", "conjunto": conjunto, "recurso": recurso, "arquivo": arquivo}


def _resp(url, body=b"[]", mime="application/json"):
    return Response(
        url=url, final_url=url, status=200, headers={"content-type": mime, "date": "x"}, body=body,
        sha256=hashlib.sha256(body).hexdigest(), fetched_at="2026-12-07T00:00:00+00:00", redirects=[], mime=mime,
        size=len(body))


ROBOTS = (b"User-agent: *\nDisallow: /dataset/rate/\nDisallow: /revision/\nDisallow: /dataset/*/history\n"
          b"Disallow: /api/\nCrawl-Delay: 10\n")


class RelogioFalso:
    """Relógio simulado do portão: `sleep` só avança o tempo (civil e monotônico) e registra a espera."""

    def __init__(self, eventos, inicio=None):
        from datetime import datetime, timezone
        self.eventos = eventos
        self.t = inicio or datetime(2026, 12, 10, 15, 0, 0, tzinfo=timezone.utc)
        self.m = 1000.0
        self.dormidos: list[float] = []

    def agora(self):
        return self.t

    def monotonic(self):
        return self.m

    def sleep(self, segundos):
        from datetime import timedelta
        self.dormidos.append(segundos)
        self.eventos.append(("sleep", segundos))
        self.t += timedelta(seconds=segundos)
        self.m += segundos


class Envios(list):
    """Os pedidos de CONTEÚDO que o transporte falso recebeu (`robots` guarda os do `robots.txt`); `eventos` guarda, na
    ordem, as esperas (`sleep`), os pedidos de robots (`robots`) e os de conteúdo (`fetch`)."""
    def __init__(self):
        super().__init__()
        self.eventos: list[tuple] = []
        self.robots: list[dict] = []
        self.robots_corpo = ROBOTS
        self.relogio = RelogioFalso(self.eventos)


@pytest.fixture
def envios(monkeypatch, tmp_path):
    vistos = Envios()

    def fake(url, **kw):
        if url.endswith("/robots.txt"):
            vistos.robots.append({"url": url, **kw})
            vistos.eventos.append(("robots", url))
            return _resp(url, vistos.robots_corpo, "text/plain")
        vistos.append({"url": url, **kw})
        vistos.eventos.append(("fetch", url))
        if url.endswith(".zip"):
            return _resp(url, b"PK\x05\x06" + b"\x00" * 18, "application/zip")
        return _resp(url, b"<html></html>", "text/html") if url.endswith(CAMINHO_PAGINA) else _resp(url)

    monkeypatch.setenv("FV_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(httputil, "transport_fetch", fake)
    monkeypatch.setattr(captura, "_raiz_repo", lambda: None)
    monkeypatch.setattr(captura, "_novo_relogio", lambda: vistos.relogio)  # nada dorme de verdade
    return vistos


def _capturar(tmp_path, consulta, chave="stj_k", sonda=True, **kw):
    return captura.capturar("stj", consulta, destino=tmp_path / "d", sonda=sonda, chave=chave,
                            user_agent="identificado", **kw)


# ---- a página do conjunto -------------------------------------------------------------------------------------------
def test_pagina_do_conjunto_e_um_get_com_caminho_exato_html_e_sem_redirecionamento(envios, tmp_path):
    reg = _capturar(tmp_path, PAGINA)
    (e,) = envios
    caminho = "/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica"
    assert e["url"] == f"https://{HOST}{caminho}" and e["method"] == "GET" and e["body"] is None
    assert e["allowed_hosts"] == frozenset({HOST})
    assert e["allowed_path_prefixes"] == {HOST: (caminho,)}
    assert e["allowed_mimes"] == frozenset({"text/html"})
    assert e["max_bytes"] == 10 * 1024 * 1024 and e["max_redirects"] == 0
    assert e["timeout"] == 300.0
    assert e["headers"]["User-Agent"] == captura.UA_IDENTIFICADO
    assert reg.metodo == "GET" and reg.parametros == PAGINA and reg.sonda is True


# ---- o portão: robots lido e guardado, 10 s por host, trava entre execuções e teto diário ------------------------------
@pytest.mark.parametrize("consulta", [PAGINA, _rec(), _rec("20230518.zip"), _rec("textos20230518.zip"), _rec("20230518.json")])
@pytest.mark.parametrize("sonda", [True, False])
def test_o_robots_e_pedido_antes_do_primeiro_get_e_o_get_espera_o_intervalo(envios, tmp_path, consulta, sonda):
    reg = _capturar(tmp_path, consulta, sonda=sonda, chave="stj_espera")
    assert [e[0] for e in envios.eventos] == ["robots", "sleep", "fetch"]
    assert envios.eventos[0][1] == f"https://{HOST}/robots.txt" and envios.eventos[2][1] == reg.url
    assert envios.eventos[1] == ("sleep", 10.0)  # o robots abriu o intervalo: o GET sai 10 s depois


def test_o_robots_e_guardado_e_nao_e_pedido_de_novo_nas_capturas_seguintes(envios, tmp_path):
    _capturar(tmp_path, _rec(), chave="stj_a")
    _capturar(tmp_path, _rec("textos20230518.zip"), chave="stj_b")
    assert len(envios.robots) == 1 and len(envios) == 2
    guardado = sorted(p.name for p in (tmp_path / "home" / "stj_integras").glob("robots-*"))
    assert any(n.endswith(".txt") for n in guardado)  # os bytes originais do robots ficam no estado, com o recibo


def test_robots_pedido_com_o_ua_identificado_sem_redirecionamento_e_so_text_plain(envios, tmp_path):
    _capturar(tmp_path, PAGINA)
    (r,) = envios.robots
    assert r["max_redirects"] == 0 and r["repeticao"] == 0 and r["allowed_mimes"] == frozenset({"text/plain"})
    assert r["allowed_path_prefixes"] == {HOST: ("/robots.txt",)}  # o robots só enxerga o próprio caminho
    assert r["headers"]["User-Agent"] == captura.UA_IDENTIFICADO


def test_duas_capturas_seguidas_ficam_a_10_s_ou_mais_pela_marca_gravada_em_disco(envios, tmp_path):
    _capturar(tmp_path, _rec(), chave="stj_a")
    envios.eventos.clear()
    _capturar(tmp_path, _rec("textos20230518.zip"), chave="stj_b")  # outro `capturar`, só o estado em disco os liga
    assert envios.eventos == [("sleep", 10.0), ("fetch", f"https://{HOST}/dataset/{CONJ}/resource/{REC}/download/textos20230518.zip")]


def test_sem_crawl_delay_no_robots_o_intervalo_minimo_e_de_10_s(envios, tmp_path):
    envios.robots_corpo = b"User-agent: *\nDisallow: /api/\n"
    _capturar(tmp_path, _rec())
    assert envios.relogio.dormidos == [10.0]


def test_o_ua_do_recibo_e_o_enviado_e_sempre_o_identificado_mesmo_no_modo_conector(envios, tmp_path):
    reg = captura.capturar("stj", _rec(), destino=tmp_path / "d", sonda=True, chave="stj_ua", user_agent="conector")
    assert reg.user_agent == captura.UA_IDENTIFICADO
    assert envios[0]["headers"]["User-Agent"] == captura.UA_IDENTIFICADO == envios.robots[0]["headers"]["User-Agent"]


def test_robots_que_veta_o_caminho_recusa_antes_do_get(envios, tmp_path):
    envios.robots_corpo = b"User-agent: *\nDisallow: /dataset/\n"
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "robots_recusa" and envios == []
    assert len(envios.robots) == 1


def test_robots_que_veta_o_robots_por_token_de_ia_tambem_recusa(envios, tmp_path):
    envios.robots_corpo = b"User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow:\n"
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "robots_recusa" and envios == []


def test_crawl_delay_maior_que_10_s_vale(envios, tmp_path):
    envios.robots_corpo = b"User-agent: *\nCrawl-Delay: 25\n"
    _capturar(tmp_path, _rec())
    assert ("sleep", 25.0) in envios.eventos and len(envios) == 1


def test_robots_que_nao_e_texto_simples_nao_vira_permissao(envios, tmp_path, monkeypatch):
    def fake(url, **kw):
        envios.eventos.append(("robots" if url.endswith("/robots.txt") else "fetch", url))
        return _resp(url, b"{}", "application/json")
    monkeypatch.setattr(httputil, "transport_fetch", fake)
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and [e[0] for e in envios.eventos] == ["robots"]  # o GET de conteúdo nem sai


def test_duas_capturas_concorrentes_respeitam_10_s_entre_si_pela_trava(envios, tmp_path):
    import threading
    resultados = []

    def uma(chave, consulta):
        resultados.append(_capturar(tmp_path, consulta, chave=chave))

    ts = [threading.Thread(target=uma, args=("stj_c1", _rec())),
          threading.Thread(target=uma, args=("stj_c2", _rec("textos20230518.zip")))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(resultados) == 2 and not any(r.unavailable for r in resultados)
    # no relógio simulado cada pedido saiu pelo menos 10 s depois do anterior (robots + 2 conteúdos, em série)
    saidas = [e for e in envios.eventos if e[0] in ("robots", "fetch")]
    assert len(saidas) == 3 and envios.relogio.dormidos == [10.0, 10.0]


def test_duas_instancias_somam_no_mesmo_teto_diario_persistente(envios, tmp_path):
    from freoa_verifica.connectors.stj_portao import StjPortao
    from freoa_verifica.connectors.httputil import connector_fetch

    def portao():
        return StjPortao(connector_fetch, home=tmp_path / "home", hosts=frozenset({HOST}), caminhos={HOST: ("/dataset/",)},
                         mimes=frozenset({"application/json"}), relogio=envios.relogio, teto_diario=3)
    a, b = portao(), portao()
    a.obter(f"https://{HOST}/robots.txt")  # 1
    a.obter(f"https://{HOST}/dataset/x")  # 2
    from freoa_verifica.connectors.base import Unavailable
    b.obter(f"https://{HOST}/dataset/y")  # 3, de outra instância sobre o mesmo estado
    with pytest.raises(Unavailable) as exc:
        a.obter(f"https://{HOST}/dataset/z")
    assert exc.value.reason == "teto_diario" and len(envios) == 2 and len(envios.robots) == 1


def _gravar_gasto(tmp_path, dia, usados):
    pasta = tmp_path / "home" / "stj_integras"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "orcamento-diario.json").write_text(json.dumps({"dia": dia, "usados": usados}), encoding="utf-8")


def test_o_8001_pedido_do_dia_e_recusado_antes_da_rede(envios, tmp_path):
    _gravar_gasto(tmp_path, "2026-12-10", 8000)
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "teto_diario" and reg.evidencia["limite"] == 8000
    assert envios == [] and envios.robots == [] and envios.eventos == []


def test_o_8000_pedido_do_dia_ainda_sai_e_o_gasto_fica_em_disco(envios, tmp_path):
    _gravar_gasto(tmp_path, "2026-12-10", 7998)
    reg = _capturar(tmp_path, _rec())  # robots (7.999º) e conteúdo (8.000º)
    assert not reg.unavailable
    gasto = json.loads((tmp_path / "home" / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))
    assert gasto == {"dia": "2026-12-10", "usados": 8000}
    assert _capturar(tmp_path, _rec("textos20230518.zip"), chave="stj_b").motivo == "teto_diario"


def test_a_virada_do_dia_civil_libera_o_teto(envios, tmp_path):
    from datetime import datetime, timezone
    _gravar_gasto(tmp_path, "2026-12-10", 8000)
    # 02:59Z de 11/12 ainda é 10/12 em America/Sao_Paulo (-03:00): continua barrado
    envios.relogio.t = datetime(2026, 12, 11, 2, 59, tzinfo=timezone.utc)
    assert _capturar(tmp_path, _rec(), chave="stj_x").motivo == "teto_diario"
    envios.relogio.t = datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc)  # meia-noite civil de 11/12
    assert not _capturar(tmp_path, _rec(), chave="stj_y").unavailable
    gasto = json.loads((tmp_path / "home" / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))
    assert gasto == {"dia": "2026-12-11", "usados": 2}


def test_pedido_que_nao_sai_devolve_a_vaga_do_teto(envios, tmp_path):
    envios.robots_corpo = b"User-agent: *\nCrawl-Delay: 4000\n"  # acima do teto operacional: o GET é recusado ao esperar
    reg = _capturar(tmp_path, _rec())  # o robots saiu (1 vaga); o GET reservou a dele e a devolveu ao ser recusado
    assert reg.unavailable and reg.motivo == "crawl_delay_acima_do_teto_operacional" and envios == []
    gasto = json.loads((tmp_path / "home" / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))
    assert gasto["usados"] == 1


@pytest.mark.parametrize("conteudo", [
    '{"dia": "2026-12-10", "usados": -1}', "{}", "null", "[]", '"x"', '{"dia": "ontem", "usados": 8000}',
    '{"dia": "2026-13-40", "usados": 1}', '{"dia": "2026-12-1", "usados": 1}', '{"dia": 20261210, "usados": 1}',
    '{"dia": "2026-12-10", "usados": 1.5}', '{"dia": "2026-12-10", "usados": "3"}', '{"dia": "2026-12-10", "usados": true}',
    '{"dia": "2026-12-10", "usados": 8001}', '{"dia": "2026-12-10", "usados": 1, "extra": 1}', '{"dia": "2026-12-10"}',
    '{"usados": 1}', "não é json",
], ids=lambda c: c[:30])
def test_contador_ilegivel_ou_fora_da_forma_recusa_sempre_sem_pedido(envios, tmp_path, conteudo):
    pasta = tmp_path / "home" / "stj_integras"
    pasta.mkdir(parents=True)
    (pasta / "orcamento-diario.json").write_text(conteudo, encoding="utf-8")
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "persistencia_local_falhou" and envios.eventos == []


@pytest.mark.parametrize("conteudo", [
    "null", "{}", "[]", '{"inicio": null, "mono": 1}', '{"inicio": "2026-12-10T15:00:00+00:00"}', '{"mono": 1.0}',
    '{"inicio": "ontem", "mono": 1.0}', '{"inicio": "2026-12-10T15:00:00", "mono": 1.0}',
    '{"inicio": "2026-12-10T15:00:00+00:00", "mono": "x"}', '{"inicio": "2026-12-10T15:00:00+00:00", "mono": null}',
    '{"inicio": "2026-12-10T15:00:00+00:00", "mono": 1.0, "extra": 1}', "não é json",
], ids=lambda c: c[:30])
def test_marca_de_ritmo_ilegivel_ou_nula_recusa_e_nunca_equivale_a_sem_marca(envios, tmp_path, conteudo):
    pasta = tmp_path / "home" / "stj_integras"
    pasta.mkdir(parents=True)
    (pasta / f"ritmo-{HOST}.json").write_text(conteudo, encoding="utf-8")
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "persistencia_local_falhou" and envios.eventos == []


def _portao(envios, tmp_path, teto, **kw):
    from freoa_verifica.connectors.httputil import connector_fetch
    from freoa_verifica.connectors.stj_portao import StjPortao
    return StjPortao(connector_fetch, home=tmp_path / "home", hosts=frozenset({HOST}), caminhos={HOST: ("/dataset/",)},
                     mimes=frozenset({"application/json"}), relogio=envios.relogio, teto_diario=teto, **kw)


def test_o_debito_vai_para_o_dia_do_envio_quando_a_espera_atravessa_a_meia_noite(envios, tmp_path):
    from datetime import datetime, timezone
    from freoa_verifica.connectors.base import Unavailable
    envios.relogio.t = datetime(2026, 12, 11, 2, 59, 55, tzinfo=timezone.utc)  # 23:59:55 de 10/12 em São Paulo
    p = _portao(envios, tmp_path, 2)
    p.obter(f"https://{HOST}/dataset/a")  # robots em 10/12; o GET sai 10 s depois, já em 11/12
    p.obter(f"https://{HOST}/dataset/b")
    with pytest.raises(Unavailable) as exc:
        p.obter(f"https://{HOST}/dataset/c")  # no dia 11 já saíram 2 pedidos: o teto é 2
    assert exc.value.reason == "teto_diario" and len(envios) == 2
    gasto = json.loads((tmp_path / "home" / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))
    assert gasto == {"dia": "2026-12-11", "usados": 2}


def test_relogio_que_volta_recusa_e_nunca_zera_o_contador(envios, tmp_path):
    from datetime import datetime, timezone
    from freoa_verifica.connectors.base import Unavailable
    from freoa_verifica.connectors.stj_portao import EstadoStj
    est = EstadoStj(tmp_path / "e")
    assert est.gastar("2026-12-10", 1) and est.gastar("2026-12-11", 1)  # 10 -> 11: o dia novo recomeça
    with pytest.raises(Unavailable, match="relogio_recuou"):  # 11 -> 10: recusa
        est.gastar("2026-12-10", 1)
    assert est.gastar("2026-12-11", 1) is False  # e o contador de 11/12 segue intacto
    # pelo portão: dia gravado posterior ao de hoje recusa antes da rede
    _gravar_gasto(tmp_path, "2026-12-11", 0)
    envios.relogio.t = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "relogio_recuou" and envios.eventos == []


def test_falha_ao_gravar_o_em_curso_devolve_a_vaga_da_reserva_no_estado_do_portao(envios, tmp_path, monkeypatch):
    from freoa_verifica.connectors.base import Unavailable
    from freoa_verifica.connectors.camara_estado import EstadoIndisponivel
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/dataset/a")  # robots + GET: 2 vagas no estado do portão (`home`)
    assert _gasto(tmp_path) == 2

    def falha(*a, **k):
        raise EstadoIndisponivel("disco")
    monkeypatch.setattr(p.estado, "marcar_em_curso", falha)
    n = len(envios)
    with pytest.raises(Unavailable, match="persistencia_local_falhou"):
        p.obter(f"https://{HOST}/dataset/b")
    assert _gasto(tmp_path) == 2 and len(envios) == n  # a vaga da reserva afetada voltou; nada saiu


def test_a_marca_do_ritmo_vale_pelo_fim_do_pedido(envios, tmp_path, monkeypatch):
    from datetime import timedelta
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    real = httputil.transport_fetch

    def lento(url, **kw):  # o envio demora 7 s (limitador, DNS) antes de a resposta chegar
        envios.relogio.t += timedelta(seconds=7)
        envios.relogio.m += 7
        return real(url, **kw)
    monkeypatch.setattr(httputil, "transport_fetch", lento)
    p.obter(f"https://{HOST}/dataset/lento")  # espera 10 s, sai e só responde 7 s depois
    envios.relogio.dormidos.clear()
    p.obter(f"https://{HOST}/dataset/seguinte")
    assert envios.relogio.dormidos == [10.0]  # contados do FIM do pedido lento (pelo início seriam 3 s)


def _gasto(tmp_path):
    return json.loads((tmp_path / "home" / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))["usados"]


def test_a_sentinela_de_arquivo_ausente_nao_e_reproduzivel_por_json(envios, tmp_path):
    for nome, dado in (("orcamento-diario.json", '{"__ausente__": true}'), (f"ritmo-{HOST}.json", '{"__ausente__": true}')):
        pasta = tmp_path / "home" / "stj_integras"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / nome).write_text(dado, encoding="utf-8")
        reg = _capturar(tmp_path, _rec(), chave=f"s_{nome[:3]}")
        assert reg.unavailable and reg.motivo == "persistencia_local_falhou" and envios.eventos == []
        (pasta / nome).unlink()


def test_fim_nao_gravado_conta_como_inicio_mais_o_tempo_limite_no_proximo_pedido(envios, tmp_path, monkeypatch):
    from freoa_verifica.connectors.camara_estado import EstadoIndisponivel
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    real = p.estado.marcar_inicio

    def sem_fim(*a, **k):  # o disco falha ao gravar o FIM (a marca "em curso" gravada antes permanece)
        raise EstadoIndisponivel("disco")
    monkeypatch.setattr(p.estado, "marcar_inicio", sem_fim)
    with pytest.raises(Exception):
        p.obter(f"https://{HOST}/dataset/a")
    monkeypatch.setattr(p.estado, "marcar_inicio", real)
    envios.relogio.dormidos.clear()
    q = _portao(envios, tmp_path, 100)  # outra instância, mesmo estado
    q.obter(f"https://{HOST}/dataset/b")
    assert envios.relogio.dormidos == [pytest.approx(60.0 + 10.0)]  # tempo-limite padrão (60 s) + intervalo (10 s)


def test_o_estado_do_ritmo_depois_do_fim_volta_ao_formato_simples(envios, tmp_path):
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/dataset/a")
    marca = json.loads((tmp_path / "home" / "stj_integras" / f"ritmo-{HOST}.json").read_text(encoding="utf-8"))
    assert set(marca) == {"inicio", "mono"}


@pytest.mark.parametrize("url", [f"https://{HOST.upper()}/dataset/a", f"https://{HOST}:443/dataset/a",
                                 f"https://{HOST.upper()}:443/dataset/a"])
def test_o_portao_aceita_host_em_maiusculas_e_porta_443_como_o_planejamento(envios, tmp_path, url):
    p = _portao(envios, tmp_path, 100)
    p.obter(url)
    assert envios[-1]["url"] == f"https://{HOST}/dataset/a"


@pytest.mark.parametrize("url", [f"https://{HOST}:8443/dataset/a", f"http://{HOST}/dataset/a", f"https://u@{HOST}/dataset/a"])
def test_o_portao_recusa_outras_portas_esquemas_e_credenciais(envios, tmp_path, url):
    from freoa_verifica.connectors.base import Unavailable
    with pytest.raises(Unavailable):
        _portao(envios, tmp_path, 100).obter(url)
    assert len(envios) == 0


def test_dois_processos_de_verdade_somam_no_mesmo_teto_e_respeitam_o_intervalo(tmp_path):
    import multiprocessing
    ctx = multiprocessing.get_context("spawn")
    home, notas = tmp_path / "estado", tmp_path / "notas.txt"
    intervalo = 0.6
    with ctx.Pool(4) as pool:
        resultados = pool.starmap(_trabalhar_stj, [(str(home), str(notas), 4, intervalo, i) for i in range(6)])
    # teto 4 = o robots + 3 pedidos de conteúdo; os outros 3 processos são recusados pelo teto compartilhado
    assert sorted(resultados) == ["ok", "ok", "ok", "teto_diario", "teto_diario", "teto_diario"]
    linhas = [ln.split() for ln in notas.read_text(encoding="utf-8").splitlines()]
    assert len(linhas) == 8 and sum(1 for m, _, nome in linhas if m == "ini" and nome == "robots.txt") == 1
    # as linhas saem na ordem em que foram escritas: ini, fim, ini, fim... (nenhum pedido sobrepõe outro)
    assert [m for m, _, _ in linhas] == ["ini", "fim"] * 4, linhas
    tempos = [float(t) for _, t, _ in linhas]
    assert all(ini - fim >= intervalo - 0.05 for fim, ini in zip(tempos[1::2], tempos[2::2])), tempos  # FIM -> INÍCIO
    gasto = json.loads((home / "stj_integras" / "orcamento-diario.json").read_text(encoding="utf-8"))
    assert gasto["usados"] == 4


def _trabalhar_stj(*args):
    from tests.stj_portao_helper import trabalhar
    return trabalhar(*args)


def test_o_recibo_do_robots_pedido_explicitamente_e_datado_no_instante_do_envio(envios, monkeypatch, tmp_path):
    from datetime import datetime, timezone

    class DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return envios.relogio.t.astimezone(tz or timezone.utc)

    _capturar(tmp_path, _rec())  # deixa a marca do ritmo: o próximo pedido espera 10 s
    monkeypatch.setattr(captura, "datetime", DT)
    t0 = envios.relogio.t
    reg = captura.capturar("stj", url=f"https://{HOST}/robots.txt", destino=tmp_path / "r", sonda=True, chave="r")
    assert (datetime.fromisoformat(reg.capturado_em) - t0).total_seconds() >= 9.0  # depois da espera de 10 s


def test_o_get_por_url_tem_o_limite_padrao_de_10_mib_e_o_plano_o_seu(envios, tmp_path):
    captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / "u", sonda=True, chave="u")
    assert envios[-1]["max_bytes"] == 10 * 1024 * 1024
    _capturar(tmp_path, _rec(), chave="stj_lim")
    assert envios[-1]["max_bytes"] == 2 * 1024 * 1024


@pytest.mark.repositorio  # carrega `scripts/capturar_fixture.py` do checkout: fora da seleção da wheel
def test_o_portao_vale_pelo_ponto_de_entrada_capturar_fixture_tambem(envios, monkeypatch, tmp_path):
    mod = _script_fixture(monkeypatch, _fx(tmp_path))
    assert mod.main(["--conector", "stj", "--sonda", "--saida", str(tmp_path / "s"), "--chave", "stj_s",
                     "--user-agent", "identificado", "--consulta", json.dumps(PAGINA)]) == 0
    assert [e[0] for e in envios.eventos] == ["robots", "sleep", "fetch"]
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 0
    assert [e[0] for e in envios.eventos] == ["robots", "sleep", "fetch", "sleep", "fetch"]


def test_o_portao_vale_para_toda_captura_do_conector_stj_inclusive_url_e_sonda(envios, tmp_path):
    # não só por consulta: o GET por `--url` do conector (com e sem sonda) também passa pelo robots e pelo intervalo
    for sonda in (True, False):
        captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / f"u{sonda}", sonda=sonda,
                         chave="stj_u", user_agent="identificado")
    captura.capturar("stj", url=f"https://{HOST}/dataset/y", destino=tmp_path / "u3", sonda=True, chave="stj_y")
    assert [e[0] for e in envios.eventos] == ["robots", "sleep", "fetch", "sleep", "fetch", "sleep", "fetch"]
    assert envios.relogio.dormidos == [10.0, 10.0, 10.0]


def test_url_fora_do_caminho_do_plano_nao_passa_pelo_portao(envios, tmp_path):
    reg = captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / "d", sonda=True, chave="stj_u")
    assert not reg.unavailable
    from freoa_verifica.connectors.stj_portao import StjPortao
    from freoa_verifica.connectors.base import Unavailable
    p = StjPortao(lambda *a, **k: None, home=None, hosts=frozenset({HOST}), caminhos={HOST: ("/dataset/",)},
                  mimes=frozenset({"application/json"}), relogio=envios.relogio)
    for url in (f"https://{HOST}/api/3/action/package_show", f"https://{HOST}/robots.txt?x=1", f"http://{HOST}/dataset/x",
                "https://outro.example/dataset/x", f"https://{HOST}:8443/dataset/x", f"https://{HOST}/revision/x"):
        with pytest.raises(Unavailable, match="url_nao_admitida"):
            p.obter(url)


def test_a_producao_dorme_de_verdade_o_gancho_padrao_e_time_sleep():
    import time
    assert captura._dormir is time.sleep  # trocar por função vazia tiraria o intervalo do portal
    relogio = captura._novo_relogio()
    assert relogio.sleep.__func__.__qualname__.endswith("RelogioDaCaptura.sleep")


def test_capturado_em_e_tomado_no_instante_do_pedido_depois_das_esperas_mesmo_atravessando_a_meia_noite(
        envios, monkeypatch, tmp_path):
    from datetime import datetime, timezone

    class DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return envios.relogio.t.astimezone(tz or timezone.utc)

    envios.relogio.t = datetime(2026, 12, 7, 23, 59, 55, tzinfo=timezone.utc)
    monkeypatch.setattr(captura, "datetime", DT)
    reg = _capturar(tmp_path, PAGINA)
    assert reg.capturado_em.startswith("2026-12-08T00:00:05")  # o GET saiu 10 s depois do robots: já é o dia seguinte


@pytest.mark.parametrize("arquivo", ["stj_orfa.zip", "stj_orfa.json"])
def test_corpo_orfao_no_destino_e_recusado_antes_de_esperar_e_de_pedir(envios, tmp_path, arquivo):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / arquivo).write_bytes(b"x")
    nome = "20230518.zip" if arquivo.endswith(".zip") else "metadados20230518.json"
    with pytest.raises(ValueError, match="já existe"):
        _capturar(tmp_path, _rec(nome), chave="stj_orfa")
    assert envios == [] and envios.eventos == []  # zero pedidos e zero esperas


def test_diretorio_com_o_nome_previsto_em_outra_caixa_e_recusado_antes_de_esperar_e_de_pedir(envios, tmp_path):
    (tmp_path / "d" / "R.ZIP").mkdir(parents=True)
    with pytest.raises(ValueError, match=r"(?i)já existe r\.zip"):  # em sistema que não distingue maiúsculas a recusa cita o nome previsto
        _capturar(tmp_path, _rec("20230518.zip"), chave="r")
    assert envios == [] and envios.eventos == []  # zero pedidos e zero esperas
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["R.ZIP"]


def test_nenhuma_captura_do_conector_stj_aceita_redirecionamento_nos_tres_caminhos(envios, tmp_path):
    # consulta, `--url` e sonda com `--url` pedem ao transporte limite 0: um 3xx não gera segundo pedido sem espera
    captura.capturar("stj", PAGINA, destino=tmp_path / "a", sonda=True, chave="stj_a")
    captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / "b", sonda=False, chave="stj_b")
    captura.capturar("stj", url=f"https://{HOST}/dataset/y", destino=tmp_path / "c", sonda=True, chave="stj_c")
    assert [e["max_redirects"] for e in envios] == [0, 0, 0]
    assert [e["max_redirects"] for e in envios.robots] == [0]


def test_resposta_3xx_do_conector_stj_vira_indisponivel_e_nao_gera_segundo_pedido(envios, monkeypatch, tmp_path):
    def fake(url, **kw):
        # honra o limite recebido, como o transporte real: com limite > 0 seguiria o 301 e contaria um segundo pedido
        if url.endswith("/robots.txt"):
            return _resp(url, ROBOTS, "text/plain")
        envios.append({"url": url, **kw})
        envios.eventos.append(("fetch", url))
        r = _resp(url, b"", "text/html")
        resp = Response(**{**r.__dict__, "status": 301, "headers": {"location": f"https://{HOST}/dataset/canonico"}})
        if kw.get("max_redirects", 3) > 0:
            return fake(f"https://{HOST}/dataset/canonico", **{**kw, "max_redirects": kw["max_redirects"] - 1})
        return resp

    monkeypatch.setattr(httputil, "transport_fetch", fake)
    reg = captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / "d", sonda=True, chave="stj_r")
    assert reg.unavailable and [e[0] for e in envios.eventos] == ["sleep", "fetch"]  # um pedido de conteúdo só
    # sanidade do transporte falso: com limite > 0 ele geraria mais de um pedido (é isso que o limite 0 impede)
    envios.eventos.clear()
    fake(f"https://{HOST}/dataset/x", max_redirects=2)
    assert len(envios.eventos) == 3


@pytest.mark.parametrize("extensao", ["txt", "zip", "json", "bin", "captura.json"])
def test_corpo_existente_por_qualquer_extensao_e_recusado_antes_de_esperar_e_de_pedir(envios, tmp_path, extensao):
    # `--sonda --url .../robots.txt`: o plano não declara a extensão, mas o arquivo `r.<qualquer>` já ocupa a chave
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / f"r.{extensao}").write_bytes(b"x")
    with pytest.raises(ValueError, match="já existe"):
        captura.capturar("stj", url=f"https://{HOST}/robots.txt", destino=tmp_path / "d", sonda=True, chave="r",
                         user_agent="identificado")
    assert envios == [] and envios.eventos == []


@pytest.mark.parametrize("nome", ["R.zip", "R.TXT", "r.Captura.JSON", "R.captura.json"])
def test_nome_existente_barra_a_chave_sem_distinguir_maiusculas_antes_de_esperar_e_de_pedir(envios, tmp_path, nome):
    # no Windows `R.zip` É `r.zip`; o critério é o mesmo em qualquer sistema (mais estrito que o necessário no POSIX)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / nome).write_bytes(b"x")
    with pytest.raises(ValueError, match="já existe"):
        _capturar(tmp_path, _rec("20230518.zip"), chave="r")
    with pytest.raises(ValueError, match="já existe"):
        captura.capturar("stj", url=f"https://{HOST}/robots.txt", destino=tmp_path / "d", sonda=True, chave="r")
    assert envios == [] and envios.eventos == []


def test_subpasta_com_o_prefixo_da_chave_nao_barra_a_captura(envios, tmp_path):
    (tmp_path / "d" / "r.d").mkdir(parents=True)
    captura.capturar("stj", url=f"https://{HOST}/robots.txt", destino=tmp_path / "d", sonda=True, chave="r")
    assert len(envios.robots) == 1


def test_caminho_previsto_que_existe_e_conferido_pelo_proprio_sistema_de_arquivos(envios, monkeypatch, tmp_path):
    # o plano declara `.zip`: o caminho previsto é conferido por `exists()` (no Windows, a equivalência de nomes é do sistema)
    (tmp_path / "d").mkdir()
    previsto = (tmp_path / "d" / "r.zip").resolve()
    original = captura.Path.exists
    monkeypatch.setattr(captura.Path, "exists", lambda self: True if self == previsto else original(self))
    with pytest.raises(ValueError, match="já existe"):
        _capturar(tmp_path, _rec("20230518.zip"), chave="r")
    assert envios == [] and envios.eventos == []


def test_arquivo_de_outra_chave_com_o_mesmo_prefixo_nao_conta_como_corpo_existente(envios, tmp_path):
    (tmp_path / "d").mkdir()
    for nome in ("r_backup.zip", "r2.txt", "rr.txt"):
        (tmp_path / "d" / nome).write_bytes(b"x")
    captura.capturar("stj", url=f"https://{HOST}/dataset/x", destino=tmp_path / "d", sonda=True, chave="r")
    assert len(envios) == 1


def test_consulta_recusada_nao_espera_nem_pede(envios, tmp_path):
    with pytest.raises(ValueError):
        _capturar(tmp_path, {"alvo": "api"})
    assert envios.eventos == []


def test_so_a_captura_stj_passa_pelo_portao_os_outros_conectores_seguem_sem_robots_nem_espera(envios, tmp_path):
    captura.capturar("tjdft", {"query": "x", "pagina": 1, "tamanho": 10}, destino=tmp_path / "t", sonda=False, chave="k")
    assert [e[0] for e in envios.eventos] == ["fetch"]


def test_todo_mime_que_o_plano_admite_para_json_o_leitor_tambem_aceita():
    # captura e leitura não podem discordar: o JSON de 2024 (UTF-8 sem BOM) lido com o MIME que o recibo teria
    from freoa_verifica.connectors.stj_integras_epocas import ler_pacote
    from tests import stj_integras_fixtures as fx
    plano = captura._plano_stj_integras(_rec("metadados20241226.json"))
    assert plano["mimes"]
    for mime in plano["mimes"]:
        assert ler_pacote(fx.metadados(fx.PASTA_ATUAL), fx.zip_textos(fx.PASTA_ATUAL), content_type=mime).itens
    # e o que o leitor recusa (JSON como binário genérico) o plano não admite
    assert "application/octet-stream" not in plano["mimes"]


def test_os_mimes_do_plano_sao_os_do_que_o_leitor_aceita():
    assert captura._plano_stj_integras(_rec("metadados20241226.json"))["mimes"] == {"application/json"}
    assert captura._plano_stj_integras(_rec("20230518.zip"))["mimes"] == {"application/zip"}


def test_o_intervalo_do_portao_respeita_o_crawl_delay_do_portal():
    from freoa_verifica.connectors.stj_portao import INTERVALO_MINIMO_S, TETO_DIARIO
    assert INTERVALO_MINIMO_S >= 10.0 and TETO_DIARIO == 8000  # `Crawl-Delay: 10` do robots e o orçamento do projeto
    assert "espera_antes_s" not in captura._plano_stj_integras(PAGINA)


# ---- o download de um recurso ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("arquivo, extensao, mimes", [
    ("metadados20230518.json", ".json", {"application/json"}),  # o que os recibos reais mostram (os 4 JSON e os 4 ZIP)
    ("20230518.json", ".json", {"application/json"}),
    ("20230518.zip", ".zip", {"application/zip"}),
    ("textos20230518.zip", ".zip", {"application/zip"}),
])
def test_download_de_recurso_so_com_o_caminho_exato_e_o_teto_pequeno(envios, tmp_path, arquivo, extensao, mimes):
    reg = _capturar(tmp_path, _rec(arquivo))
    (e,) = envios
    caminho = f"/dataset/{CONJ}/resource/{REC}/download/{arquivo}"
    assert e["url"] == f"https://{HOST}{caminho}" and e["allowed_path_prefixes"] == {HOST: (caminho,)}  # só o caminho exato
    assert e["allowed_mimes"] == mimes
    assert e["max_bytes"] == 2 * 1024 * 1024 and e["max_redirects"] == 0
    assert e["timeout"] == 60.0  # padrão do instrumento
    assert reg.arquivo == f"stj_k{extensao}"  # a extensão vem do nome do arquivo, não do MIME genérico


def test_zip_grava_com_a_extensao_do_arquivo_e_o_recibo_leva_mime_e_hash(envios, tmp_path, monkeypatch):
    corpo = b"PK\x05\x06" + b"\x00" * 18  # o que o transporte falso entrega para `.zip`
    reg = _capturar(tmp_path, _rec("20230518.zip"))
    assert (tmp_path / "d" / "stj_k.zip").read_bytes() == corpo and reg.content_type == "application/zip"
    recibo = json.loads((tmp_path / "d" / "stj_k.captura.json").read_text(encoding="utf-8"))
    assert recibo["sha256"] == hashlib.sha256(corpo).hexdigest() and recibo["metodo"] == "GET"


@pytest.mark.parametrize("consulta", [
    {"alvo": "api"}, {"alvo": "conjunto", "extra": 1}, {"alvo": "conjunto", "conjunto": CONJ}, {},
    {"alvo": "recurso"}, {**_rec(), "url": f"https://{HOST}/api/3/action/package_show"},
    {**_rec(), "caminho": "/api/"}, {"alvo": "recurso", "conjunto": CONJ, "recurso": REC},
    _rec(conjunto="../../api/3/action/package_show"), _rec(conjunto="api"), _rec(recurso="api"),
    _rec(conjunto=CONJ.upper()), _rec(recurso=REC.upper()), _rec(conjunto=CONJ + "/"), _rec(conjunto=CONJ[:-1]),
    _rec(conjunto=f"{CONJ}/history"), _rec(conjunto=OUTRO_CONJ), _rec("20230518.zip", conjunto=OUTRO_CONJ),
    _rec(conjunto="00000000-0000-0000-0000-000000000000"), _rec(arquivo="../x.json"), _rec(arquivo="a/20230518.json"),
    _rec(arquivo="20230518.txt"), _rec(arquivo="metadados20230518.zip"), _rec(arquivo="textos20230518.json"),
    _rec(arquivo="metadados20230518.json?x=1"), _rec(arquivo="metadados20230518.json#"), _rec(arquivo="Metadados20230518.json"),
    _rec(arquivo="metadados2023518.json"), _rec(arquivo="metadados202305189.json"), _rec(arquivo="metadados20231318.json"),
    _rec(arquivo="metadados20230230.json"), _rec(arquivo="metadados20230518.json\n"), _rec(arquivo="x.json"),
    _rec(arquivo=""), _rec(arquivo=None), _rec(arquivo=20230518), _rec(conjunto=None), _rec(recurso=1),
    _rec(arquivo="metadados٢٠٢٣٠٥١٨.json"),  # dígitos Unicode não são dígitos do nome
    {"alvo": ["conjunto"]},
])
def test_consulta_fora_das_duas_formas_e_recusada_antes_da_rede(envios, tmp_path, consulta):
    with pytest.raises(ValueError):
        _capturar(tmp_path, consulta)
    assert envios == [] and not (tmp_path / "d").exists()


def test_nenhum_plano_valido_aponta_para_api_nem_para_outro_caminho_do_robots():
    for consulta in (PAGINA, _rec(), _rec("20230518.zip"), _rec("textos20230518.zip"), _rec("20230518.json")):
        plano = captura._plano_stj_integras(consulta)
        for vetado in ("/api/", "/dataset/rate/", "/revision/", "/history"):
            assert vetado not in plano["url"], (vetado, plano["url"])
        assert plano["metodo"] == "GET" and len(plano["etapas"]) == 1 and plano["etapas"][0]["body"] is None
        assert plano["hosts"] == frozenset({HOST})


def test_plano_de_integras_so_aceita_o_uuid_do_conjunto_de_integras_e_antes_da_rede(envios, tmp_path):
    # o caso do parecer: o UUID do conjunto de ESPELHOS, com um recurso e um nome de arquivo bem formados, daria a URL
    # inventariada como `stj_espelhos_amostra`; o plano de íntegras não pode chegar a ela
    with pytest.raises(ValueError, match="conjunto de íntegras"):
        captura._plano_stj_integras(_rec("20260831.json", conjunto=OUTRO_CONJ))
    with pytest.raises(ValueError, match="conjunto de íntegras"):
        _capturar(tmp_path, _rec("20260831.json", conjunto=OUTRO_CONJ))
    assert envios == [] and not (tmp_path / "d").exists()
    assert captura._plano_stj_integras(_rec("20260831.json"))["url"].split("/")[4] == captura.STJ_INTEGRAS_CONJUNTO_UUID


def test_o_uuid_do_conjunto_de_integras_e_uma_constante_so_compartilhada_com_o_roteiro_e_o_inventario():
    assert CONJ == captura.STJ_INTEGRAS_CONJUNTO_UUID
    manifesto = json.loads((Path(__file__).parent / "fixtures" / "FIXTURES.json").read_text(encoding="utf-8"))
    entradas = {k: e for k, e in manifesto.items() if k.startswith("stj_integras_")}
    assert entradas and not any(e["categoria"] == "captura_real" for e in entradas.values())  # nenhuma é captura nossa
    assert not any(OUTRO_CONJ in json.dumps(e) for e in entradas.values())


@pytest.mark.repositorio
def test_o_roteiro_usa_a_mesma_constante_do_plano_sem_literal_proprio():
    mod = _roteiro()
    assert mod.CONJUNTO is captura.STJ_INTEGRAS_CONJUNTO_UUID
    fonte = (Path(__file__).resolve().parents[1] / "scripts" / "capturar_stj_integras.py").read_text(encoding="utf-8")
    assert CONJ not in fonte  # o literal mora só em `captura.py`


def test_o_plano_nao_muda_o_conector_stj_nem_a_captura_por_url_dos_outros(envios, tmp_path):
    from freoa_verifica.connectors.stj import StjConnector
    assert "/api/" not in StjConnector.path_prefixes[HOST]  # decisão 0106: o robots veta `/api/`; o plano não o reabre
    plano = captura._planejar("stj", None, f"https://{HOST}/dataset/x")  # o GET por url do conector, inalterado
    assert plano["path_prefixes"] == StjConnector.path_prefixes and "extensao" not in plano


def test_plano_do_stj_exige_consulta_e_nao_aceita_as_duas_coisas(envios, tmp_path):
    with pytest.raises(ValueError):
        captura._planejar("stj", PAGINA, f"https://{HOST}/dataset/x")


# ---- fixture em subpasta ---------------------------------------------------------------------------------------------
def _fx(base: Path) -> Path:
    fx = base / "fx"
    fx.mkdir()
    (fx / "FIXTURES.json").write_bytes(b"{}\n")
    return fx


def test_registrar_fixture_em_pasta_da_epoca_inventaria_o_caminho(envios, tmp_path):
    reg = _capturar(tmp_path, _rec("metadados20230518.json"), sonda=False, chave="stj_integras_2023_s1_metadados")
    fx = _fx(tmp_path)
    captura.registrar_fixture(reg, "stj_integras_2023_s1_metadados", fx, pasta="stj_integras/2023-s1")
    manifesto = json.loads((fx / "FIXTURES.json").read_text(encoding="utf-8"))
    assert manifesto["stj_integras_2023_s1_metadados"]["file"] == "stj_integras/2023-s1/stj_integras_2023_s1_metadados.json"
    assert manifesto["stj_integras_2023_s1_metadados__captura"]["file"].startswith("stj_integras/2023-s1/")
    assert (fx / "stj_integras" / "2023-s1" / "stj_integras_2023_s1_metadados.captura.json").is_file()
    assert validar_inventario(fx) == []


@pytest.mark.parametrize("pasta", ["../x", "/abs", "A", "a/b/c", "a//b", "", "a b", "a/../b", "a\\b", "x/Y"])
def test_pasta_invalida_e_recusada(envios, tmp_path, pasta):
    reg = _capturar(tmp_path, _rec(), sonda=False, chave="stj_k2")
    with pytest.raises(ValueError, match="pasta inválida"):
        captura.registrar_fixture(reg, "stj_k2", _fx(tmp_path), pasta=pasta)


def _atalho(destino: Path, alvo: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        destino.symlink_to(alvo, target_is_directory=True)
    except (OSError, NotImplementedError):  # Windows sem privilégio de link simbólico
        pytest.skip("sem link simbólico neste ambiente")


@pytest.mark.parametrize("nivel", ["pasta_da_epoca", "primeiro_nivel", "para_dentro_das_fixtures"])
def test_pasta_que_e_atalho_e_recusada_antes_de_gravar_qualquer_arquivo(envios, tmp_path, nivel):
    reg = _capturar(tmp_path, _rec("metadados20230518.json"), sonda=False, chave="stj_integras_x")
    fx = _fx(tmp_path)
    fora = tmp_path / "EXTERNO"
    fora.mkdir()
    if nivel == "pasta_da_epoca":
        (fx / "stj_integras").mkdir()
        _atalho(fx / "stj_integras" / "2023-s1", fora)  # uma pasta válida pelo nome que aponta para FORA da árvore
    elif nivel == "primeiro_nivel":
        _atalho(fx / "stj_integras", fora)
    else:
        (fx / "real").mkdir()
        (fx / "stj_integras").mkdir()
        _atalho(fx / "stj_integras" / "2023-s1", fx / "real")  # dentro da árvore, mas o manifesto registraria outro caminho
    antes = (fx / "FIXTURES.json").read_bytes()
    with pytest.raises(ValueError, match="pasta"):
        captura.registrar_fixture(reg, "stj_integras_x", fx, pasta="stj_integras/2023-s1")
    assert list(fora.iterdir()) == [] and list((fx / "real").iterdir() if nivel == "para_dentro_das_fixtures" else []) == []
    assert (fx / "FIXTURES.json").read_bytes() == antes and not (fx / "FIXTURES.json.pendente").exists()


def _publicacao_interrompida(fx: Path, pasta_real: Path, chave: str = "stj_integras_r",
                             rel: str = "stj_integras/2023-s1") -> tuple[Path, Path]:
    """Estado deixado por uma queda DEPOIS do manifesto confirmado: diário com os renomeios pendentes e os temporários
    na pasta. Devolve (temporário, destino final) do corpo, relativos a `pasta_real`."""
    tmp = pasta_real / f"{chave}.json.0123456789ab.tmp"
    tmp.write_bytes(b"corpo")
    (fx / "FIXTURES.json").write_text(json.dumps({chave: {}}), encoding="utf-8")
    (fx / "FIXTURES.json.pendente").write_text(json.dumps({
        "chave": chave, "pares": [[f"{rel}/{tmp.name}", f"{rel}/{chave}.json"],  # corpo e recibo, como o publicador grava
                                  [f"{rel}/{chave}.captura.json.0123456789ab.tmp", f"{rel}/{chave}.captura.json"]]}),
        encoding="utf-8")
    return tmp, pasta_real / f"{chave}.json"


def test_recuperacao_apos_interrupcao_confere_o_confinamento_antes_de_qualquer_renomeio(tmp_path):
    # a pasta com os temporários foi movida para FORA e o nome antigo passou a apontar para ela
    fx = _fx(tmp_path)
    fora = tmp_path / "EXTERNO"
    fora.mkdir()
    tmp, final = _publicacao_interrompida(fx, fora)
    (fx / "stj_integras").mkdir()
    _atalho(fx / "stj_integras" / "2023-s1", fora)
    with pytest.raises(ValueError, match="pasta"):
        captura.recuperar_pendentes(fx)
    assert tmp.exists() and not final.exists()  # nada foi renomeado no destino externo
    assert (fx / "FIXTURES.json.pendente").exists()  # o diário fica, para decisão humana


def test_recuperacao_apos_interrupcao_sem_atalho_segue_concluindo_a_publicacao(tmp_path):
    fx = _fx(tmp_path)
    pasta = fx / "stj_integras" / "2023-s1"
    pasta.mkdir(parents=True)
    tmp, final = _publicacao_interrompida(fx, pasta)
    captura.recuperar_pendentes(fx)
    assert final.read_bytes() == b"corpo" and not tmp.exists() and not (fx / "FIXTURES.json.pendente").exists()


def test_validar_pasta_com_a_arvore_de_fixtures_confere_o_caminho_resolvido(tmp_path):
    fx = _fx(tmp_path)
    captura.validar_pasta("stj_integras/2023-s1", fx)  # ainda inexistente, sem atalho: vale
    (fx / "stj_integras").mkdir()
    captura.validar_pasta("stj_integras/2023-s1", fx)
    _atalho(fx / "stj_integras" / "2024-s1", tmp_path)
    with pytest.raises(ValueError, match="pasta"):
        captura.validar_pasta("stj_integras/2024-s1", fx)
    with pytest.raises(ValueError, match="pasta inválida"):
        captura.validar_pasta("../x", fx)


def test_sem_pasta_o_comportamento_antigo_segue_a_pasta_do_conector(envios, tmp_path):
    reg = _capturar(tmp_path, _rec(), sonda=False, chave="stj_k3")
    fx = _fx(tmp_path)
    captura.registrar_fixture(reg, "stj_k3", fx)
    assert json.loads((fx / "FIXTURES.json").read_text(encoding="utf-8"))["stj_k3"]["file"] == "stj/stj_k3.json"


# ---- o roteiro (lê `scripts/` do checkout: marcado `repositorio`, fora da seleção da wheel) -------------------------------
def _roteiro():
    caminho = Path(__file__).resolve().parents[1] / "scripts" / "capturar_stj_integras.py"
    spec = importlib.util.spec_from_file_location("capturar_stj_integras_teste", caminho)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def roteiro(monkeypatch):
    """O roteiro com subprocesso falso. `time.sleep` é espiado: o roteiro NÃO dorme (a espera é do plano, em cada subprocesso)."""
    import time
    mod = _roteiro()
    chamadas, esperas = [], []

    def run(cmd, check=False):
        chamadas.append(cmd)
        return type("R", (), {"returncode": mod_rc.get(len(chamadas), 0)})()

    mod_rc: dict[int, int] = {}
    monkeypatch.setattr(mod.subprocess, "run", run)
    monkeypatch.setattr(time, "sleep", esperas.append)
    mod.chamadas, mod.esperas, mod.rc = chamadas, esperas, mod_rc
    return mod


def _preencher(mod, monkeypatch):
    monkeypatch.setattr(mod, "CONJUNTO", CONJ)
    monkeypatch.setattr(mod, "PEDIDOS", [
        ("c_a", "stj_integras/2023-s1", REC, "metadados20230518.json"),
        ("c_b", "stj_integras/2023-s1", REC, "textos20230518.zip"),
        ("c_c", "stj_integras/2024-s2", REC, "20241126.json"),
    ])


def _com_marcadores(mod, monkeypatch):
    """O mecanismo do marcador, com dados injetados: a lista real do roteiro já está preenchida."""
    monkeypatch.setattr(mod, "CONJUNTO", mod.PREENCHER)
    monkeypatch.setattr(mod, "PEDIDOS", [("c_a", "stj_integras/2023-s1", mod.PREENCHER, mod.PREENCHER)])


@pytest.mark.repositorio
def test_sem_argumentos_so_lista_o_plano_sem_rede(roteiro, capsys, monkeypatch):
    _com_marcadores(roteiro, monkeypatch)
    assert roteiro.main([]) == 0
    saida = capsys.readouterr().out
    assert roteiro.chamadas == [] and roteiro.esperas == []
    assert "dataset/integras-de-decisoes" in saida and "[a preencher]" in saida and "/api/" not in saida


@pytest.mark.repositorio
def test_executar_com_marcador_a_preencher_recusa_antes_de_qualquer_pedido(roteiro, capsys, monkeypatch):
    _com_marcadores(roteiro, monkeypatch)
    assert roteiro.main(["--executar"]) == 2
    assert roteiro.chamadas == [] and "preencha" in capsys.readouterr().err


@pytest.mark.repositorio
def test_listagem_faz_um_pedido_de_sonda_fora_do_repositorio(roteiro, tmp_path):
    assert roteiro.main(["--listagem", "--saida", str(tmp_path / "lista")]) == 0
    (cmd,) = roteiro.chamadas
    assert "--sonda" in cmd and cmd[cmd.index("--conector") + 1] == "stj" and "--url" not in cmd
    assert json.loads(cmd[cmd.index("--consulta") + 1]) == PAGINA
    assert cmd[cmd.index("--user-agent") + 1] == "identificado" and roteiro.esperas == []


@pytest.mark.repositorio
def test_listagem_exige_saida_e_recusa_destino_no_repositorio(roteiro):
    with pytest.raises(SystemExit):
        roteiro.main(["--listagem"])
    with pytest.raises(SystemExit):
        roteiro.main(["--listagem", "--saida", str(roteiro.RAIZ / "tests" / "x")])
    with pytest.raises(SystemExit):
        roteiro.main(["--listagem", "--executar", "--saida", "/tmp/x"])
    assert roteiro.chamadas == []


@pytest.mark.repositorio
def test_executar_faz_um_subprocesso_por_pedido_sem_esperar_por_conta_propria_e_nunca_usa_url(roteiro, monkeypatch):
    _preencher(roteiro, monkeypatch)
    assert roteiro.main(["--executar"]) == 0
    assert roteiro.esperas == [] and len(roteiro.chamadas) == 3
    for cmd in roteiro.chamadas:
        assert "--url" not in cmd and "--sonda" not in cmd and cmd[cmd.index("--user-agent") + 1] == "identificado"
        assert cmd[cmd.index("--pasta") + 1].startswith("stj_integras/")
        consulta = json.loads(cmd[cmd.index("--consulta") + 1])
        captura._plano_stj_integras(consulta)  # cada pedido do roteiro passa pelo plano fechado


@pytest.mark.repositorio
def test_executar_para_no_primeiro_erro_sem_repetir(roteiro, monkeypatch, capsys):
    _preencher(roteiro, monkeypatch)
    roteiro.rc[2] = 1
    assert roteiro.main(["--executar"]) == 1
    assert len(roteiro.chamadas) == 2 and roteiro.esperas == []
    assert "c_b" in capsys.readouterr().err


@pytest.mark.repositorio
def test_executar_com_chave_faz_so_um_pedido(roteiro, monkeypatch):
    _preencher(roteiro, monkeypatch)
    assert roteiro.main(["--executar", "--chave", "c_c"]) == 0
    assert len(roteiro.chamadas) == 1 and roteiro.esperas == []


@pytest.mark.repositorio
def test_o_roteiro_nao_dorme_nem_guarda_estado_o_intervalo_e_do_portao_em_cada_pedido(roteiro, monkeypatch, tmp_path):
    _preencher(roteiro, monkeypatch)
    assert roteiro.main(["--executar"]) == 0 and len(roteiro.chamadas) == 3
    assert roteiro.main(["--listagem", "--saida", str(tmp_path / "l")]) == 0
    assert roteiro.esperas == []  # nenhuma espera em dobro: o portão de cada subprocesso já cumpre os 10 s
    fonte = (Path(__file__).resolve().parents[1] / "scripts" / "capturar_stj_integras.py").read_text(encoding="utf-8")
    assert not hasattr(roteiro, "ESTADO") and not hasattr(roteiro, "INTERVALO_S") and "tempfile" not in fonte


@pytest.mark.repositorio
def test_a_documentacao_do_roteiro_diz_que_o_intervalo_e_o_teto_sao_do_portao():
    doc = " ".join(_roteiro().__doc__.split())
    assert "portão" in doc and "10 s" in doc and "8.000" in doc and "robots" in doc and "12 s" not in doc


def test_outros_conectores_seguem_com_o_tempo_limite_padrao_de_60_s(envios, tmp_path):
    captura.capturar("tjdft", {"query": "x", "pagina": 1, "tamanho": 10}, destino=tmp_path / "t", sonda=False, chave="k")
    assert envios[-1]["timeout"] == 60.0


@pytest.mark.repositorio
def test_a_lista_real_do_roteiro_esta_preenchida_e_cada_pedido_passa_pelo_plano_fechado(roteiro):
    assert roteiro.PREENCHER not in (roteiro.CONJUNTO, *[x for p in roteiro.PEDIDOS for x in p[2:]])
    for chave, pasta, recurso, arquivo in roteiro.PEDIDOS:
        captura._plano_stj_integras(roteiro.consulta(recurso, arquivo))
        assert pasta.startswith("stj_integras/") and chave.startswith("stj_integras_")


# ---- recaptura: o que já existe no repositório é conferido ANTES de qualquer pedido ----------------------------------
def _fixtures_falso(mod, monkeypatch, tmp_path, chaves=(), arquivos=()):
    fx = tmp_path / "fx"
    (fx / "stj_integras" / "2023-s1").mkdir(parents=True)
    (fx / "FIXTURES.json").write_text(json.dumps({c: {} for c in chaves}), encoding="utf-8")
    for nome in arquivos:
        (fx / "stj_integras" / "2023-s1" / nome).write_bytes(b"x")
    monkeypatch.setattr(mod, "FIXTURES", fx)
    return fx


@pytest.mark.repositorio
@pytest.mark.parametrize("chaves, arquivos, esperado", [
    (["c_b"], [], "entrada 'c_b'"),
    (["c_a__captura"], [], "entrada 'c_a__captura'"),
    ([], ["c_b.json"], "arquivo tests/fixtures/stj_integras/2023-s1/c_b.json"),
    ([], ["c_a.captura.json"], "c_a.captura.json"),
])
def test_executar_recusa_antes_de_qualquer_pedido_se_a_chave_ou_o_arquivo_ja_existe(
        roteiro, monkeypatch, tmp_path, capsys, chaves, arquivos, esperado):
    _preencher(roteiro, monkeypatch)
    _fixtures_falso(roteiro, monkeypatch, tmp_path, chaves, arquivos)
    assert roteiro.main(["--executar"]) == 2
    err = capsys.readouterr().err
    assert roteiro.chamadas == [] and roteiro.esperas == []  # zero pedidos
    assert "nenhum pedido foi feito" in err and esperado in err and "--saida DIR" in err
    assert "OUTRA chave" in err and "remova" not in err and "apague" not in err  # nunca orienta a apagar as fixtures sintéticas


@pytest.mark.repositorio
@pytest.mark.parametrize("arquivo", ["c_a_backup.zip", "c_a_textos.zip", "c_a2.json"])
def test_arquivo_de_outra_fixture_com_o_mesmo_prefixo_nao_impede_a_chave_livre(roteiro, monkeypatch, tmp_path, arquivo):
    _preencher(roteiro, monkeypatch)
    _fixtures_falso(roteiro, monkeypatch, tmp_path, arquivos=[arquivo])
    assert roteiro.conflitos([("c_a", "stj_integras/2023-s1", REC, "metadados20230518.json")]) == []
    assert roteiro.main(["--executar", "--chave", "c_a"]) == 0 and len(roteiro.chamadas) == 1


@pytest.mark.repositorio
@pytest.mark.parametrize("arquivo", ["C_A.json", "c_a.CAPTURA.json", "C_a.ZIP"])
def test_conflito_do_roteiro_nao_distingue_maiusculas(roteiro, monkeypatch, tmp_path, arquivo):
    _preencher(roteiro, monkeypatch)
    _fixtures_falso(roteiro, monkeypatch, tmp_path, arquivos=[arquivo])
    achados = roteiro.conflitos([("c_a", "stj_integras/2023-s1", REC, "metadados20230518.json")])
    assert len(achados) == 1 and arquivo in achados[0]


@pytest.mark.repositorio
def test_executar_recusa_antes_de_qualquer_pedido_pasta_com_componente_que_e_arquivo(roteiro, monkeypatch, tmp_path, capsys):
    _preencher(roteiro, monkeypatch)
    fx = _fixtures_falso(roteiro, monkeypatch, tmp_path)
    (fx / "stj_integras" / "2024-s2").write_bytes(b"arquivo comum")  # a pasta do 3º pedido
    assert roteiro.main(["--executar"]) == 2
    assert roteiro.chamadas == [] and "diretório" in capsys.readouterr().err  # zero pedidos, nem os dois primeiros


@pytest.mark.repositorio
def test_executar_com_chave_so_confere_a_chave_pedida(roteiro, monkeypatch, tmp_path):
    _preencher(roteiro, monkeypatch)
    _fixtures_falso(roteiro, monkeypatch, tmp_path, chaves=["c_a"])
    assert roteiro.main(["--executar", "--chave", "c_b"]) == 0 and len(roteiro.chamadas) == 1


@pytest.mark.repositorio
def test_recaptura_com_saida_baixa_como_sonda_fora_do_repositorio_sem_conferir_o_manifesto(roteiro, monkeypatch, tmp_path):
    _preencher(roteiro, monkeypatch)
    _fixtures_falso(roteiro, monkeypatch, tmp_path, chaves=["c_a", "c_b", "c_c"], arquivos=["c_a.json"])
    saida = tmp_path / "originais"
    assert roteiro.main(["--executar", "--saida", str(saida)]) == 0
    assert len(roteiro.chamadas) == 3 and roteiro.esperas == []
    for cmd in roteiro.chamadas:
        assert "--sonda" in cmd and cmd[cmd.index("--saida") + 1] == str(saida) and "--pasta" not in cmd
        captura._plano_stj_integras(json.loads(cmd[cmd.index("--consulta") + 1]))


@pytest.mark.repositorio
def test_recaptura_com_saida_dentro_do_repositorio_e_recusada(roteiro, monkeypatch):
    _preencher(roteiro, monkeypatch)
    with pytest.raises(SystemExit):
        roteiro.main(["--executar", "--saida", str(roteiro.RAIZ / "tests" / "x")])
    with pytest.raises(SystemExit):
        roteiro.main(["--saida", "/tmp/x"])
    assert roteiro.chamadas == []


# ---- scripts/capturar_fixture.py: pasta inválida e chave existente falham antes da rede ---------------------------------
def _script_fixture(monkeypatch, fx):
    caminho = Path(__file__).resolve().parents[1] / "scripts" / "capturar_fixture.py"
    spec = importlib.util.spec_from_file_location("capturar_fixture_teste", caminho)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "FIXTURES", fx)
    return mod


def _args(chave, pasta):
    return ["--conector", "stj", "--chave", chave, "--pasta", pasta, "--user-agent", "identificado",
            "--consulta", json.dumps(_rec(), separators=(",", ":"))]


@pytest.mark.repositorio
@pytest.mark.parametrize("arquivo_em", ["stj_integras", "stj_integras/2025-s1"])
def test_pasta_com_componente_que_e_arquivo_comum_e_recusada_antes_de_esperar_e_de_pedir(
        envios, monkeypatch, tmp_path, capsys, arquivo_em):
    fx = _fx(tmp_path)
    alvo = fx / arquivo_em
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_bytes(b"arquivo comum")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2025-s1")) == 2
    assert envios == [] and envios.eventos == [] and "diretório" in capsys.readouterr().err
    assert alvo.read_bytes() == b"arquivo comum"


def test_validar_pasta_confere_que_cada_componente_existente_e_diretorio(tmp_path):
    fx = _fx(tmp_path)
    (fx / "stj_integras").mkdir()
    (fx / "stj_integras" / "2025-s1").write_bytes(b"x")
    with pytest.raises(ValueError, match="diretório"):
        captura.validar_pasta("stj_integras/2025-s1", fx)
    captura.validar_pasta("stj_integras/2025-s2", fx)  # componente inexistente: criado depois, vale
    (fx / "stj_integras" / "2025-s3").mkdir()
    captura.validar_pasta("stj_integras/2025-s3", fx)  # existente e diretório: vale


@pytest.mark.repositorio
@pytest.mark.parametrize("pasta", ["", "stj_integras/2023-s1"])
def test_pasta_com_sonda_e_erro_de_argumento_mesmo_vazia_e_nao_pede_nada(envios, monkeypatch, tmp_path, capsys, pasta):
    mod = _script_fixture(monkeypatch, _fx(tmp_path))
    with pytest.raises(SystemExit) as exc:
        mod.main(["--conector", "stj", "--sonda", "--saida", str(tmp_path / "s"), "--chave", "r", "--pasta", pasta,
                  "--url", f"https://{HOST}/robots.txt"])
    assert exc.value.code == 2 and "--pasta só vale sem --sonda" in capsys.readouterr().err
    assert envios == [] and envios.eventos == []


@pytest.mark.repositorio
@pytest.mark.parametrize("pasta", ["../x", "/abs", "A", "a/b/c", "", "a b"])
def test_pasta_invalida_e_recusada_antes_de_qualquer_pedido(envios, monkeypatch, tmp_path, capsys, pasta):
    mod = _script_fixture(monkeypatch, _fx(tmp_path))
    assert mod.main(_args("stj_novo", pasta)) == 2
    assert envios == [] and "pasta inválida" in capsys.readouterr().err  # transporte falso: zero pedidos


@pytest.mark.repositorio
def test_pasta_que_e_atalho_para_fora_e_recusada_antes_de_qualquer_pedido(envios, monkeypatch, tmp_path, capsys):
    fx = _fx(tmp_path)
    fora = tmp_path / "EXTERNO"
    fora.mkdir()
    (fx / "stj_integras").mkdir()
    _atalho(fx / "stj_integras" / "2023-s1", fora)
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_novo", "stj_integras/2023-s1")) == 2
    assert envios == [] and list(fora.iterdir()) == [] and "pasta" in capsys.readouterr().err  # zero pedidos, nada gravado


@pytest.mark.repositorio
def test_chave_ja_no_manifesto_e_recusada_antes_de_qualquer_pedido(envios, monkeypatch, tmp_path, capsys):
    fx = _fx(tmp_path)
    (fx / "FIXTURES.json").write_text(json.dumps({"stj_velha": {}}), encoding="utf-8")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_velha", "stj_integras/2023-s1")) == 2
    assert envios == [] and "chave já existe" in capsys.readouterr().err


@pytest.mark.repositorio
def test_pasta_valida_e_chave_nova_fazem_o_pedido(envios, monkeypatch, tmp_path):
    mod = _script_fixture(monkeypatch, _fx(tmp_path))
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 0
    assert len(envios) == 1


@pytest.mark.repositorio
def test_diario_pendente_invalido_e_recusado_antes_de_esperar_e_de_pedir(envios, monkeypatch, tmp_path, capsys):
    fx = _fx(tmp_path)
    fora = tmp_path / "EXTERNO"
    fora.mkdir()
    _publicacao_interrompida(fx, fora, rel="stj_integras/2022-s2")
    (fx / "stj_integras").mkdir(exist_ok=True)
    _atalho(fx / "stj_integras" / "2022-s2", fora)  # a pasta do diário virou atalho; a --pasta desta captura é outra
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 2
    assert envios == [] and envios.eventos == [] and "pasta" in capsys.readouterr().err
    assert (fx / "FIXTURES.json.pendente").exists()


@pytest.mark.repositorio
@pytest.mark.parametrize("diario", [
    "{}", "[]", "nao e json", '{"chave": "k"}', '{"chave": "k", "pares": 3}', '{"chave": "k", "pares": [["so_um"]]}',
    '{"chave": "k", "pares": [[1, 2]]}', '{"pares": []}', '{"chave": "k", "pares": []}',
    '{"chave": "k", "pares": [["a/x.tmp", "a/x.json"]]}',
    '{"chave": "k", "pares": [["a/x.tmp", "a/x.json"], ["a/y.tmp"]]}',
    '{"chave": "k", "pares": [["a/x.tmp", "a/x.json"], ["a/y.tmp", 7]]}',
], ids=["vazio", "lista", "nao_json", "sem_pares", "pares_numero", "par_curto", "par_nao_texto", "sem_chave",
        "pares_vazio", "um_par_so", "dois_pares_um_curto", "dois_pares_um_nao_texto"])  # o publicador grava sempre DOIS pares (corpo e recibo)
def test_diario_pendente_malformado_da_erro_claro_sem_pedido_e_sem_traceback(envios, monkeypatch, tmp_path, capsys, diario):
    fx = _fx(tmp_path)
    (fx / "FIXTURES.json.pendente").write_text(diario, encoding="utf-8")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 2
    err = capsys.readouterr().err
    assert envios == [] and envios.eventos == [] and "diário pendente" in err and "Traceback" not in err


@pytest.mark.repositorio
@pytest.mark.parametrize("pares", [
    [["a/k.json.0123456789ab.tmp", "a/k.json"], ["a/k.zip.0123456789ab.tmp", "a/k.zip"]],  # dois corpos, nenhum recibo
    [["a/k.captura.json.0123456789ab.tmp", "a/k.captura.json"], ["a/k.captura.json.abcdef012345.tmp", "a/k.captura.json"]],
    [["a/k.captura.json.0123456789ab.tmp", "a/k.captura.json"], ["a/k.json.0123456789ab.tmp", "a/k.json"]],  # ordem trocada
    [["a/k.json.0123456789ab.tmp", "a/k.json"], ["a/outra.captura.json.0123456789ab.tmp", "a/outra.captura.json"]],  # recibo de outra chave
], ids=["dois_corpos", "dois_recibos", "ordem_trocada", "recibo_de_outra_chave"])
def test_diario_pendente_exige_um_par_de_corpo_e_um_de_recibo(envios, monkeypatch, tmp_path, capsys, pares):
    fx = _fx(tmp_path)
    (fx / "FIXTURES.json.pendente").write_text(json.dumps({"chave": "k", "pares": pares}), encoding="utf-8")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 2
    err = capsys.readouterr().err
    assert envios == [] and envios.eventos == [] and "diário pendente" in err and "Traceback" not in err


@pytest.mark.parametrize("uuid", [
    "A927747A-2FC9-46F7-BE25-C3F12E7D560C", CONJ + "\n", CONJ[:-1], CONJ + "0", "{" + CONJ + "}",
    CONJ.replace("-", ""), CONJ[:-1] + "g", "../" + CONJ[3:], "",
    "-" * 36, "a" * 36, "a927747a2-fc9-46f7-be25-c3f12e7d560c", "a927747a-2fc9-46f7-be25-c3f12e7d560-",  # 36 caracteres, fora de 8-4-4-4-12
])
def test_uuid_frouxo_no_plano_e_recusado_para_conjunto_e_recurso(envios, tmp_path, uuid):
    with pytest.raises(ValueError, match="UUID"):
        _capturar(tmp_path, _rec(conjunto=uuid))
    with pytest.raises(ValueError, match="UUID"):
        _capturar(tmp_path, _rec(recurso=uuid))
    assert envios == []


@pytest.mark.repositorio
def test_chave_so_com_o_registro_no_manifesto_tambem_e_recusada_antes_de_qualquer_pedido(envios, monkeypatch, tmp_path, capsys):
    fx = _fx(tmp_path)
    (fx / "FIXTURES.json").write_text(json.dumps({"stj_velha__captura": {}}), encoding="utf-8")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_velha", "stj_integras/2023-s1")) == 2
    assert envios == [] and "chave já existe" in capsys.readouterr().err


@pytest.mark.repositorio
def test_temporario_orfao_do_publicador_nao_impede_repetir_a_chave_e_e_limpo(envios, monkeypatch, tmp_path):
    # queda ANTES do diário: sobra `k.json.<12 hex>.tmp`, sem diário e com o manifesto intacto (a base alcançava a limpeza)
    fx = _fx(tmp_path)
    pasta = fx / "stj_integras" / "2023-s1"
    pasta.mkdir(parents=True)
    orfao = pasta / "stj_nova.json.0123456789ab.tmp"
    orfao.write_bytes(b"resto da queda")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 0
    assert len(envios) == 1 and not orfao.exists()
    assert (pasta / "stj_nova.json").is_file() and (pasta / "stj_nova.captura.json").is_file()
    assert "stj_nova" in json.loads((fx / "FIXTURES.json").read_text(encoding="utf-8"))


@pytest.mark.repositorio
@pytest.mark.parametrize("arquivo", ["stj_orfa.json", "stj_orfa.captura.json", "stj_orfa.zip", "STJ_ORFA.ZIP"])
def test_arquivo_de_destino_orfao_e_recusado_antes_de_qualquer_pedido(envios, monkeypatch, tmp_path, capsys, arquivo):
    fx = _fx(tmp_path)
    (fx / "stj_integras" / "2023-s1").mkdir(parents=True)
    (fx / "stj_integras" / "2023-s1" / arquivo).write_bytes(b"x")
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_orfa", "stj_integras/2023-s1")) == 2
    assert envios == [] and "arquivo de destino já existe" in capsys.readouterr().err


# ---- sem manifesto (sonda, --saida): falha ao gravar o recibo não deixa o corpo órfão -------------------------------------
def test_falha_ao_gravar_o_recibo_remove_o_corpo_recem_gravado_e_a_repeticao_conclui(envios, monkeypatch, tmp_path):
    import errno
    real = captura._atomico

    def falha_no_recibo(path, data, *, exclusivo=False):
        if path.name.endswith(".captura.json"):
            raise OSError(errno.ENOSPC, "sem espaço")
        return real(path, data, exclusivo=exclusivo)

    monkeypatch.setattr(captura, "_atomico", falha_no_recibo)
    with pytest.raises(OSError) as exc:
        _capturar(tmp_path, _rec("20230518.zip"), chave="stj_k")
    assert exc.value.errno == errno.ENOSPC  # o erro original, não outro
    assert sorted((tmp_path / "d").iterdir()) == []  # nenhum corpo, recibo ou temporário
    monkeypatch.setattr(captura, "_atomico", real)
    reg = _capturar(tmp_path, _rec("20230518.zip"), chave="stj_k")  # a repetição da mesma chave conclui
    assert reg.arquivo == "stj_k.zip"
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["stj_k.captura.json", "stj_k.zip"]


def _sem_link_e_sem_espaco_no_definitivo(monkeypatch, alvo_sufixo, onde="write"):
    """Volume sem link físico; a escrita no definitivo `*alvo_sufixo`, criado com abertura exclusiva, falha com ENOSPC: no `write` ou,
    com `onde="close"`, só ao fechar (os bytes ficaram no buffer)."""
    import builtins
    import errno

    def sem_link(*_a, **_k):
        raise OSError(errno.EPERM, "sem link físico")

    abrir = builtins.open

    class Cheio:
        def __init__(self, f):
            self._f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._f.close()
            if onde == "close" and a[0] is None:
                raise OSError(errno.ENOSPC, "sem espaço ao fechar")
            return False

        def close(self):
            self._f.close()

        def write(self, dados):
            if onde == "close":
                return self._f.write(dados)
            raise OSError(errno.ENOSPC, "sem espaço")

    def open_falho(arquivo, modo="r", *a, **k):
        f = abrir(arquivo, modo, *a, **k)
        return Cheio(f) if modo == "xb" and str(arquivo).endswith(alvo_sufixo) else f

    monkeypatch.setattr(captura.os, "link", sem_link)
    monkeypatch.setattr(builtins, "open", open_falho)
    return lambda: monkeypatch.setattr(builtins, "open", abrir)


@pytest.mark.parametrize("onde", ["write", "close"])
@pytest.mark.parametrize("sufixo", [".zip", ".captura.json"])
def test_falha_ao_copiar_para_o_definitivo_sem_link_fisico_nao_deixa_arquivo_parcial(envios, monkeypatch, tmp_path, sufixo, onde):
    import errno
    restaurar = _sem_link_e_sem_espaco_no_definitivo(monkeypatch, sufixo, onde)
    with pytest.raises(OSError) as exc:
        _capturar(tmp_path, _rec("20230518.zip"), chave="stj_k")
    assert exc.value.errno == errno.ENOSPC
    assert sorted((tmp_path / "d").iterdir()) == []  # nem corpo, nem recibo, nem temporário
    restaurar()
    reg = _capturar(tmp_path, _rec("20230518.zip"), chave="stj_k")  # a repetição da mesma chave conclui
    assert reg.arquivo == "stj_k.zip"
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["stj_k.captura.json", "stj_k.zip"]


def test_atomico_exclusivo_nunca_remove_arquivo_que_ja_existia(monkeypatch, tmp_path):
    _sem_link_e_sem_espaco_no_definitivo(monkeypatch, ".zip")
    alvo = tmp_path / "k.zip"
    alvo.write_bytes(b"do operador")
    with pytest.raises(FileExistsError):
        captura._atomico(alvo, b"novo", exclusivo=True)
    assert alvo.read_bytes() == b"do operador"


# ---- a lista fechada vale igual no roteiro com `--saida` e para diretório no caminho exato previsto -----------------------
@pytest.mark.repositorio
def test_executar_com_saida_confere_os_conflitos_de_todos_os_pedidos_antes_do_primeiro(roteiro, monkeypatch, tmp_path, capsys):
    _preencher(roteiro, monkeypatch)
    saida = tmp_path / "originais"
    saida.mkdir()
    (saida / "c_c.json").write_bytes(b"x")  # só o ÚLTIMO pedido tem o destino ocupado
    assert roteiro.main(["--executar", "--saida", str(saida)]) == 2
    assert roteiro.chamadas == [] and roteiro.esperas == []  # zero pedidos, nem os dois primeiros
    err = capsys.readouterr().err
    assert "nenhum pedido foi feito" in err and "c_c.json" in err


@pytest.mark.repositorio
@pytest.mark.parametrize("nome", ["c_a.json", "c_a.captura.json"])
def test_executar_com_saida_recusa_diretorio_no_caminho_previsto_antes_de_qualquer_pedido(roteiro, monkeypatch, tmp_path, nome):
    _preencher(roteiro, monkeypatch)
    saida = tmp_path / "originais"
    (saida / nome).mkdir(parents=True)
    assert roteiro.main(["--executar", "--saida", str(saida)]) == 2
    assert roteiro.chamadas == [] and roteiro.esperas == []


@pytest.mark.repositorio
@pytest.mark.parametrize("nome", ["c_a.json", "c_a.captura.json"])
def test_executar_no_repositorio_recusa_diretorio_no_caminho_previsto_antes_de_qualquer_pedido(roteiro, monkeypatch, tmp_path, nome):
    _preencher(roteiro, monkeypatch)
    fx = _fixtures_falso(roteiro, monkeypatch, tmp_path)
    (fx / "stj_integras" / "2023-s1" / nome).mkdir()
    assert roteiro.main(["--executar"]) == 2
    assert roteiro.chamadas == [] and roteiro.esperas == []


@pytest.mark.repositorio
@pytest.mark.parametrize("nome", ["stj_nova.json", "stj_nova.captura.json"])
def test_diretorio_no_caminho_previsto_do_corpo_ou_do_recibo_e_recusado_na_cli_antes_de_esperar_e_de_pedir(
        envios, monkeypatch, tmp_path, capsys, nome):
    fx = _fx(tmp_path)
    pasta = fx / "stj_integras" / "2023-s1"
    (pasta / nome).mkdir(parents=True)
    mod = _script_fixture(monkeypatch, fx)
    assert mod.main(_args("stj_nova", "stj_integras/2023-s1")) == 2
    assert envios == [] and envios.eventos == [] and "já existe" in capsys.readouterr().err
    assert (pasta / nome).is_dir() and sorted(p.name for p in pasta.iterdir()) == [nome]


def test_url_com_host_em_maiusculas_e_porta_443_passa_pelo_portao_na_captura_por_url(envios, tmp_path):
    reg = captura.capturar("stj", url=f"https://{HOST.upper()}:443/dataset/x", destino=tmp_path / "u", sonda=True, chave="u")
    assert not reg.unavailable and envios[-1]["url"] == f"https://{HOST}/dataset/x"


def test_teto_esgotado_recusa_sob_a_trava_antes_de_esperar_o_intervalo(envios, tmp_path):
    from freoa_verifica.connectors.base import Unavailable
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/dataset/a")  # deixa a marca: o próximo pedido esperaria 10 s
    _gravar_gasto(tmp_path, "2026-12-10", 100)
    envios.relogio.dormidos.clear()
    n = len(envios)
    with pytest.raises(Unavailable) as exc:
        p.obter(f"https://{HOST}/dataset/b")
    assert exc.value.reason == "teto_diario" and envios.relogio.dormidos == [] and len(envios) == n


def test_capturas_que_nao_sao_stj_datam_o_recibo_como_antes(envios, monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setattr(httputil, "transport_fetch", lambda url, **kw: chamadas.append(url) or _resp(url, b"[]"))
    marcas = []
    plano = {"etapas": [{"url": "https://x.example/a", "metodo": "GET", "body": None, "headers": {}}],
             "hosts": frozenset({"x.example"}), "path_prefixes": {"x.example": ("/a",)},
             "mimes": frozenset({"application/json"}), "user_agent": "identified", "timeout": 7.0, "max_bytes": 123}
    captura._buscar(plano, "identificado", lambda *a: marcas.append(1))
    assert marcas == [1] and chamadas == ["https://x.example/a"]  # `ao_pedir` chamado antes do pedido (a mesma etapa 0)


def test_normas_chama_ao_pedir_antes_do_pedido(envios, monkeypatch):
    from freoa_verifica.connectors import normas_leg
    ordem = []

    class Falso:
        def __init__(self, *a, **k):
            pass

        def obter(self, url):
            ordem.append("obter")
            return _resp(url)
    monkeypatch.setattr(normas_leg, "NormasPortao", Falso)
    captura._buscar({"normas_leg": True, "etapas": [{"url": "https://x.example/a"}], "hosts": frozenset({"x.example"}),
                     "path_prefixes": {}, "mimes": frozenset(), "user_agent": "identified"}, "identificado",
                    lambda *a: ordem.append("ao_pedir"))
    assert ordem == ["ao_pedir", "obter"]


def test_a_marca_de_outro_boot_nao_vira_espera_gigante_com_pedido_em_curso(envios, tmp_path):
    from datetime import timedelta
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    est = p.estado
    est.marcar_em_curso(HOST, envios.relogio.t - timedelta(days=1), 100000.0, 60.0)  # monotônico de antes do reinício
    envios.relogio.m = 60.0  # a máquina reiniciou: o monotônico recomeçou
    envios.relogio.dormidos.clear()
    p.obter(f"https://{HOST}/dataset/z")
    assert envios.relogio.dormidos == [pytest.approx(70.0)]  # no máximo intervalo + tempo-limite


def test_caminho_em_maiusculas_tem_a_mesma_decisao_no_planejamento_e_no_portao(envios, tmp_path):
    reg = captura.capturar("stj", url=f"https://{HOST}/DATASET/x", destino=tmp_path / "u", sonda=True, chave="up")
    assert not reg.unavailable and envios[-1]["url"] == f"https://{HOST}/DATASET/x"


@pytest.mark.parametrize("conteudo", ['{"dia": "2026-12-10", "usados": 8000, "usados": 0}',
                                      '{"dia": "2026-12-10", "dia": "2026-12-09", "usados": 1}'])
def test_contador_com_chave_duplicada_recusa(envios, tmp_path, conteudo):
    pasta = tmp_path / "home" / "stj_integras"
    pasta.mkdir(parents=True)
    (pasta / "orcamento-diario.json").write_text(conteudo, encoding="utf-8")
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "persistencia_local_falhou" and envios.eventos == []


def test_marca_de_ritmo_com_chave_duplicada_recusa(envios, tmp_path):
    pasta = tmp_path / "home" / "stj_integras"
    pasta.mkdir(parents=True)
    (pasta / f"ritmo-{HOST}.json").write_text(
        '{"inicio": "2026-12-10T15:00:00+00:00", "mono": 1.0, "mono": 2.0}', encoding="utf-8")
    reg = _capturar(tmp_path, _rec())
    assert reg.unavailable and reg.motivo == "persistencia_local_falhou" and envios.eventos == []


def test_captura_sob_guarda_de_quem_chamou_usa_guarda_propria_e_cada_envio_ao_transporte_e_um_debito(envios, tmp_path):
    from freoa_verifica.connectors import guarda
    with guarda.da_chamada():  # a guarda do chamador NÃO é usada: duas capturas da mesma URL = dois envios
        captura.capturar("stj", url=f"https://{HOST}/dataset/g", destino=tmp_path / "u", sonda=True, chave="g1")
        captura.capturar("stj", url=f"https://{HOST}/dataset/g", destino=tmp_path / "u", sonda=True, chave="g2")
    assert len(envios) == 2 and len(envios.robots) == 1  # o robots foi guardado no estado local, não na guarda
    assert _gasto(tmp_path) == len(envios) + len(envios.robots)  # débitos == chamadas reais ao transporte


def test_recusa_antes_do_transporte_nao_debita(envios, tmp_path):
    from freoa_verifica.connectors.base import Unavailable
    p = _portao(envios, tmp_path, 100)
    for url in (f"https://{HOST}/api/3/action/package_show", f"https://{HOST}/outro/x", f"http://{HOST}/dataset/a"):
        with pytest.raises(Unavailable):
            p.obter(url)
    assert len(envios) == 0 and len(envios.robots) <= 1
    assert not (tmp_path / "home" / "stj_integras" / "orcamento-diario.json").exists() or _gasto(tmp_path) == len(envios.robots)


def test_prazo_vencido_antes_do_transporte_nao_chama_nem_debita(envios, tmp_path):
    import time
    from freoa_verifica import limites
    from freoa_verifica.connectors.base import Unavailable
    p = _portao(envios, tmp_path, 100)
    token = limites.PRAZO.set(time.monotonic() - 1.0)
    try:
        with pytest.raises(Unavailable, match="orcamento"):
            p.obter(f"https://{HOST}/robots.txt")
    finally:
        limites.PRAZO.reset(token)
    assert len(envios.robots) == 0 and len(envios) == 0
    assert not (tmp_path / "home" / "stj_integras" / "orcamento-diario.json").exists()  # 0 débitos


def test_marca_em_curso_depois_do_debito_cobre_o_transporte_inteiro_sem_o_fim(envios, tmp_path, monkeypatch):
    from datetime import timedelta
    from freoa_verifica.connectors.camara_estado import EstadoIndisponivel
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    real_gastar, real_fetch = p.estado.gastar, httputil.transport_fetch
    saidas, respostas = [], []

    def gastar_lento(*a, **k):  # 5 s para debitar
        envios.relogio.t += timedelta(seconds=5)
        envios.relogio.m += 5
        return real_gastar(*a, **k)

    def transporte_lento(url, **kw):  # 59 s de transporte
        saidas.append(envios.relogio.t)
        r = real_fetch(url, **kw)
        envios.relogio.t += timedelta(seconds=59)
        envios.relogio.m += 59
        respostas.append(envios.relogio.t)
        return r
    monkeypatch.setattr(p.estado, "gastar", gastar_lento)
    monkeypatch.setattr(httputil, "transport_fetch", transporte_lento)

    def sem_fim(*a, **k):
        raise EstadoIndisponivel("disco")
    monkeypatch.setattr(p.estado, "marcar_inicio", sem_fim)
    with pytest.raises(Exception):
        p.obter(f"https://{HOST}/dataset/a")
    q = _portao(envios, tmp_path, 100)
    monkeypatch.setattr(httputil, "transport_fetch", transporte_lento)
    q.obter(f"https://{HOST}/dataset/b")
    assert saidas[1] - respostas[0] >= timedelta(seconds=10)  # o fim conservador cobre os 5 s do débito e os 59 s do transporte


def test_recuo_do_relogio_entre_a_prechecagem_e_o_debito_nao_grava_bloqueio_da_url(envios, tmp_path, monkeypatch):
    from freoa_verifica.connectors.base import Unavailable
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    real = p.estado.checar_teto

    def checar_e_outro_processo_grava_dia_seguinte(dia, teto):
        real(dia, teto)
        _gravar_gasto(tmp_path, "2026-12-11", 0)  # entre a pré-checagem e o débito
    monkeypatch.setattr(p.estado, "checar_teto", checar_e_outro_processo_grava_dia_seguinte)
    with pytest.raises(Unavailable, match="relogio_recuou"):
        p.obter(f"https://{HOST}/dataset/r")
    assert not list((tmp_path / "home" / "stj_integras").glob("bloqueio-*"))  # condição local: nada persistido sobre a URL
    _gravar_gasto(tmp_path, "2026-12-10", 3)  # relógio normalizado
    q = _portao(envios, tmp_path, 100)
    q.obter(f"https://{HOST}/dataset/r")  # outra instância captura normalmente


def test_corrida_pela_ultima_vaga_sai_com_teto_diario_sem_bloqueio(envios, tmp_path, monkeypatch):
    from freoa_verifica.connectors.base import Unavailable
    p = _portao(envios, tmp_path, 100)
    p.obter(f"https://{HOST}/robots.txt")
    real = p.estado.checar_teto

    def checar_e_outro_host_toma_a_ultima_vaga(dia, teto):
        real(dia, teto)
        _gravar_gasto(tmp_path, "2026-12-10", 100)  # entre a pré-checagem e o débito
    monkeypatch.setattr(p.estado, "checar_teto", checar_e_outro_host_toma_a_ultima_vaga)
    n = len(envios)
    with pytest.raises(Unavailable, match="teto_diario"):
        p.obter(f"https://{HOST}/dataset/t")
    assert len(envios) == n and not list((tmp_path / "home" / "stj_integras").glob("bloqueio-*"))
