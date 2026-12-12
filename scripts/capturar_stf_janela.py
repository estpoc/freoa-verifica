"""Roteiro de captura da API de jurisprudência do STF (Task J3.1), pelo instrumento do projeto.

Cada pedido é um `POST https://jurisprudencia.stf.jus.br/api/search/search` (um único host), com o User-Agent identificado do produto,
de uma página pequena e por JANELA de data (nunca por termo), com 6 s entre eles:

  stf_api_captura_acordaos_rg    acórdãos, julgamento de 10 a 12/11/2026
  stf_api_captura_acordaos_ado   acórdãos, julgamento em 02/10/2025
  stf_api_captura_decisao_adi    decisões, julgamento em 29/12/2024
  stf_api_captura_sumulas        súmulas, julgamento em 19/10/2023
  stf_api_captura_sumulas_2003   súmulas, julgamento em 26/11/2003
  stf_api_captura_sumulas_1984   súmulas, julgamento em 17/10/1984, 25 por página

Cada um grava o corpo e o recibo (`<chave>.captura.json`) numa pasta FORA do repositório (`--saida`, obrigatória; o instrumento recusa destino dentro
do checkout), como sonda (`scripts/capturar_fixture.py --sonda`), sem tocar o manifesto. Nada vai para `tests/` por este roteiro: a conferência de dados
pessoais (sem pessoa natural como parte nem advogado particular) é feita sobre essa pasta, ANTES de qualquer cópia para o repositório, e a cópia é ato
do projeto. As chaves `stf_api_captura_*` não colidem com as fixtures sintéticas dos testes (`stf_api_janela_*`). Sem `--executar` só lista o plano, sem rede.

A rota da API está DESLIGADA no código (`stf_portao.ROTA_QUALIFICADA = False`: a rota do STF ainda não foi qualificada, decisão 0107): o
instrumento recusa antes da rede com `stf_api_coleta_desligada`, e este roteiro não tem como ligá-la. Só a decisão de qualificação, gravada no
mesmo commit que muda a constante, a liga. Ligada, os pedidos contam no teto diário e um desafio de borda bloqueia o host (decisão e
`docs/operacao/stf-api-janela.md`).

    python scripts/capturar_stf_janela.py                                      # lista
    python scripts/capturar_stf_janela.py --executar --saida PASTA             # captura todos
    python scripts/capturar_stf_janela.py --executar --saida PASTA --chave NOME  # captura só um

Antes de copiar uma captura para o repositório, confira o corpo: fixture sem pessoa natural como parte nem advogado particular. O índice da
fonte muda com o tempo; asserções que dependam do conteúdo capturado devem ser conferidas contra ele.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
INTERVALO_S = 6.0


def _p(base: str, desde: str, ate: str, tamanho: int) -> dict:
    return {"base": base, "desde": desde, "ate": ate, "campo_data": "julgamento", "tamanho": tamanho}


PEDIDOS = [
    ("stf_api_captura_acordaos_rg", _p("acordaos", "2026-11-10", "2026-11-12", 2)),
    ("stf_api_captura_acordaos_ado", _p("acordaos", "2025-10-02", "2025-10-02", 3)),
    ("stf_api_captura_decisao_adi", _p("decisoes", "2024-12-29", "2024-12-29", 1)),
    ("stf_api_captura_sumulas", _p("sumulas", "2023-10-19", "2023-10-19", 3)),
    ("stf_api_captura_sumulas_2003", _p("sumulas", "2003-11-26", "2003-11-26", 3)),
    ("stf_api_captura_sumulas_1984", _p("sumulas", "1984-10-17", "1984-10-17", 25)),
]


def comando(chave: str, consulta: dict, saida: Path) -> list[str]:
    return [sys.executable, str(RAIZ / "scripts" / "capturar_fixture.py"), "--conector", "stf", "--sonda", "--saida", str(saida),
            "--chave", chave, "--user-agent", "identificado", "--consulta", json.dumps(consulta, separators=(",", ":"))]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--executar", action="store_true", help="faz as requisições (sem isto, só lista)")
    ap.add_argument("--chave", choices=[c for c, _ in PEDIDOS], help="captura só esta chave")
    ap.add_argument("--saida", type=Path, help="pasta FORA do repositório que recebe corpo e recibo (obrigatória com --executar)")
    args = ap.parse_args(argv)
    pedidos = [p for p in PEDIDOS if args.chave in (None, p[0])]
    if not args.executar:
        for chave, consulta in pedidos:
            print(f"{chave}: {json.dumps(consulta)}")
        print(f"{len(pedidos)} requisições POST a jurisprudencia.stf.jus.br, {INTERVALO_S:.0f} s entre elas (use --executar)")
        return 0
    if args.saida is None:
        ap.error("--executar exige --saida (fora do repositório)")
    from freoa_verifica.captura import recusar_destino_no_repositorio
    try:
        recusar_destino_no_repositorio(args.saida)
    except ValueError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    for i, (chave, consulta) in enumerate(pedidos):
        if i:
            time.sleep(INTERVALO_S)
        rc = subprocess.run(comando(chave, consulta, args.saida), check=False).returncode  # noqa: S603
        if rc != 0:  # desafio, recusa ou erro: parar, nunca repetir nem contornar
            print(f"{chave}: captura recusada (código {rc}); roteiro interrompido", file=sys.stderr)
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
