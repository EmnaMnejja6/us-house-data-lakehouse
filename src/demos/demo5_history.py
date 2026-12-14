"""Démo 5 — Historique : le journal de transactions (_delta_log) d'une table.

Affiche chaque version (opération, paramètres, métriques) puis le contenu brut d'un commit JSON.
À lancer APRÈS les démos 2 à 4 pour avoir un historique riche (WRITE, MERGE, DELETE, ADD CONSTRAINT, VACUUM...).

    python src/demos/demo5_history.py [--table silver/medsl_house_district] [--raw <version>]
"""
import argparse
import csv
import datetime as dt
import json
import textwrap
from urllib.parse import urlsplit

from demo_common import OUT_DIR, S3, banner, capture, print_table, step, table, table_uri

EXPLAIN = {
    "WRITE": "écriture de fichiers Parquet (création ou append) : nouveaux fichiers 'add'",
    "MERGE": "upsert : fichiers contenant des clés touchées réécrits (remove + add), lignes insérées/mises à jour",
    "DELETE": "suppression logique : les fichiers touchés sont marqués 'remove' et réécrits sans les lignes",
    "UPDATE": "mise à jour de lignes (réécriture des fichiers concernés)",
    "ADD CONSTRAINT": "contrainte CHECK enregistrée dans les métadonnées de la table (aucune donnée écrite)",
    "SET TBLPROPERTIES": "propriété de table modifiée (métadonnées)",
    "OPTIMIZE": "compactage / Z-order : petits fichiers remplacés par des fichiers plus gros (remove + add)",
    "VACUUM START": "début de la suppression PHYSIQUE des fichiers obsolètes",
    "VACUUM END": "fin du VACUUM ; les anciennes versions qui en dépendaient ne sont plus lisibles",
    "RESTORE": "retour à une version antérieure (nouveau commit)",
    "CREATE TABLE": "création de la table",
    "CREATE OR REPLACE TABLE": "création / remplacement de la table",
}
KEEP_METRICS = ("num_added_files", "num_removed_files", "num_added_rows", "num_removed_rows", "num_output_rows",
                "num_source_rows", "num_target_rows_inserted", "num_target_rows_updated", "num_target_rows_deleted",
                "num_target_rows_copied", "num_deleted_rows", "num_copied_rows", "numFilesAdded", "numFilesRemoved")


def short(v, n=60):
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return s if len(s) <= n else s[: n - 3] + "..."


def fmt_params(p):
    return "; ".join(f"{k}={short(v, 45)}" for k, v in (p or {}).items()) or "-"


def fmt_metrics(m):
    items = [(k, v) for k, v in (m or {}).items() if k in KEEP_METRICS and v not in (0, None, "0")]
    return ", ".join(f"{k.replace('num_', '').replace('_', ' ')}={v}" for k, v in items) or "-"


def show_history(layer, name):
    dtb = table(layer, name)
    hist = dtb.history()
    latest = dtb.version()
    rows, csv_rows = [], []
    for i, h in enumerate(reversed(hist)):          # du plus ancien au plus récent
        v = h.get("version", None)
        v = i if v is None else v
        ts = h.get("timestamp")
        when = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        op = h.get("operation", "?")
        rows.append([v, when, op, fmt_params(h.get("operationParameters")), fmt_metrics(h.get("operationMetrics"))])
        csv_rows.append([v, when, op, json.dumps(h.get("operationParameters"), default=str),
                         json.dumps(h.get("operationMetrics"), default=str)])
    print(f"{layer}.{name} : {len(hist)} commit(s) dans l'historique visible, version courante = {latest}\n")
    print_table(rows, ["v", "horodatage (UTC)", "opération", "paramètres", "métriques"], max_width=70)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"demo5_history_{layer}_{name}.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["version", "timestamp_utc", "operation", "parameters", "metrics"])
        w.writerows(csv_rows)
    step("Lecture : ce que chaque opération a fait")
    seen = []
    for r in rows:
        if r[2] not in seen:
            seen.append(r[2])
    for op in seen:
        print(f"- {op:<16} {EXPLAIN.get(op, '(voir la documentation Delta)')}")
    print("\nUne version = un fichier JSON dans _delta_log/. Les actions 'add' / 'remove' de chaque commit définissent\n"
          "quels fichiers Parquet composent la table à cette version : c'est ce qui rend ACID et voyage dans le temps possibles.")
    return latest


def show_raw(layer, name, version):
    from pyarrow import fs
    endpoint = urlsplit(S3["AWS_ENDPOINT_URL"])
    s3 = fs.S3FileSystem(endpoint_override=endpoint.netloc, scheme=endpoint.scheme,
                         access_key=S3["AWS_ACCESS_KEY_ID"], secret_key=S3["AWS_SECRET_ACCESS_KEY"],
                         region=S3["AWS_REGION"])
    path = f"{table_uri(layer, name).removeprefix('s3://')}/_delta_log/{version:020d}.json"
    step(f"Contenu brut du commit v{version}  ({path})")
    with s3.open_input_stream(path) as f:
        for line in f.read().decode().splitlines():
            action = json.loads(line)
            kind = next(iter(action))
            text = json.dumps(action[kind])
            print(f"{kind} ->")
            print(textwrap.fill(text[:420], width=96, initial_indent="  ", subsequent_indent="  ")
                  + ("  ... (tronqué)" if len(text) > 420 else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", default="silver/medsl_house_district", help="couche/nom de la table")
    ap.add_argument("--raw", type=int, help="version dont on affiche le JSON brut (défaut : la dernière)")
    a = ap.parse_args()
    layer, name = a.table.split("/", 1)
    with capture("demo5_history.txt"):
        banner(f"DÉMO 5 - historique de {layer}.{name}")
        latest = show_history(layer, name)
        show_raw(layer, name, a.raw if a.raw is not None else latest)
