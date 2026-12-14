"""0106 × 0112, rodada seguinte da revisão do #149 (B5.1, B5.2, A21, A22). Funções novas; os auxiliares vêm de
`test_stj_portal_0106_unicidade.py`.

B5.1: espelho vetado que existe só no índice local do STJ (fora de `decision`) impede reaproveitar a prova gravada, online e
offline, sem consulta à fonte. B5.2: a prova nova só sai se o julgado confirmado é o único que a fonte listou e se nenhum
julgado local do identificador está ausente por veto (STJ, CVM e TCU).
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from freoa_verifica.ids import new_ulid
from freoa_verifica.store import repo
from tests import test_stj_portal_0106 as t
from tests.test_stj_portal_0106_unicidade import (
    CITACAO, POLITICAS, SEM_EVIDENCIA, _acrescentar_ao_indice, _item, _nao_afirma_unicidade, _provas,
    _vetar_obtencao_do_espelho,
)
from tests.test_unicidade_do_julgado import CONFIRMADA, MAIS_DE_UM, QUANDO, SPECS, _carregar_stj, _gravar_consultas, _montar


def _vetar_inteiro_teor(svc, doc_id):
    """Vínculo de inteiro teor, vetado, ao lado da ementa permitida: o julgado tem DOIS documentos e só o do inteiro teor
    aponta para recibo marcado."""
    corpo = f"inteiro teor vetado de {doc_id}".encode()
    api = f"https://dadosabertos.web.stj.jus.br/api/3/action/it/{doc_id}"
    svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
    cid = repo.save_capture(svc.conn, t._resposta(api, api, corpo, QUANDO), "stj", home=svc.home)
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    did = svc.conn.execute("SELECT id FROM decision WHERE official_id=?", (doc_id,)).fetchone()[0]
    svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, sha256, nivel_prova) "
                     "SELECT ?, decision_id, ?, 'inteiro_teor', text, sha256, nivel_prova FROM decision_document "
                     "WHERE decision_id=? LIMIT 1", (new_ulid(), cid, did))
    svc.conn.commit()
    docs = [r[0] for r in svc.conn.execute("SELECT kind FROM decision_document WHERE decision_id=? ORDER BY kind", (did,))]
    assert docs == ["ementa", "inteiro_teor"], docs


def _remover_do_indice(svc, doc_id):
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    con.execute("DELETE FROM fts_stj WHERE key=?", (doc_id,))
    con.commit()
    con.close()


def _a_com_prova(svc, con):
    _carregar_stj(svc, con, "dup-1")
    ident = svc.verificar_citacao(CITACAO)["identity"]
    assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
    assert _provas(svc) == 1


# --------------------------------------------------------------------------------------------------------- B5.1
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("uf_de_b", ["SP", "RJ"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_1_prova_gravada_nao_vale_com_espelho_vetado_so_no_indice(tmp_path, monkeypatch, politica, uf_de_b, modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _item("dup-2", 2, siglaUF=uf_de_b))  # B só no índice, nunca em `decision`
        _vetar_obtencao_do_espelho(svc, "dup-2")
        assert svc.conn.execute("SELECT COUNT(*) FROM decision WHERE official_id='dup-2'").fetchone()[0] == 0
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
            _gravar_consultas(monkeypatch, con)
        r = svc.verificar_citacao(CITACAO)
        if modo == "offline":
            assert con.consultas == [], con.consultas  # offline não chama search, resolve nem fetch do conector
        _nao_afirma_unicidade(r["identity"])
        assert "dup-2" not in json.dumps(r["identity"])
        assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_1_controle_prova_vale_quando_o_indice_so_tem_o_julgado_da_prova(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)
        assert ident["evidence"][0].get("prova_unicidade")


def test_b5_1_conferir_indice_e_local_e_conta_o_oculto(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        assert con.conferir_indice({"classe": "REsp", "numero": "1234567", "uf": "SP"}) == {
            "acertos": ["dup-1", "dup-2"], "ocultos": 0, "completa": True}
        _vetar_obtencao_do_espelho(svc, "dup-2")
        assert con.conferir_indice({"classe": "REsp", "numero": "1234567", "uf": "SP"}) == {
            "acertos": ["dup-1"], "ocultos": 1, "completa": False}


# --------------------------------------------------------------------------------------------------------- B5.2 / A21
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("indice,vinculo", [
    ("a_e_b", "inteiro_teor_vetado"), ("so_a", "inteiro_teor_vetado"), ("so_b", "inteiro_teor_vetado"),
    ("so_a", "ementa_vetada")])
def test_b5_2_prova_nova_nao_sai_com_julgado_local_ausente_por_veto(tmp_path, monkeypatch, politica, indice, vinculo, proibir_rede):
    """A e B no acervo; B vetado (inteiro teor vetado com a ementa permitida, ou a própria ementa vetada). Seja qual for o
    conteúdo do índice, a fonte não pode gravar prova para A, e depois, offline, A não volta a `verified`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        if vinculo == "inteiro_teor_vetado":
            _vetar_inteiro_teor(svc, "dup-2")
        else:
            t_cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                                     "WHERE d.official_id='dup-2'").fetchone()[0]
            svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (t_cid,))
            svc.conn.commit()
        if indice == "so_a":
            _remover_do_indice(svc, "dup-2")
        elif indice == "so_b":
            _remover_do_indice(svc, "dup-1")
        r = svc.verificar_citacao(CITACAO)
        _nao_afirma_unicidade(r["identity"])
        assert _provas(svc) == 0
        assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("indice", ["a_e_b", "so_b"])
