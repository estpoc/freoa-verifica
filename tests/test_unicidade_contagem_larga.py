"""Reprodução de Estevão (PR #149, 16/12/2026), parametrização original preservada.
Unicidade afirmada com outro julgado do mesmo identificador no acervo. Sintético, sem rede, sem relação com o veto 0106.
Salvar como tests/test_repro_unicidade.py no checkout de 69abd99 e, na raiz, executar:
python -m pytest -q tests/test_repro_unicidade.py

A e B estão no acervo; o índice do STJ só tem A (nos dois primeiros casos).
- UF: A é SP, B é RJ. O filtro por UF tira B da contagem.
- Número: B é "1234567\\t". O índice normaliza só os dígitos; a consulta do acervo não tira a tabulação.
- Classe: B só traz a classe por extenso, que o normalizador não equipara à sigla (A e B estão no índice).
"""
import json
import sqlite3

import pytest

from freoa_verifica.citation import DecisionKey, parse_one

from tests.test_unicidade_do_julgado import CONFIRMADA, _carregar_stj, _item_stj, _montar
from tests.test_stj_portal_0106 import _ambiente, _chamar
from tests.test_stj_portal_0106_unicidade import _vetar_vinculo_local
from tests.test_stj_portal_0106_unicidade import _vetar_obtencao_do_espelho
from tests.test_unicidade_do_julgado import _gravar_consultas
from freoa_verifica.connectors.base import Unavailable

CITACAO = "REsp 1234567/SP, do STJ"


