"""Busca local: índice de cobertura sobre o conteúdo do FTS e limiar de bm25 na mesma instrução, com resultado
idêntico ao da consulta antiga. O limiar ainda percorre os casamentos (e os empates podem incluir todos); o que cai é a
leitura do texto fora do topo.

A consulta antiga (`_busca_antiga`) fica aqui como referência de igualdade. Acervo 100 % sintético."""
from __future__ import annotations

import random
import re
import sqlite3
from functools import lru_cache

import pytest

from freoa_verifica.store import fts_filtros, repo
from freoa_verifica.store.db import connect

_COM_INDICE: set = set()  # conexões em que semear() também cria o índice de filtros (modo "indice" das fixtures)

GRAFIAS = {
    "stj": ["STJ", "Superior Tribunal de Justiça", "superior tribunal de justica", " stj "],
    "stf": ["STF", "Supremo Tribunal Federal"],
    "tjsp": ["TJSP", "Tribunal de Justiça de São Paulo"],
    "tcu": ["TCU", "Tribunal de Contas da União"],
    "tjdft": ["TJDFT", "TJDF"],
}
CLASSES = ["REsp", "AgRg", "RE", "ADI", "sumula", "HC", ""]
KINDS = ["acordao", "decisao_monocratica", "sumula", "tema"]
VOCAB = [f"palavra{i}" for i in range(400)]


def semear(conn: sqlite3.Connection, n: int, *, casa: float = 0.5, seed: int = 1, iguais: float = 0.0,
           sem_decisao: int = 0, tamanho: int = 40, termo: str = "alfa", comits: bool = True,
           extra_inteiro: int = 0) -> None:
    """Insere n decisões (com fts_decision) em que a fração `casa` contém `termo`; `iguais` é a fração de
    documentos idênticos (empates de score); `sem_decisao` linhas extras só no FTS."""
    rnd = random.Random(seed)
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','x','p','[]')")
    cortes = [g for gs in GRAFIAS.values() for g in gs]
    dec, docs, caps, fts = [], [], [], []
    fixo = f"{termo} " + " ".join(VOCAB[:tamanho])
    for i in range(n):
        court = rnd.choice(cortes)
        oid = f"X-{i}"
        if rnd.random() < iguais:
            ementa = inteiro = fixo
        else:
            palavras = [rnd.choice(VOCAB) for _ in range(tamanho)]
            if rnd.random() < casa:
                palavras.insert(rnd.randrange(len(palavras)), termo)
            ementa = " ".join(palavras[: tamanho // 4])
            inteiro = " ".join(palavras + [rnd.choice(VOCAB) for _ in range(extra_inteiro)])
            if rnd.random() < casa / 4:
                ementa += f" {termo}"
        cls = rnd.choice(CLASSES)
        ano = rnd.randint(2000, 2026)
        julg = f"{ano}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}" if rnd.random() < 0.9 else ""
        pub = f"{ano}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
        dec.append((f"d{i}", court, cls, f"{i}", "Turma", "Rel", julg, pub, rnd.choice(KINDS), oid, "confirmed"))
        caps.append((f"c{i}", "s", f"https://x/{i}", f"https://x/{i}", "2026-01-01T00:00:00Z", 200, "{}", "[]",
                     f"{i:064x}", "text/plain", 1))
        docs.append((f"e{i}", f"d{i}", f"c{i}", "ementa", ementa, "a" * 64, f"2026-01-01 00:00:{i % 60:02d}"))
        docs.append((f"t{i}", f"d{i}", f"c{i}", "inteiro_teor", inteiro if not extra_inteiro else "", "b" * 64, f"2026-01-01 00:00:{i % 60:02d}"))
        fts.append((ementa, inteiro, court, cls, oid))
    for j in range(sem_decisao):
        fts.append((f"{termo} orfa {j}", f"{termo} orfa " + " ".join(rnd.choice(VOCAB) for _ in range(tamanho)),
                    rnd.choice(cortes), "REsp", f"ORFA-{j}"))
    conn.executemany(
        "INSERT INTO decision(id, court, class, number, organ, rapporteur, judgment_date, publication_date, kind,"
        " official_id, identity_status) VALUES (?,?,?,?,?,?,?,?,?,?,?)", dec)
    conn.executemany(
        "INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, redirects_json,"
        " sha256, mime, size) VALUES (?,?,?,?,?,?,?,?,?,?,?)", caps)
    conn.executemany(
        "INSERT INTO decision_document(id, decision_id, capture_id, kind, text, sha256, created_at)"
        " VALUES (?,?,?,?,?,?,?)", docs)
    conn.executemany(
        "INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) VALUES (?,?,?,?,?)", fts)
    if comits:
        conn.commit()
        if conn in _COM_INDICE:
            repo.criar_indice_filtros_decisoes(conn)


def registrar_autoridade(conn: sqlite3.Connection, contador: list[int] | None = None, *,
                         com_cache: bool = True) -> None:
    """Mesma função SQL que `Verifica._juris_textual_corpo` registra (contador opcional de chamadas)."""
    from freoa_verifica.authority import classify_authority
    from freoa_verifica.service import _species_from_meta

    def fv_authority(court, cls, organ, kind):
        if contador is not None:
            contador[0] += 1
        return classify_authority(species=_species_from_meta(court, cls, organ, kind), court=court,
                                  class_name=cls, organ=organ).label
    conn.create_function("fv_authority", 4, lru_cache(maxsize=None)(fv_authority) if com_cache else fv_authority,
                         deterministic=True)


def _busca_antiga(conn, q, *, courts, desde, ate, autoridade_min, limit, offset):
    """Consulta única anterior (e8de10e), cópia fiel, como referência."""
    from freoa_verifica.courts import normalize_court

    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    clauses = ["fts_decision MATCH ?"]
    params = [q]
    if courts is not None:
        clauses.append("fv_court(fts_decision.court) IN (" + ",".join("?" for _ in courts) + ")")
        params.extend(courts)
    date = "COALESCE(NULLIF(d.judgment_date,''), d.publication_date)"
    authority = "fv_authority(fts_decision.court, fts_decision.class, d.organ, d.kind)"
    for bound, op in [(desde, ">="), (ate, "<=")]:
        if bound:
            clauses.append(f"{date} {op} ?")
            params.append(bound)
    minimum = (autoridade_min or "").strip().upper()[:1]
    if minimum in "ABCDE" and minimum:
        clauses.append(f"{authority} <= ?")
        params.append(minimum)
    params.extend([limit, offset])
    rows = conn.execute(f"""
        SELECT fts_decision.ementa, fts_decision.inteiro_teor,
               fts_decision.court, fts_decision.class, fts_decision.official_id,
               bm25(fts_decision, 5.0, 1.0, 0.0, 0.0, 0.0) AS score, d.id AS decision_id,
               d.organ, d.rapporteur, d.number, d.judgment_date, d.publication_date,
               d.authority_attrs_json, d.kind, dd.capture_id, dd.sha256, dd.nivel_prova, c.url AS url_oficial,
               (SELECT capture_id FROM decision_document
                WHERE decision_id=d.id AND kind='inteiro_teor'
                ORDER BY created_at DESC, id DESC LIMIT 1) AS full_capture_id
        FROM fts_decision
        LEFT JOIN decision d ON d.court=fts_decision.court
                            AND d.official_id=fts_decision.official_id
        LEFT JOIN decision_document dd ON dd.id=(
            SELECT id FROM decision_document
            WHERE decision_id=d.id
              AND (kind='inteiro_teor' OR (kind='ementa' AND COALESCE(text,'')!=''))
            ORDER BY CASE WHEN kind='ementa' THEN 0 ELSE 1 END,
                     created_at DESC, id DESC LIMIT 1)
        LEFT JOIN capture c ON c.id=dd.capture_id
        WHERE {' AND '.join(clauses)}
        ORDER BY score, {authority}, {date} DESC, d.id, fts_decision.rowid
        LIMIT ? OFFSET ?
    """, params).fetchall()
    return [dict(row) for row in rows]


SEM_FILTRO = dict(courts=None, desde=None, ate=None, autoridade_min=None)
Q = '"alfa"*'


@pytest.fixture(params=["indice", "sem_indice"])
def banco(tmp_path, request):
    """`indice`: o índice de filtros existe (caminho novo); `sem_indice`: não existe (consulta antiga)."""
    conn = connect(tmp_path / "v.sqlite3")
    registrar_autoridade(conn)
    if request.param == "indice":
        _COM_INDICE.add(conn)
    yield conn
    _COM_INDICE.discard(conn)
    conn.close()


def _tipado(linhas):
    """Linhas como tuplas (chave, tipo, valor): dict == aceita 1 == 1.0 e `True == 1`; aqui o tipo também conta."""
    return [sorted(((k, type(v).__name__, v) for k, v in linha.items()), key=lambda t: t[0]) for linha in linhas]


def _utilizavel(conn):
    return fts_filtros.autorizar(conn) is not None


def _iguais(conn, q=Q, **kw):
    kw = {**SEM_FILTRO, **kw}
    novo = repo.search_local_decisions(conn, q, **kw)
    antigo = _busca_antiga(conn, q, **kw)
    assert novo == antigo and _tipado(novo) == _tipado(antigo)
    return novo


@pytest.fixture
def acervo(banco):
    semear(banco, 400, casa=0.5, seed=7, iguais=0.3, sem_decisao=9, tamanho=14)
    # linhas do FTS sem decisão: official_id nulo e official_id sem decisão correspondente
    banco.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                  "VALUES ('alfa nula', 'alfa', 'STJ', 'REsp', NULL)")
    banco.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                  "VALUES ('alfa nula', 'alfa', 'Supremo Tribunal Federal', '', NULL)")
    banco.commit()
    if banco in _COM_INDICE:
        repo.criar_indice_filtros_decisoes(banco)
    return banco


