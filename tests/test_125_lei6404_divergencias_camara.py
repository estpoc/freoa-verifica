"""Lei 6.404/1976: quatro dispositivos em que a compilação da Câmara difere da redação não riscada do Planalto (#125).

Este módulo fixa a fidelidade à captura oficial do Planalto de 17/10/2026; não afirma qual compilação está juridicamente correta.

Sem rede e sem home real. As fixtures são lidas sem edição e conferidas por sha256. A recusa é exercida pelas duas
fachadas (`verify.verificar` e `Verifica.verificar_citacao`); o rótulo da recusa e o do controle positivo são os que a `main`
devolve em 5252b1b e ficam fixados aqui. Decisão: `docs/decisoes/XXXX-criterio-de-adocao-da-dupla-leitura.md`.
"""

from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar
from tests.fixture_util import guardar_data_da_captura, load_meta

RAIZ = Path(__file__).resolve().parent
PLANALTO = RAIZ / "fixtures" / "planalto_lei_6404_1976.html"
CAMARA = RAIZ / "fixtures" / "camara_legin" / "camara_textos_atualizado_lei6404.html"
SHA_PLANALTO = "ae0112c8e2ffc09a6ef5b171a1463a45e45cbd589934ec2d36569cdf70aeff5f"
SHA_CAMARA = "ee3f76848ce42def5e758ed77b994d2a5d05598c4e9dc8b43771c801aa4a854c"
WK = WorkKey("federal", "lei", "6404", 1976)
DECISAO = RAIZ.parent / "docs" / "decisoes" / "XXXX-criterio-de-adocao-da-dupla-leitura.md"

# caminho -> (citação, redação vigente literal do Planalto, trecho divergente da Câmara)
CASOS = {
    "art75": (
        "art. 75 da Lei 6.404/1976",
        'A companhia poderá emitir, dentro do limite de aumento de capital autorizado no estatuto (artigo 168), '
        'títulos negociáveis denominados "Bônus de Subscrição".',
        'denominados "Bônus de Substituição"',
    ),
    "art146.par1": (
        "art. 146, § 1º, da Lei 6.404/1976",
        "A ata da assembléia-geral ou da reunião do conselho de administração que eleger administradores deverá "
        "conter a qualificação e o prazo de gestão de cada um dos eleitos, devendo ser arquivada no registro do "
        "comércio e publicada.",
        "deverá conter a qualificação de cada um dos eleitos e o prazo de gestão, ser arquivada no registro do "
        "comércio e publicada",
    ),
    "art171.par1": (
        "art. 171, § 1º, da Lei 6.404/1976",
        "Se o capital for dividido em ações de diversas espécies ou classes e o aumento for feito por emissão de mais "
        "de uma espécie ou classe, observar-se-ão as seguintes normas:",
        "o aumento for feito por omissão de mais de uma espécie ou classe",
    ),
    "art172.inc2": (
        "art. 172, II, da Lei 6.404/1976",
        "permuta por ações, em oferta pública de aquisição de controle, nos termos dos arts. 257 e 263.",
        "nos termos dos artigos 257 a 263",
    ),
}
COM_REDACAO_RISCADA = ("art146.par1", "art172.inc2")
CAMINHOS = list(CASOS)

# Rótulos que a `main` (5252b1b) devolve; a dimensão de texto nunca é `verified` com o trecho da Câmara.
ROTULO_RECUSA = {
    "art75": "TEXTO_DIVERGENTE",
    "art171.par1": "TEXTO_DIVERGENTE",
    "art146.par1": "TRECHO_DE_OUTRA_REDACAO",
    "art172.inc2": "TRECHO_DE_OUTRA_REDACAO",
}


