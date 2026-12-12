"""Diagnóstico Planalto x Câmara (scripts/diagnostico_camara.py): contagens, critério de captura, sem escrita e sem rede."""

from __future__ import annotations

import importlib.util
import os
import socket
import tempfile
from pathlib import Path

import pytest

from freoa_verifica.parsers.model import Annotation, Issue, ParsedDocument, Provision, Redaction

pytestmark = pytest.mark.repositorio

RAIZ = Path(__file__).resolve().parent.parent
if not (RAIZ / "scripts" / "diagnostico_camara.py").exists():  # job da wheel: sem checkout
    pytest.skip("exige o checkout (scripts/)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("diagnostico_camara", RAIZ / "scripts" / "diagnostico_camara.py")
dc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dc)


def prov(path, texto, revogado=False, label=None):
    anns = [Annotation("revogado", "(Revogado pela Lei nº 1/2000)")] if revogado else []
    reds = [Redaction(texto, False, 0, anns)] if texto is not None else []
    return Provision(path, label or path, "", redactions=reds)


def doc(perfil, provisoes, issues=()):
    return ParsedDocument(perfil, "teste", "", None, "", provisions=list(provisoes), issues=list(issues))


def artigo_cd(n, texto, revogado=False, label=None):
    """Como o leitor da Câmara: o agregado `artN` e a cabeça `artN.caput`, ambos com o rótulo na frente do texto."""
    rotulo = label or f"Art. {n}º"
    return [prov(f"art{n}", f"{rotulo} {texto}", revogado, rotulo),
            prov(f"art{n}.caput", f"{rotulo} {texto}", revogado, f"{rotulo} caput")]


def par_sintetico():
    pl = doc("planalto", [
        prov("art1", "Texto “igual” do 1º dispositivo."),
        prov("art2", "Texto do segundo dispositivo."),
        prov("art3", "Sem par na outra fonte."),
        prov("art4", "Vigente aqui."),
        prov("art5", "Impedido no Planalto."),
        prov("art6", "Par impedido na Câmara."),
        prov("art7", "Texto revogado nas duas.", revogado=True),
        prov("art8", None),  # sem redação vigente: o regime atual não o confirma
    ], [Issue("DUPLICATE_CURRENT", "art5", "x", "provision")])
    cd = doc("camara_atualizado", [
        *artigo_cd(1, 'Texto "igual" do 1o dispositivo.'),
        *artigo_cd(2, "Texto do segundo dispositivo. E mais."),
        prov("art4", "Art. 4º Vigente aqui.", label="Art. 4º"),
        prov("art4.caput", "Art. 4º Vigente aqui.", revogado=True, label="Art. 4º caput"),
        *artigo_cd(6, "Par impedido na Câmara."),
        *artigo_cd(7, "Texto revogado nas duas.", revogado=True),
    ], [Issue("VETO", "art6.caput", "x", "provision")])
    return pl, cd


def test_contagens_e_percentuais_com_numerador_e_denominador():
    m = dc.medir_par(*par_sintetico())
    assert m["fora_do_denominador"] == 3  # impedido, revogado e sem redação vigente
    assert m["denominador"] == 5
    assert m["concordantes"] == ["art1"]  # rótulo retirado, aspas e ordinal
    assert m["divergentes"] == ["art2", "art4"]
    assert m["sem_par"] == ["art3"]
    assert m["nao_comparaveis"] == ["art6"]
    assert m["rotulos_retirados"] == 3  # art1, art2 e art6 (iguais, com impedimento da Câmara: não comparável)
    assert m["padroes"] == {"o texto do Planalto é prefixo do da Câmara": 1,
                            "estado diferente (Planalto com texto, Câmara revogado)": 1}
    texto = "\n".join(dc.relatorio_par("X", m, "2026-01-01T00:00:00+00:00", "2026-01-03T00:00:00+00:00", 1))
    assert "veto: 2/5 (40,0%)" in texto
    assert "concordância obrigatória: 4/5 (80,0%)" in texto  # divergentes + sem par + não comparáveis
    assert "situação: medido" in texto


def test_comparacao_e_por_igualdade_sem_contencao():
    pl = doc("planalto", [prov("art1", "Texto do dispositivo.")])
    for y in ("Texto do dispositivo. E mais.", "Texto do"):
        m = dc.medir_par(pl, doc("camara_atualizado", artigo_cd(1, y)))
        assert m["concordantes"] == [] and m["divergentes"] == ["art1"], y


