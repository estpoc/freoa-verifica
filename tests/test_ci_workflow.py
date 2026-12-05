"""Contratos da Task 1.5: matriz publicada e particao completa da suite instalada."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.repositorio
ROOT = Path(__file__).resolve().parents[1]
FILTRO = "not live and not repositorio and not navegador_assistido and not navegador_automatizado"


@pytest.mark.parametrize("evento", ["pull_request", "push", "workflow_call"])
def test_matriz_publicada_por_evento(evento, tmp_path):
    destino = tmp_path / "output"
    env = dict(os.environ, EVENTO=evento, BASE="", CABECA="", GITHUB_OUTPUT=str(destino))
    p = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/ci_escopo.py")],
                       env=env, capture_output=True, text=True, check=True)
    saidas = dict(linha.split("=", 1) for linha in destino.read_text(encoding="utf-8").splitlines())
    assert "matriz" in saidas, p.stdout
    pares = [(i["os"], i["python-version"]) for i in json.loads(saidas["matriz"])["include"]]
    if evento == "pull_request":
        # Gate do Fable atendido na medição pós-xdist: Windows 3.12 no PR (versão em que a suíte é mais lenta).
        assert set(pares) == {("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.14"), ("windows-latest", "3.12")}
        assert len(pares) == 3
    else:
        assert set(pares) == {(s, v) for s in ("ubuntu-latest", "windows-latest")
                              for v in ("3.11", "3.12", "3.13", "3.14")}
        assert len(pares) == 8
    assert saidas["so_registro"] == "false"


def test_workflow_consume_saida_com_fallback_completo():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "matriz: ${{ steps.escopo.outputs.matriz }}" in ci
    linha = next(l.strip() for l in ci.splitlines() if l.strip().startswith("matrix:"))
    assert "fromJSON(needs.escopo.outputs.matriz || '" in linha
    fallback = json.loads(linha.split("|| '", 1)[1].split("'", 1)[0])
    assert fallback == {"os": ["ubuntu-latest", "windows-latest"], "python-version": ["3.11", "3.12", "3.13", "3.14"]}


def test_pytest_paralelo_e_serial_preservam_filtro():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    job = ci.split("\n  test:\n")[1].split("\n  repositorio:")[0]
    passos = [p for p in job.split("      - name:") if "python -m pytest" in p]
    assert len(passos) == 2
    paralelo, serial = passos
    assert "-n auto --dist loadfile" in paralelo
    assert re.search(r'\s-n(?:\s|=)', serial) is None
    assert f'-m "not serial and {FILTRO}"' in paralelo
    assert f'-m "serial and {FILTRO}"' in serial
    for passo in passos:
        assert 'FV_TEST_INSTALLED: "1"' in passo and 'PYTHONSAFEPATH: "1"' in passo
        assert 'cd "$TMPDIR"' in passo


def test_xdist_e_dependencia_com_hash_no_lock():
    lock = (ROOT / "requirements/ci.lock").read_text(encoding="utf-8")
    for pacote in ("pytest-xdist", "execnet"):
        assert re.search(rf"(?m)^{pacote}==[^\n]+\n\s+--hash=sha256:[0-9a-f]{{64}}", lock)


def test_marcador_serial_registrado():
    assert "    serial:" in (ROOT / "pytest.ini").read_text(encoding="utf-8")
    assert 'addinivalue_line("markers", "serial:' in (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert 'cp "$REPO/pytest.ini"' not in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
