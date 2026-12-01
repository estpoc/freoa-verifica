"""Eventos simulados da 0098; sem navegador ou rede; a 0099 reutiliza a fixture real da LSA."""

import json
import ast
import base64
import gzip
import hashlib
import time
from types import SimpleNamespace
from dataclasses import replace
from pathlib import Path

import pytest

from freoa_verifica import transport as t
from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida import automatizada as n
from freoa_verifica.assistida.cdp import AdaptadorCDP, Alvo
from freoa_verifica.identidade_http import (
    USER_AGENT_IDENTIFICADO, user_agent_do_modo,
)
from tests.assistida_0089_util import CanalSintetico, VigiaSintetico, URL, BODY, request as request_rede
from tests.test_transport_assistida_0089 import eventos, pedido

NATIVO = "Mozilla/5.0 HeadlessChrome/158.0.0.0 Safari/537.36"


def request(ad, *, rid="pedido", url=URL, tipo="Document", **kw):
    # Gerador ativo: representa a pausa e sua decisão real antes do evento
    # Network. Testes de ausência/ordem usam request_rede explicitamente.
    if tipo == "Document" and url == ad.url_navegacao and not ad.pedido_principal_emitido:
        pausa_pedido(ad, networkId=rid)
    return request_rede(ad, rid=rid, url=url, tipo=tipo, **kw)


def test_0099_porta_navegador_lsa_recibo_derivado_e_proveniencia(tmp_path, monkeypatch):
    from freoa_verifica.connectors.guarda import da_chamada
    from freoa_verifica.service import Verifica
    from freoa_verifica.store import repo
    from freoa_verifica.texto_resposta import ORIGEM_PADRAO_FONTE
    from freoa_verifica.verify import WorkKey

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = (Path(__file__).parent / "fixtures" / "planalto_lei_6404_1976.html").read_bytes()
    ad = adapter()
    try:
        request(ad)
        entregar(ad, body=corpo, headers={"Content-Type": "text/html"})
        resp = ad.resultado()
        assert resp.body == corpo and resp.sha256 == hashlib.sha256(corpo).hexdigest()
        captura = ad.pedidos["cdp", "pedido"].admitida
        assert (captura.codificacao, captura.origem_da_codificacao) == ("cp1252", ORIGEM_PADRAO_FONTE)
        monkeypatch.setattr(t, "capturar_navegador", lambda *args, **kw: resp)
        n.config_gravar(tmp_path, True)
        with Verifica(home=tmp_path) as svc:
            con = svc._get("planalto")
            con.home = tmp_path
            cand = replace(con.resolve({"tipo": "LEI", "numero": 6404, "ano": 1976}), url=URL)
            with da_chamada():
                obtida = con.fetch(cand)
                doc = con.parse(obtida)
            svc.conn.execute("INSERT INTO source(id, authority, profile, hosts_json) "
                             "VALUES ('planalto','Planalto','planalto','[]')")
            repo.save_capture(svc.conn, obtida, "planalto", home=tmp_path)
            svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "lei", "6404", 1976),
                             document=doc, body=obtida.body, content_type=obtida.content_type,
                             url=obtida.final_url, fetched_at=obtida.fetched_at, label="Lei 6.404/1976")
            disp = svc.obter_dispositivo("art. 1º da Lei 6.404/1976")
            assert disp["status"] == "encontrada", disp
            assert disp["proveniencia"]["interpretacao"] == ORIGEM_PADRAO_FONTE
            cap = svc.conn.execute("SELECT * FROM capture WHERE sha256=?", (resp.sha256,)).fetchone()
            assert (cap["content_type"], cap["codificacao"], cap["origem_da_codificacao"]) == (
                "text/html", "cp1252", ORIGEM_PADRAO_FONTE)
            der = svc.conn.execute("SELECT interpretacao_codificacao, interpretacao_origem "
                                   "FROM parsed_document WHERE capture_id=?", (cap["id"],)).fetchone()
            assert tuple(der) == ("cp1252", ORIGEM_PADRAO_FONTE)
            ev = svc.obter_evidencia(cap["id"])
            assert ev["proveniencia"]["interpretacao"] == ORIGEM_PADRAO_FONTE
            assert ev["proveniencia"]["recibo"]["sha256"] == resp.sha256
            ver = svc.verificar_citacao("art. 1º da Lei 6.404/1976", trecho=disp["texto"])
            assert ver["text"]["status"] == "verified", ver
            assert ver["text"]["evidence"][0]["proveniencia"]["interpretacao"] == ORIGEM_PADRAO_FONTE
            assert svc.reprocessar_capturas()["falhas"] == []
            # Mesmo após releitura e reabertura, origem nova e recibo são reproduzidos.
            assert repo.get_capture(svc.conn, cap["id"])["origem_da_codificacao"] == ORIGEM_PADRAO_FONTE
        with Verifica(home=tmp_path) as svc:
            assert svc.obter_dispositivo("art. 1º da Lei 6.404/1976")["proveniencia"]["interpretacao"] == ORIGEM_PADRAO_FONTE
    finally:
        ad.descartar()


def adapter():
    perfil = n.perfil_para(URL)
    s = n.SessaoNavegador(perfil.porta, navegador="Brave 1")
    ad = n.AdaptadorNavegador(perfil, s, CanalSintetico(), VigiaSintetico())
    ad.fase = 3
    ad.ua = user_agent_do_modo("navegador_identificado", ua_nativo=NATIVO)
    ad.alvos["cdp"] = Alvo("aba", "page", "", True, "raiz", URL)
    ad.abrir_navegacao(URL, "cdp")
    return ad


def entregar(ad, *, rid="pedido", fetch_result=None, antes_do_corpo=None, **kw):
    p = pedido(url=ad.url_navegacao, chave=ad.pedidos["cdp", rid].chave)
    evs = eventos(p, **{"body": BODY, **kw})
    extra = next(e.dados for e in evs if e.metodo == "responseReceivedExtraInfo")
    response = next(e.dados["response"] for e in evs if e.metodo == "responseReceived")
    pausa(ad, rid=rid, responseStatusCode=response["status"],
          responseHeaders=[{"name": k, "value": v} for k, v in extra["headers"].items()])
    cmd = ad.canal.comandos[-1]
    if antes_do_corpo:
        antes_do_corpo()
    resultado = fetch_result if fetch_result is not None else {
        "base64Encoded": True, "body": base64.b64encode(kw.get("body", BODY)).decode("ascii")}
    ad.processar({"id": cmd["id"], "result": resultado})
    continuar = ad.canal.comandos[-1]
    ad.processar({"id": continuar["id"], "result": {}})
    for e in evs:
        dados = dict(e.dados)
        if e.metodo == "streamResourceContent":
            continue
        if e.metodo == "dataReceived":
            dados.pop("data", None)
        if e.metodo == "loadingFinished":
            dados["encodedDataLength"] = len(kw.get("body", BODY)) + 256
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
    args = a.argumentos(exe, tmp_path, "about:blank", automatizado=True, url_declarada=URL)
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
        with pytest.raises(a.RecusaSessao):
            entregar(ad, **kw)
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


