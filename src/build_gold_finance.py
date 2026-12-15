"""build_gold_finance.py — Q5 : finance de campagne vs résultat (rapprochement FEC <-> MEDSL).

    uv run python src/build_gold_finance.py                 # années pas encore calculées
    uv run python src/build_gold_finance.py --years 2022    # forcer
    uv run python src/build_gold_finance.py --all

Tables produites (partition = year, overwrite avec prédicat, comme build_gold.py) :
    report_finance_vs_result        un candidat apparié : votes, part, gagnant, recettes, dépenses, I/C/O, méthode d'appariement
    report_finance_match_quality    par année : taux d'appariement (tous candidats, DEM/REP, pondéré par les voix) par méthode

MEDSL et FEC n'ont AUCUN identifiant commun. Le rapprochement se fait par année + État + district + nom normalisé
(FEC « NOM, PRÉNOM M » inversé ; majuscules ; ponctuation et suffixes JR/SR/II/III retirés) en 4 passes, dans l'ordre :
    exact        prénom + nom (si la FEC a 2 identifiants pour la même personne : celui qui a le plus de recettes)
    initial      nom + initiale du prénom (unique des deux côtés)
    name_parts   noms composés : LA MALFA / LAMALFA, WALORSKI SWIHART, DEAN CUNNANE (initiale + nom contenu, unique)
    last_unique  nom seul (unique des deux côtés dans le district)
Un appariement ambigu est REFUSÉ (jamais deviné). Les write-in n'ont pas de contrepartie FEC.
"""
import argparse
import uuid

from build_gold import (PSEUDO_RX, WRITEIN_RX, con, gold_years, log_lineage, open_silver, silver_years,
                        write_partition)

CLEAN = r"""trim(regexp_replace(regexp_replace(regexp_replace(upper({col}), '[^A-Z ]', ' ', 'g'),
        '\b(JR|SR|II|III|IV|DR|MD|REV)\b', ' ', 'g'), '\s+', ' ', 'g'))"""

SQL_M = r"""
WITH cand AS (      -- MEDSL : une ligne par candidat (un candidat sur plusieurs listes est additionné)
  SELECT year, state_po, district_number, candidate,
         sum(candidate_votes)                                                AS votes,
         arg_max(party_simplified, candidate_votes)                          AS party,
         bool_and(is_writein OR regexp_matches(candidate, '{writein_rx}'))   AS is_writein,
         bool_and(regexp_matches(candidate, '{pseudo_rx}'))                  AS is_pseudo
  FROM district WHERE year = {y} GROUP BY year, state_po, district_number, candidate
), race AS (
  SELECT state_po, district_number, sum(votes) FILTER (WHERE NOT is_pseudo) AS valid_votes FROM cand GROUP BY 1, 2
), ranked AS (
  SELECT *, row_number() OVER (PARTITION BY state_po, district_number ORDER BY votes DESC, candidate) AS rk
  FROM cand WHERE NOT is_writein AND NOT is_pseudo
), named AS (
  SELECT r.*, c.valid_votes, string_split_regex(""" + CLEAN.format(col="r.candidate") + r""", ' ') AS tok
  FROM ranked r JOIN race c USING (state_po, district_number)
)
SELECT year, state_po, district_number, candidate, votes, party, rk, valid_votes,
       list_extract(tok, 1) AS m_first, list_extract(tok, -1) AS m_last,
       tok AS m_tok, array_to_string(list_slice(tok, 2, len(tok)), '') AS m_rest
FROM named
"""

SQL_F = r"""
WITH f0 AS (
  SELECT cand_id, cycle_year AS year, state_po, district_number, cand_name, cand_ici,
         CAST(ttl_receipts AS DOUBLE) AS ttl_receipts, CAST(ttl_disb AS DOUBLE) AS ttl_disb, CAST(coh_cop AS DOUBLE) AS coh_cop,
         string_split_regex(""" + CLEAN.format(col="split_part(cand_name, ',', 1)") + r""", ' ') AS ltok,
         string_split_regex(""" + CLEAN.format(col="split_part(cand_name, ',', 2)") + r""", ' ') AS ftok
  FROM fec WHERE cycle_year = {y})
SELECT cand_id, year, state_po, district_number, cand_name, cand_ici, ttl_receipts, ttl_disb, coh_cop,
       list_extract(ltok, -1) AS f_last, nullif(list_extract(ftok, 1), '') AS f_first,
       ltok AS f_ltok, array_to_string(ltok, '') AS f_lastall
FROM f0
"""

