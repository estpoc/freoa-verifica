"""Regressões 5 MiB: CDP sintético gerado aqui; fixture real intacta, sem rede."""

import hashlib
import io
import json
from pathlib import Path
import tracemalloc

import pytest

from freoa_verifica import transport as t
from freoa_verifica.assistida import automatizada as n
from freoa_verifica.assistida.ambiente import RecusaSessao
from freoa_verifica.assistida.cdp import CanalPipe
from freoa_verifica.connectors.base import Unavailable
from tests.test_navegador_0098 import URL, adapter, entregar, request


def executar_no_pipe(corpo):
    ad = adapter()
    canal = CanalPipe(io.BytesIO(), io.BytesIO(), ad.sessao)
    processar = ad.processar

    def pelo_pipe(obj):
        canal._enfileirar(json.dumps(obj).encode("utf-8"))
        with canal.receber() as mensagem:
            processar(mensagem)

    ad.processar = pelo_pipe
    try:
        request(ad)
        entregar(ad, body=corpo, headers={"Content-Type": "text/html"})
        return ad.resultado()
    finally:
        ad.descartar()


@pytest.mark.parametrize("origem", ["codigo_civil", "5mb"])
def test_documento_atravessa_pipe_e_resultado(tmp_path, monkeypatch, origem):
    if origem == "codigo_civil":
        corpo = (Path(__file__).parent / "fixtures/planalto_lei_10406_2002.html").read_bytes()
    else:
        arquivo = tmp_path / "sintetico.html"
        arquivo.write_bytes(b"<html><body>" + b"a" * (5 * 1024**2 - 26) + b"</body></html>")
        corpo = arquivo.read_bytes()
        assert len(corpo) == 5 * 1024**2
    monkeypatch.setattr(n, "executar", lambda *a, **kw: executar_no_pipe(corpo))
    resposta = t.capturar_navegador(URL, home=tmp_path)
    assert resposta.body == corpo
    assert resposta.sha256 == hashlib.sha256(corpo).hexdigest()


def test_acima_do_teto_recusa_com_token():
    corpo = b"<html>" + b"a" * (11 * 1024**2) + b"</html>"
    with pytest.raises(RecusaSessao, match="^[A-Z][A-Z0-9_]{0,95}$"):
        executar_no_pipe(corpo)


@pytest.mark.parametrize("mensagem", [
    "MEMORIA_ASSISTIDA_EXCEDIDA", "dados privados / segredo", "A" * 96,
    "A" * 97, "", "abc", "1ABC", "ABC\n", "ÁBC",
])
def test_codigo_interno_so_token(tmp_path, monkeypatch, mensagem):
    def falhar(*args, **kwargs):
        raise t.RespostaInvalida(mensagem)

    monkeypatch.setattr(n, "executar", falhar)
    with pytest.raises(Unavailable) as erro:
        t.capturar_navegador(URL, home=tmp_path)
    assert erro.value.reason == "RespostaInvalida"
    assert erro.value.categoria == "resposta_inesperada"
    esperado = {"modo": "navegador_automatizado"}
    if mensagem in {"MEMORIA_ASSISTIDA_EXCEDIDA", "A" * 96}:
        esperado["codigo_interno"] = mensagem
    assert erro.value.evidencia == esperado


@pytest.mark.parametrize("exc,reason,categoria", [
    (RecusaSessao("DESAFIO_NAVEGADOR"), "DESAFIO_NAVEGADOR", "ambiental_desafio"),
    (RecusaSessao("RECUSA_FONTE"), "RECUSA_FONTE", "resposta_inesperada"),
    (RecusaSessao("texto privado"), "RESPOSTA_NAVEGADOR_INESPERADA", "resposta_inesperada"),
    (OSError("TOKEN_PRIVADO"), "OSError", "resposta_inesperada"),
    (ValueError("TOKEN_PRIVADO"), "ValueError", "resposta_inesperada"),
    (t.TooLarge("TAMANHO_ASSISTIDO_EXCEDIDO"), "TooLarge", "resposta_inesperada"),
], ids=["desafio", "recusa", "recusa_livre", "os", "value", "too_large"])
def test_fachada_mantem_reason_categoria(tmp_path, monkeypatch, exc, reason, categoria):
    def falhar(*args, **kwargs):
        raise exc

    monkeypatch.setattr(n, "executar", falhar)
    with pytest.raises(Unavailable) as erro:
        t.capturar_navegador(URL, home=tmp_path)
    assert (erro.value.reason, erro.value.categoria) == (reason, categoria)
    esperado = {"modo": "navegador_automatizado"}
    if isinstance(exc, t.TooLarge):
        esperado["codigo_interno"] = "TAMANHO_ASSISTIDO_EXCEDIDO"
    assert erro.value.evidencia == esperado


