# Projeto BDCC: reconciliação de pagamentos

**Prazo:** 11 de dezembro de 2026 · **Grupo:** 6 pessoas · **Ferramentas:** Databricks Free Edition (pipeline e Job) e Docker (validação das fontes)

Este documento resume o enunciado ([BDCC_Project.pdf](BDCC_Project.pdf)), as regras de negócio que temos de aplicar, o que já descobrimos nos dados de desenvolvimento e o plano de trabalho. O guia passo a passo, com exemplos reais, está em [GUIA_PRATICO.pdf](GUIA_PRATICO.pdf).

### Estrutura do repositório

```
README.md / README.pdf      este documento
GUIA_PRATICO.pdf            o que fazer, passo a passo, com pagamentos reais
uml_relations.html          diagrama UML das relações entre as 9 fontes
BDCC_Project.pdf            enunciado
Dockerfile, .dockerignore   imagem de validação das fontes (ver validation/README.md)
validation/
  validate.py, schemas.py   o validador e o esquema esperado de cada ficheiro
  README.md                 como executar, o que é verificado e resultados
BDCC_GROUP_N/
  DATA_DICT.xlsx            dicionário de dados oficial
  development_N/            9 CSV de desenvolvimento (~17 MB)
  full_N/                   9 CSV da release completa (~2,5 GB, fora do Git)
  validation_output/<run>/  run_record.json e issues.csv de cada validação (fora do Git)
```

O `.gitignore` exclui duas pastas:
- `full_N/`, porque tem ficheiros até ~850 MB, acima do limite de 100 MB do GitHub. Carrega-se diretamente para o Volume do Databricks.
- `validation_output/`, porque se regenera ao correr a imagem Docker. Os recibos usados como evidência no relatório têm de ir no zip da entrega.

---

## 1. Contexto e pergunta principal

Às 08:00 UTC, a equipa de Finanças revê a atividade de cartões do dia anterior. Há três visões de cada pagamento:

| Sistema | O que regista | Ficheiros |
|---|---|---|
| **Gateway** | O que o cliente *tentou* pagar: referência, hora, moeda, valor pedido e terminal. | `gateway_requests.csv` |
| **Processador** | Quanto o banco *deve receber ou devolver*: autorizações, capturas, reversões e reembolsos. | `processor_events.csv`, `refund_events.csv` |
| **Fornecedor de liquidação** | Os movimentos que *efetivamente* entregou: lançamentos com sinal, data contabilística e banco. | `settlement_lines.csv` |

Depois de uma migração de sistemas, as Finanças deixaram de conseguir associar algumas diferenças a pagamentos individuais.

> **Pergunta principal:** as Finanças podem fechar (*sign off*) o dia de pagamento em cada *cutoff* de reporte? Que pagamentos ou registos de origem justificam essa decisão?

**Porque é que um total que bate certo não chega.** Se esperamos 100 € do pagamento A e 150 € do B, e o fornecedor reporta 90 € e 160 €, os dois lados somam 250 €. Mesmo assim, os dois pagamentos têm de ser investigados. Por isso, a reconciliação é feita **pagamento a pagamento** e as diferenças que se anulam no total do banco têm de continuar visíveis.

**Quem usa os resultados:**

- **Finanças:** fecham o dia **por banco e por moeda**.
- **Operações:** precisam de uma fila de casos para investigar.
- **Engenheiro de serviço:** tem de conseguir reproduzir qualquer um dos fechos e recuperar uma execução falhada.

---

## 2. Conceitos e parâmetros

| Termo | Definição |
|---|---|
| **Dia D** | O dia de pagamento a fechar. Em `development_N` supomos **D = 2026-01-31**: há 1 238 pedidos nesse dia contra ~500 nos outros, e as entregas tardias chegam a 1 e 2 de fevereiro. A release completa identifica o dia D, e temos de o confirmar lá. |
| **C1** | Primeiro *cutoff*: **D+1 às 08:00 UTC** (2026-02-01T08:00:00Z). |
| **C2** | Segundo *cutoff*: **D+2 às 08:00 UTC** (2026-02-02T08:00:00Z). Entregas tardias podem mudar a resposta para o mesmo dia D. **Os dois snapshots têm de ser preservados.** |
| **Janela de investigação** | Os 7 dias que terminam em D (2026-01-25 a 2026-01-31). Serve para seguir casos ainda por resolver no C2. |
| **Unidades menores** | Todos os valores são inteiros em cêntimos ou pence (`5475` = 54,75). Não se usam decimais. |
| **Moedas** | EUR e GBP. **Nunca se somam entre si.** Todas as saídas são separadas por moeda. |

