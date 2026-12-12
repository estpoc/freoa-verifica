"""API de jurisprudência do STF (`POST /api/search/search`): consulta por janela de data, envelope e leitura por base.

Funções puras, sem rede: o POST sai SEMPRE pelo transporte comum (`httputil.connector_fetch`), no `StfConnector`. Aqui só se
monta o corpo da consulta, valida o envelope da resposta e se lê cada documento.

Não existe consulta por texto: o corpo carrega só o filtro de base e uma faixa de data (julgamento ou publicação), com a
paginação por identificador público. Nada aqui recebe termo de pesquisa.

Bases lidas: `acordaos`, `decisoes` (monocráticas e da presidência) e `sumulas`. Limites da API (observados em 03/12/2026):
`size` <= 250; além de 10.000 posições só `search_after` com `sort` por `id`, que é o que se usa.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from freoa_verifica.connectors.base import ParsedDecision, Unavailable

API_URL = "https://jurisprudencia.stf.jus.br/api/search/search"
BASES = ("acordaos", "decisoes", "sumulas")
TAMANHO_MAX = 250
# Campo de data da janela -> campo da API.
CAMPOS_DATA = {"publicacao": "publicacao_data", "julgamento": "julgamento_data"}


class LimiteDaApi(ValueError):
    """Pedido que a API recusaria (`size` > 250) ou que a coleta não admite (base ou data inválida): nunca é enviado."""


@dataclass(frozen=True)
class Campo:
    """Tipo de um campo do `_source` e se ele é obrigatório (ausente, nulo ou vazio = erro, não ausência)."""

    tipo: str  # txt | str | bruto | ident | data | num | int | bool | lista
    obrigatorio: bool = False


# ESQUEMA do `_source`: cada campo que o código lê, por base. NADA lê o `_source` cru fora de `normalizar`. Valor fora do esquema
# = `stf_api_campo_invalido:<campo>`.
#   txt   str | None | lista de str; fim de linha normalizado, 3+ quebras viram 2, bordas aparadas; vazio vale como ausente.
#   str   str | None, aparada.   bruto  str | None SEM aparar nem normalizar (lista recusa).   ident  str obrigatória, aparada (`id`, `base`).
#   data  str | None (só vale a string INTEIRA AAAA-MM-DD; qualquer outra forma é data ausente).   num  str | int (bool NÃO é int) | None, normalizado para str.
#   int   int (bool NÃO é int) | None.    bool  bool | None (None = False); 0, 1 e "true" são erro.   lista  lista de str | None.
#   boolnulo  bool | None, SEM converter: None segue None (a saída distingue "falso" de "a fonte não trouxe"); 0, 1 e "true" são erro.
_C = Campo
_COMUNS = {"id": _C("ident", True), "base": _C("ident", True), "titulo": _C("bruto"), "dg_atualizado_em": _C("str"),
           "publicacao_data": _C("data"), "julgamento_data": _C("data")}
_PROCESSO = {"processo_classe_processual_unificada_classe_sigla": _C("str"),
             "processo_classe_processual_unificada_extenso": _C("txt"), "processo_numero": _C("num"),
             "processo_codigo_completo": _C("bruto"), "procedencia_geografica_uf_sigla": _C("str")}
ESQUEMA: dict[str, dict[str, Campo]] = {
    "acordaos": {
        **_COMUNS, **_PROCESSO, "relator_processo_nome": _C("txt"), "relator_acordao_nome": _C("txt"),
        "orgao_julgador": _C("txt"), "is_repercussao_geral": _C("boolnulo"), "ementa_texto": _C("txt"), "acordao_ata": _C("txt"),
        "inteiro_teor_texto": _C("txt"), "inteiro_teor_url": _C("str"), "documental_tese_tipo": _C("txt"),
        "documental_tese_texto": _C("txt"), "documental_tese_tema_texto": _C("txt"), "documental_indexacao_texto": _C("txt"),
        "externo_seq_objeto_incidente": _C("int"),
    },
    "decisoes": {
        **_COMUNS, **_PROCESSO, "is_decisao_presidencia": _C("boolnulo"), "presidente_nome": _C("txt"),
        "relator_processo_nome": _C("txt"), "relator_decisao_nome": _C("txt"), "decisao_texto": _C("txt"),
        "inteiro_teor_url": _C("str"), "externo_seq_objeto_incidente": _C("int"),
    },
    "sumulas": {
        **_COMUNS, "titulo": _C("txt", True), "sumula_numero": _C("num", True), "orgao_julgador": _C("txt"),
        "is_vinculante": _C("bool", True), "sumula_texto": _C("txt"), "situacao_sumula": _C("str"),
        "documental_observacao_texto": _C("txt"), "documental_publicacao_lista_texto": _C("txt"),
        "processo_precedente_texto": _C("txt"), "aprovacao_url": _C("str"), "ramo_direito": _C("lista"),
    },
}
# Só o que o código usa: ficam de fora os campos `*_html` (duplicam o texto), partes e legislação citada.
CAMPOS_FONTE: dict[str, list[str]] = {b: list(campos) for b, campos in ESQUEMA.items()}  # `montar_consulta` devolve CÓPIA

# Id da API: só a FORMA é validada (`str`, 1 a 64 caracteres de `[A-Za-z0-9_-]`); o prefixo (`sjur`, `colac`, `despacho`,
# `seq-sumula`, `repercussao-geral`...) não é: ninguém conhece a lista fechada.
ID_SEGURO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def id_valido(ident: Any) -> bool:
    return isinstance(ident, str) and bool(ID_SEGURO.fullmatch(ident))  # fullmatch: `$` aceitaria um "\n" final


def invalido(marcador: str) -> Unavailable:
    return Unavailable("resposta_inesperada", "resposta_inesperada", {"marcador": marcador})


def _fora(campo: str) -> Unavailable:
    return Unavailable(f"stf_api_campo_invalido:{campo}", "resposta_inesperada",
                       {"marcador": "stf_api_campo_invalido", "campo": campo})


# -- consulta ------------------------------------------------------------------------------------------------------


_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # só `fullmatch`: nem `$` (aceita "\n" final) nem prefixo


def data_iso(valor: Any, nome: str) -> str:
    """`date` (não `datetime`) ou a string EXATA `AAAA-MM-DD` -> `AAAA-MM-DD`; qualquer outra coisa é recusada antes do envio.

    `date.fromisoformat` aceita, conforme a versão do Python, formas como `20261110` ou `2026-W46-2`: por isso o formato é conferido antes."""
    if isinstance(valor, datetime):
        raise LimiteDaApi(f"stf_api_data_invalida:{nome}")
    try:
        if isinstance(valor, date):
            return valor.isoformat()
        if not isinstance(valor, str) or _ISO.fullmatch(valor) is None:
            raise ValueError(valor)
        return date.fromisoformat(valor).isoformat()
    except (TypeError, ValueError) as exc:
        raise LimiteDaApi(f"stf_api_data_invalida:{nome}") from exc


def montar_consulta(
    base: str, *, desde: date | str, ate: date | str, tamanho: int = TAMANHO_MAX, depois_de: str | None = None,
    campo_data: str = "julgamento", total: bool = False,
) -> dict[str, Any]:
    """Corpo da consulta. `depois_de` = último `id` da página anterior (`search_after`, sort por `id`).

    `ate` é inclusivo (vira `lt` do dia seguinte: em campo com hora, `lte` de uma data cortaria o dia). Não há parâmetro de texto
    nem consulta por id: o corpo só pode ter as cláusulas de `conferir_corpo`.
    """
    if base not in BASES:
        raise LimiteDaApi(f"stf_api_base_fora_da_coleta:{base}")
    if isinstance(tamanho, bool) or not isinstance(tamanho, int) or tamanho < 1:
        raise LimiteDaApi("stf_api_size_invalido")
    if tamanho > TAMANHO_MAX:
        raise LimiteDaApi("stf_api_size_acima_de_250")
    if campo_data not in CAMPOS_DATA:
        raise LimiteDaApi(f"stf_api_campo_de_data_invalido:{campo_data}")
    faixa = {"format": "yyyy-MM-dd", "gte": data_iso(desde, "desde"), "lt": dia_seguinte(ate)}  # a janela é obrigatória
    filtros = [{"range": {CAMPOS_DATA[campo_data]: faixa}}]
    corpo: dict[str, Any] = {
        "query": {"bool": {"filter": filtros, "must": [{"term": {"base": base}}]}},
        "_source": list(CAMPOS_FONTE[base]),  # cópia: o chamador pode mexer no corpo sem mexer na lista fechada do módulo
        "size": tamanho,
        "sort": [{"id": "asc"}],
        "track_total_hits": bool(total),
    }
    if depois_de is not None:
        if not id_valido(depois_de):
            raise LimiteDaApi("stf_api_search_after_invalido")
        corpo["search_after"] = [depois_de]
    return corpo


def dia_seguinte(valor: Any) -> str:
    """`AAAA-MM-DD` do dia seguinte a `valor`; `date.max` (sem dia seguinte) é erro de argumento, não `OverflowError`."""
    try:
        return (date.fromisoformat(data_iso(valor, "ate")) + timedelta(days=1)).isoformat()
    except OverflowError as exc:
        raise LimiteDaApi("stf_api_data_invalida:ate") from exc


_TOPO = {"query", "_source", "size", "sort", "track_total_hits", "search_after"}


def conferir_corpo(corpo: Any) -> None:
    """Recusa, antes do envio, qualquer corpo fora da lista FECHADA que `montar_consulta` emite: `query.bool` só com `filter`
    (um `range` em campo de data) e `must` (um `term` em `base`), mais `_source`, `size`, `sort` por id, `track_total_hits` e
    `search_after`. Nenhuma cláusula de texto (`match`, `query_string`, `wildcard`...) passa, de onde quer que venha."""
    def erro() -> LimiteDaApi:
        return LimiteDaApi("stf_api_corpo_fora_da_lista")
    if not isinstance(corpo, dict) or not set(corpo) <= _TOPO or not {"query", "_source", "size", "sort"} <= set(corpo):
        raise erro()
    q = corpo["query"]
    if not isinstance(q, dict) or set(q) != {"bool"} or not isinstance(q["bool"], dict) or set(q["bool"]) != {"filter", "must"}:
        raise erro()
    base = None
    if q["bool"]["must"] and isinstance(q["bool"]["must"], list) and len(q["bool"]["must"]) == 1:
        t = q["bool"]["must"][0]
        if isinstance(t, dict) and set(t) == {"term"} and isinstance(t["term"], dict) and set(t["term"]) == {"base"} \
                and t["term"]["base"] in BASES:
            base = t["term"]["base"]
    if base is None or corpo["_source"] != CAMPOS_FONTE[base] or corpo["sort"] != [{"id": "asc"}]:
        raise erro()
    filtros = q["bool"]["filter"]
    if not isinstance(filtros, list) or len(filtros) != 1:  # exatamente uma janela: sem ela seria a base inteira
        raise erro()
    f = filtros[0]
    ok = isinstance(f, dict) and set(f) == {"range"} and isinstance(f["range"], dict) and len(f["range"]) == 1
    campo, faixa = next(iter(f["range"].items())) if ok else (None, None)
    if campo not in CAMPOS_DATA.values() or not isinstance(faixa, dict) or set(faixa) != {"format", "gte", "lt"} \
            or faixa["format"] != "yyyy-MM-dd":
        raise erro()
    dias = []
    for lim in (faixa["gte"], faixa["lt"]):  # datas ISO válidas: nada de date-math ("now+100y"), texto ou dicionário
        if not isinstance(lim, str) or not _ISO.fullmatch(lim):
            raise erro()
        try:
            dias.append(date.fromisoformat(lim))
        except ValueError:
            raise erro() from None
    if dias[0] >= dias[1]:
        raise erro()
    if isinstance(corpo["size"], bool) or not isinstance(corpo["size"], int) or not 1 <= corpo["size"] <= TAMANHO_MAX:
        raise erro()
    if not isinstance(corpo.get("track_total_hits", False), bool):
        raise erro()
    if "search_after" in corpo and not (isinstance(corpo["search_after"], list) and len(corpo["search_after"]) == 1
                                           and id_valido(corpo["search_after"][0])):
        raise erro()


def corpo_bytes(corpo: dict[str, Any]) -> bytes:
    return json.dumps(corpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# -- envelope -------------------------------------------------------------------------------------------------------


@dataclass
class Envelope:
    total: int | None
    total_exato: bool
    hits: list[dict[str, Any]] = field(default_factory=list)  # {"id", "source", "sort"}



_SHARDS_CHAVES = frozenset({"total", "successful", "skipped", "failed"})


def _conferir_shards(shards: Any) -> None:
    """`_shards` SÓ na forma fechada do esquema: as quatro chaves `total`, `successful`, `skipped`, `failed` (nenhuma outra, como
    `failures`), todas inteiras, `total` > 0, `successful == total`, `skipped == 0`, `failed == 0`. Fora da forma = `stf_api_shards_invalido`;
    na forma, mas com shard falho, pulado ou sem sucesso = `stf_api_resposta_parcial`. Nunca página válida, nem "zero resultados"."""
    if not isinstance(shards, dict) or set(shards) != _SHARDS_CHAVES or not all(_inteiro(v) for v in shards.values()) \
            or shards["total"] == 0:
        raise invalido("stf_api_shards_invalido")
    if shards["failed"] != 0 or shards["skipped"] != 0 or shards["successful"] != shards["total"]:
        raise invalido("stf_api_resposta_parcial")


def _sem_chave_duplicada(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pares:
        if k in obj:
            raise ValueError("chave duplicada")
        obj[k] = v
    return obj


# ASSINATURA FECHADA do envelope: só o formato que o conector lê (as fixtures o reproduzem), com o TIPO de cada campo. No formato: `search_id` e `took` inteiros,
# `timed_out` false, `max_score` null no topo de `hits`, e em CADA hit `_index` (str) e `_score` (null); `_ignored` (lista de str) só em
# alguns. O que aparece em todas é OBRIGATÓRIO; chave nova (ex.: `terminated_early`) é recusada. Só `total` (página que não pediu a contagem;
# nenhuma captura é de 2ª página) e `_ignored` podem faltar; `total`, se vier, tem de ser o objeto `{value, relation}`.
_CHAVES_TOPO = frozenset({"result", "search_id"})
_CHAVES_RESULT = frozenset({"took", "timed_out", "_shards", "hits"})
_CHAVES_HITS_OBRIGATORIAS = frozenset({"max_score", "hits"})
_CHAVES_HITS = _CHAVES_HITS_OBRIGATORIAS | {"total"}
_CHAVES_TOTAL = frozenset({"value", "relation"})
_CHAVES_HIT_OBRIGATORIAS = frozenset({"_id", "_source", "sort", "_index", "_score"})
_CHAVES_HIT = _CHAVES_HIT_OBRIGATORIAS | {"_ignored"}


def _inteiro(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def ler_envelope(corpo: str) -> Envelope:
    """Valida o envelope `{"result": {"hits": {"total", "hits": [{"_id","_source","sort"}]}}}`.

    Corpo que não é isto (HTML, `{"detail": ...}`, JSON de outra forma) é `resposta_inesperada`: nunca "zero resultados".
    Resposta parcial do Elasticsearch (`timed_out`, `_shards` com falha) também: faltam documentos. O JSON é lido sem chave duplicada e
    com o conjunto de chaves FECHADO ao do esquema (topo, `result`, `hits`, `total` e cada hit). A identidade é obrigatória e
    tripla: `_id`, `_source.id` e `sort` (uma `str`) iguais em todo hit; id repetido na resposta é recusado.
    """
    try:
        pagina = json.loads(corpo, object_pairs_hook=_sem_chave_duplicada)  # chave duplicada (timed_out duas vezes...) = recusa
        if set(pagina) != _CHAVES_TOPO or not _inteiro(pagina["search_id"]):
            raise KeyError("topo")
        resultado = pagina["result"]
        if set(resultado) != _CHAVES_RESULT or not _inteiro(resultado["took"]):
            raise KeyError("result")
        hits = resultado["hits"]
        if not isinstance(hits, dict) or not _CHAVES_HITS_OBRIGATORIAS <= set(hits) <= _CHAVES_HITS or hits["max_score"] is not None:
            raise KeyError("hits")
        lista = hits["hits"]
        total = hits.get("total", {"value": None, "relation": None})  # ausente = a página não pediu a contagem
        if not isinstance(lista, list) or not isinstance(total, dict) or set(total) != _CHAVES_TOTAL \
                or ("total" in hits and total["relation"] not in ("eq", "gte")):
            raise TypeError
    except (ValueError, KeyError, TypeError, RecursionError) as exc:  # RecursionError: JSON profundo demais
        raise invalido("stf_api_envelope") from exc
    if resultado.get("timed_out") is True:
        raise invalido("stf_api_resposta_parcial")
    if resultado.get("timed_out") is not False:  # o esquema exige `false`; ausente ou de outro tipo não é o formato aceito
        raise invalido("stf_api_envelope")
    _conferir_shards(resultado.get("_shards"))
    valor = total["value"]
    if "total" in hits and (isinstance(valor, bool) or not isinstance(valor, int) or valor < 0):
        raise invalido("stf_api_total_invalido")
    saida = Envelope(valor, total["relation"] == "eq")
    vistos: set[str] = set()
    for h in lista:
        if not isinstance(h, dict) or not _CHAVES_HIT_OBRIGATORIAS <= set(h) <= _CHAVES_HIT or not isinstance(h["_index"], str) \
                or h["_score"] is not None or ("_ignored" in h and not (isinstance(h["_ignored"], list)
                                                                       and all(isinstance(i, str) for i in h["_ignored"]))):
            raise invalido("stf_api_hit")
        try:
            json.dumps(h, ensure_ascii=False).encode("utf-8")  # substituto UTF-16 isolado (`\ud800`) em qualquer texto do hit
        except (UnicodeEncodeError, RecursionError) as exc:
            raise invalido("stf_api_hit") from exc
        src = h["_source"]
        if not isinstance(src, dict):
            raise invalido("stf_api_hit")
        ordem = h.get("sort")
        if not (isinstance(ordem, list) and len(ordem) == 1 and isinstance(ordem[0], str)):
            raise invalido("stf_api_sort_malformado" if ordem is not None else "stf_api_identidade_incompleta")
        if "id" not in src or "_id" not in h:
            raise invalido("stf_api_identidade_incompleta")
        ident = src["id"]
        if not id_valido(ident):
            raise invalido("stf_api_id_invalido")
        if h["_id"] != ident or ordem[0] != ident:  # documento gravado sob id trocado seria silencioso
            raise invalido("stf_api_id_divergente")
        if ident in vistos:
            raise invalido("stf_api_id_repetido")
        vistos.add(ident)
        saida.hits.append({"id": ident, "source": src, "sort": ordem})
    return saida


# -- leitura de cada documento -----------------------------------------------------------------------------------

_TRES_QUEBRAS = re.compile(r"\n{3,}")


def _texto(valor: str) -> str:
    return _TRES_QUEBRAS.sub("\n\n", valor.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _normalizar_campo(campo: str, c: Campo, valor: Any) -> Any:
    t = c.tipo
    if t == "bool":
        if valor is not None and not isinstance(valor, bool):
            raise _fora(campo)
        if c.obrigatorio and valor is None:
            raise _fora(campo)
        return bool(valor)
    if t == "boolnulo":
        if valor is not None and not isinstance(valor, bool):
            raise _fora(campo)
        return valor
    if t == "int":
        if valor is not None and (isinstance(valor, bool) or not isinstance(valor, int)):
            raise _fora(campo)
        return valor
    if t == "lista":
        if valor is not None and not (isinstance(valor, list) and all(isinstance(v, str) for v in valor)):
            raise _fora(campo)
        r: Any = [v.strip() for v in valor if v.strip()] if valor else None
        r = r or None
    elif t == "txt":
        if valor is None:
            r = ""
        elif isinstance(valor, str):
            r = _texto(valor)
        elif isinstance(valor, list) and all(isinstance(v, str) for v in valor):
            r = _texto("\n".join(v for v in valor if v))
        else:
            raise _fora(campo)
    elif t == "data":  # SEM aparar: "2026-11-10\n" não é data
        if valor is not None and not isinstance(valor, str):
            raise _fora(campo)
        r = valor or ""
    elif t == "bruto":  # o valor como veio: a gramática do processo é aplicada a ele, sem arrumar nada
        if valor is not None and not isinstance(valor, str):
            raise _fora(campo)
        r = valor or ""
    elif t in ("str", "ident"):
        if valor is not None and not isinstance(valor, str):
            raise _fora(campo)
        r = (valor or "").strip()
    elif t == "num":
        if valor is not None and (isinstance(valor, bool) or not isinstance(valor, (str, int))):
            raise _fora(campo)
        r = "" if valor is None else str(valor)  # SEM aparar: " 38 " não é número
    else:  # pragma: no cover - esquema malformado
        raise AssertionError(t)
    if c.obrigatorio and not r:
        raise _fora(campo)
    return r


def normalizar(base: str, src: Any) -> dict[str, Any]:
    """`_source` -> valores normalizados, TODOS os campos do esquema da base (ausente = vazio/None/False). Única porta de leitura."""
    if base not in ESQUEMA or not isinstance(src, dict):
        raise _fora("_source")
    if not set(src) <= set(ESQUEMA[base]):  # chave que NÃO foi pedida (partes, advogados...): nada que não foi pedido entra em fixture
        raise invalido("stf_api_hit")
    return {campo: _normalizar_campo(campo, c, src.get(campo)) for campo, c in ESQUEMA[base].items()}


def _dia(valor: Any, campo: str) -> str | None:
    """O campo de data INTEIRO como `AAAA-MM-DD` (nada de prefixo: `2026-11-10 a confirmar` não é 10/11); ausente ou em outro
    formato = None; dia que não existe é erro, não data."""
    if _ISO.fullmatch(valor or "") is None:
        return None
    try:
        date.fromisoformat(valor)
    except ValueError as exc:
        raise _fora(campo) from exc
    return valor


# Único valor do esquema que afirma perda de vigor: "Cancelada" (a outra, "Aprovada", é o ato de aprovação). Qualquer
# outro texto fica `desconhecida`, com o texto oficial preservado: valor que a API ainda não mostrou não tem tradução por palpite.
# Só vale IGUALDADE com esta lista fechada (nada de "contém"); ela só cresce por decisão do projeto.
_SITUACAO_OFICIAL = {"cancelada": "cancelada"}


def situacao_da_sumula(oficial: str | None) -> dict[str, Any]:
    """`situacao_sumula` da API -> `{"valor", "texto_oficial"}`. "Aprovada" é o ato de aprovação, não prova de vigência."""
    bruto = (oficial or "").strip()
    return {"valor": _SITUACAO_OFICIAL.get(" ".join(bruto.casefold().split()), "desconhecida"), "texto_oficial": bruto or None}


def parse_hit(base: str, hit: dict[str, Any]) -> ParsedDecision:
    """Um documento da API -> `ParsedDecision` do perfil da base; o texto vai na íntegra.

    Todo campo passa pelo esquema (`normalizar`) ANTES de qualquer outra coisa; a base do hit tem de ser a pedida e o `id` do
    `_source` o do hit."""
    if base not in BASES:
        raise LimiteDaApi(f"stf_api_base_fora_da_coleta:{base}")
    if isinstance(hit["source"], dict) and hit["source"].get("base") != base:  # antes do esquema: de outra base, as chaves também diferem
        raise _fora("base")
    n = normalizar(base, hit["source"])
    if n["id"] != hit["id"]:
        raise _fora("id")
    return {"acordaos": _acordao, "decisoes": _decisao, "sumulas": _sumula}[base](hit["id"], n)


# GRAMÁTICA FECHADA do processo (título e código completo CRUS, `fullmatch`, nada arrumado): `SIGLA`, um espaço, o número (dígitos ASCII
# sem zero à esquerda; ponto no número, de milhar ou não, RECUSA) e, opcionalmente, sufixos de incidente (`MC-Ref`, `RG`, `AgR-sétimo`),
# cada palavra separada por UM espaço, só com letras do português (com acento), dígitos e hífen. No formato lido, título == código
# completo, byte a byte. Documento fora da gramática interrompe a janela com o motivo (abstenção ruidosa).
_LETRA = "A-Za-zÁÀÂÃÉÊÍÓÔÕÚÇÜáàâãéêíóôõúçü"
_PROC_RE = re.compile(rf"([A-Za-z]+) ([1-9][0-9]*)((?: [{_LETRA}][{_LETRA}0-9-]*)*)")
_NUMERO_CANONICO = re.compile(r"[1-9][0-9]*")  # `[0-9]` é ASCII: `\d` aceitaria dígitos de outros sistemas


def _numero_canonico(valor: str) -> str:
    """Número do processo só dígitos ASCII, sem zero à esquerda e SEM aparar: ` 38 `, `38\n`, `038`, `38.` e `3 8` recusam."""
    if _NUMERO_CANONICO.fullmatch(valor) is None:
        raise invalido("stf_api_processo_nao_canonico")
    return valor


def _processo(n: dict[str, Any]) -> tuple[str, str]:
    """Classe (maiúsculas) e número (canônico) do processo. Título E código completo passam por `fullmatch` na gramática fechada
    (`SIGLA número [sufixos]`); qualquer outra forma é `stf_api_processo_nao_conferido`. Os dois têm de ser IGUAIS, sufixos inclusive
    (o esquema os trata como idênticos): divergência é `stf_api_processo_divergente` (título e código divergentes recusam; o texto do ato não é conferido). Classe e número dos campos próprios, quando vierem, têm de concordar. O número do campo próprio já tem de ser canônico."""
    lidos = []
    for texto in (n["processo_codigo_completo"], n["titulo"]):
        m = _PROC_RE.fullmatch(texto or "")
        if m is None:
            raise invalido("stf_api_processo_nao_conferido")
        lidos.append((m.group(1).upper(), m.group(2), m.group(3)))
    classe = n["processo_classe_processual_unificada_classe_sigla"]
    numero = n["processo_numero"]
    if n["processo_codigo_completo"] != n["titulo"] or (classe and classe.upper() != lidos[0][0]) \
            or (numero and _numero_canonico(numero) != lidos[0][1]):
        raise invalido("stf_api_processo_divergente")
    return lidos[0][0], lidos[0][1]


def _proveniencia(n: dict[str, Any], base: str, ident: str) -> dict[str, Any]:
    return {"api_id": ident, "base": base, "titulo": n["titulo"] or None, "dg_atualizado_em": n["dg_atualizado_em"] or None,
            "inteiro_teor_url": n.get("inteiro_teor_url") or None, "seq_objeto_incidente": n.get("externo_seq_objeto_incidente"),
            "uf": n.get("procedencia_geografica_uf_sigla") or None}


def _acordao(ident: str, n: dict[str, Any]) -> ParsedDecision:
    classe, numero = _processo(n)
    integra, url = _com_conteudo(n["inteiro_teor_texto"]), n["inteiro_teor_url"] or None
    ementa = _com_conteudo(n["ementa_texto"])
    if not integra and not ementa:  # o formato lido traz os dois textos; sem nenhum não há o que publicar
        raise invalido("stf_api_hit")
    stf = {
        **_proveniencia(n, "acordaos", ident),
        "classe_extenso": n["processo_classe_processual_unificada_extenso"] or None,
        "relator_processo": n["relator_processo_nome"] or None, "relator_acordao": n["relator_acordao_nome"] or None,
        # valor BRUTO do campo da fonte: não diz se a repercussão foi reconhecida ou negada; ausente quando a fonte não traz
        **({} if n["is_repercussao_geral"] is None else {"is_repercussao_geral": n["is_repercussao_geral"]}),
        "tese_tipo": n["documental_tese_tipo"] or None,
        "tese": n["documental_tese_texto"] or None, "tema": n["documental_tese_tema_texto"] or None,
        "indexacao": n["documental_indexacao_texto"] or None, "ata": n["acordao_ata"] or None,
        "inteiro_teor_na_api": bool(integra),
    }
    meta: dict[str, Any] = {"processo": numero, "stf": stf}
    if integra:
        meta["documento"] = "inteiro_teor"
    else:  # acórdão sem texto na API: só a ementa; o PDF (redir.stf.jus.br, sob desafio) nunca é buscado
        meta["integra_motivo"] = "stf_api_inteiro_teor_texto_vazio"
    return ParsedDecision(
        profile="stf_api_acordao" if integra else "stf_api_acordao_ementa", kind="acordao", court="STF", official_id=ident,
        ementa=ementa or None, text=integra, judgment_date=_dia(n["julgamento_data"], "julgamento_data"),
        publication_date=_dia(n["publicacao_data"], "publicacao_data"), rapporteur=stf["relator_acordao"] or stf["relator_processo"],
        organ=n["orgao_julgador"] or None, class_name=classe,
        documents=[{"url": url, "label": "inteiro_teor"}] if url else [], metadata=meta,
    )


def _decisao(ident: str, n: dict[str, Any]) -> ParsedDecision:
    classe, numero = _processo(n)
    texto, presidencia, url = _com_conteudo(n["decisao_texto"]), n["is_decisao_presidencia"], n["inteiro_teor_url"] or None  # presidencia: True, False ou None (a fonte não disse)
    # Relatoria: Presidência (True): quem decidiu ou o presidente, senão AUSENTE; não é da Presidência (False): quem decidiu, senão o relator
    # do processo (é o formato lido); indicador ausente (None): só quem decidiu, senão AUSENTE (a fonte não disse nada).
    relator = (n["relator_decisao_nome"] or n["presidente_nome"]) if presidencia else (
        n["relator_decisao_nome"] or (n["relator_processo_nome"] if presidencia is False else ""))
    stf = {**_proveniencia(n, "decisoes", ident), **({} if presidencia is None else {"presidencia": presidencia}),
           "relator_processo": n["relator_processo_nome"] or None, "inteiro_teor_na_api": bool(texto)}
    meta: dict[str, Any] = {"processo": numero, "stf": stf}
    if texto:
        meta["documento"] = "inteiro_teor"
    else:
        meta["integra_motivo"] = "stf_api_decisao_texto_vazio"
    return ParsedDecision(
        profile="stf_api_decisao", kind="decisao_monocratica", court="STF", official_id=ident, ementa=None, text=texto,
        judgment_date=_dia(n["julgamento_data"], "julgamento_data"), publication_date=_dia(n["publicacao_data"], "publicacao_data"), rapporteur=relator or None,
        organ="Presidência" if presidencia else None, class_name=classe,
        documents=[{"url": url, "label": "inteiro_teor"}] if url else [], metadata=meta,
    )


# o título é a única prova da classe além do flag: «Súmula N» ou «Súmula Vinculante N», N só dígitos decimais ASCII, tudo casado
# até 9 dígitos (nenhuma súmula chega perto): número maior é identidade ambígua e nunca vai a `int()` (limite de dígitos do Python)
_TITULO_SUMULA = re.compile(r"^s[úu]mula(\s+vinculante)?\s+([0-9]{1,9})$", re.IGNORECASE)
_DECIMAL = re.compile(r"[0-9]{1,9}")


def official_id_sumula(classe: str, numero: int | str) -> str:
    """official_id canônico da súmula (inteiro decimal, sem zeros à esquerda; o mesmo do conector do portal)."""
    return f"{classe} {int(numero)}"


def _classe_da_sumula(n: dict[str, Any]) -> bool:
    """True = vinculante. Só vale se `is_vinculante` concorda com o título inteiro E `sumula_numero` (só dígitos decimais) é
    IGUAL ao N do título; qualquer discordância é identidade ambígua (`stf_api_classe_ambigua`) e nada é aceito."""
    m = _TITULO_SUMULA.fullmatch(" ".join(n["titulo"].split()))
    if m is None or bool(m.group(1)) != n["is_vinculante"]:
        raise invalido("stf_api_classe_ambigua")
    if not _DECIMAL.fullmatch(n["sumula_numero"]) or int(n["sumula_numero"]) != int(m.group(2)) or int(n["sumula_numero"]) == 0:
        raise invalido("stf_api_classe_ambigua")
    return n["is_vinculante"]


_SEM_CONTEUDO = re.compile("[\\s\u200b\u200c\u200d\u2060\ufeff]+")  # espaço e caracteres de largura zero


def _com_conteudo(texto: str) -> str:
    """O próprio texto; vazio quando só traz espaço ou caractere de largura zero (campo tratado como AUSENTE)."""
    return texto if _SEM_CONTEUDO.sub("", texto) else ""


def _sumula(ident: str, n: dict[str, Any]) -> ParsedDecision:
    classe = "Súmula Vinculante" if _classe_da_sumula(n) else "Súmula"
    numero = str(int(n["sumula_numero"]))
    texto, rotulo = n["sumula_texto"], official_id_sumula(classe, n["sumula_numero"])
    if not _SEM_CONTEUDO.sub("", texto):  # toda súmula traz enunciado; sem ele (ou só espaço/largura zero) não há o que publicar
        raise invalido("stf_api_hit")
    stf = {**_proveniencia(n, "sumulas", ident), "situacao_sumula": n["situacao_sumula"] or None,
           "observacao": n["documental_observacao_texto"] or None,
           "publicacao": n["documental_publicacao_lista_texto"] or None,
           "precedentes": n["processo_precedente_texto"] or None,
           "ramo_direito": n["ramo_direito"], "aprovacao_url": n["aprovacao_url"] or None}
    return ParsedDecision(
        profile="stf_api_sumula", kind="sumula_vinculante" if classe == "Súmula Vinculante" else "sumula", court="STF", official_id=rotulo,
        ementa=f"{rotulo}. {texto}" if texto else None, text=texto, judgment_date=_dia(n["julgamento_data"], "julgamento_data"),
        publication_date=_dia(n["publicacao_data"], "publicacao_data"), organ=n["orgao_julgador"] or None, class_name=classe,
        metadata={"processo": numero, "numero": int(numero), "stf": stf,
                  "situacao_precedente": situacao_da_sumula(n["situacao_sumula"])},
    )
