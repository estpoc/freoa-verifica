"""Funções SQL registradas por chamada (`fv_court`, `fv_authority`) com escrita pendente do chamador no FTS."""
import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from freoa_verifica.connectors.base import Candidate, ParsedDecision
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from freoa_verifica.transport import Response


def _indexar(svc, court, official_id, ementa, organ="Terceira Turma"):
    text = ementa + " " + "Fundamentação do voto. " * 40
    body = text.encode()
    url = f"https://example.org/{court}/{official_id}"
    resp = Response(url, url, 200, {}, body, hashlib.sha256(body).hexdigest(), "2026-10-18T00:00:00Z", [], "text/plain")
    parsed = ParsedDecision("fixture", "acordao", court, official_id, ementa=ementa, text=text, class_name="REsp",
                            judgment_date="2024-05-01", organ=organ, rapporteur="Relator",
                            metadata={"processo": official_id})
    conn = SimpleNamespace(id=court.lower(), authority=court, hosts={"example.org"},
                           fetch=lambda _: resp, parse=lambda _: parsed)
    svc._index_candidate_juris(conn, Candidate(court.lower(), official_id, "Acórdão"))


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "home") as s:
        _indexar(s, "STJ", "2210785", "Recurso sobre acordo de acionistas")
        _indexar(s, "STJ", "1111111", "Outro processo sobre acordo de acionistas")
        s.conn.commit()
        yield s


def _ids(res):
    return sorted(i["identificador"] if "identificador" in i else i["classe_numero"] for i in res["itens"])


def _busca(svc):
    return svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])


def _linha_fts(svc, official_id):
    return svc.conn.execute("SELECT ementa, inteiro_teor, court, class, official_id FROM fts_decision "
                            "WHERE official_id=?", (official_id,)).fetchall()[0]


def _quantos(svc):
    return svc.conn.execute("SELECT COUNT(*) FROM fts_decision").fetchall()[0][0]


def test_busca_com_reconstrucao_pendente_do_indice(svc):
    repo.rebuild_decision_index(svc.conn)  # sem commit: reconstrói o índice a partir dos documentos gravados
    assert svc.conn.in_transaction
    assert len(_ids(_busca(svc))) == 2
    assert svc.conn.in_transaction  # a transação e a escrita do chamador seguem de pé
    assert _quantos(svc) == 2
    svc.conn.rollback()
    assert _quantos(svc) == 2


def test_busca_com_remocao_e_insercao_pendentes_no_fts(svc):
    linha = _linha_fts(svc, "1111111")
    svc.conn.execute("DELETE FROM fts_decision WHERE official_id='1111111'")
    svc.conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) VALUES (?,?,?,?,?)",
                     linha)
    assert svc.conn.in_transaction
    assert len(_ids(_busca(svc))) == 2
    assert svc.conn.in_transaction and _quantos(svc) == 2
    svc.conn.rollback()
    assert _quantos(svc) == 2


def test_busca_com_remocao_pendente_no_fts(svc):
    svc.conn.execute("DELETE FROM fts_decision WHERE official_id='1111111'")
    assert svc.conn.in_transaction
    assert len(_ids(_busca(svc))) == 1  # o item removido (ainda sem commit) não aparece
    assert svc.conn.in_transaction and _quantos(svc) == 1
    svc.conn.rollback()
    assert _quantos(svc) == 2
    assert len(_ids(_busca(svc))) == 2


@pytest.mark.parametrize("escrita", ["rebuild", "delete", "insert"])
def test_buscas_com_escrita_pendente_na_primeira_chamada(svc, escrita):
    linha = _linha_fts(svc, "1111111")
    if escrita == "rebuild":
        repo.rebuild_decision_index(svc.conn)
    else:
        svc.conn.execute("DELETE FROM fts_decision WHERE official_id='1111111'")
        if escrita == "insert":
            svc.conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                             "VALUES (?,?,?,?,?)", linha)
    esperado = 1 if escrita == "delete" else 2
    assert len(_ids(_busca(svc))) == esperado
    assert svc.conn.in_transaction
    svc.conn.rollback()
    assert _quantos(svc) == 2


def test_busca_com_linha_nova_pendente_no_fts(svc):
    svc.conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                     "VALUES ('acordo de acionistas', '', 'STJ', 'REsp', 'sem_decisao')")  # sem commit
    assert svc.conn.in_transaction
    res = _busca(svc)  # não pode levantar `Error creating function`
    assert (res["status"], res["motivo"]) == ("unavailable", "EVIDENCIA_AUSENTE")  # linha do FTS sem decisão gravada
    assert svc.conn.in_transaction
    assert svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE official_id='sem_decisao'").fetchall()[0][0] == 1
    svc.conn.rollback()
    assert _quantos(svc) == 2


