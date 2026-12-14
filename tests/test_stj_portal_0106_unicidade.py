"""0106 × 0112 (blocos B5 e B6 da revisão do #149 depois do #156).

B5: o veto tira um espelho do índice, mas ele continua sendo multiplicidade conhecida: a listagem que o ocultou não é
completa e não prova a unicidade (nem emite prova nova, nem reaproveita a anterior). A decisão vetada segue ausente.
B6: a confirmação de decisão exige a tripla completa em TODAS as evidências antes de gravar o registro.

O produtor é o conector STJ real sobre índice sintético; nenhum teste usa rede.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from freoa_verifica.store import repo
from tests import test_stj_portal_0106 as t
from tests.test_unicidade_do_julgado import CONFIRMADA, MAIS_DE_UM, QUANDO, _carregar_stj, _item_stj, _montar, _urls

NAO_DEMONSTRADA = "UNICIDADE_NAO_DEMONSTRADA"
SEM_EVIDENCIA = "SEM_EVIDENCIA_CAPTURADA"
VETADO = "OBTENCAO_EM_CAMINHO_VETADO"
CITACAO = "REsp 1234567/SP, do STJ"
POLITICAS = ["sem_conteudo", "completo"]


def _item(doc_id, dia, **extra):
    return {**_item_stj(doc_id, "REsp", "1234567", dia), **extra}


def _provas(svc):
    return svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova_unicidade%'").fetchone()[0]


def _acrescentar_ao_indice(svc, item):
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    con.execute("INSERT INTO fts_stj(key,title,ementa,organ,decision_date,class_name,payload) VALUES (?,?,?,?,?,?,?)",
                (item["id"], f"{item['siglaClasse']} {item['numeroProcesso']}", item["ementa"], item["nomeOrgaoJulgador"],
                 item["dataDecisao"], item["siglaClasse"], json.dumps(item)))
    con.commit()
    con.close()


def _vetar_obtencao_do_espelho(svc, doc_id):
    """O espelho `doc_id` passa a ter obtenção vetada: recibo real de `/api/` (marcado) com os mesmos bytes e instante
    da obtenção do índice, e nenhum recibo permitido com a URL do recurso."""
    corpo = f"obtencao vetada de {doc_id}".encode()
    api = f"https://dadosabertos.web.stj.jus.br/api/3/action/x/{doc_id}"
    svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
    cid = repo.save_capture(svc.conn, t._resposta(api, api, corpo, QUANDO), "stj", home=svc.home)
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    svc.conn.commit()
    con = sqlite3.connect(svc.home / "stj_fts.sqlite")
    (payload,) = con.execute("SELECT payload FROM fts_stj WHERE key=?", (doc_id,)).fetchone()
    p = {**json.loads(payload), "_resource_sha256": hashlib.sha256(corpo).hexdigest(), "_resource_kind": "json",
         "_resource_url": f"https://dadosabertos.web.stj.jus.br/dataset/r/resource/x/download/{doc_id}.json", "_resource_fetched_at": QUANDO}
    con.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), doc_id))
    con.commit()
    con.close()


def _vetar_vinculo_local(svc, doc_id):
    cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                           "WHERE d.official_id=?", (doc_id,)).fetchone()[0]
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    svc.conn.commit()


def _nao_afirma_unicidade(ident):
    assert (ident["status"], ident["reason_code"]) == ("unknown", NAO_DEMONSTRADA), ident
    assert "evidence" not in ident or not ident["evidence"]


# ------------------------------------------------------------------------------------------------------------- B5
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("uf_do_oculto", ["SP", "RJ"])
@pytest.mark.parametrize("carregado", [False, True])
def test_b5_espelho_de_obtencao_vetada_nao_fabrica_prova_de_unicidade(tmp_path, monkeypatch, politica, uf_do_oculto, carregado,
                                                                      proibir_rede):
    """Dois espelhos da mesma classe e número, um de obtenção vetada: a listagem não é completa. Online e offline depois,
    nunca `verified`, nenhuma prova gravada e a decisão vetada ausente da saída."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj",
                       itens_stj=[_item("dup-1", 1), _item("dup-2", 2, siglaUF=uf_do_oculto)])
    with svc:
        _vetar_obtencao_do_espelho(svc, "dup-2")
        if carregado:
            _carregar_stj(svc, con, "dup-1")
        online = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(online)
        assert _provas(svc) == 0
        monkeypatch.setenv("FV_OFFLINE", "1")
        offline = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(offline)
        assert "dup-2" not in json.dumps(offline) and "dup-2" not in json.dumps(online)
        assert proibir_rede == []


