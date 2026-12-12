"""Guarda: nenhum resto de auditoria ou rascunho rastreado no repositório."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_PREFIXOS_TMP = (".tmp-", "entrega-")
_RAIZES_PROIBIDAS = (".auditoria-tmp", ".tmp")


def caminhos_proibidos(caminhos: list[str]) -> list[str]:
    """Filtra os caminhos rastreados que ficam sob diretório de resto na raiz."""
    proibidos = []
    for caminho in caminhos:
        topo = caminho.replace("\\", "/").split("/", 1)[0]
        if topo in _RAIZES_PROIBIDAS or topo.startswith(_PREFIXOS_TMP):
            proibidos.append(caminho)
    return proibidos


@pytest.mark.repositorio
def test_filtro_pega_restos_e_poupa_o_resto() -> None:
    entrada = [
        ".auditoria-tmp/a/registro.key",
        ".auditoria-tmp/.fv.lock",
        ".tmp/x.py",
        ".tmp-rascunho/y.txt",
        "entrega-t24h/z.md",
        "tests/test_ok.py",
        "freoa_verifica/.tmp-nao-e-raiz/a.py",
        "docs/entrega-nao-e-raiz.md",
        ".tmpfoo/a",
        ".gitignore",
    ]
    assert caminhos_proibidos(entrada) == [
        ".auditoria-tmp/a/registro.key",
        ".auditoria-tmp/.fv.lock",
        ".tmp/x.py",
        ".tmp-rascunho/y.txt",
        "entrega-t24h/z.md",
    ]
    assert caminhos_proibidos(["tests/test_ok.py"]) == []


@pytest.mark.repositorio
def test_nenhum_resto_rastreado() -> None:
    git = shutil.which("git")
    if git is None or not (RAIZ / ".git").exists():
        pytest.skip("sem checkout git")
    saida = subprocess.run(
        [git, "ls-files", "-z"], cwd=RAIZ, capture_output=True, check=True
    ).stdout.decode("utf-8")
    achados = caminhos_proibidos([c for c in saida.split("\0") if c])
    assert not achados, (
        f"{len(achados)} arquivo(s) de resto rastreado(s); primeiros: "
        + ", ".join(achados[:10])
    )
