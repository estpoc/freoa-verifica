"""0102: o oráculo descreve caminhos escritos, independentemente do parser."""

from dataclasses import dataclass
from itertools import permutations, product
import json
from pathlib import Path

import pytest

from freoa_verifica.citation import extract, parse_one


@pytest.mark.parametrize('letter', list('ivxlcdm'))
@pytest.mark.parametrize(('parent', 'path'), [
    ('art. 1', 'art1'),
    ('art. 1, \u00a7 1\u00ba', 'art1.par1'),
    ('art. 1, I', 'art1.inc1'),
])
def test_alinea_minuscula_sem_rotulo_nao_vira_inciso(letter, parent, path):
    text = f'{parent}, {letter}, da Lei 9.999/2000'
    for cite in [parse_one(text), *extract(text)]:
        assert cite.path == f'{path}.ali-{letter}'
        assert cite.confidence == 'exata'
        assert cite.flags == []


def test_lista_longa_nao_reprocessa_grupo_para_cada_artigo(monkeypatch):
    from freoa_verifica import citation

    work = parse_one('Lei 6.404/1976').work
    original = citation._agrupar_cobertura
    visits = 0

    def count(tokens):
        nonlocal visits
        visits += len(tokens)
        return original(tokens)

    monkeypatch.setattr(citation, '_agrupar_cobertura', count)
    text = 'arts. ' + ', '.join(str(n) for n in range(1, 101)) + ' da Lei 6.404/1976'
    # Entrada sintética da cobertura: a janela do extrator limita listas longas.
    cites = [citation.Citation('norma', text, (0, len(text)), work=work, path=f'art{n}')
             for n in range(1, 101)]
    cites = citation._verificar_cobertura(text, cites)
    assert {c.path for c in cites} == {f'art{n}' for n in range(1, 101)}
    assert all(c.confidence == 'exata' for c in cites)
    assert visits <= 4 * len(text)


@dataclass(frozen=True)
class Spec:
    text: str
    paths: tuple[str, ...]
    pure: bool = False
    unlabeled_article: bool = False


def generated():
    """Produto dos eixos; os caminhos vêm da especificação, não da extração."""
    for level, join, label, case, order, work in product(
        range(5), ['e', 'ou', 'a', 'até', ',', ';', '/', 'c/c', 'bem como'],
        range(6), range(3), range(3), ['Lei 6.404/1976', 'Constituição Federal'],
    ):
        romans = [('II', 'III'), ('ii', 'iii'), ('iI', 'iII')][case]
        letters = [('a', 'b'), ('A', 'B'), ('a', 'B')][case]
        labels = [
            ['artigo', 'art.', 'arts.', '', 'art.', 'art.'],
            ['parágrafo', '§', '§§', '', '§', '§'],
            ['inciso', 'inc.', 'incisos', '', 'inciso', 'inciso'],
            ['alínea', 'al.', 'alíneas', '', 'alínea', 'alínea'],
            ['item', 'item', 'itens', '', 'item', 'item'],
        ][level][label]
        values = [('100', '101'), ('1º', '2º'), romans, letters, ('1', '2')][level]
        if level == 3 and label in (4, 5):
            values = tuple(f"'{v}'" if label == 4 else f'({v})' for v in values)
        fragment = f'{labels} {values[0]} {join} {values[1]}'
        # Sem o primeiro rótulo, conservar o segundo: "art. 100, 1 e 2"
        # escreve uma lista de artigos, não dois parágrafos/itens.
        if label == 3 and level in (1, 4):
            second_label = '§' if level == 1 else 'item'
            fragment = f'{values[0]} {join} {second_label} {values[1]}'
        parent = ['', 'art. 100', 'art. 100', 'inciso I do art. 100', 'art. 100, I'][level]
        chain = fragment if not parent else (
            f'{fragment} do {parent}' if order == 1 else f'{parent}, {fragment}'
        )
        text = f'{work}, {chain}' if order == 2 else f'{chain} da {work}'
        paths = [
            ('art100', 'art101'), ('art100.par1', 'art100.par2'),
            ('art100.inc2', 'art100.inc3'), ('art100.inc1.ali-a', 'art100.inc1.ali-b'),
            ('art100.inc1.item1', 'art100.inc1.item2'),
        ][level]
        yield Spec(text, paths, level == 0 and join in ('e', ',') and bool(labels), level == 0 and not labels)


GENERATED = list(generated())
BAD = [
    'art. 100, inciso I e II, alínea a', 'art. 100, inciso iI', 'art. 100, iI',
    'art. 100, I, C, alínea a', 'art. 100, I, C e alínea a',
    'art. 100, I, C e al. a', 'art. 100, I, c e a',
    '§§ 1º e 2º do art. 100', 'alíneas a e b do inciso I do art. 100',
    'art. 100, parágrafo único e § 2º', 'art. 100, § 1º-A e § 2º',
    'arts. 3º, 4º e 5º, I',
] + [
    f'art. 100, I, {tail}' for x, y in permutations('abcdefg', 2)
    for tail in (f'{x.upper()} e alínea {y}', f'{x.upper()} e al. {y}', f'{x} e {y}')
]

