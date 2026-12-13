"""#128: HTML sintético inline; comentários não são texto nem prova normativa.

Gerador: funções deste módulo. Propósito: regressões da matriz t128b, sem rede.
As funções antigas abaixo são referências independentes para paridade e mutações.
"""
import hashlib
import re
from dataclasses import asdict

import pytest
from lxml import etree, html

from freoa_verifica import derivados
from freoa_verifica.identity import WorkKey
from freoa_verifica.parsers import html_devices as hd
from freoa_verifica.parsers.bcb_json import parse_bcb_json
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from tests.fixture_util import FIXTURES_DIR, load_fixture, load_meta

URL = "https://www.planalto.gov.br/ccivil_03/leis/l999.htm"
KEY = WorkKey("federal", "lei", "999", 2000)
PREFIX = "comentario_html: "
FRASE = "O prazo é de dez dias."
A1 = "Art. 1º " + FRASE
A2 = "Art. 2º A multa é de cem reais."
A3 = "Art. 3º Esta Lei entra em vigor."
NOTA = "(Revogado pela Lei nº 8, de 1990)"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")


@pytest.fixture(params=[False, True], ids=["pi", "pi_como_comentario"])
def representacao_pi(request, monkeypatch):
    """Simula a representação HTML5 de <?...> como bogus comment da libxml2 nova."""
    if request.param:
        original = hd.lhtml.fromstring

        def fromstring(*args, **kwargs):
            root = original(*args, **kwargs)
            for node in list(root.iter(etree.ProcessingInstruction)):
                comment = etree.Comment("?" + node.target + " " + (node.text or ""))
                comment.tail = node.tail
                node.getparent().replace(node, comment)
            return root

        monkeypatch.setattr(hd.lhtml, "fromstring", fromstring)


def _html(*ps):
    return ('<html><head><meta charset="utf-8"></head><body>'
            '<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>'
            + "".join(f"<p>{p}</p>" for p in ps) + "</body></html>").encode()


def _parse(*ps):
    return parse_planalto(_html(*ps), base_url=URL)


def _texts(doc):
    return {p.path: [r.text for r in p.redactions] for p in doc.provisions}


def _marks(doc):
    return [i for i in doc.issues if i.detail.startswith(PREFIX)]


def _marked(doc, path):
    assert any(i.path == path and i.code == "UNCERTAIN_CONTINUATION"
               and i.blocking_scope == "provision" for i in _marks(doc)), doc.issues


def _without_marks(doc):
    value = asdict(doc)
    value["issues"] = [i for i in value["issues"] if not i["detail"].startswith(PREFIX)]
    return value


def _index(svc, body):
    svc.indexar_obra(source_id="planalto", work_key=KEY,
                     document=parse_planalto(body, base_url=URL), body=body, url=URL,
                     label="Lei 999/2000", fetched_at="2026-01-01T00:00:00+00:00",
                     content_type="text/html; charset=utf-8")


def _verify(tmp_path, ps, trecho=FRASE, cit="art. 1º"):
    with Verifica(home=tmp_path) as svc:
        _index(svc, _html(*ps))
        return svc.verificar_citacao(f"{cit} da Lei 999/2000", trecho=trecho)


def _status(v, status, reason=None):
    assert v["text"]["status"] == status, v
    if reason:
        assert v["text"]["reason_code"] == reason, v


@pytest.mark.parametrize("source,expected", [
    ("Texto <!--StartFragment-->do artigo.", "Texto do artigo."),
    ("Tex<!--c-->to", "Texto"),
    ('O prazo é <?xml:namespace prefix = o ns = "urn:schemas-microsoft-com:office:office" />de dez dias.', FRASE),
    ("O prazo é <?php x ?>de dez dias.", FRASE),
    ("O prazo é de sessenta dias. <!-- O prazo é de trinta dias. -->", "O prazo é de sessenta dias."),
    ("O prazo é de dez dias.<!--[if gte mso 9]><xml>x</xml><![endif]-->", FRASE),
])
def test_leitura_1_6_10_11_15c(source, expected):
    assert _texts(_parse("Art. 1º " + source))["art1"] == [expected]


@pytest.mark.parametrize("comment", ["<!--CAPÍTULO I-->", "<!--StartFragment-->"])
def test_leitura_2_3_4_nao_cria_titulo_nem_orfa(comment):
    doc = _parse(A1, comment, NOTA, A2)
    assert _without_marks(doc) == asdict(_parse(A1, NOTA, A2))
    assert doc.provisions[-1].headings == []


