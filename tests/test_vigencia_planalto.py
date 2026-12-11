"""Sintéticos em memória derivados do leiaute real L6404; nunca novas capturas.

Negativas r3 (398f535) transpostas ao preâmbulo completo atestado.
"""

import hashlib
from dataclasses import FrozenInstanceError
from functools import lru_cache
from pathlib import Path
import tomllib

import pytest
from lxml import html

from tests.fixture_util import load_fixture
from freoa_verifica.parsers.html_devices import decode_html_bytes

URL = "https://www.planalto.gov.br/ccivil_03/leis/l123.htm"
NOTA = '<p>Revogada pela Lei nº 456, de 2005</p>'
PREAMBULO = 'O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:'


@lru_cache
def modelo_real():
    root = html.fromstring(decode_html_bytes(load_fixture('planalto_lei_6404_1976'))[0])
    return (' '.join(root.xpath('/html/body/font[1]/p[1]')[0].text_content().split()),
            ' '.join(root.xpath('/html/body/table/tbody/tr/td[2]')[0].text_content().split()))


def pagina(nota=NOTA, *, especie="LEI", depois="", antes=""):
    preambulo, ementa = modelo_real()
    assert preambulo == PREAMBULO
    return (
        f'<html><head><meta charset="utf-8"></head><body>{antes}'
        f'<p>{especie} Nº 123, DE 1 DE JANEIRO DE 2000.</p>'
        f'<table><tbody><tr><td>{nota}</td><td><p><font face="Arial">{ementa}</font></p></td></tr></tbody></table>'
        f'<p>{preambulo}</p><p>Art. 1º Texto da norma.</p>{depois}</body></html>'
    ).encode()


def extrair(data, **kwargs):
    from freoa_verifica.vigencia_planalto import extrair_revogacao
    return extrair_revogacao(data, capture_id="captura-teste", url=URL,
                            ano_captura=kwargs.pop('ano_captura', 2026), **kwargs)


def assert_indicio(resultado):
    from freoa_verifica.vigencia_planalto import Evidencia, Indicio
    assert not isinstance(resultado, Evidencia)
    assert type(resultado) is Indicio
    assert not hasattr(resultado, 'estado')


@pytest.mark.parametrize('nota', [
    'Revogada pela Lei nº 456, de 2005',
    '(Revogado pelo Decreto-Lei nº 456, de 2005)',
    'Revogada pela <a href="l456.htm">Lei nº 456, de 2 de março de 2005</a>',
])
@pytest.mark.parametrize('encoding', ['utf-8', 'cp1252'])
def test_positivo_derivado_de_captura_real(nota, encoding):
    from freoa_verifica.vigencia_planalto import Evidencia
    texto = pagina(f'<p>{nota}</p>').decode().replace('utf-8', encoding)
    data = texto.encode(encoding)
    e = extrair(data)
    assert type(e) is Evidencia
    assert (e.estado, e.escopo, e.fonte) == ('revogada', 'obra', 'planalto')
    assert (e.capture_id, e.url) == ('captura-teste', URL)
    assert e.sha256 == hashlib.sha256(data).hexdigest()
    root = html.fromstring(decode_html_bytes(data)[0])
    assert ' '.join(root.getroottree().xpath(e.ancora)[0].text_content().split()) == e.trecho
    assert (e.ato_revogador.numero, e.ato_revogador.ano) == ('456', 2005)
    assert e.ato_revogador.especie == ('decreto_lei' if 'Decreto-Lei' in nota else 'lei')
    assert not hasattr(e, 'data_efeito')
    with pytest.raises(FrozenInstanceError):
        e.estado = 'vigente'
    with pytest.raises(FrozenInstanceError):
        e.ato_revogador.ano = 2030


def test_indicio_imutavel_proveniencia():
    data = pagina('<p>Cassado</p>')
    r = extrair(data)
    assert_indicio(r)
    assert (r.capture_id, r.url, r.sha256) == ('captura-teste', URL, hashlib.sha256(data).hexdigest())
    assert r.motivo == 'sinal_cabecalho_nao_resolvido'
    with pytest.raises(FrozenInstanceError):
        r.motivo = 'vigente'


def test_gabarito_real_e_abstencoes_n8():
    from freoa_verifica.vigencia_planalto import Evidencia
    gabarito = tomllib.loads((Path(__file__).parent / 'gabarito/planalto_cabecalho.toml').read_text(encoding='utf-8'))
    assert len(gabarito['capturas']) == 6
    for caso in gabarito['capturas']:
        data = load_fixture(caso['fixture'])
        assert hashlib.sha256(data).hexdigest() == caso['sha256']
        r = extrair(data)
        assert not isinstance(r, Evidencia), caso['fixture']
        # N8 não lista Vide/Vigência isolada/Produção de efeito: abstenção explícita.
        assert r is None, caso['fixture']


@pytest.mark.parametrize('tag', ['script', 'style', 'base', 'noscript', 'template', 'object', 'embed', 'iframe', 'frame'])
@pytest.mark.parametrize('local', ['head', 'fim'])
def test_n2_veto_documento_inteiro(tag, local):
    extra = f'<{tag}></{tag}>'
    data = pagina().decode()
    data = data.replace('</head>' if local == 'head' else '</body>', extra + ('</head>' if local == 'head' else '</body>'))
    assert_indicio(extrair(data.encode()))


