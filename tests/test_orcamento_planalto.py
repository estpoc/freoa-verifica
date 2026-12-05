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
    o.registrar(200, False)
    semear(caminho, periodo_noite=14998)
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
    o.registrar(200, False)
    semear(caminho, periodo_dia=3999)
    o = Orcamento(caminho, relogio=fixo(DIA))
    assert o.permitir("carga").ok  # 4.000ª
    o.registrar(200, False)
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


def test_teto_noturno_e_do_dia_civil_nos_dois_trechos(tmp_path):
    """Decisão XXXX: 00h-7h e 20h-24h do mesmo dia civil dividem os 15.000."""
    caminho = tmp_path / "o.json"
    relogio = Relogio("2026-12-11T00:00-03:00")
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok  # 1ª da madrugada
    o.registrar(200, False)
    semear(caminho, periodo_noite=14_998)  # madrugada quase no teto (cenário 12.600 + 7.200)
    relogio.agora = datetime.fromisoformat("2026-12-11T20:00-03:00")
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok  # 14.999
    o.registrar(200, False)
    assert o.permitir("carga").ok  # 15.000
    o.registrar(200, False)
    negada = o.permitir("carga")
    assert not negada.ok and negada.motivo == "teto_periodo"
    assert json.loads(caminho.read_text(encoding="utf-8"))["contadores"]["periodo_noite"] == 15_000
    # o dia civil seguinte zera
    relogio.agora = datetime.fromisoformat("2026-12-12T00:00-03:00")
    assert Orcamento(caminho, relogio=relogio).permitir("carga").ok


