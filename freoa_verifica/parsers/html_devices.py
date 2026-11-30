"""Extração de dispositivos a partir de HTML genérico (Planalto / BCB)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from lxml import etree
from lxml import html as lhtml

from freoa_verifica.texto_resposta import codec_html_declarado
from freoa_verifica.parsers.html_paridade import normalizar_para_lxml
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
    int_to_roman,
    nest_supplement_scope,
    roman_to_int,
    supplement_scope_from_heading,
)

PARSER_VERSION = "1.2.6"  # 1.2.6: leitura idêntica em qualquer libxml2 (decisão 0096). 1.2.5: marcas defensivas da decisão 0094 (artigo em link de outro ato, redação viva vazia
# depois de riscada, nota editorial truncada); 1.2.4: fonte órfã sob o body (decisão 0091). Sobre a 1.2.6, sem mudar o número, esta versão do leitor acrescenta
# cautelas defensivas, fecho do ato, pena e rubrica, inciso entre vizinhos, normalização do portal novo e situação do ato.
# Nos comentários abaixo, "leitura anterior" é a do leitor 1.2.6 do upstream, sem essas regras.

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
    if el.text:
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

    for kind, pat in _ANNOT_PATTERNS:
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
            cleaned = cleaned.replace(m.group(0), " ")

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
    for kind, pat in _ANNOT_PATTERNS:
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
            cleaned = cleaned.replace(m.group(0), " ")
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
    # (índice do bloco, caminho, apto a vizinho) do último inciso lido no fluxo normal
    inc_bloco: tuple[int, str, bool] | None = None
    # bloco_atual: int = -1  # índice do bloco em leitura
    dispositivo_bloco: tuple[int, str] | None = None  # (índice do bloco, caminho) do último dispositivo rotulado lido no fluxo normal
    pena_bloco: tuple[int, str, bool] | None = None  # (índice do bloco, caminho do dono, linha terminada) da última linha de pena lida
    penas: dict[tuple[str, int, str], str] = field(default_factory=dict)  # (caminho, ordem da redação, rótulo) -> linha já anexada
    nao_proprio: list[bool] = field(default_factory=list)  # por bloco: não é comprovadamente do próprio ato (`_blocos_nao_proprios`)
    depois_do_fecho: bool = False  # já houve fecho neste corpo: dispositivo rotulado daqui em diante é de texto anexo
    bloco_do_caminho: dict[str, int] = field(default_factory=dict)  # caminho -> índice do bloco que abriu a redação mais recente dele
    perfis: dict[tuple[str, int, str], tuple[str, int]] = field(default_factory=dict)  # enumeração -> perfil (`_perfil_da_enumeracao`)
    continuacoes: list[dict] = field(default_factory=list)  # continuações anexadas ao último dispositivo desde o bloco rotulado dele
    liberados: set[str] = field(default_factory=set)  # dispositivos de que uma destas regras tirou (ou deixou de pôr) marca
    fecho_dispositivo: str | None = None  # último dispositivo antes do fecho em curso
    blocos_do_caminho: dict[str, list[int]] = field(default_factory=dict)  # todos os blocos que deram redação ao caminho
    ultimo_item_de_pena_comum: set[str] = field(default_factory=set)  # item cujo dois-pontos final anuncia a pena levada a quem abriu a enumeração
    ordem: object = None  # _OrdemDoDocumento
    # blocos de OUTRO <p> que o leitor juntou ao texto de uma redação sem regra que prove a junção (a continuação que a leitura anterior
    # anexa em silêncio; o rótulo em fonte órfã mesclado com a fonte seguinte): id(redação) -> início, no texto extraído, de cada bloco
    juntas_nao_provadas: dict[int, list[int]] = field(default_factory=dict)
    blocos_fonte: list = field(default_factory=list)  # os blocos do documento, na ordem da leitura
    blocos_mesclados: set[int] = field(default_factory=set)  # índices dos blocos cujo texto veio de dois elementos (fonte órfã mesclada)
    caminhos_nao_proprios: set[str] = field(default_factory=set)  # caminhos com redação vinda de bloco que não é comprovadamente do ato
    fecho_ate: int = -1  # índice (exclusivo) até onde vai o fecho do ato aberto
    dispositivo_adiante: int = -1  # índice de um bloco que abre dispositivo: âncora de fecho antes dele não abre fecho
    abertos_por_aspas: set[str] = field(default_factory=set)  # dispositivos cujo bloco abre aspas (texto citado lido fora do modo citação)
    ato_de_vigencia_temporaria: bool = False  # algum dispositivo do corpo fixa prazo ou termo final para o PRÓPRIO ato
    ato_e_medida_provisoria: bool = False  # a epígrafe é de MEDIDA PROVISÓRIA (vigência provisória por natureza)
    ato_revogado_no_cabecalho: bool = False  # o cabeçalho da captura declara revogação do ato (`_ato_revogado_no_cabecalho`)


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


def _append_redaction(
    ctx: _Ctx,
    path: str,
    label: str,
    text: str,
    struck: bool,
    annotations: list[Annotation],
    full_chunk: str,
) -> None:
    start = ctx.doc_len
    ctx.doc_parts.append(full_chunk)
    ctx.doc_len += len(full_chunk)
    ctx.doc_parts.append("\n")
    ctx.doc_len += 1
    end = start + len(full_chunk)
    prov = _ensure_prov(ctx, path, label)
    order = len(prov.redactions)
    el = ctx.blocos_fonte[ctx.bloco_atual] if 0 <= ctx.bloco_atual < len(ctx.blocos_fonte) else None
    if el is not None and text and (corte := _ordinal_do_rotulo_no_texto(el, text)):
        text = text[corte:]  # "Art. 3</span> <sup>o</sup> Este ...", "§ 1.º Se ...": o ordinal é do rótulo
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
    ctx.dispositivo_bloco = (ctx.bloco_atual, path)
    ctx.bloco_do_caminho[path] = ctx.bloco_atual
    ctx.blocos_do_caminho.setdefault(path, []).append(ctx.bloco_atual)
    if ctx.bloco_atual in ctx.blocos_mesclados:
        ctx.juntas_nao_provadas.setdefault(id(prov.redactions[-1]), []).append(start)
    ctx.continuacoes = []
    if ctx.depois_do_fecho or _starts_with_quote(full_chunk) or (0 <= ctx.bloco_atual < len(ctx.nao_proprio)
                                                                  and ctx.nao_proprio[ctx.bloco_atual]):
        ctx.caminhos_nao_proprios.add(path)
    if _starts_with_quote(full_chunk):
        ctx.abertos_por_aspas.add(path)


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
        if node.text:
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
# contexto, como no <p> equivalente.
# Preposição seguida de determinante referencial ("Da referida Lei", "Desse mesmo artigo"), de palavra com inicial
# maiúscula ("Da Lei", "DO DECRETO") ou de nome de ato: classe da remissão partida pelo markup. Caput começa por
# preposição + substantivo comum ("Em caso de", "Da decisão", "No prazo") e continua admitido.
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
    r"\((?:Reda[cç][aã]o\s+dada|Inclu[ií]d[oa]|Acrescid[oa]|Revogad[oa]|Vide|Renumerad[oa]|Vig[eê]ncia|Produ[cç][aã]o"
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

    Sem URL da obra conhecida, só o fragmento puro é a própria obra (0094)."""
    from urllib.parse import urljoin

    href = href.strip()
    if not href.split("#", 1)[0]:
        return True
    if not base_url:
        return False
    return _documento(urljoin(base_url, href)) == _documento(base_url)


# Rótulo romano de dispositivo SEM separador ("II processar e julgar ..."), em bloco sem rótulo reconhecido. O 1.2.4 não o
# lê como inciso: o texto é anexado ao dispositivo anterior (<p>) ou fica invisível e o filho vai para o inciso errado (<font> órfã). Não
# se cria caminho nem se move texto: o dispositivo receptor é marcado e a verificação nele devolve unknown.
_ROTULO_ROMANO_SEM_SEPARADOR = re.compile(r"\s*([IVXLCDM]{1,9})(?:-[A-Za-z])?\s+(?![-–—])\S")


def _rotulo_sem_separador(plain: str) -> bool:
    m = _ROTULO_ROMANO_SEM_SEPARADOR.match(plain or "")
    if not m:
        return False
    try:
        roman_to_int(m.group(1))
    except ValueError:
        return False
    return True


def _receptor_do_bloco_sem_rotulo(ctx) -> str | None:
    """Dispositivo que receberia um bloco sem rótulo: o inciso, o parágrafo ou o artigo corrente (o mais interno que contém os filhos)."""
    return ctx.inc_path or ctx.par_path or ctx.art_path


# inciso de rótulo sem separador ENTRE dois incisos de rótulo regular ("I - ...", "II processar ...", "III - ..."; CF
# art. 52). O bloco só é lido como o inciso N quando a própria fonte corrobora a posição pelos dois lados: o bloco de texto imediatamente
# anterior é o inciso N-1 e o imediatamente seguinte é o inciso N+1, ambos com rótulo regular. Fora disso vale a marca de rótulo sem separador (`ROTULO_SEM_SEPARADOR`).
_ROMANO_E_MINUSCULA = re.compile(r"\s*([IVXLCDM]{1,9})\s+(?=[a-zà-öø-ÿ])")  # "II processar": numeral, espaço e palavra em minúscula
_ITEM_FECHADO = re.compile(r"[;:.](?:\s+(?:e|ou))?\s*$")  # o inciso anterior terminou (";", ":", ".", "; e", "; ou"): não é frase partida
_QUADRO = frozenset({"td", "th", "table", "form"})


def _dentro_de_quadro(el) -> bool:
    pai = el.getparent()
    while pai is not None:
        if isinstance(pai.tag, str) and pai.tag.lower() in _QUADRO:
            return True
        pai = pai.getparent()
    return False


def _numero_de_inciso_regular(kind) -> int | None:
    """N do rótulo de inciso regular ("III - "), sem letra ("III-A") e em forma canônica; None para qualquer outra coisa."""
    if not kind or kind[0] != "inc" or kind[1].get("letter"):
        return None
    romano = kind[1]["roman"]
    try:
        n = roman_to_int(romano)
    except ValueError:
        return None
    return n if int_to_roman(n) == romano else None


def _vizinho_regular(el, full_plain: str, merged: str | None) -> bool:
    """Bloco que pode servir de vizinho rotulado: um <p> comum, fora de quadro/formulário, que não abre aspas nem foi montado de fonte órfã."""
    return el.tag == "p" and not merged and not _starts_with_quote(full_plain) and not _dentro_de_quadro(el)


def _inciso_entre_vizinhos(ctx, blocks: list, idx: int, anterior: int, cleaned: str, full_plain: str, merged_by_id: dict[int, str],
                           fronteira_ids: set[int], base_url: str | None) -> tuple[int, str] | None:
    """(N, corpo) se o bloco sem rótulo `blocks[idx]` é o inciso N entre o inciso N-1 e o inciso N+1 de rótulo regular; senão None.

    Condições, todas da própria fonte:
    - o texto do bloco (com e sem as notas editoriais) abre com o numeral romano canônico N >= 2, espaço e palavra em minúscula, e não
      traz um segundo dispositivo;
    - o bloco de texto imediatamente anterior (`anterior`) foi lido, no fluxo normal, como o inciso N-1 do mesmo pai, com rótulo regular
      e texto terminado (`ctx.inc_bloco`); o inciso N ainda não existe nesse pai;
    - o bloco de texto imediatamente seguinte é o inciso N+1 com rótulo regular;
    - os três são <p> comuns (fora de quadro, formulário e fonte órfã, sem aspas de abertura) e o artigo não hospeda texto citado.
    """
    el = blocks[idx]
    achado = _ROMANO_E_MINUSCULA.match(cleaned or "")
    bruto = _ROMANO_E_MINUSCULA.match(full_plain)  # também antes de tirar as notas: "X (Revogado ...) e ..." não abre com palavra
    if not achado or not bruto or bruto.group(1) != achado.group(1) or not _vizinho_regular(el, full_plain, merged_by_id.get(id(el))):
        return None
    if _revogacao_na_fonte_impede_a_regra(ctx, blocks, [ctx.art_path, ctx.inc_path], (idx, anterior)):
        return None
    romano = achado.group(1)
    try:
        n = roman_to_int(romano)
    except ValueError:
        return None
    corpo = _normalize_ws(cleaned[achado.end():])
    if n < 2 or int_to_roman(n) != romano or not corpo or _SEGUNDO_DISPOSITIVO.search(cleaned):
        return None
    pai = ctx.par_path or ctx.art_path
    if not pai or ctx.inc_bloco is None or ctx.inc_bloco != (anterior, ctx.inc_path, True) or ctx.last_device_path != ctx.inc_path:
        return None
    base = re.sub(r"\.(inc|ali|item)[\w-]+$", "", pai)
    if ctx.inc_path != f"{base}.inc{n - 1}" or f"{base}.inc{n}" in ctx.provisions:
        return None
    if not _trecho_do_proprio_ato(ctx, idx, full_plain) or ctx.nao_proprio[anterior]:
        return None  # artigo que hospeda citação de outra lei, ou trecho que não é comprovadamente do ato
    for seguinte in blocks[idx + 1:]:
        texto = merged_by_id.get(id(seguinte)) or paragraph_plain_text(seguinte)
        if not texto:
            continue
        if id(seguinte) in fronteira_ids or not _vizinho_regular(seguinte, texto, merged_by_id.get(id(seguinte))):
            return None
        if annex_scope_from_heading(texto) or supplement_scope_from_heading(texto) or _HEADING_RE.match(texto):
            return None
        limpo, _notas = extract_annotations_from_element(seguinte, base_url=base_url)
        return (n, corpo) if _numero_de_inciso_regular(_classify_line(limpo or texto)) == n + 1 else None
    return None


# fecho do ato, linha de pena e rubrica deixam de ser "continuação incerta". Princípio:
# uma regra só tira a marca de um dispositivo quando o texto que fica é COMPROVADAMENTE dele. Onde não dá para provar, nada muda (o
# dispositivo segue como na leitura anterior). Quatro provas: o dispositivo é do próprio ato (0), o fecho começa onde o texto dele acaba (1),
# a linha de pena tem dono certo (2), a rubrica vem depois de texto terminado (3).

# --- 0. O que é do próprio ato -----------------------------------------------------------------------------------------------------
# Texto de OUTRA lei transcrito pelo ato (reforma que traz dezenas de artigos, com ou sem aspas) às vezes é lido como dispositivo do ato
# (defeito anterior a estas regras). As regras novas não podem tirar marca ali. Um bloco NÃO é comprovadamente do ato quando:
# - está dentro de `div.alteracao` (marcação do portal para texto alterado) ou abre aspas;
# - pertence ao artigo que anuncia a alteração (do dispositivo que anuncia até o próximo artigo da numeração do ato);
# - vem depois de anúncio terminado em ":" cuja transcrição não está delimitada (o primeiro dispositivo seguinte é artigo sem aspas);
# - vem depois de anúncio de alteração cujo artigo seguinte não é o N+1 do artigo que anuncia (o que segue é numeração de outra lei);
# - vem depois da primeira quebra da numeração dos artigos do ato (volta; ou repete, logo depois de anúncio, sem rasura, letra ou nota
#   de redação; salto para a frente, parágrafo duplicado e um rótulo isolado fora de ordem são comuns em texto compilado e não contam),
#   desde o anúncio de alteração mais próximo antes da quebra, até o fim do trecho ou até a cauda em que a numeração do ato
#   comprovadamente recomeça (N+1 do artigo que anunciou, seguida até o fim);
# - está em corpo que não começa no art. 1º, ou cujo preâmbulo anuncia a nova redação ("dando-lhes a redação seguinte");
# - vem depois de um fecho já aberto no mesmo corpo (artigos de tratado, regulamento ou estatuto anexos sem cabeçalho de anexo).
_ANUNCIA_ALTERACAO = re.compile(
    r"passam?\s+a\s+vigorar\s+(?:com\b|acrescid|na\s+forma|nos\s+seguintes|assim\b|d[ao]\s+seguinte)"
    r"|passam?\s+a\s+(?:ter|ser|constituir)\s+(?:a|as|os?)\s+seguintes?|com\s+a\s+seguinte\s+reda[cç][aã]o"
    r"|com\s+as\s+seguintes\s+(?:altera[cç][oõ]es|modifica[cç][oõ]es|reda[cç][oõ]es)|ficam?\s+acrescid|vigorar\s+acrescid"
    r"|acrescid[oa]s?\s+d[eoa]s?\s+(?:seguintes?|arts?\b|§|par[aá]grafos?|incisos?|al[ií]neas?|dispositivos?|cap[ií]tulos?|se[cç][aãoõ])"
    r"|acrescent(?:e|em|a|am)-se|ficam?\s+(?:assim\s+)?(?:alterad|modificad|inclu[ií]d|inserid|substitu[ií]d|redigid|restabelecid)\w*"
    r"|\bd[êe]-se\b|\binclu(?:a|am)-se|\binsir(?:a|am)-se|\bsubstitu(?:a|am)-se",
    re.I)
# anúncio fora de dispositivo (preâmbulo de decreto antigo: "resolve modificar os artigos adiante mencionados, dando-lhes a redação seguinte")
_ANUNCIA_NO_PREAMBULO = re.compile(r"dando-(?:se-)?lhes?\s+(?:a\s+)?(?:seguinte\s+reda[cç][aã]o|reda[cç][aã]o\s+seguinte)"
                                   r"|passem\s+a\s+(?:vigorar|ter|ser)\b|(?:a|na)\s+reda[cç][aã]o\s+seguinte\s*:?\s*$", re.I)
