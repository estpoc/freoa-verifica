-- Cotejo apartado do acervo: somente inserções; nenhum vínculo com capture.
CREATE TABLE IF NOT EXISTS cotejo_normas (
    id INTEGER PRIMARY KEY,
    especie TEXT NOT NULL,
    numero TEXT NOT NULL,
    ano INTEGER NOT NULL,
    urn_pedida TEXT NOT NULL,
    urn_fonte TEXT,
    status TEXT NOT NULL CHECK (status IN (
        'ok', 'sem_haspart', 'ausente_na_fonte', 'identidade_divergente', 'resposta_inesperada'
    )),
    sha256 TEXT NOT NULL,
    url TEXT NOT NULL,
    final_url TEXT NOT NULL,
    obtido_em TEXT NOT NULL,
    recibo_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS cotejo_normas_identidade
    ON cotejo_normas (especie, numero, ano, status, obtido_em, id);
