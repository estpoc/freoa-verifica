# XXXX - Sonda 3.2c: índices do próprio Planalto como enumeração (veredito BLOQUEADO)

Status: sonda encerrada em 12/12/2026, sem nenhuma requisição de rede. Origem: decisão do Fable em
`C:\dev\orq\estado\tfalta140f\saida_executor.md` (item 3.2c). O número é provisório (XXXX); o supervisor numera.

## Veredito

**BLOQUEADO.** O instrumento do projeto para a rota do Planalto (0098) recusa a primeira URL que a regra P3
prescreve, a raiz do host. A regra P2 manda não ampliar nada e encerrar como BLOQUEADO com o motivo. Nada foi
requisitado, nada foi capturado e nada se apurou sobre os índices.

## Tabela das requisições

Contagem de requisições de rede: **0** (teto da P4: 15). Não há recibo.

| # | URL | Status | Bytes | sha256 | Hora do recibo |
|---|---|---|---|---|---|
| - | (nenhuma) | - | - | - | - |

Intervalos da P4 (mínimo de 5 s): não se aplicam, porque não houve requisição. Origem das URLs (P3): a única URL
prescrita, a raiz `https://www.planalto.gov.br/`, foi recusada antes de qualquer conexão; nenhuma URL posterior foi
tentada, porque cada uma teria de constar como link num documento já capturado do host, e não há documento capturado.

## O que o instrumento declara, em trecho literal

Do código do worktree (`origin/main` em `5252b1b`), `freoa_verifica/assistida/automatizada.py`, lista fechada da
0098 (linhas 29 a 33):

```
PREFIXOS = (
    "https://www.planalto.gov.br/ccivil_03/",
    "https://portaldalegislacao-classico.presidencia.gov.br/ccivil_03/",
    "https://portaldalegislacao.presidencia.gov.br/ccivil_03/",
)
```

`validar_url` (linha 48) só admite uma URL de documento que comece por um desses prefixos; a única exceção é o
`robots.txt` do host:

```
if robots and url == f"https://{p.hostname}/robots.txt":
    return url
if not any(url.startswith(prefixo) for prefixo in PREFIXOS):
    raise ValueError
```

A decisão 0098 (Decisão, item 1) fixa o mesmo escopo: "**Lista fechada**:
`www.planalto.gov.br/ccivil_03/`, `portaldalegislacao-classico.presidencia.gov.br/ccivil_03/` e
`portaldalegislacao.presidencia.gov.br/ccivil_03/`".

Conferência local, sem rede, com `validar_url(url, robots=True)` no `.venv` do worktree:

| URL | Resultado |
|---|---|
| `https://www.planalto.gov.br/` | `RecusaSessao: URL_NAVEGADOR_RECUSADA` |
| `https://www.planalto.gov.br` | `RecusaSessao: URL_NAVEGADOR_RECUSADA` |
| `https://www.planalto.gov.br/robots.txt` | admitida |
| `https://www.planalto.gov.br/ccivil_03/` | admitida |

A porta única do modo, `transport.capturar_navegador`, chama `validar_url` antes de `executar` e converte a recusa
em `Unavailable`. Nenhuma outra rota atende à P2: o transporte HTTP comum é derrubado pelo firewall da Presidência
quando se identifica pelo agente de usuário do projeto (0098, Problema), e a P2 exige a rota 0098.

## Por que a sonda parou aí e não seguiu por `/ccivil_03/`

`https://www.planalto.gov.br/ccivil_03/` é admitida pelo instrumento, mas a P3 não a autoriza: "Nenhuma URL de
memória ou de terceiros. A primeira é a raiz do host. Cada URL seguinte tem de constar como link num documento já
capturado do próprio host." Começar por `/ccivil_03/` seria usar uma URL de memória, e ampliar o roteiro depois de
uma recusa da lista de permissão é o que a P2 veda. A sonda fica como foi escrita; a decisão sobre mudar o roteiro é
do Fable.

## O que não foi apurado

Tudo o que a P5 pede, para cada espécie (leis complementares, leis ordinárias, decretos-leis, medidas provisórias):

- se o Planalto publica listagem e como a pagina (por ano ou faixa);
- os campos de cada item (número, data, link);
- se há marca de revogação no índice;
- se há total declarado;
- quantas páginas de índice a enumeração inteira exigiria.

Também não foi apurado se o `robots.txt` de `www.planalto.gov.br` existe (a 0098 registra que não tem) nem como o
host responde hoje à rota do navegador. Nenhuma afirmação sobre o conteúdo do Planalto consta deste documento além
do que a 0098 já registra.

## Alternativas para o Fable decidir (não executadas)

1. Reescrever a P3 para começar por `https://www.planalto.gov.br/ccivil_03/` (admitida pela lista fechada) e manter a
   regra de que cada URL seguinte conste como link em documento já capturado. Não amplia a lista de permissão.
2. Reescrever a P1 e a P3 para o host clássico `portaldalegislacao-classico.presidencia.gov.br/ccivil_03/`, que a
   0098 indica como preferido por ter `robots.txt` com autorização expressa. Também está na lista fechada.
3. Autorizar a raiz do host na lista fechada. Exigiria decisão própria em `docs/decisoes/` e prova de aceitação
   fonte a fonte (0098, Decisão, item 1); esta sonda não o faz.

Qualquer que seja a escolha, a P8 permanece: ausência de marca de revogação num índice não é vigência, e índice não
prova texto nem vigência de norma.
