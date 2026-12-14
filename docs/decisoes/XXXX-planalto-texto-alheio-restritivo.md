# XXXX — Texto alterado e regulamento anexo: restrições no Planalto

Status: implementação da Task 3.8/N5 autorizada pelo plano 1.4.0 final;
numeração e integração pelo supervisor. Referência: PR #70 (fechado sem merge),
somente como especificação; nenhum código ou fixture daquele PR foi importado.

## Regra

O leitor do Planalto acrescenta `TEXTO_DE_ATO_ALTERADO` quando materializa como
dispositivo próprio texto citado, ou dispositivo posterior a anúncio de alteração
sem delimitação segura. Acrescenta `REGULAMENTO_ANEXO` quando materializa
dispositivos depois de cabeçalho de regulamento ou fecho do ato.

O cabeçalho de anexo (`ANEXO`, `ANEXO ÚNICO`, `ANEXO I`…, nu ou com complemento curto; nos títulos com complemento, o detector normaliza a abreviação de número e rejeita letras minúsculas latinas (a-z, à-ö, ø-ÿ)), fora de célula de tabela e depois de artigo do ato, tem o mesmo efeito (#102); `Artigo único` conta como início do corpo para os três gatilhos de `REGULAMENTO_ANEXO` (cabeçalho de anexo, `REGULAMENTO` e fecho do ato). O parser preserva a redação e os caminhos; quando a nova marca bloqueia a leitura, a fachada pode responder `unknown` com `texto: null`. Havendo `DUPLICATE_CURRENT`, o motivo principal na fachada pode passar a ser `REGULAMENTO_ANEXO`. `ANEXO (Revogado pela Lei nº 9)` chega ao detector como `ANEXO` (a nota é retirada antes) e marca: falso positivo restritivo e perda de cobertura aceitos.

As marcas têm `blocking_scope="provision"`: identidade, texto e tempo ficam
`unknown`, inclusive nos ancestrais e descendentes, pelos consumidores existentes.
Ambas entram no contrato de estrutura incompleta: a negativa de dispositivo ausente
fica suspensa no escopo atingido. Colisão de numeração não escolhe uma das redações.
Não se cria caminho, não se muda texto, não se remove marca nem se infere vigência.
O leitor HTML compartilhado só ativa essas restrições por opção do perfil Planalto.

Cinco fórmulas de anúncio (#101) também anunciam transcrição: `fica assim redigido`, `passa a ter as seguintes modificações`, `tem nova redação nos seguintes termos`, `passa a vigorar assim redigido` e `passa a vigorar na seguinte forma`, sempre com dois-pontos logo depois e, nas três que o admitem, com complemento opcional de referência a dispositivo ou ato (`os arts. 2º e 3º da Lei nº 8.112`). Três fórmulas admitem um complemento curto iniciado por referência a dispositivo ou ato; depois dessa referência, uma oração adicional pode ser aceita e gerar marca restritiva. As marcas são a união da leitura com o padrão original e da leitura com o padrão ampliado, de modo que a ampliação só acrescenta marcas. Limites conhecidos: texto próprio do ato que use uma dessas fórmulas seguida de incisos marca também os dispositivos seguintes até o fim do documento, como já ocorre com as fórmulas antigas. Regra larga para anúncios aninhados na leitura ampliada: enquanto houver anúncio externo ativo, qualquer nova ocorrência de fórmula de anúncio (antiga ou nova, com ou sem dois-pontos, dentro ou fora de aspas, em `<p>` ou em texto solto de `<blockquote>` de qualquer nível) torna a suspeita pegajosa: nunca mais é limpa no documento e todo dispositivo fora de citação dali em diante recebe `TEXTO_DE_ATO_ALTERADO`, inclusive os de vigência e revogação, mesmo que sejam texto próprio (marcar em excesso é aceito); a fachada não os confirma. O dois-pontos deixa de ser exigido nesse caso porque pode vir em outro parágrafo ou nível de recuo. O texto solto de recuo é lido por uma travessia em ordem documental que percorre cada `.text` e cada `.tail` exatamente uma vez, sem `itertext()` de subárvore: texto em linha contíguo (`b`, `i`, `u`, `font`, `span`, `a`, `sup`, `sub`, `strong`, `em` e afins) forma um trecho, `<br>` conta como espaço dentro do trecho, a cauda de comentário e de instrução de processamento (conteúdo ignorado) entra no trecho do pai, e `p`, `div`, `blockquote`, `li`, `table` e as demais tags o quebram; os `<p>` continuam sendo os blocos do parser e são pulados pela travessia. Cada trecho carrega o recuo mais interno e a profundidade, é lido na sua posição, antes dos `<p>` seguintes, só pela leitura ampliada, e pode abrir ou reforçar o anúncio; a evidência de fim de transcrição é registrada POR `<blockquote>`, em qualquer nível de aninhamento (estado por elemento, zerado ao entrar em cada um; a saída decide pelo recuo mais interno do último trecho lido), e só um `<p>` que seja início de dispositivo (`Art.`, `§`, parágrafo único, inciso, alínea, item) seguido de texto normativo a fornece, pela regra tipográfica do Planalto: depois de `Art. N`, `§ N` ou `Parágrafo único.` o texto normativo começa por letra maiúscula, e remissão em minúscula (`e seguintes`, `do art.`, `da Lei`) ou número solto (`p. 12`) não conta; inciso, alínea (`a)`) e item numerado exigem o separador próprio seguido de texto com ao menos uma letra (`III - ;` não conta). Elisão (sequência de pontos, reticências ou nota entre parênteses logo depois do rótulo, com ou sem texto depois) vale como dispositivo omitido; texto solto, rubrica (mesmo centralizada em `<p>`) e remissão isolada (`§ 1º do art. 2º`, `Art. 2º da Lei`, rótulo sem texto) nunca comprovam o fim da transcrição, seja qual for o tamanho do texto, e um recuo só com texto solto não herda o fechamento do recuo irmão anterior, nem sob um recuo externo comum. Os parágrafos também são lidos pela leitura ampliada com a mesma extração da travessia (`<br>` vira espaço, conteúdo de comentário ignorado e cauda mantida), sem mudar o texto materializado; o mesmo vale para os fragmentos de `<font>` órfã mesclados. Não vira marca própria e não altera texto nem caminhos. Limites restantes: é heurística, a garantia se restringe aos casos cobertos por teste, a leitura com o padrão original não recebe esse texto, e fórmula que atravesse quebra de bloco (`p`, `div`, `blockquote`) não é reconhecida como uma só. A máquina ampliada só acrescenta `TEXTO_DE_ATO_ALTERADO`; `REGULAMENTO_ANEXO` (#102) vem só da máquina original, que não lê texto solto de recuo. `PARSER_VERSION` 1.2.12 e `DERIVED_VERSION` 12 (de 11 para 12).

Aspas e `blockquote` delimitados preservam o tratamento anterior das transcrições;
disposições autônomas posteriores continuam sujeitas às mesmas guardas anteriores.
`blockquote` sozinho não prova transcrição (o Código Civil o usa para recuo),
nem aspas em rubrica abrem citação (`"Quorum" de Instalação` na Lei 6.404).
O anúncio deve indicar alteração normativa: a expressão contábil
"acrescido dos seguintes valores" não satisfaz esse sinal.
Notas já reconhecidas pelo leitor, como `(Produção de efeitos)`, são retiradas
somente da entrada da análise defensiva, para não parecerem transcrição inline.
Transcrição no mesmo bloco do anúncio ou continuação sem rótulo que o parser
agrega ao hospedeiro também restringe o dispositivo receptor.
Uma vez detectada transcrição indelimitada, a restrição persiste até o fim:
numeração consecutiva, `(NR)` posterior ou retorno ao N+1 não provam retomada.
Isso pode custar cobertura em atos alteradores ambíguos; não se adota a heurística
liberadora de retomada do PR #70. As disposições autônomas da fixture real da
Lei 10.303 não recebem as novas marcas. O fecho sozinho não marca o último
dispositivo: é necessário um novo artigo para caracterizar texto anexo.

## Limites e versão

São sinais defensivos, não prova de completude para toda grafia ou HTML possível.
Inciso sem separador (0095), correção de fecho/pena/rubrica, portal novo e recuperação
de texto ficam fora deste delta. Mantêm-se as guardas 0094 e a normalização 0096.

`PARSER_VERSION` passa de 1.2.6 a 1.2.8: o plano reserva 1.2.7 à Task 3.7 paralela.
`DERIVED_VERSION` passa de 8 a 9. A integração deve coordenar esses números com
outros deltas de parser e reconstruir derivados/snapshot pelo rito; nenhum acervo
do usuário foi aberto ou reprocessado nesta task.

Não existe decreto Planalto com regulamento anexo nas fixtures deste checkout.
Foi acrescentada fixture sintética rotulada, gerada por
`tests/gerar_t38_regulamento.py`, com tamanho e SHA-256 no manifesto.
O supervisor deverá capturar um exemplo real pelo instrumento oficial antes de
usar este resultado como evidência sobre aquele formato real.

## Verificação

`tests/test_t38_marcas_restritivas.py`: regressões na fachada, persistência das
marcas, negativa suspensa, colisão, transcrição delimitada e comparação das seis
fixtures reais do Planalto com a leitura compartilhada sem as restrições.
Essa comparação exige igualdade de texto, dispositivos e emendas, e preservação
das marcas antigas. Na medição final, nenhuma das seis fixtures recebe marca N5
nova. Testes dos consumidores e catraca registrados no relatório.

## Limites conhecidos

- A detecção é heurística sobre a estrutura do HTML do Planalto: só os casos cobertos pelos testes estão garantidos, e variantes de formatação não cobertas podem não marcar.
- Fórmula de anúncio partida entre blocos (`p`, `div`, `blockquote`) não é reconhecida como uma só.
- Na dúvida a marca em excesso é preferida à marca ausente: texto próprio da lei alteradora pode ser marcado.
- Depois de rótulo de artigo ou parágrafo, caput que comece por número, sigla ou aspas não é reconhecido como dispositivo; se for o único dispositivo do recuo, o artigo próprio seguinte pode ganhar marca (excesso).
- Remissão enumerada como `1. art. 5º da Lei nº 8` pode ser tomada como dispositivo (item numerado com letra) e fazer o artigo próprio seguinte perder a marca.
