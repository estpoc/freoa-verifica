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

O gancho `data/nucleo_titular.json` aceita os objetos da Task 3.1 (`especie`,
`numero`, `ano`, `rotulo`, `conferir`), conservando as URNs completas do contrato
anterior. O arquivo não existe nesta base; nenhum núcleo real foi inventado. Prioridades:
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
paginação e situação. Depois disso falta implementar e auditar o adaptador remoto.
O contrato do núcleo real foi conferido na rodada 3. Esta entrega não fecha a Task 3.2 nem
autoriza carga federal. Nenhuma nova consulta de rede foi feita.

## D5, rodada 2 (2026-12-05)

A migração 019 tolera reaplicação da tabela e do índice com `IF NOT EXISTS`.
Consumidores que removem versões a partir da 010 sem apagar os objetos da 019
podem reaplicar as migrações preservando a fila e seus marcadores de captura.
Isso corrige a compatibilidade da migração, sem mudar critérios de admissão.

O bloqueador de enumeração permanece: não há nova decisão autorizando fonte ou
rota nem captura real de paginação. A correção da migração não fecha a Task 3.2.
O número XXXX fica para o supervisor, conforme instrução da task; o CHANGELOG
será consolidado pelo supervisor na release, sem edição neste worktree.

## D5, rodada 3 (2026-12-05)

O carregador consome o contrato da Task 3.1 visto em `origin/main` (`2c66db9`).
Objetos resolvidos são associados pela tripla exata espécie/número/ano a itens já
validados da listagem; número inteiro do JSON é convertido para a representação
decimal canônica do índice. Nenhuma data ou URN é derivada do núcleo. Campos
malformados recusam o lote antes da escrita. A prioridade continua sem conferir
identidade, texto, vigência ou captura.

Entradas `conferir: true` permanecem pendentes e não conferem prioridade de núcleo.
Isso inclui os registros reais CF (`numero: null`) e ADCT (`numero: "ADCT"`): não
são transformados em atos numerados nem em URNs fictícias. A resolução dessas
identidades continua necessária para alcançar a cobertura D10; não se declara
o núcleo completo pela exclusão das pendências. O teste usa o formato real,
incluindo ambas as pendências, e distingue mesmo número em ano ou espécie diferentes.

O bloqueador de enumeração continua aberto, inclusive sem a chave de barreira:
não há contrato remoto capturado. O teste dessa recusa caracteriza a pendência;
não constitui implementação nem validação de enumeração bem-sucedida.
