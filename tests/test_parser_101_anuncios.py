"""#101: fórmulas de anúncio de transcrição sem aspas marcam `TEXTO_DE_ATO_ALTERADO`.

HTML sintético inline (nenhuma captura real; nada em FIXTURES.json). Só restringe.
"""
import itertools

import pytest

from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.parsers.planalto_restricoes import _ANUNCIO, RestricoesPlanalto, _Maquina

_BASE = "https://www.planalto.gov.br/ccivil_03/leis/"

ANTIGAS = [
    "passa a vigorar com a seguinte redação:",
    "passam a vigorar com as seguintes alterações:",
    "passa a vigorar acrescido do seguinte dispositivo:",
    "passa a vigorar na forma abaixo:",
    "passa a vigorar nos seguintes termos:",
    "tem a seguinte redação:",
    "tem a redação seguinte:",
    "fica acrescido o seguinte dispositivo:",
    "ficam acrescidos os seguintes dispositivos:",
    "recebe a seguinte redação:",
    "é acrescido dos seguintes parágrafos:",
]
NOVAS = [
    "fica assim redigido:",
    "passa a ter as seguintes modificações:",
    "tem nova redação, nos seguintes termos:",
    "passa a vigorar assim redigido:",
    "passa a vigorar na seguinte forma:",
]
NOVAS_VARIANTES = [
    "ficam assim redigidos:",
    "fica assim redigida:",
    "passam a ter as seguintes modificações:",
    "passa a ter a seguinte modificação:",
    "têm nova redação, nos seguintes termos:",
    "passam a vigorar assim redigidos:",
    "passam a vigorar na seguinte forma:",
    "Fica Assim Redigido  :",
    "tem nova redação nos seguintes termos:",
    "têm nova redação nos seguintes termos:",
    "ficam assim redigidos os arts. 2º e 3º da Lei nº 8:",
    "Ficam assim redigidos os arts. 2º e 3º da Lei nº 8.112:",
    "fica assim redigido o § 1º do art. 4º do Decreto nº 9.000, e o inciso II:",
    "passam a vigorar assim redigidos os arts. 2º e 3º da Lei nº 8.112:",
    "tem nova redação nos seguintes termos o art. 2º da Lei nº 8.112:",
    "fica assim redigido o item 3 do Anexo I da Lei nº 8:",
]
# Parecidas, mas que não anunciam transcrição de texto de outro ato.
CONTROLES = [
    "O prazo fica assim definido no regulamento.",
    "A redação passa a ter efeito imediato.",
    "O prazo fica assim definido: dez dias.",
    "O art. 2º da Lei nº 8 fica assim redigido",
    "O art. 2º da Lei nº 8 passa a ter as seguintes modificações",
    "O art. 2º da Lei nº 8 tem nova redação, nos seguintes termos",
    "O art. 2º da Lei nº 8 passa a vigorar assim redigido",
    "O art. 2º da Lei nº 8 passa a vigorar na seguinte forma",
    "A multa passa a ter as seguintes modificações de valor, conforme tabela.",
    "A conta fica assim redigida pelo contador, sem alteração de ato.",
    "Ficam assim redigidos os arts. 2º e 3º da Lei nº 8; o prazo corre: dez dias.",
    "Ficam assim redigidos os arts. 2º e 3º da Lei nº 8. Ver nota:",
    "Para a expressão “fica assim redigido”, adota-se a seguinte abreviatura: FAR.",
    "Ficam assim redigidos todos os prazos da Lei nº 8: dez dias.",
]


