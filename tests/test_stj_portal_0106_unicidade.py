"""0106 × 0112: espelhos ocultos, prova de unicidade e julgados vetados no índice local do STJ.

O veto tira um espelho do índice, mas ele continua sendo multiplicidade conhecida: a listagem que o ocultou não é completa e
não prova a unicidade (nem emite prova nova, nem reaproveita a anterior). A decisão vetada segue ausente. A confirmação de
decisão exige a tripla completa em TODAS as evidências antes de gravar o registro. A prova nova só sai se o julgado confirmado
é o único que a fonte listou e se nenhum julgado local do identificador está ausente por veto (STJ, CVM e TCU).

O produtor é o conector STJ real sobre índice sintético; nenhum teste usa rede. A confirmação com data de julgamento e a
recoleta do julgado vetado estão em `test_stj_portal_0106_unicidade_datada.py`.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sqlite3
import uuid

import pytest

from freoa_verifica.connectors import stj as stj_mod
from freoa_verifica.connectors.base import Candidate
from freoa_verifica.ids import new_ulid
from freoa_verifica.store import repo
from tests import test_stj_portal_0106 as t
from tests.test_unicidade_do_julgado import (
    CONFIRMADA,
    MAIS_DE_UM,
    QUANDO,
    SPECS,
    _Tcu,
    _carregar_stj,
    _gravar_consultas,
    _item_stj,
    _montar,
    _urls,
)


NAO_DEMONSTRADA = "UNICIDADE_NAO_DEMONSTRADA"
SEM_EVIDENCIA = "SEM_EVIDENCIA_CAPTURADA"
VETADO = "OBTENCAO_EM_CAMINHO_VETADO"
CITACAO = "REsp 1234567/SP, do STJ"
POLITICAS = ["sem_conteudo", "completo"]
CHAVE = {"classe": "REsp", "numero": "1234567", "uf": "SP"}


def _item(doc_id, dia, **extra):
    return {**_item_stj(doc_id, "REsp", "1234567", dia), **extra}


def _provas(svc):
    return svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova_unicidade%'").fetchone()[0]


def _acrescentar_ao_indice(svc, item):
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    con.execute("INSERT INTO fts_stj(key,title,ementa,organ,decision_date,class_name,payload) VALUES (?,?,?,?,?,?,?)",
                (item["id"], f"{item['siglaClasse']} {item['numeroProcesso']}", item["ementa"], item["nomeOrgaoJulgador"],
                 item["dataDecisao"], item["siglaClasse"], json.dumps(item)))
    con.commit()
    con.close()


def _vetar_obtencao_do_espelho(svc, doc_id):
    """O espelho `doc_id` passa a ter obtenção vetada: recibo real de `/api/` (marcado) com os mesmos bytes e instante
    da obtenção do índice, e nenhum recibo permitido com a URL do recurso."""
    corpo = f"obtencao vetada de {doc_id}".encode()
    api = f"https://dadosabertos.web.stj.jus.br/api/3/action/x/{doc_id}"
    svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
    cid = repo.save_capture(svc.conn, t._resposta(api, api, corpo, QUANDO), "stj", home=svc.home)
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    svc.conn.commit()
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    (payload,) = con.execute("SELECT payload FROM fts_stj WHERE key=?", (doc_id,)).fetchone()
    p = {**json.loads(payload), "_resource_sha256": hashlib.sha256(corpo).hexdigest(), "_resource_kind": "json",
         "_resource_url": f"https://dadosabertos.web.stj.jus.br/dataset/r/resource/x/download/{doc_id}.json", "_resource_fetched_at": QUANDO}
    con.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), doc_id))
    con.commit()
    con.close()


def _vetar_vinculo_local(svc, doc_id):
    cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                           "WHERE d.official_id=?", (doc_id,)).fetchone()[0]
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    svc.conn.commit()


def _nao_afirma_unicidade(ident):
    assert (ident["status"], ident["reason_code"]) == ("unknown", NAO_DEMONSTRADA), ident
    assert "evidence" not in ident or not ident["evidence"]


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


# ---- Espelho de obtenção vetada no índice ----------------------------------------------------------------------------


def _b_pela_descricao(**extra):
    """Documento B cuja classe só está em `descricaoClasse` (o parser a aceita)."""
    return _item("dup-2", 2, siglaClasse="", descricaoClasse="REsp", **extra)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("uf_do_oculto", ["SP", "RJ"])
@pytest.mark.parametrize("carregado", [False, True])
def test_espelho_de_obtencao_vetada_nao_fabrica_prova_de_unicidade(tmp_path, monkeypatch, politica, uf_do_oculto, carregado,
                                                                      proibir_rede):
    """Dois espelhos da mesma classe e número, um de obtenção vetada: a listagem não é completa. Online e offline depois,
    nunca `verified`, nenhuma prova gravada e a decisão vetada ausente da saída."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj",
                       itens_stj=[_item("dup-1", 1), _item("dup-2", 2, siglaUF=uf_do_oculto)])
    with svc:
        _vetar_obtencao_do_espelho(svc, "dup-2")
        if carregado:
            _carregar_stj(svc, con, "dup-1")
        online = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(online)
        assert _provas(svc) == 0
        monkeypatch.setenv("FV_OFFLINE", "1")
        offline = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(offline)
        assert "dup-2" not in json.dumps(offline) and "dup-2" not in json.dumps(online)
        assert proibir_rede == []


