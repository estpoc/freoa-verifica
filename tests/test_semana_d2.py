"""D2: históricos sintéticos gerados aqui, sem rede e com fuso explícito."""
import copy
import json
from hashlib import sha256
from datetime import date, datetime, timedelta, timezone

import pytest


HOJE = date(2026, 12, 31)
UTC = timezone.utc


def avaliar(b, tz=UTC):
    from freoa_verifica.acervo_semana import avaliar as leitor
    return leitor(b, HOJE, tz)


def linha(r):
    return resumir(json.dumps(r, ensure_ascii=False, separators=(",", ":"),
                              allow_nan=False).encode("utf-8"))


def resumir(base):
    """Assina bytes sintéticos, inclusive JSON defeituoso para exercitar N5."""
    return base[:-1] + b',"h":"' + sha256(base).hexdigest().encode("ascii") + b'"}\n'


def par(dia, numero=None, status="ok", falha=False):
    inicio = f"2026-12-{dia:02}T12:00:00+00:00"
    r = {"v": 1, "id": f"{numero or dia:032x}", "inicio": inicio, "status": "iniciada", "falhas": False}
    f = {**r, "fim": inicio, "status": status, "falhas": falha,
         "revalidacao": {"status": "ok", "contagens": {"indisponivel": 0}},
         "renovacao": {"status": "ok", "falhas": []}}
    return [r, f]


def eventos(dias=range(10, 17)):
    return [r for d in dias for r in par(d)]


def serial(regs):
    return b"".join(map(linha, regs))


@pytest.mark.parametrize("dias,aprovada", [([10, 11, 13, 14, 16, 17, 18], True),
                                         ([1, 3, 5, 7, 9, 11, 15], False),
                                         ([1, 3, 5, 7, 9, 11, 14], True)])
def test_a_limites(dias, aprovada):
    assert (avaliar(serial(eventos(dias)))["status"] == "aprovada") is aprovada


@pytest.mark.parametrize("dia,aprovada", [(9, True), (13, False)])
def test_a_falha_dentro_ou_antes(dia, aprovada):
    regs = eventos() + par(dia, 100, falha=True)
    regs.sort(key=lambda r: r["inicio"])
    r = avaliar(serial(regs))
    assert (r["status"] == "aprovada") is aprovada
    assert f"2026-12-{dia:02}" in r["dias_com_falha"]
    if not aprovada:
        assert r["motivo"] == "execucao_falha_em_dia_com_sessao"


def test_a_adiado_parcial_vazio():
    r = avaliar(serial(eventos(range(10, 16)) + par(16, status="adiado")))
    assert r["status"] == "reprovada" and r["dias_com_falha"] == []
    assert len(r["dias_concluidos"]) == 6
    assert avaliar(serial(eventos(range(10, 16)) + par(16, status="parcial")))["status"] == "aprovada"
    assert avaliar(b"")["motivo"] == "sem_historico"


@pytest.mark.parametrize("horas", [-3, 5])
def test_a_dia_local(horas):
    tz = timezone(timedelta(hours=horas))
    regs = eventos()
    for r in regs:
        local = datetime.fromisoformat(r["inicio"]).replace(hour=23, minute=30, tzinfo=tz)
        r["inicio"] = local.astimezone(UTC).isoformat()
        if "fim" in r:
            r["fim"] = r["inicio"]
    r = avaliar(serial(regs), tz)
    assert r["status"] == "aprovada"
    assert r["dias_concluidos"] == [f"2026-12-{d}" for d in range(10, 17)]


def test_b_interrompida_e_concluida():
    regs = eventos()
    r = avaliar(serial(regs[:-1]))
    assert r["status"] == "reprovada"
    assert r["execucoes_interrompidas"] == [regs[-1]["id"]]
    assert avaliar(serial(regs))["status"] == "aprovada"


