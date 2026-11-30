"""0098: navegador identificado. Reutiliza ambiente e porta da 0089.

Os métodos ativos pertencem só a esta classe; o observador assistido permanece
passivo. robots.txt é a única URL administrativa fora dos prefixos de documentos.
"""

from __future__ import annotations

import json
import hashlib
import re
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit, unquote

from freoa_verifica import transport as t
from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida.cdp import AdaptadorCDP, CanalPipe
from freoa_verifica.assistida.perfis import PerfilSessaoAssistida, PERFIS
from freoa_verifica.identidade_http import MODO_NAVEGADOR, user_agent_do_modo
from freoa_verifica.store.db import data_home

PREFIXOS = (
    "https://www.planalto.gov.br/ccivil_03/",
    "https://portaldalegislacao-classico.presidencia.gov.br/ccivil_03/",
    "https://portaldalegislacao.presidencia.gov.br/ccivil_03/",
)
ACCEPT_LANGUAGE = "pt-BR,pt;q=0.9"


def _falha_rede(texto):
    return {
        "net::ERR_CONNECTION_RESET": "RESET_NAVEGADOR",
        "net::ERR_NAME_NOT_RESOLVED": "DNS_NAVEGADOR_INDISPONIVEL",
        "net::ERR_CERT_AUTHORITY_INVALID": "TLS_NAVEGADOR_RECUSADO",
        "net::ERR_TIMED_OUT": "PRAZO_REDE_NAVEGADOR",
    }.get(texto, "FALHA_REDE_NAVEGADOR")


def validar_url(url, *, robots=False):
    try:
        hosts = frozenset(urlsplit(p).hostname for p in PREFIXOS)
        t.validate_reference(url, hosts)
        p = urlsplit(url)
        if p.query or p.fragment or "//" in p.path:
            raise ValueError
        if robots and url == f"https://{p.hostname}/robots.txt":
            return url
        if not any(url.startswith(prefixo) for prefixo in PREFIXOS):
            raise ValueError
        return url
    except (ValueError, TypeError, AttributeError, t.TransportError):
        raise a.RecusaSessao("URL_NAVEGADOR_RECUSADA") from None


def perfil_para(url):
    validar_url(url, robots=True)
    host = urlsplit(url).hostname
    return PerfilSessaoAssistida(
        "planalto", t.PerfilPortaAssistida(
            frozenset({host}),
            (t.RecursoAssistido("Document", "^" + re.escape(urlsplit(url).path) + "$", "^$",
                               frozenset({"text/html", "application/xhtml+xml", "text/plain"})),),
            PERFIS["planalto"].porta.cookies_admitidos,
            "0098: documento público, com robots conferido na sessão.",
        ), "documento", None,
    )


class SessaoNavegador(t.SessaoPortaAssistida):
    def status_admitido(self, url, status):
        # Só a ausência do arquivo administrativo admite 404; documento exige 200.
        return status == 200 or (status == 404 and urlsplit(url).path == "/robots.txt")


class TaxaNavegador:
    def __init__(self, *, relogio=time.monotonic, dormir=time.sleep):
        self.relogio, self.dormir = relogio, dormir
        self.lock = threading.Lock()
        self.ultimas = {}

    def aguardar(self, url):
        host = urlsplit(url).hostname
        with self.lock:
            falta = self.ultimas.get(host, -float("inf")) + 2 - self.relogio()
            if falta > 0:
                self.dormir(falta)
            self.ultimas[host] = self.relogio()


TAXA = TaxaNavegador()


