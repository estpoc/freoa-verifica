"""Contagem do índice FTS pela tabela-sombra `docsize` e recorte do tribunal numa única instrução.

`repo.count_decision_index` tem de devolver o mesmo número de `SELECT COUNT(*) FROM fts_decision` (ou propagar o
mesmo erro) sem varrer o texto; vale só para o esquema de conteúdo interno com `columnsize` padrão. A equivalência
pressupõe um índice FTS5 íntegro: escrita direta nas tabelas-sombra do FTS fica fora.
"""
import re
import sqlite3

import pytest

from freoa_verifica.service import Verifica
from freoa_verifica.store import repo

_COLS = "ementa, inteiro_teor, court, class, official_id UNINDEXED"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    with Verifica(tmp_path / "h") as s:
        yield s


@pytest.fixture
def conn(svc):
    return svc.conn


def _indexa(conn, n=1, prefixo="o", texto="termo"):
    for i in range(n):
        repo.index_decision(conn, ementa=texto, court="stf", official_id=f"{prefixo}{i}")


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM fts_decision").fetchall()[0][0]


def _esperado(conn):
    try:
        return _count(conn)
    except sqlite3.Error as e:
        return type(e)


def _confere(conn):
    """A função devolve o que `COUNT(*)` devolve, ou propaga o mesmo tipo de erro."""
    esperado = _esperado(conn)
    if isinstance(esperado, type):
        with pytest.raises(esperado):
            repo.count_decision_index(conn)
    else:
        assert repo.count_decision_index(conn) == esperado
    return esperado


def _recria(conn, opcoes="", colunas=_COLS):
    conn.execute("DROP TABLE fts_decision")
    conn.execute(f"CREATE VIRTUAL TABLE fts_decision USING fts5({colunas}{opcoes})")
    conn.commit()


def _sql_executado(conn, fn):
    visto: list[str] = []
    conn.set_trace_callback(visto.append)
    try:
        fn()
    finally:
        conn.set_trace_callback(None)
    return visto


def _decisao_com_texto(conn, i, ementa="termo"):
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    conn.execute("INSERT INTO decision(id, court, kind, official_id) VALUES (?, 'stf', 'acordao', ?)", (f"d{i}", f"o{i}"))
    conn.execute("INSERT INTO decision_document(id, decision_id, kind, text) VALUES (?, ?, 'ementa', ?)",
                 (f"dd{i}", f"d{i}", ementa))


def _usou_docsize(sqls):
    return any("fts_decision_docsize" in q and "COUNT(*)" in q.upper() for q in sqls)


def _fez_count_do_fts(sqls):
    return any(re.search(r"COUNT\(\*\)\s+FROM\s+fts_decision\b(?!_)", q, re.IGNORECASE) for q in sqls)


# --- igualdade com COUNT(*) -----------------------------------------------------------------------------------------

def test_tabela_vazia(conn):
    assert repo.count_decision_index(conn) == _count(conn) == 0
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _usou_docsize(sqls) and not _fez_count_do_fts(sqls), sqls  # o atalho vale também para tabela vazia


def test_igual_ao_count_apos_escritas_e_manutencoes_do_fts5(conn):
    _indexa(conn, 6)
    assert _confere(conn) == 6
    repo.index_decision(conn, ementa="novo", court="stf", official_id="o1")  # apaga e insere de novo
    assert _confere(conn) == 6
    conn.execute("DELETE FROM fts_decision WHERE official_id='o2'")
    conn.commit()
    assert _confere(conn) == 5
    conn.execute("INSERT INTO fts_decision(fts_decision) VALUES ('rebuild')")
    conn.commit()
    assert _confere(conn) == 5
    conn.execute("INSERT INTO fts_decision(fts_decision) VALUES ('optimize')")
    conn.commit()
    assert _confere(conn) == 5
    for i in range(3):
        _decisao_com_texto(conn, i)
    repo.rebuild_decision_index(conn)  # o índice é refeito a partir das decisões e documentos gravados
    conn.commit()
    assert _confere(conn) == _count(conn) == 3
    conn.execute("DELETE FROM fts_decision")
    conn.commit()
    assert _confere(conn) == 0


