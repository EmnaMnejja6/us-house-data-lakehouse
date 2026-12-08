# Naming Conventions

Naming rules for the US House Elections Lakehouse (Delta tables on SeaweedFS, bronze → silver → gold).

> Adapted from the *Naming Conventions* of the SQL Data Warehouse project by Data With Baraa
> (https://github.com/DataWithBaraa/sql-data-warehouse-project/blob/main/02_docs/naming_conventions.md).
> Differences are listed in the last section.

## 1. General principles

- **snake_case**: lowercase letters and underscores only.
- **English** for all names.
- **No SQL reserved words** as object names.
- The layer is part of the storage path, not of the table name: `s3://lakehouse/<layer>/<table_name>`.

## 2. Source systems

| Prefix | Source system | Files |
|---|---|---|
| `medsl` | MIT Election Data + Science Lab | district returns, precinct returns |
| `fec` | Federal Election Commission | candidate summary files (`webl18/20/22/24.txt`) |
| `census` | US Census Bureau | state and county reference files |
| `synthetic` | Generated for the project | candidate profiles (used for the GDPR erasure demo) |

## 3. Table naming

### Bronze and silver: `<source_system>_<entity>`

The entity keeps the name of the original dataset. Bronze and silver use the same names.

| Table | Content |
|---|---|
| `medsl_house_district` | House results per candidate and district |
| `medsl_house_precinct` | House results per candidate and precinct |
| `fec_webl` | Campaign finance per candidate and cycle |
| `census_state` | State reference |
| `census_county` | County reference |
| `synthetic_candidate_profiles` | Synthetic candidate profiles |

Silver adds one quarantine table per source, named `<table>_quarantine` (for example `medsl_house_district_quarantine`). It holds rejected rows and the violated rule.

### Gold: `<category>_<entity>`

| Prefix | Meaning | Tables |
|---|---|---|
| `dim_` | Dimension | `dim_election`, `dim_candidate`, `dim_party`, `dim_state`, `dim_district`, `dim_county`, `dim_precinct`, `dim_voting_mode`, `dim_date` |
| `fact_` | Fact | `fact_district_results`, `fact_precinct_results`, `fact_campaign_finance` |
| `report_` | Business aggregate | `report_party_share_state_year` (Q1), `report_district_race` (Q2, Q3), `report_county_party_share` (Q4), `report_finance_vs_result` (Q5) |

### Metadata tables

| Table | Content |
|---|---|
| `meta_batch_tracking` | Batches already processed (idempotence) |
| `meta_quality_log` | Rejected rows per rule and batch |
| `meta_lineage_log` | Source table version → target table version |
| `meta_table_catalog` | Auto-generated catalogue |
| `meta_erasure_register` | GDPR erasure requests (no personal data inside) |

## 4. Column naming

- **Source columns** keep their original name, lowercased, with spaces and symbols replaced by `_`
  (for example `CAND_OFFICE_ST` → `cand_office_st`).
- **Surrogate keys**: `<table_name_without_prefix>_key` (for example `candidate_key` in `dim_candidate`).
  Original source identifiers are kept next to them (for example `fec_cand_id`).
- **Foreign keys** use the same name as the key they reference (`candidate_key` in the facts).
- **Booleans** start with `is_` (`is_winner`, `is_writein`, `is_total_mode_row`).
- **Derived columns** describe their content (`margin_pct`, `total_valid_votes`, `party_simplified`).

### Technical columns

| Column | Layer | Meaning |
|---|---|---|
| `_source_file` | bronze | Original file name |
| `_ingested_at` | bronze | Ingestion timestamp (UTC) |
| `_batch_id` | bronze (partition key) | Batch = election year |
| `dwh_<name>` | silver and gold | Any extra system-generated column (for example `dwh_processed_at`) |

## 5. Scripts

| Script | Role |
|---|---|
| `src/ingest_bronze.py` | Landing → bronze |
| `src/build_silver.py` | Bronze → silver |
| `src/build_gold.py` | Silver → gold |

## 6. Differences from the original convention

- The three bronze technical columns keep the `_` prefix (`_source_file`, `_ingested_at`, `_batch_id`) because the project brief requires these exact names. The `dwh_` prefix is used for any additional technical column.
- Gold has three categories (`dim_`, `fact_`, `report_`) as in the original, plus `meta_` tables for governance, which the brief requires.
- Table names are Delta tables in object storage, not SQL Server schemas, so the layer is in the path instead of the schema.