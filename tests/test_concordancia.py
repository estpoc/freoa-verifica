"""N1–N8: payloads sintéticos gerados por payload/no/versao para testar o contrato.

Não são capturas; nenhuma mutação altera arquivos de fixtures reais.
"""

import copy
import importlib
import importlib.util

import pytest

URN = "urn:lex:br:federal:lei:2022-08-03;14430"


@pytest.fixture
def api():
    assert importlib.util.find_spec("freoa_verifica.concordancia"), "entrega ausente: concordancia"
    return importlib.import_module("freoa_verifica.concordancia")


def versao(texto="Texto não alterado 12.", **kw):
    return {"text": texto, "legislationType": "Original", **kw}


def no(fragmento="art1", versoes=None, **kw):
    return {"legislationIdentifier": URN + "!" + fragmento,
            "workExample": [versao()] if versoes is None else versoes, **kw}


def payload(*nos):
    return {"legislationIdentifier": URN, "hasPart": list(nos)}


def comparar(api, a, b, caminho="art1", fragmento="art1"):
    leitura = api.ler_haspart(payload(no(fragmento, [versao(b)])), urn_esperada=URN)
    return api.cotejar(caminho, "vigente", a, leitura)


def test_entrega_e_comparacao_integral(api):
    assert comparar(api, "Texto.", "Texto.").estado == "concorda"
    assert comparar(api, "Texto.", "Texto. Outro.").estado == "diverge_texto"


@pytest.mark.parametrize("fragmento,caminho", [
    ("art4_par1u", "art4.parunico"), ("art853-1_par1", "art853-A.par1"),
    ("art5_cpt_inc2", "art5.inc2"), ("art5_cpt_inc2_ali1", "art5.inc2.ali-a"),
])
def test_identificadores(api, fragmento, caminho):
    assert comparar(api, "Texto.", "Texto.", caminho, fragmento).estado == "concorda"
    assert comparar(api, "Texto.", "Texto.", "art999", fragmento).estado == "ausente"


@pytest.mark.parametrize("fragmento", ["art5_cpt_inc1_ali1_ite1", "anexo-i_art1", "tit1", "art0", "art1,lixo"])
def test_exclusoes_sem_adivinhacao(api, fragmento):
    leitura = api.ler_haspart(payload(no(fragmento)), urn_esperada=URN)
    assert not leitura.dispositivos
    assert len(leitura.excluidos) == 1
    assert leitura.excluidos[0].motivo


def test_duplicados_inclusive_aliases(api):
    leitura = api.ler_haspart(payload(no("art5_inc2"), no("art5_cpt_inc2")), urn_esperada=URN)
    r = api.cotejar("art5.inc2", "vigente", "Texto não alterado 12.", leitura)
    assert (r.estado, r.motivo) == ("nao_comparavel", "caminho_duplicado")


@pytest.mark.parametrize("vs,estado,motivo", [
    ([versao()], "vigente", None),
    ([versao(legislationLegalForce="NotInForce"), versao()], "vigente", None),
    ([versao(legislationLegalForce="NotInForce")], "revogado", None),
    ([versao(legislationType="Repeal_Version")], "revogado", None),
    ([versao(legislationType="Suppression_Version")], "revogado", None),
    ([versao(legislationType="Vetoed_Version")], "vetado", "vetado"),
    ([versao(), versao()], "nao_comparavel", "multiplas_versoes_em_vigor"),
    ([{}], "nao_comparavel", "vazio"),
    ([], "nao_comparavel", "sem_versoes"),
])
def test_versoes(api, vs, estado, motivo):
    leitura = api.ler_haspart(payload(no(versoes=vs)), urn_esperada=URN)
    d = leitura.dispositivos["art1"]
    assert (d.estado, d.motivo) == (estado, motivo)


