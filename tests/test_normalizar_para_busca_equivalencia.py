"""Equivalência integral com o translate anterior à decisão 0104."""

import unicodedata
from pathlib import Path

import pytest

from freoa_verifica import texto_resposta
from freoa_verifica.texto_resposta import normalizar_para_busca


def _anterior(texto: str) -> str:
    base = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", texto).casefold())
    remover = {ord(c): None for c in set(base) if unicodedata.combining(c)}
    return base.translate(remover) if remover else base


@pytest.mark.parametrize("inicio", range(0, 0x110000, 4096), ids=lambda n: f"U+{n:06X}")
def test_todos_os_pontos_nao_substitutos(inicio):
    texto = "".join(chr(n) for n in range(inicio, inicio + 4096) if not 0xD800 <= n <= 0xDFFF)
    assert normalizar_para_busca(texto) == _anterior(texto)


@pytest.mark.parametrize("texto", ["", "ASCII 0123 []^-\\", "漢字😀", "\u034f\ufe0f"])
def test_sem_combinantes_nao_usa_regex(texto, monkeypatch):
    esperado = _anterior(texto)

    def proibido(*args, **kwargs):
        pytest.fail("entrada sem combinantes não deve usar regex")

    monkeypatch.setattr(texto_resposta.re, "sub", proibido)
    assert normalizar_para_busca(texto) == esperado


def test_so_combinantes():
    texto = "".join(chr(n) for n in range(0x110000) if unicodedata.combining(chr(n)))
    # Alguns combinantes se transformam no casefold; o oráculo decide o resultado.
    assert normalizar_para_busca(texto) == _anterior(texto)


@pytest.mark.parametrize("texto", ["ﬁ", "Ǆ", "Å", "ḉ", "한글각", "Å\u0327\u0301"])
def test_decomposicao(texto):
    assert normalizar_para_busca(texto) == _anterior(texto)


def test_metacaracteres_e_vizinhos_dos_combinantes():
    metacaracteres = r"[]\^-.*+?{}()|$&~# "
    # Metacaracteres não têm combining != 0 nas bases Unicode atuais; preservá-los
    # ao lado dos combinantes e seus vizinhos detecta remoções por classe indevida.
    for n in range(1, 0x10FFFF):
        if unicodedata.combining(chr(n)):
            texto = metacaracteres + chr(n - 1) + chr(n) + chr(n + 1) + metacaracteres
            assert normalizar_para_busca(texto) == _anterior(texto), f"U+{n:06X}"


_FIXTURES = Path(__file__).parent / "fixtures"
_HTML = sorted(p for p in _FIXTURES.rglob("*") if p.suffix.lower() in {".html", ".htm"})
assert _HTML, "fixtures HTML ausentes"


@pytest.mark.parametrize("arquivo", _HTML, ids=lambda p: p.relative_to(_FIXTURES).as_posix())
@pytest.mark.parametrize("encoding", ["utf-8", "latin-1"])
def test_htmls(arquivo, encoding):
    texto = arquivo.read_bytes().decode(encoding, errors="replace")
    assert normalizar_para_busca(texto) == _anterior(texto)