def test_escala_com_milhares_de_linhas(conn):
    conn.executemany("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                     "VALUES ('t','','stf','',?)", [(str(i),) for i in range(20000)])
    conn.commit()
    assert repo.count_decision_index(conn) == _count(conn) == 20000


def test_decisoes_so_com_texto_vazio_tambem_contam(conn):
    for i in range(3):
        repo.index_decision(conn, court="", official_id=f"v{i}")  # sem tokens em nenhuma coluna indexada
    assert repo.count_decision_index(conn) == _count(conn) == 3


def test_com_transacao_aberta_ve_as_linhas_pendentes_e_o_rollback(conn):
    _indexa(conn, 6)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('x','','stf','','novo')")  # sem commit
    assert conn.in_transaction
    assert repo.count_decision_index(conn) == _count(conn) == 7
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _usou_docsize(sqls) and not _fez_count_do_fts(sqls), sqls  # com transação aberta o atalho também vale
    conn.execute("SAVEPOINT s")
    conn.execute("DELETE FROM fts_decision WHERE official_id='novo'")
    assert repo.count_decision_index(conn) == _count(conn) == 6
    conn.execute("ROLLBACK TO s")
    assert repo.count_decision_index(conn) == _count(conn) == 7
    conn.rollback()
    assert repo.count_decision_index(conn) == _count(conn) == 6
    assert not conn.in_transaction


def test_usa_a_tabela_docsize_e_nao_o_count_do_fts(conn):
    _indexa(conn, 4)
    resultado = []
    sqls = _sql_executado(conn, lambda: resultado.append(repo.count_decision_index(conn)))
    assert resultado == [4]
    assert any("fts_decision_docsize" in q for q in sqls), sqls
    assert not _fez_count_do_fts(sqls), sqls


# --- compatibilidade do esquema -------------------------------------------------------------------------------------------

def test_fts_de_conteudo_externo_cai_no_count(conn):
    conn.execute("CREATE TABLE ext(id INTEGER PRIMARY KEY, ementa, inteiro_teor, court, class, official_id)")
    _recria(conn, ", content='ext', content_rowid='id'")
    conn.execute("INSERT INTO ext VALUES (1,'termo','','stf','','o1')")
    conn.execute("INSERT INTO fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (1,'termo','','stf','','o1')")
    conn.execute("INSERT INTO ext VALUES (2,'outro','','stf','','o2')")  # só na tabela externa
    conn.commit()
    assert _count(conn) == 2
    assert repo.count_decision_index(conn) == 2


def test_contentless_igual_ao_count(conn):
    _recria(conn, ", content=''")
    conn.execute("INSERT INTO fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (1,'termo','','stf','','o1')")
    conn.commit()
    _confere(conn)
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _fez_count_do_fts(sqls), sqls  # não é o esquema do produto: volta ao COUNT(*)


def test_contentless_com_columnsize0_recusa_a_varredura_como_o_count(conn):
    _recria(conn, ", content='', columnsize=0")
    conn.execute("INSERT INTO fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (1,'termo','','stf','','o1')")
    conn.commit()
    with pytest.raises(sqlite3.Error):
        _count(conn)
    with pytest.raises(sqlite3.Error):
        repo.count_decision_index(conn)


@pytest.mark.parametrize("opcoes", [", columnsize=0", ", detail=none", ", detail=column", ", prefix='2'",
                                    ", tokenize='unicode61', columnsize=0"],
                         ids=["columnsize0", "detail_none", "detail_column", "prefix", "tokenize_e_columnsize0"])
def test_opcao_inesperada_cai_no_count(conn, opcoes):
    _recria(conn, opcoes)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('termo','','stf','','o1')")
    conn.commit()
    assert repo.count_decision_index(conn) == _count(conn) == 1
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _fez_count_do_fts(sqls), sqls


@pytest.mark.parametrize("colunas", [
    "ementa, inteiro_teor, court, class",
    "inteiro_teor, ementa, court, class, official_id UNINDEXED",
    "ementa, inteiro_teor, court, class, official_id UNINDEXED, extra",
    "ementa, inteiro_teor, court, class, official_id",
], ids=["quatro", "ordem_trocada", "seis", "sem_unindexed"])
def test_colunas_diferentes_das_esperadas_caem_no_count(conn, colunas):
    _recria(conn, "", colunas)
    conn.execute(f"INSERT INTO fts_decision({colunas.replace(' UNINDEXED', '')}) VALUES ({', '.join(['1'] * len(colunas.split(',')))})")
    conn.commit()
    assert repo.count_decision_index(conn) == _count(conn) == 1
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _fez_count_do_fts(sqls), sqls


def test_tokenizador_diferente_continua_pelo_atalho(conn):
    _recria(conn, ", tokenize='porter unicode61'")
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('termo','','stf','','o1')")
    conn.commit()
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert not _fez_count_do_fts(sqls), sqls
    assert repo.count_decision_index(conn) == 1


# --- sombras em temp ------------------------------------------------------------------------------------------------------------------

def test_fts_externo_em_temp_sombreia_main_e_cai_no_count(conn):
    _indexa(conn)
    conn.execute("CREATE TEMP TABLE ext(id INTEGER PRIMARY KEY, ementa, inteiro_teor, court, class, official_id)")
    conn.execute(f"CREATE VIRTUAL TABLE temp.fts_decision USING fts5({_COLS}, content='ext', content_rowid='id')")
    conn.execute("INSERT INTO ext VALUES (1,'termo','','stf','','a'), (2,'outro','','stf','','b')")
    conn.execute("INSERT INTO fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (1,'termo','','stf','','a')")
    conn.commit()
    assert _count(conn) == 2  # `fts_decision` sem qualificação resolve para temp
    assert repo.count_decision_index(conn) == 2


@pytest.mark.parametrize("nome", ["fts_decision_docsize", "FTS_DECISION_DOCSIZE"])
@pytest.mark.parametrize("tipo", ["TABLE", "VIEW"])
def test_tabela_ou_visao_docsize_em_temp_cai_no_count(conn, nome, tipo):
    _indexa(conn, 3)
    if tipo == "TABLE":
        conn.execute(f"CREATE TEMP TABLE {nome}(id INTEGER PRIMARY KEY, sz BLOB)")
    else:
        conn.execute(f"CREATE TEMP VIEW {nome} AS SELECT 1 AS id, x'00' AS sz")
    conn.commit()
    assert repo.count_decision_index(conn) == _count(conn) == 3
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _fez_count_do_fts(sqls), sqls


@pytest.mark.parametrize("ddl", [
    "CREATE INDEX temp.fts_decision ON auxiliar(a)",
    "CREATE INDEX temp.FTS_DECISION_DOCSIZE ON auxiliar(a)",
    "CREATE TRIGGER temp.fts_decision AFTER INSERT ON auxiliar BEGIN SELECT 1; END",
    "CREATE TRIGGER temp.fts_decision_docsize AFTER INSERT ON auxiliar BEGIN SELECT 1; END",
], ids=["indice", "indice_docsize", "gatilho", "gatilho_docsize"])
def test_indice_ou_gatilho_em_temp_nao_forca_a_volta_ao_count(conn, ddl):
    _indexa(conn, 2)
    conn.execute("CREATE TEMP TABLE auxiliar(a)")
    conn.execute(ddl)
    conn.commit()
    resultado = []
    sqls = _sql_executado(conn, lambda: resultado.append(repo.count_decision_index(conn)))
    assert resultado == [2]
    assert not _fez_count_do_fts(sqls), sqls


# --- interrupção da VM ------------------------------------------------------------------------------------------------------------------

def _interrompe_em_cada_passo(conn, chamada, depois, *, maximo=3000, persistente=False):
    """Interrompe a VM uma vez no passo N, para N = 1, 2, ... até a chamada terminar sem disparo."""
    for passo in range(1, maximo):
        chamadas = [0]
        disparou = [False]

        def handler():
            chamadas[0] += 1
            if chamadas[0] == passo or (persistente and chamadas[0] > passo):
                disparou[0] = True  # persistente: a VM segue interrompida em todos os passos seguintes (inclusive na limpeza)
                return 1
            return 0

        conn.set_progress_handler(handler, 1)
        try:
            resultado = chamada()
        except sqlite3.OperationalError as e:
            assert "interrupted" in str(e), (passo, e)
            resultado = sqlite3.OperationalError
        finally:
            conn.set_progress_handler(None, 0)
        if disparou[0]:  # a interrupção propaga (como no código anterior): nenhum recuo para outra consulta a engole
            assert resultado is sqlite3.OperationalError, passo
        depois(passo, resultado, disparou[0])
        if not disparou[0]:
            return passo
    pytest.fail("a chamada nunca terminou sem interrupção")


def test_interrupcao_em_qualquer_passo_nao_deixa_transacao_nem_leitura_presa(svc):
    conn = svc.conn
    outra = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=5)
    esperado = [1]
    _indexa(conn)

    def depois(passo, resultado, disparou):
        assert not conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado == esperado[0], passo
        if disparou:  # outra conexão confirma uma linha: esta tem de enxergá-la (sem snapshot antigo preso)
            repo.index_decision(outra, ementa="termo", court="stf", official_id=f"x{passo}")
            esperado[0] += 1
            assert _count(conn) == esperado[0], passo
            assert repo.count_decision_index(conn) == esperado[0], passo

    try:
        passos = _interrompe_em_cada_passo(conn, lambda: repo.count_decision_index(conn), depois)
    finally:
        outra.close()
    assert passos > 1