Um registo entra num snapshot apenas se as duas condições se verificarem:

1. `delivered_at <= cutoff`, onde `delivered_at` vem de `delivery_manifests.csv` através do `delivery_id`.
2. `effective_at <= cutoff`, no próprio registo.

---

## 3. Fontes de dados

### 3.1 Catálogo

| Ficheiro | Grão (uma linha é…) | Chave de negócio | Uso |
|---|---|---|---|
| `gateway_requests.csv` | um pedido de pagamento | `(gateway_system, gateway_reference)` | Define o pagamento, o dia de pagamento e o terminal |
| `reference_mappings.csv` | uma ligação entre uma referência PR ou ST e uma referência de gateway | `(mapping_system, mapping_id, version)` | Liga o processador e a liquidação ao gateway |
| `processor_events.csv` | um evento do processador (AUTHORISATION, CAPTURE, REVERSAL) | `(processor_system, event_id, version)` | Valor capturado, reversões e `settlement_due_at` |
| `refund_events.csv` | uma versão de um reembolso | `(processor_system, refund_id, version)` | Reembolsos COMPLETED reduzem o valor esperado |
| `settlement_lines.csv` | um lançamento do fornecedor | `(provider_system, posting_id, version)` | Valor liquidado; lançamentos sem ligação são UNLINKED |
| `terminal_assignments.csv` | um período de atribuição de um terminal a um comerciante e banco | `(terminal_system, assignment_id)` | Banco adquirente em vigor à hora do pedido |
| `delivery_manifests.csv` | uma entrega de ficheiro | `delivery_id` | Hora de chegada de cada linha (filtro de *cutoff*) |
| `merchant_campaigns.csv` | uma campanha de um comerciante | `(merchant_system, campaign_id)` | **Excluído:** descontos, não são movimentos financeiros |
| `terminal_service_tickets.csv` | um pedido de manutenção de um terminal | `(terminal_system, ticket_id)` | **Excluído:** avarias, não são movimentos financeiros |

O dicionário de dados ([BDCC_GROUP_N/DATA_DICT.xlsx](BDCC_GROUP_N/DATA_DICT.xlsx)) define as unidades, o âmbito dos identificadores, a ordem das versões e as datas efetivas. É a referência oficial para qualquer dúvida sobre colunas.

| Pasta | Tamanho | Uso |
|---|---|---|
| `BDCC_GROUP_N/development_N/` | ~17 MB, ~109 mil linhas | Desenvolver e validar à mão |
| `BDCC_GROUP_N/full_N/` | ~2,5 GB, milhões de linhas | Execução final, benchmark e Job |

### 3.2 Relações

Verificadas nos dados de desenvolvimento. O diagrama completo está em [uml_relations.html](uml_relations.html).

```
gateway_requests ──(terminal_system, terminal_id)──► terminal_assignments ──► banco
       ▲              valid_from <= request_timestamp < valid_to
       │ (gateway_system, gateway_reference)
reference_mappings
       │ from_system = PRxx                         │ from_system = STxx
       ▼                                            ▼
processor_events ◄── refund_events          settlement_lines
  (processor_system, processor_reference)     (provider_system, provider_reference)

delivery_manifests ◄── delivery_id ── todas as 8 tabelas
```

