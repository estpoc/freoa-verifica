"""Rodada 9: Job/relógio/CDP sintéticos gerados aqui; nenhuma rede."""

import json
from types import SimpleNamespace

import pytest

from freoa_verifica.assistida import ambiente as a
from freoa_verifica.assistida import automatizada as n


@pytest.fixture
def job(monkeypatch):
    agora = [0.0]
    acoes = []
    estado = SimpleNamespace(ativos=lambda: 1, codigo=lambda: 0, termino=True, consulta=True)
    monkeypatch.setattr(n.time, "monotonic", lambda: agora[0])
    monkeypatch.setattr(n.time, "sleep", lambda dt: agora.__setitem__(0, agora[0] + dt))
    monkeypatch.setattr(a, "_processos_do_perfil", lambda *_: pytest.fail("CIM não prova Job vazio"))

    def terminar(*_):
        acoes.append(("terminate", agora[0]))
        return estado.termino

    def consultar(_, classe, ponteiro, *___):
        assert classe == 1
        acoes.append(("query", agora[0]))
        ponteiro._obj.ActiveProcesses = estado.ativos()
        return estado.consulta

    def fechar(*_):
        acoes.append(("handle", agora[0]))

    kernel = SimpleNamespace(TerminateJobObject=terminar, QueryInformationJobObject=consultar, CloseHandle=fechar)
    monkeypatch.setattr(a, "_dlls", lambda: (kernel, None))
    proc = SimpleNamespace(_fv_job=123, poll=lambda: estado.codigo())
    enc = n.EncerramentoAtivo(proc)
    enc.gracioso = lambda: acoes.append(("close", agora[0]))
    return SimpleNamespace(enc=enc, estado=estado, agora=agora, acoes=acoes, kernel=kernel)


def test_gracioso_prova_job_sem_terminate(job):
    job.estado.ativos = lambda: int(job.agora[0] < 0.3)
    job.enc.fechar()
    assert job.enc.saida_confirmada
    assert job.acoes[0][0] == "close" and job.acoes[-1][0] == "handle"
    assert not any(x[0] == "terminate" for x in job.acoes)
    assert job.enc.proc._fv_job is None


def test_gracioso_sem_saida_cai_no_terminate_e_prova(job):
    job.estado.ativos = lambda: int(not any(x[0] == "terminate" for x in job.acoes))
    job.enc.fechar()
    assert job.enc.saida_confirmada
    assert job.acoes[0][0] == "close"
    assert next(t for acao, t in job.acoes if acao == "terminate") == pytest.approx(n.PRAZO_GRACIOSO_S)


@pytest.mark.parametrize("erro", [OSError, a.RecusaSessao, n.t.RespostaInvalida])
def test_gracioso_canal_perdido_cai_no_terminate_sem_esperar(job, erro):
    def falhar():
        raise erro("SEGREDO")
    job.enc.gracioso = falhar
    job.estado.ativos = lambda: 0
    job.enc.fechar()
    assert job.enc.saida_confirmada and job.acoes[0] == ("terminate", 0)


def test_job_esvazia_apos_15s_mas_dentro_do_novo_prazo(job):
    job.enc.gracioso = None
    job.estado.ativos = lambda: int(job.agora[0] < 20)
    job.enc.fechar()
    assert job.enc.saida_confirmada
    assert 20 <= job.agora[0] < n.PRAZO_SAIDA_ATIVA_S


@pytest.mark.parametrize("filho,principal", [(True, False), (False, True)])
def test_prazo_sem_prova_recusa_e_fecha_handle(job, filho, principal):
    job.estado.ativos = lambda: int(filho)
    job.estado.codigo = lambda: None if principal else 0
    with pytest.raises(a.RecusaSessao, match="SAIDA_ASSISTIDA_NAO_CONFIRMADA"):
        job.enc.fechar()
    assert not job.enc.saida_confirmada and job.enc.proc._fv_job is None
    assert job.agora[0] == pytest.approx(n.PRAZO_GRACIOSO_S + n.PRAZO_SAIDA_ATIVA_S)
    assert job.acoes[-1][0] == "handle"


@pytest.mark.parametrize("fase", ["gracioso", "forcado"])
def test_consulta_job_falha_nunca_confirma(job, fase):
    if fase == "forcado":
        job.enc.gracioso = None
    job.estado.consulta = False
    with pytest.raises(a.RecusaSessao, match="CONSULTA_JOB_NAVEGADOR_FALHOU"):
        job.enc.fechar()
    assert not job.enc.saida_confirmada and job.acoes[-1][0] == "handle"


def test_terminate_falha_nunca_confirma(job):
    job.enc.gracioso = None
    job.estado.termino = False
    with pytest.raises(a.RecusaSessao, match="TERMINO_JOB_NAVEGADOR_FALHOU"):
        job.enc.fechar()
    assert not job.enc.saida_confirmada and job.acoes[-1][0] == "handle"


