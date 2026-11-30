"""0089: modalidade e recibo, após a 017 da main, idempotente sem alterar capturas existentes."""


def migrar(conn):
    existentes = {r[1] for r in conn.execute("PRAGMA table_info(capture)")}
    for coluna in ("modalidade_acesso", "assistida_json"):
        if coluna not in existentes:
            conn.execute(f"ALTER TABLE capture ADD COLUMN {coluna} TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tentativa_assistida ("
        "fonte TEXT NOT NULL, "
        "operacao TEXT NOT NULL, "
        "em TEXT NOT NULL, "
        "prova TEXT, "
        "alvo TEXT, "
        "PRIMARY KEY(fonte, operacao))"
    )
