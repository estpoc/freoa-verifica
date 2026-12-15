# XXXX - Coleta por concordância: o cotejo com o `hasPart` do normas.leg.br veta, nunca confirma

11/12/2026. Decisor: Fable, por delegação do titular, que aprovou a proposta de 11/12/2026
sujeita a esta avaliação. Altera o desenho da 1.4.0 final (§5.2, último item) e a Task 3.6
do plano (parte de divergência). Usa a questão aberta 2 da 0085 (§5) só para cotejo.
Não altera a 0085 §3, a 0097, a 0098, o critério de `verified` (regra 1) nem os pisos da Porta L.

## 1. Dados

- Diagnóstico 1 (117 auditorias D5): 91 bloqueadores de confirmação indevida, 39 deles (43%)
  no parser do Planalto e no de citação. A causa mais frequente de rodada bloqueada é teste
  ou processo (28 de 92), não o parser (16). Classificação de modelo, sem revisão cruzada.
- Diagnóstico 2 (núcleo de 50): 49 diplomas encontrados no normas.leg.br; texto por
  dispositivo com identificador (`hasPart`) em 15; bloco HTML sem identificador em 34;
  3 só com `Original`; ADCT sem URN. Em 5 diplomas cotejados, 96,6% dos dispositivos
  comparáveis idênticos (85,8% a 100% por diploma); 25 com estado oposto. O HTML `Current`
  e o `hasPart` da mesma norma divergem entre si (82,5% a 98,3%).
- DOU: `www.in.gov.br` recusa o cliente identificado (04/11 e 19/11/2026); dados abertos
  publicados 5 a 8 semanas depois do mês.

## 2. Decisão

1. O `verified` de dispositivo de legislação federal continua a exigir captura do Planalto,
   hash, trava de identidade e confronto. Nada nesta decisão cria caminho novo para `verified`.
2. O `maior-detalhe` do normas.leg.br é capturado pelo transporte, com recibo, e guardado
   como cotejo da obra. O `hasPart` é lido por código que não compartilha segmentação com o
   parser do Planalto; o caminho do dispositivo vem do identificador dado pela fonte.
3. Veto: texto divergente entre a redação vigente do Planalto e a do `hasPart` dá `unknown`
   com motivo `divergencia_entre_fontes`, com os dois textos e as duas evidências. Estado
   oposto (vigente × revogado) dá dimensão temporal `unknown` com motivo
   `estado_divergente_entre_fontes`. Nenhuma das fontes prevalece.
4. A concordância nunca eleva estado. Cotejo ausente ou não comparável não recusa e fica
   rotulado no recibo.
5. Normalização fechada: só os modos existentes de `textcmp.normalize`. Diferença de
   pontuação é divergência. Transformação nova exige decisão.
6. Independência: a de leitura é garantida por construção (item 2). A editorial não está
   provada; o recibo traz `independencia_editorial: "nao_provada"` e nenhuma saída afirma
   confirmação por fontes independentes. Não se cria estado `provavel`. A resposta do Senado
   muda só esse rótulo e o alcance da 1.4.1.
7. O texto do cotejo nunca é servido como texto do dispositivo: aparece só como evidência
   de divergência, com a atribuição da 0085 §3.5.
8. A verificação não faz rede para cotejar: lê o cotejo guardado.
9. Nenhum modelo generativo julga divergência no caminho de execução (regra 7).
10. Não há opção, variável ou configuração que desligue o veto.

## 3. Rejeitado ou adiado

- Concordância obrigatória para confirmar: adiada à 1.4.1, a decidir com o relatório de
  concordância do núcleo inteiro. Hoje recusaria 34 de 49 diplomas do núcleo.
- Cotejo pelo HTML `Current` e de versões históricas: 1.4.1, com segmentador e medição próprios.
- DOU como gatilho, árbitro ou terceira via: rejeitado enquanto durar a barreira; sem contorno.
- Acervo central assinado: adotado em princípio para a 1.4.1, com quarentena no publicador.
- D5 restrito ao comparador: rejeitado; o alcance do D5 não diminui.

## 4. Consequências

- Recusa a mais onde as compilações divergem, inclusive por emenda recente ainda não
  refletida numa delas e por nota editorial residual no `hasPart`.
- Porta L: veto conta como abstenção. Se o piso de 95% ficar em risco, volta ao Fable.
- Normas sem `hasPart`, as leis alteradoras da C1 (10.303, 11.638), o Decreto 11.129/2022
  e o ADCT seguem só pelo Planalto, com `concordancia: ausente`.

