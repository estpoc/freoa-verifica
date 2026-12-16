"""Núcleos e respostas sintéticos; nenhum acesso à rede ou fixture capturada."""

import json
import sqlite3
from dataclasses import replace

import pytest

from freoa_verifica import cli, indice_federal as indice
from freoa_verifica.connectors.base import Candidate, Unavailable
from freoa_verifica.store.db import connect


def entrada(numero=1, especie="lei", ano=2020, **kwargs):
    return dict(especie=especie, numero=numero, ano=ano,
                rotulo=f"ato {numero}", conferir=False) | kwargs


def candidato(urn):
    return Candidate("normas_leg", "ignorado", "Título não é identidade",
                     metadata={"urn": urn, "datePublished": "1999-01-01"})


class Resolvedor:
    def __init__(self, respostas=None):
        self.respostas = iter(respostas) if respostas is not None else None
        self.chamadas = []

    def resolve(self, key):
        self.chamadas.append(key)
        if self.respostas is None:
            tipo = key["tipo"].replace("_", ".")
            return candidato(f"urn:lex:br:federal:{tipo}:{key['ano']}-03-17;{key['numero']}")
        resposta = next(self.respostas)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "indice.sqlite3")
    yield c
    c.close()


@pytest.fixture
def nucleo(tmp_path, monkeypatch):
    def gravar(entradas):
        p = tmp_path / "nucleo.json"
        p.write_text(json.dumps(entradas), encoding="utf-8")
        monkeypatch.setattr(indice, "NUCLEO_TITULAR", p)
    return gravar


def test_semeia_so_candidatos_com_data_literal_e_prioridade_zero(conn, nucleo):
    nucleo([entrada(), entrada(2, "lei_complementar"), entrada(3, "decreto_lei")])
    r = Resolvedor()
    resumo = indice.semear_nucleo(conn, r)
    assert (resumo.total_nucleo, resumo.presentes, resumo.semeados, resumo.completo) == (3, 0, 3, True)
    assert r.chamadas == [{"tipo": "lei", "numero": 1, "ano": 2020},
                          {"tipo": "lei_complementar", "numero": 2, "ano": 2020},
                          {"tipo": "decreto_lei", "numero": 3, "ano": 2020}]
    fila = indice.proximos(conn, 10)
    assert len(fila) == 3
    assert {i.urn for i in fila} == {"urn:lex:br:federal:lei:2020-03-17;1",
                                    "urn:lex:br:federal:lei.complementar:2020-03-17;2",
                                    "urn:lex:br:federal:decreto.lei:2020-03-17;3"}
    assert all(i.prioridade == 0 and i.data == "2020-03-17"
               and i.situacao_fonte == "nao_informada" and i.url_planalto is None
               and i.capturado_em is None and i.capture_id is None for i in fila)
    for tabela in ("work", "capture"):
        assert conn.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0


def test_conferir_nunca_resolve_nem_completa(conn, nucleo):
    nucleo([entrada(None, "constituicao", 1988, conferir=True, rotulo="CF"),
            entrada("ADCT", "constituicao", 1988, conferir=True, rotulo="ADCT")])
    r = Resolvedor()
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.pendentes_conferir == ("CF", "ADCT")
    assert not resumo.completo
    assert resumo.semeados == resumo.presentes == 0
    assert not r.chamadas
    assert indice.proximos(conn, 10) == []


def test_entrada_duplicada_nao_completa_com_menos_linhas_que_arquivo(conn, nucleo):
    nucleo([entrada(), entrada(rotulo="duplicata")])
    r = Resolvedor()
    resumo = indice.semear_nucleo(conn, r)
    assert not resumo.completo
    assert (resumo.total_nucleo, resumo.semeados, resumo.presentes) == (2, 1, 0)
    assert resumo.falhas == (("duplicata", "resposta_inesperada"),)
    assert len(r.chamadas) == 1