CONTROLS = [
    ('ART. 150, VI, C, DA CONSTITUIÇÃO FEDERAL', 'art150.inc6.ali-c'),
    ('art. 5º, LXXVIII, da Constituição Federal', 'art5.inc78'),
] + [(f'{device} da Lei 6.404/1976', path) for device, path in [
    ('inciso I do caput do art. 16', 'art16.caput.inc1'),
    ('art. 1º, § 1º, I, a', 'art1.par1.inc1.ali-a'),
    ('§ 2º do art. 8º', 'art8.par2'), ('art. 100, I, item 2', 'art100.inc1.item2'),
    ('art. 116, parágrafo único', 'art116.parunico'),
    ('art. 4-A', 'art4-A'),
    ('art. 100, I, "a"', 'art100.inc1.ali-a'), ('art. 100, I, (a)', 'art100.inc1.ali-a'),
    ('art. 100, I, alínea a', 'art100.inc1.ali-a'), ('art. 100, I, al. a', 'art100.inc1.ali-a'),
    ('alínea a do inciso I do art. 100', 'art100.inc1.ali-a'),
    ('caput do art. 5º', 'art5.caput'), ('art. 109, inciso II', 'art109.inc2'),
    ('art. 62, inciso I, alínea a', 'art62.inc1.ali-a'),
    ('art. 254-A', 'art254-A'), ('artigo 100', 'art100'), ('ART. 100', 'art100'),
    ('art. 100, I', 'art100.inc1'), ('art. 100, II', 'art100.inc2'),
    ('art. 100, III', 'art100.inc3'), ('art. 100, IV', 'art100.inc4'),
    ('art. 100, V', 'art100.inc5'), ('art. 100, VI', 'art100.inc6'),
    ('art. 100, VII', 'art100.inc7'), ('art. 100, VIII', 'art100.inc8'),
    ('art. 100, § 1º', 'art100.par1'), ('art. 100, § 2º', 'art100.par2'),
]] + [('Lei 6.404/1976, art. 100', 'art100'), ('Lei 6.404/1976, art. 109, II', 'art109.inc2')]


@pytest.mark.parametrize('spec', GENERATED, ids=lambda s: s.text)
def test_t1_nenhum_atomo_omitido(spec):
    one = parse_one(spec.text)
    if spec.unlabeled_article:
        # R-C: numeros sem rotulo nao autorizam caminho, mas permitem a obra.
        assert one is None or one.confidence != 'exata' or one.path is None
        assert all(c.confidence != 'exata' or c.path is None for c in extract(spec.text))
        return
    assert one is None or one.confidence != 'exata', (spec, one)
    cites = extract(spec.text)
    exact = [c for c in cites if c.confidence == 'exata']
    if spec.pure:
        assert {c.path for c in cites} == set(spec.paths)
        assert all(c.path in spec.paths for c in exact)
    else:
        assert not exact, (spec, exact)


@pytest.mark.parametrize('work', ['Lei 6.404/1976', 'Constituição Federal'])
@pytest.mark.parametrize('device', BAD)
def test_t2_nominais(device, work):
    text = f'{device} da {work}'
    assert parse_one(text).confidence != 'exata'
    assert all(c.confidence != 'exata' for c in extract(text))


def test_lista_pura_parse_one_e_extract():
    for text, paths in [
        ('art. 100-A e 101 da Lei 6.404/1976', {'art100-A', 'art101'}),
        ('arts. 3º e 4º da Lei 6.404/1976', {'art3', 'art4'}),
    ]:
        assert parse_one(text).confidence == 'provavel'
        assert {(c.path, c.confidence) for c in extract(text)} == {(p, 'exata') for p in paths}


@pytest.mark.parametrize('work', ['Lei nº 8.069/1990', 'Lei 6.404/1976'])
@pytest.mark.parametrize('padding', ['', '  '])
@pytest.mark.parametrize('apelidos', [False, True])
@pytest.mark.parametrize('devices', ['arts. 3º e 4º', 'arts. 3º, 4º e 5º', 'art. 100-A e 101'])
def test_r2_lista_pura_nunca_confirma_apenas_primeiro(work, padding, apelidos, devices):
    text = f'{padding}{devices} da {work}{padding}'
    cite = parse_one(text, apelidos_novos=apelidos)
    if devices == 'arts. 3º e 4º' and work == 'Lei nº 8.069/1990' and not apelidos:
        # P3: test_apelidos_de_uso_corrente::test_padrao_desligado_e_identico_ao_da_base.
        assert (cite.path, cite.confidence, cite.flags) == ('art3', 'exata', [])
    else:
        assert cite.confidence == 'provavel'
        assert 'citacao_composta' in cite.flags
    expected = {'art100-A', 'art101'} if '100-A' in devices else (
        {'art3', 'art4', 'art5'} if '5º' in devices else {'art3', 'art4'}
    )
    assert {(c.path, c.confidence) for c in extract(text, apelidos_novos=apelidos)} == {
        (path, 'exata') for path in expected
    }


