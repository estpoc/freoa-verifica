"""DOCX sintético em memória: gerador zipfile/XML; propósito: epígrafe própria.

Capturas reais são carregadas sem alteração e conferidas pelo hash do manifesto.
"""
import hashlib
import io
import zipfile
from html import escape

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.identity import declared_identity
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar
from tests.fixture_util import load_fixture, load_meta

CVM = WorkKey("cvm", "resolucao", "44", 2021)
TITULO = "RESOLUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021"
PROPRIAS = [
    "RESOLUÇÃO CMN Nº 4.966, DE 25 DE NOVEMBRO DE 2021",
    "RESOLUÇÃO BCB Nº 44, DE 23 DE AGOSTO DE 2021",
    "PORTARIA Nº 10, DE 3 DE JANEIRO DE 2021",
    "PORTARIA CVM/PTE Nº 10, DE 3 DE JANEIRO DE 2021",
    "COMUNICADO AO MERCADO Nº 3",
    "OFÍCIO Nº 5/2021/CVM/SEP",
    "RESOLUÇÃO CVM Nº 45, DE 31 DE AGOSTO DE 2021",
    "INSTRUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021",
    "RESOLUÇÃO CVM Nº",
    "RESOLUÇÃO CVM Nº 44/2022, DE 23 DE AGOSTO DE 2021",
]
REMISSOES = [
    None,
    "Referência: " + TITULO,
    "Assunto: aplicação da Resolução CVM nº 44, de 23 de agosto de 2021",
    TITULO,
]


def _docx(linhas):
    return _docx_xml(''.join(
        f'<w:p><w:r><w:t>{escape(linha)}</w:t></w:r></w:p>'
        for linha in linhas))


def _docx_xml(corpo):
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>' + corpo
           + '</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))
    return buf.getvalue()


def _verificar(raw, key=CVM, citacao="Resolução CVM 44/2021", meta=None):
    doc = parse_cvm_docx(raw)
    meta = meta or {}
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        "w", key, doc, None, "c", hashlib.sha256(raw).hexdigest(),
        meta.get("url", "https://conteudo.cvm.gov.br/sintetico.docx"),
        meta.get("capturado_em", "2026-12-12T00:00:00+00:00"), False,
    ))
    return doc, verificar(citacao, resolver=resolver, persistir=False)


def _recusar(propria, remissao):
    linhas = [propria] + ([] if remissao is None else [remissao])
    doc, resultado = _verificar(_docx(linhas + ["Art. 1º Texto de outro ato."]))
    assert resultado.identity.status != "verified"
    return doc


@pytest.mark.parametrize("propria", PROPRIAS)
@pytest.mark.parametrize("remissao", REMISSOES, ids=["ausente", "referencia", "assunto", "nua"])
def test_matriz_recusa(propria, remissao):
    _recusar(propria, remissao)


def test_reproducao_cmn_com_linha_nua():
    _recusar(PROPRIAS[0], TITULO)


def test_reproducao_portaria_com_linha_nua():
    _recusar(PROPRIAS[2], TITULO)


@pytest.mark.parametrize("linhas", [
    [TITULO],
    ["", "COMISSÃO DE VALORES MOBILIÁRIOS", TITULO],
    ["RESOLUÇÃO CVM Nº 44, DE 23 DE", "AGOSTO DE 2021"],
])
def test_epigrafe_propria_verifica(linhas):
    doc, resultado = _verificar(_docx(linhas + ["Art. 1º Texto."]))
    assert declared_identity(doc)[0] == CVM
    assert resultado.identity.status == "verified"


def test_r4_nao_pula_paragrafo_vazio_na_data():
    doc, resultado = _verificar(_docx([
        "RESOLUÇÃO CVM Nº 44, DE 23 DE", "", "AGOSTO DE 2021",
        "Art. 1º Texto.",
    ]))
    assert resultado.identity.status != "verified"
    assert doc.title == ""
    assert declared_identity(doc) == (None, None)


VAZIOS_XML = [
    '<w:p/>',
    '<w:p><w:pPr><w:keepNext/></w:pPr></w:p>',
    '<w:p><w:r><w:br/></w:r></w:p>',
    '<w:p><w:r><w:tab/></w:r></w:p>',
    '<w:p><w:r><w:t/></w:r></w:p>',
    '<w:p><w:r><w:t xml:space="preserve"> \t </w:t></w:r></w:p>',
]


@pytest.mark.parametrize("vazio", VAZIOS_XML,
                         ids=["p", "propriedades", "quebra", "tab", "t", "espacos"])
@pytest.mark.parametrize("quantidade", [1, 2, 5, 20])
def test_r4_preserva_intervalos_xml(vazio, quantidade):
    corpo = ('<w:p><w:r><w:t>RESOLUÇÃO CVM Nº 44, DE 23 DE</w:t></w:r></w:p>'
             + vazio * quantidade
             + '<w:p><w:r><w:t>AGOSTO DE 2021</w:t></w:r></w:p>'
             + f'<w:p><w:r><w:t>{TITULO}</w:t></w:r></w:p>'
             + '<w:p><w:r><w:t>Art. 1º Texto.</w:t></w:r></w:p>')
    doc, resultado = _verificar(_docx_xml(corpo))
    assert resultado.identity.status != "verified"
    assert doc.title == ""
    assert declared_identity(doc) == (None, None)


def test_vazios_preservam_ementa_e_corpo():
    corpo = (f'<w:p><w:r><w:t>{TITULO}</w:t></w:r></w:p>'
             + '<w:p/>' * 65
             + '<w:p><w:r><w:t>Dispõe sobre exemplo.</w:t></w:r></w:p>'
             + '<w:p><w:r><w:t>Art. 1º Texto.</w:t></w:r></w:p>')
    doc, resultado = _verificar(_docx_xml('<w:p/>' * 65 + corpo))
    controle, _ = _verificar(_docx([
        TITULO, 'Dispõe sobre exemplo.', 'Art. 1º Texto.',
    ]))
    assert resultado.identity.status == "verified"
    assert doc.ementa == controle.ementa == 'Dispõe sobre exemplo.'
    assert doc.text == controle.text
    assert doc.provisions == controle.provisions


@pytest.mark.parametrize("propria", [PROPRIAS[2], PROPRIAS[4], PROPRIAS[8]])
def test_nao_reconhecida_ou_incompleta_tem_titulo_vazio(propria):
    doc = _recusar(propria, TITULO)
    assert doc.title == ""
    assert declared_identity(doc) == (None, None)


REAIS = [
    ("cvm_resol_044_consolid_docx", CVM, "Resolução CVM 44/2021"),
    ("cvm_resol_080_consolid_docx", WorkKey("cvm", "resolucao", "80", 2022), "Resolução CVM 80/2022"),
    ("cvm_resol_160_consolid_docx", WorkKey("cvm", "resolucao", "160", 2022), "Resolução CVM 160/2022"),
    ("cvm_resol_175_consolid_docx", WorkKey("cvm", "resolucao", "175", 2022), "Resolução CVM 175/2022"),
]


@pytest.mark.parametrize("fixture,key,citacao", REAIS)
def test_captura_real_preserva_chave(fixture, key, citacao):
    meta = load_meta()[fixture]
    assert meta["categoria"] == "captura_real"
    doc, resultado = _verificar(load_fixture(fixture), key, citacao, meta)
    assert declared_identity(doc)[0] == key
    assert resultado.identity.status == "verified"
