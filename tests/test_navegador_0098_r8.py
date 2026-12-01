"""Regressões sintéticas da terceira auditoria; nenhum acesso de rede."""

import json

import pytest

from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida import automatizada as n
from tests.test_navegador_0098 import URL, adapter, entregar, pausa_pedido, request, request_rede


@pytest.mark.parametrize("url", [URL, "https://portaldalegislacao.presidencia.gov.br/robots.txt"])
def test_r8_argumentos_restringem_exatamente_host_declarado(tmp_path, url):
    from urllib.parse import urlsplit
    args = a.argumentos(tmp_path / "brave.exe", tmp_path, "about:blank",
                        automatizado=True, url_declarada=url)
    assert f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {urlsplit(url).hostname}" in args
    assert "--no-proxy-server" in args
    assert len([x for x in args if x.startswith("--host-resolver-rules=")]) == 1
    assert not any('"' in x for x in args)
    assert not any("resolver" in x for x in a.argumentos(tmp_path / "brave.exe", tmp_path, "about:blank"))


@pytest.mark.parametrize("url", [None, "https://example.org/robots.txt", URL + ", EXCLUDE example.org"])
def test_r8_argumentos_sem_host_aprovado_recusados(tmp_path, url):
    with pytest.raises(a.RecusaSessao):
        a.argumentos(tmp_path / "brave.exe", tmp_path, "about:blank", automatizado=True, url_declarada=url)


@pytest.mark.parametrize("tipo", ["worker", "service_worker", "shared_worker", "iframe", "desconhecido"])
def test_r8_destruicao_sem_anexacao_nao_apaga_pendencia(tipo):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": {
            "targetId": "novo", "type": tipo, "url": URL}}})
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "novo"}})
        assert "novo" in ad.alvos_sem_contencao
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["worker", "service_worker", "shared_worker", "iframe", "desconhecido"])
@pytest.mark.parametrize("evento", ["requestWillBeSent", "responseReceivedExtraInfo", "responseReceived",
                                    "dataReceived", "loadingFinished", "webSocketCreated"])
def test_r8_rede_secundaria_antes_fetch_nao_convalidada_por_fechamento(tipo, evento):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "sec", "waitingForDebugger": True,
            "targetInfo": {"targetId": "novo", "type": tipo, "url": URL}}})
        habilitar = ad.canal.comandos[-1]
        with pytest.raises(a.RecusaSessao, match="ALVO_SECUNDARIO_SEM_CONTENCAO"):
            ad.processar({"sessionId": "sec", "method": "Network." + evento, "params": {
                "requestId": "indice", "request": {"url": "https://www.planalto.gov.br/assets/busca/indice.json",
                                                   "method": "GET"}}})
        ad.processar({"id": habilitar["id"], "result": {}})
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {"success": True}})
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "novo"}})
        assert "novo" in ad.alvos_sem_contencao
        with pytest.raises(a.RecusaSessao, match="ALVO_SECUNDARIO_SEM_CONTENCAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("principal", [False, True])
@pytest.mark.parametrize("evento", ["responseReceivedExtraInfo", "responseReceived", "dataReceived", "loadingFinished"])
def test_r8_resposta_antes_request_recusa_permanente(principal, evento):
    ad = adapter()
    try:
        if principal:
            request_rede(ad)
            rid = "pedido"
        else:
            request(ad)
            entregar(ad)
            rid = "rede-sub"
            request_rede(ad, rid=rid, url=URL + ".json", tipo="Fetch")
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.processar({"sessionId": "cdp", "method": "Network." + evento, "params": {
                "requestId": rid, "statusCode": 200, "headers": {"Content-Type": "text/html"}}})
        pausa_pedido(ad, rid="fetch-principal" if principal else "sub", networkId=rid,
                     resourceType="Document" if principal else "Fetch")
        if principal:
            entregar(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


def inventario_componente(tmp_path, *, location=5, interno=True):
    perfil, instalacao = tmp_path / "perfil", tmp_path / "instalacao"
    (perfil / "Default" / "Extensions").mkdir(parents=True)
    instalacao.mkdir()
    ident = "a" * 32
    caminho = instalacao / "componente" if interno else tmp_path / "externo"
    dados = {"extensions": {"settings": {ident: {
        "location": location, "path": str(caminho), "manifest": {"name": "Componente sintético"}}}}}
    for nome in ("Preferences", "Secure Preferences"):
        (perfil / "Default" / nome).write_text(json.dumps(dados), encoding="utf-8")
    return perfil, instalacao / "brave.exe", ident


@pytest.mark.parametrize("interno,location,admitido", [(True, 5, True), (False, 5, False), (True, 10, False)])
def test_r8_componente_so_admitido_pelo_inventario(tmp_path, interno, location, admitido):
    perfil, exe, ident = inventario_componente(tmp_path, interno=interno, location=location)
    if admitido:
        assert n.componentes_admitidos(perfil, exe) == {ident}
    else:
        with pytest.raises(a.RecusaSessao):
            n.componentes_admitidos(perfil, exe)


@pytest.mark.parametrize("admitido", [False, True])
@pytest.mark.parametrize("tipo", ["service_worker", "page"])
def test_r8_extensao_exige_inventario_e_fetch_sem_fechamento(admitido, tipo):
    ad = adapter()
    try:
        ident = "a" * 32
        ad.componentes_admitidos = {ident} if admitido else set()
        info = {"targetId": "ext", "type": tipo, "url": f"chrome-extension://{ident}/background.js"}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "ext-sid", "targetInfo": info, "waitingForDebugger": True}})
        assert not any(c["method"] in {"Fetch.enable", "Target.closeTarget"} for c in ad.canal.comandos)
        request(ad)
        entregar(ad)
        if admitido:
            ad._conferir_componentes()
            for metodo in ("Fetch.enable", "Network.enable", "Runtime.runIfWaitingForDebugger"):
                cmd = ad.canal.comandos[-1]
                assert cmd["method"] == metodo
                ad.processar({"id": cmd["id"], "result": {}})
            ad.processar({"sessionId": "ext-sid", "method": "Network.requestWillBeSent", "params": {
                "requestId": "comp", "request": {"url": "https://example.org/", "method": "GET"}}})
            with pytest.raises(a.RecusaSessao, match="PEDIDO_NAVEGADOR_SEM_DECISAO"):
                ad.resultado()
            assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
        else:
            with pytest.raises(a.RecusaSessao, match="EXTENSAO_NAVEGADOR_NAO_ADMITIDA"):
                ad.resultado()
    finally:
        ad.descartar()