@pytest.mark.parametrize("caso", ["5", "18", "19", "20", "21", "22", "23", "24"])
@pytest.mark.parametrize("prova_antes", [False, True])
@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_recoleta_e_precedencias(tmp_path, monkeypatch, caso, prova_antes, via):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj",
                       itens_stj=[_item_stj("doc-1", "REsp", "1234567", 1)])
    with svc:
        if caso not in ("22", "24"):
            _carregar_stj(svc, con, "doc-1")
            if prova_antes:
                assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        b = _item_stj("doc-2", "REsp", "1234567", 2)
        if caso == "21":
            b["siglaUF"] = "RJ"
        _indexar(svc, b, "REsp 1234567", "REsp")
        _carregar_stj(svc, con, "doc-2")
        if caso != "22":
            _vetar_vinculo_local(svc, "doc-2")
        if caso in ("5", "22"):
            svc.conn.execute("UPDATE decision SET number=? WHERE official_id='doc-2'", ("123\t4567",))
            svc.conn.commit()
            _tirar_do_indice(svc, "doc-2")
        if caso in ("18", "20"):
            c = _item_stj("doc-3", "REsp", "1234567", 3)
            _indexar(svc, c, "REsp 1234567", "REsp")
            _carregar_stj(svc, con, "doc-3")
            if caso == "18":
                svc.conn.execute("UPDATE decision SET uf='RJ' WHERE official_id='doc-3'")
                svc.conn.commit()
            else:
                _vetar_vinculo_local(svc, "doc-3")
                _vetar_obtencao_do_espelho(svc, "doc-3")
        if caso == "19":
            _vetar_obtencao_do_espelho(svc, "doc-2")
        if caso == "24":
            monkeypatch.setenv("FV_OFFLINE", "1")
        if caso in ("22", "23"):
            def indisponivel(*a, **kw):
                raise Unavailable("falha_sintetica")
            monkeypatch.setattr(con, "resolve", indisponivel)
        _gravar_consultas(monkeypatch, con)
        monkeypatch.setattr(type(svc), "_get", lambda self, nome: con)
        monkeypatch.setattr(type(svc), "_ler_prova_unicidade", lambda *a: pytest.fail("leu prova com excedente"))
        varreduras = []
        original = type(svc)._excedentes_unicidade
        def contar(self, *args):
            varreduras.append(1)
            return original(self, *args)
        monkeypatch.setattr(type(svc), "_excedentes_unicidade", contar)
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        ident = _chamar(_ambiente(svc, monkeypatch), via, "verificar_citacao", citacao=CITACAO)["identity"]
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        assert "prova_unicidade" not in json.dumps(ident)
        if caso in ("22", "23"):
            assert ident["status"] == "unavailable", ident
        elif caso == "24":
            assert ident["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO", ident
        elif caso == "20":
            assert ident["reason_code"] == "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO", ident
            assert len(ident["evidence"]) == 2
            assert "doc-3" not in json.dumps(ident)
        else:
            assert (ident["status"], ident["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA"), ident
            assert not ident.get("evidence")
            locais = {r["official_id"] for r in ident["julgados_locais"]}
            assert locais == ({"doc-1", "doc-3"} if caso == "18" else
                              {"doc-1", "doc-2"} if caso == "21" else {"doc-1"})
        assert bool(con.consultas) == (caso not in ("18", "24"))
        assert len(varreduras) <= (1 if caso in ("18", "24") else 2)


@pytest.mark.parametrize("caminho,limite", [("imediata", 1), ("fonte", 2), ("datada", 1)])
def test_limite_de_varreduras(tmp_path, monkeypatch, caminho, limite):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, "doc-1", "doc-2")
        svc.conn.execute("UPDATE decision SET number=?, judgment_date=NULL WHERE official_id='doc-2'", ("123\t4567",))
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        if caminho == "fonte":
            _vetar_vinculo_local(svc, "doc-2")
        original = svc._excedentes_unicidade
        chamadas = []
        def contar(*a):
            chamadas.append(1)
            return original(*a)
        monkeypatch.setattr(svc, "_excedentes_unicidade", contar)
        texto = CITACAO + (", j. 01/01/2020." if caminho == "datada" else "")
        ident = svc.verificar_texto(texto)["citacoes"][0]["verificacao"]["identity"]
        assert ident["reason_code"] == "UNICIDADE_NAO_DEMONSTRADA"
        assert len(chamadas) == limite


def _recusa(svc, ident, antes, citacao=CITACAO):
    assert (ident["status"], ident["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA"), ident
    assert not ident.get("evidence")
    assert "prova_unicidade" not in json.dumps(ident)
    assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
    assert svc._confirm_decision(parse_one(citacao).decision)[1]["motivo"] == "julgado_local_fora_da_selecao"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("campo,valor", [
    ("uf", "RJ"), ("uf", "rj"), ("number", "123\t4567"), ("number", "123\u00a04567"),
    ("number", "123-4567"), ("number", "1234567A"), ("number", "01234567"),
    ("number", "123.4567"), ("number", "123/4567"), ("number", "123\u20094567"),
    ("class", "RECURSO ESPECIAL"), ("class", None), ("class", "RÉCURSO ESPECIAL"),
])
def test_variantes_contagem(tmp_path, monkeypatch, via, campo, valor):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, "doc-1", "doc-2")
        svc.conn.execute("UPDATE decision SET uf=NULL WHERE official_id='doc-1'")
        svc.conn.execute(f'UPDATE decision SET "{campo}"=? WHERE official_id=?', (valor, "doc-2"))
        if campo == "number" and valor == "123.4567":
            # S já normaliza pontos; UF divergente mantém B no excedente deste caso de recusa.
            svc.conn.execute("UPDATE decision SET uf='RJ' WHERE official_id='doc-2'")
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        ident = _chamar(_ambiente(svc, monkeypatch), via, "verificar_citacao", citacao=CITACAO)["identity"]
        _recusa(svc, ident, antes)


@pytest.mark.parametrize("uf", ["RJ", "rj"])
@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize("prova_antes", [False, True])
def test_uf_recusa_antes_da_fonte_e_da_prova(tmp_path, monkeypatch, uf, offline, prova_antes):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj",
                       itens_stj=[_item_stj("doc-1", "REsp", "1234567", 1)])
    with svc:
        _carregar_stj(svc, con, "doc-1")
        if prova_antes:
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        _indexar(svc, _item_stj("doc-2", "REsp", "1234567", 2), "REsp 1234567", "REsp")
        _carregar_stj(svc, con, "doc-2")
        svc.conn.execute("UPDATE decision SET uf=? WHERE official_id='doc-2'", (uf,))
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        if offline:
            monkeypatch.setenv("FV_OFFLINE", "1")
        monkeypatch.setattr(svc, "_ler_prova_unicidade", lambda *a: pytest.fail("leu prova com UF divergente"))
        monkeypatch.setattr(con, "resolve", lambda *a, **kw: pytest.fail("consultou fonte com En"))
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        _recusa(svc, svc.verificar_citacao(CITACAO)["identity"], antes)


