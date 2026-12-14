"""0106 × 0112, rodada 11 da revisão do #149 (B5.3, B5.5, B5.6, concorrência, A21, A24, A25). Funções novas; auxiliares de
`test_stj_portal_0106_unicidade.py`, `test_stj_portal_0106_unicidade_r10.py` e `test_unicidade_do_julgado.py`.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from freoa_verifica.connectors.base import Candidate
from freoa_verifica.connectors import stj as stj_mod
from tests.test_stj_portal_0106_unicidade import (
    CITACAO, POLITICAS, _acrescentar_ao_indice, _item, _nao_afirma_unicidade, _provas, _vetar_obtencao_do_espelho, _vetar_vinculo_local,
)
from tests.test_stj_portal_0106_unicidade_r10 import _a_com_prova, _remover_do_indice, _vetar_inteiro_teor
from tests.test_unicidade_do_julgado import (
    CONFIRMADA, MAIS_DE_UM, SPECS, _Tcu, _carregar_stj, _gravar_consultas, _montar,
)

CHAVE = {"classe": "REsp", "numero": "1234567", "uf": "SP"}


def _b_pela_descricao(**extra):
    """Documento B cuja classe só está em `descricaoClasse` (o parser a aceita)."""
    return _item("dup-2", 2, siglaClasse="", descricaoClasse="REsp", **extra)


# -------------------------------------------------------------------------------------------------------------- B5.3
def test_b5_3_classe_pela_descricao_conta_na_listagem_e_no_oculto(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _b_pela_descricao()])
    with svc:
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1", "dup-2"], "ocultos": 0, "completa": True}
        _vetar_obtencao_do_espelho(svc, "dup-2")
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1"], "ocultos": 1, "completa": False}


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("prova_antes", [False, True])
def test_b5_3_espelho_vetado_com_classe_na_descricao_nao_sustenta_prova(tmp_path, monkeypatch, politica, prova_antes, proibir_rede):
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


# -------------------------------------------------------------------------------------------------------------- B5.5
def _indice_com_colisao_de_numero_de_registro(svc):
    """B (classe diferente, fora da listagem) é anterior no índice e tem `numeroRegistro` igual ao id documental de A."""
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    b = {**_item("dup-2", 2), "siglaClasse": "AgInt no REsp", "numeroRegistro": "dup-1"}
    con.execute("INSERT INTO fts_stj(rowid,key,title,ementa,organ,decision_date,class_name,payload) VALUES (0,?,?,?,?,?,?,?)",
                ("dup-2", "AgInt 1234567", "ementa dup-2", b["nomeOrgaoJulgador"], b["dataDecisao"], "AgInt no REsp", json.dumps(b)))
    con.commit()
    con.close()


def test_b5_5_acerto_documental_nao_aceita_numero_de_registro_alternativo(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _indice_com_colisao_de_numero_de_registro(svc)
        lst: dict = {}
        cand = con.resolve(CHAVE, listagem=lst)
        assert lst["acertos"] == ["dup-1"] and lst["documento"] == "dup-1"
        assert cand is not None and cand.key == "dup-1"  # antes: devolvia o documento com `numeroRegistro` igual
        assert con.resolve({"documento": "dup-1"}).key == "dup-1"


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_5_candidato_diferente_do_documento_listado_nao_grava_prova(tmp_path, monkeypatch, politica, proibir_rede):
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


# -------------------------------------------------------------------------------------------------------------- B5.6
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
def test_b5_6_indice_ilegivel_nao_levanta_nem_sustenta_prova(tmp_path, monkeypatch, politica, como, prova_antes, modo, proibir_rede):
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
def test_b5_6_indice_ausente_e_a_excecao_deliberada_e_a_prova_vale(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        (svc.home / "stj_fts.sqlite").unlink()
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)


# ------------------------------------------------------------------------------------------------------ concorrência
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


# ------------------------------------------------------------------------------------------------------------ A21
@pytest.mark.parametrize("politica", POLITICAS)
def test_a21_inteiro_teor_vetado_e_substituido_pela_recoleta_permitida_devolve_a_multipla(tmp_path, monkeypatch, politica,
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


# ------------------------------------------------------------------------------------------------------------ A25
@pytest.mark.parametrize("politica", POLITICAS)
def test_a25_prova_de_a_com_b_de_inteiro_teor_vetado_e_indice_so_com_a(tmp_path, monkeypatch, politica, proibir_rede):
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
def test_a25_prova_de_a_nao_vale_quando_o_indice_lista_so_outro_julgado_permitido(tmp_path, monkeypatch, politica):
    """Índice completo e sem oculto, mas com outro julgado: só a comparação dos acertos permitidos impede."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _remover_do_indice(svc, "dup-1")
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])


