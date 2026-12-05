"""Sinais sintéticos: nunca são evidência nem substituem a recoleta."""
import hashlib
import json
import math
from types import SimpleNamespace

import pytest

from freoa_verifica.store.db import connect


@pytest.fixture
def conn(tmp_path):
    db = connect(tmp_path / "verifica.sqlite3")
    for i in range(100):
        db.execute("INSERT INTO work(id,jurisdiction,authority,kind,number,year) VALUES (?,?,?,?,?,?)",
                   (f"w{i:03}", "br", "federal", "lei", str(i + 1), 2000))
    db.commit()
    yield db
    db.close()


def resposta(payload):
    body = json.dumps(payload).encode()
    return SimpleNamespace(body=body, sha256=hashlib.sha256(body).hexdigest())


class Fonte:
    def __init__(self, fonte):
        self.fonte = fonte
        self.payload = {"vides": [{"id": "alteradora"}]}

    def resolve(self, key):
        self.paginas = {"meta": resposta({"legislationAmends": [{"@id": "alvo"}]})}
        return SimpleNamespace(url="meta")

    def fetch(self, candidate):
        return resposta({"documentos": {"documento": self.payload}})

    def fetch_situacao(self, candidate):
        return resposta(self.payload)


@pytest.mark.parametrize("fonte,tipo", [("senado", "vides"), ("normas_leg", "relacao_npl"),
                                      ("cvm_normas", "hash_ficha")])
def test_sinal_nunca_confirma(conn, monkeypatch, fonte, tipo):
    from freoa_verifica import sinais

    if fonte == "cvm_normas":
        conn.execute("UPDATE work SET authority='cvm', kind='resolucao'")
        conn.commit()
    antes = [tuple(r) for r in conn.execute("SELECT * FROM work")]
    d = Fonte(fonte)
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    coletados = sinais.coletar_sinais(conn, [fonte])
    assert len(coletados) == 100
    assert {s.tipo for s in coletados} == {tipo}
    assert {s.urn_ou_id for s in coletados} == {r[0] for r in antes}
    assert [tuple(r) for r in conn.execute("SELECT * FROM work")] == antes
    for tabela in ("capture", "work_status", "parsed_document", "redaction", "event"):
        assert conn.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM sync_state WHERE fonte='renovacao_pendente'").fetchone()[0] == 100
    conn.execute("DELETE FROM sync_state WHERE fonte='renovacao_pendente'")
    conn.commit()
    sinais.coletar_sinais(conn, [fonte])
    assert conn.execute("SELECT count(*) FROM sync_state WHERE fonte='renovacao_pendente'").fetchone()[0] == 0


def test_sinal_mudou_ou_falhou_marca_pendente(conn, monkeypatch):
    from freoa_verifica import sinais
    from freoa_verifica.connectors.base import Unavailable

    d = Fonte("senado")
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    sinais.coletar_sinais(conn, ["senado"])
    conn.execute("DELETE FROM sync_state WHERE fonte='renovacao_pendente'")
    conn.commit()
    d.payload = {"vides": []}
    sinais.coletar_sinais(conn, ["senado"])
    assert conn.execute("SELECT count(*) FROM sync_state WHERE fonte='renovacao_pendente'").fetchone()[0] == 100
    d.payload = {}
    with pytest.raises(Unavailable):
        sinais.coletar_sinais(conn, ["senado"])
    assert conn.execute("SELECT status FROM sync_state WHERE fonte='renovacao_pendente' AND chave='w000'").fetchone()[0] == "pendente"


@pytest.mark.parametrize("fracao", [0.1, 0.3, 0.07, 1.0])
def test_rodizio_cobre_tudo_em_um_ciclo(conn, fracao):
    from freoa_verifica.acervo_manutencao import rodizio

    vistos = set()
    for _ in range(math.ceil(1 / fracao)):
        lote = rodizio(conn, fracao)
        assert len(lote) == math.ceil(100 * fracao)
        assert len(set(lote)) == len(lote)
        vistos.update(lote)
    assert vistos == {f"w{i:03}" for i in range(100)}


@pytest.mark.parametrize("fracao", [0, -1, 1.1, float("nan"), float("inf")])
def test_rodizio_recusa_fracao_invalida(conn, fracao):
    from freoa_verifica.acervo_manutencao import rodizio

    with pytest.raises(ValueError):
        rodizio(conn, fracao)


