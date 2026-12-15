"""build_gold_star.py — silver -> gold : constellation complète (9 dim_* + 3 fact_*).

Conforme à docs/images/constellation_simplified.drawio.png et docs/naming_conventions.md :
    PYTHONPATH=src uv run python src/build_gold_star.py           # dimensions + faits (années manquantes)
    PYTHONPATH=src uv run python src/build_gold_star.py --all     # tout recalculer

Dimensions conformes (9, mode overwrite) :
    dim_election, dim_state, dim_district, dim_county, dim_precinct,
    dim_party, dim_candidate, dim_voting_mode, dim_date

Tables de faits (3, partitionnées par year, overwrite par partition + lignage) :
    fact_district_results, fact_precinct_results, fact_campaign_finance
"""
import argparse
import uuid

from deltalake import DeltaTable, write_deltalake

from build_gold import con, gold_years, log_lineage, open_silver, silver_years
from common import S3, table_uri

DIMS = {
    "dim_election": (
        """
        SELECT DISTINCT
               md5(CAST(year AS VARCHAR))                                       AS election_key,
               year,
               CASE WHEN year % 4 = 0 THEN 'PRESIDENTIAL' ELSE 'MIDTERM' END    AS election_type
        FROM district
        WHERE year IS NOT NULL
        ORDER BY year
        """,
        ["medsl_house_district"],
    ),
    "dim_state": (
        """
        SELECT md5(state)   AS state_key,
               state        AS state_po,
               statefp      AS state_fips,
               state_name
        FROM census_state
        ORDER BY state
        """,
        ["census_state"],
    ),
    "dim_district": (
        """
        SELECT DISTINCT
               md5(state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0')) AS district_key,
               state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0')     AS district_id,
               state_po,
               district_number
        FROM district
        WHERE state_po IS NOT NULL AND district_number IS NOT NULL
        ORDER BY state_po, district_number
        """,
        ["medsl_house_district"],
    ),
    "dim_county": (
        """
        SELECT md5(county_fips) AS county_key,
               county_fips,
               countyname       AS county_name,
               state            AS state_po,
               statefp          AS state_fips
        FROM census_county
        ORDER BY county_fips
        """,
        ["census_county"],
    ),
    "dim_precinct": (
        """
        SELECT DISTINCT
               md5(concat_ws('|', state_po, coalesce(county_fips, ''), coalesce(jurisdiction_fips, ''), precinct)) AS precinct_key,
               state_po,
               county_fips,
               jurisdiction_fips,
               max(jurisdiction_name) AS jurisdiction_name,
               precinct
        FROM precinct
        WHERE state_po IS NOT NULL AND precinct IS NOT NULL
        GROUP BY state_po, county_fips, jurisdiction_fips, precinct
        ORDER BY state_po, county_fips, precinct
        """,
        ["medsl_house_precinct"],
    ),
    "dim_party": (
        """
        SELECT DISTINCT
               md5(party_simplified) AS party_key,
               party_simplified
        FROM district
        WHERE party_simplified IS NOT NULL
        ORDER BY party_simplified
        """,
        ["medsl_house_district"],
    ),
    "dim_candidate": (
        """
        SELECT DISTINCT
               md5(state_po || '|' || candidate) AS candidate_key,
               candidate                         AS candidate_name,
               state_po
        FROM district
        WHERE state_po IS NOT NULL AND candidate IS NOT NULL
        ORDER BY state_po, candidate
        """,
        ["medsl_house_district"],
    ),
    "dim_voting_mode": (
        """
        SELECT DISTINCT
               md5(mode_standardized || '|' || CAST(is_total_mode_row AS VARCHAR)) AS voting_mode_key,
               mode_standardized,
               is_total_mode_row
        FROM precinct
        WHERE mode_standardized IS NOT NULL
        ORDER BY mode_standardized, is_total_mode_row
        """,
        ["medsl_house_precinct"],
    ),
    "dim_date": (
        """
        SELECT DISTINCT
               CAST(strftime(cvg_end_date, '%Y%m%d') AS INTEGER) AS date_key,
               cvg_end_date                                      AS full_date,
               year(cvg_end_date)                                AS year,
               month(cvg_end_date)                               AS month,
               day(cvg_end_date)                                 AS day,
               quarter(cvg_end_date)                             AS quarter
        FROM fec
        WHERE cvg_end_date IS NOT NULL
        ORDER BY full_date
        """,
        ["fec_webl"],
    ),
}