def test_interrupcao_com_transacao_do_chamador_preserva_a_escrita_pendente(conn):
    _indexa(conn, 2)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('x','','stf','','pendente')")
    assert conn.in_transaction

    def depois(passo, resultado, disparou):
        assert conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado == 3, passo

    _interrompe_em_cada_passo(conn, lambda: repo.count_decision_index(conn), depois)
    assert _count(conn) == 3
    conn.rollback()
    assert _count(conn) == 2


# A leitura do esquema, a verificação de `temp` e a contagem saem de uma única instrução SELECT: não há ponto entre
# elas em que outra conexão possa trocar a tabela, então não há teste de troca concorrente "no meio".

# --- interrupção da VM em `_acervo_do_tribunal` (sem SAVEPOINT nem transação própria) -----------------------------------------------------------------------------------------------

def _decisoes_do_tribunal(conn):
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    for i, (court, julg) in enumerate([("stf", "2020-01-05"), ("STF", "2021-03-01"), ("stj", "2022-04-04")]):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES (?,?,'acordao',?,?)",
                     (f"d{i}", court, f"o{i}", julg))
        conn.execute("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
                     "redirects_json, sha256, size) VALUES (?, 's', 'u', 'u', ?, 200, '{}', '[]', ?, 1)",
                     (f"c{i}", f"2026-0{i + 1}-01T00:00:00Z", f"h{i}"))
        conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind) VALUES (?,?,?,'ementa')",
                     (f"dd{i}", f"d{i}", f"c{i}"))
    conn.commit()