_ROTULO_DE_ARTIGO_DO_ATO = re.compile(r"\s*A(?:rt|RT)")  # rótulo de artigo tem inicial maiúscula
_PODE_ABRIR_DISPOSITIVO = re.compile(r"\s*[\"“„«]?\s*(?:[Aa]rt|§|Par[aá]grafo|[IVXLCDM]+(?:[-–—][A-Za-z])?\s*[-–—]|[a-z]\)|\d+[.)])")
_NOTA_DE_REDACAO = re.compile(r"\(\s*(?:Reda[cç][aã]o\s+dada|Renumerad|Restabelecid|Vide\b)", re.I)


def _em_alteracao(el) -> bool:
    """Bloco dentro de `div.alteracao` (portal novo) ou de <blockquote>: texto de outra lei transcrito pelo ato."""
    pai = el.getparent()
    while pai is not None:
        if isinstance(pai.tag, str):
            tag = pai.tag.lower()
            if tag == "blockquote" or (tag == "div" and "alteracao" in (pai.get("class") or "").split()):
                return True
        pai = pai.getparent()
    return False


def _blocos_nao_proprios(blocks: list, textos: list[str], fronteira_ids: set[int]) -> list[bool]:
    """Para cada bloco: True se o dispositivo aberto nele, ou a linha sem rótulo que o segue, NÃO é comprovadamente do próprio ato."""
    nao = [False] * len(blocks)

    def fechar(inicio: int, fim: int, cadeia: list, anuncios: list, vazados: list, sem_aspas: list, preambulo: list) -> None:
        artigos = [i for i, *_ in cadeia]

        def ate_o_proximo_artigo(de: int) -> int:
            return next((a for a in artigos if a > de), fim)

        def retomada(primeiro: int, desde: list[int], quebra: int | None) -> int | None:
            """Bloco em que o texto do próprio ato comprovadamente recomeça depois da transcrição sem aspas: o artigo que anunciou é o N;
            a cauda da cadeia (seguida, de um em um, até o fim do trecho) começa no N+1 logo depois de um salto. A Lei 7.209/1984
            (art. 1º, arts. 1º a 120 do Código Penal, arts. 2º a 5º) recomeça no seu art. 2º; sem essa prova, vale até o fim."""
            if inicio == 0 and cadeia and ((cadeia[0][1] != 1 and not (cadeia[0][1] == 2 and art1_partido)) or preambulo):
                return None
            do_anuncio = max((k for k, (i, *_) in enumerate(cadeia) if i <= primeiro), default=None)
            if do_anuncio is None:
                return None
            k = len(cadeia) - 1
            while k > 0 and (cadeia[k][1] == cadeia[k - 1][1] + 1 or (cadeia[k][1] == cadeia[k - 1][1] and cadeia[k][2])):
                k -= 1
            cauda = cadeia[k][0]
            if (k <= do_anuncio or cadeia[k][1] != cadeia[do_anuncio][1] + 1 or cadeia[k][2] or any(d >= cauda for d in desde)
                    or (quebra is not None and cauda < quebra)):
                return None
            return cauda

        for h in anuncios + vazados:
            for i in range(h, ate_o_proximo_artigo(h)):
                nao[i] = True
        quebra, anterior, penultimo = None, None, None
        for i, n, letra, riscado, redacao in cadeia:
            if anterior is not None:
                # repetir o número só quebra a cadeia logo depois de anúncio (o artigo anunciado tem o número do que anuncia): texto
                # compilado repete o artigo em parágrafo duplicado, sem rasura nem nota (Lei 11.340/2006, art. 15), e isso não é transcrição
                repete = (n == anterior[0] and not (letra or riscado or anterior[1] or redacao)
                          and any(anterior[2] <= h < i for h in anuncios))
                # um rótulo isolado fora de ordem (erro de digitação da fonte: "... 67, 69, 68, 70 ...", Decreto-Lei 1.004/1969) não é
                # transcrição: sem ele a cadeia continua subindo, e não há anúncio no intervalo
                isolado = (penultimo is not None and penultimo[0] < n and not any(penultimo[1] <= h < i for h in anuncios))
                if (n < anterior[0] and not isolado) or repete:
                    quebra = i
                    break
                if n < anterior[0]:
                    anterior = (n, riscado, i)  # o rótulo fora de ordem sai da cadeia; o penúltimo continua sendo o anterior a ele
                    continue
            penultimo = (anterior[0], anterior[2]) if anterior is not None else None
            anterior = (n, riscado, i)
        desde = list(sem_aspas)
        if inicio == 0 and cadeia and ((cadeia[0][1] != 1 and not (cadeia[0][1] == 2 and art1_partido)) or preambulo):
            # corpo do ato que não começa no art. 1º, ou cujo preâmbulo já anuncia a nova redação: os "artigos" são os da norma alterada
            desde.append(min(preambulo + [cadeia[0][0]]))
        if quebra is not None:
            desde.append(max((h for h in anuncios if h < quebra), default=quebra))
        numero = {i: n for i, n, *_ in cadeia}
        for h in anuncios:  # o artigo que segue o do anúncio tem de ser o N+1 dele (ou o mesmo número: letra, nova redação)
            do_anuncio = max((a for a in artigos if a <= h), default=None)
            seguinte = next((a for a in artigos if a > h), None)
            if do_anuncio is not None and seguinte is not None and numero[seguinte] not in (numero[do_anuncio], numero[do_anuncio] + 1):
                desde.append(h)
        if desde:
            for i in range(min(desde), retomada(min(desde), desde, quebra) or fim):
                nao[i] = True

    inicio = 0
    cadeia: list = []
    anuncios: list[int] = []
    vazados: list[int] = []
    sem_aspas: list[int] = []
    preambulo: list[int] = []
    art1_partido = False  # "Art." num bloco e "1o Considera-se ..." no seguinte (Decreto-Lei 7.661/1945): o ato começa no art. 1º
    anterior_texto = ""
    pendente: int | None = None  # anúncio terminado em ":" à espera do primeiro dispositivo seguinte
    for idx, el in enumerate(blocks):
        texto = textos[idx]
        if not texto or id(el) in fronteira_ids:
            continue
        if annex_scope_from_heading(texto) or supplement_scope_from_heading(texto) or (cadeia and inicio == 0 and adct_scope_from_heading(texto)):
            fechar(inicio, idx, cadeia, anuncios, vazados, sem_aspas, preambulo)
            inicio, cadeia, anuncios, vazados, sem_aspas, preambulo, pendente = idx, [], [], [], [], [], None
            continue
        if not cadeia and anterior_texto.strip() in ("Art", "Art.", "Artigo") and re.match(r"\s*1\s*[ºo°]?\.?\s*[-–—.]?\s+\S", texto):
            art1_partido = True
        anterior_texto = texto
        citado = _em_alteracao(el)
        if citado:
            nao[idx] = True
        com_aspas = _starts_with_quote(texto)
        kind = _classify_line(texto) if _PODE_ABRIR_DISPOSITIVO.match(texto) else None
        if kind is None:
            if pendente is not None and (citado or com_aspas):
                pendente = None  # a transcrição anunciada está delimitada (aspas ou marcação do portal)
            if (inicio == 0 and not cadeia and not vazados and not citado and not com_aspas and len(texto) <= 800
                    and (_ANUNCIA_ALTERACAO.search(texto) or _ANUNCIA_NO_PREAMBULO.search(texto))):
                preambulo.append(idx)
            continue
        if pendente is not None:
            if kind[0] == "art" and not citado and not com_aspas:
                sem_aspas.append(pendente)
            pendente = None
        if kind[0] == "art":
            if citado or com_aspas or not _ROTULO_DE_ARTIGO_DO_ATO.match(texto):
                vazados.append(idx)  # transcrito, ou linha partida que começa por "art. 1o a art. 47-A da Lei..." (não é rótulo do ato)
                continue
            try:
                n = _art_num_int(kind[1]["num"])
            except ValueError:
                vazados.append(idx)
                continue
            cadeia.append((idx, n, kind[1].get("letter"), paragraph_struck(el) or paragraph_mixed_strike(el) is not None,
                           bool(_NOTA_DE_REDACAO.search(texto))))
        if not citado and not com_aspas and _ANUNCIA_ALTERACAO.search(texto):
            anuncios.append(idx)
            if texto.rstrip().endswith(":"):
                pendente = idx
    fechar(inicio, len(blocks), cadeia, anuncios, vazados, sem_aspas, preambulo)
    return nao


_MARCA_DE_CITACAO = re.compile(r"[\"“”„«»]|\(NR\)")


def _trecho_do_proprio_ato(ctx, idx: int, full_plain: str) -> bool:
    """O bloco `idx` (e o dispositivo a que ele se liga) é comprovadamente do próprio ato: ver o comentário do item 0."""
    return not (ctx.nao_proprio[idx] or ctx.depois_do_fecho or (ctx.art_path or "") in ctx.abertos_por_aspas
                or (ctx.last_device_path or "") in ctx.abertos_por_aspas or _MARCA_DE_CITACAO.search(full_plain))


# --- 1. Fecho do ato ---------------------------------------------------------------------------------------------------------------
# Depois do último dispositivo (do ato, ou do corpo antes de um anexo), a linha de local e data da promulgação, o aviso "Este texto não
# substitui o publicado ..." e o rodapé do portal abrem o fecho; dali até o fim (ou até o cabeçalho do anexo) nada é texto do último
# artigo. O fecho só abre se o texto do último dispositivo é só o do bloco rotulado dele (mais a linha de pena): continuação que o parser
# já anexou e que traz a fórmula da promulgação sai do texto; continuação anexada que não se identifica mantém tudo como estava.
_MES = r"(?i:janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|ag[oô]sto|setembro|outubro|novembro|dezembro)"
_DATA_POR_EXTENSO = rf"(?:em\s+)?\d{{1,2}}o?\.?\s+de\s+{_MES}\s+(?:de\s+)?\d{{4}}"
# data por extenso seguida do ano da Independência ou da República: "10 de janeiro de 2002; 181o da Independência e 114o da República"
_FORMULA_DA_PROMULGACAO = re.compile(
    rf"{_DATA_POR_EXTENSO}\s*[;,.:]?\s*\d{{1,3}}\s*\.?\s*[oaºª°]?\.?\s*(?:d[aeo]\s+)?(?i:[il]ndepend[êe]ncia|rep[úu]blica)")
# bloco que COMEÇA pelo local e pela fórmula (o resto da linha pode trazer as assinaturas: "... República. Senador RENAN CALHEIROS ...")
_FECHO_PROMULGACAO = re.compile(rf"[A-ZÀ-Ý][A-Za-zÀ-ÿ .,()/-]{{2,60}}?\s*,?\s*{_FORMULA_DA_PROMULGACAO.pattern}")
# "Senado Federal, em 22 de outubro de 1953." / "Brasília, 5 de outubro de 1988.": local em nomes próprios, vírgula, data, e mais nada
_LOCAL_E_DATA = rf"[A-ZÀ-Ý][A-Za-zÀ-ÿ.-]*(?:[ -](?:d[aeo]s?|e|[A-ZÀ-Ý][A-Za-zÀ-ÿ.-]*)){{0,5}}\s*,\s*{_DATA_POR_EXTENSO}"
_FECHO_LOCAL_E_DATA = re.compile(rf"{_LOCAL_E_DATA}\s*\.?")
# fórmula de execução dos decretos de 1889–1930, em linha própria entre o último artigo e a data: "O Ministro e Secretario de Estado dos
# Negocios da Justiça assim o faça executar." Só vale como âncora quando o bloco seguinte é, ele mesmo, âncora de fecho.
_FORMULA_DE_EXECUCAO = re.compile(r"(?:O|Os|A)\s+[A-ZÀ-Ý][^;:]{5,260}?\b(?:assim\s+)?o\s+(?:fa[çc]am?|tenham?)\s+"
                                  r"(?:entendido\s+e\s+(?:(?:o\s+)?fa[çc]am?\s+)?executar|executar|entendido)\s*\.?")
_FECHO_DOU = re.compile(r"Este texto n[ãa]o substitui o (?:original )?publicado\b")


_CLASSES_DE_FECHO = frozenset({"data-assinatura", "assinatura", "dou"})  # classes com que o portal novo marca o fecho do ato


def _fecho_segundo_o_portal(el) -> bool:
    return bool(_CLASSES_DE_FECHO & set((el.get("class") or "").split()))


# --- Nenhuma regra tira a marca de texto que a fonte dá como revogado -----------------------------------------------------
# O leitor lê como vigente o `<p>` dentro de `<del>` de ANCESTRAL (a rasura só se vê quando o `<p>` ou um descendente é o elemento
# riscado: `walk_text_parts`), e a fachada não rebaixa a obra federal (a situação cadastral só existe para CVM, BCB, CMN e CADLEM). Marcar a
# redação como riscada mudaria o texto servido de todos os atos lidos (as regras só restringem), então as regras de fecho, pena, rubrica e inciso entre
# vizinhos apenas NÃO agem: o dispositivo fica exatamente como na leitura anterior.
_NOTA_DE_REVOGACAO = re.compile(  # todo encerramento ou ineficácia do ATO declarado na nota do cabeçalho, não só a revogação
    r"R\s?evogad|Cassad|Caduc|Derrogad|Vig\s?[êe]ncia\s+(?:encerrad|exaurid|esgotad|suspens)|Suspens|Encerramento\s+de\s+vig[êe]ncia|"
    r"Prazo\s+de\s+vig\s?[êe]ncia\s+(?:encerrad|exaurid|esgotad)|Sem\s+efic[áa]cia|Perda\s+de\s+efic[áa]cia|Rejeitad|Prejudicad|"
    r"Insubsistent|Arquivad|(?:Tornad|Declarad)[oa]\s+sem\s+efeito|Sem\s+efeito\b|Declarad[oa]\s+inconstitucional|"
    r"Execu[çc][ãa]o\s+suspensa", re.I)  # "Convertida na Lei", "Texto compilado", "Vide ..." não contam


# O último dispositivo que fixa termo final de vigência ("vigorará até 31 de dezembro de 2021") não libera o fecho, mesmo que a
# data já tenha passado (conservador): o ato pode já ter acabado e a fachada o serviria como vigente.
_TERMO_FINAL_DE_VIGENCIA = re.compile(
    r"(?:\bvig\w*|\befeitos?)\b[^.;]{0,100}?\bat[ée]\b|\bvig[êe]ncia\s+(?:de|por)\s+(?:\d|\w+\s+(?:anos?|mes(?:es)?|dias?)\b)|"
    r"\bpelo\s+prazo\s+de\b[^.;]{0,80}?(?:a\s+contar|contad)", re.I)


_PALAVRA_DE_SITUACAO = re.compile(
    r"revog|anul|nulo|nulidade|cassad|caduc|perempt|sust|rejeit|prejudic|insubsist|encerr|sem\s+efic|sem\s+efeito|perda|derrog|arquiv|"
    r"extint|exaur|esgot|ineficaz|cessa|inconstitucional|suspens|invalid|vedad|vetad[oa]\s+total", re.I)
_NOTA_NEUTRA = re.compile(  # catálogo restrito (fullmatch, minúsculas, números -> N, sem pontuação das pontas); o resto mantém a leitura anterior
    r"|".join([
        r"texto completo", r"notas e remiss[õo]es(?:\s+(?:e|v?ide.*))?", r"(?:t?e?x?t?o|exto|testo|teto)\s+(?:para|de|pra|par)?\s*im\w+", r"texto original|texto atualizado|texto compilado|texto consolidado",
        r"vig\s?[êe]ncia", r"regulamento|regulamenta[çc][ãa]o", r"produ[çc][ãa]o de efeitos?|produzindo efeitos?|efeitos? financeiros?|vig[êe]ncia e produ[çc][ãa]o de efeitos?",
        r"convers[ãa]o d[aoe] (?:medida provis[óo]ria|mpv?)(?: n[ºo°]?)? ?N(?:, de N)?",  # na SUCESSORA; "Convertida na Lei" e "Reeditada pela" (na MP de origem) NÃO são neutras
        r"reedi[çc][ãa]o d[aoe] medida provis[óo]ria.*", r"mensagem de veto", r"exposi[çc][ãa]o de motivos", r"promulga[çc][ãa]o(?: de)? partes? vetadas?",
        r"partes? mantidas? pelo congresso nacional", r"partes? vetadas?", r"v?ide.*", r"download para anexos?", r"renov\w+ (?:a )?concess[ãa]o.*",
        r"revigorad[ao].*", r"altera[çc][õo]es de anexos", r"prorroga[çc][ãa]o de prazo", r"ver mais", r"ocultar",  # rótulos do menu do portal
        r"(?:decreto|lei|lei complementar|decreto-lei|decreto lei|medida provis[óo]ria|mpv)(?: n[ºo°]?)? ?N(?:, ?(?:de )?N)?(?: de \w+ de N)?",
        r"n[ºo°]? ?N(?:, de N)?", r"regulamenta a lei.*", r"v", r"c", r"r", r"n", r"",
    ]), re.I)