SQL_PAIRS = r"""
WITH a AS (                                    -- passe 1 : prénom + nom
  SELECT m.state_po, m.district_number, m.candidate, f.cand_id, 'exact' AS method, 1.0 AS confidence
  FROM m JOIN f ON (m.state_po, m.district_number, m.m_first, m.m_last) = (f.state_po, f.district_number, f.f_first, f.f_last)
  QUALIFY row_number() OVER (PARTITION BY m.state_po, m.district_number, m.candidate ORDER BY f.ttl_receipts DESC NULLS LAST, f.cand_id) = 1
      AND count(*) OVER (PARTITION BY f.cand_id) = 1      -- doublon FEC (même personne, 2 identifiants) : on garde celui qui a le plus de recettes
), m1 AS (SELECT * FROM m WHERE NOT EXISTS (SELECT 1 FROM a WHERE a.state_po = m.state_po AND a.district_number = m.district_number AND a.candidate = m.candidate)),
   f1 AS (SELECT * FROM f WHERE NOT EXISTS (SELECT 1 FROM a WHERE a.cand_id = f.cand_id)),
b AS (                                         -- passe 2 : nom + initiale du prénom
  SELECT m1.state_po, m1.district_number, m1.candidate, f1.cand_id, 'initial' AS method, 0.9 AS confidence
  FROM m1 JOIN f1 ON (m1.state_po, m1.district_number, m1.m_last, left(m1.m_first, 1)) = (f1.state_po, f1.district_number, f1.f_last, left(f1.f_first, 1))
  QUALIFY count(*) OVER (PARTITION BY m1.state_po, m1.district_number, m1.candidate) = 1
      AND count(*) OVER (PARTITION BY f1.cand_id) = 1
), m2 AS (SELECT * FROM m1 WHERE NOT EXISTS (SELECT 1 FROM b WHERE b.state_po = m1.state_po AND b.district_number = m1.district_number AND b.candidate = m1.candidate)),
   f2 AS (SELECT * FROM f1 WHERE NOT EXISTS (SELECT 1 FROM b WHERE b.cand_id = f1.cand_id)),
d AS (                                         -- passe 3 : noms composés (LA MALFA / LAMALFA, WALORSKI SWIHART, DEAN CUNNANE)
  SELECT m2.state_po, m2.district_number, m2.candidate, f2.cand_id, 'name_parts' AS method, 0.8 AS confidence
  FROM m2 JOIN f2 ON (m2.state_po, m2.district_number) = (f2.state_po, f2.district_number)
  WHERE left(m2.m_first, 1) = left(f2.f_first, 1)
    AND (ends_with(m2.m_rest, f2.f_lastall) OR list_contains(m2.m_tok, f2.f_last) OR list_contains(f2.f_ltok, m2.m_last))
  QUALIFY count(*) OVER (PARTITION BY m2.state_po, m2.district_number, m2.candidate) = 1
      AND count(*) OVER (PARTITION BY f2.cand_id) = 1
), m3 AS (SELECT * FROM m2 WHERE NOT EXISTS (SELECT 1 FROM d WHERE d.state_po = m2.state_po AND d.district_number = m2.district_number AND d.candidate = m2.candidate)),
   f3 AS (SELECT * FROM f2 WHERE NOT EXISTS (SELECT 1 FROM d WHERE d.cand_id = f2.cand_id)),
c AS (                                         -- passe 4 : nom seul, unique des deux côtés
  SELECT m3.state_po, m3.district_number, m3.candidate, f3.cand_id, 'last_unique' AS method, 0.7 AS confidence
  FROM m3 JOIN f3 ON (m3.state_po, m3.district_number, m3.m_last) = (f3.state_po, f3.district_number, f3.f_last)
  QUALIFY count(*) OVER (PARTITION BY m3.state_po, m3.district_number, m3.candidate) = 1
      AND count(*) OVER (PARTITION BY f3.cand_id) = 1
)
SELECT * FROM a UNION ALL SELECT * FROM b UNION ALL SELECT * FROM d UNION ALL SELECT * FROM c
"""

