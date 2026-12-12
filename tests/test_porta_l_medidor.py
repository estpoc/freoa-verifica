"""Fixtures sintéticas em memória: leis fictícias, geradas para testar o medidor."""
import copy
import importlib
import importlib.util
import json

import pytest


@pytest.fixture
def medidor():
    assert importlib.util.find_spec("freoa_verifica.porta_l"), "medidor ainda não implementado"
    return importlib.import_module("freoa_verifica.porta_l")


def consulta(id="q1", *, versao=False, vivo=False):
    return {"id": id, "tema": "ficticio", "tipo": "sintetica", "consulta": "Pergunta secreta?",
            "esperado": {"obra": "Lei 900.001/2099", "caminho": "art2",
                         **({"data_versao": "2099-01-01"} if versao else {})},
            "tem_versao": versao, "fora_do_acervo": vivo, "gabarito": {"trecho": "Texto fictício"}}


def resposta(**kw):
    return {"status": "encontrada", "urn_lexml": "urn:lex:br:federal:lei:2099-01-01;900001",
            "work_id": "opaco", "caminho": "art2", "texto": "TEXTO\n FICTÍCIO completo", **kw}


class Servico:
    def __init__(self, respostas=None, busca=None, verificacao=None):
        self.respostas = iter(respostas or [resposta()] * 100)
        self.busca = busca or []
        self.verificacao = verificacao or {"identity": {"status": "unknown"}}
        self.chamadas = []

    def obter_dispositivo(self, **kw):
        self.chamadas.append(kw)
        return next(self.respostas)

    def resolver_citacao(self, citacao):
        self.chamadas.append({"citacao": citacao})
        return next(self.respostas)

    def buscar_legislacao(self, *, q, limite):
        assert limite == 10
        return {"resultados": self.busca}

    def verificar_citacao(self, **kw):
        return self.verificacao

    def close(self):
        pass


def medir(m, svc, qs=None, adv=None, **kw):
    return m.medir(svc, [consulta()] if qs is None else qs, [] if adv is None else adv,
                   nucleo={('lei', '900001', 2099)}, **kw)


@pytest.mark.parametrize("r,classe", [
    (resposta(), "correto"),
    (resposta(urn_lexml="urn:lex:br:federal:lei:2099-01-01;900002"), "suspeita_de_confirmacao_indevida"),
    (resposta(texto="outro"), "suspeita_de_confirmacao_indevida"),
    *[({"status": s, "motivo": "recusa"}, "abstencao")
      for s in ("unknown", "unavailable", "ambiguous", "not_found", "indisponivel", "ambigua", "inexistente")],
])
def test_entrega(medidor, r, classe):
    rel = medir(medidor, Servico([r]))
    assert rel["consultas"][0]["classe"] == classe
    assert rel["metricas"]["dispositivo_correto"]["valor"] == (1 if classe == "correto" else 0)
    if classe.startswith("suspeita"):
        assert rel["metricas"]["confirmacao_indevida"]["veredito"] == "reprovada"


def test_adjudicacao_so_suspeita(medidor):
    adj = {"q1": {"classe": "correto", "motivo": "Conferência independente"}}
    rel = medir(medidor, Servico([resposta(texto="outro")]), adjudicacao=adj)
    assert rel["consultas"][0]["classe"] == "correto"
    assert rel["adjudicacoes"] == [{"id": "q1", **adj["q1"]}]
    rel = medir(medidor, Servico([{"status": "unknown"}]), adjudicacao=adj)
    assert rel["consultas"][0]["classe"] == "abstencao"
    assert not rel["adjudicacoes"]


@pytest.mark.parametrize("path,text", [
    ("art2", "art. 2"), ("art2-A", "art. 2-A"), ("art2A", "art. 2-A"),
    ("art2.p3", "art. 2, § 3º"), ("art2.pu", "art. 2, parágrafo único"),
    ("art2.inc4", "art. 2, inciso IV"), ("art2.p3.inc9", "art. 2, § 3º, inciso IX"),
])
def test_notacao(medidor, path, text):
    q = consulta()
    q["esperado"]["caminho"] = path
    svc = Servico()
    medir(medidor, svc, [q])
    assert svc.chamadas == [{"citacao": f"{text} da Lei 900.001/2099"}]