def test_r2_fixture_isola_capturas_sem_home_ambiente(tmp_path_factory, monkeypatch):
    from hashlib import sha256

    from freoa_verifica import verify
    from tests.fixture_util import load_fixture

    monkeypatch.delenv('FV_HOME', raising=False)
    populate = verify.populate_from_parsed
    homes = []

    def isolated_populate(*args, **kwargs):
        home = kwargs.get('home')
        # Falha antes de qualquer tentativa de escrita no home real.
        assert home is not None, 'fixture deve isolar armazenamento de capturas'
        assert Path(home).is_relative_to(tmp_path_factory.getbasetemp())
        homes.append(Path(home))
        return populate(*args, **kwargs)

    monkeypatch.setattr(verify, 'populate_from_parsed', isolated_populate)
    fixture = resolver_lsa.__wrapped__(tmp_path_factory)
    try:
        next(fixture)
        assert homes
        body = load_fixture('planalto_lei_6404_1976')
        digest = sha256(body).hexdigest()
        assert (homes[0] / 'blobs' / digest[:2] / digest[2:4] / digest).read_bytes() == body
    finally:
        fixture.close()


@pytest.mark.parametrize('text,path', CONTROLS)
def test_t3_controles(text, path):
    assert (parse_one(text).path, parse_one(text).confidence) == (path, 'exata')
    assert [(c.path, c.confidence) for c in extract(text)] == [(path, 'exata')]


@pytest.mark.parametrize('alias', ['CF', 'CC'])
def test_t9_duas_obras_preserva_contexto_da_sigla(alias):
    text = f'Lei 6.404/1976 e {alias}'
    cite = parse_one(text)
    assert cite.confidence == 'provavel'
    assert 'citacao_composta' in cite.flags


def signature(c):
    return [c.kind, list(c.work.__dict__.values()) if c.work else None, c.path, c.confidence]


def test_t4_monotonicidade():
    rows = json.loads((Path(__file__).parent / 'fixtures/citacao_0102_baseline.json').read_text(encoding='utf-8'))['rows']
    for row in rows:
        for mode in ('parse_one', 'extract'):
            actual = parse_one(row['text']) if mode == 'parse_one' else extract(row['text'])
            actual = ([actual] if actual else []) if mode == 'parse_one' else actual
            for c in actual:
                if c.confidence == 'exata':
                    assert signature(c) in row[mode], (row['text'], mode, signature(c), row[mode])


@pytest.fixture(scope='module')
def resolver_lsa(tmp_path_factory):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.parsers.planalto import parse_planalto
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import MemoryResolver, populate_from_parsed
    from tests.fixture_util import load_fixture, load_meta

    body = load_fixture('planalto_lei_6404_1976')
    entry = load_meta()['planalto_lei_6404_1976']
    document = parse_planalto(body, base_url='https://www.planalto.gov.br/ccivil_03/leis/')
    home = tmp_path_factory.mktemp('lsa')
    conn = connect(home / 'db.sqlite3')
    resolver = MemoryResolver()
    resolver.add(populate_from_parsed(
        conn, home=home, source_id='planalto', work_key=WorkKey('federal', 'lei', '6404', 1976),
        document=document, body=body, url=entry['url'], fetched_at=entry.get('capturado_em'),
        work_date='1976-12-15', label='Lei 6.404/1976', content_type='text/html; charset=windows-1252',
    ))
    yield resolver, document
    conn.close()


def test_t5_captura_real(resolver_lsa, monkeypatch):
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import FLAGS_CONFIANCA_CITACAO, verificar
    from tests.fixture_util import guardar_data_da_captura, load_meta

    guardar_data_da_captura(monkeypatch, load_meta()['planalto_lei_6404_1976']['capturado_em'])

    resolver, document = resolver_lsa
    texts = [f'{d} da Lei 6.404/1976' for d in BAD]
    texts += [s.text for s in GENERATED[::36] if 'Lei' in s.text]
    texts += ['art. 100-A e 101 da Lei 6.404/1976']
    conn = connect(':memory:')
    try:
        for text in texts:
            result = verificar(text, resolver=resolver, persistir=False)
            assert result.run_id is None
            if result.identity.status == 'verified':
                assert result.citation.kind == 'norma', text
                assert result.citation.confidence == 'provavel', text
                assert result.citation.path is None, text
                assert not FLAGS_CONFIANCA_CITACAO.intersection(result.citation.flags), text
                assert result.identity.reason_code == 'OBRA_OK_SEM_CAMINHO', text
                assert result.text.status == result.temporal.status == 'not_assessed', text
            result = verificar(text, resolver=resolver, repo=conn, persistir=True)
            assert result.identity.status != 'verified', text
            assert result.temporal.status != 'vigente_na_fonte', text
            saved = json.loads(conn.execute(
                'SELECT result_json FROM run WHERE id=?', (result.run_id,),
            ).fetchone()[0])
            assert saved['identity']['status'] != 'verified', text
            assert saved['temporal']['status'] != 'vigente_na_fonte', text
    finally:
        conn.close()
    checked = 0
    failures = []
    existing = {p.path for p in document.provisions}
    for text, path in CONTROLS:
        if 'Lei' in text and path in existing and path != 'art100.inc8':
            result = verificar(text, resolver=resolver, persistir=False)
            if result.identity.status != 'verified':
                failures.append((text, result.identity.status, result.identity.reason_code))
            checked += 1
    assert checked >= 20
    assert not failures


