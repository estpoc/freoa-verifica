"""Épocas do pacote de íntegras do STJ (decisão XXXX): assinatura fechada, regras explícitas, recusa do par.

Fora da seção final, os pacotes da época `2022_2023` são SINTÉTICOS, montados aqui com `tests.zip_util` na estrutura vista em
pacotes oficiais (chaves, tipos, datas em milissegundos, `recurso` por extenso, membros
`AAAAMMDD/<seq>.txt` mais `metadadosAAAAMMDD.json`). Nenhum byte de pacote real está neste arquivo.
A época `atual` usa a fixture sintética do ramo (`tests/fixtures/stj_integras`). A seção final usa as fixtures de
`tests/fixtures/stj_integras/<aaaa-sN>/` (metadados e textos inventados, na disposição dos pacotes oficiais; metadados idênticos
ao JSON interno do ZIP), carregadas por `tests/stj_integras_fixtures.py`.
"""

import json
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from freoa_verifica.connectors import stj_integras_epocas as ep
from freoa_verifica.connectors.stj_integras import IntegrasInvalidas, ler_textos
from freoa_verifica.connectors.stj_integras_epocas import (
    EPOCA_2022_2023, EPOCA_ATUAL, EPOCA_MISTA, EPOCA_NAO_PREVISTA, METADADOS_INTERNOS_DIVERGENTES, PacoteRecusado,
    DATAS_MISTAS, TEXTO_SEM_METADADO, ler_pacote)
from tests import stj_integras_fixtures as fx
from tests.zip_util import zip_manual

FIX = Path(__file__).parent / "fixtures" / "stj_integras"
MD_ATUAL = (FIX / "metadados.json").read_bytes()
ZIP_ATUAL = (FIX / "textos.zip").read_bytes()
BRT = timezone(timedelta(hours=-3))
DIA = "20230518"


def _ms(ano, mes, dia, hora=0, minuto=0, seg=0, ms=0, tz=BRT) -> int:
    dt = datetime(ano, mes, dia, hora, minuto, seg, ms * 1000, tzinfo=tz)
    return (dt - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1)


def _item_2223(seq=1001, **mut) -> dict:
    base = {
        "seqDocumento": seq, "dataPublicacao": _ms(2023, 5, 18), "tipoDocumento": "ACÓRDÃO",
        "numeroRegistro": "202300000001", "processo": "HC 100001     ", "dataRecebimento": _ms(2023, 2, 21, 23),
        "dataDistribuicao": _ms(2023, 2, 22, 2, tz=BRT), "ministro": "MINISTRO SINTÉTICO",
        "recurso": "AGRAVO REGIMENTAL", "teor": "Negando", "descricaoMonocratica": None, "assuntos": "01.02.03.",
    }
    return {**base, **mut}


def _item_atual(seq=2001, **mut) -> dict:
    base = {
        "SeqDocumento": seq, "dataPublicacao": "2024-11-26", "tipoDocumento": "ACÓRDÃO",
        "numeroRegistro": "202400000002", "processo": "REsp 100002", "dataRecebimento": "2024-08-16",
        "dataDistribuição": "2024-08-19", "NM_MINISTRO": "MINISTRO SINTÉTICO", "recurso": "AgRg  ",
        "teor": "Negando", "descricaoMonocratica": None, "assuntos": "01.02.03.",
    }
    return {**base, **mut}


def _json(itens) -> bytes:
    return json.dumps(itens, ensure_ascii=False, indent=1).encode("utf-8")


def _zip_2223(itens, *, dia=DIA, json_interno=None, sem_textos=()) -> tuple[bytes, bytes]:
    """(metadados externos, ZIP) na disposição das capturas de 2022 e 2023, com um texto por item (menos `sem_textos`)."""
    md = _json(itens)
    membros = {f"{dia}/{i['seqDocumento']}.txt": f"ACÓRDÃO<br>texto {i['seqDocumento']}".encode()
               for i in itens if i["seqDocumento"] not in sem_textos}
    membros[f"metadados{dia}.json"] = md if json_interno is None else json_interno
    return md, zip_manual(membros)


def _raiz(itens, seqs=None) -> bytes:
    return zip_manual({f"{s}.txt": f"ACÓRDÃO<br>texto {s}".encode() for s in (seqs or [i["SeqDocumento"] for i in itens])})


def _recusa(motivo, md, z, **kw) -> PacoteRecusado:
    with pytest.raises(PacoteRecusado) as exc:
        ler_pacote(md, z, **kw)
    assert exc.value.motivo == motivo and isinstance(exc.value, IntegrasInvalidas)
    return exc.value


# ---- época atual: a regra geral passa sem alteração -----------------------------------------------------------------
def test_epoca_atual_com_a_fixture_do_ramo_entrega_o_item_sem_alteracao():
    pac = ler_pacote(MD_ATUAL, ZIP_ATUAL, content_type="application/json")
    brutos = json.loads(MD_ATUAL.decode("utf-8"))
    assert pac.epoca == EPOCA_ATUAL and pac.disposicao == "raiz"
    assert [i.metadados for i in pac.itens] == brutos  # nada convertido, nada traduzido
    assert [i.seq for i in pac.itens] == [str(b["SeqDocumento"]) for b in brutos]
    assert all(i.recurso_por_extenso is None and i.literais == {} for i in pac.itens)
    assert set(pac.textos) == {i.seq for i in pac.itens}  # o ZIP herdado traz um texto por item
    assert not pac.recusas and pac.duplicatas_identicas == 0 and pac.textos_recusados == {}


def test_par_herdado_do_ramo_foi_reduzido_aos_dois_itens_sem_texto_de_pessoa_natural():
    # o par deixou de ser idêntico ao do ramo `feat/stj-integras-1.4` (o item cujo texto identificava pessoa natural como parte
    # saiu junto com o texto) e o manifesto o declara
    brutos = json.loads(MD_ATUAL.decode("utf-8"))
    assert [b["SeqDocumento"] for b in brutos] == [403805548, 403437651]
    assert sorted(ler_textos(ZIP_ATUAL)) == ["403437651", "403805548"]
    manifesto = json.loads((Path(__file__).parent / "fixtures" / "FIXTURES.json").read_text(encoding="utf-8"))
    for chave in ("stj_integras_metadados", "stj_integras_textos"):
        assert "NÃO é idêntico" in manifesto[chave]["proposito"] and "feat/stj-integras-1.4" in manifesto[chave]["proposito"]


