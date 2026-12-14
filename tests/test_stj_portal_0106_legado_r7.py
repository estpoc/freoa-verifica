"""0106, rodada 7: ordem direta dos recibos e dos vínculos, e mutações que deixariam `verified` passar.

Regressão: a ordem em que os recibos (por id) e os vínculos de cada recibo (por `decision_id`) são examinados é assertada
diretamente; os vetos provados não são perdidos por combinação de conjuntos nem por teste de subconjunto.
"""
from __future__ import annotations

import pytest

from tests import test_stj_portal_0106 as t
from tests.test_stj_portal_0106_legado_r3 import DECISAO, INDISPONIVEL, PROCESSO, _gravar, _simples
from tests.test_stj_portal_0106_legado_r4 import INCOMPLETA
from tests.test_stj_portal_0106_legado_r5 import VETADO, _gravar_resultado, _resultado
from tests.test_stj_portal_0106_legado_r6 import _nomeada


def test_completo_recibos_sao_examinados_em_ordem_de_id(tmp_path, monkeypatch):
    """Seis recibos permitidos, em ordem de lista embaralhada: a sequência de ids examinados é exatamente a ordenada."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        nomes = ["CAP-4", "CAP-1", "CAP-6", "CAP-3", "CAP-5", "CAP-2"]
        evs = [_nomeada(svc, n, vetada=False) for n in nomes]
        run = _gravar_resultado(svc, "completo", _resultado(evs, DECISAO))
        vistos = []
        real = svc._recibo_vetado
        svc._recibo_vetado = lambda cid: (vistos.append(cid), real(cid))[1]
        try:
            r = t._estado_publico(svc, run)
        finally:
            del svc._recibo_vetado
        assert r["estado"]["identity"]["status"] == "verified"
        assert vistos[:6] == sorted(nomes)


@pytest.mark.parametrize("reverso", ["ON", "OFF"])
def test_completo_vinculos_do_recibo_sao_examinados_em_ordem_de_decision_id(tmp_path, monkeypatch, reverso):
    """Recibo permitido da decisão mista (decisão com vínculo vetado) e um vínculo histórico extra, do MESMO recibo, com
    `decision_id` ilegível: o veto é provado antes do vínculo ilegível, nas duas ordens de leitura."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _veto, permitido, _ = t._misto(svc, "inteiro_teor")
        svc.conn.execute("INSERT INTO decision_document_historico(decision_id, capture_id) VALUES (CAST(x'ff' AS TEXT), ?)", (permitido,))
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar_resultado(svc, "completo", _resultado([t._evidencia(svc, permitido, url)], DECISAO))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


# ---- mutações que deixariam `verified` passar ----------------------------------------------------------------------------------
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_evidencia_completa_permitida_ao_lado_de_incompleta_vetada_nao_fica_verified(tmp_path, monkeypatch, codigo):
    """`evidencias_claro` só traz a tripla completa; o recibo da evidência incompleta vem de `result_json`: os dois conjuntos
    se unem (não se escolhe um)."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        run = _gravar_resultado(svc, "completo", _resultado([{"capture_id": veto, **INCOMPLETA}, _simples(svc, "permitida")], codigo))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


@pytest.mark.parametrize("dim,codigo", [("temporal", "VIGENTE_NA_DATA"), ("support", "SUPORTE_CONFERE"), ("text", "TRECHO_CONFERE")])
def test_dimensao_verified_sozinha_sem_compromisso_nao_fica_verified(tmp_path, monkeypatch, dim, codigo):
    """Só uma dimensão que não é a identidade `verified`, e sem compromisso nenhum: não há o que conferir."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        run = _gravar(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", []),
                      **{dim: ("verified", codigo, [{"capture_id": "CAP-SEM-TRIPLA", **INCOMPLETA}])})
        r = t._estado_publico(svc, run)
        assert r["estado"][dim] == {"status": "unknown", "reason_code": INDISPONIVEL}


def test_dois_compromissos_um_permitido_e_um_vetado_dao_o_veto_provado(tmp_path, monkeypatch):
    """Basta UM compromisso casar com recibo vetado: o veto é provado (não é "todos os compromissos")."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        permitido = _nomeada(svc, "CAP-P", vetada=False)
        vetado = _nomeada(svc, "CAP-V", vetada=True)
        run = _gravar(svc, "sem_conteudo", identity=("verified", "IDENTIDADE_CONFERE", [permitido]),
                      text=("verified", "TRECHO_CONFERE", [vetado]))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert "conferencia_veto" not in r
