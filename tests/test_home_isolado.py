"""O home padrão dos testes é temporário: nenhum teste lê a instalação real da máquina."""

from __future__ import annotations

from freoa_verifica.assistida.automatizada import config_gravar, config_ler
from freoa_verifica.store.db import data_home


def test_home_padrao_fica_no_temporario_do_teste(tmp_path):
    assert data_home().resolve().is_relative_to(tmp_path.resolve())
    assert config_ler() is False  # rota 0098 desligada, seja qual for a configuração da máquina
    config_gravar(None, True)
    assert config_ler() is True and (data_home() / "navegador-0098.json").is_file()