def test_acervo_do_tribunal_interrompido_em_qualquer_passo_sem_transacao_do_chamador(svc):
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    base = svc._acervo_do_tribunal("stf")
    assert base["n"] == 2
    outra = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=5)
    n = [2]

    def depois(passo, resultado, disparou):
        assert not conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado["n"] == n[0], passo
        if disparou and passo % 10 == 0 and passo <= 60:  # sem snapshot antigo preso: a próxima chamada vê o que outra conexão confirmou
            outra.execute("INSERT INTO decision(id, court, kind, official_id) VALUES (?,'stf','acordao',?)",
                          (f"n{passo}", f"on{passo}"))
            outra.commit()
            n[0] += 1
            assert svc._acervo_do_tribunal("stf")["n"] == n[0], passo
        assert not conn.in_transaction, passo

    try:
        passos = _interrompe_em_cada_passo(conn, lambda: svc._acervo_do_tribunal("stf"), depois)
    finally:
        outra.close()
    assert passos > 3


def test_acervo_do_tribunal_interrompido_em_qualquer_passo_com_transacao_do_chamador(svc):
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    conn.execute("INSERT INTO decision(id, court, kind, official_id) VALUES ('p1','stf','acordao','op1')")
    assert conn.in_transaction

    def depois(passo, resultado, disparou):
        assert conn.in_transaction, passo  # a transação do chamador nunca é encerrada por nós
        if resultado is not sqlite3.OperationalError:
            assert resultado["n"] == 3, passo
        assert conn.execute("SELECT COUNT(*) FROM decision WHERE id='p1'").fetchall()[0][0] == 1, passo

    _interrompe_em_cada_passo(conn, lambda: svc._acervo_do_tribunal("stf"), depois)
    conn.rollback()
    assert svc._acervo_do_tribunal("stf")["n"] == 2
    assert not conn.in_transaction