def test_t6_flags_e_dispositivo_nao_selecionado():
    import ast
    import inspect

    from freoa_verifica import citation, verify

    tree = ast.parse('\n'.join(inspect.getsource(f) for f in (
        citation._analisar_span, citation._verificar_span, citation._verificar_vizinhanca,
        citation._verificar_entrada, citation._agrupar_cobertura,
    )))
    emitted = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'flags'
                and node.func.attr == 'add'):
            arg = node.args[0]
            emitted.add(arg.value if isinstance(arg, ast.Constant) else getattr(citation, arg.id))
    assert emitted == citation.FLAGS_COBERTURA
    assert emitted <= verify.FLAGS_CONFIANCA_CITACAO
    c = parse_one('§§ 1º e 2º do art. 100 da Lei 6.404/1976')
    assert c.confidence == 'provavel'
    assert c.flags


@pytest.mark.parametrize('suffix', ['e seguintes', 'ss.', '2', 'alínea b'])
def test_parse_one_audita_entrada_inteira(suffix):
    assert parse_one(f'art. 100 da Lei 6.404/1976 {suffix}').confidence == 'provavel'


@pytest.mark.parametrize('letter', ['(a\'', '"a)', "'a”"])
def test_delimitadores_da_alinea_devem_formar_par(letter):
    text = f'art. 100, I, {letter} da Lei 6.404/1976'
    assert parse_one(text).confidence == 'provavel'


def test_r4_obra_sem_caminho_com_atomo_escrito(resolver_lsa):
    text = 'Lei 6.404/1976, §§ 1º e 2º'
    c = parse_one(text)
    assert c.path is None
    assert c.confidence == 'provavel'
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import verificar

    conn = connect(':memory:')
    try:
        result = verificar(text, resolver=resolver_lsa[0], repo=conn, persistir=True)
        assert result.identity.status != 'verified'
        saved = json.loads(conn.execute('SELECT result_json FROM run WHERE id=?', (result.run_id,)).fetchone()[0])
        assert saved['identity']['status'] != 'verified'
    finally:
        conn.close()


ROTULOS_COM_LETRA = [
    ('art. 19, caput, inciso V, alínea e da Lei 13874/2019', 'art19.caput.inc5.ali-e'),
    ('art. 1º do Anexo A da LSA', 'anexo-a/art1'),
]


@pytest.mark.parametrize('text,path', ROTULOS_COM_LETRA)
def test_rotulo_explicito_desambigua_letra_de_conector(text, path):
    assert (parse_one(text).path, parse_one(text).confidence) == (path, 'exata')
    assert [(c.path, c.confidence) for c in extract(text)] == [(path, 'exata')]


DELIMITADOS = [
    text
    for work, atom, delimiters, before in product(
        ['Lei 6.404/1976', 'Constituição Federal'],
        ['§ 2º', 'inciso II', 'alínea b', 'item 2', 'caput', 'Anexo II', 'art. 101'],
        [('(', ')'), ('[', ']'), ('{', '}'), ('«', '»'), ('**', '**'),
         ('`', '`'), (':', ':'), ('(', ''), ('', ']')],
        [False, True],
    )
    for left, right in [delimiters]
    for text in [
        f'{atom} {left}art. 109 da {work}{right}' if before
        else f'art. 109 da {work} {left}{atom}{right}'
    ]
]


@pytest.mark.parametrize('text', DELIMITADOS)
def test_r3_pontuacao_nao_esconde_atomo_adjacente(text):
    cites = extract(text)
    assert cites
    assert all(c.confidence == 'provavel' for c in cites)
    assert parse_one(text).confidence == 'provavel'


def test_r3_delimitadores_na_fachada_com_captura_real(resolver_lsa, tmp_path, monkeypatch):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.service import Verifica
    from tests.fixture_util import guardar_data_da_captura, load_fixture, load_meta

    _, document = resolver_lsa
    entry = load_meta()['planalto_lei_6404_1976']
    guardar_data_da_captura(monkeypatch, entry['capturado_em'])
    with Verifica(home=tmp_path / 'fachada') as svc:
        svc.indexar_obra(
            source_id='planalto', work_key=WorkKey('federal', 'lei', '6404', 1976),
            document=document, body=load_fixture('planalto_lei_6404_1976'),
            url=entry['url'], fetched_at=entry['capturado_em'],
            work_date='1976-12-15', label='Lei 6.404/1976',
            content_type='text/html; charset=windows-1252',
        )
        _conferir_delimitados_na_fachada(svc)


