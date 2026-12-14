"""Apelidos de uso corrente (ECA, Código Penal, CLT...) na extração de citações.

O apelido novo identifica a obra e o dispositivo, mas só CONFIRMA o artigo (`exata`) quando a entrada inteira é a citação.
Dentro de frase fica `provavel` (`apelido_novo_nao_confirma`), porque a frase pode trazer o apelido de um ato e a identificação
de OUTRO ("art. 1º do ECA (Decreto Federal nº 8.069/2013)"). Nome que também designou código anterior fica sempre em conferência.
"""
from __future__ import annotations

import pytest

from freoa_verifica import aliases
from freoa_verifica.aliases import WorkKey
from freoa_verifica import citation as _citation
from freoa_verifica.citation import APELIDO_NOVO_NAO_CONFIRMA, NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR



def extract(texto, **kw):
    """Aqui os apelidos novos ficam ligados (nas fachadas de citação é assim); o padrão do pacote é desligado."""
    return _citation.extract(texto, **{"apelidos_novos": True, **kw})


def parse_one(texto, **kw):
    return _citation.parse_one(texto, **{"apelidos_novos": True, **kw})


ECA = WorkKey("federal", "lei", "8069", 1990)
NOVOS = [obra for obra, _nomes in aliases._CODIGOS_E_LEIS]


def _com_caminho(texto):
    return [c for c in extract(texto) if c.path]


def _uma(texto):
    cs = _com_caminho(texto)
    assert len(cs) == 1, cs
    return cs[0]


@pytest.mark.parametrize("nome, obra", [
    ("o ECA", ECA), ("o Estatuto da Criança e do Adolescente", ECA),
    ("o Código Penal", WorkKey("federal", "decreto_lei", "2848", 1940)),
    ("o Código de Processo Penal", WorkKey("federal", "decreto_lei", "3689", 1941)),
    ("o CPP", WorkKey("federal", "decreto_lei", "3689", 1941)),
    ("a CLT", WorkKey("federal", "decreto_lei", "5452", 1943)),
    ("a Consolidação das Leis do Trabalho", WorkKey("federal", "decreto_lei", "5452", 1943)),
    ("o CTN", WorkKey("federal", "lei", "5172", 1966)),
    ("o Código Tributário Nacional", WorkKey("federal", "lei", "5172", 1966)),
    ("o Estatuto da Cidade", WorkKey("federal", "lei", "10257", 2001)),
    ("a LINDB", WorkKey("federal", "decreto_lei", "4657", 1942)),
    ("a Lei de Introdução às Normas do Direito Brasileiro", WorkKey("federal", "decreto_lei", "4657", 1942)),
    ("o CTB", WorkKey("federal", "lei", "9503", 1997)),
    ("o Código de Trânsito Brasileiro", WorkKey("federal", "lei", "9503", 1997)),
    ("o Código Eleitoral", WorkKey("federal", "lei", "4737", 1965)),
    ("o Estatuto do Idoso", WorkKey("federal", "lei", "10741", 2003)),
    ("o Estatuto da Pessoa Idosa", WorkKey("federal", "lei", "10741", 2003)),
    ("o Marco Civil da Internet", WorkKey("federal", "lei", "12965", 2014)),
    ("a Lei de Improbidade Administrativa", WorkKey("federal", "lei", "8429", 1992)),
    ("a Lei de Improbidade", WorkKey("federal", "lei", "8429", 1992)),
])
def test_apelido_novo_identifica_a_obra_e_o_artigo(nome, obra):
    c = _uma(f"Aplica-se o art. 4º d{nome}.")
    assert (c.work, c.path) == (obra, "art4")
    assert c.confidence == "provavel"


