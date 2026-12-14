# XXXX — Referência interna de verificar_citacao fora da assinatura pública

Data: 2026-12-11. Origem: issue #76, decisão do Fable.

## Regra

1. `Verifica.verificar_citacao` tem só `citacao, trecho, data, modo, proposicao`. `_path` e `_cite` saem da assinatura pública.
2. O corpo (com a conversão de URN) passa a `_verificar_citacao_com_referencia`. O método público delega a ele.
3. O privado recusa com `ValueError` a referência que não seja a da própria entrada: `_cite.raw` diferente de `citacao`, `_path` diferente de `_cite.path`, ou `_path` sem `_cite`.
4. Nenhum caminho de dados muda: resolução, trava, comparação e recibo ficam como estavam.
5. `verificar_texto` continua chamando `self.verificar_citacao`, a fachada guardada (conversão de `SourceAmbiguous` em verificação ambígua com recibo, contadores, política de registro). A referência da citação extraída viaja por `_REFERENCIA_DE_TEXTO` (contextvar privado do módulo): só `verificar_texto` a define, em torno da chamada; o público a lê uma vez, zera e a entrega ao privado, que a confere com a entrada.

## Porquê

Pela API pública era possível entregar uma citação e a referência extraída de outra obra, e obter `identity: verified` com a evidência de uma e a citação de outra. A referência passa a existir só dentro de `verificar_texto`, que a extrai da própria entrada.

A primeira versão (chamada direta ao privado) contornava a fachada guardada: ambiguidade deixava de virar resultado por citação e os testes que interceptam `verificar_citacao` na instância deixavam de alcançar `verificar_texto`. O contextvar mantém a fachada no caminho e a referência fora da assinatura.

## Efeito em testes

Nenhum teste existente muda. Os de interceptação de `verificar_citacao` seguem alcançando `verificar_texto`.