def test_epoca_atual_so_aceita_a_forma_que_alguma_fixture_prova():
    # `dataDistribuição` com cedilha, texto, e `assuntos` texto: capturas de 2024 e `metadados.json` do ramo
    item = _item_atual()
    assert ler_pacote(_json([item]), _raiz([item])).itens[0].metadados == item


@pytest.mark.parametrize("item", [
    {k: v for k, v in _item_atual().items() if k != "dataDistribuição"} | {"dataDistribuicao": "2024-08-19"},  # sem cedilha
    _item_atual(**{"dataDistribuição": None}),
    _item_atual(assuntos=None),
    _item_atual(recurso=1),
    _item_atual(dataRecebimento=None),
])
def test_epoca_atual_fora_da_forma_provada_e_epoca_nao_prevista(item):
    _recusa(EPOCA_NAO_PREVISTA, _json([item]), _raiz([{"SeqDocumento": 1}]))


def test_epoca_atual_a_regra_geral_do_zip_nao_muda():
    # a leitura geral continua recusando o que a época 2022_2023 admite só na sua disposição
    _, z = _zip_2223([_item_2223()])
    with pytest.raises(IntegrasInvalidas, match="zip_nome_inesperado"):
        ler_textos(z)


# ---- época 2022_2023: regras explícitas -------------------------------------------------------------------------------
def test_epoca_2022_2023_normaliza_para_o_formato_canonico():
    itens = [_item_2223(1001), _item_2223(1002, recurso=None, processo="REsp 5   ")]
    md, z = _zip_2223(itens)
    pac = ler_pacote(md, z, content_type="application/json")
    assert pac.epoca == EPOCA_2022_2023 and pac.disposicao == "subpasta_data"
    a, b = pac.itens
    assert a.metadados == {
        "SeqDocumento": 1001, "dataPublicacao": "2023-05-18", "tipoDocumento": "ACÓRDÃO",
        "numeroRegistro": "202300000001", "processo": "HC 100001", "NM_MINISTRO": "MINISTRO SINTÉTICO",
        "teor": "Negando", "descricaoMonocratica": None, "assuntos": "01.02.03."}
    assert a.seq == "1001" and a.epoca == EPOCA_2022_2023
    assert a.literais == {"dataRecebimento": _ms(2023, 2, 21, 23), "dataDistribuicao": _ms(2023, 2, 22, 2)}
    assert b.metadados["processo"] == "REsp 5" and b.recurso_por_extenso is None
    assert sorted(pac.textos) == ["1001", "1002"] and pac.textos["1001"][0] == "ACÓRDÃO<br>texto 1001"
    assert not pac.recusas and pac.duplicatas_identicas == 0


def test_processo_perde_so_os_espacos_a_direita():
    md, z = _zip_2223([_item_2223(processo="  HC  7 \t ")])
    assert ler_pacote(md, z).itens[0].metadados["processo"] == "  HC  7"  # rstrip: o começo e o meio ficam


def test_recurso_por_extenso_fica_literal_e_nunca_vira_sigla_nem_none():
    for extenso in ("AGRAVO REGIMENTAL", "EMBARGOS DE DECLARAÇÃO", "agravo  interno ", ""):
        md, z = _zip_2223([_item_2223(recurso=extenso)])
        item, = ler_pacote(md, z).itens
        assert item.recurso_por_extenso == extenso
        assert "recurso" not in item.metadados  # ausência: não passa por "sem recurso" no vínculo


@pytest.mark.parametrize("quando", [
    _ms(2023, 5, 18, 0, 0, 0, 1), _ms(2023, 5, 18, 0, 0, 1), _ms(2023, 5, 18, 1), _ms(2023, 5, 17, 23, 59, 59, 999),
    _ms(2023, 5, 18, tz=timezone.utc),  # meia-noite em UTC = 21:00 em -03:00
    _ms(2023, 5, 18, tz=timezone(timedelta(hours=-1))),
    _ms(2023, 5, 18, 2, tz=timezone(timedelta(hours=-2))),
    _ms(2023, 5, 18, tz=timezone(timedelta(hours=-4))),  # deslocamento não previsto
])
def test_data_fora_da_meia_noite_em_menos_tres_ou_menos_dois_e_recusada(quando):
    md, z = _zip_2223([_item_2223(1001, dataPublicacao=quando), _item_2223(1002)])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1002"]
    assert [(r.seq, r.motivo) for r in pac.recusas] == [("1001", "data_publicacao_nao_e_meia_noite_brt")]


@pytest.mark.parametrize("quando, motivo", [
    (-86400000, "data_publicacao_fora_do_intervalo"), (10**18, "data_publicacao_fora_do_intervalo"),
])
def test_data_fora_do_intervalo_recusa_o_item(quando, motivo):
    md, z = _zip_2223([_item_2223(dataPublicacao=quando)])
    pac = ler_pacote(md, z)
    assert not pac.itens and [r.motivo for r in pac.recusas] == [motivo]


@pytest.mark.parametrize("fuso", [-3, -2])
def test_meia_noite_em_menos_tres_ou_menos_dois_vale_e_da_o_mesmo_dia(fuso):
    # visto em 23/12/2022 e 04/01/2023 (02:00Z = meia-noite em -02:00), sem causa confirmada
    md, z = _zip_2223([_item_2223(dataPublicacao=_ms(2023, 5, 18, tz=timezone(timedelta(hours=fuso))))])
    assert ler_pacote(md, z).itens[0].metadados["dataPublicacao"] == "2023-05-18"