@pytest.mark.parametrize("texto, numero, caminho", [
    ("art. 4º do ECA", "8069", "art4"), ("art. 2º do Estatuto da Cidade", "10257", "art2"),
    ("art. 5º da CLT", "5452", "art5"), ("art. 3º do CTN", "5172", "art3"),
    ("art. 10 da Lei de Improbidade Administrativa", "8429", "art10"), ("art. 4º, § 2º, II, do ECA", "8069", "art4.par2.inc2"),
    ("ECA, art. 4º", "8069", "art4"), ("art. 4º do ECA.", "8069", "art4"), ("art. 4º do ECA (Lei nº 8.069/1990)", "8069", "art4"),
    ("art. 4º, parágrafo único, do ECA", "8069", "art4.parunico"), ("art. 2º, I, a, do Estatuto da Cidade", "10257", "art2.inc1.ali-a"),
])
def test_entrada_que_e_so_a_citacao_confirma(texto, numero, caminho):
    c = _uma(texto)
    assert (c.work.number, c.path, c.confidence) == (numero, caminho, "exata")
    assert APELIDO_NOVO_NAO_CONFIRMA not in c.flags


@pytest.mark.parametrize("texto", [
    "Aplica-se o art. 4º do ECA.", "conforme o art. 4º do ECA", "art. 4º do ECA, vigente", "art. 4º do ECA; art. 5º do ECA",
    # a frase traz o apelido de um ato e a identificação de OUTRO
    "art. 1º do ECA (Decreto Federal nº 8.069/2013)", "art. 1º do ECA, cf. Decreto Federal nº 8.069/2013",
    "Resolução CONAMA nº 237, art. 1º do ECA", "art. 1º do ECA (Código Civil)", "art. 1º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)",
    "art. 1º do ECA (Lei 8.069)", "art. 1º do ECA (Lei nº 8.069/1990) e art. 5º do CTN",
    "art. 1º do Estatuto da Cidade (Estatuto da Metrópole)", "art. 1º do Estatuto da Cidade do Município de São Paulo",
    # a data completa do aposto só a verificação da citação formal confere
    "art. 4º do ECA (Lei nº 8.069, de 13 de julho de 1990)",
    # a entrada é só citação, mas de mais de um dispositivo ou com numeral inválido: o caminho emitido não é o que foi escrito
    "art. 4º e art. 8º, § 2º do ECA", "arts. 3º e 4º do ECA", "art. 4º, § 1º e § 2º, do ECA",
    "art. 88, IIII, do ECA", "art. 88, inciso IIV do ECA",
    # revisão adversarial: hierarquia trocada ou repetida, data com mês numérico, ano curto ou com zeros, separador Unicode
    "art. 4º, caput, § 1º, do ECA", "art. 4º, § 1º, caput, do ECA", "art. 4º, II, § 1º, do ECA", "art. 4º, a, do ECA", "art. 4º, § 1º, § 2º, do ECA",
    "art. 4º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do ECA (Lei nº 8.069, de 12 de 07 de 1990)",
    "art. 4º do ECA (Lei nº 8.069/0090)", "art. 4º do ECA (Lei nº 8.069/090)", "art. 4º do ECA (Lei nº 8.069/90)",
    "art. 4º do ECA (Lei nº 8.069/1990);", "art. 4º do ECA (Lei nº 8.069/1990) (Lei nº 8.069/1990)", "art. 4º do ECA (Lei nº 8.069/1990)\u2029",
    "ECA,\u2029art. 4º", "ECA,\nart. 4º", "ECA,\tart. 4º", "art.\u00a04º do ECA", "art. 4º do ECA\n", "art. 4º do\u2029ECA",
])
def test_qualquer_coisa_alem_da_citacao_nao_confirma(texto):
    cites = _com_caminho(texto)
    assert cites
    for c in cites:
        if c.work in NOVOS:
            assert c.confidence == "provavel" and APELIDO_NOVO_NAO_CONFIRMA in c.flags, (c.path, c.confidence, c.flags)
    # a referência formal (a sem caminho também) sai como saía antes: nunca mais confiante por causa do apelido novo
    for c in extract(texto):
        if c.work in NOVOS and not c.path and "Lei" in c.raw and "/1990" in c.raw and ("Estado" in texto or "12 de 07" in texto or "/0" in texto):
            assert c.confidence == "provavel", (texto, c.raw, c.confidence)