@pytest.mark.parametrize("principal", ["vigente", "revogado", "ambiguo", "vetado", "unknown"])
@pytest.mark.parametrize("secundario", ["vigente", "revogado", "vetado", "multiplo", "vazio"])
def test_matriz_estados(api, principal, secundario):
    vs = {"vigente": [versao()], "revogado": [versao(legislationType="Repeal_Version")],
          "vetado": [versao(legislationType="Vetoed")], "multiplo": [versao(), versao()], "vazio": [{}]}[secundario]
    leitura = api.ler_haspart(payload(no(versoes=vs)), urn_esperada=URN)
    esperado = "nao_comparavel"
    if principal in ("vigente", "revogado") and secundario in ("vigente", "revogado"):
        esperado = "concorda" if principal == secundario else "diverge_estado"
    assert api.cotejar("art1", principal, "Texto não alterado 12.", leitura).estado == esperado


@pytest.mark.parametrize("a,b", [(None, ""), ("", ""), (" \t", " \t"), ("Art. 1º ", "")])
def test_vazios(api, a, b):
    assert comparar(api, a, b).estado != "concorda"


def test_ausentes(api):
    leitura = api.ler_haspart({"legislationIdentifier": URN}, urn_esperada=URN)
    assert api.cotejar("art1", "vigente", "Texto", leitura).estado == "ausente"
    assert api.cotejar("art1", "vigente", "Texto", None).estado == "ausente"


@pytest.mark.parametrize("campo", ["legislationIdentifier", "hasPart"])
@pytest.mark.parametrize("valor", [None, 1, True, "errado"])
def test_tipos_raiz(api, campo, valor):
    p = payload(no())
    p[campo] = valor
    with pytest.raises(ValueError):
        api.ler_haspart(p, urn_esperada=URN)


@pytest.mark.parametrize("campo", ["text", "legislationType", "legislationLegalForce", "legislationDate", "legislationIdentifier"])
@pytest.mark.parametrize("valor", [None, 1, True, [], {}])
def test_tipos_em_todas_as_versoes(api, campo, valor):
    # Até versão descartada precisa ser validada, N1.
    v = versao(legislationLegalForce="NotInForce")
    v[campo] = valor
    with pytest.raises(ValueError):
        api.ler_haspart(payload(no(versoes=[v, versao()])), urn_esperada=URN)


@pytest.mark.parametrize("nivel", ["raiz", "no", "versao"])
def test_identidade_outro_ato(api, nivel):
    p = payload(no())
    alvo = {"raiz": p, "no": p["hasPart"][0], "versao": p["hasPart"][0]["workExample"][0]}[nivel]
    alvo["legislationIdentifier"] = URN.replace("14430", "14195") + ("!art1" if nivel != "raiz" else "")
    with pytest.raises(ValueError):
        api.ler_haspart(p, urn_esperada=URN)


def test_versao_de_outro_dispositivo(api):
    with pytest.raises(ValueError):
        api.ler_haspart(payload(no(versoes=[versao(legislationIdentifier=URN + "!art2@2022-08-03")])), urn_esperada=URN)


@pytest.mark.parametrize("a,b,nivel,transformacao", [
    ('“Texto”', '"Texto"', "normalizado", "quotes"),
    ("Texto—fim", "Texto-fim", "normalizado", "dashes"),
    ("Texto", "texto", "normalizado", "lowercase"),
    ("Texto  fim", "Texto fim", "literal", "space_collapse"),
])
def test_normalizacao_fechada(api, a, b, nivel, transformacao):
    r = comparar(api, a, b)
    assert (r.estado, r.nivel) == ("concorda", nivel)
    assert transformacao in r.transformacoes


@pytest.mark.parametrize("a,b", [("1º", "1o"), ("eletrônicos..", "eletrônicos."), ("a b", "ab"),
                                     ("ação", "acao"), ("12", "13"), ("não pode", "pode"), ("a b", "b a")])
def test_diferencas_materiais(api, a, b):
    assert comparar(api, a, b).estado == "diverge_texto"


def test_so_pontuacao_e_nota_residual(api):
    assert comparar(api, "eletrônicos..", "eletrônicos.").so_pontuacao
    assert not comparar(api, "a b", "ab").so_pontuacao
    assert comparar(api, "Texto.", "Texto. (Redação dada pela Lei 1)").estado == "diverge_texto"