def test_so_o_texto_proprio_da_folha_e_comparado_regressao_inciso_com_alineas():
    pl = doc("planalto", [prov("art100", "Caput."), prov("art100.inc1", "o livro, para inscrição ou averbação:"),
                          prov("art100.inc2", "outro inciso;")])
    cd = doc("camara_atualizado", [
        *artigo_cd(100, "Caput.", label="Art. 100."),
        prov("art100.inc1", "I - o livro, para inscrição ou averbação:\na) do nome;\nb) das entradas;", label="I -"),
        prov("art100.inc1.ali-a", "a) do nome;", label="a)"),
        prov("art100.inc1.ali-b", "b) das entradas;", label="b)"),
        prov("art100.inc2", "II - outro inciso;", label="II -")])
    m = dc.medir_par(pl, cd)
    assert m["concordantes"] == ["art100", "art100.inc1", "art100.inc2"] and m["divergentes"] == []
    # se o agregado não deixa isolar a folha, não é comparável (nunca divergente)
    cd.provisions[2].redactions[0].text = "I - o livro, para inscrição ou averbação: a) do nome; b) das entradas;"
    m = dc.medir_par(pl, cd)
    assert m["nao_comparaveis"] == ["art100.inc1"] and m["divergentes"] == []
    assert m["impedimentos_camara"]["texto_proprio_nao_isolavel"] == 1


def test_rotulo_conferido_com_o_caminho_e_o_corpo_com_travessao_e_preservado():
    pl = doc("planalto", [prov("art1", "Texto."), prov("art1.inc1", "– texto que começa com travessão;")])
    cd = doc("camara_atualizado", [*artigo_cd(1, "Texto."),
                                   prov("art1.inc1", "I - – texto que começa com travessão;", label="I -")])
    m = dc.medir_par(pl, cd)
    assert m["concordantes"] == ["art1", "art1.inc1"] and m["rotulos_retirados"] == 2


@pytest.mark.parametrize("rotulo", ["Art. 10-A.", "§ 2º", "Art. 2º", "a)"])
def test_rotulo_incompativel_com_o_caminho_e_nao_comparavel_nunca_divergente(rotulo):
    pl = doc("planalto", [prov("art1", "Texto do dispositivo.")])
    m = dc.medir_par(pl, doc("camara_atualizado", artigo_cd(1, "Texto do dispositivo.", label=rotulo)))
    assert m["nao_comparaveis"] == ["art1"] and m["divergentes"] == [] and m["concordantes"] == []
    assert m["impedimentos_camara"]["rotulo_incompativel_com_o_caminho"] == 1 and m["rotulos_retirados"] == 0
    assert "não comparáveis): 1" in "\n".join(dc.relatorio_par("X", m, None, None, 0))


def test_rotulo_ausente_do_texto_e_nao_comparavel():
    pl = doc("planalto", [prov("art1", "Texto do dispositivo.")])
    cd = doc("camara_atualizado", [prov("art1", "Texto do dispositivo.", label="Art. 1º"),
                                   prov("art1.caput", "Texto do dispositivo.", label="Art. 1º caput")])
    m = dc.medir_par(pl, cd)
    assert m["nao_comparaveis"] == ["art1"] and m["impedimentos_camara"]["rotulo_ausente_no_texto"] == 1


def test_camara_revogada_confere_o_rotulo_antes_de_declarar_divergencia():
    pl = doc("planalto", [prov("art1", "Texto vigente.")])
    ok = doc("camara_atualizado", [prov("art1", "Art. 1º Texto.", label="Art. 1º"),
                                   prov("art1.caput", "Art. 1º Texto.", revogado=True, label="Art. 1º caput")])
    assert dc.medir_par(pl, ok)["divergentes"] == ["art1"]  # controle: revogação expressa e rótulo conferido
    ruim = doc("camara_atualizado", [prov("art1", "§ 2º Texto.", label="§ 2º"),
                                     prov("art1.caput", "§ 2º Texto.", revogado=True, label="§ 2º caput")])
    m = dc.medir_par(pl, ruim)
    assert m["nao_comparaveis"] == ["art1"] and m["divergentes"] == []
    assert m["impedimentos_camara"]["rotulo_incompativel_com_o_caminho"] == 1


