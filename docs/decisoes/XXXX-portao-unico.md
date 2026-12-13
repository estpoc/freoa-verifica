# XXXX - Portão único de host, robots ausente e falha fechada

Status: decidida; item 3 implementado na task PU-1; itens 1 e 2 (extração) nas tasks PU-2 e PU-3.

Decisor: Fable (por delegação do titular).

## Problema

Três portões aplicam a mesma regra de segurança com código distinto: `camara_portao.Portao` (Câmara e Normas;
decisões 0080, 0081 e 0085), `stj_portao.StjPortao` (PR #100, subclasse com ganchos privados) e
`stf_portao.PortaoApi` (PR #98, implementação própria). A regra já diverge em quatro pontos: 404 do
`robots.txt`, exceção não classificada do transporte, pedido sem fim gravado e fuso do dia do teto.

## Decisão

1. **Portão único.** Haverá um só portão de host, `freoa_verifica/connectors/portao_host.py` (`PortaoHost`),
   parametrizado por `PoliticaDeHost` (imutável, declarada no módulo da fonte). A extração ocorre depois do merge
   dos PRs #100 e #98 e depois da tag `v1.4.0`, em duas etapas: PU-2 (Câmara, Normas e STJ, sem mudança de
   comportamento) e PU-3 (STF). `portao_robots.py`, previsto na Task 0.1 do plano da 1.5.0, não será criado.
   - Parâmetros da política: hosts e admissão de URL; método (GET; POST com conferência de corpo); intervalo
     mínimo e referência (início ou fim do pedido); trava de arquivo durante o pedido inteiro; teto diário e fuso
     do dia (`America/Sao_Paulo` por padrão; `UTC` no STF até a S-STF); tetos de sessão e de chamada; tabela de
     desfecho → alvo (recurso ou host) e prazo; reabertura do desfecho desconhecido (prazo ≥ 24 h, ou operador);
     pedido sem fim gravado (conta até o tempo-limite, ou bloqueia até o operador); rota ligada; ativação.
   - Invariantes que nenhuma política desliga: recusa antes da rede; robots lido, guardado com hash e decisivo
     antes de qualquer conteúdo; nenhum redirecionamento seguido e nenhuma repetição; 401, 403, 429 e desafio
     param o host até reabertura registrada; estado ilegível, chave duplicada ou relógio recuado recusam e nunca
     zeram contador; falha ao gravar proteção é falha local terminal; item 3 abaixo.
2. **Robots ausente.** Só resposta 200 com texto de robots interpretável autoriza conteúdo. 404, 410 e demais
   4xx no `robots.txt` são inconclusivos e param o host até a revalidação (1 h, dobrando até 24 h); 401, 403 e
   429 são recusa; 5xx e falha de rede nunca são permissão; 200 que não é robots é inconclusivo. O RFC 9309
   ([§2.3.1.3](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1.3), conferido em 11/12/2026)
   permite ("MAY") o acesso quando o robots está indisponível por 4xx; não o impõe. O projeto não usa
   essa permissão por padrão: ausência de robots não vira permissão por silêncio, e 404 em host público costuma
   vir de borda, SPA ou erro transitório. Exceção só por decisão numerada, por host, restrita a 404 e 410, com a
   captura do 404 guardada com hash como recibo de política (validade de 24 h) e base documental (termo de uso
   ou licença). Nenhuma fonte tem essa exceção hoje.
3. **Falha fechada.** Pedido entregue ao transporte que termina sem desfecho classificado (exceção que
   `map_transport_error` não reconhece, devolvida como `transporte_<Tipo>` sem categoria) para o host por estado
   persistente, entre escopos e processos: classe `desfecho_desconhecido`. Reabertura: 24 h na Câmara, nas
   Normas e no STJ; operador (`liberar_bloqueio`) no STF enquanto a rota não for qualificada. Falha classificada
   segue a tabela de cada fonte. Interrupção do operador não é sinal da fonte.

## Consequências

- Recusa em excesso admitida: um erro local raro dentro do transporte para o host por 24 h.
- `orcamento_planalto.py` (D12) fica fora; reavaliar depois da PU-3, com decisão própria.
- O robots de `jurisprudencia.stf.jus.br` serve HTML: inconclusivo. A rota do STF segue desligada até a decisão 0107.

## Testes

`tests/test_portao_falha_fechada.py` (PU-1); suítes 0080, 0081 e 0085 sem alteração de asserção, salvo as que
fixavam o bloqueio só do recurso para `transporte_*` sem categoria, listadas no relatório.