@pytest.mark.parametrize("limit, offset", [(1, 0), (5, 0), (5, 3), (10, 45), (50, 0), (3, 200), (1000, 0), (7, 1000)])
@pytest.mark.parametrize("filtros", [
    {},
    {"courts": ["stj"]},
    {"courts": ["stj", "stf", "tjdft"]},
    {"courts": ["inexistente"]},
    {"courts": []},
    {"desde": "2010-01-01"},
    {"ate": "2012-06-30"},
    {"desde": "2008-01-01", "ate": "2018-12-31"},
    {"autoridade_min": "C"},
    {"autoridade_min": "a"},
    {"courts": ["stj", "tjsp"], "desde": "2005-01-01", "ate": "2024-01-01", "autoridade_min": "D"},
])
def test_igual_a_consulta_antiga(acervo, filtros, limit, offset):
    _iguais(acervo, limit=limit, offset=offset, **filtros)


def test_resultado_nao_vazio_e_com_grafias_mistas(acervo):
    linhas = _iguais(acervo, limit=60, offset=0, courts=["stj"])
    assert len(linhas) == 60
    assert len({r["court"] for r in linhas}) > 1  # "STJ", "Superior Tribunal de Justiça", " stj "...


def test_linha_do_fts_sem_decisao_aparece_como_antes(acervo):
    linhas = _iguais(acervo, '"orfa"', limit=100, offset=0)
    assert linhas and all(r["decision_id"] is None for r in linhas)
    nulas = _iguais(acervo, '"nula"', limit=10, offset=0, courts=["stf"])
    assert len(nulas) == 1 and nulas[0]["official_id"] is None


def test_empates_de_score_documentos_identicos(banco):
    semear(banco, 150, casa=1.0, seed=3, iguais=1.0, tamanho=10)
    todas = _iguais(banco, limit=1000, offset=0)
    # O tamanho do documento no bm25 inclui court/class: empates em grupos grandes (mesma grafia e classe).
    assert len({r["score"] for r in todas}) < len(todas) / 3
    for limit, offset in [(1, 0), (10, 0), (10, 10), (25, 33), (149, 0), (1, 149), (5, 148)]:
        _iguais(banco, limit=limit, offset=offset)
        _iguais(banco, limit=limit, offset=offset, courts=["stj"], desde="2010-01-01", autoridade_min="E")


def test_empate_parcial_no_limiar(banco):
    semear(banco, 200, casa=0.6, seed=11, iguais=0.5, tamanho=10)
    for limit in range(1, 40, 3):
        for offset in (0, 1, 7):
            _iguais(banco, limit=limit, offset=offset)


def test_limite_maior_que_o_numero_de_casamentos(acervo):
    total = len(_iguais(acervo, '"orfa"', limit=10_000, offset=0))
    assert total == 9
    assert len(_iguais(acervo, '"orfa"', limit=total + 1, offset=0)) == total
    assert _iguais(acervo, '"orfa"', limit=5, offset=total) == []
    assert _iguais(acervo, '"orfa"', limit=5, offset=total + 50) == []


def test_banco_vazio_e_sem_casamentos(banco):
    assert _iguais(banco, limit=10, offset=0) == []
    assert _iguais(banco, limit=10, offset=5, courts=["stj"], desde="2000-01-01", autoridade_min="A") == []
    semear(banco, 20, casa=0.0, seed=2, tamanho=6)
    assert _iguais(banco, '"zzzz"', limit=10, offset=0) == []


@pytest.mark.parametrize("limit, offset", [(0, 0), (0, 5), (-1, 0), (-1, 3), (5, -1)])
def test_limites_degenerados_como_antes(acervo, limit, offset):
    _iguais(acervo, limit=limit, offset=offset)


def test_busca_nao_abre_transacao_nem_savepoint_e_respeita_transacao_do_chamador(acervo):
    comandos: list[str] = []
    acervo.set_trace_callback(lambda s: comandos.append(s.split("\n")[0].strip()[:40]))
    repo.search_local_decisions(acervo, Q, limit=5, offset=0, **{k: v for k, v in SEM_FILTRO.items()})
    assert not acervo.in_transaction
    assert not any(c.startswith(("SAVEPOINT", "RELEASE", "BEGIN", "COMMIT", "ROLLBACK")) for c in comandos)
    comandos.clear()
    acervo.execute("BEGIN")
    repo.search_local_decisions(acervo, Q, limit=5, offset=0, **SEM_FILTRO)
    assert acervo.in_transaction  # a transação do chamador segue aberta
    assert not any(c.startswith(("SAVEPOINT", "RELEASE", "COMMIT", "ROLLBACK")) for c in comandos)
    acervo.execute("ROLLBACK")
    acervo.set_trace_callback(None)

def test_funcoes_caras_rodam_para_o_topo_e_nao_para_todos_os_casamentos(banco):
    semear(banco, 3000, casa=1.0, seed=9, tamanho=12, sem_decisao=0)
    chamadas_autoridade = [0]
    registrar_autoridade(banco, chamadas_autoridade, com_cache=False)
    limit, offset = 5, 3
    chamadas_autoridade[0] = 0
    antigo = _busca_antiga(banco, Q, limit=limit, offset=offset, courts=["stj"], desde=None, ate=None,
                           autoridade_min=None)
    assert chamadas_autoridade[0] >= 3000 / 4  # a consulta antiga chama para todos os casamentos do tribunal
    chamadas_autoridade[0] = 0
    novo = repo.search_local_decisions(banco, Q, courts=["stj"], desde=None, ate=None, autoridade_min=None,
                                       limit=limit, offset=offset)
    assert novo == antigo
    if banco not in _COM_INDICE:  # sem índice é exatamente a consulta de antes (sem limiar): todos os casamentos
        return
    # Autoridade só na ordenação final: proporcional a limit+offset mais os empates no limiar
    assert chamadas_autoridade[0] <= 20 * (limit + offset) and chamadas_autoridade[0] < 3000 / 10


def test_cache_de_autoridade_do_servico(tmp_path, monkeypatch):
    """Passa pelo registro que o serviço faz (`Verifica._registrar_fv_authority`), não por um auxiliar do teste."""
    import freoa_verifica.service as service

    monkeypatch.setenv("FV_OFFLINE", "1")
    chamadas = [0]
    original = service.classify_authority

    def contado(**kw):
        chamadas[0] += 1
        return original(**kw)

    with service.Verifica(tmp_path / "svc") as svc:
        monkeypatch.setattr(service, "classify_authority", contado)
        svc._registrar_fv_authority()
        semear(svc.conn, 2500, casa=1.0, seed=4, tamanho=12)
        linhas = repo.search_local_decisions(svc.conn, Q, limit=10, offset=0,
                                             **{**SEM_FILTRO, "autoridade_min": "C"})
        assert linhas
    assert 0 < chamadas[0] <= 12 * 7 * 4  # por combinação distinta, não por casamento (2.500)


def test_propriedade_corpus_aleatorio_semente_fixa(tmp_path):
    rnd = random.Random(20261214)
    sementes = [rnd.randrange(10**6) for _ in range(6)]
    from freoa_verifica.search import consulta_fts
    consultas = [consulta_fts("alfa palavra1", colunas="ementa inteiro_teor")[0],
                 consulta_fts("alfa palavra2", expanded=True, colunas="ementa inteiro_teor")[0],
                 '"alfa"*', '"alfa"* AND "palavra1"*', '"alfa"* OR "palavra2"*', '"palavra3"* OR "palavra4"*',
                 '"palavra5"*', '"alfa"* AND "palavra6"* AND "palavra7"*']
    total = 0
    for n_semente, semente in enumerate(sementes):
        conn = connect(tmp_path / f"p{n_semente}.sqlite3")
        registrar_autoridade(conn)
        if n_semente % 2 == 0:
            _COM_INDICE.add(conn)
        semear(conn, rnd.choice([30, 90, 160]), casa=rnd.choice([0.2, 0.6, 1.0]), seed=semente,
               iguais=rnd.choice([0.0, 0.3, 0.8]), sem_decisao=rnd.choice([0, 5]), tamanho=rnd.choice([4, 8, 16]))
        for _ in range(60):
            kw = dict(
                courts=rnd.choice([None, ["stj"], ["stf", "tjsp"], ["tcu", "tjdft", "stj"], ["nada"]]),
                desde=rnd.choice([None, "2005-01-01", "2015-06-01"]),
                ate=rnd.choice([None, "2010-12-31", "2024-01-01"]),
                autoridade_min=rnd.choice([None, None, "B", "C", "E", ""]),
                limit=rnd.choice([1, 2, 5, 13, 50, 400]), offset=rnd.choice([0, 0, 1, 4, 20, 200]))
            _iguais(conn, rnd.choice(consultas), **kw)
            total += 1
        _COM_INDICE.discard(conn)
        conn.close()
    assert total == 360


