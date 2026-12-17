"""Candidato ao vivo não muda o rótulo da obra confirmada: os trechos dela no índice ficariam sem dono na busca."""

from __future__ import annotations

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.model import ParsedDocument, Provision, Redaction
from freoa_verifica.service import Verifica

CHAVE = WorkKey("cvm", "resolucao", "999", 2022)
BOM, RUIM = "Resolução CVM 999", "[PDF] Resolução CVM 999 (texto consolidado)"


def _indexar(svc, texto, rotulo, alvo="fts_redaction"):
    doc = ParsedDocument(profile="cvm", parser_version="t", title=f"Resolução CVM {CHAVE.number}", ementa=None, text=f"Resolução CVM {CHAVE.number}\n{texto}", provisions=[
        Provision(path="art1", label="Art. 1º", scope="", redactions=[Redaction(text=texto, struck=False, order=0)])])
    return svc.indexar_obra(source_id="cvm_normas", work_key=CHAVE, document=doc, body=texto.encode(), url=f"https://conteudo.cvm.gov.br/{len(texto)}",
                            label=rotulo, fts_alvo=alvo)


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path) as s:
        yield s


def _achados(svc, q):
    return [(i["obra"], bool(i["work_id"]), i.get("motivo")) for i in svc.buscar_legislacao(q)["itens"]]


def test_candidato_ao_vivo_nao_renomeia_obra_confirmada(svc):
    _indexar(svc, "cota de fundo zebroide", BOM)
    assert _achados(svc, "zebroide") == [(BOM, True, None)]
    _indexar(svc, "cota de fundo girafoide", RUIM, "fts_staging")
    assert svc.conn.execute("SELECT label FROM work").fetchall()[0][0] == BOM
    assert _achados(svc, "zebroide") == [(BOM, True, None)]
    assert {r[0] for r in svc.conn.execute("SELECT work_label FROM fts_staging")} == {BOM}


def test_candidato_de_obra_nova_leva_o_proprio_rotulo(svc):
    _indexar(svc, "cota de fundo girafoide", RUIM, "fts_staging")
    assert {r[0] for r in svc.conn.execute("SELECT label FROM work UNION SELECT work_label FROM fts_staging")} == {RUIM}


def test_candidato_nao_rotula_obra_confirmada_sem_rotulo(svc):
    _indexar(svc, "cota de fundo zebroide", None)
    _indexar(svc, "cota de fundo girafoide", RUIM, "fts_staging")
    assert svc.conn.execute("SELECT label FROM work").fetchone()[0] is None
    assert {r[0] for r in svc.conn.execute("SELECT work_label FROM fts_redaction UNION SELECT work_label FROM fts_staging")} == {"999"}


def test_indice_recebe_o_rotulo_gravado_com_o_mojibake_corrigido(svc):
    _indexar(svc, "cota de fundo zebroide", BOM.encode().decode("latin-1"))
    gravado = svc.conn.execute("SELECT label FROM work").fetchone()[0]
    assert gravado == BOM and _achados(svc, "zebroide") == [(BOM, True, None)]


def test_candidato_nao_mexe_nem_em_rotulo_gravado_com_mojibake(svc):
    _indexar(svc, "cota de fundo zebroide", BOM)
    ruim = BOM.encode().decode("latin-1")
    svc.conn.execute("UPDATE work SET label=?", (ruim,))
    svc.conn.execute("UPDATE fts_redaction SET work_label=?", (ruim,))
    svc.conn.commit()
    _indexar(svc, "cota de fundo girafoide", BOM, "fts_staging")
    assert svc.conn.execute("SELECT label FROM work").fetchone()[0] == ruim
    assert _achados(svc, "zebroide") == [(ruim, True, None)]


def test_captura_canonica_sem_rotulo_nao_herda_o_do_candidato_no_indice(svc):
    _indexar(svc, "cota de fundo girafoide", RUIM, "fts_staging")
    _indexar(svc, "cota de fundo zebroide", None)
    assert svc.conn.execute("SELECT work_label FROM fts_redaction").fetchall()[0][0] == "999"
    assert svc.conn.execute("SELECT COUNT(*) FROM fts_redaction WHERE fts_redaction MATCH 'consolidado'").fetchone()[0] == 0