@pytest.mark.parametrize("defeito", ["inicio_diferente", "orfao", "duplicado", "erro"])
def test_b_vinculo(defeito):
    regs = eventos()
    if defeito == "inicio_diferente":
        regs[-1]["inicio"] = "2026-12-16T11:00:00+00:00"
    elif defeito == "orfao":
        del regs[-2]
    elif defeito == "duplicado":
        regs.insert(-1, copy.deepcopy(regs[-2]))
    else:
        regs.append({**regs[-1], "status": "indisponivel", "falhas": True, "erro": "RuntimeError"})
    r = avaliar(serial(regs))
    assert r["status"] == "reprovada"
    if defeito == "inicio_diferente":
        assert r["execucoes_interrompidas"] == [regs[-1]["id"]]
    if defeito == "orfao":
        assert r["linhas_invalidas"] == {"contagem": 1, "linhas": [13]}


@pytest.mark.parametrize("sinal", ["renovacao.falhas", "contagens", "revalidacao.status", "renovacao.status", "erro",
                                  "ausente", "nulo"])
def test_c_sinais(sinal):
    regs = eventos()
    f = regs[-1]
    if sinal == "contagens":
        f["revalidacao"]["contagens"]["indisponivel"] = 1
    elif sinal == "ausente":
        f["revalidacao"]["contagens"] = {}
    elif sinal == "nulo":
        f["revalidacao"]["contagens"]["indisponivel"] = None
    elif sinal == "erro":
        f["erro"] = "RuntimeError"
    else:
        grupo, campo = sinal.split(".")
        f[grupo][campo] = ["falha"] if campo == "falhas" else "indisponivel"
    r = avaliar(serial(regs))
    assert r["status"] == "reprovada"
    assert "2026-12-16" not in r["dias_concluidos"]


def defeitos():
    f = par(16)[1]
    out = [b"[]\n", resumir(b'{"inicio":1,"inicio":2}'), b"\xff\n", resumir(b"\xef\xbb\xbf" + json.dumps(f).encode()),
           b"\n", b"   \n", linha(f).rstrip() * 2 + b"\n", linha(f).rstrip()]
    mudancas = [("v", None), ("v", 2), ("v", True), ("id", "ABC"), ("inicio", "2026-12-13T12:00:00"),
                ("status", "outro"), ("falhas", 0), ("falhas", 1), ("falhas", "false"), ("falhas", None),
                ("fim", None), ("fim", "x"), ("fim", "2026-12-01T12:00:00+00:00"), ("retencao", {}),
                ("renovacao", []), ("revalidacao", [])]
    for k, v in mudancas:
        r = copy.deepcopy(f)
        if v is None and k in {"v", "fim"}:
            del r[k]
        else:
            r[k] = v
        out.append(linha(r))
    # Oito variantes da auditoria r3, campo aninhado ANTES do principal.
    for k, v in [("status", None), ("falhas", None), ("fim", None), ("status", "outro"),
                 ("falhas", 0), ("id", "x"), ("fim", "x"), ("fim", "2026-11-01T12:00:00+00:00")]:
        r = {"renovacao": {"inicio": "2026-11-01T12:00:00+00:00"}, **copy.deepcopy(f)}
        r["renovacao"]["inicio"] = "2026-11-01T12:00:00+00:00"
        if v is None:
            del r[k]
        else:
            r[k] = v
        out.append(linha(r))
    out.append(resumir(json.dumps(f).encode().replace(
        b'"inicio":', b'"inicio":"2026-11-01T12:00:00+00:00","inicio":')))
    for grupo, campo in [("revalidacao", "status"), ("revalidacao", "contagens"),
                         ("renovacao", "status"), ("renovacao", "falhas")]:
        for v in [0, True, "", None, [] if campo != "falhas" else {}]:
            r = copy.deepcopy(f)
            r[grupo][campo] = v
            out.append(linha(r))
    return out


@pytest.mark.parametrize("ruim", defeitos())
def test_d_defeitos_no_fim(ruim):
    r = avaliar(serial(eventos()[:-1]) + ruim)
    assert r["status"] == "reprovada"
    assert r["linhas_invalidas"] == {"contagem": 1, "linhas": [14]}


