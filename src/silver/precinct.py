"""Silver transformations for MEDSL House precinct results, applying quality rules R1–R4."""

from deltalake import DeltaTable, write_deltalake
from common import S3, table_uri
from silver.helpers import con, register

NON_CAND = ("^(WRITE.?INS?|UNDER.?VOTES?|OVER.?VOTES?|SCATTER(ED|ING)?( VOTES)?|"
            "BLANK( BALLOTS| VOTES)?(/VOID)?|VOID( VOTES)?|PUBLIC COUNTER|OTHER WRITE.?INS?)$")

SQL_PRECINCT = """
WITH scoped AS (
  SELECT * FROM p
  WHERE _batch_id = '{batch}'
    AND (upper(office) = 'US HOUSE' OR upper(office) LIKE 'DELEGATE%')
), ranked AS (
  SELECT *,
    md5(CAST(ROW(precinct, office, party_detailed, party_simplified, mode, votes,
                 county_name, county_fips, jurisdiction_name, jurisdiction_fips,
                 candidate, district, year, special, writein, state_po, state_fips)
             AS VARCHAR)) AS dwh_row_id
  FROM scoped
), dedup AS (
  SELECT * EXCLUDE (rn) FROM (
    SELECT *, row_number() OVER (PARTITION BY dwh_row_id) AS rn FROM ranked
  ) WHERE rn = 1
), typed AS (
  SELECT
    try_cast(year AS INTEGER)                      AS year,
    upper(trim(state_po))                          AS state_po,
    lpad(trim(state_fips), 2, '0')                 AS state_fips,
    CASE WHEN upper(trim(district)) IN ('STATEWIDE','AT-LARGE','AT LARGE') THEN 0
         ELSE try_cast(try_cast(trim(district) AS DOUBLE) AS INTEGER) END AS district_number,
    CASE WHEN county_fips IS NULL OR upper(trim(county_fips)) IN ('NA','NAN') THEN NULL
         WHEN trim(county_fips) = '46113' THEN '46102'
         ELSE lpad(trim(county_fips), 5, '0') END  AS county_fips,
    upper(trim(county_name))                       AS county_name,
    upper(trim(jurisdiction_name))                 AS jurisdiction_name,
    jurisdiction_fips,
    trim(precinct)                                 AS precinct,
    upper(trim(office))                            AS office,
    upper(trim(candidate))                         AS candidate,
    nullif(upper(trim(party_detailed)), '')        AS party_detailed,
    CASE upper(trim(party_simplified)) WHEN 'DEMOCRAT' THEN 'DEM'
         WHEN 'REPUBLICAN' THEN 'REP' ELSE 'OTHER' END AS party_simplified,
    coalesce(upper(writein) = 'TRUE', false)       AS is_writein,
    coalesce(upper(special) = 'TRUE', false)       AS is_special,
    regexp_matches(coalesce(upper(trim(candidate)), ''), '{non}') AS is_non_candidate,
    upper(trim(mode))                              AS mode_raw,
    try_cast(try_cast(votes AS DOUBLE) AS BIGINT)  AS votes,
    _batch_id, _source_file, dwh_row_id
  FROM dedup
)
SELECT t.*,
  CASE
    WHEN t.mode_raw = 'TOTAL' THEN 'TOTAL'
    WHEN t.mode_raw LIKE '%PROVISIONAL%' OR t.mode_raw LIKE '%FAILSAFE%' THEN 'PROVISIONAL'
    WHEN t.mode_raw LIKE 'NOT ABSENTEE%' OR t.mode_raw LIKE '%ELECTION DAY%'
         OR t.mode_raw LIKE '%MACHINE%' OR t.mode_raw IN ('IN-PERSON','IN PERSON') THEN 'ELECTION_DAY'
    WHEN t.mode_raw LIKE '%EARLY%' OR t.mode_raw LIKE '%ONE STOP%'
         OR t.mode_raw LIKE '%ADVANCE%' OR t.mode_raw LIKE '%IN PERSON ABSENTEE%' THEN 'EARLY'
    WHEN t.mode_raw LIKE '%ABSENTEE%' OR t.mode_raw LIKE '%MAIL%' THEN 'MAIL_ABSENTEE'
    ELSE 'OTHER' END                                             AS mode_standardized,
  (t.mode_raw = 'TOTAL')                                         AS is_total_mode_row,
  CASE
    WHEN t.year IS NULL OR t.state_po IS NULL OR t.district_number IS NULL
         OR t.precinct IS NULL OR t.candidate IS NULL THEN 'R1_missing_key'
    WHEN t.votes IS NULL OR t.votes < 0 THEN 'R2_invalid_votes'
    WHEN cs.state IS NULL OR cs.statefp <> t.state_fips THEN 'R3_unknown_state'
    WHEN (t.county_fips IS NULL AND t.state_po <> 'AK')
      OR (t.county_fips IS NOT NULL AND cc.fips5 IS NULL) THEN 'R4_unknown_county'
  END                                                            AS rule_failed,
  current_timestamp                                              AS dwh_processed_at
FROM typed t
LEFT JOIN cs ON cs.state = t.state_po
LEFT JOIN (SELECT statefp || countyfp AS fips5 FROM ccounty) cc ON cc.fips5 = t.county_fips
"""


def build_precinct(batch):
    register("bronze", "medsl_house_precinct", "p")
    register("bronze", "census_state", "cs")
    register("bronze", "census_county", "ccounty")

    n_batch = con.execute(f"SELECT count(*) FROM p WHERE _batch_id = '{batch}'").fetchone()[0]
    n_scoped = con.execute(
        f"SELECT count(*) FROM p WHERE _batch_id = '{batch}' "
        "AND (upper(office) = 'US HOUSE' OR upper(office) LIKE 'DELEGATE%')").fetchone()[0]

    res = con.execute(SQL_PRECINCT.format(batch=batch, non=NON_CAND)).to_arrow_table()
    con.register("res", res)
    good = con.execute("SELECT * EXCLUDE (rule_failed) FROM res WHERE rule_failed IS NULL").to_arrow_table()
    bad = con.execute("SELECT * FROM res WHERE rule_failed IS NOT NULL").to_arrow_table()

    uri = table_uri("silver", "medsl_house_precinct")
    quri = table_uri("silver", "medsl_house_precinct_quarantine")
    for u in (uri, quri):
        if DeltaTable.is_deltatable(u, storage_options=S3):
            DeltaTable(u, storage_options=S3).delete(f"_batch_id = '{batch}'")

    CH = 100_000  # several files per batch: needed for the compact / Z-order demo
    for i in range(0, good.num_rows, CH):
        write_deltalake(uri, good.slice(i, CH), mode="append", partition_by=["_batch_id"],
                        schema_mode="merge", storage_options=S3)
    write_deltalake(quri, bad, mode="append", partition_by=["_batch_id"],
                    schema_mode="merge", storage_options=S3)

    print(batch, "bronze", n_batch, "| out of scope", n_batch - n_scoped,
          "| exact duplicates", n_scoped - res.num_rows,
          "| silver", good.num_rows, "| quarantine", bad.num_rows)
    print("  ", con.execute("SELECT rule_failed, count(*) FROM res WHERE rule_failed IS NOT NULL "
                            "GROUP BY 1 ORDER BY 1").fetchall())
