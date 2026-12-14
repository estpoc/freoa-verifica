"""Rodada 7: a leitura da tabela virtual do `COUNT(*)` antigo (que encerrava a instrução interna pendente do FTS5)
é mantida na contagem; registro incondicional de `fv_court`; interrupção no IDF por termo; `DataError`; sombra em
`temp` sem depender de `lower()`; determinismo das funções SQL; índice com prefixo igual ao esperado."""
import sqlite3

import pytest

from freoa_verifica import service
from freoa_verifica.courts import normalize_court
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from tests.test_perf_busca_funcoes_fts import _acervo_misto, _resumo  # noqa: F401
from tests.test_perf_busca_contagem_fts import _indexa, _interrompe_em_cada_passo, _count  # noqa: F401


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "home") as s:
        _acervo_misto(s)
        yield s


@pytest.fixture
def referencia(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "ref") as s:
        _acervo_misto(s)
        yield {"stj": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])),
               "todos": _resumo(s.pesquisar_jurisprudencia("acordo de acionistas"))}


def _pendente(conn, escrita):
    if escrita == "rebuild":
        repo.rebuild_decision_index(conn)
    elif escrita == "insert":
        linha = conn.execute("SELECT ementa, inteiro_teor, court, class, official_id FROM fts_decision "
                             "WHERE official_id='101'").fetchall()[0]
        conn.execute("DELETE FROM fts_decision WHERE official_id='101'")
        conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) VALUES (?,?,?,?,?)", linha)
    else:
        conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                     "VALUES ('x','','STJ','REsp','avulsa')")
    assert conn.in_transaction


# --- a contagem libera a instrução interna pendente do FTS5, como o COUNT(*) antigo ---------------------------------------------------

@pytest.mark.parametrize("escrita", ["rebuild", "insert", "avulsa"])
def test_contagem_libera_a_instrucao_pendente_do_fts(svc, escrita):
    conn = svc.conn
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    _pendente(conn, escrita)
    repo.count_decision_index(conn)
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)  # falhava com a instrução ainda ativa
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)


def test_contagem_que_cai_no_count_tambem_libera(svc):
    conn = svc.conn
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    _pendente(conn, "rebuild")
    conn.execute("CREATE TEMP VIEW FTS_DECISION AS SELECT 1 AS a")
    assert repo.count_decision_index(conn) == 1
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)


# --- as três sequências da revisão --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("escrita", ["rebuild", "insert", "avulsa"])
@pytest.mark.parametrize("pre", ["estranha_stf", "normalize_court", "removida"])
def test_primeira_busca_com_fv_court_registrada_e_escrita_pendente(svc, referencia, pre, escrita):
    c = svc.conn
    if pre == "estranha_stf":
        c.create_function("fv_court", 1, lambda x: "stf", deterministic=True)
    elif pre == "normalize_court":
        c.create_function("fv_court", 1, normalize_court, deterministic=True)
    else:
        c.create_function("fv_court", 1, lambda x: x)
        c.create_function("fv_court", 1, None)
    _pendente(c, escrita)
    res = svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])
    if escrita != "avulsa":  # com a linha avulsa (sem decisão gravada) basta não levantar `Error creating function`
        assert _resumo(res) == referencia["stj"]
    assert c.in_transaction


def test_termo_de_parada_depois_de_reconstrucao_pendente(svc, referencia):
    repo.rebuild_decision_index(svc.conn)  # sem commit
    svc.pesquisar_jurisprudencia("de", tribunais=["stj"])  # expressão FTS vazia: volta antes do MATCH
    res = svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])
    assert _resumo(res) == referencia["stj"]
    assert svc.conn.in_transaction
    svc.conn.rollback()


def test_pre_registro_estranho_mais_termo_de_parada_mais_reconstrucao(svc, referencia):
    svc.conn.create_function("fv_court", 1, lambda x: "stf", deterministic=True)
    repo.rebuild_decision_index(svc.conn)
    svc.pesquisar_jurisprudencia("de")
    assert _resumo(svc.pesquisar_jurisprudencia("acordo de acionistas")) == referencia["todos"]


