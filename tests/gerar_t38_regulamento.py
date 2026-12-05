"""Gera fixture SINTÉTICA N5; não representa decreto real nem captura oficial."""
import hashlib
import json
from pathlib import Path


def gerar():
    raiz = Path(__file__).parent / "fixtures"
    nome = "t38_decreto_regulamento_sintetico"
    dados = '''<!doctype html><html><head><meta charset="utf-8"></head><body>
<p>DECRETO Nº 999.999, DE 1 DE JANEIRO DE 2000</p>
<p>Art. 1º Fica aprovado o regulamento anexo.</p>
<p>Art. 2º Este Decreto entra em vigor na data de sua publicação.</p>
<p>Brasília, 1 de janeiro de 2000; 179º da Independência.</p>
<p>REGULAMENTO</p>
<p>Art. 1º A licença será anual.</p>
<p>Art. 40. A renovação depende de requerimento.</p>
<p>§ 1º O requerimento será apresentado por escrito.</p>
</body></html>
'''.encode("utf-8")
    (raiz / f"{nome}.html").write_bytes(dados)
    arquivo = raiz / "FIXTURES.json"
    manifesto = json.loads(arquivo.read_text(encoding="utf-8"))
    manifesto[nome] = {
        "file": f"{nome}.html", "categoria": "sintetica",
        "bytes": len(dados), "sha256": hashlib.sha256(dados).hexdigest(),
        "gerador": "tests/gerar_t38_regulamento.py:gerar",
        "proposito": "N5: regulamento sem escopo próprio e colisão com artigo do decreto; não é captura real",
    }
    arquivo.write_text(json.dumps(manifesto, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    gerar()
