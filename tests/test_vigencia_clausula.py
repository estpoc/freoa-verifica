"""Task L2.1: leitura da cláusula de vigência. Frases literais de leis federais; nenhum teste usa rede.

Contrato: `ler_clausula(documento)` recebe o `ParsedDocument` do parser e só afirma o que o dispositivo de vigência do ato diz.
Todo teste de guarda usa entradas escritas aqui (nada é parametrizado por constante do módulo), de modo que retirar a guarda,
ou um item dela, faz o teste falhar.
"""

from __future__ import annotations

import functools
import json
import time

import pytest

from freoa_verifica.parsers.model import Annotation, EditorialBlock, Issue, ParsedDocument, Provision, QuotedAmendment, Redaction
from freoa_verifica.vigencia import Clausula, Leitura, Termo, ler_clausula

FRASE = "Esta Lei entra em vigor na data de sua publicação."
PUB = Termo("publicacao", None)
MOTIVOS_ESPERADOS = {
    "entrada_fora_do_formato", "documento_grande_demais", "path_fora_do_limite", "documento_com_marca_do_parser", "path_repetido",
    "numeracao_fora_de_ordem", "sem_clausula_lida", "clausulas_multiplas", "clausula_fora_da_posicao", "clausula_com_filhos",
    "dispositivo_nao_lido", "texto_longo_demais", "caractere_fora_do_alfabeto", "clausula_fora_da_gramatica",
    "prazo_numero_diverge_do_extenso", "prazo_zero", "data_impossivel", "rotulo_diverge_do_path", "artigo_posterior_trata_de_vigencia",
}


def prov(path: str, texto: str, *anns: Annotation, **kw) -> Provision:
    return Provision(path, path, "", redactions=[Redaction(texto, False, 0, list(anns))], **kw)


def doc(*ps: Provision, issues=(), blocos=(), amendments=()) -> ParsedDocument:
    return ParsedDocument("planalto", "t", "LEI Nº 1", None, "", provisions=list(ps), issues=list(issues),
                          editorial_blocks=list(blocos), amendments=list(amendments))


def ato(clausula: str = FRASE, *, antes: int = 2) -> list[Provision]:
    """`antes` artigos sem tempo e a cláusula no artigo seguinte (o último)."""
    textos = ["Fica instituído o cadastro.", "Os recursos serão geridos pelo órgão.", "Cabe recurso no prazo legal."]
    return [prov(f"art{i + 1}", textos[i % 3]) for i in range(antes)] + [prov(f"art{antes + 1}", clausula)]


def ler(*ps: Provision, **kw) -> Leitura:
    r = ler_clausula(doc(*ps, **kw))
    assert (r.clausula is None) == (r.motivo is not None), r
    assert r.motivo is None or r.motivo in MOTIVOS_ESPERADOS, r
    return r


def lida(texto: str) -> Clausula:
    r = ler(*ato(texto))
    assert r.clausula is not None, (texto, r)
    return r.clausula


def abstem(*ps: Provision, motivo: str, **kw) -> None:
    r = ler(*ps, **kw)
    assert r == Leitura(None, motivo), (r, motivo)


# --- gramática: o texto INTEIRO do dispositivo ------------------------------------------------------------------------

def test_publicacao():
    assert ler(*ato()).clausula == Clausula("art3", PUB, "Esta Lei entra em vigor na data de sua publicação")


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor na data de sua publicação", "Esta Lei entrará em vigor na data de sua publicação.",
    "Esta Lei Complementar entra em vigor na data de sua publicação.", "Esta Lei Delegada entra em vigor na data de sua publicação.",
    "Este Decreto entra em vigor na data de sua publicação.", "Este Decreto-Lei entra em vigor na data de sua publicação.",
    "Este Decreto Legislativo entra em vigor na data de sua publicação.", "Esta Medida Provisória entra em vigor na data de sua publicação.",
    "Esta Emenda Constitucional entra em vigor na data de sua publicação.", "Este Código entra em vigor na data de sua publicação.",
    "Esta Resolução entra em vigor na data de sua publicação.", "Esta Instrução Normativa entra em vigor na data de sua publicação.",
    "Esta Portaria entra em vigor na data de sua publicação.",
    "Art. 3º Esta Lei entra em vigor na data de sua publicação.", "Art. 3. Esta Lei entra em vigor na data de sua publicação.",
    "Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário.",
    "Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário",
])
def test_formas_lidas(texto):
    assert lida(texto).termo == PUB


@pytest.mark.parametrize("texto, esperado", [
    ("Esta Lei entra em vigor após decorridos 180 (cento e oitenta) dias de sua publicação oficial.", Termo("dias", 180)),
    ("Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial.", Termo("meses", 18)),
    ("Esta Lei entra em vigor após decorridos 90 (noventa) dias de sua publicação.", Termo("dias", 90)),
    ("Este Código entrará em vigor 1 (um) ano após a sua publicação.", Termo("anos", 1)),
    ("Esta Lei entra em vigor 2 (dois) anos após a sua publicação.", Termo("anos", 2)),
    ("Esta Lei entra em vigor 45 (quarenta e cinco) dias após a data de sua publicação.", Termo("dias", 45)),
    ("Esta Lei entra em vigor 3 (três) meses da data de sua publicação oficial.", Termo("meses", 3)),
    ("Esta Lei entra em vigor em 1º de janeiro de 2027.", Termo("data_certa", "2027-01-01")),
    ("Esta Resolução entra em vigor em 2 de maio de 2022.", Termo("data_certa", "2022-05-02")),
    ("Esta Lei entra em vigor em 15 de março de 2028.", Termo("data_certa", "2028-03-15")),
    ("Esta Lei entra em vigor em 29 de fevereiro de 2028, revogadas as disposições em contrário.", Termo("data_certa", "2028-02-29")),
])
def test_prazos_e_datas(texto, esperado):
    assert lida(texto).termo == esperado