def _parse(*ps):
    corpo = "".join(f"<p>{p}</p>\n" for p in ps)
    html = ('<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            f"<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>\n{corpo}</body></html>")
    return parse_planalto(html.encode("utf-8"), base_url=_BASE)


def _marcas(formula):
    d = _parse(f"Art. 1º O art. 2º da Lei nº 8 {formula}", "Art. 2º A licença será anual.")
    assert [p.path for p in d.provisions] == ["art1", "art2"]
    return {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


@pytest.mark.parametrize("formula", ANTIGAS + NOVAS + NOVAS_VARIANTES)
def test_as_16_formulas_e_variantes_marcam_so_o_artigo_transcrito(formula):
    assert _marcas(formula) == {"art2"}


@pytest.mark.parametrize("formula", NOVAS)
def test_transcricao_na_mesma_linha_marca_o_hospedeiro(formula):
    d = _parse(f"Art. 1º O art. 2º da Lei nº 8 {formula} A licença será anual.")
    assert {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"} == {"art1"}


@pytest.mark.parametrize("frase", CONTROLES)
def test_frases_parecidas_que_nao_anunciam_transcricao_nao_marcam(frase):
    d = _parse(f"Art. 1º {frase}", "Art. 2º A licença será anual.")
    assert not [i for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"]


@pytest.mark.parametrize("formula", ["fica assim redigido:", "tem a seguinte redação:"])
def test_texto_proprio_com_formula_e_incisos_marca_ate_a_vigencia_limite_conhecido(formula):
    """Limite conhecido: o parser não distingue texto próprio de transcrição; fórmulas antigas e novas se comportam igual."""
    d = _parse(f"Art. 1º O compromisso de posse {formula}", "I – cumprir a Constituição.",
               "Art. 2º Esta Lei entra em vigor na data de sua publicação.", "Art. 3º Revogam-se as disposições em contrário.")
    assert {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"} == {"art1.inc1", "art2", "art3"}


def test_anuncio_novo_antes_de_blockquote_nao_apaga_a_marca_do_anuncio_antigo():
    d = _parse("Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
               "<blockquote><p>O art. 2º passa a vigorar com a seguinte redação:</p></blockquote>",
               "Art. 2º A licença será anual.")
    assert "art2" in {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


_ANINHADOS = {
    "novo_em_novo": ("A Lei nº 8 passa a ter as seguintes modificações:", "O art. 2º da Lei nº 8 fica assim redigido:"),
    "antigo_em_novo": ("A Lei nº 8 passa a ter as seguintes modificações:",
                       "O art. 2º da Lei nº 8 passa a vigorar com a seguinte redação:"),
    "novo_em_antigo": ("A Lei nº 8 passa a vigorar com as seguintes alterações:", "O art. 2º da Lei nº 8 fica assim redigido:"),
    "antigo_em_antigo": ("A Lei nº 8 passa a vigorar com as seguintes alterações:",
                         "O art. 2º da Lei nº 8 passa a vigorar com a seguinte redação:"),
}


def _html_aninhado(externo, interno, com_p_externo):
    bloco = f"<blockquote><p>{interno}</p></blockquote>"
    return [f"Art. 1º {externo}", f"<p>{bloco}</p>" if com_p_externo else bloco, "Art. 2º A licença será anual."]


def _parse_cru(*blocos):
    """Como `_parse`, mas os blocos já vêm com as suas tags (sem o `<p>` que `_parse` põe em volta)."""
    corpo = "".join(b if b.startswith("<") else f"<p>{b}</p>" for b in blocos)
    html = ('<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            f"<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>\n{corpo}</body></html>")
    return html


_VARIANTES_R6 = {
    "dois_anuncios_no_mesmo_paragrafo": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações: “O art. 2º fica assim redigido:”",
        "Art. 2º A licença será anual."],
    "terceiro_anuncio_depois_do_recuo": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote><p>O art. 2º da Lei nº 8 fica assim redigido:</p></blockquote>",
        "O art. 5º fica assim redigido: “Texto.”", "Art. 2º A licença será anual."],
    "anuncio_no_texto_direto_do_blockquote": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote>O art. 2º fica assim redigido:<p>Alterações:</p></blockquote>",
        "Art. 2º A licença será anual."],
    "recuo_aninhado_sem_p_proprio": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote><p>Alterações:</p><blockquote>O art. 2º fica assim redigido:</blockquote></blockquote>",
        "Art. 2º A licença será anual."],
    "dois_pontos_no_paragrafo_seguinte": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote><p>O art. 2º fica assim redigido</p><p>:</p></blockquote>",
        "Art. 2º A licença será anual."],
    "aspas_simples_externas_em_tres_paragrafos": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "‘O art. 2º fica assim redigido:", "“Texto.”", "’", "Art. 2º A licença será anual."],
    "recuo_inteiro_sem_p": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote>O art. 2º fica assim redigido:</blockquote>", "“Texto.”", "Art. 2º A licença será anual."],
    "anuncio_no_texto_direto_com_artigo_dentro": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote>O art. 2º fica assim redigido:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "anuncio_no_texto_direto_sem_anuncio_anterior": [
        "<blockquote>O art. 2º fica assim redigido:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "tag_inline_no_meio_da_formula": [
        "<blockquote>O art. 2º fica assim <b>redigido</b>:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "tags_font_dividindo_a_formula": [
        "<blockquote><font>O art. 2º fica assim </font><font>redigido</font>:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "div_com_texto_inicial_e_p": [
        "<blockquote><div>O art. 2º fica assim redigido:<p>Art. 2º A licença será anual.</p></div></blockquote>"],
    "div_sem_p_com_blockquote_interno": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote><div><blockquote>O art. 2º fica assim redigido:</blockquote></div></blockquote>",
        "Art. 2º A licença será anual."],
    "rubrica_solta_nao_encerra_o_anuncio": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:", "<blockquote>Da licença</blockquote>",
        "Art. 2º A licença será anual."],
    "br_separa_as_palavras_da_formula": [
        "<blockquote>O art. 2º fica assim<br>redigido:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "br_fechado_com_espaco_na_formula": [
        "<blockquote>O art. 2º fica assim <br/>redigido:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "comentario_no_meio_da_formula": [
        "<blockquote>O art. 2º fica assim <!-- nota -->redigido:<p>Art. 2º A licença será anual.</p></blockquote>"],
    "remissao_curta_solta_nao_encerra_o_anuncio": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:", "<blockquote>Art. 2º da Lei nº 8</blockquote>",
        "Art. 2º A licença será anual."],
    "rubrica_longa_solta_nao_encerra_o_anuncio": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:",
        "<blockquote>Da licença para funcionamento, renovação anual e demais condições aplicáveis aos estabelecimentos "
        "regulados por esta Lei</blockquote>", "Art. 2º A licença será anual."],
    "br_dentro_do_paragrafo": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim<br>redigido:", "Art. 2º A licença será anual."],
    "comentario_dentro_do_paragrafo": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim <!-- nota -->redigido:", "Art. 2º A licença será anual."],
    "rubrica_centralizada_em_paragrafo_do_recuo": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:", '<blockquote><p align="center">Da licença</p></blockquote>',
        "Art. 2º A licença será anual."],
    "recuos_irmaos_o_segundo_so_com_texto_solto": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:", "<blockquote><p>Art. 5º Texto citado.</p></blockquote>",
        "<blockquote>Da licença</blockquote>", "Art. 2º A licença será anual."],
    "remissao_art_e_seguintes_nao_encerra": [
        "Art. 1º A Lei nº 8 passa a vigorar com a seguinte redação:", "<blockquote><p>Art. 5º e seguintes</p></blockquote>",
        "Art. 2º A licença será anual."],
    "numero_de_pagina_nao_e_alinea": [
        "Art. 1º A Lei nº 8 passa a vigorar com a seguinte redação:", "<blockquote><p>p. 12</p></blockquote>",
        "Art. 2º A licença será anual."],
    "remissao_em_paragrafo_centralizado": [
        "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:", '<blockquote><p align="center">§ 1º do art. 2º</p></blockquote>',
        "Art. 2º A licença será anual."],
    "recuos_irmaos_sob_recuo_externo": [
        "Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
        "<blockquote><blockquote><p>Art. 5º Texto citado.</p></blockquote><blockquote>Da licença</blockquote></blockquote>",
        "Art. 2º A licença será anual."],
    "br_em_fontes_orfas_mescladas": [
        "<font>Art. 1º</font>", "<font>O art. 2º fica assim<br>redigido:</font>", "Art. 2º A licença será anual."],
}


