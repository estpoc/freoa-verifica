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


def test_fachada_so_confirma_artigo_por_apelido_novo_quando_a_entrada_e_so_a_citacao(tmp_path, monkeypatch):
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        for texto in ["Ver o art. 3º do ECA.", "art. 1º do ECA, cf. Decreto Federal nº 8.069/2013"]:
            r = svc.verificar_texto(texto)
            assert [c["status"] for c in r["citacoes"] if c["caminho"]] == ["requer_conferencia"], (texto, r["citacoes"])
            assert svc.verificar_citacao(texto)["identity"]["reason_code"] != "OBRA_E_CAMINHO_OK", texto
        r = svc.verificar_texto("art. 3º do ECA")
        assert [(c["caminho"], c["status"]) for c in r["citacoes"] if c["caminho"]] == [("art3", "encontrada")]
        unica = svc.verificar_citacao("art. 3º do ECA (Lei nº 8.069/1990)")
        assert unica["identity"]["reason_code"] == "OBRA_E_CAMINHO_OK" and unica["citation"]["path"] == "art3"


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


def test_fachadas_nao_confirmam_o_que_a_entrada_nao_escreveu(tmp_path, monkeypatch):
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        for texto in ["art. 4º do ECA (Lei nº 8.069/1990 do Estado de São Paulo)", "art. 4º do ECA (Lei nº 8.069, de 12 de 07 de 1990)",
                      "art. 4º do ECA (Lei nº 8.069/0090)", "ECA, art. 3º", "art. 3º, caput, § 1º, do ECA"]:
            assert svc.verificar_citacao(texto)["identity"]["status"] != "verified", texto
            assert all(c["status"] != "encontrada" for c in svc.verificar_texto(texto)["citacoes"]), texto
            assert svc.resolver_citacao(texto)["status"] != "encontrada", texto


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


@pytest.mark.parametrize("texto", ENTRADAS_DE_INTERFERENCIA)
def test_apelido_novo_nao_altera_nada_do_que_o_extrator_de_sempre_emite(texto):
    base = extract(texto, apelidos_novos=False)
    com = [c for c in extract(texto) if not c.apelido_novo]
    assert com == base
    assert all(c.apelido_novo for c in extract(texto) if c not in base)
    a_base = parse_one(texto)
    if base and not (len(base) == 1 and base[0].path is None and a_base.apelido_novo):
        from freoa_verifica.citation import _extract_base

        assert a_base == max(_extract_base(texto.strip()), key=lambda c: c.span[1] - c.span[0])


