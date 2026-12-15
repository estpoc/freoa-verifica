"""Integração #158/#161: capturas reais e divergência sintética em memória.

Reutiliza o gerador de cotejo do #158; não altera bytes das fixtures.
Retirar o veto deve quebrar T1; retirar a cobertura deve quebrar T2.
"""

import ast
import json
from pathlib import Path

import pytest

from freoa_verifica import verify
from freoa_verifica.registro import politica_atual
from tests.test_concordancia_veto import ambiente, guardar, sem_rede  # noqa: F401


def test_h8_aceita_finalizacao_centralizada():
    from tests.test_citacao_lista_caminho_selecionado import (
        test_h8_selecao_explicita_em_todas_as_saidas,
    )

    test_h8_selecao_explicita_em_todas_as_saidas()


@pytest.mark.parametrize("indice", range(7))
@pytest.mark.parametrize("mutacao", ["omitir", "sempre", "nunca", "persistencia"])
def test_h8_detecta_perda_de_selecao_em_cada_chamada(monkeypatch, indice, mutacao):
    tree = ast.parse(Path(verify.__file__).read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "verificar")
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "_persist"]
    call = calls[indice]
    if mutacao == "persistencia":
        call.args[1] = ast.Constant(False)
    elif mutacao == "omitir":
        call.keywords = [kw for kw in call.keywords if kw.arg != "caminho_selecionado"]
    else:
        next(kw for kw in call.keywords if kw.arg == "caminho_selecionado").value = ast.Constant(
            mutacao == "sempre",
        )
    _fonte_mutada(monkeypatch, tree)
    with pytest.raises(AssertionError):
        test_h8_aceita_finalizacao_centralizada()


@pytest.mark.parametrize("indice", range(11))
def test_h8_e_t6_detectam_cada_desvio_do_finalizador(monkeypatch, indice):
    tree = ast.parse(Path(verify.__file__).read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "verificar")
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "finalizar"]
    calls[indice].func.id = "_persist"
    _fonte_mutada(monkeypatch, tree)
    with pytest.raises(AssertionError):
        test_h8_aceita_finalizacao_centralizada()
    with pytest.raises(AssertionError):
        test_t6_saidas_posteriores_passam_pelo_ponto_unico()


def _fonte_mutada(monkeypatch, tree):
    """Mutação só em memória; a fonte de produção e as fixtures ficam intactas."""
    original = Path.read_text
    source = ast.unparse(tree)

    def read_text(path, *args, **kwargs):
        if path == Path(verify.__file__):
            return source
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)


@pytest.mark.parametrize("persistir", [True, False])
@pytest.mark.parametrize("composta,diverge,status,motivo", [
    pytest.param(False, True, "unknown", "divergencia_entre_fontes", id="T1"),
    pytest.param(True, False, "not_assessed", "ASSOCIACAO_REQUER_CONFERENCIA", id="T2"),
    pytest.param(True, True, "unknown", "divergencia_entre_fontes", id="T3"),
    pytest.param(False, False, "verified", "TEXTO_OK", id="T4"),
])
def test_protecoes_e_persistencia(ambiente, persistir, composta, diverge, status, motivo):
    svc, rw, path, cite, n = ambiente
    guardar(ambiente, "diverge_texto" if diverge else "concorda")
    if composta:
        cite += f" e art. 8 da Lei {n}/{rw.work_key.year}"
    antes = svc.conn.execute("SELECT count(*) FROM run").fetchone()[0]
    token = politica_atual.set("completo")
    try:
        result = verify.verificar(cite, trecho=rw.document.current_text(path),
                                  repo=svc.conn, resolver=svc._resolver, persistir=persistir)
    finally:
        politica_atual.reset(token)
    out = verify._result_to_json(result)
    assert out["citation"]["path"] == path
    assert out["text"]["status"] == status
    if status != "verified":
        assert out["text"]["reason_code"] == motivo
    assert out["identity"]["status"] == ("unknown" if composta else "verified")
    assert out["concordancia"]["estado"] == ("diverge_texto" if diverge else "concorda")
    depois = svc.conn.execute("SELECT count(*) FROM run").fetchone()[0]
    assert depois == antes + int(persistir)
    if persistir:
        row = svc.conn.execute("SELECT result_json FROM run WHERE id=?", (result.run_id,)).fetchone()
        gravado = json.loads(row[0])
        # run_id identifica a linha; _result_to_json não o inclui no conteúdo.
        assert gravado == out
    else:
        assert result.run_id is None


def test_t6_saidas_posteriores_passam_pelo_ponto_unico():
    tree = ast.parse(Path(verify.__file__).read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "verificar")
    final = next(n for n in func.body if isinstance(n, ast.FunctionDef) and n.name == "finalizar")
    retornos = []
    for stmt in func.body:
        if stmt.lineno <= final.lineno:
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Return):
                retornos.append(node)
                assert isinstance(node.value, ast.Call)
                assert isinstance(node.value.func, ast.Name)
                assert node.value.func.id == "finalizar", node.lineno
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "_persist", node.lineno
    assert retornos
    chamadas = [n for n in ast.walk(final) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "_persist"]
    assert len(chamadas) == 1
    assert isinstance(chamadas[0].args[1], ast.Name)
    assert chamadas[0].args[1].id == "persistir"
    assert "caminho_selecionado" in {kw.arg for kw in chamadas[0].keywords}
