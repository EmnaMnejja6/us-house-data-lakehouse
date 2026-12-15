# The six lakehouse demonstrations (step 6)

Run the scripts **from the project root**, after `ingest_bronze.py`, `build_silver.py` and `build_gold.py`,
with SeaweedFS running and the `.env` in place. Each demo prints its output and also saves it to `docs/demos/`
(paste it into the presentation, part B, and film it for the video).
A notebook with the same six demos is available: `notebooks/lakehouse_demos.ipynb`.

| # | Script | What it demonstrates | Table(s) touched |
|---|---|---|---|
| 1 | `demo1_schema_evolution.py` | Column that appeared between two bronze versions, NULL vs 0, refusal without `schema_mode` | reads bronze; throwaway table `demo/schema_evolution_scratch` |
| 2 | `demo2_merge_audit.py` | Correction batch (simulated, announced): bronze → silver (MERGE) → gold; indicator before/after via time travel; lineage | **modifies** silver district, gold 2022 and 2024 |
| 3 | `demo3_gdpr_erasure.py` | Logical DELETE in every layer, re-reading via time travel, VACUUM, `meta_erasure_register` | **erases** one synthetic person (landing, bronze, silver) |
| 4 | `demo4_constraint_atomicity.py` | CHECK constraint, rejected write, no row written, version unchanged | adds a constraint to silver district |
| 5 | `demo5_history.py` | Table history (versions, operations, metrics) + raw commit JSON | read-only |
| 6 | `demo6_optimize.py` | `compact()` then `z_order()`, measured: files, files that cannot be skipped, query time | reorganises one batch of silver precinct |

Recommended order: `uv run python3 src/demos/run_all.py --yes` (runs 1, 2, 3, 4, 6, then 5, so the history is richest).
A single demo: `uv run python3 src/demos/run_all.py --only 4`, or run the script directly.

## What to know before running

- **Demo 2**: the correction is *simulated* (by default −250 votes for the winner of the 3 tightest 2022 races, plus a
  25-vote write-in; use `--delta 500` to flip a winner and get a visible change in gold). Announce it as simulated in the
  presentation. It really changes silver and gold. The correction file is rebuilt from the original landing CSV with absolute
  values, so running the demo again does not accumulate corrections. To go back to the untouched state:
  `DeltaTable(table_uri("silver","medsl_house_district"), storage_options=S3).restore(<version shown as "before">)`
  then `uv run python3 src/build_gold.py --years 2022`. The correction file is written to `data/landing/corrections/`
  (a separate folder, so `ingest_bronze.py` never mistakes it for the 2022 batch).
- **Demo 3**: irreversible for the chosen person (synthetic profile). Do not run `generate_candidate_profile.py`
  afterwards (incremental mode: it would recreate the row). `--dry-run` shows the plan without writing.
  A VACUUM with zero retention also removes the old versions of the other rows in these tables: this is intended, and it is
  the "cost of VACUUM on history" to cite in the limits. Gold holds no profile data: the script checks this.
- **Demo 4**: the constraint is `candidate_votes IS NULL OR candidate_votes >= 0` (NULL = votes not reported).
- **Demo 6**: one batch only (`--batch 2022`) to fit on an 8 GB laptop. If the batch is already compacted, `--rebuild` recreates the small files.
  On a local volume the time gain can be small; the file count is the reliable measure.
- **Terminal output**: tables mask control characters, because some candidate names in the source contain corrupted
  quote characters that can freeze a terminal.

## For the video (plan 5: 3:10 – 4:10)

Demo 2 (silver history + indicator before/after) or demo 3 (register + "unreadable after VACUUM").
Follow it with `demo5_history.py` to show the versions that were created.