def test_r8_componente_antes_da_primeira_page_nao_toma_seu_lugar(tmp_path):
    perfil, exe, ident = inventario_componente(tmp_path)
    ad = adapter()
    try:
        ad.alvos.clear()
        ad.sid_navegacao = ad.url_navegacao = None
        info = {"targetId": "ext", "type": "page", "url": f"chrome-extension://{ident}/background.html"}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "ext-sid", "targetInfo": info, "waitingForDebugger": True}})
        assert ad.sid_principal is None and not ad.canal.comandos
        page = {"targetId": "aba", "type": "page", "url": "about:blank"}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": page}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "cdp", "targetInfo": page, "waitingForDebugger": True}})
        assert ad.sid_principal == "cdp"
        ad.componentes_admitidos = n.componentes_admitidos(perfil, exe)
        ad._conferir_componentes()
        for metodo in ("Fetch.enable", "Network.enable", "Runtime.runIfWaitingForDebugger"):
            cmd = ad.canal.comandos[-1]
            assert cmd["method"] == metodo and cmd["sessionId"] == "ext-sid"
            ad.processar({"id": cmd["id"], "result": {}})
        assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", ["Target.targetDestroyed", "Target.detachedFromTarget"])
def test_r8_componente_encerrado_antes_do_inventario_nao_recebe_comando(evento):
    ad = adapter()
    try:
        ident = "a" * 32
        info = {"targetId": "ext", "type": "service_worker", "url": f"chrome-extension://{ident}/background.js"}
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "ext-sid", "targetInfo": info, "waitingForDebugger": True}})
        ad.processar({"method": evento, "params": {"targetId": "ext", "sessionId": "ext-sid"}})
        ad.componentes_admitidos = {ident}
        ad._conferir_componentes()
        assert not ad.canal.comandos
        assert ad.alvos_extensoes == {"ext": ident}
    finally:
        ad.descartar()


def test_r8_rede_apos_destruicao_sem_anexacao_recusa_e_conserva_pendencia():
    ad = adapter()
    try:
        info = {"targetId": "novo", "type": "worker", "url": URL}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "novo"}})
        with pytest.raises(a.RecusaSessao, match="ALVO_SECUNDARIO_SEM_CONTENCAO"):
            ad.processar({"sessionId": "desconhecida", "method": "Network.requestWillBeSent", "params": {
                "requestId": "indice", "request": {"url": URL, "method": "GET"}}})
        assert "novo" in ad.alvos_sem_contencao
    finally:
        ad.descartar()


def test_r8_pendencia_antes_da_navegacao_sobrevive_robots_e_documento():
    ad = adapter()
    try:
        ad.url_navegacao = None
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": {
            "targetId": "novo", "type": "worker", "url": URL}}})
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "novo"}})
        ad.abrir_navegacao("https://www.planalto.gov.br/robots.txt", "cdp")
        ad.abrir_navegacao(URL, "cdp")
        request(ad)
        entregar(ad)
        assert ad.alvos_novos == {"worker": 1}
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", ["responseReceivedExtraInfo", "responseReceived", "dataReceived", "loadingFinished"])
def test_r8_secundario_contido_resposta_ainda_exige_decisao_request(evento):
    ad = adapter()
    try:
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "sec", "waitingForDebugger": True,
            "targetInfo": {"targetId": "novo", "type": "worker", "url": URL}}})
        ad.processar({"id": ad.canal.comandos[-1]["id"], "result": {}})
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.processar({"sessionId": "sec", "method": "Network." + evento, "params": {"requestId": "indice"}})
    finally:
        ad.descartar()
