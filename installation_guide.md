# US House Elections Data Lakehouse — Installation and Reproduction Guide

**Project:** US House Elections Lakehouse (2018–2024)  
**Course:** I3 Data Engineering — Data Lakehouse Project  
**Institution:** Faculty of Sciences of Sfax  
**Authors:** Ons Mhiri , Emna Mnejja

> This guide enables you to install, configure, run, and verify the complete local lakehouse without assistance from the authors.

---

## 1. Scope and Delivered Environment

The project implements a Bronze / Silver / Gold lakehouse on a local laptop. It uses:

- **SeaweedFS 4.48** for S3-compatible object storage;
- **Delta Lake 1.6.6** for ACID tables, time travel, MERGE, schema evolution, and constraints;
- **DuckDB 2.0.0** for SQL transformations and analytics;
- **PyArrow 26.0.1** for Arrow/DuckDB/Delta data exchange;
- **Python 3.11–3.13** is stated in the project brief, but this repository declares `requires-python = ">=3.12"`; Python 3.12.3 was used for verification;
- **Docker 29.1.2** and **Docker Compose 5.0.0**;
- **uv 0.11.3** for Python environment and dependency management;
- **Apache Superset 4.1.1** as an optional visualization service.

Java and Apache Spark are not required.

## 2. Hardware and Operating System Requirements

### 2.1 Recommended hardware

| Resource | Minimum | Recommended |
|---|---:|---:|
| RAM | 8 GB | 16 GB |
| Free disk space | 10 GB | 25 GB or more |
| CPU | Dual-core | Quad-core |
| Internet | Required for installation | Required for installation |

The full precinct datasets require substantial storage. Keep Docker image and local SeaweedFS volume storage on a disk with at least 25 GB free.

### 2.2 Supported environments

- Windows 10/11 with Docker Desktop and WSL2;
- Linux distributions with Docker Engine and Docker Compose;
- macOS on Intel or Apple Silicon with Docker Desktop.

The commands below distinguish between Linux/macOS and Windows PowerShell where required.

## 3. Required Software

Install the following tools before starting.

| Software | Tested version | Verification command |
|---|---|---|
| Python | 3.12.3; project requires Python >=3.12 | `python --version` |
| uv | 0.11.3 | `uv --version` |
| Docker | 29.1.2 | `docker --version` |
| Docker Compose | 5.0.0 | `docker compose version` |
| Git | Any recent version | `git --version` |

Python packages are pinned in `pyproject.toml` and `requirements.txt`:

| Package | Version |
|---|---|
| `deltalake` | 1.6.6 |
| `duckdb` | 2.0.0 |
| `pyarrow` | 26.0.1 |
| `pandas` | 3.0.6 |
| `python-dotenv` / `dotenv` | Installed through project dependencies |

> Before submitting the guide, verify that the Python requirement in `pyproject.toml` matches the PDF's supported Python range. In the delivered repository, the effective requirement is Python >=3.12.

> On Windows, Docker Desktop must use WSL2 mode and be running before any `docker compose` command.

## 4. Retrieve the Project

### Linux or macOS

```bash
cd <desired-parent-folder>
git clone <repository-url> datalakehouse
cd datalakehouse
```

### Windows PowerShell

```powershell
cd <desired-parent-folder>
git clone <repository-url> datalakehouse
cd datalakehouse
```

Replace `<repository-url>` with the private repository URL provided by the project team.

## 5. Configure Python with uv

### Linux and macOS

```bash
uv python install 3.12
uv sync
```

### Windows PowerShell

```powershell
uv python install 3.12
uv sync
```

Verify the selected interpreter:

```bash
uv run python --version
```

The expected result is Python 3.12 or another supported Python 3.11–3.13 version.

## 6. Create the Environment File

Create a file named `.env` in the repository root.

Do not commit `.env`. It contains local credentials and service configuration.