def test_resolve_conta_o_espelho_oculto_como_multiplicidade(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        antes: dict = {}
        con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=antes)
        assert antes["completa"] is True and sorted(antes["acertos"]) == ["dup-1", "dup-2"]
        _vetar_obtencao_do_espelho(svc, "dup-2")
        lst: dict = {}
        cand = con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=lst)
        assert lst["acertos"] == ["dup-1"] and lst["ocultos"] == 1 and lst["completa"] is False
        assert cand is not None and cand.key == "dup-1"  # o julgado permitido segue localizável


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online_com_oculto"])
def test_prova_anterior_nao_volta_quando_o_segundo_julgado_ganha_vinculo_vetado(tmp_path, monkeypatch, politica, modo,
                                                                                   proibir_rede):
    """A sozinho grava a prova; B entra (múltipla); B ganha vínculo vetado no seu único documento (a ementa; o caso de
    inteiro teor vetado ao lado da ementa permitida está em
    `test_prova_nova_nao_sai_com_julgado_local_ausente_por_veto`).
    A prova antiga de A não pode voltar a sustentar `verified`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _carregar_stj(svc, con, "dup-1")
        primeira = svc.verificar_citacao(CITACAO)["identity"]
        assert (primeira["status"], primeira["reason_code"]) == ("verified", CONFIRMADA), primeira
        assert _provas(svc) == 1
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-2")
        multipla = svc.verificar_citacao(CITACAO)["identity"]
        assert (multipla["status"], multipla["reason_code"]) == ("verified", MAIS_DE_UM), multipla
        _vetar_vinculo_local(svc, "dup-2")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        else:
            _vetar_obtencao_do_espelho(svc, "dup-2")  # a recoleta permitida não existe: o vínculo vetado permanece
        ident = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(ident)
        assert "dup-2" not in json.dumps(ident)
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_a_recoleta_permitida_devolve_o_julgado_e_a_confirmacao_multipla(tmp_path, monkeypatch, politica, proibir_rede):
    """Controle positivo: com o espelho permitido no índice, a verificação online recolhe o julgado de vínculo vetado e a
    confirmação múltipla legítima volta."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert sorted(_urls(ident))  # duas evidências, uma por julgado
        assert len(ident["evidence"]) == 2
        assert proibir_rede == []


def test_um_unico_espelho_de_uf_divergente_nao_vira_candidato(tmp_path, monkeypatch):
    """Cobertura: sem `or uf_divergente`, o único espelho de UF diferente da citada viraria candidato."""
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1, siglaUF="RJ")])
    with svc:
        lst: dict = {}
        assert con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=lst) is None
        assert lst["acertos"] == ["dup-1"] and lst["completa"] is True


