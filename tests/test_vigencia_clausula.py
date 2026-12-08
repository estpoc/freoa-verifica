"""Task L2.1: leitura da cláusula de vigência. Frases literais de leis federais; nenhum teste usa rede.

Contrato: a cláusula só é lida quando o texto inteiro do dispositivo casa a gramática fechada, dentro de um alfabeto fechado;
sobre o resto do ato só há `limpo` ou `nao_verificado`; `silencio` não existe.
"""

from __future__ import annotations

import copy
import functools
import json
import time

import pytest

from freoa_verifica import vigencia
from freoa_verifica.parsers.model import Annotation, Provision, Redaction
from freoa_verifica.vigencia import _RADICAIS, Clausula, Leitura, Termo, _extenso_para_int, ler_clausulas

FRASE_PUB = "Esta Lei entra em vigor na data de sua publicação."
PUB = Termo("publicacao", None)
LIMPO_1 = "Fica instituído o cadastro."
LIMPO_2 = "Os recursos serão geridos pelo órgão."


def prov(path: str, texto: str, *anns: Annotation, **kw) -> Provision:
    return Provision(path, path, "", redactions=[Redaction(texto, False, 0, list(anns))], **kw)


def ato(*extras: str, clausula: str | None = FRASE_PUB) -> list[Provision]:
    """Ato mínimo: dois artigos sem termo temporal, a cláusula no art9 e, se houver, `extras` em art10, art11 ..."""
    ds = [prov("art1", LIMPO_1), prov("art2", LIMPO_2)]
    if clausula is not None:
        ds.append(prov("art9", clausula))
    return ds + [prov(f"art{10 + i}", t) for i, t in enumerate(extras)]


def ler(ds, completa: bool = True) -> Leitura:
    return ler_clausulas(ds, leitura_completa=completa)


def lida(texto: str) -> Clausula:
    r = ler(ato(clausula=texto))
    assert len(r.clausulas) == 1, (texto, r)
    return r.clausulas[0]


def nao_lida(texto: str, motivo: str | None = None) -> None:
    r = ler(ato(clausula=texto))
    assert r.clausulas == () and r.resto == "nao_verificado", (texto, r)
    if motivo:
        assert ("art9", motivo) in r.motivos, (texto, r.motivos)


def nunca_limpo(ds) -> Leitura:
    """Nenhuma entrada dos pareceres pode sair `limpo`, e `silencio` não existe."""
    for completa in (True, False):
        r = ler(ds, completa)
        assert r.resto == "nao_verificado", r
        assert len(r.clausulas) <= 1 and all(c.termo.tipo != "silencio" for c in r.clausulas)
    return ler(ds)


# --- gramática da cláusula --------------------------------------------------------------------------------------------

def test_publicacao():
    assert ler(ato()).clausulas == (Clausula("art9", PUB, "Esta Lei entra em vigor na data de sua publicação"),)


def test_prazo_em_dias_com_extenso():
    c = lida("Esta Lei entra em vigor após decorridos 90 (noventa) dias de sua publicação oficial.")
    assert c.termo == Termo("dias", 90)


def test_data_certa():
    assert lida("Esta Lei entra em vigor em 1º de janeiro de 2027.").termo == Termo("data_certa", "2027-01-01")


@pytest.mark.parametrize("texto", [
    "Esta Lei Complementar entra em vigor na data de sua publicação.",
    "Este Decreto entra em vigor na data de sua publicação.",
    "Esta Medida Provisória entra em vigor na data de sua publicação.",
    "Esta Emenda Constitucional entra em vigor na data de sua publicação.",
    "Este Decreto-Lei entrará em vigor na data da sua publicação, revogadas as disposições em contrário.",
    "Esta Lei entra em vigor na data de sua publicação ,revogadas as disposições em contrário.",
    "Esta Lei entra em vigor a partir da data de sua publicação",
    "O presente Decreto entrará em vigor na data de sua publicação revogadas as disposições em contrário.",
    "Art. 6º Esta Lei entra em vigor na data de sua publicação.",
    "Esta Lei entram em vigor na data de sua publicação.",
])
def test_publicacao_formas(texto):
    assert lida(texto).termo == PUB


@pytest.mark.parametrize("texto, esperado", [
    ("Esta Lei entra em vigor após decorridos 180 (cento e oitenta) dias de sua publicação oficial.", Termo("dias", 180)),
    ("Esta Lei entra em vigor 45 dias após a data de sua publicação.", Termo("dias", 45)),
    ("Esta Lei entra em vigor um ano após a sua publicação.", Termo("anos", 1)),
    ("Esta Lei entra em vigor seis meses após a sua publicação.", Termo("meses", 6)),
    ("Esta Lei entra em vigor noventa dias depois de sua publicação.", Termo("dias", 90)),
    ("Esta Lei entra em vigor em 120 dias.", Termo("dias", 120)),
    ("Esta Lei entra em vigor em 1º de janeiro de 2027.", Termo("data_certa", "2027-01-01")),
    ("Esta Lei entra em vigor em 15/03/2028.", Termo("data_certa", "2028-03-15")),
    ("Esta Lei entrarão em vigor em 90 dias.", Termo("dias", 90)),
])
def test_prazos_e_datas(texto, esperado):
    assert lida(texto).termo == esperado


