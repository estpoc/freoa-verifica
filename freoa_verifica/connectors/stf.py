"""Conector STF — portal (sem WAF) + repercussão geral; busca textual sob WAF."""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import threading
import time
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterator
from urllib.parse import urlencode, urljoin


from freoa_verifica.connectors import stf_api, stf_portao
from freoa_verifica.connectors.base import (
    Candidate,
    Connector,
    HealthProbe,
    HealthReport,
    ParsedDecision,
    Unavailable,
    register,
)
from freoa_verifica.connectors.challenge import detect_challenge, unavailable_from_challenge
from freoa_verifica.connectors.guarda import BLOQUEIAM_A_FONTE, ativa as guarda_ativa, da_chamada
from freoa_verifica.connectors.httputil import connector_fetch
from freoa_verifica.identidade_http import UA_POR_CONECTOR
from freoa_verifica.texto_resposta import arvore_html, corpo_binario, texto_do_response
from freoa_verifica.transport import Response

_HOSTS = frozenset(
    {
        "portal.stf.jus.br",
        "sistemas.stf.jus.br",
        "jurisprudencia.stf.jus.br",
    }
)
_HOSTS_SEM_API = _HOSTS - {"jurisprudencia.stf.jus.br"}  # destinos admitidos fora da API (nunca levam ao host da API)
_PREFIXES = {
    "portal.stf.jus.br": (
        "/processos/",
        "/jurisprudenciaRepercussao/",
        "/util/",
        "/arquivo/",
        "/jurisprudencia/sumariosumulas.asp",
    ),
    "sistemas.stf.jus.br": ("/repgeral/",),
    "jurisprudencia.stf.jus.br": ("/api/",),
}

# base do sumário oficial -> (classe, espécie); detalhe = mesma página com &sumula=<id>
SUMULA_BASES = {30: ("Súmula", "sumula"), 26: ("Súmula Vinculante", "sumula_vinculante")}
_SUMARIO = "https://portal.stf.jus.br/jurisprudencia/sumariosumulas.asp"
_SUMULA_RE = re.compile(r"^(Súmula(?: Vinculante)?)\s+(\d+)\s*(?:\((\w+)\))?$")

_MAINTENANCE = re.compile(r"em\s+manuten[cç][aã]o|sistema\s+indispon[ií]vel|maintenance", re.I)

_MIMES = frozenset({"text/html", "application/json", "application/pdf", "text/plain", "application/octet-stream"})

# -- API de jurisprudência: coleta por janela de data --------------------------------------------------------------

RITMO_API_S = 5.0  # intervalo mínimo entre dois pedidos a jurisprudencia.stf.jus.br (plano 1.5.0: STF, 5 s por host)
TAMANHO_PAGINA = stf_api.TAMANHO_MAX  # documentos por página da janela (testes reduzem)
MAX_PAGINAS_JANELA = 400  # teto de páginas (dados + a vazia final) de uma base numa janela: ~99.750 documentos; com o total exato
# da 1ª página, uma janela maior é recusada antes de entregar qualquer documento da base
# Página da API: 250 acórdãos pesam ~7 MB; teto folgado, abaixo do máximo do transporte (50 MiB).
API_MAX_BYTES = 48 * 1024 * 1024
API_TIMEOUT_S = 120.0  # tempo-limite de UM pedido à API: o mesmo na coleta e na captura
# O texto de uma ementa/decisão pode citar "captcha": só o desafio de BORDA (AWS WAF: o cabeçalho `x-amzn-waf-action`)
# vale nesta API (e o 202); marcadores de corpo de outras famílias dariam falso desafio em texto jurídico.
API_IGNORA_DESAFIO = frozenset({"captcha", "f5", "tspd", "bobcmn", "cloudflare", "aws_waf"})
API_CABECALHOS = {"Content-Type": "application/json", "Accept": "application/json"}
API_MIMES = frozenset({"application/json"})  # a API só responde JSON: HTML de 200 (SPA, desafio) nunca é resposta válida
API_MAX_REDIRECTS = 0  # um pedido, um destino: o 3xx não é seguido (o transporte recusa), nem para outro caminho `/api/`
_dormir = time.sleep  # trocáveis nos testes
_relogio = time.time  # relógio de parede: o instante do último envio é partilhado entre processos pelo estado do portão
_ESTADO = threading.local()  # por THREAD: `pedido` = o portão do pedido em curso desta thread (a trava de arquivo é dele); `em_ritmo` = esta thread está dentro de `ritmo_api`
_TRAVA_API = threading.Lock()  # autorização + pedido + marca do fim formam uma unidade: coletas concorrentes do processo se enfileiram


def _pedido_ativo() -> stf_portao.PortaoApi | None:
    return getattr(_ESTADO, "pedido", None)


