"""Normalizador LexML (Task 2.2): caminho interno <-> ID LexML <-> URN.

A tabela de ida e volta usa o formato que `parsers/paths.py` produz de fato
(`inc36`, `ali-a`, `item1`, `parunico`, `adct/art5`), não o do rascunho do plano.
"""

from __future__ import annotations

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.lexml_ids import (
    Resolucao,
    caminho_para_lexml,
    lexml_para_caminho,
    parse_urn_lexml,
    resolver_entrada,
    urn_lexml,
)
from freoa_verifica.parsers.paths import label_to_path

# (caminho interno, ID LexML): ida e volta exata.
IDA_E_VOLTA = [
    # artigos
    ("art1", "art1"),
    ("art2", "art2"),
    ("art5", "art5"),
    ("art9", "art9"),
    ("art10", "art10"),
    ("art116", "art116"),
    ("art254", "art254"),
    ("art1000", "art1000"),
    ("art2002", "art2002"),
    # artigo único
    ("art1u", "art1u"),
    # sufixo de letra: A -> 1, B -> 2 ...
    ("art3-A", "art3-1"),
    ("art254-A", "art254-1"),
    ("art254-B", "art254-2"),
    ("art121-C", "art121-3"),
    ("art1-Z", "art1-26"),
    # caput explícito
    ("art5.caput", "art5_cpt"),
    ("art254-A.caput", "art254-1_cpt"),
    # incisos: romano interno já é arábico; o caput aparece na saída
    ("art5.inc1", "art5_cpt_inc1"),
    ("art5.inc36", "art5_cpt_inc36"),
    ("art1.inc4-A", "art1_cpt_inc4-1"),
    ("art2.inc9-B", "art2_cpt_inc9-2"),
    ("art254-A.inc2", "art254-1_cpt_inc2"),
    # parágrafos
    ("art5.par1", "art5_par1"),
    ("art5.par3", "art5_par3"),
    ("art5.par10", "art5_par10"),
    ("art3-A.par1", "art3-1_par1"),
    ("art5.par1-A", "art5_par1-1"),
    ("art5.par2-C", "art5_par2-3"),
    # parágrafo único
    ("art2.parunico", "art2_par1u"),
    ("art254-A.parunico", "art254-1_par1u"),
    # incisos sob parágrafo
    ("art5.par1.inc3", "art5_par1_inc3"),
    ("art5.par2.inc12", "art5_par2_inc12"),
    ("art2.parunico.inc2", "art2_par1u_inc2"),
    ("art5.par1.inc4-A", "art5_par1_inc4-1"),
    # alíneas: letra <-> número
    ("art5.par3.ali-a", "art5_par3_ali1"),
    ("art5.inc1.ali-a", "art5_cpt_inc1_ali1"),
    ("art5.inc1.ali-b", "art5_cpt_inc1_ali2"),
    ("art5.inc1.ali-z", "art5_cpt_inc1_ali26"),
    ("art5.inc1.ali-c", "art5_cpt_inc1_ali3"),
    ("art5.par2.inc3.ali-c", "art5_par2_inc3_ali3"),
    ("art2.parunico.inc1.ali-d", "art2_par1u_inc1_ali4"),
    # itens
    ("art5.inc1.ali-a.item1", "art5_cpt_inc1_ali1_ite1"),
    ("art5.inc1.ali-b.item12", "art5_cpt_inc1_ali2_ite12"),
    ("art5.par1.inc2.item3", "art5_par1_inc2_ite3"),
    ("art5.par1.inc2.ali-a.item2", "art5_par1_inc2_ali1_ite2"),
    # ADCT
    ("adct/art1", "adct_art1"),
    ("adct/art5", "adct_art5"),
    ("adct/art2-A", "adct_art2-1"),
    ("adct/art5.inc1", "adct_art5_cpt_inc1"),
    ("adct/art5.par1", "adct_art5_par1"),
    ("adct/art5.parunico", "adct_art5_par1u"),
    ("adct/art2-A.caput", "adct_art2-1_cpt"),
    ("adct/art10.par3.inc2.ali-b", "adct_art10_par3_inc2_ali2"),
    # anexos e suplementos
    ("anexo-i/art1", "anexo-i_art1"),
    ("anexo-a/art3.par1", "anexo-a_art3_par1"),
    ("anexo-ii/art7.inc3", "anexo-ii_art7_cpt_inc3"),
    ("anexo-i/art4-A.par1.inc2", "anexo-i_art4-1_par1_inc2"),
    ("suplemento-a/art2", "suplemento-a_art2"),
    ("anexo-i/suplemento-a/art1", "anexo-i_suplemento-a_art1"),
    ("anexo-b/suplemento-b/art9.par2", "anexo-b_suplemento-b_art9_par2"),
]


