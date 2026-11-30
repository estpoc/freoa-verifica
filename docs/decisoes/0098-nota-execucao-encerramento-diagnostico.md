# 0098 — Encerramento ativo e diagnóstico CDP (rodada 3)

30/11/2026. Registro do Desenvolvedor, por instrução expressa do supervisor
sobre `5588753`. Não constitui aprovação do marco nem altera o observador passivo,
a porta do transporte ou o critério de `verified`.

## Encerramento

O caminho ativo conserva o lançamento suspenso, a associação ao Job antes da
retomada, `KILL_ON_JOB_CLOSE` e a ausência de permissões de breakaway da 0089.
Termina o Job, confere o retorno e mantém seu handle aberto enquanto consulta
`JobObjectBasicAccountingInformation`. Só confirma saída se `ActiveProcesses=0`
e o principal terminou, no prazo de 15 segundos. Isso inclui filhos sem
`--user-data-dir` e independe da consulta CIM de toda a máquina. Falta do Job,
falha de término/consulta ou processo ainda ativo recusam o resultado; o handle
é fechado também no erro, conservando a contenção de emergência.

Essa é a aplicação ao headless da garantia de encerramento da 0089. O caminho
visível e a nota do sexto ensaio da 0089 continuam usando sua confirmação CIM.
O log fornecido comprova o vencimento da confirmação anterior, mas não distingue
processo remanescente de demora da enumeração. A substituição fornece uma prova
direta da árvore contida, sem presumir qual dessas causas ocorreu no ensaio.

## Limpeza pendente

A §2.7(2) da 0089 prevê isolamento da sobra e recuperação na próxima inicialização.
Por autorização expressa desta rodada, só no modo ativo, uma falha de remoção
depois da prova de Job vazio não invalida bytes já admitidos. O diretório permanece
sob staging protegido; mantêm-se confinamento, 20 tentativas, intervalos de 100 ms
e marca `.limpeza-pendente`. O recibo recebe `avisos=["LIMPEZA_ASSISTIDA_PENDENTE"]`
e o terminal informa a sobra. A recuperação prévia continua obrigatória e bloqueia
nova sessão se não conseguir limpá-la. Sem prova de saída não se apaga o perfil
nem se entrega captura. Uma captura recusada continua recusada mesmo com falha
de remoção. Não há exceção para processo vivo.

## Cabeçalhos e diagnóstico

Não se mesclam metadados Fetch e ExtraInfo. Mantêm-se confronto de hash dos
pares, ExtraInfo obrigatório, gramática estrita e recusa de Content-Type ausente
ou duplicado. Um único `text/html` sem charset é admitido quando há prova da
interpretação pelo mecanismo existente. A rodada acrescenta regressões de
caixa, cookies repetidos, texto bruto divergente do mapa, evento ExtraInfo
repetido e ExtraInfo ausente; elas não demonstram a causa do ensaio real.

`FV_0098_DIAGNOSTICO_CDP=1` habilita JSONL por sessão no home declarado, portanto
sob o basetemp quando o teste real passa `home=tmp_path`. O arquivo fica fora do
perfil descartado, com nome `sessao-0089-<id>-cdp.jsonl`. Sem a variável não há
arquivo. O diagnóstico registra até 10.000 eventos do documento principal,
incluindo o robots, com etapa `robots`/`documento`, nome de evento, IDs
pseudonimizados pelo mesmo SHA-256 truncado, status/protocolo admitidos e
contagens por nome em `headers`, `responseHeaders`, `response.headers`,
`headersText` e `headersInterpretados`. Este último é o resultado da gramática
estrita do texto bruto, permitindo conferir a contagem que chega à porta.
O campo `sequencia` conserva a ordem de chegada. Até 128 projeções sanitizadas
de eventos ainda não correlacionados ficam reservadas no orçamento da sessão;
as do pedido principal são emitidas quando seu requestId aparece, inclusive
ExtraInfo anterior ao pedido. As de subrecursos são descartadas ao encerrar.
Nomes desconhecidos viram `outros`; não há valores, URLs, corpo, query,
Authorization, cookies, linha de comando ou perfil pessoal no arquivo.

Fontes técnicas primárias consultadas em 30/11/2026:

- [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects):
  associação de filhos e limites de breakaway.
- [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject):
  término dos processos e Jobs filhos, retorno da chamada.
- [JOBOBJECT_BASIC_ACCOUNTING_INFORMATION](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_accounting_information):
  estrutura e `ActiveProcesses`.
- [NetworkHandler Chromium](https://raw.githubusercontent.com/chromium/chromium/main/content/browser/devtools/protocol/network_handler.cc):
  `OnResponseReceivedExtraInfo` publica mapa e texto bruto recebidos da rede.

Essas fontes descrevem contratos técnicos. Não substituem o ensaio da versão
Brave instalada. Resultados e pendências: `C:\dev\tmp\codex-0098\relatorio3.md`.
