# XXXX — Vigência tipada: mapeamentos da Task 5.1v

Data: 2026-12-10. Complementa a decisão 0100 §4, sem alterá-la, conforme a reescrita da task pelo Fable.

## Combinação pura

O reúne estados oficiais; D, derivados. Ambos excluem `nao_informada`.
Aplica-se a primeira linha satisfeita, sem depender de ordem ou repetição.

| Condição | Resultado | Aviso |
|---|---|---|
| revogada e vigente_segundo_a_fonte em O | conflitante | nenhum |
| revogada em O | revogada | divergencia_fonte_derivada se vigente_segundo_a_fonte em D |
| vigente_segundo_a_fonte em O | vigente_segundo_a_fonte | divergencia_fonte_derivada se revogada em D |
| revogada em D | revogada | revogacao_so_em_fonte_derivada |
| sem_revogacao_registrada em O | sem_revogacao_registrada | vigencia_declarada_so_em_fonte_derivada se vigente_segundo_a_fonte em D |
| D não vazio | nao_informada | evidencia_so_em_fonte_derivada |
| demais casos, inclusive vazio | nao_informada | nenhum |

Silêncio nunca conflita nem diverge. `Evidencia` é imutável e distingue fonte, oficialidade,
escopo e, opcionalmente, captura e detalhe.

## Fontes oficiais

`FONTES_OFICIAIS` contém exclusivamente `planalto`, `cvm_normas`, `bcb` e `camara_legin`.
BCB/CMN usam o mesmo conector `bcb`. Os três primeiros IDs são as rotas oficiais já
admitidas na main. A Câmara também tem predicado de admissão existente em origin/main
6182d44: `Verifica._revalidar_camara` autentica a captura, reconstrói e valida o conjunto
de descoberta, exige página da mesma obra, recurso original ou atualizado e vínculo
coincidente com o href capturado. Em `verify.verificar`, os perfis `camara_atualizado`
e `camara_original` usam `camara_il1`; identidade conferida e confronto textual efetivo
podem produzir `verified` (`TEXTO_OK`). Nenhum desses predicados é ampliado.

A fonte é a da captura efetivamente servida, consultada pelo `capture_id` no banco.
Autoridade da citação, URL e ficha cadastral acessória não substituem esse vínculo.
Qualquer outro ID, inclusive `normas_leg`, e fonte indeterminada são derivados.
O serviço só combina evidência da fonte servida; não pesquisa outras fontes.

## Mapeamentos S3 a S8

- S3: `revogado` vira `revogada`; `verified` e `vigente_na_fonte` viram
  `sem_revogacao_registrada`; todos os demais status, inclusive ausente ou desconhecido,
  viram `nao_informada`. `vigencia: null` também vira `nao_informada`.
- S4: não existe produtor de `vigente_segundo_a_fonte` no serviço da 1.4.0.
  `vigente_declarada` da CVM resulta da ausência de marca na página lida; no BCB,
  `Revogado=false` nega revogação, sem declarar positivamente vigência. Nenhum promove
  a tipada. O módulo puro suporta declaração positiva para futuro produtor com prova.
- S5: status bom acompanhado de `situacao.POSTERIOR` resulta em `nao_informada` e
  `revogacao_registrada_com_efeito_posterior`. Não se infere data de efeito da data do ato.
- S6: `sem_revogacao_registrada` com `situacao_obra` nulo, ausente ou `nao_aplicavel`
  recebe `situacao_da_obra_nao_examinada`. A main não expõe esse resumo em
  `verificar_citacao`; aplica-se ali a regra conservadora para resumo ausente,
  sem adicionar ou alterar campos antigos.
- S7: na abrangência integral, filho com `vigencia.status == revogado` acrescenta
  `subdispositivo_revogado` se a tipada do topo não for `revogada`.
- S8: depois de combinar, a trava 0100 §4.5 força `revogada` se o status final é
  `revogado` e o resultado não é `revogada` nem `conflitante`. Status final diferente
  de `verified`/`vigente_na_fonte` rebaixa qualquer resultado
  `vigente_segundo_a_fonte`/`sem_revogacao_registrada` para `nao_informada`.

`avisos_vigencia` é lista ordenada, sem repetição, presente somente se não vazia.
Os sete literais são os quatro da tabela e os três de S5, S6 e S7.

## Emissão e limites

O cálculo ocorre em `_final_da_fachada` na emissão externa, depois das guardas
históricas, decoradores e gravação dos recibos existentes, inclusive nas recusas
montadas por `_guardar`. Chamadas internas não recebem a projeção.
Em obtenção, a presença acompanha exatamente a chave `vigencia`; em verificação,
a chave `temporal`. Nada muda em valores antigos, recibos, `CONTRATO_VERSAO` ou banco.

A tipada não entra em `verificar_texto` (nem suas verificações aninhadas),
`resolver_citacao`, `historico_dispositivo`, buscas ou itens de `subdispositivos`.
Estes últimos mantêm o estado anterior e apenas podem motivar aviso no topo integral.

O cabeçalho do Planalto não é lido aqui. Dispositivo não riscado de obra integralmente
revogada pode continuar como `sem_revogacao_registrada`, acompanhado de
`situacao_da_obra_nao_examinada`; isso não autoriza afirmar vigência.
A futura 5.1b poderá adaptar evidência do cabeçalho para revogação, indício para
abstenção com aviso e exame sem achado para retirar o aviso. Depende de produtor
demonstrado; não se cria nem importa `vigencia_planalto.py` nesta task.
