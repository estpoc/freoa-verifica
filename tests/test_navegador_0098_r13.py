"""R13: traço inicial do Brave e controles CDP sintéticos gerados aqui, sem rede.

Regressão: classificar a principal depois do veto genérico de alvos sem pausa
recusa a única about:blank. Liberar antes dos ACKs deixa escapar a rede inicial.
"""

import pytest

from freoa_verifica.assistida import ambiente as a, automatizada as n
from tests.assistida_0089_util import CanalSintetico, VigiaSintetico
from tests.test_navegador_0098 import BODY, NATIVO, URL, entregar, request
from tests.test_navegador_0098_r10 import RESPOSTAS, rede
from tests.test_navegador_0098_r11 import confirmar


def novo():
    perfil = n.perfil_para(URL)
    sessao = n.SessaoNavegador(perfil.porta, navegador="Brave sintetico")
    ad = n.AdaptadorNavegador(perfil, sessao, CanalSintetico(), VigiaSintetico())
    ad.fase = 3  # Handshake do navegador; o ciclo completo é testado em 0098.
    ad.ua = n.user_agent_do_modo(n.MODO_NAVEGADOR, ua_nativo=NATIVO)
    return ad


def info(tid="aba", url="about:blank"):
    return {"targetId": tid, "type": "page", "url": url, "attached": False}


def snapshot(ad, infos=None):
    ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info()}})
    ad.comando("Target.setAutoAttach", {
        "autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
    cmd = ad.canal.comandos[-1]
    assert cmd["method"] == "Target.getTargets"
    ad.processar({"id": cmd["id"], "result": {"targetInfos": [info()] if infos is None else infos}})


def anexar(ad, alvo=None, pausa=False, sid="cdp"):
    params = {"sessionId": sid, "targetInfo": alvo or info()}
    if pausa is not None:
        params["waitingForDebugger"] = pausa
    ad.processar({"method": "Target.attachedToTarget", "params": params})


def configurar(ad):
    confirmar(ad, "cdp")
    ad.abrir_navegacao(URL, "cdp")
    ad.comando("Network.setUserAgentOverride", {"userAgent": ad.ua}, sid="cdp")
    ad.comando("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": n.ACCEPT_LANGUAGE}}, sid="cdp")
    ad.comando("Fetch.enable", ad._padrao_fetch(), sid="cdp")
    ad.comando("Emulation.setScriptExecutionDisabled", {"value": True}, sid="cdp")


def enviar(ad):
    ad.comando("Page.navigate", {"url": URL}, sid="cdp")


@pytest.mark.parametrize("pausa", [False, None])
def test_traco_real_unica_blank_preexistente_vira_principal_e_admite(pausa):
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad, pausa=pausa)
        configurar(ad)
        confirmar(ad, "cdp")
        enviar(ad)
        assert ad.sid_principal == "cdp" and not ad.alvos_secundarios
        assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
        fetch = next(c for c in ad.canal.comandos if c["method"] == "Fetch.enable")
        assert fetch["params"] == {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                   "handleAuthRequests": False}
        assert not [v for v in ad.pendentes.values() if v[1] == "cdp" and v[0] != "Page.navigate"]
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


@pytest.mark.parametrize("outra_url", ["about:blank", URL])
def test_duas_paginas_preexistentes_recusam_sem_navegar(outra_url):
    ad = novo()
    try:
        with pytest.raises(a.RecusaSessao):
            snapshot(ad, [info(), info("outra", outra_url)])
            anexar(ad)
            configurar(ad)
            confirmar(ad, "cdp")
            enviar(ad)
            request(ad)
            entregar(ad)
            ad.resultado()
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("caso", ["sem_snapshot", "nao_escolhida", "url_web", "depois_navegacao"])
def test_blank_sem_prova_de_principal_continua_recusada(caso):
    ad = novo()
    try:
        if caso != "sem_snapshot":
            snapshot(ad)
        alvo = info("outra") if caso == "nao_escolhida" else info()
        if caso == "url_web":
            alvo["url"] = URL
        if caso == "depois_navegacao":
            anexar(ad)
            configurar(ad)
            confirmar(ad, "cdp")
            enviar(ad)
            alvo = info("tardia")
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": alvo}})
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            anexar(ad, alvo, sid="outra" if caso == "depois_navegacao" else "cdp")
    finally:
        ad.descartar()


@pytest.mark.parametrize("etapa", ["fetch_inicial", "sequencia_inicial", "controles_navegacao"])
@pytest.mark.parametrize("evento", ["requestWillBeSent", "requestWillBeSentExtraInfo", "loadingFailed",
                                  "webSocketCreated", "Fetch.requestPaused", "Fetch.authRequired"] + RESPOSTAS)
