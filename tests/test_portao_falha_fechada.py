"""PU-1: falha fechada persistente; respostas sintéticas, sem rede real."""
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from freoa_verifica.connectors import camara_portao as cp
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.camara_estado import Estado, EstadoIndisponivel, iso
from freoa_verifica.connectors.camara_policy import TERMO_URL
from freoa_verifica.connectors.guarda import da_chamada
from freoa_verifica.connectors.normas_leg import NormasPortao, url_metadados
from tests._camara_util import BUSCA, LEI, ROBOTS_WWW, RelogioFalso, Transporte, resposta, robots_resp

BUSCA2 = BUSCA.replace("numero=6404", "numero=6405")
NORMA = url_metadados("urn:lex:br:federal:lei:1976;6404")
NORMA2 = url_metadados("urn:lex:br:federal:lei:1976;6405")
DESCONHECIDO = "desfecho_desconhecido"


def criar(home, relogio, rotas=None, *, normas=False, instrumento=False):
    transporte = Transporte(relogio, rotas)
    if normas:
        p = NormasPortao(transporte, home=home, relogio=relogio, instrumento=instrumento)
    else:
        p = cp.Portao(transporte, estado=Estado(home), relogio=relogio, instrumento=instrumento)
    return p, transporte


def iniciar(home, url=BUSCA, *, normas=False, instrumento=False):
    relogio = RelogioFalso()
    robots = f"https://{urlsplit(url).netloc}/robots.txt"
    p, t = criar(home, relogio, {robots: robots_resp(robots, "User-agent: *\n"),
                               url: Unavailable("transporte_RuntimeError", None)},
                 normas=normas, instrumento=instrumento)
    with da_chamada(), pytest.raises(Unavailable) as erro:
        p.obter(url)
    return p, t, relogio, erro.value


@pytest.mark.parametrize("url,normas", [(BUSCA, False), (TERMO_URL, False), (NORMA, True)])
def test_desfecho_grava_host_por_24h(tmp_path, url, normas):
    p, _, relogio, erro = iniciar(tmp_path, url, normas=normas)
    assert erro.evidencia["bloqueio"] == DESCONHECIDO
    registro = p.estado.bloqueio_do_host(urlsplit(url).netloc, relogio.agora())
    assert registro["classe"] == DESCONHECIDO
    assert registro["desde"] == iso(relogio.agora())
    assert registro["ate"] == iso(relogio.agora() + timedelta(hours=24))
    assert p.estado.bloqueio_do_recurso(urlsplit(url).netloc, url) is None


@pytest.mark.parametrize("url,outra,normas", [(BUSCA, BUSCA2, False), (TERMO_URL, LEI, False),
                                           (NORMA, NORMA2, True)])
def test_novo_escopo_e_instancia_recusam_outra_url(tmp_path, url, outra, normas):
    p, t, relogio, _ = iniciar(tmp_path, url, normas=normas)
    t.rotas[outra] = resposta(outra, mime="application/json" if normas else "text/html")
    antes = len(t.chamadas)
    with da_chamada(), pytest.raises(Unavailable):
        p.obter(outra)
    assert len(t.chamadas) == antes
    novo, transporte = criar(tmp_path, relogio, {outra: t.rotas[outra]}, normas=normas)
    with da_chamada(), pytest.raises(Unavailable) as erro:
        novo.obter(outra)
    assert erro.value.evidencia["bloqueio"] == DESCONHECIDO
    assert transporte.urls == []


def test_limiar_23h59_recusa_e_24h_reabre_com_robots_relido(tmp_path):
    _, _, relogio, _ = iniciar(tmp_path)
    relogio.avancar(23 * 3600 + 59 * 60)
    p, t = criar(tmp_path, relogio, {BUSCA2: resposta(BUSCA2), BUSCA: resposta(BUSCA)})
    with da_chamada(), pytest.raises(Unavailable):
        p.obter(BUSCA2)
    assert t.urls == []
    relogio.avancar(60)
    with da_chamada():
        assert p.obter(BUSCA2).status == 200
        assert p.obter(BUSCA).status == 200
    assert t.urls == [ROBOTS_WWW, BUSCA2, BUSCA]


def test_desfecho_no_robots_nao_revalida_em_uma_hora(tmp_path):
    p, t, relogio, erro = iniciar(tmp_path, ROBOTS_WWW)
    assert erro.evidencia["bloqueio"] == DESCONHECIDO
    registro = p.estado.bloqueio_do_host("www.camara.leg.br", relogio.agora())
    assert registro["ate"] == iso(relogio.agora() + timedelta(hours=24))
    assert p.estado.revalidacao("www.camara.leg.br") is None
    assert t.urls == [ROBOTS_WWW]
    relogio.avancar(3600)
    novo, transporte = criar(tmp_path, relogio, {BUSCA: resposta(BUSCA)})
    with da_chamada(), pytest.raises(Unavailable):
        novo.obter(BUSCA)
    assert transporte.urls == []


@pytest.mark.parametrize("url,outro", [(BUSCA, LEI), (TERMO_URL, BUSCA)])
def test_outro_host_nao_e_afetado(tmp_path, url, outro):
    p, t, _, _ = iniciar(tmp_path, url)
    t.rotas[outro] = resposta(outro)
    antes = len(t.chamadas)
    with da_chamada():
        assert p.obter(outro).status == 200
    assert t.urls[antes:] == [f"https://{urlsplit(outro).netloc}/robots.txt", outro]