@pytest.mark.parametrize("data_b", ["2020-01-01", None, "2020-02-30", "2020-01-02"])
@pytest.mark.parametrize("uf_a", [None, "SP", "sp"])
def test_colisao_datada(tmp_path, monkeypatch, data_b, uf_a):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, "doc-1", "doc-2")
        svc.conn.execute("UPDATE decision SET uf=? WHERE official_id='doc-1'", (uf_a,))
        svc.conn.execute("UPDATE decision SET uf='rj', judgment_date=? WHERE official_id='doc-2'", (data_b,))
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        ident = svc.verificar_texto(CITACAO + ", j. 01/01/2020.")["citacoes"][0]["verificacao"]["identity"]
        assert ident["reason_code"] == (CONFIRMADA if data_b == "2020-01-02" else "UNICIDADE_NAO_DEMONSTRADA")


@pytest.mark.parametrize("vazio", [False, True])
@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize("vetado", [False, True])
def test_excedente_sem_leitura_de_prova(tmp_path, monkeypatch, vazio, offline, vetado):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, *( ["doc-2"] if vazio else ["doc-1", "doc-2"]))
        svc.conn.execute("UPDATE decision SET number=? WHERE official_id='doc-2'", ("123\t4567",))
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        if vetado:
            _vetar_vinculo_local(svc, "doc-2")
        if offline:
            monkeypatch.setenv("FV_OFFLINE", "1")
        monkeypatch.setattr(svc, "_ler_prova_unicidade", lambda *a: pytest.fail("leu prova com excedente"))
        if not vazio and not vetado:
            monkeypatch.setattr(con, "resolve", lambda *a: pytest.fail("consultou fonte com S singular"))
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        ident = svc.verificar_citacao(CITACAO)["identity"]
        if vazio and vetado and offline:
            # Número com tabulação não entra na seleção original: mantém a recusa de main.
            assert ident["reason_code"] == "NAO_CONFIRMADO_NO_ACERVO"
            assert ident["status"] != "verified" and not ident.get("evidence")
            assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        else:
            _recusa(svc, ident, antes)
        if vetado:
            assert "doc-2" not in json.dumps(ident)


@pytest.mark.parametrize("classe_b", ["HC", "hc", "REsp"])
def test_controles_selecao(tmp_path, monkeypatch, classe_b):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, "doc-1", "doc-2")
        svc.conn.execute('UPDATE decision SET class=? WHERE official_id=\'doc-2\'', (classe_b,))
        svc.conn.commit()
        _tirar_do_indice(svc, "doc-2")
        ident = svc.verificar_citacao("REsp 1234567, do STJ")["identity"]
        assert ident["reason_code"] == ("PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO" if classe_b == "REsp" else CONFIRMADA)


@pytest.mark.parametrize("numero_b,esperado", [("SP2020/1234", CONFIRMADA), ("2020/1234", "UNICIDADE_NAO_DEMONSTRADA")])
def test_cvm_prefixo(tmp_path, monkeypatch, numero_b, esperado):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "cvm")
    with svc:
        svc.pesquisar_jurisprudencia("ementa", tribunais=["CVM"])
        svc.conn.execute("UPDATE decision SET number=? WHERE official_id='d2'", (numero_b,))
        svc.conn.commit()
        con.ns = (1,)
        ident = svc.verificar_citacao("PAS CVM RJ2020/1234")["identity"]
        assert ident["reason_code"] == esperado


