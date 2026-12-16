"""0098: navegador identificado. Reutiliza ambiente e porta da 0089.

Os métodos ativos pertencem só a esta classe; o observador assistido permanece
passivo. robots.txt é a única URL administrativa fora dos prefixos de documentos.
"""

from __future__ import annotations

import json
import hashlib
import ctypes
import os
import re
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit, unquote

from freoa_verifica import transport as t
from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida.cdp import AdaptadorCDP, Alvo, CanalPipe
from freoa_verifica.assistida.perfis import PerfilSessaoAssistida, PERFIS
from freoa_verifica.identidade_http import MODO_NAVEGADOR, user_agent_do_modo
from freoa_verifica.store.db import data_home

PREFIXOS = (
    "https://www.planalto.gov.br/ccivil_03/",
    "https://portaldalegislacao-classico.presidencia.gov.br/ccivil_03/",
    "https://portaldalegislacao.presidencia.gov.br/ccivil_03/",
)
ACCEPT_LANGUAGE = "pt-BR,pt;q=0.9"
# Só o caminho ativo: a 0089 conserva seu prazo e seu encerramento.
PRAZO_GRACIOSO_S = 5
PRAZO_SAIDA_ATIVA_S = 45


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
            fonte_interpretacao="planalto",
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


class _ContabilidadeJob(ctypes.Structure):
    _fields_ = [
        (nome, ctypes.c_longlong) for nome in (
            "TotalUserTime", "TotalKernelTime", "ThisPeriodTotalUserTime", "ThisPeriodTotalKernelTime")
    ] + [(nome, a.w.DWORD) for nome in (
        "TotalPageFaultCount", "TotalProcesses", "ActiveProcesses", "TotalTerminatedProcesses")]


def _tipo_processo(linha):
    """Projeção fechada: nunca devolve valor livre da linha de comando."""
    args = a._argumentos_processo(linha)
    tipos = [arg[7:] for arg in args if arg.startswith("--type=")]
    if not tipos:
        return "principal"
    return tipos[0] if len(tipos) == 1 and tipos[0] in {
        "renderer", "utility", "gpu-process", "crashpad-handler", "zygote",
    } else "outro"


