"""N5/XXXX: sinais de texto alheio. Só restringe; não interpreta dispositivos."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


_ANUNCIO = re.compile(
    r"passam?\s+a\s+vigorar\s+(?:com|acrescid|na\s+forma|nos\s+seguintes)"
    r"|(?:a\s+seguinte\s+reda[cç][aã]o|reda[cç][aã]o\s+seguinte)"
    r"|ficam?\s+acrescid|acrescid[oa]s?\s+d[oa]s?\s+seguintes?\s+(?:dispositiv|art|par[aá]graf|incis|al[ií]ne)"
    r"|dando-lhes?\s+(?:a\s+)?reda[cç][aã]o", re.I,
)
# Fórmulas acrescentadas pelo #101. Exigem os dois-pontos logo depois, com, no máximo, um complemento de REFERÊNCIA a
# dispositivo ou ato ("os arts. 2º e 3º da Lei nº 8.112"): começa por artigo definido + art./§/inciso/alínea/item/anexo
# e nunca contém aspas, ponto e vírgula ou dois-pontos. "fica assim definido" ou "“fica assim redigido”, adota-se...:" não anunciam.
_COMPL = (
    r"(?:,?\s+(?:os?|as?)\s+(?:arts?\.|artigos?\b|§§?|par[aá]grafos?\b|incisos?\b|al[ií]neas?\b|ite(?:m|ns)\b|anexos?\b)"
    r"(?:[^.;:\"“”„‟«»]|\.(?=\d)|(?<=\bart)\.|(?<=\barts)\.){0,80})?(?=\s*:)"
)
_NOVAS = (
    r"fic(?:a|am)\s+assim\s+redigid[oa]s?" + _COMPL,
    r"pass(?:a|am)\s+a\s+ter\s+as?\s+seguintes?\s+modifica[cç](?:[aã]o|[oõ]es)(?=\s*:)",
    r"t(?:em|êm)\s+nova\s+reda[cç][aã]o,?\s*nos\s+seguintes\s+termos" + _COMPL,
    r"pass(?:a|am)\s+a\s+vigorar\s+assim\s+redigid[oa]s?" + _COMPL,
    r"pass(?:a|am)\s+a\s+vigorar\s+na\s+seguinte\s+forma(?=\s*:)",
)
_ANUNCIO_AMPLIADO = re.compile(_ANUNCIO.pattern + "|" + "|".join(_NOVAS), re.I)
# Só para detectar um segundo anúncio com outro já ativo: mesmas fórmulas, sem exigir dois-pontos nem complemento.
_ANUNCIO_FROUXO = re.compile(
    _ANUNCIO.pattern
    + r"|fic(?:a|am)\s+assim\s+redigid|pass(?:a|am)\s+a\s+ter\s+as?\s+seguintes?\s+modifica"
    + r"|t(?:em|êm)\s+nova\s+reda|pass(?:a|am)\s+a\s+vigorar\s+assim\s+redigid|pass(?:a|am)\s+a\s+vigorar\s+na\s+seguinte\s+forma",
    re.I,
)
_ROTULOS = tuple(re.compile(r, re.I) for r in (
    r"^art(?:igo)?\.?\s*\d\S*\s*[-–—.]?\s*(.*)$",
    r"^§+\s*\d\S*\s*[-–—.]?\s*(.*)$",
    r"^par[aá]grafo\s+[úu]nico\.?\s*[-–—.]?\s*(.*)$",
    r"^[IVXLCDM]+(?:-[A-Z])?\s*[-–—]\s*(.*)$",
    r"^[a-z]\)\s*(.*)$",  # alínea no formato do Planalto: letra minúscula + ")"
    r"^\d+[.)]\s*(.*)$",
))
# Elisão de dispositivo omitido: logo depois do rótulo, sequência de pontos, reticências ou nota entre parênteses (pode haver
# texto depois). Número solto não vale.
_ELISAO = re.compile(r"^(?:\.{2,}|…|\(.*\))")
_MAIUSCULA = re.compile(r"[A-ZÁÀÂÃÉÊÍÓÔÕÚÇ]")
_LETRA = re.compile(r"[^\W\d_]")


def _inicio_de_dispositivo(texto: str) -> bool:
    """Rótulo de dispositivo (Art./§/parágrafo único/inciso/alínea/item) seguido de texto normativo ou de elisão.

    Regra tipográfica do Planalto: depois de `Art. N`, `§ N` ou `Parágrafo único.` o texto normativo (caput, parágrafo)
    começa por letra MAIÚSCULA; remissão segue em minúscula ("e seguintes", "do art.", "da Lei") e não conta. Inciso
    (`III -`) e alínea (`a)`) e item numerado exigem o separador próprio seguido de texto com pelo menos uma letra.
    A elisão (pontos, reticências ou nota entre parênteses logo depois do rótulo) vale em qualquer rótulo.
    """
    texto = texto.strip().lstrip(' "“„«')
    for indice, rotulo in enumerate(_ROTULOS):
        achou = rotulo.match(texto)
        if achou:
            resto = achou.group(1).strip()
            if not resto:
                return False
            if _ELISAO.match(resto):
                return True
            if indice < 3:
                return bool(_MAIUSCULA.match(resto))
            return bool(_LETRA.search(resto))
    return False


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
class _Maquina:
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
    padrao: re.Pattern = _ANUNCIO
    frouxo: re.Pattern = _ANUNCIO
    aninhados: bool = False
    pegajoso: bool = False
    recuo_exigente: bool = False
    evidencias: dict = field(default_factory=dict)
    recuo_proximo: object = None
    vivos: list = field(default_factory=list)

    def observar(self, texto: str) -> None:
        """Texto lido só para detecção (sem mudar o estado de citação): anúncio com outro anúncio ativo torna a suspeita pegajosa."""
        if self.aninhados and self.anuncio and next(self.frouxo.finditer(texto), None):
            self.pegajoso = True

    def ler(self, el, texto: str, solto: bool = False) -> tuple[str, ...]:
        # `solto`: texto de recuo fora de <p>; abre ou reforça o anúncio, mas a saída de um recuo que só teve texto solto
        # nunca comprova o fim da transcrição.
        # Planalto também usa blockquote só para recuo em texto consolidado.
        bq = (self.anuncio or self.citacao_aberta) and any(p.tag == "blockquote" for p in el.iterancestors())
        artigo = bool(_ARTIGO.match(texto))
        # Aspas em rubrica ("Quorum" de Instalação) não abrem transcrição.
        abre = bool(_ABRE.match(texto)) and (self.anuncio or artigo)
        if bq and self.recuo_exigente:
            # Evidência de fim de transcrição POR <blockquote> (pilha por elemento, em qualquer nível, zerada ao entrar
            # em cada um): só um <p> que seja início de dispositivo (rótulo + texto normativo); rubrica, remissão e
            # texto solto não contam. A saída decide pelo recuo mais interno do último trecho lido.
            recuos = [a for a in el.iterancestors() if a.tag == "blockquote"]
            for recuo in recuos:
                if id(recuo) not in self.evidencias:
                    self.evidencias[id(recuo)] = False
                    self.vivos.append(recuo)
            self.recuo_proximo = recuos[0]
            if not solto and _inicio_de_dispositivo(texto):
                for recuo in recuos:
                    self.evidencias[id(recuo)] = True
        if self.em_blockquote and not bq:
            self.citacao_aberta = False
            self.citacao_fechada = (
                self.evidencias.get(id(self.recuo_proximo), False) if self.recuo_exigente else True)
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
        anuncio = next(self.padrao.finditer(texto), None)
        if self.aninhados:
            # Regra larga: com um anúncio externo ainda ativo, qualquer outra fórmula de anúncio (com ou sem dois-pontos,
            # dentro ou fora de aspas ou recuo) torna a suspeita pegajosa: nunca mais é limpa (marcar em excesso é aceito).
            self.observar(texto)
        if self.pegajoso and not citado and "TEXTO_DE_ATO_ALTERADO" not in codigos:
            codigos.append("TEXTO_DE_ATO_ALTERADO")
        if anuncio and not citado:
            self.anuncio = True
            self.citacao_fechada = False
            _, separador, transcricao = texto[anuncio.end():].partition(":")
            if self.aninhados and separador and next(self.frouxo.finditer(transcricao), None):
                self.pegajoso = True
                if "TEXTO_DE_ATO_ALTERADO" not in codigos:
                    codigos.append("TEXTO_DE_ATO_ALTERADO")
            if separador and transcricao.strip():
                if "TEXTO_DE_ATO_ALTERADO" not in codigos:
                    codigos.append("TEXTO_DE_ATO_ALTERADO")
                if _ABRE.match(transcricao) and _FECHA.search(transcricao):
                    self.citacao_fechada = True
                else:
                    self.indelimitado = True
        self.tem_artigo |= artigo or (self.anexos and bool(_ARTIGO_UNICO.match(texto)))
        return tuple(codigos)


class _ContextoRecuo:
    """Elemento mínimo para a máquina ler o texto solto de um recuo: o próprio <blockquote> conta como ancestral."""

    def __init__(self, recuo) -> None:
        self._recuo = recuo

    def iterancestors(self):
        yield self._recuo
        yield from self._recuo.iterancestors()


class RestricoesPlanalto:
    """Marcas = união da máquina com o padrão original e da máquina com o padrão ampliado (#101).

    Um anúncio novo mudaria o estado da máquina e poderia, em casos de borda (ex.: blockquote), apagar uma marca
    que o padrão original dava. A união garante por construção que a ampliação só acrescenta marcas.
    A ampliada contribui só com `TEXTO_DE_ATO_ALTERADO`: `REGULAMENTO_ANEXO` (#102) vem só da original, que não lê texto solto
    de recuo.
    """

    def __init__(self, anexos: bool = True) -> None:
        """`anexos=False`: comportamento anterior ao #102 nas duas máquinas (comparação nos testes)."""
        self._maquinas = (_Maquina(padrao=_ANUNCIO, anexos=anexos),
                          _Maquina(padrao=_ANUNCIO_AMPLIADO, frouxo=_ANUNCIO_FROUXO, aninhados=True, recuo_exigente=True,
                                   anexos=anexos))

    def ler_recuo(self, recuo, texto: str, profundidade: int = 1) -> None:
        """Trecho de texto solto de um <blockquote> (fora de <p>), lido NA SUA POSIÇÃO pela máquina ampliada.

        Pode abrir ou reforçar o anúncio. `profundidade` é o nível de recuo do trecho (informativo: o contexto vem dos
        ancestrais de `recuo`). O resultado não vira marca própria. A saída de um recuo que só teve texto solto (nenhum
        bloco <p> lido dentro dele) nunca comprova o fim da transcrição, seja qual for o tamanho do texto.
        """
        self._maquinas[1].ler(_ContextoRecuo(recuo), texto, solto=True)

    def ler(self, el, texto: str, texto_ampliado: str | None = None) -> tuple[str, ...]:
        """`texto_ampliado`: leitura defensiva do parágrafo (br = espaço, comentário ignorado) só para a máquina ampliada."""
        codigos: list[str] = []
        for i, maquina in enumerate(self._maquinas):
            lido = texto_ampliado if i == 1 and texto_ampliado is not None else texto
            # A máquina ampliada (#101) só acrescenta TEXTO_DE_ATO_ALTERADO; REGULAMENTO_ANEXO vem só da original (#102).
            codigos += [c for c in maquina.ler(el, lido) if c not in codigos and (i == 0 or c == "TEXTO_DE_ATO_ALTERADO")]
        return tuple(codigos)
