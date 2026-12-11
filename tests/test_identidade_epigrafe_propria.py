"""Sintéticos em memória: gerador parametrização; propósito impedir remissão-identidade.

Controles reais usam bytes e hashes do manifesto, com gabarito manual.
"""
from html import escape

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.connectors.cvm_normas import _parse_ato_html
from freoa_verifica.identity import IdentityMismatch, declared_identity, validate_identity
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.parsers.model import ParsedDocument
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar
from tests.fixture_util import load_fixture, load_meta

CVM = WorkKey("cvm", "resolucao", "44", 2021)
LSA = WorkKey("federal", "lei", "6404", 1976)
CVM_PROPRIAS = [
    "RESOLUÇÃO CMN Nº 4.966, DE 25 DE NOVEMBRO DE 2021",
    "PORTARIA CVM/PTE Nº 10, DE 3 DE JANEIRO DE 2021",
    "OFÍCIO Nº 5/2021/CVM/SEP",
    "COMUNICADO AO MERCADO Nº 3",
    "RESOLUÇÃO CVM Nº 45, DE 31 DE AGOSTO DE 2021",
]
CVM_REMISSOES = [
    "Referência: RESOLUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021",
    "Assunto: aplicação da Resolução CVM nº 44, de 23 de agosto de 2021",
    "RESOLUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021",
]
PLANALTO_PROPRIAS = [
    "LEI N. 10.406",
    "LEI Nº 10.406, DE 10 DE JANEIRO DE 2002",
    "DECRETO Nº 9.999",
    "PORTARIA Nº 5, DE 1º DE MARÇO DE 2020",
]
PLANALTO_REMISSOES = [
    "Referência: Lei n. 6.404, de 15 de dezembro de 1976",
    "Vide Lei nº 6.404, de 15 de dezembro de 1976",
    "(Regulamenta a Lei nº 6.404, de 15 de dezembro de 1976)",
    "LEI Nº 6.404, DE 15 DE DEZEMBRO DE 1976",
]


def _doc(perfil, texto):
    if perfil == "planalto":
        return parse_planalto("<html><body>" + "".join(
            f"<p>{escape(linha)}</p>" for linha in texto.splitlines()) + "</body></html>")
    return ParsedDocument(perfil, "sintetico-parametrizacao", "arquivo.pdf", None, texto)


def _verificar(perfil, texto):
    key, citacao, url = (LSA, "Lei nº 6.404, de 15 de dezembro de 1976",
                         "https://www.planalto.gov.br/ccivil_03/leis/l6404consol.htm") if perfil == "planalto" else (
        CVM, "Resolução CVM 44/2021", "https://conteudo.cvm.gov.br/x.pdf")
    resolver = MemoryResolver()
    resolver.add(ResolvedWork("w", key, _doc(perfil, texto), None, "c", "0" * 64,
                              url, "2026-12-05T00:00:00+00:00", False))
    return verificar(citacao, resolver=resolver, persistir=False)


@pytest.mark.parametrize("propria", CVM_PROPRIAS)
@pytest.mark.parametrize("remissao", CVM_REMISSOES)
def test_matriz_cvm(propria, remissao):
    assert _verificar("cvm_pdf", f"{propria}\n{remissao}\nArt. 1º Texto.").identity.status != "verified"


@pytest.mark.parametrize("propria", PLANALTO_PROPRIAS)
@pytest.mark.parametrize("remissao", PLANALTO_REMISSOES)
def test_matriz_planalto(propria, remissao):
    assert _verificar("planalto", f"{propria}\n{remissao}\nArt. 1º Texto.").identity.status != "verified"


def test_achado1_r3_literal_cvm():
    texto = ("RESOLUÇÃO CMN Nº 4.966, DE 25 DE NOVEMBRO DE 2021\n"
             "Referência: RESOLUÇÃO CVM Nº 44, DE 2 DE AGOSTO DE 2021\nArt. 1º Texto.")
    assert _verificar("cvm_pdf", texto).identity.status != "verified"


def test_achado1_r3_literal_planalto():
    texto = ("LEI N. 10.406\nReferência: Lei n. 6.404, de 15 de dezembro de 1976\n"
             "Art. 1 Texto de outro ato.")
    assert _verificar("planalto", texto).identity.status != "verified"