def _conferir_delimitados_na_fachada(svc):
    simple = svc.verificar_texto('art. 109 da Lei 6.404/1976')
    assert simple['citacoes'][0]['identity']['status'] == 'verified'
    for text in DELIMITADOS:
        if 'Lei' not in text:
            continue
        result = svc.verificar_texto(text)
        assert result['citacoes'], text
        for cite in result['citacoes']:
            assert cite['identity']['status'] == 'unknown', text
            assert cite['identity']['reason_code'] == 'ASSOCIACAO_REQUER_CONFERENCIA', text
            assert cite['text']['status'] == 'not_assessed', text


def test_r3_delimitadores_no_verificador_com_captura_real(resolver_lsa):
    from freoa_verifica.verify import verificar

    resolver, _ = resolver_lsa
    for text in DELIMITADOS:
        if 'Lei' in text:
            result = verificar(text, resolver=resolver, persistir=False)
            assert result.identity.status != 'verified', text
            assert result.run_id is None


@pytest.mark.parametrize('atom', ['\u00a7 2\u00ba', 'inciso II', 'al\u00ednea b', 'item 2'])
@pytest.mark.parametrize('closing', [']', ')', '}'])
def test_r2_complemento_posterior_nao_persiste_texto_do_artigo(resolver_lsa, atom, closing, monkeypatch):
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import verificar
    from tests.fixture_util import guardar_data_da_captura, load_meta

    guardar_data_da_captura(monkeypatch, load_meta()['planalto_lei_6404_1976']['capturado_em'])

    resolver, document = resolver_lsa
    text = f'art. 109 da Lei 6.404/1976 {atom}{closing}'
    cite = parse_one(text)
    assert cite.confidence == 'provavel'
    assert 'complemento_de_dispositivo_apos_a_norma' in cite.flags
    trecho = document.current_text('art109')
    control = verificar('art. 109 da Lei 6.404/1976', trecho=trecho, resolver=resolver, persistir=False)
    assert control.identity.status == control.text.status == 'verified'
    conn = connect(':memory:')
    try:
        for persistir in (False, True):
            result = verificar(text, trecho=trecho, resolver=resolver, repo=conn, persistir=persistir)
            assert result.identity.status == 'unknown'
            assert result.identity.reason_code == 'ASSOCIACAO_REQUER_CONFERENCIA'
            assert result.text.status == 'not_assessed'
            assert result.temporal.status == 'unknown'
            if persistir:
                saved = json.loads(conn.execute(
                    'SELECT result_json FROM run WHERE id=?', (result.run_id,),
                ).fetchone()[0])
                assert saved['identity']['status'] == 'unknown'
                assert saved['text']['status'] == 'not_assessed'
                assert saved['temporal']['status'] == 'unknown'
            else:
                assert result.run_id is None
    finally:
        conn.close()


PROSA_LEGITIMA = [
    '(art. 5º da CF/88)',
    'Aplica-se o art. 186 do Código Civil.',
    'nos termos do art. 116 da Lei 6.404/1976, o acionista controlador responde',
    'Base legal: art. 118, § 3º, da Lei 6.404/1976.',
    'Lei 6.404/1976, art. 116: “Trecho.”',
    'art. 5º da CF/88 - fundamento da ordem',
    'art. 5º da CF/88; Outro assunto.',
    'o inciso II do art. 137 da Lei das S.A.',
    'art. 37, XXI, da CF, c/c art. 3º da Lei nº 8.666/1993',
    'art. 4º ou art. 8º, inciso II, da Lei nº 8.069/1990',
    'conforme o art. 5º, LXXVIII, da Constituição Federal e a doutrina',
    'Lei 6.404/1976 — art. 116',
]
VIZINHANCA = [
    'art. 109 da Lei 6.404/1976 e seu inciso II',
    'art. 109 da Lei 6.404/1976, letra b',
    'inciso II, art. 109 da Lei 6.404/1976',
    'art. 109 da Lei 6.404/1976 e seguintes',
]
ENTRADA_INTEIRA = [
    'art. 4º ou art. 8º, inciso II, da Lei nº 8.069/1990',
    'art. 109 da Lei 6.404/1976, especialmente o inciso II',
]
OBRAS = [
    'Lei 6.404/1976 e Lei 8.069/1990',
    'Lei 6.404/1976',
    'A Lei 6.404/1976 dispõe sobre as sociedades por ações.',
    '§§ 1º e 2º do art. 100 da Lei 6.404/1976',
    'Lei 6.404/1976 e CF',
    'Lei 6.404/1976 e CC',
]


def corpus_r15():
    for file in sorted(Path(__file__).parent.rglob('prosa_r15*.jsonl')):
        for line in file.read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                yield row.get('texto', row.get('text'))


