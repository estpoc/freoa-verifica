"""#103: ressalva entre parênteses depois de dispositivo sem pontuação final.

HTML sintético inline (nenhuma captura real; nada em FIXTURES.json). Só restringe:
o dispositivo anterior recebe `UNCERTAIN_CONTINUATION` (o bloco continua `editorial`).
A redação armazenada do dispositivo não muda; o texto servido pela fachada passa a
`unknown` (`texto: null`) no dispositivo e nos ancestrais e descendentes do escopo.
"""
import itertools
from dataclasses import asdict

import pytest

from freoa_verifica.parsers import html_devices
from freoa_verifica.parsers.bcb_json import parse_bcb_json
from freoa_verifica.parsers.html_devices import PARSER_VERSION
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.identity import WorkKey

KEY = WorkKey("federal", "lei", "999", 2000)
T0 = "2026-01-01T00:00:00+00:00"

_BASE = "https://www.planalto.gov.br/ccivil_03/leis/"
CIT = "Lei 999/2000"
RESSALVA = "(exceto os de pequeno porte)."
FRASE = "A licença é devida pelos estabelecimentos"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")


def _html(*ps):
    corpo = "".join(f"<p>{p}</p>\n" for p in ps)
    return ('<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            f"<p>LEI Nº 999, DE 1 DE JANEIRO DE 2000</p>\n{corpo}</body></html>").encode("utf-8")


def _parse(*ps):
    return parse_planalto(_html(*ps), base_url=_BASE)


def _textos(d):
    return {p.path: [r.text for r in p.redactions] for p in d.provisions}


def _marcas(d):
    return sorted((i.code, i.path) for i in d.issues)


def _kinds(d):
    return [b.kind for b in d.editorial_blocks]


def _verificar(tmp_path, *ps, cit="art. 1º"):
    html = _html(*ps)
    doc = parse_planalto(html, base_url=_BASE)
    svc = Verifica(home=tmp_path)
    svc.indexar_obra(source_id="planalto", work_key=KEY, document=doc, body=html, url=_BASE + "l999.htm",
                     label=CIT, fetched_at=T0, content_type="text/html; charset=utf-8")
    try:
        return svc.verificar_citacao(f"{cit} da {CIT}", trecho=FRASE)
    finally:
        svc.close()


def test_versao():
    assert PARSER_VERSION == "1.2.13"


def test_reproducao_da_issue_marca_o_artigo_e_nao_muda_a_redacao():
    d = _parse(f"Art. 1º {FRASE}", RESSALVA, "Art. 2º Esta Lei entra em vigor na data de sua publicação.")
    assert _marcas(d) == [("UNCERTAIN_CONTINUATION", "art1")]
    assert _kinds(d) == ["editorial"]  # o bloco segue como na base; a regra só acrescenta a marca
    assert _textos(d)["art1"] == [FRASE]


@pytest.mark.parametrize("ressalva", [
    RESSALVA, "(exceto MEI)", "(EXCETO OS DE PEQUENO PORTE)", "(exceto os de pequeno porte)",
    "(exceto os de pequeno porte (MEI)).",
])
def test_pela_fachada_a_ressalva_impede_confirmar_o_texto(tmp_path, ressalva):
    v = _verificar(tmp_path, f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert v["text"]["status"] == "unknown", v
    assert v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


def _indexado(tmp_path, *ps):
    html = _html(*ps)
    doc = parse_planalto(html, base_url=_BASE)
    svc = Verifica(home=tmp_path)
    svc.indexar_obra(source_id="planalto", work_key=KEY, document=doc, body=html, url=_BASE + "l999.htm",
                     label=CIT, fetched_at=T0, content_type="text/html; charset=utf-8")
    return svc


@pytest.mark.parametrize("caminho", ["art1", "art1.par1", "art1.par1.inc1"])
def test_obter_dispositivo_devolve_texto_nulo_no_dispositivo_ancestral_e_descendente(tmp_path, caminho):
    """Texto servido: `texto` é None (chave presente) no dispositivo marcado, no ancestral e no descendente."""
    svc = _indexado(tmp_path, f"Art. 1º {FRASE}:", "§ 1º O prazo é de dez dias, para", RESSALVA,
                    "I - a primeira hipótese;", "Art. 2º Esta Lei entra em vigor.")
    try:
        r = svc.obter_dispositivo(f"{'art. 1º' if caminho == 'art1' else 'art. 1º, § 1º' if caminho == 'art1.par1' else 'art. 1º, § 1º, I'} da {CIT}")
        assert "texto" in r and r["texto"] is None, r
    finally:
        svc.close()


def test_pela_fachada_sem_ressalva_confirma(tmp_path):
    v = _verificar(tmp_path, f"Art. 1º {FRASE}", "Art. 2º Esta Lei entra em vigor.")
    assert v["text"]["status"] == "verified"


def test_pela_fachada_o_bloqueio_alcanca_descendentes(tmp_path):
    v = _verificar(tmp_path, f"Art. 1º {FRASE}", RESSALVA, "§ 1º O prazo é de dez dias.", cit="art. 1º, § 1º")
    assert v["text"]["status"] == "unknown"


@pytest.mark.parametrize("fim", [".", ";", ":", "!", "?", ".”", ".)"])
def test_depois_de_pontuacao_final_continua_editorial_sem_marca(fim):
    d = _parse(f"Art. 1º {FRASE}{fim}", RESSALVA, "Art. 2º Esta Lei entra em vigor.")
    assert d.issues == []
    assert _kinds(d) == ["editorial"]


@pytest.mark.parametrize("nota", [
    "(Vide Lei nº 8, de 1990)", "(Revogado pela Lei nº 8, de 1990)",
    "(Redação dada pela Lei nº 8, de 1990)", "(Incluído pela Lei nº 8, de 1990)",
    "(Promulgação partes vetadas)", "(VETADO)", "(Revogado)", "(NR)", "(Nota editorial: conferir publicação)",
])
def test_notas_reconhecidas_nao_marcam(nota):
    d = _parse(f"Art. 1º {FRASE}", nota, "Art. 2º Esta Lei entra em vigor.")
    assert "UNCERTAIN_CONTINUATION" not in {i.code for i in d.issues}


def test_exige_adjacencia_com_o_dispositivo():
    """Assinatura interposta: a ressalva não acrescenta marca além da que a assinatura já causa."""
    base = ("Brasília, 1 de janeiro de 2000.",)
    sem = _parse(f"Art. 1º {FRASE}", *base, "Art. 2º Esta Lei entra em vigor.")
    com = _parse(f"Art. 1º {FRASE}", *base, RESSALVA, "Art. 2º Esta Lei entra em vigor.")
    assert _chaves(sem) == _chaves(com)


def test_sem_dispositivo_anterior_nada_muda():
    d = _parse(RESSALVA, "Art. 1º A licença é anual.")
    assert d.issues == []


def test_so_vale_para_o_planalto_bcb_sem_marca():
    html = _html(f"Art. 1º {FRASE}", RESSALVA, "Art. 2º Esta Lei entra em vigor.").decode()
    d = parse_bcb_json({"Titulo": "Resolução CMN 1", "Tipo": "Resolução CMN", "Numero": 1,
                        "Data": "2000-01-01", "Texto": html})
    assert "UNCERTAIN_CONTINUATION" not in {i.code for i in d.issues}


@pytest.mark.parametrize("ressalva", [RESSALVA, "(exceto MEI)", "(EXCETO OS DE PEQUENO PORTE)"])
def test_mutacao_sem_a_regra_a_fachada_confirma(tmp_path, monkeypatch, ressalva):
    """Mutação: neutralizada a regra, o texto volta a ser confirmado (a regressão depende dela)."""
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    v = _verificar(tmp_path, f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert v["text"]["status"] == "verified"


_ALFABETO = {
    "D": "Art. {n}º A licença é devida pelos estabelecimentos",
    "P": "Art. {n}º A licença é devida pelos estabelecimentos.",
    "R": RESSALVA,
    "N": "(Vide Lei nº 8, de 1990)",
    "C": "(exceto os de pequeno porte) e os outros",
    "A": "Art. {n}º O art. 2º da Lei nº 8 passa a vigorar com a seguinte redação:",
    "Q": "Art. {n}º A empresa observará o regulamento anexo:",
    "T": "Brasília, 1 de janeiro de 2000.",
    "U": "(exceto os de pequeno porte) (Vide Lei nº 8, de 20",
    "V": "(exceto os de pequeno porte) (Vigência)",
    "W": "(exceto os de pequeno porte (Redação dada pela Lei nº 8, de 1990))",
    "X": "(Incluído Lei nº 14.690, de 2023)",
    "Y": "(Vide Recurso Extraordinário nº 646.721)",
    "Z": "(exceto os de pequeno porte) (Renumerado do parágrafo único pela Lei nº 11.481, de 2007)",
    "I": "(Inciso incluído pela Lei nº 10.303, de 31.10.2001)",
    "J": "(incluídos pelo contribuinte na declaração) (Vigência)",
    "K": "(Incluída a taxa prevista na Lei nº 1, de 2020)",
    "L": "(Revogado pela Lei n º 13.105, de 2015)",
    "M": "(Vide também a Lei nº 8, de 1990);",
    "O": "(revogada a portaria no 1º semestre, aplica-se o prazo anterior)",
    "G": "(exceto os de pequeno porte):",
    "E": "(exceto os de pequeno porte)!",
    "F": "(exceto os de pequeno porte)...»",
    "H": '(exceto os de pequeno porte) <a href="l11481.htm">(Renumerado do parágrafo único pela Lei nº 11.481, de 2007)</a>',
}


def _sequencia(letras):
    n, ps = 0, []
    for ch in letras:
        if ch in "DPAQ":
            n += 1
        ps.append(_ALFABETO[ch].format(n=n))
    return ps


def _chaves(d):
    return sorted((i.code, i.path, i.detail, i.blocking_scope) for i in d.issues)


def _contida(antes, depois):
    """Multiconjunto `antes` contido em `depois` (multiplicidade conta)."""
    resto = list(depois)
    for x in antes:
        if x not in resto:
            return False
        resto.remove(x)
    return True


_SEQS = ["".join(t) for k in range(1, 4) for t in itertools.product("DPRNCAQTUVWXYZIJHKLMOGEF", repeat=k) if t[0] in "DPAQ"]
_SEQS += ["".join(t) for t in itertools.product("DRUVW", repeat=4) if t[0] == "D"]


def _forma(d):
    """Tudo o que a regra NÃO pode mudar: caminhos, redações, anotações, blocos editoriais, texto-fonte."""
    return (_textos(d), [p.path for p in d.provisions], _anotacoes(d),
            [(b.text, b.kind, b.span) for b in d.editorial_blocks], d.text if hasattr(d, "text") else None)


def _anotacoes(d):
    """Registro inteiro da anotação (kind, raw, act_href primeiro; depois act_ref, act_date, target_path…)."""
    return [(p.path, a.kind, a.raw, a.act_href,
             *[v for k, v in asdict(a).items() if k not in ("kind", "raw", "act_href")])
            for p in d.provisions for r in p.redactions for a in r.annotations]


@pytest.mark.parametrize("letras", _SEQS)
def test_propriedade_texto_inalterado_e_marcas_so_aumentam(letras, monkeypatch):
    ps = _sequencia(letras)
    com = _parse(*ps)
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _parse(*ps)
    assert _forma(com) == _forma(sem)  # marca ADICIONAL pura: nada além das marcas muda
    assert _contida(_chaves(sem), _chaves(com))


def test_propriedade_cobre_marca_preexistente_junto_da_ressalva(monkeypatch):
    """Com marca já existente no documento, a regra só acrescenta (multiplicidade conta)."""
    ps = _sequencia("ARDR")
    com = _parse(*ps)
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _parse(*ps)
    preexistentes = [c for c in _chaves(sem) if c[0] != "UNCERTAIN_CONTINUATION"]
    assert preexistentes, "o caso precisa trazer marca preexistente"
    assert _contida(_chaves(sem), _chaves(com))
    assert len(_chaves(com)) > len(_chaves(sem))


def _marcado(*ps):
    return "UNCERTAIN_CONTINUATION" in {i.code for i in _parse(*ps).issues}


@pytest.mark.parametrize("ressalva", [
    "(observado o limite de receita)", "(exceto MEI (Vide Lei nº 8))",
    "(exceto os de pequeno porte (Redação dada pela Lei nº 8, de 1990))",
])
def test_ressalva_normativa_nao_e_confundida_com_nota(tmp_path, ressalva):
    assert _marcado(f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    v = _verificar(tmp_path, f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert v["text"]["status"] == "unknown", v


@pytest.mark.parametrize("nota", ["(Obs.: conferir publicação)", "(Observação: conferir publicação)",
                                  "(Vide Lei nº 8, de 1990)", "(Redação dada pela Lei nº 8, de 1990)",
                                  "(Vide ADIN nº 4815)", "(Vide ADPF 54)", "(Incluído pela Lei nº 8, de 1990)",
                                  "(Revogado pelo Decreto nº 9, de 1991)", "(Produção de efeitos)",
                                  "(Regulamento)", "(Vigência)"])
def test_nota_so_com_forma_completa_nao_marca(nota):
    assert not _marcado(f"Art. 1º {FRASE}", nota, "Art. 2º Esta Lei entra em vigor.")


@pytest.mark.parametrize("vazio", ["&nbsp;", "<br>", "&nbsp;</p><p>&nbsp;", "<!--StartFragment-->&nbsp;",
                                   "<!--StartFragment--><!--EndFragment-->",
                                   "<![if !supportEmptyParas]>&nbsp;<![endif]>", "&#8203;", "&#65279;&nbsp;"])
def test_bloco_vazio_nao_desfaz_a_adjacencia(tmp_path, vazio):
    ps = (f"Art. 1º {FRASE}", vazio, "(exceto MEI)", "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    assert _verificar(tmp_path, *ps)["text"]["status"] == "unknown"


@pytest.mark.xfail(strict=True, reason="#128: o leitor da base lê o conteúdo de comentários HTML como texto; o "
                   "parágrafo só com comentário vira título e a ressalva seguinte fica sem alvo (limite (iv))")
def test_paragrafo_so_com_comentario_tomado_por_titulo_issue_128(tmp_path):
    ps = (f"Art. 1º {FRASE}", "<!--CAPÍTULO I-->", "(exceto MEI)", "Art. 2º Esta Lei entra em vigor.")
    assert _verificar(tmp_path, *ps)["text"]["status"] == "unknown"


def test_comentario_com_texto_interposto_continua_negando_a_adjacencia():
    sem = _parse(f"Art. 1º {FRASE}", "<!--c-->texto", "Art. 2º Esta Lei entra em vigor.")
    com = _parse(f"Art. 1º {FRASE}", "<!--c-->texto", "(exceto MEI)", "Art. 2º Esta Lei entra em vigor.")
    assert _chaves(sem) == _chaves(com)


def test_assinatura_interposta_continua_negando_a_adjacencia():
    base = ("Brasília, 1 de janeiro de 2000.",)
    sem = _parse(f"Art. 1º {FRASE}", *base, "Art. 2º Esta Lei entra em vigor.")
    com = _parse(f"Art. 1º {FRASE}", *base, "(exceto MEI)", "Art. 2º Esta Lei entra em vigor.")
    assert _chaves(sem) == _chaves(com)


@pytest.mark.parametrize("bloco", ["(dez)", "(CVM)"])
def test_limite_conservador_numero_ou_sigla_sozinhos_ganham_marca(bloco):
    """Marca em excesso aceita: `(dez)`/`(CVM)` sozinhos depois de texto sem pontuação final."""
    assert _marcado("Art. 1º O prazo é de dez dias, ou seja", bloco, "Art. 2º Esta Lei entra em vigor.")


@pytest.mark.parametrize("ressalva", ["(incluído o do vencimento)", "(incluída a data de hoje)",
                                      "(vide anexo)", "(revogado o regime anterior)",
                                      "(redação do contrato)", "(texto do edital)"])
def test_expressao_normativa_com_palavra_de_nota_continua_ressalva(tmp_path, ressalva):
    """Variante do art. 132 do Código Civil: `incluído` etc. como palavra solta não é nota."""
    ps = ("Art. 1º Salvo disposição em contrário, computar-se-ão os prazos, excluído o dia do começo, e",
          ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    assert _verificar(tmp_path, *ps, cit="art. 1º")["text"]["status"] == "unknown"


def test_nota_truncada_no_mesmo_bloco_mantem_as_duas_marcas(monkeypatch):
    ps = (f"Art. 1º {FRASE}", "(exceto os de pequeno porte) (Vide Lei nº 8, de 20", "Art. 2º Esta Lei entra em vigor.")
    com = _chaves(_parse(*ps))
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _chaves(_parse(*ps))
    codigos_com = {c[0] for c in com}
    assert {"UNCERTAIN_CONTINUATION", "NOTA_EDITORIAL_TRUNCADA"} <= codigos_com, com
    assert _contida(sem, com)


@pytest.mark.parametrize("nota2", ["(Vigência)", "(Vide Lei nº 8, de 1990)", "(VETADO)", "(Regulamento)",
                                   "(Incluído pela Lei nº 8, de 1990)"])
def test_ressalva_seguida_de_nota_completa_no_mesmo_bloco_marca(tmp_path, nota2):
    ps = (f"Art. 1º {FRASE}", f"(exceto os de pequeno porte) {nota2}", "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    assert _verificar(tmp_path, *ps)["text"]["status"] == "unknown"


@pytest.mark.parametrize("nota", ["(Incluído Lei nº 14.690, de 2023)", "(Vide Recurso Extraordinário nº 646.721)",
                                  "(Incluído pela Lei nº 14.690, de 2023)", "(Vide Lei Complementar nº 8, de 1990)"])
def test_tres_formas_de_nota_com_referencia_identificavel_nao_marcam(nota):
    assert not _marcado(f"Art. 1º {FRASE}", nota, "Art. 2º Esta Lei entra em vigor.")


@pytest.mark.parametrize("ressalva", ["(incluídos pelo contribuinte na declaração)", "(incluído Lei)",
                                      "(vide Recurso Extraordinário)", "(redação dada pelo contrato)"])
def test_pelo_mais_qualquer_coisa_ou_sem_numero_nao_e_nota(tmp_path, ressalva):
    ps = (f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    assert _verificar(tmp_path, *ps)["text"]["status"] == "unknown"


def test_nota_completa_do_bloco_segue_associada_ao_dispositivo(monkeypatch):
    """`(exceto … (Redação dada pela Lei …))`: marca e anotação `redacao_dada` juntas, como na base."""
    ps = (f"Art. 1º {FRASE}", "(exceto os de pequeno porte (Redação dada pela Lei nº 8, de 1990))",
          "Art. 2º Esta Lei entra em vigor.")
    com = _parse(*ps)
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _parse(*ps)
    assert "UNCERTAIN_CONTINUATION" in {i.code for i in com.issues}
    assert [a for a in _anotacoes(com) if a[1] == "redacao_dada"]
    assert _anotacoes(sem) == _anotacoes(com) != []


@pytest.mark.parametrize("bloco", [
    "(incluídos pelo contribuinte na declaração) (Vigência)",
    "(incluído o do vencimento) (Vide Lei nº 8, de 1990)",
    "(exceto MEI) (Incluído pela Lei nº 8, de 1990) (Vigência)",
    "(Vigência) (incluídos pelo contribuinte na declaração)",
])
def test_cada_nota_valida_sai_individualmente_e_o_resto_marca(tmp_path, bloco):
    ps = (f"Art. 1º {FRASE}", bloco, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("nota", [
    "(Inciso incluído pela Lei nº 10.303, de 31.10.2001)",
    "(Renumerado do parágrafo único pela Lei nº 11.481, de 2007)",
    "(Parágrafo acrescentado pela Emenda Constitucional nº 8, de 1995)",
    "(Artigo alterado pelo Decreto-Lei nº 9, de 1991)",
    "(Convertido do parágrafo único pela Lei Complementar nº 8, de 1990)",
    "(Retificado pela Medida Provisória nº 8, de 2001)",
    "(Declarado inconstitucional pela ADI nº 4815)",
    "(Vide ADIN nº 4815)",
])
def test_formas_genericas_de_nota_isoladas_nao_marcam(nota):
    assert not _marcado(f"Art. 1º {FRASE}", nota, "Art. 2º Esta Lei entra em vigor.")


@pytest.mark.parametrize("ressalva", ["(Inciso incluído pelo contribuinte)", "(Renumerado do parágrafo único)",
                                      "(alterado conforme a declaração)"])
def test_termo_editorial_sem_referencia_identificavel_marca(ressalva):
    assert _marcado(f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")


@pytest.mark.parametrize("nota", [
    "(Inciso incluído pela Lei nº 10.303, de 31.10.2001)",
    '<a href="l11481.htm">(Renumerado do parágrafo único pela Lei nº 11.481, de 2007)</a>',
])
def test_nota_apos_ressalva_marca_e_preserva_a_anotacao_com_href(monkeypatch, nota):
    ps = (f"Art. 1º {FRASE}", f"(exceto os de pequeno porte) {nota}", "Art. 2º Esta Lei entra em vigor.")
    com = _parse(*ps)
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _parse(*ps)
    assert "UNCERTAIN_CONTINUATION" in {i.code for i in com.issues}
    assert _anotacoes(com) == _anotacoes(sem)
    if "href" in nota:
        assert any(a[1] == "renumerado" and a[3] for a in _anotacoes(com)), _anotacoes(com)


@pytest.mark.parametrize("ressalva", [
    "(Incluída a taxa prevista na Lei nº 1, de 2020)",
    "(Incluído o prazo do art. 5 da Lei nº 9.457, de 1997)",
    "(Vide o disposto adiante, conforme a Lei nº 1, de 2020)",
    "(Redação dada ao caput conforme a Lei nº 1, de 2020)",
])
def test_referencia_fora_do_ato_responsavel_nao_e_nota(tmp_path, ressalva):
    """`prevista na Lei nº 1` não é `pela Lei nº 1`: a referência precisa estar ancorada ao termo."""
    ps = (f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("nota", [
    "(Revogado pela Lei n º 13.105, de 2015)", "(Revogado pela Lei n o 13.105, de 2015)",
    "(Revogado pela Lei n.º 13.105, de 2015)", "(Revogado pela Lei n° 13.105, de 2015)",
    "(Revogado pela Lei no 13.105, de 2015)", "(Revogado pela Lei n. 13.105, de 2015)",
    "(Vide RE 646.721)", "(Vide RE nº 646.721)", "(Vide REXT 5)",
    "(Vide Lei nº 8, de 1990)", "(Vide o art. 5º da Lei nº 8, de 1990)",
    "(Incluído pelo art. 3º da Lei nº 8, de 1990)",
])
def test_grafias_reais_do_numero_e_sigla_re_sao_nota(nota):
    assert not _marcado(f"Art. 1º {FRASE}", nota, "Art. 2º Esta Lei entra em vigor.")


def test_vide_tambem_com_ponto_e_virgula_nao_muda_texto_nem_anotacao(monkeypatch):
    """Regressão de texto: a base incorpora o `;` e associa a anotação `vide`; a regra só marca."""
    ps = (f"Art. 1º {FRASE}", "(Vide também a Lei nº 8, de 1990);", "Art. 2º Esta Lei entra em vigor.")
    com = _parse(*ps)
    marcado = _marcado(*ps)
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    sem = _parse(*ps)
    assert _forma(com) == _forma(sem)
    assert [a for a in _anotacoes(com) if a[1] == "vide"]
    assert _textos(com)["art1"][0].endswith(";")  # a base incorpora a pontuação à redação
    assert marcado


@pytest.mark.parametrize("ressalva", [
    "(revogada a portaria no 1º semestre, aplica-se o prazo anterior)",
    "(revogado o decreto no 2º trimestre)", "(vide o prazo no 1º semestre)",
    "(Revogada a Lei nº 8, de 1990)", "(Alterado o Decreto nº 9, de 1991)",
    "(Vide a portaria no 1º semestre, aplica-se o prazo anterior)", "(Vigência a Lei no 2º ano)",
])
def test_referencia_imediata_so_depois_dos_termos_da_decisao_e_numero_nao_ordinal(tmp_path, ressalva):
    ps = (f"Art. 1º {FRASE}", ressalva, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("depois", [(), ("I - os de grande porte;", "II - os de médio porte.")])
@pytest.mark.parametrize("ressalva", ["(exceto os de pequeno porte):", "(exceto MEI) :"])
def test_ressalva_com_dois_pontos_antes_de_enumeracao_marca(tmp_path, ressalva, depois):
    """Lei 14.195: `):` antes dos incisos; o caput incompleto não pode sair verified."""
    ps = (f"Art. 1º {FRASE}", ressalva, *depois, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("fim", ["", "!", "?", "…", "...", ".»", ".;", ").", ";—", ".”", ")", "_", "._"])
def test_qualquer_pontuacao_depois_do_parentese_marca(tmp_path, fim):
    ps = (f"Art. 1º {FRASE}", f"(exceto MEI){fim}", "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("bloco", [
    "(exceto MEI) e outros", "(exceto MEI)!x", "(exceto MEI) 2", "(um) texto (outro)",
    "(exceto os de pequeno porte) e os outros, conforme regulamento", "(exceto MEI",
    "(exceto MEI) (Vigência) e outros",
    "(Incluído pela Lei nº 1, de 2020) de São Paulo", "(Incluído pela Lei nº 1, de 2020) texto depois da nota",
    "“(EXCETO MEI)”", "“(exceto MEI)”", "‘(exceto MEI)’", "'(exceto MEI)'", '"(exceto MEI)"', "«(exceto MEI)»",
    "  “ (EXCETO OS DE PEQUENO PORTE)", "“(Vigência) (exceto MEI)”",
    "— (EXCETO MEI)", "[(EXCETO MEI)]", "• (EXCETO MEI)", "– “[ (EXCETO MEI) ]”",
    "<!--StartFragment-->(EXCETO MEI)", "<!--StartFragment-->“(EXCETO MEI)”<!--EndFragment-->",
    "<!--StartFragment-->— (EXCETO MEI) e outros",
])
def test_texto_depois_do_parentese_nao_pode_ser_juntado_e_marca(tmp_path, bloco):
    """Mantenedor: `(exceto MEI) e outros` saía verified/TEXTO_OK sem a ressalva; nada é juntado, o artigo é marcado."""
    ps = (f"Art. 1º {FRASE}", bloco, "Art. 2º Esta Lei entra em vigor.")
    assert _marcado(*ps)
    v = _verificar(tmp_path, *ps)
    assert v["text"]["status"] == "unknown" and v["text"]["reason_code"] == "UNCERTAIN_CONTINUATION", v


@pytest.mark.parametrize("bloco", [
    "exceto MEI) e outros", "texto antes (exceto MEI)", "— texto (exceto MEI)",
    "<!--c-->texto antes (exceto MEI)",
    "(Incluído pela Lei nº 1, de 2020)", "(Vigência) (Vide Lei nº 8, de 1990);",
])
def test_paragrafo_que_nao_comeca_por_parentese_ou_so_de_notas_validas_nao_marca(bloco):
    """Controle: só aciona o parágrafo que COMEÇA por parêntese e não é formado só por notas válidas."""
    assert not _marcado(f"Art. 1º {FRASE}", bloco, "Art. 2º Esta Lei entra em vigor.")


def test_nota_pura_entre_aspas_nao_acrescenta_marca(monkeypatch):
    """`“(Vigência)”`: a regra não acrescenta nada (qualquer marca vem da base, igual com a regra desligada)."""
    ps = (f"Art. 1º {FRASE}", "“(Vigência)”", "Art. 2º Esta Lei entra em vigor.")
    com = _chaves(_parse(*ps))
    monkeypatch.setattr(html_devices, "_ressalva_entre_parenteses_solta", lambda ctx, text: False)
    assert com == _chaves(_parse(*ps))