def test_sem_pasta_para_conferir_o_dia_menos_dois_nao_vale():
    # ZIP vazio: não há dia de pasta; 17/05/2023 23:00 em -03:00 NÃO pode virar 2023-05-18 por -02:00
    for ms, esperado in ((_ms(2023, 5, 18), "2023-05-18"), (_ms(2023, 5, 18, tz=timezone(timedelta(hours=-2))), None)):
        pac = ler_pacote(_json([_item_2223(dataPublicacao=ms)]), zip_manual({}))
        if esperado:
            assert pac.itens[0].metadados["dataPublicacao"] == esperado
        else:
            assert not pac.itens and [r.motivo for r in pac.recusas] == ["data_publicacao_nao_e_meia_noite_brt"]


def test_menos_dois_com_pasta_so_vale_se_for_o_dia_da_pasta():
    ms = _ms(2023, 5, 19, tz=timezone(timedelta(hours=-2)))  # meia-noite de 19/05 em -02:00; a pasta é 18/05
    md, z = _zip_2223([_item_2223(dataPublicacao=ms)])
    assert [r.motivo for r in ler_pacote(md, z).recusas] == ["data_publicacao_diverge_do_dia_do_zip"]


def test_data_diferente_do_dia_da_pasta_do_zip_recusa_o_item():
    md, z = _zip_2223([_item_2223(1001, dataPublicacao=_ms(2023, 5, 19)), _item_2223(1002)])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1002"]
    assert [(r.seq, r.motivo) for r in pac.recusas] == [("1001", "data_publicacao_diverge_do_dia_do_zip")]


def test_data_de_recebimento_que_nao_e_meia_noite_nao_recusa_o_item():
    md, z = _zip_2223([_item_2223(dataRecebimento=_ms(2023, 2, 21, 23, 17))])
    assert len(ler_pacote(md, z).itens) == 1


def test_seq_repetido_identico_colapsa_e_e_contado():
    md, z = _zip_2223([_item_2223(1001), _item_2223(1001), _item_2223(1001), _item_2223(1002)])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1001", "1002"] and pac.duplicatas_identicas == 2 and not pac.recusas


@pytest.mark.parametrize("quando", [
    "2024-02-30", "2024-13-45", "2024-00-10", "2023-02-29", "0000-01-01", "xx", "", "2024-1-1", "20241126", "2024-W48-2",
    "2024-11-26 ", " 2024-11-26", "2024-11-26\n", "2024-11-26T00:00:00", "２０２４-11-26", "2024/11/26",
])
def test_epoca_atual_data_de_publicacao_em_texto_so_vale_se_for_data_real_aaaa_mm_dd(quando):
    pac = ler_pacote(_json([_item_atual(2001, dataPublicacao=quando), _item_atual(2002)]), _raiz([], [2001, 2002]))
    assert [i.seq for i in pac.itens] == ["2002"]  # o item some; o pacote e o outro item seguem (como na outra época)
    assert [(r.seq, r.motivo) for r in pac.recusas] == [("2001", "data_publicacao_invalida")]


@pytest.mark.parametrize("campo, motivo", [("dataRecebimento", "data_recebimento_invalida"),
                                           ("dataDistribuição", "data_distribuicao_invalida")])
@pytest.mark.parametrize("quando", ["2024-02-30", "xx", "", "2024-13-45", "20241126", "2024-11-26 ", "２０２４-11-26"])
def test_epoca_atual_datas_de_recebimento_e_distribuicao_tambem_sao_datas_reais(campo, motivo, quando):
    pac = ler_pacote(_json([_item_atual(2001, **{campo: quando}), _item_atual(2002)]), _raiz([], [2001, 2002]))
    assert [i.seq for i in pac.itens] == ["2002"] and [(r.seq, r.motivo) for r in pac.recusas] == [("2001", motivo)]


def test_fixture_nenhum_item_de_2024_nem_do_par_herdado_e_recusado_pelas_tres_datas_textuais():
    # nenhuma das três datas textuais de nenhum item é recusada (todas AAAA-MM-DD reais)
    for md, z in ((fx.metadados(fx.PASTA_ATUAL), fx.zip_textos(fx.PASTA_ATUAL)), (MD_ATUAL, ZIP_ATUAL)):
        pac = ler_pacote(md, z)
        assert not pac.recusas and len(pac.itens) == len({b["SeqDocumento"] for b in json.loads(md.decode("utf-8"))})


@pytest.mark.parametrize("quando", ["2024-02-29", "2024-12-31", "2026-10-08", "0001-01-01"])
def test_epoca_atual_data_de_publicacao_real_passa_sem_alteracao(quando):
    item = _item_atual(2001, dataPublicacao=quando)
    assert ler_pacote(_json([item]), _raiz([item])).itens[0].metadados == item


def test_epoca_atual_copias_identicas_com_data_invalida_sao_recusadas_todas():
    ruim = _item_atual(2001, dataPublicacao="2024-02-30")
    pac = ler_pacote(_json([ruim, ruim]), _raiz([], [2001]))
    assert not pac.itens and [r.motivo for r in pac.recusas] == ["data_publicacao_invalida"] * 2


def test_duplicatas_identicas_so_conta_copia_colapsada_de_item_entregue():
    # a mesma cópia repetida de um item antigo cuja data é recusada: nada é entregue, logo nada foi colapsado
    md, z = _zip_2223([_item_2223(1001, dataPublicacao=-1), _item_2223(1001, dataPublicacao=-1)])
    pac = ler_pacote(md, z)
    assert not pac.itens and [r.motivo for r in pac.recusas] == ["data_publicacao_fora_do_intervalo"] * 2
    assert pac.duplicatas_identicas == 0
    # misturado: o grupo entregue conta (3 cópias = 2 colapsadas), o recusado não
    md, z = _zip_2223([_item_2223(1002), _item_2223(1002), _item_2223(1002),
                       _item_2223(1001, dataPublicacao=-1), _item_2223(1001, dataPublicacao=-1)])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1002"] and pac.duplicatas_identicas == 2 and len(pac.recusas) == 2