@pytest.mark.parametrize("texto", [
    "art. 121 do Código Penal", "art. 121 do Código Penal.", "art. 1º do CPP", "art. 15 do Código Eleitoral",
    "art. 121 do Código Penal (Decreto-Lei nº 2.848/1940)", "art. 5º do Código Penal Militar", "art. 5º do Código de Processo Penal Militar",
])
def test_nome_que_tambem_designou_codigo_anterior_fica_sempre_em_conferencia(texto):
    cites = [c for c in _com_caminho(texto) if c.work in NOVOS]
    assert cites and all(c.confidence == "provavel" and NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR in c.flags for c in cites)


def test_codigo_penal_militar_nao_e_lido_como_codigo_penal():
    assert _uma("art. 5º do Código Penal Militar").work == WorkKey("federal", "decreto_lei", "1001", 1969)
    assert _uma("art. 5º do Código de Processo Penal Militar").work == WorkKey("federal", "decreto_lei", "1002", 1969)


def test_nome_seguido_de_outro_ano_nao_e_a_obra_do_apelido():
    assert not _com_caminho("art. 1º do Código Penal de 1890")
    assert not _com_caminho("art. 1º do Código Eleitoral de 1950")


@pytest.mark.parametrize("texto", ["O CP é o centro de custo.", "A eca foi aprovada.", "Reunião com o CPP na terça.", "Sigla CTB no cadastro."])
def test_sigla_curta_sem_contexto_normativo_nao_e_citacao(texto):
    assert extract(texto) == []


def test_parse_one_com_aposto_da_mesma_obra_fica_com_o_artigo():
    assert parse_one("art. 4º do ECA (Lei nº 8.069/1990)").path == "art4"
    assert parse_one("art. 4º do ECA (Lei nº 8.069, de 13 de julho de 1990)").path is None  # a data fica com a citação formal


@pytest.mark.parametrize("texto, esperado", [
    ("art. 186 do Código Civil", ("10406", "art186", "exata")), ("Aplica-se o art. 186 do Código Civil.", ("10406", "art186", "exata")),
    ("art. 5º da Constituição Federal", ("1988", "art5", "exata")), ("conforme o art. 1º da Lei das S.A.", ("6404", "art1", "exata")),
    ("art. 2º da Lei nº 10.257, de 10 de julho de 2001", ("10257", "art2", "exata")),
    ("Aplica-se o art. 2º da Lei nº 10.257/2001.", ("10257", "art2", "exata")),
    ("art. 1º do Código de Processo Civil de 1973", ("13105", "art1", "exata")),
])
def test_apelido_da_base_e_citacao_formal_nao_mudam(texto, esperado):
    assert [(c.work.number, c.path, c.confidence) for c in _com_caminho(texto)] == [esperado]




def test_marca_em_toda_citacao_por_apelido_novo_que_nao_sai_exata():
    (c,) = _com_caminho("A CLT, art. 4º, dispõe sobre o assunto.")
    assert c.confidence == "provavel" and APELIDO_NOVO_NAO_CONFIRMA in c.flags
    (c,) = [c for c in _com_caminho("art. 5º da Lei nº 8.069/1990, c/c art. 4º do ECA") if "ECA" in c.raw]
    assert c.confidence == "provavel" and APELIDO_NOVO_NAO_CONFIRMA in c.flags
    for c in extract("conforme o ECA e o CTN"):
        assert c.confidence == "provavel" and APELIDO_NOVO_NAO_CONFIRMA in c.flags


