"""Exemplo reduzido de I1: a reextração isolada perde a restrição contextual."""

import inspect
import ast
from dataclasses import replace
from pathlib import Path

import pytest

import freoa_verifica.service as service
from freoa_verifica.citation import extract
from tests.test_issue76_corpus import semear


@pytest.fixture
def svc(tmp_path, monkeypatch, proibir_rede):
    monkeypatch.setenv('FV_OFFLINE', '1')
    monkeypatch.setenv('FV_HOME', str(tmp_path))
    with Verifica(home=tmp_path) as instancia:
        semear(instancia)
        yield instancia
    assert not proibir_rede


@pytest.mark.parametrize('campo', ['work', 'path'])
def test_forjada_antes_da_resolucao(svc, monkeypatch, campo):
    ref = extract('art. 4 da Lei 8.069/1990')[0]
    ref = replace(ref, **{campo: WorkKey('cvm', 'resolucao', '160', 2022) if campo == 'work' else None})
    antes = svc.conn.execute('select count(*) from run').fetchone()[0]
    def proibida(*a, **kw):
        pytest.fail('referência forjada chegou à resolução')
    monkeypatch.setattr(svc, '_resolve', proibida)
    with pytest.raises(ValueError) as exc:
        svc._verificar_citacao_com_referencia(ref.raw, _path=ref.path, _cite=ref)
    assert type(exc.value).__name__ == '_ReferenciaDivergente'
    assert svc.conn.execute('select count(*) from run').fetchone()[0] == antes


TEXTO = 'art. 1 da Lei 6.404/1976; art. 4 da Lei 8.069/1990; art. 3 da Resolução CVM 160/2022'


@pytest.mark.parametrize('prefixo', ['e do art.3', 'E DO ART. 3', 'a do art. 3', 'e do artigo 3', 'e do art 3'])
def test_letra_preposta_marcada_em_todas_as_grafias(prefixo):
    ref = extract(prefixo + ' da RCVM 160')[0]
    assert ref.path in {'art3.ali-e', 'art3.ali-a'}
    assert 'residuo_de_dispositivo' in ref.flags


def test_marca_nova_preserva_restricoes_preexistentes():
    ref = extract('e do art. 18 da Resolução CVM 160/2022')[0]
    assert {'citacao_composta', 'residuo_de_dispositivo'} <= set(ref.flags)


def plantar(monkeypatch):
    original = service.extract
    def adulterar(texto, *a, **kw):
        refs = original(texto, *a, **kw)
        if texto == TEXTO:
            assert len(refs) == 3
            refs[1] = replace(refs[1], work=WorkKey('federal', 'lei', '6404', 1976))
        return refs
    monkeypatch.setattr(service, 'extract', adulterar)


def normalizar(obj):
    if isinstance(obj, dict):
        return {k: normalizar(v) for k, v in obj.items() if k not in {'run_id', 'created_at', 'checked_at'}}
    if isinstance(obj, list):
        return [normalizar(v) for v in obj]
    return obj


def conferir_isolamento(svc, original, out):
    assert out['total'] == out['total_processado'] == 3
    for i in (0, 2):
        assert normalizar(out['citacoes'][i]) == normalizar(original['citacoes'][i])
    c = out['citacoes'][1]
    assert c['status'] == 'indisponivel'
    assert c['identity'] == {'status': 'unknown', 'reason_code': 'REFERENCIA_DIVERGENTE', 'evidence': []}
    assert c['evidencia'] is None
    assert 'capture_id' not in str(c), 'PARADA FABLE: _finalizar acrescentou captura'
    assert c['verificacao']['temporal']['status'] == 'not_assessed', 'PARADA FABLE: temporal definitivo'
    assert c['verificacao']['temporal']['reason_code'] == 'REFERENCIA_DIVERGENTE'
    registro = svc.obter_registro(c['verificacao']['run_id'])
    assert registro['status'] == 'encontrada'
    assert registro['integridade']['confere'] is True
    assert registro['estado']['identity'] == {'status': 'unknown', 'reason_code': 'REFERENCIA_DIVERGENTE'}
    assert service._REFERENCIA_DE_TEXTO.get() is None