def _norm(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


@pytest.fixture(scope="module")
def corpo_planalto() -> bytes:
    return PLANALTO.read_bytes()


@pytest.fixture(scope="module")
def doc(corpo_planalto):
    return parse_planalto(corpo_planalto, base_url="https://www.planalto.gov.br/ccivil_03/leis/")


@pytest.fixture(scope="module")
def texto_camara() -> str:
    bruto = CAMARA.read_bytes().decode("utf-8")
    sem_etiquetas = re.sub(r"<[^>]+>", "", bruto)
    return _norm(html.unescape(sem_etiquetas))


@pytest.fixture
def entrada():
    return load_meta()["planalto_lei_6404_1976"]


@pytest.fixture
def resolver(doc, entrada, monkeypatch):
    guardar_data_da_captura(monkeypatch, entrada["capturado_em"])
    rw = ResolvedWork(work_id="w", work_key=WK, document=doc, work_date="1976-12-15", capture_id="c", sha256="s",
                      url=entrada["url"], fetched_at=entrada["capturado_em"], quarantined=False)
    r = MemoryResolver()
    r.add(rw)
    return r


@pytest.fixture
def svc(tmp_path, monkeypatch, doc, corpo_planalto, entrada, proibir_rede):
    """Serviço com a Lei 6.404 inteira (captura do Planalto) em `tmp_path`; a guarda de rede fica ativa."""
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    monkeypatch.setenv("FV_OFFLINE", "1")
    guardar_data_da_captura(monkeypatch, entrada["capturado_em"])
    with Verifica(home=tmp_path) as servico:
        servico.indexar_obra(
            source_id="planalto", work_key=WK, document=doc, body=corpo_planalto, url=entrada["url"],
            fetched_at=entrada["capturado_em"], work_date="1976-12-15", label="Lei nº 6.404/1976",
            content_type="text/html; charset=windows-1252")
        yield servico


# 1 -------------------------------------------------------------------------------------------------------------

def test_sha256_das_duas_fixtures():
    assert hashlib.sha256(PLANALTO.read_bytes()).hexdigest() == SHA_PLANALTO
    assert hashlib.sha256(CAMARA.read_bytes()).hexdigest() == SHA_CAMARA


# 2 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", CAMINHOS)
def test_redacao_vigente_do_planalto_e_o_literal(doc, caminho):
    prov = doc.provision(caminho)
    assert prov is not None
    assert prov.current_redaction().text == CASOS[caminho][1]


# 3 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", COM_REDACAO_RISCADA)
def test_redacao_anterior_existe_riscada_e_nunca_e_a_vigente(doc, caminho):
    prov = doc.provision(caminho)
    riscadas = [r for r in prov.redactions if r.struck]
    vigentes = [r for r in prov.redactions if not r.struck]
    assert riscadas and len(vigentes) == 1
    vigente = prov.current_redaction()
    assert vigente.struck is False
    assert all(r.text != vigente.text for r in riscadas)


# 4 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", CAMINHOS)
def test_forma_divergente_esta_na_camara_e_nao_na_redacao_vigente(doc, texto_camara, caminho):
    trecho = CASOS[caminho][2]
    assert trecho in texto_camara
    assert trecho not in _norm(doc.provision(caminho).current_redaction().text)


@pytest.mark.parametrize("caminho", COM_REDACAO_RISCADA)
def test_trecho_da_camara_coincide_com_a_redacao_riscada(doc, caminho):
    trecho = CASOS[caminho][2]
    riscadas = [_norm(r.text) for r in doc.provision(caminho).redactions if r.struck]
    assert any(trecho in t for t in riscadas)


# 5 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", CAMINHOS)
def test_verify_recusa_o_trecho_da_camara(resolver, caminho):
    citacao, _vigente, trecho = CASOS[caminho]
    r = verificar(citacao, trecho=trecho, resolver=resolver, repo=None)
    assert r.identity.status == "verified"
    assert r.text.status != "verified"
    assert (r.text.status, r.text.reason_code) == ("divergent", ROTULO_RECUSA[caminho])


@pytest.mark.parametrize("caminho", CAMINHOS)
def test_servico_recusa_o_trecho_da_camara(svc, caminho):
    citacao, _vigente, trecho = CASOS[caminho]
    v = svc.verificar_citacao(citacao, trecho=trecho)
    assert v["identity"]["status"] == "verified"
    assert v["text"]["status"] != "verified"
    assert (v["text"]["status"], v["text"]["reason_code"]) == ("divergent", ROTULO_RECUSA[caminho])


# 6 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", CAMINHOS)
def test_controle_positivo_verify_com_trecho_do_planalto(resolver, caminho):
    citacao, vigente, _ = CASOS[caminho]
    r = verificar(citacao, trecho=vigente, resolver=resolver, repo=None)
    assert (r.text.status, r.text.reason_code) == ("verified", "TEXTO_OK")


@pytest.mark.parametrize("caminho", CAMINHOS)
def test_controle_positivo_servico_com_trecho_do_planalto(svc, caminho):
    citacao, vigente, _ = CASOS[caminho]
    v = svc.verificar_citacao(citacao, trecho=vigente)
    assert (v["text"]["status"], v["text"]["reason_code"]) == ("verified", "TEXTO_OK")


# 7 -------------------------------------------------------------------------------------------------------------

def test_nenhum_pedido_de_rede_nas_fachadas(svc, resolver, proibir_rede):
    for citacao, vigente, trecho in CASOS.values():
        svc.verificar_citacao(citacao, trecho=trecho)
        svc.verificar_citacao(citacao, trecho=vigente)
        verificar(citacao, trecho=trecho, resolver=resolver, repo=None)
    assert proibir_rede == []


# 8 -------------------------------------------------------------------------------------------------------------

@pytest.mark.repositorio  # lê docs/ do checkout; fora da seleção da wheel
def test_decisao_traz_teto_numeradores_e_criterio():
    texto = DECISAO.read_text(encoding="utf-8")
    assert "5% por diploma do núcleo" in texto
    assert "Numerador, no veto por\n   divergência" in texto and "Numerador, na concordância\n   obrigatória" in texto
    criterio = texto.split("7. Critério de adoção, todos exigidos:")[1].split("\n8. ")[0]
    assert re.findall(r"^   ([a-f])\. ", criterio, flags=re.M) == list("abcdef")
