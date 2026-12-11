"""Task 3.7 (N4 do issue #67, decisão XXXX): anotação editorial do Planalto clássico fora do texto servido.

"(Regulamento)", "(Vide ...)", "(Incluído Lei ...)" sem "pelo", "(Redação da pela ...)" e nota cortada no ano saem
do texto do dispositivo. "(Vigência encerrada)" e todo texto normativo ficam; a nota cortada continua marcada
(`NOTA_EDITORIAL_TRUNCADA`, decisão 0094)."""
from __future__ import annotations

from pathlib import Path

import pytest

from freoa_verifica.parsers.html_devices import PARSER_VERSION
from freoa_verifica.parsers.planalto import parse_planalto
from tests.test_0091_cf_entrega import _html

FIX = Path(__file__).parent / "fixtures"
URL = "https://example.invalid/l9999.htm"


def _fixture(nome: str):
    raw = (FIX / nome).read_bytes().decode("cp1252", "replace")
    return parse_planalto(raw, base_url="https://www.planalto.gov.br/ccivil_03/leis/x.htm")


def _vigente(doc, path: str) -> str:
    prov = next(p for p in doc.provisions if p.path == path)
    return next(r for r in reversed(prov.redactions) if not r.struck).text


def _sint(corpo: str):
    return parse_planalto(_html(corpo), base_url=URL)


def test_versao_do_parser():
    assert PARSER_VERSION == "1.2.11"


def test_regulamento_sai_do_texto_na_lei_6385():
    doc = _fixture("planalto_lei_6385_1976.html")
    t = _vigente(doc, "art6")
    assert t.endswith("mercado de capitais.")
    assert "Regulamento" not in t and "Redação dada" not in t
    ann = next(r for p in doc.provisions if p.path == "art6" for r in p.redactions if not r.struck).annotations
    assert {"regulamento", "redacao_dada"} <= {a.kind for a in ann}


def test_incluido_sem_pelo_sai_do_texto_na_lei_10406():
    t = _vigente(_fixture("planalto_lei_10406_2002.html"), "art698.parunico")
    assert t.startswith("A cláusula del credere")
    assert "Incluído" not in t and "14.690" not in t and "poderá ser parcial." in t


def test_redacao_da_pela_com_erro_da_fonte_sai_do_texto_na_lei_6404():
    t = _vigente(_fixture("planalto_lei_6404_1976.html"), "art124.par1")
    assert t.endswith("deverá ser feita:") and "Redação" not in t


def test_vigencia_encerrada_fica_na_lei_6404():
    doc = _fixture("planalto_lei_6404_1976.html")
    prov = next(p for p in doc.provisions if p.path == "art289.par1")
    assert any("(Vigência encerrada)" in r.text for r in prov.redactions)


@pytest.mark.parametrize("nota", [
    "(Vide Lei no 9.457, de 1997)",
    "(Vide art. 5 da Lei no 9.457 (ementa), de 1997)",
    "(Vide: Decreto no 1, de 2000)",
    "(Regulamento)",
    "(Incluído Lei no 14.690, de 2023)",
    "(Incluída Decreto-Lei no 3, de 1941)",
    "(Redação da pela Lei no10.303, de 2001)",
])
def test_nota_completa_sai(nota):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar o título. {nota}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == "registrar o título."
    assert _vigente(doc, "art1.inc2") == "outro."


@pytest.mark.parametrize("nota, marca", [
    ("(Redação dada pela Emenda Constitucional no 40, de 2", True),
    ("(Incluído pela Lei no 9.457, de 5 de", True),
    ("(Redação dada pela Lei no 13.986, de 2020", False),
])
def test_nota_cortada_sai_do_texto_e_a_marca_fica_so_se_cortada(nota, marca):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar o título. {nota}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == "registrar o título."
    assert bool({i.path for i in doc.issues if i.code == "NOTA_EDITORIAL_TRUNCADA"}) is marca


# --- negativos: nenhum texto normativo sai -------------------------------------------------------------------------