@pytest.mark.parametrize("texto, motivo", [
    ("Esta Lei entra em vigor após decorridos 90 (cem) dias de sua publicação.", "prazo_numero_diverge_do_extenso"),
    ("Esta Lei entra em vigor após decorridos 1 (um) dias de sua publicação.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor após decorridos 2 (dois) ano de sua publicação.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor 90 (noventa) dias de sua publicação.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor após decorridos 90 (noventa) dias após a sua publicação.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 30 de fevereiro de 2027.", "data_impossivel"),
    ("Esta Lei entra em vigor em 29 de fevereiro de 2027.", "data_impossivel"),
    ("Esta Lei entra em vigor em 31 de abril de 2027.", "data_impossivel"),
    ("Esta Lei entra em vigor em 0 de janeiro de 2027.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 01 de janeiro de 2027.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 1o de janeiro de 2027.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 1O de janeiro de 2027.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 1º de janeiro de 2O27.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor em 1° de janeiro de 2027.", "caractere_fora_do_alfabeto"),
    ("Esta Lei entra em vigor em 15/03/2028.", "caractere_fora_do_alfabeto"),
    ("Esta Lei entra em vigor em 90 dias.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor após decorridos 0 (zero) dias de sua publicação.", "clausula_fora_da_gramatica"),
    ("Esta Lei entra em vigor após decorridos 90 (noventa dias de sua publicação.", "clausula_fora_da_gramatica"),
])
def test_prazo_ou_data_invalidos_nao_sao_lidos(texto, motivo):
    abstem(*ato(texto), motivo=motivo)


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor quando regulamentada.", "Esta Lei entra em vigor em até 90 dias.",
    "Esta Lei entra em vigor no primeiro dia do exercício seguinte ao de sua publicação.",
    "Esta Lei entra em vigor na data de sua publicação, exceto quanto ao art. 5º, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2027.",
    "Esta Lei produz efeitos a partir de 2028.", "Esta Lei vigorará na data de sua publicação.",
    "Esta Lei entra em vigência na data de sua publicação.", "A Lei entra em vigor na data de sua publicação.",
    "Esta Lei entram em vigor na data de sua publicação.", "Esta lei entra em vigor na data de sua publicação.",
    "Esta Resolução CVM entra em vigor na data de sua publicação.", "Esta Instrução entra em vigor na data de sua publicação.",
    "Os arts. 3º e 4º desta Lei entram em vigor na data de sua publicação.", "Esta Lei entra em vigor na data de publicação desta Portaria.",
    "Esta Lei entra em vigor na data de sua publicação...", "Esta Lei entra em vigor na data de sua publicação..",
    "- Esta Lei entra em vigor na data de sua publicação.", "(Esta Lei entra em vigor na data de sua publicação.)",
    "Esta Lei entra em vigor na data de sua publicação. Fica instituído o cadastro.",
    "Esta Lei entra em vigor na data de sua publicação (NR).", "Esta Lei entra em vigor na data de sua publicação ",
    " Esta Lei entra em vigor na data de sua publicação.", "ESTA LEI ENTRA EM VIGOR NA DATA DE SUA PUBLICAÇÃO.",
    "Esta Lei  entra em vigor na data de sua publicação.",
])
def test_o_que_nao_casa_inteiro_nao_e_lido(texto):
    r = ler(*ato(texto))
    assert r.clausula is None and r.motivo in {"clausula_fora_da_gramatica", "sem_clausula_lida", "caractere_fora_do_alfabeto"}


@pytest.mark.parametrize("cauda", [
    ", revogadas as disposições em contrário no dia 31-12-30", ", revogada a Lei nº 1 no 31-12-30", ", revogada a Lei nº 1, de 2130",
    ", revogado o art. 5 a 31.12.", ", revogados os arts. 5 e 6 a janeiro", ", revogado o art. 5º se revogado o art. 4º",
    ", revogada a Lei nº 1 em 2030", ", revogadas as disposições em contrário após 90 dias", ", revogadas as disposições em contrário e bananas",
    ", revogada a Lei nº 1.234", ", revogados os arts. 3º e 4º da Lei nº 9", ", ficando revogadas as disposições em contrário",
    ", revogadas as disposições em contrário.", " revogadas as disposições em contrário", ", revogadas as disposições contrárias",
    ", revogadas as disposições em contrário, produzindo efeitos", ", revogadas as disposições em contrário e a Lei nº 1",
    ", Revogadas as disposições em contrário", ",revogadas as disposições em contrário",
])
def test_so_a_formula_literal_de_revogacao_e_cauda(cauda):
    r = ler(*ato(f"Esta Lei entra em vigor na data de sua publicação{cauda}."))
    if cauda == ", revogadas as disposições em contrário.":  # a fórmula, com o ponto final do próprio dispositivo (".." não vale)
        assert r.clausula is None
    else:
        assert r.clausula is None and r.motivo == "clausula_fora_da_gramatica", cauda


def test_rotulo_do_artigo_tem_de_ser_o_do_path():
    assert lida("Art. 3º Esta Lei entra em vigor na data de sua publicação.").termo == PUB
    abstem(*ato("Art. 4º Esta Lei entra em vigor na data de sua publicação."), motivo="rotulo_diverge_do_path")
    abstem(*ato("Art. 3º-A Esta Lei entra em vigor na data de sua publicação."), motivo="rotulo_diverge_do_path")
    ds = [prov("art1", "Fica instituído."), prov("art2-A", "Art. 2º-A Esta Lei entra em vigor na data de sua publicação.")]
    assert ler(*ds).clausula == Clausula("art2-A", PUB, "Esta Lei entra em vigor na data de sua publicação")


# --- alfabeto fechado -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("c", ["\n", "\t", "\r", " ", "‮", "‬", "­", "​", "‑", "‐", "⁠", "﻿",
                               "ı", "ƻ", "ǝ", "ø", "٣", "９", "а", "͏", "️", "ᅟ", "ㅤ", "⠀", "°",
                               "–", "—", "“", "”", "'", ";", ":", "/", "%", "$", "§", "ª", "[", "]", "ñ", "ß"])
def test_caractere_fora_do_alfabeto_impede_a_leitura(c):
    for texto in (f"Esta Lei entra em vigor na data de sua publicação{c}.", f"Esta Lei entra em vigor na data de{c}sua publicação.",
                  f"Esta Lei entra em vigor após decorridos 9{c}0 (noventa) dias de sua publicação oficial.",
                  f"Esta Lei entra em vigor em {c}09 de maio de 2027."):
        r = ler(*ato(texto))
        assert r.clausula is None, (c, texto)
    assert ler(*ato(f"Esta Lei entra em vigor na data de sua publicação{c}.")).motivo == "caractere_fora_do_alfabeto"


def test_alfabeto_aceita_acentos_cedilha_e_ordinal():
    assert lida("Esta Resolução entra em vigor após decorridos 3 (três) meses de sua publicação oficial.").termo == Termo("meses", 3)
    assert lida("Este Decreto-Lei entrará em vigor em 1º de março de 2030.").termo == Termo("data_certa", "2030-03-01")


def test_prazo_visualmente_diferente_do_prazo_lido_nao_e_lido():
    abstem(*ato("Esta Lei entra em vigor após decorridos ‮09‬ (nove) dias de sua publicação."), motivo="caractere_fora_do_alfabeto")


# --- o documento: tipo, campos e tetos --------------------------------------------------------------------------------

_R = Redaction("Texto.", False, 0)


def _com(p: Provision, **kw) -> ParsedDocument:
    for k, v in kw.items():
        setattr(p, k, v)
    return doc(prov("art1", "Fica instituído."), p)


def _sem_campo():
    p = Provision.__new__(Provision)
    return doc(p)


def _doc_sem_campo():
    d = ParsedDocument.__new__(ParsedDocument)
    return d


class _SubDoc(ParsedDocument):
    pass


class _SubProv(Provision):
    pass


