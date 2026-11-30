"""Eventos sintéticos da 0098; sem navegador, rede ou fixture real."""

import json
import time
from dataclasses import replace

import pytest

from freoa_verifica import transport as t
from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida import automatizada as n
from freoa_verifica.assistida.cdp import AdaptadorCDP, Alvo
from freoa_verifica.identidade_http import (
    USER_AGENT_IDENTIFICADO, user_agent_do_modo,
)
from tests.assistida_0089_util import CanalSintetico, VigiaSintetico, URL, BODY, request
from tests.test_transport_assistida_0089 import eventos, pedido

NATIVO = "Mozilla/5.0 HeadlessChrome/158.0.0.0 Safari/537.36"


def adapter():
    perfil = n.perfil_para(URL)
    s = n.SessaoNavegador(perfil.porta, navegador="Brave 1")
    ad = n.AdaptadorNavegador(perfil, s, CanalSintetico(), VigiaSintetico())
    ad.fase = 3
    ad.ua = user_agent_do_modo("navegador_identificado", ua_nativo=NATIVO)
    ad.alvos["cdp"] = Alvo("aba", "page", "", True, "raiz", URL)
    ad.abrir_navegacao(URL, "cdp")
    return ad


def entregar(ad, *, rid="pedido", **kw):
    p = pedido(url=ad.url_navegacao, chave=ad.pedidos["cdp", rid].chave)
    for e in eventos(p, **{"body": BODY, **kw}):
        dados = e.dados
        if e.metodo == "streamResourceContent":
            cmd = ad.canal.comandos[-1]
            ad.processar({"id": cmd["id"], "result": dados})
            continue
        if e.metodo == "requestWillBeSentExtraInfo":
            dados = {"headers": {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE},
                     "associatedCookies": []}
        ad.processar({"sessionId": "cdp", "method": "Network." + e.metodo,
                      "params": {"requestId": rid, **dados}})


def test_lista_unica_e_identificacao():
    assert n.PREFIXOS == (
        "https://www.planalto.gov.br/ccivil_03/",
        "https://portaldalegislacao-classico.presidencia.gov.br/ccivil_03/",
        "https://portaldalegislacao.presidencia.gov.br/ccivil_03/",
    )
    assert user_agent_do_modo("navegador_identificado", ua_nativo=NATIVO) == NATIVO + " " + USER_AGENT_IDENTIFICADO
    assert "Mozilla" not in USER_AGENT_IDENTIFICADO
    assert "Mozilla" not in user_agent_do_modo("identified")
    with pytest.raises(ValueError):
        user_agent_do_modo("navegador_identificado")


@pytest.mark.parametrize("url", ["https://example.org/ccivil_03/a.htm", URL + "?token=x",
    URL.replace("https:", "http:"), URL.replace("leis/", "../"),
    URL.replace("www.planalto.gov.br", "www.planalto.gov.br.evil"),
    "https://www.planalto.gov.br/assets/busca/", URL.replace("leis/", "%2e%2e/")])
def test_recusa_antes_de_abrir(url, monkeypatch):
    monkeypatch.setattr(a, "navegador_instalado", lambda *_: pytest.fail("abriu navegador"))
    from freoa_verifica.connectors.base import Unavailable
    with pytest.raises(Unavailable, match="URL_NAVEGADOR_RECUSADA"):
        t.capturar_navegador(url)


def test_argumentos_isolados_e_assistida_inalterada(tmp_path):
    exe = tmp_path / "brave.exe"
    args = a.argumentos(exe, tmp_path, "about:blank", automatizado=True)
    assert "--headless=new" in args and "--accept-lang=pt-BR" in args
    assert "--remote-debugging-pipe" in args
    assert not any("AutomationControlled" in x for x in args)
    assert "--headless=new" not in a.argumentos(exe, tmp_path, "about:blank")
    with pytest.raises(a.RecusaSessao):
        a.argumentos(exe, tmp_path, URL, automatizado=True)


def test_matriz_bytes_e_recibo():
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        resp = ad.resultado()
        assert resp.body == BODY
        r = resp.navegador_automatizado
        assert r["procedencia"] == r["modalidade_acesso"] == "navegador_automatizado"
        assert r["user_agent"] == ad.ua and r["documentos"] == 1
        assert r["cabecalhos"] == {"Accept-Language": "pt-BR,pt;q=0.9"}
        assert r["navegador"] == "Brave 1"
    finally:
        ad.descartar()


