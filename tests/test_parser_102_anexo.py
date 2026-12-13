"""#102: cabeçalho `ANEXO` depois de artigo do ato marca os dispositivos seguintes com `REGULAMENTO_ANEXO`.

HTML sintético inline (nenhuma captura real; nada em FIXTURES.json). Só sinaliza: os caminhos não mudam.
"""
import itertools
from hashlib import sha256

import pytest

from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.parsers.planalto_restricoes import RestricoesPlanalto
from freoa_verifica.aliases import WorkKey
from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar

_BASE = "https://www.planalto.gov.br/ccivil_03/leis/"
_DECRETO = "DECRETO Nº 999, DE 1 DE JANEIRO DE 2000"
_VIGENCIA = "Art. 2º Este Decreto entra em vigor na data de sua publicação."


def _parse(*ps, titulo=_DECRETO):
    corpo = "".join(f"<p>{p}</p>\n" for p in ps)
    html = ('<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            f"<p>{titulo}</p>\n{corpo}</body></html>")
    return parse_planalto(html.encode("utf-8"), base_url=_BASE)


def _anexo(d):
    return {i.path for i in d.issues if i.code == "REGULAMENTO_ANEXO"}


def _caminhos(d):
    return [p.path for p in d.provisions]


def test_exemplo1_anexo_marca_o_artigo_seguinte():
    d = _parse("Art. 1º Fica aprovado o Código anexo a este Decreto.", _VIGENCIA,
               "ANEXO", "Art. 3º O Código disciplina o cadastro.")
    assert _caminhos(d) == ["art1", "art2", "art3"]
    assert _anexo(d) == {"art3"}


def test_exemplo2_regulamento_continua_como_hoje():
    d = _parse("Art. 1º Fica aprovado o Regulamento anexo a este Decreto.", _VIGENCIA,
               "REGULAMENTO", "Art. 3º O Regulamento disciplina o cadastro.")
    assert _caminhos(d) == ["art1", "art2", "art3"]
    assert _anexo(d) == {"art3"}


@pytest.mark.parametrize("cabecalho", ["ANEXO ÚNICO", "Anexo Único", "anexo unico", "ANEXO.",
                                       "ANEXO – TABELA DE CARGOS", "ANEXO AO DECRETO Nº 999"])
def test_exemplo3_artigo_unico_conta_e_anexo_marca_os_dois_artigos(cabecalho):
    d = _parse("Artigo único. Fica aprovado o Código anexo a este Decreto.", cabecalho,
               "Art. 1º O Código disciplina o cadastro.",
               "Art. 2º Este Código entra em vigor na data de sua publicação.")
    assert _caminhos(d) == ["art1", "art2"]
    assert _anexo(d) == {"art1", "art2"}


@pytest.mark.parametrize("cabecalho", ["ANEXO II", "  ANEXO  I  ", "ANEXO I – TABELA DE CARGOS"])
def test_anexo_em_romano_ja_abria_escopo_e_agora_tambem_marca(cabecalho):
    """Os caminhos (com escopo `anexo-i`/`anexo-ii`) são os de antes; só se acrescenta a marca."""
    d = _parse("Artigo único. Fica aprovado o Código anexo a este Decreto.", cabecalho,
               "Art. 1º O Código disciplina o cadastro.")
    esperado = "anexo-ii/art1" if "II" in cabecalho else "anexo-i/art1"
    assert _caminhos(d) == [esperado]
    assert _anexo(d) == {esperado}


def test_anexo_que_recomeca_em_art_1_continua_com_duplicate_current():
    d = _parse("Art. 1º Fica aprovado o Código anexo a este Decreto.", "ANEXO", "Art. 1º O Código disciplina o cadastro.")
    assert _caminhos(d) == ["art1"]
    assert [i.path for i in d.issues if i.code == "DUPLICATE_CURRENT"] == ["art1"]
    assert "art1" in _anexo(d)


@pytest.mark.parametrize("corpo", [
    # ato sem anexo
    ["Art. 1º Fica aprovado o Código.", _VIGENCIA, "Art. 3º O Código disciplina o cadastro."],
    # ANEXO antes de qualquer artigo
    ["ANEXO", "Art. 1º O Código disciplina o cadastro.", _VIGENCIA],
    # menção no corpo
    ["Art. 1º Os valores constam do Anexo I desta Lei.", "Art. 2º O Anexo I desta Lei é parte integrante.",
     "Anexo I desta Lei é a tabela.", "Anexo ao Decreto é parte integrante desta norma e de suas tabelas.",
     "Art. 3º Vigência imediata."],
    # tabela/anexo sem artigos depois
    ["Art. 1º Fica aprovada a tabela anexa.", _VIGENCIA, "ANEXO", "Cargo - Vencimento", "Analista - 100"],
])
def test_controles_sem_marca_de_anexo(corpo):
    assert _anexo(_parse(*corpo)) == set()


def test_complemento_so_em_maiusculas():
    corpo = ["Art. 1º Fica aprovado o Código.", "{}", "Art. 2º O Código disciplina o cadastro."]
    marcado = _parse(*[c.format("ANEXO AO DECRETO Nº 999") for c in corpo])
    assert _anexo(marcado) == {"art2"}
    livre = _parse(*[c.format("ANEXO AO Decreto é parte integrante desta Lei.") for c in corpo])
    assert _anexo(livre) == set()


def test_cabecalho_em_celula_de_tabela_nao_conta():
    d = _parse("Art. 1º Fica aprovado o Código.", "<table><tr><td><p>ANEXO</p></td></tr></table>",
               "Art. 2º O Código disciplina o cadastro.")
    assert _caminhos(d) == ["art1", "art2"]
    assert _anexo(d) == set()


def test_anexo_revogado_marca_perda_de_cobertura_aceita():
    """A nota editorial sai antes da classificação: `ANEXO (Revogado…)` vira `ANEXO` e marca (falso positivo restritivo)."""
    d = _parse("Art. 1º Fica aprovado o Código.", "ANEXO (Revogado pela Lei nº 9)", "Art. 2º O Código disciplina o cadastro.")
    assert _anexo(d) == {"art2"}


def test_artigo_unico_continua_sem_virar_dispositivo():
    d = _parse("Artigo único. Este Decreto entra em vigor na data de sua publicação.")
    assert _caminhos(d) == []


@pytest.mark.parametrize("inicio", ["Art. 1º", "Artigo único."])
@pytest.mark.parametrize("cabecalho", [
    "ANEXO", "ANEXO ÚNICO", "ANEXO – TABELA DE CARGOS",
    "ANEXO AO DECRETO Nº 999", "REGULAMENTO",
    "Brasília, 1 de janeiro de 2000",
])
def test_anexo_nao_confirma_as_tres_dimensoes_do_decreto(inicio, cabecalho):
    """Sintético inline: ausência da restrição confirma indevidamente o art. 3."""
    texto = "A licença será anual."
    html = (f'<html><head><meta charset="utf-8"></head><body><p>{_DECRETO}</p>'
            f'<p>{inicio} Fica aprovado o Código anexo.</p><p>{cabecalho}</p>'
            f'<p>Art. 3º {texto}</p></body></html>').encode()
    doc = parse_planalto(html, base_url=_BASE)
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        "sintetico", WorkKey("federal", "decreto", "999", 2000), doc,
        "2000-01-01", "captura-sintetica", sha256(html).hexdigest(),
        _BASE + "sintetico.htm", "2026-12-11T00:00:00+00:00", False,
    ))
    resultado = verificar("art. 3º do Decreto 999/2000", trecho=texto,
                          resolver=resolver, persistir=False)
    for dimensao in (resultado.identity, resultado.text, resultado.temporal):
        assert dimensao.status == "unknown", resultado
        assert dimensao.reason_code == "REGULAMENTO_ANEXO", resultado


class _El:
    def iterancestors(self):
        return iter(())


_ALFABETO = ["Art. 2º A licença será anual.", "Artigo único. Vigência.", "ANEXO", "ANEXO ÚNICO", "ANEXO II",
             "REGULAMENTO", "Brasília, 1 de janeiro de 2000", "Texto neutro.",
             "O art. 2º passa a vigorar com a seguinte redação:"]


def test_propriedade_marcas_novas_so_acrescentam_as_do_comportamento_anterior():
    """Para toda sequência de até 5 parágrafos: marcas com o #102 ⊇ marcas sem ele (1597186)."""
    for n in range(1, 6):
        for seq in itertools.product(_ALFABETO, repeat=n):
            antes, depois = RestricoesPlanalto(anexos=False), RestricoesPlanalto()
            for texto in seq:
                a, d = set(antes.ler(_El(), texto)), set(depois.ler(_El(), texto))
                assert a <= d and d - a <= {"REGULAMENTO_ANEXO"}, seq
