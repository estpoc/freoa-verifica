# XXXX. Leitura da cláusula de vigência do próprio ato (Task L2.1)

## Decisão

`freoa_verifica/vigencia.py` expõe `ler_clausula(documento) -> Leitura(clausula, motivo)`. Recebe o `ParsedDocument` inteiro
que o parser produz e afirma UMA coisa: "o dispositivo X deste ato diz que o ato entra em vigor em <termo>".

## O que esta leitura NÃO afirma

- Não afirma que a cláusula é a única regra temporal do ato (exceções, vacatio por artigo, produção de efeitos em outro dispositivo
  continuam possíveis).
- Não calcula data, não consulta relógio, rede nem banco.
- Não substitui a leitura do ato: ausência de leitura é abstenção, não "sem cláusula".
- Não diz nada sobre o resto do texto (não há `limpo`, `nao_verificado`, `silencio` nem varredura por radicais).

## Regras (qualquer falha = abstenção com um motivo de conjunto fechado, `MOTIVOS`)

1. Entrada: `type(x) is ParsedDocument`, com todos os campos e listas no tipo exato; tetos de dispositivos (50.000), de listas, do path
   (200 caracteres, 12 segmentos) e do texto da cláusula (600 caracteres) conferidos antes de qualquer trabalho.
2. Nenhuma `Issue` fora do conjunto permitido `{VETO, IMPEDIMENTO_DESCENDENTE}` (única exceção medida nas capturas reais: dispositivos vetados
   da LGPD original; ainda assim a issue não pode apontar para o dispositivo da cláusula, ascendente ou descendente), nenhuma issue de
   escopo "document" (quarentena/truncamento) e nenhum bloco editorial `uncertain`. `TEXTO_DE_ATO_ALTERADO`, `REGULAMENTO_ANEXO`,
   `UNCERTAIN_CONTINUATION` e qualquer marca de truncamento ou quarentena nunca entram no conjunto.
3. Path repetido abstém; artigos do corpo (`art<N>[-<LETRA>]`, `.caput`) em ordem estritamente crescente.
4. Exatamente um dispositivo candidato no corpo, último ou penúltimo artigo, artigo inteiro ou `.caput` sem filhos com texto; ele e
   cada ascendente têm uma só redação, vigente, sem anotação e com texto.
5. Texto cru inteiro por `fullmatch`: [rótulo "Art. N"] + sujeito (o próprio ato, por espécie) + "entra/entrará em vigor" + termo
   (data da publicação; N (extenso concordante) dias/meses/anos; data certa real) + cauda ausente ou exatamente
   ", revogadas as disposições em contrário". Alfabeto explícito: letras ASCII, vogais acentuadas e ç, dígitos ASCII, espaço, `.,()-` e `º`.

## Consequências

Resposta errada é pior que abstenção: a maior parte das capturas reais (marcas do parser, cláusula fora das duas últimas posições)
passa a abster. Números medidos estão no PR.
