"""Diagnóstico de tempos de teste no CI (scripts/ci_tempos.py). Não vai na wheel: lê o checkout."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.repositorio

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "ci_tempos.py"
if not SCRIPT.exists():  # job da wheel: sem checkout
    pytest.skip("exige o checkout (scripts/)", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("ci_tempos", SCRIPT)
ct = importlib.util.module_from_spec(_spec)
sys.modules["ci_tempos"] = ct
_spec.loader.exec_module(ct)


def _junit(caminho: Path, casos: str) -> Path:
    caminho.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<testsuites><testsuite name="pytest">'
        f"{casos}</testsuite></testsuites>\n",
        encoding="utf-8",
    )
    return caminho


def test_pareto_80_por_cento_pega_menor_prefixo():
    tempos = [
        ct.TempoTeste("a", "t.py", "j", 60.0),
        ct.TempoTeste("b", "t.py", "j", 30.0),
        ct.TempoTeste("c", "t.py", "j", 10.0),
    ]
    assert [t.nodeid for t in ct.pareto(tempos, 0.8)] == ["a", "b"]


def test_ler_junit_le_tempo_arquivo_e_job(tmp_path):
    xml = _junit(
        tmp_path / "junit-ubuntu-latest-3.12.xml",
        '<testcase classname="tests.test_x.TestY" name="test_z" time="2.0"/>',
    )
    (item,) = ct.ler_junit([xml])
    assert item.segundos == 2.0
    assert item.arquivo == "tests/test_x.py"
    assert item.job == "ubuntu-latest-3.12"
    assert item.nodeid == "tests/test_x.py::TestY::test_z"


def test_ler_junit_time_ausente_vira_zero(tmp_path):
    xml = _junit(
        tmp_path / "junit-windows-latest-3.11.xml",
        '<testcase classname="tests.test_w" name="test_q"/>',
    )
    (item,) = ct.ler_junit([xml])
    assert item.segundos == 0.0
    assert item.arquivo == "tests/test_w.py"
    assert item.nodeid == "tests/test_w.py::test_q"
    assert item.job == "windows-latest-3.11"


def test_ler_junit_usa_atributo_file_e_busca_recursiva(tmp_path):
    sub = tmp_path / "baixado" / "junit-ubuntu-latest-3.13"
    sub.mkdir(parents=True)
    _junit(
        sub / "junit-ubuntu-latest-3.13.xml",
        '<testcase classname="tests.test_k.TestA" name="test_f" file="tests/test_k.py" time="1.5"/>',
    )
    (item,) = ct.ler_junit([tmp_path / "baixado"])
    assert item.arquivo == "tests/test_k.py"
    assert item.job == "ubuntu-latest-3.13"
    assert item.segundos == 1.5


def test_cli_grava_csv_ordenado_por_segundos(tmp_path):
    _junit(
        tmp_path / "junit-ubuntu-latest-3.12.xml",
        '<testcase classname="tests.test_a" name="lento" time="9.0"/>'
        '<testcase classname="tests.test_a" name="rapido" time="0.5"/>'
        '<testcase classname="tests.test_b" name="medio" time="3.0"/>',
    )
    saida = tmp_path / "tempos.csv"
    assert ct.main([str(tmp_path), "--saida", str(saida)]) == 0
    linhas = saida.read_text(encoding="utf-8").splitlines()
    assert linhas[0] == "job,arquivo,nodeid,segundos"
    segundos = [float(linha.rsplit(",", 1)[1]) for linha in linhas[1:]]
    assert segundos == sorted(segundos, reverse=True) == [9.0, 3.0, 0.5]
    assert linhas[1].startswith("ubuntu-latest-3.12,tests/test_a.py,tests/test_a.py::lento,")


def test_jsonl_soma_fases_e_ignora_linha_truncada(tmp_path):
    arq = tmp_path / "tempos-windows-latest-3.12.jsonl"
    arq.write_text(
        '{"nodeid": "tests/t_a.py::x", "fase": "setup", "segundos": 0.5}\n'
        '{"nodeid": "tests/t_a.py::x", "fase": "call", "segundos": 1.5}\n'
        '{"nodeid": "tests/t_a.py::y", "fa',
        encoding="utf-8",
    )
    tempos = ct.ler_jsonl([arq])
    assert [(t.nodeid, t.arquivo, t.job, t.segundos) for t in tempos] == [
        ("tests/t_a.py::x", "tests/t_a.py", "windows-latest-3.12", 2.0)
    ]


def test_entradas_preferem_junit_e_usam_jsonl_do_job_cortado(tmp_path):
    _junit(tmp_path / "junit-ubuntu-latest-3.11.xml",
           '<testcase classname="tests.test_a" name="t1" time="3.0"/>')
    (tmp_path / "tempos-ubuntu-latest-3.11.jsonl").write_text(
        '{"nodeid": "tests/test_a.py::t1", "fase": "call", "segundos": 9.0}\n', encoding="utf-8")
    (tmp_path / "tempos-windows-latest-3.12.jsonl").write_text(
        '{"nodeid": "tests/test_b.py::t2", "fase": "call", "segundos": 7.0}\n', encoding="utf-8")
    tempos = sorted(ct.ler_entradas([tmp_path]), key=lambda t: t.job)
    assert [(t.job, t.segundos) for t in tempos] == [("ubuntu-latest-3.11", 3.0), ("windows-latest-3.12", 7.0)]


def test_plugin_grava_uma_linha_por_fase(tmp_path):
    import subprocess
    alvo = tmp_path / "t_simples.py"
    alvo.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    saida = tmp_path / "tempos-x.jsonl"
    import os
    env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts"), "FV_CI_TEMPOS_JSONL": str(saida)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "ci_tempos_plugin", "-p", "no:cacheprovider",
                        str(alvo)], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    fases = [__import__("json").loads(l)["fase"] for l in saida.read_text(encoding="utf-8").splitlines()]
    assert fases == ["setup", "call", "teardown"]
