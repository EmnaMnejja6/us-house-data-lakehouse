"""Utilitaires communs aux six démonstrations lakehouse (étape 6 de l'énoncé).

Chaque démo se lance depuis la racine du projet :
    python src/demos/demo1_schema_evolution.py
et écrit sa sortie console dans docs/demos/ (à coller dans la présentation / la vidéo).
"""
import contextlib
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from deltalake import DeltaTable  # noqa: E402
from common import LANDING, PROJECT_ROOT, S3, table_uri  # noqa: E402

OUT_DIR = PROJECT_ROOT / "docs" / "demos"


def table(layer, name, version=None):
    """Ouvre une table Delta (dernière version, ou une version passée = voyage dans le temps)."""
    return DeltaTable(table_uri(layer, name), version=version, storage_options=S3)


def exists(layer, name):
    return DeltaTable.is_deltatable(table_uri(layer, name), storage_options=S3)


def sql_str(value):
    """Échappe une valeur pour un prédicat SQL entre apostrophes."""
    return str(value).replace("'", "''")


def banner(text):
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


def step(text):
    print(f"\n--- {text}")


def print_table(rows, headers, max_width=46):
    rows = [["" if v is None else re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "?", str(v)) for v in r] for r in rows]
    rows = [[v if len(v) <= max_width else v[: max_width - 3] + "..." for v in r] for r in rows]
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    print(line)
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(v.ljust(w) for v, w in zip(r, widths)))
    if not rows:
        print("(aucune ligne)")


class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            st.write(s)
        return len(s)

    def flush(self):
        for st in self.streams:
            st.flush()


@contextlib.contextmanager
def capture(filename):
    """Affiche la sortie ET l'enregistre dans docs/demos/<filename>."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    path = OUT_DIR / filename
    with path.open("w", encoding="utf-8") as fh:
        old = sys.stdout
        sys.stdout = _Tee(old, fh)
        try:
            yield path
        finally:
            sys.stdout = old
    print(f"\n[sortie enregistrée dans {path.relative_to(PROJECT_ROOT)}]")
