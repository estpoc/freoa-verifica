"""Issue #76: a referência interna (`_cite`, `_path`) de `verificar_citacao` sai da assinatura pública.

Só `verificar_texto` entrega a referência (por contexto de uso único, sempre pela fachada guardada de
`verificar_citacao`), e o método privado recusa referência que não seja a da própria entrada.
Os testes de obra e evidência usam acervo populado (Lei 6.404/1976) como controle positivo: sem ele, `verified`
nunca aparece e a troca de obra não seria detectável.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path

import pytest

import freoa_verifica.service as fachada
from freoa_verifica.citation import extract
from freoa_verifica.service import Verifica
from freoa_verifica.verify import SourceAmbiguous

SERVICE = Path(fachada.__file__)
LSA = "art. 254-A da Lei 6.404/76"
ECA = "art. 4 da Lei 8.069/1990"
RCVM = "art. 5º da Resolução CVM 160"
URN_LSA = "urn:lex:br:federal:lei:1976-12-15;6404!art254"
EQUIV_URN = "art. 254 da Lei nº 6404/1976"


def _ids_de_evidencia(out):
    return {ev.get("capture_id") for ev in out["identity"].get("evidence", []) if ev.get("capture_id")}


def _obra_citada(out):
    return (out.get("citation") or {}).get("work")


# --- assinatura e API pública ---------------------------------------------------------------------------------

def test_assinatura_publica_sem_referencia_interna():
    params = list(inspect.signature(Verifica.verificar_citacao).parameters)
    assert params == ["self", "citacao", "trecho", "data", "modo", "proposicao"]


@pytest.mark.parametrize("kw", [{"_cite": None}, {"_path": "x"}])
def test_chamada_publica_com_referencia_interna_levanta_typeerror(verifica_populada, kw):
    svc, _, _ = verifica_populada
    with pytest.raises(TypeError):
        svc.verificar_citacao(LSA, **kw)


def test_entrada_publica_confirma_com_evidencia_da_mesma_obra(verifica_populada):
    svc, rw, _ = verifica_populada
    out = svc.verificar_citacao(LSA)
    assert out["identity"]["status"] == "verified"  # controle positivo
    assert _ids_de_evidencia(out) == {rw.capture_id}
    assert "6404" in str(_obra_citada(out))
    # citação de outra obra, mesmo acervo: nunca herda a evidência da Lei 6.404
    outra = svc.verificar_citacao(ECA)
    assert outra["identity"]["status"] != "verified"
    assert rw.capture_id not in _ids_de_evidencia(outra)


def test_urn_lexml_pela_api_publica_igual_a_citacao_equivalente(verifica_populada):
    svc, rw, _ = verifica_populada
    por_urn = svc.verificar_citacao(URN_LSA)
    equivalente = svc.verificar_citacao(EQUIV_URN)
    # valores da `main` (34e0c3e) para a mesma entrada e o mesmo acervo (conferidos por execução na base)
    for out in (por_urn, equivalente):
        assert out["identity"]["status"] == "unknown"
        assert out["identity"]["reason_code"] == "MIXED_STRIKE"
        assert _ids_de_evidencia(out) == {rw.capture_id}
    assert por_urn["identity"] == equivalente["identity"]


# --- método privado -------------------------------------------------------------------------------------------

def _runs(svc):
    return svc.conn.execute("select count(*) from run").fetchone()[0]


def test_metodo_privado_recusa_referencia_de_outra_obra(verifica_populada):
    svc, _, _ = verifica_populada
    outra = extract(ECA)[0]
    antes = _runs(svc)
    with pytest.raises(ValueError):
        svc._verificar_citacao_com_referencia(LSA, _path=outra.path, _cite=outra)
    proprio = extract(LSA)[0]
    with pytest.raises(ValueError):
        svc._verificar_citacao_com_referencia(proprio.raw, _path="outro.caminho", _cite=proprio)
    with pytest.raises(ValueError):
        svc._verificar_citacao_com_referencia(proprio.raw, _path=proprio.path, _cite=None)
    assert _runs(svc) == antes  # nenhum resultado nem recibo


def test_metodo_privado_aceita_referencia_da_propria_entrada(verifica_populada):
    svc, rw, _ = verifica_populada
    cite = extract(LSA)[0]
    out = svc._verificar_citacao_com_referencia(cite.raw, _path=cite.path, _cite=cite)
    assert out["identity"]["status"] == "verified"
    assert _ids_de_evidencia(out) == {rw.capture_id}


# --- verificar_texto ------------------------------------------------------------------------------------------

def test_verificar_texto_estados_e_evidencia_por_citacao(verifica_populada):
    svc, rw, _ = verifica_populada
    r = svc.verificar_texto(f"{LSA}; {ECA}; {RCVM}.")
    assert [c["status"] for c in r["citacoes"]] == ["encontrada", "indisponivel", "requer_conferencia"]
    primeira, segunda, terceira = r["citacoes"]
    assert "6.404" in primeira["citacao"] or "6404" in primeira["citacao"]
    assert primeira["identity"]["status"] == "verified"
    assert {e.get("capture_id") for e in primeira["identity"]["evidence"]} == {rw.capture_id}
    assert "8.069" in segunda["citacao"] and "160" in terceira["citacao"]
    for c in (segunda, terceira):
        assert c["identity"]["status"] != "verified"
        assert rw.capture_id not in _ids_de_evidencia(c)
    assert all(c["verificacao"] is not None and c["verificacao"].get("run_id") for c in r["citacoes"])


def test_verificar_texto_cc_sem_excecao_e_com_dois_resultados(verifica_populada):
    svc, rw, _ = verifica_populada
    texto = "Art. 14 do CC. Conforme o CC, aplica-se o art. 5."
    r = svc.verificar_texto(texto)
    # Estados da auditoria D5 r2; campos reconferidos executando os métodos da main (5252b1b).
    assert r["total"] == 2
    assert len(r["citacoes"]) == 2
    assert [c["status"] for c in r["citacoes"]] == ["indisponivel", "requer_conferencia"]
    assert [c["citacao"] for c in r["citacoes"]] == ["Art. 14 do CC", "CC"]
    assert [c["span"] for c in r["citacoes"]] == [[0, 13], [26, 28]]
    assert [c["caminho"] for c in r["citacoes"]] == ["art14", None]
    assert [c["confidence"] for c in r["citacoes"]] == ["exata", "provavel"]
    assert [c["identity"]["status"] for c in r["citacoes"]] == ["unavailable", "unknown"]
    assert [c["identity"]["reason_code"] for c in r["citacoes"]] == [
        "COBERTURA", "ASSOCIACAO_REQUER_CONFERENCIA"]
    for c in r["citacoes"]:
        inicio, fim = c["span"]
        assert c["citacao"] == texto[inicio:fim]
        assert c["citacao"]
        assert c["identity"]["status"] != "verified"
        assert rw.capture_id not in _ids_de_evidencia(c)
        assert c["verificacao"]["run_id"]
        assert c["verificacao"]["identity"] == c["identity"]
        assert c["text"] == c["verificacao"]["text"]
    assert all(c["status"] in {"indisponivel", "formato_invalido", "requer_conferencia", "ambigua"}
               for c in r["citacoes"])  # acervo sem o CC: nunca confirma


def test_verificar_texto_passa_pela_fachada_guardada_com_referencia_da_propria_citacao(verifica_populada, monkeypatch):
    svc, _, _ = verifica_populada
    vistos = []
    original = Verifica._verificar_citacao_com_referencia

    def espia(self, citacao, *a, **kw):
        vistos.append((citacao, kw.get("_cite")))
        return original(self, citacao, *a, **kw)

    monkeypatch.setattr(Verifica, "_verificar_citacao_com_referencia", espia)
    svc.verificar_texto(f"{LSA}; {ECA}.")
    com_ref = [(c, ref) for c, ref in vistos if ref is not None]
    assert len(com_ref) == 2
    assert all(c == ref.raw for c, ref in com_ref)
    vistos.clear()
    svc.verificar_citacao(LSA)  # chamada pública não carrega referência
    assert vistos and all(ref is None for _, ref in vistos)


@pytest.mark.parametrize("aninhada", [LSA, ECA], ids=["mesma_entrada", "outra_obra"])
@pytest.mark.parametrize("falha", [False, True], ids=["retorno", "excecao"])
def test_referencia_de_texto_e_de_uso_unico_e_nao_vaza(verifica_populada, monkeypatch, aninhada, falha):
    svc, rw, _ = verifica_populada
    original = Verifica._verificar_citacao_com_referencia
    referencias = []
    resultados = []

    def espia(self, citacao, *a, **kw):
        referencias.append((citacao, kw["_cite"], kw["_path"]))
        if len(referencias) == 1:
            # Antes do finally de verificar_texto: a chamada aninhada já deve estar sem referência,
            # inclusive quando o texto é idêntico e a guarda de raw/path não detectaria o vazamento.
            resultados.append(self.verificar_citacao(aninhada))
            if falha:
                raise RuntimeError("falha apos chamada aninhada")
        return original(self, citacao, *a, **kw)

    monkeypatch.setattr(Verifica, "_verificar_citacao_com_referencia", espia)
    if falha:
        with pytest.raises(RuntimeError, match="falha apos chamada aninhada"):
            svc.verificar_texto(LSA)
    else:
        r = svc.verificar_texto(LSA)
        assert [c["status"] for c in r["citacoes"]] == ["encontrada"]
        assert r["citacoes"][0]["identity"]["status"] == "verified"
        assert _ids_de_evidencia(r["citacoes"][0]) == {rw.capture_id}
    assert len(referencias) == 2
    citacao, cite, path = referencias[0]
    assert cite is not None and cite.raw == citacao and cite.path == path
    assert referencias[1] == (aninhada, None, None)
    assert len(resultados) == 1
    if aninhada == LSA:
        assert resultados[0]["identity"]["status"] == "verified"
        assert _ids_de_evidencia(resultados[0]) == {rw.capture_id}
    else:
        assert resultados[0]["identity"]["status"] != "verified"
        assert rw.capture_id not in _ids_de_evidencia(resultados[0])
    assert fachada._REFERENCIA_DE_TEXTO.get() is None
    antes = _runs(svc)
    out = svc.verificar_citacao(ECA)  # nada herdado da chamada anterior: nenhum ValueError
    assert out["identity"]["status"] != "verified"
    assert _runs(svc) == antes + 1


def test_ambiguidade_vira_citacao_ambigua_com_recibo_por_citacao(verifica_populada, monkeypatch):
    svc, _, _ = verifica_populada

    def ambigua(*a, **k):
        raise SourceAmbiguous([{"work_id": "a"}, {"work_id": "b"}])

    monkeypatch.setattr(svc, "_resolve", ambigua)
    r = svc.verificar_texto("art. 1 da Lei 9.999/2000; art. 2 da Lei 9.999/2000")
    assert "citacoes" in r and r.get("total") == 2
    assert [c["status"] for c in r["citacoes"]] == ["ambigua", "ambigua"]
    for c in r["citacoes"]:
        assert c["identity"]["status"] == "ambiguous"
        assert c["verificacao"]["run_id"]
        assert c["verificacao"]["candidatos"] == [{"work_id": "a"}, {"work_id": "b"}]


def test_interceptar_verificar_citacao_ainda_alcanca_verificar_texto(verifica_populada, monkeypatch):
    svc, _, _ = verifica_populada
    monkeypatch.setattr(svc, "verificar_citacao", lambda *a, **kw: {
        "identity": {"status": "not_found", "reason_code": "NOVO_CODIGO", "evidence": []}})
    assert svc.verificar_texto(LSA)["citacoes"][0]["status"] == "indisponivel"


# --- estrutura e esquemas -------------------------------------------------------------------------------------

def test_estrutural_so_verificar_texto_define_referencia_e_so_o_publico_a_entrega_ao_privado():
    arvore = ast.parse(SERVICE.read_text(encoding="utf-8"))
    define, entrega = set(), set()
    for fn in ast.walk(arvore):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for no in ast.walk(fn):
            if not isinstance(no, ast.Call) or not isinstance(no.func, ast.Attribute):
                continue
            if no.func.attr == "set" and isinstance(no.func.value, ast.Name) \
                    and no.func.value.id == "_REFERENCIA_DE_TEXTO" and no.args \
                    and not (isinstance(no.args[0], ast.Constant) and no.args[0].value is None):
                define.add(fn.name)
            if no.func.attr in {"_verificar_citacao_com_referencia", "verificar_citacao"} \
                    and any(k.arg in {"_cite", "_path"} for k in no.keywords):
                entrega.add((fn.name, no.func.attr))
    assert define == {"verificar_texto"}
    assert entrega == {("verificar_citacao", "_verificar_citacao_com_referencia")}


def test_esquemas_mcp_e_rest_sem_parametros_internos(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from freoa_verifica import mcp_server as ms
    from freoa_verifica.rest import create_app

    monkeypatch.setenv("FV_OFFLINE", "1")
    mcp = ms.create_mcp(home=str(tmp_path))

    async def run():
        return [t.input_schema for t in await mcp.list_tools()]

    try:
        esquemas = asyncio.run(run())
    finally:
        [v.close() for v in ms._servicos.values()]
    assert esquemas
    for esq in esquemas:
        assert "_cite" not in str(esq) and "_path" not in str(esq)
    openapi = create_app(home=str(tmp_path)).openapi()
    assert "_cite" not in str(openapi) and "_path" not in str(openapi)