def _decisao_com_court(conn, court, oid, ementa="alfa alfa alfa", com_decisao=True):
    if com_decisao:
        conn.execute("INSERT INTO decision(id, court, kind, official_id, identity_status) "
                     "VALUES (?,?,?,?,?)", (f"dx-{oid}", court, "acordao", oid, "confirmed"))
    repo.index_decision(conn, ementa=ementa, inteiro_teor=ementa, court=court, class_="REsp", official_id=oid)


def _sql_da_busca(conn, q=Q, **kw):
    sqls: list[str] = []
    conn.set_trace_callback(sqls.append)
    try:
        linhas = repo.search_local_decisions(conn, q, **{**SEM_FILTRO, **kw})
    finally:
        conn.set_trace_callback(None)
    return linhas, sqls


@pytest.mark.parametrize("court, pedido", [("\u02e2tj", "stj"), ("\uff33\uff34\uff2a", "stj"),
                                           ("St\u0301j", "stj"), ("STJ\u2122", "stjTM")])
@pytest.mark.parametrize("com_decisao", [True, False])
def test_court_exotico_gravado_so_no_fts_ou_com_decisao(acervo, court, pedido, com_decisao):
    """Regressão: a normalização (NFKD) e o tokenizador divergem; o índice guarda o valor exato do conteúdo."""
    _decisao_com_court(acervo, court, "EXOTICO", com_decisao=com_decisao)
    antigo = _busca_antiga(acervo, Q, courts=[pedido], desde=None, ate=None, autoridade_min=None, limit=500, offset=0)
    assert "EXOTICO" in [r["official_id"] for r in antigo]
    novo, sqls = _sql_da_busca(acervo, courts=[pedido], limit=500, offset=0)
    assert novo == antigo and (acervo not in _COM_INDICE or any(fts_filtros.INDICE in x for x in sqls))
    for limit, offset in [(5, 0), (5, 9)]:
        _iguais(acervo, courts=[pedido, "stf"], limit=limit, offset=offset)




def _banco_indexado(tmp_path, nome, n=40):
    conn = connect(tmp_path / nome)
    registrar_autoridade(conn)
    semear(conn, n, casa=0.8, seed=5, tamanho=8)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"
    assert _utilizavel(conn)
    return conn


def _usa_indice(sqls):
    return any("INDEXED BY " + fts_filtros.INDICE in x for x in sqls)


def _igual_a_antiga(conn, **kw):
    kw = {**SEM_FILTRO, "limit": 50, "offset": 0, **kw}
    esperado = _busca_antiga(conn, Q, **kw)
    obtido = repo.search_local_decisions(conn, Q, **kw)
    return obtido == esperado and _tipado(obtido) == _tipado(esperado), esperado


_FILTROS_PADRAO = [dict(), dict(courts=["stj"]), dict(courts=["stj", "stf"], desde="2005-01-01", autoridade_min="D")]


# --- criação do índice: só pelo comando; a migração não cria nada -------------------------------------------------

def test_comando_cria_o_indice_com_a_definicao_esperada_e_e_idempotente(tmp_path):
    conn = connect(tmp_path / "c.sqlite3")
    semear(conn, 30, casa=1.0, seed=1, tamanho=6)
    assert not _utilizavel(conn)  # a migração não cria o índice
    v0 = fts_filtros.versao_do_esquema(conn)
    resultado = repo.criar_indice_filtros_decisoes(conn)
    assert resultado["status"] == "ok" and resultado["linhas"] == 30 and not conn.in_transaction
    assert fts_filtros.versao_do_esquema(conn) == v0 + 1
    sql = conn.execute("SELECT sql FROM main.sqlite_master WHERE name=?", (fts_filtros.INDICE,)).fetchone()[0]
    assert sql == "CREATE INDEX fts_decision_content_filtros ON fts_decision_content(id, c2, c3, c4)"
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"
    assert fts_filtros.versao_do_esquema(conn) == v0 + 1  # já existia: sem DDL
    assert _utilizavel(conn)