@pytest.mark.parametrize("pos,extra,aprova,corte", [(0, False, True, "2026-12-09"),
                                                 (2, False, False, "2026-12-10"),
                                                 (2, True, True, "2026-12-10"),
                                                 (8, False, False, "2026-12-13"),
                                                 (16, False, False, None)])
def test_d_posicao(pos, extra, aprova, corte):
    regs = par(9, status="adiado") + eventos(range(10, 18 if extra else 17))
    linhas = list(map(linha, regs))
    linhas.insert(pos, b'{"inicio":"1900-01-01T00:00:00+00:00"}\n')
    r = avaliar(b"".join(linhas))
    assert (r["status"] == "aprovada") is aprova
    assert r["corte"] == corte
    assert r["linhas_invalidas"]["contagem"] == 1


def test_d_ordem_futuro_e_separadores_unicode():
    for par_ruim in [par(9, 100), [{**r, "inicio": "2027-01-01T00:00:00+00:00"} for r in par(20)]]:
        r = avaliar(serial(eventos() + par_ruim))
        assert r["status"] == "reprovada" and r["linhas_invalidas"]["contagem"] == 2
    for sep in ["\u2028", "\u0085"]:
        regs = eventos()
        regs[-1] = {**regs[-1], "status": "indisponivel", "falhas": True, "erro": "A" + sep + "B"}
        r = avaliar(serial(regs))
        assert r["linhas_invalidas"]["contagem"] == 0
        assert r["dias_com_falha"] == ["2026-12-16"]


def base_falha():
    regs = eventos() + par(13, 100, falha=True)
    regs.sort(key=lambda r: r["inicio"])
    return regs


@pytest.mark.parametrize("sinal", ["falhas", "lista", "contagem", "revalidacao",
                                  "renovacao", "status"])
def test_e_corrupcao_contigua_preservando_json(sinal):
    """D5 r2: alterações de trechos, inclusive inserção e remoção, não apagam F."""
    regs = base_falha()
    final = next(r for r in regs if r["id"] == f"{100:032x}" and "fim" in r)
    final["falhas"] = False
    if sinal == "falhas":
        final["falhas"] = True
        antes, depois = b'"falhas":true', b'"falhas":false'
    elif sinal == "lista":
        final["renovacao"]["falhas"] = ["http_403"]
        antes, depois = b'["http_403"]', b'[]'
    elif sinal == "contagem":
        final["revalidacao"]["contagens"]["indisponivel"] = 17
        antes, depois = b'"indisponivel":17', b'"indisponivel":0'
    else:
        if sinal == "status":
            final["status"] = "indisponivel"
        else:
            final[sinal]["status"] = "indisponivel"
        antes, depois = b'"status":"indisponivel"', b'"status":"ok"'
    original = serial(regs)
    assert avaliar(original)["status"] == "reprovada"
    assert original.count(antes) == 1
    corrompido = original.replace(antes, depois, 1)
    assert corrompido != original
    assert avaliar(corrompido)["status"] == "reprovada", sinal


def test_e1_todos_prefixos():
    b = serial(base_falha())
    assert avaliar(b)["status"] == "reprovada"
    for off in range(len(b) + 1):
        assert avaliar(b[:off])["status"] != "aprovada", off


def test_e2_substituir_cada_byte_de_f():
    regs = base_falha()
    for idx, r in enumerate(regs):
        if r["id"] != f"{100:032x}":
            continue
        original = linha(r)
        for off in range(len(original)):
            for byte in b'0x }",':
                linhas = list(map(linha, regs))
                linhas[idx] = original[:off] + bytes([byte]) + original[off + 1:]
                assert avaliar(b"".join(linhas))["status"] != "aprovada", (idx, off, byte)


def test_e3_remover_chaves_trocar_valores():
    regs = base_falha()
    for idx, r in enumerate(regs):
        if r["id"] != f"{100:032x}":
            continue
        for k in r:
            for valor in ["REMOVER", None, 0, "", [], {}, True]:
                copia = copy.deepcopy(regs)
                if valor == "REMOVER":
                    del copia[idx][k]
                else:
                    copia[idx][k] = valor
                assert avaliar(serial(copia))["status"] != "aprovada", (idx, k, valor)