@pytest.mark.parametrize("caminho,lexml", IDA_E_VOLTA)
def test_ida_e_volta(caminho, lexml):
    assert caminho_para_lexml(caminho) == lexml
    assert lexml_para_caminho(lexml) == caminho


def test_tabela_tem_ao_menos_60_casos():
    assert len(IDA_E_VOLTA) >= 60


# Só ida: o caput explícito antes de inciso/alínea/item some na volta (forma canônica interna).
SO_IDA = [
    ("art5.caput.inc3", "art5_cpt_inc3"),
    ("art254-A.caput.inc1.ali-a", "art254-1_cpt_inc1_ali1"),
    ("adct/art5.caput.inc2", "adct_art5_cpt_inc2"),
]


@pytest.mark.parametrize("caminho,lexml", SO_IDA)
def test_caput_explicito_antes_de_filho_canoniza(caminho, lexml):
    assert caminho_para_lexml(caminho) == lexml
    assert lexml_para_caminho(lexml) == caminho.replace(".caput", "")


# Rótulos reais passam por label_to_path e depois pelo normalizador.
DE_ROTULO = [
    ("Art. 254-A", "art254-1"),
    ("Art. 5º", "art5"),
    ("Art. 2.002", "art2002"),
    ("Art. 254-A, § 1º", "art254-1_par1"),
    ("Art. 2º, parágrafo único", "art2_par1u"),
    ("Art. 5º, inciso XXXVI", "art5_cpt_inc36"),
    ("Art. 116, § 2º, alínea a", "art116_par2_ali1"),
    ("Art. 5º, caput", "art5_cpt"),
    ("Art. 1º, inciso IV-A", "art1_cpt_inc4-1"),
]


@pytest.mark.parametrize("rotulo,lexml", DE_ROTULO)
def test_formato_vem_de_label_to_path(rotulo, lexml):
    assert caminho_para_lexml(label_to_path(rotulo)) == lexml


@pytest.mark.parametrize(
    "caminho",
    ["", "foo", "par1", "inc3", "art", "arta", "art5.", "art5..par1", "art5.par1.par2",
     "art5.par1.caput", "art5.ali-a.inc1", "art5.inc1.inc2", "art5.ali-1", "art5.inc0",
     "art5.par0", "art0", "art5.xyz", "adct", "adct/", "/art5", "anexo-i_x/art1",
     "art5.par1-AB", "art5.item0", "art5.parunico.parunico"],
)
def test_caminho_invalido_levanta(caminho):
    with pytest.raises(ValueError):
        caminho_para_lexml(caminho)


@pytest.mark.parametrize(
    "lexml",
    ["", "foo", "art5_xyz", "art5_par", "art5_par1_par2", "art5_cpt_cpt", "art5_inc3_",
     "_art5", "art5__par1", "art5_cpt_ali0", "art5_cpt_ali27", "art5_par1u_par2",
     "art5-0", "art5-27", "art5_cpt_ite0", "adct_", "adct_par1", "ali1_art5", "art5_ite1_inc1"],
)
def test_lexml_invalido_levanta(lexml):
    with pytest.raises(ValueError):
        lexml_para_caminho(lexml)


# resolver_entrada

def _com_paragrafos(_art):
    return True


def _sem_paragrafos(_art):
    return False


def test_inciso_sem_caput_em_artigo_com_paragrafos_e_presumido():
    r = resolver_entrada("art5_inc3", tem_paragrafos=_com_paragrafos)
    assert r == Resolucao("art5.inc3", True, False)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.inc3", True, False)


def test_caminho_interno_inciso_sem_caput_em_artigo_com_paragrafos_e_presumido():
    r = resolver_entrada("art5.inc3", tem_paragrafos=_com_paragrafos)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.inc3", True, False)


def test_inciso_sem_caput_em_artigo_sem_paragrafos_nao_e_presumido():
    r = resolver_entrada("art5_inc3", tem_paragrafos=_sem_paragrafos)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.inc3", False, False)