def test_falta_de_redacao_vigente_na_camara_nao_e_revogacao_expressa():
    pl = doc("planalto", [prov("art1", "Texto vigente.")])
    cd = doc("camara_atualizado", [prov("art1", "Art. 1º Texto.", label="Art. 1º"),
                                   prov("art1.caput", None, label="Art. 1º caput")])
    m = dc.medir_par(pl, cd)
    assert m["nao_comparaveis"] == ["art1"] and m["divergentes"] == []
    assert m["impedimentos_camara"]["revogacao_nao_expressa"] == 1


def test_rubrica_seguinte_no_fim_do_texto_da_camara_regressao_art198():
    pl = doc("planalto", [prov("art198", "A destinação dos lucros não poderá ser aprovada em prejuízo do dividendo.")])
    cd = doc("camara_atualizado", artigo_cd(198, "A destinação dos lucros não poderá ser aprovada em prejuízo do dividendo."
                                                 " Limite do Saldo das Reservas de Lucro", label="Art. 198."))
    sem = dc.medir_par(pl, cd)  # sem a lista de cabeçalhos o texto contaminado diverge
    assert sem["divergentes"] == ["art198"]
    m = dc.medir_par(pl, cd, rubricas=["Limite do Saldo das Reservas de Lucro"])
    assert m["nao_comparaveis"] == ["art198"] and m["concordantes"] == [] and m["divergentes"] == []
    assert m["impedimentos_camara"]["possivel_rubrica_no_texto"] == 1


def test_texto_inteiro_igual_a_cabecalho_centralizado_nao_e_contaminacao():
    pl = doc("planalto", [prov("art1", "Considera-se presente o acionista.")])
    cd = doc("camara_atualizado", artigo_cd(1, "Considera-se presente o acionista.", label="Art. 1º"))
    m = dc.medir_par(pl, cd, rubricas=["Considera-se presente o acionista."])
    assert m["concordantes"] == ["art1"]


def test_cabecalhos_do_html_da_camara():
    html = ("<body><p>Art. 1º Texto.</p><h6 class='x'><b>Limite do Saldo</b></h6><p align='center'>Título Centrado</p>"
            "<div style='text-align: center'>Outro Título</div></body>")
    assert dc.rubricas_da_camara(html) == ["Limite do Saldo", "Título Centrado", "Outro Título"]


def test_art198_nas_fixtures_reais_nao_diverge_por_rubrica(capsys):
    assert dc.main(["--exemplos", "100000"]) == 0
    saida = capsys.readouterr().out
    assert "art198" not in saida.split("sem par:")[0].split("padrões das divergências")[1]
    assert "possível rubrica no texto (não comparáveis): 1" in saida


def test_fixture_por_link_simbolico_ou_fora_de_tests_fixtures_e_recusada(tmp_path):
    fora = tmp_path / "fora"
    fora.mkdir()
    (fora / "alvo.html").write_bytes(b"x")
    fix = tmp_path / "fix"
    fix.mkdir()
    try:
        (fix / "planalto_lei_1_2000.html").symlink_to(fora / "alvo.html")
    except OSError:
        pytest.skip("sem permissão para criar link simbólico")
    (fix / "camara_legin").mkdir()
    (fix / "camara_legin" / "camara_textos_atualizado_lei1.html").write_bytes(b"x")
    with pytest.raises(dc.EntradaInvalida):  # link simbólico
        dc.executar(fix, permitido=tmp_path)
    with pytest.raises(dc.EntradaInvalida):  # arquivo real fora da raiz permitida
        dc._ler(fora / "alvo.html", fix)
    assert dc._ler(fora / "alvo.html", tmp_path) == b"x"


def test_diferenca_so_de_pontuacao_conta_como_divergente_no_veto_com_etiqueta_informativa():
    pl = doc("planalto", [prov("art122", "Compete privativamente à assembleia geral: ."),
                          prov("art122.inc1", "reformar o estatuto;")])
    cd = doc("camara_atualizado", [*artigo_cd(122, "Compete privativamente à assembleia geral:", label="Art. 122."),
                                   prov("art122.inc1", "I - reformar o estatuto", label="I -")])
    m = dc.medir_par(pl, cd)
    assert m["divergentes"] == ["art122", "art122.inc1"]
    assert m["concordantes"] == [] and m["nao_comparaveis"] == []
    assert m["padroes"]["textos coincidem na forma reduzida (subclasse informativa)"] == 2
    texto = "\n".join(dc.relatorio_par("X", m, None, None, 0))
    assert "veto: 2/2 (100,0%)" in texto


