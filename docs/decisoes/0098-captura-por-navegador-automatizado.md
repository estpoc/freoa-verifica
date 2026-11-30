# 0098 - Captura por navegador automatizado honesto (lista fechada: Planalto e NPL)

Status: proposta do supervisor em 29/11/2026, sobre a sonda T6-bis aprovada pelo titular ("Aceito a proposta.
Execute."). A implementação (item 4) depende do merge do PR #53 (0089). As janelas J2 e J3 do T6-bis completam a
prova antes da ativação.

## Problema

A sonda de 29/11 (`docs/auditoria/0098/sonda-t6bis-2026-11-29.md`) mostrou que o firewall da Presidência derruba,
sem resposta HTTP, todo cliente que se identifica pelo User-Agent do transporte (`freoa-verifica/<versão> (+URL)`),
em www.planalto.gov.br, no clássico e no NPL. Desta rede, portanto, o conector `planalto` não captura nada; a última
captura do Planalto no home do titular é de 18/10/2026, e a cascata depende de normas.leg.br e da Câmara (0085).

O mesmo firewall deixa passar o navegador que se declara headless (`HeadlessChrome`), com `navigator.webdriver`
verdadeiro e com o nome do projeto no User-Agent: 200 de 200 respostas íntegras no NPL e 200 de 200 no clássico, em
duas execuções da mesma amostra, sem desafio (mais 100 de 100 com o UA nativo sem o nome do projeto). O `robots.txt` do NPL e do clássico autoriza robôs (`Allow: /`), salvo `.json`, `.jsonl` e o índice da busca.

## Juízo à luz da 0097

1. O navegador que se declara headless e nomeia o projeto não engana: diz que é motor automatizado e de quem é. O
   prefixo `Mozilla/5.0 ... HeadlessChrome/... Safari/...` é o UA nativo do motor, não o de um navegador comum.
   Nenhuma alínea da regra 3 é tocada.
2. Dar o mesmo UA ao cliente HTTP do transporte seria identidade falsa (alínea a): o cliente não é HeadlessChrome.
   Além de vedado, não funciona: o firewall entrega o desafio de JavaScript.
3. Nas 300 navegações houve um único documento por página, sem página intermediária. Se o firewall vier a entregar
   ao navegador um script de verificação, executá-lo não é resolver CAPTCHA nem contornar barreira: é o que todo
   navegador faz, e o firewall admite navegadores declaradamente headless. Barreira que exija gesto humano ou disfarce encerra
   a captura com `unavailable(motivo)` (regra 2) e remete à sessão assistida.
4. A troca de instrumento não é reação à recusa (alínea c): o modo de obtenção é declarado por fonte, na lista
   fechada, e nunca acionado como fallback depois de um reset.

## Decisão

1. **Lista fechada**: `www.planalto.gov.br/ccivil_03/`, `portaldalegislacao-classico.presidencia.gov.br/ccivil_03/`
   e `portaldalegislacao.presidencia.gov.br/ccivil_03/`. Entrar na lista exige: autorização a robôs no `robots.txt`
   ou ausência de arquivo sem vedação nos termos de uso; nenhuma barreira humana; prova de aceitação fonte a fonte
   (T6-bis, três janelas). www.planalto.gov.br não tem `robots.txt`; o host clássico da Presidência serve o mesmo
   acervo com autorização expressa e é o preferido quando o caminho existir nele.
2. **Identificação**: UA nativo do motor seguido de `freoa-verifica/<versão> (+URL)`, valor de fonte única em
   `identidade_http` (modo `navegador_identificado`); `navigator.webdriver` verdadeiro; nada que altere a impressão
   digital. Cabeçalhos determinísticos: `Accept-Language` fixo (o Brave embaralha o `q` por perfil); a versão do
   motor é registrada em cada recibo.
3. **Proveniência** `navegador_automatizado`, distinta de `sessao_assistida` e da captura HTTP. Os bytes são os da
   resposta de rede do documento principal (nunca o DOM renderizado), com a prova de origem da 0089 §2.4 (nada de
   cache, service worker, prefetch, pré-renderização, 304 ou 206). O script variável que o WAF injeta no Planalto
   segue a regra já fixada na 0089; o hash bruto muda a cada requisição.
4. **Implementação**: no `freoa_verifica.transport` (regra 4), reaproveitando o adaptador CDP e a matriz de validação
   da 0089, com dois acréscimos: o adaptador navega (`Page.navigate`, só neste modo e só para URL da lista) e o
   navegador roda headless em perfil efêmero isolado. Sem Playwright no pacote. Motor: Brave instalado (aprovado
   pela TI); Chrome e Edge seguem recusados pela verificação de política da 0089. Taxa: uma requisição a cada 2 s por
   host; respeito ao `robots.txt` lido na sessão; sem repetição automática com outra identificação.
5. **Escopo de prova**: para o Planalto clássico, a rota restabelece a fonte de primeira ordem. Para o NPL, destrava
   só o T6 do plano de testes: o NPL continua fonte derivada, e D1 a D3 dependem de T1 a T5.
6. **Comunicação** (titular): a SAJ e a Presidência recebem o relato de que o firewall derruba robôs identificados,
   ao contrário do que o `robots.txt` declara e do que pede a Lei 12.527/2011, art. 8º, § 3º, III. Se o UA do
   transporte for liberado, a captura HTTP volta a ser a rota padrão e esta fica como alternativa.

## Pendências

T6-bis J2 e J3; especificação de implementação para o Codex depois do merge do #53; matriz de testes da rota
(regressão da identificação, recusa de URL fora da lista, desafio humano vira `unavailable`, cabeçalhos
determinísticos, prova de origem); pendência 28 passa a "T6 aprovado por rota de navegador, condicionado a J2 e J3".
