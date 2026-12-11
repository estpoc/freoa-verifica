# XXXX — Epígrafe própria; remissão nunca identifica

Data: 2026-12-05. Task 3.5a. Numeração pelo supervisor.

## Regra

R1. A epígrafe própria é o primeiro parágrafo ou linha não vazio depois de
saltar somente os cabeçalhos institucionais da lista fechada abaixo. A
normalização reduz espaços consecutivos. Na comparação integral dos cabeçalhos,
caixa e acentos são normalizados (incluindo extração ASCII de PDF); não autoriza procurar uma designação
em qualquer posição do documento.

R2. Espécie, autoridade quando houver e número começam na posição zero da
epígrafe, ou após prefixo editorial comprovado em captura real. Referência,
Assunto, Vide, parênteses e prosa antes da designação não são epígrafe.

R2 também vale na conversão da epígrafe em chave: a citação reconhecida pelo
extrator deve começar na posição zero. Aceitar a linha pela gramática não
autoriza aproveitar uma espécie interna. Assim, variantes como `DECRETO LEI`
e `DECRETO - LEI` são recusadas quando o extrator só reconhece `LEI`;
não se normaliza nem se atribui outra espécie ou autoridade por aproximação.
O mesmo vínculo vale para Planalto, CVM PDF, DOCX e HTML. As fontes
estruturadas e o tratamento específico de ofício-circular permanecem intactos.

R3. Primeira linha não reconhecida ou incompleta não tem identidade. Sem
número, ou sem data no Planalto, não se consulta linha posterior para substituir
ou completar a designação. O ano desconhecido não pode ser suprido pela remissão.

R4. Única continuação: primeira linha termina dentro da data em `DE <dia> DE`
e a linha imediatamente seguinte contém somente `<mês> DE <ano>` e ponto
opcional. Não se pula linha vazia nem se aceita outra designação ou prosa.

R5. Ano e data vêm somente da epígrafe. Campos estruturados do BCB, carimbo
do `cvm_html`, JSON do Senado e metadados de normas.leg permanecem como antes.

Rodada 3: os campos textuais `[tipo=...; numero=...; data=...;]` só são
metadados no perfil `bcb_json`, tanto para completar ano quanto para formar
uma chave. Nos demais perfis são conteúdo, sem autoridade para superar uma
epígrafe recusada. Na epígrafe de Planalto e CVM, o ano explícito após o
número deve ter quatro dígitos e concordar com o ano da data, se presente.
Ano abreviado, malformado ou conflitante produz recusa; a data não o corrige.
O tratamento específico de ofício-circular permanece inalterado.

R6. Identidade reconhecida divergente levanta `IdentityMismatch` pelo confronto
existente. Não reconhecida/incompleta devolve `None`. A chave solicitada não
serve de preenchimento. Na dúvida, recusa; nunca confirmação por silêncio.

## Listas fechadas e proveniência

Constante `_CABECALHOS_EPIGRAFE` em `identity.py`, comparada integralmente:

| Cabeçalho normalizado | Capturas reais em `tests/fixtures/FIXTURES.json` |
| --- | --- |
| Presidência da República Casa Civil Subchefia para Assuntos Jurídicos | `planalto_lei_10303_2001`, `planalto_lei_10406_2002`, `planalto_lei_6385_1976`, `planalto_lei_6404_1976` |
| Presidência da República Secretaria-Geral Subchefia para Assuntos Jurídicos | `planalto_lei_14195_2021`, `planalto_lei_14430_2022` |
| COMISSÃO DE VALORES MOBILIÁRIOS | `cvm_resol_044_consolid_docx`, `word/header1.xml` e `word/header2.xml`; também nos cabeçalhos dos DOCX 080, 160 e 175 |

`_PREFIXOS_EPIGRAFE` é a tupla vazia. Não há prefixo editorial anterior à
designação nas capturas reais disponíveis; `TEXTO INTEGRAL DA` não foi admitido
sem proveniência. Os quatro DOCX da CVM começam pela resolução. As cinco
fichas HTML têm a designação no título estruturado e conservam seu carimbo.
Não existe PDF real da CVM neste manifesto. O manifesto não tem campo de perfil:
o teste relaciona explicitamente captura, parser e chave esperada, sem extrair
o gabarito pelo código sob teste. Índices, feeds e páginas de desafio não são atos.