def test_tem_paragrafos_recebe_o_artigo_com_escopo():
    vistos = []

    def probe(art):
        vistos.append(art)
        return True

    resolver_entrada("adct_art5-1_inc3", tem_paragrafos=probe)
    assert vistos == ["adct/art5-A"]


def test_estrutura_desconhecida_e_ambigua():
    def desconhece(_art):
        raise LookupError("obra sem estrutura")

    r = resolver_entrada("art5_inc3", tem_paragrafos=desconhece)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.inc3", False, True)


def test_caput_explicito_nao_e_presumido_e_nao_consulta():
    def nao_deve_chamar(_art):
        raise AssertionError("não deveria consultar")

    r = resolver_entrada("art5_cpt_inc3", tem_paragrafos=nao_deve_chamar)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.inc3", False, False)


def test_inciso_sob_paragrafo_nao_consulta():
    def nao_deve_chamar(_art):
        raise AssertionError("não deveria consultar")

    r = resolver_entrada("art5.par1.inc3", tem_paragrafos=nao_deve_chamar)
    assert (r.caminho, r.presumida, r.ambigua) == ("art5.par1.inc3", False, False)


@pytest.mark.parametrize("entrada,caminho", [
    ("art5", "art5"),
    ("art254-A", "art254-A"),
    ("art254-1", "art254-A"),
    ("art254-1_par1", "art254-A.par1"),
    ("art254-A.par1", "art254-A.par1"),
    ("art2_par1u", "art2.parunico"),
    ("art1u", "art1u"),
    ("adct/art5.par1", "adct/art5.par1"),
    ("adct_art5_par1", "adct/art5.par1"),
    ("art5.caput", "art5.caput"),
    ("art5_cpt", "art5.caput"),
    ("  art5_par1  ", "art5.par1"),
])
def test_resolver_entrada_aceita_caminho_e_lexml(entrada, caminho):
    r = resolver_entrada(entrada, tem_paragrafos=_com_paragrafos)
    assert (r.caminho, r.presumida, r.ambigua) == (caminho, False, False)


def test_resolver_entrada_aceita_urn_com_fragmento():
    r = resolver_entrada(
        "urn:lex:br:federal:lei:1976-12-15;6404!art116_par2", tem_paragrafos=_com_paragrafos
    )
    assert (r.caminho, r.presumida, r.ambigua) == ("art116.par2", False, False)


def test_resolver_entrada_urn_com_inciso_sem_caput_presume():
    r = resolver_entrada(
        "urn:lex:br:federal:lei:1976-12-15;6404!art116_inc3", tem_paragrafos=_com_paragrafos
    )
    assert (r.caminho, r.presumida, r.ambigua) == ("art116.inc3", True, False)


@pytest.mark.parametrize("entrada", [
    "", "   ", "foo", "urn:lex:br:federal:lei:1976-12-15;6404", "urn:lex:br:federal:lei:1976-12-15;6404!",
    "urn:lex:br:federal:lei:1976-12-15;6404!xyz", "art5_xyz", "art5.par1.par2",
])
def test_resolver_entrada_invalida_levanta(entrada):
    with pytest.raises(ValueError):
        resolver_entrada(entrada, tem_paragrafos=_com_paragrafos)


# URN

LSA = WorkKey("federal", "lei", "6404", 1976)


def test_urn_com_fragmento():
    assert (
        urn_lexml(LSA, "art116", data="1976-12-15")
        == "urn:lex:br:federal:lei:1976-12-15;6404!art116"
    )
    assert parse_urn_lexml("urn:lex:br:federal:lei:1976-12-15;6404!art116") == (LSA, "art116")


def test_urn_fragmento_converte_caminho_para_lexml():
    assert (
        urn_lexml(LSA, "art254-A.par1.inc2", data="1976-12-15")
        == "urn:lex:br:federal:lei:1976-12-15;6404!art254-1_par1_inc2"
    )
    assert parse_urn_lexml("urn:lex:br:federal:lei:1976-12-15;6404!art254-1_par1_inc2") == (
        LSA,
        "art254-A.par1.inc2",
    )


def test_urn_da_obra_sem_fragmento():
    assert urn_lexml(LSA, data="1976-12-15") == "urn:lex:br:federal:lei:1976-12-15;6404"
    assert parse_urn_lexml("urn:lex:br:federal:lei:1976-12-15;6404") == (LSA, None)


