# Como contribuir

1. Leia `AGENTS.md` (regras invariáveis) e `docs/ARQUITETURA.md`.
2. Abra uma issue descrevendo o problema ou a fonte nova antes de um pull request grande.
3. Todo pull request traz teste de regressão e mantém `pytest -q -m "not live"` verde.
4. Conector novo: declare cobertura, implemente `health` com positivo, negativo e documento e trate desafio como `unavailable`. Fixtures: veja o item 1 da lista abaixo; o manifesto `tests/fixtures/FIXTURES.json` e a regra 9 do `AGENTS.md` continuam valendo.
5. Inclua no pull request a frase `Li e concordo com o CLA.md`. O CLA permite manter a licença comercial alternativa descrita em `LICENCIAMENTO.md`.

## Lista de verificação antes de abrir PR

Para colaboradores externos. Este guia resume; as regras estão no `AGENTS.md` e nas decisões citadas, em `docs/decisoes/`. Em divergência, vale a decisão. "Guia" é a decisão `XXXX-guia-de-contribuicao-externa.md`. Condição de uma rota não se estende a outra.

1. **Entra código, não dado** (Guia, item 2; 0052, Decisão 1; `AGENTS.md`, regras 6 e 9).
   - [ ] Nada obtido pelo seu servidor, pela sua rede ou pelo seu acervo entra como captura, nem recortado sob o rótulo `sintetica`.
   - [ ] Suas fixtures são inventadas, categoria `sintetica`, com gerador e propósito, e constam de `tests/fixtures/FIXTURES.json`.
   - [ ] Se o PR precisa de captura real, peça no PR: o mantenedor a faz com `scripts/capturar_fixture.py`, pelo transporte do projeto.
   - [ ] Sem dados de cliente, consultas, credenciais ou corpus privado.

2. **Rede** (`AGENTS.md`, regra 4; Guia, item 3).
   - [ ] No fluxo automático, toda requisição passa por `freoa_verifica.transport`. Na sessão assistida, vale a leitura da 0089, §2.1: toda admissão de resposta como captura passa por `transport.capturar_assistida`; as requisições do navegador dedicado não passam pelo transporte.
   - [ ] Rota existente segue a sua decisão, sem alargar limites: Câmara, robots e ritmo na 0080, §§4 e 5; listagem do STJ, 0106, Decisão 2.
   - [ ] Rota nova tem portão próprio: robots consultado e guardado antes do conteúdo (ausente, ilegível ou inconclusivo fecha a obtenção); intervalo por host contado do fim do pedido anterior, nunca menor que o `Crawl-delay`; teto diário por host persistente entre processos, com valor fixado na decisão de qualificação.

3. **Falha fechada** (`AGENTS.md`, regras 2 e 3; Guia, itens 3 e 4).
   - [ ] Falha, desafio ou resposta inesperada viram `unavailable(motivo)`; nunca zero resultados, nunca vigência por silêncio.
   - [ ] Em rota nova, desafio de WAF, resposta ilegível, exceção inesperada e estado local ilegível bloqueiam o host. Em rota existente, o alcance do bloqueio é o da decisão da rota (Câmara: 0080, §6).
   - [ ] Sem identidade falsa, evasão de impressão digital, troca de origem para superar recusa nem resolução de CAPTCHA (0097, Decisão 1).
   - [ ] Navegador automatizado só com decisão própria e prova fonte a fonte (0097, Decisão 3); hoje, a lista fechada da 0098, Decisão 1.
   - [ ] `/api/` do portal de dados abertos do STJ é vetado; a recusa vem antes de rede e de cache (0106, Decisão 1).

4. **Rota nova nasce desligada** (Guia, item 3, alínea f).
   - [ ] A rota fica inativa até a decisão de qualificação.
   - [ ] O PR traz teste que falha se a rota for ligada sem o portão de robots.

5. **Testes** (Guia, item 5; 0064).
   - [ ] `pytest tests/test_garantias_estruturais.py -q -p no:cacheprovider` verde, mais os testes dirigidos da mudança. No Windows: `.venv\Scripts\python.exe -X utf8 -m pytest ...`.
   - [ ] Os testes do PR passam também com `--basetemp` apontado para um diretório dentro do checkout; a auditoria os roda assim.
   - [ ] Exceção nova às garantias estruturais exige justificativa escrita no próprio teste (0064) e, em PR externo, aceite prévio do mantenedor em issue.
   - [ ] CI (`scripts/ci_escopo.py`, `matriz_para`): em pull request rodam três combinações (Ubuntu com Python 3.11 e 3.14, Windows com 3.12); nos demais eventos, as oito (Ubuntu e Windows com Python 3.11 a 3.14). A matriz reduzida não prova as outras cinco.

6. **Tamanho e escopo** (Guia, itens 6 e 7; `AGENTS.md`, regra 8).
   - [ ] Cerca de 1.500 linhas alteradas por PR, testes incluídos; um assunto por PR. Acima disso, o mantenedor pode pedir a divisão antes de auditar; não é rejeição automática.
   - [ ] Mudança de regra vem com registro em `docs/decisoes/XXXX-<tema>.md`, com `XXXX` literal; o mantenedor numera no merge.

7. **Contrato** (Guia, item 8).
   - [ ] Sem mudança de contrato MCP/REST nem de `freoa_verifica/service.py` sem task ou issue correspondente, aceita pelo mantenedor.