def _tipos_processos_job(kernel, job):
    """Diagnóstico local do Job, sem CIM global, PID ou linha de comando no log.

    Snapshot sujeito a corrida com a saída. Indisponibilidade não prova saída;
    só a contabilidade obrigatória participa da decisão de entrega.
    """
    class Lista(ctypes.Structure):
        _fields_ = [("atribuidos", a.w.DWORD), ("quantidade", a.w.DWORD),
                    ("pids", ctypes.c_size_t * 256)]

    class UnicodeString(ctypes.Structure):
        _fields_ = [("Length", a.w.USHORT), ("MaximumLength", a.w.USHORT), ("Buffer", ctypes.c_void_p)]

    tipos = {}
    try:
        lista = Lista()
        if not kernel.QueryInformationJobObject(job, 3, ctypes.byref(lista), ctypes.sizeof(lista), None):
            return {"indisponivel": 1}
        nt = ctypes.WinDLL("ntdll")
        nt.NtQueryInformationProcess.argtypes = (
            a.w.HANDLE, a.w.ULONG, ctypes.c_void_p, a.w.ULONG, ctypes.POINTER(a.w.ULONG))
        kernel.OpenProcess.argtypes = (a.w.DWORD, a.w.BOOL, a.w.DWORD)
        kernel.OpenProcess.restype = a.w.HANDLE
        for pid in lista.pids[:min(lista.quantidade, 256)]:
            tipo = "indisponivel"
            handle = kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
            if handle:
                try:
                    tamanho = a.w.ULONG()
                    nt.NtQueryInformationProcess(handle, 60, None, 0, ctypes.byref(tamanho))
                    if ctypes.sizeof(UnicodeString) <= tamanho.value <= 131072:
                        buf = ctypes.create_string_buffer(tamanho.value)
                        if nt.NtQueryInformationProcess(handle, 60, buf, tamanho, ctypes.byref(tamanho)) == 0:
                            texto = UnicodeString.from_buffer(buf)
                            inicio = ctypes.addressof(buf)
                            if (texto.Buffer and texto.Length % 2 == 0 and
                                    inicio <= texto.Buffer <= inicio + len(buf) - texto.Length):
                                tipo = _tipo_processo(ctypes.wstring_at(texto.Buffer, texto.Length // 2))
                finally:
                    kernel.CloseHandle(handle)
            tipos[tipo] = tipos.get(tipo, 0) + 1
        if lista.atribuidos > lista.quantidade:
            tipos["indisponivel"] = tipos.get("indisponivel", 0) + lista.atribuidos - lista.quantidade
    except (OSError, ValueError, a.RecusaSessao):
        tipos["indisponivel"] = tipos.get("indisponivel", 0) + 1
    return tipos


def _nao_bloquear(fd):
    """Pipe de escrita sem bloqueio. No Windows, os.set_blocking só existe a
    partir do Python 3.12; no 3.11 usa a mesma chamada do sistema (PIPE_NOWAIT)."""
    if hasattr(os, "set_blocking"):
        os.set_blocking(fd, False)
        return
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.SetNamedPipeHandleState.argtypes = (
        wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID, wintypes.LPVOID)
    kernel.SetNamedPipeHandleState.restype = wintypes.BOOL
    modo = wintypes.DWORD(1)  # PIPE_NOWAIT
    if not kernel.SetNamedPipeHandleState(msvcrt.get_osfhandle(fd), ctypes.byref(modo), None, None):
        raise OSError(ctypes.get_last_error(), "SetNamedPipeHandleState")


class EncerramentoAtivo:
    """Prova de saída do Job mantido aberto; só o headless usa este caminho."""

    def __init__(self, proc):
        self.proc = proc
        self.saida_confirmada = False
        self.limpeza_pendente = False
        self.gracioso = None
        self.diagnostico = None

    def _registrar(self, evento, **dados):
        if self.diagnostico:
            self.diagnostico.encerramento(evento, **dados)

    def pedir_fechamento(self, adaptador, escrita):
        # O leitor CDP pode estar perdido ou o pipe cheio. Só nesta última
        # escrita, sem novas navegações, a tentativa não pode bloquear o kill.
        _nao_bloquear(escrita.fileno())
        adaptador.comando("Browser.close")

    def fechar(self):
        job = getattr(self.proc, "_fv_job", None)
        if not job:
            raise a.RecusaSessao("CONTENCAO_ASSISTIDA_INDISPONIVEL")
        kernel, _ = a._dlls()
        kernel.TerminateJobObject.argtypes = (a.w.HANDLE, a.w.UINT)
        kernel.QueryInformationJobObject.argtypes = (
            a.w.HANDLE, ctypes.c_int, ctypes.c_void_p, a.w.DWORD, ctypes.c_void_p)
        kernel.CloseHandle.argtypes = (a.w.HANDLE,)
        try:
            inicio = time.monotonic()
            self._registrar("inicio")
            if self.gracioso is not None:
                try:
                    self.gracioso()
                except (OSError, ValueError, a.RecusaSessao, t.TransportError):
                    # Não publicar exceção livre e não depender de ACK/EOF do CDP.
                    self._registrar("Browser.close_falhou")
                else:
                    self._registrar("Browser.close_enviado")
                    if self._aguardar(kernel, job, inicio + PRAZO_GRACIOSO_S, "gracioso"):
                        return
            self._registrar("TerminateJobObject_inicio")
            if not kernel.TerminateJobObject(job, 1):
                self._registrar("TerminateJobObject_falhou")
                raise a.RecusaSessao("TERMINO_JOB_NAVEGADOR_FALHOU")
            self._registrar("TerminateJobObject_retorno")
            if not self._aguardar(kernel, job, time.monotonic() + PRAZO_SAIDA_ATIVA_S, "forcado"):
                raise a.RecusaSessao("SAIDA_ASSISTIDA_NAO_CONFIRMADA")
        finally:
            # KILL_ON_JOB_CLOSE continua sendo a contenção de emergência, mesmo
            # se a consulta falhar; nesse caso nenhum resultado é entregue.
            kernel.CloseHandle(job)
            self.proc._fv_job = None
            self._registrar("handle_fechado")

    def _aguardar(self, kernel, job, limite, fase):
        proximo_inventario = 0
        while True:
            info = _ContabilidadeJob()
            if not kernel.QueryInformationJobObject(job, 1, ctypes.byref(info), ctypes.sizeof(info), None):
                self._registrar("consulta_falhou", fase=fase)
                raise a.RecusaSessao("CONSULTA_JOB_NAVEGADOR_FALHOU")
            codigo = self.proc.poll()
            agora = time.monotonic()
            tipos = None
            if self.diagnostico and info.ActiveProcesses and agora >= proximo_inventario:
                tipos = _tipos_processos_job(kernel, job)
                proximo_inventario = agora + 1
            self._registrar("amostra", fase=fase, ativos=info.ActiveProcesses,
                            codigo_principal=codigo, tipos=tipos)
            # Inclui filhos sem --user-data-dir. ACK/EOF e principal morto não bastam.
            if info.ActiveProcesses == 0 and codigo is not None:
                self.saida_confirmada = True
                self._registrar("saida_confirmada", fase=fase, ativos=0, codigo_principal=codigo)
                return True
            restante = limite - time.monotonic()
            if restante <= 0:
                self._registrar("prazo_esgotado", fase=fase)
                return False
            time.sleep(min(a.INTERVALO_LIMPEZA_S, restante))

    def limpar(self, path, raiz):
        path = a._perfil_confinado(path, raiz)
        if not self.saida_confirmada:
            a._marcar_limpeza_pendente(path, "SAIDA_ASSISTIDA_NAO_CONFIRMADA")
            raise a.RecusaSessao("SAIDA_ASSISTIDA_NAO_CONFIRMADA")
        if not path.exists():
            return
        for tentativa in range(a.TENTATIVAS_LIMPEZA):
            try:
                a.shutil.rmtree(path)
                return
            except FileNotFoundError:
                if not path.exists():
                    return
            except OSError:
                pass
            if tentativa < a.TENTATIVAS_LIMPEZA - 1:
                time.sleep(a.INTERVALO_LIMPEZA_S)
        self.limpeza_pendente = True
        a._marcar_limpeza_pendente(path, "REMOCAO_PERFIL_NAVEGADOR_FALHOU")


class DiagnosticoCDP:
    """JSONL opt-in: origens projetadas, sem caminhos, segredos ou IDs CDP livres."""

    NOMES = frozenset({
        "accept", "accept-language", "accept-ranges", "authorization", "cache-control", "connection",
        "content-encoding", "content-length", "content-type", "cookie", "date", "etag", "expires", "host",
        "keep-alive", "last-modified", "location", "pragma", "referer", "server", "set-cookie",
        "strict-transport-security", "transfer-encoding", "user-agent", "vary", "via", "x-content-type-options",
    })

    def __init__(self, path, sessao=None):
        self.path = path
        self.sessao = sessao
        self.total = 0
        self.pendentes = []

    def encerramento(self, evento, *, fase=None, ativos=None, codigo_principal=None, tipos=None):
        # Esta trilha é independente do orçamento de eventos CDP, inclusive após
        # sessão recusada/encerrada. Falha do diagnóstico não interrompe o kill.
        linha = {"evento": "encerramento." + evento, "monotonic_s": time.monotonic()}
        if fase is not None:
            linha["fase"] = fase
        if ativos is not None:
            linha["ActiveProcesses"] = ativos
            linha["codigo_principal"] = codigo_principal
        if tipos is not None:
            linha["tipos"] = tipos
        try:
            with self.path.open("a", encoding="utf-8") as arquivo:
                arquivo.write(json.dumps(linha, sort_keys=True) + "\n")
        except OSError:
            pass  # Evidência incompleta, nunca convalida saída.

    def fechar(self):
        for _, _, reserva in self.pendentes:
            if self.sessao:
                self.sessao.liberar(reserva)
        self.pendentes.clear()

    def alvo(self, evento, info, *, pausa=None, relativo_s=None, inicio_s=None, antes_navegacao=True,
             antes_autoattach=None):
        if self.total >= 10000:
            return
        self.total += 1
        try:
            url = urlsplit(info.get("url", ""))
            esquema = url.scheme if url.scheme in {
                "https", "http", "chrome-extension", "about", "chrome", "devtools", "file", "data", "blob",
            } else "outro" if url.scheme else "vazio"
            extensao = url.netloc if (esquema == "chrome-extension"
                                     and re.fullmatch(r"[a-p]{32}", url.netloc)) else None
        except ValueError:
            esquema, extensao = "invalido", None
        tipo = info.get("type")
        linha = {
            "evento": evento, "sequencia": self.total,
            "targetId": self.identificador(info.get("targetId")),
            "tipo": tipo if tipo in {"page", "worker", "shared_worker", "service_worker", "iframe",
                                     "browser", "other", "webview", "background_page"} else "outro",
            "esquema": esquema, "extensao_id": extensao,
            "origem": "chrome-extension://" + extensao if extensao else esquema + ":[omitido]",
            "pausado": pausa if type(pausa) is bool else None,
            "antes_navegacao": antes_navegacao, "relativo_navegacao_s": relativo_s,
            "relativo_inicio_s": inicio_s,
            "existia_antes_autoattach": antes_autoattach,
        }
        with self.path.open("a", encoding="utf-8") as arquivo:
            arquivo.write(json.dumps(linha, sort_keys=True) + "\n")

    @staticmethod
    def identificador(valor):
        # Mesmo um ID inesperado contendo segredo não vaza no diagnóstico.
        return hashlib.sha256(str(valor).encode("utf-8")).hexdigest()[:24] if valor is not None else None

    @classmethod
    def contar(cls, pares):
        contagens = {}
        for nome, valor in pares:
            nome = nome.lower() if isinstance(nome, str) else "outros"
            nome = nome if nome in cls.NOMES else "outros"
            contagens[nome] = contagens.get(nome, 0) + (len(valor.split("\n")) if isinstance(valor, str) else 1)
        return contagens

    def registrar(self, obj, etapa, *, principal=True):
        if self.total >= 10000:
            return
        self.total += 1
        p = obj.get("params", {})
        linha = {"evento": obj["method"], "etapa": etapa, "sequencia": self.total,
                 "requestId": self.identificador(p.get("requestId"))}
        if "networkId" in p:
            linha["networkId"] = self.identificador(p["networkId"])
        for campo, headers in (("headers", p.get("headers")), ("responseHeaders", p.get("responseHeaders")),
                               ("response.headers", p.get("response", {}).get("headers"))):
            if isinstance(headers, dict):
                linha[campo] = self.contar(headers.items())
            elif isinstance(headers, list):
                linha[campo] = self.contar((h.get("name"), h.get("value")) for h in headers if isinstance(h, dict))
        if isinstance(p.get("headersText"), str):
            # Conta linhas sem publicar status/reason ou valores de cabeçalhos.
            linha["headersText"] = self.contar(
                (l.split(":", 1)[0], "") for l in p["headersText"].split("\r\n")[1:] if ":" in l)
            try:
                campos = t._campos_estritos(p["headersText"].encode("latin-1"))
                linha["headersInterpretados"] = self.contar(
                    (nome, valor) for nome, valores in campos.items() for valor in valores)
            except (UnicodeError, ValueError):
                linha["headersTextInvalido"] = True
        if type(p.get("statusCode")) is int and 100 <= p["statusCode"] <= 599:
            linha["statusCode"] = p["statusCode"]
        if type(p.get("responseStatusCode")) is int and 100 <= p["responseStatusCode"] <= 599:
            linha["statusCode"] = p["responseStatusCode"]
        if isinstance(p.get("response"), dict):
            r = p["response"]
            if r.get("protocol") in {"http/1.0", "http/1.1", "h2", "h3"}:
                linha["protocolo"] = r["protocol"]
        texto = json.dumps(linha, sort_keys=True) + "\n"
        chave = linha.get("networkId", linha["requestId"])
        if not principal:
            # ExtraInfo pode preceder requestWillBeSent. Só retemos a projeção
            # sem segredos, nunca a mensagem CDP; subrecursos não chegam ao arquivo.
            if len(self.pendentes) < 128:
                reserva = len(texto) * 4 + 4096
                if self.sessao:
                    self.sessao.reservar(reserva)
                self.pendentes.append((chave, texto, reserva))
            return
        with self.path.open("a", encoding="utf-8") as arquivo:
            for pendente in tuple(self.pendentes):
                if pendente[0] == chave:
                    arquivo.write(pendente[1])
                    self.pendentes.remove(pendente)
                    if self.sessao:
                        self.sessao.liberar(pendente[2])
            arquivo.write(texto)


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


_COOKIES_OMITIDOS_FETCH = frozenset({"set-cookie", "set-cookie2"})


def _prova_headers_fetch(headers):
    # ExtraInfo reúne repetições por LF; Fetch as expõe em entradas separadas.
    # Chromium pode omitir SOMENTE estes dois campos no Fetch (traço real r3).
    # Se presentes no Fetch, seus hashes também devem concordar com ExtraInfo.
    # Valores não sobrevivem à chamada, nem mesmo os de cookies.
    campos = []
    cookies = {nome: [] for nome in _COOKIES_OMITIDOS_FETCH}
    for nome, valor in headers:
        if not isinstance(nome, str) or not isinstance(valor, str):
            raise ValueError
        nome = nome.lower()
        destino = cookies[nome] if nome in cookies else campos
        destino.extend((nome, v.strip(" \t")) for v in valor.split("\n"))
    def hash_campos(pares):
        return hashlib.sha256(json.dumps(sorted(pares), ensure_ascii=True).encode("ascii")).digest()
    return (hash_campos(campos), {nome: hash_campos(pares) for nome, pares in cookies.items() if pares},
            {nome: len(pares) for nome, pares in cookies.items()})


@dataclass
class _RespostaFetch:
    chave: t.ChaveAssistida
    id: str
    status: int
    headers_hash: bytes
    cookies_hash: dict[str, bytes]
    corpo: str | None = None
    reserva: int = 0
    continuada: bool = False
    fim: dict | None = None
    entregue: bool = False
    leitura_pedida: bool = False
    continuacao_pedida: bool = False


def componentes_admitidos(perfil, navegador):
    """IDs do inventário 0089 §2.2(3)(c), só no perfil dedicado."""
    a.inventariar(perfil, navegador)
    admitidos = set()
    try:
        for nome in ("Secure Preferences", "Preferences"):
            settings = json.loads((perfil / "Default" / nome).read_text(encoding="utf-8")).get(
                "extensions", {}).get("settings", {})
            for ident, item in settings.items():
                caminho = Path(item["path"])
                if (item["location"] == 5 and caminho.is_absolute()
                        and caminho.resolve().is_relative_to(navegador.parent.resolve())
                        and re.fullmatch(r"[a-p]{32}", ident)):
                    admitidos.add(ident)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise a.RecusaSessao("INVENTARIO_ASSISTIDO_INDISPONIVEL") from None
    return admitidos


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
        self.cookies_extra = {}
        self.contagens_cookies_extra = {}
        self.codificados_fetch = 0
        self.diagnostico = None
        self.pedido_principal_emitido = False
        self.decisao_pedido = None
        self.sid_principal = None
        self.alvos_secundarios = {}
        self.alvos_contados = set()
        self.alvos_novos = {}
        self.contencoes_alvos = {}
        self.alvos_sem_contencao = set()
        self.alvos_contidos = set()
        self.alvos_rede_sem_contencao = set()
        self.alvos_destruidos = set()
        self.alvo_page_inicial = None
        self.alvos_extensoes = {}
        self.sessoes_componentes = {}
        self.componentes_admitidos = set()
        self.componentes_retomados = set()
        self.componentes_encerrados = set()
        self.componentes_configurando = set()
        self.componentes_contidos = set()
        self.argumentos_lancamento = []
        self._contencao = None
        self.pedidos_observados = set()
        # Histórico cumulativo por sessão e pedido, inclusive alvos destruídos
        # e a navegação anterior (robots). Veto nunca equivale a autorização.
        self.pedidos_decididos = {}
        self.network_id_principal = None
        self.pedido_confirmado = False
        self.rid_documento = None
        self.resposta_sem_decisao = False
        self.scripts_desabilitados = False
        self.alvos_observados = set()
        self.alvos_antes_autoattach = set()
        self.autoattach_enviado = False
        self.autoattach_aguardando_pagina = None
        self.navegacao_enviada_em = None
        self.sessoes_sem_pausa = {}
        self.pagina_inicial_snapshot = None
        self.principal_sem_pausa = None
        self.controles_principal_confirmados = set()
        self.principal_inicial_contido = False

    def _observar_alvo(self, info, evento, *, pausa=None):
        tid = info["targetId"]
        if not self.id_valido(tid) or not isinstance(info["type"], str) or not isinstance(info["url"], str):
            raise ValueError
        if tid not in self.alvos_observados:
            self._reter(256)
            self.alvos_observados.add(tid)
            if not self.autoattach_enviado:
                self.alvos_antes_autoattach.add(tid)
        if self.diagnostico:
            self.diagnostico.alvo(
                evento, info, pausa=pausa,
                relativo_s=(self.relogio() - self.navegacao_enviada_em
                            if self.navegacao_enviada_em is not None else None),
                inicio_s=self.relogio() - self.inicio,
                antes_navegacao=self.navegacao_enviada_em is None,
                antes_autoattach=True if tid in self.alvos_antes_autoattach else None,
            )

    def _listar_alvos(self, retorno):
        def listados(r):
            infos = r["targetInfos"]
            if not isinstance(infos, list):
                raise ValueError
            for info in infos:
                self._observar_alvo(info, "Target.getTargets")
            if not self.autoattach_enviado and self.navegacao_enviada_em is None:
                paginas = [info for info in infos if info["type"] == "page"]
                if not paginas:
                    # R14: sem a aba inicial no snapshot, enviar o autoattach
                    # abriria corrida com a criação dela (anexação sem pausa e
                    # sem prova de preexistência). Aguarda Target.targetCreated
                    # da página e refaz o snapshot; o prazo de navegar limita.
                    self.autoattach_aguardando_pagina = retorno
                    return
                if len(paginas) > 1:
                    self._recusar(self.url_navegacao or "", "RespostaInvalida", "MULTIPLOS_ALVOS_NAVEGADOR")
                    raise a.RecusaSessao("MULTIPLOS_ALVOS_NAVEGADOR")
                if len(paginas) == 1 and paginas[0]["url"] == "about:blank":
                    self.pagina_inicial_snapshot = paginas[0]["targetId"]
                    self.alvo_page_inicial = self.pagina_inicial_snapshot
            for info in infos:
                self._contar_alvo(info)
            retorno()
        self._comando_contencao("Target.getTargets", {}, retorno=listados)

    @staticmethod
    def _candidato_sem_pausa(info):
        url = urlsplit(info["url"])
        # Serviço sem URL de página: lista fechada de tipos do navegador.
        # Worker vazio, página about:blank e tipo desconhecido não bastam.
        return ((url.scheme == "chrome-extension" and re.fullmatch(r"[a-p]{32}", url.netloc))
                or (info["type"] in {"browser", "other"} and info["url"] == ""))

    def _recusar_sem_pausa(self):
        self._recusar(self.url_navegacao or "", "RespostaInvalida", "ALVO_SEM_PAUSA")
        raise a.RecusaSessao("ALVO_SEM_PAUSA")

    def _principal_sem_pausa_contido(self):
        if self.principal_sem_pausa is None or self.principal_inicial_contido:
            return True
        # A principal já corria em about:blank. Fetch inicial não basta:
        # a sequência herdada e a configuração ativa inteira exigem ACK.
        obrigatorios = {"Fetch.enable", "Network.enable", "Page.enable", "Page.getFrameTree",
                        "Runtime.runIfWaitingForDebugger", "Network.setUserAgentOverride",
                        "Network.setExtraHTTPHeaders", "Emulation.setScriptExecutionDisabled"}
        return (not self.motivos_recusas and obrigatorios <= self.controles_principal_confirmados
                and not any(sid == self.principal_sem_pausa for _, sid, _ in self.pendentes.values()))

    def _barreira_alvos(self):
        self._conferir_componentes()
        return self._principal_sem_pausa_contido() and not (self.alvos_sem_contencao or self.alvos_observados - self.alvos_contidos
                    or self.sessoes_componentes.keys()
                    - self.componentes_retomados - self.componentes_encerrados)

    def _contar_alvo(self, info):
        # Identidade, tipo e attached não provam contenção. A pendência é por
        # alvo, inclusive componente/filho e page inicial, até Fetch confirmado
        # após anexação pausada ou a exceção preexistente da r12.
        # Destruição nunca apaga essa obrigação.
        if info["targetId"] not in self.alvos_contidos and info["targetId"] not in self.alvos_sem_contencao:
            self._reter(128)
            self.alvos_sem_contencao.add(info["targetId"])
        principal = self.alvos.get(self.sid_principal or self.sid_navegacao)
        if principal is not None and principal.id == info["targetId"]:
            return
        if info.get("url", "").startswith("chrome-extension://"):
            if info["targetId"] not in self.alvos_extensoes:
                self._reter(1024)
            self.alvos_extensoes[info["targetId"]] = urlsplit(info["url"]).netloc
            return
        if (not self.url_navegacao and self.sid_principal is None and info["type"] == "page"
                and self.alvo_page_inicial in (None, info["targetId"])):
            self.alvo_page_inicial = info["targetId"]
            return
        if info["targetId"] in self.alvos_contados:
            return
        self._reter(1024)
        self.alvos_contados.add(info["targetId"])
        self.alvos_sem_contencao.add(info["targetId"])
        tipo = info["type"] if info["type"] in {
            "page", "worker", "shared_worker", "service_worker", "iframe"
        } else "outro"
        self.alvos_novos[tipo] = self.alvos_novos.get(tipo, 0) + 1
        if tipo == "page":
            self._recusar(self.url_navegacao, "RespostaInvalida", "MULTIPLOS_ALVOS_NAVEGADOR")

    def _comando_contencao(self, metodo, params, sid=None, retorno=None):
        self._contencao = (metodo, params, sid)
        try:
            self.comando(metodo, params, sid=sid, retorno=retorno)
        finally:
            self._contencao = None

    def _fechar_secundario(self, sid, motivo):
        self.contencoes_alvos[motivo] = self.contencoes_alvos.get(motivo, 0) + 1
        def fechado(r):
            if r.get("success") is not True:
                self._recusar(self.url_navegacao or "", "RespostaInvalida", "FECHAMENTO_ALVO_NAVEGADOR_FALHOU")
                self.invalidar()
                raise a.RecusaSessao("FECHAMENTO_ALVO_NAVEGADOR_FALHOU")
            alvo = self.alvos_secundarios[sid]
            if alvo in self.alvos_contidos and alvo not in self.alvos_rede_sem_contencao:
                self.alvos_sem_contencao.discard(alvo)
        self._comando_contencao("Target.closeTarget", {"targetId": self.alvos_secundarios[sid]}, retorno=fechado)

    def _conferir_componentes(self):
        if any(ident not in self.componentes_admitidos for ident in self.alvos_extensoes.values()):
            if any(self.alvos_extensoes.get(tid) not in self.componentes_admitidos
                   for tid in self.sessoes_sem_pausa.values() if tid in self.alvos_extensoes):
                self._recusar_sem_pausa()
            self._recusar(self.url_navegacao or "", "RespostaInvalida", "EXTENSAO_NAVEGADOR_NAO_ADMITIDA")
            raise a.RecusaSessao("EXTENSAO_NAVEGADOR_NAO_ADMITIDA")
        for sid in (self.sessoes_componentes.keys() - self.componentes_configurando
                    - self.componentes_retomados - self.componentes_encerrados):
            self.componentes_configurando.add(sid)
            def rede(_, sid=sid):
                if sid not in self.componentes_encerrados:
                    self.componentes_retomados.add(sid)
                    if sid not in self.sessoes_sem_pausa:
                        self._comando_contencao("Runtime.runIfWaitingForDebugger", {}, sid=sid)
            def contido(_, sid=sid, rede=rede):
                if (sid in self.sessoes_sem_pausa and
                        (self.navegacao_enviada_em is not None
                         or self.sessoes_sem_pausa[sid] in self.alvos_rede_sem_contencao)):
                    self._recusar_sem_pausa()
                if sid not in self.componentes_encerrados:
                    self.componentes_contidos.add(sid)
                    alvo = self.sessoes_componentes[sid]
                    self.alvos_contidos.add(alvo)
                    self.alvos_sem_contencao.discard(alvo)
                    # A rede também é observada: resposta após veto invalida
                    # a sessão, mesmo que o componente já tenha encerrado.
                    self._comando_contencao("Network.enable", {}, sid=sid, retorno=rede)
            self._comando_contencao("Fetch.enable", {
                "patterns": [{"urlPattern": "*", "requestStage": "Request"}], "handleAuthRequests": False,
            }, sid=sid, retorno=contido)

    def _anexar(self, p):
        sid, info = p["sessionId"], p["targetInfo"]
        if sid in self.alvos or sid in self.sessoes_componentes:
            raise a.RecusaSessao("SESSAO_CDP_REPETIDA")
        self._contar_alvo(info)
        self._observar_alvo(info, "Target.attachedToTarget", pausa=p.get("waitingForDebugger"))
        principal = self.sid_principal or self.sid_navegacao
        inicial = (principal is None and info["type"] == "page"
                   and self.alvo_page_inicial in (None, info["targetId"]))
        if p.get("waitingForDebugger") is not True:
            # A própria anexação anterior ao envio prova preexistência; URL
            # preparada por abrir_navegacao não é prova de envio de Page.navigate.
            if (self.navegacao_enviada_em is not None or self.pedido_principal_emitido
                    or not (inicial and info["url"] == "about:blank"
                            and info["targetId"] == self.pagina_inicial_snapshot
                            or self._candidato_sem_pausa(info))):
                self._recusar_sem_pausa()
            if inicial and info["targetId"] == self.pagina_inicial_snapshot:
                self.principal_sem_pausa = sid
            else:
                self._reter(256)
                self.sessoes_sem_pausa[sid] = info["targetId"]
        if (info.get("url", "").startswith("chrome-extension://")
                or sid in self.sessoes_sem_pausa and info["type"] in {"browser", "other"} and info["url"] == ""):
            self._reter(1024)
            self.sessoes_componentes[sid] = info["targetId"]
            # O inventário só está disponível após o assentamento. Até lá,
            # mantém a pausa, sem fechar componentes potenciais. Só retoma
            # após inventário e confirmação dos controles de pedidos/rede.
            return
        if inicial:
            self.sid_principal = sid
            anexar = super()._anexar
            def principal_contido(_):
                if info["targetId"] in self.alvos_destruidos:
                    return
                self.alvos_contidos.add(info["targetId"])
                self.alvos_sem_contencao.discard(info["targetId"])
                anexar(p)
            # A sequência herdada retoma a page inicial. No ativo, Fetch deve
            # estar confirmado antes dessa sequência, desde o about:blank.
            return self._comando_contencao("Fetch.enable", {
                "patterns": [{"urlPattern": "*", "requestStage": "Request"}], "handleAuthRequests": False,
            }, sid=sid, retorno=principal_contido)
        # Nenhuma sessão secundária é retomada. Mesmo Fetch disponível não
        # justifica executar esse alvo: o único produto são bytes do documento.
        self._reter(2048)
        self.alvos[sid] = Alvo(info["targetId"], info["type"], info.get("subtype"))
        self.alvos_secundarios[sid] = info["targetId"]
        def contido(_):
            if info["targetId"] in self.alvos_destruidos:
                return
            self.alvos_contidos.add(info["targetId"])
            self._fechar_secundario(sid, "ALVO_SECUNDARIO_FECHADO")
        self._comando_contencao("Fetch.enable", {
            "patterns": [{"urlPattern": "*", "requestStage": "Request"}], "handleAuthRequests": False,
        }, sid=sid, retorno=contido)

    def _padrao_fetch(self):
        # CDP usa glob, não regex: até os metacaracteres da URL são literais.
        url = self.url_navegacao
        for char in ("\\", "*", "?"):
            url = url.replace(char, "\\" + char)
        return {"patterns": [{"urlPattern": "*", "requestStage": "Request"},
                             {"urlPattern": url, "resourceType": "Document", "requestStage": "Response"}],
                "handleAuthRequests": False}

    def comando(self, metodo, params=None, sid=None, retorno=None):
        if self._contencao == (metodo, params, sid):
            # Capacidade interna de uma única chamada; nenhum comando livre ou
            # override alcança uma sessão secundária nem Target.closeTarget.
            self._contencao = None
            self._reter(4096)
            self.numero += 1
            self.pendentes[self.numero] = (metodo, sid, retorno)
            obj = {"id": self.numero, "method": metodo, "params": params}
            if sid is not None:
                obj["sessionId"] = sid
            self.canal.enviar(obj)
            return
        if metodo == "Target.setAutoAttach":
            if params != {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True} or sid is not None:
                raise a.RecusaSessao("PARAMETROS_CDP_RECUSADOS")
            def enviar():
                self.autoattach_enviado = True
                super(AdaptadorNavegador, self).comando(metodo, params, sid, retorno)
            # Snapshot anterior ao envio: não inferir preexistência do ACK.
            return self._listar_alvos(enviar)
        if metodo == "Runtime.runIfWaitingForDebugger" and sid in self.alvos_secundarios:
            raise a.RecusaSessao("ALVO_NAVEGADOR_RECUSADO")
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
                  "Fetch.enable", "Fetch.getResponseBody", "Fetch.continueResponse",
                  "Fetch.continueRequest", "Fetch.failRequest", "Emulation.setScriptExecutionDisabled"}
        if metodo not in ativos:
            return super().comando(metodo, params, sid, retorno)
        if sid not in self.alvos or self.alvos[sid].tipo != "page" or not self.ua:
            raise a.RecusaSessao("ALVO_NAVEGADOR_RECUSADO")
        if metodo == "Page.navigate":
            if params != {"url": self.url_navegacao}:
                raise a.RecusaSessao("URL_NAVEGADOR_RECUSADA")
            validar_url(params["url"], robots=True)
            if sid != self.sid_navegacao or not self.scripts_desabilitados:
                raise a.RecusaSessao("SCRIPTS_NAVEGADOR_SEM_PROVA")
            if not self._barreira_alvos():
                raise a.RecusaSessao("ALVO_NAVEGADOR_SEM_CONTENCAO")
        elif metodo == "Emulation.setScriptExecutionDisabled":
            if sid != self.sid_navegacao or params != {"value": True}:
                raise a.RecusaSessao("SCRIPTS_NAVEGADOR_RECUSADOS")
            callback = retorno
            def scripts_desabilitados(r):
                self.scripts_desabilitados = True
                if callback:
                    callback(r)
            retorno = scripts_desabilitados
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
            elif metodo in {"Fetch.continueRequest", "Fetch.failRequest"}:
                # Só a decisão síncrona do Request pausado pode emitir ou vetar;
                # não há override de URL, método, cabeçalhos ou corpo.
                if self.decisao_pedido != (metodo, params):
                    raise a.RecusaSessao("PARAMETROS_FETCH_NAVEGADOR_RECUSADOS")
                self.decisao_pedido = None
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
        if metodo == "Page.navigate":
            # Marco conservador imediatamente antes da escrita, não no ACK.
            if self.principal_sem_pausa == sid:
                self.principal_inicial_contido = True
            self.navegacao_enviada_em = self.relogio()
        self.canal.enviar({"id": self.numero, "method": metodo, "params": params, "sessionId": sid})

    def abrir_navegacao(self, url, sid):
        validar_url(url, robots=True)
        self.url_navegacao, self.sid_navegacao = url, sid
        self.documentos = 0
        self.carregada = False
        self.resposta_fetch = None
        self.prova_fetch = {}
        self.cookies_extra = {}
        self.contagens_cookies_extra = {}
        self.codificados_fetch = 0
        self.pedido_principal_emitido = False
        self.decisao_pedido = None
        self.network_id_principal = None
        self.pedido_confirmado = False
        self.rid_documento = None
        self.resposta_sem_decisao = False
        self.scripts_desabilitados = False

    def _pausar_pedido(self, sid, p):
        if sid in self.alvos_secundarios or sid in self.sessoes_componentes:
            rid = p.get("networkId")
            if rid is not None:
                if not self.id_valido(rid) or (sid, rid) in self.pedidos_decididos:
                    raise a.RecusaSessao("CORRELACAO_PEDIDO_NAVEGADOR_INVALIDA")
                self._reter(512)
                self.pedidos_decididos[sid, rid] = "Fetch.failRequest"
            return self._comando_contencao("Fetch.failRequest", {
                "requestId": p["requestId"], "errorReason": "BlockedByClient"}, sid=sid)
        if sid != self.sid_navegacao or sid not in self.alvos or not self.url_navegacao:
            raise a.RecusaSessao("ALVO_FETCH_NAVEGADOR_RECUSADO")
        principal = (
            not self.pedido_principal_emitido
            and p.get("resourceType") == "Document"
            and p.get("frameId") == self.alvos[sid].raiz
            and p.get("request", {}).get("url") == self.url_navegacao
            and p.get("request", {}).get("method") == "GET"
            and "redirectedRequestId" not in p
        )
        # A captura usa o corpo de rede, não o DOM. Nenhum subrecurso é
        # necessário, inclusive o script do WAF. Bloqueio anterior à emissão
        # cobre qualquer tipo/origem, mesmo sem robots conhecido nessa origem.
        params = {"requestId": p["requestId"]}
        network_id = p.get("networkId")
        if network_id is not None:
            if not self.id_valido(network_id) or (sid, network_id) in self.pedidos_decididos:
                raise a.RecusaSessao("CORRELACAO_PEDIDO_NAVEGADOR_INVALIDA")
            self._reter(512)
        if principal:
            self.pedido_principal_emitido = True
            self.network_id_principal = network_id
            metodo = "Fetch.continueRequest"
        else:
            metodo = "Fetch.failRequest"
            params["errorReason"] = "BlockedByClient"
        if network_id is not None:
            self.pedidos_decididos[sid, network_id] = metodo
        self.decisao_pedido = (metodo, params)
        try:
            self.comando(metodo, params, sid=sid,
                         retorno=(lambda _: setattr(self, "pedido_confirmado", True)) if principal else None)
        finally:
            self.decisao_pedido = None

    def _conferir_fetch(self):
        f = self.resposta_fetch
        if f is None:
            return
        if any(status != f.status for nome, status in self.prova_fetch.items() if nome != "headers") or (
            "headers" in self.prova_fetch and self.prova_fetch["headers"] != f.headers_hash
        ) or (
            "headers" in self.prova_fetch
            and any(self.cookies_extra.get(nome) != valor for nome, valor in f.cookies_hash.items())
        ):
            raise a.RecusaSessao("RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE")

    def _pausar_resposta(self, sid, p):
        self._conferir_decisao_resposta(sid, p.get("networkId"))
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
        headers_hash, cookies_hash, _ = _prova_headers_fetch((h["name"], h["value"]) for h in p["responseHeaders"])
        self._reter(1024)
        f = self.resposta_fetch = _RespostaFetch(curso.chave, p["requestId"], p["responseStatusCode"], headers_hash, cookies_hash)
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

    def _conferir_decisao_resposta(self, sid, rid):
        decisao = self.pedidos_decididos.get((sid, rid))
        if decisao == "Fetch.continueRequest":
            curso = self.pedidos.get((sid, rid))
            if curso is None:
                motivo = "EVENTO_NAVEGADOR_SEM_CAPTURA_ELEGIVEL"
                self._recusar(self.url_navegacao or "", "RespostaInvalida", motivo)
                raise a.RecusaSessao(motivo)
            # Um curso já recusado conserva seu motivo específico na sessão;
            # não substitui erro de TLS/headers por erro de elegibilidade.
            return
        motivo = "RESPOSTA_DE_PEDIDO_VETADO" if decisao == "Fetch.failRequest" else "RESPOSTA_ANTES_DA_DECISAO"
        self.resposta_sem_decisao = True
        self._recusar(self.url_navegacao or "", "RespostaInvalida", motivo)
        raise a.RecusaSessao(motivo)

    def _processar(self, obj):
        metodo, p = obj.get("method"), obj.get("params", {})
        sid = obj.get("sessionId")
        if self.principal_sem_pausa is not None and not self.principal_inicial_contido:
            # Network.policyUpdated sem parâmetros é a notificação que o próprio
            # Network.enable provoca: não identifica pedido nem resposta de rede.
            if (isinstance(metodo, str) and metodo.startswith(("Network.", "Fetch."))
                    and not (metodo == "Network.policyUpdated" and p == {})
                    and sid == self.principal_sem_pausa and not self._principal_sem_pausa_contido()):
                self.alvos_rede_sem_contencao.add(self.pagina_inicial_snapshot)
                self._recusar_sem_pausa()
            pendente = self.pendentes.get(obj.get("id"))
            if pendente and pendente[1] == self.principal_sem_pausa:
                if "error" in obj or self.motivos_recusas:
                    self._recusar_sem_pausa()
                self.controles_principal_confirmados.add(pendente[0])
        if (isinstance(metodo, str) and metodo.startswith("Network.")
                and sid in self.sessoes_sem_pausa and sid not in self.componentes_contidos):
            alvo = self.sessoes_sem_pausa[sid]
            if alvo not in self.alvos_rede_sem_contencao:
                self._reter(128)
                self.alvos_rede_sem_contencao.add(alvo)
            self._recusar_sem_pausa()
        # Antes de consultar alvos vivos ou a elegibilidade herdada: nem
        # destruição nem ausência de candidata apagam uma resposta proibida.
        if (isinstance(metodo, str) and metodo.startswith("Network.responseReceived")
                or metodo in {"Network.dataReceived", "Network.loadingFinished"}
                or metodo == "Fetch.requestPaused" and ("responseStatusCode" in p or "responseErrorReason" in p)):
            rid = p.get("networkId") if metodo == "Fetch.requestPaused" else p.get("requestId")
            # Sessões sem contenção conservam o motivo específico abaixo,
            # salvo quando já há prova explícita do veto desse pedido.
            if ((sid, rid) in self.pedidos_decididos or sid in {self.sid_principal, self.sid_navegacao}
                    or sid in self.componentes_contidos
                    or self.alvos_secundarios.get(sid) in self.alvos_contidos):
                self._conferir_decisao_resposta(sid, rid)
        if (isinstance(metodo, str) and metodo.startswith("Network.") and sid is not None
                and sid not in {self.sid_principal, self.sid_navegacao}
                and sid not in self.componentes_contidos
                and self.alvos_secundarios.get(sid) not in self.alvos_contidos):
            alvo = self.alvos_secundarios.get(sid)
            if alvo is not None and alvo not in self.alvos_rede_sem_contencao:
                self._reter(128)
                self.alvos_rede_sem_contencao.add(alvo)
            self._recusar(self.url_navegacao or "", "RespostaInvalida", "ALVO_SECUNDARIO_SEM_CONTENCAO")
            raise a.RecusaSessao("ALVO_SECUNDARIO_SEM_CONTENCAO")
        if metodo in {"Network.requestWillBeSent", "Network.requestWillBeSentExtraInfo", "Network.loadingFailed"}:
            rid = p.get("requestId")
            if not self.id_valido(sid) or not self.id_valido(rid):
                raise ValueError
            if (sid, rid) not in self.pedidos_observados:
                self._reter(512)
                self.pedidos_observados.add((sid, rid))
        if "error" in obj and "id" in obj:
            pendente = self.pendentes.get(obj["id"])
            if (pendente and pendente[0] in {"Fetch.enable", "Network.enable"}
                    and pendente[1] in self.sessoes_componentes):
                if pendente[1] in self.sessoes_sem_pausa:
                    self._recusar_sem_pausa()
                self._recusar(self.url_navegacao or "", "RespostaInvalida", "CONTROLE_COMPONENTE_INDISPONIVEL")
                raise a.RecusaSessao("CONTROLE_COMPONENTE_INDISPONIVEL")
            if pendente and pendente[0] == "Fetch.enable" and pendente[1] in self.alvos_secundarios:
                sid = pendente[1]
                # Fetch indisponível nunca leva a runIfWaitingForDebugger.
                self.pendentes[obj["id"]] = (pendente[0], sid, lambda _: self._fechar_secundario(sid, "FETCH_ALVO_INDISPONIVEL"))
                return super()._processar({"id": obj["id"], "result": {}})
        if metodo in {"Network.webSocketCreated", "Network.webSocketWillSendHandshakeRequest",
                      "Network.webSocketHandshakeResponseReceived"}:
            super()._processar(obj)
            self._recusar(self.url_navegacao or "", "RespostaInvalida", "WEBSOCKET_NAVEGADOR")
            raise a.RecusaSessao("WEBSOCKET_NAVEGADOR")
        if self.diagnostico and obj.get("sessionId") == self.sid_navegacao and self.url_navegacao:
            rid = p.get("networkId") if metodo == "Fetch.requestPaused" else p.get("requestId")
            curso = self.pedidos.get((self.sid_navegacao, rid))
            if metodo in {
                "Network.requestWillBeSent", "Network.requestWillBeSentExtraInfo", "Network.responseReceived",
                "Network.responseReceivedExtraInfo", "Network.responseReceivedEarlyHints", "Network.dataReceived",
                "Network.loadingFinished", "Network.loadingFailed", "Fetch.requestPaused",
            }:
                principal = curso is not None or (
                    metodo == "Network.requestWillBeSent" and p.get("type") == "Document"
                    and self.sid_navegacao in self.alvos and p.get("frameId") == self.alvos[self.sid_navegacao].raiz)
                url_diagnostico = curso.url if curso is not None else self.url_navegacao
                self.diagnostico.registrar(obj, "robots" if urlsplit(url_diagnostico).path == "/robots.txt" else "documento",
                                           principal=principal)
        if obj.get("method") == "Fetch.requestPaused":
            super()._processar(obj)  # Ambiente, prazo, canal e gramática dos IDs.
            if sid in self.alvos_secundarios or sid in self.sessoes_componentes:
                if "responseStatusCode" in p or "responseErrorReason" in p:
                    self._recusar(self.url_navegacao or "", "RespostaInvalida", "RESPOSTA_ANTES_DA_DECISAO")
                    raise a.RecusaSessao("RESPOSTA_ANTES_DA_DECISAO")
                return self._pausar_pedido(obj.get("sessionId"), p)
            if "responseStatusCode" not in p and "responseErrorReason" not in p:
                return self._pausar_pedido(obj.get("sessionId"), p)
            return self._pausar_resposta(obj.get("sessionId"), obj.get("params", {}))
        if self.url_navegacao and metodo == "Network.requestWillBeSent" and p.get("type") == "Document" and sid != self.sid_navegacao and sid not in self.sessoes_componentes:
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
                self.rid_documento = p["requestId"]
                if self.pedido_principal_emitido and self.network_id_principal is None:
                    # Sem networkId só a ordem observada prova a decisão.
                    self.network_id_principal = self.rid_documento
                    self.pedidos_decididos.setdefault((sid, self.rid_documento), "Fetch.continueRequest")
            if metodo == "Network.responseReceived" and p.get("requestId") == self.rid_documento:
                if not self.pedido_principal_emitido:
                    self.resposta_sem_decisao = True
            if metodo == "Network.loadingFailed" and (self.sid_navegacao, p.get("requestId")) in self.pedidos:
                raise a.RecusaSessao(_falha_rede(p.get("errorText")))
        resultado = super()._processar(obj)
        if metodo == "Target.targetCreated":
            self._observar_alvo(p["targetInfo"], metodo)
            self._contar_alvo(p["targetInfo"])
            if self.autoattach_aguardando_pagina is not None and p["targetInfo"]["type"] == "page":
                retorno, self.autoattach_aguardando_pagina = self.autoattach_aguardando_pagina, None
                self._listar_alvos(retorno)
        elif metodo == "Target.targetInfoChanged":
            info = p["targetInfo"]
            if info["targetId"] in self.sessoes_sem_pausa.values() and not self._candidato_sem_pausa(info):
                self._recusar_sem_pausa()
            if info["url"].startswith("chrome-extension://"):
                self._contar_alvo(info)
        elif metodo == "Target.targetDestroyed":
            self._reter(128)
            self.alvos_destruidos.add(p["targetId"])
            self.componentes_encerrados.update(
                s for s, alvo in self.sessoes_componentes.items() if alvo == p["targetId"])
        elif metodo == "Target.detachedFromTarget" and p["sessionId"] in self.sessoes_componentes:
            self.componentes_encerrados.add(p["sessionId"])
        return resultado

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
            headers_hash, self.cookies_extra, self.contagens_cookies_extra = _prova_headers_fetch(dados["headers"].items())
            self.prova_fetch["headers"] = headers_hash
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
        self._conferir_componentes()
        cursos = [c for c in self.pedidos.values() if c.url == self.url_navegacao]
        if self.documentos != 1:
            raise a.RecusaSessao("DOCUMENTO_NAVEGADOR_AUSENTE")
        if self.motivos_recusas:
            raise a.RecusaSessao(self.motivos_recusas[-1][1])
        if not self._principal_sem_pausa_contido():
            self._recusar_sem_pausa()
        if self.sessoes_sem_pausa.keys() - self.componentes_contidos:
            self._recusar_sem_pausa()
        if (self.alvos_sem_contencao or self.criados.keys() - self.alvos_contidos
                or self.alvos_observados - self.alvos_contidos
                or self.sessoes_componentes.keys()
                - self.componentes_encerrados - self.componentes_retomados):
            raise a.RecusaSessao("ALVO_NAVEGADOR_SEM_CONTENCAO")
        if (
            not self.pedido_principal_emitido or not self.pedido_confirmado
            or self.network_id_principal != self.rid_documento or self.resposta_sem_decisao
            or self.pedidos_observados - self.pedidos_decididos.keys()
        ):
            raise a.RecusaSessao("PEDIDO_NAVEGADOR_SEM_DECISAO")
        if len(cursos) != 1 or cursos[0].admitida is None or cursos[0].chave not in self.cabecalhos_conferidos:
            raise a.RecusaSessao("PROVA_NAVEGADOR_INCOMPLETA")
        c = cursos[0].admitida
        if c.resposta.body and c.resposta.mime in {"text/html", "application/xhtml+xml"}:
            from freoa_verifica.texto_resposta import texto_do_response
            reserva = len(c.resposta.body) * 8 + 8192
            retido = 0
            try:
                self.sessao.reservar(reserva)
                retido = reserva
                texto = texto_do_response(c.resposta)
                if re.search(
                    r"<meta\b[^>]{0,4096}\bhttp-equiv\s*=\s*(?:\"\s*refresh\s*\"|'\s*refresh\s*'|refresh)(?=\s|/|>)",
                    texto, re.I,
                ):
                    raise a.RecusaSessao("PAGINA_INTERMEDIARIA_NAVEGADOR")
            except t.TransportError as exc:
                codigo = str(exc)
                if re.fullmatch(r"[A-Z][A-Z0-9_]{0,95}", codigo) is None:
                    codigo = "INTERPRETACAO_ASSISTIDA_INVALIDA"
                raise a.RecusaSessao(codigo) from None
            finally:
                self.sessao.liberar(retido)
        recibo = {
            "procedencia": "navegador_automatizado", "modalidade_acesso": "navegador_automatizado",
            "sessao_id": c.sessao_id, "obtencao_id": c.obtencao_id,
            "navegador": c.navegador, "user_agent": self.ua,
            "cabecalhos": {"Accept-Language": ACCEPT_LANGUAGE}, "documentos": 1,
            "url": c.resposta.final_url, "sha256": c.resposta.sha256, "status": c.resposta.status,
            "protocolo": c.protocolo, "ip_remoto": c.ip_remoto,
            "emissor_certificado": c.emissor_certificado,
            "content_encoding": c.content_encoding, "encoded_data_length": c.encoded_data_length,
            "contagens_cookies_extra_info": dict(self.contagens_cookies_extra),
            "alvos_novos": dict(self.alvos_novos), "contencoes_alvos": dict(self.contencoes_alvos),
            "alvos_sem_contencao": len(self.alvos_sem_contencao),
            "componentes_admitidos": len(self.alvos_extensoes),
            "argumentos_lancamento": list(self.argumentos_lancamento),
        }
        if c.resposta.status == 404 and urlsplit(self.url_navegacao).path == "/robots.txt":
            recibo["corpo_descartado"] = True
        return replace(c.resposta, navegador_automatizado=recibo, padrao_da_fonte="planalto")

    def aguardar(self, condicao, prazo):
        while not condicao():
            if self.relogio() >= prazo:
                if not self._principal_sem_pausa_contido():
                    self._recusar_sem_pausa()
                if self.sessoes_sem_pausa.keys() - self.componentes_contidos:
                    self._recusar_sem_pausa()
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
        self.componentes_admitidos = componentes_admitidos(self.vigia.perfil, self.vigia.navegador)
        self._conferir_componentes()
        self.abrir_navegacao(url, sid)
        pronto = []
        self.comando("Network.setUserAgentOverride", {"userAgent": self.ua}, sid=sid,
                     retorno=lambda _: pronto.append("ua"))
        self.comando("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": ACCEPT_LANGUAGE}}, sid=sid,
                     retorno=lambda _: pronto.append("headers"))
        self.comando("Fetch.enable", self._padrao_fetch(), sid=sid, retorno=lambda _: pronto.append("fetch"))
        self.comando("Emulation.setScriptExecutionDisabled", {"value": True}, sid=sid,
                     retorno=lambda _: pronto.append("scripts"))
        TAXA.aguardar(url)
        self._listar_alvos(lambda: pronto.append("alvos"))
        self.aguardar(lambda: len(pronto) == 5 and self._barreira_alvos(), prazo)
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
        encerramento = None
        def limpar_perfil():
            if encerramento is None:
                a.limpar_diretorio(path, raiz)
            else:
                encerramento.limpar(path, raiz)
        limpeza.callback(limpar_perfil)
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
        proc, leitura, escrita = a.lancar_pipe(exe, path, "about:blank", automatizado=True, url_declarada=url)
        encerramento = EncerramentoAtivo(proc)
        if os.environ.get("FV_0098_DIAGNOSTICO_CDP") == "1":
            encerramento.diagnostico = DiagnosticoCDP(home / (path.name + "-cdp.jsonl"), sessao)
        recursos = ExitStack()
        limpeza.callback(recursos.close)
        # Registra imediatamente: falha ao construir canal/adaptador também mata o Job.
        limpeza.callback(encerramento.fechar)
        recursos.callback(leitura.close)
        recursos.callback(escrita.close)
        canal = CanalPipe(leitura, escrita, sessao)
        ad = AdaptadorNavegador(perfil, sessao, canal, vigia)
        encerramento.gracioso = lambda: encerramento.pedir_fechamento(ad, escrita)
        ad.argumentos_lancamento = list(getattr(proc, "args", a.argumentos(
            exe, path, "about:blank", automatizado=True, url_declarada=url)))
        if encerramento.diagnostico:
            ad.diagnostico = encerramento.diagnostico
            recursos.callback(ad.diagnostico.fechar)
        # Fechar o processo antes de fechar o pipe e apagar o perfil.
        recursos.callback(ad.descartar)
        recursos.callback(canal.fechar)
        canal.iniciar()
        ad.iniciar()
        robots_url = f"https://{urlsplit(url).hostname}/robots.txt"
        robots = ad.navegar(robots_url)
        if robots.status != 404:
            try:
                from freoa_verifica.texto_resposta import interpretar
                # RFC 9309: robots é UTF-8; a interpretação única trata o BOM.
                decisao = interpretar(robots.body, "text/plain; charset=utf-8")
                if decisao.codificacao not in {"utf-8", "utf-8-sig"}:
                    raise a.RecusaSessao("ROBOTS_NAVEGADOR_INVALIDO")
                texto = decisao.texto
            except t.RespostaInvalida:
                raise a.RecusaSessao("ROBOTS_NAVEGADOR_INVALIDO") from None
            if robots.mime != "text/plain" or not robots_permite(texto, url):
                raise a.RecusaSessao("ROBOTS_NAVEGADOR_VEDA")
        if url == robots_url:
            resposta = robots
        else:
            # O recibo do arquivo administrativo é preservado; não vira documento jurídico.
            ad.perfil = perfil_para(url)
            sessao.perfil = ad.perfil.porta
            resposta = ad.navegar(url)
            recibo = {**resposta.navegador_automatizado, "robots": robots.navegador_automatizado}
            resposta = replace(resposta, navegador_automatizado=recibo)
    if encerramento.limpeza_pendente:
        resposta = replace(resposta, navegador_automatizado={
            **resposta.navegador_automatizado, "avisos": ["LIMPEZA_ASSISTIDA_PENDENTE"]})
    return resposta