def test_t3_sufixo_apos_ordinal_nao_confirma_caminho_truncado():
    text = 'art. 4º-A da Lei 6.404/1976'
    assert parse_one(text).confidence != 'exata'
    assert all(c.confidence != 'exata' for c in extract(text))
    assert len(CONTROLS) >= 30


def test_t5_inciso_revogado(resolver_lsa):
    from freoa_verifica.verify import verificar

    result = verificar('art. 100, VIII, da Lei 6.404/1976', resolver=resolver_lsa[0], persistir=False)
    assert result.identity.status != 'verified'
    assert result.identity.reason_code == 'DISPOSITIVO_REVOGADO'


@pytest.mark.parametrize('text', PROSA_LEGITIMA)
def test_t7_prosa_legitima_identica_a_base(text):
    rows = json.loads((Path(__file__).parent / 'fixtures/citacao_0102_baseline.json').read_text(encoding='utf-8'))['rows']
    row = next(r for r in rows if r['text'] == text)
    assert [signature(c) for c in extract(text)] == row['extract']
    assert [c.flags for c in extract(text)] == row['extract_flags']


@pytest.mark.parametrize('text', list(corpus_r15()))
def test_t8_corpus_sem_flags_de_cobertura(text):
    from freoa_verifica.citation import FLAGS_COBERTURA

    assert all(not FLAGS_COBERTURA.intersection(c.flags) for c in extract(text))


@pytest.mark.parametrize('apelidos', [False, True])
def test_t9_duas_obras_nao_confirmadas(resolver_lsa, apelidos):
    from freoa_verifica.verify import verificar

    cite = parse_one(OBRAS[0], apelidos_novos=apelidos)
    assert cite.confidence == 'provavel'
    assert 'citacao_composta' in cite.flags
    result = verificar(OBRAS[0], resolver=resolver_lsa[0], persistir=False, apelidos_novos=apelidos)
    assert result.identity.status != 'verified'
    for text in OBRAS[1:3]:
        assert parse_one(text, apelidos_novos=apelidos).confidence == 'exata'
    assert parse_one(OBRAS[3], apelidos_novos=apelidos).confidence == 'provavel'


@pytest.mark.parametrize('text', VIZINHANCA)
def test_t10_vizinhanca_com_atomos(text):
    cites = extract(text)
    assert cites
    assert all(c.confidence != 'exata' for c in cites)


@pytest.mark.parametrize('text', ENTRADA_INTEIRA)
def test_t11_parse_one_sem_tolerancia(text):
    assert parse_one(text).confidence != 'exata'


@pytest.mark.parametrize('text', [
    'Lei 6.404/1976, §§ 1º e 2º',
    'art. 109 da Lei 6.404/1976 § 2º]',
])
def test_p1_nao_acrescenta_flags_a_citacao_ja_provavel(text):
    from freoa_verifica.citation import _extract_base

    base = _extract_base(text)
    assert base and all(c.confidence == 'provavel' for c in base)
    assert extract(text) == base
    assert parse_one(text) == max(base, key=lambda c: c.span[1] - c.span[0])


@pytest.mark.parametrize('letter', ['m', 'c', 'i'])
def test_letra_romana_minuscula_solta_tambem_e_valor(letter):
    text = f'art. 109 da Lei 6.404/1976 e {letter}'
    assert parse_one(text).confidence == 'provavel'
    assert all(c.confidence == 'provavel' for c in extract(text))


def test_apelido_inativo_nao_oculta_atomo_apos_prosa():
    text = 'art. 109 da Lei 6.404/1976, especialmente o inciso II ECA'
    assert parse_one(text).confidence == 'provavel'


@pytest.mark.parametrize('tail,path', [
    ('artigo 100 ou 101', 'art100'),
    ('art. 109, inciso 2', 'art109'),
    ('art. 109, alíneas a e b', 'art109'),
    ('art. 109, incisos iI e iII', 'art109'),
    ('art. 109, incisos II e III', 'art109'),
])
@pytest.mark.parametrize('apelidos', [False, True])
def test_r3_provavel_sem_flags_nao_confirma_nem_persiste(resolver_lsa, tail, path, apelidos, monkeypatch):
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import verificar
    from tests.fixture_util import guardar_data_da_captura, load_meta

    guardar_data_da_captura(monkeypatch, load_meta()['planalto_lei_6404_1976']['capturado_em'])

    resolver, document = resolver_lsa
    text = f'Lei 6.404/1976, {tail}'
    cite = parse_one(text, apelidos_novos=apelidos)
    assert (cite.path, cite.confidence, cite.flags) == (path, 'provavel', [])
    trecho = document.current_text(path)
    control = verificar(f'{path.replace("art", "art. ")} da Lei 6.404/1976',
                        trecho=trecho, resolver=resolver, persistir=False)
    assert control.identity.status == control.text.status == 'verified'
    conn = connect(':memory:')
    try:
        for persistir in (False, True):
            result = verificar(text, trecho=trecho, resolver=resolver, repo=conn,
                               persistir=persistir, apelidos_novos=apelidos)
            if not persistir:
                assert result.run_id is None
                assert conn.execute('SELECT COUNT(*) FROM run').fetchone()[0] == 0
                continue
            assert result.identity.status == 'unknown'
            assert result.identity.reason_code == 'ASSOCIACAO_REQUER_CONFERENCIA'
            assert result.text.status == 'not_assessed'
            assert result.temporal.status == 'unknown'
            if persistir:
                saved = json.loads(conn.execute(
                    'SELECT result_json FROM run WHERE id=?', (result.run_id,),
                ).fetchone()[0])
                assert saved['identity']['status'] == 'unknown'
                assert saved['text']['status'] == 'not_assessed'
                assert saved['temporal']['status'] == 'unknown'
            else:
                assert result.run_id is None
    finally:
        conn.close()


