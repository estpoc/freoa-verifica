"""CI em camadas: só PR de registro dispensa a matriz; nada mais, e nunca por falha (scripts/ci_escopo.py)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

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


# --- Prova sobre o YAML efetivo: parser completo, com rejeição de chaves duplicadas. ---

class YamlInvalido(ValueError):
    pass


class _WorkflowLoader(yaml.BaseLoader):
    # BaseLoader preserva on, true/false e versões como strings e não constrói
    # objetos Python a partir de tags. A sintaxe é consumida integralmente.
    def construct_mapping(self, node, deep=False):
        chaves = set()
        for chave, _ in node.value:
            if not isinstance(chave, yaml.ScalarNode):
                raise YamlInvalido("chave de workflow deve ser escalar")
            valor = self.construct_scalar(chave)
            if valor in chaves:
                raise YamlInvalido(f"linha {chave.start_mark.line + 1}: chave duplicada {valor!r}")
            chaves.add(valor)
        return super().construct_mapping(node, deep=deep)


def carregar_yaml(texto: str):
    try:
        loader = _WorkflowLoader(texto)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()
    except yaml.YAMLError as erro:
        raise YamlInvalido(str(erro)) from erro


def _ci() -> str:
    return (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")


PASSO_DISPENSA_IF = "${{ env.DISPENSA == 'true' }}"
PASSO_IF = "${{ env.DISPENSA != 'true' }}"
PASSO_SERIAL_IF = "${{ !cancelled() && env.DISPENSA != 'true' && steps.instalar.outcome == 'success' }}"
ECO = 'echo "dispensado: PR só de registro (docs/decisoes, docs/auditoria); nada a instalar nem testar"\n'
USES = [None, "actions/checkout", "actions/setup-python"]


def _problemas(texto: str) -> list[str]:
    """Contrato efetivo do job `test`, sobre o YAML carregado (não sobre o texto)."""
    try:
        doc = carregar_yaml(texto)
    except YamlInvalido as erro:
        return [f"YAML inválido: {erro}"]
    p = []
    job = doc["jobs"]["test"]
    if job.get("needs") != "escopo":
        p.append("needs")
    if job.get("if") != CONDICAO:
        p.append(f"if do job: {job.get('if')!r}")
    if job.get("env") != {"DISPENSA": DISPENSA}:
        p.append("env.DISPENSA")
    if not str(job["strategy"]["matrix"]).startswith("${{ fromJSON(needs.escopo.outputs.matriz"):
        p.append("matriz")
    if job["strategy"].get("fail-fast") != "false" or "continue-on-error" in job:
        p.append("fail-fast/continue-on-error do job")
    passos = job["steps"]
    if len(passos) != 7:
        return p + [f"número de passos: {len(passos)}"]
    d = passos[0]
    if set(d) != {"name", "if", "shell", "run"} or d["if"] != PASSO_DISPENSA_IF or d["shell"] != "bash":
        p.append("passo de dispensa: chaves/if/shell")
    if d.get("run") != ECO:
        p.append(f"passo de dispensa: run {d.get('run')!r}")
    for k, passo in enumerate(passos[1:], 1):
        if "continue-on-error" in passo:
            p.append(f"passo {k}: continue-on-error")
        esperado = PASSO_SERIAL_IF if k == 6 else PASSO_IF
        if passo.get("if") != esperado:
            p.append(f"passo {k}: if {passo.get('if')!r}")
        if k in (1, 2):
            if not str(passo.get("uses", "")).startswith(USES[k]):
                p.append(f"passo {k}: uses")
        elif not passo.get("run"):
            p.append(f"passo {k}: sem run")
    for k, trecho in ((3, "python -m build"), (4, "pip install --require-hashes -r requirements/ci.lock"),
                      (5, '-m "not serial and not live'), (6, '-m "serial and not live')):
        if trecho not in str(passos[k].get("run", "")):
            p.append(f"passo {k}: run sem {trecho!r}")
    if passos[4].get("id") != "instalar":
        p.append("id instalar")
    return p


def test_yaml_do_workflow_e_valido_e_o_contrato_efetivo_vale():
    assert _problemas(_ci()) == []


def test_carregador_rejeita_o_defeito_da_rodada_1():
    ruim = _ci().replace('        run: |\n          echo "dispensado:', '        run: echo "dispensado:', 1)
    assert ruim != _ci()
    with pytest.raises(YamlInvalido, match="mapping values are not allowed"):
        carregar_yaml(ruim)
    problemas = _problemas(ruim)
    assert problemas and problemas[0].startswith("YAML inválido")


@pytest.mark.parametrize("nome", ["ci.yml", "release.yml", "pypi.yml"])
def test_workflows_sao_yaml_valido(nome):
    carregar_yaml((ROOT / ".github/workflows" / nome).read_text(encoding="utf-8"))


@pytest.mark.parametrize("valor", [
    "[main", "{main", "[main}", "{main: [push}",
    "[main] lixo", "{main: push} lixo", "[main,,push]",
])
def test_yaml_invalido_em_colecao_de_fluxo_reprova_workflow(valor):
    # Mutação sintética em memória: a estrutura do job continua intacta.
    ruim = _mutar("branches: [main]", f"branches: {valor}")
    problemas = _problemas(ruim)
    assert problemas and problemas[0].startswith("YAML inválido")


@pytest.mark.parametrize("sufixo", [
    " chave: valor\n", "- item\n", "---\nsegundo: documento\n",
    "...\nlixo\n", "\tchave: valor\n",
])
def test_yaml_invalido_apos_job_reprova_workflow(sufixo):
    problemas = _problemas(_ci() + sufixo)
    assert problemas and problemas[0].startswith("YAML inválido")


@pytest.mark.parametrize("texto,esperado", [
    ("on: {push: {branches: [main, 'release: stable']}}\n",
     {"on": {"push": {"branches": ["main", "release: stable"]}}}),
    (r'run: "echo \"ok\""' + '\n', {"run": 'echo "ok"'}),
])
def test_carregador_interpreta_yaml_completo(texto, esperado):
    assert carregar_yaml(texto) == esperado


def _mutar(de: str, para: str, vezes: int = -1) -> str:
    ci = _ci()
    assert de in ci, de
    return ci.replace(de, para, vezes)


_SERIAL_IF = "if: ${{ !cancelled() && env.DISPENSA != 'true' && steps.instalar.outcome == 'success' }}"
MUTACOES = {
    "seis condicionais neutralizados": lambda: _mutar(
        "if: ${{ env.DISPENSA != 'true' }}", "if: ${{ false }} # env.DISPENSA != 'true'"),
    "serial neutralizado": lambda: _mutar(_SERIAL_IF, "if: ${{ false }} # env.DISPENSA != 'true'"),
    "serial invertido": lambda: _mutar("&& env.DISPENSA != 'true' &&", "&& env.DISPENSA == 'true' &&"),
    "serial sem a condição de instalação": lambda: _mutar(" && steps.instalar.outcome == 'success'", ""),
    "dispensa com || true": lambda: _mutar('nem testar"\n', 'nem testar" || true\n'),
    "dispensa que falha": lambda: _mutar('nem testar"\n', 'nem testar"\n          exit 1\n'),
    "dispensa com continue-on-error": lambda: _mutar(
        "        shell: bash\n        run: |\n          echo",
        "        shell: bash\n        continue-on-error: true\n        run: |\n          echo", 1),
    "dispensa invertida": lambda: _mutar(
        "if: ${{ env.DISPENSA == 'true' }}", "if: ${{ env.DISPENSA != 'true' }}"),
    "if do job com so_registro": lambda: _mutar(
        "if: ${{ !cancelled() }}", "if: ${{ !cancelled() && needs.escopo.outputs.so_registro != 'true' }}", 1),
    "chave if duplicada": lambda: _mutar(
        "    if: ${{ !cancelled() }}\n", "    if: ${{ !cancelled() }}\n    if: false\n", 1),
    "env.DISPENSA sempre falso": lambda: _mutar(
        "DISPENSA: ${{ needs.escopo.result == 'success' && needs.escopo.outputs.so_registro == 'true' }}",
        "DISPENSA: 'false'"),
    "yaml inválido": lambda: _mutar(
        '        run: |\n          echo "dispensado:', '        run: echo "dispensado:', 1),
}


@pytest.mark.parametrize("nome", sorted(MUTACOES))
def test_mutacao_do_workflow_e_reprovada(nome):
    assert _problemas(MUTACOES[nome]()) != []
