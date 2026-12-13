"""Silver transformations for FEC House candidate finance, applying quality rules R1–R6."""

from silver.helpers import con, register, save_batch

MONEY = ["ttl_receipts", "trans_from_auth", "ttl_disb", "trans_to_auth", "coh_bop", "coh_cop",
         "cand_contrib", "cand_loans", "other_loans", "cand_loan_repay", "other_loan_repay",
         "debts_owed_by", "ttl_indiv_contrib", "other_pol_cmte_contrib", "pol_pty_contrib",
         "indiv_refunds", "cmte_refunds"]

SQL_FEC = """
WITH typed AS (
  SELECT
    cand_id,
    upper(trim(cand_name))                          AS cand_name,
    upper(trim(cand_ici))                           AS cand_ici,
    upper(trim(cand_pty_affiliation))               AS party_code,
    upper(trim(cand_office_st))                     AS state_po,
    try_cast(cand_office_district AS INTEGER)       AS district_number,
    CAST(try_strptime(cvg_end_dt, '%m/%d/%Y') AS DATE) AS cvg_end_date,
    try_cast(_batch_id AS INTEGER)                  AS cycle_year,
    {money},
    _batch_id, _source_file
  FROM f
  WHERE _batch_id = '{batch}' AND upper(left(cand_id, 1)) = 'H'
)
SELECT t.*,
  md5(t.cand_id || '|' || t._batch_id) AS dwh_row_id,
  current_timestamp                    AS dwh_processed_at,
  CASE
    WHEN t.cand_id IS NULL OR length(t.cand_id) <> 9 THEN 'R1_invalid_cand_id'
    WHEN t.cand_ici IS NULL OR t.cand_ici NOT IN ('I','C','O') THEN 'R2_invalid_incumbency'
    WHEN t.ttl_receipts IS NULL OR t.ttl_receipts < 0
      OR t.ttl_disb IS NULL OR t.ttl_disb < 0 THEN 'R3_invalid_totals'
    WHEN cs.state IS NULL THEN 'R4_unknown_state'
    WHEN t.district_number IS NULL THEN 'R5_invalid_district'
    WHEN t.cvg_end_date IS NULL THEN 'R6_invalid_report_date'
  END AS rule_failed
FROM typed t LEFT JOIN cs ON cs.state = t.state_po
"""


def build_fec(batch):
    register("bronze", "fec_webl", "f")
    register("bronze", "census_state", "cs")
    money = ",\n    ".join(f"try_cast({c} AS DECIMAL(18,2)) AS {c}" for c in MONEY)
    n_all = con.execute(f"SELECT count(*) FROM f WHERE _batch_id = '{batch}'").fetchone()[0]
    res = con.execute(SQL_FEC.format(batch=batch, money=money)).to_arrow_table()
    con.register("res", res)
    good = con.execute("SELECT * EXCLUDE (rule_failed) FROM res WHERE rule_failed IS NULL").to_arrow_table()
    bad = con.execute("SELECT * FROM res WHERE rule_failed IS NOT NULL").to_arrow_table()
    save_batch("fec_webl", good, bad, batch)
    print(batch, "fec bronze", n_all, "| non-House", n_all - res.num_rows,
          "| silver", good.num_rows, "| quarantine", bad.num_rows,
          con.execute("SELECT rule_failed, count(*) FROM res WHERE rule_failed IS NOT NULL GROUP BY 1").fetchall())