# --- rodada final -----------------------------------------------------------------------------------------------------------------------------

def test_uma_unica_instrucao_para_esquema_temp_e_contagem(conn):
    _indexa(conn, 3)
    sqls = [q for q in _sql_executado(conn, lambda: repo.count_decision_index(conn))
            if not q.startswith("--")]  # linhas "-- ..." são instruções internas da tabela virtual, não nossas
    assert len(sqls) == 1, sqls
    assert all(t in sqls[0] for t in ("sqlite_master", "sqlite_temp_master", "fts_decision_docsize"))


def test_peso_idf_nao_faz_count_do_fts(svc):
    conn = svc.conn
    _indexa(conn, 3)
    sqls = _sql_executado(conn, lambda: svc._peso_idf())
    assert _usou_docsize(sqls) and not _fez_count_do_fts(sqls), sqls


def test_registro_de_medias_adulterado_nao_afeta_a_contagem_nem_o_idf(svc):
    """Regressão: o registro de médias do FTS5 não é lido; o valor adulterado não muda contagem nem ranking."""
    import math
    conn = svc.conn
    _indexa(conn)
    antes = svc._peso_idf()("termo", False)
    assert antes == pytest.approx(0.405465, abs=1e-6) == pytest.approx(math.log(1 + 1 / (1 + 1)))
    conn.execute("UPDATE fts_decision_data SET block = X'020000000001' WHERE id = 1")
    conn.commit()
    assert repo.count_decision_index(conn) == _count(conn) == 1
    assert svc._peso_idf()("termo", False) == pytest.approx(0.405465, abs=1e-6)


@pytest.mark.parametrize("opcao", ["content='ext'", "content_rowid='id'", "content=''", "columnsize=0", "detail=none",
                                   "detail=column", "prefix='2'", "content='ext', content_rowid='id'"])
def test_cada_opcao_sozinha_cai_no_count(conn, opcao):
    conn.execute("CREATE TABLE ext(id INTEGER PRIMARY KEY, ementa, inteiro_teor, court, class, official_id)")
    conn.execute("DROP TABLE fts_decision")
    try:
        conn.execute(f"CREATE VIRTUAL TABLE fts_decision USING fts5({_COLS}, {opcao})")
    except sqlite3.Error:
        pytest.skip("combinação que o SQLite recusa criar")
    def chamada():
        try:
            repo.count_decision_index(conn)
        except sqlite3.Error:
            pass  # `contentless` com `columnsize=0` recusa a varredura, como o COUNT(*)

    sqls = _sql_executado(conn, chamada)
    assert _fez_count_do_fts(sqls), (opcao, sqls)