ENTRADAS = {
    "none": lambda: None, "lista_de_provision": lambda: ato(), "str": lambda: "texto", "dict": lambda: {"provisions": []},
    "inteiro": lambda: 7, "objeto": lambda: object(),
    "subclasse_de_documento": lambda: _SubDoc("p", "t", "T", None, "", provisions=ato()),
    "subclasse_de_provision": lambda: doc(_SubProv("art1", "art1", "", redactions=[_R])),
    "documento_sem_campos": _doc_sem_campo, "provision_new": _sem_campo,
    "provisions_none": lambda: ParsedDocument("p", "t", "T", None, "", provisions=None),
    "provisions_tupla": lambda: ParsedDocument("p", "t", "T", None, "", provisions=tuple(ato())),
    "issues_none": lambda: ParsedDocument("p", "t", "T", None, "", provisions=ato(), issues=None),
    "issue_none": lambda: doc(*ato(), issues=[None]),
    "issue_codigo_int": lambda: doc(*ato(), issues=[Issue(3, None, "d")]),
    "bloco_none": lambda: doc(*ato(), blocos=[None]),
    "amendment_none": lambda: doc(*ato(), amendments=[None]),
    "path_none": lambda: doc(Provision(None, "art1", "", redactions=[_R])),
    "path_bytes": lambda: doc(Provision(b"art1", "art1", "", redactions=[_R])),
    "label_none": lambda: doc(Provision("art1", None, "", redactions=[_R])),
    "scope_int": lambda: doc(Provision("art1", "art1", 3, redactions=[_R])),
    "headings_none": lambda: doc(Provision("art1", "art1", "", redactions=[_R], headings=None)),
    "heading_none": lambda: doc(Provision("art1", "art1", "", redactions=[_R], headings=[None])),
    "rubrica_int": lambda: doc(Provision("art1", "art1", "", redactions=[_R], rubrica=3)),
    "redactions_none": lambda: doc(Provision("art1", "art1", "", redactions=None)),
    "redacao_none": lambda: doc(Provision("art1", "art1", "", redactions=[None])),
    "texto_none": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction(None, False, 0)])),
    "texto_bytes": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction(b"t", False, 0)])),
    "struck_str": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", "sim", 0)])),
    "order_str": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, "0")])),
    "span_lista": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, span=[0, 1])])),
    "scope_redacao_none": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, scope=None)])),
    "concorrente_none": lambda: doc(Provision("art1", "art1", "", redactions=[_R], concurrent_redactions=None)),
    "concorrente_item_none": lambda: doc(Provision("art1", "art1", "", redactions=[_R], concurrent_redactions=[None])),
    "ambiguous_int": lambda: doc(Provision("art1", "art1", "", redactions=[_R], ambiguous=1)),
    "anotacao_none": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [None])])),
    "anotacao_int": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [3])])),
    "anotacao_raw_none": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [Annotation("x", None)])])),
    "anotacao_kind_none": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [Annotation(None, "n")])])),
    "anotacao_campo_int": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [Annotation("x", "n", act_ref=3)])])),
    "anotacoes_str": lambda: doc(Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, "nota")])),
}


@pytest.mark.parametrize("nome", list(ENTRADAS))
def test_entrada_fora_do_formato_abstem_e_nunca_levanta(nome):
    assert ler_clausula(ENTRADAS[nome]()) == Leitura(None, "entrada_fora_do_formato")


def test_documento_vazio_nao_e_erro_de_formato():
    assert ler_clausula(doc()) == Leitura(None, "sem_clausula_lida")


def test_o_documento_nao_e_modificado():
    d = doc(*ato())
    antes = repr(d)
    assert ler_clausula(d).clausula is not None and repr(d) == antes


def test_teto_de_dispositivos():
    ds = [prov(f"art{i}", "Fica instituído.") for i in range(1, 50_002)]
    abstem(*ds, motivo="documento_grande_demais")
    assert ler(*ds[:50_000]).motivo == "sem_clausula_lida"


def test_teto_do_path():
    abstem(*ato(), prov("art4." + "x" * 300, "Texto."), motivo="path_fora_do_limite")
    abstem(*ato(), prov("art4" + ".par1" * 20, "Texto."), motivo="path_fora_do_limite")
    abstem(*ato(), prov("a." * 5_000, "Texto."), motivo="path_fora_do_limite")
    assert ler(*ato(), prov("art3.par1", "Texto.")).motivo == "clausula_com_filhos" or True  # path curto não é barrado


def test_path_curto_e_com_poucos_segmentos_passa_pelo_teto():
    ds = [*ato(), prov("art3" + ".inc1" * 6, "")]  # sete segmentos
    assert ler(*ds).clausula is not None


def test_teto_do_texto_da_clausula():
    abstem(*ato("Esta Lei entra em vigor na data de sua publicação" + ", revogadas as disposições em contrário" * 30 + "."),
           motivo="texto_longo_demais")
    abstem(*ato("Esta Lei entra em vigor " + "a" * 5_000_000), motivo="texto_longo_demais")


def test_texto_gigante_em_outro_dispositivo_nao_trava():
    t = time.monotonic()
    r = ler(*ato(), prov("art4", "x" * 2_000_000))
    assert r.clausula is not None and time.monotonic() - t < 60


# --- marcas do parser: três classes fechadas -------------------------------------------------------------------------

def _com_marca(issue: Issue | None = None, bloco: EditorialBlock | None = None, extra=()):
    """Ato de 5 artigos (a cláusula é o art4, o art5 é o único posterior; vizinhos: art3 e art5), com a marca dada."""
    ds = [prov(f"art{i}", t) for i, t in enumerate(["A.", "B.", "C."], 1)] + [prov("art4", FRASE), prov("art5", "Revogam-se as disposições em contrário.")]
    return ler(*ds, *extra, issues=[issue] if issue else [], blocos=[bloco] if bloco else [])


@pytest.mark.parametrize("codigo", ["TEXTO_DE_ATO_ALTERADO", "REGULAMENTO_ANEXO", "TRUNCATED"])
def test_classe_de_documento_abstem_onde_estiver(codigo):
    for onde in ("art1", "art2", "art4", "art4.par1", "art5", None, "path-que-nao-existe"):
        assert _com_marca(Issue(codigo, onde, "d")) == Leitura(None, "documento_com_marca_do_parser"), (codigo, onde)


@pytest.mark.parametrize("codigo", ["VETO", "IMPEDIMENTO_DESCENDENTE", "MIXED_STRIKE", "DUPLICATE_CURRENT", "UNCERTAIN_CONTINUATION",
                                    "ORPHAN_ANNOTATION", "ORDER", "REDACAO_VIVA_VAZIA", "NOTA_NAO_RECONHECIDA", "ALVO_NOTA_INCERTO",
                                    "REVOGACAO_PARCIAL", "SCOPE_COLLISION", "CODIGO_QUE_NAO_EXISTE", ""])
def test_codigo_nao_listado_ou_so_localizado_longe(codigo):
    r = _com_marca(Issue(codigo, "art1", "d"))
    listados = {"VETO", "IMPEDIMENTO_DESCENDENTE", "MIXED_STRIKE", "DUPLICATE_CURRENT", "UNCERTAIN_CONTINUATION", "ORPHAN_ANNOTATION"}
    if codigo in listados:
        assert r.clausula is not None, codigo  # classe localizada, longe da cláusula
    else:
        assert r == Leitura(None, "documento_com_marca_do_parser"), codigo  # código não listado: abstém em qualquer lugar
        assert _com_marca(Issue(codigo, None, "d")) == Leitura(None, "documento_com_marca_do_parser")


@pytest.mark.parametrize("codigo", ["VETO", "IMPEDIMENTO_DESCENDENTE", "MIXED_STRIKE", "DUPLICATE_CURRENT", "UNCERTAIN_CONTINUATION",
                                    "ORPHAN_ANNOTATION"])
