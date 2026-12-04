"""Testes de fachada do #69 (apelidos de uso corrente), guardados para a Task 5.7 da 1.4.0 final.

Estes testes exercitam `resolver_citacao`, `verificar_citacao` e `verificar_texto` de `service.py`, ou dependem de o serviço
passar `apelidos_novos=True`. O código correspondente de `service.py` está no PR #69 (estpoc) e NÃO entra agora; sem ele estes
testes falham. Nenhum foi removido nem enfraquecido: apenas separados dos de `extract`, `parse_one` e `verify.verificar`
(`tests/test_apelidos_de_uso_corrente.py`). A 5.7 remove o `skip`.
"""
from __future__ import annotations

import pytest

from freoa_verifica import citation as _citation
from freoa_verifica.aliases import WorkKey
from freoa_verifica.citation import APELIDO_NOVO_NAO_CONFIRMA

pytestmark = pytest.mark.skip(reason="Task 5.7 da 1.4.0 final: parte de service.py do #69")

ECA = WorkKey("federal", "lei", "8069", 1990)


def extract(texto, **kw):
    return _citation.extract(texto, **{"apelidos_novos": True, **kw})


def _com_caminho(texto):
    return [c for c in extract(texto) if c.path]


def _uma(texto):
    cs = _com_caminho(texto)
    assert len(cs) == 1, cs
    return cs[0]


def test_fachada_so_confirma_artigo_por_apelido_novo_quando_a_entrada_e_so_a_citacao(tmp_path, monkeypatch):
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        for texto in ["Ver o art. 3º do ECA.", "art. 1º do ECA, cf. Decreto Federal nº 8.069/2013"]:
            r = svc.verificar_texto(texto)
            assert [c["status"] for c in r["citacoes"] if c["caminho"]] == ["requer_conferencia"], (texto, r["citacoes"])
            assert svc.verificar_citacao(texto)["identity"]["reason_code"] != "OBRA_E_CAMINHO_OK", texto
        r = svc.verificar_texto("art. 3º do ECA")
        assert [(c["caminho"], c["status"]) for c in r["citacoes"] if c["caminho"]] == [("art3", "encontrada")]
        unica = svc.verificar_citacao("art. 3º do ECA (Lei nº 8.069/1990)")
        assert unica["identity"]["reason_code"] == "OBRA_E_CAMINHO_OK" and unica["citation"]["path"] == "art3"


def test_fachadas_nao_confirmam_o_que_a_entrada_nao_escreveu(tmp_path, monkeypatch):
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        for texto in ["art. 4º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do ECA (Lei nº 8.069, de 12 de 07 de 1990)",
                      "art. 4º do ECA (Lei nº 8.069/0090)", "ECA, art. 3º", "art. 3º, caput, § 1º, do ECA"]:
            assert svc.verificar_citacao(texto)["identity"]["status"] != "verified", texto
            assert all(c["status"] != "encontrada" for c in svc.verificar_texto(texto)["citacoes"]), texto
            assert svc.resolver_citacao(texto)["status"] != "encontrada", texto