def test_isola_divergencia_python(svc, monkeypatch):
    original = svc.verificar_texto(TEXTO)
    plantar(monkeypatch)
    conferir_isolamento(svc, original, svc.verificar_texto(TEXTO))
    svc.verificar_citacao('art. 4 da Lei 8.069/1990')
    assert service._REFERENCIA_DE_TEXTO.get() is None


def test_valueerror_outra_origem(svc, monkeypatch):
    def falha(*a, **kw):
        raise ValueError('outra origem')
    monkeypatch.setattr(svc, '_verificar_citacao', falha)
    with pytest.raises(ValueError, match='outra origem'):
        svc.verificar_texto(TEXTO)
    assert service._REFERENCIA_DE_TEXTO.get() is None


def test_guarda_raw_permanece_valueerror(svc):
    ref = extract('art. 4 da Lei 8.069/1990')[0]
    with pytest.raises(ValueError) as exc:
        svc._verificar_citacao_com_referencia('outro raw', _cite=ref, _path=ref.path)
    assert type(exc.value) is ValueError


def test_obra_trocada_eca_rcvm_sem_registro(svc):
    ref = extract('art. 3 da Resolução CVM 160/2022')[0]
    antes = svc.conn.execute('select count(*) from run').fetchone()[0]
    with pytest.raises(ValueError):
        svc._verificar_citacao_com_referencia('art. 4 da Lei 8.069/1990', _cite=ref, _path=ref.path)
    assert svc.conn.execute('select count(*) from run').fetchone()[0] == antes


def test_ast_excecao_exclusiva():
    tree = ast.parse(Path(service.__file__).read_text(encoding='utf-8'))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'verificar_texto')
    guarded = next(n for n in ast.walk(fn) if isinstance(n, ast.Try) and n.finalbody)
    handlers = guarded.handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0].type, ast.Name) and handlers[0].type.id == '_ReferenciaDivergente'
    raises = [n for n in ast.walk(tree) if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)
              and isinstance(n.exc.func, ast.Name) and n.exc.func.id == '_ReferenciaDivergente']
    assert len(raises) == 1


def test_isolamento_e_injecao_rest(svc, monkeypatch):
    from fastapi.testclient import TestClient
    from freoa_verifica.rest import create_app
    monkeypatch.delenv('FV_API_TOKEN', raising=False)
    app = create_app(home=str(svc.home), token=None)
    try:
        with TestClient(app, client=('127.0.0.1', 50000), base_url='http://127.0.0.1',
                        raise_server_exceptions=False) as client:
            for route, body in (('/v1/verificacoes', {'citacao': TEXTO}),
                                ('/v1/verificacoes/texto', {'texto': TEXTO})):
                baseline = client.post(route, json=body)
                assert baseline.status_code == 200
                injected = client.post(route, json={**body, '_cite': {'work': 'outra'}, '_path': 'art3'})
                assert injected.status_code in {200, 422}
                if injected.status_code == 200:
                    assert normalizar(injected.json()) == normalizar(baseline.json())
                assert client.get(route, params={**body, '_cite': 'outra', '_path': 'art3'}).status_code == 405
            baseline = client.post('/v1/verificacoes/texto', json={'texto': TEXTO}).json()
            plantar(monkeypatch)
            out = client.post('/v1/verificacoes/texto', json={'texto': TEXTO})
            assert out.status_code == 200
            conferir_isolamento(svc, baseline, out.json())
            def falha(*a, **kw):
                raise ValueError('outra origem')
            monkeypatch.setattr(Verifica, '_verificar_citacao', falha)
            erro = client.post('/v1/verificacoes/texto', json={'texto': TEXTO})
            assert erro.status_code == 500
            assert 'erro_interno' in erro.text
    finally:
        app.state.verifica.close()