@pytest.mark.parametrize("comment", ["<!--StartFragment-->", "<!--nota-->"])
def test_leitura_5_26_artigo_depois_do_comentario(comment):
    assert _texts(_parse(A1, comment + A2, A3))["art2"] == ["A multa é de cem reais."]


def test_leitura_7_nota_partida():
    d = _parse(A1 + " (Revogado <!--StartFragment-->pela Lei nº 8, de 1990)")
    assert any(a.kind == "revogado" for r in d.provisions[0].redactions for a in r.annotations)


def test_leitura_8_artigo_inventado():
    assert "art2" not in _texts(_parse(A1, "<!--" + A2 + "-->", A3))


def test_leitura_9_continuacao_inventada():
    d = _parse(A1.rstrip("."), "<!--ou de vinte dias, a critério da autoridade.-->")
    assert _texts(d)["art1"] == [FRASE.rstrip(".")]


@pytest.mark.parametrize("novo", [False, True])
def test_leitura_12_riscado(novo):
    d = _parse("<strike>Art. 1º Texto antigo.</strike><!--x-->",
               *( ["Art. 1º Texto novo."] if novo else []))
    assert "MIXED_STRIKE" not in {i.code for i in d.issues}
    assert _texts(d)["art1"] == (["Texto antigo.", "Texto novo."] if novo else ["Texto antigo."])
    assert d.provisions[0].redactions[0].struck


def _fonts(comment, sister=False):
    a = "" if sister else comment
    b = comment if sister else ""
    return _html(A1).replace(b"</body>",
        (f"<font>Art. 2º{a}</font><font> A multa é {b}de cem reais.</font></body>").encode())


@pytest.mark.parametrize("sister", [False, True])
def test_leitura_13_fontes(sister):
    d = parse_planalto(_fonts("<!--oculto-->", sister), base_url=URL)
    assert _texts(d)["art2"] == ["A multa é de cem reais."]
    inert = parse_planalto(_fonts("<!--StartFragment-->", sister), base_url=URL)
    assert asdict(inert) == asdict(parse_planalto(_fonts("", sister), base_url=URL))


@pytest.mark.parametrize("node", [etree.Comment("oculto"), etree.ProcessingInstruction("php", "x")])
def test_leitura_14_quebras_e_cauda(node):
    el = html.fromstring("<p>Art. 1o<br>texto </p>")
    node.tail = " fim"
    el.append(node)
    assert hd.paragraph_plain_text_preserve_breaks(el) == "Art. 1o\ntexto fim"


def test_leitura_15ab_inciso():
    d = _parse(A1, "<![if !supportEmptyParas]>&nbsp;<![endif]>",
               "<!--[if !supportLists]-->I - <!--[endif]-->a taxa;")
    assert _texts(d)["art1.inc1"] == ["a taxa;"]
    assert not _marks(d)


@pytest.mark.parametrize("comment", ["<!-->", "<!--->", "<!-- a --!>"])
def test_leitura_16_comentarios_curtos(comment):
    ps = (f"Art. 1º O prazo é de dez dias, {comment} salvo prorrogação por igual período.<!-- x -->",)
    assert _texts(_parse(*ps))["art1"] == ["O prazo é de dez dias, salvo prorrogação por igual período."]


def test_leitura_17_entidade_preservada():
    el = etree.Element("p")
    el.text = "antes "
    entity = etree.Entity("nome")
    entity.tail = " depois"
    el.append(entity)
    assert hd.walk_text_parts(el) == [(False, "antes "), (False, "&nome;"), (False, " depois")]


def test_leitura_18_bcb():
    d = parse_bcb_json({"Titulo": "Resolução CMN 1", "Tipo": "Resolução CMN", "Numero": 1,
                        "Data": "2000-01-01", "Texto": _html(A1 + "<!--oculto-->").decode()})
    assert _texts(d)["art1"] == [FRASE]


def test_leitura_27_citacao():
    d = _parse('Art. 1º O art. 5º da Lei nº 8 passa a vigorar com a seguinte redação:',
               '</p><blockquote><p>"Art. 5º Texto <!--oculto-->citado."</p></blockquote><p>')
    assert d.amendments
    assert "oculto" not in str(asdict(d)["amendments"])