@pytest.mark.parametrize("preexistente", [False, True])
@pytest.mark.parametrize("principal_sem_pausa", [False, True])
def test_ciclo_cdp_prontidao_robots404_e_documento(monkeypatch, preexistente, principal_sem_pausa):
    """Respostas de comandos simuladas, com toda a admissão de bytes real."""
    instante = [time.monotonic() - 10]
    p = n.perfil_para("https://www.planalto.gov.br/robots.txt")
    s = n.SessaoNavegador(p.porta, navegador="brave")
    ad = n.AdaptadorNavegador(p, s, CanalSintetico(), VigiaSintetico(), relogio=lambda: instante[0])
    ad.vigia.perfil, ad.vigia.navegador = Path("perfil-sintetico"), Path("brave-sintetico")
    inventarios = []
    def componentes(perfil, navegador):
        inventarios.append((perfil, navegador))
        return {"a" * 32}
    monkeypatch.setattr(n, "componentes_admitidos", componentes)
    cursor = [0]
    tardia = []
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
        if metodo == "Target.getTargets":
            resultado = {"targetInfos": [{"targetId": "componente", "type": "service_worker",
                                         "url": "chrome-extension://" + "a" * 32 + "/background.js"}]
                         if preexistente else []}
            if principal_sem_pausa or tardia:
                resultado["targetInfos"].append({"targetId": "aba", "type": "page", "url": "about:blank"})
        if metodo == "Browser.getVersion":
            resultado = {"product": "HeadlessChrome/158.0.0.0", "userAgent": NATIVO}
        if metodo == "Page.getFrameTree":
            resultado = {"frameTree": {"frame": {"id": "raiz", "url": "about:blank"}}}
        if metodo == "Page.navigate":
            resultado = {"frameId": "raiz"}
        if metodo == "Target.setDiscoverTargets" and principal_sem_pausa:
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": {
                "targetId": "aba", "type": "page", "url": "about:blank"}}})
        ad.processar({"id": cmd["id"], "result": resultado})
        if metodo == "Target.getTargets" and ad.autoattach_aguardando_pagina is not None:
            # R14: aba inicial criada depois do primeiro snapshot. O adaptador
            # não envia o autoattach; refaz o snapshot após targetCreated.
            assert not ad.autoattach_enviado
            tardia.append(True)
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": {
                "targetId": "aba", "type": "page", "url": "about:blank"}}})
        if metodo == "Target.setAutoAttach":
            if preexistente:
                ad.processar({"method": "Target.attachedToTarget", "params": {
                    "targetInfo": {"targetId": "componente", "type": "service_worker",
                                   "url": "chrome-extension://" + "a" * 32 + "/background.js"},
                    "sessionId": "componente", "waitingForDebugger": False}})
            info = {"targetId": "aba", "type": "page", "url": "about:blank"}
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
            ad.processar({"method": "Target.attachedToTarget", "params": {
                "targetInfo": info, "sessionId": "cdp", "waitingForDebugger": False}})
        if metodo == "Page.navigate":
            assert not ad.alvos_sem_contencao
            if preexistente:
                assert "componente" in ad.componentes_contidos
                assert not any(c["method"] == "Runtime.runIfWaitingForDebugger"
                               and c.get("sessionId") == "componente" for c in ad.canal.comandos)
            url = cmd["params"]["url"]
            rid = "robots" if url.endswith("robots.txt") else "pedido"
            assert pausa_pedido(ad, networkId=rid)["method"] == "Fetch.continueRequest"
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
        assert robots.status == 404 and robots.body == b""
        ad.perfil = n.perfil_para(URL)
        s.perfil = ad.perfil.porta
        documento = ad.navegar(URL)
        assert len(inventarios) == 2 and ad.componentes_admitidos == {"a" * 32}
        assert documento.body == BODY and documento.navegador_automatizado["documentos"] == 1
        assert documento.navegador_automatizado["navegador"] == "HeadlessChrome/158.0.0.0"
        enviados = [c for c in ad.canal.comandos if c["method"] == "Network.setUserAgentOverride"]
        assert all(c["params"] == {"userAgent": NATIVO + " " + USER_AGENT_IDENTIFICADO} for c in enviados)
        fetches = [c for c in ad.canal.comandos if c["method"] == "Fetch.enable" and c.get("sessionId") == "cdp"]
        assert [c["params"] for c in fetches] == [
            {"patterns": [{"urlPattern": "*", "requestStage": "Request"}], "handleAuthRequests": False},
        ] + [
            {"patterns": [{"urlPattern": "*", "requestStage": "Request"},
                          {"urlPattern": u, "resourceType": "Document", "requestStage": "Response"}],
             "handleAuthRequests": False}
            for u in ("https://www.planalto.gov.br/robots.txt", URL)
        ]
        scripts = [c for c in ad.canal.comandos if c["method"] == "Emulation.setScriptExecutionDisabled"]
        navegacoes = [c for c in ad.canal.comandos if c["method"] == "Page.navigate"]
        assert len(scripts) == len(navegacoes) == 2
        assert all(s["params"] == {"value": True} and s["sessionId"] == p["sessionId"]
                   and s["id"] < p["id"] for s, p in zip(scripts, navegacoes))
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


@pytest.mark.parametrize("comprimido", [False, True])
def test_snapshot_e_evidencia_preservam_recibo(tmp_path, comprimido):
    from freoa_verifica.service import Verifica
    from freoa_verifica.store.repo import save_capture
    from freoa_verifica.snapshot import _merge_attach
    from freoa_verifica.store import blobs
    ad = adapter()
    origem, destino = tmp_path / "origem", tmp_path / "destino"
    try:
        request(ad)
        wire = gzip.compress(BODY, mtime=0) if comprimido else BODY
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if comprimido:
            headers["Content-Encoding"] = "gzip"
        entregar(ad, headers=headers, encoded_length=len(wire))
        resp = ad.resultado()
        compressao = {"content_encoding": "gzip" if comprimido else None, "encoded_data_length": len(wire)}
        with Verifica(home=origem) as svc:
            svc.conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('planalto','Planalto','planalto','[]')")
            cid = save_capture(svc.conn, resp, "planalto", home=origem)
            evidencia = svc.obter_evidencia(cid)
            assert evidencia["proveniencia"]["modalidade_acesso"] == "navegador_automatizado"
            assert evidencia["proveniencia"]["recibo"]["user_agent"] == ad.ua
            assert {k: evidencia["proveniencia"]["recibo"][k] for k in compressao} == compressao
        with Verifica(home=destino):
            pass
        assert _merge_attach(destino / "verifica.sqlite3", origem / "verifica.sqlite3") == []
        blobs.put_blob(resp.body, home=destino)
        with Verifica(home=destino) as svc:
            cap = svc.conn.execute("SELECT * FROM capture").fetchone()
            assert cap["procedencia"] == "snapshot"
            assert cap["modalidade_acesso"] == "navegador_automatizado"
            assert json.loads(cap["assistida_json"])["user_agent"] == ad.ua
            assert {k: json.loads(cap["assistida_json"])[k] for k in compressao} == compressao
            evidencia = svc.obter_evidencia(cap["id"])
            assert {k: evidencia["proveniencia"]["recibo"][k] for k in compressao} == compressao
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


def pausa(ad, *, rid="pedido", **kw):
    dados = {"requestId": "fetch-" + rid, "networkId": rid, "frameId": "raiz",
             "resourceType": "Document", "request": {"url": ad.url_navegacao, "method": "GET"},
             "responseStatusCode": 200,
             "responseHeaders": [{"name": "Content-Type", "value": "text/html; charset=windows-1252"}]}
    dados.update(kw)
    ad.processar({"sessionId": "cdp", "method": "Fetch.requestPaused", "params": dados})


def pausa_pedido(ad, *, rid="fetch-principal", **kw):
    """Request sintético: só continueRequest representa emissão de rede."""
    dados = {"requestId": rid, "networkId": "pedido" if rid == "fetch-principal" else "rede-" + rid, "frameId": "raiz",
             "resourceType": "Document", "request": {"url": ad.url_navegacao, "method": "GET"}}
    dados.update(kw)
    ad.processar({"sessionId": "cdp", "method": "Fetch.requestPaused", "params": dados})
    cmd = ad.canal.comandos[-1]
    ad.processar({"id": cmd["id"], "result": {}})
    return cmd


