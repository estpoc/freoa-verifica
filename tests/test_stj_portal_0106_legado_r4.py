"""0106, rodada 4: limites declarados do formato legado, endurecimento de `completo` e testes de mutação.

Regressão: em `completo` a confirmação de decisão sem recibo recuperável e existente não pode ficar `verified`; os limites
do formato legado `sem_conteudo` (sem atribuição de compromissos por dimensão) ficam fixados por testes nomeados.
"""
from __future__ import annotations

import pytest

from tests import test_stj_portal_0106 as t
from tests.test_stj_portal_0106_legado_r3 import DECISAO, INDISPONIVEL, PROCESSO, _gravar, _simples

INCOMPLETA = {"sha256": "", "url": ""}


# ---- limites declarados (formato legado sem atribuição por dimensão) ----------------------------------------------------
def test_limite_declarado_evidencia_de_dimensao_nao_verified_pode_mascarar_identidade_vetada(tmp_path, monkeypatch):
    """LIMITE DECLARADO: a atribuição geral de compromissos a dimensões é impossível no formato legado, e a implementação
    também mantém `verified` algumas formas sintéticas fora do padrão ordinário. Aqui, identidade `verified` com tripla
    incompleta de recibo vetado e evidência completa e permitida numa dimensão `unknown`: os compromissos são os de um
    registro legítimo e o `result_json` difere dele pelo estado e pelo `reason_code` da dimensão de texto (distinguível pelo formato, mas não recusado).
    Nenhum produtor ordinário grava essa forma. Se a conferência passar a recusá-la, atualizar a documentação."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        r = t._estado_publico(svc, _gravar(
            svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, **INCOMPLETA}]),
            text=("unknown", "TRECHO_NAO_CONFERE", [_simples(svc, "outra")])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}


def test_limite_declarado_duas_evidencias_na_identidade_uma_incompleta_e_vetada_outra_permitida(tmp_path, monkeypatch):
    """LIMITE DECLARADO: duas evidências na identidade (uma incompleta e vetada, sem compromisso; outra completa e
    permitida) têm os mesmos compromissos de um registro legítimo de uma só evidência e ficam `verified`."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        r = t._estado_publico(svc, _gravar(
            svc, "sem_conteudo", identity=("verified", PROCESSO, [{"capture_id": veto, **INCOMPLETA}, _simples(svc, "outra")])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": PROCESSO}


# ---- `completo`: confirmação de decisão sem recibo recuperável e existente -------------------------------------------------
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("politica", ["completo", "sem_conteudo"])
@pytest.mark.parametrize("caso", ["lista_vazia", "capture_id_vazio", "capture_id_inexistente"])
def test_confirmacao_de_decisao_sem_recibo_recuperavel_e_existente_fica_indisponivel(tmp_path, monkeypatch, politica, caso, codigo):
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")  # há marca no acervo
        evid = {"lista_vazia": [], "capture_id_vazio": [{"capture_id": "", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}],
                "capture_id_inexistente": [{"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}]}[caso]
        r = t._estado_publico(svc, _gravar(svc, politica, identity=("verified", codigo, evid)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["conferencia_veto"] == "indisponivel" and r["invalidado_por"] == "0106"


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_confirmacao_ordinaria_com_recibo_existente_segue_verified(tmp_path, monkeypatch, codigo):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar(svc, "completo", identity=("verified", codigo, [_simples(svc, "ordinaria")])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


# ---- mutações: o formato misto não depende de vínculo de decisão nem do código ------------------------------------------
@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_formato_misto_com_recibo_vinculado_a_decisao_nao_vetada_continua_indisponivel(tmp_path, monkeypatch, via):
    """B2 com vínculo histórico explícito: o recibo da outra dimensão é de uma decisão sem vínculo vetado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        ev = _simples(svc, "ligada")
        d = svc.conn.execute("SELECT id FROM decision WHERE official_id!='tema:14' LIMIT 1").fetchone()[0]
        modelo = svc.conn.execute("SELECT extract_id, nivel_prova FROM decision_document LIMIT 1").fetchone()
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "VALUES ('DOC-LIGADA', ?, ?, ?, 'ementa', 'x', ?, ?, '2026-12-05 00:00:00')",
            (d, ev["capture_id"], modelo["extract_id"], "b" * 64, modelo["nivel_prova"]))
        assert svc.conn.execute("SELECT 1 FROM decision_document_historico WHERE capture_id=?", (ev["capture_id"],)).fetchone()
        run = _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, **INCOMPLETA}]),
                      text=("verified", "TRECHO_CONFERE", [ev]))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("outra", ["text", "temporal", "support"])
def test_formato_misto_com_recibo_compartilhado_e_um_so_compromisso_continua_indisponivel(tmp_path, monkeypatch, codigo, outra):
    """Os dois códigos de confirmação, com o MESMO recibo nas duas dimensões (um único compromisso deduplicado)."""
    from tests.test_stj_portal_0106_legado_r3 import _CODIGOS
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "compartilhado")
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", codigo, [ev]),
                                           **{outra: ("verified", _CODIGOS[outra], [ev])}))
        assert svc.conn.execute("SELECT evidencias_compromissos FROM run ORDER BY id DESC LIMIT 1").fetchone()[0].count("hmac") == 1
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("campo,valor", [("url", b"\xff\xfe"), ("final_url", b"\x80"), ("sha256", b"\x00\x01")])
def test_candidato_vetado_ilegivel_com_evidencia_legitima_ao_lado_continua_indisponivel(tmp_path, monkeypatch, campo, valor):
    """O recibo marcado ilegível não prova ausência de veto nem quando outra evidência, independente e com a URL certa,
    casa com um recibo não vetado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "independente")
        t._capturas_ruins(svc, campo, valor)
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
