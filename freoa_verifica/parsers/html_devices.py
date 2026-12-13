"""Extração de dispositivos a partir de HTML genérico (Planalto / BCB)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin

from lxml import etree
from lxml import html as lhtml

from freoa_verifica.texto_resposta import codec_html_declarado
from freoa_verifica.parsers.html_paridade import normalizar_para_lxml
from freoa_verifica.parsers.planalto_restricoes import RestricoesPlanalto
from freoa_verifica.parsers.model import (
    Annotation,
    EditorialBlock,
    Issue,
    Provision,
    QuotedAmendment,
    Redaction,
)
from freoa_verifica.parsers.paths import (
    adct_scope_from_heading,
    annex_scope_from_heading,
    nest_supplement_scope,
    roman_to_int,
    supplement_scope_from_heading,
)

PARSER_VERSION = "1.2.14"  # 1.2.14: comentários e instruções fora do texto, com marca restritiva (#128).
# 1.2.13: ressalva entre parênteses adjacente (só Planalto) vira incerta (#103). 1.2.12: cinco fórmulas de anúncio a mais em N5 (#101).
# 1.2.11: cabeçalho ANEXO marca REGULAMENTO_ANEXO (#102). 1.2.10: epígrafe própria (XXXX, Task 3.5a). 1.2.9: notas editoriais aditivas (XXXX, Task 3.7a).
# 1.2.8: restrições N5 (XXXX); 1.2.7 reservada à Task 3.7. 1.2.6: paridade (0096).
# 1.2.5: marcas defensivas (0094); 1.2.4: fonte órfã sob o body (0091).

DEFAULT_MAX_INPUT_BYTES = 30 * 1024 * 1024
DEFAULT_MAX_NESTING = 200

# Hífen / meia-risca / travessão entre número e letra do rótulo
_LETTER_SEP = r"[-–—]"

_ORDINAL_SUP = re.compile(
    r"(\d)\s*<sup[^>]*>\s*<u?>\s*o\s*</u?>\s*</sup>",
    re.I,
)

_ANNOT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "redacao_dada",
        re.compile(
            r"\(\s*(?:Redação|Redacao)\s+(?:dada\s+)?pel[ao]\s+(.+?)\s*\)",
            re.I | re.S,
        ),
    ),
    (
        "incluido",
        re.compile(
            r"\(\s*(?:Incluído|Incluida|Incluído|Incluída|Incluido|Artigo\s+incluído|"
            r"Inciso\s+incluído|Parágrafo\s+incluído|Alínea\s+incluída|"
            r"Parágrafo\s+incluído)"
            r"[^)]*?pel[ao]\s+(.+?)\s*\)",
            re.I | re.S,
        ),
    ),
    (
        "incluido",
        re.compile(
            r"\(\s*(?:Incluído|Incluída|Incluido|Incluida)\s+pel[ao]\s+(.+?)\s*\)",
            re.I | re.S,
        ),
    ),
    (
        "revogado",
        re.compile(
            r"\(\s*(?:Revogado|Revogada|Revogados|Revogadas)\s+pel[ao]\s+(.+?)\s*\)",
            re.I | re.S,
        ),
    ),
    (
        "revogado",
        re.compile(r"\(\s*(?:Revogado|Revogada)\s*\)", re.I),
    ),
    ("vide", re.compile(r"\(\s*Vide\s+(.+?)\s*\)", re.I | re.S)),
    ("vigencia", re.compile(r"\(\s*Vigência\s*\)", re.I)),
    (
        "producao_efeitos",
        re.compile(r"\(\s*Produção\s+de\s+efeitos?\s*\)", re.I),
    ),
    ("veto", re.compile(r"\(\s*VETADO\s*\)", re.I)),
    (
        "renumerado",
        re.compile(r"\(\s*Renumerado\s+.+?\)", re.I | re.S),
    ),
]

# A1–A5 são aditivos: não estreitar nem alargar _ANNOT_PATTERNS (R1).
_ATO_EDITORIAL = (
    r"(?:Lei(?:\s+Complementar|\s+Delegada)?|Decreto(?:-Lei|\s+Legislativo)?|"
    r"Emenda\s+Constitucional(?:\s+de\s+Revisão)?|Medida\s+Provisória|"
    r"Resolução|Portaria|Instrução\s+Normativa|Ato\s+Complementar|Ato\s+Institucional|Convênio)"
    r"\s+n[ºo°]\s*\d[\d.\-]*"
)
_MES_EDITORIAL = r"(?:janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)"
_DATA_EDITORIAL = (
    r"(?:,\s*de\s+(?:\d{4}|\d{1,2}\s+de\s+" + _MES_EDITORIAL + r"\s+de\s+\d{4}|"
    r"\d{1,2}\.\d{1,2}\.\d{4})|,\s*\d{1,2}\.\d{1,2}\.\d{4}|/\d{4})?"
)
_ART_EDITORIAL = r"\d+[ºo°]?(?:-[A-Z])?"
_REM_EDITORIAL = (
    r"(?:(?:[oa]s?\s+)?arts?\.\s*" + _ART_EDITORIAL
    + r"(?:\s*(?:,|e|a)\s*" + _ART_EDITORIAL + r")*\s+d[ao]\s+)?"
    + _ATO_EDITORIAL + r"(?:\s*\(ementa\))?"
)
_ADDITIVE_ANNOT_PATTERNS = [
    ("regulamento", re.compile(r"\(\s*Regulamento\s*\)", re.I)),
    ("incluido", re.compile(r"\(\s*Incluíd[oa]s?\s+(" + _ATO_EDITORIAL + _DATA_EDITORIAL + r")\s*\)", re.I)),
    ("redacao_dada", re.compile(r"\(\s*Redação\s+da\s+pel[ao]\s+(" + _ATO_EDITORIAL + _DATA_EDITORIAL + r")\s*\)", re.I)),
    ("vide", re.compile(r"\(\s*Vide(?::\s*|\s+)(" + _REM_EDITORIAL + _DATA_EDITORIAL + r")\s*\)", re.I)),
]
# Prefixos de datas: só tokens enumerados e números limitados, nunca prosa livre.
_DATA_PONTOS_PARTIDA = r"\d{1,2}\.(?:\d{1,2}(?:\.(?:\d{1,4})?)?)?"
_DATA_EXTENSO_PARTIDA = (
    r"\d{1,2}(?:\s+de(?:\s+" + _MES_EDITORIAL + r"(?:\s+de(?:\s+\d{1,4})?)?)?)?"
)
_DATA_EDITORIAL_PARTIDA = (
    r"(?:,\s*(?:de(?:\s+(?:\d{1,4}|" + _DATA_EXTENSO_PARTIDA + r"|" + _DATA_PONTOS_PARTIDA
    + r"))?|" + _DATA_PONTOS_PARTIDA + r")?|/(?:\d{1,4})?)?"
)
_OPEN_EDITORIAL = re.compile(
    r"\(\s*(?:(?:Redação\s+(?:dada|da)|Incluíd[oa]|Acrescid[oa]|Renumerad[oa])"
    r"\s+(?:pel[ao]\s+)?" + _ATO_EDITORIAL
    + r"|Vide(?::\s*|\s+)" + _REM_EDITORIAL + r")" + _DATA_EDITORIAL_PARTIDA + r"\s*$",
    re.I,
)


def _extract_open_editorial(cleaned: str, annotations: list[Annotation]) -> str:
    match = _OPEN_EDITORIAL.search(cleaned)
    if match is None:
        return cleaned
    raw = _preserve_numero_symbol(_normalize_ws(match.group(0)))
    kind = "nota_sem_fecho" if re.search(r"\b\d{4}\s*$", raw) else "nota_truncada"
    annotations.append(Annotation(kind=kind, raw=raw))
    return cleaned[:match.start()]


_ACT_REF_CLEAN = re.compile(r"\s+", re.S)
_DATE_FULL = re.compile(
    r"(\d{1,2})\s+de\s+"
    r"(janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|"
    r"setembro|outubro|novembro|dezembro)\s+de\s+(\d{4})",
    re.I,
)
_DATE_SHORT = re.compile(r"(\d{1,2})[./](\d{1,2})[./](\d{4})")
_DATE_YEAR = re.compile(r"\bde\s+(\d{4})\b")

_MONTHS = {
    "janeiro": "01",
    "fevereiro": "02",
    "marco": "03",
    "março": "03",
    "abril": "04",
    "maio": "05",
    "junho": "06",
    "julho": "07",
    "agosto": "08",
    "setembro": "09",
    "outubro": "10",
    "novembro": "11",
    "dezembro": "12",
}

_HEADING_RE = re.compile(
    r"^(T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|LIVRO|PARTE)\b",
    re.I,
)

_AMEND_TRIGGER = re.compile(
    r"passam?\s+a\s+vigorar\s+(?:"
    r"com\s+a\s+seguinte\s+reda[cç][aã]o|"
    r"com\s+a\s+seguinte\s+altera[cç][aã]o|"
    r"com\s+as\s+seguintes\s+altera[cç][oõ]es|"
    r"acrescid[oa]"
    r")|"
    r"acrescid[oa]\s+d[oa]s?\s+seguintes?",
    re.I,
)

_TARGET_REF = re.compile(
    r"((?:Lei|Decreto(?:-Lei)?|Medida\s+Provis[oó]ria)\s+n[ºo°]\s*[\d.]+"
    r"(?:,\s*de\s+\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4})?)",
    re.I,
)

_QUOTE_OPEN = "\"\u201c\u201e«"
_QUOTE_CLOSE = "\"\u201d\u201f»"


def decode_html_bytes(data: bytes) -> tuple[str, list[Issue]]:
    """Decodifica bytes HTML; nunca propaga UnicodeDecodeError.

    Ordem: charset declarado → utf-8 → cp1252 strict → latin-1.
    Fallbacks registram Issue ENCODING_FALLBACK.
    """
    issues: list[Issue] = []
    declarado = codec_html_declarado(data)  # prescan WHATWG: só `<meta>` efetivo, nunca "charset" solto no texto
    if declarado is not None:
        try:
            return data.decode(declarado), issues
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8"), issues
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("cp1252", errors="strict")
        issues.append(
            Issue("ENCODING_FALLBACK", None, "decodificado como cp1252")
        )
        return text, issues
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        issues.append(
            Issue("ENCODING_FALLBACK", None, "decodificado como latin-1")
        )
        return text, issues


def _normalize_ws(text: str, *, fold_ordinals: bool = True) -> str:
    t = text.replace("\xa0", " ").replace("\r", "\n")
    if fold_ordinals:
        t = t.replace("º", "o").replace("°", "o").replace("ª", "a")
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n+", " ", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


def _preserve_numero_symbol(text: str) -> str:
    """Restaura 'nº' em referências a atos (Lei nº …), sem tocar em 'no mínimo'."""
    return re.sub(
        r"\b(Lei|Decreto(?:-lei)?|Medida\s+Provis[oó]ria|Resolu[cç][aã]o(?:\s+CVM)?|"
        r"Instru[cç][aã]o\s+Normativa|Portaria|Complementar)\s+no\b",
        lambda m: m.group(0)[:-2] + "nº",
        text,
        flags=re.I,
    )


def _is_strike_element(el) -> bool:
    if el.tag in {"strike", "s", "del"}:
        return True
    style = (el.get("style") or "").lower()
    return "line-through" in style


def walk_text_parts(el, in_strike: bool = False) -> list[tuple[bool, str]]:
    """Devolve fragmentos (struck, text) preservando ordem."""
    parts: list[tuple[bool, str]] = []
    struck_here = in_strike or _is_strike_element(el)
    if el.tag not in (etree.Comment, etree.ProcessingInstruction) and el.text:
        parts.append((struck_here, el.text))
    for child in el:
        parts.extend(walk_text_parts(child, struck_here))
        if child.tail:
            parts.append((struck_here, child.tail))
    return parts


def paragraph_struck(el) -> bool:
    parts = walk_text_parts(el)
    text_parts = [(s, t) for s, t in parts if t and t.strip()]
    if not text_parts:
        return False
    return all(s for s, _ in text_parts)


def paragraph_mixed_strike(el) -> tuple[str, str] | None:
    """Se há segmentos riscados e não riscados, devolve (riscado, vigente)."""
    parts = walk_text_parts(el)
    text_parts = [(s, t) for s, t in parts if t and t.strip()]
    if not text_parts:
        return None
    # Pontuação riscada isolada não constitui redação anterior.
    if not any(re.search(r"[\w]", t) for s, t in text_parts if s):
        return None
    has_struck = any(s for s, _ in text_parts)
    has_live = any(not s for s, _ in text_parts)
    if not (has_struck and has_live):
        return None
    struck = _normalize_ws("".join(t for s, t in parts if s))
    live = _normalize_ws("".join(t for s, t in parts if not s))
    return struck, live


_TAGS_EM_LINHA = frozenset({
    "a", "abbr", "acronym", "b", "bdi", "bdo", "big", "br", "cite", "code", "del", "dfn", "em", "font", "i", "ins",
    "kbd", "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "tt", "u", "var", "wbr",
})
_TAGS_SEM_TEXTO = frozenset({"script", "style"})


def _fonte_irma_seguinte(el):
    """A <font> irmã seguinte que `_iter_device_blocks` mescla com um rótulo de artigo órfão (mesma regra de busca)."""
    prox = el.getnext()
    while prox is not None and getattr(prox, "tag", None) != "font":
        if getattr(prox, "tag", None) == "p":
            return None
        prox = prox.getnext()
    return prox


def _texto_em_linha(el) -> str:
    """Texto do elemento para a leitura defensiva: `<br>` vira espaço, comentário e instrução têm o conteúdo ignorado
    e a cauda mantida. Não altera o texto materializado."""
    partes: list[str] = []
    if isinstance(el.tag, str) and el.tag not in _TAGS_SEM_TEXTO and el.text:
        partes.append(el.text)
    for filho in el:
        if isinstance(filho.tag, str):
            if filho.tag == "br":
                partes.append(" ")
            else:
                partes.append(_texto_em_linha(filho))
        if filho.tail:
            partes.append(filho.tail)
    return "".join(partes)


def _textos_soltos_de_recuo(root, blocks) -> tuple[dict[int, list], list]:
    """Trechos de texto solto de <blockquote> (fora dos blocos do parser), em ordem documental.

    UMA travessia que lê cada `.text` e cada `.tail` exatamente uma vez, sem `itertext()` de subárvore. O texto em linha
    contíguo (b, i, u, font, span, a, sup, sub, strong, em, br etc.) forma um só trecho; p, div, blockquote, li, table e
    qualquer outra tag quebram o trecho. Os blocos do parser (`blocks`, os <p>) são pulados: continuam lidos como hoje.
    Cada trecho guarda o <blockquote> mais interno que o contém e a profundidade de recuo, e fica ligado ao primeiro bloco
    que vem depois dele. Só alimenta a análise de restrições: não altera texto nem caminhos.
    """
    alvo = {id(b) for b in blocks}
    resultado: dict[int, list] = {}
    pendentes: list = []
    vivos: list = []
    partes: list[str] = []
    contexto: list = [None]  # <blockquote> do trecho em construção

    def recuo_de(pilha):
        for anc in reversed(pilha):
            if anc.tag == "blockquote":
                return anc
        return None

    def descarregar():
        texto = _normalize_ws("".join(partes))
        partes.clear()
        recuo, contexto[0] = contexto[0], None
        if texto and recuo is not None:
            profundidade = 1 + sum(1 for a in recuo.iterancestors() if a.tag == "blockquote")
            pendentes.append((recuo, texto, profundidade))

    def acrescentar(texto, dono_pilha):
        if not texto:
            return
        recuo = recuo_de(dono_pilha)
        if partes and contexto[0] is not recuo:
            descarregar()
        contexto[0] = recuo
        partes.append(texto)

    pilha: list = []
    bloco = None  # bloco do parser em curso: tudo dentro dele é do parser
    for evento, el in etree.iterwalk(root, events=("start", "end", "comment", "pi")):
        if evento in ("comment", "pi"):
            # Comentário e instrução de processamento: ignora o conteúdo, mas a cauda é texto do pai.
            if bloco is None:
                acrescentar(el.tail, pilha)
            continue
        if evento == "start":
            vivos.append(el)
            pilha.append(el)
            if bloco is not None:
                continue
            if id(el) in alvo:
                descarregar()
                if pendentes:
                    resultado[id(el)] = list(pendentes)
                    pendentes.clear()
                bloco = el
                continue
            if isinstance(el.tag, str) and el.tag not in _TAGS_EM_LINHA:
                descarregar()
            if isinstance(el.tag, str) and el.tag not in _TAGS_SEM_TEXTO:
                acrescentar(el.text, pilha)
            if el.tag == "br":
                acrescentar(" ", pilha)  # <br> separa palavras dentro do mesmo trecho
        else:
            pilha.pop()
            if bloco is not None and el is not bloco:
                continue
            if el is bloco:
                bloco = None
            elif isinstance(el.tag, str) and el.tag not in _TAGS_EM_LINHA:
                descarregar()
            if el is not root:
                acrescentar(el.tail, pilha)
    descarregar()
    return resultado, vivos


def paragraph_plain_text(el) -> str:
    return _normalize_ws("".join(t for _, t in walk_text_parts(el)))




def extract_annotations_from_element(
    el,
    *,
    base_url: str | None,
) -> tuple[str, list[Annotation]]:
    """Texto do parágrafo sem notas entre parênteses de alteração + annotations."""
    href_by_raw: dict[str, str] = {}
    for a in el.xpath(".//a[@href]"):
        raw = _normalize_ws("".join(a.itertext()))
        href = a.get("href") or ""
        if base_url:
            href = urljoin(base_url, href)
        if raw.startswith("(") and raw.endswith(")"):
            href_by_raw[raw] = href

    full = paragraph_plain_text(el)
    annotations: list[Annotation] = []
    cleaned = full
    open_tail = _OPEN_EDITORIAL.search(full)
    if open_tail:
        cleaned = full[:open_tail.start()]

    # Remoção e precedência temporal são independentes: limpar aditivos primeiro,
    # mas manter as anotações legadas como prefixo, na ordem original (R1/R3).
    for _, pat in [*_ADDITIVE_ANNOT_PATTERNS, *_ANNOT_PATTERNS]:
        for m in pat.finditer(full):
            cleaned = cleaned.replace(m.group(0), " ")

    for kind, pat in [*_ANNOT_PATTERNS, *_ADDITIVE_ANNOT_PATTERNS]:
        for m in list(pat.finditer(full)):
            raw = _normalize_ws(m.group(0))
            act_ref = None
            if m.lastindex:
                act_ref = _normalize_ws(m.group(1), fold_ordinals=True)
                act_ref = re.sub(r"\s+", " ", act_ref).strip(" .;")
                act_ref = _preserve_numero_symbol(act_ref)
            raw = _preserve_numero_symbol(raw)
            act_date = _parse_act_date(act_ref or raw)
            href = href_by_raw.get(raw) or href_by_raw.get(m.group(0))
            if href is None:
                for k, v in href_by_raw.items():
                    if raw in k or k in raw or raw.replace("nº", "no") in k:
                        href = v
                        break
            annotations.append(
                Annotation(
                    kind=kind,
                    raw=raw,
                    act_ref=act_ref,
                    act_href=href,
                    act_date=act_date,
                )
            )

    # Protege a cauda original de remoções parciais pelo vide legado, inclusive
    # quando o mesmo prefixo aparece em outra nota. A limpeza não pode fabricar A5.
    if open_tail:
        cleaned = _extract_open_editorial(cleaned + open_tail.group(0), annotations)
    cleaned = _normalize_ws(cleaned)
    seen: set[tuple[str, str]] = set()
    uniq: list[Annotation] = []
    for ann in annotations:
        key = (ann.kind, ann.raw)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(ann)
    return cleaned, uniq


def extract_annotations_from_text(full: str) -> tuple[str, list[Annotation]]:
    """Variante sem elemento (texto já plano)."""
    annotations: list[Annotation] = []
    cleaned = full
    open_tail = _OPEN_EDITORIAL.search(full)
    if open_tail:
        cleaned = full[:open_tail.start()]
    # Remoção e precedência temporal são independentes: limpar aditivos primeiro,
    # mas manter as anotações legadas como prefixo, na ordem original (R1/R3).
    for _, pat in [*_ADDITIVE_ANNOT_PATTERNS, *_ANNOT_PATTERNS]:
        for m in pat.finditer(full):
            cleaned = cleaned.replace(m.group(0), " ")

    for kind, pat in [*_ANNOT_PATTERNS, *_ADDITIVE_ANNOT_PATTERNS]:
        for m in list(pat.finditer(full)):
            raw = _preserve_numero_symbol(_normalize_ws(m.group(0)))
            act_ref = None
            if m.lastindex:
                act_ref = _preserve_numero_symbol(
                    _normalize_ws(m.group(1), fold_ordinals=True).strip(" .;")
                )
            annotations.append(
                Annotation(
                    kind=kind,
                    raw=raw,
                    act_ref=act_ref,
                    act_href=None,
                    act_date=_parse_act_date(act_ref or raw),
                )
            )
    if open_tail:
        cleaned = _extract_open_editorial(cleaned + open_tail.group(0), annotations)
    cleaned = _normalize_ws(cleaned)
    seen: set[tuple[str, str]] = set()
    uniq: list[Annotation] = []
    for ann in annotations:
        key = (ann.kind, ann.raw)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(ann)
    return cleaned, uniq


def _parse_act_date(text: str) -> str | None:
    m = _DATE_FULL.search(text)
    if m:
        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower().replace("ç", "c"))
        if month is None:
            month = _MONTHS.get(m.group(2).lower())
        year = m.group(3)
        if month:
            return f"{year}-{month}-{day:02d}"
    m = _DATE_SHORT.search(text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        return f"{y}-{mo:02d}-{d:02d}"
    return None


def _art_num_int(num: str) -> int:
    return int(num.replace(".", ""))


@dataclass
class _Ctx:
    scope: str = ""
    headings: list[str] = field(default_factory=list)
    art_path: str | None = None
    par_path: str | None = None
    inc_path: str | None = None
    ali_path: str | None = None
    provisions: dict[str, Provision] = field(default_factory=dict)
    textos_legados: dict[tuple[str, int], str] = field(default_factory=dict)
    doc_parts: list[str] = field(default_factory=list)
    doc_len: int = 0
    issues: list[Issue] = field(default_factory=list)
    last_device_path: str | None = None
    amendments: list[QuotedAmendment] = field(default_factory=list)
    editorial_blocks: list[EditorialBlock] = field(default_factory=list)
    # Modo citação de lei alterada
    in_quote: bool = False
    quote_host_path: str | None = None
    quote_target_ref: str = ""
    quote_label: str | None = None
    quote_chunks: list[str] = field(default_factory=list)
    last_amend_host: str | None = None
    pending_rubrica: str | None = None
    restricoes: tuple[str, ...] = ()
    planalto: bool = False
    proximo_adjacente: bool = False  # o próximo bloco vem logo depois de dispositivo


def _is_rubrica(el, texto: str) -> bool:
    """Linha curta e centrada, sem ponto final, que o Planalto usa como rubrica do artigo seguinte."""
    return ((el.get("align") or "").lower() == "center" and 3 <= len(texto) <= 100
            and not texto.endswith((".", ":", ";")) and not re.match(r"(?i)art\b", texto))


def _prefix(ctx: _Ctx, path: str) -> str:
    if ctx.scope:
        return f"{ctx.scope}/{path}"
    return path


def _ensure_prov(ctx: _Ctx, path: str, label: str) -> Provision:
    if path not in ctx.provisions:
        ctx.provisions[path] = Provision(
            path=path,
            label=label,
            scope=ctx.scope,
            headings=list(ctx.headings),
            redactions=[],
        )
    return ctx.provisions[path]


def _marcar_texto_alheio(ctx: _Ctx, path: str, trecho: str) -> None:
    for codigo in ctx.restricoes:
        if not any(i.code == codigo and i.path == path for i in ctx.issues):
            ctx.issues.append(Issue(codigo, path, trecho[:160], blocking_scope="provision"))


def _append_redaction(
    ctx: _Ctx,
    path: str,
    label: str,
    text: str,
    struck: bool,
    annotations: list[Annotation],
    full_chunk: str,
    *,
    corpo_legado: str | None = None,
) -> None:
    _marcar_texto_alheio(ctx, path, full_chunk)
    start = ctx.doc_len
    ctx.doc_parts.append(full_chunk)
    ctx.doc_len += len(full_chunk)
    ctx.doc_parts.append("\n")
    ctx.doc_len += 1
    end = start + len(full_chunk)
    prov = _ensure_prov(ctx, path, label)
    order = len(prov.redactions)
    legado = _texto_sem_notas_legadas(full_chunk if corpo_legado is None else corpo_legado)
    if corpo_legado is None and (classificacao := _classify_line(legado)):
        legado = _normalize_ws(classificacao[1].get("rest", legado))
    ctx.textos_legados[(path, order)] = legado
    prov.redactions.append(
        Redaction(
            text=text,
            struck=struck,
            order=order,
            annotations=annotations,
            span=(start, end),
            scope=ctx.scope,
        )
    )
    ctx.last_device_path = path
    ctx.proximo_adjacente = True


def _attach_annotations_to_last(ctx: _Ctx, annotations: list[Annotation]) -> bool:
    if not annotations or not ctx.last_device_path:
        return False
    prov = ctx.provisions.get(ctx.last_device_path)
    if not prov or not prov.redactions:
        return False
    # Anota a redação vigente mais recente; se só houver riscadas, a última
    target = None
    for red in reversed(prov.redactions):
        if not red.struck:
            target = red
            break
    if target is None:
        target = prov.redactions[-1]
    for ann in annotations:
        if not any(a.kind == ann.kind and a.raw == ann.raw for a in target.annotations):
            target.annotations.append(ann)
    return True


def _flush_quote(ctx: _Ctx) -> None:
    if ctx.quote_label and ctx.quote_chunks and ctx.quote_host_path:
        text = _normalize_ws(" ".join(ctx.quote_chunks))
        ctx.amendments.append(
            QuotedAmendment(
                host_path=ctx.quote_host_path,
                target_ref_text=ctx.quote_target_ref,
                target_label=ctx.quote_label,
                text=text,
            )
        )
    ctx.quote_label = None
    ctx.quote_chunks = []


def _exit_quote_mode(ctx: _Ctx) -> None:
    _flush_quote(ctx)
    ctx.in_quote = False
    ctx.quote_host_path = None
    ctx.quote_target_ref = ""


def _starts_with_quote(text: str) -> bool:
    t = text.lstrip()
    return bool(t) and t[0] in _QUOTE_OPEN


def _in_blockquote(el) -> bool:
    parent = el.getparent()
    while parent is not None:
        if isinstance(parent.tag, str) and parent.tag.lower() == "blockquote":
            return True
        parent = parent.getparent()
    return False


def _is_veto_stub(text: str) -> bool:
    body = re.sub(
        rf"^[Aa]rt\s*\.?\s*(?:(?:\d{{1,3}}(?:\.\d{{3}})+)|\d+)[oaº°]?(?:{_LETTER_SEP}[A-Za-z])?\s*\.?\s*",
        "",
        text.strip(),
    )
    body = _normalize_ws(body)
    return bool(re.match(r"^\(?\s*VETADO\s*\)?\.?$", body, re.I))


def _looks_like_host_article(text: str) -> bool:
    """Artigo da lei alteradora (encerra citação), não dispositivo citado."""
    if _AMEND_TRIGGER.search(text):
        return True
    if re.search(r"\bFicam\s+revogad", text, re.I):
        return True
    if re.search(r"\bEsta\s+Lei\b", text, re.I):
        return True
    # (VETADO) próprio da alteradora também encerra o bloco citado
    if _is_veto_stub(text):
        return True
    return False


def _strip_quotes(text: str) -> str:
    t = text.strip()
    if t and t[0] in _QUOTE_OPEN:
        t = t[1:]
    t = t.rstrip()
    # remove fecho e (NR)
    t = re.sub(r'["\u201d\u201f»]\s*\(NR\)\s*$', "", t, flags=re.I)
    t = re.sub(r'["\u201d\u201f»]\s*$', "", t)
    t = re.sub(r"\(NR\)\s*$", "", t, flags=re.I)
    return t.strip()


def _extract_target_ref(host_text: str) -> str:
    m = _TARGET_REF.search(host_text)
    if not m:
        return ""
    return _preserve_numero_symbol(_normalize_ws(m.group(1), fold_ordinals=False))


def _quote_art_label(text: str) -> str | None:
    """Se o texto citado inicia artigo, devolve rótulo 'Art. N-X'."""
    t = _strip_quotes(text)
    m = re.match(
        rf"^[Aa]rt\s*\.?\s*((?:\d{{1,3}}(?:\.\d{{3}})+)|\d+)[oaº°]?(?:{_LETTER_SEP}([A-Za-z]))?",
        t,
    )
    if not m:
        return None
    n = _art_num_int(m.group(1))
    letter = (m.group(2) or "").upper()
    if letter:
        return f"Art. {n}-{letter}"
    return f"Art. {n}"


def _classify_line(text: str) -> tuple[str, dict] | None:
    """Identifica tipo de dispositivo no início da linha já normalizada."""
    t = text.strip()
    if not t:
        return None
    if m := re.fullmatch(r"([a-z])\)", t):  # alínea só com rótulo (nota já extraída): "h) (Revogado ...)"
        return ("ali", {"letter": m.group(1), "rest": ""})
    # Remove aspas iniciais para classificar texto citado
    t_unq = _strip_quotes(t) if _starts_with_quote(t) else t

    m = re.match(
        rf"^[Aa]rt\s*\.?\s*((?:\d{{1,3}}(?:\.\d{{3}})+)|\d+)[oaº°]?(?:{_LETTER_SEP}([A-Za-z]))?\s*\.?\s*(.*)$",
        t_unq,
        re.S,
    )
    if m:
        return (
            "art",
            {
                "num": m.group(1),
                "letter": (m.group(2) or "").upper() or None,
                "rest": (m.group(3) or "").strip(),
            },
        )

    m = re.match(r"^Par[aá]grafo\s+[uú]nico\.?\s*(.*)$", t_unq, re.I | re.S)
    if m:
        return ("parunico", {"rest": m.group(1).strip()})

    m = re.match(
        rf"^§\s*((?:\d{{1,3}}(?:\.\d{{3}})+)|\d+)[oaº°]?(?:{_LETTER_SEP}([A-Za-z]))?\s*\.?\s*(.*)$",
        t_unq,
        re.S,
    )
    if m:
        return (
            "par",
            {
                "num": m.group(1),
                "letter": (m.group(2) or "").upper() or None,
                "rest": (m.group(3) or "").strip(),
            },
        )

    m = re.match(
        rf"^([IVXLCDM]+)(?:{_LETTER_SEP}([A-Za-z]))?\s*[-–—]\s*(.*)$",
        t_unq,
        re.S,
    )
    if m:
        try:
            roman_to_int(m.group(1))
        except ValueError:
            return None
        return (
            "inc",
            {
                "roman": m.group(1).upper(),
                "letter": (m.group(2) or "").upper() or None,
                "rest": m.group(3).strip(),
            },
        )

    m = re.match(r"^([a-z])\)\s+(.*)$", t_unq, re.S)
    if m:
        return ("ali", {"letter": m.group(1).lower(), "rest": m.group(2).strip()})

    m = re.match(r"^(\d+)[.)]\s+(.*)$", t_unq, re.S)
    if m:
        return ("item", {"num": m.group(1), "rest": m.group(2).strip()})

    return None


_SEGUNDO_DISPOSITIVO = re.compile(
    r"[.;:]\s+(?:Art\.?\s*(?:\d{1,3}(?:\.\d{3})+|\d+)(?![0-9])|§\s*\d|Par[aá]grafo\s+[úu]nico|[IVXLCDM]+(?:-[A-Za-z])?\s*[-–—]\s|[a-z]\)\s)"
    r"|(?<![Aa]rt)[.;:]\s+\d+[.)]\s")  # item numérico ("1. julgar; 2. processar."), não "Art. 57. O"


def paragraph_plain_text_preserve_breaks(el) -> str:
    """Texto da fonte/paragrafo preservando quebras como newline."""
    buf: list[str] = []
    for node in el.iter():
        tag = getattr(node, "tag", None)
        if tag == "br":
            buf.append("\n")
        if tag not in (etree.Comment, etree.ProcessingInstruction) and node.text:
            buf.append(node.text)
        if node.tail:
            buf.append(node.tail)
    raw = "".join(buf)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.split("\n")]
    return "\n".join(ln for ln in lines if ln)


_LABEL_LINE_START = re.compile(
    r"(?m)^\s*(?:Art\.?\s*(?:\d{1,3}(?:\.\d{3})+|\d+)(?![0-9])|§\s*\d|Par[aá]grafo\s+[úu]nico|"
    r"[IVXLCDM]+(?:-[A-Za-z])?\s*[-–—]\s|[a-z]\)\s|\d+[.)]\s)",
    re.I,
)


# Abertura citada ("“Art. 2 Novo texto:") também é artigo: entra como bloco para a máquina de citação controlar o
# contexto, como no <p> equivalente (0091, r3 achado 15).
# Preposição seguida de determinante referencial ("Da referida Lei", "Desse mesmo artigo"), de palavra com inicial
# maiúscula ("Da Lei", "DO DECRETO") ou de nome de ato: classe da remissão partida pelo markup. Caput começa por
# preposição + substantivo comum ("Em caso de", "Da decisão", "No prazo") e continua admitido (0091, r5, titular).
_INICIO_REMISSIVO = re.compile(
    r"(?i:d[aoe]s?|dest[ae]s?|dess[ae]s?|daquel[ae]s?|n[ao]s?|nest[ae]s?|ness[ae]s?|pel[ao]s?)\s+"
    r"(?:(?i:(?:referid|citad|mencionad|aludid|supracitad|retrocitad|suprarreferid|mesm|pr[oó]pri|respectiv|indicad"
    r"|transcrit)[oa]s?|presentes?|precedentes?|anteriore?s?|seguintes?)\b"
    r"|[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
    r"|(?i:Lei|Decreto|Constitui[cç][aã]o|C[oó]digo|Medida|Emenda|Resolu[cç][aã]o|Portaria|Instru[cç][aã]o|Ato|ADCT"
    r"|Regulamento|Estatuto|art(?:igo)?s?|inciso|par[aá]grafo|al[ií]nea|§)\b)"
)
_ARTIGO_MAIUSCULO = re.compile(r"\s*[\"“«]?\s*Art\.?\s*\d")

# Nota editorial aberta e não fechada no fim da redação ("(Redação dada pela Emenda Constitucional no 40, de 2"):
# o resto da nota ficou em outro nó (0094, achado 8).
_NOTA_EDITORIAL_TRUNCADA = re.compile(
    r"\(\s*(?:Reda[cç][aã]o\s+(?:dada|da)|Inclu[ií]d[oa]|Acrescid[oa]|Revogad[oa]|Vide|Renumerad[oa]|Vig[eê]ncia|Produ[cç][aã]o"
    r"\s+de\s+efeitos|Vetad[oa]|VETAD[OA]|Regulamento|Promulga[cç][aã]o)[^()]*$",
    re.I,
)


def _artigo_inteiro_em_link_de_outro_ato(el, proprio: str | None) -> bool:
    """Todo o texto da fonte órfã está dentro de links para OUTRO ato (0094, achado 7 do colega).

    `href` com arquivo diferente do da própria obra (ou qualquer arquivo, se a URL da obra não é conhecida); âncora
    da própria página (`#art2`) ou do próprio arquivo continua sendo o artigo."""
    texto = _normalize_ws(paragraph_plain_text(el))
    if not texto:
        return False
    links = el.xpath(".//a[@href]")
    if not links:
        return False
    em_link = _normalize_ws(" ".join(paragraph_plain_text(a) for a in links))
    if em_link != texto:
        return False
    for a in links:
        if _mesmo_documento(a.get("href") or "", proprio):
            return False
    return True


def _documento(url: str) -> str:
    """Identidade do documento: host e caminho, sem esquema, consulta nem fragmento, em minúsculas."""
    from urllib.parse import urlsplit

    partes = urlsplit(url)
    return f"{partes.netloc.lower()}{partes.path.lower()}"


def _mesmo_documento(href: str, base_url: str | None) -> bool:
    """`href` aponta para a própria obra: só fragmento, ou o mesmo documento resolvido contra a URL da obra.

    Sem URL da obra conhecida, só o fragmento puro é a própria obra (0094, Codex r1, achado 3)."""
    from urllib.parse import urljoin

    href = href.strip()
    if not href.split("#", 1)[0]:
        return True
    if not base_url:
        return False
    return _documento(urljoin(base_url, href)) == _documento(base_url)


def _fonte_orfa_composta(plain_breaks: str, plain: str) -> bool:
    if _SEGUNDO_DISPOSITIVO.search(plain):
        return True
    return len(_LABEL_LINE_START.findall(plain_breaks or plain)) > 1


def _fonte_orfa_parece_dispositivo(el) -> bool:
    """Fronteira documental: rótulo reconhecido por `_classify_line`, sem critério de conteúdo mínimo."""
    if el.xpath(".//p"):
        return False
    plain = paragraph_plain_text(el)
    kind = _classify_line(plain)
    if not kind:
        return False
    if kind[0] == "art":
        if not _ARTIGO_MAIUSCULO.match(plain):
            return False  # "art. 45 da Lei ..." em minúscula é remissão (resto de nota), não fronteira de artigo
        return True
    return kind[0] in {"par", "parunico", "inc", "ali", "item"}


def _fonte_orfa_admissivel(el) -> bool:
    plain = paragraph_plain_text(el)
    plain_breaks = paragraph_plain_text_preserve_breaks(el)
    kind = _classify_line(plain)
    if not kind:
        return False
    if kind[0] == "art" and not (kind[1].get("rest") or "").strip():
        return False
    # Rótulo só com nota ("h) (Revogado ...)", "Art. 2 (Revogado).") é dispositivo: entra como o <p> equivalente.
    if kind[0] == "art":
        if not _ARTIGO_MAIUSCULO.match(plain):  # "art." minúsculo é remissão
            return False
        # Caput começa por maiúscula ou nota; "Art. 45 da Lei ..." / "Art. 45 desta Lei" é remissão partida
        # pelo markup: não vira artigo próprio, e a região fica bloqueada como fronteira (0091, r3 achado 14).
        citada = re.match(r"\s*[\"“«]", plain)
        resto = (kind[1].get("rest") or "").strip()
        if not citada and not re.match(r"[(\"“«]|[^\W\d_a-zà-ÿ]", resto):
            return False
        # Remissão com maiúscula ("Art. 45 Da Lei ...", "DESTA LEI"): preposição seguida de nome de ato é remissão,
        # não caput ("Art. 62. Em caso de ...", "Art. 5o Da decisão ..."); fronteira (r4, achado 14).
        if not citada and _INICIO_REMISSIVO.match(resto):
            return False
    return not _fonte_orfa_composta(plain_breaks, plain)



def fontes_orfas_de_dispositivo(root, *, todas: bool = False) -> list:
    """Fontes sob o body, fora de qualquer <p>, com rótulo de dispositivo.

    `todas=False`: só as admitidas como bloco único.
    `todas=True`: todas as fronteiras não admitidas (sentinela legada)."""
    if todas:
        return [el for el in root.xpath("//body/font") if _fonte_orfa_parece_dispositivo(el) and not _fonte_orfa_admissivel(el)]
    return [el for el in root.xpath("//body/font") if _fonte_orfa_admissivel(el)]


def _abertura_citada_introduzida(el) -> bool:
    """Abertura citada órfã só entra como bloco logo depois do texto que a introduz ("... seguinte redação:").

    Fora disso (markup mutilado, ordem documental incerta) vira fronteira: na dúvida, bloqueia (0091, r3 achado 15)."""
    if not re.match(r"\s*[\"“«]", paragraph_plain_text(el)):
        return True
    for prev in el.itersiblings(preceding=True):
        texto = paragraph_plain_text(prev) if getattr(prev, "tag", None) in ("p", "font") else ""
        if texto.strip():
            # Só a introdução que a máquina de emendas reconhece; dois-pontos genéricos não bastam (r4, achado 17).
            return texto.rstrip().endswith(":") and bool(_AMEND_TRIGGER.search(texto))
    return False


def _iter_device_blocks(root, base_url: str | None = None) -> tuple[list, dict[int, str], set[int]]:
    """Parágrafos + fontes órfãs 'Art N' sob body (markup quebrado do Planalto).

    Só inclui //body/font cujo texto é rótulo de artigo sem corpo (ex.: "Art 9º"),
    mesclado com a fonte irmã seguinte — evita duplicar conteúdo já presente em <p>.

    Retorna (blocos, merged_by_id) — texto mesclado fica no mapa (elementos lxml
    Cython não aceitam atributos Python arbitrários).
    """
    blocks: list = list(root.xpath("//p"))
    merged_by_id: dict[int, str] = {}
    # Insere fonts órfãs na posição documental correta
    orphan_fonts: list = []
    for el in root.xpath("//body/font"):
        plain = paragraph_plain_text(el)
        kind = _classify_line(plain)
        if not (kind and kind[0] == "art" and not (kind[1].get("rest") or "").strip()):
            continue
        nxt = el.getnext()
        while nxt is not None and getattr(nxt, "tag", None) != "font":
            if getattr(nxt, "tag", None) == "p":
                nxt = None
                break
            nxt = nxt.getnext()
        if nxt is None or getattr(nxt, "tag", None) != "font":
            continue
        extra_plain = paragraph_plain_text(nxt)
        _, anns = extract_annotations_from_text(extra_plain)
        # A divisão e a primeira nota são decisões de fluxo legadas (R9).
        # A1–A5 só limpam depois da mesclagem; não podem antecipar a fronteira
        # de um inciso nem apagar a origem usada pelas anotações e Issues da main.
        extra_clean = _texto_sem_notas_legadas(extra_plain)
        anns = [a for a in anns if not _anotacao_nova(a)]
        # Corpo do artigo até o primeiro inciso/alínea de linha nova (após . ou :)
        extra = re.split(
            r"(?<=[:.])\s+(?=(?:[IVXLCDM]+(?:-[A-Za-z])?\s*[-–—]|§\s*\d|Par[aá]grafo\s|[a-z]\)))",
            extra_clean,
            maxsplit=1,
        )[0]
        # Mantém a 1ª anotação editorial no texto para o extrator principal
        suffix = (" " + anns[0].raw) if anns else ""
        merged_by_id[id(el)] = _normalize_ws(plain + " " + extra + suffix)
        orphan_fonts.append(el)

    # Dispositivo inteiro fora de <p> (ex.: "<p></font><font>LXXVIII - ...", CF art. 5º): o </font> órfão
    # esvazia o <p> e o lxml põe a fonte sob o body. Entra na ordem do documento quando contém um só
    # dispositivo; com mais de um (ou com <p> dentro), a sentinela de órfãos impede negativa (decisão 0091).
    # Referências vivas: o lxml mantém um único proxy por nó enquanto houver referência (id() estável).
    consumidas = [el.getnext() for el in orphan_fonts if el.getnext() is not None]
    ids_consumidas = {id(el) for el in consumidas}
    fronteira_ids: set[int] = set()
    fronteira_fonts: list = []
    ids_inteiras: set[int] = set()
    for el in root.xpath("//body/font"):
        if id(el) in ids_consumidas or id(el) in merged_by_id:
            continue
        if not _fonte_orfa_parece_dispositivo(el):
            continue
        if _artigo_inteiro_em_link_de_outro_ato(el, base_url):
            fronteira_ids.add(id(el))  # texto de outro ato não abre dispositivo da obra (0094, achado 7)
            fronteira_fonts.append(el)
            continue
        if _fonte_orfa_admissivel(el) and _abertura_citada_introduzida(el):
            orphan_fonts.append(el)
            ids_inteiras.add(id(el))
        else:
            fronteira_ids.add(id(el))
            fronteira_fonts.append(el)

    if not orphan_fonts and not fronteira_fonts:
        return blocks, merged_by_id, fronteira_ids

    # Reconstroi na ordem do documento
    wanted = {id(el) for el in blocks + orphan_fonts + fronteira_fonts}
    ordered: list = []
    for el in root.iter():
        if id(el) in wanted:
            ordered.append(el)
    _exigir_sequencia_de_artigos(ordered, merged_by_id, ids_inteiras, fronteira_ids)
    return (ordered if ordered else blocks), merged_by_id, fronteira_ids


def _exigir_sequencia_de_artigos(ordered: list, merged_by_id: dict[int, str], ids_inteiras: set[int],
                                 fronteira_ids: set[int]) -> None:
    """Artigo inteiro em fonte órfã só é admitido se continua a numeração (N+1 do artigo anterior, ou N-A).

    Critério estrutural, não lexical: remissão partida pelo markup ("Art. 45 Da sobredita Lei" depois do art. 1º)
    quebra a sequência e vira fronteira, qualquer que seja a redação (0091, conferência r6, titular)."""
    ultimo: int | None = None
    for el in ordered:
        texto = merged_by_id.get(id(el)) or paragraph_plain_text(el)
        if re.match(r"\s*[\"“«]", texto):
            continue  # texto citado não conta na numeração do ato
        kind = _classify_line(texto)
        if not kind or kind[0] != "art":
            continue
        try:
            num = int(str(kind[1].get("num")).replace(".", ""))
        except ValueError:
            continue
        if id(el) in ids_inteiras and ultimo is not None:
            # Art. 1 reinicia a numeração (ADCT depois do corpo permanente).
            sequencial = num == ultimo + 1 or num == 1 or (num == ultimo and kind[1].get("letter"))
            if not sequencial:
                ids_inteiras.discard(id(el))
                fronteira_ids.add(id(el))
                continue
        ultimo = num


def extract_title_ementa(paragraphs: list) -> tuple[str, str | None]:
    from freoa_verifica.identity import epigrafe_propria

    texts = [paragraph_plain_text(el) for el in paragraphs[:40]]
    if paragraphs:
        # Texto fora de <p> também pode ser a primeira linha do documento.
        # Ignorá-lo permitiria substituir uma epígrafe em <h1>/<div> por remissão.
        bodies = paragraphs[0].getroottree().xpath('//body')
        if bodies:
            texts = []
            for node in bodies[0].xpath('.//p | .//text()[not(ancestor::p or ancestor::script or ancestor::style)]'):
                if isinstance(node, etree._Element):
                    texts.append(paragraph_plain_text(node))
                elif str(node).strip():
                    texts.append(str(node).strip())
                if len(texts) >= 40:
                    break
    title = epigrafe_propria(texts, exigir_data=True)
    title = re.sub(r"\bNo\b", "Nº", title)
    ementa = None
    for t in texts:
        if not t:
            continue
        if title and ementa is None:
            if re.match(r"^(Disp[oõ]e|Institui|Altera|Cria|Regulamenta)\b", t, re.I):
                ementa = t
                break
            if t.startswith("(") or t.lower().startswith("mensagem"):
                continue
            if re.match(r"^O\s+PRESIDENTE", t, re.I):
                break
    return title, ementa


def _max_element_depth(el, depth: int = 0) -> int:
    kids = [c for c in el if isinstance(getattr(c, "tag", None), str)]
    if not kids:
        return depth
    return max(_max_element_depth(c, depth + 1) for c in kids)


_EDITORIAL_START = re.compile(
    r"^(?:Nota(?:\s+editorial)?|Obs(?:ervação|\.)?|N\.?\s*B\.?|"
    r"Nota\s+do\s+(?:editor|autor)|Nota\s+explicativa)\b",
    re.I,
)
_CONTINUATION_PUNCT_START = re.compile(r"^[,;:\-–—)\]]")
_ALINEA_OR_ITEM_START = re.compile(
    r"^(?:[a-z]\)|\d+[.)]|[IVXLCDM]+\s*[-–—])",
    re.I,
)


def _classify_unlabeled_paragraph(text: str) -> str:
    """Classifica parágrafo sem rótulo após dispositivo.

    Retorna: 'continuation' | 'editorial' | 'uncertain' | 'skip'
    """
    t = text.strip()
    if not t:
        return "skip"
    # Cabeçalhos curtos Title Case sem pontuação
    if len(t) < 80 and not re.search(r"[.:;]", t):
        words = [w for w in t.split() if w[:1].isalpha() and w.lower() not in {"de", "da", "do", "das", "dos", "e", "em", "para", "a", "o"}]
        if 1 <= len(words) <= 6 and all(w[:1].isupper() for w in words):
            return "skip"
    if _EDITORIAL_START.match(t) or t.startswith("("):
        return "editorial"
    if t[0].islower() or _CONTINUATION_PUNCT_START.match(t) or _ALINEA_OR_ITEM_START.match(
        t
    ):
        return "continuation"
    # Maiúscula inicial: pode ser prosa normativa ("A alienação…") ou editorial
    # sem marcador — incerto se curto/parece nota; prosa longa com verbo → continuation
    if t[0].isupper():
        if _EDITORIAL_START.match(t):
            return "editorial"
        # Frase normativa típica (artigos, deveres) — continua
        if len(t) >= 40 and re.search(
            r"\b(?:deve|deverá|fica|é|são|observa|aplica|vedad|permit)\w*\b",
            t,
            re.I,
        ):
            return "continuation"
        if len(t) >= 80:
            return "continuation"
        return "uncertain"
    return "uncertain"


def _looks_like_prose_continuation(text: str) -> bool:
    """Evita agregar cabeçalhos curtos (ex.: 'Sociedade Controladora') ao caput."""
    return _classify_unlabeled_paragraph(text) == "continuation"


def _record_editorial(ctx: _Ctx, text: str, full_chunk: str, *, uncertain: bool) -> None:
    start = ctx.doc_len
    ctx.doc_parts.append(full_chunk)
    ctx.doc_len += len(full_chunk)
    ctx.doc_parts.append("\n")
    ctx.doc_len += 1
    end = start + len(full_chunk)
    ctx.editorial_blocks.append(
        EditorialBlock(
            text=_normalize_ws(text),
            span=(start, end),
            kind="uncertain" if uncertain else "editorial",
        )
    )
    if uncertain and ctx.last_device_path:
        ctx.issues.append(
            Issue(
                "UNCERTAIN_CONTINUATION",
                ctx.last_device_path,
                full_chunk[:160],
                blocking_scope="provision",
            )
        )


_PONTUACAO_FINAL = re.compile(r"[.;:!?][\"'\u201d\u2019\u00bb)\]]*\s*$")
# Nota editorial (conteúdo entre parênteses, sem eles), regra genérica: começa, depois de
# substantivo estrutural opcional (Artigo, Inciso, Parágrafo...), por termo editorial do Planalto
# E traz referência identificável a ato (tipo + nº + número) ou decisão (tipo + número).
# Sem referência só valem os termos que a dispensam por natureza (VETADO, NR, Vigência...).
_ESTRUTURA_NOTA = (
    r"(?:(?:artigo|art\.?|caput|par[áa]grafo(?:\s+[úu]nico)?|§+|inciso|al[íi]nea|item|anexo|cap[íi]tulo"
    r"|se[çc][ãa]o|t[íi]tulo)(?:\s+(?:\d+[ºo°]?(?:-[a-z])?|[ivxlcdm]+|[a-z]))?\s+)?"
)
# Termos que citam o ato RESPONSÁVEL por `pelo/pela/por` (Incluído pela Lei nº...).
_TERMO_PELA = (
    r"(?:inclu[íi]d[oa]s?|acrescid[oa]s?|acrescentad[oa]s?|reda[çc][ãa]o|renumerad[oa]s?|revogad[oa]s?"
    r"|alterad[oa]s?|vetad[oa]s?|convertid[oa]s?|transformad[oa]s?|retificad[oa]s?|suspens[oa]s?"
    r"|declarad[oa]s?\s+inconstitucional)"
)
# Termos cuja referência vem imediatamente depois (Vide Lei nº..., Regulamento Decreto nº...).
_TERMO_IMEDIATO = (
    r"(?:vide|regulament(?:o|a[çc][ãa]o)|vig[êe]ncia|produ[çc][ãa]o\s+de\s+efeitos?|promulga[çc][ãa]o)"
)
# Número do ato: `nº`, `n º`, `n.º`, `n°`, `no`, `n o` (normalização), `n.`.
_NUM_NOTA = r"n\s*[ºo°.]*\s*\d[\d.]*(?![\d\u00ba\u00aa\u00b0]|o\b)"
_ATO_NOTA = (
    r"(?:lei(?:\s+complementar|\s+delegada)?|decreto(?:-lei|\s+legislativo)?"
    r"|emenda\s+constitucional(?:\s+de\s+revis[ãa]o)?|medida\s+provis[óo]ria|resolu[çc][ãa]o"
    r"|portaria|instru[çc][ãa]o\s+normativa|ato\s+complementar|ato\s+institucional|conv[êe]nio)"
    r"(?:\s+[^\W\d_]+)?\s+" + _NUM_NOTA
)
_DECISAO_NOTA = (
    r"(?:adi[nc]?|adpf|adc|ado|re|rext|recurso\s+extraordin[áa]rio|recurso\s+especial|resp|hc|rcl|ms"
    r"|s[úu]mula(?:\s+vinculante)?|tema)\s*(?:n\s*[ºo°.]*\s*)?\d[\d.]*(?![\d\u00ba\u00aa\u00b0]|o\b)"
)
_REF_NOTA = (
    r"(?:(?:[oa]s?\s+)?arts?\.?\s*[^()]{1,40}?\s+d[ao]s?\s+)?(?:" + _ATO_NOTA + "|" + _DECISAO_NOTA + ")"
)
# Complemento estrutural curto entre o termo e `pela` (`do parágrafo único`, `do art. 5º`).
_COMPLEMENTO_NOTA = r"(?:\s+(?:dada|da))?(?:\s+(?:d[oae]s?|ao|à)\s+\S+(?:\s+\S+){0,2})?"
_NOTA_PELA_RE = re.compile(
    r"^" + _ESTRUTURA_NOTA + _TERMO_PELA + r"\b" + _COMPLEMENTO_NOTA + r"\s+(?:pel[ao]s?|por)\s+" + _REF_NOTA,
    re.I,
)
_NOTA_IMEDIATA_RE = re.compile(
    r"^" + _ESTRUTURA_NOTA + _TERMO_IMEDIATO + r"\b[:\s]*(?:(?:o|a|os|as)\s+)?" + _REF_NOTA,
    re.I,
)
# Forma real do Código Civil: `(Incluído Lei nº 14.690, de 2023)`, sem `pela`; só ato com número.
_NOTA_INCLUIDO_SEM_PELA_RE = re.compile(
    r"^" + _ESTRUTURA_NOTA + r"(?:inclu[íi]d[oa]s?|acrescid[oa]s?)\s+" + _ATO_NOTA, re.I
)
# Dispensam referência quando sozinhos (a nota inteira é o termo).
_NOTA_SEM_REF_RE = re.compile(
    r"^(?:regulamento|vig[êe]ncia(?:\s+encerrada)?|produ[çc][ãa]o\s+de\s+efeitos?|vetad[oa]s?|nr|revogad[oa]s?"
    r"|promulga[çc][ãa]o\s+partes\s+vetadas|suprimid[oa]s?)\s*[.;]?$",
    re.I,
)
# Marcas editoriais que não citam ato.
_NOTA_MARCADA_RE = re.compile(
    r"^(?:nota(?:\s+(?:editorial|explicativa|do\s+(?:editor|autor)))?\s*[:.]|nota\s+(?:editorial|explicativa)\b"
    r"|obs\.|observa[çc][ãa]o\s*:|n\.\s*b\.|nb\s*[:.]|texto\s+(?:vetado|revogado|original)\b"
    r"|efic[áa]cia\s+suspensa)",
    re.I,
)


def _nota_valida(conteudo: str) -> bool:
    """Conteúdo entre parênteses (sem eles; o da nota truncada vai até o fim) é nota editorial?"""
    c = re.sub(r"\s+", " ", conteudo).strip()
    if _NOTA_SEM_REF_RE.match(c) or _NOTA_MARCADA_RE.match(c):
        return True
    return bool(_NOTA_PELA_RE.match(c) or _NOTA_IMEDIATA_RE.match(c) or _NOTA_INCLUIDO_SEM_PELA_RE.match(c))


def _grupos(t: str) -> list[tuple[int, int]]:
    """Grupos entre parênteses balanceados de `t` (início, fim exclusivo); o aberto no fim vai até len."""
    pilha: list[int] = []
    grupos: list[tuple[int, int]] = []
    for i, ch in enumerate(t):
        if ch == "(":
            pilha.append(i)
        elif ch == ")" and pilha:
            grupos.append((pilha.pop(), i + 1))
    if pilha:
        grupos.append((pilha[0], len(t)))  # truncada: do primeiro `(` aberto até o fim
    return sorted(grupos)


def _sem_notas_validas(t: str) -> str:
    """Remove, uma a uma, as notas editoriais válidas; o que sobra é o que precisa de avaliação."""
    mudou = True
    while mudou:
        mudou = False
        for ini, fim in _grupos(t):
            fechado = t[fim - 1] == ")" and _grupos_fechado(t, ini, fim)
            conteudo = t[ini + 1:fim - 1] if fechado else t[ini + 1:fim]
            if _nota_valida(conteudo):
                t = t[:ini] + " " + t[fim:]
                mudou = True
                break
    return t


def _grupos_fechado(t: str, ini: int, fim: int) -> bool:
    prof = 0
    for i in range(ini, fim):
        prof += (t[i] == "(") - (t[i] == ")")
    return prof == 0


# Prefixo sem letra, dígito nem parêntese (aspas, travessões, colchetes, marcadores, espaços).
_VISIVEL_RE = re.compile(r"[^\s\u00ad\u200b-\u200f\u2060\ufeff]")
_ABRE_ASPAS_RE = re.compile(r"^[^\w(]+")


def _ressalva_entre_parenteses_solta(ctx: _Ctx, text: str) -> bool:
    """Parágrafo que COMEÇA por parêntese, adjacente a dispositivo sem pontuação final (#103).

    Depois de qualquer prefixo sem letra nem dígito (aspas, travessões, colchetes, espaços), o parágrafo que começa por parêntese não pode ser juntado
    com segurança ao dispositivo (ressalva, com ou sem texto, letra, dígito ou pontuação depois do
    fechamento) e o dispositivo recebe a marca, salvo se o parágrafo for formado SÓ por notas
    editoriais válidas (nada sobra além de pontuação). Marcar em excesso é aceitável; nada é juntado."""
    inicio = _ABRE_ASPAS_RE.sub("", text)
    if not inicio.startswith("("):
        return False
    # Só notas editoriais válidas (nada sobra além de pontuação/aspas): nota pura, sem marca.
    if not re.search(r"\w", _sem_notas_validas(inicio)):
        return False
    if not ctx.last_device_path:
        return False
    prov = ctx.provisions.get(ctx.last_device_path)
    if not prov or not prov.redactions:
        return False
    vigentes = [r for r in prov.redactions if not r.struck]
    ultima = (vigentes or prov.redactions)[-1].text.strip()
    return bool(ultima) and not _PONTUACAO_FINAL.search(ultima)


def _append_continuation(ctx: _Ctx, text: str, full_chunk: str) -> bool:
    """Agrega parágrafo sem rótulo ao dispositivo anterior, estendendo o span.

    Retorna True se o parágrafo foi consumido (continuação, editorial ou incerto).
    """
    if not ctx.last_device_path:
        return False
    kind = _classify_unlabeled_paragraph(text)
    if kind == "skip":
        return False
    if kind == "editorial":
        _record_editorial(ctx, text, full_chunk, uncertain=False)
        return True
    if kind == "uncertain":
        _record_editorial(ctx, text, full_chunk, uncertain=True)
        return True
    # continuation
    prov = ctx.provisions.get(ctx.last_device_path)
    if not prov or not prov.redactions:
        return False
    target = None
    for red in reversed(prov.redactions):
        if not red.struck:
            target = red
            break
    if target is None:
        target = prov.redactions[-1]
    _marcar_texto_alheio(ctx, prov.path, full_chunk)
    start = ctx.doc_len
    ctx.doc_parts.append(full_chunk)
    ctx.doc_len += len(full_chunk)
    ctx.doc_parts.append("\n")
    ctx.doc_len += 1
    end = start + len(full_chunk)
    extra = _normalize_ws(text)
    if extra:
        target.text = _normalize_ws(f"{target.text} {extra}")
        chave = (prov.path, target.order)
        ctx.textos_legados[chave] = _normalize_ws(
            f"{ctx.textos_legados[chave]} {_texto_sem_notas_legadas(full_chunk)}"
        )
    target.span = (target.span[0], end)
    return True


class _NamespaceInerte(HTMLParser):
    """Localiza PI inerte no original, antes de a libxml2 perder seu tipo.

    HTML5 representa <?...> como comentário; aceitar esse conteúdo no DOM
    liberaria também um comentário real <!--?xml:namespace ...-->.
    O analisador léxico distingue instrução, comentário e atributo no original.
    """

    def __init__(self, source: str):
        super().__init__(convert_charrefs=False)
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.spans: list[tuple[int, int]] = []

    def handle_pi(self, data: str) -> None:
        if re.match(r"xml:namespace(?:[ \t\r\n\f]|\?\Z|\Z)", data):
            line, col = self.getpos()
            start = self.starts[line - 1] + col
            self.spans.append((start, start + len(data) + 3))


def _normalizar_namespace_inerte(source: str) -> str:
    if "<?xml:namespace" not in source:
        return source
    scanner = _NamespaceInerte(source)
    try:
        scanner.feed(source)
        scanner.close()
    except AssertionError:
        # Python 3.11 rejeita certas declarações HTML malformadas. Sem análise
        # léxica completa, não se concede inércia a nenhuma parte da entrada.
        return source
    parts = []
    pos = 0
    for start, end in scanner.spans:
        parts.extend((source[pos:start], "<!---->"))
        pos = end
    parts.append(source[pos:])
    return "".join(parts)


def _comentario_inerte(node, conteudo: str) -> bool:
    return (
        (node.tag is etree.ProcessingInstruction and node.target == "xml:namespace")
        or conteudo in {"", "StartFragment", "EndFragment"}
        or re.fullmatch(r"\[if\s[^\]<>]*\]|\[endif\]", conteudo) is not None
    )


def _conteudos_comentarios(el) -> list[str]:
    """Somente comentários e instruções do bloco; conteúdo nunca vira texto."""
    conteudos = []
    for node in el.iter():
        if node.tag not in (etree.Comment, etree.ProcessingInstruction):
            continue
        texto = node.text or ""
        if node.tag is etree.ProcessingInstruction:
            texto = node.target + " " + texto
        conteudo = " ".join(texto.split())
        if not _comentario_inerte(node, conteudo):
            conteudos.append(conteudo)
    return conteudos


def _alvos_comentarios(ctx: _Ctx) -> set[str]:
    path = ctx.last_device_path or ctx.ali_path or ctx.inc_path or ctx.par_path or ctx.art_path
    alvos = {path} if path else set()
    if ctx.in_quote and ctx.quote_host_path:
        alvos.add(ctx.quote_host_path)
    return alvos


def _marcar_comentarios(ctx: _Ctx, conteudos: list[str], antes: set[str]) -> None:
    if not conteudos:
        return
    alvos = antes | _alvos_comentarios(ctx)
    existentes = {(i.code, i.path, i.detail) for i in ctx.issues}
    for conteudo in conteudos:
        for path in sorted(alvos) if alvos else [None]:
            detail = "comentario_html: " + conteudo[:120]
            chave = ("UNCERTAIN_CONTINUATION", path, detail)
            if chave not in existentes:
                ctx.issues.append(Issue(*chave, blocking_scope="provision" if path else None))
                existentes.add(chave)


def parse_html_devices(
    html_text: str,
    *,
    base_url: str | None = None,
    collect_orphans: bool = True,
    restricoes_planalto: bool = False,
    max_input_bytes: int = DEFAULT_MAX_INPUT_BYTES,
    max_nesting: int = DEFAULT_MAX_NESTING,
) -> tuple[
    str,
    str | None,
    str,
    list[Provision],
    list[Issue],
    list[QuotedAmendment],
    list[EditorialBlock],
]:
    """Parseia HTML em título, ementa, texto, provisions, issues, emendas e editoriais."""
    early_issues: list[Issue] = []
    raw_size = len(html_text.encode("utf-8", errors="surrogateescape"))
    if raw_size > max_input_bytes:
        early_issues.append(
            Issue(
                "TRUNCATED",
                None,
                f"entrada {raw_size} bytes excede max_input_bytes={max_input_bytes}",
                blocking_scope="document",
            )
        )
        return "", None, "", [], early_issues, [], []

    html_text = _ORDINAL_SUP.sub(r"\1o", html_text)
    # lxml recusa str com `<?xml encoding?>`; a codificação já foi decidida antes (FIX17, como `arvore_html`).
    html_text = re.sub(r"^﻿?\s*<\?xml[^>]*\?>", "", html_text)
    # HTMLParser: huge_tree/no_network (resolve_entities só existe no XMLParser).
    # 0096: leitura idêntica em qualquer libxml2 (referências de 128 a 159 e fechamentos de body/html soltos).
    html_text = normalizar_para_lxml(html_text)
    html_text = _normalizar_namespace_inerte(html_text)
    parser = etree.HTMLParser(huge_tree=False, no_network=True, recover=True)
    root = lhtml.fromstring(html_text, parser=parser)
    depth = _max_element_depth(root)
    if depth > max_nesting:
        early_issues.append(
            Issue(
                "TRUNCATED",
                None,
                f"profundidade {depth} excede max_nesting={max_nesting}",
                blocking_scope="document",
            )
        )
        return "", None, "", [], early_issues, [], []

    paragraphs = root.xpath("//p")
    title, ementa = extract_title_ementa(paragraphs)
    # Planalto às vezes quebra <p> com </font> órfão: "Art 9º" fica em
    # //body/font fora de qualquer <p>. Inclui esses blocos na ordem do documento.
    blocks, merged_by_id, fronteira_ids = _iter_device_blocks(root, base_url)
    ctx = _Ctx()
    ctx.issues.extend(early_issues)
    ctx.planalto = restricoes_planalto
    prev_in_bq = False
    restricoes = RestricoesPlanalto() if restricoes_planalto else None
    recuos_antes, _vivos = _textos_soltos_de_recuo(root, blocks) if restricoes else ({}, [])  # _vivos: ids estáveis

    comentarios_pendentes: list[str] = []
    alvos_antes: set[str] = set()
    for el in blocks:
        # Descarrega após o bloco anterior, mesmo que ele tenha saído por qualquer continue.
        _marcar_comentarios(ctx, comentarios_pendentes, alvos_antes)
        alvos_antes = _alvos_comentarios(ctx)
        comentarios_pendentes = _conteudos_comentarios(el)
        if id(el) in merged_by_id:
            irma = _fonte_irma_seguinte(el)
            if irma is not None:
                comentarios_pendentes.extend(_conteudos_comentarios(irma))
        adjacente = ctx.proximo_adjacente
        for recuo, solto, profundidade in recuos_antes.get(id(el), ()):
            restricoes.ler_recuo(recuo, solto, profundidade)  # texto solto de <blockquote>, na sua posição
        if id(el) in fronteira_ids:
            ctx.proximo_adjacente = False
            trecho = _normalize_ws(paragraph_plain_text(el))[:160]
            ctx.issues.append(
                Issue(
                    "DISPOSITIVO_FORA_DA_ARVORE",
                    ctx.art_path,
                    trecho,
                    blocking_scope="provision" if ctx.art_path else None,
                )
            )
            continue  # o contexto segue; o artigo corrente fica ambíguo (leitura e negativa bloqueadas)
        merged = merged_by_id.get(id(el))
        full_plain = merged or paragraph_plain_text(el)
        if not full_plain:
            continue  # bloco vazio não desfaz a adjacência
        # Só texto visível desfaz a adjacência: comentário, marcador de colagem e
        # espaço invisível não contam, mesmo que full_plain não seja vazio.
        if merged or _VISIVEL_RE.search(_normalize_ws(_texto_em_linha(el))):
            ctx.proximo_adjacente = False
        if restricoes:
            # Nota depois dos dois-pontos (ex.: Produção de efeitos) não é
            # transcrição inline. Só a análise defensiva usa o texto sem notas.
            texto_restricoes, _ = extract_annotations_from_text(full_plain)
            # A máquina ampliada lê o parágrafo como a travessia dos recuos: <br> = espaço, comentário ignorado.
            if merged:
                irma = _fonte_irma_seguinte(el)
                ampliado = _normalize_ws(_texto_em_linha(el) + " " + (_texto_em_linha(irma) if irma is not None else ""))
            else:
                ampliado = _normalize_ws(_texto_em_linha(el))
            texto_ampliado, _ = extract_annotations_from_text(ampliado)
            ctx.restricoes = restricoes.ler(el, texto_restricoes or full_plain, texto_ampliado or ampliado)

        # #103 (só Planalto): marca ADICIONAL pura. Ressalva entre parênteses logo depois do
        # dispositivo sem pontuação final pode completar o texto dele; a regra só observa o bloco
        # (antes das heurísticas de título e caixa alta) e acrescenta UNCERTAIN_CONTINUATION ao
        # dispositivo anterior. Não há `continue`, nem mudança de redação, anotação ou caminho.
        # Detecção sem o texto de comentários HTML (`<!--StartFragment-->`), também ignorado
        # por `walk_text_parts`; esta regra não altera a redação servida.
        deteccao = full_plain if merged else _normalize_ws(_texto_em_linha(el))
        if (ctx.planalto and adjacente and not ctx.in_quote
                and _ressalva_entre_parenteses_solta(ctx, deteccao)):
            marca = Issue(
                "UNCERTAIN_CONTINUATION",
                ctx.last_device_path,
                full_plain[:160],
                blocking_scope="provision",
            )
            if not any((i.code, i.path, i.detail) == (marca.code, marca.path, marca.detail)
                       for i in ctx.issues):
                ctx.issues.append(marca)

        in_bq = _in_blockquote(el)
        # Fim estrutural do bloco de emenda: saiu do </blockquote>
        if ctx.in_quote and prev_in_bq and not in_bq:
            _exit_quote_mode(ctx)
        prev_in_bq = in_bq

        # Anexos / suplementos
        scope = annex_scope_from_heading(full_plain)
        # ADCT: só no corpo, depois do primeiro dispositivo (o sumário não abre escopo)
        if scope is None and ctx.provisions and not ctx.scope:
            scope = adct_scope_from_heading(full_plain)
        sup = supplement_scope_from_heading(full_plain)
        if scope or sup:
            if ctx.in_quote:
                _exit_quote_mode(ctx)
            if scope:
                ctx.scope = scope
            elif sup:
                ctx.scope = nest_supplement_scope(ctx.scope, sup)
            ctx.headings = [full_plain]
            ctx.art_path = None
            ctx.par_path = None
            ctx.inc_path = None
            ctx.ali_path = None
            ctx.last_device_path = None
            ctx.doc_parts.append(full_plain)
            ctx.doc_len += len(full_plain) + 1
            ctx.doc_parts.append("\n")
            continue

        if _HEADING_RE.match(full_plain) or (
            len(full_plain) < 80
            and full_plain == full_plain.upper()
            and not full_plain.startswith("ART")
            and not re.match(r"^[IVXLC]+\b", full_plain)
        ):
            if _HEADING_RE.match(full_plain) or (
                len(full_plain) < 60
                and not re.search(r"\d", full_plain)
                and full_plain.upper() == full_plain
            ):
                if ctx.in_quote and _HEADING_RE.match(full_plain):
                    # Capítulos citados dentro da emenda — mantém no texto da emenda
                    if ctx.quote_label:
                        ctx.quote_chunks.append(full_plain)
                    ctx.doc_parts.append(full_plain)
                    ctx.doc_len += len(full_plain) + 1
                    ctx.doc_parts.append("\n")
                    continue
                # TÍTULO / CAPÍTULO limpa alvo de anotação (esp. em anexo)
                if _HEADING_RE.match(full_plain):
                    ctx.last_device_path = None
                ctx.headings.append(full_plain)
                ctx.doc_parts.append(full_plain)
                ctx.doc_len += len(full_plain) + 1
                ctx.doc_parts.append("\n")
                continue

        mixed = None if merged else paragraph_mixed_strike(el)
        struck = paragraph_struck(el) if mixed is None else False
        if merged:
            cleaned, annotations = extract_annotations_from_text(full_plain)
            # Hrefs da fonte seguinte (onde costuma estar a nota)
            nxt = el.getnext()
            while nxt is not None and nxt.tag != "font":
                if nxt.tag == "p":
                    break
                nxt = nxt.getnext()
            if nxt is not None and nxt.tag == "font":
                _c2, anns2 = extract_annotations_from_element(nxt, base_url=base_url)
                for a in anns2:
                    if not any(x.kind == a.kind and x.raw == a.raw for x in annotations):
                        annotations.append(a)
        else:
            cleaned, annotations = extract_annotations_from_element(el, base_url=base_url)
        class_text = cleaned or full_plain
        kind = _classify_line(class_text)

        # Aspas tipográficas no início: dispositivo citado, nunca provision própria.
        # Retoma citação sob o último anfitrião de emenda (republicações com "Art.…").
        if (
            _starts_with_quote(full_plain)
            and kind is not None
            and not ctx.in_quote
            and ctx.last_amend_host
        ):
            ctx.in_quote = True
            ctx.quote_host_path = ctx.last_amend_host
            if ctx.last_amend_host in ctx.provisions:
                last = ctx.provisions[ctx.last_amend_host].redactions
                if last:
                    ctx.quote_target_ref = _extract_target_ref(last[-1].text)
            ctx.quote_label = None
            ctx.quote_chunks = []

        # Parágrafo só com anotação editorial → associa ao último dispositivo
        if kind is None and annotations and not cleaned:
            if _attach_annotations_to_last(ctx, annotations):
                ctx.doc_parts.append(full_plain)
                ctx.doc_len += len(full_plain) + 1
                ctx.doc_parts.append("\n")
                continue
            if collect_orphans:
                ctx.issues.append(
                    Issue(
                        "ORPHAN_ANNOTATION",
                        None,
                        full_plain[:160],
                    )
                )
            ctx.doc_parts.append(full_plain)
            ctx.doc_len += len(full_plain) + 1
            ctx.doc_parts.append("\n")
            continue

        # --- Modo citação de lei alterada ---
        if ctx.in_quote:
            closes_quote = bool(
                re.search(r'["\u201d\u201f»]\s*(?:\(NR\))?\s*$', full_plain)
                or re.search(r"\(NR\)\s*$", full_plain, re.I)
            )
            # VETADO só continua citação se ainda dentro de aspas/blockquote
            veto_in_quote = _is_veto_stub(full_plain) and (
                in_bq or _starts_with_quote(full_plain)
            )
            is_quoted = (
                _starts_with_quote(full_plain)
                or in_bq
                or veto_in_quote
                or closes_quote
                or (
                    kind is not None
                    and kind[0] != "art"
                    and ctx.quote_label is not None
                )
            )
            # Novo artigo da lei alteradora (fora de aspas/blockquote) encerra
            host_art = (
                kind is not None
                and kind[0] == "art"
                and not _starts_with_quote(full_plain)
                and not in_bq
            )
            if host_art:
                _exit_quote_mode(ctx)
                # cai no fluxo normal abaixo
            elif is_quoted or (kind is not None and ctx.quote_label):
                label = _quote_art_label(full_plain)
                if label:
                    _flush_quote(ctx)
                    ctx.quote_label = label
                    ctx.quote_chunks = [_strip_quotes(full_plain)]
                elif ctx.quote_label:
                    ctx.quote_chunks.append(_strip_quotes(full_plain))
                elif _starts_with_quote(full_plain) or veto_in_quote:
                    ctx.quote_label = _quote_art_label(full_plain) or "texto"
                    ctx.quote_chunks = [_strip_quotes(full_plain)]
                ctx.doc_parts.append(full_plain)
                ctx.doc_len += len(full_plain) + 1
                ctx.doc_parts.append("\n")
                if closes_quote:
                    _flush_quote(ctx)
                    if not in_bq:
                        _exit_quote_mode(ctx)
                continue
            else:
                # prosa / reticências dentro do bloco
                if ctx.quote_label and (
                    "..." in full_plain
                    or "…" in full_plain
                    or "(NR)" in full_plain
                    or in_bq
                ):
                    ctx.quote_chunks.append(_strip_quotes(full_plain))
                    if re.search(r"\(NR\)", full_plain, re.I):
                        _flush_quote(ctx)
                        if not in_bq:
                            _exit_quote_mode(ctx)
                    ctx.doc_parts.append(full_plain)
                    ctx.doc_len += len(full_plain) + 1
                    ctx.doc_parts.append("\n")
                    continue
                _exit_quote_mode(ctx)
                # e processa normalmente

        if kind is None and not annotations and _is_rubrica(el, full_plain):
            ctx.pending_rubrica = full_plain  # a última linha centrada antes do "Art." vale
            ctx.doc_parts.append(full_plain)
            ctx.doc_len += len(full_plain) + 1
            ctx.doc_parts.append("\n")
            continue

        if kind is None:
            # Continuação sem rótulo → agrega ao dispositivo anterior
            if cleaned and ctx.last_device_path and not annotations:
                if _append_continuation(ctx, cleaned, full_plain):
                    continue
            if cleaned and ctx.last_device_path and annotations:
                if _append_continuation(ctx, cleaned, full_plain):
                    _attach_annotations_to_last(ctx, annotations)
                    continue
            ctx.doc_parts.append(full_plain)
            ctx.doc_len += len(full_plain) + 1
            ctx.doc_parts.append("\n")
            continue

        dtype, info = kind
        rubrica, ctx.pending_rubrica = ctx.pending_rubrica, None
        rest = info.get("rest", "")
        body = rest
        if cleaned:
            k2 = _classify_line(cleaned)
            if k2 is not None:
                body = k2[1].get("rest", body)
        body = _normalize_ws(body)

        if dtype == "art":
            letter = info["letter"]
            num = info["num"]
            n = _art_num_int(num)
            path = _prefix(ctx, f"art{n}" + (f"-{letter}" if letter else ""))
            label = f"Art. {n}" + (f"-{letter}" if letter else "")
            ctx.art_path = path
            ctx.par_path = None
            ctx.inc_path = None
            ctx.ali_path = None
            if rubrica and not ctx.in_quote:
                prov_art = _ensure_prov(ctx, path, label)
                prov_art.rubrica = prov_art.rubrica or rubrica
            if mixed is not None:
                struck_txt, live_txt = mixed
                # Extrai corpo sem rótulo dos segmentos
                sk = _classify_line(struck_txt)
                lk = _classify_line(live_txt)
                s_body = _normalize_ws(sk[1]["rest"] if sk else struck_txt)
                l_body = _normalize_ws(lk[1]["rest"] if lk else live_txt)
                # Anotações vão na redação vigente
                s_clean, _ = extract_annotations_from_text(s_body)
                l_clean, l_anns = extract_annotations_from_text(l_body)
                anns = _reconciliar_anotacoes_mistas(annotations, l_anns)
                _append_redaction(ctx, path, label, s_clean, True, [], full_plain, corpo_legado=s_body)
                _append_redaction(ctx, path, label, l_clean or body, False, anns, full_plain, corpo_legado=l_body)
                ctx.issues.append(
                    Issue(
                        "MIXED_STRIKE",
                        path,
                        "parágrafo com segmentos riscados e não riscados",
                        blocking_scope="provision",
                    )
                )
            else:
                _append_redaction(ctx, path, label, body, struck, annotations, full_plain)
            # Dispara modo citação se o artigo hospeda redação de outra lei
            host_src = cleaned or full_plain
            if _AMEND_TRIGGER.search(host_src):
                ctx.in_quote = True
                ctx.quote_host_path = path
                ctx.last_amend_host = path
                ctx.quote_target_ref = _extract_target_ref(host_src)
                ctx.quote_label = None
                ctx.quote_chunks = []
            continue

        if dtype == "parunico":
            if not ctx.art_path:
                ctx.issues.append(Issue("UNPARSED_LABEL", None, full_plain[:120]))
                continue
            path = f"{ctx.art_path}.parunico"
            ctx.par_path = path
            ctx.inc_path = None
            ctx.ali_path = None
            if mixed is not None:
                _append_mixed(ctx, path, "Parágrafo único", mixed, annotations, full_plain)
            else:
                _append_redaction(
                    ctx, path, "Parágrafo único", body, struck, annotations, full_plain
                )
            continue

        if dtype == "par":
            if not ctx.art_path:
                ctx.issues.append(Issue("UNPARSED_LABEL", None, full_plain[:120]))
                continue
            letter = info["letter"]
            num = info["num"]
            seg = f"par{_art_num_int(num)}" + (f"-{letter}" if letter else "")
            path = f"{ctx.art_path}.{seg}"
            ctx.par_path = path
            ctx.inc_path = None
            ctx.ali_path = None
            label = f"§ {_art_num_int(num)}" + (f"-{letter}" if letter else "")
            if mixed is not None:
                _append_mixed(ctx, path, label, mixed, annotations, full_plain)
            else:
                _append_redaction(ctx, path, label, body, struck, annotations, full_plain)
            continue

        if dtype == "inc":
            parent = ctx.par_path or ctx.art_path
            if not parent:
                ctx.issues.append(Issue("UNPARSED_LABEL", None, full_plain[:120]))
                continue
            roman = info["roman"]
            letter = info["letter"]
            n = roman_to_int(roman)
            seg = f"inc{n}" + (f"-{letter}" if letter else "")
            base = re.sub(r"\.(inc|ali|item)[\w-]+$", "", parent)
            path = f"{base}.{seg}"
            ctx.inc_path = path
            ctx.ali_path = None
            label = f"Inciso {roman}" + (f"-{letter}" if letter else "")
            if mixed is not None:
                _append_mixed(ctx, path, label, mixed, annotations, full_plain)
            else:
                _append_redaction(ctx, path, label, body, struck, annotations, full_plain)
            continue

        if dtype == "ali":
            parent = ctx.inc_path or ctx.par_path or ctx.art_path
            if not parent:
                ctx.issues.append(Issue("UNPARSED_LABEL", None, full_plain[:120]))
                continue
            letter = info["letter"]
            base = re.sub(r"\.(ali|item)[\w-]+$", "", parent)
            path = f"{base}.ali-{letter}"
            ctx.ali_path = path
            label = f"Alínea {letter}"
            if mixed is not None:
                _append_mixed(ctx, path, label, mixed, annotations, full_plain)
            else:
                _append_redaction(ctx, path, label, body, struck, annotations, full_plain)
            continue

        if dtype == "item":
            parent = ctx.ali_path or ctx.inc_path
            if not parent:
                ctx.doc_parts.append(full_plain)
                ctx.doc_len += len(full_plain) + 1
                ctx.doc_parts.append("\n")
                continue
            num = info["num"]
            base = re.sub(r"\.item[\d]+(?:-[A-Z])?$", "", parent)
            path = f"{base}.item{int(num)}"
            label = f"Item {int(num)}"
            if mixed is not None:
                _append_mixed(ctx, path, label, mixed, annotations, full_plain)
            else:
                _append_redaction(ctx, path, label, body, struck, annotations, full_plain)
            continue

    _marcar_comentarios(ctx, comentarios_pendentes, alvos_antes)
    if ctx.in_quote:
        _exit_quote_mode(ctx)

    doc_text = "".join(ctx.doc_parts)
    provisions = list(ctx.provisions.values())
    # A redação está completa, inclusive notas associadas por nós posteriores.
    # Partição estável: o legado mantém sua ordem; A1–A4 exclusivas e A5 vão ao fim.
    for prov in provisions:
        for red in prov.redactions:
            red.annotations.sort(key=_anotacao_nova)
    ctx.issues.extend(_marcas_de_redacao(provisions, ctx.textos_legados))
    return (
        title,
        ementa,
        doc_text,
        provisions,
        ctx.issues,
        ctx.amendments,
        ctx.editorial_blocks,
    )


def _anotacao_exclusivamente_aditiva(ann: Annotation) -> bool:
    """Identifica A1–A4 sem reclassificar a nota também produzida pelo legado."""
    return (
        any(kind == ann.kind and pat.fullmatch(ann.raw) for kind, pat in _ADDITIVE_ANNOT_PATTERNS)
        and not any(kind == ann.kind and pat.fullmatch(ann.raw) for kind, pat in _ANNOT_PATTERNS)
    )


def _anotacao_nova(ann: Annotation) -> bool:
    return ann.kind in {"nota_sem_fecho", "nota_truncada"} or _anotacao_exclusivamente_aditiva(ann)


def _reconciliar_anotacoes_mistas(
    completas: list[Annotation], vivas: list[Annotation],
) -> list[Annotation]:
    """R7: mantém a escolha legada P/V e acrescenta apenas as notas novas."""
    base = [a for a in completas if not _anotacao_nova(a)]
    if not base:
        base = [a for a in vivas if not _anotacao_nova(a)]
    resultado = list(base)
    vistos = {(a.kind, a.raw) for a in resultado}
    for ann in [*completas, *vivas]:
        chave = (ann.kind, ann.raw)
        if _anotacao_nova(ann) and chave not in vistos:
            resultado.append(ann)
            vistos.add(chave)
    return resultado


def _texto_sem_notas_legadas(original: str) -> str:
    """Texto anterior a A1–A5, apenas para conservar as marcas da main (I1c)."""
    texto = original
    for _, pat in _ANNOT_PATTERNS:
        for match in pat.finditer(original):
            texto = texto.replace(match.group(0), " ")
    return _normalize_ws(texto)


def _marcas_de_redacao(
    provisions: list, textos_legados: dict[tuple[str, int], str] | None = None,
) -> list[Issue]:
    """Redação vigente que não pode ser servida (0094, achados 1 e 8 do colega); nunca corrige o texto."""
    marcas = []
    for prov in provisions:
        if prov.ambiguous or not prov.redactions:
            continue
        vigente = next((r for r in reversed(prov.redactions) if not r.struck and not r.superseded_without_strike), None)
        if vigente is None:
            continue
        texto_legado = (textos_legados or {}).get((prov.path, vigente.order), vigente.text)
        marca_legada = _NOTA_EDITORIAL_TRUNCADA.search(texto_legado)
        detalhe = vigente.text[-80:]
        if marca_legada and not re.search(r"\b\d{4}\s*$", marca_legada.group(0)):
            detalhe = texto_legado[-80:]
            marcas.append(Issue("NOTA_EDITORIAL_TRUNCADA", prov.path, detalhe, blocking_scope="provision"))
        notas = {a.kind for a in vigente.annotations}
        if (not vigente.text.strip() and any(r.struck for r in prov.redactions)
                and not notas & {"revogado", "veto"}):
            # Texto novo perdido (</font> órfão tirou o fim do <p>): a redação viva vazia não é a vigente.
            marcas.append(Issue("REDACAO_VIVA_VAZIA", prov.path, "redação viva vazia depois de redação riscada",
                                blocking_scope="provision"))
        elif "nota_truncada" in notas or _NOTA_EDITORIAL_TRUNCADA.search(vigente.text):
            # A5 cortada nasce da anotação; abertura fora de A5 fica no texto e bloqueia,
            # mesmo terminando em ano. nota_sem_fecho não traz sinal temporal (Task 3.7b).
            marca = Issue("NOTA_EDITORIAL_TRUNCADA", prov.path, detalhe, blocking_scope="provision")
            if marca not in marcas:
                marcas.append(marca)
    return marcas


def _append_mixed(
    ctx: _Ctx,
    path: str,
    label: str,
    mixed: tuple[str, str],
    annotations: list[Annotation],
    full_plain: str,
) -> None:
    struck_txt, live_txt = mixed
    sk = _classify_line(struck_txt)
    lk = _classify_line(live_txt)
    s_body = _normalize_ws(sk[1].get("rest", struck_txt) if sk else struck_txt)
    l_body = _normalize_ws(lk[1].get("rest", live_txt) if lk else live_txt)
    s_clean, _ = extract_annotations_from_text(s_body)
    l_clean, l_anns = extract_annotations_from_text(l_body)
    anns = _reconciliar_anotacoes_mistas(annotations, l_anns)
    _append_redaction(ctx, path, label, s_clean, True, [], full_plain, corpo_legado=s_body)
    _append_redaction(ctx, path, label, l_clean, False, anns, full_plain, corpo_legado=l_body)
    ctx.issues.append(
        Issue(
            "MIXED_STRIKE",
            path,
            "parágrafo com segmentos riscados e não riscados",
            blocking_scope="provision",
        )
    )
