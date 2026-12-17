"""Numeração das decisões da 1.4.0 (NUMERACAO-1.4.0.md): padrão do nome, faixa sem repetição, caminhos citados existentes
e conferidor de release (lista fechada por arquivo e contexto, falha de leitura não é conferência limpa)."""

import importlib.util
import re
import subprocess
from collections import Counter
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
DECISOES = RAIZ / "docs" / "decisoes"
MARCA = "X" * 4  # montada para este arquivo não conter a marca literal
PREFIXO = "docs/" + "decisoes/"  # idem: o teste não pode "citar" caminhos de decisão

# Fora do padrão `NNNN-` na main, listados nominalmente.
FORA_DO_PADRAO = {"NUMERACAO-1.4.0.md"}

# Citações que não são remissões a decisão real: (arquivo, nome citado).
CITACOES_FICTICIAS = {("tests/test_ci_escopo.py", n) for n in ("0087.md", "0088.md", "x.md")}

# Todo nome citado após o prefixo, com o sufixo `.md`; `<...>` marca modelo.
CITADO = re.compile(r"docs[/\\]decisoes[/\\]([\w.<>\-]+?\.md)")
MODELO = re.compile(rf"^({MARCA}|\d{{4}}|NNNN)-<[a-z\-]+>\.md$")


def citados_inexistentes(texto: str, existentes: set[str]) -> list[str]:
    """Nomes citados que não existem e não são o modelo permitido."""
    return [n for n in CITADO.findall(texto) if n not in existentes and not MODELO.match(n)]


def _existentes() -> set[str]:
    return {p.name for p in DECISOES.iterdir()}


def test_todo_arquivo_comeca_por_quatro_digitos_e_hifen():
    ruins = [n for n in _existentes() if n not in FORA_DO_PADRAO and not re.match(r"\d{4}-", n)]
    assert ruins == []


def test_numeros_da_faixa_0113_a_0151_nao_se_repetem():
    nums = Counter(p.name[:4] for p in DECISOES.glob("[0-9][0-9][0-9][0-9]-*") if 113 <= int(p.name[:4]) <= 151)
    assert [n for n, c in nums.items() if c > 1] == []


def test_caminhos_de_decisao_citados_existem():
    existentes = _existentes()
    ausentes = []
    arquivos = [RAIZ / "CONTRIBUTING.md"]
    for pasta in ("freoa_verifica", "tests", "docs"):
        arquivos += [p for p in (RAIZ / pasta).rglob("*") if p.is_file() and p.suffix in {".py", ".md", ".txt", ".json"}]
    for arq in arquivos:
        rel = arq.relative_to(RAIZ).as_posix()
        try:
            texto = arq.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for nome in citados_inexistentes(texto, existentes):
            if (rel, nome) not in CITACOES_FICTICIAS:
                ausentes.append(f"{rel}: {nome}")
    assert ausentes == []


@pytest.mark.parametrize(
    "citacao",
    [
        PREFIXO + MARCA + "-epigrafe-propria.md",  # marca no nome de decisão que não existe
        PREFIXO + "NUMERACAO-inexistente.md",
        PREFIXO + "0999-auditoria-inexistente.md",
        PREFIXO + "0113.md",  # sem hífen
        PREFIXO.replace("/", "\\") + "0999-barra-invertida.md",
        PREFIXO + "<tema>.md",  # modelo fora do formato permitido
    ],
)
def test_reconhecedor_de_citacao_pega_a_forma(citacao):
    assert citados_inexistentes(f"ver `{citacao}` e mais", _existentes()) != []


@pytest.mark.parametrize(
    "citacao",
    [PREFIXO + "0113-indice-federal.md", PREFIXO + MARCA + "-<tema>.md", PREFIXO + "NUMERACAO-1.4.0.md"],
)
def test_reconhecedor_de_citacao_aceita_existente_e_modelo(citacao):
    assert citados_inexistentes(f"ver `{citacao}`.", _existentes()) == []


# --- conferidor de release ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def conferidor():
    spec = importlib.util.spec_from_file_location("conferir_numeracao_decisoes", RAIZ / "scripts" / "conferir_numeracao_decisoes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _repo(tmp_path: Path, arquivos: dict[str, str]) -> Path:
    for rel, texto in arquivos.items():
        alvo = tmp_path / rel
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(texto, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # noqa: S603, S607
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)  # noqa: S603, S607
    return tmp_path


def test_conferidor_aceita_so_o_contexto_autorizado(conferidor, tmp_path):
    raiz = _repo(tmp_path, {
        "CONTRIBUTING.md": f"- [ ] registro em `{PREFIXO}{MARCA}-<tema>.md`, com `{MARCA}` literal; o mantenedor numera\n",
        "freoa_verifica/service.py": f"# {MARCA}: última atribuição antes do recibo, após situação\n",
    })
    assert conferidor.pendencias(raiz) == []


@pytest.mark.parametrize(
    "rel",
    ["CONTRIBUTING.md", "freoa_verifica/service.py", "CHANGELOG.md", "tests/fixtures/citacao_0102_baseline.json"],
)
def test_conferidor_pega_remissao_nova_em_arquivo_com_excecao(conferidor, tmp_path, rel):
    raiz = _repo(tmp_path, {rel: f"decisão {MARCA}-nova-remissao-indevida\n"})
    assert [a for a in conferidor.pendencias(raiz) if a.startswith(rel + ":1:")]


def test_conferidor_pega_segunda_ocorrencia_na_linha_autorizada(conferidor, tmp_path):
    linha = f"# {MARCA}: última atribuição antes do recibo e também {MARCA}\n"
    raiz = _repo(tmp_path, {"freoa_verifica/service.py": linha})
    assert conferidor.pendencias(raiz) != []


def test_conferidor_pega_arquivo_de_nome_provisorio(conferidor, tmp_path):
    raiz = _repo(tmp_path, {f"docs/decisoes/{MARCA}-tema.md": "x\n"})
    assert conferidor.pendencias(raiz) != []


def test_conferidor_falha_de_leitura_nao_e_conferencia_limpa(conferidor, tmp_path, monkeypatch):
    raiz = _repo(tmp_path, {"freoa_verifica/identity.py": "x = 1\n"})
    original = Path.read_text

    def negar(self, *a, **k):
        if self.name == "identity.py":
            raise PermissionError("negado")
        return original(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", negar)
    achados = conferidor.pendencias(raiz)
    assert achados and "identity.py" in achados[0] and "ilegível" in achados[0]


def test_conferidor_main_devolve_erro_com_pendencia(conferidor, monkeypatch):
    monkeypatch.setattr(conferidor, "pendencias", lambda: ["x"])
    assert conferidor.main() == 1