| De | Para | Junção | Cardinalidade | Observado em `development_N` |
|---|---|---|---|---|
| `reference_mappings` | `gateway_requests` | `gateway_system, gateway_reference` | 1..2 → 1 | 20 029/20 029 resolvem. 9 803 chaves têm um mapeamento PR e um ST; 84 só têm PR. |
| `reference_mappings` | `processor_events` | `from_system, from_reference` = `processor_system, processor_reference` | 0..1 → 1..4 | As 10 000 referências do processador estão mapeadas. |
| `reference_mappings` | `settlement_lines` | `from_system, from_reference` = `provider_system, provider_reference` | 0..1 → 0..4 | 678 mapeamentos ST ainda sem lançamento. **125 lançamentos sem mapeamento (UNLINKED).** |
| `refund_events` | `processor_events` | `processor_system, capture_event_id` = `processor_system, event_id` | * → 1 | 1 954/1 954 apontam para uma CAPTURE. |
| `processor_events` | `processor_events` | `processor_system, related_event_id` = `processor_system, event_id` | 0..1 → 1 | Só as 304 REVERSAL têm valor, todas apontam para uma CAPTURE. |
| `gateway_requests` | `terminal_assignments` | terminal + intervalo de validade | * → 1 | Cada terminal tem 2 atribuições; cada um dos 10 105 pedidos encontra exatamente 1. |
| todas as tabelas | `delivery_manifests` | `delivery_id` | 1..* → 1 | 100% das linhas encontram a sua entrega; `declared_row_count` bate certo nas 829 entregas. |
| `terminal_service_tickets` | `terminal_assignments` | `terminal_system, terminal_id` | * → 1..2 | Liga-se, mas não tem valores. |
| `merchant_campaigns` | `terminal_assignments` | sufixo do sistema + `merchant_id` | * → 1..* | Liga-se, mas não tem valores. |

Os sufixos dos sistemas correspondem entre fontes: GW01 ↔ ACQ01 ↔ MAP01 ↔ PR01 ↔ ST01 ↔ MER01 (e o mesmo para 04, 05, 07 e 09).

`customer_id`, `card_token`, `issuer_bank_id`, `device_id` e `service_id` não têm tabela de referência, são apenas atributos. `issuer_bank_id` (ISS01–ISS08) é o banco emissor do cartão, não o banco de liquidação.

---

## 4. Política de fecho das Finanças

Estas regras vêm do enunciado e definem o significado do fecho. A forma de as implementar e validar é escolha nossa.

### 4.1 Cutoff e atribuição ao dia de pagamento
- Incluir registos **entregues até ao cutoff** e **efetivos até ao cutoff** (ver secção 2).
- O dia de pagamento é a **data UTC de `request_timestamp`**. O banco é o da **atribuição de terminal em vigor à hora do pedido**.
- Movimentos posteriores ligados a um pagamento (capturas, reversões, reembolsos, lançamentos) são atribuídos ao **dia de pagamento original**.
- Um lançamento **sem ligação** usa o `booking_date` e o `bank_id` do fornecedor, ou `UNKNOWN` se o banco faltar.

### 4.2 Identificadores, versões e valores
- **Os identificadores só são únicos dentro do sistema que os emite.** Usar sempre `(sistema, referência)`.
- **Uma repetição (replay) conta uma vez.** Linhas duplicadas de entregas repetidas são removidas.
- **Factos versionados:** usar a **versão mais alta válida disponível no cutoff**. Duas linhas com a mesma versão e conteúdo diferente vão para **quarentena**, com as referências de origem registadas. Isso é um caso de qualidade de dados que bloqueia o fecho.
- Fórmulas:

```
expected    = capturado − reversões de captura efetivas − reembolsos COMPLETED
settled     = soma dos lançamentos distintos do fornecedor (já vêm com sinal)
outstanding = expected − settled
```

- Uma autorização sozinha **não cria obrigação** de liquidação.
- Um reembolso só conta quando a versão em vigor no cutoff está **COMPLETED**. REQUESTED não conta.
- `signed_amount_minor` já tem sinal (reembolsos e reversões são negativos). **Não inverter outra vez.**

### 4.3 Estado de reconciliação

| Estado | Regra | Bloqueia? |
|---|---|---|
| **MATCHED** | Item elegível com `outstanding = 0` | Não |
| **PENDING** | `outstanding > 0` e cutoff **antes** de `settlement_due_at` | Não |
| **OVERDUE** | `outstanding > 0` e cutoff **igual ou depois** de `settlement_due_at` | Sim |
| **OVERSETTLED** | `outstanding < 0` | Sim |
| **UNLINKED** | Lançamento do fornecedor sem pagamento associado; mantém o valor com sinal | Sim |

### 4.4 Decisão de fecho
- Qualquer caso **OVERDUE, OVERSETTLED, UNLINKED** ou de **qualidade de dados por resolver** põe o fecho do banco e moeda afetados em **HOLD**.
- Só **PENDING** (e MATCHED) permite **SIGN OFF**.
- Casos bloqueantes que não se conseguem atribuir a um banco têm de continuar visíveis (banco `UNKNOWN`).