@pytest.mark.parametrize("texto", [
    "registrar o título (Vigência encerrada)",
    "observar o Regulamento e o Regimento, nos prazos de 8 (oito) dias",
    "cumprir o Regulamento (art. 5) e o que dispuser a Lei",
    "vide o disposto no art. 5, inclusive no que se refere ao Regulamento",
    "obedecer o Decreto (Incluído no rol do art. 3) para os fins desta Lei",
    "pagar a taxa (Incluída a de fiscalização) em dobro",
    "aplicar a Lei no 9.457, de 5 de novembro de 1997, e o Decreto no 1, de 2000",
])
def test_texto_normativo_nao_e_removido(texto):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - {texto}.</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == f"{texto}."


def test_nota_no_meio_da_frase_nao_corta_o_que_vem_depois():
    doc = _sint("<p>Art. 1 Cabe:</p><p>I - registrar (Regulamento) o título de crédito.</p><p>II - outro.</p>")
    assert "o título de crédito." in _vigente(doc, "art1.inc1")


# --- rodada 2 (achado 1 da auditoria): cauda aberta só sai se for nota de ato; o incerto fica ----------------------

@pytest.mark.parametrize("cauda", [
    "(Incluída a taxa de fiscalização no exercício de 2020",
    "(Incluída a taxa prevista na Lei no 1, de 2020",
    "(Incluído o prazo do art. 5 da Lei no 9.457, de 1997",
    "(Regulamento exige o recolhimento até 2020",
    "(Regulamento",
    "(Vide o disposto adiante e recolha a taxa até 2020",
    "(Vide as hipóteses; recolher na forma da Lei no 1, de 2020",
    "(Redação dada ao caput conforme o prazo de 2020",
    "(Acrescida a obrigação de pagar em 2020",
    "(Renumerado o prazo para 2020",
    "(Incluída pela",
    "(Redação dada pela Lei e o texto segue até 2020",
])
def test_cauda_aberta_que_nao_e_nota_de_ato_fica_no_texto(cauda):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar as receitas. {cauda}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == f"registrar as receitas. {cauda}"


@pytest.mark.parametrize("nota", [
    "(Incluído Lei fiscal, de 2023)",
    "(Incluída Decreto pago em 2020)",
])
def test_nota_fechada_sem_pelo_exige_ato_numerado(nota):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar o título. {nota}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == f"registrar o título. {nota}"


@pytest.mark.parametrize("nota, truncada", [
    ("(Incluído pela Lei no 9.457, de 5 de maio de 1997", False),
    ("(Incluída pela Medida Provisória no 2.200-2, de 2001", False),
    ("(Redação dada pelo Decreto-Lei no 3, de 1941", False),
    ("(Redação dada pela Lei Complementar no 95, de 26 de", True),
    ("(Acrescido pela Emenda Constitucional no 40, de 2", True),
    ("(Renumerado pela Lei no 9.457", True),
    ("(Vide Lei no 9.457, de 1997", False),
    ("(Vide art. 5 da Lei no 9.457, de 1997", False),
    ("(Redação da pela Lei no10.303, de 2001", False),
    ("(Incluído Lei no 14.690, de 2023", False),
])
def test_cauda_aberta_de_nota_de_ato_sai(nota, truncada):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar o título. {nota}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == "registrar o título."
    assert bool([i for i in doc.issues if i.code == "NOTA_EDITORIAL_TRUNCADA"]) is truncada