def test_registro_do_recorte_nao_tolera_erro(svc):
    """Sem tolerância em lugar nenhum: se o registro de `fv_court` falhar, o erro propaga."""
    conn = svc.conn
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    cur = conn.execute("SELECT official_id FROM fts_decision")
    cur.fetchone()  # instrução ativa de verdade (cursor aberto): registrar de novo é recusado
    with pytest.raises(sqlite3.OperationalError, match="Error creating function"):
        svc._acervo_do_tribunal("stj")
    cur.fetchall()


def test_nao_existe_funcao_propria_do_recorte():
    assert not hasattr(service, "_FUNCAO_RECORTE")
    assert "fv_court(" in service._SQL_ACERVO_TRIBUNAL


# --- DataError, sombra sem lower(), determinismo ------------------------------------------------------------------------------------------

def test_erro_sem_codigo_sqlite_cai_no_count(svc):
    conn = svc.conn
    conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 200)  # a instrução da contagem passa do limite: DataError
    with pytest.raises(sqlite3.DataError):
        conn.execute(repo._SQL_CONTAGEM_FTS_DECISION)
    assert repo.count_decision_index(conn) == _count(conn) == 3


def test_sombra_em_temp_nao_depende_de_lower(svc):
    conn = svc.conn
    conn.create_function("lower", 1, lambda x: "nada")  # built-in sobrescrito
    conn.execute("CREATE TEMP VIEW FTS_DECISION AS SELECT 1 AS a UNION ALL SELECT 2")
    assert repo.count_decision_index(conn) == 2 == _count(conn)


def _flags(conn, nome, narg):
    return conn.execute("SELECT flags FROM pragma_function_list WHERE name=? AND narg=?", (nome, narg)).fetchall()


def test_funcoes_sql_sao_deterministicas_como_no_codigo_base(svc):
    conn = svc.conn
    svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])  # registra `fv_authority` e `fv_court`
    assert _flags(conn, "fv_authority", 4)[0][0] & 0x800
    conn.create_function("fv_court", 1, lambda x: x)
    svc._acervo_do_tribunal("stj")
    assert _flags(conn, "fv_court", 1)[0][0] & 0x800
    conn.create_function("fv_court", 1, lambda x: x)  # sem flag
    assert not _flags(conn, "fv_court", 1)[0][0] & 0x800
    repo.search_local_decisions(conn, "acordo", courts=["stj"], desde=None, ate=None, autoridade_min=None, limit=5, offset=0)
    assert _flags(conn, "fv_court", 1)[0][0] & 0x800
    conn.create_function("fv_court", 1, lambda x: x)
    repo.search_decisions(conn, "acordo", courts=["stj"])
    assert _flags(conn, "fv_court", 1)[0][0] & 0x800
    conn.create_function("fv_authority", 4, lambda *a: "A")
    svc.pesquisar_jurisprudencia("acordo de acionistas", tribunais=["stj"])
    assert _flags(conn, "fv_authority", 4)[0][0] & 0x800


# --- IDF por termo: a interrupção propaga e não é guardada em cache ------------------------------------------------------------------------

def test_idf_por_termo_propaga_a_interrupcao_e_nao_guarda_peso_errado(svc):
    conn = svc.conn
    peso = svc._peso_idf()
    correto = svc._peso_idf()("acordo", False)
    vistos = []

    def depois(passo, resultado, disparou):
        vistos.append(disparou)
        if not disparou:
            assert resultado == pytest.approx(correto)

    _interrompe_em_cada_passo(conn, lambda: peso("acordo", False), depois)
    assert any(vistos)  # houve interrupção durante a consulta de frequência
    assert peso("acordo", False) == pytest.approx(correto)  # nada errado ficou em cache


# --- índice com mensagem de prefixo igual -------------------------------------------------------------------------------------------------

def test_mensagem_com_prefixo_do_indice_esperado_propaga(svc, monkeypatch):
    sql = service._montar_sql_acervo(service._MATERIALIZED, True).replace("idx_decision_court",
                                                                          "idx_decision_court_extra")
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL", sql)
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL_SEM_INDICE", "/*segunda*/" + service._SQL_ACERVO_TRIBUNAL_SEM_INDICE)
    visto = []
    svc.conn.set_trace_callback(visto.append)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such index: idx_decision_court_extra"):
            svc._acervo_do_tribunal("stj")
    finally:
        svc.conn.set_trace_callback(None)
    assert not any("/*segunda*/" in q for q in visto)
