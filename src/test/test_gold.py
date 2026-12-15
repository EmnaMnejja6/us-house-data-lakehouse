"""Requêtes d'analyse sur la couche GOLD uniquement (DuckDB). Une requête = un scénario : SQL + résultat + interprétation.
    python src/scenarios_gold.py            # affiche les 4 résultats et écrit docs/results/q*.csv
"""
from pathlib import Path
import sys

import duckdb
from deltalake import DeltaTable

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.common import S3, table_uri

con = duckdb.connect()
for name in ("report_party_share_state_year", "report_district_race", "report_county_party_share","report_finance_vs_result","report_finance_match_quality"):
    con.register(name, DeltaTable(table_uri("gold", name), storage_options=S3).to_pyarrow_dataset())

OUT = Path(__file__).resolve().parents[1] / "docs" / "results"
OUT.mkdir(parents=True, exist_ok=True)

QUERIES = {
 # Q1 — on RE-SOMME les votes par type d'élection ; on ne moyenne jamais des parts déjà calculées.
 "q1_party_share_by_election_type": """
    SELECT state_po, election_type, party_simplified,
           sum(votes) AS votes,
           round(100.0 * sum(votes) / sum(sum(votes)) OVER (PARTITION BY state_po, election_type), 2) AS share_pct
    FROM report_party_share_state_year
    GROUP BY state_po, election_type, party_simplified
    ORDER BY state_po, election_type, party_simplified""",
 # Q2 — combien de districts ont changé de parti, par cycle, hors cartes redessinées.
  "q2_party_changes_by_cycle": """
    SELECT year, year - 2 AS prev_year,
           count(*) FILTER (WHERE party_changed)                                     AS changes_all,
           count(*) FILTER (WHERE party_changed AND NOT is_redistricting_comparison) AS changes_same_map,
           count(*) FILTER (WHERE prev_year IS NOT NULL)                             AS comparable_districts
    FROM report_district_race WHERE year > 2018 GROUP BY year ORDER BY year""",
 # Q3 — les 10 courses les plus serrées de chaque cycle (courses sans adversaire exclues).
 "q3_closest_races": """
    SELECT year, closeness_rank, district_id, winner_candidate, winner_party, runnerup_candidate, runnerup_party, margin_votes, margin_pct
    FROM report_district_race WHERE closeness_rank <= 10 ORDER BY year, closeness_rank""",
 # Q4 — évolution de la part républicaine par comté (le comté est la maille stable).
 "q4_county_rep_share_change": """
    SELECT a.state_po, a.county_fips, a.county_name,
           a.vote_share_pct AS rep_share_first, b.vote_share_pct AS rep_share_last,
           round(b.vote_share_pct - a.vote_share_pct, 2) AS change_points
    FROM report_county_party_share a JOIN report_county_party_share b
      ON a.county_fips = b.county_fips AND a.party_simplified = b.party_simplified
    WHERE a.party_simplified = 'REP'
      AND a.year = (SELECT min(year) FROM report_county_party_share)
      AND b.year = (SELECT max(year) FROM report_county_party_share)
    ORDER BY change_points DESC""",
    "q5_party_share_by_year": """
    SELECT
        cand_ici,
        is_winner,
        AVG(ttl_receipts) AS avg_receipts
    FROM report_finance_vs_result
    WHERE party IN ('DEM', 'REP')
    GROUP BY cand_ici, is_winner
    ORDER BY cand_ici, is_winner;""",
    "q5_match_quality": """
    SELECT
        year,
        MAX(medsl_match_pct) AS medsl_match_pct,
        MAX(major_match_pct) AS major_match_pct,
        MAX(votes_covered_pct) AS votes_covered_pct
    FROM report_finance_match_quality
    GROUP BY year
    ORDER BY year;"""
}

if __name__ == "__main__":
    for name, q in QUERIES.items():
        df = con.sql(q).df()
        df.to_csv(OUT / f"{name}.csv", index=False)
        print(f"\n=== {name}  ({len(df)} lignes)")
        print(df.head(8).to_string(index=False))