@pytest.mark.parametrize("politica", POLITICAS)
def test_confirmacao_multipla_de_tres_julgados_traz_exatamente_as_tres_evidencias(tmp_path, monkeypatch, politica, proibir_rede):
    """Cobertura: produzir só `rows[:2]` omitiria um julgado."""
    itens = [_item("dup-1", 1), _item("dup-2", 2), _item("dup-3", 3)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2", "dup-3")
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert sorted(_urls(ident)) == [f"local://stj/dup-{n}" for n in (1, 2, 3)]


@pytest.mark.parametrize("politica", POLITICAS)
def test_julgado_ja_vetado_deixa_estado_motivo_e_material_local_do_que_resta(tmp_path, monkeypatch, politica, proibir_rede):
    """Cobertura: calcular `multiple` antes do veto afirmaria a confirmação múltipla com um único julgado."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(ident)
        assert [m["official_id"] for m in ident["julgados_locais"]] == ["dup-1"]


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("uf_de_b", ["SP", "RJ"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_prova_gravada_nao_vale_com_espelho_vetado_so_no_indice(tmp_path, monkeypatch, politica, uf_de_b, modo, proibir_rede):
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
def test_controle_prova_vale_quando_o_indice_so_tem_o_julgado_da_prova(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)
        assert ident["evidence"][0].get("prova_unicidade")


def test_conferir_indice_e_local_e_conta_o_oculto(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        assert con.conferir_indice({"classe": "REsp", "numero": "1234567", "uf": "SP"}) == {
            "acertos": ["dup-1", "dup-2"], "ocultos": 0, "completa": True}
        _vetar_obtencao_do_espelho(svc, "dup-2")
        assert con.conferir_indice({"classe": "REsp", "numero": "1234567", "uf": "SP"}) == {
            "acertos": ["dup-1"], "ocultos": 1, "completa": False}


def test_classe_pela_descricao_conta_na_listagem_e_no_oculto(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _b_pela_descricao()])
    with svc:
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1", "dup-2"], "ocultos": 0, "completa": True}
        _vetar_obtencao_do_espelho(svc, "dup-2")
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1"], "ocultos": 1, "completa": False}


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("prova_antes", [False, True])
def test_espelho_vetado_com_classe_na_descricao_nao_sustenta_prova(tmp_path, monkeypatch, politica, prova_antes, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        if prova_antes:
            _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _b_pela_descricao())
        _vetar_obtencao_do_espelho(svc, "dup-2")
        r = svc.verificar_citacao(CITACAO)
        _nao_afirma_unicidade(r["identity"])
        assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        if not prova_antes:
            assert _provas(svc) == 0
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_espelho_vetado_que_entra_no_indice_durante_a_recoleta_bloqueia_a_prova(tmp_path, monkeypatch, politica, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        fetch = con.fetch

        def fetch_com_entrada(cand):
            resp = fetch(cand)
            _acrescentar_ao_indice(svc, _item("dup-2", 2))
            _vetar_obtencao_do_espelho(svc, "dup-2")
            return resp
        monkeypatch.setattr(con, "fetch", fetch_com_entrada)
        r = svc.verificar_citacao(CITACAO)
        assert r["identity"]["status"] != "verified", r["identity"]
        assert _provas(svc) == 0
        assert proibir_rede == []


# ---- Prova de unicidade e julgado local ausente por veto -------------------------------------------------------------


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("indice,vinculo", [
    ("a_e_b", "inteiro_teor_vetado"), ("so_a", "inteiro_teor_vetado"), ("so_b", "inteiro_teor_vetado"),
    ("so_a", "ementa_vetada")])
def test_prova_nova_nao_sai_com_julgado_local_ausente_por_veto(tmp_path, monkeypatch, politica, indice, vinculo, proibir_rede):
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
def test_controle_ementa_vetada_com_o_espelho_no_indice_e_liberada_pela_recoleta_permitida(tmp_path, monkeypatch, politica,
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
def test_controle_recoleta_permitida_com_inteiro_teor_substituido_libera_o_julgado(tmp_path, monkeypatch, politica, proibir_rede):
    """Controle simples: sem nenhum vínculo vetado, duas ementas permitidas dão a confirmação múltipla. A substituição
    efetiva de um inteiro teor vetado está em
    `test_inteiro_teor_vetado_e_substituido_pela_recoleta_permitida_devolve_a_multipla`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM)
        assert len(ident["evidence"]) == 2


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("tribunal", ["cvm", "tcu"])
def test_cvm_e_tcu_a_fonte_lista_um_so_e_o_outro_julgado_local_esta_vetado(tmp_path, monkeypatch, politica, tribunal):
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


