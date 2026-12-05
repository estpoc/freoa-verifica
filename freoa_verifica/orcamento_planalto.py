"""Orçamento e disjuntor do Planalto (D12 do desenho 1.4.0 final).

Módulo puro: sem rede, sem relógio global, sem dependência do serviço. O chamador
pergunta `permitir(categoria)` antes de cada requisição e informa o desfecho com
`registrar(status, desafio)` depois dela.

Regras (D12):

- noite (20h-7h, America/Sao_Paulo): 2 s por host e até 15.000 requisições por dia civil;
- dia (7h-20h): 5 s por host e até 4.000 requisições por dia civil;
- renovação: até 2.000 por dia civil; sob demanda: até 500 por dia civil;
- disjuntor: 403, 429, desafio anti-robô ou erro acima de 5% nas últimas 100
  requisições param tudo por 24 h, sem contorno (decisão 0097). O disjuntor e a
  janela de 100 ficam no estado em disco e sobrevivem ao reinício.

Convenções (leitura do texto da D12 onde ele é silencioso):

- `permitir` que devolve `ok=True` reserva a requisição: conta no teto do período e,
  se for o caso, no da categoria. Permissão negada não consome nada. Toda categoria
  conta no teto do período; `renovacao` e `demanda` contam, além disso, no próprio
  teto diário.
- Todos os tetos usam o dia civil de São Paulo (decisão XXXX): o teto noturno soma
  os dois trechos noturnos do mesmo dia (00h-7h e 20h-24h); o diurno, o trecho
  7h-20h. Cada um tem contador próprio e todos zeram na meia-noite.
- `espera_s` com `ok=True` é o intervalo mínimo por host que o chamador deve guardar
  antes da requisição (2 s à noite, 5 s de dia). Com `ok=False` é o tempo até a
  permissão poder mudar (fim do disjuntor, do período ou do dia civil).
- Erro, para a janela de 100: falha de transporte (`status is None`), 5xx e 4xx
  diferentes de 403/429 e de 404/410 (ausência declarada pela fonte não é falha da
  fonte). 403, 429 e desafio abrem o disjuntor de imediato, em qualquer posição da
  janela. O percentual só vale com a janela cheia (100 registros): 5% exatos não
  abrem; mais de 5% abrem.
- Ao abrir, o disjuntor esvazia a janela; assim, ao fim das 24 h a contagem recomeça
  sem resíduo. Abertura nova com o disjuntor aberto renova as 24 h.
- Antes de autorizar, `permitir` persiste uma reserva pendente no próprio JSON.
  Só `registrar` no objeto que reservou pode concluí-la. Uma pendência impede
  novas chamadas, inclusive após reinício ou 24 h; resposta perdida não é sucesso.
  A tentativa de registrar consome a reserva em memória antes de ler ou gravar:
  outra resposta não pode substituir uma tentativa que falhou.
- Abertura do disjuntor grava `<estado>.disjuntor` antes do replace final, com
  prazo, motivo e identificador da reserva. Só o marcador correspondente resolve
  a pendência; um marcador antigo não resolve reserva nova. Escrita direta com
  fsync; marcador truncado nega como `estado_ilegivel`. Sem armazenamento durante
  o registro, a reserva anterior continua bloqueando. Uso direto de `registrar`
  sem reserva escreve marcador preventivo, mas não protege contra indisponibilidade
  total antes dessa escrita: toda requisição deve ser precedida por `permitir`.
- Estado versão 3: versões anteriores são recusadas, sem migração que presuma
  inexistência de respostas perdidas. Pendência desconhecida requer reconciliação
  pelo supervisor; não há liberação automática nem API de apagar a pendência.
- Estado ilegível, estruturalmente inválido ou de versão desconhecida: `permitir` nega (`estado_ilegivel`) e
  `registrar` levanta `ValueError`. O arquivo não é apagado nem recriado: zerar o
  orçamento por engano excederia o que a fonte tolera. Quem opera decide.
- Sem trava entre processos: a leitura-modificação-gravação é atômica na gravação
  (arquivo temporário + `os.replace`), mas dois processos concorrentes podem
  perder uma contagem. A carga roda em um processo só.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

Categoria = Literal["carga", "renovacao", "demanda"]

_TZ = ZoneInfo("America/Sao_Paulo")
_VERSAO = 3
_INICIO_NOITE = 20
_FIM_NOITE = 7
_JANELA = 100
_LIMITE_ERROS = 5  # mais de 5 em 100 (> 5%)
_DISJUNTOR = timedelta(hours=24)
_ESPERA_NOITE = 2.0
_ESPERA_DIA = 5.0
_TETO_NOITE = 15_000
_TETO_DIA = 4_000
_TETO_CATEGORIA: dict[str, int] = {"renovacao": 2_000, "demanda": 500}
_CATEGORIAS = ("carga", "renovacao", "demanda")
_NAO_ERRO_4XX = frozenset({404, 410})


@dataclass(frozen=True)
class Permissao:
    ok: bool
    espera_s: float
    motivo: str | None = None


def _agora_sp() -> datetime:
    return datetime.now(_TZ)


def _vazio() -> dict[str, Any]:
    return {
        "versao": _VERSAO,
        "pendente": None,
        "disjuntor_ate": None,
        "disjuntor_motivo": None,
        "janela": [],
        "contadores": {
            "dia": None,
            "periodo_noite": 0,
            "periodo_dia": 0,
            "renovacao": 0,
            "demanda": 0,
        },
    }


def _periodo(agora: datetime) -> tuple[str, float, int]:
    """(chave do contador, intervalo por host, teto) do período de `agora`."""
    if _FIM_NOITE <= agora.hour < _INICIO_NOITE:
        return "periodo_dia", _ESPERA_DIA, _TETO_DIA
    return "periodo_noite", _ESPERA_NOITE, _TETO_NOITE


def _fim_do_periodo(agora: datetime) -> datetime:
    d = agora.date()
    if agora.hour < _FIM_NOITE:
        return datetime(d.year, d.month, d.day, _FIM_NOITE, tzinfo=_TZ)
    if agora.hour < _INICIO_NOITE:
        return datetime(d.year, d.month, d.day, _INICIO_NOITE, tzinfo=_TZ)
    return _proximo_dia_civil(d)


def _proximo_dia_civil(d: date) -> datetime:
    p = d + timedelta(days=1)
    return datetime(p.year, p.month, p.day, tzinfo=_TZ)


def _prazo(valor: Any) -> datetime:
    if not isinstance(valor, str):
        raise ValueError("prazo do disjuntor deve ser texto ISO")
    t = datetime.fromisoformat(valor)
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("prazo do disjuntor sem fuso")
    return t


def _contador(valor: Any) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and valor >= 0


def _validar(dados: Any) -> None:
    """Levanta ValueError/KeyError/TypeError se `dados` não for um estado utilizável."""
    if not isinstance(dados, dict) or dados.get("versao") != _VERSAO:
        raise ValueError("versão desconhecida")
    pendente = dados["pendente"]
    if pendente is not None and (not isinstance(pendente, str) or not pendente):
        raise ValueError("pendência inválida")
    if dados["disjuntor_ate"] is not None:
        _prazo(dados["disjuntor_ate"])
    motivo = dados.get("disjuntor_motivo")
    if motivo is not None and not isinstance(motivo, str):
        raise ValueError("motivo do disjuntor inválido")
    janela = dados["janela"]
    if not isinstance(janela, list) or len(janela) > _JANELA:
        raise ValueError("janela inválida")
    if not all(type(x) is int and x in (0, 1) for x in janela):
        raise ValueError("elemento de janela inválido")
    c = dados["contadores"]
    if not isinstance(c, dict):
        raise ValueError("contadores inválidos")
    if not all(_contador(c[k]) for k in ("periodo_noite", "periodo_dia", "renovacao", "demanda")):
        raise ValueError("contador inválido")
    if c["dia"] is not None:
        if not isinstance(c["dia"], str):
            raise ValueError("dia inválido")
        date.fromisoformat(c["dia"])


def _eh_erro(status: int | None) -> bool:
    if status is None:
        return True
    if status >= 500:
        return True
    return status >= 400 and status not in _NAO_ERRO_4XX


class Orcamento:
    """Orçamento persistido do host do Planalto. Ver o docstring do módulo."""

    def __init__(
        self,
        estado: Path,
        relogio: Callable[[], datetime] = _agora_sp,
    ) -> None:
        self._caminho = Path(estado)
        self._relogio = relogio
        self._trava: datetime | None = None  # abertura do disjuntor que a gravação perdeu
        self._reserva: str | None = None

    # --- relógio e estado -------------------------------------------------

    def _agora(self) -> datetime:
        t = self._relogio()
        if t.tzinfo is None or t.utcoffset() is None:
            raise ValueError("relógio do orçamento deve devolver datetime com fuso")
        return t.astimezone(_TZ)

    @property
    def _marcador(self) -> Path:
        return self._caminho.with_name(self._caminho.name + ".disjuntor")

    def _ler(self) -> dict[str, Any]:
        try:
            bruto = self._caminho.read_text(encoding="utf-8")
        except FileNotFoundError:
            dados = _vazio()
        except OSError as e:
            raise ValueError(f"estado do orçamento ilegível: {e}") from e
        else:
            try:
                dados = json.loads(bruto)
                _validar(dados)
            except (ValueError, KeyError, TypeError, RecursionError) as e:
                raise ValueError(f"estado do orçamento ilegível: {e}") from e
        self._incorporar_marcador(dados)
        return dados

    def _incorporar_marcador(self, dados: dict[str, Any]) -> None:
        try:
            bruto = self._marcador.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as e:
            raise ValueError(f"marcador do disjuntor ilegível: {e}") from e
        try:
            m = json.loads(bruto)
            if not isinstance(m, dict) or m.get("versao") != _VERSAO:
                raise ValueError("versão desconhecida")
            ate = _prazo(m["disjuntor_ate"])
            motivo = m["disjuntor_motivo"]
            if not isinstance(motivo, str):
                raise ValueError("motivo inválido")
        except (ValueError, KeyError, TypeError, RecursionError) as e:
            raise ValueError(f"marcador do disjuntor ilegível: {e}") from e
        atual = dados["disjuntor_ate"]
        if atual is None or ate > datetime.fromisoformat(atual):
            dados["disjuntor_ate"] = ate.isoformat()
            dados["disjuntor_motivo"] = motivo
            dados["janela"] = []
        # Um marcador antigo remanescente não pode resolver uma reserva nova.
        if m.get("pendente") is not None and m.get("pendente") == dados.get("pendente"):
            dados["pendente"] = None

    def _gravar_marcador(self, ate: datetime | None, motivo: str, pendente: str | None) -> None:
        """Escrita direta (sem `os.replace`): truncada, o marcador nega por ilegível."""
        fd = os.open(self._marcador, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(
                {"versao": _VERSAO, "disjuntor_ate": ate.isoformat() if ate else None,
                 "disjuntor_motivo": motivo, "pendente": pendente},
                f,
                ensure_ascii=False,
            )
            f.flush()
            os.fsync(f.fileno())

    def _gravar(self, dados: dict[str, Any]) -> None:
        self._caminho.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._caminho.parent, prefix=self._caminho.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(dados, f, ensure_ascii=False, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._caminho)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:  # estado consolidado: o marcador já foi incorporado a ele
            self._marcador.unlink()
        except OSError:
            pass  # sobra inofensiva: a incorporação é idempotente

    # --- interface --------------------------------------------------------

    def permitir(self, categoria: Categoria) -> Permissao:
        if categoria not in _CATEGORIAS:
            raise ValueError(f"categoria desconhecida: {categoria!r}")
        agora = self._agora()
        try:
            dados = self._ler()
        except ValueError:
            return Permissao(False, 3600.0, "estado_ilegivel")

        fins = [t for t in (self._trava,) if t is not None]
        if dados["disjuntor_ate"] is not None:
            fins.append(datetime.fromisoformat(dados["disjuntor_ate"]))
        fim = max(fins, default=None)
        if fim is not None and agora < fim:
            return Permissao(False, (fim - agora).total_seconds(), "disjuntor")
        if dados.get("pendente") is not None:
            return Permissao(False, 3600.0, "resposta_pendente")

        c = dados["contadores"]
        chave, intervalo, teto = _periodo(agora)
        hoje = agora.date().isoformat()
        if c["dia"] != hoje:
            c["dia"] = hoje
            c["periodo_noite"] = c["periodo_dia"] = c["renovacao"] = c["demanda"] = 0

        if c[chave] >= teto:
            espera = (min(_fim_do_periodo(agora), _proximo_dia_civil(agora.date())) - agora).total_seconds()
            return Permissao(False, espera, "teto_periodo")
        teto_cat = _TETO_CATEGORIA.get(categoria)
        if teto_cat is not None and c[categoria] >= teto_cat:
            espera = (_proximo_dia_civil(agora.date()) - agora).total_seconds()
            return Permissao(False, espera, f"teto_{categoria}")

        c[chave] += 1
        if teto_cat is not None:
            c[categoria] += 1
        reserva = uuid4().hex
        dados["pendente"] = reserva
        self._gravar(dados)
        self._reserva = reserva
        return Permissao(True, intervalo, None)

    def registrar(self, status: int | None, desafio: bool) -> None:
        agora = self._agora()
        reserva = self._reserva
        self._reserva = None
        dados = self._ler()  # ValueError se ilegível: não perder 403 em silêncio
        pendente = dados.get("pendente")
        if pendente is not None and pendente != reserva:
            raise ValueError("resposta pendente de consolidação; não substituir por outra")
        janela: list[int] = dados["janela"]
        janela.append(1 if _eh_erro(status) else 0)
        del janela[:-_JANELA]

        motivo: str | None = None
        if status == 403:
            motivo = "403"
        elif status == 429:
            motivo = "429"
        elif desafio:
            motivo = "desafio"
        elif len(janela) >= _JANELA and sum(janela) > _LIMITE_ERROS:
            motivo = "erro_acima_de_5_por_cento"

        if motivo is not None:
            dados["disjuntor_ate"] = (agora + _DISJUNTOR).isoformat()
            dados["disjuntor_motivo"] = motivo
            dados["janela"] = []
            self._trava = agora + _DISJUNTOR
            # Antes do replace: uma interrupção abrupta também deixa evidência.
            self._caminho.parent.mkdir(parents=True, exist_ok=True)
            self._gravar_marcador(self._trava, motivo, pendente)
        elif pendente is None:
            # Uso sem reserva: marcador sem prazo nega como ilegível até consolidar.
            self._caminho.parent.mkdir(parents=True, exist_ok=True)
            self._gravar_marcador(None, "resposta_pendente", None)
        dados["pendente"] = None
        self._gravar(dados)