@pytest.mark.parametrize("ps,trecho,cit,expected,reason", [
    (("Art. 1º Texto <!--StartFragment-->do artigo.",), "Texto do artigo.", "art. 1º", "verified", "TEXTO_OK"),
    ((A1, "<!--CAPÍTULO I-->", NOTA, A2), FRASE, "art. 1º", "unknown", None),
    ((A1, "<!--StartFragment-->", NOTA, A2), FRASE, "art. 1º", "unknown", "DISPOSITIVO_REVOGADO"),
    ((A1, "<!--StartFragment-->" + A2, A3), "A multa é de cem reais.", "art. 2º", "verified", "TEXTO_OK"),
    ((A1 + " (Revogado <!--StartFragment-->pela Lei nº 8, de 1990)",), FRASE, "art. 1º", "unknown", "DISPOSITIVO_REVOGADO"),
    (('Art. 1º O prazo é <?xml:namespace prefix = o ns = "urn:schemas-microsoft-com:office:office" />de dez dias.',), FRASE, "art. 1º", "verified", "TEXTO_OK"),
    ((A1, "<![if !supportEmptyParas]>&nbsp;<![endif]>", "<!--[if !supportLists]-->I - <!--[endif]-->a taxa;"), "a taxa;", "art. 1º, I", "verified", "TEXTO_OK"),
])
def test_fachada_leitura(tmp_path, ps, trecho, cit, expected, reason, representacao_pi):
    _status(_verify(tmp_path, ps, trecho, cit), expected, reason)


@pytest.mark.parametrize("ps,trecho,cit", [
    ((A1, "<!--StartFragment-->" + A2, A3), "A multa é de cem reais.", "art. 1º"),
    (("Art. 1º O prazo é de sessenta dias. <!-- O prazo é de trinta dias. -->",), "O prazo é de trinta dias.", "art. 1º"),
    ((A1, "<!--" + A2 + "-->", A3), "A multa é de cem reais.", "art. 2º"),
    ((A1.rstrip("."), "<!--ou de vinte dias, a critério da autoridade.-->",),
     "O prazo é de dez dias ou de vinte dias, a critério da autoridade.", "art. 1º"),
])
def test_fachada_nunca_confirma_invisivel(tmp_path, ps, trecho, cit):
    v = _verify(tmp_path, ps, trecho, cit)
    assert v["text"]["status"] != "verified", v
    if cit == "art. 2º":
        _status(v, "not_found", "SEM_DISPOSITIVO")
        assert v["identity"]["reason_code"] == "DISPOSITIVO_INEXISTENTE", v


@pytest.mark.parametrize("ps,path", [
    ((A1, "<!--CAPÍTULO I-->", A2), "art1"),
    ((A1, "<!--CAPÍTULO I-->", NOTA, A2), "art1"),
    (("Art. 1º O prazo é de sessenta dias. <!-- O prazo é de trinta dias. -->",), "art1"),
    ((A1, "<!--" + A2 + "-->", A3), "art1"),
    ((A1.rstrip("."), "<!--ou de vinte dias, a critério da autoridade.-->",), "art1"),
    (("Art. 1º O prazo é <?php x ?>de dez dias.",), "art1"),
    (("<strike>Art. 1º Texto antigo.</strike><!--x-->",), "art1"),
    (("<strike>Art. 1º Texto antigo.</strike><!--x-->", "Art. 1º Texto novo."), "art1"),
    ((A1 + "<!--[if gte mso 9]><xml>x</xml><![endif]-->",), "art1"),
    ((A1, "<!--nota-->" + A2), "art2"),
    (('Art. 1º O art. 5º da Lei nº 8 passa a vigorar com a seguinte redação:',
      '</p><blockquote><p>"Art. 5º Texto <!--oculto-->citado."</p></blockquote><p>'), "art1"),
])
def test_marca_contexto_e_fachada(tmp_path, ps, path):
    _marked(_parse(*ps), path)
    v = _verify(tmp_path, ps, "A multa é de cem reais." if path == "art2" else FRASE,
                "art. 2º" if path == "art2" else "art. 1º")
    assert v["text"]["status"] != "verified", v


@pytest.mark.parametrize("ps", [(A1, "<!--CAPÍTULO I-->", A2),
                                ("Art. 1º O prazo é de sessenta dias. <!--trinta-->",)])
def test_fachada_texto_visivel_incerto(tmp_path, ps):
    trecho = FRASE if len(ps) == 3 else "O prazo é de sessenta dias."
    _status(_verify(tmp_path, ps, trecho), "unknown", "UNCERTAIN_CONTINUATION")


