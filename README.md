# Pipeline de Coleta de Dados — CI em Projetos ML/non-ML

Replicação do estudo **Bernardo et al. (2024) "How do Machine Learning Projects use Continuous Integration Practices?"** usando o dataset de Gonzalez et al. (2020).

---

## Dataset bruto (`data-MLverse-MSR20/`)

Os CSVs brutos do dataset de Gonzalez et al. (2020) (MSR'20 MLverse) somam ~3 GB e **não são versionados** neste repositório (ver `.gitignore`). Para rodar `prepare_input.py`, obtenha o dataset original na fonte publicada pelos autores e extraia-o na pasta `data-MLverse-MSR20/` na raiz do projeto.

---

## Estrutura do projeto

```
engenharia_soft/
├── .env                    ← GITHUB_TOKEN configurado
├── requirements.txt
├── utils.py                ← Sessão GitHub + rate limit + paginação
├── prepare_input.py        ← Lê dataset e gera os CSVs de entrada
├── filter_projects.py      ← Filtra projetos pelos 5 critérios
├── collect_metrics.py      ← Coleta métricas mensais
├── main.py                 ← Orquestrador
├── input/
│   ├── ml_projects.csv     ← 5.224 projetos ML (Applied + Tool)
│   └── nonml_projects.csv  ← 4.101 projetos non-ML
└── output/                 ← gerado durante execução
    ├── filter_checkpoint.csv
    ├── projects_filtered.csv
    └── metrics_monthly.csv
```

---

## Como rodar

> **Arch / Manjaro:** o `pip` global é bloqueado pelo sistema. Use um virtualenv.

**1. Criar e ativar o ambiente virtual (apenas na primeira vez)**

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Nas próximas execuções, só ativar o ambiente**

```bash
source .venv/bin/activate
```

**3. Executar o pipeline**

```bash
python main.py
```

**Ou etapa por etapa:**

```bash
python main.py --step prepare
python main.py --step filter
python main.py --step collect
python main.py --log DEBUG
```

---

## Decisões de implementação

| Critério | Implementação |
|---|---|
| `pushed_at` | `>= 2023-01-01` sem limite superior — projetos ativos em 2026 estiveram ativos em 2023–2025 também |
| Workflow CI | trigger `push`/`pull_request` **E** keyword em job/step |
| Rate limit | Aguarda automaticamente pelo header `X-RateLimit-Reset` |
| Checkpoint | Salva resultado por projeto; retoma de onde parou se interrompido |
| Paginação de runs | Limita a 200 páginas (20k runs) para evitar erros 500 da API em repos gigantes |
| LOC | CodeTabs API → small ≤ 10k / medium ≤ 100k / large > 100k |
| Cobertura | Tenta Coveralls → CodeCov (uma vez por projeto, repetida em todos os meses) |

---

## Critérios de filtragem (`filter_projects.py`)

Aplicados nessa ordem:

1. `pushed_at >= 2023-01-01` (campo da API do GitHub)
2. Pelo menos 1 arquivo `.yml`/`.yaml` em `.github/workflows/`
3. Pelo menos 1 workflow classificado como CI:
   - trigger `push` ou `pull_request`
   - nome de job ou step contém: `test`, `build`, `ci`, `continuous integration`
4. Pelo menos **100 runs** de CI no total
5. Pelo menos **6 meses** de histórico de runs (first\_run → last\_run ≥ 180 dias)

---

## Métricas coletadas (`collect_metrics.py`)

Por projeto, em intervalos mensais:

| Coluna | Descrição |
|---|---|
| `commit_activity` | Proporção de dias do mês com ao menos 1 commit (0–1) |
| `build_duration_median` | Mediana em minutos da duração de runs bem-sucedidos |
| `time_to_fix_median` | Mediana em horas para recuperar builds quebrados |
| `test_coverage` | % de cobertura via Coveralls ou CodeCov |

---

## Arquivos de saída

### `output/projects_filtered.csv`

| Coluna | Descrição |
|---|---|
| `repo` | owner/repo |
| `category` | ML ou non-ML |
| `size_category` | small / medium / large |
| `loc` | Total de linhas de código (CodeTabs) |
| `default_branch` | Branch padrão do repositório |
| `first_run_date` | Data do run de CI mais antigo |
| `last_run_date` | Data do run de CI mais recente |
| `months_of_history` | Meses de histórico de CI |
| `ci_workflow_ids` | IDs dos workflows de CI (separados por vírgula) |

### `output/metrics_monthly.csv`

| Coluna | Descrição |
|---|---|
| `repo` | owner/repo |
| `category` | ML ou non-ML |
| `year_month` | Mês de referência (YYYY-MM) |
| `commit_activity` | Proporção de dias com commit (0–1) |
| `build_duration_median` | Mediana da duração de builds em minutos |
| `time_to_fix_median` | Mediana do tempo de recuperação em horas |
| `test_coverage` | % de cobertura de testes |