def test_b5_2_controle_ementa_vetada_com_o_espelho_no_indice_e_liberada_pela_recoleta_permitida(tmp_path, monkeypatch, politica,
                                                                                               indice, proibir_rede):
    """A recoleta permitida substitui o único documento (a ementa) vetado: o julgado volta e a múltipla é legítima, sem prova."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                               "WHERE d.official_id='dup-2'").fetchone()[0]
        svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        svc.conn.commit()
        if indice == "so_b":
            _remover_do_indice(svc, "dup-1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert _provas(svc) == 0
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_2_controle_recoleta_permitida_com_inteiro_teor_substituido_libera_o_julgado(tmp_path, monkeypatch, politica, proibir_rede):
    """Controle simples: sem nenhum vínculo vetado, duas ementas permitidas dão a confirmação múltipla. A substituição
    efetiva de um inteiro teor vetado está em `test_stj_portal_0106_unicidade_r11.py`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM)
        assert len(ident["evidence"]) == 2


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("tribunal", ["cvm", "tcu"])
def test_b5_2_cvm_e_tcu_a_fonte_lista_um_so_e_o_outro_julgado_local_esta_vetado(tmp_path, monkeypatch, politica, tribunal):
    """Condição comum de gravação: a fonte lista só d1, mas d2 está no acervo e ausente por veto: sem prova."""
    spec = SPECS[tribunal]
    svc, con = _montar(tmp_path, monkeypatch, politica, tribunal)
    with svc:
        svc.pesquisar_jurisprudencia("ementa", tribunais=[spec["tribunal"]], limite=10)
        assert len(svc.conn.execute("SELECT 1 FROM decision WHERE court=?", (spec["court"],)).fetchall()) == 2
        cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                               "WHERE d.court=? AND d.official_id='d2'", (spec["court"],)).fetchone()[0]
        svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        svc.conn.commit()
        con.ns = (1,)
        ident = svc.verificar_citacao(spec["citacao"])["identity"]
        assert ident["status"] != "verified", ident
        assert _provas(svc) == 0


# --------------------------------------------------------------------------------------------------------- A22
def _ev_bom(svc, con):
    _carregar_stj(svc, con, "dup-1")
    ev = svc.verificar_citacao(CITACAO)["identity"]["evidence"][0]
    return {k: v for k, v in ev.items() if k != "prova_unicidade"}


def _com_evidencias(svc, monkeypatch, status, lista):
    ev = dict(lista[0]) if lista else {}
    if len(lista) > 1:
        ev["evidencias_do_processo"] = lista
    monkeypatch.setattr(svc, "_decisao_bruta", lambda cite: (status, ev))


DEFEITOS = {"url_vazia": {"url": ""}, "sem_sha": {"sha256": None}, "sem_capture": {"capture_id": ""}}


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["online", "offline"])
@pytest.mark.parametrize("status", ["encontrada", "processo_confirmado"])
@pytest.mark.parametrize("posicao,total", [(0, 2), (1, 2), (2, 3), (3, 4)])
@pytest.mark.parametrize("defeito", sorted(DEFEITOS))
def test_a22_uma_evidencia_incompleta_em_qualquer_posicao_barra_os_dois_codigos(tmp_path, monkeypatch, politica, modo, status,
                                                                               posicao, total, defeito):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        bom = _ev_bom(svc, con)
        lista = [dict(bom) for _ in range(total)]
        lista[posicao] = {**bom, **DEFEITOS[defeito]}
        _com_evidencias(svc, monkeypatch, status, lista)
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("unknown", SEM_EVIDENCIA), ident


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["online", "offline"])
@pytest.mark.parametrize("status", ["encontrada", "processo_confirmado"])
def test_a22_lista_vazia_de_evidencias_nao_confirma_decisao(tmp_path, monkeypatch, politica, modo, status):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _ev_bom(svc, con)
        _com_evidencias(svc, monkeypatch, status, [])
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert ident["status"] != "verified", ident


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["online", "offline"])
def test_a22_controle_tres_evidencias_completas_iguais_gravam_um_so_compromisso(tmp_path, monkeypatch, politica, modo):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        bom = _ev_bom(svc, con)
        _com_evidencias(svc, monkeypatch, "processo_confirmado", [dict(bom) for _ in range(3)])
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        r = svc.verificar_citacao(CITACAO)
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        triplas = {(e["capture_id"], e["sha256"], e["url"]) for e in ident["evidence"]}
        assert len(ident["evidence"]) == 3 and len(triplas) == 1
        comp = json.loads(svc.conn.execute("SELECT evidencias_compromissos FROM run WHERE id=?", (r["run_id"],)).fetchone()[0])
        assert len(comp) == 1, comp
