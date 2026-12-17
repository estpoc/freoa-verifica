"""Numeração das decisões da 1.4.0 (NUMERACAO-1.4.0.md): padrão do nome, faixa sem repetição, caminhos citados existentes."""

import re
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DECISOES = RAIZ / "docs" / "decisoes"

# Fora do padrão `NNNN-` na main, listados nominalmente.
FORA_DO_PADRAO = {"NUMERACAO-1.4.0.md"}


def test_todo_arquivo_comeca_por_quatro_digitos_e_hifen():
    ruins = [p.name for p in DECISOES.iterdir() if p.name not in FORA_DO_PADRAO and not re.match(r"\d{4}-", p.name)]
    assert ruins == []


def test_numeros_da_faixa_0113_a_0151_nao_se_repetem():
    nums = Counter(p.name[:4] for p in DECISOES.glob("[0-9][0-9][0-9][0-9]-*") if 113 <= int(p.name[:4]) <= 151)
    assert [n for n, c in nums.items() if c > 1] == []


def test_caminhos_de_decisao_citados_existem():
    padrao = re.compile(r"docs/decisoes/(\d{4}-[A-Za-z0-9_.\-]*\.md)")
    ausentes = []
    arquivos = [RAIZ / "CONTRIBUTING.md"]
    for pasta in ("freoa_verifica", "tests", "docs"):
        arquivos += [p for p in (RAIZ / pasta).rglob("*") if p.is_file() and p.suffix in {".py", ".md", ".txt", ".json"}]
    for arq in arquivos:
        try:
            texto = arq.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for nome in padrao.findall(texto):
            if not (DECISOES / nome).exists():
                ausentes.append(f"{arq.relative_to(RAIZ).as_posix()}: {nome}")
    assert ausentes == []