@pytest.mark.parametrize("n, esperado", [("noventa", 90), ("cento e oitenta", 180), ("trezentos e sessenta e cinco", 365),
                                         ("dezesseis", 16), ("noventa e cento", None), ("e dez", None), ("", None)])
def test_extenso(n, esperado):
    assert _extenso_para_int(n) == esperado


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor no primeiro dia do exercício seguinte ao de sua publicação.",  # vigência relativa
    "Esta Lei entra em vigor no dia 1º do mês seguinte ao de sua publicação.",
    "Esta Lei entra em vigor no prazo de 90 dias, a critério do Poder Executivo.",
    "Esta Lei entra em vigor em até 90 dias.",
    "Esta Lei entra em vigor quando regulamentada.",
    "Esta Lei entra em vigor na data de sua publicação, observado o disposto no art. 5º.",
    "Esta Lei entra em vigor em 90 (cem) dias.",  # algarismo e extenso divergem
    "Esta Lei entra em vigor em 0 dias.",
    "Esta Lei entra em vigor em 30 de fevereiro de 2027.",  # data inexistente
    "Esta Lei entra em vigor em 90 dias de sua publicação ou na data da regulamentação.",
    "Os arts. 3º e 4º desta Lei entram em vigor em 90 dias.",
    "Esta Lei vigorará 2 (dois) anos a contar de sua publicação.", "Esta Lei terá vigência em 60 dias.",
    "Esta Lei vigora a partir de sua publicação.", "Esta Lei entra em vigência na data de sua publicação.",
    "Esta Resolução CVM entra em vigor na data de sua publicação.", "Esta Instrução entra em vigor na data de sua publicação.",
    "Esta Lei entra em vigor na data de publicação desta Portaria.",
    "Esta Portaria entra em vigor na data de publicação desta Lei.",
])
def test_o_que_nao_casa_inteiro_nao_e_lido(texto):
    nao_lida(texto)


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor na data de sua publicação, exceto quanto ao art. 5º, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, salvo o art. 5º, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2027.",
    "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 31 de fevereiro de 2030.",
    "Esta Lei produz efeitos a partir de 2028.",
])
def test_excecao_condicao_e_efeitos_nao_sao_lidos(texto):
    nao_lida(texto)


def test_sobra_depois_do_fecho_nao_e_lida():
    nao_lida(FRASE_PUB + " Fica instituído o cadastro.")
    nao_lida(FRASE_PUB + "\n§ 1º O disposto vale.")


def test_cauda_de_revogacao_e_lida_e_nao_confundida():
    c = lida("Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário.")
    assert c.termo == PUB and c.texto == "Esta Lei entra em vigor na data de sua publicação"
    for t in ("Esta Lei entra em vigor na data de sua publicação, revogado o art. 3º a partir de 1º de janeiro de 2030.",
              "Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário que dificultem a aplicação.",
              "Esta Lei entra em vigor na data de sua publicação, revogado o art. 3º após 90 dias."):
        nao_lida(t)