def test_seq_repetido_divergente_recusa_todas_as_copias_sem_escolher():
    md, z = _zip_2223([_item_2223(1001, teor="Negando"), _item_2223(1002), _item_2223(1001, teor="Dando")])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1002"]
    assert [(r.seq, r.motivo) for r in pac.recusas] == [("1001", "seq_repetido_divergente")] * 2
    md, z = _zip_2223([_item_2223(1001), _item_2223(1001, teor="x"), _item_2223(1001, teor="y"), _item_2223(1001)])
    pac4 = ler_pacote(md, z)
    assert len(pac4.recusas) == 4 and pac4.duplicatas_identicas == 0  # uma recusa por cópia; divergente não conta como duplicata
    assert pac.duplicatas_identicas == 0
    assert "1001" not in pac.textos and pac.textos_recusados == {"1001": "item_nao_entregue"}  # texto sem item entregue não se entrega


def test_seq_repetido_vale_tambem_na_epoca_atual():
    a, b = _item_atual(5), _item_atual(5, teor="Dando")
    pac = ler_pacote(_json([a, a, b, _item_atual(6)]), _raiz([a, _item_atual(6)]))
    assert [i.seq for i in pac.itens] == ["6"] and [r.motivo for r in pac.recusas] == ["seq_repetido_divergente"] * 3
    pac = ler_pacote(_json([a, a]), _raiz([a]))
    assert [i.seq for i in pac.itens] == ["5"] and pac.duplicatas_identicas == 1


def test_seq_fora_do_intervalo_recusa_o_item():
    md, z = _zip_2223([_item_2223(-1), _item_2223(10**15)], sem_textos={-1, 10**15})
    pac = ler_pacote(md, z)
    assert not pac.itens and sorted(r.motivo for r in pac.recusas) == ["seq_invalido"] * 2


def test_zip_sem_textos_de_alguns_itens_nao_recusa_o_par():
    itens = [_item_2223(1001), _item_2223(1002)]
    md, z = _zip_2223(itens, sem_textos={1002})
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1001", "1002"] and list(pac.textos) == ["1001"]


# ---- par incoerente: texto do ZIP cujo seq não existe nos metadados (o inverso, item sem texto, segue valendo) ---------
def test_atual_com_texto_de_seq_ausente_dos_metadados_recusa_o_par_inteiro():
    a, b = _item_atual(2001), _item_atual(2002)
    exc = _recusa(TEXTO_SEM_METADADO, _json([a, b]), _raiz([a, b], seqs=[2001, 2002, 9999]))
    assert "9999" not in str(exc)  # o detalhe não carrega dado do pacote


def test_2022_2023_com_texto_de_seq_ausente_dos_metadados_recusa_o_par_inteiro():
    itens = [_item_2223(1001), _item_2223(1002)]
    md = _json(itens)
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"{DIA}/7777.txt": b"y", f"metadados{DIA}.json": md})
    _recusa(TEXTO_SEM_METADADO, md, z)


def test_texto_recusado_por_divergencia_local_central_tambem_conta_como_texto_do_zip():
    a = _item_atual(2001)
    z = zip_manual({"2001.txt": b"x", "9999.txt": b"y"}, local={"crc": 1})  # as duas entradas saem em `textos_recusados`
    _recusa(TEXTO_SEM_METADADO, _json([a]), z)


def test_texto_de_item_recusado_pela_regra_da_epoca_nao_e_texto_sem_metadado():
    # o seq existe nos metadados (o item é que foi recusado): o par segue, como antes
    md, z = _zip_2223([_item_2223(1001, dataPublicacao=_ms(2023, 5, 19)), _item_2223(1002)])
    pac = ler_pacote(md, z)
    assert [i.seq for i in pac.itens] == ["1002"] and sorted(pac.textos) == ["1002"]  # o texto do item recusado não é entregue
    assert pac.textos_recusados == {"1001": "item_nao_entregue"}


def test_nome_do_texto_com_zeros_a_esquerda_nao_casa_com_o_seq_inteiro():
    a = _item_atual(5)
    _recusa(TEXTO_SEM_METADADO, _json([a]), zip_manual({"005.txt": b"x"}))


def test_fixture_json_de_um_dia_com_zip_de_outro_dia_da_mesma_epoca_e_recusado():
    # a fixture herdada do ramo (08/10/2026) com os metadados de 2024 da pasta 2024-s2: mesma época, dias diferentes
    _recusa(TEXTO_SEM_METADADO, fx.metadados(fx.PASTA_ATUAL), ZIP_ATUAL)


# ---- um pacote diário tem UMA data de publicação (nos pacotes oficiais observados e nas fixtures do repositório) ----
@pytest.mark.parametrize("pasta", fx.PASTAS)
def test_fixture_cada_pacote_tem_uma_unica_data_de_publicacao(pasta):
    pac = ler_pacote(fx.metadados(pasta), fx.zip_textos(pasta))
    assert len({i.metadados["dataPublicacao"] for i in pac.itens}) == 1 and pac.itens


def test_fixture_par_herdado_tem_uma_unica_data_de_publicacao():
    assert len({i.metadados["dataPublicacao"] for i in ler_pacote(MD_ATUAL, ZIP_ATUAL).itens}) == 1


def test_atual_com_itens_de_duas_publicacoes_e_recusado_inteiro():
    # o caso do parecer: um item de 26/12/2024 (fixture 2024-s2) somado aos dois do par herdado de 08/10/2026
    mistos = json.loads(MD_ATUAL.decode("utf-8")) + fx.itens(fx.PASTA_ATUAL)[:1]
    seqs = [str(i["SeqDocumento"]) for i in mistos]
    z = zip_manual({f"{q}.txt": b"x" for q in seqs[:2]})
    exc = _recusa(DATAS_MISTAS, _json(mistos), z)
    assert "2024" not in str(exc) and "2026" not in str(exc)  # o detalhe só conta, não carrega dado do pacote


def test_data_de_item_recusado_por_outro_motivo_tambem_conta_para_a_data_unica():
    # o contraexemplo do parecer: duas cópias divergentes (só em `teor`) de um item de 2024 saem por `seq_repetido_divergente`
    # mas a data delas é legível e diferente da dos itens de 2026: o pacote é misto, e o texto de 2024 não é entregue
    base = json.loads(MD_ATUAL.decode("utf-8"))
    velho = fx.itens(fx.PASTA_ATUAL)[0]
    copias = [velho, {**velho, "teor": "outro teor"}]
    seqs = [str(i["SeqDocumento"]) for i in base + copias]
    z = zip_manual({f"{q}.txt": b"x" for q in seqs})
    _recusa(DATAS_MISTAS, _json(base + copias), z)


