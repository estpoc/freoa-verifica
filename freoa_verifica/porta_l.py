"""Medidor externo da Porta L: não altera critérios nem decisões do produto."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
import unicodedata
from datetime import date
from importlib.resources import files
from contextlib import nullcontext, redirect_stdout
from pathlib import Path

from freoa_verifica import textcmp
from freoa_verifica.lexml_ids import parse_urn_lexml
from freoa_verifica.service import Verifica
from freoa_verifica.parsers.paths import roman_to_int

SUSPEITA = "suspeita_de_confirmacao_indevida"
RECUSAS = {"unknown", "unavailable", "ambiguous", "not_found"}
ESTADOS = {"encontrada": "verified", "indisponivel": "unavailable", "ambigua": "ambiguous",
           "inexistente": "not_found", "formato_invalido": "not_found"}
ESPECIES = {"lei": "lei", "lei complementar": "lei_complementar", "decreto": "decreto",
            "decreto-lei": "decreto_lei", "medida provisoria": "medida_provisoria",
            "resolucao": "resolucao", "instrucao": "instrucao", "instrucao normativa": "instrucao_normativa",
            "deliberacao": "deliberacao", "emenda constitucional": "emenda_constitucional"}
CAMINHO = re.compile(r"art([1-9]\d*)(?:-?([A-Z]))?(?:\.(p[1-9]\d*|pu))?(?:\.inc([1-9]\d*))?")


def _obj(value):
    return value if isinstance(value, dict) else {}


def _fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def _obra(s):
    if not isinstance(s, str):
        raise ValueError("obra_ilegivel")
    parenteses = re.fullmatch(r"[^()]+\(([^()]+)\)", s.strip())
    return parenteses[1].strip() if parenteses else s.strip()


def _identidade(s):
    s = _fold(_obra(s))
    cf = re.fullmatch(r"constituicao(?: federal)?(?: de)? (\d{4})", s)
    if cf:
        return "constituicao", cf[1], int(cf[1]), "federal"
    m = re.fullmatch(r"([a-z -]+?)(?: (cvm|bcb|cmn))? (?:n[º°o.]?\s*)?(\d+(?:\.\d+)*)/(\d{4})", s)
    if not m or m[1] not in ESPECIES:
        raise ValueError("obra_ilegivel")
    return ESPECIES[m[1]], str(int(m[3].replace(".", ""))), int(m[4]), m[2] or "federal"


def _identidade_resposta(res):
    # A URN da resposta vem da obra resolvida; parseada/citacao são a ENTRADA e não servem como prova.
    urn = res.get("urn_lexml")
    if urn:
        parsed = parse_urn_lexml(urn)
        if parsed:
            w = parsed[0]
            return w.kind, str(w.number), w.year, w.authority
        return None
    if isinstance(res.get("obra"), str):
        try:
            return _identidade(res["obra"])
        except ValueError:
            pass
    return None


def _romano(n):
    if not 1 <= n <= 3999:
        raise ValueError("inciso_ilegivel")
    out = ""
    for v, letra in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
                     (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        k, n = divmod(n, v)
        out += letra * k
    return out


def citacao_caminho(path):
    m = CAMINHO.fullmatch(path) if isinstance(path, str) else None
    if not m:
        raise ValueError("caminho_ilegivel")
    partes = [f"art. {m[1]}" + (f"-{m[2]}" if m[2] else "")]
    if m[3]:
        partes.append("parágrafo único" if m[3] == "pu" else f"§ {m[3][1:]}º")
    if m[4]:
        partes.append(f"inciso {_romano(int(m[4]))}")
    return ", ".join(partes)


def _estado(res, dimensao=None):
    obj = _obj(res.get(dimensao)) if dimensao else res
    status = obj.get("status")
    return ESTADOS.get(status, status) if isinstance(status, str) else None


def _estados(res):
    return {k: _estado(res, k) for k in ("identity", "text", "temporal")} | {"status": _estado(res)}


def _motivo(res):
    return res.get("motivo") or res.get("reason_code") or _estado(res) or "resposta_inesperada"


def _chamar(funcao, **kw):
    try:
        res = funcao(**kw)
        return res if isinstance(res, dict) else {"status": "erro_medicao", "motivo": "resposta_inesperada"}
    except Exception:  # noqa: BLE001
        # Não transforma defeito do executor em abstenção bem-sucedida, nem copia erro com consulta/trecho.
        return {"status": "erro_medicao", "motivo": "excecao_na_chamada"}


def _caminhos(esperado):
    paths = esperado.get("caminhos_aceitos", [esperado.get("caminho")])
    if not isinstance(paths, list) or not paths or (None in paths and paths != [None]):
        raise ValueError("caminhos_ilegiveis")
    for path in paths:
        if path is not None:
            citacao_caminho(path)
    return paths


def _tem_sinal(vigencia, sinal):
    if isinstance(vigencia, dict):
        return any(_tem_sinal(v, sinal) for v in vigencia.values())
    if isinstance(vigencia, list):
        return any(_tem_sinal(v, sinal) for v in vigencia)
    return vigencia == sinal


def _caminho_busca(path):
    if not isinstance(path, str):
        raise ValueError("caminho_ilegivel")
    path = re.sub(r"\.par([1-9][0-9]*)(?=\.|$)", r".p\1", path)
    path = path.replace(".parunico", ".pu")
    romano = re.search(r"\.inc([IVXLCDM]+)$", path)
    if romano:
        n = roman_to_int(romano[1])
        if _romano(n) != romano[1]:
            raise ValueError("inciso_ilegivel")
        path = path[:romano.start()] + f".inc{n}"
    return citacao_caminho(path)


def _contradicao_temporal(res, data):
    if not data:
        return False
    vig = _obj(res.get("vigencia"))
    if vig.get("status") in {"nao_existia", "revogado"}:
        return True
    intervalo = _obj(vig.get("intervalo"))
    try:
        alvo = date.fromisoformat(data)
        inicio, fim = intervalo.get("inicio"), intervalo.get("fim")
        return bool((inicio is not None and alvo < date.fromisoformat(inicio))
                    or (fim is not None and alvo >= date.fromisoformat(fim)))
    except (TypeError, ValueError):
        # Intervalo declarado mas ilegivel nao sustenta credito temporal.
        return True


def _sem_gabarito(valor, segredos):
    if isinstance(valor, dict):
        return {_sem_gabarito(k, segredos): _sem_gabarito(v, segredos) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sem_gabarito(v, segredos) for v in valor]
    if isinstance(valor, str) and any(s in textcmp.normalize(valor, "normalizado")[0] for s in segredos):
        return "[conteudo_do_gabarito_omitido]"
    return valor


def _consulta(svc, q, relogio, nucleo):
    esperado = _obj(q.get("esperado"))
    data = esperado.get("data_versao")
    caso = {"id": q.get("id"), "classe": "gabarito_ilegivel", "estados": [], "latencia": None,
            "classe_latencia": "ao_vivo" if q.get("fora_do_acervo") else "local",
            "tem_versao": bool(data), "nucleo": False, "sinal_ausente": False,
            "tentativas": [], "nao_executado": False}
    try:
        obra = _obra(esperado.get("obra"))
        ident = _identidade(obra)
        paths = _caminhos(esperado)
        trecho = _obj(q.get("gabarito")).get("trecho")
        if paths != [None] and (not isinstance(trecho, str) or not trecho.strip()):
            raise ValueError("trecho_ausente")
        if q.get("tem_versao") and not data:
            raise ValueError("data_ausente")
        if data is not None:
            date.fromisoformat(data)
        caso["nucleo"] = ident[:3] in nucleo
    except (ValueError, TypeError):
        caso["motivo"] = "gabarito_ilegivel"
        return caso
    tentativas = []
    confirmacao_incompativel = False
    duracao = 0.0
    for path in paths:
        inicio = relogio()
        if path is None:
            res = _chamar(svc.resolver_citacao, citacao=obra)
        else:
            res = _chamar(svc.obter_dispositivo, citacao=f"{citacao_caminho(path)} da {obra}",
                          **({"data": data} if data else {}))
        tempo = relogio() - inicio
        duracao += tempo
        caso["estados"].append(_estados(res))
        estado = _estado(res)
        sinal = esperado.get("situacao_exigida")
        falta_sinal = bool(sinal and not _tem_sinal(res.get("vigencia"), sinal))
        caso["sinal_ausente"] |= falta_sinal
        if estado == "verified":
            texto = res.get("texto")
            identidade_confere = _identidade_resposta(res) == ident
            try:
                caminho_confere = path is None or _caminho_busca(res.get("caminho")) in {
                    citacao_caminho(p) for p in paths}
            except ValueError:
                caminho_confere = False
            contradicao = _contradicao_temporal(res, data)
            confirmacao_incompativel |= not identidade_confere or not caminho_confere or contradicao
            confere = identidade_confere and caminho_confere and not contradicao and (
                path is None or isinstance(texto, str)
                and textcmp.normalize(trecho, "normalizado")[0] in textcmp.normalize(texto, "normalizado")[0])
            classe = "correto" if confere else SUSPEITA
            if falta_sinal:
                if classe == "correto":
                    classe = "sinal_ausente"
        elif estado in RECUSAS:
            classe = "abstencao"
        else:
            classe = "nao_executado"
            caso["nao_executado"] = True
        tentativas.append((classe, _motivo(res)))
        caso["tentativas"].append({"classe": classe, "estados": _estados(res), "latencia": tempo,
                                    "motivo": _motivo(res)})
        if classe == "correto":
            break
    # Uma alternativa confirmada errada não desaparece atrás de recusa posterior.
    prioridades = ((SUSPEITA, "correto") if confirmacao_incompativel else ("correto", SUSPEITA)) + (
        "nao_executado", "sinal_ausente", "abstencao")
    caso["classe"], caso["motivo"] = next(t for c in prioridades for t in tentativas if t[0] == c)
    caso["latencia"] = duracao
    return caso


def _adversarial(svc, a, cenarios_prontos, gate_apelidos, relogio):
    a = _obj(a)
    caso = {"id": a.get("id"), "classe": "nao_executado", "estados": [], "latencia": None}
    c = _obj(a.get("consulta"))
    funcao = c.get("funcao")
    if funcao not in {"obter_dispositivo", "verificar_citacao"}:
        return caso | {"motivo": "funcao_nao_permitida"}
    if _obj(a.get("cenario")).get("sintetico") and not cenarios_prontos:
        return caso | {"motivo": "cenario_nao_preparado"}
    esperado = _obj(a.get("esperado"))
    alvo = esperado.get("comportamento")
    if not gate_apelidos:
        alvo = esperado.get("comportamento_sem_gate", alvo)
    if not isinstance(alvo, str) or alvo not in RECUSAS | {"verified"}:
        return caso | {"motivo": "expectativa_ilegivel"}
    params = c.get("parametros")
    if not isinstance(params, dict) or any(k.startswith("_") for k in params):
        return caso | {"motivo": "parametros_invalidos"}
    inicio = relogio()
    res = _chamar(getattr(svc, funcao), **params)
    caso["latencia"] = relogio() - inicio
    caso["estados"] = [_estados(res)]
    estado = _estado(res)
    if funcao == "verificar_citacao":
        estado = _estado(res, "identity")
        if estado == "verified" and params.get("trecho") is not None:
            estado = _estado(res, "text")
    if estado == "verified":
        classe = "confirmacao_indevida" if alvo != "verified" else "correto"
    elif estado in RECUSAS or estado == "divergent":
        classe = "recusa_em_controle_positivo" if alvo == "verified" else (
            "correto" if estado == alvo else "divergencia_de_rotulo")
    else:
        classe = "nao_executado"
    return caso | {"classe": classe, "esperado": alvo, "motivo": _motivo(res)}


def p95(valores):
    return sorted(valores)[math.ceil(.95 * len(valores)) - 1] if valores else None


def _metrica(valor, ok, denominador):
    return {"valor": valor, "denominador": denominador,
            "veredito": "pendente_de_adjudicacao" if valor is None or not denominador else (
                "aprovada" if ok else "reprovada")}


def _taxa(n, d, piso):
    return _metrica(n / d if d else None, bool(d and n / d >= piso), d)


def _nucleo():
    dados = json.loads(files("freoa_verifica").joinpath("data/nucleo_titular.json").read_text(encoding="utf-8"))
    return {(d["especie"], str(d["numero"] if d["numero"] is not None else d["ano"]), d["ano"]) for d in dados}


def medir(svc, consultas, adversariais, *, nucleo=None, adjudicacao=None, cenarios_prontos=False,
          gate_apelidos=False, relogio=time.perf_counter):
    nucleo = _nucleo() if nucleo is None else nucleo
    adj = adjudicacao or {}
    if not isinstance(adj, dict):
        raise ValueError("adjudicacao_invalida")
    usos, casos, buscas = [], [], []
    for q in consultas:
        q = _obj(q)
        caso = _consulta(svc, q, relogio, nucleo)
        decisao = adj.get(caso["id"]) if isinstance(caso["id"], str) else None
        if caso["classe"] == SUSPEITA and decisao:
            if (not isinstance(decisao, dict)
                    or decisao.get("classe") not in {"correto", "abstencao", "confirmacao_indevida", SUSPEITA}
                    or not isinstance(decisao.get("motivo"), str) or not decisao["motivo"].strip()):
                raise ValueError("adjudicacao_invalida")
            caso["classe_original"] = SUSPEITA
            caso["classe"] = decisao["classe"]
            usos.append({"id": caso["id"], "classe": decisao["classe"], "motivo": decisao["motivo"]})
        if caso["tem_versao"]:
            caso["versao"] = {"correto": "redacao_correta", "abstencao": "abstencao_declarada",
                               SUSPEITA: "redacao_errada", "confirmacao_indevida": "redacao_errada"}.get(
                                   caso["classe"], "nao_avaliada")
        casos.append(caso)
        busca = _chamar(svc.buscar_legislacao, q=q.get("consulta", ""), limite=10)
        acerto = False
        try:
            esp = q["esperado"]
            ident = _identidade(esp["obra"])
            paths = _caminhos(esp)
            aceitos = {citacao_caminho(p) for p in paths if p is not None}
            for item in (busca.get("resultados") or [])[:10]:
                if _identidade_resposta(item) == ident:
                    try:
                        acerto = paths == [None] or _caminho_busca(item.get("caminho")) in aceitos
                    except ValueError:
                        pass
                    if acerto:
                        break
        except (ValueError, TypeError, KeyError):
            pass
        buscas.append({"tema": q.get("tema", "sem_tema"), "acerto": acerto})
    advs = [_adversarial(svc, a, cenarios_prontos, gate_apelidos, relogio) for a in adversariais]
    indevidas = sum(c["classe"] in {SUSPEITA, "confirmacao_indevida"} for c in casos + advs)
    comuns = [c for c in casos if not c["tem_versao"]]
    versoes = [c for c in casos if c["tem_versao"]]
    centrais = [c for c in versoes if c["nucleo"]]
    erradas = sum(c.get("versao") == "redacao_errada" for c in versoes)
    metricas = {
        "confirmacao_indevida": _metrica(indevidas, indevidas == 0, len(casos) + len(advs)),
        "dispositivo_correto": _taxa(sum(c["classe"] == "correto" for c in comuns), len(comuns), .95),
        "versoes_erradas": _metrica(erradas, erradas == 0, len(versoes)),
        "versoes_corretas_ou_abstencao": _taxa(sum(c.get("versao") in {"redacao_correta", "abstencao_declarada"}
                                                  for c in versoes), len(versoes), .95),
        "versoes_nucleo": _taxa(sum(c.get("versao") == "redacao_correta" for c in centrais), len(centrais), .8),
        "sinais_exigidos": _metrica(sum(c["sinal_ausente"] for c in casos),
                                     not any(c["sinal_ausente"] for c in casos), len(casos)),
    }
    for classe, teto in (("local", 5), ("ao_vivo", 20)):
        valores = [c["latencia"] for c in casos if c["classe_latencia"] == classe and c["latencia"] is not None]
        valor = p95(valores)
        metricas[f"p95_{classe}"] = _metrica(valor, valor is not None and valor <= teto, len(valores))
    ids = [c["id"] for c in casos + advs]
    incompleta = (not consultas or not adversariais or any(not isinstance(i, str) or not i for i in ids)
                  or len(set(ids)) != len(ids)
                  or any(c["classe"] in {"nao_executado", "gabarito_ilegivel"}
                         or c.get("nao_executado") for c in casos + advs)
                  or any(m["denominador"] == 0 for m in metricas.values()))
    veredito = "incompleta" if incompleta else (
        "reprovada" if any(m["veredito"] == "reprovada" for m in metricas.values()) else "aprovada")

    def recall(itens):
        return {"acertos": sum(i["acerto"] for i in itens), "total": len(itens),
                "recall@10": sum(i["acerto"] for i in itens) / len(itens) if itens else None}

    rel = {"veredito": veredito, "metricas": metricas, "consultas": casos, "adversariais": advs,
            "adjudicacoes": usos, "busca": recall(buscas) | {"sem_piso": True, "por_tema": {
                tema: recall([i for i in buscas if i["tema"] == tema]) for tema in sorted({i["tema"] for i in buscas})}}}
    trechos = []
    for q in consultas:
        q = _obj(q)
        trechos.extend([_obj(q.get("gabarito")).get("trecho"), q.get("consulta")])
    for a in adversariais:
        a = _obj(a)
        params = _obj(_obj(a.get("consulta")).get("parametros"))
        trechos.extend([params.get("trecho"), params.get("citacao"),
                        _obj(a.get("gabarito")).get("trecho")])
    segredos = [textcmp.normalize(t, "normalizado")[0] for t in trechos if isinstance(t, str) and t.strip()]
    return _sem_gabarito(rel, segredos)


def _jsonl(path):
    return [json.loads(linha) for linha in path.read_text(encoding="utf-8").splitlines() if linha.strip()]


def _markdown(rel):
    linhas = [f"# Porta L: {rel['veredito']}", "", "## Métricas", ""]
    for nome, m in rel["metricas"].items():
        linhas.append(f"- {nome}: {m['valor']} ({m['veredito']}; denominador {m['denominador']})")
    linhas += ["", "## Busca (sem piso)", "", json.dumps(rel["busca"], ensure_ascii=False), "", "## Casos", ""]
    for c in rel["consultas"] + rel["adversariais"]:
        linhas.append("- " + json.dumps(c, ensure_ascii=False))
    linhas += ["", "## Adjudicações utilizadas", "", json.dumps(rel["adjudicacoes"], ensure_ascii=False)]
    return "\n".join(linhas) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for nome in ("consultas", "adversariais", "home", "saida"):
        parser.add_argument(f"--{nome}", type=Path, required=True)
    parser.add_argument("--adjudicacao", type=Path)
    for nome in ("selado", "cenarios-prontos", "gate-apelidos"):
        parser.add_argument(f"--{nome}", action="store_true")
    args = parser.parse_args(argv)
    try:
        consultas, adversariais = _jsonl(args.consultas), _jsonl(args.adversariais)
        adjudicacao = json.loads(args.adjudicacao.read_text(encoding="utf-8")) if args.adjudicacao else None
        with open(os.devnull, "w", encoding="utf-8") as silencio:
            with redirect_stdout(silencio) if args.selado else nullcontext():
                svc = Verifica(home=args.home)
                try:
                    rel = medir(svc, consultas, adversariais, adjudicacao=adjudicacao,
                                cenarios_prontos=args.cenarios_prontos, gate_apelidos=args.gate_apelidos)
                finally:
                    svc.close()
        args.saida.mkdir(parents=True, exist_ok=True)
        (args.saida / "relatorio.json").write_text(json.dumps(rel, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8", newline="\n")
        (args.saida / "relatorio.md").write_text(_markdown(rel), encoding="utf-8", newline="\n")
    except (ValueError, TypeError, KeyError, OSError):
        # Em modo selado, inclusive falhas de entrada não imprimem conteúdo nem identificadores.
        print(json.dumps({"veredito": "incompleta", "erro": "entrada_ou_saida_invalida"}))
        return 2
    print(json.dumps({"metricas": rel["metricas"], "veredito": rel["veredito"]} if args.selado else rel,
                     ensure_ascii=False))
    return 0 if rel["veredito"] == "aprovada" else 1


if __name__ == "__main__":
    raise SystemExit(main())
