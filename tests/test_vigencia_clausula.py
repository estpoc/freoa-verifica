"""Task L2.1: leitura da cláusula de vigência. Frases literais de leis federais; nenhum teste usa rede."""

from __future__ import annotations

import copy

import pytest

from freoa_verifica.parsers.model import Annotation, ParsedDocument, Provision, QuotedAmendment, Redaction
from freoa_verifica.vigencia import (
    Clausula,
    Termo,
    _extenso_para_int,
    ler_clausulas,
    ler_clausulas_com_marcas,
    ler_producao_de_efeitos,
)

FRASE_RF4 = "Esta Lei entra em vigor na data de sua publicação, exceto quanto ao art. 5º, que entra em vigor em 90 dias"
FRASE_PUB = "Esta Lei entra em vigor na data de sua publicação."


def prov(path: str, texto: str, **kw) -> Provision:
    return Provision(path, path, "", redactions=[Redaction(texto, False, 0)], **kw)


def ato(*textos: str, caminho: str = "art9") -> list[Provision]:
    """Dois artigos materiais (art1, art5) e a cláusula no `caminho` dado."""
    return [prov("art1", "Fica instituído o programa."), prov("art5", "Os recursos serão aplicados."),
            prov(caminho, textos[0])] + [prov(f"art{10 + i}", t) for i, t in enumerate(textos[1:])]


def uma(texto: str) -> Clausula:
    r = ler_clausulas(ato(texto), leitura_completa=True)
    assert len(r) == 1, r
    return r[0]


# --- os sete casos do plano --------------------------------------------------------------------------------------

def test_publicacao():
    assert ler_clausulas(ato(FRASE_PUB), leitura_completa=True) == [
        Clausula("art9", "geral", Termo("publicacao", None), "Esta Lei entra em vigor na data de sua publicação")]


def test_prazo_em_dias_com_extenso():
    c = uma("Esta Lei entra em vigor após decorridos 90 (noventa) dias de sua publicação oficial.")
    assert c.termo == Termo("dias", 90) and c.alvos == "geral"


def test_clausula_com_remissao_a_outro_artigo_da_datas_distintas():
    # Review Focus 4
    r = ler_clausulas(ato(FRASE_RF4), leitura_completa=True)
    assert r == [
        Clausula("art9", "geral", Termo("publicacao", None), "Esta Lei entra em vigor na data de sua publicação"),
        Clausula("art9", ("art5",), Termo("dias", 90), "exceto quanto ao art. 5º, que entra em vigor em 90 dias"),
    ]


def test_data_certa():
    assert uma("Esta Lei entra em vigor em 1º de janeiro de 2027.").termo == Termo("data_certa", "2027-01-01")


def test_producao_de_efeitos_nao_e_clausula():
    ds = ato("Esta Lei produz efeitos a partir do primeiro dia do exercício seguinte.")
    for completa in (True, False):
        assert ler_clausulas(ds, leitura_completa=completa) == []
    assert ler_producao_de_efeitos(ds) == [{
        "dispositivo_fonte": "art9", "alvos": "geral", "qualificador": None, "data": None,
        "texto": "Esta Lei produz efeitos a partir do primeiro dia do exercício seguinte"}]
    assert "producao_de_efeitos_declarada" in ler_clausulas_com_marcas(ds, leitura_completa=True).marcas


def test_silencio_so_com_leitura_completa():
    ds = [prov("art1", "Fica instituído o programa."), prov("art2", "Revogam-se as disposições em contrário.")]
    assert ler_clausulas(ds, leitura_completa=True) == [Clausula("", "geral", Termo("silencio", None), "")]
    assert ler_clausulas(ds, leitura_completa=False) == []


def test_remissao_ilegivel_devolve_vazio_e_marca():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, exceto quanto ao art. 5º da Lei nº 123, "
             "que entra em vigor em 90 dias")
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    assert ler_clausulas(ds, leitura_completa=True) == []


# --- espécies e formas da frase ----------------------------------------------------------------------------------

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
])
def test_publicacao_formas(texto):
    assert uma(texto).termo == Termo("publicacao", None)


@pytest.mark.parametrize("texto, esperado", [
    ("Esta Lei entra em vigor após decorridos 180 (cento e oitenta) dias de sua publicação oficial.", Termo("dias", 180)),
    ("Esta Lei entra em vigor 45 dias após a data de sua publicação.", Termo("dias", 45)),
    ("Esta Lei entra em vigor um ano após a sua publicação.", Termo("anos", 1)),
    ("Esta Lei entra em vigor seis meses após a sua publicação.", Termo("meses", 6)),
    ("Esta Lei entra em vigor noventa dias depois de sua publicação.", Termo("dias", 90)),
    ("Esta Lei entra em vigor em 120 dias.", Termo("dias", 120)),
    ("Esta Lei entra em vigor em 1º de janeiro de 2027.", Termo("data_certa", "2027-01-01")),
    ("Esta Lei entra em vigor em 15/03/2028.", Termo("data_certa", "2028-03-15")),
])
def test_prazos_e_datas(texto, esperado):
    assert uma(texto).termo == esperado


@pytest.mark.parametrize("n, esperado", [("noventa", 90), ("cento e oitenta", 180), ("trezentos e sessenta e cinco", 365),
                                         ("dezesseis", 16), ("noventa e cento", None), ("e dez", None), ("", None)])
def test_extenso(n, esperado):
    assert _extenso_para_int(n) == esperado


def test_cauda_de_revogacao_e_lida_e_nao_confundida():
    r = ler_clausulas(ato("Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário."),
                      leitura_completa=True)
    assert [c.termo for c in r] == [Termo("publicacao", None)]
    assert r[0].texto == "Esta Lei entra em vigor na data de sua publicação"
    # cauda que traz outra regra de vigor ou de efeitos não é cauda: abstenção
    for t in ("Esta Lei entra em vigor na data de sua publicação, revogado o art. 3º a partir de 1º de janeiro de 2030.",
              "Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário "
              "que dificultem a aplicação.",
              "Esta Lei entra em vigor na data de sua publicação, revogado o art. 3º após 90 dias."):
        assert ler_clausulas(ato(t), leitura_completa=True) == []


def test_cauda_de_revogacao_com_citacao_de_atos():
    assert uma("Esta Lei entra em vigor na data de sua publicação, revogados o art. 5º da Lei nº 8.112, "
               "de 11 de dezembro de 1990, e o Decreto-Lei nº 200, de 1967.").termo == Termo("publicacao", None)


def test_vigor_com_producao_de_efeitos_separa_as_duas_coisas():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2027.")
    r = ler_clausulas(ds, leitura_completa=True)
    assert r == [Clausula("art9", "geral", Termo("publicacao", None), "Esta Lei entra em vigor na data de sua publicação")]
    assert ler_producao_de_efeitos(ds) == [{
        "dispositivo_fonte": "art9", "alvos": "geral", "qualificador": None, "data": "2027-01-01",
        "texto": "produzindo efeitos a partir de 1º de janeiro de 2027"}]


def test_vigor_com_efeitos_financeiros_e_descricao_livre():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, produzindo efeitos financeiros "
             "a partir do primeiro dia do exercício seguinte.")
    assert [c.termo for c in ler_clausulas(ds, leitura_completa=False)] == [Termo("publicacao", None)]
    assert ler_producao_de_efeitos(ds)[0]["qualificador"] == "financeiros"


def test_efeitos_que_misturam_vigor_ou_excecao_abstem():
    for t in ("Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2027, "
              "exceto o art. 5º.",
              "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir do dia em que entra em vigor "
              "o regulamento."):
        assert ler_clausulas(ato(t), leitura_completa=True) == []
        assert ler_producao_de_efeitos(ato(t)) == []


# --- escalonada: alvos --------------------------------------------------------------------------------------------

def test_excecao_com_varios_artigos_e_com_datas():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, exceto os arts. 1º e 5º, que entram em vigor "
             "em 1º de fevereiro de 2028.")
    r = ler_clausulas(ds, leitura_completa=True)
    assert [(c.alvos, c.termo) for c in r] == [("geral", Termo("publicacao", None)),
                                               (("art1", "art5"), Termo("data_certa", "2028-02-01"))]


def test_excecao_com_inciso_e_paragrafo():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, exceto o inciso II do art. 5º, que entra em vigor "
             "em 60 dias.")
    ds.append(prov("art5.inc2", "dado."))
    assert ler_clausulas(ds, leitura_completa=True)[1].alvos == ("art5.inc2",)


def test_alvo_que_nao_existe_e_ilegivel():
    ds = ato("Esta Lei entra em vigor na data de sua publicação, exceto quanto ao art. 77, que entra em vigor em 90 dias.")
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",) and r.motivos == (("art9", "alvo_inexistente"),)