def test_isolamento_e_injecao_mcp(svc, monkeypatch):
    import asyncio
    from mcp import Client
    from freoa_verifica import mcp_server as ms
    from tests.test_mcp import _tool_payload
    monkeypatch.setitem(ms._servicos, str(svc.home), svc)
    mcp = ms.create_mcp(home=str(svc.home))
    async def executar():
        async with Client(mcp) as client:
            for tool, body in (('verificar_citacao', {'citacao': TEXTO}), ('verificar_texto', {'texto': TEXTO})):
                baseline = await client.call_tool(tool, body)
                assert not baseline.is_error
                injected = await client.call_tool(tool, {**body, '_cite': {'work': 'outra'}, '_path': 'art3'})
                if not injected.is_error:
                    assert normalizar(_tool_payload(injected)) == normalizar(_tool_payload(baseline))
            baseline = _tool_payload(await client.call_tool('verificar_texto', {'texto': TEXTO}))
            plantar(monkeypatch)
            out = await client.call_tool('verificar_texto', {'texto': TEXTO})
            assert not out.is_error
            conferir_isolamento(svc, baseline, _tool_payload(out))
    asyncio.run(executar())


@pytest.mark.parametrize('cenario', ['A', 'B', 'C'])
@pytest.mark.parametrize('texto', ['e do art. 3 da RCVM 160', 'e do art. 121 da Lei 6.404/1976'])
def test_conjuncao_sem_confirmacao_ou_negativa(tmp_path, monkeypatch, proibir_rede, cenario, texto):
    monkeypatch.setenv('FV_OFFLINE', '1')
    monkeypatch.setenv('FV_HOME', str(tmp_path))
    with Verifica(home=tmp_path) as instance:
        if cenario != 'A':
            semear(instance)
        for out in (instance.verificar_citacao(texto),
                    *[c['verificacao'] for c in instance.verificar_texto(texto, data='2026-12-01' if cenario == 'C' else None)['citacoes']]):
            assert out is not None
            assert out['identity']['status'] != 'verified'
            assert out['identity'].get('reason_code') not in {'DISPOSITIVO_INEXISTENTE', 'NEGATIVA_OFICIAL'}
    assert not proibir_rede


@pytest.mark.parametrize('ordem', [False, True])
def test_composta_sem_confirmacao_cruzada(svc, ordem):
    from tests.test_issue76_corpus import conferir_evidencia
    partes = ['art. 3 da Lei 8.069/1990', 'art. 3 da Resolução CVM 160/2022']
    texto = ' e '.join(partes[::-1] if ordem else partes)
    out = svc.verificar_texto(texto)
    assert len(out['citacoes']) == 2
    for c in out['citacoes']:
        if c['identity']['status'] == 'verified':
            conferir_evidencia(svc, c['identity'], c['parseada']['work'])
    unico = svc.verificar_citacao(texto)
    if unico['identity']['status'] == 'verified':
        conferir_evidencia(svc, unico['identity'], unico['citation']['work'])


@pytest.mark.repositorio
def test_diferencial_igual_e_mutante(tmp_path):
    import json
    import shutil
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    copia = tmp_path / 'arvore'
    copia.mkdir()
    shutil.copytree(root / 'freoa_verifica', copia / 'freoa_verifica', ignore=shutil.ignore_patterns('__pycache__'))
    (copia / 'tests').mkdir()
    for nome in ('__init__.py', 'fixture_util.py'):
        shutil.copyfile(root / 'tests' / nome, copia / 'tests' / nome)
    shutil.copytree(root / 'tests/fixtures', copia / 'tests/fixtures')
    def rodar(nome):
        saida = tmp_path / nome
        proc = subprocess.run([sys.executable, '-X', 'utf8', str(root / 'scripts/comparar_verificar_texto.py'),
                               '--base', str(root), '--cabeca', str(copia), '--saida', str(saida), '--limite', '2'],
                              capture_output=True, text=True, encoding='utf-8')
        resultado = json.loads((saida / 'resultado.json').read_text(encoding='utf-8'))
        return proc, resultado
    proc, resultado = rodar('iguais')
    assert proc.returncode == 0, proc.stderr
    assert resultado['divergencias'] == []
    path = copia / 'freoa_verifica/service.py'
    codigo = path.read_text(encoding='utf-8')
    codigo = codigo.replace('"texto_tamanho": len(texto)', '"texto_tamanho": len(texto) + 1')
    path.write_text(codigo, encoding='utf-8', newline='\n')
    proc, resultado = rodar('mutante')
    assert proc.returncode == 1, proc.stderr
    assert len(resultado['divergencias']) == 6
    assert all(d['cabeca']['resultado']['texto_tamanho'] == d['base']['resultado']['texto_tamanho'] + 1
               for d in resultado['divergencias'])

