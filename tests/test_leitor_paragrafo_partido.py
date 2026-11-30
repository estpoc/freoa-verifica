"""O parágrafo que o Novo Portal da Legislação parte numa remissão com link volta a ser um só antes da leitura.

O portal fecha o `<p>` antes do link de uma remissão e abre outro, `class="sem-recuo"`, que começa pelo link; quando o texto do link começa
por "art. N" (o portal ainda o marca como `span.rotulo`), o leitor tomava o pedaço de baixo por artigo do PRÓPRIO ato. Lei 13.465/2017, art.
37: o § 3º saía cortado em "... são as previstas no", "da Lei nº 9.514 ... (CRF)." virava segunda redação do art. 17 da própria lei, e o § 4º
virava `art17.par4` — tudo sem pendência. Medido em atos reais do portal: 1.012 parágrafos assim em 252 atos."""

from __future__ import annotations

from pathlib import Path

import pytest

from freoa_verifica.parsers.html_devices import _paragrafo_aberto_em_conectivo
from freoa_verifica.parsers.planalto import parse_planalto

FIX = Path(__file__).parent / "fixtures"
URL = "https://portaldalegislacao.presidencia.gov.br/ccivil_03/_ato2015-2018/2017/lei/l13465.htm"
INCLUIDO = '<a href="../../../_ato2023-2026/2023/lei/l14620.htm#art35">(Incluído pela Lei nº 14.620, de 2023)</a>'
# trecho real da Lei 13.465/2017 no portal (capturado em 20/11/2026), com o art. 17 verdadeiro da lei antes
ART17 = '<p id="art17"><span class="rotulo">Art. 17.</span> Na Reurb-S promovida sobre bem público, o registro poderá ser feito em ato único.</p>'
ART37 = ('<p id="art37"><span class="rotulo">Art. 37.</span> Na Reurb-S, caberá ao poder público competente implementar a infraestrutura essencial.</p>'
         '<p>\n<span lang="EN-US"><span class="rotulo">\n\t§ 3º</span>  As garantias para as operações financeiras para as obras de \n\tinfraestrutura e '
         'melhorias essenciais para a Reurb são as previstas no\n\t</span>\n</p>\n<p class="sem-recuo">\n<a href="../../../leis/l9514.htm#art17">'
         '<span class="rotulo">art. 17</span> da Lei nº 9.514, de 20 \n\tde novembro de 1997,</a> <span lang="EN-US"> \n\te deverão ser incluídas na Certidão de '
         'Regularização Fundiária (CRF).\n\t' + INCLUIDO + '</span>\n</p><p>\n<span lang="EN-US"><span class="rotulo">\n\t§ 4º</span>  O cálculo dos valores '
         'devidos pelos beneficiários da Reurb poderá ser realizado adotando-se como critério as áreas dos imóveis regularizados.   \n\t' + INCLUIDO + '</span></p>'
         '<p id="art37a">\n<span lang="EN-US">\n<span class="rotulo">Art. 37-A</span>. Fica autorizada a transferência do direito \n\tde construir, prevista no '
         '</span>\n</p>\n<p class="sem-recuo">\n<a href="../../../leis/leis_2001/l10257.htm#art35"><span class="rotulo">art. 35</span> da Lei nº 10.257, \n\tde 10 de '
         'julho de 2001</a> <span lang="EN-US"> \n\t(Estatuto da Cidade), para fins de viabilizar as obras de infraestrutura em projetos de Reurb-S.     \n\t'
         + INCLUIDO + '</span>\n</p><p>\n<span lang="EN-US"><span class="rotulo">\n\tParágrafo único.</span> As prefeituras poderão receber imóveis para o '
         'atendimento das finalidades previstas neste artigo.     \n\t' + INCLUIDO + '</span></p>')
ART38 = '<p id="art38"><span class="rotulo">Art. 38.</span> Esta Lei entra em vigor na data de sua publicação.</p>'


def _pagina(*corpo: str) -> str:
    return ('<html><head><meta name="sagitario:tipo" content="LEI"></head><body><main id="conteudo"><h1 class="epigrafe">LEI Nº 13.465, DE 11 DE JULHO DE 2017</h1>'
            '<div class="ementa"><p class="sem-recuo">Dispõe sobre a regularização fundiária rural e urbana.</p></div><div class="texto"><section>'
            '<p>O PRESIDENTE DA REPÚBLICA Faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:</p>'
            '<p id="art1"><span class="rotulo">Art. 1º</span> Esta Lei dispõe sobre a regularização fundiária.</p>' + "".join(corpo) + '</section></div></main></body></html>')


