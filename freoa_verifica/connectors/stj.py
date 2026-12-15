"""Conector STJ — portal de dados abertos (listagem pelo HTML, nunca `/api/`) + índice FTS local."""

from __future__ import annotations

import contextlib
import importlib
import csv
import io
import json
import hashlib
import re
import sqlite3
import stat as stat_mod
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from freoa_verifica.citation import classe_chave
from freoa_verifica.connectors.base import (
    Candidate,
    CandidateList,
    Connector,
    HealthProbe,
    HealthReport,
    ParsedDecision,
    Unavailable,
    register,
    sob_guarda,
)
from freoa_verifica.authority import normalize_species
from freoa_verifica.connectors.guarda import BLOQUEIAM_A_FONTE
from freoa_verifica.connectors.httputil import connector_fetch
from freoa_verifica.connectors.stj_portal import ROBOTS_VETA_API, listar_recursos, novo_portao, recusar_api, url_do_conjunto
from freoa_verifica.identidade_http import UA_POR_CONECTOR
from freoa_verifica.temporal import data_iso_valida
from freoa_verifica.texto_resposta import texto_do_response
from freoa_verifica.transport import Response

_MESES_REVALIDADOS = 2
_REVALIDAR_DIAS = 30
_INTERROMPEM_A_FONTE = BLOQUEIAM_A_FONTE | {"fonte_fora"}


# Condições terminais da rodada, além do desafio: bloqueio do host ou do recurso pelo portão (toda falha do portão
# com `bloqueio` na evidência vale para o resto do escopo), falha local terminal e tetos. Nada mais é pedido nem marcado.
_TERMINAIS_DO_PORTAO = frozenset({
    "teto_diario", "relogio_recuou", "teto_de_sessao", "teto_de_chamada", "orcamento", "persistencia_local_falhou",
    "interpretacao_local_falhou", "crawl_delay_acima_do_teto_operacional"})
_LIMITE_PADRAO = 30 * 1024 * 1024  # fetch, health e listagem
_LIMITE_SYNC = 40 * 1024 * 1024  # só os recursos do sync


def _interrompe(exc: Exception) -> bool:
    """Desafio, recusa, fonte fora, bloqueio ou condição terminal do portão: a sincronização encerra a rodada (FIX17/F-23)."""
    if not isinstance(exc, Unavailable):
        # falha de conteúdo de um recurso (JSON/CSV/texto inválido) não encerra; qualquer outra exceção inesperada, sim
        return not isinstance(exc, (ValueError, KeyError, TypeError))
    return (exc.categoria in _INTERROMPEM_A_FONTE or "bloqueio" in exc.evidencia
            or exc.reason in _TERMINAIS_DO_PORTAO or exc.reason.startswith("robots"))


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _meta_recurso(res: dict[str, Any]) -> dict[str, Any]:
    """Metadados do recurso declarados pelo portal que, ao mudar, invalidam o checkpoint (a página do conjunto
    não os declara hoje: o dicionário sai vazio e valem a revalidação dos meses recentes e a de 30 dias)."""
    return {k: res[k] for k in ("last_modified", "metadata_modified", "size", "hash") if res.get(k) not in (None, "")}


def _meta_confere(guardado: dict[str, Any], atual: dict[str, Any]) -> bool:
    """Compara só o que o portal declara hoje: o checkpoint gravado com metadados de outra época (CKAN) não é recusado."""
    return all(guardado.get(k) == v for k, v in atual.items())


def _novo_relogio():
    """Relógio do portão do conector; os testes o trocam para que nada espere de verdade."""
    from freoa_verifica.connectors.camara_estado import Relogio

    return Relogio()


def _criar_portao(conector: "StjConnector", max_bytes: int = _LIMITE_PADRAO):
    """Portão do conector (robots, 10 s por host, teto diário), sobre o `connector_fetch` do módulo (lido a cada pedido)."""
    return novo_portao(
        transporte=conector._transporte, hosts=conector.hosts, caminhos=conector.path_prefixes,
        mimes=conector.mimes, max_bytes=max_bytes, timeout=120.0, relogio=_novo_relogio(),
        # estado do portão (robots, ritmo, teto, recibos) no home do serviço; conector sem home usa a pasta do próprio índice
        home=conector.home if conector.home is not None else conector.db_path.parent)