@pytest.mark.parametrize("politica", POLITICAS)
def test_a25_a_fonte_lista_so_b_corrigido_para_sp_e_a_prova_nao_vai_para_a(tmp_path, monkeypatch, politica, proibir_rede):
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


# --------------------------------------------------------------------------------------------------------- A24 (TCU)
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
def test_a24_tcu_com_listagem_completa_grava_prova_so_sem_julgado_local_vetado(tmp_path, monkeypatch, politica, veto):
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


# ------------------------------------------------------------------------------------------------------------ A25 (offline)
@pytest.mark.parametrize("politica", POLITICAS)
def test_a25_offline_a_conferencia_do_indice_nao_chama_o_conector(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _a_com_prova(svc, con)
        monkeypatch.setenv("FV_OFFLINE", "1")
        _gravar_consultas(monkeypatch, con)
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA)
        assert con.consultas == [], con.consultas


# ------------------------------------------------------------------------------------------------------------ A26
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
def test_a26_candidato_ou_parser_divergentes_do_documento_listado_nao_gravam_prova(tmp_path, monkeypatch, politica, como):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        # isolado da conferência do índice local: só o confronto documento/candidato/parser pode impedir a prova
        monkeypatch.setattr(svc, "_indice_local_compativel", lambda key, row: True)
        _triplo(monkeypatch, con, como)
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] != "verified"
        assert _provas(svc) == 0


