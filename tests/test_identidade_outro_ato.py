"""Task 3.5 (1.4.0 final): trava de identidade estendida.

Fixtures: páginas do Planalto e ficha da CVM são capturas reais do repositório (FIXTURES.json).
Sintéticos, só em memória e rotulados no ponto de uso: PDF da CVM com epígrafe de outra norma, página do Planalto sem
epígrafe (redirecionamento a índice) e epígrafes de ofício-circular.
"""

from __future__ import annotations

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.connectors.cvm_normas import _parse_ato_html
from freoa_verifica.identity import (
    IdentityMismatch,
    chave_oficio,
    conferir_oficio,
    declared_identity,
    validate_identity,
)
from freoa_verifica.parsers.model import ParsedDocument
from freoa_verifica.parsers.planalto import parse_planalto
from tests.fixture_util import load_fixture

CC_2002 = WorkKey("federal", "lei", "10406", 2002)


def _planalto(chave: str) -> ParsedDocument:
    return parse_planalto(load_fixture(chave))


def test_pagina_de_outro_ato_e_retida():
    # redirecionamento: a URL da Lei 10.406 serviu a página da Lei 6.404
    outra = _planalto("planalto_lei_6404_1976")
    with pytest.raises(IdentityMismatch):
        validate_identity(CC_2002, outra)
    # o ato certo continua passando
    assert validate_identity(CC_2002, _planalto("planalto_lei_10406_2002")) == CC_2002


def test_remissao_no_corpo_nao_identifica_o_ato():
    # a Lei 14.195 cita a Lei 10.406 no corpo; a epígrafe é que identifica
    lei = _planalto("planalto_lei_14195_2021")
    assert "10.406" in lei.text
    with pytest.raises(IdentityMismatch):
        validate_identity(CC_2002, lei)


def test_compilacao_errada_data_ou_ano_divergente():
    doc = _planalto("planalto_lei_10406_2002")
    with pytest.raises(IdentityMismatch):
        validate_identity(CC_2002, doc, "2003-01-10")
    with pytest.raises(IdentityMismatch):
        validate_identity(WorkKey("federal", "lei", "10406", 2001), doc)


def test_pagina_sem_epigrafe_nunca_confirma():
    # sintético: redirecionamento a página-índice, sem epígrafe de ato
    indice = ParsedDocument("planalto", "t", "Legislação - Presidência da República", None, "Índice de leis")
    assert declared_identity(indice) == (None, None)
    assert validate_identity(CC_2002, indice) is None  # identidade não demonstrada, nunca confirmada


def test_ficha_cvm_com_link_para_outra_norma():
    # real: a ficha da Resolução CVM 44 aponta para inst358, inst369, inst449, resol060 e resol216
    ficha = _parse_ato_html(load_fixture("cvm_resol_044"), base_url="https://conteudo.cvm.gov.br/legislacao/resolucoes/resol044.html")
    chave, _ = declared_identity(ficha)
    assert (chave.kind, chave.number) == ("resolucao", "44")
    # sintético: o PDF baixado do link de outra norma traz a epígrafe da 216, nunca vira texto da 44
    pdf_216 = ParsedDocument(
        "cvm_pdf", "t", "resol216.pdf",
        None, "RESOLUÇÃO CVM Nº 216, DE 29 DE JUNHO DE 2024\nEmenta.\nArt. 1º Texto.",
    )
    with pytest.raises(IdentityMismatch):
        validate_identity(WorkKey("cvm", "resolucao", "44", 2021), pdf_216)
    with pytest.raises(IdentityMismatch):
        validate_identity(chave, pdf_216)


@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("Ofício-Circular CVM/SEP nº 1/2018", ("oficio_circular", "SEP", "1", 2018)),
        ("OFÍCIO-CIRCULAR nº 01/2018-CVM/SEP", ("oficio_circular", "SEP", "1", 2018)),
        ("Ofício-Circular CVM/SMI nº 3/2020", ("oficio_circular", "SMI", "3", 2020)),
    ],
)
def test_oficio_cvm_exige_unidade_e_ano(texto, esperado):
    assert chave_oficio(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "Ofício-Circular CVM nº 1/2018",  # sem unidade
        "Ofício-Circular CVM/SEP nº 1",  # sem ano
        "Resolução CVM 80",  # não é ofício
        "",
    ],
)
def test_oficio_sem_unidade_ou_ano_nao_tem_chave(texto):
    assert chave_oficio(texto) is None