def test_comando_recusa_dentro_de_transacao_aberta_sem_tocar_nela(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    semear(conn, 20, casa=1.0, seed=1, tamanho=6)
    conn.execute("BEGIN")
    conn.execute("UPDATE source SET authority='pendente' WHERE id='s'")
    conn.execute("SAVEPOINT indice_filtros")  # mesmo nome de um savepoint nosso na versão anterior
    resultado = repo.criar_indice_filtros_decisoes(conn)
    assert resultado["status"] == "transacao_aberta" and resultado["detalhe"]
    assert conn.in_transaction
    conn.execute("ROLLBACK TO indice_filtros")  # o savepoint do chamador continua dele e intacto
    conn.execute("RELEASE indice_filtros")
    conn.commit()
    assert conn.execute("SELECT authority FROM source WHERE id='s'").fetchone()[0] == "pendente"
    assert not _utilizavel(conn)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"


@pytest.mark.parametrize("isolamento", [None, "", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"])
def test_comando_nao_abre_transacao_implicita_do_modulo_sqlite3(tmp_path, isolamento):
    conn = connect(tmp_path / "iso.sqlite3")
    semear(conn, 20, casa=1.0, seed=1, tamanho=6)
    conn.isolation_level = isolamento
    comandos: list[str] = []
    conn.set_trace_callback(comandos.append)
    resultado = repo.criar_indice_filtros_decisoes(conn)
    conn.set_trace_callback(None)
    assert resultado["status"] == "ok" and not conn.in_transaction
    assert not any(c.startswith(("BEGIN", "COMMIT", "SAVEPOINT", "RELEASE", "ROLLBACK")) for c in comandos)
    assert sum(c.startswith("CREATE INDEX") for c in comandos) == 1
    assert _utilizavel(conn)


def _banco_para_interromper(tmp_path):
    conn = connect(tmp_path / "ic.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 25, casa=1.0, seed=1, tamanho=6)
    return conn


def _passos(conn, chamar):
    cont = [0]
    conn.set_progress_handler(lambda: cont.__setitem__(0, cont[0] + 1) or 0, 1)
    try:
        chamar()
    finally:
        conn.set_progress_handler(None, 0)
    return cont[0]


def _escolha_de_passos(total):
    return sorted(set(range(1, min(total, 300) + 1)) | set(range(300, total + 2, max(1, total // 120))))


def test_interrupcao_persistente_em_cada_passo_do_comando_deixa_o_indice_inteiro_ou_ausente(tmp_path):
    """Progress handler que, a partir do passo N, cancela tudo (inclusive as chamadas seguintes e a limpeza)."""
    conn = _banco_para_interromper(tmp_path)
    total = _passos(conn, lambda: repo.criar_indice_filtros_decisoes(conn))
    conn.execute(f"DROP INDEX {fts_filtros.INDICE}")
    conn.commit()
    assert total > 20
    for n in _escolha_de_passos(total):
        cont = [0]

        def handler():
            cont[0] += 1
            return 1 if cont[0] >= n else 0

        conn.set_progress_handler(handler, 1)
        try:
            for _ in range(3):  # a interrupção continua valendo nas chamadas seguintes
                try:
                    repo.criar_indice_filtros_decisoes(conn)
                except sqlite3.OperationalError as exc:
                    assert "interrupt" in str(exc).lower() or "schema has changed" in str(exc), exc
                assert not conn.in_transaction, n
        finally:
            conn.set_progress_handler(None, 0)
        existe = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name=?", (fts_filtros.INDICE,)).fetchone()[0]
        assert existe in (0, 1)
        assert _utilizavel(conn) == bool(existe), n  # inteiro (definição esperada) ou ausente
        assert conn.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok"
        conn.execute(f"DROP INDEX IF EXISTS {fts_filtros.INDICE}")
        conn.commit()
    conn.close()


def test_modo_defensivo_do_sqlite_cria_o_indice_ou_recusa_com_clareza(tmp_path):
    conn = connect(tmp_path / "d.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 40, casa=1.0, seed=1, tamanho=6)
    if not hasattr(conn, "setconfig") or not hasattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE"):
        pytest.skip("sqlite3.Connection.setconfig exige Python 3.12+")
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    resultado = repo.criar_indice_filtros_decisoes(conn)
    assert resultado["status"] in ("ok", "indisponivel") and not conn.in_transaction
    if resultado["status"] == "indisponivel":
        assert resultado["detalhe"] and not _utilizavel(conn)
    for kw in _FILTROS_PADRAO:
        assert _igual_a_antiga(conn, **kw)[0]


# --- guarda ---------------------------------------------------------------------------------------------------

_RECRIAR = "DROP INDEX fts_decision_content_filtros; CREATE INDEX fts_decision_content_filtros ON fts_decision_content"


@pytest.mark.parametrize("ddl", [
    "DROP INDEX fts_decision_content_filtros",
    _RECRIAR + "(id, c2, c3)",
    _RECRIAR + "(c2, id, c3, c4)",
    _RECRIAR + "(id, c2, c3, c4) WHERE c2 = 'STJ'",
    _RECRIAR + "(id, c2 COLLATE NOCASE, c3, c4)",
    _RECRIAR + "(id, c2, c3, c4 DESC)",
])
def test_indice_diferente_do_esperado_ou_ausente_dispensa_o_caminho_novo(tmp_path, ddl):
    conn = _banco_indexado(tmp_path, "g.sqlite3")
    conn.executescript(ddl)
    assert not _utilizavel(conn)
    for kw in _FILTROS_PADRAO:
        assert _igual_a_antiga(conn, **kw)[0]
        assert not _usa_indice(_sql_da_busca(conn, limit=5, offset=0, **kw)[1])


@pytest.mark.parametrize("ddl", [
    "CREATE TEMP VIEW fts_decision_content AS SELECT 1 AS id",
    "CREATE TEMP TABLE Fts_Decision_Content(id, c0, c1, c2, c3, c4)",
    "CREATE VIRTUAL TABLE temp.FTS_DECISION USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, "
    "tokenize='unicode61 remove_diacritics 2'); INSERT INTO temp.FTS_DECISION(rowid, ementa, inteiro_teor, court, "
    "class, official_id) VALUES (1, 'alfa', 'alfa', 'STF', 'REsp', 'X-0')",
    "CREATE TEMP TABLE outra(x); CREATE INDEX temp.FTS_DECISION_CONTENT_FILTROS ON outra(x)",
])
def test_objeto_temporario_homonimo_dispensa_o_caminho_novo_e_o_comando_recusa(tmp_path, ddl):
    conn = _banco_indexado(tmp_path, "tmp.sqlite3", n=8)
    conn.executescript(ddl)
    assert not _utilizavel(conn)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "interferencia"
    for kw in _FILTROS_PADRAO:
        assert _igual_a_antiga(conn, **kw)[0]
        assert not _usa_indice(_sql_da_busca(conn, limit=5, offset=0, **kw)[1])


# --- compatibilidade com o FTS5 e com os escritores ----------------------------------------------------------

def _consistente(conn):
    assert conn.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok"
    por_indice = conn.execute("SELECT id, c2, c3, c4 FROM fts_decision_content INDEXED BY fts_decision_content_filtros "
                              "ORDER BY id").fetchall()
    por_tabela = conn.execute("SELECT id, c2, c3, c4 FROM fts_decision_content NOT INDEXED ORDER BY id").fetchall()
    assert [tuple(r) for r in por_indice] == [tuple(r) for r in por_tabela]
    assert _utilizavel(conn)
    for kw in _FILTROS_PADRAO:
        assert _igual_a_antiga(conn, **kw)[0]


@pytest.mark.parametrize("comando", ["rebuild", "optimize", "integrity-check"])
def test_comandos_do_fts5_continuam_funcionando_com_o_indice(tmp_path, comando):
    conn = _banco_indexado(tmp_path, "cmd.sqlite3")
    conn.execute("INSERT INTO fts_decision(fts_decision) VALUES (?)", (comando,))
    conn.commit()
    conn.execute("INSERT INTO fts_decision(fts_decision) VALUES ('integrity-check')")
    _consistente(conn)


def _index_decision_e8de10e(conn, *, ementa="", inteiro_teor="", court="", class_="", official_id=None):
    """`repo.index_decision` de e8de10e, como SQL direto (escritor antigo, que ignora o índice)."""
    if official_id is not None:
        conn.execute("DELETE FROM fts_decision WHERE court=? AND official_id=?", (court, official_id))
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) VALUES (?,?,?,?,?)",
                 (ementa, inteiro_teor, court, class_, official_id))
    conn.commit()


def test_escritores_mantem_o_indice_consistente(tmp_path):
    conn = _banco_indexado(tmp_path, "w.sqlite3", n=60)
    repo.index_decision(conn, ementa="alfa alfa", inteiro_teor="alfa", court="STJ", class_="REsp", official_id="W-1")
    conn.commit()
    _consistente(conn)
    repo.index_decision(conn, ementa="alfa beta", inteiro_teor="alfa", court="STF", class_="RE", official_id="W-1")
    conn.commit()  # reindexa a mesma identidade
    _consistente(conn)
    _index_decision_e8de10e(conn, ementa="alfa antigo", inteiro_teor="alfa", court="TCU", class_="", official_id="W-2")
    _consistente(conn)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('alfa','alfa','STJ','REsp',777)")  # official_id inteiro
    conn.execute("UPDATE fts_decision SET ementa='alfa mudou', court='TJSP' WHERE official_id='W-2'")
    conn.execute("DELETE FROM fts_decision WHERE official_id='X-3'")
    conn.commit()
    _consistente(conn)
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('alfa','alfa','STJ','','DESFEITO')")
    conn.rollback()
    _consistente(conn)
    repo.rebuild_decision_index(conn)
    conn.commit()
    _consistente(conn)


def test_official_id_inteiro_no_fts_preserva_o_valor(tmp_path):
    conn = connect(tmp_path / "i.sqlite3")
    registrar_autoridade(conn)
    for oid in ("123", "124"):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, identity_status, judgment_date) "
                     "VALUES (?,'STJ','acordao',?,'confirmed','2020-01-01')", (f"d{oid}", oid))
    conn.commit()
    repo.index_decision(conn, ementa="alfa", inteiro_teor="alfa", court="STJ", class_="REsp", official_id="123")
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('alfa','alfa','STJ','REsp',124)")
    conn.commit()
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"
    for kw in (dict(), dict(desde="2019-01-01"), dict(courts=["stj"], autoridade_min="E")):
        assert _igual_a_antiga(conn, **kw)[0]
    conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                 "VALUES ('alfa','alfa','STJ','REsp',125)")
    conn.commit()
    for kw in (dict(), dict(courts=["stj"])):
        assert _igual_a_antiga(conn, **kw)[0]
    tipos = sorted(type(r["official_id"]).__name__ for r in
                   repo.search_local_decisions(conn, Q, limit=10, offset=0, **SEM_FILTRO))
    assert tipos == ["int", "int", "str"]


# --- CLI ------------------------------------------------------------------------------------------------------

def test_cli_indice_filtros_decisoes(tmp_path, capsys, monkeypatch):
    from freoa_verifica import cli

    monkeypatch.setenv("FV_OFFLINE", "1")
    with pytest.raises(SystemExit) as saida:
        cli.main(["--home", str(tmp_path), "acervo", "indice-filtros-decisoes", "--json"])
    assert saida.value.code == 0
    assert '"status": "ok"' in capsys.readouterr().out
    conn = connect(tmp_path / "verifica.sqlite3")
    assert _utilizavel(conn)
    conn.close()


def test_cli_indice_filtros_em_query_only_responde_indisponivel(tmp_path, capsys, monkeypatch):
    import json

    from freoa_verifica import cli

    monkeypatch.setenv("FV_OFFLINE", "1")
    with pytest.raises(SystemExit):
        cli.main(["--home", str(tmp_path), "acervo", "indice-filtros-decisoes", "--json"])
    capsys.readouterr()
    conn = connect(tmp_path / "verifica.sqlite3")
    conn.execute(f"DROP INDEX {fts_filtros.INDICE}")
    conn.commit()
    conn.close()
    monkeypatch.setenv("FV_READ_ONLY", "1")
    with pytest.raises(SystemExit) as saida:
        cli.main(["--home", str(tmp_path), "acervo", "indice-filtros-decisoes", "--json"])
    assert saida.value.code == 1
    dados = json.loads(capsys.readouterr().out)
    assert dados["status"] == "indisponivel" and dados["detalhe"]


# --- plano: os filtros saem do índice de cobertura, não da tabela de conteúdo --------------------------------------

def _sql_principal(conn, **kw):
    """A instrução única da busca (limiar em CTE e consulta completa)."""
    sqls: list[str] = []
    conn.set_trace_callback(sqls.append)
    try:
        repo.search_local_decisions(conn, Q, limit=5, offset=3, **{**SEM_FILTRO, **kw})
    finally:
        conn.set_trace_callback(None)
    principais = [s for s in sqls if "WITH limiar" in s]
    assert len(principais) == 1 and not any(s.startswith(("SAVEPOINT", "BEGIN")) for s in sqls)
    return principais[0]


@pytest.mark.parametrize("filtros", [
    dict(courts=["stj"]),
    dict(courts=["stj", "tjdft"], desde="2005-01-01"),
    dict(courts=["stj"], autoridade_min="D"),
    dict(desde="2005-01-01", autoridade_min="D"),
])
def test_plano_da_instrucao_usa_o_indice_de_cobertura_no_limiar_e_na_consulta(tmp_path, filtros):
    conn = _banco_indexado(tmp_path, "pl.sqlite3", n=200)
    plano = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + _sql_principal(conn, **filtros))]
    cobertos = [linha for linha in plano if "COVERING INDEX fts_decision_content_filtros" in linha]
    assert len(cobertos) >= 2, plano  # o limiar e a consulta completa
    assert not any("fts_decision_content" in linha and "COVERING INDEX" not in linha for linha in plano), plano


def _colunas_lidas_pela_busca(conn, **kw):
    """Colunas de fts_decision e de fts_decision_content que a instrução principal referencia (autorizador)."""
    por_sql: list[tuple[str, list]] = []
    atual: list[tuple[str, str]] = []

    def autorizador(acao, tabela, coluna, *_):
        if acao == sqlite3.SQLITE_READ and tabela in ("fts_decision", "fts_decision_content"):
            atual.append((tabela, coluna))
        return sqlite3.SQLITE_OK

    def trace(sql):
        por_sql.append((sql, list(atual)))
        atual.clear()

    conn.set_authorizer(autorizador)
    conn.set_trace_callback(trace)
    try:
        repo.search_local_decisions(conn, Q, limit=5, offset=0, **{**SEM_FILTRO, **kw})
    finally:
        conn.set_authorizer(None)
        conn.set_trace_callback(None)
    principais = [(s, e) for s, e in por_sql if "WITH limiar" in s]
    assert len(principais) == 1 and "INDEXED BY " + fts_filtros.INDICE in principais[0][0]
    return ({c for t, c in principais[0][1] if t == "fts_decision"},
            {c for t, c in principais[0][1] if t == "fts_decision_content"})


@pytest.mark.parametrize("filtros", [dict(courts=["stj"], desde="2005-01-01", ate="2024-01-01", autoridade_min="D"), dict()])
def test_com_o_indice_a_busca_nao_le_court_class_official_id_do_fts(tmp_path, filtros):
    """Regressão: as três colunas (limiar, filtros, ordenação e campos devolvidos) vêm do índice; do FTS só o texto."""
    conn = _banco_indexado(tmp_path, "au.sqlite3", n=200)
    do_fts, do_conteudo = _colunas_lidas_pela_busca(conn, **filtros)
    assert not do_fts & {"court", "class", "official_id"}, do_fts
    assert {"ementa", "inteiro_teor"} <= do_fts
    assert do_conteudo <= {"id", "c2", "c3", "c4"}, do_conteudo


def test_limite_de_variaveis_do_sqlite_dispensa_o_limiar(acervo):
    import sqlite3

    esperado = _busca_antiga(acervo, Q, courts=["stj"], desde=None, ate=None, autoridade_min=None, limit=1, offset=0)
    anterior = acervo.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 4)
    try:
        obtido = repo.search_local_decisions(acervo, Q, courts=["stj"], desde=None, ate=None,
                                             autoridade_min=None, limit=1, offset=0)
        assert obtido == esperado and len(obtido) == 1
        acervo.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 3)
        with pytest.raises(sqlite3.OperationalError):  # a consulta antiga também não cabe: mesmo erro
            _busca_antiga(acervo, Q, courts=["stj"], desde=None, ate=None, autoridade_min=None, limit=1, offset=0)
        with pytest.raises(sqlite3.OperationalError):
            repo.search_local_decisions(acervo, Q, courts=["stj"], desde=None, ate=None, autoridade_min=None,
                                        limit=1, offset=0)
    finally:
        acervo.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, anterior)


