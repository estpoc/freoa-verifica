"""Normalizador de identificadores de dispositivo: caminho interno, ID LexML e URN.

Módulo puro: não toca rede, disco nem o serviço. O caminho interno é o de
`parsers/paths.py` (`art254-A.par1.inc3.ali-a.item1`, `adct/art5`,
`anexo-i/art1`). O ID LexML segue a convenção de fragmentos do LexML Brasil
(`art254-1_par1_inc3_ali1_ite1`), escrita aqui a partir da especificação e da
tabela de testes, sem reutilizar código de terceiros.

Regras da conversão:

- sufixo de letra do artigo, parágrafo e inciso: `A`..`Z` <-> `1`..`26` (`art3-A` <-> `art3-1`);
- alínea: letra <-> número (`ali-b` <-> `ali2`);
- parágrafo único: `parunico` <-> `par1u`; artigo único: `art1u` nos dois formatos;
- inciso, alínea ou item direto do artigo ganha `cpt` na saída (`art5.inc3` -> `art5_cpt_inc3`);
- escopos (`adct`, `anexo-x`, `suplemento-x`) viram prefixos separados por `_`: convenção
  interna estendida (decisão XXXX), sem correspondência LexML verificada; por isso nunca vão
  para URN (`urn_lexml` recusa, `parse_urn_lexml` devolve `None`);
- números sem zero à esquerda e só em ASCII; `u` só em `art1u`;
- número da obra na URN: dígitos (medida provisória aceita sufixo de reedição `2200-2`).

Entrada ambígua: `art5_inc3` (sem `cpt`) em artigo que tenha parágrafos só se lê
como inciso do caput; resolve para o caput com `presumida=True`. Se o chamador
não souber dizer se o artigo tem parágrafos, a leitura fica `ambigua=True`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from freoa_verifica.aliases import WorkKey

_ESCOPO_RE = re.compile(r"adct|anexo-[a-z0-9]+|suplemento-[a-z0-9]+")
_LETRAS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Ordem hierárquica dos níveis abaixo do artigo.
_CAPUT, _PAR, _INC, _ALI, _ITEM = 1, 2, 3, 4, 5


@dataclass(frozen=True)
class Resolucao:
    """Resultado de `resolver_entrada`.

    `presumida`: o caput foi suposto (inciso/alínea/item sem caput em artigo com parágrafos).
    `ambigua`: não foi possível decidir se o artigo tem parágrafos; o caminho é a leitura literal.
    """

    caminho: str
    presumida: bool = False
    ambigua: bool = False


def _letra_para_num(letra: str) -> int:
    return _LETRAS.index(letra) + 1


def _num_para_letra(num: str) -> str:
    n = int(num)
    if not 1 <= n <= 26:
        raise ValueError(f"sufixo fora de 1..26: {num!r}")
    return _LETRAS[n - 1]


def _checar_unico(numero: str, marcador: str | None, origem: str) -> None:
    """Artigo único é `art1u`; o marcador não vale para outro número."""
    if marcador and numero != "1":
        raise ValueError(f"artigo único só existe como art1u: {origem!r}")


@dataclass
class _Dispositivo:
    escopos: list[str]
    artigo: str  # número, ex. "254"
    sufixo: str | None  # letra A..Z
    unico: bool
    nivel: list[tuple[str, str]]  # (tipo, valor) abaixo do artigo; tipo em cpt|par|parunico|inc|ali|item


def _sem_vazios(partes: list[str], origem: str) -> None:
    if any(p == "" for p in partes):
        raise ValueError(f"identificador malformado: {origem!r}")


def _checar_hierarquia(nivel: list[tuple[str, str]], origem: str) -> None:
    ordem = {"cpt": _CAPUT, "par": _PAR, "parunico": _PAR, "inc": _INC, "ali": _ALI, "item": _ITEM}
    ultimo = 0
    for tipo, _ in nivel:
        rank = ordem[tipo]
        if rank <= ultimo:
            raise ValueError(f"hierarquia inválida em {origem!r}")
        if tipo in ("par", "parunico") and ultimo == _CAPUT:
            raise ValueError(f"parágrafo não fica sob o caput em {origem!r}")
        ultimo = rank


def _parse_caminho(caminho: str) -> _Dispositivo:
    if not isinstance(caminho, str) or not caminho.strip():
        raise ValueError("caminho vazio")
    texto = caminho.strip()
    scopes_e_resto = texto.split("/")
    _sem_vazios(scopes_e_resto, caminho)
    escopos, resto = scopes_e_resto[:-1], scopes_e_resto[-1]
    for esc in escopos:
        if not _ESCOPO_RE.fullmatch(esc):
            raise ValueError(f"escopo inválido: {esc!r}")
    partes = resto.split(".")
    _sem_vazios(partes, caminho)
    m = re.fullmatch(r"art([1-9][0-9]*)(?:-([A-Z])|(u))?", partes[0])
    if not m:
        raise ValueError(f"caminho sem artigo: {caminho!r}")
    _checar_unico(m.group(1), m.group(3), caminho)
    nivel: list[tuple[str, str]] = []
    for parte in partes[1:]:
        if parte == "caput":
            nivel.append(("cpt", ""))
        elif parte == "parunico":
            nivel.append(("parunico", ""))
        elif (mm := re.fullmatch(r"par([1-9][0-9]*)(?:-([A-Z]))?", parte)):
            nivel.append(("par", mm.group(1) + (f"-{mm.group(2)}" if mm.group(2) else "")))
        elif (mm := re.fullmatch(r"inc([1-9][0-9]*)(?:-([A-Z]))?", parte)):
            nivel.append(("inc", mm.group(1) + (f"-{mm.group(2)}" if mm.group(2) else "")))
        elif (mm := re.fullmatch(r"ali-([a-z])", parte)):
            nivel.append(("ali", mm.group(1)))
        elif (mm := re.fullmatch(r"item([1-9][0-9]*)", parte)):
            nivel.append(("item", mm.group(1)))
        else:
            raise ValueError(f"segmento não reconhecido: {parte!r} em {caminho!r}")
    _checar_hierarquia(nivel, caminho)
    return _Dispositivo(escopos, m.group(1), m.group(2), bool(m.group(3)), nivel)


def _montar_caminho(d: _Dispositivo) -> str:
    art = f"art{d.artigo}" + (f"-{d.sufixo}" if d.sufixo else "") + ("u" if d.unico else "")
    segs = [art]
    for tipo, valor in d.nivel:
        if tipo == "cpt":
            segs.append("caput")
        elif tipo == "parunico":
            segs.append("parunico")
        elif tipo == "ali":
            segs.append(f"ali-{valor}")
        else:
            segs.append(f"{tipo}{valor}")
    corpo = ".".join(segs)
    return "/".join([*d.escopos, corpo])


def _sufixo_para_lexml(valor: str) -> str:
    """`4-A` -> `4-1`; `4` -> `4`."""
    if "-" in valor:
        num, letra = valor.split("-", 1)
        return f"{num}-{_letra_para_num(letra)}"
    return valor


def _sufixo_de_lexml(valor: str) -> str:
    """`4-1` -> `4-A`; `4` -> `4`."""
    if "-" in valor:
        num, suf = valor.split("-", 1)
        return f"{num}-{_num_para_letra(suf)}"
    return valor


def caminho_para_lexml(caminho: str) -> str:
    """Caminho interno -> ID LexML. `ValueError` se o caminho não for válido."""
    d = _parse_caminho(caminho)
    segs = list(d.escopos)
    segs.append(
        f"art{d.artigo}" + (f"-{_letra_para_num(d.sufixo)}" if d.sufixo else "") + ("u" if d.unico else "")
    )
    nivel = list(d.nivel)
    if nivel and nivel[0][0] in ("inc", "ali", "item"):
        nivel.insert(0, ("cpt", ""))
    for tipo, valor in nivel:
        if tipo == "cpt":
            segs.append("cpt")
        elif tipo == "parunico":
            segs.append("par1u")
        elif tipo == "par":
            segs.append(f"par{_sufixo_para_lexml(valor)}")
        elif tipo == "inc":
            segs.append(f"inc{_sufixo_para_lexml(valor)}")
        elif tipo == "ali":
            segs.append(f"ali{_letra_para_num(valor.upper())}")
        else:
            segs.append(f"ite{valor}")
    return "_".join(segs)


def _parse_lexml(id_lexml: str) -> _Dispositivo:
    if not isinstance(id_lexml, str) or not id_lexml.strip():
        raise ValueError("ID LexML vazio")
    texto = id_lexml.strip()
    partes = texto.split("_")
    _sem_vazios(partes, id_lexml)
    escopos: list[str] = []
    i = 0
    while i < len(partes) and _ESCOPO_RE.fullmatch(partes[i]):
        escopos.append(partes[i])
        i += 1
    if i >= len(partes):
        raise ValueError(f"ID LexML sem artigo: {id_lexml!r}")
    m = re.fullmatch(r"art([1-9][0-9]*)(?:-([1-9][0-9]*)|(u))?", partes[i])
    if not m:
        raise ValueError(f"ID LexML sem artigo: {id_lexml!r}")
    _checar_unico(m.group(1), m.group(3), id_lexml)
    sufixo = _num_para_letra(m.group(2)) if m.group(2) else None
    nivel: list[tuple[str, str]] = []
    for parte in partes[i + 1 :]:
        if parte == "cpt":
            nivel.append(("cpt", ""))
        elif parte == "par1u":
            nivel.append(("parunico", ""))
        elif (mm := re.fullmatch(r"par([1-9][0-9]*)(?:-([1-9][0-9]*))?", parte)):
            nivel.append(("par", mm.group(1) + (f"-{_num_para_letra(mm.group(2))}" if mm.group(2) else "")))
        elif (mm := re.fullmatch(r"inc([1-9][0-9]*)(?:-([1-9][0-9]*))?", parte)):
            nivel.append(("inc", mm.group(1) + (f"-{_num_para_letra(mm.group(2))}" if mm.group(2) else "")))
        elif (mm := re.fullmatch(r"ali([1-9][0-9]*)", parte)):
            nivel.append(("ali", _num_para_letra(mm.group(1)).lower()))
        elif (mm := re.fullmatch(r"ite([1-9][0-9]*)", parte)):
            nivel.append(("item", mm.group(1)))
        else:
            raise ValueError(f"segmento LexML não reconhecido: {parte!r} em {id_lexml!r}")
    _checar_hierarquia(nivel, id_lexml)
    return _Dispositivo(escopos, m.group(1), sufixo, bool(m.group(3)), nivel)


def lexml_para_caminho(id_lexml: str) -> str:
    """ID LexML -> caminho interno canônico (sem `caput` antes de inciso, alínea ou item).

    Aceita a omissão do `cpt` (`art5_inc3`); a presunção é tratada por `resolver_entrada`.
    `ValueError` se o ID não for válido.
    """
    d = _parse_lexml(id_lexml)
    d.nivel = _canonizar_caput(d.nivel)
    return _montar_caminho(d)


def _canonizar_caput(nivel: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Retira o caput quando é só ponte para inciso, alínea ou item; mantém quando é o alvo."""
    if len(nivel) >= 2 and nivel[0][0] == "cpt":
        return nivel[1:]
    return nivel