def reclassificar_api(exc: Unavailable) -> Unavailable:
    """202 na API (corpo vazio ou `x-amzn-waf-action`) é desafio de borda: motivo próprio, nunca contornado.

    Com prova da AWS (cabeçalho ou marcador) o motivo é `stf_api_desafio_waf`; 202 nu ou com evidência de outra família fica no genérico
    `stf_api_desafio_202`, mantida a categoria que o transporte provou (decisão 0045: categoria só por prova)."""
    if exc.evidencia.get("status") == 202 or exc.reason in {"desafio_aws_waf", "stf_api_desafio_waf"}:
        prova = exc.categoria == "ambiental_desafio" and exc.reason in {"desafio_aws_waf", "stf_api_desafio_waf"}  # outra família (ex.: CAPTCHA) não é diagnóstico de WAF
        return Unavailable("stf_api_desafio_waf" if prova else "stf_api_desafio_202", exc.categoria,
                           {**exc.evidencia, "fonte": "jurisprudencia.stf.jus.br/api"})
    return exc


@contextlib.contextmanager
def ritmo_api() -> Iterator[None]:
    """UM pedido à API, do portão à marca do fim: vale para a coleta e para a captura por consulta (a captura por URL e `fetch` recusam o host da API).

    A trava de arquivo do estado fica tomada durante o pedido inteiro (`PortaoApi.pedido`): rota desligada, host bloqueado, teto diário e
    intervalo de 5 s (do FIM do último pedido, também entre processos) recusam ou esperam sob a trava, e só então o pedido é debitado.
    Falha que bloqueia a fonte (desafio de borda, recusa do identificador) é gravada no estado ANTES de qualquer outro processamento da
    resposta, para valer entre janelas e processos."""
    stf_portao.exigir_ligada()
    if getattr(_ESTADO, "em_ritmo", False):  # reentrada na mesma thread (ex.: callback de robots): recusa já, sem esperar a trava que ela mesma tem
        raise Unavailable("stf_api_reentrada", None, {"fonte": "jurisprudencia.stf.jus.br/api"})
    _ESTADO.em_ritmo = True  # ANTES de esperar a trava: um tratador de sinal que reentre durante a espera é recusado, em vez de esperar e ser admitido depois
    try:
        with _TRAVA_API:
            with stf_portao.PortaoApi().pedido(lambda: _relogio(), lambda s: _dormir(s), RITMO_API_S) as portao:
                _ESTADO.pedido = portao
                try:
                    yield
                except Unavailable as exc:
                    if desafio_provado_ou_resposta_ilegivel(exc):
                        try:
                            portao.bloquear(exc, forcar=True)
                        except Exception as falha:  # noqa: BLE001 - o motivo original (403, resposta ilegível) é o que sobe
                            exc.add_note(f"falha ao gravar o bloqueio ({falha!r}); a marca pendente mantém o host parado")
                    raise
                finally:
                    _ESTADO.pedido = None
    finally:
        _ESTADO.em_ritmo = False


def _registrar_resposta_da_api(status: int) -> None:
    """`ao_responder=` de `connector_fetch` nas chamadas da API (a coleta e a captura por consulta só pedem `API_URL`, sem redirecionamento): registra o
    status da resposta que o transporte DEVOLVEU ou da falha de status que ele levantou, antes de `httputil` mapear qualquer coisa, no pedido em curso.
    O registro é a PROVA POSITIVA de resposta que deixa o portão liberar o host; resposta ou falha reaproveitada da guarda não chama esta função."""
    portao = _pedido_ativo()
    if portao is not None:
        portao.registrar_resposta(status)


def desafio_provado_ou_resposta_ilegivel(exc: Unavailable) -> bool:
    """Quando uma falha no host da API para o host (por estado persistente): desafio provado (cabeçalho da AWS, 202, recusa do identificador)
    ou resposta que NÃO é um envelope JSON legível (tipo recusado, corpo que não decodifica, JSON inválido, envelope fora do esquema). O que este
    critério não bloqueia (5xx, 4xx comuns) ainda passa pelo portão, que bloqueia todo desfecho SEM resposta HTTP (rede, prazo, erro interno: falha fechada); envelope válido nunca bloqueia por palavras do conteúdo (a ementa pode citar "captcha")."""
    status = exc.evidencia.get("status")
    return (exc.categoria in BLOQUEIAM_A_FONTE or exc.categoria == "resposta_inesperada"
            or exc.reason in {"stf_api_desafio_waf", "stf_api_desafio_202"}
            or status == 429  # limite de taxa do host: para o host
            or (type(status) is int and 200 < status < 300))  # qualquer outro 2xx (204, 206...): só 200 com envelope válido é sucesso


def _bloquear_host(exc: Unavailable) -> None:
    """Resposta ilegível vista FORA do pedido (captura): o host para na guarda da chamada e no estado persistente."""
    guarda = guarda_ativa()
    if guarda is not None and exc.categoria in BLOQUEIAM_A_FONTE:
        guarda.bloqueios.setdefault(stf_portao.HOST, exc)
    portao = _pedido_ativo() or stf_portao.PortaoApi()  # só o pedido DESTA thread; fora dele, portão novo que toma a trava (nunca o de outra thread)
    try:
        portao.bloquear(exc, forcar=True)
    except Exception as falha:  # noqa: BLE001 - o motivo original (resposta ilegível) é o que sobe; a marca pendente (se dentro do pedido) mantém o host parado
        exc.add_note(f"falha ao gravar o bloqueio ({falha!r})")


