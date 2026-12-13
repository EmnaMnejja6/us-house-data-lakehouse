"""Silver Census state/county references and synthetic profiles; profiles use quality rules R1–R5."""

from deltalake import write_deltalake
from common import S3, table_uri
from silver.helpers import con, register


def build_reference():
    register("bronze", "census_state", "cst")
    register("bronze", "census_county", "cco")
    register("bronze", "synthetic_candidate_profiles", "pr")

    st = con.execute("""
        SELECT upper(trim(state)) AS state, lpad(trim(statefp), 2, '0') AS statefp, statens,
               state_name, _batch_id, _source_file, current_timestamp AS dwh_processed_at
        FROM cst WHERE state IS NOT NULL AND statefp IS NOT NULL""").to_arrow_table()
    write_deltalake(table_uri("silver", "census_state"), st, mode="overwrite", storage_options=S3)

    co = con.execute("""
        SELECT upper(trim(state)) AS state, lpad(trim(statefp), 2, '0') AS statefp,
               lpad(trim(countyfp), 3, '0') AS countyfp,
               lpad(trim(statefp), 2, '0') || lpad(trim(countyfp), 3, '0') AS county_fips,
               countyns, countyname, classfp, funcstat,
               _batch_id, _source_file, current_timestamp AS dwh_processed_at
        FROM cco WHERE statefp IS NOT NULL AND countyfp IS NOT NULL""").to_arrow_table()
    write_deltalake(table_uri("silver", "census_county"), co, mode="overwrite", storage_options=S3)

    res = con.execute("""
        WITH t AS (
          SELECT candidate_natural_key, upper(trim(candidate_name)) AS candidate_name,
                 upper(trim(state_po)) AS state_po, fec_cand_id,
                 try_cast(birth_date AS DATE) AS birth_date, upper(trim(gender)) AS gender,
                 lower(trim(marital_status)) AS marital_status, lower(trim(email)) AS email,
                 trim(phone) AS phone, upper(is_synthetic) = 'TRUE' AS is_synthetic,
                 _batch_id, _source_file, current_timestamp AS dwh_processed_at
          FROM pr)
        SELECT t.*, CASE
          WHEN candidate_natural_key IS NULL THEN 'R1_missing_key'
          WHEN email IS NULL OR email NOT LIKE '%@%' THEN 'R2_invalid_email'
          WHEN birth_date IS NULL OR birth_date < DATE '1900-01-01' OR birth_date > DATE '2010-01-01' THEN 'R3_invalid_birth_date'
          WHEN gender NOT IN ('M','F') THEN 'R4_invalid_gender'
          WHEN cs.state IS NULL THEN 'R5_unknown_state' END AS rule_failed
        FROM t LEFT JOIN cst cs ON cs.state = t.state_po""").to_arrow_table()
    con.register("pres", res)
    good = con.execute("SELECT * EXCLUDE (rule_failed) FROM pres WHERE rule_failed IS NULL").to_arrow_table()
    bad = con.execute("SELECT * FROM pres WHERE rule_failed IS NOT NULL").to_arrow_table()
    write_deltalake(table_uri("silver", "synthetic_candidate_profiles"), good,
                    mode="overwrite", storage_options=S3)
    if bad.num_rows:
        write_deltalake(table_uri("silver", "synthetic_candidate_profiles_quarantine"), bad,
                        mode="overwrite", storage_options=S3)
    print("reference: census_state", st.num_rows, "| census_county", co.num_rows,
          "| profiles", good.num_rows, "quarantine", bad.num_rows)
