"""N9/N10: o comparador não compartilha leitura com o parser nem verifica."""

import ast
import sys
from pathlib import Path


def test_imports_independentes():
    import freoa_verifica.concordancia as modulo

    path = Path(modulo.__file__)
    assert path.is_file(), "entrega ausente: concordancia.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0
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
                   for n in ast.walk(tree))
    assert not any(isinstance(n, ast.Constant) and n.value == "verified" for n in ast.walk(tree))
