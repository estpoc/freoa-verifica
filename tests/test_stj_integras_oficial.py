"""Leitura dos RECORTES da captura oficial do STJ (`tests/fixtures/stj_integras_oficial/<aaaa-sN>/`).

Cada recorte é o ZIP oficial recapturado em 11/12/2026 (pelo portão do STJ; recibo embutido no manifesto) sem os textos fora
de `textos_mantidos`, com texto real dos mantidos. Os metadados que o acompanham são os inventados de `stj_integras/`
(o JSON interno do ZIP em subpasta é o inventado). As fixtures sintéticas de `tests/fixtures/stj_integras/` não mudam e têm
os testes de `test_stj_integras_epocas.py`.
"""

import hashlib
import io
import json
import zipfile

import pytest

from freoa_verifica.connectors.stj_integras_epocas import EPOCA_2022_2023, EPOCA_ATUAL, ler_pacote
from tests.fixture_util import FIXTURES_DIR, load_meta

RAIZ = FIXTURES_DIR / "stj_integras_oficial"
# pasta -> (época, disposição, dia do pacote em AAAAMMDD ou None, seqDocumento do recorte)
PASTAS = {
    "2022-s2": (EPOCA_2022_2023, "subpasta_data", "20221223", {"174210849"}),
    "2023-s1": (EPOCA_2022_2023, "subpasta_data", "20230104", {"173947926", "174252854"}),
    "2023-s2": (EPOCA_2022_2023, "subpasta_data", "20230711", {"196379197", "198138898"}),
    "2024-s2": (EPOCA_ATUAL, "raiz", None, {"285998080", "289406858", "289486810"}),
}
# Declarados nas fixtures sintéticas de `stj_integras/` (descrição de cada entrada): o original recapturado tem de coincidir.
ORIGINAL_DECLARADO = {
    "2022-s2": ("60410befc0ba5c354fba6223e27f0165d51fc112f0d22e396152378728f6647e", 157731),
    "2023-s1": ("c35baccaeea8ee6d63b64a1b3a640951e865fe00a671968b2fe7c7dd1903a69f", 38663),
    "2023-s2": ("e02c58e35f73b5449a06ffa9d2e6cde38c2b206b3ac495cbd5fca043c5373fde", 31495),
    "2024-s2": ("e21853fe5457484da74aecbce632dbdd68d691a4dec78c91241b50833d2ca134", 1388960),
}


def _chaves(pasta: str) -> tuple[str, str]:
    k = pasta.replace("-", "_")
    return f"stj_oficial_{k}_textos", f"stj_oficial_{k}_metadados"


def _bytes(pasta: str) -> tuple[bytes, bytes]:
    texto, meta = _chaves(pasta)
    return ((RAIZ / pasta / f"{texto}.zip").read_bytes(), (RAIZ / pasta / f"{meta}.json").read_bytes())


def _membros(zip_bytes: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


@pytest.mark.parametrize("pasta", PASTAS)
def test_recorte_oficial_e_lido_na_epoca_e_na_disposicao_certas(pasta):
    epoca, disposicao, dia, seqs = PASTAS[pasta]
    zip_bytes, metadados = _bytes(pasta)
    pac = ler_pacote(metadados, zip_bytes, content_type="application/json")
    assert pac.epoca == epoca and pac.disposicao == disposicao
    assert not pac.recusas and not pac.textos_recusados
    assert set(pac.textos) == seqs and seqs <= {i.seq for i in pac.itens}
    if dia is not None:
        assert {i.metadados["dataPublicacao"].replace("-", "") for i in pac.itens} == {dia}
        assert _membros(zip_bytes)[f"metadados{dia}.json"] == metadados  # JSON interno idêntico ao externo
    else:
        assert "dataDistribuição" in pac.itens[0].metadados  # chave própria da época atual


@pytest.mark.parametrize("pasta", PASTAS)
def test_texto_do_recorte_oficial_tem_o_marcador_do_tipo_e_o_hash_dos_bytes_do_membro(pasta):
    zip_bytes, metadados = _bytes(pasta)
    pac = ler_pacote(metadados, zip_bytes)
    tipos = {i.seq: i.metadados["tipoDocumento"] for i in pac.itens}
    brutos = {n.rsplit("/", 1)[-1][:-4]: d for n, d in _membros(zip_bytes).items() if n.endswith(".txt")}
    assert set(brutos) == set(pac.textos)
    for seq, (texto, sha) in pac.textos.items():
        assert sha == hashlib.sha256(brutos[seq]).hexdigest()
        assert texto is not None and texto.startswith(tipos[seq])  # texto real, não os inventados
        assert len(texto) > 150
        assert texto == brutos[seq].decode("utf-8")  # confronto integral: nenhum conteúdo perdido, truncado ou alterado
    # o recorte oficial tem texto real: não é o ZIP inventado publicado em `stj_integras/`
    inventado = (FIXTURES_DIR / "stj_integras" / pasta / f"stj_integras_{pasta.replace('-', '_')}_textos.zip").read_bytes()
    assert zip_bytes != inventado


def test_recortes_oficiais_incluem_decisao_monocratica_e_acordao():
    tipos = set()
    for pasta in PASTAS:
        zip_bytes, metadados = _bytes(pasta)
        pac = ler_pacote(metadados, zip_bytes)
        tipos |= {i.metadados["tipoDocumento"] for i in pac.itens if i.seq in pac.textos}
    assert tipos == {"ACÓRDÃO", "DECISÃO"}


@pytest.mark.parametrize("pasta", PASTAS)
def test_manifesto_do_recorte_oficial_referencia_o_recibo_e_o_original_declarado(pasta):
    meta = load_meta()
    chave_texto, chave_meta = _chaves(pasta)
    e = meta[chave_texto]
    assert not chave_texto.startswith("stj_integras_")  # o prefixo das sintéticas nunca leva `captura_real`
    assert e["categoria"] == "captura_real" and e["origem_metadados"] == "recorte_de_captura_oficial"
    assert meta[chave_meta]["categoria"] == "sintetica"  # os metadados NÃO são os oficiais
    r = e["recorte_de_captura_oficial"]
    recibo = r["recibo_original"]
    assert (r["original_sha256"], r["original_bytes"]) == ORIGINAL_DECLARADO[pasta]  # nenhuma divergência da declarada
    assert (recibo["sha256"], recibo["bytes"]) == ORIGINAL_DECLARADO[pasta]
    assert recibo["status"] == 200 and recibo["sonda"] is True and recibo["unavailable"] is False
    assert recibo["conector"] == "stj" and recibo["metodo"] == "GET" and "/api/" not in recibo["url"]
    assert recibo["user_agent"].startswith("freoa-verifica/") and recibo["url"].startswith("https://dadosabertos.web.stj.jus.br/")
    assert (e["url"], e["url_final"], e["status"], e["capturado_em"]) == (
        recibo["url"], recibo["url_final"], recibo["status"], recibo["capturado_em"])
    arquivo = (FIXTURES_DIR / r["recibo_arquivo"]).read_bytes()  # o recibo da captura, byte a byte
    assert hashlib.sha256(arquivo).hexdigest() == r["recibo_sha256"] == meta[f"{chave_texto}__captura"]["sha256"]
    assert json.loads(arquivo.decode("utf-8")) == recibo and meta[f"{chave_texto}__captura"]["descreve"] == chave_texto
    assert set(r["textos_mantidos"]) == PASTAS[pasta][3]
    assert e["sha256"] != r["original_sha256"]  # o hash da entrada é o do recorte, não o do original
