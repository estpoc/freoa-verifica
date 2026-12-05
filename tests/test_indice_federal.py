"""Dados sintéticos gerados aqui para o contrato interno; não simulam JSON do Senado."""

import json
from dataclasses import replace

import pytest

from freoa_verifica import cli, indice_federal as indice
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.senado import SenadoConnector
from freoa_verifica.store.db import _migration_files, apply_migrations, connect, split_sql_statements


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "indice.sqlite3")
    yield c
    c.close()


def item(numero=1, especie="lei", data="2020-01-01", situacao="vigente_segundo_a_fonte"):
    tipo = especie.replace("_", ".")
    return indice.ItemIndice(f"urn:lex:br:federal:{tipo}:{data};{numero}", especie,
                             str(numero), int(data[:4]), data, situacao)


class Fonte:
    def __init__(self, *paginas):
        self.paginas = paginas

    def listar(self):
        yield from self.paginas


def fonte(*itens, total=None):
    return Fonte(indice.PaginaIndice(len(itens) if total is None else total, tuple(itens)))


def test_indexacao_confere_total_anunciado_e_idempotencia(conn):
    f = Fonte(indice.PaginaIndice(2, (item(1),)), indice.PaginaIndice(2, (item(2),)))
    assert indice.indexar(conn, f) == indice.ResumoIndexacao(2, 2, 2)
    assert indice.indexar(conn, f) == indice.ResumoIndexacao(2, 2, 0)
    assert conn.execute("SELECT count(*) FROM work").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 0


@pytest.mark.parametrize("total", [0, 2])
def test_total_divergente_e_parcial_sem_escrita(conn, total):
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, fonte(item(), total=total))
    assert conn.execute("SELECT count(*) FROM indice_federal").fetchone()[0] == 0


def test_repeticao_de_pagina_nao_completa_total(conn):
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, Fonte(indice.PaginaIndice(2, (item(),)),
                                  indice.PaginaIndice(2, (item(),))))
    assert indice.proximos(conn, 10) == []


@pytest.mark.parametrize("paginas", [(), (None,), (-1,), (True,), (1, 2)])
def test_total_ausente_invalido_ou_variavel_recusado(conn, paginas):
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, Fonte(*(indice.PaginaIndice(t, (item(i + 1),))
                                    for i, t in enumerate(paginas))))


def test_zero_explicito(conn):
    assert indice.indexar(conn, fonte()) == indice.ResumoIndexacao(0, 0, 0)


@pytest.mark.parametrize("alteracoes", [
    {"urn": "urn:lex:br:estadual:lei:2020-01-01;1"},
    {"data": "2020-02-30"}, {"ano": 1999}, {"numero": "2"}, {"especie": "inventada"},
])
def test_identidade_incoerente_nao_entra_na_fila(conn, alteracoes):
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, fonte(replace(item(), **alteracoes)))
    assert indice.proximos(conn, 10) == []


def test_pagina_vazia_nao_faz_laco(conn):
    class Vazia:
        def listar(self):
            yield indice.PaginaIndice(1, ())
            pytest.fail("página vazia sem progresso deveria interromper")
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, Vazia())


def test_data_nao_canonica_nao_inverte_ordem_cronologica(conn):
    janeiro = replace(item(1), data="20200101")
    dezembro = item(2, data="2020-12-31")
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, fonte(janeiro, dezembro))
    assert indice.proximos(conn, 10) == []


@pytest.mark.parametrize("numero", ["01", "1.000", "abc", "1-01", "0", "-1"])
def test_numero_nao_canonico_nao_duplica_diploma(conn, numero):
    with pytest.raises(indice.IndexacaoParcial):
        indice.indexar(conn, fonte(item(1), item(numero)))
    assert indice.proximos(conn, 10) == []


def test_numero_de_mp_reeditada(conn):
    indice.indexar(conn, fonte(item("2200-2", "medida_provisoria")))
    assert [i.numero for i in indice.proximos(conn, 10)] == ["2200-2"]


def test_falha_sql_reverte_lote_preserva_transacao(conn):
    conn.execute("INSERT INTO meta VALUES ('antes', 'preservar')")
    conn.execute("CREATE TRIGGER recusa BEFORE INSERT ON indice_federal "
                 "WHEN NEW.numero='2' BEGIN SELECT RAISE(ABORT, 'teste'); END")
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        indice.indexar(conn, fonte(item(1), item(2)))
    assert indice.proximos(conn, 10) == []
    assert conn.execute("SELECT value FROM meta WHERE key='antes'").fetchone()[0] == "preservar"
    assert conn.in_transaction


def test_falha_posterior_preserva_indice_e_transacao_do_chamador(conn):
    indice.indexar(conn, fonte(item()))
    conn.execute("INSERT INTO meta VALUES ('teste_transacao', 'pendente')")

    class Falha:
        def listar(self):
            yield indice.PaginaIndice(2, (item(2),))
            raise Unavailable("http_403")

    with pytest.raises(Unavailable):
        indice.indexar(conn, Falha())
    assert [i.numero for i in indice.proximos(conn, 10)] == ["1"]
    assert conn.in_transaction
    conn.rollback()
    assert conn.execute("SELECT value FROM meta WHERE key='teste_transacao'").fetchone() is None


