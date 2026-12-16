# US House Elections Lakehouse (2018–2024)

## Context

The U.S. House of Representatives is renewed every two years, with midterm elections occurring between presidential elections. Election results vary by State, district, county, and voting method, while campaign-finance records provide a separate view of candidate resources. This project integrates 2018, 2020, 2022, and 2024 House election data to make party performance, district competitiveness, and campaign spending understandable over time.

> Academic project — I3 Data Engineering — Faculty of Sciences of Sfax.

## Installation

For hardware requirements, exact software versions, environment configuration, Docker commands, pipeline commands, Windows/PowerShell instructions, troubleshooting, and verification steps, see:

**[Installation and Reproduction Guide](installation_guide.md)**

## Election Cycle Timeline

![2018–2024 election cycle timeline](docs/images/time-scale.png)

## Problem Statement and Business Questions

**Problem statement:** How can an election analyst compare party performance, district competitiveness, and campaign spending across the 2018–2024 U.S. House cycles reliably, historically, and auditably?

| ID | Business Question |
|---|---|
| **Q1** | How did party vote shares evolve across States and presidential/midterm election years? |
| **Q2** | Which districts changed winning party, and how did their competitiveness change? |
| **Q3** | Which races had the closest winner-to-runner-up margins, and which were uncontested? |
| **Q4** | How did party support across counties and precincts change from 2018 to 2024? |
| **Q5** | How did campaign spending relate to candidate votes and election outcomes? |

## Lakehouse Architecture

![Lakehouse architecture](docs/images/lakehouse-architecture.png)

## Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| Environment manager | uv |
| Object storage | SeaweedFS 4.48 |
| Table format | Delta Lake via `deltalake==1.6.6` |
| SQL engine | DuckDB 2.0.0 |
| Memory interchange | PyArrow 26.0.1 |
| Containers | Docker and Docker Compose |
| Visualization | Apache Superset 4.1.1 |

## Data Sources