@pytest.mark.parametrize("ps", [
    (A1, "<!--CAPÍTULO I-->", NOTA, A2),
    (A1, "<!--nota-->" + A2),
    ("<strike>Art. 1º Texto antigo.</strike><!--x-->", "Art. 1º Texto novo."),
    ('Art. 1º O art. 5º da Lei nº 8 passa a vigorar com a seguinte redação:',
     '</p><blockquote><p>"Art. 5º Texto <!--oculto-->citado."</p></blockquote><p>'),
])
def test_degrau_2_so_acrescenta_issue(ps, monkeypatch):
    com = _parse(*ps)
    assert _marks(com)
    monkeypatch.setattr(hd, "_conteudos_comentarios", lambda el: [])
    assert _without_marks(com) == asdict(_parse(*ps))


@pytest.mark.parametrize("sister", [False, True])
def test_marca_13_irma(sister):
    _marked(parse_planalto(_fonts("<!--de mil ou-->" if sister else "<!--oculto-->", sister), base_url=URL), "art2")


@pytest.mark.parametrize("comment", ["<!-->", "<!--->", "<!-- a --!>"])
def test_marca_16_fachada(tmp_path, comment):
    text = "O prazo é de dez dias, salvo prorrogação por igual período."
    ps = (f"Art. 1º O prazo é de dez dias, {comment} salvo prorrogação por igual período.<!-- x -->",)
    _marked(_parse(*ps), "art1")
    _status(_verify(tmp_path, ps, text), "unknown", "UNCERTAIN_CONTINUATION")


def test_marca_18_bcb():
    d = parse_bcb_json({"Titulo": "Resolução CMN 1", "Tipo": "Resolução CMN", "Numero": 1,
                        "Data": "2000-01-01", "Texto": _html(A1 + "<!--oculto-->").decode()})
    _marked(d, "art1")


@pytest.mark.parametrize("content", ["", "StartFragment", "EndFragment", "[if !supportLists]", "[endif]",
                                      " \n StartFragment \t "])
def test_inertes_lista_exata(tmp_path, content):
    ps = (A1 + "<!--" + content + "-->",)
    assert not _marks(_parse(*ps))
    _status(_verify(tmp_path, ps), "verified", "TEXTO_OK")


@pytest.mark.parametrize("content", ["startfragment", "StartFragment x", "[IF x]", "[endif]x",
                                      "[if x]<xml>x</xml><![endif]", "[if <x>]", "[ifx]", "xml:namespace"])
def test_nao_amplia_inertes(content):
    _marked(_parse(A1 + "<!--" + content + "-->"), "art1")


@pytest.mark.parametrize("comment", ["c", "StartFragment"])
def test_23_24_regra_103_independente(tmp_path, monkeypatch, comment):
    phrase = "A licença é devida pelos estabelecimentos"
    ps = ("Art. 1º " + phrase, f"<!--{comment}-->texto antes (exceto MEI)", A2)
    d = _parse(*ps)
    if comment == "c":
        _marked(d, "art1")
    else:
        assert d.issues == []
    assert all(i.detail.startswith(PREFIX) for i in d.issues if i.code == "UNCERTAIN_CONTINUATION")
    monkeypatch.setattr(hd, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    assert asdict(d) == asdict(_parse(*ps))
    _status(_verify(tmp_path, ps, phrase), "unknown" if comment == "c" else "verified",
            "UNCERTAIN_CONTINUATION" if comment == "c" else "TEXTO_OK")


def test_25_preambulo_sem_bloqueio(tmp_path):
    ps = ("<!--nota-->", A1)
    d = _parse(*ps)
    assert _without_marks(d) == asdict(_parse(A1))
    assert [(i.code, i.path, i.blocking_scope) for i in _marks(d)] == [("UNCERTAIN_CONTINUATION", None, None)]
    _status(_verify(tmp_path, ps), "verified", "TEXTO_OK")


def test_28_deduplica_por_alvo_e_conteudo():
    d = _parse(A1, "<!--a--><!--b--><!--a-->" + A2)
    assert sorted((i.path, i.detail) for i in _marks(d)) == [
        (p, PREFIX + c) for p in ("art1", "art2") for c in ("a", "b")]


def test_29_normaliza_e_limita_detalhe():
    d = _parse(A1 + "<!--" + "a \n" * 100 + "-->")
    assert [(i.path, i.detail) for i in _marks(d)] == [("art1", PREFIX + ("a " * 100).strip()[:120])]


def test_marca_fronteira_antes_do_continue():
    raw = _html(A1).replace(b"</body>", '<font>Art. 45 da Lei nº 8<!--oculto--></font></body>'.encode())
    d = parse_planalto(raw, base_url=URL)
    assert any(i.code == "DISPOSITIVO_FORA_DA_ARVORE" for i in d.issues)
    _marked(d, "art1")


def test_20_acervo_anterior_recusado(tmp_path):
    with Verifica(home=tmp_path) as svc:
        _index(svc, _html(A1))
        derivados.definir(svc.conn, 13)
        svc.conn.commit()
    with Verifica(home=tmp_path) as svc:
        assert not derivados.compativel(svc.conn)
        v = svc.verificar_citacao("art. 1º da Lei 999/2000", trecho=FRASE)
        assert v["reason_code"] == "ACERVO_DESATUALIZADO"


def _old_walk(el, in_strike=False):
    parts = []
    struck_here = in_strike or hd._is_strike_element(el)
    if el.text:
        parts.append((struck_here, el.text))
    for child in el:
        parts.extend(_old_walk(child, struck_here))
        if child.tail:
            parts.append((struck_here, child.tail))
    return parts


def _old_breaks(el):
    buf = []
    for node in el.iter():
        tag = getattr(node, "tag", None)
        if tag == "br":
            buf.append("\n")
        if node.text:
            buf.append(node.text)
        if node.tail:
            buf.append(node.tail)
    raw = "".join(buf)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.split("\n")]
    return "\n".join(ln for ln in lines if ln)