def _vivos(doc):
    return {p.path: [r.text for r in p.redactions if not r.struck] for p in doc.provisions}


def test_lei_13465_art_37_cada_texto_fica_no_seu_dispositivo():
    doc = parse_planalto(_pagina(ART17, ART37, ART38), base_url=URL)
    t = _vivos(doc)
    assert t["art17"] == ["Na Reurb-S promovida sobre bem público, o registro poderá ser feito em ato único."]  # nenhuma redação a mais
    assert t["art37.par3"] == ["As garantias para as operações financeiras para as obras de infraestrutura e melhorias essenciais para a Reurb são as previstas "
                               "no art. 17 da Lei no 9.514, de 20 de novembro de 1997, e deverão ser incluídas na Certidão de Regularização Fundiária (CRF)."]
    assert t["art37.par4"] == ["O cálculo dos valores devidos pelos beneficiários da Reurb poderá ser realizado adotando-se como critério as áreas dos imóveis regularizados."]
    assert t["art37-A"] == ["Fica autorizada a transferência do direito de construir, prevista no art. 35 da Lei no 10.257, de 10 de julho de 2001 (Estatuto da "
                            "Cidade), para fins de viabilizar as obras de infraestrutura em projetos de Reurb-S."]
    assert t["art37-A.parunico"] == ["As prefeituras poderão receber imóveis para o atendimento das finalidades previstas neste artigo."]
    assert "art17.par4" not in t and "art35" not in t and "art35.parunico" not in t
    # o que respondia continua respondendo, agora completo e no lugar certo (§§ 3º e 4º, art. 37-A); o parágrafo único do art.
    # 37-A vinha sob o "art. 35" falso, que estava fora de ordem (bloqueado): o texto volta ao art. 37-A e a marca vai junto
    bloqueados = {i.path: i for i in doc.issues if i.blocking_scope == "provision"}
    assert set(bloqueados) == {"art37-A.parunico"} and bloqueados["art37-A.parunico"].code == "ORDER"
    assert "sem a normalização do portal" in bloqueados["art37-A.parunico"].detail and "o texto estava em art35.parunico" in bloqueados["art37-A.parunico"].detail


def test_alinea_aberta_em_artigo_recebe_a_remissao_a_paragrafo():
    """Decreto de revogação em lista: "b) o" + "§ 1º do art. 5º;" (o portal parte na remissão a parágrafo também)."""
    corpo = ('<p id="art2"><span class="rotulo">Art. 2º</span> Ficam revogados:</p><p><span class="rotulo">a)</span> o art. 3º; e</p><p><span class="rotulo">b)</span> o</p>'
             '<p class="sem-recuo"><a href="d1.htm#art5"><span class="rotulo">§ 1º</span> do art. 5º;</a></p>')
    t = _vivos(parse_planalto(_pagina(corpo, ART38), base_url=URL))
    assert t["art2.ali-b"] == ["o § 1o do art. 5o;"] and "art2.par1" not in t


def test_entre_os_dois_paragrafos_nao_pode_haver_outro_elemento_nem_texto():
    html = _pagina(ART17, '<p id="art20"><span class="rotulo">Art. 20.</span> As garantias são as previstas no</p><table><tr><td>quadro</td></tr></table>'
                   '<p class="sem-recuo"><a href="l9514.htm#art17"><span class="rotulo">art. 17</span> da Lei nº 9.514, de 1997.</a></p>', ART38)
    t = _vivos(parse_planalto(html, base_url=URL))
    assert t["art20"] == ["As garantias são as previstas no"]


@pytest.mark.parametrize("texto, aberto", [
    ("As garantias são as previstas no", True), ("Os juízes federais de que trata o", True), ("nos termos da", True), ("b) o", True),
    ("mediante convênio celebrado nos termos (", True), ("O imposto previsto no inciso VI do caput:", False), ("fiscalizar;", False),
    ("A Lei passa a vigorar assim: (NR)", False), ("o", False), ("", False), ("Art. 111.", False), ("DO REGISTRO", False),
])
def test_paragrafo_aberto_em_conectivo(texto, aberto):
    assert _paragrafo_aberto_em_conectivo(texto) is aberto