FACTS = {
    "fact_district_results": (
        """
        SELECT dwh_row_id,
               md5(CAST(year AS VARCHAR))                                             AS election_key,
               md5(state_po)                                                          AS state_key,
               md5(state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0')) AS district_key,
               md5(coalesce(party_simplified, 'OTHER'))                               AS party_key,
               md5(state_po || '|' || candidate)                                      AS candidate_key,
               year,
               candidate_votes,
               total_votes,
               is_writein,
               is_runoff
        FROM district
        WHERE year = {y}
        """,
        "medsl_house_district",
    ),
    "fact_precinct_results": (
        """
        SELECT dwh_row_id,
               md5(CAST(year AS VARCHAR))                                             AS election_key,
               md5(state_po)                                                          AS state_key,
               md5(state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0')) AS district_key,
               CASE WHEN county_fips IS NOT NULL THEN md5(county_fips) END            AS county_key,
               md5(concat_ws('|', state_po, coalesce(county_fips, ''), coalesce(jurisdiction_fips, ''), precinct)) AS precinct_key,
               md5(coalesce(party_simplified, 'OTHER'))                               AS party_key,
               md5(state_po || '|' || candidate)                                      AS candidate_key,
               md5(mode_standardized || '|' || CAST(is_total_mode_row AS VARCHAR))    AS voting_mode_key,
               year,
               votes,
               is_writein,
               is_special,
               is_non_candidate
        FROM precinct
        WHERE year = {y}
        """,
        "medsl_house_precinct",
    ),
    "fact_campaign_finance": (
        """
        SELECT dwh_row_id,
               md5(CAST(cycle_year AS VARCHAR))                                       AS election_key,
               md5(state_po)                                                          AS state_key,
               md5(state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0')) AS district_key,
               md5(CASE WHEN party_code IN ('DEM', 'REP') THEN party_code ELSE 'OTHER' END) AS party_key,
               CAST(strftime(cvg_end_date, '%Y%m%d') AS INTEGER)                      AS date_key,
               cand_id,
               cand_name,
               cand_ici,
               party_code,
               cycle_year                                                             AS year,
               CAST(ttl_receipts AS DOUBLE)                                           AS ttl_receipts,
               CAST(ttl_disb AS DOUBLE)                                               AS ttl_disb,
               CAST(coh_cop AS DOUBLE)                                                AS coh_cop
        FROM fec
        WHERE cycle_year = {y}
        """,
        "fec_webl",
    ),
}


def build_dims(versions, run_id):
    for name, (sql, srcs) in DIMS.items():
        data = con.sql(sql).to_arrow_table()
        uri = table_uri("gold", name)
        write_deltalake(uri, data, mode="overwrite", storage_options=S3)
        v = DeltaTable(uri, storage_options=S3).version()
        log_lineage(run_id, name, v, "static", [(s, versions[s]) for s in srcs], data.num_rows)
        print(f"[{name}] {data.num_rows:>6} lignes -> gold v{v}")


def write_star_partition(name, data, year):
    """Première écriture : crée la table partitionnée. Ensuite : overwrite de LA SEULE partition `year`."""
    uri = table_uri("gold", name)
    if DeltaTable.is_deltatable(uri, storage_options=S3):
        write_deltalake(uri, data, mode="overwrite", predicate=f"year = {year}",
                        partition_by=["year"], schema_mode="merge", storage_options=S3)
    else:
        write_deltalake(uri, data, partition_by=["year"], storage_options=S3)
    return DeltaTable(uri, storage_options=S3).version()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", type=int)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    versions = dict([
        open_silver("district", ("silver", "medsl_house_district")),
        open_silver("precinct", ("silver", "medsl_house_precinct")),
        open_silver("fec", ("silver", "fec_webl")),
        open_silver("census_state", ("silver", "census_state")),
        open_silver("census_county", ("silver", "census_county")),
    ])
    run_id = uuid.uuid4().hex[:12]
    build_dims(versions, run_id)

    avail = {
        "medsl_house_district": silver_years("district"),
        "medsl_house_precinct": silver_years("precinct"),
        "fec_webl": sorted(r[0] for r in con.execute("SELECT DISTINCT cycle_year FROM fec WHERE cycle_year IS NOT NULL").fetchall()),
    }
    for name, (sql, src_name) in FACTS.items():
        years = avail[src_name]
        todo = years if a.all else (sorted(set(a.years) & set(years)) if a.years else [y for y in years if y not in gold_years(name)])
        for y in todo:
            data = con.sql(sql.format(y=y)).to_arrow_table()
            v = write_star_partition(name, data, y)
            log_lineage(run_id, name, v, y, [(src_name, versions[src_name])], data.num_rows)
            print(f"[{name}] year={y}: {data.num_rows:>5} lignes -> gold v{v}")
        if not todo:
            print(f"[{name}] déjà à jour ({years})")


if __name__ == "__main__":
    main()