@pytest.mark.parametrize("texto", [
    # intervalo de artigos não se expande
    "Esta Lei entra em vigor na data de sua publicação, exceto os arts. 1º a 5º, que entram em vigor em 90 dias.",
    # caput de artigo: o artigo inteiro ou só o caput?
    "Esta Lei entra em vigor na data de sua publicação, exceto o caput do art. 5º, que entra em vigor em 90 dias.",
    # exceção sem a data do dispositivo excetuado
    "Esta Lei entra em vigor na data de sua publicação, exceto o art. 5º.",
    "Esta Lei entra em vigor na data de sua publicação, salvo o art. 5º, que entra em vigor quando regulamentado.",
])
def test_excecoes_que_a_gramatica_nao_le_abstem(texto):
    r = ler_clausulas_com_marcas(ato(texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


# --- abstenções ---------------------------------------------------------------------------------------------------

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
    "Esta Lei entra em vigor em 1º de janeiro de ٢٠٢٧.",  # algarismos não ASCII
    "Esta Lei entra em vigor em ٩٠ dias.",
    "Esta Lei entra em vigor após ٩٠ dias de sua publicação.",
    "Esta Lei entra em vigor em 90 dias de sua publicação ou na data da regulamentação.",
    "Os arts. 3º e 4º desta Lei entram em vigor em 90 dias.",  # frase de vigor que não é do tipo "Esta Lei ..."
])
def test_o_que_nao_casa_inteiro_e_abstencao_com_marca(texto):
    r = ler_clausulas_com_marcas(ato(texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


def test_duas_clausulas_em_artigos_diferentes_abstem_com_marca():
    ds = ato(FRASE_PUB, "Esta Lei entra em vigor em 1º de janeiro de 2027.")
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausulas_multiplas",)


def test_dispositivo_revogado_ou_ambiguo_com_regra_de_vigor_bloqueia_tudo():
    revogado = Provision("art2", "art2", "", redactions=[
        Redaction("O art. 5º entra em vigor em 1º de janeiro de 2030.", False, 0, [Annotation("revogado", "(Revogado)")])])
    ambiguo = prov("art2", "O art. 5º entra em vigor em 1º de janeiro de 2030.", ambiguous=True)
    for d in (revogado, ambiguo):
        for completa in (True, False):
            r = ler_clausulas_com_marcas(ato(FRASE_PUB) + [d], leitura_completa=completa)
            assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
            assert r.motivos == (("art2", "radical_de_vigencia_em_dispositivo_indisponivel"),)


def test_dispositivo_indisponivel_que_menciona_vigencia_impede_o_silencio():
    base = [prov("art1", "Fica instituído o programa.")]
    revogado = Provision("art2", "art2", "", redactions=[
        Redaction("Os efeitos do contrato são anuais.", False, 0, [Annotation("revogado", "x")])])
    r = ler_clausulas_com_marcas(base + [revogado], leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("silencio_nao_afirmado",)
    # revogado que não fala de vigência não impede o silêncio
    morto = Provision("art2", "art2", "", redactions=[Redaction("Dispositivo", False, 0, [Annotation("revogado", "x")])])
    assert ler_clausulas(base + [morto], leitura_completa=True)[0].termo.tipo == "silencio"


def test_redacao_riscada_ou_concorrente_com_regra_de_vigor_bloqueia():
    antiga = Provision("art2", "art2", "", redactions=[
        Redaction("Esta Lei entra em vigor em 90 dias.", True, 0), Redaction("Texto novo.", False, 1)])
    concorrente = Provision("art2", "art2", "", redactions=[Redaction("Texto.", False, 0)],
                            concurrent_redactions=[Redaction("O art. 5º vigora a partir de 2030.", False, 1)])
    for d in (antiga, concorrente):
        r = ler_clausulas_com_marcas(ato(FRASE_PUB) + [d], leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


def test_texto_citado_de_outra_lei_fica_fora_da_lista_e_aspas_soltas_nao_escondem_nada():
    citado = "Esta Lei entra em vigor em 1º de janeiro de 2030."
    alterador = prov("art1", "O art. 9º da Lei nº 1.234, de 1990, passa a vigorar com a seguinte redação:")
    # o modelo separa o texto citado (QuotedAmendment); a lista de dispositivos não o traz
    doc = ParsedDocument("planalto", "t", "Lei", None, "", provisions=[alterador, prov("art2", FRASE_PUB)],
                         amendments=[QuotedAmendment("art1", "art. 9º da Lei nº 1.234", "art. 9º", citado)])
    r = ler_clausulas_com_marcas(doc.provisions, leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == ()
    sem = ler_clausulas_com_marcas(doc.provisions[:1], leitura_completa=True)
    assert sem.clausulas == () and sem.marcas == ("silencio_nao_afirmado",)
    # aspas no texto do dispositivo não são o modelo marcando alteração: nada some
    _abstem('x" O art. 5º entra em vigor em 2030. "y')
    _abstem(f'O art. 9º da Lei nº 1.234 passa a vigorar assim: "Art. 9º {citado}"')


def test_leitura_incompleta_so_bloqueia_o_silencio():
    assert ler_clausulas(ato(FRASE_PUB), leitura_completa=False) == ler_clausulas(ato(FRASE_PUB), leitura_completa=True)
    assert [c.termo.tipo for c in ler_clausulas(ato(FRASE_RF4), leitura_completa=False)] == ["publicacao", "dias"]
    assert ler_clausulas([], leitura_completa=True) == []


# --- propriedades -------------------------------------------------------------------------------------------------

CASOS = [FRASE_PUB, FRASE_RF4, "Esta Lei entra em vigor em 1º de janeiro de 2027.",
         "Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário.",
         "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2027.",
         "Art. 9º - Esta   Lei entra em vigor após 90 dias de sua publicação.", "Esta Lei produz efeitos a partir de 2028."]


@pytest.mark.parametrize("texto", CASOS)
def test_funcao_pura_entrada_intacta_e_texto_literal(texto):
    ds = ato(texto)
    antes = copy.deepcopy(ds)
    primeira = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert ler_clausulas_com_marcas(ds, leitura_completa=True) == primeira
    assert ds == antes
    literais = {p.path: " ".join(p.current_text().split()) for p in ds}
    for c in primeira.clausulas:
        assert c.texto and c.texto in literais[c.dispositivo_fonte]
    for e in primeira.producao_de_efeitos:
        assert e["texto"] in literais[e["dispositivo_fonte"]]


# --- gramática legível estreita, cauda e alvos ------------------------------------------------------------------

def _abstem(*textos: str, marca: str = "clausula_ilegivel", completa: bool = True) -> None:
    r = ler_clausulas_com_marcas(ato(*textos), leitura_completa=completa)
    assert r.clausulas == () and marca in r.marcas, (textos, r)


@pytest.mark.parametrize("texto", [
    "Esta Lei vigorará 2 (dois) anos a contar de sua publicação.",  # duração, não vacatio
    "Esta Lei terá vigência em 60 dias.",
    "Esta Lei vigorará em 31 de dezembro de 2027.",
    "Esta Lei vigora a partir de sua publicação.",
    "Esta Lei tem vigência na data de sua publicação.",
    "Esta Lei entra em vigência na data de sua publicação.",
])
def test_so_entra_em_vigor_e_verbo_de_clausula(texto):
    _abstem(texto)


@pytest.mark.parametrize("texto", [
    "Esta Lei entram em vigor na data de sua publicação.",
    "Esta Lei entrarão em vigor em 90 dias.",
])
def test_formas_plurais_do_verbo_de_entrada_sao_lidas(texto):
    assert uma(texto).termo.tipo in ("publicacao", "dias")


@pytest.mark.parametrize("cauda", [
    "revogada a Lei nº 1.234 em 1º de janeiro de 2030",
    "revogados, em 1º de janeiro de 2030, os arts. 3º e 4º",
    "e revoga, em 31 de dezembro de 2030, o art. 5º",
    "revogadas as disposições em contrário; o art. 5º, em 1º de janeiro de 2028",
    "revogadas as disposições em contrário a partir de 2030",
    "revogadas as disposições em contrário após 90 dias",
    "revogadas as disposições em contrário quando regulamentada",
    "revogadas as disposições em contrário no prazo de 90 dias",
    "revogada a Lei nº 1 até 2030",
    "revogada a Lei nº 1 em 2030",
    "revogada a Lei nº 1 em 90 dias",
])
def test_cada_trava_da_cauda_de_revogacao(cauda):
    _abstem(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.")


def test_cauda_legitima_com_data_do_ato_citado():
    assert uma("Esta Lei entra em vigor na data de sua publicação, revogada a Lei nº 1.234, de 3 de maio de 1990.").termo == \
        Termo("publicacao", None)


def _excecao(esc: str, f2: str = "em 90 dias") -> str:
    return f"Esta Lei entra em vigor na data de sua publicação, exceto {esc}, que entram em vigor {f2}."


def test_alvos_paragrafo_paragrafo_unico_e_artigo_com_letra():
    ds = ato(_excecao("o § 2º do art. 5º")) + [prov("art5.par2", "x")]
    assert ler_clausulas(ds, leitura_completa=True)[1].alvos == ("art5.par2",)
    ds = ato(_excecao("o parágrafo único do art. 5º")) + [prov("art5.parunico", "x")]
    assert ler_clausulas(ds, leitura_completa=True)[1].alvos == ("art5.parunico",)
    ds = ato(_excecao("o art. 2º-A")) + [prov("art2-A", "x")]
    assert ler_clausulas(ds, leitura_completa=True)[1].alvos == ("art2-A",)


@pytest.mark.parametrize("esc", [
    "os arts. 5º e 5º",            # alvo repetido
    "o art. 9",                    # o próprio dispositivo da cláusula
    "os arts. 5º e 77",            # o segundo não existe: todos os alvos são conferidos
    "os arts. 77 e 5º",            # o primeiro não existe
    "os arts. 1º e 5º do Decreto nº 10",  # outro ato: nada se aproveita do primeiro item
    "os arts. 5º e sexto",         # item ilegível depois de um válido
    "os arts. 5º e 6º-B",          # artigo com letra que não existe
])
def test_alvos_invalidos_abstem_a_frase_inteira(esc):
    _abstem(_excecao(esc))


def test_o_proprio_dispositivo_como_alvo_no_perfil_com_caput():
    ds = [prov("art1", "x"), prov("art9", "Art. 9º ..."),
          prov("art9.caput", "Art. 9º " + _excecao("o art. 9"))]
    _abstem(_excecao("o art. 9"))
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.motivos == (("art9.caput", "alvo_e_o_proprio_dispositivo"),)


def test_sobra_depois_de_fecho_ou_de_qualquer_outro_trecho_abstem():
    _abstem("Esta Lei entra em vigor na data de sua publicação. Brasília, 5 de maio de 2020. § 1º O art. 5º entra em vigor em 2030.")
    _abstem("Esta Lei entra em vigor na data de sua publicação. Brasília, 5 de maio de 2020.")


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor em 90 dias e meio.",                           # prazo sem `$`
    "Esta Lei entra em vigor em 90 (noventa) dias, a critério do governo.",
    "Esta Lei entra em vigor após 90 dias de sua publicação oficial, se regulamentada.",
    "Esta Lei entra em vigor em 1º de janeiro de 2027 ou antes.",           # data certa sem `$`
    "Esta Lei entra em vigor em 1º de janeiro de 2027, se regulamentada.",
    "Esta Lei entra em vigor na data de sua publicação, desde que regulamentada.",  # publicação sem `$`
    "Esta Lei entra em vigor em 90 (noventta) dias.",                       # extenso ilegível entre parênteses
    "Fica estabelecido que esta Lei entra em vigor em 90 dias.",            # verbo sem âncora no início
    "Informa-se que esta Lei entra em vigor na data de sua publicação.",
])
def test_so_a_frase_inteira_vale(texto):
    _abstem(texto)


def test_clausula_legivel_nao_sobrevive_a_marca_em_outro_dispositivo():
    for outro in ("O art. 5º entra em vigor em 1º de janeiro de 2030.", "Os arts. 3º e 4º entram em vigor em 90 dias."):
        r = ler_clausulas_com_marcas(ato(FRASE_PUB, outro), leitura_completa=False)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
        assert ler_clausulas(ato(FRASE_PUB, outro), leitura_completa=False) == []


# --- efeitos: gramática fechada -----------------------------------------------------------------------------------

def test_efeitos_com_resto_livre_abstem_a_frase_inteira():
    _abstem("Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 1º de janeiro de 2028, "
            "quanto ao art. 5º, e a partir da publicação, quanto aos demais.")
    _abstem("Esta Lei produz efeitos a partir de 1º de janeiro de 2028, quanto ao art. 5º.")
    assert ler_producao_de_efeitos(ato("Esta Lei produz efeitos a partir de 1º de janeiro de 2028, quanto ao art. 5º.")) == []


def test_efeitos_do_plano_nunca_viram_clausula_nem_silencio():
    texto = "produzindo efeitos a partir do primeiro dia do exercício seguinte"
    for t in (texto, texto + ".", "Esta Lei produz efeitos a partir do primeiro dia do exercício seguinte"):
        for completa in (True, False):
            ds = ato(t)
            assert ler_clausulas(ds, leitura_completa=completa) == []
        assert [e["texto"].rstrip(".") for e in ler_producao_de_efeitos(ds)][0].endswith("exercício seguinte")
        assert ler_producao_de_efeitos(ds)[0]["data"] is None  # termo relativo: só o trecho literal


def test_efeitos_com_alvos_ficam_registrados_com_os_alvos():
    ds = ato("Os arts. 1º e 5º produzem efeitos a partir de 1º de janeiro de 2027.")
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.producao_de_efeitos == ({
        "dispositivo_fonte": "art9", "alvos": ("art1", "art5"), "qualificador": None, "data": "2027-01-01",
        "texto": "Os arts. 1º e 5º produzem efeitos a partir de 1º de janeiro de 2027"},)
    _abstem("Os arts. 1º e 77 produzem efeitos a partir de 1º de janeiro de 2027.")


# --- detector de regra de vigor fora da cláusula ------------------------------------------------------------------

REGRAS_FORA = [
    "O art. 5º passa a vigorar a partir de 1º de janeiro de 2028.",
    "O art. 5º passará a viger em 90 dias.",
    "O art. 5º vigora a partir de 1º de janeiro de 2028.",
    "O art. 5º vigorará em 1º de janeiro de 2028.",
    "O art. 5º terá vigência a partir de 1º de janeiro de 2028.",
    "O art. 5º tem vigência em 90 dias.",
    "O art. 5º vigerá a partir de 1º de janeiro de 2028.",
    "O art. 5º vige a partir de 1º de janeiro de 2028.",
    "A vigência do art. 5º inicia-se em 1º de janeiro de 2028.",
    "A vigência do art. 5º começa em 1º de janeiro de 2028.",
    "A vigência do art. 5º iniciará em 1º de janeiro de 2028.",
    "A vigência do art. 5º se iniciará em 1º de janeiro de 2028.",
    "A vigência do art. 5º começará em 1º de janeiro de 2028.",
    "A vigência do art. 5º tem início em 1º de janeiro de 2028.",
    "Fica suspensa a vigência do art. 5º.",
    "Fica prorrogada a vigência do art. 5º.",
    "Fica diferida a vigência do art. 5º.",
    "A vigência do art. 5º fica condicionada à regulamentação.",
    "O art. 5º tem sua vigência diferida.",
    "O art. 5º tem sua vigência a partir de 1º de janeiro de 2030.",
    "O disposto no art. 5º somente se aplica a partir de 1º de janeiro de 2028.",
    "O art. 5º aplica-se a partir de 1º de janeiro de 2028.",
    "O art. 5º começará a vigorar em 90 dias.",
    "O art. 5º estará em vigor a partir de 1º de janeiro de 2028.",
    "O art. 5º fica em vigor a partir de 1º de janeiro de 2030.",
    "O art. 5º está em vigor desde 1º de janeiro de 2030.",
    "O art. 5º ficará sem vigor até 2030.",
    "O início da vigência deste artigo é 1º de janeiro de 2028.",
    "O art. 5º tem eficácia a partir de 1º de janeiro de 2028.",
    "A entrada em vigor do art. 5º dar-se-á em 1º de janeiro de 2028.",
    "A entrada em vigor do art. 5º ocorrerá em 90 dias.",
    "O Poder Executivo fixará a data de entrada em vigor do art. 5º.",
    "A data da entrada em vigor do art. 5º é 1º de janeiro de 2030.",
    "O regime da data da entrada em vigor desta Lei prevalece.",
    "Os efeitos tributários da sua entrada em vigor serão publicados.",
    "O art. 5º entra em vigor em 1º de janeiro de 2028.",
    "O art. 5º entra, em 90 dias, em vigor.",
    "Os arts. 3º e 4º entram em vigor em 90 dias.",
    "O art. 5º deverá entrar em vigor em 2030.",
    "O art. 5º só poderá entrar em vigor após a regulamentação.",
    "O art. 5º, entrando em vigor em 2030, prevalece.",
    "O art. 5º deverá vigorar em 2030.",
    "O art. 5º deverá viger a partir de 2030.",
    "O art. 5º, vigorando a partir de 2030, prevalece.",
    "Quando deverá entrar em vigor, o art. 5º será publicado.",
    "O art. 5º vi- gora em 90 dias.",
    "A partir de 1º de janeiro de 2028, o art. 3º da Lei nº 1.234 passa a vigorar com a seguinte redação:",
    "O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte redação, a partir de 1º de janeiro de 2030:",
    "O art. 3º da Lei nº 1.234 vigorará com as seguintes alterações, a partir de 1º de janeiro de 2030:",
    "A Lei nº 1.234 passa a vigorar acrescida do seguinte § 2º, com vigência a partir de 1º de janeiro de 2030:",
    "O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte redação até 31 de dezembro de 2030:",
]


@pytest.mark.parametrize("outro", REGRAS_FORA)
def test_radical_de_vigencia_fora_de_mencao_bloqueia_a_clausula(outro):
    for ds in (ato(FRASE_PUB, outro), ato(outro, FRASE_PUB), ato(FRASE_PUB) + [prov("art9.par1", outro)]):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), outro


# menção (consumida por inteiro) e a forma vizinha que é regra: os dois sentidos, par a par
PARES = [
    ("O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte redação:", "O art. 3º da Lei nº 1.234 passa a vigorar em 1º de janeiro de 2030."),
    ("A Lei nº 1.234 passa a vigorar com as seguintes alterações:", "A Lei nº 1.234 vigorará com as seguintes alterações, em 90 dias:"),
    ("O art. 3º da Lei nº 1.234 passa a vigorar acrescido do seguinte parágrafo:", "O art. 3º passa a vigorar acrescido do seguinte parágrafo, a contar de 2030:"),
    ("O art. 3º da Lei nº 1.234 vigorará com a seguinte redação:", "O art. 3º da Lei nº 1.234 vigorará após 90 dias com a seguinte redação:"),
    ("Os prazos correm a partir da entrada em vigor desta Lei.", "Os prazos correm da entrada em vigor desta Lei."),
    ("O regulamento será editado até a entrada em vigor desta Lei.", "O regulamento define a entrada em vigor desta Lei."),
    ("O ato será praticado após a entrada em vigor desta Lei.", "A entrada em vigor desta Lei será em 2030."),
    ("Nada se pratica antes da entrada em vigor desta Lei.", "Nada impede a entrada em vigor desta Lei."),
    ("Aplica-se a regra desde a entrada em vigor desta Lei.", "A data de entrada em vigor desta Lei será definida."),
    ("O ato vale a contar da entrada em vigor desta Lei.", "O prazo conta da data da entrada em vigor desta Lei."),
    ("Os prazos contados da entrada em vigor desta Lei serão publicados.", "Os prazos contam-se na entrada em vigor desta Lei."),
    ("O ato vale quando da entrada em vigor desta Lei.", "O ato vale com a entrada em vigor desta Lei."),
    ("O ato vale por ocasião da entrada em vigor desta Lei.", "O ato vale pela entrada em vigor desta Lei."),
    ("O ato vale na data da entrada em vigor desta Lei.", "O ato vale da data da entrada em vigor desta Lei."),
    ("No dia em que esta Lei entrar em vigor, cessa o regime anterior.", "No dia em que esta Lei deverá entrar em vigor, cessa o regime anterior."),
    ("Quando esta Lei entrar em vigor, o regulamento será publicado.", "Quando só poderá entrar em vigor, o regulamento será publicado."),
    ("A legislação em vigor continua aplicável.", "A legislação em vigor a partir de 2030 será aplicável."),
    ("As normas vigentes são mantidas.", "As normas vigentes desde 2030 são mantidas."),
    ("O prazo de vigência do contrato é fixo.", "O prazo e a vigência do contrato são de 12 meses."),
    ("O período de vigência do contrato é fixo.", "A vigência do contrato é de 12 meses."),
    ("Durante a vigência do contrato, o preço é fixo.", "Com a vigência do contrato, o preço é fixo."),
    ("Na vigência desta Lei, o preço é fixo.", "Sem a vigência desta Lei, o preço é fixo."),
    ("O término da vigência do contrato é fixo.", "O início da vigência do contrato ocorre em 12 meses."),
    ("O ato vale até a data de entrada em vigor desta Lei.", "A data de entrada em vigor do art. 5º é 1º de janeiro de 2030."),
    ("Os atos após a data de entrada em vigor desta lei são válidos.", "O Poder Executivo fixará a data de entrada em vigor do art. 5º."),
    ("Vale a partir da data de entrada em vigor desta Lei.", "Vale a data de entrada em vigor desta Lei."),
    ("Aplica-se facultativamente antes da vigência desta Lei.", "Aplica-se a partir da vigência do art. 5º."),
    ("Os atos durante a vigência desta Lei são válidos.", "Os atos após a vigência da Lei nº 9 são válidos."),
    ("Os atos até a vigência desta Lei são válidos.", "Os atos desde a vigência desta Portaria são válidos."),
    ("Os atos após a vigência desta Lei são válidos.", "A vigência desta Lei inicia-se em 1º de janeiro de 2030."),
    ("A partir da vigência desta Lei, os contratos correm.", "Fica prorrogada a vigência desta Lei."),
    ("Os atos anteriormente à vigência desta Lei são válidos.", "Os atos desde a vigência desta Lei inicia-se em 2030."),
    ("O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte alteração:", "O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte alteração, a partir de 1º de janeiro de 2030:"),
    ("O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte modificação:", "O art. 3º da Lei nº 1.234 passa a vigorar com a seguinte alteração em 90 dias:"),
]
MENCOES = [m for m, _ in PARES]
VIZINHAS = [v for _, v in PARES]


@pytest.mark.parametrize("mencao", MENCOES)
def test_mencao_da_lista_fechada_nao_bloqueia(mencao):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, mencao), leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == (), mencao


# Menções legítimas que a frase inteira passa a reprovar: tempo ou condição fora do trecho da menção (prazo, dias, meses,
# "Quando entrar em vigor" sem sujeito, "ocorre"). Abstêm de propósito.
ABSTEM_POR_TEMPO_NA_FRASE = [
    "Aplica-se o prazo desde a entrada em vigor desta Lei.", "O prazo é de 90 dias a contar da entrada em vigor desta Lei.",
    "Quando entrar em vigor, o regulamento será publicado.", "O prazo de vigência do contrato é de 12 meses.",
    "O período de vigência do contrato é de 12 meses.", "O término da vigência do contrato ocorre em 12 meses.",
    "O prazo vale até a data de entrada em vigor desta Lei.", "A partir da vigência desta Lei, o prazo corre.",
    "Após a entrada em vigor desta Lei, no prazo de 90 dias, o Executivo regulamentará a matéria.",
]


@pytest.mark.parametrize("texto", ABSTEM_POR_TEMPO_NA_FRASE)
def test_mencao_com_tempo_fora_do_trecho_abstem(texto):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


@pytest.mark.parametrize("vizinha", VIZINHAS)
def test_forma_vizinha_da_mencao_bloqueia(vizinha):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, vizinha), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), vizinha


