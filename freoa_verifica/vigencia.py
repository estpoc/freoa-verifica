"""Leitura da cláusula de vigência do próprio ato (Task L2.1).

Módulo puro: sem rede, sem banco, sem relógio. `ler_clausula(documento)` recebe o DOCUMENTO INTEIRO que o parser do projeto
produz (`ParsedDocument`) e afirma UMA coisa só: "o dispositivo X deste ato diz que o ato entra em vigor em <termo>".

A leitura NÃO afirma que a cláusula é a única regra temporal do ato, NÃO calcula data e NÃO substitui a leitura do ato. Sem
cláusula lida, o resultado traz UM motivo de abstenção, de um conjunto fechado (`MOTIVOS`). Resposta errada é pior que abstenção.

A cláusula só é lida quando, juntas, valem todas as guardas abaixo; qualquer falha é abstenção:
1. o documento é o `ParsedDocument` do parser (tipo exato, todos os campos no tipo esperado) e cabe nos tetos;
2. marcas do parser em três classes fechadas (de documento, localizadas, indiferentes); as localizadas só impedem perto da cláusula;
3. nenhum path se repete; os artigos do corpo principal (`art<N>[-<LETRA>]`, com `.caput`) estão em ordem estritamente crescente;
4. há exatamente um dispositivo candidato no corpo principal, num dos três últimos artigos (os posteriores não tratam de vigência), é o artigo inteiro ou o seu
   caput (sem filhos com texto) e, como cada ascendente, tem uma só redação, vigente, sem anotação e sem texto em branco;
5. o texto inteiro do dispositivo casa a gramática fechada (`_CLAUSULA`), dentro do alfabeto fechado (`_ALFABETO`).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Literal

from freoa_verifica.parsers.model import Annotation, EditorialBlock, Issue, ParsedDocument, Provision, QuotedAmendment, Redaction

MOTIVOS = frozenset({
    "entrada_fora_do_formato", "documento_grande_demais", "path_fora_do_limite", "documento_com_marca_do_parser", "path_repetido",
    "numeracao_fora_de_ordem", "sem_clausula_lida", "clausulas_multiplas", "clausula_fora_da_posicao", "clausula_com_filhos",
    "dispositivo_nao_lido", "texto_longo_demais", "caractere_fora_do_alfabeto", "clausula_fora_da_gramatica",
    "prazo_numero_diverge_do_extenso", "prazo_zero", "data_impossivel", "rotulo_diverge_do_path", "artigo_posterior_trata_de_vigencia",
})

_MAX_DISPOSITIVOS = 50_000
_MAX_PATH = 200
_MAX_SEGMENTOS = 12
_MAX_TEXTO = 600  # a frase de vigor tem, nas capturas reais, menos de 120 caracteres
_MAX_LISTA = 200_000

# Marcas do parser, em três classes FECHADAS (código fora das três = abstenção do documento inteiro).
# (a) DE DOCUMENTO: abstêm sempre, onde estiverem. Além destes códigos, abstém toda issue com `blocking_scope == "document"` e toda
#     issue localizada (classe b) sem `path` ou com `path` que não é de nenhum dispositivo do documento.
_ISSUES_DE_DOCUMENTO = frozenset({"TEXTO_DE_ATO_ALTERADO", "REGULAMENTO_ANEXO", "TRUNCATED"})
# (b) LOCALIZADAS: só impedem quando tocam a cláusula, um ascendente, um descendente ou o dispositivo imediatamente anterior ou
#     posterior (com os ascendentes deles). Localização lida no parser:
#     VETO, IMPEDIMENTO_DESCENDENTE, DUPLICATE_CURRENT: `path` do dispositivo (camara_legin, sempre preenchido);
#     MIXED_STRIKE: `path` do dispositivo com texto riscado e vivo misturados (html_devices e cvm_docx, sempre preenchido);
#     UNCERTAIN_CONTINUATION: `path` do último dispositivo antes do trecho incerto (o trecho vem logo depois dele);
#     ORPHAN_ANNOTATION: `path` só no cvm_docx (None no html_devices: aí vira abstenção por falta de localização).
_ISSUES_LOCALIZADAS = frozenset({"VETO", "IMPEDIMENTO_DESCENDENTE", "MIXED_STRIKE", "DUPLICATE_CURRENT", "UNCERTAIN_CONTINUATION",
                                 "ORPHAN_ANNOTATION"})
# (c) INDIFERENTES: `ENCODING_FALLBACK` só diz "decodificado como cp1252/latin-1" (html_devices, path None); texto corrompido seria
#     recusado pela gramática por `fullmatch` e pelo alfabeto fechado, e dígitos ASCII não mudam entre essas codificações.
_ISSUES_INDIFERENTES = frozenset({"ENCODING_FALLBACK"})
_RADICAIS_POSTERIORES = ("vigor", "vigência", "vigencia", "efeito")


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
    clausula: Clausula | None
    motivo: str | None  # None com cláusula; sem cláusula, um de `MOTIVOS`


def _nao(motivo: str) -> Leitura:
    return Leitura(None, motivo)


# --- números por extenso ------------------------------------------------------------------------------------------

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


# --- alfabeto fechado -------------------------------------------------------------------------------------------------
# Conjunto EXPLÍCITO: letras ASCII, as vogais acentuadas e o ç do português (uma a uma), dígitos ASCII, espaço, ponto, vírgula,
# parênteses, hífen e o indicador ordinal º (U+00BA). Qualquer outro caractere (quebra de linha, NBSP, ı, ƻ, letras latinas
# estendidas, controles, dígitos de outros sistemas ...) impede a leitura.
_ALFABETO = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ"
    "0123456789 .,()-º"
)

# --- gramática da cláusula: o texto INTEIRO do dispositivo, cru ---------------------------------------------------------
_SUJEITOS = ("Esta Lei", "Esta Lei Complementar", "Esta Lei Delegada", "Este Decreto", "Este Decreto-Lei",
             "Este Decreto Legislativo", "Esta Medida Provisória", "Esta Emenda Constitucional", "Este Código", "Esta Resolução",
             "Esta Instrução Normativa", "Esta Portaria")
_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro",
          "dezembro")
_CLAUSULA = re.compile(
    r"(?:Art\. (?P<an>[1-9][0-9]{0,3})º?(?:-(?P<al>[A-Z]))?\.? )?"
    r"(?P<suj>" + "|".join(sorted(map(re.escape, _SUJEITOS), key=len, reverse=True)) + r") (?:entra|entrará) em vigor "
    r"(?:(?P<pub>na data de sua publicação)"
    r"|(?P<dec>após decorridos )?(?P<n>[1-9][0-9]{0,3}) \((?P<ext>[a-zçê]+(?: [a-zçê]+){0,4})\) "
    r"(?P<un>dias|dia|meses|mês|anos|ano)(?P<fim> de sua publicação| após a sua publicação| após a data de sua publicação"
    r"| da data de sua publicação)(?P<ofi> oficial)?"
    r"|em (?P<d>1º|[1-9][0-9]?) de (?P<m>" + "|".join(_MESES) + r") de (?P<a>[0-9]{4}))"
    r"(?P<rev>, revogadas as disposições em contrário)?\.?"
)
_CANDIDATA = re.compile(r"(?:Art\. [^ ]{1,12} )?(?:Esta|Este|O presente|A presente) [A-Za-zÀ-ÿ-]+(?: [A-Za-zÀ-ÿ-]+){0,3}? "
                        r"entr(?:a|am|ará|arão|aram|ava)\b")
_CORPO = re.compile(r"art([0-9]{1,4})(?:-([A-Z]))?(\.caput)?")


def _ler_texto(caminho: str, bruto: str) -> tuple[Clausula | None, str | None]:
    if len(bruto) > _MAX_TEXTO:
        return None, "texto_longo_demais"
    if not set(bruto) <= _ALFABETO:
        return None, "caractere_fora_do_alfabeto"
    m = _CLAUSULA.fullmatch(bruto)
    if m is None:
        return None, "clausula_fora_da_gramatica"
    if m.group("an"):
        mc = _CORPO.fullmatch(caminho)
        if mc is None or (int(m.group("an")), m.group("al") or "") != (int(mc.group(1)), mc.group(2) or ""):
            return None, "rotulo_diverge_do_path"
    if m.group("pub"):
        termo = Termo("publicacao", None)
    elif m.group("n"):
        n = int(m.group("n"))
        if _extenso_para_int(m.group("ext")) != n:
            return None, "prazo_numero_diverge_do_extenso"
        un = m.group("un")
        if (n == 1) != (un in ("dia", "mês", "ano")) or bool(m.group("dec")) != (m.group("fim") == " de sua publicação"):
            return None, "clausula_fora_da_gramatica"
        termo = Termo("dias" if un.startswith("dia") else "meses" if un.startswith("m") else "anos", n)
    else:
        try:
            iso = date(int(m.group("a")), _MESES.index(m.group("m")) + 1, 1 if m.group("d") == "1º" else int(m.group("d"))).isoformat()
        except ValueError:
            return None, "data_impossivel"
        termo = Termo("data_certa", iso)
    return Clausula(caminho, termo, bruto[m.start("suj"):len(bruto.rstrip("."))]), None


# --- o documento ------------------------------------------------------------------------------------------------------

def _campos(obj: object, tipo: type, nomes: tuple[str, ...]) -> dict | None:
    """`vars(obj)` se `obj` é de tipo EXATO `tipo` e traz todos os campos (um `__new__` sem `__init__` não traz)."""
    if type(obj) is not tipo:
        return None
    d = getattr(obj, "__dict__", None)
    return d if type(d) is dict and all(n in d for n in nomes) else None


def _opt_str(x: object) -> bool:
    return x is None or type(x) is str


def _anotacao_ok(a: object) -> bool:
    d = _campos(a, Annotation, ("kind", "raw", "act_ref", "act_href", "act_date", "target_path"))
    return d is not None and type(d["kind"]) is str and type(d["raw"]) is str and all(
        _opt_str(d[k]) for k in ("act_ref", "act_href", "act_date", "target_path"))


def _redacao_ok(r: object) -> bool:
    d = _campos(r, Redaction, ("text", "struck", "order", "annotations", "span", "superseded_without_strike", "scope"))
    return (d is not None and type(d["text"]) is str and type(d["struck"]) is bool and type(d["order"]) is int
            and type(d["superseded_without_strike"]) is bool and type(d["scope"]) is str and type(d["span"]) is tuple
            and type(d["annotations"]) is list and len(d["annotations"]) <= _MAX_LISTA and all(_anotacao_ok(a) for a in d["annotations"]))


def _dispositivo_ok(p: object) -> bool:
    d = _campos(p, Provision, ("path", "label", "scope", "headings", "redactions", "ambiguous", "concurrent_redactions", "rubrica"))
    if d is None or not (type(d["path"]) is str and type(d["label"]) is str and type(d["scope"]) is str
                         and type(d["ambiguous"]) is bool and _opt_str(d["rubrica"])):
        return False
    return (type(d["headings"]) is list and all(type(h) is str for h in d["headings"])
            and type(d["redactions"]) is list and type(d["concurrent_redactions"]) is list
            and len(d["redactions"]) <= _MAX_LISTA and len(d["concurrent_redactions"]) <= _MAX_LISTA
            and all(_redacao_ok(r) for r in d["redactions"]) and all(_redacao_ok(r) for r in d["concurrent_redactions"]))


def _issue_ok(i: object) -> bool:
    d = _campos(i, Issue, ("code", "path", "detail", "blocking_scope"))
    return d is not None and type(d["code"]) is str and _opt_str(d["path"]) and type(d["detail"]) is str and _opt_str(d["blocking_scope"])


def _bloco_ok(b: object) -> bool:
    d = _campos(b, EditorialBlock, ("text", "span", "kind"))
    return d is not None and type(d["text"]) is str and type(d["span"]) is tuple and type(d["kind"]) is str


def _formato_ok(doc: object) -> bool:
    d = _campos(doc, ParsedDocument, ("profile", "parser_version", "title", "ementa", "text", "provisions", "issues", "amendments",
                                      "editorial_blocks"))
    if d is None or not all(type(d[k]) is list for k in ("provisions", "issues", "amendments", "editorial_blocks")):
        return False
    if len(d["provisions"]) > _MAX_DISPOSITIVOS or any(len(d[k]) > _MAX_LISTA for k in ("issues", "amendments", "editorial_blocks")):
        return True  # o teto é checado depois, como motivo próprio; aqui só o tipo das listas
    return (all(_dispositivo_ok(p) for p in d["provisions"]) and all(_issue_ok(i) for i in d["issues"])
            and all(_bloco_ok(b) for b in d["editorial_blocks"]) and all(type(a) is QuotedAmendment for a in d["amendments"]))


def _chave(num: str, letra: str | None) -> tuple[int, str]:
    return int(num), letra or ""


def _limpo(p: Provision) -> bool:
    """Uma só redação, vigente, sem anotação e com texto; sem redação concorrente e sem ambiguidade."""
    if p.ambiguous or p.concurrent_redactions or len(p.redactions) != 1:
        return False
    r = p.redactions[0]
    return not (r.struck or r.superseded_without_strike or r.annotations) and bool(r.text.strip())


def _ascendentes(path: str) -> list[str]:
    """O próprio path e cada prefixo por ponto (no máximo `_MAX_SEGMENTOS`, pois os paths já foram limitados)."""
    saida = [path]
    while "." in path:
        path = path.rpartition(".")[0]
        saida.append(path)
    return saida


def _marca_perto(doc: ParsedDocument, ps: list[Provision], por_path: dict[str, Provision], base: str) -> bool:
    """Há marca localizada tocando a cláusula (ou o vizinho imediato) ou bloco incerto adjacente a ela?"""
    dentro = [k for k, p in enumerate(ps) if p.path == base or p.path.startswith(base + ".")]
    lo, hi = min(dentro), max(dentro)
    grupo = ps[max(lo - 1, 0):hi + 2]  # a cláusula, os descendentes e o dispositivo imediatamente anterior e posterior
    tocados = set(_ascendentes(base))
    for p in grupo:
        tocados.update(_ascendentes(p.path))
    for i in doc.issues:
        if i.code in _ISSUES_INDIFERENTES:
            continue
        if i.path is None or i.path not in por_path or i.path in tocados:
            return True
    incertos = [b for b in doc.editorial_blocks if b.kind == "uncertain"]
    if not incertos:
        return False
    spans = [r.span for p in grupo for r in p.redactions]
    if not all(len(sp) == 2 and all(type(x) is int for x in sp) and sp[0] < sp[1] for sp in spans):
        return True  # sem posição do vizinho: não dá para dizer que o bloco incerto está longe
    ini, fim = min(sp[0] for sp in spans), max(sp[1] for sp in spans)
    return any(len(b.span) != 2 or type(b.span[0]) is not int or type(b.span[1]) is not int
               or (b.span[0] <= fim + 2 and b.span[1] >= ini - 2) for b in incertos)


def ler_clausula(documento: ParsedDocument) -> Leitura:
    """Lê a cláusula de vigência do ato que o `documento` representa. Nenhuma entrada levanta exceção. Ver o docstring do módulo
    para o que a leitura afirma e o que NÃO afirma."""
    if not _formato_ok(documento):
        return _nao("entrada_fora_do_formato")
    ps = documento.provisions
    if len(ps) > _MAX_DISPOSITIVOS or any(len(documento.__dict__[k]) > _MAX_LISTA for k in ("issues", "amendments", "editorial_blocks")):
        return _nao("documento_grande_demais")
    if any(len(p.path) > _MAX_PATH or p.path.count(".") >= _MAX_SEGMENTOS for p in ps):
        return _nao("path_fora_do_limite")
    for i in documento.issues:
        if (i.code in _ISSUES_DE_DOCUMENTO or i.blocking_scope == "document"
                or (i.code not in _ISSUES_LOCALIZADAS and i.code not in _ISSUES_INDIFERENTES)):
            return _nao("documento_com_marca_do_parser")
    por_path = {p.path: p for p in ps}
    if len(por_path) != len(ps):
        return _nao("path_repetido")
    corpo = [p for p in ps if _CORPO.fullmatch(p.path) and p.scope == ""]
    artigos = [(p.path, _chave(*_CORPO.fullmatch(p.path).group(1, 2))) for p in corpo if not p.path.endswith(".caput")]
    if any(a[1] >= b[1] for a, b in zip(artigos, artigos[1:], strict=False)):
        return _nao("numeracao_fora_de_ordem")
    candidatas = []
    for p in corpo:
        if not p.path.endswith(".caput") and p.path + ".caput" in por_path:
            continue  # agregado: o `.caput` é o dispositivo lido
        if any(_CANDIDATA.match(r.text[:300]) for r in [*p.redactions, *p.concurrent_redactions]):
            candidatas.append(p)
    if not candidatas:
        return _nao("sem_clausula_lida")
    if len(candidatas) > 1:
        return _nao("clausulas_multiplas")
    c = candidatas[0]
    base = c.path.removesuffix(".caput")
    ordem = [a[0] for a in artigos]
    if base not in ordem or ordem.index(base) < len(ordem) - 3:
        return _nao("clausula_fora_da_posicao")
    posteriores = tuple(ordem[ordem.index(base) + 1:])
    for p in ps:
        if p.path.partition(".")[0] in posteriores and any(
                _CANDIDATA.match(r.text[:300]) or any(x in r.text.lower() for x in _RADICAIS_POSTERIORES)
                for r in [*p.redactions, *p.concurrent_redactions] if not r.struck):
            return _nao("artigo_posterior_trata_de_vigencia")
    raiz_caput = base + ".caput"
    for p in ps:
        if p.path.startswith(base + ".") and p.path != raiz_caput and any(
                r.text.strip() for r in [*p.redactions, *p.concurrent_redactions]):
            return _nao("clausula_com_filhos")
    if _marca_perto(documento, ps, por_path, base):
        return _nao("documento_com_marca_do_parser")
    if not _limpo(c):
        return _nao("dispositivo_nao_lido")
    resto = c.path
    while "." in resto:
        resto = resto.rpartition(".")[0]
        pai = por_path.get(resto)
        if pai is not None and not _limpo(pai):
            return _nao("dispositivo_nao_lido")
    clausula, motivo = _ler_texto(c.path, c.redactions[0].text)
    return Leitura(clausula, motivo)
