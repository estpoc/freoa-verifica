"""Confronto de identidade declarada, sem inferir identidade de URL."""
from __future__ import annotations
import re
import json
from freoa_verifica.aliases import WorkKey
from freoa_verifica.citation import extract, _MONTHS

class IdentityMismatch(ValueError):
    pass

# Lista fechada, por parágrafo normalizado das capturas reais (decisão XXXX).
_CABECALHOS_EPIGRAFE = frozenset({
    'Presidência da República Casa Civil Subchefia para Assuntos Jurídicos',
    'Presidência da República Secretaria-Geral Subchefia para Assuntos Jurídicos',
    'COMISSÃO DE VALORES MOBILIÁRIOS',
})
_PREFIXOS_EPIGRAFE = ()  # Nenhum comprovado nas capturas reais disponíveis.
_DATA_EPIGRAFE = r'(?:\d{1,2}[º°o]?\s+(?:de\s+)?\w+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})'
_ATO_EPIGRAFE = re.compile(
    r'(?:LEI(?:\s+COMPLEMENTAR)?|DECRETO(?:[\s-]+LEI)?|MEDIDA\s+PROVIS[ÓO]RIA|'
    r'RESOLU[ÇC][ÃA]O|INSTRU[ÇC][ÃA]O|DELIBERA[ÇC][ÃA]O|PARECER(?:\s+DE\s+ORIENTA[ÇC][ÃA]O)?)'
    r'(?:\s+(?:CVM|CMN|BCB))?\s+(?:N\.?\s*[º°o]?\.?\s*)?'
    r'(?P<numero>\d+(?:\.\d+)*)(?:/\d{2,4})?(?:\s*,?\s+DE\s+' + _DATA_EPIGRAFE + r')?\s*[.,]?', re.I)


def _normalizar_cabecalho(texto):
    import unicodedata

    return ''.join(c for c in unicodedata.normalize('NFD', texto.casefold())
                   if not unicodedata.combining(c))


def epigrafe_propria(linhas, *, exigir_data=False):
    """Primeiro parágrafo elegível; somente uma continuação estrita de data."""
    linhas = iter(linhas)
    cabecalhos = {_normalizar_cabecalho(c) for c in _CABECALHOS_EPIGRAFE}
    for linha in linhas:
        titulo = re.sub(r'\s+', ' ', linha).strip()
        if titulo and _normalizar_cabecalho(titulo) not in cabecalhos:
            break
    else:
        return ''
    for prefixo in _PREFIXOS_EPIGRAFE:
        if titulo.startswith(prefixo):
            titulo = titulo[len(prefixo):].lstrip()
            break
    # R4: não pula linhas vazias nem admite prosa após o complemento da data.
    if re.search(r',?\s+DE\s+\d{1,2}[º°o]?\s+DE$', titulo, re.I):
        complemento = next(linhas, '').strip()
        if not re.fullmatch(r'\w+\s+DE\s+\d{4}\.?', complemento, re.I):
            return ''
        titulo += ' ' + complemento
    titulo = re.sub(r'\bN\s+o\s+(?=\d)', 'Nº ', titulo, flags=re.I)
    titulo = re.sub(r'\b(\d{3})\s+(\d)\b', r'\1\2', titulo)
    titulo = re.split(r'\s*,?\s+COM\s+(?:AS\s+)?ALTERA', titulo, flags=re.I)[0]
    # Constituição: identificação por ano conservada da decisão 0091.
    if re.fullmatch(r'CONSTITUI[ÇC][ÃA]O\s+(?:DA REP[ÚU]BLICA(?: FEDERATIVA)? DO BRASIL|'
                    r'DOS ESTADOS UNIDOS DO BRASIL|FEDERAL(?: BRASILEIRA)?)\s*'
                    r'\(?DE\s+(?:' + _DATA_EPIGRAFE + r'|\d{4})\)?\.?', titulo, re.I):
        return titulo.rstrip('.')
    if _OFICIO_INICIO.match(titulo):
        # O confronto específico da r3 permanece responsável por esta espécie.
        return titulo
    if not _ATO_EPIGRAFE.fullmatch(titulo):
        return ''
    if exigir_data and not re.search(r'\bDE\s+' + _DATA_EPIGRAFE + r'\s*[.,]?$', titulo, re.I):
        return ''
    return titulo.rstrip('.')