---

## 5. Problemas de dados já identificados

Encontrados em `development_N`, com contagens do validador ([validation/README.md](validation/README.md)). Temos de os confirmar na release completa.

| # | Problema | Evidência | Tratamento |
|---|---|---|---|
| 1 | Referências de gateway repetidas entre sistemas | `000183535` existe em GW01 e GW04 como pagamentos diferentes (92 casos) | Chave composta `(gateway_system, gateway_reference)` |
| 2 | `event_id` repetidos entre processadores | 173 `event_id` aparecem em mais do que um `processor_system` | Juntar `capture_event_id` e `related_event_id` sempre com `processor_system` |
| 3 | Duplicados exatos (*replays*) | gateway 105, processor 103, mappings 114, refunds 11, settlement 100 | Remover antes de qualquer junção (contam uma vez) |
| 4 | Conflitos na mesma versão | 40 eventos do processador com a mesma chave e versão e `amount_minor` diferente (por exemplo, `PR01/E000142200C1`: 1937 vs 2012) | Quarentena; o pagamento fica como caso de qualidade de dados |
| 4b | Correções em versão 2 | 38 capturas v2, todas entregues a 2026-02-02T07:00Z: só afetam o C2 (por exemplo, `GW01/000039372` passa de PENDING a MATCHED); reembolsos v1 = REQUESTED e v2 = COMPLETED | Ficar com a versão mais alta disponível no cutoff |
| 4c | Valores inválidos | 39 capturas com `amount_minor = "not_recorded"` (3 de pagamentos do dia D) | Caso de qualidade de dados; bloqueia o fecho |
| 4d | Datas inválidas | 46 eventos com `effective_at = 2026-99-99T12:00:00Z` | Caso de qualidade de dados. **Numa comparação de texto com o cutoff estas linhas desaparecem sem aviso** |
| 4e | Mapeamentos tardios | Mapeamentos entregues a 2026-02-02T07:00Z: lançamentos UNLINKED no C1 passam a ligados no C2 (14 → 10 UNLINKED com data D) | Aplicar o filtro de cutoff também aos mapeamentos |
| 5 | Lançamentos sem banco | 10 linhas de liquidação com `bank_id` vazio | `UNKNOWN` |
| 6 | Lançamentos sem ligação | 125 linhas de liquidação sem mapeamento | Estado UNLINKED |
| 7 | Zeros à esquerda nas referências | `000183535` ≠ `183535` | Ler tudo como texto na camada Bronze |
| 8 | Entregas no limite do cutoff | Uma entrega exatamente às `08:00:00` (entra) e outra às `08:00:01` (fica de fora) | Comparação `<=` com timestamps em UTC |
| 9 | Terminais mudam de banco | T0001: BANK03 até 2026-01-16, depois BANK04 | Junção temporal `valid_from <= request_timestamp < valid_to` |
| 10 | Reembolsos pedidos vs concluídos | 1 108 REQUESTED, 846 COMPLETED | Só COMPLETED reduz o esperado |

---

## 6. Entregáveis

### 6.1 Três tabelas, para C1 e para C2
Todas com valores inteiros em unidades menores, moedas separadas e referências de origem rastreáveis.

| Tabela | Grão | Colunas mínimas |
|---|---|---|
| **reconciliation** | uma linha por cutoff, chave de pagamento e moeda | dia de pagamento, banco adquirente, expected, settled, outstanding, estado |
| **exception_queue** | um caso por cutoff, chave afetada e motivo | dia de pagamento, banco, moeda, motivo, ação recomendada, referências de origem. **Os casos só de fornecedor (UNLINKED) por resolver continuam visíveis.** |
| **daily_close** | uma linha por cutoff, dia de pagamento, banco e moeda | totais expected, settled e outstanding, contagens por estado, número de casos bloqueantes, decisão SIGN OFF ou HOLD |

### 6.2 Pacote de código
- Notebooks e scripts, `Dockerfile`, configuração do Job, dependências e instruções de execução. O validador só usa a biblioteca padrão do Python, por isso a imagem não instala pacotes; dizê-lo nas instruções.
- Pipeline e Job em **Databricks Free Edition**. Validação das fontes em **Docker**, localmente ou no Codespaces.
- Documentação das verificações do Docker: caminhos de entrada e saída, como executar e como os resultados apoiam o pipeline.