# Remissão a ADPF ("Vide ADPF nº 130", Lei 5.250/1967, não recepcionada por inteiro) não é nota neutra — o efeito do julgamento
# sobre o ato só se conhece na decisão. Só ADPF: estender a ADI/ADC/STF devolveria à leitura anterior 276 dispositivos de leis em vigor (162 do Código
# de Trânsito, 32 da Lei 7.716/1989), onde a remissão é a UM dispositivo e não ao ato (medido nas fixtures e em amostra de atos).
_REMISSAO_JUDICIAL = re.compile(r"\badpf\b|argui[çc][ãa]o\s+de\s+descumprimento", re.I)


def _nota_do_cabecalho_neutra(texto: str) -> bool:
    if _REMISSAO_JUDICIAL.search(texto):
        return False
    n = re.sub(r"\s+", " ", re.sub(r"\d[\d.\-/]*", "N", texto.lower())).strip(" ().:;,-–")
    if n == "vigência" or n == "vig ência":
        return True
    return not _PALAVRA_DE_SITUACAO.search(n) and _NOTA_NEUTRA.fullmatch(n) is not None


def _unidades_antes_do_articulado(root, blocks: list, riscadas: list | None = None):
    """Todo texto e toda âncora de `<main>` que vêm ANTES do primeiro bloco do articulado ou do preâmbulo (listas, tabelas, parágrafos soltos,
    `div.notas`), menos a epígrafe e a ementa do próprio ato. None se o documento não tem `<main>` ou não tem esse bloco."""
    main = next(root.iter("main"), None)
    if main is None:
        return None
    fim = None
    for el in main.iter("p"):  # o primeiro parágrafo que não é epígrafe, ementa nem nota e não traz palavra de situação: o preâmbulo ou o articulado
        if any(isinstance(a.tag, str) and (set((a.get("class") or "").split()) & {"epigrafe", "ementa", "notas"}) for a in [el, *el.iterancestors()]):
            continue
        texto = " ".join(el.itertext()).strip()
        if texto and not _PALAVRA_DE_SITUACAO.search(texto) and not _nota_do_cabecalho_neutra(texto):
            fim = el
            break
    if fim is None:
        return None
    unidades: list[str] = []
    achou_aviso = [False]

    def anda(el) -> bool:
        if el is fim:
            return True
        if not isinstance(el.tag, str) or el.tag in ("script", "style"):
            return False
        if riscadas is not None and el.tag in ("del", "strike", "s"):
            riscadas.append("".join(el.itertext()))  # nota riscada no cabeçalho (o chamador decide o que fazer com ela)
        classes = set((el.get("class") or "").split())
        if "aviso-revogado" in classes:
            achou_aviso[0] = True
        if el.tag == "h1" and "epigrafe" in classes:
            return False
        if "ementa" in classes:
            # só o TEXTO da ementa fica fora; a navegação e as listas editoriais que o portal põe dentro dela são lidas
            # (Decreto 1.606/1995: `div.ementa > nav > ul > li > a` com "Revogado pelo Decreto nº 2.886, de 1998")
            tomados: list = []
            for sub in el.iter("nav", "ul", "ol", "menu", "table"):
                if not any(a in tomados for a in sub.iterancestors()):
                    tomados.append(sub)
                    anda(sub)
            return False
        if el.tag == "a" and not any(f is fim for f in el.iter()):
            unidades.append("".join(el.itertext()))
            return False
        if el.text:
            unidades.append(el.text)
        for filho in el:
            if anda(filho):
                return True
            if filho.tail:
                unidades.append(filho.tail)
        return False

    anda(main)
    return ["aviso-revogado"] if achou_aviso[0] else unidades


def _ato_revogado_no_cabecalho(root, blocks: list) -> bool:
    """Toda a área anterior ao articulado (não só `div.notas`; epígrafe e ementa fora) tem de ser NEUTRA, item a item,
    pelo catálogo `_NOTA_NEUTRA`; qualquer coisa não classificada, ou `.aviso-revogado` fora de comentário, mantém a leitura anterior. Sem `<main>`
    (layout antigo) vale só a caixa `div.notas`. A lista de encerramento (`_NOTA_DE_REVOGACAO`) é documentação e teste."""
    unidades = _unidades_antes_do_articulado(root, blocks)
    if unidades is not None:
        return not all(_nota_do_cabecalho_neutra(u) for u in unidades)
    for el in root.iter("div"):
        classes = set((el.get("class") or "").split())
        if "aviso-revogado" in classes:
            return True
        if "notas" in classes:
            itens = ["".join(a.itertext()) for a in el.iter("a")] + [t for t in el.xpath(".//text()[not(ancestor::a)]")]
            if not all(_nota_do_cabecalho_neutra(u) for u in itens):
                return True
    return False


# --- Cláusula de vigência temporária em QUALQUER dispositivo do corpo ---------------------------------------------------
# Um ato que se diz vigente até uma data, por um prazo ou durante um período já pode ter acabado; a fachada o serviria como vigente. Calculado UMA
# vez por documento; com a cláusula presente nenhuma destas regras tira marca (fica a leitura anterior). Na dúvida (duração cujo alcance exige
# interpretação) conta como temporária. Fora do âmbito: texto citado (aspas, alteração) e vigência só "na data de sua publicação / em <data> / após N dias".
_SUJEITO = r"(?:[êe]st[ae]|presente|d?nest[ae]|dest[ae])\s+(?:lei|decreto|medida|ato(?!\s+das\s+disposi)|portaria|resolu\w+|regulamento|norma)\w*(?:[\s-]+(?:lei|complementar|provis\w+))?"
_VIGOR = r"(?:\bvig\w*|\befeitos?)"
_DURACAO = (r"(?:\bat[ée]\b|\bdurante\b|\bpelo\s+prazo\b|\bpor\s+(?:\d+|\w+)\s+(?:\(\w+\)\s+)?(?:anos?|mes(?:es)?|dias?|semestres?|exerc[íi]cios?)\b|"
            r"\bper[íi]odo\b|\bprazo\s+de\s+[^.;]{0,30}?\b(?:anos?|mes(?:es)?)\b|\bde\s+\d{1,2}[º°o]?\s+de\s+\w+(?:\s+de)?\s+\d{4}\s+a\s+\d|"
            r"\bno\s+exerc[íi]cio\b|(?<!partir )(?<!partir de )\bde\s+(?:\d+|\w+)\s+(?:\(\w+\)\s+)?(?:anos?|mes(?:es)?)\b)")
# sujeito, depois a palavra de vigência, depois a duração, na mesma oração; ou a vigência/efeitos antes do sujeito ("Os efeitos desta Lei vigorarão até")
_NP = r"(?:[^.]|(?<=\d)\.(?=\d))"  # qualquer caractere que não feche a oração (o ponto de "R$ 1.600.000,00" não fecha)
_CONDICAO = r"(?:\benquanto\b|\bat[ée]\s+que\b|\bat[ée]\s+a\s+cessa[çc][ãa]o|\bdurante\s+a\s+vig[êe]ncia\s+d[oa]|\bsustad[oa]s?\b|\bcessar[ãa]o?\b)"  # duração por condição
_DURACAO_DO_ATO = re.compile(
    rf"{_SUJEITO}{_NP}{{0,160}}?{_CONDICAO}|{_CONDICAO}{_NP}{{0,160}}?{_SUJEITO}|"
    rf"{_SUJEITO}{_NP}{{0,160}}?{_VIGOR}\b{_NP}{{0,160}}?{_DURACAO}"
    rf"|{_VIGOR}\b{_NP}{{0,160}}?(?:{_SUJEITO}{_NP}{{0,160}}?{_DURACAO}|{_DURACAO}{_NP}{{0,160}}?{_SUJEITO})", re.I)
# o artigo de vigência SEM sujeito: depois do rótulo, o verbo de vigência abre a oração ("Art. 3º Vigorará até 31 de dezembro de 1990.")
_VIGENCIA_NO_ARTIGO = re.compile(rf"^\s*Art(?:igo)?\.?\s*\d+\S*\s*[-–—.]?\s*(?:vig\w+|ter[áa]\s+vig\w+|produzir\w*\s+efeitos?)\b[^.;]{{0,160}}?{_DURACAO}", re.I)


def _ato_de_vigencia_temporaria(blocks: list, textos: list[str], fronteira_ids: set[int]) -> bool:
    """Algum bloco do corpo, fora de texto citado, trata da duração ou do termo final do PRÓPRIO ato (sujeito "esta Lei", "este Decreto", "o
    disposto nesta Lei", ou o artigo de vigência sem sujeito) e não se reduz à entrada em vigor."""
    for el, texto in zip(blocks, textos):
        if not texto or id(el) in fronteira_ids or _in_blockquote(el) or _em_alteracao(el) or _starts_with_quote(texto):
            continue
        if _DURACAO_DO_ATO.search(texto) or _VIGENCIA_NO_ARTIGO.match(texto):
            return True
    return False


def _sob_rasura_de_ancestral(el) -> bool:
    """O bloco está dentro de `<del>`, `<s>`, `<strike>` ou estilo `line-through` de um ELEMENTO ANCESTRAL (ou é o próprio elemento riscado)."""
    while el is not None:
        if isinstance(el.tag, str) and _is_strike_element(el):
            return True
        el = el.getparent()
    return False


def _revogacao_na_fonte_impede_a_regra(ctx, blocks: list, caminhos, indices=()) -> bool:
    """Guarda comum destas regras (fecho, pena, rubrica, inciso entre vizinhos): True se o ato é declarado revogado no
    cabeçalho, ou se algum bloco dos `caminhos`, ou os `indices` dados, está sob rasura de ancestral. A regra então não age."""
    if ctx.ato_revogado_no_cabecalho or ctx.ato_de_vigencia_temporaria or ctx.ato_e_medida_provisoria:
        return True
    for caminho in caminhos:
        if caminho and any(0 <= b < len(blocks) and _sob_rasura_de_ancestral(blocks[b]) for b in ctx.blocos_do_caminho.get(caminho, [])):
            return True
    return any(0 <= i < len(blocks) and _sob_rasura_de_ancestral(blocks[i]) for i in indices)


def _ancora_de_fecho(el, full_plain: str) -> str | None:
    """Bloco que abre o fecho. "forte": começa pelo local e data da promulgação com o ano da Independência/República, ou é o aviso
    "Este texto não substitui o publicado ..."; "fraca": linha só de local e data, ou rodapé do portal (`footer.rodape`). Bloco que abre
    dispositivo (rótulo de artigo, parágrafo, inciso, alínea, item) nunca é âncora."""
    forca = None
    if _FECHO_PROMULGACAO.match(full_plain) or _FECHO_DOU.match(full_plain):
        forca = "forte"
    elif len(full_plain) <= 200 and _FECHO_LOCAL_E_DATA.fullmatch(full_plain):
        forca = "fraca"
    pai = el.getparent()
    while forca is None and pai is not None:
        if isinstance(pai.tag, str) and pai.tag.lower() == "footer" and "rodape" in (pai.get("class") or "").split():
            forca = "fraca"
        pai = pai.getparent()
    return forca if forca and _classify_line(full_plain) is None else None


def _fim_do_fecho(ctx, blocks: list, textos: list[str], idx: int, forca: str, fronteira_ids: set[int]) -> int | None:
    """Índice (exclusivo) onde termina o fecho aberto em `blocks[idx]`: o próximo cabeçalho de anexo/suplemento/ADCT ou o fim do documento.
    Se antes disso algum bloco abre dispositivo (rótulo de artigo, parágrafo, inciso, alínea ou item): a âncora forte fecha só até ele
    (o que vem depois da promulgação e antes do dispositivo seguinte não é texto do anterior); a fraca não abre fecho (None)."""
    if forca != "forte" and idx < ctx.dispositivo_adiante:
        return None
    for j in range(idx + 1, len(blocks)):
        texto = None if id(blocks[j]) in fronteira_ids else textos[j]
        if texto == "":
            continue
        if texto is not None and (annex_scope_from_heading(texto) or supplement_scope_from_heading(texto)
                                  or (not ctx.scope and adct_scope_from_heading(texto))):
            return j
        if texto is None or _classify_line(texto) is not None:
            ctx.dispositivo_adiante = max(ctx.dispositivo_adiante, j)
            return j if forca == "forte" else None
    return len(blocks)


def _texto_do_ultimo_dispositivo_delimitado(ctx) -> bool:
    """Antes de abrir o fecho: o texto do último dispositivo tem de terminar onde termina o bloco rotulado dele. Se o parser já anexou
    continuação a esse dispositivo e a PRIMEIRA anexada é o próprio fecho (fórmula da promulgação, linha de local e data, aviso do DOU),
    ela e as seguintes saem do texto e viram blocos editoriais (True). Continuação anexada que não se identifica: False (nada muda)."""
    anexadas = ctx.continuacoes
    if not anexadas:
        return True
    primeira = anexadas[0]["texto"]
    if not (_FORMULA_DA_PROMULGACAO.search(primeira) or re.match(_LOCAL_E_DATA, primeira) or _FECHO_DOU.match(primeira)):
        return False
    redacao = anexadas[0]["redacao"]
    redacao.text, redacao.span = anexadas[0]["texto_antes"], anexadas[0]["span_antes"]
    saem = {a["span"][0] for a in anexadas}  # as continuações que eram o fecho saem do texto: deixam de ser junta
    for chave in list(ctx.juntas_nao_provadas):
        ctx.juntas_nao_provadas[chave] = [i for i in ctx.juntas_nao_provadas[chave] if i not in saem]
    for a in anexadas:
        ctx.editorial_blocks.append(EditorialBlock(text=a["texto"], span=a["span"], kind="editorial"))
    ctx.continuacoes = []
    return True


# --- 1-A. O texto que fica é do dispositivo, INTEIRO e SÓ dele -------------------------------------------------------------
# Tirar a marca de um dispositivo libera a leitura dele, dos ancestrais e dos descendentes. Nenhum deles pode sair com texto que traga
# outro dispositivo dentro (o `<p>` do art. 6º com os arts. 7º, 8º e 9º: Lei 8.878/1994), que termine em nota de link editorial
# ("... anos: Vigência", CP art. 121, § 2º, IX), que anuncie conteúdo ausente (termina em dois-pontos e não tem filhos: "ONDE SE LÊ:",
# Lei 4.814/1965) ou que seja seguido de conteúdo que o leitor não lê (imagem, objeto, quadro sem parágrafo). Nesses casos a marca que
# a leitura anterior punha continua lá. Nenhuma destas conferências marca dispositivo que a leitura anterior servia sem marca.
_RESIDUO_DE_MARCACAO = re.compile(r"<\s*/?\s*(?:p|br|div|span|font|td|tr)\b|&nbsp;|&#\d+;", re.I)
_OUTRO_DISPOSITIVO_DENTRO = re.compile(
    # rótulo em início de sentença, seguido do texto do dispositivo (maiúscula): "... retroativo. Art. 7o No prazo ..."; o rótulo pode vir
    # colado ao ponto ("... Rio de Janeiro.Art. 2o Revogam-se": Decreto 2.610/1938). Remissão ("...; § 2o do art. 6o") não casa.
    r"(?<=[.;:!?])[\"”’)]?(?:\s*(?:Art(?:igo)?\.?|ART(?:IGO)?\.?|§)\s*\d+(?:[.\d]*\d)?\s*[ºo°]?(?:-[A-Z])?\s*[.–—-]?\s+[\"“]?[A-ZÀ-Ý]"
    r"|\s*(?:Par[aá]grafo\s+[uú]nico|PAR[AÁ]GRAFO\s+[UÚ]NICO)\b"
    r"|\s+[IVXLCDM]+\s*[-–—]\s)")
_ANCORA_EDITORIAL = re.compile(
    r"\(?\s*(?:Vig[êe]ncia|Vide\b.*|Regulamento|Regulamenta[cç][aã]o|Produ[cç][aã]o\s+de\s+efeitos?|Mensagem\s+de\s+veto|"
    r"Promulga[cç][aã]o(?:\s+de\s+partes?\s+vetadas?)?|Partes?\s+vetadas?|Texto\s+compilado|Texto\s+para\s+impress[aã]o|"
    r"Convers[aã]o\b.*|Publica[cç][aã]o\s+original|Republica[cç][aã]o|Retifica[cç][aã]o|Vetad[oa]|Revogad[oa]\b.*|"
    r"Inclu[ií]d[oa]\b.*|Reda[cç][aã]o\s+dada\b.*|Renumerad[oa]\b.*)\s*\)?[.;:,]?", re.I)
_MIDIA = frozenset({"img", "object", "embed", "svg", "canvas", "iframe"})


def _outro_dispositivo_no_texto(texto: str) -> str | None:
    """Motivo, se o texto de uma redação traz rótulo de outro dispositivo em início de sentença ou resíduo de marcação."""
    if _RESIDUO_DE_MARCACAO.search(texto):
        return "resíduo de marcação no texto"
    if _OUTRO_DISPOSITIVO_DENTRO.search(texto):
        return "rótulo de outro dispositivo dentro do texto"
    return None


def _termina_em_link_editorial(el, texto: str) -> bool:
    """O último texto do bloco é a âncora de um link (`<a>`) cujo texto é nota editorial ("Vigência", "Vide ...", "Regulamento"), e a
    redação termina com ele: a nota do portal foi lida como texto do dispositivo."""
    ultimo = None
    for no in el.iter():
        if not isinstance(no.tag, str):
            continue
        if (no.text or "").strip():
            ultimo = (no, False)
        for filho in no:
            if (filho.tail or "").strip():
                ultimo = (filho, True)  # texto solto depois de um filho: pertence a `no`, fora do filho
    if ultimo is None:
        return False
    no, e_cauda = ultimo
    if e_cauda:
        no = no.getparent()
    ancora = no
    while ancora is not None and ancora is not el and not (isinstance(ancora.tag, str) and ancora.tag.lower() == "a"):
        ancora = ancora.getparent()
    if ancora is None or ancora is el or not (isinstance(ancora.tag, str) and ancora.tag.lower() == "a"):
        return False
    rotulo = _normalize_ws("".join(ancora.itertext()))
    return bool(rotulo and _ANCORA_EDITORIAL.fullmatch(rotulo) and _normalize_ws(texto).rstrip(" .;:").endswith(rotulo.rstrip(" .;:")))