@pytest.mark.parametrize("data_b", [None, "2019-01-01"])
def test_tcu_ano_so_exclui_com_data_valida(tmp_path, monkeypatch, data_b):
    from freoa_verifica.connectors.base import Candidate

    svc, con = _montar(tmp_path, monkeypatch, "completo", "tcu")
    with svc:
        svc.pesquisar_jurisprudencia("ementa", tribunais=["TCU"])
        svc.conn.execute("UPDATE decision SET judgment_date=? WHERE official_id='d2'", (data_b,))
        svc.conn.commit()
        def resolve(chave, *, listagem=None):
            candidato = Candidate(con.id, "d1", "julgado 1", con._resp(1).url)
            if listagem is not None:
                listagem.update(completa=True, acertos=[candidato])
            return candidato
        monkeypatch.setattr(con, "resolve", resolve)
        ident = svc.verificar_citacao("Acórdão 123/2020")["identity"]
        assert ident["reason_code"] == (CONFIRMADA if data_b else "UNICIDADE_NAO_DEMONSTRADA")


@pytest.mark.parametrize("uf", [None, "SP", "sp"])
def test_unico_com_uf_confirma(tmp_path, monkeypatch, uf):
    item = {**_item_stj("doc-1", "REsp", "1234567", 1), "siglaUF": uf}
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[item])
    with svc:
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert ident["reason_code"] == CONFIRMADA
        assert "prova_unicidade" in json.dumps(ident)


@pytest.mark.parametrize("court,classe,orgao", [
    ("stf", "RE", None), ("tjsp", "Apelação", None), ("stj", "Sumula", None),
    ("tcu", "Acordao", "Plenário"),
])
def test_fora_do_alcance_nao_consulta_l(tmp_path, monkeypatch, court, classe, orgao):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        assert svc._excedentes_unicidade(DecisionKey(court, classe, "123", organ=orgao), []) == []


@pytest.mark.parametrize("indice", ["ausente", "ilegivel"])
def test_excedente_precede_estado_do_indice(tmp_path, monkeypatch, indice):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj")
    with svc:
        _carregar_stj(svc, con, "doc-1", "doc-2")
        svc.conn.execute("UPDATE decision SET uf='RJ' WHERE official_id='doc-2'")
        svc.conn.commit()
        arquivo = svc.home / "stj_fts.sqlite"
        arquivo.unlink()
        if indice == "ilegivel":
            arquivo.write_bytes(b"indice sintetico ilegivel")
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        _recusa(svc, svc.verificar_citacao(CITACAO)["identity"], antes)


@pytest.mark.parametrize("indice", ["ausente", "ilegivel", "so_a"])
@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize("prova_antes", [False, True])
def test_vetado_indice_e_prova(tmp_path, monkeypatch, indice, offline, prova_antes):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj",
                       itens_stj=[_item_stj("doc-1", "REsp", "1234567", 1)])
    with svc:
        _carregar_stj(svc, con, "doc-1")
        if prova_antes:
            assert svc.verificar_citacao(CITACAO)["identity"]["reason_code"] == CONFIRMADA
        _indexar(svc, _item_stj("doc-2", "REsp", "1234567", 2), "REsp 1234567", "REsp")
        _carregar_stj(svc, con, "doc-2")
        svc.conn.execute("UPDATE decision SET number=? WHERE official_id='doc-2'", ("123\t4567",))
        svc.conn.commit()
        _vetar_vinculo_local(svc, "doc-2")
        _tirar_do_indice(svc, "doc-2")
        if indice != "so_a":
            arquivo = svc.home / "stj_fts.sqlite"
            arquivo.unlink()
            if indice == "ilegivel":
                arquivo.write_bytes(b"indice sintetico ilegivel")
        if offline:
            monkeypatch.setenv("FV_OFFLINE", "1")
        monkeypatch.setattr(svc, "_ler_prova_unicidade", lambda *a: pytest.fail("leu prova com excedente"))
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert ident["status"] != "verified" and not ident.get("evidence")
        assert "prova_unicidade" not in json.dumps(ident) and "doc-2" not in json.dumps(ident)
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        if offline or indice == "so_a":
            _recusa(svc, ident, antes)


def _indexar(svc, item, titulo, classe):
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    con.execute("INSERT INTO fts_stj(key,title,ementa,organ,decision_date,class_name,payload) VALUES (?,?,?,?,?,?,?)",
                (item["id"], titulo, item["ementa"], item["nomeOrgaoJulgador"], item["dataDecisao"], classe, json.dumps(item)))
    con.commit()
    con.close()


