"""`scripts/recortar_stj_integras.py`: o gerador dos recortes, sobre um pacote SINTÉTICO (nenhum texto oficial aqui)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

from tests.zip_util import zip_manual

pytestmark = pytest.mark.repositorio  # lê `scripts/` do checkout: fora da seleção da wheel

DIA = "20230104"


def _mod():
    caminho = Path(__file__).resolve().parents[1] / "scripts" / "recortar_stj_integras.py"
    spec = importlib.util.spec_from_file_location("recortar_stj_integras_teste", caminho)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _original() -> bytes:
    """Original sintético com data de modificação de 2020: o recorte tem de trazer a data fixa de 1980."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dado in ((f"{DIA}/10.txt", "sintético A"), (f"{DIA}/20.txt", "sintético B"), (f"{DIA}/30.txt", "sintético C"),
                           (f"metadados{DIA}.json", '[{"seqDocumento": 10}]')):
            z.writestr(zipfile.ZipInfo(nome, (2020, 5, 5, 10, 30, 12)), dado.encode(), zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _membros(raw: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def test_recorte_mantem_o_json_interno_e_so_os_textos_da_lista_na_ordem_original():
    mod = _mod()
    saida = mod.recortar_zip(_original(), ("30", "10"), DIA)
    assert list(_membros(saida)) == [f"{DIA}/10.txt", f"{DIA}/30.txt", f"metadados{DIA}.json"]
    assert _membros(saida)[f"metadados{DIA}.json"] == b'[{"seqDocumento": 10}]'  # byte a byte
    assert _membros(saida)[f"{DIA}/30.txt"] == "sintético C".encode()


def test_recorte_e_deterministico_e_o_resultado_passa_no_leitor_estrito():
    from freoa_verifica.connectors.stj_integras import nomes_do_zip
    mod = _mod()
    a, b = mod.recortar_zip(_original(), ("10",), DIA), mod.recortar_zip(_original(), ("10",), DIA)
    assert a == b and nomes_do_zip(a) == [f"{DIA}/10.txt", f"metadados{DIA}.json"]
    with zipfile.ZipFile(io.BytesIO(_original())) as z:
        assert {i.date_time for i in z.infolist()} == {(2020, 5, 5, 10, 30, 12)}  # o original NÃO tem a data fixa
    with zipfile.ZipFile(io.BytesIO(a)) as z:
        assert {i.date_time for i in z.infolist()} == {(1980, 1, 1, 0, 0, 0)}


def test_seq_ausente_do_original_e_erro():
    with pytest.raises(ValueError, match="ausente"):
        _mod().recortar_zip(_original(), ("10", "99"), DIA)


def test_a_lista_fixa_do_repositorio_tem_1_2_2_e_3_textos_e_so_digitos():
    escolhidos = _mod().ESCOLHIDOS
    assert [len(v) for v in escolhidos.values()] == [1, 2, 2, 3]
    assert all(s.isdigit() for v in escolhidos.values() for s in v)


def _preparar(mod, monkeypatch, tmp_path, raw=None):
    monkeypatch.setattr(mod, "ESCOLHIDOS", {"2023-s1": ("10", "20")})
    monkeypatch.setattr(mod, "DIAS", {"2023-s1": DIA})
    orig = tmp_path / "orig"
    orig.mkdir()
    raw = _original() if raw is None else raw
    (orig / "stj_integras_2023_s1_textos.zip").write_bytes(raw)
    return orig, raw


def _manifesto(mod, tmp_path, raw, esperado_original=None, esperado_recorte=None, tamanho=None):
    recorte = mod.recortar_zip(_original(), ("10", "20"), DIA, mod.metadados_sinteticos("2023-s1"))
    sha_o = esperado_original or hashlib.sha256(raw).hexdigest()
    caminho = tmp_path / "FIXTURES.json"
    caminho.write_text(json.dumps({"stj_integras_2023_s1_textos": {
        "sha256": hashlib.sha256(b"fixture publicada inventada, de conteudo diferente do recorte").hexdigest(),  # NÃO é o do recorte
        "sha256_recorte_oficial": esperado_recorte or hashlib.sha256(recorte).hexdigest(),
        "proposito": f"recorte (arquivo oficial, sha256 {sha_o}, {len(raw) if tamanho is None else tamanho} bytes, capturado)"}}), encoding="utf-8")
    return caminho, recorte


def test_main_confere_o_recorte_e_o_original_com_o_manifesto(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, recorte = _manifesto(mod, tmp_path, raw)
    assert mod.main([str(orig), str(tmp_path / "saida"), "--manifesto", str(manifesto)]) == 0
    assert (tmp_path / "saida" / "stj_integras_2023_s1_textos.zip").read_bytes() == recorte
    assert json.loads(capsys.readouterr().out)["2023-s1"]["textos_mantidos"] == ["10", "20"]
    assert sorted(p.name for p in (tmp_path / "saida").iterdir()) == ["stj_integras_2023_s1_textos.zip"]  # sem temporário


# sha256 do recorte de `_original()` com ("10", "20") e o JSON de `metadados_sinteticos("2023-s1")`, fixado À MÃO (não vem do
# gerador): é o "hash esperado independente" do recorte oficial, no papel de `sha256_recorte_oficial` do manifesto.
SHA_RECORTE_FIXADO = "78fc9284e9d39bad9b8874d7c96ba2111bf311e683dfc5f450fdd90d87bce241"


def test_recorte_oficial_confere_com_sha256_recorte_oficial_e_nao_com_o_sha256_da_fixture_publicada(monkeypatch, tmp_path):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    publicada = zip_manual({"x.txt": b"fixture publicada com texto inventado, diferente do recorte oficial"})
    recorte_esperado = mod.recortar_zip(raw, ("10", "20"), DIA, mod.metadados_sinteticos("2023-s1"))
    if not _deflate_dos_membros_reproduzido(recorte_esperado):
        pytest.skip("o zlib desta máquina não reproduz o fluxo DEFLATE fixado dos membros da entrada (o hash fixado é o do zlib 1.3.1)")

    def manifesto(sha_recorte):
        caminho = tmp_path / "FIXTURES.json"
        caminho.write_text(json.dumps({"stj_integras_2023_s1_textos": {
            "sha256": hashlib.sha256(publicada).hexdigest(),  # a fixture publicada: conteúdo diferente do recorte oficial
            "sha256_recorte_oficial": sha_recorte,
            "proposito": f"x (arquivo oficial, sha256 {hashlib.sha256(raw).hexdigest()}, {len(raw)} bytes)"}}), encoding="utf-8")
        return caminho

    assert hashlib.sha256(publicada).hexdigest() != SHA_RECORTE_FIXADO
    assert mod.main([str(orig), str(tmp_path / "errado"), "--manifesto", str(manifesto(hashlib.sha256(publicada).hexdigest()))]) == 1
    assert not (tmp_path / "errado").exists()  # o hash da fixture publicada não vale como o do recorte oficial
    assert mod.main([str(orig), str(tmp_path / "ok"), "--manifesto", str(manifesto(SHA_RECORTE_FIXADO))]) == 0
    gravado = (tmp_path / "ok" / "stj_integras_2023_s1_textos.zip").read_bytes()
    assert hashlib.sha256(gravado).hexdigest() == SHA_RECORTE_FIXADO and gravado == recorte_esperado


def test_manifesto_sem_sha256_recorte_oficial_nao_grava(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    caminho = tmp_path / "FIXTURES.json"
    caminho.write_text(json.dumps({"stj_integras_2023_s1_textos": {
        "sha256": "0" * 64, "proposito": f"x (arquivo oficial, sha256 {hashlib.sha256(raw).hexdigest()}, {len(raw)} bytes)"}}), encoding="utf-8")
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(caminho)]) == 1
    assert "sha256_recorte_oficial" in capsys.readouterr().err and not (tmp_path / "s").exists()


def test_sem_manifesto_o_script_nao_roda():
    with pytest.raises(SystemExit) as exc:
        _mod().main(["a", "b"])
    assert exc.value.code == 2


def test_original_com_sha256_ou_tamanho_diferente_e_recusado_antes_de_abrir_o_zip(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    abertos = []
    real = mod.recortar_zip

    def espiao(*a, **k):
        abertos.append(a)  # não deve ser chamado com o original divergente
        return real(*a, **k)

    monkeypatch.setattr(mod, "recortar_zip", espiao)
    manifesto, _ = _manifesto(mod, tmp_path, raw, esperado_original="0" * 64)
    abertos.clear()
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(manifesto)]) == 1
    assert abertos == [] and "original diferem do manifesto" in capsys.readouterr().err
    assert not (tmp_path / "s").exists()
    manifesto, _ = _manifesto(mod, tmp_path, raw, tamanho=len(raw) + 1)  # sha256 certo, tamanho declarado errado
    abertos.clear()
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(manifesto)]) == 1 and abertos == []