@pytest.mark.parametrize("tipo", ["service_worker", "worker", "shared_worker", "iframe"])
@pytest.mark.parametrize("fetch_suportado", [False, True])
def test_r7_alvos_secundarios_contidos_sem_retomada(tipo, fetch_suportado):
    ad = adapter()
    try:
        pausa_pedido(ad)
        info = {"targetId": "novo", "type": tipo, "url": URL}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "secundario", "targetInfo": info, "waitingForDebugger": True}})
        habilitar = ad.canal.comandos[-1]
        assert habilitar["method"] == "Fetch.enable"
        assert habilitar["params"] == {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                      "handleAuthRequests": False}
        # Evento sintético injetado inclusive enquanto a habilitação está pendente.
        ad.processar({"sessionId": "secundario", "method": "Fetch.requestPaused", "params": {
            "requestId": "fetch-indice", "networkId": "indice", "resourceType": "Fetch",
            "request": {"url": "https://www.planalto.gov.br/assets/busca/indice.json", "method": "GET"}}})
        bloqueio = ad.canal.comandos[-1]
        assert bloqueio["method"] == "Fetch.failRequest"
        assert bloqueio["params"] == {"requestId": "fetch-indice", "errorReason": "BlockedByClient"}
        ad.processar({"id": bloqueio["id"], "result": {}})
        resposta = {"result": {}} if fetch_suportado else {"error": {"code": -32601, "message": "unsupported"}}
        ad.processar({"id": habilitar["id"], **resposta})
        fechar = ad.canal.comandos[-1]
        assert fechar["method"] == "Target.closeTarget" and fechar["params"] == {"targetId": "novo"}
        ad.processar({"id": fechar["id"], "result": {"success": True}})
        assert not any(c["method"] in {"Runtime.runIfWaitingForDebugger", "Fetch.continueRequest"}
                       and c.get("sessionId") == "secundario" for c in ad.canal.comandos)
        request(ad)
        entregar(ad)
        if not fetch_suportado:
            with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
                ad.resultado()
            return
        recibo = ad.resultado().navegador_automatizado
        assert recibo["alvos_novos"] == {tipo: 1}  # criação e anexação contam uma vez
        motivo = "ALVO_SECUNDARIO_FECHADO" if fetch_suportado else "FETCH_ALVO_INDISPONIVEL"
        assert recibo["contencoes_alvos"] == {motivo: 1}
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", ["Target.targetCreated", "Target.attachedToTarget"])
def test_r7_aba_nova_recusa_mesmo_sem_pedido(evento):
    ad = adapter()
    try:
        pausa_pedido(ad)
        request(ad)
        entregar(ad)
        ad.processar({"method": evento, "params": {"sessionId": "nova", "waitingForDebugger": True,
                     "targetInfo": {"targetId": "nova", "type": "page", "url": "about:blank"}}})
        with pytest.raises(a.RecusaSessao, match="MULTIPLOS_ALVOS_NAVEGADOR"):
            ad.resultado()
        assert not any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", ["webSocketCreated", "webSocketWillSendHandshakeRequest",
                                   "webSocketHandshakeResponseReceived"])
@pytest.mark.parametrize("sid", ["cdp", "secundario"])
def test_r7_websocket_recusa_qualquer_origem_e_sessao(evento, sid):
    ad = adapter()
    try:
        pausa_pedido(ad)
        request(ad)
        entregar(ad)
        motivo = "WEBSOCKET_NAVEGADOR" if sid == "cdp" else "ALVO_SECUNDARIO_SEM_CONTENCAO"
        with pytest.raises(a.RecusaSessao, match=motivo):
            ad.processar({"sessionId": sid, "method": "Network." + evento,
                          "params": {"requestId": "ws", "url": "wss://example.org/", "response": {"status": 101}}})
        with pytest.raises(a.RecusaSessao, match=motivo):
            ad.resultado()
    finally:
        ad.descartar()


def test_r7_replay_sem_pausa_request_recusado():
    ad = adapter()
    try:
        request_rede(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            entregar(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("pausa_antes", [False, True])
def test_r7_pausa_correlacionada_pelo_network_id(pausa_antes):
    ad = adapter()
    try:
        if pausa_antes:
            pausa_pedido(ad)
        request_rede(ad)
        if not pausa_antes:
            pausa_pedido(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


def test_r7_pedido_da_pagina_sem_decisao_recusa():
    ad = adapter()
    try:
        pausa_pedido(ad)
        request(ad)
        request(ad, rid="sem-decisao", tipo="Fetch", url=URL + ".json")
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="PEDIDO_NAVEGADOR_SEM_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("network_id,antes,admitido", [
    (None, True, True), (None, False, False), ("outro", True, False), ("outro", False, False),
])
def test_r7_ordem_ou_network_id_exigem_prova(network_id, antes, admitido):
    ad = adapter()
    try:
        if antes:
            pausa_pedido(ad, networkId=network_id)
        request_rede(ad)
        if not antes:
            pausa_pedido(ad, networkId=network_id)
        if admitido:
            entregar(ad)
            assert ad.resultado().body == BODY
        else:
            with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
                entregar(ad)
            with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
                ad.resultado()
    finally:
        ad.descartar()


def test_r7_pausa_apos_resposta_nao_prova_decisao_previa():
    ad = adapter()
    try:
        request_rede(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            entregar(ad)
        pausa_pedido(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


def test_r7_pausa_request_apos_fetch_response_nao_prova_decisao_previa():
    ad = adapter()
    try:
        request_rede(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            entregar(ad, antes_do_corpo=lambda: pausa_pedido(ad))
        pausa_pedido(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


def test_r7_navegacao_exige_confirmacao_de_scripts_desabilitados():
    ad = adapter()
    try:
        with pytest.raises(a.RecusaSessao, match="SCRIPTS_NAVEGADOR_SEM_PROVA"):
            ad.comando("Page.navigate", {"url": URL}, sid="cdp")
        ad.comando("Emulation.setScriptExecutionDisabled", {"value": True}, sid="cdp")
        cmd = ad.canal.comandos[-1]
        with pytest.raises(a.RecusaSessao, match="SCRIPTS_NAVEGADOR_SEM_PROVA"):
            ad.comando("Page.navigate", {"url": URL}, sid="cdp")
        ad.processar({"id": cmd["id"], "result": {}})
        ad.comando("Page.navigate", {"url": URL}, sid="cdp")
        assert ad.canal.comandos[-1]["method"] == "Page.navigate"
    finally:
        ad.descartar()


@pytest.mark.parametrize("estado", ["criado", "fetch_pendente", "fechamento_pendente", "fechamento_falhou"])
def test_r7_alvo_sem_contencao_confirmada_impede_admissao(estado):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        info = {"targetId": "novo", "type": "worker", "url": URL}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        if estado != "criado":
            ad.processar({"method": "Target.attachedToTarget", "params": {
                "sessionId": "novo", "targetInfo": info, "waitingForDebugger": True}})
        if estado in {"fechamento_pendente", "fechamento_falhou"}:
            ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
        if estado == "fechamento_falhou":
            with pytest.raises(a.RecusaSessao, match="FECHAMENTO_ALVO_NAVEGADOR_FALHOU"):
                ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {"success": False}})
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO|FECHAMENTO_ALVO_NAVEGADOR_FALHOU"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo,params,sid", [
    ("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}], "handleAuthRequests": False}, "novo"),
    ("Fetch.continueRequest", {"requestId": "solto"}, "novo"),
    ("Fetch.failRequest", {"requestId": "solto", "errorReason": "BlockedByClient"}, "novo"),
    ("Runtime.runIfWaitingForDebugger", {}, "novo"),
    ("Target.closeTarget", {"targetId": "novo"}, None),
    ("Emulation.setScriptExecutionDisabled", {"value": False}, "cdp"),
])
def test_r7_comandos_soltos_nao_abrem_contencao(metodo, params, sid):
    ad = adapter()
    try:
        info = {"targetId": "novo", "type": "worker", "url": URL}
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "novo", "targetInfo": info, "waitingForDebugger": True}})
        antes = len(ad.canal.comandos)
        with pytest.raises(a.RecusaSessao):
            ad.comando(metodo, params, sid=sid)
        assert len(ad.canal.comandos) == antes
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["Fetch", "XHR", "Script", "Image", "Stylesheet", "Document", "Other"])
@pytest.mark.parametrize("url", [URL + ".json", URL + ".css", "https://www.planalto.gov.br/assets/busca/indice.json",
    "https://portaldalegislacao.presidencia.gov.br/ccivil_03/a.js", "https://example.org/a.js", URL])