def test_conexao_somente_leitura_e_query_only(tmp_path):
    import sqlite3
    caminho = tmp_path / "ro.sqlite3"
    conn = connect(caminho)
    registrar_autoridade(conn)
    semear(conn, 200, casa=0.6, seed=8, tamanho=10)
    esperado = _busca_antiga(conn, Q, courts=["stj"], desde="2010-01-01", ate=None, autoridade_min="C",
                             limit=10, offset=0)
    conn.execute("PRAGMA query_only=ON")  # o que FV_READ_ONLY ativa no serviço
    assert repo.search_local_decisions(conn, Q, courts=["stj"], desde="2010-01-01", ate=None,
                                       autoridade_min="C", limit=10, offset=0) == esperado
    conn.close()
    ro = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    registrar_autoridade(ro)
    try:
        assert repo.search_local_decisions(ro, Q, courts=["stj"], desde="2010-01-01", ate=None,
                                           autoridade_min="C", limit=10, offset=0) == esperado
    finally:
        ro.close()


def test_limites_fora_do_inteiro_do_sqlite_e_erros_de_composicao(acervo):
    assert _iguais(acervo, limit=2, offset=2**63 - 1) == []
    assert _iguais(acervo, limit=2**63 - 1, offset=0)
    with pytest.raises(sqlite3.OperationalError):  # sintaxe inválida: o mesmo erro da consulta única
        repo.search_local_decisions(acervo, '"alfa" AND', limit=5, offset=0, **SEM_FILTRO)


# --- transações da busca, índice alheio, conteúdo externo e fallback ---------------------------------------------

@pytest.mark.parametrize("com_transacao", [False, True])
@pytest.mark.parametrize("filtros", [dict(), dict(courts=["stj"], desde="2005-01-01", autoridade_min="D")])
def test_interrupcao_persistente_em_cada_passo_da_busca_nao_muda_a_transacao_do_chamador(tmp_path, com_transacao, filtros):
    """Progress handler real que, a partir do passo N, cancela tudo, inclusive as chamadas seguintes e a limpeza:
    a busca não pode deixar transação aberta (nem fechar a do chamador) e as escritas anteriores do chamador sobrevivem."""
    conn = _banco_indexado(tmp_path, "ib.sqlite3", n=14)

    def buscar():
        return repo.search_local_decisions(conn, Q, limit=3, offset=2, **{**SEM_FILTRO, **filtros})

    esperado = buscar()
    total = _passos(conn, buscar)
    assert total > 50
    for n in _escolha_de_passos(total):
        if com_transacao:
            conn.execute("BEGIN")
            conn.execute("UPDATE source SET authority='pendente' WHERE id='s'")
        cont = [0]

        def handler():
            cont[0] += 1
            return 1 if cont[0] >= n else 0

        conn.set_progress_handler(handler, 1)
        interrompidas = 0
        try:
            for _ in range(3):
                try:
                    obtido = buscar()
                except sqlite3.OperationalError as exc:
                    assert "interrupt" in str(exc).lower() or "schema has changed" in str(exc), exc
                    interrompidas += 1
                else:
                    assert _tipado(obtido) == _tipado(esperado)
                assert conn.in_transaction == com_transacao, n
        finally:
            conn.set_progress_handler(None, 0)
        if com_transacao:
            assert conn.execute("SELECT authority FROM source WHERE id='s'").fetchone()[0] == "pendente", n
            conn.rollback()
        assert not conn.in_transaction
        assert interrompidas in (0, 3)
    assert _tipado(buscar()) == _tipado(esperado)
    conn.close()


