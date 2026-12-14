"""Rodada 5: plano das duas agregações do recorte com estatísticas enviesadas (ANALYZE), CTE sem MATERIALIZED,
índice ausente, tipos de documento e datas no recorte, e peso IDF de índice vazio."""
import math
import re
import sqlite3

import pytest

from freoa_verifica import service
from freoa_verifica.courts import normalize_court
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    with Verifica(tmp_path / "h") as s:
        yield s


def _acervo_enviesado(conn, n=20000):
    """`n` decisões de um tribunal (1 documento cada) e uma só do tribunal procurado, com ANALYZE."""
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    conn.executemany("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES (?,?,'acordao',?,?)",
                     [(f"d{i}", "stj" if i == 0 else "stf", f"o{i}", "2020-01-01") for i in range(n)])
    conn.executemany("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
                     "redirects_json, sha256, size) VALUES (?, 's', 'u', 'u', '2026-01-01T00:00:00Z', 200, '{}', '[]', ?, 1)",
                     [(f"c{i}", f"h{i}") for i in range(n)])
    conn.executemany("INSERT INTO decision_document(id, decision_id, capture_id, kind) VALUES (?,?,?,'ementa')",
                     [(f"dd{i}", f"d{i}", f"c{i}") for i in range(n)])
    conn.commit()
    conn.execute("ANALYZE")
    conn.commit()


def _plano(conn, sql):
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    return [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, ("stj",))]


def test_as_duas_agregacoes_usam_o_indice_com_estatisticas_enviesadas(svc):
    conn = svc.conn
    _acervo_enviesado(conn)
    plano = _plano(conn, service._SQL_ACERVO_TRIBUNAL)
    texto = "\n".join(plano)
    # primeira agregação (tabela `decision`) e segunda (alias `d`, junto de documentos e capturas)
    assert any(re.match(r"SEARCH decision USING INDEX idx_decision_court \(court=\?\)", l) for l in plano), texto
    assert any(re.match(r"SEARCH d USING INDEX idx_decision_court \(court=\?\)", l) for l in plano), texto
    # nenhuma varredura de `decision`, além da do DISTINCT, que lê só o índice de cobertura
    varreduras = [l for l in plano if re.match(r"SCAN (decision|d)\b", l)]
    assert all("USING COVERING INDEX idx_decision_court" in l for l in varreduras), texto


def test_recorte_com_estatisticas_enviesadas_nao_varre_o_tribunal_grande(svc):
    conn = svc.conn
    _acervo_enviesado(conn)
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    passos = [0]

    def contar():
        passos[0] += 1
        return 0

    conn.set_progress_handler(contar, 1)
    try:
        r = svc._acervo_do_tribunal("stj")
    finally:
        conn.set_progress_handler(None, 0)
    assert r["n"] == 1 and r["capturado_em"] == "2026-01-01T00:00:00Z"
    assert passos[0] < 5000, passos[0]  # a varredura de 20 mil decisões custa centenas de milhares de passos


def test_tribunal_majoritario_com_o_indice_fixado_da_o_mesmo_resultado(svc):
    conn = svc.conn
    _acervo_enviesado(conn, 2000)
    r = svc._acervo_do_tribunal("stf")
    assert r["n"] == 1999 and r["recorte"] == {"desde": "2020-01-01", "ate": "2020-01-01"}


def test_sem_o_indice_o_recorte_repete_a_consulta_sem_fixa_lo(svc):
    conn = svc.conn
    _acervo_enviesado(conn, 50)
    esperado = svc._acervo_do_tribunal("stf")
    conn.execute("DROP INDEX idx_decision_court")
    conn.commit()
    with pytest.raises(sqlite3.OperationalError, match="no such index"):
        conn.execute(service._SQL_ACERVO_TRIBUNAL, ("stf",)).fetchall()
    assert svc._acervo_do_tribunal("stf") == esperado


def test_cte_sem_materialized_da_o_mesmo_resultado_com_no_maximo_uma_chamada_por_grafia_e_agregacao(svc, monkeypatch):
    conn = svc.conn
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    for i, court in enumerate(["stf", "STF", "stf", "stj", " Supremo Tribunal Federal "] * 30):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES (?,?,'acordao',?,?)",
                     (f"d{i}", court, f"o{i}", f"20{i % 20 + 10}-01-01"))
    conn.commit()
    esperado = svc._acervo_do_tribunal("stf")
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL", service._montar_sql_acervo(False, True))
    chamadas = []
    original = service.normalize_court
    monkeypatch.setattr(service, "normalize_court", lambda c: chamadas.append(c) or original(c))
    conn.create_function("fv_court", 1, lambda c: (chamadas.append(c), original(c))[1], deterministic=True)
    assert svc._acervo_do_tribunal("stf") == esperado
    assert 3 <= len(chamadas) <= 2 * 4 * 1  # 4 grafias distintas, no máximo uma vez em cada uma das duas agregações
    assert "MATERIALIZED" not in service._montar_sql_acervo(False, True)
    assert "MATERIALIZED" in service._montar_sql_acervo(True, True)


