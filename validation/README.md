# Validação das fontes (Docker)

Antes do pipeline no Databricks, este contentor verifica os 9 CSV de uma release. Confirma que estão completos, que batem com o manifesto de entregas e que os valores são válidos. O resultado é um **recibo** (`run_record.json`), com contagens e o SHA-256 de cada ficheiro, e uma **lista de problemas** (`issues.csv`) com a linha de origem de cada um. É a evidência para a Q1 e para a parte "Docker validation" dos entregáveis.

## Estrutura

```
Dockerfile               imagem python:3.12-slim; executa validate.py
.dockerignore            envia só o código para o build (os dados ficam de fora)
validation/
  validate.py            as verificações
  schemas.py             colunas, chaves e tipos esperados de cada ficheiro
BDCC_GROUP_N/
  development_N/         os 9 CSV de desenvolvimento (só leitura)
  full_N/                os 9 CSV da release completa (só leitura, fora do Git)
  validation_output/
    development/         run_record.json e issues.csv (criados ao executar)
    full/
```

Os resultados ficam junto dos dados, mas numa pasta própria. Assim nunca se misturam com os ficheiros entregues pelo banco.

**Os dados nunca entram na imagem.** São montados em `/input` (só leitura) e os resultados saem por `/output`. A mesma imagem serve para `development_N` e para `full_N`.

Os argumentos seguem a convenção do validador da aula P2:

| Argumento | Valor por omissão (`CMD`) | Significado |
|---|---|---|
| `--input` | `/input` | Pasta com os 9 CSV. Na P2 era um ficheiro; aqui é uma pasta, porque a release tem 9 ficheiros. |
| `--output-dir` | `/output` | Pasta onde ficam os resultados |
| `--run` | `development` | Nome da execução; os resultados ficam em `<output-dir>/<run>/` |
| `--cutoffs` | `2026-02-01T08:00:00Z 2026-02-02T08:00:00Z` | C1 e C2, para contar as linhas entregues até cada um |
| `--max-issues` | `5000` | Máximo de linhas no `issues.csv` por tabela e verificação (as contagens no recibo são sempre completas) |

Qualquer argumento passado depois do nome da imagem substitui o `CMD` inteiro, por isso é preciso repetir os três obrigatórios.

## Como executar

Na raiz do projeto, construir a imagem uma vez:

```bash
docker build -t bdcc-validator .
```

**Linux, macOS ou Codespaces:**

```bash
docker run --rm \
  -v "$PWD/BDCC_GROUP_N/development_N:/input:ro" \
  -v "$PWD/BDCC_GROUP_N/validation_output:/output" \
  bdcc-validator
```

**Windows (PowerShell):**

```powershell
docker run --rm `
  -v "${PWD}/BDCC_GROUP_N/development_N:/input:ro" `
  -v "${PWD}/BDCC_GROUP_N/validation_output:/output" `
  bdcc-validator
```

No Git Bash do Windows, pôr `MSYS_NO_PATHCONV=1` antes de `docker run`, para que `/input` não seja convertido num caminho do Windows.

Resultado: `BDCC_GROUP_N/validation_output/development/run_record.json` e `issues.csv`.

**Release completa:** montar `full_N` e mudar o nome da execução.

```powershell
docker run --rm `
  -v "$PWD/BDCC_GROUP_N/full_N:/input:ro" `
  -v "$PWD/BDCC_GROUP_N/validation_output:/output" `
  bdcc-validator --input /input --output-dir /output --run full
```

`full_N` não está no Git (ver `.gitignore`), por isso no Codespaces só existe `development_N`. A release completa valida-se localmente; demora uns minutos e mostra o progresso a cada milhão de linhas.

**Outros cutoffs** (se o dia D da release completa for outro): acrescentar `--cutoffs <C1> <C2>` ao comando acima.

Também corre sem Docker: `python validation/validate.py --input BDCC_GROUP_N/development_N --output-dir BDCC_GROUP_N/validation_output --run development`.

## O que é verificado

| Verificação | Gravidade | Porquê |
|---|---|---|
| Ficheiro em falta; cabeçalho diferente do esperado (nomes ou ordem) | error | Sem isto, nenhuma conta é fiável |
| Número de campos errado numa linha | error | Linha partida ou mal escapada |
| `delivery_id` que não existe no manifesto, ou que é de outra tabela | error | O filtro de cutoff depende do `delivered_at` do manifesto |
| Linhas por entrega diferentes de `declared_row_count` | error | Entrega incompleta ou a mais |
| `source_row_id` repetido | error | Perde-se a rastreabilidade |
| Campo obrigatório vazio | data_quality | Chaves, valores e datas não podem faltar. `bank_id` e `closed_at` podem (UNKNOWN; ticket aberto) |
| Inteiro inválido (por exemplo, `not_recorded`) | data_quality | Os valores são unidades menores inteiras |
| Timestamp ou data inválidos (por exemplo, `2026-99-99`) | data_quality | **Uma comparação de texto com o cutoff exclui estas linhas sem avisar** |
| Moeda fora de EUR e GBP | data_quality | As moedas nunca se misturam |
| Código inesperado (`event_type`, `refund_status`, `posting_type`, …) | warning | Um valor novo pode mudar as regras do fecho |
| Duplicado exato (*replay*) | data_quality | "A replay contributes once" |
| Conflito na mesma versão (mesma chave e versão, conteúdo diferente) | data_quality | Tem de ir para quarentena |
| Atribuições de terminal sobrepostas, ou `valid_from >= valid_to` | data_quality | A junção temporal tem de dar exatamente um banco |

O recibo também regista perfis que o relatório usa:
- linhas e chaves distintas;
- versões e códigos;
- valores vazios por coluna;
- referências com zeros à esquerda (prova de que tudo tem de ser lido como texto);
- linhas entregues até C1 e até C2.

**Código de saída:** `2` se houver algum `error`, `0` caso contrário. Os problemas `data_quality` são esperados nesta release: o validador encontra-os e o pipeline põe-nos em quarentena.

## Resultado em `development_N`

Estado: `PASS_WITH_FINDINGS`, 0 erros estruturais. Todas as entregas batem com o manifesto.

| Ficheiro | Verificação | Linhas |
|---|---|--:|
| gateway_requests | duplicado exato | 105 |
| processor_events | duplicado exato | 103 |
| processor_events | `amount_minor = not_recorded` | 39 |
| processor_events | conflito na mesma versão | 40 |
| processor_events | `effective_at = 2026-99-99T12:00:00Z` | 46 |
| reference_mappings | duplicado exato | 114 |
| refund_events | duplicado exato | 11 |
| settlement_lines | duplicado exato | 100 |

Também ficam registados, sem serem erros: 10 lançamentos sem `bank_id` e 7 500 tickets abertos sem `closed_at`.

## Como isto alimenta o pipeline

- As contagens do `run_record.json` são a referência para o Silver. O Silver deteta ele próprio, com as mesmas regras, as linhas a remover (*replays*) e a pôr em quarentena (conflitos, valores e datas inválidos), e tem de chegar aos mesmos números (por exemplo, 9 523 conflitos na release completa). O `issues.csv` só guarda até 5 000 linhas de exemplo por verificação, por isso na release completa não é a lista completa. Em `development_N` está completo.
- `rows_delivered_by_cutoff` dá ao Databricks contagens de referência: o Bronze filtrado por C1 e C2 tem de ter os mesmos números.
- Os SHA-256 provam que o Databricks processou exatamente os mesmos ficheiros que foram validados.
