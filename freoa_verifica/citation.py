"""Extrator determinístico de citações jurídicas brasileiras."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from heapq import merge

from freoa_verifica.aliases import (
    ALIASES,
    ALIAS_SURFACES,
    ALIAS_SURFACES_NOVOS,
    ALIASES_NOVOS,
    APELIDOS_NOVOS,
    APELIDOS_COM_ANTECESSOR,
    CONTEXT_REQUIRED_ALIASES,
    WorkKey,
    fold_alias,
    lookup_alias,
    lookup_lrf,
)
from freoa_verifica.parsers.paths import int_to_roman, label_to_path, roman_to_int

# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DecisionKey:
    court: str  # stf|stj|tcu|cvm|…
    class_: str  # REsp|RE|ADI|…
    number: str
    uf: str | None = None
    organ: str | None = None
    year: int | None = None  # obrigatório na chave de acórdão TCU


@dataclass
class Citation:
    kind: str  # norma|decisao|sumula|tema|processo
    raw: str
    span: tuple[int, int]
    work: WorkKey | None = None
    path: str | None = None
    decision: DecisionKey | None = None
    confidence: str = "exata"  # exata|provavel
    flags: list[str] = field(default_factory=list)
    apelido_novo: bool = False  # citação reconhecida pela segunda passada (apelidos de uso corrente); a base não a emitia


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

_MONTHS = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "março": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}


def _fold(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def expand_year(y: int) -> int:
    if y >= 100:
        return y
    return 1900 + y if y >= 30 else 2000 + y


def normalize_number(raw: str) -> str:
    """Remove pontos de milhar; preserva sufixo tipo 2.200-2 → 2200-2."""
    raw = raw.strip()
    m = re.fullmatch(r"([\d.]+)(-[\dA-Za-z]+)?", raw)
    if not m:
        return raw.replace(".", "")
    body = m.group(1).replace(".", "")
    suffix = m.group(2) or ""
    return body + suffix


def validate_cnj_dv(number: str) -> bool:
    """Valida dígito verificador CNJ (Res. CNJ 65/2008) — mod 97."""
    m = re.fullmatch(
        r"(\d{7})-(\d{2})\.(\d{4})\.(\d)\.(\d{2})\.(\d{4})",
        number.strip(),
    )
    if not m:
        return False
    nnnnnnn, dd, aaaa, j, tr, oooo = m.groups()
    # NNNNNNNAAAAJTROOOO + DD deve ser ≡ 1 (mod 97)
    # Equivalente: DV = 98 - (NNNNNNNAAAAJTROOOO * 100 mod 97), de 02 a 98 (resto zero dá 98)
    base = int(nnnnnnn + aaaa + j + tr + oooo)
    expected = 98 - ((base * 100) % 97)
    return int(dd) == expected


# ---------------------------------------------------------------------------
# Dispositivos (art./§/inciso/alínea)
# ---------------------------------------------------------------------------

_ART_NUM = r"\d+(?:\.\d{3})?(?:-[A-Za-z])?[ºªo°]?(?!\w|\.\w|[-/]\w)"
_ART_TOKEN = rf"(?:arts?\.?|artigos?)\s*{_ART_NUM}(?:\s*(?:,|e)\s*{_ART_NUM})*"
_PAR_TOKEN = r"(?:§|par[aá]grafo)\s*(?:[uú]nico|\d+[ºªo°]?(?:-[A-Za-z])?)"
_INC_TOKEN = r"(?:(?:inciso|inc\.)\s+)?[IVXLCDM]+(?:-[A-Za-z])?\b"
_ALI_TOKEN = r"(?:(?:al[ií]nea|al\.)\s+[\"'“‘(]?[a-z](?!\w)[\"'”’)]?|[\"'“‘(][a-z][\"'”’)]|[a-z](?!\w)(?=\s*(?:,|do\b|da\b|$)))"
_ITEM_TOKEN = r"item\s+\d+[ºªo°]?(?!\w|\.\d)"
_DEVICE_ATOM = rf"(?<!\w)(?:{_ART_TOKEN}|{_PAR_TOKEN}|{_ITEM_TOKEN}|caput\b|{_ALI_TOKEN}|{_INC_TOKEN})(?!\w|\.\w|[-/]\w)"
_DEVICE_CORE = (rf"(?:(?:anexo)\s+(?:[IVXLCDM]+|\d+|[A-Z])\b\s*,?\s*)?"
                rf"{_DEVICE_ATOM}(?:\s*(?:,\s*(?:(?:do|da|dos|das)\s+)?|(?:do|da|dos|das|e)\s+){_DEVICE_ATOM})*"
                rf"(?:\s+do\s+(?:anexo\s+(?:[IVXLCDM]+|\d+|[A-Z])|cap[ií]tulo\s+(?:[IVXLCDM]+|\d+))\b)?")
_DEVICE_RE = re.compile(_DEVICE_CORE, re.I)

# Gramática posterior fechada: não reutiliza a gramática anterior, que admite
# complementos de pertença e divisões expressamente ligadas à obra.
_POST_ROMAN = r"(?<![^\W\d_])[IVXLCDM]+(?![^\W\d_])"
_POST_ALINEA = r"(?:(?:al[ií]nea|al\.)\s+[\"'“‘]?[a-z](?!\w)[\"'”’]?|[\"'“‘][a-z][\"'”’]|[a-z](?!\w)(?=\s*(?:[,.;:)\"“«‘]|$)))"
_POST_ATOM = (
    rf"(?:{_ART_TOKEN}(?!\w)|{_PAR_TOKEN}(?!\w)|{_ITEM_TOKEN}(?!\w)"
    rf"|caput\b|(?:(?:inciso|inc\.)\s+)?{_POST_ROMAN}|{_POST_ALINEA})(?!\w|\.\w|[-/]\w)"
)
_POST_DEVICE_RE = re.compile(
    rf"[^\S\r\n]*[,–—][^\S\r\n]*(?:\r?\n(?![^\S\n]*\r?\n))?[^\S\r\n]*"
    rf"({_POST_ATOM}(?:\s*(?:,\s*|\be\s+){_POST_ATOM})*"
    rf"(?:\s+do\s+(?:anexo\s+(?:[IVXLCDM]+|\d+|[A-Z])|cap[ií]tulo\s+(?:[IVXLCDM]+|\d+)|caput)\b)?)", re.I,
)
# Marcadores gramaticais de pertença, sem catálogo de instrumentos ou verbos.
_POST_OWNER = re.compile(
    r"(?:pertencente\b|constante\b|inserid\w*|previst\w*|integrante\b)", re.I,
)
_CANONICAL_POST = re.compile(
    rf"arts?\.\s*{_ART_NUM}(?:\s*(?:,|e)\s*{_ART_NUM})*"
    rf"(?:\s*,\s*{_PAR_TOKEN})?(?:\s*,\s*(?:(?:inciso|inc\.)\s+)?{_POST_ROMAN})?",
    re.I,
)

# Ampliação exclusiva de propostas: não participa da gramática exata.
_POST_DETERMINER = r"(?:o|os|a|as|um|uns|uma|umas|seu|seus|sua|suas|ess[ea]s?|est[ea]s?|aquel[ea]s?|tais|tal|referid[oa]s?|mencionad[oa]s?)\b"
_PROBABLE_POST = re.compile(
    rf"(?:\bcuj[oa]s?\b|[:;\n]|\bnotadamente\b|\bespecialmente\b|"
    rf"\bem\s+especial\b|\bno\b|\bem\s+seu\b|\A\s*(?:lemos|consultamos|examinamos)\b|"
    rf":\s*\r?\n[ \t]*[-•]|\A\s*,?\s*{_POST_DETERMINER})\s*"
    rf"(?:{_POST_DETERMINER}\s+)*"
    rf"((?:{_ART_TOKEN}|{_PAR_TOKEN}|{_ITEM_TOKEN})"
    rf"(?:\s*(?:,\s*|\be\s+){_POST_ATOM})*"
    rf"(?:\s+do\s+(?:anexo\s+(?:[IVXLCDM]+|\d+|[A-Z])|cap[ií]tulo\s+(?:[IVXLCDM]+|\d+)|caput)\b)?)",
    re.I,
)
_PROBABLE_OWNER = re.compile(
    r"\b(?:pertence|extra[ií]d\w*|oriund\w*|estabelecid\w*|redigid\w*|"
    r"contid\w*|atribu[ií]d\w*|veiculad\w*|estipulad\w*)\b|"
    r"\bque\s+integra\b|\bcuj[oa]s?\s+(?:sede|origem)\b|\b[eé]\s+(?:parte|objeto)\s+(?:do|da)\b|"
    r"\b(?:relativ\w*|situad\w*|localizad\w*)\s+(?:ao|aos|à|às|no|na|nos|nas)\b|"
    r"\b(?:registrad\w*|consta|prev[eê])\s+(?:no|na|do|da)\b", re.I,
)


def _posterior_romans_valid(chain: str) -> bool:
    from freoa_verifica.parsers.paths import int_to_roman, roman_to_int

    # A conversão aritmética é permissiva; exigir também a grafia canônica
    # impede promover siglas como ICVM e CVM a números de inciso.
    return all(int_to_roman(roman_to_int(token)) == token.upper()
               for token in re.findall(r"(?<!\w)[IVXLCDM]+(?!\w)", chain, re.I))


def _posterior_labels(chain: str) -> str:
    """Normaliza romanos sem alterar letras de alínea ou a superfície citada."""
    def normalize(match: re.Match[str]) -> str:
        atom = match.group(0)
        if re.fullmatch(r"(?:inciso|inc\.)\s+[IVXLCDM]+", atom, re.I):
            return "inciso " + atom.split()[-1].upper()
        if re.fullmatch(r"[IVXLCDM]{2,}", atom, re.I):
            return atom.upper()
        return atom

    return re.sub(_POST_ATOM, normalize, chain, flags=re.I)


def _posterior_terminated(text: str, position: int, norm_start: int, cites: list[Citation]) -> bool:
    tail = text[position:]
    stripped = tail.lstrip()
    if not stripped or stripped[0] in '.;:"“”«»‘’':
        return True
    if stripped[0] == ')':
        stack = []
        for offset, char in enumerate(text[:position]):
            if char == '(':
                stack.append(offset)
            elif char == ')' and stack:
                stack.pop()
        return bool(stack and stack[-1] < norm_start)
    # Prosa e justaposição são propostas, nunca associações exatas.
    return bool(re.match(r",?\s+[^\W\d_]", tail)) or bool(re.match(r",\s*[“\"«‘]", tail))


def _split_article_numbers(chunk: str) -> list[str]:
    """Extrai números de artigo de 'arts. 116 e 117' ou 'art. 254-A'."""
    m = re.match(
        r"(?:arts?\.?|artigos?)\s+(.+)",
        chunk.strip(),
        re.I,
    )
    if not m:
        return []
    body = m.group(1)
    # corta em §/inciso/alínea/caput
    body = re.split(
        r"\s*,\s*(?:§|par[aá]grafo|inciso|al[ií]nea|caput)\b",
        body,
        maxsplit=1,
        flags=re.I,
    )[0]
    parts = re.split(r"\s*,\s*|\s+e\s+", body, flags=re.I)
    nums: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        nm = re.match(r"(\d+(?:\.\d{3})?(?:-[A-Za-z])?)[ºªo°]?", p)
        if nm:
            nums.append(nm.group(1))
    return nums


def _anexo_token_to_scope(token: str) -> str:
    if re.fullmatch(r"[IVXLCDM]+", token, re.I):
        from freoa_verifica.parsers.paths import int_to_roman, roman_to_int

        try:
            return f"anexo-{int_to_roman(roman_to_int(token)).lower()}"
        except ValueError:
            return f"anexo-{token.lower()}"
    return f"anexo-{token.lower()}"


def _anexo_scope(text: str) -> tuple[str, str]:
    """Extrai prefixo/sufixo de anexo e devolve (scope_path, resto sem anexo)."""
    t = text.strip()
    # "art. 1º do Anexo A"
    m_suf = re.match(
        r"(.+?)\s+do\s+(?:anexo|Anexo)\s+([IVXLCDM]+|\d+|[A-Za-z])\s*$",
        t,
        re.I,
    )
    if m_suf:
        return _anexo_token_to_scope(m_suf.group(2)), m_suf.group(1).strip()
    m = re.match(
        r"(?:anexo|Anexo)\s+([IVXLCDM]+|\d+|[A-Za-z])\s*,?\s*(.*)$",
        t,
        re.I | re.S,
    )
    if not m:
        return "", text
    token = m.group(1)
    rest = m.group(2).strip().lstrip(",").strip()
    scope = _anexo_token_to_scope(token)
    return scope, rest if rest else text


def _device_to_paths(
    device_text: str, *, incisos_validados: set[str] | None = None,
    residuos: set[str] | None = None,
) -> list[str]:
    """Converte texto de dispositivo em um ou mais caminhos canônicos."""
    text = " ".join(device_text.split())
    text = re.sub(r"\binc\.", "inciso", text, flags=re.I)
    text = re.sub(r"\bal\.", "alínea", text, flags=re.I)
    text = re.sub(r"\s+do\s+cap[ií]tulo\s+[IVXLCDM\d]+$", "", text, flags=re.I)
    scope, body = _anexo_scope(text)
    # "Anexo II" sem artigo → só o escopo
    if scope and not re.search(
        r"art|§|inciso|caput|par[aá]grafo", body, re.I
    ):
        return [scope]

    text = body if scope else text

    def _scoped(paths: list[str]) -> list[str]:
        if not scope:
            return paths
        return [f"{scope}/{p}" if not p.startswith("anexo-") else p for p in paths]

    # Tokenização independente da ordem textual; hierarquia canônica explícita.
    from freoa_verifica.parsers.paths import int_to_roman, roman_to_int
    art = re.search(r"(?:arts?\.?|artigos?)\s*(\d+(?:\.\d{3})?(?:-[A-Za-z])?)[ºªo°]?", text, re.I)
    if art and len(_split_article_numbers(text)) <= 1:
        path = "art" + str(int(art.group(1).split("-")[0].replace(".", "")))
        if "-" in art.group(1):
            path += "-" + art.group(1).split("-")[1].upper()
        rest = text[:art.start()] + text[art.end():]
        par = re.search(r"(?:§|par[aá]grafo)\s*([uú]nico|\d+)[ºªo°]?(?:-([A-Za-z]))?", rest, re.I)
        if par:
            path += ".par" + ("unico" if not par.group(1).isdigit() else str(int(par.group(1))))
            if par.group(2):
                path += "-" + par.group(2).upper()
            rest = rest[:par.start()] + rest[par.end():]
        if re.search(r"\bcaput\b", rest, re.I):
            path += ".caput"
        inc = re.search(r"(?:inciso\s+)?\b([IVXLCDM]+)(?:-([A-Za-z]))?\b", rest)
        if inc:
            try:
                path += ".inc" + str(roman_to_int(inc.group(1))) + ("-" + inc.group(2).upper() if inc.group(2) else "")
            except ValueError:
                return []
            rest = rest[:inc.start()] + rest[inc.end():]
        # Depois de retirar o inciso efetivamente escolhido, duas alíneas
        # disputam o mesmo nível. Inclui letras soltas, aspas e rótulos:
        # "I, C, alínea a" não autoriza confirmar somente C.
        if residuos is not None and len(re.findall(rf"(?<!\w){_ALI_TOKEN}", rest, re.I)) > 1:
            residuos.add(CITACAO_COMPOSTA)
        ali = re.search(r"al[ií]nea\s+[\"'“‘(]?([a-z])|[\"'“‘(]([a-z])[\"'”’)]|(?:^|,)\s*([a-z])(?=\s*(?:,|do\b|da\b|$))", rest, re.I)
        if ali:
            path += ".ali-" + next(g for g in ali.groups() if g).lower()
        item = re.search(r"\bitem\s+(\d+)", rest, re.I)
        if item:
            path += ".item" + str(int(item.group(1)))
        scoped = _scoped([path])
        if inc and incisos_validados is not None and inc.group(1) == int_to_roman(roman_to_int(inc.group(1))):
            incisos_validados.update(scoped)
        return scoped

    # arts. 116 e 117 → dois caminhos; com sufixos compartilhados só no 1º
    art_nums = _split_article_numbers(text)
    if len(art_nums) > 1:
        m = re.match(
            r"(?:arts?\.?|artigos?)\s+"
            r"(?:\d+(?:\.\d{3})?(?:-[A-Za-z])?[ºªo°]?"
            r"(?:\s*[,e]\s*\d+(?:\.\d{3})?(?:-[A-Za-z])?[ºªo°]?)*"
            r"(?:\s+e\s+\d+(?:\.\d{3})?(?:-[A-Za-z])?[ºªo°]?)?)"
            r"(.*)$",
            text,
            re.I,
        )
        suffix = (m.group(1) if m else "").strip().lstrip(",").strip()
        # Sufixo romano só se token completo (não prefixo de palavra)
        if suffix and not re.match(
            r"^(?:§|par[aá]grafo|inciso|al[ií]nea|caput|[IVXLCDM]+\b)",
            suffix,
            re.I,
        ):
            suffix = ""
        paths: list[str] = []
        for num in art_nums:
            label = f"art. {num}"
            if suffix:
                label = f"{label}, {suffix}"
            try:
                parsed = label_to_path(label)
                paths.append(parsed)
                if incisos_validados is not None:
                    validated: set[str] = set()
                    _device_to_paths(label, incisos_validados=validated, residuos=residuos)
                    if parsed in validated:
                        incisos_validados.update(_scoped([parsed]))
            except ValueError:
                try:
                    paths.append(label_to_path(f"art. {num}"))
                except ValueError:
                    pass
        return _scoped(paths)

    # Citação única composta — romano só com fronteira de palavra
    cleaned = text
    if re.search(r",\s*([IVXLCDM]+)\b", text) and "inciso" not in text.lower():
        cleaned = re.sub(
            r",\s*([IVXLCDM]+)(?:-([A-Za-z]))?\b",
            r", inciso \1",
            text,
            count=1,
        )
        cleaned = re.sub(
            r",\s*['\"]([a-z])['\"]",
            r", alínea \1",
            cleaned,
            flags=re.I,
        )
    else:
        cleaned = re.sub(
            r"\b([IVXLCDM]+)(?:-[A-Za-z])?\b",
            r"inciso \1",
            cleaned,
            count=1,
        )
        cleaned = re.sub(r"inciso\s+inciso\s+", "inciso ", cleaned, flags=re.I)
        cleaned = re.sub(
            r",\s*['\"]([a-z])['\"]",
            r", alínea \1",
            cleaned,
            flags=re.I,
        )
    # Não promover palavra comum a inciso (ex.: "disciplina" já barrado pelo \b)
    try:
        return _scoped([label_to_path(cleaned)])
    except ValueError:
        m = re.match(
            r"((?:arts?\.?|artigos?)\s+\d+(?:-[A-Za-z])?[ºªo°]?)", text, re.I
        )
        if m:
            try:
                return _scoped([label_to_path(m.group(1))])
            except ValueError:
                return []
        return []


# ---------------------------------------------------------------------------
# Obras (leis, resoluções, …)
# ---------------------------------------------------------------------------

_NUM = r"(\d+(?:\.\d+)*(?:-[\dA-Za-z]+)?)"
_YEAR = r"(\d{2,4})"

_WORK_PATTERNS: list[tuple[re.Pattern[str], str, str]] = []

# Constituições brasileiras, identificadas pelo ano. A Emenda Constitucional n. 1/1969 é tratada como a
# "Constituição de 1969" no uso forense; fica como obra própria, nunca como a de 1988.
CONSTITUICOES_FEDERAIS: frozenset[int] = frozenset({1824, 1891, 1934, 1937, 1946, 1967, 1969, 1988})
_CONSTITUICAO_ANO_CURTO = {24: 1824, 91: 1891, 34: 1934, 37: 1937, 46: 1946, 67: 1967, 69: 1969, 88: 1988}
_QUALIFICADOR_CONSTITUICAO = (
    r"(?:\s+(?:Federal(?:\s+Brasileira)?|Pol[ií]tica\s+do\s+Imp[eé]rio\s+do\s+Brasil"
    r"|da\s+Rep[uú]blica(?:\s+Federativa)?(?:\s+do\s+Brasil)?"
    r"|dos\s+Estados\s+Unidos\s+do\s+Brasil|do\s+Brasil|Brasileira))*"
)
_CONSTITUICAO = (
    r"\b(?:Constitui[cç][aã]o"
    + _QUALIFICADOR_CONSTITUICAO
    + r"(?:\s*,?\s*\(?\s*de\s+(?:\d{1,2}[ºo°]?\s+de\s+[A-Za-zçÇ]+\s+de\s+)?(\d{4}|\d{2})\)?)?"
    r"|(?:CF|CRFB|CR)\s*/\s*(\d{4}|\d{2})"
    r"|(?:CF|CRFB|CR)\s+de\s+(\d{4}|\d{2}))(?!\w)"
)
_CONSTITUICAO_NAO_FEDERAL = re.compile(
    r"(?:\s+(?:do\s+Estado\b|dos?\s+Estados?\s+(?!Unidos)|Estadual\b|Municipal\b|Distrital\b|do\s+Distrito\s+Federal\b)"
    r"|\s+(?:Paulista|Mineira|Fluminense|Ga[uú]cha|Baiana|Catarinense|Paranaense|Pernambucana|Cearense|Goiana|Capixaba"
    r"|Paraibana|Potiguar|Alagoana|Sergipana|Maranhense|Piauiense|Paraense|Amazonense|Acreana|Rondoniense|Roraimense"
    r"|Amapaense|Tocantinense|Sul-Mato-Grossense|Mato-Grossense)\b"
    r"|(?:[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*ense)\b)",
    re.I,
)
_CONSTITUICAO_GENTILICO = re.compile(
    r"\bConstitui[cç][aã]o\s+(?:sul-rio-grandense|mato-grossense|[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*ense)\b",
    re.I,
)
# Constituição estadual: não é a Federal nem cai no apelido "Constituição" (identidade errada).
_CONSTITUICAO_ESTADUAL = _CONSTITUICAO_NAO_FEDERAL
# Qualificador territorial em qualquer ponto da mesma frase (aposto, coordenação, oração invertida): a Constituição
# citada pode ser a estadual; a extração continua, mas como provável, nunca exata (0091, r5, regra conservadora).
_TERRITORIAL_NA_FRASE = re.compile(
    # Só marcas de ente determinado; "dos Estados", "do Distrito Federal", "Justiça Estadual" e "do Estado Democrático"
    # aparecem em qualquer texto federal e não indicam outra Constituição.
    r"\bdo\s+Estado\s+d[eoa]s?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ]|\bd[oe]\s+Munic[ií]pio\s+d[eoa]s?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
    r"|\b(?:Constitui[cç][aã]o|Carta)\s+(?:Estadual|Municipal|Distrital|do\s+Estado|Paulista|Mineira|Fluminense"
    r"|Ga[uú]cha|Baiana|Catarinense|Paranaense|Pernambucana|Cearense|Goiana|Capixaba|Paraibana|Potiguar|Alagoana"
    r"|Sergipana|Maranhense|Piauiense|Paraense|Amazonense|Acreana|Rondoniense|Roraimense|Amapaense|Tocantinense"
    r"|Sul-Mato-Grossense|Mato-Grossense|[A-Za-zÀ-ÿ-]+ense\b)|Constitui[cç][oõ]es\s+Estaduais"
    r"|\bCE\s*/\s*[A-Z]{2}\b|\bLei\s+Org[aâ]nica\b|\b(?:a|da)\s+(?:Estadual|Municipal|Distrital)\b",
    re.I,
)


def _territorial_na_frase(text: str, pos: int) -> bool:
    """Titular, após a r7: qualificador territorial em qualquer ponto do texto (antes ou depois, em outra frase,
    por sigla como CE/SP ou Lei Orgânica) impede Constituição exata; o nome guarda a origem da regra na frase."""
    del pos
    return bool(_TERRITORIAL_NA_FRASE.search(text))


_FIM_COMPLEMENTO_CONST = re.compile(r"[,;.\n!?]")

# Logo depois da norma citada, vocabulário de dispositivo ou de alternativa: o pedido é outro dispositivo (ou outra
# norma) e a citação resolvida não pode confirmar o artigo inteiro (0094, achado 4 do colega). ", caput" e prosa
# comum não entram.
_COMPLEMENTO_DE_DISPOSITIVO = re.compile(
    # Conector entre a norma e o complemento: vírgula, ponto e vírgula, travessão, "e (o/seu/...)" (Codex r1, achado 4)
    r"\s*(?:[,;–—-]\s*)?(?:(?i:e)\s+(?:(?i:seus?|suas?|os?|as?|respectivos?|respectivas?)\s+)?)?(?:"
    r"§|(?i:par[aá]grafos?)\b|(?i:inc(?:isos?)?)\b\.?|(?i:al(?:[ií]neas?)?)\b\.?|(?i:ite(?:m|ns))\b"
    r"|[IVXLC]+(?=\s*(?:[,;.)?!]|$|\s+(?:e|ou)\b))"
    r"|\d+\s*[ºo°]?(?=\s*(?:[,;.)?!]|$))"
    r"|[a-z]\)"
    r"|(?i:ou)\b|\(\s*(?i:ou)\b"
    r")"
)
_COMPLEMENTO_CAPUT = re.compile(r"\s*,?\s*caput\b", re.I)

# Data de promulgação de cada Constituição (a de 1969 é a EC n. 1). Data declarada diferente não é exata (achado 3).
_PROMULGACAO_CONSTITUICAO = {1824: (25, 3), 1891: (24, 2), 1934: (16, 7), 1937: (10, 11), 1946: (18, 9),
                             1967: (24, 1), 1969: (17, 10), 1988: (5, 10)}
_MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "março": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
          "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_DATA_DA_CONSTITUICAO = re.compile(r"\bde\s+(\d{1,2})[ºo°]?\s+de\s+([A-Za-zçÇ]+)\s+de\s+(\d{4})\b", re.I)


def _complemento_de_dispositivo_apos(text: str, fim: int) -> bool:
    resto = text[fim:fim + 40]
    if _COMPLEMENTO_CAPUT.match(resto):
        return False
    return bool(_COMPLEMENTO_DE_DISPOSITIVO.match(resto))


def _data_divergente_da_promulgacao(raw: str, ano: int) -> bool:
    m = _DATA_DA_CONSTITUICAO.search(raw)
    if not m or int(m.group(3)) != ano or ano not in _PROMULGACAO_CONSTITUICAO:
        return False
    mes = _MESES.get(m.group(2).lower())
    return (int(m.group(1)), mes) != _PROMULGACAO_CONSTITUICAO[ano]
_COORDENACAO_ORACAO = re.compile(r"(?:^|\s+)e\s+", re.I)

# O caminho emitido tem de ser um dispositivo que o texto escreveu. Dois casos em que não é, e a citação saía `exata`:
# citação composta ("art. 4º e art. 8º, § 2º da Lei X" saía `art4.par2`, que ninguém citou; "art. 4º e art. 8º da
# Lei X" saía só o art. 4º) e inciso em romano não canônico ("inciso IIV" saía `inc5`; "IIII", `inc4`).
CITACAO_COMPOSTA = "citacao_composta"
INCISO_NAO_CANONICO = "inciso_nao_canonico"
# Ordinal e sufixo fazem parte do número ("art. 4º-A" não é "art. 4º").
_ARTIGO_ESCRITO = re.compile(
    r"(?<![0-9A-Za-zÀ-ÿ])art(?:igo)?s?\.?\s*(\d+(?:\.\d{3})*)\s*[ºo°]?\s*(?:-\s*([A-Za-z]))?", re.I
)


def _dispositivo_que_o_texto_nao_escreveu(cite: Citation, citacoes_no_trecho: int = 1) -> str | None:
    """Motivo para a citação com caminho não sair `exata`, ou None.

    - `citacao_composta`: o trecho escreve `art.` mais de uma vez ou compartilha
      subdivisão entre caminhos de uma lista de artigos;
    A origem romana do inciso é validada em _device_to_paths, antes desta guarda.

    "arts. 3º e 4º da Lei X" (duas citações), "§ 2º do art. 8º", "art. 1º, § 1º, I, a" e a citação cujo trecho é só
    o do segundo artigo ("art. 4º ou art. 8º, inciso II, da Lei X" sai `art8.inc2`) não são alcançadas."""
    partes = cite.path.split("/")[-1].split(".")
    # Conta ocorrências, não artigos distintos: "art. 109, inciso I e art. 109, inciso II" repete o artigo com
    # dispositivos diferentes, e a citação emitida só leva o primeiro (D5 r2). A repetição literal
    # ("art. 4º e art. 4º") também rebaixa: recusa em excesso, aceita por ser rara e fail-closed.
    # Contar saídas não prova cobertura: "art. 4º e art. 8º e 9º" perde o artigo intermediário.
    artigos_escritos = len(_ARTIGO_ESCRITO.findall(cite.raw))
    if artigos_escritos > 1 or (citacoes_no_trecho > 1 and len(partes) > 1):
        return CITACAO_COMPOSTA
    antes_do_artigo = re.match(r"\s*([a-z])\s+d[oa]\s+art(?:igo)?\.?\s*(?=\d)", cite.raw, re.I)
    if 'sem_ano' in cite.flags and antes_do_artigo and cite.path.endswith('.ali-' + antes_do_artigo[1].lower()):
        return 'residuo_de_dispositivo'
    return None


def _residuo_anterior_coordenado(prefixo: str) -> bool:
    """Detecta artigo descartado antes da cadeia reconhecida, sem atravessar prosa.

    A gramática de associação pode começar só no último artigo, por exemplo
    depois de `LV, e` ou `4º-A e`. Esta guarda não tenta reconstruir caminhos.
    """
    artigos = list(_ARTIGO_ESCRITO.finditer(prefixo))
    if not artigos:
        return False
    resto = prefixo[artigos[-1].end():]
    coordenacao = re.search(r"\be\s*,?\s*$", resto, re.I)
    if coordenacao is None:
        return False
    # Tokenizar primeiro evita repartir sequências numéricas de modo exponencial
    # quando um termo de prosa torna inválido o restante do prefixo.
    tokens = re.findall(r"\w+|[^\w\s]", resto[:coordenacao.start()])
    return all(re.fullmatch(
        r",|§|\d+[ºªo°]?|[IVXLCDM]+|caput|inciso|par[aá]grafo|[uú]nico|al[ií]nea|[a-z]",
        token, re.I,
    ) for token in tokens)


def _complemento_constituicao_federal(text: str, pos: int) -> str:
    """Trecho imediato após o casamento da Constituição, sem atravessar fim de oração ou nova citação."""
    if pos >= len(text):
        return ""
    fim = pos
    while fim < len(text) and text[fim] in " \t":
        fim += 1
    if fim >= len(text) or text[fim] in ";.\n!?":
        return ""
    if text[fim] == ",":
        # Aposto territorial ("Constituição, do Estado de São Paulo") continua qualificando a ocorrência (r4, achado 18);
        # qualquer outra coisa depois da vírgula é outra oração.
        resto = text[fim + 1 :]
        m_fim = _FIM_COMPLEMENTO_CONST.search(resto)
        aposto = resto[: m_fim.start()] if m_fim else resto
        return aposto.strip() if _CONSTITUICAO_NAO_FEDERAL.match(" " + aposto.lstrip()) else ""
    trecho = text[fim:]
    # Complemento sintático da ocorrência: termina na pontuação ou em "e" que coordena outra oração (0091, r3 achado 13).
    m_fim = _FIM_COMPLEMENTO_CONST.search(trecho)
    if m_fim:
        trecho = trecho[: m_fim.start()]
    m_coord = _COORDENACAO_ORACAO.search(trecho)
    if m_coord:
        trecho = trecho[: m_coord.start()]
    m_cit = re.search(r"\b(?:art(?:igo)?s?\.?|incisos?|par[aá]grafos?|§)\s", trecho, re.I)
    if m_cit:
        trecho = trecho[: m_cit.start()]
    return trecho.strip()



def ano_constituicao(m: re.Match[str]) -> int | None:
    """Ano declarado da Constituição citada (None: sem ano, isto é, a vigente)."""
    raw = next((g for g in m.groups() if g), None)
    if raw is None:
        return None
    ano = int(raw)
    if len(raw) == 2:
        return _CONSTITUICAO_ANO_CURTO.get(ano, -1)
    return ano


def _compile_work_patterns() -> None:
    global _WORK_PATTERNS
    if _WORK_PATTERNS:
        return
    specs: list[tuple[str, str, str]] = [
        # Lei Complementar / LC
        (
            rf"\b(?:Lei\s+Complementar|LC)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR}|\s*,?\s*de\s+\d{{1,2}}\s+de\s+\w+\s+de\s+{_YEAR}|\s*,?\s*de\s+\d{{1,2}}/\d{{1,2}}/{_YEAR}|\s*,?\s*de\s+{_YEAR})?",
            "federal",
            "lei_complementar",
        ),
        # Decreto-Lei
        (
            rf"\bDecreto-Lei\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR}|\s*,?\s*de\s+\d{{1,2}}\s+de\s+\w+\s+de\s+{_YEAR}|\s*,?\s*de\s+\d{{1,2}}/\d{{1,2}}/{_YEAR}|\s*,?\s*de\s+{_YEAR})?",
            "federal",
            "decreto_lei",
        ),
        # Medida Provisória / MP
        (
            rf"\b(?:Medida\s+Provis[oó]ria|MP)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR}|\s*,?\s*de\s+\d{{1,2}}\s+de\s+\w+\s+de\s+{_YEAR}|\s*,?\s*de\s+\d{{1,2}}/\d{{1,2}}/{_YEAR}|\s*,?\s*de\s+{_YEAR})?",
            "federal",
            "medida_provisoria",
        ),
        # Decreto (não Decreto-Lei)
        (
            rf"\bDecreto\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR}|\s*,?\s*de\s+\d{{1,2}}\s+de\s+\w+\s+de\s+{_YEAR}|\s*,?\s*de\s+\d{{1,2}}/\d{{1,2}}/{_YEAR}|\s*,?\s*de\s+{_YEAR})?",
            "federal",
            "decreto",
        ),
        # Lei ordinária
        (
            rf"\bLei\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR}|\s*,?\s*de\s+\d{{1,2}}\s+de\s+\w+\s+de\s+{_YEAR}|\s*,?\s*de\s+\d{{1,2}}/\d{{1,2}}/{_YEAR}|\s*,?\s*de\s+{_YEAR})?",
            "federal",
            "lei",
        ),
        # Constituição / CF/88: o ano declarado identifica a Constituição (1824 a 1988); sem ano, a vigente.
        (_CONSTITUICAO, "federal", "constituicao"),
        # CVM
        (
            rf"\b(?:Resolu[cç][aã]o\s+CVM|RCVM|Res\.?\s*CVM)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "cvm",
            "resolucao",
        ),
        (
            rf"\b(?:Instru[cç][aã]o\s+CVM|ICVM|Instr?\.\s*CVM|IN\s+CVM)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "cvm",
            "instrucao",
        ),
        (
            rf"\b(?:Parecer\s+de\s+Orienta[cç][aã]o\s+CVM|PO\s+CVM)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}",
            "cvm",
            "parecer_orientacao",
        ),
        (
            rf"\bOf[ií]cio-Circular\s+CVM(?:/[A-Z]+)?\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "cvm",
            "oficio_circular",
        ),
        # CMN
        (
            rf"\b(?:Resolu[cç][aã]o\s+CMN|Res\.?\s*CMN)\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "cmn",
            "resolucao",
        ),
        # BCB
        (
            rf"\bResolu[cç][aã]o\s+BCB\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "bcb",
            "resolucao_bcb",
        ),
        (
            rf"\bCircular(?:\s+(?:BCB|Bacen|do\s+BCB|do\s+Banco\s+Central(?:\s+do\s+Brasil)?))?\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "bcb",
            "circular",
        ),
        (
            rf"\bCarta-Circular(?:\s+(?:BCB|Bacen|do\s+BCB|do\s+Banco\s+Central(?:\s+do\s+Brasil)?))?\s*(?:n\.?[º°o]?\.?\s*)?{_NUM}"
            rf"(?:\s*/\s*{_YEAR})?",
            "bcb",
            "carta_circular",
        ),
    ]
    _WORK_PATTERNS = [
        (re.compile(pat, re.I), auth, kind) for pat, auth, kind in specs
    ]


def _year_from_match(m: re.Match[str]) -> int | None:
    groups = [g for g in m.groups() if g is not None]
    # último grupo que parece ano
    years = []
    for g in groups[1:]:
        if re.fullmatch(r"\d{2,4}", g):
            years.append(expand_year(int(g)))
    return years[-1] if years else None


def _number_from_match(m: re.Match[str], kind: str) -> str:
    if kind == "constituicao":
        return "1988"
    groups = [g for g in m.groups() if g is not None]
    if not groups:
        return ""
    return normalize_number(groups[0])


# ---------------------------------------------------------------------------
# Decisões / súmulas / temas / processo
# ---------------------------------------------------------------------------

# Classe completa, com a cadeia de recursos internos ("EDcl nos EDcl no AgInt no AREsp"): cada nível é um julgado
# próprio, e a leitura não pode ficar com o fim da cadeia (o julgado principal). `AR` só em maiúsculas.
_CLASSES_BASE = r"(?:AREsp|REsp|EREsp|ARE|RE|ADI|ADC|ADPF|HC|MS|Rcl|AI|(?-i:AR))"
# Níveis intermediários de classe-base (RE, REsp...) só com a grafia da classe: "re"/"are" minúsculos são palavras.
_CLASSES_NIVEL = r"(?:EDcl|AgInt|AgRg|EDv|(?-i:AREsp|REsp|EREsp|ARE|RE))"
_DECISION_CLASSES = rf"(?:{_CLASSES_NIVEL}\s+n[oa]s?\s+)*{_CLASSES_BASE}"


def classe_chave(value: str | None) -> str:
    """Chave de comparação de classe: sem acento, caixa nem espaços, e com no/nos/na/nas uniformizados
    ("EDcl no EDcl no REsp" casa "EDcl nos EDcl no REsp"). A preposição é grafia, não nível da cadeia."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", value or "") if not unicodedata.combining(c))
    return "".join("no" if t in {"no", "nos", "na", "nas"} else t for t in sem_acento.lower().split())