@pytest.mark.parametrize("resposta,motivo", [
    (None, "ausente_na_fonte"),
    (candidato("urn:lex:br:federal:lei:2020;1"), "urn_sem_data"),
    (candidato("urn:lex:br:federal:lei:2020-01-01;2"), "identidade_divergente"),
    (candidato("urn:lex:br:federal:decreto:2020-01-01;1"), "identidade_divergente"),
    (candidato("urn:lex:br:federal:lei:2019-01-01;1"), "identidade_divergente"),
    (candidato("qualquer coisa"), "resposta_inesperada"),
    (Candidate("normas_leg", "x", "x"), "resposta_inesperada"),
    (candidato("urn:lex:br:federal:lei:2020-02-30;1"), "resposta_inesperada"),
    (candidato("urn:lex:br:federal:lei:20200317;1"), "resposta_inesperada"),
    (candidato("urn:lex:br:federal:lei:2020-03-17;01"), "identidade_divergente"),
    (candidato(123), "resposta_inesperada"),
    (replace(candidato("x"), metadata=None), "resposta_inesperada"),
    ({"metadata": {"urn": "urn:lex:br:federal:lei:2020-01-01;1"}}, "resposta_inesperada"),
])
def test_recusa_sem_gravar_e_continua(conn, nucleo, resposta, motivo):
    nucleo([entrada(), entrada(2)])
    r = Resolvedor([resposta, candidato("urn:lex:br:federal:lei:2020-04-02;2")])
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.falhas == (("ato 1", motivo),)
    assert not resumo.completo
    assert len(r.chamadas) == 2
    assert [i.numero for i in indice.proximos(conn, 10)] == ["2"]


def test_unavailable_para_e_preserva_primeiro(conn, nucleo):
    nucleo([entrada(i) for i in (1, 2, 3)])
    r = Resolvedor([candidato("urn:lex:br:federal:lei:2020-01-01;1"), Unavailable("http_403")])
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.falhas == (("ato 2", "unavailable:http_403"), ("ato 3", "nao_tentado"))
    assert resumo.semeados == 1 and not resumo.completo
    assert len(r.chamadas) == 2
    assert [i.numero for i in indice.proximos(conn, 10)] == ["1"]


def test_guarda_cobre_lote_reutiliza_externa_e_encerra(conn, nucleo):
    from freoa_verifica.connectors.guarda import ativa, da_chamada

    nucleo([entrada(), entrada(2)])
    guardas = []

    class Observador:
        def resolve(self, key):
            guardas.append(ativa())
            return None

    assert ativa() is None
    indice.semear_nucleo(conn, Observador())
    assert guardas[0] is not None
    assert guardas[0] is guardas[1]
    assert ativa() is None
    with da_chamada() as externa:
        indice.semear_nucleo(conn, Observador())
        assert guardas[2] is guardas[3] is externa
        assert ativa() is externa
    assert ativa() is None


@pytest.mark.parametrize("categoria", [None, "ambiental_desafio", "recusa_identificado", "fonte_fora"])
def test_indisponibilidade_preserva_classificacao(conn, nucleo, categoria):
    from freoa_verifica.connectors.guarda import ativa

    nucleo([entrada(), entrada(2)])
    exc = Unavailable("http_403", categoria, {"status": 403})
    r = Resolvedor([exc])
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.indisponibilidade == {"rotulo": "ato 1", "motivo": "http_403", **exc.classificacao()}
    assert resumo.falhas == (("ato 1", "unavailable:http_403"), ("ato 2", "nao_tentado"))
    assert len(r.chamadas) == 1
    assert not resumo.completo
    assert ativa() is None


@pytest.mark.parametrize("marcador", ["capturado_em", "capture_id"])
def test_retomada_preserva_linha_inteira_e_so_resolve_faltantes(conn, nucleo, marcador):
    nucleo([entrada(), entrada(2)])
    indice.semear_nucleo(conn, Resolvedor([candidato("urn:lex:br:federal:lei:2020-03-17;1"), None]))
    conn.execute(f"UPDATE indice_federal SET {marcador}='marca', prioridade=4")
    antes = tuple(conn.execute("SELECT * FROM indice_federal").fetchone())
    r = Resolvedor()
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.presentes == resumo.semeados == 1 and resumo.completo
    assert r.chamadas == [{"tipo": "lei", "numero": 2, "ano": 2020}]
    assert tuple(conn.execute("SELECT * FROM indice_federal WHERE numero='1'").fetchone()) == antes


def test_indexacao_posterior_atualiza_sinal_sem_apagar_ausente(conn, nucleo):
    nucleo([entrada(), entrada(2)])
    indice.semear_nucleo(conn, Resolvedor())
    item = next(i for i in indice.proximos(conn, 10) if i.numero == "1")

    class Fonte:
        def listar(self):
            yield indice.PaginaIndice(1, (replace(item, situacao_fonte="revogada"),))

    indice.indexar(conn, Fonte())
    assert [(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT numero, prioridade, situacao_fonte FROM indice_federal ORDER BY numero"
    )] == [("1", 0, "revogada"), ("2", 0, "nao_informada")]