def test_oficio_de_outra_unidade_ou_ano_diverge():
    pedida = "Ofício-Circular CVM/SEP nº 1/2018"
    assert conferir_oficio("OFÍCIO-CIRCULAR nº 1/2018-CVM/SEP", pedida) is not None
    for outra in ("Ofício-Circular CVM/SMI nº 1/2018", "Ofício-Circular CVM/SEP nº 1/2019", "Ofício-Circular CVM/SEP nº 2/2018"):
        with pytest.raises(IdentityMismatch):
            conferir_oficio(outra, pedida)
    # declarado sem unidade ou sem ano: identidade não demonstrada, nunca confirmada
    assert conferir_oficio("Ofício-Circular CVM nº 1/2018", pedida) is None
    assert conferir_oficio("Ofício-Circular CVM/SEP nº 1", pedida) is None


def test_validate_identity_confronta_unidade_do_oficio_pelo_texto_pedido():
    # sintético: PDF de ofício-circular da SMI servido para pedido da SEP, mesmo número e ano
    smi = ParsedDocument("cvm_pdf", "t", "oficio.pdf", None, "OFÍCIO-CIRCULAR CVM/SMI nº 1/2018\nAssunto.\nArt. 1º Texto.")
    pedida = "Ofício-Circular CVM/SEP nº 1/2018"
    chave = WorkKey("cvm", "oficio_circular", "1", 2018)
    with pytest.raises(IdentityMismatch):
        validate_identity(chave, smi, requested_text=pedida)
    assert validate_identity(chave, smi, requested_text="Ofício-Circular CVM/SMI nº 1/2018") == declared_identity(smi)[0]


# --- Rodada 2: caminho público, remissões e formato com unidade ao final (sintéticos, só em memória) ---

CHAVE_OF = WorkKey("cvm", "oficio_circular", "1", 2018)


def _of(texto: str) -> ParsedDocument:
    return ParsedDocument("cvm_pdf", "t", "oficio.pdf", None, texto)


def _verificar_oficio(citacao: str, texto_doc: str):
    from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar

    r = MemoryResolver()
    r.add(ResolvedWork("w", CHAVE_OF, _of(texto_doc), None, "c", "0" * 64,
                       "https://conteudo.cvm.gov.br/x.pdf", "2026-10-18T00:00:00+00:00", False))
    return verificar(citacao, resolver=r, persistir=False)


@pytest.mark.parametrize(
    "texto_doc",
    [
        "OFÍCIO-CIRCULAR CVM/SMI nº 1/2018\nAssunto.\nArt. 1º Texto.",
        "OFÍCIO-CIRCULAR nº 1/2018-CVM/SMI\nAssunto.\nArt. 1º Texto.",
    ],
)
def test_caminho_publico_unidade_diferente_nao_confirma(texto_doc):
    res = _verificar_oficio("Ofício-Circular CVM/SEP nº 1/2018", texto_doc)
    assert (res.identity.status, res.identity.reason_code) == ("not_found", "IDENTIDADE_DIVERGENTE")


def test_caminho_publico_documento_sem_unidade_nao_confirma():
    res = _verificar_oficio("Ofício-Circular CVM/SEP nº 1/2018", "OFÍCIO-CIRCULAR nº 1/2018\nAssunto.\nArt. 1º Texto.")
    assert res.identity.status != "verified"
    assert res.identity.reason_code == "IDENTIDADE_NAO_DECLARADA"


def test_caminho_publico_pedido_sem_unidade_nao_confirma():
    res = _verificar_oficio("Ofício-Circular CVM nº 1/2018", "OFÍCIO-CIRCULAR CVM/SEP nº 1/2018\nAssunto.\nArt. 1º Texto.")
    assert res.identity.status != "verified"