def test_urn_sem_data_conhecida_e_none():
    assert urn_lexml(LSA, "art116") is None
    assert urn_lexml(LSA) is None
    assert urn_lexml(LSA, "art116", data=None) is None
    assert urn_lexml(LSA, "art116", data="") is None


@pytest.mark.parametrize("data", ["1976", "15/12/1976", "1976-13-01", "1976-12-32", "abc"])
def test_urn_com_data_malformada_e_none(data):
    assert urn_lexml(LSA, data=data) is None


def test_urn_com_data_de_outro_ano_e_none():
    assert urn_lexml(LSA, data="1977-12-15") is None


@pytest.mark.parametrize("obra,data,urn", [
    (WorkKey("federal", "lei_complementar", "101", 2000), "2000-05-04",
     "urn:lex:br:federal:lei.complementar:2000-05-04;101"),
    (WorkKey("federal", "decreto_lei", "2848", 1940), "1940-12-07",
     "urn:lex:br:federal:decreto.lei:1940-12-07;2848"),
    (WorkKey("federal", "constituicao", "1988", 1988), "1988-10-05",
     "urn:lex:br:federal:constituicao:1988-10-05;1988"),
    (WorkKey("federal", "lei", "10406", 2002), "2002-01-10",
     "urn:lex:br:federal:lei:2002-01-10;10406"),
    (WorkKey("federal", "decreto", "7203", 2010), "2010-06-04",
     "urn:lex:br:federal:decreto:2010-06-04;7203"),
])
def test_urn_por_especie(obra, data, urn):
    assert urn_lexml(obra, data=data) == urn
    assert parse_urn_lexml(urn) == (obra, None)


def test_urn_com_escopo_nao_tem_correspondencia_lexml_verificada():
    """ADCT, anexo e suplemento têm ID interno estendido (decisão XXXX), mas não vão para URN:
    a gramática oficial do fragmento não foi conferida (0088 §2.3.1)."""
    cf = WorkKey("federal", "constituicao", "1988", 1988)
    for caminho in ("adct/art5.par1", "anexo-i/art1", "anexo-i/suplemento-a/art1", "suplemento-a/art2"):
        with pytest.raises(ValueError):
            urn_lexml(cf, caminho, data="1988-10-05")
    # a obra isolada continua exportável
    assert urn_lexml(cf, data="1988-10-05") == "urn:lex:br:federal:constituicao:1988-10-05;1988"


@pytest.mark.parametrize("fragmento", [
    "adct_art5_par1", "anexo-i_art1", "anexo-i_suplemento-a_art1", "suplemento-a_art2",
])
def test_parse_urn_com_fragmento_de_escopo_e_none(fragmento):
    assert parse_urn_lexml(f"urn:lex:br:federal:constituicao:1988-10-05;1988!{fragmento}") is None
    with pytest.raises(ValueError):
        resolver_entrada(
            f"urn:lex:br:federal:constituicao:1988-10-05;1988!{fragmento}", tem_paragrafos=_com_paragrafos
        )


def test_escopo_continua_no_id_interno_estendido():
    assert caminho_para_lexml("adct/art5.par1") == "adct_art5_par1"
    assert lexml_para_caminho("anexo-i_suplemento-a_art1") == "anexo-i/suplemento-a/art1"


# Artigo único: só `art1u`; nenhum outro número aceita o marcador.
NUMEROS_NAO_UNICOS = ["2", "3", "9", "10", "99", "254"]


@pytest.mark.parametrize("n", NUMEROS_NAO_UNICOS)
def test_artigo_unico_so_com_numero_um(n):
    urn = "urn:lex:br:federal:lei:1976-12-15;6404!"
    with pytest.raises(ValueError):
        caminho_para_lexml(f"art{n}u")
    with pytest.raises(ValueError):
        lexml_para_caminho(f"art{n}u")
    with pytest.raises(ValueError):
        resolver_entrada(f"art{n}u", lambda _: True)
    with pytest.raises(ValueError):
        resolver_entrada(f"art{n}u.par1", lambda _: True)
    with pytest.raises(ValueError):
        urn_lexml(LSA, f"art{n}u", data="1976-12-15")
    assert parse_urn_lexml(f"{urn}art{n}u") is None


@pytest.mark.parametrize("entrada", ["art1-Au", "art1-1u", "art1u-A", "art1uu", "art11u", "art01u"])
def test_artigo_unico_forma_estranha_levanta(entrada):
    for f in (caminho_para_lexml, lexml_para_caminho):
        with pytest.raises(ValueError):
            f(entrada)


