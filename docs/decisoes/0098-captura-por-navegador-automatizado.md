# 0098 - Captura por navegador automatizado honesto (lista fechada: Planalto e NPL)

Status: aprovada pelo titular em 30/11/2026 ("2 - ligar"), com a 0099; rota ligada no home do titular
depois da release que a contém. Proposta de 29/11 sobre a sonda T6-bis, concluída em 30/11 (três janelas).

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

T6-bis concluído em 30/11/2026: J1b, J2 e J3 com 300/300 no NPL e 300/300 no clássico, sem desafio (sonda em
`docs/auditoria/0098/`); pendência 28 passa a "T6 aprovado por rota de navegador". Restam: estabilidade do
encerramento do navegador no modo ativo e parecer independente sem bloqueador (PR #66); T1 a T5 do NPL antes de
qualquer uso do NPL como D2 ou D3.