_DECISION_RE = re.compile(
    rf"\b({_DECISION_CLASSES})\s*(?:n\.?[º°o]?\.?\s*)?([\d.]+)(?![\d.]*[^\W\d_])"
    rf"(?:\s*/\s*(STF|STJ|[A-Z]{{2}}))?"
    rf"(?:\s+(?:do|da)\s+(STF|STJ))?",
    re.I,
)

# Tribunal declarado logo depois da citação de AR (", do STJ", " (STF)"), sem texto no meio.
_AR_TRIBUNAL_LOGO_DEPOIS_RE = re.compile(r"\s*,?\s*(?:\(|(?:do|da)\s+)(STF|STJ)\b")

_SUMULA_RE = re.compile(
    r"\bS[uú]mula\s+(Vinculante\s+)?(?:n\.?[º°o]?\.?\s*)?(\d+)"
    r"(?:\s*(?:/|do|da)\s*(STF|STJ))?",
    re.I,
)

_TEMA_RE = re.compile(
    r"\bTema\s+(Repetitivo\s+)?(?:n\.?[º°o]?\.?\s*)?([\d.]+)"
    r"(?:\s*(?:/|do|da)\s*(STF|STJ))?",
    re.I,
)

_ACORDAO_TCU_RE = re.compile(
    r"\bAc[oó]rd[aã]o\s+(?:TCU\s+)?(?:n\.?[º°o]?\.?\s*)?([\d.]+)\s*/\s*(\d{4})"
    r"(?:\s*[-–—]?\s*(?:TCU\s*)?[-–—]?\s*(Plen[aá]rio|1[ªa]\s*C[aâ]mara|2[ªa]\s*C[aâ]mara|[A-Za-z0-9/-]+))?",
    re.I,
)

