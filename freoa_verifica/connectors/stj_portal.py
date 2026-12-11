"""Listagem dos recursos de um conjunto do portal de dados abertos do STJ pela página HTML (decisão 0106, itens 2 e 3).

O robots do portal veta `/api/`: a lista de recursos de um conjunto vem da página `/dataset/<nome>`, nunca da API. Todo
pedido passa por `StjPortao` (robots lido e guardado antes do conteúdo, 10 s ou o `Crawl-Delay` por host, teto diário):
este módulo não reimplementa portão nenhum. Falha fechada: página que não tem a forma esperada é `Unavailable`
(`stj_listagem_inesperada`), nunca lista vazia.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

from freoa_verifica.connectors.base import Unavailable

HOST = "dadosabertos.web.stj.jus.br"
ROBOTS_VETA_API = "robots_vetado_api"  # defeito 65: o robots do portal veta /api/
LISTAGEM_INESPERADA = "stj_listagem_inesperada"
CONJUNTO_INVALIDO = "stj_conjunto_invalido"

_CONJUNTO = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_DOWNLOAD = re.compile(rf"/dataset/(?P<conjunto>[^/]+)/resource/(?P<id>{_UUID})/download/(?P<nome>[^/]+)")
_CLASSE = "contains(concat(' ', normalize-space(@class), ' '), ' %s ')"
_LISTA = "//ul[" + _CLASSE % "resource-list" + "]"  # contêiner da lista de recursos
_ITEM = "./li[" + _CLASSE % "resource-item" + "]"  # item da lista: filho DIRETO do contêiner
_MAX_RECURSOS = 5000  # teto de segurança de uma página; acima disso a página não é a esperada


@dataclass(frozen=True)
class RecursoPortal:
    """Recurso listado na página do conjunto. A página não declara tamanho nem data: ficam `None` até o portal declarar."""

    nome: str
    url: str
    tamanho: int | None = None
    data_declarada: str | None = None
    id: str | None = None
    formato: str | None = None


def caminho_vetado(url: str) -> bool:
    """O caminho da URL é `/api/` do portal (ou a própria `/api`)? Comparação sem caixa e sobre o caminho decodificado."""
    caminho = unquote(urlsplit(url).path).lower()
    return caminho == "/api" or caminho.startswith("/api/") or "/api/" in caminho


def recusar_api(url: str) -> None:
    """Recusa `/api/` ANTES de qualquer rede, de cache ou de portão."""
    if caminho_vetado(url):
        raise Unavailable(ROBOTS_VETA_API)


def url_do_conjunto(conjunto: str) -> str:
    if not isinstance(conjunto, str):
        raise Unavailable(CONJUNTO_INVALIDO)
    recusar_api(f"https://{HOST}/dataset/{conjunto}")
    if not _CONJUNTO.fullmatch(conjunto):
        raise Unavailable(CONJUNTO_INVALIDO)
    return f"https://{HOST}/dataset/{conjunto}"


def _inesperada(motivo: str, **extra) -> Unavailable:
    return Unavailable(LISTAGEM_INESPERADA, None, {"motivo": motivo, **extra})


def recursos_da_pagina(resp, conjunto: str) -> list[RecursoPortal]:
    """Os recursos da página HTML do conjunto, na ordem da página; qualquer forma inesperada é `Unavailable`."""
    from lxml.etree import LxmlError

    from freoa_verifica.texto_resposta import arvore_html, texto_do_response
    from freoa_verifica.transport import RespostaInvalida

    pagina = url_do_conjunto(conjunto)
    if resp.status != 200 or resp.mime != "text/html":
        raise _inesperada("resposta_nao_html", status=resp.status, mime=resp.mime)
    try:
        arvore = arvore_html(texto_do_response(resp))
    except (RespostaInvalida, ValueError, LxmlError) as exc:  # documento vazio, malformado ou de codificação inválida
        raise _inesperada("html_ilegivel", causa=type(exc).__name__) from exc
    itens = []
    for lista in arvore.xpath(_LISTA):
        itens += lista.xpath(_ITEM)
        if len(lista.xpath("./*")) != len(lista.xpath(_ITEM)):  # filho da lista que não é item conhecido: listagem parcial
            raise _inesperada("item_desconhecido_na_lista")
    if not itens:
        raise _inesperada("sem_recursos_na_pagina")
    if len(itens) > _MAX_RECURSOS:
        raise _inesperada("recursos_demais", n=len(itens))
    recursos: list[RecursoPortal] = []
    vistos: set[str] = set()
    ids: set[str] = set()
    for item in itens:
        achados = {}
        for ancora in item.xpath(".//a[@href]"):
            try:
                alvo = urlsplit(urljoin(pagina, ancora.get("href").strip()))
                casa = _DOWNLOAD.fullmatch(alvo.path)
                fora = alvo.scheme != "https" or alvo.netloc != HOST or alvo.query or alvo.fragment or alvo.port
            except ValueError as exc:  # href malformado (colchete de IPv6, porta inválida...)
                raise _inesperada("href_malformado") from exc
            if casa is None:
                continue
            if fora:
                raise _inesperada("download_fora_do_portal")
            achados[alvo.path] = casa
        if len(achados) != 1:  # nenhum link de download, ou mais de um: o item não tem a forma esperada
            raise _inesperada("item_sem_download_unico", downloads=len(achados))
        (caminho, casa), = achados.items()
        if caminho_vetado(caminho) or not caminho.startswith("/dataset/"):
            raise _inesperada("download_em_caminho_vetado")
        nome = unquote(casa["nome"])
        if not nome or nome != nome.strip() or "/" in nome or "\\" in nome or "\x00" in nome:
            raise _inesperada("nome_invalido")
        url = f"https://{HOST}{caminho}"
        if url in vistos:
            raise _inesperada("recurso_repetido")
        vistos.add(url)
        if casa["id"] in ids:  # mesmo UUID sob duas URLs: a página não tem a forma esperada
            raise _inesperada("recurso_repetido")
        ids.add(casa["id"])
        formato = item.xpath("string((.//*[@data-format])[1]/@data-format)").strip().upper() or None
        if formato is None and "." in nome:
            formato = nome.rsplit(".", 1)[1].upper()
        recursos.append(RecursoPortal(nome=nome, url=url, id=casa["id"], formato=formato))
    return recursos


def novo_portao(*, transporte=None, home=None, relogio=None, hosts=None, caminhos=None, mimes=None, max_bytes=None,
                timeout=None, **extras):
    """`StjPortao` do portal; o transporte padrão é o `connector_fetch` do projeto e o home é o do usuário."""
    from freoa_verifica.connectors.httputil import connector_fetch
    from freoa_verifica.connectors.stj_portao import StjPortao
    from freoa_verifica.store.db import data_home

    return StjPortao(
        transporte or connector_fetch, home=home if home is not None else data_home(),
        hosts=frozenset(hosts or {HOST}), caminhos=caminhos or {HOST: ("/dataset/",)},
        mimes=frozenset(mimes or {"text/html"}), max_bytes=max_bytes, timeout=timeout, relogio=relogio, **extras)


def listar_recursos(conjunto: str, portao=None) -> list[RecursoPortal]:
    """Recursos do conjunto `conjunto` (nome ou UUID) pela página `/dataset/<nome>`, pelo `StjPortao`."""
    pagina = url_do_conjunto(conjunto)  # `/api/` e nome inválido recusam aqui, antes de portão e de rede
    resp = (portao or novo_portao()).obter(pagina)
    return recursos_da_pagina(resp, conjunto)


__all__ = ["HOST", "ROBOTS_VETA_API", "LISTAGEM_INESPERADA", "CONJUNTO_INVALIDO",
           "RecursoPortal", "caminho_vetado", "recusar_api", "url_do_conjunto", "recursos_da_pagina", "novo_portao",
           "listar_recursos"]