def test_r3_p3_lista_adjudicada_preserva_base_sem_ampliar_excecao():
    text = 'arts. 3º e 4º da Lei nº 8.069/1990'
    cite = parse_one(text)
    assert (cite.path, cite.confidence, cite.flags) == ('art3', 'exata', [])
    for other in [
        'arts. 3º e 4º da Lei 6.404/1976',
        'arts. 3º, 4º e 5º da Lei nº 8.069/1990',
        'arts. 3º e 4º da Lei nº 8.069/1990, inciso II',
    ]:
        assert parse_one(other).confidence == 'provavel'


def test_r5_prosa_sem_atomo_adjudicada():
    c = parse_one('art. 100 da Lei 6.404/1976 zebra')
    assert (c.path, c.confidence) == ('art100', 'exata')


@pytest.mark.parametrize('surface', ['ECA', 'CLT', 'CTN', 'Código Penal', 'CF'])
@pytest.mark.parametrize('template', [
    'art. 109 da Lei 6.404/1976 e {}', 'Lei 6.404/1976 e {}',
    'art. 109 da Lei 6.404/1976, {}',
])
@pytest.mark.parametrize('apelidos', [False, True])
def test_r5_n1_duas_obras(surface, template, apelidos, resolver_lsa, monkeypatch):
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import verificar
    from tests.fixture_util import guardar_data_da_captura, load_meta

    guardar_data_da_captura(monkeypatch, load_meta()['planalto_lei_6404_1976']['capturado_em'])
    text = template.format(surface)
    c = parse_one(text, apelidos_novos=apelidos)
    assert c.confidence == 'provavel'
    assert 'citacao_composta' in c.flags
    conn = connect(':memory:')
    try:
        for persistir in (False, True):
            result = verificar(text, trecho=resolver_lsa[1].current_text('art109'),
                               resolver=resolver_lsa[0], repo=conn, persistir=persistir, apelidos_novos=apelidos)
            assert result.identity.status != 'verified'
            assert result.text.status != 'verified'
            assert result.temporal.status != 'vigente_na_fonte'
            if persistir:
                saved = json.loads(conn.execute('SELECT result_json FROM run WHERE id=?', (result.run_id,)).fetchone()[0])
                assert saved['identity']['status'] != 'verified'
                assert saved['text']['status'] != 'verified'
                assert saved['temporal']['status'] != 'vigente_na_fonte'
            else:
                assert result.run_id is None
                assert conn.execute('SELECT COUNT(*) FROM run').fetchone()[0] == 0
    finally:
        conn.close()


def alias_surfaces():
    from freoa_verifica.aliases import ALIASES, ALIASES_NOVOS, ALIAS_SURFACES, ALIAS_SURFACES_NOVOS

    lsa = parse_one('Lei 6.404/1976').work
    return sorted({s for s, w in [*ALIASES.items(), *ALIASES_NOVOS.items(), *ALIAS_SURFACES,
                                  *ALIAS_SURFACES_NOVOS] if w != lsa})


@pytest.mark.parametrize('surface', alias_surfaces())
@pytest.mark.parametrize('apelidos', [False, True])
def test_r5_n2_varredura_das_tabelas(surface, apelidos):
    assert len(alias_surfaces()) >= 35
    assert parse_one('art. 109 da Lei 6.404/1976 e ' + surface, apelidos_novos=apelidos).confidence != 'exata'


@pytest.mark.parametrize('text', [
    'art. 1º do CPC e art. 2º do Código Penal',
    'art. 5º da Constituição Federal, CLT, art. 7º',
    'art. 186 do Código Civil, ECA, art. 4º',
    'art. 4º do ECA, art. 5º do CPC',
])
def test_r5_n3_opt_in_sem_excecao(text):
    c = parse_one(text, apelidos_novos=True)
    assert c.confidence == 'provavel'
    assert 'citacao_composta' in c.flags