def test_b5_resolve_conta_o_espelho_oculto_como_multiplicidade(tmp_path, monkeypatch):
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        antes: dict = {}
        con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=antes)
        assert antes["completa"] is True and sorted(antes["acertos"]) == ["dup-1", "dup-2"]
        _vetar_obtencao_do_espelho(svc, "dup-2")
        lst: dict = {}
        cand = con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=lst)
        assert lst["acertos"] == ["dup-1"] and lst["ocultos"] == 1 and lst["completa"] is False
        assert cand is not None and cand.key == "dup-1"  # o julgado permitido segue localizável


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("modo", ["offline", "online_com_oculto"])
def test_b5_prova_anterior_nao_volta_quando_o_segundo_julgado_ganha_vinculo_vetado(tmp_path, monkeypatch, politica, modo,
                                                                                   proibir_rede):
    """A sozinho grava a prova; B entra (múltipla); B ganha vínculo vetado no seu único documento (a ementa; o caso de
    inteiro teor vetado ao lado da ementa permitida está em `test_stj_portal_0106_unicidade_r10.py`).
    A prova antiga de A não pode voltar a sustentar `verified`."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1)])
    with svc:
        _carregar_stj(svc, con, "dup-1")
        primeira = svc.verificar_citacao(CITACAO)["identity"]
        assert (primeira["status"], primeira["reason_code"]) == ("verified", CONFIRMADA), primeira
        assert _provas(svc) == 1
        _acrescentar_ao_indice(svc, _item("dup-2", 2))
        _carregar_stj(svc, con, "dup-2")
        multipla = svc.verificar_citacao(CITACAO)["identity"]
        assert (multipla["status"], multipla["reason_code"]) == ("verified", MAIS_DE_UM), multipla
        _vetar_vinculo_local(svc, "dup-2")
        if modo == "offline":
            monkeypatch.setenv("FV_OFFLINE", "1")
        else:
            _vetar_obtencao_do_espelho(svc, "dup-2")  # a recoleta permitida não existe: o vínculo vetado permanece
        ident = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(ident)
        assert "dup-2" not in json.dumps(ident)
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b5_controle_a_recoleta_permitida_devolve_o_julgado_e_a_confirmacao_multipla(tmp_path, monkeypatch, politica, proibir_rede):
    """Controle positivo: com o espelho permitido no índice, a verificação online recolhe o julgado de vínculo vetado e a
    confirmação múltipla legítima volta."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert sorted(_urls(ident))  # duas evidências, uma por julgado
        assert len(ident["evidence"]) == 2
        assert proibir_rede == []


def test_b5_um_unico_espelho_de_uf_divergente_nao_vira_candidato(tmp_path, monkeypatch):
    """Cobertura: sem `or uf_divergente`, o único espelho de UF diferente da citada viraria candidato."""
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item("dup-1", 1, siglaUF="RJ")])
    with svc:
        lst: dict = {}
        assert con.resolve({"classe": "REsp", "numero": "1234567", "uf": "SP"}, listagem=lst) is None
        assert lst["acertos"] == ["dup-1"] and lst["completa"] is True


