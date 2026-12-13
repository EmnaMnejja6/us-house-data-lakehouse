"""Silver transformations for MEDSL House district results, applying quality rules R1–R6."""

import datetime as dt
from deltalake import DeltaTable, write_deltalake
from common import S3, table_uri
from silver.helpers import con, register

SQL_DISTRICT = """
WITH typed AS (
  SELECT
    try_cast(year AS INTEGER)                      AS year,
    upper(trim(state_po))                          AS state_po,
    lpad(trim(state_fips), 2, '0')                 AS state_fips,
    try_cast(district AS INTEGER)                  AS district_number,
    upper(trim(candidate))                         AS candidate,
    upper(trim(party))                             AS party_detailed,
    CASE WHEN upper(trim(party)) IN ('DEMOCRAT','DEMOCRATIC-FARMER-LABOR') THEN 'DEM'
         WHEN upper(trim(party)) = 'REPUBLICAN' THEN 'REP'
         ELSE 'OTHER' END                          AS party_simplified,
    upper(writein)       = 'TRUE'                  AS is_writein,
    upper(fusion_ticket) = 'TRUE'                  AS is_fusion_ticket,
    upper(unofficial)    = 'TRUE'                  AS is_unofficial,
    CASE upper(runoff) WHEN 'TRUE' THEN TRUE WHEN 'FALSE' THEN FALSE END AS is_runoff,
    try_cast(candidatevotes AS BIGINT)             AS candidate_votes,
    try_cast(totalvotes AS BIGINT)                 AS total_votes,
    _batch_id, _source_file
  FROM d WHERE _batch_id = '{batch}'
), keyed AS (
  SELECT *,
    md5(concat_ws('|', year, state_po, district_number, candidate,
                  coalesce(party_detailed, ''))) AS dwh_row_id
  FROM typed
), ranked AS (
  SELECT k.*, s.statefp AS census_statefp,
      row_number() OVER (PARTITION BY dwh_row_id ORDER BY k._source_file) AS rn
  FROM keyed k LEFT JOIN cs s ON s.state = k.state_po
)
SELECT *,
  CASE
    WHEN rn > 1 THEN 'R6_duplicate_key'
    WHEN year IS NULL OR state_po IS NULL OR district_number IS NULL
         OR candidate IS NULL OR candidate = '' THEN 'R1_missing_key'
    WHEN candidate_votes IS NULL OR candidate_votes < 0 THEN 'R2_invalid_candidate_votes'
    WHEN total_votes IS NULL OR candidate_votes > total_votes THEN 'R3_votes_exceed_total'
    WHEN census_statefp IS NULL OR census_statefp <> state_fips THEN 'R4_unknown_state'
    WHEN district_number NOT BETWEEN 0 AND 53 THEN 'R5_district_out_of_range'
  END AS rule_failed
FROM ranked
"""


def build_district(batch):
    register("bronze", "medsl_house_district", "d")
    register("bronze", "census_state", "cs")
    now = dt.datetime.now(dt.timezone.utc)
    res = con.execute(SQL_DISTRICT.format(batch=batch)).to_arrow_table()
    con.register("res", res)

    cols = ("year, state_po, state_fips, district_number, candidate, party_detailed, "
            "party_simplified, is_writein, is_fusion_ticket, is_unofficial, is_runoff, "
            "candidate_votes, total_votes, _batch_id, _source_file, dwh_row_id")
    good = con.execute(f"SELECT {cols}, TIMESTAMPTZ '{now.isoformat()}' AS dwh_processed_at "
                       f"FROM res WHERE rule_failed IS NULL").to_arrow_table()
    bad = con.execute(f"SELECT {cols}, rule_failed, TIMESTAMPTZ '{now.isoformat()}' AS dwh_processed_at "
                      f"FROM res WHERE rule_failed IS NOT NULL").to_arrow_table()

    uri = table_uri("silver", "medsl_house_district")
    if DeltaTable.is_deltatable(uri, storage_options=S3):
        (DeltaTable(uri, storage_options=S3)
         .merge(source=good, predicate="t.dwh_row_id = s.dwh_row_id",
                source_alias="s", target_alias="t")
         .when_matched_update_all().when_not_matched_insert_all().execute())
    else:
        write_deltalake(uri, good, partition_by=["_batch_id"], storage_options=S3)

    quri = table_uri("silver", "medsl_house_district_quarantine")
    if DeltaTable.is_deltatable(quri, storage_options=S3):
        DeltaTable(quri, storage_options=S3).delete(f"_batch_id = '{batch}'")
    write_deltalake(quri, bad, mode="append", partition_by=["_batch_id"],
                    schema_mode="merge", storage_options=S3)
    print(batch, "silver:", good.num_rows, "quarantine:", bad.num_rows)
    print(con.execute("SELECT rule_failed, count(*) FROM res WHERE rule_failed IS NOT NULL GROUP BY 1").fetchall())