@pytest.mark.parametrize("pl_txt,cd_txt", [("No caso da alínea d do § 1o, as ações.", "No caso da alínea d do 1º, as ações."),
                                           ("Com a 2a via da ata.", "Com a 2ª via da ata.")])
def test_a_reducao_nao_esconde_simbolo_nem_ordinal_regressao_art30_par5(pl_txt, cd_txt):
    m = dc.medir_par(doc("planalto", [prov("art30", pl_txt)]), doc("camara_atualizado", artigo_cd(30, cd_txt, label="Art. 30.")))
    assert m["divergentes"] == ["art30"] and m["concordantes"] == [] and m["nao_comparaveis"] == []
    assert "textos coincidem na forma reduzida (subclasse informativa)" not in m["padroes"]


@pytest.mark.parametrize("codigo", ["ALVO_NOTA_INCERTO", "IMPEDIMENTO_DESCENDENTE", "VETO"])
def test_impedimento_da_camara_nao_tira_do_veto_texto_proprio_diferente_regressao_art124(codigo):
    pl = doc("planalto", [prov("art124", "Anúncio publicado por 3 (três) vezes, no mínimo."),
                          prov("art165", "Violação da lei ou do estatuto.")])
    cd = doc("camara_atualizado", [*artigo_cd(124, "Anúncio publicado por três vezes, no mínimo.", label="Art. 124."),
                                   *artigo_cd(165, "Violação da lei do estatuto.", label="Art. 165.")],
             [Issue(codigo, "art124.caput", "x", "provision"), Issue(codigo, "art165.caput", "x", "provision")])
    m = dc.medir_par(pl, cd)
    assert m["divergentes"] == ["art124", "art165"] and m["nao_comparaveis"] == []
    assert m["divergentes_com_impedimento"] == {"art124": [codigo], "art165": [codigo]}
    assert sum(m["impedimentos_divergentes"].values()) >= 2
    texto = "\n".join(dc.relatorio_par("X", m, None, None, 0))
    assert "veto: 2/2 (100,0%)" in texto and "divergentes com impedimento da Câmara registrado ao lado" in texto


def test_impedimento_da_camara_com_textos_iguais_ou_sem_texto_proprio_segue_nao_comparavel():
    pl = doc("planalto", [prov("art1", "Texto igual."), prov("art2", "Texto da Câmara revogado.")])
    cd = doc("camara_atualizado", [*artigo_cd(1, "Texto igual.", label="Art. 1."),
                                   *artigo_cd(2, "Texto da Câmara revogado.", revogado=True, label="Art. 2.")],
             [Issue("ALVO_NOTA_INCERTO", "art1.caput", "x", "provision"),
              Issue("IMPEDIMENTO_DESCENDENTE", "art2.caput", "x", "provision")])
    m = dc.medir_par(pl, cd)
    assert m["nao_comparaveis"] == ["art1", "art2"] and m["divergentes"] == [] and m["concordantes"] == []
    assert m["impedimentos_camara"]["ALVO_NOTA_INCERTO"] == 1 and m["impedimentos_camara"]["IMPEDIMENTO_DESCENDENTE"] == 1


def test_lei_6404_nas_fixtures_reais_art124_art165_e_art30_par5_divergem_com_impedimento_registrado(capsys):
    assert dc.main(["--exemplos", "100000"]) == 0
    saida = capsys.readouterr().out
    divergencias = saida.split("padrões das divergências")[1].split("sem par:")[0]
    for caminho in ("art124", "art124.par3", "art165", "art30.par5"):
        assert f"         {caminho}\n" in divergencias or f"         {caminho} [impedimento" in divergencias
    assert "veto: 79/1405 (5,6%)" in saida and "concordância obrigatória: 419/1405 (29,8%)" in saida


