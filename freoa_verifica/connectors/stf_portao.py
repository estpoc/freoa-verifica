"""Portão da API de jurisprudência do STF (decisão XXXX): rota desligada, teto diário, intervalo e bloqueio persistentes.

Tudo o que recusa sai ANTES da rede, como `Unavailable` de motivo estável:

- `stf_api_coleta_desligada`: a rota ainda não foi qualificada (decisão 0107). `ROTA_QUALIFICADA` é `False` e só passa a `True` neste arquivo,
  no mesmo commit que grava a decisão de qualificação; nenhum caminho de produção, variável de ambiente ou argumento a liga (testes a ligam
  por `monkeypatch`).
- `stf_api_robots_sem_portao`: rota ligada sem portão de robots conectado (`PORTAO_ROBOTS`); o robots do host serve o HTML da aplicação, então ligar a rota exige antes decisão sobre robots. Conectado, o portão é consultado em `PortaoApi.pedido`, sob a trava, depois de reler bloqueio e teto e antes do débito (só o retorno `True` autoriza. Qualquer outro retorno gera `stf_api_robots_vetado`. Se o portão levantar `Unavailable`, seu motivo é preservado).
- `stf_api_host_bloqueado`: o cabeçalho da AWS, uma resposta que não é envelope legível ou a recusa do identificador já parou o host; o bloqueio vale entre janelas e processos até
  alguém removê-lo (`liberar_bloqueio`, só a chave `bloqueio`: o contador do dia e o último envio ficam) depois de decisão (decisão 0097).
- `stf_api_teto_diario`: 10.000 pedidos por dia UTC, somados entre janelas e processos DO MESMO `FV_HOME` (home distintos têm cotas distintas:
  limite declarado na decisão). O dia que se debita é o em que o envio COMEÇA. Relógio que volta (dia atual anterior ao gravado) ou `dia` inválido é estado
  inválido: nunca reabre o teto.
- Intervalo de 5 s entre pedidos, entre processos, contado do FIM do último: a trava de arquivo fica tomada durante o pedido INTEIRO (conferência,
  espera, envio, resposta e gravação do fim e do bloqueio). Dois processos nunca enviam juntos, e o bloqueio gravado por um vale para o
  próximo, que o relê sob a trava. Pedido pendente: junto do débito, antes do envio, grava-se um bloqueio de categoria `pendente`; ele só sai quando o resultado do pedido (o
  fim e, se houve desafio ou resposta ilegível, o bloqueio real, que o substitui) está gravado. FALHA FECHADA por PROVA POSITIVA (a categoria gravada sem resposta registrada é sempre `sem_resposta`: nas falhas sem resposta o portão a grava. Se o portão do pedido recebe `Unavailable`, preserva o motivo. Se recebe outra `Exception` durante o pedido já debitado, levanta `Unavailable("stf_api_excecao_inesperada")` com a original encadeada. A falha de gravação fica em nota. Só o caminho que terminaria com sucesso sem resposta registrada, como o 200 devolvido do cache, grava e levanta `stf_api_sem_resposta`): a marca só sai, e o host só fica livre, se neste pedido o transporte devolveu uma resposta HTTP (registrada por `registrar_resposta`) e ela é sucesso (200 lido) ou 4xx/5xx comum; qualquer outro desfecho (rede, prazo, fila vazia, redirecionamento, erro interno, `Unavailable` de qualquer texto, cache da guarda) grava o bloqueio `sem_resposta` antes de propagar; depois da gravação da marca `pendente`, `KeyboardInterrupt` e `SystemExit` deixam a marca. Processo que morre, ou gravação que falha, deixa a marca:
  o próximo pedido recusa sem rede (`stf_api_host_bloqueado`) até o operador reabrir com `liberar_bloqueio`, sem tocar no contador. Único risco
  residual: o débito é gravado no dia em que o envio COMEÇA; se a meia-noite UTC passar dentro do transporte, o dia seguinte pode ter até 1 pedido
  a mais que o teto.
- `stf_api_estado_indisponivel` / `stf_api_estado_invalido`: o estado não pôde ser lido, gravado ou travado; sem estado não há pedido.

O estado fica em `<home>/stf/api.json`, sob a trava de arquivo `<home>/stf/api.lock`.
"""

from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from freoa_verifica import trava
from freoa_verifica.connectors.base import CATEGORIAS_INDISPONIBILIDADE, Unavailable
from freoa_verifica.connectors.guarda import BLOQUEIAM_A_FONTE