def test_r6_subrecurso_bloqueado_antes_da_emissao(tipo, url):
    ad = adapter()
    try:
        assert {"urlPattern": "*", "requestStage": "Request"} in ad._padrao_fetch()["patterns"]
        assert pausa_pedido(ad)["method"] == "Fetch.continueRequest"
        if url.endswith(".json"):
            assert not n.robots_permite("User-agent: *\nDisallow: /*.json$\nDisallow: /assets/busca/\n", url)
        if tipo != "Document":
            request(ad, rid="rede-subrecurso", url=url, tipo=tipo)
        cmd = pausa_pedido(ad, rid="subrecurso", resourceType=tipo,
                           request={"url": url, "method": "GET"})
        assert cmd["method"] == "Fetch.failRequest"
        assert cmd["params"] == {"requestId": "subrecurso", "errorReason": "BlockedByClient"}
        ad.processar({"sessionId": "cdp", "method": "Network.loadingFailed", "params": {
            "requestId": "rede-subrecurso", "errorText": "net::ERR_BLOCKED_BY_CLIENT", "blockedReason": "inspector"}})
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
        assert [c["params"] for c in ad.canal.comandos if c["method"] == "Fetch.continueRequest"] == [
            {"requestId": "fetch-principal"}]
    finally:
        ad.descartar()


@pytest.mark.parametrize("mudanca", [
    {"resourceType": "XHR"}, {"frameId": "filho"}, {"redirectedRequestId": "anterior"},
    {"request": {"url": URL, "method": "POST"}},
    {"request": {"url": "https://example.org/", "method": "GET"}},
])
def test_r6_so_documento_principal_declarado_pode_ser_emitido(mudanca):
    ad = adapter()
    try:
        assert pausa_pedido(ad, **mudanca)["method"] == "Fetch.failRequest"
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo,params", [
    ("Fetch.continueRequest", {"requestId": "solto"}),
    ("Fetch.continueRequest", {"requestId": "solto", "url": URL}),
    ("Fetch.continueRequest", {"requestId": "solto", "headers": []}),
    ("Fetch.failRequest", {"requestId": "solto", "errorReason": "BlockedByClient"}),
])
def test_r6_comandos_request_exigem_decisao_do_evento_pausado(metodo, params):
    ad = adapter()
    try:
        with pytest.raises(a.RecusaSessao, match="PARAMETROS_FETCH_NAVEGADOR_RECUSADOS"):
            ad.comando(metodo, params, sid="cdp")
        assert ad.canal.comandos == []
    finally:
        ad.descartar()


@pytest.mark.parametrize("desafio", [False, True])
def test_r6_script_waf_bloqueado_sem_mudar_classificacao_do_corpo(desafio):
    from importlib.resources import files
    ad = adapter()
    try:
        ad.comando("Emulation.setScriptExecutionDisabled", {"value": True}, sid="cdp")
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
        assert ad.scripts_desabilitados
        pausa_pedido(ad)
        script = "https://www.planalto.gov.br/TSPD/controle.js"
        request(ad, rid="rede-waf", tipo="Script", url=script)
        cmd = pausa_pedido(ad, rid="waf", resourceType="Script",
                           request={"url": script, "method": "GET"})
        assert cmd["method"] == "Fetch.failRequest"
        ad.processar({"sessionId": "cdp", "method": "Network.loadingFailed", "params": {
            "requestId": "rede-waf", "errorText": "net::ERR_BLOCKED_BY_CLIENT", "blockedReason": "inspector"}})
        cauda = files("freoa_verifica").joinpath("data/planalto_cauda_0089.bin").read_bytes()
        corpo = (b"<html>captcha g-recaptcha</html>" if desafio else BODY) + cauda.replace(b"<TOKEN>", b"A" * 128)
        request(ad)
        if desafio:
            with pytest.raises(a.RecusaSessao, match="DESAFIO_NAVEGADOR"):
                entregar(ad, body=corpo)
                ad.resultado()
        else:
            entregar(ad, body=corpo)
            assert ad.resultado().body == corpo
    finally:
        ad.descartar()


def entregar_traco_r4(ad, *, status, protocolo, campos, corpo, fetch_campos=None,
                     extra_antes=True, response=None):
    """Gerador sintético: ordem e contagens dos traços r3, valores inventados.

    Não importa capturas reais nem valores de cookies do supervisor.
    """
    evs = eventos(pedido(url=ad.url_navegacao), body=corpo, status=status,
                  protocolo=protocolo, response={"headers": campos, **(response or {})})
    extra = next(e.dados for e in evs if e.metodo == "responseReceivedExtraInfo")
    extra["headers"] = campos
    extra["headersText"] = f"{protocolo.upper()} {status} Sintetico\r\n" + "".join(
        f"{nome}: {valor}\r\n" for nome, valores in campos.items() for valor in valores.split("\n")
    ) + "\r\n"
    def rede(e):
        dados = dict(e.dados)
        if e.metodo == "requestWillBeSentExtraInfo":
            dados = {"headers": {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE},
                     "associatedCookies": []}
        if e.metodo == "dataReceived":
            dados.pop("data", None)
        if e.metodo == "loadingFinished":
            dados["encodedDataLength"] = len(corpo) + 256
        ad.processar({"sessionId": "cdp", "method": "Network." + e.metodo,
                      "params": {"requestId": "pedido", **dados}})
    rede(next(e for e in evs if e.metodo == "requestWillBeSentExtraInfo"))
    if extra_antes:
        rede(next(e for e in evs if e.metodo == "responseReceivedExtraInfo"))
    pausa(ad, responseStatusCode=status, responseHeaders=[
        {"name": nome, "value": valor}
        for nome, valores in (campos if fetch_campos is None else fetch_campos).items()
        for valor in valores.split("\n")])
    ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {
        "base64Encoded": True, "body": base64.b64encode(corpo).decode("ascii")}})
    ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
    for e in evs:
        if e.metodo in {"streamResourceContent", "requestWillBeSentExtraInfo"}:
            continue
        if extra_antes and e.metodo == "responseReceivedExtraInfo":
            continue
        rede(e)


@pytest.mark.parametrize("status,corpo", [
    (404, b"\xff\x00<script>corpo descartado, sem interpretacao</script>"), (404, b""), (200, b"Not Found"),
])
def test_r4_planalto_robots_http10_sem_content_type(status, corpo, monkeypatch):
    ad = adapter()
    url = "https://www.planalto.gov.br/robots.txt"
    ad.perfil = n.perfil_para(url)
    ad.sessao.perfil = ad.perfil.porta
    ad.abrir_navegacao(url, "cdp")
    try:
        request(ad, url=url)
        if status == 404:
            from freoa_verifica import texto_resposta
            monkeypatch.setattr(texto_resposta, "interpretar", lambda *a, **kw: pytest.fail("interpretou 404"))
        entregar_traco_r4(ad, status=status, protocolo="http/1.0", corpo=corpo,
                         campos={"connection": "close", "content-length": str(len(corpo)), "server": "sintetico"})
        if status == 200:
            with pytest.raises(a.RecusaSessao, match="CONTENT_TYPE_ASSISTIDO_INVALIDO"):
                ad.resultado()
            assert ad.pedidos["cdp", "pedido"].admitida is None
        else:
            resp = ad.resultado()
            assert resp.status == 404 and resp.body == b"" and resp.size == 0
            assert resp.content_type == resp.mime == ""
            assert resp.sha256 == hashlib.sha256(b"").hexdigest()
            assert resp.navegador_automatizado["corpo_descartado"] is True
            assert ad.pedidos["cdp", "pedido"].porta._blocos == []
    finally:
        ad.descartar()
    assert ad.sessao._memoria == 0