def _artigo_do_caminho(d: _Dispositivo) -> str:
    return _montar_caminho(_Dispositivo(d.escopos, d.artigo, d.sufixo, d.unico, []))


def resolver_entrada(entrada: str, tem_paragrafos: Callable[[str], bool]) -> Resolucao:
    """Resolve caminho interno, ID LexML ou URN com fragmento para o caminho interno.

    `tem_paragrafos(artigo)` recebe o caminho do artigo (com escopo, ex. `adct/art5-A`) e diz
    se ele tem parágrafos; só é chamado quando a entrada tem inciso, alínea ou item sem caput
    explícito e sem parágrafo no caminho. `LookupError` vira `ambigua=True`.
    """
    if not isinstance(entrada, str) or not entrada.strip():
        raise ValueError("entrada vazia")
    texto = entrada.strip()
    if texto.lower().startswith("urn:"):
        partes = _parse_urn(texto)
        if partes is None or partes[1] is None:
            raise ValueError(f"URN sem fragmento de dispositivo válido: {entrada!r}")
        texto = partes[3]
    if "." in texto or "/" in texto:
        d = _parse_caminho(texto)
        caput_explicito = any(t == "cpt" for t, _ in d.nivel)
    elif "_" in texto or re.fullmatch(r"art[0-9]+(?:-[0-9]+)?u?", texto) or _ESCOPO_RE.match(texto):
        d = _parse_lexml(texto)
        caput_explicito = any(t == "cpt" for t, _ in d.nivel)
    else:
        d = _parse_caminho(texto)
        caput_explicito = False
    d.nivel = _canonizar_caput(d.nivel)
    caminho = _montar_caminho(d)
    if not caput_explicito and d.nivel and d.nivel[0][0] in ("inc", "ali", "item"):
        try:
            if tem_paragrafos(_artigo_do_caminho(d)):
                return Resolucao(caminho, presumida=True, ambigua=False)
        except LookupError:
            return Resolucao(caminho, presumida=False, ambigua=True)
    return Resolucao(caminho, presumida=False, ambigua=False)