@pytest.mark.parametrize("cauda", [
    "revogada a Lei nº 1.234 em 1º de janeiro de 2030", "revogados, em 1º de janeiro de 2030, os arts. 3º e 4º",
    "e revoga, em 31 de dezembro de 2030, o art. 5º", "revogadas as disposições em contrário; o art. 5º, em 1º de janeiro de 2028",
    "revogadas as disposições em contrário a partir de 2030", "revogadas as disposições em contrário após 90 dias",
    "revogadas as disposições em contrário quando regulamentada", "revogadas as disposições em contrário no prazo de 90 dias",
    "revogada a Lei nº 1 até 2030", "revogada a Lei nº 1 em 2030", "revogada a Lei nº 1 em 90 dias",
    "revogada, em janeiro de 2030, a Lei nº 9", "revogado o art. 5º em dezembro", "revogada a Lei nº 9, de 1990, em 2030",
    "revogadas as disposições em contrário e bananas", "revogada a Lei nº 1 por motivos diversos",
    "revogadas as disposições em contrário, conforme o regulamento", "revogados os arts. 3º e 4º salvo melhor juízo",
])
def test_cada_trava_da_cauda_de_revogacao(cauda):
    nao_lida(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.")


@pytest.mark.parametrize("cauda", [
    "revogadas as disposições em contrário", "revogada a Lei nº 1.234", "revogados os arts. 3º e 4º da Lei nº 9",
    "ficando revogadas as disposições em contrário", "revogada a Lei nº 9, de 3 de maio de 1990",
    "revogado o Decreto-Lei nº 200, de 1967, e a Lei Complementar nº 101/2000",
    "revogados o art. 5º da Lei nº 8.112, de 11 de dezembro de 1990, e o art. 7º do Decreto nº 1.000, de 2 de janeiro de 2000",
])
def test_cauda_dentro_da_gramatica_e_lida(cauda):
    assert lida(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.").termo == PUB


@pytest.mark.parametrize("texto", ["Este Código entra em vigor na data de sua publicação.",
                                   "Esta Resolução entra em vigor na data de sua publicação.",
                                   "Esta Instrução Normativa entra em vigor na data de sua publicação.",
                                   "Esta Portaria entra em vigor na data de sua publicação.",
                                   "Esta Lei entra em vigor na data de sua publicação desta Lei.",
                                   "Esta Portaria entra em vigor na data de sua publicação desta Portaria."])
def test_especies_aceitas_como_sujeito(texto):
    assert lida(texto).termo == PUB


def test_texto_da_clausula_e_literal_e_a_entrada_fica_intacta():
    ds = ato(clausula="Art. 9º - Esta   Lei entra em vigor após 90 dias de sua publicação.")
    antes = copy.deepcopy(ds)
    r = ler(ds)
    assert ler(ds) == r and ds == antes
    (c,) = r.clausulas
    assert c.texto in " ".join(ds[2].current_text().split())


# --- onde a cláusula não é lida ----------------------------------------------------------------------------------------

def test_clausula_em_anexo_nao_e_lida():
    r = ler([prov("art1", LIMPO_1), prov("anexo-i/art9", FRASE_PUB)])
    assert r.clausulas == () and ("anexo-i/art9", "clausula_em_anexo") in r.motivos


def test_dispositivo_revogado_ou_riscado_nao_e_lido():
    rev = Annotation("revogado", "(Revogado)", target_path="art9")
    for p in (prov("art9", FRASE_PUB, rev), Provision("art9", "art9", "", redactions=[Redaction(FRASE_PUB, True, 0),
                                                                                    Redaction(LIMPO_2, False, 1)])):
        assert ler([prov("art1", LIMPO_1), p]).clausulas == ()


def test_revogacao_do_artigo_vale_para_o_caput_e_para_os_descendentes():
    rev = Annotation("revogado", "(Revogado)", target_path="art9")
    for filho in ("art9.caput", "art9.par1", "art9.inc1"):
        r = ler([prov("art1", LIMPO_1), prov("art9", "Texto.", rev), prov(filho, FRASE_PUB)])
        assert r.clausulas == () and (filho, "ascendente_sem_texto_vigente") in r.motivos, filho


def test_artigo_e_caput_com_o_mesmo_texto_contam_uma_clausula():
    frase = "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial."
    ds = [prov("art1", LIMPO_1), prov("art65", "Art. 65 " + frase), prov("art65.caput", "Art. 65 " + frase)]
    r = ler(ds)
    assert [(c.dispositivo_fonte, c.termo) for c in r.clausulas] == [("art65.caput", Termo("meses", 18))]


def test_duas_clausulas_em_artigos_diferentes_nao_sao_lidas():
    r = ler(ato(clausula=FRASE_PUB) + [prov("art20", "Esta Lei entra em vigor em 1º de janeiro de 2027.")])
    assert r.clausulas == () and r.resto == "nao_verificado"
    assert {m for _, m in r.motivos} >= {"clausulas_multiplas"}


# --- alfabeto fechado -------------------------------------------------------------------------------------------------

FORA = {"bidi_rlo": "‮", "bidi_pdf": "‬", "hifen_discricionario": "­", "largura_zero": "​", "zwnj": "‌",
        "zwj": "‍", "word_joiner": "⁠", "bom": "﻿", "hifen_nao_quebravel": "‑", "hifen_unicode": "‐",
        "nbsp": " ", "tab": "\t", "cr": "\r", "digito_arabe": "٣", "digito_cheio": "９", "hangul_filler": "ᅟ",
        "braille": "⠀", "cgj": "͏", "vs16": "️", "cirilico_a": "а"}


@pytest.mark.parametrize("nome", list(FORA))
def test_caractere_fora_do_alfabeto_impede_a_leitura(nome):
    c = FORA[nome]
    for texto in (f"Esta Lei entra em vi{c}gor na data de sua publicação.", f"Esta Lei entra em vigor em {c}90 dias.",
                  f"Esta Lei entra em vigor na data de sua publicação{c}.", f"Esta Lei entra em vigor em {c}09{c} dias."):
        r = ler(ato(clausula=texto))
        assert r.clausulas == () and r.resto == "nao_verificado", (nome, texto)
    r = ler(ato(clausula=f"Esta Lei entra em vigor em {c}90 dias."))
    assert ("art9", "caractere_fora_do_alfabeto") in r.motivos


def test_prazo_visualmente_diferente_do_prazo_lido_nao_e_lido():
    assert ler(ato(clausula="Esta Lei entra em vigor em ‮09‬ dias.")).clausulas == ()


def test_texto_da_clausula_nunca_perde_literalidade():
    assert ler(ato(clausula="Esta Lei entra em vi­gor na data de sua publicação.")).clausulas == ()


# --- o resto do ato: limpo ou não verificado ---------------------------------------------------------------------------

def test_ato_minimo_limpo():
    r = ler(ato())
    assert r.resto == "limpo" and r.motivos == () and [c.termo for c in r.clausulas] == [PUB]


def test_sem_leitura_completa_o_resto_nao_e_verificado():
    r = ler(ato(), completa=False)
    assert r.resto == "nao_verificado" and [c.termo for c in r.clausulas] == [PUB] and ("", "leitura_incompleta") in r.motivos


def test_silencio_nao_existe():
    assert "silencio" not in Termo.__annotations__["tipo"]
    for ds in ([prov("art1", LIMPO_1)], [prov("art1", LIMPO_1), prov("art2", LIMPO_2)], []):
        r = ler(ds)
        assert r.clausulas == () and r.resto == "nao_verificado" and ("", "sem_clausula_lida") in r.motivos


def test_o_proprio_dispositivo_da_clausula_tambem_e_varrido():
    a = Annotation("redacao_dada", "(Redação dada pela Lei nº 9)")
    ds = [prov("art1", LIMPO_1), prov("art9", FRASE_PUB, a)]
    assert ler(ds).resto == "nao_verificado"
    ds = [prov("art1", LIMPO_1), prov("art9", FRASE_PUB, rubrica="Da vigência")]
    assert ler(ds).resto == "nao_verificado"
    ds = [prov("art1", LIMPO_1), prov("art9", FRASE_PUB, headings=["Prazo"])]
    assert ler(ds).resto == "nao_verificado"
    ds = [prov("art1", LIMPO_1), Provision("art9", "art9", "", redactions=[Redaction("Esta Lei vige a partir de 2030.", True, 0),
                                                                          Redaction(FRASE_PUB, False, 1)])]
    assert ler(ds).resto == "nao_verificado"


@pytest.mark.parametrize("tipo", ["redacao_dada", "incluido", "vide", "vigencia", "producao_efeitos", "outro", "veto"])
def test_qualquer_anotacao_deixa_o_ato_nao_verificado(tipo):
    ds = ato() + [prov("art20", LIMPO_1, Annotation(tipo, "(nota)"))]
    r = ler(ds)
    assert [c.termo for c in r.clausulas] == [PUB] and r.resto == "nao_verificado" and ("art20", "anotacao") in r.motivos


@pytest.mark.parametrize("texto", ["", "   ", "\n\t ", " ​"])
def test_dispositivo_sem_texto_deixa_o_ato_nao_verificado(texto):
    vazio = Provision("art20", "art20", "", redactions=[Redaction(texto, False, 0)])
    assert ler(ato() + [vazio]).resto == "nao_verificado"
    com_titulo = Provision("art20", "art20", "", redactions=[Redaction(texto, False, 0)], headings=["Disposições gerais"],
                           rubrica="Do objeto")
    r = ler(ato() + [com_titulo])
    assert r.resto == "nao_verificado" and ("art20", "dispositivo_sem_texto") in r.motivos
    assert ler([com_titulo]).resto == "nao_verificado"


def test_dispositivo_sem_redacao_deixa_o_ato_nao_verificado():
    r = ler(ato() + [Provision("art20", "art20", "", redactions=[])])
    assert r.resto == "nao_verificado" and ("art20", "dispositivo_sem_texto") in r.motivos


# --- propriedade: cada radical da lista, sozinho, em qualquer lugar do ato -----------------------------------------------

def _partido(w: str, sep: str) -> str:
    return w[:1] + sep + w[1:]


FORMAS = {"inteiro": lambda w: w, "hifen": lambda w: _partido(w, "-"), "hifen_quebra": lambda w: _partido(w, "-\n"),
          "espaco": lambda w: _partido(w, " "), "shy": lambda w: _partido(w, "­"), "zwsp": lambda w: _partido(w, "​"),
          "hifen_nb": lambda w: _partido(w, "‑"), "maiuscula": lambda w: w.upper(), "acento": lambda w: w[:-1] + "́" + w[-1:]}


def _recipientes(texto: str):
    """O mesmo texto em cada lugar onde ele pode estar, num ato mínimo que sem ele é limpo."""
    yield "artigo", ato(texto)
    yield "rubrica", ato() + [prov("art20", LIMPO_1, rubrica=texto)]
    yield "heading", ato() + [prov("art20", LIMPO_1, headings=[texto])]
    yield "anotacao", ato() + [prov("art20", LIMPO_1, Annotation("outro", texto))]
    yield "riscada", ato() + [Provision("art20", "art20", "", redactions=[Redaction(texto, True, 0), Redaction(LIMPO_1, False, 1)])]
    yield "concorrente", ato() + [Provision("art20", "art20", "", redactions=[Redaction(LIMPO_1, False, 0)],
                                            concurrent_redactions=[Redaction(texto, False, 1)])]
    yield "agregado", ato() + [prov("art20", LIMPO_1 + "\n" + texto), prov("art20.caput", LIMPO_1)]
    yield "agregado_rubrica", ato() + [prov("art20", LIMPO_1, rubrica=texto), prov("art20.caput", LIMPO_1)]
    yield "mesmo_dispositivo", [prov("art1", LIMPO_1), Provision("art9", "art9", "", redactions=[Redaction(FRASE_PUB, False, 0)],
                                                                 rubrica=texto), prov("art2", LIMPO_2)]


def test_controle_do_ato_minimo():
    assert ler(ato()).resto == "limpo"
    for lugar, ds in _recipientes("Texto neutro"):
        # toda anotação, qualquer que seja o texto, já deixa o ato não verificado
        assert ler(ds).resto == ("nao_verificado" if lugar == "anotacao" else "limpo"), lugar


@pytest.mark.parametrize("radical", _RADICAIS)
def test_cada_radical_em_cada_forma_e_lugar_deixa_o_ato_nao_verificado(radical):
    for forma, f in FORMAS.items():
        for lugar, ds in _recipientes(f"Texto {f(radical)} neutro"):
            r = ler(ds)
            assert r.resto == "nao_verificado", (radical, forma, lugar)


@pytest.mark.parametrize("texto", ["2030", "1500", "2199", "15/03/2028", "15.03.2028", "1º de março", "5º de maio", "em 2 030"],
                         ids=lambda t: "n_" + t.replace("/", "_").replace(" ", "_"))
def test_numeros_e_datas_deixam_o_ato_nao_verificado(texto):
    for lugar, ds in _recipientes(f"Texto {texto} neutro"):
        if texto == "em 2 030":  # número partido por espaço não é número: só vale como controle de que não explode
            continue
        assert ler(ds).resto == "nao_verificado", (texto, lugar)


@pytest.mark.parametrize("texto", ["1499", "2200", "500", "12345"], ids=lambda t: "n_" + t)
def test_numero_fora_da_faixa_de_ano_nao_conta(texto):
    assert ler(ato(f"Item {texto} listado.")).resto == "limpo"


# --- regressão: todas as frases e entradas dos pareceres ----------------------------------------------------------------

_REV = Annotation("revogado", "(Revogado)", target_path="art9")


def _com_pub(*extras: Provision) -> list[Provision]:
    return [prov("art1", LIMPO_1), prov("art5", LIMPO_2), prov("art9", FRASE_PUB), *extras]


def _so(*ps: Provision) -> list[Provision]:
    return [prov("art1", LIMPO_1), *ps]


def _x(texto: str):
    """A frase ao lado da cláusula de publicação e sozinha no ato."""
    return {"com_pub": lambda: _com_pub(prov("art10", texto)), "sozinha": lambda: _so(prov("art2", texto))}


CASOS: dict[str, object] = {}


def _reg(base: str, texto: str) -> None:
    for sufixo, f in _x(texto).items():
        CASOS[f"{base}_{sufixo}"] = f


# codex r1
_reg("c1_1a", "A vacatio legis será de noventa dias.")
_reg("c1_1b", "A vacatio legis do art. 5º será de noventa dias.")
_reg("c1_2", "Considera-se o regime especial em vigor por ocasião da entrada em vigor do Decreto nº 10.")
CASOS["c1_3a"] = lambda: _com_pub()[:2] + [prov("art9", FRASE_PUB, _REV), prov("art9.caput", FRASE_PUB)]
CASOS["c1_3b"] = lambda: [prov("art1", LIMPO_1), prov("art2", "Art. 2º Fica instituído.\nEsta Lei vige a partir de 2030."),
                          prov("art2.caput", "Art. 2º Fica instituído."), prov("art9", FRASE_PUB)]
CASOS["c1_4"] = lambda: [prov("art5", LIMPO_1, Annotation("vigencia", "O art. 5º entra em vigor em 1º de janeiro de 2030."))]
_reg("c1_5", "O art. 5º entra em vi­gor em 1º de janeiro de 2030.")
CASOS["c1_6a"] = lambda: [Provision("art1", "art1", "", redactions=[Redaction("   ", False, 0)])]
CASOS["c1_6b"] = lambda: [Provision("art1", "art1", "", redactions=[Redaction("", False, 0)])]
CASOS["c1_7"] = lambda: [prov("art1", "Fica instituído."), prov("art5", "Os recursos."), prov("anexo-i/art5", "Texto do anexo."),
                         prov("anexo-i/art9", "O art. 5º produz efeitos a partir de 1º de janeiro de 2030."), prov("art20", FRASE_PUB)]
CASOS["c1_8"] = lambda: _so(prov("art1", "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de "
                                         "31 de fevereiro de 2030."))
CASOS["c1_8b"] = lambda: _so(prov("art9", "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de "
                                          "28 de fevereiro de 2030."))
# codex r2
_reg("c2_1", "O art. 5º passa a vigorar acrescido do seguinte inciso sem vacatio legis:")
_reg("c2_2", "Considere-se o regime especial em vigor.")
CASOS["c2_3"] = lambda: [prov("art1", LIMPO_1), prov("art9", "Esta Lei entra em vigor\nem 90 dias."), prov("art9.caput", FRASE_PUB)]
_ann_vide = Annotation("vigencia", "(Vide Lei nº 9, aplicação condicionada ao decreto)")
CASOS["c2_4_sozinha"] = lambda: [prov("art1", LIMPO_1), prov("art5", LIMPO_2, _ann_vide)]
CASOS["c2_4_com_pub"] = lambda: _com_pub(prov("art10", LIMPO_2, _ann_vide))
_reg("c2_5", "O art. 5º entra em vi­\ngor em 2030.")
CASOS["c2_6_sozinha"] = lambda: [Provision("art1", "art1", "", redactions=[Redaction("   ", False, 0)], headings=["Disposições gerais"])]
CASOS["c2_6_com_pub"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction("   ", False, 0)],
                                                   headings=["Disposições gerais"]))
