"""Combinação pura de evidências de vigência declaradas pelas fontes."""

from dataclasses import dataclass
from typing import Literal


EstadoEvidencia = Literal[
    "revogada", "vigente_segundo_a_fonte", "sem_revogacao_registrada", "nao_informada"
]
EstadoCombinado = Literal[
    "revogada", "vigente_segundo_a_fonte", "sem_revogacao_registrada", "nao_informada", "conflitante"
]

# IDs de conectores cuja captura admitida pode sustentar verificação oficial.
# A admissão de cada captura permanece responsabilidade do chamador.
FONTES_OFICIAIS = frozenset({"planalto", "cvm_normas", "bcb", "camara_legin"})


@dataclass(frozen=True)
class Evidencia:
    estado: EstadoEvidencia
    fonte: str
    oficial: bool
    escopo: Literal["dispositivo", "obra"]
    capture_id: str | None = None
    detalhe: str | None = None


def combinar(evidencias: list[Evidencia]) -> EstadoCombinado:
    """Estado da primeira linha aplicável da tabela de precedência."""
    return _decidir(evidencias)[0]


def avisos(evidencias: list[Evidencia]) -> list[str]:
    """Avisos da mesma linha aplicável, em ordem e sem repetição."""
    aviso = _decidir(evidencias)[1]
    return [aviso] if aviso is not None else []


def _decidir(evidencias: list[Evidencia]) -> tuple[EstadoCombinado, str | None]:
    oficiais = {e.estado for e in evidencias if e.oficial and e.estado != "nao_informada"}
    derivadas = {e.estado for e in evidencias if not e.oficial and e.estado != "nao_informada"}

    if {"revogada", "vigente_segundo_a_fonte"} <= oficiais:
        return "conflitante", None
    if "revogada" in oficiais:
        aviso = "divergencia_fonte_derivada" if "vigente_segundo_a_fonte" in derivadas else None
        return "revogada", aviso
    if "vigente_segundo_a_fonte" in oficiais:
        aviso = "divergencia_fonte_derivada" if "revogada" in derivadas else None
        return "vigente_segundo_a_fonte", aviso
    if "revogada" in derivadas:
        return "revogada", "revogacao_so_em_fonte_derivada"
    if "sem_revogacao_registrada" in oficiais:
        aviso = "vigencia_declarada_so_em_fonte_derivada" if "vigente_segundo_a_fonte" in derivadas else None
        return "sem_revogacao_registrada", aviso
    if derivadas:
        return "nao_informada", "evidencia_so_em_fonte_derivada"
    return "nao_informada", None