def _espiar_leituras(monkeypatch, alvo: Path) -> list[str]:
    """Registra toda abertura ou leitura de bytes do arquivo `alvo` (por `Path.open` e `Path.read_bytes`); delega ao real."""
    lidos: list[str] = []
    real_open, real_bytes = Path.open, Path.read_bytes

    def abrir(self, *a, **k):
        if self == alvo:
            lidos.append("open")
        return real_open(self, *a, **k)

    def ler(self):
        if self == alvo:
            lidos.append("read_bytes")
        return real_bytes(self)

    monkeypatch.setattr(Path, "open", abrir)
    monkeypatch.setattr(Path, "read_bytes", ler)
    return lidos


def test_tamanho_do_original_e_conferido_pelo_stat_antes_de_ler_um_byte(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw, tamanho=len(raw) + 1)  # sha256 certo, tamanho declarado errado
    lidos = _espiar_leituras(monkeypatch, orig / "stj_integras_2023_s1_textos.zip")
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(manifesto)]) == 1
    assert lidos == [] and "tamanho ou sha256 do original diferem do manifesto" in capsys.readouterr().err
    assert not (tmp_path / "s").exists()


def test_original_acima_do_teto_e_recusado_pelo_stat_sem_ler(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)  # tamanho e sha256 conferem, mas o teto é menor
    monkeypatch.setattr(mod, "MAX_ORIGINAL", len(raw) - 1)
    lidos = _espiar_leituras(monkeypatch, orig / "stj_integras_2023_s1_textos.zip")
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(manifesto)]) == 1
    assert lidos == [] and "limite de tamanho" in capsys.readouterr().err


