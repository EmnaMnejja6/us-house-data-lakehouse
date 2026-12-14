"""Lance les six démonstrations dans le bon ordre (la 5 en dernier : elle montre l'historique des autres).

    python src/demos/run_all.py --yes            # tout
    python src/demos/run_all.py --only 4         # une seule démo (1 à 6)
Les démos 2 et 3 modifient / effacent des données (voir README.md) : confirmation demandée sans --yes.
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMOS = {
    1: "demo1_schema_evolution.py",
    2: "demo2_merge_audit.py",
    3: "demo3_gdpr_erasure.py",
    4: "demo4_constraint_atomicity.py",
    5: "demo5_history.py",
    6: "demo6_optimize.py",
}
ORDER = [1, 2, 3, 4, 6, 5]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int, choices=sorted(DEMOS))
    ap.add_argument("--yes", action="store_true", help="ne pas demander de confirmation")
    a = ap.parse_args()
    todo = [a.only] if a.only else ORDER
    if not a.yes and {2, 3} & set(todo):
        if input("Les démos 2 (MERGE) et 3 (effacement RGPD) modifient les données. Continuer ? [o/N] ").lower() not in ("o", "y"):
            sys.exit(0)
    for n in todo:
        print(f"\n########## DÉMO {n} ##########")
        r = subprocess.run([sys.executable, str(HERE / DEMOS[n])])
        if r.returncode != 0:
            print(f"!! la démo {n} a échoué (code {r.returncode}) ; arrêt.")
            sys.exit(r.returncode)
