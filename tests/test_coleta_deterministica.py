"""Coleta determinística (pendência 38): `--collect-only` não depende de PYTHONHASHSEED.

pytest-xdist exige que todos os workers coletem exatamente a mesma lista, na mesma
ordem e com os mesmos ids. Parametrização vinda de `set`/`frozenset`/`glob` sem
ordenação quebra isso. Este teste coleta a suíte em dois subprocessos com sementes
de hash diferentes e exige igualdade linha a linha.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.repositorio

RAIZ = Path(__file__).resolve().parent.parent
ESTE = Path(__file__).name


def _coletar(semente: int) -> list[str]:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = str(semente)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "tests",
            "-p",
            "no:cacheprovider",
            "--ignore",
            f"tests/{ESTE}",
        ],
        cwd=RAIZ,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    # Só linhas de id de teste; descarta o rodapé com contagem e tempo.
    return [ln for ln in proc.stdout.splitlines() if "::" in ln]


def test_coleta_igual_com_sementes_de_hash_diferentes():
    a = _coletar(1)
    b = _coletar(2)
    assert a, "coleta vazia"
    assert len(a) == len(b), f"contagens diferem: {len(a)} != {len(b)}"
    diferencas = [(i, x, y) for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
    assert not diferencas, "\n".join(f"{i}: {x}  !=  {y}" for i, x, y in diferencas[:20])
