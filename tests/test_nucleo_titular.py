import json
from importlib.resources import files


def _itens():
    return json.loads(files("freoa_verifica.data").joinpath("nucleo_titular.json").read_text(encoding="utf-8"))


def test_nucleo_tem_50_diplomas_unicos_e_validos():
    itens = _itens()
    assert len(itens) == 50
    assert len({(i["especie"], i["numero"], i["ano"]) for i in itens}) == 50
    assert {i["especie"] for i in itens} <= {"constituicao", "lei", "lei_complementar", "decreto_lei", "decreto"}


def test_nucleo_campos_obrigatorios_e_conferir_booleano():
    for i in _itens():
        assert set(i) >= {"especie", "numero", "ano", "rotulo", "conferir"}
        assert isinstance(i["ano"], int)
        assert isinstance(i["rotulo"], str) and i["rotulo"].strip()
        assert isinstance(i["conferir"], bool)