def test_mencao_impede_silencio_mas_nao_ha_clausula():
    for mencao in MENCOES:
        r = ler_clausulas_com_marcas(ato(mencao), leitura_completa=True)
        # nunca silêncio; sem cláusula do ato, a menção à vigência "desta Lei" não é consumida e bloqueia
        assert r.clausulas == () and r.marcas in (("silencio_nao_afirmado",), ("clausula_ilegivel",)), mencao


def test_rubrica_e_titulos_tambem_sao_varridos():
    for kw in ({"rubrica": "Da vigência"}, {"headings": ["CAPÍTULO V - DA VIGÊNCIA E DA REVOGAÇÃO"]}):
        ds = [prov("art1", "Fica instituído o programa.", **kw), prov("art9", FRASE_PUB)]
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    ds = [prov("art1", "Fica instituído o programa.", rubrica="Da vigência")]
    assert ler_clausulas_com_marcas(ds, leitura_completa=True).marcas == ("clausula_ilegivel",)  # nunca silêncio


def test_clausula_em_anexo_nao_e_a_clausula_do_ato():
    ds = [prov("art1", "Fica instituído o programa."), prov("anexo-i/art9", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.motivos == (("anexo-i/art9", "clausula_em_anexo"),)


# --- detector de silêncio -----------------------------------------------------------------------------------------

SEM_SILENCIO = [
    "Esta Lei entra em vigência na data de sua publicação.", "Esta Lei passa a vigorar em 1º de janeiro de 2028.",
    "Esta Lei passará a viger em 1º de janeiro de 2028.", "Esta Lei vigerá a partir de 1º de janeiro de 2028.",
    "Esta Lei começa a vigorar em 1º de janeiro de 2028.", "Esta Lei estará em vigor a partir de 1º de janeiro de 2028.",
    "Esta Lei aplica-se a partir de 1º de janeiro de 2028.", "Esta Lei terá eficácia a partir de 1º de janeiro de 2028.",
    "Este Código vigora a partir de 1º de janeiro de 2028.", "O disposto nesta Lei terá vigência em 90 dias.",
    "A vigência desta Lei inicia-se em 1º de janeiro de 2028.", "Esta Lei entra, na data de sua publicação, em vigor.",
    "Entrará esta Lei em vigor na data de sua publicação.", "Esta Lei entra em vi- gor na data de sua publicação.",
    "Os arts. 2º e 3º produzem efeitos a partir de 1º de janeiro de 2028.", "A eficácia desta Lei depende de regulamento.",
]


@pytest.mark.parametrize("texto", SEM_SILENCIO)
def test_nada_que_fale_de_vigencia_ou_efeitos_vira_silencio(texto):
    r = ler_clausulas_com_marcas(ato(texto), leitura_completa=True)
    assert all(c.termo.tipo != "silencio" for c in r.clausulas), texto
    assert r.clausulas == ()


# --- perfil com caput e casos reais -------------------------------------------------------------------------------

def test_artigo_e_caput_com_o_mesmo_texto_contam_uma_clausula():
    frase = "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial."
    ds = [prov("art1", "Fica instituído o programa."),
          prov("art65", "Art. 65 " + frase + "\n§ 1º O disposto vale."),  # agregado: caput + descendentes
          prov("art65.caput", "Art. 65 " + frase), prov("art65.par1", "O disposto vale.")]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.marcas == () and [(c.dispositivo_fonte, c.termo) for c in r.clausulas] == [("art65.caput", Termo("meses", 18))]


def _doc(chave: str, perfil: str):
    from freoa_verifica.parsers.camara_legin import parse_camara_legin
    from freoa_verifica.parsers.planalto import parse_planalto
    from tests.fixture_util import load_fixture
    corpo = load_fixture(chave)
    if perfil == "planalto":
        return parse_planalto(corpo, base_url="https://www.planalto.gov.br/ccivil_03/leis/")
    if perfil == "camara_original":  # a URL da captura ("...-publicacaooriginal-...") é o que seleciona o perfil original
        import json

        from tests.fixture_util import FIXTURES_DIR
        url = json.loads((FIXTURES_DIR / "camara_legin" / f"{chave}.captura.json").read_text(encoding="utf-8"))["url_final"]
        doc = parse_camara_legin(corpo.decode("utf-8", "replace"), base_url=url)
        assert doc.profile == "camara_original"
        return doc
    doc = parse_camara_legin(corpo.decode("utf-8", "replace"))
    assert doc.profile == "camara_atualizado"
    return doc


def test_fixture_real_lgpd_original_meses_18():
    # art63 diz "até a data de entrada em vigor desta Lei": menção; o art65 é lido (conferido à mão no texto original)
    r = ler_clausulas_com_marcas(_doc("il3c_13709_original", "camara_original").provisions, leitura_completa=True)
    assert r.marcas == () and r.clausulas == (Clausula(
        "art65.caput", "geral", Termo("meses", 18), "Esta Lei entra em vigor após decorridos 18 (dezoito) meses de sua publicação oficial"),)


def test_fixture_real_lei_6385_publicacao_apesar_de_mencoes_nas_transitorias():
    r = ler_clausulas_com_marcas(_doc("planalto_lei_6385_1976", "planalto").provisions, leitura_completa=True)
    assert r.marcas == () and r.clausulas == (Clausula(
        "art34", "geral", Termo("publicacao", None), "Esta Lei entrará em vigor na data de sua publicação"),)


def test_fixture_real_resolucao_cvm_080_data_certa():
    from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
    from tests.fixture_util import load_fixture
    # art68: "anteriormente à vigência desta Resolução" (menção ao próprio ato); art69 é lido
    r = ler_clausulas_com_marcas(parse_cvm_docx(load_fixture("cvm_resol_080_consolid_docx")).provisions, leitura_completa=True)
    assert r.marcas == () and r.clausulas == (Clausula(
        "art69", "geral", Termo("data_certa", "2022-05-02"), "Esta Resolução entra em vigor em 2 de maio de 2022"),)


@pytest.mark.parametrize("chave, perfil, motivo", [
    ("planalto_lei_14195_2021", "planalto", "fora_da_gramatica"),   # "... e produzirá efeitos:" + incisos
    ("planalto_lei_14430_2022", "planalto", "cauda_com_data_prazo_ou_vigor"),  # "ressalvada a alínea ..., que entrará em vigor"
    ("planalto_lei_10303_2001", "planalto", "fora_da_gramatica"),   # "aplicando-se, todavia, a partir da data de publicação"
    ("planalto_lei_6404_1976", "planalto", "fora_da_gramatica"),
    ("il3c_13709_atualizado", "camara", "fora_da_gramatica"),       # "entra em vigor:" + incisos
])
def test_fixtures_reais_que_a_gramatica_nao_le_abstem(chave, perfil, motivo):
    r = ler_clausulas_com_marcas(_doc(chave, perfil).provisions, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    assert motivo in {m for _, m in r.motivos}


# --- invariante ---------------------------------------------------------------------------------------------------

TODAS = [FRASE_PUB, FRASE_RF4, *CASOS, *REGRAS_FORA, *MENCOES, *SEM_SILENCIO,
         "Esta Lei vigorará 2 (dois) anos a contar de sua publicação.", _excecao("os arts. 5º e 5º"), _excecao("o art. 9"),
         "Esta Lei entra em vigor na data de sua publicação, revogada a Lei nº 1 em 2030.", "Esta Lei entra em vigor em 90 dias e meio."]


@pytest.mark.parametrize("texto", TODAS)
def test_marca_bloqueante_nunca_acompanha_clausula(texto):
    for ds in (ato(texto), ato(FRASE_PUB, texto), ato(texto, FRASE_PUB)):
        for completa in (True, False):
            r = ler_clausulas_com_marcas(ds, leitura_completa=completa)
            if {"clausula_ilegivel", "clausulas_multiplas"} & set(r.marcas):
                assert r.clausulas == ()
            assert ler_clausulas(ds, leitura_completa=completa) == list(r.clausulas)


# --- silêncio: cada frase isola este detector (ato sem cláusula, só a frase) -----------------------------------------

SEM_SILENCIO_2 = [
    "Esta Lei terá efeitos desde 1º de janeiro de 2027.", "Esta Lei tem efeitos a contar de 1º de janeiro de 2027.",
    "Esta Lei se aplica a partir de 1º de janeiro de 2027.", "Esta Lei será aplicada a partir de 1º de janeiro de 2027.",
    "Esta Lei terá aplicação a partir de 1º de janeiro de 2027.", "Esta Lei surtirá efeitos em 1º de janeiro de 2027.",
    "Os efeitos desta Lei iniciam-se em 1º de janeiro de 2027.", "Esta Lei retroage a 1º de janeiro de 2020.",
    "Os arts. 2º e 3º retroagem a 1º de janeiro de 2020.", "Esta Lei é obrigatória a partir de 1º de janeiro de 2027.",
    "Esta Lei será exigível a partir de 1º de janeiro de 2027.", "Esta Lei é de observância obrigatória após 90 dias.",
    "Esta Lei obriga em todo o país três meses depois de oficialmente publicada.",
    "Esta Lei será executada a partir de 1º de janeiro de 2027.", "Esta Lei entrará em execução em 90 dias.",
    "Esta Lei começará a ter execução em 90 dias.", "Esta Lei valerá a partir de 1º de janeiro de 2027.",
    "Esta Lei vale em 90 dias.", "Esta Lei será publicada e, depois de publicada, aplicada.",
    "Esta Lei vigora desde a publicação.", "Esta Lei, após a sua publicação, será aplicada.",
]


@pytest.mark.parametrize("texto", SEM_SILENCIO_2)
def test_silencio_so_sem_nenhuma_mencao_de_tempo(texto):
    for completa in (True, False):
        r = ler_clausulas_com_marcas(ato(texto), leitura_completa=completa)
        assert r.clausulas == (), texto
    r = ler_clausulas_com_marcas([prov("art1", texto)], leitura_completa=True)
    assert all(c.termo.tipo != "silencio" for c in r.clausulas) and r.clausulas == ()


def test_silencio_com_registro_de_efeitos_nunca():
    for texto in ("Esta Lei terá efeitos desde 1º de janeiro de 2027.", "Esta Lei produz efeitos a partir de 1º de janeiro de 2027."):
        ds = [prov("art1", "Fica instituído o programa."), prov("art2", texto)]
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and "silencio_nao_afirmado" in r.marcas


def _so_no_riscado(texto):
    return Provision("art2", "art2", "", redactions=[Redaction(texto, True, 0), Redaction("Texto sem tempo.", False, 1)])


def test_mencao_de_vigencia_so_em_texto_riscado_impede_o_silencio():
    for texto in ("Vigorará em 90 dias.", "Os efeitos serão anuais.", "Aplica-se a partir de 2030."):
        r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), _so_no_riscado(texto)], leitura_completa=True)
        assert all(c.termo.tipo != "silencio" for c in r.clausulas), texto