@pytest.mark.parametrize("url", [BUSCA, TERMO_URL, ROBOTS_WWW])
@pytest.mark.parametrize("instrumento", [False, True])
def test_falha_ao_gravar_e_terminal_nos_dois_hosts(tmp_path, monkeypatch, url, instrumento):
    relogio = RelogioFalso()
    p, t = criar(tmp_path, relogio, {url: Unavailable("transporte_RuntimeError", None)},
                 instrumento=instrumento)

    def falhar(*args):
        raise EstadoIndisponivel("disco_indisponivel")

    monkeypatch.setattr(p.estado, "bloquear_host", falhar)
    with da_chamada():
        with pytest.raises(Unavailable) as erro:
            p.obter(url)
        assert erro.value.reason == "persistencia_local_falhou"
        assert erro.value.evidencia["bloqueio_pretendido"] == DESCONHECIDO
        antes = len(t.chamadas)
        for outra in (BUSCA2, LEI):
            with pytest.raises(Unavailable, match="persistencia_local_falhou"):
                p.obter(outra)
        assert len(t.chamadas) == antes


@pytest.mark.parametrize("motivo,categoria,status,classe", [
    ("transporte_BlockedHost", None, None, "redirecionamento"),
    ("transporte_Timeout", "fonte_fora", None, "transitoria_1h"),
    ("transporte_RespostaInvalida", "resposta_inesperada", None, "corpo_ou_mime"),
    ("http_404", None, 404, "residual"),
    ("http_403", "recusa_identificado", 403, "host_persistente"),
    ("desafio_captcha", "ambiental_desafio", 200, "host_persistente"),
    ("transporte_RuntimeError", "ambiental_desafio", 200, "host_persistente"),
    ("transporte_RuntimeError", None, 302, "redirecionamento"),
])
def test_classes_existentes_preservam_alvo_e_prazo(tmp_path, motivo, categoria, status, classe):
    exc = Unavailable(motivo, categoria, {"status": status})
    assert cp.classificar(exc) == classe
    relogio = RelogioFalso()
    p, _ = criar(tmp_path, relogio, {BUSCA: exc})
    with da_chamada(), pytest.raises(Unavailable) as erro:
        p.obter(BUSCA)
    assert erro.value.evidencia["bloqueio"] == classe
    host = p.estado.bloqueio_do_host("www.camara.leg.br", relogio.agora())
    recurso = p.estado.bloqueio_do_recurso("www.camara.leg.br", BUSCA)
    if classe in {"host_persistente", "transitoria_1h"}:
        assert host["classe"] == classe and recurso is None
        assert host["ate"] == (iso(relogio.agora() + timedelta(hours=1)) if classe == "transitoria_1h" else None)
    else:
        assert host is None and recurso["classe"] == classe and recurso["ate"] is None


@pytest.mark.parametrize("status,mime,corpo,classe", [
    (404, "text/plain", b"missing", "robots_inconclusivo"),
    (410, "text/plain", b"gone", "robots_inconclusivo"),
    (400, "text/plain", b"bad", "robots_inconclusivo"),
    (401, "text/plain", b"denied", "host_persistente"),
    (403, "text/plain", b"denied", "host_persistente"),
    (429, "text/plain", b"limit", "host_persistente"),
    (503, "text/plain", b"down", "transitoria_1h"),
    (200, "text/html", b"<html>app</html>", "robots_inconclusivo"),
    (200, "text/plain", b"", "robots_inconclusivo"),
])
def test_tabela_robots_nunca_emite_conteudo(tmp_path, status, mime, corpo, classe):
    relogio = RelogioFalso()
    p, t = criar(tmp_path, relogio, {ROBOTS_WWW: resposta(ROBOTS_WWW, corpo, status=status, mime=mime),
                                  BUSCA: resposta(BUSCA)})
    for _ in range(2):
        with da_chamada(), pytest.raises(Unavailable) as erro:
            p.obter(BUSCA)
        assert erro.value.evidencia["bloqueio"] == classe
    assert t.urls == [ROBOTS_WWW]
    registro = p.estado.bloqueio_do_host("www.camara.leg.br", relogio.agora())
    assert registro["classe"] == classe
    if classe == "robots_inconclusivo":
        revalidacao = p.estado.revalidacao("www.camara.leg.br")
        assert revalidacao["proxima"] == iso(relogio.agora() + timedelta(hours=1))
        assert revalidacao["intervalo_s"] == 3600
    else:
        assert registro["ate"] == (iso(relogio.agora() + timedelta(hours=1)) if classe == "transitoria_1h" else None)


def test_outro_processo_recusa_sem_transporte(tmp_path):
    _, _, relogio, _ = iniciar(tmp_path)
    codigo = """
import json, sys
from datetime import datetime
from pathlib import Path
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.camara_estado import Estado, Relogio
from freoa_verifica.connectors.camara_portao import Portao

class RelogioFixo(Relogio):
    def agora(self):
        return datetime.fromisoformat(sys.argv[2])

    def sleep(self, segundos):
        raise AssertionError('host bloqueado nao deve esperar para emitir')

urls = []

def transporte(url, **kwargs):
    urls.append(url)
    raise AssertionError('transporte acionado apesar do bloqueio persistido')

p = Portao(transporte, estado=Estado(Path(sys.argv[1])), relogio=RelogioFixo())
try:
    p.obter(sys.argv[3])
except Unavailable as exc:
    print(json.dumps({'bloqueio': exc.evidencia.get('bloqueio'), 'urls': urls}))
else:
    raise AssertionError('segundo pedido admitido')
"""
    # Como na wheel: o filho não pode importar auxiliares pelo diretório corrente.
    filho = subprocess.run([sys.executable, "-X", "utf8", "-B", "-P", "-c", codigo, str(tmp_path),
                            relogio.agora().isoformat(), BUSCA2], cwd=Path(__file__).resolve().parents[1],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert filho.returncode == 0, filho.stdout + filho.stderr
    assert json.loads(filho.stdout) == {"bloqueio": DESCONHECIDO, "urls": []}
