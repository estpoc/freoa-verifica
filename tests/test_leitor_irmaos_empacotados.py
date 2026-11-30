"""Dispositivos irmãos que o Novo Portal da Legislação junta num só parágrafo voltam a ser lidos um a um.

Lei 6.404/1976 no portal: o art. 137, III, traz "a) ...; b) redução do dividendo obrigatório; ou c) participação em grupo de sociedades;" num
só `<p>`, cada alínea na sua linha do fonte e rótulo só na primeira. O leitor servia a alínea a) com o texto de b) e c), que não existiam; por
causa dessas quatro alíneas a captura do portal perdia para a antiga e a Lei das S.A. inteira respondia `CAPTURA_DESATUALIZADA`."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest

from freoa_verifica.parsers.planalto import parse_planalto

FIX = Path(__file__).parent / "fixtures"
URL = "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l6404compilada.htm"
NOTA = '<a href="leis_2001/l10303.htm#art2">(Incluída pela Lei nº 10.303, de 2001)</a>'
# trecho real da Lei 6.404/1976 no portal (art. 137, III)
ART137 = ('<p id="art137"><span class="rotulo">Art. 137.</span> A aprovação das matérias previstas no art. 136 dá ao acionista dissidente o direito de '
          'retirar-se da companhia, observadas as seguintes normas:</p>'
          '<p><span class="rotulo">        III -</span> no caso do inciso IX do art. 136, somente haverá direito de\nretirada se a cisão implicar:</p>'
          '<p class="sem-recuo">\n<i>\n</i><span class="rotulo">        a)</span><i> </i>mudança do objeto social, salvo quando o patrimônio\ncindido for vertido '
          'para sociedade cuja atividade preponderante coincida com a decorrente\ndo objeto social da sociedade cindida;       ' + NOTA + '\n<i>\n</i>        '
          'b) redução do dividendo obrigatório; ou         ' + NOTA + '\n<i>\n</i>        c) participação em grupo de sociedades;        ' + NOTA + '</p>'
          '<p><span class="rotulo">        IV -</span> o reembolso da ação deve ser reclamado à companhia no prazo de 30 (trinta) dias.</p>')
FIM = '<p id="art138"><span class="rotulo">Art. 138.</span> Esta Lei entra em vigor na data de sua publicação.</p>'


def _pagina(*corpo: str, portal: bool = True) -> str:
    meta = '<meta name="sagitario:tipo" content="LEI">' if portal else ""
    return (f'<html><head>{meta}</head><body><main id="conteudo"><h1 class="epigrafe">LEI Nº 6.404, DE 15 DE DEZEMBRO DE 1976</h1>'
            '<div class="ementa"><p class="sem-recuo">Dispõe sobre as Sociedades por Ações.</p></div><div class="texto"><section>'
            '<p>O PRESIDENTE DA REPÚBLICA Faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:</p>'
            '<p id="art1"><span class="rotulo">Art. 1º</span> A companhia terá o capital dividido em ações.</p>' + "".join(corpo) + '</section></div></main></body></html>')


def _vivos(doc):
    return {p.path: [r.text for r in p.redactions if not r.struck] for p in doc.provisions}


def test_incisos_e_paragrafos_empacotados_tambem_se_separam():
    incisos = ('<p id="art2"><span class="rotulo">Art. 2º</span> Integram a estrutura:</p><p><span class="rotulo">I -</span> Chefia;\n  II - Diretoria do Serviço '
               'Militar;\n  III - Diretoria de Ensino.</p>')
    paragrafos = ('<p id="art3"><span class="rotulo">Art. 3º</span> O treinamento é obrigatório.</p><p><span class="rotulo">§ 1º</span> O treinamento terá carga '
                  'horária mínima.\n  § 2º A carga horária poderá ser reduzida. ' + NOTA + '\n  § 3º (VETADO).</p>')
    t = _vivos(parse_planalto(_pagina(incisos, paragrafos, FIM), base_url=URL))
    assert (t["art2.inc1"], t["art2.inc2"], t["art2.inc3"]) == (["Chefia;"], ["Diretoria do Serviço Militar;"], ["Diretoria de Ensino."])
    assert (t["art3.par1"], t["art3.par2"]) == (["O treinamento terá carga horária mínima."], ["A carga horária poderá ser reduzida."])
    assert "art3.par3" in t


# --- a normalização não pode criar colisão de estrutura ------------------------------------------------------------------------


def test_colisao_que_ja_existia_sem_a_regra_nao_impede_a_regra():
    """Decreto 9.711/2019: o inciso com redações concorrentes já era marcado sob o artigo falso; a junção só o devolve ao artigo certo."""
    corpo = ('<p id="art8"><span class="rotulo">Art. 8º</span> O Ministro poderá remanejar os limites, observado o disposto no</p>'
             '<p class="sem-recuo"><a href="constituicao.htm#adctart107"><span class="rotulo">art. 107</span> do Ato das Disposições Constitucionais Transitórias</a>:</p>'
             '<p><span class="rotulo">I -</span> ampliar os limites do Anexo II;</p><p><span class="rotulo">II -</span> ampliar o cronograma do Anexo XIII;</p>'
             '<p><span class="rotulo">II -</span> ampliar o cronograma do Anexo XIII à conta de redução;</p>')
    t = _vivos(parse_planalto(_pagina(corpo, FIM), base_url=URL))
    assert t["art8"] == ["O Ministro poderá remanejar os limites, observado o disposto no art. 107 do Ato das Disposições Constitucionais Transitórias:"]
    assert "art107" not in t and "art8.inc1" in t and "art8.inc2" in t


