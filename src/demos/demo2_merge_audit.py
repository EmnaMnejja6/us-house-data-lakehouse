"""Démo 2 — Correction par MERGE et audit par voyage dans le temps.

Scénario ANNONCÉ (correction SIMULÉE) : un lot de corrections de résultats de district pour 2022.
  - dans les N courses les plus serrées de 2022, les votes du gagnant sont corrigés de -DELTA ;
  - un bulletin « write-in » tardif est ajouté dans la première course (ligne INSÉRÉE).
Chemin : fichier de corrections -> bronze (lot « 2022-corr ») -> silver (MERGE sur dwh_row_id)
         -> gold (recalcul de la partition 2022 par overwrite avec prédicat).
Audit : le même indicateur lu AVANT et APRÈS (DeltaTable(..., version=v)).

    python src/demos/demo2_merge_audit.py [--year 2022] [--n 3] [--delta 250] [--dry-run]

ATTENTION : la démo modifie réellement silver.medsl_house_district et gold (2022 et 2024 par cascade).
Pour revenir en arrière : DeltaTable(uri).restore(<version affichée « avant »>) sur silver, puis
python src/build_gold.py --years 2022   (voir README des démos).
"""
import argparse
import csv
import subprocess
import sys

import duckdb

from demo_common import (LANDING, SRC, banner, capture, exists, print_table, step, table)

NEW_CANDIDATE = "ZZ CORRECTION DEMO WRITE-IN"


def _norm(name):  # identique à ingest_bronze.norm
    import re
    return re.sub(r"[^0-9a-z]+", "_", name.strip().lower()).strip("_")


def _int(x):
    try:
        return int(float(str(x).strip()))
    except ValueError:
        return None


def build_correction(header, rows, targets, new_votes=25):
    """Pure : applique les corrections aux lignes du CSV landing. Retourne (lignes_corrigées, résumé)."""
    idx = {_norm(h): i for i, h in enumerate(header)}
    need = ("state_po", "district", "candidate", "candidatevotes", "totalvotes")
    missing = [c for c in need if c not in idx]
    if missing:
        raise SystemExit(f"Colonnes introuvables dans le CSV landing : {missing} (en-tête : {header})")
    out, summary = [], []
    for n, t in enumerate(targets):
        district = [r for r in rows
                    if r[idx["state_po"]].strip().upper() == t["state_po"]
                    and _int(r[idx["district"]]) == t["district_number"]]
        if not district:
            summary.append((t["state_po"], t["district_number"], "district introuvable dans le CSV", 0))
            continue
        adjust = t["delta"] + (new_votes if n == 0 else 0)
        hit = False
        for r in district:
            r = list(r)
            total = _int(r[idx["totalvotes"]])
            if total is not None and total >= 0:
                r[idx["totalvotes"]] = str(total + adjust)
            if r[idx["candidate"]].strip().upper() == t["candidate"]:
                votes = _int(r[idx["candidatevotes"]])
                if votes is not None:
                    r[idx["candidatevotes"]] = str(votes + t["delta"])
                    hit = True
            out.append(r)
        if n == 0:   # ligne insérée : un write-in tardif (clé dwh_row_id nouvelle -> INSERT)
            new = list(district[0])
            new[idx["candidate"]] = NEW_CANDIDATE
            new[idx["candidatevotes"]] = str(new_votes)
            if "party" in idx:
                new[idx["party"]] = ""
            if "writein" in idx:
                new[idx["writein"]] = "TRUE"
            total = _int(new[idx["totalvotes"]])
            if total is not None and total >= 0:
                new[idx["totalvotes"]] = str(total + adjust)
            out.append(new)
        summary.append((t["state_po"], t["district_number"], "gagnant corrigé" if hit else "gagnant NON trouvé", len(district)))
    return out, summary


def pick_targets(year, n, delta):
    con = duckdb.connect()
    con.register("s", table("silver", "medsl_house_district").to_pyarrow_dataset())
    rows = con.execute(f"""
        WITH r AS (
          SELECT state_po, district_number, candidate, candidate_votes,
                 row_number() OVER (PARTITION BY state_po, district_number ORDER BY candidate_votes DESC, candidate) AS rk
          FROM s WHERE year = {year} AND NOT is_writein AND candidate_votes IS NOT NULL)
        SELECT a.state_po, a.district_number, a.candidate, a.candidate_votes, a.candidate_votes - b.candidate_votes AS margin
        FROM r a JOIN r b ON a.state_po = b.state_po AND a.district_number = b.district_number
        WHERE a.rk = 1 AND b.rk = 2 ORDER BY margin, a.state_po, a.district_number LIMIT {n}""").fetchall()
    return [dict(state_po=r[0], district_number=r[1], candidate=r[2], votes=r[3], margin=r[4], delta=-delta) for r in rows]