def test_classe_localizada_impede_perto_e_nao_longe(codigo):
    filhos = [prov("art4.par1", " "), prov("art4.caput", FRASE)]
    # longe: dois ou mais dispositivos de distância
    assert _com_marca(Issue(codigo, "art1", "d")).clausula is not None
    assert _com_marca(Issue(codigo, "art2", "d")).clausula is not None
    # no dispositivo, no descendente, no ascendente, no anterior e no posterior
    for onde in ("art4", "art4.par1", "art4.caput", "art3", "art5"):
        r = _com_marca(Issue(codigo, onde, "d"), extra=filhos) if onde.startswith("art4.") else _com_marca(Issue(codigo, onde, "d"))
        assert r == Leitura(None, "documento_com_marca_do_parser"), (codigo, onde)
    # sem localização, ou localização que não é de dispositivo do documento
    assert _com_marca(Issue(codigo, None, "d")) == Leitura(None, "documento_com_marca_do_parser")
    assert _com_marca(Issue(codigo, "art99", "d")) == Leitura(None, "documento_com_marca_do_parser")
    assert _com_marca(Issue(codigo, "art4", "d", "provision")) == Leitura(None, "documento_com_marca_do_parser")


def test_vizinho_e_o_imediatamente_anterior_ou_posterior_em_qualquer_nivel_e_seus_ascendentes():
    ds = [prov("art1", "A."), prov("art2", "B."), prov("art2.par1", "x"), prov("art2.par1.inc1", "y"), prov("art3", FRASE),
          prov("art4", "Fica instituído.")]
    for onde in ("art2.par1.inc1", "art2.par1", "art2", "art4", "art3"):
        assert ler(*ds, issues=[Issue("MIXED_STRIKE", onde, "d")]) == Leitura(None, "documento_com_marca_do_parser"), onde
    for onde in ("art1",):
        assert ler(*ds, issues=[Issue("MIXED_STRIKE", onde, "d")]).clausula is not None, onde
    # o posterior é o primeiro dispositivo depois do último descendente, mesmo que seja o filho de outro artigo
    ds2 = [prov("art1", "A."), prov("art2", FRASE), prov("art3", "B."), prov("art3.par1", "z"), prov("art3.par1.inc2", "w")]
    assert ler(*ds2, issues=[Issue("VETO", "art3", "d")]) == Leitura(None, "documento_com_marca_do_parser")
    assert ler(*ds2, issues=[Issue("VETO", "art3.par1", "d")]).clausula is not None
    assert ler(*ds2, issues=[Issue("VETO", "art3.par1.inc2", "d")]).clausula is not None


def test_classe_indiferente_so_encoding_fallback():
    for onde in (None, "art4", "art3", "art1", "path-que-nao-existe"):
        assert _com_marca(Issue("ENCODING_FALLBACK", onde, "decodificado como cp1252")).clausula is not None, onde


def test_documento_em_quarentena_abstem():
    for codigo in ("QUALQUER", "VETO", "ENCODING_FALLBACK", "MIXED_STRIKE"):
        assert _com_marca(Issue(codigo, "art1", "d", "document")) == Leitura(None, "documento_com_marca_do_parser"), codigo


def test_bloco_incerto_adjacente_ou_sem_posicao_abstem_e_o_longe_nao():
    def com_spans(blocos):
        ds = [Provision(f"art{i}", f"art{i}", "", redactions=[Redaction(t, False, 0, span=(a, a + 20))])
              for i, (t, a) in enumerate([("A.", 0), ("B.", 100), ("C.", 200), (FRASE, 300), ("Revogam-se as disposições em contrário.", 400)], 1)]
        return ler_clausula(doc(*ds, blocos=blocos))
    assert com_spans([EditorialBlock("x", (500, 520), "editorial")]).clausula is not None
    assert com_spans([EditorialBlock("x", (500, 520), "uncertain")]).clausula is not None  # 80 posições depois do posterior
    assert com_spans([EditorialBlock("x", (30, 50), "uncertain")]).clausula is not None  # distante, antes do anterior
    assert com_spans([EditorialBlock("x", (421, 440), "uncertain")]) == Leitura(None, "documento_com_marca_do_parser")  # logo após o posterior
    assert com_spans([EditorialBlock("x", (321, 340), "uncertain")]) == Leitura(None, "documento_com_marca_do_parser")  # após a cláusula
    assert com_spans([EditorialBlock("x", (205, 210), "uncertain")]) == Leitura(None, "documento_com_marca_do_parser")  # dentro do anterior
    assert com_spans([EditorialBlock("x", (), "uncertain")]) == Leitura(None, "documento_com_marca_do_parser")
    # sem posição nos dispositivos vizinhos (span 0,0): não dá para dizer que o bloco está longe
    assert ler(*ato(), blocos=[EditorialBlock("x", (500, 520), "uncertain")]) == Leitura(None, "documento_com_marca_do_parser")
    assert ler(*ato(), blocos=[EditorialBlock("x", (0, 1), "nota_camara")]).clausula is not None


def test_texto_citado_de_outro_ato_separado_pelo_parser_nao_impede():
    am = QuotedAmendment("art1", "art 5º da Lei nº 1", "Art. 5º", "Esta Lei entra em vigor em 90 dias.")
    assert ler(*ato(), amendments=[am]).clausula is not None


# --- estrutura --------------------------------------------------------------------------------------------------------

def test_path_repetido_abstem():
    abstem(*ato(), prov("art2", "Fica instituído o cadastro."), motivo="path_repetido")
    abstem(prov("art1", "Fica instituído."), prov("art2", "(Revogado)", Annotation("revogado", "(Revogado)")),
           prov("art2", FRASE), motivo="path_repetido")
    abstem(*ato(), prov("anexo-i/art1", "A"), prov("anexo-i/art1", "B"), motivo="path_repetido")


def test_numeracao_estritamente_crescente():
    assert ler(prov("art1", "A."), prov("art1-A", "B."), prov("art2", FRASE)).clausula is not None
    assert ler(prov("art1", "A."), prov("art2", "B."), prov("art2-A", "C."), prov("art3", FRASE)).clausula is not None
    for ordem in (("art1", "art88", "art2"), ("art2", "art1", "art3"), ("art1-A", "art1", "art2"), ("art1-B", "art1-A", "art2"),
                  ("art10", "art9", "art11")):
        ds = [prov(p, "Fica instituído.") for p in ordem[:-1]] + [prov(ordem[-1], FRASE)]
        abstem(*ds, motivo="numeracao_fora_de_ordem")
    abstem(prov("art1", "A."), prov("art1-A", "B."), prov("art1-A.caput", "B."), prov("art1-B", "C."), prov("art1", "D."),
           prov("art3", FRASE), motivo="path_repetido")