SQL_FINANCE = r"""
SELECT m.year, m.state_po, m.district_number,
       m.state_po || '-' || lpad(CAST(m.district_number AS VARCHAR), 2, '0')            AS district_id,
       m.candidate, m.party, p.cand_id, f.cand_name AS cand_name_fec, f.cand_ici,
       m.votes, m.valid_votes,
       round(CAST(100 AS DOUBLE) * m.votes / m.valid_votes, 4)                          AS vote_share_pct,
       (m.rk = 1)                                                                       AS is_winner,
       m.rk                                                                             AS rank_in_race,
       f.ttl_receipts, f.ttl_disb, f.coh_cop,
       p.method AS match_method, p.confidence AS match_confidence
FROM pairs p
JOIN m ON (m.state_po, m.district_number, m.candidate) = (p.state_po, p.district_number, p.candidate)
JOIN f ON f.cand_id = p.cand_id
"""

SQL_QUALITY = r"""
SELECT CAST({y} AS INTEGER)                                                               AS year,
       count(*)                                                                           AS medsl_candidates,
       count(p.cand_id)                                                                   AS medsl_matched,
       round(CAST(100 AS DOUBLE) * count(p.cand_id) / count(*), 2)                        AS medsl_match_pct,
       count(*) FILTER (WHERE m.party IN ('DEM', 'REP'))                                  AS major_candidates,
       count(p.cand_id) FILTER (WHERE m.party IN ('DEM', 'REP'))                          AS major_matched,
       round(CAST(100 AS DOUBLE) * count(p.cand_id) FILTER (WHERE m.party IN ('DEM', 'REP'))
             / nullif(count(*) FILTER (WHERE m.party IN ('DEM', 'REP')), 0), 2)           AS major_match_pct,
       round(CAST(100 AS DOUBLE) * sum(m.votes) FILTER (WHERE p.cand_id IS NOT NULL) / sum(m.votes), 2) AS votes_covered_pct,
       count(*) FILTER (WHERE p.method = 'exact')                                         AS n_exact,
       count(*) FILTER (WHERE p.method = 'initial')                                       AS n_initial,
       count(*) FILTER (WHERE p.method = 'name_parts')                                    AS n_name_parts,
       count(*) FILTER (WHERE p.method = 'last_unique')                                   AS n_last_unique,
       (SELECT count(*) FROM f)                                                           AS fec_candidates,
       (SELECT count(DISTINCT cand_id) FROM pairs)                                        AS fec_matched
FROM m LEFT JOIN pairs p ON (m.state_po, m.district_number, m.candidate) = (p.state_po, p.district_number, p.candidate)
"""


def build_year(y, versions, run_id):
    for alias, sql in (("m", SQL_M), ("f", SQL_F)):
        con.register(alias, con.sql(sql.format(y=y, writein_rx=WRITEIN_RX, pseudo_rx=PSEUDO_RX)).to_arrow_table())
    con.register("pairs", con.sql(SQL_PAIRS).to_arrow_table())
    fin = con.sql(SQL_FINANCE).to_arrow_table()
    qual = con.sql(SQL_QUALITY.format(y=y)).to_arrow_table()
    sources = [("medsl_house_district", versions["medsl_house_district"]), ("fec_webl", versions["fec_webl"])]
    for name, data in (("report_finance_vs_result", fin), ("report_finance_match_quality", qual)):
        v = write_partition(name, data, y)
        log_lineage(run_id, name, v, y, sources, data.num_rows)
        extra = ""
        if name == "report_finance_match_quality":
            q = qual.to_pylist()[0]
            extra = (f" | MEDSL {q['medsl_matched']}/{q['medsl_candidates']} ({q['medsl_match_pct']} %)"
                     f" | DEM/REP {q['major_matched']}/{q['major_candidates']} ({q['major_match_pct']} %)"
                     f" | voix couvertes {q['votes_covered_pct']} %")
        print(f"[{name}] year={y}: {data.num_rows:>5} lignes -> gold v{v}{extra}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", type=int)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    versions = dict([open_silver("district", ("silver", "medsl_house_district")), open_silver("fec", ("silver", "fec_webl"))])
    # une année est calculable si elle existe des DEUX côtés
    years = sorted(set(silver_years("district")) & set(r[0] for r in con.execute("SELECT DISTINCT cycle_year FROM fec").fetchall()))
    if a.all:
        todo = years
    elif a.years:
        todo = [y for y in a.years if y in years]
    else:
        todo = [y for y in years if y not in gold_years("report_finance_vs_result")]
    run_id = str(uuid.uuid4())[:8]
    print(f"run {run_id} | silver district v{versions['medsl_house_district']} | silver fec v{versions['fec_webl']}")
    if not todo:
        print("rien à faire")
    for y in todo:
        build_year(y, versions, run_id)


if __name__ == "__main__":
    main()