@pytest.mark.parametrize(
    "texto_doc",
    [
        "OFÍCIO-CIRCULAR CVM/SEP nº 1/2018\nAssunto.\nArt. 1º Texto.",
        "OFÍCIO-CIRCULAR nº 01/2018-CVM/SEP\nAssunto.\nArt. 1º Texto.",
    ],
)
def test_caminho_publico_mesma_unidade_passa_pela_trava(texto_doc):
    res = _verificar_oficio("Ofício-Circular CVM/SEP nº 1/2018", texto_doc)
    assert res.identity.reason_code not in {"IDENTIDADE_DIVERGENTE", "IDENTIDADE_NAO_DECLARADA"}


@pytest.mark.parametrize("unidade_propria,remissao", [
    ("SMI", "Assunto: complementa o Ofício-Circular nº 1/2018-CVM/SEP."),
    ("SMI", "Assunto: complementa o Ofício-Circular CVM/SEP nº 1/2018."),
    ("SIN", "Assunto: altera o Ofício-Circular nº 1/2018-CVM/SEP."),
    ("SRE", "Assunto: revoga o Ofício-Circular CVM/SEP nº 1/2018."),
])
def test_remissao_nao_substitui_a_epigrafe_propria(unidade_propria, remissao):
    doc = _of(f"Ofício-Circular CVM/{unidade_propria} nº 1/2018\n{remissao}\nArt. 1º Texto.")
    pedida = "Ofício-Circular CVM/SEP nº 1/2018"
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, doc, requested_text=pedida)
    doc2 = _of(f"OFÍCIO-CIRCULAR nº 1/2018-CVM/{unidade_propria}\n{remissao}\nArt. 1º Texto.")
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, doc2, requested_text=pedida)


def test_remissao_com_unidade_nao_completa_epigrafe_sem_unidade():
    doc = _of("Ofício-Circular nº 1/2018\nAssunto: complementa o Ofício-Circular CVM/SEP nº 1/2018.\nArt. 1º Texto.")
    assert validate_identity(CHAVE_OF, doc, requested_text="Ofício-Circular CVM/SEP nº 1/2018") is None


def test_sufixo_no_documento_chega_ao_confronto():
    doc = _of("OFÍCIO-CIRCULAR nº 01/2018-CVM/SEP\nAssunto.\nArt. 1º Texto.")
    assert validate_identity(CHAVE_OF, doc, requested_text="Ofício-Circular CVM/SEP nº 1/2018") == CHAVE_OF
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, doc, requested_text="Ofício-Circular CVM/SMI nº 1/2018")


def test_oficio_sem_texto_pedido_nao_confirma():
    doc = _of("OFÍCIO-CIRCULAR CVM/SEP nº 1/2018\nAssunto.\nArt. 1º Texto.")
    assert validate_identity(CHAVE_OF, doc) is None


def test_chave_oficio_usa_a_primeira_ocorrencia():
    assert chave_oficio("Ofício-Circular CVM/SMI nº 1/2018\nAssunto: cita o Ofício-Circular nº 1/2018-CVM/SEP") == (
        "oficio_circular", "SMI", "1", 2018)


# Rodada 3: sintéticos em memória, gerados por parametrização para isolar as
# fronteiras da epígrafe, da unidade e da data; não são capturas oficiais.
@pytest.mark.parametrize("unidade", ["SMI", "SIN", "SRE"])
@pytest.mark.parametrize("remissao", [
    "Ofício-Circular CVM/SEP nº 1/2018",
    "Ofício-Circular nº 1/2018-CVM/SEP",
])
def test_r3_epigrafe_incompleta_nao_busca_substituta(unidade, remissao):
    texto = f"OFÍCIO-CIRCULAR CVM/{unidade} nº 1\nReferência: {remissao}\nPrezados, texto."
    assert chave_oficio(texto) is None
    res = _verificar_oficio("Ofício-Circular CVM/SEP nº 1/2018", texto)
    assert res.identity.status != "verified"
    assert res.identity.reason_code == "IDENTIDADE_NAO_DECLARADA"