```dotenv
S3_ENDPOINT=http://localhost:8333
AWS_ACCESS_KEY_ID=lakekey
AWS_SECRET_ACCESS_KEY=lakesecret123
AWS_REGION=us-east-1
S3_BUCKET=lakehouse
SUPERSET_SECRET_KEY=lakehouse_superset_secret_key_2026_dev
```

### Windows PowerShell

```powershell
@"
S3_ENDPOINT=http://localhost:8333
AWS_ACCESS_KEY_ID=lakekey
AWS_SECRET_ACCESS_KEY=lakesecret123
AWS_REGION=us-east-1
S3_BUCKET=lakehouse
SUPERSET_SECRET_KEY=lakehouse_superset_secret_key_2026_dev
"@ | Set-Content -Encoding utf8 .env
```

Keep the access key and secret consistent across `docker-compose.yaml` and the `.env` file.

## 7. Start SeaweedFS and Optional Superset

Start the SeaweedFS service from the repository root:

```bash
docker compose up -d seaweedfs
```

Verify the running containers:

```bash
docker compose ps
```

The following services and ports should be available:

| Service | URL / port | Purpose |
|---|---|---|
| SeaweedFS S3 endpoint | `http://localhost:8333` | Object storage used by Delta tables |
| SeaweedFS volume service | `23646` | SeaweedFS storage communication |
| Superset, optional | `http://localhost:8088` | Visualization dashboard |

Test Docker connectivity:

```bash
curl -I http://localhost:8333
```

On Windows PowerShell, `curl` may be an alias. Use:

```powershell
Invoke-WebRequest -Uri http://localhost:8333 -Method Head
```

## 8. Verify the Repository Layout

The following directories and files must exist:

```text
datalakehouse/
├── data/landing/
│   ├── 2018/
│   ├── 2020/
│   ├── 2022/
│   ├── 2024/
│   ├── candidate_profiles/
│   ├── corrections/
│   └── reference/
├── docs/
├── src/
│   ├── ingest_bronze.py
│   ├── build_silver.py
│   ├── build_gold.py
│   ├── build_gold_star.py
│   ├── build_gold_finance.py
│   ├── demos/
│   └── gold/
├── docker-compose.yaml
├── pyproject.toml
├── requirements.txt
├── report.md
└── README.md
```

The landing zone must contain the 2018, 2020, 2022, and 2024 election data folders. Do not move the simulated 2022 correction file into a normal election-year folder; the file belongs in `data/landing/corrections/`.

## 9. Build the Bronze Layer

Run all commands from the repository root.

```bash
PYTHONPATH=src uv run python src/ingest_bronze.py
```

This script:

1. reads source files from `data/landing/`;
2. normalizes column names;
3. stores source values as text in Bronze;
4. adds `_source_file`, `_ingested_at`, and `_batch_id`;
5. creates or appends partitioned Delta tables;
6. makes repeated ingestion idempotent for the same batch.

Expected Bronze table names:

- `bronze.medsl_house_district`
- `bronze.medsl_house_precinct`
- `bronze.fec_webl`
- `bronze.census_state`
- `bronze.census_county`
- `bronze.synthetic_candidate_profiles`

### 9.1 Windows PowerShell commands

Set the source directory once for the PowerShell session:

```powershell
$env:PYTHONPATH = "src"
```

Run the pipeline with the following commands:

```powershell
uv run python src/ingest_bronze.py
```

### 9.2 Linux and macOS commands

Linux and macOS use `PYTHONPATH=src` as shown in the sections below.

## 10. Build the Silver Layer

Build every Silver source:

```bash
PYTHONPATH=src uv run python src/build_silver.py
```

Build only one source when debugging:

```bash
PYTHONPATH=src uv run python src/build_silver.py --only reference
PYTHONPATH=src uv run python src/build_silver.py --only district
PYTHONPATH=src uv run python src/build_silver.py --only fec
PYTHONPATH=src uv run python src/build_silver.py --only precinct
```