# Sintéticos locais: ressalvas e comandos não são notas editoriais (D5, rodada 3).
@pytest.mark.parametrize("nota", [
    "(incluída Lei no 1, de 2020, apenas quanto ao prazo)",
    "(Incluído Decreto-Lei no 3, de 1941, salvo quanto à multa)",
    "(Incluídas Resolução no 2, de 2020 e a obrigação de recolher)",
    "(Incluído Lei no 1, desde que cumprido o prazo)",
    "(Incluído Lei fiscal, de 2023)",
    "(Vide: cumpra a Lei no 1, de 2020)",
    "(Vide o art. 5 e cumpra a Lei no 1, de 2020",
    "(Vide, recolha na forma da Lei no 1, de 2020",
    "(Vide Lei no 1, de 5 de cumpra de 2020",
    "( Vide o art. 5 e cumpra a Lei no 1, de 2020",
])
@pytest.mark.parametrize("consulta", ["completa", "amputada"])
def test_restricao_normativa_nao_vira_confirmacao_amputada(nota, consulta):
    from hashlib import sha256

    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar

    # Fechadas ficam no meio da frase; abertas são caudas, como na auditoria.
    fim = " na liquidação." if nota.endswith(")") else ""
    completo = f"observar as normas {nota}{fim}"
    amputado = f"observar as normas{fim}"
    body = _html(f"<p>Art. 1 Cabe:</p><p>I - {completo}</p><p>II - outro.</p>")
    doc = parse_planalto(body, base_url=URL)
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        work_id="sintetica", work_key=WorkKey("federal", "lei", "9999", 2000),
        document=doc, work_date="2000-01-01", capture_id="sintetica",
        sha256=sha256(body).hexdigest(), url=URL, fetched_at="2026-12-05T00:00:00Z",
        quarantined=False,
    ))
    resultado = verificar(
        "art. 1, inciso I, da Lei 9.999/2000",
        trecho=completo if consulta == "completa" else amputado,
        resolver=resolver, persistir=False,
    )
    if not nota.endswith(")"):
        # Cauda incerta bloqueia: o amputado seria uma substring válida da fonte.
        assert resultado.text.status == "unknown"
    elif consulta == "completa":
        assert resultado.text.status == "verified"
    else:
        assert resultado.text.status == "divergent"
    assert _vigente(doc, "art1.inc1") == completo


@pytest.mark.parametrize("nota", [
    "(Vide ADI no 7055)",
    "(Vide ADIN 4815)",
    "(Vide Recurso Extraordinário no 646.721)",
    "(Incluído pela Lei no 9.447, 14.3.1997)",
    "(Incluído pelo Decreto autônomo no 3.995, de 2001)",
    "(Incluída dada pela Lei no 9.457, de 1997)",
])
def test_gramatica_preserva_formas_editoriais_das_capturas(nota):
    doc = _sint(f"<p>Art. 1 Cabe:</p><p>I - registrar o título. {nota}</p><p>II - outro.</p>")
    assert _vigente(doc, "art1.inc1") == "registrar o título."


# Congelado da origin/main 31adcd1: tipo, express?o e flags, na ordem.
LEGADO = [('redacao_dada', '\\(\\s*(?:Redação|Redacao)\\s+(?:dada\\s+)?pel[ao]\\s+(.+?)\\s*\\)', 50), ('incluido', '\\(\\s*(?:Incluído|Incluida|Incluído|Incluída|Incluido|Artigo\\s+incluído|Inciso\\s+incluído|Parágrafo\\s+incluído|Alínea\\s+incluída|Parágrafo\\s+incluído)[^)]*?pel[ao]\\s+(.+?)\\s*\\)', 50), ('incluido', '\\(\\s*(?:Incluído|Incluída|Incluido|Incluida)\\s+pel[ao]\\s+(.+?)\\s*\\)', 50), ('revogado', '\\(\\s*(?:Revogado|Revogada|Revogados|Revogadas)\\s+pel[ao]\\s+(.+?)\\s*\\)', 50), ('revogado', '\\(\\s*(?:Revogado|Revogada)\\s*\\)', 34), ('vide', '\\(\\s*Vide\\s+(.+?)\\s*\\)', 50), ('vigencia', '\\(\\s*Vigência\\s*\\)', 34), ('producao_efeitos', '\\(\\s*Produção\\s+de\\s+efeitos?\\s*\\)', 34), ('veto', '\\(\\s*VETADO\\s*\\)', 34), ('renumerado', '\\(\\s*Renumerado\\s+.+?\\)', 50)]


def test_identidade_integral_do_legado():
    from freoa_verifica.parsers.html_devices import _ANNOT_PATTERNS

    assert [(k, p.pattern, p.flags) for k, p in _ANNOT_PATTERNS] == LEGADO