@pytest.mark.parametrize("response,motivo", [
    ({"fromDiskCache": True}, "ORIGEM_ASSISTIDA_SEM_PROVA"),
    ({"securityState": "insecure"}, "TLS_OU_STATUS_ASSISTIDO_INVALIDO"),
    ({"remoteIPAddress": "127.0.0.1"}, "IP_ASSISTIDO_RECUSADO"),
])
def test_r4_robots404_preserva_origem_tls_ip(response, motivo):
    ad = adapter()
    url = "https://www.planalto.gov.br/robots.txt"
    ad.perfil = n.perfil_para(url)
    ad.sessao.perfil = ad.perfil.porta
    ad.abrir_navegacao(url, "cdp")
    try:
        request(ad, url=url)
        entregar_traco_r4(ad, status=404, protocolo="http/1.0", corpo=b"Not Found",
                         campos={"connection": "close", "content-length": "9", "server": "sintetico"}, response=response)
        with pytest.raises(a.RecusaSessao, match=motivo):
            ad.resultado()
        assert ad.pedidos["cdp", "pedido"].admitida is None
    finally:
        ad.descartar()


def test_r4_documento404_sem_content_type_continua_recusado():
    ad = adapter()
    try:
        request(ad)
        entregar_traco_r4(ad, status=404, protocolo="http/1.0", corpo=b"Not Found",
                         campos={"connection": "close", "content-length": "9", "server": "sintetico"})
        with pytest.raises(a.RecusaSessao, match="CONTENT_TYPE_ASSISTIDO_INVALIDO"):
            ad.resultado()
        assert ad.pedidos["cdp", "pedido"].admitida is None
    finally:
        ad.descartar()


@pytest.mark.parametrize("extra_antes", [True, False])
@pytest.mark.parametrize("caso", ["omitidos", "iguais", "cookie2_omitido", "cookie_divergente", "outro_divergente", "cookie2_divergente", "cookie_sem_extra_divergente"])
def test_r4_npl_robots_set_cookie_omitido_fetch(extra_antes, caso, tmp_path):
    ad = adapter()
    url = "https://portaldalegislacao.presidencia.gov.br/robots.txt"
    ad.perfil = n.perfil_para(url)
    ad.sessao.perfil = ad.perfil.porta
    ad.abrir_navegacao(url, "cdp")
    corpo = b"User-agent: *\nAllow: /\n"
    campos = {"connection": "keep-alive", "content-encoding": "gzip", "content-type": "text/plain",
              "date": "Mon, 30 Nov 2026 12:00:00 GMT", "etag": '"sintetico"',
              "last-modified": "Mon, 30 Nov 2026 11:00:00 GMT",
              "set-cookie": "TSa=SEGREDO_A; Path=/\nTSb=SEGREDO_B; Path=/",
              "strict-transport-security": "max-age=31536000", "transfer-encoding": "chunked", "vary": "Accept-Encoding"}
    fetch = {k: v for k, v in campos.items() if k != "set-cookie"}
    if caso == "iguais":
        fetch["Set-Cookie"] = campos["set-cookie"]
    elif caso == "cookie_divergente":
        fetch["Set-Cookie"] = "TSa=OUTRO; Path=/\nTSb=SEGREDO_B; Path=/"
    elif caso == "outro_divergente":
        fetch["etag"] = '"outro"'
    elif caso == "cookie2_divergente":
        campos["set-cookie2"] = "TSa=SEGREDO_C"
        fetch["Set-Cookie2"] = "TSa=OUTRO"
    elif caso == "cookie2_omitido":
        campos["Set-Cookie2"] = "TSa=SEGREDO_C"
    elif caso == "cookie_sem_extra_divergente":
        campos.pop("set-cookie")
        fetch["Set-Cookie"] = "TSa=OUTRO"
    try:
        ad.diagnostico = n.DiagnosticoCDP(tmp_path / "traco.jsonl", ad.sessao)
        request(ad, url=url)
        if caso.endswith("divergente"):
            with pytest.raises(a.RecusaSessao, match="RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE"):
                entregar_traco_r4(ad, status=200, protocolo="http/1.1", campos=campos,
                                 corpo=corpo, fetch_campos=fetch, extra_antes=extra_antes)
            assert ad.pedidos["cdp", "pedido"].admitida is None
        else:
            entregar_traco_r4(ad, status=200, protocolo="http/1.1", campos=campos,
                             corpo=corpo, fetch_campos=fetch, extra_antes=extra_antes)
            resp = ad.resultado()
            assert resp.body == corpo and resp.content_type == "text/plain"
            assert resp.navegador_automatizado["contagens_cookies_extra_info"] == {
                "set-cookie": 2, "set-cookie2": 1 if caso == "cookie2_omitido" else 0}
            assert "SEGREDO" not in json.dumps(resp.navegador_automatizado)
            assert "SEGREDO" not in json.dumps(resp.headers)
            if caso == "omitidos":
                linhas = [json.loads(linha) for linha in (tmp_path / "traco.jsonl").read_text().splitlines()]
                extra = next(linha for linha in linhas if linha["evento"] == "Network.responseReceivedExtraInfo")
                fetch_diag = next(linha for linha in linhas if linha["evento"] == "Fetch.requestPaused"
                                  and "responseHeaders" in linha)
                assert extra["headers"] == extra["headersText"] == extra["headersInterpretados"] == {
                    "connection": 1, "content-encoding": 1, "content-type": 1, "date": 1, "etag": 1,
                    "last-modified": 1, "set-cookie": 2, "strict-transport-security": 1,
                    "transfer-encoding": 1, "vary": 1}
                assert fetch_diag["responseHeaders"] == {k: v for k, v in extra["headers"].items() if k != "set-cookie"}
    finally:
        ad.diagnostico.fechar()
        ad.descartar()
    assert ad.sessao._memoria == 0


@pytest.mark.parametrize("comprimido", [False, True])
@pytest.mark.parametrize("extra_tardio", [False, True])
def test_resposta_curta_fetch_preserva_bytes_antes_do_charset(comprimido, extra_tardio):
    # Servidor/CDP sintéticos: o corpo inteiro já chegou quando o comando é atendido.
    # cp1252 contém bytes que se perderiam numa ida e volta por texto UTF-8.
    enviado = b"<html><body>Art. 1. A\xe7\xe3o \x96 \x80.</body></html>"
    wire = gzip.compress(enviado, mtime=0) if comprimido else enviado
    headers = {"Content-Type": "text/html; charset=windows-1252", "Content-Length": str(len(wire))}
    if comprimido:
        headers["Content-Encoding"] = "gzip"
    ad = adapter()
    try:
        request(ad)
        pausa(ad, responseHeaders=[{"name": k, "value": v} for k, v in headers.items()])
        cmd = next(c for c in ad.canal.comandos if c["method"] == "Fetch.getResponseBody")
        bruto = gzip.decompress(wire) if comprimido else wire
        ad.processar({"id": cmd["id"], "result": {
            "base64Encoded": True, "body": base64.b64encode(bruto).decode("ascii")}})
        continuar = ad.canal.comandos[-1]
        assert continuar["method"] == "Fetch.continueResponse"
        assert continuar["params"] == {"requestId": "fetch-pedido"}
        tardio = None
        for e in eventos(pedido(), body=enviado, headers=headers, encoded_length=len(wire)):
            if e.metodo == "streamResourceContent":
                continue
            dados = dict(e.dados)
            if e.metodo == "dataReceived":
                dados.pop("data")  # Network não foi habilitado para streaming.
            if e.metodo == "loadingFinished":
                dados["encodedDataLength"] = len(wire) + 180
            if e.metodo == "requestWillBeSentExtraInfo":
                dados = {"headers": {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE},
                         "associatedCookies": []}
            obj = {"sessionId": "cdp", "method": "Network." + e.metodo,
                   "params": {"requestId": "pedido", **dados}}
            if extra_tardio and e.metodo == "responseReceivedExtraInfo":
                tardio = obj
            else:
                ad.processar(obj)
        # ACK de continueResponse pode chegar depois do loadingFinished: não admitir antes.
        with pytest.raises(a.RecusaSessao, match="PROVA_NAVEGADOR_INCOMPLETA"):
            ad.resultado()
        ad.processar({"id": continuar["id"], "result": {}})
        if extra_tardio:
            with pytest.raises(a.RecusaSessao, match="PROVA_NAVEGADOR_INCOMPLETA"):
                ad.resultado()
            ad.processar(tardio)
        resp = ad.resultado()
        assert resp.body == enviado
        assert resp.sha256 == hashlib.sha256(enviado).hexdigest()
        assert resp.content_type == "text/html; charset=windows-1252"
        captura = ad.pedidos["cdp", "pedido"].admitida
        assert resp.navegador_automatizado["content_encoding"] == captura.content_encoding
        assert resp.navegador_automatizado["encoded_data_length"] == captura.encoded_data_length == len(wire)
        assert captura.content_encoding == ("gzip" if comprimido else None)
        assert not any(c["method"] == "Network.streamResourceContent" for c in ad.canal.comandos)
    finally:
        ad.descartar()


