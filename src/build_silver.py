import argparse

from silver.district import build_district
from silver.fec import build_fec
from silver.precinct import build_precinct
from silver.reference import build_reference


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=("reference", "district", "fec", "precinct"))
    args = parser.parse_args()

    if args.only == "reference":
        build_reference()
    else:
        if args.only is None:
            build_reference()
        builders = {
            "district": build_district,
            "fec": build_fec,
            "precinct": build_precinct,
        }
        selected = (args.only,) if args.only else ("district", "fec", "precinct")
        for y in (2018, 2020, 2022, 2024):
            for name in selected:
                builders[name](str(y))