def test_apelido_novo_nao_encurta_o_trecho_conferido_da_citacao_anterior(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(home=tmp_path) as svc:
        (cpc, *_resto) = svc.verificar_texto("art. 5º do CPC: “Leia a CLT agora.”")["citacoes"]
    assert cpc["citacao"] == "art. 5º do CPC" and cpc["trecho_conferido"] == "Leia a CLT agora."


def test_apelidos_novos_so_sao_pedidos_pelas_fachadas_de_citacao():
    """Percorre o pacote (AST): `apelidos_novos=True` só aparece nos pontos de entrada de citação do usuário."""
    import ast
    from pathlib import Path

    permitidos = {("service.py", "resolver_citacao"), ("service.py", "verificar_citacao"), ("service.py", "verificar_texto"),
                  ("service.py", "guardado")}  # `guardado`: resposta de identidade ambígua de verificar_citacao
    achados = set()

    class _Visita(ast.NodeVisitor):
        def __init__(self, arquivo):
            self.arquivo, self.pilha = arquivo, []

        def _funcao(self, no):
            self.pilha.append(no.name)
            self.generic_visit(no)
            self.pilha.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = _funcao

        def visit_keyword(self, no):
            if no.arg == "apelidos_novos" and isinstance(no.value, ast.Constant) and no.value.value is True:
                achados.add((self.arquivo, self.pilha[-1] if self.pilha else "<modulo>"))
            self.generic_visit(no)

    raiz = Path(_citation.__file__).parent
    for arq in raiz.rglob("*.py"):
        _Visita(arq.name).visit(ast.parse(arq.read_text(encoding="utf-8-sig")))
    achados = {a for a in achados if a[0] != "citation.py"}  # o próprio extrator se chama com True na segunda passada
    assert achados <= permitidos and ("service.py", "verificar_texto") in achados, achados


def test_verificar_texto_limite_de_200_e_trechos_sao_os_da_base(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(home=tmp_path) as svc:
        r = svc.verificar_texto("CTN; " * 200 + "art. 5º do CPC")
        assert any(c["citacao"] == "art. 5º do CPC" for c in r["citacoes"])  # a citação da base não é cortada pelas novas
        assert r["total_processado"] == 200 and r["truncado"] is True and r["total_detectado"] == 201
        r = svc.verificar_texto("art. 5º do CPC: “Leia a CLT agora.”")
        cpc = next(c for c in r["citacoes"] if c["citacao"] == "art. 5º do CPC")
        assert cpc["trecho_conferido"] == "Leia a CLT agora."
        base = svc.verificar_texto("art. 5º do CPC: “Leia a XYZ agora.”")["citacoes"][0]
        assert base["trecho_conferido"] == "Leia a XYZ agora."


def test_consulta_de_apelido_novo_nunca_muda_o_resultado_da_base_no_mesmo_texto(tmp_path, monkeypatch):
    """As citações da extração de sempre são consultadas primeiro, na ordem delas; as por apelido novo, depois."""
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    ordem = []
    with Verifica(home=tmp_path) as svc:
        original = svc.verificar_citacao

        def espia(citacao, *a, **k):
            ordem.append(citacao)
            return original(citacao, *a, **k)

        monkeypatch.setattr(svc, "verificar_citacao", espia)
        r = svc.verificar_texto("art. 4º do ECA; art. 1º da Lei nº 13.874/2019")
    assert ordem == ["art. 1º da Lei nº 13.874/2019", "art. 4º do ECA"]
    assert [c["span"][0] for c in r["citacoes"]] == sorted(c["span"][0] for c in r["citacoes"])  # a resposta sai por posição


@pytest.mark.parametrize("texto", ["art. 4º do ECA estadual", "art. 4º do ECA do Estado de São Paulo"])
def test_citacao_provavel_por_apelido_novo_nunca_vira_exata_a_jusante(tmp_path, monkeypatch, texto):
    from freoa_verifica import verify
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        direto = verify.verificar(texto, repo=None, resolver=svc._resolver_adapter(), persistir=False, apelidos_novos=True)
        assert direto.identity.status != "verified" and direto.citation.confidence == "provavel"
        (c,) = [c for c in svc.verificar_texto(texto)["citacoes"] if c["caminho"]]
        assert c["confidence"] == "provavel" and c["status"] == "requer_conferencia"
        assert c["verificacao"]["citation"]["confidence"] == "provavel"
        assert APELIDO_NOVO_NAO_CONFIRMA in c["verificacao"]["citation"]["flags"]
        out = svc.verificar_citacao(texto)
        assert out["identity"]["reason_code"] == "ASSOCIACAO_REQUER_CONFERENCIA" and out["citation"]["confidence"] == "provavel"


def test_apelido_novo_que_nao_cabe_no_limite_e_descartado_em_silencio(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    texto = "art. 5º do CPC; Estatuto" + " " * 3984 + "da Cidade"
    with Verifica(home=tmp_path) as svc:
        r = svc.verificar_texto(texto)
    assert [c["citacao"] for c in r["citacoes"]] == ["art. 5º do CPC"]