### 6.3 Relatório em PDF
- Máximo de **7 páginas**, sem contar referências e anexos. Cerca de uma página por pergunta.
- **Começar pela decisão das Finanças** (SIGN OFF ou HOLD por banco e moeda, em C1 e C2).
- Incluir um *trace* de um pagamento, uma tabela compacta do benchmark e a comparação "limpo vs reparado".

### 6.4 Submissão no Moodle (um ficheiro comprimido)
Membros do grupo, todo o código e dependências, `Dockerfile`, configuração do Job, relatório em PDF e notas adicionais.

---

## 7. As cinco perguntas

| # | Pergunta | O que temos de mostrar | Peso |
|---|---|---|---|
| **Q1** | Que fontes e chaves podem as Finanças usar? | Perfil de cada fonte; grão e âmbito das chaves; contagens de linhas e chaves distintas **antes e depois de uma junção relevante** (por exemplo, gateway × mappings); **uma exclusão justificada com evidência** (por exemplo, `merchant_campaigns` não tem valores liquidáveis e não muda nenhum total) | 15% |
| **Q2** | Quanto devia ter sido liquidado e quanto foi? | Reconstruir cada pagamento em C1 e C2; expected, settled e outstanding de D por banco e moeda; **seguir um pagamento** dos registos brutos até aos dois snapshots | 30% (com Q3) |
| **Q3** | Que casos exigem ação? As Finanças podem fechar? | Fila de exceções e decisão por banco e moeda; explicar com evidência o que mudou entre C1 e C2; seguir os casos por resolver na janela de 7 dias, vistos a partir de C2 | |
| **Q4** | Que desenho tem melhor desempenho? | Benchmark do fecho diário de D em C2 e do *trace* de 7 dias (ver secção 8.4) | 20% |
| **Q5** | O banco consegue recuperar de uma publicação parcial? | Job multi-tarefa; falha injetada depois de uma saída de C2 ser escrita; *repair* e *rerun*; comparação com uma execução limpa (ver secção 8.5) | 15% |

**Apresentação e defesa: 20%.** As respostas a Q1–Q5 têm de ser claras e as evidências legíveis. **Cada membro** tem de conseguir explicar uma decisão técnica e seguir um pagamento.

### Critérios de avaliação em detalhe
- **Investigação das fontes (15%):** evidência para a escolha das fontes, cardinalidade das junções, qualidade de dados e adaptação das regras de validação das aulas.
- **Reconciliação e fecho (30%):** linhas corretas por pagamento, totais, motivos das exceções e decisões nos dois cutoffs; rastreabilidade de um caso.
- **Desempenho e layout (20%):** experiências comparáveis, resultados lógicos idênticos, medições repetidas e explicação do gargalo observado.
- **Reprodutibilidade e recuperação (15%):** contentor executável, Job parametrizado, evidência da escrita parcial e igualdade exata depois do *repair* e do *rerun*.
- **Comunicação e defesa (20%).**

---

## 8. Arquitetura e plano de implementação

### 8.1 Ligação às aulas práticas
| Aula | Conteúdo | Onde se aplica |
|---|---|---|
| **P1** | Carregar ficheiros para Volumes no Databricks; ler tudo como texto; decidir o que se conta antes de agregar | Ingestão (Bronze) e Q1 |
| **P2** | Validador em Docker que separa linhas válidas, inválidas e duplicadas e escreve `run_record.json` | Validação das fontes (8.2): mantemos os argumentos `--input`, `--output-dir`, `--run` e o `run_record.json`, mas para 9 ficheiros ligados entre si |
| **P3** | Benchmark justo: aquecimento, várias execuções, mediana | Q4 |
| **P4** | CSV vs Parquet vs Parquet particionado por data | Q4 |

### 8.2 Validação das fontes em Docker
Feito: [Dockerfile](Dockerfile) e [validation/](validation/). Como executar, o que é verificado e os resultados estão em [validation/README.md](validation/README.md).