## 5. Escopo implementado e limites desta entrega

O módulo puro implementa N1–N10; a integração do veto no serviço fica para as
trilhas dependentes. Nenhum estado de verificação é atribuído aqui.

- A leitura aceita objeto ou lista em `hasPart` e `workExample`, conforme as
  capturas. Confere a URN de cada nó e a identidade de cada versão, inclusive
  descartada, antes de selecionar. Versões datadas usam `URN@data!fragmento`.
- Artigo e caput conservam os caminhos distintos de `lexml_para_caminho`.
  Item e escopos de anexo são excluídos explicitamente, embora o conversor
  geral os suporte. Identificadores de blocos de alteração não são truncados.
- A tabela de rótulos exige número/letra e delimitador exatos: `Art. 1º `,
  `Art. 10. `, `Art. 853-A. `, `§ 1º `, `§ 10-A. `, `Parágrafo único. `,
  `IV - ` e `b) `. Outras grafias permanecem. Só um lado perde um prefixo.
- N5 prevalece sobre a matriz sugerida: no código existente, `literal` já
  colapsa espaços; `normalizado` não normaliza ordinais. Não se compõe o modo
  `camara_il1` com outro modo. Ordinal diferente permanece divergência.
- HTML e notas editoriais permanecem no texto. Não há remoção de tags,
  decodificação de entidades, limpeza editorial nem normalização adicional.
- Lista vazia ou ausência de versões produz `nao_comparavel/sem_versoes`;
  não constitui evidência de revogação. Nenhuma versão ativa em lista não
  vazia produz `revogado`, conforme N3. Tipos inesperados produzem ValueError.
- Nas capturas desta entrega, os artigos 38–40 da Lei 14.195 têm nós sem texto;
  o cotejo desses caminhos resulta `nao_comparavel/vazio`. Não se remapeia
  o caput para obter a divergência de estado observada no diagnóstico anterior.

A numeração XXXX e as divergências entre a matriz sugerida e os contratos
existentes ficam registradas para o Fable e o supervisor; nenhum arquivo
proibido foi alterado para acomodá-las.

## Coleta e guarda (tcol2)

A migração 021 cria `cotejo_normas`, separada de `capture` e das tabelas do
acervo. Cada obtenção guarda espécie, número textual, ano, URNs pedida e da
fonte, status, sha256, URLs, instante em UTC e o recibo integral da resposta
sem o corpo; os bytes intactos ficam em `store.blobs`. Só há INSERT.
`ultimo_ok` relê e autentica o blob da última linha ok por instante, com
microssegundos preservados, e desempate pelo id. Blob ausente ou adulterado
levanta erro, sem recorrer silenciosamente a uma linha anterior.

Os status são fechados por CHECK: `ok`, `sem_haspart`, `ausente_na_fonte`,
`identidade_divergente` e `resposta_inesperada`. Ausência exige exatamente
`{"urn": <pedida>}`. A identidade segue a conferência de search, inclusive
tripla, data válida e regra da Constituição. Só depois se lê hasPart;
ValueError/TypeError nessa leitura dão resposta_inesperada. Transporte,
portão, MIME, corpo não JSON e JSON não objeto levantam Unavailable e não
geram linha. Não se interpreta mensagem de exceção para classificar.

`fv acervo cotejar --nucleo` ou `--obra ESPECIE NUMERO ANO` usa uma guarda
para o lote e uma obtenção pelo NormasPortao por obra. Não muda tetos,
intervalo, robots, comportamento dos métodos existentes nem seus caches.
O teto é de 12 requisições por execução, incluindo robots quando necessário.
Qualquer indisponibilidade, inclusive teto, encerra o lote: a obra não ganha
linha, as seguintes ficam nao_tentado e o resumo inclui rótulo, motivo e
classificacao(), com exit 2. Retomar pula qualquer identidade já guardada,
mesmo se seu status não era ok. Uma recusa persistida continua exigindo a
reabertura própria do portão; o coletor não a faz automaticamente.

O núcleo inteiro passa pela validação de indice_federal antes de efeitos.
Entradas conferir, CF/ADCT, URNs legadas e identidades repetidas ficam
fora_do_cotejo. `--renovar` só é admitido com --obra e acrescenta uma linha;
com --nucleo é erro de uso sem rede. O JSON traz status, contagens dos cinco
status, pulado, fora_do_cotejo, nao_tentado e indisponibilidade. Sem
indisponibilidade, exclusões ou status novos não ok dão parcial (exit 2);
execução completa dá ok (exit 0). Linhas puladas não são reclassificadas.