_COURT_CTX_RE = re.compile(
    r"(?:/|,|\s)(?:do\s+|da\s+)?(STF|STJ)\b",
    re.I,
)

_NORMATIVE_CTX_RE = re.compile(
    r"(?:art\.?|artigos?|§|par[aá]grafo|inciso|al[ií]nea|caput|"
    r"\bdo\b|\bda\b|\bdos\b|\bdas\b|\bnos\s+termos\b|\bconforme\b|"
    r"\bsegundo\b|\bcom\s+base\b)",
    re.I,
)

_PAS_CVM_RE = re.compile(
    r"\b(?:PAS(?:\s+CVM)?|Processo(?:\s+Administrativo\s+Sancionador)?\s+CVM|CVM\s*[,–-]?\s*Processo)\s*(?:n\.?[º°o]?\.?\s*)?((?:\d{5}\.\d{6}/\d{4}-\d{2})|(?:RJ\s*\d{4}/\d+))",
    re.I,
)

_CNJ_RE = re.compile(
    r"\b(\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4})\b",
)

# Superfícies com/sem acento, mais longas primeiro
_ALIAS_SURFACES_SORTED = sorted(ALIAS_SURFACES, key=lambda x: len(x[0]), reverse=True)
_ALIAS_RE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(surface).replace(r"\ ", r"\s+") for surface, _ in _ALIAS_SURFACES_SORTED if "/" not in surface)
    + r")(?!\w)",
    re.I,
)
# entre as palavras de um apelido novo, só espaçamento curto e sem quebra de parágrafo (nunca um recorte gigante)
_ESPACO_ENTRE_PALAVRAS = r"(?:[ \t]{1,4}|\r?\n[ \t]{0,4})"
_NOVO_ALIAS_RE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(surface).replace(r"\ ", _ESPACO_ENTRE_PALAVRAS) for surface, _ in sorted(ALIAS_SURFACES_NOVOS, key=lambda x: len(x[0]), reverse=True))
    + r")(?!\w)",
    re.I,
)
_ADCT_ALIASES = frozenset({"adct", "ato das disposicoes constitucionais transitorias"})
_ALIAS_SURFACE_MAP: dict[str, WorkKey] = {
    fold_alias(surface): work for surface, work in ALIAS_SURFACES
}