class _OrdemDoDocumento:
    """Posição de cada elemento na ordem do documento e das mídias que o leitor não lê (imagem, objeto, quadro que não gerou bloco)."""

    def __init__(self, raiz, blocos: list) -> None:
        self._nos = list(raiz.iter())  # guarda os elementos: o `id` de um elemento lxml só é estável enquanto há referência a ele
        self.pos: dict[int, int] = {id(no): k for k, no in enumerate(self._nos)}
        de_bloco = {id(b) for b in blocos}
        midias: list[tuple[int, int, bool]] = []  # (posição, posição do último descendente, é quadro)
        for k, no in enumerate(self._nos):
            if not isinstance(no.tag, str):
                continue
            tag = no.tag.lower()
            if tag in _MIDIA:
                midias.append((k, k, False))
            elif tag == "table":
                dentro = list(no.iter())
                tem_bloco = any(id(d) in de_bloco for d in dentro)
                tem_conteudo = "".join(no.itertext()).strip() or any(isinstance(d.tag, str) and d.tag.lower() in _MIDIA for d in dentro)
                if tem_conteudo and not tem_bloco:
                    midias.append((k, self.pos[id(dentro[-1])], True))
        self.midias = sorted(midias)

    def midia_entre(self, de, ate) -> bool:
        """Há mídia depois do início de `de` (inclusive dentro dele) e antes do início de `ate` (ou até o fim, se None)."""
        a = self.pos.get(id(de))
        b = self.pos.get(id(ate), 10 ** 12) if ate is not None else 10 ** 12
        return a is not None and any(a < k < b for k, _fim, _quadro in self.midias)


def _nao_delimitado(ctx, caminho: str, blocks: list, textos: list[str], ordem, *, ate: int | None = None,
                    ignorar: frozenset[int] = frozenset()) -> str | None:
    """Motivo pelo qual o texto de `caminho` não é comprovadamente inteiro e só dele; None se é. `ate`: índice do bloco até onde se olha
    o que vem depois do último bloco do dispositivo (o da âncora de fecho); sem ele, até o próximo bloco com texto. `ignorar`: juntas
    (início no texto extraído) que quem chama ainda vai tratar (a continuação que pode ser o próprio fecho)."""
    prov = ctx.provisions.get(caminho)
    if prov is None:
        return None
    blocos = ctx.blocos_do_caminho.get(caminho, [])
    artigo = re.search(r"(?:^|/)art(\d+)", caminho)
    rotulo_seguinte = rf"(?<![A-Za-zÀ-ÿ])Art(?:igo)?\.?\s*{int(artigo.group(1)) + 1}\s*[ºo°]?[.\s-]" if artigo else None
    for redacao in prov.redactions:
        if redacao.struck:
            continue
        if (motivo := _outro_dispositivo_no_texto(redacao.text)):
            return motivo
        if rotulo_seguinte is not None and re.search(rotulo_seguinte, redacao.text):
            return "rótulo do artigo seguinte dentro do texto"  # mesmo sem pontuação antes (Lei 1.639/1952, art. 6º)
        if any(0 <= b < len(blocks) and _termina_em_link_editorial(blocks[b], redacao.text) for b in blocos):
            return "nota de link editorial no fim do texto"
        if [i for i in ctx.juntas_nao_provadas.get(id(redacao), []) if i not in ignorar]:
            return "texto de mais de um bloco da fonte sem regra que prove a junção"
        if _nota_editorial_no_texto(redacao.text) or any(
                0 <= b < len(blocks) and _link_editorial_no_texto(blocks[b], redacao.text) for b in blocos):
            return "nota editorial dentro do texto"
        if _texto_de_omissao(redacao.text):
            return "texto omitido (pontilhado, reticências ou só pontuação)"
        if _tipo_do_caminho(caminho) in ("art", "par") and _RESIDUO_DE_ORDINAL_NO_TEXTO.match(redacao.text):
            return "resíduo do ordinal do rótulo no começo do texto"
        if _formula_de_execucao_no_texto(redacao.text):
            return "fórmula de execução ou de promulgação dentro do texto"
    vivas = [r for r in prov.redactions if not r.struck]
    if vivas and vivas[-1].text.rstrip().endswith(":") and caminho not in ctx.ultimo_item_de_pena_comum and not any(
            q.startswith(caminho + ".") for q in ctx.provisions):
        return "termina em dois-pontos e não tem dispositivo filho"
    if blocos and vivas:
        b = blocos[-1]
        seguinte = ate if ate is not None else next((j for j in range(b + 1, len(blocks)) if textos[j]), None)
        if ordem.midia_entre(blocks[b], blocks[seguinte] if seguinte is not None else None):
            return "segue conteúdo que o leitor não lê (imagem, objeto ou quadro)"
    return None


def _ultimo_dispositivo_inteiro_e_so_dele(ctx, blocks: list, textos: list[str], idx: int) -> bool:
    """Antes de abrir o fecho em `blocks[idx]`: o último dispositivo e os ancestrais dele estão delimitados (`_nao_delimitado`). O texto
    conferido é o do bloco rotulado, sem a continuação que o leitor já anexou (essa é tratada depois, em
    `_texto_do_ultimo_dispositivo_delimitado`)."""
    ultimo = ctx.last_device_path
    if not ultimo:
        return False
    if _revogacao_na_fonte_impede_a_regra(ctx, blocks, [ultimo, *_ancestrais(ultimo)], (idx,)):
        return False  # ato declarado revogado, ou dispositivo (ou fecho) sob rasura de ancestral: fica como na leitura anterior
    anexadas = ctx.continuacoes
    trocas = [(a["redacao"], a["redacao"].text) for a in anexadas[:1]]
    for redacao, _texto in trocas:
        redacao.text = anexadas[0]["texto_antes"]
    em_curso = frozenset(a["span"][0] for a in anexadas)
    try:
        prov = ctx.provisions.get(ultimo)
        vivas = [r for r in prov.redactions if not r.struck] if prov else []
        # o fecho não abre se o último dispositivo fixa termo final para o ato (Lei 14.160/2021, art. 6º)
        # ou não termina em pontuação de fim (Lei 10.877/2004, art. 2º: "... na data da sua publi").
        if vivas and _TERMO_FINAL_DE_VIGENCIA.search(vivas[-1].text):
            return False
        if vivas and vivas[-1].text.strip() and not _FIM_DE_DISPOSITIVO.search(vivas[-1].text):
            return False
        return not any(_nao_delimitado(ctx, c, blocks, textos, ctx.ordem, ate=(idx if c == ultimo else None), ignorar=em_curso)
                       for c in [ultimo, *_ancestrais(ultimo)])
    finally:
        for redacao, texto in trocas:
            redacao.text = texto


def _ancestrais(caminho: str) -> list[str]:
    fora, _, dentro = caminho.rpartition("/")
    partes = dentro.split(".")
    return [(fora + "/" if fora else "") + ".".join(partes[:k]) for k in range(len(partes) - 1, 0, -1)]


# --- Nota editorial em qualquer posição, texto omitido, ordinal do rótulo --------------------------------------------
# Nota que o extrator de anotações não tirou do texto (parêntese incompleto, "Vide:" fora do link, nota sem parêntese entre o tipo e a
# pena): "(Vide: ADIN 2.556-2 e ADIN 2.568-6)" (LC 110/2001, art. 14), "(Vide Lei nº 390, de 6.2.1.937" (Lei 5.631/1928, art. 15),
# "... Vide Lei nº 8.072, de 25.7.90 Pena - ..." (CP, art. 159, § 1º). Não se separa a nota do texto: a marca da leitura anterior fica.
_NOTA_EDITORIAL_NO_TEXTO = re.compile(
    r"\(\s*(?i:vide|vig[êe]ncia|regulamento|regulamenta[çc][ãa]o|produ[çc][ãa]o\s+de\s+efeito|reda[çc][ãa]o\s+dada|inclu[íi]d[oa]|"
    r"acrescid[oa]|revogad[oa]|renumerad[oa]|restabelecid[oa]|adin?\b|adc\b|adpf\b|mensagem\s+de\s+veto|promulga[çc][ãa]o|"
    r"convers[ãa]o|texto\s+compilado|vetad[oa])"
    r"|(?<![\wÀ-ÿ])Vide\b"
    r"|(?<![\wÀ-ÿ])(?:Reda[çc][ãa]o\s+dada|(?:Inclu[íi]d|Acrescid|Revogad|Renumerad|Restabelecid)[oa]s?)\s+pel[oa]s?\b"
    r"|(?<![\wÀ-ÿ])ADIN?\s*(?:n[º°o.]*\s*)?\d"
    r"|(?i:mensagem\s+de\s+veto)"
    r"|(?<![\wÀ-ÿ])Produ[çc][ãa]o\s+de\s+efeitos?\b"
    r"|(?<![\wÀ-ÿ])Vig[êe]ncia\s*\)?\s*[.;:,]?\s*$"
    r"|(?<=[.;:])\s*Regulamento\s*\)?\s*[.;]?\s*$")
_ANCORA_EDITORIAL_NO_MEIO = re.compile(  # texto de link que é nota, para a busca em qualquer posição (o "Regulamento" solto fica de fora)
    r"\(?\s*(?:Vig[êe]ncia|Vide\b.*|Produ[cç][aã]o\s+de\s+efeitos?|Mensagem\s+de\s+veto|Promulga[cç][aã]o(?:\s+de\s+partes?\s+vetadas?)?|"
    r"Texto\s+compilado|Convers[aã]o\b.*|Reda[cç][aã]o\s+dada\b.*|Inclu[ií]d[oa]\b.*|Revogad[oa]\b.*|Renumerad[oa]\b.*|"
    r"ADIN?\b.*)\s*\)?[.;:,]?", re.I)
# Texto que é só omissão: "(...)", "[...]", linha de pontos, reticências, ou só pontuação (Decreto 3.031/1999, art. 4º: duas linhas de pontos)
_OMISSAO_NO_TEXTO = re.compile(r"\(\s*(?:\.\s*){3,}\)|\[\s*(?:\.\s*){3,}\]|\.{4,}|(?:\.\s){3,}\.|…")
_SO_PONTUACAO = re.compile(r"[\s.…·•_\-–—()\[\]\"“”'’*,;:]+")
# O ordinal do rótulo que o leitor não junta ao número chega ao texto como primeira palavra: "Art. 3</span> <sup><u>o</u></sup> Este ..."
# (Decreto 4.957/2004), "§ 1.º Se o crime ..." (Lei 9.434/1997), "§ 1 ° Além ..." (CPPM), "Art. 5</span> º Esta Lei ..." (Lei 10.890/2004).
# No texto CRU do bloco (sem a troca de "º" por "o"), o token ordinal logo depois do número do rótulo é do rótulo; sai do texto
# só esse token, e só se a redação começa por ele (nunca a palavra seguinte: MP 1.580-1/1997, "Art. 6</span><sup>o</sup> a CDRJ", em que
# o leitor já juntou o "o" ao número e o "a" é texto). "o"/"a" só com a prova do `<sup>`; "º", "°", "ª" são ordinais por si.
_ORDINAL_DO_ROTULO = re.compile(r"\s*[\"“]?\s*(?:Art(?:igo)?\.?|ART\.?|§)\s*(?:\d{1,3}(?:\.\d{3})+|\d+)(?P<sep>\s*\.?\s*)(?P<ord>[ºo°ªa])"
                               r"(?=[\s.,;:–—-]|$)")
_ROTULO_ANTES_DO_ORDINAL = re.compile(r"\s*[\"“]?\s*(?:Art(?:igo)?\.?|ART\.?|§)\s*\d[\d.]*\s*")
# o que sobra na frente do texto de artigo ou parágrafo e que só pode ser o ordinal do rótulo: o dispositivo não é liberado
_RESIDUO_DE_ORDINAL_NO_TEXTO = re.compile(r"[º°ª]|[oº°]\s+(?=[\"“]?[A-ZÀ-Ý])")


# A fórmula de execução ou de promulgação no MESMO `<p>` do último artigo, depois de uma frase completa ("... disposições em
# contrario. O Ministro de Estado das Relações Exteriores assim o faça executar.": Decreto 600/1891, art. 2º; Lei 9/1891, art. 5º)
_FORMULA_NO_TEXTO = re.compile(
    r"\bassim\s+o\s+(?:fa[çc]am?|tenham?)\s+(?:executar|entendido)|\bfa[çc]am?\s+executar\b|\bmando,?\s+(?:portanto,?\s+)?(?:a\s+todas|que)\b"
    r"|\ba\s+todas\s+as\s+autoridades,?\s+a\s+quem\b|\bFa[çc]o\s+saber\b|\bque\s+a\s+(?:cumpram|executem)\b", re.I)
_FIM_DE_FRASE = re.compile(r"[.;:!?]\s+")
_FIM_DE_DISPOSITIVO = re.compile(r"[.;:!?)\]\"”»]\s*$")


def _cadeia_de_pena_com_nota(blocks: list, textos: list[str], idx: int) -> bool:
    """A linha de pena em `idx` e as que a seguem em cadeia (pena riscada + pena nova; infração + penalidade + medida): alguma traz, no
    texto sem as anotações, link de nota editorial, nota do léxico ou fórmula de execução. Então a regra não age em nenhuma delas e o
    dispositivo fica como na leitura anterior (a pena riscada também não sai: Lei 9.605/1998, art. 60)."""
    j = idx
    while j < len(blocks) and textos[j] and (_LINHA_DE_PENA.match(textos[j]) or _COMECA_POR_SANCAO.match(textos[j])):
        limpo = _normalize_ws(extract_annotations_from_text(textos[j])[0])
        if (_termina_em_link_editorial(blocks[j], limpo) or _link_editorial_no_texto(blocks[j], limpo) or _nota_editorial_no_texto(limpo)
                or _formula_de_execucao_no_texto(limpo)):
            return True
        j += 1
    return False


def _formula_de_execucao_no_texto(texto: str) -> bool:
    """Depois de uma frase completa, o texto traz fórmula de execução ou de promulgação (é o fecho, colado ao dispositivo)."""
    fim = _FIM_DE_FRASE.search(texto or "")
    return bool(fim and _FORMULA_NO_TEXTO.search(texto, fim.end()))


def _nota_editorial_no_texto(texto: str) -> bool:
    return bool(texto and _NOTA_EDITORIAL_NO_TEXTO.search(texto))


def _link_editorial_no_texto(el, texto: str) -> bool:
    """Um link (`<a>`) do bloco cujo texto é nota editorial aparece, inteiro, dentro da redação (em qualquer posição)."""
    t = _normalize_ws(texto)
    for a in el.iter("a"):
        rotulo = _normalize_ws("".join(a.itertext())).strip(" .;:,")
        if rotulo and _ANCORA_EDITORIAL_NO_MEIO.fullmatch(rotulo) and re.search(rf"(?<![\wÀ-ÿ]){re.escape(rotulo)}(?![\wÀ-ÿ])", t):
            return True
    return False


def _texto_de_omissao(texto: str) -> bool:
    """Pontilhado, reticências ou "(...)" em qualquer posição; ou texto só de pontuação, com dois sinais ou mais (".. ..." depois de
    "(Vetado)": Lei 1.584/1952, art. 2º). O sinal único que sobra de "Parágrafo único. (Vetado)." depois de tirada a nota não conta."""
    t = (texto or "").strip()
    if not t:
        return False
    return bool(_OMISSAO_NO_TEXTO.search(t) or (_SO_PONTUACAO.fullmatch(t) and len(re.sub(r"\s", "", t)) >= 2))


def _ordinal_do_rotulo_no_texto(el, texto: str) -> int:
    """Quantos caracteres do começo de `texto` são o ordinal do rótulo (0 se nenhum). Ver `_ORDINAL_DO_ROTULO`."""
    m = _ORDINAL_DO_ROTULO.match(_normalize_ws("".join(el.itertext()), fold_ordinals=False))
    if not m or not m.group("sep"):
        return 0  # sem separação o leitor já leu o ordinal como parte do número ("Art. 6o")
    ordinal = m.group("ord")
    if ordinal in "oa" and not _ordinal_do_rotulo_em_sup(el):
        return 0  # "Art. 2 o Presidente" sem `<sup>`: não se sabe se é ordinal ou artigo definido (fica o resíduo, e a marca)
    no_texto = _normalize_ws(ordinal)  # como o texto da redação o traz ("º" -> "o")
    # o token, e o ponto solto que o separa do texto ("§ 1 o . Equipara-se", "§ 2 o (VETADO)." -> "o ."), como o rótulo comum o consome
    achado = re.match(rf"{re.escape(no_texto)}(?=\s|\.(?:\s|$)|$)(?:\s*\.(?=\s|$))?\s*", texto)
    if not achado or re.match(r"[-–—]\s*[A-Z]\s*[.–—-]", texto[achado.end():]):
        return 0  # "o -A. O prazo ..." (o "§ 2º-A" lido dentro do § 2º): a letra é do rótulo de outro dispositivo; fica como estava
    return achado.end()


