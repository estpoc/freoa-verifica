"""Inciso de rótulo sem separador ENTRE dois incisos de rótulo regular é lido como inciso próprio.

Os trechos vêm de capturas reais: a CF do Novo Portal da Legislação (`cf88_portal_novo_20261120.html`, arts. 20, 52, 93, 95, 103-B e 114) e os
contraexemplos achados em medição de atos reais (Decreto 10.209/2020, Decreto 11.353/2023, Decreto 92.796/1986). Nada de flag setada à mão.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from freoa_verifica import derivados
from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica

FIX = Path(__file__).parent / "fixtures"
URL_CF_PORTAL_NOVO = "https://portaldalegislacao.presidencia.gov.br/ccivil_03/constituicao/constituicaocompilado.htm"
CF_KEY = WorkKey("federal", "constituicao", "1988", 1988)
LEI8 = WorkKey("federal", "lei", "8", 2000)
URL_LEI8 = "https://www.planalto.gov.br/ccivil_03/leis/l8.htm"
MARCA, LIDO = "ROTULO_SEM_SEPARADOR", "INCISO_LIDO_ENTRE_VIZINHOS"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")


def _lei(*corpo, titulo="LEI No 8, DE 1 DE JANEIRO DE 2000"):
    return f"<html><head></head><body><p>{titulo}</p>{''.join(corpo)}</body></html>"


def _ler(*corpo):
    return parse_planalto(_lei(*corpo), base_url=URL_LEI8)


def _textos(doc):
    return {p.path: [(r.struck, r.text) for r in p.redactions] for p in doc.provisions}


def _issues(doc, codigo):
    return [(i.path, i.blocking_scope) for i in doc.issues if i.code == codigo]


def _indexar(svc, key, corpo: bytes, url, codec="utf-8"):
    modelo = parse_planalto(corpo.decode(codec), base_url=url)
    return svc.indexar_obra(source_id="planalto", work_key=key, document=modelo, body=corpo, url=url, label="obra",
                            fetched_at="2026-01-01T00:00:00+00:00", content_type=f"text/html; charset={codec}")


ARTIGO = "<p>Art. 1º São competências:</p>"
SANDUICHE = ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios;</p><p>III - julgar.</p>"


# --------------------------------------------------------------------------- a CF real do Novo Portal da Legislação

@pytest.fixture(scope="module")
def cf_portal_novo():
    return parse_planalto((FIX / "cf88_portal_novo_20261120.html").read_bytes(), base_url=URL_CF_PORTAL_NOVO)


def test_cf_portal_novo_art52_inciso_ii_sem_travessao_e_lido_e_o_inciso_i_fica_so_com_o_seu_texto(cf_portal_novo):
    textos = _textos(cf_portal_novo)
    (_, i), = textos["art52.inc1"]
    (riscada, ii), = textos["art52.inc2"]
    assert i.startswith("processar e julgar o Presidente e o Vice-Presidente da República") and i.endswith("conexos com aqueles;")
    assert "Ministros do Supremo" not in i
    assert not riscada and ii.startswith("processar e julgar os Ministros do Supremo Tribunal Federal") and ii.endswith("crimes de responsabilidade;")
    prov = {p.path: p for p in cf_portal_novo.provisions}
    assert prov["art52.inc2"].label == "Inciso II"
    # cada nota de redação fica no seu inciso (antes a da EC 45 ia para o inciso I)
    assert [a.act_ref for a in prov["art52.inc1"].redactions[0].annotations] == ["Emenda Constitucional no 23, de 1999"]
    assert [a.act_ref for a in prov["art52.inc2"].redactions[0].annotations] == ["Emenda Constitucional no 45, de 2004"]


def test_cf_portal_novo_os_tres_casos_entre_vizinhos_e_so_eles(cf_portal_novo):
    textos = _textos(cf_portal_novo)
    assert textos["art20.inc4"][0][1].startswith("as ilhas fluviais e lacustres nas zonas limítrofes com outros países;")
    assert textos["art20.inc3"][0][1].endswith("os terrenos marginais e as praias fluviais;")
    assert textos["art93.inc7"] == [(False, "o juiz titular residirá na respectiva comarca, salvo autorização do tribunal;")]
    assert _issues(cf_portal_novo, LIDO) == [("art20.inc4", None), ("art52.inc2", None), ("art93.inc7", None)]  # informativa, sem bloqueio
    marcados = {caminho for caminho, _ in _issues(cf_portal_novo, MARCA)}
    assert not marcados & {"art20.inc3", "art20.inc4", "art52.inc1", "art52.inc2", "art93.inc6", "art93.inc7"}
    assert len(_issues(cf_portal_novo, MARCA)) == 63  # eram 66: os outros blocos não têm os DOIS vizinhos rotulados e seguem marcados


@pytest.mark.parametrize("ausente, receptor", [
    ("art103-B.inc2", "art103-B.inc1"),            # "II um Ministro do STJ" seguido de "III um Ministro do TST": o seguinte não tem rótulo regular
    ("art114.inc1", "art114"),                      # lista inteira sem travessão desde o inciso I: não há inciso anterior rotulado
    ("art95.parunico.inc4", "art95.parunico.inc3"),  # "IV receber" seguido de "V exercer": idem
    ("art93.inc3", "art93.inc2"),                   # "III o acesso" vem depois da alínea e) do inciso II, não do inciso II
    ("art93.inc9", "art93.inc8-B"),                 # "IX todos os julgamentos" vem depois do inciso VIII-B (rótulo com letra)
])
def test_cf_portal_novo_sem_os_dois_vizinhos_rotulados_nada_muda(cf_portal_novo, ausente, receptor):
    assert ausente not in _textos(cf_portal_novo)
    assert (receptor, "provision") in _issues(cf_portal_novo, MARCA)


def test_cf_portal_novo_consultas_do_sintoma_respondem(tmp_path):
    corpo = (FIX / "cf88_portal_novo_20261120.html").read_bytes()
    with Verifica(tmp_path) as svc:
        _indexar(svc, CF_KEY, corpo, URL_CF_PORTAL_NOVO)
        i = svc.verificar_citacao("art. 52, I, da Constituição Federal de 1988",
                                  trecho="processar e julgar o Presidente e o Vice-Presidente da República nos crimes de responsabilidade")
        assert i["text"]["status"] == "verified", i
        ii = svc.verificar_citacao("art. 52, II, da Constituição Federal de 1988",
                                   trecho="processar e julgar os Ministros do Supremo Tribunal Federal")
        assert ii["identity"]["status"] == "verified" and ii["text"]["status"] == "verified", ii
        # o texto do inciso II não confirma o inciso I (o defeito do 1.2.4 que a marca `ROTULO_SEM_SEPARADOR` escondia)
        trocado = svc.verificar_citacao("art. 52, I, da Constituição Federal de 1988",
                                        trecho="processar e julgar os Ministros do Supremo Tribunal Federal")
        assert trocado["text"]["status"] != "verified", trocado
        iii = svc.verificar_citacao("art. 20, III, da Constituição Federal de 1988", trecho="os terrenos marginais e as praias fluviais;")
        iv = svc.verificar_citacao("art. 20, IV, da Constituição Federal de 1988", trecho="as ilhas fluviais e lacustres nas zonas limítrofes")
        assert iii["text"]["status"] == "verified" and iv["text"]["status"] == "verified", (iii, iv)
        # onde a fonte não corrobora (art. 103-B, II em diante) a resposta continua sem confirmar nem negar
        fora = svc.verificar_citacao("art. 103-B, II, da Constituição Federal de 1988", trecho="um Ministro do Superior Tribunal de Justiça")
        assert fora["text"]["status"] != "verified" and fora["identity"]["status"] != "not_found", fora


# --------------------------------------------------------------------------- a regra em HTML mínimo

def test_inciso_entre_dois_rotulados_vira_inciso_proprio_sem_marca():
    doc = _ler(SANDUICHE)
    assert _textos(doc) == {"art1": [(False, "São competências:")], "art1.inc1": [(False, "fiscalizar;")],
                            "art1.inc2": [(False, "orientar os municípios;")], "art1.inc3": [(False, "julgar.")]}
    assert _issues(doc, MARCA) == [] and _issues(doc, LIDO) == [("art1.inc2", None)]
    assert doc.text.count("II orientar os municípios;") == 1  # o texto extraído guarda o bloco como veio


def test_inciso_entre_vizinhos_dentro_de_paragrafo_e_com_nota():
    doc = _ler("<p>Art. 1º Texto.</p><p>§ 1º Cabe ao órgão:</p><p>IV - instruir; e</p>",
               '<p>V julgar os recursos; <a href="l9.htm#art1">(Incluído pela Lei nº 9, de 2001)</a></p><p>VI - arquivar.</p>')
    textos = _textos(doc)
    assert textos["art1.par1.inc5"] == [(False, "julgar os recursos;")] and textos["art1.par1.inc4"] == [(False, "instruir; e")]
    nota, = next(p for p in doc.provisions if p.path == "art1.par1.inc5").redactions[0].annotations
    assert nota.kind == "incluido" and nota.act_ref == "Lei nº 9, de 2001"


def test_bloco_riscado_entre_vizinhos_entra_como_redacao_riscada():
    doc = _ler(ARTIGO, "<p><del>I - fiscalizar;</del></p><p><del>II orientar os municípios;</del></p><p><del>III - julgar.</del></p>")
    assert _textos(doc)["art1.inc2"] == [(True, "orientar os municípios;")]
    assert _issues(doc, MARCA) == []


NAO_PROMOVE = {
    "sem_o_seguinte_rotulado_fim_da_lista": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios.</p><p>Art. 2º Vale.</p>",
    "sem_o_seguinte_rotulado_paragrafo": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios.</p><p>Parágrafo único. Vale.</p>",
    "seguinte_tambem_sem_travessao": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios;</p><p>III julgar;</p><p>IV - arquivar.</p>",
    "seguinte_pula_numero": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios;</p><p>IV - julgar.</p>",
    "seguinte_com_letra": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios;</p><p>III-A - julgar.</p>",
    "anterior_com_letra": ARTIGO + "<p>I - fiscalizar;</p><p>I-A - instruir;</p><p>II orientar os municípios;</p><p>III - julgar.</p>",
    "anterior_e_alinea": ARTIGO + "<p>I - fiscalizar:</p><p>a) obras;</p><p>II orientar os municípios;</p><p>III - julgar.</p>",
    "sem_inciso_anterior": ARTIGO + "<p>I orientar os municípios;</p><p>II - julgar.</p>",
    "numeral_fora_de_ordem": ARTIGO + "<p>I - fiscalizar;</p><p>IV orientar os municípios;</p><p>V - julgar.</p>",
    "numeral_nao_canonico": ARTIGO + "<p>III - fiscalizar;</p><p>IIII orientar os municípios;</p><p>V - julgar.</p>",
    "palavra_com_maiuscula": ARTIGO + "<p>I - fiscalizar;</p><p>II Guerra Mundial e seus efeitos;</p><p>III - julgar.</p>",
    "inciso_ja_existe": ARTIGO + "<p>II - instruir;</p><p>I - fiscalizar;</p><p>II orientar os municípios;</p><p>III - julgar.</p>",
    "celula_de_quadro": ARTIGO + "<p>I - fiscalizar;</p><table><tr><td><p>II produtos inflamáveis;</p></td></tr></table><p>III - julgar.</p>",
    "formulario": ARTIGO + "<p>I - fiscalizar;</p><form><p>II nome completo do requerente;</p></form><p>III - julgar.</p>",
    "seguinte_em_quadro": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios;</p><table><tr><td><p>III - julgar.</p></td></tr></table>",
    "fonte_orfa": ARTIGO + "<p>I - fiscalizar;</p><font>II orientar os municípios;</font><p>III - julgar.</p>",
    "aspas_de_abertura": ARTIGO + "<p>I - fiscalizar;</p><p>“II orientar os municípios;</p><p>III - julgar.</p>",
    "bloco_com_rasura_parcial": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar <del>os municípios</del> os Estados;</p><p>III - julgar.</p>",
    "segundo_dispositivo_no_bloco": ARTIGO + "<p>I - fiscalizar;</p><p>II orientar os municípios; II-A - instruir;</p><p>III - julgar.</p>",
    "so_o_numeral_e_a_nota": ARTIGO + '<p>I - fiscalizar;</p><p>II <a href="l9.htm#art2">(Revogado pela Lei nº 9, de 2001)</a> e demais</p><p>III - julgar.</p>',
    "texto_solto_entre_os_dois": ARTIGO + "<p>I - fiscalizar;</p><p>Observado o regulamento em vigor na data.</p><p>II orientar os municípios;</p><p>III - julgar.</p>",
}


def test_decreto_10209_remissao_partida_pelo_paragrafo_nao_vira_inciso():
    """Decreto 10.209/2020, art. 3º (captura do portal novo): o inciso I está partido em dois <p> bem antes da remissão "inciso II do § 1º"; o
    inciso II de verdade vem depois, rotulado. O bloco "II do § 1º ..." segue o inciso I e NÃO é o inciso II."""
    real = ('<p><span class="rotulo">Art. 3º</span> Os dados e as informações sob sigilo fiscal poderão ser compartilhados pelos órgãos do '
            'Ministério da Economia com a Controladoria-Geral da União, mediante instrumento próprio, nas seguintes hipóteses: </p>'
            '<p><span class="rotulo">I -</span> por solicitação direta, conforme o previsto no inciso </p>'
            '<p>II do <a href="../../../leis/l5172.htm#art198§1">§ 1º do art. 198 da Lei nº 5.172, de 1966 - Código Tributário Nacional</a>, '
            'quando existir interesse da administração pública; e</p>'
            '<p><span class="rotulo">II -</span> por intercâmbio, conforme o previsto no § 2º do art. 198 da Lei nº 5.172, de 1966.</p>')
    doc = _ler(real)
    assert _issues(doc, LIDO) == [] and _textos(doc)["art3.inc2"] == [(False, "por intercâmbio, conforme o previsto no § 2o do art. 198 da Lei no 5.172, de 1966.")]
    # variante sem o inciso II de verdade (seguido do III): o inciso anterior não terminou a frase, então o bloco continua não sendo inciso
    sem_ii = real.replace('<span class="rotulo">II -</span> por intercâmbio', '<span class="rotulo">III -</span> por intercâmbio')
    doc = _ler(sem_ii)
    assert _issues(doc, LIDO) == [] and "art3.inc2" not in _textos(doc)
    assert ("art3.inc1", "provision") in _issues(doc, MARCA)


def test_decreto_11353_inciso_revogado_so_com_notas_nao_ganha_texto():
    """Decreto 11.353/2023 (captura do portal novo): "X (Revogado pelo Decreto nº 11.869, de 2023) Vigência" entre o IX e o XI rotulados. Tiradas as
    notas sobra "X Vigência": não é texto de inciso."""
    doc = _ler('<p>Art. 8º Compete à Assessoria:</p><p><span class="rotulo">IX -</span> disponibilizar informações gerenciais;</p>'
               '<p> X <a href="d11869.htm#art5">(Revogado pelo Decreto nº 11.869, de 2023)</a> <a href="d11869.htm#art6">Vigência</a></p>'
               '<p><span class="rotulo">XI -</span> apoiar a estruturação de processos.</p>')
    assert _issues(doc, LIDO) == [] and "art8.inc10" not in _textos(doc)


def test_consulta_ao_inciso_lido_e_ao_vizinho(tmp_path):
    with Verifica(tmp_path) as svc:
        rw = _indexar(svc, LEI8, _lei(SANDUICHE).encode("utf-8"), URL_LEI8)
        assert "art1.inc2" in {p.path for p in rw.document.provisions}
        i = svc.verificar_citacao("art. 1º, I, da Lei 8/2000", trecho="fiscalizar;")
        ii = svc.verificar_citacao("art. 1º, II, da Lei 8/2000", trecho="orientar os municípios;")
        assert i["text"]["status"] == "verified" and ii["text"]["status"] == "verified", (i, ii)
        trocado = svc.verificar_citacao("art. 1º, I, da Lei 8/2000", trecho="orientar os municípios;")
        assert trocado["text"]["status"] != "verified", trocado
        # sem marca no escopo, o inciso que não existe volta a ser negado (antes: ESTRUTURA_INCOMPLETA)
        nao_existe = svc.verificar_citacao("art. 1º, IX, da Lei 8/2000", trecho="qualquer coisa")
        assert nao_existe["identity"]["status"] == "not_found", nao_existe