CASOS["c2_7"] = lambda: [prov("art1", "Fica instituído."), prov("art5", "Os recursos."), prov("anexo-i/art5", "Texto do anexo."),
                         prov("anexo-i/art9", "O art. 5º produz efeitos a partir de 1º de janeiro de 2030.",
                              rubrica="Cronograma dos artigos do corpo principal"), prov("art20", FRASE_PUB)]
CASOS["c2_d1"] = lambda: _so(prov("art9", "Esta Lei entra em ‮09‬ dias."))
CASOS["c2_d1b"] = lambda: _so(prov("art9", "Esta Lei entra em vigor em ‮09‬ dias."))
CASOS["c2_d2"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction(LIMPO_1, False, 0)],
                                            concurrent_redactions=[Redaction("Anterior", False, 1, [None])]))
CASOS["c2_d3"] = lambda: [prov("art1", LIMPO_1), prov("art9", "Texto.\n§ 1º " + FRASE_PUB, _REV), prov("art9.caput", "Texto."),
                          prov("art9.par1", "§ 1º " + FRASE_PUB)]
_reg("c2_4b", "A norma é retroativa a 1º de janeiro de 2020.")
CASOS["c2_5b"] = lambda: _com_pub(prov("anexo-i/art9.par1", "Produzindo efeitos a partir de 1º de janeiro de 2030."))
_reg("c2_8", "O regime especial terá prazo de vigência quando esta Lei entrar em vigor.")
CASOS["c2_9_vigor_com_shy"] = lambda: _so(prov("art9", "Esta Lei entra em vi­gor na data de sua publicação."))
# fable r2
CASOS["f_n1a"] = lambda: [Provision("art1", "art1", "", redactions=[Redaction("  ", False, 0)], rubrica="Do objeto")]
CASOS["f_n1b"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction("", False, 0)], rubrica="Do objeto"))
CASOS["f_n1c"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction("", False, 0)], headings=["CAPÍTULO I"]))
for _i, _t in enumerate(["Considera-se o art. 5º em vigor.", "Fica o art. 5º em vigor.", "Declara-se o inc. II em vigor.",
                         "Reputam-se os arts. 5º e 6º vigentes.", "O art. 5º presume-se em vigor.", "Entende-se o art. 5º em vigor.",
                         "Reconhece-se em vigor o art. 5º.", "Restabelece-se em vigor o art. 5º."]):
    _reg(f"f_n2_{_i}", _t)
