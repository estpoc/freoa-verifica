"""Dupla leitura (Planalto x texto atualizado da Câmara) diante dos defeitos #101, #102 e #103.

Teste DOCUMENTAL, com HTML sintético inline (gerador deste arquivo; nada capturado de fonte
oficial). Para cada defeito, o mesmo ato fictício é montado nos dois formatos e lido pelos dois
leitores (`parse_planalto` e `parse_camara_legin`). Registra-se se a dupla leitura veria o erro:

- concordam: os dois leitores materializam o mesmo dispositivo-folha, com o mesmo texto; a
  comparação entre as duas casas NÃO detecta o defeito (ambiguidade do próprio documento);
- divergem: os dois leitores produzem folhas diferentes; a dupla leitura detectaria.

Afirma-se o comportamento OBSERVADO hoje da concordância; não se afirma que o leitor do Planalto
esteja correto. Por isso a comparação usa só caminhos e textos (normalizados pelo `textcmp`
com `camara_il1` seguido de `normalizado`), nunca marcas, `issues` nem blocos editoriais: uma correção que apenas acrescente marca
(como a ressalva entre parênteses da #103) não altera estes resultados. Se uma correção futura
(#101 ou #102) mudar caminhos ou textos, a expectativa daquele caso deve ser atualizada junto.

Limite: a dupla leitura aqui é a de dois leitores sobre HTML sintético mínimo; o formato real da
Câmara traz mais marcação (estilos, âncoras, tabelas) do que o imitado.
"""
import pytest

from freoa_verifica import textcmp
from freoa_verifica.parsers.camara_legin import parse_camara_legin
from freoa_verifica.parsers.planalto import parse_planalto

BASE_PLANALTO = "https://www.planalto.gov.br/ccivil_03/leis/"
TITULO_LEI = "LEI Nº 999, DE 1 DE JANEIRO DE 2000"
TITULO_DECRETO = "DECRETO Nº 999, DE 1 DE JANEIRO DE 2000"
FECHO = "Brasília, 1 de janeiro de 2000."
VIGENCIA = "Esta Lei entra em vigor na data de sua publicação."


def _linha_html(linha, centralizada, formato):
    """Um parágrafo no formato pedido; rótulo `Art. N` com âncora, como nas duas casas."""
    texto = linha
    if linha.startswith("Art. ") and linha[5:6].isdigit():
        numero = linha[5:].split("º", 1)[0].split(".", 1)[0].split()[0]
        resto = linha.split(" ", 2)
        rotulo, corpo = " ".join(resto[:2]), resto[2] if len(resto) > 2 else ""
        if formato == "planalto":
            texto = f'<a name="art{numero}"></a>{rotulo} {corpo}'
        else:
            texto = f'<a name="art{numero}">{rotulo}</a> {corpo}'
    if formato == "planalto":
        atributo = ' align="center"' if centralizada else ' align="justify"'
        return f"<p{atributo}><font size=\"2\">{texto}</font></p>"
    atributo = ' class=MsoNormal align=center' if centralizada else ' class=MsoNormal align=justify'
    return f"<p{atributo}>{texto}</p>"


def montar(titulo, linhas, *, centralizadas=(), formato):
    corpo = "\n".join(_linha_html(x, x in centralizadas, formato) for x in [titulo, *linhas, FECHO])
    return f'<!doctype html><html><head><meta charset="utf-8"></head><body>\n{corpo}\n</body></html>'


def _norma(texto):
    # textcmp "camara_il1" seguido de "normalizado" (a Porta L usa só o segundo). O Planalto serve "2o" onde a Câmara traz "2º"; a
    # equivalência de ordinais é a do modo "camara_il1", aplicada antes.
    return textcmp.normalize(textcmp.normalize(texto, "camara_il1")[0], "normalizado")[0]


def folhas(doc):
    """{caminho: texto vigente normalizado}, sem o rótulo (a Câmara o inclui) e sem `.caput`
    (cópia do artigo que só a Câmara cria)."""
    saida = {}
    for prov in doc.provisions:
        if prov.path.endswith(".caput"):
            continue
        texto = prov.redactions[-1].text
        if texto.startswith(prov.label + " "):
            texto = texto[len(prov.label) + 1:]
        saida[prov.path] = _norma(texto)
    return saida


def ler(titulo, linhas, *, centralizadas=()):
    """(folhas do Planalto, folhas da Câmara) para as mesmas linhas."""
    pl = parse_planalto(montar(titulo, linhas, centralizadas=centralizadas, formato="planalto").encode("utf-8"),
                        base_url=BASE_PLANALTO)
    ca = parse_camara_legin(montar(titulo, linhas, centralizadas=centralizadas, formato="camara"))
    return folhas(pl), folhas(ca)


def divergencias(pl, ca):
    """Caminhos em que as duas leituras diferem (ausência de um lado conta)."""
    return sorted(c for c in pl.keys() | ca.keys() if pl.get(c) != ca.get(c))


# --- controle: sem defeito, a dupla leitura concorda e o auxiliar enxerga as folhas ----------

def test_controle_sem_defeito_concorda_e_ve_as_folhas():
    pl, ca = ler(TITULO_LEI, ["Art. 1º A licença será anual.", f"Art. 2º {VIGENCIA}"])
    assert pl == ca
    assert set(pl) == {"art1", "art2"}
    assert pl["art1"] == "a licença será anual."


