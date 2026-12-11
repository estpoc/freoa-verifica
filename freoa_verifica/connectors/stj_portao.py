"""Portão da captura do portal de dados abertos do STJ (decisão 0106 e orçamento do projeto).

Mesmo núcleo do portão da Câmara (`camara_portao.Portao`): robots lido e guardado no estado local, caminho decidido pela
política antes da rede, intervalo mínimo de 10 s por host (ou o `Crawl-Delay`, se maior) medido por marca persistida e
serializado por trava de arquivo entre processos, nenhum redirecionamento e nenhuma repetição. Acrescenta:

- a trava de arquivo do host fica tomada durante o pedido INTEIRO: sob ela o estado é relido, o pedido é recusado se o estado
  é inválido ou o teto do dia esgotou, espera-se o intervalo contado do FIM do último pedido, grava-se "pedido em curso"
  (início e tempo-limite), envia-se e grava-se o fim. Pedido sem fim gravado (disco ou processo morto) conta como terminado
  só no início mais o tempo-limite (conservador);
- o teto diário de 8.000 pedidos por dia civil de America/Sao_Paulo, persistente e somado entre processos. O débito é de
  cada chamada REAL ao transporte (o do `robots.txt` também), no dia civil em que ela sai; recusa antes do transporte não
  debita. Um pedido que atravessa a meia-noite pode deixar, no máximo, 1 pedido por host além do teto do dia seguinte (risco residual
  declarado). Relógio que recuou e estado ilegível ou com chave duplicada recusam: nunca zeram o contador;
- cada captura roda com guarda de execução própria e faz um pedido de conteúdo: nenhuma resposta guardada dispensa
  reserva, espera ou débito.

O portão só admite os hosts e os prefixos de caminho do plano de captura (mais `/robots.txt`), com o corpo, o tempo-limite
e os tipos de mídia que o plano declara (padrão do instrumento, 10 MiB e 60 s, quando o plano não declara).
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.camara_estado import (
    Estado, EstadoIndisponivel, _de_iso, _invalido, _json_de, _numero, iso)
from freoa_verifica.connectors.camara_portao import Portao
from freoa_verifica.limites import restante
from freoa_verifica.texto_resposta import texto_da_resposta
from freoa_verifica.transport import RespostaInvalida

TETO_DIARIO = 8000
INTERVALO_MINIMO_S = 10.0
MAX_BYTES_PADRAO = 10 * 1024 * 1024
_TZ = ZoneInfo("America/Sao_Paulo")
_ORCAMENTO = "orcamento-diario.json"
_TRAVA_ORCAMENTO = "orcamento"  # nome da trava de arquivo do contador (nunca é host real)
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")
_AUSENTE = object()  # padrão de leitura: nenhum JSON reproduz este objeto (nem `{"__ausente__": true}`)
_LIMITE_PADRAO_S = 60.0
_MOTIVOS_LOCAIS = frozenset({"teto_diario", "relogio_recuou"})


def _sem_duplicata(pares):
    chaves = [k for k, _ in pares]
    if len(chaves) != len(set(chaves)):
        raise ValueError("chave_duplicada")
    return dict(pares)


class EstadoStj(Estado):
    """Estado do portal do STJ: o da rota Câmara (robots, ritmo, bloqueios) mais o contador diário de pedidos."""

    def _ler_ou_ausente(self, nome: str):
        if self.home is None:
            return self._memoria.get(nome, _AUSENTE)
        dados = _json_de(self.pasta / nome, _AUSENTE)
        if dados is not _AUSENTE:  # chave duplicada esconderia a primeira ocorrência (ex.: `usados` 8000 e depois 0)
            try:
                json.loads(texto_da_resposta((self.pasta / nome).read_bytes(), "application/json; charset=utf-8"),
                           object_pairs_hook=_sem_duplicata)
            except (ValueError, OSError, RespostaInvalida) as exc:
                raise EstadoIndisponivel(f"estado_invalido:{nome}") from exc
        return dados

    def ritmo(self, host: str):
        """`None` só se o arquivo não existe; senão `(civil, mono, limite_s)`, com `limite_s` None quando o fim foi gravado
        e o tempo-limite do pedido em curso quando não foi. `null`, forma errada ou valor inválido são estado ilegível."""
        dados = self._ler_ou_ausente(f"ritmo-{host}.json")
        if dados is _AUSENTE:
            return None
        if not isinstance(dados, dict) or set(dados) not in ({"inicio", "mono"}, {"inicio", "mono", "em_curso", "limite_s"}):
            _invalido("ritmo")
        limite = None
        if "em_curso" in dados:
            if dados["em_curso"] is not True:
                _invalido("ritmo")
            limite = _numero(dados["limite_s"], minimo=1.0)
        return _de_iso(dados["inicio"]), _numero(dados["mono"], minimo=-math.inf), limite

    def ultimo_inicio(self, host: str):
        marca = self.ritmo(host)
        return None if marca is None else marca[:2]

    def marcar_em_curso(self, host: str, instante, mono: float, limite_s: float) -> None:
        self._gravar(f"ritmo-{host}.json", {"inicio": iso(instante), "mono": mono, "em_curso": True, "limite_s": limite_s})

    def checar_teto(self, dia: str, teto: int) -> None:
        """Recusa, antes de esperar, se o estado é inválido, o relógio recuou ou o teto do dia esgotou."""
        gravado = self._lido(teto)
        if gravado is None:
            return
        if gravado["dia"] > dia:
            raise Unavailable("relogio_recuou", evidencia={"dia_gravado": gravado["dia"], "dia": dia})
        if gravado["dia"] == dia and gravado["usados"] >= teto:
            raise Unavailable("teto_diario", evidencia={"limite": teto, "dia": dia})

    def _lido(self, teto: int) -> dict | None:
        dados = self._ler_ou_ausente(_ORCAMENTO)
        if dados is _AUSENTE:
            return None
        if (not isinstance(dados, dict) or set(dados) != {"dia", "usados"} or not isinstance(dados["dia"], str)
                or not _DIA.fullmatch(dados["dia"]) or not isinstance(dados["usados"], int)
                or isinstance(dados["usados"], bool) or not 0 <= dados["usados"] <= teto):
            raise EstadoIndisponivel("estado_invalido:orcamento_diario")
        try:
            date.fromisoformat(dados["dia"])
        except ValueError as exc:
            raise EstadoIndisponivel("estado_invalido:orcamento_diario") from exc
        return dados

    def usados_no_dia(self, dia: str, teto: int) -> int:
        dados = self._lido(teto)
        return dados["usados"] if dados is not None and dados["dia"] == dia else 0

    def gastar(self, dia: str, teto: int) -> bool:
        """Reserva uma vaga no `dia` (o do envio); `False` se o teto do dia já foi atingido. Atômico entre processos.

        Dia gravado POSTERIOR ao de hoje (relógio recuou) recusa; dia gravado anterior começa a contar de zero."""
        with self.trava_do_host(_TRAVA_ORCAMENTO):
            gravado = self._lido(teto)
            if gravado is not None and gravado["dia"] > dia:
                raise Unavailable("relogio_recuou", evidencia={"dia_gravado": gravado["dia"], "dia": dia})
            usados = gravado["usados"] if gravado is not None and gravado["dia"] == dia else 0
            if usados >= teto:
                return False
            self._gravar(_ORCAMENTO, {"dia": dia, "usados": usados + 1})
            return True

    def estornar(self, dia: str, teto: int) -> None:
        """Devolve a vaga debitada no `dia` por uma chamada que não chegou ao transporte; outro dia gravado não é tocado."""
        with self.trava_do_host(_TRAVA_ORCAMENTO):
            gravado = self._lido(teto)
            if gravado is not None and gravado["dia"] == dia and gravado["usados"] > 0:
                self._gravar(_ORCAMENTO, {"dia": dia, "usados": gravado["usados"] - 1})


class StjPortao(Portao):
    """Portão do conector `stj`: hosts e caminhos fechados pelo plano, robots, 10 s por host e teto diário."""

    def __init__(self, transporte, *, home, hosts, caminhos, mimes, max_bytes=None, timeout=None, relogio=None,
                 teto_diario: int | None = None, intervalo_minimo: float = INTERVALO_MINIMO_S):
        self._caminhos = {h: tuple(caminhos[h]) for h in hosts}
        self._mimes_do_plano = frozenset(mimes)
        self._max_bytes = MAX_BYTES_PADRAO if max_bytes is None else max_bytes
        self._timeout = timeout
        self.teto_diario = TETO_DIARIO if teto_diario is None else teto_diario
        super().__init__(
            self._contado(transporte), estado=EstadoStj(home, hosts=frozenset(hosts), diretorio="stj_integras"), relogio=relogio,
            exigir_ativacao=False, hosts=frozenset(hosts),
            prefixos={h: ("/robots.txt",) for h in hosts},  # o do conteúdo vem da rota (`admitir`)
            intervalo_minimo=intervalo_minimo, instrumento=True)

    def obter(self, url):
        return super().obter(canonica(url))

    def admitir(self, url):
        p = urlsplit(url)
        if (p.scheme != "https" or p.netloc not in self.hosts or "#" in url or "\\" in url or p.username
                or p.password or p.port):
            raise Unavailable("url_nao_admitida")
        if p.path == "/robots.txt" and not p.query:
            return {"recurso": "robots", "mime": "text/plain", "prefixos": {p.netloc: ("/robots.txt",)}}
        # caixa do caminho como no planejamento do transporte (`_path_allowed` compara sem distinguir maiúsculas)
        if not any(p.path.lower().startswith(prefixo.lower()) for prefixo in self._caminhos[p.netloc]):
            raise Unavailable("url_nao_admitida")
        rota = {"recurso": "stj", "mime": sorted(self._mimes_do_plano)[0], "mimes": self._mimes_do_plano,
                "prefixos": {p.netloc: self._caminhos[p.netloc]},  # o pedido do conteúdo só enxerga o caminho do plano
                "max_bytes": self._max_bytes}
        if self._timeout is not None:
            rota["timeout"] = self._timeout
        return rota

    def _dia(self) -> str:
        return self.relogio.agora().astimezone(_TZ).date().isoformat()

    def _contado(self, transporte):
        """O débito é de cada chamada real ao transporte, no dia civil em que ela sai (sob a trava do host)."""
        def contado(url, **kw):
            if restante(kw.get("timeout", _LIMITE_PADRAO_S)) <= 0:  # prazo vencido: o transporte não seria chamado
                raise Unavailable("orcamento")
            dia = self._dia()
            # `relogio_recuou` (entre a pré-checagem e o débito) e `teto_diario` (corrida pela última vaga entre hosts) são
            # condições LOCAIS: saem com o próprio motivo e `_registrar_falha` não grava bloqueio da URL
            if not self.estado.gastar(dia, self.teto_diario):
                raise Unavailable("teto_diario", evidencia={"limite": self.teto_diario, "dia": dia})
            try:  # imediatamente antes de entregar ao transporte: o fim conservador (início + limite) cobre o transporte todo
                limite = max(_LIMITE_PADRAO_S, float(self._timeout or 0.0))
                self.estado.marcar_em_curso(urlsplit(url).netloc, self.relogio.agora(), self.relogio.monotonic(), limite)
            except BaseException:
                self.estado.estornar(dia, self.teto_diario)  # nada foi entregue ao transporte: a vaga volta
                raise
            return transporte(url, **kw)
        return contado

    def _registrar_falha(self, exc, url, host, recurso, classe=None):
        if exc.reason in _MOTIVOS_LOCAIS:  # nada da fonte: não bloqueia a URL nem o host
            return exc
        return super()._registrar_falha(exc, url, host, recurso, classe)

    def _em_cache(self, url) -> bool:
        return False  # a guarda é própria e de um pedido: nada dispensa reserva, espera ou débito

    def _referencia_do_ritmo(self, host):
        marca = self.estado.ritmo(host)
        if marca is None:
            return None
        civil, mono, limite = marca
        return civil, mono, float(limite or 0.0)  # sem fim gravado: terminou, no máximo, no tempo-limite

    def _esperar(self, host, intervalo) -> None:
        self.estado.checar_teto(self._dia(), self.teto_diario)  # relê o estado sob a trava, antes de qualquer espera
        super()._esperar(host, intervalo)

    def _marcar_inicio(self, host) -> None:
        """A marca "em curso" é gravada em `_contado`, depois do débito e logo antes do transporte."""

    def _depois_do_pedido(self, host, tolerante: bool = False) -> None:
        """Grava o FIM do pedido: o intervalo seguinte conta daqui. Se a gravação falha, fica "em curso" (conservador)."""
        try:
            self.estado.marcar_inicio(host, self.relogio.agora(), self.relogio.monotonic())
        except (EstadoIndisponivel, OSError):
            if not tolerante:
                raise


def canonica(url: str) -> str:
    """Mesma forma que o planejamento aceita: host em minúsculas e porta 443 explícita equivalem à URL sem porta."""
    try:
        p = urlsplit(url)
        host, porta = (p.hostname or "").rstrip("."), p.port
    except ValueError:
        return url
    if p.scheme != "https" or not host or p.username or p.password or porta not in (None, 443) or "#" in url:
        return url
    return p._replace(netloc=host.lower()).geturl()


__all__ = ["StjPortao", "canonica", "EstadoStj", "TETO_DIARIO", "INTERVALO_MINIMO_S", "MAX_BYTES_PADRAO"]
