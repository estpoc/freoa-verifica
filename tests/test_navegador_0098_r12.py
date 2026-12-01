"""R12: alvos e respostas CDP sintéticos, gerados aqui; sem navegador ou rede."""

import json
import pytest

from freoa_verifica.assistida import ambiente as a, automatizada as n
from tests.test_navegador_0098 import BODY, URL, adapter, entregar, request
from tests.test_navegador_0098_r10 import RESPOSTAS, vetar, rede
from tests.test_navegador_0098_r11 import IDENT, confirmar, info_alvo


def anexacao(ad, info, pausa=False):
    p = {"sessionId": "pre", "targetInfo": info}
    if pausa is not None:
        p["waitingForDebugger"] = pausa
    ad.processar({"method": "Target.attachedToTarget", "params": p})


def navegar(ad):
    ad.scripts_desabilitados = True
    ad.comando("Page.navigate", {"url": URL}, sid="cdp")


@pytest.mark.parametrize("pausa", [False, None])
@pytest.mark.parametrize("prova", ["criacao", "anexacao", "snapshot"])
@pytest.mark.parametrize("tipo", ["page", "service_worker", "worker", "browser", "other"])
def test_preexistente_sem_pausa_so_admite_com_fetch_confirmado_antes_do_envio(tipo, prova, pausa):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        info = info_alvo(tipo)
        if tipo in {"browser", "other"}:
            info["url"] = ""
        if prova == "criacao":
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        elif prova == "snapshot":
            ad._listar_alvos(lambda: None)
            cmd = ad.canal.comandos[-1]
            ad.processar({"id": cmd["id"], "result": {"targetInfos": [info]}})
        anexacao(ad, info, pausa)
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            navegar(ad)  # A barreira emite Fetch e espera sua confirmação.
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
        fetch = ad.canal.comandos[-1]
        assert fetch["method"] == "Fetch.enable"
        assert fetch["params"] == {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                   "handleAuthRequests": False}
        confirmar(ad, "pre")
        navegar(ad)
        assert fetch["id"] < ad.canal.comandos[-1]["id"]
        assert not any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
        vetar(ad, "pre")
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()


@pytest.mark.parametrize("evento", ["requestWillBeSent", "requestWillBeSentExtraInfo", "loadingFailed"] + RESPOSTAS)
@pytest.mark.parametrize("fetch_pendente", [False, True])
def test_rede_antes_fetch_sem_pausa_recusa_permanente(evento, fetch_pendente):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        anexacao(ad, info_alvo("service_worker"))
        if fetch_pendente:
            ad._conferir_componentes()
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            rede(ad, "pre", evento)
        ad._conferir_componentes()
        fetch = next(c for c in ad.canal.comandos if c["method"] == "Fetch.enable")
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"id": fetch["id"], "result": {}})
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.resultado()
        assert "filho" in ad.alvos_rede_sem_contencao
    finally:
        ad.descartar()


@pytest.mark.parametrize("criado_antes", [False, True])
@pytest.mark.parametrize("pausa", [False, None])
def test_sem_pausa_anexado_depois_do_envio_recusa_mesmo_com_criacao_previa(criado_antes, pausa):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        info = info_alvo("service_worker")
        if criado_antes:
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
            # Marco de envio injetado para ensaiar anexação tardia: o caminho
            # público de comando recusaria enviar com esta pendência.
            ad.navegacao_enviada_em = ad.relogio()
        else:
            navegar(ad)
            ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": info}})
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            anexacao(ad, info, pausa)
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo,url", [
    ("page", "about:blank"), ("page", URL), ("worker", ""),
    ("service_worker", ""), ("desconhecido", ""), ("other", "about:blank"),
    ("browser", URL), ("service_worker", "chrome-extension://invalido/fundo.js"),
])
def test_sem_pausa_sem_identidade_de_componente_ou_servico_recusa(tipo, url):
    ad = adapter()
    try:
        info = {**info_alvo(tipo), "url": url}
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            anexacao(ad, info)
        assert not ad.canal.comandos
    finally:
        ad.descartar()


def test_extensao_sem_pausa_nao_inventariada_recusa_antes_de_configurar():
    ad = adapter()
    try:
        anexacao(ad, info_alvo("service_worker"))
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad._conferir_componentes()
        assert not ad.canal.comandos
    finally:
        ad.descartar()


@pytest.mark.parametrize("metodo", ["Fetch.enable", "Network.enable"])
def test_falha_de_controle_sem_pausa_recusa(metodo):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        anexacao(ad, info_alvo("service_worker"))
        ad._conferir_componentes()
        cmd = ad.canal.comandos[-1]
        if metodo == "Network.enable":
            ad.processar({"id": cmd["id"], "result": {}})
            cmd = ad.canal.comandos[-1]
        assert cmd["method"] == metodo
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"id": cmd["id"], "error": {"code": -1}})
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


