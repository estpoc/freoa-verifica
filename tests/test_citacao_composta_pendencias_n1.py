"""N1 da triagem 0.2 (decisão 0102): casos que o PR #68 declara deixar de fora e que ainda confirmam errado.

Os `xfail(strict=True)` descrevem o comportamento CORRETO desejado; quando a Task 2.4 da 1.4.0 final os resolver,
o xfail estrito falha e obriga a remover a marca. Os dois testes normais travam formas legítimas que não podem ser
rebaixadas pela regra da 0102."""
import pytest

from freoa_verifica.citation import CITACAO_COMPOSTA, extract

RAZAO = "N1, Task 2.4 da 1.4.0 final"


def _com_caminho(texto):
    return [c for c in extract(texto) if c.path]


@pytest.mark.xfail(strict=True, reason=RAZAO)
def test_artigos_coordenados_nao_distribuem_o_paragrafo():
    # hoje: art3.par1 e art4.par1, ambas exata; o § 1º é do art. 4º, não do art. 3º
    cites = _com_caminho("arts. 3º e 4º, § 1º, da Lei nº 8.069/1990")
    assert not any(c.path == "art3.par1" and c.confidence == "exata" for c in cites), [(c.path, c.confidence) for c in cites]


@pytest.mark.xfail(strict=True, reason=RAZAO)
def test_inciso_em_romano_minusculo_nao_some_com_confianca_exata():
    # hoje: art5 exata (o inciso lxxviii desaparece e o artigo é confirmado)
    cites = _com_caminho("art. 5º, inciso lxxviii, da Constituição Federal")
    assert cites and all(c.path == "art5.inc78" or c.confidence != "exata" for c in cites), [(c.path, c.confidence) for c in cites]


@pytest.mark.xfail(strict=True, reason=RAZAO)
def test_alinea_do_segundo_inciso_nao_e_atribuida_ao_primeiro():
    # hoje: art5.inc2.ali-a exata; a alínea a é do inciso III
    cites = _com_caminho("art. 5º, inciso II e inciso III, alínea a, da Constituição Federal")
    assert cites and not any(c.path == "art5.inc2.ali-a" and c.confidence == "exata" for c in cites), [(c.path, c.confidence) for c in cites]


@pytest.mark.xfail(strict=True, reason=RAZAO)
def test_primeiro_artigo_nao_desaparece_sem_aviso():
    # hoje: só art93.inc9 exata; o art. 5º, LV, some e total_detectado não acusa
    cites = _com_caminho("art. 5º, LV, e art. 93, IX, da Constituição Federal")
    assert {c.path for c in cites} == {"art5.inc55", "art93.inc9"} or (
        len(cites) == 1 and cites[0].confidence == "provavel" and CITACAO_COMPOSTA in cites[0].flags
    ), [(c.path, c.confidence) for c in cites]


@pytest.mark.parametrize("texto, caminho", [
    ("ART. 150, VI, C, DA CONSTITUIÇÃO FEDERAL", "art150.inc6.ali-c"),
    ("inciso I do caput do art. 16 da Lei nº 8.069/1990", "art16.caput.inc1"),
])
def test_forma_legitima_continua_exata(texto, caminho):
    cites = _com_caminho(texto)
    assert [(c.path, c.confidence) for c in cites] == [(caminho, "exata")], cites


@pytest.mark.xfail(strict=True, reason=RAZAO)
def test_artigo_intermediario_nao_desaparece_sem_aviso():
    cites = _com_caminho("art. 4º e art. 8º e 9º da Lei nº 8.069/1990")
    assert {c.path for c in cites} == {"art4", "art8", "art9"} or (
        cites and all(c.confidence == "provavel" and CITACAO_COMPOSTA in c.flags for c in cites)
    ), [(c.path, c.confidence, c.flags) for c in cites]
