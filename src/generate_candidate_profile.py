"""
Génération de profils SYNTHÉTIQUES pour les candidats (démo droit à l'effacement RGPD).

Entrées  : data/landing/<année>/house_district_<année>.csv   (MEDSL, noms des candidats)
           data/landing/<année>/webl<aa>.txt                 (FEC, pour retrouver fec_cand_id)
Sortie   : data/landing/candidate_profiles/candidate_profiles_synthetic.csv

Colonnes générées : birth_date, gender, marital_status, email, phone, is_synthetic
Toutes les valeurs sont FICTIVES et ne décrivent pas les vrais candidats.
  - email   : domaine réservé example.org
  - phone   : plage fictive 555-01XX
  - is_synthetic = True sur chaque ligne

Le script est déterministe : même graine + même nom => même profil.
Une personne présente en 2018 et 2024 n'a qu'une ligne.

Mode INCRÉMENTAL : si le fichier de sortie existe déjà, les lignes existantes ne sont
jamais modifiées. Seuls les candidats absents du fichier (nouveau lot, nouvelle année)
sont ajoutés. Les années sont détectées automatiquement dans data/landing/.
Option --full : régénère tout le fichier depuis zéro.

Usage (depuis n'importe quel répertoire) :
    python src/generate_candidate_profile.py
"""
import argparse
import hashlib
import random
import re
import unicodedata
from datetime import date
from pathlib import Path

import pandas as pd

SEED = 42
PROJECT_ROOT = Path(__file__).resolve().parent.parent
LANDING = PROJECT_ROOT / "data" / "landing"
OUT_DIR = LANDING / "candidate_profiles"
OUT_FILE = OUT_DIR / "candidate_profiles_synthetic.csv"

# Lignes qui ne sont pas des personnes (votes blancs, nuls, écriture manuelle...)
NON_PERSON = {
    "WRITEIN", "WRITE-IN", "SCATTERING", "SCATTER", "VOID", "BLANK", "BLANKS",
    "UNDERVOTES", "OVERVOTES", "MISCELLANEOUS", "PRO-LIFE", "INDEPENDENT",
    "NONE", "OTHER", "OTHERS",
}
SUFFIXES = {"JR", "SR", "II", "III", "IV", "V"}
TITLES = {"MR", "MRS", "MS", "DR", "HON", "REV", "PROF"}

GENDERS = ["F", "M"]
MARITAL = ["married", "single", "divorced", "widowed"]
MARITAL_WEIGHTS = [60, 20, 15, 5]


# ----------------------------------------------------------------- noms
def _ascii_upper(text: str) -> str:
    """Retire les caractères non ASCII (accents, apostrophes typographiques,
    caractères corrompus du type 'Ã') pour obtenir une clé stable entre fichiers."""
    # 'â' au milieu d'un nom MAJUSCULE = apostrophe typographique corrompue (D’ESPOSITO)
    text = str(text).replace("\u00e2", "")
    text = unicodedata.normalize("NFKD", text)
    return text.encode("ascii", "ignore").decode("ascii").upper()


def clean_display(raw: str) -> str:
    """Nom lisible pour le CSV : retire les antislashs d'échappement."""
    return raw.replace('\\"', '"')


def parse_medsl_name(raw: str):
    """'JOSEPH \\"JOE\\" KAUFMAN' -> ('JOSEPH', 'KAUFMAN'). None si ce n'est pas une personne."""
    s = _ascii_upper(raw).replace('\\"', '"')
    nick = re.findall(r'"([^"]+)"', s)
    s = re.sub(r'"[^"]*"', " ", s)
    s = re.sub(r"[^A-Z\- ]", " ", s)
    tokens = [t for t in s.split() if t not in SUFFIXES and t not in TITLES]
    if not tokens or " ".join(tokens) in NON_PERSON:
        return None
    if len(tokens) == 1 and nick:  # '"ROB" ANDERSON'
        tokens = [re.sub(r"[^A-Z]", "", nick[0]), tokens[0]]
    if len(tokens) < 2:
        return None
    first = next((t for t in tokens[:-1] if len(t) > 1), tokens[0])  # 'A DONALD MCEACHIN'
    return first, tokens[-1]


def parse_fec_name(raw: str):
    """'HUIZENGA, WILLIAM P' -> ('WILLIAM', 'HUIZENGA')."""
    s = _ascii_upper(raw)
    if "," not in s:
        return None
    last_part, first_part = s.split(",", 1)
    last_tokens = [t for t in re.sub(r"[^A-Z\- ]", " ", last_part).split() if t not in SUFFIXES]
    first_tokens = [t for t in re.sub(r"[^A-Z\- ]", " ", first_part).split()
                    if t not in SUFFIXES and t not in TITLES]
    if not last_tokens or not first_tokens:
        return None
    first = next((t for t in first_tokens if len(t) > 1), first_tokens[0])
    return first, last_tokens[-1]