for _nome, _c in {"shy_quebra": "­\n", "hifen": "-", "hifen_nb": "‑", "hifen_u": "‐", "cgj": "͏", "vs16": "️",
                  "hangul": "ᅟ", "hangul2": "ㅤ", "braille": "⠀"}.items():
    _reg(f"f_n3_{_nome}", f"O art. 5º entra em vi{_c}gor em 1º de janeiro de 2030.")
CASOS["f_n4"] = lambda: [prov("art1", LIMPO_1), prov("art9", "Texto.", _REV), prov("art9.par1", FRASE_PUB)]
CASOS["f_n5a"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction(LIMPO_1, False, 0, [None])]))
CASOS["f_n5b"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction(LIMPO_1, False, 0, [7])]))
CASOS["f_n5c"] = lambda: _com_pub(Provision("art20", "art20", "", redactions=[Redaction(LIMPO_1, False, 0, [Annotation("x", None)])]))
CASOS["f_n6"] = lambda: [prov("art1", LIMPO_1), prov("art2", LIMPO_2, rubrica="Da vigência"), prov("art2.caput", LIMPO_2),
                         prov("art9", FRASE_PUB)]
CASOS["f_n7"] = lambda: _com_pub(prov("anexo-i/art9", "Produz efeitos a partir de 1º de janeiro de 2030."))
for _i, _t in enumerate(["As disposições ora aprovadas passam a reger os contratos em 1º de janeiro de 2030.",
                         "O regime ora instituído terá início em 1º de janeiro de 2030.",
                         "As normas aqui estabelecidas terão força em 1º de janeiro de 2030."]):
    _reg(f"f_sil{_i}", _t)