@pytest.mark.parametrize("perfil", ["planalto", "cvm_pdf", "cvm_docx", "cvm_html"])
@pytest.mark.parametrize("separador", [" ", "  ", "\t", " - ", "- ", " -", "--"])
@pytest.mark.parametrize("remissao", ["", "Referência: ", "Assunto: ", "Vide ", "nua"])
def test_decreto_lei_nao_confirma_lei_interna(perfil, separador, remissao):
    epigrafe = f"DECRETO{separador}LEI N. 6.404, DE 15 DE DEZEMBRO DE 1976"
    texto = epigrafe + "\n"
    if remissao:
        texto += ("" if remissao == "nua" else remissao) + PLANALTO_REMISSOES[3] + "\n"
    texto += "Art. 1 Texto de outro ato."
    doc = _doc(perfil, texto)
    if perfil in {"cvm_docx", "cvm_html"}:
        doc.title = epigrafe
    resolver = MemoryResolver()
    resolver.add(ResolvedWork("w", LSA, doc, None, "c", "0" * 64,
                              "https://www.planalto.gov.br/ccivil_03/leis/l6404.htm",
                              "2026-12-05T00:00:00+00:00", False))
    assert verificar("Lei 6.404/1976", resolver=resolver, persistir=False).identity.status != "verified"
    declarada = declared_identity(doc)[0]
    assert declarada is None or declarada == WorkKey("federal", "decreto_lei", "6404", 1976)


@pytest.mark.parametrize("perfil", ["planalto", "cvm_pdf", "cvm_docx", "cvm_html"])
def test_decreto_lei_canonico_preserva_especie(perfil):
    epigrafe = "DECRETO-LEI N. 6.404, DE 15 DE DEZEMBRO DE 1976"
    doc = _doc(perfil, epigrafe + "\nArt. 1 Texto.")
    if perfil in {"cvm_docx", "cvm_html"}:
        doc.title = epigrafe
    key = WorkKey("federal", "decreto_lei", "6404", 1976)
    assert declared_identity(doc) == (key, "1976-12-15")
    with pytest.raises(IdentityMismatch):
        validate_identity(LSA, doc)


@pytest.mark.parametrize("perfil,epigrafe,key", [
    ("cvm_pdf", "RESOLUÇÃO CVM Nº 44, DE 23 DE\nAGOSTO DE 2021", CVM),
    ("planalto", "LEI Nº 6.404, DE 15 DE\nDEZEMBRO DE 1976", LSA),
])
def test_data_em_duas_linhas(perfil, epigrafe, key):
    assert declared_identity(_doc(perfil, epigrafe + "\nArt. 1º Texto."))[0] == key
    assert _verificar(perfil, epigrafe + "\nArt. 1º Texto.").identity.status == "verified"


@pytest.mark.parametrize("perfil,epigrafe", [
    ("cvm_pdf", "RESOLUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021"),
    ("planalto", "LEI Nº 6.404, DE 15 DE DEZEMBRO DE 1976"),
])
@pytest.mark.parametrize("prefixo", ["Referência: ", "Assunto: ", "Vide ", "(", "Texto livre ",
                                    "Cabeçalho desconhecido\n"])
def test_inicio_nao_autorizado(perfil, epigrafe, prefixo):
    assert _verificar(perfil, prefixo + epigrafe + "\n" + epigrafe).identity.status != "verified"


@pytest.mark.parametrize("perfil,epigrafe", [
    ("cvm_pdf", "RESOLUÇÃO CVM Nº 44, DE 23 DE AGOSTO DE 2021"),
    ("planalto", "LEI Nº 6.404, DE 15 DE DEZEMBRO DE 1976"),
])
def test_numero_ausente_nao_busca_remissao(perfil, epigrafe):
    assert _verificar(perfil, "RESOLUÇÃO CVM Nº\n" + epigrafe).identity.status != "verified"


def test_epigrafe_divergente_reconhecida():
    with pytest.raises(IdentityMismatch):
        validate_identity(CVM, _doc("cvm_pdf", CVM_PROPRIAS[0]))
    with pytest.raises(IdentityMismatch):
        validate_identity(LSA, _doc("planalto", PLANALTO_PROPRIAS[1]))


@pytest.mark.parametrize("perfil,primeira,segunda", [
    ("cvm_pdf", "RESOLUÇÃO CVM Nº 44, DE 23 DE", "AGOSTO DE 2021"),
    ("planalto", "LEI Nº 6.404, DE 15 DE", "DEZEMBRO DE 1976"),
])
@pytest.mark.parametrize("separador,sufixo", [("\n\n", ""), ("\n", " Referência: outra norma")])
def test_continuacao_data_estrita(perfil, primeira, segunda, separador, sufixo):
    assert _verificar(perfil, primeira + separador + segunda + sufixo).identity.status != "verified"