@pytest.mark.parametrize("politica", POLITICAS)
def test_inteiro_teor_vetado_e_substituido_pela_recoleta_permitida_devolve_a_multipla(tmp_path, monkeypatch, politica,
                                                                                       proibir_rede):
    """B ganha um inteiro teor vetado ao lado da ementa permitida: ausente (`unknown`). Uma recoleta permitida que traz o
    inteiro teor substitui o vínculo vetado, B volta e a confirmação múltipla legítima volta."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_inteiro_teor(svc, "dup-2")
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        monkeypatch.delenv("FV_OFFLINE")
        parse = con.parse

        def parse_com_inteiro_teor(resp, *a, **k):
            p = parse(resp, *a, **k)
            if p.official_id == "dup-2":
                p.metadata["documento"] = "inteiro_teor"
            return p
        monkeypatch.setattr(con, "parse", parse_com_inteiro_teor)
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert len(ident["evidence"]) == 2
        assert not svc._decisao_vetada(svc.conn.execute("SELECT id FROM decision WHERE official_id='dup-2'").fetchone()[0])


@pytest.mark.parametrize("politica", POLITICAS)
def test_prova_de_a_com_b_de_inteiro_teor_vetado_e_indice_so_com_a(tmp_path, monkeypatch, politica, proibir_rede):
    """Só a guarda de decisões vetadas na leitura da prova impede aqui: o índice lista exatamente A."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-2")
        _remover_do_indice(svc, "dup-2")
        _vetar_inteiro_teor(svc, "dup-2")
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_prova_de_a_nao_vale_quando_o_indice_lista_so_outro_julgado_permitido(tmp_path, monkeypatch, politica):
    """Índice completo e sem oculto, mas com outro julgado: só a comparação dos acertos permitidos impede."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _remover_do_indice(svc, "dup-1")
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])


@pytest.mark.parametrize("politica", POLITICAS)
def test_a_fonte_lista_so_b_corrigido_para_sp_e_a_prova_nao_vai_para_a(tmp_path, monkeypatch, politica, proibir_rede):
    """A/SP e B/RJ no acervo; a fonte passa a listar só B, com UF corrigida para SP. O filtro de UF tira B e sobra A, mas o
    julgado listado não é A. Isolado da conferência do índice local para exercer só o confronto do identificador listado."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2, siglaUF="RJ")])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _remover_do_indice(svc, "dup-1")
        sqlite3_con = sqlite3.connect(svc.home / "stj_fts.sqlite")
        (payload,) = sqlite3_con.execute("SELECT payload FROM fts_stj WHERE key='dup-2'").fetchone()
        sqlite3_con.execute("UPDATE fts_stj SET payload=? WHERE key='dup-2'", (json.dumps({**json.loads(payload), "siglaUF": "SP"}),))
        sqlite3_con.commit()
        sqlite3_con.close()
        monkeypatch.setattr(svc, "_indice_local_compativel", lambda key, row: True)
        r = svc.verificar_citacao(CITACAO)
        assert _provas(svc) == 0
        assert r["identity"]["status"] != "verified" or "dup-2" in json.dumps(r["identity"]), r["identity"]
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_offline_a_conferencia_do_indice_nao_chama_o_conector(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        monkeypatch.setenv("FV_OFFLINE", "1")
        _gravar_consultas(monkeypatch, con)
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)
        assert con.consultas == [], con.consultas


class _TcuComListagem(_Tcu):
    """TCU sintético com `resolve` que devolve listagem completa e um candidato (d1)."""

    def resolve(self, chave, listagem=None):
        self.consultas.append(("resolve", chave))
        cand = Candidate(self.id, "d1", "julgado 1", self._resp(1).url, metadata={})
        if listagem is not None:
            listagem.update(acertos=[cand], completa=True)
        return cand


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("veto", [True, False])
def test_tcu_com_listagem_completa_grava_prova_so_sem_julgado_local_vetado(tmp_path, monkeypatch, politica, veto):
    spec = SPECS["tcu"]
    svc, con = _montar(tmp_path, monkeypatch, politica, "tcu")
    monkeypatch.setattr(svc, "_get", lambda nome: _TcuComListagem((1, 2)))
    with svc:
        svc.pesquisar_jurisprudencia("ementa", tribunais=[spec["tribunal"]], limite=10)
        assert len(svc.conn.execute("SELECT 1 FROM decision WHERE court=?", (spec["court"],)).fetchall()) == 2
        if veto:
            cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                                   "WHERE d.court=? AND d.official_id='d2'", (spec["court"],)).fetchone()[0]
            svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        else:
            svc.conn.execute("DELETE FROM decision_document WHERE decision_id=(SELECT id FROM decision WHERE official_id='d2')")
            svc.conn.execute("DELETE FROM decision WHERE official_id='d2'")
        svc.conn.commit()
        ident = svc.verificar_citacao(spec["citacao"])["identity"]
        if veto:
            assert ident["status"] != "verified", ident
            assert _provas(svc) == 0
        else:
            assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
            assert _provas(svc) == 1