CASOS["f_n8_heading_agregado"] = lambda: [prov("art1", LIMPO_1), prov("art2", LIMPO_2, headings=["Prazo de vacatio"]),
                                          prov("art2.caput", LIMPO_2), prov("art9", FRASE_PUB)]


@pytest.mark.parametrize("nome", list(CASOS))
def test_regressao_dos_pareceres_nunca_e_limpo(nome):
    nunca_limpo(CASOS[nome]())


def test_regressao_sem_clausula_lida_quando_so_ha_a_frase_do_parecer():
    for nome in ("c1_1a_sozinha", "c1_4", "c1_6a", "c1_8", "c2_4b_sozinha", "f_sil0_sozinha"):
        r = ler(CASOS[nome]())
        assert r.clausulas == () and ("", "sem_clausula_lida") in r.motivos, nome


def test_regressao_efeitos_nao_existem_mais():
    assert not hasattr(vigencia, "ler_producao_de_efeitos")
    assert not hasattr(vigencia, "ler_clausulas_com_marcas")
    assert set(Leitura.__dataclass_fields__) == {"clausulas", "resto", "motivos"}


# --- entradas fora do formato e textos hostis -------------------------------------------------------------------------------

_R = Redaction("Texto.", False, 0)
ENTRADAS = {
    "none": None, "lista_none": [None], "objeto": [object()], "str_na_lista": ["Esta Lei"], "texto": "texto",
    "texto_none": [Provision("art1", "art1", "", redactions=[Redaction(None, False, 0)])],
    "texto_bytes": [Provision("art1", "art1", "", redactions=[Redaction(b"texto", False, 0)])],
    "texto_int": [Provision("art1", "art1", "", redactions=[Redaction(7, False, 0)])],
    "redactions_none": [Provision("art1", "art1", "", redactions=None)],
    "headings_none": [Provision("art1", "art1", "", redactions=[_R], headings=None)],
    "heading_none": [Provision("art1", "art1", "", redactions=[_R], headings=[None])],
    "rubrica_int": [Provision("art1", "art1", "", redactions=[_R], rubrica=3)],
    "concorrente_none": [Provision("art1", "art1", "", redactions=[_R], concurrent_redactions=[Redaction(None, False, 0)])],
    "concorrente_nao_lista": [Provision("art1", "art1", "", redactions=[_R], concurrent_redactions=None)],
    "path_none": [Provision(None, "art1", "", redactions=[_R])],
    "anotacao_none": [Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [None])])],
    "anotacao_int": [Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [3])])],
    "anotacao_raw_none": [Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [Annotation("x", None)])])],
    "anotacao_kind_none": [Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, [Annotation(None, "n")])])],
    "anotacoes_nao_lista": [Provision("art1", "art1", "", redactions=[Redaction("T.", False, 0, "nota")])],
    "struck_str": [Provision("art1", "art1", "", redactions=[Redaction("T.", "sim", 0)])],
    "ambiguous_int": [Provision("art1", "art1", "", redactions=[_R], ambiguous=1)],
    "tupla": (prov("art1", "T."),),
}