def robots_permite(texto, url):
    """Grupos por product token, maior especificidade e curingas RFC 9309.

    Diretiva desconhecida não concede acesso; entrada malformada é recusada.
    As origens aprovadas usam caminhos ASCII; não se admite query neste modo.
    """
    grupos, agentes, regras = [], [], []
    for linha in texto.lstrip("\ufeff").splitlines():
        linha = linha.split("#", 1)[0].strip()
        if not linha:
            continue
        if ":" not in linha:
            raise a.RecusaSessao("ROBOTS_NAVEGADOR_INVALIDO")
        chave, valor = (x.strip() for x in linha.split(":", 1))
        chave = chave.lower()
        if chave == "user-agent":
            if regras:
                grupos.append((agentes, regras))
                agentes, regras = [], []
            agentes.append(valor.lower())
        elif chave in {"allow", "disallow"}:
            if not agentes or (valor and not valor.startswith("/")):
                raise a.RecusaSessao("ROBOTS_NAVEGADOR_INVALIDO")
            regras.append((chave == "allow", valor))
    grupos.append((agentes, regras))
    especificos = [r for ag, r in grupos if "freoa-verifica" in ag]
    selecionados = especificos or [r for ag, r in grupos if "*" in ag]
    caminho = unquote(urlsplit(url).path)
    casamentos = []
    for regras in selecionados:
        for permite, padrao in regras:
            if not padrao:
                continue
            fim = padrao.endswith("$")
            literal = padrao[:-1] if fim else padrao
            regex = "^" + ".*".join(re.escape(unquote(x)) for x in literal.split("*")) + ("$" if fim else "")
            if re.search(regex, caminho):
                casamentos.append((len(literal.replace("*", "")), permite))
    return max(casamentos)[1] if casamentos else True


