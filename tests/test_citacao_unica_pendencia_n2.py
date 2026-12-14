"""A escolha de uma obra não pode apagar a dúvida sobre seu dispositivo."""

import pytest

from freoa_verifica.citation import extract, parse_one


@pytest.mark.parametrize("apelidos_novos", [False, True])
def test_parse_one_nao_confirma_obra_perdendo_dispositivo_do_issue_67(apelidos_novos):
    texto = "Lei nº 6.404, de 1976 (art. 999 da LSA, § 2º)"
    citacoes = extract(texto, apelidos_novos=apelidos_novos)
    assert any(c.path == "art999" and c.confidence == "provavel" for c in citacoes)
    unica = parse_one(texto, apelidos_novos=apelidos_novos)
    assert unica is not None
    assert unica.confidence == "provavel"
    assert unica.flags


def test_parse_one_obra_sozinha_continua_exata():
    unica = parse_one("Lei nº 6.404, de 1976")
    assert unica is not None
    assert unica.path is None and unica.confidence == "exata"