def _ordinal_do_rotulo_em_sup(el) -> bool:
    """O primeiro `<sup>` do bloco é o ordinal ("o", "º") e tudo o que vem antes dele no bloco é o rótulo ("Art. 3", "§ 1")."""
    sup = next(iter(el.iter("sup")), None)
    if sup is None or _normalize_ws("".join(sup.itertext()), fold_ordinals=False).strip() not in {"o", "º", "°", "a", "ª"}:
        return False
    partes: list[str] = []

    def _percorre_ate_o_sup(no) -> bool:
        if no is sup:
            return True
        partes.append(no.text or "")
        for filho in no:
            if not isinstance(filho.tag, str):
                partes.append(filho.tail or "")
                continue
            if _percorre_ate_o_sup(filho):
                return True
            partes.append(filho.tail or "")
        return False

    return _percorre_ate_o_sup(el) and bool(_ROTULO_ANTES_DO_ORDINAL.fullmatch("".join(partes)))


# --- 2. Linha de pena --------------------------------------------------------------------------------------------------------------
# "Pena - reclusão, de seis a vinte anos." logo depois de um dispositivo é o preceito secundário dele: entra no texto desse dispositivo.
# Idem as linhas de sanção do Código de Trânsito ("Infração - ...", "Penalidade - ...", "Medida administrativa - ..."). Depois do último
# item de uma enumeração o dono precisa de prova: se SÓ o último item é seguido de pena, ela é do dispositivo que abriu a enumeração
# (pena comum: CP art. 129, § 1º); se TODOS os itens são seguidos de pena, cada uma é do seu item (CTB art. 162); em qualquer outro
# desenho (CP art. 121, § 2º: pena depois do V e do X) a regra NÃO AGE e o bloco é lido como na leitura anterior. A regra só põe marca por conta própria para
# RESTAURAR a que a leitura anterior punha num dispositivo de que ela mesma a tirou (`ctx.liberados`).
_ESPECIE_DE_PENA = (r"reclus[ãa]o|deten[çc][ãa]o|pris[ãa]o|multa|morte|advert[êe]ncia|suspens[ãa]o|pagamento|deporta[çc][ãa]o|perda|"
                    r"cassa[çc][ãa]o|impedimento|apreens[ãa]o")
_LINHA_DE_PENA = re.compile(  # com separador, a espécie aparece na linha; sem separador ("Pena Detenção de ..."), ela vem logo em seguida
    rf"(?P<pena>Penas?)(?:\s*[-–—:]\s*(?=.{{0,80}}?\b(?:{_ESPECIE_DE_PENA})\b)|\s+(?=(?:{_ESPECIE_DE_PENA})\b))"
    r"|(?P<outra>Infra[çc][ãa]o|Penalidade|Medida\s+administrativa)\s*[-–—:]\s*(?=\S)", re.I)
_PROFUNDIDADE = {"inc": 1, "ali": 2, "item": 3}
_TEXTO_TERMINADO = re.compile(r"[.;]\s*$")


def _tipo_do_caminho(path: str) -> str:
    return re.sub(r"[\d-].*", "", path.rsplit(".", 1)[-1].rsplit("/", 1)[-1])


# para o DESENHO da enumeração conta toda linha que começa por "Pena", mesmo de espécie fora da lista ("Pena - cancelamento do registro",
# "Pena: a mesma do inciso I"); só as de `_LINHA_DE_PENA` entram em texto
_COMECA_POR_SANCAO = re.compile(r"\s*(?:Penas?|PENAS?|Penalidades?|Infra[çc][ãa]o|Medida\s+administrativa)\s*[-–—:]")
_ITEM_SEM_TEXTO = re.compile(r"\s*(?:\([^()]*\)\s*[.;]?\s*)*")  # só notas entre parênteses, ou nada


def _perfil_da_enumeracao(ctx, blocks: list, textos: list[str], fronteira_ids: set[int], pai: str, tipo: str) -> tuple[str, int]:
    """("por_item" | "comum" | "ambiguo", profundidade do rótulo que encerra a enumeração aberta por `pai`): "por_item" se todo item é
    seguido de linha de pena, "comum" se só o último é. A profundidade (0 artigo/parágrafo ou fim, 1 inciso, 2 alínea) diz o que vem
    depois: quando `pai` é ele mesmo item de outra enumeração, a pena comum só é dele se o que segue é um irmão dele."""
    inicio = ctx.bloco_do_caminho.get(pai)
    if inicio is None:
        return "ambiguo", 0
    chave = (pai, inicio, tipo)
    if chave in ctx.perfis:
        return ctx.perfis[chave]
    nivel = _PROFUNDIDADE[tipo]
    itens: list[bool] = []
    resultado = None
    depois = 0
    for j in range(inicio + 1, len(blocks)):
        texto = textos[j]
        if not texto:
            continue
        if id(blocks[j]) in fronteira_ids:
            resultado = "ambiguo"
            break
        kind = _classify_line(texto) if _PODE_ABRIR_DISPOSITIVO.match(texto) else None
        if kind is None:
            if _LINHA_DE_PENA.match(texto) or _COMECA_POR_SANCAO.match(texto):
                if not itens:
                    resultado = "ambiguo"  # pena antes do primeiro item: é do próprio dispositivo que abre a enumeração
                    break
                itens[-1] = True
            elif annex_scope_from_heading(texto) or supplement_scope_from_heading(texto) or _ancora_de_fecho(blocks[j], texto):
                break
            continue
        profundidade = _PROFUNDIDADE.get(kind[0], 0)
        if profundidade < nivel:
            depois = profundidade
            break
        if profundidade == nivel and not _ITEM_SEM_TEXTO.fullmatch(kind[1].get("rest") or ""):
            itens.append(False)  # item vetado ou revogado ("IV - (VETADO)") não tem conduta nem sanção: não entra na conta
    if resultado is None:
        if len(itens) >= 2 and all(itens):
            resultado = "por_item"
        elif len(itens) >= 2 and itens[-1] and not any(itens[:-1]):
            resultado = "comum"
        else:
            resultado = "ambiguo"
    ctx.perfis[chave] = (resultado, depois)
    return resultado, depois


def _linha_de_pena(ctx, blocks: list, textos: list[str], fronteira_ids: set[int], idx: int, anterior: int, cleaned: str, full_plain: str,
                   merged: str | None, struck: bool, annotations: list[Annotation]) -> str | None:
    """Trata a linha de pena (ou de infração/penalidade/medida administrativa) que vem LOGO DEPOIS de um dispositivo rotulado ou de
    outra linha dessas do mesmo dispositivo. Devolve "anexada", "editorial" (não entra no texto, sem marca), "marcada" (não entra no
    texto e o dispositivo fica marcado) ou None (a regra não age: o bloco segue o tratamento da leitura anterior).

    - anexada: o dono é certo (ver acima), a linha tem a mesma rasura da redação dele e essa redação ainda não tem linha com esse rótulo;
    - editorial: linha riscada depois de redação vigente (pena substituída), ou linha idêntica à que a redação já tem;
    - marcada: segunda linha DIFERENTE com o mesmo rótulo para a mesma redação, que a leitura anterior anexaria em silêncio, em dispositivo de
      que esta regra tirou a marca (só restaura a marca que a leitura anterior punha);
    - None: enumeração de desenho não reconhecido, bloco fora do padrão (quadro, aspas, fonte órfã), trecho que não é comprovadamente do
      ato, texto do dono que não é só dele, linha depois de bloco sem rótulo, linha vigente depois de redação riscada."""
    el = blocks[idx]
    achado = _LINHA_DE_PENA.match(cleaned or "")
    if not achado or not _vizinho_regular(el, full_plain, merged) or not _trecho_do_proprio_ato(ctx, idx, full_plain):
        return None
    if _revogacao_na_fonte_impede_a_regra(ctx, blocks, [ctx.last_device_path], (idx, anterior)):
        return None
    if _cadeia_de_pena_com_nota(blocks, textos, idx):
        return None  # um bloco da cadeia de linhas de pena traz nota ("... cumulativamente. Vigência", Lei 9.605/1998 art. 60)
    rotulo = "pena" if achado.group("pena") else _normalize_ws(achado.group("outra")).lower()
    na_v6 = _classify_unlabeled_paragraph(cleaned)  # "uncertain": a leitura anterior marcava o último dispositivo; "continuation": anexava a ele
    item = None
    if ctx.pena_bloco and ctx.pena_bloco[0] == anterior:
        destino = ctx.pena_bloco[1]  # outra linha do mesmo dispositivo (pena riscada + pena nova; infração + penalidade + medida)
    elif ctx.dispositivo_bloco and ctx.dispositivo_bloco[0] == anterior and ctx.dispositivo_bloco[1] == ctx.last_device_path:
        destino = ctx.dispositivo_bloco[1]
        tipo = _tipo_do_caminho(destino)
        if tipo in _PROFUNDIDADE:
            pai = destino.rsplit(".", 1)[0] if "." in destino else ""
            perfil, depois = (_perfil_da_enumeracao(ctx, blocks, textos, fronteira_ids, pai, tipo) if pai in ctx.provisions
                              else ("ambiguo", 0))
            tipo_do_pai = _tipo_do_caminho(pai)
            if (perfil == "comum" and ctx.provisions[pai].redactions and ctx.provisions[pai].redactions[-1].text.rstrip().endswith(":")
                    and (tipo_do_pai not in _PROFUNDIDADE or depois == _PROFUNDIDADE[tipo_do_pai])):
                item, destino = destino, pai
            elif perfil != "por_item":
                return None  # desenho que a regra não reconhece: o bloco é lido como na leitura anterior
    else:
        return None
    prov = ctx.provisions.get(destino)
    if not prov or not prov.redactions:
        return None
    alvo = prov.redactions[-1]
    texto = _normalize_ws(cleaned)
    if (_outro_dispositivo_no_texto(alvo.text) or any(_termina_em_link_editorial(blocks[b], alvo.text)
                                                      for b in ctx.blocos_do_caminho.get(prov.path, [])[-1:])
            or ctx.juntas_nao_provadas.get(id(alvo)) or _nota_editorial_no_texto(alvo.text)
            or _texto_de_omissao(alvo.text)):
        return None  # o texto do dono não é só dele: nada muda
    if struck and not alvo.struck:
        acao = "editorial"
    elif struck != alvo.struck:
        return None
    else:
        ja = ctx.penas.get((prov.path, alvo.order, rotulo))
        if ja is None:
            acao = "anexada"
        elif ja == texto:
            acao = "editorial"
        elif prov.path in ctx.liberados and na_v6 == "continuation":
            # segunda linha DIFERENTE para a mesma redação, que a leitura anterior anexaria em silêncio a um dispositivo que ela marcava (pela
            # primeira linha, que esta regra anexou): a marca volta
            ctx.last_device_path = prov.path
            _record_editorial(ctx, cleaned, full_plain, uncertain=True)
            return "marcada"
        else:
            return None  # como na leitura anterior
    if acao == "anexada":
        inicio = ctx.doc_len
        ctx.doc_parts.append(full_plain)
        ctx.doc_len += len(full_plain)
        ctx.doc_parts.append("\n")
        ctx.doc_len += 1
        alvo.text = _normalize_ws(f"{alvo.text} {texto}")
        alvo.span = (alvo.span[0], inicio + len(full_plain))
        for nota in annotations:
            if not any(a.kind == nota.kind and a.raw == nota.raw for a in alvo.annotations):
                alvo.annotations.append(nota)
        ctx.penas[(prov.path, alvo.order, rotulo)] = texto
    else:
        _record_editorial(ctx, full_plain, full_plain, uncertain=False)
    if na_v6 == "uncertain" and ctx.last_device_path:
        ctx.liberados.add(ctx.last_device_path)  # a leitura anterior marcava este dispositivo por causa desta linha
    if item:
        ctx.ultimo_item_de_pena_comum.add(item)
    ctx.last_device_path = prov.path  # o que vier sem rótulo depois da pena refere-se ao dono dela
    ctx.continuacoes = []
    ctx.pena_bloco = (idx, prov.path, bool(_TEXTO_TERMINADO.search(texto)))
    return acao


# --- 3. Rubrica (nomen juris) antes de artigo ou parágrafo -------------------------------------------------------------------------
# "Caso de diminuição de pena" entre a linha de pena do caput e o § 1º não é continuação do dispositivo anterior. Depois de uma linha
# de pena TERMINADA o tipo está completo: o bloco seguinte nunca entra no texto dele; se não tem pontuação final e vem logo antes de artigo
# ou parágrafo rotulado é a rubrica do seguinte, mesmo longa ("Parto suposto. Supressão ou alteração de direito inerente ao estado civil
# de recém-nascido"); senão o dispositivo fica marcado.
_SO_PALAVRAS = re.compile(r"[A-ZÀ-Ý][A-Za-zÀ-ÿ ,'’/()-]{2,98}[A-Za-zÀ-ÿ)]")
_RUBRICA_ANTECEDE = frozenset({"art", "par", "parunico"})  # rubrica antes de inciso/alínea fica de fora: ali a linha pode ser do item anterior


def _antecede_artigo_ou_paragrafo(blocks: list, textos: list[str], fronteira_ids: set[int], idx: int, base_url: str | None) -> bool:
    """O primeiro bloco com texto depois de `idx` é um <p> comum que abre artigo ou parágrafo."""
    for j in range(idx + 1, len(blocks)):
        prox = textos[j]
        if not prox:
            continue
        seguinte = blocks[j]
        if id(seguinte) in fronteira_ids or seguinte.tag != "p" or _starts_with_quote(prox) or _dentro_de_quadro(seguinte):
            return False
        limpo, _notas = extract_annotations_from_element(seguinte, base_url=base_url)
        kind = _classify_line(limpo or prox)
        return bool(kind and kind[0] in _RUBRICA_ANTECEDE)
    return False


def _rubrica_antes_de_dispositivo(ctx, blocks: list, textos: list[str], fronteira_ids: set[int], idx: int, anterior: int, cleaned: str,
                                  full_plain: str, merged: str | None, base_url: str | None) -> bool:
    """O bloco é uma rubrica: vem logo antes de artigo ou parágrafo rotulado, não tem pontuação final e (a) é uma linha só de palavras
    depois de dispositivo de texto terminado em "." ou ";"; ou (b) vem logo depois da linha de pena terminada de um dispositivo (aí
    pode ser longa e ter ponto no meio)."""
    el = blocks[idx]
    texto = (cleaned or "").strip()
    if not _vizinho_regular(el, full_plain, merged) or not _trecho_do_proprio_ato(ctx, idx, full_plain):
        return False
    if _revogacao_na_fonte_impede_a_regra(ctx, blocks, [ctx.last_device_path], (idx, anterior)):
        return False
    if ctx.pena_bloco and ctx.pena_bloco[0] == anterior:
        if not ctx.pena_bloco[2] or not re.match(r"[A-ZÀ-Ý]", texto) or texto[-1:] in ".;:," or len(texto) > 200:
            return False  # frase com pontuação final pode ser parágrafo sem rótulo do próprio dispositivo: fica a marca
    elif ctx.dispositivo_bloco and ctx.dispositivo_bloco[0] == anterior and ctx.dispositivo_bloco[1] == ctx.last_device_path:
        if not _SO_PALAVRAS.fullmatch(texto) or sum(c.isalpha() for c in texto) < 4 or re.match(r"(?i)art\b", texto):
            return False
        prov = ctx.provisions.get(ctx.dispositivo_bloco[1])
        if not prov or not prov.redactions:
            return False
        ultimo = prov.redactions[-1].text
        if any(c.isalnum() for c in ultimo) and not _TEXTO_TERMINADO.search(ultimo):
            return False  # o dispositivo anterior não terminou a frase (ou anuncia algo com ":"): o bloco pode ser dele
    else:
        return False
    return _antecede_artigo_ou_paragrafo(blocks, textos, fronteira_ids, idx, base_url)


