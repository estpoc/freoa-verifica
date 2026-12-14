# XXXX — Histórico de execuções e aceite da semana D2

Data: 2026-12-10. Task 4.4a, 1.4.0 final. Numeração pelo supervisor.
Implementa D2 da seção 10 do desenho. A exceção D14 fica para a Task 4.4b.

## N1. Modelo de ameaça

O histórico deve resistir a (a) exceção em qualquer ponto de `manter_acervo`
anterior à fronteira de conclusão de N12: a execução fica como falha, por
início órfão, fragmento inválido ou desfecho de exceção. Depois da fronteira
vale N12;
(b) morte do processo em qualquer ponto, (c) truncamento em qualquer byte,
(d) qualquer alteração de bytes (troca, inserção, remoção, de qualquer
comprimento) em linha gravada, desde que o resumo não seja recalculado
sobre o corpo alterado: a linha alterada é sempre inválida. Colisão de
SHA-256 é tratada como impossível; (e) linha de outra versão, com campos desconhecidos e
(f) relógio que anda para trás.

Limites declarados, fora do modelo: quem escreve no home pode forjar linha
inteira com resumo recalculado ou remover linhas inteiras exatas; o histórico não é prova contra o operador.
Se a gravação do início falha, `manter_acervo` não trabalha e sai com erro,
sem registro. Dia sem registro é dia sem sessão.
Também fica fora do modelo o erro levantado pela E/S do registro depois de
a linha completa do desfecho normal estar no arquivo, quando o desfecho de
exceção também não pode ser gravado: o histórico fica idêntico ao de uma
execução bem-sucedida (N12).

## N2. Escritor

Arquivo `<home>/manutencao-historico.jsonl`, uma linha JSON por evento,
terminada em LF. Abrir em acréscimo binário. Se não vazio e o último byte
não for LF, acrescentar LF antes da nova linha; depois `flush` e `os.fsync`.

Corpo do início antes de qualquer trabalho (o escritor acrescenta `h` por N11):
`{"v":1,"id":<uuid4().hex>,"inicio":<ISO UTC com offset>,"status":"iniciada","falhas":false}`.
Desfecho normal: `{"v":1,"id":…, **registro}`, sendo `registro` o mesmo
dicionário de `manutencao.json`, depois do `os.replace` desse arquivo.
`manutencao.json` permanece byte a byte como em main, sem `h`, `id` ou `v`.

Desfecho de exceção: `{"v":1,"id":…,"inicio":…,"fim":…,"status":"indisponivel",
"falhas":true,"erro":<nome do tipo>}`. Capturar `BaseException` e relançar
sempre; não gravar mensagem, que pode conter conteúdo de documento.
Se o desfecho de exceção não puder ser gravado, a exceção original prevalece;
o início órfão conta como falha enquanto o desfecho normal não estiver
completo no arquivo; depois disso vale N12. Sem exceção à suíte estrutural.

## N3. Leitor puro

`avaliar(conteudo: bytes, hoje: date, tz: tzinfo) -> dict` não faz E/S nem
consulta relógio ou fuso da máquina. `semana(home, hoje=None)` lê os bytes
e chama `avaliar` com data e fuso locais. Ausência: `reprovada/sem_historico`;
erro de leitura: `reprovada/historico_indisponivel`, sem traceback nem exit 0.

## N4. Linhas

Separação somente por `b"\n"`, nunca `splitlines()`. Cada segmento antes do
último LF é uma linha. Segmento final não vazio é inválido mesmo se contiver
JSON completo. Linha vazia ou só de espaços é inválida.

## N5. Linha válida

Exige UTF-8 estrito e objeto JSON sem chaves duplicadas, inclusive aninhadas,
por `object_pairs_hook`. `v` é inteiro 1, não booleano; `id` casa
`^[0-9a-f]{32}$`; `inicio` é ISO com offset explícito; `falhas` é booleano;
`status` pertence a `iniciada`, `ok`, `parcial`, `adiado`, `indisponivel`.