def _parse_ts(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _ts_ok(estado: dict[str, Any]) -> datetime | None:
    """Última captura bem-sucedida; linhas anteriores à 0039 usam updated_at."""
    v = estado["info"].get("ultima_captura_ok") or (estado["updated_at"] if estado["status"] == "capturado" else None)
    return _parse_ts(v) if v else None


def resumo_atualizacao(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Agregado do estado por recurso: captura bem-sucedida mais recente e atraso em dias."""
    try:
        rows = conn.execute("SELECT status, updated_at, payload_json FROM sync_state "
                            "WHERE fonte='stj_resource' AND chave LIKE 'resource:%'").fetchall()
    except sqlite3.Error:
        return None
    estados = [{"status": r[0], "updated_at": r[1], "info": json.loads(r[2]) if r[2] else {}} for r in rows]
    oks = [t for t in (_ts_ok(e) for e in estados) if t]
    if not oks:
        return None
    ultimo = max(oks)
    tent = [t for t in (_parse_ts(e["info"].get("ultima_tentativa")) for e in estados) if t]
    return {"ultima_captura_ok": ultimo.isoformat(), "atraso_dias": (_agora() - ultimo).days,
            "ultima_tentativa": max(tent).isoformat() if tent else None}


_ESPELHOS = (
    "espelhos-de-acordaos-corte-especial",
    "espelhos-de-acordaos-primeira-secao",
    "espelhos-de-acordaos-segunda-secao",
    "espelhos-de-acordaos-terceira-secao",
    "espelhos-de-acordaos-primeira-turma",
    "espelhos-de-acordaos-segunda-turma",
    "espelhos-de-acordaos-terceira-turma",
    "espelhos-de-acordaos-quarta-turma",
    "espelhos-de-acordaos-quinta-turma",
    "espelhos-de-acordaos-sexta-turma",
)
_INTEGRAS = "integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica"
_PRECEDENTES = "precedentes-qualificados"

_em_api_migracao = importlib.import_module("freoa_verifica.store.migrations.022_caminho_vetado")._em_api
_JSON_MIMES = frozenset(
    {
        "application/json",
        "text/json",
        "text/plain",
        "application/octet-stream",
        "application/zip",
        "application/x-zip-compressed",
        "text/csv",
        "text/html",
    }
)

_DEFAULT_DB = Path.home() / ".cache" / "freoa-verifica" / "stj_fts.sqlite"


# Consulta paginada do acervo local; valor idêntico ao da 1.3.0 (espaços e quebras incluídos).
_SQL_PAGINA_PREFIXO = (
    "\n                SELECT key, title, ementa, organ, rapporteur, decision_date, class_name, payload"
    "\n                FROM fts_stj WHERE "
)
_SQL_PAGINA_SUFIXO = " LIMIT ?\n                "


def _classe_do_item(item: dict) -> str:
    """Classe do documento, pelo MESMO critério do parser e da listagem: `siglaClasse` e, na falta, `descricaoClasse`."""
    return str(item.get("siglaClasse") or "").strip() or str(item.get("descricaoClasse") or "").strip()


@register
class StjConnector(Connector):
    id = "stj"
    authority = "Superior Tribunal de Justiça"
    filtros = {"desde": "local", "ate": "local"}  # SQL sobre o índice local (0053)
    hosts = frozenset(
        {
            "dadosabertos.web.stj.jus.br",
            "www.stj.jus.br",
            "stj.jus.br",
        }
    )
    path_prefixes = {
        "dadosabertos.web.stj.jus.br": ("/dataset/",),  # sem /api/: vetado pelo robots (defeito 65)
        "www.stj.jus.br": ("/websecstj/",),
        "stj.jus.br": ("/websecstj/",),
    }
    mimes = _JSON_MIMES
    user_agent = UA_POR_CONECTOR["stj"]
    coverage = {
        # Declara só o que o sync adquire: espelhos (ementa) e precedentes qualificados. A coleção oficial
        # de íntegras existe no portal, mas a aquisição não está implementada (avaliação externa, A12).
        "colecoes": ["espelhos", "precedentes_qualificados"],
        "periodo": "espelhos mensais publicados no portal de dados abertos (recorte do acervo instalado)",
        "integras": "nao_implementado",
        "busca_textual": True,
        "busca_textual_ao_vivo": False,
        "ementa": True,
        "inteiro_teor": False,
        "atualizacao": "fv sync stj --desde AAAA-MM",
        "licenca": "CC BY",
    }

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else _DEFAULT_DB
        self.home: Path | None = None  # definido pelo serviço (como nos demais conectores)
        self.sync_state = None
        self.last_skipped: list[dict[str, Any]] = []  # itens da página sem download, por conjunto (`conjunto`, `data_id`, `motivo`)
        self.last_warnings: list[tuple[str, str]] = []  # avisos da rodada (chave, texto): NÃO são falhas e não mudam o status
        self._last_resource = None
        self._last_items = None
        self.resource_dir = self.db_path.parent / "stj-resources"
        self._portao = None
        self._health_ativo = False

    @contextlib.contextmanager
    def _operacao(self, max_bytes: int = _LIMITE_PADRAO):
        """Escopo do portão de UMA operação (sync, listagem, pedido): bloqueios em memória e teto de sessão não passam
        para a rodada seguinte; ritmo, teto diário e bloqueios persistentes continuam no estado do portão."""
        if self._portao is not None:
            yield
            return
        self._portao = _criar_portao(self, max_bytes)
        try:
            yield
        finally:
            self._portao = None

    def _portao_do_conector(self):
        return self._portao if self._portao is not None else _criar_portao(self)

    @sob_guarda
    def _transporte(self, url: str, **opcoes: Any) -> Response:
        """Transporte do portão: o `connector_fetch` do módulo, sob a guarda de execução (garantia estrutural 1)."""
        usuario = opcoes.pop("user_agent", "identified")  # o portão sempre pede o identificado
        return connector_fetch(url, user_agent=usuario, sem_cache=self._health_ativo, **opcoes)

    def _obter(self, url: str, portao=None) -> Response:
        """Todo pedido do conector ao portal: `/api/` recusa antes da rede; o resto passa pelo `StjPortao`."""
        recusar_api(url)
        with self._operacao():
            return (portao or self._portao_do_conector()).obter(url)

    def listar_recursos(self, conjunto: str, portao=None) -> list[dict[str, Any]]:
        """Recursos do conjunto pela página HTML do portal (decisão 0106), no formato que o `sync` consome."""
        with self._operacao():
            recursos = listar_recursos(conjunto, portao or self._portao_do_conector())
        self.last_skipped = [p for p in self.last_skipped if p["conjunto"] != conjunto]
        self.last_skipped += [{"conjunto": conjunto, **p} for p in getattr(recursos, "pulados", ())]
        return [{k: v for k, v in {"id": r.id, "name": r.nome, "format": r.formato, "url": r.url,
                                   "size": r.tamanho, "last_modified": r.data_declarada}.items() if v is not None}
                for r in recursos]

    def _avisar_pulados(self, conjunto: str) -> None:
        """Pulados do conjunto viram aviso visível (`last_warnings`), canal separado de `last_failures`."""
        chave = f"package:{conjunto}"
        self.last_warnings = [w for w in self.last_warnings if w[0] != chave]
        n = sum(1 for p in self.last_skipped if p["conjunto"] == conjunto)
        if n:
            self.last_warnings.append((chave, f"itens_sem_download={n}"))

    def _nota_pulados(self, conjunto: str) -> str:
        n = sum(1 for p in self.last_skipped if p["conjunto"] == conjunto)
        return f"; pulados={n}" if n else ""

    def health(self) -> HealthReport:
        with self._operacao():  # um só escopo: o bloqueio de uma sonda vale para as seguintes (sem pedidos evitáveis)
            self._health_ativo = True  # sondas são consultas novas pelo portão, nunca desfecho guardado pela guarda
            try:
                return self._health()
            finally:
                self._health_ativo = False

    def _health(self) -> HealthReport:
        """Regra única: qualquer exceção numa sonda encerra o health sem novo pedido; sonda que NESTA rodada não foi
        consultada (inclusive por bloqueio persistido da própria URL) é `nao_consultada`, nunca `ok`."""
        probes: list[HealthProbe] = []

        def encerrar() -> HealthReport:
            for nome in ("positivo", "documento", "negativo"):
                if nome not in {p.name for p in probes}:
                    probes.append(HealthProbe(nome, "unavailable", "nao_consultada"))
            return HealthReport(self.id, tuple(probes), checked_at=datetime.now(timezone.utc).isoformat())

        try:
            recursos = self.listar_recursos(_ESPELHOS[0])
            probes.append(HealthProbe("positivo", "ok" if recursos else "failed",
                                      _ESPELHOS[0] + self._nota_pulados(_ESPELHOS[0])))
        except Exception as exc:
            probes.append(HealthProbe("positivo", "unavailable", str(exc)[:200]))
            return encerrar()
        try:
            # documento: baixar um JSON mensal pequeno se índice local vazio, senão FTS
            total = self._count(estrito=True) if self.db_path.is_file() else 0
            if total > 0:
                found = self.search("recurso especial", limite=1)
                probes.append(
                    HealthProbe("documento", "ok" if found else "zero", f"fts={total}")
                )
            else:
                resources = self.listar_recursos(_ESPELHOS[4])  # primeira turma
                json_res = [
                    r
                    for r in resources
                    if str(r.get("format", "")).upper() == "JSON"
                    and str(r.get("name", "")).endswith(".json")
                ]
                if not json_res:
                    probes.append(HealthProbe("documento", "unavailable", "sem_resource_json"))
                else:
                    # pega o mais recente
                    json_res.sort(key=lambda r: str(r.get("name") or ""), reverse=True)
                    resp = self._obter(json_res[0]["url"])
                    data = json.loads(texto_do_response(resp))
                    ok = isinstance(data, list) and bool(data)
                    probes.append(
                        HealthProbe(
                            "documento",
                            "ok" if ok else "failed",
                            f"n={len(data) if isinstance(data, list) else 0}" + self._nota_pulados(_ESPELHOS[4]),
                        )
                    )
        except Exception as exc:
            probes.append(HealthProbe("documento", "unavailable", str(exc)[:200]))
            return encerrar()
        emitidas = self._portao.emitidas if self._portao is not None else 0
        try:
            # pacote inexistente, por último (cada chamada abre o próprio escopo): só a ausência OFICIAL prova o negativo
            self.listar_recursos("fv-pacote-inexistente-xyz")
            probes.append(HealthProbe("negativo", "failed", "esperava erro"))
        except Unavailable as exc:
            # só a ausência oficial comprovada (404/410 da página) é o negativo; recusa local, bloqueio ou HTML
            # inesperado não demonstram o comportamento da fonte
            # e só vale se a negativa foi de fato pedida: bloqueio local repete o motivo (e a URL) da falha original
            consultada = (exc.evidencia.get("url") == url_do_conjunto("fv-pacote-inexistente-xyz")
                          and self._portao is not None and self._portao.emitidas > emitidas)
            if exc.reason in {"http_404", "http_410"} and consultada:
                probes.append(HealthProbe("negativo", "ok", exc.reason))
            else:
                probes.append(HealthProbe("negativo", "unavailable", exc.reason if consultada else "nao_consultada"))
        except Exception as exc:
            probes.append(HealthProbe("negativo", "unavailable", str(exc)[:200]))
        return HealthReport(
            self.id,
            tuple(probes),
            checked_at=datetime.now(timezone.utc).isoformat(),
        )

    def search(self, q: str, **filtros: Any) -> list[Candidate]:
        """Busca = índice local FTS sobre o sincronizado."""
        if not self.db_path.is_file():
            raise Unavailable("stj_indice_local_ausente")
        limite = int(filtros.get("limite") or 10)
        with self._ler_indice() as (conn, livre):
            conn.create_function("fv_dia", 1, _dia_iso, deterministic=True)
            where, params = "fts_stj MATCH ? AND " + livre, [_fts_query(q)]
            for dia, op in ((filtros.get("desde"), ">="), (filtros.get("ate"), "<=")):
                if dia:
                    where += f" AND fv_dia(decision_date) {op} ?"
                    params.append(dia)
            # marcador estrutural de zero: COUNT do FTS
            cur = conn.execute(f"SELECT COUNT(*) AS n FROM fts_stj WHERE {where}", params)  # noqa: S608 (where: fragmentos constantes e placeholders)
            n = int(cur.fetchone()["n"])
            if n == 0:
                return CandidateList([], total=0, total_exato=True)
            sql = _SQL_PAGINA_PREFIXO + where + _SQL_PAGINA_SUFIXO  # noqa: S608 (where: fragmentos constantes e placeholders)
            rows = conn.execute(sql, (*params, limite)).fetchall()
        out: list[Candidate] = []
        for row in rows:
            meta = json.loads(row["payload"]) if row["payload"] else {}
            meta["reuse_policy"] = "CC BY — atribuição ao STJ Dados Abertos"
            out.append(
                Candidate(
                    source_id=self.id,
                    key=row["key"],
                    title=row["title"] or row["key"],
                    snippet=(row["ementa"] or "")[:300] or None,
                    metadata=meta,
                )
            )
        return CandidateList(out, total=n, total_exato=True)  # COUNT do índice local

    def _indice_existe(self) -> bool:
        """Índice local presente? Ausência efetiva (`FileNotFoundError`) é `False`; componente do caminho que não é diretório (ENOTDIR) não é ausência; falha de acesso
        (EIO, ELOOP, permissão) ou tipo inesperado (diretório no lugar do arquivo) é indisponibilidade controlada.
        O Windows responde `FileNotFoundError` (e não ENOTDIR) quando um componente do caminho é arquivo comum: nesse caso sobe-se
        até o primeiro ancestral existente, que precisa ser diretório (senão o índice não está ausente, está ilegível). Link
        simbólico quebrado, no próprio índice ou num ancestral, também é ilegível (não se prova que o índice não esteja do outro
        lado dele)."""
        try:
            st = self.db_path.stat()
        except FileNotFoundError:
            return self._ausencia_provada()
        except OSError as exc:
            raise Unavailable('stj_indice_ilegivel') from exc
        if not stat_mod.S_ISREG(st.st_mode):
            raise Unavailable('stj_indice_ilegivel')
        return True

    def _ausencia_provada(self) -> bool:
        """`False` (índice ausente) se nem o índice existe como link e o primeiro ancestral existente é um diretório;
        `Unavailable` se não é, se não se pôde examiná-lo ou se não há ancestral existente. A sequência `Path.parents` é finita e
        termina na âncora do caminho ou em `.`."""
        for nivel in (self.db_path, *self.db_path.parents):
            try:
                st = nivel.stat()
            except FileNotFoundError:
                try:
                    nivel.lstat()
                except FileNotFoundError:
                    continue  # nem o link existe: sobe mais um nível
                except OSError as exc:
                    raise Unavailable('stj_indice_ilegivel') from exc
                raise Unavailable('stj_indice_ilegivel')  # link simbólico quebrado
            except OSError as exc:
                raise Unavailable('stj_indice_ilegivel') from exc
            if nivel == self.db_path or not stat_mod.S_ISDIR(st.st_mode):  # o índice surgiu entre as duas leituras: não se afirma ausência
                raise Unavailable('stj_indice_ilegivel')
            return False
        raise Unavailable('stj_indice_ilegivel')

    def _espelhos(self, key: dict) -> tuple[list[str], int, bool, list[tuple[str, str, str]]]:
        """Índice local, sem rede: (acertos permitidos da classe completa e do número, espelhos ocultos por veto,
        UF divergente)."""
        if not self._indice_existe():
            raise Unavailable('stj_indice_local_ausente')
        try:
            with self._ler_indice() as (conn, livre):
                # Os espelhos de obtenção vetada (0106) saem do candidato e dos acertos, mas contam como multiplicidade
                # conhecida: a listagem que os ocultou não é completa e não prova a unicidade (0112).
                rows = conn.execute('SELECT payload, (' + livre + ') AS livre FROM fts_stj').fetchall()  # noqa: S608
                hits = []
                ocultos = 0
                uf_divergente = False
                ocultos_dados: list[tuple[str, str, str]] = []  # (id, UF, data ISO) só para a colisão datada, nunca exposto
                for row in rows:
                    item = json.loads(row[0])
                    if not isinstance(item, dict):
                        raise ValueError('payload')
                    if not (classe_chave(_classe_do_item(item)) == classe_chave(str(key['classe']))
                            and re.sub(r'\D', '', str(item.get('numeroProcesso') or '')) == re.sub(r'\D', '', str(key['numero']))):
                        continue
                    if not row[1]:
                        ocultos += 1
                        ocultos_dados.append((str(item.get('id') or item.get('numeroDocumento')),
                                              str(item.get('siglaUF') or item.get('siglaUf') or item.get('uf') or '').upper(),
                                              data_iso_valida(item.get('dataDecisao')) or ''))
                        continue
                    uf = str(item.get('siglaUF') or item.get('siglaUf') or item.get('uf') or '').upper()
                    # A listagem conta todos os espelhos da classe e do número (o número é nacional): UF divergente
                    # é conflito de dado, não prova de unicidade. O candidato só sai se o espelho é único e a UF
                    # citada não diverge (UF ausente no espelho não exclui).
                    hits.append(str(item.get('id') or item.get('numeroDocumento')))
                    if key.get('uf') and uf and uf != str(key['uf']).upper():
                        uf_divergente = True
        except (sqlite3.Error, ValueError, TypeError, AttributeError) as exc:
            # índice presente que não se consegue ler: indisponibilidade controlada (distinta do arquivo ausente)
            raise Unavailable('stj_indice_ilegivel') from exc
        return hits, ocultos, uf_divergente, ocultos_dados

    def conferir_indice(self, key: dict) -> dict:
        """Listagem do índice local pela classe e o número (offline): `acertos`, `ocultos` e `completa`."""
        hits, ocultos, _, _ = self._espelhos(key)
        return {'acertos': list(hits), 'ocultos': ocultos, 'completa': not ocultos}

    def colide_oculto(self, key: dict, data: str, ignorar: Any = None) -> bool:
        """Offline: algum espelho oculto por veto (0106) da classe e do número, de UF compatível e de mesma data ou sem data
        (não distinguível), que não seja o documento `ignorar`? Só o indicador: nada do espelho oculto sai daqui."""
        _, _, _, ocultos = self._espelhos(key)
        uf = str(key.get('uf') or '').upper()
        ignorados = {str(i) for i in ([ignorar] if isinstance(ignorar, str) else (ignorar or ()))}
        return any(i not in ignorados and (not uf or not u or u == uf) and (not d or d == data) for i, u, d in ocultos)

    def resolve(self, key: Any, listagem: dict | None = None) -> Candidate | None:
        if isinstance(key, dict) and key.get('classe') and key.get('numero'):
            hits, ocultos, uf_divergente, _ = self._espelhos(key)
            # Todas as correspondências da classe completa e do número vão na `listagem` da chamada: o serviço
            # indexa todas quando há mais de uma, e só a correspondência única prova a unicidade.
            if listagem is not None:
                # `documento`: identificador documental do único acerto, fixado ANTES da resolução individual
                listagem.update(acertos=list(hits), ocultos=ocultos, completa=not ocultos,
                                documento=hits[0] if len(hits) == 1 else None)
            if len(hits) != 1 or uf_divergente:
                return None
            key = {'documento': hits[0]}
        if isinstance(key, dict) and key.get('documento'):
            documento = str(key['documento'])  # acerto documental da listagem: só a chave do índice, nunca `numeroRegistro`
            key = documento
        elif isinstance(key, dict):
            documento = None
            key = key.get("numeroRegistro") or key.get("key")
        else:
            documento = None
        if not key:
            return None
        if not self._indice_existe():
            return Candidate(
                source_id=self.id,
                key=str(key),
                title=str(key),
                metadata={"reuse_policy": "CC BY — atribuição ao STJ Dados Abertos"},
            )
        try:
            with self._ler_indice() as (conn, livre):
                row = conn.execute(
                    "SELECT key, title, ementa, payload FROM fts_stj WHERE "  # noqa: S608
                    + ("key = ?" if documento else "(key = ? OR json_extract(payload,'$.numeroRegistro') = ?)")
                    + " AND " + livre, (str(key),) if documento else (str(key), str(key))).fetchone()
            if not row:
                return None
            meta = json.loads(row["payload"]) if row["payload"] else {}
            if not isinstance(meta, dict):
                raise ValueError("payload")
        except (sqlite3.Error, ValueError, TypeError) as exc:
            raise Unavailable("stj_indice_ilegivel") from exc
        meta["reuse_policy"] = "CC BY — atribuição ao STJ Dados Abertos"
        return Candidate(
            source_id=self.id,
            key=row["key"],
            title=row["title"] or row["key"],
            snippet=(row["ementa"] or "")[:300] or None,
            metadata=meta,
        )

    def fetch(self, candidate: Candidate) -> Response:
        meta = candidate.metadata
        if meta.get("_resource_sha256"):
            digest = meta["_resource_sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise Unavailable("stj_hash_recurso_invalido")
            url = meta["_resource_url"]
            recusar_api(url)  # 0106: URL vetada do índice nunca vira recibo, nem pelo cache nem pelo disco
            self._conferir_obtencao(digest, meta.get("_resource_fetched_at"), url)  # candidato anterior à marca, antes do cache
            ult = self._last_resource
            if (ult is not None and ult.sha256 == digest and ult.url == url
                    and ult.fetched_at == meta["_resource_fetched_at"]):  # obtenção = SHA + URL + instante
                return ult
            mime = "text/csv" if meta.get("_resource_kind") == "csv" else "application/json"
            body = (self.resource_dir / (digest + (".csv" if mime == "text/csv" else ".json"))).read_bytes()
            if hashlib.sha256(body).hexdigest() != digest:
                raise Unavailable("stj_hash_recurso_diverge")
            self._last_resource = Response(url, url, 200, {"content-type": mime}, body,
                            digest, meta["_resource_fetched_at"], [], mime)
            return self._last_resource
        url = candidate.metadata.get("resource_url") or candidate.url
        if not url:
            # devolve payload local como "resposta"
            payload = json.dumps(candidate.metadata, ensure_ascii=False).encode("utf-8")
            return Response(
                url=f"local://stj/{candidate.key}",
                final_url=f"local://stj/{candidate.key}",
                status=200,
                headers={"content-type": "application/json"},
                body=payload,
                sha256=__import__("hashlib").sha256(payload).hexdigest(),
                fetched_at=datetime.now(timezone.utc).isoformat(),
                redirects=[],
                mime="application/json",
            )
        return self._obter(url)

    def parse_candidate(self, resp: Response, candidate: Candidate) -> ParsedDecision:
        if resp.mime == "text/csv":
            item = _precedentes_do_csv(texto_do_response(resp)).get(candidate.key)  # mesma política do sync: a última linha vale
            if item is None:
                raise Unavailable("stj_documento_ausente_no_recurso")
            return self._decision(item)
        return self.parse(resp, key=candidate.key)

    def parse(self, resp: Response, *, key: str | None = None) -> ParsedDecision:
        if key is not None:
            if self._last_items is None or self._last_items[0] is not resp.body:
                loaded = json.loads(texto_do_response(resp))
                if isinstance(loaded,list):
                    self._last_items = (resp.body, {str(i.get('id') or i.get('numeroDocumento')):i for i in loaded if isinstance(i,dict)})
                else:
                    self._last_items = (resp.body, {str(loaded.get('id') or loaded.get('numeroDocumento')):loaded})
            data = self._last_items[1].get(key)
            if data is None:
                raise Unavailable('stj_documento_ausente_no_recurso')
        else:
            data = json.loads(texto_do_response(resp))
        if key is not None and isinstance(data, list):
            data = next((item for item in data if isinstance(item, dict)
                         and str(item.get("id") or item.get("numeroDocumento")) == key), None)
            if data is None:
                raise Unavailable("stj_documento_ausente_no_recurso")
        if isinstance(data, list) and data:
            item = data[0]
        elif isinstance(data, dict):
            item = data
        else:
            item = {}
        return self._decision(item)

    def _decision(self, item: dict[str, Any]) -> ParsedDecision:
        # Identidade = id do documento/julgamento; processo/registro = proceeding.
        official = str(item.get("id") or item.get("numeroDocumento") or "")
        if not official:
            raise Unavailable("resposta_invalida")
        raw_kind = str(item.get("tipoDeDecisao") or "acordao")
        try:
            kind = normalize_species(raw_kind)
        except ValueError:
            kind = "acordao"
        return ParsedDecision(
            profile="stj_espelho",
            kind=kind,
            court="STJ",
            official_id=official,
            ementa=item.get("ementa"),
            text=str(item.get("decisao") or item.get("ementa") or ""),
            judgment_date=_iso_from_yyyymmdd(item.get("dataDecisao")),
            publication_date=item.get("dataPublicacao"),
            rapporteur=item.get("ministroRelator"),
            organ=item.get("nomeOrgaoJulgador"),
            class_name=_classe_do_item(item) or None,
            metadata={
                "reuse_policy": "CC BY — atribuição ao STJ Dados Abertos",
                "proceeding": item.get("numeroRegistro") or item.get("numeroProcesso"),
                "numeroRegistro": item.get("numeroRegistro"),
                "numeroProcesso": item.get("numeroProcesso"),
                "referenciasLegislativas": item.get("referenciasLegislativas"),
                "situacao_precedente": item.get("situacao_precedente"),
                "divergencia_na_fonte": item.get("divergenciaNaFonte"),
                "tema": item.get("tema"),
            },
        )

    def sync(self, *, desde: str | None = None, orgaos: list[str] | None = None, max_itens: int | None = None,
             precedentes: bool | None = None) -> int:
        """Uma rodada: portão novo (escopo e teto de sessão próprios) e limite de 40 MiB por recurso."""
        with self._operacao(_LIMITE_SYNC):
            return self._sync(desde=desde, orgaos=orgaos, max_itens=max_itens, precedentes=precedentes)

    def _sync(self, *, desde: str | None = None, orgaos: list[str] | None = None, max_itens: int | None = None,
              precedentes: bool | None = None) -> int:
        """JSONs mensais recentes; max_itens por recurso; desde explícito amplia o recorte."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_stj USING fts5(
                    key UNINDEXED, title, ementa, organ, rapporteur,
                    decision_date UNINDEXED, class_name, payload UNINDEXED,
                    tokenize='unicode61 remove_diacritics 2'
                )
                """
            )
            rows_by_key = {}
            for rowid, existing_key in conn.execute('SELECT rowid,key FROM fts_stj'):
                rows_by_key.setdefault(str(existing_key), []).append(rowid)
            inserted = 0
            self.last_failures = []
            self.last_warnings = []
            packages = [p for p in (orgaos or _ESPELHOS) if p != _PRECEDENTES]
            if precedentes is None:
                precedentes = not orgaos or _PRECEDENTES in orgaos
            ymin = int(desde.replace("-", "")[:6]) if desde else 0
            for pkg in packages:
                try:
                    recursos = self.listar_recursos(pkg)
                except Exception as exc:
                    if self.sync_state is None:
                        raise
                    key = f"package:{pkg}"
                    self.sync_state.set("stj_resource", key, "indisponivel", motivo=str(exc)[:200])
                    self.last_failures.append((key, str(exc)[:200]))
                    if _interrompe(exc):
                        raise
                    continue
                if self.sync_state:
                    self.sync_state.set("stj_resource", f"package:{pkg}", "metadados")
                self._avisar_pulados(pkg)  # aviso visível por conjunto, sem virar falha
                monthly = [r for r in recursos
                           if _monthly_name(str(r.get("name", "")))
                           and str(r.get("format", "")).upper() == "JSON"
                           and int(r["name"][:6]) >= ymin]
                monthly.sort(key=lambda r: r["name"], reverse=True)
                if not monthly:
                    reason = "stj_sem_recursos_json_mensais_no_recorte"
                    if self.sync_state is None:
                        raise Unavailable(reason)
                    key = f"package:{pkg}"
                    self.sync_state.set("stj_resource", key, "indisponivel", motivo=reason)
                    self.last_failures.append((key, reason))
                    continue
                if desde is None:
                    # Um único recurso por mês; descarta ZIPs e dicionários.
                    by_month = {}
                    for res in monthly:
                        by_month.setdefault(res["name"][:6], res)
                    monthly = list(by_month.values())[:12]
                recentes = set(sorted({r["name"][:6] for r in monthly}, reverse=True)[:_MESES_REVALIDADOS])
                for res in monthly:
                    url = res.get("url")
                    if not url:
                        continue
                    rid = res.get("id") or url
                    checkpoint = f"resource:{rid}:{max_itens}"
                    meta_recurso = _meta_recurso(res)
                    agora = _agora()
                    estados = self._estados_recurso(rid)
                    ultimo_ok = max((t for t in (_ts_ok(e) for e in estados) if t), default=None)
                    # Revalidação (decisão 0039): meses recentes e capturas velhas ignoram os dois caches.
                    forcar = (res["name"][:6] in recentes or ultimo_ok is None
                              or agora - ultimo_ok > timedelta(days=_REVALIDAR_DIAS))
                    saved = next((e for e in estados if e["chave"] == checkpoint), None)
                    saved_info = (saved or {}).get("info") or {}
                    saved_ok = bool(saved and saved["status"] == "capturado"
                                    and self._bytes_ok(saved_info.get("sha256")))
                    if (saved_ok and not forcar and _meta_confere(saved_info.get("meta", {}), meta_recurso)
                            and saved_info.get("url") in (None, url) and self._visivel(saved_info)):
                        continue  # checkpoint preservado: URL, hash e bytes conferem e o índice mostra o recurso
                    novo_ok, novo_rev, tentativa = agora.isoformat(), agora.isoformat(), agora.isoformat()
                    try:
                        resp = None
                        if not forcar:
                            # O limite de indexação não muda o recurso oficial capturado.
                            for old in estados:
                                info = old["info"]
                                if old["status"] != "capturado" or not _meta_confere(info.get("meta", {}), meta_recurso):
                                    continue
                                cached_body = self._bytes_ok(info.get("sha256"))
                                receipt = self.sync_state.conn.execute(
                                    "SELECT fetched_at FROM capture WHERE sha256=? AND url=? "
                                    "AND id NOT IN (SELECT capture_id FROM capture_marca) ORDER BY fetched_at LIMIT 1",
                                    (info["sha256"], url)).fetchone() if cached_body else None
                                if receipt:
                                    resp = Response(url, url, 200, {"content-type": "application/json"}, cached_body,
                                                    info["sha256"], receipt[0], [], "application/json")
                                    novo_ok = info.get("ultima_captura_ok") or old["updated_at"]
                                    novo_rev = info.get("revalidado_em") or novo_ok
                                    tentativa = info.get("ultima_tentativa") or novo_ok
                                    break
                        if resp is None:
                            resp = self._obter(url)
                        rows = json.loads(texto_do_response(resp))
                        if not isinstance(rows, list):
                            raise Unavailable("stj_recurso_nao_lista")
                        self.resource_dir.mkdir(parents=True, exist_ok=True)
                        # Versões antigas permanecem em resource_dir (nome = sha256).
                        (self.resource_dir / (resp.sha256 + ".json")).write_bytes(resp.body)
                        selo = {"meta": meta_recurso, "ultima_tentativa": tentativa,
                                "ultima_captura_ok": novo_ok, "revalidado_em": novo_rev}
                        if saved_ok and saved_info.get("sha256") == resp.sha256 and self._visivel(saved_info):
                            # Mesmo conteúdo: só carimba a revalidação, sem reprocessar registros.
                            if self.sync_state:
                                self.sync_state.set("stj_resource", checkpoint, "capturado",
                                                    payload={**saved_info, **selo, "url": url})
                            continue
                        resource_count = 0
                        for item in rows:
                            if max_itens is not None and resource_count >= max_itens:
                                break
                            if not isinstance(item, dict):
                                continue
                            # Chave estável = id documental (não numeroRegistro/processo).
                            key = str(item.get("id") or item.get("numeroDocumento") or "")
                            if not key:
                                continue
                            item = {**item, "_resource_sha256": resp.sha256,
                                    "_resource_url": resp.final_url, "_resource_fetched_at": resp.fetched_at}
                            self._put(conn, rows_by_key, key, item)
                            inserted += 1
                            resource_count += 1
                        conn.commit()
                        if self.sync_state:
                            self.sync_state.set("stj_resource", checkpoint, "capturado",
                                                payload={"sha256": resp.sha256, "url": resp.final_url,
                                                         "n": resource_count, "mes": res["name"][:6], **selo})
                    except Exception as exc:
                        if self.sync_state is None:
                            raise
                        self.sync_state.set("stj_resource", checkpoint, "indisponivel", motivo=str(exc)[:200],
                                            payload={"ultima_tentativa": agora.isoformat(),
                                                     "ultima_captura_ok": ultimo_ok.isoformat() if ultimo_ok else None,
                                                     "sha256": saved_info.get("sha256")})
                        self.last_failures.append((checkpoint, str(exc)[:200]))
                        if _interrompe(exc):
                            raise
                        continue
            if precedentes:
                try:
                    inserted += self._sync_precedentes(conn, rows_by_key, max_itens)
                except Exception as exc:
                    if self.sync_state is None:
                        raise
                    self.sync_state.set("stj_resource", f"package:{_PRECEDENTES}", "indisponivel", motivo=str(exc)[:200])
                    self.last_failures.append((f"package:{_PRECEDENTES}", str(exc)[:200]))
                    if _interrompe(exc):
                        raise
            conn.commit()
            return inserted
        finally:
            conn.close()

    def _estados_recurso(self, rid: str) -> list[dict[str, Any]]:
        if not self.sync_state:
            return []
        rows = self.sync_state.conn.execute(
            "SELECT chave, status, updated_at, payload_json FROM sync_state WHERE fonte='stj_resource' AND chave LIKE ?",
            (f"resource:{rid}:%",)).fetchall()
        return [{"chave": r[0], "status": r[1], "updated_at": r[2],
                 "info": json.loads(r[3]) if r[3] else {}} for r in rows]

    @contextlib.contextmanager
    def _ler_indice(self):
        """Leitura do índice SEM obtenção vetada (0106, item 3): o índice e o banco do home (ao lado) abrem só para leitura e o
        filtro vale antes de COUNT e LIMIT. Obtenção (bytes + instante) vetada = recibo cuja URL inicial ou final é `/api/`
        (a MESMA regra `_em_api` da migração 022, registrada como função SQL: pré e pós-022 iguais) e nenhum recibo permitido
        com a URL da linha do índice. Erro ao consultar a proveniência é `unavailable`. Entrega (conexão, fragmento SQL `livre`)."""
        conn = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        livre = "1"
        banco = self.db_path.parent / "verifica.sqlite3"
        try:
            conn.create_function("fv_em_api", 1, _em_api_migracao, deterministic=True)
            # Linha cuja PRÓPRIA URL de recurso é `/api/` é vetada, com ou sem recibo correspondente.
            livre = "NOT fv_em_api(json_extract(fts_stj.payload,'$._resource_url'))"
            if banco.is_file():
                try:
                    conn.execute("ATTACH DATABASE ? AS h", (banco.resolve().as_uri() + "?mode=ro",))
                except sqlite3.Error as exc:
                    raise Unavailable("stj_proveniencia_indisponivel") from exc
                url_linha = "json_extract(fts_stj.payload,'$._resource_url')"
                livre = (livre + " AND NOT EXISTS (SELECT 1 FROM h.capture c WHERE c.sha256=json_extract(fts_stj.payload,'$._resource_sha256') "  # noqa: S608
                         "AND c.fetched_at=json_extract(fts_stj.payload,'$._resource_fetched_at') "
                         "AND (fv_em_api(c.url) OR fv_em_api(c.final_url)) "
                         "AND NOT EXISTS (SELECT 1 FROM h.capture p WHERE p.sha256=c.sha256 AND p.fetched_at=c.fetched_at "
                         "AND NOT (fv_em_api(p.url) OR fv_em_api(p.final_url)) "
                         f"AND (p.url={url_linha} OR p.final_url={url_linha})))")
            try:
                yield conn, livre
            except sqlite3.Error as exc:
                if str(exc) in ("no such table: fts_stj", "no such table: main.fts_stj"):  # índice ainda sem a tabela: quem chamou decide (vazio)
                    raise
                raise Unavailable("stj_proveniencia_indisponivel") from exc
        finally:
            conn.close()

    def _conferir_obtencao(self, sha: str, quando: str | None, url: str) -> None:
        """Obtenção (bytes + instante) com recibo `/api/` só é lida se houver recibo PERMITIDO dos mesmos bytes e instante cuja URL
        (inicial ou final) seja a do recurso no índice; senão `Unavailable`."""
        banco = self.db_path.parent / "verifica.sqlite3"
        if not (quando and banco.is_file()):
            return
        try:
            c = sqlite3.connect(banco.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                recibos = c.execute("SELECT url, final_url FROM capture WHERE sha256=? AND fetched_at=?", (sha, quando)).fetchall()
            finally:
                c.close()
        except sqlite3.Error as exc:
            raise Unavailable("stj_proveniencia_indisponivel") from exc
        marcado = lambda r: _em_api_migracao(r[0]) or _em_api_migracao(r[1])  # noqa: E731
        if any(marcado(r) for r in recibos) and not any(not marcado(r) and url in (r[0], r[1]) for r in recibos):
            raise Unavailable(ROBOTS_VETA_API)

    def _visivel(self, info: dict[str, Any]) -> bool:
        """O índice ainda mostra entrada dos bytes deste checkpoint (a leitura filtra a obtenção vetada)? Recurso vazio vale; sem
        arquivo de índice o checkpoint decide. Erro de consulta propaga (nunca aceita o checkpoint às cegas)."""
        if info.get("n") == 0 or not self.db_path.is_file():
            return True
        with self._ler_indice() as (conn, livre):
            return conn.execute("SELECT 1 FROM fts_stj WHERE json_extract(payload,'$._resource_sha256')=? AND "  # noqa: S608
                                + livre + " LIMIT 1", (info.get("sha256"),)).fetchone() is not None

    def _bytes_ok(self, sha: str | None) -> bytes | None:
        """Bytes capturados por sha256, se o arquivo local existe e confere."""
        path = self.resource_dir / f"{sha}.json" if sha else None
        if path and path.is_file():
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() == sha:
                return body
        return None

    @staticmethod
    def _put(conn: sqlite3.Connection, rows_by_key: dict, key: str, item: dict[str, Any]) -> None:
        for rowid in rows_by_key.get(key, []):
            conn.execute("DELETE FROM fts_stj WHERE rowid = ?", (rowid,))
        cursor = conn.execute(
            """
            INSERT INTO fts_stj
            (key, title, ementa, organ, rapporteur, decision_date, class_name, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                key,
                f"{item.get('siglaClasse') or ''} {item.get('numeroProcesso') or ''}".strip(),
                item.get("ementa") or "",
                item.get("nomeOrgaoJulgador") or "",
                item.get("ministroRelator") or "",
                str(item.get("dataDecisao") or ""),
                item.get("siglaClasse") or "",
                json.dumps(item, ensure_ascii=False),
            ),
        )
        rows_by_key[key] = [cursor.lastrowid]

    def _sync_precedentes(self, conn: sqlite3.Connection, rows_by_key: dict, max_itens: int | None) -> int:
        """Temas.csv + Processos.csv (portal) -> mesmo FTS dos espelhos; paradigmas = leadingCase 'S'."""
        res: dict[str, str | None] = {}
        recursos_prec = self.listar_recursos(_PRECEDENTES)
        self._avisar_pulados(_PRECEDENTES)
        for r in recursos_prec:
            nome = str(r.get("name") or "").casefold()  # o portal registra `temas.csv`; a caixa não distingue
            if nome in res and res[nome] != r.get("url"):
                raise Unavailable("stj_precedentes_recurso_ambiguo")
            res[nome] = r.get("url")
        if not all(res.get(n) for n in ("temas.csv", "processos.csv")):  # os DOIS antes do primeiro download
            raise Unavailable("stj_precedentes_recurso_ausente")
        got = {name: self._obter(res[name]) for name in ("temas.csv", "processos.csv")}
        self.resource_dir.mkdir(parents=True, exist_ok=True)
        for r in got.values():
            (self.resource_dir / (r.sha256 + ".csv")).write_bytes(r.body)
        para: dict[str, list[str]] = {}
        for row in _csv_rows(texto_do_response(got["processos.csv"])):
            if (row.get("leadingCase") or "").strip() == "S" and (row.get("Processo") or "").strip():
                para.setdefault(row["sequencialPrecedente"].strip(), []).append(row["Processo"].strip())
        temas = got["temas.csv"]
        n = 0
        for key, item in _precedentes_do_csv(texto_do_response(temas)).items():
            if max_itens is not None and n >= max_itens:
                break
            self._put(conn, rows_by_key, key, {
                **item,
                # não autenticados: vêm de Processos.csv e nunca entram no texto probatório
                "processosParadigmaNaoAutenticados": para.get(item["_seq"], []),
                "_resource_sha256": temas.sha256, "_resource_url": temas.final_url,
                "_resource_fetched_at": temas.fetched_at, "_resource_kind": "csv",
                "_processos_sha256": got["processos.csv"].sha256})
            n += 1
        conn.commit()
        if self.sync_state:
            self.sync_state.set("stj_resource", f"package:{_PRECEDENTES}", "capturado",
                                payload={"sha256": temas.sha256, "url": temas.final_url, "n": n})
        return n

    def _count(self, estrito: bool = False) -> int:
        """Linhas do índice. `estrito` (health): erro de leitura do índice propaga, em vez de virar zero e disparar download;
        só a ausência da própria `fts_stj` (índice ainda não criado) conta como vazio."""
        try:
            with self._ler_indice() as (conn, livre):
                return int(conn.execute("SELECT COUNT(*) FROM fts_stj WHERE " + livre).fetchone()[0])  # noqa: S608
        except sqlite3.Error as exc:
            if estrito and str(exc) not in ("no such table: fts_stj", "no such table: main.fts_stj"):
                raise
            return 0


