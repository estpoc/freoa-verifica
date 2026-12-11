"""Tabela independente da Task 5.1v; evidências sintéticas, sem arquivos de captura."""

from dataclasses import FrozenInstanceError, asdict
from itertools import combinations_with_replacement, permutations, product

import pytest

from freoa_verifica.vigencia import FONTES_OFICIAIS, Evidencia, avisos, combinar


# O = oficial, D = derivada; R = revogada, V = declaração de vigência,
# S = silêncio sobre revogação, N = não informada.
VARIANTES = {
    "OR": Evidencia("revogada", "planalto", True, "dispositivo"),
    "OV": Evidencia("vigente_segundo_a_fonte", "cvm_normas", True, "obra"),
    "OS": Evidencia("sem_revogacao_registrada", "bcb", True, "obra"),
    "ON": Evidencia("nao_informada", "planalto", True, "dispositivo"),
    "DR": Evidencia("revogada", "normas_leg", False, "obra"),
    "DV": Evidencia("vigente_segundo_a_fonte", "normas_leg", False, "obra"),
    "DS": Evidencia("sem_revogacao_registrada", "normas_leg", False, "dispositivo"),
    "DN": Evidencia("nao_informada", "normas_leg", False, "dispositivo"),
}

R = "revogada"
V = "vigente_segundo_a_fonte"
S = "sem_revogacao_registrada"
N = "nao_informada"
C = "conflitante"
DIV = "divergencia_fonte_derivada"
REV = "revogacao_so_em_fonte_derivada"
VIG = "vigencia_declarada_so_em_fonte_derivada"
DER = "evidencia_so_em_fonte_derivada"

# Oráculo manual: nenhuma expectativa é calculada com a regra implementada.
# Pares não ordenados com repetição; a propriedade abaixo cobre toda ordem.
TABELA = [
    ((), N, []),
    (("OR",), R, []),
    (("OV",), V, []),
    (("OS",), S, []),
    (("ON",), N, []),
    (("DR",), R, [REV]),
    (("DV",), N, [DER]),
    (("DS",), N, [DER]),
    (("DN",), N, []),
    (("OR", "OR"), R, []),
    (("OR", "OV"), C, []),
    (("OR", "OS"), R, []),
    (("OR", "ON"), R, []),
    (("OR", "DR"), R, []),
    (("OR", "DV"), R, [DIV]),
    (("OR", "DS"), R, []),
    (("OR", "DN"), R, []),
    (("OV", "OV"), V, []),
    (("OV", "OS"), V, []),
    (("OV", "ON"), V, []),
    (("OV", "DR"), V, [DIV]),
    (("OV", "DV"), V, []),
    (("OV", "DS"), V, []),
    (("OV", "DN"), V, []),
    (("OS", "OS"), S, []),
    (("OS", "ON"), S, []),
    (("OS", "DR"), R, [REV]),
    (("OS", "DV"), S, [VIG]),
    (("OS", "DS"), S, []),
    (("OS", "DN"), S, []),
    (("ON", "ON"), N, []),
    (("ON", "DR"), R, [REV]),
    (("ON", "DV"), N, [DER]),
    (("ON", "DS"), N, [DER]),
    (("ON", "DN"), N, []),
    (("DR", "DR"), R, [REV]),
    (("DR", "DV"), R, [REV]),
    (("DR", "DS"), R, [REV]),
    (("DR", "DN"), R, [REV]),
    (("DV", "DV"), N, [DER]),
    (("DV", "DS"), N, [DER]),
    (("DV", "DN"), N, [DER]),
    (("DS", "DS"), N, [DER]),
    (("DS", "DN"), N, [DER]),
    (("DN", "DN"), N, []),
]


def test_tabela_manual_cobre_todas_as_combinacoes_ate_duas():
    esperado = {
        tuple(caso)
        for tamanho in range(3)
        for caso in combinations_with_replacement(VARIANTES, tamanho)
    }
    assert len(TABELA) == len(esperado) == 45
    assert {caso for caso, _, _ in TABELA} == esperado


@pytest.mark.parametrize("caso,estado,alertas", TABELA)
def test_tabela_manual(caso, estado, alertas):
    evidencias = [VARIANTES[chave] for chave in caso]
    assert combinar(evidencias) == estado
    assert avisos(evidencias) == alertas


def test_fonte_oficial_sem_marca_de_revogacao_nao_declara_vigencia():
    evidencias = [Evidencia(S, "planalto", True, "dispositivo")]
    assert combinar(evidencias) == "sem_revogacao_registrada"
    assert avisos(evidencias) == []


def test_planalto_revogada_prevalece_sobre_normas_leg_vigente():
    evidencias = [
        Evidencia(R, "planalto", True, "obra"),
        Evidencia(V, "normas_leg", False, "obra"),
    ]
    assert combinar(evidencias) == "revogada"
    assert avisos(evidencias) == ["divergencia_fonte_derivada"]


def test_duas_oficiais_divergentes_sao_conflitantes():
    evidencias = [
        Evidencia(R, "planalto", True, "dispositivo"),
        Evidencia(V, "cvm_normas", True, "dispositivo"),
    ]
    assert combinar(evidencias) == "conflitante"
    assert avisos(evidencias) == []


SEQUENCIAS = [
    caso for tamanho in range(4) for caso in product(VARIANTES, repeat=tamanho)
]


@pytest.mark.parametrize("caso", SEQUENCIAS)
def test_propriedades_exaustivas_ate_tres(caso):
    evidencias = [VARIANTES[chave] for chave in caso]
    antes = [asdict(evidencia) for evidencia in evidencias]
    estado, alertas = combinar(evidencias), avisos(evidencias)

    assert alertas == sorted(set(alertas))
    for ordem in set(permutations(caso)):
        outras = [VARIANTES[chave] for chave in ordem]
        assert combinar(outras) == estado
        assert avisos(outras) == alertas
    # Repetir cada ocorrência isoladamente e o conjunto inteiro é idempotente.
    for outras in [evidencias * 2, *[evidencias + [e] for e in evidencias]]:
        assert combinar(outras) == estado
        assert avisos(outras) == alertas

    if all(not evidencia.oficial for evidencia in evidencias):
        assert estado in {R, N}
    if estado == V:
        assert "OV" in caso
        assert "OR" not in caso
    if estado == S:
        assert "OS" in caso
        assert not {"OR", "DR", "OV"}.intersection(caso)
    if not evidencias or all(e.estado == N for e in evidencias):
        assert estado == N
        assert alertas == []
    if {"OR", "OV"}.issubset(caso):
        assert estado == C
        assert alertas == []
    assert [asdict(evidencia) for evidencia in evidencias] == antes


def test_evidencia_e_imutavel_e_metadados_sao_opcionais():
    evidencia = Evidencia(N, "normas_leg", False, "obra")
    assert evidencia.capture_id is None
    assert evidencia.detalhe is None
    with pytest.raises(FrozenInstanceError):
        evidencia.estado = R


def test_metadados_nao_mudam_combinacao_e_aviso_tem_lista_independente():
    evidencia = Evidencia(R, "normas_leg", False, "dispositivo", "captura-1", "revogação declarada")
    assert combinar([evidencia]) == R
    alertas = avisos([evidencia])
    alertas.clear()
    assert avisos([evidencia]) == [REV]


def test_fontes_oficiais_sao_os_ids_fechados_do_contrato():
    assert FONTES_OFICIAIS == frozenset({"planalto", "cvm_normas", "bcb", "camara_legin"})