| Source | Data Provided |
|---|---|
| [MIT Election Data + Science Lab](https://electionlab.mit.edu/data) | U.S. House district and precinct election results |
| [Federal Election Commission](https://www.fec.gov/data/) | Candidate campaign-finance records |
| [US Census Bureau](https://www.census.gov/geographies/reference-files.html) | State and county reference data and FIPS codes |
| Project synthetic generator | Candidate profiles used for GDPR demonstration data |
| Project correction batch | Simulated 2022 district corrections for MERGE demonstrations |

## Detailed Data Flow

![Detailed lakehouse architecture and data flow](docs/images/architecture.png)

![Lakehouse technologies and tools](docs/images/technologies.png)

## Source Data Model

The entity-relationship diagram represents relationships in the raw source data before the Bronze, Silver, or Gold transformations.

![Source entity-relationship diagram](docs/images/E_R_diagram.drawio.png)

## Business Matrix

The bus matrix maps the five business questions to the facts and dimensions used for the analysis.

![Lakehouse business matrix](docs/images/bus_matrix.drawio.png)

## Medallion Architecture

| Layer | Purpose | Format and Location |
|---|---|---|
| **Landing** | Source files organized by cycle or batch | CSV / TXT under `data/landing/` |
| **Bronze** | Raw data retained as ingested, with technical metadata | Delta Lake in `s3://lakehouse/bronze/` |
| **Silver** | Typed, normalized, deduplicated, and quality-controlled data | Delta Lake in `s3://lakehouse/silver/` |
| **Gold** | Conformed dimensions, facts, and business aggregates | Delta Lake in `s3://lakehouse/gold/` |
| **Metadata** | Lineage, batch, quality, catalog, and erasure information | Delta Lake in `s3://lakehouse/meta/` |

## Bronze Tables

Bronze tables retain normalized source column names and add:

- `_source_file`: original source filename;
- `_ingested_at`: UTC ingestion timestamp;
- `_batch_id`: partition and batch identifier.

| Table | Source Content |
|---|---|
| `bronze.medsl_house_district` | Candidate results by district |
| `bronze.medsl_house_precinct` | Precinct-level election results |
| `bronze.fec_webl` | Candidate campaign-finance records |
| `bronze.census_state` | State names and FIPS codes |
| `bronze.census_county` | County names and FIPS codes |
| `bronze.synthetic_candidate_profiles` | Synthetic candidate profile records |

## Silver Tables and Quality Controls

Silver applies type conversion, key generation, deduplication, normalization, joins to reference data, derived columns, and explicit validation rules.

| Silver Table | Main Content |
|---|---|
| `silver.medsl_house_district` | District results with candidate votes and flags |
| `silver.medsl_house_precinct` | Precinct results with standardized vote modes |
| `silver.fec_webl` | Candidate finance with typed financial amounts |
| `silver.census_state` | Normalized state reference |
| `silver.census_county` | Normalized county reference |
| `silver.synthetic_candidate_profiles` | Validated synthetic candidate profiles |

Invalid rows are retained in matching `_quarantine` tables together with `rule_failed`.

### District quality rules

| Rule | Meaning |
|---|---|
| `R1_missing_key` | A required election or candidate key is missing |
| `R2_invalid_candidate_votes` | Candidate votes are missing or negative |
| `R3_votes_exceed_total` | Candidate votes exceed the reported total |
| `R4_unknown_state` | State cannot be validated against the Census reference |
| `R5_district_out_of_range` | District number is outside the valid range |
| `R6_duplicate_key` | The generated district/candidate key is duplicated |

### Precinct quality rules

| Rule | Meaning |
|---|---|
| `R1_missing_key` | Required precinct or candidate key is missing |
| `R2_invalid_votes` | Precinct votes are missing or negative |
| `R3_unknown_state` | State or FIPS code is unknown or inconsistent |
| `R4_unknown_county` | County cannot be validated against the Census reference |

### FEC and profile quality rules

FEC data is validated for candidate ID, incumbency code, financial totals, state, district, and report date. Synthetic profiles are validated for natural key, email, birth date, gender, and state.

## Gold Constellation

### Simplified Constellation Model

![Simplified Gold constellation](docs/images/constellation_simplified.drawio.png)

### Dimensions

| Table | Purpose |
|---|---|
| `dim_election` | Election year and presidential/midterm type |
| `dim_state` | Conformed State identifier |
| `dim_district` | Conformed congressional district |
| `dim_county` | Conformed county identifier |
| `dim_precinct` | Precinct and jurisdiction |
| `dim_party` | Simplified political-party values |
| `dim_candidate` | Candidate name and State |
| `dim_voting_mode` | Standardized election-vote mode |
| `dim_date` | FEC reporting date |

### Facts

| Table | Grain |
|---|---|
| `fact_district_results` | District / candidate / election |
| `fact_precinct_results` | Precinct / candidate / election |
| `fact_campaign_finance` | Candidate / reporting cycle |

### Business Report Tables

| Table | Analysis |
|---|---|
| `report_party_share_state_year` | Party vote share by State and election year |
| `report_district_race` | Winner, runner-up, margin, and party change |
| `report_county_party_share` | Party vote share and precinct counts by county |
| `report_finance_vs_result` | Campaign finance matched to election candidates |
| `report_finance_match_quality` | MEDSL/FEC match rates and match methods |

Generated CSV outputs are available in `src/docs/results/`.

## Example Analyses

- Which districts were most competitive in each election cycle?
- How did party vote share change across States?
- Which districts changed political party between cycles?
- How did Republican vote share change by county?
- Is campaign spending associated with candidate success or vote share?
- Which MEDSL candidates can be matched reliably to FEC campaign records?

The complete SQL scenarios and interpretation results are documented in the project presentation and source scripts.

## Lakehouse Demonstrations

The project includes six mandatory demonstrations in `src/demos/`:

| Demonstration | Purpose |
|---|---|
| 1. Schema evolution | Demonstrate a new Bronze column and backward handling |
| 2. MERGE correction | Apply a correction batch and compare before/after Gold results |
| 3. GDPR erasure | Demonstrate logical deletion, time travel, vacuum, and erasure register |
| 4. Constraints and atomicity | Reject an invalid write with no partial row insertion |
| 5. Table history | Display Delta versions, operations, and metrics |
| 6. Optimization | Measure compact, Z-order, file skipping, and query performance |

Terminal evidence and exported demonstration text are stored in `docs/demos/`.

## Governance

- Quarantine tables preserve rejected Silver records.
- `meta_lineage_log` records source and target table versions.
- Delta transaction history supports audit and time travel.
- Delta restore supports return to an earlier table state.
- Technical columns document source, ingestion batch, processing time, and unique keys.
- Naming conventions follow `docs/naming_conventions.md`.

## Project Structure

```text
datalakehouse/
├── data/landing/                 Source and correction landing zones
├── docs/
│   ├── images/                   Architecture and model diagrams
│   ├── naming_conventions.md
│   └── demos/                    Demonstration outputs
├── src/
│   ├── ingest_bronze.py          Landing to Bronze
│   ├── build_silver.py           Bronze to Silver
│   ├── build_gold.py             Core Gold reports
│   ├── build_gold_star.py        Dimensions and facts
│   ├── build_gold_finance.py     Finance/result analysis
│   ├── demos/                    Six lakehouse demonstrations
│   ├── silver/                   Silver transformations
│   └── gold/                     Superset export utilities
├── docker-compose.yaml
├── Dockerfile.superset
├── pyproject.toml
├── requirements.txt
├── installation_guide.md
└── README.md
```

## Authors

**Emna Mnejja**  
Data Engineering student, Faculty of Sciences of Sfax

[GitHub](https://github.com/EmnaMnejja6) · [LinkedIn](https://www.linkedin.com/in/emna-mnejja/)

**Ons Mhiri**  
Data Engineering student, Faculty of Sciences of Sfax

[GitHub](https://github.com/OnsMhiri) · [LinkedIn](https://www.linkedin.com/in/ons-mhiri/)

## Project Video

[Watch the project demonstration video](https://drive.google.com/file/d/1vK5udbznpeIyQNdvKfINY5aQwigzdaN-/view?usp=drive_link)