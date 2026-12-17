"""Fachada única do FREOA Verifica — tipos simples, chaves em português."""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import threading
from dataclasses import asdict, replace
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from freoa_verifica.aliases import WorkKey
from freoa_verifica.authority import RULES_VERSION as AUTHORITY_RULES_VERSION
from freoa_verifica.authority import as_dict as authority_as_dict
from freoa_verifica.authority import classify_authority
from freoa_verifica.citation import Citation, extract, parse_one
from freoa_verifica.contrato import CONTRATO_VERSAO
from freoa_verifica.courts import normalize_court
from freoa_verifica.search import buscar_and_or, consulta_fts, normalize_fts_query
from freoa_verifica.connectors.guarda import BLOQUEIAM_A_FONTE, GuardaExecucao, da_chamada

_ctx_abrangencia: ContextVar[str] = ContextVar("abrangencia_obter_dispositivo", default="dispositivo")
_ctx_cache_capturas: ContextVar[dict | None] = ContextVar("cache_capturas_recentes", default=None)
from freoa_verifica.connectors.base import (
    AmbiguousCandidates,
    Candidate,
    ParsedDecision,
    Unavailable,
    get_connector,
    registry,
    sob_guarda,
)
from freoa_verifica.identity import IdentityMismatch, validate_identity, requested_date, declared_identity
from freoa_verifica.ids import new_ulid
from freoa_verifica.parsers.paths import int_to_roman
from freoa_verifica.parsers.model import (
    document_from_dict,
    EditorialBlock,
    Issue,
    ParsedDocument,
    Provision,
    Redaction,
)
from freoa_verifica.store import blobs, repo
from freoa_verifica.store.db import connect, data_home
from freoa_verifica.temporal import _parse_iso, data_iso_valida, today_sp
from freoa_verifica.texto_resposta import (ORIGEM_LEGADO, ORIGEM_LEGADO_CONFERIDO, ORIGEM_PADRAO_FONTE, content_type_do_response,
                                           interpretar_legado_padrao)
from freoa_verifica.transport import _CIRCUIT_BREAKERS, Response
from freoa_verifica import situacao  # C2
from freoa_verifica import vigencia
from freoa_verifica import lexml_ids as _lexml  # decisão 0100, seção 2
from freoa_verifica import qualificacao as _qualificacao  # A3
from freoa_verifica.verify import (
    MemoryResolver,
    ResolvedWork,
    SourceUnavailable,
    SourceAmbiguous,
    _current_redaction,
    _provision_blocking_issues,
    _find_provision,
    _caput_nao_representado,
    _alternativas_caput,
    _reading_blockers,
    _temporal_select,
    _camara_sem_historia,
    _annotations_for_cut,
    INICIO_ATUAL_NAO_DOCUMENTADO,
    _inferir_esfera,
    campos_evidencia,
    campos_evidencia_obra,
    _redaction_by_id,
    _result_to_json,
    persistir_resultado,
    pode_negar,
    populate_from_parsed,
    verificar,
)

from freoa_verifica import acervo as _acervo
from freoa_verifica import revalidacao as _revalidacao
from freoa_verifica.limites import CANCELADO, PRAZO, EntradaInvalida, cancelado, Sobrecarga, validar as _validar
from freoa_verifica.registro import normalizar as normalizar_registro
from freoa_verifica import derivados as _derivados
from freoa_verifica import particao as _particao
from freoa_verifica.registro import politica_atual as _politica_atual

_log = logging.getLogger("freoa_verifica.service")
_ESPERA_CONCORRENCIA = 10.0
_ESPERA_CLOSE = 30.0

from freoa_verifica.sanitizacao import DOC_CLOSE, DOC_OPEN, envolver  # noqa: E402,F401

from freoa_verifica.politica_captura import (  # noqa: E402
    LEGIS_CONNECTORS as _LEGIS_CONNECTORS,
    LEGIS_NOVA_CAPTURA as _LEGIS_NOVA_CAPTURA,
    exigir_nova_captura,
)
# Motivos da Câmara que indicam norma fora do alcance da rota, não falha dela (0085): só estes
# autorizam a consulta seguinte a normas_leg.
_CAMARA_FORA_DE_ALCANCE = frozenset({"ativacao_ao_vivo_pendente", "especie_busca_nao_demonstrada"})


def _nao_renovou(novo, anterior: str | None, sinal) -> str | None:
    """Motivo pelo qual a captura canônica devolvida não renova a obra, ou None (0094, achado 5 do colega).

    Renova só a captura cuja data é instante válido posterior à captura que a obra tinha e, havendo pendência, ao
    sinal que a abriu. Data que não é instante nunca conta como posterior."""
    from freoa_verifica.revalidacao import instante

    nova, antes = instante(novo.fetched_at), instante(anterior)
    if nova is None or (antes is not None and nova <= antes):
        return "captura_canonica_nao_renovada"
    if sinal is not None and nova <= sinal:
        from freoa_verifica.revalidacao import SINAL_INDETERMINADO

        return "sinal_da_pendencia_sem_data" if sinal == SINAL_INDETERMINADO else "captura_anterior_ao_sinal_da_pendencia"
    return None


def _so_adiamento(exc: SourceUnavailable) -> bool:
    """0092: a captura parou só por teto ou orçamento da execução, sem falha real em fonte alguma.

    `_capture_work` agrega os motivos como `fonte:motivo` em `reason` e os detalha em `fontes_consultadas`; a
    classificação usa o detalhe estruturado. Causa mista (teto numa fonte, falha real noutra) é falha.
    """
    from freoa_verifica.revalidacao import MOTIVOS_ADIAMENTO

    consultadas = exc.fontes_consultadas
    if consultadas:
        motivos = [(c.get("resultado"), c.get("motivo")) for c in consultadas if isinstance(c, dict)]
        if len(motivos) != len(consultadas) or any(r != "indisponivel" for r, _ in motivos):
            return False
        nomes = [m for _, m in motivos]
    else:
        nomes = [parte.rsplit(":", 1)[-1] for parte in str(exc.reason).split(";") if parte]
    return (any(m in MOTIVOS_ADIAMENTO for m in nomes)
            and all(m in MOTIVOS_ADIAMENTO or m in _CAMARA_FORA_DE_ALCANCE for m in nomes))
# Falha que é da fonte, não do item: o controlador para de consultá-la e a declara indisponível (FIX17/F-23).
_INTERROMPEM_A_FONTE = BLOQUEIAM_A_FONTE | {"fonte_fora"}


_NEGATIVAS_DA_SITUACAO = frozenset({"REVOGADO", "DISPOSITIVO_REVOGADO", situacao.REVOGADO_NA_FONTE})


def _historica(data: str | None) -> bool:
    """D válida e diferente de hoje (America/Sao_Paulo): consulta histórica, passada ou futura."""
    d = _parse_iso(data) if data else None
    return d is not None and d != today_sp()


def _guarda_historica(out: dict[str, Any], data: str | None) -> None:
    """C1: sem fundamento validado (hoje nunca há, IL.2) nenhum estado final para D afirma `verified`,
    `divergent` ou revogação. Mantêm-se `nao_existia`, `ambiguous` e entradas inválidas."""
    if not _historica(data):
        return
    temporal = out.get("temporal") or {}
    if (temporal.get("status") in ("verified", "vigente_na_fonte", "divergent")
            or temporal.get("reason_code") in _NEGATIVAS_DA_SITUACAO):
        out["temporal"] = {**temporal, "status": "unknown", "reason_code": "sem_fundamento_do_periodo"}
    texto = out.get("text") or {}
    if texto.get("status") in ("verified", "divergent") or (
            texto.get("reason_code") in _NEGATIVAS_DA_SITUACAO and (out.get("temporal") or {}).get("status") != "not_found"):
        out["text"] = {**texto, "status": "unknown", "reason_code": "sem_fundamento_do_periodo"}


def _normalizar_aditivos(out: dict[str, Any]) -> dict[str, Any]:
    """C4: `fundamento_temporal` e `correspondencia_textual` presentes em toda resposta de verificação e de obtenção.

    `fundamento_temporal` é sempre nulo (sem resolvedor de versões oficiais, IL.2); `correspondencia_textual` só
    sobrevive com a identidade FINAL `verified`. Chamado no último ponto antes da persistência e da emissão, depois de
    todos os rebaixamentos e decoradores."""
    ident = out.get("identity")
    out["fundamento_temporal"] = None
    out.setdefault("ultima_versao_oficial_anterior", None)
    out.setdefault("cadeia_alteracoes", [])
    out.setdefault("cadeia_completa", False)
    out.setdefault("pendencias_temporais", [])
    if not (isinstance(ident, dict) and ident.get("status") == "verified"):
        out["correspondencia_textual"] = None
    else:
        out.setdefault("correspondencia_textual", None)
    return out


class _InterpretacaoIndisponivel(Exception):
    """Captura sem os dados que reproduzem a interpretação original do corpo (F-22, decisão 0064)."""


def _proveniencia(cap: dict | None, derivado: dict | None = None) -> dict | None:
    """Origem da interpretação legada (0065) ou padrão explícito da fonte (0099), declarada na resposta pública."""
    origem = (cap or {}).get("origem_da_codificacao") or (derivado or {}).get("interpretacao_origem")
    out = {"interpretacao": origem} if origem in (ORIGEM_LEGADO, ORIGEM_LEGADO_CONFERIDO, ORIGEM_PADRAO_FONTE) else {}
    if (cap or {}).get("modalidade_acesso") in {"sessao_assistida", "navegador_automatizado"}:
        out.update(modalidade_acesso=cap["modalidade_acesso"], procedencia=cap.get("procedencia"))
    return out or None


def _hash_modelo(modelo: dict | None) -> str | None:
    """Hash canônico do modelo para a conferência da releitura legada (0065, emenda): título, ementa, texto e, por
    dispositivo, caminho, rótulo, escopo, rubrica, cabeçalhos e redações (texto, riscado). Sem modelo: None."""
    if not isinstance(modelo, dict):
        return None

    def _red(r: dict) -> list:
        return [r.get("text"), bool(r.get("struck"))]

    canon = {
        "title": modelo.get("title"), "ementa": modelo.get("ementa"), "text": modelo.get("text"),
        "provisions": [{
            "path": p.get("path"), "label": p.get("label"), "scope": p.get("scope"), "rubrica": p.get("rubrica"),
            "headings": p.get("headings") or [], "redactions": [_red(r) for r in p.get("redactions") or []],
            "concurrent": [_red(r) for r in p.get("concurrent_redactions") or []],
        } for p in modelo.get("provisions") or []],
    }
    return hashlib.sha256(json.dumps(canon, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


_JANELA_REORDENACAO = 50  # só os 50 primeiros candidatos são reordenados; além deles vale a ordem bm25
_SIGLAS_TRIBUNAL_FILTRO = frozenset({"STJ", "STF", "TCU", "TJDFT", "TJSP", "CVM"})
_JURIS_CONNECTORS = ("stj", "stf", "tcu", "tjsp", "tjdft", "cvm_colegiado")
_JURIS_ID_MAP = {"stj": "stj", "tcu": "tcu", "tjsp": "tjsp", "tjdft": "tjdft",
                 "cvm": "cvm_colegiado", "cvm_colegiado": "cvm_colegiado"}
_DEFAULT_TEXT_LIMIT = 4000
_EMENTA_MAX = 1200
_CLASSES_POR_EXTENSO = (
    ("agravo em recurso especial", "AREsp"), ("recurso especial", "REsp"),
    ("agravo em recurso extraordin[aá]rio", "ARE"), ("recurso extraordin[aá]rio", "RE"),
)


def _tipos_documento(coverage: dict[str, Any]) -> list[str]:
    """Tipos de documento que a fonte entrega, a partir da cobertura declarada do conector."""
    tipos = ["ementa"] if coverage.get("ementa") else []
    it = coverage.get("inteiro_teor")
    if it is True:
        tipos.append("inteiro_teor")
    elif it:
        tipos.append("inteiro_teor_parcial")
    return tipos or ["metadados"]


def _authenticated_output(method):
    """Consultas auxiliares obedecem à mesma autenticação das verificações."""
    @wraps(method)
    def checked(self, *args, **kwargs):
        try:
            result = method(self, *args, **kwargs)
            self._authenticate_output(result)
            return result
        except SourceUnavailable as exc:
            return {"status": "unavailable", "motivo": exc.reason,
                    "reason_code": exc.reason,
                    **({"fontes_consultadas": exc.fontes_consultadas} if exc.fontes_consultadas else {})}
    return checked


def _marcador(rotulo: str) -> str:
    """Rótulo do modelo na forma de leitura do texto legal ("Inciso IV" → "IV –", "§ 2" → "§ 2º", "Alínea a" → "a)")."""
    rotulo = (rotulo or "").strip()
    if m := re.fullmatch(r"Inciso\s+(\S+)", rotulo):
        return f"{m[1]} –"
    if m := re.fullmatch(r"Al[ií]nea\s+(\S+)", rotulo):
        return f"{m[1]})"
    if m := re.fullmatch(r"§\s*(\d+)(-[A-Z])?", rotulo):
        return f"§ {m[1]}{'º' if int(m[1]) < 10 else '.'}{m[2] or ''}"
    if m := re.fullmatch(r"Art\.?\s*(\d+)(-[A-Z])?", rotulo):
        return f"Art. {m[1]}{'º' if int(m[1]) < 10 else ''}{m[2] or ''}{'.' if int(m[1]) >= 10 or m[2] else ''}"
    if m := re.fullmatch(r"Item\s+(\S+)", rotulo):
        return f"{m[1]}."
    return f"{rotulo}." if rotulo and not rotulo.endswith((".", ")", "–")) else rotulo


# ---------------------------------------------------------------------------------------------------------------
# Decisão 0100, seções 2 e 3.1 (Task 2.3): identificador LexML, URN e leitura presumida do caput.
# ---------------------------------------------------------------------------------------------------------------

_ESPECIE_DE_URN = {
    "lei": "Lei", "lei_complementar": "Lei Complementar", "decreto_lei": "Decreto-Lei", "decreto": "Decreto",
    "medida_provisoria": "Medida Provisória", "emenda_constitucional": "Emenda Constitucional",
    "decreto_legislativo": "Decreto Legislativo",
    "constituicao": "Constituição",
}


def _classe_entrada_lexml(entrada: Any) -> str | None:
    """`urn` (URN LexML), `id` (ID LexML) ou `None` (caminho interno ou citação em texto: segue como sempre).

    Caminho interno nunca tem `_` nem sufixo numérico de artigo (`art254-A`, não `art254-1`)."""
    if not isinstance(entrada, str):
        return None
    texto = entrada.strip()
    if texto.lower().startswith("urn:"):
        return "urn"
    if "_" in texto or re.fullmatch(r"art[0-9]+-[0-9]+u?", texto):
        return "id"
    return None


def _motivo_urn_recusada(urn: str) -> str:
    """Versão, visão e forma (`@`, `~`) não são aceitas: ignorá-las serviria a redação corrente no lugar da pedida."""
    return "urn_versao_nao_suportada" if any(c in urn for c in "@~") else "urn_lexml_invalida"


def _mesma_obra(a: WorkKey, b: WorkKey) -> bool:
    return (a.authority, a.kind, a.number, a.year) == (b.authority, b.kind, b.number, b.year)


def _urn_da_obra_confere(urn: str, rw: ResolvedWork) -> bool:
    """Não descarta mês e dia ao reduzir a URN a WorkKey."""
    return urn.strip().partition("!")[0] == _lexml.urn_lexml(rw.work_key, data=rw.work_date)


def _tem_paragrafos(rw: ResolvedWork, artigo: str) -> bool:
    return any(p.path.startswith(artigo + ".par") for p in rw.document.provisions)


def _leitura_presumida(rw: ResolvedWork, path: str | None) -> bool:
    """D4: inciso, alínea ou item direto sob o artigo, sem `caput` no caminho, em artigo que tem parágrafo."""
    if not path:
        return False
    resto = path.rsplit("/", 1)[-1]
    partes = resto.split(".")
    if len(partes) < 2 or not re.match(r"(?:inc[0-9]|ali-|item[0-9])", partes[1]):
        return False
    return _tem_paragrafos(rw, path[: len(path) - len(resto)] + partes[0])


def _ids_lexml(rw: ResolvedWork, path: str) -> tuple[str | None, str | None]:
    """(`id_lexml`, `urn_lexml`) do caminho. Conversão sem ida e volta exata ou sem correspondência dá `None`: não se
    aproxima. A data da URN é a da obra capturada (`rw.work_date`), nunca composta."""
    try:
        id_lexml = _lexml.caminho_para_lexml(path)
        if _lexml.caminho_para_lexml(_lexml.lexml_para_caminho(id_lexml)) != id_lexml:
            return None, None
    except ValueError:
        return None, None
    try:
        urn = _lexml.urn_lexml(rw.work_key, path, rw.work_date)
    except ValueError:
        urn = None
    return id_lexml, urn


def _aditivos_lexml(out: dict[str, Any], rw: ResolvedWork, path: str | None, presumida: bool | None = None,
                    *, com_ids: bool = True) -> dict[str, Any]:
    """Campos aditivos da 0100: `resolucao_presumida` em toda resposta que partiu de um caminho; `id_lexml` e
    `urn_lexml` só quando o dispositivo existe na captura servida (identificam, não provam)."""
    if not path or not isinstance(out, dict):
        return out
    out["resolucao_presumida"] = _leitura_presumida(rw, path) if presumida is None else presumida
    if com_ids and _find_provision(rw.document, path) is not None:
        out["id_lexml"], out["urn_lexml"] = _ids_lexml(rw, path)
    return out


def _caminho_para_texto(path: str) -> str | None:
    """Caminho interno -> citação em texto que o parser lê de volta ao mesmo caminho; `None` se não souber."""
    partes = path.split(".")
    m = re.fullmatch(r"art([1-9][0-9]*)(?:-([A-Z]))?", partes[0])
    if not m:
        return None
    n = int(m.group(1))
    saida = [f"art. {n}{'º' if n < 10 else ''}{'-' + m.group(2) if m.group(2) else ''}"]
    for parte in partes[1:]:
        if parte == "caput":
            saida.append("caput")
        elif parte == "parunico":
            saida.append("parágrafo único")
        elif (mm := re.fullmatch(r"par([1-9][0-9]*)(?:-([A-Z]))?", parte)):
            k = int(mm.group(1))
            saida.append(f"§ {k}{'º' if k < 10 else ''}{'-' + mm.group(2) if mm.group(2) else ''}")
        elif (mm := re.fullmatch(r"inc([1-9][0-9]*)(?:-([A-Z]))?", parte)):
            # O parser de citações só admite romano canônico até 3999 (0102).
            # Recusar antes de expandir evita alocação proporcional ao número da entrada.
            if len(mm.group(1)) > 4 or int(mm.group(1)) > 3999:
                return None
            saida.append(f"inciso {int_to_roman(int(mm.group(1)))}{'-' + mm.group(2) if mm.group(2) else ''}")
        elif (mm := re.fullmatch(r"ali-([a-z])", parte)):
            saida.append(f"alínea {mm.group(1)}")
        elif (mm := re.fullmatch(r"item([1-9][0-9]*)", parte)):
            saida.append(f"item {mm.group(1)}")
        else:
            return None
    return ", ".join(saida)


def _citacao_de_urn(urn: str) -> tuple[str, bool] | None:
    """URN LexML -> (citação em texto equivalente, caput expresso), para as fachadas que partem do parser de citações.

    O texto nomeia o dispositivo pelo caminho canônico (sem `caput` antes de inciso, alínea ou item), que é o que o
    acervo guarda; o segundo item diz se o fragmento trazia o caput expresso (`art5_cpt_inc3`), para a resposta não
    o marcar como presumido. Só devolve algo se o parser ler o texto de volta à mesma obra e ao mesmo caminho; senão
    `None` (nada é aproximado)."""
    parsed = _lexml.parse_urn_lexml(urn)
    if parsed is None:
        return None
    obra, caminho = parsed
    especie = _ESPECIE_DE_URN.get(obra.kind)
    if especie is None:
        return None
    nome = f"{especie} de {obra.year}" if obra.kind == "constituicao" else f"{especie} nº {obra.number}/{obra.year}"
    caput_expresso = False
    if caminho is None:
        texto = nome
    else:
        partes = caminho.split(".")
        caput_expresso = ("cpt" in urn.partition("!")[2].split("_") and len(partes) > 1
                          and re.match(r"(?:inc|ali-|item)", partes[1]) is not None)
        try:
            dispositivo = _caminho_para_texto(caminho)
        except ValueError:
            return None
        if dispositivo is None:
            return None
        texto = f"{dispositivo} da {nome}"
    lido = parse_one(texto)
    if lido is None or lido.work is None or not _mesma_obra(lido.work, obra) or lido.path != caminho:
        return None
    return texto, caput_expresso


def _remissoes_no_texto_emitido(out: dict[str, Any]) -> dict[str, Any]:
    """Invariante de emissão de `obter_dispositivo` (IL.3-a, B8): `remissoes[]` cobre só o texto EMITIDO (o `texto`
    devolvido, truncado ou não) e existe em toda saída. Sem texto devolvido ou fora de `encontrada`, lista vazia; remissão
    cujo trecho não consta do texto emitido sai da lista. `resolvida` é sempre `false` (redução de escopo, D5)."""
    if not isinstance(out, dict):
        return out
    texto = out.get("texto")
    lista = out.get("remissoes")
    if out.get("status") != "encontrada" or not isinstance(texto, str) or not texto or not isinstance(lista, list):
        out["remissoes"] = []
    else:
        # Redução de escopo (IL.3-a r3, D5): nenhuma remissão sai resolvida nesta versão; `alvo` é leitura mecânica não
        # verificada. A resolução positiva fica desativada aqui, no ponto comum de emissão (Python, MCP e REST).
        out["remissoes"] = [{**r, "resolvida": False} for r in lista if isinstance(r, dict)
                            and isinstance(r.get("texto"), str) and r["texto"] and r["texto"] in texto]
    return out


_ANAFORA = re.compile(
    r"\b(?:art(?:igo)?s?\.?|§+|par[áa]grafos?|incisos?|inc\.|al[íi]neas?)[^.;\n]{0,60}?"
    r"\b(?:d|n)[oa]\s+(?:mesm[oa]|referid[oa]|citad[oa]|supracitad[oa]|aludid[oa]|dit[oa]|anterior)\s+"
    r"(?:lei|norma|resolu[çc][ãa]o|decreto|c[óo]digo|diploma|instru[çc][ãa]o|ato|regulamento|estatuto)\b",
    re.IGNORECASE,
)


def _remissoes_anaforicas(texto: str) -> list[dict[str, Any]]:
    """A5 (decisão 0012 mantida): a remissão sem obra explícita é listada, nunca herda obra."""
    return [{"citacao": m.group(0), "span": [m.start(), m.end()],
             "status": "referencia_nao_resolvida", "motivo": "REMISSAO_ANAFORICA"}
            for m in _ANAFORA.finditer(texto)]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _truncate(text: str | None, max_chars: int) -> tuple[str, bool]:
    if not text:
        return "", False
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True


def _highlight(text: str, q: str, max_chars: int = 280) -> str:
    raw = (text or "").replace("\n", " ").strip()
    if not raw:
        return ""
    terms = [t for t in re.split(r"\s+", q.strip()) if len(t) > 2]
    lower = raw.lower()
    pos = 0
    for term in terms:
        i = lower.find(term.lower())
        if i >= 0:
            pos = max(0, i - 40)
            break
    snippet = raw[pos : pos + max_chars]
    for term in terms:
        snippet = re.sub(
            re.escape(term),
            lambda m: f"«{m.group(0)}»",
            snippet,
            count=1,
            flags=re.IGNORECASE,
        )
    return snippet


def _trecho_pertinente(text: str, q: str, max_chars: int) -> tuple[str, bool]:
    """Janela do texto em torno do primeiro termo da consulta (sem acento/caixa); sem termo, o início."""
    import unicodedata
    # Texto dobrado (sem acento, minúsculo) com mapa para o índice do original: NFD e ligaduras inclusive.
    dobrado, mapa = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKD", ch):
            if not unicodedata.combining(c):
                dobrado.append(c.lower())
                mapa.append(i)
    fold = "".join(dobrado)
    termos = ["".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()
              for t in re.findall(r"\w{4,}", unicodedata.normalize("NFC", q or ""))]
    achados = [mapa[i] for t in termos if t and (i := fold.find(t)) >= 0]
    inicio = max(0, min(achados) - 80) if achados else 0
    trecho = text[inicio:inicio + max_chars]
    return trecho, inicio > 0 or inicio + max_chars < len(text)


def _citation_to_dict(c: Citation | None) -> dict[str, Any] | None:
    if c is None:
        return None
    return {
        "kind": c.kind,
        "raw": c.raw,
        "span": list(c.span),
        "path": c.path,
        "confidence": c.confidence,
        "flags": list(c.flags),
        "work": asdict(c.work) if c.work else None,
        "decision": asdict(c.decision) if c.decision else None,
    }


def _encode_cursor(offset: int) -> str:
    return str(int(offset))


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(0, int(cursor))
    except ValueError:
        return 0


_KIND_ESPECIE = {"decisao_monocratica": "monocratica", "monocratica": "monocratica",
                 "repercussao_geral": "repercussao_geral"}
# Perfis cujo `text` é o documento integral declarado pela fonte (decisão 0038); comprimento não decide.
_PERFIS_INTEIRO_TEOR = frozenset({"stf_pdf", "tjsp_pdf", "cvm_colegiado", "tjdft_inteiro_teor"})


def _aceita_listagem(fn) -> bool:
    """O `resolve` do conector devolve a listagem da chamada (parâmetro `listagem`)? Estado por chamada, não do
    conector compartilhado entre requisições."""
    import inspect
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == "listagem" or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _classe_norm(value: str | None) -> str:
    """Sem acento, caixa nem espaços: "SumulaVinculante" casa "Súmula Vinculante"; no/nos/na/nas uniformizados."""
    from freoa_verifica.citation import classe_chave
    return classe_chave(value)


_DISPOSITIVO_SO = re.compile(
    r"art(?:igo)?\.?\s*\d[\d.]*\s*(?:[º°o]|-[A-Z])?"
    r"(?:\s*,?\s*(?:§\s*\d+\s*[º°o]?|par[aá]grafo\s+[úu]nico|inc(?:iso|\.)?\s*[IVXLCDM]+|[IVXLCDM]+"
    r"|al[ií]nea\s+[a-z]|al\.\s*[a-z]|[a-z]\)))*\s*\.?",
    re.I)


def _dispositivo_posposto(citacao: str) -> str:
    """Consulta isolada "<norma> art. N" (sem vírgula, nada além do dispositivo) recebe a vírgula que a
    extração exige em prosa (decisões 0016/0018). Só na citação avulsa; texto corrido segue a regra geral."""
    m = re.match(r"^\s*(.+?\d{4})\s+(art(?:igo)?\.?\s*\d.*?)\s*$", citacao, re.I)
    if not m or not _DISPOSITIVO_SO.fullmatch(m.group(2)):
        return citacao
    norma = parse_one(m.group(1))
    if norma is None or norma.work is None or norma.path or len(norma.raw.strip()) < len(m.group(1).strip()) - 1:
        return citacao
    return f"{m.group(1)}, {m.group(2)}"


def _classe_compativel(row, key) -> bool:
    if row["court"] == "TCU" and row["class"] is None:
        return True
    if row["class"]:
        return _classe_norm(row["class"]) == _classe_norm(key.class_)
    return row["official_id"] == key.number  # sem classe gravada, só o identificador exato


def _species_from_meta(court: str, class_name: str | None, organ: str | None, kind: str | None = None) -> str:
    # Espécie declarada pela fonte prevalece sobre a inferência por classe/órgão (decisão 0038).
    if kind in _KIND_ESPECIE:
        return _KIND_ESPECIE[kind]
    cls = (class_name or "").lower()
    if "súmula vinculante" in cls or "sumula vinculante" in cls or cls == "sv":
        return "sumula_vinculante"
    if cls in {"adi", "adc", "adpf", "ado"}:
        return "controle_concentrado"
    if "repetitivo" in cls or "rr" == cls:
        return "repetitivo"
    if "irdr" in cls or "iac" in cls:
        return "irdr_iac"
    if "súmula" in cls or "sumula" in cls:
        return "sumula"
    if court.upper() in {"CVM", "TCU", "BCB", "CMN"}:
        return "administrativa"
    if organ and any(x in organ.lower() for x in ("pleno", "seção", "secao", "corte especial")):
        return "orgao_cupula"
    return "acordao"


_ESPECIES_PRECEDENTE = frozenset({"sumula", "sumula_vinculante", "repetitivo", "irdr_iac", "repercussao_geral"})
_NAO_VIGENTE = frozenset({"cancelada", "superada", "revisada"})


def _situacao_precedente(attrs_json: str | None, species: str | None) -> dict[str, Any]:
    """Situação estruturada (decisão 0036): ausente = desconhecida, nunca vigente; rótulo A/B segue sendo espécie."""
    if species not in _ESPECIES_PRECEDENTE:
        return {}
    try:
        attrs = json.loads(attrs_json) if attrs_json else {}
    except ValueError:
        attrs = {}
    sit = attrs.get("situacao_precedente") or {"valor": "desconhecida", "texto_oficial": None}
    alertas = []
    if sit.get("valor") in _NAO_VIGENTE:
        alertas.append("PRECEDENTE_NAO_VIGENTE_NA_FONTE")
    if attrs.get("divergencia_na_fonte"):
        alertas.append("LINHAS_DIVERGENTES_NA_FONTE")
    return {"situacao_precedente": sit, **({"alertas": alertas} if alertas else {})}


def _especie_gravada(attrs_json: str | None) -> str | None:
    try:
        return ((json.loads(attrs_json) if attrs_json else {}).get("attributes") or {}).get("species")
    except ValueError:
        return None


def _authority_min_ok(label: str, minimo: str | None) -> bool:
    if not minimo:
        return True
    order = "ABCDE"
    m = minimo.strip().upper()[:1]
    lab = label.strip().upper()[:1]
    if m not in order or lab not in order:
        return True
    return order.index(lab) <= order.index(m)


def _com_prazo(prazo: float, fn, *args, **kwargs):
    """Executa a busca inicial do conector sob o orçamento: PRAZO propagado e espera limitada.
    shortcut: conector bloqueante não é interrompido, só abandonado (thread daemon); sem cancelamento real."""
    import contextvars
    import threading

    restam = prazo - time.monotonic()
    if restam <= 0:
        raise Unavailable("orcamento")
    ctx, box, cancel = contextvars.copy_context(), {}, threading.Event()

    def corpo():
        PRAZO.set(prazo)
        CANCELADO.set(cancel)
        try:
            box["v"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc
    t = threading.Thread(target=ctx.run, args=(corpo,), daemon=True)
    t.start()
    t.join(restam)
    if t.is_alive():
        cancel.set()  # a thread abandonada não confirma gravação (verify.populate_from_parsed / indexar_obra)
        raise Unavailable("orcamento")
    if "e" in box:
        raise box["e"]
    return box["v"]


def _falhas_de_fonte(fontes_status: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Fontes consultadas que falharam (regra 2): nunca viram `ok` com zero itens."""
    return {c: v.get("motivo") or "indisponivel" for c, v in fontes_status.items()
            if v.get("status") == "unavailable" and v.get("motivo") != "offline"}


def _status_com_falhas(status: str, falhas: dict[str, str], n_itens: int) -> dict[str, Any]:
    if not falhas:
        return {"status": status}
    if n_itens:
        return {"status": "parcial", "fontes_indisponiveis": falhas}
    motivo = next(iter(falhas.values()))
    return {"status": "indisponivel", "motivo": motivo, "reason_code": motivo, "fontes_indisponiveis": falhas}


_SEM_REDACAO_NORMATIVA = "dispositivo_sem_redacao_normativa"


class Verifica:
    """Fachada de serviço: store + conectores + verificação."""

    def __init__(
        self,
        home: str | Path | None = None,
        *,
        registro: str | None = None,
        max_concorrencia: int | None = None,
        exigir_acervo: bool = False,
    ) -> None:
        self.home = Path(home).expanduser().resolve() if home else data_home()
        self.registro = normalizar_registro(registro)
        self.exigir_acervo = exigir_acervo  # servidores: aviso acervo_incompleto nas respostas
        self._acervo_cache: tuple[bool, dict | None] | None = None
        self._read_only = os.environ.get("FV_READ_ONLY", "").strip().lower() in {"1", "true", "yes"}
        if not self._read_only:
            self.home.mkdir(parents=True, exist_ok=True)
        self._db_path = self.home / "verifica.sqlite3"
        if not self._read_only:
            from freoa_verifica.registro import recuperar_purga

            recuperar_purga(self.home)  # purga interrompida entre os dois renames
            boot = connect(self._db_path, operacional=True)
            boot.close()
        self._uso = None  # marca de uso do home entre processos (trava.py, A1)
        if self.home.is_dir():
            from freoa_verifica import trava

            try:
                self._uso = trava.registrar(self.home)
            except OSError:  # home somente leitura: sem marca, nada a proteger por este lado
                if not self._read_only:
                    raise
        self._local = threading.local()
        self._conn_lock = threading.Lock()
        # (conexão, thread dona): cada conexão é fechada na própria thread quando possível.
        self._all_conns: list[tuple[sqlite3.Connection, threading.Thread]] = []
        self._cv = threading.Condition()
        self._ops = 0
        self._excl_owner: int | None = None
        # F02: o limite protege servidores expostos (REST/MCP passam max_concorrencia);
        # uso em processo pela biblioteca ou pela CLI só é limitado se FV_MAX_CONCORRENCIA for definido.
        env_n = os.environ.get("FV_MAX_CONCORRENCIA")
        n = max_concorrencia if max_concorrencia is not None else (int(env_n) if env_n else None)
        self._caro = threading.BoundedSemaphore(max(1, n)) if n is not None else None
        self._resolver = MemoryResolver()
        self._connectors: dict[str, Any] = {}
        self._last_health: dict[str, dict[str, Any]] = {}

    # -- operações ativas / acesso exclusivo (F06) -------------------------

    @contextmanager
    def _operacao(self, caro: bool = False):
        """Conta a operação ativa (só a mais externa de cada thread) e limita as caras."""
        me = threading.get_ident()
        if getattr(self._local, "prof", 0) or self._excl_owner == me:
            self._local.prof = getattr(self._local, "prof", 0) + 1
            try:
                yield
            finally:
                self._local.prof -= 1
            return
        caro = caro and self._caro is not None
        if caro and not self._caro.acquire(timeout=_ESPERA_CONCORRENCIA):
            raise Sobrecarga("operações simultâneas em excesso; tente novamente")
        try:
            with self._cv:
                self._cv.wait_for(lambda: self._excl_owner is None)
                self._ops += 1
            self._local.prof = 1
            # Memo de conferência de política/desafio das respostas Câmara, só desta operação síncrona externa
            # (aninhadas compartilham); descartado ao fim, nenhuma aprovação atravessa operações.
            self._local.validadas_camara = set()
            try:
                yield
            finally:
                self._local.validadas_camara = None
                self._local.prof = 0
                with self._cv:
                    self._ops -= 1
                    self._cv.notify_all()
        finally:
            if caro:
                self._caro.release()

    @contextmanager
    def exclusivo(self, timeout: float = 60.0):
        """Bloqueia novas operações e espera as ativas terminarem (troca de banco)."""
        me = threading.get_ident()
        with self._cv:
            if self._excl_owner == me:
                yield
                return
            ok = self._cv.wait_for(lambda: self._ops == 0 and self._excl_owner is None, timeout)
            if not ok:
                raise TimeoutError("operacoes_ativas: há operações em andamento")
            self._excl_owner = me
        try:
            yield
        finally:
            with self._cv:
                self._excl_owner = None
                self._cv.notify_all()

    @contextmanager
    def exclusivo_home(self, timeout: float = 60.0):
        """`exclusivo()` + nenhum OUTRO processo usando o home (HomeEmUso); para quem troca o arquivo do banco."""
        from freoa_verifica import trava

        with self.exclusivo(timeout):
            with trava.exclusivo_entre_processos(self.home):
                yield

    def _open_conn(self) -> sqlite3.Connection:
        if not self._read_only and not self._db_path.exists():
            from freoa_verifica.registro import recuperar_purga

            recuperar_purga(self.home)  # nunca abrir banco vazio por cima de uma troca pela metade
        target = self._db_path.as_uri() + "?mode=ro" if self._read_only else str(self._db_path)
        # check_same_thread=False só para permitir o fechamento coordenado (lock + exclusivo).
        conn = sqlite3.connect(target, timeout=30.0, uri=self._read_only, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        if self._read_only:
            repo.marcas_em_memoria(conn)  # 0106: home anterior à 022 em somente leitura
            conn.execute("PRAGMA query_only=ON")
        else:
            conn.execute("PRAGMA journal_mode=WAL")
        with self._conn_lock:
            self._all_conns.append((conn, threading.current_thread()))
        return conn

    def _get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._open_conn()
            self._local.conn = conn
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        return self._get_conn()

    @conn.setter
    def conn(self, value: sqlite3.Connection | None) -> None:
        self._close_all_conns()
        if value is not None:
            file = value.execute("PRAGMA database_list").fetchone()[2]
            if file and Path(file).resolve() == self._db_path.resolve() and not self._read_only:
                # conexão do mesmo banco: troca por uma aberta pelo serviço (fechável por outra thread)
                value.close()
                value = self._open_conn()
                self._local.conn = value
                return
            self._local.conn = value
            with self._conn_lock:
                self._all_conns.append((value, threading.current_thread()))

    def _close_all_conns(self, strict: bool = False) -> None:
        """Fecha todas as conexões; falhas são registradas e a conexão fica na lista."""
        falhas: list[str] = []
        with self._conn_lock:
            restantes = []
            for c, dono in self._all_conns:
                try:
                    c.close()
                except Exception as exc:  # noqa: BLE001
                    _log.error("falha ao fechar conexão SQLite (dono=%s): %s", dono.name, exc)
                    falhas.append(f"{dono.name}: {exc}")
                    restantes.append((c, dono))
            self._all_conns[:] = restantes
        self._local = threading.local()
        if falhas and strict:
            raise RuntimeError("conexoes_nao_fechadas: " + "; ".join(falhas)[:200])

    def close(self) -> None:
        """Fecha as conexões; com operação ativa após o prazo, NÃO fecha (F06) e levanta TimeoutError."""
        try:
            with self.exclusivo(timeout=_ESPERA_CLOSE):
                self._close_all_conns()
                if self._uso is not None:
                    from freoa_verifica import trava

                    trava.liberar(self._uso)
                    self._uso = None
        except TimeoutError:
            _log.error("close(): operações ainda ativas após %ss; conexões mantidas abertas", _ESPERA_CLOSE)
            raise

    def __enter__(self) -> Verifica:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _clear_caches(self) -> None:
        self._acervo_cache = None
        self._resolver = MemoryResolver()
        self._connectors.clear()
        self._last_health.clear()
        self._last_juris_capture = None

    # ------------------------------------------------------------------
    # Conectores / registro
    # ------------------------------------------------------------------

    def _get(self, connector_id: str):
        if connector_id == "normas_leg" and not self._rota_admitida(connector_id):
            raise Unavailable("fora_do_escopo_do_home")
        if connector_id not in self._connectors:
            self._connectors[connector_id] = get_connector(connector_id)
            if connector_id == "stj":
                self._connectors[connector_id].db_path = self.home / "stj_fts.sqlite"
                self._connectors[connector_id].resource_dir = self.home / "stj-resources"
                self._connectors[connector_id].home = self.home
            if connector_id in {"camara_legin", "normas_leg", "planalto"}:
                self._connectors[connector_id].home = self.home
        return self._connectors[connector_id]

    def registrar(self, rw: ResolvedWork) -> None:
        """Registra obra já resolvida no resolver em memória (testes/fixtures)."""
        self._resolver.add(rw)

    def indexar_obra(
        self,
        *,
        source_id: str,
        work_key: WorkKey,
        document: ParsedDocument,
        body: bytes,
        url: str | None = None,
        fetched_at: str | None = None,
        work_date: str | None = None,
        label: str | None = None,
        fts_alvo: str = "fts_redaction",
        content_type: str | None = None,
        descoberta_camara=None,
        resposta: Response | None = None,
    ) -> ResolvedWork:
        if cancelado():
            raise Unavailable("orcamento")
        if resposta is not None and not isinstance(resposta, Response):
            resposta = None  # dublê sem recibo: segue o caminho dos argumentos (leitura estrita, sem marcador)
        if resposta is not None:
            repo.conferir_resposta_indexacao(resposta, body, source_id, url=url,
                                            fetched_at=fetched_at, content_type=content_type)
            url, fetched_at = resposta.final_url, resposta.fetched_at
            content_type = content_type_do_response(resposta)
        if url is None:
            raise ValueError("url ausente")
        if source_id == "camara_legin":
            if descoberta_camara is None:
                # Redução de escopo (0082, D1, r3): sem o conector da unidade não há recibo
                # real da obtenção; nada é reconstruído nem fabricado a partir dos argumentos.
                raise Unavailable("camara_indexacao_sem_descoberta")
            descoberta_camara.validar_conjunto()
            captured = descoberta_camara.paginas.get(url)
            if captured is None or captured.sha256 != hashlib.sha256(body).hexdigest():
                raise Unavailable("hash_captura_divergente")
            if fetched_at is not None and fetched_at != captured.fetched_at:
                raise Unavailable("instante_captura_divergente")
            fetched_at = captured.fetched_at
            content_type = content_type or content_type_do_response(captured)
            descoberta_camara.registrar_conjunto(document)
        declared = validate_identity(work_key, document, work_date)
        if not work_key.year and declared and declared.year:
            work_key = declared
            work_date = work_date or declared_identity(document)[1]
        if source_id == "camara_legin":
            # A primeira linha deve ser o recibo capturado, antes do recibo
            # genérico de populate_from_parsed (que usa octet-stream).
            self.conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES (?,?,?,?)",
                              (source_id, descoberta_camara.authority, source_id,
                               json.dumps(sorted(descoberta_camara.hosts))))
            for page in descoberta_camara.paginas.values():
                repo.save_capture(self.conn, page, source_id, home=self.home)  # contrato: IdentityConflict (test_il3c_r2)
        demovida = False
        if fts_alvo == "fts_redaction" and source_id in repo.FONTES_COMPILADAS:
            existente = self.conn.execute(
                "SELECT id FROM work WHERE authority=? AND kind=? AND number=? AND year=?",
                (work_key.authority, work_key.kind, work_key.number, work_key.year)).fetchone()
            if existente:  # 0034: perda de dispositivos => captura não canônica (staging + candidato)
                vigente = repo.avaliar_monotonia(self.conn, existente["id"])[0]
                if not vigente <= {(p.scope or "", p.path) for p in document.provisions}:
                    fts_alvo, demovida = "fts_staging", True
        rw = populate_from_parsed(
            self.conn,
            source_id=source_id,
            work_key=work_key,
            document=document,
            body=body,
            url=url,
            fetched_at=fetched_at,
            work_date=work_date,
            label=label,
            home=self.home,
            fts_alvo=fts_alvo,
            content_type=content_type,
            resposta=resposta,
        )
        if cancelado():
            raise Unavailable("orcamento")
        if rw.capture_id:
            repo.persist_parsed_document(
                self.conn,
                capture_id=rw.capture_id,
                document=document,
                work_id=rw.work_id,
                work_date=work_date,
                amending_act_texts=rw.amending_act_texts,
                candidato_ao_vivo=(True if fts_alvo == "fts_staging" else None),
            )
        situacao.registrar_do_corpo(self.conn, rw, source_id, body, content_type)  # C2
        if demovida:  # o modelo canônico anterior permanece
            canonica = self._rebuild_from_db(work_key, _exact=True)
            rw = canonica if isinstance(canonica, ResolvedWork) else rw
        self._resolver.add(rw)
        if source_id == "planalto":
            corte = self._acervo_ate_planalto()
            for w in self._resolver.works.values():
                if w.source_id == "planalto" or (w.source_id is None and (w.work_key.authority == "federal" or w.document.profile == "planalto")):
                    w.acervo_ate = corte
            rw.acervo_ate = corte
        if work_key.year <= 0:
            with self.conn:
                self.conn.execute("INSERT OR IGNORE INTO work_year_issue(work_id,reason,capture_id) VALUES (?,?,?)",
                                  (rw.work_id, "ANO_NAO_DECLARADO", rw.capture_id))
        return rw

    # ------------------------------------------------------------------
    # Resolver sob demanda
    # ------------------------------------------------------------------

    def _rebuild_from_db(self, work: WorkKey, *, _exact=False, _capture_id=None) -> ResolvedWork | list[ResolvedWork] | None:
        if not self._read_only and self.conn.execute("SELECT 1 FROM work WHERE authority=? AND kind=? AND number=? AND year=0",
                             (work.authority, work.kind, work.number)).fetchone():
            self.reparar_anos()
        rows = self.conn.execute(
            "SELECT * FROM work WHERE authority=? AND kind=? AND number=? AND (year=? OR (?=0 AND ?=0))",
            (work.authority, work.kind, work.number, work.year, work.year, int(_exact)),
        ).fetchall()
        if len(rows) > 1:
            return [self._rebuild_from_db(WorkKey(r["authority"], r["kind"], r["number"], r["year"]), _exact=True)
                    for r in rows]
        row = rows[0] if rows else None
        if row is None:
            return None
        work_id = row["id"]
        caps = repo.captures_for_work(self.conn, work_id)
        _, perdas, conhecidos = repo.avaliar_monotonia(self.conn, work_id)  # 0034
        rebaixadas = {d["capture_id"] for d in perdas}
        # captura canônica mais recente: nem candidata ao vivo nem rebaixada por perda estrutural
        if _capture_id is not None:
            caps = [c for c in caps if c["id"] == _capture_id]
        else:
            caps = [c for c in caps if c.get("profile") != "camara_original"]
        cap = next((c for c in caps if not c.get("candidato_ao_vivo") and c["id"] not in rebaixadas),
                   caps[0] if caps else None)
        saved = repo.get_parsed_document(self.conn, cap["id"]) if cap else None
        incomplete = False
        try:
            if not saved or not saved["model_json"] or not saved["events_json"]:
                raise ValueError("modelo ausente")
            model = json.loads(saved["model_json"])
            if isinstance(model, dict) and model.get("profile") in {"planalto", "cvm_docx"}:
                # XXXX / 3.5az: o título legado pode ser uma remissão, não a epígrafe.
                # Confira antes de desserializar: versão ausente também exige releitura.
                profile = model["profile"]
                version = model.get("parser_version")
                pattern = r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})"
                if profile == "cvm_docx":
                    pattern += r"-cvm-editorial([0-9]{1,9})"
                match = re.fullmatch(pattern, version) if isinstance(version, str) else None
                parts = tuple(map(int, match.groups())) if match else ()
                compatible = (parts >= (1, 2, 10) if profile == "planalto" else
                              len(parts) == 4 and parts[:3] >= (1, 2, 12) and parts[3] >= 5)
                if not compatible:
                    reason = f"{profile}_modelo_requer_reprocessamento"
                    raise SourceUnavailable(reason, [
                        {"fonte": "planalto" if profile == "planalto" else "cvm_normas",
                         "resultado": "indisponivel", "motivo": reason, "categoria": None}])
            doc = document_from_dict(model)
            events = json.loads(saved["events_json"])
            if not isinstance(events, dict) or set(events) != {p.path for p in doc.provisions}:
                raise ValueError("eventos ausentes")
            amending_texts = json.loads(saved["amending_texts_json"])
            if not isinstance(amending_texts, dict):
                raise ValueError("contexto ausente")
        except (ValueError, TypeError, KeyError):
            incomplete = True
            doc = ParsedDocument(
                profile="store", parser_version="incomplete", title=row["label"] or "",
                ementa=None, text="", issues=[Issue(
                    "DADOS_PERSISTIDOS_INCOMPLETOS", None, "modelo completo ausente", "document",
                )],
            )
            amending_texts = {}
        declared = validate_identity(work, doc, saved["work_date"] if saved else None)
        if declared is None and doc.profile in {"planalto","cvm_docx","cvm_pdf","cvm_html","bcb_json","senado_norma"}:
            raise SourceUnavailable("IDENTIDADE_NAO_DECLARADA")
        wk = WorkKey(row["authority"], row["kind"], row["number"], int(row["year"]))
        source_id = cap.get("source_id") if cap else None
        acervo_ate = None
        if source_id == "planalto" or (source_id is None and (row["authority"] == "federal" or doc.profile == "planalto")):
            acervo_ate = self._acervo_ate_planalto()
        rw = ResolvedWork(
            work_id=work_id,
            work_key=wk,
            document=doc,
            work_date=saved["work_date"] if saved else None,
            capture_id=cap["id"] if cap else None,
            sha256=cap["sha256"] if cap else None,
            url=cap["url"] if cap else None,
            fetched_at=cap["fetched_at"] if cap else None,
            quarantined=doc.quarantined,
            amending_act_texts=amending_texts,
            persisted_incomplete=incomplete,
            caminhos_conhecidos=frozenset(conhecidos),
            proveniencia=_proveniencia(cap, saved),
            source_id=source_id,
            acervo_ate=acervo_ate,
            acervo_home=str(self.home),
            fontes_consultadas=([{"fonte": "camara_legin", "resultado": "acervo", "motivo": None, "categoria": None}]
                               if source_id == "camara_legin" else []),
            procedencia_tipo=(cap.get("procedencia") if cap else None) or "nao_identificado",
            atribuicao=(self._atribuicao_camara(doc.text, cap["sha256"], cap["url"], cap["fetched_at"])
                        if source_id == "camara_legin" and cap else None),
        )
        if source_id == "camara_legin":
            self._revalidar_camara(rw)
        return rw

    def _camara_ativada(self) -> bool:
        from freoa_verifica.connectors.camara_ativacao import ativacao
        from freoa_verifica.connectors.camara_estado import Estado, EstadoIndisponivel
        try:
            return ativacao(Estado(self.home)) is not None
        except EstadoIndisponivel:
            return False  # sem leitura da documentação não se afirma ativação

    def _atribuicao_camara(self, texto: str | None = None, sha256: str | None = None, url: str | None = None,
                           fetched_at: str | None = None) -> dict:
        """Atribuição do §7 da 0080 POR CAPTURA (`sha256`, `url` e `fetched_at` da captura entregue, a tripla do banco),
        com o home deste serviço; autoria só se o próprio documento a declara."""
        from freoa_verifica.connectors.camara_atribuicao import atribuicao, autoria_declarada
        return atribuicao(self.home, autoria_declarada(texto), sha256=sha256, url=url, fetched_at=fetched_at)

    def _atribuicoes_das_capturas(self, capture_ids, texto: str | None = None) -> list[dict]:
        """Atribuição de CADA captura de origem Câmara que sustenta o item entregue, sem repetir atribuições idênticas;
        as de outras fontes não geram atribuição. Várias origens distintas ficam separadas, nunca fundidas."""
        saida: list[dict] = []
        for capture_id in capture_ids:
            cap = repo.get_capture(self.conn, capture_id)
            if cap and cap.get("source_id") == "camara_legin":
                atribuicao = self._atribuicao_camara(texto, cap["sha256"], cap["url"], cap["fetched_at"])
                if atribuicao not in saida:
                    saida.append(atribuicao)
            if cap and cap.get("source_id") == "normas_leg":
                from freoa_verifica.connectors.normas_leg import ATRIBUICAO
                atribuicao = {"texto": ATRIBUICAO}
                if atribuicao not in saida:
                    saida.append(atribuicao)
        return saida

    def _revalidar_camara(self, rw):
        """Releitura não amplia a política: corpo, página de origem e href recuperáveis."""
        from freoa_verifica.parsers.camara_legin import PARSER_VERSION
        if rw.document.parser_version != PARSER_VERSION:
            raise SourceUnavailable("camara_modelo_requer_reprocessamento", [
                {"fonte": "camara_legin", "resultado": "indisponivel",
                 "motivo": "camara_modelo_requer_reprocessamento", "categoria": None}])
        from freoa_verifica.connectors.camara_policy import validar_url
        from freoa_verifica.connectors.camara_descoberta import reconstruir
        # Fora de operação pública (chamada interna direta), o memo vale só para esta releitura.
        validadas = getattr(self._local, "validadas_camara", None)
        validadas = set() if validadas is None else validadas
        try:
            self._authenticate_capture(rw.capture_id)
            response = self._resposta_camara(rw.url, rw.sha256, capture_id=rw.capture_id, validadas=validadas)
            con = reconstruir(rw.document, response,
                              lambda url, sha256: self._resposta_camara(url, sha256, validadas=validadas))
            con.validar_conjunto(validadas=validadas)
            inv = next(json.loads(b.text) for b in rw.document.editorial_blocks if b.kind == "camara_inventario")
            if "conjunto_descoberta" not in inv:
                # O formato antigo não delimitava a unidade gravada. Exige
                # cobertura das capturas Câmara no home, sem omitir órfãs nem
                # inventar arestas para recuperar uma proveniência ausente.
                from freoa_verifica.connectors.camara_descoberta import validar_acervo
                validar_acervo(self.conn, self.home)
            route, origin = validar_url(rw.url), validar_url(inv["pagina"]["url"])
            if origin["recurso"] != "norma" or any(origin[k] != route[k] for k in ("id", "familia", "numero", "ano")):
                raise ValueError("pagina_de_outra_obra")
            matches = [r for r in inv["recursos"] if r["url"] == rw.url and r["admitido"]]
            if len(matches) != 1 or route["recurso"] not in {"atualizado", "original"}:
                raise ValueError("vinculo_invalido")
            if con.links[rw.url] != (con.paginas[inv["pagina"]["url"]], matches[0]["href"], matches[0]["rotulo"]):
                raise ValueError("vinculo_invalido")
        except (Unavailable, ValueError, TypeError, KeyError, StopIteration, OSError) as exc:
            raise SourceUnavailable("camara_releitura_sem_vinculo_validado") from exc

    def _resposta_camara(self, url, sha256, *, capture_id=None, validadas=None):
        from freoa_verifica.connectors.camara_descoberta import resposta_capturada
        from freoa_verifica.connectors.camara_legin import CamaraLeginConnector, _exigir_instante
        caps = self.conn.execute("SELECT * FROM capture WHERE url=? AND sha256=? AND source_id='camara_legin' "
                                 "AND (? IS NULL OR id=?) ORDER BY rowid", (url, sha256, capture_id, capture_id)).fetchall()
        if not caps:
            raise Unavailable("descoberta_sem_raiz")
        # Conferência 2: obtenções distintas dos mesmos bytes não se encobrem. Toda
        # linha da URL/hash é autenticada e conferida (status, MIME, instante).
        conferidor, respostas = CamaraLeginConnector(), []
        for cap in caps:
            self._authenticate_capture(cap["id"])
            page = resposta_capturada(cap, self.home)
            conferidor._validar_response(page, page.url, validadas=validadas)
            _exigir_instante(page)
            respostas.append(page)
        return respostas[0]

    def _selecionar_camara(self, work, versao="vigente", fonte=None):
        """Seleção por fonte/versão de capturas coexistentes; nunca pelo último cache em memória."""
        rows = self.conn.execute("SELECT id, year FROM work WHERE authority=? AND kind=? AND number=? AND (year=? OR ?=0)",
                                 (work.authority, work.kind, work.number, work.year, work.year)).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            if fonte is None and versao == "vigente" and not any(
                any(c.get("source_id") == "camara_legin" for c in repo.captures_for_work(self.conn, r["id"])) for r in rows
            ):
                return None  # conservar a resolução legada quando não há captura Câmara
            raise SourceAmbiguous([{"work_id": r["id"], "kind": work.kind, "number": work.number, "year": r["year"]}
                                   for r in rows])
        caps = repo.captures_for_work(self.conn, rows[0]["id"])
        if not any(c.get("source_id") == "camara_legin" for c in caps) and fonte is None and versao == "vigente":
            return None
        selected = {}
        for c in caps:
            if fonte and c["source_id"] != fonte:
                continue
            if c["source_id"] == "camara_legin":
                profile = "camara_original" if versao == "publicacao_original" else "camara_atualizado"
                if c.get("profile") != profile:
                    continue
            elif versao != "vigente":
                continue
            selected.setdefault(c["source_id"], c)
        if not selected:
            raise SourceUnavailable("versao_nao_capturada")
        exact_work = WorkKey(work.authority, work.kind, work.number, int(rows[0]["year"]))
        result = [self._rebuild_from_db(exact_work, _exact=True, _capture_id=c["id"]) for c in selected.values()]
        return result[0] if len(result) == 1 else result

    def _acervo_ate_planalto(self) -> str | None:
        # C7: calculado na emissão, sem cache; vale também para alteração do acervo por outro processo.
        row = self.conn.execute(
            "SELECT MAX(fetched_at) FROM capture WHERE source_id='planalto' AND fetched_at IS NOT NULL"
        ).fetchone()
        return str(row[0])[:10] if (row and row[0]) else None

    def _evidencia_dispositivo(self, rw: ResolvedWork) -> dict[str, Any]:
        is_planalto = (rw.source_id == "planalto" or (rw.source_id is None and (rw.work_key.authority == "federal" or rw.document.profile == "planalto")))
        acervo_ate = self._acervo_ate_planalto() if is_planalto else None
        return campos_evidencia_obra(rw, acervo_ate)

    def reparar_anos(self) -> dict:
        """Repara projeção de identidade a partir de modelos de capturas autenticadas.

        Recibos, bytes, extrações e ocorrências permanecem intactos. Uma pendência
        explícita acompanha cada obra sem ano demonstrável; repetir é seguro.
        """
        repaired, pending = [], []
        rows = self.conn.execute("SELECT * FROM work WHERE year<=0").fetchall()
        for row in rows:
            evidence, reason = [], "ANO_NAO_DECLARADO"
            for cap in repo.captures_for_work(self.conn, row["id"]):
                saved = repo.get_parsed_document(self.conn, cap["id"])
                if not saved or not saved["model_json"]:
                    continue
                try:
                    self._authenticate_capture(cap["id"])
                    doc = document_from_dict(json.loads(saved["model_json"]))
                    key = WorkKey(row["authority"], row["kind"], row["number"], 0)
                    declared = validate_identity(key, doc)
                    if declared and declared.year > 0:
                        evidence.append((declared.year, cap["id"]))
                except (SourceUnavailable, IdentityMismatch, ValueError) as exc:
                    reason = getattr(exc, "reason", str(exc))
            years = {year for year, _ in evidence}
            if len(years) > 1:
                reason = "ANO_DECLARADO_CONFLITANTE"
            elif len(years) == 1:
                year, capture = evidence[0]
                try:
                    with self.conn:
                        self.conn.execute("UPDATE work SET year=? WHERE id=?", (year, row["id"]))
                        self.conn.execute("DELETE FROM work_year_issue WHERE work_id=?", (row["id"],))
                    repaired.append({"work_id": row["id"], "year": year, "capture_id": capture})
                    continue
                except sqlite3.IntegrityError:
                    reason = "IDENTIDADE_ANO_DUPLICADA"
            with self.conn:
                self.conn.execute("INSERT INTO work_year_issue(work_id,reason,capture_id) VALUES (?,?,?) "
                                  "ON CONFLICT(work_id) DO UPDATE SET reason=excluded.reason,capture_id=excluded.capture_id",
                                  (row["id"], reason, evidence[0][1] if evidence else None))
            pending.append({"work_id": row["id"], "reason": reason})
        self._resolver = MemoryResolver()
        return {"reparados": repaired, "pendentes": pending}

    def ressincronizar_situacao(self, **kw) -> dict:  # C2
        """Relê a situação dos atos CVM/BCB/CMN do acervo (antes de gerar snapshot)."""
        return situacao.ressincronizar(self, **kw)

    def reprocessar_capturas(self) -> dict:
        """Recalcula modelos derivados dos mesmos bytes, preservando recibos de captura."""
        self.reparar_anos()
        rows = self.conn.execute("SELECT c.*, p.work_id, p.work_date, p.amending_texts_json, p.interpretacao_codificacao, p.interpretacao_origem, p.model_json FROM capture c JOIN parsed_document p ON p.capture_id=c.id WHERE p.model_json IS NOT NULL").fetchall()
        counts = {'reprocessados':0, 'divergentes':[], 'falhas':[], 'por_fonte':{}}
        for row in rows:
            if row['source_id'] not in {'planalto','cvm_normas','bcb'}:
                continue
            work = self.conn.execute('SELECT * FROM work WHERE id=?',(row['work_id'],)).fetchone()
            if not work or work['authority'].startswith('invalidated:'):
                continue
            fonte = counts['por_fonte'].setdefault(row['source_id'], {
                'reprocessadas_atuais': 0, 'reprocessadas_legadas': 0, 'reprocessadas_legadas_conferidas': 0,
                'falhas': {}})
            try:
                response, decisao = self._resposta_da_captura(row)
            except Exception as exc:  # noqa: BLE001 — blob ausente ou interpretação indisponível: falha declarada
                counts['falhas'].append({'capture_id': row['id'], 'motivo': str(exc)})
                fonte['falhas'][str(exc)[:80]] = fonte['falhas'].get(str(exc)[:80], 0) + 1
                continue
            try:
                doc = self._get(row['source_id']).parse(response)
                conferencia = None
                if decisao[2] == ORIGEM_LEGADO_CONFERIDO:
                    # Padrão da fonte só com modelo anterior idêntico ao relido; senão, falha (0065, emenda).
                    try:
                        anterior = _hash_modelo(json.loads(row['model_json']))
                    except ValueError:
                        anterior = None
                    novo = _hash_modelo(asdict(doc))
                    try:
                        modelo_anterior = json.loads(row['model_json'])
                    except ValueError:
                        modelo_anterior = None
                    parser_anterior = modelo_anterior.get('parser_version') if isinstance(modelo_anterior, dict) else None
                    # 0091 (emenda à 0065): a decisão legada já conferida e registrada no derivado, com o mesmo
                    # codec, não precisa ser reconferida pelo modelo quando a diferença vem de nova versão do parser.
                    ja_conferida = (row['interpretacao_origem'] == ORIGEM_LEGADO_CONFERIDO
                                    and row['interpretacao_codificacao'] == decisao[1]
                                    and parser_anterior is not None and parser_anterior != doc.parser_version)
                    if (anterior is None or anterior != novo) and not ja_conferida:
                        raise _InterpretacaoIndisponivel('interpretacao_indisponivel')
                    conferencia = json.dumps({'modelo_anterior_sha256': anterior, 'modelo_novo_sha256': novo,
                                              **({'parser_anterior': parser_anterior, 'parser_novo': doc.parser_version,
                                                  'decisao_ja_conferida': True} if anterior != novo else {})})
                key = WorkKey(work['authority'],work['kind'],work['number'],work['year'])
                validate_identity(key,doc,row['work_date'])
                # Recibo (imutável) sem decisão: o derivado registra a desta releitura, com o modelo (0065, 0066).
                legada = ((decisao[1], decisao[2], conferencia)
                          if row['content_type'] is None and row['origem_da_codificacao'] is None else None)
                repo.persist_parsed_document(self.conn,capture_id=row['id'],document=doc,work_id=work['id'],work_date=row['work_date'],amending_act_texts=json.loads(row['amending_texts_json'] or '{}'),interpretacao=legada)
                counts['reprocessados'] += 1
                fonte[{ORIGEM_LEGADO: 'reprocessadas_legadas', ORIGEM_LEGADO_CONFERIDO: 'reprocessadas_legadas_conferidas'}
                      .get(decisao[2], 'reprocessadas_atuais')] += 1
            except IdentityMismatch:
                with self.conn:
                    self.conn.execute('UPDATE work SET authority=? WHERE id=?',('invalidated:'+work['authority'],work['id']))
                counts['divergentes'].append(work['id'])
            except Exception as exc:  # noqa: BLE001 - falha da releitura é declarada por captura, não engolida
                counts['falhas'].append({'capture_id':row['id'],'motivo':str(exc)})
                fonte['falhas'][str(exc)[:80]] = fonte['falhas'].get(str(exc)[:80], 0) + 1
        with self.conn:  # 0034: capturas que perdem dispositivos deixam de ser canônicas
            counts['divergentes'] += repo.aplicar_monotonia(self.conn)
        self._resolver = MemoryResolver()
        return counts

    def _resposta_da_captura(self, row) -> tuple["Response", tuple]:
        """(`Response` relido do recibo, decisão de interpretação), pela mesma função única (F-22, 0064, 0065).

        Captura anterior à 014 usa o `content-type` de `headers_json`; sem nenhum, a decisão vem só dos bytes
        (`legado_sem_cabecalho`, sem Content-Type inventado); sem declaração nos bytes e inválida em UTF-8, a
        `CODIFICACAO_LEGADA_POR_FONTE`, cuja conferência com o modelo anterior cabe ao chamador
        (`legado_padrao_da_fonte_conferido`, 0065, emenda). Bytes ininterpretáveis ou decisão registrada (no recibo
        ou, para recibo sem ela, no derivado) que a função atual não reproduz: `_InterpretacaoIndisponivel`, nunca
        outra interpretação, em silêncio.
        """
        from freoa_verifica.transport import Response

        if row['modalidade_acesso'] == 'navegador_automatizado':
            try:
                repo.conferir_recibo_navegador(row)
            except (ValueError, TypeError, KeyError):
                raise _InterpretacaoIndisponivel('recibo_assistido_invalido') from None
        headers = json.loads(row['headers_json'] or '{}')
        recibo = (row['content_type'], row['codificacao'], row['origem_da_codificacao'])
        ctype = recibo[0] or headers.get('content-type')
        body = blobs.get_blob(row['sha256'], home=self.home)
        response = Response(row['url'], row['final_url'], row['status'], headers, body, row['sha256'],
                            row['fetched_at'], [], row['mime'], content_type=ctype or "",
                            padrao_da_fonte=row['source_id'] if recibo[2] == ORIGEM_PADRAO_FONTE else None)
        decisao = repo.interpretacao_do_recibo(response)
        if decisao == (None, None, None) and not ctype:
            padrao = interpretar_legado_padrao(body, row['source_id'])
            if padrao is not None:
                response = replace(response, interpretacao_legada=padrao)
                decisao = (None, padrao.codificacao, padrao.origem)
        if not repo.decisao_registrada(decisao[1], decisao[2]):  # Content-Type sem decisão não basta (F-26)
            raise _InterpretacaoIndisponivel('interpretacao_indisponivel')
        if recibo[0] is not None or recibo[2] is not None:
            divergente = decisao != recibo
        else:
            no_derivado = (row['interpretacao_codificacao'], row['interpretacao_origem'])
            divergente = no_derivado[1] is not None and decisao[1:] != no_derivado
        if divergente:
            raise _InterpretacaoIndisponivel('interpretacao_divergente')
        return response, decisao

    def _identity_rows(self, invalidated=False):
        predicate = "LIKE" if invalidated else "NOT LIKE"
        return self.conn.execute(
            "SELECT w.*,p.capture_id,p.work_date,json_extract(p.model_json,'$.profile') AS p_profile,"
            "json_extract(p.model_json,'$.title') AS p_title,substr(json_extract(p.model_json,'$.text'),1,10000) AS p_text "
            "FROM work w JOIN parsed_document p ON p.work_id=w.id WHERE p.model_json IS NOT NULL "
            f"AND w.authority {predicate} 'invalidated:%'").fetchall()

    def restaurar_identidades_validadas(self) -> list[str]:
        restored = []
        for row in self._identity_rows(invalidated=True):
            authority = row['authority'].removeprefix('invalidated:')
            key = WorkKey(authority,row['kind'],row['number'],row['year'])
            doc = ParsedDocument(row['p_profile'],'identity',row['p_title'],None,row['p_text'] or '')
            if key.kind == 'constituicao':
                titles = [line for line in doc.text.splitlines()[:4] if re.match(r'CONSTITUI[ÇC][ÃA]O DA REP',line,re.I)]
                if titles:
                    doc.title = titles[0]
            try:
                if validate_identity(key,doc,row['work_date']) is None:
                    continue
            except IdentityMismatch:
                continue
            with self.conn:
                self.conn.execute('UPDATE work SET authority=? WHERE id=?',(authority,row['id']))
                if doc.title != row['p_title']:
                    self.conn.execute("UPDATE parsed_document SET model_json=json_set(model_json,'$.title',?) WHERE capture_id=?",(doc.title,row['capture_id']))
            restored.append(row['id'])
        self._resolver = MemoryResolver()
        return restored

    def reparar_identidades(self) -> list[dict]:
        repairs = []
        with self.conn:
            self.conn.execute("UPDATE decision SET class='Acordao' WHERE court='TCU' AND class IS NULL AND EXISTS (SELECT 1 FROM decision_document dd JOIN capture c ON c.id=dd.capture_id WHERE dd.decision_id=decision.id AND c.source_id='tcu')")
            self.conn.execute("UPDATE decision_document SET kind='ementa',nivel_prova='ementa_capturada' WHERE capture_id IN (SELECT id FROM capture WHERE source_id='tcu' AND mime='application/json') AND sha256 IS NOT NULL AND text IS NOT NULL")
            self.conn.execute("UPDATE decision SET nivel_prova='ementa_capturada' WHERE court='TCU' AND EXISTS (SELECT 1 FROM decision_document dd WHERE dd.decision_id=decision.id AND dd.nivel_prova='ementa_capturada')")
        for row in self._identity_rows():
            key = WorkKey(row['authority'],row['kind'],row['number'],row['year'])
            doc = ParsedDocument(row['p_profile'],'identity',row['p_title'],None,row['p_text'] or '')
            try:
                validate_identity(key,doc,row['work_date'])
            except IdentityMismatch:
                with self.conn:
                    self.conn.execute("UPDATE work SET authority=? WHERE id=?", ('invalidated:' + key.authority, row['id']))
                repairs.append({'work_id':row['id'], 'requested':asdict(key), 'reason':'IDENTIDADE_DIVERGENTE'})
        with self.conn:
            self.conn.execute("DELETE FROM fts_redaction WHERE work_label IN (SELECT label FROM work WHERE authority LIKE 'invalidated:%') AND work_label NOT IN (SELECT label FROM work WHERE authority NOT LIKE 'invalidated:%' AND label IS NOT NULL)")
        self._resolver = MemoryResolver()
        return repairs

    def _offline(self) -> bool:
        return self._read_only or os.environ.get("FV_OFFLINE", "").strip() in {"1", "true", "yes"}

    def _capture_work(self, work: WorkKey, requested_work_date=None, *, versao="vigente", fonte=None, rota_0098: bool = False) -> ResolvedWork | list[ResolvedWork] | None:
        if self._offline():
            return None
        key = {
            "authority": work.authority,
            "kind": work.kind,
            "number": work.number,
            "year": work.year or None,
            "tipo": {"lei_complementar":"LCP", "decreto_lei":"DEL", "medida_provisoria":"MPV", "constituicao":"CF", "resolucao_bcb":"Resolução BCB", "circular":"Circular", "carta_circular":"Carta Circular"}.get(work.kind, "Resolução CMN" if work.authority == "cmn" else work.kind.upper()),
            "numero": work.number,
            "ano": work.year or None,
        }
        order = []
        if work.authority == "cvm":
            order = ["cvm_normas"]
        elif work.authority in {"bcb", "cmn"}:
            order = ["bcb"]
        elif work.authority == "federal":
            # 0085: normas_leg é rota adicional, depois da Câmara (0058: fonte oficial distinta,
            # declarada em fontes_consultadas); nunca a substitui.
            order = [fonte] if fonte else ["camara_legin", "normas_leg"]
        else:
            order = list(_LEGIS_CONNECTORS)

        errors: list[str] = []
        consultadas: list[dict] = []
        for cid in dict.fromkeys(order):  # cada fonte uma vez por chamada (0058)
            if cid not in _LEGIS_NOVA_CAPTURA:
                if not (cid == "planalto" and rota_0098 and fonte == "planalto" and work.authority == "federal"):
                    continue
                from freoa_verifica.politica_captura import exigir_planalto_0098

                try:
                    exigir_planalto_0098(self.home)
                except Unavailable as exc:
                    errors.append(f"{cid}:{exc.reason}")
                    consultadas.append({"fonte": cid, "resultado": "indisponivel", "motivo": exc.reason,
                                        "categoria": exc.categoria})
                    continue
            if cid == "normas_leg" and not self._rota_admitida(cid):
                consultadas.append({"fonte": "normas_leg", "resultado": "fora_do_escopo_do_home",
                                    "motivo": None, "categoria": None})
                continue
            try:
                conn_obj = self._get(cid)
                cand = conn_obj.resolve(key)
                if cand is None:
                    consultadas.append({"fonte": cid, "resultado": "ausente", "motivo": None, "categoria": None})
                    continue
                if cid == "camara_legin":
                    cand = replace(cand, metadata={**cand.metadata, "versao": versao})
                if cid == "normas_leg" and versao == "publicacao_original":
                    cand = replace(cand, metadata={**cand.metadata, "versao": "Original"})
                resp = conn_obj.fetch(cand)
                parsed = conn_obj.parse(resp)
                if cid == "camara_legin":
                    conn_obj.validar_conjunto()
                if isinstance(parsed, ParsedDecision):
                    continue
                if validate_identity(work, parsed, requested_work_date) is None:
                    raise Unavailable("IDENTIDADE_NAO_DECLARADA")
                label = cand.title or f"{work.kind} {work.number}/{work.year}"
                rw_novo = self.indexar_obra(
                    source_id=cid,
                    work_key=work,
                    document=parsed,
                    body=resp.body,
                    **({"resposta": resp} if cid != "camara_legin" else {}),
                    content_type=content_type_do_response(resp),
                    url=resp.final_url or resp.url,
                    fetched_at=resp.fetched_at,
                    label=label,
                    work_date=declared_identity(parsed)[1] if cid == "camara_legin" else None,
                    descoberta_camara=conn_obj if cid == "camara_legin" else None,
                )
                if cid == "camara_legin":
                    for page in conn_obj.paginas.values():
                        self._guardar_captura(page, cid)
                    consultadas.append({"fonte": cid, "resultado": "capturada", "motivo": None, "categoria": None})
                if cid == "normas_leg":
                    for page in conn_obj.paginas.values():
                        self._guardar_captura(page, cid)
                if cid == "cvm_normas":  # C2: página do ato sempre capturada como evidência de situação
                    situacao.registrar_cvm(self.conn, self.home, conn_obj, cand, rw_novo)
                rw_novo.fontes_consultadas = consultadas
                return rw_novo
            except AmbiguousCandidates as exc:
                raise SourceAmbiguous([asdict(c) for c in exc.candidates]) from exc
            except IdentityMismatch:
                raise
            except Unavailable as exc:
                from freoa_verifica.connectors.base import sanitizar_falha_parser
                exc = sanitizar_falha_parser(exc)
                # Entre fontes oficiais distintas qualquer Unavailable permite a próxima, declarada em
                # fontes_consultadas; dentro da mesma fonte só ausência explícita autoriza (decisão 0058).
                errors.append(f"{cid}:{exc.reason}")
                consultadas.append({"fonte": cid, "resultado": "indisponivel", "motivo": exc.reason,
                                    "categoria": exc.categoria,
                                    **({"evidencia_indisponibilidade": exc.evidencia} if exc.evidencia else {})})
                if cid == "camara_legin" and exc.reason not in _CAMARA_FORA_DE_ALCANCE:
                    # 0085: normas_leg só supre o que a rota da Câmara não alcança; falha de
                    # integridade ou barreira da Câmara não é encoberta por outra rota.
                    break
            except Exception as exc:  # noqa: BLE001 — captura sob demanda
                errors.append(f"{cid}:{type(exc).__name__}")
                consultadas.append({"fonte": cid, "resultado": "erro", "motivo": type(exc).__name__,
                                    "categoria": "regressao"})
                break  # erro de programação ou de parse não passa adiante
        if errors:
            raise SourceUnavailable(";".join(errors[:3]), consultadas)
        return None

    def _resolve(self, work: WorkKey, requested_work_date=None, *, strict: bool = False,
                 versao="vigente", fonte=None) -> ResolvedWork | list[ResolvedWork] | None:
        """strict: obra ausente do acervo sem poder consultar a fonte é lacuna de cobertura, não negativa (A2)."""
        if work.authority == "federal" and fonte == "normas_leg":
            local = self._rebuild_from_db(work)
            if isinstance(local, ResolvedWork) and local.source_id == "normas_leg":
                meta = next((json.loads(b.text) for b in local.document.editorial_blocks
                             if b.kind == "normas_leg_metadados"), {})
                versoes = {e.get("version") for e in meta.get("encoding") or [] if isinstance(e, dict)}
                if versao == "vigente":
                    # Auditoria 0085, I3: vigente é a compilação; Original só quando não há Current.
                    aceita = meta.get("version") == "Current" or (meta.get("version") == "Original"
                                                                  and "Current" not in versoes)
                else:
                    aceita = meta.get("version") == "Original"
                if aceita:
                    return local
            captured = self._capture_work(work, requested_work_date, versao=versao, fonte=fonte)
            if captured is None:
                raise SourceUnavailable("fonte_selecionada_nao_capturada")
            return captured
        if work.authority == "federal":
            try:
                selected = self._selecionar_camara(work, versao, fonte)
            except SourceUnavailable as exc:
                if exc.reason != "versao_nao_capturada" or self._offline():
                    raise
                selected = self._capture_work(work, requested_work_date, versao=versao, fonte=fonte)
            if selected is not None:
                if isinstance(selected, ResolvedWork):
                    validate_identity(work, selected.document, requested_work_date)
                return selected
            if fonte is not None and fonte != "camara_legin":
                raise SourceUnavailable("fonte_selecionada_nao_capturada")
            if versao != "vigente" or fonte == "camara_legin":
                got = self._capture_work(work, requested_work_date, versao=versao, fonte=fonte)
                if got is None:
                    raise SourceUnavailable("versao_nao_capturada")
                return got
        hit = self._resolver.resolve(work)
        if isinstance(hit, ResolvedWork):
            declared = validate_identity(work, hit.document, requested_work_date or hit.work_date)
            if declared is None and hit.document.profile in {"planalto","cvm_docx","cvm_pdf","cvm_html","bcb_json","senado_norma"}:
                raise SourceUnavailable("IDENTIDADE_NAO_DECLARADA")
        if hit is not None:
            return hit
        rebuilt = self._rebuild_from_db(work)
        if isinstance(rebuilt, list):
            return rebuilt
        if rebuilt is not None:
            validate_identity(work, rebuilt.document, requested_work_date)
            self._resolver.add(rebuilt)
            return rebuilt
        got = self._capture_work(work, requested_work_date)
        if got is None and strict and self._offline():
            raise SourceUnavailable("COBERTURA")
        return got

    @staticmethod
    def _sem_dispositivo(rw: ResolvedWork, path: str, **extra) -> dict[str, Any]:
        """C1: dispositivo ausente só vira inexistente se pode_negar autoriza."""
        motivo = pode_negar(rw, path)
        if motivo is None:
            return {"status": "inexistente", "work_id": rw.work_id, "caminho": path, **extra}
        if motivo == "COBERTURA":
            return {"status": "indisponivel", "motivo": motivo, "reason_code": motivo, **extra}
        return {"status": "unknown", "motivo": motivo, "reason_code": motivo,
                "work_id": rw.work_id, "caminho": path, **extra}

    # ------------------------------------------------------------------
    # Busca legislação
    # ------------------------------------------------------------------

    def _obras_do_item(self, row: dict, fonte: str | None) -> list:
        """Obras que sustentam o item do índice (rótulo, caminho e texto): identidade exclusiva por obra, nunca
        `LIMIT 1` por rótulo ou número. Com `fonte`, só as obras com ocorrência capturada nela. Mais de uma = ambígua."""
        sql = ("SELECT DISTINCT w.id, w.label, w.authority, w.kind, w.number, w.year FROM work w "
               "JOIN provision p ON p.work_id=w.id JOIN redaction r ON r.provision_id=p.id "
               "WHERE (w.label=? OR w.number=?) AND p.path=? AND r.text=?")
        params: list = [row["work_label"], row["work_label"], row["path"], row["text"]]
        if fonte:
            sql += (" AND EXISTS (SELECT 1 FROM occurrence o JOIN extract e ON e.id=o.extract_id "
                    "JOIN capture c ON c.id=e.capture_id WHERE o.redaction_id=r.id AND c.source_id=?)")
            params.append(fonte)
        return self.conn.execute(sql + " ORDER BY w.id", params).fetchall()

    def _recibos_da_obra(self, work_id: str, row: dict) -> list:
        return self.conn.execute(
            "SELECT DISTINCT e.capture_id FROM redaction r JOIN provision p ON p.id=r.provision_id "
            "JOIN occurrence o ON o.redaction_id=r.id JOIN extract e ON e.id=o.extract_id "
            "WHERE r.text=? AND p.path=? AND p.work_id=?", (row["text"], row["path"], work_id)).fetchall()

    @_authenticated_output
    def buscar_legislacao(
        self,
        q: str,
        fonte: str | None = None,
        data: str | None = None,
        limite: int = 10,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        offset = _decode_cursor(cursor)
        limite = max(1, min(int(limite), 50))
        offline = os.environ.get("FV_OFFLINE", "").strip() in {"1", "true", "yes"}
        ao_vivo = fonte != "__somente_local__" and not offline
        filtro_fonte = fonte if fonte and fonte != "__somente_local__" else None
        total = limite + offset + 5

        def buscar_em(tabela):
            return lambda fts, n: repo.search_redactions(
                self.conn, fts, n, source_id=filtro_fonte, table=tabela)
        args = (lambda r: r["text"], lambda r: (r["work_label"], r["path"], r["text"]), total, limite + offset)
        res = buscar_and_or(q, buscar_em("fts_redaction"), *args)
        local = res["linhas"]
        modo_busca = "ampliada" if res["fts"] and not res["and"] else "normal"
        if ao_vivo:  # staging só é consultado quando a busca pede candidatos ao vivo (A7)
            for r in buscar_and_or(q, buscar_em("fts_staging"), *args)["linhas"]:
                r["_staging"] = True
                local.append(r)
        items: list[dict[str, Any]] = []
        omitidos_ambiguos = 0
        for row in local:
            candidatas = self._obras_do_item(row, filtro_fonte)
            if len(candidatas) > 1:  # obra não identificável: o item não sai (nem com `trecho: null`); a parcialidade é declarada
                omitidos_ambiguos += 1
                continue
            work_row = candidatas[0] if len(candidatas) == 1 else None
            # As evidências do item são as da OBRA e da ocorrência que o sustentam, por identidade exclusiva da obra: texto e
            # caminho iguais em outra norma (ou em outra fonte) não são evidência deste item e não lhe emprestam atribuição.
            # Obra que não se identifica sem ambiguidade (rótulo repetido) não recebe recibo nem atribuição algum.
            receipts = self._recibos_da_obra(work_row["id"], row) if work_row else []
            rebaixo = None
            try:
                if not receipts:
                    raise SourceUnavailable("EVIDENCIA_AUSENTE")
                for receipt in receipts:
                    self._authenticate_capture(receipt[0])
            except SourceUnavailable as exc:
                rebaixo = exc.reason
            vigencia = None
            if work_row and data and not rebaixo:
                wk = WorkKey(
                    work_row["authority"],
                    work_row["kind"],
                    work_row["number"],
                    int(work_row["year"]),
                )
                try:
                    rw = self._resolve(wk)
                    if isinstance(rw, ResolvedWork):
                        prov = rw.document.provision(row["path"])
                        if codes := _reading_blockers(rw, row["path"]):
                            vigencia = {"status": "unknown", "motivo": codes[0], "flags": codes}
                        elif prov:
                            tr = _temporal_select(rw, prov, data, work_date=rw.work_date)
                            vigencia = {
                                "status": tr.status,
                                "regras": tr.rules_applied,
                                "flags": tr.flags,
                            }
                except Unavailable as exc:  # declarada com categoria, nunca vigente por silêncio (FIX18)
                    vigencia = {"status": "unknown", "motivo": exc.reason, **exc.classificacao()}
                except Exception:  # noqa: BLE001
                    vigencia = {"status": "unknown"}
            atribuicoes = self._atribuicoes_das_capturas([r[0] for r in receipts], row["text"]) if work_row else []
            items.append(
                {
                    "obra": row["work_label"],
                    "caminho": row["path"],
                    "rotulo": row["work_label"],
                    "trecho": _highlight(row["text"], q),
                    "url_oficial": None,
                    "capture_id": None,
                    "vigencia": vigencia,
                    "work_id": work_row["id"] if work_row and not rebaixo else None,
                    "pertinencia": row["pertinencia"],
                    "correspondencia": row["correspondencia"],
                    "candidato_ao_vivo": bool(row.get("_staging")),
                    **({"atribuicao": atribuicoes[0]} if len(atribuicoes) == 1 else {}),
                    **({"atribuicoes": atribuicoes} if len(atribuicoes) > 1 else {}),
                    **({"nao_indexado": True, "motivo": rebaixo} if rebaixo else {}),
                }
            )

        fontes = [fonte] if fonte and fonte != "__somente_local__" else list(_LEGIS_CONNECTORS)
        fontes_status: dict[str, dict[str, Any]] = {}
        if omitidos_ambiguos:
            fontes_status["acervo_local"] = {"status": "unavailable", "motivo": "OBRA_AMBIGUA", "parcial": True,
                                             "omitidos": omitidos_ambiguos}

        def nao_consultada(cid, motivo):
            fontes_status[cid] = {"status": "nao_consultada", "motivo": motivo, "parcial": False}
        cite = parse_one(q)
        for cid in fontes:
            if cid not in registry():
                continue
            if not ao_vivo:
                nao_consultada(cid, "offline" if offline else "somente_local")
                continue
            if cid not in _LEGIS_NOVA_CAPTURA:
                nao_consultada(cid, "acervo_legado_sem_nova_captura")
                continue
            if len(items) >= limite:
                nao_consultada(cid, "limite_atingido_no_acervo_local")
                continue
            if not self._rota_admitida(cid):
                fontes_status[cid] = {"status": "nao_consultada", "motivo": "fora_do_escopo_do_home", "parcial": False}
                continue
            try:
                conn_obj = self._get(cid)
                lookup = bool(cite and cite.work)
                if not lookup and not getattr(conn_obj, "coverage", {}).get("busca_textual", True):
                    nao_consultada(cid, "busca_textual_nao_suportada")
                    continue
                filtros: dict[str, Any] = {}
                if lookup:
                    filtros["numero"] = cite.work.number
                    if cite.work.year:
                        filtros["ano"] = cite.work.year
                    filtros["tipo"] = cite.work.kind
                cands = conn_obj.search(q, **filtros)
                got = 0
                for cand in cands[: max(0, limite - len(items))]:
                    it = self._index_candidate_legis(conn_obj, cand)
                    if not it.get("capture_id"):
                        it["nao_indexado"] = True
                    items.append(self._rebaixar_busca(it))
                    got += 1
                motivo_parcial = getattr(cands, "parcial_motivo", None)
                fontes_status[cid] = {
                    "status": "ok",
                    "motivo": None,
                    "parcial": got < len(cands) or bool(motivo_parcial),
                    # contrato com os conectores: lista com .total/.truncado quando a fonte informa mais.
                    "total": getattr(cands, "total", len(cands)),
                    "truncado": bool(getattr(cands, "truncado", False)) or got < len(cands) or bool(motivo_parcial),
                    **({"motivo_parcial": motivo_parcial} if motivo_parcial else {}),
                }
            except Unavailable as exc:
                fontes_status[cid] = {"status": "unavailable", "motivo": exc.reason, "parcial": False,
                                      **exc.classificacao()}
            except Exception as exc:  # noqa: BLE001
                fontes_status[cid] = {
                    "status": "unavailable",
                    "motivo": f"{type(exc).__name__}:{exc}"[:200],
                    "parcial": False,
                }

        page = items[offset:offset + limite]
        truncado = len(items) > offset + limite or any(v.get("truncado") for v in fontes_status.values())
        parcial = truncado or any(i.get("nao_indexado") for i in page)
        return {
            **_status_com_falhas("parcial" if parcial else "ok", _falhas_de_fonte(fontes_status), len(page)),  # 0024
            "itens": page,
            "resultados": page,
            "fontes": fontes_status,
            "total_parcial": offset + len(items),
            "total": max(len(items), sum(v.get("total") or 0 for v in fontes_status.values())),
            "truncado": truncado,
            "cursor": _encode_cursor(offset + limite) if len(items) > offset + limite else None,
            "consulta": q,
            "data": data,
            "modo_busca": modo_busca,
            "tesauro": res["tesauro"],
        }

    def _index_candidate_legis(self, connector, cand: Candidate) -> dict[str, Any]:
        if connector.id == "normas_leg" and not self._rota_admitida(connector.id):
            return {"nao_indexado": True, "motivo": "fora_do_escopo_do_home"}
        if connector.id not in _LEGIS_NOVA_CAPTURA:
            raise Unavailable("acervo_legado_sem_nova_captura")
        capture_id = None
        work_id = None
        failure = None
        classificacao: dict[str, Any] = {}
        path = None
        trecho = cand.snippet or ""
        atribuicao = None
        try:
            resp = connector.fetch(cand)
            parse_candidate = getattr(connector, "parse_candidate", None)
            parsed = parse_candidate(resp, cand) if parse_candidate else connector.parse(resp)
            if connector.id == "camara_legin":
                connector.validar_conjunto()
            if isinstance(parsed, ParsedDocument):
                meta = cand.metadata or {}
                number = str(meta.get("numero") or meta.get("number") or cand.key)
                year = int(meta.get("ano") or meta.get("year") or 0)
                source_kind = str(meta.get("tipo") or meta.get("kind") or "lei")
                kind = source_kind.lower()
                authority = "cvm" if connector.id.startswith("cvm") else (
                    "bcb" if connector.id == "bcb" else "federal"
                )
                if connector.id == "cvm_normas":
                    kind = {"resolucoes": "resolucao", "instrucoes": "instrucao",
                            "pareceres": "parecer_orientacao"}.get(kind, kind)
                elif connector.id == "bcb":
                    candidate_cite = parse_one(f"{source_kind} {number}")
                    if candidate_cite and candidate_cite.work:
                        authority = candidate_cite.work.authority
                        kind = candidate_cite.work.kind
                wk = WorkKey(authority, kind, number if connector.id == "normas_leg" else (re.sub(r"\D", "", number) or number), year)
                if connector.id == "camara_legin":
                    wk, work_date = declared_identity(parsed)
                    if wk is None:
                        raise Unavailable("IDENTIDADE_NAO_DECLARADA")
                else:
                    work_date = None
                # A7: candidato ao vivo é gravado direto no staging, nunca no FTS canônico.
                rw = self.indexar_obra(
                    source_id=connector.id,
                    work_key=wk,
                    document=parsed,
                    body=resp.body,
                    **({"resposta": resp} if connector.id != "camara_legin" else {}),
                    content_type=content_type_do_response(resp),
                    url=resp.final_url or resp.url,
                    fetched_at=resp.fetched_at,
                    label=cand.title,
                    fts_alvo="fts_staging",
                    work_date=work_date,
                    descoberta_camara=connector if connector.id == "camara_legin" else None,
                )
                capture_id = rw.capture_id
                work_id = rw.work_id
                if connector.id == "camara_legin":
                    for page in connector.paginas.values():
                        self._guardar_captura(page, connector.id)
                    atribuicao = self._atribuicao_camara(parsed.text, rw.sha256, rw.url, rw.fetched_at)
                if connector.id == "normas_leg":
                    for page in connector.paginas.values():
                        self._guardar_captura(page, connector.id)
                    atribuicao = cand.metadata["atribuicao"]
                if connector.id == "cvm_normas":  # C2
                    situacao.registrar_cvm(self.conn, self.home, connector, cand, rw)
                if parsed.provisions:
                    path = parsed.provisions[0].path
                    trecho = parsed.provisions[0].redactions[0].text if parsed.provisions[0].redactions else trecho
        except Unavailable as exc:
            from freoa_verifica.connectors.base import sanitizar_falha_parser
            exc = sanitizar_falha_parser(exc)
            if exc.categoria in _INTERROMPEM_A_FONTE:
                raise  # desafio, recusa ou fonte fora: o controlador interrompe a fonte e declara (FIX17/F-23)
            failure, classificacao = exc.reason, exc.classificacao()  # falha do item, com categoria e evidência
        except Exception as exc:  # noqa: BLE001
            failure = ("falha_local_camara" if connector.id == "camara_legin"
                       else getattr(exc, "reason", str(exc)) or type(exc).__name__)
        text, trunc = _truncate(trecho, 280)
        return {
            **classificacao,
            "obra": cand.title,
            "caminho": path,
            "rotulo": cand.title,
            "trecho": text,
            "url_oficial": cand.url,
            "capture_id": capture_id,
            "work_id": work_id,
            "motivo": failure,
            "vigencia": None,
            "fonte": connector.id,
            "truncado": trunc,
            **({"atribuicao": atribuicao} if atribuicao else {}),
        }

    # ------------------------------------------------------------------
    # Citação / dispositivo
    # ------------------------------------------------------------------

    @_authenticated_output
    def resolver_citacao(self, citacao: str) -> dict[str, Any]:
        original = citacao
        caput_expresso = False
        urn = citacao if _classe_entrada_lexml(citacao) == "urn" else None
        if urn is not None:
            convertida = _citacao_de_urn(urn)
            if convertida is None:
                return {"citacao": original, "parseada": None, "work_id": None, "caminho": None,
                        "status": "formato_invalido", "motivo": _motivo_urn_recusada(urn)}
            citacao, caput_expresso = convertida
        cite = parse_one(citacao)
        out: dict[str, Any] = {
            "citacao": original,
            "parseada": _citation_to_dict(cite),
            "work_id": None,
            "caminho": None,
            "status": "formato_invalido",
        }
        if cite is None:
            return out
        if "dispositivo_invalido" in cite.flags:
            out["identity"] = {"status": "not_found", "reason_code": "formato_invalido"}
            return out
        if cite.work is None:
            out["status"] = "formato_invalido" if cite.kind == "norma" else "encontrada"
            return out
        if (pend := self._so_conferencia(cite, citacao)) is not None:
            return {**out, **pend}
        try:
            resolved = self._resolve(cite.work, strict=True)
        except SourceUnavailable as exc:
            out["status"] = "indisponivel"
            out["motivo"] = exc.reason
            if exc.fontes_consultadas:
                out["fontes_consultadas"] = exc.fontes_consultadas
            return out
        if resolved is None:
            out["status"] = "inexistente"
            return out
        if isinstance(resolved, list):
            out["status"] = "ambigua"
            out["candidatos"] = [r.work_id for r in resolved]
            return out
        if urn is not None and not _urn_da_obra_confere(urn, resolved):
            return {**out, "status": "formato_invalido", "motivo": "urn_de_outra_obra"}
        _aditivos_lexml(out, resolved, cite.path, False if caput_expresso else None)
        if cite.path:
            if codes := _reading_blockers(resolved, cite.path):
                return {**out, "status": "unknown", "caminho": cite.path,
                        **({"alternativas": _alternativas_caput(cite.path)}
                           if codes[0] == "caput_refere_se_ao_artigo" else {}),
                        "motivo": codes[0], "flags": codes, "work_id": resolved.work_id,
                        "identity": {"status": "unknown", "reason_code": codes[0]}}
            provision = _find_provision(resolved.document, cite.path)
            if provision is None:
                neg = self._sem_dispositivo(resolved, cite.path)
                if neg["status"] == "inexistente":
                    out.update(status="inexistente", caminho=cite.path,
                               motivo="DISPOSITIVO_INEXISTENTE",
                               identity={"status": "not_found", "reason_code": "DISPOSITIVO_INEXISTENTE"})
                else:
                    out.update(status="indisponivel" if neg["status"] == "indisponivel" else "unknown",
                               caminho=cite.path, motivo=neg["motivo"],
                               identity={"status": "unavailable" if neg["status"] == "indisponivel" else "unknown",
                                         "reason_code": neg["motivo"]})
                return out
        out["status"] = "encontrada"
        out["work_id"] = resolved.work_id
        out["caminho"] = cite.path
        out["url_oficial"] = resolved.url
        out["capture_id"] = resolved.capture_id
        if resolved.fontes_consultadas:
            out["fontes_consultadas"] = resolved.fontes_consultadas
        return out

    def obter_dispositivo(
        self,
        citacao: str | None = None,
        work_id: str | None = None,
        caminho: str | None = None,
        data: str | None = None,
        versao: str = "vigente",
        fonte: str | None = None,
        abrangencia: str = "dispositivo",
    ) -> dict[str, Any]:
        """Ponto final de emissão: `remissoes` (aditivo, IL.3-a) acompanha o texto EMITIDO e está presente em toda saída,
        inclusive nas recusas (versão ou fonte inválida, falha de autenticação da evidência).

        `abrangencia="integral"` (0091) acrescenta `subdispositivos` (incisos, parágrafos e alíneas do dispositivo, na
        ordem do documento, cada um com texto e vigência próprios) e `texto_integral`; `texto` continua só a cabeça."""
        if abrangencia not in {"dispositivo", "integral"}:
            return _remissoes_no_texto_emitido({"status": "formato_invalido", "motivo": "abrangencia_invalida",
                                                "abrangencia": abrangencia})
        token_a = _ctx_abrangencia.set(abrangencia)
        token_c = _ctx_cache_capturas.set({})
        try:
            out = self._obter_dispositivo_autenticado(citacao, work_id, caminho, data, versao, fonte)
        finally:
            _ctx_abrangencia.reset(token_a)
            _ctx_cache_capturas.reset(token_c)
        if versao == "publicacao_original" and not out.get("texto") and "concordancia" not in out:
            # Mesmo quando não há versão original selecionável, declarar o limite
            # do cotejo da obra Planalto já conhecida, sem resolver/adquirir outra.
            cite = parse_one(citacao) if citacao else None
            principal = self._resolver.resolve(cite.work) if cite and cite.work else next(
                (r for r in self._resolver.works.values() if r.work_id == work_id), None)
            if isinstance(principal, ResolvedWork):
                from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
                aplicar_veto_concordancia(out, recibo_concordancia(
                    principal, caminho or (cite.path if cite else None), {},
                    conn=self.conn, home=self.home, data=data, versao=versao, redacao=None), obtencao=True)
        return _remissoes_no_texto_emitido(out)

    @_authenticated_output
    def _obter_dispositivo_autenticado(
        self,
        citacao: str | None = None,
        work_id: str | None = None,
        caminho: str | None = None,
        data: str | None = None,
        versao: str = "vigente",
        fonte: str | None = None,
    ) -> dict[str, Any]:
        if versao not in {"vigente", "publicacao_original"}:
            return {"status": "formato_invalido", "motivo": "versao_invalida", "versao": versao}
        if fonte is not None and fonte not in registry():
            return {"status": "formato_invalido", "motivo": "fonte_invalida", "versao": versao}
        out = self._obter_dispositivo(citacao, work_id, caminho, data, versao, fonte)
        out["versao"] = versao
        vig = out.get("vigencia")
        if isinstance(vig, dict) and _historica(data) and (
                vig.get("status") in ("verified", "vigente_na_fonte", "revogado")
                or vig.get("reason_code") in _NEGATIVAS_DA_SITUACAO):
            # C1: guarda histórica final (obter_dispositivo não tem trecho nem identidade a rebaixar).
            out["vigencia"] = {**vig, "status": "unknown", "reason_code": "sem_fundamento_do_periodo"}
        return out

    def _obter_dispositivo(self, citacao: str | None, work_id: str | None, caminho: str | None,
                           data: str | None, versao="vigente", fonte=None) -> dict[str, Any]:
        rw: ResolvedWork | None = None
        path = caminho
        # 0100, seção 2.3: `citacao` aceita URN LexML; `caminho` aceita caminho interno, ID LexML ou URN. A entrada
        # LexML só vira caminho interno depois de conhecida a obra (a presunção do caput depende dela).
        obras_urn: list[WorkKey] = []
        entrada_lexml: str | None = None
        urn_na_citacao = bool(citacao) and _classe_entrada_lexml(citacao) == "urn"
        if urn_na_citacao:
            lida = _lexml.parse_urn_lexml(citacao)
            if lida is None:
                return {"status": "formato_invalido", "motivo": _motivo_urn_recusada(citacao)}
            obras_urn.append(lida[0])
        classe_caminho = _classe_entrada_lexml(caminho) if caminho else None
        if classe_caminho == "urn":
            lida = _lexml.parse_urn_lexml(caminho)
            if lida is None:
                return {"status": "formato_invalido", "motivo": _motivo_urn_recusada(caminho)}
            obras_urn.append(lida[0])
            path = None
            if lida[1] is not None:
                entrada_lexml = caminho
        elif classe_caminho == "id":
            path = None
            entrada_lexml = caminho

        def resolver_obra(obra: WorkKey):
            try:
                resolved = self._resolve(obra, strict=True, versao=versao, fonte=fonte)
            except SourceUnavailable as exc:
                return None, {"status": "indisponivel", "motivo": exc.reason,
                              **({"fontes_consultadas": exc.fontes_consultadas} if exc.fontes_consultadas else {})}
            if isinstance(resolved, list):
                return None, {"status": "ambigua", "candidatos": [r.work_id for r in resolved]}
            return resolved, None

        obra_citada = False
        if citacao:
            if urn_na_citacao:
                obra_citada = True
                if not caminho and _lexml.parse_urn_lexml(citacao)[1] is not None:
                    entrada_lexml = citacao  # `caminho` explícito, quando há, prevalece como sempre
                rw, erro = resolver_obra(obras_urn[0])
                if erro is not None:
                    return erro
            else:
                cite = parse_one(citacao)
                if (pend := self._so_conferencia(cite, citacao)) is not None:
                    return pend
                if cite and cite.work:
                    obra_citada = True
                    path = path or cite.path
                    rw, erro = resolver_obra(cite.work)
                    if erro is not None:
                        return erro
                elif cite is None:
                    return {"status": "formato_invalido"}
        if rw is None and work_id:
            for cached in self._resolver.works.values():
                if (cached.work_id == work_id and cached.source_id != "camara_legin" and versao == "vigente" and fonte is None
                        and not self.conn.execute("SELECT 1 FROM parsed_document p JOIN capture c ON c.id=p.capture_id "
                                                  "WHERE p.work_id=? AND c.source_id='camara_legin' LIMIT 1", (work_id,)).fetchone()):
                    rw = cached
                    break
            if rw is None:
                row = self.conn.execute(
                    "SELECT authority, kind, number, year FROM work WHERE id=?",
                    (work_id,),
                ).fetchone()
                if row:
                    try:
                        resolved = self._resolve(
                            WorkKey(row["authority"], row["kind"], row["number"], int(row["year"])), versao=versao, fonte=fonte
                        )
                        if isinstance(resolved, ResolvedWork):
                            rw = resolved
                        elif isinstance(resolved, list):
                            return {"status": "ambigua", "candidatos": [r.work_id for r in resolved]}
                    except SourceUnavailable as exc:
                        return {"status": "indisponivel", "motivo": exc.reason,
                                **({"fontes_consultadas": exc.fontes_consultadas} if exc.fontes_consultadas else {})}
        if rw is None and obras_urn and not obra_citada and not work_id:
            rw, erro = resolver_obra(obras_urn[0])
            if erro is not None:
                return erro
        if rw is None:
            return {"status": "inexistente"}
        if obras_urn and work_id and rw.work_id != work_id:
            return {"status": "formato_invalido", "motivo": "urn_de_outra_obra"}
        if any(not _mesma_obra(w, rw.work_key) for w in obras_urn) or any(
            not _urn_da_obra_confere(u, rw) for u in (citacao, caminho) if _classe_entrada_lexml(u) == "urn"
        ):
            # URN de outra obra que não a citada (ou a do `work_id`): nenhuma forma de entrada é aceita com outro sentido.
            return {"status": "formato_invalido", "motivo": "urn_de_outra_obra"}
        presumida: bool | None = None
        if entrada_lexml is not None:
            try:
                res = _lexml.resolver_entrada(entrada_lexml, lambda artigo: _tem_paragrafos(rw, artigo))
            except ValueError:
                return {"status": "formato_invalido",
                        "motivo": "id_lexml_invalido" if _classe_entrada_lexml(entrada_lexml) == "id"
                        else "urn_lexml_invalida"}
            path, presumida = res.caminho, res.presumida
        if fonte is not None and rw.source_id != fonte:
            return {"status": "indisponivel", "motivo": "fonte_selecionada_nao_capturada"}
        if rw.source_id == "camara_legin":
            out = self._obter_camara(rw, path, data, versao)
            if _ctx_abrangencia.get() == "integral":
                out = {**out, "abrangencia": "dispositivo", "aviso_abrangencia": "integral_indisponivel_na_rota_camara"}
            return _aditivos_lexml(out, rw, path, presumida)
        if versao == "publicacao_original":
            meta = next((json.loads(b.text) for b in rw.document.editorial_blocks
                         if b.kind == "normas_leg_metadados"), {}) if rw.source_id == "normas_leg" else {}
            if meta.get("version") != "Original":
                from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
                out = {"status": "unknown", "reason_code": "primeira_publicacao_nao_identificada", "texto": None}
                aplicar_veto_concordancia(out, recibo_concordancia(
                    rw, path, {}, conn=self.conn, home=self.home, data=data, versao=versao, redacao=None), obtencao=True)
                return out
            # Auditoria 0085, I3: o texto `Original` de normas.leg.br reproduz a publicação no DOU,
            # declarada nos metadados da captura (sem valor oficial; atribuição na resposta).
        out = self._resposta_dispositivo(rw, path, data)
        if _ctx_abrangencia.get() == "integral":
            self._anexar_subdispositivos(out, rw, path, data)
        return _aditivos_lexml(out, rw, path, presumida)

    _INTEGRAL_MAX_CARACTERES = 60_000
    _INTEGRAL_MAX_ITENS = 400

    def _anexar_subdispositivos(self, out: dict[str, Any], rw, path, data) -> None:
        """0091: o artigo inteiro numa chamada. Cada subdispositivo passa pela mesma construção do dispositivo (bloqueio
        de leitura, vigência, reconfirmação); nada é inferido do texto da cabeça. Limite de tamanho declarado."""
        out["abrangencia"] = "integral"
        if not path or out.get("status") not in {"encontrada", "unknown"}:
            out["subdispositivos"] = []
            return
        filhos = [p for p in rw.document.provisions if p.path.startswith(path + ".")]
        itens: list[dict[str, Any]] = []
        total, truncado = 0, False
        for filho in filhos:
            r = self._resposta_dispositivo(rw, filho.path, data)
            texto = r.get("texto")
            if len(itens) >= self._INTEGRAL_MAX_ITENS or total + len(texto or "") > self._INTEGRAL_MAX_CARACTERES:
                truncado = True
                break
            total += len(texto or "")
            vig = r.get("vigencia") or {}
            id_lexml, urn_lexml = _ids_lexml(rw, filho.path)
            itens.append({"caminho": filho.path, "rotulo": filho.label, "status": r.get("status"), "texto": texto,
                          "truncado": bool(r.get("truncado")), "id_lexml": id_lexml, "urn_lexml": urn_lexml,
                          **({"reason_code": r.get("reason_code")} if r.get("reason_code") else {}),
                          **({"concordancia": r["concordancia"]} if "concordancia" in r else {}),
                          "vigencia": {"status": vig.get("status"), "reason_code": vig.get("reason_code")}})
        out["subdispositivos"] = itens
        out["subdispositivos_total"] = len(filhos)
        out["subdispositivos_truncado"] = truncado
        cabeca = _find_provision(rw.document, path)
        linhas = [f"{_marcador(cabeca.label)} {out['texto']}" if cabeca is not None and re.match(r"Art", cabeca.label or "")
                  else out["texto"]] if out.get("texto") else []
        # Subdispositivo sem texto servido aparece com o motivo, nunca some da leitura integral (0091, r3 achado 16).
        linhas += [f"{_marcador(i['rotulo'])} {i['texto'] if i.get('texto') else self._sem_texto_integral(i)}"
                   for i in itens]
        out["texto_integral"] = "\n".join(linhas) if linhas else None
        vetados = [i for i in itens if i.get("texto") and (
            "texto" in i.get("concordancia", {}).get("vetos", [])
            or i.get("reason_code") in {"cotejo_indisponivel", "cotejo_nao_executado"}
            or i.get("concordancia", {}).get("motivo") == "cotejo_indisponivel")]
        if "concordancia" in out:
            out["concordancia"]["subdispositivos_com_veto"] = [i["caminho"] for i in vetados]
        if vetados and out.get("status") == "encontrada":
            motivo = next((motivo for i in vetados
                           for motivo in (i.get("concordancia", {}).get("motivo"), i.get("reason_code"))
                           if motivo in {"cotejo_indisponivel", "cotejo_nao_executado"}),
                          "divergencia_entre_fontes")
            out.update(status="unknown", reason_code=motivo)

    @staticmethod
    def _sem_texto_integral(item: dict[str, Any]) -> str:
        motivo = item.get("reason_code") or (item.get("vigencia") or {}).get("reason_code")
        if motivo == _SEM_REDACAO_NORMATIVA:
            return "(sem redação normativa na fonte)"
        return f"(texto não servido: {motivo or 'indisponível'})"

    def _resposta_dispositivo(self, rw, path, data):
        from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia

        out = self._resposta_dispositivo_base(rw, path, data)
        if "concordancia" not in out:
            aplicar_veto_concordancia(out, recibo_concordancia(
                rw, path, out.get("vigencia", {}), conn=self.conn, home=self.home, data=data,
                redacao=None), obtencao=True)
        return out

    def _resposta_dispositivo_base(self, rw, path, data):
        """Construção comum do contrato de obtenção, inclusive nulidade dos campos."""
        sit = situacao.carregar(self.conn, rw, self.home)  # C2
        if not path:
            return {
                "status": "encontrada",
                "work_id": rw.work_id,
                "situacao_obra": situacao.resumo(sit),  # C2
                "caminho": None,
                "texto": None,
                "aviso": "informe caminho ou citação com dispositivo",
                "evidencia": self._evidencia_dispositivo(rw),
                **({"proveniencia": rw.proveniencia} if rw.proveniencia else {}),
            }
        if rw.persisted_incomplete:
            return {"status": "unknown", "reason_code": "DADOS_PERSISTIDOS_INCOMPLETOS"}
        prov = _find_provision(rw.document, path)
        if prov is None:
            return self._sem_dispositivo(rw, path)

        if codes := _reading_blockers(rw, path):
            return {"status": "unknown", "reason_code": codes[0], "work_id": rw.work_id,
                    "caminho": path, "texto": None, "texto_atual": None, "truncado": False,
                    "redacoes_anteriores": [], "redacao_anterior_ausente_na_fonte": self._anterior_ausente(prov, rw),
                    "situacao_obra": situacao.resumo(sit), "fundamento_temporal": None,
                    "correspondencia_textual": None, "evidencia": self._evidencia_dispositivo(rw),
                    "anotacoes": [asdict(a) for r in prov.redactions for a in r.annotations],
                    "vigencia": {"status": "unknown", "reason_code": codes[0], "regras": [],
                                 "flags": codes, "intervalo": None}}

        recentes = self._capturas_recentes_nao_canonicas(rw, prov.path)
        tr = _temporal_select(rw, prov, data, work_date=rw.work_date, amending_act_texts=rw.amending_act_texts,
                              fetched_at=rw.fetched_at, quarantined=rw.quarantined)
        tr = situacao.aplicar_situacao_tr(tr, sit, data)  # C2
        red = _redaction_by_id(prov, tr.redaction_id) if tr.redaction_id else None
        # C3: com data pedida e sem redação selecionada, a atual não substitui a resposta.
        if red is None and data is None and tr.reason not in {"INICIO_SUCESSOR_DESCONHECIDO", "CAPTURA_DATA_INVALIDA"}:
            red = _current_redaction(prov)
        redacao_servida = red
        texto = red.text if red else None
        vigente = _current_redaction(prov)
        texto_atual = None
        if red is None and vigente is not None and not vigente.struck:
            texto_atual = {
                "rotulo": "redação atual da fonte; não é a redação da data pedida",
                "texto": _truncate(vigente.text, _DEFAULT_TEXT_LIMIT)[0],
            }

        anteriores = []
        for i, red in enumerate(prov.redactions):
            if red is vigente and not red.struck and not red.superseded_without_strike:
                continue  # M1: a vigente não é redação anterior
            anteriores.append(
                {
                    "rotulo": f"redação {i + 1}",
                    "intervalo": None,
                    "riscada": red.struck,
                    "trecho": _truncate(red.text, 200)[0],
                }
            )
        anotacoes = []
        for red in prov.redactions:
            for ann in red.annotations:
                anotacoes.append(
                    {
                        "kind": ann.kind,
                        "raw": ann.raw,
                        "act_ref": ann.act_ref,
                        "act_date": ann.act_date,
                    }
                )
        text_out, trunc = _truncate(texto, _DEFAULT_TEXT_LIMIT) if texto is not None else (None, False)
        # Rótulo sem corpo (alínea "h)" depois de extraída a nota) não é redação corrente: declara a ausência de texto
        # normativo em vez de "vigente_na_fonte" (0091, r3 achado 16). Revogação e inexistência seguem como estão.
        vig_status, vig_reason = tr.status, tr.reason
        sem_texto = texto is not None and not texto.strip()
        if sem_texto and vig_status == "vigente_na_fonte":
            vig_status, vig_reason = "unknown", _SEM_REDACAO_NORMATIVA
        status_disp = "unknown" if sem_texto and vig_status not in ("revogado", "nao_existia") else "encontrada"
        out = {
            "status": status_disp,
            **({"reason_code": _SEM_REDACAO_NORMATIVA} if status_disp == "unknown" else {}),
            "work_id": rw.work_id,
            "situacao_obra": situacao.resumo(sit),  # C2
            "caminho": path,
            "texto": text_out,
            "remissoes": self._remissoes_dispositivo(rw, path, text_out, truncado=trunc, integral=texto),
            "texto_atual": texto_atual,
            "truncado": trunc,
            "redacao_anterior_ausente_na_fonte": self._anterior_ausente(prov, rw),
            "vigencia": {
                "status": vig_status,
                "reason_code": vig_reason,
                "regras": tr.rules_applied,
                "flags": tr.flags,
                "intervalo": (
                    {"inicio": tr.interval.start, "fim": tr.interval.end}
                    if tr.interval
                    else None
                ),
            },
            "redacoes_anteriores": anteriores,
            "anotacoes": anotacoes,
            "fundamento_temporal": None,
            "correspondencia_textual": None,
            "evidencia": self._evidencia_dispositivo(rw),
            **({"proveniencia": rw.proveniencia} if rw.proveniencia else {}),
            **({"capturas_recentes_nao_canonicas": recentes} if recentes else {}),
        }

        from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
        aplicar_veto_concordancia(out, recibo_concordancia(
            rw, path, out["vigencia"], conn=self.conn, home=self.home, data=data, redacao=redacao_servida), obtencao=True)
        return out

    def _capturas_recentes_nao_canonicas(self, rw, path: str | None) -> list[dict]:
        """0091: declara capturas mais novas não canônicas da mesma obra e fonte; sem efeito em vigência ou texto."""
        if not rw.work_id or not rw.capture_id or not rw.source_id or not rw.fetched_at:
            return []
        from freoa_verifica.parsers.model import document_from_dict

        cache = _ctx_cache_capturas.get()
        chave = (rw.work_id, rw.capture_id)
        if cache is not None and chave in cache:
            perdas, caps, docs = cache[chave]
        else:
            perdas = {d["capture_id"]: d for d in repo.avaliar_monotonia(self.conn, rw.work_id)[1]}
            caps = repo.captures_for_work(self.conn, rw.work_id)
            docs = {}
            if cache is not None:
                cache[chave] = (perdas, caps, docs)
        recentes: list[dict] = []
        for cap in caps:
            if cap["id"] == rw.capture_id or not cap.get("fetched_at") or cap["fetched_at"] <= rw.fetched_at:
                continue
            if cap.get("source_id") != rw.source_id or not (cap.get("candidato_ao_vivo") or cap["id"] in perdas):
                continue
            if cap["id"] not in docs:
                try:
                    self._authenticate_capture(cap["id"])
                    saved = repo.get_parsed_document(self.conn, cap["id"])
                    docs[cap["id"]] = (
                        document_from_dict(json.loads(saved["model_json"])) if saved and saved["model_json"] else None
                    )
                except (SourceUnavailable, ValueError, TypeError, KeyError):
                    docs[cap["id"]] = None
            doc = docs[cap["id"]]
            if cap["id"] in perdas:
                perdidos = perdas[cap["id"]]["perdidos"]
            else:
                canon = {(p.scope or "", p.path) for p in rw.document.provisions}
                perdidos = (
                    sorted(c[1] for c in canon - {(p.scope or "", p.path) for p in doc.provisions})[:20]
                    if doc is not None
                    else []
                )
            item = {
                "capture_id": cap["id"],
                "fetched_at": cap["fetched_at"],
                "source_id": cap["source_id"],
                "motivo": "PERDA_ESTRUTURAL" if perdidos else "CANDIDATA_NAO_CANONICA",
                **({"perdidos": perdidos} if perdidos else {}),
            }
            if path and doc is not None:
                outro = doc.provision(path)
                item["dispositivo"] = "ausente" if outro is None else (
                    "presente" if outro is not None and not outro.ambiguous else "redacao_divergente_ou_ambigua"
                )
            recentes.append(item)
        return recentes[:5]


    def _remissoes_dispositivo(self, rw, path, texto, *, truncado: bool = False,
                               integral: str | None = None) -> list[dict[str, Any]]:
        """A2 (IL.3-a): remissões expressas do texto EMITIDO; `resolvida` só com a prova positiva do alvo (identidade
        validada, captura íntegra com hash, rota/perfil admissível, caminho não ambíguo e sem bloqueador), para a obra
        própria e para a externa, e nunca consulta a rede. `integral` é o texto de que o emitido é o recorte: as notas
        editoriais são localizadas nele."""
        if not isinstance(texto, str) or not texto:
            return []
        from freoa_verifica import remissoes as _rem

        own = rw.work_key
        raiz = (path or "").split(".")[0]
        art = raiz if re.fullmatch(r"art\d+(?:-[A-Z])?", raiz) else None
        alvos: dict[tuple, Any] = {}
        prov = _find_provision(rw.document, path) if path else None
        notas = tuple(a.raw for r in (prov.redactions if prov else []) for a in r.annotations if a.raw)

        def existe(work, p: str) -> bool:
            chave = (work.kind, work.number, work.year)
            if chave == (own.kind, own.number, own.year):
                alvo = rw
            else:
                if chave not in alvos:
                    alvos[chave] = self._obra_local(work)
                alvo = alvos[chave]
            return alvo is not None and self._alvo_provado(alvo, work, p, externo=alvo is not rw)

        return _rem.remissoes(texto, own, existe, art, implicita="/" not in (path or ""), notas=notas,
                              truncado=truncado, integral=integral)

    def _obra_local(self, work: WorkKey):
        """Captura persistida da obra, sem rede e sem escolher entre candidatas (ambígua, ausente ou só em memória: None).
        A captura canônica do banco prevalece; o cache em memória só vale se for a captura persistida (com hash)."""
        if not work.year:
            return None
        try:
            hit = self._rebuild_from_db(work, _exact=True)
            if hit is None:
                hit = self._resolver.resolve(work)
            return hit if isinstance(hit, ResolvedWork) else None
        except Exception:  # noqa: BLE001  - fechado: sem conferência, a remissão não é resolvida
            return None

    def _rota_admitida(self, cid: str) -> bool:
        if cid != "normas_leg":
            return True
        if _revalidacao.em_manutencao_normas_leg():
            return True
        return not _revalidacao.escopo_restrito(self.home)

    def _rotas_admissiveis(self) -> set[tuple[str, str]]:
        return {(r["fonte"], r["perfil"]) for r in self._carregar_qualificacao_rotas()
                if isinstance(r, dict) and r.get("fonte") and r.get("perfil")}

    def _alvo_provado(self, alvo, work: WorkKey, path: str, *, externo: bool = False) -> bool:
        """Prova positiva de que `path` existe na obra `work` tal como capturada em `alvo`. Qualquer elo ausente é
        `False` (nunca "existe estruturalmente" como prova): identidade declarada e confirmada, captura recuperável com
        hash íntegro, rota/perfil previstos na matriz de rotas, dispositivo único e sem bloqueio de leitura."""
        try:
            if (not work.year or alvo.persisted_incomplete or alvo.quarantined or not alvo.capture_id
                    or not alvo.sha256):
                return False
            doc = alvo.document
            fonte = alvo.source_id or ("planalto" if doc.profile == "planalto" else None)
            if (fonte, doc.profile) not in self._rotas_admissiveis():
                return False
            cap = repo.get_capture(self.conn, alvo.capture_id)
            if not cap or cap["sha256"] != alvo.sha256:
                return False
            self._authenticate_capture(alvo.capture_id)  # bytes íntegros pelo hash
            if validate_identity(work, doc, alvo.work_date) is None:  # identidade não demonstrada
                return False
            prov = _find_provision(doc, path)
            if prov is None or prov.ambiguous or _reading_blockers(alvo, path):
                return False
            return True
        except (SourceUnavailable, IdentityMismatch, LookupError, ValueError, TypeError, AttributeError, OSError):
            return False

    def _obter_camara(self, rw, path, data, versao):
        self._revalidar_camara(rw)
        if motivo := _caput_nao_representado(rw, path):
            return {"status": "unknown", "reason_code": motivo, "motivo": motivo,
                    **({"alternativas": _alternativas_caput(path)}
                       if motivo == "caput_refere_se_ao_artigo" else {}),
                    "work_id": rw.work_id, "caminho": path, "versao": versao,
                    "texto": None, "texto_atual": None, "redacoes_anteriores": [],
                    "vigencia": {"status": "unknown", "reason_code": motivo,
                                 "regras": [], "flags": [], "intervalo": None},
                    "fundamento_temporal": None, "fontes_consultadas": rw.fontes_consultadas,
                    "evidencia": self._evidencia_dispositivo(rw)}
        out = self._resposta_dispositivo(rw, path, data)
        out.update(versao=versao, fontes_consultadas=rw.fontes_consultadas)
        out.setdefault("texto", None)
        out.setdefault("evidencia", self._evidencia_dispositivo(rw))
        prov = _find_provision(rw.document, path) if path else None
        if path and prov is None:
            out.update(status="unknown", reason_code="primeira_publicacao_do_dispositivo_nao_obtida"
                       if versao == "publicacao_original" else "dispositivo_nao_identificado")
        elif prov:
            issues = [i for i in rw.document.issues if i.blocking_scope == "document"]
            issues += _provision_blocking_issues(rw.document, path)
            if issues or prov.ambiguous:
                out.update(status="unknown", reason_code=issues[0].code if issues else "recorte_ambiguo",
                           texto=None, texto_atual=None, redacoes_anteriores=[],
                           vigencia={"status": "unknown", "reason_code": issues[0].code if issues else "recorte_ambiguo",
                                     "regras": [], "flags": [], "intervalo": None},
                           pendencias=[asdict(i) for i in issues])
            if red := _current_redaction(prov):
                out["evidencia"].update(path=path, span=list(red.span), parser_version=rw.document.parser_version)
                if not red.text.strip():
                    out.update(status="unknown", reason_code=_SEM_REDACAO_NORMATIVA, texto=None)
                out["anotacoes"] = [asdict(a) for a in _annotations_for_cut(rw, path)]
                for annotation in out["anotacoes"]:
                    annotation["links"] = [ref for block in rw.document.editorial_blocks
                        if block.kind == "nota_camara_links" and rw.document.text[block.span[0]:block.span[1]] == annotation["raw"]
                        for ref in json.loads(block.text)]
        if _camara_sem_historia(rw) and prov:
            vigencia = out.setdefault("vigencia", {})
            vigencia.update(status="unknown", intervalo=None, limites_inferidos=True,
                            needs_judgment=True)
            vigencia["flags"] = list(dict.fromkeys([
                *vigencia.get("flags", []), INICIO_ATUAL_NAO_DOCUMENTADO]))
            vigencia.setdefault("reason_code", INICIO_ATUAL_NAO_DOCUMENTADO)
            out["redacao_anterior_ausente_na_fonte"] = True
        if versao == "publicacao_original":
            out.setdefault("vigencia", {"regras": [], "flags": [], "intervalo": None}).update(
                status="unknown", reason_code="publicacao_nao_prova_aplicabilidade")
        self._material_historico_camara(out, rw, path, data)
        return out

    def _material_historico_camara(self, out, rw, path, data):
        """Material de referência, sem prova de completude e sem habilitar fundamento."""
        if not _historica(data) or rw.source_id != "camara_legin":
            return
        pending = []
        failures = []
        chain = []
        inv = next((json.loads(b.text) for b in rw.document.editorial_blocks if b.kind == "camara_inventario"), {})
        from freoa_verifica.connectors.camara_policy import validar_url
        kinds = {"lei": "lei", "leicom": "lei_complementar", "medpro": "medida_provisoria",
                 "declei": "decreto_lei", "decret": "decreto"}
        if not self._offline():
            con = self._get("camara_legin")
            try:
                candidate = con.resolve({"kind": rw.work_key.kind, "number": rw.work_key.number, "year": rw.work_key.year})
                try:
                    prior = self._selecionar_camara(rw.work_key, "publicacao_original", "camara_legin")
                except SourceUnavailable:
                    prior = None
                original_material = []
                if prior is None:
                    try:
                        resp = con.fetch(replace(candidate, metadata={**candidate.metadata, "versao": "publicacao_original"}))
                        original_material.append({"resposta": resp, "documento": con.parse(resp)})
                    except Unavailable as exc:
                        failures.append({"motivo": exc.reason, "categoria": exc.categoria, **exc.classificacao()})
                        pending.append({"motivo": "publicacao_original_indisponivel", "url": candidate.url})
                result = con.capturar_relacoes(candidate)
                con.validar_conjunto()
                pending.extend(result["pendencias"])
                failures.extend(result["indisponibilidades"])
                indexed = set()
                for material in original_material + result["materiais"]:
                    resp = material.get("resposta")
                    doc = material.get("documento")
                    if resp is None or doc is None or resp.sha256 in indexed:
                        continue
                    indexed.add(resp.sha256)
                    own_key, own_date = declared_identity(doc)
                    if own_key is None:
                        pending.append({"motivo": "identidade_alterador_nao_confirmada", "url": resp.url})
                        continue
                    self.indexar_obra(source_id="camara_legin", work_key=own_key, document=doc, body=resp.body,
                                      url=resp.final_url, fetched_at=resp.fetched_at, work_date=own_date,
                                      content_type=content_type_do_response(resp), label=doc.title, descoberta_camara=con)
                for page in con.paginas.values():
                    self._guardar_captura(page, "camara_legin")
            except AmbiguousCandidates:
                pending.append({"motivo": "identidade_da_pagina_de_relacoes_ambigua", "url": inv.get("pagina", {}).get("url")})
            except Unavailable as exc:
                failures.append({"motivo": exc.reason, "categoria": exc.categoria, **exc.classificacao()})
                pending.append({"motivo": "relacoes_indisponiveis", "url": inv.get("pagina", {}).get("url")})
        known = {}
        for r in inv.get("recursos", []):
            if not r.get("acao"):
                continue
            try:
                act = validar_url(r["url"])
            except ValueError:
                act = {}
            captured = None
            if act.get("familia") in kinds:
                cache_key = (act["familia"], act["numero"], act["ano"])
                if cache_key not in known:
                    try:
                        key = WorkKey("federal", kinds[act["familia"]], act["numero"], act["ano"])
                        known[cache_key] = self._selecionar_camara(key, "publicacao_original", "camara_legin")
                    except SourceUnavailable as exc:
                        known[cache_key] = None
                        if exc.reason != "versao_nao_capturada":
                            failures.append({"motivo": exc.reason, "categoria": None, "url": r["url"]})
                captured = known[cache_key]
            pub = {"data": None, "veiculo": None, "pagina": None}
            text, evidence = None, None
            if isinstance(captured, ResolvedWork):
                own_inv = next((json.loads(b.text) for b in captured.document.editorial_blocks if b.kind == "camara_inventario"), {})
                publication = next((v.get("publicacao") for v in own_inv.get("recursos", []) if v["recurso"] == "original"), None)
                if publication:
                    pub = {k: publication.get(k) for k in pub}
                text = captured.document.text
                evidence = self._evidencia_dispositivo(captured)
                if captured.quarantined:
                    pending.append({"motivo": "texto_alterador_com_impedimentos_de_parse", "url": r["url"]})
            # Datas desconhecidas não são substituídas pela assinatura ou pelo slug.
            if pub["data"] and pub["data"] > data:
                continue
            chain.append({"ato": {"especie": kinds.get(act.get("familia"), "nao_identificado"),
                                  "numero": act.get("numero"), "ano": act.get("ano"), "url": r["url"]},
                          "publicacao": pub,
                          "dispositivo_atingido": r.get("dispositivo_atingido"), "acao": r["acao"],
                          "texto": text, "evidencia": evidence, "ordem_na_fonte": r["ordem_na_fonte"]})
            if text is None:
                pending.append({"motivo": "publicacao_e_texto_do_alterador_nao_obtidos", "url": r["url"]})
            if pub["data"] is None:
                pending.append({"motivo": "pertinencia_ao_periodo_e_ordenacao_desconhecidas", "url": r["url"]})
        pending.append({"motivo": "completude_e_ordenacao_por_publicacao_nao_demonstradas", "url": inv.get("pagina", {}).get("url")})
        previous = None
        try:
            original = self._selecionar_camara(rw.work_key, "publicacao_original", "camara_legin")
        except SourceUnavailable as exc:
            original = None
            if exc.reason != "versao_nao_capturada":
                failures.append({"motivo": exc.reason, "categoria": None})
        pub = next((r.get("publicacao") for r in inv.get("recursos", []) if r["recurso"] == "original"), None)
        if isinstance(original, ResolvedWork) and pub and pub.get("data") and pub["data"] <= data:
            provision = _find_provision(original.document, path) if path else None
            if provision and not _reading_blockers(original, path, history=True):
                previous = {"data": pub["data"], "texto": provision.redactions[0].text,
                            "caminho": path, "evidencia": self._evidencia_dispositivo(original)}
                previous["evidencia"].update(path=path, span=list(provision.redactions[0].span),
                                             parser_version=original.document.parser_version)
        if previous is None:
            pending.append({"motivo": "versao_anterior_documentada_nao_identificada", "url": None})
        else:
            chain = [item for item in chain if item["publicacao"]["data"] is None
                     or item["publicacao"]["data"] >= previous["data"]]
        chain.sort(key=lambda item: (item["publicacao"]["data"] or "9999-99-99", str(item["ato"]["numero"]), item["ordem_na_fonte"]))
        dated = {}
        for item in chain:
            stamp = item["publicacao"]["data"]
            if stamp is not None:
                dated.setdefault(stamp, set()).add(item["ato"]["url"])
        for stamp, acts in dated.items():
            if len(acts) > 1:
                pending.append({"motivo": "empate_publicacao_sem_precedencia_normativa", "url": None})
        out.update(ultima_versao_oficial_anterior=previous, cadeia_alteracoes=chain,
                   cadeia_completa=False, pendencias_temporais=pending, fundamento_temporal=None)
        if failures:
            out["indisponibilidades_temporais"] = failures
        if "vigencia" in out or "status" in out:
            out.setdefault("vigencia", {}).update(status="unknown", reason_code="sem_versao_oficial_na_data")
        for dim in ("temporal", "text"):
            obj = out.get(dim)
            if isinstance(obj, dict) and (obj.get("reason_code") in {"sem_fundamento_do_periodo", "HISTORICO_ANTERIOR_AUSENTE"}
                                         or obj.get("status") in {"verified", "vigente_na_fonte"}):
                obj.update(status="unknown", reason_code="sem_versao_oficial_na_data")

    @_authenticated_output
    def historico_dispositivo(self, citacao: str) -> dict[str, Any]:
        """0100, seção 2: aceita URN LexML com fragmento e acrescenta `id_lexml`, `urn_lexml` e `resolucao_presumida`."""
        efetiva, caput_expresso = citacao, False
        if _classe_entrada_lexml(citacao) == "urn":
            convertida = _citacao_de_urn(citacao)
            if convertida is None:
                return {"status": "formato_invalido", "citacao": citacao, "motivo": _motivo_urn_recusada(citacao)}
            efetiva, caput_expresso = convertida
        out = self._historico_dispositivo(efetiva, urn=citacao if efetiva != citacao else None)
        if efetiva != citacao and "citacao" in out:
            out["citacao"] = citacao
        if isinstance(out, dict) and out.get("status") in {"encontrada", "unknown", "inexistente"}:
            cite = parse_one(efetiva)
            if cite is not None and cite.work is not None and cite.path:
                self._aditivos_lexml_da_citacao(out, cite.work, cite.path, com_ids=out["status"] != "inexistente")
                if caput_expresso and "resolucao_presumida" in out:
                    out["resolucao_presumida"] = False
        return out

    def _aditivos_lexml_da_citacao(self, out: dict[str, Any], work: WorkKey, path: str, *, com_ids: bool) -> None:
        try:
            rw = self._resolve(work, strict=True)
        except (SourceUnavailable, IdentityMismatch):
            return
        if isinstance(rw, ResolvedWork):
            _aditivos_lexml(out, rw, path, com_ids=com_ids)

    def _historico_dispositivo(self, citacao: str, *, urn: str | None = None) -> dict[str, Any]:
        cite = parse_one(citacao)
        if cite is None or cite.work is None or not cite.path:
            return {"status": "formato_invalido", "citacao": citacao}
        if (pend := self._so_conferencia(cite, citacao)) is not None:
            return pend
        try:
            resolved = self._resolve(cite.work, strict=True)
        except SourceUnavailable as exc:
            return {"status": "indisponivel", "motivo": exc.reason,
                    **({"fontes_consultadas": exc.fontes_consultadas} if exc.fontes_consultadas else {})}
        if resolved is None:
            return {"status": "inexistente"}
        if isinstance(resolved, list):
            return {"status": "ambigua"}
        if urn is not None and not _urn_da_obra_confere(urn, resolved):
            return {"status": "formato_invalido", "motivo": "urn_de_outra_obra"}
        if motivo := _caput_nao_representado(resolved, cite.path):
            return {"status": "unknown", "reason_code": motivo, "motivo": motivo,
                    **({"alternativas": _alternativas_caput(cite.path)}
                       if motivo == "caput_refere_se_ao_artigo" else {}),
                    "citacao": citacao, "caminho": cite.path, "work_id": resolved.work_id,
                    "linha_do_tempo": [], "eventos": [], "regras": [],
                    "needs_judgment": True, "fundamento_temporal": None,
                    "evidencia": self._evidencia_dispositivo(resolved)}
        prov = _find_provision(resolved.document, cite.path)
        if prov is None:
            return self._sem_dispositivo(resolved, cite.path)
        if codes := _reading_blockers(resolved, cite.path, history=True):
            return {"status": "unknown", "citacao": citacao, "caminho": cite.path,
                    "work_id": resolved.work_id, "linha_do_tempo": [], "regras": [],
                    "eventos": [asdict(a) for a in _annotations_for_cut(resolved, cite.path)],
                    "redacao_anterior_ausente_na_fonte": self._anterior_ausente(prov, resolved),
                    "limites_inferidos": True,
                    "flags": codes, "needs_judgment": True, "reason_code": codes[0],
                    "fundamento_temporal": None, "evidencia": self._evidencia_dispositivo(resolved)}
        from freoa_verifica.temporal import build_intervals

        dated, rules, needs_judgment, gflags = build_intervals(
            prov,
            work_date=resolved.work_date,
            amending_act_texts=resolved.amending_act_texts,
        )
        sit = situacao.carregar(self.conn, resolved, self.home)
        linha = []
        for d in dated:
            fim, fim_desc = d.end, d.end_unknown
            fl = list(d.flags)
            if fim is None and not fim_desc and sit is not None:  # C2 sobre o intervalo aberto
                if sit.situacao in ("revogada", "cancelada"):
                    if situacao._iso(sit.data_efeito) is not None:
                        fim = sit.data_efeito[:10]
                        fl.append(situacao.REVOGADO_NA_FONTE)
                    else:
                        fim_desc = True
                        fl += ["fim_desconhecido", situacao.DATA_DESCONHECIDA]
                elif sit.situacao == "ilegivel":
                    fl.append(situacao.INDISPONIVEL)
            linha.append(
                {
                    "redaction_id": d.redaction_id,
                    "inicio": d.start,
                    "fim": fim,
                    "fim_desconhecido": fim_desc,
                    "regra": d.rule,
                    "flags": fl,
                    "riscada": d.redaction.struck,
                    "trecho": _truncate(d.redaction.text, 160)[0],
                    "limites_inferidos": bool(d.redaction.annotations or fim is not None),
                    "fundamento_temporal": None,
                }
            )
        eventos = []
        for red in prov.redactions:
            for ann in red.annotations:
                eventos.append(
                    {
                        "kind": ann.kind,
                        "raw": ann.raw,
                        "act_ref": ann.act_ref,
                        "act_date": ann.act_date,
                    }
                )
        return {
            "status": "encontrada",
            "citacao": citacao,
            "caminho": cite.path,
            "work_id": resolved.work_id,
            "linha_do_tempo": linha,
            "eventos": eventos,
            "regras": rules,
            "flags": gflags,
            "needs_judgment": needs_judgment,
            "redacao_anterior_ausente_na_fonte": self._anterior_ausente(prov, resolved),
            "situacao_obra": situacao.resumo(sit),  # C2
        }

    @staticmethod
    def _anterior_ausente(prov: Provision, rw=None) -> bool:
        """A primeira redação conhecida já é 'Redação dada': a anterior não consta da fonte."""
        if rw is not None and _camara_sem_historia(rw):
            return True
        if not prov.redactions:
            return False
        first = min(prov.redactions, key=lambda r: r.order)
        return any(a.kind == "redacao_dada" for a in first.annotations)

    # ------------------------------------------------------------------
    # Verificação
    # ------------------------------------------------------------------

    def verificar_citacao(
        self,
        citacao: str,
        trecho: str | None = None,
        data: str | None = None,
        modo: str = "literal",
        proposicao: str | None = None,
    ) -> dict[str, Any]:
        """0100, seção 2: `citacao` aceita URN LexML com fragmento (lida como a citação em texto equivalente; URN
        inválida ou sem leitura exata segue como citação não reconhecida, nunca confirma) e a resposta acrescenta
        `id_lexml`, `urn_lexml` e `resolucao_presumida`, só aditivos, antes de gravar o recibo.
        A referência interna da citação extraída não faz parte da API pública (issue #76): ela só chega por
        `_REFERENCIA_DE_TEXTO`, que só `verificar_texto` preenche, e o privado a confere com a própria entrada."""
        ref = _REFERENCIA_DE_TEXTO.get()
        if ref is not None:
            _REFERENCIA_DE_TEXTO.set(None)  # uso único: chamada aninhada não herda a referência
        return self._verificar_citacao_com_referencia(
            citacao, trecho, data, modo, proposicao, _path=ref.path if ref else None, _cite=ref)

    def _verificar_citacao_com_referencia(
        self,
        citacao: str,
        trecho: str | None = None,
        data: str | None = None,
        modo: str = "literal",
        proposicao: str | None = None,
        *,
        _path: str | None,
        _cite: Citation | None,
    ) -> dict[str, Any]:
        """Corpo de `verificar_citacao`; só `verificar_texto` passa referência, e ela é a da própria entrada (#76)."""
        if _cite is not None and (_cite.raw != citacao or _path != _cite.path):
            raise ValueError("referência interna não pertence à citação de entrada")
        if _cite is None and _path is not None:
            raise ValueError("_path sem _cite")
        caput_expresso = False
        urn = citacao if _classe_entrada_lexml(citacao) == "urn" else None
        if urn is not None:
            convertida = _citacao_de_urn(urn)
            if convertida is None:
                # Nunca entregue uma URN inválida ao extrator de citações em prosa.
                out = _result_to_json(verificar("", resolver=self._resolver_adapter(), persistir=False))
                out["identity"]["reason_code"] = "formato_invalido"
                out.update(proposicao=proposicao, run_id=None, motivo=_motivo_urn_recusada(urn))
                return self._finalizar(out, None, urn, trecho, data, modo)
            citacao, caput_expresso = convertida
        return self._verificar_citacao(citacao, trecho, data, modo, proposicao, _path=_path, _cite=_cite,
                                      _urn=urn, _caput_expresso=caput_expresso)

    def _verificar_citacao(
        self,
        citacao: str,
        trecho: str | None = None,
        data: str | None = None,
        modo: str = "literal",
        proposicao: str | None = None,
        *,
        _path: str | None = None,
        _cite: Citation | None = None,
        _urn: str | None = None,
        _caput_expresso: bool = False,
    ) -> dict[str, Any]:
        citacao = _dispositivo_posposto(citacao)
        cite = parse_one(citacao)
        if _path is not None:
            cite = next((c for c in extract(citacao) if c.path == _path), None)
        if _cite is not None and cite is not None and cite.work is not None and (
                cite.work != _cite.work or (cite.path != _cite.path and not self._requer_conferencia(_cite))):
            raise _ReferenciaDivergente("extração isolada diverge da referência interna")
        if cite and cite.work is None and (cite.decision is not None or cite.kind == "processo") and _cite is None:
            return self._verificar_decisao_avulsa(cite, citacao, trecho, data, modo, proposicao)
        if cite and cite.work is not None:
            try:
                resolved = self._resolve(cite.work, requested_date(cite.raw), strict=True)
                if isinstance(resolved, ResolvedWork):
                    if _urn is not None and not _urn_da_obra_confere(_urn, resolved):
                        raise IdentityMismatch("IDENTIDADE_DIVERGENTE")
                    validate_identity(cite.work, resolved.document, requested_date(cite.raw), requested_text=cite.raw)
                    if resolved.capture_id:
                        self._authenticate_capture(resolved.capture_id)
            except (SourceUnavailable, IdentityMismatch) as exc:
                mismatch = isinstance(exc, IdentityMismatch)
                return self._finalizar({
                    "identity": {
                        "status": "not_found" if mismatch else "unavailable",
                        "reason_code": "IDENTIDADE_DIVERGENTE" if mismatch else exc.reason,
                        "evidence": ([{"fontes_consultadas": exc.fontes_consultadas}]  # experimental (0058)
                                     if not mismatch and exc.fontes_consultadas else []),
                    },
                    "text": {
                        "status": "not_assessed",
                        "reason_code": "FONTE_INDISPONIVEL",
                        "evidence": [],
                    },
                    "temporal": {
                        "status": "not_assessed",
                        "reason_code": "FONTE_INDISPONIVEL",
                        "evidence": [],
                    },
                    "support": {
                        "status": "not_assessed",
                        "reason_code": "SUPPORT_NOT_ASSESSED",
                        "evidence": [],
                    },
                    "proposicao": proposicao,
                    "run_id": None,
                    "citation": _citation_to_dict(cite),
                }, _cite or cite, citacao, trecho, data, modo, em_texto=_cite is not None, caput_expresso=_caput_expresso)
            if isinstance(resolved, ResolvedWork) and not resolved.capture_id:
                return self._finalizar({
                    "identity": {
                        "status": "unknown",
                        "reason_code": "SEM_EVIDENCIA_CAPTURADA",
                        "evidence": [],
                    },
                    "text": {
                        "status": "not_assessed" if trecho is None else "unknown",
                        "reason_code": "SEM_EVIDENCIA_CAPTURADA",
                        "evidence": [],
                    },
                    "temporal": {
                        "status": "unknown",
                        "reason_code": "SEM_EVIDENCIA_CAPTURADA",
                        "evidence": [],
                    },
                    "support": {
                        "status": "not_assessed",
                        "reason_code": "SUPPORT_NOT_ASSESSED",
                        "evidence": [],
                    },
                    "proposicao": proposicao,
                    "run_id": None,
                    "citation": _citation_to_dict(cite),
                }, _cite or cite, citacao, trecho, data, modo, em_texto=_cite is not None, caput_expresso=_caput_expresso)

        result = verificar(
            citacao,
            trecho=trecho,
            data=data,
            modo=modo,
            repo=None,
            resolver=self._resolver_adapter(),
            _path=_path,
            persistir=False,  # C4: só _finalizar grava o recibo
        )
        out = _result_to_json(result)
        out["proposicao"] = proposicao
        out["run_id"] = None
        return self._finalizar(out, _cite or cite, citacao, trecho, data, modo, em_texto=_cite is not None, caput_expresso=_caput_expresso)

    # Séries de numeração única: o número sozinho identifica o ato (decisão 0016, adendo).
    _SERIES_UNICAS = frozenset({("cmn", "resolucao"), ("bcb", "resolucao_bcb"), ("cvm", "resolucao"), ("cvm", "instrucao")})

    def _promover_sem_ano(self, cite: Citation) -> bool:
        """Norma de série única sem ano vira exata se o acervo tem exatamente uma obra com o número."""
        w = cite.work
        if "so_sem_ano" not in cite.flags or w is None or w.year or (w.authority, w.kind) not in self._SERIES_UNICAS:
            return False
        rows = self.conn.execute(
            "SELECT year FROM work WHERE authority=? AND kind=? AND number=?", (w.authority, w.kind, w.number)).fetchall()
        if len(rows) != 1 or not rows[0][0]:
            return False
        # Decisão 0031: a obra única precisa vir da fonte oficial da série, com identidade validada
        # (authority sem prefixo `invalidated:`, garantido pela consulta acima) e documento não quarentenado.
        fonte = "cvm_normas" if w.authority == "cvm" else "bcb"
        if not self.conn.execute(
                "SELECT 1 FROM work wk JOIN parsed_document pd ON pd.work_id=wk.id JOIN capture c ON c.id=pd.capture_id "
                "WHERE wk.authority=? AND wk.kind=? AND wk.number=? AND c.source_id=? AND pd.quarantined=0 LIMIT 1",
                (w.authority, w.kind, w.number, fonte)).fetchone():
            return False
        cite.work = WorkKey(w.authority, w.kind, w.number, int(rows[0][0]))
        cite.confidence = "exata"
        cite.flags = [f for f in cite.flags if f not in ("sem_ano", "so_sem_ano")] + ["numero_unico_no_acervo"]
        return True

    @staticmethod
    def _requer_conferencia(cite: Citation | None) -> bool:
        """Decisão 0016: extração provável ou referente alternativo nunca produz conclusão definitiva."""
        return cite is not None and (cite.confidence == "provavel" or "preferir_outro_referente" in cite.flags)

    @staticmethod
    def _bloco_conferencia(cite: Citation, evidencia=None, confronto=None) -> dict[str, Any]:
        return {
            "interpretacao_proposta": _citation_to_dict(cite),
            "interpretacao_preferida": (
                "dispositivo de outro referente" if "preferir_outro_referente" in cite.flags
                else "norma+dispositivo" if cite.path else "norma sem dispositivo"
            ),
            "alternativas": ["norma sem dispositivo", "dispositivo de outro referente"],
            "evidencia_disponivel": evidencia,
            "confronto_proposto": confronto,
        }

    def _so_conferencia(self, cite: Citation | None, citacao: str) -> dict[str, Any] | None:
        """Consumidores diretos (resolver/obter/histórico): associação provável não decide identidade nem vigência."""
        if cite is None or cite.work is None:
            return None
        self._promover_sem_ano(cite)
        if not self._requer_conferencia(cite):
            return None
        return {"status": "requer_conferencia", "citacao": citacao,
                "identity": {"status": "unknown", "reason_code": "ASSOCIACAO_REQUER_CONFERENCIA"},
                "conferencia": self._bloco_conferencia(cite)}

    def _decisao_bruta(self, cite: Citation, judgment_date=None) -> tuple[str, dict | None]:
        """Confirmação de decisão, súmula ou processo (status do acervo e evidência pelo construtor único)."""
        if cite.kind == "processo":
            status, evidencia = self._confirm_cnj(cite, judgment_date=judgment_date)
        else:
            status, evidencia = self._confirm_decision(cite.decision, judgment_date=judgment_date)
        return status, self._ev_captura(evidencia, court=getattr(cite.decision, "court", None))

    @staticmethod
    def _decisao_para_verificacao(cite: Citation, status: str, evidencia: dict | None, trecho, proposicao) -> dict[str, Any]:
        vetada = isinstance(evidencia, dict) and evidencia.get("motivo") == "OBTENCAO_EM_CAMINHO_VETADO"
        ident = {
            "encontrada": ("verified", "DECISAO_CONFIRMADA_NA_CAPTURA"),
            "processo_confirmado": ("verified", "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO"),
            "nao_confirmado_no_acervo": ("unknown", "OBTENCAO_EM_CAMINHO_VETADO" if vetada else "NAO_CONFIRMADO_NO_ACERVO"),
            "indisponivel": ("unavailable", "EVIDENCIA_INDISPONIVEL"),
        }.get(status, ("unknown", (evidencia.get("reason_code") if status == "unknown" and isinstance(evidencia, dict)
                                   and evidencia.get("reason_code") else str(status).upper())))
        evidencias = []
        if ident[0] == "verified" and evidencia:
            evidencias = list(evidencia.get("evidencias_do_processo") or [evidencia]) if isinstance(evidencia, dict) else [evidencia]
            if isinstance(evidencia, dict) and evidencia.get("prova_unicidade"):
                evidencias = [{**e, "prova_unicidade": evidencia["prova_unicidade"]} for e in evidencias]
            evidencias = [{k: v for k, v in e.items() if k != "evidencias_do_processo"} if isinstance(e, dict) else e
                          for e in evidencias]
        material = evidencia.get("julgados_locais") if isinstance(evidencia, dict) else None
        return {
            "identity": {"status": ident[0], "reason_code": ident[1],
                         "evidence": evidencias,
                         **({"julgados_locais": material} if isinstance(material, list) else {}),
                         **({"cobertura": evidencia.get("cobertura")} if isinstance(evidencia, dict) and "cobertura" in evidencia else {})},
            "text": {"status": "not_assessed",
                     "reason_code": "CONFRONTO_DE_DECISAO_NAO_REALIZADO" if trecho else "SEM_TRECHO", "evidence": []},
            "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO", "evidence": []},
            "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []},
            "proposicao": proposicao, "run_id": None, "citation": _citation_to_dict(cite),
        }

    def _verificar_decisao_avulsa(self, cite: Citation, citacao: str, trecho, data, modo, proposicao) -> dict[str, Any]:
        """Decisão ou súmula citada sozinha: mesma confirmação de `verificar_texto` (auditoria comparativa 1.2.0).
        Identidade confirmada só com documento oficial capturado; confronto textual de decisão não é feito."""
        status, evidencia = self._decisao_bruta(cite)
        out = self._decisao_para_verificacao(cite, status, evidencia, trecho, proposicao)
        return self._finalizar(out, cite, citacao, trecho, data, modo)

    def _finalizar(self, out: dict[str, Any], cite: Citation | None, citacao: str,
                   trecho: str | None, data: str | None, modo: str, *, gravar: bool = True, em_texto: bool = False,
                   caput_expresso: bool = False) -> dict[str, Any]:
        """C4 (decisão 0027): todos os rebaixamentos, nesta ordem, e só então o recibo."""
        if cite is not None and self._promover_sem_ano(cite):
            out["citation"] = _citation_to_dict(cite)
        # C1: negativa de dispositivo só com pode_negar.
        ident = out["identity"]
        if (ident.get("status") == "not_found" and ident.get("reason_code") == "DISPOSITIVO_INEXISTENTE"
                and cite is not None and cite.work is not None and cite.path):
            try:
                rw = self._resolve(cite.work, strict=True)
            except SourceUnavailable:
                rw = None
            motivo = pode_negar(rw if isinstance(rw, ResolvedWork) else None, cite.path)
            if motivo:
                ident.update(status="unavailable" if motivo == "COBERTURA" else "unknown", reason_code=motivo)
                if out["text"].get("status") == "not_found":
                    out["text"].update(status="unknown", reason_code=motivo)
        # C2: aplicar_situacao (única aplicação para verificar_citacao e verificar_texto)
        # só com a identidade da obra confirmada: divergente/indisponível não é mascarado pela situação
        if (cite is not None and cite.work is not None
                and out["identity"].get("status") not in ("not_found", "unavailable", "ambiguous")):
            try:
                rw = self._resolve(cite.work, strict=True)
            except (SourceUnavailable, IdentityMismatch):
                rw = None
            if isinstance(rw, ResolvedWork):
                out["temporal"] = situacao.aplicar_situacao_dict(
                    out["temporal"], situacao.carregar(self.conn, rw, self.home), data)
        # Confiança de extração (decisão 0016): provável ou referente alternativo nunca é definitivo.
        if (self._requer_conferencia(cite)
                # citação avulsa de formato inválido mantém o veredito; em texto, provável sempre pede conferência
                and (em_texto or out["identity"].get("reason_code") not in {"formato_invalido", "CITACAO_NAO_RECONHECIDA"})):
            confronto = json.loads(json.dumps({k: out.get(k) for k in ("identity", "text", "temporal")}))
            evidencia = (confronto["identity"].get("evidence") or [None])[0]
            out["conferencia"] = self._bloco_conferencia(cite, evidencia, confronto)
            out["identity"] = {"status": "unknown", "reason_code": "ASSOCIACAO_REQUER_CONFERENCIA"}
            out["text"] = {"status": "not_assessed", "reason_code": "ASSOCIACAO_REQUER_CONFERENCIA"}
            out["temporal"] = {"status": "unknown", "reason_code": "ASSOCIACAO_REQUER_CONFERENCIA"}
        # C1 (0075, §2, itens 1, 5 e 6): guarda histórica na saída, defesa em profundidade da guarda da situação.
        _guarda_historica(out, data)
        if (cite is not None and cite.work is not None and _historica(data)
                and out["identity"].get("status") in {"verified", "unknown"}):
            try:
                material_rw = self._resolve(cite.work, strict=True)
            except (SourceUnavailable, IdentityMismatch):
                material_rw = None
            if (isinstance(material_rw, ResolvedWork)
                    and not _caput_nao_representado(material_rw, cite.path)) and (
                out["identity"].get("status") == "verified" or
                out["identity"].get("reason_code") in _reading_blockers(material_rw, cite.path)
            ):
                self._material_historico_camara(out, material_rw, cite.path, data)
        # Nunca verified sem capture_id correspondente.
        for dim_name in ("identity", "text", "temporal"):
            dim = out.get(dim_name) or {}
            if dim.get("status") != "verified":
                continue
            evid = dim.get("evidence") or []
            # confirmação de decisão exige a tripla completa (url, sha256 e capture_id): sem ela o registro não teria compromisso
            exige_tripla = dim_name == "identity" and dim.get("reason_code") in _CONFIRMACOES_DE_DECISAO
            evid_ok = [isinstance(e, dict) and bool(e.get("capture_id")) and (not exige_tripla or bool(e.get("sha256") and e.get("url")))
                       for e in evid]
            # Confirmação de decisão: lista não vazia e tripla completa em TODAS as evidências (uma completa não mascara
            # uma incompleta, que o persistidor descartaria). Compromissos distintos por julgado não se exige.
            if not ((evid_ok and all(evid_ok)) if exige_tripla else any(evid_ok)):
                dim["status"] = "unknown"
                dim["reason_code"] = "SEM_EVIDENCIA_CAPTURADA"
                out[dim_name] = dim
        # Autenticação da evidência.
        for dim_name in ("identity", "text", "temporal"):
            dim = out.get(dim_name) or {}
            if dim.get("status") == "verified":
                try:
                    for ev in dim.get("evidence", []):
                        if ev.get("capture_id"):
                            self._authenticate_capture(ev["capture_id"])
                            cap = repo.get_capture(self.conn, ev["capture_id"])
                            if ev.get("sha256") != cap["sha256"]:
                                raise SourceUnavailable("EVIDENCIA_CORROMPIDA")
                except SourceUnavailable as exc:
                    dim.update(status="unavailable", reason_code=exc.reason)
        # support permanece not_assessed
        out["support"] = {
            "status": "not_assessed",
            "reason_code": out.get("support", {}).get("reason_code") or "SUPPORT_NOT_ASSESSED",
            "evidence": out.get("support", {}).get("evidence") or [],
        }
        # Recalcular acervo_ate nas evidências emitidas caso seja Planalto
        corte_planalto = self._acervo_ate_planalto()
        for dim_name in ("identity", "text", "temporal", "support"):
            for ev in (out.get(dim_name) or {}).get("evidence") or []:
                if isinstance(ev, dict) and (ev.get("acervo_ate") is not None or (ev.get("url") or "").startswith("https://www.planalto.gov.br")):
                    ev["acervo_ate"] = corte_planalto
        # C4: campos aditivos no ponto único, depois de TODOS os rebaixamentos (inclusive ausência de captura e falha de
        # autenticação) e imediatamente antes da persistência e da emissão.
        if (cite is not None and cite.path
                and out["identity"].get("reason_code") == "caput_refere_se_ao_artigo"):
            out["alternativas"] = _alternativas_caput(cite.path)
        _normalizar_aditivos(out)
        # 0100: a leitura, inclusive negativa, integra o recibo novo.
        cit = out.get("citation")
        ident = out["identity"]
        if (isinstance(cit, dict) and cit.get("path") and isinstance(cit.get("work"), dict)
                and "conferencia" not in out and (
                    ident.get("status") not in {"not_found", "unavailable", "ambiguous"}
                    or ident.get("reason_code") == "DISPOSITIVO_INEXISTENTE")):
            work = WorkKey(**cit["work"])
            self._aditivos_lexml_da_citacao(out, work, cit["path"], com_ids=ident.get("status") != "not_found")
            if caput_expresso and "resolucao_presumida" in out:
                out["resolucao_presumida"] = False
        if out.get("resolucao_presumida") and trecho and cite and cite.work and cite.path:
            self._aplicar_d4(out, cite, trecho, data, modo)
            _normalizar_aditivos(out)
        # XXXX: última atribuição antes do recibo, após situação, identidade e D4.
        # O resolver em memória não adquire nada; o cotejo só relê o blob local.
        if cite is not None and cite.work is not None and cite.path:
            from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
            rw_cotejo = self._resolver.resolve(cite.work)
            if isinstance(rw_cotejo, ResolvedWork):
                recibo = out.get("concordancia")
                if recibo is None or (data is None and "temporal" not in recibo.get("vetos", [])):
                    from freoa_verifica.verify import combinar_recibos_concordancia
                    atualizado = recibo_concordancia(
                        rw_cotejo, cite.path, out["temporal"], conn=self.conn, home=self.home, data=data)
                    aplicar_veto_concordancia(out, atualizado)
                    recibo = combinar_recibos_concordancia(recibo, atualizado)
                aplicar_veto_concordancia(out, recibo)
        if gravar:
            if self._read_only:
                out["registro"] = {"gravado": False, "motivo": "somente_leitura"}  # C11: modo declarado
            else:
                recibo = {k: v for k, v in out.items() if k not in ("run_id", "proposicao")}
                out["run_id"] = persistir_resultado(self.conn, citacao, trecho, data, modo, recibo)
        return out

    def _aplicar_d4(self, out: dict[str, Any], cite: Citation, trecho: str,
                    data: str | None, modo: str) -> None:
        """0100 §3.3: confronto exato, limitado aos filhos homólogos do mesmo artigo."""
        from freoa_verifica.textcmp import compare

        path = (out.get("citation") or {}).get("path") or cite.path
        artigo, _, filho = path.partition(".")
        if not filho.startswith(("inc", "ali-", "item")):
            return
        try:
            rw = self._resolve(cite.work, strict=True)
            if not isinstance(rw, ResolvedWork) or not rw.capture_id:
                return
            self._authenticate_capture(rw.capture_id)
        except (SourceUnavailable, IdentityMismatch):
            return

        def confere(prov):
            if prov is None or _reading_blockers(rw, prov.path):
                return False
            temporal = _temporal_select(rw, prov, data, work_date=rw.work_date,
                                        amending_act_texts=rw.amending_act_texts, fetched_at=rw.fetched_at)
            red = _redaction_by_id(prov, temporal.redaction_id) if temporal.redaction_id else None
            if red is None:
                return False
            return compare(trecho, red.text, modo, exact_only=True).status == "match"

        caput = _find_provision(rw.document, path)
        if confere(caput):
            return
        padrao = re.compile(re.escape(artigo) + r"\.par(?:unico|[1-9][0-9]*(?:-[A-Z])?)\." + re.escape(filho))
        candidatos = [p for p in rw.document.provisions if padrao.fullmatch(p.path) and confere(p)]
        if not candidatos:
            return
        if caput is not None:
            candidatos.insert(0, caput)
        motivo = "INCISO_DO_CAPUT_OU_DE_PARAGRAFO"
        out["identity"] = {"status": "ambiguous", "reason_code": motivo, "evidence": []}
        out["text"] = {"status": "not_assessed", "reason_code": motivo, "evidence": []}
        out["temporal"] = {"status": "unknown", "reason_code": motivo, "evidence": []}
        out["candidatos_dispositivo"] = [{"caminho": p.path, "id_lexml": _ids_lexml(rw, p.path)[0]}
                                         for p in candidatos]

    def _authenticate_capture(self, capture_id):
        cap = repo.get_capture(self.conn, capture_id)
        if not cap or not cap["sha256"] or self._recibo_vetado(capture_id):
            # 0106: ponto único de autenticação de toda saída; recibo marcado (obtido em `/api/`) é evidência ausente
            raise SourceUnavailable("EVIDENCIA_AUSENTE")
        try:
            if cap["modalidade_acesso"] == "navegador_automatizado":
                repo.conferir_recibo_navegador(cap)
            blobs.authenticate_blob(cap["sha256"], home=self.home)
        except FileNotFoundError:
            raise SourceUnavailable("EVIDENCIA_AUSENTE")
        except (blobs.BlobCorruption, ValueError, TypeError, KeyError, OSError):
            raise SourceUnavailable("EVIDENCIA_CORROMPIDA")

    def _rebaixar_busca(self, item: dict[str, Any]) -> dict[str, Any]:
        """Item indexado com evidência inválida vira candidato de metadados; a busca não cai por ele."""
        if item.get("nao_indexado"):
            return item
        try:
            self._authenticate_output(item)
            return item
        except SourceUnavailable as exc:
            for k in ("vigencia", "work_id", "identity", "text", "temporal"):
                item.pop(k, None)
            item.update(capture_id=None, nao_indexado=True, motivo=exc.reason)
            return item

    def _authenticate_output(self, value):
        if isinstance(value, list):
            for item in value:
                self._authenticate_output(item)
        elif isinstance(value, dict):
            if (value.get("status") == "indisponivel" and value.get("motivo") == "recibo_assistido_invalido"
                    and set(value) == {"status", "capture_id", "motivo"}):
                return  # recusa ja conferida por obter_evidencia; preservar contrato sem emitir texto
            if value.get("nao_indexado"):  # candidato de metadados: não afirma identidade/texto/vigência
                return
            capture = value.get("capture_id")
            if capture:
                self._authenticate_capture(capture)
            work_id = value.get("work_id")
            if ("capture_id" in value and not capture and not work_id
                    and (value.get("trecho") or value.get("ementa") or value.get("texto")
                         or value.get("obra") or value.get("titulo"))):
                raise SourceUnavailable("EVIDENCIA_AUSENTE")
            if work_id:
                caps = repo.captures_for_work(self.conn, work_id)
                if not caps:
                    raise SourceUnavailable("EVIDENCIA_AUSENTE")
                self._authenticate_capture(caps[0]["id"])
            for child in value.values():
                if isinstance(child, (list, dict)):
                    self._authenticate_output(child)

    def _resolver_adapter(self):
        outer = self

        class _Adapter:
            def resolve(self, work: WorkKey):
                resolved = outer._resolve(work, strict=True)
                corte = outer._acervo_ate_planalto()
                for item in resolved if isinstance(resolved, list) else [resolved]:
                    if isinstance(item, ResolvedWork) and item.capture_id:
                        outer._authenticate_capture(item.capture_id)
                        if item.source_id == "planalto" or (item.source_id is None and (item.work_key.authority == "federal" or item.document.profile == "planalto")):
                            item.acervo_ate = corte
                return resolved

        return _Adapter()

    def verificar_texto(self, texto: str, data: str | None = None) -> dict[str, Any]:
        """Extrai todas as citações e verifica identidade (+ trecho entre aspas)."""
        if len(texto) > 100_000:
            return {
                "status": "erro",
                "motivo": "texto_excede_limite",
                "limite": 100_000,
                "texto_tamanho": len(texto),
                "citacoes": [],
                "total": 0,
                "data": data,
            }
        cites = extract(texto)
        total_detectado = len(cites)
        truncado = total_detectado > 200  # A8: nunca cortar calado
        if truncado:
            cites = cites[:200]
        resultados: list[dict[str, Any]] = []
        for cite in cites:
            status = "formato_invalido"
            evidencia: dict[str, Any] | None = None
            verif: dict[str, Any] | None = None
            next_start = min([c.span[0] for c in cites if c.span[0] >= cite.span[1]] or [len(texto)])
            trecho = self._trecho_apos_aspas(texto[:next_start], cite.span[1])
            if cite.kind == "processo" or (cite.work is None and cite.decision is not None):
                # C11: processo, decisão e súmula passam pelo mesmo caminho de registro das verificações avulsas
                # (recibo recuperável ou modo somente leitura declarado), com o contexto da data de julgamento do texto.
                status, evidencia = self._decisao_bruta(
                    cite, judgment_date=self._decision_context_date(texto[cite.span[1]:cite.span[1]+240]))
                verif = self._finalizar(self._decisao_para_verificacao(cite, status, evidencia, trecho, None),
                                        cite, cite.raw, trecho, data, "literal", em_texto=True)
                if verif["identity"].get("status") != "verified" and status in ("encontrada", "processo_confirmado"):
                    status = "indisponivel"  # a autenticação da evidência rebaixou a identidade
            elif cite.work is None and cite.decision is None:
                status = "formato_invalido"
            else:
                token_ref = _REFERENCIA_DE_TEXTO.set(cite)
                try:
                    verif = self.verificar_citacao(cite.raw, trecho=trecho, data=data, modo="literal")
                except _ReferenciaDivergente:
                    verif = self._finalizar({
                        "identity": {"status": "unknown", "reason_code": "REFERENCIA_DIVERGENTE", "evidence": []},
                        "text": {"status": "not_assessed", "reason_code": "REFERENCIA_DIVERGENTE", "evidence": []},
                        "temporal": {"status": "not_assessed", "reason_code": "REFERENCIA_DIVERGENTE", "evidence": []},
                        "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED"},
                        "proposicao": None, "run_id": None, "citation": None,
                        **({"conferencia": self._bloco_conferencia(cite)} if self._requer_conferencia(cite) else {}),
                    }, None, cite.raw, trecho, data, "literal", em_texto=True)
                finally:
                    _REFERENCIA_DE_TEXTO.reset(token_ref)
                identity = verif.get("identity", {})
                status = {"verified":"encontrada", "ambiguous":"ambigua", "unavailable":"indisponivel", "unknown":"indisponivel"}.get(identity.get("status"), "indisponivel")
                if identity.get("reason_code") in {"formato_invalido", "CITACAO_NAO_RECONHECIDA"}:
                    status = "formato_invalido"
                elif identity.get("status") == "not_found":
                    # Ausência no acervo ou identidade divergente não são negativa oficial.
                    evidence = identity.get("evidence") or []
                    negative = identity.get("reason_code") in {"DISPOSITIVO_INEXISTENTE", "NEGATIVA_OFICIAL"}
                    if any((verif.get(dim) or {}).get("reason_code") == "DOCUMENTO_QUARENTENADO" for dim in ("text", "temporal")):
                        negative = False
                    if negative and any(e.get("capture_id") and e.get("sha256") and e.get("url") for e in evidence):
                        try:
                            for ev in evidence:
                                if ev.get("capture_id"):
                                    self._authenticate_capture(ev["capture_id"])
                                    cap = repo.get_capture(self.conn, ev["capture_id"])
                                    if ev.get("sha256") != cap["sha256"]:
                                        raise SourceUnavailable("EVIDENCIA_CORROMPIDA")
                            status = "inexistente"
                        except SourceUnavailable:
                            status = "indisponivel"
                evidence = identity.get("evidence") or []
                evidencia = evidence[0] if evidence else None
            if cite.confidence == "provavel":
                status = "requer_conferencia"  # verif já foi rebaixada em _finalizar
                evidencia = (verif or {}).get("conferencia", {}).get("evidencia_disponivel")
            resultados.append(
                {
                    "citacao": cite.raw,
                    "span": list(cite.span),
                    "kind": cite.kind,
                    "confidence": cite.confidence,
                    "conferencia": verif.get("conferencia") if verif else None,
                    "caminho": cite.path,
                    "status": status,
                    "identity": verif.get("identity") if verif else {"status": status},
                    "text": verif.get("text") if verif else {"status": "not_assessed", "reason_code": "TRECHO_NAO_ASSOCIADO" if trecho is None else "SEM_CONFRONTO"},
                    "aspas_nao_associadas": trecho is None and any(ch in texto[cite.span[1]:next_start] for ch in ('"', "'", '“', '«', '‘')),
                    "trecho_conferido": trecho,
                    "verificacao": verif,
                    **{k: verif[k] for k in ("id_lexml", "urn_lexml", "resolucao_presumida", "candidatos_dispositivo")
                       if verif is not None and k in verif},
                    "fundamento_temporal": None,
                    "correspondencia_textual": (verif or {}).get("correspondencia_textual"),
                    "ultima_versao_oficial_anterior": (verif or {}).get("ultima_versao_oficial_anterior"),
                    "cadeia_alteracoes": (verif or {}).get("cadeia_alteracoes", []),
                    "cadeia_completa": (verif or {}).get("cadeia_completa", False),
                    "pendencias_temporais": (verif or {}).get("pendencias_temporais", []),
                    "evidencia": evidencia,
                    "parseada": _citation_to_dict(cite),
                }
            )
        return {
            "texto_tamanho": len(texto),
            "citacoes": resultados,
            "total": len(resultados),
            "total_detectado": total_detectado,
            "total_processado": len(cites),
            "truncado": truncado,
            "referencias_nao_resolvidas": _remissoes_anaforicas(texto),
            "data": data,
        }

    def _decision_evidence(self, key, judgment_date=None) -> tuple[str, dict | None]:
        status, evidence, _ = self._decision_evidence_rows(key, judgment_date)
        return status, evidence

    def _decisoes_do_identificador(self, key):
        """Decisões locais do identificador (classe, ano e órgão conferidos), separadas em (permitidas, vetadas)."""
        rows = self.conn.execute(
            "SELECT * FROM decision WHERE court=? AND identity_status='confirmed' "
            "AND (official_id=? OR UPPER(REPLACE(REPLACE(number,'.',''),' ',''))=?)",
            (key.court.upper(), key.number, key.number.replace(".","").replace(" ","").upper()),
        ).fetchall()
        # Classe comparada sem acento e sem caixa ("Sumula" casa "Súmula"); coincidência de identificador
        # não supera classe gravada divergente (auditoria 1.2.0).
        rows = [r for r in rows if _classe_compativel(r, key)]
        if key.year:
            # ano só da data válida; data ausente ou inválida não estabelece ano (nem a leitura crua do prefixo)
            rows = [r for r in rows if (data_iso_valida(r["judgment_date"]) or "")[:4] == str(key.year)]
        if key.organ:
            rows = [r for r in rows if self._organ_key(r["organ"]) == self._organ_key(key.organ)]
        vetadas = [r for r in rows if self._decisao_vetada(r["id"])]  # 0106: ausentes antes de qualquer conferência
        return [r for r in rows if r not in vetadas], vetadas

    def _excedentes_unicidade(self, key, selecionadas):
        """L menos S (XXXX): só nega unicidade; nunca seleciona evidência. UF não exclui de L."""
        from .citation import _DECISION_CLASSES, classe_chave

        if not self._exige_prova_unicidade(key, None):
            return []
        ids = {r["id"] for r in selecionadas}
        numero = key.number or ""
        digitos = re.sub(r"\D", "", numero).lstrip("0")
        letras = "".join(c for c in numero.casefold() if c.isalpha())
        extras = []
        for r in self.conn.execute("SELECT * FROM decision WHERE court=? AND identity_status='confirmed'",
                                   (key.court.upper(),)):
            if r["id"] in ids:
                continue
            if r["official_id"] != key.number:
                gravado = r["number"] or ""
                if not re.search(r"\d", gravado) or re.sub(r"\D", "", gravado).lstrip("0") != digitos:
                    continue
                letras_gravadas = "".join(c for c in gravado.casefold() if c.isalpha())
                if letras and letras_gravadas and letras != letras_gravadas:
                    continue
            classe = r["class"] or ""
            if re.fullmatch(_DECISION_CLASSES, classe, re.I) and classe_chave(classe) != classe_chave(key.class_):
                continue
            data = data_iso_valida(r["judgment_date"])
            if key.year and data and data[:4] != str(key.year):
                continue
            if key.organ and r["organ"] and self._organ_key(r["organ"]) != self._organ_key(key.organ):
                continue
            extras.append(r)
        return extras

    def _decision_evidence_rows(self, key, judgment_date=None):
        rows, vetadas = self._decisoes_do_identificador(key)
        permitidos = [r["official_id"] for r in rows if data_iso_valida(r["judgment_date"])]  # antes dos filtros de UF e data: individualizados por data VÁLIDA de captura permitida; sem data (ou inválida) não individualiza
        uf_nao_conferida = False
        if key.uf:
            # UF divergente exclui; UF ausente no registro (espelhos do STJ não a trazem) não exclui, mas é declarada.
            rows = [r for r in rows if not r["uf"] or r["uf"].upper() == key.uf.upper()]
            uf_nao_conferida = any(not r["uf"] for r in rows)
        if judgment_date:
            rows = [r for r in rows if data_iso_valida(r["judgment_date"]) == judgment_date]
        if not rows:
            return "nao_confirmado_no_acervo", {**self._decision_coverage(key.court),
                                                **({"motivo": "OBTENCAO_EM_CAMINHO_VETADO"} if vetadas else {})}, []
        if judgment_date and len(rows) == 1 and self._exige_prova_unicidade(key, None):
            # XXXX: a data só individualiza se nenhum excedente de L tem data igual ou indeterminável.
            # Inclui vetados e UF divergente, sem expor o vetado; conserva também a checagem do índice (0106 × 0112).
            colide = any(not data_iso_valida(v["judgment_date"]) or data_iso_valida(v["judgment_date"]) == judgment_date
                         for v in self._excedentes_unicidade(key, rows))
            colide = colide or self._colide_no_indice(key, judgment_date, permitidos)
            if colide:
                return "unknown", {"reason_code": "UNICIDADE_NAO_DEMONSTRADA", "motivo": "julgado_vetado_nao_distinguivel_pela_data",
                                   "julgados_locais": self._julgados_locais(rows),
                                   "escopo": "acervo local; unicidade do julgado não demonstrada"}, rows
        multiple = len(rows) > 1
        # Confirmação múltipla anexa a evidência de TODOS os julgados (decisão 0112): a de um só (`rows[0]`)
        # ancoraria o processo num julgado arbitrário.
        evs = []
        for row in (rows if multiple else rows[:1]):
            doc = self.conn.execute(
                "SELECT dd.*, c.url, c.fetched_at, c.sha256 AS capture_sha FROM decision_document dd "
                "JOIN capture c ON c.id=dd.capture_id WHERE dd.decision_id=? "
                "ORDER BY dd.created_at DESC LIMIT 1", (row["id"],),
            ).fetchone()
            if not doc or not doc["sha256"] or not doc["text"]:
                return "indisponivel", None, rows
            try:
                blobs.get_blob(doc["capture_sha"], home=self.home)
                if hashlib.sha256(doc["text"].encode("utf-8")).hexdigest() != doc["sha256"]:
                    return "indisponivel", None, rows
            except (OSError, ValueError, blobs.BlobError):
                return "indisponivel", None, rows
            evs.append(self._ev_captura({
                "capture_id": doc["capture_id"], "sha256": doc["capture_sha"], "url": doc["url"],
                "fetched_at": doc["fetched_at"],
                **({"uf_citada_nao_conferida": key.uf.upper()} if uf_nao_conferida else {})}, court=row["court"]))
        ev = dict(evs[0])
        if multiple:
            ev["evidencias_do_processo"] = evs
        return ("processo_confirmado" if multiple else "encontrada"), ev, rows

    def _ev_captura(self, ev: dict | None, *, court: str | None = None) -> dict | None:
        """C6: evidência de decisão/processo pelo construtor único, com a procedência persistida da captura."""
        if not isinstance(ev, dict) or not ev.get("capture_id"):
            return ev
        cap = self.conn.execute("SELECT source_id, procedencia FROM capture WHERE id=?", (ev["capture_id"],)).fetchone()
        planalto = bool(cap and cap["source_id"] == "planalto")
        ev.update(campos_evidencia(
            ev["capture_id"], ev.get("sha256"), ev.get("url"), ev.get("fetched_at"),
            esfera=_inferir_esfera(WorkKey(court.lower(), "", "", 0)) if court else "nao_identificado",
            procedencia=cap["procedencia"] if cap else None,
            acervo_ate=self._acervo_ate_planalto() if planalto else None,
        ))
        return ev

    @staticmethod
    def _decision_context_date(text):
        m = re.search(r'(?:\bj\.|julgad[oa]\s+em|sess[aã]o\s+de|reuni[aã]o\s+de)\s*(\d{1,2})[/.](\d{1,2})[/.](\d{4})',text,re.I)
        if not m:
            return None
        try:
            return datetime(int(m[3]),int(m[2]),int(m[1])).date().isoformat()
        except ValueError:
            return None

    @staticmethod
    def _organ_key(value):
        import unicodedata
        value = ''.join(c for c in unicodedata.normalize('NFKD', value or '') if not unicodedata.combining(c))
        value = re.sub(r'[^a-z0-9]', '', value.lower()).replace('primeira', '1').replace('segunda', '2')
        return re.sub(r'^([12])a(?=camara)',r'\1',value)

    def _decision_coverage(self, court):
        rows = self.conn.execute("SELECT MIN(d.judgment_date), MAX(d.judgment_date), GROUP_CONCAT(DISTINCT d.organ), COUNT(*) FROM decision d "  # noqa: S608 (NAO_VETADO é constante)
            "WHERE d.court=? AND " + repo.NAO_VETADO, (court.upper(),)).fetchone()
        return {'cobertura': {'desde':rows[0], 'ate':rows[1], 'orgaos':rows[2], 'registros':rows[3], 'escopo':'acervo local; ausência não demonstra inexistência'}}

    # ---- unicidade do julgado (decisão 0112) -------------------------------------------------------------------
    @staticmethod
    def _exige_prova_unicidade(key, judgment_date=None) -> bool:
        """A chave citada individualiza o julgado? Sem data, PAS da CVM, acórdão do TCU sem colegiado e classe e
        número do STJ não individualizam (o mesmo identificador tem mais de um julgado). Súmula e tema, sim."""
        if judgment_date:
            return False
        court = (key.court or "").lower()
        if court not in ("cvm", "tcu", "stj"):
            return False
        cls = _classe_norm(key.class_)
        if cls.startswith(("sumula", "tema")):
            return False
        return not (court == "tcu" and key.organ)

    def _chave_prova(self, key) -> str:
        num = re.sub(r"[^a-z0-9]", "", (key.number or "").lower())
        return ":".join(["prova_unicidade", (key.court or "").lower(), _classe_norm(key.class_), num,
                         (key.uf or "").upper(), str(key.year or ""), self._organ_key(key.organ) if key.organ else ""])

    def _ler_prova_unicidade(self, key, row) -> dict | None:
        chave = self._chave_prova(key) + "@"
        r = self.conn.execute("SELECT value FROM meta WHERE substr(key, 1, ?) = ? ORDER BY key DESC LIMIT 1",
                              (len(chave), chave)).fetchone()
        if not r:
            return None
        try:
            prova = json.loads(r[0])
        except (TypeError, ValueError):
            return None
        # A prova vale só para o julgado que ela listou, e só enquanto ele é o único registro local.
        if not isinstance(prova, dict) or prova.get("total") != 1 or prova.get("official_id") != row["official_id"]:
            return None
        return prova

    def _indice_local_compativel(self, key, row) -> bool:
        """STJ: o índice local (sem rede) lista, completo e sem espelho oculto por veto, só o julgado `row`? Outro
        tribunal não tem índice local: nada a conferir. Índice ausente: nada conhecido; ilegível: não é compatível."""
        if (key.court or "").lower() != "stj":
            return True
        try:
            connector = self._get("stj")
            if not hasattr(connector, "conferir_indice"):
                return True
            lst = connector.conferir_indice({"classe": key.class_, "numero": key.number, "uf": key.uf})
        except Unavailable as exc:
            return exc.reason == "stj_indice_local_ausente"  # sem índice não há multiplicidade conhecida
        except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError):
            return False  # índice presente que não se consegue conferir
        return lst.get("completa") is True and lst.get("acertos") == [row["official_id"]]

    def _colide_no_indice(self, key, judgment_date, ignorar) -> bool:
        """STJ: o índice local tem espelho oculto por veto, de outro documento que não tenha decisão permitida local com data válida (`ignorar`), indistinguível pela data? Índice ausente:
        nada conhecido; ilegível: não se pode afirmar a individualização (colide)."""
        if (key.court or "").lower() != "stj":
            return False
        try:
            connector = self._get("stj")
            if not hasattr(connector, "colide_oculto"):
                return False
            return bool(connector.colide_oculto({"classe": key.class_, "numero": key.number, "uf": key.uf},
                                                judgment_date, ignorar))
        except Unavailable as exc:
            return exc.reason != "stj_indice_local_ausente"
        except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError):
            return True

    def _gravar_prova_unicidade(self, key, row, fonte: str, escopo: str | None = None) -> dict:
        """Só acréscimo: cada prova fica guardada com a data, e a leitura usa a mais recente."""
        prova = {"confirmada_em": datetime.now(timezone.utc).isoformat(timespec="microseconds"), "fonte": fonte,
                 "total": 1, "official_id": row["official_id"],
                 "escopo": escopo or "listagem completa da fonte pelo identificador citado, na data indicada"}
        self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)",
                          (f"{self._chave_prova(key)}@{prova['confirmada_em']}",
                           json.dumps(prova, ensure_ascii=False, sort_keys=True)))
        self.conn.commit()
        return prova

    def _julgados_locais(self, rows) -> list[dict]:
        """Material do `unknown`: os julgados locais do identificador, sem recibo (nenhum sustenta a identidade)."""
        out = []
        for r in rows:
            doc = self.conn.execute(
                "SELECT c.url FROM decision_document dd JOIN capture c ON c.id=dd.capture_id WHERE dd.decision_id=? "
                "ORDER BY dd.created_at DESC LIMIT 1", (r["id"],)).fetchone()
            out.append({"official_id": r["official_id"], "url": doc["url"] if doc else None,
                        "classe": r["class"], "orgao": r["organ"], "data_julgamento": r["judgment_date"]})
        return out

    def _sem_unicidade(self, key, judgment_date, motivo: str, excedentes=None) -> tuple[str, dict]:
        _, _, rows = self._decision_evidence_rows(key, judgment_date)
        if motivo == "julgado_local_fora_da_selecao":
            if excedentes is None:
                excedentes = [r for r in self._excedentes_unicidade(key, rows) if not self._decisao_vetada(r["id"])]
            rows = rows + excedentes
        return "unknown", {"reason_code": "UNICIDADE_NAO_DEMONSTRADA", "julgados_locais": self._julgados_locais(rows),
                           "motivo": motivo, "escopo": "acervo local; unicidade do julgado não demonstrada"}

    def _confirm_decision(self, key, judgment_date=None):
        status, evidence, rows = self._decision_evidence_rows(key, judgment_date)
        exige = self._exige_prova_unicidade(key, judgment_date)
        local_unico = status == "encontrada"
        if not exige or status not in ("encontrada", "nao_confirmado_no_acervo"):
            return self._confirm_decision_fonte(key, judgment_date, status, evidence)
        excedentes = self._excedentes_unicidade(key, rows)
        nao_vetados = [r for r in excedentes if not self._decisao_vetada(r["id"])]
        if excedentes and ((nao_vetados and (rows or self._offline())) or (rows and self._offline())):
            return self._sem_unicidade(key, judgment_date, "julgado_local_fora_da_selecao", nao_vetados)
        if local_unico:
            # 0106 × 0112: julgado do identificador ausente por veto é multiplicidade conhecida: a prova anterior, de
            # quando só havia um, não vale até a recoleta permitida que o devolve (e a nova prova o contaria).
            # Também o espelho vetado que só existe no índice local do STJ (ainda fora de `decision`) é multiplicidade
            # conhecida, mesmo para prova gravada por versão anterior: o índice é local e se consulta offline.
            incompativel = (bool(self._decisoes_do_identificador(key)[1])
                            or not self._indice_local_compativel(key, rows[0]))
            prova = None if excedentes or incompativel else self._ler_prova_unicidade(key, rows[0])
            if prova:
                return status, {**evidence, "prova_unicidade": prova}
            if self._offline():
                return self._sem_unicidade(key, judgment_date, "offline")
        # Sem prova de unicidade: a fonte é consultada pela chave do identificador, e só a listagem completa com um
        # único julgado autoriza `DECISAO_CONFIRMADA_NA_CAPTURA`.
        listagem: dict = {}  # preenchida pela consulta desta chamada (nunca estado compartilhado da instância)
        status2, ev2 = self._confirm_decision_fonte(key, judgment_date, "nao_confirmado_no_acervo",
                                                    None if local_unico else evidence, consultar_sempre=True,
                                                    listagem=listagem)
        if status2 == "indisponivel":
            if not local_unico:
                return status2, ev2
            _, mat = self._sem_unicidade(key, judgment_date, "fonte_indisponivel")
            return status2, {**(ev2 or {}), "julgados_locais": mat["julgados_locais"]}
        _, _, rows2 = self._decision_evidence_rows(key, judgment_date)
        excedentes2 = self._excedentes_unicidade(key, rows2) if not self._offline() else excedentes
        nao_vetados2 = ([r for r in excedentes2 if not self._decisao_vetada(r["id"])]
                       if not self._offline() else nao_vetados)
        if len(rows2) <= 1 and excedentes2 and (rows2 or nao_vetados2):
            return self._sem_unicidade(key, judgment_date, "julgado_local_fora_da_selecao", nao_vetados2)
        if status2 == "encontrada":
            fonte_esperada = "cvm_colegiado" if (key.court or "").lower() == "cvm" else (key.court or "").lower()
            # A prova só sai se o julgado confirmado é exatamente o único que a fonte listou (mesmo identificador
            # oficial) e se, depois da recoleta, não há julgado local do identificador ausente por veto.
            if (listagem.get("completa") is True and listagem.get("total") == 1 and len(rows2) == 1
                    and listagem.get("fonte") == fonte_esperada
                    and listagem.get("official_id") == rows2[0]["official_id"]
                    and not self._decisoes_do_identificador(key)[1]
                    and self._indice_local_compativel(key, rows2[0])):  # o índice pode ter mudado durante a recoleta
                prova = self._gravar_prova_unicidade(key, rows2[0], listagem["fonte"], listagem.get("escopo"))
                return status2, {**ev2, "prova_unicidade": prova}
            return self._sem_unicidade(key, judgment_date, "listagem_da_fonte_incompleta")
        if not local_unico or status2 in ("processo_confirmado", "inexistente"):
            return status2, ev2
        return self._sem_unicidade(key, judgment_date, "fonte_nao_individualizou")

    def _confirm_decision_fonte(self, key, judgment_date, status, evidence, *, consultar_sempre=False,
                                listagem: dict | None = None):
        if (status != 'nao_confirmado_no_acervo' and not consultar_sempre) or self._offline():
            return status, evidence
        if listagem is None:
            listagem = {}
        if key.court == 'stf' and len((key.class_ or '').split()) > 1:
            # Cadeia de recursos (ex.: "AgRg no RE") não vai ao portal do STF, que se consulta pela classe-base:
            # a resposta seria a do julgado principal. Fica no acervo (decisão 0112, limites).
            return status, evidence
        connector_id = 'cvm_colegiado' if key.court == 'cvm' else key.court
        connector = self._get(connector_id)
        try:
            selected_response = None
            if key.court == 'stf' and key.class_.lower().startswith('tema'):
                cand = connector.resolve({'tema':key.number})
            elif key.court == 'tcu':
                if key.organ and _aceita_listagem(connector.resolve):
                    cand = connector.resolve({'numero': key.number, 'ano': key.year, 'colegiado': key.organ})
                elif _aceita_listagem(connector.resolve):
                    lst: dict = {}
                    cand = connector.resolve(f'{key.number}/{key.year}', listagem=lst)
                    acertos = lst.get('acertos') or []
                    listagem.update(fonte=connector.id, total=len(acertos), completa=bool(lst.get('completa')),
                                    escopo='varredura completa da lista de acórdãos do TCU pelo número e ano')
                    if len(acertos) > 1 and lst.get('completa'):
                        for c in acertos:
                            self._index_candidate_juris(connector, c)
                        return self._decision_evidence(key, judgment_date)
                else:
                    cand = connector.resolve(f'{key.number}/{key.year}')
            elif key.court == 'cvm':
                found = connector.search(key.number, limite=10)
                matches = []
                do_identificador = 0
                numero_norm = re.sub(r'[^a-z0-9]','',key.number.lower())
                for candidate in found:
                    response = connector.fetch(candidate)
                    decision = connector.parse(response)
                    actual = str(decision.metadata.get('processo') or '')
                    mesmo = re.sub(r'[^a-z0-9]','',actual.lower()) == numero_norm
                    # Para a contagem da listagem, é do identificador todo resultado que o declare ou o mencione:
                    # o parser fica com o primeiro número de processo do texto (apensos, embargos).
                    texto = re.sub(r'[^a-z0-9]', '', ' '.join(str(x or '') for x in (
                        decision.text, decision.ementa, candidate.title)).lower())
                    if mesmo or (numero_norm and numero_norm in texto):
                        do_identificador += 1
                    if not mesmo:
                        continue
                    if judgment_date and decision.judgment_date != judgment_date:
                        continue
                    matches.append((candidate,response))
                cand = matches[0][0] if matches else None
                selected_response = matches[0][1] if matches else None
                total_fonte = getattr(found, 'total', None)
                # Total da prova = todos os resultados que a fonte devolveu para o número (o que não reproduz o
                # número no texto, como a página pelo número SEI, também conta): a prova só sai com um resultado.
                listagem.update(fonte=connector.id, total=max(do_identificador, len(found)),
                                completa=(total_fonte is not None and getattr(found, 'total_exato', None) is True
                                          and total_fonte == len(found) and len(found) < 10),
                                escopo='busca do portal da CVM pelo número, com total declarado igual ao lido')
            else:
                if key.court == 'stj' and _aceita_listagem(connector.resolve):
                    lst: dict = {}
                    cand = connector.resolve({'classe':key.class_, 'numero':key.number, 'uf':key.uf}, listagem=lst)
                    acertos = lst.get('acertos') or []
                    ocultos = int(lst.get('ocultos') or 0)  # espelhos de obtenção vetada (0106): contam no total
                    listagem.update(documento=lst.get('documento'))  # fixado antes da resolução individual
                    listagem.update(fonte=connector.id, total=len(acertos) + ocultos,
                                    completa=bool(lst.get('completa')) and not ocultos,
                                    escopo='índice local dos espelhos de acórdãos do STJ pela classe completa e o '
                                           'número; decisões monocráticas não constam do índice')
                    if len(acertos) > 1:
                        # Mais de um julgado para a classe completa e o número: todos entram no acervo.
                        for h in acertos:
                            c = connector.resolve({'documento': h})
                            if c is not None:
                                self._index_candidate_juris(connector, c)
                        return self._decision_evidence(key, judgment_date)
                else:
                    cand = connector.resolve({'classe':key.class_, 'numero':key.number, 'uf':key.uf})
            if cand is None:
                negative = getattr(connector,'last_not_found_response',None)
                if key.court == 'stf' and negative is not None:
                    self.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES (?,?,?,?)",(connector.id,connector.authority,connector.id,json.dumps(sorted(connector.hosts))))
                    self.conn.commit()
                    cap = self._save_juris_capture(connector,negative)
                    return 'inexistente', {'capture_id':cap,'sha256':negative.sha256,'url':self._url_do_recibo(cap,negative),'fetched_at':negative.fetched_at,'motivo':'NEGATIVA_OFICIAL'}
                return status, evidence
            if key.court == 'stf':
                resp = connector.fetch(cand)
                parsed = connector.parse(resp)
                items = parsed.metadata.get('items', [])
                self.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES (?,?,?,?)", (connector.id,connector.authority,connector.id,json.dumps(sorted(connector.hosts))))
                self.conn.commit()
                cap = self._guardar_captura(resp, connector.id)
                ev = {'capture_id':cap, 'sha256':resp.sha256, 'url':self._url_do_recibo(cap,resp), 'fetched_at':resp.fetched_at, 'classe':key.class_, 'numero':key.number, 'decisoes':items}
                identified = [i for i in items if i.get('data_iso') and i.get('julgador') and i.get('docs') and (not judgment_date or i.get('data_iso') == judgment_date)]
                return ('encontrada' if identified else 'processo_confirmado'), ev
            # Independent source declarations must match the requested identity.
            resp = selected_response or connector.fetch(cand)
            parsed = connector.parse_candidate(resp,cand) if hasattr(connector,'parse_candidate') else connector.parse(resp)
            actual_num = str(parsed.metadata.get('processo') or parsed.metadata.get('numeroProcesso') or parsed.metadata.get('numeroAcordao') or '')
            if re.sub(r'[^a-z0-9]', '', actual_num.lower()) != re.sub(r'[^a-z0-9]', '', key.number.lower()):
                return status, evidence
            if key.court == 'stj' and _classe_norm(parsed.class_name) != _classe_norm(key.class_):
                return status, evidence
            if judgment_date and parsed.judgment_date != judgment_date:
                return status, evidence
            if key.year and (parsed.judgment_date or '')[:4] != str(key.year):
                return status, evidence
            if key.organ and self._organ_key(parsed.organ) != self._organ_key(key.organ):
                return status, evidence
            if key.court == "cvm":  # todas as capturas correspondentes antes da 1ª decisão; conflito = indisponível
                self._admitir_capturas_lote(connector, [response for _candidate, response in matches])
            indexed = self._index_candidate_juris(connector, cand, captured_response=resp)
            if not indexed or not indexed.get("capture_id"):
                return "indisponivel", evidence
            listagem["official_id"] = parsed.official_id  # o julgado que a fonte listou e que esta chamada gravou
            if listagem.get("documento") is not None and not (
                    str(cand.key) == str(listagem["documento"]) == str(parsed.official_id)):
                listagem["official_id"] = None  # listado, candidato e parser divergem: nenhuma prova
            if key.court == "cvm":
                for candidate,response in matches[1:]:
                    self._index_candidate_juris(connector,candidate,captured_response=response)
            return self._decision_evidence(key,judgment_date)
        except Unavailable as exc:
            if (evidence or {}).get('motivo') == 'OBTENCAO_EM_CAMINHO_VETADO':  # 0106: a decisão vetada vem antes de qualquer falha
                return status, evidence
            if key.court == 'stj' and exc.reason == 'stj_indice_local_ausente':
                return 'nao_confirmado_no_acervo', {**(evidence or {}), 'motivo':exc.reason}
            return 'indisponivel', {**(evidence or {}), 'motivo':exc.reason, **exc.classificacao()}
        except Exception as exc:
            if (evidence or {}).get('motivo') == 'OBTENCAO_EM_CAMINHO_VETADO':
                return status, evidence
            return 'indisponivel', {**(evidence or {}), 'motivo':type(exc).__name__}

    def _confirm_cnj(self, cite, judgment_date=None):
        if 'cnj_dv_invalido' in cite.flags:
            return 'formato_invalido', None
        if self._offline():
            return 'nao_confirmado_no_acervo', {'escopo':'processo; não julgamento'}
        digits = re.sub(r'\D', '', cite.raw)
        from freoa_verifica.connectors.datajud import court_from_cnj
        tribunal = court_from_cnj(digits)
        if tribunal is None:
            return 'nao_confirmado_no_acervo', {'escopo':'tribunal sem rota configurada'}
        # TJSP e DataJud são fontes distintas: falha do TJSP não impede o DataJud, mas fica declarada (0058).
        consultadas: list[dict] = []
        try:
            # cjsg pode identificar julgamento; DataJud confirma somente o processo.
            connector = self._get('tjsp')
            try:
                found = connector.search(cite.raw, numero_processo=cite.raw, limite=5) if tribunal == 'tjsp' else []
                for cand in found:
                    response = connector.fetch(cand)
                    parsed = connector.parse(response)
                    if re.sub(r'\D','',parsed.cnj_number or '') != digits:
                        continue
                    if judgment_date and parsed.judgment_date != judgment_date:
                        continue
                    # Reaproveita a resposta já capturada; Unavailable do indexador interrompe a fonte.
                    result = self._index_candidate_juris(connector, cand, captured_response=response)
                    if result and result.get('capture_id'):
                        return 'encontrada', result
            except Unavailable as exc:
                consultadas.append({'fonte':'tjsp','resultado':'indisponivel','motivo':exc.reason,'categoria':exc.categoria})
            declaradas = {'fontes_consultadas':consultadas} if consultadas else {}
            try:
                connector = self._get('datajud')
                cand = connector.resolve({'tribunal':tribunal,'numero':cite.raw})
                if not cand:
                    return 'nao_confirmado_no_acervo', {'escopo':'processo; não julgamento', **declaradas}
                resp = connector.fetch(cand)
                parsed = connector.parse(resp)
                if re.sub(r'\D','', parsed.cnj_number or '') != digits:
                    return 'indisponivel', {'motivo':'identidade_divergente', **declaradas}
                self.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES (?,?,?,?)", (connector.id,connector.authority,connector.id,json.dumps(sorted(connector.hosts))))
                self.conn.commit()
                cap = self._guardar_captura(resp, connector.id)
                return 'processo_confirmado', {'capture_id':cap,'sha256':resp.sha256,'url':self._url_do_recibo(cap,resp),'fetched_at':resp.fetched_at,'escopo':'processo; não julgamento', **declaradas}
            except Unavailable as exc:
                consultadas.append({'fonte':'datajud','resultado':'indisponivel','motivo':exc.reason,'categoria':exc.categoria})
                return 'indisponivel', {'motivo':exc.reason,'escopo':'processo; não julgamento', 'fontes_consultadas':consultadas, **exc.classificacao()}
            except Exception as exc:
                consultadas.append({'fonte':'datajud','resultado':'erro','motivo':type(exc).__name__,'categoria':'regressao'})
                return 'indisponivel', {'motivo':type(exc).__name__,'escopo':'processo; não julgamento', 'fontes_consultadas':consultadas}
        except Unavailable as exc:
            return 'indisponivel', {'motivo':exc.reason,'escopo':'processo; não julgamento', **exc.classificacao()}

        except Exception as exc:
            consultadas.append({'fonte':'tjsp','resultado':'erro','motivo':type(exc).__name__,'categoria':'regressao'})
            return 'indisponivel', {'motivo':type(exc).__name__,'escopo':'processo; não julgamento', 'fontes_consultadas':consultadas}

    @staticmethod
    def _trecho_apos_aspas(texto: str, start: int) -> str | None:
        rest = texto[start : start + 800]
        m = re.match(r"\s*(?:(?:[:,;—–-]|que\s+dispõe|segundo\s+o\s+qual|in\s+verbis)\s*)*[\"“«'‘]\s*(.+?)[\"”»'’]", rest, re.DOTALL | re.I)
        if not m:
            return None
        return m.group(1).strip()

    # ------------------------------------------------------------------
    # Jurisprudência
    # ------------------------------------------------------------------

    @_authenticated_output
    def pesquisar_jurisprudencia(
        self,
        q: str,
        tribunais: list[str] | None = None,
        desde: str | None = None,
        ate: str | None = None,
        autoridade_min: str | None = None,
        limite: int = 10,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        cnj = re.fullmatch(r"\s*(?:processo\s+(?:n[º°.]?\s*)?)?(\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4})\s*", q, re.I)
        key = None if cnj else self._chave_processo(q)
        if cnj or key is not None:
            # Modo por identificador: data, autoridade e cursor não se aplicam; tribunal e limite, quando cabem (B2-04).
            nao_aplicados = [{"filtro": f, "motivo": "modo_por_identificador"}
                             for f, v in (("desde", desde), ("ate", ate), ("autoridade_min", autoridade_min),
                                          ("cursor", cursor)) if v]
            tribunais_norm = None if tribunais is None else {normalize_court(t) for t in tribunais}
            limite = max(1, min(int(limite), 50))
            if cnj:
                return self._juris_por_cnj(q, cnj.group(1), tribunais_norm, limite, nao_aplicados)
            return self._juris_por_numero(q, key, tribunais_norm, limite, nao_aplicados)
        filtro_da_consulta = None
        if tribunais is None:
            # Sigla de tribunal solta na consulta ("exclusão de sócio TJDFT") é filtro, não termo: como termo
            # casaria o cabeçalho "Tribunal de Justiça do Distrito Federal" de qualquer decisão (comparativo 1.2.0).
            # Só fora de aspas: frase exata é preservada como o usuário escreveu.
            partes = re.split(r'("[^"]*(?:"|$))', q)  # aspa sem fechamento protege até o fim
            fora = [p for p in partes if not p.startswith('"')]
            siglas = [t for p in fora for t in re.findall(r"(?<![\w/])([A-Za-z]{2,6})(?![\w/])", p)
                      if t.upper() in _SIGLAS_TRIBUNAL_FILTRO]
            if siglas:
                padrao = r"(?<![\w/])(?:" + "|".join(map(re.escape, siglas)) + r")(?![\w/])"
                resto = "".join(p if p.startswith('"') else re.sub(padrao, " ", p) for p in partes).strip()
                filtro_da_consulta = sorted({s.lower() for s in siglas})
                if not re.search(r"\w", resto):
                    return {"status": "entrada_insuficiente", "motivo": "CONSULTA_SO_COM_SIGLA_DE_TRIBUNAL",
                            "consulta": q, "filtro_tribunal_da_consulta": filtro_da_consulta,
                            "itens": [], "resultados": [], "cobertura": [], "truncado": False, "cursor": None}
                q, tribunais = " ".join(resto.split()), filtro_da_consulta
        out = self._juris_textual(q, tribunais, desde, ate, autoridade_min, limite, cursor)
        if filtro_da_consulta:
            out["filtro_tribunal_da_consulta"] = filtro_da_consulta
        return out

    # Segmento J.TR do CNJ -> conector com busca oficial pelo número (só onde existe).
    _CNJ_CONECTORES = {"8.07": "tjdft"}

    def _juris_por_cnj(self, q: str, cnj: str, tribunais=None, limite: int = 10,
                       nao_aplicados: list[dict[str, str]] | None = None) -> dict[str, Any]:
        """Número CNJ isolado: só o próprio processo, nunca outros (auditoria comparativa 1.2.0).

        `tribunais` (siglas normalizadas) e `limite` valem aqui; os demais filtros vêm em `nao_aplicados`."""
        from freoa_verifica.citation import validate_cnj_dv

        base = {"consulta": q, "modo_busca": "numero_cnj", "itens": [], "resultados": [], "relacionados": [],
                "truncado": False, "cursor": None, "fontes": {}, "cobertura": [],
                "filtros_nao_aplicados": list(nao_aplicados or []),
                "rules_version": AUTHORITY_RULES_VERSION}
        if not validate_cnj_dv(cnj):
            return {**base, "status": "formato_invalido", "motivo": "CNJ_DIGITO_VERIFICADOR_INVALIDO"}
        conector_id = self._CNJ_CONECTORES.get(cnj[16:20])
        if tribunais is not None and conector_id and normalize_court(conector_id) not in tribunais:
            return {**base, "status": "nao_confirmado_no_acervo", "escopo": "tribunal fora do filtro",
                    "aviso": "o tribunal do número CNJ está fora do filtro de tribunais; nada foi consultado"}
        fontes: dict[str, Any] = {}
        vivo: dict[str, Any] | None = None
        motivo_vivo: str | None = None
        if conector_id and not self._offline():
            connector = self._get(conector_id)
            try:
                lidas = connector.search(cnj)
                cands = [c for c in lidas if (c.metadata or {}).get("processo") == cnj]
                for cand in cands:
                    self._index_candidate_juris(connector, cand)
                fontes[conector_id] = {"status": "ok", "registros_do_processo": len(cands)}
                vivo = {"lidos": len(lidas), "indexados": len(cands), "total": getattr(lidas, "total", None),
                        "total_exato": getattr(lidas, "total_exato", None)}
            except (SourceUnavailable, Unavailable) as exc:
                fontes[conector_id] = {"status": "indisponivel", "motivo": getattr(exc, "reason", str(exc))}
                motivo_vivo = "falha"
                vivo = {"indisponivel": {"motivo": getattr(exc, "reason", str(exc)),
                                         **(exc.classificacao() if isinstance(exc, Unavailable) else {})}}
        elif conector_id:
            fontes[conector_id] = {"status": "nao_consultada", "motivo": "offline"}
            motivo_vivo = "offline"
        alvo = cnj.replace(".", "").replace("-", "")
        rows = [dict(r) for r in self.conn.execute(
            "SELECT d.id AS decision_id FROM decision d WHERE d.identity_status='confirmed' "
            "AND REPLACE(REPLACE(d.number,'.',''),'-','')=?", (alvo,))]
        itens = []
        tribunal_do_acervo = None
        for r in rows:
            row = self.conn.execute("SELECT court FROM decision WHERE id=?", (r["decision_id"],)).fetchone()
            tribunal_do_acervo = tribunal_do_acervo or row["court"]
            for full in repo.decisions_by_number(self.conn, row["court"], cnj):
                if full["decision_id"] == r["decision_id"]:
                    itens.append({**self._decisao_item(full), "relacao": "exato"})
        if tribunais is not None:
            itens = [i for i in itens if normalize_court(i["tribunal"] or "") in tribunais]
        cortou = len(itens) > limite
        itens = itens[:limite]
        # Tribunal implicado: o do conector do segmento J.TR; senão o do acervo; senão o próprio segmento (sem suporte).
        base["cobertura"] = [self._item_cobertura(
            conector_id or tribunal_do_acervo or f"CNJ {cnj[16:20]}", vivo=vivo, motivo_vivo=motivo_vivo,
            truncado_local=cortou)]
        base["truncado"] = self._truncado_da_cobertura(base["cobertura"])
        if itens:
            return {**base, "status": "encontrada", "itens": itens, "resultados": itens,
                    "total_parcial": len(itens), "fontes": fontes}
        consultada = fontes.get(conector_id or "", {}).get("status") == "ok"
        categorica = consultada and not base["truncado"]  # leitura cortada não sustenta negativa (B2-03)
        vetado = not itens and any(self._decisao_vetada(r["decision_id"]) for r in rows)
        if vetado and not categorica:  # 0106: decisão só com recibo marcado não é encontrada nem exata
            return {**base, "fontes": fontes, "status": "nao_confirmado_no_acervo", "escopo": "acervo local",
                    "motivo": "OBTENCAO_EM_CAMINHO_VETADO",
                    "aviso": "OBTENCAO_EM_CAMINHO_VETADO: recibo da obtenção em caminho vetado; aguarda recoleta. "
                             "processo não localizado no acervo local; ausência não demonstra inexistência"}
        return {**base, "fontes": fontes,
                "status": "nao_encontrado_na_fonte" if categorica else "nao_confirmado_no_acervo",
                "escopo": (f"busca oficial {conector_id} pelo número" if consultada else "acervo local"),
                "aviso": ("a fonte oficial não retornou registro com este número" if categorica
                          else "a leitura da fonte oficial foi truncada; ausência não demonstra inexistência" if consultada
                          else "processo não localizado no acervo local; ausência não demonstra inexistência")}

    @staticmethod
    def _chave_processo(q: str):
        """Consulta que é só classe e número ("REsp 2.210.785", "Recurso Especial nº ...") vira chave."""
        t = q.strip()
        for pat, sigla in _CLASSES_POR_EXTENSO:
            t = re.sub(r"(?<!\w)" + pat + r"(?!\w)", sigla, t, flags=re.I)
        t = re.sub(r"(?<!\w)n(?:[º°]|\.º|\.)\s*", "", t, flags=re.I)
        cite = parse_one(t)
        if cite and cite.decision and cite.decision.number and len(cite.raw) >= len(t) - 3:
            return cite.decision
        return None

    def _juris_por_numero(self, q: str, key, tribunais=None, limite: int = 10,
                          nao_aplicados: list[dict[str, str]] | None = None) -> dict[str, Any]:
        """A6: lookup exato por classe e número no acervo; nunca mistura outros processos.

        `tribunais` (siglas normalizadas) e `limite` valem aqui; os demais filtros vêm em `nao_aplicados`."""
        base = {"consulta": q, "modo_busca": "numero", "status": "nao_confirmado_no_acervo",
                "itens": [], "resultados": [], "relacionados": [], "resultados_textuais": [],
                "truncado": False, "cursor": None, "fontes": {},
                "filtros_nao_aplicados": list(nao_aplicados or []),
                "rules_version": AUTHORITY_RULES_VERSION}
        if tribunais is not None and key.court and normalize_court(key.court) not in tribunais:
            return {**base, "cobertura": [],
                    "aviso": "o tribunal da classe e número está fora do filtro de tribunais; nada foi consultado"}
        status, evidence, filtradas = self._decision_evidence_rows(key)
        base["status"] = status
        ids_ok = {r["id"] for r in filtradas}
        # Só o acervo é consultado por classe e número; a fonte ao vivo, mesmo existindo, não é (nao_suportado).
        cobertura = [self._item_cobertura(key.court, vivo=None, motivo_vivo="nao_suportado")] if key.court else []
        if status == "nao_confirmado_no_acervo":
            cob = dict(evidence["cobertura"])
            cob["tribunais"] = [r[0] for r in self.conn.execute(
                "SELECT DISTINCT court FROM decision ORDER BY court")]
            # `cobertura` já é o objeto do acervo neste estado (contrato 1): a lista por tribunal vai ao lado.
            aviso = "processo não localizado no acervo local; ausência não demonstra inexistência"
            if evidence.get("motivo"):  # recibo em caminho vetado (0106): o motivo segue no campo existente
                aviso = f"{evidence['motivo']}: recibo da obtenção em caminho vetado; aguarda recoleta. " + aviso
            return {**base, "cobertura": cob, "cobertura_por_tribunal": cobertura, "aviso": aviso}
        rows = repo.decisions_by_number(self.conn, key.court, key.number)
        cls = _classe_norm(key.class_)
        # Só os registros que passaram em todos os filtros de identidade (UF, ano, órgão, classe); cada item
        # leva a evidência da própria captura, nunca a de outro registro (auditoria 1.2.0).
        exatas = [r for r in rows if r["decision_id"] in ids_ok]
        incidentes = [r for r in rows if r["decision_id"] not in ids_ok
                      and _classe_norm(r["class"]).endswith(("no" + cls, "nos" + cls))]
        itens = []
        for r in exatas:
            item = self._decisao_item(r)
            item["evidencia"] = {"capture_id": r.get("capture_id"), "sha256": r.get("sha256"), "url": r.get("url_oficial"),
                                 **({k: evidence[k] for k in ("uf_citada_nao_conferida",) if evidence and k in evidence})}
            item["relacao"] = "exato"
            itens.append(item)
        rel = [{**self._decisao_item(r), "relacao": "incidente_do_mesmo_processo"} for r in incidentes]
        if len(itens) > limite:
            itens = itens[:limite]
            cobertura = [dict(c, truncado_local=True) for c in cobertura]
        return {**base, "itens": itens, "resultados": itens, "relacionados": rel, "cobertura": cobertura,
                "truncado": self._truncado_da_cobertura(cobertura),
                "total_parcial": len(itens), "evidencia": evidence}

    def _peso_idf(self):
        """Raridade do termo no acervo de decisões (IDF): "legitimidade" pesa mais que "sociedade" na
        pertinência da complementação OR (comparativo 1.2.0). Determinístico para um mesmo acervo."""
        import math
        n = self.conn.execute("SELECT COUNT(*) FROM fts_decision").fetchone()[0] or 1
        cache: dict[tuple[str, bool], float] = {}

        def peso(termo: str, prefixo: bool) -> float:
            k = (termo, prefixo)
            if k not in cache:
                expr = '{ementa inteiro_teor} : "' + termo.replace('"', '') + '"' + ("*" if prefixo else "")
                try:
                    df = self.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE fts_decision MATCH ?",
                                           (expr,)).fetchone()[0]
                except sqlite3.Error:
                    df = 0
                cache[k] = math.log(1 + n / (1 + df))
            return cache[k]
        return peso

    def _acervo_do_tribunal(self, tribunal: str) -> dict[str, Any]:
        """Recorte e captura mais recente do tribunal no acervo instalado (decisão 0055)."""
        self.conn.create_function("fv_court", 1, normalize_court, deterministic=True)
        n, desde, ate = self.conn.execute(
            "SELECT COUNT(*), MIN(NULLIF(COALESCE(NULLIF(judgment_date,''), publication_date),'')), "  # noqa: S608
            "MAX(NULLIF(COALESCE(NULLIF(judgment_date,''), publication_date),'')) "
            "FROM decision d WHERE fv_court(court)=? AND " + repo.NAO_VETADO, (tribunal,)).fetchone()
        capturado = self.conn.execute(
            "SELECT MAX(c.fetched_at) FROM decision d JOIN decision_document dd ON dd.decision_id=d.id "  # noqa: S608
            "JOIN capture c ON c.id=dd.capture_id WHERE fv_court(d.court)=? AND " + repo.NAO_VETADO, (tribunal,)).fetchone()[0]
        return {"n": n, "recorte": {"desde": desde, "ate": ate} if n and (desde or ate) else None,
                "capturado_em": capturado}

    def _item_cobertura(self, tribunal: str, *, acervo_consultado: bool = True, vivo: dict[str, Any] | None = None,
                        motivo_vivo: str | None = None, truncado_local: bool = False) -> dict[str, Any]:
        """Um item de `cobertura` (docs/CONTRATO.md). `vivo`: leitura ao vivo concluída (lidos, indexados, total,
        total_exato); `motivo_vivo`: por que a fonte ao vivo não foi (ou não concluiu a ser) consultada.
        `total_remoto` só vem da fonte; sem ela fica nulo, nunca o tamanho lido."""
        t = normalize_court(tribunal)
        cls = registry().get(_JURIS_ID_MAP.get(t, t))
        cov = getattr(cls, "coverage", {"busca_textual": True}) if cls is not None else {}
        ac = self._acervo_do_tribunal(t)
        tem_acervo = bool(ac["n"])
        tem_vivo = cls is not None and bool(cov.get("busca_textual_ao_vivo", cov.get("busca_textual")))
        capacidade = ("ambos" if tem_acervo and tem_vivo else "acervo" if tem_acervo
                      else "ao_vivo" if tem_vivo else "nenhuma")
        fez_acervo = acervo_consultado and tem_acervo
        fez_vivo = tem_vivo and vivo is not None and motivo_vivo is None
        consulta = ("ambos" if fez_acervo and fez_vivo else "acervo" if fez_acervo
                    else "ao_vivo" if fez_vivo else "nenhuma")
        if capacidade == "nenhuma":
            motivo = "nao_suportado"
        elif consulta == capacidade:
            motivo = None
        else:
            motivo = motivo_vivo if tem_vivo and not fez_vivo else "nao_suportado"
        indisponivel = (vivo or {}).get("indisponivel") if motivo == "falha" else None
        vivo = (vivo or {}) if fez_vivo else {}
        total = vivo.get("total")
        lidos = vivo.get("lidos", 0)
        return {
            "tribunal": t.upper(), "capacidade": capacidade, "consulta": consulta, "motivo_nao_consulta": motivo,
            "recorte_acervo": ac["recorte"], "capturado_em": ac["capturado_em"],
            "total_remoto": total, "total_exato": vivo.get("total_exato") if total is not None else None,
            "lidos": lidos, "indexados": vivo.get("indexados", 0),
            "truncado_remoto": total is not None and total > lidos,
            "truncado_local": truncado_local or bool(vivo.get("cortou_no_limite")),
            "indisponivel": indisponivel,
        }

    @staticmethod
    def _truncado_da_cobertura(cobertura) -> bool:
        """Corte registrado em qualquer item de `cobertura` (local ou remoto) torna o topo `truncado` (B2-03)."""
        return isinstance(cobertura, list) and any(c["truncado_remoto"] or c["truncado_local"] for c in cobertura)

    def _juris_textual(self, q, tribunais, desde, ate, autoridade_min, limite, cursor) -> dict[str, Any]:
        # Guarda por pesquisa: candidatos da mesma URL (ata) usam uma única captura, e fonte que desafiou
        # ou recusou não é consultada de novo na mesma pesquisa (FIX10/F-14).
        with da_chamada():
            return self._juris_textual_corpo(q, tribunais, desde, ate, autoridade_min, limite, cursor)

    def _juris_textual_corpo(self, q, tribunais, desde, ate, autoridade_min, limite, cursor) -> dict[str, Any]:
        offset = _decode_cursor(cursor)
        limite = max(1, min(int(limite), 50))
        tribunais_norm = (list(_JURIS_CONNECTORS) if tribunais is None else
                          list(dict.fromkeys(normalize_court(t) for t in tribunais)))
        self.conn.create_function(
            "fv_authority", 4,
            lambda court, cls, organ, kind: classify_authority(
                species=_species_from_meta(court, cls, organ, kind), court=court,
                class_name=cls, organ=organ).label,
            deterministic=True,
        )
        modo_busca = "normal"
        tesauro_info: dict[str, Any] = {}
        def local_page():
            nonlocal modo_busca, tesauro_info
            def buscar(fts, n):
                return repo.search_local_decisions(
                    self.conn, fts, courts=tribunais_norm if tribunais is not None else None,
                    desde=desde, ate=ate, autoridade_min=autoridade_min, limit=n, offset=0)
            # AND primeiro; menos de offset+limite resultados completam com OR marcado (decisão 0025).
            # Candidatos além da página: a reordenação abaixo precisa de margem para promover quem tem a
            # consulta coberta pela ementa (comparativo 1.2.0).
            # Universo estável entre páginas: sempre ao menos 50 candidatos, completados por OR até o alvo, para que
            # a reordenação dos 50 primeiros seja idêntica em qualquer página (auditoria 1.2.0, paginação).
            alvo = max(offset + limite + 1, _JANELA_REORDENACAO)
            res = buscar_and_or(
                q, buscar, lambda r: f"{r.get('ementa') or ''} {r.get('inteiro_teor') or ''}",
                lambda r: r.get("decision_id") or r.get("official_id"),
                alvo, alvo, colunas="ementa inteiro_teor", peso=self._peso_idf())
            modo_busca = "ampliada" if res["fts"] and not res["and"] else "normal"
            tesauro_info = res["tesauro"]
            # Mesma correspondência: primeiro quem tem os termos na ementa (o resumo oficial do julgado), depois
            # quem só os tem espalhados no inteiro teor; a ordem bm25 desempata. Determinístico.
            from freoa_verifica.search import pertinencia
            variantes = consulta_fts(q)[1]
            def forca(r):
                # Termos na ementa contam inteiros; só no inteiro teor (sem ementa ou fora dela), pela metade.
                if r.get("ementa"):
                    h, n = pertinencia(variantes, r["ementa"])
                    return max(h / n, 0.5 * (r.get("pertinencia") or 0))
                return 0.5 * (r.get("pertinencia") or 0)
            cabeca = sorted(enumerate(res["linhas"][:_JANELA_REORDENACAO]),
                            key=lambda p: (-round(forca(p[1]), 2),
                                           p[1].get("correspondencia") != "todos_os_termos", p[0]))
            ordenadas = [r for _, r in cabeca] + res["linhas"][_JANELA_REORDENACAO:]
            return ordenadas[offset:offset + limite + 1]

        local = local_page()
        items: list[dict[str, Any]] = []
        def append_local(rows):
            items.extend(self._decisao_item(row, q) for row in rows)
        append_local(local)

        id_map = _JURIS_ID_MAP
        vivos: dict[str, dict[str, Any]] = {}  # leitura ao vivo por conector (alimenta `cobertura`)
        motivos_vivo: dict[str, str] = {}
        offline = os.environ.get("FV_OFFLINE", "").strip() in {"1", "true", "yes"}
        fontes_status: dict[str, dict[str, Any]] = {}
        filtros_por_fonte: dict[str, dict[str, str]] = {}
        filtros_nao_aplicados: list[dict[str, str]] = []
        for t in tribunais_norm:
            cid = id_map.get(t, t)
            if cid not in registry():
                fontes_status[cid] = {"status": "unavailable", "motivo": "fonte_nao_suportada", "parcial": False}
            elif offline:
                fontes_status[cid] = {"status": "unavailable", "motivo": "offline", "parcial": False}
                motivos_vivo[cid] = "offline"
        # Fonte cujo acervo local é só semente (TJDFT) é consultada ao vivo quando pedida explicitamente.
        sempre_ao_vivo = {id_map.get(t, t) for t in (tribunais_norm if tribunais is not None else [])
                          if id_map.get(t, t) in registry()
                          and getattr(registry()[id_map.get(t, t)], "coverage", {}).get("consultar_ao_vivo_sempre")}
        indexou_vivo = False  # item indexado ao vivo mesmo que a fonte termine indisponível
        if (len(items) < limite or sempre_ao_vivo) and tribunais_norm and not offline:
            for t in tribunais_norm:
                cid = id_map.get(t, t)
                if cid not in registry():
                    continue
                if len(items) >= limite and cid not in sempre_ao_vivo:
                    motivos_vivo[cid] = "limite"
                    continue
                try:
                    conn_obj = self._get(cid)
                    coverage = getattr(conn_obj, "coverage", {"busca_textual": True})
                    if not coverage.get("busca_textual_ao_vivo", coverage.get("busca_textual")):
                        fontes_status[cid] = {"status": "unavailable",
                            "motivo": "busca_textual_ao_vivo_nao_suportada", "parcial": False}
                        continue
                    filtros: dict[str, Any] = {}
                    if desde:
                        filtros["desde"] = desde
                    if ate:
                        filtros["ate"] = ate
                    aplicados = getattr(conn_obj, "filtros", {})
                    filtros_por_fonte[cid] = {f: aplicados.get(f, "nao_suportado") for f in filtros}
                    for f in filtros:
                        if f not in aplicados:
                            # Nunca em silêncio: a fonte devolve sem o filtro; o serviço só o aplica (SQL) ao recuperado.
                            filtros_nao_aplicados.append({
                                "fonte": cid, "filtro": f,
                                "compensacao": "filtro_local_sobre_o_recuperado"})
                    cands = conn_obj.search(q, **filtros)
                    got = 0
                    indexados = 0
                    cortou = False
                    for pos, cand in enumerate(cands):
                        item = self._index_candidate_juris(conn_obj, cand)
                        if item:
                            indexados += 1
                            indexou_vivo = True
                            self._authenticate_output(item)
                        if item and normalize_court(item.get("tribunal") or "") in tribunais_norm and _authority_min_ok(
                            item.get("rotulo_autoridade") or "E", autoridade_min
                        ):
                            items.append(item)
                            got += 1
                        if len(items) >= limite and cid not in sempre_ao_vivo:
                            cortou = pos + 1 < len(cands)
                            break
                    # `total` só da fonte (decisão 0055): lista sem o atributo = fonte não informa.
                    vivos[cid] = {"lidos": len(cands), "indexados": indexados, "cortou_no_limite": cortou,
                                  "total": getattr(cands, "total", None),
                                  "total_exato": getattr(cands, "total_exato", None)}
                    fontes_status[cid] = {
                        "status": "ok",
                        "motivo": None,
                        "parcial": got < len(cands) or bool(getattr(cands, "truncado", False)),
                    }
                except SourceUnavailable:
                    raise
                except Unavailable as exc:
                    fontes_status[cid] = {
                        "status": "unavailable",
                        "motivo": exc.reason,
                        "parcial": False,
                        **exc.classificacao(),
                    }
                    motivos_vivo[cid] = "falha"
                    vivos[cid] = {"indisponivel": {"motivo": exc.reason, **exc.classificacao()}}
                except Exception as exc:  # noqa: BLE001
                    fontes_status[cid] = {
                        "status": "unavailable",
                        "motivo": f"{type(exc).__name__}:{exc}"[:200],
                        "parcial": False,
                    }
                    motivos_vivo[cid] = "falha"
                    vivos[cid] = {"indisponivel": {"motivo": fontes_status[cid]["motivo"]}}

        # Candidatos capturados ao vivo passam pelos mesmos filtros e ranking SQL.
        if not offline and (indexou_vivo or any(v.get("status") == "ok" for v in fontes_status.values())):
            items.clear()
            append_local(local_page())
        page = items[:limite]
        truncado_local = len(items) > limite
        for cid, aplicados in filtros_por_fonte.items():
            if cid in fontes_status:
                fontes_status[cid]["filtros"] = aplicados
        # Cobertura por tribunal pedido ou implicado pelos itens (decisão 0055).
        courts_cortados = {normalize_court(i.get("tribunal") or "") for i in items[limite:]}
        implicados = [c for c in dict.fromkeys(normalize_court(i.get("tribunal") or "") for i in page)
                      if c and c not in tribunais_norm]
        cobertura = []
        for t in [*tribunais_norm, *implicados]:
            cid = id_map.get(t, t)
            if cid in registry() and cid not in vivos and cid not in motivos_vivo and not offline:
                motivos_vivo[cid] = "limite"  # a consulta ao vivo nem começou: a página já estava cheia
            cobertura.append(self._item_cobertura(
                t, vivo=vivos.get(cid), motivo_vivo=motivos_vivo.get(cid), truncado_local=t in courts_cortados))
        truncado = truncado_local or self._truncado_da_cobertura(cobertura)  # o cursor só pagina o que é local
        return {
            **_status_com_falhas("parcial" if truncado else "ok", _falhas_de_fonte(fontes_status), len(page)),
            "itens": page,
            "resultados": page,
            "cobertura": cobertura,
            "fontes": fontes_status,
            "filtros_nao_aplicados": filtros_nao_aplicados,  # experimental (docs/FILTROS.md)
            "total_parcial": offset + len(items),
            "truncado": truncado,
            "cursor": _encode_cursor(offset + limite) if truncado_local else None,
            "consulta": q,
            "autoridade_min": autoridade_min,
            "modo_busca": modo_busca,
            "tesauro": tesauro_info,
            "rules_version": AUTHORITY_RULES_VERSION,
        }

    def _recibo_vetado(self, capture_id) -> bool:
        if capture_id is not None and not isinstance(capture_id, str):
            return True  # identificador não textual não é id gravável: nunca confirma nem republica
        try:
            return self.conn.execute("SELECT 1 FROM capture_marca WHERE capture_id=?", (capture_id,)).fetchone() is not None
        except UnicodeError:  # `capture_id` com substituto isolado não é id gravável: nunca confirma
            return True

    def _decisao_vetada(self, decision_id) -> bool:
        """0106: decisão com QUALQUER vínculo para recibo marcado é tratada como AUSENTE em toda saída pública, até a recoleta
        permitida que substitui o último vínculo vetado. Único predicado; a busca e a leitura por número usam `repo.NAO_VETADO`."""
        return decision_id is not None and self.conn.execute(
            "SELECT 1 FROM decision_document dd JOIN capture_marca m ON m.capture_id=dd.capture_id "
            "WHERE dd.decision_id=? LIMIT 1", (decision_id,)).fetchone() is not None

    def _registro_com_vinculo_vetado(self, campos, politica, hmac_entrada, *, tem_marca: bool | None = None) -> bool | None:
        """0106: o recibo do registro, ou QUALQUER decisão ligada a ele (hoje ou antes de uma recoleta parcial), tem vínculo
        vetado? `None` = a conferência não pôde ser concluída (HMAC indisponível ou captura candidata ilegível): quem lê trata como vetado, nunca como
        confirmado. O registro não guarda a decisão consultada (em `sem_conteudo` nem a citação), então parte do recibo e dos
        vínculos acumulados em `decision_document_historico` (migração 023); a vigência do veto é a de `_decisao_vetada`.
        `completo`: parte dos recibos em claro. `sem_conteudo`: só há os compromissos (lista achatada, sem dizer a qual
        dimensão pertencem), então recalcula o HMAC dos recibos marcados e dos de decisão ainda vetada e vê se algum está nos
        compromissos; não havendo, exige PROVAR que cada compromisso casa com um recibo não vetado (varredura das demais
        capturas). Compromisso sem correspondência (URL final ou chave divergentes, como após rotação de chave) e dimensão
        `verified` sem compromisso deixam a conferência indisponível: a ausência de correspondência não prova ausência de veto.
        Sem dimensão `verified` só vale o sinal do veto (nada a rebaixar). Se nenhum veto foi comprovado, a conferência de uma
        identidade `verified` com código de confirmação de decisão (`DECISAO_CONFIRMADA_NA_CAPTURA` e
        `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`) exige a forma canônica: estados, motivos, chaves e coerência do texto com
        o compromisso do trecho. Para `DECISAO_CONFIRMADA_NA_CAPTURA`, exige-se ainda exatamente um compromisso distinto;
        código que não é texto também a deixa indisponível. O veto comprovado prevalece. A varredura das demais capturas
        usa um cursor, decodifica cada linha isoladamente (linha ilegível não candidata é pulada) e para ao provar o último
        compromisso. Em `completo`, confirmação de decisão sem recibo recuperável e existente na própria identidade (lista
        vazia, `capture_id` vazio ou inexistente) também fica indisponível.
        Limite declarado: a atribuição geral de compromissos a dimensões é impossível no formato legado de `sem_conteudo`. Os
        compromissos também vêm de lugares fora das quatro dimensões (`evidencia` na raiz, `ultima_versao_oficial_anterior`,
        `cadeia_alteracoes`), e a lista gravada é a mesma. Num registro forjado pelo persistidor (identidade `verified` com
        tripla incompleta de recibo vetado), a evidência permitida numa dessas posições, numa dimensão `not_assessed` ou
        como segunda evidência da identidade pode preservar, byte a byte, `request_json`, `result_json` e a lista de
        compromissos de um registro legítimo, que fica `verified`. O valor de `algo_versions` e os valores dos hashes da
        requisição não são validados. Nas confirmações ordinárias de decisão, `DECISAO_CONFIRMADA_NA_CAPTURA`
        traz uma evidência na identidade e `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO` traz uma por julgado quando produzido pela listagem de julgados (decisão 0112; DataJud e STF também produzem o código de processo, com uma só evidência), com a
        tripla completa em cada uma (a finalização exige lista não vazia e tripla completa em TODAS as evidências antes de
        gravar, senão `SEM_EVIDENCIA_CAPTURADA`); por isso, com o código de processo, a conferência não presume uma só evidência. Em `completo`, o veto provado tem
        precedência sobre a indisponibilidade só nos casos da regra de recibo existente (lista vazia, `capture_id` vazio
        ou inexistente). `capture_id` não textual torna a conferência indisponível; uma falha ao ler o histórico também a
        torna indisponível se ainda não se achou veto. Os recibos são examinados em ordem de id (e os vínculos de cada
        um em ordem de `decision_id`).
        Limite: recibo compartilhado por decisões diferentes não se individualiza; o registro de uma decisão permitida que usa o
        mesmo recibo de uma decisão vetada também é invalidado (`unknown` nunca afirma o que a 0106 veda)."""
        if tem_marca is None:
            tem_marca = self.conn.execute("SELECT 1 FROM capture_marca LIMIT 1").fetchone() is not None
        if not tem_marca:
            return False
        vinculos = "decision_document_historico" if self.conn.execute(  # home anterior à 022 em somente leitura: só os atuais
            "SELECT 1 FROM sqlite_master WHERE name='decision_document_historico'").fetchone() else "decision_document"
        res = campos["result"]
        if politica == "completo":
            # `evidencias_claro` só guarda tripla completa; o `capture_id` de evidência sem url ou sha256 (gravada antes
            # desta versão) vem de `result_json`.
            ids_brutos = [e.get("capture_id") for e in campos["evidencias_claro"]
                          if e.get("capture_id") is not None and e.get("capture_id") != ""]
            ids_res, res_ilegivel = _capture_ids_do_resultado(res)
            if res_ilegivel or not all(isinstance(c, str) for c in ids_brutos):
                return None  # identificador não textual: conferência indisponível (nunca AttributeError nem SQLite)
            ids_evidencia = set(ids_brutos) | ids_res
            for cid in ids_evidencia:
                try:
                    cid.encode("utf-8")
                except UnicodeError:  # substituto isolado: o driver não o liga a parâmetro; conferência indisponível
                    return None
            sem_prova = False  # acumula a indisponibilidade: o veto PROVADO tem precedência sobre ela
            if _confirma_decisao(res):
                # confirmação de decisão: a identidade precisa trazer recibo recuperável e existente (lista vazia, `capture_id`
                # vazio ou inexistente não provam de que recibo veio a confirmação)
                evid = (res.get("identity") or {}).get("evidence")
                if not isinstance(evid, list) or not evid:
                    sem_prova = True
                else:
                    proprios = [e.get("capture_id") if isinstance(e, dict) else None for e in evid]
                    try:
                        if not all(isinstance(c, str) and c and self.conn.execute(
                                "SELECT 1 FROM capture WHERE id=?", (c,)).fetchone() for c in proprios):
                            sem_prova = True
                    except (sqlite3.Error, ValueError, TypeError, UnicodeError):
                        sem_prova = True
            try:
                vetado = any(
                    self._recibo_vetado(cid) or any(
                        self._decisao_vetada(r[0]) for r in self.conn.execute(
                            f"SELECT decision_id FROM {vinculos} WHERE capture_id=? ORDER BY decision_id", (cid,)))  # noqa: S608
                    for cid in sorted(ids_evidencia))  # ordem de id: o desfecho não depende da iteração do conjunto
            except (sqlite3.Error, ValueError, TypeError, UnicodeError):  # decision_id ilegível (UTF-8 inválido): indisponível
                return None
            return True if vetado else (None if sem_prova else False)
        # `sem_conteudo`: o registro guarda só a lista achatada e deduplicada dos compromissos, sem dizer qual dimensão cada um
        # sustenta. Com alguma dimensão `verified`, TODO compromisso precisa casar com um recibo conferido como não vetado, e
        # sem compromisso nenhum não há o que conferir. Ausência de correspondência (URL final ou chave divergentes) é
        # conferência indisponível, nunca ausência de veto. Sem dimensão `verified` nada é rebaixado: vale só o sinal do veto.
        algum_verified = any(_status_da_dimensao(res, d) == "verified" for d in ("identity", "text", "temporal", "support"))
        pendentes = set(campos["compromissos"])
        if not pendentes:
            return None if algum_verified else False  # dimensão `verified` sem compromisso próprio (tripla incompleta, gravada antes)

        def compromissos_da(c) -> list[str] | None:
            urls = [c["url"]] if c["final_url"] in (None, c["url"]) else [c["url"], c["final_url"]]  # a verificação pode
            hs = []  # registrar a URL final (redirecionamento)
            for u in urls:
                h = hmac_entrada(self.conn, "evidencia", json.dumps(
                    {"capture_id": c["id"], "sha256": c["sha256"], "url": u}, ensure_ascii=False, sort_keys=True))
                if h is None:
                    return None
                hs.append(h)
            return hs

        try:
            ids = [r[0] for r in self.conn.execute(  # só os ids: a linha de uma captura ilegível não derruba a leitura das demais
                "SELECT id FROM capture WHERE id IN (SELECT capture_id FROM capture_marca UNION "  # noqa: S608
                f"SELECT h.capture_id FROM {vinculos} h WHERE h.decision_id IN "
                "(SELECT x.decision_id FROM decision_document x JOIN capture_marca m ON m.capture_id=x.capture_id))")]
        except (sqlite3.Error, ValueError, TypeError, UnicodeError):  # id com UTF-8 inválido: o driver levanta ao ler a linha
            return None
        indisponivel = False
        for capture_id in ids:
            try:
                c = self.conn.execute(
                    "SELECT id, sha256, url, final_url FROM capture WHERE id=? AND typeof(sha256)='text' AND typeof(url)='text' "
                    "AND typeof(final_url) IN ('text','null')", (capture_id,)).fetchone()  # BLOB não é texto: não se confere
                if c is None:
                    raise ValueError("captura com campo que não é texto")
                hs = compromissos_da(c)
                if hs is None:
                    return None
                if pendentes.intersection(hs):
                    return True
            except (sqlite3.Error, ValueError, TypeError, UnicodeError):  # UTF-8 inválido: o driver levanta ao ler a linha
                indisponivel = True  # candidato que não se confere: nunca vira "não vetado" por falta de prova
        if indisponivel:
            return None
        if not algum_verified:
            return False  # nada a rebaixar: o sinal do veto (acima) é o único efeito
        # Depois do veto provado, exige a forma que o produtor grava; só então procura os recibos permitidos.
        if _confirma_decisao(res):
            vazio = hmac_entrada(self.conn, "trecho", "")
            if not _forma_canonica_decisao(res, campos.get("request"), vazio, len(pendentes)):
                return None
        # Nenhum compromisso casou com recibo vetado: ainda é preciso PROVAR que cada um casa com recibo não vetado.
        # Compromisso sem correspondência (URL final ou chave divergentes, recibo ausente) deixa a conferência indisponível.
        # Cada linha é decodificada isoladamente: captura não candidata e ilegível é pulada, não aborta a varredura.
        candidatos = set(ids)
        try:
            linha = self.conn.execute("PRAGMA encoding").fetchone()  # negado pelo autorizador ou sem linha: não se determina
            codec = {"UTF-8": "utf-8", "UTF-16LE": "utf-16-le", "UTF-16BE": "utf-16-be"}.get(str(linha[0]).upper())
            if codec is None:
                return None
            cursor = self.conn.execute(  # UM cursor; BLOB evita que o driver estoure ao ler texto inválido de uma linha
                "SELECT CAST(id AS BLOB), CAST(sha256 AS BLOB), CAST(url AS BLOB), CAST(final_url AS BLOB) FROM capture "
                "WHERE typeof(id)='text' AND typeof(sha256)='text' AND typeof(url)='text' AND typeof(final_url) IN ('text','null')")
            for bruto in cursor:
                try:
                    c = {"id": bruto[0].decode(codec), "sha256": bruto[1].decode(codec), "url": bruto[2].decode(codec),
                         "final_url": None if bruto[3] is None else bruto[3].decode(codec)}
                except UnicodeDecodeError:
                    continue  # não casa com nenhum compromisso; só importa se algum ficar sem prova
                if c["id"] in candidatos:
                    continue
                hs = compromissos_da(c)
                if hs is None:
                    return None
                pendentes.difference_update(hs)
                if not pendentes:
                    return False
        except (sqlite3.Error, TypeError, IndexError):
            return None
        return None

    def _decisao_item(self, row: dict[str, Any], q: str | None = None) -> dict[str, Any]:
        text = row.get("ementa") or row.get("inteiro_teor") or ""
        # Sem ementa, um trecho do inteiro teor (em torno do termo pesquisado) sai como `trecho_inteiro_teor`,
        # nunca sob o rótulo `ementa` (0038).
        ementa, trunc = _truncate(text, _EMENTA_MAX)
        trecho_it = None
        if not row.get("ementa") and text:
            trecho_it, trunc = _trecho_pertinente(text, q or "", _EMENTA_MAX)
            ementa = None
        court = row.get("court") or ""
        class_name = row.get("class") or ""
        auth = classify_authority(
            species=_species_from_meta(court, class_name, row.get("organ"), row.get("kind")),
            court=court, class_name=class_name or None, organ=row.get("organ"),
        )
        if text:
            self._authenticate_capture(row.get("capture_id"))
            if row.get("inteiro_teor") and row.get("full_capture_id"):
                self._authenticate_capture(row["full_capture_id"])
        return {
            "id": row.get("decision_id"),
            "tribunal": court,
            "classe_numero": f"{class_name} {row.get('number') or ''}".strip(),
            "orgao": row.get("organ"), "relator": row.get("rapporteur"),
            "datas": {"julgamento": row.get("judgment_date"),
                      "publicacao": row.get("publication_date")},
            "ementa": ementa,
            **({"trecho_inteiro_teor": trecho_it} if trecho_it else {}),
            "autoridade": authority_as_dict(auth),
            "rotulo_autoridade": auth.label, "regra_autoridade": auth.rule,
            "rules_version": AUTHORITY_RULES_VERSION,
            "url_oficial": row.get("url_oficial"),
            "capture_id": row.get("capture_id"),
            "nivel_prova": row.get("nivel_prova") or "metadados",
            "truncado": trunc,
            "pertinencia": row.get("pertinencia"),
            "correspondencia": row.get("correspondencia"),
            **_situacao_precedente(row.get("authority_attrs_json"), auth.attributes.species),
        }

    def _guardar_captura(self, resposta, source_id: str) -> str:
        """`save_capture` com conflito de identidade convertido em indisponibilidade da evidência: o indexador
        e os controladores nunca o tratam como falha de parse nem sustentam confirmação sobre gravação parcial."""
        try:
            return repo.save_capture(self.conn, resposta, source_id, home=self.home)
        except repo.IdentityConflict as exc:
            raise Unavailable("captura_conflito_identidade") from exc

    def _url_do_recibo(self, capture_id: str, resposta) -> str | None:
        """URL da evidência = `final_url` do recibo persistido da captura de fato usada, não a da resposta corrente."""
        row = self.conn.execute("SELECT final_url, url FROM capture WHERE id=?", (capture_id,)).fetchone()
        if row is None:
            return resposta.final_url
        return row["final_url"] or row["url"]

    def _admitir_capturas_lote(self, connector, respostas) -> None:
        """Pré-admissão do lote da CVM na confirmação direta. Grava todas as capturas antes de indexar a 1ª decisão: conflito de identidade
        em qualquer uma sobe como `Unavailable` e a confirmação direta não publica decisão parcial. A busca textual não
        passa por aqui: respeita o corte e indexa o que é válido."""
        self.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES (?,?,?,?)",
                          (connector.id, connector.authority, connector.id, json.dumps(sorted(connector.hosts))))
        self.conn.commit()
        for resposta in respostas:
            self._save_juris_capture(connector, resposta)

    def _save_juris_capture(self, connector, response):
        key = (connector.id,response.url,response.final_url,response.fetched_at,response.sha256)
        previous = getattr(self,'_last_juris_capture',None)
        if previous and previous[0] is response.body and previous[1] == key:
            return previous[2]
        capture_id = self._guardar_captura(response, connector.id)
        # Apenas bytes imutáveis já autenticados; dados novos passam pelo hash.
        if isinstance(response.body,bytes):
            self._last_juris_capture = (response.body,key,capture_id)
        return capture_id

    def _index_candidate_juris(self, connector, cand: Candidate, captured_response=None) -> dict[str, Any] | None:
        """Unavailable do conector sobe sempre ao controlador (confirmação, pesquisa, semente), que
        interrompe a fonte e declara a categoria; só falha que não é de indisponibilidade vira candidato
        só com metadados."""
        meta = cand.metadata or {}
        court = str(meta.get("court") or connector.authority or connector.id).upper()
        class_name = meta.get("classe") or meta.get("class") or meta.get("class_name")
        organ = meta.get("orgao") or meta.get("organ")
        rapporteur = meta.get("relator") or meta.get("rapporteur")
        ementa = cand.snippet or meta.get("ementa") or ""
        auth = classify_authority(
            species=_species_from_meta(court, class_name, organ, meta.get("kind")),
            court=court,
            organ=organ,
            class_name=class_name,
        )
        capture_id = None
        nivel = "metadados"
        inteiro = ""
        attrs = authority_as_dict(auth)
        try:
            self.conn.execute(
                "INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES (?,?,?,?)",
                (connector.id, court, connector.id, json.dumps(sorted(getattr(connector, "hosts", [])))),
            )
            self.conn.commit()
            resp = captured_response or connector.fetch(cand)
            parse_candidate = getattr(connector, "parse_candidate", None)
            parsed = parse_candidate(resp, cand) if parse_candidate else connector.parse(resp)
            capture_id = self._save_juris_capture(connector,resp)
            if isinstance(parsed, ParsedDecision):
                ementa = parsed.ementa or ementa
                inteiro = parsed.text or ""
                court = (parsed.court or court).upper()
                class_name = parsed.class_name or class_name
                organ = parsed.organ or organ
                rapporteur = parsed.rapporteur or rapporteur
                auth = classify_authority(
                    species=_species_from_meta(court, class_name, organ, parsed.kind),
                    court=court, class_name=class_name, organ=organ,
                )
                attrs = authority_as_dict(auth)
                for extra in ("situacao_precedente", "divergencia_na_fonte", "integra_motivo"):
                    if parsed.metadata.get(extra):
                        attrs[extra] = parsed.metadata[extra]
                kind_gravado = ("decisao_monocratica" if parsed.kind == "monocratica" else parsed.kind) if parsed.kind in {
                    "acordao", "decisao_monocratica", "monocratica", "sumula", "tema", "voto",
                    "decisao_colegiado_cvm", "acordao_tcu", "repercussao_geral",
                } else "acordao"
                did = repo.upsert_decision(
                    self.conn,
                    court=court,
                    kind=kind_gravado,
                    class_=class_name,
                    number=str(parsed.metadata.get("processo") or parsed.metadata.get("numeroProcesso") or parsed.metadata.get("numeroAcordao") or meta.get("numero") or meta.get("number") or parsed.official_id),
                    uf=meta.get("siglaUF") or meta.get("siglaUf") or meta.get("uf"),
                    identity_status="confirmed",
                    organ=organ,
                    rapporteur=rapporteur,
                    judgment_date=parsed.judgment_date,
                    publication_date=parsed.publication_date,
                    official_id=parsed.official_id,
                    authority_attrs_json=json.dumps(attrs, ensure_ascii=False),
                    authority_label=auth.label,
                )
                # upsert não atualiza linha existente: a situação do precedente muda na fonte.
                # A espécie também: recaptura validada de identidade preexistente corrige o kind (auditoria 1.2.0).
                integral = parsed.profile in _PERFIS_INTEIRO_TEOR or parsed.metadata.get("documento") == "inteiro_teor"
                kind_doc = "inteiro_teor" if inteiro and integral else "ementa"
                text_doc = inteiro if kind_doc == "inteiro_teor" else (ementa or inteiro)
                digest = (
                    hashlib.sha256(text_doc.encode("utf-8")).hexdigest() if text_doc else None
                )
                nivel = repo.proof_level_for_capture(
                    capture_id=capture_id, sha256=digest, kind_doc=kind_doc
                )
                # 0106: decisão vetada que recebe captura permitida. Enquanto QUALQUER vínculo vetado resta, a identidade
                # gravada não é reescrita (a decisão segue ausente e a identidade guardada continua contando na
                # multiplicidade). Ao substituir o ÚLTIMO vínculo vetado, a identidade passa a ser só a da captura permitida
                # (abaixo): campo que ela não estabelece vira NULL, e nada conhecido só pelo recibo vetado individualiza o julgado.
                libera_a_decisao = self._decisao_vetada(did) and not self._recibo_vetado(capture_id)
                # Nova captura da mesma decisão substitui o documento do mesmo tipo (texto e captura juntos). A troca do
                # último vínculo vetado e a reescrita da identidade são UMA unidade: falha em qualquer passo desfaz as duas
                # ANTES do tratamento genérico abaixo (que grava e confirma), e a decisão segue vetada com o vínculo antigo.
                # A decisão só é liberada por captura permitida que ESTABELECE classe e número (e a data, se a identidade gravada já a tem); senão a troca é desfeita e a
                # decisão segue vetada, com a identidade intacta e contando na multiplicidade (como enquanto resta vínculo).
                numero_novo = str(parsed.metadata.get("processo") or parsed.metadata.get("numeroProcesso")
                                  or parsed.metadata.get("numeroAcordao") or meta.get("numero") or meta.get("number") or "").strip()
                classe_nova = str(class_name or "").strip()
                data_gravada = (self.conn.execute("SELECT judgment_date FROM decision WHERE id=?", (did,)).fetchone() or [None])[0]
                data_nova = data_iso_valida(parsed.judgment_date)  # só data reconhecida e válida estabelece; o resto equivale a sem data
                nao_liberada = False
                self.conn.execute("SAVEPOINT libera_vetada")
                try:
                    # atributos derivados (espécie e autoridade): dentro da unidade, desfeitos com a troca rejeitada
                    self.conn.execute("UPDATE decision SET authority_attrs_json=?, authority_label=?, kind=? WHERE id=?",
                                      (json.dumps(attrs, ensure_ascii=False), auth.label, kind_gravado, did))
                    self.conn.execute("DELETE FROM decision_document WHERE decision_id=? AND kind IN (?, 'ementa')",
                                      (did, kind_doc))
                    self.conn.execute(
                        "INSERT INTO decision_document("
                        "id, decision_id, capture_id, kind, text, sha256, nivel_prova"
                        ") VALUES (?,?,?,?,?,?,?)",
                        (new_ulid(), did, capture_id, kind_doc, text_doc, digest, nivel),
                    )
                    if kind_doc == "inteiro_teor" and ementa:
                        self.conn.execute(
                            "INSERT INTO decision_document("
                            "id, decision_id, capture_id, kind, text, sha256, nivel_prova"
                            ") VALUES (?,?,?,'ementa',?,?,'ementa_capturada')",
                            (new_ulid(), did, capture_id, ementa,
                             hashlib.sha256(ementa.encode("utf-8")).hexdigest()),
                        )
                    if libera_a_decisao and not self._decisao_vetada(did):
                        # a data que a identidade gravada já tem não se perde na liberação: sem data na captura, a decisão segue vetada
                        if numero_novo and classe_nova and (data_nova or not data_iso_valida(data_gravada)):
                            # identidade inteira da captura: o que ela não traz fica NULL (nada do recibo vetado sobrevive)
                            self.conn.execute(
                                "UPDATE decision SET number=?, class=?, uf=?, organ=?, rapporteur=?, judgment_date=?, "
                                "publication_date=? WHERE id=?",
                                (numero_novo, classe_nova,
                                 meta.get("siglaUF") or meta.get("siglaUf") or meta.get("uf"), organ, rapporteur,
                                 data_nova, parsed.publication_date, did))
                        else:
                            nao_liberada = True
                            self.conn.execute("ROLLBACK TO libera_vetada")
                except BaseException:
                    self.conn.execute("ROLLBACK TO libera_vetada")
                    self.conn.execute("RELEASE libera_vetada")
                    raise
                self.conn.execute("RELEASE libera_vetada")
                self.conn.commit()
                if not nao_liberada:  # senão a captura permitida fica só em `capture`, sem vínculo com a decisão vetada
                    repo.set_decision_nivel_prova(self.conn, did, nivel)
                    repo.index_decision(
                        self.conn,
                        ementa=ementa or "",
                        inteiro_teor=inteiro or "",
                        court=court,
                        class_=str(class_name or ""),
                        official_id=parsed.official_id,
                    )
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, Unavailable):
                raise
            # Download/parse falhou: permanece metadados, sem capture_id.
            capture_id = None
            nivel = "metadados"
            did = repo.upsert_decision(
                self.conn,
                court=court,
                # Falha de download/parse preserva a espécie conhecida pelos metadados do candidato.
                kind="decisao_monocratica" if meta.get("kind") in {"monocratica", "decisao_monocratica"} else "acordao",
                class_=class_name,
                number=str(meta.get("number") or cand.key),
                organ=organ,
                rapporteur=rapporteur,
                authority_attrs_json=json.dumps(authority_as_dict(auth), ensure_ascii=False),
                authority_label=auth.label,
            )
            repo.set_decision_nivel_prova(self.conn, did, "metadados")
            repo.index_decision(
                self.conn,
                ementa=ementa or "",
                court=court,
                class_=str(class_name or ""),
            )

        ementa_out, trunc = _truncate(ementa, _EMENTA_MAX)
        return {
            "tribunal": court,
            "classe_numero": f"{class_name or ''} {meta.get('number') or cand.key}".strip(),
            "orgao": organ,
            "relator": rapporteur,
            "datas": {
                "julgamento": meta.get("judgment_date"),
                "publicacao": meta.get("publication_date"),
            },
            "ementa": ementa_out,
            "autoridade": authority_as_dict(auth),
            "rotulo_autoridade": auth.label,
            "regra_autoridade": auth.rule,
            "rules_version": AUTHORITY_RULES_VERSION,
            "url_oficial": cand.url,
            "capture_id": capture_id,
            "nivel_prova": nivel,
            "truncado": trunc,
            **_situacao_precedente(json.dumps(attrs, ensure_ascii=False), auth.attributes.species),
        }

    @_authenticated_output
    def obter_decisao(
        self,
        id: str,
        parte: str = "ementa",
        max_chars: int | None = None,
        offset: int = 0,
        tribunal: str | None = None,
        parte_idx: int | None = None,
        parte_tamanho: int | None = None,
    ) -> dict[str, Any]:
        """Obtém a parte pedida de uma decisão do acervo (decisão 0038).

        Paginação por `offset` e `max_chars` (padrão 8000, máximo 50.000), com `cursor` para continuar.

        Partição determinística (experimental; decisão 0073, seção 7; PARIDADE-1.4, CH1–CH6): com `parte_idx`
        (inteiro >= 0) a resposta traz a parte `parte_idx` do texto canônico, em partes de até `parte_tamanho`
        pontos de código (500 a 10.000; padrão 2.000), com sobreposição fixa de 200 pontos de código, e o campo
        novo `particao`. O corte é sempre entre pontos de código (nunca no meio de um caractere nem de um par
        substituto) e prefere o fim de parágrafo (`\\n\\n`, depois `\\n`) nos últimos 200 pontos de código da
        janela; sem ele, corta no limite da janela. A regra completa está em `freoa_verifica.particao`.
        `parte_idx` junto com `offset` diferente de 0, com `max_chars` informado, ou fora de 0..partes_total-1,
        é `EntradaInvalida` (a mensagem traz `partes_total` quando conhecido); `parte_tamanho` sem `parte_idx`
        também. Sem `parte_idx`, a resposta é a de sempre e `particao` não aparece.
        """
        if parte not in {"ementa", "inteiro_teor", "voto", "certidao"}:
            raise EntradaInvalida(f"parte inválida: {parte!r} (ementa|inteiro_teor|voto|certidao)")
        particionado = parte_idx is not None
        if particionado:
            if isinstance(parte_idx, bool) or not isinstance(parte_idx, int) or parte_idx < 0:
                raise EntradaInvalida(f"parte_idx inválido: {parte_idx!r} (inteiro >= 0)")
            if offset not in (0, None) or max_chars is not None:
                raise EntradaInvalida("parte_idx não se combina com offset diferente de 0 nem com max_chars: "
                                      "use parte_idx e parte_tamanho, ou offset e max_chars")
            if parte_tamanho is None:
                parte_tamanho = _particao.PARTE_TAMANHO_PADRAO
            if (isinstance(parte_tamanho, bool) or not isinstance(parte_tamanho, int)
                    or not _particao.PARTE_TAMANHO_MIN <= parte_tamanho <= _particao.PARTE_TAMANHO_MAX):
                raise EntradaInvalida(f"parte_tamanho inválido: {parte_tamanho!r} "
                                      f"({_particao.PARTE_TAMANHO_MIN} a {_particao.PARTE_TAMANHO_MAX})")
        elif parte_tamanho is not None:
            raise EntradaInvalida("parte_tamanho só vale junto com parte_idx")
        max_chars = max(1, min(int(8000 if max_chars is None else max_chars), 50_000))
        offset = max(0, int(offset or 0))
        court = normalize_court(tribunal).upper() if tribunal else None
        rows = self.conn.execute("SELECT * FROM decision WHERE id=?", (id,)).fetchall()
        if court:
            rows = [r for r in rows if r["court"] == court]
        if not rows:
            # Identidade = tribunal + identificador oficial (decisão 0038): sem tribunal, colisão é ambiguidade.
            sql, args = "SELECT * FROM decision WHERE official_id=?", [id]
            if court:
                sql, args = sql + " AND court=?", [id, court]
            rows = self.conn.execute(sql + " ORDER BY court, id", args).fetchall()
        if not rows:
            # Ausência no banco local não é inexistência do julgado (decisão 0038).
            return {"status": "nao_encontrado_no_acervo", "escopo": "acervo_local", "id": id,
                    **({"tribunal": court} if court else {})}
        uteis = [r for r in rows if not self._decisao_vetada(r["id"])]  # 0106: decisão vetada é ausente, nem em candidatos
        if not uteis:
            return {"status": "parte_indisponivel", "motivo": "OBTENCAO_EM_CAMINHO_VETADO", "id": id,
                    **({"tribunal": court} if court else {}), "texto": None, "capture_id": None}
        rows = uteis
        if len(rows) > 1:
            return {"status": "ambiguous", "motivo": "IDENTIFICADOR_EM_MAIS_DE_UM_REGISTRO", "id": id,
                    "candidatos": [{"id": r["id"], "tribunal": r["court"], "classe": r["class"],
                                    "numero": r["number"]} for r in rows]}
        row = rows[0]
        disponiveis = [r[0] for r in self.conn.execute(
            "SELECT DISTINCT kind FROM decision_document WHERE decision_id=? AND COALESCE(text,'')!='' ORDER BY kind",
            (row["id"],))]
        doc = self.conn.execute(
            "SELECT * FROM decision_document WHERE decision_id=? AND kind=? "
            "ORDER BY created_at DESC LIMIT 1",
            (row["id"], parte),
        ).fetchone()
        base = {
            "id": row["id"],
            "tribunal": row["court"],
            "classe": row["class"],
            "numero": row["number"],
            "orgao": row["organ"],
            "relator": row["rapporteur"],
            "parte": parte,
            "parte_solicitada": parte,
            "partes_disponiveis": disponiveis,
            "autoridade_label": row["authority_label"],
            **_situacao_precedente(row["authority_attrs_json"],
                                   _especie_gravada(row["authority_attrs_json"])),
        }
        if doc is None or not (doc["text"] or ""):
            # Parte ausente nunca é substituída por outro documento sob o rótulo pedido (decisão 0038, A1).
            try:
                integra_motivo = (json.loads(row["authority_attrs_json"] or "{}").get("integra_motivo")
                                  if parte == "inteiro_teor" else None)
            except ValueError:
                integra_motivo = None
            return {**base, "status": "parte_indisponivel", "motivo": "PARTE_NAO_CAPTURADA",
                    **({"motivo_integra": integra_motivo} if integra_motivo else {}),
                    "parte_entregue": None, "texto": None, "capture_id": None}
        text = doc["text"]
        self._authenticate_capture(doc["capture_id"])
        if particionado:
            try:
                p = _particao.particionar(text, parte_idx, parte_tamanho)
            except IndexError as exc:
                raise EntradaInvalida(str(exc)) from None
            truncado = p.intervalo[1] < len(text)
            return {
                **base,
                "status": "encontrada",
                "parte_entregue": doc["kind"],
                "texto": p.texto_parte,
                "truncado": truncado,
                "offset": p.intervalo[0],
                "max_chars": parte_tamanho,
                "cursor": str(p.intervalo[1]) if truncado else None,
                "capture_id": doc["capture_id"],
                "particao": p.como_dict(),
            }
        slice_ = text[offset : offset + max_chars]
        truncado = offset + max_chars < len(text)
        return {
            **base,
            "status": "encontrada",
            "parte_entregue": doc["kind"],
            "texto": slice_,
            "truncado": truncado,
            "offset": offset,
            "max_chars": max_chars,
            "cursor": str(offset + max_chars) if truncado else None,
            "capture_id": doc["capture_id"],
        }

    # ------------------------------------------------------------------
    # CVM / BCB
    # ------------------------------------------------------------------

    @_authenticated_output
    def buscar_normas_cvm(self, q: str, tipo: str | None = None) -> dict[str, Any]:
        return self._rebaixar_resultado(self._buscar_normas("cvm_normas", q, tipo))

    @_authenticated_output
    def buscar_normas_bcb(self, q: str, tipo: str | None = None) -> dict[str, Any]:
        return self._rebaixar_resultado(self._buscar_normas("bcb", q, tipo))

    def _rebaixar_resultado(self, res: dict[str, Any]) -> dict[str, Any]:
        itens = [self._rebaixar_busca(i) for i in res.get("itens") or []]
        ni = sum(1 for i in itens if i.get("nao_indexado"))
        if itens and ni > res.get("nao_indexados", 0):
            res.update(itens=itens, nao_indexados=ni, indexados=len(itens) - ni,
                       status="parcial" if res.get("status") == "ok" else res.get("status"))
        return res

    def _buscar_normas(self, source: str, q: str, tipo: str | None, *,
                       max_indexar: int = 5, orcamento_s: float = 20.0) -> dict[str, Any]:
        if self._offline():
            return {"status": "indisponivel", "motivo": "offline", "itens": [], "total": 0, "truncado": False, "offline": True}
        prazo = time.monotonic() + orcamento_s
        try:
            filtros = {"tipo": tipo} if tipo else {}
            connector = self._get(source)
            if hasattr(connector, "search_paginado"):
                cands = _com_prazo(prazo, connector.search_paginado, q, max_paginas=4, **filtros)
            else:
                cands = _com_prazo(prazo, connector.search, q, **filtros)
        except Unavailable as exc:
            return {"status": "indisponivel", "motivo": exc.reason, "reason_code": exc.reason, "itens": [],
                    "fonte": {"status": "unavailable", "motivo": exc.reason, **exc.classificacao()},
                    **exc.classificacao()}
        except Exception as exc:  # noqa: BLE001
            motivo = f"{type(exc).__name__}:{exc}"[:200]
            return {"status": "indisponivel", "motivo": motivo, "reason_code": motivo, "itens": []}
        itens = []
        falhas = []
        nao_indexados = 0
        interrompida: Unavailable | None = None
        for n, c in enumerate(cands):
            if interrompida is not None or n >= max_indexar or time.monotonic() >= prazo:  # 0024: parcial declarada
                nao_indexados += 1
                itens.append({"titulo": c.title, "chave": c.key, "url": c.url, "trecho": c.snippet or "",
                              "capture_id": None, "metadados": c.metadata, "nao_indexado": True,
                              **({"motivo": interrompida.reason} if interrompida else {})})
                continue
            try:
                item = _com_prazo(prazo, self._index_candidate_legis, connector, c)
            except Unavailable as exc:
                if exc.reason != "orcamento":
                    # Desafio, recusa ou fonte fora: nenhum pedido a mais à fonte, falha declarada (FIX17/F-23).
                    interrompida = exc
                    falhas.append({"chave": c.key, "url": c.url, "status": "unavailable", "motivo": exc.reason,
                                   **exc.classificacao()})
                    continue
                item = {"capture_id": None, "motivo": "orcamento"}  # abandonada: nada parcial é confirmado
                # A espera pode voltar antes do relógio (Windows): o orçamento declarado esgotado vale como esgotado.
                prazo = min(prazo, time.monotonic())
            if not item.get("capture_id") and time.monotonic() >= prazo:  # orçamento estourou no item
                nao_indexados += 1
                itens.append({"titulo": c.title, "chave": c.key, "url": c.url, "trecho": c.snippet or "",
                              "capture_id": None, "metadados": c.metadata, "nao_indexado": True,
                              "motivo": "orcamento"})
                continue
            if not item.get("capture_id"):
                falhas.append({"chave": c.key, "url": c.url, "status": "unavailable",
                               "motivo": item.get("motivo") or "captura_indisponivel",
                               **{k: item[k] for k in ("categoria", "evidencia_indisponibilidade") if k in item}})
                continue
            itens.append({
                "titulo": c.title,
                "chave": c.key,
                "url": c.url,
                "trecho": item["trecho"],
                "capture_id": item["capture_id"],
                "metadados": c.metadata,
            })
        status = ("parcial" if itens else "indisponivel") if falhas else "ok"
        truncado = bool(getattr(cands, "truncado", False))  # A9
        motivo_parcial = getattr(cands, "parcial_motivo", None)  # contador_divergente, laco_paginacao (Task 6.1)
        if (nao_indexados or truncado or motivo_parcial) and status == "ok":  # decisão 0024
            status = "parcial"
        fonte = ({"status": "unavailable", "motivo": interrompida.reason, **interrompida.classificacao()}
                 if interrompida else {"status": "ok", "motivo": None})
        return {"status": status, "itens": itens, "total": getattr(cands, "total", len(cands)),
                "falhas": falhas, "indexados": len(itens) - nao_indexados, "nao_indexados": nao_indexados,
                "truncado": truncado, "fonte": fonte,
                **({"motivo_parcial": motivo_parcial} if motivo_parcial else {}),
                **({"motivo": interrompida.reason, **interrompida.classificacao()} if interrompida else {})}

    # ------------------------------------------------------------------
    # Evidência / fontes / sync
    # ------------------------------------------------------------------

    @_authenticated_output
    def obter_evidencia(
        self,
        capture_id: str,
        offset: int = 0,
        max_chars: int = 4000,
    ) -> dict[str, Any]:
        offset = max(0, int(offset))
        max_chars = max(1, min(int(max_chars), 50_000))
        cap = repo.get_capture(self.conn, capture_id)
        if cap is None:
            return {"status": "inexistente", "capture_id": capture_id}
        recibo_assistido = None
        if cap.get("modalidade_acesso") in {"sessao_assistida", "navegador_automatizado"} or cap.get("assistida_json") is not None or (
            cap.get("procedencia") == "sessao_assistida"
            and (cap.get("modalidade_acesso") is not None or cap.get("assistida_json") is not None)
        ):
            from freoa_verifica.assistida.perfis import (
                conferir_recibo_assistido, conferir_referencia_assistida, identificador_presente,
            )

            try:
                recibo_assistido = json.loads(cap["assistida_json"])
                if cap.get("modalidade_acesso") == "navegador_automatizado":
                    repo.conferir_recibo_navegador(cap)
                    v = None
                else:
                    v = conferir_recibo_assistido(recibo_assistido, cap["source_id"], cap["final_url"])
                if v is not None:
                    if not identificador_presente(v.get("metadados_capture_id")):
                        raise ValueError
                    a = self.conn.execute("SELECT * FROM capture WHERE id=?", (v["metadados_capture_id"],)).fetchone()
                    conferir_referencia_assistida(v, a)
            except (ValueError, TypeError, KeyError):
                return {"status": "indisponivel", "capture_id": capture_id, "motivo": "recibo_assistido_invalido"}
        self._authenticate_capture(capture_id)
        try:
            body = blobs.get_blob(cap["sha256"], home=self.home)
        except Exception:  # noqa: BLE001
            return {
                "status": "indisponivel",
                "capture_id": capture_id,
                "motivo": "blob_ausente",
                "metadados": {
                    "url": cap.get("url"),
                    "final_url": cap.get("final_url"),
                    "fetched_at": cap.get("fetched_at"),
                    "sha256": cap.get("sha256"),
                    "mime": cap.get("mime"),
                    "status_http": cap.get("status"),
                    "source_id": cap.get("source_id"),
                    "size": cap.get("size"),
                },
            }
        from freoa_verifica.texto_resposta import texto_para_exibicao

        try:  # mesma interpretação da captura, pelo Content-Type do recibo (0063, 0064); exibição nunca falha
            ctype = cap.get("content_type") or (json.loads(cap.get("headers_json") or "{}") or {}).get("content-type")
        except (ValueError, AttributeError):
            ctype = None
        # Sem Content-Type: só os bytes, como prova degradada declarada (0065); o MIME gravado não é Content-Type.
        # Padrão da fonte só se a reconstrução o conferiu e registrou no derivado (0065, emenda).
        conferida = None
        if not ctype:
            der = self.conn.execute(
                "SELECT interpretacao_origem, interpretacao_codificacao FROM parsed_document WHERE capture_id=?",
                (capture_id,),
            ).fetchone()
            if der is not None and der[0] == ORIGEM_LEGADO_CONFERIDO:
                if der[1] is None:
                    return {
                        "status": "indisponivel",
                        "capture_id": capture_id,
                        "motivo": "interpretacao_divergente",
                        "metadados": {
                            "url": cap.get("url"),
                            "final_url": cap.get("final_url"),
                            "fetched_at": cap.get("fetched_at"),
                            "sha256": cap.get("sha256"),
                            "mime": cap.get("mime"),
                            "status_http": cap.get("status"),
                            "source_id": cap.get("source_id"),
                            "size": cap.get("size"),
                        },
                    }
                padrao = interpretar_legado_padrao(body, cap.get("source_id"))
                if padrao is None or padrao.codificacao != der[1]:
                    return {
                        "status": "indisponivel",
                        "capture_id": capture_id,
                        "motivo": "interpretacao_divergente",
                        "metadados": {
                            "url": cap.get("url"),
                            "final_url": cap.get("final_url"),
                            "fetched_at": cap.get("fetched_at"),
                            "sha256": cap.get("sha256"),
                            "mime": cap.get("mime"),
                            "status_http": cap.get("status"),
                            "source_id": cap.get("source_id"),
                            "size": cap.get("size"),
                        },
                    }
                conferida = padrao
        if cap.get("origem_da_codificacao") == ORIGEM_PADRAO_FONTE:
            from freoa_verifica.texto_resposta import interpretar
            from freoa_verifica.transport import RespostaInvalida

            try:
                decisao = interpretar(body, ctype, fonte=cap["source_id"])
                if (decisao.codificacao, decisao.origem) != (cap.get("codificacao"), cap["origem_da_codificacao"]):
                    raise ValueError
            except (RespostaInvalida, ValueError):
                return {
                    "status": "indisponivel", "capture_id": capture_id, "motivo": "interpretacao_divergente",
                    "metadados": {
                        "url": cap.get("url"), "final_url": cap.get("final_url"),
                        "fetched_at": cap.get("fetched_at"), "sha256": cap.get("sha256"),
                        "mime": cap.get("mime"), "status_http": cap.get("status"),
                        "source_id": cap.get("source_id"), "size": cap.get("size"),
                    },
                }
            text = decisao.texto
        else:
            text = conferida.texto if conferida is not None else texto_para_exibicao(body, ctype)
        if not text:
            text = f"[binário {cap.get('mime') or 'application/octet-stream'}; {len(body)} bytes]"
        slice_ = text[offset : offset + max_chars]
        truncado = offset + max_chars < len(text)
        envolto = envolver(slice_)
        from freoa_verifica.connectors.normas_leg import ATRIBUICAO
        return {
            "status": "encontrada",
            "capture_id": capture_id,
            "metadados": {
                "url": cap.get("url"),
                "final_url": cap.get("final_url"),
                "fetched_at": cap.get("fetched_at"),
                "sha256": cap.get("sha256"),
                "mime": cap.get("mime"),
                "status_http": cap.get("status"),
                "source_id": cap.get("source_id"),
                "size": cap.get("size"),
            },
            "texto": envolto,
            **({"proveniencia": {"procedencia": cap.get("procedencia"),
                                   "modalidade_acesso": cap["modalidade_acesso"],
                                   "recibo": recibo_assistido}}
               if recibo_assistido is not None else {}),
            "truncado": truncado,
            "offset": offset,
            "max_chars": max_chars,
            "cursor": str(offset + max_chars) if truncado else None,
            **({"atribuicao": self._atribuicao_camara(text, cap["sha256"], cap["url"], cap["fetched_at"])}
               if cap.get("source_id") == "camara_legin" else {}),
            **({"atribuicao": {"texto": ATRIBUICAO}}
               if cap.get("source_id") == "normas_leg" else {}),
            **({} if ctype else {"proveniencia": {
                "interpretacao": ORIGEM_LEGADO_CONFERIDO if conferida is not None else ORIGEM_LEGADO}}),
            **({"proveniencia": {**(_proveniencia(cap) or {}),
                                 **({"recibo": recibo_assistido} if recibo_assistido is not None else {})}}
               if cap.get("origem_da_codificacao") == ORIGEM_PADRAO_FONTE else {}),
        }

    def _capacidade_e_recorte(self, cid: str, coverage: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Capacidade (acervo/ao_vivo/ambos/nenhuma) e recorte do acervo instalado da fonte (aditivo, experimental).

        Tribunal: decisões do acervo e período; demais fontes: capturas oficiais. `0` é acervo instalado vazio
        (medido), não desconhecido. `ao_vivo` de tribunal é a busca textual ao vivo; consulta pontual por número
        não entra nessa conta."""
        if cid in _JURIS_CONNECTORS:
            ac = self._acervo_do_tribunal(normalize_court(cid))
            n = ac["n"]
            recorte = {"decisoes": n, "desde": (ac["recorte"] or {}).get("desde"),
                       "ate": (ac["recorte"] or {}).get("ate"), "capturado_em": ac["capturado_em"]}
            vivo = bool(coverage.get("busca_textual_ao_vivo", coverage.get("busca_textual")))
        else:
            n, capturado = self.conn.execute(
                "SELECT COUNT(*), MAX(fetched_at) FROM capture WHERE source_id=?", (cid,)).fetchone()
            recorte = {"capturas": n, "capturado_em": capturado}
            vivo = cid != "planalto" and (cid != "camara_legin" or self._camara_ativada())  # legado / ativação pendente
        return ("ambos" if n and vivo else "acervo" if n else "ao_vivo" if vivo else "nenhuma"), recorte

    def obter_registro(
        self,
        run_id: str,
        evidencias: list[dict[str, Any]] | None = None,
        fundamento_temporal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Registro local da operação de verificação (decisão 0075, 3.4)."""
        from freoa_verifica.registro import chave_da_conexao, hmac_com_chave, legado_autenticado

        chave_da_operacao: list[bytes] = []  # lida UMA vez: autentica o registro e calcula todo compromisso da operação

        def hmac_entrada(conn, campo, valor, *, leitura=True):
            # C9: leitura da chave sem escrita; chave ilegível ou ausente não confere (nunca levanta).
            try:
                if not chave_da_operacao:
                    chave_da_operacao.append(chave_da_conexao(conn, leitura=leitura))
                return hmac_com_chave(chave_da_operacao[0], campo, valor)
            except (RuntimeError, ValueError, TypeError, OSError):  # OSError: acesso negado, pasta no lugar, falha de leitura
                return None

        def invalido(run, motivo):
            return {
                "status": "encontrada",
                "run_id": run,
                "ferramenta": None,
                "criado_em": None,
                "politica": None,
                "parametros": None,
                "estado": None,
                "evidencias": None,
                "fundamento_temporal": None,
                "integridade": {"algoritmo": "hmac-sha256", "confere": False, "motivo": motivo},
                "confere_evidencias": None,
                "confere_fundamento": None,
            }

        if not run_id or not isinstance(run_id, str):
            return {"status": "inexistente", "run_id": run_id}

        try:
            run_id.encode("utf-8")
        except UnicodeEncodeError:  # substituto isolado: nunca chega ao SQLite nem volta na resposta (#160)
            return invalido(ascii(run_id), "IDENTIFICADOR_NAO_CODIFICAVEL")

        try:
            row = self.conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
        except sqlite3.OperationalError as exc:
            if "decode" not in str(exc).lower():  # texto que não é UTF-8 na linha: adulteração, não falha de acesso
                raise
            existe = self.conn.execute("SELECT 1 FROM run WHERE id=?", (run_id,)).fetchone()
            return invalido(run_id, "ESTRUTURA_INVALIDA") if existe else {"status": "inexistente", "run_id": run_id}
        if row is None:
            return {"status": "inexistente", "run_id": run_id}

        # Tipo SQLite e estrutura de TODAS as colunas lidas, antes de qualquer serialização ou acesso: o que não é
        # texto (ou nulo) ou é JSON inválido vira resposta controlada de integridade inválida, sem montar o documento do
        # MAC a partir de conteúdo não confiável. A confirmação sem conteúdo adia apenas sua forma canônica para o veto.
        campos = _campos_do_registro(row)
        tem_marca = None
        if campos is None:
            try:
                tem_marca = self.conn.execute("SELECT 1 FROM capture_marca LIMIT 1").fetchone() is not None
            except sqlite3.Error:
                return invalido(run_id, "ESTRUTURA_INVALIDA")
            if tem_marca:
                campos = _campos_da_confirmacao_para_veto(row)
        if campos is None:
            return invalido(run_id, "ESTRUTURA_INVALIDA")
        confere_mac: bool | None = None
        if row["registro_mac"] is None:
            # C8: `null` (legado) só para o que a âncora autenticada lista; novo sem MAC não confere.
            confere_mac = None if legado_autenticado(self.conn, row["id"]) else False
        else:
            doc_mac = {c: row[c] for c in _COLUNAS_DO_MAC}
            recalculado = hmac_entrada(self.conn, "registro", json.dumps(doc_mac, ensure_ascii=False, sort_keys=True))
            confere_mac = bool(recalculado is not None and hmac.compare_digest(
                row["registro_mac"].encode("utf-8"), recalculado.encode("utf-8")))

        if confere_mac is False:
            return invalido(row["id"], "MAC_NAO_CONFERE")
        res_json, req_json = campos["result"], campos["request"]

        if row["evidencias_claro"] is not None:
            politica = "completo"
        elif res_json.get("registro") == "sem_conteudo" or req_json.get("registro") == "sem_conteudo":
            politica = "sem_conteudo"
        else:
            politica = "completo"

        parametros = req_json

        estado = {
            d: {
                "status": _status_da_dimensao(res_json, d),
                "reason_code": res_json[d].get("reason_code") if isinstance(res_json.get(d), dict) else None,
            }
            for d in ("identity", "text", "temporal", "support")
        }

        # 0106: registro anterior à marca (o imutável fica como está; muda só a leitura). O registro não guarda qual
        # dimensão cada recibo sustenta nem a decisão consultada: regra conservadora, toda dimensão `verified` sai `unknown`.
        vetado_no_registro = self._registro_com_vinculo_vetado(campos, politica, hmac_entrada, tem_marca=tem_marca)
        if vetado_no_registro is not False:
            motivo = "OBTENCAO_EM_CAMINHO_VETADO" if vetado_no_registro else "CONFERENCIA_DO_VETO_INDISPONIVEL"
            for d in ("identity", "text", "temporal", "support"):
                if estado[d]["status"] == "verified":
                    estado[d] = {"status": "unknown", "reason_code": motivo}

        if politica == "completo":
            evidencias_out = campos["evidencias_claro"]
            if isinstance(evidencias_out, list):  # 0106: registro anterior à marca não republica recibo marcado
                evidencias_out = [e for e in evidencias_out
                                  if not (isinstance(e, dict) and e.get("capture_id") and self._recibo_vetado(e["capture_id"]))]
            fundamento_out = campos["fundamento_claro"]
            if "fontes_consultadas" in res_json:
                estado["fontes_consultadas"] = res_json["fontes_consultadas"]
                estado["status"] = res_json.get("status")
                estado["motivo"] = res_json.get("motivo")
        else:
            evidencias_out = None
            fundamento_out = None

        confere_evidencias = None
        if evidencias is not None:
            compromissos = set(campos["compromissos"])
            confere_evidencias = []
            for e in evidencias:
                if not isinstance(e, dict) or not (e.get("capture_id") and e.get("sha256") and e.get("url")):
                    confere_evidencias.append({
                        "capture_id": e.get("capture_id") if isinstance(e, dict) else None,
                        "confere": False,
                    })
                    continue
                tup = {
                    "capture_id": e.get("capture_id"),
                    "sha256": e.get("sha256"),
                    "url": e.get("url"),
                }
                h = hmac_entrada(self.conn, "evidencia", json.dumps(tup, ensure_ascii=False, sort_keys=True))
                vetado = self._recibo_vetado(e.get("capture_id"))  # 0106: a tripla de recibo marcado não confere
                confere_evidencias.append({
                    "capture_id": e.get("capture_id"),
                    "confere": bool(h in compromissos) and not vetado,
                    **({"motivo": "OBTENCAO_EM_CAMINHO_VETADO"} if vetado else {}),
                })

        confere_fundamento = None
        if fundamento_temporal is not None:
            ft_canon = json.dumps(fundamento_temporal, ensure_ascii=False, sort_keys=True)
            h_ft = hmac_entrada(self.conn, "fundamento_temporal", ft_canon)
            confere_fundamento = bool(row["fundamento_compromisso"] is not None and h_ft == row["fundamento_compromisso"])

        return {
            "status": "encontrada",
            "run_id": row["id"],
            "ferramenta": row["ferramenta"] or "verificar_citacao",
            "criado_em": row["created_at"],
            "politica": politica,
            "parametros": parametros,
            "estado": estado,
            "evidencias": evidencias_out,
            "fundamento_temporal": fundamento_out,
            "integridade": {
                "algoritmo": "hmac-sha256",
                "confere": confere_mac,
            },
            "confere_evidencias": confere_evidencias,
            "confere_fundamento": confere_fundamento,
            **({"invalidado_por": "0106"} if vetado_no_registro is not False else {}),
            **({"conferencia_veto": "indisponivel"} if vetado_no_registro is None else {}),
        }

    def listar_fontes(self) -> dict[str, Any]:
        from freoa_verifica.assistida.indicacao import cobertura, rotulo_sessao_assistida

        fontes = []
        for cid, cls in registry().items():
            coverage = dict(getattr(cls, "coverage", {}) or {})
            coverage["acesso"] = cobertura(self.conn, cid)
            last = self._last_health.get(cid)
            circuit = []
            for host in getattr(cls, "hosts", frozenset()):
                br = _CIRCUIT_BREAKERS.get(host)
                if br is None:
                    circuit.append({"host": host, "estado": "fechado", "falhas": 0})
                else:
                    aberto = br.opened_at is not None
                    circuit.append(
                        {
                            "host": host,
                            "estado": "aberto" if aberto else "fechado",
                            "falhas": br.failures,
                        }
                    )
            capacidade, recorte = self._capacidade_e_recorte(cid, coverage)
            fontes.append(
                {
                    "id": cid,
                    "autoridade": getattr(cls, "authority", cid),
                    "capacidade": capacidade,
                    "recorte_acervo": recorte,
                    "tipos_documento": _tipos_documento(coverage),
                    "sessao_assistida": rotulo_sessao_assistida(cid),
                    "cobertura": coverage,
                    "ultimo_health": last,
                    "circuito": circuit,
                }
            )
        rotas = self._carregar_qualificacao_rotas()
        qualificacao = _qualificacao.anexar_rotas(self._carregar_qualificacao(), rotas)
        return {
            "fontes": fontes,
            "total": len(fontes),
            "contrato": CONTRATO_VERSAO,
            "qualificacao": qualificacao,
            "qualificacao_rotas": rotas,
            "avisos_incidente": self._carregar_avisos_incidente(),
        }

    def _carregar_qualificacao(self) -> list[dict[str, Any]]:
        try:
            from importlib.resources import files
            raw = files("freoa_verifica").joinpath("data/qualificacao.json").read_text(encoding="utf-8")
            return json.loads(raw)
        except (OSError, ValueError, TypeError):
            _log.warning("falha ao carregar qualificacao.json", exc_info=True)
            return []

    def _carregar_qualificacao_rotas(self) -> list[dict[str, Any]]:
        """A3 (IL.3-a): matriz de capacidades por rota; sem apuração, tudo `nao_apurada`."""
        try:
            from importlib.resources import files
            raw = files("freoa_verifica").joinpath("data/qualificacao_rotas.json").read_text(encoding="utf-8")
        except OSError:
            _log.warning("falha ao carregar qualificacao_rotas.json", exc_info=True)
            return []
        return _qualificacao.carregar(raw)

    def _carregar_avisos_incidente(self) -> list[dict[str, Any]]:
        avisos: list[dict[str, Any]] = []
        try:
            from importlib.resources import files
            raw = files("freoa_verifica").joinpath("data/avisos_incidente.json").read_text(encoding="utf-8")
            avisos.extend(json.loads(raw))
        except (OSError, ValueError, TypeError):
            _log.warning("falha ao carregar avisos_incidente.json do pacote", exc_info=True)

        if self.home:
            home_avisos_path = Path(self.home) / "avisos_incidente.json"
            if home_avisos_path.is_file():
                try:
                    conteudo = json.loads(home_avisos_path.read_text(encoding="utf-8"))
                    if isinstance(conteudo, list):
                        for item in conteudo:
                            if self._validar_aviso_incidente(item):
                                avisos.append(item)
                            else:
                                _log.warning("aviso de incidente invalido descartado: %r", item)
                    else:
                        _log.warning("<home>/avisos_incidente.json deve ser uma lista JSON")
                except (OSError, ValueError, TypeError):
                    _log.warning("falha ao ler <home>/avisos_incidente.json", exc_info=True)
        return avisos

    @staticmethod
    def _validar_aviso_incidente(item: Any) -> bool:
        if not isinstance(item, dict):
            return False
        if not isinstance(item.get("id"), str) or not item["id"]:
            return False
        if not isinstance(item.get("data"), str) or not item["data"]:
            return False
        if not isinstance(item.get("versoes_afetadas"), list) or not all(
            isinstance(v, str) for v in item["versoes_afetadas"]
        ):
            return False
        if item.get("acao") not in ("retirada", "correcao"):
            return False
        if not isinstance(item.get("descricao"), str):
            return False
        if not isinstance(item.get("referencia"), str):
            return False
        return True

    def sincronizar(
        self,
        fontes: list[str] | None = None,
        desde: str | None = None,
        *,
        semente: bool = False,
        max_itens: int | None = None,
    ) -> dict[str, Any]:
        if semente:
            from freoa_verifica.semente import SementeSync

            def _progress(msg: str) -> None:
                print(f"[sync] {msg}", file=sys.stderr, flush=True)

            engine = SementeSync(
                self,
                max_itens=max_itens,
                fontes=fontes,
                progress=_progress,
            )
            return engine.run()

        alvos = fontes or ["stj", "tcu", "cvm_colegiado", "cvm_normas"]
        relatorio = []
        for cid in alvos:
            if cid not in registry():
                relatorio.append({"fonte": cid, "status": "desconhecida"})
                continue
            if cid == "normas_leg" and not self._rota_admitida(cid):
                relatorio.append({"fonte": cid, "status": "fora_do_escopo_do_home"})
                continue
            try:
                exigir_nova_captura(cid)
                conn_obj = self._get(cid)
                if hasattr(conn_obj, "sync"):
                    kwargs: dict[str, Any] = {}
                    if desde and cid == "stj":
                        kwargs["desde"] = desde
                    if max_itens is not None and cid == "tcu":
                        kwargs["quantidade"] = min(100, max_itens)
                        kwargs["max_pages"] = max(1, (max_itens + 99) // 100)
                    if cid == "stj" and getattr(conn_obj, "sync_state", 1) is None:
                        # 0106: o sync comum usa os checkpoints do home (como a semente); sem eles, todo mês é revalidado
                        from freoa_verifica.semente import SyncState
                        conn_obj.sync_state = SyncState(self.conn)
                        conn_obj.resource_dir = self.home / "stj-resources"
                    result = conn_obj.sync(**kwargs)
                    # Com estado de sincronização (semente anterior na mesma instância), a falha por recurso fica
                    # em last_failures: a fonte não é declarada "ok" por silêncio (FIX17/F-23).
                    falhas = list(getattr(conn_obj, "last_failures", None) or [])
                    avisos = list(getattr(conn_obj, "last_warnings", None) or [])  # avisos não mudam o status
                    relatorio.append({"fonte": cid, "status": "parcial" if falhas else "ok",
                                      "resultado": str(result)[:200],
                                      **({"avisos": [{"chave": k, "aviso": m} for k, m in avisos[:20]]} if avisos else {}),
                                      **({"falhas": [{"chave": k, "motivo": m} for k, m in falhas[:20]]}
                                         if falhas else {})})
                else:
                    # busca índice leve
                    cands = conn_obj.search(desde or "lei",)
                    relatorio.append(
                        {"fonte": cid, "status": "ok", "candidatos": len(cands)}
                    )
            except Unavailable as exc:
                relatorio.append({"fonte": cid, "status": "indisponivel", "motivo": exc.reason,
                                  **exc.classificacao()})
            except Exception as exc:  # noqa: BLE001
                relatorio.append({"fonte": cid, "status": "erro", "motivo": str(exc)[:200]})
        return {"sincronizado_em": _now_iso(), "fontes": relatorio}

    def bench(self, gold: str | Path) -> dict[str, Any]:
        from freoa_verifica.bench import run_bench

        return run_bench(self, gold)

    def doctor(self, *, offline: bool = False) -> dict[str, Any]:
        from freoa_verifica import __version__
        from freoa_verifica.windows_package import home_virtualizado

        virtualizado = home_virtualizado(self.home)
        checks: list[dict[str, Any]] = [
            {"nome": "versao", "status": "ok", "detalhe": __version__},
            {
                "nome": "home",
                "status": "alerta" if virtualizado else ("ok" if self.home.is_dir() else "falha"),
                "detalhe": "home_virtualizado" if virtualizado else str(self.home),
            },
            {
                "nome": "banco",
                "status": "ok",
                "detalhe": str(self.home / "verifica.sqlite3"),
            },
        ]
        try:
            velho = _acervo.envelhecimento(self.conn)
            checks.append({"nome": "acervo_idade", "status": "alerta" if velho else "ok",
                           "detalhe": velho or f"capturas legislativas com até {_acervo.IDADE_RENOVACAO_DIAS} dias"})
        except sqlite3.Error as exc:
            checks.append({"nome": "acervo_idade", "status": "falha", "detalhe": str(exc)[:200]})
        try:
            n = self.conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
            checks.append({"nome": "migracoes", "status": "ok", "detalhe": f"{n} versões"})
        except Exception as exc:  # noqa: BLE001
            checks.append({"nome": "migracoes", "status": "falha", "detalhe": str(exc)})

        for cid, cls in registry().items():
            if offline:
                checks.append(
                    {
                        "nome": f"fonte:{cid}",
                        "status": "ok",
                        "detalhe": "offline — health não executado",
                        "cobertura": dict(getattr(cls, "coverage", {}) or {}),
                    }
                )
                continue
            if cid == "normas_leg" and not self._rota_admitida(cid):
                checks.append(
                    {
                        "nome": f"fonte:{cid}",
                        "status": "ok",
                        "detalhe": "fora_do_escopo_do_home — health não executado",
                    }
                )
                continue
            try:
                # Uma guarda por fonte: as sondas dela compartilham o bloqueio após desafio/recusa (FIX16/F-17).
                with GuardaExecucao().ativar():
                    exigir_nova_captura(cid)
                    report = self._get(cid).health()
                probes = [
                    {"nome": p.name, "status": p.status, "detalhe": p.detail}
                    for p in report.probes
                ]
                self._last_health[cid] = {
                    "probes": probes,
                    "checked_at": report.checked_at,
                    "saudavel": report.healthy,
                }
                checks.append(
                    {
                        "nome": f"fonte:{cid}",
                        "status": "ok" if report.healthy else "alerta",
                        "detalhe": probes,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                checks.append(
                    {"nome": f"fonte:{cid}", "status": "falha", "detalhe": str(exc)[:200],
                     **(exc.classificacao() if isinstance(exc, Unavailable) else {})}
                )
        provenance = _acervo.installed_provenance(self.home)
        checks.append({"nome": "snapshot_proveniencia",
                       "status": "ok" if provenance.get("vinculado") else "alerta",
                       "detalhe": provenance})
        checks.append(_acervo.verificar_digest_instalado(provenance))
        checks.append(_acervo.attestation_instalacao(provenance))
        aviso = self.acervo_status()
        checks.append({"nome": "acervo", "status": "alerta" if aviso else "ok",
                       "detalhe": aviso or "atende ao manifesto/mínimo"})
        checks.append(_revalidacao.consulta_manutencao(self.home))
        ok = all(c["status"] in {"ok", "alerta"} for c in checks)
        from freoa_verifica.connectors.stj import resumo_atualizacao

        stj_atual = resumo_atualizacao(self.conn)
        return {"status": "ok" if ok else "falha", "verificacoes": checks,
                **({"acervo_incompleto": aviso} if aviso else {}),
                **({"stj_atualizacao": stj_atual} if stj_atual else {})}

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------

    @property
    def _SNAPSHOT_TABLE_COLUMNS(self) -> dict[str, tuple[str, ...]]:
        from freoa_verifica.snapshot import SNAPSHOT_TABLE_COLUMNS

        return SNAPSHOT_TABLE_COLUMNS

    def snapshot_export(self, destino: str | Path) -> dict[str, Any]:
        from freoa_verifica import snapshot as snap

        self.reparar_anos()
        return snap.export_snapshot(self.conn, self.home, destino)

    def acervo_status(self) -> dict[str, Any] | None:
        """Aviso `acervo_incompleto` (C7) ou None quando o acervo atende à referência."""
        if self._acervo_cache is None:
            self._acervo_cache = (True, _acervo.status(self.conn, self.home))
        return self._acervo_cache[1]

    def revalidar_acervo(self, limite: int | None = None) -> dict[str, Any]:
        with _revalidacao.manutencao_normas_leg():
            return _revalidacao.revalidar(self, limite=limite)

    def manter_acervo(self, dias: int = _acervo.IDADE_RENOVACAO_DIAS, limite: int | None = None) -> dict[str, Any]:
        from datetime import datetime, timezone
        from uuid import uuid4

        from freoa_verifica import acervo_semana as historico

        inicio = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        identificador = uuid4().hex
        historico.acrescentar(self.home, {"v": 1, "id": identificador, "inicio": inicio,
                                         "status": "iniciada", "falhas": False})
        try:
            # Duas chamadas de fachada guardadas e independentes (achado 6 das auditorias r1/r2): cada uma abre a própria
            # guarda, com o próprio teto por chamada; `manter_acervo` não abre guarda, para não aninhá-las numa só.
            reval = self.revalidar_acervo(limite=limite)
            renov = self.renovar_acervo(dias=dias, limite=limite)
            fim = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            estados = {reval.get("status"), renov.get("status")}
            contagens = reval.get("contagens") or {}
            progresso = (sum(v for k, v in contagens.items() if k not in ("adiado", "indisponivel"))
                         + len(renov.get("renovadas") or []) + len(renov.get("sem_renovacao") or []))
            if estados == {"ok"}:
                status = "ok"
            elif estados == {"indisponivel"}:
                status = "indisponivel"
            elif estados <= {"ok", "adiado"} and not progresso:
                status = "adiado"  # só adiamentos e nada concluído: não é sucesso
            else:
                status = "parcial"
            falhas_reais = bool(contagens.get("indisponivel")) or bool(renov.get("falhas")) or "indisponivel" in estados
            registro = {
                "inicio": inicio,
                "fim": fim,
                "status": status,
                "falhas": falhas_reais,
                "revalidacao": {"status": reval.get("status"), "contagens": reval.get("contagens"), "obras": reval.get("obras")},
                "renovacao": {"status": renov.get("status"), "candidatas": renov.get("candidatas"),
                              "renovadas": len(renov.get("renovadas") or []), "falhas": renov.get("falhas"),
                              "sem_renovacao": len(renov.get("sem_renovacao") or []),
                              "adiadas": len(renov.get("adiadas") or [])},
            }
            alvo = self.home / "manutencao.json"
            tmp = self.home / "manutencao.json.tmp"
            tmp.write_text(json.dumps(registro, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            os.replace(tmp, alvo)
            historico.acrescentar(self.home, {"v": 1, "id": identificador, **registro})
            return {"status": status, "manutencao": registro, "revalidacao": reval, "renovacao": renov}
        except BaseException as exc:
            try:
                historico.acrescentar(self.home, {
                    "v": 1, "id": identificador, "inicio": inicio,
                    "fim": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    "status": "indisponivel", "falhas": True, "erro": type(exc).__name__,
                })
            except BaseException:  # noqa: BLE001 -- N2: a exceção original sempre prevalece.
                raise exc from None
            raise

    def abrir_normas_leg(self, decisao: str, liberar_recursos_do_parser: bool = False) -> dict[str, Any]:
        from freoa_verifica.connectors.normas_leg import HOST

        escopo = _revalidacao.gravar_escopo(self.home, decisao)
        with _revalidacao.manutencao_normas_leg():
            con = self._get("normas_leg")
        liberado = con.portao().reabrir(decisao)
        recursos = con.portao().liberar_recursos_do_parser(decisao) if liberar_recursos_do_parser else []
        estado = con.portao().estado.bloqueio_do_host(HOST, con.portao().relogio.agora())
        return {"status": "ok", "escopo": escopo, "host_liberado": liberado, "recursos_liberados": recursos,
                "host": estado or {"host": HOST, "bloqueio": None},
                "reaberturas": con.portao().estado.reaberturas(HOST)}

    def renovar_acervo(self, dias: int = _acervo.IDADE_RENOVACAO_DIAS, limite: int | None = None) -> dict[str, Any]:
        """0091: recaptura obras federais envelhecidas ou marcadas `renovacao_pendente` pelos metadados normas.leg."""
        if self._offline():
            return {"status": "indisponivel", "motivo": "offline", "renovadas": [], "falhas": []}
        from datetime import date, timedelta

        corte = (date.today() - timedelta(days=dias)).isoformat()
        velhas = self.conn.execute(
            "SELECT w.id, w.authority, w.kind, w.number, w.year, MAX(c.fetched_at) AS ultima FROM work w "
            "JOIN parsed_document p ON p.work_id=w.id JOIN capture c ON c.id=p.capture_id "
            "WHERE w.authority='federal' AND w.year>0 AND p.candidato_ao_vivo=0 AND p.model_json IS NOT NULL "
            "GROUP BY w.id HAVING ultima < ? ORDER BY ultima", (corte,)).fetchall()
        pendentes = {wid: True for wid in _revalidacao.obras_pendentes(self.conn)}
        por_id = {r["id"]: r for r in velhas}
        for wid in pendentes:
            if wid in por_id:
                continue
            row = self.conn.execute(
                "SELECT w.id, w.authority, w.kind, w.number, w.year, MAX(c.fetched_at) AS ultima FROM work w "
                "JOIN parsed_document p ON p.work_id=w.id JOIN capture c ON c.id=p.capture_id "
                "WHERE w.id=? AND p.candidato_ao_vivo=0 AND p.model_json IS NOT NULL GROUP BY w.id", (wid,)
            ).fetchone()
            if row:
                por_id[wid] = row
        rows = _revalidacao.ordenar_renovacao(self.conn, list(por_id.values()))
        ultimo = _revalidacao.cursor_renovacao(self.conn)
        if ultimo and rows:
            ids = [r["id"] for r in rows]
            if ultimo in ids:
                off = ids.index(ultimo) + 1
                rows = rows[off:] + rows[:off]
        if limite is not None:
            rows = rows[:max(0, int(limite))]
        renovadas, falhas, adiadas, sem_renovacao = [], [], [], []
        ultimo_processado: str | None = _revalidacao.cursor_renovacao(self.conn)
        with _revalidacao.manutencao_normas_leg():
            for r in rows:
                work = WorkKey(r["authority"], r["kind"], r["number"], int(r["year"]))
                obra = {"work_id": r["id"], "obra": f"{work.kind} {work.number}/{work.year}",
                        "captura_anterior": r["ultima"], "pendente": r["id"] in pendentes}
                versao, sinal = _revalidacao.pendencia(self.conn, r["id"])
                try:
                    novo = self._capture_work(work)
                    if isinstance(novo, ResolvedWork) and not (motivo := _nao_renovou(novo, r["ultima"], sinal)):
                        # Sinal novo gravado durante a captura (revalidação concorrente): reavaliar contra ele.
                        if not _revalidacao.desmarcar_se_inalterada(self.conn, r["id"], versao):
                            versao, sinal = _revalidacao.pendencia(self.conn, r["id"])
                            motivo = _nao_renovou(novo, r["ultima"], sinal)
                            if not motivo and not _revalidacao.desmarcar_se_inalterada(self.conn, r["id"], versao):
                                motivo = "pendencia_alterada_durante_a_captura"
                    if isinstance(novo, ResolvedWork) and motivo:
                        # A captura canônica efetiva não é posterior à que a obra tinha (mesmos bytes, monotonia) ou
                        # ao sinal da pendência: nada novo foi lido. A pendência fica; a obra vai para o fim da fila.
                        sem_renovacao.append({**obra, "motivo": motivo, "fetched_at": novo.fetched_at,
                                              "capture_id": novo.capture_id})
                        _revalidacao.registrar_falha_renovacao(self.conn, r["id"])
                        ultimo_processado = r["id"]
                    elif isinstance(novo, ResolvedWork):
                        renovadas.append({**obra, "fonte": novo.source_id, "fetched_at": novo.fetched_at,
                                          "capture_id": novo.capture_id})
                        ultimo_processado = r["id"]
                    else:
                        falhas.append({**obra, "motivo": "sem_rota" if novo is None else "ambigua"})
                        _revalidacao.registrar_falha_renovacao(self.conn, r["id"])
                except SourceUnavailable as exc:
                    if _so_adiamento(exc):
                        # Orçamento da execução esgotado: a obra e as seguintes ficam para a próxima (0092).
                        adiadas.append({**obra, "motivo": exc.reason})
                        break
                    falhas.append({**obra, "motivo": exc.reason[:200]})
                    _revalidacao.registrar_falha_renovacao(self.conn, r["id"])
                except IdentityMismatch:
                    falhas.append({**obra, "motivo": "IDENTIDADE_DIVERGENTE"})
                    _revalidacao.registrar_falha_renovacao(self.conn, r["id"])
        if rows and ultimo_processado:
            _revalidacao.gravar_cursor_renovacao(self.conn, ultimo_processado)
        self._resolver = MemoryResolver()
        self._acervo_cache = None
        if falhas:
            status = "parcial" if renovadas else "indisponivel"
        elif sem_renovacao:
            status = "parcial"  # consultadas sem falha, mas sem captura nova: não é sucesso pleno (0094)
        elif adiadas:
            # Adiada sem nenhuma renovada não é sucesso: nada foi feito nesta execução (0092, Codex r-Debian).
            status = "parcial" if renovadas else "adiado"
        else:
            status = "ok"
        return {"status": status, "dias": dias, "candidatas": len(rows), "renovadas": renovadas, "falhas": falhas,
                "adiadas": adiadas, "sem_renovacao": sem_renovacao, "envelhecimento_restante": _acervo.envelhecimento(self.conn, dias)}

    def reconstruir_acervo(self, com_situacao: bool = False) -> dict[str, Any]:
        """Reconstrói os derivados do home numa cópia e troca o banco só se tudo validar (C6)."""
        return _derivados.reconstruir(self, com_situacao=com_situacao)

    def purgar_execucoes(self, antes: str, apagar_original: bool = False) -> dict[str, Any]:
        """Reconstrói o banco sem as execuções anteriores a `antes` (AAAA-MM-DD)."""
        from freoa_verifica import registro as reg

        if self._read_only:
            return {"status": "erro", "motivo": "somente_leitura"}
        try:
            with self.exclusivo_home():
                self._close_all_conns(strict=True)
                try:
                    return reg.purgar(self.home, antes, apagar_original)
                finally:
                    self._clear_caches()
        except (ValueError, TimeoutError, RuntimeError, OSError) as exc:
            return {"status": "erro", "motivo": str(exc)[:200]}

    def snapshot_install(
        self,
        origem: str | Path | None = None,
        *,
        url: str | None = None,
        aceitar_nao_vinculado: bool = False,
    ) -> dict[str, Any]:
        from freoa_verifica import snapshot as snap

        return snap.install_snapshot(self, origem, url=url, aceitar_nao_vinculado=aceitar_nao_vinculado)

    def snapshot_info(self, origem: str | Path | None = None) -> dict[str, Any]:
        from freoa_verifica import snapshot as snap

        return snap.snapshot_info(self, origem)


# ----------------------------------------------------------------------
# Fachada: validação compartilhada, operações ativas, concorrência, política
# de registro e aviso de acervo. Aplicada a todos os métodos públicos.
# ----------------------------------------------------------------------

_CARAS = frozenset({
    "buscar_legislacao", "resolver_citacao", "obter_dispositivo", "historico_dispositivo",
    "verificar_citacao", "verificar_texto", "pesquisar_jurisprudencia", "obter_decisao",
    "buscar_normas_cvm", "buscar_normas_bcb",
})
_CONTADAS = _CARAS | frozenset({
    "obter_evidencia", "obter_registro", "listar_fontes", "doctor", "sincronizar", "bench", "snapshot_export",
    "snapshot_info", "indexar_obra", "reparar_anos", "reprocessar_capturas",
    "restaurar_identidades_validadas", "reparar_identidades",
})


def _json_tipado(valor: Any, tipo: type | tuple, vazio: Any) -> tuple[bool, Any]:
    """(ok, valor) de uma coluna JSON persistida: ausente/vazia vale `vazio`; inválida ou de outro tipo, não ok."""
    if valor is None or valor == "":
        return True, vazio
    try:
        lido = json.loads(valor)
    except (ValueError, TypeError, RecursionError):
        return False, None
    return (True, lido) if isinstance(lido, tipo) else (False, None)


_COLUNAS_DO_MAC = ("id", "ferramenta", "created_at", "request_hash", "request_json", "result_json",
                   "evidencias_compromissos", "fundamento_compromisso", "evidencias_claro", "fundamento_claro")
_COLUNAS_DO_REGISTRO = _COLUNAS_DO_MAC + ("registro_mac",)
_OBRIGATORIAS_DO_REGISTRO = ("id", "created_at", "request_hash", "request_json")


_CONFIRMACOES_DE_DECISAO = frozenset({"DECISAO_CONFIRMADA_NA_CAPTURA", "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO"})

# Espelha `_decisao_para_verificacao`, após a projeção de `sem_conteudo`.
_FORMA_CANONICA_DECISAO = {
    codigo: {
        com_trecho: {
            "identity": {"status": "verified", "reason_code": codigo},
            "text": {"status": "not_assessed", "reason_code": motivo},
            "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO"},
            "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED"},
        }
        for com_trecho, motivo in ((False, "SEM_TRECHO"), (True, "CONFRONTO_DE_DECISAO_NAO_REALIZADO"))
    }
    for codigo in _CONFIRMACOES_DE_DECISAO
}


def _forma_canonica_decisao(res, request, hmac_vazio, compromissos) -> bool:
    if not isinstance(res, dict) or res.get("registro") != "sem_conteudo":
        return False
    if res.keys() - {"registro", "identity", "text", "temporal", "support", "algo_versions"}:
        return False
    if not isinstance(request, dict) or "trecho_sha256" not in request or not isinstance(hmac_vazio, str):
        return False
    trecho = request["trecho_sha256"]
    if trecho is not None and not isinstance(trecho, str):
        return False
    identidade = res.get("identity")
    codigo = identidade.get("reason_code") if isinstance(identidade, dict) else None
    if not isinstance(codigo, str) or codigo not in _CONFIRMACOES_DE_DECISAO:
        return False
    if compromissos < 1 or (codigo == "DECISAO_CONFIRMADA_NA_CAPTURA" and compromissos != 1):
        return False
    esperado = _FORMA_CANONICA_DECISAO[codigo][trecho is not None and trecho != hmac_vazio]
    return all(isinstance(res.get(d), dict) and res[d] == forma for d, forma in esperado.items())


def _status_da_dimensao(res: dict[str, Any], dimensao: str) -> Any:
    """`status` da dimensão do resultado gravado; dimensão ausente ou que não é objeto não tem status (`None`), nunca exceção."""
    dim = res.get(dimensao)
    return dim.get("status") if isinstance(dim, dict) else None


def _confirma_decisao(res: dict[str, Any]) -> bool:
    ident = res.get("identity")
    if not (isinstance(ident, dict) and ident.get("status") == "verified"):
        return False
    codigo = ident.get("reason_code")
    # `reason_code` ilegível (lista, objeto) num registro legado autenticado: não dá para descartar a confirmação,
    # então conta como confirmação (em `sem_conteudo` a conferência fica indisponível; nunca exceção).
    return not isinstance(codigo, str) or codigo in _CONFIRMACOES_DE_DECISAO


def _campos_da_confirmacao_para_veto(row) -> dict[str, Any] | None:
    """Adia só a validação da forma canônica; o MAC continua calculado sobre a linha original."""
    if any(not isinstance(row[coluna], str) for coluna in ("request_json", "result_json")):
        return None  # valida o tipo SQLite original das duas colunas substituídas na cópia
    ok, res = _json_tipado(row["result_json"], dict, {})
    ok_req, req = _json_tipado(row["request_json"], dict, {})
    req = req if ok_req else {}
    if not ok or row["evidencias_claro"] is not None or not _confirma_decisao(res):
        return None
    if res.get("registro") != "sem_conteudo" and req.get("registro") != "sem_conteudo":
        return None
    # A cópia permite validar as demais colunas sem apagar a forma original que a regra deve recusar.
    copia = dict(row)
    copia["request_json"] = "{}"
    copia["result_json"] = json.dumps({
        **res, **{d: {} for d in ("text", "temporal", "support") if not isinstance(res.get(d), dict)},
    }, ensure_ascii=False)
    campos = _campos_do_registro(copia)
    if campos is not None:
        campos.update(result=res, request=req)
    return campos


def _capture_ids_do_resultado(res: dict[str, Any]) -> tuple[set[str], bool]:
    """`capture_id` das evidências do resultado gravado, no mesmo conjunto de lugares de `persistir_resultado`.
    O segundo valor é `True` se algum identificador não é texto (ilegível: a conferência fica indisponível)."""
    grupos: list[Any] = [(res.get(d) or {}).get("evidence") or [] for d in ("identity", "text", "temporal", "support")]
    anterior = res.get("ultima_versao_oficial_anterior")
    grupos.append([res.get("evidencia"), anterior.get("evidencia") if isinstance(anterior, dict) else None])
    cadeia = res.get("cadeia_alteracoes")
    grupos.append([i.get("evidencia") for i in cadeia if isinstance(i, dict)] if isinstance(cadeia, list) else [])
    brutos = [e.get("capture_id") for g in grupos if isinstance(g, list) for e in g
              if isinstance(e, dict) and e.get("capture_id") is not None and e.get("capture_id") != ""]
    return {c for c in brutos if isinstance(c, str)}, any(not isinstance(c, str) for c in brutos)


def _campos_do_registro(row) -> dict[str, Any] | None:
    """Estrutura validada das colunas de `run` lidas pela conferência; `None` se qualquer uma tem tipo SQLite
    inesperado (BLOB, inteiro, real), falta, ou carrega JSON inválido ou malformado."""
    for coluna in _COLUNAS_DO_REGISTRO:
        valor = row[coluna]
        if valor is None and coluna in _OBRIGATORIAS_DO_REGISTRO:
            return None
        if valor is not None and not isinstance(valor, str):
            return None
    ok_res, res = _json_tipado(row["result_json"], dict, {})
    ok_req, req = _json_tipado(row["request_json"], dict, {})
    ok_ev, ev = _json_tipado(row["evidencias_claro"], list, [])
    ok_ft, ft = _json_tipado(row["fundamento_claro"], dict, None)
    ok_co, co = _json_tipado(row["evidencias_compromissos"], list, [])
    if not (ok_res and ok_req and ok_ev and ok_ft and ok_co):
        return None
    if not all(isinstance(e, dict) for e in ev) or not all(isinstance(c, str) for c in co):
        return None
    if any(res.get(d) is not None and not isinstance(res[d], dict) for d in ("identity", "text", "temporal", "support")):
        return None
    return {"result": res, "request": req, "evidencias_claro": ev,
            "fundamento_claro": ft, "compromissos": co}


_COM_ADITIVOS = frozenset({"obter_dispositivo", "verificar_citacao"})
_COM_RECIBO = frozenset({"verificar_citacao", "verificar_texto", "obter_dispositivo"})


def _recibo_da_obtencao(self, out, entrada):
    """Recibo da seleção efetivamente emitida, depois da autenticação e dos decoradores."""
    _final_da_fachada("obter_dispositivo", out, entrada.get("versao", "vigente"))
    if self._read_only:
        out.update(run_id=None, registro={"gravado": False, "motivo": "somente_leitura"})
        return out
    vig = out.get("vigencia") or {}
    identity = {"status": "unknown", "reason_code": "OBTENCAO_SEM_CONFRONTO", "evidence": []}
    if out.get("status") in {"indisponivel", "unavailable"}:
        identity = {"status": "unavailable", "reason_code": out.get("reason_code", out.get("motivo"))}
    recibo = {**out,
        "identity": identity,
        "text": {"status": "not_assessed", "reason_code": "OBTENCAO_SEM_CONFRONTO", "evidence": []},
        "temporal": {"status": vig.get("status", "unknown"), "reason_code": vig.get("reason_code", out.get("motivo")), "evidence": []},
        "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []}}
    out["run_id"] = persistir_resultado(self.conn, entrada.get("citacao"), None, entrada.get("data"), "literal", recibo,
        ferramenta="obter_dispositivo", parametros={k: entrada.get(k, "vigente" if k == "versao" else None)
                                                   for k in ("work_id", "caminho", "versao", "fonte")})
    return out


def _vigencia_tipada_na_saida(nome: str, out: Any, conn=None) -> None:
    """Projeção aditiva do estado emitido; não modifica o estado nem seus recibos.

    Só a captura do documento servido identifica a fonte. A evidência temporal
    pode ser uma ficha cadastral acessória, por isso não substitui esse vínculo.
    """
    chave = {"obter_dispositivo": "vigencia", "verificar_citacao": "temporal"}.get(nome)
    if not isinstance(out, dict) or chave is None or chave not in out:
        return
    dimensao = out[chave] if isinstance(out[chave], dict) else {}
    status = dimensao.get("status")
    bons = {"verified", "vigente_na_fonte"}
    estado = ("revogada" if status == "revogado" else
              "sem_revogacao_registrada" if status in bons else "nao_informada")

    if nome == "obter_dispositivo":
        capturas = [out.get("evidencia")]
    else:
        capturas = [e for campo in ("identity", "text")
                    for e in (out.get(campo) or {}).get("evidence", [])]
    capture_id = next((e.get("capture_id") for e in capturas
                       if isinstance(e, dict) and isinstance(e.get("capture_id"), str) and e["capture_id"]), None)
    captura = repo.get_capture(conn, capture_id) if conn is not None and capture_id is not None else None
    fonte = captura["source_id"] if captura is not None else ""
    evidencia = vigencia.Evidencia(estado, fonte, fonte in vigencia.FONTES_OFICIAIS,
                                  "dispositivo", capture_id)
    evidencias = [evidencia]
    tipada = vigencia.combinar(evidencias)
    alertas = set(vigencia.avisos(evidencias))

    # S5: o marco do ato revogador não é necessariamente o início de seu efeito.
    posterior = (situacao.POSTERIOR in (dimensao.get("flags") or [])
                 or situacao.POSTERIOR in (dimensao.get("reason_code") or ""))
    if status in bons and posterior:
        tipada = "nao_informada"
        alertas.add("revogacao_registrada_com_efeito_posterior")

    # S8 / 0100 §4.5: o estado final restringe até um futuro produtor adicional.
    if status == "revogado" and tipada not in {"revogada", "conflitante"}:
        tipada = "revogada"
    elif status not in bons and tipada in {"vigente_segundo_a_fonte", "sem_revogacao_registrada"}:
        tipada = "nao_informada"

    resumo = out.get("situacao_obra")
    if tipada == "sem_revogacao_registrada" and (resumo is None or resumo.get("situacao") == "nao_aplicavel"):
        alertas.add("situacao_da_obra_nao_examinada")
    if out.get("abrangencia") == "integral" and tipada != "revogada" and any(
        (filho.get("vigencia") or {}).get("status") == "revogado" for filho in out.get("subdispositivos", [])
    ):
        alertas.add("subdispositivo_revogado")
    out["vigencia_tipada"] = tipada
    if alertas:
        out["avisos_vigencia"] = sorted(alertas)
    else:
        out.pop("avisos_vigencia", None)


def _final_da_fachada(nome: str, out: Any, versao="vigente", *, conn=None) -> Any:
    """Último ponto antes da emissão de toda operação da fachada (Python, MCP e REST): campos aditivos de C4 em todo
    estado de `obter_dispositivo` e `verificar_citacao` (inclusive `formato_invalido`, `indisponivel`, `unknown` e a
    recusa pelos derivados) e `remissoes` (IL.3-a) em toda saída de `obter_dispositivo`: este é o ponto de emissão comum
    a todos os retornos da fachada, inclusive a recusa pelos derivados e a identidade ambígua (`SourceAmbiguous`)."""
    if isinstance(out, dict) and nome in _COM_ADITIVOS:
        _normalizar_aditivos(out)
        if nome == "obter_dispositivo":
            out.setdefault("versao", versao)
            _remissoes_no_texto_emitido(out)
        if conn is not None:
            _vigencia_tipada_na_saida(nome, out, conn)
    return out


def _recibo_da_recusa(self, nome: str, out: dict[str, Any], entrada: dict[str, Any]) -> dict[str, Any]:
    """C11: a recusa por derivados incompatíveis é conclusão de verificação (`indisponivel/ACERVO_DESATUALIZADO`).
    Em serviço gravável grava o recibo, com a política de minimização vigente, e devolve o `run_id`; em somente leitura
    declara o modo, como o restante da finalização. Independe da compatibilidade dos derivados (só toca `run`)."""
    if nome not in _COM_RECIBO or not isinstance(out, dict):
        return out
    if nome == "obter_dispositivo":
        return _recibo_da_obtencao(self, out, entrada)
    if self._read_only:
        out.update(run_id=None, registro={"gravado": False, "motivo": "somente_leitura"})
        return out
    indisponivel = {"status": "unavailable", "reason_code": out.get("reason_code")}
    recibo = {**{k: v for k, v in out.items() if k != "acervo_incompleto"},
              "identity": dict(indisponivel), "text": {"status": "not_assessed", "reason_code": out.get("reason_code")},
              "temporal": {"status": "unknown", "reason_code": out.get("reason_code")},
              "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED"}}
    texto = nome == "verificar_texto"
    out["run_id"] = persistir_resultado(
        self.conn, entrada["texto" if texto else "citacao"], None if texto else entrada.get("trecho"),
        entrada.get("data"), "literal" if texto else entrada.get("modo", "literal"), recibo, ferramenta=nome)
    return out


# Referência da citação extraída por `verificar_texto` para a chamada aninhada de `verificar_citacao` (issue #76):
# fora da assinatura pública, de uso único e conferida pelo método privado contra a própria entrada.
class _ReferenciaDivergente(ValueError):
    """Extração isolada incompatível com a referência interna (decisão 0147)."""


_REFERENCIA_DE_TEXTO: ContextVar[Citation | None] = ContextVar("fv_referencia_de_texto", default=None)


def _guardar(fn):
    sig = inspect.signature(fn)
    caro = fn.__name__ in _CARAS

    @wraps(fn)
    def guardado(self, *args, **kwargs):
        from freoa_verifica.assistida import indicacao

        try:
            bound = sig.bind(self, *args, **kwargs)
        except TypeError:
            return fn(self, *args, **kwargs)
        entrada = dict(bound.arguments)
        entrada.pop("self", None)
        _validar(entrada)
        externa = not getattr(self._local, "prof", 0)
        token = _politica_atual.set(self.registro)
        tentativas = {} if externa else indicacao.TENTATIVAS.get()
        token_tentativas = indicacao.TENTATIVAS.set(tentativas)
        try:
            # Guarda da chamada (FIX17/F-23): toda operação pública, inclusive as que a CLI, o MCP e o REST expõem,
            # tem identidade efetiva e bloqueio por host; aninhadas compartilham a da chamada externa.
            with self._operacao(caro), da_chamada():
                if fn.__name__ in _DEPENDENTES and not _derivados.compativel(self.conn):
                    recusa = _derivados.indisponivel(self.acervo_status())
                    return _final_da_fachada(fn.__name__, _recibo_da_recusa(self, fn.__name__, recusa, entrada),
                                            entrada.get("versao", "vigente"), conn=self.conn if externa else None)
                try:
                    resposta = fn(self, *args, **kwargs)
                except SourceAmbiguous as exc:
                    resposta = {"status": "ambigua", "candidatos": exc.candidates,
                                "motivo": "IDENTIDADE_AMBIGUA"}
                    if fn.__name__ == "verificar_citacao":
                        texto = entrada.get("citacao", "")
                        cite = parse_one(texto)
                        resposta = self._finalizar({
                            "identity": {"status": "ambiguous", "reason_code": "IDENTIDADE_AMBIGUA", "evidence": []},
                            "text": {"status": "not_assessed", "reason_code": "IDENTIDADE_AMBIGUA", "evidence": []},
                            "temporal": {"status": "unknown", "reason_code": "IDENTIDADE_AMBIGUA", "evidence": []},
                            "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []},
                            "candidatos": exc.candidates, "citation": _citation_to_dict(cite), "run_id": None,
                        }, cite, texto, entrada.get("trecho"), entrada.get("data"), entrada.get("modo", "literal"))
                out = _final_da_fachada(fn.__name__, resposta, entrada.get("versao", "vigente"))
                if externa and self.exigir_acervo and isinstance(out, dict):
                    aviso = self.acervo_status()
                    if aviso:
                        out["acervo_incompleto"] = aviso
                if fn.__name__ == "obter_dispositivo" and isinstance(out, dict):
                    _recibo_da_obtencao(self, out, entrada)
                if externa and not self._read_only:
                    indicacao.atualizar(self.conn, fn.__name__, tentativas)
                if fn.__name__ in set().union(*(p.operacoes for p in indicacao.PERFIS.values())):
                    indicacao.anexar(self.conn, fn.__name__, out)
                return _final_da_fachada(fn.__name__, out, entrada.get("versao", "vigente"),
                                        conn=self.conn if externa else None)
        finally:
            indicacao.TENTATIVAS.reset(token_tentativas)
            _politica_atual.reset(token)

    return guardado


# Consultas que leem derivados (modelo, dispositivos, FTS): recusadas em home de DERIVED_VERSION antiga.
_DEPENDENTES = frozenset({
    "buscar_legislacao", "resolver_citacao", "obter_dispositivo", "historico_dispositivo",
    "verificar_citacao", "verificar_texto",
})

for _nome in _CONTADAS:
    setattr(Verifica, _nome, _guardar(getattr(Verifica, _nome)))

# Fora da fachada contada, mas podem chegar à rede: só a guarda da chamada (FIX17/F-23).
for _nome in ("ressincronizar_situacao", "reconstruir_acervo", "snapshot_install", "renovar_acervo", "revalidar_acervo", "abrir_normas_leg"):
    setattr(Verifica, _nome, sob_guarda(getattr(Verifica, _nome)))
