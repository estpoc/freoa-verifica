"""Diagnóstico: texto do Planalto contra o "texto atualizado" da Câmara, por dispositivo (issue #125).

Instrumento de medição, sem efeito sobre estado: lê só fixtures já presentes no repositório, não usa a rede (o
processo falha fechado se algo tentar), não grava no repositório e não toca acervo, captura, cache nem configuração.
Não grava bytecode (`sys.dont_write_bytecode`). `--fixtures` só aceita diretório dentro de `tests/fixtures` do checkout. Nenhum arquivo de fixture é lido por link simbólico. A única escrita possível é `--saida`, que cria um arquivo NOVO (nunca sobrescreve) num diretório FORA do checkout. Não decide nada: não aprova, não reprova, não
atribui causa; só conta e mostra.

Uso:
  python scripts/diagnostico_camara.py [--fixtures <diretório>] [--exemplos N] [--saida <arquivo fora do repositório>]

Critério de medição (fixado pelo mantenedor para a 1.4.1):
- comparador por IGUALDADE do dispositivo alinhado, com a normalização do projeto (`textcmp`: `camara_il1` seguido de
  `normalizado`); sem contenção, sem `partial`;
- alinhamento (escolha deste instrumento, não normalização de texto): `<art>` do Planalto com `<art>.caput` da Câmara;
  do texto da Câmara retira-se só o prefixo `<rótulo> ` que o próprio leitor dela registrou (`Provision.label`), depois de
  conferir que o rótulo corresponde ao caminho (mesma `_LABEL` e mesma regra de caminho do leitor); nos agregados corta-se o
  que começa no rótulo do primeiro descendente, para comparar só o texto próprio da folha. Rótulo incompatível com o
  caminho, ausente do texto ou texto próprio não isolável é NÃO COMPARÁVEL, nunca divergente; a saída informa quantos
  rótulos foram retirados e quantos casos não foram comparáveis por esse motivo; o leitor da Câmara não separa
  cabeçalhos `<h5>`/`<h6>` do texto, então a folha cujo texto próprio contiver o texto de um cabeçalho do documento
  (`h1` a `h6`, `center`, alinhamento central) ao fim dele (depois de um espaço) é NÃO COMPARÁVEL, e a rubrica nunca é
  retirada por heurística; Câmara revogada só diverge se a revogação for expressa (nota `revogado`), senão é não comparável;
- capturas das duas fontes a até 7 dias uma da outra; senão a linha sai `nao_medido`, com o motivo;
- denominador: dispositivos do Planalto que o regime atual entregaria como confirmáveis, pela regra de
  `verify.verificar` (sem impedimento em `_reading_blockers`, não ambíguo e `current_redaction()` devolvendo texto;
  `RevokedProvision`, por revogação ou por falta de redação vigente, não confirma e fica fora);
- impedimento do lado da Câmara (`_reading_blockers`: `ALVO_NOTA_INCERTO`, `IMPEDIMENTO_DESCENDENTE` e afins) NÃO tira o par
  da comparação: com os dois textos próprios disponíveis e diferentes pelo comparador, o par é DIVERGENTE e o impedimento fica
  registrado ao lado (informativo); com textos iguais, ou sem texto próprio da Câmara, é NÃO COMPARÁVEL;
- Diferenças de pontuação que persistem após a normalização contam no veto: o par é divergente, e a forma reduzida a
  letras, dígitos, `ª`, `º`, `°` e `§` só rotula a subclasse informativa (`textos coincidem na forma reduzida`);
- também são NÃO COMPARÁVEIS (texto próprio da Câmara indisponível): texto da Câmara com nota editorial reconhecível ou mais parênteses de abertura que de fechamento
  (`nota_editorial_no_texto`) e folha seguida, antes do dispositivo seguinte, de parágrafo centralizado que o leitor da
  Câmara descarta como cabeçalho e que a heurística não classifica como cabeçalho estrutural nem como rubrica
  (`paragrafo_centralizado_descartado`); a
  detecção deste último usa o HTML (h1 a h4, `center`, alinhamento central) e é um limite do instrumento, não garantia;
- numerador do veto: pares com os dois textos próprios e divergentes em texto, ou em estado (Planalto com texto, Câmara
  revogado);
- numerador da concordância obrigatória: todos os que não concordam (divergentes, sem par, não comparáveis).
Todo percentual sai como `numerador/denominador (x%)`.

Quando as capturas distam mais de 7 dias, os números são impressos mesmo assim, sob o rótulo "FORA DO CRITÉRIO", só
para conferência do roteiro; não valem como medição.

Limites: o par é lido das fixtures `planalto_lei_<número>_<ano>.html` e `camara_legin/camara_textos_atualizado_lei<número>.html`;
as datas de captura vêm de `FIXTURES.json` (Planalto) e do `.captura.json` (Câmara). Os padrões das divergências são
descrições do que difere no texto, não diagnóstico de causa. `_reading_blockers` é função privada da verificação,
usada aqui para não reinventar o regime atual; se ela mudar, este roteiro acompanha.

Código de saída: 0 relatório emitido; 2 entrada inválida; 3 rede tentada (falha fechada).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # antes de qualquer import local: nenhum __pycache__ no checkout

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parent.parent
LIMITE_DIAS = 7
MIN_RUBRICA = 6  # caracteres normalizados mínimos de um cabeçalho que termina o texto para contar como contaminação
EVENTOS_DE_REDE = ("socket.__new__", "socket.bind", "socket.connect", "socket.sendto", "socket.sendmsg",
                   "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo",
                   "http.client.connect", "http.client.send", "urllib.Request")


class RedeBloqueada(RuntimeError):
    """Algo tentou usar a rede durante o diagnóstico."""


_GUARDAS: list[list[str]] = []
_GANCHO = False


def _gancho(evento: str, args: tuple) -> None:
    if not _GUARDAS or evento not in EVENTOS_DE_REDE:
        return
    af_unix = getattr(sys.modules.get("socket"), "AF_UNIX", None)
    if evento == "socket.__new__" and len(args) > 1 and af_unix is not None and args[1] == af_unix:
        return
    for tentativas in _GUARDAS:
        tentativas.append(evento)
    raise RedeBloqueada(f"rede bloqueada no diagnóstico (evento {evento})")


class SemRede:
    """Contexto que barra, por evento de auditoria, qualquer operação de rede; ao sair, falha se alguma foi tentada."""

    def __enter__(self) -> "SemRede":
        global _GANCHO
        if not _GANCHO:
            sys.addaudithook(_gancho)  # sem remoção possível; fora de um contexto o gancho é inerte
            _GANCHO = True
        self.tentativas: list[str] = []
        _GUARDAS.append(self.tentativas)
        return self

    def __exit__(self, *exc) -> None:
        _GUARDAS.remove(self.tentativas)
        if self.tentativas and exc[0] is None:
            raise RedeBloqueada(f"tentativas de rede: {self.tentativas}")


def _norm_da_porta_l():
    """Normalização do comparador: `textcmp` modo `camara_il1` seguido de `normalizado` (a do projeto, não copiada)."""
    from freoa_verifica import textcmp
    return lambda s: textcmp.normalize(textcmp.normalize(s, "camara_il1")[0], "normalizado")[0].strip()


def _segmento_do_rotulo(rotulo: str) -> str | None:
    """Último segmento de caminho que o leitor da Câmara atribui a um rótulo (mesma `_LABEL` e mesma regra dele)."""
    from freoa_verifica.parsers.camara_legin import _LABEL
    from freoa_verifica.parsers.paths import roman_to_int
    m = _LABEL.match(rotulo)
    if not m or m.end() != len(rotulo):
        return None
    try:
        if m[1]:
            return "art" + re.sub(r"[º°o]", "", m[2], flags=re.I).upper()
        if m[3] or m[5]:
            return "par" + ("unico" if m[5] else re.sub(r"[º°o]", "", m[4], flags=re.I).upper())
        if m[6]:
            return "inc" + str(roman_to_int(m[6].upper()))
        if m[7]:
            return "ali-" + m[7].lower()
        return "item" + m[8]
    except ValueError:
        return None


def _conferir_rotulo(B: dict, kb: str, texto: str | None) -> str | None:
    """Motivo de não comparável se o rótulo registrado não bate com o caminho ou não está na frente do texto."""
    base = kb.removesuffix(".caput")
    rotulo = B[base].label
    if _segmento_do_rotulo(rotulo) != base.rsplit(".", 1)[-1]:
        return "rotulo_incompativel_com_o_caminho"
    if texto is not None and not texto.startswith(rotulo + " "):
        return "rotulo_ausente_no_texto"
    return None


def _revogacao_expressa(prov) -> bool:
    """Revogação com nota expressa na redação que `current_redaction` examinaria; falta de redação vigente e veto sem
    texto NÃO são revogação expressa (estado incerto)."""
    from freoa_verifica.parsers.model import veto_stub
    for red in reversed(prov.redactions):
        if red.struck or red.superseded_without_strike:
            continue
        if any(a.kind == "revogado" for a in red.annotations):
            return True
        if veto_stub(red.text, red.annotations):
            continue
        return False
    return bool(prov.redactions) and any(a.kind == "revogado" for a in prov.redactions[-1].annotations)


NOTA_EDITORIAL = re.compile(r"\(\s*(?:reda[çc][ãa]o|inclu[ií]d|acrescid|acrescentad|vide\b|revogad|vetad|renumerad|"
                            r"produ[çc][ãa]o de efeitos?|vig[êe]ncia|NR\b)", re.I)


def _nota_editorial(texto: str) -> bool:
    """Nota editorial reconhecível, ou parêntese aberto e não fechado, no texto da Câmara (o leitor dela deixa no texto a
    nota que não reconhece por inteiro)."""
    return bool(NOTA_EDITORIAL.search(texto)) or texto.count("(") > texto.count(")")


def _parece_rubrica(linha: str) -> bool:
    """Rubrica de artigo: título curto, sem pontuação final de frase (heurística; é um limite do instrumento)."""
    return len(linha) <= 120 and not linha.rstrip().endswith((".", ";", ":", "!", "?"))


STRUCTURAL = re.compile(r"^(?:CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|T[ÍI]TULO|LIVRO|PARTE|ANEXO)\b", re.I)


def _paragrafo_centralizado_descartado(doc_cd, B, kb: str, descartados) -> bool:
    """Entre o início da folha e o início do dispositivo seguinte da Câmara há linha que o leitor dela descartou por ser
    parágrafo centralizado e que não é cabeçalho estrutural (TÍTULO, CAPÍTULO, SEÇÃO...)? Ela pode ser texto normativo."""
    if not descartados or not B[kb].redactions:
        return False
    inicio = B[kb].redactions[0].span[0]
    seguintes = [p.redactions[0].span[0] for p in doc_cd.provisions if p.redactions and p.redactions[0].span[0] > inicio]
    fim = min(seguintes, default=len(doc_cd.text))
    return any(linha in descartados and not STRUCTURAL.match(linha) and not _parece_rubrica(linha)
               for linha in doc_cd.text[inicio:fim].split("\n")[1:])


def _possivel_rubrica(proprio: str, rubricas, norm) -> bool:
    """O recorte da Câmara pode conter uma rubrica ou título do documento. O leitor da Câmara não separa `<h5>`/`<h6>`: o
    cabeçalho seguinte entra no fim do texto do dispositivo anterior. Sinaliza se o texto próprio TERMINA, depois de um
    espaço, num cabeçalho de pelo menos MIN_RUBRICA caracteres normalizados (o texto inteiro igual a um cabeçalho é a
    própria folha centralizada, não contaminação)."""
    np_ = norm(proprio)
    return any(len(nr) >= MIN_RUBRICA and np_.endswith(" " + nr) for nr in rubricas)


def _texto_proprio_camara(B: dict, ordem: list[str], kb: str, texto: str) -> tuple[str | None, str | None]:
    """(texto próprio do dispositivo da Câmara, motivo de não comparável).

    O leitor da Câmara monta o texto como `<rótulo> <texto>` e, nos agregados, acrescenta `\n<rótulo do descendente>
    <texto>` de cada descendente. Aqui só se retira o prefixo `<rótulo registrado> ` (conferido com o caminho) e, se há
    descendentes, o que começa no rótulo do primeiro deles; o que não puder ser isolado assim não é comparável."""
    if motivo := _conferir_rotulo(B, kb, texto):
        return None, motivo
    proprio = texto[len(B[kb.removesuffix(".caput")].label) + 1:]
    if not kb.endswith(".caput"):
        filhos = [c for c in ordem[ordem.index(kb) + 1:] if c.startswith(kb + ".")]
        if filhos:
            corte = proprio.find("\n" + B[filhos[0]].label + " ")
            if corte < 0:
                return None, "texto_proprio_nao_isolavel"
            proprio = proprio[:corte]
    return proprio, None


def percentual(num: int, den: int) -> str:
    if den == 0:
        return f"{num}/{den} (indefinido)"
    return f"{num}/{den} ({100 * num / den:.1f}%)".replace(".", ",")


def _estado(prov):
    """('texto', texto) | ('revogado', None) | ('erro', nome da exceção)."""
    from freoa_verifica.parsers.model import AmbiguousProvision, RevokedProvision
    try:
        return "texto", prov.current_redaction().text
    except RevokedProvision:
        return "revogado", None
    except AmbiguousProvision as exc:  # sem redação única: nunca vira texto
        return "erro", type(exc).__name__


def _impedimentos(doc, source_id: str, path: str) -> list[str]:
    """Códigos que impedem o regime atual de entregar o dispositivo como confirmável (vazio = confirmável)."""
    from freoa_verifica.verify import _reading_blockers
    rw = SimpleNamespace(source_id=source_id, document=doc, quarantined=doc.quarantined, persisted_incomplete=False)
    return _reading_blockers(rw, path)


def _impedimentos_planalto(doc, prov) -> list[str]:
    """O que impede o regime atual de entregar o dispositivo do Planalto como confirmável.

    Regra do próprio projeto (`verify.verificar`, leitura do dispositivo): sem impedimento de leitura
    (`_reading_blockers`), não ambíguo e `current_redaction()` devolvendo texto; `RevokedProvision` (revogação expressa ou
    falta de redação vigente) nunca confirma texto."""
    cods = list(_impedimentos(doc, "planalto", prov.path))
    if prov.ambiguous or _estado(prov)[0] != "texto":
        cods.append("SEM_TEXTO_VIGENTE")
    return cods


def _so_letras_e_digitos(s: str) -> str:
    """Forma reduzida a letras, dígitos, `ª`, `º`, `°` e `§` (minúsculas). Só rotula a subclasse informativa de
    divergência; nunca decide concordância nem tira par do veto."""
    return re.sub(r"[^0-9a-zà-ÿªº°§]", "", s.lower())


def _padrao(x: str, y: str, norm) -> str:
    nx, ny = norm(x), norm(y)
    if _so_letras_e_digitos(nx) == _so_letras_e_digitos(ny):
        return "textos coincidem na forma reduzida (subclasse informativa)"
    if ny.startswith(nx):
        return "o texto do Planalto é prefixo do da Câmara"
    if nx.startswith(ny):
        return "o texto da Câmara é prefixo do do Planalto"
    return "difere em outro ponto"


def medir_par(doc_pl, doc_cd, norm=None, rubricas=(), descartados=()) -> dict:
    """Conta, por dispositivo do Planalto, a concordância com o par da Câmara. Puro: não lê nem grava nada."""
    norm = norm or _norm_da_porta_l()
    rubricas = {norm(x) for x in rubricas}
    descartados = {" ".join(x.split()) for x in descartados}
    B = {p.path: p for p in doc_cd.provisions}
    r = {"total": len(doc_pl.provisions), "fora_do_denominador": 0, "concordantes": [], "divergentes": [],
         "sem_par": [], "nao_comparaveis": [], "padroes": Counter(), "exemplos": {},
         "impedimentos_planalto": Counter(), "impedimentos_camara": Counter(),
         "impedimentos_divergentes": Counter(), "divergentes_com_impedimento": {}, "rotulos_retirados": 0}
    ordem = [p.path for p in doc_cd.provisions]
    for prov in sorted(doc_pl.provisions, key=lambda p: p.path):
        k = prov.path
        if cods := _impedimentos_planalto(doc_pl, prov):
            r["fora_do_denominador"] += 1
            r["impedimentos_planalto"].update(cods)
            continue
        kb = k + ".caput" if (k + ".caput") in B else k
        if kb not in B:
            r["sem_par"].append(k)
            continue
        cods = _impedimentos(doc_cd, "camara_legin", kb)
        eb = _estado(B[kb])
        if eb[0] == "erro":
            r["nao_comparaveis"].append(k)
            r["impedimentos_camara"].update(cods or ["estado_da_camara_ilegivel"])
        elif eb[0] == "revogado":  # o Planalto tem texto vigente confirmável; a Câmara o dá por revogado
            red = B[kb].redactions[-1].text if B[kb].redactions else None
            if cods:  # sem texto próprio da Câmara e com impedimento: não há o que julgar
                r["nao_comparaveis"].append(k)
                r["impedimentos_camara"].update(cods)
            elif motivo := _conferir_rotulo(B, kb, red):
                r["nao_comparaveis"].append(k)
                r["impedimentos_camara"][motivo] += 1
            elif not _revogacao_expressa(B[kb]):  # falta de redação vigente não é revogação expressa
                r["nao_comparaveis"].append(k)
                r["impedimentos_camara"]["revogacao_nao_expressa"] += 1
            else:
                r["divergentes"].append(k)
                r["padroes"]["estado diferente (Planalto com texto, Câmara revogado)"] += 1
        else:
            y, motivo = _texto_proprio_camara(B, ordem, kb, eb[1])
            if motivo is None and _nota_editorial(y):
                motivo = "nota_editorial_no_texto"
            elif motivo is None and _paragrafo_centralizado_descartado(doc_cd, B, kb, descartados):
                motivo = "paragrafo_centralizado_descartado"
            elif motivo is None and _possivel_rubrica(y, rubricas, norm):  # nunca vira concordância por remoção heurística
                motivo = "possivel_rubrica_no_texto"
            if motivo:  # texto próprio da Câmara indisponível: não há o que comparar
                r["nao_comparaveis"].append(k)
                r["impedimentos_camara"][motivo] += 1
                continue
            x = prov.current_redaction().text
            r["rotulos_retirados"] += 1
            if norm(x) == norm(y):
                if cods:  # iguais, mas com impedimento da Câmara: não se confirma concordância
                    r["nao_comparaveis"].append(k)
                    r["impedimentos_camara"].update(cods)
                else:
                    r["concordantes"].append(k)
            else:  # os dois textos próprios existem e o comparador os acha diferentes: divergente, com o impedimento ao lado
                r["divergentes"].append(k)
                if cods:
                    r["divergentes_com_impedimento"][k] = list(cods)
                    r["impedimentos_divergentes"].update(cods)
                padrao = _padrao(x, y, norm)
                r["padroes"][padrao] += 1
                r["exemplos"].setdefault(padrao, []).append((k, x, y))
    r["denominador"] = (len(r["concordantes"]) + len(r["divergentes"]) + len(r["sem_par"])
                        + len(r["nao_comparaveis"]))
    return r


def distancia(captura_pl: str | None, captura_cd: str | None) -> tuple[timedelta | None, str | None]:
    """(distância, motivo de `nao_medido`). Sem data de uma das capturas, a linha não é medida."""
    if not captura_pl or not captura_cd:
        return None, "falta a data de captura de uma das fontes"
    try:
        a = datetime.fromisoformat(captura_pl)
        b = datetime.fromisoformat(captura_cd)
        d = abs(a - b)
    except (ValueError, TypeError):
        return None, "data de captura ilegível"
    if d > timedelta(days=LIMITE_DIAS):
        return d, f"capturas distam {d.total_seconds() / 86400:.1f} dias (limite {LIMITE_DIAS})".replace(".", ",")
    return d, None


def _corta(s: str, n: int = 160) -> str:
    s = s.replace("\n", " / ")
    return s if len(s) <= n else s[:n] + "…"


def _conta(c: Counter, rotulo: str) -> str:
    return f" ({rotulo}: " + ", ".join(f"{k}={n}" for k, n in sorted(c.items())) + ")" if c else ""


def relatorio_par(nome: str, medida: dict, captura_pl, captura_cd, exemplos: int) -> list[str]:
    d, motivo = distancia(captura_pl, captura_cd)
    den = medida["denominador"]
    div, sp, nc = len(medida["divergentes"]), len(medida["sem_par"]), len(medida["nao_comparaveis"])
    linhas = [f"== {nome}", f"capturas: Planalto {captura_pl or 'n/d'}; Câmara {captura_cd or 'n/d'}",
              "situação: " + ("medido" if motivo is None else f"nao_medido ({motivo})")]
    if motivo is not None:
        linhas.append("números brutos, FORA DO CRITÉRIO (não valem como medição):")
    linhas += [
        f"dispositivos do Planalto: {medida['total']}; fora do denominador (impedidos pelo regime atual): "
        f"{medida['fora_do_denominador']}" + _conta(medida["impedimentos_planalto"], "códigos, com sobreposição"),
        f"denominador (confirmáveis pelo regime atual): {den}",
        f"  concordantes: {len(medida['concordantes'])}",
        f"  divergentes com par (texto ou estado): {div}",
        f"  sem par na Câmara: {sp}",
        f"  rótulos iniciais da Câmara retirados no alinhamento (escolha deste instrumento): {medida['rotulos_retirados']}; "
        f"rótulo incompatível com o caminho ou ausente (não comparáveis): "
        f"{medida['impedimentos_camara']['rotulo_incompativel_com_o_caminho'] + medida['impedimentos_camara']['rotulo_ausente_no_texto']}"
        f"; texto próprio não isolável (não comparáveis): {medida['impedimentos_camara']['texto_proprio_nao_isolavel']}"
        f"; possível rubrica no texto (não comparáveis): {medida['impedimentos_camara']['possivel_rubrica_no_texto']}"
        f"; nota editorial no texto (não comparáveis): {medida['impedimentos_camara']['nota_editorial_no_texto']}"
        f"; parágrafo centralizado descartado (não comparáveis): "
        f"{medida['impedimentos_camara']['paragrafo_centralizado_descartado']}"
        f"; revogação não expressa (não comparáveis): {medida['impedimentos_camara']['revogacao_nao_expressa']}",
        f"  não comparáveis: {nc}" + _conta(medida["impedimentos_camara"], "impedimentos do lado da Câmara"),
        f"  divergentes com impedimento da Câmara registrado ao lado (informativo; já contados no veto): "
        f"{len(medida['divergentes_com_impedimento'])}"
        + _conta(medida["impedimentos_divergentes"], "códigos, com sobreposição"),
        f"veto: {percentual(div, den)}",
        f"concordância obrigatória: {percentual(div + sp + nc, den)}",
        "padrões das divergências (descrição, sem causa atribuída):"]
    for padrao, n in sorted(medida["padroes"].items()):
        linhas.append(f"  {n:5d}  {padrao}")
        for k, x, y in medida["exemplos"].get(padrao, [])[:exemplos]:
            imp = medida["divergentes_com_impedimento"].get(k)
            linhas += [f"         {k}" + (f" [impedimento da Câmara: {', '.join(imp)}]" if imp else ""), f"           PL: {_corta(x)!r}", f"           CD: {_corta(y)!r}"]
    if not medida["padroes"]:
        linhas.append("  nenhuma")
    if medida["sem_par"]:
        linhas.append("sem par: " + " ".join(medida["sem_par"][:30]) + (" …" if len(medida["sem_par"]) > 30 else ""))
    return linhas


def _data_do_manifesto(fixtures: Path, chave: str, permitido: Path) -> str | None:
    try:
        return json.loads(_ler(fixtures / "FIXTURES.json", permitido).decode("utf-8"))[chave]["capturado_em"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _data_da_captura(caminho: Path, permitido: Path) -> str | None:
    try:
        return json.loads(_ler(caminho, permitido).decode("utf-8"))["capturado_em"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def descobrir_pares(fixtures: Path) -> tuple[list[tuple[str, Path, Path, Path]], list[str]]:
    """(pares, avisos). Par = Planalto `planalto_lei_<n>_<ano>.html` com Câmara `camara_textos_atualizado_lei<n>.html`."""
    pares, avisos = [], []
    for pl in sorted(fixtures.glob("planalto_lei_*_*.html")):
        m = re.fullmatch(r"planalto_lei_(\d+)_(\d{4})\.html", pl.name)
        if not m:
            continue
        cd = fixtures / "camara_legin" / f"camara_textos_atualizado_lei{m.group(1)}.html"
        if cd.exists():
            pares.append((f"Lei {m.group(1)}/{m.group(2)}", pl, cd, cd.with_suffix(".captura.json")))
        else:
            avisos.append(f"sem par na Câmara para {pl.name}")
    return pares, avisos


class EntradaInvalida(ValueError):
    """Arquivo de entrada fora de tests/fixtures do checkout ou link simbólico."""


def _ler(caminho: Path, permitido: Path) -> bytes:
    """Lê um arquivo de fixture: dentro de `permitido` e sem nenhum componente simbólico entre `permitido` e o arquivo
    (nem o arquivo, nem diretório intermediário)."""
    ap, base = Path(os.path.abspath(caminho)), Path(os.path.abspath(permitido))
    if (not ap.is_relative_to(base) or ap == base or any(c.is_symlink() for c in (ap, *ap.parents)
                                                         if c.is_relative_to(base))
            or not Path(os.path.realpath(caminho)).is_relative_to(Path(os.path.realpath(permitido)))):
        raise EntradaInvalida(f"fixture fora de tests/fixtures ou com componente simbólico: {caminho.name}")
    return caminho.read_bytes()


def rubricas_da_camara(bruto: str) -> list[str]:
    """Textos de cabeçalho (`h1` a `h6`, `center`, alinhamento central) do HTML da Câmara, em ordem documental."""
    from lxml import html
    tree = html.fromstring(bruto, parser=html.HTMLParser(no_network=True, huge_tree=False))
    achados = []
    for e in tree.iter():
        if not isinstance(e.tag, str):
            continue
        if (e.tag.lower() in {"h1", "h2", "h3", "h4", "h5", "h6", "center"} or e.get("align", "").lower() == "center"
                or re.search(r"text-align\s*:\s*center", e.get("style", ""), re.I)):
            t = " ".join("".join(e.itertext()).split())
            if t:
                achados.append(t)
    return achados


def centralizados_da_camara(bruto: str) -> list[str]:
    """Textos que o leitor da Câmara trata como cabeçalho e descarta (`h1` a `h4`, `center`, alinhamento central)."""
    from lxml import html
    tree = html.fromstring(bruto, parser=html.HTMLParser(no_network=True, huge_tree=False))
    achados = []
    for e in tree.iter():
        if isinstance(e.tag, str) and (e.tag.lower() in {"h1", "h2", "h3", "h4", "center"}
                                       or e.get("align", "").lower() == "center"
                                       or re.search(r"text-align\s*:\s*center", e.get("style", ""), re.I)):
            t = " ".join("".join(e.itertext()).split())
            if t:
                achados.append(t)
    return achados


def executar(fixtures: Path, exemplos: int = 3, permitido: Path | None = None) -> str:
    """Relatório de todos os pares das fixtures. Só lê; não grava nada."""
    from freoa_verifica.parsers.camara_legin import parse_camara_legin
    from freoa_verifica.parsers.html_devices import decode_html_bytes
    from freoa_verifica.parsers.planalto import parse_planalto

    permitido = permitido or RAIZ / "tests" / "fixtures"
    norm = _norm_da_porta_l()
    pares, avisos = descobrir_pares(fixtures)
    saida = [f"diagnóstico Planalto x Câmara (texto atualizado): {len(pares)} par(es); limite de captura {LIMITE_DIAS} dias"]
    for nome, pl, cd, meta_cd in pares:
        doc_pl = parse_planalto(_ler(pl, permitido))
        bruto, _ = decode_html_bytes(_ler(cd, permitido))
        doc_cd = parse_camara_legin(bruto)
        medida = medir_par(doc_pl, doc_cd, norm, rubricas_da_camara(bruto), centralizados_da_camara(bruto))
        saida += [""] + relatorio_par(nome, medida, _data_do_manifesto(fixtures, pl.stem, permitido),
                                      _data_da_captura(meta_cd, permitido), exemplos)
    saida += [""] + [f"aviso: {a}" for a in avisos]
    return "\n".join(saida).rstrip() + "\n"


def _gravar_novo(caminho: Path, texto: str) -> None:
    """Cria o arquivo de saída; falha se ele já existir (inclusive como link físico ou simbólico)."""
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fixtures", type=Path, default=RAIZ / "tests" / "fixtures")
    ap.add_argument("--exemplos", type=int, default=3, help="exemplos por padrão de divergência")
    ap.add_argument("--saida", type=Path, help="arquivo de saída, FORA do repositório (padrão: só a saída padrão)")
    args = ap.parse_args(argv)
    if not args.fixtures.is_dir() or args.exemplos < 0:
        print("entrada inválida: diretório de fixtures inexistente ou --exemplos negativo", file=sys.stderr)
        return 2
    if not args.fixtures.resolve().is_relative_to((RAIZ / "tests" / "fixtures").resolve()):
        print("--fixtures só aceita diretório dentro de tests/fixtures do checkout", file=sys.stderr)
        return 2
    if args.saida is not None and args.saida.parent.resolve().is_relative_to(RAIZ.resolve()):
        print("--saida não pode ficar dentro do repositório", file=sys.stderr)
        return 2
    sys.path.insert(0, str(RAIZ))
    try:
        with SemRede():
            texto = executar(args.fixtures, args.exemplos)
    except RedeBloqueada as exc:
        print(f"FALHA FECHADA: {exc}", file=sys.stderr)
        return 3
    except EntradaInvalida as exc:
        print(f"entrada inválida: {exc}", file=sys.stderr)
        return 2
    if args.saida is not None:
        try:
            _gravar_novo(args.saida, texto)
        except OSError as exc:  # inclusive FileExistsError: nunca sobrescreve
            print(f"--saida recusada: {exc.__class__.__name__}", file=sys.stderr)
            return 2
    sys.stdout.write(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
