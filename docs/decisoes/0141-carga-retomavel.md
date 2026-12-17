# 0141 — Carga retomável e cobertura do índice federal

Data: 2026-12-12. Task 3.4c2, base r3. Numeração reservada ao supervisor.

## Alcance

A carga consome exclusivamente `indice_federal.proximos`, preservando sua ordem.
`nucleo` compreende prioridade 0; `leis`, prioridades 1 a 4. `demais` é erro
de formato: decretos são sob demanda (D-ING), desvio expresso do plano original.
Captura não produz `verified` nem determina vigência.

## Orçamento e interrupção

Uma permissão e um registro por diploma tentado. O orçamento mede diplomas,
aproximação declarada, e não cada requisição que o serviço eventualmente faça.
O intervalo por host continua pertencendo ao transporte. A espera da permissão
é cumprida antes da captura. Retomada local não consome orçamento de rede.
Exceções inesperadas propagam depois do registro de erro; nunca viram retenção.

A tabela fechada de indisponibilidade reconhece os códigos HTTP do transporte
e os desafios conhecidos. 403, 429 e desafio registram abertura do disjuntor;
ausência do navegador interrompe a carga. Código desconhecido registra erro e
interrompe como `fonte_indisponivel`. Não se extrai um 404 de mensagem composta.
404 e 410 explícitos são ausência declarada e não contam como erro da fonte.

`Orcamento` exige caminho e não estabelece nome de arquivo no código desta base.
O novo comando usa `<home>/orcamento_planalto.json`; esse é um desvio da premissa
da task de que já existia uma convenção de caminho.

## Retenções e retomada

Migração aditiva 020: `carga_retencao(urn, motivo, data, tentativas)`.
Identidade divergente, resultado ambíguo, falta de rota, ausência 404/410 e
resultado sem captura admissível retêm o item sem marcá-lo. A nova tentativa
só ocorre após sete dias; tentativas acumulam. Indisponibilidade fora dos
motivos de retenção da tabela fechada interrompe a carga.

Antes de consumir orçamento, a carga procura capturas locais já confirmadas.
Confere origem Planalto, vínculo com a obra, identidade declarada no modelo,
hash do blob, recibo de navegador quando aplicável e condição canônica.
Capturas candidatas ao vivo, em quarentena ou rebaixadas não são aproveitadas.
O índice só recebe `capture_id` e instante após commit, com atualização
condicionada a `capture_id IS NULL`. Retenção é eliminada ao marcar a captura.
A carga exige a conexão do serviço sem transação pendente; não confirma
transações alheias nem marca captura que o serviço ainda não confirmou.

## Cobertura

O denominador do núcleo é o arquivo `nucleo_titular.json`, inclusive entradas
pendentes de identificação; não é a quantidade de prioridade 0. Somente marcas
com captura admissível contam no numerador. A ausência de itens 1 a 4 produz
`carga2.status=indisponivel`, motivo `universo_nao_enumerado`; não há 0/0.
`--ate` exige `leis` e fração finita no intervalo (0, 1]. Sem universo, interrompe.
O relatório distingue retidos de pendentes; ambos impedem saída 0, salvo meta
`--ate` atingida. `cobertura` é consulta e sai com 0 quando emitida com sucesso.

## Pré-voo e integração — decisão do Fable de 12/12/2026

Base real: `origin/main` (`2fb279f722024172b73a271ee38b251222894adb`)
mais o patch de `efa6340`, aplicado sem conflito e sem escrita em `.git`.

Somente leitura interrompe com `interrompido="offline"`, `motivo="offline"`
antes da retomada local, sem escrita. Nos demais serviços, a retomada local
precede o pré-voo. Só havendo item a tentar, antes da primeira permissão,
a carga consulta o modo offline e depois `exigir_planalto_0098(svc.home)` (3.4d2).
Offline interrompe com o mesmo motivo; política recusada interrompe como
`fonte_indisponivel`, com o motivo da política. Nenhum dos dois consome ou
registra orçamento, espera, retém ou marca o item da tentativa. Fase completa
não consulta política nem orçamento. A barreira dentro de `_capturar` permanece.

Desvio de interface: o modo offline só está disponível em `svc._offline()`;
o acesso foi concentrado na função `_offline` de carga.py. O atributo privado
`svc._read_only` distingue a proibição de escrita antes da retomada local.
A captura de obra inteira continua concentrada em `_capturar`, pois não há
API pública correspondente nesta base.

A tabela fechada inclui `IDENTIDADE_NAO_DECLARADA`: retém com motivo
`identidade_nao_declarada`, registra status 200 sem erro de fonte, não marca
o item e segue a fila. Motivo desconhecido continua interrompendo.
`None` após pré-voo aprovado continua retenção `sem_rota`.

A Task 3.4d2 liga a carga ao portão privado da 3.4d1: configuração 0098
válida e ligada no home abre a rota, com `fonte="planalto", rota_0098=True`.
Configuração ausente, desligada ou inválida interrompe antes do orçamento
com `fonte_indisponivel` e exit 2. Serviço e política não mudam nesta ligação.
Os testes de captura usam dublês, sem rede e com home temporário; não provam
disponibilidade da rota real nem representam aprovação D5.