# tipoPrecedente do CSV -> (classe, espécie). Só Tema (repetitivo) e IAC; Controvérsia/SIRDR/PUIL ficam fora.
_TIPOS_PRECEDENTE = {"Tema": ("Tema Repetitivo", "repetitivo"), "IAC": ("IAC", "irdr_iac")}


def _csv_rows(texto: str) -> list[dict[str, str]]:
    """Linhas do CSV a partir do texto da interpretação única (BOM UTF-8 já consumido por ela)."""
    return list(csv.DictReader(io.StringIO(texto, newline="")))


def _situacao_estruturada(texto: str) -> dict[str, Any]:
    n = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))
    if "cancel" in n:
        valor = "cancelada"
    elif "revis" in n:
        valor = "revisada"
    elif "supera" in n:
        valor = "superada"
    elif n.startswith(("transito em julgado", "acordao publicado")):
        valor = "vigente"
    else:  # afetado, em julgamento, sobrestado, vazio...: não é vigência demonstrada
        valor = "desconhecida"
    return {"valor": valor, "texto_oficial": texto or None}


def _precedentes_do_csv(texto: str) -> dict[str, dict[str, Any]]:
    """Linhas repetidas da mesma chave: a última vale; divergência de tese/situação fica declarada."""
    items: dict[str, dict[str, Any]] = {}
    for row in _csv_rows(texto):
        item = _precedente_item(row)
        if not item:
            continue
        anterior = items.get(item["id"])
        if anterior and ((anterior["teseFirmada"], anterior["situacao"]) != (item["teseFirmada"], item["situacao"])
                         or anterior.get("divergenciaNaFonte")):
            item["divergenciaNaFonte"] = True
        items[item["id"]] = item
    for item in items.values():
        if item.get("divergenciaNaFonte"):
            item["ementa"] += "\nDivergência na fonte: linhas repetidas com tese ou situação distintas; prevalece a última."
    return items


