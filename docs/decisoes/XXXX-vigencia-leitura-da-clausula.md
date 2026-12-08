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
2. Marcas do parser em três classes fechadas; código de issue fora delas abstém o documento inteiro.
   - De documento (abstêm onde estiverem): `TEXTO_DE_ATO_ALTERADO`, `REGULAMENTO_ANEXO`, `TRUNCATED`, qualquer issue com
     `blocking_scope == "document"`.
   - Localizadas: `VETO`, `IMPEDIMENTO_DESCENDENTE`, `DUPLICATE_CURRENT`, `MIXED_STRIKE`, `UNCERTAIN_CONTINUATION`, `ORPHAN_ANNOTATION`.
     Só impedem quando o `path` é o do dispositivo da cláusula, de um ascendente ou descendente, ou do dispositivo imediatamente
     anterior ou posterior (qualquer nível) ou de um ascendente deles; sem `path`, ou com `path` que não é de nenhum dispositivo,
     abstêm. Bloco editorial `uncertain` abstém se a posição dele encosta (folga de 2 posições) na faixa desses dispositivos, ou se
     falta posição.
   - Indiferente: só `ENCODING_FALLBACK` (o parser só diz "decodificado como cp1252/latin-1"; a gramática e o alfabeto fechado
     recusam texto corrompido).
   `amendments` (texto citado de outro ato que o parser separou) não impedem.
3. Path repetido abstém; artigos do corpo (`art<N>[-<LETRA>]`, `.caput`) em ordem estritamente crescente.
4. Exatamente um dispositivo candidato no corpo, um dos três últimos artigos do corpo, artigo inteiro ou `.caput` sem filhos com texto; os artigos depois dele (no máximo dois) não têm candidata a cláusula nem "vigor", "vigência" ou "efeito" no texto vigente
   (`artigo_posterior_trata_de_vigencia`); ele e
   cada ascendente têm uma só redação, vigente, sem anotação e com texto.
5. Texto cru inteiro por `fullmatch`: [rótulo "Art. N"] + sujeito (o próprio ato, por espécie) + "entra/entrará em vigor" + termo
   (data da publicação; N (extenso concordante) dias/meses/anos; data certa real) + cauda ausente ou exatamente
   ", revogadas as disposições em contrário". Alfabeto explícito: letras ASCII, vogais acentuadas e ç, dígitos ASCII, espaço, `.,()-` e `º`.

## Consequências

Resposta errada é pior que abstenção. Nas 27 capturas reais que geram documento só a LGPD original é lida; os motivos de cada uma
estão no PR. Códigos como `ORDER`, `REDACAO_VIVA_VAZIA`, `NOTA_NAO_RECONHECIDA`, `ALVO_NOTA_INCERTO` e `REVOGACAO_PARCIAL` não estão
em nenhuma classe e, por isso, abstêm o documento inteiro.