Silver transformations:

- cast and normalize source values;
- generate `dwh_row_id` where required;
- apply quality rules;
- write valid rows to Silver tables;
- write rejected rows to matching `_quarantine` tables;
- add `dwh_processed_at` processing metadata.

A normal run prints row counts for valid and quarantined data. Preserve this terminal output in the project deliverables.

## 11. Build the Gold Layer

Build the core Gold reports:

```bash
PYTHONPATH=src uv run python src/build_gold.py
```

Build the star-schema dimensions and facts:

```bash
PYTHONPATH=src uv run python src/build_gold_star.py
```

Build the finance-versus-results reports:

```bash
PYTHONPATH=src uv run python src/build_gold_finance.py
```

The main tables are:

- `gold.report_party_share_state_year`;
- `gold.report_district_race`;
- `gold.report_county_party_share`;
- `gold.report_finance_vs_result`;
- `gold.report_finance_match_quality`;
- nine `gold.dim_*` tables;
- three `gold.fact_*` tables.

To force recalculation:

```bash
PYTHONPATH=src uv run python src/build_gold.py --years 2022
PYTHONPATH=src uv run python src/build_gold_star.py --all
PYTHONPATH=src uv run python src/build_gold_finance.py --all
```

Gold writes are partitioned by `year` where applicable and use an overwrite predicate instead of replacing all previously calculated partitions.

### 11.1 Windows PowerShell commands

Set the source directory once for the PowerShell session:

```powershell
$env:PYTHONPATH = "src"
```

Run the complete pipeline with the following commands:

```powershell
uv run python src/ingest_bronze.py
uv run python src/build_silver.py
uv run python src/build_gold.py
uv run python src/build_gold_star.py
uv run python src/build_gold_finance.py
uv run python src/demos/run_all.py --yes
```

### 11.2 Linux and macOS commands

Linux and macOS use `PYTHONPATH=src` as shown in the sections below.

## 12. Run and Verify the Analysis Queries

The generated query results are saved in:

```text
src/docs/results/
├── q1_party_share_by_election_type.csv
├── q2_party_changes_by_cycle.csv
├── q3_closest_races.csv
└── q4_county_rep_share_change.csv
```

Connect with a DuckDB-compatible client or execute the SQL inside the project scripts. Verify at least:

1. party shares by State and election cycle;
2. district winners and margins;
3. party changes between consecutive cycles;
4. Republican vote-share changes by county;
5. campaign finance matched to election results;
6. match-quality rates by year.

A successful run creates or updates Delta tables and writes lineage records to `meta.meta_lineage_log`.

## 13. Run the Six Lakehouse Demonstrations

Run all demonstrations:

```bash
PYTHONPATH=src uv run python src/demos/run_all.py --yes
```

The recommended order is:

1. schema evolution;
2. correction and MERGE audit;
3. GDPR erasure;
4. constraint and atomicity;
5. Delta history;
6. compacting and Z-order.

Run one demonstration on Linux/macOS or Windows where `<number>` is from 1 to 6:

```bash
PYTHONPATH=src uv run python src/demos/run_all.py --only <number>
```

For example, run the constraint demonstration:

```bash
PYTHONPATH=src uv run python src/demos/run_all.py --only 4
```

The demos print terminal evidence and also save text/CSV results in `docs/demos/`.

### Important demo notes

- Demo 2 uses a **simulated**, explicitly announced correction batch.
- Demo 3 uses synthetic candidate profiles, not real people.
- Demo 4 attempts an invalid write and must leave the table version unchanged.
- Demo 5 reads Delta transaction history.
- Demo 6 compacts only the selected precinct partition by default.

## 14. Optional: Start Apache Superset

Export Gold reports for the Superset environment:

```bash
PYTHONPATH=src uv run python src/gold/export_superset.py
```

Then start Superset:

```bash
docker compose up -d superset
```

