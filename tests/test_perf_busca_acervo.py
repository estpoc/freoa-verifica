"""Custo por chamada de `pesquisar_jurisprudencia`: contagem do índice FTS e recorte do tribunal.

Os valores novos têm de ser iguais aos das consultas antigas (`COUNT(*) FROM fts_decision` e `fv_court(court)=?`),
sem varrer o acervo: num acervo grande com íntegras, quase todo o custo da chamada estava nessas duas leituras.
"""
import sqlite3

import pytest

from freoa_verifica.courts import normalize_court
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    with Verifica(tmp_path / "h") as s:
        yield s


def _decisao(conn, i, court, julg, pub=None, fetched=None, docs=1):
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date, publication_date) "
                 "VALUES (?,?,'acordao',?,?,?)", (f"d{i}", court, f"o{i}", julg, pub))
    if fetched:
        conn.execute("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
                     "redirects_json, sha256, size) VALUES (?, 's', 'u', 'u', ?, 200, '{}', '[]', ?, 1)",
                     (f"c{i}", fetched, f"h{i}"))
        for k in range(docs):
            conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind) VALUES (?,?,?,'ementa')",
                         (f"dd{i}_{k}", f"d{i}", f"c{i}"))
    repo.index_decision(conn, ementa=f"ementa {i}", court=court, official_id=f"o{i}")


def _antigo(conn, tribunal):
    """As duas consultas como eram antes, com `fv_court` por linha."""
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    n, desde, ate = conn.execute(
        "SELECT COUNT(*), MIN(NULLIF(COALESCE(NULLIF(judgment_date,''), publication_date),'')), "
        "MAX(NULLIF(COALESCE(NULLIF(judgment_date,''), publication_date),'')) "
        "FROM decision WHERE fv_court(court)=?", (tribunal,)).fetchone()
    capturado = conn.execute(
        "SELECT MAX(c.fetched_at) FROM decision d JOIN decision_document dd ON dd.decision_id=d.id "
        "JOIN capture c ON c.id=dd.capture_id WHERE fv_court(d.court)=?", (tribunal,)).fetchone()[0]
    return {"n": n, "recorte": {"desde": desde, "ate": ate} if n and (desde or ate) else None,
            "capturado_em": capturado}


def _grafias(conn, tribunal):
    """Oráculo: as grafias gravadas que `normalize_court` leva para o tribunal."""
    return sorted(c for (c,) in conn.execute("SELECT DISTINCT court FROM decision") if normalize_court(c) == tribunal)


def _misto(conn):
    _decisao(conn, 1, "stf", "2020-01-05", fetched="2026-01-01T00:00:00Z")
    _decisao(conn, 2, "STF", "2021-03-01", None, fetched="2026-03-01T00:00:00Z", docs=2)
    _decisao(conn, 3, " Supremo Tribunal Federal ", "", "2019-02-02", fetched="2026-02-01T00:00:00Z")
    _decisao(conn, 4, "stj", "2022-04-04", fetched="2026-05-01T00:00:00Z")
    _decisao(conn, 5, "Superior Tribunal de Justiça", None, None)  # sem datas nem captura
    _decisao(conn, 6, "tjdf", "2018-06-06")  # sem captura


@pytest.mark.parametrize("tribunal", ["stf", "stj", "tjdft", "tjsp", "tcu", "inexistente"])
def test_acervo_do_tribunal_igual_ao_antigo_com_grafias_mistas(svc, tribunal):
    _misto(svc.conn)
    assert svc._acervo_do_tribunal(tribunal) == _antigo(svc.conn, tribunal)


def test_acervo_do_tribunal_valores_esperados_escritos_a_mao(svc):
    _misto(svc.conn)
    assert svc._acervo_do_tribunal("stf") == {
        "n": 3, "recorte": {"desde": "2019-02-02", "ate": "2021-03-01"}, "capturado_em": "2026-03-01T00:00:00Z"}
    assert svc._acervo_do_tribunal("stj") == {
        "n": 2, "recorte": {"desde": "2022-04-04", "ate": "2022-04-04"}, "capturado_em": "2026-05-01T00:00:00Z"}
    assert svc._acervo_do_tribunal("tjdft") == {
        "n": 1, "recorte": {"desde": "2018-06-06", "ate": "2018-06-06"}, "capturado_em": None}