def _artigo_inteiro_em_link_para_outro_arquivo(el, base_url: str | None) -> bool:
    """O upstream tem `_artigo_inteiro_em_link_de_outro_ato`, mais estrito com o endereço, 0094: as duas valem: cabeçalho de artigo cujo texto INTEIRO está dentro de um link para OUTRO ato ("l9.htm#art2"): é a transcrição de um
    artigo alheio (nota/remissão em fonte órfã), não artigo desta obra. Link só com âncora ("#art2") ou para o próprio arquivo continua
    sendo o artigo (1.2.4)."""
    todo = _normalize_ws(paragraph_plain_text(el))
    if not todo:
        return False
    propria = (urlsplit(base_url).path.rsplit("/", 1)[-1] if base_url else "").lower()
    for a in el.iter("a"):
        href = (a.get("href") or "").strip()
        arquivo = urlsplit(href).path.rsplit("/", 1)[-1].lower() if href else ""
        if not arquivo or arquivo == propria:
            continue
        if _normalize_ws("".join(a.itertext())) == todo:
            return True
    return False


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
        # pelo markup: não vira artigo próprio, e a região fica bloqueada como fronteira.
        citada = re.match(r"\s*[\"“«]", plain)
        resto = (kind[1].get("rest") or "").strip()
        if not citada and not re.match(r"[(\"“«]|[^\W\d_a-zà-ÿ]", resto):
            return False
        # Remissão com maiúscula ("Art. 45 Da Lei ...", "DESTA LEI"): preposição seguida de nome de ato é remissão,
        # não caput ("Art. 62. Em caso de ...", "Art. 5o Da decisão ..."); fronteira.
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

    Fora disso (markup mutilado, ordem documental incerta) vira fronteira: na dúvida, bloqueia."""
    if not re.match(r"\s*[\"“«]", paragraph_plain_text(el)):
        return True
    for prev in el.itersiblings(preceding=True):
        texto = paragraph_plain_text(prev) if getattr(prev, "tag", None) in ("p", "font") else ""
        if texto.strip():
            # Só a introdução que a máquina de emendas reconhece; dois-pontos genéricos não bastam.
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
        extra_clean, anns = extract_annotations_from_text(extra_plain)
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
            if not el.xpath(".//p") and _rotulo_sem_separador(paragraph_plain_text(el)):
                fronteira_ids.add(id(el))  # "II orientar ..." em fonte órfã: marca o receptor
                fronteira_fonts.append(el)
            continue
        if _artigo_inteiro_em_link_de_outro_ato(el, base_url):
            fronteira_ids.add(id(el))  # texto de outro ato não abre dispositivo da obra (0094, achado 7)
            fronteira_fonts.append(el)
            continue
        if _fonte_orfa_admissivel(el) and _abertura_citada_introduzida(el) and not _artigo_inteiro_em_link_para_outro_arquivo(el, base_url):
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
    quebra a sequência e vira fronteira, qualquer que seja a redação."""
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
    title = ""
    ementa = None
    for el in paragraphs[:40]:
        t = paragraph_plain_text(el)
        if not t:
            continue
        if not title and re.match(r"CONSTITUI[ÇC][ÃA]O\s+DA\s+REP[ÚU]BLICA", t, re.I):
            title = t
            continue
        if not title and re.search(
            r"\b(LEI|DECRETO|MEDIDA\s+PROVIS[ÓO]RIA|RESOLU[ÇC][ÃA]O)\b",
            t,
            re.I,
        ) and re.search(r"\bDE\s+\d", t, re.I):
            title = t.rstrip(".")
            title = re.sub(r"\bNo\b", "Nº", title)
            title = re.sub(r"\bNº\b", "Nº", title)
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


# O Novo Portal da Legislação parte o parágrafo quando uma remissão com link vem no meio da frase
# ("... são as previstas no</p><p class="sem-recuo"><a href="..."><span class="rotulo">art. 17</span> da Lei nº 9.514 ...</a> ...").
# Lido como está, o pedaço de baixo vira "Art. 17" do PRÓPRIO ato (redação a mais, ou artigo fora de ordem) e os parágrafos
# seguintes mudam de artigo, sem pendência nenhuma. Só junta quando as três provas coincidem: o parágrafo é `sem-recuo`, o
# primeiro texto dele está dentro de um link de remissão (`a[href]`), e o parágrafo imediatamente anterior ficou aberto num
# conectivo (preposição ou artigo, ou parêntese aberto). Fora disso nada muda (princípio B).
_CONECTIVO_QUE_DEIXA_ABERTO = frozenset(
    "o a os as no na nos nas do da dos das ao aos à às pelo pela pelos pelas de em com sob sobre conforme".split())


def _paragrafo_aberto_em_conectivo(texto: str) -> bool:
    texto = _normalize_ws(texto.replace("\xa0", " "))
    if not texto:
        return False
    if texto.endswith("("):
        return True
    palavras = texto.split(" ")
    # o conectivo isolado não é dispositivo ("a" de alínea vem como "a)"; "o" sozinho num parágrafo não é frase)
    return len(palavras) >= 2 and palavras[-1].lower() in _CONECTIVO_QUE_DEIXA_ABERTO


def _primeiro_texto_em_link_de_remissao(p) -> bool:
    if (p.text or "").strip():
        return False
    for filho in p:
        if not isinstance(filho.tag, str):  # comentário
            if (filho.tail or "").strip():
                return False
            continue
        return filho.tag == "a" and bool(filho.get("href")) and bool("".join(filho.itertext()).strip())
    return False


# Anúncio de alteração de OUTRO ato, só para a guarda do §3.3 (mais largo que `_AMEND_TRIGGER`, que liga o modo citação do leitor: aqui o
# custo de reconhecer demais é só deixar o ato como estava sem a normalização).
# Forma forte: "passa(m) a vigorar/ter/constar ... seguinte | acrescido | redação | alterações" anuncia alteração mesmo sem nomear o ato
# ("Os arts. 3º e 5º passam a vigorar com a seguinte redação:", com o ato nomeado no artigo anterior). Forma fraca ("fica acrescido",
# "acrescida dos seguintes"): só com o ato ou o artigo alterado nomeado — "lucro líquido ... acrescido dos seguintes valores" (Lei 6.404,
# art. 202, I) não é anúncio.
_ANUNCIO_FORTE = re.compile(r"passam?\s+a\s+(?:vigorar|ter|constar)\b[^.;]{0,120}?(?:seguinte|acrescid|reda[cç][aã]o|altera[cç])", re.I)
_ANUNCIO_FRACO = re.compile(r"fica[m]?\s+(?:acrescid|acrescentad|alterad|inclu[íi]d|inserid|substitu[íi]d|modificad)|acrescid[oa]s?\s+d[oae]s?\s+seguintes?", re.I)
_ANUNCIO_ALVO = re.compile(r"\b(?:lei|decreto|medida\s+provis\w+|c[óo]digo|regulamento|anexo|consolida[cç][aã]o|estatuto|arts?\.|artigos?)(?![0-9A-Za-zÀ-ÿ])", re.I)


def _anuncia_alteracao_de_outro_ato(texto: str) -> bool:
    return bool(_ANUNCIO_FORTE.search(texto) or (_ANUNCIO_FRACO.search(texto) and _ANUNCIO_ALVO.search(texto)))


_BLOCOS_ANINHAVEIS = ("p", "table", "ul", "ol", "div", "blockquote")


def _tem_bloco_aninhado(el) -> bool:
    """A árvore recuperada do portal às vezes traz parágrafo dentro de parágrafo (`<p>X - do<span><p>XI - do</p></span></p>`, Decreto
    9.784/2019): ali não se sabe de qual dos dois é o conectivo aberto, e nenhuma destas regras age."""
    return any(isinstance(d.tag, str) and d.tag in _BLOCOS_ANINHAVEIS for d in el.iterdescendants())


def _junta_paragrafo_partido_em_remissao(root) -> int:
    """Devolve quantos parágrafos `sem-recuo` foram devolvidos ao parágrafo de que o portal os separou."""
    juntados = 0
    for p in list(root.iter("p")):
        if "sem-recuo" not in (p.get("class") or "").split() or not _primeiro_texto_em_link_de_remissao(p):
            continue
        if p.getparent() is None or _tem_bloco_aninhado(p):
            continue
        anterior = p.getprevious()
        while anterior is not None and not isinstance(anterior.tag, str) and not (anterior.tail or "").strip():
            anterior = anterior.getprevious()  # comentário entre os dois parágrafos
        if anterior is None or anterior.tag != "p" or (anterior.tail or "").strip():
            continue
        alvo = anterior
        if _tem_bloco_aninhado(alvo) or any(a.tag == "p" for a in alvo.iterancestors()) or not _paragrafo_aberto_em_conectivo("".join(alvo.itertext())):
            continue
        if len(alvo):
            alvo[-1].tail = (alvo[-1].tail or "") + " "
        else:
            alvo.text = (alvo.text or "") + " "
        for filho in list(p):
            alvo.append(filho)  # o lxml move o filho com a cauda dele
        anterior.tail = (anterior.tail or "") + (p.tail or "")
        p.tail = None
        p.getparent().remove(p)
        juntados += 1
    return juntados


# Situação do ATO declarada pelo portal no cabeçalho. Só a forma simples e inequívoca ("Revogado pelo Decreto nº
# 9.757, de 2019", "Revogada pela Lei nº 13.105, de 2015") vira situação da obra; e só quando TODA nota de situação do cabeçalho é dessa forma
# (uma "Revogação tornada sem efeito pelo ...", "Vigência encerrada", "Revogado pelo" solto ou qualquer outra ao lado: nada se declara, fica como
# antes). Medida provisória como ato revogador fica fora: a revogação por MP não é definitiva. Nas capturas do portal
# que o fork lê, a forma simples é a da grande maioria das notas de situação.
_ESPECIE_DE_ATO_REVOGADOR = (r"(?:lei complementar|lei delegada|lei|decreto[- ]lei|decreto legislativo|decreto|dec\.?|emenda constitucional)")
_NOTA_SIMPLES_DE_REVOGACAO = re.compile(
    r"revogad[oa]s?(?: pel[oa]| por)? ?" + _ESPECIE_DE_ATO_REVOGADOR + r"(?: s/n| sem n[úu]mero)?(?: n[ºo°.]{0,2})? ?(?:N ?)?"
    r"(?:[,. ]*(?:de |em )?N(?: ?de \w+ de N| de \w+ N)?)?(?:[, ]*de N)?", re.I)
BLOCO_SITUACAO_DO_ATO = "situacao_do_ato"


def _nota_simples_de_revogacao(texto: str) -> bool:
    n = re.sub(r"\s+", " ", re.sub(r"\d[\d.\-/]*", "N", texto.lower())).strip(" ().:;,-–")
    return _NOTA_SIMPLES_DE_REVOGACAO.fullmatch(n) is not None


# A nota inteira conta. "Revogada pela Lei nº 14.113, de 2020" seguida, em OUTRO link ou na cauda, de "ressalvando o art.
# 12" (Lei 11.494/2007; Lei 5.988/1973), ou de "Revigorado pelo Decreto nº 9.159, de 2017" (Decreto 89.404/1984), não é revogação simples.
_NOTA_QUE_VETA_A_SITUACAO = re.compile(
    r"revigor|restabelec|restaur|repristin|ressalv|exce[çt]|salvo|parcial|em\s+parte|sem\s+efeito|mantid|mant[ée]m|preservad|continua|permanec|"
    r"em\s+vigor|vigora|quanto\s+a", re.I)


_ANOTACAO_COM_ANO = re.compile(
    r"\((?:Reda[cç][aã]o|Inclu[íi]d|Acrescid|Acrescentad|Restabelecid|Revigorad|Alterad|Renumerad|Vide|Regulament|Vig[êe]ncia|Produ[cç][aã]o)"
    r"[^()]{0,200}?\b(1[89]\d\d|20\d\d)\s*\)", re.I)


def _ha_anotacao_posterior_a_revogacao(nota: str, texto_do_ato: str) -> bool:
    """Caso do Decreto 10.546/1913 (cabeçalho "revogado" em 1991, regulamento restabelecido e alterado em 2002 sem nota no
    cabeçalho): se o corpo traz anotação de ato de ano POSTERIOR ao do ato revogador (redação dada, incluído, vide, restabelecido ...), a
    nota do cabeçalho não conta a história inteira e nada se declara. Sem ano legível na nota: idem."""
    anos = [int(a) for a in re.findall(r"\b(1[89]\d\d|20\d\d)\b", nota)]
    if not anos:
        return True
    return any(int(a) > max(anos) for a in _ANOTACAO_COM_ANO.findall(texto_do_ato))


_PRIMEIRO_ARTIGO = re.compile(r"\s*(?:art(?:igo)?\.?\s*1\s*[ºo°.]?(?![0-9])|art(?:igo)?\.?\s+[úu]nico)", re.I)


def _texto_antes_do_primeiro_artigo(root) -> str:
    """Todo o texto de `<main>` anterior ao primeiro artigo, menos a epígrafe e os parágrafos da ementa."""
    main = next(root.iter("main"), None)
    if main is None:
        return ""
    partes: list[str] = []
    for el in main.iter():
        if not isinstance(el.tag, str) or el.tag in ("script", "style"):
            continue
        linha = [el, *el.iterancestors()]
        if any(isinstance(a.tag, str) and ((a.tag == "h1" and "epigrafe" in (a.get("class") or "").split())
                                           or (a.tag == "p" and any("ementa" in (b.get("class") or "").split() for b in a.iterancestors())))
               for a in linha):
            continue
        if el.tag == "p" and _PRIMEIRO_ARTIGO.match("".join(el.itertext())):
            break
        if el.text:
            partes.append(el.text)
        if el.tail and el is not main:
            partes.append(el.tail)
    return " ".join(partes)


def _eh_documento_do_portal_novo(root) -> bool:
    """Só o HTML do portal novo declara metadados `sagitario:*` no `<head>`; o HTML clássico do Planalto não."""
    return bool(root.xpath("//head/meta[starts-with(@name, 'sagitario:')]"))


def _epigrafe_do_portal_novo(root, title: str, ementa: str | None) -> tuple[str, str | None]:
    """No portal novo a epígrafe e a ementa saem dos parágrafos e vão para `<h1 class="epigrafe">` e `<div class="ementa">`; o corpo
    começa com remissões ("(Vide Decreto nº 12.174, de 2024)") que o extrator de título, que só olha parágrafos, tomaria por epígrafe.
    Só age em documento do portal novo; qualquer outra página sai exatamente como antes."""
    if not _eh_documento_do_portal_novo(root):
        return title, ementa
    h1 = root.xpath("//h1[contains(concat(' ', normalize-space(@class), ' '), ' epigrafe ')]")
    if not h1:
        return title, ementa
    epigrafe = " ".join("".join(h1[0].itertext()).split())
    if not epigrafe:
        return title, ementa
    paragrafos = root.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' ementa ')]//p")
    texto_ementa = " ".join(" ".join("".join(p.itertext()).split()) for p in paragrafos).strip()
    return epigrafe.rstrip("."), (texto_ementa or ementa)


def situacao_declarada_no_cabecalho(root) -> dict | None:
    """`{"situacao": "revogada", "texto": <notas do portal>, "ato_revogador": <ato da primeira nota>}` ou None. Só no documento do
    portal novo, com `<main>`. TODA unidade de texto anterior ao articulado tem de ser nota simples de revogação ou item neutro do catálogo
    (notas sem palavra de ressalva); qualquer outra coisa ao lado (ressalva, revigoração, nota de outra forma, texto não classificado):
    None, e a obra fica como antes."""
    if not _eh_documento_do_portal_novo(root):
        return None
    riscadas: list[str] = []
    unidades = _unidades_antes_do_articulado(root, [], riscadas)
    if unidades is None or any(r.strip() for r in riscadas):
        return None  # nota riscada no cabeçalho (Decretos 42.290/1957 e 94.235/1987: a revogação foi tornada sem efeito)
    notas: list[str] = []
    for u in unidades:
        texto = re.sub(r"\s+", " ", u.replace("\xa0", " ")).strip(" ()")
        if not texto:
            continue
        if _nota_simples_de_revogacao(texto):
            notas.append(texto)
        elif _NOTA_QUE_VETA_A_SITUACAO.search(texto) or not _nota_do_cabecalho_neutra(texto):
            return None
    notas = list(dict.fromkeys(notas))
    if not notas or _NOTA_QUE_VETA_A_SITUACAO.search(_texto_antes_do_primeiro_artigo(root)):
        return None  # a área lida acima acaba no primeiro parágrafo não classificado; a ressalva pode estar nele ("Vigência restaurada pelo ...")
    ato = re.sub(r"^revogad[oa]s?(?: pel[oa]| por)?\s*", "", notas[0], flags=re.I).strip(" .;,")
    return {"situacao": "revogada", "texto": "; ".join(notas), "ato_revogador": ato or None}


# O portal às vezes junta num só `<p>` vários dispositivos irmãos, cada um na sua LINHA do fonte, com rótulo
# só no primeiro (Lei 6.404/1976, art. 137, III: "a) mudança do objeto social ...;\n b) redução do dividendo obrigatório; ou\n c) participação
# em grupo de sociedades;"). Lido como está, a alínea a) é servida com o texto de b) e c), que deixam de existir, sem pendência. Separa só com
# quatro provas juntas: o parágrafo abre com rótulo de alínea, inciso ou parágrafo; numa quebra de linha do próprio parágrafo vem o rótulo
# SEGUINTE da mesma série; o que vem antes terminou (pontuação final, "; e", "; ou", ou nota entre parênteses); e depois do rótulo não vem
# remissão ("§ 2º do art. 5º" numa linha nova é remissão, não dispositivo). Só em nó de texto direto do parágrafo. Fora disso nada muda.
_IRMAO_ABRE = {
    "ali": re.compile(r"\s*[“\"']?([a-z])\)\s"),
    "inc": re.compile(r"\s*[“\"']?([IVXLCDM]{1,9})\s*[-–—]\s"),
    "par": re.compile(r"\s*[“\"']?§\s*(\d{1,3})[ºo°]?[\s.\-–]"),
}
_IRMAO_NA_LINHA = {
    # (quebra de linha)(recuo)(rótulo): a quebra pode estar no fim do elemento anterior ("<i>\n</i>   b) ..."), e aí o grupo 1 vem vazio
    "ali": re.compile(r"(\n|^)[ \t\xa0]*([a-z])\)[ \t\xa0]+(?=\S)"),
    "inc": re.compile(r"(\n|^)[ \t\xa0]*([IVXLCDM]{1,9})[ \t\xa0]*[-–—][ \t\xa0]+(?=\S)"),
    "par": re.compile(r"(\n|^)[ \t\xa0]*§[ \t\xa0]*(\d{1,3})[ºo°]?[ \t\xa0.\-–]+(?=\S)"),
}
# parágrafo de verdade começa por maiúscula, aspas ou nota ("§ 2º A lei ...", "§ 3º (VETADO)"); "§ 2º do art. 5º" em linha nova é remissão
_PARAGRAFO_COMECA = re.compile(r"[A-ZÁÉÍÓÚÂÊÔÃÕÀÇ(“\"']")
_SEGMENTO_TERMINADO = re.compile(r"(?:[.;:!?]|;\s*(?:e|ou)|\))\s*$", re.I)