def test_agregado_com_descendentes_continua_na_varredura_de_silencio():
    ds = [prov("art1", "Fica instituído o programa."), prov("art2", "Art. 2º Fica instituído.\nEsta Lei vige a partir de 2030."),
          prov("art2.caput", "Art. 2º Fica instituído.")]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert all(c.termo.tipo != "silencio" for c in r.clausulas)


@pytest.mark.parametrize("texto", ["Esta Lei vige.", "Esta Lei produz efeitos.", "Esta Lei aplica-se a partir de 2030.",
                                   "Esta Lei produz efeitos a partir de 2030."])
def test_vige_efeitos_e_aplica_se_impedem_o_silencio(texto):
    assert all(c.termo.tipo != "silencio" for c in ler_clausulas([prov("art1", texto)], leitura_completa=True))


# --- cauda: citações de ato saem antes; no resto, nada de tempo -----------------------------------------------------

@pytest.mark.parametrize("cauda", [
    "revogada, em janeiro de 2030, a Lei nº 9",
    "revogada a Lei nº 9 a 1º de janeiro de 2030",
    "revogado o art. 5º em dezembro",
    "revogada a Lei nº 9, de 1990, em 2030",
    "revogada a Lei nº 9 depois de 2030",
    "revogada a Lei nº 9 em junho",
])
def test_cauda_com_mes_ano_ou_data_fora_de_citacao_abstem(cauda):
    _abstem(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.")


@pytest.mark.parametrize("cauda", [
    "revogada a Lei nº 9, de 3 de maio de 1990",
    "revogado o Decreto-Lei nº 200, de 1967, e a Lei Complementar nº 101/2000",
    "revogados o art. 5º da Lei nº 8.112, de 11 de dezembro de 1990, e o art. 7º do Decreto nº 1.000, de 2 de janeiro de 2000",
])
def test_cauda_com_citacoes_fechadas_e_lida(cauda):
    assert uma(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.").termo == Termo("publicacao", None)


# --- sujeito e remissão concordam -------------------------------------------------------------------------------------

@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor na data de publicação desta Portaria.",
    "Esta Lei entra em vigor 90 dias após a data de sua publicação deste Decreto.",
    "Esta Lei entra em vigor na data de sua publicação, exceto o art. 5º deste Código, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, exceto o art. 5º desta Lei Complementar, que entra em vigor em 90 dias.",
    "Esta Portaria entra em vigor na data de publicação desta Lei.",
])
def test_remissao_a_outra_especie_abstem(texto):
    _abstem(texto)


