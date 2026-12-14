"""0106, rodada 6: determinismo do veto em `completo`, consumo do cursor, fixação byte a byte dos limites e mutações.

Regressão: a ordem de leitura dos recibos em `completo` não decide o desfecho; a varredura para de consumir linhas no casamento
em qualquer ordem de leitura; os limites declarados são comparados contra um registro legítimo gerado pelo fluxo real.
"""
from __future__ import annotations

import copy

import pytest

from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t
from tests.test_stj_portal_0106_legado_r3 import DECISAO, INDISPONIVEL, PROCESSO, _gravar, _simples, _stf
from tests.test_stj_portal_0106_legado_r4 import INCOMPLETA
from tests.test_stj_portal_0106_legado_r5 import VETADO, _gravar_resultado, _resultado


def _nomeada(svc, nome, *, vetada, url=None):
    """Captura de id escolhido (a ordem de iteração dos recibos depende do id), marcada ou não; devolve a evidência."""
    url = url or f"https://exemplo.invalid/{nome}"
    cid = t._captura_marcada_com(svc, nome, url=url, final_url=url)
    if not vetada:
        svc.conn.execute("DELETE FROM capture_marca WHERE capture_id=?", (cid,))
    return t._evidencia(svc, cid, url)


# ---- A9: o desfecho não depende da ordem de iteração dos recibos ----------------------------------------------------------
@pytest.mark.parametrize("vetada_primeiro", [True, False])
def test_completo_ordem_dos_recibos_e_deterministica_com_decision_id_ilegivel(tmp_path, monkeypatch, vetada_primeiro):
    """Recibo vetado e recibo legível com `decision_id` ilegível no histórico: os recibos são lidos em ordem de id, então o
    desfecho é sempre o mesmo para os mesmos dados (vetado se o vetado vem antes; indisponível se o ilegível vem antes)."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev_veto = _nomeada(svc, "CAP-0-VETO" if vetada_primeiro else "CAP-9-VETO", vetada=True)
        ev_ruim = _nomeada(svc, "CAP-9-RUIM" if vetada_primeiro else "CAP-0-RUIM", vetada=False)
        svc.conn.execute("INSERT INTO decision_document_historico(decision_id, capture_id) VALUES (CAST(x'ff' AS TEXT), ?)",
                         (ev_ruim["capture_id"],))
        run = _gravar_resultado(svc, "completo", _resultado([ev_veto, ev_ruim], DECISAO))
        r = t._estado_publico(svc, run)
        motivo = VETADO if vetada_primeiro else INDISPONIVEL
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": motivo}


# ---- mutação: conferir só o primeiro recibo quando todos existem -------------------------------------------------------------
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem_da_lista", ["permitida_primeiro", "vetada_primeiro"])
@pytest.mark.parametrize("ordem_de_id", ["vetada_antes", "vetada_depois"])
def test_completo_dois_recibos_existentes_um_permitido_e_um_vetado_nunca_fica_verified(tmp_path, monkeypatch, codigo, ordem_da_lista, ordem_de_id):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        vetada = _nomeada(svc, "CAP-0-V" if ordem_de_id == "vetada_antes" else "CAP-9-V", vetada=True)
        permitida = _nomeada(svc, "CAP-9-P" if ordem_de_id == "vetada_antes" else "CAP-0-P", vetada=False)
        evs = [permitida, vetada] if ordem_da_lista == "permitida_primeiro" else [vetada, permitida]
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado(evs, codigo)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


# ---- mutação: só o último HMAC de uma captura com redirecionamento ---------------------------------------------------------------
@pytest.mark.parametrize("usa", ["url_original", "url_final"])
def test_redirecionamento_com_compromisso_da_url_original_segue_verified(tmp_path, monkeypatch, usa):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        cid, final = t._captura_com_redirecionamento(svc, "redir")
        original = svc.conn.execute("SELECT url FROM capture WHERE id=?", (cid,)).fetchone()[0]
        assert original != final
        ev = t._evidencia(svc, cid, original if usa == "url_original" else final)
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}


# ---- mutação: ignorar o veto provado depois de um candidato ilegível --------------------------------------------------------------
@pytest.mark.parametrize("posicao", ["vetado_antes_do_ilegivel", "vetado_depois_do_ilegivel"])
def test_candidato_ilegivel_nao_esconde_o_veto_provado(tmp_path, monkeypatch, posicao):
    """Desfecho atual: o veto provado vence a indisponibilidade do candidato ilegível, qualquer que seja a ordem."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        t._capturas_ruins(svc, "url", b"\xff\xfe")  # candidato marcado e ilegível, id `CAP-RUIM`
        ev = _nomeada(svc, "CAP-0-VETO" if posicao == "vetado_antes_do_ilegivel" else "CAP-Z-VETO", vetada=True)
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert "conferencia_veto" not in r