def test_auxiliar_enxerga_divergencia_real():
    # Sem isto, "concordam" abaixo poderia ser mero artefato do auxiliar.
    pl, ca = ler(TITULO_LEI, ["Art. 1º A licença será anual.", f"Art. 2º {VIGENCIA}"])
    ca["art2"] = "outro texto"
    assert divergencias(pl, ca) == ["art2"]


# --- #101: artigo de outro ato transcrito sem aspas --------------------------------------------

ANUNCIOS_101 = [
    "fica assim redigido:",
    "passa a ter as seguintes modificações:",
    "tem nova redação, nos seguintes termos:",
    "passa a vigorar assim redigido:",
    "passa a vigorar na seguinte forma:",
    "passa a vigorar com a seguinte redação:",  # fórmula que o Planalto já marca: mesmo resultado
]


@pytest.mark.parametrize("anuncio", ANUNCIOS_101)
def test_101_texto_de_outra_lei_sem_aspas_dupla_leitura_concorda(anuncio):
    pl, ca = ler(TITULO_LEI, [
        f"Art. 1º O art. 2º da Lei nº 8 {anuncio}",
        "Art. 2º A licença será anual.",
        f"Art. 3º {VIGENCIA}",
    ])
    # Os dois leitores materializam `art2` (texto da outra lei) como dispositivo do ato
    # hospedeiro, com o mesmo texto: a concordância NÃO detecta o defeito.
    assert set(pl) == {"art1", "art2", "art3"}
    assert pl["art2"] == "a licença será anual."
    assert divergencias(pl, ca) == []


# --- #102: artigos depois de ANEXO / ANEXO ÚNICO -----------------------------------------------

def test_102_anexo_centralizado_dupla_leitura_concorda():
    pl, ca = ler(TITULO_DECRETO, [
        "Art. 1º Fica aprovado o Código anexo a este Decreto.",
        "Art. 2º Este Decreto entra em vigor na data de sua publicação.",
        "ANEXO",
        "Art. 3º O Código disciplina o cadastro.",
    ], centralizadas={"ANEXO"})
    # `art3` é do anexo, mas os dois leitores o materializam como artigo do decreto.
    assert set(pl) == {"art1", "art2", "art3"}
    assert pl["art3"] == ca["art3"] == "o código disciplina o cadastro."
    assert divergencias(pl, ca) == []


def test_102_anexo_unico_com_artigo_unico_dupla_leitura_concorda():
    pl, ca = ler(TITULO_DECRETO, [
        "Artigo único. Fica aprovado o Código anexo a este Decreto.",
        "ANEXO ÚNICO",
        "Art. 1º O Código disciplina o cadastro.",
        "Art. 2º Este Código entra em vigor na data de sua publicação.",
    ], centralizadas={"ANEXO ÚNICO"})
    # Os dois artigos do anexo ganham caminho do corpo do decreto; o "Artigo único" não vira
    # dispositivo em nenhum dos dois leitores. Concordância que não detecta o defeito.
    assert set(pl) == {"art1", "art2"}
    assert pl["art1"] == "o código disciplina o cadastro."
    assert divergencias(pl, ca) == []


def test_102_anexo_sem_centralizar_diverge_so_por_formato():
    pl, ca = ler(TITULO_DECRETO, [
        "Art. 1º Fica aprovado o Código anexo a este Decreto.",
        "Art. 2º Este Decreto entra em vigor na data de sua publicação.",
        "ANEXO",
        "Art. 3º O Código disciplina o cadastro.",
    ])
    # Sem centralização, a Câmara junta a linha "ANEXO" ao artigo anterior (continuação) e o
    # Planalto não: divergência por detalhe de formato, não por reconhecer o anexo. Os caminhos
    # e `art3` continuam iguais nos dois, ou seja, o pseudo-dispositivo é o mesmo.
    assert set(pl) == set(ca) == {"art1", "art2", "art3"}
    assert divergencias(pl, ca) == ["art2"]
    assert pl["art3"] == ca["art3"] == "o código disciplina o cadastro."
    assert ca["art2"] == pl["art2"] + " anexo"


# --- #103: ressalva entre parênteses depois de dispositivo sem pontuação final ------------------

def test_103_ressalva_entre_parenteses_dupla_leitura_diverge():
    pl, ca = ler(TITULO_LEI, [
        "Art. 1º A licença é devida pelos estabelecimentos",
        "(exceto os de pequeno porte).",
        f"Art. 2º {VIGENCIA}",
    ])
    # A Câmara junta a ressalva ao dispositivo; o Planalto a guarda como bloco editorial e a deixa
    # fora do texto. Mesmos caminhos, textos diferentes em `art1`: a dupla leitura DETECTARIA.
    # A correção da #103 só acrescenta marca; o texto do Planalto não muda.
    assert set(pl) == set(ca) == {"art1", "art2"}
    assert divergencias(pl, ca) == ["art1"]
    assert pl["art1"] == "a licença é devida pelos estabelecimentos"
    assert ca["art1"] == "a licença é devida pelos estabelecimentos (exceto os de pequeno porte)."
    assert pl["art2"] == ca["art2"]


def test_103_controle_sem_parenteses_concorda():
    pl, ca = ler(TITULO_LEI, [
        "Art. 1º A licença é devida pelos estabelecimentos",
        "exceto os de pequeno porte.",
        f"Art. 2º {VIGENCIA}",
    ])
    # Sem parêntese, os dois leitores juntam a continuação: o texto é o mesmo.
    assert divergencias(pl, ca) == []
    assert pl["art1"] == "a licença é devida pelos estabelecimentos exceto os de pequeno porte."