def test_e4_mover_e_duplicar_chaves():
    regs = base_falha()
    for idx, r in enumerate(regs):
        if r["id"] != f"{100:032x}":
            continue
        for k in r:
            for grupo in ["renovacao", "revalidacao"]:
                copia = copy.deepcopy(regs)
                valor = copia[idx].pop(k)
                copia[idx].setdefault(grupo, {})[k] = valor
                assert avaliar(serial(copia))["status"] != "aprovada", (idx, k, grupo)
            linhas = list(map(linha, regs))
            base = json.dumps(r, separators=(",", ":")).encode()
            duplicada = b"{" + json.dumps({k: None}).encode()[1:-1] + b"," + base[1:]
            linhas[idx] = resumir(duplicada)
            assert avaliar(b"".join(linhas))["status"] != "aprovada", (idx, k)


def test_e5_cada_linha_corrompida():
    regs = eventos(range(10, 19))
    for idx in range(len(regs)):
        linhas = list(map(linha, regs))
        linhas[idx] = b"corrompida\n"
        r = avaliar(b"".join(linhas))
        if r["status"] == "aprovada":
            assert idx + 1 < len(regs)
            assert r["janela"]["inicio"] > regs[idx + 1]["inicio"][:10]


def servico(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica
    svc = object.__new__(Verifica)
    svc.home = tmp_path
    monkeypatch.setattr(svc, "revalidar_acervo", lambda **kw: {
        "status": "ok", "contagens": {"indisponivel": 0, "igual": 1}, "obras": 1})
    monkeypatch.setattr(svc, "renovar_acervo", lambda **kw: {
        "status": "ok", "candidatas": 0, "renovadas": [], "falhas": [], "sem_renovacao": [], "adiadas": []})
    return svc


def test_f1_append_lf_fsync(tmp_path, monkeypatch):
    from freoa_verifica import acervo_semana as mod
    alvo = tmp_path / "manutencao-historico.jsonl"
    alvo.write_bytes(b"truncado")
    fsync = mod.os.fsync
    sincronizados = []
    def sincronizar(fd):
        sincronizados.append(alvo.read_bytes())
        fsync(fd)
    monkeypatch.setattr(mod.os, "fsync", sincronizar)
    mod.acrescentar(tmp_path, par(10)[0])
    assert alvo.read_bytes() == b"truncado\n" + linha(par(10)[0])
    assert sincronizados and sincronizados[-1] == alvo.read_bytes()


def test_f2_formato_e_ordem(tmp_path, monkeypatch):
    svc = servico(tmp_path, monkeypatch)
    r = svc.manter_acervo()
    bruto = (tmp_path / "manutencao.json").read_bytes()
    assert bruto == json.dumps(r["manutencao"], ensure_ascii=False, sort_keys=True).encode("utf-8")
    assert "id" not in r["manutencao"] and "v" not in r["manutencao"]
    regs = [json.loads(l) for l in (tmp_path / "manutencao-historico.jsonl").read_bytes().split(b"\n")[:-1]]
    assert len(regs) == 2 and regs[0]["id"] == regs[1]["id"]
    assert set(regs[0]) == {"v", "id", "inicio", "status", "falhas", "h"}
    assert regs[0]["status"] == "iniciada"
    assert regs[1] == {"v": 1, "id": regs[0]["id"], **r["manutencao"], "h": regs[1]["h"]}
    assert "h" not in r["manutencao"]


@pytest.mark.parametrize("ponto", ["revalidar_acervo", "renovar_acervo", "write", "replace", "desfecho",
                                   "KeyboardInterrupt", "inicio", "dupla"])
def test_f3_f4_f5_excecoes(tmp_path, monkeypatch, ponto):
    from pathlib import Path
    from freoa_verifica import acervo_semana as mod
    from freoa_verifica import service
    svc = servico(tmp_path, monkeypatch)
    erro = KeyboardInterrupt("SEGREDO") if ponto == "KeyboardInterrupt" else RuntimeError("SEGREDO")
    trabalhou = []
    def falhar(*a, **kw):
        raise erro
    original = svc.revalidar_acervo
    def revalidar(**kw):
        trabalhou.append(True)
        assert (tmp_path / "manutencao-historico.jsonl").read_bytes().endswith(b"\n")
        return original(**kw)
    monkeypatch.setattr(svc, "revalidar_acervo", revalidar)
    if ponto in {"revalidar_acervo", "renovar_acervo"}:
        monkeypatch.setattr(svc, ponto, falhar)
    elif ponto in {"KeyboardInterrupt", "dupla"}:
        monkeypatch.setattr(svc, "revalidar_acervo", falhar)
    elif ponto == "write":
        monkeypatch.setattr(Path, "write_text", falhar)
    elif ponto == "replace":
        monkeypatch.setattr(service.os, "replace", falhar)
    append = mod.acrescentar
    def acrescentar(home, evento):
        if ponto == "inicio" or (ponto in {"desfecho", "dupla"} and evento["status"] != "iniciada"):
            if ponto == "dupla":
                raise OSError("outro")
            raise erro
        append(home, evento)
    monkeypatch.setattr(mod, "acrescentar", acrescentar)
    with pytest.raises(type(erro)) as exc:
        svc.manter_acervo()
    assert exc.value is erro
    alvo = tmp_path / "manutencao-historico.jsonl"
    if ponto == "inicio":
        assert not trabalhou and not alvo.exists()
    else:
        b = alvo.read_bytes()
        assert b"SEGREDO" not in b
        assert avaliar(b)["status"] == "reprovada"
        if ponto not in {"desfecho", "dupla"}:
            assert json.loads(b.split(b"\n")[-2])["erro"] == type(erro).__name__


def test_f6_sete_execucoes(tmp_path, monkeypatch):
    import datetime as dt
    from freoa_verifica.acervo_semana import avaliar as leitor
    svc = servico(tmp_path, monkeypatch)
    class Relogio(datetime):
        dia = 10
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, cls.dia, 12, tzinfo=UTC)
    monkeypatch.setattr(dt, "datetime", Relogio)
    for d in range(10, 17):
        Relogio.dia = d
        svc.manter_acervo()
    r = leitor((tmp_path / "manutencao-historico.jsonl").read_bytes(), HOJE, UTC)
    assert r["status"] == "aprovada" and len(r["dias_concluidos"]) == 7