def test_resposta_curta_passiva_continua_recusando_stream_tardio():
    from tests.assistida_0089_util import adapter as passivo
    from freoa_verifica.assistida.perfis import PERFIS
    s = t.SessaoPortaAssistida(PERFIS["planalto"].porta, navegador="Brave 1")
    ad = passivo(s)
    try:
        request_rede(ad)
        for e in eventos(pedido(), antes_stream=len(BODY), body=BODY):
            if e.metodo == "streamResourceContent":
                continue  # Resposta só chegaria depois de loadingFinished.
            dados = dict(e.dados)
            if e.metodo == "dataReceived":
                dados.pop("data", None)
            if e.metodo == "requestWillBeSentExtraInfo":
                dados = {"headers": {}, "associatedCookies": []}
            ad.processar({"sessionId": "cdp", "method": "Network." + e.metodo,
                          "params": {"requestId": "pedido", **dados}})
        assert ad.pedidos["cdp", "pedido"].admitida is None
        assert ad.motivos_recusas[-1][1] == "STREAMING_ASSISTIDO_TARDIO"
    finally:
        ad.descartar()


@pytest.mark.parametrize("mudanca", [
    {"networkId": "outro"}, {"networkId": None}, {"frameId": "filho"},
    {"resourceType": "XHR"}, {"requestId": ""},
    {"request": {"url": URL + "x", "method": "GET"}},
    {"request": {"url": URL, "method": "POST"}},
    {"responseStatusCode": 302}, {"responseStatusCode": None},
    {"redirectedRequestId": "anterior"}, {"responseErrorReason": "Failed"},
])
def test_pausa_exige_correlacao_documento_principal(mudanca):
    ad = adapter()
    try:
        request(ad)
        with pytest.raises(a.RecusaSessao):
            pausa(ad, **mudanca)
        assert not any(c["method"] == "Fetch.getResponseBody" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("r", [
    {"body": "ação", "base64Encoded": False}, {"body": "YWJj", "base64Encoded": 1},
    {"body": "ação", "base64Encoded": True}, {"base64Encoded": True},
])
def test_fetch_textual_ou_sem_bytes_recusado(r):
    ad = adapter()
    try:
        request(ad)
        pausa(ad)
        cmd = ad.canal.comandos[-1]
        with pytest.raises(a.RecusaSessao, match="CORPO_FETCH_NAVEGADOR_NAO_BINARIO"):
            ad.processar({"id": cmd["id"], "result": r})
        assert not any(c["method"] == "Fetch.continueResponse" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("campo,valor", [
    ("responseCode", 200), ("responsePhrase", "OK"), ("responseHeaders", []),
    ("binaryResponseHeaders", ""), ("body", ""), ("requestId", "outro"),
])
def test_fetch_continue_sem_campos_de_alteracao(campo, valor):
    ad = adapter()
    try:
        request(ad)
        pausa(ad)
        cmd = ad.canal.comandos[-1]
        ad.processar({"id": cmd["id"], "result": {"base64Encoded": True, "body": "YWJj"}})
        with pytest.raises(a.RecusaSessao, match="PARAMETROS_FETCH"):
            ad.comando("Fetch.continueResponse", {"requestId": "fetch-pedido", campo: valor}, sid="cdp")
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo,resultado", [
    ("responseReceived", {"response": {"status": 201}}),
    ("responseReceivedExtraInfo", {"statusCode": 201}),
    ("responseReceivedExtraInfo", {"headers": {"Content-Type": "text/plain"}}),
])
@pytest.mark.parametrize("extra_antes", [False, True])
def test_fetch_confronta_status_e_headers_reais(metodo, resultado, extra_antes):
    ad = adapter()
    try:
        request(ad)
        e = next(e for e in eventos(pedido()) if e.metodo == metodo)
        dados = dict(e.dados)
        if "response" in resultado:
            dados["response"] = {**dados["response"], **resultado["response"]}
        else:
            dados.update(resultado)
        def rede():
            ad.processar({"sessionId": "cdp", "method": "Network." + metodo,
                          "params": {"requestId": "pedido", **dados}})
        headers = [{"name": "Content-Type", "value": "text/html; charset=utf-8"},
                   {"name": "Content-Length", "value": str(len(BODY))}]
        if extra_antes:
            rede()
            with pytest.raises(a.RecusaSessao, match="RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE"):
                pausa(ad, responseHeaders=headers)
        else:
            pausa(ad, responseHeaders=headers)
            with pytest.raises(a.RecusaSessao, match="RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE"):
                rede()
        assert ad.pedidos["cdp", "pedido"].admitida is None
    finally:
        ad.descartar()


@pytest.mark.parametrize("encoded", [None, -1, float("nan"), 0, 9, 10.5, 10**400])
def test_fetch_termino_exige_contador_codificado(encoded):
    ad = adapter()
    try:
        request(ad)
        pausa(ad)
        ad.processar({"sessionId": "cdp", "method": "Network.dataReceived",
                      "params": {"requestId": "pedido", "dataLength": 3, "encodedDataLength": 10}})
        with pytest.raises(a.RecusaSessao, match="TERMINO_FETCH_NAVEGADOR_SEM_PROVA"):
            ad.processar({"sessionId": "cdp", "method": "Network.loadingFinished",
                          "params": {"requestId": "pedido", "timestamp": 102.0, "encodedDataLength": encoded}})
        assert ad.pedidos["cdp", "pedido"].admitida is None
    finally:
        ad.descartar()


def test_fronteira_ast_fetch_exclusivo_ativo():
    from freoa_verifica.assistida import cdp
    arvore = ast.parse(Path(cdp.__file__).read_text(encoding="utf-8"))
    assert not any(isinstance(no, ast.Constant) and isinstance(no.value, str)
                   and (no.value.startswith(("Fetch.", "IO.")) or no.value == "Network.getResponseBody")
                   for no in ast.walk(arvore))
    assert not any(m.startswith(("Fetch.", "IO.")) for m in cdp.METODOS)
    ad = adapter()
    base = AdaptadorCDP(ad.perfil, ad.sessao, CanalSintetico(), VigiaSintetico())
    try:
        for metodo in ("Fetch.enable", "Fetch.getResponseBody", "Fetch.continueResponse",
                       "Fetch.continueRequest", "Fetch.failRequest"):
            with pytest.raises(a.RecusaSessao, match="METODO_CDP_RECUSADO"):
                base.comando(metodo, {}, sid="cdp")
    finally:
        base.descartar()
        ad.descartar()


@pytest.mark.parametrize("kw,motivo", [
    ({"data_length": len(BODY) - 1}, "STREAMING_ASSISTIDO_DIVERGENTE"),
    ({"fetch_result": {"base64Encoded": True, "body": "!!!!"}}, "STREAMING_ASSISTIDO_INVALIDO"),
])
def test_fetch_nao_substitui_contadores_reais_nem_aceita_base64_invalido(kw, motivo):
    ad = adapter()
    try:
        request(ad)
        entregar(ad, **kw)
        with pytest.raises(a.RecusaSessao, match=motivo):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("falha", [None, "terminar", "consultar", "filho", "principal", "sem_job"])
