"""N5/XXXX: sinais de texto alheio. Só restringe; não interpreta dispositivos."""
from __future__ import annotations

import re
from dataclasses import dataclass


_ANUNCIO = re.compile(
    r"passam?\s+a\s+vigorar\s+(?:com|acrescid|na\s+forma|nos\s+seguintes)"
    r"|(?:a\s+seguinte\s+reda[cç][aã]o|reda[cç][aã]o\s+seguinte)"
    r"|ficam?\s+acrescid|acrescid[oa]s?\s+d[oa]s?\s+seguintes?\s+(?:dispositiv|art|par[aá]graf|incis|al[ií]ne)"
    r"|dando-lhes?\s+(?:a\s+)?reda[cç][aã]o", re.I,
)
_ARTIGO = re.compile(r'^\s*["“„«]?\s*art(?:igo)?\.?\s*\d', re.I)
_FILHO = re.compile(r"^\s*(?:§|par[aá]grafo\b|[IVXLCDM]+(?:-[A-Z])?\s*[-–—]|[a-z]\)|\d+[.)])", re.I)
_ABRE = re.compile(r'^\s*["“„«]')
_FECHA = re.compile(r'["”‟»]\s*(?:\(NR\))?\s*$|\(NR\)\s*$', re.I)
_REGULAMENTO = re.compile(r"^regulamento(?:\s|$)", re.I)
_FECHO_ATO = re.compile(
    r"^Este texto n[aã]o substitui o publicado"
    r"|^(?:Bras[ií]lia|Rio de Janeiro|Capital Federal|Sala das sess[oõ]es[^,]*),\s*\d{1,2}\s*[oº°.]?\s+de\s+\w+\s+de\s+\d{4}",
    re.I,
)


@dataclass
class RestricoesPlanalto:
    """Uma transcrição sem limite seguro permanece suspeita até o fim.

    Números consecutivos NÃO provam retomada do ato. Aspas/blockquote só
    delimitam transcrição antes de qualquer vazamento, nunca apagam marca.
    """

    tem_artigo: bool = False
    anuncio: bool = False
    citacao_aberta: bool = False
    citacao_fechada: bool = False
    em_blockquote: bool = False
    indelimitado: bool = False
    depois_fecho: bool = False
    texto_anexo: bool = False

    def ler(self, el, texto: str) -> tuple[str, ...]:
        # Planalto também usa blockquote só para recuo em texto consolidado.
        bq = (self.anuncio or self.citacao_aberta) and any(p.tag == "blockquote" for p in el.iterancestors())
        artigo = bool(_ARTIGO.match(texto))
        # Aspas em rubrica ("Quorum" de Instalação) não abrem transcrição.
        abre = bool(_ABRE.match(texto)) and (self.anuncio or artigo)
        if self.em_blockquote and not bq:
            self.citacao_aberta = False
            self.citacao_fechada = True
        self.em_blockquote = bq
        if self.tem_artigo and (_REGULAMENTO.match(texto) or _FECHO_ATO.search(texto)):
            self.depois_fecho = True
        if self.depois_fecho and artigo:
            self.texto_anexo = True

        # Uma abertura citada que o leitor acabe materializando também restringe.
        citado = bq or abre or self.citacao_aberta
        if self.anuncio and artigo and not bq and not abre:
            if self.citacao_fechada and not self.citacao_aberta:
                self.anuncio = False
                self.citacao_fechada = False
            else:
                self.indelimitado = True
        if self.anuncio and not artigo and not citado and _FILHO.match(texto):
            self.indelimitado = True
        if abre or bq:
            self.citacao_aberta = True
            self.citacao_fechada = False
        if citado and _FECHA.search(texto):
            self.citacao_aberta = False
            self.citacao_fechada = True

        codigos = []
        if self.indelimitado or citado or (self.anuncio and not artigo and not self.citacao_fechada):
            codigos.append("TEXTO_DE_ATO_ALTERADO")
        if self.texto_anexo:
            codigos.append("REGULAMENTO_ANEXO")
        if (anuncio := _ANUNCIO.search(texto)) and not citado:
            self.anuncio = True
            self.citacao_fechada = False
            _, separador, transcricao = texto[anuncio.end():].partition(":")
            if separador and transcricao.strip():
                if "TEXTO_DE_ATO_ALTERADO" not in codigos:
                    codigos.append("TEXTO_DE_ATO_ALTERADO")
                if _ABRE.match(transcricao) and _FECHA.search(transcricao):
                    self.citacao_fechada = True
                else:
                    self.indelimitado = True
        self.tem_artigo |= artigo
        return tuple(codigos)