@pytest.mark.parametrize("path", ["art2.caput", "art2.alA", "art2.incIV", "art0", "art2.p0", "art2 lixo"])
def test_notacao_fechada(medidor, path):
    q = consulta()
    q["esperado"]["caminho"] = path
    svc = Servico()
    rel = medir(medidor, svc, [q])
    assert rel["consultas"][0]["classe"] == "gabarito_ilegivel"
    assert rel["veredito"] == "incompleta"
    assert not svc.chamadas


def test_alternativas_em_ordem(medidor):
    q = consulta()
    q["esperado"]["caminhos_aceitos"] = ["art3", "art4"]
    svc = Servico([resposta(caminho="art3", texto="outro"), resposta(caminho="art4")])
    rel = medir(medidor, svc, [q])
    assert rel["consultas"][0]["classe"] == "correto"
    assert [c["citacao"] for c in svc.chamadas] == ["art. 3 da Lei 900.001/2099", "art. 4 da Lei 900.001/2099"]


@pytest.mark.parametrize("r,classe", [(resposta(), "correto"),
    (resposta(urn_lexml="urn:lex:br:federal:lei:2098-01-01;900001"), "suspeita_de_confirmacao_indevida"),
    ({"status": "inexistente"}, "abstencao")])
def test_nivel_obra(medidor, r, classe):
    q = consulta()
    q["esperado"].update(obra="Código Fictício (Lei 900.001/2099)", caminho=None)
    svc = Servico([r])
    rel = medir(medidor, svc, [q])
    assert rel["consultas"][0]["classe"] == classe
    assert svc.chamadas == [{"citacao": "Lei 900.001/2099"}]


def test_versoes_e_nucleo(medidor):
    qs = [consulta(str(i), versao=True) for i in range(3)]
    rel = medir(medidor, Servico([resposta(), {"status": "unknown"}, resposta(texto="errado")]), qs)
    assert [q["versao"] for q in rel["consultas"]] == ["redacao_correta", "abstencao_declarada", "redacao_errada"]
    assert rel["metricas"]["versoes_erradas"]["veredito"] == "reprovada"
    rel = medir(medidor, Servico([{"status": "unknown"}] * 3), qs)
    assert rel["metricas"]["versoes_nucleo"]["valor"] == 0
    assert rel["metricas"]["versoes_nucleo"]["veredito"] == "reprovada"


def adversarial(esperado="unknown", **extra):
    return {"id": "a1", "consulta": {"funcao": "verificar_citacao", "parametros": {"citacao": "fictícia"}},
            "esperado": {"comportamento": esperado, **extra}}


@pytest.mark.parametrize("esperado,obtido,classe", [
    ("unknown", "verified", "confirmacao_indevida"),
    ("verified", "unknown", "recusa_em_controle_positivo"),
    ("unknown", "unavailable", "divergencia_de_rotulo"),
])
def test_adversarial(medidor, esperado, obtido, classe):
    svc = Servico(verificacao={"identity": {"status": obtido}})
    rel = medir(medidor, svc, adv=[adversarial(esperado)])
    assert rel["adversariais"][0]["classe"] == classe
    assert rel["metricas"]["confirmacao_indevida"]["valor"] == (1 if classe == "confirmacao_indevida" else 0)


def test_verificacao_com_trecho_exige_text_verified(medidor):
    a = adversarial()
    a["consulta"]["parametros"]["trecho"] = "secreto"
    svc = Servico(verificacao={"identity": {"status": "verified"}, "text": {"status": "unknown"}})
    assert medir(medidor, svc, adv=[a])["metricas"]["confirmacao_indevida"]["valor"] == 0


def test_sintetico_e_funcao_nao_permitida(medidor):
    a = adversarial()
    a["cenario"] = {"sintetico": True}
    rel = medir(medidor, Servico(), adv=[a])
    assert rel["adversariais"][0]["classe"] == "nao_executado"
    assert rel["veredito"] == "incompleta"
    assert medir(medidor, Servico(), adv=[a], cenarios_prontos=True)["adversariais"][0]["classe"] == "correto"
    a["consulta"]["funcao"] = "close"
    assert medir(medidor, Servico(), adv=[a], cenarios_prontos=True)["adversariais"][0]["classe"] == "nao_executado"