def _casos_aninhados():
    for nome in _ANINHADOS:
        for com_p in (True, False):
            externo, interno = _ANINHADOS[nome]
            yield pytest.param(_html_aninhado(externo, interno, com_p), id=f"{nome}-{'p_externo' if com_p else 'sem_p_externo'}")
    for nome, blocos in _VARIANTES_R6.items():
        yield pytest.param(blocos, id=nome)


@pytest.mark.parametrize("blocos", list(_casos_aninhados()))
def test_aninhados_marcam_o_artigo_transcrito_em_todas_as_variantes(blocos):
    d = parse_planalto(_parse_cru(*blocos).encode("utf-8"), base_url=_BASE)
    assert "art2" in {p.path for p in d.provisions}
    assert "art2" in {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


@pytest.mark.parametrize("blocos", list(_casos_aninhados()))
def test_anuncios_aninhados_nao_confirmam_o_artigo_pela_fachada(tmp_path, monkeypatch, blocos):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.service import Verifica
    from tests.test_0094_parser import T0, URL

    monkeypatch.setenv("FV_OFFLINE", "1")
    cit = "Lei 999/2000"
    html = _parse_cru(*blocos).encode("utf-8")
    d = parse_planalto(html, base_url=URL)
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "lei", "999", 2000), document=d, body=html,
                         url=URL, label=cit, fetched_at=T0, content_type="text/html; charset=utf-8")
        r = svc.verificar_citacao(f"art. 2 da {cit}", trecho="A licença será anual.")
    assert "verified" not in (r["identity"]["status"], r["text"]["status"], r["temporal"]["status"]), r


