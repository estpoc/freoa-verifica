"""0106 (item 3, r5): histórico de vínculos decisão↔recibo, para o registro anterior à marca seguir sem `verified`.

Migração própria (e não ampliação da 022) porque a 022 já foi publicada: `apply_migrations` pula versão já registrada, e
um banco que recebeu a 022 antiga nunca instalaria o histórico. Os vínculos acumulam a partir desta migração: o que uma
recoleta parcial já tinha substituído antes dela não é recuperável. Idempotente (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`).
"""


def preservar_vinculos(conn) -> None:
    """Vínculos decisão↔recibo ficam guardados mesmo depois que a recoleta substitui o documento (só acumulam): o registro
    de uma verificação anterior à marca aponta para o recibo, e a decisão segue ausente até a recoleta substituir o ÚLTIMO
    vínculo vetado. O gatilho cobre todo escritor; os índices servem à consulta por recibo."""
    conn.execute("CREATE TABLE IF NOT EXISTS decision_document_historico ("
                 "decision_id TEXT NOT NULL, capture_id TEXT NOT NULL, PRIMARY KEY (decision_id, capture_id)) WITHOUT ROWID")
    conn.execute("INSERT OR IGNORE INTO decision_document_historico(decision_id, capture_id) "
                 "SELECT decision_id, capture_id FROM decision_document WHERE capture_id IS NOT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_decision_document_capture ON decision_document(capture_id, decision_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_decision_document_historico_capture "
                 "ON decision_document_historico(capture_id, decision_id)")
    for nome, quando in (("ai", "AFTER INSERT"), ("au", "AFTER UPDATE OF capture_id, decision_id")):
        # ON CONFLICT DO NOTHING (e não INSERT OR IGNORE): o UPSERT da instrução externa não pode abortar por este gatilho
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS decision_document_historico_{nome} {quando} ON decision_document "  # noqa: S608
                     "WHEN NEW.capture_id IS NOT NULL BEGIN INSERT INTO decision_document_historico(decision_id, capture_id) "
                     "VALUES (NEW.decision_id, NEW.capture_id) ON CONFLICT(decision_id, capture_id) DO NOTHING; END")


def migrar(conn):
    preservar_vinculos(conn)