def test_texto_do_zip_sem_item_entregue_nao_e_entregue():
    a, b = _item_atual(1), _item_atual(2, dataRecebimento="2024-02-30")  # o 2 é recusado: o texto dele não vale
    pac = ler_pacote(_json([a, b]), _raiz([a, b]))
    assert [i.seq for i in pac.itens] == ["1"] and set(pac.textos) == {"1"}
    assert pac.textos_recusados == {"2": "item_nao_entregue"}


def test_atual_com_a_mesma_data_em_todos_os_itens_segue_valendo():
    a, b = _item_atual(1), _item_atual(2)
    assert len(ler_pacote(_json([a, b]), _raiz([a, b])).itens) == 2


def test_2022_2023_sem_dia_de_pasta_com_dois_dias_e_recusado_inteiro():
    itens = [_item_2223(1001, dataPublicacao=_ms(2023, 5, 18)), _item_2223(1002, dataPublicacao=_ms(2023, 5, 19))]
    _recusa(DATAS_MISTAS, _json(itens), zip_manual({}))


def test_item_recusado_por_data_invalida_nao_conta_como_segunda_data():
    # o item de data impossível sai sozinho (`data_publicacao_invalida`); o pacote tem uma só data entre os entregues
    a, b = _item_atual(1), _item_atual(2, dataPublicacao="2024-02-30")
    pac = ler_pacote(_json([a, b]), _raiz([], [1, 2]))
    assert [i.seq for i in pac.itens] == ["1"] and [r.motivo for r in pac.recusas] == ["data_publicacao_invalida"]


def test_dia_sem_item_e_sem_membro_e_vazio():
    pac = ler_pacote(b"[]", zip_manual({}))
    assert pac.epoca == "vazia" and pac.disposicao == "vazia" and not pac.itens
    _recusa(EPOCA_NAO_PREVISTA, b"[]", _raiz([], ["1"]))


@pytest.mark.parametrize("item", [_item_2223(), _item_atual()])
def test_zip_vazio_com_metadados_de_qualquer_epoca_entrega_os_itens_sem_texto(item):
    pac = ler_pacote(_json([item]), zip_manual({}))
    assert len(pac.itens) == 1 and pac.textos == {} and pac.disposicao == "vazia"


# ---- assinatura fechada: o que não casa recusa o par, sem item algum ---------------------------------------------------
@pytest.mark.parametrize("nome, item", [
    ("chave_extra", {**_item_2223(), "novo": 1}),
    ("chave_ausente", {k: v for k, v in _item_2223().items() if k != "teor"}),
    ("chave_renomeada", {("ministro_" if k == "ministro" else k): v for k, v in _item_2223().items()}),
    ("data_em_texto_na_chave_da_epoca_2223", _item_2223(dataPublicacao="2023-05-18")),
    ("data_em_ms_na_chave_da_atual", _item_atual(dataPublicacao=1684378800000)),
    ("seq_texto", _item_2223(seqDocumento="1001")),
    ("seq_booleano", _item_2223(seqDocumento=True)),
    ("seq_decimal", _item_2223(seqDocumento=1001.0)),
    ("recurso_numero", _item_2223(recurso=1)),
    ("data_de_recebimento_nula", _item_2223(dataRecebimento=None)),
    ("assuntos_nulo_na_2223", _item_2223(assuntos=None)),
    ("processo_nulo", _item_2223(processo=None)),
    ("chaves_das_duas_epocas", {**_item_2223(), **_item_atual()}),
    ("grafia_antiga_2010", {k: v for k, v in _item_atual().items() if k != "descricaoMonocratica"}
     | {"descricaoMonocratica/Colegiada": "x"}),
])
def test_fora_de_toda_assinatura_e_epoca_nao_prevista(nome, item):
    exc = _recusa(EPOCA_NAO_PREVISTA, _json([item]), _raiz([{"SeqDocumento": 1}]))
    assert str(exc).startswith("epoca_nao_prevista")


def test_um_item_fora_da_assinatura_derruba_o_pacote_inteiro_nenhum_item_sai():
    itens = [_item_2223(1001), _item_2223(1002, extra="x"), _item_2223(1003)]
    md, z = _zip_2223(itens)
    _recusa(EPOCA_NAO_PREVISTA, md, z)


def test_itens_de_epocas_diferentes_no_mesmo_json_sao_epoca_nao_prevista():
    _recusa(EPOCA_NAO_PREVISTA, _json([_item_atual(), _item_2223()]), _raiz([_item_atual()]))


def test_o_detalhe_da_recusa_so_leva_nomes_de_chave():
    exc = _recusa(EPOCA_NAO_PREVISTA, _json([_item_2223(processo=None, ministro="SEGREDO")]), zip_manual({}))
    assert "SEGREDO" not in str(exc)


# ---- época mista: metadados de uma, ZIP de outra (Review Focus 1) -----------------------------------------------------
def test_metadados_2022_2023_com_zip_na_raiz_e_epoca_mista():
    item = _item_2223()
    exc = _recusa(EPOCA_MISTA, _json([item]), _raiz([{"SeqDocumento": 1001}]))
    assert "2022_2023" in exc.detalhe and "raiz" in exc.detalhe


def test_metadados_atuais_com_zip_em_subpasta_e_epoca_mista():
    item = _item_atual()
    md = _json([item])
    z = zip_manual({f"{DIA}/2001.txt": b"x", f"metadados{DIA}.json": md})
    _recusa(EPOCA_MISTA, md, z)


def test_epoca_mista_nao_entrega_nenhum_item_nem_vinculo_parcial():
    md, z = _zip_2223([_item_2223(1001), _item_2223(1002)])
    with pytest.raises(PacoteRecusado):
        ler_pacote(_json([_item_atual(1001)]), z)  # a exceção é o único resultado: não há Pacote


