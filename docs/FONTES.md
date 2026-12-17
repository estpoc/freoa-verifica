# Cobertura efetiva das fontes (1.2.0)

Estado do pacote e do snapshot 1.2.0 de 19/10/2026. Este documento descreve só o estado atual; o que mudou
em cada versão está no [CHANGELOG](../CHANGELOG.md) e as apurações anteriores em [docs/auditoria/](auditoria/).
Captura com hash prova a origem dos bytes; não implica vigência nem juízo jurídico.

## Acervo distribuído

Snapshot `freoa-verifica-snapshot-20261019-1.2.0.tar.gz` (617 MB; sha256
`926a6eb7fcf25ca4b7c8ec37f2804b1b9a32232fc67b3770ca05c2e4d2acc4e7`; `derived_version` 4), montado a partir do
snapshot 1.1.0 reprocessado com o código 1.2.0 e da semente TJDFT. Instalado em diretório novo: 826 obras,
35.419 decisões, 2.034 capturas no pacote, `vinculado: true`.

| Tribunal | Decisões | Recorte |
|---|---:|---|
| STJ | 32.668 | espelhos de 06/2024 a 08/2026 (Corte Especial, Segunda Seção, Terceira e Quarta Turmas) |
| TCU | 1.800 | acórdãos de 08/2026 a 10/2026 |
| STF | 799 | súmulas e súmulas vinculantes (temas de repercussão geral como metadados) |
| TJDFT | 112 | semente temática societária (API oficial) |
| CVM | 40 | Colegiado, 12/2023 a 09/2026 |

## Fonte a fonte

### Acesso assistido (0089; implementação ainda sem aceite integral)

**Rota adicional da 0098, desligada por padrão:** o Planalto pode declarar obtenção por Brave headless identificado
no home (`fv config --planalto-navegador ligado`). Não é fallback de erro HTTP. A lista fechada admite documentos
sob `/ccivil_03/` em `www.planalto.gov.br`, `portaldalegislacao-classico.presidencia.gov.br` e
`portaldalegislacao.presidencia.gov.br`. O último host (NPL) só admite captura avulsa, sem entrar no conector ou
ganhar qualificação de fonte. `robots.txt` da própria origem é obtido antes do documento pela mesma sessão;
ausência 404 não veda, enquanto desafio, veto ou prova incompleta encerram a obtenção. As capturas dessa rota
recebem modalidade e proveniência próprias (`navegador_automatizado`). Ensaio real bloqueado por ACL no sandbox;
ativação pelo titular, janelas J2/J3 e auditoria permanecem pendentes.

| Fonte | Público humano | Automático | Assistido |
|---|---|---|---|
| Planalto | Compilação pública sem autenticação, por declaração do perfil | Mantém a recusa identificada da 0048 | Perfil implementado; prova real e sessão manual pendentes |
| normas_leg | API pública, CC BY 4.0 declarada no JSON | Mantém portão e barreira da 0085; reabertura só por comando local confirmado | Perfil XHR A/B com vínculo UUID/URN; prova real e sessão manual pendentes |
| TJSP | Sem nova afirmação nesta trilha | Inalterado | Não habilitado; POST exige decisão própria |
| NPL/DOU | Sem nova afirmação nesta trilha | Permanecem barrados | Não habilitados |

`listar_fontes.fontes[].cobertura.acesso` e a cobertura dos snapshots separam os três
denominadores. Nenhuma captura assistida é somada à contagem automática. Declaração
de perfil não afirma sessão executada, `verified`, vigência ou aprovação da Porta L.
Ver [limites da entrega](auditoria/0089/implementacao-trilha-b.md).

