"""Leitura dos pacotes de íntegras do STJ (decisão 0044 do ramo `feat/stj-integras-1.4`): metadados, ZIP estrito e limites.

Portado de `tests/test_stj_integras.py` do ramo `feat/stj-integras-1.4`, sem os testes do vínculo com espelho
(`combinar`), que ficam com ele. Os testes de leitura não mudaram de expectativa; onde o original chamava `combinar`
só para exercer a leitura, o teste chama a própria leitura.
"""

import hashlib
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from freoa_verifica.connectors.stj_integras import (
    IntegrasInvalidas, MAX_RAZAO, ler_metadados, ler_textos, ler_textos_detalhado)
from tests.zip_util import zip_manual as _zip_manual

FIX = Path(__file__).parent / "fixtures" / "stj_integras"
MD = (FIX / "metadados.json").read_bytes()
ZB = (FIX / "textos.zip").read_bytes()


def _zip(entradas: dict[str, bytes], metodo=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", metodo) as z:
        for nome, dado in entradas.items():
            z.writestr(nome, dado)
    return buf.getvalue()


M = json.loads(MD.decode("utf-8"))
# fixtures sintéticas (textos inventados na disposição da amostra de 08/10/2026; ver FIXTURES.json): um acórdão e uma decisão
# monocrática. O par NÃO é idêntico ao do ramo `feat/stj-integras-1.4`: o item do REsp que o ramo trazia como
# primeiro foi retirado com o seu texto.
EMS = "Ementa inventada para o teste de leitura. " + "Tese sintética da ementa. " * 8
ABERTURA = ("ACÓRDÃO<br>Abertura inventada para o teste: texto genérico, sem relação com decisão real, "
            "escrito só para exercitar a leitura e a conferência de tamanho e de CRC.<br>EMENTA<br>").encode("utf-8") + EMS.encode("utf-8") + \
    "<br>RELATÓRIO<br>Relatório do caso.".encode("utf-8")


@pytest.mark.parametrize("nome", ["../1.txt", "a/1.txt", "C:\\1.txt", "x.txt", "1.exe"])
def test_zip_slip_e_nomes_inesperados_recusados(nome):
    with pytest.raises(IntegrasInvalidas):
        ler_textos(_zip({nome: b"x"}))


def test_bomba_de_compressao_recusada():
    with pytest.raises(IntegrasInvalidas, match="razao"):
        ler_textos(_zip({"1.txt": b"0" * int(MAX_RAZAO * 1000)}))


def test_zip_corrompido():
    with pytest.raises(IntegrasInvalidas, match="zip_invalido"):
        ler_textos(b"nao e zip")
    assert ler_textos(_zip({"1.txt": b"a"}, zipfile.ZIP_STORED)) == {"1": ("a", hashlib.sha256(b"a").hexdigest())}
    with pytest.raises(IntegrasInvalidas):
        ler_textos(_zip({"1.txt\n": b"a"}))
    with pytest.raises(IntegrasInvalidas):
        ler_textos(_zip({"\u0661.txt": b"a"}))



def _forjar_tamanho(raw: bytes, falso: bytes) -> bytes:
    """Troca, nos cabeçalhos local e central, tamanho descompactado e CRC pelos de `falso`."""
    buf = bytearray(raw)
    crc, tam = struct.pack("<I", zlib.crc32(falso)), struct.pack("<I", len(falso))
    buf[14:18], buf[22:26] = crc, tam
    c = buf.index(b"PK\x01\x02")
    buf[c + 16:c + 20], buf[c + 24:c + 28] = crc, tam
    return bytes(buf)


@pytest.mark.parametrize("metodo", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_tamanho_e_crc_forjados_recusados(metodo):
    real = ABERTURA * 50
    forjado = _forjar_tamanho(_zip({"1.txt": real}, metodo), real[:10])
    assert zipfile.ZipFile(io.BytesIO(forjado)).read("1.txt") == real[:10]  # zipfile aceita o prefixo
    with pytest.raises(IntegrasInvalidas):
        ler_textos(forjado)


@pytest.mark.parametrize("nome", ["d/", "../escape/"])
def test_diretorio_recusado(nome):
    with pytest.raises(IntegrasInvalidas):
        ler_textos(_zip({nome: b"", "1.txt": b"a"}))


def test_nome_com_nul_e_recusado_mesmo_quando_o_zipfile_o_trunca_para_um_nome_valido():
    # montado por BYTES BRUTOS (`zip_manual`), sem o escritor do `zipfile`, que já trunca o nome no NUL ao gravar. Um único
    # membro: não há segundo `1.txt` que recuse por duplicata. O `zipfile` LEITOR trunca `1.txt\x00evil` para `1.txt`
    # (nome aceito pelo formato); só a conferência do nome original (`orig_filename` diferente de `filename`, ou com NUL) recusa. Retirada ela, este teste falha
    # (verificado).
    z = _zip_manual({"1.txt\x00evil": b"x"})
    info, = zipfile.ZipFile(io.BytesIO(z)).infolist()
    assert info.filename == "1.txt" and info.orig_filename == "1.txt\x00evil"  # o ZIP é o que o teste diz que é
    assert b"1.txt\x00evil" in z and z.count(b"PK\x03\x04") == 1
    with pytest.raises(IntegrasInvalidas, match="zip_nome_inesperado"):
        ler_textos(z)
    with pytest.raises(IntegrasInvalidas, match="zip_nome_inesperado"):
        ler_textos_detalhado(z)


# ---- flags do ZIP: conjunto FECHADO ----
# aceitos: o bit 3 (data descriptor) e o bit 11 (nome UTF-8), que o código portado já trata; o bit 0 (cifra) já recusava.
@pytest.mark.parametrize("bit", [0x2, 0x4, 0x10, 0x20, 0x40, 0x80, 0x100, 0x200, 0x400, 0x1000, 0x2000, 0x4000, 0x8000])
def test_flag_fora_do_conjunto_fechado_recusa_o_recurso_mesmo_igual_no_local_e_no_central(bit):
    # o caso do parecer: bit 5 (compressed patched data) nos dois cabeçalhos; o leitor não aplica patch algum
    z = _zip_manual({"1.txt": TXT}, local={"flags": bit}, central={"flags": bit})
    with pytest.raises(IntegrasInvalidas, match="zip_flags_nao_suportadas"):
        ler_textos_detalhado(z)


@pytest.mark.parametrize("flags", [0x0, 0x8, 0x800, 0x808])
def test_flags_do_conjunto_fechado_seguem_aceitos(flags):
    z = _zip_manual({"1.txt": TXT}, local={"flags": flags}, central={"flags": flags},
                    descritor=(True, None, None, None, 4) if flags & 0x8 else None)
    assert list(ler_textos_detalhado(z)[0]) == ["1"]


def test_cifra_segue_recusada_pelo_motivo_proprio():
    z = _zip_manual({"1.txt": TXT}, local={"flags": 0x1}, central={"flags": 0x1})
    with pytest.raises(IntegrasInvalidas, match="zip_criptografado"):
        ler_textos_detalhado(z)


def _zip_com_modo(nome: str, conteudo: bytes, modo: int, sistema: int = 3) -> bytes:
    """ZIP de um membro com `external_attr` = `modo` << 16 e o sistema de origem dado (3 = Unix)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        zi = zipfile.ZipInfo(nome, (2024, 1, 1, 0, 0, 0))
        zi.create_system = sistema
        zi.external_attr = modo << 16
        z.writestr(zi, conteudo, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


@pytest.mark.parametrize("modo", [0o120777, 0o120644, 0o060644, 0o020644, 0o010644, 0o140644, 0o040755])
def test_membro_que_nao_e_arquivo_regular_recusa_o_recurso(modo):
    # link simbólico, dispositivo, fifo, socket ou diretório marcado no `external_attr` Unix: nunca é texto de decisão
    z = _zip_com_modo("1.txt", b"voto.txt", modo)
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_textos(z)
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_textos_detalhado(z)


@pytest.mark.parametrize("modo, sistema", [
    (0o100644, 3), (0o100600, 3), (0o000644, 3), (0o000600, 3),  # regular, ou sem o tipo (como grava o `zipfile`)
    (0o100666, 0),  # 0x81b6: os 296 membros do ZIP oficial de 2024 (sistema 0)
    (0o000010, 0),  # alto 0x0008: o membro de metadados dos ZIP oficiais de 2022/2023 (sistema 0): nenhum tipo declarado
])
def test_membro_regular_ou_sem_tipo_declarado_segue_aceito(modo, sistema):
    assert list(ler_textos(_zip_com_modo("1.txt", b"texto", modo, sistema))) == ["1"]


@pytest.mark.parametrize("sistema", [0, 3, 5, 7, 10, 19])
@pytest.mark.parametrize("modo", [0o120777, 0o040755, 0o010644, 0o020644, 0o060644, 0o140644])
def test_tipo_nao_regular_recusa_em_qualquer_create_system(modo, sistema):
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_textos(_zip_com_modo("1.txt", b"voto.txt", modo, sistema))


def _zip_com_atributo(nome: str, conteudo: bytes, atributo: int, sistema: int = 0) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        zi = zipfile.ZipInfo(nome, (2024, 1, 1, 0, 0, 0))
        zi.create_system, zi.external_attr = sistema, atributo
        z.writestr(zi, conteudo, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


# atributo DOS (16 bits BAIXOS de `external_attr`): só 0x20 (arquivo) e 0x0 valem; 0x10 (diretório) recusa
@pytest.mark.parametrize("atributo", [0x10, 0x30, 0x11])
@pytest.mark.parametrize("sistema", [0, 3, 10])
def test_membro_com_o_bit_de_diretorio_dos_recusa_o_recurso_em_qualquer_sistema(atributo, sistema):
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_textos(_zip_com_atributo("1.txt", b"", atributo, sistema))


@pytest.mark.parametrize("atributo", [0x01, 0x02, 0x04, 0x08, 0x21, 0x40, 0x80, 0x100])
@pytest.mark.parametrize("sistema", [0, 3])
def test_atributo_dos_fora_do_conjunto_visto_recusa_o_recurso(atributo, sistema):
    # conjunto FECHADO dos 16 bits baixos: só 0x0 e 0x20
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_textos(_zip_com_atributo("1.txt", b"texto", atributo, sistema))


@pytest.mark.parametrize("atributo", [0x0, 0x20])
def test_atributo_dos_de_arquivo_segue_aceito(atributo):
    assert list(ler_textos(_zip_com_atributo("1.txt", b"texto", atributo))) == ["1"]


@pytest.mark.parametrize("conteudo", [b"   ", b"\n\r\n\t", b"\xef\xbb\xbf", b"\x00\x00", b" \xef\xbb\xbf\n\x00 "])
def test_texto_so_de_espaco_bom_ou_nul_tambem_e_recusado_como_vazio(conteudo):
    # texto vazio, ou só de espaço, BOM ou NUL, é recusado
    textos, recusadas = ler_textos_detalhado(_zip_manual({"1.txt": conteudo, "2.txt": TXT}))
    assert list(textos) == ["2"] and recusadas == {"1": "zip_texto_vazio"}


def test_texto_vazio_e_recusado_como_entrada_com_motivo_proprio():
    # medido: nenhum texto dos ZIP oficiais é vazio; vazio não é texto de decisão e não chega como `""` com hash
    textos, recusadas = ler_textos_detalhado(_zip_manual({"1.txt": b"", "2.txt": TXT}))
    assert list(textos) == ["2"] and recusadas == {"1": "zip_texto_vazio"}


def test_membro_nao_regular_recusa_o_recurso_tambem_no_percurso_da_epoca():
    from freoa_verifica.connectors.stj_integras_epocas import ler_pacote
    item = json.dumps([{**M[0], "SeqDocumento": 1}]).encode("utf-8")
    with pytest.raises(IntegrasInvalidas, match="zip_membro_nao_regular"):
        ler_pacote(item, _zip_com_modo("1.txt", b"voto.txt", 0o120777))


# ---- cabeçalho local e data descriptor contra o diretório central (entrada recusada, recurso segue) --------------
TXT = b"texto de teste"
_OK = {"1": (TXT.decode(), hashlib.sha256(TXT).hexdigest())}


def test_zip_manual_integro_e_aceito_em_todas_as_variantes():
    for metodo in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        assert ler_textos_detalhado(_zip_manual({"1.txt": TXT}, metodo=metodo)) == (_OK, {})
        for ass in (True, False):  # data descriptor com e sem assinatura; local zerado
            z = _zip_manual({"1.txt": TXT}, metodo=metodo, descritor=(ass, None, None, None, 4))
            assert zipfile.ZipFile(io.BytesIO(z)).read("1.txt") == TXT
            assert ler_textos_detalhado(z) == (_OK, {})
    dois = _zip_manual({"1.txt": TXT, "2.txt": TXT}, descritor=(True, None, None, None, 4))
    assert sorted(ler_textos_detalhado(dois)[0]) == ["1", "2"]


@pytest.mark.parametrize("kw, motivo", [
    ({"local": {"metodo": zipfile.ZIP_DEFLATED}}, "zip_local_metodo_divergente"),
    ({"local": {"flags": 0x800}}, "zip_local_flags_divergente"),
    ({"local": {"crc": 1}}, "zip_local_crc_divergente"),
    ({"local": {"comp": 3}}, "zip_local_tamanho_divergente"),
    ({"local": {"tam": 3}}, "zip_local_tamanho_divergente"),
    ({"descritor": (True, 123, None, None, 4)}, "zip_descriptor_divergente"),
    ({"descritor": (True, None, 3, None, 4)}, "zip_descriptor_divergente"),
    ({"descritor": (False, None, None, 3, 4)}, "zip_descriptor_divergente"),
])
def test_divergencia_local_central_recusa_a_entrada_com_motivo(kw, motivo):
    z = _zip_manual({"1.txt": TXT}, **kw)
    textos, recusadas = ler_textos_detalhado(z)
    assert textos == {} and recusadas == {"1": motivo}
    assert ler_textos(z) == {}  # a entrada recusada não entra



def test_entrada_recusada_nao_derruba_o_recurso_e_a_integra_do_mesmo_zip_continua_valendo():
    # adaptado do original (que seguia até `combinar`): aqui só a leitura
    s0 = str(M[0]["SeqDocumento"])
    z = _zip_manual({f"{s0}.txt": ABERTURA, "999.txt": b"sem metadado"}, local={"crc": 1})
    assert ler_textos_detalhado(z) == ({}, {s0: "zip_local_crc_divergente", "999": "zip_local_crc_divergente"})
    ok = _zip_manual({f"{M[1]['SeqDocumento']}.txt": ABERTURA})
    assert list(ler_textos(ok)) == [str(M[1]["SeqDocumento"])]


def test_divergencia_de_nome_continua_recusando_o_recurso_inteiro():
    z = bytearray(_zip_manual({"1.txt": TXT}))
    z[30] = ord("2")  # nome do cabeçalho local diverge do central
    with pytest.raises(IntegrasInvalidas, match="zip_nome_divergente"):
        ler_textos(bytes(z))


# ---- metadados pela interpretação única (decisões 0061 a 0064) e UTF-8 estrito do ZIP (0044 do ramo, item 5) ----
def test_metadados_utf8_pela_interpretacao_unica():
    assert ler_metadados(MD, "application/json") == M
    assert ler_metadados(b"\xef\xbb\xbf" + MD, "application/json") == M  # BOM UTF-8 é lido como UTF-8


def test_metadado_nao_objeto_recusa_o_recurso():
    with pytest.raises(IntegrasInvalidas, match="nao_objeto"):
        ler_metadados(json.dumps([None, 1]).encode())
    with pytest.raises(IntegrasInvalidas, match="metadados_nao_lista"):
        ler_metadados(b"{}")


@pytest.mark.parametrize("corpo, ct", [
    (MD.decode("utf-8").encode("utf-16"), "application/json"),  # json.loads(bytes) aceitaria; aqui não
    (MD.decode("utf-8").encode("utf-32"), "application/json"),
    (MD, "application/json; charset=iso-8859-1"),
    (MD, "application/octet-stream"),
], ids=["utf16", "utf32", "charset_latin1_declarado", "mime_binario"])
def test_metadados_fora_de_utf8_recusam_o_recurso(corpo, ct):
    with pytest.raises(IntegrasInvalidas, match="metadados_nao_utf8"):
        ler_metadados(corpo, ct)


def test_metadados_content_type_invalido_ou_json_ruim_recusam():
    with pytest.raises(IntegrasInvalidas, match="metadados_invalidos"):
        ler_metadados(b"\xff\xfe\x00", "application/json; charset=utf-8")
    with pytest.raises(IntegrasInvalidas, match="metadados_invalidos"):
        ler_metadados(b"[1,", "application/json")


def test_membro_do_zip_com_bom_ou_nao_utf8_e_descartado_sem_redecodificar():
    (t, _), = ler_textos(_zip({"1.txt": b"\xef\xbb\xbfabc"})).values()
    assert t == "﻿abc"  # sem BOM alternativo: o BOM não é engolido
    assert ler_textos(_zip({"2.txt": b"AC\xd3RD\xc3O"}))["2"][0] is None




# ---- ZIP estrito: limites do diretório antes de ZipFile -----------------------------------------------------------
def _sem_zipfile(monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("ZipFile/ZipInfo instanciado antes da validação estrutural")
    monkeypatch.setattr(zipfile, "ZipFile", proibido)
    monkeypatch.setattr(zipfile, "ZipInfo", proibido)


def _recusa(z: bytes, monkeypatch, motivo: str):
    _sem_zipfile(monkeypatch)
    with pytest.raises(IntegrasInvalidas, match=motivo):
        ler_textos_detalhado(z)


def _muitos(n: int) -> bytes:
    return _zip_manual({f"{i}.txt": b"a" for i in range(1, n + 1)})


def _eocd_editado(z: bytes, *, total=None, tam=None, desloc=None, disco=None, disco_cd=None, no_disco=None) -> bytes:
    b = bytearray(z)
    pos = bytes(b).rindex(b"PK\x05\x06")
    if disco is not None:
        b[pos + 4:pos + 6] = struct.pack("<H", disco)
    if disco_cd is not None:
        b[pos + 6:pos + 8] = struct.pack("<H", disco_cd)
    if no_disco is not None:
        b[pos + 8:pos + 10] = struct.pack("<H", no_disco)
    if total is not None:
        b[pos + 8:pos + 12] = struct.pack("<HH", total, total)
    if tam is not None:
        b[pos + 12:pos + 16] = struct.pack("<I", tam)
    if desloc is not None:
        b[pos + 16:pos + 20] = struct.pack("<I", desloc)
    return bytes(b)


def test_entradas_acima_do_limite_recusadas_sem_instanciar_zipinfo(monkeypatch):
    _recusa(_muitos(5001), monkeypatch, "zip_entradas_excedidas")


def test_diretorio_central_grande_demais_recusado_antes_de_zipfile(monkeypatch):
    _recusa(_eocd_editado(_zip_manual({"1.txt": b"a"}), tam=3 * 1024 * 1024), monkeypatch, "zip_diretorio_excedido")


def test_no_limite_exato_e_aceito():
    assert len(ler_textos_detalhado(_muitos(5000))[0]) == 5000


@pytest.mark.parametrize("nome, construir, motivo", [
    ("5001_reais_declara_1", lambda: _eocd_editado(_muitos(5001), total=1), "zip_entradas_excedidas"),
    ("20000_reais_declara_1", lambda: _eocd_editado(_muitos(20000), total=1), "zip_entradas_excedidas"),
    ("40000_reais_declara_1", lambda: _eocd_editado(_muitos(40000), total=1), "zip_diretorio_excedido"),
    ("1_real_declara_5001", lambda: _eocd_editado(_muitos(1), total=5001), "zip_entradas_excedidas"),
    ("1_real_tamanho_3MiB", lambda: _eocd_editado(_muitos(1), tam=3 * 1024 * 1024), "zip_diretorio_excedido"),
    ("3_reais_declara_2", lambda: _eocd_editado(_muitos(3), total=2), "zip_diretorio_divergente"),
    ("1_real_declara_2", lambda: _eocd_editado(_muitos(1), total=2), "zip_diretorio_divergente"),
    ("tamanho_maior_que_o_percorrido", lambda: _eocd_editado(_muitos(2), tam=len(_muitos(2)) + 10),
     "zip_estrutura_nao_suportada"),
])
def test_mutacao_do_diretorio_recusada_sem_instanciar_zipfile_nem_zipinfo(nome, construir, motivo, monkeypatch):
    _recusa(construir(), monkeypatch, motivo)


# ---- ZIP estrito: disposição única aceita; o resto recusa o recurso inteiro ---------------------------------------
_NS = "zip_estrutura_nao_suportada"


def _com_eocd64(z: bytes, *, total=None, tam=None, disco_e64=0, disco_cd_e64=0, sentinelas=True) -> bytes:
    pos = z.rindex(b"PK\x05\x06")
    ent = struct.unpack("<H", z[pos + 10:pos + 12])[0]
    tam_r = struct.unpack("<I", z[pos + 12:pos + 16])[0]
    off_r = struct.unpack("<I", z[pos + 16:pos + 20])[0]
    n = ent if total is None else total
    e64 = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, disco_e64, disco_cd_e64, n, n,
                      tam_r if tam is None else tam, off_r)
    loc = struct.pack("<4sIQI", b"PK\x06\x07", 0, pos, 1)
    eocd = (struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0) if sentinelas
            else z[pos:])
    return z[:pos] + e64 + loc + eocd


def _com_setor_extensivel(n_reais: int, n_falsos: int = 1, sentinelas=True) -> bytes:
    """Membros + diretório real + EOCD64 real + setor extensível [diretório falso + EOCD64 falso] + localizador
    apontando ao EOCD64 real + EOCD (r3 I1: o percurso manual e o `zipfile` liam diretórios diferentes)."""
    z = _muitos(n_reais)
    pos = z.rindex(b"PK\x05\x06")
    off_cd = struct.unpack("<I", z[pos + 16:pos + 20])[0]
    membros, cd_real = z[:off_cd], z[off_cd:pos]
    cd_falso = _muitos(n_falsos)
    cd_falso = cd_falso[struct.unpack("<I", cd_falso[-6:-2])[0]:-22]
    e64 = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, n_reais, n_reais, len(cd_real), off_cd)
    e64_falso = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, n_falsos, n_falsos, len(cd_falso), 0)
    pos_e64 = off_cd + len(cd_real)
    loc = struct.pack("<4sIQI", b"PK\x06\x07", 0, pos_e64, 1)
    eocd = (struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0) if sentinelas
            else struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, n_reais, n_reais, len(cd_real), off_cd, 0))
    return membros + cd_real + e64 + cd_falso + e64_falso + loc + eocd


@pytest.mark.parametrize("sentinelas", [True, False])
@pytest.mark.parametrize("n_reais", [3, 5001, 40000])
def test_r3_i1_zip64_com_setor_extensivel_e_recusado_sem_instanciar_zipinfo(n_reais, sentinelas, monkeypatch):
    _recusa(_com_setor_extensivel(n_reais, sentinelas=sentinelas), monkeypatch, _NS)


def _com_setor_extensivel_valido(n_reais: int, n_falsos: int = 1, sentinelas=True) -> bytes:
    """Mesma montagem de `_com_setor_extensivel`, com o tamanho do registro EOCD64 declarado como a especificação
    manda (44 + o setor extensível). A versão de cima declara 44, que o `zipfile` do Python 3.14 recusa, de modo que
    o leitor estrito só era provado contra um ZIP inválido para ele (I2 do passe final do ramo, `pr10-adiamento.md`)."""
    z = _com_setor_extensivel(n_reais, n_falsos, sentinelas)
    pos_loc = z.rindex(b"PK\x06\x07")
    pos_e64 = struct.unpack("<Q", z[pos_loc + 8:pos_loc + 16])[0]
    assert z[pos_e64:pos_e64 + 4] == b"PK\x06\x06"
    setor = pos_loc - (pos_e64 + 56)  # bytes entre o fim dos 56 do registro e o localizador
    assert setor > 0
    b = bytearray(z)
    b[pos_e64 + 4:pos_e64 + 12] = struct.pack("<Q", 44 + setor)
    return bytes(b)


def _eocd64_apontado(z: bytes) -> tuple[int, int, int]:
    """(posição, tamanho declarado, tamanho exigido pela especificação) do registro EOCD64 que o LOCALIZADOR aponta.

    Não é o último `PK\\x06\\x06` do arquivo: no setor extensível o último é o falso. O tamanho exigido é 44 mais o
    setor extensível, que vai do fim dos 56 bytes fixos do registro até o localizador."""
    pos_loc = z.rindex(b"PK\x06\x07")
    pos = struct.unpack("<Q", z[pos_loc + 8:pos_loc + 16])[0]
    assert z[pos:pos + 4] == b"PK\x06\x06"
    declarado = struct.unpack("<Q", z[pos + 4:pos + 12])[0]
    return pos, declarado, 44 + (pos_loc - (pos + 56))


@pytest.mark.parametrize("sentinelas", [True, False])
@pytest.mark.parametrize("n_reais", [3, 5001, 40000])
def test_i2_zip64_com_setor_extensivel_de_tamanho_declarado_valido_e_recusado(n_reais, sentinelas, monkeypatch):
    z = _com_setor_extensivel_valido(n_reais, sentinelas=sentinelas)
    pos, declarado, exigido = _eocd64_apontado(z)
    assert exigido > 44 and declarado == exigido  # o registro REAL (o do localizador) declara o tamanho da especificação
    assert z.rindex(b"PK\x06\x06") != pos  # e o último EOCD64 do arquivo é outro (o falso), que não foi o conferido
    _recusa(z, monkeypatch, _NS)


def test_i2_a_asercao_do_registro_apontado_acusa_o_gerador_que_nao_corrige_o_tamanho():
    # mutação: com o gerador que deixa o tamanho em 44, o registro apontado NÃO declara o tamanho exigido
    _, declarado, exigido = _eocd64_apontado(_com_setor_extensivel(3))
    assert declarado == 44 and declarado != exigido


@pytest.mark.parametrize("construir", [
    lambda: _com_eocd64(_muitos(3)),
    lambda: _com_eocd64(_muitos(3), sentinelas=False),
    lambda: _com_eocd64(_muitos(1), total=5001),
    lambda: _com_eocd64(_muitos(5001), total=1),
    lambda: _com_eocd64(_muitos(1), tam=3 * 1024 * 1024),
    lambda: _com_eocd64(_muitos(2), total=3),
    lambda: _com_eocd64(_muitos(2), disco_e64=1),
    lambda: _com_eocd64(_muitos(2), disco_cd_e64=1),
])
def test_zip64_com_eocd64_e_localizador_e_sempre_recusado(construir, monkeypatch):
    _recusa(construir(), monkeypatch, _NS)


def _central_editado(z: bytes, deslocamento_no_registro: int, valor: bytes) -> bytes:
    b = bytearray(z)
    c = bytes(b).index(b"PK\x01\x02")
    b[c + deslocamento_no_registro:c + deslocamento_no_registro + len(valor)] = valor
    return bytes(b)


@pytest.mark.parametrize("nome, construir", [
    ("eocd_disco_1", lambda: _eocd_editado(_muitos(2), disco=1)),
    ("eocd_disco_do_diretorio_1", lambda: _eocd_editado(_muitos(2), disco_cd=1)),
    ("eocd_entradas_no_disco_diferente", lambda: _eocd_editado(_muitos(2), no_disco=1)),
    ("central_disco_inicial_1", lambda: _central_editado(_muitos(2), 34, struct.pack("<H", 1))),
    ("central_disco_inicial_sentinela", lambda: _central_editado(_muitos(2), 34, struct.pack("<H", 0xFFFF))),
    ("central_tamanho_sentinela", lambda: _central_editado(_muitos(2), 24, struct.pack("<I", 0xFFFFFFFF))),
    ("central_comprimido_sentinela", lambda: _central_editado(_muitos(2), 20, struct.pack("<I", 0xFFFFFFFF))),
    ("central_deslocamento_sentinela", lambda: _central_editado(_muitos(2), 42, struct.pack("<I", 0xFFFFFFFF))),
    ("local_comprimido_sentinela", lambda: _zip_manual({"1.txt": TXT}, local={"comp": 0xFFFFFFFF})),
    ("local_tamanho_sentinela", lambda: _zip_manual({"1.txt": TXT}, local={"tam": 0xFFFFFFFF})),
    ("eocd_total_sentinela", lambda: _eocd_editado(_muitos(2), total=0xFFFF)),
    ("eocd_tamanho_sentinela", lambda: _eocd_editado(_muitos(2), tam=0xFFFFFFFF)),
    ("eocd_deslocamento_sentinela", lambda: _eocd_editado(_muitos(2), desloc=0xFFFFFFFF)),
])
def test_m1_disco_e_sentinelas_recusam_o_recurso(nome, construir, monkeypatch):
    _recusa(construir(), monkeypatch, _NS)


@pytest.mark.parametrize("kw", [
    {"z64_local": (len(TXT), len(TXT)), "z64_central": True},
    {"z64_local": (3, len(TXT)), "z64_central": True},
    {"z64_local": (len(TXT), 3), "z64_central": True},
    {"z64_local": (0, 0), "z64_central": True, "descritor": (True, None, None, None, 8)},
    {"z64_local": (0, 0), "z64_central": True, "descritor": (True, None, 3, None, 8)},
    {"z64_central_valores": (len(TXT) + 1, len(TXT))},
    {"z64_central_valores": (len(TXT), len(TXT) + 1)},
    {"z64_central_valores": (7,)},
    {"z64_central_valores": (len(TXT), len(TXT), 99)},
    {"z64_central_valores": ()},
    {"z64_central_valores": (3, 0), "z64_central_sentinelas": ("tam",)},
    {"z64_central_valores": (len(TXT),), "z64_central_sentinelas": ("tam",)},
    {"z64_central_valores": (len(TXT),), "z64_central_sentinelas": ("comp",)},
    {"z64_central_valores": (len(TXT), len(TXT)), "z64_central_sentinelas": ("tam", "comp")},
    {"z64_central_valores": (len(TXT),), "z64_central_sentinelas": ("tam", "comp")},
    {"z64_central": True},
])
def test_qualquer_extra_ou_sentinela_zip64_recusa_o_recurso_inteiro(kw, monkeypatch):
    z = _zip_manual({"1.txt": TXT}, **kw)
    _recusa(z, monkeypatch, f"{_NS}:zip64")


def test_extra_zip64_malformado_ou_extra_qualquer_malformado_recusa(monkeypatch):
    z = bytearray(_zip_manual({"1.txt": TXT}, z64_central_valores=(len(TXT), len(TXT)),
                              z64_central_sentinelas=("tam", "comp")))
    c = z.index(b"PK\x01\x02")
    n_nome = struct.unpack("<H", z[c + 28:c + 30])[0]
    z[c + 46 + n_nome + 2] = 15  # tamanho declarado do extra deixa de caber
    _recusa(bytes(z), monkeypatch, _NS)
    # extra de outro id, truncado, também recusa: o recurso aceita só a disposição estrita
    z = bytearray(_zip_manual({"1.txt": TXT}))
    c = z.index(b"PK\x01\x02")
    n_nome = struct.unpack("<H", z[c + 28:c + 30])[0]
    z[c + 30:c + 32] = struct.pack("<H", 3)  # extra de 3 bytes: nem o cabeçalho de campo cabe
    z[c + 46 + n_nome:c + 46 + n_nome] = b"\x01\x02\x03"
    z[len(z) - 22 + 12:len(z) - 22 + 16] = struct.pack("<I", struct.unpack("<I", z[-10:-6])[0] + 3)
    _recusa(bytes(z), monkeypatch, _NS)


def _inserir_apos_primeiro_membro(z: bytes, extra: bytes, *, ate: str) -> bytes:
    """Insere bytes e corrige os deslocamentos: depois do 1º membro (`ate`='membro') ou antes do diretório."""
    b = bytearray(z)
    pos = bytes(b).rindex(b"PK\x05\x06")
    off_cd = struct.unpack("<I", b[pos + 16:pos + 20])[0]
    centrais = []
    c = off_cd
    while b[c:c + 4] == b"PK\x01\x02":
        n, e, k = struct.unpack("<HHH", b[c + 28:c + 34])
        centrais.append(c)
        c += 46 + n + e + k
    segundo = struct.unpack("<I", b[centrais[1] + 42:centrais[1] + 46])[0] if len(centrais) > 1 else off_cd
    ponto = segundo if ate == "membro" else off_cd
    b[pos + 16:pos + 20] = struct.pack("<I", off_cd + len(extra))
    for c in centrais:
        d = struct.unpack("<I", b[c + 42:c + 46])[0]
        if d >= ponto:
            b[c + 42:c + 46] = struct.pack("<I", d + len(extra))
    b[ponto:ponto] = extra
    return bytes(b)


def test_byte_extra_entre_membros_ou_antes_do_diretorio_e_recusado(monkeypatch):
    base = _muitos(3)
    assert sorted(ler_textos_detalhado(base)[0]) == ["1", "2", "3"]
    zs = [_inserir_apos_primeiro_membro(base, b"X", ate=ate) for ate in ("membro", "diretorio")]
    for z in zs:
        assert zipfile.ZipFile(io.BytesIO(z)).namelist() == ["1.txt", "2.txt", "3.txt"]  # o zipfile aceitaria
    for z in zs:
        _recusa(z, monkeypatch, f"{_NS}:membros_nao_contiguos")


def test_prefixo_antes_do_primeiro_membro_e_recusado(monkeypatch):
    base = _muitos(2)
    pos = base.rindex(b"PK\x05\x06")
    b = bytearray(b"PREFIXO!" + base)  # deslocamentos "corrigidos" como num executável autoextraível
    n_pos = pos + 8
    off_cd = struct.unpack("<I", b[n_pos + 16:n_pos + 20])[0] + 8
    b[n_pos + 16:n_pos + 20] = struct.pack("<I", off_cd)
    c = off_cd
    while b[c:c + 4] == b"PK\x01\x02":
        n, e, k = struct.unpack("<HHH", b[c + 28:c + 34])
        b[c + 42:c + 46] = struct.pack("<I", struct.unpack("<I", b[c + 42:c + 46])[0] + 8)
        c += 46 + n + e + k
    assert zipfile.ZipFile(io.BytesIO(bytes(b))).namelist() == ["1.txt", "2.txt"]
    _recusa(bytes(b), monkeypatch, f"{_NS}:membros_nao_contiguos")


def test_comentario_no_eocd_e_recusado(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("1.txt", b"abc")
        zf.comment = b"comentario do arquivo"
    assert list(zipfile.ZipFile(io.BytesIO(buf.getvalue())).namelist()) == ["1.txt"]
    _recusa(buf.getvalue(), monkeypatch, f"{_NS}:eocd_nao_final")
    # comprimento de comentário declarado e bytes após o EOCD
    z = bytearray(_zip_manual({"1.txt": TXT}))
    z[-2:] = struct.pack("<H", 4)
    _recusa(bytes(z) + b"abcd", monkeypatch, f"{_NS}:eocd_nao_final")


def test_rabo_depois_do_eocd_e_recusado(monkeypatch):
    _recusa(_zip_manual({"1.txt": TXT}) + b"\x00", monkeypatch, f"{_NS}:eocd_nao_final")


def test_zip_concatenado_e_recusado(monkeypatch):
    a, b = _zip_manual({"1.txt": TXT}), _zip_manual({"2.txt": TXT})
    assert zipfile.ZipFile(io.BytesIO(a + b)).namelist() == ["2.txt"]  # o zipfile leria só o último
    _recusa(a + b, monkeypatch, _NS)
    _recusa(b"lixo" + a, monkeypatch, _NS)


def test_so_a_disposicao_estrita_e_aceita_e_o_zipfile_le_o_mesmo_diretorio():
    for z in (_zip({"1.txt": b"a", "2.txt": b"b"}), _zip({"1.txt": b"a"}, zipfile.ZIP_STORED), _muitos(3),
              _zip_manual({"1.txt": TXT, "2.txt": TXT}, descritor=(False, None, None, None, 4))):
        assert sorted(ler_textos_detalhado(z)[0]) == sorted(i[:-4] for i in zipfile.ZipFile(io.BytesIO(z)).namelist())
    assert ler_textos_detalhado(ZB)[1] == {}