@pytest.mark.parametrize("ponto", ["write", "flush", "fsync", "close"])
@pytest.mark.parametrize("recusar_compensacao", [False, True])
def test_f7_falha_apos_desfecho_completo(tmp_path, monkeypatch, ponto, recusar_compensacao):
    """N12: a recusa de compensação fixa a fronteira da garantia, como H5."""
    import datetime as dt
    import uuid
    from pathlib import Path
    from freoa_verifica import acervo_semana as mod

    class Relogio(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 16, 12, tzinfo=UTC)

    monkeypatch.setattr(dt, "datetime", Relogio)
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=16))
    controle = tmp_path / "controle"
    controle.mkdir()
    prefixo = serial(eventos(range(10, 16)))
    (controle / mod.ARQUIVO).write_bytes(prefixo)
    servico(controle, monkeypatch).manter_acervo()
    sucesso = (controle / mod.ARQUIVO).read_bytes()
    assert avaliar(sucesso)["status"] == "aprovada"

    alvo = tmp_path / mod.ARQUIVO
    alvo.write_bytes(prefixo)
    svc = servico(tmp_path, monkeypatch)
    abrir = Path.open
    fsync = mod.os.fsync
    erro = OSError("falha posterior aos bytes completos")
    aberturas = 0
    disparado = False
    fd_desfecho = None

    def falhar(etapa):
        nonlocal disparado
        if etapa == ponto and not disparado:
            disparado = True
            raise erro

    class Arquivo:
        def __init__(self, real):
            self.real = real

        def __getattr__(self, nome):
            return getattr(self.real, nome)

        def __enter__(self):
            return self

        def __exit__(self, tipo, valor, traceback):
            self.real.close()
            falhar("close")

        def write(self, dados):
            n = self.real.write(dados)
            # Torna os bytes observáveis antes da exceção, sem editá-los.
            self.real.flush()
            falhar("write")
            return n

        def flush(self):
            self.real.flush()
            falhar("flush")

    def abrir_historico(path, mode="r", *args, **kwargs):
        nonlocal aberturas, fd_desfecho
        if path == alvo and mode == "a+b":
            aberturas += 1
            if disparado and recusar_compensacao:
                raise PermissionError("compensacao recusada")
            real = abrir(path, mode, *args, **kwargs)
            if aberturas == 2:
                fd_desfecho = real.fileno()
                return Arquivo(real)
            return real
        return abrir(path, mode, *args, **kwargs)

    def sincronizar(fd):
        fsync(fd)
        if fd == fd_desfecho:
            falhar("fsync")

    monkeypatch.setattr(Path, "open", abrir_historico)
    monkeypatch.setattr(mod.os, "fsync", sincronizar)
    with pytest.raises(OSError) as exc:
        svc.manter_acervo()
    assert exc.value is erro
    assert disparado
    bruto = alvo.read_bytes()
    if recusar_compensacao:
        assert bruto == sucesso
        assert avaliar(bruto)["status"] == "aprovada"
    else:
        assert avaliar(bruto)["status"] == "reprovada"
        assert bruto != sucesso and bruto.startswith(sucesso)
        ultimo = json.loads(bruto.split(b"\n")[-2])
        assert ultimo["status"] == "indisponivel"
        assert ultimo["falhas"] is True
        assert ultimo["erro"] == "OSError"


