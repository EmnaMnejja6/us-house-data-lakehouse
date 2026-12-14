"""Démo 6 — Optimisation : compactage des petits fichiers + Z-order, avec mesures avant / après.

Table : silver.medsl_house_precinct (écrite par paquets de 100 000 lignes => plusieurs petits fichiers par lot).
Pour chaque étape (initial -> compact -> z-order) on mesure :
  - le nombre de fichiers actifs du lot ;
  - le nombre de fichiers que le filtre (state_po, county_fips) NE PEUT PAS écarter d'après les min/max du journal
    Delta (« data skipping ») ;
  - le temps médian d'une requête DuckDB (le résultat doit rester identique).

    python src/demos/demo6_optimize.py [--batch 2022] [--rebuild] [--cols state_po,county_fips] [--state TX --county 48201]

--rebuild : reconstruit le lot (delete + append par paquets) pour retrouver de petits fichiers si la démo a déjà tourné.
Les anciens fichiers restent sur le stockage jusqu'à un VACUUM (coût de stockage, voir la présentation).
"""
import argparse
import csv
import json
import statistics
import time

import duckdb
import pyarrow as pa

from demo_common import OUT_DIR, banner, capture, print_table, step, table

LAYER, NAME = "silver", "medsl_house_precinct"
SQL = "SELECT count(*) AS n, sum(votes) AS votes FROM sp WHERE _batch_id = ? AND state_po = ? AND county_fips = ?"


def add_actions(dtb):
    a = dtb.get_add_actions(flatten=True)
    try:
        return pa.table(a)
    except Exception:  # noqa: BLE001
        return pa.Table.from_batches([a])


def measure(label, batch, state, county, runs=5):
    dtb = table(LAYER, NAME)
    files = dtb.file_uris(partition_filters=[("_batch_id", "=", batch)])
    con = duckdb.connect()
    con.register("sp", dtb.to_pyarrow_dataset())
    times, result = [], None
    for i in range(runs + 1):                      # 1er passage = échauffement, ignoré
        t0 = time.perf_counter()
        result = con.execute(SQL, [batch, state, county]).fetchall()[0]
        if i:
            times.append((time.perf_counter() - t0) * 1000)
    may, total, size = "n/d", len(files), "n/d"
    try:
        con.register("aa", add_actions(dtb))
        total, may, size = con.execute(
            'SELECT count(*), count(*) FILTER (WHERE "min.state_po" <= ? AND "max.state_po" >= ? '
            'AND "min.county_fips" <= ? AND "max.county_fips" >= ?), sum(size_bytes) FROM aa WHERE path LIKE ?',
            [state, state, county, county, f"_batch_id={batch}/%"]).fetchone()
    except Exception as e:  # noqa: BLE001
        print(f"  (statistiques min/max indisponibles : {type(e).__name__}: {str(e)[:120]})")
    return dict(etape=label, fichiers=len(files), peut_contenir=may, taille_mo=round(size / 1e6, 1) if isinstance(size, (int, float)) else "n/d",
                median_ms=round(statistics.median(times), 1), min_ms=round(min(times), 1), resultat=f"n={result[0]} votes={result[1]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default="2022", help="lot (partition _batch_id) à optimiser ; 1 lot suffit sur un portable 8 Go")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--cols", default="state_po,county_fips")
    ap.add_argument("--state")
    ap.add_argument("--county")
    a = ap.parse_args()
    cols = [c.strip() for c in a.cols.split(",")]
    pf = [("_batch_id", "=", a.batch)]

    banner(f"DÉMO 6 - compactage et Z-order sur {LAYER}.{NAME} (lot {a.batch})")
    if a.rebuild:
        step("Reconstruction du lot en petits fichiers (silver.precinct.build_precinct)")
        from silver.precinct import build_precinct
        build_precinct(a.batch)

    con = duckdb.connect()
    con.register("sp", table(LAYER, NAME).to_pyarrow_dataset())
    if a.state and a.county:
        state, county = a.state.upper(), a.county
    else:
        rows = con.execute("SELECT state_po, county_fips, count(*) c FROM sp WHERE _batch_id = ? AND county_fips IS NOT NULL "
                           "GROUP BY 1, 2 ORDER BY c, 1, 2", [a.batch]).fetchall()
        if not rows:
            raise SystemExit(f"Lot {a.batch} introuvable dans {LAYER}.{NAME}")
        state, county, c = rows[len(rows) // 2]       # un comté « médian » : ni minuscule ni énorme
    print(f"Requête testée : {SQL.replace('?', '{}').format(repr(a.batch), repr(state), repr(county))}")

    results = [measure("0 initial", a.batch, state, county)]
    if results[0]["fichiers"] <= 1:
        print("\n!! le lot est déjà en 1 fichier : relance avec --rebuild pour retrouver de petits fichiers.")

    step("1/ OPTIMIZE ... compact()  (fusion des petits fichiers de la partition)")
    m = table(LAYER, NAME).optimize.compact(partition_filters=pf)
    print(json.dumps(m, indent=2, default=str))
    results.append(measure("1 après compact", a.batch, state, county))

    step(f"2/ OPTIMIZE ... z_order({cols})  (réorganise les lignes pour que les min/max des fichiers se chevauchent peu)")
    m = table(LAYER, NAME).optimize.z_order(cols, partition_filters=pf)
    print(json.dumps(m, indent=2, default=str))
    results.append(measure(f"2 après z-order", a.batch, state, county))

    step("Résultats (même requête, même résultat, de moins en moins de fichiers à lire)")
    print_table([[r["etape"], r["fichiers"], r["peut_contenir"], r["taille_mo"], r["median_ms"], r["min_ms"], r["resultat"]]
                 for r in results],
                ["étape", "fichiers actifs", "fichiers non écartables", "Mo", "médiane ms", "min ms", "résultat"])
    same = len({r["resultat"] for r in results}) == 1
    print(f"\nrésultat identique à chaque étape : {same}")
    f0, f2 = results[0], results[-1]
    print(f"fichiers : {f0['fichiers']} -> {f2['fichiers']} | temps médian : {f0['median_ms']} ms -> {f2['median_ms']} ms")
    print("Lecture : compact réduit le nombre d'aller-retours S3 et de pieds de page Parquet ; z-order rapproche les lignes\n"
          "d'un même (state_po, county_fips) pour que le moteur puisse ÉCARTER des fichiers sans les lire.\n"
          "Sur un petit volume local le gain de temps peut être faible : le nombre de fichiers est la mesure la plus fiable.")
    print("Les anciens fichiers restent stockés tant qu'on ne lance pas VACUUM (historique conservé = stockage doublé).")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "demo6_optimize.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)


if __name__ == "__main__":
    with capture("demo6_optimize.txt"):
        main()
