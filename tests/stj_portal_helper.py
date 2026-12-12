"""Apoio dos testes do conector STJ: portão com relógio falso e robots simulado, sem rede e sem espera de verdade.

`instalar` troca `stj._criar_portao`: o conteúdo continua indo ao `stj.connector_fetch` LIDO NO MOMENTO do pedido (os testes
antigos o substituem com `monkeypatch`), mas o `robots.txt` do portal é respondido aqui e nenhum `sleep` dorme.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from freoa_verifica.transport import Response

ROBOTS = b"User-agent: *\nDisallow: /dataset/rate/\nDisallow: /api/\nCrawl-Delay: 10\n"


def resposta(url, corpo: bytes, mime: str, status: int = 200) -> Response:
    return Response(url=url, final_url=url, status=status, headers={"content-type": mime, "date": "x"}, body=corpo,
                    sha256=hashlib.sha256(corpo).hexdigest(), fetched_at="2026-12-11T12:00:00+00:00", redirects=[],
                    mime=mime, size=len(corpo))


class RelogioFalso:
    """`sleep` só avança o tempo (civil e monotônico) e registra a espera."""

    def __init__(self, inicio=None):
        self.t = inicio or datetime(2026, 12, 11, 15, 0, 0, tzinfo=timezone.utc)
        self.m = 1000.0
        self.dormidos: list[float] = []

    def agora(self):
        return self.t

    def monotonic(self):
        return self.m

    def sleep(self, segundos):
        self.dormidos.append(segundos)
        self.t += timedelta(seconds=segundos)
        self.m += segundos


def instalar(monkeypatch, home, *, relogio=None, robots=ROBOTS, robots_status=200, conteudo=None, pedidos=None, **extras):
    """Troca o portão do conector. `conteudo(url, **kw)` atende o que não é robots (padrão: `stj.connector_fetch` lido na hora);
    `pedidos`, se dado, anota `("robots"|"conteudo", url)` na ordem em que o transporte os recebe."""
    import freoa_verifica.connectors.stj as stj
    from freoa_verifica.connectors.stj_portal import novo_portao

    relogio = relogio or RelogioFalso()

    atual: list = [None]

    def transporte(url, **kw):
        if url.endswith("/robots.txt"):
            if pedidos is not None:
                pedidos.append(("robots", url))
            return resposta(url, robots, "text/plain", robots_status)
        if pedidos is not None:
            pedidos.append(("conteudo", url))
        return (conteudo or atual[0]._transporte)(url, **kw)  # padrão: o transporte do próprio conector (guarda, cache)

    def criar(conector, max_bytes=30 * 1024 * 1024):
        atual[0] = conector
        return novo_portao(transporte=transporte, home=home, relogio=relogio, hosts=conector.hosts,
                           caminhos=conector.path_prefixes, mimes=conector.mimes, max_bytes=max_bytes,
                           timeout=120.0, **extras)

    monkeypatch.setattr(stj, "_criar_portao", criar)
    return relogio


# --- página do conjunto inventada (fixture `stj_portal_conjunto_sintetico`) ----------------------------------------------
CONJUNTO = "espelhos-de-acordaos-conjunto-ficticio"
PACOTE = "00000000-0000-4000-8000-0000000000aa"  # UUID inventado do conjunto
ITENS = (  # (id inventado, nome, formato)
    ("00000000-0000-4000-8000-000000000001", "20260930.json", "JSON"),
    ("00000000-0000-4000-8000-000000000002", "20260831.json", "JSON"),
    ("00000000-0000-4000-8000-000000000003", "20260731.json", "JSON"),
    ("00000000-0000-4000-8000-000000000004", "20260930.zip", "ZIP"),
    ("00000000-0000-4000-8000-000000000005", "dicionario-de-dados.csv", "CSV"),
)


def pagina_sintetica(itens=ITENS, *, pacote=PACOTE) -> bytes:
    """Gerador da fixture `stj_portal_conjunto_sintetico.html`: página no molde do portal de um conjunto de dados (lista de
    recursos; cada item com `a.heading`, o toggle `href="#"`, "Mais informações" e "Baixar"), toda inventada. Não supõe
    link de API nem a forma do menu além do link de download. Nenhum dado de fonte real."""
    li = []
    for rid, nome, fmt in itens:
        li.append(
            f'      <li class="resource-item" data-id="{rid}">\n'
            f'        <a class="heading" href="/dataset/{pacote}/resource/{rid}" title="{nome}">{nome}'
            f'<span class="format-label" property="dc:format" data-format="{fmt.lower()}">{fmt}</span></a>\n'
            f'        <p class="description">Recurso inventado para teste.</p>\n'
            f'        <div class="dropdown btn-group">\n'
            f'          <a href="#" class="btn dropdown-toggle" data-bs-toggle="dropdown">Explorar</a>\n'
            f'          <ul class="dropdown-menu">\n'
            f'            <li><a class="dropdown-item" href="/dataset/{pacote}/resource/{rid}">Mais informações</a></li>\n'
            f'            <li><a class="dropdown-item resource-url-analytics" target="_blank" rel="noreferrer"'
            f' href="https://dadosabertos.web.stj.jus.br/dataset/{pacote}/resource/{rid}/download/{nome}">Baixar</a></li>\n'
            f'          </ul>\n'
            f'        </div>\n'
            f'      </li>')
    return (
        '<!DOCTYPE html>\n<html lang="pt-BR">\n<head><meta charset="utf-8"><title>Conjunto fictício</title></head>\n'
        '<body>\n  <h1>Conjunto fictício de espelhos</h1>\n'
        '  <section class="resources">\n    <h2>Recursos</h2>\n    <ul class="resource-list">\n'
        + "\n".join(li) +
        '\n    </ul>\n  </section>\n</body>\n</html>\n').encode("utf-8")
