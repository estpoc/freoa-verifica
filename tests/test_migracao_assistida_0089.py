"""Regressões da 018: main 017, esquema parcial e reaplicação sem perda de dados."""

from __future__ import annotations

import pytest

from freoa_verifica.store import db


@pytest.mark.parametrize("colunas", [(), ("modalidade_acesso",), ("assistida_json",),
                                   ("modalidade_acesso", "assistida_json")])
@pytest.mark.parametrize("com_tentativa", [False, True])
def test_018_completa_esquema_parcial_e_preserva_dados(tmp_path, monkeypatch, colunas, com_tentativa):
    todas = db._migration_files()
    with monkeypatch.context() as patch:
        patch.setattr(db, "_migration_files", lambda: [m for m in todas if m[0] <= 17])
        conn = db.connect(tmp_path / "verifica.sqlite3")
    try:
        assert [r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")] == list(range(1, 18))
        conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('s1','x','p','[]')")
        valores = {"modalidade_acesso": "sessao_assistida", "assistida_json": '{"prova":"sintetica"}'}
        for coluna in colunas:
            conn.execute(f"ALTER TABLE capture ADD COLUMN {coluna} TEXT")
        extras = "".join(f", {coluna}" for coluna in colunas)
        parametros = ", ?" * len(colunas)
        conn.execute(
            "INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
            f"redirects_json, sha256, size{extras}) VALUES ('c1','s1','https://example.invalid/a',"
            f"'https://example.invalid/a','2026-11-20T00:00:00Z',200,'{{}}','[]','hash-sintetico',0{parametros})",
            tuple(valores[coluna] for coluna in colunas),
        )
        if com_tentativa:
            conn.execute(
                "CREATE TABLE tentativa_assistida (fonte TEXT NOT NULL, operacao TEXT NOT NULL, "
                "em TEXT NOT NULL, prova TEXT, alvo TEXT, PRIMARY KEY(fonte, operacao))"
            )
            conn.execute("INSERT INTO tentativa_assistida VALUES ('planalto','buscar','2026-11-20','p','a')")
        conn.commit()

        db.apply_migrations(conn)
        # Reaplicação real: versões removidas, mas colunas, recibos e modalidade persistem.
        conn.execute("DELETE FROM schema_version WHERE version=18")
        conn.commit()
        db.apply_migrations(conn)
        db.apply_migrations(conn)

        assert [r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")] == list(range(1, 20))
        captura = conn.execute("SELECT * FROM capture WHERE id='c1'").fetchone()
        assert captura["sha256"] == "hash-sintetico"
        for coluna, valor in valores.items():
            assert captura[coluna] == (valor if coluna in colunas else None)
        tentativas = [tuple(r) for r in conn.execute("SELECT * FROM tentativa_assistida")]
        assert tentativas == ([("planalto", "buscar", "2026-11-20", "p", "a")] if com_tentativa else [])
    finally:
        conn.close()