_A1A2, _A2 = {"art1", "art2"}, {"art2"}
_DOCUMENTOS = {
    "novo_em_novo-p_externo": _A1A2, "novo_em_novo-sem_p_externo": _A1A2,
    "antigo_em_novo-p_externo": _A2, "antigo_em_novo-sem_p_externo": _A2,
    "novo_em_antigo-p_externo": _A2, "novo_em_antigo-sem_p_externo": _A2,
    "antigo_em_antigo-p_externo": _A2, "antigo_em_antigo-sem_p_externo": _A2,
    "dois_anuncios_no_mesmo_paragrafo": _A1A2, "terceiro_anuncio_depois_do_recuo": _A1A2,
    "anuncio_no_texto_direto_do_blockquote": _A2, "recuo_aninhado_sem_p_proprio": _A2,
    "dois_pontos_no_paragrafo_seguinte": _A2, "aspas_simples_externas_em_tres_paragrafos": _A2,
    "recuo_inteiro_sem_p": _A2, "anuncio_no_texto_direto_com_artigo_dentro": _A2,
    "anuncio_no_texto_direto_sem_anuncio_anterior": _A2,
    "tag_inline_no_meio_da_formula": _A2, "tags_font_dividindo_a_formula": _A2, "div_com_texto_inicial_e_p": _A2,
    "div_sem_p_com_blockquote_interno": _A2, "rubrica_solta_nao_encerra_o_anuncio": _A2,
    "br_separa_as_palavras_da_formula": _A2, "br_fechado_com_espaco_na_formula": _A2,
    "comentario_no_meio_da_formula": _A2, "remissao_curta_solta_nao_encerra_o_anuncio": _A2,
    "rubrica_longa_solta_nao_encerra_o_anuncio": _A2,
    "br_dentro_do_paragrafo": _A2, "comentario_dentro_do_paragrafo": _A2,
    "rubrica_centralizada_em_paragrafo_do_recuo": _A2, "recuos_irmaos_o_segundo_so_com_texto_solto": {"art2", "art5"},
    "remissao_em_paragrafo_centralizado": {"art1.par1", "art2"},
    "numero_de_pagina_nao_e_alinea": _A2,
    "remissao_art_e_seguintes_nao_encerra": _A2, "recuos_irmaos_sob_recuo_externo": {"art2", "art5"},
    "br_em_fontes_orfas_mescladas": _A2,
}