# ---- disposição do ZIP -------------------------------------------------------------------------------------------------
def test_json_interno_diferente_do_externo_em_um_byte_recusa_o_par():
    md, _ = _zip_2223([_item_2223()])
    _, z = _zip_2223([_item_2223()], json_interno=md + b"\n")
    _recusa(METADADOS_INTERNOS_DIVERGENTES, md, z)
    _, z2 = _zip_2223([_item_2223()], json_interno=md.replace(b"Negando", b"Negandu"))
    _recusa(METADADOS_INTERNOS_DIVERGENTES, md, z2)


def test_json_interno_identico_com_content_type_declarado_e_aceito():
    md, z = _zip_2223([_item_2223()])
    assert len(ler_pacote(md, z, content_type="application/json; charset=utf-8").itens) == 1


@pytest.mark.parametrize("nomes", [
    {f"{DIA}/1.txt": b"x"},  # sem o JSON interno
    {f"{DIA}/1.txt": b"x", "metadados20230519.json": b"[]"},  # data do JSON difere da pasta
    {f"{DIA}/1.txt": b"x", "20230519/2.txt": b"x", f"metadados{DIA}.json": b"[]"},  # duas pastas
    {f"{DIA}/1.txt": b"x", f"metadados{DIA}.json": b"[]", "metadados20230519.json": b"[]"},  # dois JSON
    {f"{DIA}/sub/1.txt": b"x", f"metadados{DIA}.json": b"[]"},  # pasta funda
    {f"x/{DIA}/1.txt": b"x", f"metadados{DIA}.json": b"[]"},  # pasta do dia dentro de outra pasta
    {f"{DIA}/1.txt": b"x", f"{DIA}/leia-me.txt": b"x", f"metadados{DIA}.json": b"[]"},  # nome fora do formato
    {"1.txt": b"x", f"metadados{DIA}.json": b"[]"},  # raiz misturada com JSON
    {f"{DIA}/1.txt": b"x", f"metadados{DIA}.json": b"[]", "outro.json": b"[]"},
    {"20231318/1.txt": b"x", "metadados20231318.json": b"[]"},  # dia que não existe
    {"x.txt": b"x"},
])
def test_disposicao_do_zip_fora_das_duas_vistas_e_epoca_nao_prevista(nomes):
    # metadados VÁLIDOS: com `[]` a recusa viria de `metadados_vazios_com_membros_no_zip`, e a disposição não seria testada
    exc = _recusa(EPOCA_NAO_PREVISTA, _json([_item_2223()]), zip_manual(nomes))
    assert exc.detalhe == "disposicao_do_zip_nao_prevista"


def test_limites_e_conferencias_do_zip_valem_na_disposicao_em_subpasta():
    md = _json([_item_2223()])
    # entrada de texto com CRC local divergente: só a entrada é recusada, o pacote segue
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": md}, local={"crc": 1})
    with pytest.raises(IntegrasInvalidas, match="zip_metadados_recusado: zip_local_crc_divergente"):
        ler_pacote(md, z)  # o mesmo defeito no JSON interno recusa o par
    md2 = _json([_item_2223(), _item_2223(1002)])
    ok = zip_manual({f"{DIA}/1001.txt": b"x", f"{DIA}/1002.txt": b"y", f"metadados{DIA}.json": md2})
    assert sorted(ler_pacote(md2, ok).textos) == ["1001", "1002"]


def test_entrada_de_texto_recusada_na_subpasta_fica_em_textos_recusados():
    md = _json([_item_2223()])
    z = bytearray(zip_manual({f"{DIA}/1001.txt": b"texto", f"metadados{DIA}.json": md}))
    pos = z.index(b"PK\x01\x02")  # primeiro registro central = o texto; corrompe o CRC declarado
    z[pos + 16:pos + 20] = struct.pack("<I", 1)
    pac = ler_pacote(md, bytes(z))
    assert pac.textos == {} and pac.textos_recusados == {"1001": "zip_local_crc_divergente"}


def test_zip64_e_estrutura_fora_da_estrita_continuam_recusados_na_subpasta():
    md = _json([_item_2223()])
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": md}, z64_local=(1, 1), z64_central=True)
    with pytest.raises(IntegrasInvalidas, match="zip_estrutura_nao_suportada:zip64"):
        ler_pacote(md, z)
    ok = zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": md})
    with pytest.raises(IntegrasInvalidas, match="zip_estrutura_nao_suportada:eocd_nao_final"):
        ler_pacote(md, ok + b"\x00")


def test_json_interno_acima_do_limite_por_entrada_recusa_o_recurso():
    md = _json([_item_2223()])
    grande = md + b" " * (5 * 1024 * 1024)
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": grande})
    with pytest.raises(IntegrasInvalidas, match="zip_entrada_grande"):
        ler_pacote(md, z)


def _com_nome_repetido() -> tuple[bytes, bytes]:
    md = _json([_item_2223(1001), _item_2223(1002)])
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"{DIA}/1002.txt": b"y", f"metadados{DIA}.json": md})
    dup = z.replace(b"1002.txt", b"1001.txt")  # mesmo tamanho: local e central ficam coerentes
    assert dup != z and dup.count(f"{DIA}/1001.txt".encode()) == 4
    return md, dup


def test_texto_com_nome_repetido_no_zip_e_recusado_por_zip_seq_repetido():
    md, dup = _com_nome_repetido()
    with pytest.raises(IntegrasInvalidas, match="zip_seq_repetido"):
        ler_pacote(md, dup)


def test_metadados_com_nome_repetido_chega_a_zip_nome_repetido_no_percurso():
    # `ler_pacote` recusa antes (dois JSON na raiz = disposição não prevista); o percurso portado levanta o seu motivo
    from freoa_verifica.connectors.stj_integras import percorrer_zip
    md = _json([_item_2223()])
    z = zip_manual({"metadados20230518.jsoo": md, "metadados20230519.json": md}).replace(b"jsoo", b"json")
    z = z.replace(b"20230519", b"20230518")
    with pytest.raises(IntegrasInvalidas, match="zip_nome_repetido"):
        percorrer_zip(z, lambda nome: ("metadados", nome))
    with pytest.raises(PacoteRecusado):
        ler_pacote(md, z)