@pytest.mark.parametrize("k", ["zero", "um", "metade", "menos_dois", "sem_lf"])
@pytest.mark.parametrize("recusar_compensacao", [False, True])
def test_f8_falha_antes_da_fronteira(tmp_path, monkeypatch, k, recusar_compensacao):
    """N12: prefixos estritos, inclusive desfecho inteiro sem LF, reprovam."""
    import datetime as dt
    import uuid
    from pathlib import Path
    from freoa_verifica import acervo_semana as mod

    class Relogio(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 16, 12, tzinfo=UTC)

    monkeypatch.setattr(dt, "datetime", Relogio)
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=16))
    controle = tmp_path / "controle"
    controle.mkdir()
    prefixo = serial(eventos(range(10, 16)))
    (controle / mod.ARQUIVO).write_bytes(prefixo)
    servico(controle, monkeypatch).manter_acervo()
    sucesso = (controle / mod.ARQUIVO).read_bytes()
    assert avaliar(sucesso)["status"] == "aprovada"

    alvo = tmp_path / mod.ARQUIVO
    alvo.write_bytes(prefixo)
    svc = servico(tmp_path, monkeypatch)
    abrir = Path.open
    erro = OSError("falha anterior à fronteira")
    aberturas = 0
    disparado = False
    dados_controle = sucesso.splitlines(keepends=True)[-1]
    tamanho = {"zero": 0, "um": 1, "metade": len(dados_controle) // 2,
               "menos_dois": len(dados_controle) - 2, "sem_lf": len(dados_controle) - 1}[k]

    class Arquivo:
        def __init__(self, real):
            self.real = real

        def __getattr__(self, nome):
            return getattr(self.real, nome)

        def __enter__(self):
            return self

        def __exit__(self, tipo, valor, traceback):
            self.real.close()

        def write(self, dados):
            nonlocal disparado
            assert dados == dados_controle
            self.real.write(dados[:tamanho])
            self.real.flush()
            disparado = True
            raise erro

    def abrir_historico(path, mode="r", *args, **kwargs):
        nonlocal aberturas
        if path == alvo and mode == "a+b":
            aberturas += 1
            if disparado and recusar_compensacao:
                raise PermissionError("compensação recusada")
            real = abrir(path, mode, *args, **kwargs)
            return Arquivo(real) if aberturas == 2 else real
        return abrir(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", abrir_historico)
    with pytest.raises(OSError) as exc:
        svc.manter_acervo()
    assert exc.value is erro
    assert disparado
    bruto = alvo.read_bytes()
    assert bruto != sucesso
    assert avaliar(bruto)["status"] == "reprovada"


@pytest.mark.parametrize("caso,codigo,motivo", [("ok", 0, None), ("vazio", 1, "sem_historico"),
                                             ("ausente", 1, "sem_historico"),
                                             ("diretorio", 1, "historico_indisponivel")])
def test_g_cli_sem_banco(tmp_path, monkeypatch, capsys, caso, codigo, motivo):
    from freoa_verifica import cli, acervo_semana
    alvo = tmp_path / "manutencao-historico.jsonl"
    if caso == "ok":
        alvo.write_bytes(serial(eventos()))
    elif caso == "vazio":
        alvo.write_bytes(b"")
    elif caso == "diretorio":
        alvo.mkdir()
    semana = acervo_semana.semana
    monkeypatch.setattr(acervo_semana, "semana", lambda home: semana(home, HOJE))
    def proibido(*a, **kw):
        pytest.fail("semana abriu Verifica")
    monkeypatch.setattr(cli, "Verifica", proibido)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(tmp_path), "acervo", "semana", "--json"])
    assert exc.value.code == codigo
    r = json.loads(capsys.readouterr().out)
    assert r["motivo"] == motivo
    assert not list(tmp_path.glob("*.sqlite*"))