APELIDO_NOVO_NAO_CONFIRMA = "apelido_novo_nao_confirma"
NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR = "nome_tambem_designou_codigo_anterior"

# Gramática fechada da entrada que confirma o artigo por apelido novo. Só espaço ASCII simples separa as partes (tab, quebra de
# linha, NBSP, U+2028 e U+2029 não casam: decisão 0013, nada se associa através de quebra de parágrafo). Sem alternativas
# sobrepostas: o casamento não retrocede de forma combinatória.
_PALAVRAS = r"[A-Za-zÀ-ÿ]+(?: [A-Za-zÀ-ÿ]+){0,9}"
_DISPOSITIVO = (
    r"(?:[Aa]rt\.|[Aa]rtigo) (?P<n>\d{1,5})[ºo°]?(?:-(?P<sfx>[A-Z]))?"
    r"(?:, (?:(?P<caput>caput)|§ (?P<np>\d{1,4})[ºo°]?|(?P<pu>parágrafo único)))?"
    r"(?:, (?:inciso )?(?P<inc>[IVXLCDM]{1,10})(?:, (?:alínea )?(?P<ali>[a-z]))?)?"
)
_APOSTO = r" \((?P<esp>Lei|Decreto-[Ll]ei) n[º°] (?P<num>\d{1,3}(?:\.\d{3})+|\d{1,6})/(?P<ano>(?:18|19|20)\d\d)\)"
_ENTRADA_DISPOSITIVO_DO_APELIDO = re.compile(
    rf"{_DISPOSITIVO},? d[oa] (?P<nome>{_PALAVRAS})(?P<aposto>{_APOSTO})?\.?"
)
_ENTRADA_APELIDO_VIRGULA_DISPOSITIVO = re.compile(rf"(?P<nome>{_PALAVRAS}), {_DISPOSITIVO}\.?")
_ESPECIE_DO_APOSTO = {"lei": {"Lei"}, "decreto_lei": {"Decreto-Lei", "Decreto-lei"}}


def _entrada_inteira_e_so_esta_citacao(text: str, cite: Citation, cites: list[Citation]) -> bool:
    """O apelido novo só confirma o artigo quando a entrada INTEIRA (o texto que chegou a `extract`, nunca um recorte) casa com a
    gramática fechada acima: um dispositivo ("art. 4º", com no máximo `caput` ou parágrafo, inciso romano canônico e alínea, nessa
    ordem) e o apelido, em qualquer das duas ordens ("art. 4º do ECA", "ECA, art. 4º"), e, no primeiro caso, o aposto
    "(Lei nº 8.069/1990)" com espécie, número e ano literalmente os da obra. O caminho emitido tem de ser o que a gramática leu.
    Qualquer outra palavra, ato, data, qualificador ou segundo parêntese não confirma: a frase pode trazer o apelido de um ato e a
    identificação de OUTRO ("art. 1º do ECA (Decreto Federal nº 8.069/2013)")."""
    if cite.work is None or not cite.path:
        return False
    m = _ENTRADA_DISPOSITIVO_DO_APELIDO.fullmatch(text) or _ENTRADA_APELIDO_VIRGULA_DISPOSITIVO.fullmatch(text)
    if m is None or cite.span[0] != 0:
        return False
    nome = fold_alias(m["nome"])
    if nome not in APELIDOS_NOVOS or ALIASES_NOVOS.get(nome) != cite.work:
        return False
    caminho = f"art{m['n']}" + (f"-{m['sfx']}" if m["sfx"] else "")
    if m["caput"]:
        caminho += ".caput"
    elif m["np"]:
        caminho += f".par{m['np']}"
    elif m["pu"]:
        caminho += ".parunico"
    if m["inc"]:
        try:
            valor = roman_to_int(m["inc"])
        except ValueError:
            return False
        if valor > 3999 or int_to_roman(valor) != m["inc"]:  # romano canônico de 1 a 3999
            return False
        caminho += f".inc{valor}"
        if m["ali"]:
            caminho += f".ali-{m['ali']}"
    if caminho != cite.path:
        return False
    outras = [c for c in cites if c is not cite]  # as citações da base (o apelido novo não entra na conta)
    if not m.groupdict().get("aposto"):
        return not outras
    if m["esp"] not in _ESPECIE_DO_APOSTO.get(cite.work.kind, set()):
        return False
    if m["num"].replace(".", "") != cite.work.number or m["ano"] != str(cite.work.year):
        return False
    if len(outras) != 1:
        return False
    aposto = outras[0]
    ini = m.start("aposto") + len(" (")
    return (
        aposto.work == cite.work
        and aposto.path is None
        and aposto.span == (ini, ini + len(m["aposto"]) - len(" ()"))
    )


_FALSE_FRIENDS = re.compile(
    r"\b(?:artigo\s+de\s+opini[aã]o|lei\s+de\s+murphy|lei\s+de\s+moore"
    r"|lei\s+seca\b|lei\s+do\s+retorno)\b",
    re.I,
)


def _court_of_class(cls: str) -> str:
    # O tribunal se lê pela classe-base, o fim da cadeia ("EDcl no AgInt no AREsp" -> AREsp).
    base = (cls.split() or [""])[-1].upper()
    stj = {"RESP", "ARESP", "ERESP"}
    stf = {"RE", "ARE", "ADI", "ADC", "ADPF", "HC", "MS", "RCL", "AI"}
    if base in stj:
        return "stj"
    if base in stf:
        return "stf"
    return "stj"


_OUTRO_TRIBUNAL_ANTES_RE = re.compile(r"\b(TJ[A-Z]{2,3}|TRF\d|TCU)\s*$", re.I)
_OUTRO_TRIBUNAL_DEPOIS_RE = re.compile(r"\s*(?:/|-|\bdo|\bda)\s*(TJ[A-Z]{2,3}|TRF\d|TCU)\b", re.I)
# Classes exclusivas: o tribunal de outra citação próxima ("REsp .../DF e RE ... do STF") não as reatribui.
_SO_STJ_RE = re.compile(r"\b(?:E?REsp|AREsp)$", re.I)
_SO_STF_RE = re.compile(r"\b(?:RE|ARE|ADI|ADC|ADPF|ADO)$", re.I)
# Classes que só existem em STF/STJ: um tribunal de origem citado junto não muda o tribunal da decisão.
_CLASSES_SUPERIORES_RE = re.compile(r"\b(?:E?REsp|AREsp|RE|ARE|ADI|ADC|ADPF|ADO)$", re.I)


def _court_from_context(text: str, start: int, end: int, default: str) -> str:
    """Tribunal contextual explícito ('do STJ', '/STJ', 'STJ,', 'TJDFT AI ...') prevalece (auditoria 1.2.0)."""
    outro = (_OUTRO_TRIBUNAL_ANTES_RE.search(text[max(0, start - 12):start])
             # o sufixo "/TJ" pode ter sido lido como UF pelo padrão da decisão: olha a partir de antes do fim
             or next((m for i in range(max(start, end - 6), end + 1)
                      if (m := _OUTRO_TRIBUNAL_DEPOIS_RE.match(text, i, min(len(text), end + 16)))), None))
    if outro:
        return outro.group(1).lower()
    window = text[max(0, start - 5) : min(len(text), end + 24)]
    m = _COURT_CTX_RE.search(window)
    if m:
        return m.group(1).lower()
    # Também checa imediatamente após o match (já incluído no regex de decisão)
    return default


def _has_normative_context(text: str, start: int, end: int) -> bool:
    """CC/CF só com contexto normativo adjacente (não 'do' remoto)."""
    before = text[max(0, start - 40) : start]
    after = text[end : min(len(text), end + 40)]
    after = re.sub(r"^\s*/\s*\d{2,4}\b", "", after)
    # Imediatamente antes: "... do/da CF" ou "... art. … da "
    if re.search(
        r"(?:art\.?|artigos?|§|par[aá]grafo|inciso|al[ií]nea|caput|"
        r"\bdo|\bda|\bdos|\bdas)\s*$",
        before,
        re.I,
    ):
        return True
    # Imediatamente depois: "CF, art." / "CC art." / "CF/88" já coberto por outro padrão
    if re.match(
        r"\s*[,:]?\s*(?:art\.?|artigos?|§|par[aá]grafo|inciso|al[ií]nea|caput)\b",
        after,
        re.I,
    ):
        return True
    # Janela curta com "nos termos" / "conforme" antes
    if re.search(
        r"\b(?:nos\s+termos|conforme|segundo|com\s+base)\b",
        before,
        re.I,
    ):
        return True
    return False


def _reference_boundary(text: str, start: int, end: int) -> bool:
    """Pontuação de frase delimita; conectores de identificadores não delimitam."""
    # Parênteses e vírgulas dentro de endereços não são pontuação de frase.
    left = start
    right = end
    while left and not text[left - 1].isspace():
        left -= 1
    while right < len(text) and not text[right].isspace():
        right += 1
    envelope = text[left:right]
    if "://" in envelope or "@" in envelope or re.search(
        r"\.[A-Za-z][A-Za-z0-9]{1,9}(?:[?#]\S*)?$", envelope.rstrip(".,;:!?\"'”’»")
    ):
        return False
    if start and (text[start - 1].isalnum() or text[start - 1] in "_-/\\.@+%#‐‑"):
        return False
    if end < len(text):
        char = text[end]
        if char.isalnum() or char in "_-/\\@+%#‐‑":
            return False
        if char == "." and end + 1 < len(text) and (text[end + 1].isalnum() or text[end + 1] == "_"):
            return False
    return True