# ---- regras gerais antes da época --------------------------------------------------------------------------------------
def test_metadados_fora_de_utf8_continuam_recusados_pela_regra_geral():
    md = _json([_item_2223()])
    with pytest.raises(IntegrasInvalidas, match="metadados_nao_utf8"):
        ler_pacote(md.decode("utf-8").encode("utf-16"), zip_manual({}), content_type="application/json")
    with pytest.raises(IntegrasInvalidas, match="metadados_nao_lista"):
        ler_pacote(b"{}", zip_manual({}))


def test_zip_invalido_continua_zip_invalido():
    with pytest.raises(IntegrasInvalidas, match="zip_invalido"):
        ler_pacote(b"[]", b"nao e zip")


@pytest.mark.repositorio  # lê o código-fonte do pacote por caminho; fora da seleção da wheel
def test_a_camada_nao_importa_rede_banco_nem_relogio():
    fonte = Path(ep.__file__).read_text(encoding="utf-8")
    for proibido in ("import socket", "import sqlite3", "freoa_verifica.transport", "datetime.now", "time.time",
                     "urllib", "requests"):
        assert proibido not in fonte, proibido


# ---- fixtures da pasta stj_integras (metadados e textos inventados, na disposição do pacote oficial; ver o manifesto) ----
def _dia_da_pasta(pasta: str) -> str:
    nomes = fx.membros(pasta)
    return next(n[9:17] for n in nomes if n.startswith("metadados"))


@pytest.mark.parametrize("pasta", fx.PASTAS_2022_2023)
def test_fixture_epoca_2022_2023_e_reconhecida_com_zip_em_subpasta(pasta):
    pac = ler_pacote(fx.metadados(pasta), fx.zip_textos(pasta), content_type="application/json")
    brutos = fx.itens(pasta)
    assert pac.epoca == EPOCA_2022_2023 and pac.disposicao == "subpasta_data" and not pac.recusas
    distintos = {b["seqDocumento"] for b in brutos}
    assert len(pac.itens) == len(distintos) and pac.duplicatas_identicas == len(brutos) - len(distintos)
    dia = _dia_da_pasta(pasta)
    assert {i.metadados["dataPublicacao"].replace("-", "") for i in pac.itens} == {dia}  # vale em -03:00 e em -02:00
    assert fx.membros(pasta)[f"metadados{dia}.json"] == fx.metadados(pasta)  # JSON interno idêntico ao externo
    assert set(pac.textos) <= {i.seq for i in pac.itens} and pac.textos and not pac.textos_recusados
    for i in pac.itens:
        assert "recurso" not in i.metadados and set(i.literais) == {"dataRecebimento", "dataDistribuicao"}
    extensos = {b["recurso"] for b in brutos if b["recurso"] is not None}
    assert {i.recurso_por_extenso for i in pac.itens if i.recurso_por_extenso} == extensos


def test_fixture_epoca_atual_2024_passa_sem_alteracao():
    pasta = fx.PASTA_ATUAL
    pac = ler_pacote(fx.metadados(pasta), fx.zip_textos(pasta))
    assert pac.epoca == EPOCA_ATUAL and pac.disposicao == "raiz" and not pac.recusas
    assert [i.metadados for i in pac.itens] == fx.itens(pasta) and "dataDistribuição" in pac.itens[0].metadados
    assert set(pac.textos) <= {i.seq for i in pac.itens}


def test_fixture_seq_repetido_de_2023_s2_e_identico_e_colapsa():
    brutos = fx.itens("2023-s2")
    contagem = {}
    for b in brutos:
        contagem.setdefault(b["seqDocumento"], []).append(b)
    repetidos = {s: g for s, g in contagem.items() if len(g) > 1}
    assert repetidos and all(all(x == g[0] for x in g) for g in repetidos.values())
    pac = ler_pacote(fx.metadados("2023-s2"), fx.zip_textos("2023-s2"))
    assert pac.duplicatas_identicas == sum(len(g) - 1 for g in repetidos.values()) and not pac.recusas
    # os pares repetidos estão nos metadados (inteiros); o recorte do ZIP pode não ter o texto de um item colapsado
    assert set(pac.textos) <= {i.seq for i in pac.itens}
    assert len({i.seq for i in pac.itens}) == len(pac.itens)


def test_fixture_texto_do_zip_tem_o_hash_dos_bytes_do_membro():
    import hashlib
    for pasta in fx.PASTAS:
        pac = ler_pacote(fx.metadados(pasta), fx.zip_textos(pasta))
        brutos = {n.rsplit("/", 1)[-1][:-4]: d for n, d in fx.membros(pasta).items() if n.endswith(".txt")}
        assert {s: v[1] for s, v in pac.textos.items()} == {s: hashlib.sha256(d).hexdigest() for s, d in brutos.items()}


@pytest.mark.parametrize("meta, zipe", [("2023-s2", fx.PASTA_ATUAL), (fx.PASTA_ATUAL, "2023-s2"),
                                        ("2022-s2", fx.PASTA_ATUAL), (fx.PASTA_ATUAL, "2023-s1")])
def test_fixture_metadados_de_uma_epoca_com_zip_de_outra_e_epoca_mista(meta, zipe):
    _recusa(EPOCA_MISTA, fx.metadados(meta), fx.zip_textos(zipe))


def test_fixture_json_interno_alterado_em_um_byte_recusa_o_par():
    pasta = "2023-s1"
    dia = _dia_da_pasta(pasta)
    externo = fx.metadados(pasta)
    membros = {n: d for n, d in fx.membros(pasta).items()}
    membros[f"metadados{dia}.json"] = externo + b" "
    _recusa(METADADOS_INTERNOS_DIVERGENTES, externo, zip_manual(membros))


@pytest.mark.parametrize("pasta", fx.PASTAS)
def test_fixture_item_sem_texto_no_zip_nao_recusa_o_pacote(pasta):
    # vale para recorte e para o original: o ZIP é remontado aqui, sem o texto de um item
    membros = dict(fx.membros(pasta))
    nome = next(n for n in sorted(membros) if n.endswith(".txt"))
    seq = nome.rsplit("/", 1)[-1][:-4]
    del membros[nome]
    pac = ler_pacote(fx.metadados(pasta), zip_manual(membros))
    assert seq in {i.seq for i in pac.itens} and seq not in pac.textos and not pac.recusas