# --- dados do recorte que as mutações não alcançavam -----------------------------------------------------------------

def _captura(conn, cid, fetched):
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    conn.execute("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, redirects_json, "
                 "sha256, size) VALUES (?, 's', 'u', 'u', ?, 200, '{}', '[]', ?, 1)", (cid, fetched, cid))


def test_capturado_em_considera_documentos_de_qualquer_tipo(svc):
    conn = svc.conn
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('s','a','p','[]')")
    conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES ('d1','stf','acordao','o1','2020-01-01')")
    for cid, fetched, kind in [("c1", "2026-01-01T00:00:00Z", "ementa"), ("c2", "2026-06-01T00:00:00Z", "inteiro_teor"),
                               ("c3", "2026-09-01T00:00:00Z", "voto"), ("c4", "2026-03-01T00:00:00Z", "certidao")]:
        _captura(conn, cid, fetched)
        conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind) VALUES (?, 'd1', ?, ?)",
                     (f"dd{cid}", cid, kind))
    conn.commit()
    assert svc._acervo_do_tribunal("stf")["capturado_em"] == "2026-09-01T00:00:00Z"


def test_recorte_prefere_a_data_do_julgamento_a_da_publicacao(svc):
    conn = svc.conn
    for i, (julg, pub) in enumerate([("2020-05-05", "2024-01-01"), ("", "2019-02-02"), (None, "2025-07-07")]):
        conn.execute("INSERT INTO decision(id, court, kind, official_id, judgment_date, publication_date) "
                     "VALUES (?, 'tcu', 'acordao', ?, ?, ?)", (f"d{i}", f"o{i}", julg, pub))
    conn.commit()
    assert svc._acervo_do_tribunal("tcu")["recorte"] == {"desde": "2019-02-02", "ate": "2025-07-07"}
    conn.execute("DELETE FROM decision WHERE id IN ('d1','d2')")
    conn.commit()
    assert svc._acervo_do_tribunal("tcu")["recorte"] == {"desde": "2020-05-05", "ate": "2020-05-05"}


def test_peso_idf_de_indice_vazio_usa_n_igual_a_um(svc):
    assert repo.count_decision_index(svc.conn) == 0
    assert svc._peso_idf()("termo", False) == pytest.approx(math.log(2), abs=1e-9)  # 0,693147, e não 0
    assert svc._peso_idf()("termo", False) == pytest.approx(0.693147, abs=1e-6)


# --- rodada 6 ------------------------------------------------------------------------------------------------------------------------------

def _decisoes_simples(conn, n=5):
    conn.executemany("INSERT INTO decision(id, court, kind, official_id, judgment_date) VALUES (?,?,'acordao',?,?)",
                     [(f"d{i}", "stf" if i % 2 else "STF", f"o{i}", "2020-01-01") for i in range(n)])
    conn.commit()


def test_indice_parcial_gera_no_query_solution_e_o_recorte_repete_sem_fixar(svc, monkeypatch):
    conn = svc.conn
    _decisoes_simples(conn)
    esperado = svc._acervo_do_tribunal("stf")
    conn.execute("DROP INDEX idx_decision_court")
    conn.execute("CREATE INDEX idx_decision_court ON decision(court) WHERE court <> 'zz'")
    conn.commit()
    conn.create_function("fv_court", 1, normalize_court, deterministic=True)
    with pytest.raises(sqlite3.OperationalError) as e:
        conn.execute(service._SQL_ACERVO_TRIBUNAL, ("stf",)).fetchall()
    assert str(e.value) == "no query solution"
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL_SEM_INDICE", "/*segunda*/" + service._SQL_ACERVO_TRIBUNAL_SEM_INDICE)
    visto = []
    conn.set_trace_callback(visto.append)
    try:
        assert svc._acervo_do_tribunal("stf") == esperado
    finally:
        conn.set_trace_callback(None)
    assert sum("/*segunda*/" in q for q in visto) == 1  # a fixada falhou ao preparar e a sem índice fixado respondeu


def test_outro_indice_ausente_propaga_sem_rodar_a_segunda_consulta(svc, monkeypatch):
    conn = svc.conn
    _decisoes_simples(conn)
    sql = service._montar_sql_acervo(service._MATERIALIZED, True).replace("idx_decision_court", "idx_outro")
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL", sql)
    monkeypatch.setattr(service, "_SQL_ACERVO_TRIBUNAL_SEM_INDICE", "/*segunda*/" + service._SQL_ACERVO_TRIBUNAL_SEM_INDICE)
    visto = []
    conn.set_trace_callback(visto.append)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such index: idx_outro"):
            svc._acervo_do_tribunal("stf")
    finally:
        conn.set_trace_callback(None)
    assert not any("/*segunda*/" in q for q in visto)  # a consulta sem índice fixado não chegou a rodar
