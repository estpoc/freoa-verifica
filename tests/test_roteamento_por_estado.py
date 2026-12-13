"""Roteamento por estado (Task 7.1): o texto-fonte só roteia ferramentas que existem."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

# Lê docs/ do checkout: fora da wheel instalada (CI copia só tests/).
pytestmark = pytest.mark.repositorio

RAIZ = Path(__file__).resolve().parent.parent
PARAMETROS = {"data"}
ADIADAS = ("obter_estrutura", "listar_alteracoes", "obter_remissoes")


@pytest.fixture(scope="module")
def DOC() -> str:
    return (RAIZ / "docs" / "integracao" / "roteamento-por-estado.md").read_text(
        encoding="utf-8"
    )


@pytest.fixture(scope="module")
def DECISAO() -> str:
    return (RAIZ / "docs" / "decisoes" / "XXXX-escopo-final-1.4.0.md").read_text(
        encoding="utf-8"
    )


def _tabela(doc: str) -> list[tuple[str, str]]:
    linhas = []
    for ln in doc.splitlines():
        if ln.startswith("|") and "---" not in ln:
            cel = [c.strip() for c in ln.strip("|").split("|")]
            if cel[0] != "Pedido":
                linhas.append((cel[0], cel[1]))
    return linhas


def _frases(texto: str) -> list[str]:
    return [f for f in re.split(r"(?<=[.;:!?])\s+|\n+", texto) if f.strip()]


def test_ferramentas_da_tabela_existem_em_create_mcp(DOC, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from mcp import Client

    from freoa_verifica.mcp_server import create_mcp

    monkeypatch.setenv("FV_HOME", str(tmp_path))
    mcp = create_mcp(home=str(tmp_path))

    async def _run() -> set[str]:
        async with Client(mcp) as client:
            return {t.name for t in (await client.list_tools()).tools}

    existentes = asyncio.run(_run())
    citadas = {
        n
        for _, cel in _tabela(DOC)
        for n in re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", cel)
        if n not in PARAMETROS
    }
    assert len(citadas) >= 9
    assert citadas <= existentes, citadas - existentes


def test_ferramentas_adiadas_nao_constam_como_disponiveis(DOC):
    tabela = " ".join(c for _, c in _tabela(DOC))
    for nome in ADIADAS:
        assert nome not in tabela
        assert f"`{nome}`" not in DOC
        for frase in _frases(DOC):
            if nome in frase:
                assert "não existem" in frase


def test_cinco_estados_tem_conduta(DOC):
    for estado in ("verified", "unknown", "unavailable", "ambiguous", "not_found"):
        assert re.search(rf"^- `{estado}`: \S", DOC, re.M), estado


def test_nao_achado_e_sem_inexistente(DOC):
    assert "não achado nesta base" in DOC
    assert "inexistente" not in DOC.lower()


def test_jusratio_sempre_nao_verificado(DOC):
    achadas = [f for f in _frases(DOC) if "jusratio" in f.lower()]
    assert achadas
    for frase in achadas:
        assert "não verificad" in frase, frase


def test_vigencia_e_presuncao_tratadas(DOC):
    assert "`sem_revogacao_registrada` nunca é relatada como vigente" in DOC
    assert "`resolucao_presumida`" in DOC and "caput" in DOC


def test_decisao_lista_tasks_adiadas_com_motivo(DECISAO):
    assert "XXXX" in DECISAO.splitlines()[0]
    for nome in ADIADAS:
        assert nome in DECISAO
    for task in ("Task 5.7", "Task 6.3", "Task 4.2", "Task 3.6"):
        assert task in DECISAO
    assert "1.4.1" in DECISAO
    assert "A Porta L não as usa" in DECISAO
    assert "Nada aqui autoriza verified sem captura oficial conferida" in DECISAO