@pytest.mark.parametrize("ddl", [
    f"CREATE INDEX {fts_filtros.INDICE} ON fts_decision_content(id, c2)",
    f"CREATE UNIQUE INDEX {fts_filtros.INDICE} ON fts_decision_content(id, c2, c3, c4)",
    f"CREATE INDEX {fts_filtros.INDICE.upper()} ON outra(x)",
    f"CREATE UNIQUE INDEX {fts_filtros.INDICE} ON outra(x)",  # regressão: era apagado e perdia a unicidade
])
def test_comando_recusa_indice_alheio_ou_de_outra_definicao_sem_apagar(tmp_path, ddl):
    conn = connect(tmp_path / "al2.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 10, casa=1.0, seed=1, tamanho=6)
    conn.execute("CREATE TABLE outra(x)")
    conn.execute(ddl)
    conn.commit()
    antes = conn.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()
    resultado = repo.criar_indice_filtros_decisoes(conn)
    assert resultado["status"] == "interferencia" and fts_filtros.INDICE in resultado["detalhe"]
    assert conn.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall() == antes
    assert _igual_a_antiga(conn)[0]


def _recriar_fts_com(conn, ddl_fts, *, conteudo_ordinario=True, textos=False):
    """Troca o FTS por outro de DDL comum: `fts_decision_content` vira tabela ordinária e o FTS aponta para outra."""
    conn.execute("DROP TABLE fts_decision")
    if textos:
        conn.execute("CREATE TABLE textos(id INTEGER PRIMARY KEY, ementa, inteiro_teor, court, class, official_id)")
    if conteudo_ordinario:
        conn.execute("CREATE TABLE fts_decision_content(id INTEGER PRIMARY KEY, c0, c1, c2, c3, c4)")
    conn.execute(ddl_fts)


@pytest.mark.parametrize("opcao", ["content='textos', content_rowid='id'", "content=''"])
def test_fts_de_conteudo_externo_ou_vazio_com_tabela_homonima_nao_usa_o_indice(tmp_path, opcao):
    """Regressão: DDL comum cria `fts_decision_content` ordinária e um FTS com `content=`; a guarda aceitava e a
    busca devolvia 0 linhas ou a evidência da decisão errada."""
    conn = connect(tmp_path / "ext.sqlite3")
    registrar_autoridade(conn)
    conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('s','x','p','[]')")
    for i, court in enumerate(["STJ", "STF", "STJ"]):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, identity_status) VALUES (?,?,?,?,?)",
                     (f"d{i}", court, "acordao", f"X-{i}", "confirmed"))
    _recriar_fts_com(conn, "CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, "
                     f"official_id UNINDEXED, {opcao})", textos="textos" in opcao)
    if "textos" in opcao:
        conn.executemany("INSERT INTO textos VALUES (?,?,?,?,?,?)",
                         [(i + 1, "alfa", "alfa", c, "REsp", f"X-{i}") for i, c in enumerate(["STJ", "STF", "STJ"])])
        conn.execute("INSERT INTO fts_decision(fts_decision) VALUES ('rebuild')")
    conn.executemany("INSERT INTO fts_decision_content VALUES (?,?,?,?,?,?)",
                     [(i + 1, "x", "y", "TJSP", "RE", f"Y-{i}") for i in range(3)])  # conteúdo enganoso
    conn.execute(f"CREATE INDEX {fts_filtros.INDICE} ON fts_decision_content(id, c2, c3, c4)")
    conn.commit()
    assert not _utilizavel(conn)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "layout_incompativel"
    for kw in (dict(), dict(courts=["stj"]), dict(courts=["tjsp"])):
        ok, esperado = _igual_a_antiga(conn, **kw)
        assert ok
    novo, sqls = _sql_da_busca(conn, limit=5, offset=0)
    assert not _usa_indice(sqls)


@pytest.mark.parametrize("ddl, esperado", [
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED)", True),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, "
     "tokenize='unicode61 remove_diacritics 2')", True),
    ("create virtual table fts_decision using fts5 (ementa ,inteiro_teor ,court ,class ,official_id\tUNINDEXED ,\n tokenize = 'porter')", True),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, prefix='2')", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, detail=none)", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, columnsize=0)", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id)", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, class, court, official_id UNINDEXED)", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, tokenize='a', tokenize='b')", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa,\u00a0inteiro_teor, court, class, official_id UNINDEXED)", False),
    ("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, content='t')", False),
])
def test_definicao_do_fts_aceita_so_o_conteudo_interno_conhecido(ddl, esperado):
    assert (fts_filtros._DEF_FTS.fullmatch(ddl) is not None) is esperado