def declared_identity(document):
    # 0085: JSON-LD já confrontado com a consulta e vinculado ao binário pelo conector.
    # Não usa remissões do corpo nem infere identidade do endereço de download.
    if document.profile == "normas_leg" and any(b.kind == "normas_leg_metadados" for b in document.editorial_blocks):
        from freoa_verifica.connectors.normas_leg import identidade, TIPOS, URN
        from freoa_verifica.connectors.base import Unavailable
        try:
            meta = json.loads(next(b.text for b in document.editorial_blocks if b.kind == "normas_leg_metadados"))
            key = identidade(meta)
            match = URN.fullmatch(meta.get("urn", ""))
            if match and (match[1], int(match[2][:4]), match[3]) == (TIPOS[key.kind], key.year, key.number):
                return key, match[2] if len(match[2]) == 10 else None
        except (ValueError, TypeError, AttributeError, StopIteration, Unavailable):
            return None, None
    # Somente epígrafe; remissões no corpo não identificam o ato capturado.
    if document.profile == 'senado_norma':
        try:
            data = json.loads(document.text)
            ident = data.get('identificacao') or data
            number = ident.get('numero') or data.get('numero')
            kind = ident.get('tipo') or data.get('tipo')
            date = ident.get('dataassinatura') or data.get('dataassinatura')
            year = ident.get('anoassinatura') or data.get('anoassinatura')
            if date:
                from freoa_verifica.connectors.senado import _parse_br_date
                date = _parse_br_date(str(date))
                year = (date or '')[:4] or year
            kinds = {'LEI':'lei','LCP':'lei_complementar','DEL':'decreto_lei','DEC':'decreto','MPV':'medida_provisoria'}
            if number and kind and year:
                return WorkKey('federal',kinds.get(str(kind).upper().split('-')[0],str(kind).lower()),str(number).replace('.','').lstrip('0'),int(year)),date
        except (ValueError,TypeError,AttributeError):
            pass
    title = document.title or ''
    if document.profile == 'cvm_pdf':
        title = epigrafe_propria(document.text.splitlines())
    elif document.profile in {'planalto', 'cvm_docx', 'cvm_html'}:
        title = epigrafe_propria(title.splitlines(), exigir_data=document.profile == 'planalto')
    title = re.split(r'COM\s+(?:AS\s+)?ALTERA', title, flags=re.I)[0]
    # Variações da epígrafe: ordinal no dia, 'DE' omitido e ano espaçado no PDF.
    title = re.sub(r'\b(\d{3})\s+(\d)\b', r'\1\2', title)
    ano_designacao = None
    if document.profile in {'planalto', 'cvm_pdf', 'cvm_docx', 'cvm_html'} and not _OFICIO_INICIO.match(title):
        ano_designacao = re.match(r'^\D*\d[\d.]*/(\d+)(?=\s|,|$)', title)
        if ano_designacao and len(ano_designacao[1]) != 4:
            return None, None
    cites = [c for c in extract(title) if c.work]
    if document.profile in {'planalto', 'cvm_pdf', 'cvm_docx', 'cvm_html'}:
        # A gramática da epígrafe não autoriza aproveitar uma espécie interna
        # que o extrator reconheça isoladamente (DECRETO LEI -> LEI).
        cites = [c for c in cites if c.span[0] == 0]
        ato = _ATO_EPIGRAFE.fullmatch(title)
        if ato:
            # A extração deve consumir e representar o número inteiro da epígrafe.
            numero = ato['numero'].replace('.', '').lstrip('0')
            cites = [c for c in cites if c.span[1] >= ato.end('numero')
                     and c.work.number.lstrip('0') == numero]
    if cites:
        key = cites[0].work
        date = None
        m = re.search(r'(\d{1,2})[º°o]?\s+(?:de\s+)?(\w+)\s+de\s+(\d{4})', title, re.I)
        if m and m[2].lower() not in _MONTHS:
            return None, None
        if m and m[2].lower() in _MONTHS:
            date = f'{int(m[3]):04}-{_MONTHS[m[2].lower()]:02}-{int(m[1]):02}'
            key = WorkKey(key.authority,key.kind,key.number,int(m[3]))
        numeric_date = re.search(r'\bde\s+(\d{1,2})/(\d{1,2})/(\d{4})',title,re.I)
        if numeric_date:
            date = f'{int(numeric_date[3]):04}-{int(numeric_date[2]):02}-{int(numeric_date[1]):02}'
            key = WorkKey(key.authority,key.kind,key.number,int(numeric_date[3]))
        if ano_designacao and date and int(ano_designacao[1]) != int(date[:4]):
            return None, None
        bcb = (re.match(r'\[tipo=([^;]+); numero=([^;]+); data=([^;]+);', document.text)
               if document.profile == 'bcb_json' else None)
        if bcb and not key.year and re.match(r'\d{4}-',bcb[3]):
            date = bcb[3][:10]
            key = WorkKey(key.authority,key.kind,key.number,int(date[:4]))
        if key.kind == 'constituicao' and key.number != str(key.year):
            # Constituição se identifica pelo ano (1824 a 1988); a data da epígrafe prevalece.
            key = WorkKey(key.authority,key.kind,str(key.year),key.year)
        if not key.year and document.profile == 'cvm_html':
            # Data do ato exibida antes da ementa; nunca anos de remissões.
            first = document.text.splitlines()[1:2]
            stamp = re.fullmatch(r'(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\w+\s+(\d{4})',
                                 first[0].strip() if first else '')
            if stamp:
                key = WorkKey(key.authority,key.kind,key.number,int(stamp[1]))
        return key, date
    # BCB: campos da resposta capturada, anteriores ao texto normativo.
    m = (re.match(r'\[tipo=([^;]+); numero=([^;]+); data=([^;]+);', document.text)
         if document.profile == 'bcb_json' else None)
    if m:
        cs = [c for c in extract(f'{m[1]} {int(float(m[2]))}') if c.work]
        if cs:
            k=cs[0].work
            return WorkKey(k.authority,k.kind,k.number,int(m[3][:4])), m[3][:10]
    return None, None