# ---- Documento listado, candidato e parser ---------------------------------------------------------------------------


def _indice_com_colisao_de_numero_de_registro(svc):
    """B (classe diferente, fora da listagem) é anterior no índice e tem `numeroRegistro` igual ao id documental de A."""
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    b = {**_item("dup-2", 2), "siglaClasse": "AgInt no REsp", "numeroRegistro": "dup-1"}
    con.execute("INSERT INTO fts_stj(rowid,key,title,ementa,organ,decision_date,class_name,payload) VALUES (0,?,?,?,?,?,?,?)",
                ("dup-2", "AgInt 1234567", "ementa dup-2", b["nomeOrgaoJulgador"], b["dataDecisao"], "AgInt no REsp", json.dumps(b)))
    con.commit()
    con.close()


def test_acerto_documental_nao_aceita_numero_de_registro_alternativo(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _indice_com_colisao_de_numero_de_registro(svc)
        lst: dict = {}
        cand = con.resolve(CHAVE, listagem=lst)
        assert lst["acertos"] == ["dup-1"] and lst["documento"] == "dup-1"
        assert cand is not None and cand.key == "dup-1"  # antes: devolvia o documento com `numeroRegistro` igual
        assert con.resolve({"documento": "dup-1"}).key == "dup-1"


@pytest.mark.parametrize("politica", POLITICAS)
def test_candidato_diferente_do_documento_listado_nao_grava_prova(tmp_path, monkeypatch, politica, proibir_rede):
    """A listagem fixa o identificador documental antes da resolução individual; se o candidato devolvido (e o parser)
    não é esse documento, nenhuma prova sai."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        orig = con.resolve

        def resolve(key, listagem=None):
            cand = orig(key, listagem=listagem)
            if listagem is not None and cand is not None:
                listagem["documento"] = "dup-9"  # o que a listagem apontou não é o candidato resolvido
            return cand
        monkeypatch.setattr(con, "resolve", resolve)
        r = svc.verificar_citacao(CITACAO)
        assert r["identity"]["status"] != "verified", r["identity"]
        assert _provas(svc) == 0
        monkeypatch.setenv("FV_OFFLINE", "1")
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] != "verified"
        assert proibir_rede == []


def _triplo(monkeypatch, con, como):
    """Diverge, isoladamente, o candidato ou o resultado do parser do documento que a listagem fixou (`dup-1`)."""
    if como == "candidato":
        orig = con.resolve

        def resolve(key, listagem=None):
            c = orig(key, listagem=listagem)
            return Candidate(c.source_id, "dup-9", c.title, c.url, c.snippet, c.metadata) if c is not None and listagem is not None else c
        monkeypatch.setattr(con, "resolve", resolve)
        parse = con.parse
        monkeypatch.setattr(con, "parse", lambda resp, *a, key=None, **k: parse(resp, *a, key="dup-1", **k))  # parser alheio à chave
    else:
        import dataclasses
        orig = con.parse

        def parse(resp, *a, **k):
            return dataclasses.replace(orig(resp, *a, **k), official_id="dup-9")
        monkeypatch.setattr(con, "parse", parse)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["candidato", "parser"])
def test_candidato_ou_parser_divergentes_do_documento_listado_nao_gravam_prova(tmp_path, monkeypatch, politica, como):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        # isolado da conferência do índice local: só o confronto documento/candidato/parser pode impedir a prova
        monkeypatch.setattr(svc, "_indice_local_compativel", lambda key, row: True)
        _triplo(monkeypatch, con, como)
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] != "verified"
        assert _provas(svc) == 0


# ---- Índice ilegível, ausente ou inacessível -------------------------------------------------------------------------


def _quebrar(svc, monkeypatch, como):
    caminho = svc.home / "stj_fts.sqlite"
    if como == "sem_tabela":
        con = sqlite3.connect(caminho)
        con.execute("DROP TABLE fts_stj")
        con.commit()
        con.close()
    elif como == "payload_lista":
        con = sqlite3.connect(caminho)
        con.execute("UPDATE fts_stj SET payload='[]'")
        con.commit()
        con.close()
    elif como == "falha_ao_abrir":
        real = sqlite3.connect

        def connect(alvo, *a, **k):
            if "stj_fts" in str(alvo):
                raise sqlite3.OperationalError("unable to open database file")
            return real(alvo, *a, **k)
        monkeypatch.setattr(stj_mod.sqlite3, "connect", connect)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["sem_tabela", "payload_lista", "falha_ao_abrir"])
@pytest.mark.parametrize("prova_antes", [False, True])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_indice_ilegivel_nao_levanta_nem_sustenta_prova(tmp_path, monkeypatch, politica, como, prova_antes, modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _carregar_stj(svc, con, "dup-1")
        if prova_antes:
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
            assert _provas(svc) == 1
        _quebrar(svc, monkeypatch, como)
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]  # não levanta
        assert ident["status"] != "verified", ident
        if modo == "offline":
            _nao_afirma_unicidade(ident)
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_indice_ausente_e_a_excecao_deliberada_e_a_prova_vale(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        (svc.home / "stj_fts.sqlite").unlink()
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)


def _quebrar_o_arquivo(svc, monkeypatch, como):
    import errno
    import os
    import pathlib
    caminho = svc.home / "stj_fts.sqlite"
    if como == "eio":
        real = pathlib.Path.stat

        def stat(self, *a, **k):
            if self.name == "stj_fts.sqlite":
                raise OSError(errno.EIO, "Input/output error")
            return real(self, *a, **k)
        monkeypatch.setattr(pathlib.Path, "stat", stat)
    elif como == "diretorio":
        caminho.unlink()
        caminho.mkdir()
    else:  # laço de links simbólicos (ELOOP)
        caminho.unlink()
        os.symlink(caminho.name, caminho)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["eio", "diretorio", "eloop"])
@pytest.mark.parametrize("prova_antes", [False, True])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_falha_ao_consultar_o_estado_do_indice_nao_levanta_nem_vale_como_ausente(tmp_path, monkeypatch, politica, como,
                                                                                    prova_antes, modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _carregar_stj(svc, con, "dup-1")
        if prova_antes:
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        _quebrar_o_arquivo(svc, monkeypatch, como)
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]  # não levanta
        if modo == "offline":
            _nao_afirma_unicidade(ident)
        else:
            assert (ident["status"], ident["reason_code"]) == ("unavailable", "EVIDENCIA_INDISPONIVEL"), ident
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["enotdir_simulado", "enotdir_real"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_componente_do_caminho_que_nao_e_diretorio_nao_e_ausencia(tmp_path, monkeypatch, politica, como, modo, proibir_rede):
    import errno
    import pathlib
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        if como == "enotdir_simulado":
            real = pathlib.Path.stat

            def stat(self, *a, **k):
                if self.name == "stj_fts.sqlite":
                    raise NotADirectoryError(errno.ENOTDIR, "Not a directory")
                return real(self, *a, **k)
            monkeypatch.setattr(pathlib.Path, "stat", stat)
        else:  # o componente intermediário passa a ser um arquivo comum
            novo = svc.home / "stj_fts.sqlite"
            novo.unlink()
            arquivo = svc.home / "intermediario"
            arquivo.write_text("arquivo comum", encoding="utf-8")
            con.db_path = arquivo / "stj_fts.sqlite"
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        if modo == "offline":
            _nao_afirma_unicidade(ident)
        else:
            assert (ident["status"], ident["reason_code"]) == ("unavailable", "EVIDENCIA_INDISPONIVEL"), ident


def _indice_em(caminho):
    from freoa_verifica.connectors.stj import StjConnector
    return StjConnector(caminho)._indice_existe()


def _stat_do_windows(monkeypatch, *nomes):
    """O Windows responde `FileNotFoundError` (errno 2, winerror 3) a componente do caminho que é arquivo comum, e não
    `NotADirectoryError`: simula, no Linux, a resposta do Windows para os componentes de nome dado."""
    import errno

    def como_no_windows(real):
        def ler(self, *a, **k):
            if self.name in nomes:
                raise FileNotFoundError(errno.ENOENT, "O sistema não pode encontrar o caminho especificado")
            return real(self, *a, **k)
        return ler
    for metodo in ("stat", "lstat"):  # no Python 3.14 `lstat` não passa por `stat`
        monkeypatch.setattr(pathlib.Path, metodo, como_no_windows(getattr(pathlib.Path, metodo)))


@pytest.mark.parametrize("profundidade", [1, 2])
def test_indice_com_ancestral_que_e_arquivo_na_resposta_do_windows_nao_e_ausencia(tmp_path, monkeypatch, profundidade):
    from freoa_verifica.connectors.base import Unavailable
    arquivo = tmp_path / "intermediario"
    arquivo.write_text("arquivo comum", encoding="utf-8")
    caminho = arquivo / "stj_fts.sqlite" if profundidade == 1 else arquivo / "sub" / "stj_fts.sqlite"
    _stat_do_windows(monkeypatch, "stj_fts.sqlite", "sub")
    with pytest.raises(Unavailable) as exc:
        _indice_em(caminho)
    assert exc.value.reason == "stj_indice_ilegivel"


@pytest.mark.parametrize("como", ["inexistente_direto", "diretorios_inexistentes", "ancestral_diretorio_simulado"])
def test_indice_ausente_de_verdade_segue_sendo_ausencia(tmp_path, monkeypatch, como):
    """Controle: arquivo ou diretórios que não existem (primeiro ancestral existente é um diretório) é ausência."""
    if como == "inexistente_direto":
        caminho = tmp_path / "stj_fts.sqlite"
    elif como == "diretorios_inexistentes":
        caminho = tmp_path / "nao" / "existe" / "stj_fts.sqlite"
    else:  # a resposta do Windows para caminho cujo ancestral existente é um diretório
        caminho = tmp_path / "nao" / "existe" / "stj_fts.sqlite"
        _stat_do_windows(monkeypatch, "stj_fts.sqlite")
    assert _indice_em(caminho) is False


def test_indice_caminho_relativo_e_raiz_nao_entram_em_laco(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _indice_em(pathlib.Path("nao-existe") / "stj_fts.sqlite") is False
    assert _indice_em(pathlib.Path("stj_fts.sqlite")) is False
    raiz = pathlib.Path(tmp_path.anchor)
    assert _indice_em(raiz / f"nao-existe-{uuid.uuid4().hex}" / "stj_fts.sqlite") is False


def test_indice_com_falha_de_acesso_ao_examinar_o_ancestral_e_ilegivel(tmp_path, monkeypatch):
    import errno
    import pathlib
    from freoa_verifica.connectors.base import Unavailable
    real = pathlib.Path.stat

    def stat(self, *a, **k):
        if self.name == "stj_fts.sqlite":
            raise FileNotFoundError(errno.ENOENT, "ausente")
        if self.name == "protegido":
            raise PermissionError(errno.EACCES, "negado")
        return real(self, *a, **k)
    monkeypatch.setattr(pathlib.Path, "stat", stat)
    with pytest.raises(Unavailable) as exc:
        _indice_em(tmp_path / "protegido" / "stj_fts.sqlite")
    assert exc.value.reason == "stj_indice_ilegivel"


@pytest.mark.parametrize("onde", ["ancestral", "proprio_indice"])
def test_indice_com_link_simbolico_quebrado_e_ilegivel(tmp_path, onde):
    """Conservador: o destino do link não existe, mas não se prova que o índice não esteja do outro lado dele."""
    import os
    from freoa_verifica.connectors.base import Unavailable
    try:
        os.symlink(tmp_path / "destino-inexistente", tmp_path / "link", target_is_directory=onde == "ancestral")
    except (PermissionError, NotImplementedError):
        pytest.skip("criar link simbólico exige privilégio neste sistema")
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:  # privilégio ausente no Windows
            raise
        pytest.skip("criar link simbólico exige privilégio neste sistema")
    with pytest.raises(Unavailable) as exc:
        _indice_em(tmp_path / "link" / "stj_fts.sqlite" if onde == "ancestral" else tmp_path / "link")
    assert exc.value.reason == "stj_indice_ilegivel"


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_ancestral_arquivo_na_resposta_do_windows_nao_confirma_unicidade(tmp_path, monkeypatch, politica, modo, proibir_rede):
    """Pelo serviço: com a resposta do Windows o índice não é lido como ausente e a resposta não sai `verified`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        (svc.home / "stj_fts.sqlite").unlink()
        arquivo = svc.home / "intermediario"
        arquivo.write_text("arquivo comum", encoding="utf-8")
        con.db_path = arquivo / "stj_fts.sqlite"
        _stat_do_windows(monkeypatch, "stj_fts.sqlite")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        if modo == "offline":
            _nao_afirma_unicidade(ident)
        else:
            assert (ident["status"], ident["reason_code"]) == ("unavailable", "EVIDENCIA_INDISPONIVEL"), ident


# ---- A listagem do STJ não passa por caminho vetado ------------------------------------------------------------------


def test_a_listagem_do_stj_nunca_passa_por_caminho_vetado(tmp_path, monkeypatch, proibir_rede):
    """A listagem que escreve `prova_unicidade` é o índice local; o código atual o monta com pedidos que passam por `_obter`, e
    `_obter` recusa `/api/` antes de qualquer rede (há ainda o cache mensal e os índices anteriores à 0106, ver o CHANGELOG). Obtenção antiga de `/api/` já no índice fica oculta e conta como multiplicidade
    (cobertos acima: `ocultos` torna a listagem incompleta)."""
    from freoa_verifica.connectors.base import Unavailable
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        for url in ("https://dadosabertos.web.stj.jus.br/api/3/action/package_show?id=x",
                    "https://dadosabertos.web.stj.jus.br/dataset/api/../../api/x"):
            with pytest.raises(Unavailable) as exc:
                con._obter(url)
            assert exc.value.reason == "robots_vetado_api"
        with pytest.raises(Unavailable) as exc:
            con.listar_recursos("api/3/action")
        assert proibir_rede == []


# ---- Tripla completa em todas as evidências da confirmação de decisão ------------------------------------------------


def _recursos_json(svc, con, tmp_path, itens, urls):
    """Cada item num recurso JSON próprio (ou todos no mesmo, se `urls` repete a URL), com a obtenção no índice."""
    con.resource_dir = tmp_path / "recursos"
    con.resource_dir.mkdir(exist_ok=True)
    grupos: dict[str, list] = {}
    for item, url in zip(itens, urls, strict=True):
        grupos.setdefault(url, []).append(item)
    sha_de = {}
    for url, grupo in grupos.items():
        corpo = json.dumps(grupo).encode()
        sha_de[url] = hashlib.sha256(corpo).hexdigest()
        (con.resource_dir / f"{sha_de[url]}.json").write_bytes(corpo)
    db = sqlite3.connect(svc.home / "stj_fts.sqlite")
    for item, url in zip(itens, urls, strict=True):
        p = {**item, "_resource_sha256": sha_de[url], "_resource_kind": "json", "_resource_url": url,
             "_resource_fetched_at": QUANDO}
        db.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), item["id"]))
    db.commit()
    db.close()


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("incompleto", ["dup-1", "dup-2"])
def test_evidencia_completa_nao_mascara_outra_de_url_vazia(tmp_path, monkeypatch, politica, incompleto, proibir_rede):
    itens = [_item("dup-1", 1), _item("dup-2", 2)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        urls = ["" if i["id"] == incompleto else f"https://exemplo.invalid/dataset/r/download/{i['id']}.json" for i in itens]
        _recursos_json(svc, con, tmp_path, itens, urls)
        r = svc.verificar_citacao(CITACAO)
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("unknown", SEM_EVIDENCIA), ident
        lido = svc.obter_registro(r["run_id"])
        assert lido["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_dois_julgados_do_mesmo_recurso_compartilham_a_tripla_e_seguem_verified(tmp_path, monkeypatch, politica,
                                                                                            proibir_rede):
    itens = [_item("dup-1", 1), _item("dup-2", 2)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        url = "https://exemplo.invalid/dataset/r/download/mensal.json"
        _recursos_json(svc, con, tmp_path, itens, [url, url])
        r = svc.verificar_citacao(CITACAO)
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert len(ident["evidence"]) == 2 and {e["url"] for e in ident["evidence"]} == {url}
        lido = svc.obter_registro(r["run_id"])
        assert lido["estado"]["identity"] == {"status": "verified", "reason_code": MAIS_DE_UM}
        assert proibir_rede == []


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
def test_uma_evidencia_incompleta_em_qualquer_posicao_barra_os_dois_codigos(tmp_path, monkeypatch, politica, modo, status,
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
def test_lista_vazia_de_evidencias_nao_confirma_decisao(tmp_path, monkeypatch, politica, modo, status):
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
def test_controle_tres_evidencias_completas_iguais_gravam_um_so_compromisso(tmp_path, monkeypatch, politica, modo):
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