def test_com_o_tamanho_certo_o_original_e_lido_so_depois_e_o_sha256_ainda_decide(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw, esperado_original="0" * 64)  # tamanho certo, sha256 errado
    lidos = _espiar_leituras(monkeypatch, orig / "stj_integras_2023_s1_textos.zip")
    assert mod.main([str(orig), str(tmp_path / "s"), "--manifesto", str(manifesto)]) == 1
    assert lidos and "tamanho ou sha256 do original diferem do manifesto" in capsys.readouterr().err


def test_so_os_nomes_exatos_esperados_entram_no_recorte():
    mod = _mod()
    z = zip_manual({
        f"{DIA}/10.txt": b"a", "../../fora.sh": b"x", "outra/10.txt": b"y", f"{DIA}/sub/10.txt": b"z",
        f"x/{DIA}/10.txt": b"w", "10.txt": b"r", "metadados20230105.json": b"[]", f"{DIA}/99.txt": b"n",
        f"metadados{DIA}.json": b"[]",
    })
    saida = mod.recortar_zip(z, ("10",), DIA)
    assert list(_membros(saida)) == [f"{DIA}/10.txt", f"metadados{DIA}.json"]
    raiz = mod.recortar_zip(zip_manual({"10.txt": b"a", f"{DIA}/10.txt": b"b", "20.txt": b"c"}), ("10",), None)
    assert list(_membros(raiz)) == ["10.txt"]