def validate_identity(requested, document, requested_date=None, requested_text=None):
    declared, date = declared_identity(document)
    if requested.kind == 'oficio_circular' or (declared is not None and declared.kind == 'oficio_circular'):
        return _validar_oficio(requested, declared, document, requested_text, requested_date)
    if declared is None:
        return None
    if (requested.kind != declared.kind or requested.number.lstrip('0') != declared.number.lstrip('0')
        or (requested.year and declared.year and requested.year != declared.year)
        or requested.authority != declared.authority
        or (requested_date and date and requested_date != date)):
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    if (requested.year and not declared.year) or (requested_date and not date):
        return None
    return declared


def requested_date(text):
    m = re.search(r'(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})',text,re.I)
    if m and m[2].lower() in _MONTHS:
        return f'{int(m[3]):04}-{_MONTHS[m[2].lower()]:02}-{int(m[1]):02}'
    return None


# Ofício-Circular da CVM: a obra se identifica por espécie, unidade, número e ano. Número e ano sozinhos colidem
# entre unidades (SEP, SMI, SIN...), então sem unidade ou sem ano não há chave, e identidade não demonstrada nunca confirma.
_OFICIO_INICIO = re.compile(r'Of[ií]cio[\s-]+Circular\b', re.I)
_UNIDADE_OFICIO = r'[A-Z]{2,5}(?:\s*/\s*[A-Z]{2,5})*'
_FIM_OFICIO = r'(?:\s*,?\s+de\s+(?:\d{1,2}[º°o]?\s+de\s+\w+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}))?\s*\.?\s*'
_OFICIO_PREFIXO = re.compile(
    r'Of[ií]cio[\s-]+Circular\s+CVM\s*/\s*(?P<u1>' + _UNIDADE_OFICIO + r')\s+'
    r'(?:n\.?[º°o]?\.?\s*)?(?P<n1>\d{1,4})\s*/\s*(?P<a1>\d{4})' + _FIM_OFICIO, re.I)
