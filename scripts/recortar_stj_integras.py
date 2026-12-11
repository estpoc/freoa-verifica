"""Recorte determinístico dos ZIPs oficiais de íntegras do STJ usados como fixtures (só biblioteca padrão).

Os pacotes oficiais trazem decisões que nomeiam pessoas, em boa parte habeas corpus; por isso o repositório público NÃO guarda
nenhum texto oficial: as fixtures publicadas têm textos inventados na mesma disposição. Este script é dos mantenedores e gera,
fora do repositório, o RECORTE oficial de cada ZIP: o mesmo ZIP sem os textos que não estão em `ESCOLHIDOS` (lista fixa de `seqDocumento`,
escolhida por leitura integral: nenhum dos textos mantidos nomeia pessoa natural como parte). Só são copiados, na
ordem do original, os membros de nome EXATO esperado: `AAAAMMDD/<seq>.txt` da lista fixa (dia de `DIAS`) mais o JSON
interno `metadadosAAAAMMDD.json` na disposição em subpasta (com os bytes inventados de `metadados_sinteticos`, não os do original), ou `<seq>.txt` na raiz; qualquer outro membro fica de fora.
DEFLATE, data fixa 1980-01-01, permissões 0644 e sistema de origem fixo (`create_system = 3`, igual em qualquer
plataforma). A mesma entrada dá o mesmo arquivo com a mesma implementação de DEFLATE (medido com Python 3.13.5,
zlib 1.3.1); com outra, o sha256 pode diferir do manifesto e a conferência o acusa.

Regenerar (os originais NUNCA entram no repositório; os ZIP oficiais são dados não confiáveis):

    python scripts/capturar_stj_integras.py --executar --saida DIR_ORIGINAIS     # DIR fora do repositório
    python -I scripts/recortar_stj_integras.py DIR_ORIGINAIS DIR_SAIDA --manifesto tests/fixtures/FIXTURES.json

`DIR_ORIGINAIS` tem `stj_integras_<aaaa_sN>_textos.zip` (nomes de chave, como a recaptura grava). `--manifesto` é
OBRIGATÓRIO: antes de ler cada original, o script confere o tamanho (`stat`) com o declarado na descrição da entrada do
manifesto e só então lê, no máximo esse tamanho, e confere o sha256; antes de abrir o ZIP vale o teto de tamanho; depois,
o sha256 do recorte com `sha256_recorte_oficial` da entrada (campo próprio: o `sha256` da entrada é o da fixture inventada
publicada, que não coincide com o do recorte oficial). Se qualquer conferência divergir, nada é gravado
e o código de saída é 1. `DIR_SAIDA` não pode ser `DIR_ORIGINAIS` nem ficar dentro dele, e o script nunca sobrescreve: se
`DIR_SAIDA/<nome>` já existe com outros bytes (ou não é arquivo comum), ou se há ali um `<nome>.captura.json` (pasta de
capturas oficiais), diverge e não grava nada; um destino idêntico ao recorte fica como está. Copiar os arquivos de
`DIR_SAIDA` para dentro do repositório NÃO é um passo deste procedimento: os recortes oficiais têm texto real e ficam em `DIR_SAIDA`,
fora do repositório, para os mantenedores (qualquer inclusão em `tests/fixtures/` é decisão deles, depois da leitura do Termo de Uso).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import uuid
import zipfile
from pathlib import Path

# seqDocumento mantidos, por pasta de fixture (`<aaaa>-s<N>`). Mudar a lista muda o recorte: atualize o manifesto.
ESCOLHIDOS: dict[str, tuple[str, ...]] = {
    "2022-s2": ("174210849",),
    "2023-s1": ("174252854", "173947926"),
    "2023-s2": ("198138898", "196379197"),
    "2024-s2": ("289486810", "289406858", "285998080"),
}
# Dia do ZIP original (`AAAAMMDD.zip`, em subpasta com JSON interno); None = disposição na raiz, sem JSON interno.
DIAS: dict[str, str | None] = {"2022-s2": "20221223", "2023-s1": "20230104", "2023-s2": "20230711", "2024-s2": None}
# Metadados INVENTADOS das três pastas com JSON interno (época `2022_2023`): o recorte troca o JSON interno do original por
# estes bytes, e o arquivo externo da fixture é idêntico (o leitor exige a identidade). Só os `seqDocumento` dos textos
# mantidos (`ESCOLHIDOS`) são os do original, para o cruzamento; o resto é fictício (sem pessoa, relator ou processo real).
# Colunas: seq, tipoDocumento, processo, recurso, teor, descricaoMonocratica, assuntos, dataRecebimento, dataDistribuicao.
_PUBLICACAO = {"2022-s2": 1671760800000, "2023-s1": 1672797600000, "2023-s2": 1689044400000}  # 00:00 em -02:00, -02:00 e -03:00
_SINTETICOS: dict[str, tuple[tuple, ...]] = {
    "2022-s2": (
        (174210849, "DECISÃO", "HC 9000001     ", None, "Resultado fictício A", "Descrição fictícia 1", "1001;1001", 1671500000000, 1671590000000),
        (910000001, "DECISÃO", "HC 9000002     ", None, "Resultado fictício D", "Descrição fictícia 2", "1002", 1671510000000, 1671600000000),
        (910000002, "DECISÃO", "HC 9000003     ", None, None, "Descrição fictícia 1", "1001;1003", 1671520000000, 1671610000000),
        (910000003, "DECISÃO", "RHC 9000004     ", None, "Resultado fictício B", "Descrição fictícia 3", "1004", 1671530000000, 1671620000000),
    ),
    "2023-s1": (
        (173947926, "DECISÃO", "REsp 9000005    ", None, "Resultado fictício C", "Descrição fictícia 4", "2001;2001", 1558500000000, 1559700000000),
        (174252854, "DECISÃO", "AREsp 9000006    ", "RECURSO FICTÍCIO A", "Resultado fictício A", "Descrição fictícia 5", "2002", 1558510000000, 1559710000000),
        (910000004, "DECISÃO", "REsp 9000007    ", "RECURSO FICTÍCIO B", "Resultado fictício B", "Descrição fictícia 6", "2003;2004", 1558520000000, 1559720000000),
        (910000005, "DECISÃO", "RE 9000008    ", "RECURSO FICTÍCIO C", "Resultado fictício D", "Descrição fictícia 7", "2005", 1558530000000, 1559730000000),
    ),
    "2023-s2": (
        (196379197, "ACÓRDÃO", "AREsp 9000009    ", "RECURSO FICTÍCIO D", "Resultado fictício A", None, "3001;3001", 1676500000000, 1677600000000),
        (196379197, "ACÓRDÃO", "AREsp 9000009    ", "RECURSO FICTÍCIO D", "Resultado fictício A", None, "3001;3001", 1676500000000, 1677600000000),
        (198138898, "DECISÃO", "HC 9000010    ", None, "Resultado fictício A", "Descrição fictícia 1", "3002", 1676510000000, 1677610000000),
        (910000006, "ACÓRDÃO", "REsp 9000011    ", "RECURSO FICTÍCIO B", "Resultado fictício C", None, "3003;3004", 1676520000000, 1677620000000),
        (910000006, "ACÓRDÃO", "REsp 9000011    ", "RECURSO FICTÍCIO B", "Resultado fictício C", None, "3003;3004", 1676520000000, 1677620000000),
        (910000007, "DECISÃO", "RHC 9000012    ", "RECURSO FICTÍCIO E", "Resultado fictício B", "Descrição fictícia 3", "3005", 1676530000000, 1677630000000),
    ),
}


def metadados_sinteticos(pasta: str) -> bytes:
    """Bytes do JSON de metadados inventado da pasta (determinístico): o do ZIP e o externo da fixture são estes."""
    itens = [{
        "seqDocumento": seq, "dataPublicacao": _PUBLICACAO[pasta], "tipoDocumento": tipo,
        "numeroRegistro": f"2099{seq % 10**8:08d}", "processo": proc, "dataRecebimento": receb, "dataDistribuicao": distr,
        "ministro": "RELATOR FICTÍCIO A", "recurso": recurso, "teor": teor, "descricaoMonocratica": desc, "assuntos": ass,
    } for seq, tipo, proc, recurso, teor, desc, ass, receb, distr in _SINTETICOS[pasta]]
    return (json.dumps(itens, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


MAX_ORIGINAL = 64 * 1024 * 1024  # bytes do arquivo original
MAX_MEMBRO = 5 * 1024 * 1024  # o do leitor (MAX_POR_ENTRADA)
MAX_ENTRADAS = 5000  # o do leitor
_ORIGINAL = re.compile(r"sha256 ([0-9a-f]{64}), ([0-9]+) bytes")


def nomes_esperados(seqs: tuple[str, ...] | list[str], dia: str | None) -> list[str]:
    """Nomes exatos que o recorte pode ter: os textos da lista fixa e, com dia, o JSON interno."""
    if dia is None:
        return [f"{q}.txt" for q in seqs]
    return [f"{dia}/{q}.txt" for q in seqs] + [f"metadados{dia}.json"]


def recortar_zip(bruto: bytes, seqs: tuple[str, ...] | list[str], dia: str | None = None,
                 interno: bytes | None = None) -> bytes:
    """O ZIP `bruto` só com os membros de nome exato esperado (`nomes_esperados`), na ordem original.
    Com `interno`, o JSON interno `metadadosAAAAMMDD.json` sai com estes bytes no lugar dos do original."""
    if len(bruto) > MAX_ORIGINAL:
        raise ValueError("original acima do limite de tamanho")
    esperados = set(nomes_esperados(seqs, dia))
    with zipfile.ZipFile(io.BytesIO(bruto)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRADAS:
            raise ValueError("original com entradas demais")
        nomes = [i.filename for i in infos]
        ausentes = esperados - set(nomes)
        if ausentes:
            raise ValueError(f"membro esperado ausente do ZIP original: {sorted(ausentes)}")
        if any(nomes.count(n) > 1 for n in esperados):
            raise ValueError("membro esperado repetido no ZIP original")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for i in infos:
                if i.filename not in esperados:
                    continue
                if i.file_size > MAX_MEMBRO:
                    raise ValueError(f"membro acima do limite de tamanho: {i.filename}")
                with zf.open(i) as f:
                    dados = f.read(MAX_MEMBRO + 1)
                if len(dados) > MAX_MEMBRO:
                    raise ValueError(f"membro acima do limite de tamanho: {i.filename}")
                if interno is not None and dia is not None and i.filename == f"metadados{dia}.json":
                    dados = interno
                zi = zipfile.ZipInfo(i.filename, (1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                zi.create_system = 3  # fixo: o padrão do `zipfile` muda com a plataforma (0 no Windows) e mudaria o sha256
                out.writestr(zi, dados)
    return buf.getvalue()


def _nome(pasta: str) -> str:
    return f"stj_integras_{pasta.replace('-', '_')}_textos.zip"


def _dentro(filho: Path, pai: Path) -> bool:
    return filho == pai or pai in filho.parents


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("originais", type=Path, help="diretório com os ZIP oficiais, fora do repositório")
    ap.add_argument("saida", type=Path, help="diretório dos recortes oficiais, fora do repositório (nem igual nem dentro de `originais`)")
    ap.add_argument("--manifesto", type=Path, required=True, help="FIXTURES.json: hash do original e `sha256_recorte_oficial` esperados (obrigatório)")
    args = ap.parse_args(argv)
    if _dentro(args.saida.resolve(), args.originais.resolve()):
        ap.error("saida não pode ser o diretório dos originais nem ficar dentro dele")
    manifesto = json.loads(args.manifesto.read_text(encoding="utf-8"))
    relatorio: dict[str, dict] = {}
    pendentes: dict[str, bytes] = {}
    divergencias: list[str] = []
    for pasta, seqs in ESCOLHIDOS.items():
        origem = args.originais / _nome(pasta)
        entrada = manifesto.get(origem.name[:-4], {})
        esperado = _ORIGINAL.search(entrada.get("proposito", ""))
        if not origem.is_file():
            divergencias.append(f"{pasta}: original ausente ({origem.name})")
            continue
        if esperado is None or "sha256_recorte_oficial" not in entrada:
            divergencias.append(f"{pasta}: o manifesto não declara o original nem o recorte oficial (sha256_recorte_oficial)")
            continue
        tamanho = origem.stat().st_size
        if tamanho != int(esperado.group(2)):  # ANTES de ler um byte: o `stat` custa nada, a leitura pode custar a memória
            divergencias.append(f"{pasta}: tamanho ou sha256 do original diferem do manifesto")
            continue
        if tamanho > MAX_ORIGINAL:
            divergencias.append(f"{pasta}: original acima do limite de tamanho")
            continue
        with origem.open("rb") as arquivo:
            bruto = arquivo.read(tamanho + 1)  # no máximo o tamanho conferido, mais um byte para flagrar crescimento
        sha_orig = hashlib.sha256(bruto).hexdigest()
        if sha_orig != esperado.group(1) or len(bruto) != tamanho:  # ANTES de abrir o ZIP
            divergencias.append(f"{pasta}: tamanho ou sha256 do original diferem do manifesto")
            continue
        try:
            recorte = recortar_zip(bruto, seqs, DIAS[pasta], metadados_sinteticos(pasta) if pasta in _SINTETICOS else None)
        except (ValueError, zipfile.BadZipFile) as exc:
            divergencias.append(f"{pasta}: {exc}")
            continue
        sha = hashlib.sha256(recorte).hexdigest()
        if sha != entrada["sha256_recorte_oficial"]:  # NÃO é o `sha256` da fixture publicada, que tem textos inventados
            divergencias.append(f"{pasta}: sha256 do recorte difere do manifesto (sha256_recorte_oficial)")
        pendentes[origem.name] = recorte
        relatorio[pasta] = {"arquivo": origem.name, "textos_mantidos": list(seqs), "original_bytes": len(bruto),
                            "original_sha256": sha_orig, "recorte_bytes": len(recorte), "recorte_sha256": sha}
    gravar: dict[str, bytes] = {}
    if not divergencias:  # a saída nunca sobrescreve o que já está lá: confere TODOS os nomes antes de gravar qualquer um
        for nome, dados in pendentes.items():
            destino = args.saida / nome
            pasta = next(p for p in ESCOLHIDOS if _nome(p) == nome)
            recibo = args.saida / f"{nome[:-4]}.captura.json"
            antes = len(divergencias)
            if destino.exists() or destino.is_symlink():
                if destino.is_symlink() or not destino.is_file() or destino.read_bytes() != dados:
                    divergencias.append(f"{pasta}: destino já existe com outro conteúdo ({nome})")  # idêntico: fica como está
            else:
                gravar[nome] = dados
            if recibo.exists() or recibo.is_symlink():
                divergencias.append(f"{pasta}: a saída tem recibo de captura ({recibo.name}): pasta de capturas oficiais, "
                                    "não é destino de recortes")
            if len(divergencias) > antes:
                gravar.pop(nome, None)
    if not divergencias:  # nada é gravado se alguma conferência divergiu: temporários e renomeio no fim
        args.saida.mkdir(parents=True, exist_ok=True)
        temporarios: list[tuple[Path, Path]] = []
        try:
            for nome, dados in gravar.items():
                tmp = args.saida / f".{nome}.{uuid.uuid4().hex[:12]}.tmp"  # nome novo e criação exclusiva: nunca trunca arquivo alheio
                with open(tmp, "xb") as f:
                    temporarios.append((tmp, args.saida / nome))
                    f.write(dados)
            while temporarios:
                os.replace(*temporarios[0])
                temporarios.pop(0)
        except BaseException:
            for tmp, _ in temporarios:  # só os criados por esta execução e ainda não renomeados
                tmp.unlink(missing_ok=True)
            raise
    print(json.dumps(relatorio, ensure_ascii=False, indent=1))
    for d in divergencias:
        print(d, file=sys.stderr)
    return 1 if divergencias else 0


if __name__ == "__main__":
    raise SystemExit(main())