def test_teto_noturno_sobrevive_a_manha_e_tarde_do_mesmo_dia(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio("2026-12-11T03:00-03:00")
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok
    o.registrar(200, False)
    semear(caminho, periodo_noite=15_000)
    relogio.agora = datetime.fromisoformat("2026-12-11T12:00-03:00")
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok  # dia tem teto próprio
    o.registrar(200, False)
    relogio.agora = datetime.fromisoformat("2026-12-11T21:00-03:00")
    negada = Orcamento(caminho, relogio=relogio).permitir("carga")
    assert not negada.ok and negada.motivo == "teto_periodo"
    assert negada.espera_s == pytest.approx(3 * 3600)  # até a meia-noite


def test_teto_do_dia_zera_na_noite_e_vice_versa(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio(DIA)
    o = Orcamento(caminho, relogio=relogio)
    o.permitir("carga")
    o.registrar(200, False)
    semear(caminho, periodo_dia=4000)
    assert not Orcamento(caminho, relogio=relogio).permitir("carga").ok
    relogio.agora = datetime.fromisoformat(NOITE)
    assert Orcamento(caminho, relogio=relogio).permitir("carga").ok


def test_renovacao_2000_por_dia_civil(tmp_path):
    caminho = tmp_path / "o.json"
    relogio = Relogio(DIA)
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("renovacao").ok
    o.registrar(200, False)
    semear(caminho, renovacao=2000)
    o = Orcamento(caminho, relogio=relogio)
    negada = o.permitir("renovacao")
    assert not negada.ok and negada.motivo == "teto_renovacao"
    assert o.permitir("demanda").ok  # outra categoria segue
    o.registrar(200, False)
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
    o.registrar(200, False)
    semear(caminho, periodo_dia=4000)
    assert not Orcamento(caminho, relogio=fixo(DIA)).permitir("renovacao").ok


def test_permissao_negada_nao_consome(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(DIA))
    o.permitir("carga")
    o.registrar(200, False)
    semear(caminho, periodo_dia=4000)
    o = Orcamento(caminho, relogio=fixo(DIA))
    for _ in range(3):
        assert not o.permitir("carga").ok
    assert json.loads(caminho.read_text(encoding="utf-8"))["contadores"]["periodo_dia"] == 4000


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
    assert dados["contadores"]["periodo_dia"] == 3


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
    o.registrar(200, False)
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


# --- rodada 2: resposta não consolidada, fronteiras e validação do estado ---


def _falha(*a, **k):
    raise OSError("disco cheio")


@pytest.mark.parametrize("caso", ["403", "429", "desafio", "sexto_erro"])
def test_gravacao_falha_ao_abrir_disjuntor_mantem_bloqueio_no_reinicio(tmp_path, monkeypatch, caso):
    caminho = tmp_path / "o.json"
    relogio = Relogio(NOITE)
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok
    if caso == "sexto_erro":
        for _ in range(94):
            o.registrar(200, False)
        for _ in range(5):
            o.registrar(500, False)
    resposta = {"403": (403, False), "429": (429, False), "desafio": (200, True), "sexto_erro": (500, False)}[caso]
    monkeypatch.setattr("freoa_verifica.orcamento_planalto.os.replace", _falha)
    with pytest.raises(OSError):
        o.registrar(*resposta)
    # mesmo objeto: nega enquanto o disco falha (sem tentar gravar)
    assert o.permitir("carga").motivo == "disjuntor"
    monkeypatch.undo()
    # reinício um minuto depois, disco recuperado
    relogio.agora += timedelta(minutes=1)
    reiniciado = Orcamento(caminho, relogio=relogio).permitir("carga")
    assert not reiniciado.ok and reiniciado.motivo == "disjuntor"
    assert reiniciado.espera_s == pytest.approx(24 * 3600 - 60)
    # passadas as 24 h o orçamento volta e o marcador não sobra
    relogio.agora += timedelta(hours=24)
    assert Orcamento(caminho, relogio=relogio).permitir("carga").ok
    assert [p.name for p in tmp_path.iterdir()] == ["o.json"]


def test_gravacao_falha_inclusive_do_marcador_ainda_nega_no_mesmo_processo(tmp_path, monkeypatch):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    monkeypatch.setattr("freoa_verifica.orcamento_planalto.os.replace", _falha)
    monkeypatch.setattr("freoa_verifica.orcamento_planalto.os.open", _falha)
    with pytest.raises(OSError):
        o.registrar(403, False)
    negada = o.permitir("carga")
    assert not negada.ok and negada.motivo == "disjuntor"


def test_marcador_corrompido_nega_com_estado_ilegivel(tmp_path):
    caminho = tmp_path / "o.json"
    Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga")
    (tmp_path / "o.json.disjuntor").write_text("{trunc", encoding="utf-8")
    assert Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").motivo == "estado_ilegivel"


@pytest.mark.parametrize("categoria,teto", [("renovacao", 2000), ("demanda", 500)])
def test_categoria_conta_persiste_e_teto_exato(tmp_path, categoria, teto):
    caminho = tmp_path / "o.json"
    relogio = Relogio(DIA)
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir(categoria).ok
    o.registrar(200, False)
    semear(caminho, **{categoria: teto - 2})
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir(categoria).ok  # teto-1
    o.registrar(200, False)
    assert json.loads(caminho.read_text(encoding="utf-8"))["contadores"][categoria] == teto - 1
    o = Orcamento(caminho, relogio=relogio)  # reinício
    assert o.permitir(categoria).ok  # a do teto, aceita
    o.registrar(200, False)
    assert json.loads(caminho.read_text(encoding="utf-8"))["contadores"][categoria] == teto
    negada = Orcamento(caminho, relogio=relogio).permitir(categoria)  # teto+1, após reinício
    assert not negada.ok and negada.motivo == f"teto_{categoria}"
    outras = {"renovacao", "demanda"} - {categoria}
    dados = json.loads(caminho.read_text(encoding="utf-8"))["contadores"]
    assert all(dados[k] == 0 for k in outras)


def test_carga_nao_incrementa_contadores_de_categoria(tmp_path):
    caminho = tmp_path / "o.json"
    consumir(Orcamento(caminho, relogio=fixo(DIA)), 3, "carga")
    c = json.loads(caminho.read_text(encoding="utf-8"))["contadores"]
    assert (c["renovacao"], c["demanda"], c["periodo_dia"]) == (0, 0, 3)


def _muda(f):
    def aplicar(d):
        f(d)
        return d

    return aplicar


def _del_contador(k):
    return _muda(lambda d: d["contadores"].pop(k))


def _set_contador(k, v):
    return _muda(lambda d: d["contadores"].__setitem__(k, v))


def _set(k, v):
    return _muda(lambda d: d.__setitem__(k, v))


CORROMPIDOS = {
    "sem_pendente": _muda(lambda d: d.pop("pendente")),
    "pendente_bool": _set("pendente", True),
    "pendente_vazia": _set("pendente", ""),
    "sem_disjuntor_ate": _muda(lambda d: d.pop("disjuntor_ate")),
    "disjuntor_ate_sem_fuso": _set("disjuntor_ate", "2026-12-11T10:00:00"),
    "disjuntor_ate_nao_texto": _set("disjuntor_ate", 123),
    "disjuntor_motivo_nao_texto": _set("disjuntor_motivo", 5),
    "sem_janela": _muda(lambda d: d.pop("janela")),
    "janela_nao_lista": _set("janela", "x"),
    "janela_101": _set("janela", [0] * 101),
    "janela_elemento_2": _set("janela", [0, 2]),
    "janela_elemento_texto": _set("janela", ["x"]),
    "janela_elemento_bool": _set("janela", [True]),
    "contadores_nao_dict": _set("contadores", []),
    "sem_periodo_dia": _del_contador("periodo_dia"),
    "sem_periodo_noite": _del_contador("periodo_noite"),
    "sem_dia": _del_contador("dia"),
    "sem_renovacao": _del_contador("renovacao"),
    "sem_demanda": _del_contador("demanda"),
    "periodo_dia_negativo": _set_contador("periodo_dia", -15000),
    "periodo_noite_negativo": _set_contador("periodo_noite", -1),
    "renovacao_negativa": _set_contador("renovacao", -1),
    "demanda_negativa": _set_contador("demanda", -1),
    "periodo_bool": _set_contador("periodo_dia", True),
    "periodo_float": _set_contador("periodo_dia", 1.5),
    "dia_invalido": _set_contador("dia", "ontem"),
    "dia_nao_texto": _set_contador("dia", 20261210),
}


@pytest.mark.parametrize("nome", sorted(CORROMPIDOS))
def test_estado_com_estrutura_invalida_vira_estado_ilegivel(tmp_path, nome):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    caminho.write_text(json.dumps(CORROMPIDOS[nome](dados)), encoding="utf-8")
    negada = Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga")
    assert not negada.ok and negada.motivo == "estado_ilegivel", nome
    with pytest.raises(ValueError):
        Orcamento(caminho, relogio=fixo(NOITE)).registrar(200, False)


def test_estado_valido_com_disjuntor_ate_com_fuso_e_janela_cheia_e_aceito(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    o.registrar(200, False)
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["janela"] = [0] * 95 + [1] * 5
    dados["disjuntor_ate"] = "2026-12-10T10:00:00-03:00"
    dados["disjuntor_motivo"] = "403"
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    assert Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


class Interrupcao(BaseException):
    pass


@pytest.mark.parametrize("status,desafio", [(403, False), (429, False), (200, True), (500, False)])
def test_interrupcao_no_replace_nao_perde_disjuntor(tmp_path, monkeypatch, status, desafio):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    for _ in range(94):
        o.registrar(200, False)
    for _ in range(5):
        o.registrar(500, False)
    assert o.permitir("carga").ok

    def interromper(*a, **k):
        raise Interrupcao()

    with monkeypatch.context() as m:
        m.setattr("freoa_verifica.orcamento_planalto.os.replace", interromper)
        with pytest.raises(Interrupcao):
            o.registrar(status, desafio)
    assert not Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


@pytest.mark.parametrize("status,desafio", [(403, False), (429, False), (200, True), (500, False), (None, False), (400, False)])
def test_indisponibilidade_total_apos_reserva_nega_no_reinicio(tmp_path, monkeypatch, status, desafio):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    with monkeypatch.context() as m:
        m.setattr("freoa_verifica.orcamento_planalto.os.open", _falha)
        with pytest.raises(OSError):
            o.registrar(status, desafio)
    assert not Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


@pytest.mark.parametrize("status", [None, 400, 401, 408, 500, 503, 599])
def test_erro_antes_do_limiar_nao_se_perde_apos_falha(tmp_path, monkeypatch, status):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    for _ in range(95):
        o.registrar(200, False)
    for _ in range(5):
        assert o.permitir("carga").ok
        with monkeypatch.context() as m:
            m.setattr("freoa_verifica.orcamento_planalto.os.replace", _falha)
            with pytest.raises(OSError):
                o.registrar(status, False)
        o = Orcamento(caminho, relogio=fixo(NOITE))
        if not o.permitir("carga").ok:
            # Perda incerta deve bloquear inclusive depois de 24 h e de outra resposta.
            with pytest.raises(ValueError):
                o.registrar(200, False)
            futuro = Orcamento(caminho, relogio=fixo("2026-12-13T23:00-03:00"))
            assert not futuro.permitir("carga").ok
            return
    o.registrar(status, False)
    assert not o.permitir("carga").ok


def test_falha_de_leitura_nao_deixa_substituir_resposta(tmp_path, monkeypatch):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", _falha)
        with pytest.raises(ValueError):
            o.registrar(403, False)
    with pytest.raises(ValueError):
        o.registrar(200, False)
    assert not Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


def test_reserva_sem_resultado_bloqueia_antes_e_depois_do_reinicio(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    antes = caminho.read_bytes()
    for categoria in ("carga", "renovacao", "demanda"):
        assert o.permitir(categoria).motivo == "resposta_pendente"
        novo = Orcamento(caminho, relogio=fixo("2026-12-13T23:00-03:00"))
        assert novo.permitir(categoria).motivo == "resposta_pendente"
    assert caminho.read_bytes() == antes
    o.registrar(200, False)
    assert Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


@pytest.mark.parametrize("status", [None, 400, 500])
def test_falha_de_erro_nao_pode_ser_substituida_no_mesmo_objeto(tmp_path, monkeypatch, status):
    o = Orcamento(tmp_path / "o.json", relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    with monkeypatch.context() as m:
        m.setattr("freoa_verifica.orcamento_planalto.os.replace", _falha)
        with pytest.raises(OSError):
            o.registrar(status, False)
    with pytest.raises(ValueError):
        o.registrar(200, False)
    assert o.permitir("carga").motivo == "resposta_pendente"


def test_marcador_antigo_nao_resolve_reserva_nova(tmp_path, monkeypatch):
    caminho = tmp_path / "o.json"
    relogio = Relogio(NOITE)
    o = Orcamento(caminho, relogio=relogio)
    assert o.permitir("carga").ok
    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", _falha)
        o.registrar(403, False)
        relogio.agora += timedelta(hours=25)
        o = Orcamento(caminho, relogio=relogio)
        assert o.permitir("carga").ok
    assert (tmp_path / "o.json.disjuntor").exists()
    with monkeypatch.context() as m:
        m.setattr("freoa_verifica.orcamento_planalto.os.open", _falha)
        with pytest.raises(OSError):
            o.registrar(500, False)
    novo = Orcamento(caminho, relogio=relogio)
    assert novo.permitir("carga").motivo == "resposta_pendente"


@pytest.mark.parametrize("status", [200, 400, 403, 429, 500, None])
def test_registro_direto_interrompido_nao_autoriza(tmp_path, monkeypatch, status):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))

    def interromper(*a, **k):
        raise Interrupcao()

    with monkeypatch.context() as m:
        m.setattr("freoa_verifica.orcamento_planalto.os.replace", interromper)
        with pytest.raises(Interrupcao):
            o.registrar(status, False)
    assert not Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").ok


def test_estado_v2_nao_presume_ausencia_de_resposta_perdida(tmp_path):
    caminho = tmp_path / "o.json"
    o = Orcamento(caminho, relogio=fixo(NOITE))
    assert o.permitir("carga").ok
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["versao"] = 2
    dados.pop("pendente")
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    assert Orcamento(caminho, relogio=fixo(NOITE)).permitir("carga").motivo == "estado_ilegivel"