def test_d_cr_nao_substitui_lf():
    """N4: splitlines binario nao pode transformar CR em fronteira valida."""
    conteudo = serial(eventos())
    corrompido = conteudo.replace(b"\n", b"\r", 1)
    resultado = avaliar(corrompido)
    assert resultado["status"] == "reprovada"
    assert resultado["linhas_invalidas"]["linhas"] == [1]


@pytest.mark.parametrize("sinal", ["falhas", "lista", "contagem", "revalidacao", "renovacao", "status"])
def test_h1_sinais_sem_recalculo(sinal):
    regs = base_falha()
    idx = next(i for i, r in enumerate(regs) if r["id"] == f"{100:032x}" and "fim" in r)
    f = regs[idx]
    f["falhas"] = False
    if sinal == "falhas":
        f["falhas"] = True
        antes, depois = b'"falhas":true', b'"falhas":false'
    elif sinal == "lista":
        f["renovacao"]["falhas"] = ["http_403"]
        antes, depois = b'["http_403"]', b'[]'
    elif sinal == "contagem":
        f["revalidacao"]["contagens"]["indisponivel"] = 17
        antes, depois = b'"indisponivel":17', b'"indisponivel":0'
    else:
        (f if sinal == "status" else f[sinal])["status"] = "indisponivel"
        antes, depois = b'"status":"indisponivel"', b'"status":"ok"'
    bruto = serial(regs)
    assert avaliar(bruto)["status"] == "reprovada"
    r = avaliar(bruto.replace(antes, depois, 1))
    assert r["status"] == "reprovada"
    assert r["linhas_invalidas"] == {"contagem": 1, "linhas": [idx + 1]}


def test_h2_inserir_remover_cada_byte():
    regs = base_falha()
    linhas = list(map(linha, regs))
    for idx, reg in enumerate(regs):
        if reg["id"] != f"{100:032x}" and idx != 0:
            continue
        original = linhas[idx]
        prefixo, sufixo = b"".join(linhas[:idx]), b"".join(linhas[idx + 1:])
        for off in range(len(original)):
            variantes = [original[:off] + bytes([b]) + original[off:] for b in b'0x }",']
            if off < len(original):
                variantes.append(original[:off] + original[off + 1:])
            for alterada in variantes:
                r = avaliar(prefixo + alterada + sufixo)
                assert idx + 1 in r["linhas_invalidas"]["linhas"], (idx, off)
                assert r["status"] != "aprovada", (idx, off)