# ------------------------------------------------------------ lecture
def detect_years() -> tuple:
    """Années = sous-dossiers data/landing/<aaaa>/ qui contiennent un fichier house_district."""
    years = sorted(int(d.name) for d in LANDING.iterdir()
                   if d.is_dir() and d.name.isdigit()
                   and (d / f"house_district_{d.name}.csv").exists())
    if not years:
        raise SystemExit("Aucune année trouvée dans data/landing/<aaaa>/")
    return tuple(years)


def load_medsl(years) -> pd.DataFrame:
    frames = []
    for y in years:
        path = LANDING / str(y) / f"house_district_{y}.csv"
        frames.append(pd.read_csv(path, dtype=str, keep_default_na=False))
    df = pd.concat(frames, ignore_index=True)
    df = df[df["writein"].str.upper() != "TRUE"]
    return df[["year", "state_po", "district", "candidate"]]


def load_fec(years) -> pd.DataFrame:
    frames = []
    for y in years:
        path = LANDING / str(y) / f"webl{str(y)[2:]}.txt"
        if not path.exists():
            continue
        frames.append(pd.read_csv(path, sep="|", dtype=str, keep_default_na=False))
    df = pd.concat(frames, ignore_index=True)
    return df[df["CAND_ID"].str.startswith("H")][["CAND_ID", "CAND_NAME", "CAND_OFFICE_ST"]]


# ----------------------------------------------------------- génération
def rng_for(key: str) -> random.Random:
    digest = hashlib.sha256(f"{SEED}|{key}".encode()).hexdigest()
    return random.Random(int(digest, 16))


def make_profile(key: str, first: str, last: str, used_emails: set, used_phones: set) -> dict:
    r = rng_for(key)
    birth = date(r.randint(1940, 1996), r.randint(1, 12), r.randint(1, 28))
    gender = r.choice(GENDERS)
    marital = r.choices(MARITAL, weights=MARITAL_WEIGHTS)[0]

    base = f"{first.lower()}.{last.lower()}".replace("-", "")
    email, n = f"{base}@example.org", 1
    while email in used_emails:
        n += 1
        email = f"{base}{n}@example.org"
    used_emails.add(email)

    while True:
        phone = f"+1-{r.randint(200, 989)}-555-01{r.randint(0, 99):02d}"
        if phone not in used_phones:
            used_phones.add(phone)
            break

    return {
        "birth_date": birth.isoformat(),
        "gender": gender,
        "marital_status": marital,
        "email": email,
        "phone": phone,
        "is_synthetic": True,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="régénère tout le fichier")
    args = ap.parse_args()

    years = detect_years()
    medsl = load_medsl(years)
    fec = load_fec(years)

    # Profils déjà générés : conservés tels quels (mode incrémental)
    if OUT_FILE.exists() and not args.full:
        existing = pd.read_csv(OUT_FILE, dtype=str, keep_default_na=False)
    else:
        existing = pd.DataFrame()
    known = set(existing["candidate_natural_key"]) if len(existing) else set()

    people, skipped = {}, 0
    for state, raw in zip(medsl["state_po"], medsl["candidate"]):
        parsed = parse_medsl_name(raw)
        if parsed is None:
            skipped += 1
            continue
        first, last = parsed
        key = f"{state}|{first}|{last}"
        entry = people.setdefault(key, {"state_po": state, "first": first, "last": last,
                                         "names_seen": set(), "fec_ids": set()})
        entry["names_seen"].add(raw)

    # Rapprochement best-effort avec les identifiants FEC (même état + prénom + nom)
    for cid, name, state in zip(fec["CAND_ID"], fec["CAND_NAME"], fec["CAND_OFFICE_ST"]):
        parsed = parse_fec_name(name)
        if parsed:
            key = f"{state}|{parsed[0]}|{parsed[1]}"
            if key in people:
                people[key]["fec_ids"].add(cid)

    # E-mails et téléphones déjà attribués : on ne les réutilise jamais
    used_emails = set(existing["email"]) if len(existing) else set()
    used_phones = set(existing["phone"]) if len(existing) else set()

    new_rows = []
    for key in sorted(people):
        if key in known:
            continue
        p = people[key]
        row = {
            "candidate_natural_key": key,
            "candidate_name": clean_display(max(p["names_seen"], key=lambda n: (len(n), n))),
            "state_po": p["state_po"],
            "fec_cand_id": ";".join(sorted(p["fec_ids"])),
        }
        row.update(make_profile(key, p["first"], p["last"], used_emails, used_phones))
        new_rows.append(row)

    out = pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True) if new_rows else existing
    if len(out):
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out.to_csv(OUT_FILE, index=False)

    matched = (out["fec_cand_id"] != "").sum() if len(out) else 0
    print(f"Années détectées              : {', '.join(map(str, years))}")
    print(f"Lignes MEDSL lues             : {len(medsl)}")
    print(f"Lignes ignorées (non-personne): {skipped}")
    print(f"Candidats déjà dans le fichier: {len(known)} (non modifiés)")
    print(f"Nouveaux candidats ajoutés    : {len(new_rows)}")
    print(f"Total                         : {len(out)} (dont FEC: {matched})")
    print(f"Fichier                       : {OUT_FILE}")


if __name__ == "__main__":
    main()