# URN

_KIND_URN = {
    "lei": "lei",
    "lei_complementar": "lei.complementar",
    "decreto_lei": "decreto.lei",
    "decreto": "decreto",
    "medida_provisoria": "medida.provisoria",
    "constituicao": "constituicao",
    "emenda_constitucional": "emenda.constitucional",
    "decreto_legislativo": "decreto.legislativo",
}
_URN_KIND = {v: k for k, v in _KIND_URN.items()}
_URN_RE = re.compile(r"urn:lex:br:federal:([a-z.]+):([0-9]{4}-[0-9]{2}-[0-9]{2});([^;!]+)(?:!(.*))?")
_NUM = r"[1-9][0-9]*"
# Gramática do número da obra por espécie: só dígitos sem zero à esquerda; a medida provisória
# admite o sufixo de reedição (`2200-2`).
_NUMERO_OBRA = {
    kind: re.compile(rf"{_NUM}(?:-{_NUM})?" if kind == "medida_provisoria" else _NUM)
    for kind in _KIND_URN
}


def _numero_valido(kind: str, numero: str) -> bool:
    gramatica = _NUMERO_OBRA.get(kind)
    return gramatica is not None and gramatica.fullmatch(numero) is not None



def _data_valida(data: str | None) -> date | None:
    if not data or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data):
        return None
    try:
        return date.fromisoformat(data)
    except ValueError:
        return None


