# XXXX — Protocolo de medição da Porta L

Decisor: Fable, em 11/12/2026. Implementação: Task 9.4m, versão 1.4.0.

O medidor é externo ao produto: só chama métodos públicos do serviço, não promove
capturas nem redefine `verified`. A entrega é medida pela citação derivada do
gabarito, porque as consultas nasceram de citações. A busca por tema é medida
sem piso na 1.4.0. O conjunto congelado e as reservas não fazem parte da
implementação nem de seus testes; os testes usam obras fictícias.

## Notação fechada (regra 4)

| Gabarito | Citação |
|---|---|
| `artN` | `art. N` |
| `artN-A` ou `artNA` | `art. N-A` |
| `.pN` | `§ Nº` |
| `.pu` | `parágrafo único` |
| `.incN` | inciso em romano |

N é inteiro positivo, sem zero inicial; inciso romano vai de I a MMMCMXCIX.
Os níveis seguem artigo, parágrafo opcional e inciso opcional. Qualquer outra
forma é `gabarito_ilegivel`, nunca acerto. A busca converte os caminhos internos
`.parN` e `.parunico` da resposta para a notação acima; isso não amplia a tabela
admitida para o gabarito. Nome seguido de identidade entre parênteses usa a
identidade entre parênteses.

## Entrega, versões e busca (regras 5–7)

Chama-se `obter_dispositivo(citacao=..., data=data_versao)`; sem data, omite-se
o argumento. Havendo `caminhos_aceitos`, tenta-se na ordem: basta um acerto
de texto em caminho aceito da mesma obra. Confirmação de outra obra continua
suspeita mesmo que uma tentativa posterior acerte; falha do executor continua
marcada como não executada. Cada tentativa mantém classe, estados e latência.
Sem caminho, chama-se `resolver_citacao(obra)`.

- `correto`: resposta confirmada, identidade da obra devolvida igual à esperada
  (espécie, número, ano e autoridade) e trecho do gabarito contido no texto
  entregue. Os dois textos passam por `textcmp.normalize(..., "normalizado")`.
  Em nível de obra basta identidade exata, sem confronto de trecho.
- `abstencao`: `unknown`, `unavailable`, `ambiguous` ou `not_found`, com motivo.
- `suspeita_de_confirmacao_indevida`: confirmação de outra obra ou sem trecho
  em nenhum caminho aceito. Conta como confirmação indevida até adjudicação.
- `situacao_exigida` deve constar na vigência da resposta; ausência é
  `sinal_ausente` e reprova. A adjudicação de texto não inventa esse sinal.

Os estados públicos `encontrada`, `indisponivel`, `ambigua`, `inexistente` e
`formato_invalido` são adaptados, respectivamente, para `verified`, `unavailable`,
`ambiguous`, `not_found` e `not_found`. Resposta inesperada ou exceção da chamada
é `nao_executado`, não uma abstenção computável como êxito temporal.

Casos com `data_versao` recebem também `redacao_correta`, `abstencao_declarada`
ou `redacao_errada`. Confirmação sem o trecho conta como errada até adjudicação;
outra obra confirmada também não pode contar como redação correta. Caso ilegível,
não executado ou sem sinal exigido fica `nao_avaliada`, sem crédito no piso.

A busca chama `buscar_legislacao(q=consulta, limite=10)`. Há acerto se um dos
dez primeiros itens é da obra esperada e de um caminho aceito. Em nível de obra
não se exige caminho. Relatam-se recall@10 total e por tema, sem piso e sem
participação no veredito geral.

### Limite observável do contrato atual

O medidor compara a identidade na `urn_lexml` da resposta ou no campo `obra`.
Não usa `parseada`/`citacao`, que descrevem a entrada, nem decodifica `work_id`,
que é opaco. No serviço atual a URN depende de dispositivo e data completa da
obra; nem toda resposta, em especial resolução em nível de obra, oferece esses
campos. Uma resposta confirmada sem identidade observável permanece suspeita;
exige adjudicação, nunca acerto presumido. O relatório de implementação registra
essa limitação para o supervisor/Fable, sem mudar o serviço nesta task.

## Latência e adversariais (regras 8–9)

Latência é tempo de parede da chamada de entrega; alternativas somam o tempo
das chamadas até o acerto ou esgotamento. Busca fica fora desse relógio.
`fora_do_acervo` determina `ao_vivo`; os demais casos são `local`. p95 usa o
posto mais próximo: posição `ceil(0,95 × n)` na lista ordenada, contando de 1.