@pytest.mark.parametrize("politica", POLITICAS)
def test_confirmacao_multipla_de_tres_julgados_traz_exatamente_as_tres_evidencias(tmp_path, monkeypatch, politica, proibir_rede):
    """Cobertura: produzir só `rows[:2]` omitiria um julgado."""
    itens = [_item("dup-1", 1), _item("dup-2", 2), _item("dup-3", 3)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2", "dup-3")
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert sorted(_urls(ident)) == [f"local://stj/dup-{n}" for n in (1, 2, 3)]


@pytest.mark.parametrize("politica", POLITICAS)
def test_julgado_ja_vetado_deixa_estado_motivo_e_material_local_do_que_resta(tmp_path, monkeypatch, politica, proibir_rede):
    """Cobertura: calcular `multiple` antes do veto afirmaria a confirmação múltipla com um único julgado."""
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=[_item("dup-1", 1), _item("dup-2", 2)])
    with svc:
        _carregar_stj(svc, con, "dup-1", "dup-2")
        _vetar_vinculo_local(svc, "dup-2")
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        _nao_afirma_unicidade(ident)
        assert [m["official_id"] for m in ident["julgados_locais"]] == ["dup-1"]


# ------------------------------------------------------------------------------------------------------------- B6
def _recursos_json(svc, con, tmp_path, itens, urls):
    """Cada item num recurso JSON próprio (ou todos no mesmo, se `urls` repete a URL), com a obtenção no índice."""
    con.resource_dir = tmp_path / "recursos"
    con.resource_dir.mkdir(exist_ok=True)
    grupos: dict[str, list] = {}
    for item, url in zip(itens, urls, strict=True):
        grupos.setdefault(url, []).append(item)
    sha_de = {}
    for url, grupo in grupos.items():
        corpo = json.dumps(grupo).encode()
        sha_de[url] = hashlib.sha256(corpo).hexdigest()
        (con.resource_dir / f"{sha_de[url]}.json").write_bytes(corpo)
    db = sqlite3.connect(svc.home / "stj_fts.sqlite")
    for item, url in zip(itens, urls, strict=True):
        p = {**item, "_resource_sha256": sha_de[url], "_resource_kind": "json", "_resource_url": url,
             "_resource_fetched_at": QUANDO}
        db.execute("UPDATE fts_stj SET payload=? WHERE key=?", (json.dumps(p), item["id"]))
    db.commit()
    db.close()


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("incompleto", ["dup-1", "dup-2"])
def test_b6_evidencia_completa_nao_mascara_outra_de_url_vazia(tmp_path, monkeypatch, politica, incompleto, proibir_rede):
    itens = [_item("dup-1", 1), _item("dup-2", 2)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        urls = ["" if i["id"] == incompleto else f"https://exemplo.invalid/dataset/r/download/{i['id']}.json" for i in itens]
        _recursos_json(svc, con, tmp_path, itens, urls)
        r = svc.verificar_citacao(CITACAO)
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("unknown", SEM_EVIDENCIA), ident
        lido = svc.obter_registro(r["run_id"])
        assert lido["estado"]["identity"]["status"] != "verified"
        assert proibir_rede == []


@pytest.mark.parametrize("politica", POLITICAS)
def test_b6_controle_dois_julgados_do_mesmo_recurso_compartilham_a_tripla_e_seguem_verified(tmp_path, monkeypatch, politica,
                                                                                            proibir_rede):
    itens = [_item("dup-1", 1), _item("dup-2", 2)]
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    with svc:
        url = "https://exemplo.invalid/dataset/r/download/mensal.json"
        _recursos_json(svc, con, tmp_path, itens, [url, url])
        r = svc.verificar_citacao(CITACAO)
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert len(ident["evidence"]) == 2 and {e["url"] for e in ident["evidence"]} == {url}
        lido = svc.obter_registro(r["run_id"])
        assert lido["estado"]["identity"] == {"status": "verified", "reason_code": MAIS_DE_UM}
        assert proibir_rede == []
