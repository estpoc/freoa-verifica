# XXXX — Índice federal de candidatos (Task 3.2)

Data: 2026-12-05. Implementação parcial de D10; ativação remota pendente do Fable.

O índice é aditivo, não cria obra, captura, selo ou resultado `verified`. A migração
019 guarda identidade, situação declarada e posição na fila. `capturado_em` e
`capture_id` ficam vazios na inserção e não são sobrescritos pela listagem.

`indexar(conn, fonte)` consome `fonte.listar()`, iterável de `PaginaIndice` com
total global anunciado e itens normalizados. Este é um contrato interno, não o
formato JSON do Senado. O total deve ser inteiro não negativo, constante e igual
ao número de URNs únicas. Duplicata, página sem progresso, identidade incoerente
ou total ausente/divergente causam `IndexacaoParcial`. Nada é promovido antes da
conferência; falhas SQL revertem o lote com SAVEPOINT, preservando a transação do
chamador. Uma página explicitamente vazia com total zero é aceita; ausência de
páginas não é zero. A ausência de item numa nova lista não apaga registro antigo.

O gancho `data/nucleo_titular.json` aceita uma lista de URNs federais completas.
O arquivo não existe nesta base; nenhum núcleo real foi inventado. Prioridades:
núcleo 0, LC 1, lei 2, DL 3, MP 4; demais 5. Dentro da classe, data descendente,
ano, número e URN dão ordem estável. A fila exclui itens marcados como capturados;
fora do núcleo, inclui apenas `vigente_segundo_a_fonte` nas quatro classes D10.
`nao_informada`, `sem_revogacao_registrada` ou rótulo desconhecido não autorizam
inferência de vigência. Isso pode reduzir a cobertura: o mapeamento de situação
da fonte depende da evidência real, não de suposição no parser.

## Limitação comprovada e decisão pendente

O relatório `C:/dev/orq/estado/t32a/relatorio.md` informa BLOQUEADO: nenhuma fixture
capturada. `FONTES_BARRADAS['senado_legislacao']` mantém a recusa de robots em 403.
A fixture antiga de busca pontual não prova total ou paginação do universo.
Consequentemente `SenadoConnector.listar()` recusa antes da rede; retirar a barreira
sozinho tampouco o ativa. Busca, resolução e parse existentes não mudam.

`fv acervo indexar-federal` retorna `unavailable` com exit 2 nessa condição;
enumeração parcial também retorna exit 2, sem números que sugiram sucesso.

Cabe ao Fable definir fonte/rota autorizada e viabilizar capturas reais com total,
paginação e situação. Depois disso falta implementar e auditar o adaptador remoto
e confirmar o formato do núcleo real. Esta entrega não fecha a Task 3.2 nem
autoriza carga federal. Nenhuma nova consulta de rede foi feita.
