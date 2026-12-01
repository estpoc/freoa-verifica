"""Parecer4: replays CDP sintéticos gerados aqui, sem navegador nem rede."""

import pytest

from freoa_verifica.assistida import ambiente as a
from tests.test_navegador_0098 import (
    BODY, URL, adapter, entregar, pausa_pedido, request, request_rede,
)


RESPOSTAS = ["responseReceived", "responseReceivedExtraInfo", "dataReceived",
             "loadingFinished", "responseReceivedEarlyHints"]


def anexar(ad, tipo, *, componente=False):
    ident = "a" * 32
    sid = "componente" if componente else "sec"
    if componente:
        ad.componentes_admitidos = {ident}
    info = {"targetId": sid, "type": tipo,
            "url": f"chrome-extension://{ident}/background.js" if componente else URL}
    ad.processar({"method": "Target.attachedToTarget", "params": {
        "sessionId": sid, "waitingForDebugger": True, "targetInfo": info}})
    if componente:
        ad._conferir_componentes()
    # Confirma somente a configuração emitida pelo adaptador real.
    confirmados = set()
    while True:
        comandos = [c for c in ad.canal.comandos if c["id"] not in confirmados
                    and (c.get("sessionId") == sid or c["method"] == "Target.closeTarget")]
        if not comandos:
            break
        for c in comandos:
            confirmados.add(c["id"])
            ad.processar({"id": c["id"], "result": {"success": True} if c["method"] == "Target.closeTarget" else {}})
    return sid


def vetar(ad, sid, *, rid="indice"):
    ad.processar({"sessionId": sid, "method": "Fetch.requestPaused", "params": {
        "requestId": "fetch-" + rid, "networkId": rid, "resourceType": "Fetch",
        "request": {"url": "https://www.planalto.gov.br/assets/busca/indice.json", "method": "GET"}}})
    cmd = ad.canal.comandos[-1]
    assert cmd["method"] == "Fetch.failRequest"
    assert cmd["params"] == {"requestId": "fetch-" + rid, "errorReason": "BlockedByClient"}
    ad.processar({"id": cmd["id"], "result": {}})


def rede(ad, sid, evento, *, rid="indice"):
    ad.processar({"sessionId": sid, "method": "Network." + evento, "params": {
        "requestId": rid, "type": "Fetch", "timestamp": 1,
        "request": {"url": "https://www.planalto.gov.br/assets/busca/indice.json", "method": "GET"},
        "response": {"url": URL, "status": 200}, "headers": {}, "statusCode": 200,
        "dataLength": 1, "encodedDataLength": 1}})


@pytest.mark.parametrize("tipo", ["page", "service_worker"])
def test_r10_componente_fetch_antes_retomada_sem_pedidos_admite(tipo):
    ad = adapter()
    try:
        sid = anexar(ad, tipo, componente=True)
        comandos = [c for c in ad.canal.comandos if c.get("sessionId") == sid]
        fetch = next(c for c in comandos if c["method"] == "Fetch.enable")
        assert fetch["params"] == {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                   "handleAuthRequests": False}
        assert fetch["id"] < next(c["id"] for c in comandos if c["method"] == "Runtime.runIfWaitingForDebugger")
        assert any(c["method"] == "Network.enable" for c in comandos)
        assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


def test_r10_documento_normal_admite():
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["page", "service_worker"])
def test_r10_fetch_componente_falha_recusa_sem_fechar(tipo):
    ad = adapter()
    try:
        anexar(ad, tipo, componente=True)
        # Outro componente mantém a falha no protocolo, antes de retomá-lo.
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "comp2", "waitingForDebugger": True, "targetInfo": {
                "targetId": "comp2", "type": tipo, "url": "chrome-extension://" + "a" * 32 + "/b.js"}}})
        ad._conferir_componentes()
        fetch = next(c for c in ad.canal.comandos if c["method"] == "Fetch.enable" and c.get("sessionId") == "comp2")
        with pytest.raises(a.RecusaSessao):
            ad.processar({"id": fetch["id"], "error": {"code": -32601, "message": "unsupported"}})
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao):
            ad.resultado()
        assert not any(c["method"] == "Target.closeTarget" or (
            c["method"] == "Runtime.runIfWaitingForDebugger" and c.get("sessionId") == "comp2")
            for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["page", "service_worker"])
@pytest.mark.parametrize("evento", RESPOSTAS)
def test_r10_contraprova_componente_resposta_sem_decisao_recusa(tipo, evento):
    ad = adapter()
    try:
        sid = anexar(ad, tipo, componente=True)
        request(ad)
        entregar(ad)
        rede(ad, sid, "requestWillBeSent")
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            rede(ad, sid, evento)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("alvo", ["principal", "worker", "componente-page", "componente-service_worker"])
@pytest.mark.parametrize("encerrado", [False, True])
@pytest.mark.parametrize("evento", RESPOSTAS + ["Fetch.requestPaused"])
def test_r10_resposta_vetada_recusa_inclusive_apos_destruicao(alvo, encerrado, evento):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        sid = "cdp" if alvo == "principal" else anexar(
            ad, alvo.removeprefix("componente-"), componente=alvo.startswith("componente-"))
        vetar(ad, sid)
        if encerrado:
            tid = "aba" if sid == "cdp" else sid
            ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": tid}})
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_DE_PEDIDO_VETADO"):
            if evento == "Fetch.requestPaused":
                ad.processar({"sessionId": sid, "method": evento, "params": {
                    "requestId": "resposta-indice", "networkId": "indice", "responseStatusCode": 200}})
            else:
                rede(ad, sid, evento)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_DE_PEDIDO_VETADO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("principal", [False, True])