@pytest.mark.parametrize('extra', [
    '<link rel="alternate stylesheet" href="x">',
    '<meta http-equiv="refresh" content="0;url=x">',
    '<p onclick="x()">Art. 2º Texto.</p>',
])
def test_n2_atributos_fora_regiao(extra):
    assert_indicio(extrair(pagina(depois=extra)))


@pytest.mark.parametrize('tag', ['p', 'div', 'td', 'span'])
@pytest.mark.parametrize('texto', [
    'A revogação abaixo não alcança os artigos 2 e 3.',
    'A nota acima foi anulada.',
    'Situação sujeita à decisão indicada no link.',
])
def test_n3_texto_antes_epigrafe(tag, texto):
    assert_indicio(extrair(pagina(antes=f'<{tag}>{texto}</{tag}>')))


@pytest.mark.parametrize('extra', ['Vide Lei 789', 'Vigência', 'Produção de efeitos', 'Conversão da MP', 'Mensagem de veto extra'])
def test_n4_notas_nao_neutras(extra):
    assert_indicio(extrair(pagina(NOTA + f'<p>{extra}</p>')))


@pytest.mark.parametrize('ementa', [
    'Dispõe sobre assunto. Institui regra.',
    'Dispõe sobre <a href="x">assunto</a>.',
    'Dispõe sobre assunto (sem ressalvas).',
    'Dispõe sobre assunto [sem ressalvas].',
    'Dispõe sobre assunto que permanece válido.',
    'Dispõe sobre assunto que segue aplicável.',
    'Dispõe sobre assunto que vale para todos.',
    'Descreve assunto.',
    'Dispõe sobre assunto',
])
def test_n4_ementa(ementa):
    data = pagina().decode().replace(modelo_real()[1], ementa)
    assert_indicio(extrair(data.encode()))


def test_n4_preambulo_livre_e_segunda_epigrafe():
    assert_indicio(extrair(pagina().decode().replace(PREAMBULO, PREAMBULO + ' tendo em vista a lei').encode()))
    assert_indicio(extrair(pagina(depois='<p>LEI Nº 789, DE 2 DE MARÇO DE 2005.</p>')))


@pytest.mark.parametrize('attr', [
    'link="#ffffff"', 'text="#ffffff"', 'onload="x()"',
    'style="color:#ffffff" bgcolor="#ffffff"', 'bgcolor="#000000"',
    'class="x"', 'hidden', 'dir="rtl"', 'title="Revogada"',
])
def test_n5_body(attr):
    assert_indicio(extrair(pagina().decode().replace('<body>', f'<body {attr}>').encode()))


@pytest.mark.parametrize('envoltoria', [
    '<font color="#ffffff">{}</font>', '<font color="white">{}</font>',
    '<font face="Wingdings">{}</font>', '<font size="0">{}</font>',
    '<p style="text-indent:101px">{}</p>', '<div style="text-indent:-1px">{}</div>',
    '<div style="text-indent:1em">{}</div>', '<div style="text-align:inherit">{}</div>',
    '<small><sup><small>{}</small></sup></small>', '<sub>{}</sub>',
    '<ins>{}</ins>', '<span class="">{}</span>',
])
def test_n5_apresentacao(envoltoria):
    assert_indicio(extrair(pagina(envoltoria.format(NOTA))))


@pytest.mark.parametrize('char', ['\u202e', '\u200b', '\x01', '\x7f', '\u03b1', '\u00ad'])
def test_n5_caractere_proibido(char):
    assert_indicio(extrair(pagina().decode().replace('Lei nº 456', f'Lei nº 456{char}').encode()))


@pytest.mark.parametrize('ano', [2024, 2025, 2026, 2030])
def test_n6_recente(ano):
    assert_indicio(extrair(pagina().decode().replace('de 2005', f'de {ano}').encode()))


@pytest.mark.parametrize('veto', ['revigorado', 'repristinado', 'restabelecido', 'sem efeito'])
def test_n7_veto_no_corpo(veto):
    assert_indicio(extrair(pagina(depois=f'<p>Art. 2º O ato foi {veto}.</p>')))


def test_n7_corpo_nao_classificado():
    from freoa_verifica.vigencia_planalto import Evidencia
    assert isinstance(extrair(pagina(depois='<p><s>Art. 2º Revogado.</s></p>')), Evidencia)


@pytest.mark.parametrize('url', ['http://www.planalto.gov.br/ccivil_03/x', 'https://www.planalto.gov.br/outra/x', 'https://u@www.planalto.gov.br/ccivil_03/x', 'https://[inv'])
def test_n1_url(url):
    from freoa_verifica.vigencia_planalto import extrair_revogacao
    assert extrair_revogacao(pagina(), capture_id='c', url=url, ano_captura=2026) is None


