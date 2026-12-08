"""Leitura da cláusula de vigência do próprio ato (Task L2.1).

Módulo puro: sem rede, sem banco, sem relógio. Lê a frase "Esta Lei entra em vigor ..." dos dispositivos já
analisados e a classifica por GRAMÁTICA FECHADA: cada expressão regular precisa casar a frase INTEIRA do dispositivo
(texto vigente, sem o rótulo "Art. N" inicial). O que não casa é abstenção (`clausula_ilegivel`), nunca palpite.
Resposta errada é pior que abstenção, e `silencio` errado é o pior caso. Nenhuma função levanta por causa do texto.

Dois detectores amplos, ambos de "na dúvida, não":
- Radical de vigência fora da cláusula. Em qualquer texto de qualquer dispositivo (vigente, riscado, concorrente,
  revogado ou ambíguo; rubrica e títulos incluídos) que não seja a cláusula única lida por inteiro, TODA ocorrência
  do radical `vig` (vigor, vigora, vigência, vigente, viger, vige ...) bloqueia qualquer `Clausula`, salvo se coberta por
  uma MENÇÃO da lista fechada de `_spans_de_mencao`. A frase INTEIRA tem de caber numa forma segura: dono da menção (o
  próprio ato ou ato citado; sujeito explícito na subordinada), nenhum marcador de tempo fora do trecho (`_TEMPORAL` e
  marcadores da lista e "quando"/"enquanto"; em duração, "dias" e "até" não contam; condição com "se", "caso" ou "mediante" não
  barra), nenhum dispositivo do próprio ato na frase (menções de duração e subordinadas), comando de alteração só no início da
  frase e sem nada depois da expressão, adjetivo sem as formas listadas de entrar/pôr/colocar/tornar
  antes e com regente que não põe, tem ou declara em vigor. Não se enumeram regras: enumeram-se menções. Aspas soltas não
  escondem nada; o texto citado de outro ato vem separado do dispositivo no modelo (`QuotedAmendment`) e não faz parte da lista.
- Silêncio: só se afirma se nenhum texto do ato (todas as redações, rubrica, títulos) traz o radical `vig`, efeitos,
  eficácia, retroatividade, execução, marcador temporal ("a partir de", "a contar de", "desde") nem aplicação,
  obrigatoriedade, exigibilidade ou validade junto de prazo ou data.

A produção de efeitos não é vigência: sai à parte, por `ler_producao_de_efeitos`, e nunca vira `Clausula`.

Marcas (`Leitura.marcas`); as duas primeiras bloqueiam toda cláusula:
- `clausula_ilegivel`: frase de vigor que a gramática não lê inteira, ou radical de vigência fora da cláusula.
- `clausulas_multiplas`: duas ou mais cláusulas em dispositivos diferentes.
- `producao_de_efeitos_declarada`: o ato declara produção de efeitos (não bloqueia a cláusula; impede o silêncio).
- `silencio_nao_afirmado`: sem cláusula, mas algum texto menciona vigência, efeitos ou aplicação no tempo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Literal

from freoa_verifica.parsers.model import AmbiguousProvision, Provision, RevokedProvision


@dataclass(frozen=True)
class Termo:
    tipo: Literal["publicacao", "dias", "meses", "anos", "data_certa", "silencio"]
    valor: int | str | None


@dataclass(frozen=True)
class Clausula:
    dispositivo_fonte: str  # caminho do dispositivo que traz a frase ("" no silêncio)
    alvos: tuple[str, ...] | Literal["geral"]
    termo: Termo
    texto: str  # trecho literal do dispositivo (espaços normalizados); "" no silêncio


@dataclass(frozen=True)
class Leitura:
    clausulas: tuple[Clausula, ...]
    marcas: tuple[str, ...]
    motivos: tuple[tuple[str, str], ...] = ()  # (caminho, motivo) de cada abstenção
    producao_de_efeitos: tuple[dict, ...] = ()


# --- normalização -------------------------------------------------------------------------------------------------

_PREFIXO_ART = re.compile(r"^art(?:igo)?\.?\s*[0-9]+\s*[oº°]?(?:-[A-Za-z])?\s*[.\-–—:]?\s*", re.I)


def _sem_invisiveis(texto: str) -> str:
    """Sem os caracteres de formatação (categoria Cf: hífen discricionário U+00AD, espaço de largura zero, marcas de
    direção, BOM ...), que não aparecem na página e partiriam "vigor" ao meio (r1, achado 5)."""
    return "".join(c for c in texto if unicodedata.category(c) != "Cf") if not texto.isascii() else texto


def _limpar(texto: str) -> str:
    s = unicodedata.normalize("NFC", _sem_invisiveis(texto)).replace("‑", "-").replace("‐", "-")
    s = re.sub(r"\s+", " ", s).strip()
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


# --- referências a dispositivos do próprio ato --------------------------------------------------------------------

_ROM = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}
_ART = r"([0-9]+)o?(?:-([a-z]))?"
_ESTE_ATO = re.compile(r"\s+(?:desta|deste)\s+" + _NOUNS + "$")


def _art(num: str, letra: str | None) -> str:
    return f"art{int(num)}" + (f"-{letra.upper()}" if letra else "")


def _norm_especie(x: str) -> str:
    return x.replace("-", " ")


def _concorda(t: str, suj: str | None) -> bool:
    """Toda remissão "desta/deste X" tem de ser a espécie do sujeito da frase."""
    return all(suj is not None and _norm_especie(m.group(1)) == suj
               for m in re.finditer(r"\bd(?:esta|este)\s+(" + _NOUNS + r")\b", t))


def _refs(c: str, suj: str | None) -> tuple[str, ...] | None:
    """Caminhos dos dispositivos do próprio ato, lidos inteiros; None se qualquer item não for lido (outro ato, caput,
    intervalo de artigos, referência composta, item repetido)."""
    c = c.strip()
    if not _concorda(c, suj):  # "o art. 5º deste Código" numa Lei: outro ato
        return None
    c = _ESTE_ATO.sub("", c)
    c = re.sub(r"^(?:o|os|a|as)\s+", "", c)
    m = re.fullmatch(r"inciso\s+([ivx]+)\s+do\s+art(?:igo)?\.?\s*" + _ART, c)
    if m and m.group(1) in _ROM:
        return (f"{_art(m.group(2), m.group(3))}.inc{_ROM[m.group(1)]}",)
    m = re.fullmatch(r"(?:§|paragrafo)\s*([0-9]+)o?\s+do\s+art(?:igo)?\.?\s*" + _ART, c)
    if m:
        return (f"{_art(m.group(2), m.group(3))}.par{int(m.group(1))}",)
    m = re.fullmatch(r"paragrafo\s+unico\s+do\s+art(?:igo)?\.?\s*" + _ART, c)
    if m:
        return (f"{_art(m.group(1), m.group(2))}.parunico",)
    m = re.fullmatch(r"art(?:s|igos?)?\.?\s*(.+)", c)
    if not m:
        return None
    resto = re.sub(r"\bart(?:s|igos?)?\.?\s*(?=[0-9])", "", m.group(1))
    out = []
    for item in re.split(r"\s*,\s*|\s+e\s+", resto):
        ms = re.fullmatch(_ART, item)
        if not ms:
            return None
        out.append(_art(ms.group(1), ms.group(2)))
    return tuple(out) if len(set(out)) == len(out) else None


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


# Resto de uma declaração de efeitos: só data certa, primeiro dia do mês, ano ou exercício seguinte, ou a publicação.
_EF_REL = r"(?:o\s+)?primeiro\s+dia\s+d[oe]\s+(?:exercicio(?:\s+financeiro)?|mes|ano)\s+seguinte(?:\s+(?:ao|a)\s+(?:de\s+)?(?:sua\s+)?publicacao)?"
_EF_FECHADO = re.compile(r"(?:(?P<rel>" + _EF_REL + r")|(?:o\s+dia\s+)?" + _DATA + r"|(?:sua\s+)?publicacao(?:\s+(?:desta|deste)\s+"
                         + _NOUNS + r")?)$")
_EF_REST = re.compile(r"\s+(?:(?P<qual>financeiros|fiscais|tributarios)\s+)?(?:a\s+partir\s+d[eao]|a\s+contar\s+d[eao]|desde)\s+(?P<ef>.+)$")


def _efeito(caminho: str, alvos: tuple[str, ...] | Literal["geral"], texto: str, rest: str) -> dict | str | None:
    """Registro `producao_de_efeitos_declarada`; None se o resto não for gramática fechada; `str` (motivo) se a data for
    impossível: a frase abstém, não sai registro com `data=None` igual ao do termo relativo válido (r1, achado 8)."""
    m = _EF_REST.match(rest)
    me = _EF_FECHADO.match(m.group("ef")) if m else None
    if not m or not me:
        return None
    tem_data = bool(me.group("d") or me.group("d2"))
    data = _data_iso(me) if tem_data else None
    if tem_data and data is None:
        return "data_impossivel"
    return {"dispositivo_fonte": caminho, "alvos": alvos, "texto": texto, "qualificador": m.group("qual"), "data": data}


_EFEITOS = re.compile(r"(?P<core>.+?),?\s+(?P<efs>(?:produzindo|gerando|e\s+produzindo)(?:\s+(?:seus|os))?\s+efeitos)(?P<rest>.*)$")
_EXCETO = re.compile(r"(?P<core>.+?),?\s*(?P<exc>(?:exceto|salvo)\s+(?:quanto\s+(?:ao|aos|a|as)\s+)?(?P<esc>.+?),\s+"
                     r"que\s+(?:entra|entram|entrara|entrarao),?\s+em\s+vigor\s+(?P<f2>.+))$")


# --- cláusula -----------------------------------------------------------------------------------------------------

_SUJ = r"(?:est[ea]|o\s+presente|a\s+presente)\s+(?P<suj>" + _NOUNS + r")\b"
_VIGOR = re.compile("^" + _SUJ + r"\s*,?\s*(?:entra|entram|entrara|entrarao),?\s+em\s+vigor")
_EFEITO_SUJ = re.compile("^" + _SUJ + r"\s*,?\s*(?:produz|produzira|tera|tem|terao)\s+(?:seus\s+)?efeitos?\b")
_EFEITO_NU = re.compile(r"^(?:produzindo|gerando)\s+efeitos?\b")
_EFEITO_ALVO = re.compile(r"^(?P<esc>(?:o|os|a|as)\s+(?:art|inciso|§|paragrafo)\w*\.?.*?)\s+(?:produz|produzem|produzira|produzirao)"
                          r"\s+(?:seus\s+)?efeitos?\b")


_MAX_CLAUSULA = 2000


def _vigor(caminho: str, o: str, c: str, i: int, suj: str, caminhos: set[str]) -> tuple[list[Clausula], list[dict], str | None]:
    """Lê o que vem depois de "entra em vigor". (cláusulas, efeitos, motivo da abstenção)."""
    fim, mot = _sem_cauda(o, c, i, len(c.rstrip(" .")))
    if mot:
        return [], [], mot
    ini = fim - len(c[i:fim].lstrip(" ,;"))
    t = c[ini:fim]
    if len(t) > _MAX_CLAUSULA:  # frase de vigor desse tamanho não é cláusula; também corta o custo da exceção
        return [], [], "texto_longo_demais"
    if not _concorda(t, suj):  # "... publicação desta Portaria" numa Lei
        return [], [], "remissao_a_outra_especie"
    m = _EXCETO.match(t)
    if m:
        geral, mot = _simples(m.group("core").strip())
        parte, mot2 = _simples(m.group("f2").strip())
        alvos = _refs(m.group("esc"), suj)
        if geral is None or parte is None or not alvos:
            return [], [], mot or mot2 or "escopo_da_excecao_nao_lido"
        if not set(alvos) <= caminhos:
            return [], [], "alvo_inexistente"
        if {caminho, caminho.removesuffix(".caput")} & set(alvos):
            return [], [], "alvo_e_o_proprio_dispositivo"
        return [Clausula(caminho, "geral", geral, o[:ini + m.end("core")].rstrip()),
                Clausula(caminho, alvos, parte, o[ini + m.start("exc"):fim])], [], None
    m = _EFEITOS.match(t)
    if m:
        termo, mot = _simples(m.group("core").strip())
        ef = _efeito(caminho, "geral", o[ini + m.start("efs"):fim], m.group("rest"))
        if isinstance(ef, str):
            return [], [], ef
        if termo is None or ef is None:
            return [], [], mot or "efeitos_fora_da_gramatica"
        return [Clausula(caminho, "geral", termo, o[:ini + m.end("core")].rstrip())], [ef], None
    termo, mot = _simples(t)
    if termo is None:
        return [], [], mot
    return [Clausula(caminho, "geral", termo, o[:ini + len(t)].rstrip())], [], None


def _so_efeitos(caminho: str, o: str, c: str, caminhos: set[str]) -> tuple[dict | None, str | None] | None:
    """None se o texto não é declaração de efeitos; senão (registro, motivo da abstenção)."""
    alvos: tuple[str, ...] | Literal["geral"] = "geral"
    m = _EFEITO_SUJ.match(c) or _EFEITO_NU.match(c)
    suj = _norm_especie(m.group("suj")) if m and "suj" in m.groupdict() else None
    if not m:
        m = _EFEITO_ALVO.match(c)
        if not m:
            return None
        refs = _refs(m.group("esc"), None)
        if not refs:
            return None, "alvo_dos_efeitos_nao_lido"
        escopo = caminho.rpartition("/")[0]  # "anexo-i" para "anexo-i/art9": a referência vale dentro do anexo (r1, achado 7)
        if escopo:
            locais = tuple(f"{escopo}/{r}" for r in refs)
            if set(locais) <= caminhos:
                refs = locais
            else:  # existe só no corpo principal (ou em lugar nenhum): ambígua, nunca alvo do corpo
                return None, "alvo_dos_efeitos_ambiguo" if set(refs) <= caminhos else "alvo_dos_efeitos_nao_lido"
        elif not set(refs) <= caminhos:
            return None, "alvo_dos_efeitos_nao_lido"
        alvos = refs
    fim, mot = _sem_cauda(o, c, m.end(), len(c.rstrip(" .")))
    if not mot and not _concorda(c[m.end():fim], suj):
        return None, "remissao_a_outra_especie"
    ef = None if mot else _efeito(caminho, alvos, o[:fim].rstrip(), c[m.end():fim])
    if isinstance(ef, str):
        return None, ef
    return ef, mot or (None if ef else "efeitos_fora_da_gramatica")


# --- detectores amplos --------------------------------------------------------------------------------------------
# Radical de vigência: vigor, vigora, vigência, vigente, viger, vige, vigendo ...
# "vacatio" e "vacância" nomeiam o prazo antes da vigência: contam como o radical (r1, achado 1).
_RADICAL = re.compile(r"\bvig(?:or|enc|ent|er|ir|end|ind)\w*|\bvige?m?\b|\bvacatio\b|\bvacanc\w*")
# Palavras que o adjetivo "em vigor"/"vigente" pode pular antes do regente (advérbios): lista fechada e "-mente".
_ADVERBIOS = frozenset("tambem ja so somente apenas ainda mesmo entao nao nunca sempre nem quase logo se lhe agora".split())
# Regente verbal do adjetivo (primeira parte da palavra, sem a mesóclise "ter-se-a"): pôr em vigor, ou tê-lo, declará-lo ou
# reputá-lo em vigor.
_REGENTE_VERBAL = re.compile(
    r"^(?:entr|pos(?:to|ta|tos|tas)?$|pus|ponh|poe|coloc|torn|fic|pass|comec|inici|permanec|continu|ser(?:a|ao|ia|iam)?$|sao$|foi"
    r"|for$|fosse|sej|esta|estiv|dev|pod|vai$|vao$|vem$|vier|e$|encontr|mant|reman|consider|reput|declar|ach(?:a|am|ar|ado)?$"
    r"|ter$|tem$|tera|terao|ha$|hav|dar$|da$|dao$|dad|tid|por$|como$)")
# Verbo que põe, tem ou declara algo em vigor, em QUALQUER ponto da frase antes do adjetivo (r1, achado 2): "Considera-se o
# regime especial em vigor". Só formas inequívocas: palavras funcionais ("e", "da", "por", "como", "esta") ficam de fora.
_VERBO_ATRAS = re.compile(
    r"^(?:consider(?:a|am|ou|ar|ara|arao|ado|ada|ados|adas|ando)|reput(?:a|am|ou|ar|ara|arao|ado|ada|ados|adas|ando)"
    r"|declar(?:a|am|ou|ar|ara|arao|ado|ada|ados|adas|ando)|ach(?:a|am|ar|ara|arao|ado|ando)|encontr(?:a|am|ar|ara|arao|ado|ando)"
    r"|mant(?:em|er|era|erao|ido|ida|idos|idas|endo)|fic(?:a|am|ar|ara|arao|aria|ou|ando)|permanec(?:e|em|er|era|erao|endo)"
    r"|continu(?:a|am|ar|ara|arao|ou|ando)|pass(?:a|am|ar|ara|arao|ou|ando)|comec(?:a|am|ar|ara|arao|ou|ando)"
    r"|inici(?:a|am|ar|ara|arao|ou|ando)|ser|sera|serao|seria|sao|foi|foram|for|fosse|sejam|seja|estao|estar|estara|estarao"
    r"|estaria|estando|estiv\w*|ter|tem|tera|terao|teria|tendo|tido|tida|tidos|tidas|havera|haverao|vai|vao|vem|vier"
    r"|pode|podem|podera|poderao|poder|deve|devem|devera|deverao|dever|deveria)$")
# Preposições que abrem um complemento: a busca do regente de "em vigor" não passa por elas ("nos termos da legislação em vigor").
_PREPOSICOES = frozenset("de da do dos das em na no nas nos pela pelo pelas pelos com para por ao aos sobre sob perante entre "
                         "ate apos desde segundo conforme mediante".split())
# Forma de entrar, pôr ou colocar em qualquer ponto da frase antes do adjetivo.
_ENTRAR_ANTES = re.compile(r"\b(?:entr(?:a|am|ar|ara|arao|ando|ou|e|em|aria|ariam|aram|arem|armos|ava|avam|asse|assem|ad[oa]s?)"
                           r"|por(?:a|ao|ia|iam)|pos(?:to|ta|tos|tas)?|pus\w*|ponh\w*|poe|poem"
                           r"|coloc\w*|torn\w*)\b")
# Palavras que podem ficar entre "quando/em que" e "entrar em vigor": só o sujeito (artigo, espécie, ato).
_SUJEITO_SUBORDINADA = frozenset(("a o as os esta este essa esse presente lei decreto medida provisoria emenda constitucional "
                                  "complementar delegada legislativo codigo resolucao instrucao normativa portaria ato atocitado "
                                  "norma ela ele").split())
_DEPOIS_ADJ = re.compile(r"\s+(?:a\s+partir\b|a\s+contar\b|ate\b|desde\b|apos\b|depois\b|quando\b|no\s+dia\b|na\s+data\b"
                         r"|em\s+(?:[0-9]|(?:" + _MES + r")\b))")
# Cauda de "acrescido do seguinte X": sem vírgula, ponto ou ponto e vírgula, salvo o ponto de "art.", "arts.", "inc." e "par.".
_CAUDA_ACRESCIDO = r"(?:\s+d[oa]s?\s+seguintes?\s+(?:[^:.;,]|(?<=\bart)\.|(?<=\barts)\.|(?<=\binc)\.|(?<=\bpar)\.){1,40})?"
_SEGUINTE_REDACAO = r"com\s+(?:a\s+seguinte\s+(?:redacao|alteracao|modificacao)|as\s+seguintes\s+(?:alteracoes|redacoes|modificacoes))"
_COM_REDACAO = r"(?:" + _SEGUINTE_REDACAO + r"|acrescid\w+" + _CAUDA_ACRESCIDO + r")"
_ALTERACAO = re.compile(r"\bpassa(?:m|ra|rao)?\s+a\s+vigorar\s+" + _COM_REDACAO + r"\s*[:.]?\s*$|\bvigorara(?:o)?\s+"
                        + _SEGUINTE_REDACAO + r"\s*[:.]?\s*$")
# Comando de alteração datado sem o radical: "passa a ter a seguinte redação", "fica acrescido ...".
_COMANDO_SEM_RADICAL = re.compile(r"\bpassa(?:m|ra|rao)?\s+a\s+ter\s+(?:a\s+seguinte|as\s+seguintes)\b|\bfica(?:m)?\s+acrescid")
# O comando de alteração só é menção se a frase COMEÇA pelo sujeito (artigo + dispositivo ou ato), só tem vocabulário de
# dispositivo até o verbo, e não tem tempo nem condição.
_INICIO_COMANDO = re.compile(r"^(?:o|os|a|as)\s+(?:arts?\b|artigos?\b|§|paragrafos?\b|incisos?\b|alineas?\b|caput\b|ato\b|atocitado\b|anexo\b|capitulo\b|secao\b|titulo\b)")
_ANTES_DO_VERBO = re.compile(r"^(.*?)\s+passa(?:m|ra|rao)?\s+a\s+vigorar\b|^(.*?)\s+vigorara(?:o)?\b")
_VOCAB_DISPOSITIVO = frozenset((
    "o os a as e ou do da dos das de ao aos no na nos nas art arts artigo artigos paragrafo paragrafos inciso incisos alinea alineas "
    "caput item itens unico anexo anexos capitulo secao titulo ato atocitado lei decreto atos presente desta deste").split())
_CONDICAO_COMANDO = re.compile(r"publica|regulament|exercicio|legislatura|\bquando\b|\benquanto\b|\bapos\b|\bdepois\b|\bantes\b|proxim")
_DONO_PROPRIO = r"d(?:esta|este|a\s+presente|o\s+presente)\s+" + _NOUNS
_ENTRADA_NOMINAL = re.compile(
    r"\b(?:a\s+partir\s+d[ae]|ate\s+a|apos\s+a|antes\s+d[ae]|desde\s+a|a\s+contar\s+d[ae]|contados?\s+d[ae]|quando\s+d[ae]"
    r"|por\s+ocasiao\s+d[ae]|na\s+data\s+d[ae])\s+(?:(?:a\s+)?data\s+d[ae]\s+)?entrada\s+em\s+vig(?:or|encia)\s+"
    r"(?:(?P<proprio>" + _DONO_PROPRIO + r")|(?P<outro>d[ao]s?\s+atocitado))\b")
_SUBORDINADA = re.compile(r"\b(?:no\s+dia\s+)?(?:em\s+que|quando)\s+((?:[a-z]+\s+){1,4}?)entrar\s+em\s+vig(?:or|encia)(?=\s*(?:[,.;:]|$))")
_ADJETIVO = re.compile(r"\b(?:em\s+vigor|vigentes?)\b")
_VIGENCIA_DO_ATO = re.compile(
    r"\b(?:(?:antes|apos|desde|ate|durante)\s+(?:d[ae]|a)|a\s+partir\s+d[ae]|anteriormente\s+a|posteriormente\s+a)\s+vigencia\s+"
    r"d(?:esta|este)\s+(" + _NOUNS + r")\b(?!\s+(?:inicia|comeca|dar-se|dara|fica|ficam|tera|ocorrera))")
_VIGENCIA_NOMINAL = re.compile(r"\b(?:prazo|periodo)\s+de\s+vigencia\b|\bdurante\s+a\s+vigencia\b|\bna\s+vigencia\s+d"
                               r"|\btermino\s+da\s+vigencia\b")
_DESTA_ESPECIE = re.compile(r"\s+d(?:esta|este|a\s+presente|o\s+presente)\s+" + _NOUNS + r"\b")
# Marcador de tempo fora das menções: o `_TEMPORAL` inteiro mais "quando", "enquanto" e início (condição com "se" ou "caso" não conta). Na classe de duração ("prazo/período de
# vigência", "durante a vigência") "dias" e "até" não contam: a CVM 80 (art. 33, XVIII) tem "prazo de vigência ... até ... dias".
_EXTRA_TEMPO = r"|\bquando\b|\benquanto\b|\bque\s+se\s+dara\b|\bfixad[ao]s?\b|\binicia(?:m|ra|rao|-se)?\b|\binicio\b|\bcomeca\w*|\bcomecam\b"
_MARCA_TEMPO = re.compile(_TEMPORAL.pattern + _EXTRA_TEMPO)
_MARCA_TEMPO_DURACAO = re.compile(_TEMPORAL.pattern.replace(r"|\bate\b", "").replace(r"|\bdias?\b", "") + _EXTRA_TEMPO)
# Referência a dispositivo do próprio ato; a de outro ato só vale como tal se vier a citação fechada ("da atocitado").
_REF_DISPOSITIVO = re.compile(r"\b(?:arts?|artigos?|paragrafos?|incisos?|alineas?|caput|itens?|dispositivos?|capitulos?|secoes|secao"
                              r"|anexos?|titulos?|livros?|parte\s+(?:[ivxlc]+|[0-9]+|geral|especial|primeira|segunda|terceira)|subsecao|subsecoes|tabelas?|acima|abaixo)\b|§|\bneste\s+(?:artigo|capitulo|titulo|livro)"
                              r"|\bdisposto\s+(?:acima|neste|nesta)")
_DE_OUTRO_ATO = re.compile(r"\.?[^.;:]{0,60}?\bd[aoe]s?\s+atocitado\b")


def _forma(texto: str) -> str:
    """Canônico, espaços únicos, com a hifenização de fim de linha desfeita ("vi- gor")."""
    return re.sub(r"\s+", " ", _canon(re.sub(r"(?<=\w)-\s+(?=\w)", "", unicodedata.normalize("NFC", _sem_invisiveis(texto))))).strip()


def _complemento(n: int, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out, pos = [], 0
    for a, b in sorted(spans):
        if a > pos:
            out.append((pos, a))
        pos = max(pos, b)
    return [*out, (pos, n)]


def _referencia_de_dispositivo(cs: str) -> bool:
    """Há, na frase inteira, referência a dispositivo do próprio ato (a de outro ato exige a citação fechada)."""
    return any(not _DE_OUTRO_ATO.match(cs, m.end()) for m in _REF_DISPOSITIVO.finditer(cs))


def _adjetivo_ok(cs: str, m: re.Match, entrar: re.Match | None) -> bool:
    """"em vigor"/"vigente" depois de substantivo: nenhuma das formas LISTADAS de entrar/pôr/colocar/tornar antes na frase
    (`entrar` é a primeira ocorrência na frase), nada da lista de data ou condição logo depois, e a palavra regente (pulados
    os advérbios) não é verbo de pôr, ter ou declarar em vigor."""
    antes = cs[max(0, m.start() - 200):m.start()].rstrip()
    if _DEPOIS_ADJ.match(cs, m.end()) or (entrar is not None and entrar.start() < m.start()):
        return False
    if not antes[-1:].isalpha():  # vírgula, parêntese ou número antes: não é substantivo regido
        return False
    # a busca do regente não para no adjetivo nem no substantivo: sobe pelo sintagma ("o regime especial anterior") até a
    # preposição que o abre; verbo de pôr, ter ou declarar em vigor nesse trecho bloqueia
    oracao = re.split(r"[.;:]", antes)[-1]
    for tok in reversed(re.findall(r"[a-z]+(?:-[a-z]+)*", oracao)):
        if tok in _PREPOSICOES:
            break
        if any(_VERBO_ATRAS.match(parte) for parte in tok.split("-")):
            return False
    for tok in reversed(re.findall(r"[a-z]+(?:-[a-z]+)*", antes[-80:])):
        if tok in _ADVERBIOS or tok.endswith("mente"):
            continue
        return not any(_REGENTE_VERBAL.match(parte) for parte in tok.split("-"))
    return False


def _comando_ok(cs: str) -> bool:
    """Frase que começa pelo sujeito do comando (só vocabulário de dispositivo até o verbo), sem tempo nem condição."""
    if not _INICIO_COMANDO.match(cs) or _TEMPORAL.search(cs) or _CONDICAO_COMANDO.search(cs):
        return False
    m = _ANTES_DO_VERBO.match(cs)
    prefixo = re.sub(r"\([^()]*\)", " ", (m.group(1) or m.group(2)) if m else "x")
    return all(t in _VOCAB_DISPOSITIVO or re.fullmatch(r"[0-9]+[o]?|[ivxlc]+|[a-z]", t) for t in re.findall(r"[a-z0-9]+", prefixo))


def _spans_de_mencao(cs: str, sujeitos: frozenset[str]) -> list[tuple[int, int]]:
    """Trechos que contêm o radical e NÃO são regra. Lista fechada; a frase inteira tem de caber numa forma segura:
    o dono da menção é o próprio ato (ou ato citado), sem marcador de tempo da lista (`_TEMPORAL`, "quando", "enquanto" e
    afins; condição com "se", "caso", "mediante" não conta) fora das menções e, nas de duração e subordinadas, sem dispositivo do
    próprio ato na frase (as de dono próprio ato ou ato citado convivem com dispositivo); senão nenhuma menção vale."""
    comando = [m.span() for m in _ALTERACAO.finditer(cs)] if _comando_ok(cs) else []
    duracao = [m.span() for m in _VIGENCIA_NOMINAL.finditer(cs)
               if not (m.group(0).startswith(("prazo", "periodo", "termino")) and _DESTA_ESPECIE.match(cs, m.end()))]
    de_ato: list[tuple[int, int]] = []  # dono: o próprio ato ou ato citado (a frase pode trazer dispositivo)
    de_outro: list[tuple[int, int]] = []  # subordinada (a frase não pode trazer dispositivo)
    for m in _ENTRADA_NOMINAL.finditer(cs):  # dono = o próprio ato ou ato citado: a frase pode trazer dispositivo
        de_ato.append(m.span())
    de_outro += [m.span() for m in _SUBORDINADA.finditer(cs)
                 if set(m.group(1).split()) <= _SUJEITO_SUBORDINADA]
    de_ato += [m.span() for m in _VIGENCIA_DO_ATO.finditer(cs) if _norm_especie(m.group(1)) in sujeitos]
    entrar = _ENTRAR_ANTES.search(cs)  # uma busca por texto
    adjetivo = [m.span() for m in _ADJETIVO.finditer(cs) if _adjetivo_ok(cs, m, entrar)]
    if adjetivo and (duracao or de_ato or de_outro):  # duas menções de classes distintas: a frase não é forma segura (r1, achado 2)
        adjetivo = []
    todos = [*duracao, *de_ato, *de_outro, *adjetivo]
    if todos:
        fora = " ".join(cs[a:b] for a, b in _complemento(len(cs), [*todos, *comando]))
        so_duracao = bool(duracao) and len(todos) == len(duracao)
        if (_MARCA_TEMPO_DURACAO.search(fora) if so_duracao else _MARCA_TEMPO.search(fora)):
            todos, duracao, de_ato, de_outro, adjetivo = [], [], [], [], []
        elif (duracao or de_outro) and _referencia_de_dispositivo(cs):
            duracao, de_outro = [], []
    return [*comando, *duracao, *de_ato, *de_outro, *adjetivo]


# Regras de início que não trazem o radical `vig` (aplicação ou eficácia "a partir de").
_SEM_RADICAL = re.compile(r"\baplica(?:m|ra|rao)?-se\s+a\s+partir\b|\bsomente\s+(?:se\s+)?aplica(?:m)?\s+a\s+partir\b"
                          r"|\b(?:tem|tera|terao)\s+eficacia\s+a\s+partir\b")


def _radical_fora_de_mencao(texto: str, sujeitos: frozenset[str] = frozenset()) -> bool:
    cs = _sem_citacoes(_forma(texto), "atocitado")
    if _SEM_RADICAL.search(cs) or (_COMANDO_SEM_RADICAL.search(cs) and _TEMPORAL.search(cs)):
        return True
    coberto = bytearray(len(cs) + 1)
    for a, b in _spans_de_mencao(cs, sujeitos):
        coberto[a:b] = b"\x01" * (b - a)
    return any(not all(coberto[m.start():m.end()]) for m in _RADICAL.finditer(cs))


# Silêncio: nenhum texto do ato pode trazer o radical de vigência, efeitos, eficácia, execução ou marcador temporal.
_SIL_SEMPRE = re.compile(r"\bvig|\bvacatio\b|\bvacanc|efeito|\bimediat|\bsua\s+publica|\bd(?:esta|este)\s+[a-z]+\s+publica|\befic|retroag|execu|\ba\s+partir\s+d|\ba\s+contar\s+d|\bdesde\b"
                         r"|\bdepois\s+d[ae]?\b[^.;]{0,80}publicad|\bapos\b[^.;]{0,80}publica")
_SIL_COM_TEMPO = re.compile(r"\baplic|\bobrig|\bexig|\bval(?:er|e|era|erao|em)\b")
# Frase cujo sujeito é o próprio ato ("Esta Lei ...", "A presente Resolução ...") e trata de publicação, início, validade,
# cumprimento, observância, exigibilidade ou obrigatoriedade: impede o silêncio mesmo sem marcador de tempo.
_SIL_PROPRIO = re.compile(r"\b(?:est[ea]|o\s+presente|a\s+presente)\s+" + _NOUNS + r"\b[^.;]{0,120}?"
                          r"(?:\bpublica|\bimediat|\binici|\bcomec|\bval[ie]|\bvalid|\bcumpr|\bobserv|\bexig|\bobrig)")

# "esta/nesta/desta/presente <qualquer espécie>" no mesmo texto que tempo, "depois", "seguinte" ou as raízes de `_SIL_PROPRIO`.
_SIL_DEMONSTRATIVO = re.compile(r"\b(?:n?d?esta|n?d?este|presente)\s+[a-z]")
_SIL_TEMPO_OU_RAIZ = re.compile(_TEMPORAL.pattern + r"|\bseguinte|\bpublica|\bimediat|\binici|\bcomec|\bval[ie]|\bvalid|\bcumpr|\bobserv|\bexig|\bobrig")


def _menciona_vigencia(texto: str) -> bool:
    c = _forma(texto)
    return bool(_SIL_SEMPRE.search(c) or _SIL_PROPRIO.search(c) or (_SIL_DEMONSTRATIVO.search(c) and _SIL_TEMPO_OU_RAIZ.search(c)) or (_SIL_COM_TEMPO.search(c) and _TEMPORAL.search(c)))


def _entrada_valida(dispositivos: object) -> bool:
    """Lista de `Provision` com caminho, rubrica, títulos e redações no formato esperado (texto sempre `str`)."""
    if not isinstance(dispositivos, list):
        return False
    for p in dispositivos:
        if not isinstance(p, Provision) or not isinstance(p.path, str) or not isinstance(p.headings, list):
            return False
        if not (p.rubrica is None or isinstance(p.rubrica, str)) or not all(isinstance(h, str) for h in p.headings):
            return False
        if not p.redactions:  # dispositivo sem nenhuma redação não é texto lido: não se afirma nada sobre ele
            return False
        for lista in (p.redactions, p.concurrent_redactions):
            if not isinstance(lista, list) or not all(isinstance(getattr(r, "text", None), str) for r in lista):
                return False
    return True


def _redacoes(p: Provision, limpos: dict[str, str]) -> list[str]:
    """Todos os textos do dispositivo (vigente, riscados, concorrentes, rubrica e títulos), limpos e sem repetição."""
    brutos = [r.text for r in [*p.redactions, *p.concurrent_redactions]] + [p.rubrica or "", *p.headings]
    for t in brutos:
        if isinstance(t, str) and t not in limpos:
            limpos[t] = _limpar(t)
    return list(dict.fromkeys(limpos[t] for t in brutos if isinstance(t, str) and limpos[t]))


def _anotacoes(p: Provision, limpos: dict[str, str]) -> list[str]:
    """Texto de toda anotação de toda redação (vigente, riscada, concorrente): a fonte separa a nota do texto, e a nota pode
    trazer a regra ("O art. 5º entra em vigor em ...") que o texto não traz (r1, achado 4)."""
    brutos = [a.raw for r in [*p.redactions, *p.concurrent_redactions] for a in (r.annotations or [])]
    for t in brutos:
        if isinstance(t, str) and t not in limpos:
            limpos[t] = _limpar(t)
    return list(dict.fromkeys(limpos[t] for t in brutos if isinstance(t, str) and limpos[t]))


def _prefixos(caminho: str) -> list[str]:
    """Caminhos dos ancestrais ("art9.caput.inc1" -> "art9", "art9.caput")."""
    partes = caminho.split(".")
    return [".".join(partes[:i]) for i in range(1, len(partes))]


def _texto_vigente(p: Provision) -> str | None:
    try:
        return p.current_redaction().text
    except (AmbiguousProvision, RevokedProvision):
        return None


@dataclass(frozen=True)
class _Varredura:
    candidatas: tuple[tuple[str, tuple[Clausula, ...]], ...]
    efeitos: tuple[dict, ...]
    marcas: tuple[str, ...]
    motivos: tuple[tuple[str, str], ...]
    menciona: bool  # algum texto impede afirmar silêncio
    sem_texto: tuple[str, ...] = ()  # caminhos dos dispositivos sem nenhum texto útil (vazio, só espaços ou só o rótulo)


_ANEXO = re.compile(r"(?:anexo|suplemento)-")
_ERROS_DE_TEXTO = (ValueError, KeyError, IndexError, OverflowError, RecursionError, TypeError, AttributeError)


def _varrer(dispositivos: list[Provision]) -> _Varredura:
    if not _entrada_valida(dispositivos):  # entrada fora do formato: abstenção com marca, nunca silêncio nem exceção
        return _Varredura((), (), ("clausula_ilegivel",), (("", "entrada_fora_do_formato"),), True)
    caminhos = {p.path for p in dispositivos}
    cands: list[tuple[str, tuple[Clausula, ...]]] = []
    efeitos: list[dict] = []
    marcas: list[str] = []
    motivos: list[tuple[str, str]] = []
    menciona = False
    sem_texto: list[str] = []

    def bloquear(caminho: str, motivo: str) -> None:
        if "clausula_ilegivel" not in marcas:
            marcas.append("clausula_ilegivel")
        if (caminho, motivo) not in vistos:
            vistos.add((caminho, motivo))
            motivos.append((caminho, motivo))

    vistos: set[tuple[str, str]] = set()
    memo_radical: dict[str, bool] = {}  # por texto distinto, só dentro desta chamada
    memo_menciona: dict[str, bool] = {}
    limpos: dict[str, str] = {}

    sujeitos = frozenset(m.group("suj").replace("-", " ") for p in dispositivos if isinstance(t := _texto_vigente(p), str)
                         and (m := _VIGOR.match(_canon(_limpar(t)))))

    agregados = {c for c in caminhos if c + ".caput" in caminhos}
    # Agregado sem texto vigente (revogado, ambíguo): o que a anotação dele diz vale para o `.caput` e demais descendentes.
    agregados_indisponiveis = {p.path for p in dispositivos if p.path in agregados and _texto_vigente(p) is None}
    # Texto dos descendentes de cada agregado: o que o agregado traz a mais é varrido à parte.
    pools: dict[str, list[str]] = {a: [] for a in agregados}
    if agregados:
        for p in dispositivos:
            for anc in _prefixos(p.path):
                if anc in agregados:
                    pools[anc].extend(_forma(_limpar(r.text)) for r in [*p.redactions, *p.concurrent_redactions]
                                      if isinstance(r.text, str))

    def ler_um(p: Provision, todos: list[str], indisponivel: bool = False) -> None:
        bruto = None if indisponivel else _texto_vigente(p)
        lido = None
        if isinstance(bruto, str):
            o = _limpar(bruto)
            c = _canon(o)
            mv = _VIGOR.match(c)
            if mv and _ANEXO.match(p.path):
                bloquear(p.path, "clausula_em_anexo")  # a cláusula do ato não está em anexo
                lido = o
            elif mv:
                cl, ef, mot = _vigor(p.path, o, c, mv.end(), _norm_especie(mv.group("suj")), caminhos)
                if mot:
                    bloquear(p.path, mot)
                else:
                    cands.append((p.path, tuple(cl)))
                    efeitos.extend(ef)
                lido = o
            elif (r := _so_efeitos(p.path, o, c, caminhos)) is not None:
                if r[0]:
                    efeitos.append(r[0])
                else:
                    bloquear(p.path, r[1] or "efeitos_fora_da_gramatica")
                lido = o
        for t in todos:
            if t == lido:
                continue
            if t not in memo_radical:
                memo_radical[t] = _radical_fora_de_mencao(t, sujeitos)
            if memo_radical[t]:
                bloquear(p.path, "radical_de_vigencia_fora_da_clausula" if bruto is not None
                         else "radical_de_vigencia_em_dispositivo_indisponivel")

    for p in dispositivos:
        todos = _redacoes(p, limpos)
        if not todos:
            sem_texto.append(p.path)
        notas = _anotacoes(p, limpos)
        for t in [*todos, *notas]:
            if not menciona and t not in memo_menciona:
                memo_menciona[t] = _menciona_vigencia(t)
            menciona = menciona or memo_menciona[t]
        try:
            for t in notas:  # a anotação nunca é a cláusula: o radical dela, fora de menção, bloqueia
                if t not in memo_radical:
                    memo_radical[t] = _radical_fora_de_mencao(t, sujeitos)
                if memo_radical[t]:
                    bloquear(p.path, "radical_de_vigencia_em_anotacao")
            if p.path in agregados:
                # agregado (caput + descendentes): o caput e cada descendente são lidos como dispositivos próprios; do agregado
                # só se varre o que os descendentes não trazem (r1, achado 3)
                pool = " | ".join(pools[p.path])
                for r in [*p.redactions, *p.concurrent_redactions]:
                    for linha in str(r.text).split("\n"):
                        f = _forma(_limpar(linha))
                        if not f or f in pool:
                            continue
                        if f not in memo_radical:
                            memo_radical[f] = _radical_fora_de_mencao(f, sujeitos)
                        if memo_radical[f]:
                            bloquear(p.path, "radical_de_vigencia_so_no_agregado")
                continue
            ler_um(p, todos, indisponivel=any(a in agregados_indisponiveis for a in _prefixos(p.path)))
        except _ERROS_DE_TEXTO:  # entrada estranha é abstenção, nunca exceção
            bloquear(p.path, "texto_nao_processavel")
    if efeitos:
        marcas.append("producao_de_efeitos_declarada")
    return _Varredura(tuple(cands), tuple(efeitos), tuple(marcas), tuple(motivos), menciona, tuple(sem_texto))


BLOQUEANTES = frozenset({"clausula_ilegivel", "clausulas_multiplas"})


def ler_clausulas_com_marcas(dispositivos: list[Provision], *, leitura_completa: bool) -> Leitura:
    """Lê as cláusulas de vigência e devolve também as marcas de abstenção. Não modifica a entrada.
    Invariante: com qualquer marca de `BLOQUEANTES`, `clausulas` é vazio."""
    v = _varrer(dispositivos)
    marcas = list(v.marcas)
    motivos = v.motivos
    if leitura_completa and v.sem_texto:  # dispositivo sem texto não é texto lido: nada se afirma sobre o ato (r1, achado 6)
        if "clausula_ilegivel" not in marcas:
            marcas.append("clausula_ilegivel")
        motivos = (*motivos, *((c, "dispositivo_sem_texto") for c in dict.fromkeys(v.sem_texto)
                               if (c, "dispositivo_sem_texto") not in motivos))
    clausulas: tuple[Clausula, ...] = ()
    if len(v.candidatas) > 1:
        marcas.append("clausulas_multiplas")
    elif v.candidatas and "clausula_ilegivel" not in marcas:
        clausulas = v.candidatas[0][1]
    elif not v.candidatas and leitura_completa and dispositivos and not (BLOQUEANTES & set(marcas)):
        if v.menciona:
            marcas.append("silencio_nao_afirmado")
        else:
            clausulas = (Clausula("", "geral", Termo("silencio", None), ""),)
    return Leitura(clausulas, tuple(marcas), motivos, v.efeitos)


def ler_clausulas(dispositivos: list[Provision], *, leitura_completa: bool) -> list[Clausula]:
    """Cláusulas de vigência do ato; `[]` quando a leitura se abstém (ver `ler_clausulas_com_marcas`)."""
    return list(ler_clausulas_com_marcas(dispositivos, leitura_completa=leitura_completa).clausulas)


def ler_producao_de_efeitos(dispositivos: list[Provision]) -> list[dict]:
    """Declarações de produção de efeitos (registro à parte; nunca é vigência)."""
    return list(_varrer(dispositivos).efeitos)