# ---- A11: a varredura para de consumir linhas no casamento, em qualquer ordem -----------------------------------------------------
@pytest.mark.parametrize("indice", ["sem_indice", "indice_de_cobertura"])
@pytest.mark.parametrize("reverso", ["ON", "OFF"])
def test_varredura_para_de_consumir_linhas_no_casamento(tmp_path, monkeypatch, reverso, indice):
    """Conta as linhas entregues pelo cursor da varredura (por `row_factory`): a última é a que provou o compromisso e
    nenhuma outra é consumida, independente da ordem de leitura e do plano do SQLite."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "primeira")
        modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
        cols = list(modelo)
        svc.conn.executemany(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [
            tuple(dict(modelo, id=f"CAP-X{i}", fetched_at=f"2026-12-12T00:00:00+00:00#{i}").values()) for i in range(300)])
        if indice == "indice_de_cobertura":  # o plano pode varrer só o índice, em outra ordem
            svc.conn.execute("CREATE INDEX idx_teste_cobertura ON capture(url, final_url, id, sha256)")
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        run = _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev]))
        entregues = []
        original = svc.conn.row_factory

        def fabrica(cursor, linha):
            if cursor.description and cursor.description[0][0].startswith("CAST(id AS BLOB)"):
                entregues.append(linha[0].decode("utf-8"))
            return original(cursor, linha) if original else linha

        svc.conn.row_factory = fabrica
        try:
            r = svc.obter_registro(run)
        finally:
            svc.conn.row_factory = original
        assert r["estado"]["identity"]["status"] == "verified"
        assert entregues and entregues[-1] == ev["capture_id"]
        assert entregues.count(ev["capture_id"]) == 1  # a última linha entregue é a do casamento: o resto não foi consumido


# ---- A12: os limites declarados, byte a byte contra o registro legítimo do fluxo real -----------------------------------------------
@pytest.mark.parametrize("posicao", ["evidencia_na_raiz", "ultima_versao_oficial_anterior", "cadeia_alteracoes",
                                     "dimensao_not_assessed", "segunda_evidencia_da_identidade"])
def test_limite_declarado_registro_forjado_e_identico_byte_a_byte_ao_legitimo_do_fluxo_real(tmp_path, monkeypatch, posicao, proibir_rede):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        conector = _stf(True)
        monkeypatch.setattr(svc, "_get", lambda nome: conector)
        legitimo = svc.verificar_citacao("ADI 7654")
        assert legitimo["identity"]["status"] == "verified" and legitimo["identity"]["reason_code"] == DECISAO
        assert proibir_rede == []
        ev = dict(legitimo["identity"]["evidence"][0])
        forjado = copy.deepcopy({k: v for k, v in legitimo.items() if k != "run_id"})
        vetada = {"capture_id": veto, **INCOMPLETA}
        forjado["identity"]["evidence"] = [vetada]
        if posicao == "evidencia_na_raiz":
            forjado["evidencia"] = ev
        elif posicao == "ultima_versao_oficial_anterior":
            forjado["ultima_versao_oficial_anterior"] = {"evidencia": ev}
        elif posicao == "cadeia_alteracoes":
            forjado["cadeia_alteracoes"] = [{"evidencia": ev}]
        elif posicao == "dimensao_not_assessed":
            forjado["text"]["evidence"] = [ev]
        else:
            forjado["identity"]["evidence"] = [vetada, ev]
        token = politica_atual.set("sem_conteudo")
        try:
            run = persistir_resultado(svc.conn, "ADI 7654", None, None, "literal", forjado)
        finally:
            politica_atual.reset(token)
        colunas = "request_json, result_json, evidencias_compromissos"
        a = tuple(svc.conn.execute(f"SELECT {colunas} FROM run WHERE id=?", (legitimo["run_id"],)).fetchone())
        b = tuple(svc.conn.execute(f"SELECT {colunas} FROM run WHERE id=?", (run,)).fetchone())
        assert a == b  # byte a byte: nada no registro gravado distingue o forjado do legítimo
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
