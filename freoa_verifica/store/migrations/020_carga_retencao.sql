-- Retenções da carga não são marca de captura nem indisponibilidade da fonte.
CREATE TABLE IF NOT EXISTS carga_retencao (
    urn TEXT PRIMARY KEY REFERENCES indice_federal(urn),
    motivo TEXT NOT NULL,
    data TEXT NOT NULL,
    tentativas INTEGER NOT NULL CHECK (tentativas > 0)
);