@pytest.mark.parametrize("texto", [
    "art. 4º do {n} (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do {n} (Lei nº 8.069, de 12 de 07 de 1990)",
    "art. 4º do {n} (Lei nº 8.069/0090)", "art. 1º do {n} (Decreto Federal nº 8.069/2013)", "art. 4º do {n} (Lei nº 8.069/1990)",
    "Aplica-se o art. 4º do {n}, vigente, e a Lei nº 8.069/1990 do Município de São Paulo.",
])
def test_apelido_novo_nao_muda_a_referencia_formal_da_base(texto):
    """Com o apelido trocado por um texto neutro (que a base tampouco reconhece) a referência formal sai igual."""
    def formais(t):
        return [(c.span[1] - c.span[0], c.work, c.path, c.confidence, sorted(c.flags)) for c in extract(t) if c.raw.startswith(("Lei", "Decreto"))]
    assert formais(texto.format(n="ECA")) == formais(texto.format(n="XYZ"))


def test_entrada_patologica_nao_tem_retrocesso_combinatorio():
    import time

    t0 = time.perf_counter()
    for texto in ["art. 4º, " + "I, " * 4000 + "do ECA", "art. 4º do " + "Estatuto " * 5000, "ECA, " + "art. 4º, " * 3000, "art. " + "4" * 20000 + " do ECA"]:
        extract(texto)
    assert time.perf_counter() - t0 < 5


@pytest.mark.parametrize("texto", [
    "art. 4º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do ECA (Lei nº 8.069, de 12 de 07 de 1990)",
    "art. 4º do ECA (Lei nº 8.069/0090)", "art. 4º do ECA (Lei nº 8.069/090)", "ECA, art. 4º", "art. 4º, caput, § 1º, do ECA",
])
def test_nenhuma_citacao_devolvida_sai_exata_nem_a_sem_caminho(texto):
    cites = extract(texto)
    assert cites and all(c.confidence == "provavel" for c in cites), [(c.raw, c.path, c.confidence) for c in cites]
    assert parse_one(texto).confidence == "provavel"




# --- não interferência: com apelido novo presente, tudo o que o extrator de sempre emitia sai idêntico --------------------------------

ENTRADAS_DE_INTERFERENCIA = [
    "CLT, art. 4º, Lei nº 8.069/1990, art. 5º: norma do Município de São Paulo", "CLT, IV, Lei nº 8.069/1990 do Estado de São Paulo",
    "art. 4º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do ECA, art. 5º do CPC", "art. 5º do CPC: “Leia a CLT agora.”",
    "ECA, art. 2º, Lei nº 8.069/1990, art. 3º", "art. 4º, inciso IIV da Lei nº 8.069/1990 e o CTN", "o CTN, art. 3º, da Lei nº 5.172/1966",
    "art. 5º da Lei nº 8.069/1990, c/c art. 4º do ECA", "art. 1º do CPC e art. 2º do Código Penal", "art. 186 do Código Civil, ECA, art. 4º",
    "Lei nº 8.069/1990, art. 5º, Estatuto da Cidade, art. 2º", "arts. 3º e 4º da CLT e da Lei nº 8.069/1990", "art. 4º do ECA\n", "art. 4º do ECA\t",
    "art. 4º do ECA ", "art. 4º do ECA ", " art. 4º do ECA", "art. 4º do ECA (Lei nº 8.069/1990)\n", "\tECA, art. 4º",
    "art. 4º do ECA (Lei nº 8.069/1990)", "art. 5º da Constituição Federal, CLT, art. 7º", "Resolução CVM nº 80, art. 3º, ECA",
]


# Decisão 0102, R-A: lista fechada de rebaixamentos com opt-in ligado.
REBAIXADAS_PELA_0102 = [
    'art. 4º do ECA, art. 5º do CPC',
    'art. 5º do CPC: “Leia a CLT agora.”',
    'art. 5º da Lei nº 8.069/1990, c/c art. 4º do ECA',
    'art. 1º do CPC e art. 2º do Código Penal',
    'art. 186 do Código Civil, ECA, art. 4º',
    'art. 5º da Constituição Federal, CLT, art. 7º',
]


