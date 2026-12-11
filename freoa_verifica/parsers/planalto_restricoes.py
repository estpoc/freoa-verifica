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
# "Artigo único" conta como artigo só para saber se o corpo do ato já começou (#102); não vira dispositivo.
_ARTIGO_UNICO = re.compile(r'^\s*["“„«]?\s*art(?:igo)?\.?\s*[uú]nico\b', re.I)
# Cabeçalho de anexo (#102): parágrafo inteiro. Forma nua em qualquer caixa; com complemento curto, só em maiúsculas (nenhuma letra minúscula no parágrafo),
# para não pegar frase do corpo ("Anexo ao Decreto é parte integrante...").
_ANEXO_NUMERO = r"(?:\s+(?:[ÚU]NICO|[IVXLCDM]+))?"
_ANEXO_NU = re.compile(rf"^anexo{_ANEXO_NUMERO}\s*\.?\s*$", re.I)
# O leitor normaliza "Nº" para "No" antes de chegar aqui; "No" não conta como minúscula.
_NUMERO_ORDINAL = re.compile(r"\bN[o°º](?=\s*\.?\s*\d)")
_ANEXO_COMPLEMENTO = re.compile(
    rf"^(?!.*[a-zà-öø-ÿ])ANEXO{_ANEXO_NUMERO}(?:\s*[-–—:]\s*\S.{{0,60}}|\s+A[OAS]?\s+\S.{{0,60}})$")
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
    anexos: bool = True  # False = comportamento anterior ao #102 (comparação nos testes)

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
        # Título dentro de célula de tabela não é cabeçalho de anexo do ato.
        em_tabela = any(p.tag in ('td', 'th') for p in el.iterancestors())
        titulo = _NUMERO_ORDINAL.sub("N", texto.strip())
        cabecalho_anexo = self.anexos and not em_tabela and bool(_ANEXO_NU.match(titulo) or _ANEXO_COMPLEMENTO.match(titulo))
        if self.tem_artigo and (_REGULAMENTO.match(texto) or _FECHO_ATO.search(texto) or cabecalho_anexo):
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
        self.tem_artigo |= artigo or (self.anexos and bool(_ARTIGO_UNICO.match(texto)))
        return tuple(codigos)