def test_conteudo_externo_so_com_content_sem_content_rowid(conn):
    conn.execute("CREATE TABLE ext(ementa, inteiro_teor, court, class, official_id)")
    conn.execute("DROP TABLE fts_decision")
    conn.execute(f"CREATE VIRTUAL TABLE fts_decision USING fts5({_COLS}, content='ext')")
    conn.execute("INSERT INTO ext VALUES ('termo','','stf','','a'), ('outro','','stf','','b')")
    conn.execute("INSERT INTO fts_decision(rowid, ementa, inteiro_teor, court, class, official_id) "
                 "VALUES (1,'termo','','stf','','a')")
    conn.commit()
    assert _count(conn) == 2
    assert repo.count_decision_index(conn) == 2


@pytest.mark.parametrize("nome", ["FTS_DECISION", "fts_decision", "Fts_Decision"])
def test_visao_em_temp_com_o_nome_da_tabela_cai_no_count(conn, nome):
    _indexa(conn, 2)
    conn.execute(f"CREATE TEMP VIEW {nome} AS SELECT 1 AS a UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 "
                 "UNION ALL SELECT 5")
    conn.commit()
    resultado = []
    sqls = _sql_executado(conn, lambda: resultado.append(repo.count_decision_index(conn)))
    assert resultado == [5] == [_count(conn)]
    assert _fez_count_do_fts(sqls), sqls


@pytest.mark.parametrize("separador", ["\u00a0", "\u2003", "\u3000", "\x1c", "\x85"],
                         ids=["nbsp", "em_space", "ideografico", "separador_de_arquivo", "next_line"])
def test_separador_que_nao_e_espaco_ascii_recusa_o_esquema(separador):
    sql = f"CREATE VIRTUAL TABLE fts_decision USING fts5({_COLS.replace(' UNINDEXED', separador + 'UNINDEXED')})"
    assert not repo._colunas_compativeis_fts_decision(sql)
    assert repo._colunas_compativeis_fts_decision(f"CREATE VIRTUAL TABLE fts_decision USING fts5({_COLS})")


def test_nbsp_entre_official_id_e_unindexed_cai_no_count(conn):
    _recria(conn, "", _COLS.replace(" UNINDEXED", "\u00a0UNINDEXED"))  # para o SQLite é UMA coluna indexada chamada assim
    conn.execute("INSERT INTO fts_decision(ementa) VALUES ('termo')")
    conn.commit()
    sqls = _sql_executado(conn, lambda: repo.count_decision_index(conn))
    assert _fez_count_do_fts(sqls), sqls


@pytest.mark.parametrize("sep", [" ", "\t", "\n", "\r", "\f", "\v"], ids=["espaco", "tab", "lf", "cr", "ff", "vt"])
def test_separadores_ascii_continuam_aceitos(sep):
    sql = f"CREATE VIRTUAL TABLE fts_decision USING fts5({_COLS.replace(' UNINDEXED', sep + 'UNINDEXED')})"
    assert repo._colunas_compativeis_fts_decision(sql)


# --- interrupção persistente ----------------------------------------------------------------------------------------------------------

def test_contagem_com_interrupcao_persistente_nao_deixa_transacao(svc):
    conn = svc.conn
    outra = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=5)
    _indexa(conn)
    esperado = [1]

    def depois(passo, resultado, disparou):
        assert not conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado == esperado[0], passo
        if disparou and passo % 5 == 0:
            repo.index_decision(outra, ementa="termo", court="stf", official_id=f"x{passo}")
            esperado[0] += 1
            assert _count(conn) == esperado[0], passo  # sem snapshot antigo preso

    try:
        passos = _interrompe_em_cada_passo(conn, lambda: repo.count_decision_index(conn), depois, persistente=True)
    finally:
        outra.close()
    assert passos > 1