_OFICIO_SUFIXO = re.compile(
    r'Of[ií]cio[\s-]+Circular\s+(?:n\.?[º°o]?\.?\s*)?(?P<n2>\d{1,4})\s*/\s*(?P<a2>\d{4})'
    r'\s*-?\s*CVM\s*/\s*(?P<u2>' + _UNIDADE_OFICIO + r')' + _FIM_OFICIO, re.I)


def chave_oficio(texto):
    """(espécie, unidade, número, ano) da primeira ocorrência, ou None.

    Uma primeira ocorrência incompleta não autoriza procurar outra nem
    completar os seus campos com linhas posteriores.
    """
    inicio = _OFICIO_INICIO.search(texto or '')
    if not inicio:
        return None
    texto = texto[inicio.start():].splitlines()[0].strip()
    ms, mp = _OFICIO_SUFIXO.fullmatch(texto), _OFICIO_PREFIXO.fullmatch(texto)
    if ms:
        unidade, numero, ano = ms['u2'], ms['n2'], ms['a2']
    elif mp:
        unidade, numero, ano = mp['u1'], mp['n1'], mp['a1']
    else:
        return None
    return ('oficio_circular', re.sub(r'\s+', '', unidade).upper(), numero.lstrip('0') or '0', int(ano))


def _epigrafe_oficio(document):
    """Primeira linha não vazia, somente se começa pela espécie.

    Layout não reconhecido, remissão e epígrafe incompleta não autorizam buscar
    uma substituta no corpo nem no título de um PDF.
    """
    texto = document.text[:4000] if document.text.strip() else (document.title or '')
    for linha in texto.splitlines():
        if linha.strip():
            return linha.strip() if _OFICIO_INICIO.match(linha.strip()) else ''
    return ''


def _validar_oficio(requested, declared, document, requested_text, requested_work_date):
    """Confronta unidade, número, ano e data na epígrafe própria.

    Número e ano colidem entre unidades. Sem um dos lados completos, a
    identidade não está demonstrada (None), nunca confirmada.
    """
    if requested.authority != 'cvm' or (declared is not None and declared.kind != requested.kind):
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    epigrafe = _epigrafe_oficio(document)
    mes = re.search(r'(\d{1,2})[º°o]?\s+(?:de\s+)?(\w+)\s+de\s+(\d{4})', epigrafe, re.I)
    if mes and mes[2].lower() not in _MONTHS:
        return None
    propria = chave_oficio(epigrafe)
    if propria is not None and (propria[2] != requested.number.lstrip('0') or (requested.year and propria[3] != requested.year)):
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    pedida = chave_oficio(requested_text)
    if propria is None or pedida is None:
        return None
    if propria != pedida:
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    # Data pertence à epígrafe própria, nunca à primeira remissão do corpo.
    date = requested_date(re.sub(r'(\d)[º°o]\s', r'\1 ', epigrafe))
    numeric_date = re.search(r'\bde\s+(\d{1,2})/(\d{1,2})/(\d{4})', epigrafe, re.I)
    if numeric_date:
        date = f'{int(numeric_date[3]):04}-{int(numeric_date[2]):02}-{int(numeric_date[1]):02}'
    if date and (int(date[:4]) != propria[3] or (requested_work_date and date != requested_work_date)):
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    if requested_work_date and not date:
        return None
    return WorkKey('cvm', 'oficio_circular', propria[2], propria[3])


def conferir_oficio(declarada, pedida):
    """Confronta epígrafe declarada e citação pedida. Diverge: IdentityMismatch; algum lado sem unidade/ano: None."""
    d, p = chave_oficio(declarada), chave_oficio(pedida)
    if d is None or p is None:
        return None
    if d != p:
        raise IdentityMismatch('IDENTIDADE_DIVERGENTE')
    return d
