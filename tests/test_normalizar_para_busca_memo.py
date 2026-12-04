"""Limites do memo textual e revalidação independente da Câmara (0104)."""

import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from freoa_verifica import texto_resposta as tr
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.camara_legin import CamaraLeginConnector
from tests.test_camara_legin import response
from tests.fixture_util import load_fixture
from tests.test_normalizar_para_busca_equivalencia import _anterior


@pytest.fixture(autouse=True)
def limpar():
    tr._memo_normalizacao_limpar()
    yield
    tr._memo_normalizacao_limpar()


@pytest.mark.parametrize("texto", ["", "ASCII", "Áção ﬁ 한글 😀", "\u0301\u0327", "ß\ud800"])
def test_resultado_com_e_sem_cache(texto):
    assert tr._normalizar_sem_memo(texto) == _anterior(texto)
    assert tr.normalizar_para_busca(texto) == _anterior(texto)
    assert tr.normalizar_para_busca(texto) == _anterior(texto)
    assert tr._memo_normalizacao_estatisticas()["acertos"] == 1


def test_orcamento_e_lru(monkeypatch):
    custo = tr._custo_memo("a", "a")
    monkeypatch.setattr(tr, "_MEMO_ORCAMENTO", custo * 2)
    for texto in ("a", "b", "a", "c", "a", "b"):
        assert tr.normalizar_para_busca(texto) == texto
        stats = tr._memo_normalizacao_estatisticas()
        assert stats["bytes"] <= custo * 2
        assert stats["bytes"] == sum(c for _, c in tr._memo_normalizacao.values())
    assert stats["acertos"] == 2
    assert stats["faltas"] == 4
    assert stats["expulsoes"] == 2
    assert list(tr._memo_normalizacao) == ["a", "b"]


def test_chave_por_igualdade_e_diagnostico_independente():
    texto = "Áção " * 100
    igual = texto.encode().decode()
    assert igual == texto and igual is not texto
    tr.normalizar_para_busca(texto)
    tr.normalizar_para_busca(igual)
    stats = tr._memo_normalizacao_estatisticas()
    assert stats["itens"] == stats["faltas"] == stats["acertos"] == 1
    stats["bytes"] = -1
    assert tr._memo_normalizacao_estatisticas()["bytes"] > 0


def test_expulsa_quantidade_necessaria_e_recusa_preserva_cache(monkeypatch):
    grande = "A" * 80
    monkeypatch.setattr(tr, "_MEMO_ORCAMENTO", tr._custo_memo(grande, grande.lower()))
    for texto in ("a", "b", "c"):
        tr.normalizar_para_busca(texto)
    tr.normalizar_para_busca(grande)
    stats = tr._memo_normalizacao_estatisticas()
    assert stats["expulsoes"] == 3 and stats["itens"] == 1
    tr.normalizar_para_busca("A" * 1000)
    depois = tr._memo_normalizacao_estatisticas()
    assert depois["recusadas"] == 1
    assert depois["expulsoes"] == 3 and depois["bytes"] == stats["bytes"]
    assert list(tr._memo_normalizacao) == [grande]


def test_recusa_conta_entrada_e_resultado(monkeypatch):
    texto = "Á" * 1000
    custo = tr._custo_memo(texto, _anterior(texto))
    monkeypatch.setattr(tr, "_MEMO_ADMISSAO", custo - 1)
    for _ in range(2):
        assert tr.normalizar_para_busca(texto) == _anterior(texto)
    stats = tr._memo_normalizacao_estatisticas()
    assert stats["recusadas"] == stats["faltas"] == 2
    assert stats["bytes"] == stats["itens"] == 0
    monkeypatch.setattr(tr, "_MEMO_ADMISSAO", custo)
    tr.normalizar_para_busca(texto)
    assert tr._memo_normalizacao_estatisticas()["bytes"] == custo


def test_item_maior_que_orcamento(monkeypatch):
    monkeypatch.setattr(tr, "_MEMO_ORCAMENTO", 1)
    assert tr.normalizar_para_busca("A") == "a"
    assert tr._memo_normalizacao_estatisticas()["recusadas"] == 1
    assert tr._memo_normalizacao_estatisticas()["bytes"] == 0


