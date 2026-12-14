"""build_gold.py — silver -> gold : 3 tables report_*, recalculées PARTITION PAR PARTITION (colonne year).

    python src/build_gold.py                 # traite seulement les années pas encore présentes dans chaque table gold
    python src/build_gold.py --years 2022    # force le recalcul (ex. après une correction MERGE en silver)
    python src/build_gold.py --all           # tout recalculer, année par année

Tables produites (convention de nommage : report_<sujet>)
    report_party_share_state_year   Q1  parts de vote par parti, État, année (présidentielle / midterm)
    report_district_race            Q2+Q3  gagnant, second, marge, changement de parti, rang de « serrage »
    report_county_party_share       Q4  parts de vote par parti et par comté (la maille stable 2018-2024)
(report_finance_vs_result, Q5, se branche ici une fois fec_webl en silver : voir étape 5 du guide.)

Règle d'or : on stocke des VOTES et des comptes, jamais une part « à moyenner ». La part (vote_share_pct) est
recalculée à partir des votes de la partition ; pour regrouper (ex. type d'élection), re-somme les votes.
"""
import argparse
import datetime as dt
import uuid

import duckdb
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake

from common import S3, table_uri

con = duckdb.connect()
SILVER_DISTRICT = ("silver", "medsl_house_district")
SILVER_PRECINCT = ("silver", "medsl_house_precinct")
LINEAGE_URI = table_uri("meta", "meta_lineage_log")

# Candidats « techniques » du fichier district
WRITEIN_RX = "^(WRITE.?INS?|SCATTER(ED|ING)?( VOTES)?|OTHER WRITE.?INS?)$"
PSEUDO_RX = "^(EXHAUSTED BALLOTS?|OVER.?VOTES?|UNDER.?VOTES?|BLANK( BALLOTS| VOTES)?(/VOID)?|VOID( VOTES)?)$"
# Cartes redessinées par rapport au cycle précédent (à VÉRIFIER et citer dans ta présentation, ex. Ballotpedia).
# Un changement de parti dans ces États n'est pas un « vrai basculement » d'électeurs.
REDISTRICTED = {2020: ["NC"], 2022: "ALL", 2024: ["AL", "GA", "LA", "NC", "NY"]}


def redistricted_sql():
    parts = []
    for year, states in REDISTRICTED.items():
        parts.append(f"year = {year}" if states == "ALL"
                     else f"(year = {year} AND state_po IN ({', '.join(repr(x) for x in states)}))")
    return "(" + " OR ".join(parts) + ")"


# --------------------------------------------------------------------------- SQL
SQL_Q1 = """
SELECT year,
       CASE WHEN year % 4 = 0 THEN 'PRESIDENTIAL' ELSE 'MIDTERM' END                     AS election_type,
       state_po, party_simplified,
       sum(candidate_votes)                                                              AS votes,
       sum(sum(candidate_votes)) OVER (PARTITION BY state_po)                            AS state_total_votes,
       round(CAST(100 AS DOUBLE) * sum(candidate_votes)
             / sum(sum(candidate_votes)) OVER (PARTITION BY state_po), 4)                AS vote_share_pct
FROM district WHERE year = {y}
GROUP BY year, state_po, party_simplified
"""

