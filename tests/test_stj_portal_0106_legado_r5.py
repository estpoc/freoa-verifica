"""0106, rodada 5: veto provado tem precedência, limites declarados por posição, codificação do banco e custo da varredura.

Regressão: a indisponibilidade acumulada em `completo` não sobrepõe o veto provado; falha ao ler a codificação do banco é
conferência indisponível, nunca exceção; a varredura usa a codificação do banco e não materializa o cursor.
"""
from __future__ import annotations

import sqlite3

import pytest

from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t
from tests.test_stj_portal_0106_legado_r3 import DECISAO, INDISPONIVEL, PROCESSO, _gravar, _NAO_AVALIADO, _simples
from tests.test_stj_portal_0106_legado_r4 import INCOMPLETA

VETADO = "OBTENCAO_EM_CAMINHO_VETADO"
INEXISTENTE = {"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}


def _gravar_resultado(svc, politica, resultado):
    token = politica_atual.set(politica)
    try:
        return persistir_resultado(svc.conn, t.CITACAO, None, None, "literal", resultado)
    finally:
        politica_atual.reset(token)


def _resultado(identity_ev, codigo=DECISAO, **extra):
    r = {d: {"status": "not_assessed", "reason_code": _NAO_AVALIADO[d], "evidence": []} for d in _NAO_AVALIADO}
    r["identity"] = {"status": "verified", "reason_code": codigo, "evidence": identity_ev}
    r.update(extra)
    return r


# ---- A6: o veto provado vence a indisponibilidade acumulada em `completo` --------------------------------------------------
@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem", ["vetada_primeiro", "vetada_depois"])
@pytest.mark.parametrize("outra", ["inexistente", "vazia"])
def test_completo_veto_provado_tem_precedencia_sobre_evidencia_sem_recibo(tmp_path, monkeypatch, via, codigo, ordem, outra):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (veto,)).fetchone()[0]
        evs = [t._evidencia(svc, veto, url), INEXISTENTE if outra == "inexistente" else {}]
        run = _gravar_resultado(svc, "completo", _resultado(evs if ordem == "vetada_primeiro" else evs[::-1], codigo))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "completo", VETADO)
        assert "conferencia_veto" not in out


# ---- A7: limites declarados por posição (compromissos fora das dimensões) ------------------------------------------------
@pytest.mark.parametrize("posicao", ["evidencia_na_raiz", "ultima_versao_oficial_anterior", "cadeia_alteracoes",
                                     "dimensao_not_assessed", "segunda_evidencia_da_identidade"])
def test_limite_declarado_evidencia_permitida_em_outra_posicao_nao_se_distingue_do_registro_legitimo(tmp_path, monkeypatch, posicao):
    """LIMITE DECLARADO: o formato legado não guarda a posição dos compromissos, e `persistir_resultado` também os coleta da
    raiz (`evidencia`), de `ultima_versao_oficial_anterior` e de `cadeia_alteracoes`. Identidade `verified` com tripla
    incompleta de recibo vetado e a evidência permitida em qualquer dessas posições grava os mesmos compromissos de um
    registro legítimo de uma só evidência: fica `verified`, e não se distingue só pelo formato legado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        ev = _simples(svc, "permitida")
        vetada = {"capture_id": veto, **INCOMPLETA}
        extra = {}
        identidade = [vetada]
        if posicao == "evidencia_na_raiz":
            extra = {"evidencia": ev}
        elif posicao == "ultima_versao_oficial_anterior":
            extra = {"ultima_versao_oficial_anterior": {"evidencia": ev}}
        elif posicao == "cadeia_alteracoes":
            extra = {"cadeia_alteracoes": [{"evidencia": ev}]}
        elif posicao == "dimensao_not_assessed":
            extra = {"text": {"status": "not_assessed", "reason_code": "SEM_TRECHO", "evidence": [ev]}}
        else:
            identidade = [vetada, ev]
        r = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado(identidade, **extra)))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        legitimo = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado([ev])))
        assert legitimo["estado"]["identity"] == r["estado"]["identity"]


# ---- A8: a codificação do banco não determinada é indisponibilidade, nunca exceção ----------------------------------------------
@pytest.mark.parametrize("resposta", ["DENY", "IGNORE"])
def test_codificacao_do_banco_indeterminada_e_conferencia_indisponivel(tmp_path, monkeypatch, resposta):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        run = _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [_simples(svc, "legitima")]))
        negar = sqlite3.SQLITE_DENY if resposta == "DENY" else sqlite3.SQLITE_IGNORE

        def autorizador(acao, arg1, arg2, banco, origem):
            return negar if acao == sqlite3.SQLITE_PRAGMA and str(arg1).lower() == "encoding" else sqlite3.SQLITE_OK

        svc.conn.set_authorizer(autorizador)
        try:
            r = svc.obter_registro(run)  # não levanta
        finally:
            svc.conn.set_authorizer(None)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["conferencia_veto"] == "indisponivel"


# ---- codificação do banco: a varredura lê na codificação do banco -----------------------------------------------------------------
@pytest.mark.parametrize("codificacao", ["UTF-16le", "UTF-16be"])
def test_banco_em_utf16_confere_capturas_com_url_nao_ascii(tmp_path, monkeypatch, codificacao):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    db = sqlite3.connect(str(tmp_path / "verifica.sqlite3"))
    db.execute(f"PRAGMA encoding='{codificacao}'")
    db.execute("CREATE TABLE fixa_codificacao(x)")  # a codificação só vale antes da primeira tabela
    db.commit()
    db.close()
    from freoa_verifica.service import Verifica
    with Verifica(tmp_path) as svc:
        assert svc.conn.execute("PRAGMA encoding").fetchone()[0].upper().replace("-", "") == codificacao.upper().replace("-", "")
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
        vetada = t.repo.save_capture(svc.conn, t._resposta("https://exemplo.invalid/api/x", "https://exemplo.invalid/api/x", b"v"),
                                     "stj", home=svc.home)
        svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (vetada,))  # há marca no acervo
        url = "https://exemplo.invalid/ação-ß"
        cid = t.repo.save_capture(svc.conn, t._resposta(url, url, "ação".encode()), "stj", home=svc.home)
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [t._evidencia(svc, cid, url)])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        assert "invalidado_por" not in r


# ---- `completo`: todas as evidências da identidade precisam de recibo existente -----------------------------------------------
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem", ["valida_primeiro", "valida_depois"])
@pytest.mark.parametrize("invalida", ["inexistente", "vazia", "capture_id_vazio"])
def test_completo_uma_evidencia_valida_e_uma_invalida_fica_indisponivel(tmp_path, monkeypatch, codigo, ordem, invalida):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ruim = {"inexistente": INEXISTENTE, "vazia": {}, "capture_id_vazio": {**INEXISTENTE, "capture_id": ""}}[invalida]
        evs = [_simples(svc, "valida"), ruim]
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado(evs if ordem == "valida_primeiro" else evs[::-1], codigo)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_duas_evidencias_validas_e_existentes_seguem_verified(tmp_path, monkeypatch, codigo):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado([_simples(svc, "um"), _simples(svc, "dois")], codigo)))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
        assert "invalidado_por" not in r and "conferencia_veto" not in r