def test_remissao_a_mesma_especie_e_lida():
    assert uma("Esta Lei entra em vigor na data de sua publicação desta Lei.").termo.tipo == "publicacao"
    assert uma("Esta Portaria entra em vigor na data de sua publicação desta Portaria.").termo.tipo == "publicacao"
    assert uma("Este Decreto-Lei entra em vigor na data de sua publicação deste decreto-lei.").termo.tipo == "publicacao"


# --- nunca levanta exceção --------------------------------------------------------------------------------------------

HOSTIS = [
    "", "   ", "\n\t\r", "\x00\x01\x02 Esta Lei entra em vigor em 90 dias \x7f", "‮ Esta Lei ​ entra em vigor",
    "Esta Lei entra em vigor na data de sua publicação, exceto o inciso XIV do art. 5º, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, exceto o inciso XXXXX do art. 5º, que entra em vigor em 90 dias.",
    "Esta Lei entra em vigor na data de sua publicação, exceto o inciso IIII do art. 5º, que entra em vigor em 90 dias.",
    "Os incisos MMMM do art. 5º produzem efeitos a partir de 2030.",
    "Esta Lei entra em vigor em 99999999999999999999 dias.", "Esta Lei entra em vigor em 0000-00-00.",
    "Esta Lei entra em vigor em 00/00/0000.", "Esta Lei entra em vigor em 31/02/2027.", "Esta Lei entra em vigor em 99 de abril de 0000.",
    "Esta Lei entra em vigor, " + "revogada a Lei, " * 3000,
    "Esta Lei entra em vigor na data de sua publicação" + ", exceto " * 800,
    "Esta Lei entra em vigor " + "em 90 dias " * 10000,
    "entra em vigor " * 8000, "vigor " * 20000, "x" * 100000, "Esta Lei " + "(" * 50000,
    "(" * 5000 + "Esta Lei entra em vigor" + ")" * 5000,
    "Esta Lei entra em vigor em " + "um " * 4000 + "dias.",
    "Esta Lei entra em vigor em ٩٠ dias. 𝟗𝟎 ９０", "Os arts. " + "5º, " * 5000 + "produzem efeitos a partir de 2030.",
]


@pytest.mark.parametrize("texto", HOSTIS, ids=[f"hostil{i}" for i in range(len(HOSTIS))])
def test_texto_hostil_nunca_levanta(texto):
    conjuntos = [[prov("art1", texto)]] + ([] if len(texto) > 20000 else [ato(texto), ato(texto, FRASE_PUB)])
    for ds in conjuntos:
        for completa in (True, False):
            r = ler_clausulas_com_marcas(ds, leitura_completa=completa)
            ler_clausulas(ds, leitura_completa=completa)
            ler_producao_de_efeitos(ds)
            if {"clausula_ilegivel", "clausulas_multiplas"} & set(r.marcas):
                assert r.clausulas == ()


def test_provisao_estranha_nunca_levanta():
    estranha = Provision("art1", "art1", "", redactions=[], headings=["", "x"], rubrica=None)
    ler_clausulas_com_marcas([estranha], leitura_completa=True)
    assert ler_clausulas([], leitura_completa=True) == []


@pytest.mark.parametrize("texto", ["Esta Resolução CVM entra em vigor na data de sua publicação.",
                                   "Esta Resolução Conjunta entra em vigor na data de sua publicação.",
                                   "Esta Instrução entra em vigor na data de sua publicação."])
def test_especie_fora_da_lista_abstem(texto):
    _abstem(texto)


@pytest.mark.parametrize("texto", ["Este Código entra em vigor na data de sua publicação.",
                                   "Esta Resolução entra em vigor na data de sua publicação.",
                                   "Esta Instrução Normativa entra em vigor na data de sua publicação.",
                                   "Esta Portaria entra em vigor na data de sua publicação."])
def test_especies_aceitas_como_sujeito(texto):
    assert uma(texto).termo == Termo("publicacao", None)


def test_vigencia_do_proprio_ato_depende_da_especie_do_sujeito():
    for sujeito, frase in (("Esta Resolução", "Aplica-se facultativamente anteriormente à vigência desta Resolução."),
                           ("Esta Portaria", "Os atos praticados antes da vigência desta Portaria são válidos.")):
        clausula = prov("art9", f"{sujeito} entra em vigor na data de sua publicação.")
        r = ler_clausulas_com_marcas([prov("art1", frase), clausula], leitura_completa=True)
        assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == (), frase
        # espécie diferente da do sujeito (ou ato sem cláusula): bloqueia
        r = ler_clausulas_com_marcas([prov("art1", frase), prov("art9", FRASE_PUB)], leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), frase


# --- a frase inteira decide a menção -------------------------------------------------------------------------------

BLOQUEIAM_A = [
    # A1: adjetivo "em vigor" regido por verbo de pôr em vigor, com advérbio no meio ou data/condição depois
    "O art. 5º entrará efetivamente em vigor em 1º de janeiro de 2030.", "O art. 5º só entrará efetivamente em vigor em 2030.",
    "O art. 5º entrará também em vigor em 90 dias.", "Os arts. 5º e 6º entrarão conjuntamente em vigor em 2031.",
    "O art. 5º entrará efetivamente em vigor 90 dias após a publicação.",
    "O art. 5º entrará efetivamente em vigor no dia 1º de janeiro de 2030.",
    "O art. 5º entrará efetivamente em vigor quando regulamentado.", "O art. 5º será posto em vigor por decreto.",
    "O art. 5º só se torna vigente em 2030.", "O art. 5º entrará oportunamente em vigor.",
    "O art. 5º permanece em vigor em 2030.", "O art. 5º continua em vigor.", "O art. 5º fica em vigor.",
    "O art. 5º está em vigor em 2030.", "O art. 5º, em 90 dias, em vigor.", "O art. 5º está em vigor em 1º de janeiro de 2030.",
    # A2: menção nominal com data, condição ou dispositivo do próprio ato na mesma frase
    "O prazo de vigência do art. 5º inicia-se em 2030.", "O período de vigência do art. 5º começa em 1º de janeiro de 2030.",
    "O art. 5º tem prazo de vigência a partir de 2030.", "Quando da entrada em vigor do art. 5º, em 2030, cessam os efeitos.",
    "Desde a sua entrada em vigor, em 1º de janeiro de 2030, o art. 5º rege a matéria.",
    "Até a data de entrada em vigor do art. 5º, que será fixada pelo Poder Executivo, vale o regime antigo.",
    "No dia em que entrar em vigor o art. 5º, em 1º de janeiro de 2030, cessam as regras.",
    "Quando deva entrar em vigor o art. 5º, o Executivo fixará a data.", "Quando o Executivo decidir entrar em vigor, fixará a data.",
    "Quando só entrar em vigor o regulamento, o prazo corre.",
    "Até a vigência desta Lei, que se dará em 2030, vale o regime antigo.",
    "A partir da vigência desta Lei, em 1º de janeiro de 2030, cessa o regime.", "O prazo de vigência desta Lei inicia-se em 2030.",
    "Até a entrada em vigor do regulamento, o art. 5º torna-se obrigatório.",
    "Na data de entrada em vigor do regulamento, o art. 5º torna-se obrigatório.",
    "Quando o prazo de vigência do regulamento começar, cessam as regras.", "A regra de vigência é anual.",
    # A3: comando de alteração só no início da frase e sem tempo ou condição
    "No exercício financeiro seguinte ao da publicação desta Lei, o art. 3º da Lei nº 8.112, de 11 de dezembro de 1990, passa a vigorar "
    "com a seguinte redação:",
    "Na data de publicação do regulamento, o art. 3º da Lei nº 8.112, de 1990, passa a vigorar com a seguinte redação:",
    "O art. 3º, quando regulamentado, passa a vigorar com a seguinte redação:",
    "O art. 3º passa a vigorar, na próxima legislatura, com a seguinte redação:",
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar.", "Nos termos do art. 3º da Lei nº 8.112, de 1990, o art. 4º passa a vigorar "
    "com a seguinte redação:",
    "Quando a decisão " + "da autoridade " * 20 + "entrar em vigor, o prazo corre.",
]


@pytest.mark.parametrize("texto", BLOQUEIAM_A)
def test_frase_inteira_decide_a_mencao_e_o_que_sobra_bloqueia(texto):
    for ds in (ato(FRASE_PUB, texto), ato(texto, FRASE_PUB)):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


def test_mencao_real_de_alteracao_de_outro_ato_continua_consumida():
    texto = "O art. 3º da Lei nº 8.112, de 11 de dezembro de 1990, passa a vigorar com a seguinte redação:"
    assert ler_clausulas(ato(FRASE_PUB, texto), leitura_completa=True) == [
        Clausula("art9", "geral", Termo("publicacao", None), "Esta Lei entra em vigor na data de sua publicação")]


