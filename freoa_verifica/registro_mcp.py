"""Registro do servidor MCP nos clientes (`fv config --registrar-mcp`).

Destinos: Claude Desktop (JSON), Claude Code (`claude mcp add --scope user`) e Codex
(TOML). Idempotente; o conteúdo preexistente fora da entrada do projeto é preservado
byte a byte (a entrada é inserida por texto, sem reserializar o arquivo); backup antes
de qualquer edição. Entrada já existente e diferente nunca é sobrescrita.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from freoa_verifica.connectors.base import Unavailable

NOME = "freoa-verifica"
DESTINOS = ("claude_desktop", "claude_code", "codex")

Executar = Callable[[list[str]], tuple[int, str]]


class _Falha(Exception):
    pass


def comando_servidor(home: str | None = None) -> list[str]:
    """Comando absoluto do servidor MCP (clientes não herdam o PATH do ambiente virtual)."""
    exe = shutil.which("freoa-verifica-mcp")
    if exe is None:
        pasta = Path(sys.executable).parent
        for nome in ("freoa-verifica-mcp.exe", "freoa-verifica-mcp"):
            if (pasta / nome).is_file():
                exe = str(pasta / nome)
                break
    cmd = [str(Path(exe).resolve())] if exe else [sys.executable, "-m", "freoa_verifica.mcp_server"]
    if home:
        # absoluto no momento do registro: o cliente pode iniciar em outro diretório
        cmd += ["--home", str(Path(home).resolve())]
    return cmd


def caminhos_padrao() -> dict[str, Path]:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        desktop = base / "Claude" / "claude_desktop_config.json"
    elif sys.platform == "darwin":
        desktop = Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        desktop = base / "Claude" / "claude_desktop_config.json"
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    claude_code = Path(cfg) / ".claude.json" if cfg else Path.home() / ".claude.json"
    return {"claude_desktop": desktop, "codex": codex, "claude_code": claude_code}


def _executar_real(argv: list[str]) -> tuple[int, str]:
    r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",  # noqa: S603 - argv montado aqui, sem shell
                       errors="replace", timeout=60, check=False)
    return r.returncode, (r.stdout + r.stderr).strip()


def _backup(arq: Path) -> None:
    if not arq.exists():
        return
    carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
    destino = arq.with_name(f"{arq.name}.bak-{carimbo}")
    n = 1
    while destino.exists():
        destino = arq.with_name(f"{arq.name}.bak-{carimbo}-{n}")
        n += 1
    shutil.copy2(arq, destino)


BOM = b"\xef\xbb\xbf"


def _ler(arq: Path) -> tuple[bytes, str]:
    """(BOM preexistente, texto sem BOM): o BOM é reposto na gravação."""
    try:
        if not arq.exists():
            return b"", ""
        # Um único arquivo aberto; o fluxo textual preserva CR/LF e usa UTF-8
        # estrito. O prefixo só identifica o BOM a repor na gravação.
        with arq.open("rb") as arquivo:
            bom = BOM if arquivo.read(len(BOM)) == BOM else b""
            arquivo.seek(len(bom))
            with io.TextIOWrapper(arquivo, encoding="utf-8", newline="") as leitor:
                return bom, leitor.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise _Falha(f"leitura:{type(exc).__name__}") from None


def _gravar(arq: Path, texto: str, bom: bytes = b"") -> None:
    arq.parent.mkdir(parents=True, exist_ok=True)
    _backup(arq)
    _substituir(arq, texto, bom)


def _substituir(arq: Path, texto: str, bom: bytes = b"") -> None:
    """Grava atomicamente; o chamador já garantiu o backup anterior à operação."""
    arq.parent.mkdir(parents=True, exist_ok=True)
    # temporário exclusivo (O_EXCL, nome único): nunca toca arquivo vizinho preexistente
    fd, nome = tempfile.mkstemp(dir=arq.parent, prefix=arq.name + ".", suffix=".tmp")
    tmp = Path(nome)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(bom + texto.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if arq.exists():
            shutil.copymode(arq, tmp)
        os.replace(tmp, arq)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# ---------- JSON (Claude Desktop) ----------

def _fim_do_valor(texto: str, i: int) -> int:
    """Índice logo após o valor JSON que começa em `i` (varredura ciente de strings)."""
    dec = json.JSONDecoder()
    _, fim = dec.raw_decode(texto, i)
    return fim


def _pula_ws(texto: str, i: int) -> int:
    while i < len(texto) and texto[i] in " \t\r\n":
        i += 1
    return i


def _chaves_de_objeto(texto: str, i: int) -> tuple[dict[str, tuple[int, int]], int]:
    """Para o objeto em `i`: {chave: (início, fim do valor)} e índice da `}` de fechamento."""
    dec = json.JSONDecoder()
    j = _pula_ws(texto, i + 1)
    achados: dict[str, tuple[int, int]] = {}
    while texto[j] != "}":
        chave, j = dec.raw_decode(texto, j)
        j = _pula_ws(texto, j)
        j = _pula_ws(texto, j + 1)  # ':'
        ini = j
        j = _fim_do_valor(texto, j)
        achados[chave] = (ini, j)
        j = _pula_ws(texto, j)
        if texto[j] == ",":
            j = _pula_ws(texto, j + 1)
    return achados, j


def _indent(texto: str) -> str:
    for linha in texto.splitlines()[1:]:
        if linha[:1] in (" ", "\t"):
            return linha[: len(linha) - len(linha.lstrip(" \t"))]
    return "  "


def _entrada_json(comando: list[str]) -> dict:
    return {"command": comando[0], "args": list(comando[1:])}


def _inserir(texto: str, fecha: int, membro: str, vazio: bool, nivel: int, ind: str) -> str:
    """Insere `membro` (já serializado) antes da `}` em `fecha`."""
    multilinha = "\n" in texto[:fecha] and ind != ""
    if multilinha:
        # volta antes do espaço em branco que precede a '}'
        k = fecha
        while texto[k - 1] in " \t\r\n":
            k -= 1
        quebra = "\r\n" if "\r\n" in texto else "\n"
        corpo = quebra.join((ind * (nivel + 1) + ln) for ln in membro.split("\n"))
        sep = "" if vazio else ","
        return texto[:k] + sep + quebra + corpo + texto[k:]
    sep = "" if vazio else ", "
    return texto[:fecha] + sep + membro.replace("\n", "") + texto[fecha:]


def _registrar_desktop(arq: Path, comando: list[str]) -> str:
    bom, texto = _ler(arq)
    novo = _inserir_json(texto, _entrada_json(comando))
    if novo == texto:
        return "ja_registrado"
    _gravar(arq, novo, bom)
    return "registrado"


def _inserir_json(texto: str, entrada: dict) -> str:
    """Insere somente a entrada, conservando o texto preexistente."""
    if not texto.strip():
        # espaço em branco preexistente fica antes do documento (JSON o admite)
        novo = texto + json.dumps({"mcpServers": {NOME: entrada}}, indent=2, ensure_ascii=False) + "\n"
        return novo
    try:
        dados = json.loads(texto)
    except ValueError:
        raise _Falha("json_invalido") from None
    if not isinstance(dados, dict):
        raise _Falha("json_raiz_nao_objeto")
    srv = dados.get("mcpServers")
    if "mcpServers" in dados and not isinstance(srv, dict):
        raise _Falha("mcpServers_nao_objeto")
    if srv is not None and NOME in srv:
        return texto if srv[NOME] == entrada else _divergente()
    ind = _indent(texto)
    membro_entrada = json.dumps({NOME: entrada}, indent=2, ensure_ascii=False)
    top = _pula_ws(texto, 0)
    raiz, fecha_raiz = _chaves_de_objeto(texto, top)
    if srv is None:
        membro = '"mcpServers": ' + json.dumps({NOME: entrada}, indent=2, ensure_ascii=False)
        # indentação relativa: o objeto interno é re-endentado por `_inserir`
        novo = _inserir(texto, fecha_raiz, membro, vazio=not raiz, nivel=0, ind=ind)
    else:
        ini, fim = raiz["mcpServers"]
        interno, fecha = _chaves_de_objeto(texto, ini)
        membro = membro_entrada[1:-1].strip("\n")
        membro = "\n".join(ln[2:] if ln.startswith("  ") else ln for ln in membro.split("\n"))
        novo = _inserir(texto, fecha, membro, vazio=not interno, nivel=1, ind=ind)
    try:
        conferido = json.loads(novo)
    except ValueError:
        raise _Falha("insercao_invalida") from None
    if conferido.get("mcpServers", {}).get(NOME) != entrada:
        raise _Falha("insercao_invalida")
    return novo


def _divergente() -> str:
    raise _Falha("entrada_divergente")


# ---------- TOML (Codex) ----------

def _lit(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # string básica TOML: mesmos escapes


def _bloco_toml(comando: list[str]) -> str:
    args = ", ".join(_lit(a) for a in comando[1:])
    return f"[mcp_servers.{NOME}]\ncommand = {_lit(comando[0])}\nargs = [{args}]\n"


def _registrar_codex(arq: Path, comando: list[str]) -> str:
    bom, texto = _ler(arq)
    try:
        dados = tomllib.loads(texto)
    except tomllib.TOMLDecodeError:
        raise _Falha("toml_invalido") from None
    srv = dados.get("mcp_servers")
    if isinstance(srv, dict) and NOME in srv:
        esperado = {"command": comando[0], "args": list(comando[1:])}
        return "ja_registrado" if srv[NOME] == esperado else _divergente()
    if "mcp_servers" in dados and not isinstance(srv, dict):
        raise _Falha("mcp_servers_nao_tabela")
    bloco = _bloco_toml(comando)
    if not texto.strip():
        novo = texto + bloco
    else:
        quebra = "\r\n" if "\r\n" in texto else "\n"
        novo = texto + ("" if texto.endswith("\n") else quebra) + quebra + bloco.replace("\n", quebra)
    try:
        conferido = tomllib.loads(novo)
    except tomllib.TOMLDecodeError:
        raise _Falha("insercao_invalida") from None
    if conferido["mcp_servers"][NOME] != {"command": comando[0], "args": list(comando[1:])}:
        raise _Falha("insercao_invalida")
    _gravar(arq, novo, bom)
    return "registrado"


# ---------- Claude Code ----------

def _entrada_claude(arq: Path) -> dict | None:
    """Entrada do escopo de usuário (`mcpServers` na raiz) de ~/.claude.json, ou None."""
    _, texto = _ler(arq)
    if not texto.strip():
        return None
    try:
        dados = json.loads(texto)
    except ValueError:
        raise _Falha("json_invalido") from None
    if not isinstance(dados, dict):
        raise _Falha("json_raiz_nao_objeto")
    srv = dados.get("mcpServers")
    if "mcpServers" not in dados:
        return None
    if not isinstance(srv, dict):
        raise _Falha("mcpServers_nao_objeto")
    if NOME not in srv:
        return None
    achada = srv[NOME]
    if not isinstance(achada, dict):
        raise _Falha("entrada_divergente")
    return achada


def _confere_claude(achada: dict, comando: list[str]) -> bool:
    args = achada.get("args")
    env = achada.get("env", {})
    return (set(achada) <= {"type", "command", "args", "env"}
            and achada.get("type") == "stdio"
            and isinstance(achada.get("command"), str)
            and achada["command"] == comando[0]
            and isinstance(args, list)
            and all(isinstance(arg, str) for arg in args)
            and isinstance(env, dict)
            and env == {}
            and args == comando[1:])


def _registrar_claude_code(arq: Path, comando: list[str], executar: Executar, claude: str | None) -> str:
    if not claude:
        raise _Falha("claude_nao_encontrado")
    achada = _entrada_claude(arq)  # só o escopo de usuário; entrada local não conta
    if achada is not None:
        return "ja_registrado" if _confere_claude(achada, comando) else _divergente()
    existia = arq.exists()
    bom, texto = _ler(arq)
    _backup(arq)  # antes de qualquer alteração; falha do backup impede o `add`
    try:
        try:
            cod, saida = executar([claude, "mcp", "add", "--scope", "user", NOME, "--", *comando])
        except subprocess.SubprocessError as exc:
            raise _Falha(f"claude:{type(exc).__name__}") from None
        if cod != 0:
            raise _Falha(f"claude_mcp_add:{(saida or 'sem_saida').splitlines()[0][:120]}")
        depois = _entrada_claude(arq)
        if depois is None or not _confere_claude(depois, comando):
            raise _Falha("nao_verificado")
        # O CLI pode reserializar o arquivo inteiro ou alterar outras preferências.
        # Só a entrada conferida é admitida; o restante vem dos bytes anteriores.
        _substituir(arq, _inserir_json(texto, depois), bom)
    except Exception:
        if existia:
            _substituir(arq, texto, bom)
        else:
            arq.unlink(missing_ok=True)
        raise
    return "registrado"


# ---------- API ----------

def registrar(destinos: set[str] | frozenset[str], comando: list[str], *,
              caminhos: Mapping[str, Path] | None = None,
              executar: Executar | None = None,
              claude: object = ...) -> dict[str, str]:
    """destino -> `registrado` | `ja_registrado` | `falhou:<motivo>`.

    `caminhos`, `executar` e `claude` são injetáveis para teste; por padrão valem os
    arquivos reais do usuário, o `subprocess` e o `claude` do PATH.
    """
    desconhecidos = set(destinos) - set(DESTINOS)
    if desconhecidos:
        raise ValueError(f"destino desconhecido: {sorted(desconhecidos)}")
    if not comando:
        raise ValueError("comando vazio")
    cam = {**caminhos_padrao(), **(caminhos or {})}
    run = executar or _executar_real
    cli = shutil.which("claude") if claude is ... else claude  # type: ignore[assignment]
    saida: dict[str, str] = {}
    for destino in DESTINOS:
        if destino not in destinos:
            continue
        try:
            if destino == "claude_desktop":
                saida[destino] = _registrar_desktop(Path(cam[destino]), comando)
            elif destino == "codex":
                saida[destino] = _registrar_codex(Path(cam[destino]), comando)
            else:
                saida[destino] = _registrar_claude_code(Path(cam[destino]), comando, run, cli)
        except _Falha as exc:
            saida[destino] = f"falhou:{exc}"
        except Unavailable:
            # Preservar categoria e motivo; o fluxo Claude já restaurou o arquivo.
            raise
        except Exception as exc:  # noqa: BLE001 - um destino nunca derruba os demais
            saida[destino] = f"falhou:{type(exc).__name__}"
    return saida