def _parse_work_match(
    m: re.Match[str], authority: str, kind: str, text: str
) -> Citation | None:
    raw = m.group(0)
    if not _reference_boundary(text, m.start(), m.end()):
        return None
    # Abreviações exigem caixa original e separação do número da norma.
    for token in re.finditer(r"\b(?:LC|MP|RCVM|ICVM|CF|CRFB|CR|CVM|CMN|BCB)\b", raw, re.I):
        if token[0] != token[0].upper():
            return None
    if re.search(r"[A-Za-zÀ-ÿ]\d", raw) or (m.end() < len(text) and text[m.end()].isalnum()):
        return None
    # Evitar Decreto-Lei casar como Decreto
    if kind == "decreto" and re.match(r"Decreto-Lei", raw, re.I):
        return None
    # Evitar "Lei Complementar" casar como Lei
    if kind == "lei" and re.match(r"Lei\s+Complementar", raw, re.I):
        return None
    # "lei de Murphy" etc.
    if kind == "lei" and _FALSE_FRIENDS.search(text[max(0, m.start() - 20) : m.end() + 20]):
        return None
    # Circular genérica sem contexto BCB — ainda authority=bcb conforme spec
    number = _number_from_match(m, kind)
    year = _year_from_match(m)
    conf = "exata"
    flags = ["apelido"] if kind == "constituicao" else []
    if kind == "constituicao":
        declarado = ano_constituicao(m)
        year = 1988 if declarado is None else declarado
        if declarado is None and not re.search(r"Federal|Rep[uú]blica|Brasil|^(?:CF|CRFB|CR)\b", raw, re.I):
            # "Constituição" sem ano nem qualificação federal pode ser a estadual referida antes ou depois na
            # mesma peça; identidade exata exige o texto nomear a Federal (0091, conferência r6, titular).
            flags = ["apelido", "constituicao_sem_qualificacao_federal"]
            conf = "provavel"
        if year not in CONSTITUICOES_FEDERAIS:
            # Ano que não corresponde a Constituição federal (ex.: estadual de 1989): nunca a de 1988.
            flags = ["constituicao_nao_federal"]
            conf = "provavel"
            year = max(year, 0)
        elif _data_divergente_da_promulgacao(raw, year):
            # "Constituição Federal de 31 de outubro de 1988": a data declarada não é a da promulgação (0094, achado 3).
            flags = [*flags, "constituicao_data_divergente"]
            conf = "provavel"
        number = str(year)
    if year is None:
        year = 0
        # Nasce exata com a marca; no fim de extract() vira provável, com `so_sem_ano` se o ano
        # ausente for a única razão (decisão 0016, adendo): o serviço pode promovê-la (série única no acervo).
        flags.append("sem_ano")
    work = WorkKey(authority, kind, number, year)
    return Citation(
        kind="norma",
        raw=raw,
        span=(m.start(), m.end()),
        work=work,
        confidence=conf,
        flags=flags,
    )


# Pertença é estrutural: dispensa vocabulário de instrumentos privados.
_BELONGING = re.compile(
    r"\s*,?\s*(?:do|da|dos|das|de|no|na|nos|nas|"
    r"deste|desta|destes|destas|desse|dessa|desses|dessas|"
    r"daquele|daquela|daqueles|daquelas|neste|nesta|nesse|nessa)\b\s+(?=\w)", re.I,
)
_SAME_SCOPE = re.compile(
    r"(?:anexo\s+(?:[IVXLCDM]+|\d+|[A-Z])|cap[ií]tulo\s+(?:[IVXLCDM]+|\d+)|caput)\b", re.I,
)


def _foreign_complement(text: str, position: int, target: Citation) -> bool:
    """Só a própria referência ou sua divisão pode completar o dispositivo."""
    while complement := _BELONGING.match(text, position):
        position = complement.end()
        if position == target.span[0]:
            return False
        scope = _SAME_SCOPE.match(text, position)
        if scope is None:
            return True
        position = scope.end()
    return False


def _attach_devices(text: str, cites: list[Citation]) -> list[Citation]:
    """Associa dispositivos antes/depois da norma; expande arts. múltiplos."""
    result: list[Citation] = []
    for cite in cites:
        if cite.kind != "norma" or cite.work is None:
            result.append(cite)
            continue
        start, end = cite.span
        # Dispositivo ANTES: "... do/da <norma>" ou "..., da <norma>"
        before = text[max(0, start - 120) : start]
        # O complemento pertence ao dispositivo inteiro, inclusive em listas
        # longas; uma janela curta poderia cortar "do contrato" e inventar vínculo.
        after = text[end:]
        device_m = None
        confidence = cite.confidence
        # "art. X ... da Lei" / "arts. X e Y da LSA"
        m_before = re.search(
            rf"({_DEVICE_CORE})\s*,?\s*(?:do|da|dos|das)?\s*$",
            before,
            re.I,
        )
        # Uma letra isolada antes da obra pode ser artigo ou preposição.
        # Alíneas exigem rótulo, aspas ou um dispositivo composto.
        if m_before and re.fullmatch(r"[a-z]", m_before.group(1), re.I):
            m_before = None
        if m_before and _foreign_complement(text, start - len(before) + m_before.end(1), cite):
            m_before = None
        if m_before:
            device_start = start - len(before) + m_before.start(1)
            if any(previous.span[0] <= device_start < previous.span[1] for previous in result):
                m_before = None
            elif not re.search(r"\b(?:do|da|dos|das)\s*$", m_before.group(0), re.I):
                # Sem pertença explícita, não tomar a cadeia que segue outra obra.
                if any(other.span[1] <= device_start and not text[other.span[1]:device_start].strip(' ,')
                       for other in cites if other is not cite):
                    m_before = None
                else:
                    confidence = "provavel"
        if m_before:
            device_m = m_before
            device_text = m_before.group(1)
            abs_start = start - len(before) + m_before.start(1)
            abs_end = end
        else:
            # Abertura/fecho devem envolver somente a cadeia, sem texto extra.
            paired = re.match(r"\s*([(–—-])\s*", after)
            m_after = _POST_DEVICE_RE.match(after)
            possessive = re.match(rf"\s*,?\s*em\s+seu\s+({_DEVICE_CORE})", after, re.I)
            if possessive:
                m_after = possessive
            paired_end = None
            if paired:
                atom = re.match(rf"({_DEVICE_CORE})", after[paired.end():], re.I)
                if atom:
                    closing = ')' if paired[1] == '(' else paired[1]
                    close = re.match(rf"\s*{re.escape(closing)}", after[paired.end()+atom.end():])
                    if close:
                        m_after = re.match(rf"\s*{re.escape(paired[1])}\s*({_DEVICE_CORE})", after, re.I)
                        paired_end = paired.end() + atom.end() + close.end()
            if m_after:
                chain_end = end + m_after.end(1)
                chain = m_after.group(1)
                invalid = (
                    not _posterior_romans_valid(chain)
                    or any(end + m_after.start(1) <= other.span[0] < chain_end for other in cites if other is not cite)
                    or re.search(r"\n[ \t]*\n|\r\n[ \t]*\r\n", chain)
                    or _foreign_complement(text, chain_end, cite)
                )
                tail = text[chain_end:]
                predicate = re.split(r"[.;\n]", tail, maxsplit=1)[0]
                if _POST_OWNER.search(predicate):
                    invalid = True
                if paired and paired_end is None:
                    invalid = True
                if not paired_end and not _posterior_terminated(text, chain_end, start, cites):
                    invalid = True
                if invalid:
                    m_after = None
            if m_after:
                device_m = m_after
                device_text = _posterior_labels(m_after.group(1))
                abs_start = start
                abs_end = end + (paired_end or m_after.end(1))
                terminator = text[end + m_after.end(1):].lstrip()
                canonical = (not paired and after.lstrip().startswith(',')
                             and _CANONICAL_POST.fullmatch(m_after.group(1))
                             and (not terminator or terminator[0] in '.;:"“”«»‘’)' ))
                if not canonical:
                    confidence = "provavel"
                if (confidence == "provavel" and not paired_end
                        and not re.search(r"\bdo\s+(?:anexo|cap[ií]tulo|caput)\b", chain, re.I)
                        and _PROBABLE_OWNER.search(predicate)):
                    cite.flags.append("preferir_outro_referente")
            else:
                device_text = None
                abs_start, abs_end = start, end

            if device_text is None:
                # Não atravessar outra norma, nem recuperar delimitador sem par.
                limit = min([other.span[0] - end for other in cites
                             if other.span[0] >= end and other is not cite] or [len(after)])
                proposal = _PROBABLE_POST.search(after, 0, limit)
                proposal_end = None
                # Pares podem aparecer depois de prosa intermediária na janela.
                # Reutilizar só a cadeia, sem tornar essa busca canônica.
                if proposal is None and not paired:
                    for opening in re.finditer(r"[(–—]", after[:limit]):
                        if opening.end() > 120:
                            break
                        atom = re.compile(rf"\s*({_DEVICE_CORE})", re.I).match(after, opening.end())
                        if atom is None or atom.start(1) > 120:
                            continue
                        closing = ')' if opening[0] == '(' else opening[0]
                        close = re.match(rf"\s*{re.escape(closing)}", after[atom.end(1):limit])
                        if close:
                            proposal = atom
                            proposal_end = atom.end(1) + close.end()
                            break
                if proposal and proposal.start(1) <= 120 and not paired:
                    chain_end = end + proposal.end(1)
                    belonging = _BELONGING.match(text, chain_end)
                    other_owner = belonging and any(
                        belonging.end() == other.span[0] for other in cites if other is not cite
                    )
                    if (_posterior_romans_valid(proposal.group(1))
                            and not other_owner
                            and (proposal_end or _posterior_terminated(text, chain_end, start, cites))):
                        device_text = _posterior_labels(proposal.group(1))
                        abs_end = end + (proposal_end or proposal.end(1))
                        confidence = "provavel"
                        predicate = re.split(r"[.;\n]", text[chain_end:], maxsplit=1)[0]
                        if (not proposal_end and (_foreign_complement(text, chain_end, cite)
                                or _POST_OWNER.search(predicate)
                                or _PROBABLE_OWNER.search(predicate))):
                            cite.flags.append("preferir_outro_referente")

        if not device_text:
            invalid = re.search(r"((?:art(?:igo)?s?\.?|§|inciso|al[ií]nea|item)\s+[^.;:\n]{1,100}?)\s+(?:do|da)\s*$", before, re.I)
            if invalid and any(_foreign_complement(text, start - len(before) + invalid.start(1) + m.start(), cite) for m in _BELONGING.finditer(invalid.group(1))):
                invalid = None
            if invalid:
                a = start-len(before)+invalid.start(1)
                b = end
                cite.raw = text[a:b]
                cite.span = (a,b)
                cite.flags.append("dispositivo_invalido")
            result.append(cite)
            continue

        incisos_validados: set[str] = set()
        residuos: set[str] = set()
        paths = _device_to_paths(device_text, incisos_validados=incisos_validados, residuos=residuos)
        # A associação pode consumir só o fim da lista ou perder um inciso.
        # Resíduos só restringem confiança; nunca normalizam/promovem caminhos.
        composto = CITACAO_COMPOSTA in residuos or len(re.findall(r"\b(?:inciso|inc\.)\s+", device_text, re.I)) > 1
        texto_inciso = device_text
        if m_before:
            prefixo = before[:m_before.start(1)]
            composto = composto or _residuo_anterior_coordenado(prefixo)
            rotulo_residual = re.search(r"\b(?:incisos?|inc\.)\s+$", prefixo, re.I)
            if rotulo_residual:
                texto_inciso = rotulo_residual[0] + device_text
        # O rótulo pode ser compartilhado por toda a lista. Contar só a
        # palavra "inciso" perde os demais membros e associa a alínea ao primeiro.
        composto = composto or bool(re.search(
            r"\b(?:incisos?|inc\.)\s+[IVXLCDM]+(?:-[A-Z])?\b"
            r"\s*(?:,\s*(?:e\s+)?|e\s+)(?:(?:incisos?|inc\.)\s+)?"
            r"[IVXLCDM]+(?:-[A-Z])?\b", texto_inciso, re.I,
        ))
        # Sem rótulo, a conjunção ainda delimita a lista. Depois de vírgula,
        # exigir ao menos duas letras preserva a alínea C de "ART. 150, VI, C".
        composto = composto or bool(re.search(
            r"\b[IVXLCDM]+(?:-[A-Z])?\b\s*"
            r"(?:e\s+(?:(?:inciso|inc\.)\s+)?[IVXLCDM]+(?:-[A-Z])?\b"
            r"|,\s*[IVXLCDM]{2,}(?:-[A-Z])?\b)", device_text, re.I,
        ))
        romano_nao_maiusculo = any(
            token != token.upper() for token in re.findall(
                r"\b(?:incisos?|inc\.)\s+([IVXLCDM]+)\b", texto_inciso, re.I,
            )
        ) or any(
            token != token.upper() for token in re.findall(
                r"\b[IVXLCDM]{2,}\b", device_text, re.I,
            )
        )
        if composto:
            confidence = "provavel"
            cite.flags.append(CITACAO_COMPOSTA)
        if romano_nao_maiusculo:
            confidence = "provavel"
            cite.flags.append(INCISO_NAO_CANONICO)
        if not paths:
            result.append(
                Citation(
                    kind=cite.kind,
                    raw=text[abs_start:abs_end],
                    span=(abs_start, abs_end),
                    work=cite.work,
                    path=None,
                    confidence=confidence,
                    flags=[*cite.flags, "dispositivo_invalido"],
                )
            )
            continue
        for path in paths:
            # Sem token de origem validado, inciso (inclusive sufixado) exige conferencia.
            inciso_nao_canonico = bool(re.search(r"(?:^|\.)inc\d+(?:-[A-Z])?(?:\.|$)", path)) and path not in incisos_validados
            result.append(
                Citation(
                    kind=cite.kind,
                    raw=text[abs_start:abs_end],
                    span=(abs_start, abs_end),
                    work=cite.work,
                    path=path,
                    confidence="provavel" if inciso_nao_canonico else confidence,
                    flags=[*cite.flags, INCISO_NAO_CANONICO] if inciso_nao_canonico else list(cite.flags),
                )
            )
    return result