@pytest.mark.parametrize("texto,esperado", [
    ("Art. 2º A licença será anual.", True), ("“Art. 5º Texto citado.", True), ("§ 1º O prazo é de dez dias.", True),
    ("Parágrafo único. O prazo é de dez dias.", True), ("I – cumprir a Constituição;", True), ("a) o prazo;", True),
    ("§ 1º do art. 2º", False), ("Art. 2º da Lei nº 8", False), ("Art. 2º", False), ("§ 1º desta Lei", False),
    ("Da licença", False), ("Art. 2º e 3º", False),
    ("“Art. 15. ............................", True), ("IX – (VETADO);", True),
    ("Art. 5º Para obter a licença, o interessado apresentará requerimento.", True),
    ("Art. 5º Ao candidato aprovado cabe a posse.", True), ("§ 1º No caso de recusa, cabe recurso.", True),
    ("p. 12", False), ("x. texto", False), ("Art. 5º 12", False), ("Art. 2º e 3º", False), ("Art. 2º, 3º", False),
    ("Art. 5º e seguintes", False), ("§ 1º e 2º", False), ("Art. 5º do Decreto nº 9", False),
    ("III - ;", False), ("a) ", False), ("I – ", False), ("Art. 15. ...... texto depois", True),
])
def test_inicio_de_dispositivo_exige_texto_normativo_depois_do_rotulo(texto, esperado):
    from freoa_verifica.parsers.planalto_restricoes import _inicio_de_dispositivo

    assert _inicio_de_dispositivo(texto) is esperado


