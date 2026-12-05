import pytest


def pytest_addoption(parser):
    parser.addoption("--congelar-contrato", action="store_true", default=False,
                     help="regrava tests/contrato/esperado/ com as respostas atuais (só sobre o código 1.2.0)")


@pytest.fixture(scope="module")
def populada_contrato_modulo(tmp_path_factory, _lsa_art254a):
    """LSA 254-A + `h.semear`, uma vez por módulo (variante de módulo de `verifica_populada`; a de função fica
    como está para os demais arquivos). Os patches valem só durante a montagem; cada teste reaplica o ambiente em
    `ambiente`. Os consumidores só leem o acervo e acrescentam linhas à tabela `run`.
    """
    from freoa_verifica.service import Verifica
    from tests.conftest import LSA_KEY, WORK_DATE_LSA
    from tests.contrato import harness as h
    from tests.fixture_util import guardar_data_da_captura

    body, doc, entry = _lsa_art254a
    home = tmp_path_factory.mktemp("fv-contrato")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FV_HOME", str(home))
        patch.setenv("FV_OFFLINE", "1")
        guardar_data_da_captura(patch, entry["capturado_em"])
        svc = Verifica(home=home)
        try:
            rw = svc.indexar_obra(
                source_id="planalto",
                work_key=LSA_KEY,
                document=doc,
                body=body,
                url=entry["url"],
                fetched_at=entry.get("capturado_em"),
                work_date=WORK_DATE_LSA,
                label="Lei nº 6.404/1976",
                content_type="text/html; charset=windows-1252",
            )
            ctx = {**h.semear(svc), "capture_lsa": rw.capture_id}
        except BaseException:
            svc.close()
            raise
    try:
        yield svc, rw, ctx
    finally:
        svc.close()
