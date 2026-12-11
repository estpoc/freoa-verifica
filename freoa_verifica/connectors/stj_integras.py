"""Leitura dos pacotes de íntegras do STJ (CKAN: integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica).

Recurso diário aos pares: metadadosAAAAMMDD.json e textosAAAAMMDD.zip, este com um arquivo
`<SeqDocumento>.txt` por documento. Este módulo só LÊ o pacote: metadados (UTF-8, pela interpretação única) e ZIP
(disposição estrita, limites, confronto local x central). Inteiro teor por declaração da coleção oficial, nunca
por comprimento (decisões 0038 e 0044 do ramo `feat/stj-integras-1.4`). O vínculo com espelho do acervo não está aqui.

Portado do ramo `feat/stj-integras-1.4` (decisão 0044 desse ramo), sem `combinar` e sem o que é do vínculo. A leitura de
formatos de outra época (chaves, datas, disposição do ZIP) fica em `stj_integras_epocas`, por regra explícita.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import struct
import zipfile
from typing import Any, Callable

from freoa_verifica.texto_resposta import interpretar
from freoa_verifica.transport import RespostaInvalida

MAX_ENTRADAS = 5000
MAX_DESCOMPACTADO = 200 * 1024 * 1024
MAX_POR_ENTRADA = 5 * 1024 * 1024
MAX_RAZAO = 100.0
MAX_DIRETORIO_CENTRAL = 2 * 1024 * 1024  # bytes; 5.000 nomes de `<seq>.txt` ocupam cerca de 0,4 MB
_NOME = re.compile(r"([0-9]{1,15})\.txt")  # fullmatch: sem \n final nem dígitos Unicode


class IntegrasInvalidas(ValueError):
    """Recurso de íntegras recusado (formato ou limites)."""


def ler_metadados(body: bytes, content_type: str | None = None) -> list[dict[str, Any]]:
    """Metadados do dia. O corpo passa pela interpretação única (decisões 0061 a 0064) e só UTF-8 vale
    (decisão 0044 do ramo, item 5); o JSON é lido sobre o texto, nunca sobre bytes (que aceitariam UTF-16/32)."""
    try:
        interp = interpretar(body, content_type)
    except RespostaInvalida as exc:
        raise IntegrasInvalidas(f"metadados_invalidos: {exc}") from exc
    if interp.codificacao not in ("utf-8", "utf-8-sig"):
        raise IntegrasInvalidas(f"metadados_nao_utf8: {interp.codificacao}")
    try:
        data = json.loads(interp.texto)
    except json.JSONDecodeError as exc:
        raise IntegrasInvalidas(f"metadados_invalidos: {exc}") from exc
    if not isinstance(data, list):
        raise IntegrasInvalidas("metadados_nao_lista")
    ruins = [i for i, d in enumerate(data) if not isinstance(d, dict)]
    if ruins:  # contrato da fonte mudou: indisponibilidade, nunca resultado vazio regular
        raise IntegrasInvalidas(f"metadados_item_nao_objeto: {ruins[:5]}")
    return data


class EntradaRecusada(Exception):
    """Entrada do ZIP recusada por divergência interna; o recurso segue e o motivo é contado."""


def ler_textos(raw: bytes) -> dict[str, tuple[str | None, str]]:
    """Textos aceitos do ZIP (ver `ler_textos_detalhado`); as entradas recusadas ficam de fora."""
    return ler_textos_detalhado(raw)[0]


_EOCD = b"PK\x05\x06"
_CENTRAL = b"PK\x01\x02"
_LOCAL = b"PK\x03\x04"
_DESCRITOR = b"PK\x07\x08"
_EOCD64 = b"PK\x06\x06"
_LOCALIZADOR64 = b"PK\x06\x07"
_SENTINELA32 = 0xFFFFFFFF
_SENTINELA16 = 0xFFFF


def _nao_suportado(sub: str) -> IntegrasInvalidas:
    return IntegrasInvalidas(f"zip_estrutura_nao_suportada:{sub}")


def _conferir_extra(extra: bytes) -> None:
    """Extra malformado ou com campo ZIP64 (id 0x0001) recusa o recurso: só a disposição estrita é aceita."""
    i = 0
    while i < len(extra):
        if i + 4 > len(extra):
            raise _nao_suportado("extra_invalido")
        ident, tam = struct.unpack("<HH", extra[i:i + 4])
        if i + 4 + tam > len(extra):
            raise _nao_suportado("extra_invalido")
        if ident == 0x0001:
            raise _nao_suportado("zip64")
        i += 4 + tam


def _descritor_conforme(depois: bytes, crc: int, csize: int, usize: int) -> int | None:
    """Comprimento do data descriptor (com assinatura: 16; sem: 12) que repete o diretório central, ou None."""
    alvo = (crc, csize, usize)
    if depois[:4] == _DESCRITOR and len(depois) >= 16 and struct.unpack("<III", depois[4:16]) == alvo:
        return 16
    if len(depois) >= 12 and struct.unpack("<III", depois[:12]) == alvo:
        return 12
    return None


def _validar_estrutura(raw: bytes) -> list[int]:
    """Aceita só a disposição estrita do ZIP e devolve os deslocamentos do diretório central, na ordem dele.

    Tudo é conferido sobre os bytes, antes de `ZipFile` (que aloca um ZipInfo por registro). Fora da disposição
    estrita o recurso inteiro é recusado (`zip_estrutura_nao_suportada:<sub>`), de modo que o percurso feito
    aqui e o do `zipfile` só podem ler o mesmo diretório:

    - EOCD nos últimos 22 bytes, sem comentário; nenhuma assinatura de EOCD64 nem de localizador ZIP64;
    - sem ZIP64: nenhuma sentinela (0xFFFF, 0xFFFFFFFF) nem extra 0x0001 no EOCD, no central ou no local;
    - disco único (campos de disco do EOCD e de cada registro central iguais a 0);
    - diretório central imediatamente antes do EOCD (deslocamento + tamanho == bytes antes do EOCD);
    - primeiro cabeçalho local no byte 0 e cada membro (cabeçalho local, nome, extra, dados, descritor se bit 3)
      começando onde o anterior terminou, o último terminando no diretório.

    Limites: MAX_ENTRADAS registros e MAX_DIRETORIO_CENTRAL bytes de diretório; contagem e tamanho declarados
    são reconciliados com os percorridos.
    """
    n = len(raw)
    if n < 22:
        raise IntegrasInvalidas("zip_invalido")
    if raw[n - 22:n - 18] != _EOCD or raw[n - 2:] != b"\x00\x00":
        if _EOCD in raw[max(n - 0xFFFF - 22, 0):]:  # comentário, rabo ou ZIP concatenado
            raise _nao_suportado("eocd_nao_final")
        raise IntegrasInvalidas("zip_invalido")
    _, disco, disco_cd, no_disco, total, tam_cd, off_cd, _ = struct.unpack("<4sHHHHIIH", raw[n - 22:])
    if _SENTINELA16 in (disco, disco_cd, no_disco, total) or _SENTINELA32 in (tam_cd, off_cd):
        raise _nao_suportado("zip64")
    if n >= 42 and raw[n - 42:n - 38] == _LOCALIZADOR64:
        raise _nao_suportado("zip64")
    if disco or disco_cd or no_disco != total:
        raise _nao_suportado("multidisco")
    if total > MAX_ENTRADAS:
        raise IntegrasInvalidas("zip_entradas_excedidas")
    if tam_cd > MAX_DIRETORIO_CENTRAL:
        raise IntegrasInvalidas("zip_diretorio_excedido")
    if off_cd + tam_cd != n - 22:
        raise _nao_suportado("diretorio_nao_adjacente_ao_eocd")
    dados = raw[off_cd:n - 22]
    if _EOCD64 in raw[off_cd:] or _LOCALIZADOR64 in raw[off_cd:]:
        raise _nao_suportado("zip64")
    registros: list[tuple[int, int, int, int, int]] = []  # (deslocamento, flags, crc, csize, usize)
    pos = 0
    while pos < tam_cd:
        if len(registros) >= MAX_ENTRADAS:
            raise IntegrasInvalidas("zip_entradas_excedidas")
        cab = dados[pos:pos + 46]
        if len(cab) != 46 or cab[:4] != _CENTRAL:
            raise IntegrasInvalidas("zip_invalido")
        (_, _, _, flags, _, _, _, crc, csize, usize, n_nome, n_extra, n_com, disco_ini, _, _, desloc) = \
            struct.unpack("<4sHHHHHHIIIHHHHHII", cab)
        fim = pos + 46 + n_nome + n_extra + n_com
        if fim > tam_cd:
            raise IntegrasInvalidas("zip_invalido")
        if _SENTINELA32 in (csize, usize, desloc) or disco_ini == _SENTINELA16:
            raise _nao_suportado("zip64")
        if disco_ini:
            raise _nao_suportado("multidisco")
        _conferir_extra(dados[pos + 46 + n_nome:pos + 46 + n_nome + n_extra])
        registros.append((desloc, flags, crc, csize, usize))
        pos = fim
    if len(registros) != total:
        raise IntegrasInvalidas("zip_diretorio_divergente")
    pos = 0
    for desloc, flags, crc, csize, usize in sorted(registros):
        if desloc != pos:
            raise _nao_suportado("membros_nao_contiguos")
        cab = raw[pos:pos + 30]
        if len(cab) != 30 or cab[:4] != _LOCAL:
            raise IntegrasInvalidas("zip_cabecalho_local")
        csize_l, usize_l, n_nome, n_extra = struct.unpack("<IIHH", cab[18:30])
        if _SENTINELA32 in (csize_l, usize_l):
            raise _nao_suportado("zip64")
        _conferir_extra(raw[pos + 30 + n_nome:pos + 30 + n_nome + n_extra])
        pos += 30 + n_nome + n_extra + csize
        if flags & 0x8:
            depois = raw[pos:pos + 16]
            pos += _descritor_conforme(depois, crc, csize, usize) or (16 if depois[:4] == _DESCRITOR else 12)
    if pos != off_cd:
        raise _nao_suportado("membros_nao_contiguos")
    return [r[0] for r in registros]


def _abrir(raw: bytes) -> zipfile.ZipFile:
    deslocamentos = _validar_estrutura(raw)  # antes de ZipFile: ele aloca um ZipInfo por registro
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise IntegrasInvalidas("zip_invalido") from exc
    if [i.header_offset for i in zf.infolist()] != deslocamentos:
        zf.close()
        raise IntegrasInvalidas("zip_diretorio_divergente")
    return zf


def nomes_do_zip(raw: bytes) -> list[str]:
    """Nomes dos membros, na ordem do diretório, depois da validação estrutural. Não lê nenhum dado."""
    with _abrir(raw) as zf:
        return [i.orig_filename for i in zf.infolist()]


# Conjunto FECHADO de bits de `flag_bits`: o bit 3 (data descriptor) e o bit 11 (nome em UTF-8), que o código portado já
# trata. Medido: todos os membros dos quatro ZIP oficiais, dos recortes e do par herdado têm flags 0x0. Segunda das TRÊS
# diferenças desta porta em relação ao ramo `feat/stj-integras-1.4` (as outras: `zip_membro_nao_regular` e `zip_texto_vazio`).
_FLAGS_ACEITAS = 0x8 | 0x800


_ATRIBUTOS_DOS = frozenset({0x0, 0x20})  # medido em 408 textos (originais, recortes e par herdado): só arquivo e nenhum


def _sem_conteudo(data: bytes) -> bool:
    """Vazio, ou só de espaço em branco, BOM UTF-8 ou NUL (não é texto de decisão)."""
    texto = _decodificar(data)  # a decodificação única do módulo (garantia estrutural 3); None = não é UTF-8
    return texto is not None and not texto.replace("\ufeff", "").replace("\x00", "").strip()


def _nao_e_arquivo_regular(info: zipfile.ZipInfo) -> bool:
    """Membro cujo TIPO declarado nos 16 bits altos de `external_attr` (`S_IFMT`) não é arquivo regular (link simbólico,
    dispositivo, fifo, socket, diretório), em QUALQUER `create_system`. Aceita só tipo 0 (nenhum declarado) e `S_IFREG`.
    Os 16 bits baixos (atributo DOS) valem em conjunto FECHADO (`_ATRIBUTOS_DOS`: 0x20 e 0x0, os únicos vistos), em qualquer
    sistema; o bit de diretório (0x10) e qualquer outro recusam. Medido nos ZIP oficiais: 0x81b6 (regular) nos 296 membros de 2024 e 0x0008 (sem tipo) no membro de metadados de
    2022/2023, ambos com sistema 0. Acréscimo desta porta: o ramo `feat/stj-integras-1.4` não conferia o tipo do membro
    (nem os bits de flags: ver `_FLAGS_ACEITAS`)."""
    if info.external_attr & 0xFFFF not in _ATRIBUTOS_DOS:  # conjunto FECHADO dos 16 bits baixos (inclui o bit 0x10, diretório)
        return True
    return stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)


Papel = tuple[str, str]  # ("texto", SeqDocumento) ou ("metadados", nome do membro)


def papel_raiz(nome: str) -> Papel | None:
    m = _NOME.fullmatch(nome)  # diretórios também caem aqui: não pertencem ao formato
    return ("texto", m.group(1)) if m else None


def percorrer_zip(
    raw: bytes, papel: Callable[[str], Papel | None]
) -> tuple[dict[str, tuple[str | None, str]], dict[str, str], dict[str, bytes]]:
    """(textos, recusadas, metadados): o percurso estrito de `ler_textos_detalhado`, com o nome de cada membro
    classificado por `papel` (None = nome fora do formato, recusa o recurso inteiro). Só `("texto", seq)` e
    `("metadados", nome)` existem; o membro de metadados volta como bytes brutos, pelos mesmos limites e
    conferências, e uma entrada sua recusada por divergência interna recusa o recurso. Nada do que a época
    muda afrouxa a validação estrutural, os limites ou o confronto local x central."""
    with _abrir(raw) as zf:
        infos = zf.infolist()
        total = lidos = 0
        out: dict[str, tuple[str | None, str]] = {}
        recusadas: dict[str, str] = {}
        metadados: dict[str, bytes] = {}
        for info in infos:
            if info.orig_filename != info.filename or "\x00" in info.orig_filename:
                raise IntegrasInvalidas("zip_nome_inesperado")
            p = papel(info.filename)
            if p is None:  # recusa caminhos, barras e nomes fora do padrão (inclui zip-slip)
                raise IntegrasInvalidas(f"zip_nome_inesperado: {info.filename[:80]}")
            if _nao_e_arquivo_regular(info):
                raise IntegrasInvalidas("zip_membro_nao_regular")
            if info.file_size > MAX_POR_ENTRADA:
                raise IntegrasInvalidas("zip_entrada_grande")
            total += info.file_size
            if total > MAX_DESCOMPACTADO:
                raise IntegrasInvalidas("zip_descompactado_excedido")
            if info.file_size and (not info.compress_size or info.file_size / info.compress_size > MAX_RAZAO):
                raise IntegrasInvalidas("zip_razao_compressao")
            if info.flag_bits & 0x1:
                raise IntegrasInvalidas("zip_criptografado")
            if info.flag_bits & ~_FLAGS_ACEITAS:  # patch, cifra forte, máscara de cabeçalho etc.: nada que o leitor não implemente
                raise IntegrasInvalidas("zip_flags_nao_suportadas")
            tipo, chave = p
            if tipo == "metadados":
                if chave in metadados:
                    raise IntegrasInvalidas("zip_nome_repetido")
            elif chave in out or chave in recusadas:
                raise IntegrasInvalidas("zip_seq_repetido")
            try:
                data = _ler_bruto(zf, info)
            except EntradaRecusada as exc:
                if tipo == "metadados":
                    raise IntegrasInvalidas(f"zip_metadados_recusado: {exc}") from exc
                recusadas[chave] = str(exc)
                continue
            if len(data) > MAX_POR_ENTRADA:
                raise IntegrasInvalidas("zip_entrada_grande")
            lidos += len(data)
            if lidos > MAX_DESCOMPACTADO:
                raise IntegrasInvalidas("zip_descompactado_excedido")
            if tipo == "metadados":
                metadados[chave] = data
            elif _sem_conteudo(data):  # medido: nenhum texto real é vazio nem só de espaço, BOM ou NUL (o menor tem 195 bytes)
                recusadas[chave] = "zip_texto_vazio"
            else:
                out[chave] = (_decodificar(data), hashlib.sha256(data).hexdigest())
        return out, recusadas, metadados


def ler_textos_detalhado(raw: bytes) -> tuple[dict[str, tuple[str | None, str]], dict[str, str]]:
    """(textos, recusadas). textos: SeqDocumento -> (texto ou None se não UTF-8, sha256 dos bytes);
    recusadas: SeqDocumento -> motivo, para entrada cujo cabeçalho local ou data descriptor diverge do
    diretório central, ou cujo texto é vazio (`zip_texto_vazio`). Estrutura fora da disposição estrita, limites de entradas, tamanho, razão e nomes
    recusam o recurso inteiro. Só a disposição da época atual (`<seq>.txt` na raiz) é aceita aqui."""
    textos, recusadas, _ = percorrer_zip(raw, papel_raiz)
    return textos, recusadas


def _conferir_local(info: zipfile.ZipInfo, local: bytes) -> bool:
    """Confronta método, flags, CRC e tamanhos do cabeçalho local com o diretório central.

    Devolve se há data descriptor. Divergência levanta EntradaRecusada com o motivo. Sem ZIP64 (a estrutura
    estrita o exclui), a sentinela já recusou o recurso antes.
    """
    flags, metodo, crc, comp, tam = struct.unpack("<HH4xIII", local[6:26])
    if flags != info.flag_bits:
        raise EntradaRecusada("zip_local_flags_divergente")
    if metodo != info.compress_type:
        raise EntradaRecusada("zip_local_metodo_divergente")
    descritor = bool(flags & 0x8)  # com descritor, CRC e tamanhos do local podem vir zerados

    def igual(valor: int, central: int) -> bool:
        return valor == central or (descritor and valor == 0)

    if not (igual(comp, info.compress_size) and igual(tam, info.file_size)):
        raise EntradaRecusada("zip_local_tamanho_divergente")
    if not igual(crc, info.CRC):
        raise EntradaRecusada("zip_local_crc_divergente")
    return descritor


def _conferir_descritor(info: zipfile.ZipInfo, depois: bytes) -> None:
    """O data descriptor (com ou sem assinatura, 4 bytes por campo) deve repetir o diretório central."""
    if _descritor_conforme(depois, info.CRC, info.compress_size, info.file_size) is None:
        raise EntradaRecusada("zip_descriptor_divergente")


def _ler_bruto(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """Lê o fluxo comprimido pelo cabeçalho local e o descompacta sem confiar em file_size/CRC declarados."""
    import zlib

    fp = zf.fp
    fp.seek(info.header_offset)
    local = fp.read(30)
    if len(local) != 30 or local[:4] != b"PK\x03\x04":
        raise IntegrasInvalidas("zip_cabecalho_local")
    n_nome, n_extra = struct.unpack("<HH", local[26:30])
    if fp.read(n_nome) != info.orig_filename.encode("cp437" if not info.flag_bits & 0x800 else "utf-8"):
        raise IntegrasInvalidas("zip_nome_divergente")
    if len(fp.read(n_extra)) != n_extra:
        raise IntegrasInvalidas("zip_truncado")
    descritor = _conferir_local(info, local)
    if info.compress_size > MAX_POR_ENTRADA:
        raise IntegrasInvalidas("zip_entrada_grande")
    comp = fp.read(info.compress_size)
    if len(comp) != info.compress_size:
        raise IntegrasInvalidas("zip_truncado")
    if descritor:
        _conferir_descritor(info, fp.read(16))
    if info.compress_type == zipfile.ZIP_STORED:
        if info.compress_size != info.file_size:
            raise IntegrasInvalidas("zip_tamanho_divergente")
        data = comp
    elif info.compress_type == zipfile.ZIP_DEFLATED:
        d = zlib.decompressobj(-15)
        try:
            data = d.decompress(comp, MAX_POR_ENTRADA + 1)
        except zlib.error as exc:
            raise IntegrasInvalidas("zip_fluxo_invalido") from exc
        if len(data) > MAX_POR_ENTRADA:
            raise IntegrasInvalidas("zip_entrada_grande")
        if not d.eof or d.unconsumed_tail or d.unused_data:
            raise IntegrasInvalidas("zip_fluxo_inconsistente")
    else:
        raise IntegrasInvalidas("zip_metodo_nao_suportado")
    if len(data) != info.file_size or (zlib.crc32(data) & 0xFFFFFFFF) != info.CRC:
        raise IntegrasInvalidas("zip_tamanho_ou_crc_divergente")
    return data


def _decodificar(data: bytes) -> str | None:
    """UTF-8 estrito, sem BOM alternativo (decisão 0044 do ramo, item 5); falha não é mascarada: devolve None, e o texto do membro fica `(None, sha256)` em `ler_textos_detalhado` (o documento não é descartado nem entra em `recusadas`)."""
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None

