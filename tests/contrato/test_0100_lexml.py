"""Decisão 0100, seção 2 e 3.1 (Task 2.3): `id_lexml`, `urn_lexml` e `resolucao_presumida` nas fachadas de dispositivo.

Só aditivo: as chaves que as fachadas devolviam antes (conjuntos fixados abaixo, medidos no código da main antes
desta task) continuam presentes, com o mesmo tipo. A obra é a Lei 6.404/1976 inteira (fixture real do Planalto).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from tests.fixture_util import guardar_data_da_captura, load_fixture, load_meta

LSA = WorkKey("federal", "lei", "6404", 1976)
URN_LSA = "urn:lex:br:federal:lei:1976-12-15;6404"

# Conjuntos de chaves de topo devolvidos antes da Task 2.3 (art. 116 da Lei 6.404/76).
CHAVES_0099_OBTER_DISPOSITIVO = frozenset({
    "anotacoes", "cadeia_alteracoes", "cadeia_completa", "caminho", "correspondencia_textual", "evidencia",
    "fundamento_temporal", "pendencias_temporais", "redacao_anterior_ausente_na_fonte", "redacoes_anteriores",
    "remissoes", "run_id", "situacao_obra", "status", "texto", "texto_atual", "truncado",
    "ultima_versao_oficial_anterior", "versao", "vigencia", "work_id",
})
CHAVES_0099_INTEGRAL = CHAVES_0099_OBTER_DISPOSITIVO | {
    "abrangencia", "subdispositivos", "subdispositivos_total", "subdispositivos_truncado", "texto_integral",
}
CHAVES_0099_SUBDISPOSITIVO = frozenset({"caminho", "rotulo", "status", "texto", "truncado", "vigencia"})
CHAVES_0099_VERIFICAR_CITACAO = frozenset({
    "algo_versions", "cadeia_alteracoes", "cadeia_completa", "citation", "correspondencia_textual",
    "fundamento_temporal", "identity", "pendencias_temporais", "proposicao", "run_id", "support", "temporal",
    "text", "ultima_versao_oficial_anterior",
})
CHAVES_0099_HISTORICO = frozenset({
    "caminho", "citacao", "eventos", "flags", "linha_do_tempo", "needs_judgment", "redacao_anterior_ausente_na_fonte",
    "regras", "situacao_obra", "status", "work_id",
})
NOVAS = {"id_lexml", "urn_lexml", "resolucao_presumida"}


@pytest.fixture(scope="module")
def svc_lsa(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    home = tmp_path_factory.mktemp("fv-0100")
    mp.setenv("FV_HOME", str(home))
    mp.setenv("FV_OFFLINE", "1")
    body = load_fixture("planalto_lei_6404_1976")
    doc = parse_planalto(body, base_url="https://www.planalto.gov.br/ccivil_03/leis/")
    entry = load_meta()["planalto_lei_6404_1976"]
    guardar_data_da_captura(mp, entry["capturado_em"])
    svc = Verifica(home=home)
    svc.indexar_obra(
        source_id="planalto", work_key=LSA, document=doc, body=body, url=entry["url"],
        fetched_at=entry.get("capturado_em"), work_date="1976-12-15", label="Lei nº 6.404/1976",
        content_type="text/html; charset=windows-1252",
    )
    yield svc
    svc.close()
    mp.undo()


# ---------------------------------------------------------------------------------------------
# Plano, Step 1
# ---------------------------------------------------------------------------------------------

def test_obter_dispositivo_aceita_urn_e_devolve_campos(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao=f"{URN_LSA}!art116")
    assert r["status"] == "encontrada"
    assert r["caminho"] == "art116"
    assert r["id_lexml"] == "art116" and r["urn_lexml"].endswith(";6404!art116")
    assert r["urn_lexml"] == f"{URN_LSA}!art116"
    assert r["resolucao_presumida"] is False


def test_campos_antigos_intactos(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")
    assert CHAVES_0099_OBTER_DISPOSITIVO <= set(r)
    assert set(r) - CHAVES_0099_OBTER_DISPOSITIVO == NOVAS


def test_campos_antigos_intactos_integral_e_subdispositivos(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76", abrangencia="integral")
    assert CHAVES_0099_INTEGRAL <= set(r)
    assert r["subdispositivos"]
    for sub in r["subdispositivos"]:
        assert CHAVES_0099_SUBDISPOSITIVO <= set(sub)
        assert {"id_lexml", "urn_lexml"} <= set(sub)
    por_caminho = {s["caminho"]: s for s in r["subdispositivos"]}
    assert por_caminho["art116.ali-a"]["id_lexml"] == "art116_cpt_ali1"
    assert por_caminho["art116.parunico"]["id_lexml"] == "art116_par1u"
    assert por_caminho["art116.parunico"]["urn_lexml"] == f"{URN_LSA}!art116_par1u"


def test_valores_antigos_nao_mudam(svc_lsa):
    """Mesmo dispositivo por citação, caminho interno, ID LexML e URN: as chaves antigas têm o mesmo valor."""
    ref = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")
    for r in (
        svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art116"),
        svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art116"),
        svc_lsa.obter_dispositivo(citacao=f"{URN_LSA}!art116"),
        svc_lsa.obter_dispositivo(caminho=f"{URN_LSA}!art116"),
    ):
        for chave in CHAVES_0099_OBTER_DISPOSITIVO - {"run_id"}:
            assert r[chave] == ref[chave], chave


# ---------------------------------------------------------------------------------------------
# Entradas aceitas
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho,esperado_caminho,esperado_id", [
    ("art116", "art116", "art116"),
    ("art116_par1u", "art116.parunico", "art116_par1u"),
    ("art116_cpt_ali1", "art116.ali-a", "art116_cpt_ali1"),
    ("art116.parunico", "art116.parunico", "art116_par1u"),
    ("art116.ali-a", "art116.ali-a", "art116_cpt_ali1"),
])
def test_caminho_aceita_interno_e_id_lexml(svc_lsa, caminho, esperado_caminho, esperado_id):
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho=caminho)
    assert r["status"] == "encontrada"
    assert r["caminho"] == esperado_caminho
    assert r["id_lexml"] == esperado_id


def test_id_lexml_com_work_id(svc_lsa):
    ref = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")
    r = svc_lsa.obter_dispositivo(work_id=ref["work_id"], caminho="art116_par1u")
    assert r["status"] == "encontrada" and r["caminho"] == "art116.parunico"


def test_urn_so_no_caminho_resolve_a_obra(svc_lsa):
    r = svc_lsa.obter_dispositivo(caminho=f"{URN_LSA}!art116_par1u")
    assert r["status"] == "encontrada" and r["caminho"] == "art116.parunico"
    assert r["id_lexml"] == "art116_par1u"


def test_urn_sem_fragmento_devolve_a_obra_sem_dispositivo(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao=URN_LSA)
    assert r["status"] == "encontrada" and r["caminho"] is None
    assert "id_lexml" not in r  # não há dispositivo resolvido


def test_urn_concorda_com_a_citacao_da_mesma_obra(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho=f"{URN_LSA}!art116")
    assert r["status"] == "encontrada" and r["caminho"] == "art116"


# ---------------------------------------------------------------------------------------------
# Recusas
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entrada", [
    "urn:lex:br:federal:lei:1976-12-15;8666!art116",          # outra obra (não existe no acervo)
    "urn:lex:br:federal:lei:1993-06-21;8666!art116",          # outra obra, data coerente
])
def test_urn_de_outra_obra_que_a_citada_e_recusada(svc_lsa, entrada):
    r = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76", caminho=entrada)
    assert r["status"] == "formato_invalido"
    assert r["motivo"] == "urn_de_outra_obra"
    assert "texto" not in r or r["texto"] is None
    assert "id_lexml" not in r


def test_urn_na_citacao_e_caminho_de_obras_diferentes_e_recusada(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao=f"{URN_LSA}!art116", caminho="urn:lex:br:federal:lei:1993-06-21;8666!art116")
    assert r["status"] == "formato_invalido" and r["motivo"] == "urn_de_outra_obra"


def test_urn_de_outra_obra_que_o_work_id_e_recusada(svc_lsa):
    ref = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")
    r = svc_lsa.obter_dispositivo(work_id=ref["work_id"], caminho="urn:lex:br:federal:lei:1993-06-21;8666!art116")
    assert r["status"] == "formato_invalido" and r["motivo"] == "urn_de_outra_obra"


@pytest.mark.parametrize("caminho", [
    "art116_foo",            # segmento desconhecido
    "art116__par1u",         # segmento vazio
    "art116_par1u_cpt",      # hierarquia invertida
    "art116_ali0",           # alínea zero
    "art254-27",             # sufixo fora de A..Z
    "art5_cpt_inc03",        # zero à esquerda
    "ART116_cpt",            # caixa
])
def test_id_lexml_invalido_nao_vira_dispositivo(svc_lsa, caminho):
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho=caminho)
    assert r["status"] == "formato_invalido"
    assert r["motivo"] == "id_lexml_invalido"
    assert not r.get("texto")
    assert "id_lexml" not in r and "urn_lexml" not in r


@pytest.mark.parametrize("urn,motivo", [
    (f"{URN_LSA}@2020-01-01!art116", "urn_versao_nao_suportada"),     # elemento de versão
    (f"{URN_LSA}~texto!art116", "urn_versao_nao_suportada"),          # forma
    ("urn:lex:br:federal:lei:1976-12-15;6404!art116_foo", "urn_lexml_invalida"),
    ("urn:lex:br:federal:lei:1976-13-15;6404!art116", "urn_lexml_invalida"),
    ("urn:lex:br:federal:lei:1976-12-15;06404!art116", "urn_lexml_invalida"),
    ("urn:lex:br:estadual:lei:1976-12-15;6404!art116", "urn_lexml_invalida"),
])
def test_urn_malformada_ou_com_versao_responde_formato_invalido(svc_lsa, urn, motivo):
    for kwargs in ({"citacao": urn}, {"citacao": "Lei 6.404/76", "caminho": urn}):
        r = svc_lsa.obter_dispositivo(**kwargs)
        assert r["status"] == "formato_invalido"
        assert r["motivo"] == motivo
        assert not r.get("texto")


def test_caminho_malformado_sem_forma_de_id_nao_vira_dispositivo(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art0116")
    assert r["status"] != "encontrada" and not r.get("texto")


def test_caminho_interno_desconhecido_continua_como_antes(svc_lsa):
    """Entrada que não é ID LexML nem URN segue o caminho de sempre (inexistente), sem recusa nova."""
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art99999")
    assert r["status"] == "inexistente"
    assert "motivo" not in r or r["motivo"] != "id_lexml_invalido"


# ---------------------------------------------------------------------------------------------
# D4: inciso sem caput em artigo com parágrafos (0100, seção 3.1)
# ---------------------------------------------------------------------------------------------

def test_art16_tem_incisos_e_paragrafo_unico_na_captura(svc_lsa):
    """Premissa dos testes de presunção: o art. 16 da 6.404 tem inciso direto e parágrafo único."""
    r = svc_lsa.obter_dispositivo(citacao="art. 16 da Lei 6.404/76", abrangencia="integral")
    caminhos = {s["caminho"] for s in r["subdispositivos"]}
    assert "art16.inc2" in caminhos and "art16.parunico" in caminhos


@pytest.mark.parametrize("citacao,caminho", [
    ("art. 16, inciso II da Lei 6.404/76", None),
    ("Lei 6.404/76", "art16.inc2"),
    ("Lei 6.404/76", "art16_inc2"),
    ("Lei 6.404/76", f"{URN_LSA}!art16_inc2"),
    (f"{URN_LSA}!art16_inc2", None),
])
def test_inciso_sem_caput_em_artigo_com_paragrafo_e_presumido(svc_lsa, citacao, caminho):
    r = svc_lsa.obter_dispositivo(citacao=citacao, caminho=caminho)
    assert r["status"] == "encontrada"
    assert r["caminho"] == "art16.inc2"
    assert r["resolucao_presumida"] is True
    assert r["id_lexml"] == "art16_cpt_inc2"


def test_caput_expresso_no_id_lexml_nao_e_presumido(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art16_cpt_inc2")
    assert r["status"] == "encontrada" and r["caminho"] == "art16.inc2"
    assert r["resolucao_presumida"] is False


def test_caput_expresso_na_urn_nao_e_presumido(svc_lsa):
    r = svc_lsa.obter_dispositivo(citacao=f"{URN_LSA}!art16_cpt_inc2")
    assert r["status"] == "encontrada" and r["resolucao_presumida"] is False


def test_nao_presumido_em_artigo_sem_paragrafos_e_quando_nao_desce_a_inciso(svc_lsa):
    # art. 116: alínea direta sob o caput, mas o artigo tem parágrafo único -> presumido
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art116_ali1")
    assert r["caminho"] == "art116.ali-a" and r["resolucao_presumida"] is True
    # parágrafo e artigo: a entrada não desce a inciso sob o artigo
    assert svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art116_par1u")["resolucao_presumida"] is False
    assert svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")["resolucao_presumida"] is False


def test_negativa_sob_presuncao_traz_a_marca(svc_lsa):
    """0100, 'Fica de fora' 1: a negativa continua a da leitura pelo caput, agora marcada."""
    r = svc_lsa.obter_dispositivo(citacao="Lei 6.404/76", caminho="art16_inc99")
    assert r["status"] == "inexistente"
    assert r["resolucao_presumida"] is True
    assert "id_lexml" not in r  # dispositivo não resolvido


# ---------------------------------------------------------------------------------------------
# verificar_citacao e historico_dispositivo
# ---------------------------------------------------------------------------------------------

def test_verificar_citacao_traz_campos_e_preserva_as_chaves(svc_lsa):
    r = svc_lsa.verificar_citacao("art. 116 da Lei 6.404/76")
    assert CHAVES_0099_VERIFICAR_CITACAO <= set(r)
    assert set(r) - CHAVES_0099_VERIFICAR_CITACAO == NOVAS
    assert r["identity"]["status"] == "verified"
    assert r["id_lexml"] == "art116"
    assert r["urn_lexml"] == f"{URN_LSA}!art116"
    assert r["resolucao_presumida"] is False


def test_verificar_citacao_aceita_urn(svc_lsa):
    por_texto = svc_lsa.verificar_citacao("art. 116, parágrafo único, da Lei 6.404/76")
    por_urn = svc_lsa.verificar_citacao(f"{URN_LSA}!art116_par1u")
    assert por_urn["identity"]["status"] == por_texto["identity"]["status"] == "verified"
    assert por_urn["citation"]["path"] == "art116.parunico"
    assert por_urn["id_lexml"] == "art116_par1u"
    assert por_urn["resolucao_presumida"] is False


def test_verificar_citacao_por_urn_com_trecho_confere_no_original(svc_lsa):
    texto = svc_lsa.obter_dispositivo(citacao="art. 116, parágrafo único, da Lei 6.404/76")["texto"]
    r = svc_lsa.verificar_citacao(f"{URN_LSA}!art116_par1u", trecho=texto)
    assert r["identity"]["status"] == "verified"
    assert r["text"]["status"] == "verified"
    # trecho que não é do dispositivo não confirma, pela URN como pelo texto
    errado = svc_lsa.verificar_citacao(f"{URN_LSA}!art116_par1u", trecho="texto que não consta do dispositivo")
    assert errado["text"]["status"] != "verified"


def test_verificar_citacao_inciso_sem_caput_marca_presuncao(svc_lsa):
    r = svc_lsa.verificar_citacao("art. 16, inciso II da Lei 6.404/76")
    assert r["identity"]["status"] == "verified"
    assert r["resolucao_presumida"] is True and r["id_lexml"] == "art16_cpt_inc2"
    r2 = svc_lsa.verificar_citacao(f"{URN_LSA}!art16_cpt_inc2")
    assert r2["identity"]["status"] == "verified" and r2["resolucao_presumida"] is False


@pytest.mark.parametrize("urn", [
    f"{URN_LSA}@2020-01-01!art116",
    "urn:lex:br:federal:lei:1976-12-15;6404!art116_foo",
])
def test_verificar_citacao_com_urn_invalida_nunca_confirma(svc_lsa, urn):
    r = svc_lsa.verificar_citacao(urn, trecho="qualquer")
    assert r["identity"]["status"] != "verified"
    assert r["text"]["status"] != "verified"
    assert "id_lexml" not in r


def test_verificar_citacao_dispositivo_inexistente_nao_traz_id(svc_lsa):
    r = svc_lsa.verificar_citacao("art. 99999 da Lei 6.404/76")
    assert r["identity"]["status"] == "not_found"
    assert "id_lexml" not in r


def test_historico_traz_campos_e_aceita_urn(svc_lsa):
    r = svc_lsa.historico_dispositivo("art. 116 da Lei 6.404/76")
    assert CHAVES_0099_HISTORICO <= set(r)
    assert set(r) - CHAVES_0099_HISTORICO == NOVAS
    assert r["id_lexml"] == "art116" and r["urn_lexml"] == f"{URN_LSA}!art116"
    r2 = svc_lsa.historico_dispositivo(f"{URN_LSA}!art116_par1u")
    assert r2["status"] == "encontrada" and r2["caminho"] == "art116.parunico"
    assert r2["id_lexml"] == "art116_par1u"


def test_historico_urn_invalida_e_formato_invalido(svc_lsa):
    r = svc_lsa.historico_dispositivo(f"{URN_LSA}@2020-01-01!art116")
    assert r["status"] == "formato_invalido"
    assert "id_lexml" not in r


# ---------------------------------------------------------------------------------------------
# urn_lexml nunca compõe data
# ---------------------------------------------------------------------------------------------

def test_urn_lexml_e_null_sem_data_da_obra(svc_lsa):
    """A data da URN é a da obra capturada; sem ela, `urn_lexml` é null e `id_lexml` segue valendo."""
    sem_data = WorkKey("federal", "lei", "9999", 1999)
    from freoa_verifica.lexml_ids import urn_lexml

    assert urn_lexml(sem_data, "art1", None) is None
    ref = svc_lsa.obter_dispositivo(citacao="art. 116 da Lei 6.404/76")
    assert ref["urn_lexml"].startswith("urn:lex:br:federal:lei:1976-12-15;6404")


# ---------------------------------------------------------------------------------------------
# Três adaptadores (Python, MCP, REST): mesmos campos novos
# ---------------------------------------------------------------------------------------------

def _mcp(svc, nome, args):
    pytest.importorskip("mcp")
    from mcp import Client

    from freoa_verifica import mcp_server as ms

    ms._servicos[str(svc.home)] = svc
    mcp = ms.create_mcp(home=str(svc.home))

    async def _run():
        async with Client(mcp) as client:
            r = await client.call_tool(nome, args)
            assert not r.is_error
            sc = getattr(r, "structured_content", None)
            if isinstance(sc, dict) and sc:
                return sc
            return json.loads("\n".join(b.text for b in r.content if getattr(b, "text", None)))

    try:
        return asyncio.run(_run())
    finally:
        ms._servicos.pop(str(svc.home), None)


def test_mcp_obter_dispositivo_com_urn(svc_lsa):
    r = _mcp(svc_lsa, "obter_dispositivo", {"citacao": f"{URN_LSA}!art116_par1u"})
    assert r["status"] == "encontrada"
    assert r["id_lexml"] == "art116_par1u"
    assert r["urn_lexml"] == f"{URN_LSA}!art116_par1u"
    assert r["resolucao_presumida"] is False


def test_mcp_obter_dispositivo_integral_traz_ids_nos_subdispositivos(svc_lsa):
    r = _mcp(svc_lsa, "obter_dispositivo", {"citacao": "art. 116 da Lei 6.404/76", "abrangencia": "integral"})
    assert all("id_lexml" in s and "urn_lexml" in s for s in r["subdispositivos"])


def test_mcp_urn_de_outra_obra_e_recusada(svc_lsa):
    r = _mcp(svc_lsa, "obter_dispositivo", {
        "citacao": "art. 116 da Lei 6.404/76", "caminho": "urn:lex:br:federal:lei:1993-06-21;8666!art116"})
    assert r["status"] == "formato_invalido" and r["motivo"] == "urn_de_outra_obra"


def test_mcp_verificar_citacao_e_historico(svc_lsa):
    v = _mcp(svc_lsa, "verificar_citacao", {"citacao": f"{URN_LSA}!art116"})
    assert v["identity"]["status"] == "verified" and v["id_lexml"] == "art116"
    h = _mcp(svc_lsa, "historico_dispositivo", {"citacao": f"{URN_LSA}!art116"})
    assert h["id_lexml"] == "art116" and h["resolucao_presumida"] is False


def test_mcp_docstrings_documentam_os_campos_e_as_entradas(svc_lsa):
    pytest.importorskip("mcp")
    from mcp import Client

    from freoa_verifica import mcp_server as ms

    mcp = ms.create_mcp(home=str(svc_lsa.home))

    async def _run():
        async with Client(mcp) as client:
            return {t.name: (t.description or "") for t in (await client.list_tools()).tools}

    desc = asyncio.run(_run())
    for nome in ("obter_dispositivo", "verificar_citacao", "historico_dispositivo"):
        assert "id_lexml" in desc[nome] and "urn_lexml" in desc[nome], nome
    assert "resolucao_presumida" in desc["obter_dispositivo"]
    assert "URN" in desc["obter_dispositivo"] and "URN" in desc["verificar_citacao"]


def test_rest_obter_dispositivo_e_historico(svc_lsa):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from freoa_verifica.rest import create_app

    app = create_app(home=str(svc_lsa.home))
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as cli:
        r = cli.get("/v1/dispositivos", params={"citacao": f"{URN_LSA}!art116_par1u"})
        assert r.status_code == 200, r.text[:300]
        corpo = r.json()
        assert corpo["id_lexml"] == "art116_par1u" and corpo["resolucao_presumida"] is False
        r = cli.get("/v1/dispositivos/historico", params={"citacao": f"{URN_LSA}!art116"})
        assert r.status_code == 200 and r.json()["id_lexml"] == "art116"
        r = cli.post("/v1/verificacoes", json={"citacao": f"{URN_LSA}!art16_cpt_inc2"})
        assert r.status_code == 200
        assert r.json()["id_lexml"] == "art16_cpt_inc2"
        assert r.json()["urn_lexml"] == f"{URN_LSA}!art16_cpt_inc2"
        assert r.json()["resolucao_presumida"] is False
        r = cli.get("/v1/dispositivos", params={
            "citacao": "art. 116 da Lei 6.404/76", "caminho": "urn:lex:br:federal:lei:1993-06-21;8666!art116"})
        assert r.json()["motivo"] == "urn_de_outra_obra"


@pytest.mark.parametrize("citacao,presumida", [
    ("art. 16, inciso II da Lei 6.404/76", True),
    (f"{URN_LSA}!art16_cpt_inc2", False),
    ("art. 16, inciso XCIX da Lei 6.404/76", True),
])
@pytest.mark.parametrize("politica", ["completo", "sem_conteudo"])
def test_presuncao_da_verificacao_consta_no_recibo(svc_lsa, monkeypatch, citacao, presumida, politica):
    monkeypatch.setattr(svc_lsa, "registro", politica)
    r = svc_lsa.verificar_citacao(citacao)
    assert r["resolucao_presumida"] is presumida
    row = svc_lsa.conn.execute("SELECT result_json FROM run WHERE id=?", (r["run_id"],)).fetchone()
    recibo = json.loads(row[0])
    assert recibo["resolucao_presumida"] is presumida
    if politica == "sem_conteudo":
        assert "id_lexml" not in recibo and "urn_lexml" not in recibo
    else:
        for campo in NOVAS & r.keys():
            assert recibo[campo] == r[campo]


@pytest.mark.parametrize("fachada", ["obter_dispositivo", "verificar_citacao", "historico_dispositivo"])
def test_urn_com_dia_divergente_nao_resolve_outra_data(svc_lsa, fachada):
    r = getattr(svc_lsa, fachada)(citacao="urn:lex:br:federal:lei:1976-12-16;6404!art116")
    assert r.get("status") != "encontrada"
    assert r.get("identity", {}).get("status") != "verified"
    assert "id_lexml" not in r


@pytest.mark.parametrize("fachada", ["obter_dispositivo", "verificar_citacao", "historico_dispositivo"])
def test_caput_explicito_em_texto_nao_e_presumido(svc_lsa, fachada):
    r = getattr(svc_lsa, fachada)(citacao="inciso II do caput do art. 16 da Lei 6.404/76")
    assert r["resolucao_presumida"] is False


@pytest.mark.parametrize("entrada", [
    "urn:invalida art. 116 da Lei 6.404/76",
    f"{URN_LSA}!art. 116 da Lei 6.404/76",
])
def test_urn_invalida_nao_e_reinterpretada_como_citacao_em_texto(svc_lsa, entrada):
    r = svc_lsa.verificar_citacao(entrada)
    assert r["identity"]["status"] != "verified"
    assert "id_lexml" not in r


@pytest.mark.parametrize("fachada", ["obter_dispositivo", "verificar_citacao", "historico_dispositivo"])
def test_urn_da_constituicao_usa_o_mapeamento_do_normalizador(tmp_path, fachada):
    # Sintética inline: testa identidade e navegação, não o conteúdo da Constituição.
    body = ("<html><meta charset='utf-8'><title>CF</title>"
            "<body><p>Constituição da República Federativa do Brasil de 5 de outubro de 1988</p>"
            "<p>Art. 5º Texto sintético.</p></body></html>").encode("utf-8")
    urn = "urn:lex:br:federal:constituicao:1988-10-05;1988!art5"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(
            source_id="planalto", work_key=WorkKey("federal", "constituicao", "1988", 1988),
            document=parse_planalto(body), body=body,
            url="https://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm",
            work_date="1988-10-05", content_type="text/html; charset=utf-8",
        )
        r = getattr(svc, fachada)(citacao=urn)
        assert "id_lexml" in r, r
        assert r["id_lexml"] == "art5"
        assert r["urn_lexml"] == urn


@pytest.mark.parametrize("fachada", ["verificar_citacao", "historico_dispositivo"])
def test_urn_nao_expande_inciso_fora_do_romano_canonico(svc_lsa, fachada):
    r = getattr(svc_lsa, fachada)(citacao=f"{URN_LSA}!art16_cpt_inc4000")
    if fachada == "verificar_citacao":
        assert r["identity"]["reason_code"] == "formato_invalido"
    else:
        assert r["status"] == "formato_invalido"


@pytest.mark.parametrize("fachada", ["obter_dispositivo", "verificar_citacao", "historico_dispositivo"])
def test_inciso_em_artigo_sem_paragrafos_nao_e_presumido(svc_lsa, fachada):
    integral = svc_lsa.obter_dispositivo(citacao="art. 132 da Lei 6.404/76", abrangencia="integral")
    caminhos = {s["caminho"] for s in integral["subdispositivos"]}
    assert "art132.inc1" in caminhos
    assert not any(p.startswith("art132.par") for p in caminhos)
    r = getattr(svc_lsa, fachada)(citacao="art. 132, inciso I da Lei 6.404/76")
    assert r["id_lexml"] == "art132_cpt_inc1"
    assert r["resolucao_presumida"] is False