# Números sem zero à esquerda e só em ASCII, em todos os níveis.
@pytest.mark.parametrize("caminho", [
    "art05", "art5.par01", "art5.inc03", "art5.item01", "art5.inc01-A", "art٥", "art5.par١",
    "art5.inc١", "art00",
])
def test_numero_com_zero_a_esquerda_ou_nao_ascii_levanta(caminho):
    with pytest.raises(ValueError):
        caminho_para_lexml(caminho)


@pytest.mark.parametrize("lexml", [
    "art05", "art5_par01", "art5_cpt_inc03", "art5_cpt_inc1_ali01", "art5_cpt_inc1_ali1_ite01",
    "art5-01", "art٥", "art5_par١", "art5_cpt_inc1_ali١",
])
def test_lexml_com_zero_a_esquerda_ou_nao_ascii_levanta(lexml):
    with pytest.raises(ValueError):
        lexml_para_caminho(lexml)


# Número da obra na URN: gramática por espécie.
@pytest.mark.parametrize("numero", ["-", "...", "abc", "0", "6404-2", "-6404", "6404-", "06404", "6.404", "64 04", ""])
def test_numero_de_obra_invalido_nao_gera_urn_nem_parseia(numero):
    assert urn_lexml(WorkKey("federal", "lei", numero, 1976), data="1976-12-15") is None
    assert parse_urn_lexml(f"urn:lex:br:federal:lei:1976-12-15;{numero}") is None
    assert parse_urn_lexml(f"urn:lex:br:federal:lei:1976-12-15;{numero}!art116") is None


def test_urn_malformada_do_achado_nao_parseia():
    assert parse_urn_lexml("urn:lex:br:federal:lei:1976-12-15;-!art116") is None


@pytest.mark.parametrize("kind", [
    "lei_complementar", "decreto_lei", "decreto", "decreto_legislativo", "emenda_constitucional", "constituicao",
])
def test_numero_so_digitos_para_demais_especies(kind):
    assert urn_lexml(WorkKey("federal", kind, "6404-2", 1976), data="1976-12-15") is None
    assert urn_lexml(WorkKey("federal", kind, "abc", 1976), data="1976-12-15") is None
    assert urn_lexml(WorkKey("federal", kind, "12", 1976), data="1976-12-15") is not None


def test_medida_provisoria_aceita_sufixo_de_reedicao():
    mp = WorkKey("federal", "medida_provisoria", "2200-2", 2001)
    urn = urn_lexml(mp, data="2001-08-24")
    assert urn == "urn:lex:br:federal:medida.provisoria:2001-08-24;2200-2"
    assert parse_urn_lexml(urn) == (mp, None)
    assert urn_lexml(WorkKey("federal", "medida_provisoria", "2200-", 2001), data="2001-08-24") is None
    assert urn_lexml(WorkKey("federal", "medida_provisoria", "-2", 2001), data="2001-08-24") is None


def test_urn_de_autoridade_ou_especie_sem_mapa_e_none():
    assert urn_lexml(WorkKey("cvm", "resolucao", "80", 2022), data="2022-03-29") is None
    assert urn_lexml(WorkKey("federal", "especie_inventada", "1", 2000), data="2000-01-01") is None


def test_urn_caminho_invalido_levanta():
    with pytest.raises(ValueError):
        urn_lexml(LSA, "art5.par1.par2", data="1976-12-15")


@pytest.mark.parametrize("urn", [
    "", "foo", "urn:lex:br:federal:lei", "urn:lex:br:federal:lei:1976-12-15",
    "urn:lex:br:federal:lei:1976-12-15;",
    "urn:lex:br:federal:especie_inventada:1976-12-15;6404",
    "urn:lex:br:cvm:resolucao:2022-03-29;80",
    "urn:lex:pt:federal:lei:1976-12-15;6404",
    "urn:lex:br:federal:lei:1976-13-15;6404",
    "urn:lex:br:federal:lei:1976-12-15;6404!art5.par1.par2",
    "urn:lex:br:federal:lei:1976-12-15;6404!",
    "urn:lex:br:federal:lei:1976-12-15;6404!art5_xyz",
])
def test_parse_urn_invalida_e_none(urn):
    assert parse_urn_lexml(urn) is None
