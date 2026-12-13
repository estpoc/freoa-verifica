"""N9/N10: o comparador não compartilha leitura com o parser nem verifica."""

import ast
import sys
from pathlib import Path

import pytest


def test_imports_independentes():
    import freoa_verifica.concordancia as m

    path = Path(m.__file__)
    assert path.name == "concordancia.py"
    assert path.is_file(), "entrega ausente: concordancia.py"
    fonte = path.read_text(encoding="utf-8")
    assert fonte.strip(), "fonte vazia: concordancia.py"
    _conferir_independencia(fonte)


def _conferir_independencia(fonte):
    tree = ast.parse(fonte)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, "import relativo: level != 0"
            nomes = [node.module]
        elif isinstance(node, ast.Import):
            nomes = [alias.name for alias in node.names]
        else:
            continue
        for nome in nomes:
            assert nome in {"freoa_verifica.textcmp", "freoa_verifica.lexml_ids"} or (
                nome.split(".")[0] in sys.stdlib_module_names
            ), nome
    assert not any(isinstance(n, ast.Name) and n.id in {"open", "exec", "eval", "__import__"}
                   for n in ast.walk(tree)), "nome proibido"
    assert not any(isinstance(n, ast.Constant) and n.value == "verified" for n in ast.walk(tree)), "verified"


@pytest.mark.parametrize(("mutacao", "motivo"), [
    ("import requests", "requests"),
    ("from . import textcmp", "level != 0"),
    ("from freoa_verifica import parser", "freoa_verifica"),
    ("x = open", "nome proibido"),
    ('y = eval("1")', "nome proibido"),
    ('ESTADO = "verified"', "verified"),
    ("x = exec", "nome proibido"),
    ("x = __import__", "nome proibido"),
])
def test_mutantes_independencia(mutacao, motivo):
    import freoa_verifica.concordancia as m

    fonte = Path(m.__file__).read_text(encoding="utf-8")
    with pytest.raises(AssertionError, match=motivo):
        _conferir_independencia(fonte + "\n" + mutacao + "\n")
