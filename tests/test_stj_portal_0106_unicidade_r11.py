"""0106 × 0112, rodada 11 da revisão do #149 (B5.3, B5.5, B5.6, concorrência, A21, A24, A25). Funções novas; auxiliares de
`test_stj_portal_0106_unicidade.py`, `test_stj_portal_0106_unicidade_r10.py` e `test_unicidade_do_julgado.py`.
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from freoa_verifica.connectors.base import Candidate
from freoa_verifica.connectors import stj as stj_mod
from freoa_verifica.service import Verifica
from tests.test_stj_portal_0106_unicidade import (
    CITACAO, NAO_DEMONSTRADA, POLITICAS, _acrescentar_ao_indice, _item, _nao_afirma_unicidade, _provas, _vetar_obtencao_do_espelho, _vetar_vinculo_local,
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
    elif faltando == "sem_classe_com_especie_e_orgao":  # rejeitada, mas traz espécie e órgão novos
        p.pop("siglaClasse", None)
        p.update(tipoDeDecisao="DECISÃO MONOCRÁTICA", nomeOrgaoJulgador="Segunda Turma")
    elif faltando == "sem_data":  # estabelece classe e número, mas omite a data
        p.pop("dataDecisao", None)
    elif faltando == "data_corrigida":
        p.update(dataDecisao="20200105", numeroProcesso="1234567", siglaClasse="REsp")  # estabelece classe e número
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
def _datada(svc, data="j. 02/01/2020"):
    """`verificar_texto` é quem lê a data do julgamento ao lado da citação (e a repassa à confirmação)."""
    return svc.verificar_texto(f"REsp 1234567/SP, do STJ, {data}.")["citacoes"][0]["verificacao"]


def _b_com_campos_so_do_api_id(doc_id, **extra):
    return _item(doc_id, 2, ministroRelator="Relator do api", dataPublicacao="20200110", **extra)


def _b_com_campos_so_do_api(**extra):
    return _b_com_campos_so_do_api_id("dup-2", **extra)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("omitido", ["campos_so_do_api"])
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
        gravada = tuple(svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone())
        _recoleta_parcial_de_b(svc, con, omitido)  # sem a data que a identidade gravada tem (B5.18): não libera
        linha = svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()
        assert svc._decisao_vetada(linha["id"]) and tuple(linha) == gravada  # segue vetada, identidade intacta
        if depois:  # a fonte corrige UF, data e relator numa sincronização permitida seguinte: aí libera, com a captura inteira
            _recoleta_parcial_de_b(svc, con, "corrigida_depois")
            linha = svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()
            assert not svc._decisao_vetada(linha["id"])
            assert linha["judgment_date"] == "2020-01-05" and linha["rapporteur"] == "Relator corrigido"  # nunca o antigo de `/api/`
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


def _estado_da_decisao(svc, doc_id):
    return tuple(svc.conn.execute("SELECT class, number, uf, judgment_date, organ, rapporteur, publication_date "
                                  "FROM decision WHERE official_id=?", (doc_id,)).fetchone())


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("omitido", ["numero_e_campos", "classe_numero_e_campos"])
@pytest.mark.parametrize("prova_antes", [False, True])
def test_b5_13_captura_sem_classe_ou_numero_nao_libera_e_o_julgado_segue_vetado_e_contado(tmp_path, monkeypatch, politica, omitido,
                                                                                         prova_antes, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item(NUM_A, 1)])
    with svc:
        if prova_antes:
            _carregar_stj(svc, con, NUM_A)
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        _acrescentar_ao_indice(svc, _b_com_campos_so_do_api_id(NUM_B))
        _carregar_stj(svc, con, NUM_A, NUM_B)
        antes = _estado_da_decisao(svc, NUM_B)
        _vetar_vinculo_local(svc, NUM_B)
        _recoleta_parcial_de_b(svc, con, omitido, NUM_B)
        linha = svc.conn.execute("SELECT id FROM decision WHERE official_id=?", (NUM_B,)).fetchone()
        assert svc._decisao_vetada(linha["id"]) and _estado_da_decisao(svc, NUM_B) == antes  # segue vetada, identidade intacta
        assert svc.conn.execute("SELECT COUNT(*) FROM decision_document dd JOIN capture c ON c.id=dd.capture_id "
                                "WHERE dd.decision_id=? AND c.url=?", (linha["id"], f"local://stj/{NUM_B}")).fetchone()[0] == 1
        for fase in ("offline", "online", "offline"):
            monkeypatch.setenv("FV_OFFLINE", "1") if fase == "offline" else monkeypatch.delenv("FV_OFFLINE", raising=False)
            r = svc.verificar_citacao(CITACAO)
            _nao_afirma_unicidade(r["identity"])  # B vetada conta: A não é singular
            assert svc.obter_registro(r["run_id"])["estado"]["identity"]["status"] != "verified"
        d = svc.verificar_texto(f"REsp {NUM_B}/SP, do STJ, j. 02/01/2020.")["citacoes"][0]["verificacao"]
        assert d["identity"]["status"] != "verified", d["identity"]
        assert proibir_rede == []


# ------------------------------------------------------------------------------------------------------------ B5.14
CASOS_B5_14 = {  # captura que tentaria liberar B: o que ela traz no lugar do estabelecido (REsp 1234567)
    "sem_numero_mesmo_registro": lambda p: p.pop("numeroProcesso"),
    "sem_numero_outro_registro": lambda p: (p.pop("numeroProcesso"), p.update(numeroRegistro="999999999999")),
    "classe_nova_sem_numero": lambda p: (p.pop("numeroProcesso"), p.update(siglaClasse="AgInt no REsp")),
    "numero_novo_sem_classe": lambda p: (p.pop("siglaClasse"), p.update(numeroProcesso="7654321", descricaoClasse="  ")),
}


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("caso", sorted(CASOS_B5_14))
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_14_identificador_nao_estabelecido_pela_captura_nunca_vira_confirmacao_publica(tmp_path, monkeypatch, politica, caso,
                                                                                         modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item(NUM_A, 1)])
    with svc:
        _acrescentar_ao_indice(svc, _b_com_campos_so_do_api_id(NUM_B))
        _carregar_stj(svc, con, NUM_A, NUM_B)
        antes = _estado_da_decisao(svc, NUM_B)
        _vetar_vinculo_local(svc, NUM_B)
        idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
        (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key=?", (NUM_B,)).fetchone()
        p = {**json.loads(payload), "dataDecisao": "20240923"}
        CASOS_B5_14[caso](p)
        idx.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), NUM_B))
        idx.commit()
        idx.close()
        assert svc._index_candidate_juris(con, con.resolve({"key": NUM_B}))["capture_id"]
        assert _estado_da_decisao(svc, NUM_B) == antes
        assert svc._decisao_vetada(svc.conn.execute("SELECT id FROM decision WHERE official_id=?", (NUM_B,)).fetchone()[0])
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        for citacao in ("REsp 1234567/SP, do STJ, j. 23/09/2024.", "REsp 7654321/SP, do STJ, j. 23/09/2024.",
                        "AgInt no REsp 1234567/SP, do STJ, j. 23/09/2024.", "AgInt no REsp 7654321/SP, do STJ, j. 23/09/2024."):
            d = svc.verificar_texto(citacao)["citacoes"][0]["verificacao"]
            assert d["identity"]["status"] != "verified", (citacao, d["identity"])
            assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        _nao_afirma_unicidade(svc.verificar_citacao(CITACAO)["identity"])  # nem confirmação múltipla nem singular
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_14_captura_real_que_estabelece_o_numero_novo_libera_com_a_identidade_inteira(tmp_path, monkeypatch, politica, modo,
                                                                                         proibir_rede):
    """Sequência da revisão: recibo vetado com o número 2115899; recoleta sem número (segue vetada); captura real da
    fixture (número 2115898, classe AgInt no REsp) libera e a identidade vem toda dela."""
    import pathlib
    real = next(i for i in json.loads((pathlib.Path(__file__).parent / "fixtures" / "stj_espelhos_amostra.json").read_text())
                if i["id"] == "1465063")
    antigo = {**real, "numeroProcesso": "2115899", "dataDecisao": "20240923"}
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[antigo])
    with svc:
        _carregar_stj(svc, con, "1465063")
        _vetar_vinculo_local(svc, "1465063")

        def troca(p):
            idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
            idx.execute("UPDATE fts_stj SET payload=? WHERE key='1465063'", (json.dumps(p),))
            idx.commit()
            idx.close()
            return svc._index_candidate_juris(con, con.resolve({"key": "1465063"}))
        sem_numero = {k: v for k, v in antigo.items() if k != "numeroProcesso"}
        assert troca(sem_numero)["capture_id"]
        assert svc._decisao_vetada(svc.conn.execute("SELECT id FROM decision WHERE official_id='1465063'").fetchone()[0])
        assert troca(real)["capture_id"]  # estabelece 2115898
        linha = svc.conn.execute("SELECT * FROM decision WHERE official_id='1465063'").fetchone()
        assert not svc._decisao_vetada(linha["id"]) and linha["number"] == "2115898" and linha["judgment_date"] == "2024-09-23"
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        antigo_cit = svc.verificar_texto("AgInt no REsp 2115899/SP, do STJ, j. 23/09/2024.")["citacoes"][0]["verificacao"]
        assert antigo_cit["identity"]["status"] != "verified"
        novo = svc.verificar_texto("AgInt no REsp 2115898/SP, do STJ, j. 23/09/2024.")["citacoes"][0]["verificacao"]
        assert novo["identity"]["status"] == "verified"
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
            _recoleta_parcial_de_b(svc, con, "campos_so_do_api", "dup-2", capturar=False)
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


# ------------------------------------------------------------------------------------------------------------ B5.15
def _dois_da_mesma_data(svc, con, b_vetado_como, **extra_b):
    """A e B: mesma classe, número, UF, órgão e data (02/01/2020). B ganha o veto pelo modo pedido."""
    _acrescentar_ao_indice(svc, _item("dup-2", 2, **extra_b))
    _carregar_stj(svc, con, "dup-1", "dup-2")
    if b_vetado_como == "ementa":
        _vetar_vinculo_local(svc, "dup-2")
    elif b_vetado_como == "inteiro_teor_de_snapshot":  # a mesclagem acrescenta vínculo `/api/` a quem já tinha um permitido
        _vetar_inteiro_teor(svc, "dup-2")
    elif b_vetado_como == "recoleta_parcial":
        _vetar_vinculo_local(svc, "dup-2")
        _recoleta_parcial_de_b(svc, con, "numero")  # a captura não estabelece o número: B segue vetado


def _nada_do_vetado(svc, resultado):
    texto = json.dumps(resultado)
    ids = [r[0] for r in svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                                          "WHERE d.official_id='dup-2'")]
    assert "dup-2" not in texto and not any(i in texto for i in ids), resultado


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["ementa", "inteiro_teor_de_snapshot", "recoleta_parcial"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_15_mesma_data_com_outro_julgado_vetado_nao_vira_confirmacao_singular(tmp_path, monkeypatch, politica, como, modo,
                                                                                proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _dois_da_mesma_data(svc, con, como)
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        _nada_do_vetado(svc, d["identity"])
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_15_controle_os_dois_permitidos_com_a_mesma_data_dao_a_confirmacao_multipla(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _dois_da_mesma_data(svc, con, "nenhum")
        d = _datada(svc)
        assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", MAIS_DE_UM)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("data_de_b", ["20200105", None])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_15_datas_diferentes_mantem_a_confirmacao_e_data_ausente_nao_distingue(tmp_path, monkeypatch, politica, data_de_b, modo):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _acrescentar_ao_indice(svc, _item("dup-2", 5))
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        if data_de_b is None:
            svc.conn.execute("UPDATE decision SET judgment_date=NULL WHERE official_id='dup-2'")
            svc.conn.commit()
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        if data_de_b:  # datas diferentes: a data individualiza A
            assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", CONFIRMADA), d["identity"]
        else:  # B vetado sem data: não distinguível, resposta conservadora
            _nao_afirma_unicidade(d["identity"])
            assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_15_captura_real_da_fixture_com_segundo_documento_vetado_de_mesma_data(tmp_path, monkeypatch, politica, modo):
    import pathlib
    real = next(i for i in json.loads((pathlib.Path(__file__).parent / "fixtures" / "stj_espelhos_amostra.json").read_text())
                if i["id"] == "1465063")
    b = {**real, "id": "1465064", "numeroRegistro": "202304276801"}
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[real])
    with svc:
        _acrescentar_ao_indice(svc, b)
        _carregar_stj(svc, con, "1465063", "1465064")
        _vetar_vinculo_local(svc, "1465064")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = svc.verificar_texto("AgInt no REsp 2115898, do STJ, j. 23/09/2024.")["citacoes"][0]["verificacao"]
        assert d["identity"]["status"] != "verified", d["identity"]
        assert d["identity"]["reason_code"] == NAO_DEMONSTRADA
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"


# ------------------------------------------------------------------------------------------------ listagem do veto (A)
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


# ------------------------------------------------------------------------------------------------------------ A33 / A36
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("rejeitada", ["numero", "sem_classe_com_especie_e_orgao"])  # A37: a 2ª muda espécie e órgão
def test_a33_a36_captura_rejeitada_nao_altera_a_linha_nem_o_historico_e_a_recoleta_completa_libera(tmp_path, monkeypatch, politica,
                                                                                                  rejeitada):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        linha_antes = tuple(svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone())
        historico_antes = svc.conn.execute("SELECT COUNT(*) FROM decision_document_historico").fetchone()[0]
        for _ in range(2):  # a recoleta rejeitada repetida (mesmo conteúdo) não muda nada
            _recoleta_parcial_de_b(svc, con, rejeitada)
            assert tuple(svc.conn.execute("SELECT * FROM decision WHERE official_id='dup-2'").fetchone()) == linha_antes
            assert svc.conn.execute("SELECT COUNT(*) FROM decision_document_historico").fetchone()[0] == historico_antes
        did = svc.conn.execute("SELECT id FROM decision WHERE official_id='dup-2'").fetchone()[0]
        textos = [r[0] or "" for r in svc.conn.execute("SELECT text FROM decision_document WHERE decision_id=?", (did,))]
        assert not any("nova de dup-2" in t for t in textos)  # o documento permitido não virou vínculo
        assert svc._decisao_vetada(did)
        _recoleta_parcial_de_b(svc, con, "data_corrigida")  # completa: libera
        assert not svc._decisao_vetada(did)


# ------------------------------------------------------------------------------------------------------------ B5.16
def _recibo_legado_do_recurso(svc, doc_id, corpo, tmp_path):
    """Snapshot de um home legado com o recibo de `/api/` do MESMO recurso mensal (mesmos bytes e instante da obtenção do
    índice): é mesclado ao destino pela instalação, que marca o recibo (migração 022)."""
    from freoa_verifica.service import Verifica
    from freoa_verifica.snapshot import export_snapshot, install_snapshot
    import hashlib
    from freoa_verifica.store import repo
    from freoa_verifica.transport import Response
    idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
    (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key=?", (doc_id,)).fetchone()
    idx.close()
    p = json.loads(payload)
    assert hashlib.sha256(corpo).hexdigest() == p["_resource_sha256"]
    api = "https://dadosabertos.web.stj.jus.br/api/3/action/resource_show?id=compartilhado"
    (tmp_path / "origem").mkdir()
    with Verifica(tmp_path / "origem") as origem:
        origem.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
        repo.save_capture(origem.conn, Response(api, api, 200, {"content-type": "application/json"}, corpo, p["_resource_sha256"],
                                                p["_resource_fetched_at"], [], "application/json"), "stj", home=origem.home)
        origem.conn.execute("DELETE FROM capture_marca")  # recibo legado, anterior à marca
        origem.conn.commit()
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
    assert install_snapshot(svc, pacote, aceitar_nao_vinculado=True)["status"] == "ok"


def _estado_b5_16(tmp_path, monkeypatch, politica, a, b, c):
    """A num recurso mensal permitido; B e C noutro (compartilhado); o recibo `/api/` desse recurso é mesclado por snapshot, sem
    recibo permitido do mesmo recurso (índice montado sem recibo, como por conector anterior). Nenhum julgado no acervo. Tudo pelo sync real do conector, a exportação e a instalação: nenhuma alteração manual do índice, das decisões ou dos vínculos (o auxiliar só simula o dado legado, apagando `capture_marca` da origem)."""
    from freoa_verifica.connectors.stj import StjConnector
    from freoa_verifica.service import Verifica
    from tests import stj_portal_helper as ph
    por_mes = {"20260930.json": [a], "20260831.json": [b, c], "20260731.json": []}

    def conteudo(url, **kw):
        if "/download/" not in url:
            return ph.resposta(url, ph.pagina_sintetica(), "text/html")
        return ph.resposta(url, json.dumps(por_mes[url.rsplit("/", 1)[-1]]).encode(), "application/json")

    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=conteudo)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setenv("FV_REGISTRO", politica)
    svc = Verifica(tmp_path / "home")
    con = svc._get("stj")
    assert isinstance(con, StjConnector)
    assert con.sync(orgaos=[ph.CONJUNTO], precedentes=False) == 3
    assert not svc.conn.execute("SELECT 1 FROM decision").fetchall()  # nenhum julgado no acervo: só o índice
    assert not svc.conn.execute("SELECT 1 FROM capture").fetchall()  # e nenhum recibo permitido do recurso
    _recibo_legado_do_recurso(svc, b["id"], json.dumps(por_mes["20260831.json"]).encode(), tmp_path)
    return svc, con


VARIANTES_B5_16 = {
    "mesma_data": ({}, "unknown"), "data_nula": ({"dataDecisao": None}, "unknown"),
    "data_diferente": ({"dataDecisao": "20200105"}, "verified"), "uf_incompativel": ({"siglaUF": "RJ"}, "verified"),
}


def _b5_16_confere(svc, d, esperado):
    if esperado == "unknown":
        _nao_afirma_unicidade(d["identity"])
        assert "dup-2" not in json.dumps(d["identity"]) and "1465064" not in json.dumps(d["identity"])
    else:
        assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", CONFIRMADA), d["identity"]
    assert (svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] == "verified") == (esperado == "verified")
    assert _provas(svc) == 0


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("variante", sorted(VARIANTES_B5_16))
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_16_espelho_vetado_so_no_indice_conta_na_confirmacao_datada(tmp_path, monkeypatch, politica, variante, modo, proibir_rede):
    extra, esperado = VARIANTES_B5_16[variante]
    c = {**_item("dup-3", 3), "numeroProcesso": "7654321"}  # outro processo, no recurso compartilhado
    svc, con = _estado_b5_16(tmp_path, monkeypatch, politica, _item("dup-1", 2), _item("dup-2", 2, **extra), c)
    with svc:
        # o espelho B está oculto só no índice, sem linha em `decision`; A ainda não está no acervo
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1"], "ocultos": 1, "completa": False}
        assert not svc.conn.execute("SELECT 1 FROM decision WHERE official_id IN ('dup-1','dup-2')").fetchall()
        if modo == "offline":  # primeiro online (incorpora A), depois offline
            _b5_16_confere(svc, _datada(svc), esperado)
            monkeypatch.setenv("FV_OFFLINE", "1")
        _b5_16_confere(svc, _datada(svc), esperado)
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_16_captura_real_da_fixture_com_segundo_espelho_oculto_so_no_indice(tmp_path, monkeypatch, politica, modo, proibir_rede):
    import pathlib
    real = next(i for i in json.loads((pathlib.Path(__file__).parent / "fixtures" / "stj_espelhos_amostra.json").read_text())
                if i["id"] == "1465063")
    b = {**real, "id": "1465064", "numeroRegistro": "202304276801"}
    c = {**real, "id": "1465065", "numeroRegistro": "202304276802", "numeroProcesso": "7654321"}
    svc, con = _estado_b5_16(tmp_path, monkeypatch, politica, real, b, c)
    with svc:
        if modo == "offline":
            svc.verificar_texto("AgInt no REsp 2115898, do STJ, j. 23/09/2024.")
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = svc.verificar_texto("AgInt no REsp 2115898, do STJ, j. 23/09/2024.")["citacoes"][0]["verificacao"]
        _nao_afirma_unicidade(d["identity"])
        assert "1465064" not in json.dumps(d["identity"])
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


# -------------------------------------------------------------------------------------------------------------------- A38
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("prova_antes", [False, True])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_a38_linha_do_indice_com_a_propria_url_de_recurso_em_api_e_vetada_sem_recibo(tmp_path, monkeypatch, politica, prova_antes, modo,
                                                                                    proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        if prova_antes:
            _a_com_prova(svc, con)
        legado = _item("dup-2", 2, _resource_url="https://dadosabertos.web.stj.jus.br/api/3/action/x/dup-2.json",
                       _resource_sha256="0" * 64, _resource_fetched_at="2026-12-11T12:00:00+00:00")
        _acrescentar_ao_indice(svc, legado)
        assert not svc.conn.execute("SELECT 1 FROM capture").fetchall() or prova_antes  # nenhum recibo da linha legada
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1"], "ocultos": 1, "completa": False}
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        r = svc.verificar_citacao(CITACAO)
        if modo == "offline" and not prova_antes:  # A nem está no acervo: não confirmada, e nunca verificada
            assert (r["identity"]["status"], r["identity"]["reason_code"]) == ("unknown", "NAO_CONFIRMADO_NO_ACERVO")
        else:
            _nao_afirma_unicidade(r["identity"])
        assert "dup-2" not in json.dumps(r["identity"])
        if not prova_antes:
            assert _provas(svc) == 0
        assert proibir_rede == []


# ------------------------------------------------------------------------------------------------------------ B5.17 / A42
def _portal_de_meses(monkeypatch, tmp_path, por_mes):
    from tests import stj_portal_helper as ph

    def conteudo(url, **kw):
        if "/download/" not in url:
            return ph.resposta(url, ph.pagina_sintetica(), "text/html")
        return ph.resposta(url, json.dumps(por_mes[url.rsplit("/", 1)[-1]]).encode(), "application/json")

    ph.instalar(monkeypatch, tmp_path, conteudo=conteudo)


def _estado_b5_17(tmp_path, monkeypatch, politica, antigo, como="recibo", *, dia_b=5, antes=None, prova_antes=False, origem_sintetica=False):
    """O destino tem no índice um recurso mensal ANTIGO com `antigo` (sem data) e C; a origem, de outro recurso mensal
    permitido, incorpora A (02/01) e B (05/01) ao acervo e leva o recibo legado de `/api/` do recurso antigo. O snapshot
    instalado deixa A e B permitidos em `decision`, com a versão antiga do índice oculta. `como="url_api"`: a versão antiga é
    uma linha do índice cuja própria URL de recurso é `/api/`, sem recibo. `antes(origem, conector)` roda na origem antes do
    snapshot (B5.18: veto de B e recoleta sem data); `prova_antes` grava no destino uma prova legítima de unicidade de A
    ANTES de a entrada do índice ser substituída pela versão antiga sem data. `origem_sintetica`: a origem tem índice
    sintético (`_montar`), para que a recoleta de `antes` possa editar o payload que o conector resolve."""
    import hashlib
    from freoa_verifica.service import Verifica
    from freoa_verifica.snapshot import export_snapshot, install_snapshot
    from freoa_verifica.store import repo
    from freoa_verifica.transport import Response
    from tests import stj_portal_helper as ph
    c = {**_item("dup-3", 3), "numeroProcesso": "7654321"}
    antigo_bytes = json.dumps([antigo, c] if como == "recibo" else [c]).encode()
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setenv("FV_REGISTRO", politica)
    _portal_de_meses(monkeypatch, tmp_path / "portao-d", {"20260930.json": [], "20260831.json": json.loads(antigo_bytes),
                                                           "20260731.json": []})
    svc = Verifica(tmp_path / "home")
    con = svc._get("stj")
    if prova_antes:  # A sozinho (com data) no índice: a prova legítima de unicidade nasce aqui
        _portal_de_meses(monkeypatch, tmp_path / "portao-p", {"20260930.json": [], "20260831.json": [_item("dup-1", 2), c],
                                                               "20260731.json": []})
        assert con.sync(orgaos=[ph.CONJUNTO], precedentes=False) > 0
        assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA and _provas(svc) == 1
        _portal_de_meses(monkeypatch, tmp_path / "portao-d", {"20260930.json": [], "20260831.json": json.loads(antigo_bytes),
                                                               "20260731.json": []})
    assert con.sync(orgaos=[ph.CONJUNTO], precedentes=False) > 0
    if como == "url_api":
        _acrescentar_ao_indice(svc, {**antigo, "_resource_url": "https://dadosabertos.web.stj.jus.br/api/3/action/x/antigo.json",
                                     "_resource_sha256": "0" * 64, "_resource_fetched_at": "2026-12-11T12:00:00+00:00"})
    a, b = _item("dup-1", 2), (_item("dup-2", dia_b) if dia_b else _item("dup-2", 2, dataDecisao=None))
    _portal_de_meses(monkeypatch, tmp_path / "portao-o", {"20260930.json": [a, b], "20260831.json": [], "20260731.json": []})
    (tmp_path / "origem").mkdir()
    if origem_sintetica:
        origem, co = _montar(tmp_path / "origem", monkeypatch, politica, "stj", itens_stj=[a, b])
    else:
        origem = Verifica(tmp_path / "origem")
        co = origem._get("stj")
        assert co.sync(orgaos=[ph.CONJUNTO], precedentes=False) == 2
    with origem:
        _carregar_stj(origem, co, "dup-1", "dup-2")
        if antes:
            antes(origem, co)
        if como == "recibo":
            idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
            (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key='dup-3'").fetchone()
            idx.close()
            p = json.loads(payload)
            assert hashlib.sha256(antigo_bytes).hexdigest() == p["_resource_sha256"]
            api = "https://dadosabertos.web.stj.jus.br/api/3/action/resource_show?id=antigo"
            origem.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
            repo.save_capture(origem.conn, Response(api, api, 200, {"content-type": "application/json"}, antigo_bytes,
                                                    p["_resource_sha256"], p["_resource_fetched_at"], [], "application/json"),
                              "stj", home=origem.home)
            origem.conn.execute("DELETE FROM capture_marca")  # simula o recibo legado, anterior à marca
            origem.conn.commit()
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
    assert install_snapshot(svc, pacote, aceitar_nao_vinculado=True)["status"] == "ok"
    assert sorted(r[0] for r in svc.conn.execute("SELECT official_id FROM decision")) == ["dup-1", "dup-2"]
    return svc, con


_CHAVE_SVC = SimpleNamespace(court="stj", number="1234567", class_="REsp", year=None, organ=None, uf="SP")


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["recibo", "url_api"])
@pytest.mark.parametrize("entrada_antiga", ["b", "a"])  # A42: a versão antiga oculta substitui o id de B ou o do próprio A
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_17_versao_antiga_oculta_de_julgado_permitido_nao_conta_na_confirmacao_datada(tmp_path, monkeypatch, politica, como,
                                                                                         entrada_antiga, modo, proibir_rede):
    antigo = _item("dup-2" if entrada_antiga == "b" else "dup-1", 5, dataDecisao=None)
    svc, con = _estado_b5_17(tmp_path, monkeypatch, politica, antigo, como, prova_antes=entrada_antiga == "a" and como == "recibo")
    with svc:
        assert not any(svc._decisao_vetada(r[0]) for r in svc.conn.execute("SELECT id FROM decision"))
        assert con.conferir_indice(CHAVE)["ocultos"] == 1  # a versão antiga existe, oculta, no índice
        provas = _provas(svc)
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        for data, iso, oid in (("02/01/2020", "2020-01-02", "dup-1"), ("05/01/2020", "2020-01-05", "dup-2")):
            d = _datada(svc, f"j. {data}")
            assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", CONFIRMADA), d["identity"]
            assert [r["official_id"] for r in svc._decision_evidence_rows(_CHAVE_SVC, iso)[2]] == [oid]  # o documento selecionado
            assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] == "verified"
        sem_data = svc.verificar_citacao(CITACAO)
        assert (sem_data["identity"]["status"], sem_data["identity"]["reason_code"]) == ("verified", MAIS_DE_UM), sem_data["identity"]
        assert sorted(r["official_id"] for r in svc._decision_evidence_rows(_CHAVE_SVC, None)[2]) == ["dup-1", "dup-2"]
        assert _provas(svc) == provas
        assert proibir_rede == []


# ------------------------------------------------------------------------------------------------------------ B5.18
def _ementa_de_so_em_api(svc, doc_id):
    """O único vínculo do julgado `doc_id` passa a ser um recibo real de `/api/` (marcado): dado legado simulado na origem."""
    from freoa_verifica.store import repo
    from freoa_verifica.transport import Response
    corpo = json.dumps([{"id": doc_id, "ementa": "ementa legada"}]).encode()
    api = f"https://dadosabertos.web.stj.jus.br/api/3/action/x/{doc_id}"
    svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
    cid = repo.save_capture(svc.conn, Response(api, api, 200, {"content-type": "application/json"}, corpo,
                                               __import__("hashlib").sha256(corpo).hexdigest(), "2026-12-12T00:00:00+00:00", [],
                                               "application/json"), "stj", home=svc.home)
    svc.conn.execute("UPDATE decision_document SET capture_id=? WHERE decision_id=(SELECT id FROM decision WHERE official_id=?)",
                     (cid, doc_id))
    svc.conn.commit()
    assert svc._decisao_vetada(svc.conn.execute("SELECT id FROM decision WHERE official_id=?", (doc_id,)).fetchone()[0])


def _veta_e_recolhe(svc, con, faltando, doc_id="dup-2"):
    _ementa_de_so_em_api(svc, doc_id)
    _recoleta_parcial_de_b(svc, con, faltando, doc_id=doc_id)


def _linha_de(svc, doc_id):
    return svc.conn.execute("SELECT * FROM decision WHERE official_id=?", (doc_id,)).fetchone()


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_18_liberacao_sem_a_data_que_a_identidade_tem_nao_libera_e_a_data_citada_nao_confirma_a(tmp_path, monkeypatch, politica,
                                                                                                   modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-1", "dup-2")
        assert _datada(svc)["identity"]["reason_code"] == MAIS_DE_UM  # controle: os dois permitidos e datados
        gravada = tuple(_linha_de(svc, "dup-2"))
        _ementa_de_so_em_api(svc, "dup-2")
        _recoleta_parcial_de_b(svc, con, "sem_data")  # classe e número, sem a data
        linha = _linha_de(svc, "dup-2")
        assert svc._decisao_vetada(linha["id"]) and tuple(linha) == gravada  # segue vetada, com a data que tinha
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("como", ["recibo", "url_api"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_18_destino_com_o_espelho_antigo_datado_de_b_oculto_nao_confirma_a(tmp_path, monkeypatch, politica, como, modo,
                                                                              proibir_rede):
    svc, con = _estado_b5_17(tmp_path, monkeypatch, politica, _item("dup-2", 2), como, dia_b=2, origem_sintetica=True,
                             antes=lambda o, co: _veta_e_recolhe(o, co, "sem_data"))
    with svc:
        assert svc._decisao_vetada(_linha_de(svc, "dup-2")["id"]) and _linha_de(svc, "dup-2")["judgment_date"] == "2020-01-02"
        assert con.conferir_indice(CHAVE)["ocultos"] == 1
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_18_captura_real_da_fixture_com_b_vetado_e_recoleta_sem_data(tmp_path, monkeypatch, politica, modo, proibir_rede):
    import pathlib
    real = next(i for i in json.loads((pathlib.Path(__file__).parent / "fixtures" / "stj_espelhos_amostra.json").read_text())
                if i["id"] == "1465063")
    b = {**real, "id": "1465064", "numeroRegistro": "202304276801"}
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[real])
    with svc:
        _acrescentar_ao_indice(svc, b)
        _carregar_stj(svc, con, "1465063", "1465064")
        _veta_e_recolhe(svc, con, "sem_data", doc_id="1465064")
        assert svc._decisao_vetada(_linha_de(svc, "1465064")["id"])
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = svc.verificar_texto("AgInt no REsp 2115898, do STJ, j. 23/09/2024.")["citacoes"][0]["verificacao"]
        assert d["identity"]["status"] != "verified", d["identity"]
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_18_controles_captura_com_outra_data_libera_e_identidade_sem_data_libera_sem_data(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _acrescentar_ao_indice(svc, _item("dup-3", 2, dataDecisao=None, numeroProcesso="7654321"))
        _carregar_stj(svc, con, "dup-1", "dup-2", "dup-3")
        _veta_e_recolhe(svc, con, "data_corrigida")  # traz outra data (05/01): libera, com a data da captura
        b = _linha_de(svc, "dup-2")
        assert not svc._decisao_vetada(b["id"]) and b["judgment_date"] == "2020-01-05"
        assert _datada(svc)["identity"]["reason_code"] == CONFIRMADA  # A é singular: B tem outra data
        assert _linha_de(svc, "dup-3")["judgment_date"] is None  # identidade gravada sem data
        _veta_e_recolhe(svc, con, "sem_data", doc_id="dup-3")
        c = _linha_de(svc, "dup-3")
        assert not svc._decisao_vetada(c["id"]) and c["judgment_date"] is None  # liberada sem data, como na main


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_18_decisao_permitida_sem_data_nao_neutraliza_o_espelho_oculto_datado(tmp_path, monkeypatch, politica, modo, proibir_rede):
    """B entra no acervo sem data (permitido) e o índice tem o espelho oculto de B com a data citada: sem data B não
    individualiza, então o espelho oculto ainda conta."""
    svc, con = _estado_b5_17(tmp_path, monkeypatch, politica, _item("dup-2", 2), "recibo", dia_b=None, origem_sintetica=True)
    with svc:
        assert _linha_de(svc, "dup-2")["judgment_date"] is None and not svc._decisao_vetada(_linha_de(svc, "dup-2")["id"])
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


# ------------------------------------------------------------------------------------------------------------ B5.19
# Critério único de data de julgamento: só vale a reconhecida (AAAAMMDD, AAAA-MM-DD, DD/MM/AAAA) e válida no calendário;
# valor em branco ou inválido equivale a "sem data" em todos os pontos da cadeia de unicidade.
INVALIDAS_B5_19 = ["   ", "00000000", "20200230"]
EQUIVALENTES_B5_19 = ["20200102 ", "02/01/2020", "2020-01-02"]
CAMPOS_SO_DO_API = ("siglaUF", "nomeOrgaoJulgador", "ministroRelator", "dataPublicacao")


@pytest.mark.parametrize("valor, esperado", [
    ("20200102", "2020-01-02"), (" 20200102 ", "2020-01-02"), ("2020-01-02", "2020-01-02"), ("02/01/2020", "2020-01-02"),
    ("29/02/2020", "2020-02-29"), (20200102, "2020-01-02"),
    (None, None), ("", None), ("   ", None), ("00000000", None), ("0000-00-00", None), ("20200230", None), ("2020-02-30", None),
    ("30/02/2020", None), ("2021-02-29", None), ("2020-13-01", None), ("20201301", None), ("2020010", None), ("202001022", None),
    ("2020-01-02T10:00:00", None), ("2020-01-02 lixo", None), ("2/1/2020", None), ("02-01-2020", None), ("abcdefgh", None),
    ("２０２００１０２", None),  # dígitos de outro alfabeto não são data
])
def test_b5_19_criterio_unico_de_data_valida(valor, esperado):
    from freoa_verifica.temporal import data_iso_valida
    assert data_iso_valida(valor) == esperado


def _recoleta_editada(svc, con, doc_id="dup-2", remover=(), **novos):
    """Recoleta permitida de `doc_id` (classe e número mantidos) com os campos do payload do índice editados."""
    idx = sqlite3.connect(svc.home / "stj_fts.sqlite")
    (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key=?", (doc_id,)).fetchone()
    p = {**json.loads(payload), "ementa": f"ementa nova de {doc_id}", **novos}
    for campo in remover:
        p.pop(campo, None)
    idx.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), doc_id))
    idx.commit()
    idx.close()
    assert svc._index_candidate_juris(con, con.resolve({"key": doc_id}))["capture_id"]


def _origem_b5_19(tmp_path, monkeypatch, politica, valor):
    """A e B permitidos, mesma data; B vetado por vínculo legado de `/api/`; recoleta permitida com `dataDecisao=valor`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    _acrescentar_ao_indice(svc, _item("dup-2", 2))
    _carregar_stj(svc, con, "dup-1", "dup-2")
    assert _datada(svc)["identity"]["reason_code"] == MAIS_DE_UM  # controle
    _ementa_de_so_em_api(svc, "dup-2")
    _recoleta_editada(svc, con, dataDecisao=valor)
    return svc, con


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("valor", INVALIDAS_B5_19)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_19_liberacao_com_data_invalida_na_recoleta_nao_libera_e_nao_confirma_a(tmp_path, monkeypatch, politica, valor, modo,
                                                                                  proibir_rede):
    svc, con = _origem_b5_19(tmp_path, monkeypatch, politica, valor)
    with svc:
        linha = _linha_de(svc, "dup-2")
        assert svc._decisao_vetada(linha["id"]) and linha["judgment_date"] == "2020-01-02"  # segue vetada, data intacta
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        _nada_do_vetado(svc, d)
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("valor", EQUIVALENTES_B5_19)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_19_liberacao_com_a_mesma_data_em_outra_forma_libera_normalizada_e_preserva_a_multipla(tmp_path, monkeypatch, politica,
                                                                                                 valor, modo, proibir_rede):
    svc, con = _origem_b5_19(tmp_path, monkeypatch, politica, valor)
    with svc:
        linha = _linha_de(svc, "dup-2")
        assert not svc._decisao_vetada(linha["id"]) and linha["judgment_date"] == "2020-01-02"  # normalizada, nunca a forma crua
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", MAIS_DE_UM), d["identity"]
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_19_controle_data_diferente_valida_libera_e_a_confirmacao_e_singular(tmp_path, monkeypatch, politica):
    svc, con = _origem_b5_19(tmp_path, monkeypatch, politica, "20200105")
    with svc:
        linha = _linha_de(svc, "dup-2")
        assert not svc._decisao_vetada(linha["id"]) and linha["judgment_date"] == "2020-01-05"
        assert _datada(svc)["identity"]["reason_code"] == CONFIRMADA


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("valor", INVALIDAS_B5_19)
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_19_destino_com_o_espelho_antigo_de_b_oculto_e_data_invalida_na_origem_nao_confirma_a(tmp_path, monkeypatch, politica,
                                                                                                valor, modo, proibir_rede):
    def antes(origem, co):
        _ementa_de_so_em_api(origem, "dup-2")
        _recoleta_editada(origem, co, dataDecisao=valor)

    svc, con = _estado_b5_17(tmp_path, monkeypatch, politica, _item("dup-2", 2), "recibo", dia_b=2, origem_sintetica=True, antes=antes)
    with svc:
        assert svc._decisao_vetada(_linha_de(svc, "dup-2")["id"]) and _linha_de(svc, "dup-2")["judgment_date"] == "2020-01-02"
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        _nao_afirma_unicidade(d["identity"])
        _nada_do_vetado(svc, d)
        assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("gravada, esperado", [("   ", "unknown"), ("0000-00-00", "unknown"), ("02/01/2020", MAIS_DE_UM)])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_a38_b5_19_decisao_permitida_com_data_gravada_ruim_nao_neutraliza_o_espelho_oculto(tmp_path, monkeypatch, politica, gravada,
                                                                                         esperado, modo, proibir_rede):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-1", "dup-2")
        # Linha gravada por SQL, como atalho: o caminho de gravação comum produz a linha permitida com data crua (a captura a
        # traz em outra forma). O que depende de estado legado é o espelho de `/api/` sem recibo correspondente, abaixo.
        svc.conn.execute("UPDATE decision SET judgment_date=? WHERE official_id='dup-2'", (gravada,))
        svc.conn.commit()
        idx = sqlite3.connect(svc.home / "stj_fts.sqlite")  # o espelho de B, no índice, é de obtenção em `/api/`, sem recibo
        (payload,) = idx.execute("SELECT payload FROM fts_stj WHERE key='dup-2'").fetchone()
        p = {**json.loads(payload), "_resource_url": "https://dadosabertos.web.stj.jus.br/api/3/action/x/dup-2.json",
             "_resource_sha256": "0" * 64, "_resource_fetched_at": "2026-12-11T12:00:00+00:00"}
        idx.execute("UPDATE fts_stj SET payload=? WHERE key='dup-2'", (json.dumps(p),))
        idx.commit()
        idx.close()
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        d = _datada(svc)
        if esperado == "unknown":
            _nao_afirma_unicidade(d["identity"])
            assert svc.obter_registro(d["run_id"])["estado"]["identity"]["status"] != "verified"
        else:  # a mesma data em outra forma: B permitida individualiza, e a multiplicidade se preserva
            assert (d["identity"]["status"], d["identity"]["reason_code"]) == ("verified", esperado), d["identity"]
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("valor", ["   ", "02/01/2020", "00000000", "20200230"])
@pytest.mark.parametrize("modo", ["offline", "online"])
def test_b5_16_b5_19_espelho_oculto_so_no_indice_com_data_ruim_ou_em_outra_forma_conta(tmp_path, monkeypatch, politica, valor, modo,
                                                                                      proibir_rede):
    c = {**_item("dup-3", 3), "numeroProcesso": "7654321"}
    svc, con = _estado_b5_16(tmp_path, monkeypatch, politica, _item("dup-1", 2), _item("dup-2", 2, dataDecisao=valor), c)
    with svc:
        assert con.conferir_indice(CHAVE) == {"acertos": ["dup-1"], "ocultos": 1, "completa": False}
        if modo == "offline":
            _b5_16_confere(svc, _datada(svc), "unknown")
            monkeypatch.setenv("FV_OFFLINE", "1")
        _b5_16_confere(svc, _datada(svc), "unknown")
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_19_a46_captura_que_omite_uf_orgao_relator_e_publicacao_deixa_os_quatro_nulos_e_a_multipla_se_preserva(tmp_path, monkeypatch,
                                                                                                                 politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 2)])
    with svc:
        _acrescentar_ao_indice(svc, _b_com_campos_so_do_api_id("dup-2"))
        _carregar_stj(svc, con, "dup-1", "dup-2")
        antes = _linha_de(svc, "dup-2")
        assert all(antes[c] for c in ("uf", "organ", "rapporteur", "publication_date"))  # controle: eram conhecidos
        _ementa_de_so_em_api(svc, "dup-2")
        _recoleta_editada(svc, con, remover=CAMPOS_SO_DO_API)  # classe, número e data válidos; o resto omitido
        b = _linha_de(svc, "dup-2")
        assert not svc._decisao_vetada(b["id"]) and b["judgment_date"] == "2020-01-02"
        assert [b[c] for c in ("uf", "organ", "rapporteur", "publication_date")] == [None] * 4  # nada do recibo vetado sobrevive
        assert _datada(svc)["identity"]["reason_code"] == MAIS_DE_UM