def test_n1_bytes_vazios_invalidos_tamanho():
    from freoa_verifica.parsers.html_devices import DEFAULT_MAX_INPUT_BYTES
    assert extrair(b'') is None
    assert extrair(b'\x81\x8d\x8f') is None
    assert extrair(b'x' * (DEFAULT_MAX_INPUT_BYTES + 1)) is None


def test_fragmentacao_inline_nota_e_texto_pos_preambulo():
    from freoa_verifica.vigencia_planalto import Evidencia
    e = extrair(pagina('<p><b>Revo</b><i>gada</i> pela Lei nº 456, de 2005</p>'))
    assert isinstance(e, Evidencia)
    assert e.trecho == 'Revogada pela Lei nº 456, de 2005'
    assert extrair(pagina('', depois=NOTA)) is None


@pytest.mark.parametrize("nota", [
    '<p>Revogada pela Lei nº 456, de 2005, exceto o art. 2º</p>',
    '<p>Revogada pela Lei nº 456, de 2005</p><p>Ressalvado o art. 2º</p>',
    '<p>Revogada pela Lei nº 456, de 2005</p><p>Revigorada pela Lei nº 789</p>',
    '<p><s>Revogada pela Lei nº 456, de 2005</s></p>',
    '<strike><p>Revogada pela Lei nº 456, de 2005</p></strike>',
    '<p><del>Revogada pela Lei nº 456, de 2005</del></p>',
    '<p style="text-decoration: line-through">Revogada pela Lei nº 456, de 2005</p>',
    '<p>Revogada pela Lei nº <s>456</s>789, de 2005</p>',
    '<p>Revogada parcialmente pela Lei nº 456, de 2005</p>',
    '<p>Revogada pela Lei nº 456, de 2005, a partir de 2030</p>',
    '<p>Vigência encerrada</p>',
    '<p>Cassado</p>',
    '<p>Sem revogação registrada</p>',
    '<p>Convertida na Lei nº 456, de 2005</p>',
    '<p>Perdeu eficácia</p>',
    '<p>Revogada</p>',
    '<p>O art. 2º foi revogado pela Lei nº 456, de 2005</p>',
    '<p hidden>Revogada pela Lei nº 456, de 2005</p>',
    '<p class="riscada">Revogada pela Lei nº 456, de 2005</p>',
    '<p>Revogada pela Lei nº 456, de 2005</p><p>Vigente</p>',
])
def test_duvida_nao_revoga_obra(nota):
    assert_indicio(extrair(pagina(nota)))

@pytest.mark.parametrize("nota", [
    "Perdeu eficácia", "Convertida na Lei nº 456, de 2005",
    "Vigência encerrada", "Revogada pela Lei nº 456, de 2005",
])
def test_mp_exige_tratamento_temporal_proprio(nota):
    assert_indicio(extrair(pagina(f'<p>{nota}</p>', especie="MEDIDA PROVISÓRIA")))

def test_nota_do_dispositivo_nao_revoga_obra():
    assert extrair(pagina('', depois='<p>Revogada pela Lei nº 456, de 2005</p>')) is None

def test_nota_antes_da_epigrafe_nao_revoga():
    assert_indicio(extrair(pagina('', antes='<p>Revogada pela Lei nº 456, de 2005</p>')))

@pytest.mark.parametrize('extra', [
    ' ressalvado o art. 2º',
    '<p>Revogada pela Lei nº 789, de 2006</p>',
    '<style>p { text-decoration: line-through }</style>',
    '<link rel="stylesheet" href="estilo.css">',
])
def test_ressalva_solta_duplicidade_e_css(extra):
    assert_indicio(extrair(pagina('<p>Revogada pela Lei nº 456, de 2005</p>' + extra)))

@pytest.mark.parametrize('url,capture_id', [
    ('https://example.com/ccivil_03/leis/l123.htm', 'c'),
    ('https://www.planalto.gov.br.evil/ccivil_03/leis/l123.htm', 'c'),
    (URL, ''), (URL, ' '),
])
def test_sem_referencia_de_captura_admissivel(url, capture_id):
    from freoa_verifica.vigencia_planalto import extrair_revogacao

    assert extrair_revogacao(
        pagina('<p>Revogada pela Lei nº 456, de 2005</p>'),
        capture_id=capture_id, url=url, ano_captura=2026,
    ) is None

@pytest.mark.parametrize('palavra', [
    'Revigorada', 'Ressalvado', 'Exceto', 'Salvo', 'Parcialmente',
    'Restabelecida', 'Vigente', 'Vigência', 'Eficácia', 'Convertida',
    'Cassado', 'Mantido', 'Preservado', 'Suspenso',
])
def test_veto_fragmentado_em_inline(palavra):
    for corte in range(1, len(palavra)):
        extra = f'<p><span>{palavra[:corte]}</span><b>{palavra[corte:]}</b> o art. 2.</p>'
        assert_indicio(extrair(pagina(NOTA + extra)))

