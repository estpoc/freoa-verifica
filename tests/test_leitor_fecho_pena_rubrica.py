"""Fecho do ato, linha de pena e rubrica deixam de marcar `UNCERTAIN_CONTINUATION` no dispositivo anterior.

Capturas reais do repositório (CF e CDC do Novo Portal da Legislação, Código Civil e Lei 6.404 do Planalto) e trechos reais achados em
medição de atos reais (Código Penal art. 121, CTB art. 162, Lei 12.838/2013 art. 18, Decreto 519/1962, Lei 14.478/2022, Lei 8.212/1991).
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.html_devices import _ancora_de_fecho
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica

FIX = Path(__file__).parent / "fixtures"
URL = "https://www.planalto.gov.br/ccivil_03/leis/l8.htm"
INCERTA = "UNCERTAIN_CONTINUATION"
DATA = "<p>Brasília, 10 de janeiro de 2002; 181º da Independência e 114º da República.</p>"
DOU = "<p>Este texto não substitui o publicado no DOU de 11.1.2002</p>"
# as regras só valem em texto comprovadamente do próprio ato, e corpo que não começa no art. 1º não se prova (trechos reais
# de meio de lei levam este art. 1º na frente)
ART1 = "<p>Art. 1º Esta Lei dispõe sobre a matéria.</p>"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")


def _lei(*corpo, titulo="LEI No 8, DE 1 DE JANEIRO DE 2000"):
    return f"<html><head></head><body><p>{titulo}</p>{''.join(corpo)}</body></html>"


def _ler(*corpo):
    return parse_planalto(_lei(*corpo), base_url=URL)


def _textos(doc):
    return {p.path: [(r.struck, r.text) for r in p.redactions] for p in doc.provisions}


def _marcados(doc, codigo=INCERTA):
    return sorted({i.path for i in doc.issues if i.code == codigo})


def _editoriais(doc, kind="editorial"):
    return [b.text for b in doc.editorial_blocks if b.kind == kind]


CAPTURAS = {
    "cf_portal_novo": ("cf88_portal_novo_20261120.html", "https://portaldalegislacao.presidencia.gov.br/ccivil_03/constituicao/constituicaocompilado.htm"),
    "cdc_portal_novo": ("portal_novo/l8078compilado.htm", "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l8078compilado.htm"),
    "lsa_portal_novo": ("portal_novo/l6404compilada.htm", "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l6404compilada.htm"),
    "l14133_portal_novo": ("portal_novo/l14133.htm", "https://portaldalegislacao.presidencia.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm"),
    "cc_planalto": ("planalto_lei_10406_2002.html", "https://www.planalto.gov.br/ccivil_03/leis/2002/l10406compilada.htm"),
    "lsa_planalto": ("planalto_lei_6404_1976.html", "https://www.planalto.gov.br/ccivil_03/leis/l6404compilada.htm"),
    "cf_planalto": ("cf88_planalto_20261018.html", "https://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm"),
}


# --------------------------------------------------------------------------- capturas reais: o último artigo e o que não pode mudar

# o texto INTEIRO esperado do último artigo (comparar só o fim deixava passar texto alheio no começo do bloco)
ULTIMO_ARTIGO = [
    ("cf_portal_novo", "art250", "Com o objetivo de assegurar recursos para o pagamento dos benefícios concedidos pelo regime geral de previdência "
     "social, em adição aos recursos de sua arrecadação, a União poderá constituir fundo integrado por bens, direitos e ativos de qualquer "
     "natureza, mediante lei que disporá sobre a natureza e administração desse fundo."),
    ("cdc_portal_novo", "art119", "Revogam-se as disposições em contrário."),
    ("lsa_portal_novo", "art300", "Ficam revogados o Decreto-Lei n. 2.627, de 26 de setembro de 1940, com exceção dos artigos 59 a 73, e demais "
     "disposições em contrário."),
    ("l14133_portal_novo", "art194", "Esta Lei entra em vigor na data de sua publicação."),
    ("cc_planalto", "art2046", "Todas as remissões, em diplomas legislativos, aos Códigos referidos no artigo antecedente, consideram-se "
     "feitas às disposições correspondentes deste Código."),
    ("lsa_planalto", "art300", "Ficam revogados o Decreto-Lei n. 2.627, de 26 de setembro de 1940, com exceção dos artigos 59 a 73, e demais "
     "disposições em contrário."),
]


def test_o_teste_do_ultimo_artigo_acusa_texto_alheio_no_comeco_do_bloco():
    """A mutação da revisão: "Art. 195. Texto de outro artigo." inserido no começo do bloco do art. 194 da Lei 14.133. O artigo não pode
    sair com a frase (o bloco deixa de ser só dele e a marca fica), e a comparação do texto inteiro acusaria se saísse."""
    arquivo, url = CAPTURAS["l14133_portal_novo"]
    corpo = (FIX / arquivo).read_bytes().decode("utf-8")
    alvo = "Esta Lei entra em vigor na data de sua publicação."
    assert corpo.count(alvo) == 1
    mutado = parse_planalto(corpo.replace(alvo, "Art. 195. Texto de outro artigo. " + alvo).encode("utf-8"), base_url=url)
    assert mutado.provision("art194").current_text().startswith("Art. 195. Texto de outro artigo.")  # o texto do bloco já não é só dele
    assert "art194" in _sem_leitura(mutado)  # e por isso a marca fica: o artigo não responde
    assert mutado.provision("art194").current_text() != alvo  # a asserção do teste acima (texto inteiro) falharia nesta captura


def test_consultas_ao_ultimo_artigo_respondem(tmp_path):
    corpo = (FIX / "portal_novo" / "l8078compilado.htm").read_bytes()
    url = CAPTURAS["cdc_portal_novo"][1]
    with Verifica(tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "lei", "8078", 1990), document=parse_planalto(corpo, base_url=url),
                         body=corpo, url=url, label="CDC", fetched_at="2026-01-01T00:00:00+00:00", content_type="text/html; charset=utf-8")
        ultimo = svc.verificar_citacao("art. 119 do Código de Defesa do Consumidor", trecho="Revogam-se as disposições em contrário.")
        assert ultimo["text"]["status"] == "verified", ultimo
        assinatura = svc.verificar_citacao("art. 119 do Código de Defesa do Consumidor", trecho="FERNANDO COLLOR")
        assert assinatura["text"]["status"] != "verified", assinatura
        pena = svc.verificar_citacao("art. 67 do Código de Defesa do Consumidor", trecho="Pena Detenção de três meses a um ano e multa.")
        assert pena["text"]["status"] == "verified", pena


# --------------------------------------------------------------------------- 1. fecho

ARTS = "<p>Art. 1º Fica criado o órgão.</p><p>Art. 2º Esta Lei entra em vigor na data de sua publicação.</p>"
ASSINATURAS = "<p>FERNANDO HENRIQUE CARDOSO</p><p>Aloysio Nunes Ferreira Filho</p>"


@pytest.mark.parametrize("linha, forca", [
    ("Brasília, 10 de janeiro de 2002; 181o da Independência e 114o da República.", "forte"),
    ("Rio de Janeiro, 7 de dezembro de 1940; 119o da Independência e 52o da República.", "forte"),
    ("Brasília, em 18 de janeiro de 1962; 141o da Independência e 74o da República.", "forte"),
    ("Brasília 29 de janeiro de 1999; 178o da Independência e 111o da República.", "forte"),
    ("Capital Federal, 15 de novembro de 1890, 2o da Republica.", "forte"),
    ("Este texto não substitui o publicado no DOU de 11.1.2002", "forte"),
    ("Brasília, 5 de outubro de 1988.", "fraca"),
    ("Senado Federal, em 22 de outubro de 1953.", "fraca"),
    ("Câmara Municipal de São Paulo, 25 de agosto de 2016.", "fraca"),
    # texto de dispositivo que termina com data nunca é âncora (Lei 12.838/2013, art. 18, II, e variações)
    ("II - em relação aos demais dispositivos, a partir de 1o de março de 2013.", None),
    ("em relação aos demais dispositivos, a partir de 1o de março de 2013.", None),
    ("Esta Lei entra em vigor em 1o de janeiro de 2003.", None),
    ("Produzindo efeitos a partir de 1o de março de 2013.", None),
    ("O prazo termina em Brasília, 5 de maio de 2020.", None),
    ("Feito em Brasília, em 5 de maio de 1990, em dois exemplares.", None),
    ("Art. 2o Brasília, 5 de maio de 2020.", None),
])
def test_ancoras_de_fecho(linha, forca):
    from lxml import html as lhtml

    assert _ancora_de_fecho(lhtml.fromstring(f"<p>{linha}</p>"), linha) == forca


def test_lei_12838_inciso_final_que_termina_com_data_continua_inciso():
    """Lei 12.838/2013, art. 18 (captura do portal novo): o último inciso termina com "a partir de 1º de março de 2013."."""
    doc = _ler(ART1, '<p id="art18"><span class="rotulo">Art. 18.</span> Esta Lei entra em vigor na data de sua publicação, produzindo efeitos:</p>'
               '<p><span class="rotulo">I -</span> em relação aos arts. 1º a 9º e 17, a partir de 1º de janeiro de 2014; e</p>'
               '<p><span class="rotulo">II -</span> em relação aos demais dispositivos, a partir de 1º de março de 2013.</p>',
               '<p class="data-assinatura">Brasília, 9 de julho de 2013; 192º da Independência e 125º da República.</p>',
               '<p class="assinatura chefe">DILMA ROUSSEFF<br/><i>Guido Mantega</i></p>'
               '<p class="sem-recuo dou">Este texto não substitui o publicado no DOU de 10.7.2013</p>')
    assert _textos(doc)["art18.inc2"] == [(False, "em relação aos demais dispositivos, a partir de 1o de março de 2013.")]
    assert doc.issues == [] and _editoriais(doc)[0].startswith("Brasília, 9 de julho de 2013")


def test_decreto_519_footer_que_embrulha_o_corpo_nao_engole_o_ultimo_artigo():
    """Decreto 519/1962 (captura do portal novo): um <footer> sem classe embrulha do preâmbulo às assinaturas. Só `footer.rodape` é rodapé."""
    doc = _ler("<footer><p>O PRESIDENTE DO CONSELHO DE MINISTROS decreta:</p>", ARTS,
               '<p class="data-assinatura">Brasília, em 18 de janeiro de 1962; 141º da Independência e 74º da República.</p>'
               '<p class="dou assinatura chefe">TANCREDO NEVES</p></footer>',
               '<footer class="rodape"><div><p>Presidência da República — Acervo de legislação</p><p>Documento de origem: dcm0519.htm</p></div></footer>')
    assert sorted(_textos(doc)) == ["art1", "art2"] and doc.issues == []
    assert _editoriais(doc)[-2:] == ["Presidência da República — Acervo de legislação", "Documento de origem: dcm0519.htm"]


# --------------------------------------------------------------------------- 2. linha de pena

CP_121 = (  # Código Penal, art. 121 (captura do portal novo), encurtado nos incisos
    '<p class="sem-recuo"><b>Homicídio simples </b></p><p id="art121"><span class="rotulo">Art. 121.</span> Matar alguem: </p>'
    "<p>Pena - reclusão, de seis a vinte anos.</p><p>Caso de diminuição de pena </p>"
    '<p><span class="rotulo">§ 1º</span> Se o agente comete o crime impelido por motivo de relevante valor social ou moral, o juiz pode '
    "reduzir a pena de um sexto a um terço. </p><p>Homicídio qualificado </p>"
    '<p><span class="rotulo">§ 2°</span> Se o homicídio é cometido: </p>'
    '<p><span class="rotulo">I -</span> mediante paga ou promessa de recompensa, ou por outro motivo torpe; </p>'
    '<p><span class="rotulo">V -</span> para assegurar a execução, a ocultação, a impunidade ou vantagem de outro crime:</p>'
    "<p>Pena - reclusão, de doze a trinta anos. </p>"
    '<p><b>Feminicídio </b><a href="l13104.htm#art1">(Incluído pela Lei nº 13.104, de 2015)</a></p>'
    '<p><span class="rotulo">VI -</span> <a href="l14994.htm#art9">(Revogado pela Lei nº 14.994, de 2024)</a></p>'
    '<p><span class="rotulo">X -</span> nas dependências de instituição de ensino: <a href="l15159.htm#art2">(Incluído pela Lei nº 15.159, de 2025)</a></p>'
    "<p>Pena - reclusão, de doze a trinta anos.</p><p>Homicídio culposo </p>"
    '<p><span class="rotulo">§ 3º</span> Se o homicídio é culposo: </p><p>Pena - detenção, de um a três anos.</p>'
    "<p>Aumento de pena </p>"
    '<p><span class="rotulo">§ 4º</span> No homicídio culposo, a pena é aumentada de 1/3 (um terço).</p>')


def test_o_span_do_dispositivo_cobre_a_linha_de_pena_no_texto_extraido():
    doc = _ler("<p>Art. 1º Matar alguem:</p><p>Pena - reclusão, de seis a vinte anos.</p><p>Art. 2º Vale.</p>")
    a, b = doc.provision("art1").redactions[0].span
    assert doc.text[a:b] == "Art. 1o Matar alguem:\nPena - reclusão, de seis a vinte anos."


def test_ctb_art_162_infracao_penalidade_e_medida_entram_no_inciso():
    """Lei 9.503/1997, art. 162 (captura do portal novo)."""
    doc = _ler(ART1, '<p id="art162"><span class="rotulo">Art. 162.</span> Dirigir veículo:</p>'
               '<p><span class="rotulo">I -</span> sem possuir Carteira Nacional de Habilitação, Permissão para Dirigir ou Autorização para Conduzir Ciclomotor:</p>'
               "<p>Infração - gravíssima;</p><p>Penalidade - multa (três vezes);</p>"
               "<p>Medida administrativa - retenção do veículo até a apresentação de condutor habilitado;</p>"
               '<p><span class="rotulo">II -</span> com Carteira Nacional de Habilitação cassada ou com suspensão do direito de dirigir:</p>'
               "<p>Infração - gravíssima;</p><p>Penalidade - multa (três vezes);</p>")
    t = {k: v[0][1] for k, v in _textos(doc).items()}
    assert t["art162.inc1"].endswith("Ciclomotor: Infração - gravíssima; Penalidade - multa (três vezes); Medida administrativa - retenção do "
                                     "veículo até a apresentação de condutor habilitado;")
    assert t["art162.inc2"].endswith("direito de dirigir: Infração - gravíssima; Penalidade - multa (três vezes);")
    assert t["art162"] == "Dirigir veículo:" and doc.issues == []


def test_pena_riscada_e_pena_nova():
    velha, nova = "<p><del>Pena - detenção, de um a seis meses, ou multa.</del></p>", "<p>Pena - detenção, de 6 (seis) meses a 2 (dois) anos, ou multa.</p>"
    doc = _ler("<p>Art. 1º Construir obra poluidora sem licença:</p>", velha, nova, "<p>Art. 2º Vale.</p>")
    assert _textos(doc)["art1"] == [(False, "Construir obra poluidora sem licença: Pena - detenção, de 6 (seis) meses a 2 (dois) anos, ou multa.")]
    assert doc.issues == [] and _editoriais(doc) == ["Pena - detenção, de um a seis meses, ou multa."]  # a substituída não entra no texto vigente
    todo = _ler("<p><del>Art. 1º Construir obra:</del></p>", velha, "<p>Art. 1º Construir obra poluidora:</p>", nova)
    assert _textos(todo)["art1"] == [(True, "Construir obra: Pena - detenção, de um a seis meses, ou multa."),
                                     (False, "Construir obra poluidora: Pena - detenção, de 6 (seis) meses a 2 (dois) anos, ou multa.")]


NAO_E_PENA_DO_ANTERIOR = {
    "pena_vigente_depois_de_dispositivo_riscado": "<p><del>Art. 1º Matar:</del></p><p>Pena - reclusão, de dez a vinte anos.</p>",
    "pena_depois_de_texto_solto": "<p>Art. 1º Matar:</p><p>Observado o disposto no regulamento em vigor.</p><p>Pena - reclusão, de dez a vinte anos.</p>",
    "pena_em_quadro": "<p>Art. 1º Matar:</p><table><tr><td><p>Pena - reclusão, de dez a vinte anos.</p></td></tr></table>",
    "pena_sem_especie": "<p>Art. 1º Usar o documento falso:</p><p>Pena - a cominada à falsificação ou à alteração.</p>",
    "pena_com_fecho_de_citacao": "<p>Art. 1º Matar:</p><p>Pena - reclusão, de dez a vinte anos.” (NR)</p>",
    "prosa_que_comeca_por_pena": "<p>Art. 1º Matar:</p><p>Pena que não seja superior a dois anos admite transação.</p>",
    # ato alterador: o art. 171-A é do Código Penal, citado; a linha de pena pode ser do texto citado (Lei 14.478/2022)
    "artigo_aberto_por_aspas": '<p>Art. 1º Esta Lei dispõe sobre ativos.</p><p>“Art. 171-A. Organizar carteira com o fim de obter vantagem:</p>'
                               "<p>Pena - reclusão, de 4 (quatro) a 8 (oito) anos, e multa.</p>",
    "artigo_fora_da_numeracao_em_ato_que_hospeda_citacao":
        "<p>Art. 1º O Código Penal passa a vigorar acrescido do seguinte art. 171-A:</p><p>Fraude com ativos virtuais</p>"
        "<p>Art. 171-A. Organizar carteira com o fim de obter vantagem:</p><p>Pena - reclusão, de 4 (quatro) a 8 (oito) anos, e multa.</p>",
}


def test_duas_penas_vigentes_diferentes_para_o_mesmo_dispositivo_mantem_a_marca():
    doc = _ler("<p>Art. 1º Matar:</p><p>Pena - reclusão, de dez a vinte anos.</p><p>Pena - reclusão, de doze a trinta anos.</p><p>Art. 2º Vale.</p>")
    assert _textos(doc)["art1"] == [(False, "Matar: Pena - reclusão, de dez a vinte anos.")]
    assert _marcados(doc) == ["art1"]  # a fonte está ambígua: o dispositivo continua `unknown`
    igual = _ler("<p>Art. 1º Matar:</p><p>Pena - reclusão, de dez a vinte anos.</p><p>Pena - reclusão, de dez a vinte anos.</p><p>Art. 2º Vale.</p>")
    assert _textos(igual)["art1"] == [(False, "Matar: Pena - reclusão, de dez a vinte anos.")] and igual.issues == []  # repetição não duplica


def test_ato_alterador_volta_a_ter_a_regra_no_artigo_seguinte_da_propria_numeracao():
    """Estatuto da Pessoa Idosa (Lei 10.741/2003): o art. 53 altera outra lei; os crimes começam no art. 96, na numeração do próprio ato."""
    doc = _ler("<p>Art. 1º A Lei nº 8.842, de 1994, passa a vigorar com a seguinte redação:</p><p>“Art. 7º Compete aos Conselhos a supervisão.” (NR)</p>"
               "<p>Art. 2º Discriminar pessoa idosa, impedindo ou dificultando seu acesso a operações bancárias:</p>"
               "<p>Pena – reclusão de 6 (seis) meses a 1 (um) ano e multa.</p><p>Art. 3º Esta Lei entra em vigor em 90 dias.</p>")
    assert doc.provision("art2").current_text().endswith("operações bancárias: Pena – reclusão de 6 (seis) meses a 1 (um) ano e multa.")
    assert _marcados(doc) == []


# --------------------------------------------------------------------------- 3. rubrica


NAO_E_RUBRICA = {
    # o dispositivo anterior anuncia algo ou não terminou a frase: a linha pode ser dele
    "anterior_termina_em_dois_pontos": "<p>Art. 1º O valor devido será:</p><p>Cem reais por hectare</p><p>Art. 2º Vale.</p>",
    "anterior_sem_pontuacao_final": "<p>Art. 1º Aplicam-se os valores do</p><p>Anexo desta Lei</p><p>Art. 2º Vale.</p>",
    # antes de inciso ou alínea a linha pode ser subitem do inciso anterior (CP art. 121, § 2º, VIII, fica marcado)
    "seguinte_e_inciso": "<p>Art. 1º Integram o Conselho:</p><p>I - o Ministério da Fazenda;</p><p>Secretaria da Receita Federal</p><p>II - o Banco Central.</p>",
    "com_digitos": "<p>Art. 1º O contrato será escrito.</p><p>Total de 5 unidades</p><p>Art. 2º Vale.</p>",
    "com_pontuacao_final": "<p>Art. 1º O contrato será escrito.</p><p>Vale o que as partes ajustarem.</p><p>Art. 2º Vale.</p>",
    "rotulo_quebrado": "<p>Art. 1º Compete ao órgão.</p><p>Il -</p><p>§ 1º Vale.</p>",
    "nota_entre_parenteses": "<p>Art. 1º O contrato será escrito.</p><p>(Regulamento)</p><p>Art. 2º Vale.</p>",
    "em_quadro": "<p>Art. 1º O contrato será escrito.</p><table><tr><td><p>Juros de mora</p></td></tr></table><p>Art. 2º Vale.</p>",
    "seguinte_abre_aspas": "<p>Art. 1º O contrato será escrito.</p><p>Juros de mora</p><p>“Art. 2º Os débitos vencem juros.”</p>",
}


# --------------------------------------------------------------------------- a marca só sai de texto comprovadamente do ato
# (as marcas antigas escondiam erros de escopo; tirar a marca fazia o texto errado sair como vigente)

def _sem_leitura(doc):
    """Caminhos que a leitura recusa: marca bloqueante no próprio dispositivo, em ancestral ou em descendente."""
    marcas = {i.path for i in doc.issues if i.blocking_scope == "provision" and i.path}
    return sorted(p.path for p in doc.provisions
                  if any(p.path == m or p.path.startswith(m + ".") or m.startswith(p.path + ".") for m in marcas))


REFORMA = (  # Lei 7.209/1984: o art. 1º transcreve, sem aspas nem (NR), a nova Parte Geral do Código Penal (arts. 1º a 120)
    "<p>Art. 1º O Decreto-lei nº 2.848, de 7 de dezembro de 1940 - Código Penal, passa a vigorar com as seguintes alterações:</p>"
    "<p>Anterioridade da Lei</p><p>Art. 1º - Não há crime sem lei anterior que o defina. Não há pena sem prévia cominação legal.</p>"
    "<p>Erro sobre elementos do tipo</p><p>Art. 20 - O erro sobre elemento constitutivo do tipo legal de crime exclui o dolo.</p>"
    "<p>Art. 155 - Subtrair, para si ou para outrem, coisa alheia móvel:</p><p>Pena - reclusão, de um a quatro anos, e multa.</p>"
    "<p>Perdão judicial</p><p>{ultimo} - A sentença que conceder perdão judicial não será considerada para efeitos de reincidência.</p>")
CAUDA = ("<p>Art. 2º São canceladas, na Parte Especial do Código Penal, quaisquer referências a valores de multas.</p>"
         "<p>Art. 3º Esta lei entra em vigor seis meses após a data de sua publicação.</p>")


def test_linha_partida_que_comeca_por_art_minusculo_nao_quebra_a_numeracao_do_ato():
    """Lei 14.133/2021, art. 193, II (captura do portal novo): "art. 1º a art. 47-A da Lei nº 12.462" em linha própria não é rótulo do ato."""
    doc = _ler(ART1, "<p>Art. 2º Ficam revogados:</p><p>I - a Lei nº 8.666, de 1993; e</p><p>II - os</p><p>art. 1º a art. 47-A da Lei nº 12.462, de 2011.</p>"
               "<p>Art. 3º Esta Lei entra em vigor na data de sua publicação.</p>", DATA, DOU)
    assert _textos(doc)["art3"] == [(False, "Esta Lei entra em vigor na data de sua publicação.")] and "art3" not in _sem_leitura(doc)


def test_formula_da_promulgacao_dentro_do_texto_do_dispositivo_marca():
    """Invariante: nenhum dispositivo sem marca traz a fórmula da promulgação nem o aviso do DOU no texto vigente."""
    doc = _ler(ART1, "<p>Art. 2º Esta Lei entra em vigor na data de sua publicação. Brasília, 12 de setembro de 2016; 195º da Independência e "
                     "128º da República.</p>")
    assert [(i.code, i.path, i.detail) for i in doc.issues] == [(INCERTA, "art2", "fecho do ato no texto do dispositivo")]


@pytest.mark.parametrize("linha, forca", [
    ("Rio de Janeiro, 20 de setembro de 1957; 136.º da Independência e 69.º da República.", "forte"),  # Decreto 42.300/1957
    ("Sala das sessões do Governo Provisorio, 21 de março de 1890, 2º da Republica.", "forte"),  # Decreto 276/1890
])
def test_ancoras_de_fecho_da_rodada_3(linha, forca):
    from lxml import html as lhtml

    assert _ancora_de_fecho(lhtml.fromstring(f"<p>{linha}</p>"), linha.replace("º", "o")) == forca


TRATADO = (  # Decreto 5.208/2004: depois das assinaturas vem o Acordo-Quadro sobre Meio Ambiente do Mercosul, com artigos rotulados
    "<p>Art. 1º O Acordo-Quadro sobre Meio Ambiente do Mercosul será executado e cumprido tão inteiramente como nele se contém.</p>"
    "<p>Art. 2º São sujeitos à aprovação do Congresso Nacional quaisquer atos que possam resultar em revisão do referido Acordo.</p>"
    "<p>Art. 3º Este Decreto entra em vigor na data de sua publicação.</p>", DATA, "<p>LUIZ INÁCIO LULA DA SILVA</p>", DOU,
    "<p>ACORDO-QUADRO SOBRE MEIO AMBIENTE DO MERCOSUL</p>"
    "<p>Art. 3º Em suas ações para alcançar o objetivo deste Acordo, os Estados Partes deverão orientar-se pelo seguinte:</p>"
    "<p>Art. 4º Quem descumprir o presente Acordo:</p><p>Pena - multa.</p><p>Notificações</p>"
    "<p>Art. 11 A República do Paraguai notificará aos Governos dos demais Estados Partes a data do depósito dos instrumentos.</p>"
    "<p>Feito em Assunção.</p><p>Pelo Governo da República Argentina</p>")


CP_241 = ("<p>Art. 241 - Promover no registro civil a inscrição de nascimento inexistente:</p><p>Pena - reclusão, de dois a seis anos.</p>"
          "<p>Parto suposto. Supressão ou alteração de direito inerente ao estado civil de recém-nascido</p>"
          "<p>Art. 242 - Dar parto alheio como próprio:</p><p>Pena - reclusão, de dois a seis anos.</p>")


def test_cp_art_218a_linha_longa_depois_da_pena_que_nao_se_prova_rubrica_mantem_a_marca():
    """A rubrica do art. 218-B termina em ponto e passa de 80 caracteres: não cabe no critério fechado da rubrica; depois de pena
    terminada, o que não se identifica não é anexado em silêncio (era o que a leitura anterior fazia) e a marca fica."""
    rubrica = "Favorecimento da prostituição ou de outra forma de exploração sexual de criança ou adolescente ou de vulnerável."
    doc = _ler(ART1, "<p>Art. 218-A. Praticar, na presença de alguém menor de 14 (catorze) anos, conjunção carnal:</p>"
                     "<p>Pena - reclusão, de 2 (dois) a 4 (quatro) anos.</p>", f"<p>{rubrica}</p>", "<p>Art. 218-B. Submeter alguém à prostituição:</p>")
    assert doc.provision("art218-A").current_text().endswith("conjunção carnal: Pena - reclusão, de 2 (dois) a 4 (quatro) anos.")
    assert [(i.code, i.path, i.detail) for i in doc.issues] == [(INCERTA, "art218-A", rubrica)]


def test_cp_art_129_pena_comum_depois_do_ultimo_inciso_e_do_paragrafo():
    doc = _ler(ART1, "<p>Art. 129. Ofender a integridade corporal ou a saúde de outrem:</p><p>Pena - detenção, de três meses a um ano.</p>"
               "<p>Lesão corporal de natureza grave</p><p>§ 1º Se resulta:</p><p>I - Incapacidade para as ocupações habituais, por mais de trinta dias;</p>"
               "<p>II - perigo de vida;</p><p>IV - aceleração de parto:</p><p>Pena - reclusão, de um a cinco anos.</p>"
               "<p>§ 2° Se resulta:</p><p>I - Incapacidade permanente para o trabalho;</p><p>V - aborto:</p><p>Pena - reclusão, de dois a oito anos.</p>"
               "<p>Art. 130. Vale.</p>")
    t = {k: v[0][1] for k, v in _textos(doc).items()}
    assert t["art129.par1"] == "Se resulta: Pena - reclusão, de um a cinco anos." and t["art129.par1.inc4"] == "aceleração de parto:"
    assert t["art129.par2"] == "Se resulta: Pena - reclusão, de dois a oito anos." and t["art129.par2.inc5"] == "aborto:"
    assert t["art129"].endswith("saúde de outrem: Pena - detenção, de três meses a um ano.") and doc.issues == []


def test_segunda_pena_diferente_e_longa_tambem_mantem_a_marca():
    """Revisão (P2): com a segunda pena acima de 80 caracteres a recusa caía na continuação genérica, que anexava sem marca."""
    longa = "Pena - reclusão, de doze a trinta anos, e multa de cem a trezentos dias-multa, sem prejuízo da pena correspondente à violência."
    doc = _ler("<p>Art. 1º Matar:</p><p>Pena - reclusão, de dez a vinte anos.</p>", f"<p>{longa}</p>", "<p>Art. 2º Vale.</p>")
    assert _textos(doc)["art1"] == [(False, "Matar: Pena - reclusão, de dez a vinte anos.")]
    assert [(i.code, i.path, i.detail) for i in doc.issues] == [(INCERTA, "art1", longa)]


def test_ctb_art_162_inciso_vetado_nao_torna_a_enumeracao_ambigua():
    """Lei 9.503/1997, art. 162: o inciso IV é "(VETADO)" e não tem sanção; os demais têm, cada um a sua."""
    doc = _ler(ART1, "<p>Art. 162. Dirigir veículo:</p><p>I - sem possuir Carteira Nacional de Habilitação:</p><p>Infração - gravíssima;</p>"
               "<p>Penalidade - multa (três vezes);</p><p>III - com Carteira de categoria diferente:</p><p>Infração - gravíssima;</p>"
               "<p>Penalidade - multa (duas vezes);</p><p>IV - (VETADO)</p><p>V - com validade da Carteira vencida há mais de trinta dias:</p>"
               "<p>Infração - gravíssima;</p><p>Penalidade - multa;</p><p>Art. 163. Vale.</p>")
    t = {k: v[0][1] for k, v in _textos(doc).items()}
    assert t["art162.inc1"].endswith("Habilitação: Infração - gravíssima; Penalidade - multa (três vezes);")
    assert t["art162.inc5"].endswith("trinta dias: Infração - gravíssima; Penalidade - multa;") and t["art162.inc4"] == ""
    assert t["art162"] == "Dirigir veículo:" and doc.issues == []


# --------------------------------------------------------------------------- princípios A e B
# Princípio A: a marca só sai se o texto que fica é do dispositivo, INTEIRO e SÓ dele.
# Princípio B: onde a regra não age, o resultado é idêntico ao da leitura anterior (a do upstream 1.2.6); nenhuma regra marca dispositivo que ela servia sem marca.

FIM = "<p>Art. {n} Esta Lei entra em vigor na data de sua publicação.</p>"


def test_remissao_dentro_do_texto_nao_e_outro_dispositivo():
    corpo = (ART1, "<p>Art. 6º Aplica-se o disposto no art. 5º; § 2º do art. 7º da Lei nº 8, de 1990. O prazo corre da ciência (art. 9º).</p>",
             DATA, DOU)
    doc = _ler(*corpo)
    assert "art6" not in _sem_leitura(doc) and doc.provision("art6").current_text().endswith("(art. 9o).")


def test_abertura_de_enumeracao_com_filhos_termina_em_dois_pontos_e_e_liberada():
    doc = _ler(ART1, "<p>Art. 2º Ficam revogados:</p><p>I - a Lei nº 5, de 1990; e</p><p>II - a Lei nº 6, de 1991.</p>", DATA, DOU)
    assert _sem_leitura(doc) == [] and doc.provision("art2").current_text() == "Ficam revogados:"


def test_cp_art_121_inciso_ix_com_link_vigencia_continua_sem_leitura():
    """CP art. 121, § 2º, IX: "contra menor de 14 (quatorze) anos: Vigência". A pena do caput tira a marca do art. 121; o inciso, que só
    estava sem leitura por causa dela, não pode passar a responder com a nota do link."""
    doc = _ler(ART1, "<p>Art. 121. Matar alguem:</p><p>Pena - reclusão, de seis a vinte anos.</p><p>§ 2° Se o homicídio é cometido:</p>"
               "<p>I - mediante paga;</p>"
               '<p>IX - contra menor de 14 (quatorze) anos: <a href="l14344.htm#art34">Vigência</a></p>'
               "<p>§ 3º Se o homicídio é culposo:</p><p>Pena - detenção, de um a três anos.</p><p>Art. 122. Vale.</p>")
    assert doc.provision("art121").current_text() == "Matar alguem: Pena - reclusão, de seis a vinte anos."
    assert [(i.path, i.detail) for i in doc.issues] == [("art121.par2.inc9", "texto não delimitado: nota de link editorial no fim do texto")]
    assert "art121.par2.inc9" in _sem_leitura(doc) and "art121.par3" not in _sem_leitura(doc)


LEI_6091 = (  # Lei 6.091/1974, art. 11: cada inciso tem a sua pena; a do V é de espécie fora da lista
    "<p>Art. 11. Constitui crime eleitoral:</p>"
    "<p>I - descumprir, o responsável por órgão, repartição ou unidade do serviço público, o dever imposto no art. 3º:</p>"
    "<p>Pena - detenção de quinze dias a seis meses e pagamento de 60 a 100 dias - multa;</p>"
    "<p>II - desatender à requisição de que trata o art. 2º:</p>"
    "<p>Pena - pagamento de 200 a 300 dias-multa, além da apreensão do veículo para o fim previsto;</p>"
    "<p>IV - obstar, por qualquer forma, a prestação dos serviços previstos nos arts. 4º e 8º desta Lei:</p>"
    "<p>Pena - reclusão de 2 (dois) a 4 (quatro) anos;</p>"
    "<p>V - utilizar em campanha eleitoral, no decurso dos 90 (noventa) dias que antecedem o pleito, veículos e embarcações:</p>"
    "<p>Pena - cancelamento do registro do candidato ou de seu diploma, se já houver sido proclamado eleito.</p>")


def test_descendente_com_link_editorial_e_marcado_mesmo_com_irmao_ja_marcado():
    """CP art. 121: os incisos V e X do § 2º têm marca própria (pena ambígua); isso não dispensa a marca no § 2º-B, que termina em
    "Vigência" (link) e só estava sem leitura, na leitura anterior, pela marca da pena do caput."""
    doc = _ler(ART1, CP_121.replace('<p><span class="rotulo">§ 3º</span>',
                                    '<p><span class="rotulo">§ 2º-B.</span> A pena do homicídio contra menor de 14 (quatorze) anos é aumentada '
                                    'de: <a href="l14344.htm#art34">Vigência</a></p><p><span class="rotulo">I -</span> 1/3 (um terço) até a '
                                    'metade se a vítima é pessoa com deficiência;</p><p><span class="rotulo">§ 3º</span>'))
    assert doc.provision("art121.par2-B").current_text().endswith("é aumentada de: Vigência")
    assert {"art121.par2-B", "art121.par2-B.inc1", "art121.par2.inc5", "art121.par2.inc10"} <= set(_sem_leitura(doc))
    assert "art121.par3" not in _sem_leitura(doc)


# --------------------------------------------------------------------------- nota editorial, texto omitido e junção de blocos
# Guarda estrutural: dispositivo que a leitura anterior não servia só passa a responder se o texto dele vem de UM bloco da fonte (salvo a junção
# que uma regra prova: a linha de pena); sem nota editorial nem omissão no texto. O ordinal sobrescrito do rótulo não é texto.


# --------------------------------------------------------------------------- ordinal do rótulo em todas as grafias

@pytest.mark.parametrize("artigo, esperado", [
    # Lei 9.434/1997: ponto antes do º
    ("<p>Art. 2º Vale.</p><p><span class=\"rotulo\">§ 1.º</span> Se o crime é cometido mediante paga.</p>", ("art2.par1", "Se o crime é cometido mediante paga.")),
    # CPPM art. 286: espaço e grau
    ("<p>Art. 2º Vale.</p><p>§ 1 ° Além da publicação, o edital será afixado.</p>", ("art2.par1", "Além da publicação, o edital será afixado.")),
    # Lei 10.890/2004, art. 5º: "º" solto depois do `span.rotulo`, sem `<sup>`
    ('<p><span class="rotulo">\n Art. 2</span>\n\n º\n\n Esta Lei entra em vigor na data de sua publicação.</p>',
     ("art2", "Esta Lei entra em vigor na data de sua publicação.")),
], ids=["ponto_e_ordinal", "espaco_e_grau", "ordinal_solto_sem_sup"])
def test_ordinal_do_rotulo_em_outras_grafias_sai_do_texto(artigo, esperado):
    doc = _ler(ART1, artigo, DATA, DOU)
    caminho, texto = esperado
    assert doc.provision(caminho).current_text() == texto and caminho not in _sem_leitura(doc)


# --------------------------------------------------------------------------- fórmula de execução e de promulgação no texto


def test_ultimo_artigo_vetado_sem_texto_continua_liberado_pelo_fecho():
    corpo = (ART1, "<p>Art. 2º (VETADO)</p>", DATA, DOU)
    assert "art2" not in _sem_leitura(_ler(*corpo))


# --------------------------------------------------------------------------- revogação declarada na fonte

# Recortes reais (Planalto, layout novo). Decreto 4.227/2002 (01M824P0K6FFVCM07BTQ90EH2V): o último artigo está num `<p>` dentro de
# `<del>` que envolve o resto da página (o `<del>` é de ANCESTRAL do `<p>`), e a caixa de notas diz "Revogado pelo Decreto nº 5.109".
_D4227_ART12_13 = (
    '<p id="art12"><del><span class="rotulo">Art. 12.</span>  A Secretaria de Estado dos Direitos Humanos do Ministério da Justiça '
    'proporcionará o apoio técnico-administrativo necessário ao funcionamento do CNDI.</del></p><p class="sem-recuo">\n<del>\n'
    '<p id="art13"><span class="rotulo">Art. 13.</span>  Este Decreto entra em vigor na data de sua\n    publicação.</p></del>\n</p>'
    '<p class="data-assinatura"><del>\nBrasília, 13 de maio de 2002; 181<sup><u>o</u></sup> da Independência e 114<sup><u>o</u></sup>\n'
    'da República.</del></p>\n<p class="assinatura chefe"><del>FERNANDO HENRIQUE CARDOSO<br/>\n<em>Miguel Reale Júnior</em></del></p>\n\n'
    '<p class="dou"><del>Este texto não substitui o\npublicado no D.O.U. de 14.5.2002</del></p>')
_NOTA_REVOGADO = ('<div class="notas"><h2 class="apenas-leitor">Notas e remissões</h2><p><a href="../../_ato2004-2006/2004/decreto/d5109.htm#art16">'
                  'Revogado\n    pelo Decreto nº 5.109, de 2004</a><br/>\n<a href="d4227impressao.htm">Texto para impressão</a></p></div>')
# Decreto 4.957/2004 (01M81WB4QR42TD3HMH47H3NJT2): sem rasura nenhuma; a revogação só consta do cabeçalho
_D4957_ART3 = ('<p id="art3"><span class="rotulo">\n   Art. 3</span>\n   <sup>\n<u>\n     o\n    </u>\n</sup>\n   Este\nDecreto entra em vigor na data de '
               'sua publicação.\n  </p>\n<p class="data data-assinatura">\n   Brasília, 15 de janeiro de 2004; 183<sup><u>o</u></sup> da '
               'Independência e 116<sup><u>o</u></sup> da República.\n  </p>\n<p class="assinatura chefe">\n   LUIZ INÁCIO LULA DA SILVA\n   <br/>\n'
               '<i>\n    José Viegas Filho\n   </i>\n</p>\n<p class="dou">\n   Este texto não substitui o publicado no\nD.O.U. de 16.1.2004\n  </p>')
_NOTA_REVOGADO_4957 = ('<div class="notas"><h2 class="apenas-leitor">Notas e remissões</h2><p>\n<a href="../../../_ato2019-2022/2020/decreto/d10346.htm">\n'
                       '      Revogado pelo Decreto Nº 10.346, de 2020\n     </a>\n<a href="d10346.htm#art2">\n      (Vigência)\n     </a>\n</p></div>')


def _com_cabecalho(cabecalho, *corpo):
    return _ler(cabecalho, *corpo)


def test_nota_de_cabecalho_que_nao_e_de_revogacao_nao_impede_a_regra():
    nota = '<div class="notas"><p><a href="x.htm">Vide Decreto nº 5.109, de 2004</a> <a href="y.htm">Vigência</a></p></div>'
    assert "art3" not in _sem_leitura(_ler(nota, ART1, _D4957_ART3))


# --------------------------------------------------------------------------- encerramento do ato no cabeçalho; termo final no texto

def _nota(texto):
    return f'<div class="notas"><h2 class="apenas-leitor">Notas e remissões</h2><p><a href="x.htm">{texto}</a> <a href="t.htm">Texto para impressão</a></p></div>'


@pytest.mark.parametrize("nota", ["Conversão da Medida Provisória nº 10.000, de 2000", "Texto compilado", "Vide Lei nº 1, de 1990", "Regulamento", "Vigência"])
def test_nota_de_cabecalho_que_nao_encerra_o_ato_nao_impede_a_regra(nota):
    assert "art3" not in _sem_leitura(_ler(_nota(nota), ART1, _D4957_ART3))


def test_ultimo_dispositivo_sem_termo_final_continua_liberado():
    assert not _sem_leitura(_ler(ART1, "<p>Art. 2º Esta Lei entra em vigor na data de sua publicação.</p>", DATA, DOU))


# --------------------------------------------------------------------------- vigência temporária no corpo inteiro; notas neutras


@pytest.mark.parametrize("corpo", [
    ("<p>Art. 2º Esta Lei entra em vigor na data de sua publicação, revogadas as disposições em contrário.</p>",),
    ("<p>Art. 2º Esta Lei entra em vigor em 1º de janeiro de 2030.</p>",),
    ("<p>Art. 2º Esta Lei entra em vigor noventa dias após a data de sua publicação.</p>",),
    ("<p>Art. 2º O prazo de vigência da ata de registro de preços será de 1 ano.</p>", "<p>Art. 3º Esta Lei entra em vigor na data de sua publicação.</p>"),
], ids=["publicacao", "data_certa", "apos_n_dias", "prazo_de_terceiro"])
def test_vigencia_que_so_inicia_a_lei_nao_impede_a_regra(corpo):
    assert not _sem_leitura(_ler(ART1, *corpo, DATA, DOU))


@pytest.mark.parametrize("nota", [
    "Texto para impressão", "Texto compilado", "Vigência", "Regulamento", "Regulamentação", "Conversão da Medida Provisória nº 1, de 2000", "Vide Lei nº 1, de 1990", "Mensagem de veto", "Produção de efeitos", "Exposição de motivos", "Partes mantidas pelo Congresso Nacional",
])
def test_nota_neutra_do_cabecalho_deixa_a_regra_agir(nota):
    assert "art3" not in _sem_leitura(_ler(_nota(nota), ART1, _D4957_ART3))


# --------------------------------------------------------------------------- área anterior ao articulado; MP; duração por condição

_D895_LISTA = ('<main id="conteudo"><h1 class="epigrafe"><a href="x">DECRETO Nº 895, DE 16 DE AGOSTO DE 1993</a></h1><div class="ementa"><h2 class="apenas-leitor">Ementa</h2>'
               '<p class="sem-recuo">Dispõe sobre a organização do Sistema Nacional de Defesa Civil (Sindec), e dá outras providências.</p></div><div class="texto"><section>'
               '{lista}<p><b>O</b> <strong>PRESIDENTE DA REPÚBLICA</strong>, no uso da atribuição que lhe confere o art. 84, inciso IV, da Constituição,</p>'
               '<p><strong>DECRETA:</strong></p>')


def _pagina_com_lista(lista, *corpo, titulo="DECRETO Nº 895, DE 16 DE AGOSTO DE 1993"):
    html = _D895_LISTA.replace("DECRETO Nº 895, DE 16 DE AGOSTO DE 1993", titulo).format(lista=lista) + "".join(corpo) + "</section></div></main>"
    doc = f"<html><body>{html}</body></html>"
    return parse_planalto(doc, base_url=URL)


_LISTA_REVOGADO = ('<li><a href="../_ato2004-2006/2005/decreto/d5376.htm#art25">\n      Revogado pelo Decreto nº 5.376, de 2005\n     </a></li>'
                   '<li><a href="#">Texto completo</a><a href="#view">Texto compilado</a></li><li><a href="#textoimpressao">Texto para impressao</a></li>')
_LISTA_NEUTRA = '<li><a href="#">Texto completo</a><a href="#view">Texto compilado</a></li><li><a href="#textoimpressao">Texto para impressao</a></li>'
_D895_ART = ("<p>Art. 1º O Sistema é constituído por órgãos.</p>", "<p>Art. 2º São objetivos do Sindec:</p>", "<p>IV - compatibilizar e consolidar os planos e programas estaduais de defesa civil.</p>",
             "<p>Art. 3º Este Decreto entra em vigor na data de sua publicação.</p>", DATA, DOU)


def test_lista_so_de_itens_neutros_antes_do_preambulo_deixa_a_regra_agir():
    assert "art3" not in _sem_leitura(_pagina_com_lista(_LISTA_NEUTRA, *_D895_ART))


# --- a navegação que o portal põe DENTRO de `div.ementa` (Decretos 94.159/1987, 1.606/1995, 2.956/1999 e 3.044/1999) ---------------
_D1606 = ('<main id="conteudo"><h1 class="epigrafe"><a href="x">DECRETO Nº 1.606, DE 26 DE AGOSTO DE 1995.</a></h1><div class="ementa"><h2 class="apenas-leitor">Ementa</h2>'
          '<p class="sem-recuo"> Dá nova redação ao art. 3º do Decreto nº 74.557, de 12 de setembro de 1974, que cria a Comissão Interministerial para os Recursos do Mar (CIRM). </p>'
          '<nav> <ul> {itens} <li> <a href="#"> Texto completo </a> <a href="#view"> Texto compilado </a> </li> <li> <a href="#textoimpressao"> Texto para impressão </a> </li> '
          '<input id="something" type="checkbox"/> <li> <label for="something"> Ver mais .. </label> </li> <li> <label for="something"> Ocultar </label> </li> </ul> </nav></div>'
          '<div class="texto"> <p> <b> O PRESIDENTE DA REPÚBLICA </b> , no uso das atribuição que lhe confere o art. 84, incisos IV e VI, da Constituição, </p> <p> <b> DECRETA: </b> </p>')
_D1606_ART = ("<p>Art. 1º A Comissão é coordenada pelo Ministro da Marinha.</p>", "<p>Art. 2º Este Decreto entra em vigor na data de sua publicação.</p>", DATA, DOU)


def _pagina_com_nav_na_ementa(itens):
    doc = "<html><body>" + _D1606.format(itens=itens) + "".join(_D1606_ART) + "</div></main></body></html>"
    return parse_planalto(doc, base_url=URL)


def test_navegacao_neutra_dentro_da_ementa_deixa_a_regra_agir():
    """O texto da ementa (com palavra como "revoga") continua fora da guarda; os rótulos do menu ("Ver mais ..", "Ocultar") são neutros."""
    assert "art2" not in _sem_leitura(_pagina_com_nav_na_ementa('<li> <a href="../d96914.htm">Vide </a> <a href="../d96914.htm">Decreto nº 96.914, de 1988</a></li>'))