# ------------------------------------------------------------------------------------------------------------ B5.7
def _recoleta_parcial_de_b(svc, con, faltando, doc_id="dup-2", capturar=True):
    """B (ementa permitida, inteiro teor vetado) recebe uma recoleta permitida sem classe, sem número, ou completa."""
    idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
    (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key=?", (doc_id,)).fetchone()
    p = {**json.loads(payload), "ementa": f"ementa nova de {doc_id}"}
    if faltando == "classe":
        p.pop("siglaClasse", None)
    elif faltando == "numero":
        p.pop("numeroProcesso", None)
    elif faltando == "sigla":  # só a descrição por extenso, que o normalizador não equipara à sigla
        p.pop("siglaClasse", None)
        p["descricaoClasse"] = "RECURSO ESPECIAL"
    elif faltando == "sigla_branca":
        p["siglaClasse"] = "   "
        p["descricaoClasse"] = "RECURSO ESPECIAL"
    elif faltando in ("campos_so_do_api", "numero_e_campos", "classe_numero_e_campos"):
        if faltando != "campos_so_do_api":
            p.pop("numeroProcesso", None)
        if faltando == "classe_numero_e_campos":
            p.pop("siglaClasse", None)
        for campo in ("siglaUF", "dataDecisao", "nomeOrgaoJulgador", "ministroRelator", "dataPublicacao"):
            p.pop(campo, None)
    elif faltando == "corrigida_depois":
        p.update(siglaUF="RJ", dataDecisao="20200105", ministroRelator="Relator corrigido")
    elif faltando == "data_corrigida":
        p["dataDecisao"] = "20200105"
    idx.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), doc_id))
    idx.commit()
    idx.close()
    resultado = svc._index_candidate_juris(con, con.resolve({"key": doc_id}))
    if capturar:
        assert resultado["capture_id"]


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("faltando", ["classe", "numero", "sigla", "sigla_branca"])
@pytest.mark.parametrize("prova_antes", [False, True])
def test_b5_7_recoleta_parcial_nao_apaga_o_julgado_vetado_do_identificador(tmp_path, monkeypatch, politica, faltando, prova_antes,
                                                                          proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        if prova_antes:
            _a_com_prova(svc, con)
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-1", "dup-2")
        antes = svc.conn.execute("SELECT class, number FROM decision WHERE official_id='dup-2'").fetchone()
        _vetar_inteiro_teor(svc, "dup-2")
        _recoleta_parcial_de_b(svc, con, faltando)
        assert tuple(svc.conn.execute("SELECT class, number FROM decision WHERE official_id='dup-2'").fetchone()) == tuple(antes)
        assert svc._decisao_vetada(svc.conn.execute("SELECT id FROM decision WHERE official_id='dup-2'").fetchone()[0])
        monkeypatch.setenv("FV_OFFLINE", "1")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        monkeypatch.delenv("FV_OFFLINE")
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])
        monkeypatch.setenv("FV_OFFLINE", "1")
        r = svc.verificar_citacao(CITACAO)
        _nao_afirma_unicidade(r["identity"])
        assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_7_controle_recoleta_permitida_que_libera_a_decisao_traz_a_identidade_nova(tmp_path, monkeypatch, politica):
    """Só o vínculo da ementa estava vetado: a recoleta permitida o substitui, libera B e escreve a identidade da captura."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        _recoleta_parcial_de_b(svc, con, "data_corrigida")
        assert svc.conn.execute("SELECT judgment_date FROM decision WHERE official_id='dup-2'").fetchone()[0] == "2020-01-05"


# ------------------------------------------------------------------------------------------------------------ B5.8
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
def test_b5_8_falha_ao_consultar_o_estado_do_indice_nao_levanta_nem_vale_como_ausente(tmp_path, monkeypatch, politica, como,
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


# ------------------------------------------------------------------------------------------------------------ B5.10
CAMPOS_DO_API = ("uf", "judgment_date", "organ", "rapporteur", "publication_date")


def _datada(svc, data="j. 02/01/2020"):
    """`verificar_texto` é quem lê a data do julgamento ao lado da citação (e a repassa à confirmação)."""
    return svc.verificar_texto(f"REsp 1234567/SP, do STJ, {data}.")["citacoes"][0]["verificacao"]


def _b_com_campos_so_do_api_id(doc_id, **extra):
    return _item(doc_id, 2, ministroRelator="Relator do api", dataPublicacao="20200110", **extra)


def _b_com_campos_so_do_api(**extra):
    return _b_com_campos_so_do_api_id("dup-2", **extra)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("omitido", ["campos_so_do_api", "numero_e_campos"])
@pytest.mark.parametrize("depois", [False, True])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_10_campo_so_do_recibo_vetado_nao_sustenta_confirmacao_datada(tmp_path, monkeypatch, politica, omitido, depois, modo,
                                                                         proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_b_com_campos_so_do_api()])
    with svc:
        _carregar_stj(svc, con, "dup-2")
        assert _datada(svc)["identity"]["reason_code"] == CONFIRMADA  # controle: antes do veto
        assert _datada(svc, "j. 09/01/2020")["identity"]["status"] != "verified"  # a data conta
        _vetar_vinculo_local(svc, "dup-2")
        _recoleta_parcial_de_b(svc, con, omitido)  # a captura permitida substitui o último vínculo vetado
        linha = svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()
        assert not svc._decisao_vetada(linha["id"])
        assert [linha[c] for c in CAMPOS_DO_API] == [None] * 5
        assert linha["number"] == "1234567"  # classe e número não estabelecidos pela captura ficam os gravados
        if depois:  # a fonte corrige UF, data e relator numa sincronização permitida seguinte
            _recoleta_parcial_de_b(svc, con, "corrigida_depois")
            linha = svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()
            assert linha["judgment_date"] != "2020-01-02" and linha["rapporteur"] != "Relator do api"  # nunca o antigo de `/api/`
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        r = _datada(svc)
        assert r["identity"]["status"] != "verified", r["identity"]
        assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


# ------------------------------------------------------------------------------------------------------------ B5.11
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["enotdir_simulado", "enotdir_real"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_11_componente_do_caminho_que_nao_e_diretorio_nao_e_ausencia(tmp_path, monkeypatch, politica, como, modo, proibir_rede):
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
            arquivo.write_text("arquivo comum")
            con.db_path = arquivo / "stj_fts.sqlite"
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        if modo == "offline":
            _nao_afirma_unicidade(ident)
        else:
            assert (ident["status"], ident["reason_code"]) == ("unavailable", "EVIDENCIA_INDISPONIVEL"), ident


# ------------------------------------------------------------------------------------------------------ B5.12 / B5.13
NUM_A, NUM_B = "1465063", "1465064"  # identificadores documentais numéricos


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("omitido", ["numero_e_campos", "classe_numero_e_campos"])
@pytest.mark.parametrize("prova_antes", [False, True])
def test_b5_13_liberacao_sem_classe_ou_numero_mantem_o_julgado_no_identificador(tmp_path, monkeypatch, politica, omitido,
                                                                              prova_antes, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item(NUM_A, 1)])
    with svc:
        if prova_antes:
            _carregar_stj(svc, con, NUM_A)
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        _acrescentar_ao_indice(svc, _b_com_campos_so_do_api_id(NUM_B))
        _carregar_stj(svc, con, NUM_A, NUM_B)
        antes = tuple(svc.conn.execute("SELECT class, number FROM decision WHERE official_id=?", (NUM_B,)).fetchone())
        _vetar_vinculo_local(svc, NUM_B)  # o único vínculo de B (a ementa) é vetado e a recoleta permitida o substitui
        _recoleta_parcial_de_b(svc, con, "numero_e_campos" if omitido == "numero_e_campos" else "classe_numero_e_campos", NUM_B)
        linha = svc.conn.execute("SELECT * FROM decision WHERE official_id=?", (NUM_B,)).fetchone()
        assert not svc._decisao_vetada(linha["id"]) and (linha["class"], linha["number"]) == antes
        assert [linha[c] for c in CAMPOS_DO_API] == [None] * 5
        for fase in ("offline", "online", "offline"):
            monkeypatch.setenv("FV_OFFLINE", "1") if fase == "offline" else monkeypatch.delenv("FV_OFFLINE", raising=False)
            r = svc.verificar_citacao(CITACAO)
            assert r["identity"]["reason_code"] != CONFIRMADA, (fase, r["identity"])
            assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "unverified_marker"
            assert r["identity"]["status"] != "verified" or r["identity"]["reason_code"] == MAIS_DE_UM
        # citação datada pelo número do documento: a data só vinha do recibo vetado
        d = svc.verificar_texto(f"REsp {NUM_B}/SP, do STJ, j. 02/01/2020.")["citacoes"][0]["verificacao"]
        assert d["identity"]["status"] != "verified", d["identity"]
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_12_falha_na_reescrita_da_identidade_desfaz_a_troca_do_vinculo_vetado(tmp_path, monkeypatch, politica):
    """Um autorizador nega só o UPDATE de `decision.number`: a troca do último vínculo vetado e a reescrita são uma unidade,
    então a decisão segue vetada com o vínculo antigo e a identidade antiga, também depois de reabrir o banco."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_b_com_campos_so_do_api_id("dup-2")])
    with svc:
        _carregar_stj(svc, con, "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        antes = tuple(svc.conn.execute("SELECT judgment_date, number FROM decision WHERE official_id='dup-2'").fetchone())

        def autorizador(acao, arg1, arg2, banco, origem):
            return sqlite3.SQLITE_DENY if (acao == sqlite3.SQLITE_UPDATE and arg1 == "decision" and arg2 == "number") else sqlite3.SQLITE_OK
        svc.conn.set_authorizer(autorizador)
        try:
            _recoleta_parcial_de_b(svc, con, "numero_e_campos", "dup-2", capturar=False)
        finally:
            svc.conn.set_authorizer(None)
        home = svc.home
    from freoa_verifica.service import Verifica
    novo = Verifica(home)
    with novo:
        linha = novo.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()
        assert (linha["judgment_date"], linha["number"]) == antes
        assert novo._decisao_vetada(linha["id"])
        monkeypatch.setenv("FV_OFFLINE", "1")
        d = novo.verificar_texto("REsp 1234567/SP, do STJ, j. 02/01/2020.")["citacoes"][0]["verificacao"]
        assert d["identity"]["status"] != "verified", d["identity"]
