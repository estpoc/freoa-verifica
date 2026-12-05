"""Task 4.3: tarefa do Agendador do Windows só com usuário conectado e com recuperação de início perdido (R2).

O XML é gerado por função pura e a chamada de `schtasks` é isolada e testada por dublê: nenhuma tarefa real.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from freoa_verifica import acervo_manutencao as agenda

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def _raiz(xml: str) -> ET.Element:
    return ET.fromstring(xml.encode("utf-16"))  # noqa: S314  # XML gerado pelo próprio código, não é entrada externa


@pytest.fixture
def fv_falso(monkeypatch, tmp_path):
    monkeypatch.setattr(agenda, "caminho_fv", lambda: tmp_path / "venv & co" / "Scripts" / "fv.exe")
    return tmp_path / "venv & co" / "Scripts" / "fv.exe"


def test_xml_somente_com_usuario_conectado(fv_falso, tmp_path):
    raiz = _raiz(agenda.gerar_xml_tarefa(tmp_path / "home", "05:43"))
    principal = raiz.find("t:Principals/t:Principal", NS)
    assert principal.findtext("t:LogonType", namespaces=NS) == "InteractiveToken"
    assert principal.findtext("t:RunLevel", namespaces=NS) == "LeastPrivilege"
    # Sem senha armazenada nem conta fixa: nada de S4U/Password/ServiceAccount.
    assert principal.find("t:UserId", NS) is None
    texto = agenda.gerar_xml_tarefa(tmp_path / "home", "05:43")
    assert "S4U" not in texto and "Password" not in texto and "ServiceAccount" not in texto


def test_xml_executa_assim_que_possivel_apos_inicio_perdido(fv_falso, tmp_path):
    raiz = _raiz(agenda.gerar_xml_tarefa(tmp_path / "home", "05:43"))
    assert raiz.findtext("t:Settings/t:StartWhenAvailable", namespaces=NS) == "true"
    assert raiz.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=NS) == "IgnoreNew"


def test_xml_horario_e_intervalo(fv_falso, tmp_path):
    raiz = _raiz(agenda.gerar_xml_tarefa(tmp_path / "home", "06:15", intervalo_horas=3))
    gatilho = raiz.find("t:Triggers/t:CalendarTrigger", NS)
    assert gatilho.findtext("t:StartBoundary", namespaces=NS).endswith("T06:15:00")
    assert gatilho.findtext("t:Repetition/t:Interval", namespaces=NS) == "PT3H"


def test_xml_acao_escapa_caminho_e_home_com_caracteres_especiais(fv_falso, tmp_path):
    home = tmp_path / "home & <dados>"
    raiz = _raiz(agenda.gerar_xml_tarefa(home, "05:43"))
    exec_ = raiz.find("t:Actions/t:Exec", NS)
    assert exec_.findtext("t:Command", namespaces=NS) == str(fv_falso)
    argumentos = exec_.findtext("t:Arguments", namespaces=NS)
    assert argumentos == " ".join(f'"{a}"' if " " in a else a for a in agenda.argumentos(home))
    assert str(home) in argumentos


def test_xml_e_funcao_pura_sem_efeito_no_sistema(fv_falso, tmp_path, monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("gerar_xml_tarefa não pode executar processo")

    monkeypatch.setattr("subprocess.run", proibido)
    home = tmp_path / "home"
    assert agenda.gerar_xml_tarefa(home, "05:43") == agenda.gerar_xml_tarefa(home, "05:43")
    assert not home.exists()


def test_registrar_chama_schtasks_create_xml_sem_credenciais(fv_falso, tmp_path):
    chamadas: list[list[str]] = []
    conteudo: list[str] = []

    def executar(cmd):
        chamadas.append(cmd)
        conteudo.append(Path(cmd[cmd.index("/XML") + 1]).read_text(encoding="utf-16"))
        return 0, "SUCCESS", ""

    home = tmp_path / "home"
    home.mkdir()
    r = agenda.registrar_tarefa_windows(home, "05:43", 2, executar=executar)
    assert len(chamadas) == 1
    cmd = chamadas[0]
    assert cmd[:4] == ["schtasks", "/Create", "/TN", agenda.TAREFA_WIN]
    assert "/XML" in cmd and cmd[-1] == "/F"
    assert not {"/RU", "/RP", "/SC", "/IT"} & set(cmd)
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in conteudo[0]
    assert r["status"] == "ok" and r["plataforma"] == "windows" and r["codigo"] == 0


def test_registrar_falha_do_schtasks_vira_erro(fv_falso, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = agenda.registrar_tarefa_windows(home, "05:43", 2, executar=lambda cmd: (1, "", "ERROR: Access is denied."))
    assert r["status"] == "erro" and r["codigo"] == 1 and "denied" in r["erro"]


def test_registrar_schtasks_ausente_vira_erro(fv_falso, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = agenda.registrar_tarefa_windows(home, "05:43", 2, executar=lambda cmd: (127, "", "nao encontrado"))
    assert r["status"] == "erro" and r["codigo"] == 127


def test_instalar_no_windows_usa_o_registro_isolado(fv_falso, tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(agenda, "_recusa_root", lambda: None)
    monkeypatch.setattr(agenda, "caminho_inseguro", lambda p: None)
    vistos: list[list[str]] = []
    agenda.definir_executar_sistema(lambda cmd: vistos.append(cmd) or (0, "", ""))
    try:
        home = tmp_path / "home"
        home.mkdir()
        r = agenda.agendar_instalar(home, "05:43")
    finally:
        agenda.definir_executar_sistema(None)
    assert r["status"] == "ok" and r["executa_ao_voltar"] is True
    assert [c[:2] for c in vistos] == [["schtasks", "/Create"]]