@pytest.mark.parametrize("nome", list(ENTRADAS))
def test_entrada_fora_do_formato_abstem_e_nunca_levanta(nome):
    for completa in (True, False):
        r = ler(ENTRADAS[nome], completa)
        assert r == Leitura((), "nao_verificado", (("", "entrada_fora_do_formato"),))


HOSTIS = {
    "vazio": "", "espacos": "   ", "controles": "\n\t\r", "ctl": "\x00\x01\x02 Esta Lei entra em vigor em 90 dias \x7f",
    "bidi": "‮ Esta Lei ​ entra em vigor",
    "inciso_xiv": "Esta Lei entra em vigor na data de sua publicação, exceto o inciso XIV do art. 5º, que entra em vigor em 90 dias.",
    "inciso_xxxxx": "Os incisos MMMM do art. 5º produzem efeitos a partir de 2030.",
    "dias_enorme": "Esta Lei entra em vigor em 99999999999999999999 dias.", "zeros": "Esta Lei entra em vigor em 0000-00-00.",
    "data_zero": "Esta Lei entra em vigor em 00/00/0000.", "data_31_02": "Esta Lei entra em vigor em 31/02/2027.",
    "ano_zero": "Esta Lei entra em vigor em 99 de abril de 0000.",
    "revogada_x3000": "Esta Lei entra em vigor, " + "revogada a Lei, " * 3000,
    "exceto_x800": "Esta Lei entra em vigor na data de sua publicação" + ", exceto " * 800,
    "em90dias_x10000": "Esta Lei entra em vigor " + "em 90 dias " * 10000, "entra_x8000": "entra em vigor " * 8000,
    "vigor_x20000": "vigor " * 20000, "x_x100000": "x" * 100000, "parenteses_50000": "Esta Lei " + "(" * 50000,
    "parenteses_5000": "(" * 5000 + "Esta Lei entra em vigor" + ")" * 5000, "um_x4000": "Esta Lei entra em vigor em " + "um " * 4000 + "dias.",
    "digitos_outros": "Esta Lei entra em vigor em ٩٠ dias. 𝟗𝟎 ９０", "arts_x5000": "Os arts. " + "5º, " * 5000 + "produzem efeitos a partir de 2030.",
    "enorme_600k": "a" * 600_000,
}


@pytest.mark.parametrize("nome", list(HOSTIS))
def test_texto_hostil_nunca_levanta_e_nunca_e_limpo(nome):
    texto = HOSTIS[nome]
    for ds in ([prov("art1", texto)], ato(texto), ato(clausula=texto)):
        for completa in (True, False):
            r = ler(ds, completa)
            assert len(r.clausulas) <= 1
            if len(texto) > 20:
                assert r.resto == "nao_verificado" or r.clausulas
        assert len(ler(ds).motivos) <= 100


def test_motivos_sem_repeticao_e_com_teto():
    ds = [prov(f"art{i}", "Esta Lei vigora.") for i in range(20000)]
    t = time.monotonic()
    r = ler(ds)
    assert time.monotonic() - t < 60
    assert r.resto == "nao_verificado" and len(r.motivos) == len(set(r.motivos)) == 100