@pytest.mark.parametrize("fragmento,caminho,rotulo", [
    ("art1", "art1", "Art. 1º "), ("art10", "art10", "Art. 10. "),
    ("art1_par1", "art1.par1", "§ 1º "), ("art1_par1u", "art1.parunico", "Parágrafo único. "),
    ("art1_cpt_inc4", "art1.inc4", "IV - "), ("art1_cpt_inc4_ali2", "art1.inc4.ali-b", "b) "),
])
def test_rotulo_exato_de_um_lado(api, fragmento, caminho, rotulo):
    assert comparar(api, rotulo + "Texto.", "Texto.", caminho, fragmento).estado == "concorda"
    assert comparar(api, "Texto.", rotulo + "Texto.", caminho, fragmento).estado == "concorda"
    assert comparar(api, rotulo + "Texto.", rotulo + "Texto.", caminho, fragmento).estado == "concorda"


@pytest.mark.parametrize("prefixo", ["Art. 2º ", "Art. 10. ", "Art. 1º-A ", "Art. 1º palavra ", "§ 1º "])
def test_rotulo_errado_nao_some(api, prefixo):
    assert comparar(api, prefixo + "Texto.", "Texto.").estado == "diverge_texto"


def test_determinismo_sem_mutacao_e_evidencia(api):
    p = payload(no(versoes=[versao(legislationDate="2022-08-03")]))
    original = copy.deepcopy(p)
    a = api.ler_haspart(p, urn_esperada=URN)
    b = api.ler_haspart(p, urn_esperada=URN)
    assert a == b
    assert p == original
    r = api.cotejar("art1", "vigente", "Texto não alterado 12.", a)
    assert r == api.cotejar("art1", "vigente", "Texto não alterado 12.", b)
    assert r.texto_cotejo == "Texto não alterado 12."
    assert r.id_fonte == URN + "!art1"
    assert r.data_versao == "2022-08-03"


@pytest.mark.parametrize("fragmento,caminho,rotulo", [
    ("art853-1", "art853-A", "Art. 853-A. "),
    ("art1_par10-1", "art1.par10-A", "§ 10-A. "),
])
def test_rotulo_com_sufixo(api, fragmento, caminho, rotulo):
    assert comparar(api, rotulo + "Texto.", "Texto.", caminho, fragmento).estado == "concorda"


@pytest.mark.parametrize("campo", ["hasPart", "workExample"])
@pytest.mark.parametrize("valor", [None, 3, "texto", [False], [None]])
def test_containers_malformados(api, campo, valor):
    with pytest.raises(ValueError):
        api.ler_haspart(payload(no(**{campo: valor})), urn_esperada=URN)


def test_aninhamento_e_versao_datada(api):
    v = versao(legislationIdentifier=URN + "@2022-08-03!art1", legislationDate="2022-08-03")
    p = payload(no("tit1", hasPart=no(versoes=v)))
    leitura = api.ler_haspart(p, urn_esperada=URN)
    assert leitura.dispositivos["art1"].estado == "vigente"
    assert api.cotejar("art1", "vigente", v["text"], leitura).id_fonte == v["legislationIdentifier"]


def test_artigo_e_caput_nao_sao_fundidos(api):
    leitura = api.ler_haspart(payload(no("art1", [{}]), no("art1_cpt", [versao()])), urn_esperada=URN)
    assert api.cotejar("art1", "vigente", "Texto não alterado 12.", leitura).estado == "nao_comparavel"
    assert api.cotejar("art1.caput", "vigente", "Texto não alterado 12.", leitura).estado == "concorda"