def _ordem_do_irmao(tipo: str, rotulo: str) -> int | None:
    if tipo == "ali":
        return ord(rotulo) - 96
    if tipo == "par":
        return int(rotulo)
    try:
        n = roman_to_int(rotulo)
    except (ValueError, KeyError):
        return None
    return n if int_to_roman(n) == rotulo else None


def _resta_irmao_no_segmento(tipo: str, ordem: int, segmento: str) -> bool:
    """O segmento do irmão de número `ordem` ainda traz, no meio do texto, o rótulo do irmão seguinte? Na dúvida, sim: o parágrafo não se separa."""
    plano = _normalize_ws(segmento.replace("\xa0", " "))
    if tipo == "ali":
        if ordem + 1 > 26:
            return False
        return re.search(r"(?<![0-9A-Za-zÀ-ÿ])" + chr(96 + ordem + 1) + r"\)", plano[2:]) is not None
    if tipo == "par":
        return re.search(r"§\s*" + str(ordem + 1) + r"[ºo°]?(?![0-9])", plano[2:]) is not None
    return re.search(r"(?<![0-9A-Za-zÀ-ÿ])" + int_to_roman(ordem + 1) + r"\s*[-–—]", plano[2:]) is not None


def _separa_irmaos_empacotados(root) -> int:
    """Devolve quantos dispositivos saíram de dentro do parágrafo de um irmão. Duas fases: primeiro o plano inteiro do parágrafo
    (todos os cortes e o texto de cada segmento), conferido; só depois a árvore muda."""
    separados = 0
    for p in list(root.iter("p")):
        if _tem_bloco_aninhado(p) or any(a.tag == "p" for a in p.iterancestors()):
            continue
        inteiro = "".join(p.itertext())
        if "\n" not in inteiro:
            continue
        tipo, primeiro = next(((t, _ordem_do_irmao(t, m[1])) for t, r in _IRMAO_ABRE.items() if (m := r.match(inteiro))), (None, None))
        if tipo is None or primeiro is None:
            continue
        donos: list = [None, *[f for f in p]]  # None = o texto inicial do parágrafo; elemento = a cauda dele (depois do conteúdo dele)
        cortes: list[tuple[int, int, int]] = []  # (índice do dono, início do corte no nó de texto, tamanho da quebra de linha)
        segmentos: list[str] = []
        segmento, atual = "", primeiro
        for i, dono in enumerate(donos):
            if dono is not None and isinstance(dono.tag, str):
                segmento += "".join(dono.itertext())
            texto = (p.text if dono is None else dono.tail) or ""
            pos = 0
            while True:
                corte = None
                for m in _IRMAO_NA_LINHA[tipo].finditer(texto, pos):
                    antes = segmento + texto[pos:m.start()]
                    if not m[1] and (dono is None or not antes.rstrip(" \t\xa0").endswith("\n")):
                        continue  # começo do nó de texto que não é começo de linha
                    if (_ordem_do_irmao(tipo, m[2]) == atual + 1 and _SEGMENTO_TERMINADO.search(antes)
                            and (tipo != "par" or _PARAGRAFO_COMECA.match(texto[m.end():]))):
                        corte = m
                        break
                if corte is None:
                    segmento += texto[pos:]
                    break
                segmentos.append(segmento + texto[pos:corte.start()])
                cortes.append((i, corte.start(), len(corte[1])))
                segmento, atual, pos = "", atual + 1, corte.start() + len(corte[1])
        segmentos.append(segmento)
        if not cortes or any(_resta_irmao_no_segmento(tipo, primeiro + k, seg) for k, seg in enumerate(segmentos)):
            continue
        cauda, classe = p.tail, "sem-recuo" in (p.get("class") or "").split()
        for k, (i, inicio, quebra) in enumerate(reversed(cortes)):  # de trás para a frente: o que vem depois do corte ainda está no parágrafo
            dono = donos[i]
            texto = (p.text if dono is None else dono.tail) or ""
            novo = etree.Element("p")
            if classe:
                novo.set("class", "sem-recuo")
            novo.text = texto[inicio + quebra:]
            if dono is None:
                p.text = texto[:inicio]
            else:
                dono.tail = texto[:inicio]
            for filho in donos[i + 1:]:
                if filho.getparent() is p:
                    novo.append(filho)  # o lxml move o filho com a cauda dele
            novo.tail = cauda if k == 0 else "\n"
            p.tail = "\n"
            p.addnext(novo)
        separados += len(cortes)
    return separados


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
    start = ctx.doc_len
    ctx.doc_parts.append(full_chunk)
    ctx.doc_len += len(full_chunk)
    ctx.doc_parts.append("\n")
    ctx.doc_len += 1
    end = start + len(full_chunk)
    extra = _normalize_ws(text)
    if extra:
        target.text = _normalize_ws(f"{target.text} {extra}")
    target.span = (target.span[0], end)
    return True


