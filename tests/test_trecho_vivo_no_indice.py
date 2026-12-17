"""Texto que a página traz riscado e, depois, vivo no mesmo dispositivo entra no índice."""

from __future__ import annotations

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.derivados import reindexar_fts
from freoa_verifica.parsers.model import ParsedDocument, Provision, Redaction
from freoa_verifica.service import Verifica

CHAVE = WorkKey("cvm", "resolucao", "999", 2022)
ROTULO = "Resolução CVM 999"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path) as s:
        yield s


def _indexar(svc, *redacoes, n=1, alvo="fts_redaction"):
    """Uma captura (a n-ésima) com as redações (texto, riscado) do art. 1º."""
    doc = ParsedDocument(profile="cvm", parser_version="t", title=ROTULO, ementa=None, text=f"{ROTULO}\n{redacoes}", provisions=[
        Provision(path="art1", label="Art. 1º", scope="", redactions=[
            Redaction(text=t, struck=r, order=i) for i, (t, r) in enumerate(redacoes)])])
    return svc.indexar_obra(source_id="cvm_normas", work_key=CHAVE, document=doc, body=f"{n}{redacoes}".encode(),
                            url=f"https://conteudo.cvm.gov.br/{n}", label=ROTULO, fts_alvo=alvo)


def _indice(svc, tabela="fts_redaction"):
    return sorted(tuple(r) for r in svc.conn.execute(f"SELECT work_label, path, text FROM {tabela}"))


@pytest.mark.parametrize("alvo", ["fts_redaction", "fts_staging"])
def test_texto_riscado_e_depois_vivo_entra_uma_vez(svc, alvo):
    for n in (1, 2):
        _indexar(svc, ("prazo zebroide", True), ("prazo zebroide", False), ("prazo zebroide", False), n=n, alvo=alvo)
    assert _indice(svc, alvo) == [(ROTULO, "art1", "prazo zebroide")]


def test_busca_acha_o_trecho_vivo(svc):
    _indexar(svc, ("prazo zebroide", True), ("prazo zebroide", False))
    assert [(i["obra"], bool(i["work_id"])) for i in svc.buscar_legislacao("zebroide")["itens"]] == [(ROTULO, True)]


@pytest.mark.parametrize("redacoes", [
    (("prazo zebroide", True),),
    (("prazo zebroide", True), ("prazo zebroide", True)),
    (("prazo zebroide", False), ("prazo zebroide", True)),
    (("prazo zebroide", True), ("prazo girafoide", False)),
    (("prazo zebroide", True), ("prazo zebroide", False), ("prazo zebroide", True)),
])
def test_gravacao_da_o_mesmo_indice_que_a_reconstrucao(svc, redacoes):
    _indexar(svc, *redacoes)
    antes = _indice(svc)
    reindexar_fts(svc.conn)
    assert antes == _indice(svc)