@pytest.mark.parametrize("texto", [
    "Esta Lei tem aplicação imediata.", "Esta Lei passa a valer na data de sua publicação.",
    "Esta Lei terá início em 1º de janeiro de 2027.", "Esta Lei inicia-se em 1º de janeiro de 2027.",
    "Esta Lei será cumprida em todo o país.", "Esta Lei será observada em todo o país.", "Esta Lei é válida em todo o território.",
    "Esta Lei terá validade em 90 dias.", "Esta Lei começa a obrigar no ato de sua publicação.",
    "Esta Lei será exigível com a publicação do regulamento.", "A presente Resolução será publicada.",
    "Este Decreto obriga a todos.",
])
def test_frase_do_proprio_ato_com_publicacao_inicio_validade_ou_observancia_impede_o_silencio(texto):
    for completa in (True, False):
        r = ler_clausulas_com_marcas(ato(texto)[:2] + [prov("art9", texto)], leitura_completa=completa)
        assert r.clausulas == ()
        assert ("silencio_nao_afirmado" in r.marcas) == completa, texto


@pytest.mark.parametrize("entrada", [
    None, [None], [object()], ["Esta Lei"], "texto",
    [Provision("art1", "art1", "", redactions=[Redaction(None, False, 0)])],
    [Provision("art1", "art1", "", redactions=[Redaction(b"texto", False, 0)])],
    [Provision("art1", "art1", "", redactions=[Redaction(7, False, 0)])],
    [Provision("art1", "art1", "", redactions=[])],
    [Provision("art1", "art1", "", redactions=None)],
    [Provision("art1", "art1", "", redactions=[Redaction("Texto.", False, 0)], headings=None)],
    [Provision("art1", "art1", "", redactions=[Redaction("Texto.", False, 0)], headings=[None])],
    [Provision("art1", "art1", "", redactions=[Redaction("Texto.", False, 0)], rubrica=3)],
    [Provision("art1", "art1", "", redactions=[Redaction("Texto.", False, 0)], concurrent_redactions=[Redaction(None, False, 0)])],
    [Provision(None, "art1", "", redactions=[Redaction("Texto.", False, 0)])],
])
def test_entrada_fora_do_formato_abstem_com_marca_e_nunca_levanta(entrada):
    for completa in (True, False):
        r = ler_clausulas_com_marcas(entrada, leitura_completa=completa)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
        assert ler_clausulas(entrada, leitura_completa=completa) == []
        assert ler_producao_de_efeitos(entrada) == []


def test_erro_inesperado_na_leitura_de_um_dispositivo_vira_abstencao(monkeypatch):
    import freoa_verifica.vigencia as v

    def quebra(*a, **k):
        raise ValueError("falha simulada")

    monkeypatch.setattr(v, "_vigor", quebra)
    r = ler_clausulas_com_marcas(ato(FRASE_PUB), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",) and ("art9", "texto_nao_processavel") in r.motivos


# --- resíduos declarados: aplicação e efeitos sem o radical não viram cláusula nem registro de efeitos ----------------

@pytest.mark.parametrize("texto", [
    "O art. 5º só será aplicado a partir de 1º de janeiro de 2030.", "O art. 5º é exigível a partir de 2030.",
    "O art. 5º obriga a partir de 2030.", "O art. 5º surtirá efeitos em 2030.",
    "O disposto no art. 5º produz efeitos após a regulamentação.",
])
def test_aplicacao_e_efeitos_fora_da_gramatica_nunca_viram_clausula_e_impedem_o_silencio(texto):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art2", texto)], leitura_completa=True)
    assert r.clausulas == () and "silencio_nao_afirmado" in r.marcas, texto


# --- silêncio: um caso por alternativa (cada frase traz também o demonstrativo do próprio ato) ----------------------

@pytest.mark.parametrize("texto", [
    "Esta Lei traz vigência plena.", "Esta Lei vigendo, o resto segue.", "Esta Lei vigindo, o resto segue.",
    "Esta Lei produz efeito.", "Esta Lei tem eficácia plena.", "Esta Lei retroage.", "Esta Lei será executada.",
    "Esta Lei vale a partir da posse.", "A medida vale a contar da posse.", "Esta Lei vale desde a posse.",
    "Esta Lei, depois da sua publicada, segue.", "O texto, após a sua publicação, segue.",
    "Esta Lei se aplica em 90 dias.", "Esta Lei obriga em 90 dias.", "Esta Lei é exigível em 90 dias.", "Esta Lei vale em 2030.",
    "Esta Lei valerá em 2030.", "Estas normas valem em 2030.", "Esta Lei valerão em 2030.",
])
def test_cada_alternativa_do_detector_de_silencio(texto):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art2", texto)], leitura_completa=True)
    assert r.clausulas == () and ({"silencio_nao_afirmado", "clausula_ilegivel"} & set(r.marcas)), texto


@pytest.mark.parametrize("fragmento", [
    "a partir de x", "a contar de x", "desde x", "apos x", "ate x", "depois x", "prazo", "dia", "dias", "meses", "mes", "ano", "anos",
    "de junho", "em janeiro", "do abril", "no maio", "2030", "1o de x", "12 de x", "1/2/2030", "1.2.2030",
])
def test_cada_alternativa_de_marcador_de_tempo(fragmento):
    from freoa_verifica.vigencia import _TEMPORAL
    assert _TEMPORAL.search(f"texto {fragmento} texto"), fragmento
    assert not _TEMPORAL.search("texto sem marcador algum e o marco civil")


@pytest.mark.parametrize("cauda", [
    "revogadas as disposições em contrário e bananas",
    "revogada a Lei nº 1 por motivos diversos",
    "revogadas as disposições em contrário, conforme o regulamento",
    "revogados os arts. 3º e 4º salvo melhor juízo",
    "revogada a Lei nº 1 pelo Congresso",
])
def test_cauda_fora_do_vocabulario_de_revogacao_abstem(cauda):
    r = ler_clausulas_com_marcas(ato(f"Esta Lei entra em vigor na data de sua publicação, {cauda}."), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    assert ("art9", "cauda_fora_da_gramatica") in r.motivos or ("art9", "cauda_com_data_prazo_ou_vigor") in r.motivos


@pytest.mark.parametrize("cauda", [
    "revogadas as disposições em contrário", "revogada a Lei nº 1.234", "revogados os arts. 3º e 4º da Lei nº 9",
    "ficando revogadas as disposições em contrário",
])
def test_cauda_dentro_da_gramatica_positiva_e_lida(cauda):
    assert uma(f"Esta Lei entra em vigor na data de sua publicação, {cauda}.").termo == Termo("publicacao", None)


# --- desempenho ---------------------------------------------------------------------------------------------------

def test_codigo_civil_e_cvm_175_abstem_depressa_e_sem_repeticao():
    import time

    from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
    from tests.fixture_util import load_fixture
    for ds in (_doc("planalto_lei_10406_2002", "planalto").provisions,
               parse_cvm_docx(load_fixture("cvm_resol_175_consolid_docx")).provisions):
        t = time.monotonic()
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert time.monotonic() - t < 10
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)  # abstém: nada de silêncio nem de cláusula
        assert "radical_de_vigencia_fora_da_clausula" in {m for _, m in r.motivos}
        assert len(set(r.motivos)) == len(r.motivos)  # sem repetição, na ordem da primeira ocorrência


@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor na data de sua publicação" + ", exceto " * 11200,
    "Esta Lei entra em vigor na data de sua publicação" + ", exceto o art. 2º, que entra em vigor em 2030" * 2500,
], ids=["exceto_vazio_x11200", "exceto_art2_x2500"])
def test_excecao_repetida_em_texto_de_100_mil_caracteres_e_rapida(texto):
    import time
    assert len(texto) >= 100000
    t = time.monotonic()
    r = ler_clausulas_com_marcas(ato(texto), leitura_completa=True)
    assert time.monotonic() - t < 5
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


# --- dono da menção, regente, tempo e dispositivo na frase inteira -------------------------------------------------

_REGENTES = ["entrará", "entra", "será posto", "ficará", "passa a estar", "torna-se", "considera-se", "reputa-se", "achar-se-á", "ter-se-á por",
             "tem-se por", "será declarado", "será considerado", "foi dado como", "deve estar", "poderá ser", "permanece", "continua"]


@pytest.mark.parametrize("regente", _REGENTES)
def test_cada_regente_de_pôr_ou_declarar_em_vigor_bloqueia(regente):
    texto = f"O art. 5º {regente} em vigor noventa dias depois da publicação." if "por" not in regente else \
        f"O art. 5º {regente} vigente noventa dias depois da publicação."
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


@pytest.mark.parametrize("meio", ["todavia", "porém", "contudo", "pois", "assim", "ambos", "todos", "de fato", "por inteiro", "em parte",
                                  "efetivamente", "agora", "também", "conjuntamente"])
def test_palavra_entre_entrar_e_em_vigor_bloqueia(meio):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, f"Os arts. 5º e 6º entrarão {meio} em vigor um ano depois da publicação."), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), meio


@pytest.mark.parametrize("texto", [
    "O art. 5º entrará noventa dias depois da publicação em vigor.", "O art. 5º entrará no exercício seguinte em vigor.",
    "O art. 5º entra agora em vigor; o art. 6º, depois.", "Tem-se por vigente o art. 5º no exercício seguinte.",
    "A legislação em vigor em 2030 será aplicável.",
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar com a seguinte redação, observado o § 2º deste artigo:",
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar com a seguinte redação, observado o disposto acima:",
    "Até a entrada em vigor das disposições previstas no art. 5º, que será definida por decreto, vale o regime antigo.",
    "O art. 5º, que disciplina a matéria, somente obriga após a sua entrada em vigor, noventa dias depois da publicação desta Lei.",
    "Até a entrada em vigor do art. 5º, na forma de ato do Poder Executivo, vale o regime antigo.",
    "Até a entrada em vigor desta Lei, que ocorrerá noventa dias depois da publicação, vale o regime antigo.",
    "Quanto às microempresas, esta Lei só obriga após a sua entrada em vigor, doze meses depois da publicação.",
    "Quando a regra entrar em vigor noventa dias depois, o prazo corre.", "Quando o Livro II entrar em vigor, o prazo corre.",
    "O art. 3º da Lei nº 8.112, de 1990, o Título II e a Tabela A passam a vigorar com a seguinte redação:",
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar com a seguinte redação, na forma do disposto neste Capítulo:",
    "Quando a regra entrar em vigor, publique-se o Título II.", "O período de vigência é de decorridos dois anos.",
    "O prazo de vigência foi transcorrido em 2030.", "O termo inicial da vigência desta Lei será em 2030.",
    "Durante a vigência da Parte II, o preço é fixo.", "Durante a vigência, conforme a Subseção I, o preço é fixo.",
])
def test_frase_inteira_fora_da_forma_segura_bloqueia(texto):
    for ds in (ato(FRASE_PUB, texto), ato(texto, FRASE_PUB)):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