@pytest.mark.parametrize('texto', [
    'Em vigor por força da Lei nº 789, de 2006',
    'Volta a vigorar por força da Lei nº 789, de 2006',
    'Os artigos 2º e 3º continuam em vigor.',
    'Os efeitos do art. 2º subsistem.',
    'Aplicável novamente desde 2006.',
    'Situação sujeita à decisão indicada no link.',
])
@pytest.mark.parametrize('envoltoria', ['<p>{}</p>', '<span>{}</span>', '{}'])
def test_contexto_editorial_nao_resolvido(texto, envoltoria):
    assert_indicio(extrair(pagina(NOTA + envoltoria.format(texto))))

@pytest.mark.parametrize('prefixo', ['Art. 2º', 'CAPÍTULO II', 'TÍTULO II'])
@pytest.mark.parametrize('sufixo', ['ressalvado da revogação.', 'continua aplicável.'])
def test_referencia_editorial_nao_e_corpo(prefixo, sufixo):
    assert_indicio(extrair(pagina(NOTA + f'<p>{prefixo} {sufixo}</p>')))

@pytest.mark.parametrize('rel', ['StyleSheet', ' stylesheet ', 'alternate STYLESHEET'])
def test_tokens_rel_css(rel):
    assert_indicio(extrair(pagina(f'<link rel="{rel}" href="data:text/css,p%7Btext-decoration:line-through%7D">' + NOTA)))

@pytest.mark.parametrize('style', [
    r'text-decoration: l\69ne-through', r'text-decor\61tion:line-through',
    'text-decoration:/* comentário */line-through',
    'text-decoration:var(--marca)', 'all:inherit',
])
def test_css_nao_interpretavel(style):
    assert_indicio(extrair(pagina(f'<div style="{style}">{NOTA}</div>')))

@pytest.mark.parametrize('extra', [
    '<p>O PRESIDENTE DA REPÚBLICA ressalvou o art. 2.</p>',
    '<table><tr><td>Dispõe sobre assunto. Os artigos 2 e 3 continuam ativos.</td></tr></table>',
    '<table><tr><td>Dispõe sobre assunto, mas a revogação acima não alcança os artigos 2 e 3.</td></tr></table>',
    '<table><tr><td>Dispõe sobre assunto (a nota acima foi anulada).</td></tr></table>',
    '<table><tr><td>Dispõe sobre assunto sintético.</td></tr></table>',
])
def test_contexto_ambiguo_em_preambulo_ou_ementa(extra):
    assert_indicio(extrair(pagina(NOTA + extra)))

@pytest.mark.parametrize('marca', ['<!-- comentário -->', '<?instrucao dado?>'])
def test_no_nao_textual_na_nota_abstem_sem_excecao(marca):
    assert_indicio(extrair(pagina(NOTA.replace('</p>', marca + '</p>'))))

@pytest.mark.parametrize('tag', ['p', 'td', 'div'])
@pytest.mark.parametrize('extra', [
    'que o art. 2 continua em vigor.',
    'A revogação abaixo não alcança os artigos 2 e 3.',
    'A nota acima foi anulada.',
    'Situação sujeita à decisão indicada no link.',
])
@pytest.mark.parametrize('fronteira', ['epigrafe', 'preambulo'])
def test_fronteira_nao_descarta_texto_editorial(tag, extra, fronteira):
    data = pagina(NOTA).decode()
    original = ('LEI Nº 123, DE 1 DE JANEIRO DE 2000.' if fronteira == 'epigrafe'
                else 'O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:')
    data = data.replace(f'<p>{original}</p>', f'<{tag}>{original} {extra}</{tag}>')
    assert_indicio(extrair(data.encode()))

@pytest.mark.parametrize('tag', ['p', 'td', 'div'])
@pytest.mark.parametrize('marca', ['s', 'strike', 'del'])
def test_falso_preambulo_tachado_nao_esconde_revigoramento(tag, marca):
    extra = (f'<{tag}><{marca}>O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:</{marca}></{tag}>'
             '<p>Revigorada pela Lei 789.</p>')
    assert_indicio(extrair(pagina(NOTA + extra)))

@pytest.mark.parametrize('envoltoria', [
    '<template>{}</template>', '<dialog>{}</dialog>', '<dialog open>{}</dialog>',
    '<div popover>{}</div>', '<details>{}</details>', '<details open>{}</details>',
    '<select>{}</select>', '<object>{}</object>', '<svg>{}</svg>',
    '<div hidden>{}</div>', '<div style="display:none">{}</div>',
])
@pytest.mark.parametrize('alvo', ['nota', 'epigrafe', 'preambulo'])
def test_apresentacao_incerta_na_nota_e_fronteiras(envoltoria, alvo):
    data = pagina(NOTA).decode()
    trecho = {'nota': NOTA, 'epigrafe': '<p>LEI Nº 123, DE 1 DE JANEIRO DE 2000.</p>',
              'preambulo': '<p>O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:</p>'}[alvo]
    assert_indicio(extrair(data.replace(trecho, envoltoria.format(trecho)).encode()))


@pytest.mark.parametrize('antes', [
    '<p>Casa Civil</p><p>Presidência da República</p>',
    '<p>Presidência da República</p><p>Casa Civil</p><p>Secretaria-Geral</p>',
])
def test_cabecalho_institucional_ordem_e_alternativas(antes):
    assert_indicio(extrair(pagina(antes=antes)))