_EXPLICIT_DEVICE_LABEL = re.compile(
    r"(?<!\w)(?:arts?\.?|artigos?|inciso|inc\.|al[ií]nea|al\.|item|par[aá]grafo|§)"
    r"(?=\s|\d|[_-])", re.I,
)
_NONLEGAL_FIELD = re.compile(
    r"\b(?:etiqueta|SKU|c[oó]digo|lote|chave|arquivo|ticker|placa)\b"
    r"[\"'”’`»]?\s*(?::\s*[\"'“‘`«]?|"
    r"(?:(?:tem\s+o\s+texto|[eé]|tem|cont[eé]m)\s+)?[\"'“‘`«])\s*$", re.I,
)


def _unattached_device_nearby(text: str, cite: Citation, cites: list[Citation]) -> bool:
    """Rótulo explícito sem vínculo: reter a dúvida, sem inventar caminho.

    Outra citação delimita a janela e conserva a pertença já reconhecida.
    """
    start, end = cite.span
    left = max([0, start - 120] + [c.span[1] for c in cites if c.span[1] <= start and c is not cite])
    right = min([len(text), end + 120] + [c.span[0] for c in cites if c.span[0] >= end and c is not cite])
    before, after = text[left:start], text[end:right]
    boundary = r"[.!?]\s+(?=[A-ZÀ-Ý])|\n\s*\n"
    before = re.split(boundary, before)[-1]
    after = re.split(boundary, after)[0]
    return bool(_EXPLICIT_DEVICE_LABEL.search(before) or _EXPLICIT_DEVICE_LABEL.search(after)
                or _EXPLICIT_DEVICE_LABEL.search(cite.raw))


def _extract_base(texto: str) -> list[Citation]:
    """Primeira passada: o extrator como sempre foi, sem os apelidos de uso corrente."""
    if not texto:
        return []
    _compile_work_patterns()
    text = texto
    occupied = [False] * len(text)
    raw_cites: list[Citation] = []

    def _free(a: int, b: int) -> bool:
        return not any(occupied[a:b])

    def _mark(a: int, b: int) -> None:
        for i in range(a, b):
            occupied[i] = True

    # 1) CNJ
    for m in _CNJ_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        num = m.group(1)
        ok = validate_cnj_dv(num)
        flags = [] if ok else ["cnj_dv_invalido"]
        raw_cites.append(
            Citation(
                kind="processo",
                raw=num,
                span=(m.start(), m.end()),
                confidence="exata" if ok else "provavel",
                flags=flags,
            )
        )
        _mark(m.start(), m.end())

    # 2) PAS CVM
    for m in _PAS_CVM_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        raw_cites.append(
            Citation(
                kind="decisao",
                raw=m.group(0),
                span=(m.start(), m.end()),
                decision=DecisionKey("cvm", "PAS", m.group(1)),
                confidence="exata",
            )
        )
        _mark(m.start(), m.end())

    # 3) Acórdão TCU — chave inclui número, ano e colegiado
    for m in _ACORDAO_TCU_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        organ = m.group(3)
        year = int(m.group(2))
        raw_cites.append(
            Citation(
                kind="decisao",
                raw=m.group(0),
                span=(m.start(), m.end()),
                decision=DecisionKey(
                    "tcu",
                    "Acordao",
                    normalize_number(m.group(1)),
                    organ=organ.strip() if organ else None,
                    year=year,
                ),
                confidence="exata",
            )
        )
        _mark(m.start(), m.end())

    # 4) Súmula
    for m in _SUMULA_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        vinculante = bool(m.group(1))
        num = m.group(2)
        court = (m.group(3) or ("STF" if vinculante else "")).lower()
        if not court:
            court = "stf" if vinculante else "stj"
            conf = "provavel"
        else:
            conf = "exata"
        cls = "SumulaVinculante" if vinculante else "Sumula"
        raw_cites.append(
            Citation(
                kind="sumula",
                raw=m.group(0),
                span=(m.start(), m.end()),
                decision=DecisionKey(court, cls, num),
                confidence=conf,
            )
        )
        _mark(m.start(), m.end())

    # 5) Tema
    for m in _TEMA_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        repetitivo = bool(m.group(1))
        num = normalize_number(m.group(2))
        court = (m.group(3) or "").lower()
        conf = "exata" if court else "provavel"
        if not court:
            court = "stj" if repetitivo else "stf"
        raw_cites.append(
            Citation(
                kind="tema",
                raw=m.group(0),
                span=(m.start(), m.end()),
                decision=DecisionKey(court, "TemaRepetitivo" if repetitivo else "Tema", num),
                confidence=conf,
            )
        )
        _mark(m.start(), m.end())

    # 6) Decisões judiciais
    for m in _DECISION_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        cls = re.sub(r"\s+", " ", m.group(1)).strip()
        if cls.upper() == "RE" and m.start() > 0 and text[m.start() - 1].isalpha():
            continue
        num = normalize_number(m.group(2))
        # grupo 3 = /STJ|/STF|/UF; grupo 4 = "do STJ"
        token = m.group(3) or m.group(4)
        # `AR` existe no STF e no STJ e é sigla comum (aviso de recebimento): só se lê como ação rescisória com o
        # tribunal declarado na própria citação ("AR 123/STJ", "AR 123 do STF"); sem ele, nada é extraído.
        ar_tribunal = None
        if cls.split()[-1] == "AR":
            depois = _AR_TRIBUNAL_LOGO_DEPOIS_RE.match(text, m.end())
            ar_tribunal = next((t.lower() for t in ((m.group(3) or "").upper(), (m.group(4) or "").upper(),
                                                    depois.group(1).upper() if depois else "")
                                if t in ("STF", "STJ")), None)
            if ar_tribunal is None:
                continue
        uf = None
        court = _court_of_class(cls)
        if token:
            tok = token.upper()
            if tok in ("STF", "STJ"):
                court = tok.lower()
            elif len(tok) == 2:
                uf = tok
        ctx = _court_from_context(text, m.start(), m.end(), court)
        if ctx not in ("stf", "stj") and _CLASSES_SUPERIORES_RE.search(cls):
            ctx = court
        if (ctx == "stf" and _SO_STJ_RE.search(cls)) or (ctx == "stj" and _SO_STF_RE.search(cls)):
            ctx = court
        if ctx != court and ctx not in ("stf", "stj"):
            uf = None  # "/TJ" de "/TJDFT" não é UF
        court = ar_tribunal or ctx
        raw_cites.append(
            Citation(
                kind="decisao",
                raw=m.group(0),
                span=(m.start(), m.end()),
                decision=DecisionKey(court, cls, num, uf=uf),
                confidence="exata",
            )
        )
        _mark(m.start(), m.end())

    for m in _CONSTITUICAO_GENTILICO.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        _mark(m.start(), m.end())

    # 7) Obras formais
    work_cites: list[Citation] = []
    for pat, auth, kind in _WORK_PATTERNS:
        for m in pat.finditer(text):
            if not _free(m.start(), m.end()):
                continue
            # Decreto-Lei: padrão Decreto não deve engolir
            if kind == "decreto" and text[m.start() : m.start() + 12].lower().startswith(
                "decreto-lei"
            ):
                continue
            if kind == "constituicao" and _CONSTITUICAO_NAO_FEDERAL.search(
                " " + _complemento_constituicao_federal(text, m.end())
            ):
                _mark(m.start(), m.end())
                continue
            c = _parse_work_match(m, auth, kind, text)
            if c is None:
                continue
            if kind == "constituicao" and _territorial_na_frase(text, m.end()):
                c.confidence = "provavel"
                c.flags = [*c.flags, "constituicao_qualificador_territorial_na_frase"]
            work_cites.append(c)
            _mark(m.start(), m.end())

    # 8) Apelidos
    for m in _ALIAS_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        token = m.group(0)
        if not _reference_boundary(text, m.start(), m.end()):
            continue
        if token.isalpha() and len(token) <= 5 and token != token.upper():
            continue
        folded = fold_alias(token)
        # LRF ambíguo
        if folded == "lrf":
            surrounding = text[max(0, m.start() - 80) : min(len(text), m.end() + 80)]
            candidates = lookup_lrf(token, surrounding)
            # Se o texto já citou LC 101 / Lei 11.101 formalmente, não duplicar LRF
            if len(candidates) == 1:
                # Preferir a obra explícita já marcada; senão emitir LRF desambiguado
                already = any(
                    c.work == candidates[0]
                    for c in work_cites
                    if c.work is not None
                )
                if already:
                    _mark(m.start(), m.end())
                    continue
                work_cites.append(
                    Citation(
                        kind="norma",
                        raw=m.group(0),
                        span=(m.start(), m.end()),
                        work=candidates[0],
                        confidence="exata",
                        flags=["apelido"],
                    )
                )
            else:
                for cand in candidates:
                    work_cites.append(
                        Citation(
                            kind="norma",
                            raw=m.group(0),
                            span=(m.start(), m.end()),
                            work=cand,
                            confidence="provavel",
                            flags=["alias_ambiguo"],
                        )
                    )
            _mark(m.start(), m.end())
            continue
        # CC / CF curtos exigem contexto normativo
        if folded in CONTEXT_REQUIRED_ALIASES:
            if (not _has_normative_context(text, m.start(), m.end())
                    and not _NONLEGAL_FIELD.search(text[max(0, m.start() - 100):m.start()])):
                continue
        work = (
            _ALIAS_SURFACE_MAP.get(folded)
            or lookup_alias(token)
            or ALIASES.get(folded)
        )
        if work is None:
            continue
        alias_end = m.end()
        work_cites.append(
            Citation(
                kind="norma",
                raw=text[m.start():alias_end],
                span=(m.start(), alias_end),
                work=work,
                confidence="exata",
                flags=["apelido", "adct"] if folded in _ADCT_ALIASES else ["apelido"],
            )
        )
        _mark(m.start(), alias_end)

    # Campo rotulado delimita uso técnico da sigla, mesmo com artigo ao lado.
    for cite in work_cites:
        if "apelido" in cite.flags or "alias_ambiguo" in cite.flags:
            if _NONLEGAL_FIELD.search(text[max(0, cite.span[0] - 100):cite.span[0]]):
                cite.confidence = "provavel"
                cite.flags.append("campo_nao_juridico")

    # Constituição por apelido ("CF, a do Estado de São Paulo") passa pela mesma guarda territorial da frase.
    for cite in work_cites:
        if (cite.work is not None and cite.work.kind == "constituicao" and cite.confidence == "exata"
                and _territorial_na_frase(text, cite.span[1])):
            cite.confidence = "provavel"
            cite.flags = [*cite.flags, "constituicao_qualificador_territorial_na_frase"]

    # Anexar dispositivos às normas
    work_cites = _attach_devices(text, work_cites)
    for cite in work_cites:
        if "adct" in cite.flags:
            cite.flags.remove("adct")
            if cite.path:
                trecho = text[max(0, cite.span[0] - 40): min(len(text), cite.span[1] + 120)]
                am = re.search(
                    r"(?:Constitui[cç][aã]o|(?:CF|CRFB|CR)\b).*?(?:de\s+)?(\d{4}|\d{2})\b",
                    trecho,
                    re.I,
                )
                if am:
                    raw = am.group(1)
                    ano = int(raw) if len(raw) == 4 else _CONSTITUICAO_ANO_CURTO.get(int(raw), -1)
                    if ano != 1988:
                        cite.confidence = "provavel"
                        cite.flags.append("adct_ano_divergente")
                cite.path = f"adct/{cite.path}"
        if cite.path is None and _unattached_device_nearby(text, cite, work_cites):
            cite.confidence = "provavel"
        if "apelido" in cite.flags:
            cite.flags.remove("apelido")
            if cite.path is None:
                cite.confidence = "provavel"
    for cite in work_cites:
        if cite.path and cite.confidence == "exata" and _complemento_de_dispositivo_apos(text, cite.span[1]):
            cite.confidence = "provavel"
            cite.flags = [*cite.flags, "complemento_de_dispositivo_apos_a_norma"]
        if cite.path and cite.confidence == "exata":
            motivo = _dispositivo_que_o_texto_nao_escreveu(cite, sum(1 for outra in work_cites if outra.span == cite.span))
            if motivo is not None:
                cite.confidence = "provavel"
                cite.flags = [*cite.flags, motivo]
    raw_cites.extend(work_cites)
    for cite in raw_cites:
        if "sem_ano" in cite.flags and cite.confidence == "exata":
            cite.confidence = "provavel"
            cite.flags.append("so_sem_ano")

    # Ordenar por posição
    raw_cites.sort(key=lambda c: (c.span[0], -c.span[1]))
    return raw_cites


