"""Plugin do pytest para o workflow `ci-tempos.yml`: grava a duração de cada fase de cada teste em JSONL.

O junit só é escrito no fim da sessão; um job que estoura o limite de 6 h do GitHub não deixa junit. Este plugin
grava uma linha por fase (setup, call, teardown) assim que ela termina, com flush, para que o job cortado ainda
entregue os tempos até o corte. Ativação: `-p ci_tempos_plugin` com o diretório no PYTHONPATH e o destino em
`FV_CI_TEMPOS_JSONL`. Sem a variável, não faz nada.
"""

from __future__ import annotations

import json
import os

_ARQ = None


def pytest_configure(config):  # noqa: ARG001
    global _ARQ
    destino = os.environ.get("FV_CI_TEMPOS_JSONL")
    if destino:
        _ARQ = open(destino, "a", encoding="utf-8")  # noqa: SIM115


def pytest_runtest_logreport(report):
    if _ARQ is None:
        return
    linha = {"nodeid": report.nodeid, "fase": report.when, "segundos": round(report.duration, 3)}
    _ARQ.write(json.dumps(linha, ensure_ascii=False) + "\n")
    _ARQ.flush()


def pytest_unconfigure(config):  # noqa: ARG001
    global _ARQ
    if _ARQ is not None:
        _ARQ.close()
        _ARQ = None
