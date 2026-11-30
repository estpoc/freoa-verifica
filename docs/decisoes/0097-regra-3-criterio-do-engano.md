# 0097 - Regra 3 pelo critério do engano; navegador automatizado honesto e Brave

Status: aprovada pelo titular em 29/11/2026 (conversa com o supervisor; origem: comentários de terceiro sobre o
Novo Portal da Legislação, NPL).

## Problema

A regra 3 vedava o instrumento ("não imitar navegador"; D3 do PLANO-1.4.0: "sem navegador furtivo"). Formulada assim,
ela alcança também o navegador automatizado que se declara robô, respeita `robots.txt` e taxa e não engana ninguém,
e deixa sem critério a pergunta que importa: a ferramenta dissimula o que é para obter o que lhe seria recusado?

O caso que expôs o defeito é o NPL. O `robots.txt` libera tudo, salvo `*.json`/`*.jsonl`; não há captcha; o WAF
recusa clientes HTTP sem navegador (sonda de 19/11/2026; pendência 28, aguarda a SAJ). A Lei 12.527/2011, art. 8º,
§ 3º, III, impõe aos sítios oficiais permitir acesso automatizado por sistemas externos em formato aberto e legível
por máquina. A contradição entre `robots.txt` e WAF é defeito do órgão, não vontade oponível à ferramenta. Daí não
se segue que o disfarce seja admitido: o desafio do WAF existe para separar robô de humano, e vencê-lo fingindo ser
humano é engano, além de expor o endereço da rede de onde a ferramenta opera.

## Decisão

1. **Nova redação da regra 3** (`AGENTS.md`): o critério passa a ser o engano, não o instrumento. É vedado:
   (a) declarar identidade falsa (User-Agent de navegador comum, perfil de usuário humano);
   (b) evadir impressão digital do cliente (plugins de furtividade; randomização de canvas, áudio ou WebGL;
   alteração de `navigator.webdriver`);
   (c) trocar IP, usar Tor, VPN ou proxy para ocultar a origem ou superar recusa;
   (d) resolver CAPTCHA, por OCR, serviço ou modelo;
   (e) acessar o que os termos de uso vedem expressamente ou o `robots.txt` exclua;
   (f) exceder a taxa declarada para a fonte;
   (g) ler cookies, senhas ou perfis do navegador pessoal.
2. **Navegador automatizado honesto** passa a ser admissível em tese: identifica-se pelo User-Agent do projeto (nome,
   versão, contato), sem nenhuma das condutas do item 1, com proveniência própria. Barreira que só cede a cliente
   disfarçado continua barreira: vale a sessão assistida ou o pedido ao órgão.
3. **Admissível em tese não é implementado.** Rota de captura por navegador automatizado exige: (i) prova empírica,
   fonte a fonte, de que a fonte a aceita sem disfarce (para o NPL, o T6-bis abaixo); (ii) decisão própria de
   implementação, com a requisição passando por `freoa_verifica.transport` (regra 4) e proveniência distinta de
   `sessao_assistida`. A sessão assistida da 0089 não muda: observação pura, sem Playwright nem outro automatizador.
4. **T6-bis (NPL).** Em home isolado, Chromium empacotado do Playwright (versão e hash registrados) ou Brave nas
   condições do item 5, UA do projeto, sem furtividade, 1 requisição a cada 2 s, 100 requisições em três janelas do
   dia, controle com o portal clássico no mesmo regime. Aceite: pelo menos 99% de respostas 200 com corpo íntegro e
   nenhum desafio vencido por disfarce. Se a fonte só responder ao cliente disfarçado, a pendência 28 continua com a
   SAJ. O T6-bis não altera as demais conclusões do plano do NPL: fonte derivada, D2 e D3 dependentes de T1 a T3,
   nenhum juízo de vigência por cópia fora da janela de 72 h.
5. **Brave.** Aprovado pela TI do escritório no notebook do titular e já escolhido pela 0089 (Chrome e Edge têm
   extensão forçada por política e a sessão não abre neles).
   - Na sessão assistida: continua o navegador padrão, nas condições da 0089.
   - Em automação: não é o instrumento padrão. Por padrão o Brave apresenta o mesmo UA do Chrome e randomiza a
     impressão digital (Shields, "farbling"), condutas (a) e (b); a janela Tor é conduta (c). Só é admissível com
     Shields desligados para o domínio, UA do projeto e sem janela Tor; a versão é registrada a cada execução, porque
     a atualização automática compromete a reprodutibilidade.
6. **Legislação municipal** (São Paulo e demais): mesmo critério, fonte a fonte, depois da leitura do `robots.txt` e
   dos termos de uso, sem presunção de liberação.

## O que não muda

Regras 1, 2, 4 e 5; a 0067 (sessão assistida) e a 0089 (especificação); o plano de testes do NPL; a política de TI
do escritório, que a ferramenta não contorna.
