"""`connector_fetch(ao_responder=...)`: aviso do status da resposta que o transporte devolveu ou levantou NESTA chamada; sem o parâmetro, o
comportamento de sempre. Resposta ou falha reaproveitada da guarda não avisa. Sem rede."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest

from freoa_verifica.connectors import httputil
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.guarda import GuardaExecucao
from freoa_verifica.transport import HTTPStatusError, Response

URL = "https://exemplo.gov.br/x"


def _resposta(status: int = 200, corpo: bytes = b"{}") -> Response:
    return Response(url=URL, final_url=URL, status=status, headers={"content-type": "application/json"}, body=corpo,
                    sha256=hashlib.sha256(corpo).hexdigest(), fetched_at=datetime(2026, 12, 5, tzinfo=timezone.utc).isoformat(),
                    redirects=[], mime="application/json", size=len(corpo), content_type="application/json")


def _chamar(**extra):
    return httputil.connector_fetch(URL, hosts=frozenset({"exemplo.gov.br"}), path_prefixes=None,
                                    mimes=frozenset({"application/json"}), **extra)


def test_sem_ao_responder_nada_muda_e_o_argumento_nao_chega_ao_transporte(monkeypatch):
    vistos = []

    def padrao(url, **kw):
        vistos.append((url, kw))
        return _resposta()

    monkeypatch.setattr(httputil, "transport_fetch", padrao)
    assert _chamar(timeout=7.0).status == 200
    (url, kw), = vistos
    assert url == URL and kw["method"] == "GET" and kw["allowed_hosts"] == frozenset({"exemplo.gov.br"}) and "ao_responder" not in kw


def test_ao_responder_recebe_o_status_da_resposta_devolvida_antes_da_verificacao_de_desafio(monkeypatch):
    avisos = []
    monkeypatch.setattr(httputil, "transport_fetch", lambda url, **kw: _resposta(200))

    def verificar(resp, url, **kw):
        assert avisos == [200]  # o aviso já foi dado quando a verificação de desafio roda
    monkeypatch.setattr(httputil, "_checar_desafio", verificar)
    assert _chamar(ao_responder=avisos.append).status == 200
    assert avisos == [200]


def test_ao_responder_recebe_o_status_da_falha_de_status_antes_de_virar_unavailable(monkeypatch):
    avisos = []

    def padrao(url, **kw):
        raise HTTPStatusError(503)

    monkeypatch.setattr(httputil, "transport_fetch", padrao)
    mapear = httputil._mapear_erro

    def espiar(exc, url):
        assert avisos == [503]  # o aviso já foi dado quando a falha é mapeada (não depois)
        return mapear(exc, url)

    monkeypatch.setattr(httputil, "_mapear_erro", espiar)
    with pytest.raises(Unavailable):
        _chamar(ao_responder=avisos.append)
    assert avisos == [503]


def test_falha_que_nao_e_de_status_nao_avisa(monkeypatch):
    avisos = []

    def padrao(url, **kw):
        raise TimeoutError("prazo")

    monkeypatch.setattr(httputil, "transport_fetch", padrao)
    with pytest.raises(Unavailable):
        _chamar(ao_responder=avisos.append)
    assert avisos == []


def test_resposta_reaproveitada_da_guarda_nao_avisa(monkeypatch):
    avisos, chamadas = [], []

    def padrao(url, **kw):
        chamadas.append(url)
        return _resposta(200)

    monkeypatch.setattr(httputil, "transport_fetch", padrao)
    with GuardaExecucao().ativar():
        _chamar(ao_responder=avisos.append)
        _chamar(ao_responder=avisos.append)
    assert chamadas == [URL] and avisos == [200]  # a 2ª veio do cache: sem rede e sem aviso


def test_falha_reaproveitada_da_guarda_nao_avisa(monkeypatch):
    avisos, chamadas = [], []

    def padrao(url, **kw):
        chamadas.append(url)
        raise HTTPStatusError(503)

    monkeypatch.setattr(httputil, "transport_fetch", padrao)
    with GuardaExecucao().ativar():
        for _ in range(2):
            with pytest.raises(Unavailable):
                _chamar(ao_responder=avisos.append)
    assert chamadas == [URL] and avisos == [503]