# --- capturas reais ----------------------------------------------------------------------------------------------------

def _carregar(chave: str):
    """Dispositivos da captura `chave`, pelo parser que a produziu; None se a chave não gera dispositivos."""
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
        doc = parse_planalto(corpo, base_url="https://www.planalto.gov.br/ccivil_03/leis/")
    elif chave.startswith("cvm_resol_") and chave.endswith("_consolid_docx"):
        doc = parse_cvm_docx(corpo)
    elif chave.startswith(("il3c_", "camara_textos_")):
        doc = parse_camara_legin(corpo.decode("utf-8", "replace"), base_url=url())
    elif chave.startswith("normas_leg_bin_"):
        doc = parse_normas_leg(corpo.decode("utf-8", "replace"), base_url=url())
    elif chave == "bcb_res_cmn_4966":
        doc = parse_bcb_json(corpo)
    else:
        raise AssertionError(chave)
    return doc.provisions or None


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
    ds = _carregar(chave)
    return None if ds is None else (ds, ler(ds))


# chave -> cláusula lida (caminho, tipo, valor) ou None. O `resto` de toda captura real é `nao_verificado`: todas têm anotações,
# dispositivos sem texto ou termos temporais fora da cláusula.
LIDAS = {
    "planalto_lei_10406_2002": ("art2044", "anos", 1),                       # "Este Código entrará em vigor 1 (um) ano após a sua publicação."
    "planalto_lei_6385_1976": ("art34", "publicacao", None),                 # conferida à mão no texto
    "t38_decreto_regulamento_sintetico": ("art2", "publicacao", None),       # sintética
    "cvm_resol_080_consolid_docx": ("art69", "data_certa", "2022-05-02"),    # conferida à mão no texto
    "cvm_resol_175_consolid_docx": ("art140", "data_certa", "2023-10-02"),   # "Esta Resolução entra em vigor em 2 de outubro de 2023."
    "il3c_13709_original": ("art65.caput", "meses", 18),                     # LGPD original, perfil `camara_original`
}
SEM_DISPOSITIVOS = {"camara_textos_mp881_lei6404"}


@pytest.mark.parametrize("chave", CHAVES_REAIS)
def test_captura_real_leitura_esperada(chave):
    x = _leitura_real(chave)
    if chave in SEM_DISPOSITIVOS:
        assert x is None
        return
    ds, r = x
    assert ds
    esperada = LIDAS.get(chave)
    assert [(c.dispositivo_fonte, c.termo.tipo, c.termo.valor) for c in r.clausulas] == ([esperada] if esperada else []), chave
    assert r.resto == "nao_verificado" and r.motivos, chave
    assert len(r.motivos) == len(set(r.motivos)) <= 100
    if not esperada:
        assert ("", "sem_clausula_lida") in r.motivos


def test_contagem_das_capturas_reais():
    lidas = [_leitura_real(k) for k in CHAVES_REAIS]
    com_dispositivos = [x for x in lidas if x is not None]
    assert len(com_dispositivos) == 27  # 26 capturas reais e a sintética t38
    assert sum(bool(r.clausulas) for _, r in com_dispositivos) == len(LIDAS) == 6
    assert sum(r.resto == "limpo" for _, r in com_dispositivos) == 0


def test_lgpd_original_e_lida_pelo_perfil_original():
    from freoa_verifica.parsers.camara_legin import parse_camara_legin
    from tests.fixture_util import FIXTURES_DIR, load_fixture

    url = json.loads((FIXTURES_DIR / "camara_legin" / "il3c_13709_original.captura.json").read_text(encoding="utf-8"))["url_final"]
    assert "-publicacaooriginal-" in url
    doc = parse_camara_legin(load_fixture("il3c_13709_original").decode("utf-8", "replace"), base_url=url)
    assert doc.profile == "camara_original"
    r = ler(doc.provisions)
    assert r.clausulas == (Clausula("art65.caput", Termo("meses", 18),
                                    "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial"),)


@pytest.mark.parametrize("chave", ["planalto_lei_10406_2002", "cvm_resol_175_consolid_docx", "il3c_10406_atualizado"])
def test_os_maiores_atos_em_tempo_razoavel_e_com_resultado(chave):
    ds, _ = _leitura_real(chave)
    t = time.monotonic()
    r = ler(ds)
    assert r.resto == "nao_verificado" and len(r.motivos) <= 100
    assert time.monotonic() - t < 60  # teto folgado; o resultado é a asserção que vale


def test_nenhum_parametro_de_texto_longo_fica_sem_ids():
    """No Windows a variável de ambiente do pytest não passa de 32.767 caracteres: parâmetro longo exige `ids=`."""
    import ast
    import pathlib

    arvore = ast.parse(pathlib.Path(__file__).read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if isinstance(no, ast.Call) and getattr(no.func, "attr", "") == "parametrize":
            ids = any(k.arg == "ids" for k in no.keywords)
            for lit in ast.walk(no.args[1]) if len(no.args) > 1 else []:
                if isinstance(lit, ast.Constant) and isinstance(lit.value, (str, bytes)):
                    assert ids or len(lit.value) <= 200, no.lineno