_FIXTURES = [key for key, meta in load_meta().items()
             if (meta["file"].startswith("planalto_") and meta["file"].endswith(".html"))
             or key in {"bcb_res_cmn_4966", "t38_decreto_regulamento_sintetico"}]


@pytest.mark.parametrize("key", _FIXTURES)
def test_19_paridade_capturas(key, monkeypatch):
    meta = load_meta()[key]
    path = FIXTURES_DIR / meta["file"]
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    body = load_fixture(key)
    parser = parse_bcb_json if key.startswith("bcb_") else parse_planalto
    current = parser(body)
    assert not _marks(current)
    monkeypatch.setattr(hd, "walk_text_parts", _old_walk)
    monkeypatch.setattr(hd, "paragraph_plain_text_preserve_breaks", _old_breaks)
    monkeypatch.setattr(hd, "_conteudos_comentarios", lambda el: [], raising=False)
    assert asdict(current) == asdict(parser(body))
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before == meta["sha256"]


def test_19_paridade_pdf_cvm_sintetico(monkeypatch):
    """PDF sintético em memória pelo gerador existente; não é captura real."""
    from freoa_verifica.connectors.cvm_normas import parse_pdf_direto
    from tests.test_110_pdf_real import _pdf

    body = _pdf([[(600, "RESOLUCAO CVM 999/2026"), (550, "Art. 1o O emissor deve:"),
                  (530, "I - divulgar o relatorio.")]])
    before = hashlib.sha256(body).hexdigest()
    current = parse_pdf_direto(body)
    assert current.provisions
    assert not _marks(current)
    monkeypatch.setattr(hd, "walk_text_parts", _old_walk)
    monkeypatch.setattr(hd, "paragraph_plain_text_preserve_breaks", _old_breaks)
    monkeypatch.setattr(hd, "_conteudos_comentarios", lambda el: [])
    assert asdict(current) == asdict(parse_pdf_direto(body))
    assert hashlib.sha256(body).hexdigest() == before


@pytest.mark.parametrize("conteudo", [
    "<!--?xml:namespace x /-->",
    "<!--<?xml:namespace x />-->",
    "<?xml:namespace_extra x ?>",
    "<?php x ?>",
])
def test_paridade_pi_nao_libera_comentario_ou_outro_alvo(tmp_path, representacao_pi, conteudo):
    ps = ("Art. 1º O prazo é " + conteudo + "de dez dias.",)
    assert _texts(_parse(*ps))["art1"] == [FRASE]
    _marked(_parse(*ps), "art1")
    _status(_verify(tmp_path, ps), "unknown", "UNCERTAIN_CONTINUATION")


@pytest.mark.parametrize("source", [
    '<p title="<?xml:namespace x />">texto</p>',
    '<!--<?xml:namespace x />-->',
    '<script><?xml:namespace x /></script>',
    '<style><?xml:namespace x /></style>',
    '<?xml:namespace_extra x ?>',
    '<?XML:namespace x ?>',
    '<![unknown[x]]><!--<?xml:namespace x />-->',
])
def test_namespace_so_normaliza_instrucao_com_alvo_exato(source):
    assert hd._normalizar_namespace_inerte(source) == source


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_namespace_preserva_posicoes_e_cauda(newline):
    source = newline + '<p>é <?xml:namespace x />de<?xml:namespace?>z.</p>'
    assert hd._normalizar_namespace_inerte(source) == newline + '<p>é <!---->de<!---->z.</p>'