@pytest.mark.parametrize("texto", ENTRADAS_DE_INTERFERENCIA)
def test_apelido_novo_nao_altera_nada_do_que_o_extrator_de_sempre_emite(texto):
    base = extract(texto, apelidos_novos=False)
    com = [c for c in extract(texto) if not c.apelido_novo]
    assert com == base
    assert all(c.apelido_novo for c in extract(texto) if c not in base)
    a_base = parse_one(texto)
    if base and not (len(base) == 1 and base[0].path is None and a_base.apelido_novo):
        import dataclasses

        from freoa_verifica.citation import _extract_base

        esperada = max(_extract_base(texto.strip()), key=lambda c: c.span[1] - c.span[0])
        assert _citation.parse_one(texto, apelidos_novos=False) == esperada
        assert (a_base != esperada) == (texto in REBAIXADAS_PELA_0102)
        if texto not in REBAIXADAS_PELA_0102:
            assert a_base == esperada
        else:
            assert dataclasses.replace(a_base, confidence=esperada.confidence, flags=esperada.flags) == esperada
            assert esperada.confidence == "exata" and a_base.confidence == "provavel"
            assert a_base.flags and set(a_base.flags) <= _citation.FLAGS_COBERTURA




@pytest.mark.parametrize("texto", ["art. 4º do ECA\n", "art. 4º do ECA\t", "art. 4º do ECA ", "art. 4º do ECA ", "\nart. 4º do ECA",
                                   "art. 4º do ECA (Lei nº 8.069/1990)\n", " art. 4º do ECA", "art. 4º do ECA "])
def test_borda_da_entrada_nao_e_normalizada_antes_da_gramatica(texto):
    p = parse_one(texto)
    assert p is not None and p.confidence == "provavel"
    assert all(c.confidence == "provavel" for c in extract(texto))


# --- os apelidos novos só valem nas fachadas de citação do usuário; o padrão do pacote é o de sempre ---------------------------------

def test_padrao_e_o_extrator_de_sempre():
    assert _citation.extract("art. 4º do ECA") == [] and _citation.parse_one("art. 4º do ECA") is None
    assert [c.apelido_novo for c in extract("art. 4º do ECA")] == [True]




def test_identidade_declarada_por_campos_de_tipo_nao_usa_apelido_novo():
    from freoa_verifica.identity import declared_identity
    from freoa_verifica.parsers.model import ParsedDocument

    for tipo in ("CLT", "CTN", "ECA", "Código Penal", "Estatuto da Cidade"):
        doc = ParsedDocument("bcb", "t", f"[tipo={tipo}; numero=999; data=2020-01-01;", None, "")
        assert declared_identity(doc) == (None, None), tipo


def test_verify_verificar_direto_nao_reconhece_apelido_novo():
    from freoa_verifica import verify

    r = verify.verificar("art. 4º do ECA", repo=None, resolver=lambda *a, **k: None, persistir=False)
    assert r.identity.reason_code == "CITACAO_NAO_RECONHECIDA"




# --- rodada final: ordem das consultas, qualificador do recorte, espaçamento, romano canônico --------------------------------------





def test_apelido_de_varias_palavras_com_espacamento_longo_nao_gera_citacao_gigante():
    texto = "art. 5º do CPC; Estatuto" + " " * 3984 + "da Cidade"
    assert [(c.work, c.path, c.confidence) for c in extract(texto)] == [(c.work, c.path, c.confidence) for c in extract(texto, apelidos_novos=False)]
    assert all(len(c.raw) < 4000 for c in extract(texto))
    assert not extract("art. 2º do Estatuto\n\nda Cidade")  # quebra de parágrafo não liga as palavras
    assert _uma("art. 2º do Estatuto  da Cidade").work.number == "10257"