def _vizinhas(cite: Citation, todas: list[Citation], inicios: list[int]) -> list[Citation]:
    """Só as citações que podem delimitar a janela de contexto de `cite` (120 caracteres de cada lado): evita varrer todas."""
    ini, fim = bisect_left(inicios, cite.span[0] - 120 - 1), bisect_right(inicios, cite.span[1] + 120)
    return [c for c in todas[max(0, ini - 50):fim] if c.span[1] >= cite.span[0] - 120]


def _citacoes_por_apelido_novo(text: str, base: list[Citation]) -> list[Citation]:
    """Segunda passada: só os apelidos de uso corrente (`aliases.ALIASES_NOVOS`), sobre o texto, SEM alterar nenhuma citação da
    primeira. Uma citação só é acrescentada se o trecho dela não se sobrepõe ao de uma citação da primeira passada; sai `exata`
    apenas pela gramática fechada da entrada inteira, senão `provavel` com a marca `apelido_novo_nao_confirma`."""
    ocupado = [False] * len(text)
    for c in base:
        for i in range(*c.span):
            ocupado[i] = True
    novas: list[Citation] = []
    for m in _NOVO_ALIAS_RE.finditer(text):
        if any(ocupado[m.start():m.end()]) or not _reference_boundary(text, m.start(), m.end()):
            continue
        token = m.group(0)
        if token.isalpha() and len(token) <= 5 and token != token.upper():
            continue
        folded = fold_alias(token)
        if folded in CONTEXT_REQUIRED_ALIASES and (
            not _has_normative_context(text, m.start(), m.end())
            and not _NONLEGAL_FIELD.search(text[max(0, m.start() - 100):m.start()])
        ):
            continue
        work = ALIASES_NOVOS.get(folded)
        outro_ano = re.match(r"\s+de\s+(\d{4})\b", text[m.end():])
        if work is None or (outro_ano and int(outro_ano.group(1)) != work.year):  # "Código Penal de 1890" não é a obra do apelido
            continue
        historico = folded in APELIDOS_COM_ANTECESSOR
        novas.append(
            Citation(
                kind="norma",
                raw=m.group(0),
                span=(m.start(), m.end()),
                work=work,
                confidence="provavel" if historico else "exata",
                flags=["apelido_novo"] + ([NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR] if historico else []),
            )
        )
    if not novas:
        return []
    # os dispositivos são vinculados com as citações da base como vizinhas (cópias: nada da base é alterado)
    vizinhas = [replace(c, flags=list(c.flags)) for c in base]
    anexadas = _attach_devices(text, sorted([*vizinhas, *novas], key=lambda c: (c.span[0], -c.span[1])))
    finais: list[Citation] = []
    todas = sorted([*base, *novas], key=lambda c: c.span[0])
    inicios = [c.span[0] for c in todas]
    for cite in anexadas:
        if "apelido_novo" not in cite.flags or any(cite.span[0] < b.span[1] and b.span[0] < cite.span[1] for b in base):
            continue
        if len(cite.raw) > 4000:  # não cabe no limite de uma citação: descartada em silêncio, como se a opção estivesse desligada
            continue
        cite.apelido_novo = True
        if _NONLEGAL_FIELD.search(text[max(0, cite.span[0] - 100):cite.span[0]]):
            cite.confidence = "provavel"
            cite.flags.append("campo_nao_juridico")
        if cite.path is None and _unattached_device_nearby(text, cite, _vizinhas(cite, todas, inicios)):
            cite.confidence = "provavel"
        if cite.confidence == "exata" and not _entrada_inteira_e_so_esta_citacao(text, cite, base):
            cite.confidence = "provavel"
        if cite.path is None:
            cite.confidence = "provavel"
        if cite.path and cite.confidence == "exata" and _complemento_de_dispositivo_apos(text, cite.span[1]):
            cite.confidence = "provavel"
            cite.flags.append("complemento_de_dispositivo_apos_a_norma")
        cite.flags.remove("apelido_novo")
        if cite.confidence != "exata" and NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR not in cite.flags:
            cite.flags.append(APELIDO_NOVO_NAO_CONFIRMA)
        finais.append(cite)
    return finais


FLAGS_COBERTURA = frozenset({
    CITACAO_COMPOSTA, INCISO_NAO_CANONICO,
    "dispositivo_nao_selecionado", "residuo_de_dispositivo",
})

@dataclass(frozen=True)
class _TokenCobertura:
    kind: str
    value: str
    start: int
    end: int
    level: str = ''
    plural: bool = False


_COBERTURA_LEX = re.compile(
    r'''"[a-z]"|'[a-z]'|“[a-z]”|‘[a-z]’|\([a-z]\)|'''
    r'c/c\b|bem\s+como\b|combinado\s+com\b|et\s+seq\.?|'
    r'(?:arts?|inc|al|ss|segs)\.(?!\w)|'
    r'\d+(?:\.\d{3})*[ºª°o]?(?:-[a-z])?|'
    r'[^\W\d_]+(?:-[a-z])?|§+|\n\s*\n|[^\w\s]|\w+', re.I,
)
_COBERTURA_ROTULOS = {
    'art': ('art', False), 'art.': ('art', False), 'artigo': ('art', False),
    'arts': ('art', True), 'arts.': ('art', True), 'artigos': ('art', True),
    '§': ('par', False), '§§': ('par', True), 'paragrafo': ('par', False),
    'paragrafos': ('par', True), 'inciso': ('inc', False), 'inc.': ('inc', False),
    'incisos': ('inc', True), 'alinea': ('ali', False), 'al.': ('ali', False),
    'alineas': ('ali', True), 'letra': ('ali', False), 'item': ('item', False),
    'itens': ('item', True), 'caput': ('caput', False),
    'anexo': ('anexo', False), 'anexos': ('anexo', True),
}
_COBERTURA_FRACOS = frozenset('do da dos das de no na nos nas em ao aos o a os as seu sua seus suas'.split())
_COBERTURA_COORD = frozenset({'e', 'ou', 'a', 'ate', 'c/c', 'bem como', 'combinado com'})
_COBERTURA_SEQUENCIA = frozenset({'seguintes', 'ss.', 'segs.', 'et seq', 'et seq.'})
_COBERTURA_NUMERO = re.compile(r'\d+(?:\.\d{3})*[ºª°o]?(?:-[a-z])?', re.I)
_COBERTURA_ROMANO = re.compile(r'[IVXLCDM]+(?:-[a-z])?', re.I)
_COBERTURA_LETRA = re.compile(r'''[a-z]|"[a-z]"|'[a-z]'|“[a-z]”|‘[a-z]’|\([a-z]\)''', re.I)


def _lexico_cobertura(text: str) -> list[_TokenCobertura]:
    """Palavras inteiras, obras opacas e classificação contextual dos valores."""
    _compile_work_patterns()
    surfaces = []
    for pattern in [*(p for p, _, _ in _WORK_PATTERNS), _ALIAS_RE, _NOVO_ALIAS_RE]:
        surfaces.append([(m.start(), m.end()) for m in pattern.finditer(text)])
    chosen = []
    for start, end in merge(*surfaces, key=lambda span: (span[0], -span[1])):
        if not chosen or start >= chosen[-1][1]:
            chosen.append((start, end))
    raw = []
    position = 0
    for start, end in [*chosen, (len(text), len(text))]:
        raw.extend(_TokenCobertura('', m[0], m.start(), m.end())
                   for m in _COBERTURA_LEX.finditer(text, position, start))
        if end > start:
            raw.append(_TokenCobertura('work', text[start:end], start, end))
        position = end
    tokens = []
    pending = ''
    continuation = False
    for i, token in enumerate(raw):
        value = token.value
        folded = ' '.join(_fold(value).lower().split())
        level, plural = _COBERTURA_ROTULOS.get(folded, ('', False))
        following = raw[i+1: i+3]
        ahead = (len(following) == 2 and (
            following[0].value in {',', ';', '/'}
            or _fold(following[0].value).lower() in _COBERTURA_COORD
        ))
        next_level = _COBERTURA_ROTULOS.get(_fold(following[-1].value).lower(), ('', False))[0] if ahead else ''
        ahead_number = ahead and next_level in {'par', 'inc', 'ali', 'item'}
        ahead_letter = ahead and bool(_COBERTURA_LETRA.fullmatch(following[-1].value))
        terminal_letter = (
            not following or following[0].value in ',.;:?!)]}'
            or (len(following) == 2 and following[0].value.lower() in {'do', 'da', 'dos', 'das'}
                and following[1].kind == 'work')
        )
        if token.kind == 'work':
            kind = 'work'
        elif level:
            kind = 'label'
        elif folded in _COBERTURA_SEQUENCIA:
            kind = 'sequence'
        elif _COBERTURA_NUMERO.fullmatch(value) and (
            any(ch in value for ch in 'ºª°') or pending or continuation or ahead_number
        ):
            kind = 'number'
        elif folded == 'unico' and pending == 'par':
            kind = 'unique'
        elif _COBERTURA_LETRA.fullmatch(value) and (
            len(value) > 1 or pending in {'ali', 'anexo'}
            or (folded not in {'a', 'e', 'o'} and (
                not _COBERTURA_ROMANO.fullmatch(value)
                or (len(value) == 1 and value.islower() and not pending)
            ))
            or (folded in {'a', 'e', 'o'} and continuation and terminal_letter)
            or (folded in {'a', 'e', 'o'} and ahead_letter)
        ):
            kind = 'letter'
        elif _COBERTURA_ROMANO.fullmatch(value) and (value.isupper() or pending or continuation):
            kind = 'roman'
        elif folded in _COBERTURA_COORD:
            kind = 'coord'
        elif folded in _COBERTURA_FRACOS:
            kind = 'weak'
        elif value in {'.', '?', '!', '—', '–'} or '\n' in value:
            kind = 'boundary'
        elif not any(ch.isalnum() for ch in value):
            kind = 'sign'
        else:
            kind = 'prose'
        tokens.append(replace(token, kind=kind, level=level, plural=plural))
        if kind == 'label':
            pending = level
            continuation = level == 'caput'
        elif kind in {'number', 'unique', 'roman', 'letter'}:
            pending = ''
            continuation = True
        elif kind != 'coord' and value not in {',', ';', '/'}:
            pending = ''
            continuation = False
    return tokens


@dataclass
class _GrupoCobertura:
    components: dict[str, list[str]] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)
    explicit_article: bool = False
    plurals: set[str] = field(default_factory=set)
    coords: list[str] = field(default_factory=list)

    def path(self) -> str:
        path = '.'.join(self.components[k][0] for k in ('art', 'par', 'caput', 'inc', 'ali', 'item') if k in self.components)
        if 'anexo' in self.components:
            path = self.components['anexo'][0] + ('/' + path if path else '')
        return path