def test_erro_da_consulta_indexada_sem_ddl_concorrente_nao_vira_fallback(tmp_path, monkeypatch):
    """Mutante: aceitar qualquer OperationalError como fallback. Erro exclusivo da consulta com índice (simulado na
    montagem dessa consulta), sem mudança do esquema, tem de chegar ao chamador SEM que a consulta antiga rode."""
    conn = _banco_indexado(tmp_path, "fb.sqlite3", n=10)
    chamadas: list[bool] = []
    original = repo._busca

    def espiao(c, *a, usar_indice, **kw):
        chamadas.append(usar_indice)
        if usar_indice:
            raise sqlite3.OperationalError("falha exclusiva da consulta com índice")
        return original(c, *a, usar_indice=usar_indice, **kw)

    monkeypatch.setattr(repo, "_busca", espiao)
    with pytest.raises(sqlite3.OperationalError, match="exclusiva"):
        repo.search_local_decisions(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    assert chamadas == [True]  # a antiga NÃO rodou


# --- corrida entre a guarda e a consulta, comando, nomes de coluna, xinfo, sem índice --------------------------------

class _Gancho:
    """Conexão que executa `acao()` uma vez, imediatamente antes da `ocorrencia`-ésima instrução que começa com `prefixo`."""

    def __init__(self, conn, prefixo, acao, ocorrencia=1):
        self._c, self._prefixo, self._acao, self._falta, self.disparou = conn, prefixo, acao, ocorrencia, False

    def __getattr__(self, nome):
        return getattr(self._c, nome)

    def execute(self, sql, *a):
        if not self.disparou and sql.lstrip().startswith(self._prefixo):
            self._falta -= 1
            if self._falta == 0:
                self.disparou = True
                self._acao()
        return self._c.execute(sql, *a)


def _trocar_por_fts_externo(caminho, *, conteudo_enganoso, homonima=True):
    """Outra conexão confirma DDL que troca o FTS interno por um externo (textos preservados em `textos`) e, com
    `homonima`, cria uma tabela ordinária `fts_decision_content` com o índice de nome e definição exatos."""
    b = connect(caminho)
    b.execute("BEGIN IMMEDIATE")
    b.execute("CREATE TABLE textos(id INTEGER PRIMARY KEY, ementa, inteiro_teor, court, class, official_id)")
    b.execute("INSERT INTO textos SELECT rowid, ementa, inteiro_teor, court, class, official_id FROM fts_decision")
    b.execute("DROP TABLE fts_decision")
    if homonima:
        b.execute("CREATE TABLE fts_decision_content(id INTEGER PRIMARY KEY, c0, c1, c2, c3, c4)")
        if conteudo_enganoso:  # a linha 1 do conteúdo traz a identidade de outra decisão
            b.execute("INSERT INTO fts_decision_content VALUES (1, 'x', 'y', 'STJ', 'REsp', 'X-1')")
    b.execute("CREATE VIRTUAL TABLE fts_decision USING fts5(ementa, inteiro_teor, court, class, official_id UNINDEXED, "
              "content='textos', content_rowid='id')")
    b.execute("INSERT INTO fts_decision(fts_decision) VALUES ('rebuild')")
    if homonima:
        b.execute(f"CREATE INDEX {fts_filtros.INDICE} ON fts_decision_content(id, c2, c3, c4)")
    b.execute("COMMIT")
    b.close()


# O DDL cai antes da consulta indexada ou entre as leituras de catálogo da guarda (a última delas é a do esquema temp).
_ANTES_DA_CONSULTA, _AO_FINAL_DA_GUARDA = "WITH limiar", "SELECT 1 FROM sqlite_temp_master"


@pytest.mark.parametrize("antes_de", [_ANTES_DA_CONSULTA, _AO_FINAL_DA_GUARDA])
@pytest.mark.parametrize("conteudo_enganoso", [False, True])
@pytest.mark.parametrize("filtros", [dict(), dict(courts=["stj", "stf", "tjsp", "tcu", "tjdft"])])
def test_ddl_de_outra_conexao_entre_a_guarda_e_a_busca_nao_devolve_zero_falso_nem_evidencia_errada(
        tmp_path, antes_de, conteudo_enganoso, filtros):
    """Regressão: a guarda passava, outra conexão trocava o esquema e a busca com índice devolvia 0 linhas ou a
    evidência de outra decisão. O cookie do esquema lido antes da guarda e depois da busca descarta o resultado.
    Mutante: ler o cookie depois da guarda (só o DDL no meio da guarda o mostra: 0 linhas em vez de 8)."""
    caminho = tmp_path / "corrida.sqlite3"
    base = _banco_indexado(tmp_path, "corrida.sqlite3", n=10)
    base.close()
    a = connect(caminho)
    registrar_autoridade(a)
    gancho = _Gancho(a, antes_de, lambda: _trocar_por_fts_externo(caminho, conteudo_enganoso=conteudo_enganoso))
    obtido = repo.search_local_decisions(gancho, Q, limit=50, offset=0, **{**SEM_FILTRO, **filtros})
    assert gancho.disparou
    esperado = _busca_antiga(a, Q, limit=50, offset=0, **{**SEM_FILTRO, **filtros})
    assert len(esperado) >= 5 and _tipado(obtido) == _tipado(esperado)
    # a evidência de cada texto é a da sua própria decisão
    assert {r["official_id"]: r["decision_id"] for r in obtido} == {r["official_id"]: "d" + r["official_id"][2:] for r in obtido}
    assert not _utilizavel(a)


@pytest.mark.parametrize("conteudo_enganoso", [False, True])
def test_comando_nao_diz_ok_se_outra_conexao_troca_o_esquema_antes_do_ddl(tmp_path, conteudo_enganoso):
    caminho = tmp_path / "cmd.sqlite3"
    conn = connect(caminho)
    semear(conn, 10, casa=1.0, seed=1, tamanho=6)
    conn.close()
    a = connect(caminho)
    gancho = _Gancho(a, "CREATE INDEX", lambda: _trocar_por_fts_externo(caminho, conteudo_enganoso=conteudo_enganoso))
    # o índice do outro lado já tem o nome; o IF NOT EXISTS do comando não faz nada e o esquema mudou desde a guarda
    resultado = repo.criar_indice_filtros_decisoes(gancho)
    assert gancho.disparou
    assert resultado["status"] == "interferencia" and "mudou" in resultado["detalhe"]
    # nada foi apagado: o índice do outro lado continua lá
    assert a.execute("SELECT COUNT(*) FROM sqlite_master WHERE name=?", (fts_filtros.INDICE,)).fetchone()[0] == 1


# --- nomes das colunas na grafia exata e colunas geradas/ocultas ---------------------------------------------------

def _fts_com_colunas(tmp_path, nome, colunas):
    conn = connect(tmp_path / nome)
    registrar_autoridade(conn)
    conn.execute("DROP TABLE fts_decision")
    conn.execute(f"CREATE VIRTUAL TABLE fts_decision USING fts5({colunas}, tokenize='unicode61 remove_diacritics 2')")
    conn.executemany("INSERT INTO fts_decision VALUES (?,?,?,?,?)",
                     [(f"alfa {i}", "alfa", "STJ" if i % 2 else "STF", "REsp", f"X-{i}") for i in range(6)])
    conn.commit()
    return conn


@pytest.mark.parametrize("colunas", [
    "ementa, inteiro_teor, COURT, Class, Official_Id UNINDEXED",
    "Ementa, inteiro_teor, court, class, official_id UNINDEXED",
    "ementa, inteiro_teor, court, CLASS, official_id UNINDEXED",
])
def test_colunas_do_fts_com_outra_caixa_nao_usam_o_indice_e_as_chaves_ficam_iguais(tmp_path, colunas):
    """Regressão: a consulta antiga devolve as chaves como foram declaradas (`COURT`); a com índice, aliases fixos."""
    conn = _fts_com_colunas(tmp_path, "caixa.sqlite3", colunas)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "layout_incompativel"
    conn.execute(fts_filtros.SQL_INDICE)  # mesmo com o índice colocado à mão
    conn.commit()
    assert not _utilizavel(conn)
    novo = repo.search_local_decisions(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    antigo = _busca_antiga(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    assert [list(r) for r in novo] == [list(r) for r in antigo] and _tipado(novo) == _tipado(antigo)


def test_coluna_gerada_na_tabela_de_conteudo_nao_usa_o_indice(tmp_path):
    """`table_info` esconde colunas geradas; `table_xinfo` as mostra."""
    conn = _banco_indexado(tmp_path, "gen.sqlite3", n=8)
    conn.execute("ALTER TABLE fts_decision_content ADD COLUMN c5 AS (c4)")
    conn.commit()
    assert [r[1] for r in conn.execute("PRAGMA table_info(fts_decision_content)")] == fts_filtros.LAYOUT_CONTEUDO
    assert not fts_filtros.layout_compativel(conn) and not _utilizavel(conn)
    for kw in _FILTROS_PADRAO:
        assert _igual_a_antiga(conn, **kw)[0]


@pytest.mark.parametrize("ddl_id", ["id", "id INTEGER", "id TEXT PRIMARY KEY", "id INTEGER UNIQUE"])
def test_tabela_de_conteudo_com_id_sem_chave_inteira_nao_usa_o_indice(tmp_path, ddl_id):
    """Mutante: ignorar tipo e chave primária de `id`. Mesmos nomes de coluna, chave incompatível."""
    conn = _banco_indexado(tmp_path, "pk.sqlite3", n=8)
    conn.execute("DROP TABLE fts_decision_content")
    conn.execute(f"CREATE TABLE fts_decision_content({ddl_id}, c0, c1, c2, c3, c4)")
    conn.execute(fts_filtros.SQL_INDICE)
    conn.commit()
    assert fts_filtros.indice_como_esperado(conn) and not fts_filtros.interferencia(conn)
    assert not fts_filtros.layout_compativel(conn) and not _utilizavel(conn)


# --- sem o índice: exatamente a consulta de antes ------------------------------------------------------------------

@pytest.mark.parametrize("filtros", [dict(), dict(courts=["stj"]), dict(courts=["inexistente"], autoridade_min="C")])
def test_sem_indice_a_instrucao_e_a_de_antes_com_um_match_e_sem_cte(tmp_path, filtros):
    conn = connect(tmp_path / "sem.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 60, casa=0.7, seed=2, tamanho=8)
    assert not _utilizavel(conn)
    novo, sqls = _sql_da_busca(conn, limit=10, offset=3, **filtros)
    assert novo == _busca_antiga(conn, Q, **{**SEM_FILTRO, **filtros, "limit": 10, "offset": 3})
    principais = [x for x in sqls if "SELECT fts_decision.ementa" in x]
    assert len(principais) == 1
    assert principais[0].count("MATCH") == 1 and "WITH" not in principais[0] and "INDEXED BY" not in principais[0]
    assert "fts_decision_content" not in principais[0] and "bm25" in principais[0]
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = ?", (fts_filtros.INDICE,)).fetchone()[0] == 0


# --- erros de catálogo ------------------------------------------------------------------------------------------------

def _negar_pragma(conn, trecho):
    def autorizador(acao, a1, a2, *_):
        if acao == sqlite3.SQLITE_PRAGMA and trecho in (a1 or ""):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(autorizador)


@pytest.mark.parametrize("pragma", ["table_xinfo", "schema_version"])
def test_erro_de_leitura_do_catalogo_e_indisponivel_no_comando_e_dispensa_o_indice_na_busca(tmp_path, pragma):
    conn = connect(tmp_path / "cat.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 20, casa=1.0, seed=1, tamanho=6)
    _negar_pragma(conn, pragma)
    resultado = repo.criar_indice_filtros_decisoes(conn)
    assert resultado["status"] == "indisponivel" and resultado["detalhe"]
    conn.set_authorizer(None)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"
    _negar_pragma(conn, pragma)  # com o índice existente, a busca só dispensa a otimização
    novo = repo.search_local_decisions(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    conn.set_authorizer(None)
    assert novo == _busca_antiga(conn, Q, limit=5, offset=0, **SEM_FILTRO)


def test_interrupcao_durante_o_create_index_chega_ao_chamador_e_nao_vira_indisponivel(tmp_path):
    """Mutante: converter a interrupção do `CREATE INDEX` em `indisponivel`."""
    conn = connect(tmp_path / "ii.sqlite3")
    semear(conn, 30, casa=1.0, seed=1, tamanho=6)
    atual = [""]
    conn.set_trace_callback(lambda sql: atual.__setitem__(0, sql))
    conn.set_progress_handler(lambda: 1 if atual[0].startswith("CREATE INDEX") else 0, 1)
    try:
        with pytest.raises(sqlite3.OperationalError, match="interrupt"):
            repo.criar_indice_filtros_decisoes(conn)
    finally:
        conn.set_progress_handler(None, 0)
        conn.set_trace_callback(None)
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name=?", (fts_filtros.INDICE,)).fetchone()[0] == 0


def test_mensagens_dos_status_do_comando(tmp_path):
    conn = connect(tmp_path / "msg.sqlite3")
    semear(conn, 10, casa=1.0, seed=1, tamanho=6)
    conn.execute("CREATE TEMP TABLE fts_decision_content(x)")
    r = repo.criar_indice_filtros_decisoes(conn)
    assert r["status"] == "interferencia" and "temporário" in r["detalhe"] and "nome" not in r["detalhe"].split(";")[0][:20]
    conn.execute("DROP TABLE temp.fts_decision_content")
    conn.execute("BEGIN")
    r = repo.criar_indice_filtros_decisoes(conn)
    assert r["status"] == "transacao_aberta" and "COMMIT" in r["detalhe"]
    conn.rollback()


# --- limiar: folga e fronteira ----------------------------------------------------------------------------------------

def test_expressao_do_limiar_leva_as_duas_folgas(tmp_path):
    """Mutante: remover as folgas mantendo a quantidade de parâmetros. O SQL traz os valores no trace."""
    conn = _banco_indexado(tmp_path, "fg.sqlite3", n=30)
    sqls: list[str] = []
    conn.set_trace_callback(sqls.append)
    repo.search_local_decisions(conn, Q, limit=3, offset=0, **SEM_FILTRO)
    conn.set_trace_callback(None)
    principal = next(x for x in sqls if "WITH limiar" in x)
    folgas = re.search(r"SELECT s \+ abs\(s\) \* (\S+) \+ (\S+) FROM limiar", principal)
    assert folgas and (float(folgas[1]), float(folgas[2])) == (1e-9, 1e-300)


def test_fronteira_do_limiar_e_a_posicao_limit_mais_offset_menos_um(acervo):
    """K = limit+offset (2**63 aqui) não cabe no inteiro do SQLite, mas o OFFSET da CTE é K-1 = 2**63 - 1, que cabe:
    a CTE roda. Com um a mais, K-1 não cabe e não há limiar."""
    if acervo not in _COM_INDICE:
        pytest.skip("só o caminho com índice tem limiar")
    sqls: list[str] = []
    for limit, offset, com_cte in [(2**62, 2**62, True), (2**62, 2**62 + 1, False)]:
        sqls.clear()
        acervo.set_trace_callback(sqls.append)
        _iguais(acervo, limit=limit, offset=offset)
        acervo.set_trace_callback(None)
        assert any("WITH limiar" in x for x in sqls if "SELECT fts_decision.ementa" in x) is com_cte


# --- ordem do cookie, queda do esquema, cancelamento único e o comando sob DDL concorrente ---------------------------

def _derrubar_indice(caminho):
    b = connect(caminho)
    b.execute(f"DROP INDEX {fts_filtros.INDICE}")
    b.close()


@pytest.mark.parametrize("acao", ["sem_tabela_homonima", "derruba_o_indice"])
def test_ddl_concorrente_que_faz_a_consulta_indexada_falhar_cai_na_antiga(tmp_path, acao):
    """O DDL de outra conexão derruba a tabela de conteúdo (ou só o índice) depois da guarda: a instrução indexada falha
    com `no such table` ou `no such index`; como o cookie mudou, a busca refaz na consulta antiga e, nos dois casos,
    a antiga roda uma vez."""
    caminho = tmp_path / "queda.sqlite3"
    _banco_indexado(tmp_path, "queda.sqlite3", n=10).close()
    a = connect(caminho)
    registrar_autoridade(a)
    if acao == "derruba_o_indice":
        mudar = lambda: _derrubar_indice(caminho)  # noqa: E731
    else:
        mudar = lambda: _trocar_por_fts_externo(caminho, conteudo_enganoso=False, homonima=False)  # noqa: E731
    gancho = _Gancho(a, _ANTES_DA_CONSULTA, mudar)
    sqls: list[str] = []
    a.set_trace_callback(sqls.append)
    obtido = repo.search_local_decisions(gancho, Q, limit=50, offset=0, **SEM_FILTRO)
    a.set_trace_callback(None)
    assert gancho.disparou
    assert len([x for x in sqls if "SELECT fts_decision.ementa" in x and "WITH" not in x]) == 1
    assert _tipado(obtido) == _tipado(_busca_antiga(a, Q, limit=50, offset=0, **SEM_FILTRO)) and len(obtido) >= 5


def test_comando_nao_diz_ok_nem_conta_linhas_da_tabela_errada_se_o_esquema_muda_na_guarda_final(tmp_path):
    """O DDL de outra conexão cai depois do CREATE INDEX, dentro da guarda final: o cookie é lido por último."""
    caminho = tmp_path / "final.sqlite3"
    conn = connect(caminho)
    semear(conn, 10, casa=1.0, seed=1, tamanho=6)
    conn.close()
    a = connect(caminho)
    gancho = _Gancho(a, "SELECT sql FROM main.sqlite_master WHERE type='index'",
                     lambda: _trocar_por_fts_externo(caminho, conteudo_enganoso=True), ocorrencia=2)
    resultado = repo.criar_indice_filtros_decisoes(gancho)
    assert gancho.disparou
    assert resultado["status"] == "interferencia" and "linhas" not in resultado


class _CancelaUmaVez:
    """Progress handler real que cancela UMA vez, na `ocorrencia`-ésima execução de instrução que começa por `prefixo`
    (o cancelamento do chamador não se repete, como `Connection.interrupt()` de outra thread)."""

    def __init__(self, conn, prefixo, ocorrencia=1):
        self.conn, self.prefixo, self.falta, self.atual, self.disparos = conn, prefixo, ocorrencia, "", 0
        conn.set_trace_callback(self._trace)
        conn.set_progress_handler(self._handler, 1)

    def _trace(self, sql):
        self.atual = sql
        if sql.startswith(self.prefixo):
            self.falta -= 1

    def _handler(self):
        if self.falta == 0 and self.atual.startswith(self.prefixo) and not self.disparos:
            self.disparos += 1
            return 1
        return 0

    def soltar(self):
        self.conn.set_progress_handler(None, 0)
        self.conn.set_trace_callback(None)


@pytest.mark.parametrize("prefixo, ocorrencia", [
    ("PRAGMA main.schema_version", 1),     # `autorizar`, antes da guarda
    ("PRAGMA main.table_xinfo(fts_decision)", 1),  # dentro da guarda
    ("PRAGMA main.schema_version", 2),     # `mudou`, depois da consulta
])
def test_cancelamento_unico_na_guarda_ou_na_conferencia_do_cookie_chega_ao_chamador(tmp_path, prefixo, ocorrencia):
    """Mutantes: `autorizar` ou `mudou` engolindo a interrupção. O cancelamento não se repete, então a consulta antiga
    que viria depois não o repete por acidente."""
    conn = _banco_indexado(tmp_path, "cu.sqlite3")
    cancela = _CancelaUmaVez(conn, prefixo, ocorrencia)
    try:
        with pytest.raises(sqlite3.OperationalError, match="interrupt"):
            repo.search_local_decisions(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    finally:
        cancela.soltar()
    assert cancela.disparos == 1 and not conn.in_transaction
    assert _iguais(conn, courts=["stj"], limit=5, offset=0) is not None


def test_falha_ao_reler_o_cookie_conta_como_mudanca_e_refaz_na_consulta_antiga(tmp_path):
    """Mutante: `mudou` respondendo "não mudou" quando a leitura falha."""
    conn = _banco_indexado(tmp_path, "falha.sqlite3", n=10)
    vistas = [0]

    class _Falha:
        def __getattr__(self, nome):
            return getattr(conn, nome)

        def execute(self, sql, *a):
            if sql.startswith("PRAGMA main.schema_version"):
                vistas[0] += 1
                if vistas[0] == 2:
                    raise sqlite3.OperationalError("disk I/O error")
            return conn.execute(sql, *a)

    sqls: list[str] = []
    conn.set_trace_callback(sqls.append)
    obtido = repo.search_local_decisions(_Falha(), Q, limit=50, offset=0, **SEM_FILTRO)
    conn.set_trace_callback(None)
    principais = [x for x in sqls if "SELECT fts_decision.ementa" in x]
    assert len(principais) == 2 and "INDEXED BY" in principais[0] and "INDEXED BY" not in principais[1]
    assert obtido == _busca_antiga(conn, Q, limit=50, offset=0, **SEM_FILTRO)


def test_cancelamento_da_consulta_indexada_chega_ao_chamador_mesmo_com_ddl_concorrente(tmp_path):
    """Mutante: tratar a interrupção da consulta indexada como queda do esquema e refazer na antiga. O DDL de outra
    conexão confirma no passo 50 da consulta e o cancelamento (único) vem no passo 100."""
    caminho = tmp_path / "cdc.sqlite3"
    _banco_indexado(tmp_path, "cdc.sqlite3", n=300).close()
    a = connect(caminho)
    registrar_autoridade(a)
    atual, passos = [""], [0]
    a.set_trace_callback(lambda sql: sql.startswith("--") or atual.__setitem__(0, sql))  # "--": instrução interna do FTS5

    def handler():
        if not atual[0].startswith("WITH limiar"):
            return 0
        passos[0] += 1
        if passos[0] == 50:
            _derrubar_indice(caminho)
        return 1 if passos[0] == 100 else 0

    a.set_progress_handler(handler, 1)
    try:
        with pytest.raises(sqlite3.OperationalError, match="interrupt"):
            repo.search_local_decisions(a, Q, limit=50, offset=0, **SEM_FILTRO)
    finally:
        a.set_progress_handler(None, 0)
        a.set_trace_callback(None)
    assert passos[0] >= 100


def test_autorizador_que_ignora_o_pragma_do_cookie_dispensa_o_indice_e_o_comando_responde_indisponivel(tmp_path):
    """`SQLITE_IGNORE` no PRAGMA `schema_version` faz a leitura não devolver linha: é falha de leitura do catálogo, não
    TypeError."""
    conn = connect(tmp_path / "ign.sqlite3")
    registrar_autoridade(conn)
    semear(conn, 20, casa=1.0, seed=1, tamanho=6)
    conn.set_authorizer(lambda acao, a1, *_: sqlite3.SQLITE_IGNORE if (
        acao == sqlite3.SQLITE_PRAGMA and a1 == "schema_version") else sqlite3.SQLITE_OK)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "indisponivel"
    conn.set_authorizer(None)
    assert repo.criar_indice_filtros_decisoes(conn)["status"] == "ok"
    conn.set_authorizer(lambda acao, a1, *_: sqlite3.SQLITE_IGNORE if (
        acao == sqlite3.SQLITE_PRAGMA and a1 == "schema_version") else sqlite3.SQLITE_OK)
    obtido = repo.search_local_decisions(conn, Q, limit=5, offset=0, **SEM_FILTRO)
    conn.set_authorizer(None)
    assert obtido == _busca_antiga(conn, Q, limit=5, offset=0, **SEM_FILTRO)