@pytest.mark.parametrize("perfil,propria,remissao", [
    ("cvm_pdf", "RESOLUÇÃO CVM Nº 44", CVM_REMISSOES[0]),
    ("planalto", "LEI Nº 6.404", PLANALTO_REMISSOES[0]),
])
def test_ano_data_nao_vem_da_remissao(perfil, propria, remissao):
    assert _verificar(perfil, propria + "\n" + remissao).identity.status != "verified"
    assert _verificar(perfil, propria + " " + remissao).identity.status != "verified"


@pytest.mark.parametrize("tag", ["h1", "div", "span"])
def test_texto_anterior_fora_de_paragrafo_nao_e_saltado(tag):
    doc = parse_planalto(f"<html><body><{tag}>LEI Nº 10.406</{tag}>"
                         "<p>LEI Nº 6.404, DE 15 DE DEZEMBRO DE 1976</p>"
                         "<p>Art. 1º Texto.</p></body></html>")
    resolver = MemoryResolver()
    resolver.add(ResolvedWork("w", LSA, doc, None, "c", "0" * 64,
                              "https://www.planalto.gov.br/ccivil_03/leis/l6404.htm",
                              "2026-12-05T00:00:00+00:00", False))
    assert verificar("Lei 6.404/1976", resolver=resolver, persistir=False).identity.status != "verified"


@pytest.mark.parametrize("cabecalho", ["COMISSÃO DE VALORES MOBILIÁRIOS", "COMISSAO DE VALORES MOBILIARIOS"])
def test_cabecalho_cvm_comprovado_no_docx(cabecalho):
    assert _verificar("cvm_pdf", cabecalho + "\n" + CVM_REMISSOES[2]).identity.status == "verified"
    assert _verificar("cvm_pdf", cabecalho + " Referência:\n" + CVM_REMISSOES[2]).identity.status != "verified"


# Gabarito escrito a partir das epígrafes/campos das capturas, nunca do extrator.
REAIS = [
    ("planalto_lei_10303_2001", "planalto", WorkKey("federal", "lei", "10303", 2001)),
    ("planalto_lei_10406_2002", "planalto", WorkKey("federal", "lei", "10406", 2002)),
    ("planalto_lei_14195_2021", "planalto", WorkKey("federal", "lei", "14195", 2021)),
    ("planalto_lei_14430_2022", "planalto", WorkKey("federal", "lei", "14430", 2022)),
    ("planalto_lei_6385_1976", "planalto", WorkKey("federal", "lei", "6385", 1976)),
    ("planalto_lei_6404_1976", "planalto", LSA),
    ("cvm_resol_044", "cvm_html", CVM),
    ("cvm_resol_080", "cvm_html", WorkKey("cvm", "resolucao", "80", 2022)),
    ("cvm_resol_080_page", "cvm_html", WorkKey("cvm", "resolucao", "80", 2022)),
    ("cvm_resol_160", "cvm_html", WorkKey("cvm", "resolucao", "160", 2022)),
    ("cvm_resol_175", "cvm_html", WorkKey("cvm", "resolucao", "175", 2022)),
    ("cvm_resol_044_consolid_docx", "cvm_docx", CVM),
    ("cvm_resol_080_consolid_docx", "cvm_docx", WorkKey("cvm", "resolucao", "80", 2022)),
    ("cvm_resol_160_consolid_docx", "cvm_docx", WorkKey("cvm", "resolucao", "160", 2022)),
    ("cvm_resol_175_consolid_docx", "cvm_docx", WorkKey("cvm", "resolucao", "175", 2022)),
]


@pytest.mark.parametrize("fixture,perfil,key", REAIS, ids=[r[0] for r in REAIS])
def test_captura_real_preserva_identidade(fixture, perfil, key):
    assert load_meta()[fixture]["categoria"] == "captura_real"
    raw = load_fixture(fixture)
    if perfil == "planalto":
        doc = parse_planalto(raw)
    elif perfil == "cvm_docx":
        doc = parse_cvm_docx(raw)
    else:
        doc = _parse_ato_html(raw, base_url=load_meta()[fixture]["url"])
    assert declared_identity(doc)[0] == key


