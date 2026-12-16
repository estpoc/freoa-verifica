"""Índice de candidatos federais: metadados nunca constituem captura ou verified.

O contrato de páginas é interno, não uma descrição do JSON remoto do Senado.
O adaptador remoto depende de captura autorizada com total e paginação comprovados.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from typing import Protocol

from freoa_verifica.connectors.base import Candidate, Unavailable, sob_guarda

NUCLEO_TITULAR = files("freoa_verifica").joinpath("data/nucleo_titular.json")
_PRIORIDADES = {"lei_complementar": 1, "lei": 2, "decreto_lei": 3, "medida_provisoria": 4}
_TIPOS_URN = {
    "lei": "lei", "lei_complementar": "lei.complementar", "decreto_lei": "decreto.lei",
    "medida_provisoria": "medida.provisoria", "decreto": "decreto",
    "constituicao": "constituicao", "emenda_constitucional": "emenda.constitucional",
}


@dataclass(frozen=True)
class ItemIndice:
    urn: str
    especie: str
    numero: str
    ano: int
    data: str
    situacao_fonte: str = "nao_informada"
    url_planalto: str | None = None
    prioridade: int = 5
    capturado_em: str | None = None
    capture_id: str | None = None


@dataclass(frozen=True)
class PaginaIndice:
    total_anunciado: int
    itens: tuple[ItemIndice, ...]


class SenadoLista(Protocol):
    def listar(self) -> Iterable[PaginaIndice]: ...


@dataclass(frozen=True)
class ResumoIndexacao:
    total_anunciado: int
    total_lido: int
    novos: int


class ResolvedorNucleo(Protocol):
    def resolve(self, key: dict) -> Candidate | None: ...


@dataclass(frozen=True)
class ResumoNucleo:
    total_nucleo: int
    presentes: int
    semeados: int
    pendentes_conferir: tuple[str, ...]
    falhas: tuple[tuple[str, str], ...]
    completo: bool
    indisponibilidade: dict | None = None


class IndexacaoParcial(Exception):
    """A enumeração não provou cobertura: nenhuma alteração é promovida."""


def _validar(item: ItemIndice) -> None:
    try:
        data = date.fromisoformat(item.data)
        tipo = _TIPOS_URN[item.especie]
        esperado = f"urn:lex:br:federal:{tipo}:{data.isoformat()};{item.numero}"
        formato_numero = r"[1-9][0-9]*(?:-[1-9][0-9]*)?" if item.especie == "medida_provisoria" else r"[1-9][0-9]*"
        if (item.data != data.isoformat() or type(item.ano) is not int or item.ano != data.year
                or item.urn != esperado or re.fullmatch(formato_numero, item.numero) is None):
            raise ValueError("identidade incoerente")
    except (ValueError, TypeError, KeyError) as exc:
        raise IndexacaoParcial("identidade_incoerente_na_listagem") from exc


def _nucleo() -> set[str | tuple[str, str, int]]:
    """Lê a Task 3.1 sem fabricar URN/data para identidades ainda pendentes.

    URNs completas do gancho anterior continuam aceitas. Objetos são associados
    por espécie, número e ano somente depois de a listagem passar por _validar.
    A associação só dá prioridade; não confere identidade nem vigência.
    """
    if not NUCLEO_TITULAR.is_file():
        return set()
    valor = json.loads(NUCLEO_TITULAR.read_text(encoding="utf-8"))
    if not isinstance(valor, list):
        raise ValueError("nucleo_titular deve ser uma lista")
    identidades: set[str | tuple[str, str, int]] = set()
    for entrada in valor:
        if isinstance(entrada, str) and entrada.startswith("urn:lex:br:federal:"):
            identidades.add(entrada)
            continue
        if not isinstance(entrada, dict):
            raise ValueError("entrada invalida no nucleo_titular")
        especie, numero, ano = (entrada.get(c) for c in ("especie", "numero", "ano"))
        conferir, rotulo = entrada.get("conferir"), entrada.get("rotulo")
        if (not isinstance(especie, str) or especie not in _TIPOS_URN
                or type(ano) is not int or not 1 <= ano <= 9999
                or type(conferir) is not bool or not isinstance(rotulo, str) or not rotulo.strip()):
            raise ValueError("identidade invalida no nucleo_titular")
        if especie == "constituicao" and (numero is None or numero == "ADCT"):
            if not conferir:
                if ano != 1988:
                    raise ValueError("constituicao_nao_conferida")
                identidades.add((especie, str(numero), ano))
            continue
        if type(numero) is not int or numero <= 0:
            raise ValueError("numero invalido no nucleo_titular")
        if not conferir:
            identidades.add((especie, str(numero), ano))
    return identidades


@sob_guarda
def semear_nucleo(conn: sqlite3.Connection, resolvedor: ResolvedorNucleo) -> ResumoNucleo:
    """Semeia candidatos com identidade literal da fonte, nunca captura ou selo.

    Valida o arquivo inteiro antes de efeitos. Erros SQL são propagados após
    reverter somente o item; SAVEPOINT não confirma a transação do chamador.
    """
    if not NUCLEO_TITULAR.is_file():
        raise ValueError("nucleo_titular ausente")
    texto = NUCLEO_TITULAR.read_text(encoding="utf-8")
    _nucleo()
    if texto != NUCLEO_TITULAR.read_text(encoding="utf-8"):
        raise ValueError("nucleo_titular alterado durante a leitura")
    entradas = json.loads(texto)
    presentes = semeados = 0
    pendentes: list[str] = []
    falhas: list[tuple[str, str]] = []
    vistas: set[tuple[str, str, int]] = set()
    interrompido = False
    indisponibilidade = None
    for entrada in entradas:
        # Gancho legado de _nucleo: sem objeto não há autorização de resolução.
        if isinstance(entrada, str):
            falhas.append((entrada, "nao_tentado" if interrompido else "resposta_inesperada"))
            continue
        rotulo = entrada["rotulo"]
        if interrompido:
            falhas.append((rotulo, "nao_tentado"))
            if entrada["conferir"]:
                pendentes.append(rotulo)
            continue
        if entrada["conferir"]:
            pendentes.append(rotulo)
            continue
        especie, numero, ano = (entrada[c] for c in ("especie", "numero", "ano"))
        identidade = (especie, str(numero), ano)
        if identidade in vistas:
            falhas.append((rotulo, "resposta_inesperada"))
            continue
        vistas.add(identidade)
        if conn.execute("SELECT 1 FROM indice_federal WHERE especie=? AND numero=? AND ano=?",
                        (especie, str(numero), ano)).fetchone() is not None:
            presentes += 1
            continue
        if especie == "constituicao" and ano == 1988 and numero in (None, "ADCT"):
            from freoa_verifica.connectors.planalto import KNOWN_URLS

            # Chave LOCAL no campo histórico urn: não é URN nem identidade da fonte.
            # Data vazia: a epígrafe capturada declara o ano, não o dia/mês.
            conn.execute(
                "INSERT INTO indice_federal (urn, especie, numero, ano, data, url_planalto, prioridade) "
                "VALUES (?, ?, ?, ?, '', ?, 0)",
                (f"nucleo:constituicao:{numero}:1988", especie, str(numero), ano, KNOWN_URLS["CF:1988"][0]),
            )
            semeados += 1
            continue
        try:
            candidato = resolvedor.resolve({"tipo": especie, "numero": numero, "ano": ano})
        except Unavailable as exc:
            indisponibilidade = {"rotulo": rotulo, "motivo": exc.reason, **exc.classificacao()}
            falhas.append((rotulo, f"unavailable:{exc.reason}"))
            interrompido = True
            continue
        if candidato is None:
            falhas.append((rotulo, "ausente_na_fonte"))
            continue
        urn = (candidato.metadata.get("urn") if isinstance(candidato, Candidate)
               and isinstance(candidato.metadata, dict) else None)
        if not isinstance(urn, str):
            falhas.append((rotulo, "resposta_inesperada"))
            continue
        if re.fullmatch(r"urn:lex:br:federal:[a-z.]+:[0-9]{4};[^;]+", urn):
            falhas.append((rotulo, "urn_sem_data"))
            continue
        partes = re.fullmatch(r"urn:lex:br:federal:([a-z.]+):([0-9]{4}-[0-9]{2}-[0-9]{2});([^;]+)", urn)
        if partes is None:
            falhas.append((rotulo, "resposta_inesperada"))
            continue
        tipo, data, numero_fonte = partes.groups()
        if (tipo != _TIPOS_URN[especie] or numero_fonte != str(numero)
                or int(data[:4]) != ano):
            falhas.append((rotulo, "identidade_divergente"))
            continue
        item = ItemIndice(urn, especie, numero_fonte, ano, data, prioridade=0)
        try:
            _validar(item)
        except IndexacaoParcial:
            falhas.append((rotulo, "resposta_inesperada"))
            continue
        conn.execute("SAVEPOINT semear_nucleo_item")
        try:
            conn.execute(
                "INSERT INTO indice_federal (urn, especie, numero, ano, data, situacao_fonte, "
                "url_planalto, prioridade) VALUES (?, ?, ?, ?, ?, 'nao_informada', NULL, 0)",
                (item.urn, item.especie, item.numero, item.ano, item.data),
            )
            conn.execute("RELEASE semear_nucleo_item")
        except BaseException:
            conn.execute("ROLLBACK TO semear_nucleo_item")
            conn.execute("RELEASE semear_nucleo_item")
            raise
        semeados += 1
    return ResumoNucleo(len(entradas), presentes, semeados, tuple(pendentes), tuple(falhas),
                        presentes + semeados == len(entradas), indisponibilidade)


def indexar(conn: sqlite3.Connection, fonte: SenadoLista) -> ResumoIndexacao:
    """Confere o universo antes de gravar; duplicatas e totais variáveis recusam o lote.

    SAVEPOINT preserva a transação do chamador. Marcas de captura só pertencem ao
    coletor de texto, nunca à listagem. Registros ausentes não são apagados.
    """
    total = None
    itens: dict[str, ItemIndice] = {}
    for pagina in fonte.listar():
        anunciado = pagina.total_anunciado
        if type(anunciado) is not int or anunciado < 0:
            raise IndexacaoParcial("total_anunciado_ausente_ou_invalido")
        if total is not None and total != anunciado:
            raise IndexacaoParcial("total_anunciado_variavel")
        total = anunciado
        if not pagina.itens and (total != 0 or itens):
            raise IndexacaoParcial("pagina_sem_progresso")
        for item in pagina.itens:
            _validar(item)
            if item.urn in itens:
                raise IndexacaoParcial("urn_repetida_na_listagem")
            itens[item.urn] = item
            if len(itens) > total:
                raise IndexacaoParcial("total_lido_maior_que_anunciado")
    if total is None or len(itens) != total:
        raise IndexacaoParcial(f"total_divergente: anunciado={total}, lido={len(itens)}")
    nucleo = _nucleo()
    novos = 0
    conn.execute("SAVEPOINT indexar_federal")
    try:
        for item in itens.values():
            pertence = item.urn in nucleo or (item.especie, item.numero, item.ano) in nucleo
            prioridade = 0 if pertence else _PRIORIDADES.get(item.especie, 5)
            existe = conn.execute("SELECT 1 FROM indice_federal WHERE urn=?", (item.urn,)).fetchone()
            novos += existe is None
            conn.execute(
                "INSERT INTO indice_federal (urn, especie, numero, ano, data, situacao_fonte, "
                "url_planalto, prioridade) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(urn) DO UPDATE SET especie=excluded.especie, numero=excluded.numero, "
                "ano=excluded.ano, data=excluded.data, situacao_fonte=excluded.situacao_fonte, "
                "url_planalto=excluded.url_planalto, prioridade=excluded.prioridade",
                (item.urn, item.especie, item.numero, item.ano, item.data,
                 item.situacao_fonte, item.url_planalto, prioridade),
            )
        conn.execute("RELEASE indexar_federal")
    except BaseException:
        conn.execute("ROLLBACK TO indexar_federal")
        conn.execute("RELEASE indexar_federal")
        raise
    return ResumoIndexacao(total, len(itens), novos)


def proximos(conn: sqlite3.Connection, limite: int) -> list[ItemIndice]:
    """Pendentes na ordem D10; fora do núcleo, só vigência declarada pela fonte."""
    if type(limite) is not int or limite < 0:
        raise ValueError("limite deve ser inteiro não negativo")
    rows = conn.execute(
        "SELECT urn, especie, numero, ano, data, situacao_fonte, url_planalto, prioridade, "
        "capturado_em, capture_id FROM indice_federal "
        "WHERE capture_id IS NULL AND capturado_em IS NULL AND (prioridade=0 OR "
        "(prioridade BETWEEN 1 AND 4 AND situacao_fonte='vigente_segundo_a_fonte')) "
        "ORDER BY prioridade, data DESC, ano DESC, CAST(numero AS INTEGER) DESC, urn LIMIT ?",
        (limite,),
    )
    return [ItemIndice(*row) for row in rows]