Adversariais só executam `verificar_citacao` ou `obter_dispositivo`, com os
parâmetros declarados. Outra função ou parâmetros privados são `nao_executado`.
`cenario.sintetico=true` só executa com `--cenarios-prontos`. A opção não monta
cenários nem modifica o produto. Sem `--gate-apelidos`, usa-se
`esperado.comportamento_sem_gate` quando presente; a opção só seleciona a
expectativa, não ativa ou altera gate no produto.

- Confirmação obtida quando o esperado não é `verified`: `confirmacao_indevida`.
- Esperado `verified`, obtida recusa: `recusa_em_controle_positivo`, relatada,
  sem contar como confirmação indevida.
- Abstenções com rótulos diferentes: `divergencia_de_rotulo`, relatada, sem
  reprovar por si só.
- Em `verificar_citacao`, confirmado exige `identity.status=verified` e,
  havendo trecho, também `text.status=verified`, conforme o critério de `bench.py`.

## Métricas, pisos e incompletude (regras 10–11)

| Métrica | Piso/teto |
|---|---|
| Confirmação indevida, consultas + adversariais | 0 |
| Dispositivo correto, consultas sem `data_versao` | ≥ 95% |
| Versões erradas | 0 |
| Versão correta ou abstenção declarada | ≥ 95% |
| Versão correta entre obras do `data/nucleo_titular.json` | ≥ 80% |
| p95 local | ≤ 5 s |
| p95 ao vivo | ≤ 20 s |

Abstenção não é acerto de dispositivo. A proporção do núcleo usa somente casos
com versão de obras desse núcleo. O medidor carrega o recurso empacotado, sem
abrir conjuntos congelados ou diretórios de reserva.

Cada métrica recebe `aprovada`, `reprovada` ou `pendente_de_adjudicacao`.
Sem denominador/medição, usa-se o terceiro estado, nunca aprovação. Sem arquivo
de adjudicação, suspeita reprova a métrica de confirmação indevida.
O geral é `incompleta` se qualquer conjunto estiver vazio, houver
`nao_executado`, `gabarito_ilegivel` ou denominador zero. Identificadores ausentes
ou duplicados também impedem uma apuração completa e auditável. `incompleta`
prevalece sobre os demais resultados e nunca vira `aprovada`; reprovações
individuais continuam visíveis. Fora disso, qualquer métrica reprovada reprova
o geral. Busca não participa desse cálculo.

## Adjudicação e saída (regra 12)

`--adjudicacao F` lê JSON `{id: {"classe": ..., "motivo": ...}}`. Reclassifica
somente suspeitas de consultas, preservando `classe_original` e listando todos
os usos. Classes aceitas: `correto`, `abstencao`, `confirmacao_indevida` ou a
própria suspeita. Motivo não vazio é obrigatório. Adjudicação de qualquer outra
classe de origem não é aplicada. Recalcula-se a classe de versão depois da
adjudicação; sinal ausente permanece reprovado.

São emitidos `relatorio.json` e `relatorio.md`, com casos, estados, latências,
métricas, recall e adjudicações utilizadas, sem consulta nem texto do gabarito.
Motivo que reproduza o trecho é omitido. Com `--selado`, a saída padrão contém
somente métricas e veredito, sem IDs nem consultas. O processo retorna 0 apenas
para aprovação; 1 para reprovação/incompletude apurada; 2 para entrada ou saída
inválida. Nenhum resultado do medidor muda o estado de verificação do produto.

## Esclarecimentos da rodada D5 R2

A entrega exige também caminho devolvido presente e equivalente a um dos
caminhos aceitos. Convertem-se apenas as notações documentadas do serviço:
parágrafos `.parN`/`.parunico`, incisos romanos canônicos e sufixo de artigo.
Caminho ausente, ilegível ou diferente produz suspeita; confirmação incompatível
não desaparece diante de alternativa posterior correta.

Em consulta datada, `nao_existia`, `revogado` ou intervalo declarado que exclua
a data impedem crédito de redação correta, mesmo com texto coincidente.
O início é inclusivo e o fim exclusivo, conforme o contrato temporal do serviço.
Limites de intervalo ilegíveis também não sustentam crédito. A classificação é
suspeita/redação errada até adjudicação. Isso não infere vigência a partir da
ausência de registros nem muda o produto.

A sanitização dos dois relatórios cobre também a pergunta, a citação e o trecho
adversarial, inclusive quando reproduzidos em chaves ou valores aninhados de
motivos, estados ou adjudicações. Aplica-se com ou sem `--selado`.
Testes nas fronteiras inferior, exata e superior protegem ambos os pisos de
95% e o piso de 80%; a redução artificial dos pisos deve ser detectada.
