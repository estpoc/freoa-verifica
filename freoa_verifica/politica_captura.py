"""Fontes legislativas consultáveis e política comum para novas capturas."""

from freoa_verifica.connectors.base import Unavailable

LEGIS_CONNECTORS = ("planalto", "camara_legin", "normas_leg", "cvm_normas", "bcb", "senado")
LEGIS_NOVA_CAPTURA = frozenset(LEGIS_CONNECTORS) - {"planalto"}


def exigir_nova_captura(fonte: str) -> None:
    if fonte in LEGIS_CONNECTORS and fonte not in LEGIS_NOVA_CAPTURA:
        raise Unavailable("acervo_legado_sem_nova_captura")


def exigir_planalto_0098(home) -> None:
    """Exceção privada da carga: configuração válida e ligada no home explícito."""
    if home is None:
        raise Unavailable("acervo_legado_sem_nova_captura")
    from freoa_verifica.assistida.automatizada import config_ler
    from freoa_verifica.assistida.ambiente import RecusaSessao

    try:
        ligada = config_ler(home)
    except RecusaSessao as exc:
        raise Unavailable("CONFIG_NAVEGADOR_INVALIDA") from exc
    if not ligada:
        raise Unavailable("acervo_legado_sem_nova_captura")