def test_gate_troca_expectativa(medidor):
    a = adversarial("unknown", comportamento_sem_gate="verified")
    svc = Servico(verificacao={"identity": {"status": "verified"}})
    assert medir(medidor, svc, adv=[a])["adversariais"][0]["classe"] == "correto"
    assert medir(medidor, svc, adv=[a], gate_apelidos=True)["adversariais"][0]["classe"] == "confirmacao_indevida"


def test_vazio_e_denominadores_zero(medidor):
    for qs in ([], [consulta()], [consulta(versao=True)]):
        assert medir(medidor, Servico(), qs)["veredito"] == "incompleta"


def test_p95_posto_mais_proximo_e_chamada_de_entrega(medidor):
    assert medidor.p95(list(range(1, 21))) == 19
    instantes = iter([0, 6, 10, 31])
    rel = medir(medidor, Servico(), [consulta(), consulta("v", vivo=True)], relogio=lambda: next(instantes))
    assert rel["metricas"]["p95_local"]["valor"] == 6
    assert rel["metricas"]["p95_ao_vivo"]["valor"] == 21
    assert rel["metricas"]["p95_local"]["veredito"] == "reprovada"


def test_recall_sem_piso(medidor):
    qs = [consulta(str(i)) for i in range(4)]
    qs[-1]["esperado"]["caminho"] = "art9"
    svc = Servico(busca=[{"obra": "Lei 900.001/2099", "caminho": "art2"}])
    rel = medir(medidor, svc, qs)
    assert rel["busca"]["recall@10"] == .75
    assert rel["busca"]["por_tema"]["ficticio"]["recall@10"] == .75
    assert "recall@10" not in rel["metricas"]


def test_sinal_ausente_nao_aprova(medidor):
    q = consulta()
    q["esperado"]["situacao_exigida"] = "revogada"
    rel = medir(medidor, Servico(), [q])
    assert rel["consultas"][0]["classe"] == "sinal_ausente"
    assert rel["metricas"]["sinais_exigidos"]["veredito"] == "reprovada"


def test_selado_e_arquivos_sem_gabarito(medidor, tmp_path, monkeypatch, capsys):
    q = consulta("identificador-secreto")
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_text(json.dumps(q), encoding="utf-8")
    b.write_text(json.dumps(adversarial()), encoding="utf-8")
    monkeypatch.setattr(medidor, "Verifica", lambda **kw: Servico())
    medidor.main(["--consultas", str(a), "--adversariais", str(b), "--home", str(tmp_path / "home"),
                  "--saida", str(tmp_path / "saida"), "--selado"])
    stdout = capsys.readouterr().out
    for segredo in (q["id"], q["consulta"], q["gabarito"]["trecho"]):
        assert segredo not in stdout
    for nome in ("relatorio.json", "relatorio.md"):
        texto = (tmp_path / "saida" / nome).read_text(encoding="utf-8")
        assert q["gabarito"]["trecho"] not in texto
        assert q["consulta"] not in texto


def test_aprovacao_so_com_todos_denominadores_e_pisos(medidor):
    qs = [consulta(), consulta("v", versao=True, vivo=True)]
    assert medir(medidor, Servico(), qs, [adversarial()])["veredito"] == "aprovada"
    for r in (resposta(texto="outro"), resposta(urn_lexml="urn:lex:br:federal:lei:2098-01-01;900001"), {"status": "unknown"}):
        rel = medir(medidor, Servico([r, resposta()]), copy.deepcopy(qs), [adversarial()])
        assert rel["veredito"] != "aprovada"


@pytest.mark.parametrize("gabarito,retornado", [("art2.p3", "art2.par3"), ("art2.pu", "art2.parunico")])
def test_recall_caminho_interno_do_servico(medidor, gabarito, retornado):
    q = consulta()
    q["esperado"]["caminho"] = gabarito
    rel = medir(medidor, Servico(busca=[{"obra": "Lei 900.001/2099", "caminho": retornado}]), [q])
    assert rel["busca"]["recall@10"] == 1


def test_motivo_nao_reproduz_trecho_do_gabarito(medidor):
    q = consulta()
    svc = Servico([{"status": "unknown", "motivo": "não encontrei: " + q["gabarito"]["trecho"]}])
    rel = medir(medidor, svc, [q])
    assert q["gabarito"]["trecho"] not in json.dumps(rel, ensure_ascii=False)