@pytest.mark.parametrize('tag', ['span', 'center', 'b'])
def test_segunda_epigrafe_fora_blocos(tag):
    assert_indicio(extrair(pagina(depois=f'<{tag}>LEI Nº 789, DE 2 DE MARÇO DE 2005.</{tag}>')))


@pytest.mark.parametrize('palavra', [
    'Repristinado', 'Sem efeito', 'Revigorado', 'Restabelecido',
])
def test_veto_global_fragmentado_todos_cortes(palavra):
    for corte in range(1, len(palavra)):
        extra = f'<p>Art. 2º <b>{palavra[:corte]}</b><i>{palavra[corte:]}</i>.</p>'
        assert_indicio(extrair(pagina(depois=extra)))


@pytest.mark.parametrize('extra', [
    '<p>Texto compilado</p><p>Texto compilado</p>',
    '<p>Texto compilado</p>' + NOTA,
])
def test_slot_repetido_ou_fora_ordem(extra):
    assert_indicio(extrair(pagina(NOTA + extra)))


@pytest.mark.parametrize('data', [b'', b'<p>Revogada pela Lei 456</p>'])
def test_documento_sem_limites_nao_revoga(data):
    if data:
        assert_indicio(extrair(data))
    else:
        assert extrair(data) is None


@pytest.mark.parametrize('sufixo', ['..', '...)', '.).'])
def test_nota_pontuacao_repetida(sufixo):
    nota = 'Revogada pela Lei nº 456, de 2005' + sufixo
    if ')' in sufixo:
        nota = '(' + nota
    assert_indicio(extrair(pagina(f'<p>{nota}</p>')))


@pytest.mark.parametrize('nome', [
    'planalto_lei_6404_1976', 'planalto_lei_6385_1976',
    'planalto_lei_10406_2002', 'planalto_lei_10303_2001',
    'planalto_lei_14195_2021', 'planalto_lei_14430_2022',
])
def test_capturas_reais_alcancam_dom_e_preservam_corpo(nome, monkeypatch):
    from freoa_verifica import vigencia_planalto as vp
    original = vp.html.document_fromstring
    raizes = []

    def observar(*args, **kwargs):
        root = original(*args, **kwargs)
        raizes.append(root)
        return root

    monkeypatch.setattr(vp.html, 'document_fromstring', observar)
    assert extrair(load_fixture(nome)) is None
    assert len(raizes) == 1
    blocos = vp._blocos(raizes[0])
    if nome == 'planalto_lei_14430_2022':
        assert not vp._epigrafe_unica(raizes[0], blocos)
    else:
        assert vp._epigrafe_unica(raizes[0], blocos)
    fim = next(i for i, b in enumerate(blocos)
               if vp._INICIO_PREAMBULO.match(vp._texto(b)))
    assert any('revogad' in vp._texto(b).lower() for b in blocos[fim:])


@pytest.mark.parametrize('clausula', ['N2', 'N3', 'N4', 'N5', 'N6', 'N7'])
def test_mutacao_em_memoria_derruba_regressao(clausula, monkeypatch):
    from freoa_verifica import vigencia_planalto as vp
    casos = {
        'N2': ('_veto_documento', lambda *a: False,
               lambda: test_n2_atributos_fora_regiao('<meta http-equiv="refresh" content="0">')),
        'N3': ('_sem_residuo', lambda *a: True,
               lambda: test_contexto_editorial_nao_resolvido('ressalvado', '{}')),
        'N5': ('_apresentacao', lambda *a: True,
               lambda: test_n5_body('link="#ffffff"')),
        'N6': ('_antigo', lambda *a: True, lambda: test_n6_recente(2026)),
        'N7': ('_veto_global', lambda *a: False, lambda: test_n7_veto_no_corpo('revigorado')),
    }
    if clausula == 'N4':
        original = vp._slots

        def sem_nota_neutra_fechada(blocos, preambulo):
            return original([b for b in blocos if vp._texto(b) != 'Vide Lei 789'], preambulo)

        alvo, mutante, regressao = ('_slots', sem_nota_neutra_fechada,
                                   lambda: test_n4_notas_nao_neutras('Vide Lei 789'))
    else:
        alvo, mutante, regressao = casos[clausula]
    regressao()
    monkeypatch.setattr(vp, alvo, mutante)
    with pytest.raises(AssertionError):
        regressao()


def test_d5_segunda_epigrafe_center_em_div():
    from freoa_verifica import vigencia_planalto as vp
    segunda = 'LEI Nº 789, DE 2 DE MARÇO DE 2005.'
    assert vp._EPIGRAFE.fullmatch(segunda)
    assert_indicio(extrair(pagina(depois=f'<div>Art. 2 Texto.<center>{segunda}</center></div>')))


@pytest.mark.parametrize('corpo', [
    '<p>Art. 2 A nota ficou sem</p><p>efeito.</p>',
    '<p>Art. 2 A nota ficou sem<br>efeito.</p>',
])
def test_d5_sem_efeito_entre_blocos_e_br(corpo):
    assert_indicio(extrair(pagina(depois=corpo)))