| Fonte | O que entra e qual prova | Limite |
|---|---|---|
| Planalto | HTML oficial com hash; árvore de dispositivos sob sentinelas (ADCT com escopo próprio); redações e atos alteradores presentes na página; parse em processo isolado com limites. | História anterior só quando riscada na própria página; data do ato não é início de vigência (decisão 0002). **Sem atualização ao vivo na 1.3.0:** o Planalto encerra a conexão do cliente que se identifica (UA `freoa-verifica/<versão>`, sem exceção de navegador; decisão 0048), e o pedido ao vivo responde `unavailable(recusa_identificado_planalto)`, categoria `recusa_identificado`, vermelha na saúde das fontes. O acervo instalado continua atendendo consultas sem rede. |
| normas.leg.br (0085, 1.4.0a4 não publicada) | API pública do Congresso Nacional por URN (oito espécies federais). Captura sob demanda, `Current` preferido, senão `Original`; parse isolado, hash, URL, instante, versão, `legislationLegalValue` e licença na evidência. | **Rota `nao_apurada`, sem `verified`:** `unknown(rota_nao_qualificada)`, com texto e âncora disponíveis. `UnofficialLegalValue`; não substitui o DOU. Sem aritmética multivigente (`hasPart`). Validação desta implementação somente offline; capturas formais pelo instrumento pendentes de ambiente com rede. |
| Senado | JSON de identificação e datas de atos alteradores. | Metadados não substituem o texto normativo. |
| CVM normas | DOCX, PDF ou HTML oficial; página do ato capturada sempre (situação: revogação bloqueia vigência); PDF com estrutura inferida (decisão 0037). | Dispositivo junto a margem descartada fica `unknown`; redações antigas sem rasura ficam `ambiguous`. |
| BCB/CMN | JSON oficial; situação e data de efeito declarada da revogação (decisão 0035); parse em processo isolado. | Circulares cujo JSON só remete a outro endereço respondem `DOCUMENTO_SEM_ESTRUTURA`. |
| STJ espelhos | Recursos mensais do portal de dados abertos (Corte Especial, Segunda Seção, Terceira e Quarta Turmas); ementa com hash do recurso. Recursos recentes e capturas com mais de 30 dias são revalidados sem limpar checkpoint (decisão 0039). | Espelho comprova ementa, não inteiro teor. A coleção oficial de íntegras existe, mas a aquisição não está implementada. Fora do recorte: `nao_confirmado_no_acervo`. O portal não respondeu durante a montagem dos snapshots 1.1.0 e 1.2.0. |
| STJ precedentes qualificados | Código pronto (decisão 0036). | Não entraram no snapshot: o portal estava fora do ar. |
| STF | Súmulas e súmulas vinculantes com situação estruturada; temas de repercussão geral como metadados; decisões por processo quando há documento associado. | Busca textual livre sob WAF; tema identificado não prova julgamento capturado. Em 15, 16 e 17/12/2026 o portal respondeu HTTP 403 ao cliente identificado: a consulta ao vivo pode sair `unavailable(http_403)`, com `orientacao`; o acervo local não é afetado. |
| TJDFT | API pública oficial de jurisprudência (decisão 0041): busca ao vivo, número CNJ exato (decisão 0043) e semente temática societária. A resposta JSON inteira é a captura; cada decisão é vinculada ao registro por `uuid` e identificador. | A busca pede a íntegra (`retornaInteiroTeor`, decisão 0046). Acórdão e decisão individual só têm inteiro teor com o número do processo, parte dispositiva e fecho; senão ficam com a ementa e `obter_decisao` informa `motivo_integra`. O índice local anterior à 0046 mantém só a ementa até nova captura. Processos em segredo de justiça não aparecem. |
| TCU | Acórdãos do recorte instalado (sumário tratado como ementa). | Sem busca ao vivo; números fora do recorte não são achados. |
| CVM Colegiado | Decisões da semente, com processo, ata e item como identidades distintas. | Sem cobertura histórica. |
| TJSP | Consultas pontuais por número. | Formulário com CAPTCHA; não há contorno. |
| DataJud | Confirma processo público por número CNJ. | Não confirma julgamento nem traz texto. |

## Limites gerais

- O acervo é um recorte; não há garantia de completude histórica nem de atualização contínua.
- Ausência no acervo local nunca prova inexistência. Negativas usam a fonte oficial e declaram o escopo
  (`nao_encontrado_no_acervo` com `escopo: acervo_local`; `nao_encontrado_na_fonte` com a fonte consultada).
- Suporte de uma fonte a uma tese não é avaliado; não há acompanhamento sistemático de superação de precedentes.
- A classificação A–E descreve a espécie e o órgão; não garante aplicabilidade atual.
- Busca temática é lexical (FTS5 com bm25 ponderado, tesauro determinístico e ordenação por raridade do termo);
  não é busca semântica. A pertinência temática medida está no [comparativo](auditoria/comparativo-120/).
