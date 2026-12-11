"""Leitura fechada da nota editorial; não prova identidade nem data de efeito."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit

from lxml import etree, html

from freoa_verifica.parsers.html_devices import DEFAULT_MAX_INPUT_BYTES, decode_html_bytes
from freoa_verifica.parsers.html_paridade import _FECHAMENTO_BODY_HTML, _TOKEN

_MARCADOR = re.compile(
    r'(?<![0-9A-Za-z\u00c0-\u00ff])(?:n\s*\.?\s*[\u00ba\u00b0o]?\s*s?\s*\.?|nro?s?\.?|n[\u00fau]m(?:eros?|\.)?)\s*[0-9]',
    re.I,
)
_HREF = re.compile(r'(?:https?://)?[A-Za-z0-9._~/#?=%+\u00a7-]+', re.I)


_MESES = r'janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro'
_ESPECIE = r'Lei(?: Complementar)?|Decreto(?:-Lei)?'
_NUMERO = r'[1-9][0-9]*(?:\.[0-9]{3})*'
_DATA = rf'[0-9]{{1,2}}[º°]? de (?:{_MESES}) de [0-9]{{4}}'
_EPIGRAFE = re.compile(rf'(?:{_ESPECIE}) N[º°o.]?\s*{_NUMERO},? de {_DATA}\.?', re.I)
_INICIO_EPIGRAFE = re.compile(r'(?:Lei(?: Complementar)?|Decreto(?:-Lei)?|Medida Provisória)\s+N', re.I)
_NOTA = re.compile(
    rf'Revogad[ao] pel[ao] (?P<especie>{_ESPECIE}) n[º°o.]\s*'
    rf'(?P<numero>{_NUMERO}), de (?:[0-9]{{1,2}}[º°]? de (?:{_MESES}) de )?'
    r'(?P<ano>[0-9]{4})', re.I,
)
_DUVIDA = re.compile(
    r'ressalv|exceto|salvo|parcial|revigor|restabelec|vigente|vigência|eficácia|'
    r'conver[st]|cassad|a partir|produ[çz]|mantid|preservad|suspens|vigor|'
    r'subsist|aplicável|aplicáveis|revog|vide|repristin|efeito|prorrog|'
    r'inconstitucional|permanec|continu|segue|vale|válid|alcanç', re.I,
)
_SINAL = re.compile(r'revogad|revogaç|vigência encerrada|cassad|perdeu eficácia|convertid|sem efeito', re.I)
_GLOBAL = re.compile(r'revigor|repristin|restabelec|sem\s+efeito', re.I)
_INICIO_CORPO = re.compile(r'Art\.\s*1(?:\D|$)', re.I)
_INICIO_PREAMBULO = re.compile(r'O (?:VICE.)?PRESIDENTE DA REPÚBLICA', re.I)

# Cada item admitido tem atestação na decisão XXXX da task 5.1ay.
_CABECALHOS = (
    'Presidência da República', 'Casa Civil', 'Subchefia para Assuntos Jurídicos',
    'Secretaria-Geral',
    'Presidência da República Casa Civil Subchefia para Assuntos Jurídicos',
    'Presidência da República Secretaria-Geral Subchefia para Assuntos Jurídicos',
)
_NEUTRAS = {'Mensagem de veto', 'Texto compilado'}
_PREAMBULOS = {
    'O PRESIDENTE DA REPÚBLICA Faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:',
    'O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:',
    'O PRESIDENTE DA REPÚBLICA , faço saber que o CONGRESSO NACIONAL decreta e eu sanciono a seguinte Lei:',
}
_ABERTURAS = re.compile(r'(?:Dispõe|Altera|Institui)\s')
# Texto integral atestado na L6404; abertura conhecida não autoriza prosa livre.
_EMENTAS = frozenset({'Dispõe sobre as Sociedades por Ações.'})
_TAGS = {'html', 'body', 'p', 'div', 'span', 'a', 'b', 'i', 'u', 'em', 'strong',
         'font', 'small', 'big', 'sup', 'br', 'center', 'table', 'tbody', 'tr', 'td'}
_BLOCOS = {'p', 'div', 'td'}
# Fronteiras de fluxo para os vetos globais, não uma ampliação de N5.
_FRONTEIRAS = {
    'address', 'article', 'aside', 'blockquote', 'br', 'center', 'dd', 'details',
    'dialog', 'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer',
    'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr',
    'li', 'main', 'nav', 'ol', 'p', 'pre', 'section', 'summary', 'table',
    'tbody', 'td', 'tfoot', 'th', 'thead', 'tr', 'ul',
}
_ATRIBUTOS = {
    'body': {'bgcolor'}, 'p': {'align', 'style'}, 'div': {'align'},
    'font': {'face', 'color'}, 'a': {'href'},
}


@dataclass(frozen=True)
class AtoRevogador:
    especie: str
    numero: str
    ano: int


@dataclass(frozen=True)
class Evidencia:
    capture_id: str
    url: str
    sha256: str
    ancora: str
    trecho: str
    ato_revogador: AtoRevogador
    estado: Literal['revogada'] = 'revogada'
    escopo: Literal['obra'] = 'obra'
    fonte: Literal['planalto'] = 'planalto'


@dataclass(frozen=True)
class Indicio:
    capture_id: str
    url: str
    sha256: str
    motivo: Literal['sinal_cabecalho_nao_resolvido'] = 'sinal_cabecalho_nao_resolvido'
    trecho: str | None = None


def _texto(node) -> str:
    return ' '.join(node.text_content().split())


def _blocos(body):
    return [el for el in body.iter() if el.tag in _BLOCOS
            and not any(child.tag in _BLOCOS for child in el.iterdescendants())]


def _veto_documento(root) -> bool:
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag in {'script', 'style', 'base', 'noscript', 'template', 'object', 'embed', 'iframe', 'frame'}:
            return True
        if el.tag == 'link' and 'stylesheet' in el.get('rel', '').lower().split():
            return True
        if el.tag == 'meta' and 'http-equiv' in el.attrib and el.get('http-equiv', '').lower() != 'content-type':
            return True
        if any(attr.lower().startswith('on') for attr in el.attrib):
            return True
    return False


def _regiao(body, preambulo, blocos):
    """Visita inclusive texto/tails e elementos vazios; nenhum resíduo desaparece."""
    elementos = []
    residuos = []
    donos = set(blocos)
    for evento, el in etree.iterwalk(body, events=('start', 'end', 'comment', 'pi')):
        if evento in {'comment', 'pi'}:
            elementos.append(el)
            continue
        if evento == 'start':
            elementos.append(el)
            texto, dono = el.text, el
        else:
            if el is preambulo:
                break
            texto, dono = el.tail, el.getparent()
        if texto and texto.strip():
            candidatos = [a for a in [dono, *dono.iterancestors()] if a in donos]
            if len(candidatos) != 1:
                residuos.append(texto)
    return elementos, residuos


def _sem_residuo(residuos) -> bool:
    return not residuos


def _ementa(bloco, texto):
    celula = bloco if bloco.tag == 'td' else next(iter(bloco.iterancestors('td')), None)
    return (
        celula is not None and celula.getparent().tag == 'tr'
        and celula is celula.getparent()[-1] and len(celula.getparent()) >= 2
        and texto.endswith('.') and texto.count('.') == 1
        and bool(_ABERTURAS.match(texto)) and not _DUVIDA.search(texto)
        and texto in _EMENTAS
        and not any(c in texto for c in '()[]')
        and not bloco.xpath('.//a') and bloco.tag != 'a'
    )


def _slots(blocos, preambulo):
    etapa = 0
    vistos = set()
    institucional = []
    nota = None
    for bloco in blocos:
        texto = _texto(bloco)
        if not texto:
            continue
        if etapa == 0 and texto in _CABECALHOS:
            # Um literal composto não autoriza repetir seus componentes depois.
            partes = {p for p in _CABECALHOS[:4] if p in texto}
            if vistos & partes:
                return None
            vistos.update(partes)
            institucional.append(texto)
        elif etapa == 0 and _EPIGRAFE.fullmatch(texto):
            if institucional and ' '.join(institucional) not in _CABECALHOS[4:]:
                return None
            etapa = 1
        elif etapa == 1:
            ponto_externo = texto.endswith('.')
            conteudo = texto[:-1] if ponto_externo else texto
            if conteudo.startswith('(') and conteudo.endswith(')'):
                conteudo = conteudo[1:-1]
                if not ponto_externo and conteudo.endswith('.'):
                    conteudo = conteudo[:-1]
            match = _NOTA.fullmatch(conteudo)
            if not match:
                return None
            nota = (bloco, texto, match)
            etapa = 2
        elif etapa == 2 and texto in _NEUTRAS:
            if texto in vistos:
                return None
            vistos.add(texto)
        elif etapa == 2 and _ementa(bloco, texto):
            etapa = 3
        elif etapa in {2, 3} and bloco is preambulo and texto in _PREAMBULOS:
            return nota
        else:
            return None
    return None


def _cor_legivel(valor):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', valor):
        return False
    canais = [int(valor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    luminancia = sum(c * peso for c, peso in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
    return 1.05 / (luminancia + 0.05) >= 3


def _estilo(valor):
    declaracoes = valor.split(';')
    if declaracoes[-1].strip() == '':
        declaracoes.pop()
    for declaracao in declaracoes:
        item = declaracao.strip().lower()
        if re.fullmatch(r'text-align\s*:\s*(?:center|justify)', item):
            continue
        m = re.fullmatch(r'text-indent\s*:\s*([0-9]+(?:\.[0-9]+)?)px', item)
        if m and 0 <= float(m[1]) <= 100:
            continue
        return False
    return bool(declaracoes)


def _caracteres(texto):
    return all(c in '\t\r\n' or 0x20 <= ord(c) <= 0x7e
               or 0xa0 <= ord(c) <= 0xff and c != '\xad'
               or c in '–—' for c in texto)


class _LimiteBruto(HTMLParser):
    """Só delimita o cinto lexical; não substitui a árvore nem classifica slots."""

    def __init__(self, texto, preambulo):
        super().__init__(convert_charrefs=True)
        self.pilha = []
        self.preambulo = preambulo
        self.limite = None
        self.linhas = texto.splitlines(keepends=True)

    def handle_starttag(self, tag, attrs):
        if tag not in {'br', 'hr', 'img', 'meta', 'link', 'input', 'embed', 'base', 'wbr'}:
            self.pilha.append((tag, []))

    def handle_data(self, data):
        for _, partes in self.pilha:
            partes.append(data)

    def handle_endtag(self, tag):
        indice = next((i for i in range(len(self.pilha) - 1, -1, -1) if self.pilha[i][0] == tag), None)
        if indice is None:
            return
        _, partes = self.pilha[indice]
        if ' '.join(''.join(partes).split()) == self.preambulo:
            linha, coluna = self.getpos()
            self.limite = sum(map(len, self.linhas[:linha - 1])) + coluna
        del self.pilha[indice:]


def _apresentacao(elementos, root, bruto, preambulo):
    limite = _LimiteBruto(bruto, _texto(preambulo))
    limite.feed(bruto)
    prefixo = bruto[:limite.limite] if limite.limite is not None else bruto
    if re.search(r'<(?:s|strike|del)(?=[\s/>])', prefixo, re.I) or not _caracteres(prefixo):
        return False
    if not _elementos_legiveis([root, *elementos], _TAGS, preambulo):
        return False
    # Metadados vazios são tratados por N2. Tachado fora da região continua
    # texto visível; jamais removemos seus caracteres da leitura global.
    corpo = (el for el in root.find('body').iter() if el.tag not in {'meta', 'link'})
    return _elementos_legiveis(corpo, _TAGS | {'s', 'strike'})


def _elementos_legiveis(elementos, tags, preambulo=None):
    for el in elementos:
        if not isinstance(el.tag, str) or el.tag not in tags:
            return False
        if not _caracteres(el.text or '') or (el is not preambulo and not _caracteres(el.tail or '')):
            return False
        if sum(a.tag in {'small', 'sub', 'sup'} for a in [el, *el.iterancestors()]) > 2:
            return False
        for attr, valor in el.attrib.items():
            if attr not in _ATRIBUTOS.get(el.tag, set()):
                return False
            if attr == 'style' and not _estilo(valor):
                return False
            if attr == 'align' and valor.lower() not in ({'center'} if el.tag == 'div' else {'center', 'justify'}):
                return False
            if attr == 'face' and valor != 'Arial':
                return False
            if attr == 'bgcolor' and valor.lower() != '#ffffff':
                return False
            if attr == 'color' and not _cor_legivel(valor):
                return False
            if attr == 'href' and not _href_admitido(valor):
                return False
    return True


def _antigo(ano, ano_captura):
    return ano <= ano_captura - 3


def _veto_global(root):
    partes = []
    for evento, el in etree.iterwalk(root, events=('start', 'end')):
        if el.tag in _FRONTEIRAS:
            partes.append(' ')
        partes.append((el.text if evento == 'start' else el.tail) or '')
    # Preserva também o veto anterior: separar blocos nunca libera um caso
    # já vetado. Fragmentos inline continuam contíguos na nova leitura.
    return bool(_GLOBAL.search(_texto(root)) or _GLOBAL.search(' '.join(''.join(partes).split())))


def _href_admitido(valor) -> bool:
    return _HREF.fullmatch(valor) is not None


def _marcadores_exatos(root) -> bool:
    partes = []
    for evento, el in etree.iterwalk(root, events=('start', 'end', 'comment', 'pi')):
        if isinstance(el.tag, str) and el.tag in _FRONTEIRAS:
            partes.append(' ')
        partes.append((el.text if evento == 'start' else el.tail) or '')
    leituras = (_texto(root), ' '.join(''.join(partes).split()))
    return all(len(_MARCADOR.findall(texto)) == 2 for texto in leituras)


def _sem_epigrafes_adicionais(root):
    # Busca integral adicional sem descartar descendentes ou tails. A referência
    # ao revogador na nota não é epígrafe. As duas leituras são conservadoras.
    partes = []
    for evento, el in etree.iterwalk(root, events=('start', 'end')):
        if el.tag in _FRONTEIRAS:
            partes.append(' ')
        partes.append((el.text if evento == 'start' else el.tail) or '')
    for texto in (_texto(root.find('body')), ' '.join(''.join(partes).split())):
        sem_notas = _NOTA.sub('', texto)
        if len(list(_EPIGRAFE.finditer(sem_notas))) > 1:
            return False
    return _marcadores_exatos(root)


def _epigrafe_unica(root, blocos):
    # Fora dos blocos conhecidos, texto inline e tails também podem identificar
    # uma segunda obra. Dentro deles, contamos o bloco inteiro, nunca seus links.
    blocos = _blocos(root)
    candidatos = list(blocos)
    for el in root.iter():
        if not isinstance(el.tag, str) or el in blocos:
            continue
        if el.tag in _FRONTEIRAS and _INICIO_EPIGRAFE.match(_texto(el)):
            candidatos.append(el)
            continue
        if any(a in blocos for a in el.iterancestors()):
            continue
        if not any(d in blocos for d in el.iterdescendants()):
            if not any(_INICIO_EPIGRAFE.match(_texto(d))
                       for d in el.iterdescendants() if isinstance(d.tag, str)):
                candidatos.append(el)
    total = sum(bool(_INICIO_EPIGRAFE.match(_texto(b))) for b in candidatos)
    total += sum(bool(_INICIO_EPIGRAFE.match((el.tail or '').strip()))
                 for el in root.iter() if not any(a in blocos for a in el.iterancestors()))
    return total == 1


def _sem_fechamentos_prematuros(texto):
    # Reusa o lexer da decisão 0096: não toca atributos, comentários ou script.
    # Fechamentos terminais ficam intactos; os demais viram barreiras sem texto.
    fim = len(texto)
    for m in reversed(list(_TOKEN.finditer(texto))):
        if (m.group('tag') is None or not _FECHAMENTO_BODY_HTML.fullmatch(m[0])
                or texto[m.end():fim].strip()):
            break
        fim = m.start()
    return _TOKEN.sub(
        lambda m: '<!---->' if (m.start() < fim and m.group('tag') is not None
                               and _FECHAMENTO_BODY_HTML.fullmatch(m[0])) else m[0],
        texto,
    )


def extrair_revogacao(data: bytes, *, capture_id: str, url: str, ano_captura: int) -> Evidencia | Indicio | None:
    """Captura oficial e identidade ficam com o consumidor; ausência nunca é vigência."""
    try:
        endereco = urlsplit(url)
    except ValueError:
        return None
    if (not capture_id.strip() or endereco.scheme != 'https'
            or endereco.hostname not in {'www.planalto.gov.br', 'planalto.gov.br'}
            or endereco.username is not None or not endereco.path.lower().startswith('/ccivil_03/')
            or not data or len(data) > DEFAULT_MAX_INPUT_BYTES):
        return None
    texto, issues = decode_html_bytes(data)
    if any(i.code != 'ENCODING_FALLBACK' or i.detail != 'decodificado como cp1252' for i in issues):
        return None
    completo = _sem_fechamentos_prematuros(texto)
    try:
        root = html.document_fromstring(completo, parser=html.HTMLParser(no_network=True, huge_tree=False, remove_pis=False))
    except (etree.ParserError, ValueError):
        return None
    body = root.find('body')
    if body is None:
        return None
    blocos = _blocos(body)
    preambulo = next((b for b in blocos if _INICIO_PREAMBULO.match(_texto(b))), None)
    cabecalho = []
    for b in blocos:
        if _INICIO_CORPO.match(_texto(b)):
            break
        cabecalho.append(_texto(b))
    sinal = _SINAL.search(' '.join(cabecalho))
    fallback = Indicio(capture_id, url, hashlib.sha256(data).hexdigest(), trecho=sinal[0]) if sinal else None
    # Examina antes da normalização: o parser pode apagar controles, enquanto
    # entidades HTML só aparecem decodificadas na árvore. Nenhuma das leituras
    # pode esconder caracteres que tornem os vetos globais ambíguos.
    if (completo != texto or preambulo is None or not _caracteres(texto)
            or not _caracteres(root.text_content())
            or _veto_documento(root) or _veto_global(root)
            or any(not _href_admitido(el.attrib['href']) for el in root.iter()
                   if isinstance(el.tag, str) and 'href' in el.attrib)):
        return fallback
    if not _epigrafe_unica(root, blocos) or not _sem_epigrafes_adicionais(root):
        return fallback
    regiao = blocos[:blocos.index(preambulo) + 1]
    elementos, residuos = _regiao(body, preambulo, regiao)
    if not _sem_residuo(residuos) or not _apresentacao(elementos, root, texto, preambulo):
        return fallback
    nota = _slots(regiao, preambulo)
    if nota is None:
        return fallback
    bloco, trecho, match = nota
    ano = int(match['ano'])
    if not _antigo(ano, ano_captura):
        return fallback
    especie = match['especie'].lower().replace('-', '_').replace(' ', '_')
    ato = AtoRevogador(especie, match['numero'].replace('.', ''), ano)
    return Evidencia(capture_id, url, hashlib.sha256(data).hexdigest(),
                     root.getroottree().getpath(bloco), trecho, ato)
