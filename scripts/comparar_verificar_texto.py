"""Diferencial offline, em processos isolados, do corpus fixo da issue 76."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from contextlib import contextmanager
import shutil
import uuid


@contextmanager
def home_temporario(parent):
    path = parent / ('home-' + uuid.uuid4().hex)
    path.mkdir()
    try:
        yield str(path)
    finally:
        shutil.rmtree(path)


def corpus():
    path = Path(__file__).resolve().parents[1] / 'tests/corpus_verificar_texto.py'
    spec = importlib.util.spec_from_file_location('corpus76', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def worker(arvore, saida, limite):
    sys.path.insert(0, str(arvore.resolve()))
    import socket
    from freoa_verifica.service import Verifica
    import freoa_verifica.service as service
    if not Path(service.__file__).resolve().is_relative_to(arvore.resolve()):
        raise RuntimeError('serviço importado fora da árvore solicitada')
    def negar(*a, **kw):
        raise AssertionError('rede proibida no diferencial')
    socket.socket.connect = negar
    socket.socket.connect_ex = negar
    socket.create_connection = negar
    socket.getaddrinfo = negar
    mod = corpus()
    textos = mod.gerar()
    if limite:
        textos = textos[:limite]
    with saida.open('w', encoding='utf-8', newline='\n') as stream:
        for cenario in ('A', 'B', 'C'):
            with home_temporario(saida.parent) as home:
                os.environ.update(FV_OFFLINE='1', FV_HOME=home)
                with Verifica(home=home) as svc:
                    if cenario != 'A':
                        mod.semear(svc)
                    ids = {r[0]: r[1] for r in svc.conn.execute('select id,sha256 from capture')}
                    ids.update({r[0]: ':'.join(map(str, r[1:])) for r in svc.conn.execute('select id,authority,kind,number,year from work')})
                    def normalizar(obj):
                        if isinstance(obj, dict):
                            return {k: normalizar(v) for k, v in obj.items()
                                    if k not in {'run_id', 'created_at', 'checked_at', 'criado_em'}}
                        if isinstance(obj, list):
                            return [normalizar(v) for v in obj]
                        return ids.get(obj, obj) if isinstance(obj, str) else obj
                    for i, texto in enumerate(textos):
                        out = svc.verificar_texto(texto, data='2026-12-01' if cenario == 'C' else None)
                        stream.write(json.dumps({'cenario': cenario, 'indice': i, 'texto': texto,
                                                 'resultado': normalizar(out)}, ensure_ascii=False, sort_keys=True) + '\n')


def _somente_flags(antes, depois, chave=None):
    """M: nenhuma folha muda além da substituição exata das marcas."""
    if antes == depois:
        return True
    if chave == 'flags' and isinstance(antes, list) and isinstance(depois, list):
        return ('so_sem_ano' in antes and 'residuo_de_dispositivo' not in antes
                and depois == ['residuo_de_dispositivo' if f == 'so_sem_ano' else f for f in antes])
    if isinstance(antes, dict) and isinstance(depois, dict) and antes.keys() == depois.keys():
        return all(_somente_flags(antes[k], depois[k], k) for k in antes)
    if isinstance(antes, list) and isinstance(depois, list) and len(antes) == len(depois):
        return all(_somente_flags(a, b) for a, b in zip(antes, depois))
    return False


def _confirmacoes(obj):
    if isinstance(obj, dict):
        return int(obj.get('status') in {'verified', 'encontrada'}) + sum(_confirmacoes(v) for v in obj.values())
    if isinstance(obj, list):
        return sum(_confirmacoes(v) for v in obj)
    return 0


def _tem_flag(obj, flag):
    if isinstance(obj, dict):
        return flag in (obj.get('flags') or []) or any(_tem_flag(v, flag) for v in obj.values())
    if isinstance(obj, list):
        return any(_tem_flag(v, flag) for v in obj)
    return False


def classificar(divergencia, esperados):
    """Classes fechadas t76fimf; qualquer desvio permanece visível e bloqueia."""
    import re
    a, b = divergencia['base'], divergencia['cabeca']
    if not isinstance(a, dict) or not isinstance(b, dict):
        return 'nao_classificada'
    if any(a.get(k) != b.get(k) for k in ('cenario', 'indice', 'texto')):
        return 'nao_classificada'
    if esperados.get(a.get('indice')) != a.get('texto'):
        return 'nao_classificada'
    x, y = a.get('resultado', {}), b.get('resultado', {})
    if {k: v for k, v in x.items() if k != 'citacoes'} != {k: v for k, v in y.items() if k != 'citacoes'}:
        return 'nao_classificada'
    ca, cb = x.get('citacoes', []), y.get('citacoes', [])
    if len(ca) != 1 or len(cb) != 1 or _confirmacoes(x) != _confirmacoes(y):
        return 'nao_classificada'
    antiga, nova = ca[0], cb[0]
    raw = nova.get('citacao', '')
    m = re.fullmatch(r'([ae]) do art[.] (\d+) da RCVM 160', raw)
    if not m or raw != a['texto'] or antiga.get('citacao') != raw:
        return 'nao_classificada'
    path = f'art{m[2]}.ali-{m[1]}'
    if antiga.get('caminho') != path or nova.get('caminho') != path:
        return 'nao_classificada'
    parseada = nova.get('parseada') or {}
    work = parseada.get('work') or {}
    if work != {'authority': 'cvm', 'kind': 'resolucao', 'number': '160', 'year': 0}:
        return 'nao_classificada'
    flags = parseada.get('flags', [])
    ident = nova.get('identity') or {}
    verif = nova.get('verificacao') or {}
    if ('residuo_de_dispositivo' not in flags or 'so_sem_ano' in flags
            or _tem_flag(nova, 'so_sem_ano')
            or nova.get('status') != 'requer_conferencia'
            or ident.get('status') != 'unknown' or ident.get('reason_code') != 'ASSOCIACAO_REQUER_CONFERENCIA'
            or verif.get('identity') != ident
            or _confirmacoes(nova)
            or any(not isinstance(verif.get(dim), dict) or not verif[dim].get('status')
                   or verif[dim]['status'] == 'verified' for dim in ('identity', 'text', 'temporal'))):
        return 'nao_classificada'
    if a['cenario'] == 'A' and _somente_flags(a, b):
        return 'M'
    antiga_ident = antiga.get('identity') or {}
    if (a['cenario'] in {'B', 'C'} and antiga.get('status') == 'inexistente'
            and antiga_ident.get('status') == 'not_found'
            and antiga_ident.get('reason_code') == 'DISPOSITIVO_INEXISTENTE'):
        return 'N'
    return 'nao_classificada'


def admitir(divergencias):
    import re
    esperados = {i: t for i, t in enumerate(corpus().gerar())
                 if re.fullmatch(r'[ae] do art[.] \d+ da RCVM 160', t)}
    contagens = {}
    indices = {c: [] for c in ('A', 'B', 'C')}
    for d in divergencias:
        classe = d['classe'] = classificar(d, esperados)
        cenario = (d.get('cabeca') or d.get('base') or {}).get('cenario', 'ausente')
        grupo = contagens.setdefault(cenario, {})
        grupo[classe] = grupo.get(classe, 0) + 1
        if cenario in indices:
            indices[cenario].append((d.get('cabeca') or {}).get('indice'))
    exatas = contagens == {'A': {'M': 96}, 'B': {'N': 96}, 'C': {'N': 96}}
    mesmos = all(len(ids) == 96 and set(ids) == set(esperados) for ids in indices.values())
    return (3 if exatas and mesmos else 1), contagens


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path)
    parser.add_argument('--cabeca', type=Path)
    parser.add_argument('--saida', type=Path, required=True)
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--limite', type=int, default=0, help='Somente controle do script; 0 executa corpus integral')
    parser.add_argument('--admitidas', action='store_true', help='Classifica as 288 divergências autorizadas por t76fimf; exit 3')
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.saida, args.limite)
        return 0
    if args.base is None or args.cabeca is None:
        parser.error('--base e --cabeca são obrigatórios')
    args.saida.mkdir(parents=True, exist_ok=True)
    for nome, arvore in (('base', args.base), ('cabeca', args.cabeca)):
        subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--worker', str(arvore.resolve()),  # noqa: S603 -- interpretador atual, argv sem shell
                        '--saida', str((args.saida / (nome + '.jsonl')).resolve()), '--limite', str(args.limite)],
                       cwd=arvore, check=True, env={**os.environ, 'FV_OFFLINE': '1'})
    from itertools import zip_longest
    divergencias = []
    with (args.saida / 'base.jsonl').open(encoding='utf-8') as a, (args.saida / 'cabeca.jsonl').open(encoding='utf-8') as b:
        for i, (antes, depois) in enumerate(zip_longest(a, b)):
            if antes != depois:
                divergencias.append({'linha': i + 1, 'base': json.loads(antes) if antes else None,
                                     'cabeca': json.loads(depois) if depois else None})
    resultado = {'hash_corpus': corpus().hash_corpus(), 'textos_por_cenario': args.limite or len(corpus().gerar()),
                 'divergencias': divergencias}
    codigo = int(bool(divergencias))
    if args.admitidas and divergencias:
        codigo, resultado['contagens'] = admitir(divergencias)
    (args.saida / 'resultado.json').write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: len(v) if k == 'divergencias' else v for k, v in resultado.items()}))
    return codigo


if __name__ == '__main__':
    raise SystemExit(main())