# ------------------------------------------------------------------------------------------------------- B5.19 ano
def _tcu_item(seq, colegiado, data):
    return {"key": f"ACORDAO-COMPLETO-{seq}", "numeroAcordao": "123", "anoAcordao": "2020", "dataSessao": data, "colegiado": colegiado,
            "titulo": f"Acórdão 123/2020 - {colegiado}", "sumario": f"ementa {seq}", "urlAcordao": f"https://example.invalid/{seq}"}


def _tcu_real_incorporado(tmp_path, monkeypatch, politica, itens):
    """Conector TCU REAL com a resposta da fonte sintética, incorporada pelo caminho comum (sem SQL)."""
    import hashlib
    from freoa_verifica.connectors import tcu as tcu_mod
    from freoa_verifica.transport import Response
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setenv("FV_REGISTRO", politica)
    corpo = json.dumps(itens).encode()
    url = "https://dados-abertos.apps.tcu.gov.br/api/acordao/recupera-acordaos"
    resp = Response(url, url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), "2026-01-01T00:00:00+00:00", [], "application/json")
    monkeypatch.setattr(tcu_mod, "connector_fetch", lambda *a, **k: resp)
    svc = Verifica(tmp_path)
    con = svc._get("tcu")
    for cand in con.search("", quantidade=len(itens)):
        assert svc._index_candidate_juris(con, cand)["capture_id"]
    return svc


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("data, esperado", [(None, "unknown"), ("30/02/2020", "unknown"), ("02/01/2020 extra", "unknown"),
                                            ("29/02/2020", "verified")])
