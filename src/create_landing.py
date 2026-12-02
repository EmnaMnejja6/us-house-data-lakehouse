#!/usr/bin/env python3
"""Create the landing zone: one folder per batch (election year).

    data/landing/
    ├── 2018/  house_district_2018.csv  HOUSE_precinct_general_2018.csv  webl18.txt
    ├── 2020/  ...
    ├── 2022/  ...
    ├── 2024/  ...
    └── reference/  national_state2020.txt  national_county2020.txt

Run from any directory:
    python src/create_landing.py            # copy files
    python src/create_landing.py --move      # move instead of copy
    python src/create_landing.py --dry-run   # show what would happen
Re-running is safe: files already in place are skipped.
"""
import argparse
import csv
import re
import shutil
import sys
from pathlib import Path

YEARS = (2018, 2020, 2022, 2024)
PRECINCT = re.compile(r"^HOUSE_precinct_general[-_](\d{4})\.csv$")
FEC = re.compile(r"^webl(\d{2})\.txt$")
DISTRICT_FILE = "1976-2024-house.tab"
REFERENCE = ("national_state2020.txt", "national_county2020.txt")
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def place(src: Path, dst: Path, move: bool, dry: bool) -> str:
    if dst.exists():
        return "skip (exists)"
    if dry:
        return "would " + ("move" if move else "copy")
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.move if move else shutil.copy2)(src, dst)
    return "moved" if move else "copied"


def split_district(src: Path, dest: Path, dry: bool) -> None:
    """Split the multi-year district file into one file per year (kept years only)."""
    targets = {y: dest / str(y) / f"house_district_{y}.csv" for y in YEARS}
    if all(t.exists() for t in targets.values()):
        for y, t in targets.items():
            print(f"  [{y}] {t.name:<32} skip (exists)")
        return
    if dry:
        for y, t in targets.items():
            print(f"  [{y}] {t.name:<32} would create (split from {src.name})")
        return
    with src.open(newline="", encoding="utf-8") as f:
        first = f.readline()
        f.seek(0)
        delim = "\t" if "\t" in first else ","  # MEDSL .tab files are sometimes comma-separated
        reader = csv.reader(f, delimiter=delim)
        header = next(reader)
        iy = header.index("year")
        files, writers, counts = {}, {}, {y: 0 for y in YEARS}
        try:
            for y, t in targets.items():
                t.parent.mkdir(parents=True, exist_ok=True)
                files[y] = t.open("w", newline="", encoding="utf-8")
                writers[y] = csv.writer(files[y])
                writers[y].writerow(header)
            for row in reader:
                try:
                    y = int(row[iy])
                except ValueError:
                    continue
                if y in writers:
                    writers[y].writerow(row)
                    counts[y] += 1
        finally:
            for fh in files.values():
                fh.close()
    for y, t in targets.items():
        print(f"  [{y}] {t.name:<32} created ({counts[y]:,} rows)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default="data", help="folder with the raw files (default: data)")
    ap.add_argument("--dest", default="data/landing", help="landing folder (default: data/landing)")
    ap.add_argument("--move", action="store_true", help="move files instead of copying")
    ap.add_argument("--dry-run", action="store_true", help="print actions without changing anything")
    a = ap.parse_args()
    src, dest = Path(a.src), Path(a.dest)
    if not src.is_absolute():
        src = PROJECT_ROOT / src
    if not dest.is_absolute():
        dest = PROJECT_ROOT / dest
    if not src.is_dir():
        print(f"Source folder not found: {src}", file=sys.stderr)
        return 1

    for y in YEARS:
        if not a.dry_run:
            (dest / str(y)).mkdir(parents=True, exist_ok=True)
    if not a.dry_run:
        (dest / "reference").mkdir(parents=True, exist_ok=True)

    print("District results (split by year):")
    d = src / DISTRICT_FILE
    if d.exists():
        split_district(d, dest, a.dry_run)
    else:
        print(f"  MISSING {DISTRICT_FILE}")

    print("Precinct results and FEC finance:")
    found = set()
    for f in sorted(src.iterdir()):
        if not f.is_file():
            continue
        m = PRECINCT.match(f.name)
        y = int(m.group(1)) if m else None
        if not m:
            m = FEC.match(f.name)
            y = 2000 + int(m.group(1)) if m else None
        if y in YEARS:
            found.add((f.name, y))
            print(f"  [{y}] {f.name:<32} {place(f, dest / str(y) / f.name, a.move, a.dry_run)}")

    print("Reference files:")
    for name in REFERENCE:
        f = src / name
        if f.exists():
            print(f"  {name:<36} {place(f, dest / 'reference' / name, a.move, a.dry_run)}")
        else:
            print(f"  MISSING {name}")

    expected = len(YEARS) * 2
    if len(found) != expected:
        print(f"\nWarning: expected {expected} precinct+FEC files, found {len(found)}.")
    print("\nDone." + (" (dry run, nothing changed)" if a.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