HOST = "jurisprudencia.stf.jus.br"
ROTA_QUALIFICADA = False  # liga-se só com a decisão de qualificação (0107) gravada; ver o cabeçalho
# Portão de robots da API: hoje NÃO existe. O `robots.txt` de jurisprudencia.stf.jus.br serve o HTML da aplicação (não é um robots.txt), então ligar a
# rota exige antes uma decisão sobre robots e um portão conectado aqui (chamado antes de cada pedido; levanta `Unavailable` para recusar).
# Protocolo: chamável sem argumentos, que PERMITE o pedido SÓ devolvendo `True` (identidade: `is True`) e o VETA levantando `Unavailable`; qualquer outro
# retorno (`None`, `False`, `1`, texto, objeto) também veta: função defeituosa, sem `return`, nunca autoriza o POST.
PORTAO_ROBOTS: Callable[[], bool] | None = None
TETO_DIARIO = 10_000
INTERVALO_S = 5.0
TEMPO_LIMITE_PEDIDO_S = 120.0  # prazo de UM pedido à API (o mesmo de `stf.API_TIMEOUT_S`; um teste confere)
ESPERA_TRAVA_S = 300.0  # a trava fica tomada durante UM pedido inteiro (até o prazo da API) mais o intervalo
_FONTE = "jurisprudencia.stf.jus.br/api"
_SEM_RESPOSTA = "sem_resposta"  # categoria do bloqueio gravado quando o pedido termina SEM resposta HTTP lida e classificada (falha fechada)
_PENDENTE = "pendente"  # categoria da marca gravada junto do débito, até o resultado do pedido ser gravado
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")


def _hoje() -> str:  # trocável nos testes: o dia do teto é o dia UTC
    return datetime.now(timezone.utc).date().isoformat()


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _estado_indisponivel(motivo: str) -> Unavailable:
    return Unavailable(motivo, None, {"fonte": _FONTE})


def ligada() -> bool:
    return ROTA_QUALIFICADA is True


def exigir_ligada() -> None:
    """Rota qualificada E portão de robots conectado; sem um dos dois nada sai (antes da rede e antes de qualquer débito). A consulta ao portão em si
    é feita em `PortaoApi.pedido`, sob a trava, depois de reler bloqueio e teto."""
    if not ligada():
        raise Unavailable("stf_api_coleta_desligada", None, {"fonte": _FONTE})
    if not callable(PORTAO_ROBOTS):  # rota ligada sem robots: o robots do host serve o HTML da aplicação, logo a rota não pode sair sem decisão
        raise Unavailable("stf_api_robots_sem_portao", None, {"fonte": _FONTE})


def _consultar_robots() -> None:
    exigir_ligada()
    if PORTAO_ROBOTS() is not True:  # só o retorno explícito `True` permite; `None` (sem `return`) e qualquer outra coisa são veto
        raise Unavailable("stf_api_robots_vetado", None, {"fonte": _FONTE})


def livre_depois_de(exc: BaseException | None, status: int | None) -> bool:
    """PROVA POSITIVA de resposta: o host só fica livre se NESTA chamada o transporte de baixo nível devolveu uma resposta HTTP (`status`, registrado por
    `PortaoApi.registrar_resposta` no ponto em que ele retorna ou levanta a falha de status, antes de qualquer mapeamento). Com o registro valem as
    regras pelo STATUS (nunca pelo texto da exceção): sucesso = 200 devolvido e lido; 4xx e 5xx comuns (os que não bloqueiam) = só encerra a janela.
    Sem registro (falha de rede, DNS, prazo, fila vazia, redirecionamento, recusa de política, erro interno, falha copiada do cache da guarda,
    `Unavailable` de qualquer texto) ou com exceção que não seja `Unavailable`, o chamador bloqueia (`sem_resposta`)."""
    if status is None:
        return False
    if exc is None:
        return status == 200
    return isinstance(exc, Unavailable) and 400 <= status <= 599