def test_diagnostico_registra_sequencia_tempos_tipos_e_codigo(job, tmp_path, monkeypatch):
    path = tmp_path / "trace.jsonl"
    job.enc.diagnostico = n.DiagnosticoCDP(path)
    job.estado.codigo = lambda: None if job.agora[0] < 0.2 else 7
    job.estado.ativos = lambda: int(job.agora[0] < n.PRAZO_GRACIOSO_S + 0.2)
    chamadas = []
    def tipos(*args):
        chamadas.append(job.agora[0])
        return {"utility": 1}
    monkeypatch.setattr(n, "_tipos_processos_job", tipos)
    job.enc.fechar()
    linhas = [json.loads(l) for l in path.read_text().splitlines()]
    eventos = [l["evento"] for l in linhas]
    assert eventos[0] == "encerramento.inicio"
    assert eventos.index("encerramento.Browser.close_enviado") < eventos.index("encerramento.TerminateJobObject_inicio")
    assert eventos.index("encerramento.TerminateJobObject_retorno") < eventos.index("encerramento.saida_confirmada")
    assert eventos[-1] == "encerramento.handle_fechado"
    amostras = [l for l in linhas if l["evento"] == "encerramento.amostra"]
    assert amostras[0]["codigo_principal"] is None
    assert amostras[-1]["ActiveProcesses"] == 0 and amostras[-1]["codigo_principal"] == 7
    assert any(l.get("tipos") == {"utility": 1} for l in amostras)
    assert len(chamadas) < len(amostras)
    assert [l["monotonic_s"] for l in linhas] == sorted(l["monotonic_s"] for l in linhas)


def test_diagnostico_desligado_nao_enumera(job, monkeypatch):
    monkeypatch.setattr(n, "_tipos_processos_job", lambda *_: pytest.fail("diagnóstico não habilitado"))
    job.estado.ativos = lambda: int(job.agora[0] < 0.2)
    job.enc.fechar()
    assert job.enc.saida_confirmada


def test_diagnostico_disco_indisponivel_nao_impede_terminate(job, tmp_path):
    job.enc.diagnostico = n.DiagnosticoCDP(tmp_path / "ausente" / "trace.jsonl")
    job.enc.gracioso = None
    job.estado.ativos = lambda: 0
    job.enc.fechar()
    assert job.enc.saida_confirmada and job.acoes[0][0] == "terminate"


@pytest.mark.parametrize("tipo,esperado", [("", "principal"), ("utility", "utility"),
    ("renderer", "renderer"), ("gpu-process", "gpu-process"), ("SEGREDO", "outro")])
def test_diagnostico_tipo_processo_so_lista_fechada(tipo, esperado, monkeypatch):
    linha = '"C:\\SEGREDO\\brave.exe" --user-data-dir="C:\\SEGREDO" --token=SEGREDO'
    args = ["brave.exe", "--user-data-dir=C:\\SEGREDO", "--token=SEGREDO"]
    if tipo:
        linha += " --type=" + tipo
        args.append("--type=" + tipo)
    monkeypatch.setattr(a, "_argumentos_processo", lambda _: args)
    assert n._tipo_processo(linha) == esperado


def test_pipe_de_fechamento_nao_bloqueia_kill(job, monkeypatch):
    # Se o consumidor não lê mais, o envio final deve poder falhar sem travar.
    def nao_bloquear(fd, blocking):
        assert fd == 456 and blocking is False
        job.acoes.append(("pipe_nao_bloqueante", job.agora[0]))
    monkeypatch.setattr(n.os, "set_blocking", nao_bloquear, raising=False)

    def comando(metodo):
        assert metodo == "Browser.close" and job.acoes[-1][0] == "pipe_nao_bloqueante"
        raise BlockingIOError("SEGREDO")
    job.enc.gracioso = lambda: job.enc.pedir_fechamento(
        SimpleNamespace(comando=comando), SimpleNamespace(fileno=lambda: 456))
    job.estado.ativos = lambda: 0
    job.enc.fechar()
    assert job.enc.saida_confirmada and job.acoes[1] == ("terminate", 0)


def test_flags_de_rede_so_no_ativo(tmp_path):
    extras = {"--disable-component-update", "--disable-background-networking", "--no-pings", "--disable-domain-reliability"}
    ativo = a.argumentos(tmp_path / "brave.exe", tmp_path, "about:blank", automatizado=True,
                        url_declarada="https://www.planalto.gov.br/robots.txt")
    passivo = a.argumentos(tmp_path / "brave.exe", tmp_path, "about:blank")
    assert extras <= set(ativo) and not extras.intersection(passivo)
    assert len(ativo) == len(set(ativo))


@pytest.mark.skipif(n.os.name != "nt", reason="pipe anônimo do Windows")
def test_pipe_nao_bloqueante_sem_os_set_blocking(monkeypatch):
    """R14: no Windows com Python 3.11 não há os.set_blocking; o caminho
    alternativo põe o pipe real em PIPE_NOWAIT e a escrita cheia não trava."""
    import ctypes
    import msvcrt
    import os
    from ctypes import wintypes

    monkeypatch.delattr(n.os, "set_blocking", raising=False)
    leitura, escrita = os.pipe()
    try:
        n._nao_bloquear(escrita)
        estado = wintypes.DWORD(0)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetNamedPipeHandleStateW.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
                                                    *([wintypes.LPVOID] * 5))
        assert kernel.GetNamedPipeHandleStateW(msvcrt.get_osfhandle(escrita), ctypes.byref(estado),
                                               None, None, None, None, 0)
        assert estado.value & 1  # PIPE_NOWAIT
    finally:
        os.close(leitura)
        os.close(escrita)