@pytest.mark.parametrize("texto", ["art. 4º, inciso MMMM do ECA", "art. 4º, MMMM, do ECA", "art. 4º, inciso IIII do ECA", "art. 4º, IIV, do ECA",
                                   "art. 4º, VX, do ECA", "art. 4º, inciso MMMM do ECA."])
def test_romano_nao_canonico_ou_acima_de_3999_nunca_confirma(texto):
    for c in extract(texto):
        assert c.confidence == "provavel", (texto, c.path)


@pytest.mark.parametrize("texto, caminho", [("art. 4º, inciso XXXVIII do ECA", "art4.inc38"), ("art. 4º, LXXVIII, do ECA", "art4.inc78"),
                                            ("art. 4º, MMMCMXCIX, do ECA", "art4.inc3999")])
def test_romano_canonico_continua_confirmando(texto, caminho):
    assert (_uma(texto).path, _uma(texto).confidence) == (caminho, "exata")


# --- padrão desligado: a saída é a da base (6d86e5a, antes do #69), citação por citação -----------------------------------------------
# Cada linha: [entrada, extract(entrada), parse_one(entrada)], com (kind, raw, span, número da obra, caminho, confiança, marcas).
# Gerada com o código da base (git archive 6d86e5a) e conferida igual à do código com o #69a, de padrão desligado.