def ler_envelope_da_resposta(resp: Any) -> stf_api.Envelope:
    """Ponto único de interpretação de uma resposta da API: `application/json` e envelope legível, ou a resposta é ilegível e o host para."""
    try:
        if getattr(resp, "status", 200) != 200:  # só 200 com envelope JSON válido é sucesso
            raise stf_api.invalido("stf_api_status_inesperado")
        _exigir_json(resp)
        return stf_api.ler_envelope(texto_do_response(resp))
    except Unavailable as exc:
        if desafio_provado_ou_resposta_ilegivel(exc):
            _bloquear_host(exc)
        raise


def total_exato_da_primeira_pagina(envelope: stf_api.Envelope, base: str) -> int:
    """A 1ª página tem de trazer o total EXATO (`relation: eq`); sem ele nem "zero documentos" vale como zero. Total acima do teto de
    páginas da coleta (`MAX_PAGINAS_JANELA` de `TAMANHO_PAGINA`, a vazia final contada) é recusado aqui: coleta e captura, o mesmo teto."""
    if envelope.total is None or not envelope.total_exato:
        raise stf_api.invalido("stf_api_total_ausente_ou_inexato")
    if -(-envelope.total // TAMANHO_PAGINA) + 1 > MAX_PAGINAS_JANELA:
        raise Unavailable("stf_api_limite_de_paginas", None, {"base": base, "total": envelope.total})
    return envelope.total


def _resumo_da_fonte(fonte: dict[str, Any]) -> str:
    """sha256 do `_source` INTEIRO em forma canônica (chaves ordenadas), sem o `id` da API: o mesmo identificador jurídico (uma súmula)
    pode ter ids diferentes e é isso que se confere; qualquer outro campo diferente muda o resumo."""
    canonico = json.dumps({k: v for k, v in fonte.items() if k != "id"}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def recusa_da_leitura(ler: Callable[[stf_api.Envelope], Any], envelope: stf_api.Envelope) -> Unavailable | None:
    """Lê a página DENTRO do pedido (`ritmo_api`), antes de o portão limpar a marca `pendente`. Recusa de dado (`Unavailable`: página que a
    coleta não aceita) é DEVOLVIDA, para o chamador levantá-la depois do pedido: ela encerra a janela mas não bloqueia o host. Qualquer outra
    exceção sobe pelo portão do pedido, que grava `stf_api_sem_resposta_<Tipo>` antes de propagar (e, se a gravação falhar, a marca
    `pendente` fica e mantém o host parado), exatamente como numa falha dentro da chamada."""
    try:
        ler(envelope)
    except Unavailable as recusa:
        return recusa
    return None


def conferir_pagina(envelope: stf_api.Envelope, *, base: str, de: str, ate: str, campo_data: str, tamanho: int, vistos: int,
                    total: int, cursor: str | None, conteudos: dict[str, str] | None = None) -> list[ParsedDecision]:
    """Tudo o que se confere numa página ANTES de entregar qualquer documento dela; é a mesma função da coleta e da captura (a
    captura não grava o que a coleta recusaria). Devolve os documentos lidos; recusa com `Unavailable` de marcador próprio.

    Ordem estrita dos ids e cursor que avança; contagem exata (`min(tamanho, total - vistos)`); todos os hits lidos pelo esquema;
    data de cada um dentro da janela; mesmo `official_id` com `_source` diferente na janela: por identificador só se retém o RESUMO
    (sha256, 64 caracteres) do `_source`, nunca o conteúdo, e o dicionário `conteudos` só é atualizado se a página inteira passa."""
    ids = [h["id"] for h in envelope.hits]
    if ids and (any(a >= b for a, b in zip(ids, ids[1:])) or (cursor is not None and ids[0] <= cursor)):
        raise stf_api.invalido("stf_api_sem_progresso")  # a API repetiu ou desordenou: parar, nunca repetir
    if len(ids) != min(tamanho, total - vistos):
        raise stf_api.invalido("stf_api_total_divergente")
    pagina = [stf_api.parse_hit(base, h) for h in envelope.hits]  # tudo ou nada: nenhum hit sai de página inválida
    retido = {} if conteudos is None else conteudos
    novos: dict[str, str] = {}  # só o desta página: nada de copiar o que já se reteve
    for p, h in zip(pagina, envelope.hits):
        dia = p.judgment_date if campo_data == "julgamento" else p.publication_date
        if dia is None or not de <= dia <= ate:  # a API ignorou o filtro: a coleta não pode virar varredura da base
            raise stf_api.invalido("stf_api_filtro_ignorado")
        resumo = _resumo_da_fonte(h["source"])
        if novos.setdefault(p.official_id, resumo) != resumo or retido.get(p.official_id, resumo) != resumo:
            raise Unavailable("resposta_inesperada", "resposta_inesperada",  # o mesmo identificador jurídico com dois `_source`
                              {"marcador": "stf_api_identificador_repetido", "official_id": p.official_id})
    retido.update(novos)
    return pagina


def _exigir_json(resp: Any) -> None:
    """A API só responde `application/json`: qualquer outro tipo, com envelope válido ou não, é `stf_api_tipo_inesperado`."""
    if str(getattr(resp, "mime", "") or "").split(";")[0].strip().lower() != "application/json":
        raise stf_api.invalido("stf_api_tipo_inesperado")


class LeituraDaPrimeiraPagina:
    """A conferência da primeira página da captura por consulta, a mesma da coleta (`conferir_pagina`), feita pelo pedido: `sob_trava(resp)` roda
    DENTRO de `ritmo_api` (antes de a marca `pendente` sair) e `validar()` levanta, depois dele, a recusa de dado que a leitura devolveu.
    HTML, desafio, corpo vazio, JSON de outra forma ou página que a coleta recusaria = `Unavailable` com motivo, nunca captura."""

    def __init__(self, *, base: str, desde: Any, ate: Any, campo_data: str, tamanho: int) -> None:
        self._args = dict(base=base, de=stf_api.data_iso(desde, "desde"), ate=stf_api.data_iso(ate, "ate"),
                          campo_data=campo_data, tamanho=tamanho)
        self._recusa: Unavailable | None = None

    def _ler(self, envelope: stf_api.Envelope) -> None:
        total = total_exato_da_primeira_pagina(envelope, self._args["base"])
        conferir_pagina(envelope, vistos=0, total=total, cursor=None, **self._args)

    def sob_trava(self, resp: Any) -> None:
        self._recusa = recusa_da_leitura(self._ler, ler_envelope_da_resposta(resp))  # envelope ilegível levanta aqui e bloqueia, como antes

    def validar(self, resp: Any) -> None:
        if self._recusa is not None:
            raise self._recusa


def _janela(inicio: Any, fim: Any) -> tuple[str, str]:
    de, ate = stf_api.data_iso(inicio, "inicio"), stf_api.data_iso(fim, "fim")
    if de > ate:
        raise stf_api.LimiteDaApi("stf_api_janela_invertida")
    stf_api.dia_seguinte(ate)  # `date.max` não tem dia seguinte: erro de argumento aqui, não no primeiro `next()`
    return de, ate


def _percorrer_janela(con: "StfConnector", de: str, ate: str, bases: tuple[str, ...],
                      campo_data: str) -> Iterator[ParsedDecision]:
    """Corpo de `StfConnector.coletar_janela`: cada página é pedida sob a guarda da chamada (nunca uma guarda aberta entre dois
    `yield`)."""
    for base in bases:
        cursor: str | None = None
        vistos, total = 0, 0
        conteudos: dict[str, str] = {}
        for _ in range(MAX_PAGINAS_JANELA):
            lidas: list[ParsedDecision] = []

            def ler(envelope: stf_api.Envelope) -> None:  # roda DENTRO do pedido: a marca `pendente` só sai depois desta leitura
                nonlocal total
                if cursor is None:
                    total = total_exato_da_primeira_pagina(envelope, base)  # inclui o teto de páginas (dados + a vazia final)
                elif envelope.total is not None and (not envelope.total_exato or envelope.total != total):
                    raise stf_api.invalido("stf_api_total_mudou")  # `total` que VEM tem de ser `eq` e o da 1ª página; ausente é permitido
                lidas.extend(conferir_pagina(envelope, base=base, de=de, ate=ate, campo_data=campo_data, tamanho=TAMANHO_PAGINA,
                                             vistos=vistos, total=total, cursor=cursor, conteudos=conteudos))

            with da_chamada():
                envelope = con._pagina_api(stf_api.montar_consulta(
                    base, tamanho=TAMANHO_PAGINA, depois_de=cursor, desde=de, ate=ate, campo_data=campo_data, total=cursor is None), ler)
            pagina = lidas
            if not pagina:
                break
            cursor = envelope.hits[-1]["id"]
            vistos += len(pagina)
            yield from pagina
        else:
            raise Unavailable("stf_api_limite_de_paginas", None, {"base": base})
        if total != vistos:  # `relation: eq` e a conta não fecha: documentos faltaram ou sobraram
            raise stf_api.invalido("stf_api_total_divergente")


_ORIENTACAO_403 = (
    "STF recusou o cliente identificado (HTTP 403). A ferramenta não contorna a recusa e não há sessão assistida "
    "para o STF nesta versão. Nada foi confirmado nem negado: confira diretamente no portal do STF."
)


def _fetch_portal(url: str, *, user_agent: str, **kwargs: Any) -> Response:
    """`connector_fetch` das chamadas ao portal e a `sistemas.stf.jus.br`: o 403 sem marcador (`recusa_identificado`) ganha
    `evidencia["orientacao"]`; reason, categoria e o resto da evidência ficam e nada é repetido. A rota da API não passa por aqui."""
    try:
        return connector_fetch(url, user_agent=user_agent, **kwargs)
    except Unavailable as exc:
        if exc.reason != "http_403" or exc.categoria != "recusa_identificado":
            raise
        raise Unavailable(exc.reason, exc.categoria, {**exc.evidencia, "orientacao": _ORIENTACAO_403}) from exc


@register
class StfConnector(Connector):
    id = "stf"
    authority = "Supremo Tribunal Federal"
    hosts = _HOSTS
    path_prefixes = _PREFIXES
    mimes = _MIMES
    user_agent = UA_POR_CONECTOR["stf"]
    coverage = {
        "colecoes": ["processos", "decisoes", "repercussao_geral", "sumulas", "sumulas_vinculantes"],
        "periodo": "acervo portal",
        "busca_textual": False,  # WAF em jurisprudencia.stf.jus.br
        "ementa": True,
        "inteiro_teor": True,
        "atualizacao": "sob demanda",
        "nota": "busca textual livre → unavailable(stf_busca_textual_sob_waf)",
        "recusa_observada": "15 e 16/12/2026 e <data da V2>: portal.stf.jus.br respondeu HTTP 403 ao cliente identificado em /processos/; consulta ao vivo pode sair unavailable(http_403); acervo local não afetado",
    }

    def health(self) -> HealthReport:
        probes: list[HealthProbe] = []
        try:
            cand = self.resolve({"classe": "ADI", "numero": 7000})
            assert cand is not None
            probes.append(HealthProbe("positivo", "ok", cand.metadata.get("incidente")))
        except Exception as exc:
            probes.append(HealthProbe("positivo", "unavailable", str(exc)[:200]))
        try:
            self.search("liberdade de expressão")
            probes.append(HealthProbe("negativo", "failed", "busca deveria unavailable"))
        except Unavailable as exc:
            if "stf_busca_textual_sob_waf" in exc.reason or "desafio" in exc.reason:
                probes.append(HealthProbe("negativo", "ok", exc.reason))
            else:
                probes.append(HealthProbe("negativo", "unavailable", exc.reason))
        except Exception as exc:
            probes.append(HealthProbe("negativo", "unavailable", str(exc)[:200]))
        try:
            cand = self.resolve({"classe": "ADI", "numero": 7000})
            assert cand is not None
            decisoes = self.list_decisoes(cand.metadata["incidente"])
            probes.append(
                HealthProbe(
                    "documento",
                    "ok" if decisoes else "failed",
                    f"n={len(decisoes)}",
                )
            )
        except Exception as exc:
            probes.append(HealthProbe("documento", "unavailable", str(exc)[:200]))
        return HealthReport(
            self.id,
            tuple(probes),
            checked_at=datetime.now(timezone.utc).isoformat(),
        )

    def search(self, q: str, **filtros: Any) -> list[Candidate]:
        """Busca textual da jurisprudência está sob AWS WAF."""
        # processo por classe+numero na query
        m = re.search(r"(?i)\b([A-Z]{2,6})\s*(\d+)\b", q or "")
        if m and not filtros.get("forcar_textual"):
            cand = self.resolve({"classe": m.group(1), "numero": int(m.group(2))})
            return [cand] if cand else []
        if filtros.get("tema"):
            return self.resolve_tema(int(filtros["tema"]))
        raise Unavailable("stf_busca_textual_sob_waf")

    # -- API de jurisprudência (POST JSON pela porta única do transporte) -------------------------------------------

    def _pagina_api(self, consulta: dict[str, Any], ler: Callable[[stf_api.Envelope], Any] | None = None) -> stf_api.Envelope:
        """Um POST (sem repetição: o transporte não repete POST) e o envelope validado. Desafio ou corpo que não é o
        JSON esperado = `Unavailable` com motivo; nunca "zero resultados". `ler` (a leitura dos documentos da página) roda DENTRO do pedido,
        antes de o portão limpar a marca `pendente`: exceção inesperada nela segue o caminho de falha do pedido (`recusa_da_leitura`)."""
        stf_api.conferir_corpo(consulta)  # nenhuma cláusula fora da lista fechada (nunca texto) chega à rede
        recusa = None
        with ritmo_api():  # nenhum outro pedido da API sai (deste processo) entre a espera e a marca do fim deste
            with da_chamada():
                resp = connector_fetch(
                    stf_api.API_URL, method="POST", body=stf_api.corpo_bytes(consulta), headers=API_CABECALHOS,
                    hosts=self.hosts, path_prefixes=self.path_prefixes, mimes=API_MIMES, user_agent=self.user_agent,
                    timeout=API_TIMEOUT_S, max_bytes=API_MAX_BYTES, ignore_challenge_kinds=API_IGNORA_DESAFIO,
                    reclassificar=reclassificar_api, max_redirects=API_MAX_REDIRECTS,
                    repeticao=0, waf_estrito=True, ao_responder=_registrar_resposta_da_api,
                )
            envelope = ler_envelope_da_resposta(resp)  # interpretação única; resposta ilegível bloqueia o host antes de soltar a trava
            if ler is not None:
                recusa = recusa_da_leitura(ler, envelope)
        if recusa is not None:
            raise recusa  # recusa de dado: encerra a janela depois do pedido, sem bloquear o host
        return envelope

    def coletar_janela(self, inicio: date, fim: date, *, bases: tuple[str, ...] = stf_api.BASES,
                       campo_data: str = "julgamento") -> Iterator[ParsedDecision]:
        """Documentos de `bases` cujo `campo_data` ("julgamento" ou "publicacao") cai em [inicio, fim], datas inclusivas.

        Coleta SEMPRE por faixa de data; nada aqui recebe termo de pesquisa. Argumento inválido levanta na chamada, antes de
        qualquer pedido. Paginação por `search_after` sobre `sort: id`, 250 por página, uma página por vez e >= 5 s entre
        pedidos. Cada página é lida inteira antes de entregar seus documentos. A base só termina em página vazia. Falha
        (desafio, corpo inesperado, identidade divergente, total que não fecha) levanta `Unavailable` e a coleta PARA e não há nova tentativa. Um documento já entregue pode ser contradito por página seguinte (`stf_api_identificador_repetido`, com o `official_id` na evidência): a janela é interrompida e a validade do que já saiu com esse identificador fica indeterminada, a critério do chamador."""
        de, ate = _janela(inicio, fim)
        bases = tuple(bases)
        if not bases or any(b not in stf_api.BASES for b in bases):
            raise stf_api.LimiteDaApi("stf_api_base_fora_da_coleta")
        if len(set(bases)) != len(bases):  # base repetida duplicaria a coleta (e reiniciaria a contagem de páginas)
            raise stf_api.LimiteDaApi("stf_api_base_repetida")
        if campo_data not in stf_api.CAMPOS_DATA:
            raise stf_api.LimiteDaApi(f"stf_api_campo_de_data_invalido:{campo_data}")
        return _percorrer_janela(self, de, ate, bases, campo_data)

    def resolve(self, key: Any) -> Candidate | None:
        self.last_not_found_response = None
        if isinstance(key, dict) and key.get("tema") is not None:
            found = self.resolve_tema(int(key["tema"]))
            return found[0] if found else None
        classe, numero = _parse_processo(key)
        if not classe or numero is None:
            return None
        url = (
            "https://portal.stf.jus.br/processos/listarProcessos.asp?"
            + urlencode({"classe": classe, "numeroProcesso": str(numero)})
        )
        resp = _fetch_portal(
            url,
            hosts=_HOSTS_SEM_API,  # redirecionamento ao host da API não passa pelo portão
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=45.0,
        )
        incidente = _incidente_from_response(resp)
        if not incidente:
            text = arvore_html(texto_do_response(resp)).text_content()
            if _MAINTENANCE.search(text):
                raise Unavailable("resposta_invalida")
            if re.search(r"\bProcesso\s+n[aã]o\s+encontrado\b",text,re.I):
                self.last_not_found_response = resp
                return None
            raise Unavailable("resposta_inesperada")
        return Candidate(
            source_id=self.id,
            key=f"{classe}:{numero}",
            title=f"{classe} {numero}",
            url=f"https://portal.stf.jus.br/processos/detalhe.asp?incidente={incidente}",
            metadata={
                "classe": classe,
                "numero": numero,
                "incidente": incidente,
            },
        )

    def fetch(self, candidate: Candidate) -> Response:
        incidente = candidate.metadata.get("incidente")
        if candidate.metadata.get("download_url"):
            url = candidate.metadata["download_url"]
        elif incidente:
            url = f"https://portal.stf.jus.br/processos/abaDecisoes.asp?incidente={incidente}"
        else:
            url = candidate.url
        if not url:
            raise Unavailable("sem_url")
        if stf_portao.eh_host_da_api(url):  # a API só se pede pela coleta e pela captura por consulta, que passam pelo portão
            raise Unavailable("stf_api_fora_do_fetch", None, {"fonte": "jurisprudencia.stf.jus.br/api"})
        # nenhum outro host do conector pode levar ao host da API por redirecionamento: ele não entra na lista de destinos admitidos
        return _fetch_portal(url, hosts=_HOSTS_SEM_API, path_prefixes=self.path_prefixes, mimes=self.mimes, user_agent=self.user_agent,
                               timeout=60.0, max_bytes=30 * 1024 * 1024)

    def parse(self, resp: Response) -> ParsedDecision:
        if "sumariosumulas.asp" in (resp.final_url or ""):
            return _parse_sumula(resp)
        corpo = corpo_binario(resp)
        if corpo[:4] == b"%PDF":
            return ParsedDecision(
                profile="stf_pdf",
                kind="decisao",
                court="STF",
                official_id=resp.final_url,
                text=_pdf_text(corpo),
                documents=[{"url": resp.final_url, "label": "inteiro_teor"}],
            )
        if "application/json" in (resp.mime or "") or resp.body[:1] in (b"{", b"["):
            try:
                data = json.loads(texto_do_response(resp))
            except json.JSONDecodeError:
                data = {}
            rg = (
                _rg(data)
                if isinstance(data, (dict, list))
                else {}
            )
            leading_cases = _leading_cases(rg.get("processoLeadingCase"))
            leading = leading_cases[0] if len(leading_cases) == 1 else {}
            theme_numbers = {str(item.get("numeroTema")) for item in leading_cases if item.get("numeroTema") is not None}
            return ParsedDecision(
                profile="stf_rg",
                kind="repercussao_geral",
                court="STF",
                official_id=next(iter(theme_numbers)) if len(theme_numbers) == 1 else "",
                ementa=leading.get("tituloTema"),
                text=json.dumps(leading_cases, ensure_ascii=False),
                rapporteur=leading.get("relator"),
                class_name=leading.get("siglaClasse"),
                metadata=leading if len(leading_cases) == 1 else {"leading_cases":leading_cases},
            )
        # aba decisões HTML
        items = _parse_aba_decisoes(texto_do_response(resp), base=resp.final_url)
        first = items[0] if items else {}
        return ParsedDecision(
            profile="stf_decisoes",
            kind="decisao",
            court="STF",
            official_id=first.get("id") or resp.final_url,
            ementa=first.get("nome"),
            text="\n".join(f"{i.get('data')} {i.get('nome')}" for i in items),
            judgment_date=first.get("data_iso"),
            rapporteur=first.get("julgador"),
            documents=[d for i in items for d in i.get("docs", [])],
            metadata={"items": items},
        )

    def list_decisoes(self, incidente: str | int) -> list[dict[str, Any]]:
        url = f"https://portal.stf.jus.br/processos/abaDecisoes.asp?incidente={incidente}"
        resp = _fetch_portal(
            url,
            hosts=_HOSTS_SEM_API,  # redirecionamento ao host da API não passa pelo portão
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=45.0,
        )
        return _parse_aba_decisoes(texto_do_response(resp), base=url)

    def list_sumulas(self, base: int) -> list[Candidate]:
        """Sumário oficial (HTML) -> um candidato por súmula; o enunciado vem da página de detalhe."""
        classe, _ = SUMULA_BASES[base]
        url = f"{_SUMARIO}?base={base}"
        resp = _fetch_portal(
            url,
            hosts=_HOSTS_SEM_API,  # redirecionamento ao host da API não passa pelo portão
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=60.0,
        )
        tree = arvore_html(texto_do_response(resp))
        out = []
        for a in tree.xpath('//div[@class="sumarioSumulas"]//div[contains(@class,"sumula-item")]/a[@href]'):
            m = _SUMULA_RE.match(_texto(a))
            sid = re.search(r"[?&]sumula=(\d+)", a.get("href") or "")
            if not m or not sid or m.group(1) != classe:
                raise Unavailable("resposta_inesperada")
            numero = int(m.group(2))
            detalhe = f"{url}&sumula={sid.group(1)}"
            out.append(Candidate(
                source_id=self.id, key=f"{'sv' if base == 26 else 'sumula'}:{numero}",
                title=f"{classe} {numero}", url=detalhe,
                metadata={"court": "STF", "classe": classe, "numero": numero, "download_url": detalhe,
                          "observacao": m.group(3), "kind": SUMULA_BASES[base][1]}))
        if not out:
            raise Unavailable("resposta_inesperada")
        return out

    def resolve_tema(self, tema: int) -> list[Candidate]:
        url = f"https://sistemas.stf.jus.br/repgeral/votacao?tema={int(tema)}"
        resp = _fetch_portal(
            url,
            hosts=_HOSTS_SEM_API,  # redirecionamento ao host da API não passa pelo portão
            path_prefixes=self.path_prefixes,
            mimes=self.mimes,
            user_agent=self.user_agent,
            timeout=45.0,
        )
        try:
            data = json.loads(texto_do_response(resp))
        except json.JSONDecodeError as exc:
            raise Unavailable("resposta_inesperada") from exc
        leading_cases = _leading_cases(_rg(data).get('processoLeadingCase'))
        candidates = []
        for leading in leading_cases:
            if str(leading.get('numeroTema')) != str(tema):
                raise Unavailable('identidade_tema_divergente')
            incidente = leading.get('seqObjetoIncidente')
            andamento = ('https://portal.stf.jus.br/jurisprudenciaRepercussao/'
                f'verAndamentoProcesso.asp?incidente={incidente}&numeroTema={tema}') if incidente else None
            candidates.append(Candidate(source_id=self.id,
                key=f'tema:{tema}' + (f':{incidente}' if len(leading_cases)>1 else ''),
                title=str(leading.get('tituloTema') or f'Tema {tema}'),url=andamento,
                snippet=str(leading.get('tituloTema') or '')[:300] or None,
                metadata={'tema':tema,'download_url':url,'classe':leading.get('siglaClasse'),
                    'numero':leading.get('numeroProcesso'),'incidente':incidente,
                    'relator':leading.get('relator'),'kind':'repercussao_geral','raw':leading}))
        return candidates


def _texto(el) -> str:
    # nbsp e espaço de largura zero (ex.: "cance&#8203;lada") aparecem no HTML oficial
    return " ".join(el.text_content().replace("\u200b", "").replace("\xa0", " ").split())


def _parse_sumula(resp: Response) -> ParsedDecision:
    tree = arvore_html(texto_do_response(resp))
    titulo = tree.xpath('//div[@class="titulo"]')
    corpo = tree.xpath('//div[@class="titulo"][1]/following-sibling::div[@class="parCOM"][1]')
    m = _SUMULA_RE.match(_texto(titulo[0])) if titulo else None
    if not m or not corpo or not _texto(corpo[0]):
        raise Unavailable("resposta_inesperada")
    classe, numero, obs = m.group(1), int(m.group(2)), m.group(3)
    rotulo = f"{classe} {numero}" + (f" ({obs})" if obs else "")
    return ParsedDecision(
        profile="stf_sumula",
        kind=SUMULA_BASES[26 if classe.endswith("Vinculante") else 30][1],
        court="STF",
        official_id=f"{classe} {numero}",
        ementa=f"{rotulo}. {_texto(corpo[0])}",
        text=_texto(corpo[0]),
        class_name=classe,
        metadata={"numero": numero, "observacao": obs, "processo": numero,
                  # sem observação oficial a situação é desconhecida, nunca "vigente" por silêncio
                  "situacao_precedente": {"valor": obs if obs in ("cancelada", "superada", "revisada") else "desconhecida",
                                          "texto_oficial": obs}},
    )


def _parse_processo(key: Any) -> tuple[str | None, int | None]:
    if isinstance(key, str):
        m = re.match(r"([A-Za-z]+):(\d+)$", key)
        if m:
            return m.group(1).upper(), int(m.group(2))
        m = re.match(r"([A-Za-z]+)\s*(\d+)$", key)
        if m:
            return m.group(1).upper(), int(m.group(2))
        return None, None
    if isinstance(key, dict):
        classe = key.get("classe") or key.get("class")
        numero = key.get("numero") or key.get("number")
        if classe is None or numero is None:
            return None, None
        return str(classe).upper(), int(numero)
    return None, None


def _incidente_from_response(resp: Response) -> str | None:
    final = resp.final_url or ""
    m = re.search(r"incidente=(\d+)", final)
    if m:
        return m.group(1)
    text = texto_do_response(resp)
    m = re.search(r"incidente=(\d+)", text)
    return m.group(1) if m else None


def _parse_aba_decisoes(body: bytes | str, *, base: str) -> list[dict[str, Any]]:
    tree = arvore_html(body)
    items = []
    for div in tree.xpath('//div[contains(@class,"andamento-item")]'):
        data_el = div.xpath('.//*[contains(@class,"andamento-data")]')
        nome_el = div.xpath('.//*[contains(@class,"andamento-nome")]')
        julg_el = div.xpath('.//*[contains(@class,"andamento-julgador")]')
        data = data_el[0].text_content().strip() if data_el else None
        data_iso = None
        if data and re.match(r"\d{2}/\d{2}/\d{4}", data):
            d, m, y = data.split("/")
            data_iso = f"{y}-{m}-{d}"
        docs = []
        for a in div.xpath(".//a[@href]"):
            href = a.get("href") or ""
            if re.search(r"(?:downloadPeca|downloadTexto)\.asp(?:\?|$)",href,re.I) or href.lower().endswith(".pdf"):
                docs.append(
                    {
                        "url": urljoin(base, href),
                        "label": (a.text_content() or "").strip() or "peca",
                    }
                )
        items.append(
            {
                "id": div.get("id"),
                "data": data,
                "data_iso": data_iso,
                "nome": nome_el[0].text_content().strip() if nome_el else None,
                "julgador": julg_el[0].text_content().strip() if julg_el else None,
                "docs": docs,
            }
        )
    return items


def _pdf_text(body: bytes) -> str:
    from freoa_verifica.parsers.isolated import texto_pdf_isolado

    return texto_pdf_isolado(body)


def _object(value):
    if isinstance(value, list):
        if not value:
            return {}
        if len(value) != 1:
            raise Unavailable("resposta_inesperada")
        value = value[0]
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Unavailable("resposta_inesperada")
    return value

def _rg(data):
    return _object(_object(_object(data).get("package")).get("repercussaoGeral"))


def _leading_cases(value):
    if value is None:
        return []
    cases = value if isinstance(value,list) else [value]
    if not all(isinstance(item,dict) for item in cases):
        raise Unavailable('resposta_inesperada')
    return cases


def coletar_janela(inicio: date, fim: date, **kw: Any) -> Iterator[ParsedDecision]:
    """Atalho de `StfConnector().coletar_janela` (Task J3.1): documentos do STF numa janela de datas, nunca por termo."""
    return StfConnector().coletar_janela(inicio, fim, **kw)
