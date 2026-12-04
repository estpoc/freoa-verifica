"""O caminho confirmado tem de ser um dispositivo que o texto escreveu.

Citação composta ("art. 4º e art. 8º, § 2º da Lei nº 8.069/1990" saía `art4.par2`, exata) e numeral romano inválido
("inciso IIV" saía `inc5`, exata) deixam de sair `exata`; as formas usuais de citar um único dispositivo não mudam."""
import pytest

from freoa_verifica.citation import CITACAO_COMPOSTA, INCISO_NAO_CANONICO, extract

MARCAS = (CITACAO_COMPOSTA, INCISO_NAO_CANONICO)


def _com_caminho(texto):
    return [(c.work.number, c.path, c.confidence, [f for f in c.flags if f in MARCAS]) for c in extract(texto) if c.path]


@pytest.mark.parametrize("texto, caminho", [
    ("art. 4º e art. 8º, § 2º da Lei nº 8.069/1990", "art4.par2"),
    ("art. 4º e art. 8º, § 2º, do Código Civil", "art4.par2"),
    ("art. 4º e art. 8º da Lei nº 8.069/1990", "art4"),  # saía só metade do que foi citado
    # mesmo artigo, dispositivos distintos: o inciso II sumia e o inciso I saía verified (D5 r2)
    ("art. 109, inciso I e art. 109, inciso II da Lei nº 6.404/1976", "art109.inc1"),
    ("art. 4º, § 1º e art. 4º, § 2º da Lei nº 8.069/1990", "art4.par1"),
    # repetição literal: recusa em excesso aceita (fail-closed)
    ("art. 4º e art. 4º da Lei nº 8.069/1990", "art4"),
])
def test_citacao_composta_nunca_sai_exata(texto, caminho):
    cites = _com_caminho(texto)
    assert cites and all(c[2] == "provavel" for c in cites), cites
    assert cites[0][1] == caminho and CITACAO_COMPOSTA in cites[0][3]


@pytest.mark.parametrize("texto, caminho", [
    ("art. 109, inciso IIV do capítulo V da Lei nº 6.404/1976", "art109.inc5"),
    ("art. 88, inciso IIV, alínea v da Lei nº 8.069/1990", "art88.inc5.ali-v"),
    ("art. 88, inciso IIV do Anexo V da Lei nº 8.069/1990", "anexo-v/art88.inc5"),
    ("art. 88, inciso IIV-A da Lei nº 8.069/1990", "art88.inc5-A"),
    ("art. 88, inciso IIII-A da Lei nº 8.069/1990", "art88.inc4-A"),
    ("art. 88, inciso IIV da Lei nº 8.069/1990", "art88.inc5"), ("art. 88, IIII, da Lei nº 8.069/1990", "art88.inc4"),
    ("art. 5º, VIIII, da Constituição Federal", "art5.inc9"), ("art. 37, inciso IIX, da Constituição Federal", "art37.inc10"),
])
def test_inciso_em_romano_nao_canonico_nunca_sai_exata(texto, caminho):
    cites = _com_caminho(texto)
    assert cites and all(c[2] == "provavel" for c in cites), cites
    assert cites[0][1] == caminho and INCISO_NAO_CANONICO in cites[0][3]


@pytest.mark.parametrize("texto, esperado", [
    ("art. 88, V, da Lei nº 8.069/1990", [("8069", "art88.inc5")]),
    ("art. 5º, LXXVIII, da Constituição Federal", [("1988", "art5.inc78")]),
    ("art. 5º, inciso LXXVIII, da Constituição Federal", [("1988", "art5.inc78")]),
    ("arts. 3º e 4º da Lei nº 8.069/1990", [("8069", "art3"), ("8069", "art4")]),
    ("§ 2º do art. 8º da Lei nº 8.069/1990", [("8069", "art8.par2")]),
    ("art. 8º, § 2º, da Lei nº 8.069/1990", [("8069", "art8.par2")]),
    ("art. 5º, § 2º, da Lei nº 9.784/1999", [("9784", "art5.par2")]),
    ("art. 1º, § 1º, I, a, da Lei nº 6.404/1976", [("6404", "art1.par1.inc1.ali-a")]),
    ("o inciso II do art. 137 da Lei das S.A.", [("6404", "art137.inc2")]),
    ("inciso I do caput do art. 16 da Lei nº 6.404/1976", [("6404", "art16.caput.inc1")]),
    ("art. 37, XXI, da CF, c/c art. 3º da Lei nº 8.666/1993", [("1988", "art37.inc21"), ("8666", "art3")]),
    ("art. 186 do Código Civil", [("10406", "art186")]), ("ART. 186 DO CÓDIGO CIVIL", [("10406", "art186")]),
    ("art. 3º, I, da LC 123/2006", [("123", "art3.inc1")]),  # "LC" e "CIVIL" são só letras de numeral romano
    ("art. 2º, parágrafo único, V, da Lei nº 9.784/1999", [("9784", "art2.parunico.inc5")]),
    ("art. 9º, IV-A, da Lei nº 9.394/1996", [("9394", "art9.inc4-A")]),
    ("art. 150, VI, alínea c, da Constituição Federal", [("1988", "art150.inc6.ali-c")]),
    ("ART. 150, VI, C, DA CONSTITUIÇÃO FEDERAL", [("1988", "art150.inc6.ali-c")]),  # alínea em maiúsculas não é inciso
    ("alínea c do inciso VI do art. 150 da Constituição Federal", [("1988", "art150.inc6.ali-c")]),
    # o trecho da citação é só o do segundo artigo: o caminho é o que o texto escreveu para ele
    ("art. 4º ou art. 8º, inciso II, da Lei nº 8.069/1990", [("8069", "art8.inc2")]),
])
def test_citacao_de_um_dispositivo_bem_escrita_continua_exata(texto, esperado):
    cites = _com_caminho(texto)
    assert [(c[0], c[1]) for c in cites] == esperado and all(c[2] == "exata" and not c[3] for c in cites), cites


@pytest.mark.parametrize("texto", [
    "art. 4º e art. 8º da Lei nº 8.069/1990", "art. 4º e art. 8º, § 2º da Lei nº 8.069/1990",
    "art. 88, inciso IIV da Lei nº 8.069/1990",
])
def test_fachada_pede_conferencia_em_vez_de_confirmar(tmp_path, monkeypatch, texto):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path) as svc:
        r = svc.verificar_citacao(texto)
    assert r["identity"]["reason_code"] == "ASSOCIACAO_REQUER_CONFERENCIA", r["identity"]
