# US House Elections Lakehouse (2018–2024)

A **Bronze / Silver / Gold lakehouse** built on open table formats, integrating US House election results, campaign finance and census data across four election cycles (2018, 2020, 2022, 2024).

The pipeline ingests **3.6M+ precinct-level records**, validates them with explicit data-quality rules, isolates bad rows in quarantine tables, and exposes an analytics-ready **fact constellation** queryable through SQL.

> Academic project, Data Engineering program, Faculty of Sciences of Sfax.

---

## Why this project

Election data is scattered across sources with different grains, keys and quality levels: precinct results, candidate finance filings, district demographics. This project shows how to turn them into a single trustworthy analytical layer, with:

- **Incremental loads** (Delta Lake `MERGE`), so reruns never duplicate data
- **Data-quality checks** with a **quarantine** table instead of silently dropping rows
- **Lineage logging**, so every Silver/Gold row can be traced to its source batch
- **Conformed dimensions** shared by several fact tables

---

## Architecture

```
 MIT Election Lab ─┐
 FEC finance ──────┼──►  BRONZE  ──►  SILVER  ──►  GOLD
 Census ───────────┘     raw,         cleaned,      fact constellation
                         as ingested  validated     (star schemas sharing
                                      + quarantine   conformed dimensions)
                                           │
                                           └──► quarantine tables + lineage log
```

| Layer | Purpose | Format |
|---|---|---|
| **Bronze** | Raw data exactly as received, plus load metadata | Delta Lake |
| **Silver** | Typed, cleaned, validated, one row per district/candidate; rejected rows go to quarantine | Delta Lake |
| **Gold** | Dimensional model for analysis | Delta Lake |

Storage is S3-compatible (**SeaweedFS**). **DuckDB** runs the transformations and **PyArrow** moves data between DuckDB and Delta Lake.

---

## Data sources

| Source | Content |
|---|---|
| [MIT Election Data + Science Lab](https://electionlab.mit.edu/) | Precinct-level US House results |
| [FEC](https://www.fec.gov/data/) | Campaign finance |
| US Census | District demographics |

---

## Data quality

Each Silver build applies validation rules. Rows that fail go to a quarantine table with the name of the rule they broke, so nothing disappears silently.

| Rule | Meaning |
|---|---|
| `R2_invalid_candidate_votes` | Candidate vote count is invalid |
| `R3_votes_exceed_total` | Candidate votes exceed the total votes recorded |

<!-- TODO: add R1 and any other rules from build_silver.py -->

### Latest Silver build

| Cycle | Silver rows | Quarantined | Rule triggered |
|---|---|---|---|
| 2018 | 1,359 | 0 | – |
| 2020 | 1,466 | 1 | `R2_invalid_candidate_votes` |
| 2022 | 1,349 | 0 | – |
| 2024 | 1,351 | 2 | `R3_votes_exceed_total` |

---

## Gold model

A **fact constellation**: several fact tables sharing conformed dimensions, so results, competitiveness and campaign finance can be analyzed together.

<!-- TODO: replace with your actual tables -->
| Type | Tables |
|---|---|
| Facts | election results, campaign finance |
| Dimensions | district, candidate, party, election cycle |

Example questions it answers with plain SQL:

- Which districts were the most competitive in each cycle?
- How does campaign spending relate to vote share?
- How did the margin in a district change from 2018 to 2024?

---

## Tech stack

| | |
|---|---|
| Language | Python (managed with [uv](https://github.com/astral-sh/uv)) |
| Table format | Delta Lake |
| Engine | DuckDB, SQL |
| Interchange | PyArrow |
| Object storage | SeaweedFS (S3 API) |
| Packaging | Docker |

---

## Getting started

### Prerequisites

- Python 3.11+ and [uv](https://github.com/astral-sh/uv)
- Docker

### Setup

```bash
git clone <repo-url>
cd datalakehouse
uv sync
```

### Start storage

```bash
docker compose up -d     # SeaweedFS (S3-compatible)
```

### Run the pipeline

```bash
cd src
uv run python3 build_bronze.py   # raw ingestion
uv run python3 build_silver.py   # cleaning + quality rules + quarantine
uv run python3 build_gold.py     # dimensional model
```

<!-- TODO: adjust script names and add any config / .env step -->

---

## Project structure

```
datalakehouse/
├── src/
│   ├── build_bronze.py
│   ├── build_silver.py      # validation rules, quarantine, MERGE loads
│   └── build_gold.py
├── docker-compose.yml
└── pyproject.toml
```

<!-- TODO: update to match the real tree -->

---

## Roadmap

- [ ] Finish Gold layer and example analytics queries
- [ ] Add dashboards on top of Gold
- [ ] Add automated tests for each quality rule

---

## Author

**Emna Mnejja**, Data Engineering student
[GitHub](https://github.com/EmnaMnejja6) · [LinkedIn](https://www.linkedin.com/in/emna-mnejja/)