"""0106: registro legado em `sem_conteudo` nunca sustenta `verified` quando a conferência não prova que o recibo não é vetado.

Regressão: ausência de correspondência com os recibos vetados (URL final divergente, chave divergente) e compromisso de
outra dimensão não são prova de ausência de veto. Também fixa que o registro legítimo, com compromisso que casa com um
recibo conferido como não vetado, segue `verified` nas duas políticas.
"""
from __future__ import annotations

import pytest

from freoa_verifica import registro as reg
from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t

INDISPONIVEL = "CONFERENCIA_DO_VETO_INDISPONIVEL"


def _gravar(svc, politica, identity_ev, text_ev=None, text_status="verified", identity_codigo="DECISAO_CONFIRMADA_NA_CAPTURA"):
    """Grava, como a versão anterior gravava, um registro com a evidência de cada dimensão dada."""
    resultado = {
        "identity": {"status": "verified", "reason_code": identity_codigo, "evidence": identity_ev},
        "text": {"status": text_status, "reason_code": "TRECHO_CONFERE" if text_status == "verified" else "SEM_TRECHO",
                 "evidence": text_ev or []},
        "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO", "evidence": []},
        "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []},
    }
    token = politica_atual.set(politica)
    try:
        return persistir_resultado(svc.conn, t.CITACAO, None, None, "literal", resultado)
    finally:
        politica_atual.reset(token)


def _captura_simples(svc, nome):
    corpo = nome.encode()
    url = f"https://exemplo.invalid/{nome}"
    cid = t.repo.save_capture(svc.conn, t._resposta(url, url, corpo), "stj", home=svc.home)
    return cid, url


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("caso", ["url_legada_divergente", "compromisso_outra_dimensao", "chave_legada_divergente"])
def test_legado_deve_recusar(tmp_path, monkeypatch, via, caso):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        if caso == "chave_legada_divergente":
            real = reg.hmac_com_chave
            monkeypatch.setattr(reg, "hmac_com_chave",
                                lambda chave, campo, valor: real(b"\x09" * 32 if campo == "evidencia" else chave, campo, valor))
            veto, permitido, run = t._misto(svc, "inteiro_teor")
            monkeypatch.setattr(reg, "hmac_com_chave", real)
        else:
            veto, permitido, _ = t._misto(svc, "inteiro_teor")
            if caso == "url_legada_divergente":
                run = t._gravar_registro(svc, "sem_conteudo", [t._evidencia(svc, veto, "https://exemplo.invalid/final-legado")])
            else:
                run = _gravar(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}],
                              [t._evidencia(svc, permitido, "https://exemplo.invalid/outra")])
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_dimensao_verified_sem_compromisso_nenhum_recusa(tmp_path, monkeypatch, via):
    """Nenhum compromisso no registro e uma dimensão `verified`: a conferência não tem o que provar."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "inteiro_teor")
        run = _gravar(svc, "sem_conteudo", [], [{"capture_id": "CAP-SEM-TRIPLA", "sha256": "", "url": ""}],
                      identity_codigo="IDENTIDADE_CONFERE")
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["estado"]["text"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert out["invalidado_por"] == "0106" and out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("compartilhado", [False, True])
def test_legado_legitimo_com_compromisso_por_dimensao_segue_verified(tmp_path, monkeypatch, politica, compartilhado):
    """Há marca no acervo, mas cada compromisso casa com um recibo não vetado (URL final numa dimensão, URL pedida na outra,
    ou o mesmo recibo nas duas) e a identidade não é confirmação de decisão: nada é recusado."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        a, final = t._captura_com_redirecionamento(svc, "ident")
        ev_a = t._evidencia(svc, a, final)
        if compartilhado:
            ev_b = t._evidencia(svc, a, final)
        else:
            b, url_b = _captura_simples(svc, "texto")
            ev_b = t._evidencia(svc, b, url_b)
        r = t._estado_publico(svc, _gravar(svc, politica, [ev_a], [ev_b], identity_codigo="IDENTIDADE_CONFERE"))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": "IDENTIDADE_CONFERE"}
        assert r["estado"]["text"] == {"status": "verified", "reason_code": "TRECHO_CONFERE"}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_identidade_sem_compromisso_proprio_e_outra_dimensao_com_recibo_de_outra_origem_recusa(tmp_path, monkeypatch, via):
    """Resíduo: a identidade perdeu o compromisso (tripla incompleta de recibo vetado) e outra dimensão tem compromisso
    completo que casa com recibo não vetado. Formato misto que o fluxo ordinário não produz: não se prova de qual recibo veio
    a identidade."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        b, url_b = _captura_simples(svc, "texto")
        run = _gravar(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}], [t._evidencia(svc, b, url_b)])
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_identidade_sem_compromisso_proprio_e_outra_dimensao_com_recibo_da_mesma_decisao_recusa(tmp_path, monkeypatch, via):
    """Resíduo, variante em que o compromisso da outra dimensão casa de fato (URL real) com o recibo permitido da MESMA
    decisão mista: o recibo é candidato e o registro nunca fica `verified`."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}], [t._evidencia(svc, permitido, url)])
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["invalidado_por"] == "0106"
        for d in ("identity", "text", "temporal", "support"):
            assert out["estado"][d]["status"] != "verified"


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_acervo_sem_marca_nao_recusa_registro_legado(tmp_path, monkeypatch, politica):
    """Sem nenhum recibo marcado no acervo a conferência não tem o que provar: o registro segue como estava."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        a, url = _captura_simples(svc, "ident")
        r = t._estado_publico(svc, _gravar(svc, politica, [{**t._evidencia(svc, a, url + "/divergente")}]))
        assert r["estado"]["identity"]["status"] == "verified" and "invalidado_por" not in r
