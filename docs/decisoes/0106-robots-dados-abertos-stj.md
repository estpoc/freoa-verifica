# 0106 — Robots do portal de dados abertos do STJ (defeito 65)

Estado: aceita (Fable, por delegação do titular, 04/12/2026; D-ROBOTS-STJ do desenho da 1.5.0, seção 12).

## Contexto

O conector `connectors/stj.py` listava os conjuntos de espelhos e de precedentes pela API CKAN
(`https://dadosabertos.web.stj.jus.br/api/3/action/package_show`) e admitia o prefixo `/api/` para o host. O
`robots.txt` do portal, lido em 04/12/2026, contém, para `User-agent: *`, `Disallow: /api/` e `Crawl-Delay: 10`.
Nenhuma decisão anterior registra a leitura desse robots. A API era chamada por `health()` (inclusive no workflow
semanal `saude-das-fontes`), por `sync()` e pela leitura de precedentes; a consulta MCP usa só o índice local.

## Decisão

1. Correção imediata (este registro, correção de manutenção sobre a `main`): `package_show` recusa antes de qualquer
   rede e sem usar o cache (`Unavailable("robots_vetado_api")`); o prefixo `/api/` sai de `path_prefixes`. Sem a
   listagem, `sync` e `health` do STJ ficam indisponíveis, com motivo; a busca no índice local continua.
2. Bloqueador da 1.4.0 final. A listagem pelo HTML de `/dataset/<nome>`, com robots lido e guardado e intervalo de
   10 s ou mais por requisição ao host, entra pela Task 0.1 do plano da 1.5.0.
3. Nada é apagado nem recoletado em massa. Documento baixado por caminho permitido (`/dataset/`) mantém recibo e
   estado. Recibo com URL em `/api/` é marcado `obtencao_em_caminho_vetado` e deixa de servir como evidência; o
   `verified` que dependa dele cai para `unknown` até a recoleta pelo HTML (migração na Task 0.1).
4. Instalações do titular: o STJ fica suspenso até a release corrigida (não rodar `fv sync` do STJ nem `fv doctor`
   com rede; a tarefa agendada `acervo manter` não chama o STJ). Versão publicada com o defeito recebe correção de
   manutenção e aviso nas notas.

## Consequências

- Testes que exercitavam a lógica de `sync` pela API passam a simular a listagem (`package_show` substituído no
  teste), preservando as propriedades de atualização e de parada após desafio; teste novo prova a recusa sem rede.
- Reversível: sim.