@pytest.mark.parametrize("unidade", ["SEP/SNC", "SEP/SMI", "SEP/SRE", "SEP/SNC/SMI"])
@pytest.mark.parametrize("formato", [
    "OFÍCIO-CIRCULAR nº 1/2018-CVM/{unidade}",
    "OFÍCIO-CIRCULAR CVM/{unidade} nº 1/2018",
])
def test_r3_unidade_composta_nunca_equivale_a_unidade_simples(unidade, formato):
    texto = formato.format(unidade=unidade)
    assert chave_oficio(texto) == ("oficio_circular", unidade, "1", 2018)
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, _of(texto), requested_text="Ofício-Circular CVM/SEP nº 1/2018")
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, _of("OFÍCIO-CIRCULAR CVM/SEP nº 1/2018"), requested_text=texto)
    assert validate_identity(CHAVE_OF, _of(texto), requested_text=texto) == CHAVE_OF
    res = _verificar_oficio("Ofício-Circular CVM/SEP nº 1/2018", texto)
    assert (res.identity.status, res.identity.reason_code) == ("not_found", "IDENTIDADE_DIVERGENTE")


@pytest.mark.parametrize("epigrafe", [
    "OFÍCIO-CIRCULAR CVM/SEP nº 1/2018",
    "OFÍCIO-CIRCULAR nº 1/2018-CVM/SEP",
])
@pytest.mark.parametrize("data", ["7 de maio de 2018", "07/05/2018"])
def test_r3_oficio_confronta_data_explicita(epigrafe, data):
    doc = _of(f"{epigrafe}, de {data}\nAssunto: texto.")
    pedida = "Ofício-Circular CVM/SEP nº 1/2018"
    with pytest.raises(IdentityMismatch):
        validate_identity(CHAVE_OF, doc, "2018-05-08", requested_text=pedida)
    assert validate_identity(CHAVE_OF, doc, "2018-05-07", requested_text=pedida) == CHAVE_OF


@pytest.mark.parametrize("corpo", ["", "\nReferência: Ofício-Circular CVM/SEP nº 2/2018, de 7 de maio de 2018"])
def test_r3_data_ausente_na_epigrafe_nao_e_suprida_pelo_corpo(corpo):
    doc = _of("OFÍCIO-CIRCULAR CVM/SEP nº 1/2018" + corpo)
    assert validate_identity(CHAVE_OF, doc, "2018-05-07", requested_text="Ofício-Circular CVM/SEP nº 1/2018") is None


@pytest.mark.parametrize("texto", [
    "OFÍCIO-CIRCULAR CVM/SMI nº 1",
    "Referência: Ofício-Circular CVM/SEP nº 1/2018",
    "OFÍCIO-CIRCULAR CVM/SMI nº 1 Referência: Ofício-Circular CVM/SEP nº 1/2018",
])
def test_r3_titulo_nao_resgata_epigrafe_incompleta_ou_remissao(texto):
    doc = _of(texto)
    doc.title = "Ofício-Circular CVM/SEP nº 1/2018"
    assert validate_identity(CHAVE_OF, doc, requested_text=doc.title) is None


@pytest.mark.parametrize("unidade", ["SEP/", "SEP/S", "SEP/123", "SEP/SNC123", "SEP-SNC", "SEP.SNC"])
def test_r3_unidade_nao_suportada_nao_e_truncada(unidade):
    texto = f"OFÍCIO-CIRCULAR nº 1/2018-CVM/{unidade}"
    assert chave_oficio(texto) is None
    assert validate_identity(CHAVE_OF, _of(texto), requested_text="Ofício-Circular CVM/SEP nº 1/2018") is None


@pytest.mark.parametrize("inicio_corpo", ["Assunto: orientações", "Ementa: orientações", "Referência:", "Prezados,", "Art. 1º Texto."])
def test_r3_oficio_apos_inicio_do_corpo_nao_e_epigrafe(inicio_corpo):
    doc = _of(f"{inicio_corpo}\nOfício-Circular CVM/SEP nº 1/2018")
    assert validate_identity(CHAVE_OF, doc, requested_text="Ofício-Circular CVM/SEP nº 1/2018") is None
