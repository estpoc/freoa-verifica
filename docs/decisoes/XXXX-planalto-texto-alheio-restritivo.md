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