def test_encerramento_ativo_prova_job_inteiro(tmp_path, monkeypatch, falha):
    # Principal já saiu, mas crashpad/GPU/utility podem continuar no Job.
    agora = [0.0]
    monkeypatch.setattr(n.time, "monotonic", lambda: agora[0])
    monkeypatch.setattr(n.time, "sleep", lambda dt: agora.__setitem__(0, agora[0] + dt))
    acoes = []
    def terminar(*_):
        acoes.append("terminar")
        return falha != "terminar"
    def consultar(_, classe, ponteiro, tamanho, __):
        assert classe == 1
        assert tamanho == n.ctypes.sizeof(ponteiro._obj)
        acoes.append("consultar")
        ponteiro._obj.ActiveProcesses = int(falha == "filho" or agora[0] < 0.3)
        return falha != "consultar"
    def fechar(*_):
        acoes.append("fechar")
        return True
    kernel = SimpleNamespace(TerminateJobObject=terminar, QueryInformationJobObject=consultar, CloseHandle=fechar)
    monkeypatch.setattr(a, "_dlls", lambda: (kernel, None))
    monkeypatch.setattr(a, "_processos_do_perfil", lambda *_: pytest.fail("ativo dependeu de CIM"))
    proc = SimpleNamespace(_fv_job=None if falha == "sem_job" else 123,
                           poll=lambda: None if falha == "principal" else 0)
    estado = n.EncerramentoAtivo(proc)
    if falha:
        with pytest.raises(a.RecusaSessao):
            estado.fechar()
        assert not estado.saida_confirmada
    else:
        estado.fechar()
        assert estado.saida_confirmada and agora[0] >= 0.3
    if falha != "sem_job":
        assert acoes[-1] == "fechar" and proc._fv_job is None


@pytest.mark.parametrize("saida", [False, True])
def test_limpeza_ativa_pendente_so_entrega_apos_job_vazio(tmp_path, monkeypatch, capsys, saida):
    raiz = tmp_path / "staging/sessoes-assistidas"
    path = raiz / "sessao-0089-sintetica"
    path.mkdir(parents=True)
    estado = n.EncerramentoAtivo(SimpleNamespace())
    estado.saida_confirmada = saida
    tentativas = []
    def remover(p):
        tentativas.append(p)
        raise PermissionError("SEGREDO_SINTETICO")
    monkeypatch.setattr(n.a.shutil, "rmtree", remover)
    monkeypatch.setattr(n.time, "sleep", lambda _: None)
    if saida:
        estado.limpar(path, raiz)
        assert estado.limpeza_pendente and len(tentativas) == a.TENTATIVAS_LIMPEZA
    else:
        with pytest.raises(a.RecusaSessao, match="SAIDA_ASSISTIDA_NAO_CONFIRMADA"):
            estado.limpar(path, raiz)
        assert not tentativas
    assert path.exists() and (path / ".limpeza-pendente").exists()
    assert "SEGREDO_SINTETICO" not in capsys.readouterr().out


def test_diagnostico_cdp_so_contagens_sem_segredos(tmp_path):
    ad = adapter()
    trace = tmp_path / "cdp.jsonl"
    try:
        ad.diagnostico = n.DiagnosticoCDP(trace)
        request(ad)
        entregar(ad, headers={"Content-Type": "text/html", "Set-Cookie": "TSa=SEGREDO; Path=/"})
        ad.resultado()
        texto = trace.read_text(encoding="utf-8")
        assert "SEGREDO" not in texto and URL not in texto and ad.ua not in texto
        linhas = [json.loads(l) for l in texto.splitlines()]
        extra = next(l for l in linhas if l["evento"] == "Network.responseReceivedExtraInfo")
        assert extra["headers"] == extra["headersText"] == {
            "content-type": 1, "content-length": 1, "set-cookie": 1}
        fetch = next(l for l in linhas if l["evento"] == "Fetch.requestPaused")
        assert fetch["networkId"] == extra["requestId"]
        assert extra["etapa"] == "documento"
    finally:
        ad.descartar()


def test_diagnostico_preserva_extra_anterior_ao_pedido_sem_subrecursos(tmp_path):
    ad = adapter()
    trace = tmp_path / "cdp.jsonl"
    ad.diagnostico = n.DiagnosticoCDP(trace, ad.sessao)
    try:
        pausa_pedido(ad)
        pausa_pedido(ad, rid="fetch-sub", networkId="subrecurso", resourceType="Fetch")
        for rid in ("pedido", "subrecurso"):
            ad.processar({"sessionId": "cdp", "method": "Network.requestWillBeSentExtraInfo", "params": {
                "requestId": rid, "headers": {"Content-Type": "text/html", "X-SEGREDO": "SEGREDO"},
                "associatedCookies": []}})
        request(ad)
        texto = trace.read_text(encoding="utf-8")
        linhas = [json.loads(l) for l in texto.splitlines()]
        assert [l["evento"] for l in linhas] == ["Fetch.requestPaused", "Network.requestWillBeSentExtraInfo",
                                                "Network.requestWillBeSent"]
        assert [l["sequencia"] for l in linhas] == [1, 3, 5]
        assert "SEGREDO" not in texto
        assert n.DiagnosticoCDP.identificador("subrecurso") not in texto
    finally:
        ad.diagnostico.fechar()
        ad.descartar()
        assert ad.sessao._memoria == 0


@pytest.mark.parametrize("protocolo", ["http/1.1", "h2"])
@pytest.mark.parametrize("caso", ["normal", "caixa", "cookies", "ausente", "duplicado", "duplicado_lf", "extra_ausente"])
def test_cdp_content_type_sem_charset_e_multiplicidade(protocolo, caso):
    ad = adapter()
    corpo = b'<html><meta charset="windows-1252"><body>A\xe7\xe3o \x96 \x80</body></html>'
    headers = {"Content-Type": "text/html", "Accept-Ranges": "bytes", "Connection": "Keep-Alive",
               "Date": "Mon, 30 Nov 2026 12:00:00 GMT", "ETag": '"sintetica"', "Keep-Alive": "timeout=5",
               "Last-Modified": "Mon, 30 Nov 2026 11:00:00 GMT", "Strict-Transport-Security": "max-age=31536000"}
    if caso == "caixa":
        headers = {"Content-Type": None, "cOnTeNt-TyPe": "text/html"}
    if caso == "cookies":
        headers["Set-Cookie"] = "TSa=a; Path=/\nTSb=b; Path=/"
    if caso == "ausente":
        headers["Content-Type"] = None
    if caso == "duplicado":
        headers["content-type"] = "text/html"
    if caso == "duplicado_lf":
        headers["Content-Type"] = "text/html\ntext/html"
    # HTTP/1 apresenta campos repetidos em linhas CRLF; o mapa CDP usa LF.
    evs = eventos(pedido(), body=corpo, headers=headers, protocolo=protocolo)
    extra = next(e for e in evs if e.metodo == "responseReceivedExtraInfo")
    extra.dados["headersText"] = extra.dados["headersText"].replace("Path=/\nTSb", "Path=/\r\nSet-Cookie: TSb")
    extra.dados["headersText"] = extra.dados["headersText"].replace("text/html\ntext/html", "text/html\r\nContent-Type: text/html")
    try:
        request(ad)
        pausa(ad, responseHeaders=[{"name": k, "value": item}
                                   for k, v in extra.dados["headers"].items() for item in v.split("\n")])
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {
            "base64Encoded": True, "body": base64.b64encode(corpo).decode("ascii")}})
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
        for e in evs:
            if e.metodo == "streamResourceContent" or (caso == "extra_ausente" and e is extra):
                continue
            dados = dict(e.dados)
            if e.metodo == "requestWillBeSentExtraInfo":
                dados = {"headers": {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE}, "associatedCookies": []}
            if e.metodo == "dataReceived":
                dados.pop("data", None)
            if e.metodo == "loadingFinished":
                dados["encodedDataLength"] = len(corpo) + 256
            ad.processar({"sessionId": "cdp", "method": "Network." + e.metodo,
                          "params": {"requestId": "pedido", **dados}})
        if caso in {"ausente", "duplicado", "duplicado_lf", "extra_ausente"}:
            with pytest.raises(a.RecusaSessao):
                ad.resultado()
        else:
            resp = ad.resultado()
            assert resp.body == corpo and resp.content_type == "text/html"
    finally:
        ad.descartar()