def _confrontar(nota):
    from hashlib import sha256

    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar

    body = _html(f"<p>Art. 1 Cabe:</p><p>I - observar as normas. {nota}</p><p>II - outro.</p>")
    doc = parse_planalto(body, base_url=URL)
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        work_id="sintetica", work_key=WorkKey("federal", "lei", "9999", 2000),
        document=doc, work_date="2000-01-01", capture_id="sintetica",
        sha256=sha256(body).hexdigest(), url=URL, fetched_at="2026-12-05T00:00:00Z",
        quarantined=False,
    ))
    return doc, verificar(
        "art. 1, inciso I, da Lei 9.999/2000", trecho="observar as normas.",
        resolver=resolver, persistir=False,
    )


@pytest.mark.parametrize("nota, motivo", [
    ("(Incluído pela Lei no 1, de 5 de maio de 2099, com efeitos a partir de 2100)", "NAO_EXISTIA"),
    ("(Incluído pela Lei no 1, de 1º de janeiro de 2099)", "INICIO_SUCESSOR_DESCONHECIDO"),
    ("(Incluído Lei no 1, de 5 de maio de 2099)", "NAO_EXISTIA"),
])
def test_inclusao_futura_preserva_sinal_temporal(nota, motivo):
    doc, result = _confrontar(nota)
    assert result.text.status == "unknown"
    assert result.text.reason_code == motivo
    assert result.temporal.status != "vigente_na_fonte"
    ann = next(a for p in doc.provisions for r in p.redactions for a in r.annotations if a.kind == "incluido")
    assert ann.act_ref
    if "5 de maio" in nota:
        assert ann.act_date == "2099-05-05"


@pytest.mark.parametrize("nota", [
    "(Vide ADI 1234/DF)", "(Vide ADI 1234 - medida cautelar)",
    "(Vide art. 5, inciso II, da Lei no 1, de 2020)",
])
def test_vide_legado_preserva_incerteza(nota):
    doc, result = _confrontar(nota)
    assert result.temporal.status == "unknown"
    assert any(a.kind == "vide" for p in doc.provisions for r in p.redactions for a in r.annotations)


@pytest.mark.parametrize("nota", [
    "(Vide: Lei no 1 (ementa), de 1997)",
    "(Vide os arts. 5º-A, 6 e 7 a 9 da Lei no 1 (ementa), de 1997)",
    "(Incluídas Resolução no 2/2020)",
])
def test_aditivos_anotam_sem_residuo(nota):
    doc, _ = _confrontar(nota)
    assert _vigente(doc, "art1.inc1") == "observar as normas."
    assert any(a.kind in {"vide", "incluido"} for p in doc.provisions for r in p.redactions for a in r.annotations)


@pytest.mark.parametrize("nota, kind", [
    ("(Incluído Lei no 1, de 2020", "nota_sem_fecho"),
    ("(Incluído Lei no 1, de 20", "nota_truncada"),
    ("(Vide: Lei no 1 (ementa), de 5 de maio de 20", "nota_truncada"),
    ("(Vide Lei no 1 (ementa), de 5 de maio de 20", "nota_truncada"),
])
def test_cauda_anotada_e_marca_nascida_da_anotacao(nota, kind):
    doc, result = _confrontar(nota)
    assert _vigente(doc, "art1.inc1") == "observar as normas."
    assert any(a.kind == kind for p in doc.provisions for r in p.redactions for a in r.annotations)
    marks = [i for i in doc.issues if i.code == "NOTA_EDITORIAL_TRUNCADA"]
    assert bool(marks) == (kind == "nota_truncada")
    if marks:
        assert marks[0].path == "art1.inc1"
        assert marks[0].blocking_scope == "provision"
        assert result.text.status == "unknown"


def test_cauda_com_ementa_nao_perde_abertura_por_nota_anterior_igual():
    doc, _ = _confrontar(
        "(Vide Lei no 1 (ementa), de 1997) (Vide Lei no 1 (ementa), de 2020"
    )
    assert _vigente(doc, "art1.inc1") == "observar as normas."
    assert any(a.kind == "nota_sem_fecho" for p in doc.provisions for r in p.redactions for a in r.annotations)


