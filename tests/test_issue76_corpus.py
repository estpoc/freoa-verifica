"""I1/I3: observar a resolução real, sem substituir resultado nem evidência."""

import inspect
from dataclasses import asdict
from copy import deepcopy

import pytest

from freoa_verifica.service import Verifica
from freoa_verifica.citation import extract, parse_one
from tests.corpus_verificar_texto import gerar, hash_corpus, semear


def test_hash_e_contagem():
    assert len(gerar()) == len(set(gerar())) == 4756
    assert hash_corpus() == "084292cf5c2f40d73d8ac41ddde97c89afd91103b1ef31c6b9c05431b8edc8ac"


@pytest.mark.parametrize("cenario", ["A", "B", "C"])
def test_invariantes(tmp_path, monkeypatch, proibir_rede, cenario):
    executar_invariantes(tmp_path, monkeypatch, proibir_rede, cenario, gerar()[:512])


@pytest.mark.repositorio
@pytest.mark.parametrize("cenario", ["A", "B", "C"])
def test_invariantes_integral(tmp_path, monkeypatch, proibir_rede, cenario):
    executar_invariantes(tmp_path, monkeypatch, proibir_rede, cenario, gerar())


def executar_invariantes(tmp_path, monkeypatch, proibir_rede, cenario, textos):
    monkeypatch.setenv("FV_OFFLINE", "1")
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    with Verifica(home=tmp_path) as svc:
        if cenario != "A":
            semear(svc)
        chamadas = []
        original = svc._resolve
        publico = svc._verificar_citacao_com_referencia
        lotes = []
        referencias = []

        def observar_citacao(*args, **kwargs):
            ref = kwargs['_cite']
            referencias.append(ref)
            isolada = parse_one(args[0])
            if kwargs['_path'] is not None:
                isolada = next((c for c in extract(args[0]) if c.path == kwargs['_path']), None)
            if isolada and isolada.work:
                assert isolada.work == ref.work, (texto, isolada, ref)
                assert isolada.path == ref.path or svc._requer_conferencia(ref), (texto, isolada, ref)
            inicio = len(chamadas)
            resultado = publico(*args, **kwargs)
            lotes.append(chamadas[inicio:])
            return resultado

        def espia(work, *args, **kwargs):
            frame = inspect.currentframe().f_back
            while frame is not None and "cite" not in frame.f_locals:
                frame = frame.f_back
            assert frame is not None, "resolução sem citação observável"
            cite = frame.f_locals["cite"]
            ref = referencias[-1]
            chamadas.append((asdict(work), cite.path, deepcopy(ref)))
            return original(work, *args, **kwargs)

        monkeypatch.setattr(svc, "_resolve", espia)
        monkeypatch.setattr(svc, "_verificar_citacao_com_referencia", observar_citacao)
        for texto in textos:
            chamadas.clear()
            lotes.clear()
            referencias.clear()
            esperadas = extract(texto)
            saida = svc.verificar_texto(texto, data="2026-12-01" if cenario == "C" else None)
            assert [(c['citacao'], c['span']) for c in saida['citacoes']] == [(c.raw, list(c.span)) for c in esperadas], (cenario, texto)
            relatadas = [c for c in saida["citacoes"] if c["parseada"]["work"]]
            assert len(lotes) == len(relatadas), (cenario, texto)
            for lote, c in zip(lotes, relatadas):
                if c['identity']['status'] == 'verified':
                    assert lote, ('verified sem resolução', cenario, texto)
                for work, path, ref in lote:
                    assert work == asdict(ref.work), (cenario, texto, work, ref)
                    if path != ref.path:
                        assert svc._requer_conferencia(ref), (cenario, texto, path, ref)
                        assert c['status'] == 'requer_conferencia'
                        assert all(c['verificacao'][dim]['status'] != 'verified' for dim in ('identity', 'text', 'temporal'))
            for c in saida["citacoes"]:
                if c["identity"]["status"] == "verified":
                    assert cenario != "A", (texto, c)
                    assert any(ev.get('capture_id') for ev in c['identity'].get('evidence', [])), ('verified sem captura', texto)
                    conferir_evidencia(svc, c['identity'], c['parseada']['work'])
        assert not proibir_rede


def conferir_evidencia(svc, identity, work):
    capturas = [ev for ev in identity.get('evidence', []) if ev.get('capture_id')]
    assert capturas, 'verified sem captura'
    for ev in capturas:
        svc._authenticate_capture(ev['capture_id'])
        row = svc.conn.execute(
            'SELECT w.authority,w.kind,w.number,w.year FROM work w '
            'JOIN parsed_document p ON p.work_id=w.id WHERE p.capture_id=?',
            (ev['capture_id'],),
        ).fetchone()
        assert row is not None
        assert dict(zip(('authority', 'kind', 'number', 'year'), row)) == work




@pytest.mark.parametrize('mutacao', ['citacoes_vazias', 'sem_resolucao', 'sem_captura'])
def test_mutacoes_sao_detectadas(tmp_path, monkeypatch, proibir_rede, mutacao):
    import tests.test_issue76_corpus as modulo
    texto = 'art. 1 da Lei 6.404/1976'
    monkeypatch.setattr(modulo, 'gerar', lambda: [texto])
    if mutacao == 'citacoes_vazias':
        monkeypatch.setattr(Verifica, 'verificar_texto', lambda *a, **kw: {'citacoes': []})
        motivo = None
    else:
        original = Verifica._verificar_citacao_com_referencia
        def adulterada(self, *a, **kw):
            if mutacao == 'sem_captura':
                out = original(self, *a, **kw)
                out['identity'] = {'status': 'verified', 'evidence': []}
                return out
            return {'identity': {'status': 'verified', 'evidence': [{'capture_id': 'forjada'}]}}
        monkeypatch.setattr(Verifica, '_verificar_citacao_com_referencia', adulterada)
        motivo = 'verified sem resolução' if mutacao == 'sem_resolucao' else 'verified sem captura'
    with pytest.raises(AssertionError, match=motivo):
        test_invariantes(tmp_path, monkeypatch, proibir_rede, 'B')