@pytest.mark.parametrize("alteracao", ["cru_ausente", "cru_duplicado", "extra_repetido"])
def test_content_type_fetch_nao_mascara_extra_invalido(alteracao):
    ad = adapter()
    try:
        request(ad)
        campos = {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(BODY))}
        pausa(ad, responseHeaders=[{"name": k, "value": v} for k, v in campos.items()])
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {
            "base64Encoded": True, "body": base64.b64encode(BODY).decode("ascii")}})
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
        for e in eventos(pedido(), body=BODY):
            if e.metodo == "streamResourceContent":
                continue
            dados = dict(e.dados)
            if e.metodo == "responseReceivedExtraInfo":
                if alteracao == "cru_ausente":
                    dados["headersText"] = dados["headersText"].replace("Content-Type: text/html; charset=utf-8\r\n", "")
                elif alteracao == "cru_duplicado":
                    dados["headersText"] = dados["headersText"].replace("\r\n\r\n", "\r\ncontent-type: text/html\r\n\r\n")
            if e.metodo == "requestWillBeSentExtraInfo":
                dados = {"headers": {"User-Agent": ad.ua, "Accept-Language": n.ACCEPT_LANGUAGE}, "associatedCookies": []}
            if e.metodo == "dataReceived":
                dados.pop("data", None)
            if e.metodo == "loadingFinished":
                dados["encodedDataLength"] = len(BODY) + 256
            obj = {"sessionId": "cdp", "method": "Network." + e.metodo, "params": {"requestId": "pedido", **dados}}
            ad.processar(obj)
            if e.metodo == "responseReceivedExtraInfo" and alteracao == "extra_repetido":
                ad.processar(obj)
        with pytest.raises(a.RecusaSessao, match="EVENTO_ASSISTIDO_REPETIDO" if alteracao == "extra_repetido" else "CONTENT_TYPE_ASSISTIDO_INVALIDO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("falha", [None, "disco", "captura", "filho"])
@pytest.mark.parametrize("canal_disponivel", [False, True])
def test_ciclo_ativo_so_devolve_bytes_depois_de_saida_comprovada(tmp_path, monkeypatch, falha, canal_disponivel):
    from contextlib import nullcontext
    import io
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        resposta = ad.resultado()
    finally:
        ad.descartar()
    url = "https://portaldalegislacao.presidencia.gov.br/robots.txt"
    resposta = replace(resposta, body=b"User-agent: *\nAllow: /\n", mime="text/plain", status=200)
    acoes = []
    monkeypatch.setattr(a, "navegador_instalado", lambda _: ("brave", tmp_path / "brave.exe"))
    monkeypatch.setattr(a, "conferir_politicas", lambda _: None)
    monkeypatch.setattr(a, "proteger_diretorio", lambda _: None)
    monkeypatch.setattr(a, "lock_sessao", lambda _: nullcontext())
    monkeypatch.setattr(a, "Vigilancia", lambda *_: None)
    monkeypatch.setattr(a, "ObservadorWindows", lambda *_: SimpleNamespace(fechar=lambda: acoes.append("observador")))
    proc = SimpleNamespace(_fv_job=123, poll=lambda: 0)
    escrita = io.BytesIO()
    escrita.fileno = lambda: 456
    monkeypatch.setattr(n.os, "set_blocking", lambda fd, blocking: None, raising=False)
    monkeypatch.setattr(a, "lancar_pipe", lambda *_, **__: (proc, io.BytesIO(), escrita))
    monkeypatch.setattr(n, "CanalPipe", lambda *_: SimpleNamespace(iniciar=lambda: None, fechar=lambda: acoes.append("canal")))
    def navegar(_):
        acoes.append("captura")
        if falha == "captura":
            raise a.RecusaSessao("CAPTURA_SINTETICA_RECUSADA")
        return resposta
    def comando(metodo):
        assert metodo == "Browser.close"
        acoes.append("close")
        if not canal_disponivel:
            raise OSError("SEGREDO")
    monkeypatch.setattr(n, "AdaptadorNavegador", lambda *_: SimpleNamespace(
        iniciar=lambda: None, navegar=navegar, comando=comando, descartar=lambda: acoes.append("adaptador")))
    def terminar(*_):
        acoes.append("job")
        return True
    def consultar(_, __, ponteiro, *___):
        acoes.append("query")
        ponteiro._obj.ActiveProcesses = int(falha == "filho")
        return True
    def fechar(*_):
        acoes.append("handle")
        return True
    monkeypatch.setattr(a, "_dlls", lambda: (SimpleNamespace(
        TerminateJobObject=terminar, QueryInformationJobObject=consultar, CloseHandle=fechar), None))
    monkeypatch.setattr(n, "PRAZO_GRACIOSO_S", 0)
    monkeypatch.setattr(n, "PRAZO_SAIDA_ATIVA_S", 0)
    monkeypatch.setattr(n.time, "sleep", lambda _: None)
    remover = a.shutil.rmtree
    def apagar(p):
        acoes.append("apagar")
        assert acoes.index("query") < acoes.index("canal") < acoes.index("observador")
        if falha == "disco":
            raise PermissionError("SEGREDO")
        return remover(p)
    monkeypatch.setattr(a.shutil, "rmtree", apagar)
    if falha in {"filho", "captura"}:
        with pytest.raises(a.RecusaSessao, match="SAIDA_ASSISTIDA_NAO_CONFIRMADA" if falha == "filho" else "CAPTURA_SINTETICA_RECUSADA"):
            n.executar(url, home=tmp_path)
        if falha == "filho":
            assert "apagar" not in acoes
    else:
        capturada = n.executar(url, home=tmp_path)
        assert capturada.body == resposta.body
        assert capturada.navegador_automatizado.get("avisos", []) == (
            ["LIMPEZA_ASSISTIDA_PENDENTE"] if falha == "disco" else [])
    if canal_disponivel and falha != "filho":
        assert "job" not in acoes
    else:
        assert acoes.index("close") < acoes.index("job") < acoes.index("handle")
    assert acoes[:2] == ["captura", "close"]
    assert acoes.index("handle") < acoes.index("canal") < acoes.index("adaptador")
    sobras = list((tmp_path / "staging/sessoes-assistidas").glob("sessao-0089-*"))
    assert bool(sobras) == (falha in {"filho", "disco"})
    if falha == "disco":
        monkeypatch.setattr(a, "_processos_do_perfil", lambda *_: set())
        with pytest.raises(a.RecusaSessao, match="LIMPEZA_ASSISTIDA_PENDENTE"):
            n.executar(url, home=tmp_path)
        assert acoes.count("captura") == 1  # Recuperação bloqueia novo navegador.


def test_bytes_admitidos_e_job_vazio_com_cim_tardio(tmp_path, monkeypatch):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        resposta = ad.resultado()
    finally:
        ad.descartar()
    agora = [0.0]
    monkeypatch.setattr(a.time, "monotonic", lambda: agora[0])
    def enumerar(*_):
        agora[0] += a.PRAZO_SAIDA_NAVEGADOR_S + 1
        return set()  # Nenhum processo vivo, mas o CIM consumiu o prazo.
    monkeypatch.setattr(a, "_processos_do_perfil", enumerar)
    def terminar(*_):
        return True
    def consultar(_, __, ponteiro, *___):
        ponteiro._obj.ActiveProcesses = 0
        return True
    def fechar(*_):
        return True
    monkeypatch.setattr(a, "_dlls", lambda: (SimpleNamespace(
        TerminateJobObject=terminar, QueryInformationJobObject=consultar, CloseHandle=fechar), None))
    proc = SimpleNamespace(_fv_job=123, poll=lambda: 0)
    with pytest.raises(a.RecusaSessao, match="SAIDA_ASSISTIDA_NAO_CONFIRMADA"):
        a.fechar_navegador(proc, tmp_path)  # Reproduz o mecanismo anterior.
    proc._fv_job = 456  # Outra execução simulada, usando o encerramento ativo.
    estado = n.EncerramentoAtivo(proc)
    estado.fechar()
    assert estado.saida_confirmada
    assert resposta.body == BODY and resposta.sha256 == hashlib.sha256(BODY).hexdigest()
