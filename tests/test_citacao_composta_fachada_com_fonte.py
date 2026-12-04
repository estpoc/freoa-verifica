"""Decisão 0102, fachada com fonte: a citação simples confere no acervo de fixture; a composta pede conferência."""

NORMA = "Lei nº 6.404/1976"


def test_simples_confere_e_composta_pede_conferencia(verifica_populada):
    svc, _, _ = verifica_populada
    simples = svc.verificar_citacao(f"art. 254-A da {NORMA}")
    assert simples["identity"]["status"] == "verified"
    assert simples["identity"]["reason_code"] == "OBRA_E_CAMINHO_OK"

    composta = svc.verificar_citacao(f"art. 254-A e art. 255 da {NORMA}")
    assert composta["identity"]["status"] != "verified", composta["identity"]
    assert composta["identity"]["reason_code"] == "ASSOCIACAO_REQUER_CONFERENCIA"
    assert "citacao_composta" in composta["citation"]["flags"]
    assert composta["citation"]["confidence"] == "provavel"
