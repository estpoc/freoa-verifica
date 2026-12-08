"""Leitura da cláusula de vigência do próprio ato (Task L2.1).

Módulo puro: sem rede, sem banco, sem relógio. Diz SÓ o que o dispositivo de vigência diz. Resposta errada é pior que
abstenção; nenhuma função levanta por causa do texto nem afirma que o ato é "silente".

1. Cláusula. O TEXTO INTEIRO da redação vigente de um dispositivo tem de casar a gramática fechada (sem o rótulo "Art. N"):
   sujeito o próprio ato, `entra/entram/entrará/entrarão em vigor`, termo de publicação, prazo em dias, meses ou anos, ou data
   certa, e no máximo uma cauda de revogação limpa. Exceção, condição, produção de efeitos ou qualquer sobra: não é lida.
   Não se lê dispositivo revogado, riscado ou ambíguo, de anexo, nem cujo ascendente não tenha texto vigente. O texto bruto
   só pode ter letras latinas, dígitos ASCII, espaço, quebra de linha e a pontuação comum (`_ALFABETO`); qualquer outro caractere
   (controle bidirecional, hífen discricionário, largura zero, dígito de outro sistema ...) impede a leitura.
2. Resto do ato. Só há duas respostas: `limpo` e `nao_verificado`. `limpo` exige leitura completa, exatamente uma cláusula lida,
   nenhum outro texto do ato (redações vigentes, riscadas e concorrentes, rubricas, títulos e o `raw` de toda anotação, mais
   os mesmos campos do próprio dispositivo da cláusula, exceto o texto lido) com termo temporal (`_RADICAIS`, lista larga: falso
   positivo só gera `nao_verificado`), nenhuma anotação, nenhum dispositivo sem texto e nenhum caractere fora do alfabeto.
   Quem chama tem de entregar TODOS os dispositivos do ato; este módulo não tem como saber que faltou algum.
3. Nenhuma data é calculada.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Literal

from freoa_verifica.parsers.model import AmbiguousProvision, Annotation, Provision, Redaction, RevokedProvision


@dataclass(frozen=True)
class Termo:
    tipo: Literal["publicacao", "dias", "meses", "anos", "data_certa"]
    valor: int | str | None


@dataclass(frozen=True)
class Clausula:
    dispositivo_fonte: str  # caminho do dispositivo que traz a frase
    termo: Termo
    texto: str  # a frase lida, sem o rótulo "Art. N" e sem o ponto final


@dataclass(frozen=True)
class Leitura:
    clausulas: tuple[Clausula, ...]  # zero ou uma
    resto: Literal["limpo", "nao_verificado"]
    motivos: tuple[tuple[str, str], ...] = ()  # (caminho, motivo), sem repetição, até `_MAX_MOTIVOS`


# --- normalização para a gramática ----------------------------------------------------------------------------------

_PREFIXO_ART = re.compile(r"^art(?:igo)?\.?\s*[0-9]+\s*[oº°]?(?:-[A-Za-z])?\s*[.\-–—:]?\s*", re.I)


def _limpar(texto: str) -> str:
    s = re.sub(r"\s+", " ", texto).strip()
    s = _PREFIXO_ART.sub("", s)
    return re.sub(r"^[-–—•*\s]+", "", s).strip()


def _c1(ch: str) -> str:
    d = "".join(c for c in unicodedata.normalize("NFD", ch.lower()) if not unicodedata.combining(c))
    if d in ("º", "°"):
        return "o"
    if d == "ª":
        return "a"
    return d if len(d) == 1 else ch.lower()


def _canon(s: str) -> str:
    """Minúsculas sem acento, com a mesma extensão do original (as posições valem nos dois)."""
    if s.isascii():
        return s.lower()
    return "".join(c.lower() if c.isascii() else _c1(c) for c in s)


# --- números por extenso ------------------------------------------------------------------------------------------

_UN = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
       "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14, "quatorze": 14, "quinze": 15,
       "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19}
_DEZ = {"vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80,
        "noventa": 90}
_CEN = {"cem": 100, "cento": 100, "duzentos": 200, "trezentos": 300, "quatrocentos": 400, "quinhentos": 500,
        "seiscentos": 600, "setecentos": 700, "oitocentos": 800, "novecentos": 900}
_VOCAB = {**_UN, **_DEZ, **_CEN}
_ALT = "|".join(sorted(_VOCAB, key=len, reverse=True))
_NUM_EXT = "(?:" + _ALT + r")(?:\s+e\s+(?:" + _ALT + "))*"


def _extenso_para_int(s: str) -> int | None:
    """"cento e oitenta" -> 180; None se algo não for do vocabulário ou a composição for incoerente."""
    toks = [t for t in re.split(r"\s+", _canon(s).strip()) if t]
    if not toks:
        return None
    total, anterior = 0, None
    precisa_e = False  # acabou de ler um número: o próximo token tem de ser "e" (ou o fim)
    depois_do_e = False  # acabou de ler "e": o próximo token tem de ser número
    for t in toks:
        if t == "e":
            if not precisa_e:
                return None
            precisa_e, depois_do_e = False, True
            continue
        v = _VOCAB.get(t)
        if v is None or precisa_e:
            return None
        grupo = 4 if v >= 100 else 3 if v >= 20 else 2 if v >= 10 else 1
        if anterior is not None and (grupo >= anterior or anterior == 2 or (anterior == 3 and grupo == 2)):
            return None
        total += v
        anterior = grupo
        precisa_e, depois_do_e = True, False
    return None if depois_do_e else total or None


# --- a regra simples: publicação, prazo, data certa ---------------------------------------------------------------
# Algarismos só ASCII ([0-9], nunca \d): "٩٠" não é 90. Todas as expressões abaixo terminam em `$`: a frase inteira.

_MESES = "janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro".split("|")
_DATA = (r"(?:(?P<d>[0-9]{1,2})o?\s+de\s+(?P<m>" + "|".join(_MESES) + r")\s+de\s+(?P<a>[0-9]{4})"
         r"|(?P<d2>[0-9]{1,2})[/.](?P<m2>[0-9]{1,2})[/.](?P<a2>[0-9]{4}))")
_NOUNS = (r"(?:lei complementar|lei delegada|lei|decreto[- ]lei|decreto legislativo|decreto|medida provisoria"
          r"|emenda constitucional|codigo|resolucao|instrucao normativa|portaria)")
_PUBLICACAO = (
    r"(?:(?:na|da)\s+data\s+(?:d[ae]|do)\s+(?:sua\s+)?publicacao(?:\s+oficial)?"
    r"|(?:no\s+dia|no\s+ato)\s+(?:d[ae]|do)\s+(?:sua\s+)?publicacao(?:\s+oficial)?"
    r"|a\s+partir\s+(?:da\s+data\s+)?d[ae]\s+(?:sua\s+)?publicacao(?:\s+oficial)?)"
    r"(?:\s+(?:desta|deste)\s+" + _NOUNS + ")?"
    r"(?:\s+no\s+diario\s+oficial(?:\s+da\s+uniao)?)?"
)
_LIGACAO = (r"(?:(?:apos|depois\s+d[ae]|contados?|a\s+contar)\s+(?:a\s+partir\s+)?)?(?:d[ae]\s+)?(?:a\s+)?"
            r"(?:data\s+d[ae]\s+)?(?:sua\s+)?publicacao(?:\s+oficial)?(?:\s+(?:desta|deste)\s+" + _NOUNS + ")?")
_PRAZO_PRE = r"(?:apos\s+|depois\s+de\s+)?(?:(?:de|trans)corridos?\s+)?"
_NUM = r"(?:(?P<alg>[0-9]{1,4})(?:\s*\((?P<par>[^()]*)\))?|(?P<ext>" + _NUM_EXT + "))"
_UNID = r"\s+(?P<un>dias?|mes(?:es)?|anos?)"
_PRAZO_APOS = re.compile("^" + _PRAZO_PRE + _NUM + _UNID + r"\s+" + _LIGACAO + "$")
_PRAZO_EM = re.compile(r"^em\s+" + _NUM + _UNID + "$")  # "em 90 dias": prazo contado da publicação, sem outra âncora
_PUBLICACAO_RE = re.compile("^" + _PUBLICACAO + "$")
_DATA_CERTA = re.compile(r"^(?:em|a|no\s+dia|na\s+data\s+de|a\s+partir\s+d[eao]|a\s+partir\s+do\s+dia|a\s+contar\s+d[eao])"
                         r"\s+(?:dia\s+)?" + _DATA + "$")


def _data_iso(m: re.Match) -> str | None:
    g = m.groupdict()
    try:
        if g.get("d"):
            return date(int(g["a"]), _MESES.index(g["m"]) + 1, int(g["d"])).isoformat()
        return date(int(g["a2"]), int(g["m2"]), int(g["d2"])).isoformat()
    except ValueError:  # 30 de fevereiro, mês 13
        return None


def _simples(s: str) -> tuple[Termo | None, str | None]:
    """(termo, motivo da abstenção). `s` é a frase canônica depois de "em vigor", sem cauda, sem ponto final."""
    s = s.strip()
    if _PUBLICACAO_RE.match(s):
        return Termo("publicacao", None), None
    m = _PRAZO_APOS.match(s) or _PRAZO_EM.match(s)
    if m:
        if m.group("alg"):
            n = int(m.group("alg"))
            if m.group("par") is not None:
                e = _extenso_para_int(m.group("par"))
                if e is None:
                    return None, "prazo_extenso_nao_lido"
                if e != n:
                    return None, "prazo_numero_diverge_do_extenso"
        else:
            n = _extenso_para_int(m.group("ext"))
            if n is None:
                return None, "prazo_extenso_nao_lido"
        if n <= 0:
            return None, "prazo_zero"
        un = m.group("un")
        return Termo("dias" if un.startswith("dia") else "meses" if un.startswith("mes") else "anos", n), None
    m = _DATA_CERTA.match(s)
    if m:
        iso = _data_iso(m)
        return (Termo("data_certa", iso), None) if iso else (None, "data_impossivel")
    return None, "fora_da_gramatica"




def _norm_especie(x: str) -> str:
    return x.replace("-", " ")


def _concorda(t: str, suj: str | None) -> bool:
    """Toda remissão "desta/deste X" tem de ser a espécie do sujeito da frase."""
    return all(suj is not None and _norm_especie(m.group(1)) == suj
               for m in re.finditer(r"\bd(?:esta|este)\s+(" + _NOUNS + r")\b", t))


# --- cauda de revogação e produção de efeitos ---------------------------------------------------------------------

_CAUDA = re.compile(r"(?:\s*[,;.]\s*|\s+e\s+|\s+)(?=(?:ficando\s+|ficam\s+)?(?:revogad[oa]s?\b|revoga(?:m|ndo)?[- ]se\b"
                    r"|revogand[oa]\b|revogam?\b))")
# A cauda não pode trazer data, prazo, condição nem segunda oração ("em 1º de janeiro de 2030", "a partir", ";").
_CAUDA_PROIBIDA = re.compile(r"efeito|vigor|vigencia|a partir|exceto|salvo|ressalvad|quanto|produz|retroag|aplic|apos|prazo"
                             r"|decorrid|quando|;|\bem\s+[0-9]|\bcontad\w*")
_CAUDA_VOCAB = frozenset((
    "o a os as do da dos das de e ou ao aos no na nos nas bem como em especial notadamente especialmente ficando ficam fica "
    "revogado revogada revogados revogadas revoga revogam revogando se disposicoes disposicao contrario demais anteriores "
    "art arts artigo artigos inciso incisos paragrafo paragrafos unico alinea alineas caput item itens n numero numeros nrs "
    "ato atos decreto decretos lei leis complementar complementares delegada medida medidas provisoria provisorias emenda "
    "emendas constitucional constitucionais legislativo legislativos janeiro fevereiro marco abril maio junho julho agosto "
    "setembro outubro novembro dezembro"
).split())
_CAUDA_TOKEN = re.compile(r"\s*(?:(?P<w>[a-z]+)|(?P<n>[0-9][0-9./-]*)|(?P<p>[,.§-]))")
_ROMANO = re.compile(r"[ivxlc]{1,6}")


def _cauda_ok(c: str) -> bool:
    """Gramática positiva da cauda: só vocabulário de revogação e de citação de atos e dispositivos."""
    pos, viu = 0, False
    while pos < len(c):
        m = _CAUDA_TOKEN.match(c, pos)
        if not m:
            return c[pos:].strip() == ""
        pos = m.end()
        w = m.group("w")
        if w:
            if w not in _CAUDA_VOCAB and len(w) > 1 and not _ROMANO.fullmatch(w):
                return False
            viu = True
    return viu


_MES = "|".join(_MESES)
# Qualquer marcador de tempo: data, ano, mês, prazo ou preposição temporal.
_TEMPORAL = re.compile(r"\ba\s+partir\b|\ba\s+contar\b|\bdesde\b|\bapos\b|\bate\b|\bdepois\b|\bprazo\b|\bdias?\b|\bmeses\b|\bmes\b"
                       r"|\banos?\b|\bdecorrid\w*|\btranscorrid\w*|\bocorr\w*|\btermo\s+inicial\b|\b(?:de|em|do|no)\s+(?:" + _MES + r")\b|\b(?:19|20)[0-9]{2}\b|[0-9]{1,2}o?\s+de\s|[0-9]{1,2}[/.][0-9]{1,2}[/.][0-9]{2,4}")
_CITACAO = re.compile(r"\b" + _NOUNS + r"\s+n(?:o|\.)?\s*[0-9][0-9.]*(?:/[0-9]{2,4})?"
                      r"(?:,?\s+de\s+(?:[0-9]{1,2}o?\s+de\s+(?:" + _MES + r")\s+de\s+)?[0-9]{4})?")


def _sem_citacoes(c: str, marca: str = "ato") -> str:
    """Troca por `marca` ("ato") as citações de ato em forma fechada ("Lei nº 8.112, de 11 de dezembro de 1990")."""
    return _CITACAO.sub(marca, c)


def _sem_cauda(o: str, c: str, ini: int, fim: int) -> tuple[int, str | None]:
    """(fim sem a cauda, motivo). Só aceita cauda que comece por revogação e seja limpa: tirada a citação de atos, nada
    de data, ano, mês, prazo ou palavra temporal."""
    m = _CAUDA.search(c, ini, fim)
    if not m:
        return fim, None
    cauda = _sem_citacoes(c[m.end():fim].strip(" ,."))
    if _CAUDA_PROIBIDA.search(cauda) or _TEMPORAL.search(cauda):
        return fim, "cauda_com_data_prazo_ou_vigor"
    if not _cauda_ok(cauda):
        return fim, "cauda_fora_da_gramatica"
    return m.start(), None




# --- cláusula -----------------------------------------------------------------------------------------------------

_SUJ = r"(?:est[ea]|o\s+presente|a\s+presente)\s+(?P<suj>" + _NOUNS + r")\b"
_VIGOR = re.compile("^" + _SUJ + r"\s*,?\s*(?:entra|entram|entrara|entrarao),?\s+em\s+vigor")


_MAX_CLAUSULA = 2000  # frase de vigor maior que isto não é cláusula
_MAX_TEXTO = 500_000  # texto maior que isto não é analisado: o ato fica `nao_verificado`
_MAX_MOTIVOS = 100
_ANEXO = re.compile(r"(?:anexo|suplemento)-")

# --- alfabeto fechado -----------------------------------------------------------------------------------------------
# Letras latinas (com acento), dígitos ASCII, espaço, quebra de linha e a pontuação comum. Nada de lista de proibidos: o que
# não está aqui (controles bidirecionais, hífen discricionário, largura zero, dígitos de outros sistemas ...) não é lido.
_PONTUACAO = frozenset(" \n.,;:-–—()ºª°§/\"'“”’")


@lru_cache(maxsize=None)
def _char_ok(c: str) -> bool:
    if c in _PONTUACAO or "0" <= c <= "9":
        return True
    return c.isalpha() and "LATIN" in unicodedata.name(c, "")


def _no_alfabeto(texto: str) -> bool:
    return all(_char_ok(c) for c in set(texto))


# --- termo temporal -------------------------------------------------------------------------------------------------
# Lista deliberadamente LARGA: falso positivo só gera `nao_verificado`, que é seguro. Casa na forma "colada" (normalizada, sem
# nenhum espaço), para pegar palavra partida por hífen, quebra de linha ou caractere estranho.
_RADICAIS = (
    "vig", "vacatio", "vacanc", "efeito", "eficac", "retroa", "aplic", "exig", "obrig", "valid", "valer", "vale", "prazo", "termo",
    "inici", "comec", "partir", "desde", "ate", "apos", "depois", "antes", "enquanto", "quando", "durante", "data", "dia", "mes",
    "ano", "seman", "hora", "exercic", "semestr", "trimestr", "bimestr", "quinzen", "decorr", "transcorr", "public", "regulament",
    "edic", "forca", "reger", "rege", "ora", "janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
    "setembro", "outubro", "novembro", "dezembro", "produz", "surt", "condicion", "suspens", "prorrog", "revog", "transit",
)
_RE_RADICAL = re.compile("|".join(_RADICAIS))
_NAO_ALNUM = re.compile(r"[\W_]+")
_ANO_NUM = re.compile(r"(?<![0-9])(?:1[5-9][0-9]{2}|20[0-9]{2}|21[0-9]{2})(?![0-9])")
_DATA_NUM = re.compile(r"[0-9]{1,2}\s*[/.]\s*[0-9]{1,2}\s*[/.]\s*[0-9]{2,4}")


def _normalizada(texto: str) -> str:
    """NFKD, sem diacríticos, minúsculas; tudo que não é letra nem dígito vira espaço."""
    d = unicodedata.normalize("NFKD", texto)
    d = "".join(c for c in d if not unicodedata.combining(c)).lower()
    return " ".join(_NAO_ALNUM.sub(" ", d).split())


@lru_cache(maxsize=2048)
def _tem_termo_temporal(texto: str) -> bool:
    n = _normalizada(texto)
    return bool(_RE_RADICAL.search(n.replace(" ", "")) or _ANO_NUM.search(n)
                or _DATA_NUM.search(unicodedata.normalize("NFKC", texto)))


# --- leitura da cláusula --------------------------------------------------------------------------------------------

def _vigente(p: Provision) -> Redaction | None:
    try:
        return p.current_redaction()
    except (AmbiguousProvision, RevokedProvision):
        return None


def _prefixos(caminho: str) -> list[str]:
    """Caminhos dos ascendentes ("art9.caput.inc1" -> "art9", "art9.caput")."""
    partes = caminho.split(".")
    return [".".join(partes[:i]) for i in range(1, len(partes))]


def _ler_texto(caminho: str, bruto: str) -> tuple[Clausula | None, str | None]:
    """(cláusula, motivo). (None, None): o texto não tenta ser cláusula de vigência; (None, motivo): tentou e não foi lido."""
    if len(bruto) > _MAX_TEXTO:
        return None, None
    o = _limpar(bruto)
    c = _canon(o)
    mv = _VIGOR.match(c)
    if not mv:
        return None, None
    if _ANEXO.match(caminho):
        return None, "clausula_em_anexo"  # a cláusula do ato não está em anexo
    if not _no_alfabeto(bruto):
        return None, "caractere_fora_do_alfabeto"
    if len(c) > _MAX_CLAUSULA:
        return None, "texto_longo_demais"
    fim, mot = _sem_cauda(o, c, mv.end(), len(c.rstrip(" .")))
    if mot:
        return None, mot
    ini = fim - len(c[mv.end():fim].lstrip(" ,;"))
    t = c[ini:fim]
    if not _concorda(t, _norm_especie(mv.group("suj"))):  # "... publicação desta Portaria" numa Lei
        return None, "remissao_a_outra_especie"
    termo, mot = _simples(t)
    if termo is None:
        return None, mot
    return Clausula(caminho, termo, o[:ini + len(t)].rstrip()), None


def _red_ok(r: object) -> bool:
    return (isinstance(r, Redaction) and isinstance(r.text, str) and isinstance(r.struck, bool)
            and isinstance(r.superseded_without_strike, bool) and isinstance(r.annotations, list)
            and all(isinstance(a, Annotation) and isinstance(a.raw, str) and isinstance(a.kind, str) for a in r.annotations))


def _entrada_valida(dispositivos: object) -> bool:
    """Lista de `Provision` com todos os campos lidos no tipo esperado, validada ANTES de qualquer acesso."""
    if not isinstance(dispositivos, list):
        return False
    for p in dispositivos:
        if not (isinstance(p, Provision) and isinstance(p.path, str) and isinstance(p.ambiguous, bool)
                and isinstance(p.headings, list) and all(isinstance(h, str) for h in p.headings)
                and (p.rubrica is None or isinstance(p.rubrica, str))
                and isinstance(p.redactions, list) and isinstance(p.concurrent_redactions, list)
                and all(_red_ok(r) for r in p.redactions) and all(_red_ok(r) for r in p.concurrent_redactions)):
            return False
    return True


def ler_clausulas(dispositivos: list[Provision], *, leitura_completa: bool) -> Leitura:
    """Lê a cláusula de vigência e diz se o resto do ato está `limpo` ou `nao_verificado`. Não modifica a entrada; nenhuma
    entrada levanta exceção."""
    if not _entrada_valida(dispositivos):
        return Leitura((), "nao_verificado", (("", "entrada_fora_do_formato"),))
    motivos: list[tuple[str, str]] = []
    vistos: set[tuple[str, str]] = set()

    def motivo(caminho: str, texto: str) -> None:
        if (caminho, texto) not in vistos and len(motivos) < _MAX_MOTIVOS:
            vistos.add((caminho, texto))
            motivos.append((caminho, texto))

    caminhos = {p.path for p in dispositivos}
    sem_vigente = {p.path for p in dispositivos if _vigente(p) is None}
    lidas: list[tuple[Clausula, Redaction]] = []
    for p in dispositivos:
        r = _vigente(p)
        if r is None or p.path + ".caput" in caminhos:  # agregado: o `.caput` e cada descendente são os dispositivos lidos
            continue
        cl, mot = _ler_texto(p.path, r.text)
        if cl is not None and any(a in sem_vigente for a in _prefixos(p.path)):
            cl, mot = None, "ascendente_sem_texto_vigente"  # a revogação do artigo vale para o `.caput` e os descendentes
        if cl is not None:
            lidas.append((cl, r))
        elif mot:
            motivo(p.path, mot)
    if len(lidas) > 1:
        for cl, _ in lidas:
            motivo(cl.dispositivo_fonte, "clausulas_multiplas")
        lidas = []
    if not lidas:
        motivo("", "sem_clausula_lida")
    if not leitura_completa:
        motivo("", "leitura_incompleta")
    lida = lidas[0] if lidas else None
    for p in dispositivos:
        todas = [*p.redactions, *p.concurrent_redactions]
        if not any(any(ch.isalnum() for ch in r.text) for r in todas):
            motivo(p.path, "dispositivo_sem_texto")
        textos = [r.text for r in todas if lida is None or r is not lida[1]]
        for r in todas:
            if r.annotations:
                motivo(p.path, "anotacao")
            textos.extend(a.raw for a in r.annotations)
        textos.extend(t for t in (p.rubrica, *p.headings) if t)
        for t in textos:
            if len(t) > _MAX_TEXTO:
                motivo(p.path, "texto_longo_demais")
            elif not _no_alfabeto(t):
                motivo(p.path, "caractere_fora_do_alfabeto")
            elif _tem_termo_temporal(t):
                motivo(p.path, "termo_temporal")
    resto = "limpo" if lida and leitura_completa and not motivos else "nao_verificado"
    return Leitura((lida[0],) if lida else (), resto, tuple(motivos))
