# XXXX - Critério de adoção da dupla leitura, fixado antes da medição

12/12/2026. Decisor: Fable, por delegação do titular, em resposta à issue #125.
Complementa a decisão da coleta por concordância. Não altera o critério de `verified`,
a 0085 §3, a 0097, a 0098 nem os pisos da Porta L.

## 1. Dados

- A Lei 6.404/1976 não tem `hasPart` no normas.leg.br (diagnóstico de 11/12/2026): o veto
  da 1.4.0 não a alcança.
- Primeira medição Planalto × Câmara na Lei 6.404 (issue #125; capturas de 17/10 e 05/11/2026):
  1.279 de 1.456 pares coincidentes (87,8%); no máximo 1.243 de 1.574 caminhos confirmáveis
  (79,0%). Preliminar: 19 dias entre as capturas.
- Nos arts. 75, 146 § 1º, 171 § 1º e 172, II, o leitor do Planalto entrega a redação não
  riscada da captura oficial; a compilação da Câmara traz outra forma. O HTML `Current` do
  normas.leg.br (captura de 11/12/2026) repete as quatro formas da Câmara: indício de
  derivação, coerente com a 0085 §2. Nada aqui afirma qual compilação está correta.

## 2. Decisão

1. Na 1.4.0 a única segunda leitura no produto é o `hasPart`, como veto. A leitura da
   Câmara é diagnóstico fora do produto, sobre fixtures, sem coleta nova.
2. Na 1.4.1, `hasPart` e Câmara são medidos em separado. O HTML `Current` do normas.leg.br
   não conta como leitura independente da Câmara.
3. A segunda leitura nunca sustenta `verified`. Na divergência nenhuma fonte prevalece.
4. Teto de abstenção: 5% por diploma do núcleo. Denominador: dispositivos-folha que o
   regime atual entregaria como confirmáveis (redação vigente não vazia, sem marca
   bloqueante no caminho, nos ancestrais ou nos descendentes). Numerador, no veto por
   divergência: os que têm par e divergem em texto ou estado. Numerador, na concordância
   obrigatória: todos os que não concordam (divergentes, sem par, não comparáveis).
5. Acima do teto, o degrau não é adotado no diploma: segue em diagnóstico, e as divergências
   vão para a fila de manutenção. O comparador e a normalização nunca são afrouxados.
6. A medição só vale com capturas das duas fontes a até 7 dias uma da outra; fora disso o
   diploma fica `nao_medido`.
7. Critério de adoção, todos exigidos:
   a. nenhum dispositivo passa de não confirmável a confirmável (tabela de monotonia);
   b. ao menos uma confirmação indevida real evitada no contrafactual: dispositivo em que o
      produto entregaria como `verified` texto diferente da redação não riscada nos bytes da
      captura do Planalto, e em que a regra se abstém, adjudicado pelo decisor contra os bytes;
   c. não contam para (b): defeito de citação, transporte, temporal ou processo; rodadas de
      auditoria; divergência em que o leitor do Planalto é fiel à captura;
   d. teto do item 4 respeitado no diploma;
   e. pisos da Porta L mantidos com a regra ligada;
   f. para a concordância obrigatória, decisão própria de equivalência entre fontes
      (0091 §3, item 2).
8. O veto por `hasPart` da 1.4.0 não tem chave de desligar. O relatório de concordância é
   lido contra o teto como informação; diploma acima volta ao decisor antes da Porta L.

## 3. Consequência

As quatro divergências da Lei 6.404 não são confirmação indevida: ficam cobertas por teste
de regressão e de recusa (`tests/test_125_lei6404_divergencias_camara.py`).