@pytest.mark.parametrize("kw", [
    {"response": {"fromDiskCache": True}}, {"response": {"fromServiceWorker": True}},
    {"response": {"fromPrefetchCache": True}}, {"status_cru": 304}, {"status": 206},
    {"response": {"remoteIPAddress": "127.0.0.1"}},
    {"body": b"<html><body>captcha g-recaptcha</body></html>"},
])
def test_recusa_prova_e_desafio(kw):
    ad = adapter()
    try:
        request(ad)
        entregar(ad, **kw)
        with pytest.raises(a.RecusaSessao):
            ad.resultado()
    finally:
        ad.descartar()


def test_segundo_documento_mesmo_fora_da_lista_recusa():
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="MULTIPLOS_DOCUMENTOS"):
            request(ad, rid="outro", url="https://example.org/desafio")
    finally:
        ad.descartar()


def test_modos_cdp_separados():
    ad = adapter()
    try:
        ad.comando("Network.setUserAgentOverride", {"userAgent": ad.ua}, sid="cdp")
        ad.comando("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": n.ACCEPT_LANGUAGE}}, sid="cdp")
        with pytest.raises(a.RecusaSessao):
            ad.comando("Network.setUserAgentOverride", {"userAgent": ad.ua, "platform": "x"}, sid="cdp")
        with pytest.raises(a.RecusaSessao):
            ad.comando("Page.navigate", {"url": "https://example.org/"}, sid="cdp")
        base = AdaptadorCDP(ad.perfil, ad.sessao, CanalSintetico(), VigiaSintetico())
        with pytest.raises(a.RecusaSessao):
            base.comando("Page.navigate", {"url": URL}, sid="cdp")
        base.descartar()
    finally:
        ad.descartar()


def test_robots_wildcards_e_404():
    texto = "User-agent: *\nAllow: /\nDisallow: /*.json$\nDisallow: /*.jsonl$\nDisallow: /assets/busca/\n"
    assert n.robots_permite(texto, URL)
    assert not n.robots_permite(texto, URL + ".json")
    assert not n.robots_permite(texto, URL + ".jsonl")
    assert not n.robots_permite(texto, "https://www.planalto.gov.br/assets/busca/a")
    assert not n.robots_permite("User-agent: freoa-verifica\nDisallow: /", URL)


def test_taxa_sem_rajada_por_host():
    agora = [10.0]
    esperas = []
    def dormir(n):
        esperas.append(n)
        agora[0] += n
    taxa = n.TaxaNavegador(relogio=lambda: agora[0], dormir=dormir)
    taxa.aguardar(URL)
    taxa.aguardar(URL)
    taxa.aguardar(URL.replace("www.planalto.gov.br", "portaldalegislacao.presidencia.gov.br"))
    taxa.aguardar(URL)
    assert esperas == [2.0, 2.0]


def test_config_desligada_e_sem_fallback(tmp_path, monkeypatch):
    from freoa_verifica.connectors.planalto import PlanaltoConnector
    from freoa_verifica.connectors.base import Unavailable
    import freoa_verifica.connectors.planalto as p
    con = PlanaltoConnector()
    con.home = tmp_path
    assert n.config_ler(tmp_path) is False
    n.config_gravar(tmp_path, True)
    chamadas = []
    def capturar(url, **kw):
        chamadas.append(url)
        raise Unavailable("RESET_NAVEGADOR")
    monkeypatch.setattr(t, "capturar_navegador", capturar)
    monkeypatch.setattr(p, "connector_fetch", lambda *a, **kw: pytest.fail("fallback HTTP"))
    cand = con.resolve({"tipo": "LEI", "numero": 6404, "ano": 1976})
    with pytest.raises(Unavailable, match="RESET_NAVEGADOR"):
        con.fetch(cand)
    assert len(chamadas) == 1


def test_persistencia_migracao018(tmp_path):
    from freoa_verifica.store.db import connect
    from freoa_verifica.store.repo import save_capture, get_capture
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        resp = ad.resultado()
        with connect(tmp_path / "verifica.sqlite3") as conn:
            conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('planalto','Planalto','planalto','[]')")
            cid = save_capture(conn, resp, "planalto", home=tmp_path)
            cap = get_capture(conn, cid)
            assert cap["modalidade_acesso"] == cap["procedencia"] == "navegador_automatizado"
            assert json.loads(cap["assistida_json"])["user_agent"] == ad.ua
    finally:
        ad.descartar()