def test_membro_esperado_repetido_ou_grande_demais_e_erro(monkeypatch):
    mod = _mod()
    z = zip_manual({f"{DIA}/10.txt": b"a", f"{DIA}/11.txt": b"b", f"metadados{DIA}.json": b"[]"}).replace(b"11.txt", b"10.txt")
    with pytest.raises(ValueError, match="repetido"):
        mod.recortar_zip(z, ("10",), DIA)
    monkeypatch.setattr(mod, "MAX_MEMBRO", 3)
    with pytest.raises(ValueError, match="limite"):
        mod.recortar_zip(_original(), ("10",), DIA)
    monkeypatch.setattr(mod, "MAX_MEMBRO", 5 * 1024 * 1024)
    monkeypatch.setattr(mod, "MAX_ORIGINAL", 10)
    with pytest.raises(ValueError, match="limite"):
        mod.recortar_zip(_original(), ("10",), DIA)


# ---- o recorte é idêntico em qualquer plataforma: `create_system` fixo, conferido contra o hash PUBLICADO ----------------
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PASTAS = ("2022-s2", "2023-s1", "2023-s2", "2024-s2")


def _e_o_original(entrada: dict, bruto: bytes) -> bool:
    """O ZIP do repositório é o ORIGINAL oficial? Só se o seu sha256 for o que o propósito da fixture registra."""
    original = re.search(r"sha256 ([0-9a-f]{64})", entrada.get("proposito", ""))
    return bool(original) and hashlib.sha256(bruto).hexdigest() == original.group(1)


def _publicado(pasta: str, mod=None) -> tuple[bytes, str]:
    """(bytes do ZIP publicado, sha256 que o MANIFESTO declara para ele); nada vem do gerador.

    Só vale para o ZIP de textos INVENTADOS publicado, na disposição da lista fixa. O teste PULA, com a razão, apenas quando `_e_o_original` (sha256 do ORIGINAL registrado no
    propósito da fixture); em qualquer outro caso o ZIP tem de ter os membros da lista fixa DO GERADOR EM USO (`mod`; falha,
    não pula) e as comparações de estrutura e de hash rodam e acusam a divergência."""
    mod = mod or _mod()
    manifesto = json.loads((FIXTURES / "FIXTURES.json").read_text(encoding="utf-8"))
    chave = f"stj_integras_{pasta.replace('-', '_')}_textos"
    bruto = (FIXTURES / manifesto[chave]["file"]).read_bytes()
    assert hashlib.sha256(bruto).hexdigest() == manifesto[chave]["sha256"]  # o arquivo é o que o manifesto diz
    if _e_o_original(manifesto[chave], bruto):
        pytest.skip(f"o ZIP de {pasta} é o ORIGINAL oficial (sha256 do propósito): estes testes são do recorte")
    with zipfile.ZipFile(io.BytesIO(bruto)) as z:
        nomes = sorted(i.filename for i in z.infolist())
    esperados = sorted(mod.nomes_esperados(mod.ESCOLHIDOS[pasta], mod.DIAS[pasta]))
    assert nomes == esperados, f"o ZIP de {pasta} não é o recorte da lista fixa do gerador (esperados: {esperados})"
    return bruto, manifesto[chave]["sha256"]


def _publicado_sem_pular(pasta: str, mod=None) -> tuple[bytes, str]:
    """Para os testes do critério de pulo: um pulo aqui é FALHA (o ZIP do repositório não é o original)."""
    try:
        return _publicado(pasta, mod)
    except pytest.skip.Exception as exc:
        pytest.fail(f"pulo indevido: {exc}")


def _controlado(monkeypatch, tmp_path, *, original: bool):
    """Recorte CONTROLADO no tmp_path (independe das fixtures publicadas, que o mantenedor pode trocar pelo original).

    `original=True`: o ZIP registrado é o próprio ORIGINAL sintético e o propósito leva o sha256 dele (caso hipotético: o roteiro manda guardar o recorte oficial FORA do repositório);
    `original=False`: o ZIP é o recorte e o propósito leva o sha256 do original (que ele não é). Devolve o gerador em uso."""
    mod = _mod()
    monkeypatch.setitem(mod.ESCOLHIDOS, "2023-s1", ("10",))
    monkeypatch.setitem(mod.DIAS, "2023-s1", DIA)
    original_zip = _original()
    registrado = original_zip if original else mod.recortar_zip(original_zip, ("10",), DIA, mod.metadados_sinteticos("2023-s1"))
    (tmp_path / "o.zip").write_bytes(registrado)
    (tmp_path / "FIXTURES.json").write_text(json.dumps({"stj_integras_2023_s1_textos": {
        "file": "o.zip", "sha256": hashlib.sha256(registrado).hexdigest(),
        "proposito": f"recorte de x.zip (arquivo oficial, sha256 {hashlib.sha256(original_zip).hexdigest()}, 9 bytes)"}}),
        encoding="utf-8")
    monkeypatch.setitem(globals(), "FIXTURES", tmp_path)
    return mod