def test_remocao_de_regulamento_nao_fabrica_cauda_editorial():
    doc, result = _confrontar("(Incluído Lei no 1, de (Regulamento)2020")
    assert _vigente(doc, "art1.inc1") == "observar as normas. (Incluído Lei no 1, de 2020"
    assert result.text.status == "unknown"
    assert result.text.reason_code == "NOTA_EDITORIAL_TRUNCADA"
    assert not any(a.kind == "nota_sem_fecho" for p in doc.provisions for r in p.redactions for a in r.annotations)


@pytest.mark.parametrize("distribuicao", ["mesmo_no", "notas_separadas", "primeira_no_corpo"])
@pytest.mark.parametrize("legado", ["Incluído pela", "Redação dada pela"])
@pytest.mark.parametrize("aditivo", ["Incluído", "Redação da pela"])
@pytest.mark.parametrize("aditivo_primeiro", [False, True])
@pytest.mark.parametrize("extrator", ["elemento", "texto"])
def test_aditivo_preserva_precedencia_temporal_legada(
    legado, aditivo, aditivo_primeiro, extrator, distribuicao, monkeypatch,
):
    from freoa_verifica.parsers import html_devices as hd

    if extrator == "texto":
        monkeypatch.setattr(
            hd, "extract_annotations_from_element",
            lambda el, *, base_url: hd.extract_annotations_from_text(hd.paragraph_plain_text(el)),
        )
    antiga = f"({legado} Lei no 1, de 5 de maio de 2099)"
    nova = f"({aditivo} Lei no 2, de 5 de maio de 2001)"
    notas = f"{nova} {antiga}" if aditivo_primeiro else f"{antiga} {nova}"
    primeira, segunda = (nova, antiga) if aditivo_primeiro else (antiga, nova)
    if distribuicao == "notas_separadas":
        notas = f"</p><p>{primeira}</p><p>{segunda}"
    elif distribuicao == "primeira_no_corpo":
        notas = f"{primeira}</p><p>{segunda}"
    # Oráculo legado: mesmos padrões congelados, sem os aditivos A1–A4.
    with monkeypatch.context() as contexto:
        contexto.setattr(hd, "_ADDITIVE_ANNOT_PATTERNS", [])
        antes, esperado = _confrontar(notas)
    depois, obtido = _confrontar(notas)
    assert esperado.text.status == "unknown"
    assert esperado.temporal.status != "vigente_na_fonte"
    assert (obtido.text.status, obtido.text.reason_code) == (
        esperado.text.status, esperado.text.reason_code,
    )
    assert obtido.temporal.status == esperado.temporal.status
    antigas = next(p for p in antes.provisions if p.path == "art1.inc1").redactions[0].annotations
    novas = next(p for p in depois.provisions if p.path == "art1.inc1").redactions[0].annotations
    assert novas[:len(antigas)] == antigas
    assert len(novas) > len(antigas)
    assert _vigente(depois, "art1.inc1") == "observar as normas."


# Task 3.7ax: sintéticos gerados aqui; notas partidas expõem a escolha P/V.
LEGADAS_MISTAS = [
    ("redacao_dada", "(Redação <s>anterior </s>dada pela Lei no 1, de 5 de maio de 2099)"),
    ("incluido", "(Inclu<s>anterior</s>ído pela Lei no 1, de 5 de maio de 2099)"),
    ("revogado", "(Revog<s>anterior</s>ado pela Lei no 1, de 2099)"),
    ("vide", "(Vi<s>anterior</s>de ADI 1234)"),
    ("vigencia", "(Vigên<s>anterior</s>cia)"),
    ("producao_efeitos", "(Produção <s>anterior </s>de efeitos)"),
    ("veto", "(VETA<s>anterior</s>DO)"),
    ("renumerado", "(Renume<s>anterior</s>rado pela Lei no 1, de 2099)"),
]
ADITIVAS_MISTAS = [
    ("regulamento", "(Regulamento)"),
    ("incluido", "(Incluído Lei no 2, de 2001)"),
    ("redacao_dada", "(Redação da pela Lei no 2, de 2001)"),
    ("vide", "(Vide: Lei no 2, de 2001)"),
]
DISPOSITIVOS_MISTOS = [
    ("Art. 1", "art1", "art. 1"),
    ("I -", "art1.inc1", "art. 1, inciso I"),
    ("§ 1º", "art1.par1", "art. 1, § 1º"),
    ("Parágrafo único.", "art1.parunico", "art. 1, parágrafo único"),
    ("a)", "art1.inc1.ali-a", "art. 1, inciso I, alínea a"),
]


