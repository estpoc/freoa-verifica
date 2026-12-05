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


def semear_estado_juridico(conn):
    """Dados sintéticos com vínculos reais; nenhum deles constitui captura oficial."""
    conn.executescript("""
        INSERT INTO source(id,authority,profile,hosts_json) VALUES ('s','federal','teste','[]');
        INSERT INTO capture(id,source_id,url,final_url,fetched_at,status,headers_json,
                            redirects_json,sha256,size)
        VALUES ('c','s','https://teste.invalid','https://teste.invalid','2026-01-01',200,'{}','[]','abc',3);
        INSERT INTO work_status(work_id,situacao,texto_oficial,captura_id,lido_em)
        VALUES ('w000','revogada','Revogada por ato sintético','c','2026-01-01');
        INSERT INTO parsed_document(capture_id,profile,parser_version,work_id)
        VALUES ('c','teste','1','w000');
        INSERT INTO provision(id,work_id,path) VALUES ('p','w000','art1');
        INSERT INTO redaction(id,provision_id,text,text_sha256) VALUES ('r','p','Texto anterior','abc');
        INSERT INTO event(id,kind,provision_id,redaction_id,state)
        VALUES ('e','revogacao','p','r','unknown');
    """)


def estado_juridico(conn):
    tabelas = ('work', 'source', 'capture', 'work_status', 'parsed_document', 'provision', 'redaction', 'event')
    return {t: [tuple(r) for r in conn.execute(f'SELECT * FROM {t} ORDER BY 1')] for t in tabelas}


class Fonte:
    def __init__(self, fonte):
        self.fonte = fonte
        self.payload = {"vides": [{"id": "alteradora"}]}
        self.relacoes = {"legislationAmends": [{"@id": "alvo"}]}

    def resolve(self, key):
        self.paginas = {"meta": resposta(self.relacoes)}
        return SimpleNamespace(url="meta")

    def fetch(self, candidate):
        return resposta({"documentos": {"documento": self.payload}})

    def fetch_situacao(self, candidate):
        return resposta(self.payload)


@pytest.mark.parametrize("fonte", ["senado", "normas_leg", "cvm_normas"])
def test_coleta_compartilha_guarda_e_libera_ao_terminar(conn, monkeypatch, fonte):
    from freoa_verifica import sinais
    from freoa_verifica.connectors.guarda import ativa

    if fonte == "cvm_normas":
        conn.execute("UPDATE work SET authority='cvm', kind='resolucao'")
        conn.commit()
    d = Fonte(fonte)
    guardas = []
    resolver = d.resolve

    def resolve(key):
        guardas.append(ativa())
        return resolver(key)

    monkeypatch.setattr(d, "resolve", resolve)
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    sinais.coletar_sinais(conn, [fonte])
    assert len(guardas) == 100
    assert guardas[0] is not None
    assert all(g is guardas[0] for g in guardas)
    assert ativa() is None


@pytest.mark.parametrize("fonte", ["senado", "normas_leg"])
def test_sinal_respeita_charset_da_resposta(conn, monkeypatch, fonte):
    from freoa_verifica import sinais

    d = Fonte(fonte)
    payload = ({"documentos": {"documento": {"vides": [{"id": "alteração"}]}}}
               if fonte == "senado" else {"legislationAmends": [{"@id": "alteração"}]})
    resp = SimpleNamespace(body=json.dumps(payload, ensure_ascii=False).encode("cp1252"),
                           content_type="text/plain; charset=windows-1252")

    def resolve(key):
        d.paginas = {"meta": resp}
        return SimpleNamespace(url="meta")

    monkeypatch.setattr(d, "resolve", resolve)
    monkeypatch.setattr(d, "fetch", lambda candidate: resp)
    monkeypatch.setattr(sinais, "_conector", lambda *args: d)
    coletados = sinais.coletar_sinais(conn, [fonte])
    assert len(coletados) == 100
    assert all("alteração" in s.valor for s in coletados)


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
    semear_estado_juridico(conn)
    juridico = estado_juridico(conn)
    pendentes = [tuple(r) for r in conn.execute(
        "SELECT * FROM sync_state WHERE fonte='renovacao_pendente' ORDER BY chave")]
    sinais.coletar_sinais(conn, [fonte])
    assert estado_juridico(conn) == juridico
    assert [tuple(r) for r in conn.execute(
        "SELECT * FROM sync_state WHERE fonte='renovacao_pendente' ORDER BY chave")] == pendentes
    conn.execute("DELETE FROM sync_state WHERE fonte='renovacao_pendente'")
    conn.commit()
    sinais.coletar_sinais(conn, [fonte])
    assert conn.execute("SELECT count(*) FROM sync_state WHERE fonte='renovacao_pendente'").fetchone()[0] == 0


@pytest.mark.parametrize('fonte', ['senado', 'normas_leg', 'cvm_normas'])
def test_bateria_aceita_sinais_e_rodizio_sem_ocultar_pendencia_de_carga(conn, monkeypatch, fonte):
    from freoa_verifica import bateria, sinais
    from freoa_verifica.acervo_manutencao import rodizio

    if fonte == 'cvm_normas':
        conn.execute("UPDATE work SET authority='cvm', kind='resolucao'")
        conn.commit()
    assert bateria.conferir(bateria.coletar(conn), estrito=True, pos_instalacao=True) == []
    monkeypatch.setattr(sinais, '_conector', lambda *args: Fonte(fonte))
    sinais.coletar_sinais(conn, [fonte])
    rodizio(conn, 0.1)
    assert bateria.conferir(bateria.coletar(conn), estrito=True, pos_instalacao=True) == []
    conn.execute("INSERT INTO sync_state(id,fonte,chave,status) VALUES ('carga','stj','x','pendente')")
    falhas = bateria.conferir(bateria.coletar(conn), estrito=True, pos_instalacao=True)
    assert [f['codigo'] for f in falhas] == ['sync_state_presente', 'pendencia']
    assert 'stj/x' in falhas[1]['mensagem']


@pytest.mark.parametrize('fonte', ['senado', 'normas_leg', 'cvm_normas'])
def test_estado_juridico_preenchido_preservado_em_todos_os_caminhos(conn, monkeypatch, fonte):
    from freoa_verifica import sinais
    from freoa_verifica.connectors.base import Unavailable

    if fonte == 'cvm_normas':
        conn.execute("UPDATE work SET authority='cvm', kind='resolucao'")
    semear_estado_juridico(conn)
    antes = estado_juridico(conn)
    d = Fonte(fonte)
    monkeypatch.setattr(sinais, '_conector', lambda *args: d)
    sinais.coletar_sinais(conn, [fonte])  # primeira observação
    assert estado_juridico(conn) == antes
    sinais.coletar_sinais(conn, [fonte])  # observação igual
    assert estado_juridico(conn) == antes
    d.payload = {'vides': []}
    d.relacoes = {'legislationAmends': []}
    sinais.coletar_sinais(conn, [fonte])  # observação alterada
    assert estado_juridico(conn) == antes

    def recusa(key):
        raise Unavailable('http_403')

    monkeypatch.setattr(d, 'resolve', recusa)
    with pytest.raises(Unavailable, match='http_403'):
        sinais.coletar_sinais(conn, [fonte])
    assert estado_juridico(conn) == antes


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
