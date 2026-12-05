"""Orçamento e disjuntor do Planalto (D12 do desenho 1.4.0 final, Task 3.3)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from freoa_verifica.orcamento_planalto import Orcamento, Permissao


def fixo(iso: str):
    momento = datetime.fromisoformat(iso)
    return lambda: momento


class Relogio:
    def __init__(self, iso: str) -> None:
        self.agora = datetime.fromisoformat(iso)

    def __call__(self) -> datetime:
        return self.agora


def consumir(o: Orcamento, n: int, categoria: str = "carga") -> None:
    for _ in range(n):
        assert o.permitir(categoria).ok
        o.registrar(200, False)


def semear(caminho: Path, **contadores: int) -> None:
    """Ajusta contadores do estado já gravado (evita 15.000 gravações atômicas)."""
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["contadores"].update(contadores)
    caminho.write_text(json.dumps(dados), encoding="utf-8")


NOITE = "2026-12-10T23:00-03:00"
DIA = "2026-12-10T12:00-03:00"


def test_noite_2s_e_teto_15000(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    p = o.permitir("carga")
    assert p == Permissao(ok=True, espera_s=2.0, motivo=None)
    semear(caminho, periodo=14998)
    o = Orcamento(caminho, relogio=fixo(NOITE))
    consumir(o, 2)  # 14.999 e 15.000
    negada = o.permitir("carga")
    assert not negada.ok
    assert negada.motivo == "teto_periodo"
    assert negada.espera_s > 0


def test_dia_5s_e_teto_4000(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    assert o.permitir("carga").espera_s == 5.0
    semear(caminho, periodo=3999)
    o = Orcamento(caminho, relogio=fixo(DIA))
    assert o.permitir("carga").ok  # 4.000ª
    assert not o.permitir("carga").ok


def test_fronteiras_da_janela_noturna(tmp_path):
    for iso, espera in [
        ("2026-12-10T19:59:59-03:00", 5.0),
        ("2026-12-10T20:00:00-03:00", 2.0),
        ("2026-12-11T06:59:59-03:00", 2.0),
        ("2026-12-11T07:00:00-03:00", 5.0),
    ]:
        o = Orcamento(tmp_path / f"{iso[:19].replace(':', '')}.json", relogio=fixo(iso))
        assert o.permitir("carga").espera_s == espera, iso


def test_horario_utc_converte_para_sao_paulo(tmp_path):
    # 23:00Z = 20:00 em São Paulo: noite
    o = Orcamento(tmp_path / "o.json", relogio=fixo("2026-12-10T23:00:00+00:00"))
    assert o.permitir("carga").espera_s == 2.0
    # 09:30Z = 06:30 em São Paulo: ainda noite
    o = Orcamento(tmp_path / "p.json", relogio=fixo("2026-12-10T09:30:00+00:00"))
    assert o.permitir("carga").espera_s == 2.0


def test_noite_que_cruza_a_meia_noite_tem_um_teto_so(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio("2026-12-10T23:00-03:00")
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok
    semear(caminho, periodo=15000)
    relogio.agora = datetime.fromisoformat("2026-12-11T01:00-03:00")
    assert not Orcamento(caminho, relogio=relogio).permitir("carga").ok
    # nova noite (20h do dia 11) zera
    relogio.agora = datetime.fromisoformat("2026-12-11T20:00-03:00")
    assert Orcamento(caminho, relogio=relogio).permitir("carga").ok


def test_teto_do_dia_zera_na_noite_e_vice_versa(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio(DIA)
    o = Orcamento(caminho, relogio=relogio)
    o.permitir("carga")
    semear(caminho, periodo=4000)
    assert not Orcamento(caminho, relogio=relogio).permitir("carga").ok
    relogio.agora = datetime.fromisoformat(NOITE)
    assert Orcamento(caminho, relogio=relogio).permitir("carga").ok


def test_renovacao_2000_por_dia_civil(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio(DIA)
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("renovacao").ok
    semear(caminho, renovacao=2000)
    o = Orcamento(caminho, relogio=relogio)
    negada = o.permitir("renovacao")
    assert not negada.ok and negada.motivo == "teto_renovacao"
    assert o.permitir("demanda").ok  # outra categoria segue
    # dia civil seguinte (00:30 do dia 11, ainda noite da véspera) zera a categoria
    relogio.agora = datetime.fromisoformat("2026-12-11T00:30-03:00")
    assert Orcamento(caminho, relogio=relogio).permitir("renovacao").ok


def test_demanda_500_por_dia(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    consumir(o, 2, "demanda")
    semear(caminho, demanda=499)
    o = Orcamento(caminho, relogio=fixo(DIA))
    consumir(o, 1, "demanda")  # 500ª
    negada = o.permitir("demanda")
    assert not negada.ok and negada.motivo == "teto_demanda"
    assert o.permitir("renovacao").ok


def test_todas_as_categorias_contam_no_teto_do_periodo(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    assert o.permitir("demanda").ok
    semear(caminho, periodo=4000)
    assert not Orcamento(caminho, relogio=fixo(DIA)).permitir("renovacao").ok


def test_permissao_negada_nao_consome(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    o.permitir("carga")
    semear(caminho, periodo=4000)
    o = Orcamento(caminho, relogio=fixo(DIA))
    for _ in range(3):
        assert not o.permitir("carga").ok
    assert json.loads(caminho.read_text(encoding="utf-8"))["contadores"]["periodo"] == 4000


def test_categoria_invalida_levanta(tmp_path):
    with pytest.raises(ValueError):
        Orcamento(tmp_path / "o.json", relogio=fixo(DIA)).permitir("outra")  # type: ignore[arg-type]


def test_relogio_sem_fuso_levanta(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=lambda: datetime(2026, 12, 10, 12, 0))
    with pytest.raises(ValueError):
        o.permitir("carga")


@pytest.mark.parametrize("status,desafio", [(403, False), (429, False), (200, True), (503, True)])
def test_disjuntor_abre_em_403_429_ou_desafio(tmp_path, status, desafio):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    o.registrar(status, desafio)
    negada = o.permitir("carga")
    assert not negada.ok and negada.motivo == "disjuntor"
    assert negada.espera_s == pytest.approx(24 * 3600)


def test_disjuntor_403_para_24h_e_sobrevive_ao_reinicio(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo("2026-12-10T23:00-03:00"))
    o.registrar(403, False)
    o2 = Orcamento(tmp_path / "o.json", relogio=fixo("2026-12-11T22:59-03:00"))
    assert not o2.permitir("demanda").ok
    o3 = Orcamento(tmp_path / "o.json", relogio=fixo("2026-12-11T23:01-03:00"))
    assert o3.permitir("demanda").ok


def test_disjuntor_vale_para_todas_as_categorias(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    o.registrar(429, False)
    assert [o.permitir(c).ok for c in ("carga", "renovacao", "demanda")] == [False] * 3


def test_apos_24h_a_janela_de_erros_recomeca(tmp_path):
    relogio = Relogio(NOITE)
    o = Orcamento(tmp_path / "o.json", relogio=relogio)
    o.registrar(403, False)
    relogio.agora += timedelta(hours=24, seconds=1)
    o = Orcamento(tmp_path / "o.json", relogio=relogio)
    assert o.permitir("carga").ok
    o.registrar(200, False)
    assert o.permitir("carga").ok  # não reabre por resíduo da janela


def test_disjuntor_erro_acima_de_5_por_cento_em_100(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    for _ in range(94):
        o.registrar(200, False)
    assert o.permitir("carga").ok
    for _ in range(6):
        o.registrar(500, False)
    negada = o.permitir("carga")
    assert not negada.ok and negada.motivo == "disjuntor"


def test_cinco_por_cento_exatos_nao_abrem(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    for _ in range(95):
        o.registrar(200, False)
    for _ in range(5):
        o.registrar(None, False)  # falha de rede conta como erro
    assert o.permitir("carga").ok


def test_janela_menor_que_100_nao_abre_por_percentual(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    o.registrar(500, False)
    o.registrar(200, False)
    assert o.permitir("carga").ok


def test_janela_desliza_e_erro_antigo_sai(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    for _ in range(5):
        o.registrar(500, False)
    for _ in range(95):
        o.registrar(200, False)
    assert o.permitir("carga").ok  # 5/100
    for _ in range(5):
        o.registrar(200, False)  # os 5 erros antigos saem da janela
    for _ in range(5):
        o.registrar(500, False)  # 5/100; acumulado seria 10/105
    assert o.permitir("carga").ok
    o.registrar(500, False)  # sai um 200: 6/100
    assert not o.permitir("carga").ok


def test_404_e_redirecionamento_nao_sao_erro(tmp_path):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    for _ in range(50):
        o.registrar(404, False)
        o.registrar(301, False)
    assert o.permitir("carga").ok


def test_janela_de_erros_sobrevive_ao_reinicio(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    for _ in range(94):
        o.registrar(200, False)
    for _ in range(5):
        o.registrar(500, False)
    o2 = Orcamento(caminho, relogio=fixo(NOITE))
    o2.registrar(500, False)
    assert not o2.permitir("carga").ok


def test_contadores_sobrevivem_ao_reinicio(tmp_path):
    caminho = tmp_path / "o.json"
    consumir(Orcamento(caminho, relogio=fixo(DIA)), 3, "demanda")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert dados["contadores"]["demanda"] == 3
    assert dados["contadores"]["periodo"] == 3


def test_gravacao_atomica_sem_resto_de_temporario(tmp_path):
    caminho = tmp_path / "sub" / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    o.permitir("carga")
    assert caminho.exists()
    assert [p.name for p in caminho.parent.iterdir()] == ["o.json"]
    json.loads(caminho.read_text(encoding="utf-8"))


def test_falha_na_gravacao_preserva_estado_anterior(tmp_path, monkeypatch):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    o.permitir("carga")
    antes = caminho.read_bytes()

    def falha(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr("freoa_verifica.orcamento_planalto.os.replace", falha)
    with pytest.raises(OSError):
        o.permitir("carga")
    monkeypatch.undo()
    assert caminho.read_bytes() == antes
    assert [p.name for p in tmp_path.iterdir()] == ["o.json"]


def test_estado_ilegivel_nega_e_nao_apaga(tmp_path):
    caminho = tmp_path / "o.json"
    caminho.write_text("{não é json", encoding="utf-8")
    o = Orcamento(caminho, relogio=fixo(DIA))
    negada = o.permitir("carga")
    assert not negada.ok and negada.motivo == "estado_ilegivel"
    with pytest.raises(ValueError):
        o.registrar(403, False)
    assert caminho.read_text(encoding="utf-8") == "{não é json"


def test_estado_sem_arquivo_comeca_vazio(tmp_path):
    o = Orcamento(tmp_path / "novo.json", relogio=fixo(DIA))
    assert o.permitir("carga").ok


def test_relogio_padrao_e_aware(tmp_path):
    o = Orcamento(tmp_path / "o.json")
    assert o.permitir("carga").espera_s in (2.0, 5.0)