def test_ordem_d10_com_nucleo_sintetico(conn, monkeypatch, tmp_path):
    nucleo = item(99, "decreto", "1990-01-01", "nao_informada")
    caminho = tmp_path / "nucleo.json"
    caminho.write_text(json.dumps([nucleo.urn]), encoding="utf-8")
    monkeypatch.setattr(indice, "NUCLEO_TITULAR", caminho)
    itens = [item(2, "medida_provisoria"), item(3, "decreto_lei"),
             item(4, "lei", "2025-01-01"), item(5, "lei_complementar"), item(6), nucleo]
    indice.indexar(conn, fonte(*itens))
    assert [i.numero for i in indice.proximos(conn, 1000)] == ["99", "5", "4", "6", "3", "2"]
    assert [i.numero for i in indice.proximos(conn, 2)] == ["99", "5"]
    assert indice.proximos(conn, 0) == []
    with pytest.raises(ValueError):
        indice.proximos(conn, -1)


def test_situacao_ausente_nao_vira_vigente_e_decreto_so_sob_demanda(conn):
    itens = [item(1, situacao="nao_informada"), item(2, situacao="revogada"),
             item(3, situacao="sem_revogacao_registrada"), item(4, "decreto"), item(5)]
    indice.indexar(conn, fonte(*itens))
    assert [i.numero for i in indice.proximos(conn, 20)] == ["5"]
    assert conn.execute("SELECT count(*) FROM indice_federal").fetchone()[0] == 5


def test_nucleo_objetos_da_task_31_prioriza_sem_inventar_identidades(conn, monkeypatch, tmp_path):
    # Registros do contrato real da Task 3.1 (origin/main em 2c66db9).
    registros = [
        {"especie": "constituicao", "numero": None, "ano": 1988,
         "rotulo": "Constituição Federal de 1988", "conferir": True},
        {"especie": "constituicao", "numero": "ADCT", "ano": 1988,
         "rotulo": "ADCT (Ato das Disposições Constitucionais Transitórias)", "conferir": True},
        {"especie": "lei", "numero": 6404, "ano": 1976,
         "rotulo": "Lei das S.A.", "conferir": False},
        {"especie": "lei_complementar", "numero": 105, "ano": 2001,
         "rotulo": "Sigilo das operações de instituições financeiras", "conferir": False},
        {"especie": "decreto_lei", "numero": 5452, "ano": 1943,
         "rotulo": "Consolidação das Leis do Trabalho (CLT)", "conferir": False},
        {"especie": "decreto", "numero": 11129, "ano": 2022,
         "rotulo": "Regulamenta a Lei anticorrupção (Lei 12.846/2013)", "conferir": False},
    ]
    caminho = tmp_path / "nucleo.json"
    caminho.write_text(json.dumps(registros), encoding="utf-8")
    monkeypatch.setattr(indice, "NUCLEO_TITULAR", caminho)
    itens = [item(6404, data="1976-12-15", situacao="nao_informada"),
             item(105, "lei_complementar", "2001-01-10"),
             item(5452, "decreto_lei", "1943-05-01"),
             item(11129, "decreto", "2022-07-11", "nao_informada"),
             item(6404, data="2020-01-01"),  # Mesmo número, outro ano.
             item(105, "lei", "2001-01-10"),  # Mesmo número/ano, outra espécie.
             item(9, "lei_complementar"), item(8, "decreto_lei"),
             item(7, "medida_provisoria")]
    assert indice.indexar(conn, fonte(*itens)) == indice.ResumoIndexacao(9, 9, 9)
    fila = indice.proximos(conn, 100)
    assert [i.numero for i in fila] == ["11129", "105", "6404", "5452", "9", "6404", "105", "8", "7"]
    assert [i.prioridade for i in fila] == [0, 0, 0, 0, 1, 2, 2, 3, 4]
    assert conn.execute("SELECT count(*) FROM indice_federal").fetchone()[0] == 9
    assert conn.execute("SELECT count(*) FROM work").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 0


def test_nucleo_identidade_pendente_nao_promove_prioridade(conn, monkeypatch, tmp_path):
    caminho = tmp_path / "nucleo.json"
    caminho.write_text(json.dumps([
        {"especie": "decreto", "numero": 99, "ano": 2020,
         "rotulo": "Identidade ainda pendente", "conferir": True},
    ]), encoding="utf-8")
    monkeypatch.setattr(indice, "NUCLEO_TITULAR", caminho)
    indice.indexar(conn, fonte(item(99, "decreto")))
    assert indice.proximos(conn, 10) == []
    assert conn.execute("SELECT prioridade FROM indice_federal").fetchone()[0] == 5