# On travaille sur {y} ET {y}-2 : le parti gagnant du cycle précédent sert au LAG (Q2).
SQL_DISTRICT_RACE = """
WITH cand AS (        -- une ligne par candidat : un candidat sur plusieurs listes (fusion) est additionné
  SELECT year, state_po, district_number, candidate,
         sum(candidate_votes)                            AS votes,
         arg_max(party_simplified, candidate_votes)      AS party,
         bool_and(is_writein OR regexp_matches(candidate, '{writein_rx}'))   AS is_writein,
         bool_and(regexp_matches(candidate, '{pseudo_rx}'))                  AS is_pseudo
  FROM district WHERE year IN ({y}, {y} - 2) GROUP BY year, state_po, district_number, candidate
), race AS (
  SELECT year, state_po, district_number,
         sum(votes) FILTER (WHERE NOT is_pseudo)          AS valid_votes,     -- votes valides = somme des candidats + write-in
         count(*) FILTER (WHERE NOT is_writein AND NOT is_pseudo) AS n_candidates
  FROM cand GROUP BY year, state_po, district_number
), reported AS (
  SELECT year, state_po, district_number, max(total_votes) AS total_votes_reported
  FROM district WHERE year IN ({y}, {y} - 2) GROUP BY year, state_po, district_number
), ranked AS (       -- write-in et pseudo-candidats (EXHAUSTED BALLOT...) ne sont jamais gagnant ni second
  SELECT *, row_number() OVER (PARTITION BY year, state_po, district_number ORDER BY votes DESC, candidate) AS rk
  FROM cand WHERE NOT is_writein AND NOT is_pseudo
), joined AS (
  SELECT r.year, r.state_po, r.district_number,
         r.state_po || '-' || lpad(CAST(r.district_number AS VARCHAR), 2, '0')   AS district_id,
         w.candidate AS winner_candidate, w.party AS winner_party, w.votes AS winner_votes,
         s.candidate AS runnerup_candidate, s.party AS runnerup_party, s.votes AS runnerup_votes,
         r.valid_votes, rep.total_votes_reported,
         (rep.total_votes_reported >= 0 AND r.valid_votes <> rep.total_votes_reported) AS votes_mismatch,
         r.n_candidates, (r.n_candidates = 1) AS is_uncontested,
         w.votes - s.votes                                                       AS margin_votes,
         round(CAST(100 AS DOUBLE) * (w.votes - s.votes) / r.valid_votes, 4)     AS margin_pct,
         lag(w.party) OVER (PARTITION BY r.state_po, r.district_number ORDER BY r.year)  AS prev_party_raw,
         lag(r.year)  OVER (PARTITION BY r.state_po, r.district_number ORDER BY r.year)  AS prev_year_raw
  FROM race r
  JOIN ranked w ON (w.year, w.state_po, w.district_number, w.rk) = (r.year, r.state_po, r.district_number, 1)
  LEFT JOIN ranked s ON (s.year, s.state_po, s.district_number, s.rk) = (r.year, r.state_po, r.district_number, 2)
  JOIN reported rep ON (rep.year, rep.state_po, rep.district_number) = (r.year, r.state_po, r.district_number)
)
SELECT year, state_po, district_number, district_id,
       winner_candidate, winner_party, winner_votes, runnerup_candidate, runnerup_party, runnerup_votes,
       valid_votes, total_votes_reported, votes_mismatch, n_candidates, is_uncontested, margin_votes, margin_pct,
       CASE WHEN prev_year_raw = year - 2 THEN prev_year_raw END                                   AS prev_year,
       CASE WHEN prev_year_raw = year - 2 THEN prev_party_raw END                                  AS prev_winner_party,
       CASE WHEN prev_year_raw = year - 2 THEN winner_party <> prev_party_raw END                  AS party_changed,
       {redistricted}                                                                              AS is_redistricting_comparison,
       CASE WHEN NOT is_uncontested
            THEN rank() OVER (PARTITION BY year, is_uncontested ORDER BY margin_pct) END           AS closeness_rank
FROM joined WHERE year = {y}
"""

# Précincts : un bureau de vote peut avoir une ligne TOTAL *et* des lignes par mode (ne jamais sommer les deux).
# On prend TOTAL quand il existe, sinon la somme des modes. Les « non-candidats » (OVER/UNDER VOTES...) sont exclus.
SQL_COUNTY = """
WITH unit AS (
  SELECT year, state_po, county_fips, jurisdiction_fips, precinct, district_number, candidate, party_simplified,
         max(county_name)                                                                        AS county_name,
         coalesce(sum(votes) FILTER (WHERE is_total_mode_row IS TRUE),
                  sum(votes) FILTER (WHERE NOT is_total_mode_row IS TRUE))                               AS votes
  FROM precinct
    WHERE year = {y} AND county_fips IS NOT NULL AND NOT is_non_candidate AND candidate <> 'OTHERS'
        AND NOT (year = 2018 AND state_po = 'NY')
  GROUP BY year, state_po, county_fips, jurisdiction_fips, precinct, district_number, candidate, party_simplified
)
SELECT year, state_po, county_fips, max(county_name) AS county_name, party_simplified,
       sum(votes)                                                                                AS votes,
       sum(sum(votes)) OVER (PARTITION BY county_fips)                                           AS county_total_votes,
       round(CAST(100 AS DOUBLE) * sum(votes) / sum(sum(votes)) OVER (PARTITION BY county_fips), 4) AS vote_share_pct,
       count(DISTINCT precinct)                                                                  AS n_precincts
FROM unit GROUP BY year, state_po, county_fips, party_simplified
QUALIFY sum(sum(votes)) OVER (PARTITION BY county_fips) > 0
"""

REPORTS = {   # nom de table -> (SQL, source_utilisée, cascade_vers_y+2)
    "report_party_share_state_year": (SQL_Q1, "district", False),
    "report_district_race": (SQL_DISTRICT_RACE, "district", True),
    "report_county_party_share": (SQL_COUNTY, "precinct", False),
}


# --------------------------------------------------------------------------- utilitaires
def open_silver(alias, ref):
    t = DeltaTable(table_uri(*ref), storage_options=S3)
    con.register(alias, t.to_pyarrow_dataset())      # lecture paresseuse : rien n'est chargé tant que la requête ne le demande pas
    return ref[1], t.version()


