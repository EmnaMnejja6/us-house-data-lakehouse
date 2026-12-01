# Next Steps (after the design)

Deadline: **15/12/2026**. Aim to be done by **14/12** to keep one day of buffer. Work one step at a time and tick each box before moving on.

## Step 0: Setup (≈ 1 day)
- [ ] Private Git repository, shared with the teacher
- [ ] Python 3.11–3.13 virtual environment with `deltalake==1.6.6`, `duckdb==2.0.0`, `pyarrow==26.0.1`
- [ ] SeaweedFS 4.48 running in Docker, bucket created
- [ ] `.env` file (not committed) and `.env.example`
- [ ] Test: write one small Delta table to S3 and read it with DuckDB

## Step 1: Landing zone and data (≈ 1 day)
- [ ] Put the source files in `data/landing/`, one folder per year (the 4 batches)
- [ ] Filter `1976-2024-house.tab` to 2018, 2020, 2022, 2024
- [ ] Record real row counts and file sizes
- [ ] Write the data dictionary (columns actually used)

## Step 2: Bronze (≈ 1–2 days)
- [ ] One Delta table per source, partitioned by `_batch_id` (year)
- [ ] Add `_source_file`, `_ingested_at`, `_batch_id`
- [ ] Idempotent ingestion (re-running a batch does not duplicate it)
- [ ] Read the precinct files in chunks (about 3.6 million rows)
- [ ] Demo 1, schema evolution: `readme_check` exists in 2018–2022 but not in 2024

## Step 3: Silver (≈ 3 days)
- [ ] Normalise codes: state FIPS (2 chars), county FIPS (5 chars), district as integer
- [ ] Normalise booleans (`writein`, `special`) and party (`DEM` / `REP` / `OTHER`)
- [ ] Deduplicate and add technical IDs
- [ ] At least 5 quality rules, with rejected rows in a quarantine table (for example empty county FIPS, unknown county, negative votes, votes above total, non-House FEC candidates)
- [ ] Reference dimensions: state, county (from Census), district
- [ ] Candidate bridge table (MEDSL ↔ FEC) and measure the match rate
- [ ] Incremental processing by APPEND or MERGE, only new batches

## Step 4: Gold (≈ 2 days)
At least 3 aggregate tables, rebuilt one partition at a time (overwrite with predicate):
- [ ] `gold_party_share_state_year` (Q1)
- [ ] `gold_district_race` (Q2, Q3)
- [ ] `gold_county_party_share` (Q4)
- [ ] `gold_finance_vs_result` (Q5)

## Step 5: Analysis scenarios (≈ 1 day)
- [ ] 6–8 business questions, each with SQL query, result (CSV or chart) and a 3–5 sentence interpretation
- [ ] At least 2 scenarios that demonstrate a lakehouse feature

## Step 6: The six lakehouse demos (≈ 1–2 days)
- [ ] 1. Schema evolution (done in Step 2)
- [ ] 2. Correction by MERGE and before/after audit with time travel (announced simulated corrections, for example a vote total)
- [ ] 3. GDPR erasure across all layers, then `VACUUM`, and an erasure register
- [ ] 4. `CHECK` constraint: a violating write is rejected, nothing is written
- [ ] 5. Transaction history of one table
- [ ] 6. Compaction and Z-order, measure the effect

## Step 7: Governance (≈ 1 day)
- [ ] Quality log (rows read, kept, rejected per rule and batch)
- [ ] Lineage log (which version of which table produced which version)
- [ ] Auto-generated table catalogue

## Deliverables (last 2–3 days)
- [ ] **Installation guide (PDF, 4–8 pages)**: exact versions, numbered steps, Windows and Linux/macOS commands. Test it on a clean machine or folder.
- [ ] **Presentation (15–20 slides)**: objectives and architecture, sources, pipeline, scenarios, six demos, annexes (catalogue, contribution matrix, AI usage statement)
- [ ] **Demo video (max 5 minutes)** following the timed plan in the brief
- [ ] Final README, clean repository, everything pushed

## Suggested calendar

| Dates | Focus |
|---|---|
| 02–03 Dec | Steps 0 and 1 |
| 04–06 Dec | Step 2 (bronze) |
| 07–09 Dec | Step 3 (silver) |
| 10–11 Dec | Step 4 (gold) and Step 5 |
| 12 Dec | Step 6 (demos) |
| 13 Dec | Step 7 and installation guide |
| 14 Dec | Slides, video, final check |
| 15 Dec | Submission |

## Biggest risks
- **Candidate matching (MEDSL ↔ FEC)** can take longer than planned. Time-box it and report the match rate honestly.
- **Precinct volume** on an 8 GB laptop: process by chunk or by year.
- **Demos left to the end**: do each demo as soon as the matching layer exists, not all at once.
