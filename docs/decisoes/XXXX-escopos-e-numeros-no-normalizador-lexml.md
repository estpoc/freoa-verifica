# XXXX. Escopos e números no normalizador LexML

Complementa a 0088 §2.3 (Task 2.2, rodada 2).

## Decisão

1. **ADCT, anexo e suplemento não têm correspondência LexML verificada.** A 0088 §2.3.1 os
   deixa fora do domínio até haver regra oficial; a Task 2.2 exige cobri-los. Resolução: o
   módulo mantém, só como ID interno estendido, o prefixo `adct_`, `anexo-x_`, `suplemento-x_`
   (convenção própria, nunca apresentada como fragmento LexML). `urn_lexml` recusa
   (`ValueError`) caminho com escopo e `parse_urn_lexml`/`resolver_entrada` recusam fragmento
   de URN com escopo. Remover a recusa exige regra oficial conferida na fonte e nova decisão.
2. **Artigo único é só `art1u`** (caminho e ID). `artNu` com N diferente de 1 é inválido.
3. **Números positivos, sem zero à esquerda, só ASCII** em artigo, parágrafo, inciso, alínea
   e item.
4. **Número da obra na URN** segue gramática por espécie: dígitos sem zero à esquerda;
   `medida_provisoria` admite sufixo de reedição (`2200-2`). Fora disso, `urn_lexml` devolve
   `None` e `parse_urn_lexml` devolve `None`.

## Por quê

Recusa é preferível a obra ou dispositivo aparentemente resolvido por entrada inválida, e a
convenção interna não pode passar por interoperabilidade LexML.