def test_componente_simbolico_intermediario_e_recusado(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.html").write_bytes(b"x")
    fix = tmp_path / "fix"
    fix.mkdir()
    try:
        (fix / "sub").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("sem permissão para criar link simbólico")
    with pytest.raises(dc.EntradaInvalida):
        dc._ler(fix / "sub" / "a.html", fix)
    assert dc._ler(real / "a.html", tmp_path) == b"x"
    # link intermediário que aponta para DENTRO da raiz permitida: o caminho real seria aceito, o componente simbólico não
    (fix / "interno").mkdir()
    (fix / "interno" / "b.html").write_bytes(b"y")
    (fix / "atalho").symlink_to(fix / "interno", target_is_directory=True)
    with pytest.raises(dc.EntradaInvalida):
        dc._ler(fix / "atalho" / "b.html", fix)
    assert dc._ler(fix / "interno" / "b.html", fix) == b"y"


@pytest.mark.parametrize("cd_txt", ["Fixará a remuneração. (Redação dada pela Lei nº 9.457, de 5/5/1997",
                                    "Fixará a remuneração. (Redação dada pela Lei nº 9.457, de 5/5/1997)",
                                    "Fixará a remuneração. (Incluído pela Lei nº 1/2000)", "Fixará (a remuneração."])
def test_nota_editorial_ou_parentese_aberto_no_texto_da_camara_e_nao_comparavel_regressao_art152(cd_txt):
    m = dc.medir_par(doc("planalto", [prov("art152", "Fixará a remuneração.")]),
                     doc("camara_atualizado", artigo_cd(152, cd_txt, label="Art. 152.")))
    assert m["nao_comparaveis"] == ["art152"] and m["divergentes"] == [] and m["concordantes"] == []
    assert m["impedimentos_camara"]["nota_editorial_no_texto"] == 1


def _cd_com_texto(linhas_depois):
    """Documento da Câmara com `doc.text` e spans coerentes: artigo 1, linhas descartadas e artigo 2."""
    linhas = ["Art. 1º Texto do primeiro.", *linhas_depois, "Art. 2º Texto do segundo."]
    texto = "\n".join(linhas)
    ini2 = texto.index("Art. 2º")
    d = doc("camara_atualizado", [])
    for n, (rot, corpo, ini) in enumerate([("Art. 1º", "Texto do primeiro.", 0), ("Art. 2º", "Texto do segundo.", ini2)], 1):
        for pth, lab in ((f"art{n}", rot), (f"art{n}.caput", rot + " caput")):
            pr = prov(pth, f"{rot} {corpo}", label=lab)
            pr.redactions[0].span = (ini, ini + len(rot) + 1 + len(corpo))
            d.provisions.append(pr)
    d.text = texto
    return d


def test_paragrafo_centralizado_descartado_entre_folhas_e_nao_comparavel():
    pl = doc("planalto", [prov("art1", "Texto do primeiro."), prov("art2", "Texto do segundo.")])
    frase = "Este prazo será contado em dobro."
    cd = _cd_com_texto([frase])
    assert dc.medir_par(pl, cd)["concordantes"] == ["art1", "art2"]  # sem a lista de descartados não há como saber
    m = dc.medir_par(pl, cd, descartados=[frase])
    assert m["nao_comparaveis"] == ["art1"] and m["concordantes"] == ["art2"] and m["divergentes"] == []
    assert m["impedimentos_camara"]["paragrafo_centralizado_descartado"] == 1
    for ok in ("CAPÍTULO II", "Seção I - Disposições.", "SUBSEÇÃO II - Das Ações:", "Limite do Saldo das Reservas de Lucro"):  # estrutural ou rubrica
        m = dc.medir_par(pl, _cd_com_texto([ok]), descartados=[ok])
        assert m["concordantes"] == ["art1", "art2"], ok


def test_centralizados_do_html_da_camara():
    html = "<body><center>CAPÍTULO I</center><p align='center'>Este prazo.</p><h6>Rubrica</h6><h3>Título</h3></body>"
    assert dc.centralizados_da_camara(html) == ["CAPÍTULO I", "Este prazo.", "Título"]


def test_raiz_de_fixtures_simbolica_e_recusada(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.html").write_bytes(b"x")
    try:
        (tmp_path / "fix").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("sem permissão para criar link simbólico")
    with pytest.raises(dc.EntradaInvalida):
        dc._ler(tmp_path / "fix" / "a.html", tmp_path / "fix")
    assert dc._ler(real / "a.html", real) == b"x"


def test_percentual_com_denominador_zero_nao_divide():
    assert dc.percentual(0, 0) == "0/0 (indefinido)"
    assert dc.percentual(1, 8) == "1/8 (12,5%)"


@pytest.mark.parametrize("a,b,medido", [
    ("2026-01-01T00:00:00+00:00", "2026-01-08T00:00:00+00:00", True),    # 7 dias exatos
    ("2026-01-01T00:00:00+00:00", "2026-01-08T00:00:01+00:00", False),   # um segundo a mais
    ("2026-01-09T00:00:00+00:00", "2026-01-01T00:00:00+00:00", False),   # ordem não importa
    (None, "2026-01-01T00:00:00+00:00", False),
    ("2026-01-01T00:00:00+00:00", "ontem", False),
])
def test_nao_medido_pela_distancia_entre_capturas(a, b, medido):
    d, motivo = dc.distancia(a, b)
    assert (motivo is None) is medido
    m = dc.medir_par(*par_sintetico())
    texto = "\n".join(dc.relatorio_par("X", m, a, b, 0))
    if medido:
        assert "situação: medido" in texto and "FORA DO CRITÉRIO" not in texto
    else:
        assert "situação: nao_medido (" in texto and "FORA DO CRITÉRIO" in texto
        assert "veto: 2/5 (40,0%)" in texto  # número bruto continua com numerador e denominador


def test_descoberta_de_pares_e_aviso_de_fixture_sem_par(tmp_path):
    (tmp_path / "camara_legin").mkdir()
    for nome in ("planalto_lei_1_2000.html", "planalto_lei_2_2001.html", "camara_legin/camara_textos_atualizado_lei1.html"):
        (tmp_path / nome).write_bytes(b"")
    pares, avisos = dc.descobrir_pares(tmp_path)
    assert [p[0] for p in pares] == ["Lei 1/2000"]
    assert avisos == ["sem par na Câmara para planalto_lei_2_2001.html"]


def _arvore():
    """O checkout inteiro (inclusive `__pycache__`), por caminho, tamanho e data de modificação."""
    return sorted((str(p.relative_to(RAIZ)), p.stat().st_size, p.stat().st_mtime_ns)
                  for p in RAIZ.rglob("*") if p.is_file() and ".git" not in p.relative_to(RAIZ).parts)


@pytest.mark.serial  # observa o checkout inteiro: sem outros processos escrevendo nele
def test_fixtures_reais_deterministico_e_sem_escrever_no_repositorio(capsys):
    antes = _arvore()
    primeiro = dc.main([])
    saida1 = capsys.readouterr()
    segundo = dc.main([])
    saida2 = capsys.readouterr()
    assert primeiro == segundo == 0
    assert saida1.out == saida2.out and saida1.out
    assert "veto: " in saida1.out and "concordância obrigatória: " in saida1.out
    assert all("/" in linha and "%" in linha for linha in saida1.out.splitlines() if linha.startswith(("veto:", "concordância")))
    assert _arvore() == antes


def test_regressao_do_exemplo_art100_inc1_nas_fixtures_reais(capsys):
    assert dc.main(["--exemplos", "100000"]) == 0
    assert "art100.inc1" not in capsys.readouterr().out.split("sem par:")[0].split("padrões das divergências")[1]


def test_saida_so_fora_do_repositorio(capsys):
    dentro = RAIZ / "tests" / "_diagnostico_nao_deve_existir.txt"
    assert dc.main(["--saida", str(dentro)]) == 2
    assert not dentro.exists()
    capsys.readouterr()
    with tempfile.TemporaryDirectory() as externo:  # nunca `tmp_path`: com --basetemp no checkout ele fica dentro
        if Path(externo).resolve().is_relative_to(RAIZ):
            pytest.skip("o diretório temporário do sistema fica dentro do checkout")
        fora = Path(externo) / "relatorio.txt"
        assert dc.main(["--saida", str(fora)]) == 0
        assert fora.read_text(encoding="utf-8") == capsys.readouterr().out


def test_gravar_novo_recusa_arquivo_existente_e_deixa_o_conteudo_intacto(tmp_path):
    """Regressão do `O_EXCL`: vale em qualquer diretório temporário (não depende de ele ficar fora do checkout)."""
    alvo = tmp_path / "ja_existe.txt"
    alvo.write_text("antes", encoding="utf-8")
    with pytest.raises(FileExistsError):
        dc._gravar_novo(alvo, "depois")
    assert alvo.read_text(encoding="utf-8") == "antes"
    novo = tmp_path / "novo.txt"
    dc._gravar_novo(novo, "conteúdo")
    assert novo.read_text(encoding="utf-8") == "conteúdo"


def test_saida_nunca_sobrescreve_nem_passa_por_diretorio_que_leva_ao_checkout(capsys):
    with tempfile.TemporaryDirectory() as externo:
        ext = Path(externo)
        if ext.resolve().is_relative_to(RAIZ):
            pytest.skip("o diretório temporário do sistema fica dentro do checkout")
        existente = ext / "ja_existe.txt"
        existente.write_text("antes", encoding="utf-8")
        assert dc.main(["--saida", str(existente)]) == 2
        assert existente.read_text(encoding="utf-8") == "antes"
        # link físico prévio para um arquivo do checkout: o nome já existe, a escrita é recusada
        alvo = RAIZ / "CHANGELOG.md"
        antes = alvo.read_bytes()
        duro = ext / "duro.txt"
        try:
            os.link(alvo, duro)
        except OSError:
            duro = None
        if duro is not None:
            assert dc.main(["--saida", str(duro)]) == 2
            assert alvo.read_bytes() == antes
        # diretório externo que é um link para dentro do checkout: o realpath do pai decide
        atalho = ext / "atalho"
        try:
            atalho.symlink_to(RAIZ / "tests")
        except OSError:
            return
        assert dc.main(["--saida", str(atalho / "_nao_deve_existir.txt")]) == 2
        assert not (RAIZ / "tests" / "_nao_deve_existir.txt").exists()
    capsys.readouterr()


def test_entrada_invalida_recusada(tmp_path):
    assert dc.main(["--fixtures", str(tmp_path / "nao_existe")]) == 2
    assert dc.main(["--fixtures", str(RAIZ / "tests")]) == 2  # fora de tests/fixtures
    assert dc.main(["--fixtures", str(tmp_path)]) == 2
    assert dc.main(["--exemplos", "-1"]) == 2


def test_sem_rede_a_guarda_barra_e_falha_fechada(monkeypatch, capsys):
    with pytest.raises(dc.RedeBloqueada):
        with dc.SemRede():
            socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    with pytest.raises(dc.RedeBloqueada):  # exceção engolida dentro do bloco não esconde a tentativa
        with dc.SemRede():
            try:
                socket.getaddrinfo("localhost", 80)
            except dc.RedeBloqueada:
                pass
    # uma execução que tente a rede termina com código 3
    def com_rede(*a, **k):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    monkeypatch.setattr(dc, "executar", com_rede)
    assert dc.main([]) == 3
    assert "FALHA FECHADA" in capsys.readouterr().err


def test_nao_grava_bytecode():
    assert dc.sys.dont_write_bytecode is True


def test_normalizacao_e_a_do_textcmp():
    validador = dc._norm_da_porta_l()
    assert validador("  a “b”  1º\n") == 'a "b" 1o'


def test_impedimento_fica_associado_ao_dispositivo_certo_e_aparece_nos_exemplos():
    pl = doc("planalto", [prov("art1", "Prazo de 3 (três) dias."), prov("art2", "Violação da lei ou do estatuto.")])
    cd = doc("camara_atualizado", [*artigo_cd(1, "Prazo de três dias.", label="Art. 1."),
                                   *artigo_cd(2, "Violação da lei do estatuto.", label="Art. 2.")],
             [Issue("ALVO_NOTA_INCERTO", "art1.caput", "x", "provision"),
              Issue("VETO", "art2.caput", "x", "provision")])
    m = dc.medir_par(pl, cd)
    assert m["divergentes_com_impedimento"] == {"art1": ["ALVO_NOTA_INCERTO"], "art2": ["VETO"]}
    assert m["impedimentos_divergentes"] == {"ALVO_NOTA_INCERTO": 1, "VETO": 1}
    texto = "\n".join(dc.relatorio_par("X", m, None, None, 5))
    assert "art1 [impedimento da Câmara: ALVO_NOTA_INCERTO]" in texto
    assert "art2 [impedimento da Câmara: VETO]" in texto
