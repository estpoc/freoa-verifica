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
        if especie == "constituicao" and (numero is None or numero == "ADCT") and conferir:
            continue  # Contrato real: CF/ADCT aguardam resolução, não recebem URN fictícia.
        if type(numero) is not int or numero <= 0:
            raise ValueError("numero invalido no nucleo_titular")
        if not conferir:
            identidades.add((especie, str(numero), ano))
    return identidades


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