from freoa_verifica.aliases import WorkKey
from freoa_verifica.service import Verifica


def test_i1_contexto_cc_nao_resolve_caminho_ausente(tmp_path, monkeypatch, proibir_rede):
    monkeypatch.setenv("FV_OFFLINE", "1")
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    with Verifica(home=tmp_path) as svc:
        vistos = []
        original = svc._resolve

        def espia(work, *args, **kwargs):
            frame = inspect.currentframe().f_back
            while frame is not None and "cite" not in frame.f_locals:
                frame = frame.f_back
            assert frame is not None
            vistos.append((work, frame.f_locals["cite"].path))
            return original(work, *args, **kwargs)

        monkeypatch.setattr(svc, "_resolve", espia)
        out = svc.verificar_texto("art. 3 do CC e art. 3 da Resolução CVM 160/2022")
        cc = next(c for c in out["citacoes"] if c["parseada"]["work"]["number"] == "10406")
        assert cc["caminho"] is None
        assert cc["identity"]["status"] != "verified"
        resolucoes_cc = [path for work, path in vistos if work == WorkKey("federal", "lei", "10406", 2002)]
        assert resolucoes_cc
        assert cc["status"] == "requer_conferencia"
        assert all(cc["verificacao"][dim]["status"] != "verified" for dim in ("identity", "text", "temporal"))
        assert not proibir_rede


# Dados sintéticos: helpers C2 geram situação autenticada para testar isolamento.
def plantar_situacao(monkeypatch, texto, variante):
    from tests.test_c2_situacao import CMN
    original = service.extract
    def adulterar(valor, *a, **kw):
        refs = original(valor, *a, **kw)
        if valor == texto:
            i = 1 if len(refs) == 3 else 0
            ref = refs[i]
            flags = list(ref.flags)
            if variante == 'provavel':
                flags.append('citacao_composta')
            if variante == 'sem_ano':
                flags += ['sem_ano', 'so_sem_ano']
            if variante == 'preferir':
                flags.append('preferir_outro_referente')
            refs[i] = replace(ref, work=replace(CMN, year=0) if variante == 'sem_ano' else CMN,
                              confidence='provavel' if variante in {'provavel', 'sem_ano'} else ref.confidence,
                              flags=flags)
        return refs
    monkeypatch.setattr(service, 'extract', adulterar)