Após conferir N11, o objeto tem `h` de topo igual ao resumo conferido.
Início tem exatamente as chaves `v`, `id`, `inicio`, `status`, `falhas`, `h`, `falhas` falso e nenhum início
válido anterior com o mesmo `id`.
Desfecho tem chaves contidas em `v`, `id`, `inicio`, `fim`, `status`, `falhas`,
`revalidacao`, `renovacao`, `erro`, `h`, com `h` obrigatório. `fim` é ISO com offset, não anterior a
`inicio`; existe início válido anterior com os mesmos `id` e `inicio`.
Tem `erro` como texto não vazio, com `status=indisponivel` e `falhas=true`,
ou tem `revalidacao` e `renovacao` como objetos.

Campos de sinal com tipos inesperados invalidam a linha. Os estados das
etapas são textos nos estados de desfecho; `revalidacao.contagens` é objeto
de contagens inteiras não negativas (valor nulo conserva sinal de falha);
`renovacao.falhas` é lista. Ausência ou nulo de `contagens.indisponivel`
não confirma sucesso. Saídas indisponíveis do serviço podem trazer
`contagens=null`: são conservadoramente inválidas, nunca concluídas.

O instante de posição é `inicio` no início e `fim` no desfecho. Não pode ser
anterior ao maior instante das linhas válidas anteriores. O dia local da
posição não pode ser posterior a `hoje`.

## N6. Linha inválida nunca é datada pelo próprio conteúdo

É proibido recuperar data por regex ou ler campo de linha rejeitada.
Cada inválida envenena tudo até o dia local do próximo registro válido,
inclusive. Sem válido posterior, envenena tudo. `corte` é o maior desses
dias. Só aprova janela cujo início seja estritamente posterior ao corte.

Na saída, `corte=null` com linhas inválidas indica ausência de limite
superior confiável (veneno até o fim); sem linhas inválidas indica ausência
de corte. Números das linhas começam em 1.

## N7. Execução por id

Falha se não há desfecho (interrompida ou em curso), ou se qualquer desfecho
tem sinal de falha. Sinais em união: `falhas=true`, `status=indisponivel`,
`erro` presente, qualquer status de etapa `indisponivel`,
`revalidacao.contagens.indisponivel` diferente de zero ou ausente/nulo,
`renovacao.falhas` não vazio. Não confiar apenas no booleano.

Concluída: desfecho `ok` ou `parcial` sem sinal. `adiado` sem sinal não
conta e não falha. Vários desfechos: qualquer falha prevalece.
Dia da execução é a data local (`tz`) de `inicio`.

## N8. Sem exceção D14

Não ler `retencao`; chave desconhecida invalida a linha em N5.
A exceção pertence exclusivamente à Task 4.4b.

## N9. Aceite

Dia concluído tem pelo menos uma execução concluída. Dia falho tem pelo
menos uma execução falha, ainda que outra no mesmo dia tenha concluído.
Candidata: sete dias concluídos consecutivos na lista ordenada, com
`(fim - inicio) + 1 <= 14`. Aprovar se alguma candidata não contém dia
falho e começa depois do corte; devolver a mais recente.

Senão reprovar. Enumeração fechada de motivos: `sem_historico`,
`historico_indisponivel`, `menos_de_7_dias_concluidos_em_14_dias_corridos`,
`execucao_falha_em_dia_com_sessao`, `historico_invalido_na_janela`.
Saída: `status`, `motivo`, `janela`, `dias_concluidos`, `dias_com_falha`,
`execucoes_interrompidas`, `linhas_invalidas` (contagem e números), `corte`,
`hoje`. Aprovação tem motivo nulo e janela com `inicio` e `fim`; reprovação
tem janela nula. Execuções interrompidas são identificadas por `id`.
Na reprovação, ausência e erro de leitura precedem os demais motivos;
histórico inválido precede falhas de execução, que precedem insuficiência
de dias. Isso não altera a busca de uma janela válida mais recente.

## N10. CLI

`fv acervo semana [--json]` executa fora de `Verifica`; não cria nem migra
banco. Exit 0 somente com `aprovada`, exit 1 com `reprovada`.

## N11. Resumo por linha

O escritor `acrescentar` rejeita evento vazio ou com chave `h` por `ValueError`
antes de abrir o arquivo. Serializa o corpo exatamente assim:

