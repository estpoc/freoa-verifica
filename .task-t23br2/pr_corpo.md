A rodada anterior podia atribuir transcrições e regulamentos ao ato hospedeiro,
confirmar a identidade de um inciso apesar de o trecho pertencer a parágrafo e
ignorar um work_id divergente quando a URN já havia resolvido a obra.

- Restaura integralmente as entregas de origin/main removidas fora da Task 2.3:
  restrições Planalto, orçamento, sinais/rodízio, versões, testes, fixture e decisões.
- Aplica a D4 da 0100 antes de persistir: identidade ambiguous, texto not_assessed,
  temporal unknown e candidatos do mesmo artigo quando só o parágrafo confere.
- Confronta URN e work_id simultâneos e completa os campos LexML em resolver_citacao
  e nos itens de verificar_texto, com cobertura Python, MCP e REST.
- Retifica o relatório anterior. Contrato congelado e CHANGELOG intactos.

Validação obrigatória: 555 passed (contrato, MCP, evidência e normalizador).
Bateria focada de restauração e regressões: 274 passed. Ruff: exit 0.
Consumidores: seleção principal com 10899 passed, 18 failed, 25 skipped e
43 xfailed; seleção adicional com 1378 passed e 23 failed.
Na reexecução dos consumidores malsucedidos, 26 passaram e 15 persistiram;
os mesmos 15 falham com service.py e verify.py de origin/main. São limites
de agendamento simulado no Windows e testes antigos da rota Planalto.
Não há declaração de suíte ampla verde. Contagens e evidências em relatorio.md.