## Implementação e limites

`extract_title_ementa` usa a seleção estrita sobre os parágrafos e textos
anteriores fora de `p` (por exemplo `h1`, `div`, `span`); a extração
da ementa permanece separada. `declared_identity` usa o texto do `cvm_pdf`,
sem resgate pelo nome/título do arquivo. Planalto, DOCX e HTML são conferidos
no título produzido pelo parser; DOCX não conserva os parágrafos anteriores ao
corpo no `document.text`, e HTML usa o título estruturado. Alterar seus parsers
não pertence a esta task.

Os auxiliares de ofício-circular da r3 não foram alterados. A representação
pré-existente da Constituição por ano (decisão 0091) foi conservada, sem exigir
número de ato ou data completa. É uma compatibilidade explícita a ratificar
pelo Fable frente à formulação geral de R3; os testes existentes exigem isso.

Espécies/autoridades fora da gramática fechada, como portaria CVM/PTE e
comunicado, produzem recusa. Cabeçalhos desconhecidos e datas partidas fora de
R4 também recusam. Nenhuma dessas recusas autoriza ler uma remissão como título.

## Evidência

Matriz pública: 15 combinações CVM e 16 Planalto, duas reproduções literais
da auditoria r3, casos de prefixo indevido, incompletude e data partida.
Quinze capturas reais têm chaves manuais; nenhuma foi editada.
Restaurar em memória a seleção antiga da CVM causa 12 falhas na matriz CVM;
restaurar a seleção antiga de título HTML causa 3 falhas na matriz Planalto.
Os resultados integrais, comandos e limites constam do relatório da task.

Data pedida no caminho público (3.5b), propagação em `service.py` (3.5c),
contratos MCP/REST, transporte e vigência estão fora do incremento.

## Decisão do Fable (teto do D5), 2026-12-10

- Ratificada a Constituição identificada por ano, nos termos da decisão 0091.
- Ratificado o perfil `bcb_json` em `test_captured_number_symbols`.
- Limites conhecidos: `cvm_docx` (título escolhido por `_title_ementa`) e modelo
  persistido anterior à regra, tratados nas Tasks 3.5ay e 3.5az, respectivamente.
- Integração feita por cópia de `76153e8` sobre a `main` com #111 e #112,
  parser `1.2.10`. Mantido o identificador XXXX.

## Correcao D5, rodada 2, 2026-12-11

Mes nao reconhecido na data da epigrafe exige recusa de identidade, inclusive
quando o ano da designacao coincide com o da data. Nao se descarta a data para
aproveitar somente o ano apos a barra. A mesma recusa vale para oficios-circulares,
cujo confronto especifico nao pode recuperar uma identidade recusada.

Correcao do bloqueador da auditoria de `adc245c`, autorizada na task t35ax4r2.
Preserva a regra de epigrafe completa; nao amplia a gramatica nem a lista de meses.
A exigencia original de copia identica de `identity.py` cede neste delta a correcao
expressamente solicitada. Os dois arquivos de testes de identidade da r3 permanecem
intactos; as regressoes ficam no arquivo de integracao.


## Correção D5, rodada 3, 2026-12-11

O número da epígrafe deve ser reconhecido por inteiro. Pontos internos só
separam sequências de dígitos; pontos repetidos, pontos antes da barra do ano
e demais separadores malformados exigem recusa, sem aproveitar um prefixo.
Além da gramática, o confronto exige que a citação extraída cubra o número
inteiro e que sua chave corresponda a todos os dígitos desse número.

Correção do bloqueador da auditoria de `aa95585`, autorizada na task t35ax4r3.
A restrição original de cópia idêntica de `identity.py` cede neste delta à
correção expressamente solicitada. Preservados os perfis especiais, a
Constituição por ano, os ofícios e os dois arquivos de testes de identidade.
Regressões sintéticas em memória no arquivo de integração cobrem os quatro
perfis compartilhados, parsers Planalto/PDF, caminho público com artigo e
texto e controles de números inteiros e pontuados válidos. Nenhuma captura
real, gramática de citação ou lista de espécies foi alterada.