def test_h3_trechos_de_2_a_40_bytes():
    regs = base_falha()
    linhas = list(map(linha, regs))
    for idx, reg in enumerate(regs):
        if reg["id"] != f"{100:032x}":
            continue
        original = linhas[idx]
        prefixo, sufixo = b"".join(linhas[:idx]), b"".join(linhas[idx + 1:])
        for off in range(len(original)):
            for tamanho in range(2, min(40, len(original) - off) + 1):
                for troca in (b"", b"x" * tamanho):
                    alterada = original[:off] + troca + original[off + tamanho:]
                    r = avaliar(prefixo + alterada + sufixo)
                    assert r["status"] != "aprovada", (idx, off, tamanho)
                    assert idx + 1 in r["linhas_invalidas"]["linhas"]


@pytest.mark.parametrize("defeito", ["caractere", "maiusculas", "ausente", "primeira",
                                    "duplicado", "espaco", "outra", "curto", "longo", "numero"])
def test_h4_formato_do_resumo(defeito):
    regs = eventos()
    original = linha(regs[-1])[:-1]
    resumo = original[-66:-2]
    corpo = original[:-72] + b"}"
    if defeito == "caractere":
        ruim = original[:-66] + (b"0" if resumo[:1] != b"0" else b"1") + original[-65:]
    elif defeito == "maiusculas":
        ruim = original[:-66] + resumo.upper() + b'"}'
    elif defeito == "ausente":
        ruim = corpo
    elif defeito == "primeira":
        ruim = b'{"h":"' + resumo + b'",' + corpo[1:]
    elif defeito == "duplicado":
        ruim = resumir(b'{"h":"' + resumo + b'",' + corpo[1:])[:-1]
    elif defeito == "espaco":
        ruim = original + b" "
    elif defeito == "outra":
        ruim = original[:-66] + linha(regs[0])[-67:-3] + b'"}'
    elif defeito == "curto":
        ruim = original[:-66] + resumo[:-1] + b'"}'
    elif defeito == "longo":
        ruim = original[:-66] + resumo + b'0"}'
    else:
        ruim = corpo[:-1] + b',"h":1}'
    r = avaliar(serial(regs[:-1]) + ruim + b"\n")
    assert r["status"] == "reprovada"
    assert r["linhas_invalidas"] == {"contagem": 1, "linhas": [14]}


def test_limite_declarado_forja_com_resumo_recalculado():
    """N1: operador pode forjar linha inteira recalculando o resumo; fora do modelo."""
    regs = base_falha()
    assert avaliar(serial(regs))["status"] == "reprovada"
    for r in regs:
        r["falhas"] = False
    r = avaliar(serial(regs))
    assert r["status"] == "aprovada"
    assert r["linhas_invalidas"]["contagem"] == 0


@pytest.mark.parametrize("evento", [{"h": "x"}, {}, {"valor": float("nan")}])
@pytest.mark.parametrize("existente", [False, True])
def test_h6_evento_recusado_sem_tocar_arquivo(tmp_path, evento, existente):
    from freoa_verifica.acervo_semana import ARQUIVO, acrescentar
    alvo = tmp_path / ARQUIVO
    if existente:
        alvo.write_bytes(b"preservar")
    with pytest.raises(ValueError):
        acrescentar(tmp_path, evento)
    assert alvo.exists() is existente
    if existente:
        assert alvo.read_bytes() == b"preservar"


def test_h6_toda_linha_gravada_confere(tmp_path):
    from freoa_verifica.acervo_semana import ARQUIVO, acrescentar
    for reg in eventos():
        acrescentar(tmp_path, reg)
    bruto = (tmp_path / ARQUIVO).read_bytes()
    for raw in bruto.split(b"\n")[:-1]:
        assert raw[-72:-66] == b',"h":"'
        assert raw[-2:] == b'"}'
        assert sha256(raw[:-72] + b"}").hexdigest().encode() == raw[-66:-2]
    r = avaliar(bruto)
    assert r["status"] == "aprovada"
    assert r["linhas_invalidas"]["contagem"] == 0