# --- função homônima registrada antes por outro código ----------------------------------------------------------------------------------

def _acervo_misto(svc, organ_stf="Primeira Turma"):
    for court, oid, ementa, organ in [("STJ", "100", "Recurso sobre acordo de acionistas", "Terceira Turma"),
                                      ("STJ", "101", "Outro acordo de acionistas", "Corte Especial"),
                                      ("STF", "200", "Recurso extraordinário sobre acordo de acionistas", organ_stf)]:
        _indexar(svc, court, oid, ementa, organ=organ)
    svc.conn.commit()


def _resumo(res):
    return ([(i["classe_numero"], i.get("autoridade") or i.get("rotulo_autoridade")) for i in res.get("itens", [])],
            {k: v for k, v in res.get("cobertura", {}).items()} if isinstance(res.get("cobertura"), dict) else res.get("cobertura"))


@pytest.fixture
def svc_misto(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "home") as s:
        _acervo_misto(s)
        yield s


@pytest.fixture
def referencia(tmp_path, monkeypatch):
    """Resultados do mesmo acervo numa conexão sem função estranha."""
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "ref") as s:
        _acervo_misto(s)
        yield {
            "stj": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])),
            "stf": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stf"])),
            "stj_c": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"], autoridade_min="C")),
            "todos": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas")),
        }


def _confere_tudo(svc, referencia):
    assert _resumo(svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])) == referencia["stj"]
    assert _resumo(svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stf"])) == referencia["stf"]
    assert _resumo(svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"], autoridade_min="C")) == referencia["stj_c"]
    assert _resumo(svc.pesquisar_jurisprudencia("acordo de acionistas")) == referencia["todos"]


def test_referencia_distingue_tribunais_e_autoridades(referencia):
    assert len(referencia["stj"][0]) == 2 and len(referencia["stf"][0]) == 1
    assert 0 < len(referencia["stj_c"][0]) < len(referencia["stj"][0])  # autoridade_min corta a decisão de turma


@pytest.mark.parametrize("nome, narg, funcao", [
    ("fv_court", 1, lambda c: "stf"),
    ("FV_COURT", 1, lambda c: "stf"),
    ("fv_court", 1, lambda c: None),
    ("fv_authority", 4, lambda court, cls, organ, kind: "A"),
    ("FV_AUTHORITY", 4, lambda court, cls, organ, kind: "E"),
    ("fv_court", 1, None),
    ("fv_authority", 4, None),
], ids=["court_stf", "COURT_stf", "court_none", "authority_A", "AUTHORITY_E", "court_removida", "authority_removida"])
def test_funcao_estranha_homonima_nao_muda_o_resultado(svc_misto, referencia, nome, narg, funcao):
    svc_misto.conn.create_function(nome, narg, funcao, deterministic=True) if funcao else (
        svc_misto.conn.create_function(nome, narg, lambda *a: "x"), svc_misto.conn.create_function(nome, narg, None))
    _confere_tudo(svc_misto, referencia)


def test_funcao_estranha_registrada_depois_de_uma_busca(svc_misto, referencia):
    _confere_tudo(svc_misto, referencia)
    svc_misto.conn.create_function("fv_court", 1, lambda c: "stf", deterministic=True)
    svc_misto.conn.create_function("fv_authority", 4, lambda *a: "A", deterministic=True)
    _confere_tudo(svc_misto, referencia)


def test_a_sondagem_de_funcoes_negada_pelo_autorizador_nao_importa(svc_misto, referencia):
    def autorizador(acao, arg1, arg2, banco, origem):
        if acao == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() == "function_list":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    svc_misto.conn.set_authorizer(autorizador)
    try:
        _confere_tudo(svc_misto, referencia)
    finally:
        svc_misto.conn.set_authorizer(None)


def test_autoridade_minima_filtra_pelo_rotulo_de_cada_decisao(svc_misto):
    todos = svc_misto.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])
    c = svc_misto.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"], autoridade_min="C")
    assert sorted(i["classe_numero"] for i in todos["itens"]) != sorted(i["classe_numero"] for i in c["itens"])
    assert len(c["itens"]) == 1 and len(todos["itens"]) == 2  # só a de Corte Especial atinge o rótulo C