def test_b5_19_ano_data_invalida_nao_estabelece_o_ano_da_citacao(tmp_path, monkeypatch, politica, data, esperado, proibir_rede):
    svc = _tcu_real_incorporado(tmp_path, monkeypatch, politica, [_tcu_item(1, "Plenário", data)])
    with svc:
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao("Acórdão 123/2020 - Plenário")["identity"]
        assert ident["status"] == esperado, ident
        if esperado == "verified":
            assert ident["reason_code"] == CONFIRMADA, ident
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("data, esperado", [(None, NAO_DEMONSTRADA), ("30/02/2020", NAO_DEMONSTRADA),
                                            ("02/01/2020 extra", NAO_DEMONSTRADA), ("29/02/2020", MAIS_DE_UM)])
def test_b5_19_ano_data_invalida_nao_conta_como_outro_julgado_do_ano_sem_colegiado(tmp_path, monkeypatch, politica, data, esperado,
                                                                                   proibir_rede):
    svc = _tcu_real_incorporado(tmp_path, monkeypatch, politica, [_tcu_item(1, "Plenário", data), _tcu_item(2, "1ª Câmara", "02/01/2020")])
    with svc:
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao("Acórdão 123/2020")["identity"]
        assert ident["reason_code"] == esperado, ident
        assert ident["status"] == ("unknown" if esperado == NAO_DEMONSTRADA else "verified"), ident
        assert proibir_rede == []