def test_snapshot_antes_autoattach_e_diagnostico_sanitizado(tmp_path):
    ad = adapter()
    try:
        ad.diagnostico = n.DiagnosticoCDP(tmp_path / "cdp.jsonl")
        ad.comando("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
        cmd = ad.canal.comandos[-1]
        assert cmd["method"] == "Target.getTargets" and not ad.autoattach_enviado
        info = info_alvo("service_worker")
        info["url"] += "?segredo=NAO_PUBLICAR#NAO_PUBLICAR"
        # R14: o autoattach só segue com a aba inicial presente no snapshot.
        ad.processar({"id": cmd["id"], "result": {"targetInfos": [info]}})
        assert not ad.autoattach_enviado and ad.canal.comandos[-1]["method"] == "Target.getTargets"
        aba = {"targetId": "abainicial", "type": "page", "url": "about:blank", "attached": False}
        ad.processar({"method": "Target.targetCreated", "params": {"targetInfo": aba}})
        cmd = ad.canal.comandos[-1]
        assert cmd["method"] == "Target.getTargets" and not ad.autoattach_enviado
        ad.processar({"id": cmd["id"], "result": {"targetInfos": [info, aba]}})
        assert ad.autoattach_enviado and ad.canal.comandos[-1]["method"] == "Target.setAutoAttach"
        anexacao(ad, info)
        linhas = [json.loads(l) for l in ad.diagnostico.path.read_text().splitlines()]
        linhas = [l for l in linhas if l["tipo"] == "service_worker"][-2:]
        assert [l["evento"] for l in linhas] == ["Target.getTargets", "Target.attachedToTarget"]
        for linha in linhas:
            assert linha["tipo"] == "service_worker" and linha["esquema"] == "chrome-extension"
            assert linha["extensao_id"] == IDENT
            assert linha["origem"] == "chrome-extension://" + IDENT
            assert linha["existia_antes_autoattach"] is True and linha["antes_navegacao"] is True
            assert linha["relativo_inicio_s"] >= 0 and linha["relativo_navegacao_s"] is None
        assert "NAO_PUBLICAR" not in ad.diagnostico.path.read_text()
        assert "background.js" not in ad.diagnostico.path.read_text()
    finally:
        ad.descartar()


def test_diagnostico_alvo_recusado_apos_envio_contem_momento_e_tipo(tmp_path):
    ad = adapter()
    try:
        ad.diagnostico = n.DiagnosticoCDP(tmp_path / "cdp.jsonl")
        navegar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            anexacao(ad, info_alvo("service_worker"))
        linha = json.loads(ad.diagnostico.path.read_text())
        assert linha["tipo"] == "service_worker" and linha["antes_navegacao"] is False
        assert linha["relativo_navegacao_s"] >= 0
    finally:
        ad.descartar()


def test_snapshot_sem_anexacao_barra_navegacao_e_entrega_mesmo_destruido():
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        ad._listar_alvos(lambda: None)
        cmd = ad.canal.comandos[-1]
        ad.processar({"id": cmd["id"], "result": {"targetInfos": [info_alvo("worker")]}})
        ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "filho"}})
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            navegar(ad)
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="SEM_CONTENCAO"):
            ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["service_worker", "other"])
def test_mudanca_para_url_de_pagina_nao_conserva_excecao(tipo):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        info = info_alvo(tipo)
        if tipo == "other":
            info["url"] = ""
        anexacao(ad, info)
        ad._conferir_componentes()
        confirmar(ad, "pre")
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            ad.processar({"method": "Target.targetInfoChanged", "params": {"targetInfo": {**info, "url": URL}}})
    finally:
        ad.descartar()


@pytest.mark.parametrize("destruido", [False, True])
@pytest.mark.parametrize("final", ["resultado", "prazo"])
def test_sem_confirmacao_fetch_sem_pausa_conserva_motivo_especifico(destruido, final):
    ad = adapter()
    try:
        ad.componentes_admitidos = {IDENT}
        anexacao(ad, info_alvo("service_worker"))
        ad._conferir_componentes()
        if destruido:
            ad.processar({"method": "Target.targetDestroyed", "params": {"targetId": "filho"}})
        request(ad)
        entregar(ad)
        with pytest.raises(a.RecusaSessao, match="ALVO_SEM_PAUSA"):
            if final == "resultado":
                ad.resultado()
            else:
                ad.aguardar(lambda: False, ad.relogio() - 1)
        assert not any(c["method"] == "Page.navigate" for c in ad.canal.comandos)
    finally:
        ad.descartar()


@pytest.mark.parametrize("tipo", ["browser", "other"])
def test_servico_pausado_conserva_fechamento_secundario_sem_retomada(tipo):
    ad = adapter()
    try:
        anexacao(ad, {**info_alvo(tipo), "url": ""}, pausa=True)
        confirmar(ad, "pre")
        assert any(c["method"] == "Target.closeTarget" for c in ad.canal.comandos)
        assert not any(c["method"] == "Runtime.runIfWaitingForDebugger" for c in ad.canal.comandos)
        request(ad)
        entregar(ad)
        assert ad.resultado().body == BODY
    finally:
        ad.descartar()
