"""Captura reproduzível de uma consulta oficial como fixture (`captura_real`) ou sonda fora do repositório.

Exemplo:
    python scripts/capturar_fixture.py --conector tjdft --chave tjdft_x \\
        --consulta '{"query":"acordo de acionistas","pagina":1,"tamanho":10}'
    python scripts/capturar_fixture.py --conector tjsp --sonda --saida C:/tmp/sonda --chave s1 \\
        --consulta '{"termo":"acordo de acionistas","pagina":1}'
    python scripts/capturar_fixture.py --conector stf --sonda --saida C:/tmp/sonda --chave s2 \\
        --url https://portal.stf.jus.br/robots.txt --user-agent identificado
    python scripts/capturar_fixture.py --conector stj --chave stj_integras_2023_s1_metadados --pasta stj_integras/2023-s1 \\
        --user-agent identificado --consulta '{"alvo":"recurso","conjunto":"<uuid>","recurso":"<uuid>","arquivo":"metadados20230518.json"}'
    python scripts/capturar_fixture.py --fonte-sonda tjac --sonda --saida C:/dev/fv14-sondas/tjac --chave r1 \\
        --url https://esaj.tjac.jus.br/robots.txt
(`--fonte-sonda`: fonte oficial ainda sem conector, do catálogo `freoa_verifica.sondas`; só com `--sonda` e `--url`.
Host de nível B do catálogo é recusado salvo `--confirmado-por-titular`; nunca se sobrescreve um `.captura.json`.)
Hosts de fontes em FONTES_BARRADAS são recusados antes do transporte em ambos os modos (sonda e fixture),
inclusive por --conector e com qualquer modo de UA; a confirmação de host B não remove essa barreira.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from freoa_verifica.captura import (
    UA_MODOS, capturar, conferir_pendentes, extensao_prevista, importar_fixture_offline, nomes_ocupados, registrar_fixture,
    validar_pasta)
from freoa_verifica.connectors.base import Unavailable, registry
from freoa_verifica.sondas import FONTES_SONDA

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"


def _recusar_chave_existente(chave: str, rel: str, extensao: str | None = None) -> None:
    """Chave já inventariada no manifesto, ou arquivo de destino já existente (inclusive um diretório no caminho exato
    previsto do corpo ou do recibo): recusa ANTES do pedido (`registrar_fixture` recusaria só depois da rede)."""
    manifesto = FIXTURES / "FIXTURES.json"
    if manifesto.is_file():
        dados = json.loads(manifesto.read_text(encoding="utf-8"))
        if chave in dados or f"{chave}__captura" in dados:
            raise ValueError(f"chave já existe no manifesto: {chave} (nenhum pedido foi feito)")
    if nomes_ocupados(FIXTURES / rel, chave, extensao):  # sem distinguir maiúsculas (no Windows `R.zip` é `r.zip`)
        raise ValueError(f"arquivo de destino já existe: {rel}/{chave}.* (nenhum pedido foi feito)")


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if "--importar-offline" in args_in:
        off = argparse.ArgumentParser(description="Importa par recibo/corpo Câmara sem rede (C16)")
        off.add_argument("--importar-offline", type=Path, required=True, metavar="RECIBO")
        off.add_argument("--corpo", type=Path, required=True)
        off.add_argument("--origem-recibo", type=Path)
        off.add_argument("--chave", required=True)
        a = off.parse_args(args_in)
        try:
            reg = importar_fixture_offline(a.importar_offline, a.corpo, a.chave, FIXTURES, a.origem_recibo)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        print(f"offline {reg.bytes} bytes sha256={reg.sha256}")
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    origem = ap.add_mutually_exclusive_group(required=True)
    origem.add_argument("--conector", choices=sorted(registry()))
    origem.add_argument("--fonte-sonda", dest="fonte_sonda", choices=sorted(FONTES_SONDA),
                        help="fonte oficial sem conector (só com --sonda e --url)")
    alvo = ap.add_mutually_exclusive_group(required=True)
    alvo.add_argument("--consulta", help='JSON da consulta: tjdft {"query","pagina","tamanho","extras"}; tjsp {"termo","pagina"}; '
                      'stj {"alvo":"conjunto"} ou {"alvo":"recurso","conjunto","recurso","arquivo"}')
    alvo.add_argument("--url", help="GET simples; a URL deve estar na allowlist do conector")
    ap.add_argument("--chave", help="chave da fixture (obrigatória sem --sonda)")
    ap.add_argument("--pasta", help="subpasta da fixture em tests/fixtures (padrão: o id do conector); ex.: stj_integras/2023-s1")
    ap.add_argument("--sonda", action="store_true", help="grava fora do repositório; não toca o manifesto")
    ap.add_argument("--saida", type=Path, help="diretório da sonda (obrigatório com --sonda)")
    ap.add_argument("--user-agent", dest="user_agent", choices=UA_MODOS, default="conector")
    ap.add_argument("--confirmado-por-titular", dest="confirmado_por_titular", action="store_true",
                    help="libera a sonda em host de nível B (confirmação documental pendente); fica registrado no "
                         ".captura.json; só com --fonte-sonda")
    args = ap.parse_args(argv)
    if args.confirmado_por_titular and args.fonte_sonda is None:
        ap.error("--confirmado-por-titular só vale com --fonte-sonda")
    if args.pasta is not None and args.sonda:
        ap.error("--pasta só vale sem --sonda")
    if args.fonte_sonda is not None:
        if not args.sonda:
            ap.error("--fonte-sonda exige --sonda")
        if args.url is None:
            ap.error("--fonte-sonda exige --url")
    try:
        consulta = None
        if args.consulta is not None:
            consulta = json.loads(args.consulta)
            if not isinstance(consulta, dict):
                raise ValueError("a consulta deve ser um objeto JSON")
        comum = {"url": args.url, "user_agent": args.user_agent, "chave": args.chave, "fonte_sonda": args.fonte_sonda,
                 "confirmado_por_titular": args.confirmado_por_titular}
        if args.sonda:
            if args.saida is None:
                ap.error("--sonda exige --saida")
            saida = args.saida.resolve()
            if saida == REPO or REPO in saida.parents:
                ap.error("--saida deve ficar fora do repositório")
            reg = capturar(args.conector, consulta, destino=saida, sonda=True, **comum)
        else:
            if not args.chave:
                ap.error("sem --sonda, --chave é obrigatória")
            if args.pasta is not None:  # antes de qualquer pedido: pasta inválida só falharia depois da rede
                validar_pasta(args.pasta, FIXTURES)
            _recusar_chave_existente(args.chave, args.pasta or args.conector, extensao_prevista(args.conector, consulta, args.url))
            conferir_pendentes(FIXTURES)  # diário pendente inválido: recusa antes da espera e do pedido
            with tempfile.TemporaryDirectory() as tmp:
                reg = capturar(args.conector, consulta, destino=Path(tmp), sonda=False, **comum)
                if not reg.unavailable:
                    registrar_fixture(reg, args.chave, FIXTURES, pasta=args.pasta)
    except Unavailable as exc:
        print(f"unavailable({exc.reason})", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    if reg.unavailable:
        print(f"unavailable({reg.motivo})", file=sys.stderr)
        return 1
    print(f"{reg.status} {reg.bytes} bytes sha256={reg.sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