def test_recuo_com_dispositivos_elididos_ainda_encerra_a_transcricao():
    """Captura real (Lei 14.195): recuo só com `Art. 15. ......` e `III - ;` é transcrição e o artigo seguinte é próprio."""
    d = _parse("Art. 1º A Lei nº 8 passa a vigorar com a seguinte redação:",
               "<blockquote><p>“Art. 15. ..........</p><p>III - ;</p><p>.......... ” (NR)</p></blockquote>",
               "Art. 2º Esta Lei entra em vigor na data de sua publicação.")
    assert "art2" not in {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


def test_caput_normativo_com_palavra_qualquer_depois_do_rotulo_encerra_a_transcricao():
    d = _parse("Art. 1º A Lei nº 8 passa a vigorar com a seguinte redação:",
               "<blockquote><p>Art. 5º Para obter a licença, o interessado apresentará requerimento.</p></blockquote>",
               "Art. 2º Esta Lei entra em vigor na data de sua publicação.")
    assert "art2" not in {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


def test_conteudo_de_comentario_nao_e_lido_como_formula():
    d = _parse("Art. 1º Texto <!-- O art. 2º fica assim redigido: -->próprio.", "Art. 2º A licença será anual.")
    assert not [i for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"]


def test_travessia_le_cada_texto_uma_vez_e_junta_o_texto_em_linha():
    from lxml import html as lhtml

    from freoa_verifica.parsers.html_devices import _textos_soltos_de_recuo

    raiz = lhtml.fromstring(
        "<body><p>Antes</p><blockquote>A <b>fórmula</b> <i>inteira</i>:<div>Texto do div<blockquote>Interno</blockquote>"
        "<p>Bloco</p>Cauda</div></blockquote><p>Depois</p></body>")
    blocos = raiz.xpath("//p")
    resultado, _ = _textos_soltos_de_recuo(raiz, blocos)
    por_bloco = {blocos.index(b): [(t, d) for _, t, d in resultado.get(id(b), [])] for b in blocos}
    assert por_bloco[0] == []
    assert por_bloco[1] == [("A fórmula inteira:", 1), ("Texto do div", 1), ("Interno", 2)]
    assert por_bloco[2] == [("Cauda", 1)]


def test_travessia_trata_br_como_espaco_e_nao_perde_cauda_de_comentario():
    from lxml import html as lhtml

    from freoa_verifica.parsers.html_devices import _textos_soltos_de_recuo

    raiz = lhtml.fromstring("<body><blockquote>fica assim<br>redigido <!-- nota -->e mais<b>x</b>:</blockquote><p>B</p></body>")
    blocos = raiz.xpath("//p")
    resultado, _ = _textos_soltos_de_recuo(raiz, blocos)
    assert [t for _, t, _ in resultado[id(blocos[0])]] == ["fica assim redigido e maisx:"]


def test_saida_de_recuo_so_com_texto_solto_nao_comprova_o_fim_da_transcricao():
    """Texto solto abre/reforça o anúncio; a saída de um recuo sem bloco `<p>` lido nunca o encerra (sem limite de tamanho)."""
    from freoa_verifica.parsers.planalto_restricoes import RestricoesPlanalto

    for solto in ("Da licença", "Art. 2º da Lei nº 8", "Da licença para funcionamento, renovação anual e demais condições "
                                                      "aplicáveis aos estabelecimentos regulados por esta Lei"):
        maquina = RestricoesPlanalto()
        maquina.ler(_El(False), "Art. 1º O art. 2º da Lei nº 8 fica assim redigido:")
        bq = type("B", (), {"tag": "blockquote", "iterancestors": lambda self: iter(())})()
        maquina.ler_recuo(bq, solto)
        assert maquina.ler(_El(False), "Art. 2º A licença será anual.") == ("TEXTO_DE_ATO_ALTERADO",), solto


@pytest.mark.parametrize("nome", list(_DOCUMENTOS))
def test_marcas_exatas_por_documento(nome):
    if nome in _VARIANTES_R6:
        blocos = _VARIANTES_R6[nome]
    else:
        base, _, variante = nome.partition("-")
        blocos = _html_aninhado(*_ANINHADOS[base], variante == "p_externo")
    d = parse_planalto(_parse_cru(*blocos).encode("utf-8"), base_url=_BASE)
    assert {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"} == _DOCUMENTOS[nome]


def test_anuncio_ativo_seguido_de_outro_anuncio_marca_mesmo_sem_dois_pontos():
    """Regra larga (rodada 7): com anúncio externo ativo, outra fórmula, com ou sem dois-pontos, torna a suspeita pegajosa.

    Antes o controle "sem dois-pontos não liga" valia; deixou de valer porque o dois-pontos pode vir em outro parágrafo
    ou outro nível de recuo, e marcar em excesso é aceito.
    """
    d = _parse("Art. 1º A Lei nº 8 passa a ter as seguintes modificações:",
               "<blockquote><p>O art. 2º da Lei nº 8 fica assim redigido</p></blockquote>",
               "Art. 2º A licença será anual.")
    assert "art2" in {i.path for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"}


def test_anuncio_sem_anuncio_externo_ativo_nao_liga_a_regra_larga():
    d = _parse("Art. 1º A licença será anual.", "Art. 2º O art. 5º da Lei nº 8 fica assim redigido",
               "Art. 3º A licença será mensal.")
    assert not [i for i in d.issues if i.code == "TEXTO_DE_ATO_ALTERADO"]


class _El:
    """Elemento mínimo para a máquina: só `iterancestors`."""

    def __init__(self, bq):
        self._anc = [type("A", (), {"tag": "blockquote"})()] if bq else []

    def iterancestors(self):
        return iter(self._anc)


_ALFABETO = (
    [(f, False) for f in NOVAS]
    + [("O art. 2º passa a vigorar com a seguinte redação:", False), ("Ficam acrescidos os seguintes artigos:", False)]
    + [("O art. 2º passa a vigorar com a seguinte redação:", True), ("Texto neutro dentro do recuo.", True),
       ("O art. 2º fica assim redigido:", True)]
    + [("“Art. 5º Texto citado.", False), ("Texto citado fechado. ” (NR)", False), ("(NR)", False)]
    + [("Art. 2º A licença será anual.", False), ("I – inciso.", False), ("§ 1º Parágrafo.", False),
       ("Texto neutro.", False)]
)

_M = ("TEXTO_DE_ATO_ALTERADO",)
# (sequência, marcas FIXAS da máquina com o padrão original, marcas FIXAS de RestricoesPlanalto). Expectativas literais:
# a mutação que remove a marca dos dois lados não passa por aqui, ao contrário da comparação entre instâncias.
_FIXAS = {
    "novo_em_novo": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False), ("O art. 2º da Lei nº 8 fica assim redigido:", True),
         ("Art. 2º Texto.", False)],
        [(), (), ()], [(), _M, _M]),
    "antigo_em_novo": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False),
         ("O art. 2º passa a vigorar com a seguinte redação:", True), ("Art. 2º Texto.", False)],
        [(), (), _M], [(), _M, _M]),
    "citacao_simples": (
        [("Art. 1º A Lei passa a vigorar com a seguinte redação:", False), ("Art. 2º Texto citado.", True),
         ("Art. 3º Texto próprio.", False)],
        [(), _M, ()], [(), _M, ()]),
    "novo_em_novo_sem_dois_pontos": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False), ("O art. 2º fica assim redigido", True),
         ("Art. 2º Texto.", False)],
        [(), (), ()], [(), _M, _M]),
    "dois_pontos_em_outro_paragrafo": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False), ("O art. 2º fica assim redigido", True),
         (":", True), ("Art. 2º Texto.", False)],
        [(), (), (), ()], [(), _M, _M, _M]),
    "aspas_simples_e_duplas": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False), ("‘O art. 2º fica assim redigido:", False),
         ("“Texto.”", False), ("’", False), ("Art. 2º Texto.", False)],
        [(), (), (), (), ()], [(), _M, _M, _M, _M]),
    "dois_anuncios_no_mesmo_paragrafo": (
        [("Art. 1º A Lei passa a ter as seguintes modificações: “O art. 2º fica assim redigido:”", False),
         ("Art. 2º Texto.", False)],
        [(), ()], [_M, _M]),
    "terceiro_anuncio_nao_limpa": (
        [("Art. 1º A Lei passa a ter as seguintes modificações:", False),
         ("O art. 2º da Lei nº 8 fica assim redigido:", True), ("O art. 5º fica assim redigido: “Texto.”", False),
         ("Art. 2º Texto.", False), ("Art. 3º Outro.", False)],
        [(), (), (), (), ()], [(), _M, _M, _M, _M]),
    "texto_proprio_com_incisos": (
        [("Art. 1º Texto.", False), ("Art. 2º A Lei fica assim redigido:", False), ("I – inciso.", False),
         ("Art. 3º T.", False)],
        [(), (), (), ()], [(), (), _M, _M]),
}