@pytest.mark.parametrize('tag', ['center', 'section', 'article', 'h2', 'blockquote', 'pre'])
def test_segunda_epigrafe_bloco_aninhado(tag):
    segunda = 'LEI Nº 789, DE 2 DE MARÇO DE 2005.'
    assert_indicio(extrair(pagina(depois=f'<div>Art. 2 Texto.<{tag}>{segunda}</{tag}></div>')))


@pytest.mark.parametrize('separador', ['</div><div>', '</td><td>', '<br>', '<hr>'])
def test_sem_efeito_separadores_de_fluxo(separador):
    assert_indicio(extrair(pagina(depois=f'<div>Art. 2 sem{separador}efeito.</div>')))


@pytest.mark.parametrize('abertura', ['Dispõe', 'Altera', 'Institui'])
@pytest.mark.parametrize('restante', [
    'sobre assunto, a nota acima foi anulada.',
    'sobre assunto, somente os artigos 1 e 2 foram atingidos.',
    'sobre assunto, o aviso acima está errado.',
    'sobre assunto, a anotação se refere a outra lei.',
    'sobre assunto inteiramente novo.',
])
def test_r2_ementa_sem_continuacao_livre(abertura, restante):
    data = pagina().decode().replace(modelo_real()[1], f'{abertura} {restante}')
    assert_indicio(extrair(data.encode()))


@pytest.mark.parametrize('sufixo', [
    ', a nota acima foi anulada.',
    ', somente os artigos 1 e 2 foram atingidos.',
])
def test_r2_ementa_atestada_nao_admite_sufixo(sufixo):
    ementa = modelo_real()[1]
    assert_indicio(extrair(pagina().decode().replace(ementa, ementa[:-1] + sufixo).encode()))


@pytest.mark.parametrize('palavra', ['Revigorada', 'repristinação', 'restabelecimento', 'sem efeito'])
@pytest.mark.parametrize('char', ['\u00ad', '\u200b', '\u200c', '\u200d', '\u2060', '\ufeff', '\u202e', '\x01'])
@pytest.mark.parametrize('forma', ['literal', 'entidade', 'inline'])
def test_r2_veto_global_caracteres_ambiguos(palavra, char, forma):
    for corte in range(1, len(palavra)):
        insercao = f'&#{ord(char)};' if forma == 'entidade' else char
        if forma == 'inline':
            insercao = f'<span>{char}</span>'
        corpo = f'<p>Art. 2 A lei foi {palavra[:corte]}{insercao}{palavra[corte:]}.</p>'
        assert_indicio(extrair(pagina(depois=corpo)))


def test_r2_ementa_integral_atestada():
    from freoa_verifica import vigencia_planalto as vp
    assert vp._EMENTAS == {modelo_real()[1]}


@pytest.mark.parametrize('guarda', ['ementa', 'caracteres'])
def test_r2_mutacao_das_correcoes(guarda, monkeypatch):
    from freoa_verifica import vigencia_planalto as vp
    if guarda == 'ementa':
        texto = 'Dispõe sobre assunto, a nota acima foi anulada.'

        def regressao():
            test_r2_ementa_sem_continuacao_livre('Dispõe', texto.split(' ', 1)[1])

        alvo, mutante = '_EMENTAS', {modelo_real()[1], texto}
    else:
        def regressao():
            test_r2_veto_global_caracteres_ambiguos('Revigorada', '\u00ad', 'literal')

        alvo, mutante = '_caracteres', lambda texto: True
    regressao()
    monkeypatch.setattr(vp, alvo, mutante)
    with pytest.raises(AssertionError):
        regressao()


@pytest.mark.parametrize('palavra', ['revigorada', 'repristinação', 'restabelecimento', 'sem efeito'])
@pytest.mark.parametrize('insercao', [
    '<span hidden>XXX</span>', '<span style="display:none">XXX</span>',
    '<font color="#ffffff">XXX</font>', '<span title="x">XXX</span>',
    '<span style="visibility:hidden">XXX</span>', '<input value="XXX">',
    '<dialog>XXX</dialog>', '<span popover>XXX</span>',
])
def test_r3_veto_global_apresentacao(palavra, insercao):
    for corte in range(1, len(palavra)):
        corpo = f'<p>Art. 2 A lei foi {palavra[:corte]}{insercao}{palavra[corte:]}.</p>'
        assert_indicio(extrair(pagina(depois=corpo)))


@pytest.mark.parametrize('extra', [
    '<input value="A lei foi revigorada">',
    '<img alt="A lei foi repristinada">',
    '<textarea>A lei foi restabelecida</textarea>',
    '<select><option>A lei ficou sem efeito</option></select>',
])
def test_r3_veto_global_texto_substituido(extra):
    assert_indicio(extrair(pagina(depois=extra)))


@pytest.mark.parametrize('envoltoria', ['<br>{}', '<hr>{}', '<span>{}</span>', '<b>{}</b>', '{}', '<span>LEI</span>{}'])
@pytest.mark.parametrize('bloco', ['div', 'p', 'td'])
def test_r3_epigrafe_dentro_bloco_terminal(envoltoria, bloco):
    segunda = 'LEI Nº 789, DE 2 DE MARÇO DE 2005.'
    if envoltoria.startswith('<span>LEI'):
        segunda = segunda[3:]
    corpo = f'<{bloco}>Art. 2 Texto.{envoltoria.format(segunda)}</{bloco}>'
    assert_indicio(extrair(pagina(depois=corpo)))


