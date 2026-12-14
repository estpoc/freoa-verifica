# XXXX — Contribuição externa: o que o PR de colaborador traz e como é recebido

Estado: aceita (Fable, por delegação do titular, 11/12/2026).

## Contexto

O `CONTRIBUTING.md` tinha cinco itens. A task que pediu uma lista de verificação para colaboradores externos
listava exigências de dois tipos: as que já estão em decisão (0052, 0064, 0080, 0089, 0097, 0098, 0106) e as que só
existiam em instrução de task ou no desenho da 1.5.0, ainda não mesclado (item 10 da seção 12, "D-PROVENIENCIA"),
sem registro em `docs/decisoes/`. Três rodadas de auditoria barraram o guia por publicar regra sem decisão. Pela
regra 8 do `AGENTS.md`, o que faltava era este registro. O guia apenas o resume.

## Decisão

1. **Alcance.** Vale para pull request de colaborador externo: quem não é o mantenedor nem agente do projeto em
   task do orquestrador. Não altera rota existente nem decisão anterior; onde a decisão de uma rota dispuser de
   outro modo, prevalece a decisão da rota. Nenhum item afrouxa o `AGENTS.md`.
2. **Entra código, não dado.** Bytes obtidos pelo servidor, pela rede ou pelo acervo do colaborador não entram no
   repositório nem no acervo como captura, nem recortados sob o rótulo `sintetica`. Fixture de colaborador é
   inventada, categoria `sintetica`, com gerador e propósito (0052, Decisão 1). Captura real de que o PR precise é
   feita pelo mantenedor, com `scripts/capturar_fixture.py`, pelo transporte do projeto e a partir da origem do
   projeto, com proveniência no manifesto. No acervo, só entram bytes obtidos pelo transporte do projeto, com recibo.
3. **Rota nova de rede** (host ou prefixo de caminho ainda não admitido por decisão) proposta em PR externo:
   a. toda requisição passa por `freoa_verifica.transport` (regra 4) e por um portão próprio da rota;
   b. o `robots.txt` do host é consultado e guardado antes de qualquer conteúdo; robots ausente, ilegível ou
      inconclusivo fecha a obtenção, até que a decisão de qualificação da rota disponha de outro modo (a 0098,
      Decisão 1, é exemplo de decisão que dispôs, para a sua lista fechada);
   c. o intervalo por host conta do fim do pedido anterior e nunca é menor que o `Crawl-delay` declarado;
   d. há teto diário de pedidos por host, persistente entre processos do mesmo home; o valor é fixado na decisão de
      qualificação da rota, e este registro não fixa número algum;
   e. falha fechada: desafio de WAF, resposta ilegível, exceção inesperada e estado local ilegível bloqueiam o host
      e viram `unavailable(motivo)` (regra 2), nunca zero resultados; a decisão de qualificação pode graduar o
      alcance do bloqueio, como fez a 0080, §6, para a Câmara; sem ela, vale o bloqueio do host;
   f. a rota nasce desligada e assim fica até a decisão de qualificação; o PR traz teste que falha se a rota for
      ligada sem o portão de robots.
4. **Vedações já decididas**, que o guia repete sem alterar: o critério do engano (0097, Decisão 1); navegador
   automatizado só com decisão própria e prova fonte a fonte (0097, Decisão 3), hoje a lista fechada da 0098,
   Decisão 1; sessão assistida com a leitura da regra 4 dada pela 0089, §2.1; `/api/` do portal de dados abertos
   do STJ vetado, com recusa antes de rede e de cache (0106, Decisão 1).
5. **Testes.** O PR externo roda `tests/test_garantias_estruturais.py` e os testes dirigidos da mudança. Os testes
   do PR passam também com `--basetemp` apontado para um diretório dentro do checkout, que é como a auditoria os
   roda. A 0064 continua admitindo exceção nova às garantias com justificativa escrita no próprio teste; em PR
   externo, essa exceção depende de aceite prévio do mantenedor, em issue.
6. **Tamanho.** Cerca de 1.500 linhas alteradas por PR, testes incluídos, e um assunto por PR. É critério de
   revisão, não rejeição automática: acima disso, o mantenedor pode pedir a divisão antes de auditar.
7. **Decisão nova em PR externo.** Arquivo `docs/decisoes/XXXX-<tema>.md`, com `XXXX` literal no nome e no texto;
   o número é atribuído pelo mantenedor no merge.
8. **Contrato.** PR externo não altera o contrato MCP/REST nem `freoa_verifica/service.py` sem task ou issue
   correspondente, aceita pelo mantenedor. Mudança de regra continua exigindo registro próprio (regra 8).
9. **Fora deste registro.** Os orçamentos de STJ e STF previstos para a 1.5.0 dependem de registro próprio antes da
   execução; nada aqui os fixa, e o guia não os cita.

## Consequências

- `CONTRIBUTING.md`: o item 4 deixa de pedir ao colaborador que grave fixtures reais e remete ao item 1 da lista
  nova; o manifesto `tests/fixtures/FIXTURES.json` continua a fonte de verdade da proveniência (0052).
- Nenhum código muda; nenhum teste é acrescentado, removido ou alterado.
- Reversível: sim.