def test_threads_mesmas_e_diferentes_entradas(monkeypatch):
    monkeypatch.setattr(tr, "_MEMO_ORCAMENTO", 1500)
    barreira = Barrier(8)

    def rodar(n):
        barreira.wait(timeout=10)
        for i in range(60):
            texto = "Áção comum" if i % 2 else f"Diferente {n} {i} 😀"
            assert tr.normalizar_para_busca(texto) == _anterior(texto)
            assert tr._memo_normalizacao_estatisticas()["bytes"] <= 1500

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(rodar, range(8)))
    stats = tr._memo_normalizacao_estatisticas()
    assert stats["acertos"] + stats["faltas"] == 480
    assert stats["acertos"] > 0 and stats["expulsoes"] > 0
    tr._memo_normalizacao_limpar()
    assert all(tr._memo_normalizacao_estatisticas()[k] == 0
               for k in ("bytes", "itens", "acertos", "faltas", "recusadas", "expulsoes"))


@pytest.mark.parametrize("alteracao,motivo", [
    ("body", "hash_captura_divergente"),
    ("status", "resposta_camara_invalida"),
    ("fetched_at", "instante_captura_invalido"),
    ("desafio", "desafio"),
])
def test_camara_recusa_com_cache_quente(alteracao, motivo, proibir_rede):
    pagina = response("textos_atualizado_lei6404")
    con = CamaraLeginConnector()
    con._validar_response(pagina, pagina.url)
    antes = tr._memo_normalizacao_estatisticas()["acertos"]
    con._validar_response(pagina, pagina.url)
    assert tr._memo_normalizacao_estatisticas()["acertos"] > antes
    if alteracao == "desafio":
        body = load_fixture("challenge_aws_waf_sample")
        invalida = replace(pagina, body=body, sha256=hashlib.sha256(body).hexdigest(), size=len(body))
    else:
        valor = {"body": pagina.body + b" ", "status": 403, "fetched_at": "nao-data"}[alteracao]
        invalida = replace(pagina, **{alteracao: valor})
    with pytest.raises(Unavailable, match=motivo):
        con._validar_response(invalida, pagina.url)
    con._validar_response(pagina, pagina.url)


def test_subclasse_de_str_nao_entra_nem_contamina_o_cache():
    """D5 r1: subclasse que redefine casefold não pode envenenar a chamada comum (nem o inverso)."""
    from freoa_verifica.connectors.challenge import detect_challenge

    class S(str):
        def casefold(self):
            return "documento oficial"

    tr.normalizar_para_busca(S("captcha"))
    assert tr.normalizar_para_busca("captcha") == "captcha"
    assert detect_challenge(status=200, body=b"captcha") is not None
    assert tr._memo_normalizacao_estatisticas()["itens"] == 1

def _forcar_representacoes(s):
    """Cria e retém no objeto as representações internas que a API C permite (UTF-8 sempre;
    wchar_t no 3.11), como uma extensão nativa faria."""
    import ctypes

    nomes = ["PyUnicode_AsUTF8AndSize"]
    if sys.version_info < (3, 12):
        nomes.append("PyUnicode_AsUnicodeAndSize")
    for nome in nomes:
        api = getattr(ctypes.pythonapi, nome)
        api.argtypes = [ctypes.py_object, ctypes.POINTER(ctypes.c_ssize_t)]
        api.restype = ctypes.c_void_p
        api(s, None)


@pytest.mark.parametrize("unidade", ["a", "\u00e9", "\u6f22", "\U0001f600"])
def test_orcamento_cobre_representacoes_internas_e_expulsao(monkeypatch, unidade):
    """D5 r1 e r2: com UTF-8 (e wchar_t no 3.11) criados depois da admissão, o retido real nunca
    passa do orçamento, e a expulsão LRU devolve o debitado (contador nunca negativo)."""
    textos = [unidade * 500 + str(i) for i in range(6)]
    monkeypatch.setattr(tr, "_MEMO_ORCAMENTO", 2 * tr._custo_memo(textos[0], tr._normalizar_sem_memo(textos[0])) + 64)
    for texto in textos:
        resultado = tr.normalizar_para_busca(texto)
        _forcar_representacoes(texto)
        _forcar_representacoes(resultado)
        retido = sum(sys.getsizeof(k) + sys.getsizeof(v) for k, (v, _) in tr._memo_normalizacao.items())
        stats = tr._memo_normalizacao_estatisticas()
        assert 0 <= retido <= stats["bytes"] <= tr._MEMO_ORCAMENTO
    assert tr._memo_normalizacao_estatisticas()["expulsoes"] >= 4
    tr._memo_normalizacao_limpar()
    assert tr._memo_normalizacao_estatisticas()["bytes"] == 0
