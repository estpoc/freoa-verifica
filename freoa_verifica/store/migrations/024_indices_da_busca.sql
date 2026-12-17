-- Busca de legislação: a obra e as capturas de cada resultado saem por índice; sem eles, cada resultado varria `redaction` ou `capture`.
CREATE INDEX IF NOT EXISTS idx_parsed_document_work ON parsed_document(work_id, capture_id);
CREATE INDEX IF NOT EXISTS idx_work_label ON work(label);
CREATE INDEX IF NOT EXISTS idx_work_number ON work(number);