def test_arquivo_real_50_semeados_com_48_resolucoes_e_sem_pendentes(conn):
    r = Resolvedor()
    resumo = indice.semear_nucleo(conn, r)
    assert resumo.total_nucleo == 50
    assert resumo.semeados == 50
    assert len(r.chamadas) == 48
    assert all(c["tipo"] != "constituicao" for c in r.chamadas)
    assert resumo.pendentes_conferir == ()
    assert resumo.falhas == () and resumo.completo
    fila = indice.proximos(conn, 100)
    assert len(fila) == 50
    constitucionais = [i for i in fila if i.especie == "constituicao"]
    assert {i.numero for i in constitucionais} == {"None", "ADCT"}
    assert all(not i.urn.startswith("urn:") and not i.data for i in constitucionais)
    assert all(i.capture_id is None and i.capturado_em is None for i in fila)


@pytest.mark.parametrize("invalido", [{}, [entrada(), entrada(2, ano=True)], [entrada(), None]])
def test_malformado_valida_tudo_antes_de_efeitos(conn, nucleo, invalido):
    nucleo(invalido)
    r = Resolvedor()
    with pytest.raises(ValueError):
        indice.semear_nucleo(conn, r)
    assert not r.chamadas
    assert indice.proximos(conn, 10) == []


def test_sql_reverte_so_item_e_preserva_transacao(conn, nucleo):
    nucleo([entrada(i) for i in (1, 2, 3)])
    conn.execute("INSERT INTO meta VALUES ('antes', 'preservar')")
    conn.execute("CREATE TRIGGER recusa AFTER INSERT ON indice_federal "
                 "WHEN NEW.numero='2' BEGIN SELECT RAISE(FAIL, 'teste'); END")
    with pytest.raises(sqlite3.IntegrityError):
        indice.semear_nucleo(conn, Resolvedor())
    assert [i.numero for i in indice.proximos(conn, 10)] == ["1"]
    assert conn.in_transaction
    assert conn.execute("SELECT value FROM meta WHERE key='antes'").fetchone()[0] == "preservar"
    conn.rollback()
    assert indice.proximos(conn, 10) == []
    assert conn.execute("SELECT value FROM meta WHERE key='antes'").fetchone() is None


@pytest.mark.parametrize("modo", ["completo", "pendente", "unavailable"])
def test_cli_nucleo_json_exit_e_home_sem_senado(tmp_path, monkeypatch, capsys, nucleo, modo):
    from freoa_verifica.connectors import normas_leg, senado

    nucleo([entrada(i) for i in (1, 2, 3)] if modo == "unavailable"
           else [entrada(conferir=modo == "pendente")])
    r = Resolvedor([candidato("urn:lex:br:federal:lei:2020-01-01;1"),
                   Unavailable("http_403", "recusa_identificado", {"status": 403})]
                   if modo == "unavailable" else None)

    def criar(*, home):
        assert home == tmp_path
        return r

    monkeypatch.setattr(normas_leg, "NormasLegConnector", criar)
    monkeypatch.setattr(senado, "SenadoConnector", lambda: pytest.fail("Senado não permitido"))
    args = ["--home", str(tmp_path), "acervo", "indexar-federal", "--nucleo", "--json"]
    if modo == "completo":
        assert cli.main(args) is None
    else:
        with pytest.raises(SystemExit) as exc:
            cli.main(args)
        assert exc.value.code == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == ("ok" if modo == "completo" else "parcial")
    assert out["completo"] == (modo == "completo")
    if modo == "pendente":
        assert out["pendentes_conferir"] == ["ato 1"] and not r.chamadas
    if modo == "unavailable":
        assert out["indisponibilidade"] == {
            "rotulo": "ato 2", "motivo": "http_403", "categoria": "recusa_identificado",
            "evidencia_indisponibilidade": {"status": 403},
        }
        assert out["falhas"] == [["ato 2", "unavailable:http_403"], ["ato 3", "nao_tentado"]]
        assert len(r.chamadas) == 2
        with connect(tmp_path / "verifica.sqlite3") as c:
            assert [i.numero for i in indice.proximos(c, 10)] == ["1"]