@pytest.mark.parametrize("texto", [
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar com a seguinte redação:", "A legislação ora em vigor continua.",
    "A partir da vigência desta Lei, os contratos correm.", "A Lei nº 12.965, de 23 de abril de 2014 (Marco Civil da Internet), passa a vigorar com as seguintes alterações:",
    "O art. 3º da Lei nº 8.112, de 1990, passa a vigorar acrescido do seguinte § 2º:",
    "Aplica-se facultativamente o disposto no art. 33 para as demandas iniciadas anteriormente à vigência desta Lei.",
])
def test_mencoes_seguras_continuam_sem_bloquear(texto):
    r = ler_clausulas_com_marcas([prov("art1", texto), prov("art9", FRASE_PUB)], leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == (), texto


@pytest.mark.parametrize("texto", [
    "O art. 3º passa a ter a seguinte redação a partir de 1º de janeiro de 2030:",
    "A partir de 1º de janeiro de 2030, o art. 3º fica acrescido do seguinte § 2º:",
    "O art. 3º passa a ter a seguinte redação em 2030:", "O art. 3º fica acrescido do seguinte § 2º após 90 dias:",
])
def test_comando_de_alteracao_datado_sem_o_radical_bloqueia(texto):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


@pytest.mark.parametrize("texto", [
    "Esta Lei terá força de lei em 2027.", "Esta Lei entra em uso em 2027.", "Esta Lei passa a ter força no primeiro dia do exercício seguinte.",
    "Esta Lei será posta em prática noventa dias depois de sancionada.", "As disposições desta Lei aplicam-se imediatamente.",
    "O disposto nesta Lei tem aplicação imediata.", "Tem aplicação imediata esta Lei.", "Cumpra-se imediatamente a presente Lei.",
    "Esta Deliberação passa a valer na data de sua publicação.", "Este Regulamento passa a valer na data de sua publicação.",
    "O disposto nesta Lei será conhecido depois da sua publicação.", "Esta Lei, desta publicação, segue.",
    "Esta Instrução inicia-se em 2027.", "A presente Deliberação será cumprida.",
])
def test_silencio_com_demonstrativo_e_tempo_ou_raiz_nao_e_afirmado(texto):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art2", texto)], leitura_completa=True)
    assert r.clausulas == () and ({"silencio_nao_afirmado", "clausula_ilegivel"} & set(r.marcas)), texto


def test_dispositivo_sem_redacao_faz_o_ato_inteiro_abster():
    ds = [*ato(FRASE_PUB), Provision("art20", "art20", "", redactions=[])]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",) and r.motivos == (("", "entrada_fora_do_formato"),)


def test_motivos_sem_repeticao_em_muitos_dispositivos_e_depressa():
    import time
    ds = [prov(f"art{i}", "Esta Lei vigora.") for i in range(20000)]
    t = time.monotonic()
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert time.monotonic() - t < 10
    assert len(r.motivos) == len(set(r.motivos)) == 20000


# --- cada trava viva com uma frase própria ---------------------------------------------------------------------------

def _bloqueia(texto):
    for ds in (ato(FRASE_PUB, texto), ato(texto, FRASE_PUB)):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), texto


def _passa(texto):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == (), texto


@pytest.mark.parametrize("texto", [
    "Quando esta Lei entrar em vigor quanto às microempresas, cessam os benefícios.",       # pontuação depois da subordinada
    "Quando esta Lei entrar em vigor o prazo corre.",
    "Quando esta Lei entrar em vigor quanto ao art. 5º, cessam os benefícios.",             # dispositivo na frase
    "O art. 5º achar-se-á em vigor com o decreto.",                                          # mesóclise
    "O art. 5º, em vigor com o decreto, rege a matéria.",                                    # vírgula antes do adjetivo
    "O art. 5º (2) em vigor rege a matéria.", "O art. 5º 2 em vigor rege a matéria.",       # número ou parêntese antes
    "O art. 5º será posto em vigor com o decreto.", "O art. 5º será colocado em vigor com o decreto.",
    "O art. 5º tornar-se-á vigente com o decreto.", "O art. 5º poria em vigor o decreto.",
    "O art. 5º considera-se em vigor.", "O art. 5º reputa-se em vigor.", "O art. 5º declara-se em vigor.",
    "O art. 5º acha-se em vigor.", "O art. 5º encontra-se em vigor.", "O art. 5º mantém-se em vigor.",
    "O art. 3º vigorará com a seguinte redação, a critério do órgão.", "O art. 3º vigorará com a seguinte redação e depois outra.",
    "O art. 3º vigorará com a seguinte redação:, observado o decreto.",
    "O art. 3º passa a vigorar acrescido do seguinte parágrafo, observado o decreto:",
    "O art. 3º passa a vigorar acrescido do seguinte parágrafo. Nada mais:",
    "Observado o decreto, o art. 3º passa a vigorar com a seguinte redação:", "O art. 3º, por decreto, passa a vigorar com a seguinte redação:",
    "O art. 3º passa a vigorar com a seguinte redação, publicado o regulamento:", "O art. 3º passa a vigorar com a seguinte redação no exercício:",
    "O art. 3º passa a vigorar com a seguinte redação na legislatura:", "O art. 3º passa a vigorar com a seguinte redação enquanto durar o decreto:",
    "O art. 3º passa a vigorar com a seguinte redação depois do decreto:", "O art. 3º passa a vigorar com a seguinte redação antes do decreto:",
    "O art. 3º passa a vigorar com a seguinte redação na próxima fase:",
    "Se entrarem ambos em vigor no semestre seguinte, o art. 5º rege.", "Se o art. 5º entrasse em vigor, o prazo mudaria.",
    "O art. 5º entrava em vigor no semestre seguinte.", "O art. 5º entraram em vigor no semestre seguinte.",
    "O art. 5º, entrado em vigor, rege.", "O art. 5º, quando entrado em vigor, rege.",
])
def test_cada_trava_viva_bloqueia(texto):
    _bloqueia(texto)


@pytest.mark.parametrize("texto", [
    "O art. 3º passa a vigorar acrescido do seguinte art. 9º:", "O art. 3º passa a vigorar acrescido do seguinte § 2º:",
    "O art. 3º passa a vigorar acrescido do seguinte inc. IV:",
])
def test_acrescido_do_seguinte_com_ponto_de_abreviatura_e_menção(texto):
    _passa(texto)


@pytest.mark.parametrize("marcador", ["decorridos dois", "transcorridos dois", "ocorre", "ocorrerá", "termo inicial", "quando", "enquanto",
                                      "que se dará", "fixada", "fixado", "inicia-se", "início", "começa", "dias", "meses", "prazo", "2030"])
def test_cada_marcador_de_tempo_fora_da_mencao_trava_a_menção(marcador):
    for base in ("Desde a entrada em vigor desta Lei", "Quando esta Lei entrar em vigor", "A legislação em vigor",
                 "Durante a vigência do contrato"):
        texto = f"{base}, {marcador} alguma coisa."
        if marcador in ("dias",) and base.startswith("Durante"):
            continue  # em frase só de duração "dias" não conta
        if marcador == "quando" and base.startswith("Quando"):
            continue
        _bloqueia(texto)


def test_em_frase_so_de_duracao_dias_e_ate_nao_travam():
    _passa("Durante a vigência do contrato, em até 7 dias úteis, o preço é fixo.")
    _bloqueia("Durante a vigência do contrato, em até 7 meses, o preço é fixo.")
    _bloqueia("Quando esta Lei entrar em vigor, em até 7 dias, o preço é fixo.")


@pytest.mark.parametrize("texto", ["A legislação em vigor em 2030 será aplicável.", "O prazo e a vigência do contrato.",
                                   "Quando a lei entrar em vigor na forma de ato do Poder Executivo, cessa."])
def test_mencao_com_data_depois_ou_ato_solto_bloqueia(texto):
    _bloqueia(texto)


def test_ato_solto_nao_libera_dispositivo_mas_citacao_fechada_sim():
    _bloqueia("Durante a vigência do contrato, o art. 5º, na forma de ato do Poder Executivo, rege.")
    _passa("Durante a vigência do contrato, o art. 5º da Lei nº 9, de 1990, rege.")


@pytest.mark.parametrize("texto", [
    "Esta Lei tem aplicação imediata.", "Esta Lei vale desde ontem.", "Esta Lei, em sua publicação, segue.", "Esta Lei, desta publicação, segue.",
    "O disposto nesta Lei é o seguinte.", "Esta Lei traz o seguinte.", "O disposto desta Lei, depois de tudo.",
    "Esta Lei é a presente, com o prazo.", "O decreto tem aplicação imediata.", "Segue o texto, em sua publicação oficial.",
    "O regulamento depois da sua publicação oficial.",
])
def test_cada_alternativa_do_silencio_nao_afirmado(texto):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art2", texto)], leitura_completa=True)
    assert r.clausulas == () and "silencio_nao_afirmado" in r.marcas, texto


# --- resíduo declarado: o comportamento abaixo é conhecido e está escrito na decisão e no PR ----------------------------

@pytest.mark.parametrize("texto", [
    "O art. 5º só será aplicado a partir de 1º de janeiro de 2030.", "O art. 5º só se aplica um semestre após a entrada em vigor desta Lei.",
    "Após a entrada em vigor desta Lei quanto ao art. 5º, no semestre seguinte, cessam os benefícios.",
    "O art. 5º presume-se em vigor se aprovado o regulamento.", "Esta Lei só obriga quando o decreto entrar em vigor.",
    "Considera-se, nos termos do decreto, o regime especial em vigor.",  # o regente fica além da preposição que abre o sintagma
])
def test_residuo_declarado_a_clausula_geral_passa_sem_marca(texto):
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert r.marcas == () and [c.termo for c in r.clausulas] == [Termo("publicacao", None)], texto


@pytest.mark.parametrize("texto", [
    "Esta Lei não se aplica enquanto não editado o decreto.", "A aplicação desta Lei depende de regulamentação.",
    "O art. 5º só será exigido no exercício seguinte.", "Os recursos só serão liberados depois do decreto.",
])
def test_residuo_declarado_do_silencio_passa(texto):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art2", texto)], leitura_completa=True)
    assert r.clausulas == (Clausula("", "geral", Termo("silencio", None), ""),) and r.marcas == (), texto


def test_residuo_declarado_entre_antes_de_em_vigor_abstem():
    _bloqueia("A regra vale entre as partes em vigor.")


@pytest.mark.parametrize("texto", ["x vigentes " * 10000, "a norma em vigor " * 6000, "(" * 100000, "O art. 5º " + "(a) vigentes " * 8000],
                         ids=["vigentes_x10000", "em_vigor_x6000", "parenteses_x100000", "art5_vigentes_x8000"])
def test_texto_de_100_mil_caracteres_com_adjetivo_ou_parentese_e_rapido(texto):
    import time
    t = time.monotonic()
    r = ler_clausulas_com_marcas(ato(FRASE_PUB, texto), leitura_completa=True)
    assert time.monotonic() - t < 5
    assert r.marcas in ((), ("clausula_ilegivel",))


# --- revisão r1, achado 1: vacatio e prazo de vacância nunca viram silêncio nem cláusula sem marca -----------------------

VACATIO = [
    "A vacatio legis será de noventa dias.", "A vacância será de noventa dias.", "O prazo de vacância é de 3 meses.",
    "Haverá vacatio legis de um ano.", "A vacatio legis do art. 5º será de noventa dias.", "Noventa dias de vacatio.",
    "Durante a vigência da vacatio, de noventa dias, aplica-se a lei anterior.",  # era resíduo declarado; agora bloqueia
]