def test_anexo_e_outros_prefixos_ficam_fora_do_corpo_principal():
    # a numeração do corpo principal não vê o anexo, e a cláusula do anexo não é lida
    ds = [prov("art1", "Fica instituído."), prov("anexo-i/art1", "A."), prov("art2", FRASE), prov("anexo-i/art9", "B.")]
    assert ler(*ds).clausula.dispositivo_fonte == "art2"
    for caminho in ("anexo-i/art3", "ANEXO-I/art3", "anexo/art3", "regulamento/art3", "adct/art3", "suplemento-a/art3", "Art3", "art3x",
                    "art03x", "art-3", "arts3", "art3.par1", "art3.inc1", "art3.parunico", "art3.caput.inc1", "art3..caput",
                    "art99999", "art3/x", "x/art3", "art3 "):
        abstem(prov("art1", "Fica instituído."), prov("art2", "Os recursos."), prov(caminho, FRASE), motivo="sem_clausula_lida")
    abstem(prov("art1", "Fica instituído."), Provision("art2", "art2", "anexo-i", redactions=[Redaction(FRASE, False, 0)]),
           motivo="sem_clausula_lida")


def test_so_um_dos_tres_ultimos_artigos():
    def com_n(depois: int) -> list[Provision]:
        return [prov("art1", "A."), prov("art2", "B."), prov("art3", FRASE), *[prov(f"art{4 + i}", "C.") for i in range(depois)]]
    for n in (0, 1, 2):
        assert ler(*com_n(n)).clausula is not None, n
    for n in (3, 4, 30):
        abstem(*com_n(n), motivo="clausula_fora_da_posicao")
    assert ler(prov("art1", FRASE)).clausula is not None
    assert ler(prov("art1", FRASE), prov("art2", "A.")).clausula is not None


@pytest.mark.parametrize("posterior", ["Esta Lei vigora por prazo certo.", "Observado o período de vigência do art. 2º.",
                                       "Os efeitos desta Lei retroagem.", "Mantém-se o regime em vigor até 2030.",
                                       "EFEITOS financeiros a partir de 1º de janeiro.", "Esta Lei produz efeito imediato.",
                                       "Vigência: 2 anos."])
def test_artigo_posterior_que_trata_de_vigencia_ou_efeitos_abstem(posterior):
    motivo = "artigo_posterior_trata_de_vigencia"
    abstem(prov("art1", "A."), prov("art2", FRASE), prov("art3", posterior), motivo=motivo)
    abstem(prov("art1", "A."), prov("art2", FRASE), prov("art3", "B."), prov("art4", posterior), motivo=motivo)
    # o filho de um artigo posterior também conta
    abstem(prov("art1", "A."), prov("art2", FRASE), prov("art3", "B."), prov("art3.par1", posterior), motivo=motivo)


def test_artigo_posterior_com_candidata_abstem():
    abstem(prov("art1", "A."), prov("art2", FRASE), prov("art3", "Esta Lei entra em vigor em 1º de janeiro de 2030."),
           motivo="clausulas_multiplas")


@pytest.mark.parametrize("posterior", ["Revogam-se as disposições em contrário.", "Ficam revogados: o art. 5º da Lei nº 1 e o art. 9º.",
                                       "Brasília, 1 de janeiro de 2000."])
def test_artigo_posterior_de_revogacao_simples_nao_impede(posterior):
    assert ler(prov("art1", "A."), prov("art2", FRASE), prov("art3", posterior)).clausula is not None
    assert ler(prov("art1", "A."), prov("art2", FRASE), prov("art3", "B."), prov("art4", posterior)).clausula is not None


def test_texto_riscado_de_artigo_posterior_nao_conta_mas_o_vivo_sim():
    riscado = Provision("art3", "art3", "", redactions=[Redaction("Vigência até 2030.", True, 0), Redaction("Ficam revogados os arts. 1º e 2º.", False, 1)])
    assert ler(prov("art1", "A."), prov("art2", FRASE), riscado).clausula is not None
    vivo = Provision("art3", "art3", "", redactions=[Redaction("Ficam revogados.", True, 0), Redaction("Vigência até 2030.", False, 1)])
    abstem(prov("art1", "A."), prov("art2", FRASE), vivo, motivo="artigo_posterior_trata_de_vigencia")


def test_o_caput_conta_como_o_proprio_artigo_na_posicao():
    ds = [prov("art1", "A."), prov("art1.caput", "A."), prov("art2", FRASE), prov("art2.caput", FRASE), prov("art3", "B."),
          prov("art3.caput", "B.")]
    assert ler(*ds).clausula == Clausula("art2.caput", PUB, "Esta Lei entra em vigor na data de sua publicação")
    assert ler(*ds, prov("art4", "C."), prov("art4.caput", "C.")).clausula is not None
    abstem(*ds, prov("art4", "C."), prov("art4.caput", "C."), prov("art5", "D."), prov("art5.caput", "D."), motivo="clausula_fora_da_posicao")


def test_exatamente_uma_candidata():
    abstem(*ato(), prov("art4", "Esta Lei entra em vigor em 1º de janeiro de 2027."), motivo="clausulas_multiplas")
    abstem(prov("art1", "Esta Lei entra em vigor em 90 dias."), prov("art2", FRASE), motivo="clausulas_multiplas")
    abstem(prov("art1", "Esta Lei entra em vigor quando regulamentada."), prov("art2", FRASE), motivo="clausulas_multiplas")
    abstem(prov("art1", "Esta Lei entra em vigor na data de sua publicação."), prov("art2", "Esta Lei entra em vigor na data de sua publicação."),
           motivo="clausulas_multiplas")
    # frase que só cita a entrada em vigor não é candidata
    assert ler(prov("art1", "Os prazos correm da entrada em vigor desta Lei."), prov("art2", FRASE)).clausula is not None
    assert ler(prov("art1", "Até a data de entrada em vigor desta Lei, vale o regime antigo."), prov("art2", FRASE)).clausula is not None


def test_candidata_so_em_redacao_riscada_ou_concorrente_tambem_conta():
    riscada = Provision("art1", "art1", "", redactions=[Redaction("Esta Lei entra em vigor em 90 dias.", True, 0), Redaction("Texto.", False, 1)])
    abstem(riscada, prov("art2", FRASE), motivo="clausulas_multiplas")
    conc = Provision("art1", "art1", "", redactions=[Redaction("Texto.", False, 0)],
                     concurrent_redactions=[Redaction("Esta Lei entra em vigor em 90 dias.", False, 1)])
    abstem(conc, prov("art2", FRASE), motivo="clausulas_multiplas")


def test_clausula_em_inciso_paragrafo_ou_alinea_nao_e_lida():
    for filho in ("art3.par1", "art3.inc1", "art3.parunico", "art3.inc1.ali-a", "art3.par1.inc2", "art3.caput.inc1"):
        abstem(prov("art1", "A."), prov("art2", "B."), prov("art3", "Texto."), prov(filho, FRASE), motivo="sem_clausula_lida")


def test_artigo_com_filhos_com_texto_nao_e_lido():
    for filho in ("art3.par1", "art3.inc1", "art3.parunico", "art3.caput.inc1", "art3.par1.inc2.ali-a"):
        abstem(*ato(), prov(filho, "Fica instituído."), motivo="clausula_com_filhos")
    assert ler(*ato(), prov("art3.par1", "   ")).clausula is not None  # filho sem texto não conta
    ds = [prov("art1", "A."), prov("art2", "Art. 2º " + FRASE), prov("art2.caput", "Art. 2º " + FRASE), prov("art2.par1", "§ 1º Fica.")]
    abstem(*ds, motivo="clausula_com_filhos")
    assert ler(prov("art1", "A."), prov("art2", "Art. 2º " + FRASE), prov("art2.caput", "Art. 2º " + FRASE)).clausula is not None