def silver_years(alias):
    return sorted(r[0] for r in con.execute(f"SELECT DISTINCT year FROM {alias} WHERE year IS NOT NULL").fetchall())


def gold_years(name):
    """Années déjà présentes dans une table gold (= partitions déjà calculées)."""
    uri = table_uri("gold", name)
    if not DeltaTable.is_deltatable(uri, storage_options=S3):
        return set()
    con.register("g", DeltaTable(uri, storage_options=S3).to_pyarrow_dataset())
    return {r[0] for r in con.execute("SELECT DISTINCT year FROM g").fetchall()}


def write_partition(name, data, year):
    """Première écriture : crée la table partitionnée. Ensuite : overwrite de LA SEULE partition `year`."""
    uri = table_uri("gold", name)
    if DeltaTable.is_deltatable(uri, storage_options=S3):
        write_deltalake(uri, data, mode="overwrite", predicate=f"year = {year}",
                        partition_by=["year"], storage_options=S3)
    else:
        write_deltalake(uri, data, partition_by=["year"], storage_options=S3)
    return DeltaTable(uri, storage_options=S3).version()


def log_lineage(run_id, target, target_version, year, sources, rows):
    now = dt.datetime.now(dt.timezone.utc)
    n = len(sources)
    rec = pa.table({
        "run_id": [run_id] * n, "run_at": pa.array([now] * n, pa.timestamp("us", tz="UTC")),
        "target_table": [target] * n, "target_version": pa.array([target_version] * n, pa.int64()),
        "partition_value": [str(year)] * n,
        "source_table": [s for s, _ in sources], "source_version": pa.array([v for _, v in sources], pa.int64()),
        "rows_written": pa.array([rows] * n, pa.int64()),
    })
    write_deltalake(LINEAGE_URI, rec, mode="append", storage_options=S3)


def sanity_checks(name, data):
    """Contrôles légers affichés à chaque écriture (à capturer pour la partie qualité)."""
    if name == "report_party_share_state_year":
        bad = con.sql("SELECT count(*) FROM (SELECT state_po, sum(vote_share_pct) s FROM data GROUP BY 1) WHERE abs(s-100) > 0.01").fetchall()[0][0]
        return f"états dont la somme des parts ≠ 100 : {bad}"
    if name == "report_district_race":
        r = con.sql("SELECT count(*), count(*) FILTER (WHERE is_uncontested), count(*) FILTER (WHERE votes_mismatch), "
                    "count(*) FILTER (WHERE party_changed) FROM data").fetchall()[0]
        return f"courses {r[0]} | sans adversaire {r[1]} | valid_votes ≠ totalvotes {r[2]} | changements de parti {r[3]}"
    r = con.sql("SELECT count(DISTINCT county_fips), count(*) FILTER (WHERE vote_share_pct IS NULL) FROM data").fetchall()[0]
    return f"comtés {r[0]} | parts nulles {r[1]}"


# --------------------------------------------------------------------------- orchestration
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", type=int, help="forcer ces années")
    ap.add_argument("--all", action="store_true", help="recalculer toutes les années")
    a = ap.parse_args()

    versions = dict([open_silver("district", SILVER_DISTRICT), open_silver("precinct", SILVER_PRECINCT)])
    available = {"district": silver_years("district"), "precinct": silver_years("precinct")}
    run_id = str(uuid.uuid4())[:8]
    print(f"run {run_id} | silver district v{versions['medsl_house_district']} | silver precinct v{versions['medsl_house_precinct']}")

    for name, (sql, src, cascade) in REPORTS.items():
        avail = available[src]
        if a.all:
            todo = list(avail)
        elif a.years:
            todo = [y for y in a.years if y in avail]
        else:
            done = gold_years(name)
            todo = [y for y in avail if y not in done]
        if cascade:   # le LAG de y+2 dépend de y : si y change, y+2 doit être recalculé aussi
            todo = sorted({y for t in todo for y in (t, t + 2) if y in avail})
        if not todo:
            print(f"[{name}] rien à faire")
            continue
        for y in sorted(todo):
            data = con.sql(sql.format(y=y, writein_rx=WRITEIN_RX, pseudo_rx=PSEUDO_RX,
                                      redistricted=redistricted_sql())).to_arrow_table()
            v = write_partition(name, data, y)
            sources = [(SILVER_DISTRICT[1] if src == "district" else SILVER_PRECINCT[1],
                        versions[SILVER_DISTRICT[1] if src == "district" else SILVER_PRECINCT[1]])]
            log_lineage(run_id, name, v, y, sources, data.num_rows)
            print(f"[{name}] year={y}: {data.num_rows:>6} lignes -> gold v{v} | {sanity_checks(name, data)}")


if __name__ == "__main__":
    main()