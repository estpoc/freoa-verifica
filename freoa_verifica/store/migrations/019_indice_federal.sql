-- Candidatos para captura; esta tabela não confere texto nem vigência.
CREATE TABLE IF NOT EXISTS indice_federal (
    urn TEXT PRIMARY KEY NOT NULL,
    especie TEXT NOT NULL,
    numero TEXT NOT NULL,
    ano INTEGER NOT NULL,
    data TEXT NOT NULL,
    situacao_fonte TEXT NOT NULL DEFAULT 'nao_informada',
    url_planalto TEXT,
    prioridade INTEGER NOT NULL,
    capturado_em TEXT,
    capture_id TEXT
);
CREATE INDEX IF NOT EXISTS indice_federal_fila ON indice_federal(prioridade, data DESC)
    WHERE capture_id IS NULL AND capturado_em IS NULL;