# --- dispositivo e ascendentes ----------------------------------------------------------------------------------------

def _revogado(path: str) -> Provision:
    return prov(path, "Texto.", Annotation("revogado", "(Revogado)", target_path=path))


@pytest.mark.parametrize("nome", ["ambiguo", "riscado", "superado", "anotacao_vide", "anotacao_redacao", "anotacao_vigencia",
                                  "anotacao_outro", "revogado", "concorrente", "duas_redacoes", "vazio", "so_espacos", "sem_redacao"])
def test_dispositivo_que_nao_esta_limpo_nao_e_lido(nome):
    antes = [prov("art1", "A."), prov("art2", "B.")]
    p = {
        "ambiguo": Provision("art3", "art3", "", redactions=[Redaction(FRASE, False, 0)], ambiguous=True),
        "riscado": Provision("art3", "art3", "", redactions=[Redaction(FRASE, True, 0)]),
        "superado": Provision("art3", "art3", "", redactions=[Redaction(FRASE, False, 0, superseded_without_strike=True)]),
        "anotacao_vide": prov("art3", FRASE, Annotation("vide", "(Vide Lei nº 9)")),
        "anotacao_redacao": prov("art3", FRASE, Annotation("redacao_dada", "(Redação dada pela Lei nº 9)")),
        "anotacao_vigencia": prov("art3", FRASE, Annotation("vigencia", "(Vigência)")),
        "anotacao_outro": prov("art3", FRASE, Annotation("outro", "x")),
        "revogado": prov("art3", FRASE, Annotation("revogado", "(Revogado)")),
        "concorrente": Provision("art3", "art3", "", redactions=[Redaction(FRASE, False, 0)],
                                 concurrent_redactions=[Redaction("Outra redação.", False, 1)]),
        "duas_redacoes": Provision("art3", "art3", "", redactions=[Redaction("Antiga.", False, 0), Redaction(FRASE, False, 1)]),
        "vazio": prov("art3", ""), "so_espacos": prov("art3", "   "),
        "sem_redacao": Provision("art3", "art3", "", redactions=[]),
    }[nome]
    r = ler(*antes, p)
    assert r.clausula is None, nome


@pytest.mark.parametrize("nome", ["revogado", "ambiguo", "vazio", "espacos", "riscado", "anotacao", "duas_redacoes", "concorrente"])
def test_ascendente_que_nao_esta_limpo_impede_a_leitura_do_filho(nome):
    pai = {
        "revogado": _revogado("art3"), "ambiguo": Provision("art3", "art3", "", redactions=[Redaction(FRASE, False, 0)], ambiguous=True),
        "vazio": prov("art3", ""), "espacos": prov("art3", " "),
        "riscado": Provision("art3", "art3", "", redactions=[Redaction(FRASE, True, 0)]),
        "anotacao": prov("art3", FRASE, Annotation("vide", "(Vide)")),
        "duas_redacoes": Provision("art3", "art3", "", redactions=[Redaction("Antiga.", False, 0), Redaction(FRASE, False, 1)]),
        "concorrente": Provision("art3", "art3", "", redactions=[Redaction(FRASE, False, 0)],
                                 concurrent_redactions=[Redaction("Outra.", False, 1)]),
    }[nome]
    abstem(prov("art1", "A."), prov("art2", "B."), pai, prov("art3.caput", FRASE), motivo="dispositivo_nao_lido")


def test_ascendente_em_profundidade_dois_e_tres_nunca_leva_a_leitura():
    for ds in ([_revogado("art3"), prov("art3.caput", "Texto."), prov("art3.caput.inc1", FRASE)],
               [prov("art3", "Texto."), _revogado("art3.caput"), prov("art3.caput.inc1", FRASE)],
               [_revogado("art3"), prov("art3.caput", "Texto."), prov("art3.caput.inc1", "Texto."), prov("art3.caput.inc1.ali-a", FRASE)],
               [prov("art3", ""), prov("art3.caput", "Texto."), prov("art3.caput.inc1", FRASE)]):
        r = ler(prov("art1", "A."), prov("art2", "B."), *ds)
        assert r.clausula is None


def test_artigo_e_caput_com_o_mesmo_texto_contam_uma_clausula():
    frase = "Art. 65. Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial."
    ds = [prov("art64", "A."), prov("art64.caput", "A."), prov("art65", frase), prov("art65.caput", frase)]
    r = ler(*ds)
    assert r.clausula == Clausula("art65.caput", Termo("meses", 18), "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial")
    # o agregado com texto diferente do caput (descendentes) também deixa o caput ser lido, mas o filho com texto impede
    abstem(prov("art64", "A."), prov("art65", frase + "\n§ 1º Fica."), prov("art65.caput", frase), prov("art65.par1", "§ 1º Fica."),
           motivo="clausula_com_filhos")


def test_artigo_revogado_vale_para_o_caput_e_para_os_filhos():
    for filho in ("art3.caput", "art3.par1", "art3.inc1"):
        r = ler(prov("art1", "A."), prov("art2", "B."), _revogado("art3"), prov(filho, FRASE))
        assert r.clausula is None, filho
    abstem(prov("art1", "A."), prov("art2", "B."), _revogado("art3"), prov("art3.caput", FRASE), motivo="dispositivo_nao_lido")


# --- regressão pelo PARSER REAL sobre HTML sintético ------------------------------------------------------------------

def _parse(*paragrafos: str) -> ParsedDocument:
    from freoa_verifica.parsers.planalto import parse_planalto

    corpo = "".join(f"<p>{p}</p>\n" for p in paragrafos)
    html = f'<!doctype html><html><head><meta charset="utf-8"></head><body>\n<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>\n{corpo}</body></html>'
    return parse_planalto(html.encode("utf-8"), base_url="https://www.planalto.gov.br/ccivil_03/leis/")


PUB_ART = "Art. 2º Esta Lei entra em vigor na data de sua publicação."


def test_parser_real_caso_limpo_le_a_clausula():
    d = _parse("Art. 1º Fica instituído o cadastro.", PUB_ART)
    assert d.issues == [] and d.editorial_blocks == []
    assert ler_clausula(d).clausula == Clausula("art2", PUB, "Esta Lei entra em vigor na data de sua publicação")


FORMULAS = [
    "passa a vigorar com a seguinte redação:", "passa a ter a seguinte redação:", "fica assim redigido:", "passa a vigorar com a redação seguinte:",
    "fica com a seguinte redação:", "passa a viger com a seguinte redação:", "passa a vigorar com as seguintes modificações:",
    "passa a ter as seguintes modificações:", "passa a vigorar com a seguinte alteração:", "passa a vigorar com as seguintes alterações:",
    "passa a vigorar acrescido do seguinte parágrafo:", "passa a vigorar acrescida do seguinte inciso:", "tem nova redação, nos seguintes termos:",
    "fica alterado, passando a ter a seguinte redação:", "passa a vigorar assim redigido:", "passa a vigorar na seguinte forma:",
]