SAIDA_DA_BASE = [
    ["art. 186 do Código Civil", [["norma", "art. 186 do Código Civil", [0, 24], "10406", "art186", "exata", []]], ["norma", "art. 186 do Código Civil", [0, 24], "10406", "art186", "exata", []]],
    ["Aplica-se o art. 5º da Constituição Federal.", [["norma", "art. 5º da Constituição Federal", [12, 43], "1988", "art5", "exata", []]], ["norma", "art. 5º da Constituição Federal", [12, 43], "1988", "art5", "exata", []]],
    ["conforme o art. 1º da Lei das S.A.", [["norma", "art. 1º da Lei das S.A.", [11, 34], "6404", "art1", "exata", []]], ["norma", "art. 1º da Lei das S.A.", [11, 34], "6404", "art1", "exata", []]],
    ["art. 2º da Lei nº 10.257, de 10 de julho de 2001", [["norma", "art. 2º da Lei nº 10.257, de 10 de julho de 2001", [0, 48], "10257", "art2", "exata", []]], ["norma", "art. 2º da Lei nº 10.257, de 10 de julho de 2001", [0, 48], "10257", "art2", "exata", []]],
    ["art. 1º do Código de Processo Civil de 1973", [["norma", "art. 1º do Código de Processo Civil", [0, 35], "13105", "art1", "exata", []]], ["norma", "art. 1º do Código de Processo Civil", [0, 35], "13105", "art1", "exata", []]],
    ["art. 5º do CPC: “Leia a CLT agora.”", [["norma", "art. 5º do CPC", [0, 14], "13105", "art5", "exata", []]], ["norma", "art. 5º do CPC", [0, 14], "13105", "art5", "exata", []]],
    ["arts. 3º e 4º da Lei nº 8.069/1990", [["norma", "arts. 3º e 4º da Lei nº 8.069/1990", [0, 34], "8069", "art3", "exata", []], ["norma", "arts. 3º e 4º da Lei nº 8.069/1990", [0, 34], "8069", "art4", "exata", []]], ["norma", "arts. 3º e 4º da Lei nº 8.069/1990", [0, 34], "8069", "art3", "exata", []]],
    ["art. 4º, § 2º, II, da Lei nº 8.069/1990", [["norma", "art. 4º, § 2º, II, da Lei nº 8.069/1990", [0, 39], "8069", "art4.par2.inc2", "exata", []]], ["norma", "art. 4º, § 2º, II, da Lei nº 8.069/1990", [0, 39], "8069", "art4.par2.inc2", "exata", []]],
    ["art. 4º e art. 8º, § 2º da Lei nº 8.069/1990", [["norma", "art. 4º e art. 8º, § 2º da Lei nº 8.069/1990", [0, 44], "8069", "art4.par2", "provavel", ["citacao_composta"]]], ["norma", "art. 4º e art. 8º, § 2º da Lei nº 8.069/1990", [0, 44], "8069", "art4.par2", "provavel", ["citacao_composta"]]],
    ["art. 88, inciso IIV da Lei nº 8.069/1990", [["norma", "art. 88, inciso IIV da Lei nº 8.069/1990", [0, 40], "8069", "art88.inc5", "provavel", ["inciso_nao_canonico"]]], ["norma", "art. 88, inciso IIV da Lei nº 8.069/1990", [0, 40], "8069", "art88.inc5", "provavel", ["inciso_nao_canonico"]]],
    ["art. 186 e art. 927, parágrafo único, do Código Civil", [["norma", "art. 186 e art. 927, parágrafo único, do Código Civil", [0, 53], "10406", "art186.parunico", "provavel", ["citacao_composta"]]], ["norma", "art. 186 e art. 927, parágrafo único, do Código Civil", [0, 53], "10406", "art186.parunico", "provavel", ["citacao_composta"]]],
    ["Súmula 331 do TST", [["sumula", "Súmula 331", [0, 10], None, None, "provavel", []]], ["sumula", "Súmula 331", [0, 10], None, None, "provavel", []]],
    ["CLT, art. 4º, Lei nº 8.069/1990, art. 5º: norma do Município de São Paulo", [["norma", "art. 4º, Lei nº 8.069/1990", [5, 31], "8069", "art4", "provavel", []]], ["norma", "art. 4º, Lei nº 8.069/1990", [5, 31], "8069", "art4", "provavel", []]],
    ["art. 4º do ECA (Lei nº 8.069/1990)", [["norma", "Lei nº 8.069/1990", [16, 33], "8069", None, "provavel", []]], ["norma", "Lei nº 8.069/1990", [16, 33], "8069", None, "provavel", []]],
    ["art. 1º do CPC e art. 2º do Código Penal", [["norma", "art. 1º do CPC", [0, 14], "13105", "art1", "exata", []]], ["norma", "art. 1º do CPC", [0, 14], "13105", "art1", "exata", []]],
    ["art. 4º do ECA", [], None],
    ["ECA, art. 4º", [], None],
    ["art. 121 do Código Penal", [], None],
    ["art. 5º da CLT", [], None],
    ["art. 3º do CTN", [], None],
    ["o autor invoca o art. 121 do Código Penal na inicial.", [], None],
    ["reunião com o CPP amanhã", [], None],
]


def _resumo(c):
    return None if c is None else [c.kind, c.raw, list(c.span), c.work.number if c.work else None, c.path, c.confidence, list(c.flags)]


@pytest.mark.parametrize("texto, esperado_extract, esperado_parse", SAIDA_DA_BASE, ids=[s[0][:40] for s in SAIDA_DA_BASE])
def test_padrao_desligado_e_identico_ao_da_base(texto, esperado_extract, esperado_parse):
    assert [_resumo(c) for c in _citation.extract(texto)] == esperado_extract
    assert _resumo(_citation.parse_one(texto)) == esperado_parse
    assert [_resumo(c) for c in _citation.extract(texto, apelidos_novos=False)] == esperado_extract
    assert not any(c.apelido_novo for c in _citation.extract(texto))


@pytest.mark.parametrize("texto", ["art. 4º do ECA", "art. 121 do Código Penal", "art. 5º da CLT", "ECA, art. 4º"])
def test_apelido_novo_sem_opt_in_nao_e_reconhecido(texto):
    assert _citation.extract(texto) == [] and _citation.parse_one(texto) is None


