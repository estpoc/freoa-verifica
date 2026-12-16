"""Captura reproduzível de respostas oficiais para fixtures e sondas.

A requisição é montada exclusivamente pelo `build_*` do conector (ou é um GET simples a uma URL da allowlist
do conector) e enviada pelo transporte (mesma allowlist, limites e UA do conector). Sondas a fontes ainda sem
conector (`fonte_sonda`, catálogo `freoa_verifica.sondas`) seguem o mesmo caminho, só por GET e com UA identificado.
Nada de rede aqui fora de `freoa_verifica.transport`.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from freoa_verifica import __version__
from freoa_verifica.connectors import stf, stf_api, tjdft, tjsp
from freoa_verifica.connectors.base import Unavailable, registry, sob_guarda
from freoa_verifica.connectors.challenge import map_transport_error
from freoa_verifica.connectors.httputil import connector_fetch, form_body, ua_header
from freoa_verifica.identidade_http import MODO_IDENTIFICADO, USER_AGENT_IDENTIFICADO
from freoa_verifica.sondas import FONTES_BARRADAS, FONTES_SONDA, HOSTS_RECUSADOS, prefixos_por_host
from freoa_verifica.transport import BlockedHost, HTTPStatusError, Session, validate_reference

UA_IDENTIFICADO = USER_AGENT_IDENTIFICADO
UA_MODOS = ("identificado", "conector")
CHAVE = re.compile(r"[a-z0-9_]+")
ORIGEM_METADADOS = "captura_instrumento"
_TJSP_FILTROS = frozenset(
    {"pagina", "sinonimos", "origem", "tipo_decisao", "numero_processo", "desde", "ate", "dt_inicio", "dt_fim"}
)
_EXTENSOES = {
    "application/json": ".json", "text/html": ".html", "application/xhtml+xml": ".html",
    "text/xml": ".xml", "application/xml": ".xml", "application/pdf": ".pdf", "text/csv": ".csv",
    "text/plain": ".txt",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


@dataclass
class RegistroCaptura:
    conector: str | None
    versao: str
    url: str
    metodo: str
    parametros: dict[str, Any] | None
    user_agent: str
    capturado_em: str
    sonda: bool = False
    fonte_sonda: str | None = None
    confirmacao_host: str | None = None  # nível (A/B) do host da fonte-sonda; None fora de fonte-sonda
    confirmado_por_titular: bool = False  # sonda em host B liberada por confirmação explícita do titular
    unavailable: bool = False
    motivo: str | None = None
    categoria: str | None = None
    evidencia: dict[str, Any] = field(default_factory=dict)
    url_final: str | None = None
    status: int | None = None
    content_type: str | None = None
    cabecalhos: dict[str, str] = field(default_factory=dict)
    sha256: str | None = None
    bytes: int | None = None
    arquivo: str | None = None
    corpo: bytes | None = field(default=None, repr=False)
    importacao_offline: dict[str, Any] | None = None

    def meta(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("corpo")
        if self.importacao_offline is None:
            d.pop("importacao_offline")
        return d


def _raiz_repo() -> Path | None:
    """Raiz do checkout (onde ficam `pyproject.toml` e `tests/`); None em instalação por wheel."""
    raiz = Path(__file__).resolve().parents[1]
    return raiz if (raiz / "pyproject.toml").is_file() else None


def recusar_destino_no_repositorio(destino: Path) -> None:
    raiz = _raiz_repo()
    if raiz is None:
        return
    alvo = Path(destino).resolve()
    if alvo == raiz or raiz in alvo.parents:
        raise ValueError("destino da sonda deve ficar fora do repositório")


# --- planejamento da requisição ---------------------------------------------------------------------


def _plano_tjdft(consulta: dict[str, Any]) -> dict[str, Any]:
    payload = tjdft.build_search_payload(
        consulta["query"],
        pagina=int(consulta.get("pagina", 0)),
        tamanho=int(consulta.get("tamanho", 10)),
        extras=consulta.get("extras"),
    )
    cab = {"Content-Type": "application/json", "Accept": "application/json"}
    corpo = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return {
        "url": tjdft.SEARCH_URL, "metodo": "POST", "parametros": payload,
        "etapas": [{"url": tjdft.SEARCH_URL, "metodo": "POST", "body": corpo, "headers": cab}],
    }


def _plano_tjsp(consulta: dict[str, Any]) -> dict[str, Any]:
    termo = consulta.get("termo")
    if not isinstance(termo, str) or not termo.strip():
        raise ValueError("consulta tjsp exige 'termo'")
    filtros = {k: v for k, v in consulta.items() if k != "termo"}
    if set(filtros) - _TJSP_FILTROS:
        raise ValueError(f"filtros desconhecidos: {sorted(set(filtros) - _TJSP_FILTROS)}")
    req = tjsp.build_cjsg_request(termo, **filtros)
    if not 1 <= req.pagina <= tjsp.MAX_PAGINA:
        raise ValueError("pagina fora do intervalo")
    previa = {
        "url": req.post_url, "metodo": "POST", "body": form_body(req.fields), "exige_cookie": "JSESSIONID",
        "headers": {"Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html"},
    }
    return {
        "url": req.page_url, "metodo": "GET", "sessao": True,
        "parametros": {
            "consulta": consulta, "formulario": req.fields,
            "etapa_previa": {"url": req.post_url, "metodo": "POST"},
        },
        "etapas": [previa, {"url": req.page_url, "metodo": "GET", "body": None, "headers": {}}],
    }


_STJ_HOST = "dadosabertos.web.stj.jus.br"
_STJ_CONJUNTO = "integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica"
_STJ_CAMINHO_CONJUNTO = f"/dataset/{_STJ_CONJUNTO}"
# UUID do conjunto de íntegras na listagem do portal; o ÚNICO que o plano de íntegras aceita (o roteiro usa esta constante).
# Outro conjunto do mesmo portal, de UUID bem formado, daria um recurso real que não é de íntegras (os espelhos, por exemplo).
STJ_INTEGRAS_CONJUNTO_UUID = "a2cd85cc-1391-4ebc-aeed-a45dd75a7987"
_STJ_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_STJ_ARQUIVOS = (  # as quatro formas de nome do recurso: o prefixo só combina com a extensão certa
    re.compile(r"(?:metadados)?([0-9]{8})\.json"), re.compile(r"(?:textos)?([0-9]{8})\.zip"))
_STJ_MIMES_PAGINA = frozenset({"text/html"})
# Só os tipos que os recibos reais mostram (os 4 JSON: `application/json`; os 4 ZIP: `application/zip`) E que o leitor aceita:
# `ler_pacote` recusa JSON sob `application/octet-stream` (`metadados_nao_utf8`), logo o plano também não o admite.
_STJ_MIMES_JSON = frozenset({"application/json"})
_STJ_MIMES_ZIP = frozenset({"application/zip"})
_STJ_TETO_PAGINA = 10 * 1024 * 1024
_STJ_TIMEOUT_PAGINA = 300.0  # downloads ficam no padrão do instrumento (60 s)
_STJ_TETO_ARQUIVO = 2 * 1024 * 1024  # fixture pequena: arquivo maior que isto o instrumento recusa
# Todo pedido de rede da captura `stj` (por consulta, por `--url`, com ou sem sonda) passa por `StjPortao`: robots do portal
# lido e guardado antes do primeiro pedido, caminho decidido pela política, 10 s por host (ou o `Crawl-Delay`, se maior),
# serializado entre processos, e teto diário de pedidos (decisão 0106 e orçamento do projeto).
_STJ_CONSULTA_PAGINA = frozenset({"alvo"})
_STJ_CONSULTA_RECURSO = frozenset({"alvo", "conjunto", "recurso", "arquivo"})


def _plano_stj_integras(consulta: dict[str, Any]) -> dict[str, Any]:
    """Um GET ao portal de dados abertos do STJ, em uma de duas formas fechadas; nunca `/api/` (o robots do portal veta).

    `{"alvo": "conjunto"}`: a página HTML do conjunto de íntegras. `{"alvo": "recurso", "conjunto": <uuid>,
    "recurso": <uuid>, "arquivo": <nome>}`: o download de um recurso DO CONJUNTO DE ÍNTEGRAS (`conjunto` tem de ser
    `STJ_INTEGRAS_CONJUNTO_UUID`; outro conjunto recusa antes da rede), com `<nome>` em `metadadosAAAAMMDD.json`,
    `AAAAMMDD.json`, `AAAAMMDD.zip` ou `textosAAAAMMDD.zip`. A URL é montada aqui a partir das partes validadas, nunca
    recebida pronta; o transporte recebe o caminho exato como único prefixo e nenhum redirecionamento é seguido.
    """
    alvo = consulta.get("alvo")
    if alvo == "conjunto" and set(consulta) == _STJ_CONSULTA_PAGINA:
        caminho, mimes, teto, extensao = _STJ_CAMINHO_CONJUNTO, _STJ_MIMES_PAGINA, _STJ_TETO_PAGINA, ".html"
    elif alvo == "recurso" and set(consulta) == _STJ_CONSULTA_RECURSO:
        conjunto, recurso, arquivo = consulta["conjunto"], consulta["recurso"], consulta["arquivo"]
        if not all(isinstance(v, str) for v in (conjunto, recurso, arquivo)):
            raise ValueError("consulta stj: conjunto, recurso e arquivo são texto")
        if not (_STJ_UUID.fullmatch(conjunto) and _STJ_UUID.fullmatch(recurso)):
            raise ValueError("consulta stj: conjunto e recurso são UUID em minúsculas")
        if conjunto != STJ_INTEGRAS_CONJUNTO_UUID:
            raise ValueError("consulta stj: o conjunto não é o conjunto de íntegras do plano")
        achado = next((m for m in (r.fullmatch(arquivo) for r in _STJ_ARQUIVOS) if m), None)
        if achado is None:
            raise ValueError("consulta stj: arquivo fora de metadadosAAAAMMDD.json, AAAAMMDD.json, AAAAMMDD.zip, textosAAAAMMDD.zip")
        dia = achado.group(1)
        try:
            date(int(dia[:4]), int(dia[4:6]), int(dia[6:]))
        except ValueError as exc:
            raise ValueError("consulta stj: data do arquivo inexistente") from exc
        zip_ = arquivo.endswith(".zip")
        caminho = f"/dataset/{conjunto}/resource/{recurso}/download/{arquivo}"
        mimes = _STJ_MIMES_ZIP if zip_ else _STJ_MIMES_JSON
        teto, extensao = _STJ_TETO_ARQUIVO, ".zip" if zip_ else ".json"
    else:
        raise ValueError('consulta stj: {"alvo": "conjunto"} ou {"alvo": "recurso", "conjunto", "recurso", "arquivo"}')
    url = f"https://{_STJ_HOST}{caminho}"
    return {
        "url": url, "metodo": "GET", "parametros": dict(consulta),
        "etapas": [{"url": url, "metodo": "GET", "body": None, "headers": {}}],
        "hosts": frozenset({_STJ_HOST}), "path_prefixes": {_STJ_HOST: (caminho,)}, "mimes": mimes,
        "max_bytes": teto, "max_redirects": 0, "extensao": extensao,
        **({"timeout": _STJ_TIMEOUT_PAGINA} if alvo == "conjunto" else {}),  # a página monta ~2.700 recursos
    }


_STF_CONSULTA = frozenset({"base", "desde", "ate", "campo_data", "tamanho"})


def _plano_stf(consulta: dict[str, Any]) -> dict[str, Any]:
    """Uma página da API de jurisprudência do STF por JANELA de data (`desde` e `ate` obrigatórios); nunca por termo."""
    consulta = copy.deepcopy(consulta)  # pedido, recibo e validação saem da MESMA cópia: o chamador pode mexer no dicionário depois
    if set(consulta) - _STF_CONSULTA or not {"base", "desde", "ate"} <= set(consulta):
        raise ValueError("consulta stf exige base, desde e ate; aceita campo_data e tamanho")
    payload = stf_api.montar_consulta(
        consulta["base"], tamanho=consulta.get("tamanho", 3), desde=consulta["desde"], ate=consulta["ate"],
        campo_data=consulta.get("campo_data", "julgamento"), total=True,
    )
    stf_api.conferir_corpo(payload)  # a mesma porta única do conector: janela invertida ou corpo fora da lista = recusa, sem rede
    corpo = stf_api.corpo_bytes(payload)
    leitura = stf.LeituraDaPrimeiraPagina(  # a mesma conferência da primeira página que a coleta faria
        base=consulta["base"], desde=consulta["desde"], ate=consulta["ate"],
        campo_data=consulta.get("campo_data", "julgamento"), tamanho=consulta.get("tamanho", 3))
    return {
        "url": stf_api.API_URL, "metodo": "POST", "parametros": payload, "ignore_challenge_kinds": stf.API_IGNORA_DESAFIO,
        "reclassificar": stf.reclassificar_api,
        # só JSON, nenhum redirecionamento e só o que o conector aceitaria (envelope) vira captura: HTML e desafio, não
        "mimes": stf.API_MIMES, "max_redirects": stf.API_MAX_REDIRECTS, "max_bytes": stf.API_MAX_BYTES, "timeout": stf.API_TIMEOUT_S,  # os limites da coleta
        # a mesma trava e o mesmo ritmo de 5 s da coleta; e a mesma conferência da primeira página
        "ritmo": stf.ritmo_api, "ao_responder": stf._registrar_resposta_da_api, "waf_estrito": True,
        "sob_trava": leitura.sob_trava, "validar": leitura.validar,  # a conferência da 1ª página roda DENTRO do pedido (antes de a marca `pendente` sair)
        "etapas": [{"url": stf_api.API_URL, "metodo": "POST", "body": corpo, "headers": dict(stf.API_CABECALHOS)}],
    }


_CONSULTAS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "tjdft": _plano_tjdft, "tjsp": _plano_tjsp, "stj": _plano_stj_integras, "stf": _plano_stf,
}


def _plano_get(
    alvo_id: str, hosts, prefixos, mimes, url: str, *, rotulo: str = "do conector",
    exatas: dict[str, tuple[str, ...]] | None = None, consultas: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, Any]:
    """GET simples; a URL tem de estar na allowlist (conector ou fonte-sonda); recusa antes da rede.

    `prefixos` é o mapa host -> prefixos do transporte (ou None sem escopo de caminho).

    `exatas` (fonte-sonda): host -> caminhos exatos. Com ele, o caminho do pedido tem de ser IGUAL a uma rota do host
    (sem prefixo, sem sufixo, sem segmento extra) e só leva consulta nas rotas de `consultas`; a recusa vem antes do
    transporte, que fica como segunda barreira (`prefixos`), e a sonda não segue redirecionamento.

    `/robots.txt` é exceção declarada ao escopo de caminhos, mas só ele: o percurso inteiro roda com o prefixo
    exato `/robots.txt` em todos os hosts da allowlist, MIME só `text/plain` e NENHUM redirecionamento
    (`max_redirects=0`). Um 302 de `/robots.txt` para outra rota do mesmo host não é seguido: vira
    `unavailable` classificado (permissão indeterminada), sem pedido ao destino.
    """
    try:
        _, alvo = validate_reference(url, hosts)  # host e sintaxe; o caminho vem a seguir
        robots = alvo == "/robots.txt"
        if not robots:
            if alvo.split("?", 1)[0].lower().startswith("/robots.txt"):  # variante (query, caixa, sufixo) não é a exceção
                raise BlockedHost("robots.txt só na forma exata, sem parâmetros")
            host, _ = validate_reference(url, hosts, allowed_path_prefixes=prefixos)
            if exatas is not None:
                caminho, tem_consulta, _ = alvo.partition("?")
                if caminho not in exatas.get(host, ()) or (tem_consulta and caminho not in (consultas or {}).get(host, ())):
                    raise BlockedHost("caminho fora das rotas exatas da fonte-sonda")
    except BlockedHost as exc:
        raise ValueError(f"url fora da allowlist {rotulo} {alvo_id}: {exc}") from exc
    plano = {
        "url": url, "metodo": "GET", "parametros": None,
        "etapas": [{"url": url, "metodo": "GET", "body": None, "headers": {}}],
    }
    if exatas is not None:
        plano["max_redirects"] = 0  # sonda: um pedido; o destino de um 3xx não é pedido
    if robots:
        plano.update(
            path_prefixes={h: ("/robots.txt",) for h in sorted(hosts)}, mimes=frozenset({"text/plain"}),
            max_redirects=0,
        )
    return plano


def _planejar(conector: str, consulta: dict[str, Any] | None, url: str | None) -> dict[str, Any]:
    from freoa_verifica.politica_captura import exigir_nova_captura

    classes = registry()
    if conector not in classes:
        raise ValueError(f"conector sem captura: {conector}")
    if conector == "camara_legin":
        raise ValueError("camara_exige_descoberta_pelo_adaptador; para pares preservados use --importar-offline")
    if (consulta is None) == (url is None):
        raise ValueError("informe exatamente uma de: consulta, url")
    classe = classes[conector]
    if url is not None:
        plano = _plano_get(classe.id, classe.hosts, classe.path_prefixes, classe.mimes, url)
    elif conector in _CONSULTAS:
        plano = _CONSULTAS[conector](consulta)
    else:
        raise ValueError(f"conector {conector} só captura por url")
    exigir_nova_captura(conector)
    plano.setdefault("path_prefixes", classe.path_prefixes)
    plano.setdefault("mimes", classe.mimes)
    plano.setdefault("hosts", classe.hosts)
    plano.update(user_agent=classe.user_agent)
    if conector == "stf" and url is not None:
        if stf.stf_portao.eh_host_da_api(url):  # a API só se captura pela consulta (portão, teto, intervalo); por URL nem sai da máquina
            raise ValueError("stf: o host da API só se captura por consulta")
        plano["hosts"] = stf._HOSTS_SEM_API  # nenhum redirecionamento leva ao host da API
    if conector == "normas_leg":
        from freoa_verifica.connectors.normas_leg import admitir
        admitir(url)
        plano["normas_leg"] = True
    return plano


def _planejar_sonda(
    fonte_sonda: str, consulta: dict[str, Any] | None, url: str | None, *, confirmado_por_titular: bool = False
) -> dict[str, Any]:
    """Plano de uma sonda a fonte sem conector: GET numa URL da allowlist da fonte-sonda, UA identificado.

    Host de nível B (indexado, não lido em página oficial) só com `confirmado_por_titular`; sem ele, recusa
    antes da rede, inclusive para o robots.txt.
    """
    if fonte_sonda in FONTES_BARRADAS:
        raise ValueError(f"fonte-sonda {fonte_sonda} barrada, sem sonda: {FONTES_BARRADAS[fonte_sonda]}")
    fonte = FONTES_SONDA.get(fonte_sonda)
    if fonte is None:
        raise ValueError(f"fonte-sonda desconhecida: {fonte_sonda}")
    if consulta is not None or url is None:
        raise ValueError("fonte-sonda só captura por url")
    prefixos = prefixos_por_host(fonte)
    if fonte_sonda == "normas_leg":
        from freoa_verifica.connectors.normas_leg import admitir
        try:
            admitir(url, scripts=True)
        except Unavailable as exc:
            motivo = "url fora da allowlist da fonte-sonda normas_leg"
            raise ValueError(motivo) from exc
        plano = _plano_get(fonte.id, fonte.hosts, prefixos, fonte.mimes, url)
        plano["normas_leg"] = True
    else:
        plano = _plano_get(
            fonte.id, fonte.hosts, prefixos, fonte.mimes, url, rotulo="da fonte-sonda",
            exatas=dict(fonte.rotas), consultas=dict(fonte.consultas),
        )
    host, _ = validate_reference(url, fonte.hosts)  # host canônico, já validado acima
    nivel = "B" if host in fonte.hosts_b else "A"
    if nivel == "B" and not confirmado_por_titular:
        raise ValueError(
            f"host {host} da fonte-sonda {fonte.id} é nível B (confirmação documental pendente): sonda bloqueada; "
            "só com --confirmado-por-titular"
        )
    plano.setdefault("path_prefixes", prefixos)
    plano.setdefault("mimes", fonte.mimes)
    plano.update(hosts=fonte.hosts, user_agent=MODO_IDENTIFICADO, confirmacao_host=nivel)
    return plano


_dormir = time.sleep  # indireção para os testes (a espera de 10 s do portão `stj` não pode custar 10 s de teste)


def _novo_relogio():
    from freoa_verifica.connectors.camara_estado import Relogio

    class RelogioDaCaptura(Relogio):
        def sleep(self, segundos: float) -> None:
            _dormir(segundos)

    return RelogioDaCaptura()


@sob_guarda  # etapas da mesma captura: identidade efetiva e bloqueio por host (garantia estrutural 1, FIX18)
def _buscar(plano: dict[str, Any], ua_modo: str, ao_pedir: Callable[[], None] | None = None):
    # Só as recusas das fontes barradas: HOSTS_RECUSADOS também contém pendências documentais
    # de outras fontes, cujo tratamento próprio (por exemplo, nível B) permanece intacto.
    barrados = {h: motivo for h, motivo in HOSTS_RECUSADOS.items() if motivo in FONTES_BARRADAS.values()}
    # Valida TODAS as etapas antes do primeiro pedido, inclusive planos de consulta e captura sem sonda.
    for etapa in plano["etapas"]:
        host, _ = validate_reference(etapa["url"], plano["hosts"])
        if host in barrados:
            raise ValueError(f"host barrado {host}, sem captura: {barrados[host]}")
    # A mesma barreira vale para destinos de redirecionamento, validados pelo transporte comum.
    hosts = frozenset(h for h in plano["hosts"] if h not in barrados)
    sessao = Session() if plano.get("sessao") else None
    kw: dict[str, Any] = {
        "hosts": hosts, "path_prefixes": plano["path_prefixes"], "mimes": plano["mimes"],
        "user_agent": plano["user_agent"], "timeout": plano.get("timeout", 60.0),
        "repeticao": 0,  # a captura faz exatamente um pedido por etapa: o transporte não repete 502/503/504
    }
    if plano.get("waf_estrito"):  # STF, API: 200 com prova da AWS é desafio (nenhum outro conector pede isto)
        kw["waf_estrito"] = True
    if "max_redirects" in plano:
        kw["max_redirects"] = plano["max_redirects"]
    if "max_bytes" in plano:
        kw["max_bytes"] = plano["max_bytes"]
    if "ignore_challenge_kinds" in plano:  # texto jurídico pode citar "captcha"; só o desafio de borda vale (STF, API)
        kw["ignore_challenge_kinds"] = plano["ignore_challenge_kinds"]
    if "reclassificar" in plano:  # 202 da API do STF sai com o motivo próprio (stf_api_desafio_waf / _202)
        kw["reclassificar"] = plano["reclassificar"]
    if "ao_responder" in plano:  # STF: o registro da resposta no pedido em curso (prova positiva do portão)
        kw["ao_responder"] = plano["ao_responder"]
    if sessao is not None:
        kw["session"] = sessao
    if plano.get("stj_portao"):  # robots, 10 s por host, trava entre processos e teto diário: ver `StjPortao`
        from freoa_verifica.connectors.guarda import GuardaExecucao
        from freoa_verifica.connectors.stj_portao import StjPortao, canonica
        from freoa_verifica.store.db import data_home

        alvo = canonica(plano["etapas"][0]["url"])

        def pedir(url: str, **opcoes: Any):
            if ao_pedir and url == alvo:  # só o pedido do alvo data o recibo (o do robots lido antes não conta)
                ao_pedir()  # datado DEPOIS das esperas, no instante do pedido
            return connector_fetch(url, **opcoes)

        portao = StjPortao(
            pedir, home=data_home(), hosts=hosts, caminhos=plano["path_prefixes"], mimes=plano["mimes"],
            max_bytes=plano.get("max_bytes"), timeout=plano.get("timeout"), relogio=_novo_relogio())
        with GuardaExecucao().ativar():  # guarda PRÓPRIA da captura (nunca a de quem chamou): nada vem do cache
            return portao.obter(plano["etapas"][0]["url"])
    validar = plano.get("validar")  # resposta que o conector não aceitaria não é captura (STF, API)
    if plano.get("normas_leg") or plano.get("fonte_sonda") == "normas_leg":
        from freoa_verifica.connectors.normas_leg import NormasPortao
        from freoa_verifica.store.db import data_home
        if ao_pedir:
            ao_pedir()
        return NormasPortao(connector_fetch, home=data_home(), instrumento=True).obter(plano["etapas"][0]["url"])
    resp = None
    for i, etapa in enumerate(plano["etapas"]):
        if plano.get("espera_antes_s"):  # depois de toda validação, imediatamente antes do pedido
            _dormir(plano["espera_antes_s"])
        headers = dict(etapa["headers"])
        if ua_modo == "identificado":
            headers["User-Agent"] = UA_IDENTIFICADO
        with plano.get("ritmo", contextlib.nullcontext)():  # STF: espera dos 5 s e trava do processo, como na coleta
            if ao_pedir and i == 0:  # o recibo é datado DEPOIS da espera, no instante do pedido (no STF, depois da espera do ritmo)
                ao_pedir()
            resp = connector_fetch(
                etapa["url"], method=etapa["metodo"], body=etapa["body"], headers=headers or None, **kw
            )
            if plano.get("sob_trava") is not None:
                plano["sob_trava"](resp)  # STF: ler o envelope e gravar o bloqueio SOB a trava do pedido, como na coleta
        if etapa.get("exige_cookie") and not sessao.has_cookie(etapa["exige_cookie"]):
            raise Unavailable("sessao_ausente")
    if validar is not None and resp is not None:
        validar(resp)
    return resp


# --- escrita ----------------------------------------------------------------------------------------

_TMP = re.compile(r"\.[0-9a-f]{12}\.tmp$")


def eh_temporario_do_publicador(nome: str) -> bool:
    """O nome é de um temporário que `_nome_tmp` gera (`<nome>.<12 hex>.tmp`)? A recuperação os limpa; não são evidência."""
    return _TMP.search(nome) is not None


def _nome_tmp(path: Path) -> Path:
    return path.with_name(f"{path.name}.{uuid.uuid4().hex[:12]}.tmp")


def _atomico(path: Path, data: bytes, *, exclusivo: bool = False) -> None:
    """Grava por arquivo temporário. `exclusivo`: nunca substitui arquivo existente (FileExistsError)."""
    tmp = _nome_tmp(path)
    try:
        tmp.write_bytes(data)
        if exclusivo:
            try:
                os.link(tmp, path)  # falha se `path` existe; no Windows (NTFS) também
            except FileExistsError:
                raise
            except OSError:  # sistema de arquivos sem link físico: criação exclusiva direta
                criado = False  # FileExistsError na abertura: o arquivo é de outrem, nada a limpar
                try:
                    with open(path, "xb") as f:
                        criado = True
                        f.write(data)
                except BaseException:  # erro na escrita OU no fechamento (bytes ainda no buffer)
                    if criado:  # o definitivo foi criado POR ESTA chamada: não fica parcial
                        with contextlib.suppress(OSError):
                            path.unlink(missing_ok=True)
                    raise
            tmp.unlink(missing_ok=True)
        else:
            os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _recusar_sobrescrita(destino: Path, chave: str, corpo: Path | None = None) -> None:
    """Evidência gravada não se sobrescreve: recusa se o registro (ou o corpo) já existe no destino."""
    for alvo in (_confinado(destino, f"{chave}.captura.json"), corpo):
        if alvo is not None and (alvo.exists() or alvo.is_symlink()):
            raise ValueError(f"já existe {alvo.name} em {destino}: evidência não se sobrescreve; use outra --chave")


def nomes_ocupados(destino: Path, chave: str, extensao: str | None = None) -> list[str]:
    """Nomes que já ocupam a chave na pasta `destino`: arquivo ou link simbólico `<chave>.<extensão>`, sem distinguir
    maiúsculas (no Windows `R.zip` é `r.zip`; o critério é o mesmo em qualquer sistema), e o que quer que esteja no caminho
    EXATO do corpo (`<chave><extensão>`, quando conhecida) ou do recibo (`<chave>.captura.json`), até um diretório. A chave
    casa exata antes do primeiro ponto: `r_backup.zip` e `r2.txt` não são da chave `r`, e uma subpasta `r.d/` não conta.
    Temporários do próprio publicador não contam (a recuperação os limpa)."""
    if not destino.is_dir():
        return []
    prefixo = f"{chave}.".casefold()
    exatos = {f"{chave}.captura.json".casefold()} | ({f"{chave}{extensao}".casefold()} if extensao else set())
    return [a.name for a in sorted(destino.iterdir())
            if not eh_temporario_do_publicador(a.name)
            and ((a.name.casefold().startswith(prefixo) and (a.is_file() or a.is_symlink())) or a.name.casefold() in exatos)]


def extensao_prevista(conector: str, consulta: dict[str, Any] | None, url: str | None) -> str | None:
    """Extensão que o plano declara para o corpo (None se o plano não declara); `ValueError` se o plano for recusado."""
    return _planejar(conector, consulta, url).get("extensao")


def _recusar_corpo_existente(destino: Path, chave: str, extensao: str | None = None) -> None:
    """Recusa se a pasta de destino já tem algo que ocupa a chave (ver `nomes_ocupados`), antes da espera e do pedido,
    sem depender de o plano declarar a extensão."""
    for nome in nomes_ocupados(destino, chave, extensao)[:1]:
        raise ValueError(f"já existe {nome} em {destino}: evidência não se sobrescreve; use outra --chave")


def _confinado(destino: Path, nome: str) -> Path:
    """Caminho final de `nome` dentro de `destino`, já resolvido; recusa fuga, link simbólico e subpasta."""
    base = destino.resolve()
    final = (base / nome)
    # Separadores de qualquer sistema são recusados: "..\\x" é fuga no Windows mesmo que o POSIX o aceite.
    if "/" in nome or "\\" in nome or final.parent.resolve() != base or final.resolve().parent != base or final.is_symlink():
        raise ValueError(f"caminho fora do destino: {nome}")
    return final


def _extensao(mime: str | None) -> str:
    return _EXTENSOES.get((mime or "").lower(), ".bin")


def capturar(
    conector: str | None,
    consulta: dict[str, Any] | None = None,
    *,
    url: str | None = None,
    destino: Path,
    sonda: bool,
    user_agent: str = "conector",
    chave: str | None = None,
    fonte_sonda: str | None = None,
    confirmado_por_titular: bool = False,
) -> RegistroCaptura:
    """Captura uma consulta (tjdft, tjsp, stj nas duas formas das íntegras, stf por janela de data) ou um GET na allowlist do conector e grava corpo + `<chave>.captura.json`.

    Com `fonte_sonda` (em lugar de `conector`), o alvo é uma fonte do catálogo `freoa_verifica.sondas`, ainda sem
    conector: só com `sonda`, só por `url`, pelo transporte comum e com UA identificado. O registro leva
    `fonte_sonda: <id>` e `conector: null`.

    Host de fonte-sonda em nível B (ver `freoa_verifica.sondas`) só com `confirmado_por_titular=True`, que fica
    registrado no `.captura.json`.

    Nunca sobrescreve evidência: se `<chave>.captura.json` (ou o corpo) já existe no destino, recusa; com `chave`
    explícita a recusa vem antes da rede.

    Hosts das fontes em `FONTES_BARRADAS` são recusados em qualquer captura, inclusive por alias de
    conector, com `sonda=False`, em todas as etapas e como destinos de redirecionamento.

    Tudo é validado antes da rede: conector ou fonte-sonda, modo de UA, `chave`, URL e destino. Com `sonda`, o
    destino não pode ser o repositório nem ficar dentro dele.
    """
    if (conector is None) == (fonte_sonda is None):
        raise ValueError("informe exatamente um de: conector, fonte_sonda")
    if fonte_sonda is not None and not sonda:
        raise ValueError("fonte-sonda exige sonda")
    if confirmado_por_titular and fonte_sonda is None:
        raise ValueError("confirmado_por_titular só vale com fonte-sonda")
    if user_agent not in UA_MODOS:
        raise ValueError(f"user_agent inválido: {user_agent}")
    if chave is not None and not CHAVE.fullmatch(chave):
        raise ValueError(f"chave inválida: {chave!r}")
    destino = Path(destino)
    if sonda:
        recusar_destino_no_repositorio(destino)
    if fonte_sonda is not None:
        plano = _planejar_sonda(fonte_sonda, consulta, url, confirmado_por_titular=confirmado_por_titular)
        ua = UA_IDENTIFICADO if user_agent == "identificado" else ua_header(plano["user_agent"])["User-Agent"]
        rotulo = fonte_sonda
    else:
        plano = _planejar(conector, consulta, url)
        if conector == "stj":  # toda captura do conector (consulta, url, sonda) passa pelo portão: robots, ritmo e teto
            plano["stj_portao"] = True
            plano["max_redirects"] = 0
        classe = registry()[conector]
        # o portão sempre pede com o UA identificado do projeto (o mesmo da leitura do robots): o recibo diz o que foi enviado
        ua = UA_IDENTIFICADO if user_agent == "identificado" or conector == "stj" else ua_header(classe.user_agent)["User-Agent"]
        rotulo = conector
    if chave is not None:  # antes da espera e da rede: não gasta pedido à fonte para depois recusar a gravação
        _recusar_sobrescrita(destino, chave, _confinado(destino, f"{chave}{plano['extensao']}") if plano.get("extensao") else None)
        _recusar_corpo_existente(destino, chave, plano.get("extensao"))  # qualquer `<chave>.<extensão>`, como o corpo órfão de uma queda anterior
    agora = datetime.now(timezone.utc)
    reg = RegistroCaptura(
        conector=conector, versao=__version__, url=plano["url"], metodo=plano["metodo"],
        parametros=plano["parametros"], user_agent=ua, capturado_em=agora.isoformat(), sonda=sonda,
        fonte_sonda=fonte_sonda, confirmacao_host=plano.get("confirmacao_host"),
        confirmado_por_titular=confirmado_por_titular,
    )
    def _datar() -> None:
        reg.capturado_em = datetime.now(timezone.utc).isoformat()

    try:
        resp = _buscar(plano, user_agent, _datar)
    except Unavailable as exc:
        reg.unavailable, reg.motivo, reg.categoria, reg.evidencia = True, exc.reason, exc.categoria, exc.evidencia
    else:
        reg.url_final, reg.status, reg.content_type = resp.final_url, resp.status, resp.mime
        reg.cabecalhos = dict(resp.headers)
        reg.sha256, reg.bytes, reg.corpo = resp.sha256, len(resp.body), resp.body
        if resp.status != 200:
            exc = map_transport_error(HTTPStatusError(resp.status), resp.final_url)
            reg.unavailable, reg.motivo, reg.categoria, reg.evidencia = True, exc.reason, exc.categoria, exc.evidencia
    chave = chave or f"{rotulo}_{(reg.sha256 or agora.strftime('%Y%m%d%H%M%S%f'))[:12]}"
    registro = _confinado(destino, f"{chave}.captura.json")
    corpo = None
    if not reg.unavailable and reg.corpo is not None:
        reg.arquivo = f"{chave}{plano.get('extensao') or _extensao(reg.content_type)}"
        corpo = _confinado(destino, reg.arquivo)
    _recusar_sobrescrita(destino, chave, corpo)  # chave derivada do hash só se conhece agora
    destino.mkdir(parents=True, exist_ok=True)
    if corpo is not None:
        _atomico(corpo, reg.corpo, exclusivo=True)
    try:
        _atomico(registro, json.dumps(reg.meta(), ensure_ascii=False, indent=1).encode("utf-8"), exclusivo=True)
    except BaseException:
        if corpo is not None:  # o corpo é desta chamada (a gravação exclusiva o criou): sem recibo ele ficaria órfão
            with contextlib.suppress(OSError):
                corpo.unlink(missing_ok=True)
        raise
    return reg


# --- fixture: transação recuperável -----------------------------------------------------------------


def _etapa(nome: str) -> None:
    """Ponto de interrupção dos testes de queda entre as etapas da publicação."""


@contextlib.contextmanager
def _bloqueio(fixtures: Path, espera: float = 10.0, velho: float = 120.0):
    """Exclusão mútua do manifesto: arquivo criado com O_EXCL, espera limitada, trava velha de queda é retomada."""
    trava = fixtures / "FIXTURES.json.lock"
    limite = time.monotonic() + espera
    while True:
        try:
            fd = os.open(trava, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError) as exc:
            # Windows pode devolver ACCESS_DENIED enquanto o lock anterior está em
            # delete-pending. Isso ainda é contenção, com o mesmo prazo limitado.
            if isinstance(exc, PermissionError) and os.name != "nt":
                raise
            if isinstance(exc, FileExistsError):
                with contextlib.suppress(OSError):
                    if time.time() - trava.stat().st_mtime > velho:
                        trava.unlink()
                        continue
            if time.monotonic() >= limite:
                if isinstance(exc, PermissionError):
                    raise
                raise TimeoutError(f"manifesto em uso: {trava}") from None
            time.sleep(0.02)
    try:
        os.write(fd, f"{os.getpid()} {time.time()}".encode())
    finally:
        os.close(fd)
    try:
        yield
    finally:
        trava.unlink(missing_ok=True)


def _ler_manifesto(manifesto: Path) -> tuple[dict[str, Any], str]:
    bruto = manifesto.read_bytes()
    return json.loads(bruto.decode("utf-8")), ("\r\n" if b"\r\n" in bruto else "\n")  # preserva o fim de linha


def _ler_diario(diario: Path) -> dict[str, Any]:
    """Lê o diário pendente; malformado (JSON inválido, sem `chave` ou `pares`, tipos errados) é `ValueError` claro."""
    try:
        d = json.loads(diario.read_text(encoding="utf-8"))
        ok = (isinstance(d, dict) and isinstance(d.get("chave"), str) and isinstance(d.get("pares"), list)
              and len(d["pares"]) == 2  # o publicador grava sempre dois pares: corpo e recibo
              and all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in d["pares"]))
        if ok:  # primeiro o par do corpo, depois o do recibo `<chave>.captura.json`, como o publicador os grava
            recibo = f"{d['chave']}.captura.json"
            corpo_final, recibo_final = (p[1].rpartition("/")[2] for p in d["pares"])
            ok = recibo_final == recibo and corpo_final != recibo and not corpo_final.endswith(".captura.json")
    except (ValueError, OSError):
        ok = False
    if not ok:
        raise ValueError(f"diário pendente malformado: {diario.name} (nenhum pedido foi feito; confira ou remova o arquivo)")
    return d


def conferir_pendentes(fixtures: Path) -> None:
    """Só LÊ: recusa (`ValueError`) se o diário pendente é malformado ou aponta pasta que virou atalho ou saiu de `fixtures`.
    O roteiro chama antes da espera e do pedido, para não gastar um pedido ao tribunal numa publicação que seria recusada depois."""
    fixtures = Path(fixtures)
    diario = fixtures / "FIXTURES.json.pendente"
    if diario.is_file():
        for tmp, final in _ler_diario(diario)["pares"]:
            for rel in (tmp, final):
                _exigir_pasta_confinada(fixtures, rel.rpartition("/")[0] or ".")


def _recuperar(fixtures: Path) -> None:
    """Conclui ou desfaz a publicação interrompida e remove temporários órfãos. Exige o bloqueio."""
    diario = fixtures / "FIXTURES.json.pendente"
    if diario.is_file():
        d = _ler_diario(diario)
        publicada = d["chave"] in _ler_manifesto(fixtures / "FIXTURES.json")[0]
        conferir_pendentes(fixtures)  # ANTES de qualquer renomeio: nenhuma pasta do diário pode ter virado atalho
        for tmp, final in d["pares"]:
            tmp, final = fixtures / tmp, fixtures / final
            if publicada and tmp.is_file():
                os.replace(tmp, final)  # manifesto já publicado: conclui
            else:
                tmp.unlink(missing_ok=True)
        diario.unlink()
    for p in fixtures.rglob("*.tmp"):
        if _TMP.search(p.name):
            p.unlink(missing_ok=True)


def recuperar_pendentes(fixtures: Path) -> None:
    """Na abertura seguinte a uma queda: retoma ou desfaz a publicação pendente e remove temporários órfãos."""
    fixtures = Path(fixtures)
    with _bloqueio(fixtures):
        _recuperar(fixtures)


_PASTA = re.compile(r"[a-z0-9_]+(?:/[a-z0-9_-]+)?")


def validar_pasta(pasta: str, fixtures: Path | None = None) -> None:
    """Recusa `pasta` fora do formato aceito por `registrar_fixture` (chamável antes de qualquer pedido de rede).

    Com `fixtures`, confere também o caminho FINAL: resolvido (seguindo atalhos), tem de ser exatamente
    `<fixtures resolvido>/<pasta>`. Um link simbólico em qualquer nível, mesmo que aponte para dentro da árvore,
    recusa: o manifesto registraria um caminho diferente do da gravação (decisão 0049, confinamento). Cada componente já
    existente tem de ser diretório (arquivo comum no caminho tornaria a publicação impossível depois do pedido)."""
    if not _PASTA.fullmatch(pasta):
        raise ValueError(f"pasta inválida: {pasta!r}")
    if fixtures is not None:
        _exigir_pasta_confinada(Path(fixtures), pasta)
        atual = Path(fixtures)
        for componente in pasta.split("/"):  # cada componente JÁ EXISTENTE tem de ser diretório (a publicação o criaria)
            atual = atual / componente
            if (atual.exists() or atual.is_symlink()) and (atual.is_symlink() or not atual.is_dir()):
                raise ValueError(f"componente da pasta existe e não é diretório: {pasta!r} ({componente!r})")


def _exigir_pasta_confinada(fixtures: Path, rel: str) -> None:
    esperado = fixtures.resolve().joinpath(*(p for p in rel.split("/") if p != "."))
    if (fixtures / rel).resolve() != esperado:
        raise ValueError(f"pasta fora de tests/fixtures ou com atalho no caminho: {rel!r}")


def registrar_fixture(reg: RegistroCaptura, chave: str, fixtures: Path, *, pasta: str | None = None) -> None:
    """Publica corpo e registro completo em `fixtures/<conector>/` e inventaria ambos em FIXTURES.json.

    `pasta` (opcional) substitui `<conector>` por um caminho relativo de até dois níveis (`stj_integras/2022-s2`),
    sem `..`, barra inicial ou maiúscula; o inventário leva esse caminho em `file`.

    Corpo e registro entram com nomes temporários únicos; um diário lista os renomeios, o manifesto é trocado
    atomicamente (ponto de confirmação) e só então os arquivos recebem o nome final. Uma queda em qualquer ponto
    é resolvida por `recuperar_pendentes`.
    """
    if reg.unavailable or reg.arquivo is None or reg.corpo is None:
        raise ValueError("captura indisponível não vira fixture")
    if not CHAVE.fullmatch(chave):
        raise ValueError(f"chave inválida: {chave}")
    fixtures = Path(fixtures)
    manifesto = fixtures / "FIXTURES.json"
    if pasta is not None:
        validar_pasta(pasta)
    rel = pasta or reg.conector
    _exigir_pasta_confinada(fixtures, rel)  # antes de gravar qualquer arquivo
    pasta = fixtures / rel
    with _bloqueio(fixtures):
        _recuperar(fixtures)
        _exigir_pasta_confinada(fixtures, rel)  # de novo sob o bloqueio: nada muda entre a conferência e a gravação
        dados, nl = _ler_manifesto(manifesto)
        chave_reg = f"{chave}__captura"
        if chave in dados or chave_reg in dados:
            raise ValueError(f"chave já existe no manifesto: {chave}")
        pasta.mkdir(parents=True, exist_ok=True)
        nome_corpo = f"{chave}{Path(reg.arquivo).suffix}"
        corpo, registro = pasta / nome_corpo, pasta / f"{chave}.captura.json"
        if corpo.exists() or registro.exists():
            raise ValueError(f"arquivo já existe sem registro: {chave}")
        registro_bytes = json.dumps(reg.meta(), ensure_ascii=False, indent=1).encode("utf-8")
        entrada_corpo = {
            "bytes": reg.bytes, "capturado_em": reg.capturado_em, "categoria": "captura_real",
            "content_type": reg.content_type, "file": f"{rel}/{nome_corpo}",
            "origem_metadados": ORIGEM_METADADOS, "sha256": reg.sha256, "status": reg.status,
            "url": reg.url, "url_final": reg.url_final,
        }
        if reg.importacao_offline is not None:
            entrada_corpo.update(metodo=reg.metodo, user_agent=reg.user_agent,
                                 importacao_offline=reg.importacao_offline)
        entrada_registro = {
            "bytes": len(registro_bytes), "categoria": "metadados_captura", "descreve": chave,
            "file": f"{rel}/{registro.name}", "sha256": hashlib.sha256(registro_bytes).hexdigest(),
        }
        pares = [(_nome_tmp(corpo), corpo), (_nome_tmp(registro), registro)]
        diario = fixtures / "FIXTURES.json.pendente"
        try:
            pares[0][0].write_bytes(reg.corpo)
            pares[1][0].write_bytes(registro_bytes)
            _etapa("temporarios")
            _atomico(diario, json.dumps({
                "chave": chave, "pares": [[t.relative_to(fixtures).as_posix(), f.relative_to(fixtures).as_posix()]
                                          for t, f in pares],
            }).encode("utf-8"))
            _etapa("diario")
            dados[chave], dados[chave_reg] = entrada_corpo, entrada_registro
            texto = json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True).replace("\n", nl) + nl
            _atomico(manifesto, texto.encode("utf-8"))
            _etapa("manifesto")
            os.replace(*pares[0])
            _etapa("corpo_publicado")
            os.replace(*pares[1])
            diario.unlink()
        except Exception:
            _recuperar(fixtures)
            raise


_NORMAS_LEG_SONDA_ROTAS = {  # caminho exato -> MIME; mesmos que o catálogo `normas_leg` admite à sonda
    "/robots.txt": "text/plain",
    "/main.9e54abd8eff4fac4.js": "text/javascript",
    "/987.9451176cf8cb4e12.js": "text/javascript",
}


def _importar_sonda_normas_leg(recibo: Path, corpo: Path, chave: str, fixtures: Path) -> RegistroCaptura:
    """Promove ao manifesto, sem rede, uma sonda `normas_leg` (robots ou script do cliente oficial).

    Só recibos de sonda com status 200, GET, UA identificado, rota exata e MIME do catálogo; hash e tamanho
    conferem com o corpo. O recibo original viaja integral em `importacao_offline`. Idempotente.
    """
    from datetime import datetime

    def ler_json_local(path):
        with Path(path).open("r", encoding="utf-8", newline="") as arquivo:
            texto = arquivo.read()
        return texto.encode("utf-8"), json.loads(texto)

    raw, meta = ler_json_local(recibo)
    body_path = _confinado(Path(recibo).parent, meta.get("arquivo", ""))
    if Path(corpo).resolve() != body_path.resolve():
        raise ValueError("corpo_fora_do_recibo")
    body = body_path.read_bytes()
    achado = re.fullmatch(r"https://normas\.leg\.br(/[A-Za-z0-9._-]+)", str(meta.get("url")))
    mime = _NORMAS_LEG_SONDA_ROTAS.get(achado.group(1)) if achado else None
    if (meta.get("fonte_sonda") != "normas_leg" or meta.get("conector") is not None
            or meta.get("sonda") is not True or meta.get("unavailable") is not False
            or meta.get("status") != 200 or meta.get("metodo") != "GET"
            or meta.get("categoria") is not None or meta.get("motivo") is not None
            or meta.get("confirmado_por_titular") is not False
            or meta.get("url_final") != meta.get("url")
            or mime is None or meta.get("content_type") != mime
            or meta.get("cabecalhos", {}).get("content-type", "").split(";", 1)[0] != mime
            or not re.fullmatch(r"freoa-verifica/[\w.+-]+ \(\+https://github.com/rickfreoa/freoa-verifica\)",
                                str(meta.get("user_agent", "")))
            or type(meta.get("bytes")) is not int or meta["bytes"] != len(body)
            or meta.get("sha256") != hashlib.sha256(body).hexdigest()):
        raise ValueError("recibo_corpo_divergente")
    if len(body) > 30 * 1024**2:
        raise ValueError("corpo_excedido")
    if datetime.fromisoformat(meta["capturado_em"]).tzinfo is None:
        raise ValueError("instante_sem_fuso")
    from dataclasses import fields
    if set(meta) - ({f.name for f in fields(RegistroCaptura)} - {"corpo", "importacao_offline"}):
        raise ValueError("campos_recibo_desconhecidos")
    reg = RegistroCaptura(**meta, corpo=body, importacao_offline={
        "recibo_original": json.loads(raw), "recibo_sha256": hashlib.sha256(raw).hexdigest(), "origem": None,
    })
    reg.conector = "normas_leg"
    dados, _ = _ler_manifesto(Path(fixtures) / "FIXTURES.json")
    if chave in dados:
        entry = dados[chave]
        record_entry = dados.get(f"{chave}__captura", {})
        saved = _confinado(Path(fixtures) / "normas_leg", f"{chave}.captura.json")
        saved_raw, saved_meta = ler_json_local(saved) if saved.is_file() else (b"", None)
        if (entry.get("categoria") != "captura_real" or entry.get("sha256") != reg.sha256
                or entry.get("file") != f"normas_leg/{chave}{Path(reg.arquivo).suffix}"
                or entry.get("bytes") != len(body)
                or entry.get("importacao_offline") != reg.importacao_offline
                or record_entry.get("categoria") != "metadados_captura" or record_entry.get("descreve") != chave
                or record_entry.get("file") != f"normas_leg/{chave}.captura.json"
                or record_entry.get("sha256") != hashlib.sha256(saved_raw).hexdigest()
                or record_entry.get("bytes") != len(saved_raw)
                or not saved.is_file() or saved_meta != reg.meta()
                or (Path(fixtures) / entry["file"]).read_bytes() != body):
            raise ValueError("fixture_existente_divergente")
        return reg
    registrar_fixture(reg, chave, fixtures)
    return reg


def _importar_navegador_0148(recibo: Path, corpo: Path, chave: str, fixtures: Path) -> RegistroCaptura:
    """Exceção fechada da 0148: importação não habilita captura do legado."""
    from freoa_verifica.assistida import automatizada
    from freoa_verifica.connectors.planalto import KNOWN_URLS

    # Recibo local UTF-8, sem tradução de quebras: preserva exatamente o hash.
    with recibo.open("r", encoding="utf-8", newline="") as arquivo:
        texto_recibo = arquivo.read()
    raw = texto_recibo.encode("utf-8")
    meta = json.loads(texto_recibo)
    campos = {"formato", "url", "versao", "commit", "iniciado_em", "unavailable", "capturado_em",
              "url_final", "status", "content_type", "cabecalhos", "sha256", "bytes", "arquivo",
              "navegador_automatizado"}
    if set(meta) != campos:
        raise ValueError("campos_recibo_divergentes")
    if meta["url"] != KNOWN_URLS["CF:1988"][0]:
        raise ValueError("url_fora_da_lista_0148")
    nome = meta["arquivo"]
    if not isinstance(nome, str) or Path(nome).name != nome:
        raise ValueError("corpo_fora_do_recibo")
    body_path = _confinado(recibo.parent, nome)
    if corpo.resolve() != body_path.resolve():
        raise ValueError("corpo_fora_do_recibo")
    if body_path.stat().st_size > 5 * 1024**2:
        raise ValueError("corpo_excedido")
    body = body_path.read_bytes()
    if (meta["url_final"] != meta["url"] or type(meta["status"]) is not int or meta["status"] != 200
            or meta["content_type"] != "text/html" or meta["unavailable"] is not False
            or type(meta["bytes"]) is not int or meta["bytes"] != len(body)
            or meta["sha256"] != hashlib.sha256(body).hexdigest()):
        raise ValueError("recibo_corpo_divergente")
    nav = meta["navegador_automatizado"]
    automatizada.conferir_recibo(nav, meta["url"])
    robots = nav.get("robots")
    if (nav.get("sha256") != meta["sha256"] or nav.get("status") != 200
            or not isinstance(robots, dict) or robots.get("url") != "https://www.planalto.gov.br/robots.txt"
            or type(robots.get("status")) is not int or robots["status"] not in {200, 404}):
        raise ValueError("recibo_navegador_divergente")
    automatizada.conferir_recibo(robots, robots["url"])
    for cab in (meta["cabecalhos"], nav.get("cabecalhos"), robots.get("cabecalhos")):
        if not isinstance(cab, dict) or any(str(k).lower() in {"set-cookie", "set-cookie2"} for k in cab):
            raise ValueError("cabecalho_proibido")
    if datetime.fromisoformat(meta["capturado_em"]).tzinfo is None:
        raise ValueError("instante_sem_fuso")
    reg = RegistroCaptura(
        conector="planalto", versao=meta["versao"], url=meta["url"], metodo="GET", parametros=None,
        user_agent=nav["user_agent"], capturado_em=meta["capturado_em"], url_final=meta["url_final"],
        status=200, content_type="text/html", cabecalhos=meta["cabecalhos"], sha256=meta["sha256"],
        bytes=len(body), arquivo=nome, corpo=body, importacao_offline={
            "recibo_original": meta, "recibo_sha256": hashlib.sha256(raw).hexdigest(), "origem": None})
    dados, _ = _ler_manifesto(fixtures / "FIXTURES.json")
    if chave in dados or f"{chave}__captura" in dados:
        entry = dados.get(chave, {})
        record = dados.get(f"{chave}__captura", {})
        saved = fixtures / "planalto" / f"{chave}.captura.json"
        saved_body = fixtures / "planalto" / f"{chave}{Path(nome).suffix}"
        saved_text = ""
        if saved.is_file():
            with saved.open("r", encoding="utf-8", newline="") as arquivo:
                saved_text = arquivo.read()
        saved_raw = saved_text.encode("utf-8")
        if (entry.get("categoria") != "captura_real" or entry.get("sha256") != reg.sha256
                or entry.get("bytes") != len(body) or entry.get("importacao_offline") != reg.importacao_offline
                or entry.get("file") != saved_body.relative_to(fixtures).as_posix()
                or record.get("categoria") != "metadados_captura" or record.get("descreve") != chave
                or record.get("file") != saved.relative_to(fixtures).as_posix()
                or record.get("sha256") != hashlib.sha256(saved_raw).hexdigest()
                or record.get("bytes") != len(saved_raw) or not saved_raw
                or json.loads(saved_text) != reg.meta() or not saved_body.is_file()
                or saved_body.read_bytes() != body):
            raise ValueError("fixture_existente_divergente")
        return reg
    registrar_fixture(reg, chave, fixtures)
    return reg


def importar_fixture_offline(recibo: Path, corpo: Path, chave: str, fixtures: Path,
                             origem_recibo: Path | None = None) -> RegistroCaptura:
    """Promove par do instrumento sem rede; recibo original comprometido e preservado.

    Repetição idêntica é leitura idempotente. Nunca substitui bytes/manifesto divergentes.
    A promoção não é nova captura e não muda UA ou instante.
    """
    from dataclasses import fields
    from datetime import datetime
    from lxml import html
    from freoa_verifica.connectors.camara_policy import validar_url, url_publicada
    from freoa_verifica.texto_resposta import texto_da_resposta

    if not isinstance(chave, str) or not CHAVE.fullmatch(chave):
        raise ValueError("chave_invalida")
    try:
        previa = json.loads(Path(recibo).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previa = None
    if isinstance(previa, dict) and previa.get("formato") == "navegador_0098_avulsa":
        if origem_recibo is not None:
            raise ValueError("vinculo_invalido")
        return _importar_navegador_0148(Path(recibo), Path(corpo), chave, Path(fixtures))
    if isinstance(previa, dict) and previa.get("fonte_sonda") == "normas_leg":
        if origem_recibo is not None:
            raise ValueError("vinculo_invalido")
        return _importar_sonda_normas_leg(Path(recibo), Path(corpo), chave, Path(fixtures))

    def ler_json_local(path):
        # UTF-8 estrito e sem tradução de CRLF: round-trip preserva o hash do recibo.
        with Path(path).open("r", encoding="utf-8", newline="") as arquivo:
            texto = arquivo.read()
        return texto.encode("utf-8"), json.loads(texto)

    def ler(path):
        raw, meta = ler_json_local(path)
        if not isinstance(meta, dict):
            raise ValueError("recibo_invalido")
        if "fetched_at" in meta:  # recibo de `fv camara inventariar` (0080/0081)
            campos = {"url", "sha256", "fetched_at", "status", "mime", "politica_robots_sha256", "origem"}
            if (set(meta) != campos or meta["status"] != 200
                    or not re.fullmatch(r"[0-9a-f]{64}", str(meta["politica_robots_sha256"]))
                    or Path(path).name != hashlib.sha256(meta["url"].encode()).hexdigest()[:16] + ".recibo.json"):
                raise ValueError("recibo_inventario_invalido")
            body_path = Path(path).with_name(Path(path).name.replace(".recibo.json", ".corpo"))
            body = body_path.read_bytes()
            if meta["sha256"] != hashlib.sha256(body).hexdigest() or len(body) > 30 * 1024**2:
                raise ValueError("recibo_corpo_divergente")
            stamp = datetime.fromisoformat(meta["fetched_at"])
            if stamp.tzinfo is None:
                raise ValueError("instante_sem_fuso")
            route = validar_url(meta["url"])
            if meta["mime"] != route["mime"]:
                raise ValueError("mime_divergente")
            # O recibo antigo não gravava UA, versão ou charset HTTP. Não os
            # fabricamos: o original e seu hash viajam integralmente abaixo.
            normalizado = RegistroCaptura(
                conector="camara_legin", versao="nao_registrada", url=meta["url"], metodo="GET",
                parametros=None, user_agent="", capturado_em=meta["fetched_at"], url_final=meta["url"],
                status=200, content_type=meta["mime"], sha256=meta["sha256"], bytes=len(body),
                arquivo=body_path.name, evidencia={"formato_recibo": "inventario_0081",
                                                  "campos_nao_registrados": ["user_agent", "versao", "content_type_http"]})
            return raw, normalizado.meta(), body_path, body, route
        body_path = _confinado(Path(path).parent, meta.get("arquivo", ""))
        body = body_path.read_bytes()
        if (meta.get("fonte_sonda") != "camara_legislacao" or meta.get("conector") is not None
                or meta.get("sonda") is not True or meta.get("unavailable") is not False
                or meta.get("status") != 200 or meta.get("metodo") != "GET"
                or meta.get("categoria") is not None or meta.get("motivo") is not None
                or meta.get("url_final") != meta.get("url")
                or not re.fullmatch(r"freoa-verifica/[\w.+-]+ \(\+https://github.com/rickfreoa/freoa-verifica\)",
                                    meta.get("user_agent", ""))
                or type(meta.get("bytes")) is not int or meta["bytes"] != len(body)
                or meta.get("sha256") != hashlib.sha256(body).hexdigest()):
            raise ValueError("recibo_corpo_divergente")
        if len(body) > 30 * 1024**2:
            raise ValueError("corpo_excedido")
        stamp = datetime.fromisoformat(meta["capturado_em"])
        if stamp.tzinfo is None:
            raise ValueError("instante_sem_fuso")
        route = validar_url(meta["url"])
        if (meta.get("content_type") != route["mime"] or
                meta.get("cabecalhos", {}).get("content-type", "").split(";", 1)[0] != route["mime"]):
            raise ValueError("mime_divergente")
        return raw, meta, body_path, body, route

    raw, meta, body_path, body, route = ler(recibo)
    if Path(corpo).resolve() != body_path.resolve():
        raise ValueError("corpo_fora_do_recibo")
    origem = None
    if route["recurso"] not in {"robots", "portal", "busca"}:
        if origem_recibo is None:
            raise ValueError("vinculo_ausente")
        origin_raw, origin, _, origin_body, origin_route = ler(origem_recibo)
        if origin_route["recurso"] not in {"busca", "norma", "atualizado", "original"}:
            raise ValueError("origem_invalida")
        tree = html.fromstring(texto_da_resposta(origin_body, origin.get("cabecalhos", {}).get("content-type") or origin["content_type"]))
        links = [a for a in tree.xpath('//a[@href]')
                 if url_publicada(origin["url"], a.get("href")) == meta["url"] and "".join(a.itertext()).strip()]
        if not links:
            raise ValueError("link_nao_publicado")
        if route["recurso"] in {"atualizado", "original", "anexo"}:
            if origin_route["recurso"] != "norma" or any(route[k] != origin_route[k] for k in ("id", "familia", "numero", "ano")):
                raise ValueError("versao_de_outra_norma")
            expected = {"atualizado": "Texto Atualizado", "original": "Publicação Original", "anexo": "Anexo"}
            if not any(expected[route["recurso"]] in " ".join("".join(a.itertext()).split()) for a in links):
                raise ValueError("rotulo_incompativel")
        origem = {"url": origin["url"], "sha256": origin["sha256"], "href": links[0].get("href"),
                  "recibo_sha256": hashlib.sha256(origin_raw).hexdigest()}
        original = json.loads(raw)
        if "fetched_at" in original:
            declarado = original["origem"]
            if not isinstance(declarado, dict) or set(declarado) != {"url", "sha256", "href", "rotulo"}:
                raise ValueError("vinculo_recibo_invalido")
            if route["recurso"] == "norma" and declarado["url"] == meta["url"]:
                # D3: recibos antigos conservaram a autorreferência em vez da
                # descoberta. Preservar a anomalia; provar de novo a raiz pela
                # busca fornecida E a autorreferência pelos bytes da norma.
                propios = html.fromstring(texto_da_resposta(body, meta.get("cabecalhos", {}).get("content-type") or meta["content_type"])).xpath('//a[@href]')
                if (origin_route["recurso"] != "busca" or declarado["sha256"] != meta["sha256"]
                        or not any(a.get("href") == declarado["href"]
                                   and url_publicada(meta["url"], a.get("href")) == meta["url"]
                                   and " ".join("".join(a.itertext()).split()) == declarado["rotulo"] for a in propios)):
                    raise ValueError("vinculo_recibo_invalido")
                origem["raiz_reconferida_por_autorreferencia_d3"] = True
            elif (declarado["url"] != origin["url"] or declarado["sha256"] != origin["sha256"]
                  or not any(a.get("href") == declarado["href"]
                             and " ".join("".join(a.itertext()).split()) == declarado["rotulo"] for a in links)):
                raise ValueError("vinculo_recibo_invalido")
    elif "fetched_at" in json.loads(raw) and json.loads(raw)["origem"] is not None:
        raise ValueError("vinculo_recibo_invalido")
    allowed = {f.name for f in fields(RegistroCaptura)} - {"corpo", "importacao_offline"}
    if set(meta) - allowed:
        raise ValueError("campos_recibo_desconhecidos")
    reg = RegistroCaptura(**meta, corpo=body, importacao_offline={
        "recibo_original": json.loads(raw), "recibo_sha256": hashlib.sha256(raw).hexdigest(), "origem": origem,
    })
    reg.conector = "camara_legin"
    dados, _ = _ler_manifesto(Path(fixtures) / "FIXTURES.json")
    if chave in dados:
        entry = dados[chave]
        record_entry = dados.get(f"{chave}__captura", {})
        saved = _confinado(Path(fixtures) / "camara_legin", f"{chave}.captura.json")
        saved_raw, saved_meta = ler_json_local(saved) if saved.is_file() else (b"", None)
        if (entry.get("categoria") != "captura_real" or entry.get("sha256") != reg.sha256
                or entry.get("file") != f"camara_legin/{chave}{Path(reg.arquivo).suffix}"
                or entry.get("bytes") != len(body)
                or entry.get("importacao_offline") != reg.importacao_offline
                or record_entry.get("categoria") != "metadados_captura" or record_entry.get("descreve") != chave
                or record_entry.get("file") != f"camara_legin/{chave}.captura.json"
                or record_entry.get("sha256") != hashlib.sha256(saved_raw).hexdigest()
                or record_entry.get("bytes") != len(saved_raw)
                or not saved.is_file() or saved_meta != reg.meta()
                or (Path(fixtures) / entry["file"]).read_bytes() != body):
            raise ValueError("fixture_existente_divergente")
        return reg
    registrar_fixture(reg, chave, fixtures)
    return reg