@pytest.mark.parametrize("nome", list(_FIXAS))
def test_marcas_fixas_da_base_e_da_uniao(nome):
    seq, esperado_base, esperado_uniao = _FIXAS[nome]
    for maquina, esperado in ((_Maquina(padrao=_ANUNCIO), esperado_base), (RestricoesPlanalto(), esperado_uniao)):
        assert [maquina.ler(_El(bq), texto) for texto, bq in seq] == esperado


def test_propriedade_a_ampliacao_so_acrescenta_marcas_em_ate_4_paragrafos():
    """Para toda sequência, marcas da máquina completa ⊇ marcas só com o padrão original (comportamento de 1597186)."""
    for n in range(1, 5):
        for seq in itertools.product(_ALFABETO, repeat=n):
            base, completa = _Maquina(padrao=_ANUNCIO), RestricoesPlanalto()
            for texto, bq in seq:
                el = _El(bq)
                assert set(base.ler(el, texto)) <= set(completa.ler(el, texto)), seq


def test_tabela_anexo_em_recuo_nao_marca_regulamento_anexo_pela_ampliada():
    """O texto solto lido pela máquina ampliada não aciona o cabeçalho de anexo do #102 (a célula de tabela é ignorada)."""
    html = _parse_cru("Art. 1º A licença será anual.",
                      "<blockquote><table><tr><td>ANEXO</td></tr></table></blockquote>",
                      "Art. 2º O prazo será de dez dias.")
    d = parse_planalto(html.encode("utf-8"), base_url=_BASE)
    assert not [i for i in d.issues if i.code == "REGULAMENTO_ANEXO"]