def test_texto_mudou_sem_sinal_e_detectado_no_ciclo(conn, monkeypatch):
    from freoa_verifica import sinais
    from freoa_verifica.acervo_manutencao import rodizio

    monkeypatch.setattr(sinais, "_conector", lambda *args: Fonte("senado"))
    sinais.coletar_sinais(conn, ["senado"])
    conn.execute("DELETE FROM sync_state WHERE fonte='renovacao_pendente'")
    conn.commit()
    antigos = {f"w{i:03}": hashlib.sha256(b"texto anterior").hexdigest() for i in range(100)}
    detectados = set()
    for _ in range(10):
        sinais.coletar_sinais(conn, ["senado"])
        # Recoleta controlada independente do sinal: bytes novos só na última obra.
        for obra in rodizio(conn, 0.1):
            body = b"texto novo" if obra == "w099" else b"texto anterior"
            if hashlib.sha256(body).hexdigest() != antigos[obra]:
                detectados.add(obra)
    assert detectados == {"w099"}


def test_cursor_persiste_e_vazio_nao_falha(conn):
    from freoa_verifica.acervo_manutencao import rodizio

    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    assert rodizio(conn, 0.1) == [f"w{i:03}" for i in range(10)]
    outra = connect(caminho)
    try:
        assert rodizio(outra, 0.1) == [f"w{i:03}" for i in range(10, 20)]
        outra.execute("DELETE FROM work")
        outra.commit()
        assert rodizio(outra, 0.1) == []
    finally:
        outra.close()


def test_pendencia_tem_instante_e_mudanca_nao_some_com_limpeza_antiga(conn, monkeypatch):
    from freoa_verifica import sinais
    from freoa_verifica.acervo_manutencao import rodizio
    from freoa_verifica.revalidacao import SINAL_INDETERMINADO, desmarcar_se_inalterada, pendencia

    rodizio(conn, 0.1)
    versao, instante = pendencia(conn, "w000")
    assert instante is not None and instante != SINAL_INDETERMINADO
    d = Fonte("senado")
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    sinais.coletar_sinais(conn, ["senado"])
    versao, instante = pendencia(conn, "w000")
    assert instante is not None and instante != SINAL_INDETERMINADO
    d.payload = {"vides": []}
    sinais.coletar_sinais(conn, ["senado"])
    assert not desmarcar_se_inalterada(conn, "w000", versao)


def test_falha_de_transporte_preserva_sinal_anterior(conn, monkeypatch):
    from freoa_verifica import sinais
    from freoa_verifica.connectors.base import Unavailable

    d = Fonte("senado")
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    sinais.coletar_sinais(conn, ["senado"])
    antes = conn.execute("SELECT payload_json FROM sync_state WHERE fonte='sinais:senado' AND chave='w000'").fetchone()[0]
    def recusa(candidate):
        raise Unavailable("http_403")
    monkeypatch.setattr(d, "fetch", recusa)
    with pytest.raises(Unavailable, match="http_403"):
        sinais.coletar_sinais(conn, ["senado"])
    assert conn.execute("SELECT payload_json FROM sync_state WHERE fonte='sinais:senado' AND chave='w000'").fetchone()[0] == antes


def test_relacao_inversa_marca_obra_alterada(conn, monkeypatch):
    from freoa_verifica import sinais

    d = Fonte("normas_leg")
    meta = {"legislationAmends": [], "@reverse": {"legislationAmends": [{"@id": "alteradora1"}]}}
    def resolver(key):
        d.paginas = {"meta": resposta(meta)}
        return SimpleNamespace(url="meta")
    d.resolve = resolver
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    sinais.coletar_sinais(conn, ["normas_leg"])
    conn.execute("DELETE FROM sync_state WHERE fonte='renovacao_pendente'")
    conn.commit()
    meta["@reverse"]["legislationAmends"] = [{"@id": "alteradora2"}]
    sinais.coletar_sinais(conn, ["normas_leg"])
    assert conn.execute("SELECT count(*) FROM sync_state WHERE fonte='renovacao_pendente'").fetchone()[0] == 100