def urn_lexml(obra: WorkKey, caminho: str | None = None, data: str | None = None) -> str | None:
    """URN LexML da obra (com `!fragmento` se houver caminho), ou `None`.

    `data` é a data (ISO, `AAAA-MM-DD`) do ato, tal como veio da obra capturada: o `WorkKey` não
    a carrega. Sem data conhecida, com data malformada ou de ano diferente do da obra, ou para
    autoridade/espécie sem mapa LexML conhecido, devolve `None`. Caminho inválido levanta
    `ValueError`.
    """
    fragmento = caminho_para_lexml(caminho) if caminho is not None else None
    if caminho is not None and _parse_caminho(caminho).escopos:
        raise ValueError(f"escopo sem correspondência LexML verificada (0088 §2.3.1): {caminho!r}")
    dt = _data_valida(data)
    if dt is None or dt.year != obra.year:
        return None
    if obra.authority != "federal" or obra.kind not in _KIND_URN:
        return None
    if not _numero_valido(obra.kind, obra.number):
        return None
    urn = f"urn:lex:br:federal:{_KIND_URN[obra.kind]}:{dt.isoformat()};{obra.number}"
    return f"{urn}!{fragmento}" if fragmento is not None else urn


def _parse_urn(urn: str) -> tuple[WorkKey, str | None, date, str] | None:
    """(obra, caminho|None, data, fragmento LexML bruto); `None` se inválida."""
    m = _URN_RE.fullmatch(urn.strip())
    if not m:
        return None
    kind = _URN_KIND.get(m.group(1))
    dt = _data_valida(m.group(2))
    if kind is None or dt is None or not _numero_valido(kind, m.group(3)):
        return None
    caminho = None
    fragmento = m.group(4)
    if fragmento is not None:
        try:
            if _parse_lexml(fragmento).escopos:
                return None
            caminho = lexml_para_caminho(fragmento)
        except ValueError:
            return None
    return WorkKey("federal", kind, m.group(3), dt.year), caminho, dt, fragmento or ""


def parse_urn_lexml(urn: str) -> tuple[WorkKey, str | None] | None:
    """URN LexML -> (obra, caminho interno ou None); `None` se a URN for inválida ou sem mapa."""
    if not isinstance(urn, str):
        return None
    achado = _parse_urn(urn)
    if achado is None:
        return None
    return achado[0], achado[1]
