"""CLI `fv` — espelho 1:1 da fachada de serviço."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from freoa_verifica import __version__
from freoa_verifica.service import Verifica


def _safe_print(text: str) -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        sys.stdout.buffer.write((text + "\n").encode(enc, errors="replace"))


def _print_result(data: Any, *, as_json: bool, titulo: str | None = None) -> int:
    if as_json:
        _safe_print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if titulo:
        _safe_print(titulo)
        _safe_print("-" * len(titulo))
    _print_humano(data)
    return 0


def _print_humano(data: Any, indent: int = 0) -> None:
    pad = "  " * indent
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                _safe_print(f"{pad}{k}:")
                _print_humano(v, indent + 1)
            else:
                _safe_print(f"{pad}{k}: {v}")
    elif isinstance(data, list):
        for i, item in enumerate(data):
            _safe_print(f"{pad}- [{i}]")
            _print_humano(item, indent + 1)
    else:
        _safe_print(f"{pad}{data}")


def _read_texto(path: str | None) -> str:
    if path and path != "-":
        return Path(path).read_text(encoding="utf-8")
    return sys.stdin.read()


def _add_json_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="saída em JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fv",
        description="FREOA Verifica — verificação de citações contra fontes oficiais",
    )
    parser.add_argument("--version", action="version", version=f"freoa-verifica {__version__}")
    parser.add_argument(
        "--home",
        default=None,
        help="diretório de dados (padrão: FV_HOME ou pasta do sistema)",
    )
    parser.add_argument(
        "--sem-registro",
        action="store_true",
        help="registro sem_conteudo (já é o padrão desde a 1.2.0; mantida por compatibilidade)",
    )
    parser.add_argument(
        "--registro-completo",
        action="store_true",
        help="grava citação, trecho e evidência textual nas execuções (padrão: sem_conteudo; também FV_REGISTRO=completo)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("captura", help="captura avulsa por navegador identificado (0098)")
    p.add_argument("--navegador", required=True, metavar="URL")
    p = sub.add_parser("config", help="opções locais do home")
    p.add_argument("--planalto-navegador", choices=("ligado", "desligado"))
    p.add_argument("--registrar-mcp", nargs="+", metavar="DESTINO",
                   choices=("claude_desktop", "claude_code", "codex"),
                   help="registra o servidor MCP: claude_desktop, claude_code, codex (idempotente, com backup)")

    p = sub.add_parser("sessao", help="sessão assistida no terminal do titular (0089)")
    p.add_argument("fonte", choices=("planalto", "normas_leg"))
    p.add_argument("--alvo")
    p.add_argument("--navegador", choices=("brave", "chrome", "edge"))

    p = sub.add_parser("reabrir-normas-leg", help="reabrir somente o portão automático local (0087, pendência 24)")
    p.add_argument("--decisao", required=True)

    p = sub.add_parser("busca", help="buscar legislação")
    p.add_argument("q")
    p.add_argument("--fonte")
    p.add_argument("--data")
    p.add_argument("--limite", type=int, default=10)
    p.add_argument("--cursor")
    _add_json_flag(p)

    p = sub.add_parser("lei", help="obter dispositivo (texto da redação)")
    p.add_argument("citacao", nargs="?")
    p.add_argument("--work-id")
    p.add_argument("--caminho")
    p.add_argument("--data")
    p.add_argument("--integral", action="store_true",
                   help="dispositivo com incisos, parágrafos e alíneas (abrangencia=integral; decisão 0091)")
    _add_json_flag(p)

    p = sub.add_parser("resolve", help="resolver citação (work_id e caminho)")
    p.add_argument("citacao")
    _add_json_flag(p)

    p = sub.add_parser("historico", help="histórico temporal do dispositivo")
    p.add_argument("citacao")
    _add_json_flag(p)

    p = sub.add_parser("verifica", help="verificar citação")
    p.add_argument("citacao")
    p.add_argument("--trecho")
    p.add_argument("--data")
    p.add_argument("--modo", default="literal")
    p.add_argument("--proposicao")
    _add_json_flag(p)

    p = sub.add_parser("verifica-texto", help="extrair e verificar citações de um texto")
    p.add_argument("arquivo", nargs="?", help="arquivo ou - para stdin")
    p.add_argument("--data")
    _add_json_flag(p)

    p = sub.add_parser("juris", help="pesquisar jurisprudência")
    p.add_argument("q")
    p.add_argument("--tribunais", nargs="*")
    p.add_argument("--desde")
    p.add_argument("--ate")
    p.add_argument("--autoridade-min")
    p.add_argument("--limite", type=int, default=10)
    p.add_argument("--cursor")
    _add_json_flag(p)

    p = sub.add_parser("decisao", help="obter texto de decisão")
    p.add_argument("id")
    p.add_argument("--parte", default="ementa")
    p.add_argument("--max-chars", type=int, default=8000)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--tribunal", default=None, help="tribunal do identificador oficial (desfaz colisões)")
    _add_json_flag(p)

    p = sub.add_parser("cvm", help="buscar normas CVM")
    p.add_argument("q")
    p.add_argument("--tipo")
    _add_json_flag(p)

    p = sub.add_parser("bcb", help="buscar normas BCB/CMN")
    p.add_argument("q")
    p.add_argument("--tipo")
    _add_json_flag(p)

    p = sub.add_parser("evidencia", help="obter evidência de captura")
    p.add_argument("capture_id")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--max-chars", type=int, default=4000)
    _add_json_flag(p)

    p = sub.add_parser("fontes", help="listar fontes e saúde")
    _add_json_flag(p)

    p = sub.add_parser("sync", help="sincronizar índices/listas (não disponível via MCP)")
    p.add_argument("fontes", nargs="*")
    p.add_argument("--desde")
    p.add_argument("--semente", action="store_true", help="sincronizar corpus semente")
    p.add_argument("--fontes", dest="fontes_flag", nargs="*", help="filtrar fontes (semente)")
    p.add_argument("--max-itens", type=int, default=None, help="limite por fonte; STJ: por recurso mensal")
    _add_json_flag(p)

    p = sub.add_parser("bench", help="benchmark contra gold.jsonl")
    p.add_argument("--gold", required=True, help="caminho do gold.jsonl")
    p.add_argument("--saida", default=None, help="diretório para bench-report.json e .md")
    _add_json_flag(p)

    p = sub.add_parser("doctor", help="verificar instalação, banco e rede")
    p.add_argument("--offline", action="store_true")
    _add_json_flag(p)

    p = sub.add_parser("serve-mcp", help="iniciar servidor MCP")
    p.add_argument("--http", action="store_true")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--token", default=None, help="bearer (obrigatório com host não local)")

    p = sub.add_parser("serve-api", help="iniciar API REST")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--token", default=None)

    p = sub.add_parser("snapshot", help="exportar/instalar snapshot de corpus")
    snap = p.add_subparsers(dest="snap_cmd", required=True)
    pe = snap.add_parser("export")
    pe.add_argument("destino", nargs="?", default=None)
    pe.add_argument("--arquivo-unico", action="store_true", help="gerar tar.gz e checksum externo")
    pe.add_argument("--saida", default=None, help="diretório de saída (alternativa ao destino posicional)")
    _add_json_flag(pe)
    pi = snap.add_parser("install")
    pi.add_argument("origem", nargs="?", default=None)
    pi.add_argument("--arquivo", default=None, help="caminho local do snapshot")
    pi.add_argument("--url", default=None, help="URL de asset de release GitHub")
    pi.add_argument("--aceitar-nao-vinculado", action="store_true")
    _add_json_flag(pi)
    pf = snap.add_parser("info")
    pf.add_argument("origem", nargs="?")
    _add_json_flag(pf)

    p = sub.add_parser("acervo", help="manutenção do acervo local")
    ac = p.add_subparsers(dest="acervo_cmd", required=True)
    pcarga = ac.add_parser("carregar", help="carga federal retomável, sem verificação")
    pcarga.add_argument("--fase", required=True, choices=("nucleo", "leis"))
    pcarga.add_argument("--ate", type=float)
    pcarga.add_argument("--limite", type=int)
    _add_json_flag(pcarga)
    pcob = ac.add_parser("cobertura", help="cobertura de capturas no índice federal")
    _add_json_flag(pcob)
    ppm = ac.add_parser("indice-filtros-decisoes",
                        help="cria o índice de filtros do índice de decisões (acelera a busca em acervo grande)")
    _add_json_flag(ppm)
    pi = ac.add_parser("indexar-federal", help="indexa candidatos federais; exige listagem completa")
    pi.add_argument("--nucleo", action="store_true", help="semeia o núcleo por normas.leg.br")
    _add_json_flag(pi)
    pct = ac.add_parser("cotejar", help="coleta maior-detalhe para cotejo, sem alterar o acervo")
    alvo = pct.add_mutually_exclusive_group(required=True)
    alvo.add_argument("--nucleo", action="store_true")
    alvo.add_argument("--obra", nargs=3, metavar=("ESPECIE", "NUMERO", "ANO"))
    pct.add_argument("--renovar", action="store_true", help="nova obtenção, somente com --obra")
    _add_json_flag(pct)
    pcc = ac.add_parser("concordancia", help="relatório de concordância Planalto x cotejo guardado (somente leitura)")
    pcc.add_argument("--obra", nargs=3, metavar=("ESPECIE", "NUMERO", "ANO"))
    _add_json_flag(pcc)
    ps = ac.add_parser("ressincronizar-situacao", help="relê a situação cadastral dos atos CVM/BCB/CMN (C2)")
    _add_json_flag(ps)
    pr = ac.add_parser("reconstruir", help="reconstrói os derivados do home numa cópia e troca o banco (C6)")
    pr.add_argument("--com-situacao", action="store_true", help="relê também a situação das obras (exige rede)")
    _add_json_flag(pr)

    pn = ac.add_parser("renovar", help="recaptura as obras legislativas com captura mais antiga que --dias (0091; "
                                       "agende para não chegar à captura desatualizada de 30 dias)")
    pn.add_argument("--dias", type=int, default=21, help="idade mínima da captura canônica (padrão: 21)")
    pn.add_argument("--limite", type=int, default=None, help="máximo de obras por execução")
    _add_json_flag(pn)

    prv = ac.add_parser("revalidar", help="lê metadados normas.leg das obras federais e marca renovação pendente (0091A)")
    prv.add_argument("--limite", type=int, default=None, help="máximo de obras por execução")
    _add_json_flag(prv)

    pab = ac.add_parser("abrir-normas-leg", help="grava escopo do home e reabre o host normas.leg.br (0091A)")
    pab.add_argument("--decisao", required=True, help="texto da decisão que autoriza a reabertura")
    pab.add_argument("--liberar-recursos-do-parser", action="store_true",
                     help="libera também os bloqueios por recurso causados pela leitura antiga de encoding (0093)")
    _add_json_flag(pab)

    psem = ac.add_parser("semana", help="avalia a semana de manutenção (D2)")
    _add_json_flag(psem)

    pmt = ac.add_parser("manter", help="revalida e renova o acervo; grava manutencao.json (0091A)")
    pmt.add_argument("--dias", type=int, default=21, help="idade mínima da captura para renovação (padrão: 21)")
    pmt.add_argument("--limite", type=int, default=None, help="máximo de obras por execução")
    _add_json_flag(pmt)

    pag = ac.add_parser("agendar", help="agenda execução diária de fv acervo manter (0091A)")
    acao = pag.add_mutually_exclusive_group(required=True)
    acao.add_argument("--instalar", action="store_true")
    acao.add_argument("--remover", action="store_true")
    acao.add_argument("--mostrar", action="store_true")
    pag.add_argument("--hora", default="05:43", metavar="HH:MM", help="horário diário (padrão: 05:43)")
    pag.add_argument("--intervalo-horas", type=int, default=2, help="repetição a cada N horas (padrão: 2)")
    _add_json_flag(pag)

    pc = ac.add_parser("conferir", help="bateria do snapshot: confere o acervo (somente leitura; decisão 0057)")
    pc.add_argument("--home", dest="home_conferir", default=None, metavar="DIR", help="diretório de dados a conferir")
    pc.add_argument("--manifesto", default=None, metavar="ARQ", help="compara com manifesto congelado")
    pc.add_argument("--pos-instalacao", action="store_true",
                    help="acervo instalado de snapshot: exige ausência de sync_state e compara só o conteúdo")
    pc.add_argument("--gravar-manifesto", default=None, metavar="ARQ", help="grava o manifesto congelado do recorte")
    pc.add_argument("--recorte-desde", default=None, metavar="DATA", help="AAAA-MM-DD; início do recorte declarado")
    pc.add_argument("--recorte-ate", default=None, metavar="DATA", help="AAAA-MM-DD; fim do recorte declarado")
    pc.add_argument("--estrito", action="store_true", help="pendências do sync_state também falham")
    pc.add_argument("--sem-blobs", action="store_true",
                    help="não confere existência, tamanho e sha256 dos blobs das capturas; resultado fica 'parcial'")
    _add_json_flag(pc)

    p = sub.add_parser("runs", help="gerenciar execuções registradas")
    runs = p.add_subparsers(dest="runs_cmd", required=True)
    pp = runs.add_parser("purgar", help="reconstruir o banco sem execuções anteriores a DATA")
    pp.add_argument("--antes", required=True, metavar="DATA", help="AAAA-MM-DD")
    pp.add_argument("--apagar-original", action="store_true",
                    help="apaga o banco original (movido para purgados/) após a troca bem-sucedida; sem a opção, o original fica para exclusão manual")
    _add_json_flag(pp)

    p = sub.add_parser("camara", help="instrumento da rota Câmara (decisão 0080): ativação, reabertura, inventário")
    cam = p.add_subparsers(dest="camara_cmd", required=True)
    pa = cam.add_parser("ativar", help="fluxo de pré-condições: --capturar (robots e termo) e depois --registrar")
    fase = pa.add_mutually_exclusive_group(required=True)
    fase.add_argument("--capturar", action="store_true", help="etapas 1-2: robots e termo (exceção administrativa)")
    fase.add_argument("--registrar", action="store_true", help="etapas 3-4: confere a revisão do auditor e ativa")
    pa.add_argument("--revisao", metavar="ARQ", help="arquivo de revisão do auditor (com o hash do termo conferido)")
    pa.add_argument("--reserva", action="store_true", help="modo reserva (D6): nada em stdout, stderr ou código de saída")
    pa.add_argument("--saida-privada", dest="saida_privada", metavar="ARQ",
                    help="arquivo do guardião que recebe o resultado integral no modo reserva")
    pr = cam.add_parser("reabrir", help="reabertura registrada de host (decisão) ou de recurso (revisão)")
    pr.add_argument("--host")
    pr.add_argument("--decisao", help="identificador da decisão que reabre o host")
    pr.add_argument("--url")
    pr.add_argument("--revisao-recurso", dest="revisao_recurso", help="identificador da revisão do recurso")
    pi = cam.add_parser("inventariar", help="obtém normas (espécie, número, ano) pela cadeia de descoberta")
    pi.add_argument("normas", help="JSON: [{\"kind\": \"lei\", \"number\": \"6404\", \"year\": 1976}]")
    pi.add_argument("--destino", required=True)
    pi.add_argument("--reserva", action="store_true", help="modo reserva (D6): nada em stdout, stderr ou código de saída")
    pi.add_argument("--saida-privada", dest="saida_privada", metavar="ARQ",
                    help="arquivo do guardião que recebe o resultado integral no modo reserva")
    pi.add_argument("--chave-hmac", dest="chave_hmac", metavar="ARQ", help="chave de 256 bits do guardião (compromisso HMAC)")
    pe = cam.add_parser("estado", help="ativação, bloqueios e política de robots vigentes")
    pe.add_argument("--reserva", action="store_true", help="modo reserva (D6): nada em stdout, stderr ou código de saída")
    pe.add_argument("--saida-privada", dest="saida_privada", metavar="ARQ",
                    help="arquivo do guardião que recebe o resultado integral no modo reserva")

    return parser


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    if args.sem_registro and args.registro_completo:
        parser.error("--sem-registro e --registro-completo são excludentes")
    registro = "completo" if args.registro_completo else ("sem_conteudo" if args.sem_registro else None)

    if args.cmd == "config" and args.registrar_mcp:
        if args.planalto_navegador is not None:
            parser.error("--registrar-mcp não se combina com --planalto-navegador; rode um de cada vez")
        from freoa_verifica import registro_mcp

        resultado = registro_mcp.registrar(set(args.registrar_mcp), registro_mcp.comando_servidor(home=args.home))
        _print_result({"registrar_mcp": resultado}, as_json=True)
        if any(v.startswith("falhou:") for v in resultado.values()):
            raise SystemExit(2)
        return

    if args.cmd in {"captura", "config"}:
        from freoa_verifica.assistida.automatizada import config_ler, config_gravar
        from freoa_verifica.assistida.ambiente import RecusaSessao
        from freoa_verifica.connectors.base import Unavailable
        from freoa_verifica.transport import capturar_navegador
        try:
            if args.cmd == "config":
                if args.planalto_navegador is not None:
                    config_gravar(args.home, args.planalto_navegador == "ligado")
                data = {"planalto_navegador": config_ler(args.home)}
            else:
                resp = capturar_navegador(args.navegador, home=Path(args.home) if args.home else None)
                data = {"status": "capturado", "recibo": resp.navegador_automatizado}
            _print_result(data, as_json=True)
            return
        except (Unavailable, RecusaSessao, OSError) as exc:
            motivo = exc.reason if isinstance(exc, Unavailable) else str(exc) if isinstance(exc, RecusaSessao) else type(exc).__name__
            _print_result({"status": "unavailable", "motivo": motivo}, as_json=True)
            raise SystemExit(2) from None

    if args.cmd == "sessao":
        from freoa_verifica.assistida.sessao import executar

        raise SystemExit(executar(args))

    if args.cmd == "reabrir-normas-leg":
        from freoa_verifica.assistida.terminal import conferir_terminal
        from freoa_verifica.assistida.ambiente import RecusaSessao
        from freoa_verifica.connectors.normas_leg import NormasPortao
        from freoa_verifica.store.db import data_home

        try:
            conferir_terminal()
            if input("Digite REABRIR para reabrir normas_leg no home indicado: ").strip() != "REABRIR":
                raise RecusaSessao("REABERTURA_NAO_CONFIRMADA")
            portao = NormasPortao(None, home=Path(args.home).resolve() if args.home else data_home())
            portao.reabrir(args.decisao)
            _safe_print("Portão normas_leg reaberto; nenhuma requisição emitida.")
            return
        except RecusaSessao as exc:
            _safe_print(str(exc))
            raise SystemExit(2) from None

    if args.cmd == "camara":
        from freoa_verifica.camara_instrumento import executar

        if getattr(args, "reserva", False) and not getattr(args, "saida_privada", None):
            parser.error("--reserva exige --saida-privada (o resultado integral vai só ao arquivo do guardião)")

        raise SystemExit(executar(args))

    if args.cmd == "serve-mcp":
        from freoa_verifica.mcp_server import run_server

        run_server(http=args.http, host=args.host, port=args.port, home=args.home,
                   token=args.token, registro=registro)
        return

    if args.cmd == "serve-api":
        from freoa_verifica.rest import run_api

        run_api(host=args.host, port=args.port, token=args.token, home=args.home, registro=registro)
        return

    if args.cmd == "acervo" and args.acervo_cmd == "semana":
        from freoa_verifica.acervo_semana import semana
        from freoa_verifica.store.db import data_home

        data = semana(Path(args.home) if args.home else data_home())
        _print_result(data, as_json=as_json, titulo="Semana de manutenção")
        raise SystemExit(0 if data["status"] == "aprovada" else 1)

    if args.cmd == "acervo" and args.acervo_cmd == "conferir":
        # Fora de `Verifica`: ele migra o banco e grava registro; a bateria é só leitura.
        from freoa_verifica import bateria
        from freoa_verifica.store.db import data_home

        data = bateria.executar(
            args.home_conferir or args.home or data_home(), manifesto=args.manifesto,
            gravar=args.gravar_manifesto, estrito=args.estrito,
            recorte={"desde": args.recorte_desde, "ate": args.recorte_ate}, sem_blobs=args.sem_blobs,
            pos_instalacao=args.pos_instalacao)
        _print_result(data, as_json=as_json, titulo="Bateria do acervo")
        raise SystemExit({"ok": 0, "parcial": 2}.get(data["status"], 1))

    if args.cmd == "acervo" and args.acervo_cmd == "concordancia":
        # Fora de `Verifica`: abre o banco com mode=ro; sem rede, sem escrita (tcol4).
        from freoa_verifica import cotejo_relatorio
        from freoa_verifica.connectors.base import Unavailable
        from freoa_verifica.store.db import data_home

        try:
            data = cotejo_relatorio.relatorio(Path(args.home) if args.home else data_home(),
                                              obra=tuple(args.obra) if args.obra else None)
        except Unavailable as exc:
            parser.error(exc.reason)
        _print_result(data, as_json=as_json, titulo="Concordância do acervo")
        raise SystemExit({"ok": 0, "banco_ausente": 1}.get(data["status"], 2))

    if args.cmd == "acervo" and args.acervo_cmd == "cotejar":
        from freoa_verifica import cotejo
        from freoa_verifica.connectors.base import Unavailable
        from freoa_verifica.connectors.normas_leg import NormasLegConnector, identidade
        from freoa_verifica.store.db import connect, data_home

        if args.renovar and args.nucleo:
            parser.error("--renovar exige --obra")
        try:
            if args.nucleo:
                entradas = cotejo.entradas_nucleo()
            else:
                especie, numero, ano = args.obra
                key = identidade({"tipo": especie, "numero": numero, "ano": ano})
                entradas = [{"especie": key.kind, "numero": key.number, "ano": key.year,
                             "conferir": False, "rotulo": " ".join(args.obra)}]
        except (ValueError, Unavailable) as exc:
            parser.error(exc.reason if isinstance(exc, Unavailable) else str(exc))
        home = Path(args.home) if args.home else data_home()
        conn = connect(home / "verifica.sqlite3")
        try:
            resumo = cotejo.coletar(conn, NormasLegConnector(home=home), entradas,
                                    home=home, renovar=args.renovar)
            _print_result(resumo, as_json=as_json)
            raise SystemExit(0 if resumo["status"] == "ok" else 2)
        finally:
            conn.close()

    if args.cmd == "acervo" and args.acervo_cmd == "indexar-federal":
        from dataclasses import asdict

        from freoa_verifica.connectors.base import Unavailable
        from freoa_verifica.connectors.senado import SenadoConnector
        from freoa_verifica.indice_federal import IndexacaoParcial, indexar
        from freoa_verifica.store.db import connect, data_home

        home = Path(args.home) if args.home else data_home()
        conn = connect(home / "verifica.sqlite3")
        try:
            if args.nucleo:
                from freoa_verifica.connectors.normas_leg import NormasLegConnector
                from freoa_verifica.indice_federal import semear_nucleo

                resumo_nucleo = semear_nucleo(conn, NormasLegConnector(home=home))
                _print_result({"status": "ok" if resumo_nucleo.completo else "parcial",
                               **asdict(resumo_nucleo)}, as_json=as_json)
                if not resumo_nucleo.completo:
                    raise SystemExit(2)
                return
            resumo = indexar(conn, SenadoConnector())
            _print_result({"status": "ok", **asdict(resumo)}, as_json=as_json)
        except (Unavailable, IndexacaoParcial) as exc:
            indisponivel = isinstance(exc, Unavailable)
            _print_result({"status": "unavailable" if indisponivel else "parcial",
                           "motivo": exc.reason if indisponivel else str(exc)}, as_json=as_json)
            raise SystemExit(2) from None
        finally:
            conn.close()
        return

    with Verifica(home=args.home, registro=registro) as svc:
        if args.cmd == "runs":
            data = svc.purgar_execucoes(args.antes, apagar_original=args.apagar_original)
            _print_result(data, as_json=as_json, titulo="Purga de execuções")
            raise SystemExit(0 if data.get("status") == "ok" else 1)

        if args.cmd == "busca":
            data = svc.buscar_legislacao(
                args.q, fonte=args.fonte, data=args.data, limite=args.limite, cursor=args.cursor
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Busca de legislação"))

        if args.cmd == "lei":
            data = svc.obter_dispositivo(
                citacao=args.citacao,
                work_id=args.work_id,
                caminho=args.caminho,
                data=args.data,
                abrangencia="integral" if getattr(args, "integral", False) else "dispositivo",
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Dispositivo"))

        if args.cmd == "resolve":
            data = svc.resolver_citacao(args.citacao)
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Resolução"))

        if args.cmd == "historico":
            data = svc.historico_dispositivo(args.citacao)
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Histórico"))

        if args.cmd == "verifica":
            data = svc.verificar_citacao(
                args.citacao,
                trecho=args.trecho,
                data=args.data,
                modo=args.modo,
                proposicao=args.proposicao,
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Verificação"))

        if args.cmd == "verifica-texto":
            texto = _read_texto(args.arquivo)
            data = svc.verificar_texto(texto, data=args.data)
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Verificação de texto"))

        if args.cmd == "juris":
            data = svc.pesquisar_jurisprudencia(
                args.q,
                tribunais=args.tribunais,
                desde=args.desde,
                ate=args.ate,
                autoridade_min=args.autoridade_min,
                limite=args.limite,
                cursor=args.cursor,
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Jurisprudência"))

        if args.cmd == "decisao":
            data = svc.obter_decisao(
                args.id, parte=args.parte, max_chars=args.max_chars, offset=args.offset,
                tribunal=args.tribunal,
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Decisão"))

        if args.cmd == "cvm":
            data = svc.buscar_normas_cvm(args.q, tipo=args.tipo)
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Normas CVM"))

        if args.cmd == "bcb":
            data = svc.buscar_normas_bcb(args.q, tipo=args.tipo)
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Normas BCB"))

        if args.cmd == "evidencia":
            data = svc.obter_evidencia(
                args.capture_id, offset=args.offset, max_chars=args.max_chars
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Evidência"))

        if args.cmd == "fontes":
            data = svc.listar_fontes()
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Fontes"))

        if args.cmd == "sync":
            fontes = getattr(args, "fontes_flag", None) or args.fontes or None
            data = svc.sincronizar(
                fontes=fontes,
                desde=args.desde,
                semente=bool(getattr(args, "semente", False)),
                max_itens=getattr(args, "max_itens", None),
            )
            raise SystemExit(_print_result(data, as_json=as_json, titulo="Sincronização"))

        if args.cmd == "bench":
            from freoa_verifica.bench import markdown_table

            data = svc.bench(args.gold)
            saida = getattr(args, "saida", None)
            if saida:
                out = Path(saida)
                out.mkdir(parents=True, exist_ok=True)
                (out / "bench-report.json").write_text(
                    json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8",
                )
                (out / "bench-report.md").write_text(
                    markdown_table(data), encoding="utf-8"
                )
                data = {**data, "relatorios": {"json": str(out / "bench-report.json"), "md": str(out / "bench-report.md")}}
            if as_json:
                raise SystemExit(_print_result(data, as_json=True))
            _safe_print(markdown_table(data))
            raise SystemExit(0 if data.get("status") == "ok" else 1)

        if args.cmd == "doctor":
            data = svc.doctor(offline=args.offline)
            code = 0 if data.get("status") == "ok" else 1
            _print_result(data, as_json=as_json, titulo="Diagnóstico")
            raise SystemExit(code)

        if args.cmd == "snapshot":
            if args.snap_cmd == "export":
                dest = args.saida or args.destino
                if not dest:
                    parser.error("snapshot export exige destino ou --saida")
                if args.arquivo_unico:
                    if not str(dest).endswith(".tar.gz"):
                        parser.error("--arquivo-unico exige destino com extensão .tar.gz")
                data = svc.snapshot_export(dest)
            elif args.snap_cmd == "install":
                arquivo = args.arquivo or args.origem
                data = svc.snapshot_install(arquivo, url=args.url, aceitar_nao_vinculado=args.aceitar_nao_vinculado)
            else:
                data = svc.snapshot_info(args.origem)
            codigo = _print_result(data, as_json=as_json, titulo="Snapshot")
            # Recusa ou falha de instalação não sai com sucesso (auditoria 1.2.0, L3).
            raise SystemExit(codigo or (1 if isinstance(data, dict) and data.get("status") == "erro" else 0))

        if args.cmd == "acervo":
            if args.acervo_cmd == "cobertura":
                from freoa_verifica.carga import cobertura

                _print_result(cobertura(svc.conn), as_json=as_json, titulo="Cobertura de capturas")
                raise SystemExit(0)
            if args.acervo_cmd == "indice-filtros-decisoes":
                from freoa_verifica.store.repo import criar_indice_filtros_decisoes

                try:
                    data = criar_indice_filtros_decisoes(svc.conn)
                except sqlite3.Error as exc:  # `criar` já responde `indisponivel` aos erros do SQLite; aqui só a interrupção
                    data = {"status": "erro", "detalhe": f"{type(exc).__name__}: {exc}"}
                _print_result(data, as_json=as_json, titulo="Índice de filtros do índice de decisões")
                raise SystemExit(0 if data.get("status") == "ok" else 1)
            if args.acervo_cmd == "carregar":
                from dataclasses import asdict

                from freoa_verifica.carga import carregar
                from freoa_verifica.orcamento_planalto import Orcamento

                try:
                    rel = carregar(svc, svc.conn, Orcamento(svc.home / "orcamento_planalto.json"),
                                   args.fase, args.ate, limite=args.limite)
                except ValueError as exc:
                    parser.error(str(exc))
                _print_result(asdict(rel), as_json=as_json, titulo="Carga de diplomas")
                completa = not rel.pendentes and not rel.retidos and rel.interrompido is None
                raise SystemExit(0 if completa or rel.interrompido == "ate" else 2)
            if args.acervo_cmd == "ressincronizar-situacao":
                data = svc.ressincronizar_situacao()
                codigo = _print_result(data, as_json=as_json, titulo="Situação das obras")
                raise SystemExit(codigo or (0 if data.get("status") == "ok" else 1))  # parcial/indisponível (F-23)
            if args.acervo_cmd == "renovar":
                data = svc.renovar_acervo(dias=args.dias, limite=args.limite)
                _print_result(data, as_json=as_json, titulo="Renovação do acervo")
                raise SystemExit(0 if data.get("status") == "ok" else 1)  # parcial/indisponível: o agendador acusa
            if args.acervo_cmd == "revalidar":
                data = svc.revalidar_acervo(limite=args.limite)
                _print_result(data, as_json=as_json, titulo="Revalidação do acervo")
                raise SystemExit(0 if data.get("status") == "ok" else 1)
            if args.acervo_cmd == "abrir-normas-leg":
                data = svc.abrir_normas_leg(args.decisao, liberar_recursos_do_parser=args.liberar_recursos_do_parser)
                _print_result(data, as_json=as_json, titulo="Escopo normas.leg.br")
                raise SystemExit(0 if data.get("status") == "ok" else 1)
            if args.acervo_cmd == "manter":
                data = svc.manter_acervo(dias=args.dias, limite=args.limite)
                _print_result(data, as_json=as_json, titulo="Manutenção do acervo")
                # Parcial (algumas obras falharam) sai com 0: o agendador não marca "failed" a cada execução por uma
                # fonte instável; quem acusa é o doctor (acervo_manutencao). Nada processado sai com 1 (0092).
                raise SystemExit(0 if data.get("status") in ("ok", "parcial") else 1)
            if args.acervo_cmd == "agendar":
                from freoa_verifica import acervo_manutencao as agenda

                if args.instalar:
                    data = agenda.agendar_instalar(svc.home, args.hora, intervalo_horas=args.intervalo_horas)
                elif args.remover:
                    data = agenda.agendar_remover()
                else:
                    data = agenda.agendar_mostrar()
                _print_result(data, as_json=as_json, titulo="Agendamento do acervo")
                raise SystemExit(0 if data.get("status") in {"ok", "ausente", "nao_suportado"} else 1)
            if args.acervo_cmd == "reconstruir":
                data = svc.reconstruir_acervo(com_situacao=args.com_situacao)
                _print_result(data, as_json=as_json, titulo="Reconstrução do acervo")
                raise SystemExit(0 if data.get("status") == "ok" else 1)

    parser.error(f"comando desconhecido: {args.cmd}")


if __name__ == "__main__":
    main()