def test_acervo_com_interrupcao_persistente_sem_transacao_do_chamador(svc):
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    outra = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=5)
    n = [2]

    def depois(passo, resultado, disparou):
        assert not conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado["n"] == n[0], passo
        if disparou and passo % 10 == 0 and passo <= 60:
            outra.execute("INSERT INTO decision(id, court, kind, official_id) VALUES (?,'stf','acordao',?)",
                          (f"n{passo}", f"on{passo}"))
            outra.commit()
            n[0] += 1
            assert svc._acervo_do_tribunal("stf")["n"] == n[0], passo  # a leitura seguinte vê o que outra confirmou
        assert not conn.in_transaction, passo

    try:
        passos = _interrompe_em_cada_passo(conn, lambda: svc._acervo_do_tribunal("stf"), depois, persistente=True)
    finally:
        outra.close()
    assert passos > 3


def test_acervo_com_interrupcao_persistente_com_transacao_do_chamador(svc):
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    conn.execute("INSERT INTO decision(id, court, kind, official_id) VALUES ('p1','stf','acordao','op1')")
    assert conn.in_transaction

    def depois(passo, resultado, disparou):
        assert conn.in_transaction, passo  # a transação do chamador segue aberta, com a escrita pendente
        if resultado is not sqlite3.OperationalError:
            assert resultado["n"] == 3, passo
        assert conn.execute("SELECT COUNT(*) FROM decision WHERE id='p1'").fetchall()[0][0] == 1, passo

    _interrompe_em_cada_passo(conn, lambda: svc._acervo_do_tribunal("stf"), depois, persistente=True)
    conn.rollback()
    assert svc._acervo_do_tribunal("stf")["n"] == 2
    assert not conn.in_transaction


def test_contagem_com_interrupcao_persistente_e_transacao_do_chamador(conn):
    _indexa(conn, 2)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('x','','stf','','pendente')")

    def depois(passo, resultado, disparou):
        assert conn.in_transaction, passo
        if resultado is not sqlite3.OperationalError:
            assert resultado == 3, passo

    _interrompe_em_cada_passo(conn, lambda: repo.count_decision_index(conn), depois, persistente=True)
    conn.rollback()
    assert _count(conn) == 2


# --- recorte do tribunal: uma instrução, índice, grafias ------------------------------------------------------------------

def _mais_grafias(conn, k):
    """`k` grafias distintas, todas normalizando para "stf" (espaços à esquerda)."""
    for i in range(1, k + 1):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES (?,?,'acordao',?,?)",
                     (f"g{i}", " " * i + "stf", f"og{i}", "2023-01-01"))
    conn.commit()


def _antigo(conn, tribunal):
    from freoa_verifica.courts import normalize_court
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


@pytest.mark.parametrize("extra", [0, 496, 497, 498, 1500], ids=["poucas", "500", "501_menos_um", "502_menos_dois", "1500"])
def test_recorte_igual_ao_antigo_com_muitas_grafias(svc, extra):
    conn = svc.conn
    _decisoes_do_tribunal(conn)  # "stf" e "STF"
    _mais_grafias(conn, extra)
    assert svc._acervo_do_tribunal("stf") == _antigo(conn, "stf")
    assert svc._acervo_do_tribunal("stf")["n"] == 2 + extra


@pytest.mark.parametrize("total", [499, 500, 501, 502])
def test_recorte_com_exatamente_n_grafias_distintas(svc, total):
    conn = svc.conn
    _mais_grafias(conn, total)  # `total` grafias distintas, sem mais nada para "stf"
    assert svc._acervo_do_tribunal("stf") == _antigo(conn, "stf")
    assert svc._acervo_do_tribunal("stf")["n"] == total


