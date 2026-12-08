import re
import datetime as dt
import pyarrow as pa
import pyarrow.csv as pacsv
from deltalake import DeltaTable, write_deltalake
from common import LANDING, S3, table_uri


def norm(name: str) -> str:
    return re.sub(r"[^0-9a-z]+", "_", name.strip().lower()).strip("_")


def ingest(path, table, batch_id, delimiter=","):
    uri = table_uri("bronze", table)
    ingested_at = dt.datetime.now(dt.timezone.utc)
    ts = pa.timestamp("us", tz="UTC")

    parse = pacsv.ParseOptions(delimiter=delimiter)
    names = pacsv.open_csv(path, parse_options=parse).schema.names
    conv = pacsv.ConvertOptions(
        column_types={n: pa.string() for n in names},  # everything as text
        strings_can_be_null=True,                       # empty field -> NULL
    )
    reader = pacsv.open_csv(
        path, parse_options=parse, convert_options=conv,
        read_options=pacsv.ReadOptions(block_size=32 * 1024 * 1024),
    )
    new_names = [norm(n) for n in names]
    schema = pa.schema(
        [(n, pa.string()) for n in new_names]
        + [("_source_file", pa.string()), ("_ingested_at", ts), ("_batch_id", pa.string())]
    )

    def batches():
        for b in reader:
            t = pa.Table.from_batches([b]).rename_columns(new_names)
            n = t.num_rows
            t = t.append_column("_source_file", pa.array([path.name] * n, pa.string()))
            t = t.append_column("_ingested_at", pa.array([ingested_at] * n, ts))
            t = t.append_column("_batch_id", pa.array([batch_id] * n, pa.string()))
            yield from t.to_batches()

    # idempotent: remove this batch if it was already loaded, then append
    if DeltaTable.is_deltatable(uri, storage_options=S3):
        DeltaTable(uri, storage_options=S3).delete(f"_batch_id = '{batch_id}'")

    write_deltalake(
        uri, pa.RecordBatchReader.from_batches(schema, batches()),
        mode="append", partition_by=["_batch_id"],
        schema_mode="merge", storage_options=S3,
    )
    print(f"bronze.{table}: batch {batch_id} loaded from {path.name}")

YEARS = [2018, 2020, 2022, 2024]


def one(folder, pattern):
    return next((LANDING / folder).glob(pattern))

if __name__ == "__main__":
    for y in YEARS:
        ingest(one(str(y), "house_district_*.csv"), "medsl_house_district", str(y))

    for y in (2024, 2018, 2020, 2022):
        ingest(one(str(y), "HOUSE_precinct_general*.csv"), "medsl_house_precinct", str(y))

    for y in YEARS:
        ingest(one(str(y), "webl*.txt"), "fec_webl", str(y), delimiter="|")

    ingest(LANDING / "reference" / "national_state2020.txt", "census_state", "static", "|")
    ingest(LANDING / "reference" / "national_county2020.txt", "census_county", "static", "|")
    ingest(LANDING / "candidate_profiles" / "candidate_profiles_synthetic.csv",
           "synthetic_candidate_profiles", "static")