# ---- recusas com motivo na camada de época ------------------------------------------------------------------------------
@pytest.mark.parametrize("corpo", [
    b'[{"SeqDocumento": 1, "SeqDocumento": 2}]',
    b'[{"a": {"x": 1, "x": 1}}]',
], ids=["chave_repetida_no_item", "chave_repetida_em_objeto_interno"])
def test_chave_repetida_em_objeto_dos_metadados_e_recusada_com_motivo(corpo):
    with pytest.raises(IntegrasInvalidas, match="metadados_chave_repetida"):
        ler_pacote(corpo, zip_manual({}))


def _item_json_com_chave_repetida() -> bytes:
    texto = json.dumps(_item_atual(), ensure_ascii=False)
    return ("[" + texto[:-1] + ', "teor": "outro"}]').encode("utf-8")


def test_chave_repetida_em_item_valido_nao_vale_a_ultima():
    with pytest.raises(IntegrasInvalidas, match="metadados_chave_repetida"):
        ler_pacote(_item_json_com_chave_repetida(), _raiz([_item_atual()]))


def test_excecoes_escapadas_das_funcoes_portadas_viram_recusa_com_motivo():
    with pytest.raises(IntegrasInvalidas, match="metadados_inteiro_fora_do_limite"):
        ler_pacote(b"[" + b"1" * 5000 + b"]", zip_manual({}))
    # o motivo do JSON profundo depende da versão do Python: até o 3.13 o `json` estoura a recursão
    # (`metadados_json_profundo_demais`); no 3.14 ele não estoura e a recusa sai como JSON inválido. O que vale é a RECUSA.
    with pytest.raises(IntegrasInvalidas, match=r"^(metadados_json_profundo_demais|metadados_invalidos)"):
        ler_pacote(b"[" * 100000, zip_manual({}))
    md = _json([_item_2223()])
    z = bytearray(zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": md}))
    z[z.index(b"PK\x01\x02") + 6:z.index(b"PK\x01\x02") + 8] = b"\xff\xff"  # "version needed" 655,35
    with pytest.raises(IntegrasInvalidas, match="zip_versao_nao_suportada"):
        ler_pacote(md, bytes(z))
    z = zip_manual({f"{DIA}/1001.txt": b"x", f"metadados{DIA}.json": md}, local={"flags": 0x800},
                   central={"flags": 0x800}).replace(b"1001.txt", b"\xff001.txt")
    with pytest.raises(IntegrasInvalidas, match="zip_nome_nao_utf8"):
        ler_pacote(md, z)


def _aninhado(n: int, miolo: bytes = b"") -> bytes:
    return b"[" * n + miolo + b"]" * n


@pytest.mark.parametrize("corpo", [
    _aninhado(100000),  # JSON VÁLIDO (colchetes fechados) muito aninhado, no lugar do item
    b'[{"x": ' + _aninhado(100000) + b"}]",  # item objeto com valor muito aninhado: fora de toda assinatura
    _json([_item_atual()])[:-1] + b', ' + _aninhado(100000) + b"]",  # um item bom e um valor aninhado no mesmo array
], ids=["aninhado_no_lugar_do_item", "aninhado_em_valor_de_objeto", "item_bom_mais_aninhado"])  # ids curtos: o valor tem ~200 KB
def test_json_valido_muito_aninhado_e_recusado_em_qualquer_versao_do_python(corpo):
    # pela recursão do `json` (até o 3.13) ou, onde ele não estoura (3.14), pela assinatura de época ou pelo tipo do item;
    # em nenhum caso a pilha estoura no nosso código
    with pytest.raises(IntegrasInvalidas, match=r"^(metadados_json_profundo_demais|metadados_item_nao_objeto|epoca_nao_prevista)"):
        ler_pacote(corpo, zip_manual({}))


def test_item_atual_com_valor_muito_aninhado_sai_por_assinatura_ou_recursao():
    item = json.dumps({**_item_atual(), "teor": 0}, ensure_ascii=False).encode("utf-8")
    corpo = b"[" + item.replace(b'"teor": 0', b'"teor": ' + _aninhado(100000)) + b"]"
    with pytest.raises(IntegrasInvalidas, match=r"^(metadados_json_profundo_demais|epoca_nao_prevista)"):
        ler_pacote(corpo, zip_manual({}))


def test_funcoes_portadas_chamadas_direto_mantem_o_comportamento_do_ramo():
    from freoa_verifica.connectors.stj_integras import ler_metadados
    with pytest.raises(ValueError) as exc:
        ler_metadados(b"[" + b"1" * 5000 + b"]")
    assert not isinstance(exc.value, IntegrasInvalidas)  # a conversão é só da camada de época


def test_seq_que_colide_no_hash_nao_custa_tempo_quadratico():
    import time
    primo = 2**61 - 1  # o hash de um int é o resto por este primo: todos os k*primo colidem
    itens = [_item_2223(k * primo) for k in range(30000)]
    md = _json(itens)
    t0 = time.perf_counter()
    pac = ler_pacote(md, zip_manual({}))
    assert time.perf_counter() - t0 < 3  # sem a pré-checagem do seq: ~8 s (medido uma vez, removendo-a)
    assert [i.seq for i in pac.itens] == ["0"]  # k = 0 é um seq válido; os outros 29.999 saem por seq_invalido
    assert [r.motivo for r in pac.recusas] == ["seq_invalido"] * 29999


def test_nome_de_chave_enorme_nao_entra_inteiro_na_mensagem_de_recusa():
    item = {**_item_2223(), "x" * 1_000_000: 1}
    exc = _recusa(EPOCA_NAO_PREVISTA, _json([item]), zip_manual({}))
    assert len(str(exc)) < 2000


def test_seq_invalido_enorme_tem_o_rotulo_cortado_em_20_caracteres():
    md, z = _zip_2223([_item_2223(10**100)], sem_textos={10**100})
    pac = ler_pacote(md, z)
    assert [(r.seq, r.motivo) for r in pac.recusas] == [("1" + "0" * 19, "seq_invalido")]
