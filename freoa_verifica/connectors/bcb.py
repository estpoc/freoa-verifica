"""Conector BCB/CMN — busca e texto de normativos."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode

from freoa_verifica.connectors.base import (
    CandidateList,
    Candidate,
    Connector,
    HealthProbe,
    HealthReport,
    Unavailable,
    register,
)
from freoa_verifica.connectors.httputil import connector_fetch
from freoa_verifica.identidade_http import UA_POR_CONECTOR
from freoa_verifica.parsers.bcb_json import parse_bcb_json
from freoa_verifica.texto_resposta import texto_do_response
from freoa_verifica.transport import Response

_JSON_MIMES = frozenset(
    {
        "application/json",
        "text/json",
        "text/plain",
        "text/html",
        "application/octet-stream",
    }
)

MAX_ROWS = 500

_TIPO_NUM = re.compile(
    r"(?i)\b(resolu[cç][aã]o\s+(?:cmn|bcb|conjunta)|carta\s+circular|circular|"
    r"instru[cç][aã]o\s+normativa(?:\s+bcb)?|comunicado)\s*(?:n[ºo°.]+\s*)?(\d[\d.]*)"
)
_TIPOS = {"resolucao cmn": "Resolução CMN", "resolucao bcb": "Resolução BCB",
          "resolucao conjunta": "Resolução Conjunta", "carta circular": "Carta Circular",
          "circular": "Circular", "instrucao normativa": "Instrução Normativa BCB",
          "instrucao normativa bcb": "Instrução Normativa BCB", "comunicado": "Comunicado"}


def tipo_numero_da_consulta(q: str) -> tuple[str | None, str | None]:
    """M4: "Resolução CMN 4.966" na consulta aciona o lookup exato por número."""
    m = _TIPO_NUM.search(q or "")
    if not m:
        return None, None
    import unicodedata
    chave = unicodedata.normalize("NFKD", re.sub(r"\s+", " ", m.group(1).lower()))
    chave = "".join(c for c in chave if not unicodedata.combining(c))
    num = m.group(2).replace(".", "")
    return _TIPOS.get(chave), (num or None)


def _clean_numero(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    if "." in s:
        try:
            return str(int(float(s)))
        except ValueError:
            pass
    return re.sub(r"\D", "", s) or s


@register
class BcbConnector(Connector):
    id = "bcb"
    authority = "Banco Central do Brasil"
    hosts = frozenset({"www.bcb.gov.br", "bcb.gov.br", "normativos.bcb.gov.br"})
    path_prefixes = {
        "www.bcb.gov.br": ("/api/",),
        "bcb.gov.br": ("/api/",),
        "normativos.bcb.gov.br": ("/Lists/",),
    }
    mimes = _JSON_MIMES | frozenset({"application/pdf"})
    user_agent = UA_POR_CONECTOR["bcb"]
    coverage = {
        "colecoes": [
            "Resolução BCB",
            "Resolução CMN",
            "Circular",
            "Carta Circular",
            "Instrução Normativa BCB",
        ],
        "periodo": "acervo SharePoint normativos",
        "busca_textual": True,
        "ementa": True,
        "inteiro_teor": True,
        "atualizacao": "API buscanormativos",
    }

    def health(self) -> HealthReport:
        probes: list[HealthProbe] = []
        try:
            found = self.search("Resolução CMN 4966", tipo="Resolução CMN", numero=4966)
            probes.append(HealthProbe("positivo", "ok" if found else "failed", None))
        except Exception as exc:
            probes.append(HealthProbe("positivo", "unavailable", str(exc)[:200]))
        try:
            empty = self.search("FV_TERM_INEXISTENTE_XYZ_999", limite=5)
            probes.append(HealthProbe("negativo", "zero" if not empty else "failed", f"n={len(empty)}"))
        except Unavailable as exc:
            probes.append(HealthProbe("negativo", "unavailable", exc.reason))
        except Exception as exc:
            probes.append(HealthProbe("negativo", "unavailable", str(exc)[:200]))
        try:
            cand = self.resolve({"tipo": "Resolução CMN", "numero": 4966})
            assert cand is not None
            doc = self.parse(self.fetch(cand))
            probes.append(
                HealthProbe("documento", "ok" if doc.title else "failed", doc.title[:80])
            )
        except Exception as exc:
            probes.append(HealthProbe("documento", "unavailable", str(exc)[:200]))
        return HealthReport(
            self.id,
            tuple(probes),
            checked_at=datetime.now(timezone.utc).isoformat(),
        )

    def search(self, q: str, **filtros: Any) -> list[Candidate]:
        return self._pagina(q, **filtros)[0]

    def _pagina(self, q: str, _percurso: bool = False, **filtros: Any) -> tuple[list[Candidate], int, int, list]:
        """Uma página: (candidatos, linhas lidas da fonte, `TotalRows` da fonte, identidades das linhas lidas).

        `_percurso`: chamada do percurso paginado, que classifica sozinho a página vazia com total positivo e a
        página inteiramente filtrada; sem ele valem a `resposta_invalida` e a proteção de página única.
        """
        terms = (q or "").strip()
        tipo = filtros.get("tipo")
        numero = filtros.get("numero")
        if numero is None and terms:
            tipo_q, numero = tipo_numero_da_consulta(terms)
            tipo = tipo or tipo_q
        rowlimit = min(MAX_ROWS, max(1, int(filtros.get("limite") or filtros.get("rowlimit") or 15)))
        startrow = max(0, int(filtros.get("startrow") or 0))
        # Desde 11/2026 a borda do BCB recusa `Propriedade="valor"` com uma página HTML
        # "Requisição inválida!" (status 200). A forma `Propriedade:"valor"` é aceita, mas
        # casa por frase contida ("Resolução" alcança "Resolução BCB"); a igualdade do tipo
        # passa a ser conferida no cliente (`tipos_aceitos`).
        parts = ["ContentType:normativo", "AND", "contentSource:normativos"]
        tipos_aceitos: frozenset[str] | None = None
        if tipo:
            if str(tipo) in {"Resolução CMN", "Resolução"}:
                tipos_aceitos = frozenset({"Resolução CMN", "Resolução"})
                parts.append(
                    'AND (TipodoNormativoOWSCHCS:"Resolução CMN" OR TipodoNormativoOWSCHCS:"Resolução")'
                )
            else:
                tipos_aceitos = frozenset({str(tipo)})
                parts.append(f'AND TipodoNormativoOWSCHCS:"{_sem_aspas(str(tipo))}"')
        if numero is not None:
            n = _clean_numero(numero)
            parts.append(f"AND NumeroOWSNMBR:{n}")
        if terms and not numero:
            # termos livres além da base (sem `=`: a borda recusa `="`)
            safe = re.sub(r"[^\wÀ-ÿ\s\-\"\.]", " ", terms)
            parts.append(f"AND ({safe})")
        querytext = " ".join(parts)
        params = {
            "querytext": querytext,
            "rowlimit": str(rowlimit),
            "startrow": str(startrow),
            "sortlist": "Data1OWSDATE:descending",
        }
        url = (
            "https://www.bcb.gov.br/api/search/app/normativos/buscanormativos?"
            + urlencode(params, quote_via=quote)
        )
        resp = connector_fetch(
            url,
            hosts=self.hosts,
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=45.0,
        )
        try:
            payload = json.loads(texto_do_response(resp))
        except json.JSONDecodeError as exc:
            raise Unavailable("resposta_invalida") from exc
        if "TotalRows" not in payload or "Rows" not in payload:
            raise Unavailable("resposta_invalida")
        total = int(payload.get("TotalRows") or 0)
        rows = payload.get("Rows")
        if not isinstance(rows, list):
            raise Unavailable("resposta_invalida")
        if total == 0:
            if rows:
                raise Unavailable("resposta_invalida")
            return [], 0, 0, []
        if total > 0 and not rows:
            if _percurso:
                return [], 0, total, []
            raise Unavailable("resposta_invalida")
        out = CandidateList()
        descartadas = 0
        ids: list[tuple[str, str, str]] = []
        for row in rows:
            if not isinstance(row, dict):
                raise Unavailable("resposta_invalida")
            tipo_row = str(row.get("TipodoNormativoOWSCHCS") or "")
            num = _clean_numero(row.get("NumeroOWSNMBR"))
            if not tipo_row or not num:
                raise Unavailable("resposta_invalida")
            ids.append((tipo_row, num, str(row.get("listItemId") or "")))
            if tipos_aceitos is not None and tipo_row not in tipos_aceitos:
                descartadas += 1
                continue
            if numero is not None and num != _clean_numero(numero):
                descartadas += 1
                continue
            title = str(row.get("title") or f"{tipo_row} {num}")
            assunto = row.get("AssuntoNormativoOWSMTXT") or ""
            if isinstance(assunto, str):
                assunto = re.sub(r"<[^>]+>", " ", assunto).strip()
            out.append(
                Candidate(
                    source_id=self.id,
                    key=f"bcb:{tipo_row}:{num}",
                    title=title,
                    url=(
                        "https://www.bcb.gov.br/api/conteudo/app/normativos/exibenormativo?"
                        + urlencode({"p1": tipo_row, "p2": num})
                    ),
                    snippet=assunto[:300] or None,
                    metadata={
                        "tipo": tipo_row,
                        "numero": num,
                        "data": row.get("data"),
                        "revogado": row.get("RevogadoOWSBOOL") == "1",
                        "listItemId": row.get("listItemId"),
                    },
                )
            )
        # Só a primeira página que cobre o total examina o conjunto inteiro; a última página não
        # demonstra leitura das anteriores (auditoria 0085, conferência).
        examinadas_todas = startrow == 0 and len(rows) >= total
        if descartadas and not out and not examinadas_todas and not _percurso:
            # Página inteira de outro tipo/número com resultados ainda não examinados: não é ausência
            # explícita e não autoriza o candidato sintético (zero falso; auditoria 0085, B2).
            raise Unavailable("resposta_parcial_sem_correspondencia")
        # Com filtragem local, só a contagem examinada por inteiro é exata; senão vale o total da fonte
        # (cota superior), que mantém `truncado` e não inventa um número de correspondências.
        out.total = len(out) if descartadas and examinadas_todas else max(total, len(out))
        return out, len(rows), total, ids

    def search_paginado(self, q: str, *, max_paginas: int = 20, **filtros: Any) -> CandidateList:
        """Percorre as páginas e confere a soma das linhas lidas contra o `TotalRows` da fonte.

        A lista devolvida traz `parcial_motivo`. Só é completa (`parcial_motivo=None`, `total_exato=True`,
        `total` = candidatos que passaram o filtro local) quando a soma das linhas lidas fecha com o total, as
        identidades das linhas são todas distintas e o total anunciado não variou durante a travessia. Motivos:
        `truncamento` (página vazia antes do total, teto de páginas ou orçamento esgotado), `soma_divergente`,
        `identidade_repetida` (linha vista duas vezes: o deslocamento não foi honrado) e `total_variavel`. Em
        qualquer parcial, `total` é a cota superior da fonte e `total_exato` é falso. A primeira página vazia
        com total positivo segue `resposta_invalida`. Página só de linhas filtradas não interrompe o percurso.
        """
        from freoa_verifica.limites import restante

        limite = min(MAX_ROWS, max(1, int(filtros.get("limite") or filtros.get("rowlimit") or 15)))
        filtros = {k: v for k, v in filtros.items() if k not in ("startrow", "limite", "rowlimit")}
        todos: list[Candidate] = []
        vistos: set[tuple[str, str, str]] = set()
        lidas = 0
        total0: int | None = None
        motivo: str | None = None
        for _ in range(max(1, max_paginas)):
            if lidas and restante(1.0) <= 0:
                motivo = "truncamento"  # orçamento da operação esgotado: devolve o lido, declarado parcial
                break
            cands, n_rows, total, ids = self._pagina(q, _percurso=True, limite=limite, startrow=lidas, **filtros)
            if total0 is None:
                total0 = total
            elif total != total0:
                motivo = "total_variavel"
                break
            if n_rows == 0:
                if lidas == 0 and total > 0:
                    raise Unavailable("resposta_invalida")
                motivo = "truncamento" if total > lidas else None
                break
            if len(set(ids)) != len(ids) or vistos.intersection(ids):
                motivo = "identidade_repetida"
                break
            vistos.update(ids)
            todos.extend(cands)
            lidas += n_rows
            if lidas >= total or n_rows < limite:
                break
        else:
            motivo = "truncamento"
        if motivo is None and lidas != total0:
            motivo = "soma_divergente"
        if motivo is None:
            out = CandidateList(todos, total=len(todos), total_exato=True)
        else:
            out = CandidateList(todos, total=total0, total_exato=False, parcial_motivo=motivo)
        return out

    def resolve(self, key: Any) -> Candidate | None:
        if isinstance(key, str) and key.startswith("bcb:"):
            parts = key.split(":", 2)
            if len(parts) == 3:
                tipo, numero = parts[1], parts[2]
                found = self._buscar_ou_ausente(tipo, numero, 1)
                return found[0] if found else self._synthetic(tipo, numero)
        if isinstance(key, dict):
            tipo = key.get("tipo") or "Resolução CMN"
            numero = key.get("numero")
            if numero is None:
                return None
            found = self._buscar_ou_ausente(tipo, numero, 3)
            return found[0] if found else self._synthetic(tipo, numero)
        return None

    def _buscar_ou_ausente(self, tipo: Any, numero: Any, limite: int) -> list:
        """Só ausência explícita (resultado vazio estruturado ou 404) autoriza o endpoint de conteúdo.

        Desafio, recusa, `fonte_fora` esgotada e resposta inválida propagam com a categoria original.
        """
        try:
            return self.search("", tipo=tipo, numero=numero, limite=limite)
        except Unavailable as exc:
            if exc.reason == "http_404":
                return []
            raise

    def _synthetic(self, tipo: Any, numero: Any) -> Candidate:
        n = _clean_numero(numero)
        return Candidate(
            source_id=self.id,
            key=f"bcb:{tipo}:{n}",
            title=f"{tipo} {n}",
            url=(
                "https://www.bcb.gov.br/api/conteudo/app/normativos/exibenormativo?"
                + urlencode({"p1": tipo, "p2": n})
            ),
            metadata={"tipo": tipo, "numero": n},
        )

    def fetch(self, candidate: Candidate) -> Response:
        tipo = candidate.metadata.get("tipo")
        numero = candidate.metadata.get("numero")
        if not tipo or not numero:
            raise Unavailable("sem_chave")
        outras = {"Comunicado", "Ato de Diretor", "Ato do Presidente", "Decisão Conjunta"}
        endpoint = "exibeoutrasnormas" if tipo in outras else "exibenormativo"
        url = (
            f"https://www.bcb.gov.br/api/conteudo/app/normativos/{endpoint}?"
            + urlencode({"p1": tipo, "p2": numero})
        )
        resp = connector_fetch(
            url,
            hosts=self.hosts,
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=60.0,
        )
        if tipo == "Resolução CMN" and _sem_conteudo(texto_do_response(resp)):
            # Resoluções do CMN anteriores a 2020 estão no BCB como tipo "Resolução".
            resp = self.fetch(Candidate(self.id, f"bcb:Resolução:{numero}", f"Resolução {numero}",
                                        metadata={"tipo": "Resolução", "numero": numero}))
        return resp

    def parse(self, resp: Response):
        from freoa_verifica.parsers.isolated import parse_ou_indisponivel
        return parse_ou_indisponivel("bcb_json", texto_do_response(resp), 120.0)


def _sem_aspas(valor: str) -> str:
    return valor.replace('"', " ").strip()


def _sem_conteudo(texto: str) -> bool:
    try:
        return not (json.loads(texto).get("conteudo") or [])
    except (ValueError, AttributeError):
        return False
