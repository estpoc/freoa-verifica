"""CI em camadas: só PR de registro dispensa a matriz; nada mais, e nunca por falha (scripts/ci_escopo.py)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.repositorio

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "ci_escopo.py"
if not SCRIPT.exists():  # job da wheel: sem checkout
    pytest.skip("exige o checkout (scripts/)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("ci_escopo", SCRIPT)
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)


@pytest.mark.parametrize("arquivos", [
    ["docs/decisoes/0087-reordenacao-sessao-assistida.md"],
    ["docs/auditoria/1.4.0/release-1.4.0a5.md", "docs/auditoria/1.4.0/bench/freoa_raw.jsonl"],
    ["docs/auditoria/1.4.0/release-1.4.0a6.md"],
    ["docs/auditoria/1.4.0/release-1.4.0a7.md"],
])
def test_registro_dispensa(arquivos):
    assert ce.so_registro(arquivos) is True


@pytest.mark.parametrize("arquivos", [
    [],
    ["docs/CONTRATO.md"],
    ["README.md"],
    ["docs/decisoes/0087.md", "freoa_verifica/service.py"],
    ["docs/auditoria/1.4.0/s0-rodada1/s0_runner.py"],
    ["docs/decisoes/../../freoa_verifica/x.md"],
    ["docs\\decisoes\\x.md"],
    ["/docs/decisoes/x.md"],
    [".github/workflows/ci.yml"],
    ["tests/fixtures/FIXTURES.json"],
])
def test_qualquer_outro_caminho_exige_matriz(arquivos):
    assert ce.so_registro(arquivos) is False


@pytest.mark.parametrize("evento", ["push", "workflow_call", "workflow_dispatch", ""])
def test_fora_de_pull_request_sempre_matriz(evento, monkeypatch):
    monkeypatch.setattr(ce.subprocess, "run", lambda *a, **k: pytest.fail("não deveria consultar o git"))
    assert ce.decidir(evento, "a" * 40, "b" * 40) is False


def test_pull_request_sem_shas_exige_matriz():
    assert ce.decidir("pull_request", "", "b" * 40) is False


def test_erro_do_git_derruba_o_job(monkeypatch):
    def falha(*a, **k):
        raise subprocess.CalledProcessError(128, a[0])
    monkeypatch.setattr(ce.subprocess, "run", falha)
    with pytest.raises(subprocess.CalledProcessError):
        ce.decidir("pull_request", "a" * 40, "b" * 40)


def test_diff_por_merge_base_sem_renomeacao(monkeypatch):
    visto = {}

    class R:
        stdout = "docs/decisoes/0088.md\0".encode()

    def run(cmd, **k):
        visto["cmd"], visto["check"] = cmd, k.get("check")
        return R()
    monkeypatch.setattr(ce.subprocess, "run", run)
    assert ce.decidir("pull_request", "a" * 40, "b" * 40) is True
    assert visto["check"] is True and "--no-renames" in visto["cmd"] and f"{'a' * 40}...{'b' * 40}" in visto["cmd"]


CONDICAO = "${{ !cancelled() }}"
DISPENSA = "${{ needs.escopo.result == 'success' && needs.escopo.outputs.so_registro == 'true' }}"
NAO_DISPENSADO = "env.DISPENSA != 'true'"


def _chave_efetiva(bloco: str, chave: str) -> list[str]:
    """Valores de `chave` no nível do job (4 espaços), ignorando comentários: o que o runner avalia."""
    valores = []
    for linha in bloco.splitlines():
        if linha.startswith(f"    {chave}:") and not linha.startswith("     "):
            valores.append(linha.split(":", 1)[1].split(" #", 1)[0].strip())
    return valores


def _passos(bloco: str) -> list[str]:
    return ["      - " + p for p in bloco.split("\n      - ")[1:]]


def _teste(ci: str) -> str:
    return ci.split("\n  test:\n", 1)[1].split("\n  repositorio:", 1)[0]


def test_workflow_falha_fechada():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    teste = _teste(ci)
    assert _chave_efetiva(teste, "needs") == ["escopo"]
    # A dispensa NÃO pode estar no `if:` do job: o job pulado reporta uma só checagem `test` e a matriz não expande.
    assert _chave_efetiva(teste, "if") == [CONDICAO]
    assert "so_registro" not in CONDICAO
    repositorio = ci.split("\n  repositorio:\n", 1)[1].split("\n  lint:\n", 1)[0]
    lint = ci.split("\n  lint:\n", 1)[1]
    for bloco in (repositorio, lint):
        assert "needs:" not in bloco and "if:" not in bloco, "repositorio e lint rodam sempre"
    assert "workflow_call" in ci and "fetch-depth: 0" in ci


def test_so_registro_dispensa_os_passos_e_nao_a_matriz():
    teste = _teste((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    assert "matrix: ${{ fromJSON(needs.escopo.outputs.matriz" in teste  # a matriz expande sempre
    env = teste.split("    env:\n", 1)[1].split("\n    steps:", 1)[0]
    assert env.strip() == "DISPENSA: " + DISPENSA
    passos = _passos(teste)
    primeiro, demais = passos[0], passos[1:]
    # Primeiro passo: registra a dispensa e termina em sucesso (sem `continue-on-error`, sem `exit`).
    assert "if: ${{ env.DISPENSA == 'true' }}" in primeiro and "dispensado: PR só de registro" in primeiro
    assert "exit" not in primeiro and "continue-on-error" not in primeiro
    assert len(demais) == 6  # checkout, setup-python, build, instalar, teste, teste serial
    for passo in demais:
        assert NAO_DISPENSADO in passo, passo
    assert "continue-on-error" not in teste


@pytest.mark.parametrize("bloco", [
    "    needs: escopo\n    # if: " + CONDICAO + "\n    if: false\n",
    "    needs: escopo\n    if: ${{ !cancelled() && needs.escopo.outputs.so_registro != 'true' }}\n",
    "    needs: escopo\n    if: ${{ needs.escopo.outputs.so_registro != 'true' }}\n",
    "    needs: escopo\n    if: " + CONDICAO + "\n    if: false\n",
    "    needs: escopo\n    if: ${{ !cancelled() && !(needs.escopo.result == 'success' && "
    "needs.escopo.outputs.so_registro == 'true') }}\n",
    "    needs: escopo\n",
])
def test_condicao_afrouxada_ou_comentada_e_reprovada(bloco):
    assert _chave_efetiva(bloco, "if") != [CONDICAO]


def _dispensa(resultado: str, saida: str) -> bool:
    """Semântica de DISPENSA: só `escopo` com sucesso e `so_registro == 'true'` dispensa os passos."""
    return resultado == "success" and saida == "true"


@pytest.mark.parametrize("cancelado,resultado,saida,expande,dispensa", [
    (False, "success", "true", True, True),      # PR só de registro: matriz expande, passos dispensados
    (False, "success", "false", True, False),
    (False, "failure", "true", True, False),     # saída publicada antes de falha posterior não dispensa
    (False, "failure", "", True, False),
    (False, "cancelled", "true", True, False),   # cancelamento isolado de `escopo`
    (False, "skipped", "", True, False),
    (True, "cancelled", "", False, False),       # workflow cancelado: nada roda
])
def test_tabela_de_verdade_da_condicao(cancelado, resultado, saida, expande, dispensa):
    assert (not cancelado) is expande  # CONDICAO == !cancelled()
    assert _dispensa(resultado, saida) is dispensa
