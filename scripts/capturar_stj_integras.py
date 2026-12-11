"""Roteiro de captura das fixtures dos pacotes de íntegras do STJ (por época), pelo instrumento do projeto.

Só GET ao host `dadosabertos.web.stj.jus.br`, com o User-Agent identificado do produto, e só em duas formas (o plano
`stj` de `freoa_verifica/captura.py` recusa qualquer outro caminho, em especial `/api/`, que o robots do portal veta):

  1. a página HTML do conjunto `integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica` (SONDA, fora do
     repositório): dela se leem os identificadores dos recursos (a página não traz o tamanho dos arquivos);
  2. o download de cada arquivo (`metadadosAAAAMMDD.json`, `AAAAMMDD.json`, `AAAAMMDD.zip` ou `textosAAAAMMDD.zip`)
     do dia escolhido, com teto de 2 MiB por arquivo: o instrumento recusa o que passar disso.

Cada captura grava o corpo e o recibo (`<chave>.captura.json`) em `tests/fixtures/stj_integras/<aaaa-sN>/` e os
inventaria em `tests/fixtures/FIXTURES.json`, por `scripts/capturar_fixture.py`, que nunca sobrescreve chave existente
(as oito chaves atuais são sintéticas e o roteiro as recusa; chaves novas levam `captura_real` e `metadados_captura`). TODO pedido da captura `stj` passa pelo portão do projeto (`StjPortao`, dentro de
`capturar`): o robots do portal é lido e guardado antes do primeiro pedido e decide o caminho, o intervalo é de 10 s por
host (ou o `Crawl-delay`, se maior), medido por marca em disco e serializado por trava entre processos, e há um teto
diário persistente de 8.000 pedidos. O roteiro não dorme por conta própria. Ele para no primeiro erro, desafio ou recusa,
sem repetir.

    python scripts/capturar_stj_integras.py                              # lista o plano, sem rede
    python scripts/capturar_stj_integras.py --listagem --saida DIR       # 1 pedido: a página do conjunto, em DIR
    python scripts/capturar_stj_integras.py --executar                   # grava no repositório (ver abaixo)
    python scripts/capturar_stj_integras.py --executar --chave NOME      # só um
    python scripts/capturar_stj_integras.py --executar --saida DIR       # RECAPTURA: baixa como sonda, em DIR

Nesta árvore as oito chaves de `PEDIDOS` já estão no manifesto (os JSON de metadados e os ZIP como sintéticos: metadados e
textos inventados). Por isso `--executar` sem `--saida` confere ANTES de qualquer pedido se alguma chave selecionada já consta de
`FIXTURES.json` ou se o arquivo de destino existe, e recusa sem pedir nada (as fixtures sintéticas não se apagam nem se substituem; recaptura oficial como evidência vai
para OUTRA chave e OUTRA pasta). Para obter os arquivos oficiais
completos (por exemplo, para regenerar os recortes com `scripts/recortar_stj_integras.py`), use `--executar --saida DIR`
com DIR FORA do repositório: grava corpo e recibo ali, sem tocar o manifesto; antes do primeiro pedido confere se
algum destino de TODOS os pedidos já está ocupado em DIR (inclusive por um diretório) e recusa. Escolha dias cujos dois arquivos caibam em
2 MiB: o instrumento recusa o que passar disso.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from freoa_verifica.captura import STJ_INTEGRAS_CONJUNTO_UUID, extensao_prevista, nomes_ocupados, validar_pasta

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests" / "fixtures"
PREENCHER = "PREENCHER"
CONJUNTO = STJ_INTEGRAS_CONJUNTO_UUID  # UUID do conjunto de íntegras, a mesma constante do plano (`/dataset/<uuid>/resource/...`)

# (chave, pasta em tests/fixtures, recurso, arquivo). `recurso`: UUID do recurso, da listagem. `arquivo`: nome exato.
# Cada época tem o par do mesmo dia: metadados e textos.
PEDIDOS = [
    ("stj_integras_2022_s2_metadados", "stj_integras/2022-s2", "ef010a15-10c9-49be-b552-266d4bd61d89", "metadados20221223.json"),
    ("stj_integras_2022_s2_textos", "stj_integras/2022-s2", "71a71725-b857-4b50-a13c-e6125a7919ac", "20221223.zip"),
    ("stj_integras_2023_s1_metadados", "stj_integras/2023-s1", "e52beb7e-13dc-4aa3-a1fe-9dbf843502a4", "metadados20230104.json"),
    ("stj_integras_2023_s1_textos", "stj_integras/2023-s1", "574d2e93-8d4b-40a4-b937-c169884dde89", "20230104.zip"),
    ("stj_integras_2023_s2_metadados", "stj_integras/2023-s2", "3d60b401-d876-40a0-8f73-b8176161a883", "metadados20230711.json"),
    ("stj_integras_2023_s2_textos", "stj_integras/2023-s2", "5155b13a-020b-405f-960d-cf2056115f0d", "20230711.zip"),
    ("stj_integras_2024_s2_metadados", "stj_integras/2024-s2", "f094c19f-ba14-4db1-89e6-7ec2ba0f14d4", "metadados20241226.json"),  # época atual, para comparar
    ("stj_integras_2024_s2_textos", "stj_integras/2024-s2", "ad3533ab-81a3-4178-88af-e9485cdfdcd1", "textos20241226.zip"),
]


def consulta(recurso: str, arquivo: str) -> dict:
    return {"alvo": "recurso", "conjunto": CONJUNTO, "recurso": recurso, "arquivo": arquivo}


def _base() -> list[str]:
    return [sys.executable, str(RAIZ / "scripts" / "capturar_fixture.py"), "--conector", "stj",
            "--user-agent", "identificado"]


def comando_listagem(saida: Path) -> list[str]:
    return _base() + ["--sonda", "--saida", str(saida), "--chave", "stj_integras_conjunto",
                      "--consulta", json.dumps({"alvo": "conjunto"}, separators=(",", ":"))]


def comando(chave: str, pasta: str, recurso: str, arquivo: str) -> list[str]:
    return _base() + ["--chave", chave, "--pasta", pasta,
                      "--consulta", json.dumps(consulta(recurso, arquivo), separators=(",", ":"))]


def comando_sonda(chave: str, saida: Path, recurso: str, arquivo: str) -> list[str]:
    return _base() + ["--sonda", "--saida", str(saida), "--chave", chave,
                      "--consulta", json.dumps(consulta(recurso, arquivo), separators=(",", ":"))]


def conflitos(pedidos: list[tuple[str, str, str, str]], saida: Path | None = None) -> list[str]:
    """O que já ocupa o destino das chaves dos `pedidos`. No repositório (`saida` None): entrada no manifesto ou arquivo
    de destino. Em `saida` (recaptura como sonda): só o que está nessa pasta. Nos dois, conta também um diretório no
    caminho exato previsto do corpo ou do recibo (a captura só o recusaria depois da espera)."""
    manifesto = FIXTURES / "FIXTURES.json"
    dados = json.loads(manifesto.read_text(encoding="utf-8")) if saida is None and manifesto.is_file() else {}
    achados: list[str] = []
    for chave, pasta, recurso, arquivo in pedidos:
        achados += [f"entrada {k!r} em tests/fixtures/FIXTURES.json" for k in (chave, f"{chave}__captura") if k in dados]
        destino = FIXTURES / pasta if saida is None else saida
        rotulo = f"tests/fixtures/{pasta}" if saida is None else str(saida)
        extensao = extensao_prevista("stj", consulta(recurso, arquivo), None)
        achados += [f"arquivo {rotulo}/{nome}" for nome in nomes_ocupados(destino, chave, extensao)]
    return achados


def _pendente(recurso: str, arquivo: str) -> bool:
    return PREENCHER in (CONJUNTO, recurso, arquivo)


def _pedir(cmd: list[str]) -> int:
    """Um pedido (um subprocesso). O intervalo do robots é do portão da captura `stj`, que o subprocesso cumpre antes de
    sair: o roteiro não dorme por conta própria, para não esperar em dobro."""
    return subprocess.run(cmd, check=False).returncode  # noqa: S603


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listagem", action="store_true", help="1 pedido: a página do conjunto, como sonda")
    ap.add_argument("--saida", type=Path,
                    help="diretório fora do repositório: da listagem (--listagem) ou da recaptura como sonda (--executar)")
    ap.add_argument("--executar", action="store_true", help="faz os downloads (sem isto, só lista)")
    ap.add_argument("--chave", choices=[p[0] for p in PEDIDOS], help="baixa só esta chave")
    args = ap.parse_args(argv)
    if args.listagem and (args.executar or args.chave):
        ap.error("--listagem não combina com --executar nem com --chave")
    if args.saida is not None and not (args.listagem or args.executar):
        ap.error("--saida só vale com --listagem ou --executar")
    if args.saida is not None:
        saida = args.saida.resolve()
        if saida == RAIZ or RAIZ in saida.parents:
            ap.error("--saida deve ficar fora do repositório")
    if args.listagem:
        if args.saida is None:
            ap.error("--listagem exige --saida")
        return _pedir(comando_listagem(saida))
    pedidos = [p for p in PEDIDOS if args.chave in (None, p[0])]
    if not args.executar:
        print("listagem: GET /dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica "
              "(use --listagem --saida DIR)")
        for chave, pasta, recurso, arquivo in pedidos:
            marca = "  [a preencher]" if _pendente(recurso, arquivo) else ""
            print(f"{chave}: {pasta}  {json.dumps(consulta(recurso, arquivo))}{marca}")
        print(f"{len(pedidos)} downloads GET a dadosabertos.web.stj.jus.br, intervalo de 10 s do portão antes de cada um (use --executar)")
        return 0
    pendentes = [p[0] for p in pedidos if _pendente(p[2], p[3])]
    if pendentes:  # antes de qualquer pedido
        print(f"preencha CONJUNTO, recurso e arquivo antes de --executar: {', '.join(pendentes)}", file=sys.stderr)
        return 2
    if args.saida is None:  # gravação no repositório: conferir tudo ANTES do primeiro pedido
        try:
            for _, pasta, _, _ in pedidos:
                validar_pasta(pasta, FIXTURES)  # a mesma validação da CLI: componente que é arquivo comum, atalho, formato
        except ValueError as exc:
            print(f"nenhum pedido foi feito: {exc}", file=sys.stderr)
            return 2
    existentes = conflitos(pedidos, None if args.saida is None else args.saida.resolve())
    if existentes:
        onde = "no repositório" if args.saida is None else f"em {args.saida}"
        print(f"nenhum pedido foi feito: já existe {onde}:\n  " + "\n  ".join(existentes)
              + ("\nas fixtures deste lugar são sintéticas e não se apagam nem se substituem: para baixar os originais use "
                 "--executar --saida DIR (DIR fora do repositório), sem tocar o manifesto; recaptura oficial como evidência "
                 "vai para OUTRA chave e OUTRA pasta (ver docs/operacao/stj-integras-captura.md, seção 3, item 6)"
                 if args.saida is None else "\nremova o que está acima ou escolha outro DIR"),
              file=sys.stderr)
        return 2
    for chave, pasta, recurso, arquivo in pedidos:
        cmd = comando(chave, pasta, recurso, arquivo) if args.saida is None \
            else comando_sonda(chave, args.saida.resolve(), recurso, arquivo)
        rc = _pedir(cmd)
        if rc != 0:  # desafio, recusa ou erro: parar, nunca repetir nem contornar
            print(f"{chave}: captura recusada (código {rc}); roteiro interrompido", file=sys.stderr)
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