def config_ler(home=None):
    arquivo = Path(home or data_home()) / "navegador-0098.json"
    try:
        data = json.loads(arquivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        raise a.RecusaSessao("CONFIG_NAVEGADOR_INVALIDA") from None
    if not isinstance(data, dict) or set(data) != {"planalto"} or type(data["planalto"]) is not bool:
        raise a.RecusaSessao("CONFIG_NAVEGADOR_INVALIDA")
    return data["planalto"]


def config_gravar(home, ligada):
    home = Path(home or data_home())
    home.mkdir(parents=True, exist_ok=True)
    arquivo = home / "navegador-0098.json"
    temporario = arquivo.with_suffix(".tmp")
    temporario.write_text(json.dumps({"planalto": ligada}) + "\n", encoding="utf-8")
    temporario.replace(arquivo)


def conferir_recibo(recibo, url):
    validar_url(url, robots=True)
    if not isinstance(recibo, dict):
        raise ValueError("RECIBO_NAVEGADOR_INVALIDO")
    ua = recibo.get("user_agent", "")
    if (
        recibo.get("procedencia") != "navegador_automatizado"
        or recibo.get("modalidade_acesso") != "navegador_automatizado"
        or recibo.get("documentos") != 1
        or recibo.get("url") != url
        or not recibo.get("navegador")
        or not recibo.get("sessao_id") or not recibo.get("obtencao_id")
        or recibo.get("cabecalhos") != {"Accept-Language": ACCEPT_LANGUAGE}
        or not isinstance(ua, str) or "HeadlessChrome/" not in ua
        or not re.fullmatch(r"[\x20-\x7e]{1,768}", ua)
    ):
        raise ValueError("RECIBO_NAVEGADOR_INVALIDO")
    from freoa_verifica.identidade_http import eh_user_agent_identificado
    # A versão registrada pode ser anterior à versão instalada (0093).
    pos = ua.rfind(" freoa-verifica/")
    if pos < 0 or not eh_user_agent_identificado(ua[pos + 1:]):
        raise ValueError("RECIBO_NAVEGADOR_INVALIDO")


def _hash_headers_fetch(headers):
    # ExtraInfo reúne repetições por LF; Fetch as expõe em entradas separadas.
    # Não conserva Set-Cookie nem qualquer outro valor do cabeçalho.
    campos = []
    for nome, valor in headers:
        if not isinstance(nome, str) or not isinstance(valor, str):
            raise ValueError
        campos.extend((nome.lower(), v.strip(" \t")) for v in valor.split("\n"))
    return hashlib.sha256(json.dumps(sorted(campos), ensure_ascii=True).encode("ascii")).digest()


@dataclass
class _RespostaFetch:
    chave: t.ChaveAssistida
    id: str
    status: int
    headers_hash: bytes
    corpo: str | None = None
    reserva: int = 0
    continuada: bool = False
    fim: dict | None = None
    entregue: bool = False
    leitura_pedida: bool = False
    continuacao_pedida: bool = False


class AdaptadorNavegador(AdaptadorCDP):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.ua = None
        self.url_navegacao = None
        self.sid_navegacao = None
        self.documentos = 0
        self.carregada = False
        self.cabecalhos_conferidos = set()
        self.resposta_fetch = None
        self.prova_fetch = {}
        self.codificados_fetch = 0

    def _padrao_fetch(self):
        # CDP usa glob, não regex: até os metacaracteres da URL são literais.
        url = self.url_navegacao
        for char in ("\\", "*", "?"):
            url = url.replace(char, "\\" + char)
        return {"patterns": [{"urlPattern": url, "resourceType": "Document", "requestStage": "Response"}],
                "handleAuthRequests": False}

    def comando(self, metodo, params=None, sid=None, retorno=None):
        if metodo == "Network.streamResourceContent":
            # _pedido da base abre a porta e solicita streaming. Só no ativo,
            # a fonte de bytes será Fetch; nenhum comando de streaming é emitido.
            if sid != self.sid_navegacao or (sid, (params or {}).get("requestId")) not in self.pedidos:
                raise a.RecusaSessao("CORRELACAO_FETCH_NAVEGADOR_INVALIDA")
            return
        if metodo == "Browser.getVersion":
            callback = retorno
            def versao(r):
                try:
                    self.ua = user_agent_do_modo(MODO_NAVEGADOR, ua_nativo=r.get("userAgent"))
                except ValueError:
                    raise a.RecusaSessao("UA_NATIVO_NAVEGADOR_AUSENTE") from None
                if callback:
                    callback(r)
            return super().comando(metodo, params, sid, versao)
        ativos = {"Page.navigate", "Network.setUserAgentOverride", "Network.setExtraHTTPHeaders",
                  "Fetch.enable", "Fetch.getResponseBody", "Fetch.continueResponse"}
        if metodo not in ativos:
            return super().comando(metodo, params, sid, retorno)
        if sid not in self.alvos or self.alvos[sid].tipo != "page" or not self.ua:
            raise a.RecusaSessao("ALVO_NAVEGADOR_RECUSADO")
        if metodo == "Page.navigate":
            if params != {"url": self.url_navegacao}:
                raise a.RecusaSessao("URL_NAVEGADOR_RECUSADA")
            validar_url(params["url"], robots=True)
        elif metodo == "Network.setUserAgentOverride":
            if params != {"userAgent": self.ua}:
                raise a.RecusaSessao("IDENTIDADE_NAVEGADOR_RECUSADA")
        elif metodo == "Network.setExtraHTTPHeaders" and params != {"headers": {"Accept-Language": ACCEPT_LANGUAGE}}:
            raise a.RecusaSessao("CABECALHOS_NAVEGADOR_RECUSADOS")
        elif metodo.startswith("Fetch."):
            f = self.resposta_fetch
            if sid != self.sid_navegacao or not self.url_navegacao:
                raise a.RecusaSessao("ALVO_FETCH_NAVEGADOR_RECUSADO")
            if metodo == "Fetch.enable":
                if params != self._padrao_fetch():
                    raise a.RecusaSessao("PADRAO_FETCH_NAVEGADOR_RECUSADO")
            elif f is None or params != {"requestId": f.id} or (
                metodo == "Fetch.getResponseBody" and f.leitura_pedida
            ) or (metodo == "Fetch.continueResponse" and (f.corpo is None or f.continuacao_pedida)):
                raise a.RecusaSessao("PARAMETROS_FETCH_NAVEGADOR_RECUSADOS")
            if metodo == "Fetch.getResponseBody":
                f.leitura_pedida = True
            elif metodo == "Fetch.continueResponse":
                f.continuacao_pedida = True
        self._reter(4096)
        self.numero += 1
        self.pendentes[self.numero] = (metodo, sid, retorno)
        self.canal.enviar({"id": self.numero, "method": metodo, "params": params, "sessionId": sid})

    def abrir_navegacao(self, url, sid):
        validar_url(url, robots=True)
        self.url_navegacao, self.sid_navegacao = url, sid
        self.documentos = 0
        self.carregada = False
        self.resposta_fetch = None
        self.prova_fetch = {}
        self.codificados_fetch = 0

    def _conferir_fetch(self):
        f = self.resposta_fetch
        if f is None:
            return
        if any(status != f.status for nome, status in self.prova_fetch.items() if nome != "headers") or (
            "headers" in self.prova_fetch and self.prova_fetch["headers"] != f.headers_hash
        ):
            raise a.RecusaSessao("RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE")

    def _pausar_resposta(self, sid, p):
        rid = p.get("networkId")
        curso = self.pedidos.get((sid, rid))
        if (
            sid != self.sid_navegacao or sid not in self.alvos
            or self.resposta_fetch is not None or curso is None or curso.recusada
            or not self.id_valido(p.get("requestId"))
            or p.get("resourceType") != "Document" or p.get("frameId") != self.alvos[sid].raiz
            or p.get("request", {}).get("url") != self.url_navegacao
            or p.get("request", {}).get("method") != "GET"
            or "redirectedRequestId" in p or "responseErrorReason" in p
            or type(p.get("responseStatusCode")) is not int
            or not 100 <= p["responseStatusCode"] <= 599
            or 300 <= p["responseStatusCode"] <= 399
            or not isinstance(p.get("responseHeaders"), list)
        ):
            raise a.RecusaSessao("CORRELACAO_FETCH_NAVEGADOR_INVALIDA")
        headers_hash = _hash_headers_fetch((h["name"], h["value"]) for h in p["responseHeaders"])
        self._reter(1024)
        f = self.resposta_fetch = _RespostaFetch(curso.chave, p["requestId"], p["responseStatusCode"], headers_hash)
        self._conferir_fetch()

        def corpo(r):
            # BodyReader do Chromium codifica o pipe em base64 sem interpretar
            # charset. Resultado textual nunca é recodificado neste adaptador.
            if self.resposta_fetch is not f:
                raise a.RecusaSessao("CORRELACAO_FETCH_NAVEGADOR_INVALIDA")
            valor = r.get("body")
            if r.get("base64Encoded") is not True or not isinstance(valor, str) or not valor.isascii():
                raise a.RecusaSessao("CORPO_FETCH_NAVEGADOR_NAO_BINARIO")
            if len(valor) > 4 * ((self.sessao.perfil.max_bytes + 2) // 3):
                raise a.RecusaSessao("TAMANHO_FETCH_NAVEGADOR_EXCEDIDO")
            f.reserva = len(valor) + 128
            self._reter(f.reserva)
            f.corpo = valor
            def continuada(_):
                if self.resposta_fetch is not f:
                    raise a.RecusaSessao("CORRELACAO_FETCH_NAVEGADOR_INVALIDA")
                f.continuada = True
                self._terminar_fetch(curso)
            self.comando("Fetch.continueResponse", {"requestId": f.id}, sid=sid, retorno=continuada)

        self.comando("Fetch.getResponseBody", {"requestId": f.id}, sid=sid, retorno=corpo)

    def _terminar_fetch(self, curso):
        f = self.resposta_fetch
        if f is None or not f.continuada or f.fim is None or f.entregue:
            return
        if f.chave != curso.chave:
            raise a.RecusaSessao("CORRELACAO_FETCH_NAVEGADOR_INVALIDA")
        self._conferir_fetch()
        f.entregue = True
        # Projeção para a porta existente, não um evento Network fabricado:
        # bufferedData contém o corpo Fetch integral. A porta confronta seu
        # tamanho com TODOS os dataLength reais observados antes do término.
        super()._observar(curso, "streamResourceContent", {"bufferedData": f.corpo})
        f.corpo = None
        self.retido -= f.reserva
        self.sessao.liberar(f.reserva)
        f.reserva = 0
        super()._observar(curso, "loadingFinished", f.fim)

    def _processar(self, obj):
        if obj.get("method") == "Fetch.requestPaused":
            super()._processar(obj)  # Ambiente, prazo, canal e gramática dos IDs.
            return self._pausar_resposta(obj.get("sessionId"), obj.get("params", {}))
        if self.url_navegacao and obj.get("method") == "Network.requestWillBeSent" and obj.get("params", {}).get("type") == "Document" and obj.get("sessionId") != self.sid_navegacao:
            raise a.RecusaSessao("MULTIPLOS_DOCUMENTOS_NAVEGADOR")
        if obj.get("sessionId") == self.sid_navegacao and self.url_navegacao:
            metodo, p = obj.get("method"), obj.get("params", {})
            if metodo in {"Page.frameScheduledNavigation", "Page.frameRequestedNavigation"}:
                raise a.RecusaSessao("PAGINA_INTERMEDIARIA_NAVEGADOR")
            if metodo == "Page.loadEventFired":
                self.carregada = True
            if metodo == "Network.requestWillBeSent" and p.get("type") == "Document":
                self.documentos += 1
                if self.documentos > 1:
                    raise a.RecusaSessao("MULTIPLOS_DOCUMENTOS_NAVEGADOR")
                if p.get("request", {}).get("url") != self.url_navegacao or "redirectResponse" in p:
                    raise a.RecusaSessao("NAVEGACAO_NAVEGADOR_INESPERADA")
            if metodo == "Network.loadingFailed" and (self.sid_navegacao, p.get("requestId")) in self.pedidos:
                raise a.RecusaSessao(_falha_rede(p.get("errorText")))
        return super()._processar(obj)

    def _recusar(self, url, codigo, motivo):
        if codigo == "HTTPStatusError":
            cursos = [c for c in self.pedidos.values() if c.url == url]
            if cursos and getattr(cursos[-1].porta, "_erro_desafio", None):
                motivo = "DESAFIO_NAVEGADOR"
            else:
                motivo = "STATUS_NAVEGADOR_RECUSADO"
        return super()._recusar(url, codigo, motivo)

    def _evento_validado(self, curso, metodo, dados):
        f = self.resposta_fetch
        if f is not None and f.fim is not None and metodo not in {
            "requestWillBeSentExtraInfo", "responseReceivedExtraInfo"
        }:
            raise a.RecusaSessao("EVENTO_NAVEGADOR_APOS_TERMINO")
        if metodo == "requestWillBeSentExtraInfo":
            for campo, esperado in (("user-agent", self.ua), ("accept-language", ACCEPT_LANGUAGE)):
                valores = [v for k, v in dados["headers"].items() if k.lower() == campo]
                if valores != [esperado]:
                    raise a.RecusaSessao("CABECALHOS_ENVIADOS_NAVEGADOR_DIVERGENTES")
            self.cabecalhos_conferidos.add(curso.chave)
        elif metodo == "responseReceived":
            self.prova_fetch["response"] = dados["response"]["status"]
            self._conferir_fetch()
        elif metodo == "responseReceivedExtraInfo":
            self.prova_fetch["extra"] = dados["statusCode"]
            self.prova_fetch["headers"] = _hash_headers_fetch(dados["headers"].items())
            self._conferir_fetch()
        elif metodo == "dataReceived":
            # Não há streaming Network neste modo; bytes só podem vir de Fetch.
            if "data" in dados:
                raise a.RecusaSessao("FONTE_BYTES_NAVEGADOR_INESPERADA")
            if type(dados.get("encodedDataLength")) is not int or dados["encodedDataLength"] < 0:
                raise ValueError
            self.codificados_fetch += dados["encodedDataLength"]
        elif metodo == "loadingFinished":
            f = self.resposta_fetch
            encoded = dados.get("encodedDataLength")
            if (
                f is None or f.chave != curso.chave or f.fim is not None
                or type(encoded) not in (int, float) or not 0 < encoded <= 2**53 - 1
                or encoded != int(encoded) or encoded < self.codificados_fetch
            ):
                raise a.RecusaSessao("TERMINO_FETCH_NAVEGADOR_SEM_PROVA")
            f.fim = {k: dados[k] for k in ("timestamp", "encodedDataLength")}
            return self._terminar_fetch(curso)
        return super()._evento_validado(curso, metodo, dados)

    def resultado(self):
        cursos = [c for c in self.pedidos.values() if c.url == self.url_navegacao]
        if self.documentos != 1:
            raise a.RecusaSessao("DOCUMENTO_NAVEGADOR_AUSENTE")
        if self.motivos_recusas:
            raise a.RecusaSessao(self.motivos_recusas[-1][1])
        if len(cursos) != 1 or cursos[0].admitida is None or cursos[0].chave not in self.cabecalhos_conferidos:
            raise a.RecusaSessao("PROVA_NAVEGADOR_INCOMPLETA")
        c = cursos[0].admitida
        if c.resposta.body and c.resposta.mime in {"text/html", "application/xhtml+xml"}:
            from freoa_verifica.texto_resposta import texto_do_response
            reserva = len(c.resposta.body) * 8 + 8192
            self.sessao.reservar(reserva)
            try:
                texto = texto_do_response(c.resposta)
                if re.search(
                    r"<meta\b[^>]{0,4096}\bhttp-equiv\s*=\s*(?:\"\s*refresh\s*\"|'\s*refresh\s*'|refresh)(?=\s|/|>)",
                    texto, re.I,
                ):
                    raise a.RecusaSessao("PAGINA_INTERMEDIARIA_NAVEGADOR")
            finally:
                self.sessao.liberar(reserva)
        recibo = {
            "procedencia": "navegador_automatizado", "modalidade_acesso": "navegador_automatizado",
            "sessao_id": c.sessao_id, "obtencao_id": c.obtencao_id,
            "navegador": c.navegador, "user_agent": self.ua,
            "cabecalhos": {"Accept-Language": ACCEPT_LANGUAGE}, "documentos": 1,
            "url": c.resposta.final_url, "sha256": c.resposta.sha256, "status": c.resposta.status,
            "protocolo": c.protocolo, "ip_remoto": c.ip_remoto,
            "emissor_certificado": c.emissor_certificado,
        }
        return replace(c.resposta, navegador_automatizado=recibo)

    def aguardar(self, condicao, prazo):
        while not condicao():
            if self.relogio() >= prazo:
                raise a.RecusaSessao("PRAZO_NAVEGADOR_INCOMPLETO")
            self.passo()

    def navegar(self, url):
        prazo = self.relogio() + 35
        self.aguardar(lambda: self.fase == 3 and self.ua and any(x.pronto for x in self.alvos.values()), prazo)
        pages = [(s, x) for s, x in self.alvos.items() if x.tipo == "page"]
        if len(pages) != 1:
            raise a.RecusaSessao("MULTIPLOS_ALVOS_NAVEGADOR")
        sid, _ = pages[0]
        self.vigia.barreira()
        self.abrir_navegacao(url, sid)
        pronto = []
        self.comando("Network.setUserAgentOverride", {"userAgent": self.ua}, sid=sid,
                     retorno=lambda _: pronto.append("ua"))
        self.comando("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": ACCEPT_LANGUAGE}}, sid=sid,
                     retorno=lambda _: pronto.append("headers"))
        self.comando("Fetch.enable", self._padrao_fetch(), sid=sid, retorno=lambda _: pronto.append("fetch"))
        self.aguardar(lambda: len(pronto) == 3, prazo)
        TAXA.aguardar(url)
        def navegada(r):
            if r.get("errorText"):
                raise a.RecusaSessao(_falha_rede(r["errorText"]))
            if r.get("isDownload") or r.get("frameId") != self.alvos[sid].raiz:
                raise a.RecusaSessao("NAVEGACAO_NAVEGADOR_FALHOU")
        self.comando("Page.navigate", {"url": url}, sid=sid, retorno=navegada)
        self.aguardar(lambda: any(c.recusada or (self.carregada and c.admitida) for c in self.pedidos.values() if c.url == url),
                      self.relogio() + 30)
        if self.motivos_recusas:
            return self.resultado()  # levanta a recusa específica, sem esperar página de desafio
        # Drena eventos posteriores ao load (meta refresh/desafio com segunda página).
        fim = self.relogio() + 1
        self.aguardar(lambda: self.relogio() >= fim, fim + 1)
        self.vigia.barreira()
        return self.resultado()


