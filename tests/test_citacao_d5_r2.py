"""Resíduos de listas e caixa mista não autorizam confirmar outro dispositivo."""

from itertools import product

import pytest

from freoa_verifica.citation import (
    CITACAO_COMPOSTA,
    INCISO_NAO_CANONICO,
    extract,
    parse_one,
)


@pytest.mark.parametrize("lista", [
    "I e II", "II e III", "II, III", "I, II e III", "I, II, III, IV",
    "II-A e III-B", "II e inciso III",
])
@pytest.mark.parametrize("rotulo", ["inciso", "inc.", "INCISO", "incisos", ""])
def test_lista_com_rotulo_compartilhado_requer_conferencia(lista, rotulo):
    texto = f"art. 62, {rotulo} {lista}, alínea a, da Lei 6.404/1976"
    cites = extract(texto)
    assert cites
    assert all(c.confidence == "provavel" for c in cites)
    assert all(CITACAO_COMPOSTA in c.flags for c in cites)
    assert parse_one(texto).confidence == "provavel"


ROMANOS_MISTOS = [
    "".join(letras) for letras in product(*[(c, c.lower()) for c in "LXXVIII"])
    if not ("".join(letras).isupper() or "".join(letras).islower())
]


@pytest.mark.parametrize("romano", ["iI", "Ii", *ROMANOS_MISTOS])
@pytest.mark.parametrize("rotulo", ["inciso", "inc.", "INCISO", ""])
def test_romano_misto_descartado_requer_conferencia(romano, rotulo):
    texto = f"art. 109, {rotulo} {romano}, da Lei 6.404/1976"
    cites = extract(texto)
    assert cites
    assert all(c.confidence == "provavel" for c in cites)
    assert all(INCISO_NAO_CANONICO in c.flags for c in cites)
    assert parse_one(texto).confidence == "provavel"


@pytest.mark.parametrize("letra", list("ivxlcdmIVXLCDMabz"))
@pytest.mark.parametrize("cadeia", [
    "{letra}, alínea a", "{letra}, al. b", "{letra}, ALÍNEA C",
    "alínea a, {letra}", "alínea a e alínea {letra}",
    "'{letra}', alínea a", "{letra}, b",
])
def test_alineas_concorrentes_nao_confirmam_primeira(letra, cadeia):
    texto = f"art. 100, I, {cadeia.format(letra=letra)}, da Lei 6.404/1976"
    cites = extract(texto)
    assert cites
    assert all(c.confidence == "provavel" for c in cites)
    assert all(CITACAO_COMPOSTA in c.flags for c in cites)
    assert parse_one(texto).confidence == "provavel"


@pytest.mark.parametrize("alinea", ["C", "c", "alínea c", "al. c", "'c'"])
def test_alinea_unica_preserva_confianca(alinea):
    cite = parse_one(f"art. 100, I, {alinea}, da Lei 6.404/1976")
    assert (cite.path, cite.confidence) == ("art100.inc1.ali-c", "exata")