def test_rede_da_principal_antes_dos_controles_recusa_permanente(etapa, evento):
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad)
        if etapa == "sequencia_inicial":
            cmd = ad.canal.comandos[-1]
            ad.processar({"id": cmd["id"], "result": {}})
        elif etapa == "controles_navegacao":
            configurar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            if evento.startswith("Fetch."):
                ad.processar({"method": evento, "sessionId": "cdp", "params": {
                    "requestId": "fetch-prematuro", "networkId": "prematuro", "resourceType": "Document",
                    "frameId": "raiz", "request": {"url": URL, "method": "GET"}}})
            else:
                rede(ad, "cdp", evento)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            confirmar(ad, "cdp")
            configurar(ad)
            confirmar(ad, "cdp")
            enviar(ad)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo", ["Network.setUserAgentOverride", "Network.setExtraHTTPHeaders",
                                   "Fetch.enable", "Emulation.setScriptExecutionDisabled"])
def test_cada_ack_da_configuracao_principal_e_obrigatorio(metodo):
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad)
        configurar(ad)
        pendente = next(c for c in reversed(ad.canal.comandos) if c["method"] == metodo)
        for cmd in tuple(ad.canal.comandos):
            if cmd["id"] in ad.pendentes and cmd.get("sessionId") == "cdp" and cmd != pendente:
                ad.processar({"id": cmd["id"], "result": {}})
        with pytest.raises(a.RecusaSessao):
            enviar(ad)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
        ad.processar({"id": pendente["id"], "result": {}})
        enviar(ad)
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo", ["Network.setUserAgentOverride", "Network.setExtraHTTPHeaders",
                                   "Fetch.enable", "Emulation.setScriptExecutionDisabled"])
def test_rede_antes_do_ultimo_ack_nao_e_convalidada_por_ack_tardio(metodo):
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad)
        configurar(ad)
        pendente = next(c for c in reversed(ad.canal.comandos) if c["method"] == metodo)
        for cmd in tuple(ad.canal.comandos):
            if cmd["id"] in ad.pendentes and cmd.get("sessionId") == "cdp" and cmd != pendente:
                ad.processar({"id": cmd["id"], "result": {}})
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            rede(ad, "cdp", "requestWillBeSent")
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"id": pendente["id"], "result": {}})
        with pytest.raises(a.RecusaSessao):
            enviar(ad)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


def test_prazo_da_principal_sem_controles_recusa():
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.aguardar(lambda: False, ad.relogio() - 1)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo", ["Fetch.enable", "Network.enable", "Page.enable", "Page.getFrameTree",
                                   "Runtime.runIfWaitingForDebugger", "Network.setUserAgentOverride",
                                   "Network.setExtraHTTPHeaders", "Emulation.setScriptExecutionDisabled"])
def test_falha_de_comando_da_principal_sem_pausa_nao_convalida(metodo):
    ad = novo()
    try:
        snapshot(ad)
        anexar(ad)
        while ad.canal.comandos[-1]["method"] != metodo:
            cmd = ad.canal.comandos[-1]
            if cmd["method"] == "Runtime.runIfWaitingForDebugger":
                configurar(ad)
                break
            result = {"frameTree": {"frame": {"id": "raiz", "url": "about:blank"}}} if cmd["method"] == "Page.getFrameTree" else {}
            ad.processar({"id": cmd["id"], "result": result})
        cmd = next(c for c in reversed(ad.canal.comandos) if c["method"] == metodo)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"id": cmd["id"], "error": {"code": -1}})
        with pytest.raises(a.RecusaSessao):
            enviar(ad)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


def _ate_network_enable(ad):
    snapshot(ad)
    anexar(ad)
    cmd = ad.canal.comandos[-1]
    assert cmd["method"] == "Fetch.enable"
    ad.processar({"id": cmd["id"], "result": {}})  # dispara a sequência herdada (Network.enable)
    assert any(c["method"] == "Network.enable" and c.get("sessionId") == "cdp" for c in ad.canal.comandos)


def test_policy_updated_do_network_enable_nao_e_trafego():
    """R14: o Brave real emite Network.policyUpdated, sem parâmetros, em resposta
    ao próprio Network.enable. É notificação de protocolo, não pedido de rede."""
    ad = novo()
    try:
        _ate_network_enable(ad)
        ad.processar({"method": "Network.policyUpdated", "sessionId": "cdp", "params": {}})
        configurar(ad)
        confirmar(ad, "cdp")
        enviar(ad)
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


def test_policy_updated_com_carga_continua_recusado():
    ad = novo()
    try:
        _ate_network_enable(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"method": "Network.policyUpdated", "sessionId": "cdp",
                          "params": {"requestId": "x"}})
    finally:
        ad.descartar()