- STJ (SCON e consulta pública), STF e TJSP podem impor barreiras oficiais; não são contornadas. No STF, o 403 sem marcador de desafio sai `unavailable(http_403)`, `recusa_identificado`, com `orientacao` (decisão 0152); não há sessão assistida para o STF nesta versão.

## Indisponibilidade classificada (decisão 0045)

Toda indisponibilidade de fonte mantém o `motivo` e, quando há prova, traz `categoria` e
`evidencia_indisponibilidade` (`status`, `marcador`, `cabecalho`, `sha256`, `url` e, só no 401 do DataJud e no 403 do STF,
`orientacao`, texto fixo do conector que não é prova e não altera a categoria):

| categoria | prova | efeito no teste live |
|---|---|---|
| `ambiental_desafio` | assinatura de WAF/CAPTCHA no corpo ou cabeçalho de borda | xfail se há evidência |
| `fonte_fora` | 5xx, timeout, falha de conexão/TLS | xfail se há evidência |
| `recusa_identificado` | 401/403 sem assinatura | falha |
| `resposta_inesperada` | corpo vazio, 202 sem prova, formato não reconhecido | falha |
| `regressao` | exceção não prevista do próprio código | falha |

Sem prova não há categoria. Desafio e recusa continuam sem contorno.

### DataJud: chave pública (`FV_DATAJUD_KEY`)

O DataJud exige a chave pública do CNJ no cabeçalho `Authorization`. O conector traz uma chave embutida;
a variável de ambiente `FV_DATAJUD_KEY`, quando definida, a substitui. O CNJ pode trocar a chave: a vigente
está em <https://datajud-wiki.cnj.jus.br/api-publica/acesso/>. Se o DataJud responde 401, o estado é
indisponível (`http_401`, `recusa_identificado`) e a evidência traz `orientacao` com essa indicação. O texto
é o mesmo com ou sem a variável, a chave nunca aparece na saída e não há nova tentativa. A renovação
automática da chave fica para a 1.4.1 (decisão 0150).

## normas.leg.br: obtenção e atribuição (0085)

A consulta exige espécie, número e ano; Constituição usa `1988-10-05;1988`. Ausência só pelo corpo exato `{"urn": "<URN consultada>"}`. Identidade divergente, formato ou endereço inesperado são indisponibilidade, nunca zero. Binários só em HTTPS no host exato e na gramática UUID documentada; `/api/binario/` é reescrito para `/api/public/binario/`.

Todas as requisições usam o transporte comum e UA identificado. O portão reutiliza o avaliador RFC 9309 da Câmara com os mesmos tokens, política de 24 h, persistência em `<home>/normas_leg`, trava por host, intervalo `max(5 s, Crawl-delay)` e teto de 12 requisições por chamada. Não segue redirects nem repete internamente. 401/403/429/desafio ou robots proibindo bloqueiam até reabertura registrada; 5xx/timeout bloqueiam por uma hora. Não há fallback após barreira. A reabertura explícita em Python é `NormasLegConnector(home=...).portao().reabrir("<decisão>")`; descarta a política para exigir nova leitura de robots.

A evidência inclui: “Fonte: normas.leg.br (Congresso Nacional), licença CC BY 4.0; texto sem valor oficial”. A atribuição acompanha texto e recortes, inclusive após reabertura offline. A resposta da fonte declara a licença; esta implementação não afirma nova captura ao vivo neste ambiente.


### Coleta de cotejo maior-detalhe (tcol2)

`fv acervo cotejar --nucleo --json` coleta metadados pela mesma URL de
search, sob o NormasPortao identificado. A alternativa individual é
`fv acervo cotejar --obra lei 14195 2021 --json`; `--renovar` só se aplica
à obra individual e preserva as obtenções anteriores. O núcleo é retomável:
qualquer linha já guardada é pulada. O limite de 12 requisições inclui
robots; indisponibilidade encerra o lote com exit 2, sem fallback.

Bytes e recibos ficam em blobs e na tabela exclusiva `cotejo_normas`, sem
captura ou alteração do acervo. O status `ok` significa apenas identidade
conferida e hasPart legível com dispositivos; não é estado de verificação
nem afirma vigência. Ausência, hasPart vazio, identidade divergente e forma
inesperada são registrados separadamente. Falha de transporte/MIME/JSON não
é guardada como ausência. Nenhuma coleta real foi executada nesta task.