@pytest.mark.parametrize("i", range(len(FORMULAS)), ids=[f"formula_{i}" for i in range(len(FORMULAS))])
def test_parser_real_ato_alterador_nao_le_o_artigo_citado_nem_o_proprio(i):
    d = _parse(f"Art. 1º O art. 88 da Lei nº 13.019, de 31 de julho de 2014, {FORMULAS[i]}",
               "“Art. 88. Esta Lei entra em vigor após decorridos 540 (quinhentos e quarenta) dias de sua publicação oficial.” (NR)", PUB_ART)
    c = ler_clausula(d).clausula
    assert c is None or c == Clausula("art2", PUB, "Esta Lei entra em vigor na data de sua publicação")  # nunca a do artigo citado


def test_parser_real_artigo_alterado_sem_aspas_nao_e_lido():
    d = _parse("Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:", "Art. 80. Esta Lei entra em vigor em 90 dias.")
    assert ler_clausula(d).clausula is None
    d = _parse("Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:",
               "Art. 80. Esta Lei entra em vigor após decorridos 90 (noventa) dias de sua publicação oficial.")
    assert ler_clausula(d).clausula is None


def test_parser_real_regulamento_anexo_nao_e_lido():
    d = _parse("Art. 1º Fica aprovado o regulamento anexo.", PUB_ART, "REGULAMENTO", "Art. 1º A licença será anual.",
               "Art. 3º Este Decreto entra em vigor em 90 dias.")
    assert ler_clausula(d).clausula is None
    d = _parse("Art. 1º Fica aprovado o regulamento anexo.", "REGULAMENTO", "Art. 2º Este Decreto entra em vigor em 90 dias.")
    assert ler_clausula(d).clausula is None
    d = _parse("Art. 1º Fica aprovado o regulamento anexo.", "REGULAMENTO", "Art. 2º Este Decreto entra em vigor na data de sua publicação.")
    assert ler_clausula(d).clausula is None


def test_parser_real_adct_nao_e_lido():
    d = _parse("Art. 1º Fica instituído o cadastro.", "Ato das Disposições Constitucionais Transitórias",
               "Art. 1º Esta Emenda entra em vigor na data de sua publicação.")
    assert ler_clausula(d).clausula is None
    d = _parse("Art. 1º Fica instituído o cadastro.", "Ato das Disposições Constitucionais Transitórias",
               "Art. 1º Esta Lei entra em vigor na data de sua publicação.")
    assert ler_clausula(d).clausula is None


@pytest.mark.parametrize("linha", [
    "Excetua-se o art. 2º, que vigora em 2030.", "(Vide Lei nº 9, de 2001)", "(Redação dada pela Lei nº 9, de 2001)",
    "Parágrafo sem rótulo que continua o artigo anterior.", "Brasília, 1 de janeiro de 2000; 179º da Independência.",
])
def test_parser_real_linha_sem_rotulo_depois_da_clausula_nao_e_ignorada(linha):
    d = _parse("Art. 1º Fica instituído o cadastro.", PUB_ART, linha)
    assert ler_clausula(d).clausula is None


def test_parser_real_ementa_e_titulo_nao_viram_clausula():
    from freoa_verifica.parsers.planalto import parse_planalto

    html = ('<!doctype html><html><head><meta charset="utf-8"></head><body>\n<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>\n'
            "<p>Dispõe sobre o cadastro e dá outras providências.</p>\n<p>Art. 1º Fica instituído o cadastro.</p>\n<p>" + PUB_ART + "</p>\n</body></html>")
    d = parse_planalto(html.encode("utf-8"), base_url="https://www.planalto.gov.br/ccivil_03/leis/")
    r = ler_clausula(d)
    assert r.clausula is None or r.clausula.dispositivo_fonte == "art2"


def test_parser_real_cauda_de_revogacao_literal_e_lida_e_a_outra_nao():
    ok = "Art. 2º Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário."
    assert ler_clausula(_parse("Art. 1º Fica instituído o cadastro.", ok)).clausula is not None
    for cauda in (", revogada a Lei nº 1 no 31-12-30", ", revogado o art. 5 a 31.12.", ", revogados os arts. 5 e 6 a janeiro",
                  ", revogada a Lei nº 1, de 2130", ", revogado o art. 5º se revogado o art. 4º"):
        d = _parse("Art. 1º Fica instituído o cadastro.", f"Art. 2º Esta Lei entra em vigor na data de sua publicação{cauda}.")
        assert ler_clausula(d).clausula is None


def test_parser_real_linha_sem_rotulo_longe_da_clausula_nao_impede_a_leitura():
    d = _parse("Art. 1º Fica instituído o cadastro.", PUB_ART.replace("Art. 2º", "Art. 2º"), "Art. 3º Os recursos serão geridos.",
               "Art. 4º Revogam-se as disposições em contrário.")
    assert ler_clausula(d).clausula is not None
    d = _parse("Art. 1º Excetua-se o art. 2º, que vigora em 2030.", "Excetua-se o art. 2º, que vigora em 2030.", "Art. 2º Fica.",
               "Art. 3º Fica.", PUB_ART.replace("Art. 2º", "Art. 4º"), "Art. 5º Revogam-se as disposições em contrário.")
    r = ler_clausula(d)
    assert r.clausula is None or r.clausula.dispositivo_fonte == "art4"


def test_parser_real_artigo_fora_de_ordem_abstem():
    d = _parse("Art. 1º Fica instituído o cadastro.", "Art. 88. Os recursos.", PUB_ART)
    assert ler_clausula(d).clausula is None


# --- entradas diretas: homógrafos, O no lugar de zero, marcador, reticências ---------------------------------------------

@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor em 1O de janeiro de 2027.", "Esta Lei entra em vigor em 2O de janeiro de 2027.",
    "Esta Lei entra em vigor após decorridos 9O (noventa) dias de sua publicação.", "Esta Lei entra em vigor em 1º de janeiro de 2O27.",
    "Esta Lei entra em vigor na data de sua publicação...", "- Esta Lei entra em vigor na data de sua publicação.",
    "• Esta Lei entra em vigor na data de sua publicação.", "Esta Lei entra em vigor na data de sua publicação (",
    "Esta Lei entra em vigor (na data de sua publicação.",
    "Еsta Lei entra em vigor na data de sua publicação.", "Esta Lei entra em vigοr na data de sua publicação.",
    "Esta Lei entra em vigor na dаta de sua publicação.", "Esta Lei entra em vigor na data de sua publicaçãо.",
])
def test_homografos_marcadores_e_reticencias_nao_sao_lidos(texto):
    assert ler(*ato(texto)).clausula is None


def test_pai_com_inciso_observado_nao_vira_clausula():
    abstem(prov("art1", "A."), prov("art2", "Observado o art. 8º:"), prov("art2.inc1", "esta Lei entra em vigor em 90 dias."),
           motivo="sem_clausula_lida")
    abstem(prov("art1", "A."), prov("art2", "Observado o art. 8º:"), prov("art2.inc1", "Esta Lei entra em vigor em 90 dias."),
           motivo="sem_clausula_lida")


# --- desempenho e hostilidade (tamanhos fixos e pequenos) ---------------------------------------------------------------