def test_ciclo_cdp_prontidao_robots404_e_documento(monkeypatch):
    """Respostas de comandos simuladas, com toda a admissão de bytes real."""
    instante = [time.monotonic() - 10]
    p = n.perfil_para("https://www.planalto.gov.br/robots.txt")
    s = n.SessaoNavegador(p.porta, navegador="brave")
    ad = n.AdaptadorNavegador(p, s, CanalSintetico(), VigiaSintetico(), relogio=lambda: instante[0])
    cursor = [0]
    def passo():
        instante[0] += 0.1
        if cursor[0] >= len(ad.canal.comandos):
            return
        cmd = ad.canal.comandos[cursor[0]]
        cursor[0] += 1
        if cmd["id"] not in ad.pendentes:
            return
        metodo = cmd["method"]
        resultado = {}
        if metodo == "Browser.getVersion":
            resultado = {"product": "HeadlessChrome/158.0.0.0", "userAgent": NATIVO}
        if metodo == "Page.getFrameTree":
            resultado = {"frameTree": {"frame": {"id": "raiz", "url": "about:blank"}}}
        if metodo == "Page.navigate":
            resultado = {"frameId": "raiz"}
        ad.processar({"id": cmd["id"], "result": resultado})
        if metodo == "Target.setAutoAttach":
            info = {"targetId": "aba", "type": "page", "url": "about:blank"}
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
            ad.processar({"method": "Target.attachedToTarget", "params": {"targetInfo": info, "sessionId": "cdp"}})
        if metodo == "Page.navigate":
            url = cmd["params"]["url"]
            rid = "robots" if url.endswith("robots.txt") else "pedido"
            request(ad, url=url, rid=rid)
            if rid == "robots":
                entregar(ad, rid=rid, status=404, body=b"Not Found",
                         headers={"Content-Type": "text/plain; charset=utf-8"})
            else:
                entregar(ad)
            ad.processar({"sessionId": "cdp", "method": "Page.loadEventFired", "params": {}})
    monkeypatch.setattr(ad, "passo", passo)
    monkeypatch.setattr(n, "TAXA", n.TaxaNavegador(relogio=lambda: instante[0], dormir=lambda dt: instante.__setitem__(0, instante[0] + dt)))
    try:
        ad.iniciar()
        robots = ad.navegar("https://www.planalto.gov.br/robots.txt")
        assert robots.status == 404 and robots.body == b"Not Found"
        ad.perfil = n.perfil_para(URL)
        s.perfil = ad.perfil.porta
        documento = ad.navegar(URL)
        assert documento.body == BODY and documento.navegador_automatizado["documentos"] == 1
        assert documento.navegador_automatizado["navegador"] == "HeadlessChrome/158.0.0.0"
        enviados = [c for c in ad.canal.comandos if c["method"] == "Network.setUserAgentOverride"]
        assert all(c["params"] == {"userAgent": NATIVO + " " + USER_AGENT_IDENTIFICADO} for c in enviados)
    finally:
        ad.descartar()


@pytest.mark.parametrize("campo", ["User-Agent", "Accept-Language"])
def test_cabecalhos_enviados_divergentes_recusados(campo):
    ad = adapter()
    try:
        request(ad)
        headers = {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE}
        headers[campo] = "outro"
        with pytest.raises(a.RecusaSessao, match="CABECALHOS_ENVIADOS"):
            ad.processar({"method": "Network.requestWillBeSentExtraInfo", "sessionId": "cdp",
                          "params": {"requestId": "pedido", "headers": headers, "associatedCookies": []}})
    finally:
        ad.descartar()


def test_recebimento_desafio_vira_unavailable_especifico(monkeypatch):
    from freoa_verifica.connectors.base import Unavailable
    def executar(*args, **kw):
        ad = adapter()
        try:
            request(ad)
            entregar(ad, body=b"<html><body>captcha g-recaptcha</body></html>")
            return ad.resultado()
        finally:
            ad.descartar()
    monkeypatch.setattr(n, "executar", executar)
    with pytest.raises(Unavailable) as exc:
        t.capturar_navegador(URL)
    assert exc.value.reason == "DESAFIO_NAVEGADOR"
    assert exc.value.categoria == "ambiental_desafio"


def test_cli_config_e_recusa_json(tmp_path, capsys):
    from freoa_verifica.cli import main
    main(["--home", str(tmp_path), "config"])
    assert json.loads(capsys.readouterr().out) == {"planalto_navegador": False}
    main(["--home", str(tmp_path), "config", "--planalto-navegador", "ligado"])
    assert json.loads(capsys.readouterr().out) == {"planalto_navegador": True}
    with pytest.raises(SystemExit) as exc:
        main(["--home", str(tmp_path), "captura", "--navegador", "https://example.org/x"])
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out) == {"status": "unavailable", "motivo": "URL_NAVEGADOR_RECUSADA"}


@pytest.mark.parametrize("kw", [{"body": b'<html><meta http-equiv="refresh" content="0;url=/x"></html>'}])
def test_pagina_intermediaria_recusada(kw):
    ad = adapter()
    try:
        request(ad)
        entregar(ad, **kw)
        with pytest.raises(a.RecusaSessao, match="PAGINA_INTERMEDIARIA"):
            ad.resultado()
    finally:
        ad.descartar()


