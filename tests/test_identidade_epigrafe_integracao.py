"""Sintéticos em memória: integração da epígrafe própria com a main.

Gerador: literais locais; propósito: preservar a restrição do ato alterado
e provar o repasse do texto pedido pelo caminho público.
"""

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.model import ParsedDocument
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.verify import MemoryResolver, ResolvedWork, verificar


def test_preserva_recusa_texto_de_ato_alterado():
    doc = parse_planalto(
        "<html><body><p>LEI N. 999999, DE 1 DE JANEIRO DE 2000</p>"
        "<p>Art. 1 O art. 80 da Lei n. 8 passa a vigorar com a seguinte redacao:</p>"
        "<p>Art. 80. Cabe recurso.</p></body></html>"
    )
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        "w", WorkKey("federal", "lei", "999999", 2000), doc, None, "c", "0" * 64,
        "https://www.planalto.gov.br/ccivil_03/leis/l999999.htm",
        "2026-12-05T00:00:00+00:00", False,
    ))
    res = verificar("art. 80 da Lei 999999/2000", trecho="Cabe recurso.",
                    resolver=resolver, persistir=False)
    assert all(d.status != "verified" for d in (res.identity, res.text, res.temporal, res.support))
    for dimensao in (res.identity, res.text, res.temporal):
        assert (dimensao.status, dimensao.reason_code) == (
            "unknown", "TEXTO_DE_ATO_ALTERADO",
        )


def test_repasse_texto_pedido_recusa_unidade_diferente():
    doc = ParsedDocument(
        "cvm_pdf", "sintetico-integracao", "oficio.pdf", None,
        "OFÍCIO-CIRCULAR CVM/SMI nº 1/2018\nAssunto.\nArt. 1º Texto.",
    )
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        "w", WorkKey("cvm", "oficio_circular", "1", 2018), doc, None, "c", "0" * 64,
        "https://conteudo.cvm.gov.br/x.pdf", "2026-12-05T00:00:00+00:00", False,
    ))
    res = verificar("Ofício-Circular CVM/SEP nº 1/2018", resolver=resolver, persistir=False)
    assert (res.identity.status, res.identity.reason_code) == (
        "not_found", "IDENTIDADE_DIVERGENTE",
    )
