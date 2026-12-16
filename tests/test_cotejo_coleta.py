"""Coleta offline: capturas reais e derivações sintéticas somente em memória."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, replace

import pytest

from freoa_verifica import cli, indice_federal
from freoa_verifica.connectors import normas_leg as nl
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.store import blobs, db
from tests._camara_util import RelogioFalso, Transporte, resposta
from tests.fixture_util import load_fixture

KEY = {"tipo": "lei", "numero": "14195", "ano": 2021}
ROBOTS = nl.BASE + "/robots.txt"
STATUS = {"ok", "sem_haspart", "ausente_na_fonte", "identidade_divergente", "resposta_inesperada"}


def api(key=KEY):
    return nl.url_metadados(nl.urn_da_chave(nl.identidade(key)))


def payload():
    return json.loads(load_fixture("normas_leg_meta_lei14195"))


def entrada(numero=14195, ano=2021, **extra):
    return {"especie": "lei", "numero": numero, "ano": ano,
            "conferir": False, "rotulo": str(numero), **extra}


def ambiente(tmp_path, rotas=None):
    clock = RelogioFalso()
    tr = Transporte(clock, {
        ROBOTS: resposta(ROBOTS, load_fixture("normas_leg_robots"), mime="text/plain"),
        api(): resposta(api(), load_fixture("normas_leg_meta_lei14195"), mime="application/json"),
        **(rotas or {}),
    })
    gate = nl.NormasPortao(tr, home=tmp_path, relogio=clock)
    return nl.NormasLegConnector(home=tmp_path, portao=gate), tr


def corpo(data, key=KEY):
    return resposta(api(key), json.dumps(data).encode(), mime="application/json")


def foto(conn):
    return {r[0]: [tuple(row) for row in conn.execute(f'SELECT * FROM "{r[0]}"')]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if r[0] not in {"cotejo_normas", "schema_version"}}


def executar(tmp_path, con, entradas=None, renovar=False):
    from freoa_verifica import cotejo

    conn = db.connect(tmp_path / "verifica.sqlite3")
    try:
        antes = foto(conn)
        resumo = cotejo.coletar(conn, con, entradas or [entrada()], home=tmp_path, renovar=renovar)
        assert foto(conn) == antes
        rows = [dict(r) for r in conn.execute("SELECT * FROM cotejo_normas ORDER BY id")]
        ultimo = cotejo.ultimo_ok(conn, "lei", "14195", 2021, home=tmp_path)
        return resumo, rows, ultimo
    finally:
        conn.close()


def test_coleta_real_recibo_blob_e_sem_efeito(tmp_path):
    con, tr = ambiente(tmp_path)
    resumo, rows, ultimo = executar(tmp_path, con)
    assert resumo["status"] == "ok" and resumo["contagens"]["ok"] == 1
    assert set(resumo["contagens"]) == STATUS
    assert len(rows) == 1 and rows[0]["status"] == "ok"
    assert ultimo["body"] == load_fixture("normas_leg_meta_lei14195")
    assert ultimo["sha256"] == rows[0]["sha256"]
    recibo = asdict(tr.rotas[api()])
    recibo.pop("body")
    assert json.loads(rows[0]["recibo_json"]) == recibo
    assert tr.urls == [ROBOTS, api()]
    assert con._candidatos == con._textos == con.paginas == {}
    assert con.portao().teto_chamada == 12 and con.portao().teto_sessao is None


@pytest.mark.parametrize("caso,esperado", [
    ("outro_ato", "identidade_divergente"), ("especie", "identidade_divergente"),
    ("ano", "identidade_divergente"), ("numero", "identidade_divergente"),
    ("data", "identidade_divergente"), ("identificador_nao_texto", "identidade_divergente"),
    ("ausente", "ausente_na_fonte"), ("outra_urn", "identidade_divergente"),
    ("sem_haspart", "sem_haspart"), ("vazio", "sem_haspart"),
    ("no_outra_urn", "resposta_inesperada"), ("tipo", "resposta_inesperada"),
])
def test_classificacao_fechada(tmp_path, caso, esperado):
    data = payload()
    if caso == "outro_ato":
        data = json.loads(load_fixture("normas_leg_meta_lei14430"))
    elif caso in {"especie", "ano", "numero", "data"}:
        data["legislationIdentifier"] = {
            "especie": "urn:lex:br:federal:decreto:2021;14195",
            "ano": "urn:lex:br:federal:lei:2020;14195",
            "numero": "urn:lex:br:federal:lei:2021;14196",
            "data": "urn:lex:br:federal:lei:2021-99-99;14195",
        }[caso]
    elif caso == "identificador_nao_texto":
        data["legislationIdentifier"] = []
    elif caso in {"ausente", "outra_urn"}:
        data = {"urn": nl.urn_da_chave(nl.identidade(KEY)) if caso == "ausente" else "outra"}
    elif caso == "sem_haspart":
        data.pop("hasPart")
    elif caso == "vazio":
        data["hasPart"] = []
    elif caso == "no_outra_urn":
        data["hasPart"] = [{"legislationIdentifier": "urn:lex:br:federal:lei:2021;1!art1"}]
    else:
        data["hasPart"] = "inesperado"
    con, tr = ambiente(tmp_path, {api(): corpo(data)})
    resumo, rows, ultimo = executar(tmp_path, con)
    assert resumo["contagens"][esperado] == 1
    assert rows[0]["status"] == esperado and ultimo is None
    assert blobs.get_blob(rows[0]["sha256"], tmp_path) == tr.rotas[api()].body
    assert tr.urls.count(api()) == 1
    resumo, rows, _ = executar(tmp_path, con)
    assert resumo["pulado"] == 1 and len(rows) == 1
    assert tr.urls.count(api()) == 1


@pytest.mark.parametrize("falha", [403, 429, "desafio", "nao_json", "lista", "mime", "transporte"])
def test_indisponivel_uma_chamada_nada_guardado(tmp_path, falha):
    from freoa_verifica import cotejo

    resp = {
        "desafio": resposta(api(), b"<html>captcha challenge</html>"),
        "nao_json": resposta(api(), b"nao e json", mime="application/json"),
        "lista": corpo([]), "mime": resposta(api(), b"{}", mime="text/plain"),
        "transporte": Unavailable("timeout", "fonte_fora"),
    }.get(falha, resposta(api(), b"recusa", status=falha if isinstance(falha, int) else 200))
    con, tr = ambiente(tmp_path, {api(): resp})
    with pytest.raises(Unavailable):
        con.cotejo(KEY)
    assert tr.urls.count(api()) == 1
    con, tr = ambiente(tmp_path / "nova", {api(): resp})
    conn = db.connect(tmp_path / "nova" / "verifica.sqlite3")
    try:
        resumo = cotejo.coletar(conn, con, [entrada(), entrada(14430, 2022)], home=tmp_path / "nova")
        assert resumo["status"] == "unavailable" and resumo["nao_tentado"] == 1
        assert resumo["indisponibilidade"]["rotulo"] == "14195"
        if falha != 429:
            assert resumo["indisponibilidade"]["categoria"]
        assert not conn.execute("SELECT * FROM cotejo_normas").fetchall()
        assert tr.urls.count(api()) == 1
    finally:
        conn.close()


def cli_run(monkeypatch, capsys, tmp_path, con, args):
    monkeypatch.setattr(nl, "NormasLegConnector", lambda **kw: con)
    try:
        cli.main(["--home", str(tmp_path), "acervo", "cotejar", *args, "--json"])
        code = 0
    except SystemExit as exc:
        code = exc.code
    out = capsys.readouterr()
    return code, json.loads(out.out) if out.out else None


def nucleo(monkeypatch, tmp_path, entradas):
    path = tmp_path / "nucleo.json"
    path.write_text(json.dumps(entradas), encoding="utf-8")
    monkeypatch.setattr(indice_federal, "NUCLEO_TITULAR", path)


@pytest.mark.parametrize("falha", [403, "transporte"])
def test_interrupcao_cli_e_retomada(tmp_path, monkeypatch, capsys, falha):
    keys = [KEY, {"tipo": "lei", "numero": 14430, "ano": 2022},
            {"tipo": "lei", "numero": 3, "ano": 2021}, {"tipo": "lei", "numero": 4, "ano": 2021}]
    entradas = [entrada(int(k["numero"]), k["ano"]) for k in keys]
    nucleo(monkeypatch, tmp_path, entradas)
    rotas = {api(keys[1]): resposta(api(keys[1]), load_fixture("normas_leg_meta_lei14430"), mime="application/json"),
             api(keys[2]): resposta(api(keys[2]), b"recusa", status=403) if falha == 403
             else Unavailable("timeout", "fonte_fora")}
    con, tr = ambiente(tmp_path, rotas)
    code, resumo = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo"])
    assert code == 2 and resumo["status"] == "unavailable"
    assert resumo["contagens"]["ok"] == 2 and resumo["nao_tentado"] == 1
    assert resumo["indisponibilidade"]["rotulo"] == "3"
    assert resumo["indisponibilidade"]["categoria"]
    conn = db.connect(tmp_path / "verifica.sqlite3")
    assert conn.execute("SELECT COUNT(*) FROM cotejo_normas").fetchone()[0] == 2
    conn.close()
    # Reabertura humana não é feita pela coleta; simula outra sessão já autorizada.
    con.portao().reabrir("teste offline de retomada autorizado")
    con.portao().relogio.avancar(86401)
    for k in keys[2:]:
        tr.rotas[api(k)] = corpo({"urn": nl.urn_da_chave(nl.identidade(k))}, k)
    code, resumo = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo"])
    assert code == 2 and resumo["status"] == "parcial"
    assert resumo["pulado"] == 2 and resumo["contagens"]["ausente_na_fonte"] == 2
    assert resumo["nao_tentado"] == 0 and resumo["indisponibilidade"] is None
    assert tr.urls.count(api(keys[0])) == tr.urls.count(api(keys[1])) == 1
    conn = db.connect(tmp_path / "verifica.sqlite3")
    assert conn.execute("SELECT COUNT(*) FROM cotejo_normas").fetchone()[0] == 4
    conn.close()


def test_teto_real_e_retomada(tmp_path, monkeypatch, capsys):
    entradas = [entrada(n, 2021) for n in range(1, 26)]
    nucleo(monkeypatch, tmp_path, entradas)
    rotas = {}
    for item in entradas:
        key = {"tipo": "lei", "numero": item["numero"], "ano": 2021}
        rotas[api(key)] = corpo({"urn": nl.urn_da_chave(nl.identidade(key))}, key)
    con, tr = ambiente(tmp_path, rotas)
    contagens = []
    for _ in range(3):
        code, resumo = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo"])
        contagens.append(resumo["contagens"]["ausente_na_fonte"])
        assert code == 2
        if len(contagens) < 3:
            assert resumo["indisponibilidade"]["motivo"] == "teto_de_chamada"
    assert contagens == [11, 12, 2]  # robots consome uma vaga na primeira chamada.
    assert resumo["pulado"] == 23 and resumo["nao_tentado"] == 0
    assert all(tr.urls.count(url) == 1 for url in rotas)


@pytest.mark.parametrize("novo_ok", [True, False])
def test_renovar_preserva_anteriores(tmp_path, monkeypatch, capsys, novo_ok):
    con, tr = ambiente(tmp_path)
    args = ["--obra", "lei", "14195", "2021"]
    code, _ = cli_run(monkeypatch, capsys, tmp_path, con, args)
    assert code == 0
    first = tr.rotas[api()]
    data = payload()
    if not novo_ok:
        data.pop("hasPart")
    tr.rotas[api()] = replace(corpo(data), fetched_at="2026-12-13T00:00:00+00:00")
    code, _ = cli_run(monkeypatch, capsys, tmp_path, con, args + ["--renovar"])
    assert code == (0 if novo_ok else 2)
    from freoa_verifica import cotejo
    conn = db.connect(tmp_path / "verifica.sqlite3")
    try:
        rows = conn.execute("SELECT * FROM cotejo_normas ORDER BY id").fetchall()
        assert len(rows) == 2
        ultimo = cotejo.ultimo_ok(conn, "lei", "14195", 2021, home=tmp_path)
        assert ultimo["id"] == rows[1 if novo_ok else 0]["id"]
        assert ultimo["body"] == (tr.rotas[api()].body if novo_ok else first.body)
    finally:
        conn.close()


def test_renovar_nucleo_erro_uso_sem_rede(tmp_path, monkeypatch, capsys):
    con, tr = ambiente(tmp_path)
    code, _ = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo", "--renovar"])
    assert code == 2 and tr.urls == []
    assert not (tmp_path / "verifica.sqlite3").exists()


@pytest.mark.parametrize("alvo", ["nucleo", "obra", "renovar"])
def test_constituicao_sem_conferir_fora_do_cotejo(tmp_path, monkeypatch, capsys, alvo):
    key = {"tipo": "constituicao", "numero": 1988, "ano": 1988}
    assert nl.identidade(key).kind == "constituicao"
    # Resposta válida disponível: a exclusão não pode depender de falha da fonte.
    url = api(key)
    con, tr = ambiente(tmp_path, {url: corpo({"urn": nl.urn_da_chave(nl.identidade(key))}, key)})
    if alvo == "nucleo":
        nucleo(monkeypatch, tmp_path, [entrada(especie="constituicao", numero=1988, ano=1988,
                                              conferir=False)])
        args = ["--nucleo"]
    else:
        args = ["--obra", "constituicao", "1988", "1988"]
        if alvo == "renovar":
            args.append("--renovar")
    conn = db.connect(tmp_path / "verifica.sqlite3")
    try:
        antes = foto(conn)
        code, resumo = cli_run(monkeypatch, capsys, tmp_path, con, args)
        assert tr.urls == []
        assert not conn.execute("SELECT * FROM cotejo_normas").fetchall()
        assert foto(conn) == antes
        assert code == 2
        assert resumo == {"status": "parcial", "contagens": dict.fromkeys(STATUS, 0),
                          "pulado": 0, "fora_do_cotejo": 1, "nao_tentado": 0,
                          "indisponibilidade": None}
    finally:
        conn.close()


def test_fora_do_cotejo_e_arquivo_inteiro_validado(tmp_path, monkeypatch, capsys):
    con, tr = ambiente(tmp_path)
    entradas = [entrada(conferir=True), entrada(especie="constituicao", numero=None, ano=1988, conferir=True),
                entrada(especie="constituicao", numero="ADCT", ano=1988, conferir=True),
                "urn:lex:br:federal:lei:2021;14195", entrada(), entrada()]
    nucleo(monkeypatch, tmp_path, entradas)
    _, resumo = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo"])
    assert resumo["fora_do_cotejo"] == 5 and tr.urls.count(api()) == 1
    entradas.append({"invalido": True})
    nucleo(monkeypatch, tmp_path, entradas)
    antes = list(tr.urls)
    code, _ = cli_run(monkeypatch, capsys, tmp_path, con, ["--nucleo"])
    assert code == 2 and tr.urls == antes


@pytest.mark.parametrize("corrupcao", ["ausente", "adulterado"])
def test_blob_integro_obrigatorio_sem_fallback(tmp_path, corrupcao):
    from freoa_verifica import cotejo
    con, tr = ambiente(tmp_path)
    executar(tmp_path, con)
    tr.rotas[api()] = replace(corpo(payload()), fetched_at="2026-12-13T00:00:00+00:00")
    _, _, ultimo = executar(tmp_path, con, renovar=True)
    path = blobs.blob_path(ultimo["sha256"], tmp_path)
    if corrupcao == "ausente":
        path.unlink()
    else:
        path.write_bytes(b"adulterado")
    conn = db.connect(tmp_path / "verifica.sqlite3")
    try:
        with pytest.raises((FileNotFoundError, blobs.BlobCorruption)):
            cotejo.ultimo_ok(conn, "lei", "14195", 2021, home=tmp_path)
    finally:
        conn.close()


def test_migracao_preserva_dados_check_e_idempotencia(tmp_path, monkeypatch):
    original = db._migration_files
    monkeypatch.setattr(db, "_migration_files", lambda: [(n, s) for n, s in original() if n <= 20])
    conn = db.connect(tmp_path / "verifica.sqlite3")
    conn.execute("INSERT INTO source(id,authority,profile,hosts_json) VALUES ('prova','x','p','[]')")
    conn.commit()
    antes = foto(conn)
    # só até a 021: migrações posteriores (022 do 0106) criam tabelas próprias e não são objeto deste teste
    monkeypatch.setattr(db, "_migration_files", lambda: [(n, s) for n, s in original() if n <= 21])
    db.apply_migrations(conn)
    db.apply_migrations(conn)
    assert foto(conn) == antes
    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 21
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("INSERT INTO cotejo_normas(especie,numero,ano,urn_pedida,status,sha256,url,final_url,"
                     "obtido_em,recibo_json) VALUES ('lei','1',2021,'urn','verified','hash','url','url','agora','{}')")
    conn.close()


def test_busca_resolucao_fetch_inalterados_mesma_instancia(tmp_path):
    key = {"tipo": "lei_complementar", "numero": 118, "ano": 2005}
    binary = nl.BASE + "/api/public/binario/2d8f8857-d7d2-4f31-b1ad-6e64cc27e7fe/texto"
    con, tr = ambiente(tmp_path, {
        api(key): resposta(api(key), load_fixture("normas_leg_meta_lc118"), mime="application/json"),
        binary: resposta(binary, load_fixture("normas_leg_bin_lc118_original")),
    })
    antes = con.search("", **key)
    resolvido = con.resolve(key)
    texto = con.fetch(resolvido)
    caches = (dict(con._candidatos), dict(con._textos), dict(con.paginas))
    con.cotejo(KEY)
    assert caches == (con._candidatos, con._textos, con.paginas)
    assert con.search("", **key) == antes and con.resolve(key) == resolvido
    assert con.fetch(resolvido) == texto
    assert api() not in con.paginas and tr.urls.count(api()) == 1


def test_ultimo_ok_ordena_instante_preciso_e_desempata_id(tmp_path):
    con, tr = ambiente(tmp_path)
    tr.rotas[api()] = replace(tr.rotas[api()], fetched_at="2026-12-13T00:00:00.000200+00:00")
    _, rows, primeiro = executar(tmp_path, con)
    tr.rotas[api()] = replace(tr.rotas[api()], fetched_at="2026-12-12T21:00:00.000100-03:00")
    _, rows, ultimo = executar(tmp_path, con, renovar=True)
    assert ultimo["id"] == primeiro["id"]
    tr.rotas[api()] = replace(tr.rotas[api()], fetched_at="2026-12-12T21:00:00.000200-03:00")
    _, rows, ultimo = executar(tmp_path, con, renovar=True)
    assert ultimo["id"] == rows[-1]["id"]
