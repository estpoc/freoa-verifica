"""`fv config --registrar-mcp`: registro do servidor MCP em Claude Desktop, Claude Code e Codex.

Tudo em diretórios temporários com caminhos injetados; `claude mcp` por dublê.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from freoa_verifica import registro_mcp
from freoa_verifica.cli import main

COMANDO = ["C:\\venv\\Scripts\\freoa-verifica-mcp.exe", "--home", "C:\\dados"]


class Dubla:
    """Dublê de `claude mcp add`: simula o efeito no arquivo de configuração do usuário."""

    def __init__(self, arq: Path, falha_add: bool = False, escreve: bool = True):
        self.arq = arq
        self.chamadas: list[list[str]] = []
        self.falha_add = falha_add
        self.escreve = escreve

    def __call__(self, argv: list[str]) -> tuple[int, str]:
        self.chamadas.append(argv)
        if argv[1:3] == ["mcp", "add"]:
            if self.falha_add:
                return 1, "boom"
            if self.escreve:
                dados = json.loads(self.arq.read_text(encoding="utf-8")) if self.arq.exists() else {}
                dados.setdefault("mcpServers", {})["freoa-verifica"] = {
                    "type": "stdio", "command": argv[7], "args": argv[8:], "env": {}}
                self.arq.write_text(json.dumps(dados), encoding="utf-8")
            return 0, "added"
        return 1, "?"

    @property
    def adds(self) -> list[list[str]]:
        return [c for c in self.chamadas if c[1:3] == ["mcp", "add"]]


def _caminhos(tmp_path: Path) -> dict[str, Path]:
    return {"claude_desktop": tmp_path / "Claude" / "claude_desktop_config.json",
            "codex": tmp_path / ".codex" / "config.toml",
            "claude_code": tmp_path / ".claude.json"}


def _reg(tmp_path, destinos, dubla=None, comando=COMANDO):
    return registro_mcp.registrar(destinos, comando, caminhos=_caminhos(tmp_path),
                                  executar=dubla or Dubla(_caminhos(tmp_path)["claude_code"]), claude="claude")


# ---------- Claude Desktop ----------

def test_desktop_cria_arquivo_ausente(tmp_path):
    r = _reg(tmp_path, {"claude_desktop"})
    assert r == {"claude_desktop": "registrado"}
    dados = json.loads(_caminhos(tmp_path)["claude_desktop"].read_text(encoding="utf-8"))
    assert dados["mcpServers"]["freoa-verifica"] == {"command": COMANDO[0], "args": COMANDO[1:]}


def test_desktop_idempotente_e_sem_backup_novo(tmp_path):
    _reg(tmp_path, {"claude_desktop"})
    arq = _caminhos(tmp_path)["claude_desktop"]
    antes = arq.read_bytes()
    assert _reg(tmp_path, {"claude_desktop"}) == {"claude_desktop": "ja_registrado"}
    assert arq.read_bytes() == antes
    assert not list(arq.parent.glob("*.bak*"))


@pytest.mark.parametrize("original", [
    '{\n  "mcpServers": {\n    "outro": {"command": "x",  "args": ["a"]}\n  },\n  "theme":   "dark"\n}\n',
    '{\n\t"theme": "dark",\n\t"mcpServers": {}\n}',
    '{"theme": "dark", "n": {"mcpServers": 1}}',
    '{"mcpServers": {"a": {"command": "}\\"{"}}, "z": [1, 2]}',
    "{}",
    "",
])
def test_desktop_preserva_bytes_fora_da_entrada_e_faz_backup(tmp_path, original):
    arq = _caminhos(tmp_path)["claude_desktop"]
    arq.parent.mkdir(parents=True)
    arq.write_bytes(original.encode("utf-8"))
    assert _reg(tmp_path, {"claude_desktop"}) == {"claude_desktop": "registrado"}
    novo = arq.read_text(encoding="utf-8")
    dados = json.loads(novo)
    assert dados["mcpServers"]["freoa-verifica"]["command"] == COMANDO[0]
    if original.strip():
        # tudo o que existia continua semanticamente igual
        base = json.loads(original)
        dados["mcpServers"].pop("freoa-verifica")
        if not base.get("mcpServers") and "mcpServers" in dados and "mcpServers" not in base:
            dados.pop("mcpServers")
        assert dados == base
        # e textualmente: o original é prefixo + sufixo do novo
        assert _prefixo_sufixo(original, novo)
    backups = list(arq.parent.glob("claude_desktop_config.json.bak*"))
    assert len(backups) == 1  # o arquivo existia (mesmo vazio)
    assert backups[0].read_bytes() == original.encode("utf-8")


def _prefixo_sufixo(original: str, novo: str) -> bool:
    i = 0
    while i < len(original) and original[i] == novo[i]:
        i += 1
    j = 0
    while j < len(original) - i and original[-1 - j] == novo[-1 - j]:
        j += 1
    return i + j >= len(original)


def test_desktop_json_invalido_nao_toca(tmp_path):
    arq = _caminhos(tmp_path)["claude_desktop"]
    arq.parent.mkdir(parents=True)
    arq.write_text("{ nao e json", encoding="utf-8")
    r = _reg(tmp_path, {"claude_desktop"})
    assert r["claude_desktop"].startswith("falhou:")
    assert arq.read_text(encoding="utf-8") == "{ nao e json"
    assert not list(arq.parent.glob("*.bak*"))


def test_desktop_entrada_divergente_nao_sobrescreve(tmp_path):
    arq = _caminhos(tmp_path)["claude_desktop"]
    arq.parent.mkdir(parents=True)
    original = '{"mcpServers": {"freoa-verifica": {"command": "outro"}}}'
    arq.write_text(original, encoding="utf-8")
    assert _reg(tmp_path, {"claude_desktop"}) == {"claude_desktop": "falhou:entrada_divergente"}
    assert arq.read_text(encoding="utf-8") == original


def test_desktop_mcpservers_nao_objeto_falha(tmp_path):
    arq = _caminhos(tmp_path)["claude_desktop"]
    arq.parent.mkdir(parents=True)
    arq.write_text('{"mcpServers": []}', encoding="utf-8")
    assert _reg(tmp_path, {"claude_desktop"})["claude_desktop"].startswith("falhou:")
    assert arq.read_text(encoding="utf-8") == '{"mcpServers": []}'


BOM = b"\xef\xbb\xbf"


@pytest.mark.parametrize("original", [
    BOM + b'{"theme":"dark"}',
    BOM + b"{}",
    BOM,
    b" \t\r\n",
    BOM + b" \r\n",
])
def test_desktop_preserva_bom_e_espacos(tmp_path, original):
    arq = _caminhos(tmp_path)["claude_desktop"]
    arq.parent.mkdir(parents=True)
    arq.write_bytes(original)
    assert _reg(tmp_path, {"claude_desktop"}) == {"claude_desktop": "registrado"}
    novo = arq.read_bytes()
    assert novo.startswith(BOM) == original.startswith(BOM)
    corpo = novo[3:] if novo.startswith(BOM) else novo
    assert json.loads(corpo.decode("utf-8"))["mcpServers"]["freoa-verifica"]["command"] == COMANDO[0]
    resto = original[3:] if original.startswith(BOM) else original
    if not resto.strip():
        assert novo.startswith(original)  # espaço preexistente fica
    assert list(arq.parent.glob("claude_desktop_config.json.bak*"))[0].read_bytes() == original


@pytest.mark.parametrize("original", [BOM + b'model="x"\r\n', BOM, BOM + b"# c\n"])
def test_codex_preserva_bom(tmp_path, original):
    arq = _caminhos(tmp_path)["codex"]
    arq.parent.mkdir(parents=True)
    arq.write_bytes(original)
    assert _reg(tmp_path, {"codex"}) == {"codex": "registrado"}
    assert arq.read_bytes().startswith(original)


@pytest.mark.parametrize("destino,nome", [("claude_desktop", "claude_desktop_config.json"),
                                          ("codex", "config.toml")])
def test_temporario_nao_destroi_arquivo_vizinho(tmp_path, destino, nome):
    arq = _caminhos(tmp_path)[destino]
    arq.parent.mkdir(parents=True)
    arq.write_text("{}" if destino == "claude_desktop" else "", encoding="utf-8")
    for vizinho in (arq.with_name(nome + ".tmp"), arq.with_name(nome + ".tmp.tmp")):
        vizinho.write_text("NAO_RELACIONADO", encoding="utf-8")
    assert _reg(tmp_path, {destino}) == {destino: "registrado"}
    assert arq.with_name(nome + ".tmp").read_text(encoding="utf-8") == "NAO_RELACIONADO"
    assert arq.with_name(nome + ".tmp.tmp").read_text(encoding="utf-8") == "NAO_RELACIONADO"
    sobras = [p.name for p in arq.parent.iterdir()
              if p.name.endswith(".tmp") and p.name not in (nome + ".tmp", nome + ".tmp.tmp")]
    assert not sobras


# ---------- Codex ----------

def test_codex_cria_arquivo_ausente(tmp_path):
    assert _reg(tmp_path, {"codex"}) == {"codex": "registrado"}
    dados = tomllib.loads(_caminhos(tmp_path)["codex"].read_text(encoding="utf-8"))
    assert dados["mcp_servers"]["freoa-verifica"] == {"command": COMANDO[0], "args": COMANDO[1:]}


def test_codex_idempotente(tmp_path):
    _reg(tmp_path, {"codex"})
    arq = _caminhos(tmp_path)["codex"]
    antes = arq.read_bytes()
    assert _reg(tmp_path, {"codex"}) == {"codex": "ja_registrado"}
    assert arq.read_bytes() == antes


@pytest.mark.parametrize("original", [
    'model = "gpt-5"  # comentario\n\n[mcp_servers.outro]\ncommand = "x"\n',
    'model = "gpt-5"',
    '# so comentario\n',
    "",
])
def test_codex_preserva_bytes_e_faz_backup(tmp_path, original):
    arq = _caminhos(tmp_path)["codex"]
    arq.parent.mkdir(parents=True)
    arq.write_bytes(original.encode("utf-8"))
    assert _reg(tmp_path, {"codex"}) == {"codex": "registrado"}
    novo = arq.read_bytes()
    assert novo.startswith(original.encode("utf-8"))
    dados = tomllib.loads(novo.decode("utf-8"))
    assert dados["mcp_servers"]["freoa-verifica"]["command"] == COMANDO[0]
    base = tomllib.loads(original)
    dados["mcp_servers"].pop("freoa-verifica")
    if not dados["mcp_servers"]:
        dados.pop("mcp_servers")
    assert dados == base
    backups = list(arq.parent.glob("config.toml.bak*"))
    assert len(backups) == 1  # o arquivo existia (mesmo vazio)
    assert backups[0].read_bytes() == original.encode("utf-8")


def test_codex_toml_invalido_nao_toca(tmp_path):
    arq = _caminhos(tmp_path)["codex"]
    arq.parent.mkdir(parents=True)
    arq.write_text("[[[ quebrado", encoding="utf-8")
    assert _reg(tmp_path, {"codex"})["codex"].startswith("falhou:")
    assert arq.read_text(encoding="utf-8") == "[[[ quebrado"


def test_codex_entrada_divergente_nao_sobrescreve(tmp_path):
    arq = _caminhos(tmp_path)["codex"]
    arq.parent.mkdir(parents=True)
    original = '[mcp_servers.freoa-verifica]\ncommand = "outro"\n'
    arq.write_text(original, encoding="utf-8")
    assert _reg(tmp_path, {"codex"}) == {"codex": "falhou:entrada_divergente"}
    assert arq.read_text(encoding="utf-8") == original


def test_codex_escapa_caminho_windows(tmp_path):
    _reg(tmp_path, {"codex"}, comando=["C:\\a b\\x.exe", 'ar"g'])
    dados = tomllib.loads(_caminhos(tmp_path)["codex"].read_text(encoding="utf-8"))
    assert dados["mcp_servers"]["freoa-verifica"] == {"command": "C:\\a b\\x.exe", "args": ['ar"g']}


# ---------- Claude Code ----------

def _claude_json(tmp_path) -> Path:
    return _caminhos(tmp_path)["claude_code"]


def test_claude_code_registra_com_escopo_user(tmp_path):
    d = Dubla(_claude_json(tmp_path))
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "registrado"}
    assert d.adds == [["claude", "mcp", "add", "--scope", "user", "freoa-verifica", "--", *COMANDO]]


def test_claude_code_idempotente_quando_entrada_de_usuario_confere(tmp_path):
    arq = _claude_json(tmp_path)
    arq.write_text(json.dumps({"mcpServers": {"freoa-verifica": {
        "type": "stdio", "command": COMANDO[0], "args": COMANDO[1:], "env": {}}}}), encoding="utf-8")
    d = Dubla(arq)
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "ja_registrado"}
    assert not d.adds
    assert not list(tmp_path.glob(".claude.json.bak*"))


def test_claude_code_entrada_divergente_nao_e_ja_registrado(tmp_path):
    arq = _claude_json(tmp_path)
    original = json.dumps({"mcpServers": {"freoa-verifica": {"type": "stdio", "command": "outro", "args": []}}})
    arq.write_text(original, encoding="utf-8")
    d = Dubla(arq)
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "falhou:entrada_divergente"}
    assert not d.adds
    assert arq.read_text(encoding="utf-8") == original


def test_claude_code_home_diferente_e_divergente(tmp_path):
    arq = _claude_json(tmp_path)
    arq.write_text(json.dumps({"mcpServers": {"freoa-verifica": {
        "command": COMANDO[0], "args": ["--home", "C:\\outro"]}}}), encoding="utf-8")
    d = Dubla(arq)
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "falhou:entrada_divergente"}
    assert not d.adds


def test_claude_code_entrada_so_local_nao_impede_registro_de_usuario(tmp_path):
    arq = _claude_json(tmp_path)
    arq.write_text(json.dumps({"projects": {"C:\\p": {"mcpServers": {"freoa-verifica": {"command": "x"}}}}}),
                   encoding="utf-8")
    d = Dubla(arq)
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "registrado"}
    assert len(d.adds) == 1


def test_claude_code_faz_backup_antes_do_add(tmp_path):
    arq = _claude_json(tmp_path)
    original = '{"numStartups": 3,   "theme": "dark"}'
    arq.write_bytes(original.encode("utf-8"))
    ordem: list[str] = []

    class Ordenada(Dubla):
        def __call__(self, argv):
            if argv[1:3] == ["mcp", "add"]:
                ordem.append("add:backups=%d" % len(list(tmp_path.glob(".claude.json.bak*"))))
            return super().__call__(argv)

    assert _reg(tmp_path, {"claude_code"}, Ordenada(arq)) == {"claude_code": "registrado"}
    assert ordem == ["add:backups=1"]
    assert list(tmp_path.glob(".claude.json.bak*"))[0].read_bytes() == original.encode("utf-8")


def test_claude_code_sem_backup_nao_executa_add(tmp_path, monkeypatch):
    arq = _claude_json(tmp_path)
    arq.write_text("{}", encoding="utf-8")

    def sem_disco(_arq):
        raise OSError("disco cheio")

    monkeypatch.setattr(registro_mcp, "_backup", sem_disco)
    d = Dubla(arq)
    r = _reg(tmp_path, {"claude_code"}, d)
    assert r["claude_code"].startswith("falhou:")
    assert not d.adds


def test_claude_code_arquivo_ausente_nao_precisa_backup(tmp_path):
    d = Dubla(_claude_json(tmp_path))
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "registrado"}
    assert not list(tmp_path.glob(".claude.json.bak*"))


def test_claude_code_json_invalido_nao_executa_add(tmp_path):
    arq = _claude_json(tmp_path)
    arq.write_text("{ quebrado", encoding="utf-8")
    d = Dubla(arq)
    assert _reg(tmp_path, {"claude_code"}, d)["claude_code"].startswith("falhou:")
    assert not d.adds


def test_claude_code_add_que_nao_surte_efeito_e_falha(tmp_path):
    d = Dubla(_claude_json(tmp_path), escreve=False)
    assert _reg(tmp_path, {"claude_code"}, d) == {"claude_code": "falhou:nao_verificado"}


def test_claude_code_falha_do_add(tmp_path):
    r = _reg(tmp_path, {"claude_code"}, Dubla(_claude_json(tmp_path), falha_add=True))
    assert r["claude_code"].startswith("falhou:")


def test_claude_code_sem_cli(tmp_path):
    r = registro_mcp.registrar({"claude_code"}, COMANDO, caminhos=_caminhos(tmp_path),
                               executar=Dubla(_claude_json(tmp_path)), claude=None)
    assert r == {"claude_code": "falhou:claude_nao_encontrado"}


def test_executor_real_captura_saida_e_codigo():
    import sys
    cod, saida = registro_mcp._executar_real(
        [sys.executable, "-B", "-c", "import sys; print('ok'); print('erro', file=sys.stderr); sys.exit(3)"])
    assert cod == 3
    assert "ok" in saida and "erro" in saida


def test_executor_real_timeout_vira_falha_e_nao_impede_outros(tmp_path, monkeypatch):
    import subprocess

    def estoura(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(registro_mcp.subprocess, "run", estoura)
    r = registro_mcp.registrar({"claude_code", "codex"}, COMANDO, caminhos=_caminhos(tmp_path),
                               executar=None, claude="claude")
    assert r["claude_code"].startswith("falhou:")
    assert r["codex"] == "registrado"


def test_erro_inesperado_num_destino_nao_impede_os_outros(tmp_path):
    def quebra(argv):
        raise RuntimeError("inesperado")

    r = registro_mcp.registrar({"claude_code", "codex"}, COMANDO, caminhos=_caminhos(tmp_path),
                               executar=quebra, claude="claude")
    assert r["claude_code"] == "falhou:RuntimeError"
    assert r["codex"] == "registrado"


def test_destino_desconhecido_recusado(tmp_path):
    with pytest.raises(ValueError):
        _reg(tmp_path, {"cursor"})


def test_falha_em_um_destino_nao_impede_os_outros(tmp_path):
    arq = _caminhos(tmp_path)["codex"]
    arq.parent.mkdir(parents=True)
    arq.write_text("[[[", encoding="utf-8")
    r = _reg(tmp_path, {"codex", "claude_desktop"})
    assert r["codex"].startswith("falhou:")
    assert r["claude_desktop"] == "registrado"


# ---------- comando do servidor e CLI ----------

def test_comando_padrao_aponta_para_o_servidor_mcp():
    cmd = registro_mcp.comando_servidor()
    assert Path(cmd[0]).is_absolute()
    assert "freoa-verifica-mcp" in cmd[0] or cmd[1:3] == ["-m", "freoa_verifica.mcp_server"]


def test_comando_padrao_com_home(tmp_path):
    assert registro_mcp.comando_servidor(home=str(tmp_path))[-2:] == ["--home", str(tmp_path.resolve())]


def test_home_relativo_vira_absoluto(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cmd = registro_mcp.comando_servidor(home="dados")
    assert cmd[-2] == "--home"
    assert Path(cmd[-1]).is_absolute()
    assert Path(cmd[-1]) == (tmp_path / "dados").resolve()


def test_cli_registrar_mcp(tmp_path, monkeypatch, capsys):
    visto = {}

    def falso(destinos, comando, **kw):
        visto["destinos"], visto["comando"] = destinos, comando
        return {d: "registrado" for d in destinos}

    monkeypatch.setattr(registro_mcp, "registrar", falso)
    main(["--home", str(tmp_path), "config", "--registrar-mcp", "codex", "claude_code"])
    saida = json.loads(capsys.readouterr().out)
    assert saida == {"registrar_mcp": {"codex": "registrado", "claude_code": "registrado"}}
    assert visto["destinos"] == {"codex", "claude_code"}
    assert visto["comando"][-2:] == ["--home", str(tmp_path)]


def test_cli_registrar_mcp_falha_sai_com_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(registro_mcp, "registrar",
                        lambda destinos, comando, **kw: {d: "falhou:x" for d in destinos})
    with pytest.raises(SystemExit) as ei:
        main(["config", "--registrar-mcp", "codex"])
    assert ei.value.code == 2
    assert json.loads(capsys.readouterr().out)["registrar_mcp"] == {"codex": "falhou:x"}


def test_cli_registrar_mcp_destino_invalido():
    with pytest.raises(SystemExit):
        main(["config", "--registrar-mcp", "cursor"])


def test_cli_registrar_mcp_com_planalto_navegador_e_recusado(tmp_path, monkeypatch):
    chamado = []
    monkeypatch.setattr(registro_mcp, "registrar", lambda *a, **k: chamado.append(1) or {})
    with pytest.raises(SystemExit) as ei:
        main(["--home", str(tmp_path), "config", "--planalto-navegador", "ligado", "--registrar-mcp", "codex"])
    assert ei.value.code == 2
    assert not chamado


@pytest.mark.parametrize("entrada", [
    None, [], "server", 0, False,
    *({"type": t, "command": "server", "args": ["a", "b"]}
      for t in ("http", "sse", "unknown", None, 1)),
    *({"type": "stdio", "command": "server", "args": a}
      for a in ("ab", {"a": 1, "b": 2}, None, False, 0, [1, 2])),
    {"command": "server", "args": ["a", "b"]},
    *({"type": "stdio", "command": "server", "args": ["a", "b"], "env": env}
      for env in ("invalid", [], None, False, {"A": None}, {"A": 1}, {"A": []})),
])
@pytest.mark.parametrize("fase", ["antes", "depois"])
def test_claude_code_recusa_esquema_invalido(tmp_path, entrada, fase):
    arq = _claude_json(tmp_path)
    original = json.dumps({"mcpServers": {"freoa-verifica": entrada}}).encode()
    arq.write_bytes(original if fase == "antes" else b"{}")
    chamadas = []

    def executar(argv):
        chamadas.append(argv)
        arq.write_bytes(original)
        return 0, "added"

    r = _reg(tmp_path, {"claude_code"}, executar, comando=["server", "a", "b"])
    assert r["claude_code"].startswith("falhou:")
    if fase == "antes":
        assert not chamadas
        assert arq.read_bytes() == original
        assert not list(tmp_path.glob("*.bak*"))


@pytest.mark.parametrize("original", [
    b'{\n  "numStartups": 3,   "theme": "dark"\n}\n',
    BOM + b'{\r\n\t"theme":"dark", "mcpServers": {"other":{"args":[]}}\r\n}\r\n',
    b'{"projects":{"p":{"mcpServers":{"freoa-verifica":null}}}, "theme":"dark"}',
    b"", BOM + b" \t\r\n",
])
@pytest.mark.parametrize("altera_conteudo", [False, True])
def test_claude_code_recompoe_bytes_originais_apos_add(tmp_path, original, altera_conteudo):
    arq = _claude_json(tmp_path)
    arq.write_bytes(original)
    base = json.loads(original.decode("utf-8-sig")) if original.decode("utf-8-sig").strip() else {}

    def executar(argv):
        assert list(tmp_path.glob("*.bak*"))[0].read_bytes() == original
        dados = json.loads(json.dumps(base))
        if altera_conteudo:
            dados["theme"] = "CHANGED"
            dados["unexpected"] = True
            dados.pop("projects", None)
        dados.setdefault("mcpServers", {})["freoa-verifica"] = {
            "type": "stdio", "command": COMANDO[0], "args": COMANDO[1:], "env": {}}
        arq.write_bytes(json.dumps(dados).encode())
        return 0, "added"

    assert _reg(tmp_path, {"claude_code"}, executar) == {"claude_code": "registrado"}
    novo = arq.read_bytes()
    assert _prefixo_sufixo(original, novo)
    dados = json.loads(novo.decode("utf-8-sig"))
    assert dados["mcpServers"].pop("freoa-verifica") == {
        "type": "stdio", "command": COMANDO[0], "args": COMANDO[1:], "env": {}}
    if "mcpServers" not in base:
        dados.pop("mcpServers")
    assert dados == base
    assert len(list(tmp_path.glob("*.bak*"))) == 1
    assert _reg(tmp_path, {"claude_code"}, executar) == {"claude_code": "ja_registrado"}
    assert arq.read_bytes() == novo


@pytest.mark.parametrize("args", [None, False, 0, "", {}, "ausente"])
def test_claude_code_sem_argumentos_exige_array(tmp_path, args):
    entrada = {"type": "stdio", "command": "server", "args": args}
    if args == "ausente":
        entrada.pop("args")
    arq = _claude_json(tmp_path)
    arq.write_bytes(json.dumps({"mcpServers": {"freoa-verifica": entrada}}).encode())
    assert _reg(tmp_path, {"claude_code"}, comando=["server"]) == {
        "claude_code": "falhou:entrada_divergente"}


@pytest.mark.parametrize("destino", ["claude_desktop", "claude_code"])
def test_mcpservers_null_nao_e_ausencia(tmp_path, destino):
    arq = _caminhos(tmp_path)[destino]
    arq.parent.mkdir(parents=True, exist_ok=True)
    original = b'{"mcpServers": null}'
    arq.write_bytes(original)
    assert _reg(tmp_path, {destino})[destino].startswith("falhou:")
    assert arq.read_bytes() == original


@pytest.mark.parametrize("falha", ["retorno", "excecao", "invalido"])
@pytest.mark.parametrize("original", [None, BOM + b'{"theme": "dark"}\r\n'])
def test_claude_code_restaura_original_se_add_falha(tmp_path, falha, original):
    arq = _claude_json(tmp_path)
    if original is not None:
        arq.write_bytes(original)

    def executar(argv):
        arq.write_bytes(b'{"theme": "CHANGED"}')
        if falha == "excecao":
            raise RuntimeError("falha apos escrever")
        return (1 if falha == "retorno" else 0), "erro"

    assert _reg(tmp_path, {"claude_code"}, executar)["claude_code"].startswith("falhou:")
    if original is None:
        assert not arq.exists()
    else:
        assert arq.read_bytes() == original


@pytest.fixture(params=[
    pytest.param(("args", ["--home", "C:\\outro"], False), id="args-home"),
    pytest.param(("args", ["--home"], False), id="args-faltando"),
    pytest.param(("args", [], False), id="args-vazio"),
    pytest.param(("args", COMANDO[1:] + ["--x"], False), id="args-adicional"),
    pytest.param(("args", ["C:\\dados", "--home"], False), id="args-reordenado"),
    pytest.param(("env", {"FV_HOME": "C:\\outro"}, False), id="env-home"),
    pytest.param(("env", {"X": "1"}, False), id="env-x"),
    pytest.param(("cwd", "C:\\outro", False), id="extra-cwd"),
    pytest.param(("url", "https://example.invalid", False), id="extra-url"),
    pytest.param(("headers", {}, False), id="extra-headers"),
    pytest.param(("env", {}, True), id="env-vazio"),
    pytest.param(("env", None, True), id="env-ausente"),
])
def entrada_estrita(request):
    chave, valor, aceita = request.param
    entrada = {"type": "stdio", "command": COMANDO[0], "args": COMANDO[1:], "env": {}}
    if aceita and valor is None:
        entrada.pop("env")
    else:
        entrada[chave] = valor
    return entrada, aceita


def test_claude_code_igualdade_estrita_antes(tmp_path, entrada_estrita):
    entrada, aceita = entrada_estrita
    arq = _claude_json(tmp_path)
    original = json.dumps({"theme": "dark", "mcpServers": {"freoa-verifica": entrada}}).encode()
    arq.write_bytes(original)
    d = Dubla(arq)
    resultado = _reg(tmp_path, {"claude_code"}, d)
    assert not d.chamadas
    assert arq.read_bytes() == original
    assert not list(tmp_path.glob(".claude.json.bak*"))
    assert resultado == {"claude_code": "ja_registrado" if aceita else "falhou:entrada_divergente"}


@pytest.mark.parametrize("original", [None, BOM + b'{"theme": "dark"}\r\n'], ids=["ausente", "bom-crlf"])
def test_claude_code_igualdade_estrita_depois(tmp_path, entrada_estrita, original):
    entrada, aceita = entrada_estrita
    arq = _claude_json(tmp_path)
    if original is not None:
        arq.write_bytes(original)

    class Variante(Dubla):
        def __call__(self, argv):
            self.chamadas.append(argv)
            self.arq.write_bytes(json.dumps({
                "theme": "CHANGED", "mcpServers": {"freoa-verifica": entrada},
            }).encode())
            return 0, "added"

    d = Variante(arq)
    resultado = _reg(tmp_path, {"claude_code"}, d)
    assert d.chamadas == d.adds == [
        ["claude", "mcp", "add", "--scope", "user", "freoa-verifica", "--", *COMANDO]]
    backups = list(tmp_path.glob(".claude.json.bak*"))
    if original is None:
        assert not backups
    else:
        assert len(backups) == 1
        assert backups[0].read_bytes() == original
    assert resultado == {"claude_code": "registrado" if aceita else "falhou:nao_verificado"}
    if aceita:
        novo = arq.read_bytes()
        dados = json.loads(novo.decode("utf-8-sig"))
        assert dados.pop("mcpServers") == {"freoa-verifica": entrada}
        assert dados == ({} if original is None else {"theme": "dark"})
        if original is not None:
            assert _prefixo_sufixo(original, novo)
    elif original is None:
        assert not arq.exists()
    else:
        assert arq.read_bytes() == original


@pytest.mark.parametrize("destino,funcao", [
    ("claude_desktop", "_registrar_desktop"),
    ("claude_code", "_registrar_claude_code"),
    ("codex", "_registrar_codex"),
])
def test_registrar_propaga_indisponibilidade_sem_perder_motivo(tmp_path, monkeypatch, destino, funcao):
    from freoa_verifica.connectors.base import Unavailable

    falha = Unavailable("fonte_indisponivel")

    def indisponivel(*args):
        raise falha

    monkeypatch.setattr(registro_mcp, funcao, indisponivel)
    with pytest.raises(Unavailable) as exc:
        _reg(tmp_path, {destino})
    assert exc.value is falha
    assert exc.value.reason == "fonte_indisponivel"


@pytest.mark.parametrize("original", [None, BOM + b'{"theme": "dark"}\r\n'])
def test_claude_code_indisponibilidade_restaura_antes_de_propagar(tmp_path, original):
    from freoa_verifica.connectors.base import Unavailable

    arq = _claude_json(tmp_path)
    if original is not None:
        arq.write_bytes(original)
    falha = Unavailable("execucao_indisponivel")
    chamadas = []

    def executar(argv):
        chamadas.append(argv)
        arq.write_bytes(b'{"theme": "CHANGED"}')
        raise falha

    with pytest.raises(Unavailable) as exc:
        _reg(tmp_path, {"claude_code"}, executar)
    assert exc.value is falha
    assert len(chamadas) == 1
    if original is None:
        assert not arq.exists()
        assert not list(tmp_path.glob(".claude.json.bak*"))
    else:
        assert arq.read_bytes() == original
        backups = list(tmp_path.glob(".claude.json.bak*"))
        assert len(backups) == 1
        assert backups[0].read_bytes() == original