def test_recorte_e_uma_unica_instrucao_sem_savepoint(svc):
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    sqls = [q for q in _sql_executado(conn, lambda: svc._acervo_do_tribunal("stf"))
            if "pragma_function_list" not in q and "PRAGMA function_list" not in q]  # sondagem do registro de função
    assert len(sqls) == 1, sqls
    assert not any(w in sqls[0].upper() for w in ("SAVEPOINT", "RELEASE", "ROLLBACK"))


def test_recorte_normaliza_so_as_grafias_distintas(svc, monkeypatch):
    from freoa_verifica import service
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    for i in range(200):  # muitas decisões, poucas grafias
        conn.execute("INSERT INTO decision(id, court, kind, official_id) VALUES (?,?,'acordao',?)",
                     (f"m{i}", "stf" if i % 2 else "STF", f"om{i}"))
    conn.commit()
    chamadas = []
    original = service.normalize_court
    monkeypatch.setattr(service, "normalize_court", lambda c: chamadas.append(c) or original(c))
    assert svc._acervo_do_tribunal("stf")["n"] == 202
    if service._MATERIALIZED:
        assert len(chamadas) == 3  # "stf", "STF" e "stj", uma vez cada, e não uma por decisão
    else:
        assert len(chamadas) <= 6  # sem MATERIALIZED, no máximo uma vez por grafia em cada agregação


def test_recorte_usa_o_indice_de_tribunal(svc):
    from freoa_verifica import service
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    conn.create_function("fv_court", 1, lambda c: c, deterministic=True)
    plano = "\n".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + service._SQL_ACERVO_TRIBUNAL, ("stf",)))
    assert "idx_decision_court" in plano, plano
    assert not re.search(r"SCAN (?:d|decision)\b(?! USING)", plano.replace("SCAN decision USING COVERING INDEX", "")), plano


def test_recorte_le_um_unico_estado_mesmo_com_escrita_concorrente_no_meio(svc, monkeypatch):
    from freoa_verifica import service
    conn = svc.conn
    _decisoes_do_tribunal(conn)
    esperado = {"n": 2, "recorte": {"desde": "2020-01-05", "ate": "2021-03-01"}, "capturado_em": "2026-02-01T00:00:00Z"}
    outra = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=5)
    original = service.normalize_court
    feito = []

    def com_escrita(c):
        if not feito:  # no meio da instrução: outra conexão grava e confirma
            feito.append(1)
            outra.execute("INSERT INTO decision(id, court, kind, official_id) VALUES ('z','stf','acordao','oz')")
            outra.commit()
        return original(c)

    monkeypatch.setattr(service, "normalize_court", com_escrita)
    try:
        assert svc._acervo_do_tribunal("stf") == esperado  # o estado anterior à escrita, inteiro
        monkeypatch.undo()
        assert svc._acervo_do_tribunal("stf")["n"] == esperado["n"] + 1
    finally:
        outra.close()
    assert not conn.in_transaction


# --- rodada 6: a interrupção propaga ---------------------------------------------------------------------------------------------------------

def test_peso_idf_propaga_a_interrupcao_da_contagem(svc):
    conn = svc.conn
    _indexa(conn, 3)

    def depois(passo, resultado, disparou):
        assert not conn.in_transaction, passo
        if not disparou:
            assert callable(resultado)

    _interrompe_em_cada_passo(conn, lambda: svc._peso_idf(), depois)


def test_contagem_interrompida_nao_cai_no_count_caro(conn):
    _indexa(conn, 3)
    visto = []
    conn.set_trace_callback(visto.append)
    chamadas = [0]

    def uma_vez():
        chamadas[0] += 1
        return 1 if chamadas[0] == 3 else 0

    conn.set_progress_handler(uma_vez, 1)
    try:
        with pytest.raises(sqlite3.OperationalError, match="interrupted"):
            repo.count_decision_index(conn)
    finally:
        conn.set_progress_handler(None, 0)
        conn.set_trace_callback(None)
    assert not _fez_count_do_fts(visto), visto