def test_o_original_registrado_faz_o_teste_pular_e_nenhum_outro_falhar(monkeypatch, tmp_path):
    # simula, sem tocar nas fixtures publicadas, o caso hipotético de um ZIP com o sha256 do original no propósito (o roteiro manda guardar o recorte oficial fora do repositório)
    mod = _controlado(monkeypatch, tmp_path, original=True)
    with pytest.raises(pytest.skip.Exception, match="ORIGINAL"):
        _publicado("2023-s1", mod)


def test_o_recorte_controlado_nao_e_o_original_e_nunca_pula(monkeypatch, tmp_path):
    mod = _controlado(monkeypatch, tmp_path, original=False)
    bruto, sha = _publicado_sem_pular("2023-s1", mod)  # pular aqui é FALHA (mutação "pula sempre que parecer original")
    assert sha == hashlib.sha256(bruto).hexdigest()
    entrada = json.loads((tmp_path / "FIXTURES.json").read_text(encoding="utf-8"))["stj_integras_2023_s1_textos"]
    assert not _e_o_original(entrada, bruto)


def test_um_zip_qualquer_nao_conta_como_original_e_falha_em_vez_de_pular(monkeypatch, tmp_path):
    mod = _controlado(monkeypatch, tmp_path, original=False)
    (tmp_path / "o.zip").write_bytes(zip_manual({"x": b"a"}))
    manifesto = json.loads((tmp_path / "FIXTURES.json").read_text(encoding="utf-8"))
    manifesto["stj_integras_2023_s1_textos"]["sha256"] = hashlib.sha256(zip_manual({"x": b"a"})).hexdigest()
    (tmp_path / "FIXTURES.json").write_text(json.dumps(manifesto), encoding="utf-8")
    with pytest.raises(AssertionError, match="não é o recorte da lista fixa"):  # nem pula (pulo vira falha), nem passa
        _publicado_sem_pular("2023-s1", mod)


def test_trocar_um_seq_da_lista_fixa_nao_pula_e_o_recorte_deixa_de_bater(monkeypatch, tmp_path):
    # recorte CONTROLADO em tmp_path: trocar a fixture publicada por outro ZIP não muda este teste
    mod = _controlado(monkeypatch, tmp_path, original=False)
    monkeypatch.setitem(mod.ESCOLHIDOS, "2023-s1", ("11",))
    with pytest.raises(AssertionError, match="não é o recorte da lista fixa") as exc:  # o módulo recebido é o que vale
        _publicado_sem_pular("2023-s1", mod)  # um pulo aqui (por um `skip` no lugar da asserção) é FALHA
    # a mensagem cita o seq da TROCA feita aqui (11), não o da lista real: se `_publicado` recarregasse o módulo, citaria a real
    esperados = str(exc.value).split("(esperados: ", 1)[1].split(")", 1)[0]
    assert f"{DIA}/11.txt" in esperados and f"{DIA}/10.txt" not in esperados


def _como_windows(monkeypatch):
    """O `zipfile` no Windows grava `create_system = 0` por padrão; aqui todo `ZipInfo` nasce assim."""
    original = zipfile.ZipInfo.__init__

    def init(self, *a, **k):
        original(self, *a, **k)
        self.create_system = 0

    monkeypatch.setattr(zipfile.ZipInfo, "__init__", init)


def _estrutura(raw: bytes) -> list[tuple]:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return [(i.filename, i.create_system, i.external_attr, i.date_time, i.flag_bits, i.compress_type, i.CRC,
                 i.file_size, i.extract_version, i.create_version) for i in z.infolist()]


def _deflate_de(dados: bytes) -> bytes:
    c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
    return c.compress(dados) + c.flush()