def test_verify_verificar_sem_opt_in_nao_reconhece_apelido_novo_nem_com_citacao_isolada():
    from freoa_verifica import verify

    for texto in ("art. 4º do ECA", "art. 121 do Código Penal"):
        r = verify.verificar(texto, repo=None, resolver=lambda *a, **k: None, persistir=False)
        assert r.identity.reason_code == "CITACAO_NAO_RECONHECIDA" and r.citation is None, texto


# --- `Citation.apelido_novo` é interno: não chega à saída serializada, ao recibo nem ao hash ---------------------------------------

def _eca_indexado(tmp_path, monkeypatch):
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    svc = Verifica(home=tmp_path)
    svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                     label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
    return svc


def test_apelido_novo_nao_aparece_na_serializacao_da_citacao():
    import dataclasses
    import hashlib
    import json

    from freoa_verifica.service import _citation_to_dict

    (c,) = _com_caminho("art. 4º do ECA")
    assert c.apelido_novo is True
    saida = _citation_to_dict(c)
    assert "apelido_novo" not in saida and "apelido_novo" not in saida["flags"]
    # o campo não entra no que se serializa nem no que se hasheia: com ele ligado ou desligado a saída é a mesma, byte a byte
    igual = dataclasses.replace(c, apelido_novo=False)
    ser = lambda d: json.dumps(d, sort_keys=True, ensure_ascii=False)  # noqa: E731
    assert ser(_citation_to_dict(igual)) == ser(saida)
    assert hashlib.sha256(ser(saida).encode()).hexdigest() == hashlib.sha256(ser(_citation_to_dict(igual)).encode()).hexdigest()


def test_apelido_novo_nao_aparece_no_resultado_do_verify_nem_no_que_vai_ao_recibo(tmp_path, monkeypatch):
    import json

    from freoa_verifica import verify

    with _eca_indexado(tmp_path, monkeypatch) as svc:
        r = verify.verificar("art. 3º do ECA", repo=None, resolver=svc._resolver_adapter(), persistir=False, apelidos_novos=True)
        assert r.citation is not None and r.citation.apelido_novo is True
        corpo = verify._result_to_json(r)  # é o que `_persist` grava como recibo
        assert "apelido_novo" not in corpo["citation"] and "apelido_novo" not in corpo["citation"]["flags"]
        r.citation.apelido_novo = False
        assert json.dumps(verify._result_to_json(r), sort_keys=True, default=str) == json.dumps(corpo, sort_keys=True, default=str)


@pytest.mark.parametrize("texto", ["art. 3º do ECA estadual", "art. 3º do ECA do Estado de São Paulo"])
def test_verify_direto_citacao_provavel_por_apelido_novo_nunca_vira_verified(tmp_path, monkeypatch, texto):
    from freoa_verifica import verify

    with _eca_indexado(tmp_path, monkeypatch) as svc:
        direto = verify.verificar(texto, repo=None, resolver=svc._resolver_adapter(), persistir=False, apelidos_novos=True)
    assert direto.identity.status != "verified" and direto.citation.confidence == "provavel"


def test_nenhuma_fachada_liga_o_opt_in_dos_apelidos_novos():
    """Trava da 69a (revisão do Fable, 0.2b): o opt-in só liga na Task 5.7, depois das 14 epígrafes conferidas."""
    import ast
    import inspect

    from freoa_verifica import service

    arvore = ast.parse(inspect.getsource(service))
    ligados = [
        n.lineno
        for n in ast.walk(arvore)
        if isinstance(n, ast.keyword) and n.arg == "apelidos_novos"
        and not (isinstance(n.value, ast.Constant) and n.value.value is False)
    ]
    assert ligados == [], f"service.py liga apelidos_novos nas linhas {ligados}"


def test_verify_nao_aceita_citacao_pre_extraida():
    """`_cite` saiu da 69a: permitia confirmar dispositivo e obra diferentes da entrada (D5, 0.2b r1)."""
    import inspect

    from freoa_verifica import verify

    assert "_cite" not in inspect.signature(verify.verificar).parameters
