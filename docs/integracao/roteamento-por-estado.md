# Roteamento por estado

Texto-fonte da seção de legislação da skill `freoa-source-verification` do plugin Freoa. A cópia para o plugin, o validador de skills e a release do plugin cabem ao supervisor (Task 9.2).

## Ordem das fontes

Legislação federal, normas da CVM e normas do BCB/CMN vão ao freoa-verifica antes de qualquer outra fonte. Só depois, e só quando o freoa-verifica não verificar, outra fonte pode ser consultada (ver "Conduta por estado").

## Ferramenta por forma do pedido

| Pedido | Ferramenta |
|---|---|
| Lei e artigo | `obter_dispositivo` |
| Citação a conferir, com ou sem trecho | `verificar_citacao` |
| Texto com várias citações | `verificar_texto` |
| Citação solta ou obra a identificar | `resolver_citacao` |
| Tema aberto | `buscar_legislacao`, depois `obter_dispositivo` |
| Redação em data | `obter_dispositivo` com `data`, e `historico_dispositivo` |
| Norma da CVM | `buscar_normas_cvm` |
| Norma do BCB ou CMN | `buscar_normas_bcb` |
| Prova | `obter_evidencia` |
| Cobertura e saúde | `listar_fontes` |

Busca produz candidatos, nunca prova. Só `verificar_citacao` com status `verified` autoriza dizer que a citação foi verificada.

## Estrutura, alterações e remissões

Na 1.4.0 não há ferramenta própria para estrutura de diploma, lista de alterações ou remissões. Use `obter_dispositivo` artigo a artigo e `historico_dispositivo`. Não infira estrutura, alteração ou remissão de memória. As ferramentas obter_estrutura, listar_alteracoes e obter_remissoes não existem na 1.4.0 (previstas para a 1.4.1): não as chame nem as ofereça.

## Conduta por estado

- `verified`: cite com a URL oficial e o `capture_id` da captura.
- `unknown`: o freoa-verifica não decidiu. Outra fonte pode ser consultada, rotulada como não verificada e nunca promovida a verificada (D15).
- `unavailable`: a fonte ou a captura falhou; isso não é ausência da norma. Outra fonte pode ser consultada, rotulada como não verificada e nunca promovida a verificada (D15).
- `ambiguous`: pergunte ao usuário ou liste as leituras possíveis; não escolha por conta própria.
- `not_found`: diga "não achado nesta base". Nunca conclua que a norma ou o dispositivo não existe.

## Vigência

`sem_revogacao_registrada` nunca é relatada como vigente: ausência de registro de revogação não é vigência. Diga que não há revogação registrada na base e que a vigência não foi atestada.

Quando `resolucao_presumida` for `true`, diga expressamente que o inciso foi lido como do caput.

## Fonte subsidiária não verificada

O Jusratio é fonte subsidiária não verificada (decisão 0086), até a decisão 0101 da Task 9.6. Todo conteúdo vindo do Jusratio é rotulado como não verificado e nunca é citado como verificado.