@pytest.mark.parametrize('guarda', ['apresentacao', 'epigrafe'])
def test_r3_mutacao_das_correcoes(guarda, monkeypatch):
    from freoa_verifica import vigencia_planalto as vp
    if guarda == 'apresentacao':
        alvo = '_elementos_legiveis'

        def regressao():
            test_r3_veto_global_apresentacao('revigorada', '<span hidden>XXX</span>')
    else:
        alvo = '_sem_epigrafes_adicionais'

        def regressao():
            test_r3_epigrafe_dentro_bloco_terminal('<br>{}', 'div')

    regressao()
    monkeypatch.setattr(vp, alvo, lambda *a: True)
    with pytest.raises(AssertionError):
        regressao()


# Rodada 4: sintéticos em memória; N4-U e N5-H acrescentam só recusas.
@pytest.mark.parametrize('bloco', ['p', 'div', 'td'])
@pytest.mark.parametrize('envoltoria', ['<br>{}', '<span>{}</span>', '<b>{}</b>', ' {}'])
def test_r4_reproducao(bloco, envoltoria):
    texto = 'MEDIDA PROVISÓRIA Nº 789, DE 2 DE MARÇO DE 2005.'
    assert_indicio(extrair(pagina(depois=f'<{bloco}>Art. 2 Texto.{envoltoria.format(texto)}</{bloco}>')))


def test_r4_reproducao_literal():
    assert_indicio(extrair(pagina(depois='<div>Art. 2 Texto.<br>MEDIDA PROVISÓRIA Nº 789, DE 2 DE MARÇO DE 2005.</div>')))


_R4_POSICOES = [
    '<p>{}</p>',
    *[f'<{b}>Art. 2 Texto.<{quebra}>{{}}</{b}>' for b in ['div', 'p', 'td'] for quebra in ['br', 'hr']],
    '<span>{}</span>', '<b>{}</b>', 'Outro texto {}', '<span>Outro texto </span>{}',
    'head',
]


@pytest.mark.parametrize('especie', [
    'Medida Provisória', 'Emenda Constitucional', 'Lei Delegada', 'Decreto Legislativo',
    'Resolução', 'Portaria', 'Ato Institucional', 'Lei', 'Lei Complementar', 'Decreto', 'Decreto-Lei', 'NORMA',
])
@pytest.mark.parametrize('data', [', DE 2 DE MARÇO DE 2005.', ', DE 2005', ', DE 2.3.2005', ''])
@pytest.mark.parametrize('caixa', ['upper', 'title', 'lower'])
@pytest.mark.parametrize('marcador', ['Nº', 'N°', 'No', 'N.', 'N.º', 'N ', 'Nºs', 'Nr.', 'Nro', 'Núm.', 'Número'])
@pytest.mark.parametrize('posicao', _R4_POSICOES)
def test_r4_invariancia(especie, data, caixa, marcador, posicao):
    texto = getattr(f'{especie} {marcador} 789{data}', caixa)()
    if posicao == 'head':
        entrada = pagina().replace(b'</head>', f'<title>{texto}</title></head>'.encode())
    else:
        entrada = pagina(depois=posicao.format(texto))
    assert_indicio(extrair(entrada))


@pytest.mark.parametrize('texto', [
    'LEI N<b>º</b> 789', 'LEI Nº<br>789', 'LEI N<br>º 789',
    'N&ordm; 789', 'N&#186; 789', 'N<sup>o</sup> 789', 'Leis nºs 789 e 790',
])
def test_r4_marcador_fragmentado(texto):
    assert_indicio(extrair(pagina(depois=f'<p>Art. 2 {texto}</p>')))


def test_r4_abstencao_deliberada():
    # N4-U recusa deliberadamente referência a outro ato no corpo.
    assert_indicio(extrair(pagina(depois='<p>Art. 2 Aplica-se a Lei nº 9.457, de 1997.</p>')))


def test_r4_limite_sem_marcador():
    from freoa_verifica.vigencia_planalto import Evidencia
    # Limite declarado: número sem marcador não é epígrafe para N4-U.
    assert isinstance(extrair(pagina(depois='<p>Art. 2 LEI 789/2005.</p>')), Evidencia)


def test_r4_epigrafe_sobrescrito():
    from freoa_verifica.vigencia_planalto import Evidencia
    entrada = pagina().replace('LEI Nº 123'.encode(), b'LEI N<sup>o</sup> 123')
    assert isinstance(extrair(entrada), Evidencia)


@pytest.mark.parametrize('href', [
    'java&#9;script:alert(1)', 'vb&#10;script:x', 'da&#13;ta:x',
    'javascript:alert(1)', 'JAVASCRIPT:x', ' javascript:x', '&#1;javascript:x',
    'javascript&colon;alert(1)', 'java&Tab;script:x', 'java&NewLine;script:x', 'javascript&#x3a;x',
    'mailto:a@b', 'ftp://x/y', 'x y.htm', '', r'a\b', 'a?x=1&amp;y=2', 'http://', 'https://a/https://b',
])
def test_r4_href_negativo(href):
    assert_indicio(extrair(pagina(nota=f'<p><a href="{href}">Revogada pela Lei nº 456, de 2005</a></p>')))


