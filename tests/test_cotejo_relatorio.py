"""Relatório de concordância: somente leitura, sem rede, sem limiar (tcol4)."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import pytest

from freoa_verifica import cli
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.store import blobs, db

FIX = Path(__file__).parent / "fixtures"
OBRAS = {
    "14195": (2021, {"concorda": 114, "diverge_texto": 57, "nao_comparavel": 58, "diverge_estado": 5}),
    "14430": (2022, {"concorda": 142, "diverge_texto": 38, "nao_comparavel": 39}),
}


def _principal(numero, ano):
    return (FIX / f"planalto_lei_{numero}_{ano}.html").read_bytes()


def _cotejo_bytes(numero):
    return (FIX / "normas_leg" / f"normas_leg_meta_lei{numero}.json").read_bytes()


def semear_principal(conn, numero, ano, *, home, rotulo=None, candidato=0, editar=None):
    corpo = _principal(numero, ano)
    doc = parse_planalto(corpo)
    conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) "
                 "VALUES ('planalto','federal','planalto','[]')")
    wid = f"w{numero}"
    conn.execute("INSERT INTO work(id, jurisdiction, authority, kind, number, year, label) "
                 "VALUES (?,?,?,?,?,?,?)", (wid, "br", "federal", "lei", numero, ano, rotulo))
    cid = f"c{numero}"
    modelo = asdict(doc)
    if editar:
        editar(modelo)
    conn.execute(
        "INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, redirects_json, "
        "sha256, size) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (cid, "planalto", "https://x/p", "https://x/p", "2026-12-01T10:00:00+00:00", 200, "{}", "[]",
         hashlib.sha256(corpo).hexdigest(), len(corpo)))
    conn.execute(
        "INSERT INTO parsed_document(capture_id, profile, parser_version, work_id, model_json, candidato_ao_vivo) "
        "VALUES (?,?,?,?,?,?)",
        (cid, "planalto", doc.parser_version, wid, json.dumps(modelo, ensure_ascii=False), candidato))
    conn.commit()


def semear_cotejo(conn, numero, ano, *, home, corpo=None, status="ok", obtido_em="2026-12-02T10:00:00+00:00"):
    corpo = _cotejo_bytes(numero) if corpo is None else corpo
    digest = blobs.put_blob(corpo, home=home)
    urn = f"urn:lex:br:federal:lei:{ano};{numero}"
    try:
        fonte = json.loads(corpo).get("legislationIdentifier")
    except (ValueError, AttributeError):
        fonte = None
    conn.execute(
        "INSERT INTO cotejo_normas (especie,numero,ano,urn_pedida,urn_fonte,status,sha256,url,final_url,"
        "obtido_em,recibo_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("lei", numero, ano, urn, fonte, status, digest, "https://n/x", "https://n/x", obtido_em, "{}"))
    conn.commit()
    return digest


@pytest.fixture
def home(tmp_path):
    return tmp_path


def abrir(home):
    return db.connect(home / "verifica.sqlite3")


def acervo_completo(home):
    conn = abrir(home)
    try:
        for numero, (ano, _) in OBRAS.items():
            semear_principal(conn, numero, ano, home=home)
            semear_cotejo(conn, numero, ano, home=home)
    finally:
        conn.close()


def relatorio(home, **kw):
    from freoa_verifica import cotejo_relatorio

    return cotejo_relatorio.relatorio(home, **kw)


def por_obra(rel):
    return {o["numero"]: o for o in rel["obras"]}


def estados(obra):
    c = obra["contagens"]
    saida = {"concorda": c["concorda"]["total"], "diverge_texto": c["diverge_texto"],
             "diverge_estado": c["diverge_estado"], "nao_comparavel": sum(c["nao_comparavel"].values())}
    return {k: v for k, v in saida.items() if v}


def test_contagens_iguais_as_fixadas_na_tcol1(home):
    acervo_completo(home)
    rel = relatorio(home)
    assert rel["status"] == "ok"
    obras = por_obra(rel)
    for numero, (ano, esperado) in OBRAS.items():
        o = obras[numero]
        assert o["status"] == "ok"
        assert estados(o) == esperado
        assert o["contagens"]["ausente"] == 0
        assert o["principal"]["sha256"] == hashlib.sha256(_principal(numero, ano)).hexdigest()
        assert o["cotejo"]["sha256"] == hashlib.sha256(_cotejo_bytes(numero)).hexdigest()
        assert o["principal"]["data"] == "2026-12-01T10:00:00+00:00"
        assert o["cotejo"]["data"] == "2026-12-02T10:00:00+00:00"
        assert o["dispositivos"]["principal"] == sum(esperado.values())
        assert o["dispositivos"]["cotejo"] > 0
        assert len(o["divergentes"]) == esperado.get("diverge_texto", 0) + esperado.get("diverge_estado", 0)
    total = Counter()
    for _, esperado in OBRAS.values():
        total.update(esperado)
    assert estados(rel["totais"]) == dict(total)
    assert rel["totais"]["obras_comparadas"] == 2


def test_concorda_so_o_que_o_comparador_devolveu(home):
    from freoa_verifica import concordancia
    from freoa_verifica.parsers.model import AmbiguousProvision, RevokedProvision

    acervo_completo(home)
    obra = por_obra(relatorio(home))["14430"]
    doc = parse_planalto(_principal("14430", 2022))
    leitura = concordancia.ler_haspart(json.loads(_cotejo_bytes("14430")),
                                       urn_esperada=json.loads(_cotejo_bytes("14430"))["legislationIdentifier"])
    esperado = Counter()
    for p in doc.provisions:
        try:
            texto, estado = p.current_text(), "vigente"
        except AmbiguousProvision:
            texto, estado = None, "ambiguo"
        except RevokedProvision:
            texto, estado = None, "revogado"
        r = concordancia.cotejar(p.path, estado, texto, leitura)
        esperado[(r.estado, r.nivel)] += 1
    c = obra["contagens"]["concorda"]
    assert c["literal"] == esperado[("concorda", "literal")]
    assert c["normalizado"] == esperado[("concorda", "normalizado")]
    assert c["sem_nivel"] == esperado[("concorda", None)]
    assert c["total"] == c["literal"] + c["normalizado"] + c["sem_nivel"]


def test_obra_sem_cotejo_e_sem_haspart_ficam_fora_dos_totais(home):
    conn = abrir(home)
    try:
        semear_principal(conn, "14195", 2021, home=home)
        semear_cotejo(conn, "14195", 2021, home=home)
        semear_principal(conn, "14430", 2022, home=home)  # sem cotejo
        sem = json.loads(_cotejo_bytes("14430"))
        sem.pop("hasPart")
        semear_cotejo(conn, "14430", 2022, home=home, corpo=json.dumps(sem).encode(), status="sem_haspart")
        conn.execute("INSERT INTO work(id, jurisdiction, authority, kind, number, year) "
                     "VALUES ('wx','br','federal','lei','1','2000')")
        conn.execute("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
                     "redirects_json, sha256, size) VALUES ('cx','planalto','u','u','2026-12-01T10:00:00+00:00',200,"
                     "'{}','[]','00',1)")
        conn.execute("INSERT INTO parsed_document(capture_id, profile, parser_version, work_id, model_json) "
                     "VALUES ('cx','planalto','1',?,?)", ("wx", "{}"))
        conn.commit()
    finally:
        conn.close()
    rel = relatorio(home)
    obras = por_obra(rel)
    assert obras["14430"]["status"] == "sem_haspart"
    assert "contagens" not in obras["14430"] and "divergentes" not in obras["14430"]
    assert obras["1"]["status"] == "sem_cotejo"
    assert "contagens" not in obras["1"]
    assert obras["14195"]["status"] == "ok"
    assert rel["totais"]["obras_comparadas"] == 1
    assert estados(rel["totais"]) == estados(obras["14195"])
    assert rel["totais"]["obras_fora"] == {"sem_cotejo": 1, "sem_haspart": 1}


def test_ultimo_cotejo_nao_ok_nao_vira_zero_divergencia(home):
    conn = abrir(home)
    try:
        semear_principal(conn, "14195", 2021, home=home)
        semear_cotejo(conn, "14195", 2021, home=home)
        semear_cotejo(conn, "14195", 2021, home=home, corpo=b"{}", status="resposta_inesperada",
                      obtido_em="2026-12-03T10:00:00+00:00")
    finally:
        conn.close()
    rel = relatorio(home)
    assert por_obra(rel)["14195"]["status"] == "resposta_inesperada"
    assert rel["totais"]["obras_comparadas"] == 0
    assert rel["status"] == "sem_cotejo_ok"


def test_acervo_sem_cotejo_sai_com_2(home, capsys):
    conn = abrir(home)
    try:
        semear_principal(conn, "14195", 2021, home=home)
    finally:
        conn.close()
    assert relatorio(home)["status"] == "sem_cotejo"
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(home), "acervo", "concordancia", "--json"])
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "sem_cotejo"


def test_duas_execucoes_json_identico(home, capsys):
    acervo_completo(home)
    saidas = []
    for _ in range(2):
        with pytest.raises(SystemExit) as exc:
            cli.main(["--home", str(home), "acervo", "concordancia", "--json"])
        assert exc.value.code == 0
        saidas.append(capsys.readouterr().out.encode())
    assert saidas[0] == saidas[1] and saidas[0]
    assert json.loads(saidas[0])["totais"]["obras_comparadas"] == 2


def _foto(home):
    """Fotografia só por arquivo (nome, tamanho, hash), sem abrir conexão: nada no diretório pode mudar,
    inclusive auxiliares -wal/-shm."""
    return sorted((str(p.relative_to(home)), p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
                  for p in home.rglob("*") if p.is_file())


def test_banco_e_blobs_identicos_antes_e_depois(home):
    acervo_completo(home)
    antes = _foto(home)
    relatorio(home)
    relatorio(home, obra=("lei", "14195", "2021"))
    assert _foto(home) == antes


def test_nao_cria_blobs_nem_banco_em_home_vazio(tmp_path):
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    rel = relatorio(vazio)
    assert rel["status"] == "banco_ausente"
    assert list(vazio.iterdir()) == []


def test_so_pontuacao_conta_em_diverge_texto_nunca_em_concorda(home):
    from freoa_verifica import concordancia
    from freoa_verifica.parsers.model import AmbiguousProvision, RevokedProvision

    doc = parse_planalto(_principal("14430", 2022))
    leitura = concordancia.ler_haspart(json.loads(_cotejo_bytes("14430")),
                                       urn_esperada=json.loads(_cotejo_bytes("14430"))["legislationIdentifier"])
    alvo = None
    for p in doc.provisions:
        try:
            texto = p.current_text()
        except (AmbiguousProvision, RevokedProvision):
            continue
        if concordancia.cotejar(p.path, "vigente", texto, leitura).estado == "concorda" and "revogado" not in texto:
            alvo = (p.path, texto)
            break
    assert alvo is not None

    def editar(modelo):
        for prov in modelo["provisions"]:
            if prov["path"] == alvo[0]:
                for red in prov["redactions"]:
                    if red["text"] == alvo[1]:
                        red["text"] = alvo[1] + ";"
                        return
        raise AssertionError("redação não encontrada")

    conn = abrir(home)
    try:
        semear_principal(conn, "14430", 2022, home=home, editar=editar)
        semear_cotejo(conn, "14430", 2022, home=home)
    finally:
        conn.close()
    o = por_obra(relatorio(home))["14430"]
    esperado = OBRAS["14430"][1]
    assert estados(o) == {**esperado, "concorda": esperado["concorda"] - 1,
                          "diverge_texto": esperado["diverge_texto"] + 1}
    assert o["contagens"]["so_pontuacao"] == 1
    assert [d for d in o["divergentes"] if d["so_pontuacao"]] == [
        {"caminho": alvo[0], "estado": "diverge_texto", "so_pontuacao": True,
         "id_fonte": next(d["id_fonte"] for d in o["divergentes"] if d["caminho"] == alvo[0])}]


def test_candidata_ao_vivo_nao_e_principal(home):
    conn = abrir(home)
    try:
        semear_principal(conn, "14195", 2021, home=home, candidato=1)
        semear_cotejo(conn, "14195", 2021, home=home)
    finally:
        conn.close()
    assert por_obra(relatorio(home))["14195"]["status"] == "sem_principal"


def test_filtro_obra(home):
    acervo_completo(home)
    rel = relatorio(home, obra=("lei", "14.430", "2022"))
    assert [o["numero"] for o in rel["obras"]] == ["14430"]
    assert rel["totais"]["obras_comparadas"] == 1


def test_nao_cria_auxiliares_wal_nem_shm(home):
    acervo_completo(home)
    antes = _foto(home)
    assert {n for n, _, _ in antes} >= {"verifica.sqlite3"}
    relatorio(home)
    depois = _foto(home)
    assert depois == antes
    assert not [n for n, _, _ in depois if n.endswith(("-wal", "-shm"))]


def test_banco_com_wal_vivo_le_o_wal_sem_tocar_no_diretorio(home):
    """Escritor ainda aberto com páginas só no WAL: o relatório as enxerga e não altera nenhum arquivo."""
    conn = abrir(home)
    try:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        semear_principal(conn, "14430", 2022, home=home)
        semear_cotejo(conn, "14430", 2022, home=home)
        assert (home / "verifica.sqlite3-wal").stat().st_size > 0
        antes = _foto(home)
        rel = relatorio(home)
        assert rel["status"] == "ok"
        assert por_obra(rel)["14430"]["status"] == "ok"
        assert _foto(home) == antes
    finally:
        conn.close()


def _corromper(home, numero, valor, *, historica=False):
    conn = abrir(home)
    try:
        if historica:
            conn.execute(
                "INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, "
                "redirects_json, sha256, size) VALUES ('antiga','planalto','https://x/p','https://x/p',"
                "'2026-11-01T10:00:00+00:00',200,'{}','[]',?,1)", ("0" * 64,))
            conn.execute(
                "INSERT INTO parsed_document(capture_id, profile, parser_version, work_id, model_json, "
                "candidato_ao_vivo) VALUES ('antiga','planalto','v',?,?,0)", (f"w{numero}", valor))
        else:
            conn.execute("UPDATE parsed_document SET model_json=? WHERE work_id=?", (valor, f"w{numero}"))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("valor", ["{", "[]", "null", "42", '{"provisions": 3}', '{"provisions": [1]}'])
@pytest.mark.parametrize("historica", [False, True])
def test_modelo_ilegivel_nao_derruba_as_demais_obras(home, valor, historica):
    acervo_completo(home)
    _corromper(home, "14195", valor, historica=historica)
    rel = relatorio(home)
    obras = por_obra(rel)
    assert obras["14195"]["status"] == "principal_ilegivel"
    assert "contagens" not in obras["14195"]
    assert obras["14430"]["status"] == "ok"
    assert rel["status"] == "ok"
    assert rel["totais"]["obras_fora"] == {"principal_ilegivel": 1}
    assert rel["totais"]["obras_comparadas"] == 1


def test_cotejo_com_forma_inesperada_nao_derruba_o_relatorio(home):
    acervo_completo(home)
    conn = abrir(home)
    try:
        semear_cotejo(conn, "14195", 2021, home=home, corpo=b"[]", obtido_em="2026-12-05T10:00:00+00:00")
    finally:
        conn.close()
    obras = por_obra(relatorio(home))
    assert obras["14195"]["status"] == "cotejo_ilegivel"
    assert obras["14430"]["status"] == "ok"


@pytest.mark.parametrize("texto,veto", [
    (42, False), ([], False), ({}, False), (True, False), (1.5, False),
    (42, True), ([42], True),
])
def test_modelo_desserializavel_ilegivel_na_comparacao_isola_obra(home, texto, veto):
    """Corrupcao sintetica em memoria; fixtures reais permanecem intactas."""
    from freoa_verifica import concordancia, cotejo_relatorio
    from freoa_verifica.parsers.model import document_from_dict

    acervo_completo(home)
    intacta = por_obra(relatorio(home))["14430"]
    modelo = asdict(parse_planalto(_principal("14195", 2021)))
    prov = next(p for p in modelo["provisions"] if p["path"] == "art4.par3")
    red = next(r for r in reversed(prov["redactions"])
               if not r["struck"] and not r["superseded_without_strike"])
    red["text"] = texto
    if veto:
        red["annotations"].append({"kind": "veto", "raw": "(VETADO)"})
    # Prova de que a falha nasce no consumo, nao na desserializacao do modelo.
    doc = document_from_dict(modelo)
    payload = json.loads(_cotejo_bytes("14195"))
    leitura = concordancia.ler_haspart(payload, urn_esperada=payload["legislationIdentifier"])
    with pytest.raises((ValueError, TypeError, AttributeError)):
        cotejo_relatorio._comparar(doc, leitura)
    _corromper(home, "14195", json.dumps(modelo, ensure_ascii=False))
    antes = _foto(home)
    rel = relatorio(home)
    obras = por_obra(rel)
    assert obras["14195"]["status"] == "principal_ilegivel"
    assert not {"contagens", "dispositivos", "divergentes", "excluidos"} & obras["14195"].keys()
    assert obras["14430"] == intacta
    assert rel["status"] == "ok"
    assert rel["totais"]["obras_fora"] == {"principal_ilegivel": 1}
    assert rel["totais"]["obras_comparadas"] == 1
    for campo in ("contagens", "dispositivos", "excluidos"):
        assert rel["totais"][campo] == intacta[campo]
    assert relatorio(home) == rel
    assert _foto(home) == antes