def conferir_sem_obra(svc, c, variante, leitura=False):
    import json
    v = c['verificacao']
    assert c['status'] == ('requer_conferencia' if variante in {'provavel', 'sem_ano'} else 'indisponivel')
    assert v['citation'] is None
    for dim, estado in [('identity', 'unknown'), ('text', 'not_assessed'), ('temporal', 'not_assessed')]:
        assert v[dim] == {'status': estado, 'reason_code': 'REFERENCIA_DIVERGENTE', 'evidence': []}
    assert c['evidencia'] is None
    assert 'capture_id' not in json.dumps(c)
    for campo in ('id_lexml', 'urn_lexml', 'resolucao_presumida', 'candidatos_dispositivo', 'concordancia'):
        assert campo not in v
    assert 'numero_unico_no_acervo' not in json.dumps(c)
    if variante != 'exata':
        assert v['conferencia']['confronto_proposto'] is None
        assert v['conferencia']['evidencia_disponivel'] is None
    else:
        assert 'conferencia' not in v
    if leitura:
        assert v['registro'] == {'gravado': False, 'motivo': 'somente_leitura'}
    else:
        registro = svc.obter_registro(v['run_id'])
        assert registro['status'] == 'encontrada'
        assert registro['integridade']['confere'] is True
        assert 'capture_id' not in json.dumps(registro)
        persistido = json.loads(svc.conn.execute('select result_json from run where id=?', (v['run_id'],)).fetchone()[0])
        assert 'capture_id' not in json.dumps(persistido)
        for dim in ('identity', 'text', 'temporal'):
            assert persistido[dim]['status'] == v[dim]['status']
            assert persistido[dim]['reason_code'] == 'REFERENCIA_DIVERGENTE'


@pytest.mark.parametrize('situacao', ['Revogado', 'Cancelado'])
@pytest.mark.parametrize('variante', ['exata', 'provavel'])
@pytest.mark.parametrize('data', [None, '2026-12-15', '2020-01-01'])
@pytest.mark.parametrize('adaptador', ['python', 'rest', 'mcp'])
def test_divergente_situacao_sem_obra(svc, monkeypatch, situacao, variante, data, adaptador):
    from tests.test_c2_situacao import _indexar_bcb, _bcb_body
    _indexar_bcb(svc, _bcb_body(**{situacao: True}))
    finalizar = Verifica._finalizar
    resolver = Verifica._resolve
    divergente = False
    def observar_finalizacao(self, out, *args, **kwargs):
        nonlocal divergente
        divergente = out['identity'].get('reason_code') == 'REFERENCIA_DIVERGENTE'
        try:
            return finalizar(self, out, *args, **kwargs)
        finally:
            divergente = False
    def observar_resolucao(self, *args, **kwargs):
        assert not divergente, 'resolução entre divergência e recibo'
        return resolver(self, *args, **kwargs)
    monkeypatch.setattr(Verifica, '_finalizar', observar_finalizacao)
    monkeypatch.setattr(Verifica, '_resolve', observar_resolucao)
    def verificar(chamar):
        original = chamar()
        plantar_situacao(monkeypatch, TEXTO, variante)
        out = chamar()
        assert out['total'] == out['total_processado'] == 3
        for i in (0, 2):
            assert normalizar(out['citacoes'][i]) == normalizar(original['citacoes'][i])
        conferir_sem_obra(svc, out['citacoes'][1], variante)
    if adaptador == 'python':
        verificar(lambda: svc.verificar_texto(TEXTO, data=data))
    elif adaptador == 'rest':
        from fastapi.testclient import TestClient
        from freoa_verifica.rest import create_app
        monkeypatch.delenv('FV_API_TOKEN', raising=False)
        app = create_app(home=str(svc.home), token=None)
        try:
            with TestClient(app, client=('127.0.0.1', 50000), base_url='http://127.0.0.1') as client:
                def chamar():
                    resposta = client.post('/v1/verificacoes/texto', json={'texto': TEXTO, 'data': data})
                    assert resposta.status_code == 200
                    return resposta.json()
                verificar(chamar)
        finally:
            app.state.verifica.close()
    else:
        import asyncio
        from mcp import Client
        from freoa_verifica import mcp_server as ms
        from tests.test_mcp import _tool_payload
        monkeypatch.setitem(ms._servicos, str(svc.home), svc)
        async def executar():
            async with Client(ms.create_mcp(home=str(svc.home))) as client:
                original = _tool_payload(await client.call_tool('verificar_texto', {'texto': TEXTO, 'data': data}))
                plantar_situacao(monkeypatch, TEXTO, variante)
                resposta = await client.call_tool('verificar_texto', {'texto': TEXTO, 'data': data})
                assert not resposta.is_error
                out = _tool_payload(resposta)
                assert out['total'] == out['total_processado'] == 3
                for i in (0, 2):
                    assert normalizar(out['citacoes'][i]) == normalizar(original['citacoes'][i])
                conferir_sem_obra(svc, out['citacoes'][1], variante)
        asyncio.run(executar())


