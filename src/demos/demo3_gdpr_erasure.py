"""Démo 3 — Droit à l'effacement (RGPD, art. 17) sur les profils synthétiques de candidats.

Une personne est effacée de TOUTES les couches, en deux temps, puis tracée :
  1. DELETE logique : landing (fichier source), bronze, silver (+ quarantaine) ; contrôle gold.
     -> la personne reste lisible dans les anciennes versions (voyage dans le temps).
  2. VACUUM physique (rétention 0) : les anciens fichiers Parquet sont supprimés du stockage objet.
     -> relire l'ancienne version échoue.
  3. Registre des effacements : meta_erasure_register (aucune donnée personnelle, seulement un hash).

ATTENTION : destructif et irréversible pour la personne choisie (c'est le but). Données 100 % synthétiques.
Ne relance pas generate_candidate_profile.py ensuite : il recréerait la ligne effacée (mode incrémental).
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import uuid

import duckdb
import pyarrow as pa
from deltalake import write_deltalake

from demo_common import (LANDING, S3, banner, capture, exists, print_table, sql_str, step, table, table_uri)

PROFILE = "synthetic_candidate_profiles"
REGISTER_URI = table_uri("meta", "meta_erasure_register")
GOLD_TABLES = ["report_party_share_state_year", "report_district_race", "report_county_party_share"]
PII_COLUMNS = {"email", "phone", "birth_date", "gender", "marital_status", "candidate_natural_key", "fec_cand_id"}


def layers():
    out = [("bronze", PROFILE), ("silver", PROFILE)]
    if exists("silver", PROFILE + "_quarantine"):
        out.append(("silver", PROFILE + "_quarantine"))
    return out


def count_key(layer, name, key, version=None):
    con = duckdb.connect()
    con.register("t", table(layer, name, version).to_pyarrow_dataset())
    return con.execute("SELECT count(*) FROM t WHERE candidate_natural_key = ?", [key]).fetchone()[0]


def pick_subject(key):
    con = duckdb.connect()
    con.register("s", table("silver", PROFILE).to_pyarrow_dataset())
    where = "WHERE candidate_natural_key = ?" if key else "WHERE email IS NOT NULL"
    q = (f"SELECT candidate_natural_key, candidate_name, state_po, fec_cand_id, birth_date, email, phone FROM s {where} "
         "ORDER BY candidate_natural_key LIMIT 1")
    rows = con.execute(q, [key] if key else []).fetchall()
    if not rows:
        raise SystemExit("Profil introuvable dans silver.synthetic_candidate_profiles")
    return rows[0]


def erase_from_landing(key):
    f = LANDING / "candidate_profiles" / "candidate_profiles_synthetic.csv"
    if not f.exists():
        return None
    with f.open(newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        header = next(rd)
        i = header.index("candidate_natural_key")
        rows = list(rd)
    kept = [r for r in rows if r[i] != key]
    removed = len(rows) - len(kept)
    if removed:
        tmp = f.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(kept)
        tmp.replace(f)
    return removed


def gold_scan(name_value):
    """Cherche la personne dans les tables gold : colonnes personnelles et nom dans les colonnes texte."""
    rows = []
    for g in GOLD_TABLES:
        if not exists("gold", g):
            continue
        dtb = table("gold", g)
        fields = dtb.schema().fields
        pii = sorted(f.name for f in fields if f.name in PII_COLUMNS)
        con = duckdb.connect()
        con.register("g", dtb.to_pyarrow_dataset())
        hits = 0
        for f in fields:
            if "string" in str(f.type).lower() or "varchar" in str(f.type).lower():
                hits += con.execute(f'SELECT count(*) FROM g WHERE upper("{f.name}") = upper(?)', [name_value]).fetchone()[0]
        rows.append((g, ", ".join(pii) or "aucune", hits))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", help="candidate_natural_key à effacer (défaut : premier profil de silver)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-landing", action="store_true", help="ne pas réécrire le CSV de la zone d'atterrissage")
    a = ap.parse_args()

    banner("DÉMO 3 - droit à l'effacement (RGPD art. 17)")
    key, name, state, fec, birth, email, phone = pick_subject(a.key)
    step("Personne concernée (profil SYNTHÉTIQUE) - données avant effacement")
    print_table([[key, name, state, fec, birth, email, phone]],
                ["candidate_natural_key", "candidate_name", "state", "fec_cand_id", "birth_date", "email", "phone"])
    pred = f"candidate_natural_key = '{sql_str(key)}'"
    L = layers()
    v_before = {f"{l}.{n}": table(l, n).version() for l, n in L}
    n_before = {f"{l}.{n}": count_key(l, n, key) for l, n in L}
    print("\nVersions et lignes concernées AVANT :")
    print_table([[k, v_before[k], n_before[k]] for k in v_before], ["table", "version", "lignes de la personne"])
    if a.dry_run:
        print("\n(dry-run : rien n'est modifié)")
        return

    requested_at = dt.datetime.now(dt.timezone.utc)
    step("1/ DELETE logique (landing -> bronze -> silver -> quarantaine)")
    deleted = {}
    if not a.skip_landing:
        removed = erase_from_landing(key)
        print(f"landing/candidate_profiles/candidate_profiles_synthetic.csv : {removed if removed is not None else 'fichier absent'} ligne(s) retirée(s)")
    landing_erased = (not a.skip_landing) and bool(removed)
    for l, n in L:
        res = table(l, n).delete(pred)
        deleted[f"{l}.{n}"] = res.get("num_deleted_rows", 0)
        print(f"{l}.{n} : {res.get('num_deleted_rows', '?')} ligne(s) supprimée(s) -> v{table(l, n).version()}")
    v_after_delete = {f"{l}.{n}": table(l, n).version() for l, n in L}

    step("Contrôle de la version COURANTE (doit être 0) et de l'ancienne version (doit rester lisible)")
    rows = []
    for l, n in L:
        k = f"{l}.{n}"
        rows.append([k, count_key(l, n, key), f"v{v_before[k]}", count_key(l, n, key, v_before[k])])
    print_table(rows, ["table", "lignes (courante)", "version avant", "lignes (voyage dans le temps)"])
    print("-> effacé de la version courante, MAIS encore lisible dans l'historique : le DELETE seul ne suffit pas au RGPD.")

    step("Gold : la personne y figure-t-elle ?")
    print_table(gold_scan(name), ["table gold", "colonnes personnelles", "occurrences du nom"])
    print("Gold ne contient que des agrégats (votes, parts). Un nom de candidat y apparaît comme résultat électoral public\n"
          "(exception art. 17(3) : intérêt public / obligation légale) ; aucune donnée du profil (email, téléphone, naissance).")

    step("2/ VACUUM physique (rétention 0 h) - fichiers qui seront supprimés")
    removed_files = 0
    for l, n in L:
        dtb = table(l, n)
        dry = dtb.vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=True)
        print(f"{l}.{n} : {len(dry)} fichier(s) obsolète(s)")
        files = dtb.vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False)
        removed_files += len(files)
    print(f"-> {removed_files} fichier(s) supprimé(s) du stockage objet.")

    step("Relecture des anciennes versions APRÈS le VACUUM")
    unreadable = True
    rows = []
    for l, n in L:
        k = f"{l}.{n}"
        try:
            c = count_key(l, n, key, v_before[k])
            rows.append([k, f"v{v_before[k]}", f"ENCORE LISIBLE ({c} ligne)"])
            unreadable = unreadable and c == 0
        except Exception as e:  # noqa: BLE001
            rows.append([k, f"v{v_before[k]}", f"illisible : {type(e).__name__}"])
    print_table(rows, ["table", "version", "résultat"])
    after = {f"{l}.{n}": table(l, n).to_pyarrow_dataset().count_rows() for l, n in L}
    print("Version courante toujours saine :", after)

    step("3/ Registre des effacements (aucune donnée personnelle : seulement un hash de la clé)")
    now = dt.datetime.now(dt.timezone.utc)
    ts = pa.timestamp("us", tz="UTC")
    rec = pa.table({
        "erasure_id": [uuid.uuid4().hex[:8]],
        "request_ref": [f"DEMO-RGPD-{now:%Y%m%d-%H%M%S}"],
        "requested_at": pa.array([requested_at], ts),
        "executed_at": pa.array([now], ts),
        "subject_sha256": [hashlib.sha256(key.encode()).hexdigest()],
        "legal_basis": ["RGPD art. 17(1)"],
        "layers_erased": [";".join(["landing"] * landing_erased + [f"{l}/{n}" for l, n in L])],
        "rows_deleted": pa.array([sum(deleted.values())], pa.int64()),
        "versions_before": [json.dumps(v_before)],
        "versions_after_delete": [json.dumps(v_after_delete)],
        "vacuum_done": [True],
        "vacuum_files_removed": pa.array([removed_files], pa.int64()),
        "old_versions_unreadable": [bool(unreadable)],
        "landing_erased": [bool(landing_erased)],
    })
    write_deltalake(REGISTER_URI, rec, mode="append", storage_options=S3)
    reg = table("meta", "meta_erasure_register")
    print(f"meta_erasure_register v{reg.version()} :")
    con = duckdb.connect()
    con.register("r", reg.to_pyarrow_dataset())
    print_table(con.execute("SELECT erasure_id, request_ref, subject_sha256, layers_erased, rows_deleted, "
                            "vacuum_files_removed, old_versions_unreadable FROM r ORDER BY executed_at DESC LIMIT 5").fetchall(),
                ["id", "demande", "sha256 (clé)", "couches", "lignes", "fichiers vacuum", "anciennes v. illisibles"])


if __name__ == "__main__":
    with capture("demo3_gdpr_erasure.txt"):
        main()