def test_r10_early_hints_anterior_decisao_nao_convalida(principal):
    ad = adapter()
    try:
        if principal:
            request_rede(ad)
        else:
            request(ad)
            entregar(ad)
            request_rede(ad, rid="indice", url=URL + ".json", tipo="Fetch")
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            rede(ad, "cdp", "responseReceivedEarlyHints", rid="pedido" if principal else "indice")
        if principal:
            pausa_pedido(ad)
            entregar(ad)
        else:
            vetar(ad, "cdp")
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_ANTES_DA_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("alvo", ["worker", "componente-page", "componente-service_worker"])
@pytest.mark.parametrize("evento", ["requestWillBeSent", "requestWillBeSentExtraInfo", "loadingFailed"])
def test_r10_pedido_sem_decisao_sem_captura_elegivel_recusa(alvo, evento):
    ad = adapter()
    try:
        sid = anexar(ad, alvo.removeprefix("componente-"), componente=alvo.startswith("componente-"))
        request(ad)
        entregar(ad)
        rede(ad, sid, evento)
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": sid}})
        with pytest.raises(a.RecusaSessao, match="PEDIDO_NAVEGADOR_SEM_DECISAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", RESPOSTAS)
def test_r10_resposta_autorizada_sem_captura_elegivel_recusa(evento):
    ad = adapter()
    try:
        pausa_pedido(ad)
        with pytest.raises(a.RecusaSessao, match="EVENTO_NAVEGADOR_SEM_CAPTURA_ELEGIVEL"):
            rede(ad, "cdp", evento, rid="pedido")
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="EVENTO_NAVEGADOR_SEM_CAPTURA_ELEGIVEL"):
            ad.resultado()
    finally:
        ad.descartar()


def test_r10_veto_e_pedido_sem_decisao_sobrevivem_nova_navegacao():
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        vetar(ad, "cdp")
        rede(ad, "cdp", "requestWillBeSent", rid="sem-decisao")
        ad.abrir_navegacao(URL, "cdp")
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_DE_PEDIDO_VETADO"):
            rede(ad, "cdp", "responseReceivedEarlyHints")
        assert ("cdp", "sem-decisao") in ad.pedidos_observados
    finally:
        ad.descartar()


@pytest.mark.parametrize("encerrado", [False, True])
def test_r10_componente_fetch_pendente_nao_retoma_e_resultado_recusa(encerrado):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        ad.componentes_admitidos = {"a" * 32}
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "comp", "waitingForDebugger": True, "targetInfo": {
                "targetId": "comp", "type": "page", "url": "chrome-extension://" + "a" * 32 + "/b.js"}}})
        ad._conferir_componentes()
        fetch = ad.canal.comandos[-1]
        assert fetch["method"] == "Fetch.enable"
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()
        if encerrado:
            ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "comp"}})
        ad.processar({"id": fetch["id"], "result": {}})
        if encerrado:
            assert ad.canal.comandos[-1] == fetch  # nenhum comando para o alvo morto
        else:
            cmd = ad.canal.comandos[-1]
            assert cmd["method"] == "Network.enable"
            ad.processar({"id": cmd["id"], "result": {}})
        assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
    finally:
        ad.descartar()


def test_r10_fallback_sem_network_id_nao_sobrescreve_veto():
    ad = adapter()
    try:
        vetar(ad, "cdp", rid="pedido")
        pausa_pedido(ad, networkId=None)
        request_rede(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_DE_PEDIDO_VETADO"):
            entregar(ad)
        with pytest.raises(a.RecusaSessao, match="RESPOSTA_DE_PEDIDO_VETADO"):
            ad.resultado()
    finally:
        ad.descartar()


def test_r10_dois_componentes_configuram_suas_proprias_sessoes():
    ad = adapter()
    try:
        ad.componentes_admitidos = {"a" * 32}
        for sid in ("comp1", "comp2"):
            ad.processar({"method": "Target.attachedToTarget", "params": {
                "sessionId": sid, "waitingForDebugger": True, "targetInfo": {
                    "targetId": sid, "type": "service_worker", "url": "chrome-extension://" + "a" * 32 + "/b.js"}}})
        ad._conferir_componentes()
        fetches = [c for c in ad.canal.comandos if c["method"] == "Fetch.enable"]
        assert len(fetches) == 2
        for fetch in fetches:
            ad.processar({"id": fetch["id"], "result": {}})
            rede_cmd = ad.canal.comandos[-1]
            assert rede_cmd["method"] == "Network.enable" and rede_cmd["sessionId"] == fetch["sessionId"]
            ad.processar({"id": rede_cmd["id"], "result": {}})
            retomar = ad.canal.comandos[-1]
            assert retomar["method"] == "Runtime.runIfWaitingForDebugger" and retomar["sessionId"] == fetch["sessionId"]
            ad.processar({"id": retomar["id"], "result": {}})
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()
