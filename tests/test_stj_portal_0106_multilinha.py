"""0106 depois da decisão 0112: confirmação múltipla (`PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`) traz UMA evidência por
julgado na identidade. O produtor real (conector STJ sobre índice sintético, sem rede) alimenta os testes.

Regressão: a conferência do veto não recusa a confirmação múltipla legítima e recusa a que tem recibo vetado ou irrecuperável.
"""
from __future__ import annotations

import copy

import pytest

from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t
from tests.test_unicidade_do_julgado import MAIS_DE_UM, _item_stj, _stj_com

INDISPONIVEL = "CONFERENCIA_DO_VETO_INDISPONIVEL"
VETADO = "OBTENCAO_EM_CAMINHO_VETADO"
CITACAO = "REsp 1234567/SP, do STJ"
ITENS = [_item_stj("dup-1", "REsp", "1234567", 1), _item_stj("dup-2", "REsp", "1234567", 1)]


def _confirmacao_multipla(tmp_path, monkeypatch, politica):
    """Confirmação múltipla real (duas evidências), com marca independente no acervo. Devolve (svc, resposta)."""
    svc, _con = _stj_com(tmp_path, monkeypatch, politica, ITENS, ["dup-1", "dup-2"])
    cid = t.repo.save_capture(svc.conn, t._resposta("https://exemplo.invalid/api/x", "https://exemplo.invalid/api/x", b"v"),
                              "stj", home=svc.home)
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    r = svc.verificar_citacao(CITACAO)
    ident = r["identity"]
    assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
    assert len(ident["evidence"]) == 2  # uma evidência por julgado
    return svc, r


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_confirmacao_multipla_real_com_marca_no_acervo_segue_verified(tmp_path, monkeypatch, politica, proibir_rede):
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        lido = t._estado_publico(svc, r["run_id"])
        assert lido["estado"]["identity"] == {"status": "verified", "reason_code": MAIS_DE_UM}
        assert "invalidado_por" not in lido and "conferencia_veto" not in lido
        assert proibir_rede == []


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("vetado", [0, 1])
def test_confirmacao_multipla_com_um_recibo_depois_vetado_nao_fica_verified(tmp_path, monkeypatch, politica, vetado, proibir_rede):
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        cid = r["identity"]["evidence"][vetado]["capture_id"]
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        lido = t._estado_publico(svc, r["run_id"])
        assert lido["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert lido["invalidado_por"] == "0106"


def test_confirmacao_multipla_com_um_julgado_ja_vetado_antes_da_verificacao_nunca_afirma_o_vetado(tmp_path, monkeypatch, proibir_rede):
    """Com o acervo apenas (sem recoleta), julgado com vínculo vetado é AUSENTE (0106): a verificação nova nunca traz o
    recibo vetado, qualquer que seja o desfecho para o julgado restante."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    svc, _con = _stj_com(tmp_path, monkeypatch, "completo", ITENS, ["dup-1", "dup-2"])
    with svc:
        cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                               "WHERE d.official_id='dup-2'").fetchone()[0]
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert cid not in [e.get("capture_id") for e in ident.get("evidence") or []]
        assert "local://stj/dup-2" not in str(ident.get("evidence"))


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("posicao", [0, 1])
def test_confirmacao_multipla_com_evidencia_irrecuperavel_fica_indisponivel(tmp_path, monkeypatch, politica, posicao, proibir_rede):
    """A mesma resposta real, com UMA das evidências trocada por recibo inexistente: recusa (não é `verified`)."""
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        forjado = copy.deepcopy({k: v for k, v in r.items() if k != "run_id"})
        forjado["identity"]["evidence"][posicao] = {"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64,
                                                    "url": "https://exemplo.invalid/x"}
        token = politica_atual.set(politica)
        try:
            run = persistir_resultado(svc.conn, CITACAO, None, None, "literal", forjado)
        finally:
            politica_atual.reset(token)
        lido = t._estado_publico(svc, run)
        assert lido["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