def test_acervo_vazio_e_tribunal_sem_decisoes(svc):
    esperado = {"n": 0, "recorte": None, "capturado_em": None}
    assert svc._acervo_do_tribunal("stf") == esperado == _antigo(svc.conn, "stf")
    _misto(svc.conn)
    assert svc._acervo_do_tribunal("tcu") == esperado == _antigo(svc.conn, "tcu")


def _sql_executado(conn, fn):
    visto: list[str] = []
    conn.set_trace_callback(visto.append)
    try:
        fn()
    finally:
        conn.set_trace_callback(None)
    return visto


def _caminho_do_banco(conn):
    return conn.execute("PRAGMA database_list").fetchone()[2]


def test_acervo_do_tribunal_preserva_transacao_externa(svc):
    conn = svc.conn
    _misto(conn)
    conn.commit()
    conn.execute("BEGIN")
    conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) "
                 "VALUES ('p1','stf','acordao','op1','2024-01-01')")
    assert conn.in_transaction
    assert svc._acervo_do_tribunal("stf")["n"] == 4  # vê a escrita pendente do próprio chamador
    assert conn.in_transaction  # a leitura não confirmou nem encerrou a transação do chamador
    conn.rollback()
    assert svc._acervo_do_tribunal("stf")["n"] == 3


def test_peso_idf_usa_a_contagem_do_indice(svc):
    import math
    _misto(svc.conn)
    peso = svc._peso_idf()
    df = svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE fts_decision MATCH ?",
                          ('{ementa inteiro_teor} : "ementa"',)).fetchone()[0]
    assert peso("ementa", False) == math.log(1 + 6 / (1 + df))


def test_cursor_de_leitura_do_chamador_sobrevive_a_ddl_na_transacao_externa(svc):
    conn = svc.conn
    _misto(conn)
    conn.commit()
    conn.execute("BEGIN")
    conn.execute("CREATE TEMP TABLE lista(id)")
    cur = conn.execute("SELECT id FROM decision ORDER BY id")
    cur.fetchone()
    assert svc._acervo_do_tribunal("stf")["n"] == 3
    assert len(cur.fetchall()) == 5  # o ROLLBACK TO antigo o invalidava (SQLITE_ABORT_ROLLBACK)
    assert conn.in_transaction


def _negar_leitura(conn, tabela):
    def autorizador(acao, arg1, arg2, banco, origem):
        return sqlite3.SQLITE_DENY if acao == sqlite3.SQLITE_READ and arg1 == tabela else sqlite3.SQLITE_OK
    conn.set_authorizer(autorizador)


@pytest.mark.parametrize("escrita_externa", [False, True], ids=["sem_escrita_externa", "com_escrita_externa"])
def test_excecao_na_segunda_agregacao_preserva_o_estado(svc, escrita_externa):
    conn = svc.conn
    _misto(conn)
    conn.commit()
    if escrita_externa:
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) "
                     "VALUES ('p1','stf','acordao','op1','2024-01-01')")
    _negar_leitura(conn, "capture")  # só a segunda agregação lê `capture`
    try:
        with pytest.raises(sqlite3.DatabaseError):
            svc._acervo_do_tribunal("stf")
    finally:
        conn.set_authorizer(None)
    assert conn.in_transaction is escrita_externa
    assert svc._acervo_do_tribunal("stf")["n"] == (4 if escrita_externa else 3)
    if escrita_externa:
        conn.rollback()
        assert svc._acervo_do_tribunal("stf")["n"] == 3
    assert not conn.in_transaction


def test_limite_de_variaveis_reduzido_na_conexao(svc):
    conn = svc.conn
    _misto(conn)
    for k in range(1, 102):  # 101 grafias distintas a mais que normalizam para "stf"
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) "
                     "VALUES (?,?,'acordao',?,?)", (f"x{k}", " " * k + "stf", f"ox{k}", "2023-01-01"))
    conn.commit()
    assert len(_grafias(conn, "stf")) == 104
    conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 100)
    resultado = svc._acervo_do_tribunal("stf")
    assert resultado == _antigo(conn, "stf")
    assert resultado["n"] == 104
