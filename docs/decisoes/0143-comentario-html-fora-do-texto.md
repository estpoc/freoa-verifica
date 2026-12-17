# 0143 — Comentário HTML fora do texto, com marca restritiva (#128)

Data: 2026-12-12. Origem: decisões do Fable nas tasks t128f e tt128af;
implementação t128b. Achado e sugestão: Estevão (estpoc), issue #128.

## Regra

`walk_text_parts` e `paragraph_plain_text_preserve_breaks` não leem `.text` de
nós com `tag` igual a `etree.Comment` ou `etree.ProcessingInstruction`.
As caudas continuam na ordem anterior; entidades e normalização de espaços
permanecem como antes. `Texto <!--c-->do artigo.` produz `Texto do artigo.`;
`Tex<!--c-->to` produz `Texto`.

Em todo perfil que usa `parse_html_devices`, cada bloco do laço principal é
examinado antes de qualquer saída antecipada, inclusive vazio ou fronteira.
Quando há texto mesclado, examina-se também a fonte irmã encontrada por
`_fonte_irma_seguinte`. O conteúdo é `node.text` para comentários e
`node.target + " " + node.text` para instruções, com espaços colapsados e aparados.

A lista fechada de inertes, por igualdade do conteúdo normalizado, é:

- vazio;
- `StartFragment`;
- `EndFragment`;
- correspondência integral a `^\[if\s[^\]<>]*\]$`;
- correspondência integral a `^\[endif\]$`;
- instrução cujo alvo é exatamente `xml:namespace`, com qualquer conteúdo.

Todo outro conteúdo gera `Issue("UNCERTAIN_CONTINUATION", caminho,
"comentario_html: " + conteudo[:120], blocking_scope="provision")`.
Os alvos são os contextos antes **e** depois do bloco: `last_device_path`,
ou, se vazio, `ali_path`, `inc_path`, `par_path`, `art_path`, nessa ordem.
Em modo citação antes ou depois, inclui-se `quote_host_path`.
Sem nenhum alvo, há um registro com `path=None` e `blocking_scope=None`, sem
bloqueio. Não se repete `(code, path, detail)` igual. Pendentes são descarregados
no início da próxima iteração e após o laço, antes do fechamento da citação.

O segundo degrau só acrescenta `Issue`: não muda redação, caminho, anotação,
cabeçalho ou bloco editorial. Não se refatora a detecção da #103.

## Reproduções anteriores

Reproduzidas na base local `d03e407` (parser 1.2.13), também descritas pelo
Fable para `b1a09e2`:

| Caso | Entrada resumida | Resultado anterior |
|---|---|---|
| 3 | art. 1º, comentário `CAPÍTULO I`, nota de revogação, art. 2º | título inventado; `ORPHAN_ANNOTATION`; art. 1º `verified/TEXTO_OK` |
| 5 | comentário `StartFragment` antes do rótulo do art. 2º | art. 2º ausente; seu texto `verified` no art. 1º |
| 6 | prazo visível de sessenta dias e comentário de trinta dias | trecho de trinta dias `verified` |
| 7 | `StartFragment` no meio de `(Revogado pela Lei nº 8, de 1990)` | nota não reconhecida; texto `verified` |
| 8 | art. 2º inteiro em comentário entre arts. 1º e 3º | art. 2º criado e `verified` |
| 9 | artigo sem ponto e continuação em comentário | continuação incorporada e trecho longo `verified` |

A leitura corrigida fecha essas confirmações. No caso 8, o art. 2º continua
respondendo `not_found/SEM_DISPOSITIVO`, com identidade
`DISPOSITIVO_INEXISTENTE`; não se altera esse contrato da fachada.

## Alcance e controle da #103

Planalto, inclusive captura por sessão assistida, BCB e PDF da CVM usam o leitor.
Câmara e normas.leg.br já ignoravam comentários. Conforme a contagem local
registrada na decisão anterior: 602 capturas do Planalto e 117 do BCB não tinham
comentário de conteúdo em bloco lido; a leitura das 602 foi idêntica. Esse é o
levantamento anterior, não uma nova consulta ao acervo nesta task.

Por decisão expressa do Fable, o parâmetro
`<!--c-->texto antes (exceto MEI)` no controle negativo da #103 passa a
`<!--StartFragment-->texto antes (exceto MEI)`. O controle prova que a regra
da #103 não dispara; `c` agora exige marca pela #128. O caso não inerte fica
na suíte nova com asserção mais forte: somente marcas `comentario_html`,
resultado idêntico com `_ressalva_entre_parenteses_solta` desligada, e fachada
`unknown/UNCERTAIN_CONTINUATION`. Retira-se apenas o `xfail` da reprodução #128.

## Versões e limites

`PARSER_VERSION` 1.2.14 e `DERIVED_VERSION` 14 invalidam derivados anteriores.
A paridade das fixtures compara o modelo inteiro com cópias das duas funções
antigas e o segundo degrau desligado; verifica também SHA-256 e ausência de marca.

Comentário fora de bloco lido não é examinado. `<script>` e `<style>` em bloco
e comentário sem fechamento ficam para issues próprias. O alvo anterior pode
ser um dispositivo vizinho: esse excesso de marca é aceito. A ausência de alvo
antes do primeiro dispositivo gera registro sem bloqueio, não confirmação de
conteúdo do comentário.

## Correção de portabilidade do PR #142

A libxml2 usada pelas wheels pode representar `<?...>` como instrução ou
como comentário HTML5. Nesse segundo caso, o tipo do nó já não permite
distinguir `<?xml:namespace ...>` de um comentário real parecido.
A instrução com alvo exato `xml:namespace`, já inerte por esta decisão,
é identificada lexicalmente no original e substituída por comentário vazio
antes da leitura pela libxml2. Comentários, atributos e conteúdo de
`script`/`style` não são reclassificados; os demais alvos continuam restritivos.
Não se amplia a lista de inertes nem se altera o portão de continuidade.
A correção integra a mesma versão 1.2.14/14 ainda em revisão no PR.

A regressão simula a conversão de PI em comentário na fronteira da lxml,
exercita toda a parametrização de fachada e mantém os resultados esperados.
Comentários reais com `?xml:namespace` ou com a instrução embutida continuam
produzindo `unknown/UNCERTAIN_CONTINUATION`.
