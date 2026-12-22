# Databricks Unity Catalog Ontology Agents
![Build Status](https://github.com/RohinMahesh/medium-databricks-unity-ontology-agents/actions/workflows/ci.yaml/badge.svg)

> **Companion code for the Medium article _Valid SQL, Wrong Answer: Giving Genie Agents Business Context with Unity Ontology_.** The article explains the ideas and the results. This repository is the code behind them, so you can rerun everything in your own workspace.

## Table of Contents

- [Reading the Article Alongside the Code](#reading-the-article-alongside-the-code)
- [Overview](#overview)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Key Features](#key-features)
- [Setup](#setup)
- [Running the Scripts](#running-the-scripts)
- [Benchmark](#benchmark)
- [Testing](#testing)
- [Code Quality](#code-quality)

---

## Reading the Article Alongside the Code

Each section of the article maps to a place in the repository:

| Article section | Where to look |
|---|---|
| The Data | [create_data.py](run_scripts/create_data.py), [tables.py](medium_databricks_unity_ontology_agents/specs/tables.py) |
| Domains | [domains/](medium_databricks_unity_ontology_agents/domains/), [specs/domains.py](medium_databricks_unity_ontology_agents/specs/domains.py) |
| Pages | [pages/](medium_databricks_unity_ontology_agents/pages/), [specs/pages.py](medium_databricks_unity_ontology_agents/specs/pages.py) |
| Metric Views | [metrics/](medium_databricks_unity_ontology_agents/metrics/), [specs/views.py](medium_databricks_unity_ontology_agents/specs/views.py) |
| How the Pieces Fit Together | [create_ontology.py](run_scripts/create_ontology.py), [orchestration/ontology.py](medium_databricks_unity_ontology_agents/orchestration/ontology.py) |
| Genie Agents and the system prompt | [create_agents.py](run_scripts/create_agents.py), [utils/prompts.py](medium_databricks_unity_ontology_agents/utils/prompts.py), [specs/agents.py](medium_databricks_unity_ontology_agents/specs/agents.py) |
| Connecting the Ontology with MCP | `GENIE_MCP_CONNECTION_NAME` in [constants.py](medium_databricks_unity_ontology_agents/utils/constants.py) and `mcp_connections` in [create_agents.py](run_scripts/create_agents.py) |
| Evaluation (golden dataset and harness) | [data/benchmark.sql](data/benchmark.sql), [data/benchmark.csv](data/benchmark.csv), [evaluate_agents.py](run_scripts/evaluate_agents.py), [orchestration/evaluation.py](medium_databricks_unity_ontology_agents/orchestration/evaluation.py) |

**Terminology.** The article calls the two agents the *raw data agent* and the *ontology agent*. In the code they are **Agent A** (`Bakehouse Vocabulary A`) and **Agent B** (`Bakehouse Vocabulary B`).

**Want to try it quickly?** Follow [Setup](#setup), then run the four scripts in [Running the Scripts](#running-the-scripts). To see the core idea without running anything, compare a metric view such as [customer_metrics.yaml](medium_databricks_unity_ontology_agents/metrics/customer_metrics.yaml) with the glossary entry in [pages/sales.md](medium_databricks_unity_ontology_agents/pages/sales.md).

### Headline results from the article

| Category | Questions | Raw data agent (A) | Ontology agent (B) |
|---|---:|---:|---:|
| Control | 10 | 10 | 10 |
| Jargon | 15 | 1 | 15 |
| Cross-table | 10 | 3 | 10 |
| Synonym | 10 | 2 | 10 |
| Undefined | 5 | 1 | 1 |
| **Overall** | **50** | **34%** | **92%** |

Results come from a single run per question on one data snapshot, so exact scores may shift when you rerun. The article discusses what these numbers do and do not show. Note that the metric views produced the numeric gains, and the MCP connector was not called for any of the 45 numeric questions.

---

## Overview

This project tests whether a business ontology in Unity Catalog helps Genie agents answer questions that use company-specific terms. It provisions the ontology as code, deploys two Genie agents over the same data, and compares them:

- **Unity Catalog Domains** — each business area is a Domain built on a governed tag (`bakehouse_sales`, `bakehouse_feedback`)
- **Glossary Pages** — each Domain owns a page that defines its terms in plain language (Franchise Loyalist, Quiet Franchise, Deep Feedback)
- **Metric Views** — YAML-defined views encode each definition as a measure or dimension, and are tagged to their Domain
- **Genie Agents** — **Agent A** queries the four raw tables; **Agent B** queries the five metric views and also has the ontology attached through the `system.ai.genie_one_mcp` MCP connector. Both receive the same instructions, questions and SQL warehouse
- **Databricks SDK** — every asset is created through the SDK, and reruns update assets to match the files in this repository
- **Bakehouse sample data** — customers, transactions, franchises and reviews are copied from `samples.bakehouse` into `medium_articles.bakehouse`

The comparison measures the combined effect of curated views, business metadata and ontology search. It cannot isolate the contribution of domain tags. Attaching a metric view does not give an agent the pages in its Domain, which is why Agent B also gets the MCP connector. The evaluation logs tool calls, so you can check whether the ontology was actually searched.

The ontology lives in files:
1. Domain YAML sets the governed tag key and description
2. Glossary Markdown sets the page title, description and body
3. Metric YAML sets the view definition, with comments and synonyms on each measure
4. `create_ontology.py` pushes all three to Databricks, and `create_agents.py` deploys the agents

---

## Architecture

The project separates *what* an asset is from *how* it is provisioned. Each Databricks resource is a spec with `find()` and `create()` methods, and an orchestrator runs specs in dependency order:

```
┌────────────────────────────────────────────────────────────┐
│                        Entry Points                        │
│   run_scripts/create_data.py  create_ontology.py           │
│   create_agents.py                                         │
└──────────────────────────┬─────────────────────────────────┘
                           │
┌──────────────────────────▼─────────────────────────────────┐
│                    Orchestration Layer                     │
│  data.py       SampleDataCreation                          │
│  ontology.py   DatabricksUnityOntology                     │
│                (domains → metric views → pages)            │
│  agents.py     DatabricksGenieAgents                       │
└──────────────────────────┬─────────────────────────────────┘
                           │
┌──────────────────────────▼─────────────────────────────────┐
│                         Spec Layer                         │
│  specs/tables.py   SampleDataSpec                          │
│  specs/domains.py  DomainSpec                              │
│  specs/views.py    MetricViewSpec                          │
│  specs/pages.py    PageSpec                                │
│  specs/agents.py   GenieAgentSpec                          │
│  (all extend model/semantic.py SemanticSpec)               │
└──────────────────────────┬─────────────────────────────────┘
                           │
┌──────────────────────────▼─────────────────────────────────┐
│                      Databricks SDK                        │
│  Unity Catalog · Domains · Tag Policies · Knowledge Pages  │
│  SQL Warehouse · Genie Agents                              │
└────────────────────────────────────────────────────────────┘
```

Assets are created in dependency order: Domains first, then Metric Views (which are tagged with the Domain), then Pages (which belong to the Domain). Agents come last because Agent B reads the metric views.

---

## Project Structure

```
medium-databricks-unity-ontology-agents/
├── medium_databricks_unity_ontology_agents/
│   ├── domains/
│   │   ├── sales.yaml               # Governed tag key + description for the sales Domain
│   │   └── feedback.yaml            # Governed tag key + description for the feedback Domain
│   ├── pages/
│   │   ├── sales.md                 # Sales glossary (front matter + title + body)
│   │   └── feedback.md              # Feedback glossary
│   ├── metrics/
│   │   ├── sales_metrics.yaml       # sales_line_metrics view
│   │   ├── basket_metrics.yaml      # basket_metrics view
│   │   ├── customer_metrics.yaml    # customer_metrics view
│   │   ├── review_metrics.yaml      # feedback_metrics view
│   │   └── franchise_metrics.yaml   # franchise_metrics view
│   ├── model/
│   │   ├── semantic.py              # SemanticSpec — workspace client, SQL execution, find/create contract
│   │   └── orchestrators.py         # OrchestratorAsset — create_assets() contract
│   ├── specs/
│   │   ├── tables.py                # SampleDataSpec — copies Bakehouse tables
│   │   ├── domains.py               # DomainSpec — governed tag + Domain
│   │   ├── views.py                 # MetricViewSpec — metric view + Domain tag
│   │   ├── pages.py                 # PageSpec — glossary page
│   │   └── agents.py                # GenieAgentSpec — Genie agent definition + verification
│   ├── orchestration/
│   │   ├── data.py                  # SampleDataCreation
│   │   ├── ontology.py              # DatabricksUnityOntology
│   │   ├── agents.py                # DatabricksGenieAgents
│   │   ├── evaluation.py            # GenieEvaluation — asks and scores benchmark questions
│   │   ├── benchmark.py             # GenieBenchmark — loads the answer key, runs both agents, saves the report
│   │   └── tracking.py              # MlflowTracker — logs a finished report to Databricks MLflow
│   └── utils/
│       ├── constants.py             # Timeouts, agent names and descriptions
│       ├── file_paths.py            # Table mapping, ONTOLOGY_FILES, agent source tables
│       ├── helpers.py               # Logging and YAML/Markdown asset loading
│       └── prompts.py               # Shared Genie system prompt
├── run_scripts/
│   ├── create_data.py               # Copy Bakehouse data into Unity Catalog
│   ├── create_ontology.py           # Provision Domains, Metric Views and Pages
│   ├── create_agents.py             # Deploy Agent A and Agent B
│   └── evaluate_agents.py           # Run the benchmark and log it to MLflow
├── data/
│   ├── benchmark.sql                # Reference SQL computed from raw tables
│   └── benchmark.csv                # Answer key exported from benchmark.sql
├── tests/
│   └── medium_databricks_unity_ontology_agents/
│       ├── model/                   # SemanticSpec and orchestrator contracts
│       ├── orchestration/           # Data, ontology, agents and evaluation orchestrators
│       ├── specs/                   # Table, domain, view, page and agent specs
│       ├── utils/                   # Helpers
│       └── test_create_agents.py
├── .env-example                     # Environment variable template
├── .github/workflows/ci.yaml        # GitHub Actions CI pipeline
├── .pre-commit-config.yaml          # isort, black, ruff hooks
├── Makefile                         # Developer convenience commands
├── pyproject.toml                   # Package metadata and dependencies
├── pytest.ini                       # Test discovery configuration
└── .python-version                  # Pinned Python version (3.12.13)
```

---

## Key Features

### Ontology as Code

Every ontology asset has a source file in the repository, and the scripts make the workspace match the files.

| File | Becomes | Key fields |
|---|---|---|
| `domains/*.yaml` | A governed tag and a Unity Catalog Domain | `tag_key`, `description` |
| `pages/*.md` | A published glossary page in the Domain | Front matter `description`, first `#` heading as title, rest as body |
| `metrics/*.yaml` | A metric view tagged to the Domain | `source`, `dimensions`, `measures` with `comment` and `synonyms` |

`ONTOLOGY_FILES` in [file_paths.py](medium_databricks_unity_ontology_agents/utils/file_paths.py) links each Domain to its glossary and views. The `{namespace}` placeholder in metric YAML resolves to `medium_articles.bakehouse`.

| Domain | Metric views |
|---|---|
| `bakehouse_sales` | `sales_line_metrics`, `basket_metrics`, `customer_metrics` |
| `bakehouse_feedback` | `feedback_metrics`, `franchise_metrics` |

### Rerunnable Provisioning

You can change a domain, page or metric view and rerun `create_ontology.py` at any time. Each spec's `create()` finds the asset first and then creates or updates it.

| Asset | Matched by | On rerun |
|---|---|---|
| Governed tag | Tag key | An existing tag is left as is |
| Domain | Tag key | Description is updated if it differs |
| Metric view | Full name | Replaced with `CREATE OR REPLACE VIEW`, then the Domain tag is reapplied |
| Page | Title within the Domain | Body, description and published state are overwritten |
| Genie agent | Display name | Description and definition are overwritten |

Nothing is ever deleted. Renaming a tag key or page title creates a new asset and leaves the old one in place. Edits made in the Databricks UI to the fields above are overwritten, so the files are the source of truth.

### Two Agents, One Variable

[create_agents.py](run_scripts/create_agents.py) defines both agents with the same system prompt, description and warehouse. Only the data sources differ:

| Agent | Sources |
|---|---|
| **A** — `Bakehouse Vocabulary A` | The four raw tables: customers, transactions, franchises, reviews |
| **B** — `Bakehouse Vocabulary B` | The five metric views, plus the ontology through the MCP connector `system.ai.genie_one_mcp` |

Business definitions, synonyms and formulas live in the semantic resources. Only the question goes to Genie. The shared prompt in [prompts.py](medium_databricks_unity_ontology_agents/utils/prompts.py) contains no business definitions, so any difference comes from the ontology rather than the prompt. It also tells the agent to reply `Please define <term>?` for undefined terms instead of inventing a definition.

#### MCP connector notes

- Metric views are attached with `tables`, and the ontology is attached with `mcp_connections`. They do different jobs: tables are queried, the connector is searched.
- The connector exposes `ontology_search`, `ontology_get_asset_info` and `ontology_list_domains`.
- MCP tools only run in Agent mode, need a user identity (not a service principal), and can search every page the user can access, not only this project's.
- The API accepted this connector, but it did not appear in the connector list in our workspace and we did not find it documented for Genie Agents. Confirm support with Databricks before relying on it in production. After each deployment, `get_verified_agent_id` fetches the deployed definition and fails if it differs from the local specification.

### Sample Data

`SampleDataSpec` copies four tables from `samples.bakehouse` using `CREATE TABLE IF NOT EXISTS`. Rerunning fills missing tables and leaves existing rows unchanged. `TABLE_SPEC_MAPPING` in `file_paths.py` maps each source to its destination.

---

## Setup

### Prerequisites

- Python 3.12.13 (managed via `conda` or `.python-version`)
- A Databricks workspace with Unity Catalog, Domains and Genie agents enabled
- A personal access token for a user or service principal with the permissions listed below
- A running SQL warehouse the token can use

**Permissions**

| Step | What it needs |
|---|---|
| `create_data` | `SELECT` on `samples.bakehouse`; `CREATE CATALOG` on the metastore, or an existing `medium_articles` catalog with `CREATE SCHEMA`; `CREATE TABLE` on the schema |
| `create_ontology` — governed tags | Account-level `CREATE` on governed tags (account admins and workspace admins have it by default) |
| `create_ontology` — Domains and pages | Curator permission to create Domains (account-level `MANAGE DISCOVER`, or `MANAGE DOMAIN` on a specific Domain), and Page manager (`MANAGE PAGES`) to publish pages |
| `create_ontology` — metric views | `CREATE TABLE` and `USE SCHEMA` on the schema, `SELECT` on the source tables, and `ASSIGN` on each governed tag plus `APPLY TAG` on the view |
| `create_agents` | Permission to create Genie agents, `CAN USE` on the SQL warehouse, and `SELECT` on every table and view an agent reads |

The simplest setup is a workspace admin who owns the `medium_articles` catalog. The permission names come from the Databricks documentation on [governed tags](https://docs.databricks.com/aws/en/admin/governed-tags/manage-permissions) and [domains](https://docs.databricks.com/aws/en/uc-semantics/domains), and the curator privilege is spelled differently on some clouds. I haven't verified the minimum set against a locked-down account.

### 1. Clone and configure environment

```bash
git clone https://github.com/RohinMahesh/medium-databricks-unity-ontology-agents.git
cd medium-databricks-unity-ontology-agents
```

### 2. Create and activate the conda environment

```bash
conda create -n medium_databricks_unity_ontology_agents python=3.12
conda activate medium_databricks_unity_ontology_agents
```

### 3. Install dependencies

```bash
make install-dependencies
```

This installs the package in editable mode with the `dev` extra (pytest and the linting tools) and sets up the pre-commit hooks. Dependencies are managed in [pyproject.toml](pyproject.toml).

### 4. Configure environment variables

Copy `.env-example` to `.env` and fill in your values:

```bash
cp .env-example .env
```

```dotenv
# .env
DATABRICKS_HOST=https://your-workspace.cloud.databricks.com
DATABRICKS_TOKEN=your-personal-access-token
DATABRICKS_WAREHOUSE_ID=your-sql-warehouse-id
```

---

## Running the Scripts

Run the scripts from the repository root in this order:

```bash
python -m run_scripts.create_data       # 1. Copy Bakehouse data into medium_articles.bakehouse
python -m run_scripts.create_ontology   # 2. Provision Domains, Metric Views and Pages
python -m run_scripts.create_agents     # 3. Deploy Agent A and Agent B
python -m run_scripts.evaluate_agents   # 4. Compare the agents and log the run to MLflow
```

| Script | What it does |
|---|---|
| `create_data` | Creates the `medium_articles.bakehouse` namespace and copies `customers`, `transactions`, `franchises` and `reviews` |
| `create_ontology` | Creates the governed tags and Domains, replaces the five metric views, and publishes the two glossary pages |
| `create_agents` | Creates each agent if it does not exist, otherwise updates it (Agent B also gets the MCP connector), then verifies the deployed definition |
| `evaluate_agents` | Asks every benchmark question of both agents, scores the answers, saves a JSON report and logs the run to MLflow |

Every script can be rerun after you edit a YAML or Markdown file.

---

## Benchmark

`evaluate_agents` verifies that both agents match their local specification, asks each question in a fresh conversation, and scores the result Genie already computed. `GenieBenchmark` loads the answer key and saves the report, `GenieEvaluation` asks and scores, and `MlflowTracker` logs the run.

| CLI option | Python argument | Default |
| --- | --- | --- |
| `--cases` | `cases=Path("my.csv")` | `data/benchmark.csv` |
| `--repetitions 3` | `repetitions=3` | 1 |
| `--output` | `output=Path("reports/run.json")` | New timestamped JSON file in `reports/` |
| `--no-mlflow` | `tracker=None` | Log to MLflow |

Reports are saved to the Git-ignored `reports/` directory because they contain generated SQL and text.

### Viewing results in Databricks (MLflow)

Each run is logged to the MLflow experiment `/Users/<you>/genie-ontology-benchmark`. The experiment path is built from the current user, so nothing is hardcoded.

| Logged item | Contents |
|---|---|
| Parameters | Agent IDs, source tables, question count, repetitions |
| Metrics | Per agent: `accuracy`, `value_accuracy`, `mean_latency_seconds`, `consistency`, `errors`, plus `<agent>.<category>.accuracy` |
| `results.json` table | One row per attempt with the question, expected value, returned value, status, latency, generated SQL and text |
| Artifact | The full JSON report |

Open **Experiments** in the workspace, select the runs and choose **Compare** for the chart of Agent A against Agent B. Metrics that have no value, such as consistency with one repetition, are skipped instead of logged as zero.

### Calibrated definitions

The thresholds were calibrated on the sample data before comparing agents. The counts describe the sample snapshot ending May 17, 2024.

| Term | Rule | Qualifying |
| --- | --- | ---: |
| Power Buyer | At least 15 distinct transactions | 43 / 300 |
| Franchise Loyalist | At least 3 distinct transactions at one franchise | 35 / 300 |
| Globetrotter | Purchases in at least 5 franchise countries | 86 / 300 |
| Dormant Customer | Last purchase at least 3 calendar days before the latest sale | 57 / 300 |
| Frequent Cross-Border Buyer | At least 10 distinct purchases outside the customer's country | 134 / 300 |
| Quiet Franchise | At most 3 reviews in its busiest calendar month | 28 / 48 |
| Feedback Hotspot | At least 6 reviews in any calendar month | 20 / 48 |
| Long-form Review | At least 700 trimmed characters | 63 / 204 |
| Deep Feedback | At least 1,000 trimmed characters | 18 / 204 |

Every seller received feedback on the latest review day, and monthly peaks were either three or six. Quiet Franchises and Feedback Hotspots therefore partition this snapshot. Deep Feedback is a subset of long-form reviews.

### Question set

| Cases | Count | What to check |
| --- | ---: | --- |
| C01–C10 | 10 | Basic counts, amounts and aggregations |
| J01–J15 | 15 | Named business concepts and thresholds |
| X01–X10 | 10 | Country joins, franchise performance and feedback |
| S01–S10 | 10 | Alternate phrases for existing measures |
| U01–U05 | 5 | Requests for definitions of deliberately undefined terms |

For example, J03 (Franchise Loyalists) and S03 (repeat-location shoppers) have the same expected value. Treat paired questions as repeated probes of one definition when drawing conclusions.

### Preparing the answer key

1. Use the same session timezone for both agents and the reference query. The existing CSV is ready to use if the source snapshot and definitions are unchanged.
2. Run [benchmark.sql](data/benchmark.sql) as one read-only query. It computes answers directly from the raw tables. Export all rows with the headers `case_id,category,question,expected` to `data/benchmark.csv`.
3. If you change a rule, update its YAML, glossary and reference SQL together and regenerate the export before testing. Choose thresholds before seeing model performance.

### Scoring

- Numeric answers must match exactly. `value_accuracy` counts missing or invalid answers as misses.
- For undefined terms, the response must be “Please define <term>?” with no SQL, ignoring letter case.
- `mean_latency_seconds` measures Genie response time including result retrieval, excluding API failures.
- Consistency measures repeatable numeric results only.
- Generated SQL is saved for manual review, since a matching value can hide a query error. For example, C05 and C10 both return 48 on this snapshot, but C05 counts selling franchises and C10 counts franchises that received reviews.

One repetition costs 100 Genie requests. Each trial starts fresh and alternates which agent answers first. Keep reports private, since they contain SQL and text.

---

## Testing

```bash
python -m pytest
```

Test files mirror the source structure under `tests/medium_databricks_unity_ontology_agents/`. The Databricks workspace client is mocked, so the suite needs no credentials. The CI pipeline (`.github/workflows/ci.yaml`) runs the full test suite on every push and pull request.

---

## Code Quality

```bash
make lint-code    # runs isort + black + ruff
```

Pre-commit hooks enforce formatting and linting on every commit. Configuration lives in `.pre-commit-config.yaml`.