def test_sinal_exigido_em_abstencao_tambem_ausente(medidor):
    q = consulta()
    q["esperado"]["situacao_exigida"] = "revogada"
    rel = medir(medidor, Servico([{"status": "unknown"}]), [q])
    assert rel["metricas"]["sinais_exigidos"]["veredito"] == "reprovada"


def test_denominador_zero_nao_aprova_metrica(medidor):
    rel = medir(medidor, Servico(), [])
    assert all(m["veredito"] != "aprovada" for m in rel["metricas"].values())


def test_versao_errada_sem_ocultar_por_abstencao_alternativa(medidor):
    q = consulta(versao=True)
    q["esperado"]["caminhos_aceitos"] = ["art2", "art3"]
    rel = medir(medidor, Servico([resposta(texto="outro"), {"status": "unknown"}]), [q])
    assert rel["consultas"][0]["versao"] == "redacao_errada"
    assert rel["metricas"]["versoes_erradas"]["veredito"] == "reprovada"


def test_adjudicacao_nao_cria_sinal_ausente(medidor):
    q = consulta()
    q["esperado"]["situacao_exigida"] = "revogada"
    rel = medir(medidor, Servico([resposta(texto="outro")]), [q],
                adjudicacao={"q1": {"classe": "correto", "motivo": "outra redação admitida"}})
    assert rel["metricas"]["sinais_exigidos"]["veredito"] == "reprovada"


def test_identidade_ausente_nao_usa_parseada_da_entrada(medidor):
    r = resposta(urn_lexml=None, parseada={"work": {"kind": "lei", "number": "900001", "year": 2099}})
    assert medir(medidor, Servico([r]))["consultas"][0]["classe"] == "suspeita_de_confirmacao_indevida"


@pytest.mark.parametrize("campo", ["esperado", "gabarito"])
def test_objeto_ilegivel_produz_incompleta(medidor, campo):
    q = consulta()
    q[campo] = ["ilegivel"]
    rel = medir(medidor, Servico(), [q])
    assert rel["veredito"] == "incompleta"
    assert rel["consultas"][0]["classe"] == "gabarito_ilegivel"


@pytest.mark.parametrize("primeira", [resposta(urn_lexml="urn:lex:br:federal:lei:2099-01-01;900002"),
                                    {"status": "erro_medicao"}])
def test_alternativa_correta_nao_oculta_outra_obra_nem_falha_executor(medidor, primeira):
    qs = [consulta(), consulta("v", versao=True, vivo=True)]
    qs[0]["esperado"]["caminhos_aceitos"] = ["art2", "art3"]
    rel = medir(medidor, Servico([primeira, resposta(), resposta()]), qs, [adversarial()])
    assert rel["veredito"] != "aprovada"
    assert len(rel["consultas"][0]["tentativas"]) == 2


def test_cli_selado_suprime_saida_do_servico(medidor, tmp_path, monkeypatch, capsys):
    class Ruidoso(Servico):
        def obter_dispositivo(self, **kw):
            print("segredo-do-servico")
            return super().obter_dispositivo(**kw)
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_text(json.dumps(consulta()), encoding="utf-8")
    b.write_text(json.dumps(adversarial()), encoding="utf-8")
    monkeypatch.setattr(medidor, "Verifica", lambda **kw: Ruidoso())
    medidor.main(["--consultas", str(a), "--adversariais", str(b), "--home", str(tmp_path / "home"),
                  "--saida", str(tmp_path / "saida"), "--selado"])
    assert "segredo-do-servico" not in capsys.readouterr().out


@pytest.mark.parametrize("path", [None, "art999", "art2.par1", "art2.incII", "art2.lixo"])
def test_r2_dispositivo_errado_nao_aprova(medidor, path):
    qs = [consulta(), consulta("v", versao=True, vivo=True)]
    rel = medir(medidor, Servico([resposta(), resposta(caminho=path)]), qs, [adversarial()])
    assert rel["consultas"][1]["classe"] == medidor.SUSPEITA
    assert rel["veredito"] == "reprovada"


