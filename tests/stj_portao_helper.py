"""Trabalhador de processo de verdade para os testes do portão do STJ (`multiprocessing` com `spawn`).

Cada processo monta o seu `StjPortao` sobre o MESMO diretório de estado, com transporte falso que anota o instante
monotônico de cada pedido (relógio do sistema, compartilhado entre processos) e devolve respostas válidas."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.stj_portao import StjPortao
from freoa_verifica.transport import Response

HOST = "dadosabertos.web.stj.jus.br"
ROBOTS = b"User-agent: *\nDisallow: /api/\n"


def _resp(url, body, mime):
    return Response(url=url, final_url=url, status=200, headers={"content-type": mime, "date": "x"}, body=body,
                    sha256=hashlib.sha256(body).hexdigest(), fetched_at="2026-12-10T00:00:00+00:00", redirects=[],
                    mime=mime, size=len(body))


def trabalhar(home: str, anotacoes: str, teto: int, intervalo: float, indice: int) -> str:
    def anotar(marca, url):
        fd = os.open(anotacoes, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, f"{marca} {time.monotonic():.6f} {url.rsplit('/', 1)[-1]}\n".encode())
        finally:
            os.close(fd)

    def transporte(url, **kw):
        anotar("ini", url)
        time.sleep(0.25)  # o pedido dura: o intervalo conta do FIM de um ao INÍCIO do seguinte
        anotar("fim", url)
        if url.endswith("/robots.txt"):
            return _resp(url, ROBOTS, "text/plain")
        return _resp(url, b"{}", "application/json")

    portao = StjPortao(transporte, home=Path(home), hosts=frozenset({HOST}), caminhos={HOST: ("/dataset/",)},
                       mimes=frozenset({"application/json"}), teto_diario=teto, intervalo_minimo=intervalo)
    try:
        portao.obter(f"https://{HOST}/dataset/p{indice}")
    except Unavailable as exc:
        return exc.reason
    return "ok"