@pytest.fixture(scope="module")
def pares_reais():
    import hashlib
    import json
    from pathlib import Path

    from freoa_verifica.parsers.planalto import parse_planalto

    raiz = Path(__file__).parent / "fixtures"
    pares = {}
    for numero, ano, hash_principal, hash_cotejo in [
        ("14195", "2021", "2b50a2e6c40e12d51605acd6bc6b55ad6b9be4852f12863b4465b5fe9bc3df46",
         "8308927837bd5ff74c997c3e31f9462ff0447154af4d7b73d3b0e1f723a15809"),
        ("14430", "2022", "d0a9657da9eac219ec2eebc3a895a5cfd8712376de64200f41e5929fd726b7a6",
         "67f2148922a975bcd241d57137dc5516cef26077a05dd1dd73a72fd99d5994db"),
    ]:
        principal = (raiz / f"planalto_lei_{numero}_{ano}.html").read_bytes()
        cotejo = (raiz / "normas_leg" / f"normas_leg_meta_lei{numero}.json").read_bytes()
        assert hashlib.sha256(principal).hexdigest() == hash_principal
        assert hashlib.sha256(cotejo).hexdigest() == hash_cotejo
        pares[numero] = (parse_planalto(principal), json.loads(cotejo))
    return pares


def resultados_reais(api, par):
    from freoa_verifica.parsers.model import AmbiguousProvision, RevokedProvision

    doc, p = par
    leitura = api.ler_haspart(p, urn_esperada=p["legislationIdentifier"])
    resultados = {}
    for dispositivo in doc.provisions:
        try:
            texto, estado = dispositivo.current_text(), "vigente"
        except AmbiguousProvision:
            texto, estado = None, "ambiguo"
        except RevokedProvision:
            texto, estado = None, "revogado"
        resultados[dispositivo.path] = api.cotejar(dispositivo.path, estado, texto, leitura)
    return resultados


@pytest.mark.parametrize("numero,esperado", [
    ("14430", {"concorda": 142, "diverge_texto": 38, "nao_comparavel": 39}),
    ("14195", {"concorda": 114, "diverge_texto": 57, "nao_comparavel": 58, "diverge_estado": 5}),
])
def test_contagens_reais_com_hashes(api, pares_reais, numero, esperado):
    from collections import Counter

    resultados = resultados_reais(api, pares_reais[numero])
    assert Counter(r.estado for r in resultados.values()) == esperado


def test_real_14195_artigos_38_a_40(api, pares_reais):
    resultados = resultados_reais(api, pares_reais["14195"])
    # A captura separa artN (sem texto) e artN_cpt. N2 não permite fundi-los.
    for caminho in ("art38", "art39", "art40"):
        assert (resultados[caminho].estado, resultados[caminho].motivo) == ("nao_comparavel", "vazio")


@pytest.mark.parametrize("mutacao", ["digito", "diacritico", "nao", "palavra", "final", "vizinho"])
def test_mutacoes_sobre_texto_real(api, pares_reais, mutacao):
    doc, _ = pares_reais["14430"]
    original = doc.provision("art17").current_text()
    mutado = {
        "digito": original.replace("16", "18", 1),
        "diacritico": original.replace("patrimônio", "patrimonio", 1),
        "nao": original.replace("não ", "", 1),
        "palavra": original.replace("parcela", "totalidade", 1),
        "final": original[:original.index("não")],
        "vizinho": doc.provision("art18").current_text(),
    }[mutacao]
    assert mutado != original
    assert comparar(api, original, mutado).estado == "diverge_texto"


def test_html_e_notas_nao_sao_normalizados(api):
    assert comparar(api, "Texto.", "<span>Texto.</span>").estado == "diverge_texto"
    assert comparar(api, "Texto.", "Texto. (Incluído pela Lei 12)").estado == "diverge_texto"


@pytest.mark.parametrize("numero", ["14195", "14430"])
def test_contagem_notas_residuais_com_marcador_explicito(api, pares_reais, numero):
    import re

    resultados = resultados_reais(api, pares_reais[numero])
    notas = [c for c, r in resultados.items() if r.estado == "diverge_texto" and re.search(
        r"\((?:Redação|Incluído|Incluída|Revogado|Vide|Vigência|Produção)", r.texto_cotejo or "", re.I)]
    assert notas == []  # Contagem lexical explícita; não é adjudicação das demais divergências.