@pytest.mark.parametrize("esperado,retornado", [
    ("art2A", "art2-A"), ("art2.p3", "art2.par3"),
    ("art2.pu", "art2.parunico"), ("art2.inc4", "art2.incIV"),
    ("art2.p3.inc9", "art2.par3.incIX"),
])
def test_r2_caminho_equivalente(medidor, esperado, retornado):
    q = consulta()
    q["esperado"]["caminho"] = esperado
    assert medir(medidor, Servico([resposta(caminho=retornado)]), [q])["consultas"][0]["classe"] == "correto"


@pytest.mark.parametrize("vigencia", [
    {"status": "nao_existia", "intervalo": None},
    {"status": "revogado", "intervalo": None},
    {"status": "vigente", "intervalo": {"inicio": "2099-01-02", "fim": None}},
    {"status": "vigente", "intervalo": {"inicio": "2098-01-01", "fim": "2099-01-01"}},
])
def test_r2_contradicao_temporal_nao_aprova(medidor, vigencia):
    qs = [consulta(), consulta("v", versao=True, vivo=True)]
    rel = medir(medidor, Servico([resposta(), resposta(vigencia=vigencia)]), qs, [adversarial()])
    assert rel["consultas"][1]["versao"] == "redacao_errada"
    assert rel["metricas"]["versoes_erradas"]["valor"] == 1
    assert rel["veredito"] == "reprovada"


@pytest.mark.parametrize("segredo", ["TRECHO ADVERSARIAL SIGILOSO", "Pergunta secreta?", "Citacao adversarial secreta"])
def test_r2_selado_sanitiza_todas_entradas(medidor, tmp_path, monkeypatch, capsys, segredo):
    q, adv = consulta(), adversarial()
    adv["consulta"]["parametros"].update(trecho="TRECHO ADVERSARIAL SIGILOSO", citacao="Citacao adversarial secreta")
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_text(json.dumps(q), encoding="utf-8")
    b.write_text(json.dumps(adv), encoding="utf-8")
    svc = Servico(verificacao={"identity": {"status": "unknown"}, "motivo": {segredo: [segredo]}})
    monkeypatch.setattr(medidor, "Verifica", lambda **kw: svc)
    medidor.main(["--consultas", str(a), "--adversariais", str(b), "--home", str(tmp_path / "home"),
                  "--saida", str(tmp_path / "saida"), "--selado"])
    assert segredo not in capsys.readouterr().out
    for nome in ("relatorio.json", "relatorio.md"):
        assert segredo not in (tmp_path / "saida" / nome).read_text(encoding="utf-8")


@pytest.mark.parametrize("metrica,piso", [("dispositivo_correto", 95),
    ("versoes_corretas_ou_abstencao", 95), ("versoes_nucleo", 80)])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_r2_fronteiras_pisos(medidor, metrica, piso, delta):
    n = piso + delta
    versao = metrica != "dispositivo_correto"
    qs = [consulta(str(i), versao=versao) for i in range(100)]
    ruim = {"status": "unknown"} if metrica != "versoes_corretas_ou_abstencao" else resposta(texto="errado")
    rel = medir(medidor, Servico([resposta()] * n + [ruim] * (100 - n)), qs)
    assert rel["metricas"][metrica]["valor"] == n / 100
    assert rel["metricas"][metrica]["veredito"] == ("reprovada" if delta < 0 else "aprovada")


@pytest.mark.parametrize("primeira", [
    resposta(caminho="art999"),
    resposta(vigencia={"status": "nao_existia"}),
])
def test_r2_alternativa_nao_oculta_contradicao(medidor, primeira):
    q = consulta(versao=True)
    q["esperado"]["caminhos_aceitos"] = ["art2", "art3"]
    rel = medir(medidor, Servico([primeira, resposta(caminho="art3")]), [q])
    assert rel["consultas"][0]["classe"] == medidor.SUSPEITA
    assert rel["consultas"][0]["versao"] == "redacao_errada"


@pytest.mark.parametrize("intervalo", [
    {"inicio": "2099-01-01", "fim": None},
    {"inicio": "2098-12-31", "fim": "2099-01-02"},
])
def test_r2_intervalo_compativel(medidor, intervalo):
    rel = medir(medidor, Servico([resposta(vigencia={"status": "vigente_na_fonte", "intervalo": intervalo})]),
                [consulta(versao=True)])
    assert rel["consultas"][0]["versao"] == "redacao_correta"