@pytest.mark.parametrize("alteracao", [
    {"especie": []}, {"especie": "desconhecida"}, {"numero": True},
    {"numero": "6404"}, {"numero": None}, {"numero": 0},
    {"ano": True}, {"ano": "1976"}, {"ano": 0},
    {"conferir": "false"}, {"conferir": None}, {"rotulo": ""},
])
def test_nucleo_objeto_invalido_preserva_indice(conn, monkeypatch, tmp_path, alteracao):
    indice.indexar(conn, fonte(item()))
    entrada = {"especie": "lei", "numero": 6404, "ano": 1976,
               "rotulo": "Lei das S.A.", "conferir": False} | alteracao
    caminho = tmp_path / "nucleo.json"
    caminho.write_text(json.dumps([entrada]), encoding="utf-8")
    monkeypatch.setattr(indice, "NUCLEO_TITULAR", caminho)
    with pytest.raises(ValueError):
        indice.indexar(conn, fonte(item(6404, data="1976-12-15")))
    assert [i.numero for i in indice.proximos(conn, 10)] == ["1"]
    assert conn.execute("SELECT count(*) FROM indice_federal").fetchone()[0] == 1


def test_reindexacao_preserva_captura_e_atualiza_sinal(conn):
    indice.indexar(conn, fonte(item()))
    conn.execute("UPDATE indice_federal SET capturado_em='2026-01-01', capture_id='captura-teste'")
    conn.commit()
    indice.indexar(conn, fonte(replace(item(), situacao_fonte="revogada")))
    row = conn.execute("SELECT * FROM indice_federal").fetchone()
    assert row["capturado_em"] == "2026-01-01"
    assert row["capture_id"] == "captura-teste"
    assert row["situacao_fonte"] == "revogada"
    assert indice.proximos(conn, 10) == []


@pytest.mark.parametrize("desde", [10, 19])
@pytest.mark.parametrize("indice_presente", [False, True])
def test_reaplicar_migracao_preserva_fila_e_captura(tmp_path, desde, indice_presente):
    caminho = tmp_path / "reaplicacao.sqlite3"
    with connect(caminho) as c:
        indice.indexar(c, fonte(item(1), item(2)))
        c.execute("UPDATE indice_federal SET capturado_em='2026-01-01', "
                  "capture_id='captura-teste' WHERE numero='1'")
        antes = [tuple(r) for r in c.execute("SELECT * FROM indice_federal ORDER BY urn")]
        versoes = list(c.execute("SELECT version FROM schema_version ORDER BY version"))
        if desde == 10:
            c.execute("ALTER TABLE parsed_document DROP COLUMN candidato_ao_vivo")
        if not indice_presente:
            c.execute("DROP INDEX indice_federal_fila")
        c.execute("DELETE FROM schema_version WHERE version>=?", (desde,))
    c.close()
    with connect(caminho) as c:
        assert [tuple(r) for r in c.execute("SELECT * FROM indice_federal ORDER BY urn")] == antes
        assert list(c.execute("SELECT version FROM schema_version ORDER BY version")) == versoes
        assert [i.numero for i in indice.proximos(c, 10)] == ["2"]
        assert c.execute("SELECT sql FROM sqlite_master WHERE name='indice_federal_fila'").fetchone()
        apply_migrations(c)
        assert [tuple(r) for r in c.execute("SELECT * FROM indice_federal ORDER BY urn")] == antes
    c.close()


@pytest.mark.parametrize("objeto", ["TABLE", "INDEX"])
def test_objetos_da_migracao_019_toleram_reaplicacao(conn, objeto):
    sql = dict(_migration_files())[19]
    statements = split_sql_statements(sql)
    statement = next(s for s in statements if s.startswith(f"CREATE {objeto}"))
    conn.execute(statement)


def test_senado_listagem_recusa_sem_rede(monkeypatch):
    def proibido(*args, **kwargs):
        pytest.fail("listagem barrada não pode emitir requisição")
    monkeypatch.setattr("freoa_verifica.connectors.senado.connector_fetch", proibido)
    with pytest.raises(Unavailable, match="senado"):
        SenadoConnector().listar()


def test_senado_sem_barreira_ainda_exige_contrato_real(monkeypatch):
    # Caracteriza o bloqueador aberto; retirar a barreira não entrega enumeração.
    monkeypatch.setattr("freoa_verifica.fontes_barradas.FONTES_BARRADAS", {})
    with pytest.raises(Unavailable, match="senado_listagem_sem_contrato"):
        SenadoConnector().listar()


def test_cli_barrada_nao_retorna_sucesso(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(tmp_path), "acervo", "indexar-federal", "--json"])
    assert exc.value.code == 2
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "unavailable"
    assert "total_lido" not in data


def test_cli_indexacao_injetada(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(SenadoConnector, "listar", lambda self: fonte(item()).listar())
    cli.main(["--home", str(tmp_path), "acervo", "indexar-federal", "--json"])
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok", "total_anunciado": 1, "total_lido": 1, "novos": 1}


def test_cli_parcial(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(SenadoConnector, "listar", lambda self: fonte(item(), total=2).listar())
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(tmp_path), "acervo", "indexar-federal", "--json"])
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "parcial"
