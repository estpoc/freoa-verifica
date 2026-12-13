# XXXX - Escopo final da 1.4.0

Status: decidida em 11/12/2026. Decisor: Fable, por delegação do titular.

1. Ficam para a 1.4.1, sem mudança da decisão 0100, que as mantém previstas: obter_estrutura,
   listar_alteracoes, obter_remissoes e o bloco resolucao em buscar_legislacao (Tasks 5.2 a 5.5).
   A Porta L não as usa: as adversariais chamam verificar_citacao e obter_dispositivo, e a entrega é
   medida por obter_dispositivo e resolver_citacao.
2. A Task 5.6 está cumprida pela Task 2.3 (regra D4 em verificar_citacao).
3. A cobertura da Task 3.6 sai por `fv acervo cobertura`; a chave em listar_fontes fica para a 1.4.1.
   A divergência com a fonte derivada segue a decisão da coleta por concordância.
4. A quarentena da D14 (Task 4.2) fica para a 1.4.1. Na 1.4.0 a renovação promove a recaptura que passa
   na trava de identidade; a semana da D2 não exige fluxo de quarentena.
5. D10 revista: o núcleo de 50 diplomas, completo e com histórico, é condição da Porta L. O piso de 60%
   da carga (2) só se mede sobre universo enumerado por rota autorizada. Enquanto não houver rota, a
   cobertura da carga (2) é indisponível, nunca 0/0 nem 100%, e o diploma fora do núcleo é servido por
   captura ao vivo com a mesma trava; falha dá unavailable.
6. Só a carga consulta o orçamento da D12 na 1.4.0. Renovação e captura sob demanda passam a consultá-lo
   na 1.4.1.
7. Ficam também para a 1.4.1: Task 5.7 (apelidos nas fachadas; o opt-in segue desligado), Task 6.3
   (gabarito cruzado da CVM) e a leitura de BOM UTF-16 no transporte, se a carga do núcleo a exigir.
8. Nada aqui autoriza verified sem captura oficial conferida nem trata ausência de registro como vigência.