Open `http://localhost:8088`.

The current development service may require initial configuration and credentials. Do not expose this local service publicly.

## 15. Stopping and Cleaning Up

Stop containers without deleting data:

```bash
docker compose stop
```

Restart containers:

```bash
docker compose start
```

Stop containers and remove containers and networks:

```bash
docker compose down
```

Delete all SeaweedFS and Superset Docker volumes, including stored lakehouse data:

```bash
docker compose down -v
```

Use the volume-deletion command only when a clean rebuild is intentional.

## 16. Troubleshooting

### SeaweedFS is unreachable

```bash
docker compose ps
docker compose logs seaweedfs
```

Verify that the S3 endpoint is `http://localhost:8333` and restart the service:

```bash
docker compose restart seaweedfs
```

### Environment variables are missing

A missing `S3_BUCKET`, `S3_ENDPOINT`, or AWS credential error usually means `.env` is absent or malformed.

Verify values without publishing credentials:

```bash
uv run python -c "import os; from dotenv import load_dotenv; load_dotenv(); print({k: bool(os.getenv(k)) for k in ('S3_BUCKET','S3_ENDPOINT','AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY')})"
```

The result should show `True` for every required variable.

### Python dependencies fail to install

```bash
uv python install 3.12
uv sync --reinstall
```

Confirm package versions:

```bash
uv run python -c "import deltalake, duckdb, pyarrow; print(deltalake.__version__, duckdb.__version__, pyarrow.__version__)"
```

Expected versions are 1.6.6, 2.0.0, and 26.0.1.

### A Delta table already exists

The Bronze ingestion script removes and reloads the matching `_batch_id`. Silver rebuilds or merges the selected batch. Gold rebuilds the selected partition. This is intentional and repeatable.

### Docker uses insufficient memory

1. open Docker Desktop settings;
2. increase memory to at least 8 GB;
3. restart Docker;
4. rerun `docker compose up -d seaweedfs`.

### Port 8333 is already in use

Stop the process currently using port 8333, or change the SeaweedFS port in `docker-compose.yaml` and update `S3_ENDPOINT` and `.env` consistently.

## 17. Reproduction Checklist

Before declaring the installation complete, verify:

- [ ] Python 3.11–3.13 is installed, and the tested Python 3.12 environment works;
- [ ] uv, Docker, and Docker Compose versions are available;
- [ ] `.env` exists locally and is not committed;
- [ ] SeaweedFS is running;
- [ ] Bronze tables exist for the four real election cycles;
- [ ] Silver tables and quarantine tables exist;
- [ ] Gold dimension, fact, and report tables exist;
- [ ] lineage is recorded in `meta.meta_lineage_log`;
- [ ] all CSV results can be opened from `src/docs/results/`;
- [ ] all six demonstrations can be reproduced;
- [ ] terminal outputs or screenshots are saved for the presentation;
- [ ] no real personal data is used in GDPR demonstrations.

## 18. Security and Reproducibility Notes

- Never commit `.env`, Docker secrets, or private credentials.
- Use synthetic candidate profiles for erasure demonstrations.
- Rebuild data only from the committed landing files.
- Announce any correction demonstration as simulated.
- Preserve the Delta history needed for time-travel comparisons.
- The `VACUUM` demonstration is destructive for old Delta versions and must be run only during the intended lakehouse demo.
- Back up the Docker volume before destructive demonstrations.

## 19. References

- MIT Election Data and Science Lab: https://electionlab.mit.edu/data
- Federal Election Commission: https://www.fec.gov/data/
- US Census Bureau: https://www.census.gov/geographies/reference-files.html
- Delta Lake and delta-rs documentation
- DuckDB documentation
- Apache Arrow / PyArrow documentation
- SeaweedFS documentation
- Docker and Docker Compose documentation
- uv documentation
- Apache Superset documentation
- Regulation (EU) 2016/679, Article 17 — right to erasure
