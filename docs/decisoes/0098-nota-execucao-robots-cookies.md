# 0098 — Nota de execução: robots 404 e cookies omitidos pelo Fetch

30/11/2026. Registro do Desenvolvedor por instrução expressa do supervisor na
rodada 4, sobre `812577038b461261954e24c1c02749a55fa9d4b7`. Não constitui aceite
do marco nem altera o critério de `verified`.

## Evidência fornecida

Ensaio com `FV_0098_DIAGNOSTICO_CDP=1`, log
`C:\dev\tmp\codex-0098\r3-real-supervisor.log` e dois arquivos
`sessao-0089-*-cdp.jsonl` sob o basetemp `r3-real-supervisor`.

- Planalto, etapa robots: status 404, HTTP/1.0, somente `connection`,
  `content-length` e `server`, uma ocorrência de cada nas representações
  ExtraInfo e Fetch; nenhum Content-Type. A matriz de conteúdo recusava
  `CONTENT_TYPE_ASSISTIDO_INVALIDO` antes de chegar ao documento.
- NPL, etapa robots: status 200. ExtraInfo tem `set-cookie: 2`; Fetch omite
  esse nome. Os demais campos têm uma ocorrência: `connection`,
  `content-encoding`, `content-type`, `date`, `etag`, `last-modified`,
  `strict-transport-security`, `transfer-encoding`, `vary`.
  O confronto integral produzia `RESPOSTA_FETCH_NAVEGADOR_DIVERGENTE`.

Os traços contêm contagens, não valores. As regressões usam valores inventados
e gerador sintético em `tests/test_navegador_0098.py`, sem nova fixture real.

## Leitura autorizada e implementação

O 404 do robots já é status administrativo admitido pela `SessaoNavegador`.
A porta reutiliza essa autorização somente no caminho exato `/robots.txt`:
dispensa Content-Type/MIME e interpretação, mantendo origem de rede, TLS,
framing, limites, contadores e demais provas. Não se deduz tipo pelo Fetch.
O corpo observado é descartado; o resultado administrativo contém corpo vazio,
MIME/Content-Type vazios e `corpo_descartado=true` no recibo. O hash do vazio
não atesta os bytes do 404. O recibo administrativo pode acompanhar o documento,
sem publicar o corpo do 404 como captura. A sessão passiva não admite esse 404;
robots 200 e documentos conservam a matriz de conteúdo.

Lista fechada fora do hash geral Fetch × ExtraInfo: **`set-cookie`,
`set-cookie2`**. O segundo nome foi incluído por autorização expressa do
supervisor; o traço fornecido demonstra a omissão do primeiro. Não há evidência
nem autorização para excluir qualquer outro campo. A comparação mantém status
e todos os demais cabeçalhos, incluindo multiplicidade. Nomes são normalizados
para minúsculas; repetições LF do ExtraInfo equivalem às entradas do Fetch.

Para cada nome de cookie presente no Fetch, um hash separado confronta todas
as suas ocorrências com ExtraInfo. Diferença de valor, multiplicidade ou ausência
desse nome no ExtraInfo recusa a resposta. A omissão completa pelo Fetch é
tolerada. Apenas hashes e contagens sobrevivem ao evento; valores não entram
no recibo. `contagens_cookies_extra_info` contém contagens por nome dos dois
campos, incluindo zero, e é reinicializado a cada navegação.

Sem alteração do ambiente, encerramento, lista passiva CDP, identidade enviada,
proibição de contornar barreiras, fixtures ou baseline Ruff. O ensaio externo
da rodada 4 é preparado em `C:\dev\tmp\codex-0098\real4.cmd`; a prova offline e
seus limites constam de `C:\dev\tmp\codex-0098\relatorio4.md`.
