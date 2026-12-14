"""Unicidade do julgado (decisão 0112). Reprodução de Estevão sobre e8de10e: identificador com
mais de um julgado confirmado por um registro local arbitrário, e classe composta do STJ lida como a classe-base.

Invariante esperado depois da correção: a unicidade do processo só se afirma com prova positiva (confirmação direta
pelo identificador que liste todos os julgados, registrada com data). Sem ela, a citação de processo SEM DATA vai à
fonte, pela CHAVE do processo; offline responde `unknown`, com os julgados locais como material, e nenhuma evidência de
um julgado específico sustenta a identidade. Citação DATADA continua presa ao julgado certo.

Tribunais: CVM (PAS com dois julgados), STJ (conector REAL com índice FTS sintético; `resolve` real devolve None quando
o índice tem mais de um documento para classe+número) e TCU (número e ano iguais, colegiados distintos).
Números sintéticos; nenhum dado real.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3

import pytest

from freoa_verifica.connectors.base import Candidate, CandidateList, ParsedDecision, Unavailable
from freoa_verifica.service import Verifica
from freoa_verifica.transport import Response

QUANDO = "2026-12-12T00:00:00+00:00"
# Campo (em `identity`) com os julgados locais como material: lista de dicts com `official_id` e `url`.
CAMPOS_MATERIAL = ("julgados_locais",)
CHAVES_DO_ITEM = ("official_id", "url", "id")
# Campo (em cada evidência) com a prova de unicidade, registrada com data.
CAMPOS_PROVA_UNICIDADE = ("prova_unicidade",)
MAIS_DE_UM = "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO"
CONFIRMADA = "DECISAO_CONFIRMADA_NA_CAPTURA"
POLITICAS = ["sem_conteudo", "completo"]


# ----------------------------------------------------------------------------------------------- fontes sintéticas
class _Fonte:
    """Fonte sintética (CVM/TCU) com julgados d1 (2020-01-01) e d2 (2020-01-02) do mesmo identificador."""
    id = authority = parse_court = classe = processo = host = ""
    organs = (None, None)
    hosts = frozenset()
    falha_em = None
    resolve_devolve_none = False

    def __init__(self, ns=(1, 2)):
        self.ns = ns
        self.consultas: list[tuple[str, object]] = []

    def _resp(self, n):
        corpo = f"julgado {n} do processo {self.processo}".encode()
        url = f"https://{self.host}/decisoes/2020/2020010{n}_D{n}.html"
        return Response(url, url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), QUANDO, [], "text/html")

    def search(self, q, limite=10, **filtros):
        self.consultas.append(("search", q))
        itens = [Candidate(self.id, f"d{n}", f"julgado {n}", self._resp(n).url, metadata={}) for n in self.ns][:limite]
        return CandidateList(itens, total=len(self.ns), total_exato=True)  # total declarado, como o portal da CVM

    def resolve(self, chave):
        self.consultas.append(("resolve", chave))
        return None  # sem escolher entre colegiados (identificador ambíguo na fonte)

    def fetch(self, cand):
        self.consultas.append(("fetch", cand.key))
        if cand.key == self.falha_em:
            raise Unavailable("http_404")
        return self._resp(int(cand.key[1:]))

    def parse(self, resp):
        n = int(resp.body.split()[1].decode())
        return ParsedDecision(self.id, "acordao", self.parse_court, f"d{n}", ementa=f"ementa {n}", text=f"ementa {n}",
                              judgment_date=f"2020-01-0{n}", class_name=self.classe, organ=self.organs[n - 1],
                              metadata={"processo": self.processo, "numeroAcordao": self.processo})


class _Cvm(_Fonte):
    id = "cvm_colegiado"
    authority = parse_court = "CVM"
    classe = "PAS"
    processo = "RJ2020/1234"
    host = "conteudo.cvm.gov.br"
    hosts = frozenset({host})


class _Tcu(_Fonte):
    id = "tcu"
    authority = parse_court = "TCU"
    classe = "Acordao"
    processo = "123"
    host = "pesquisa.apps.tcu.gov.br"
    hosts = frozenset({host})
    organs = ("Plenário", "1ª Câmara")


# ------------------------------------------------------------------------------------------- STJ: conector REAL
def _item_stj(doc_id, classe, numero, dia, orgao="Primeira Turma"):
    return {"id": doc_id, "numeroRegistro": f"2020000{doc_id[-1] if doc_id[-1].isdigit() else 9}", "siglaClasse": classe,
            "numeroProcesso": numero, "siglaUF": "SP", "ementa": f"ementa {doc_id}", "decisao": f"ementa {doc_id}",
            "dataDecisao": f"202001{dia:02d}", "nomeOrgaoJulgador": orgao, "tipoDeDecisao": "acordao"}


def _indice_stj(svc, itens):
    caminho = svc.home / "stj_fts.sqlite"
    con = sqlite3.connect(caminho)
    con.execute("CREATE VIRTUAL TABLE fts_stj USING fts5(key UNINDEXED,title,ementa,organ,rapporteur,decision_date,"
                "class_name,payload UNINDEXED)")
    for it in itens:
        con.execute("INSERT INTO fts_stj(key,title,ementa,organ,decision_date,class_name,payload) VALUES (?,?,?,?,?,?,?)",
                    (it["id"], f"{it['siglaClasse']} {it['numeroProcesso']}", it["ementa"], it["nomeOrgaoJulgador"],
                     it["dataDecisao"], it["siglaClasse"], json.dumps(it)))
    con.commit()
    con.close()


def _carregar_stj(svc, con, *ids):
    """Povoamento pelo índice (o conector real não faz busca textual ao vivo): resolve pela chave do documento."""
    for i in ids:
        cand = con.resolve({"key": i})
        assert cand is not None and svc._index_candidate_juris(con, cand)["capture_id"]


def _gravar_consultas(monkeypatch, con):
    con.consultas = []
    for nome in ("search", "resolve", "fetch"):
        orig = getattr(con, nome)

        def envolto(arg, *a, _n=nome, _o=orig, **k):
            con.consultas.append((_n, arg if _n != "fetch" else arg.key))
            return _o(arg, *a, **k)
        monkeypatch.setattr(con, nome, envolto)


STJ_PADRAO = [_item_stj("doc-1", "REsp", "1234567", 1), _item_stj("doc-2", "REsp", "1234567", 2)]


# ---------------------------------------------------------------------------------------------------- especificações
# `chave_ok`: a consulta à fonte tem de levar o identificador do processo.
SPECS = {
    "cvm": dict(court="CVM", classe="PAS", numero="RJ2020/1234", oid="d1", url="https://conteudo.cvm.gov.br/decisoes/2020/20200101_D1.html", orgao=None,
                citacao="PAS CVM RJ2020/1234", tribunal="CVM", chave_ok=lambda c: c == ("search", "RJ2020/1234")),
    "tcu": dict(court="TCU", classe="Acordao", numero="123", oid="d1", url="https://pesquisa.apps.tcu.gov.br/decisoes/2020/20200101_D1.html", orgao="Plenário",
                citacao="Acórdão 123/2020", tribunal="TCU", chave_ok=lambda c: c == ("resolve", "123/2020")),
    "stj": dict(court="STJ", classe="REsp", numero="1234567", oid="doc-1", url="local://stj/doc-1", orgao="Primeira Turma",
                citacao="REsp 1234567/SP, do STJ", tribunal="STJ",
                chave_ok=lambda c: c[0] == "resolve" and isinstance(c[1], dict) and c[1].get("numero") == "1234567"
                and c[1].get("classe") == "REsp"),
}


def _cvm_url(n):
    return f"https://conteudo.cvm.gov.br/decisoes/2020/2020010{n}_D{n}.html"


def _montar(tmp_path, monkeypatch, politica, tribunal, *, ns=(1, 2), itens_stj=None):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setenv("FV_REGISTRO", politica)
    svc = Verifica(tmp_path)
    if tribunal == "stj":
        _indice_stj(svc, itens_stj or STJ_PADRAO)
        con = svc._get("stj")  # conector REAL
    else:
        con = {"cvm": _Cvm, "tcu": _Tcu}[tribunal](ns)
        monkeypatch.setattr(svc, "_get", lambda nome: con)
    return svc, con


def _linhas(svc, court):
    return svc.conn.execute("SELECT * FROM decision WHERE court=? ORDER BY official_id", (court,)).fetchall()


def _povoar_parcial(svc, con, spec, gatilho, monkeypatch):
    """Deixa no acervo local UM só dos dois julgados, pelo caminho de cada gatilho, e afirma o registro."""
    if spec["court"] == "STJ":  # povoamento parcial pelo índice
        _carregar_stj(svc, con, "doc-1")
    elif gatilho == "limite_1":
        svc.pesquisar_jurisprudencia("ementa", tribunais=[spec["tribunal"]], limite=1)
    elif gatilho == "segundo_candidato_unavailable":
        con.falha_em = "d2"
        r = svc.pesquisar_jurisprudencia("ementa", tribunais=[spec["tribunal"]], limite=10)
        assert r["fontes"][con.id]["status"] == "unavailable"
        con.falha_em = None
    else:  # semente (só a CVM tem sincronização exercitável com conector sintético)
        import freoa_verifica.semente as semente
        monkeypatch.setattr(semente.time, "sleep", lambda _s: None)
        svc.sincronizar([con.id], semente=True, max_itens=1)
    _afirma_precondicao(svc, spec)


def _afirma_precondicao(svc, spec):
    linhas = _linhas(svc, spec["court"])
    assert len(linhas) == 1, f"pré-condição: um só registro local, havia {len(linhas)}"
    r = linhas[0]
    assert (r["class"], r["number"], r["official_id"], r["judgment_date"], r["identity_status"]) == (
        spec["classe"], spec["numero"], spec["oid"], "2020-01-01", "confirmed"), dict(r)
    if spec["orgao"]:
        assert r["organ"] == spec["orgao"]


def _urls(ident):
    return [e.get("url") for e in ident.get("evidence") or [] if isinstance(e, dict)]


def _tripla_local(svc, spec, oid=None):
    """(capture_id, sha256 da captura, url) do julgado local `oid`: a evidência que o defeito anexaria."""
    r = svc.conn.execute(
        "SELECT c.id AS capture_id, c.sha256 AS sha256, c.url AS url FROM decision d "
        "JOIN decision_document dd ON dd.decision_id=d.id JOIN capture c ON c.id=dd.capture_id "
        "WHERE d.court=? AND d.official_id=? LIMIT 1", (spec["court"], oid or spec["oid"])).fetchone()
    return dict(r) if r else None


def _confere_registro(svc, resp, ident, spec=None):
    """`obter_registro` nas duas políticas: o recibo grava a mesma identidade que a resposta, íntegro. Com `spec`,
    fornece a tripla do julgado local arbitrário: se a identidade não é `verified`, o recibo não pode se comprometer
    com ela (em `sem_conteudo` `evidencias` é sempre None; só a conferência da tripla mostra o compromisso)."""
    tripla = _tripla_local(svc, spec) if spec else None
    reg = svc.obter_registro(resp["run_id"], [tripla] if tripla else None)
    assert reg["integridade"]["confere"] is True, reg["integridade"]
    gravada = reg["estado"]["identity"]
    assert (gravada["status"], gravada["reason_code"]) == (ident["status"], ident["reason_code"])
    if ident["status"] != "verified":
        urls = [e.get("url") for e in reg["evidencias"] or [] if isinstance(e, dict)]
        assert not urls, f"recibo guarda evidência de julgado específico para identidade não verificada: {urls}"
        if tripla:
            assert reg["confere_evidencias"] == [{"capture_id": tripla["capture_id"], "confere": False}], (
                f"o recibo se compromete com a evidência do julgado arbitrário: {reg['confere_evidencias']}")
    return reg


GATILHOS_CVM = ["limite_1", "segundo_candidato_unavailable", "semente_max_itens_1"]
COMBINACOES = ([("cvm", g) for g in GATILHOS_CVM] + [("tcu", "limite_1"), ("tcu", "segundo_candidato_unavailable"),
                                                       ("stj", "indice_parcial")])
IDS = [f"{t}-{g}" for t, g in COMBINACOES]


# ============================================================================================ defeito: online
@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("tribunal,gatilho", COMBINACOES, ids=IDS)
def test_defeito_online_sem_prova_de_unicidade_vai_a_fonte_pela_chave_e_nao_confirma_um_julgado_arbitrario(
        tmp_path, monkeypatch, politica, tribunal, gatilho):
    spec = SPECS[tribunal]
    svc, con = _montar(tmp_path, monkeypatch, politica, tribunal)
    with svc:
        _povoar_parcial(svc, con, spec, gatilho, monkeypatch)
        if tribunal == "stj":
            _gravar_consultas(monkeypatch, con)
        antes = len(con.consultas)
        r = svc.verificar_citacao(spec["citacao"])
        ident = r["identity"]
        novas = con.consultas[antes:]
        assert any(spec["chave_ok"](c) for c in novas), (
            f"a fonte não foi consultada pela chave do processo; consultas novas: {novas}")
        assert ident["reason_code"] != CONFIRMADA, f"um único registro local bastou para confirmar o processo: {ident}"
        urls = set(_urls(ident))
        if tribunal == "cvm":  # a fonte sintética fornece os DOIS julgados: confirmação múltipla com as duas evidências
            assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
            assert urls == {_cvm_url(1), _cvm_url(2)}, f"evidências esperadas de D1 e D2; vieram {urls}"
        if tribunal == "stj":  # o índice (a fonte do STJ) lista os dois: ambos entram, com as duas evidências
            assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
            assert urls == {"local://stj/doc-1", "local://stj/doc-2"}, urls
        assert not (ident["status"] == "verified" and len(urls) == 1), (
            f"verified sustentado pela evidência de um só julgado ({urls}) com 2 julgados na fonte: {ident}")
        if tribunal == "tcu":  # a fonte sintética não resolve o identificador (None) e falta prova
            assert ident["status"] == "unknown", ident
        _confere_registro(svc, r, ident, spec)


# =========================================================================================== defeito: offline
def _material(ident, esperado_oid, esperado_url):
    campo = next((c for c in CAMPOS_MATERIAL if ident.get(c)), None)
    assert campo, f"julgados locais não aparecem como material (campos tentados: {CAMPOS_MATERIAL}); identity={ident}"
    lista = ident[campo]
    assert isinstance(lista, list), f"material em `{campo}` deve ser lista; veio {type(lista).__name__}"

    def ids(item):
        if isinstance(item, str):
            return {item}
        return {item[k] for k in CHAVES_DO_ITEM if isinstance(item, dict) and isinstance(item.get(k), str)}
    achados = [it for it in lista if esperado_oid in ids(it) or esperado_url in ids(it)]  # igualdade exata
    assert len(achados) == 1 and len(lista) == 1, f"esperado exatamente o julgado local {esperado_oid}; material={lista}"


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("com_trecho", [False, True], ids=["sem_trecho", "com_trecho"])
@pytest.mark.parametrize("tribunal,gatilho", COMBINACOES, ids=IDS)
def test_defeito_offline_identidade_unknown_sem_evidencia_sem_consulta_e_com_material(
        tmp_path, monkeypatch, politica, tribunal, gatilho, com_trecho):
    spec = SPECS[tribunal]
    svc, con = _montar(tmp_path, monkeypatch, politica, tribunal)
    with svc:
        _povoar_parcial(svc, con, spec, gatilho, monkeypatch)
        if tribunal == "stj":
            _gravar_consultas(monkeypatch, con)
        antes = len(con.consultas)
        monkeypatch.setenv("FV_OFFLINE", "1")
        r = (svc.verificar_citacao(spec["citacao"], trecho="ementa 2") if com_trecho
             else svc.verificar_citacao(spec["citacao"]))
        ident = r["identity"]
        assert con.consultas[antes:] == [], f"offline não pode consultar a fonte: {con.consultas[antes:]}"
        assert ident["status"] != "verified" and ident["reason_code"] != CONFIRMADA, (
            f"offline, o registro local único foi tomado como prova de unicidade: {ident}")
        assert ident["status"] == "unknown", ident
        assert not ident.get("evidence"), f"evidência de um julgado específico anexada à identidade: {ident['evidence']}"
        if com_trecho:
            assert not (r["text"].get("evidence") or []) and r["text"].get("status") not in ("verified", "found"), r["text"]
        _material(ident, spec["oid"], spec["url"])
        _confere_registro(svc, r, ident, spec)


# ================================================================================================= controles CVM
@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_confirmacao_direta_em_acervo_vazio_responde_mais_de_um_registro(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "cvm")
    with svc:
        assert _linhas(svc, "CVM") == []
        r = svc.verificar_citacao(SPECS["cvm"]["citacao"])
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM)
        assert len(_linhas(svc, "CVM")) == 2
        _confere_registro(svc, r, ident)
        # sanidade do mecanismo: a tripla do julgado realmente anexado confere no recibo (a de D1 é a do `rows[0]`)
        tripla = _tripla_local(svc, SPECS["cvm"])
        assert svc.obter_registro(r["run_id"], [tripla])["confere_evidencias"] == [
            {"capture_id": tripla["capture_id"], "confere": True}]


@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_confirmacao_multipla_nao_ancora_so_na_evidencia_de_rows0(tmp_path, monkeypatch, politica):
    # Asserção PRÓPRIA (pode falhar hoje): verified por vários registros não pode sustentar a identidade só com o
    # primeiro julgado (`rows[0]`, service.py:3415-3430); ou cobre os dois julgados ou não anexa evidência de um só.
    svc, con = _montar(tmp_path, monkeypatch, politica, "cvm")
    with svc:
        ident = svc.verificar_citacao(SPECS["cvm"]["citacao"])["identity"]
        assert ident["reason_code"] == MAIS_DE_UM
        urls = set(_urls(ident))
        assert len(urls) != 1, f"confirmação múltipla ancorada na evidência de um só julgado: {urls}"


@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_positivo_unicidade_comprovada_pela_fonte_continua_verified_sem_data(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "cvm", ns=(1,))  # a fonte lista UM só julgado
    with svc:
        for _ in range(2):  # 1ª: confirmação direta; 2ª: já registrado localmente
            r = svc.verificar_citacao(SPECS["cvm"]["citacao"])
            ident = r["identity"]
            assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
            assert _urls(ident) and all("_D1.html" in u for u in _urls(ident))
            _confere_registro(svc, r, ident)
        assert len(_linhas(svc, "CVM")) == 1


DATAS_DE_JULGAMENTO = {"2020-01-01", "2020-01-02"}  # não valem como data da prova


def _prova_com_data(ident):
    """A data só vale DENTRO do campo da prova (`CAMPOS_PROVA_UNICIDADE`), e não pode ser data de julgamento."""
    candidatos = [ident] + [e for e in ident.get("evidence") or [] if isinstance(e, dict)]
    for obj in candidatos:
        for campo in CAMPOS_PROVA_UNICIDADE:
            v = obj.get(campo)
            textos = list(v.values()) if isinstance(v, dict) else [v]
            datas = {d for t in textos if isinstance(t, str) for d in re.findall(r"\d{4}-\d{2}-\d{2}", t)}
            if datas - DATAS_DE_JULGAMENTO:
                return campo
    return None


@pytest.mark.parametrize("politica", POLITICAS)
def test_correcao_anunciada_prova_de_unicidade_fica_registrada_com_data(tmp_path, monkeypatch, politica):
    # Só passa com a correção anunciada (a prova positiva, registrada com data); hoje falha por não existir o campo.
    svc, con = _montar(tmp_path, monkeypatch, politica, "cvm", ns=(1,))
    with svc:
        for _ in range(2):
            ident = svc.verificar_citacao(SPECS["cvm"]["citacao"])["identity"]
            assert ident["status"] == "verified", ident
            assert _prova_com_data(ident), (
                f"prova de unicidade sem data registrada (campos tentados: {CAMPOS_PROVA_UNICIDADE}); identity={ident}")


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("tribunal,gatilho", COMBINACOES, ids=IDS)
@pytest.mark.parametrize("dia", [1, 2])
def test_controle_citacao_datada_continua_verified_presa_ao_julgado_certo(
        tmp_path, monkeypatch, politica, tribunal, gatilho, dia):
    spec = SPECS[tribunal]
    svc, con = _montar(tmp_path, monkeypatch, politica, tribunal)
    with svc:
        if tribunal == "stj":  # o `resolve` real não recebe data: carregar os dois julgados antes
            _carregar_stj(svc, con, "doc-1", "doc-2")
            sufixo = f"local://stj/doc-{dia}"
        elif tribunal == "tcu":  # idem: o `resolve` do TCU não recebe data nem colegiado
            svc.pesquisar_jurisprudencia("ementa", tribunais=["TCU"], limite=10)
            sufixo = f"_D{dia}.html"
        else:
            _povoar_parcial(svc, con, spec, gatilho, monkeypatch)
            sufixo = f"_D{dia}.html"
        r = svc.verificar_texto(f"Conforme o {spec['citacao']}, j. 0{dia}/01/2020, o colegiado decidiu.")
        item = r["citacoes"][0]
        ident = item["identity"] if "identity" in item else item["resultado"]["identity"]
        assert ident["status"] == "verified", ident
        assert ident["reason_code"] == CONFIRMADA, ident
        urls = _urls(ident)
        assert urls and all(sufixo in u for u in urls), urls


# ==================================================================================== STJ: classes e embargos
def _stj_com(tmp_path, monkeypatch, politica, itens, carregar):
    svc, con = _montar(tmp_path, monkeypatch, politica, "stj", itens_stj=itens)
    _carregar_stj(svc, con, *carregar)
    return svc, con


@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_stj_a_citacao_resp_sem_data_fica_presa_ao_acordao_e_nao_aos_embargos(tmp_path, monkeypatch, politica):
    # (a) `REsp N` e `EDcl no REsp N` no acervo: os embargos não criam ambiguidade para a citação do REsp.
    itens = [_item_stj("ac-1", "REsp", "1234567", 1), _item_stj("ed-1", "EDcl no REsp", "1234567", 2)]
    svc, con = _stj_com(tmp_path, monkeypatch, politica, itens, ["ac-1", "ed-1"])
    with svc:
        r = svc.verificar_citacao("REsp 1234567/SP, do STJ")
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
        assert _urls(ident) and all(u == "local://stj/ac-1" for u in _urls(ident)), _urls(ident)
        _confere_registro(svc, r, ident)


CLASSES_COMPOSTAS = [("EDcl no REsp", "REsp", "1234567"), ("AgInt nos EDcl no REsp", "REsp", "1234567"),
                     ("AgRg no AREsp", "AREsp", "7654321"), ("AgInt no REsp", "REsp", "1234567")]


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("classe_citada,classe_base,numero", CLASSES_COMPOSTAS, ids=[c[0] for c in CLASSES_COMPOSTAS])
@pytest.mark.parametrize("estado", ["so_acordao_local", "acordao_e_decisao_composta_locais"])
def test_defeito_stj_citacao_de_classe_composta_nao_e_confirmada_contra_o_acordao_principal(
        tmp_path, monkeypatch, politica, classe_citada, classe_base, numero, estado):
    # (b) a extração lê `EDcl no REsp N` como `REsp N` (citation.py:709-711); o esperado é conferir contra o registro da
    # classe composta ou não sair `verified` com o acórdão principal.
    itens = [_item_stj("ac-1", classe_base, numero, 1), _item_stj("ed-1", classe_citada, numero, 2)]
    carregar = ["ac-1"] if estado == "so_acordao_local" else ["ac-1", "ed-1"]
    svc, con = _stj_com(tmp_path, monkeypatch, politica, itens, carregar)
    with svc:
        assert _classe_extraida(classe_citada, numero) == classe_citada, (
            f"classe extraída `{_classe_extraida(classe_citada, numero)}` em vez de `{classe_citada}`")
        r = svc.verificar_citacao(f"{classe_citada} {numero}/SP, do STJ")
        ident = r["identity"]
        assert ident["status"] == "verified", f"`{classe_citada}` tem correspondência única e não foi confirmada: {ident}"
        assert set(_urls(ident)) == {"local://stj/ed-1"}, (
            f"`{classe_citada}` confirmada contra o acórdão do {classe_base}: {ident}")
        _confere_registro(svc, r, ident)


@pytest.mark.parametrize("politica", POLITICAS)
def test_stj_registros_com_mesma_classe_numero_data_e_orgao_nao_sao_deduplicados(tmp_path, monkeypatch, politica):
    # Deduplicação por classe, número, data e órgão rejeitada (decisão 0112, item 7): no mesmo dia e na mesma turma pode
    # haver monocrática e acórdão. Os dois registros seguem como confirmação múltipla, com as duas evidências.
    itens = [_item_stj("dup-1", "REsp", "1234567", 1), _item_stj("dup-2", "REsp", "1234567", 1)]
    svc, con = _stj_com(tmp_path, monkeypatch, politica, itens, ["dup-1", "dup-2"])
    with svc:
        r = svc.verificar_citacao("REsp 1234567/SP, do STJ")
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert set(_urls(ident)) == {"local://stj/dup-1", "local://stj/dup-2"}, _urls(ident)
        _confere_registro(svc, r, ident)


# ====================================================================================================== TCU
@pytest.mark.parametrize("politica", POLITICAS)
def test_tcu_com_orgao_explicito_desambigua_e_fica_presa_ao_colegiado(tmp_path, monkeypatch, politica):
    # Decisão 0112, item 1: número, ano e colegiado individualizam o acórdão do TCU; a confirmação local basta.
    svc, con = _montar(tmp_path, monkeypatch, politica, "tcu")
    with svc:
        svc.pesquisar_jurisprudencia("ementa", tribunais=["TCU"], limite=10)
        assert len(_linhas(svc, "TCU")) == 2
        for citacao, sufixo in (("Acórdão 123/2020 - Plenário", "_D1.html"), ("Acórdão 123/2020 - 1ª Câmara", "_D2.html")):
            r = svc.verificar_citacao(citacao)
            ident = r["identity"]
            assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), (citacao, ident)
            assert _urls(ident) and all(sufixo in u for u in _urls(ident)), (citacao, _urls(ident))
            _confere_registro(svc, r, ident)


# ================================================================================ STJ: cadeias de embargos
# O STJ grava cada nível com a cadeia completa na classe; o leitor de citações hoje fica com o fim da cadeia.
CADEIAS = {
    "resp": ("REsp", "1234567", ["EDcl no REsp", "EDcl nos EDcl no REsp", "EDcl nos EDcl nos EDcl no REsp"]),
    "resp_agint_re": ("REsp", "1234567", ["EDcl no REsp", "EDcl nos EDcl no REsp",
                                          "AgInt no RE nos EDcl nos EDcl no REsp"]),
    "aresp_agint": ("AREsp", "7654321", ["AgInt no AREsp", "EDcl no AgInt no AREsp", "EDcl nos EDcl no AgInt no AREsp",
                                         "EDcl nos EDcl nos EDcl no AgInt no AREsp"]),
    "aresp_agrg": ("AREsp", "7654321", ["AgRg no AREsp", "EDcl no AgRg no AREsp", "EDcl nos EDcl no AgRg no AREsp"]),
}
# O leitor não reconhece a classe `AR` (citation.py:710-712): a citação nem é extraída. Testes próprios, mais abaixo.
CADEIA_AR = ("AR", "123", ["EDcl na AR", "EDcl nos EDcl na AR", "EDcl nos EDcl nos EDcl na AR",
                           "EDcl nos EDcl nos EDcl nos EDcl na AR"])


def _itens_cadeia(base, numero, niveis):
    itens = [_item_stj("n-0", base, numero, 1)]
    itens += [_item_stj(f"n-{i}", nivel, numero, 1 + i) for i, nivel in enumerate(niveis, 1)]
    return itens


def _carregar_cadeia(tmp_path, monkeypatch, politica, cadeia, so_base):
    base, numero, niveis = CADEIAS[cadeia]
    itens = _itens_cadeia(base, numero, niveis)
    ids = ["n-0"] if so_base else [i["id"] for i in itens]
    svc, con = _stj_com(tmp_path, monkeypatch, politica, itens, ids)
    return svc, base, numero, niveis


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("cadeia", list(CADEIAS))
def test_controle_stj_cadeia_a_citacao_da_base_fica_presa_a_base(tmp_path, monkeypatch, politica, cadeia):
    svc, base, numero, _ = _carregar_cadeia(tmp_path, monkeypatch, politica, cadeia, so_base=False)
    with svc:
        r = svc.verificar_citacao(f"{base} {numero}/SP, do STJ")
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
        assert set(_urls(ident)) == {"local://stj/n-0"}, _urls(ident)


def _classe_extraida(citada, numero, uf="SP"):
    from freoa_verifica.citation import parse_one
    cite = parse_one(f"{citada} {numero}/{uf}, do STJ")
    return cite.decision.class_ if cite is not None and cite.decision is not None else None


def _sem_preposicao(classe):
    """Compara a cadeia sem depender de no/nos/na/nas."""
    return " ".join("no" if t.lower() in {"no", "nos", "na", "nas"} else t.lower() for t in (classe or "").split())


def _casos_nivel():
    return [(c, i) for c, (_, _, niv) in CADEIAS.items() for i in range(len(niv))]


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("estado", ["todos_os_niveis_locais", "so_acordao_local"])
@pytest.mark.parametrize("cadeia,i", _casos_nivel(), ids=[f"{c}-{i}" for c, i in _casos_nivel()])
def test_defeito_stj_cadeia_cada_nivel_fica_preso_ao_proprio_nivel(tmp_path, monkeypatch, politica, estado, cadeia, i):
    # (a)/(b) a citação de um nível só pode sair `verified` contra o PRÓPRIO registro (nem a base, nem o vizinho).
    svc, base, numero, niveis = _carregar_cadeia(tmp_path, monkeypatch, politica, cadeia, estado == "so_acordao_local")
    with svc:
        # a leitura tem de preservar a classe completa (hoje fica com o fim da cadeia)
        assert _classe_extraida(niveis[i], numero) == niveis[i], (
            f"classe extraída `{_classe_extraida(niveis[i], numero)}` em vez de `{niveis[i]}`")
        r = svc.verificar_citacao(f"{niveis[i]} {numero}/SP, do STJ")
        ident = r["identity"]
        # o acervo (ou o índice) tem correspondência ÚNICA para a classe completa: confirmação positiva, no próprio nível
        assert ident["status"] == "verified", f"`{niveis[i]}` tem correspondência única e não foi confirmada: {ident}"
        assert set(_urls(ident)) == {f"local://stj/n-{i + 1}"}, (
            f"`{niveis[i]}` confirmada contra outro registro ({_urls(ident)}): {ident}")
        _confere_registro(svc, r, ident)


@pytest.mark.parametrize("politica", POLITICAS)
def test_stj_cadeia_compara_sem_depender_de_no_nos_na_nas(tmp_path, monkeypatch, politica):
    # (c) decisão 0112, item 5: `EDcl no EDcl no REsp N` (com `no` no lugar de `nos`) deve casar com o registro
    # `EDcl nos EDcl no REsp`, comparando a cadeia sem depender de no/nos/na/nas.
    svc, base, numero, niveis = _carregar_cadeia(tmp_path, monkeypatch, politica, "resp", so_base=False)
    with svc:
        assert _sem_preposicao(_classe_extraida("EDcl no EDcl no REsp", numero)) == _sem_preposicao(niveis[1])
        ident = svc.verificar_citacao(f"EDcl no EDcl no REsp {numero}/SP, do STJ")["identity"]
        assert ident["status"] == "verified", ident
        assert set(_urls(ident)) == {"local://stj/n-2"}, _urls(ident)


CLASSES_IGUAIS = ["AgInt no AREsp", "EDcl no AgInt nos EDcl no AREsp"]


def _dois_com_a_mesma_classe(tmp_path, monkeypatch, politica, classe):
    itens = [_item_stj("m-1", classe, "7654321", 1), _item_stj("m-2", classe, "7654321", 2)]
    return _stj_com(tmp_path, monkeypatch, politica, itens, ["m-1", "m-2"])


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("classe", CLASSES_IGUAIS)
def test_defeito_stj_mesma_classe_em_datas_diferentes_sem_data_nao_confirma_um_deles(tmp_path, monkeypatch, politica, classe):
    # (d) o STJ às vezes não acrescenta o nível ao nome da classe: dois julgamentos com a mesma classe e datas distintas.
    # ATENÇÃO: sem a asserção da classe extraída, `EDcl no AgInt nos EDcl no AREsp` passaria hoje só porque a leitura
    # trunca a classe para `AREsp` e a citação fica `unknown` (nada a ver com a ambiguidade). Ela é exigida abaixo.
    svc, con = _dois_com_a_mesma_classe(tmp_path, monkeypatch, politica, classe)
    with svc:
        assert _classe_extraida(classe, "7654321") == classe, (
            f"classe extraída `{_classe_extraida(classe, '7654321')}` em vez de `{classe}`")
        ident = svc.verificar_citacao(f"{classe} 7654321/SP, do STJ")["identity"]
        assert not (ident["status"] == "verified" and len(set(_urls(ident))) == 1), (
            f"verified sustentado pela evidência de um só dos dois julgamentos: {ident}")


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("classe", CLASSES_IGUAIS)
@pytest.mark.parametrize("dia", [1, 2])
def test_stj_mesma_classe_em_datas_diferentes_com_data_fica_presa_ao_do_dia(tmp_path, monkeypatch, politica, classe, dia):
    svc, con = _dois_com_a_mesma_classe(tmp_path, monkeypatch, politica, classe)
    with svc:
        r = svc.verificar_texto(f"Conforme o {classe} 7654321/SP, do STJ, j. 0{dia}/01/2020, a turma decidiu.")
        item = r["citacoes"][0]
        ident = item["identity"] if "identity" in item else item["resultado"]["identity"]
        assert ident["status"] == "verified", ident
        assert set(_urls(ident)) == {f"local://stj/m-{dia}"}, _urls(ident)


@pytest.mark.parametrize("politica", POLITICAS)
@pytest.mark.parametrize("i", [-1, 0, 3], ids=["base", "nivel1", "nivel4"])
def test_defeito_stj_classe_ar_e_cadeias_de_ar_sao_reconhecidas_e_ficam_presas_ao_proprio_registro(
        tmp_path, monkeypatch, politica, i):
    # Defeito do leitor (hoje `AR` não é classe reconhecida): a citação de uma ação rescisória e de suas cadeias de
    # embargos nem chega à conferência. Esperado: `verified` presa ao próprio registro.
    base, numero, niveis = CADEIA_AR
    itens = _itens_cadeia(base, numero, niveis)
    svc, con = _stj_com(tmp_path, monkeypatch, politica, itens, [x["id"] for x in itens])
    with svc:
        citada = base if i < 0 else niveis[i]
        ident = svc.verificar_citacao(f"{citada} {numero}/SP, do STJ")["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident
        assert set(_urls(ident)) == {f"local://stj/n-{i + 1}"}, _urls(ident)


# ============================================================================ listagem truncada não prova unicidade
@pytest.mark.parametrize("politica", POLITICAS)
def test_cvm_listagem_truncada_da_fonte_nao_prova_unicidade(tmp_path, monkeypatch, politica):
    svc, con = _montar(tmp_path, monkeypatch, politica, "cvm", ns=(1,))
    original = con.search

    # a página declara mais resultados do que os lidos
    monkeypatch.setattr(con, "search", lambda q, limite=10, **f: CandidateList(list(original(q, limite=limite, **f)),
                                                                              total=25, total_exato=True))
    with svc:
        r = svc.verificar_citacao(SPECS["cvm"]["citacao"])
        ident = r["identity"]
        assert (ident["status"], ident["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA"), ident
        assert not ident.get("evidence")
        _material(ident, "d1", _cvm_url(1))
        _confere_registro(svc, r, ident, SPECS["cvm"])


# ============================================================ regressões da auditoria adversarial (rodada 1)
def test_cvm_resultado_que_menciona_o_processo_conta_na_listagem(tmp_path, monkeypatch):
    # O parser fica com o primeiro número de processo do texto; o embargo que começa pelo apenso também é do PAS.
    from freoa_verifica.connectors.cvm_colegiado import _parse_reuniao_html
    paginas = {
        "https://conteudo.cvm.gov.br/decisoes/2020/20200101_R1/20200101_D1.html":
            "<html><body><h2>PAS RJ2020/1234 - julgamento</h2><article><p>O Colegiado condenou o acusado no PAS "
            "RJ2020/1234, nos termos do voto do relator.</p></article></body></html>",
        "https://conteudo.cvm.gov.br/decisoes/2021/20210302_R1/20210302_D2.html":
            "<html><body><h2>Decisão do Colegiado</h2><article><p>Recurso no Processo 19957.000001/2019-01, apensado ao "
            "PAS RJ2020/1234.</p><p>O Colegiado deu provimento aos embargos no PAS RJ2020/1234.</p></article></body></html>",
    }

    class Cvm:
        id = "cvm_colegiado"
        authority = "CVM"
        hosts = frozenset({"conteudo.cvm.gov.br"})

        def search(self, q, limite=10, **f):
            return CandidateList([Candidate(self.id, u, "x", u, metadata={}) for u in paginas][:limite],
                                 total=len(paginas), total_exato=True)

        def resolve(self, k):
            return None

        def fetch(self, c):
            b = paginas[c.key].encode()
            return Response(c.key, c.key, 200, {}, b, hashlib.sha256(b).hexdigest(), QUANDO, [], "text/html")

        def parse(self, resp):
            return _parse_reuniao_html(resp.body, url=resp.final_url)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path)
    con = Cvm()
    monkeypatch.setattr(svc, "_get", lambda n: con)
    with svc:
        ident = svc.verificar_citacao("PAS CVM RJ2020/1234")["identity"]
        assert ident["reason_code"] != CONFIRMADA, ident
        assert not any(isinstance(e, dict) and e.get("prova_unicidade") for e in ident.get("evidence") or [])
        assert svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova%'").fetchone()[0] == 0


def test_listagem_e_da_chamada_e_nao_vaza_entre_requisicoes_concorrentes(tmp_path, monkeypatch):
    # A (CVM, listagem incompleta) e B (STJ, julgado único) intercaladas em threads: a listagem de B não pode
    # servir de prova para A.
    import threading
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setenv("FV_REGISTRO", "completo")
    svc = Verifica(tmp_path)
    _indice_stj(svc, [_item_stj("doc-9", "REsp", "7654321", 3)])
    stj = svc._get("stj")
    resultado_b = {}

    class CvmIncompleta(_Cvm):
        parses = 0

        def search(self, q, limite=10, **f):
            return CandidateList([Candidate(self.id, "d1", "julgado 1", self._resp(1).url, metadata={})],
                                 total=25, total_exato=True)

        def parse(self, resp):
            self.parses += 1
            if self.parses == 1:
                t = threading.Thread(target=lambda: resultado_b.update(
                    svc.verificar_citacao("REsp 7654321, do STJ")["identity"]))
                t.start()
                t.join()
            return super().parse(resp)
    cvm = CvmIncompleta()
    monkeypatch.setattr(svc, "_get", lambda nome: cvm if nome == "cvm_colegiado" else stj)
    with svc:
        a = svc.verificar_citacao("PAS CVM RJ2020/1234")["identity"]
        assert (resultado_b.get("status"), resultado_b.get("reason_code")) == ("verified", CONFIRMADA), resultado_b
        assert (a["status"], a["reason_code"]) == ("unknown", "UNICIDADE_NAO_DEMONSTRADA"), a
        assert svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova_unicidade:cvm%'").fetchone()[0] == 0


@pytest.mark.parametrize("citacao", ["REsp 1234567/SP, do STJ", "REsp 1234567, do STJ"])
def test_stj_espelho_sem_uf_nao_e_excluido_da_listagem(tmp_path, monkeypatch, citacao):
    sem_uf = {**_item_stj("doc-2", "REsp", "1234567", 2)}
    sem_uf.pop("siglaUF")
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item_stj("doc-1", "REsp", "1234567", 1), sem_uf])
    with svc:
        ident = svc.verificar_citacao(citacao)["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
        assert set(_urls(ident)) == {"local://stj/doc-1", "local://stj/doc-2"}


def test_stj_citacao_com_uf_e_espelho_real_sem_uf_confirma_o_julgado_unico(tmp_path, monkeypatch):
    item = _item_stj("doc-1", "REsp", "1234567", 1)
    item.pop("siglaUF")
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[item])
    with svc:
        ident = svc.verificar_citacao("REsp 1234567/SP, do STJ")["identity"]
        assert (ident["status"], ident["reason_code"]) == ("verified", CONFIRMADA), ident


@pytest.mark.parametrize("texto,esperado", [
    ("STF, AR 2876", None), ("Supremo Tribunal Federal, AR 2876", None), ("objeto AR123456789BR entregue", None),
    ("juntado o AR 3 aos autos", None), ("o AR n. 4 voltou", None), ("AR 2876 (STF)", ("stf", "AR", "2876")),
    ("AR 2876/STJ", ("stj", "AR", "2876")), ("AR 9, do STF", ("stf", "AR", "9")),
    ("EDcl na AR 1/SP, do STJ", ("stj", "EDcl na AR", "1")), ("re na RE 1", ("stf", "RE", "1")),
    ("REsp 123abc", None), ("REsp 1.234a/STJ", None), ("EDcl no REsp 1.234a/STJ", None), ("REsp 1\u00e9/STJ", None),
    ("REsp 1.234.567/SP.", ("stj", "REsp", "1234567")),
])
def test_leitura_de_ar_exige_tribunal_declarado_e_numero_sem_letra_colada(texto, esperado):
    from freoa_verifica.citation import parse_one
    c = parse_one(texto)
    obtido = (c.decision.court, c.decision.class_, c.decision.number) if c is not None and c.decision else None
    assert obtido == esperado


def test_stf_cadeia_de_recursos_nao_vai_ao_portal(tmp_path, monkeypatch):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path)

    class Proibido:
        def __getattr__(self, nome):
            raise AssertionError(f"o portal do STF não pode ser consultado por cadeia de recursos ({nome})")
    monkeypatch.setattr(svc, "_get", lambda nome: Proibido())
    with svc:
        ident = svc.verificar_citacao("AgRg no RE 123456 do STF")["identity"]
        assert ident["status"] != "verified", ident


# ============================================================ regressões da auditoria adversarial (rodada 2)
def test_cvm_resultado_que_nao_reproduz_o_numero_tambem_conta_na_listagem(tmp_path, monkeypatch):
    paginas = {
        "https://conteudo.cvm.gov.br/decisoes/2020/20200101_R1/20200101_D1.html":
            "<html><body><h2>PAS RJ2020/1234 - julgamento</h2><article><p>O Colegiado condenou o acusado no PAS "
            "RJ2020/1234.</p></article></body></html>",
        "https://conteudo.cvm.gov.br/decisoes/2021/20210302_R1/20210302_D2.html":
            "<html><body><h2>Embargos de declaração no Processo SEI 19957.000001/2019-01</h2><article><p>O Colegiado "
            "rejeitou os embargos.</p></article></body></html>",
    }
    from freoa_verifica.connectors.cvm_colegiado import _parse_reuniao_html

    class Cvm:
        id = "cvm_colegiado"
        authority = "CVM"
        hosts = frozenset({"conteudo.cvm.gov.br"})

        def search(self, q, limite=10, **f):
            return CandidateList([Candidate(self.id, u, "x", u, metadata={}) for u in paginas][:limite],
                                 total=len(paginas), total_exato=True)

        def resolve(self, k):
            return None

        def fetch(self, c):
            b = paginas[c.key].encode()
            return Response(c.key, c.key, 200, {}, b, hashlib.sha256(b).hexdigest(), QUANDO, [], "text/html")

        def parse(self, resp):
            return _parse_reuniao_html(resp.body, url=resp.final_url)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path)
    con = Cvm()
    monkeypatch.setattr(svc, "_get", lambda n: con)
    with svc:
        ident = svc.verificar_citacao("PAS CVM RJ2020/1234")["identity"]
        assert ident["reason_code"] != CONFIRMADA, ident
        assert svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova%'").fetchone()[0] == 0


def test_stj_uf_divergente_no_espelho_e_conflito_e_nao_prova(tmp_path, monkeypatch):
    outro = {**_item_stj("doc-2", "REsp", "1234567", 2), "siglaUF": "RJ"}
    svc, con = _montar(tmp_path, monkeypatch, "completo", "stj", itens_stj=[_item_stj("doc-1", "REsp", "1234567", 1), outro])
    with svc:
        ident = svc.verificar_citacao("REsp 1234567/SP, do STJ")["identity"]
        assert ident["reason_code"] != CONFIRMADA, ident
        assert svc.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'prova%'").fetchone()[0] == 0