def test_constituicao_do_portal_art_28_do_adct_volta_a_ter_o_seu_paragrafo_unico():
    corpo = (FIX / "cf88_portal_novo_20261120.html").read_bytes()
    doc = parse_planalto(corpo, base_url="https://portaldalegislacao.presidencia.gov.br/ccivil_03/constituicao/constituicaocompilado.htm")
    art28 = doc.provision("adct/art28").current_text()
    assert art28.startswith("Os juízes federais de que trata o art. 123, § 2o, da Constituição de 1967") and "ficam investidos na titularidade de varas" in art28
    assert doc.provision("adct/art28.parunico") is not None and doc.provision("adct/art123.parunico") is None
    assert doc.provision("adct/art41.par3").current_text().startswith("Os incentivos concedidos por convênio entre Estados, celebrados nos termos do art. 23, § 6o, da Constituição de 1967")


# --- a leitura final conserva o que respondia na leitura sem a normalização ---------------------------------------------------------------------------------------------------------


# --- em ato composto a normalização não libera nada ---------------------------------------------------------------------


def _livres(doc) -> set:
    marcados = {i.path for i in doc.issues if i.blocking_scope == "provision"}
    return {p.path for p in doc.provisions
            if not any(".".join(p.path.split(".")[:n]) in marcados for n in range(1, p.path.count(".") + 2))}


def test_anuncio_de_alteracao_exige_o_ato_alterado_nomeado():
    from freoa_verifica.parsers.html_devices import _anuncia_alteracao_de_outro_ato as anuncia

    assert anuncia("O Decreto nº 10.499, de 28 de setembro de 2020, passa a vigorar com as seguintes alterações:")
    assert anuncia("O art. 5º da Lei nº 8.069, de 1990, passa a ter a seguinte redação:") and anuncia("Fica acrescido ao Decreto nº 1, de 2000, o seguinte artigo:")
    assert not anuncia("metade do lucro líquido do exercício diminuído ou acrescido dos seguintes valores:")  # Lei 6.404, art. 202, I
    assert not anuncia("Os juízes federais de que trata o art. 123 passam a integrar a carreira.")
    assert anuncia("Os arts. 3º e 5º passam a vigorar com a seguinte redação:") and anuncia("A Lei nº 9.504, de 1997, fica acrescida do seguinte art. 16-A:")


# --- a conferência vale para o resultado final, com o alcance de bloqueio da fachada --------------------------------

def test_marca_em_descendente_que_tiraria_a_resposta_do_caput_recusa_a_normalizacao():
    """Decreto 11.435/2023, art. 2º: o caput respondia; a marca reposta numa alínea nova, abaixo dele, o deixava sem resposta, porque a
    fachada recusa o dispositivo com marca em descendente (`verify._provision_blocking_issues`)."""
    from freoa_verifica.parsers.html_devices import _tira_resposta, parse_html_devices
    from freoa_verifica.parsers.model import Issue
    from freoa_verifica.verify import _provision_blocking_issues

    corpo = ('<p id="art2"><span class="rotulo">Art. 2º</span> Compete ao Conselho de Administração:</p>'
             '<p><span class="rotulo">I -</span> aprovar o orçamento;</p><p><span class="rotulo">II -</span> eleger a diretoria.</p>')
    base = parse_html_devices(_pagina(corpo, ART38), base_url=URL, _decidir=False)
    # a marca cai num caminho NOVO (que a base não tinha): só o caput, por ser ancestral dele, perde a resposta — é o alcance por
    # DESCENDENTE que este teste cobre (com a marca num inciso que já existia o teste passava sem essa conferência)
    marca = Issue("UNCERTAIN_CONTINUATION", "art2.inc3", "caminho novo cujo texto não respondia na leitura sem a normalização", blocking_scope="provision")
    assert "art2.inc3" not in {p.path for p in base[3]}
    final = (*base[:4], [*base[4], marca], *base[5:])
    assert _tira_resposta(base, final)
    so_o_proprio = (*base[:4], [*base[4], Issue("UNCERTAIN_CONTINUATION", "art9.inc3", "x", blocking_scope="provision")], *base[5:])
    assert not _tira_resposta(base, so_o_proprio)  # marca sob artigo que a base não tem: ninguém que respondia é atingido
    assert not _tira_resposta(base, base)
    alheia = (*base[:4], [*base[4], Issue("UNCERTAIN_CONTINUATION", "art38", "x", blocking_scope="provision")], *base[5:])
    assert _tira_resposta(base, alheia)  # o próprio art. 38 respondia
    # e o critério é o mesmo da fachada: com a marca no inciso, o caput do art. 2º fica bloqueado
    doc = parse_planalto(_pagina(corpo, ART38), base_url=URL)
    doc.issues.append(marca)
    assert _provision_blocking_issues(doc, "art2") and _provision_blocking_issues(doc, "art2.inc1") == [] and _provision_blocking_issues(doc, "art2.inc2") == []
