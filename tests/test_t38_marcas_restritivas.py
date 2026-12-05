"""N5: fixtures sintéticas inline, geradas pelos casos abaixo; não são capturas.

Propósito: transcrição sem delimitação e regulamento misturado nunca confirmam
dispositivo do ato hospedeiro. Nenhum texto do PR de referência é importado.
"""
from dataclasses import asdict
from pathlib import Path

import pytest

from freoa_verifica.parsers.planalto import parse_planalto
from tests.test_0094_parser import CIT, _svc


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")


@pytest.mark.parametrize("reabrir", [False, True], ids=["indexado", "reaberto"])
@pytest.mark.parametrize("codigo,corpo,ausente", [
    ("TEXTO_DE_ATO_ALTERADO",
     '<p>Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:</p>'
     '<p>Art. 80. Cabe recurso.</p>', 81),
    ("REGULAMENTO_ANEXO",
     '<p>Art. 1º Fica aprovado o regulamento anexo.</p>'
     '<p>REGULAMENTO</p><p>Art. 40. A licença será anual.</p>', 41),
], ids=["transcricao", "regulamento"])
def test_negativa_sem_ancestral_marcado_fica_suspensa(tmp_path, codigo, corpo, ausente, reabrir):
    from freoa_verifica.service import Verifica

    svc, doc = _svc(tmp_path, corpo)
    try:
        # A continuação incerta não suspende negativas de artigos irmãos.
        assert {i.code for i in doc.issues} == {codigo, "UNCERTAIN_CONTINUATION"}
        for path in (f"art{ausente}", f"art{ausente}.par1"):
            assert doc.provision(path) is None
            assert not any(i.path is None or path == i.path or path.startswith(i.path + ".")
                           for i in doc.issues)
        if reabrir:
            svc.close()
            svc = Verifica(home=tmp_path)
        # Artigo irmão e seu filho ausentes: o bloqueio por ancestral não basta.
        for cit in (f"art. {ausente}", f"art. {ausente}, § 1º"):
            result = svc.verificar_citacao(f"{cit} da {CIT}")
            assert result["identity"]["status"] == "unknown", result
            assert result["identity"]["reason_code"] == "ESTRUTURA_INCOMPLETA", result
    finally:
        svc.close()


@pytest.mark.parametrize("anuncio", [
    "O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:",
    "A Lei nº 8 passa a vigorar com as seguintes alterações:",
    "Fica acrescido à Lei nº 8 o seguinte dispositivo:",
    "Dê-se ao art. 80 da Lei nº 8 a seguinte redação:",
])
def test_transcricao_sem_aspas_nao_confirma_identidade_texto_ou_tempo(tmp_path, anuncio):
    svc, doc = _svc(tmp_path, f"<p>Art. 1º {anuncio}</p>"
                    "<p>Art. 80. Cabe recurso.</p><p>§ 1º O prazo é de dez dias.</p>")
    assert any(i.code == "TEXTO_DE_ATO_ALTERADO" and i.path == "art80" for i in doc.issues)
    for cit, trecho in [("art. 80", "Cabe recurso."), ("art. 80, § 1º", "O prazo é de dez dias.")]:
        result = svc.verificar_citacao(f"{cit} da {CIT}", trecho=trecho)
        assert result["identity"]["status"] == "unknown"
        assert result["text"]["status"] == "unknown"
        assert result["temporal"]["status"] == "unknown"
    assert svc.verificar_citacao(f"art. 80, § 2º da {CIT}")["identity"]["status"] == "unknown"


@pytest.mark.parametrize("abertura,fecho", [('“', '” (NR)'), ('"', '" (NR)')])
def test_transcricao_delimitada_preserva_disposicao_autonoma(tmp_path, abertura, fecho):
    svc, doc = _svc(tmp_path,
        '<p>Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:</p>'
        f'<p>{abertura}Art. 80. Cabe recurso.{fecho}</p>'
        '<p>Art. 2º As sociedades devem publicar o balanço.</p><p>Art. 3º Vigência imediata.</p>')
    assert not any(i.code == "TEXTO_DE_ATO_ALTERADO" and i.path == "art2" for i in doc.issues)
    result = svc.verificar_citacao(f"art. 2º da {CIT}", trecho="As sociedades devem publicar o balanço.")
    assert result["text"]["status"] == "verified", result


@pytest.mark.parametrize("titulo", ["REGULAMENTO", "REGULAMENTO ANEXO", ""])
@pytest.mark.parametrize("fecho", ["Brasília, 1 de janeiro de 2000; 179º da Independência.",
                                   "Brasília, 1º de janeiro de 2000; 179º da Independência.",
                                   "Este texto não substitui o publicado no DOU de 2.1.2000."])
def test_regulamento_sem_escopo_proprio_nao_e_do_decreto(tmp_path, titulo, fecho):
    svc, doc = _svc(tmp_path,
        '<p>Art. 1º Fica aprovado o regulamento anexo.</p><p>Art. 2º Vigência imediata.</p>'
        f'<p>{fecho}</p><p>{titulo}</p>'
        '<p>Art. 40. A licença será anual.</p><p>I - apresentar requerimento.</p>')
    assert any(i.code == "REGULAMENTO_ANEXO" and i.path == "art40" for i in doc.issues)
    result = svc.verificar_citacao(f"art. 40 da {CIT}", trecho="A licença será anual.")
    assert result["identity"]["status"] == result["text"]["status"] == "unknown"
    assert svc.verificar_citacao(f"art. 40, II, da {CIT}")["identity"]["status"] == "unknown"