def parse_html_devices(
    html_text: str,
    *,
    base_url: str | None = None,
    collect_orphans: bool = True,
    max_input_bytes: int = DEFAULT_MAX_INPUT_BYTES,
    max_nesting: int = DEFAULT_MAX_NESTING,
    # Uso interno: quais normalizações do portal aplicar e se esta chamada decide entre as leituras
    _juntar: bool = True,
    _separar: bool = True,
    _decidir: bool = True,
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
    html_de_entrada = html_text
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
    parser = etree.HTMLParser(huge_tree=False, no_network=True, recover=True)
    root = lhtml.fromstring(html_text, parser=parser)
    juntados = separados = 0
    if _eh_documento_do_portal_novo(root):  # só no HTML do portal novo, antes de qualquer leitura
        juntados = _junta_paragrafo_partido_em_remissao(root) if _juntar else 0
        separados = _separa_irmaos_empacotados(root) if _separar else 0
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
    title, ementa = _epigrafe_do_portal_novo(root, title, ementa)
    # Planalto às vezes quebra <p> com </font> órfão: "Art 9º" fica em
    # //body/font fora de qualquer <p>. Inclui esses blocos na ordem do documento.
    blocks, merged_by_id, fronteira_ids = _iter_device_blocks(root, base_url)
    ctx = _Ctx()
    ctx.issues.extend(early_issues)
    ctx.ato_revogado_no_cabecalho = _ato_revogado_no_cabecalho(root, blocks)
    ctx.ato_e_medida_provisoria = bool(re.match(r"\s*(?:MEDIDA\s+PROVIS|MPV\b)", title or "", re.I))
    textos = [merged_by_id.get(id(el)) or paragraph_plain_text(el) for el in blocks]
    ctx.ato_de_vigencia_temporaria = _ato_de_vigencia_temporaria(blocks, textos, fronteira_ids)
    # o que não é comprovadamente do próprio ato
    ctx.nao_proprio = _blocos_nao_proprios(blocks, textos, fronteira_ids)
    ctx.ordem = _OrdemDoDocumento(root, blocks)
    ctx.blocos_fonte = blocks
    ctx.blocos_mesclados = {i for i, el in enumerate(blocks) if id(el) in merged_by_id}
    prev_in_bq = False
    ultimo_com_texto = -1  # índice do último bloco com texto já percorrido

    for idx, el in enumerate(blocks):
        bloco_anterior = ultimo_com_texto
        ctx.bloco_atual = idx
        if id(el) in fronteira_ids:
            ultimo_com_texto = idx
            trecho = _normalize_ws(paragraph_plain_text(el))[:160]
            if _rotulo_sem_separador(trecho) and not _fonte_orfa_parece_dispositivo(el):
                receptor = _receptor_do_bloco_sem_rotulo(ctx)
                ctx.issues.append(Issue("ROTULO_SEM_SEPARADOR", receptor, trecho, blocking_scope="provision" if receptor else None))
                continue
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
        full_plain = textos[idx]
        if not full_plain:
            continue
        ultimo_com_texto = idx

        # fecho do ato (local e data, assinaturas, aviso do DOU, rodapé): bloco editorial, sem marca no último
        # artigo. Só abre quando o último dispositivo é comprovadamente do ato e o texto dele termina no bloco rotulado.
        forca = _ancora_de_fecho(el, full_plain) if idx >= ctx.fecho_ate and not merged else None
        if (forca is None and idx >= ctx.fecho_ate and not merged and len(full_plain) <= 300 and _FORMULA_DE_EXECUCAO.fullmatch(full_plain)
                and _classify_line(full_plain) is None):
            seguinte = next((j for j in range(idx + 1, len(blocks)) if textos[j]), None)
            if seguinte is not None and id(blocks[seguinte]) not in fronteira_ids and _ancora_de_fecho(blocks[seguinte], textos[seguinte]):
                forca = "forte"
        if (forca and ctx.provisions and ctx.dispositivo_bloco is not None
                and not ctx.nao_proprio[idx] and not ctx.nao_proprio[ctx.dispositivo_bloco[0]] and not ctx.depois_do_fecho
                and not ctx.abertos_por_aspas & {ctx.art_path, ctx.last_device_path}
                and (fim := _fim_do_fecho(ctx, blocks, textos, idx, forca, fronteira_ids))
                and _ultimo_dispositivo_inteiro_e_so_dele(ctx, blocks, textos, idx)
                and _texto_do_ultimo_dispositivo_delimitado(ctx)):
            ctx.fecho_ate = fim
            ctx.fecho_dispositivo = ctx.last_device_path  # o dispositivo que receberia as marcas das linhas do fecho
            # o que vier depois do fecho sem rótulo de dispositivo não continua o último dispositivo anterior a ele
            ctx.last_device_path = ctx.dispositivo_bloco = ctx.pena_bloco = ctx.inc_bloco = None
        if (forca == "forte" or idx < ctx.fecho_ate or _fecho_segundo_o_portal(el)):
            # até a troca de escopo: dispositivo rotulado depois do fecho (reconhecido aqui ou marcado pelo portal) é de texto anexo ao ato
            ctx.depois_do_fecho = True
        if idx < ctx.fecho_ate:
            if ctx.in_quote:
                _exit_quote_mode(ctx)
            if ctx.fecho_dispositivo and _classify_unlabeled_paragraph(full_plain) == "uncertain":
                ctx.liberados.add(ctx.fecho_dispositivo)  # esta linha marcaria o dispositivo: a regra tirou a marca dele
            if _rotulo_sem_separador(full_plain) and (receptor := _receptor_do_bloco_sem_rotulo(ctx)):
                ctx.liberados.add(receptor)  # idem a marca `ROTULO_SEM_SEPARADOR` que a leitura anterior punha por célula de quadro depois das assinaturas
            _record_editorial(ctx, full_plain, full_plain, uncertain=False)
            continue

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
            ctx.depois_do_fecho = False  # corpo novo (anexo com cabeçalho, ADCT)
            ctx.dispositivo_bloco = ctx.pena_bloco = None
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

        if kind is None and mixed is None and (achado := _inciso_entre_vizinhos(
                ctx, blocks, idx, bloco_anterior, cleaned, full_plain, merged_by_id, fronteira_ids, base_url)):
            # "II processar ..." entre "I - ..." e "III - ...": lido como o inciso II, como se trouxesse o travessão
            # (mesma rasura e mesmas notas do bloco). O caminho fica registrado em issue informativa, sem bloqueio.
            n_inc, corpo_inc = achado
            path = re.sub(r"\.(inc|ali|item)[\w-]+$", "", ctx.par_path or ctx.art_path) + f".inc{n_inc}"
            ctx.pending_rubrica = None
            ctx.liberados.update((ctx.inc_path, path))
            ctx.inc_path = path
            ctx.ali_path = None
            _append_redaction(ctx, path, f"Inciso {int_to_roman(n_inc)}", corpo_inc, struck, annotations, full_plain)
            ctx.inc_bloco = (idx, path, False)  # rótulo lido pela vizinhança não serve de vizinho regular a outro
            ctx.issues.append(Issue("INCISO_LIDO_ENTRE_VIZINHOS", path, cleaned[:160]))
            continue

        if kind is None and mixed is None and cleaned:
            # linha de pena do dispositivo anterior; rubrica do artigo/parágrafo seguinte
            if _linha_de_pena(ctx, blocks, textos, fronteira_ids, idx, bloco_anterior, cleaned, full_plain, merged, struck, annotations):
                continue
            if (not _nao_delimitado(ctx, ctx.last_device_path or "", blocks, textos, ctx.ordem, ate=idx)
                    and _rubrica_antes_de_dispositivo(ctx, blocks, textos, fronteira_ids, idx, bloco_anterior, cleaned, full_plain, merged,
                                                      base_url)):
                if _classify_unlabeled_paragraph(cleaned) == "uncertain":
                    ctx.liberados.add(ctx.last_device_path)  # a leitura anterior marcava o dispositivo anterior por causa desta linha
                ctx.doc_parts.append(full_plain)
                ctx.doc_len += len(full_plain) + 1
                ctx.doc_parts.append("\n")
                continue
            if (ctx.pena_bloco and ctx.pena_bloco[0] == bloco_anterior and ctx.pena_bloco[2] and ctx.last_device_path == ctx.pena_bloco[1]
                    and ctx.last_device_path in ctx.liberados and _classify_unlabeled_paragraph(cleaned) == "continuation"):
                # depois da linha de pena terminada o tipo está completo: o bloco não entra no texto do dispositivo. A marca que a leitura anterior
                # punha nele (pela linha de pena, que esta regra anexou) volta. Dispositivo que a leitura anterior servia sem marca não passa aqui.
                _record_editorial(ctx, cleaned, full_plain, uncertain=True)
                continue

        if kind is None:
            if cleaned and _rotulo_sem_separador(cleaned) and (receptor := _receptor_do_bloco_sem_rotulo(ctx)):
                ctx.issues.append(Issue("ROTULO_SEM_SEPARADOR", receptor, cleaned[:160], blocking_scope="provision"))
            # Continuação sem rótulo → agrega ao dispositivo anterior
            if cleaned and ctx.last_device_path:
                # registra o que foi anexado ao último dispositivo, para o fecho saber onde o texto dele termina
                alvo_prov = ctx.provisions.get(ctx.last_device_path)
                antes = [(r, r.text, r.span) for r in alvo_prov.redactions] if alvo_prov else []
                inicio_doc = ctx.doc_len
                if _append_continuation(ctx, cleaned, full_plain):
                    for redacao, texto_antes, span_antes in antes:
                        if redacao.text != texto_antes:
                            ctx.juntas_nao_provadas.setdefault(id(redacao), []).append(inicio_doc)  # junta que nada prova
                            ctx.continuacoes.append({"redacao": redacao, "texto_antes": texto_antes, "span_antes": span_antes,
                                                     "texto": _normalize_ws(cleaned), "span": (inicio_doc, inicio_doc + len(full_plain))})
                    if annotations:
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
                anns = annotations or l_anns
                _append_redaction(ctx, path, label, s_clean, True, [], full_plain)
                _append_redaction(ctx, path, label, l_clean or body, False, anns, full_plain)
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
            # este inciso só serve de vizinho anterior se o rótulo é regular e o texto dele terminou
            ctx.inc_bloco = (idx, path, mixed is None and _numero_de_inciso_regular(kind) is not None
                             and _vizinho_regular(el, full_plain, merged) and bool(_ITEM_FECHADO.search(cleaned or full_plain)))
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

    if ctx.in_quote:
        _exit_quote_mode(ctx)

    doc_text = "".join(ctx.doc_parts)
    provisions = list(ctx.provisions.values())
    # dispositivo de que uma regra tirou marca, mas cujo caminho (ele, ancestral ou descendente) também
    # recebeu redação de texto que não é comprovadamente do ato (artigo de tratado ou de lei transcrita com o mesmo número): a marca volta
    for liberado in sorted(c for c in ctx.liberados if c in ctx.provisions):
        if any(q == liberado or q.startswith(liberado + ".") or liberado.startswith(q + ".") for q in ctx.caminhos_nao_proprios):
            ctx.issues.append(Issue("UNCERTAIN_CONTINUATION", liberado, "caminho também usado por texto que não é comprovadamente do ato",
                                    blocking_scope="provision"))
    # tirar a marca de um dispositivo libera a leitura dele, dos ancestrais e dos descendentes; se o texto de
    # algum deles não é comprovadamente inteiro e só dele (`_nao_delimitado`), a marca que a leitura anterior punha volta: no próprio dispositivo
    # (problema nele ou em ancestral), ou no descendente que tem o problema. Só `ctx.liberados`: nada que a leitura anterior servia sem marca; e
    # só onde ainda não há marca que já impeça a leitura.
    marcados = {i.path for i in ctx.issues if i.path and i.blocking_scope == "provision"}

    def sem_leitura(caminho: str) -> bool:
        return (caminho in marcados or any(a in marcados for a in _ancestrais(caminho))
                or any(m.startswith(caminho + ".") for m in marcados))

    motivos: dict[str, str | None] = {}
    for liberado in sorted(c for c in ctx.liberados if c in ctx.provisions):
        if liberado in marcados or any(a in marcados for a in _ancestrais(liberado)):
            continue  # marca nele ou em ancestral: ele e todos os descendantes já estão sem leitura
        for c in [liberado, *_ancestrais(liberado)]:
            if c not in motivos:
                motivos[c] = _nao_delimitado(ctx, c, blocks, textos, ctx.ordem)
            if motivos[c]:
                ctx.issues.append(Issue("UNCERTAIN_CONTINUATION", liberado, f"texto não delimitado: {motivos[c]}", blocking_scope="provision"))
                marcados.add(liberado)
                break
        else:
            for c in [q for q in ctx.provisions if q.startswith(liberado + ".")]:
                if c not in motivos:
                    motivos[c] = _nao_delimitado(ctx, c, blocks, textos, ctx.ordem)
                if motivos[c] and not sem_leitura(c):
                    ctx.issues.append(Issue("UNCERTAIN_CONTINUATION", c, f"texto não delimitado: {motivos[c]}", blocking_scope="provision"))
                    marcados.add(c)
    for prov in provisions:  # redação viva VAZIA depois de uma riscada: o texto novo se perdeu; não serve como vigente
        vivas = [r for r in prov.redactions if not r.struck]
        if (vivas and not vivas[-1].text.strip() and any(r.struck for r in prov.redactions if r.order < vivas[-1].order)
                and not any(a.kind in ("revogado", "veto") for a in vivas[-1].annotations)):
            ctx.issues.append(Issue("REDACAO_VIVA_VAZIA", prov.path,
                                    "redação vigente sem texto depois de uma redação riscada", blocking_scope="provision"))
        # texto vigente que traz a fórmula da promulgação ou o aviso do DOU engoliu o fecho do ato
        if vivas and (_FORMULA_DA_PROMULGACAO.search(vivas[-1].text) or _FECHO_DOU.search(vivas[-1].text)):
            ctx.issues.append(Issue("UNCERTAIN_CONTINUATION", prov.path, "fecho do ato no texto do dispositivo",
                                    blocking_scope="provision"))
    if ((declarada := situacao_declarada_no_cabecalho(root)) is not None
            and not _ha_anotacao_posterior_a_revogacao(declarada["texto"], doc_text)):
        ctx.editorial_blocks.append(EditorialBlock(json.dumps(declarada, ensure_ascii=False, sort_keys=True), (0, 0), BLOCO_SITUACAO_DO_ATO))
    resultado = (title, ementa, doc_text, provisions, ctx.issues, ctx.amendments, ctx.editorial_blocks)
    if not _decidir:  # leitura interna (juntar/separar): SEM as marcas de redação do upstream
        return resultado
    if not (juntados or separados):
        return _com_as_marcas_de_redacao(resultado)

    # A normalização só completa texto e cria os caminhos que ela mesma prova. Decide-se primeiro a junção
    # (contra nenhuma regra), depois a separação (contra o que a junção deixou); recusada, o ato fica com a leitura anterior. No fim, todo
    # dispositivo que existia bloqueado na leitura sem regra nenhuma continua bloqueado.
    def ler(juntar: bool, separar: bool):
        return parse_html_devices(html_de_entrada, base_url=base_url, collect_orphans=collect_orphans, max_input_bytes=max_input_bytes,
                                  max_nesting=max_nesting,
                                  _juntar=juntar, _separar=separar, _decidir=False)

    sem_regra = ler(False, False)

    def aceita(anterior: tuple, candidata: tuple) -> bool:
        """A candidata passa nas recusas E, já com as marcas repostas, não tira resposta de ninguém."""
        return (not _normalizacao_recusada(anterior, candidata)
                and not _tira_resposta(sem_regra, _mantem_os_bloqueios(sem_regra, candidata)))

    final = sem_regra
    if juntados:
        candidata = resultado if not separados else ler(True, False)
        if aceita(sem_regra, candidata):
            final = candidata
    if separados:
        juntou = final is not sem_regra
        candidata = resultado if (juntou or not juntados) else ler(False, True)
        if aceita(final, candidata):
            final = candidata
    escolhida = final if final is sem_regra else _mantem_os_bloqueios(sem_regra, final)
    if escolhida is not sem_regra:
        # Nenhuma marca de redação do upstream se perde, nunca. Se alguma marca da leitura sem regra não puder ficar no MESMO
        # caminho da leitura final (o caminho deixou de existir: a normalização moveu o parágrafo), a normalização é recusada para o ato: ele fica como antes.
        caminhos = {p.path for p in escolhida[3]}
        if any(m.path not in caminhos for m in _marcas_de_redacao(sem_regra[3])):
            escolhida = sem_regra
    return _com_as_marcas_de_redacao(escolhida, sem_regra)


def _ancestrais(path: str) -> list[str]:
    escopo, barra, resto = path.rpartition("/")
    partes = resto.split(".")
    return [escopo + barra + ".".join(partes[:n]) for n in range(1, len(partes) + 1)]


def _marcas_de_bloqueio(leitura: tuple) -> dict[str, list[Issue]]:
    """Caminho -> marcas que o bloqueiam: as do leitor e as duas sentinelas de colisão do perfil (`DUPLICATE_CURRENT`, `ORDER`), que o
    invólucro só acrescenta depois. O critério de marca é o da fachada (`verify._provision_blocking_issues`): `blocking_scope` de
    dispositivo ou código de bloqueio de dispositivo."""
    from freoa_verifica.parsers.model import PROVISION_BLOCKING_CODES
    from freoa_verifica.parsers.sentinel import _article_order, _duplicate_current

    marcas: dict[str, list[Issue]] = {}
    for i in [*leitura[4], *_duplicate_current(leitura[3]), *_article_order(leitura[3])]:
        if i.path and (i.blocking_scope == "provision" or i.code in PROVISION_BLOCKING_CODES):
            marcas.setdefault(i.path, []).append(i)
    return marcas


def _tira_resposta(base: tuple, final: tuple) -> bool:
    """Algum dispositivo que a FACHADA respondia na `base` continua existindo no `final`, com a mesma redação, e deixa de responder? A fachada recusa o
    dispositivo com marca nele, em ancestral OU em descendente (`verify._provision_blocking_issues`): a marca reposta num inciso novo
    tirava a resposta do caput que respondia."""
    def responde(path: str, marcados: tuple) -> bool:
        return not any(m == path or path.startswith(m + ".") or path.startswith(m + "/") or m.startswith(path + ".") or m.startswith(path + "/")
                       for m in marcados)

    def vivas(p) -> list[str]:
        return [(r.text or "").strip() for r in p.redactions if not r.struck]

    marcas_base, marcas_final = tuple(_marcas_de_bloqueio(base)), tuple(_marcas_de_bloqueio(final))
    no_final = {p.path: p for p in final[3]}
    # só conta a resposta que era a MESMA: se a redação mudou, a base servia o texto cortado ou com pedaço alheio, e ficar sem resposta
    # (o filho que voltou para baixo dele veio de lugar bloqueado) não é perder resposta certa
    return any(p.path in no_final and responde(p.path, marcas_base) and not responde(p.path, marcas_final)
               and vivas(p) == vivas(no_final[p.path]) for p in base[3])


_ROTULO_EDITORIAL_NO_FIM = re.compile(
    r"(?:\bVig[êe]ncia|\bProdu[cç][aã]o\s+de\s+efeitos?|\bRegulamento|\bVide\b[^.;]{0,80}|\bTexto\s+compilado|\bMensagem\s+de\s+veto)\s*\)?\s*$", re.I)


def _normalizacao_recusada(base: tuple, nova: tuple) -> bool:
    """A leitura `nova` (com a normalização) é recusada frente à `base` (sem ela), e o ato fica com a `base`, em três casos:

    1. um dispositivo que respondia na `base` (existia, sem marca própria nem de ancestral) continua existindo na `nova` e deixa de
       responder, por qualquer marca: redação concorrente (Lei 2.919/1914), `MIXED_STRIKE` (Lei 6.136/1974, art. 2º e §§), continuação
       incerta vinda de longe (Decreto 11.869/2023, art. 4º). A normalização não tira resposta de quem respondia.
    2. o ato é COMPOSTO e a `nova` tem caminho novo sem marca. Composto = algum dispositivo anuncia alteração de outro ato, ou algum ARTIGO
       tem redação concorrente ou está fora de ordem (anexo de numeração própria): nesses atos o leitor ainda atribui ao corpo artigos do
       ato transcrito ou do regulamento anexo (defeito anterior a estas regras), e um caminho novo ali pode ser texto alheio (Decretos
       11.948/2024, 12.712/2025, 4.954/2004, 12.815/2026)."""
    marcas_base, marcas_nova = _marcas_de_bloqueio(base), _marcas_de_bloqueio(nova)
    caminhos_base = {p.path for p in base[3]}

    def livre(path: str, marcas: dict) -> bool:
        return not any(a in marcas for a in _ancestrais(path))

    for p in nova[3]:
        if p.path in caminhos_base and livre(p.path, marcas_base) and not livre(p.path, marcas_nova):
            return True
    # 3. um dispositivo livre na `nova` passa a ter redação terminada em rótulo editorial ("... de 2018. Vigência"): o link de nota veio
    #    colado no pedaço juntado e o leitor não o tirou (Decreto 11.341/2023, Anexo I, art. 8º, X; Decreto 12.694/2025, Anexo I, art. 22).
    redacoes_base = {p.path: {(r.text or "").strip() for r in p.redactions} for p in base[3]}
    for p in nova[3]:
        if livre(p.path, marcas_nova) and any(
                not r.struck and _ROTULO_EDITORIAL_NO_FIM.search(r.text or "") and (r.text or "").strip() not in redacoes_base.get(p.path, ())
                for r in p.redactions):
            return True
    composto = (any(_anuncia_alteracao_de_outro_ato(r.text or "") for p in nova[3] for r in p.redactions)
                or any(len(_ancestrais(c)) == 1 and any(i.code in ("DUPLICATE_CURRENT", "ORDER") for i in ms) for c, ms in marcas_nova.items()))
    return composto and any(p.path not in caminhos_base and livre(p.path, marcas_nova) for p in nova[3])


def _mantem_os_bloqueios(base: tuple, nova: tuple) -> tuple:
    """A normalização nunca DESBLOQUEIA. O que estava bloqueado na leitura sem regra nunca teve o texto
    conferido (Decretos 11.907/2024 e 12.694/2025: alíneas antes sob `ORDER` saíam com o rótulo "Vigência" e o título da seção seguinte
    dentro da redação). Dois casos, e nos dois a marca que o texto tinha é repetida na leitura nova:

    1. o dispositivo existia bloqueado (marca própria ou de ancestral) e na nova ficaria livre no MESMO caminho;
    2. o caminho é novo e o texto dele NÃO respondia na base. Fica livre só o caminho novo cujo texto comprovadamente já era servido: o
       mesmo texto em outro caminho (o parágrafo que respondia sob o artigo falso e volta ao artigo certo), o texto que respondia cortado
       e vem completo, e o irmão separado de um dispositivo que respondia (as alíneas da Lei 6.404). O resto nasce bloqueado: com a marca
       do dispositivo bloqueado de onde o texto veio, ou, sem origem identificável, com `UNCERTAIN_CONTINUATION`."""
    marcas_base, marcas_nova = _marcas_de_bloqueio(base), _marcas_de_bloqueio(nova)
    caminhos_base = {p.path for p in base[3]}

    def vivo(p) -> str:
        return " ".join(r.text for r in p.redactions if not r.struck).strip()

    def marca_que_bloqueia(path: str, marcas: dict):
        return next((marcas[a][0] for a in _ancestrais(path) if a in marcas), None)

    repetidas: list[Issue] = []
    ja: set[str] = set()

    def repete(caminho: str, marca: Issue, origem: str) -> None:
        if caminho not in ja:
            ja.add(caminho)
            repetidas.append(Issue(marca.code, caminho, f"mantida da leitura sem a normalização do portal{origem}: {marca.detail}"[:300],
                                   blocking_scope="provision"))

    caminhos_nova = {p.path for p in nova[3]}
    for caminho, marcas in marcas_base.items():  # caso 1: a marca volta ao próprio caminho marcado (os descendentes seguem o ancestral)
        if caminho in caminhos_nova and caminho not in marcas_nova:
            repete(caminho, marcas[0], "")
    # por REDAÇÃO, não pelo texto somado do dispositivo: o texto bloqueado costuma ser a segunda redação (concorrente) de um caminho falso
    bloqueados_na_base: dict[str, tuple[str, Issue]] = {}
    livres_na_base: set[str] = set()
    livres_por_pai: dict[str, set[str]] = {}
    for p in base[3]:
        marca = marca_que_bloqueia(p.path, marcas_base)
        for r in p.redactions:
            texto = (r.text or "").strip()
            if r.struck or not texto:
                continue
            if marca is None:
                livres_na_base.add(texto)
                livres_por_pai.setdefault(p.path.rpartition(".")[0], set()).add(texto)
            else:
                bloqueados_na_base.setdefault(texto, (p.path, marca))
    def ja_respondia(texto: str, caminho: str) -> bool:
        """O texto desta redação já era servido na base: igual em outro caminho (texto com pelo menos 30 caracteres: frase curta como "a
        Caixa Econômica Federal; e" repete-se no ato e não prova nada); ou completado (a base servia o começo
        dele, cortado); ou separado de um IRMÃO (estava dentro de uma redação que respondia sob o mesmo pai)."""
        if (len(texto) >= 30 and texto in livres_na_base) or any(len(x) >= 15 and texto.startswith(x) for x in livres_na_base):
            return True
        pai = caminho.rpartition(".")[0]
        return len(texto) >= 8 and any(texto in x for x in livres_por_pai.get(pai, ()))

    for p in nova[3]:  # caso 2: caminho novo só fica livre com TODA redação viva comprovadamente já servida
        if p.path in caminhos_base or marca_que_bloqueia(p.path, marcas_nova) is not None or any(a in ja for a in _ancestrais(p.path)):
            continue
        for r in p.redactions:
            texto = (r.text or "").strip()
            if r.struck or not texto or ja_respondia(texto, p.path):
                continue
            origem = bloqueados_na_base.get(texto) or next(
                (v for b, v in bloqueados_na_base.items() if len(b) >= 15 and texto.startswith(b)), None)
            if origem is not None:
                repete(p.path, origem[1], f"; o texto estava em {origem[0]}")
            else:
                repete(p.path, Issue("UNCERTAIN_CONTINUATION", p.path, "caminho novo cujo texto não respondia na leitura sem a normalização",
                                     blocking_scope="provision"), "")
            break
    if not repetidas:
        return nova
    return (*nova[:4], [*nova[4], *repetidas], *nova[5:])


def _com_as_marcas_de_redacao(leitura: tuple, sem_regra: tuple | None = None) -> tuple:
    """Acrescenta, sobre a leitura FINAL, as marcas de redação do upstream (0094). A escolha entre as leituras (juntar/separar)
    se faz sem elas: marca que só o upstream põe não pode fazer a guarda desistir da separação.
    União por construção: as marcas são calculadas sobre a leitura final E sobre a leitura sem regra nenhuma (`sem_regra`, a que o
    upstream faria); toda marca que existia num caminho de `sem_regra` continua nele se o caminho existe na final (a normalização nunca
    desbloqueia, como `_mantem_os_bloqueios`). A marca de mesmo código e caminho que o leitor já pôs (REDACAO_VIVA_VAZIA) não se repete."""
    candidatas = _marcas_de_redacao(leitura[3])
    if sem_regra is not None and sem_regra is not leitura:
        caminhos = {p.path for p in leitura[3]}
        candidatas += [m for m in _marcas_de_redacao(sem_regra[3]) if m.path in caminhos]
    ja = {(i.code, i.path) for i in leitura[4]}
    novas = []
    for m in candidatas:
        if (m.code, m.path) not in ja:
            ja.add((m.code, m.path))
            novas.append(m)
    return leitura if not novas else (*leitura[:4], [*leitura[4], *novas], *leitura[5:])


def _marcas_de_redacao(provisions: list) -> list[Issue]:
    """Redação vigente que não pode ser servida (0094, achados 1 e 8 do colega); nunca corrige o texto."""
    marcas = []
    for prov in provisions:
        if prov.ambiguous or not prov.redactions:
            continue
        vigente = next((r for r in reversed(prov.redactions) if not r.struck and not r.superseded_without_strike), None)
        if vigente is None:
            continue
        notas = {a.kind for a in vigente.annotations}
        if (not vigente.text.strip() and any(r.struck for r in prov.redactions)
                and not notas & {"revogado", "veto"}):
            # Texto novo perdido (</font> órfão tirou o fim do <p>): a redação viva vazia não é a vigente.
            marcas.append(Issue("REDACAO_VIVA_VAZIA", prov.path, "redação viva vazia depois de redação riscada",
                                blocking_scope="provision"))
        elif (m := _NOTA_EDITORIAL_TRUNCADA.search(vigente.text)) and not re.search(r"\b\d{4}\s*$", m.group(0)):
            # Só nota cortada no meio ("..., de 2", "(Vigência"); nota completa a que falta o ")" final não esconde
            # texto normativo (Lei 11.076, 29 provisões) e fica como estava.
            marcas.append(Issue("NOTA_EDITORIAL_TRUNCADA", prov.path, vigente.text[-80:], blocking_scope="provision"))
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
    anns = annotations or l_anns
    _append_redaction(ctx, path, label, s_clean, True, [], full_plain)
    _append_redaction(ctx, path, label, l_clean, False, anns, full_plain)
    ctx.issues.append(
        Issue(
            "MIXED_STRIKE",
            path,
            "parágrafo com segmentos riscados e não riscados",
            blocking_scope="provision",
        )
    )