@pytest.mark.parametrize("texto", VACATIO)
def test_vacatio_e_vacancia_nunca_viram_silencio(texto):
    for ds in ([prov("art1", texto)], [prov("art1", "Fica instituído o programa."), prov("art2", texto)]):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and "clausula_ilegivel" in r.marcas, texto


@pytest.mark.parametrize("texto", VACATIO)
def test_vacatio_e_vacancia_bloqueiam_a_clausula_de_publicacao(texto):
    _bloqueia(texto)


# --- revisão r1, achado 5: caracteres de formatação invisíveis (categoria Cf) saem antes de qualquer detecção --------------

INVISIVEIS = ["­", "​", "‌", "‍", "⁠", "﻿", "‮"]


@pytest.mark.parametrize("inv", INVISIVEIS)
def test_caractere_invisivel_no_meio_de_vigor_nao_esconde_a_regra(inv):
    texto = f"O art. 5º entra em vi{inv}gor em 1º de janeiro de 2030."
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído o programa."), prov("art5", "Os recursos."), prov("art9", texto)],
                                 leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    _bloqueia(texto)


@pytest.mark.parametrize("inv", INVISIVEIS)
def test_caractere_invisivel_na_propria_clausula_nao_a_esconde(inv):
    r = ler_clausulas_com_marcas(ato(f"Esta Lei entra em vi{inv}gor na data de sua publi{inv}cação."), leitura_completa=True)
    assert r.marcas == () and [c.termo for c in r.clausulas] == [Termo("publicacao", None)]


# --- revisão r1, achado 6: dispositivo sem texto útil não conta como lido ---------------------------------------------

def _vazio(path: str, texto: str) -> Provision:
    return Provision(path, path, "", redactions=[Redaction(texto, False, 0)])


@pytest.mark.parametrize("texto", ["", "   ", "\n\t ", " ​"])
def test_dispositivo_sem_texto_com_leitura_completa_abstem_com_motivo(texto):
    for ds in ([_vazio("art1", texto)], [prov("art1", "Fica instituído o programa."), _vazio("art2", texto)],
               [*ato(FRASE_PUB), _vazio("art20", texto)]):
        r = ler_clausulas_com_marcas(ds, leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), ds
        assert any(m == "dispositivo_sem_texto" for _, m in r.motivos)


def test_dispositivo_sem_texto_sem_leitura_completa_nao_muda_o_que_ja_era():
    r = ler_clausulas_com_marcas([*ato(FRASE_PUB), _vazio("art20", "  ")], leitura_completa=False)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)]
    assert ler_clausulas_com_marcas([_vazio("art1", "  ")], leitura_completa=False).clausulas == ()


# --- revisão r1, achado 4: as anotações de cada dispositivo também são varridas -----------------------------------------

def _anot(path: str, texto: str, *anns: Annotation, **kw) -> Provision:
    return Provision(path, path, "", redactions=[Redaction(texto, False, 0, list(anns))], **kw)


@pytest.mark.parametrize("raw", [
    "O art. 5º entra em vigor em 1º de janeiro de 2030.", "(Vigência)", "Vigora a partir de 2030.", "em vi­gor depois",
])
def test_anotacao_com_radical_de_vigencia_bloqueia(raw):
    ann = Annotation("vigencia", raw)
    r = ler_clausulas_com_marcas([_anot("art5", "Fica instituído o cadastro.", ann)], leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), raw
    r = ler_clausulas_com_marcas([*ato(FRASE_PUB), _anot("art6", "Fica instituído o cadastro.", ann)], leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), raw


def test_anotacao_em_redacao_riscada_ou_concorrente_tambem_bloqueia():
    ann = Annotation("vigencia", "Vigência a partir de 2030")
    riscada = Provision("art6", "art6", "", redactions=[Redaction("Texto antigo.", True, 0, [ann]), Redaction("Texto novo.", False, 1)])
    conc = Provision("art7", "art7", "", redactions=[Redaction("Texto.", False, 0)], concurrent_redactions=[Redaction("Outro.", False, 1, [ann])])
    for extra in (riscada, conc):
        r = ler_clausulas_com_marcas([*ato(FRASE_PUB), extra], leitura_completa=True)
        assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


@pytest.mark.parametrize("raw", ["Produção de efeitos a partir de 2030", "(Efeitos)"])
def test_anotacao_com_efeitos_impede_o_silencio(raw):
    r = ler_clausulas_com_marcas([prov("art1", "Fica instituído."), _anot("art5", "Os recursos.", Annotation("producao_efeitos", raw))],
                                 leitura_completa=True)
    assert r.clausulas == () and "silencio_nao_afirmado" in r.marcas


def test_anotacao_sem_vigencia_nao_atrapalha():
    ann = Annotation("redacao_dada", "(Redação dada pela Lei nº 9, de 1990)")
    r = ler_clausulas_com_marcas([*ato(FRASE_PUB), _anot("art6", "Fica instituído o cadastro.", ann)], leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.marcas == ()


# --- revisão r1, achado 3: agregado × .caput ----------------------------------------------------------------------------

def test_anotacao_de_revogacao_do_agregado_vale_para_o_caput():
    rev = Annotation("revogado", "(Revogado)", target_path="art9")
    ds = [prov("art1", "Fica instituído o programa."), _anot("art9", FRASE_PUB, rev), prov("art9.caput", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), r
    ds2 = [prov("art1", "Fica instituído o programa."), _anot("art9", "Texto.\n§ 1º " + FRASE_PUB, rev),
           prov("art9.caput", "Texto."), prov("art9.par1", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds2, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), r


def test_texto_so_do_agregado_e_varrido_mesmo_com_clausula_de_publicacao_em_outro_artigo():
    ds = [prov("art1", "Fica instituído o programa."), prov("art2", "Art. 2º Fica instituído.\nEsta Lei vige a partir de 2030."),
          prov("art2.caput", "Art. 2º Fica instituído."), prov("art9", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",), r


def test_agregado_cujo_texto_os_descendentes_trazem_por_inteiro_continua_lido_uma_vez():
    ds = [prov("art1", "Fica instituído o programa."),
          prov("art65", "Art. 65 " + FRASE_PUB + "\n§ 1º O disposto vale.\nI - algo;"),
          prov("art65.caput", "Art. 65 " + FRASE_PUB), prov("art65.par1", "§ 1º O disposto vale."), prov("art65.par1.inc1", "I - algo;")]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.marcas == () and [(c.dispositivo_fonte, c.termo) for c in r.clausulas] == [("art65.caput", Termo("publicacao", None))]


def test_anotacao_do_agregado_com_vigencia_bloqueia():
    ds = [prov("art1", "Fica instituído o programa."), _anot("art2", "Art. 2º Fica instituído.", Annotation("vigencia", "(Vigência)")),
          prov("art2.caput", "Art. 2º Fica instituído."), prov("art9", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",)


# --- revisão r1, achado 2: o regente de "em vigor" se busca na frase, não só na palavra anterior ----------------------------

@pytest.mark.parametrize("texto", [
    "Considera-se o regime especial em vigor por ocasião da entrada em vigor do Decreto nº 10.",
    "Considera-se o regime especial em vigor.", "Reputa-se o regime transitório e especial em vigor.",
    "Declara-se o novo regime especial em vigor.", "Mantém-se o regime especial anterior em vigor.",
    "O art. 5º considera-se, assim, o regime geral em vigor.", "Fica o regime especial anterior em vigor.",
])
def test_regente_de_em_vigor_atras_de_substantivo_e_adjetivo_bloqueia(texto):
    _bloqueia(texto)


@pytest.mark.parametrize("texto", [
    "A legislação em vigor será aplicada desde a entrada em vigor desta Lei.",
    "Os atos praticados durante a vigência do contrato seguem a legislação em vigor.",
    "As normas vigentes valem antes da vigência desta Lei.",
])
def test_duas_mencoes_na_mesma_frase_abstem(texto):
    _bloqueia(texto)


@pytest.mark.parametrize("texto", ["A legislação em vigor continua aplicável.", "As normas vigentes são mantidas.",
                                   "Os contratos regem-se pela legislação ora em vigor."])
def test_adjetivo_sem_regente_verbal_antes_continua_menção(texto):
    _passa(texto)


# --- revisão r1, achado 7: a referência dos efeitos é resolvida no escopo de origem -----------------------------------------

EFEITO_ART5 = "O art. 5º produz efeitos a partir de 1º de janeiro de 2030."


def test_efeitos_no_anexo_resolvem_a_referencia_dentro_do_anexo():
    ds = [prov("art1", "Fica instituído."), prov("art5", "Os recursos."), prov("anexo-i/art5", "Texto do anexo."),
          prov("anexo-i/art9", EFEITO_ART5), prov("art20", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert [e["alvos"] for e in r.producao_de_efeitos] == [("anexo-i/art5",)]
    assert [e["alvos"] for e in ler_producao_de_efeitos(ds)] == [("anexo-i/art5",)]


def test_efeitos_no_anexo_com_referencia_so_no_corpo_principal_e_ambigua_e_abstem():
    ds = [prov("art1", "Fica instituído."), prov("art5", "Os recursos."), prov("anexo-i/art9", EFEITO_ART5), prov("art20", FRASE_PUB)]
    r = ler_clausulas_com_marcas(ds, leitura_completa=True)
    assert r.producao_de_efeitos == () and r.clausulas == () and r.marcas == ("clausula_ilegivel",)
    assert ("anexo-i/art9", "alvo_dos_efeitos_ambiguo") in r.motivos


def test_efeitos_no_corpo_principal_continuam_apontando_para_o_corpo():
    ds = [prov("art1", "Fica instituído."), prov("art5", "Os recursos."), prov("anexo-i/art5", "Texto do anexo."),
          prov("art9", EFEITO_ART5)]
    assert [e["alvos"] for e in ler_producao_de_efeitos(ds)] == [("art5",)]


# --- revisão r1, achado 8: data impossível na produção de efeitos abstém a frase -------------------------------------------

@pytest.mark.parametrize("texto", [
    "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 31 de fevereiro de 2030.",
    "Esta Lei produz efeitos a partir de 31 de fevereiro de 2030.", "O art. 5º produz efeitos a partir de 31/02/2030.",
    "Esta Lei entra em vigor na data de sua publicação, produzindo efeitos financeiros a partir de 99 de abril de 2030.",
])
def test_data_impossivel_nos_efeitos_abstem_com_motivo(texto):
    r = ler_clausulas_com_marcas(ato(texto), leitura_completa=True)
    assert r.clausulas == () and r.marcas == ("clausula_ilegivel",) and r.producao_de_efeitos == ()
    assert any(m == "data_impossivel" for _, m in r.motivos)


def test_data_valida_nos_efeitos_continua_registrada():
    r = ler_clausulas_com_marcas(ato("Esta Lei entra em vigor na data de sua publicação, produzindo efeitos a partir de 28 de fevereiro de 2030."),
                                 leitura_completa=True)
    assert [c.termo for c in r.clausulas] == [Termo("publicacao", None)] and r.producao_de_efeitos[0]["data"] == "2030-02-28"
