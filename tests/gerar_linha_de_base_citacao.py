"""Gera a fixture sintética 0102 a partir do citation.py de origin/main (offline)."""

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import types

from tests.test_citacao_cobertura_total import (
    BAD, CONTROLS, DELIMITADOS, ENTRADA_INTEIRA, GENERATED, OBRAS,
    PROSA_LEGITIMA, ROTULOS_COM_LETRA, VIZINHANCA, corpus_r15, signature,
)


def gerar(ref='origin/main'):
    root = Path(__file__).resolve().parents[1]
    source = subprocess.check_output(['git', 'show', f'{ref}:freoa_verifica/citation.py'], cwd=root)
    module = types.ModuleType('_citation_baseline_0102')
    sys.modules[module.__name__] = module
    # Código versionado de origin/main, nunca entrada ou documento do usuário.
    exec(compile(source, f'{ref}:freoa_verifica/citation.py', 'exec'), module.__dict__)  # noqa: S102
    texts = {s.text for s in GENERATED} | {s for s, _ in CONTROLS}
    texts.update(DELIMITADOS)
    texts.update(PROSA_LEGITIMA + OBRAS + VIZINHANCA + ENTRADA_INTEIRA)
    texts.update(corpus_r15())
    texts.add('art. 4º-A da Lei 6.404/1976')
    texts.update(s for s, _ in ROTULOS_COM_LETRA)
    texts.update(f'{d} da {work}' for d in BAD for work in ('Lei 6.404/1976', 'Constituição Federal'))
    texts.add('art. 100-A e 101 da Lei 6.404/1976')
    # Literais existentes, inclusive tabelas de parametrize: não executa testes nem importa consumidores.
    for file in sorted((root / 'tests').rglob('test_*.py')):
        if file.name == 'test_citacao_cobertura_total.py':
            continue
        for node in ast.walk(ast.parse(file.read_text(encoding='utf-8-sig'))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if len(value) <= 500 and re.search(
                    r'\b(?:Lei|arts?\.|artigo|CF|Constituição|CPC|LSA|Resolução|ADCT|Anexo|Código)(?!\w)', value, re.I,
                ):
                    texts.add(value)
    # Corpora externos parametrizados pelos testes de extração/prosa (r12-r20).
    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {'text', 'texto', 'citacao', 'entrada'} and isinstance(item, str):
                    texts.add(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    for file in sorted((root / 'tests/fixtures').glob('prosa_*.json*')):
        content = file.read_text(encoding='utf-8')
        collect([json.loads(line) for line in content.splitlines()] if file.suffix == '.jsonl' else json.loads(content))
    rows = []
    for text in sorted(texts):
        one = module.parse_one(text)
        rows.append({'text': text, 'parse_one': [signature(one)] if one else [],
                     'extract': [signature(c) for c in module.extract(text)],
                     'extract_flags': [c.flags for c in module.extract(text)]})
    data = {'base': subprocess.check_output(['git', 'rev-parse', ref], cwd=root).decode().strip(),
            'citation_sha256': hashlib.sha256(source).hexdigest(), 'rows': rows}
    payload = (json.dumps(data, ensure_ascii=False, indent=1) + '\n').encode('utf-8')
    file = root / 'tests/fixtures/citacao_0102_baseline.json'
    file.write_bytes(payload)
    manifest = root / 'tests/fixtures/FIXTURES.json'
    entries = json.loads(manifest.read_text(encoding='utf-8'))
    entries['citacao_0102_baseline'] = {
        'file': file.name, 'categoria': 'sintetica', 'bytes': len(payload),
        'sha256': hashlib.sha256(payload).hexdigest(),
        'gerador': 'tests/gerar_linha_de_base_citacao.py:gerar',
        'proposito': '0102 T4: monotonicidade de confiança, obra e caminho contra origin/main',
    }
    manifest.write_text(json.dumps(entries, ensure_ascii=False, sort_keys=True, indent=1) + '\n', encoding='utf-8', newline='\n')
    print(f'{len(rows)} entradas; base {data["base"]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='origin/main', help='origin/main ou seu SHA na criação do worktree')
    gerar(parser.parse_args().base)
