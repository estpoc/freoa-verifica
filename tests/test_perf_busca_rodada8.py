"""Rodada 8: a leitura da tabela virtual só acontece sem sombra em `temp` (com sombra a contagem cai no `COUNT(*)`
antigo, que só toca a tabela de `temp` se a sombra for de `fts_decision`); IDF por termo só relança interrupção; a leitura é por chave; a contagem lê a `docsize`."""
import math
import sqlite3

import pytest

from freoa_verifica.courts import normalize_court
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from tests.test_perf_busca_funcoes_fts import _acervo_misto
from tests.test_perf_busca_contagem_fts import _indexa

_INSERE = ("INSERT INTO main.fts_decision(ementa, inteiro_teor, court, class, official_id) "
           "VALUES ('x','','STJ','REsp','avulsa')")


@pytest.fixture
def par(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "a") as a, Verifica(tmp_path / "b") as b:
        _acervo_misto(a)
        _acervo_misto(b)
        yield a.conn, b.conn


@pytest.mark.parametrize("sombra", ["TABLE", "VIEW"])
@pytest.mark.parametrize("escrita", ["rebuild", "insert"])
def test_sombra_em_temp_antes_da_escrita_pendente_igual_ao_count_antigo(par, sombra, escrita):
    novo, antigo = par
    for c in (novo, antigo):
        c.create_function("fv_court", 1, normalize_court, deterministic=True)
        c.execute("CREATE TEMP TABLE fts_decision(a)" if sombra == "TABLE" else "CREATE TEMP VIEW fts_decision AS SELECT 1 AS a")
        if escrita == "rebuild":
            c.execute("INSERT INTO main.fts_decision(fts_decision) VALUES ('rebuild')")
        else:
            c.execute(_INSERE)
        assert c.in_transaction
    assert repo.count_decision_index(novo) == antigo.execute("SELECT COUNT(*) FROM fts_decision").fetchone()[0]
    resultados = []
    for c in (novo, antigo):
        try:
            c.create_function("fv_court", 1, normalize_court, deterministic=True)
            resultados.append("ok")
        except sqlite3.OperationalError as e:
            resultados.append(str(e))
    assert resultados[0] == resultados[1] == "Error creating function"


class _Proxy:
    """Conexão que levanta `erro` nas consultas MATCH (o resto vai à conexão real)."""

    def __init__(self, real, erro):
        self._real, self._erro = real, erro

    def execute(self, sql, *a):
        if "MATCH" in sql:
            raise self._erro
        return self._real.execute(sql, *a)

    def __getattr__(self, nome):
        return getattr(self._real, nome)


@pytest.mark.parametrize("erro", [sqlite3.DataError("string or blob too big"), sqlite3.OperationalError("fts5: syntax error"),
                                  sqlite3.DatabaseError("malformed")])
def test_idf_por_termo_erro_que_nao_e_interrupcao_da_df_zero(tmp_path, monkeypatch, erro):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "h") as s:
        _acervo_misto(s)
        n = repo.count_decision_index(s.conn) or 1
        peso = s._peso_idf()
        s._local.conn = _Proxy(s.conn, erro)
        assert peso("acordo", False) == pytest.approx(math.log(1 + n / 1))


def test_leitura_pontual_nao_acha_a_linha_zero_e_acha_quando_ela_existe(par):
    conn = par[0]
    assert conn.execute(repo._SQL_CONTAGEM_FTS_DECISION).fetchall()[0][3] == 0  # há linhas, mas nenhuma é a rowid 0
    plano = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + repo._SQL_CONTAGEM_FTS_DECISION))
    assert "VIRTUAL TABLE INDEX 0:=" in plano  # busca por chave, não varredura do texto
    conn.execute("INSERT INTO main.fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (0, 'z','','STJ','REsp','zero')")
    assert conn.execute(repo._SQL_CONTAGEM_FTS_DECISION).fetchall()[0][3] == 1  # linha explícita rowid=0 é lida


def test_custo_da_leitura_pontual_e_constante(par):
    conn = par[0]

    def passos():
        n = [0]

        def h():
            n[0] += 1
            return 0
        conn.set_progress_handler(h, 1)
        try:
            conn.execute(repo._SQL_CONTAGEM_FTS_DECISION).fetchall()
        finally:
            conn.set_progress_handler(None, 0)
        return n[0]

    antes = passos()
    _indexa(conn, 400, prefixo="mais", texto="texto " * 50)
    assert passos() <= antes + 5


def test_a_contagem_le_a_docsize_e_nao_o_conteudo(par):
    conn = par[0]
    eventos = []

    def autorizador(acao, x, y, db, origem):
        if acao == sqlite3.SQLITE_READ:
            eventos.append((x, y))
        return sqlite3.SQLITE_OK

    conn.set_authorizer(autorizador)
    try:
        repo.count_decision_index(conn)
    finally:
        conn.set_authorizer(None)
    # `COUNT(*)` direto lê a tabela com coluna vazia; a busca por chave da tabela virtual lê colunas nomeadas
    assert ("fts_decision_docsize", "") in eventos
    assert ("fts_decision_content", "") not in eventos
