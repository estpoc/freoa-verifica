# XXXX — Ressalva entre parênteses depois de dispositivo sem pontuação (#103)

Status: correção de parser 1.2.13; só restringe.

## Regra

Só no leitor do Planalto (`restricoes_planalto`; BCB e CVM ficam como antes). O parágrafo sem
rótulo que, depois de qualquer prefixo sem letra nem dígito (aspas, travessões, colchetes, marcadores, espaços: `“ ‘ « — [ •` e afins), COMEÇA por parêntese,
imediatamente seguinte ao dispositivo (nenhum outro bloco no meio) cujo texto vigente não termina em
pontuação final (`.`, `;`, `:`, `!`, `?`, com fecho de aspas ou parêntese depois dela), não pode ser
juntado com segurança a ele: pode ser ressalva que completa a frase (`(exceto os de pequeno porte).`).
O dispositivo recebe uma MARCA ADICIONAL: `UNCERTAIN_CONTINUATION` (escopo `provision`), seja qual for
o que vem depois do fechamento do parêntese (nada, pontuação, letra, dígito, texto), salvo se o
parágrafo for formado SÓ por notas editoriais válidas (retiradas as notas, nada sobra além de
pontuação ou aspas). Se sobra qualquer coisa, inclusive texto depois de nota reconhecida
(`(Incluído pela Lei nº 1, de 2020) de São Paulo`), marca. Marcar em excesso é aceito; nada é
juntado. A regra só observa o bloco (antes das heurísticas de título e de caixa alta, que o
descartariam sem marca, como em `“(EXCETO MEI)”`, `— (EXCETO MEI)` ou `[(EXCETO MEI)]`). A detecção usa o texto do parágrafo sem comentários HTML (`<!--StartFragment-->(EXCETO MEI)`); a redação servida não muda): o fluxo da leitura (blocos editoriais, associação
de anotações, incorporação de pontuação, redação, caminhos) fica idêntico ao anterior, sem
`continue` nem retorno antecipado.

## Efeito

- Redação armazenada, caminhos, anotações e blocos editoriais: idênticos ao fluxo anterior (a regra só acrescenta a marca).
- Texto servido: `verificar_citacao` devolve `unknown`; `obter_dispositivo` devolve `texto: null`
  para o dispositivo, ancestrais e descendentes, pelo escopo do bloqueio (`verify.py`).

## Limites

- Anotação reconhecida dentro do grupo (`(exceto MEI (Vide Lei nº 8))`) sai da análise; se sobra
  conteúdo normativo, o grupo é ressalva e marca.
- Bloco vazio (`&nbsp;`, `<br>`) entre o dispositivo e a ressalva não desfaz a adjacência;
  outro bloco com conteúdo (assinatura, por exemplo) desfaz.
- Limite conservador aceito (marca em excesso): `(dez)` ou `(CVM)` sozinhos no bloco adjacente
  depois de texto sem pontuação final também marcam, mesmo repetindo o número ou abreviando o nome.
- Depois de pontuação final, o parágrafo continua `editorial`, sem marca.
- Regra genérica de nota editorial (sem lista fechada de fórmulas): o conteúdo entre parênteses
  começa, depois de substantivo estrutural opcional (Artigo, Parágrafo, Inciso, Alínea, Item, Anexo,
  Capítulo, Seção, Título…), por termo editorial do Planalto (Incluído, Acrescido, Acrescentado,
  Redação, Renumerado, Revogado, Alterado, Vide, Vetado, Convertido, Transformado, Regulamento,
  Vigência, Produção de efeitos, Promulgação, Retificado, Suspenso, Declarado inconstitucional, NR)
  E traz referência identificável ao ato RESPONSÁVEL, ancorada ao termo: depois do termo (e de
  complemento estrutural curto, como `do parágrafo único` ou `do art. 5º`) a referência vem
  introduzida por `pela/pelo/pelas/pelos/por` ou, SÓ para `Vide`, `Regulamento`, `Vigência`, `Produção
  de efeitos` e `Promulgação`, imediatamente depois do termo. Exceção declarada: a forma real do
  Código Civil `(Incluído Lei nº 14.690, de 2023)` (`Incluído`/`Acrescido` + ato com número, sem `pela`).
  `(Incluída a taxa prevista na Lei nº 1, de 2020)` não é nota: a Lei está em outra posição.
  Referência é ato (tipo + indicador de número + número: Lei, Lei Complementar, Decreto, Decreto-Lei,
  Medida Provisória, Emenda Constitucional, Resolução, Portaria…; indicador `nº`, `n º`, `n.º`, `n°`,
  `no`, `n o`, `n.`) ou decisão (ADI/ADIN/ADC/ADPF/RE/REXT/Recurso Extraordinário/Súmula/Tema +
  número). O número não pode ser ordinal: `no 1º semestre` não é `Lei nº 1`. Dispensam referência, sozinhos:
  `VETADO`, `NR`, `Vigência` (inclusive `Vigência encerrada`), `Produção de efeitos`, `Regulamento`,
  `Revogado`, `Promulgação partes vetadas`, e as marcas `Nota…:`, `Obs.`, `Observação:`, `NB`.
  Palavra solta ou termo sem referência não basta: `(incluído o do vencimento)` (art. 132 do
  Código Civil), `(incluídos pelo contribuinte na declaração)`, `(vide anexo)`, `(Inciso incluído pelo
  contribuinte)` e `(observado o limite…)` são ressalva e marcam.
- Em bloco com vários grupos, cada nota válida é removida individualmente e se avalia o que sobra:
  sobrando qualquer coisa além de pontuação, é ressalva e marca. Pelo menos as 1.765 notas candidatas das seis capturas
  `planalto_*.html` são reconhecidas.
- Quando o bloco traz ressalva e nota completa (`(exceto …) (Vigência)`), a ressalva marca; todas as
  anotações do bloco (completas e truncadas, com `href`) continuam associadas ao dispositivo, como
  antes da regra.
- Nota truncada no mesmo bloco (`(exceto …) (Vide Lei nº 8, de 20`) continua associada ao dispositivo:
  `NOTA_EDITORIAL_TRUNCADA` e `UNCERTAIN_CONTINUATION` coexistem.
- Adjacência: só texto visível desfaz a adjacência entre o dispositivo e a ressalva. Bloco visualmente
  vazio (espaço, `&nbsp;`, `<br>`, comentário ou marcador de colagem, espaço de largura zero, BOM, hífen
  opcional) não a consome. Limites declarados: (i) qualquer bloco com caractere visível entre o
  dispositivo e a ressalva desfaz a adjacência, inclusive parágrafo tachado e assinatura; (ii) texto
  oculto por CSS (`display:none`) conta como visível; (iii) bloco de fronteira fora da árvore desfaz;
  (iv) o leitor da base lê o conteúdo de comentários HTML como texto (`walk_text_parts`): ele entra na
  redação servida e pode ser tomado por título ou rótulo (parágrafo só com `<!--CAPÍTULO I-->` encerra o
  dispositivo anterior, e a ressalva seguinte fica sem alvo). É defeito anterior da base, tratado na issue
  #128; esta regra não o corrige. O caso fica como `xfail` estrito
  (`test_paragrafo_so_com_comentario_tomado_por_titulo_issue_128`), para a correção aparecer sozinha.
  Limite (iv) corrigido pela [decisão XXXX da #128](XXXX-comentario-html-fora-do-texto.md), inclusive a retirada desse `xfail`.
- Não há inferência de vigência nem de caminho; nunca se acrescenta `verified`.

`DERIVED_VERSION` sobe para 13, porque a leitura de documentos já indexados muda (marca nova).