def test_apelido_novo_nao_encurta_o_trecho_conferido_da_citacao_anterior(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(home=tmp_path) as svc:
        (cpc, *_resto) = svc.verificar_texto("art. 5º do CPC: “Leia a CLT agora.”")["citacoes"]
    assert cpc["citacao"] == "art. 5º do CPC" and cpc["trecho_conferido"] == "Leia a CLT agora."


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


def test_apelidos_novos_so_sao_pedidos_pelas_fachadas_de_citacao():
    """Percorre o pacote (AST): `apelidos_novos=True` só aparece nos pontos de entrada de citação do usuário."""
    import ast
    from pathlib import Path

    permitidos = {("service.py", "resolver_citacao"), ("service.py", "verificar_citacao"), ("service.py", "verificar_texto"),
                  ("service.py", "guardado")}  # `guardado`: resposta de identidade ambígua de verificar_citacao
    achados = set()

    class _Visita(ast.NodeVisitor):
        def __init__(self, arquivo):
            self.arquivo, self.pilha = arquivo, []

        def _funcao(self, no):
            self.pilha.append(no.name)
            self.generic_visit(no)
            self.pilha.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = _funcao

        def visit_keyword(self, no):
            if no.arg == "apelidos_novos" and isinstance(no.value, ast.Constant) and no.value.value is True:
                achados.add((self.arquivo, self.pilha[-1] if self.pilha else "<modulo>"))
            self.generic_visit(no)

    raiz = Path(_citation.__file__).parent
    for arq in raiz.rglob("*.py"):
        _Visita(arq.name).visit(ast.parse(arq.read_text(encoding="utf-8-sig")))
    achados = {a for a in achados if a[0] != "citation.py"}  # o próprio extrator se chama com True na segunda passada
    assert achados <= permitidos and ("service.py", "verificar_texto") in achados, achados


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


def test_verificar_texto_limite_de_200_e_trechos_sao_os_da_base(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(home=tmp_path) as svc:
        r = svc.verificar_texto("CTN; " * 200 + "art. 5º do CPC")
        assert any(c["citacao"] == "art. 5º do CPC" for c in r["citacoes"])  # a citação da base não é cortada pelas novas
        assert r["total_processado"] == 200 and r["truncado"] is True and r["total_detectado"] == 201
        r = svc.verificar_texto("art. 5º do CPC: “Leia a CLT agora.”")
        cpc = next(c for c in r["citacoes"] if c["citacao"] == "art. 5º do CPC")
        assert cpc["trecho_conferido"] == "Leia a CLT agora."
        base = svc.verificar_texto("art. 5º do CPC: “Leia a XYZ agora.”")["citacoes"][0]
        assert base["trecho_conferido"] == "Leia a XYZ agora."


# --- rodada final: ordem das consultas, qualificador do recorte, espaçamento, romano canônico --------------------------------------

def test_consulta_de_apelido_novo_nunca_muda_o_resultado_da_base_no_mesmo_texto(tmp_path, monkeypatch):
    """As citações da extração de sempre são consultadas primeiro, na ordem delas; as por apelido novo, depois."""
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    ordem = []
    with Verifica(home=tmp_path) as svc:
        original = svc.verificar_citacao

        def espia(citacao, *a, **k):
            ordem.append(citacao)
            return original(citacao, *a, **k)

        monkeypatch.setattr(svc, "verificar_citacao", espia)
        r = svc.verificar_texto("art. 4º do ECA; art. 1º da Lei nº 13.874/2019")
    assert ordem == ["art. 1º da Lei nº 13.874/2019", "art. 4º do ECA"]
    assert [c["span"][0] for c in r["citacoes"]] == sorted(c["span"][0] for c in r["citacoes"])  # a resposta sai por posição


@pytest.mark.parametrize("texto", ["art. 4º do ECA estadual", "art. 4º do ECA do Estado de São Paulo"])
def test_citacao_provavel_por_apelido_novo_nunca_vira_exata_a_jusante(tmp_path, monkeypatch, texto):
    from freoa_verifica import verify
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    corpo = ("<html><head></head><body><p>LEI No 8.069, DE 13 DE JULHO DE 1990</p>"
             + "".join(f"<p>Art. {n}º Texto do artigo {n}.</p>" for n in range(1, 6)) + "</body></html>").encode("utf-8")
    url = "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm"
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=ECA, document=parse_planalto(corpo, base_url=url), body=corpo, url=url,
                         label="8069/1990", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        direto = verify.verificar(texto, repo=None, resolver=svc._resolver_adapter(), persistir=False, apelidos_novos=True)
        assert direto.identity.status != "verified" and direto.citation.confidence == "provavel"
        (c,) = [c for c in svc.verificar_texto(texto)["citacoes"] if c["caminho"]]
        assert c["confidence"] == "provavel" and c["status"] == "requer_conferencia"
        assert c["verificacao"]["citation"]["confidence"] == "provavel"
        assert APELIDO_NOVO_NAO_CONFIRMA in c["verificacao"]["citation"]["flags"]
        out = svc.verificar_citacao(texto)
        assert out["identity"]["reason_code"] == "ASSOCIACAO_REQUER_CONFERENCIA" and out["citation"]["confidence"] == "provavel"


def test_apelido_de_varias_palavras_com_espacamento_longo_nao_gera_citacao_gigante():
    texto = "art. 5º do CPC; Estatuto" + " " * 3984 + "da Cidade"
    assert [(c.work, c.path, c.confidence) for c in extract(texto)] == [(c.work, c.path, c.confidence) for c in extract(texto, apelidos_novos=False)]
    assert all(len(c.raw) < 4000 for c in extract(texto))
    assert not extract("art. 2º do Estatuto\n\nda Cidade")  # quebra de parágrafo não liga as palavras
    assert _uma("art. 2º do Estatuto  da Cidade").work.number == "10257"


def test_apelido_novo_que_nao_cabe_no_limite_e_descartado_em_silencio(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    texto = "art. 5º do CPC; Estatuto" + " " * 3984 + "da Cidade"
    with Verifica(home=tmp_path) as svc:
        r = svc.verificar_texto(texto)
    assert [c["citacao"] for c in r["citacoes"]] == ["art. 5º do CPC"]


@pytest.mark.parametrize("texto", ["art. 4º, inciso MMMM do ECA", "art. 4º, MMMM, do ECA", "art. 4º, inciso IIII do ECA", "art. 4º, IIV, do ECA",
                                   "art. 4º, VX, do ECA", "art. 4º, inciso MMMM do ECA."])
def test_romano_nao_canonico_ou_acima_de_3999_nunca_confirma(texto):
    for c in extract(texto):
        assert c.confidence == "provavel", (texto, c.path)


@pytest.mark.parametrize("texto, caminho", [("art. 4º, inciso XXXVIII do ECA", "art4.inc38"), ("art. 4º, LXXVIII, do ECA", "art4.inc78"),
                                            ("art. 4º, MMMCMXCIX, do ECA", "art4.inc3999")])
def test_romano_canonico_continua_confirmando(texto, caminho):
    assert (_uma(texto).path, _uma(texto).confidence) == (caminho, "exata")