def _precedente_item(row: dict[str, str]) -> dict[str, Any] | None:
    tipo = _TIPOS_PRECEDENTE.get((row.get("tipoPrecedente") or "").strip())
    numero = (row.get("numeroPrecedente") or "").strip()
    if not tipo or not numero:
        return None
    classe, species = tipo

    def f(name: str) -> str:
        return " ".join((row.get(name) or "").split())

    partes = [f"{classe} {numero}. Situação: {f('situacao') or 'não informada'}."]
    for rotulo, campo in (("Questão submetida a julgamento", "questaoSubmetidaAJulgamento"),
                          ("Tese firmada", "teseFirmada"), ("Súmula originada", "sumulaOriginada")):
        if f(campo):
            partes.append(f"{rotulo}: {f(campo)}")
    return {
        "id": f"{'tema' if species == 'repetitivo' else 'iac'}:{numero}",
        "tipoDeDecisao": species,
        "siglaClasse": classe,
        "numeroProcesso": numero,
        "ementa": "\n".join(partes),
        "nomeOrgaoJulgador": f("orgaoJulgador"),
        "dataDecisao": f("dataJulgamento") or None,
        "situacao": f("situacao"),
        "teseFirmada": f("teseFirmada"),
        "situacao_precedente": _situacao_estruturada(f("situacao")),
        "_seq": (row.get("sequencialPrecedente") or "").strip(),
    }


def _fts_query(q: str) -> str:
    tokens = [t for t in q.replace('"', " ").split() if t]
    if not tokens:
        return '""'
    return " AND ".join(f'"{t}"' for t in tokens)


def _monthly_name(name: str) -> bool:
    if not re.fullmatch(r"\d{8}\.json", name):
        return False
    try:
        datetime.strptime(name[:8], "%Y%m%d")
    except ValueError:
        return False
    return True


def _dia_iso(value: Any) -> str | None:
    """AAAAMMDD, AAAA-MM-DD[...] ou DD/MM/AAAA -> AAAA-MM-DD; sem data reconhecível, None (fora da janela)."""
    s = str(value or "").strip()
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", s) or re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if not m:
        return None
    a, b, c = m.groups()
    return f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}"


def _iso_from_yyyymmdd(value: Any) -> str | None:
    if not value:
        return None
    s = str(value)
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s
