"""Démo 1 — Évolution de schéma.

Partie A : sur les VRAIES tables bronze, retrouve la (les) colonne(s) apparue(s) entre deux versions
           (on relit le schéma de chaque version) et montre NULL pour les lots antérieurs.
Partie B : table jetable demo/schema_evolution_scratch qui montre le refus SANS autorisation
           (SchemaMismatch) puis l'acceptation AVEC schema_mode="merge".

    python src/demos/demo1_schema_evolution.py
"""
import duckdb
import pyarrow as pa
from deltalake import write_deltalake

from demo_common import S3, banner, capture, exists, print_table, step, table, table_uri

BRONZE_TABLES = ["medsl_house_precinct", "medsl_house_district", "fec_webl"]


def columns_at(layer, name, version):
    return [f.name for f in table(layer, name, version).schema().fields]


def part_a():
    banner("PARTIE A - colonnes apparues dans les tables bronze (schema_mode='merge')")
    found = False
    for name in BRONZE_TABLES:
        if not exists("bronze", name):
            print(f"bronze.{name} : absente, ignorée")
            continue
        latest = table("bronze", name).version()
        step(f"bronze.{name} (versions 0 à {latest})")
        prev, events = None, []
        for v in range(latest + 1):
            cols = columns_at("bronze", name, v)
            if prev is None:
                print(f"v{v} : {len(cols)} colonnes au départ")
            elif cols != prev:
                added = [c for c in cols if c not in prev]
                events.append((v, added))
                print(f"v{v} : +{len(added)} colonne(s) -> {added}   ({len(prev)} -> {len(cols)} colonnes)")
            prev = cols
        if not events:
            print("aucune évolution de schéma sur cette table")
            continue
        found = True

        con = duckdb.connect()
        con.register("t", table("bronze", name).to_pyarrow_dataset())
        for v, added in events:
            for col in added:
                step(f"colonne « {col} » (apparue en v{v}) : valeurs par lot")
                rows = con.execute(
                    f'SELECT _batch_id, count(*) AS lignes, count("{col}") AS non_nulles, '
                    f'count(*) - count("{col}") AS nulles FROM t GROUP BY 1 ORDER BY 1').fetchall()
                print_table(rows, ["_batch_id", "lignes", "non_nulles", "nulles"])
                num = con.execute(
                    f'SELECT count(try_cast("{col}" AS DOUBLE)), '
                    f'avg(try_cast("{col}" AS DOUBLE)), '
                    f'avg(coalesce(try_cast("{col}" AS DOUBLE), 0)) FROM t').fetchone()
                if num[0]:
                    print(f"\nColonne numérique : avg avec NULL = {num[1]:.4f} | avg si on remplaçait NULL par 0 = {num[2]:.4f}")
                    print("-> avg() ignore les NULL mais compte les 0 : remplir par 0 TIRE LA MOYENNE VERS LE BAS.")
                else:
                    print("\n(colonne non numérique : le même raisonnement s'applique aux comptages, count(col) ignore les NULL)")
    if not found:
        print("\nAucune évolution trouvée dans les tables bronze : la partie B suffit à la démonstration.")
    step("Pourquoi NULL (et pas 0) pour les lots antérieurs ?")
    print("NULL dit « la donnée n'existait pas » ; 0 dirait « la valeur était nulle ». Le bronze ne corrige pas et\n"
          "n'invente rien : il garde NULL. C'est au silver (ou à la requête) de décider, avec coalesce(), si 0 est\n"
          "légitime métier (ex. 'pas de redevance avant mars' = 0 €), en le documentant.")


def part_b():
    banner("PARTIE B - refus puis acceptation d'une nouvelle colonne (table jetable demo/)")
    uri = table_uri("demo", "schema_evolution_scratch")
    lot_a = pa.table({"course_id": pa.array([1, 2], pa.int64()),
                      "montant": pa.array([10.0, 22.0]), "_batch_id": ["2025-01", "2025-01"]})
    lot_b = pa.table({"course_id": pa.array([6], pa.int64()), "montant": pa.array([12.0]),
                      "_batch_id": ["2025-03"], "redevance": pa.array([0.75])})

    write_deltalake(uri, lot_a, mode="overwrite", schema_mode="overwrite", storage_options=S3)
    from deltalake import DeltaTable
    v0 = DeltaTable(uri, storage_options=S3).version()
    print(f"table créée : version {v0}, colonnes {[f.name for f in DeltaTable(uri, storage_options=S3).schema().fields]}")

    step("Lot de mars (avec la colonne « redevance »), SANS schema_mode")
    try:
        write_deltalake(uri, lot_b, mode="append", storage_options=S3)
        print("!! l'écriture a réussi : inattendu")
    except Exception as e:  # noqa: BLE001
        print(f"{type(e).__name__}: {str(e)[:300]}")
    v_after_fail = DeltaTable(uri, storage_options=S3).version()
    print(f"-> version après l'échec : {v_after_fail} (inchangée : {v_after_fail == v0})")

    step('Même lot AVEC schema_mode="merge"')
    write_deltalake(uri, lot_b, mode="append", schema_mode="merge", storage_options=S3)
    dt = DeltaTable(uri, storage_options=S3)
    print(f"-> version {dt.version()}, colonnes {[f.name for f in dt.schema().fields]}")
    print_table(
        [[r["course_id"], r["_batch_id"], r["redevance"]] for r in dt.to_pyarrow_table().to_pylist()],
        ["course_id", "_batch_id", "redevance"])
    print("Les lots antérieurs (2025-01) lisent NULL pour la nouvelle colonne.")

    step("Voyage dans le temps : la version d'avant n'a pas la colonne")
    old = DeltaTable(uri, version=v0, storage_options=S3)
    print(f"version {v0} : colonnes {[f.name for f in old.schema().fields]}")


if __name__ == "__main__":
    with capture("demo1_schema_evolution.txt"):
        part_a()
        part_b()