```bash
docker build -t bdcc-validator .
docker run --rm -v "$PWD/BDCC_GROUP_N/development_N:/input:ro" -v "$PWD/BDCC_GROUP_N/validation_output:/output" bdcc-validator
```

Resultado em `development_N` (executado com Docker, Python 3.12; recibo em [BDCC_GROUP_N/validation_output/development/](BDCC_GROUP_N/validation_output/development/)): **0 erros estruturais**, todas as entregas batem com o manifesto, e **558 casos de qualidade de dados** (os problemas 3, 4, 4c e 4d da secção 5).

Diferenças em relação ao validador da P2, a justificar no relatório:
- valida 9 ficheiros e as relações entre eles (manifesto, versões, conflitos, cutoffs), não só um ficheiro;
- **não escreve cópias limpas dos dados**: produz `issues.csv` com o `source_row_id` de cada problema, e a limpeza é feita no Silver. Escrever cópias duplicaria os 2,5 GB da release completa.

- [x] Cabeçalho com as colunas esperadas, pela ordem esperada.
- [x] Linhas por `delivery_id` iguais ao `declared_row_count` do manifesto.
- [x] Timestamps ISO 8601 em UTC; valores inteiros; moedas em {EUR, GBP}; referências como texto (zeros à esquerda preservados).
- [x] Contagem de duplicados exatos e de conflitos da mesma versão.
- [x] `run_record.json` com contagens, problemas encontrados e SHA-256 de cada ficheiro de entrada.
- [x] `Dockerfile` com `COPY` e `ENTRYPOINT`; dados montados em `/input`, resultados em `/output/<run>/` (argumentos `--input`, `--output-dir`, `--run`, como na P2).
- [x] Datas inválidas, valores não numéricos, duplicados exatos, conflitos e atribuições de terminal sobrepostas, com o `source_row_id` em `issues.csv`.
- [x] Construir e correr a imagem com Docker e guardar `BDCC_GROUP_N/validation_output/development/`.
- [ ] Opcional, ideias do validador da P2: escrever primeiro numa pasta temporária e recusar um `--run` que já exista; `program_sha256` e `output_sha256` no recibo; regra `effective_at <= delivered_at` (0 violações em `development_N`).
- [ ] Correr sobre `full_N` localmente e guardar `BDCC_GROUP_N/validation_output/full/` para a Q1.

### 8.3 Pipeline no Databricks (arquitetura medallion)
Um único parâmetro, **`cutoff_ts`**, gera C1 e C2 com o mesmo código.

1. **Bronze:** ler os 9 ficheiros como texto, sem transformações, e acrescentar `delivered_at` a partir do manifesto.
2. **Silver:**
    - filtrar por `delivered_at <= cutoff_ts` e `effective_at <= cutoff_ts`;
    - converter tipos (timestamps, inteiros) sem perder os zeros à esquerda das referências; valores e datas que não convertem (`not_recorded`, `2026-99-99`) vão para a quarentena, não são descartados;
    - remover duplicados exatos e ficar com a versão mais alta por chave;
    - pôr em quarentena os conflitos da mesma versão. O Silver deteta-os ele próprio e confere as contagens com o `run_record.json` do validador; o `issues.csv` só tem exemplos (até 5 000 por verificação);
    - resolver as ligações pelos mapeamentos e o banco pela junção temporal com `terminal_assignments`.
3. **Gold:** `reconciliation`, `exception_queue` e `daily_close`, particionadas ou filtradas por `cutoff_ts`.

Validação:

- [ ] Escolher 2 ou 3 pagamentos (um MATCHED, um que muda entre C1 e C2, um UNLINKED) e calcular os valores à mão.
- [ ] Medir linhas e chaves distintas antes e depois de cada junção. Mais linhas do que o esperado indica uma junção com chave incompleta (Q1).
- [ ] Só depois de validar em `development_N` correr na release completa.

### 8.4 Benchmark (Q4)
Duas cargas de trabalho:

1. **Fecho diário de D em C2.** Comparar **CSV**, **Parquet simples** e **Parquet particionado por data**. O particionamento permite ler só as partições do dia (*partition pruning*); o Parquet, sendo colunar, lê só as colunas necessárias.
2. **Trace dos casos por resolver nos 7 dias.** Comparar uma versão base com uma versão melhorada (por exemplo, particionamento por dia de pagamento, pré-filtragem antes da junção ou *broadcast* das tabelas pequenas).

