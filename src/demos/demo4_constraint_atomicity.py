"""Démo 4 — Contrainte CHECK et atomicité.

Ajoute une contrainte CHECK sur silver.medsl_house_district, tente d'écrire un lot de 2 lignes dont UNE viole
la contrainte, et prouve qu'AUCUNE des deux n'est écrite (ni nouvelle version, ni nouveau fichier).

    python src/demos/demo4_constraint_atomicity.py
"""
import pyarrow as pa
from deltalake import write_deltalake

from demo_common import S3, banner, capture, print_table, step, table, table_uri

LAYER, NAME = "silver", "medsl_house_district"
CONSTRAINT = "candidate_votes_non_negative"
# « IS NULL OR » : silver accepte NULL (votes non communiqués, courses sans adversaire) ; seul < 0 est interdit.
EXPR = "candidate_votes IS NULL OR candidate_votes >= 0"


def put(t, column, values):
    i = t.schema.get_field_index(column)
    return t.set_column(i, column, pa.array(values, type=t.schema.field(column).type))


def state(dtb):
    return dtb.version(), dtb.to_pyarrow_dataset().count_rows(), sorted(dtb.file_uris())


def main():
    banner(f"DÉMO 4 - contrainte CHECK et atomicité sur {LAYER}.{NAME}")
    dtb = table(LAYER, NAME)

    step("1/ Ajout de la contrainte (vérifiée sur les lignes EXISTANTES, puis sur chaque écriture)")
    key = f"delta.constraints.{CONSTRAINT}"
    if key in (dtb.metadata().configuration or {}):
        print(f"contrainte « {CONSTRAINT} » déjà présente (démo rejouée)")
    else:
        dtb.alter.add_constraint({CONSTRAINT: EXPR})
        print(f"ALTER TABLE ... ADD CONSTRAINT {CONSTRAINT} CHECK ({EXPR})")
    dtb = table(LAYER, NAME)
    print("contraintes actives :", {k: v for k, v in dtb.metadata().configuration.items() if k.startswith("delta.constraints")})

    step("2/ Lot de test : 2 lignes, dont une invalide (candidate_votes = -3)")
    v0, n0, files0 = state(dtb)
    base = dtb.to_pyarrow_dataset().head(2)
    batch = put(base, "dwh_row_id", ["demo-atomicity-ok", "demo-atomicity-bad"])
    batch = put(batch, "candidate", ["DEMO VALID", "DEMO INVALID"])
    batch = put(batch, "candidate_votes", [5, -3])
    batch = put(batch, "_batch_id", ["demo-atomicity"] * 2)
    print_table([[r["dwh_row_id"], r["candidate"], r["candidate_votes"], r["_batch_id"]] for r in batch.to_pylist()],
                ["dwh_row_id", "candidate", "candidate_votes", "_batch_id"])
    print(f"\nAVANT la tentative : {n0} lignes · version {v0} · {len(files0)} fichiers")

    step("3/ Tentative d'écriture (mode append)")
    try:
        write_deltalake(table_uri(LAYER, NAME), batch, mode="append", storage_options=S3)
        print("!! l'écriture a réussi : la contrainte n'est pas appliquée")
    except Exception as e:  # noqa: BLE001
        print(f"{type(e).__name__}: {str(e)[:400]}")

    step("4/ Preuve d'atomicité")
    dtb = table(LAYER, NAME)
    v1, n1, files1 = state(dtb)
    ids = dtb.to_pyarrow_dataset().to_table(columns=["dwh_row_id"]).column("dwh_row_id").to_pylist()
    ok_present = sum(1 for i in ids if i.startswith("demo-atomicity"))
    print_table([["AVANT", n0, v0, len(files0)], ["APRÈS", n1, v1, len(files1)]],
                ["", "lignes", "version", "fichiers"])
    print(f"\nlignes « demo-atomicity-* » présentes : {ok_present}")
    print(f"version inchangée : {v1 == v0} | nombre de lignes inchangé : {n1 == n0} | fichiers inchangés : {files1 == files0}")
    print("-> la ligne VALIDE (5 votes) n'a pas été écrite non plus : la transaction entière est annulée (tout ou rien).\n"
          "   Aucun commit n'a été créé ; le contrôle est fait par l'écrivain avant de valider le commit (C et A de ACID).")


if __name__ == "__main__":
    with capture("demo4_constraint_atomicity.txt"):
        main()