def _corpo_misto(rotulo, notas):
    prefixo = "" if rotulo == "Art. 1" else "<p>Art. 1 Cabe:</p>"
    if rotulo == "a)":
        prefixo += "<p>I - Cabe:</p>"
    return f"{prefixo}<p>{rotulo} observar as normas. {notas}</p><p>Art. 2 outro.</p>"


def _oraculo_legado(monkeypatch, corpo):
    import re

    from freoa_verifica.parsers import html_devices as hd

    with monkeypatch.context() as contexto:
        contexto.setattr(hd, "_ADDITIVE_ANNOT_PATTERNS", [])
        contexto.setattr(hd, "_OPEN_EDITORIAL", re.compile(r"(?!)"))
        return _sint(corpo)


def _redacao_viva(doc, path):
    return next(r for p in doc.provisions if p.path == path for r in reversed(p.redactions) if not r.struck)


def _i1(antes, depois, *, issues_antes=None):
    # Igualdade de dataclasses confere todos os campos, incluindo href e datas.
    novos = {p.path: p for p in depois.provisions}
    for prov in antes.provisions:
        if prov.path not in novos:
            continue
        atual = novos[prov.path]
        for struck in (False, True):
            antigas = [r for r in prov.redactions if r.struck == struck]
            novas = [r for r in atual.redactions if r.struck == struck]
            assert len(novas) >= len(antigas)
            for antiga, nova in zip(antigas, novas):
                it = iter(nova.annotations)
                assert all(any(a == b for b in it) for a in antiga.annotations), prov.path
                temporal = [a for a in antiga.annotations if a.kind in {"incluido", "redacao_dada"}]
                if temporal:
                    assert next(a for a in nova.annotations if a.kind in {"incluido", "redacao_dada"}) == temporal[0]
    assert all(i in depois.issues for i in (antes.issues if issues_antes is None else issues_antes))


def test_oraculo_legado_independe_de_checkout(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "repositorio_inexistente"))
    oraculo = parser_main.__wrapped__()
    try:
        modulo = next(oraculo)
        assert callable(modulo.parse_html_devices)
    finally:
        oraculo.close()


@pytest.fixture(scope="module")
def parser_main():
    import sys
    import types

    from tests.fixture_util import load_fixture

    # Snapshot literal da base anterior à mudança editorial; origem e hash no manifesto.
    source = load_fixture("html_devices_legado_669e11f").decode("utf-8")
    modulo = types.ModuleType("freoa_verifica.parsers._main_editorial_test")
    sys.modules[modulo.__name__] = modulo
    # Código local versionado, usado como oráculo independente exigido pela task.
    exec(compile(source, "<html_devices_legado_669e11f>", "exec"), modulo.__dict__)  # noqa: S102
    yield modulo
    del sys.modules[modulo.__name__]


def _sint_main(monkeypatch, parser_main, corpo):
    from freoa_verifica.parsers import planalto

    with monkeypatch.context() as contexto:
        contexto.setattr(planalto, "parse_html_devices", parser_main.parse_html_devices)
        return _sint(corpo)


def _verificar_doc(doc, corpo, citacao):
    from hashlib import sha256

    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar

    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        work_id="sintetica", work_key=WorkKey("federal", "lei", "9999", 2000),
        document=doc, work_date="2000-01-01", capture_id="sintetica",
        sha256=sha256(_html(corpo)).hexdigest(), url=URL, fetched_at="2026-12-05T00:00:00Z",
        quarantined=False,
    ))
    return verificar(f"{citacao}, da Lei 9.999/2000", trecho="observar as normas.", resolver=resolver, persistir=False)