```python
base = json.dumps(evento, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
linha = base[:-1] + b',"h":"' + sha256(base).hexdigest().encode("ascii") + b'"}' + b"\n"
```

O leitor confere os bytes brutos da linha sem LF, antes de decodificar ou
fazer parse: comprimento maior que 72; `linha[-72:-66] == b',"h":"'`;
`linha[-2:] == b'"}'`; os 64 bytes entre eles pertencem a `[0-9a-f]`,
minúsculos; `sha256(linha[:-72] + b"}").hexdigest()` corresponde a esses
64 bytes. Qualquer desvio invalida a linha. Após o parse, `h` de topo deve
ser igual ao resumo conferido, sem chaves duplicadas, conforme N5.

`v` continua 1: não existe histórico publicado sem `h`; linha sem `h` é
inválida. A conferência é integridade em posição fixa, não datação. N6
proíbe ler data ou campo da linha rejeitada, inclusive por resumo errado;
essa linha envenena como qualquer inválida. O escritor não lê a cauda para
calcular o resumo; a leitura do último byte em N2 só protege o LF.

## N12. Fronteira de conclusão persistida

Para o histórico, a execução está concluída quando a linha completa do
desfecho normal, com resumo e LF, está no arquivo. Nesse ponto o trabalho
(revalidação e renovação) já terminou e `manutencao.json` já foi substituído.
A linha descreve o resultado do trabalho, e esse conteúdo é verdadeiro.

Erro levantado por `write`, `flush`, `fsync` ou fechamento depois desse
ponto é falha de confirmação de durabilidade do registro, não falha da
manutenção. `manter_acervo` continua obrigado a relançar o erro original,
sem nunca engoli-lo, e a tentar gravar o desfecho de exceção.

Se o desfecho de exceção é gravado, a execução conta como falha (N7:
qualquer desfecho com sinal prevalece). É recusa conservadora, admitida.
Se o desfecho de exceção não pode ser gravado, os bytes persistidos são os
do sucesso e o leitor aprova. É limite declarado, fixado por teste.

Antes da fronteira não há limite: qualquer prefixo estrito da linha do
desfecho normal, inclusive a linha inteira sem o LF, com ou sem compensação,
nunca aprova por causa dessa execução. Se os bytes do desfecho não sobrevivem
(queda antes de a mídia confirmar), restam início órfão ou fragmento,
que reprovam por N4, N6 e N7.

## Alternativas recusadas

Encadeamento de resumos entre linhas: exigiria que o escritor lesse a cauda,
com quebra diante de fragmento truncado e de execuções concorrentes.
HMAC: não há chave fora do alcance do operador. Nenhuma dessas alternativas
é necessária à garantia delimitada em N1.

Linha de confirmação, segundo arquivo ou LF adiado: só deslocam a última
operação de publicação; a falha posterior aos efeitos dela continua sem registro.
Truncar o desfecho já gravado ao receber o erro: é outra E/S que pode falhar
e pode atingir acréscimo concorrente.
Engolir a exceção: viola N2.
Reprovar todo histórico limpo: viola N7–N9 e torna D2 inalcançável.

## Validação

`tests/test_semana_d2.py` cobre A–H, inclusive os seis casos de corrupção
contígua, os laços determinísticos E1–E5 e H2–H3 e o limite de forja H5.
A–E e H1–H5 usam bytes, data e fuso explícitos. F–G e H6 isolam a E/S do
escritor e do serviço em diretórios temporários do sistema. O histórico
começa nesta versão; `manutencao.json` antigo não é convertido em evidência
de execuções que não foram registradas.

F7 cobre os oito casos de erro após desfecho completo: com compensação,
reprovação conservadora; sem compensação, bytes idênticos ao controle e
aprovação por N12. O erro original sempre é relançado. F8 cobre dez casos:
cinco prefixos estritos (zero, um, metade, tamanho menos dois e tamanho
menos um byte), com e sem compensação, sempre reprovados.
As mutações m1–m12 cobrem as garantias anteriores. m13 (engolir a exceção
posterior ao desfecho normal) é morta por F7; m14 (não tentar o desfecho de
exceção) é morta por F7 com compensação disponível e pelo grupo F3–F5.