def test_cabecalho_regulamento_sem_assinatura_tambem_restringe(tmp_path):
    svc, doc = _svc(tmp_path, '<p>Art. 1º Fica aprovado o regulamento anexo.</p>'
                    '<p>REGULAMENTO</p><p>Art. 40. A licença será anual.</p>')
    assert any(i.code == "REGULAMENTO_ANEXO" and i.path == "art40" for i in doc.issues)
    assert svc.verificar_citacao(f"art. 40 da {CIT}", trecho="A licença será anual.")["text"]["status"] == "unknown"


@pytest.mark.parametrize("arquivo", sorted(Path("tests/fixtures").glob("planalto_lei_*.html")), ids=lambda p: p.stem)
def test_fixtures_reais_so_acrescentam_restricoes(arquivo):
    # O leitor compartilhado sem a opção Planalto é a leitura anterior das estruturas.
    from freoa_verifica.parsers.html_devices import parse_html_devices, decode_html_bytes
    raw = arquivo.read_bytes()
    texto, _ = decode_html_bytes(raw)
    base = parse_html_devices(texto)
    from freoa_verifica.parsers.model import ParsedDocument
    from freoa_verifica.parsers.sentinel import run_sentinels
    baseline = ParsedDocument("planalto", "1.2.6", base[0], base[1], base[2], provisions=base[3], issues=base[4])
    run_sentinels(baseline, raw=raw)
    doc = parse_planalto(raw, base_url=None)
    assert doc.text == base[2]
    assert [asdict(p) for p in doc.provisions] == [asdict(p) for p in base[3]]
    assert [asdict(a) for a in doc.amendments] == [asdict(a) for a in base[5]]
    assert all(i in doc.issues for i in base[4])


def test_lei_10303_dispositivos_autonomos_nao_recebem_marcas_n5():
    doc = parse_planalto(Path("tests/fixtures/planalto_lei_10303_2001.html").read_bytes())
    assert not {i.path for i in doc.issues if i.code in {"TEXTO_DE_ATO_ALTERADO", "REGULAMENTO_ANEXO"}} & {"art3", "art4", "art5", "art6", "art7", "art8", "art9", "art10"}


def test_decreto_sintetico_colisao_e_regulamento_persistem_restritos(tmp_path):
    from freoa_verifica.aliases import WorkKey
    from freoa_verifica.service import Verifica
    from tests.fixture_util import load_fixture
    from tests.test_0094_parser import T0, URL

    body = load_fixture("t38_decreto_regulamento_sintetico")
    doc = parse_planalto(body, base_url=URL)
    assert {i.path for i in doc.issues if i.code == "REGULAMENTO_ANEXO"} == {"art1", "art40", "art40.par1"}
    with Verifica(home=tmp_path) as svc:
        svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "decreto", "999999", 2000),
                         document=doc, body=body, url=URL, label="Decreto 999.999/2000", fetched_at=T0,
                         content_type="text/html; charset=utf-8")
    with Verifica(home=tmp_path) as svc:
        for artigo, trecho in [(1, "A licença será anual."), (40, "A renovação depende de requerimento.")]:
            r = svc.verificar_citacao(f"art. {artigo} do Decreto 999.999/2000", trecho=trecho)
            assert r["identity"]["status"] == r["text"]["status"] == r["temporal"]["status"] == "unknown"


@pytest.mark.parametrize("rotulo,citacao", [("I -", "art. 1º, I"), ("parágrafo único.", "art. 1º, parágrafo único")])
def test_transcricao_de_filho_sem_aspas_nao_pertence_ao_hospedeiro(tmp_path, rotulo, citacao):
    svc, doc = _svc(tmp_path, '<p>Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:</p>'
                    f'<p>{rotulo} Cabe recurso.</p><p>Art. 2º Vigência imediata.</p>')
    assert any(i.code == "TEXTO_DE_ATO_ALTERADO" for i in doc.issues)
    r = svc.verificar_citacao(f"{citacao} da {CIT}", trecho="Cabe recurso.")
    assert r["identity"]["status"] == r["text"]["status"] == "unknown"


@pytest.mark.parametrize("arquivo", ["planalto_lei_6404_1976.html", "planalto_lei_10406_2002.html", "planalto_lei_14195_2021.html"])
def test_rubrica_blockquote_e_nota_de_efeitos_nao_sao_transcricao(arquivo):
    doc = parse_planalto(Path("tests/fixtures", arquivo).read_bytes())
    assert not [i for i in doc.issues if i.code in {"TEXTO_DE_ATO_ALTERADO", "REGULAMENTO_ANEXO"}]


def test_transcricao_no_mesmo_bloco_nao_confirma_texto_como_do_hospedeiro(tmp_path):
    svc, doc = _svc(tmp_path,
        '<p>Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação: '
        '“Art. 80. Cabe recurso.” (NR)</p><p>Art. 2º Vigência imediata.</p>')
    assert any(i.code == "TEXTO_DE_ATO_ALTERADO" and i.path == "art1" for i in doc.issues)
    r = svc.verificar_citacao(f"art. 1º da {CIT}", trecho="Cabe recurso.")
    assert r["identity"]["status"] == r["text"]["status"] == "unknown"


def test_transcricao_sem_rotulo_anexada_ao_hospedeiro_tambem_restringe(tmp_path):
    trecho = "O interessado poderá apresentar recurso no prazo de dez dias contados da ciência da decisão administrativa."
    svc, doc = _svc(tmp_path, '<p>Art. 1º O art. 80 da Lei nº 8 passa a vigorar com a seguinte redação:</p>'
                    f'<p>{trecho}</p><p>Art. 2º Vigência imediata.</p>')
    assert any(i.code == "TEXTO_DE_ATO_ALTERADO" and i.path == "art1" for i in doc.issues)
    assert svc.verificar_citacao(f"art. 1º da {CIT}", trecho=trecho)["text"]["status"] == "unknown"