def test_m1_reproducao_literal_d5(monkeypatch):
    corpo = _corpo_misto("I -", LEGADAS_MISTAS[0][1] + " (Regulamento)")
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    _i1(antes, depois)
    anns = _redacao_viva(depois, "art1.inc1").annotations
    assert [a.kind for a in anns] == ["redacao_dada", "regulamento"]
    assert anns[0].raw == "(Redação dada pela Lei nº 1, de 5 de maio de 2099)"
    assert anns[0].act_date == "2099-05-05"
    for doc in (antes, depois):
        result = _verificar_doc(doc, corpo, "art. 1, inciso I")
        assert (result.text.status, result.text.reason_code) == ("unknown", "MIXED_STRIKE")


@pytest.mark.parametrize("legada", LEGADAS_MISTAS, ids=lambda x: x[0])
@pytest.mark.parametrize("aditiva", ADITIVAS_MISTAS, ids=lambda x: x[0])
@pytest.mark.parametrize("dispositivo", DISPOSITIVOS_MISTOS, ids=lambda x: x[1])
@pytest.mark.parametrize("nova_primeiro", [False, True])
def test_m2_classe_mista_preserva_legadas(monkeypatch, legada, aditiva, dispositivo, nova_primeiro):
    rotulo, path, citacao = dispositivo
    notas = [legada[1], aditiva[1]]
    if nova_primeiro:
        notas.reverse()
    corpo = _corpo_misto(rotulo, " ".join(notas))
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    antigas = _redacao_viva(antes, path).annotations
    assert any(a.kind == legada[0] for a in antigas)
    _i1(antes, depois)
    novas = _redacao_viva(depois, path).annotations
    assert novas[:len(antigas)] == antigas
    assert any(a.kind == aditiva[0] for a in novas[len(antigas):])
    esperado = _verificar_doc(antes, corpo, citacao)
    obtido = _verificar_doc(depois, corpo, citacao)
    assert (obtido.text.status, obtido.text.reason_code, obtido.temporal.status) == (
        esperado.text.status, esperado.text.reason_code, esperado.temporal.status,
    )


@pytest.mark.parametrize("rotulo,path,_", DISPOSITIVOS_MISTOS)
def test_m3_nova_so_na_parte_viva(monkeypatch, rotulo, path, _):
    corpo = _corpo_misto(rotulo, "(Redação dada pela Lei no 1, de 2099) (Regula<s>anterior</s>mento)")
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    _i1(antes, depois)
    antigas = _redacao_viva(antes, path).annotations
    novas = _redacao_viva(depois, path).annotations
    assert novas[:-1] == antigas
    assert novas[-1].kind == "regulamento"


@pytest.mark.parametrize("rotulo,path,_", DISPOSITIVOS_MISTOS)
@pytest.mark.parametrize("ano,kind", [("20", "nota_truncada"), ("2020", "nota_sem_fecho")])
@pytest.mark.parametrize("legada_partida", [False, True])
def test_m4_cauda_mista_preserva_sinais(monkeypatch, parser_main, rotulo, path, _, ano, kind, legada_partida):
    legada = LEGADAS_MISTAS[0][1] if legada_partida else "(Redação dada pela Lei no 1, de 2099)"
    abertura = "Incluído" if legada_partida else "Inclu<s>anterior</s>ído"
    corpo = _corpo_misto(rotulo, f"{legada} ({abertura} Lei no 2, de {ano}")
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    # O oráculo sem A5 mantém a sentinela nova da r3, que marca cauda em ano.
    # I1(c) exige as Issues da main real, não essa combinação artificial.
    main = _sint_main(monkeypatch, parser_main, corpo)
    _i1(antes, depois, issues_antes=main.issues)
    _i1(main, depois)
    novas = _redacao_viva(depois, path).annotations
    assert novas[0] == _redacao_viva(antes, path).annotations[0]
    assert novas[-1].kind == kind
    codigos = {i.code for i in depois.issues if i.path == path}
    assert "MIXED_STRIKE" in codigos
    assert ("NOTA_EDITORIAL_TRUNCADA" in codigos) == (kind == "nota_truncada")