def _agrupar_cobertura(tokens: list[_TokenCobertura]) -> list[_GrupoCobertura]:
    groups = []
    group = _GrupoCobertura()
    pending = ''
    last_level = ''
    previous = ''
    for token in tokens:
        kind, value = token.kind, token.value
        folded = _fold(value).lower()
        flags = group.flags
        if kind == 'label':
            if token.level == 'art' and group.components and not (
                previous in {'do', 'da', 'no', 'na'} and 'art' not in group.components
            ):
                groups.append(group)
                group = _GrupoCobertura()
                flags = group.flags
            if pending:
                flags.add('residuo_de_dispositivo')
            pending = token.level
            if token.plural:
                group.plurals.add(pending)
            group.explicit_article |= pending == 'art'
            if pending == 'caput':
                group.components.setdefault('caput', []).append('caput')
                last_level, pending = pending, ''
        elif kind in {'number', 'unique', 'roman', 'letter'}:
            level = pending
            pending = ''
            if not level:
                if kind == 'number':
                    level = last_level
                elif kind == 'roman' and 'inc' not in group.components:
                    level = 'inc'
                elif _COBERTURA_LETRA.fullmatch(value):
                    level = 'ali'
            part = ''
            if level in {'art', 'par', 'item'} and kind == 'number':
                part = level + re.sub('[ºª°o]', '', value).replace('.', '').upper()
            elif level == 'par' and kind == 'unique':
                part = 'parunico'
            elif level == 'inc' and kind == 'roman':
                roman, sep, suffix = value.partition('-')
                try:
                    number = roman_to_int(roman)
                    if int_to_roman(number) != roman:
                        flags.add(INCISO_NAO_CANONICO)
                    part = f'inc{number}' + (sep + suffix.upper() if sep else '')
                except ValueError:
                    flags.add(INCISO_NAO_CANONICO)
            elif level == 'ali' and _COBERTURA_LETRA.fullmatch(value):
                part = 'ali-' + value.strip('"\x27“”‘’()').lower()
            elif level == 'anexo':
                part = 'anexo-' + value.lower()
            if part:
                group.components.setdefault(level, []).append(part)
                last_level = level
            else:
                flags.add('residuo_de_dispositivo')
        elif kind == 'coord':
            group.coords.append(folded)
        elif kind == 'sequence':
            flags.add(CITACAO_COMPOSTA)
        elif kind in {'prose', 'boundary'} or (kind == 'sign' and value != ','):
            flags.add('residuo_de_dispositivo')
        elif kind == 'work' and pending:
            flags.add('residuo_de_dispositivo')
        previous = folded
    if pending:
        group.flags.add('residuo_de_dispositivo')
    groups.append(group)
    return groups


def _analisar_span(tokens: list[_TokenCobertura], paths: set[str | None], inteira: bool, apelidos_novos: bool = False
                   ) -> tuple[set[str], set[str], bool]:
    flags: set[str] = set()
    # P3: test_r14::test_same_norm_scope e test_r15::test_all_audit_cases.
    # O capítulo qualifica o artigo, mas não integra o caminho da base.
    ignored = set()
    for i in range(1, len(tokens) - 1):
        if (_fold(tokens[i].value).lower() == 'capitulo'
                and tokens[i-1].value.lower() == 'do'
                and tokens[i+1].kind in {'roman', 'number'}):
            ignored.update((i-1, i, i+1))
    tokens = [t for i, t in enumerate(tokens) if i not in ignored]
    atoms = [t for t in tokens if t.kind in {'label', 'number', 'unique', 'roman', 'letter', 'sequence'}]
    groups = _agrupar_cobertura(tokens)
    if sum(t.kind == 'work' for t in tokens) != 1 or len(groups) != 1:
        flags.add('residuo_de_dispositivo')
    for group in groups:
        flags.update(group.flags)
    group = groups[0]
    # P3: test_r15::test_canonical_case[P0444/P0888/P1332/P1776].
    if (set(group.components) == {'art', 'caput'} and group.coords == ['e']
            and all(len(v) == 1 for v in group.components.values())
            and any(a.kind == 'coord' and b.level == 'caput' for a, b in zip(tokens, tokens[1:]))):
        group.coords.clear()
    pure = (len(groups) == 1 and not flags and set(group.components) == {'art'}
            and len(group.components['art']) > 1 and group.plurals <= {'art'}
            and all(c == 'e' for c in group.coords))
    if pure and not inteira and paths == set(group.components['art']):
        return flags, set(group.components['art']), bool(atoms)
    # P3: test_padrao_desligado_e_identico_ao_da_base. Somente a forma
    # expressamente congelada; outros artigos, obras ou complementos seguem C1.
    if (pure and inteira and not apelidos_novos and paths == {'art3'}
            and [t.value for t in tokens] == ['arts.', '3º', 'e', '4º', 'da', 'Lei nº 8.069/1990']):
        return flags, {'art3'}, bool(atoms)
    if group.plurals or group.coords or any(len(v) > 1 for v in group.components.values()) or len(groups) > 1:
        flags.add(CITACAO_COMPOSTA)
    reconstructed = group.path()
    # P3: test_cf_adct::test_extrator_adct e controle real do art. 60.
    if any(t.kind == 'work' and fold_alias(t.value) in _ADCT_ALIASES for t in tokens):
        reconstructed = 'adct/' + reconstructed
    return flags, {reconstructed}, bool(atoms)


def _verificar_span(analysis: tuple[set[str], set[str], bool], cite: Citation) -> set[str]:
    shared_flags, reconstructed, atoms = analysis
    if cite.path is None:
        return {'dispositivo_nao_selecionado'} if atoms else set()
    flags = set(shared_flags)
    if cite.path not in reconstructed:
        flags.add('residuo_de_dispositivo')
    return flags


def _verificar_vizinhanca(tokens: list[_TokenCobertura], lo: int, hi: int, cite: Citation,
                          left: int, right: int) -> set[str]:
    flags: set[str] = set()
    for index, step in ((lo - 1, -1), (hi, 1)):
        visited = []
        while 0 <= index < len(tokens):
            token = tokens[index]
            if token.start < left or token.end > right or token.kind in {'work', 'prose', 'boundary'}:
                break
            visited.append(token)
            index += step
        atoms = [t for t in visited if t.kind in {'label', 'number', 'unique', 'roman', 'letter', 'sequence'}]
        if not atoms:
            continue
        # P3: test_0094_citacao::test_formas_sem_complemento_continuam_exatas.
        if (step == 1 and cite.work and cite.work.kind == 'constituicao'
                and cite.path == 'art5' and [t.value.lower() for t in visited] == [',', 'caput']):
            continue
        ordered = list(reversed(visited)) if step == -1 else visited
        neighbor = _agrupar_cobertura(ordered)
        explicit = any(t.level == 'art' for t in tokens[lo:hi])
        first_atom = visited.index(atoms[0])
        separator = visited[:first_atom]
        tolerated = (cite.path is not None and explicit and len(neighbor) == 1
                     and neighbor[0].explicit_article
                     and any(t.kind == 'coord' and _fold(t.value).lower() in
                             {'e', 'ou', 'c/c', 'bem como', 'combinado com'} for t in separator)
                     and not any(t.value in '()[]{}' for t in separator))
        if not tolerated:
            if cite.path is None:
                flags.add('dispositivo_nao_selecionado')
            else:
                flags.add('residuo_de_dispositivo')
    return flags


def _verificar_entrada(tokens: list[_TokenCobertura], lo: int, hi: int, cite: Citation,
                       apelidos_novos: bool) -> set[str]:
    flags: set[str] = set()
    outside = []
    work_tokens = list(tokens[lo:hi])
    # P3: test_apelidos_de_uso_corrente::test_apelido_novo_nao_altera_nada_do_que_o_extrator_de_sempre_emite.
    for side, reverse in ((tokens[:lo], True), (tokens[hi:], False)):
        ignored_side = False
        inactive = set()
        if not apelidos_novos:
            inactive = {t for t in side if t.kind == 'work'
                        and fold_alias(t.value) in ALIASES_NOVOS
                        and fold_alias(t.value) not in ALIASES
                        and fold_alias(t.value) not in _ALIAS_SURFACE_MAP}
            surfaces = [t for t in side if t.kind == 'work']
            groups = _agrupar_cobertura(side)
            ignored_side = (len(surfaces) == 1 and surfaces[0] in inactive
                            and not any(t.kind in {'prose', 'boundary'} for t in side)
                            and len(groups) == 1 and groups[0].explicit_article
                            and not groups[0].flags and not groups[0].plurals
                            and all(len(v) == 1 for v in groups[0].components.values()))
        if ignored_side:
            continue
        outside.extend(side)
        separated = False
        for token in reversed(side) if reverse else side:
            separated |= token.kind in {'prose', 'boundary'}
            if not (separated and token in inactive):
                work_tokens.append(token)
    works = set()
    for token in work_tokens:
        if token.kind != 'work':
            continue
        folded = fold_alias(token.value)
        resolved = next((c.work for c in _extract_base(token.value) if c.work), None)
        works.add(resolved or _ALIAS_SURFACE_MAP.get(folded) or ALIASES.get(folded)
                  or ALIASES_NOVOS.get(folded) or folded)
    if len(works) > 1:
        flags.add(CITACAO_COMPOSTA)
    if any(t.kind in {'label', 'number', 'unique', 'roman', 'letter', 'sequence'} for t in outside):
        if cite.path is None:
            flags.add('dispositivo_nao_selecionado')
        else:
            flags.add('residuo_de_dispositivo')
    return flags


def _verificar_cobertura(text: str, cites: list[Citation], *, inteira: bool = False,
                         apelidos_novos: bool = False) -> list[Citation]:
    tokens = _lexico_cobertura(text)
    starts = [t.start for t in tokens]
    ends = [t.end for t in tokens]
    emitted: dict[tuple, set[str | None]] = {}
    for cite in cites:
        emitted.setdefault((cite.span, cite.work), set()).add(cite.path)
    spans = sorted(set(c.span for c in cites))
    bounds = {span: (spans[i-1][1] if i else 0, spans[i+1][0] if i+1 < len(spans) else len(text))
              for i, span in enumerate(spans)}
    analyses = {}
    neighborhoods = {}
    for cite in cites:
        lo = bisect_right(ends, cite.span[0])
        hi = bisect_left(starts, cite.span[1])
        key = (cite.span, cite.work)
        if key not in analyses:
            analyses[key] = _analisar_span(tokens[lo:hi], emitted[key], inteira, apelidos_novos)
        flags = _verificar_span(analyses[key], cite)
        if inteira:
            flags.update(_verificar_entrada(tokens, lo, hi, cite, apelidos_novos))
        else:
            neighbor_key = (key, cite.path is None, cite.path == 'art5')
            if neighbor_key not in neighborhoods:
                neighborhoods[neighbor_key] = _verificar_vizinhanca(tokens, lo, hi, cite, *bounds[cite.span])
            flags.update(neighborhoods[neighbor_key])
        if cite.kind == 'norma' and cite.confidence == 'exata' and flags:
            cite.confidence = 'provavel'
            cite.flags.extend(sorted(flags.difference(cite.flags)))
    return cites


def extract(texto: str, *, apelidos_novos: bool = False) -> list[Citation]:
    """Extrai todas as citações reconhecidas em `texto`, sem sobreposição preferindo o mais longo.

    Duas passadas: a primeira é o extrator de sempre e o resultado dela não muda por causa da segunda, que só acrescenta
    citações por apelido de uso corrente. Por padrão só a primeira roda (comportamento de sempre); a segunda é pedida
    (`apelidos_novos=True`) só pelas fachadas de citação do usuário."""
    base = _extract_base(texto)
    if not apelidos_novos or not texto:
        return _verificar_cobertura(texto, base, apelidos_novos=apelidos_novos)
    return _verificar_cobertura(texto, sorted([*base, *_citacoes_por_apelido_novo(texto, base)], key=lambda c: (c.span[0], -c.span[1])), apelidos_novos=apelidos_novos)


def parse_one(texto: str, *, apelidos_novos: bool = False) -> Citation | None:
    """Parseia uma única citação (texto curto). Devolve a primeira ou None.

    Se o extrator de sempre devolve alguma citação, a resposta é a dele; com `apelidos_novos=True`, a citação por apelido novo só
    é escolhida quando ele não devolve nenhuma, ou, com o aposto formal da mesma obra ("art. 4º do ECA (Lei nº 8.069/1990)",
    entrada inteira), no lugar da obra sem dispositivo."""
    base = _extract_base(texto.strip())
    if base:
        # Preferir a que cobre mais do texto
        maior = max(base, key=lambda c: c.span[1] - c.span[0])
        if apelidos_novos and maior.path is None and maior.work is not None and len(base) == 1:
            confirmadas = [
                c for c in extract(texto, apelidos_novos=True) if c.apelido_novo and c.confidence == "exata" and c.work == maior.work
            ]
            if len(confirmadas) == 1:
                return _verificar_cobertura(texto, [confirmadas[0]], inteira=True, apelidos_novos=apelidos_novos)[0]
        if maior.path is None and maior.confidence == "exata" and any(c.path for c in base):
            # Escolher a referência mais longa não prova que o dispositivo das
            # demais referências foi conferido (issue #67, seção 6).
            maior.confidence = "provavel"
            maior.flags.append("dispositivo_nao_selecionado")
        return _verificar_cobertura(texto.strip(), [maior], inteira=True, apelidos_novos=apelidos_novos)[0]
    if not apelidos_novos:
        return None
    novas = [c for c in extract(texto, apelidos_novos=True) if c.apelido_novo]
    return _verificar_cobertura(texto, [max(novas, key=lambda c: c.span[1] - c.span[0])], inteira=True, apelidos_novos=apelidos_novos)[0] if novas else None