@pytest.mark.parametrize('status,expected', [('vigente_na_fonte', 'unknown'), ('revogado', 'revogado')])
def test_r5_n4_guarda_temporal(status, expected):
    from freoa_verifica.verify import Dimension, VerificationResult, _respeitar_confianca_da_citacao

    result = VerificationResult(Dimension('verified'), Dimension('verified'), Dimension(status, 'original'),
                                Dimension('not_assessed'), citation=parse_one('art. 100 e 101 da Lei 6.404/1976'))
    _respeitar_confianca_da_citacao(result)
    assert result.identity.status == 'unknown'
    assert result.text.status == 'not_assessed'
    assert result.temporal.status == expected
    assert result.temporal.reason_code == ('original' if status == 'revogado' else 'ASSOCIACAO_REQUER_CONFERENCIA')


@pytest.mark.parametrize('text', [
    'art. 109 da Lei 6.404/1976 § 2º]',
    'Lei 6.404/1976, artigo 100 ou 101',
    'Lei 6.404/1976, art. 109, incisos II e III',
    'art. 109 da Lei 6.404/1976 e ECA',
])
def test_r5_n5_fachada_e_recibo(text, resolver_lsa, tmp_path, monkeypatch):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.service import Verifica
    from tests.fixture_util import guardar_data_da_captura, load_fixture, load_meta

    entry = load_meta()['planalto_lei_6404_1976']
    guardar_data_da_captura(monkeypatch, entry['capturado_em'])
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id='planalto', work_key=WorkKey('federal', 'lei', '6404', 1976),
                         document=resolver_lsa[1], body=load_fixture('planalto_lei_6404_1976'),
                         url=entry['url'], fetched_at=entry['capturado_em'], work_date='1976-12-15',
                         label='Lei 6.404/1976', content_type='text/html; charset=windows-1252')
        result = svc.verificar_citacao(text, trecho=resolver_lsa[1].current_text('art109'))
        saved = json.loads(svc.conn.execute('SELECT result_json FROM run WHERE id=?', (result['run_id'],)).fetchone()[0])
        for item in (result, saved):
            assert item['identity']['status'] == 'unknown'
            assert item['identity']['reason_code'] == 'ASSOCIACAO_REQUER_CONFERENCIA'
            assert item['text']['status'] == 'not_assessed'
            assert item['temporal']['status'] == 'unknown'


@pytest.mark.parametrize('text', [
    'item 1 ; 2 do art. 100, I da Lei 6.404/1976',
    'item 1 / 2 do art. 100, I da Lei 6.404/1976',
    '1 e item 2 do art. 100, I da Lei 6.404/1976',
    'a e b do inciso I do art. 100 da Lei 6.404/1976',
    'A , B do inciso I do art. 100 da Lei 6.404/1976',
    'a / b do inciso I do art. 100 da Lei 6.404/1976',
    'a a b do inciso I do art. 100 da Lei 6.404/1976',
])
def test_r5_n6_antecipacao_e_continuacao(text):
    assert parse_one(text).confidence != 'exata'
    assert all(c.confidence != 'exata' for c in extract(text))


def test_r5_n6_controles():
    text = 'a alínea b do inciso I do art. 100 da Lei 6.404/1976'
    assert parse_one(text).confidence == 'exata'
    assert all(c.confidence == 'exata' for c in extract(text))
    assert [(c.path, c.confidence) for c in extract('Em 2020, o art. 5º da Constituição Federal')] == [('art5', 'exata')]


@pytest.mark.parametrize('text', [
    'artigo 100 ; 101 da Lei 6.404/1976',
    'art. 100, § 1º ; 2º da Lei 6.404/1976',
    'art. 100, I, item 1 ; 2 da Lei 6.404/1976',
])
def test_r6_n7_fachada_obra_sem_caminho(text, resolver_lsa, tmp_path, monkeypatch):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.service import Verifica
    from tests.fixture_util import guardar_data_da_captura, load_fixture, load_meta

    def conferir_fora_da_conferencia(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key != 'conferencia':
                    conferir_fora_da_conferencia(child)
        elif isinstance(value, list):
            for child in value:
                conferir_fora_da_conferencia(child)
        else:
            assert value not in ('verified', 'vigente_na_fonte')

    entry = load_meta()['planalto_lei_6404_1976']
    guardar_data_da_captura(monkeypatch, entry['capturado_em'])
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id='planalto', work_key=WorkKey('federal', 'lei', '6404', 1976),
                         document=resolver_lsa[1], body=load_fixture('planalto_lei_6404_1976'),
                         url=entry['url'], fetched_at=entry['capturado_em'], work_date='1976-12-15',
                         label='Lei 6.404/1976', content_type='text/html; charset=windows-1252')
        result = svc.verificar_citacao(text)
        saved = json.loads(svc.conn.execute('SELECT result_json FROM run WHERE id=?', (result['run_id'],)).fetchone()[0])
        for item in (result, saved):
            assert item['identity']['status'] == 'unknown'
            assert item['identity']['reason_code'] == 'ASSOCIACAO_REQUER_CONFERENCIA'
            assert item['temporal']['status'] == 'unknown'
            conferir_fora_da_conferencia(item)