@pytest.mark.parametrize("raw", [
    b'{"x":[' + b"0," * 100_000 + b"0]}",
    b'{"x":' + b"[" * 100 + b"0" + b"]" * 100 + b"}",
    b"{" + b'"x":{},' * 10_000 + b'"x":{}}',
    json.dumps({"x": "a" * 100_000 + "\U0001f600"}).encode(),
    json.dumps({"x": "\u4141" * 100_000}, ensure_ascii=False).encode("utf-16-le"),
], ids=["denso", "aninhado", "chaves_repetidas", "unicode", "utf16"])
def test_pico_json_cabe_na_reserva(raw):
    ad = adapter()
    canal = CanalPipe(io.BytesIO(), io.BytesIO(), ad.sessao)
    canal._enfileirar(raw)
    tracemalloc.start()
    try:
        if b"\0" in raw:
            with pytest.raises(RecusaSessao, match="^MENSAGEM_CDP_INVALIDA$"):
                canal.receber()
            assert ad.sessao._encerrada
            return
        mensagem = canal.receber()
        _, pico = tracemalloc.get_traced_memory()
        assert pico <= mensagem.reserva
        with mensagem:
            pass
    finally:
        tracemalloc.stop()
        ad.descartar()


def test_json_denso_recusado_antes_de_loads(monkeypatch):
    ad = adapter()
    canal = CanalPipe(io.BytesIO(), io.BytesIO(), ad.sessao)
    canal._enfileirar(b'{"x":[' + b"0," * 2_000_000 + b"0]}")
    monkeypatch.setattr(json, "loads", lambda *a: pytest.fail("alocou JSON denso"))
    try:
        with pytest.raises(RecusaSessao, match="MEMORIA_ASSISTIDA_EXCEDIDA"):
            canal.receber()
    finally:
        ad.descartar()


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"])
def test_d5_codificacao_nao_utf8_nao_escapa_contagem(encoding, monkeypatch):
    # D5: aspas escapadas intercaladas com NUL escondiam a lista do scanner.
    raw = ('{"x":["\\\"",' + '1e1,' * 500_000 + '0]}').encode(encoding)
    ad = adapter()
    canal = CanalPipe(io.BytesIO(), io.BytesIO(), ad.sessao)
    canal._enfileirar(raw)
    monkeypatch.setattr(json, "loads", lambda *a: pytest.fail("decoder nao UTF-8"))
    try:
        with pytest.raises(RecusaSessao, match="^MENSAGEM_CDP_INVALIDA$"):
            canal.receber()
        assert ad.sessao._encerrada
    finally:
        ad.descartar()


def test_resultado_sem_orcamento_recusa_token_e_libera():
    ad = adapter()
    try:
        request(ad)
        entregar(ad)
        extra = 64 * 1024**2 - ad.sessao._memoria
        ad.sessao.reservar(extra)
        with pytest.raises(RecusaSessao, match="^MEMORIA_ASSISTIDA_EXCEDIDA$"):
            ad.resultado()
        ad.sessao.liberar(extra)
    finally:
        ad.descartar()


def test_aninhamento_excessivo_encerra_e_libera():
    ad = adapter()
    canal = CanalPipe(io.BytesIO(), io.BytesIO(), ad.sessao)
    antes = ad.sessao._memoria
    canal._enfileirar(b'{"x":' + b"[" * 129 + b"0" + b"]" * 129 + b"}")
    try:
        with pytest.raises(RecusaSessao, match="^MENSAGEM_CDP_INVALIDA$"):
            canal.receber()
        assert ad.sessao._encerrada
        assert ad.sessao._memoria == antes
    finally:
        ad.descartar()