def _tirar_do_indice(svc, doc_id):
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    con.execute("DELETE FROM fts_stj WHERE key=?", (doc_id,))
    con.commit()
    con.close()


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("caso", ["uf_divergente", "numero_com_tabulacao"])
@pytest.mark.parametrize("prova_antes", [False, True])
@pytest.mark.parametrize("modo", ["online", "offline"])
def test_uf_ou_numero_tiram_o_outro_julgado_da_contagem(tmp_path, monkeypatch, politica, caso, prova_antes, modo):
    citacao = "REsp 1234567/SP, do STJ"
    b = _item_stj("dup-2", "REsp", "1234567", 2)
    b.update({"siglaUF": "RJ"} if caso == "uf_divergente" else {"numeroProcesso": "1234567\t"})
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item_stj("dup-1", "REsp", "1234567", 1)])
    with svc:
        if prova_antes:  # A sozinho recebe prova legítima
            _carregar_stj(svc, con, "dup-1")
            assert svc.verificar_citacao(citacao)["identity"]["reason_code"] == CONFIRMADA
        _indexar(svc, b, "REsp 1234567", "REsp")
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _tirar_do_indice(svc, "dup-2")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        ident = svc.verificar_citacao(citacao)["identity"]
        assert ident["status"] == "unknown", ident
        assert ident["reason_code"] == "UNICIDADE_NAO_DEMONSTRADA", ident
        assert svc._confirm_decision(parse_one(citacao).decision)[1]["motivo"] == "julgado_local_fora_da_selecao"
        assert "prova_unicidade" not in json.dumps(ident)
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        # Os mesmos 20 estados também atravessam os adaptadores reais MCP e REST.
        amb = _ambiente(svc, monkeypatch)
        consultas = []
        svc.conn.set_trace_callback(consultas.append)
        try:
            for via in ("mcp", "rest"):
                recebido = _chamar(amb, via, "verificar_citacao", citacao=citacao)["identity"]
                assert (recebido["status"], recebido["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA")
                assert "prova_unicidade" not in json.dumps(recebido)
        finally:
            svc.conn.set_trace_callback(None)
        assert not any("SELECT value FROM meta WHERE substr(key" in q for q in consultas)
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]



@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("modo", ["online", "offline"])
def test_classe_por_extenso_tira_o_outro_julgado_da_contagem(tmp_path, monkeypatch, politica, modo):
    a = _item_stj("dup-1", "AgInt no REsp", "1234567", 1)
    b = {**_item_stj("dup-2", "AgInt no REsp", "1234567", 2), "siglaClasse": "",
         "descricaoClasse": "AGRAVO INTERNO NO RECURSO ESPECIAL"}
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[a])
    with svc:
        _indexar(svc, b, "1234567", "")
        _carregar_stj(svc, con, "dup-1", "dup-2")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        antes = [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        citacao = "AgInt no REsp 1234567/SP, do STJ"
        ident = svc.verificar_citacao(citacao)["identity"]
        assert ident["status"] == "unknown", ident
        assert ident["reason_code"] == "UNICIDADE_NAO_DEMONSTRADA", ident
        assert svc._confirm_decision(parse_one("AgInt no REsp 1234567/SP, do STJ").decision)[1]["motivo"] == "julgado_local_fora_da_selecao"
        assert "prova_unicidade" not in json.dumps(ident)
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]
        # Os mesmos 20 estados também atravessam os adaptadores reais MCP e REST.
        amb = _ambiente(svc, monkeypatch)
        consultas = []
        svc.conn.set_trace_callback(consultas.append)
        try:
            for via in ("mcp", "rest"):
                recebido = _chamar(amb, via, "verificar_citacao", citacao=citacao)["identity"]
                assert (recebido["status"], recebido["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA")
                assert "prova_unicidade" not in json.dumps(recebido)
        finally:
            svc.conn.set_trace_callback(None)
        assert not any("SELECT value FROM meta WHERE substr(key" in q for q in consultas)
        assert antes == [tuple(r) for r in svc.conn.execute("SELECT * FROM meta ORDER BY key")]