def executar(url, *, home=None):
    validar_url(url, robots=True)
    nome, exe = a.navegador_instalado("brave")
    a.conferir_politicas(nome)
    if nome != "brave":
        raise a.RecusaSessao("MOTOR_NAVEGADOR_RECUSADO")
    home = Path(home or data_home()).resolve()
    raiz = home / "staging" / "sessoes-assistidas"
    raiz.mkdir(parents=True, exist_ok=True)
    a.proteger_diretorio(raiz)
    with a.lock_sessao(raiz), ExitStack() as limpeza:
        path = a.preparar_diretorio(home)
        limpeza.callback(a.limpar_diretorio, path, raiz)
        # Configuração explícita só no perfil efêmero e só para a origem aprovada.
        # O cabeçalho fixo continua obrigatório e é confrontado no ExtraInfo.
        dominio = f"https://{urlsplit(url).hostname}:443,*"
        (path / "Default" / "Preferences").write_text(json.dumps({
            "profile": {"content_settings": {"exceptions": {
                "braveShields": {dominio: {"setting": 2}},
                "braveFingerprintingV2": {dominio: {"setting": 1}},
            }}},
        }), encoding="utf-8")
        vigia = a.Vigilancia(path, exe)
        observador = a.ObservadorWindows(vigia)
        limpeza.callback(observador.fechar)
        perfil = perfil_para(f"https://{urlsplit(url).hostname}/robots.txt")
        sessao = SessaoNavegador(perfil.porta, navegador=nome)
        proc, leitura, escrita = a.lancar_pipe(exe, path, "about:blank", automatizado=True)
        canal = CanalPipe(leitura, escrita, sessao)
        ad = AdaptadorNavegador(perfil, sessao, canal, vigia)
        # Fechar o processo antes de fechar o pipe e apagar o perfil.
        limpeza.callback(ad.descartar)
        limpeza.callback(canal.fechar)
        limpeza.callback(a.fechar_navegador, proc, path)
        canal.iniciar()
        ad.iniciar()
        robots_url = f"https://{urlsplit(url).hostname}/robots.txt"
        robots = ad.navegar(robots_url)
        if robots.status != 404:
            try:
                texto = robots.body.decode("utf-8-sig", errors="strict")
            except UnicodeError:
                raise a.RecusaSessao("ROBOTS_NAVEGADOR_INVALIDO") from None
            if robots.mime != "text/plain" or not robots_permite(texto, url):
                raise a.RecusaSessao("ROBOTS_NAVEGADOR_VEDA")
        if url == robots_url:
            return robots
        # O recibo do arquivo administrativo é preservado; não vira documento jurídico.
        ad.perfil = perfil_para(url)
        sessao.perfil = ad.perfil.porta
        resposta = ad.navegar(url)
        recibo = {**resposta.navegador_automatizado, "robots": robots.navegador_automatizado}
        return replace(resposta, navegador_automatizado=recibo)