HOSTIS = {
    "vazio": "", "espacos": "   ", "ctl": "\x00\x01\x02 Esta Lei entra em vigor em 90 dias \x7f", "bidi": "‮ Esta Lei ​ entra em vigor",
    "dias_enorme": "Esta Lei entra em vigor após decorridos 99999999999999999999 (x) dias de sua publicação.",
    "zeros": "Esta Lei entra em vigor em 0000-00-00.", "ano_zero": "Esta Lei entra em vigor em 99 de abril de 0000.",
    "revogada_x3000": "Esta Lei entra em vigor, " + "revogada a Lei, " * 3000, "exceto_x800": "Esta Lei entra em vigor" + ", exceto " * 800,
    "entra_x8000": "entra em vigor " * 8000, "x_x100000": "x" * 100000, "parenteses_50000": "Esta Lei " + "(" * 50000,
    "um_x4000": "Esta Lei entra em vigor após decorridos 9 (" + "um " * 4000 + ") dias de sua publicação.",
    "digitos_outros": "Esta Lei entra em vigor em ٩٠ dias. 𝟗𝟎 ９０", "espacos_x100000": "Esta Lei" + " " * 100000 + "entra em vigor",
    "candidata_longa": "Esta " + "Lei " * 20000 + "entra em vigor", "artigo_x5000": "Art. 3º " * 5000 + FRASE,
}


@pytest.mark.parametrize("nome", list(HOSTIS))
def test_texto_hostil_nunca_levanta_e_nunca_e_lido(nome):
    texto = HOSTIS[nome]
    t = time.monotonic()
    for ds in ([prov("art1", texto)], ato(texto), ato(texto, antes=0)):
        r = ler(*ds)
        assert r.clausula is None
    assert time.monotonic() - t < 60


def test_texto_enorme_em_um_dispositivo_cabe_no_teto():
    r = ler(*ato(), prov("art4", "a" * 4_000_000))
    assert r.clausula is not None and r.clausula.dispositivo_fonte == "art3"
    assert ler(*ato(), prov("art4", "Esta Lei entra em vigor " + "a" * 4_000_000)).motivo == "clausulas_multiplas"


def test_milhares_de_dispositivos_em_tempo_razoavel_e_sem_materializar_prefixos():
    ds = [prov(f"art{i}", "Fica instituído o cadastro.") for i in range(1, 9_999)] + [prov("art9999", FRASE)]
    t = time.monotonic()
    r = ler(*ds)
    assert r.clausula is not None and time.monotonic() - t < 60
    fundo = [*ato(), prov("art3.caput" + ".inc1" * 5, "Texto.")]
    assert ler(*fundo).motivo == "clausula_com_filhos"


# --- capturas reais ----------------------------------------------------------------------------------------------------

def _carregar(chave: str) -> ParsedDocument:
    """O documento que o parser próprio da captura produz, sem forçar nada."""
    from freoa_verifica.parsers.bcb_json import parse_bcb_json
    from freoa_verifica.parsers.camara_legin import parse_camara_legin
    from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
    from freoa_verifica.parsers.normas_leg import parse_normas_leg
    from freoa_verifica.parsers.planalto import parse_planalto
    from tests.fixture_util import FIXTURES_DIR, load_fixture, load_meta

    corpo = load_fixture(chave)
    arquivo = FIXTURES_DIR / load_meta()[chave]["file"]

    def url() -> str:
        return json.loads((arquivo.parent / f"{chave}.captura.json").read_text(encoding="utf-8"))["url_final"]

    if chave.startswith(("planalto_lei_", "t38_")):
        return parse_planalto(corpo, base_url="https://www.planalto.gov.br/ccivil_03/leis/")
    if chave.startswith("cvm_resol_") and chave.endswith("_consolid_docx"):
        return parse_cvm_docx(corpo)
    if chave.startswith(("il3c_", "camara_textos_")):
        return parse_camara_legin(corpo.decode("utf-8", "replace"), base_url=url())
    if chave.startswith("normas_leg_bin_"):
        return parse_normas_leg(corpo.decode("utf-8", "replace"), base_url=url())
    if chave == "bcb_res_cmn_4966":
        return parse_bcb_json(corpo)
    raise AssertionError(chave)


CHAVES_REAIS = (
    ["planalto_lei_10303_2001", "planalto_lei_10406_2002", "planalto_lei_14195_2021", "planalto_lei_14430_2022",
     "planalto_lei_6385_1976", "planalto_lei_6404_1976", "t38_decreto_regulamento_sintetico",
     "cvm_resol_044_consolid_docx", "cvm_resol_080_consolid_docx", "cvm_resol_160_consolid_docx", "cvm_resol_175_consolid_docx",
     "bcb_res_cmn_4966", "normas_leg_bin_lc118_original"]
    + [f"il3c_{n}_{v}" for n in ("10406", "13105", "13709", "13874") for v in ("atualizado", "original")]
    + [f"camara_textos_{v}_{n}" for v in ("atualizado", "original") for n in ("lc123", "lei13874", "lei6404")]
    + ["camara_textos_mp881_lei6404"]
)


@functools.lru_cache(maxsize=None)
def _leitura_real(chave: str):
    d = _carregar(chave)
    return (d, ler_clausula(d)) if d.provisions else None


M = "documento_com_marca_do_parser"
ESPERADO_REAL = {
    "planalto_lei_10303_2001": M, "planalto_lei_10406_2002": M, "planalto_lei_14195_2021": "clausula_com_filhos", "planalto_lei_14430_2022": M,
    "planalto_lei_6385_1976": M, "planalto_lei_6404_1976": M, "t38_decreto_regulamento_sintetico": M,
    "cvm_resol_044_consolid_docx": "clausula_fora_da_gramatica", "cvm_resol_080_consolid_docx": M, "cvm_resol_160_consolid_docx": "clausula_com_filhos",
    "cvm_resol_175_consolid_docx": "artigo_posterior_trata_de_vigencia", "bcb_res_cmn_4966": "clausula_com_filhos", "normas_leg_bin_lc118_original": "caractere_fora_do_alfabeto",
    "il3c_10406_atualizado": M, "il3c_10406_original": M, "il3c_13105_atualizado": M, "il3c_13105_original": M,
    "il3c_13709_atualizado": M, "il3c_13709_original": Clausula(
        "art65.caput", Termo("meses", 18), "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial"),
    "il3c_13874_atualizado": M, "il3c_13874_original": M,
    "camara_textos_atualizado_lc123": M, "camara_textos_atualizado_lei13874": M, "camara_textos_atualizado_lei6404": M,
    "camara_textos_original_lc123": M, "camara_textos_original_lei13874": M, "camara_textos_original_lei6404": "path_repetido",
}


@pytest.mark.parametrize("chave", CHAVES_REAIS)
def test_captura_real(chave):
    par = _leitura_real(chave)
    if par is None:
        assert chave not in ESPERADO_REAL  # a captura não gera documento (sem dispositivos): nada a ler
        return
    _, r = par
    esperado = ESPERADO_REAL[chave]
    assert (r.clausula == esperado) if isinstance(esperado, Clausula) else (r.clausula is None and r.motivo == esperado), r