# Sinteticos em memoria; gerador: parametrizacao; proposito: auditoria D5 r3.
@pytest.mark.parametrize("perfil", ["planalto", "cvm_pdf"])
@pytest.mark.parametrize("posicao", ["antes", "depois"])
@pytest.mark.parametrize("remissao", [None, "Referencia: ", "Assunto: ", "Vide ", ""])
@pytest.mark.parametrize("classe", ["alheia", "incompleta", "desconhecida"])
def test_r3_campos_bcb_nao_identificam_outro_perfil(perfil, posicao, remissao, classe):
    propria = ({"alheia": PLANALTO_PROPRIAS[1], "incompleta": "LEI N. 6.404",
                "desconhecida": "PORTARIA N. 5"} if perfil == "planalto" else
               {"alheia": CVM_PROPRIAS[0], "incompleta": "RESOLUCAO CVM N. 44",
                "desconhecida": "PORTARIA CVM/PTE N. 10"})[classe]
    campos = ("[tipo=Lei; numero=6404; data=1976-12-15; situacao=vigente]" if perfil == "planalto"
              else "[tipo=Resolucao CVM; numero=44; data=2021-08-23; situacao=vigente]")
    linhas = [campos, propria] if posicao == "antes" else [propria, campos]
    if remissao is not None:
        linhas.append(remissao + (PLANALTO_REMISSOES[-1] if perfil == "planalto" else CVM_REMISSOES[-1]))
    assert _verificar(perfil, "\n".join(linhas) + "\nArt. 1 Texto.").identity.status != "verified"


@pytest.mark.parametrize("perfil", ["planalto", "cvm_pdf", "cvm_docx", "cvm_html"])
@pytest.mark.parametrize("ano", ["2022", "22", "021", "202", "20210", "21"])
@pytest.mark.parametrize("data", ["23 DE AGOSTO DE 2021", "23/08/2021"])
def test_r3_ano_interno_conflitante_ou_malformado(perfil, ano, data):
    titulo = f"RESOLUCAO CVM N. 44/{ano}, DE {data}"
    doc = _doc(perfil, titulo + "\nArt. 1 Texto.")
    if perfil in {"cvm_docx", "cvm_html"}:
        doc.title = titulo
    resolver = MemoryResolver()
    resolver.add(ResolvedWork("w", CVM, doc, None, "c", "0" * 64,
                              "https://conteudo.cvm.gov.br/x.pdf", "2026-12-05T00:00:00+00:00", False))
    assert verificar("Resolucao CVM 44/2021", resolver=resolver, persistir=False).identity.status != "verified"
    assert declared_identity(doc) == (None, None)


@pytest.mark.parametrize("perfil", ["cvm_pdf", "cvm_docx", "cvm_html", "planalto"])
@pytest.mark.parametrize("data", ["23 DE AGOSTO DE 2021", "23/08/2021"])
def test_r3_anos_internos_concordantes(perfil, data):
    titulo = f"RESOLUCAO CVM N. 44/2021, DE {data}"
    doc = _doc(perfil, titulo)
    if perfil in {"cvm_docx", "cvm_html"}:
        doc.title = titulo
    assert declared_identity(doc) == (CVM, "2021-08-23")


@pytest.mark.parametrize("titulo", ["", "Resolucao CVM n. 44"])
@pytest.mark.parametrize("perfil", ["bcb_json", "cvm_pdf", "cvm_docx", "cvm_html", "planalto"])
def test_r3_campos_bcb_restritos_ao_perfil(perfil, titulo):
    doc = ParsedDocument(perfil, "sintetico-parametrizacao", titulo, None,
                         "[tipo=Resolucao CVM; numero=44; data=2021-08-23; situacao=vigente]")
    chave, data = declared_identity(doc)
    if perfil == "bcb_json":
        assert (chave, data) == (CVM, "2021-08-23")
    else:
        assert chave is None or chave == WorkKey("cvm", "resolucao", "44", 0)
        assert data is None


@pytest.mark.parametrize("prefixo", ["", "art. 1 da "])
@pytest.mark.parametrize("texto", [
    "[tipo=Resolucao CVM; numero=44; data=2021-08-23; situacao=vigente]\n"
    "RESOLUCAO CMN N. 4.966, DE 25 DE NOVEMBRO DE 2021",
    "RESOLUCAO CVM N. 44/2022, DE 23 DE AGOSTO DE 2021",
    "RESOLUCAO CVM N. 44/21, DE 23/08/2021",
])
def test_r3_pdf_ate_verificacao_publica(texto, prefixo):
    # PDF sintético em memória, gerado pelo helper ASCII; sem fixture nova.
    from freoa_verifica.connectors.cvm_normas import parse_pdf_direto
    from tests.test_110_pdf_real import _pdf

    linhas = texto.splitlines() + ["Art. 1 Texto."]
    doc = parse_pdf_direto(_pdf([[(600 - 20 * i, linha) for i, linha in enumerate(linhas)]]))
    assert doc.provision("art1") is not None
    resolver = MemoryResolver()
    resolver.add(ResolvedWork("w", CVM, doc, None, "c", "0" * 64,
                              "https://conteudo.cvm.gov.br/x.pdf", "2026-12-05T00:00:00+00:00", False))
    assert verificar(prefixo + "Resolucao CVM 44/2021", resolver=resolver,
                     persistir=False).identity.status != "verified"