@pytest.mark.parametrize('variante', ['exata', 'provavel', 'sem_ano', 'preferir'])
def test_divergente_nao_consulta_obra(svc, monkeypatch, variante):
    from tests.test_c2_situacao import _indexar_bcb, _bcb_body
    from freoa_verifica import situacao
    _indexar_bcb(svc, _bcb_body(Revogado=True))
    texto = 'Referência: art. 4 da Lei 8.069/1990.'
    plantar_situacao(monkeypatch, texto, variante)
    def proibida(*a, **kw):
        pytest.fail('consulta de obra após divergência')
    monkeypatch.setattr(svc, '_resolve', proibida)
    monkeypatch.setattr(svc._resolver, 'resolve', proibida)
    monkeypatch.setattr(situacao, 'carregar', proibida)
    monkeypatch.setattr(svc, '_promover_sem_ano', proibida)
    out = svc.verificar_texto(texto)
    conferir_sem_obra(svc, out['citacoes'][0], variante)


def test_divergente_somente_leitura(svc, monkeypatch):
    from tests.test_c2_situacao import _indexar_bcb, _bcb_body
    _indexar_bcb(svc, _bcb_body(Revogado=True))
    monkeypatch.setenv('FV_READ_ONLY', '1')
    plantar_situacao(monkeypatch, TEXTO, 'exata')
    with Verifica(home=svc.home) as leitura:
        conferir_sem_obra(leitura, leitura.verificar_texto(TEXTO)['citacoes'][1], 'exata', leitura=True)


def test_ast_divergente_sem_obra():
    tree = ast.parse(Path(service.__file__).read_text(encoding='utf-8'))
    handler = next(n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)
                   and isinstance(n.type, ast.Name) and n.type.id == '_ReferenciaDivergente')
    call = next(n for n in ast.walk(handler) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == '_finalizar')
    assert isinstance(call.args[1], ast.Constant) and call.args[1].value is None
    citation = next(v for k, v in zip(call.args[0].keys, call.args[0].values)
                    if isinstance(k, ast.Constant) and k.value == 'citation')
    assert isinstance(citation, ast.Constant) and citation.value is None


# Resultado sintético: M muda só flags; N retira negativa oficial.
def divergencias_sinteticas():
    from copy import deepcopy
    from tests.corpus_verificar_texto import gerar
    import re
    divergencias = []
    for cenario in ('A', 'B', 'C'):
        for i, texto in enumerate(gerar()):
            m = re.fullmatch(r'([ae]) do art[.] (\d+) da RCVM 160', texto)
            if not m:
                continue
            identity = {'status': 'unknown', 'reason_code': 'ASSOCIACAO_REQUER_CONFERENCIA', 'evidence': []}
            c = {'citacao': texto, 'caminho': f'art{m[2]}.ali-{m[1]}', 'status': 'requer_conferencia',
                 'parseada': {'work': {'authority': 'cvm', 'kind': 'resolucao', 'number': '160', 'year': 0},
                              'flags': ['sem_ano', 'residuo_de_dispositivo']},
                 'identity': identity, 'verificacao': {'identity': identity,
                     'text': {'status': 'not_assessed'}, 'temporal': {'status': 'not_assessed'}}}
            cabeca = {'cenario': cenario, 'indice': i, 'texto': texto,
                      'resultado': {'citacoes': [c], 'total': 1, 'total_processado': 1}}
            base = deepcopy(cabeca)
            b = base['resultado']['citacoes'][0]
            b['parseada']['flags'] = ['sem_ano', 'so_sem_ano']
            if cenario != 'A':
                b['status'] = 'inexistente'
                b['identity'].update(status='not_found', reason_code='DISPOSITIVO_INEXISTENTE')
            divergencias.append({'linha': len(divergencias) + 1, 'base': base, 'cabeca': cabeca})
    assert len(divergencias) == 288
    return divergencias