def eh_host_da_api(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().rstrip(".") == HOST


class PortaoApi:
    """Teto diário e bloqueio do host, persistidos. Duas instâncias sobre o mesmo `home` somam no mesmo estado."""

    def __init__(self, home: Path | str | None = None) -> None:
        if home is None:
            from freoa_verifica.store.db import data_home
            home = data_home()
        self.pasta = Path(home) / "stf"
        self._preso = False  # dentro de `pedido` a trava já é nossa
        self._estado: dict[str, Any] | None = None
        self._status_resposta: int | None = None  # status da resposta HTTP que o transporte devolveu NESTE pedido (avisado por `ao_responder=` de `connector_fetch`)

    def registrar_resposta(self, status: Any) -> None:
        """Chamado por `ao_responder=` de `connector_fetch` (via `stf._registrar_resposta_da_api`) quando o transporte devolve uma resposta, ou levanta a falha de status de uma, neste pedido."""
        if type(status) is int:
            self._status_resposta = status

    # -- estado ------------------------------------------------------------------------------------------------------

    @contextmanager
    def _travado(self) -> Iterator[None]:
        if self._preso:
            yield
            return
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            fd = trava._abrir(self.pasta / "api.lock")
        except OSError as exc:
            raise _estado_indisponivel("stf_api_estado_indisponivel") from exc
        try:
            fim = time.monotonic() + ESPERA_TRAVA_S
            while not trava._travar(fd):
                if time.monotonic() > fim:
                    raise _estado_indisponivel("stf_api_estado_indisponivel")
                time.sleep(0.02)
            try:
                yield
            finally:
                trava._soltar(fd)
        finally:
            os.close(fd)

    def _ler(self) -> dict[str, Any]:
        try:
            bruto = (self.pasta / "api.json").read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"dia": None, "pedidos": 0, "ultimo_envio": None, "bloqueio": None}
        except UnicodeDecodeError:
            raise _estado_indisponivel("stf_api_estado_invalido") from None
        except OSError as exc:
            raise _estado_indisponivel("stf_api_estado_indisponivel") from exc
        try:
            estado = json.loads(bruto, object_pairs_hook=_sem_chave_repetida)
        except ValueError:
            raise _estado_indisponivel("stf_api_estado_invalido") from None
        if not isinstance(estado, dict) or set(estado) != {"dia", "pedidos", "ultimo_envio", "bloqueio"}:
            raise _estado_indisponivel("stf_api_estado_invalido")
        dia, pedidos, ultimo, bloqueio = estado["dia"], estado["pedidos"], estado["ultimo_envio"], estado["bloqueio"]
        dia_ok = (isinstance(dia, str) and _DIA.fullmatch(dia) is not None and _dia_valido(dia))
        if (not dia_ok or type(pedidos) is not int or pedidos < 0
                or not (ultimo is None or (type(ultimo) in (int, float) and ultimo == ultimo and ultimo >= 0))
                or not (bloqueio is None or isinstance(bloqueio, dict))
                or (pedidos > 0 and ultimo is None)):  # o código grava o instante junto do débito: pedidos sem instante é estado inconsistente
            raise _estado_indisponivel("stf_api_estado_invalido")
        return estado

    def _gravar(self, estado: dict[str, Any]) -> None:
        if estado["dia"] is None:  # estado novo (arquivo ausente) que só guarda o bloqueio: o contador é do dia de hoje, zerado
            estado = {**estado, "dia": _hoje(), "pedidos": 0}
        tmp = self.pasta / f"api.json.{os.getpid()}.tmp"
        try:
            tmp.write_text(json.dumps(estado, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.pasta / "api.json")
        except OSError as exc:
            raise _estado_indisponivel("stf_api_estado_indisponivel") from exc

    # -- regras ------------------------------------------------------------------------------------------------------

    @contextmanager
    def pedido(self, relogio: Callable[[], float], dormir: Callable[[float], None], intervalo: float = INTERVALO_S) -> Iterator["PortaoApi"]:
        """UM pedido à API, com a trava de arquivo tomada do começo ao fim: dois processos nunca enviam juntos e o bloqueio gravado por um
        vale para o próximo. Sob a trava: relê o estado, recusa se bloqueado, aplica o teto, espera o intervalo (contado do FIM do último
        pedido), debita no dia em que o envio começa (gravado imediatamente antes de entregar ao transporte) e deixa o pedido sair; ao terminar grava o fim do pedido e, se houve desafio, o bloqueio."""
        exigir_ligada()  # rota qualificada e portão de robots conectado: todo envio, da coleta ou da captura, passa por aqui
        with self._travado():
            self._preso = True
            try:
                estado = self._ler()
                if estado["bloqueio"] is not None:  # inclui o pedido pendente: sem resultado gravado, o host fica parado até o operador reabrir
                    gravada = estado["bloqueio"].get("categoria")  # só a categoria que a fonte provou é dita; pendente e sem_resposta são locais
                    raise Unavailable("stf_api_host_bloqueado", gravada if gravada in CATEGORIAS_INDISPONIBILIDADE else None,
                                      {"fonte": _FONTE, "bloqueio": estado["bloqueio"], "bloqueio_fonte": HOST})
                self._conferir_dia(estado)
                if estado["pedidos"] >= TETO_DIARIO:  # o teto recusa antes de qualquer espera
                    raise Unavailable("stf_api_teto_diario", None, {"fonte": _FONTE, "teto": TETO_DIARIO, "dia": estado["dia"]})
                try:
                    _consultar_robots()  # sob a trava, depois de reler bloqueio e teto e antes de esperar e debitar: host bloqueado ou teto esgotado nem consulta o portão
                except Unavailable:
                    raise  # veto ou recusa do próprio portão: preservado, não bloqueia o host
                except Exception as exc:
                    # Exceção inesperada do portão de robots: nada foi provado nem enviado. O host fica parado (categoria local `sem_resposta`, sem débito)
                    # e a falha sobe como `Unavailable` de motivo estável, com a original encadeada; o tipo vai nos detalhes, nunca o texto livre.
                    erro = Unavailable("stf_api_robots_excecao", None, {"fonte": _FONTE, "tipo": type(exc).__name__})
                    estado["bloqueio"] = {"motivo": erro.reason, "categoria": _SEM_RESPOSTA, "em": _agora()}
                    try:
                        self._gravar(estado)
                    except Exception as falha:  # noqa: BLE001 - o desfecho é o `Unavailable` acima
                        erro.add_note(f"falha ao gravar o bloqueio ({falha!r}); sem a marca o próximo pedido consulta o portão de novo")
                    raise erro from exc
                ultimo = estado["ultimo_envio"]
                if ultimo is not None:
                    agora = relogio()
                    if ultimo > agora + intervalo + TEMPO_LIMITE_PEDIDO_S:  # relógio voltou além do intervalo: o estado não é confiável
                        raise _estado_indisponivel("stf_api_estado_invalido")
                    falta = intervalo - (agora - ultimo)  # fim presumido no futuro: espera até ele + intervalo
                    if falta > 0:
                        dormir(falta)  # espera SOB a trava: ninguém envia entre a espera e o envio
                self._conferir_dia(estado)  # a espera pode ter passado da meia-noite UTC: o débito vai para o dia em que o envio começa
                if estado["pedidos"] >= TETO_DIARIO:
                    raise Unavailable("stf_api_teto_diario", None, {"fonte": _FONTE, "teto": TETO_DIARIO, "dia": estado["dia"]})
                estado["pedidos"] += 1
                # Marca "pendente" gravada junto do débito, ANTES do envio: ela só sai quando o resultado do pedido (fim e, se for o
                # caso, o bloqueio) está gravado. Processo que morre, ou gravação que falha, deixa a marca: o próximo pedido recusa sem rede.
                estado["ultimo_envio"] = relogio()
                estado["bloqueio"] = {"motivo": "stf_api_pedido_pendente", "categoria": _PENDENTE, "em": _agora()}
                self._gravar(estado)
                self._estado = estado
                self._status_resposta = None
                try:
                    yield self
                except BaseException as exc:
                    if isinstance(exc, Exception):
                        # Falha fechada por PROVA POSITIVA: o pendente só sai, e o host só fica livre, se o transporte devolveu uma resposta HTTP
                        # neste pedido e ela é do tipo que só encerra a janela (`livre_depois_de`). Qualquer outro desfecho grava `sem_resposta`
                        # ANTES de propagar. Falha ao gravar não mascara a exceção original (anotada nela); a marca pendente, já no disco,
                        # mantém o host parado.
                        try:
                            if isinstance(exc, Unavailable):
                                self.bloquear(exc)  # desafio provado / recusa do identificador: o bloqueio real
                            if not livre_depois_de(exc, self._status_resposta):
                                motivo = exc.reason if isinstance(exc, Unavailable) else f"stf_api_sem_resposta_{type(exc).__name__}"
                                self._gravar_bloqueio(motivo, _SEM_RESPOSTA)
                            self._marcar_fim(relogio, avisar=False)  # não esconde o desfecho do pedido
                        except Exception as falha:  # noqa: BLE001 - o desfecho original é o que sobe
                            exc.add_note(f"falha ao gravar o desfecho do pedido ({falha!r}); a marca pendente mantém o host parado")
                    # KeyboardInterrupt/SystemExit (BaseException) na thread chamadora: sem resultado gravado, a marca pendente FICA (o host também fica parado)
                    if isinstance(exc, Exception) and not isinstance(exc, Unavailable):
                        # Regra do guia: exceção inesperada bloqueia o host (acima) e VIRA `Unavailable` de motivo estável, com a original encadeada
                        # e só o tipo nos detalhes (o texto livre pode conter dados).
                        erro = Unavailable("stf_api_excecao_inesperada", None, {"fonte": _FONTE, "tipo": type(exc).__name__})
                        for nota in getattr(exc, "__notes__", ()):
                            erro.add_note(nota)
                        raise erro from exc
                    raise
                else:
                    if not livre_depois_de(None, self._status_resposta):
                        # Terminou "bem" sem resposta registrada neste pedido (ex.: sucesso devolvido do cache da guarda): sem prova este caminho NUNCA
                        # termina normalmente (ninguém grava corpo nem recibo de sucesso de um envio que não houve): bloqueia e levanta.
                        falha = Unavailable("stf_api_sem_resposta", None, {"fonte": _FONTE})
                        try:
                            self._gravar_bloqueio(falha.reason, _SEM_RESPOSTA)
                            self._marcar_fim(relogio, avisar=False)
                        except Exception as erro:  # noqa: BLE001 - a marca pendente já mantém o host parado
                            falha.add_note(f"falha ao gravar o desfecho do pedido ({erro!r}); a marca pendente mantém o host parado")
                        raise falha
                    self._marcar_fim(relogio, avisar=True)
            finally:
                self._preso, self._estado = False, None

    def _marcar_fim(self, relogio: Callable[[], float], *, avisar: bool) -> None:
        """O intervalo conta do FIM do pedido; gravar o fim tira a marca de pendente (a menos que o bloqueio real a tenha substituído). Falha aqui
        deixa a marca no disco, o host parado, e, se o pedido deu certo, é dita."""
        self._estado["ultimo_envio"] = relogio()
        if (self._estado["bloqueio"] or {}).get("categoria") == _PENDENTE:
            self._estado["bloqueio"] = None
        try:
            self._gravar(self._estado)
        except Unavailable:
            if avisar:
                raise

    @staticmethod
    def _conferir_dia(estado: dict[str, Any]) -> None:
        """Dia do teto: relógio que volta é estado inválido (nunca reabre o teto); dia novo zera o contador."""
        hoje = _hoje()
        if estado["dia"] is None:
            if estado["pedidos"] != 0:  # contador sem dia: o estado não diz a que dia pertence
                raise _estado_indisponivel("stf_api_estado_invalido")
        elif hoje < estado["dia"]:
            raise _estado_indisponivel("stf_api_estado_invalido")
        if estado["dia"] != hoje:
            estado["dia"], estado["pedidos"] = hoje, 0

    def bloquear(self, exc: Unavailable, *, forcar: bool = False) -> None:
        """Desafio de borda ou recusa do identificador: o host para, por escrito; o primeiro bloqueio é o que vale. Dentro de `pedido` usa o
        estado já preso; fora, toma a trava."""
        if exc.categoria not in BLOQUEIAM_A_FONTE and not forcar:  # `forcar`: o conector decidiu (resposta que não é envelope legível)
            return
        if self._preso and self._status_resposta is None:  # precedência única: sem resposta registrada NESTE pedido (ex.: recusa copiada do cache da guarda) a categoria é `sem_resposta`
            self._gravar_bloqueio(exc.reason, _SEM_RESPOSTA)
            return
        self._gravar_bloqueio(exc.reason, exc.categoria)

    def _gravar_bloqueio(self, motivo: str, categoria: str | None) -> None:
        with self._travado():
            estado = self._estado if self._preso else self._ler()
            if estado["bloqueio"] is None or estado["bloqueio"].get("categoria") == _PENDENTE:  # o real substitui o pendente
                estado["bloqueio"] = {"motivo": motivo, "categoria": categoria, "em": _agora()}
                self._gravar(estado)

    def liberar_bloqueio(self) -> None:
        """Depois de decisão do projeto: remove SÓ o bloqueio (contador do dia e último envio ficam)."""
        with self._travado():
            estado = self._ler()
            estado["bloqueio"] = None
            self._gravar(estado)


def _sem_chave_repetida(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    chaves = [k for k, _ in pares]
    if len(chaves) != len(set(chaves)):  # `pedidos` duas vezes: qual vale? Nenhuma: o estado não é confiável
        raise ValueError("chave repetida")
    return dict(pares)


def _dia_valido(dia: str) -> bool:
    try:
        datetime.strptime(dia, "%Y-%m-%d")
    except ValueError:
        return False
    return True
