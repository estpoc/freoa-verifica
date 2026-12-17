"""Busca de legislação: a obra de cada resultado e o filtro por fonte saem por índice, com a mesma resposta das consultas antigas."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from freoa_verifica.service import Verifica
from freoa_verifica.store import repo

ANTIGA = ("SELECT text, work_label, path, bm25(fts_redaction) AS score FROM fts_redaction WHERE fts_redaction MATCH ? AND work_label IN ("
          "SELECT COALESCE(w.label,w.number) FROM work w JOIN provision p ON p.work_id=w.id JOIN redaction r ON r.provision_id=p.id "
          "JOIN occurrence o ON o.redaction_id=r.id JOIN extract e ON e.id=o.extract_id JOIN capture c ON c.id=e.capture_id "
          "WHERE c.source_id=?) ORDER BY score LIMIT ?")


MIGRACAO = Path(repo.__file__).parent / "migrations" / "024_indices_da_busca.sql"


def _sem_indices(c):
    for nome in ("idx_parsed_document_work", "idx_work_label", "idx_work_number"):
        c.execute(f"DROP INDEX {nome}")


def _inserir(c, tabela, **v):
    """Preenche as colunas obrigatórias que o teste não usa."""
    for _, nome, tipo, obrig, padrao, pk in c.execute(f"PRAGMA table_info({tabela})").fetchall():
        if nome not in v and obrig and padrao is None and not pk:
            v[nome] = 1 if tipo == "INTEGER" else f"{nome}-{v.get('id')}"
    c.execute(f"INSERT INTO {tabela}({','.join(v)}) VALUES({','.join('?' * len(v))})", tuple(v.values()))


@pytest.fixture
def svc(tmp_path):
    rnd = random.Random(7)
    with Verifica(tmp_path) as s:
        c = s.conn
        c.execute("PRAGMA foreign_keys=OFF")
        for i in range(60):
            fonte = ("fonte-c", "fonte-a", "fonte-b")[i % 3]
            rotulo = None if i % 10 == 9 else f"LEI {i}/2000"
            _inserir(c, "work", id=f"w{i}", jurisdiction="br", authority="federal", kind="lei",
                     number=f"n{i}", year=2000, label=rotulo)
            _inserir(c, "capture", id=f"c{i}", source_id=fonte)
            _inserir(c, "extract", id=f"e{i}", capture_id=f"c{i}")
            for j in range(3):
                texto = " ".join(rnd.choices(["prazo", "multa", "contrato", "recuo", "obra", "taxa"], k=rnd.randint(3, 12)))
                _inserir(c, "provision", id=f"p{i}-{j}", work_id=f"w{i}", path=f"art{j}", scope="")
                _inserir(c, "redaction", id=f"r{i}-{j}", provision_id=f"p{i}-{j}", text=texto)
                if i % 7:  # obra sem ocorrência capturada: fora de qualquer filtro por fonte
                    _inserir(c, "occurrence", id=f"o{i}-{j}", redaction_id=f"r{i}-{j}", extract_id=f"e{i}")
                c.execute("INSERT INTO fts_redaction(text, rubrica, work_label, path) VALUES(?,NULL,?,?)", (texto, rotulo or f"n{i}", f"art{j}"))
        c.commit()
        yield s


@pytest.mark.parametrize("conferidos", [0, 3, 100])  # 0 e 3: cai na consulta pelo conjunto da fonte
@pytest.mark.parametrize("indices", [False, True])
def test_filtro_por_fonte_da_a_mesma_resposta_da_consulta_antiga(svc, indices, conferidos, monkeypatch):
    monkeypatch.setattr(repo, "ROTULOS_CONFERIDOS", conferidos)
    if not indices:
        _sem_indices(svc.conn)
    for q in ("prazo", "multa contrato", "recuo OR taxa", "inexistente"):
        for fonte in ("fonte-a", "fonte-b", "fonte-c", "fonte-sem-captura"):
            for limite in (-1, 0, 1, 5, 500):
                assert repo.search_redactions(svc.conn, q, limite, source_id=fonte) == [
                    dict(r) for r in svc.conn.execute(ANTIGA, (q, fonte, limite))], (q, fonte, limite)
    assert repo.search_redactions(svc.conn, "", 0, source_id="fonte-a") == []


def test_obra_de_cada_resultado_sai_por_indice(svc):
    c = svc.conn
    _sem_indices(c)
    antes = {(r["work_label"], r["path"]): [tuple(x) for x in svc._obras_do_item(r, None)] for r in repo.search_redactions(c, "prazo", 500)}
    c.executescript(MIGRACAO.read_text(encoding="utf-8"))
    vistas: list[str] = []
    c.set_trace_callback(vistas.append)
    depois = {(r["work_label"], r["path"]): [tuple(x) for x in svc._obras_do_item(r, None)]
              for r in repo.search_redactions(c, "prazo", 500)}
    assert repo.search_redactions(c, "prazo", 50, source_id="fonte-a")
    c.set_trace_callback(None)
    assert depois == antes and all(len(v) == 1 for v in depois.values())
    planos = [p[3] for q in set(vistas) if q.startswith("SELECT") and "fts_redaction" not in q for p in c.execute("EXPLAIN QUERY PLAN " + q)]
    assert planos and not [p for p in planos if p.startswith("SCAN")], planos


CAPTURAS_ANTIGA = ("SELECT c.id FROM capture c LEFT JOIN parsed_document pd ON pd.capture_id=c.id WHERE pd.work_id=? OR c.id IN ("
                   "SELECT e.capture_id FROM extract e JOIN occurrence o ON o.extract_id=e.id JOIN redaction r ON r.id=o.redaction_id "
                   "JOIN provision p ON p.id=r.provision_id WHERE p.work_id=?) ORDER BY c.fetched_at DESC, c.id DESC")


def test_capturas_da_obra_partem_da_obra_com_a_mesma_resposta(svc):
    c = svc.conn
    for i in range(0, 60, 2):  # documento interpretado da própria captura e, às vezes, o de outra obra
        _inserir(c, "parsed_document", capture_id=f"c{i}", work_id=f"w{i if i % 4 else i + 1}")
    vistas: list[str] = []
    c.set_trace_callback(vistas.append)
    novas = {i: [r["id"] for r in repo.captures_for_work(c, f"w{i}")] for i in range(60)}
    c.set_trace_callback(None)
    assert novas == {i: [r[0] for r in c.execute(CAPTURAS_ANTIGA, (f"w{i}", f"w{i}"))] for i in range(60)}
    assert {len(v) for v in novas.values()} >= {0, 1, 2}
    planos = [p[3] for q in set(vistas) for p in c.execute("EXPLAIN QUERY PLAN " + q)]
    assert planos and not [p for p in planos if p.startswith(("SCAN c", "SCAN pd", "SCAN parsed_document", "SCAN e", "SCAN o"))], planos