def _deflate_reproduzido(raw: bytes) -> bool:
    """A zlib desta máquina reproduz o fluxo DEFLATE de CADA membro de `raw`, o ZIP PUBLICADO (gravado por quem o gerou)?
    Compara o fluxo já gravado no ZIP com a recompressão local do mesmo membro (zlib-ng, por exemplo, não reproduz)."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for i in z.infolist():
            # o cabeçalho local pode ter extra: lê os tamanhos do nome e do extra do próprio cabeçalho
            nome_n, extra_n = struct.unpack("<HH", raw[i.header_offset + 26:i.header_offset + 30])
            inicio = i.header_offset + 30 + nome_n + extra_n
            if raw[inicio:inicio + i.compress_size] != _deflate_de(z.read(i)):
                return False
    return True


# Referência do caso da CLI (entrada SINTÉTICA de `_original()`, membros do recorte de ("10", "20") com o JSON de
# `metadados_sinteticos("2023-s1")`): sha256 do fluxo DEFLATE bruto de cada membro, fixado à mão (zlib 1.3.1). O recorte gerado
# agora não serve de referência de si mesmo.
_DEFLATE_FIXADO_DOS_MEMBROS = {
    f"{DIA}/10.txt": "555c8c47090022243595b19d62c8ccd111799605a8e3c27b69f9968c5e36c6dd",
    f"{DIA}/20.txt": "ca2889a8b7f7060729977c6979a9d74310935c6f353aded42e6df7f066e21c86",
    f"metadados{DIA}.json": "1b65c21cc151218ffb87a27ef6c20693c22f40b310357d04c38fbba87b03d515",
}


def _deflate_dos_membros_reproduzido(recorte: bytes) -> bool:
    """A zlib local reproduz, para cada membro do recorte da entrada sintética, o fluxo DEFLATE fixado à mão?"""
    membros = _membros(recorte)
    return set(membros) == set(_DEFLATE_FIXADO_DOS_MEMBROS) and all(
        hashlib.sha256(_deflate_de(d)).hexdigest() == _DEFLATE_FIXADO_DOS_MEMBROS[n] for n, d in membros.items())


def _interno(mod, pasta):
    return mod.metadados_sinteticos(pasta) if pasta in mod._SINTETICOS else None


@pytest.mark.parametrize("pasta", PASTAS)
@pytest.mark.parametrize("windows", [False, True])
def test_o_recorte_regenerado_tem_a_estrutura_publicada_em_qualquer_plataforma(monkeypatch, pasta, windows):
    mod = _mod()
    publicado, _ = _publicado(pasta)
    if windows:
        _como_windows(monkeypatch)
    novo = mod.recortar_zip(publicado, mod.ESCOLHIDOS[pasta], mod.DIAS[pasta], _interno(mod, pasta))
    assert _estrutura(novo) == _estrutura(publicado)
    assert {i[1] for i in _estrutura(novo)} == {3}  # `create_system` fixo em 3, o dos recortes publicados


@pytest.mark.parametrize("pasta", PASTAS)
@pytest.mark.parametrize("windows", [False, True])
def test_o_sha256_do_recorte_regenerado_e_o_publicado_no_manifesto(monkeypatch, pasta, windows):
    mod = _mod()
    publicado, sha_manifesto = _publicado(pasta)
    if not _deflate_reproduzido(publicado):
        pytest.skip("o zlib desta máquina não reproduz o fluxo DEFLATE dos recortes (a estrutura é conferida acima)")
    if windows:
        _como_windows(monkeypatch)
    novo = mod.recortar_zip(publicado, mod.ESCOLHIDOS[pasta], mod.DIAS[pasta], _interno(mod, pasta))
    assert hashlib.sha256(novo).hexdigest() == sha_manifesto  # o do MANIFESTO, não o de uma segunda chamada do gerador


def test_nada_e_gravado_se_a_conferencia_final_diverge(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw, esperado_recorte="0" * 64)
    saida = tmp_path / "saida"
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 1
    assert "recorte difere do manifesto" in capsys.readouterr().err
    assert not saida.exists() or list(saida.iterdir()) == []


@pytest.mark.parametrize("relativo", [".", "sub", "../orig"])
def test_saida_igual_ou_dentro_do_diretorio_dos_originais_e_recusada(monkeypatch, tmp_path, relativo):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)
    with pytest.raises(SystemExit):
        mod.main([str(orig), str(orig / relativo), "--manifesto", str(manifesto)])
    assert not (orig / "sub").exists()


def test_original_ausente_sai_com_1(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)
    (orig / "stj_integras_2023_s1_textos.zip").unlink()
    assert mod.main([str(orig), str(tmp_path / "s2"), "--manifesto", str(manifesto)]) == 1
    assert "original ausente" in capsys.readouterr().err


# ---- a saída nunca sobrescreve o que já está lá (uma pasta de capturas oficiais, por exemplo) -------------------------
def test_destino_existente_com_outros_bytes_e_recusado_sem_gravar_nada_e_sem_temporario(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    saida.mkdir()
    alheio = saida / "stj_integras_2023_s1_textos.zip"
    alheio.write_bytes(b"captura oficial de outra pasta")
    recibo = saida / "stj_integras_2023_s1_textos.captura.json"
    recibo.write_bytes(b"recibo dos bytes oficiais")
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 1
    err = capsys.readouterr().err
    assert "destino já existe com outro conteúdo (stj_integras_2023_s1_textos.zip)" in err
    assert alheio.read_bytes() == b"captura oficial de outra pasta" and recibo.read_bytes() == b"recibo dos bytes oficiais"
    assert sorted(p.name for p in saida.iterdir()) == [recibo.name, alheio.name]  # nenhum `.tmp`


def test_recibo_de_captura_na_saida_recusa_mesmo_sem_o_zip_la(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "stj_integras_2023_s1_textos.captura.json").write_bytes(b"recibo")
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 1
    assert "recibo de captura" in capsys.readouterr().err
    assert sorted(p.name for p in saida.iterdir()) == ["stj_integras_2023_s1_textos.captura.json"]


def test_destino_que_e_diretorio_ou_link_e_recusado(monkeypatch, tmp_path, capsys):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, recorte = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "stj_integras_2023_s1_textos.zip").mkdir()
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 1
    assert "destino já existe com outro conteúdo" in capsys.readouterr().err
    (saida / "stj_integras_2023_s1_textos.zip").rmdir()
    (tmp_path / "fora.zip").write_bytes(recorte)  # link para um arquivo com os MESMOS bytes: ainda assim não é arquivo comum
    try:
        (saida / "stj_integras_2023_s1_textos.zip").symlink_to(tmp_path / "fora.zip")
    except (OSError, NotImplementedError):  # Windows sem privilégio de link simbólico
        pytest.skip("sem link simbólico neste ambiente")
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 1
    assert "destino já existe com outro conteúdo" in capsys.readouterr().err
    assert (tmp_path / "fora.zip").read_bytes() == recorte


def test_arquivo_comum_com_o_nome_do_temporario_antigo_nao_e_truncado(monkeypatch, tmp_path):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, recorte = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    saida.mkdir()
    guardado = saida / ".stj_integras_2023_s1_textos.zip.tmp"
    guardado.write_bytes(b"bytes que o operador guardou")
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 0
    assert guardado.read_bytes() == b"bytes que o operador guardou"
    assert (saida / "stj_integras_2023_s1_textos.zip").read_bytes() == recorte
    assert sorted(p.name for p in saida.iterdir()) == [guardado.name, "stj_integras_2023_s1_textos.zip"]


def test_falha_ao_publicar_remove_os_temporarios_desta_execucao(monkeypatch, tmp_path):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, _ = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    saida.mkdir()
    alheio = saida / ".alheio.tmp"
    alheio.write_bytes(b"x")

    def falha(*_a, **_k):
        raise OSError("falha ao renomear")

    monkeypatch.setattr(mod.os, "replace", falha)
    with pytest.raises(OSError):
        mod.main([str(orig), str(saida), "--manifesto", str(manifesto)])
    assert sorted(p.name for p in saida.iterdir()) == [alheio.name]


def test_destino_identico_ao_recorte_segue_funcionando_e_nao_regrava(monkeypatch, tmp_path):
    mod = _mod()
    orig, raw = _preparar(mod, monkeypatch, tmp_path)
    manifesto, recorte = _manifesto(mod, tmp_path, raw)
    saida = tmp_path / "saida"
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 0
    destino = saida / "stj_integras_2023_s1_textos.zip"
    antes = destino.stat().st_ino
    monkeypatch.setattr(mod.os, "replace", lambda *a, **k: pytest.fail("regravou um destino idêntico"))
    assert mod.main([str(orig), str(saida), "--manifesto", str(manifesto)]) == 0
    assert destino.read_bytes() == recorte and destino.stat().st_ino == antes
    assert sorted(p.name for p in saida.iterdir()) == [destino.name]


# ---- o JSON interno é inventado e igual ao externo da fixture; os textos do ZIP são inventados -------------------------
RAIZ_FIX = Path(__file__).parent / "fixtures" / "stj_integras"


def _json_de_cada_pacote():
    """(rótulo, bytes do JSON, seqs dos textos do ZIP vizinho) de TODAS as pastas e da raiz, mais o JSON interno de cada ZIP."""
    achados = []
    pares = [("raiz", RAIZ_FIX / "metadados.json", RAIZ_FIX / "textos.zip")]
    pares += [(p, RAIZ_FIX / p / f"stj_integras_{p.replace('-', '_')}_metadados.json",
               RAIZ_FIX / p / f"stj_integras_{p.replace('-', '_')}_textos.zip") for p in PASTAS]
    for rotulo, meta, zip_ in pares:
        membros = _membros(zip_.read_bytes())
        seqs = {n.rsplit("/", 1)[-1][:-4] for n in membros if n.endswith(".txt")}
        achados.append((rotulo, meta.read_bytes(), seqs))
        achados += [(f"{rotulo}:interno", d, seqs) for n, d in membros.items() if n.endswith(".json")]
    return achados


@pytest.mark.parametrize("rotulo, dados, seqs_com_texto", _json_de_cada_pacote(), ids=lambda v: v if isinstance(v, str) else "")
def test_todo_metadado_do_repositorio_e_inventado_sem_relator_processo_ou_registro_reais(rotulo, dados, seqs_com_texto):
    itens = json.loads(dados.decode("utf-8"))
    assert itens
    for it in itens:
        seq = it.get("seqDocumento", it.get("SeqDocumento"))
        ministro = it.get("ministro", it.get("NM_MINISTRO"))
        assert ministro.startswith("RELATOR FICTÍCIO"), rotulo
        assert it["processo"].split()[1].startswith("9000"), rotulo  # processo fictício
        assert it["numeroRegistro"].startswith("2099"), rotulo  # registro fictício
        assert str(seq) in seqs_com_texto or seq >= 910000000, (rotulo, "seqDocumento real de item sem texto mantido")


@pytest.mark.parametrize("pasta", ("2022-s2", "2023-s1", "2023-s2"))
def test_o_json_interno_do_zip_e_o_sintetico_e_igual_ao_externo_da_fixture(pasta):
    mod = _mod()
    publicado, _ = _publicado(pasta)
    interno = _membros(publicado)[f"metadados{mod.DIAS[pasta]}.json"]
    externo = (RAIZ_FIX / pasta / f"stj_integras_{pasta.replace('-', '_')}_metadados.json").read_bytes()
    assert interno == externo == mod.metadados_sinteticos(pasta)


def test_a_troca_do_json_interno_so_altera_esse_membro_e_e_deterministica():
    mod = _mod()
    orig = _original()
    sem = mod.recortar_zip(orig, ("10",), DIA)
    com = mod.recortar_zip(orig, ("10",), DIA, b'[{"seqDocumento": 10, "x": 1}]')
    assert com == mod.recortar_zip(orig, ("10",), DIA, b'[{"seqDocumento": 10, "x": 1}]')
    a, b = _membros(sem), _membros(com)
    assert a[f"{DIA}/10.txt"] == b[f"{DIA}/10.txt"] and list(a) == list(b)
    assert b[f"metadados{DIA}.json"] == b'[{"seqDocumento": 10, "x": 1}]' != a[f"metadados{DIA}.json"]