def test_r4_href_corpo():
    assert_indicio(extrair(pagina(depois='<p><a href="mailto:a@b">Texto</a></p>')))


def test_r4_href_head():
    assert_indicio(extrair(pagina().replace(b'</head>', b'<link rel="icon" href="javascript:x"></head>')))


@pytest.mark.parametrize('href', [
    'l456.htm', '../L6404consol.htm#art4§1', 'https://www.planalto.gov.br/ccivil_03/leis/l456.htm', '#art1',
])
def test_r4_href_positivo(href):
    from freoa_verifica.vigencia_planalto import Evidencia
    assert isinstance(extrair(pagina(nota=f'<p><a href="{href}">Revogada pela Lei nº 456, de 2005</a></p>')), Evidencia)


@pytest.mark.parametrize('caso', ['literal', 'invariancia', 'tab', 'mailto', 'vazio'])
def test_r4_mutacao(caso, monkeypatch):
    import re
    from freoa_verifica import vigencia_planalto as vp
    if caso in {'literal', 'invariancia'}:
        alvo, mutante = '_marcadores_exatos', lambda *a: True
        if caso == 'literal':
            regressao = test_r4_reproducao_literal
        else:
            def regressao():
                test_r4_invariancia('NORMA', '', 'lower', 'Número', '<p>{}</p>')
    else:
        alvo = '_href_admitido'
        mutante = lambda v: not re.match(r'\s*(?:javascript|data|vbscript):', v, re.I)

        def regressao():
            test_r4_href_negativo({'tab': 'java&#9;script:alert(1)', 'mailto': 'mailto:a@b', 'vazio': ''}[caso])

    regressao()
    monkeypatch.setattr(vp, alvo, mutante)
    with pytest.raises(AssertionError):
        regressao()


@pytest.mark.parametrize('fechamento', ['</body>', '</html>', '</BODY ></HTML>'])
@pytest.mark.parametrize('quebra', ['\n', '\r\n'])
@pytest.mark.parametrize('encoding', ['utf-8', 'cp1252'])
def test_ci_fechamento_prematuro_preserva_corpo_sem_evidencia(fechamento, quebra, encoding, monkeypatch):
    # Sintético em memória: fechamento dentro do preâmbulo, como na L10406.
    from freoa_verifica import vigencia_planalto as vp

    texto = pagina(depois='<p>Art. 2º Sentinela final.</p>').decode()
    texto = texto.replace(PREAMBULO + '</p>', PREAMBULO + fechamento + '</p>')
    texto = texto.replace('><', '>' + quebra + '<').replace('utf-8', encoding)
    original = vp.html.document_fromstring
    raizes = []

    def observar(*args, **kwargs):
        root = original(*args, **kwargs)
        raizes.append(root)
        return root

    monkeypatch.setattr(vp.html, 'document_fromstring', observar)
    assert_indicio(extrair(texto.encode(encoding)))
    assert len(raizes) == 1
    assert 'Sentinela final.' in raizes[0].text_content()


@pytest.mark.parametrize('quebra', [b'\n', b'\r\n'])
def test_ci_captura_codigo_civil_preserva_corpo_com_finais_de_linha(quebra, monkeypatch):
    # Derivado em memória; a captura original e seu hash não são alterados.
    from freoa_verifica import vigencia_planalto as vp

    data = load_fixture('planalto_lei_10406_2002').replace(b'\r\n', b'\n').replace(b'\n', quebra)
    original = vp.html.document_fromstring
    raizes = []

    def observar(*args, **kwargs):
        root = original(*args, **kwargs)
        raizes.append(root)
        return root

    monkeypatch.setattr(vp.html, 'document_fromstring', observar)
    assert extrair(data) is None
    assert len(raizes) == 1
    assert 'revogad' in raizes[0].text_content().lower()


@pytest.mark.parametrize('trecho', [
    '<span title="</body></html>">Texto</span>',
    '<!-- </body></html> -->',
    '<script>var x = "</body></html>";</script>',
    '<style>p:after{content:"</body></html>"}</style>',
    '<![CDATA[ </body></html> ]]>',
])
def test_ci_fechamento_em_contexto_lexico_nao_e_reescrito(trecho):
    from freoa_verifica import vigencia_planalto as vp

    texto = pagina(NOTA + trecho).decode()
    assert vp._sem_fechamentos_prematuros(texto) == texto
    assert_indicio(extrair(texto.encode()))


def test_ci_fechamento_nao_fabrica_marcacao_ou_entidade():
    from freoa_verifica import vigencia_planalto as vp

    texto = '<html><body><p><</body>s> &ati</html>lde;</p></body></html>'
    assert vp._sem_fechamentos_prematuros(texto) == (
        '<html><body><p><<!---->s> &ati<!---->lde;</p></body></html>'
    )