Metodologia:

- [ ] Uma execução de aquecimento e **pelo menos 3 execuções cronometradas** por configuração; reportar a **mediana**.
- [ ] Confirmar que todas as configurações dão **resultados lógicos idênticos**.
- [ ] Registar o tamanho dos dados, o ambiente de execução e o estado da cache.
- [ ] Explicar os compromissos e o gargalo observado.

### 8.5 Job e recuperação (Q5)
- [ ] Job multi-tarefa: validação → preparação (Silver) → `reconciliation` → `exception_queue` → `daily_close`, parametrizado por `cutoff_ts`.
- [ ] **Escritas idempotentes:** cada tarefa substitui apenas a partição do seu cutoff (Delta `replaceWhere` ou `MERGE`) e nunca faz *append*. Executar duas vezes não pode duplicar linhas.
- [ ] Fazer uma execução limpa e guardá-la como referência.
- [ ] Injetar uma falha: deixar a primeira saída de C2 ficar escrita e falhar antes das restantes. Guardar evidência (capturas de ecrã, estado do Job).
- [ ] Usar **Repair run** e depois correr o Job completo outra vez com as mesmas entradas.
- [ ] Comparar as 3 tabelas com a execução limpa, depois do *repair* e depois do *rerun*: igualdade exata, sem duplicados, e **o snapshot C1 intacto** (verificar com `DESCRIBE HISTORY`).

### 8.6 Relatório e apresentação
- [ ] Abrir com a decisão: SIGN OFF ou HOLD por banco e moeda, em C1 e C2.
- [ ] Uma página por pergunta, com o *trace* de um pagamento, a tabela do benchmark e a comparação "limpo vs reparado".
- [ ] Ensaiar: cada membro segue um pagamento de ponta a ponta.

---

## 9. Calendário e distribuição

| Datas | Tarefas |
|---|---|
| 25–28 nov | Preparação do ambiente, carregamento dos dados, validação em Docker, Q1 |
| 29 nov – 3 dez | Reconciliação em `development_N`, validada à mão |
| 3–6 dez | Release completa (C1 e C2), benchmark |
| 6–8 dez | Job, falha injetada e recuperação |
| 8–11 dez | Relatório, slides, ensaio e submissão |

| Responsáveis | Área |
|---|---|
| 2 pessoas | Reconciliação e fecho (Q2, Q3) |
| 1 pessoa | Validação em Docker e Q1 |
| 1 pessoa | Benchmark (Q4) |
| 1 pessoa | Job e recuperação (Q5) |
| 1 pessoa | Relatório, *traces* manuais e verificação cruzada dos resultados |

Tarefas iniciais para todos:

- [ ] Ler o enunciado, este documento e o `DATA_DICT.xlsx`.
- [ ] Criar o repositório partilhado no GitHub (também permite usar o Codespaces para o Docker). O `.gitignore` já exclui `full_N/` e `validation_output/`.
- [ ] No Databricks, criar o catálogo, o schema e um Volume, e carregar primeiro `development_N`.
- [ ] Carregar a release completa **cedo**, porque demora. Se a interface web for lenta, usar `databricks fs cp`.

---

## 10. Decisões em aberto

Cada decisão tem de ficar escrita no relatório, porque pode mudar a resposta às Finanças.

- **Dia D:** confirmar 2026-01-31 na release completa.
- **Momento em que uma reversão ou reembolso conta:** propomos usar o `effective_at` do próprio evento (e a entrega) até ao cutoff.
- **Movimentos de pagamentos fora da janela de 7 dias:** ficam atribuídos ao dia de pagamento original, mas temos de decidir se aparecem na fila de exceções.
- **`settlement_due_at` de referência:** um pagamento pode ter vários eventos; propomos usar o da CAPTURE em vigor.
- **Chave de pagamento:** `(gateway_system, gateway_reference)` mais a moeda. A justificação está nas secções 3.2 e 5.
- **Pagamentos com dados inválidos ou em conflito** (problemas 4, 4c, 4d): propomos mantê-los na `reconciliation` sem estado calculável, pô-los na `exception_queue` como DATA_QUALITY e marcar HOLD no seu banco e moeda.
- **Registar todas as suposições** que possam alterar a decisão de fecho.