@pytest.mark.repositorio

@pytest.mark.parametrize('mutacao,esperado', [
    ('nenhuma', 3), ('menos', 1), ('mais', 1), ('invertida', 1), ('verified', 1),
    ('sem_opcao', 1), ('folha_M', 1), ('indice', 1), ('vizinha', 1), ('flags', 1),
    ('sem_verificacao', 1), ('identidade_interna', 1),
    ('flags_espelho_M', 1), ('flags_espelho_N', 1),
])
def test_comparador_admitidas(tmp_path, monkeypatch, mutacao, esperado, capsys):
    import json
    import sys
    from copy import deepcopy
    from scripts import comparar_verificar_texto as comparar
    diffs = divergencias_sinteticas()
    if mutacao == 'menos':
        diffs.pop()
    elif mutacao == 'mais':
        extra = deepcopy(diffs[0])
        extra['cabeca']['resultado']['total'] = 2
        diffs.append(extra)
    elif mutacao == 'invertida':
        diffs[-1]['base'], diffs[-1]['cabeca'] = diffs[-1]['cabeca'], diffs[-1]['base']
    elif mutacao == 'verified':
        diffs[-1]['cabeca']['resultado']['citacoes'][0]['verificacao']['text']['status'] = 'verified'
    elif mutacao == 'folha_M':
        diffs[0]['cabeca']['resultado']['total'] = 2
    elif mutacao == 'indice':
        diffs[0]['base']['indice'] = diffs[0]['cabeca']['indice'] = 0
    elif mutacao == 'vizinha':
        for lado in ('base', 'cabeca'):
            diffs[-1][lado]['resultado']['citacoes'].append(deepcopy(diffs[-1][lado]['resultado']['citacoes'][0]))
    elif mutacao == 'flags':
        diffs[0]['cabeca']['resultado']['citacoes'][0]['parseada']['flags'].append('outra')
    elif mutacao == 'sem_verificacao':
        del diffs[-1]['cabeca']['resultado']['citacoes'][0]['verificacao']
    elif mutacao == 'identidade_interna':
        diffs[-1]['cabeca']['resultado']['citacoes'][0]['verificacao']['identity'] = {
            'status': 'unknown', 'reason_code': 'OUTRA_RAZAO', 'evidence': []}
    elif mutacao.startswith('flags_espelho_'):
        alvo = diffs[0 if mutacao.endswith('M') else -1]
        for lado in ('base', 'cabeca'):
            alvo[lado]['resultado']['citacoes'][0]['verificacao']['conferencia'] = {
                'interpretacao_proposta': {'flags': ['sem_ano', 'so_sem_ano']}}
    def worker_falso(argv, **kw):
        destino = Path(argv[argv.index('--saida') + 1])
        lado = destino.stem
        destino.write_text(''.join(json.dumps(d[lado], sort_keys=True) + '\n' for d in diffs), encoding='utf-8')
    monkeypatch.setattr(comparar.subprocess, 'run', worker_falso)
    monkeypatch.setattr(sys, 'argv', ['comparador', '--base', str(tmp_path), '--cabeca', str(tmp_path),
                                    '--saida', str(tmp_path)] + ([] if mutacao == 'sem_opcao' else ['--admitidas']))
    assert comparar.main() == esperado
    resultado = json.loads((tmp_path / 'resultado.json').read_text(encoding='utf-8'))
    assert len(resultado['divergencias']) == len(diffs)
    if mutacao == 'nenhuma':
        assert resultado['contagens'] == {'A': {'M': 96}, 'B': {'N': 96}, 'C': {'N': 96}}
        assert 'contagens' in capsys.readouterr().out
    elif mutacao not in {'menos', 'sem_opcao'}:
        assert any(d['classe'] == 'nao_classificada' for d in resultado['divergencias'])