Não há integração com service/verify, captura de texto, selo ou índice.
A coleta ao vivo e a integração do veto pertencem a outras tasks.


## Veto na verificação (tcol3b)

Decisão do Fable, N1–N15, fechamento à prova de falha, sem rede.

1. Alcance: dispositivo federal cujo texto vem de captura do Planalto.
   normas_leg permanece unknown/rota_nao_qualificada; CVM, BCB e jurisprudência
   ficam fora. Só a última captura ok guardada é relida e autenticada. Outros
   status são ausência. Falha local produz nao_comparavel/cotejo_indisponivel
   e rebaixa conclusões de texto e tempo; nunca recorre à captura anterior.
2. texto_p é a redação efetivamente confrontada ou servida. e_estr é vigente
   para dispositivo inequívoco com texto não vazio, revogado quando assim
   marcado na captura, e nenhum nos demais casos. e_apur é vigente ou
   revogado quando a dimensão temporal é conclusiva, pelo mapeamento da r3.
3. Candidatos: P e, em nível de artigo (sem ponto), P.caput, quando existentes
   na leitura. O mapeamento fica em verify.py; concordancia.py não muda.
   Com e_estr vigente, cotejar(candidato, vigente, texto_p, leitura) compara
   texto independentemente da dimensão temporal; diverge_texto veta texto.
   Em separado, cotejar usa e_apur ou, na sua ausência, e_estr; diverge_estado
   veta tempo. Os dois vetos podem coexistir.
4. Todo dispositivo cujo texto sustenta conclusão entra. Se a confrontação
   usar descendentes, estes também precisam de cotejo. Na integral, cada
   filho é cotejado. Filho incluído com veto textual, cotejo_indisponivel ou
   cotejo_nao_executado rebaixa o pai encontrada para unknown, com
   divergencia_entre_fontes ou o motivo de falha correspondente. O recibo
   do pai lista subdispositivos_com_veto.
5. Aplicação depois de identidade, quarentena, bloqueios, situação e D4.
   Texto: unknown/divergencia_entre_fontes. Tempo:
   unknown/estado_divergente_entre_fontes, sem afirmar vigência ou revogação.
   Vigência tipada, avisos e agregados são calculados depois do veto.
   Evidências conservam os dois textos, hashes, datas e atribuição da 0085 §3.5.
6. Rede de segurança: texto ainda conclusivo, candidato vigente com texto
   não vazio e recibo diferente de concorda resultam em
   unknown/cotejo_nao_executado, exceto na exclusão histórica abaixo.
7. Texto é comparável se e somente se a redação que sustenta a conclusão
   é o mesmo objeto da redação vigente da captura, qualquer que seja data
   ou versao. Redação histórica ou original distinta é
   nao_comparavel/versao_historica_fora_do_cotejo, sem veto e fora da rede de
   segurança. Data explícita exclui apenas a comparação de estado.
   Ausência de redação selecionada ou seleção ambígua não prova essa exceção;
   o rótulo publicacao_original, sozinho, não dispensa a rede de segurança.
8. Monotonia por complemento: recusas unknown, ambiguous, unavailable,
   not_found, not_assessed e equivalentes da obtenção (ambigua, indisponivel,
   inexistente, nao_encontrada, formato_invalido e requer_conferencia) conservam status e motivo.
   Todo outro status é rebaixado na dimensão vetada. Concordância, ausência
   e não comparabilidade não alteram dimensões, salvo a rede de segurança
   e a falha local expressamente previstas.
9. Toda resposta de dispositivo no alcance contém concordancia. Campos
   anteriores são preservados; acrescentam-se vetos (texto e/ou temporal),
   caminhos_cotejados ({caminho, estado, motivo}),
   candidato_vigente_com_texto (guarda N9) e, na integral,
   subdispositivos_com_veto. Precedência: diverge_texto, diverge_estado,
   concorda se alguma comparação concordou sem veto, nao_comparavel, ausente.
   independencia_editorial permanece nao_provada; nenhuma confirmação por
   fontes independentes é afirmada.
10. Texto do cotejo só aparece em evidencias; nunca ocupa campo de texto do
    dispositivo. Não existe opção, ambiente ou configuração que desligue ou
    atenue o veto. Cobertura: verify.verificar, verificar_citacao,
    verificar_texto, obter_dispositivo (individual e integral), MCP, REST e CLI.