def test_npl_fica_fora_do_conector(tmp_path, monkeypatch):
    from freoa_verifica.connectors.planalto import PlanaltoConnector
    from freoa_verifica.connectors.base import Candidate, Unavailable
    n.config_gravar(tmp_path, True)
    con = PlanaltoConnector()
    con.home = tmp_path
    monkeypatch.setattr(t, "capturar_navegador", lambda *a, **kw: pytest.fail("NPL no conector"))
    with pytest.raises(Unavailable, match="NPL_FORA_DO_CONECTOR"):
        con.fetch(Candidate("planalto", "x", "x", URL.replace("www.planalto.gov.br", "portaldalegislacao.presidencia.gov.br")))


def test_snapshot_e_evidencia_preservam_recibo(tmp_path):
    from freoa_verifica.service import Verifica
    from freoa_verifica.store.repo import save_capture
    from freoa_verifica.snapshot import _merge_attach
    from freoa_verifica.store import blobs
    ad = adapter()
    origem, destino = tmp_path / "origem", tmp_path / "destino"
    try:
        request(ad)
        entregar(ad)
        resp = ad.resultado()
        with Verifica(home=origem) as svc:
            svc.conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('planalto','Planalto','planalto','[]')")
            cid = save_capture(svc.conn, resp, "planalto", home=origem)
            evidencia = svc.obter_evidencia(cid)
            assert evidencia["proveniencia"]["modalidade_acesso"] == "navegador_automatizado"
            assert evidencia["proveniencia"]["recibo"]["user_agent"] == ad.ua
        with Verifica(home=destino):
            pass
        assert _merge_attach(destino / "verifica.sqlite3", origem / "verifica.sqlite3") == []
        blobs.put_blob(resp.body, home=destino)
        with Verifica(home=destino) as svc:
            cap = svc.conn.execute("SELECT * FROM capture").fetchone()
            assert cap["procedencia"] == "snapshot"
            assert cap["modalidade_acesso"] == "navegador_automatizado"
            assert json.loads(cap["assistida_json"])["user_agent"] == ad.ua
    finally:
        ad.descartar()


def test_cache_guarda_conserva_identidade_navegador(tmp_path, monkeypatch):
    from freoa_verifica.connectors.planalto import PlanaltoConnector
    from freoa_verifica.connectors.guarda import da_chamada
    n.config_gravar(tmp_path, True)
    con = PlanaltoConnector()
    con.home = tmp_path
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        resp = ad.resultado()
        chamadas = []
        def capturar(*args, **kw):
            chamadas.append(args)
            return resp
        monkeypatch.setattr(t, "capturar_navegador", capturar)
        cand = con.resolve({"tipo": "LEI", "numero": 6404, "ano": 1976})
        cand = replace(cand, url=URL)
        with da_chamada():
            assert con.fetch(cand) is resp
            assert con.fetch(cand) is resp
        assert len(chamadas) == 1
    finally:
        ad.descartar()


def test_reset_e_prerender_recusados():
    ad = adapter()
    try:
        request(ad)
        with pytest.raises(a.RecusaSessao, match="RESET_NAVEGADOR"):
            ad.processar({"method": "Network.loadingFailed", "sessionId": "cdp",
                          "params": {"requestId": "pedido", "errorText": "net::ERR_CONNECTION_RESET"}})
    finally:
        ad.descartar()
    ad = adapter()
    try:
        ad.alvos["cdp"].subtipo = "prerender"
        request(ad)
        with pytest.raises(a.RecusaSessao):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("nativo", [None, "Mozilla/5.0 Chrome/158.0.0.0", NATIVO + "\r\nx: y"])
def test_sem_ua_nativo_headless_recusa(nativo):
    with pytest.raises(ValueError):
        user_agent_do_modo("navegador_identificado", ua_nativo=nativo)


def test_motores_com_politica_recusados_antes_do_perfil(tmp_path, monkeypatch):
    chamados = []
    monkeypatch.setattr(a, "navegador_instalado", lambda _: ("chrome", tmp_path / "chrome.exe"))
    def politica(nome):
        chamados.append(nome)
        raise a.RecusaSessao("EXTENSAO_FORCADA_POLITICA")
    monkeypatch.setattr(a, "conferir_politicas", politica)
    monkeypatch.setattr(a, "preparar_diretorio", lambda *a: pytest.fail("abriu perfil"))
    from freoa_verifica.connectors.base import Unavailable
    with pytest.raises(Unavailable, match="EXTENSAO_FORCADA_POLITICA"):
        t.capturar_navegador(URL, home=tmp_path)
    assert chamados == ["chrome"]