def indicator(dt_version, year, ids):
    """Indicateur d'audit lu sur UNE version de silver : votes par parti + détail des districts corrigés."""
    con = duckdb.connect()
    con.register("s", dt_version.to_pyarrow_dataset())
    by_party = con.execute(
        f"SELECT party_simplified, count(*), sum(candidate_votes) FROM s WHERE year = {year} GROUP BY 1 ORDER BY 1").fetchall()
    total = con.execute(f"SELECT count(*), sum(candidate_votes) FROM s WHERE year = {year}").fetchone()
    detail = con.execute(
        f"SELECT state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0') AS d, count(*), sum(candidate_votes) "
        f"FROM s WHERE year = {year} AND state_po || '-' || lpad(CAST(district_number AS VARCHAR), 2, '0') IN ({ids}) "
        f"GROUP BY 1 ORDER BY 1").fetchall()
    return by_party, total, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2022)
    ap.add_argument("--n", type=int, default=3, help="nombre de districts corrigés")
    ap.add_argument("--delta", type=int, default=250, help="votes retirés au gagnant de chaque district")
    ap.add_argument("--dry-run", action="store_true", help="affiche le plan sans rien écrire")
    a = ap.parse_args()

    banner(f"DÉMO 2 - correction par MERGE puis audit (année {a.year}, correction simulée)")
    batch = f"{a.year}-corr"
    src_csv = next((LANDING / str(a.year)).glob("house_district_*.csv"))
    targets = pick_targets(a.year, a.n, a.delta)
    if not targets:
        raise SystemExit("Aucun district candidat dans silver : lance d'abord build_silver.py")
    ids = ", ".join(repr(f"{t['state_po']}-{t['district_number']:02d}") for t in targets)

    step("Plan de la correction (SIMULÉE, annoncée)")
    print_table([[f"{t['state_po']}-{t['district_number']:02d}", t["candidate"], t["votes"], t["margin"], t["delta"]]
                 for t in targets], ["district", "gagnant (avant)", "votes", "marge (avant)", "correction"])
    print(f"+ 1 ligne insérée : « {NEW_CANDIDATE} » (25 votes) dans {targets[0]['state_po']}-{targets[0]['district_number']:02d}")
    if a.dry_run:
        return

    v_silver0 = table("silver", "medsl_house_district").version()
    gold_ok = exists("gold", "report_district_race")
    v_gold0 = table("gold", "report_district_race").version() if gold_ok else None
    print(f"\nversions AVANT : silver.medsl_house_district v{v_silver0}" + (f" | gold.report_district_race v{v_gold0}" if gold_ok else ""))

    step("1/4 Fichier de corrections -> landing/corrections/")
    with src_csv.open(newline="", encoding="utf-8") as f:
        first = f.readline()
        f.seek(0)
        delim = "\t" if "\t" in first else ","
        rd = csv.reader(f, delimiter=delim)
        header = next(rd)
        rows = list(rd)
    corr_rows, summary = build_correction(header, rows, targets)
    print_table(summary, ["État", "district", "résultat", "lignes du district"])
    corr_dir = LANDING / "corrections"      # dossier à part : le glob de ingest_bronze ne le voit pas
    corr_dir.mkdir(parents=True, exist_ok=True)
    corr_path = corr_dir / f"house_district_{a.year}_corrections.csv"
    with corr_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=delim)
        w.writerow(header)
        w.writerows(corr_rows)
    print(f"{len(corr_rows)} lignes écrites dans {corr_path.name} (lot « {batch} »)")

    step("2/4 Bronze : ingestion du lot de corrections (append, jamais d'écrasement du lot d'origine)")
    from ingest_bronze import ingest
    ingest(corr_path, "medsl_house_district", batch, delim)
    print(f"bronze.medsl_house_district -> v{table('bronze', 'medsl_house_district').version()}")

    step("3/4 Silver : MERGE sur dwh_row_id (update si la clé existe, insert sinon)")
    from silver.district import build_district
    build_district(batch)
    dt = table("silver", "medsl_house_district")
    v_silver1 = dt.version()
    merge = next((h for h in dt.history(10) if h.get("operation") == "MERGE"), None)
    if merge:
        print("\nMétriques du MERGE :")
        for k, v in sorted((merge.get("operationMetrics") or {}).items()):
            if "time" not in k.lower():
                print(f"  {k:<32} {v}")
    print(f"\nsilver.medsl_house_district : v{v_silver0} -> v{v_silver1}")

    step("AUDIT silver : même indicateur, deux versions (voyage dans le temps)")
    before = indicator(table("silver", "medsl_house_district", v_silver0), a.year, ids)
    after = indicator(table("silver", "medsl_house_district", v_silver1), a.year, ids)
    print(f"Votes {a.year} par parti")
    print_table([[p, rb, vb, ra, va, (va or 0) - (vb or 0)]
                 for (p, rb, vb), (_, ra, va) in zip(before[0], after[0])],
                ["parti", f"lignes v{v_silver0}", f"votes v{v_silver0}", f"lignes v{v_silver1}", f"votes v{v_silver1}", "écart"])
    print(f"\nTOTAL : {before[1][0]} lignes / {before[1][1]} votes (v{v_silver0})  ->  {after[1][0]} lignes / {after[1][1]} votes (v{v_silver1})"
          f"   écart = {after[1][1] - before[1][1]:+d} votes")
    print("\nDistricts corrigés")
    print_table([[b[0], b[1], b[2], c[1], c[2], c[2] - b[2]] for b, c in zip(before[2], after[2])],
                ["district", "lignes avant", "votes avant", "lignes après", "votes après", "écart"])

    step("Lignes modifiées / insérées (jointure des deux versions sur dwh_row_id)")
    con = duckdb.connect()
    con.register("b", table("silver", "medsl_house_district", v_silver0).to_pyarrow_dataset())
    con.register("n", table("silver", "medsl_house_district", v_silver1).to_pyarrow_dataset())
    diff = con.execute(f"""
        SELECT n.state_po || '-' || lpad(CAST(n.district_number AS VARCHAR), 2, '0'), n.candidate,
               b.candidate_votes, n.candidate_votes,
               CASE WHEN b.dwh_row_id IS NULL THEN 'INSERT' ELSE 'UPDATE' END
        FROM n LEFT JOIN b ON b.dwh_row_id = n.dwh_row_id
        WHERE n.year = {a.year} AND (b.dwh_row_id IS NULL OR b.candidate_votes IS DISTINCT FROM n.candidate_votes
                                      OR b.total_votes IS DISTINCT FROM n.total_votes)
        ORDER BY 1, 2""").fetchall()
    print_table(diff, ["district", "candidat", "votes avant", "votes après", "action"])

    step("4/4 Gold : recalcul de la partition de l'année (overwrite avec prédicat)")
    if not gold_ok:
        print("gold.report_district_race absente : lance build_gold.py puis relance la démo pour cette partie.")
        return
    r = subprocess.run([sys.executable, str(SRC / "build_gold.py"), "--years", str(a.year)],
                       cwd=str(SRC.parent), capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr.strip())
        return
    g1 = table("gold", "report_district_race")
    v_gold1 = g1.version()
    print(f"\ngold.report_district_race : v{v_gold0} -> v{v_gold1}")
    con.register("gb", table("gold", "report_district_race", v_gold0).to_pyarrow_dataset())
    con.register("ga", g1.to_pyarrow_dataset())
    rows = con.execute(f"""
        SELECT b.district_id, b.winner_candidate, a.winner_candidate, b.margin_votes, a.margin_votes,
               b.party_changed, a.party_changed
        FROM gb b JOIN ga a ON a.year = b.year AND a.district_id = b.district_id
        WHERE b.year = {a.year} AND b.district_id IN ({ids}) ORDER BY b.district_id""").fetchall()
    print_table(rows, ["district", "gagnant avant", "gagnant après", "marge avant", "marge après", "chgt parti avant", "chgt parti après"])
    ind = con.execute(f"""
        SELECT (SELECT count(*) FROM gb WHERE year = {a.year} AND party_changed),
               (SELECT count(*) FROM ga WHERE year = {a.year} AND party_changed)""").fetchall()[0]
    print(f"\nIndicateur gold : districts ayant changé de parti en {a.year} : {ind[0]} (v{v_gold0}) -> {ind[1]} (v{v_gold1})")

    step("Lignage : quelle version de silver a produit quelle version de gold")
    if exists("meta", "meta_lineage_log"):
        con.register("lin", table("meta", "meta_lineage_log").to_pyarrow_dataset())
        print_table(con.execute("""
            SELECT run_id, target_table, partition_value, target_version, source_table, source_version, rows_written
            FROM lin ORDER BY run_at DESC, target_table LIMIT 6""").fetchall(),
                    ["run", "cible", "partition", "v cible", "source", "v source", "lignes"])
    print("\nPour annuler la démo : DeltaTable(silver).restore(%d) puis python src/build_gold.py --years %d" % (v_silver0, a.year))


if __name__ == "__main__":
    with capture("demo2_merge_audit.txt"):
        main()