@pytest.mark.parametrize("rotulo,path,_", DISPOSITIVOS_MISTOS)
def test_m5_legada_de_p_prevalece_sobre_v(monkeypatch, rotulo, path, _):
    corpo = _corpo_misto(rotulo, "(Vide ADI 1234) " + LEGADAS_MISTAS[0][1] + " (Regulamento)")
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    _i1(antes, depois)
    antigas = _redacao_viva(antes, path).annotations
    assert [a.kind for a in antigas] == ["vide"]
    assert _redacao_viva(depois, path).annotations[:-1] == antigas


@pytest.mark.parametrize("fluxo", ["orfa", "nota", "centrada", "continuacao"])
@pytest.mark.parametrize("com_legada", [False, True])
def test_m6_fluxo_preserva_legado(monkeypatch, fluxo, com_legada):
    notas = "(Regulamento)" + (" (Redação dada pela Lei no 1, de 2099)" if com_legada else "")
    if fluxo == "orfa":
        corpo = f"</font><font>Art. 1</font><font>observar as normas. {notas}</font><p>Art. 2 outro.</p>"
    else:
        texto = f"continuação {notas}" if fluxo == "continuacao" else notas
        atributo = ' align="center"' if fluxo == "centrada" else ""
        corpo = f"<p>Art. 1 observar as normas.</p><p{atributo}>{texto}</p><p>Art. 2 outro.</p>"
    antes, depois = _oraculo_legado(monkeypatch, corpo), _sint(corpo)
    _i1(antes, depois)
    assert any(a.kind == "regulamento" for a in _redacao_viva(depois, "art1").annotations)


@pytest.mark.parametrize("continuacao", [False, True])
@pytest.mark.parametrize("com_legada", [False, True])
@pytest.mark.parametrize("ano", ["20", "2020"])
def test_i1_issue_integral_de_cauda_sem_riscado(
    monkeypatch, parser_main, continuacao, com_legada, ano,
):
    nota = "(Redação dada pela Lei no 1, de 2099) " if com_legada else ""
    texto = f"observar as normas. {nota}(Incluído Lei no 2, de {ano}"
    corpo = f"<p>Art. 1 {texto}</p>"
    if continuacao:
        corpo = f"<p>Art. 1 início.</p><p>{texto}</p>"
    antes = _sint_main(monkeypatch, parser_main, corpo)
    depois = _sint(corpo)
    _i1(antes, depois)
    assert bool([i for i in antes.issues if i.code == "NOTA_EDITORIAL_TRUNCADA"]) == (ano == "20")


@pytest.mark.parametrize("nota", [
    "(Regulamento)", "(Redação dada pela Lei no 1, de 2099)",
    "(Regulamento) (Redação dada pela Lei no 1, de 2099)",
])
def test_i1_issue_integral_de_cauda_em_fonte_orfa(monkeypatch, parser_main, nota):
    corpo = (
        f"</font><font>Art. 1</font><font>observar as normas. {nota} "
        "(Incluído Lei no 2, de 20</font><p>Art. 2 outro.</p>"
    )
    antes = _sint_main(monkeypatch, parser_main, corpo)
    depois = _sint(corpo)
    assert any(i.code == "NOTA_EDITORIAL_TRUNCADA" for i in antes.issues)
    _i1(antes, depois)


@pytest.mark.parametrize("nota", ["(Regulamento)", "(Incluído Lei no 2, de 2001)"])
@pytest.mark.parametrize("rotulo", ["I -", "Parágrafo único."])
def test_fonte_orfa_aditivo_nao_antecipa_fronteira(monkeypatch, parser_main, nota, rotulo):
    corpo = (
        f"</font><font>Art. 1</font><font>observar as normas. {nota} "
        f"{rotulo} pagar a taxa.</font><p>Art. 2 outro.</p>"
    )
    antes = _sint_main(monkeypatch, parser_main, corpo)
    depois = _sint(corpo)
    _i1(antes, depois)
    assert _vigente(depois, "art1") == _vigente(antes, "art1").replace(f"{nota} ", "")
    assert "pagar a taxa." in _vigente(depois, "art1")
