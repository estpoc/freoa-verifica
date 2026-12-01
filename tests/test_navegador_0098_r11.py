"""Parecer5: eventos CDP sintéticos gerados aqui; sem navegador nem rede.

As contraprovas retiram a pausa ou a anexação do alvo, mantendo uma captura
principal válida. Inventário e confirmação tardia não provam contenção anterior.
"""

import pytest

from freoa_verifica.assistida import ambiente as a
from tests.test_navegador_0098 import BODY, URL, adapter, entregar, request
from tests.test_navegador_0098_r10 import anexar


IDENT = "a" * 32
TIPOS = ["page", "worker", "service_worker", "shared_worker", "iframe", "outro"]


def info_alvo(tipo, *, componente=True, tid="filho"):
    return {"targetId": tid, "type": tipo, "attached": False,
            "url": f"chrome-extension://{IDENT}/background.js" if componente else URL}


def confirmar(ad, sid):
    """Responde ao canal sintético, preservando ordem e callbacks do produto."""
    while True:
        cmds = [c for c in ad.canal.comandos if c["id"] in ad.pendentes
                and (c.get("sessionId") == sid or c["method"] == "Target.closeTarget")]
        if not cmds:
            return
        for cmd in cmds:
            resultado = {"success": True} if cmd["method"] == "Target.closeTarget" else {}
            if cmd["method"] == "Page.getFrameTree":
                resultado = {"frameTree": {"frame": {"id": "raiz", "url": "about:blank"}}}
            ad.processar({"id": cmd["id"], "result": resultado})


@pytest.mark.parametrize("tipo", TIPOS)
@pytest.mark.parametrize("componente", [False, True])
@pytest.mark.parametrize("pausa", [False, None])
def test_r11_anexacao_sem_pausa_recusa_sem_configurar_nem_retornar_200(tipo, componente, pausa):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        ad.componentes_admitidos = {IDENT}
        params = {"sessionId": "filho-sid", "targetInfo": info_alvo(tipo, componente=componente)}
        if pausa is not None:
            params["waitingForDebugger"] = pausa
        inicio = len(ad.canal.comandos)
        # Na versão vulnerável a configuração posterior era aceita. Com a
        # correção, a própria anexação já recusa e não emite configuração.
        try:
            ad.processar({"method": "Target.attachedToTarget", "params": params})
        except a.RecusaSessao as exc:
            assert str(exc) == "ALVO_SEM_PAUSA"
        ad._conferir_componentes()
        confirmar(ad, "filho-sid")
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.resultado()
        assert ad.canal.comandos[inicio:] == []
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", TIPOS)
@pytest.mark.parametrize("destruido", [False, True])
def test_r11_filho_de_componente_sem_anexacao_recusa_vivo_ou_destruido(tipo, destruido):
    ad = adapter()
    try:
        anexar(ad, "page", componente=True)
        request(ad)
        entregar(ad)
        info = info_alvo(tipo)
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        if destruido:
            ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "filho"}})
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()
        assert "filho" in ad.alvos_sem_contencao
        # A identidade aprovada do pai nunca substitui a prova do filho.
        assert ad.alvos_extensoes["filho"] == IDENT
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", TIPOS)
def test_r11_componente_criado_anexado_pausado_fetch_confirmado_admite(tipo):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        info = info_alvo(tipo)
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "filho-sid", "waitingForDebugger": True, "targetInfo": info}})
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()  # Emite Fetch, ainda sem confirmação.
        assert not any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
        fetch = ad.canal.comandos[-1]
        assert fetch["method"] == "Fetch.enable"
        assert fetch["params"] == {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                   "handleAuthRequests": False}
        ad.processar({"id": fetch["id"], "result": {}})
        confirmar(ad, "filho-sid")
        resp = ad.resultado()
        assert resp.status == 200 and resp.body == BODY
        assert resp.navegador_automatizado["alvos_sem_contencao"] == 0
        assert resp.navegador_automatizado["componentes_admitidos"] == 1
        assert not any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("pausa", [False, None])
def test_r11_page_inicial_sem_pausa_recusa(pausa):
    ad = adapter()
    try:
        ad.alvos.clear()
        ad.sid_navegacao = ad.url_navegacao = None
        info = info_alvo("page", componente=False, tid="aba")
        info["url"] = "about:blank"
        params = {"sessionId": "cdp", "targetInfo": info}
        if pausa is not None:
            params["waitingForDebugger"] = pausa
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"method": "Target.attachedToTarget", "params": params})
        assert not ad.canal.comandos
    finally:
        ad.descartar()


def test_r11_page_inicial_criada_exige_fetch_antes_da_retomada():
    ad = adapter()
    try:
        ad.alvos.clear()
        ad.sid_navegacao = ad.url_navegacao = None
        info = info_alvo("page", componente=False, tid="aba")
        info["url"] = "about:blank"
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        assert "aba" in ad.alvos_sem_contencao
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "cdp", "waitingForDebugger": True, "targetInfo": info}})
        fetch = ad.canal.comandos[-1]
        assert fetch["method"] == "Fetch.enable"
        assert "aba" in ad.alvos_sem_contencao
        assert not any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
        confirmar(ad, "cdp")
        assert any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
        ad.abrir_navegacao(URL, "cdp")
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


@pytest.mark.parametrize("criado", [False, True])
@pytest.mark.parametrize("etapa", ["sem-fetch", "fetch-pendente", "fetch-confirmado"])
def test_r11_componente_destruido_sem_prova_nao_convalida_fetch_tardio(criado, etapa):
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        ad.componentes_admitidos = {IDENT}
        info = info_alvo("service_worker")
        if criado:
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        ad.processar({"method": "Target.attachedToTarget", "params": {
            "sessionId": "filho-sid", "waitingForDebugger": True, "targetInfo": info}})
        if etapa != "sem-fetch":
            ad._conferir_componentes()
            fetch = ad.canal.comandos[-1]
            if etapa == "fetch-confirmado":
                confirmar(ad, "filho-sid")
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "filho"}})
        if etapa == "fetch-pendente":
            ad.processar({"id": fetch["id"], "result": {}})
        if etapa == "fetch-confirmado":
            assert ad.resultado().body == BODY  # Prova anterior à destruição.
        else:
            with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
                ad.resultado()
    finally:
        ad.descartar()
