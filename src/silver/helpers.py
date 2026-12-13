"""Shared DuckDB/Delta helpers for MEDSL, FEC, Census, and synthetic sources; no quality rules are applied here."""

import duckdb
import warnings
from deltalake import DeltaTable, write_deltalake
from common import S3, table_uri

warnings.filterwarnings("ignore", message="Arrow output on a DB-API result")

con = duckdb.connect()


def register(layer, name, alias):
    con.register(alias, DeltaTable(table_uri(layer, name), storage_options=S3).to_pyarrow_dataset())


def save_batch(name, good, bad, batch):
    """Silver: MERGE on dwh_row_id. Quarantine: delete the batch, then append."""
    uri, quri = table_uri("silver", name), table_uri("silver", name + "_quarantine")
    if DeltaTable.is_deltatable(uri, storage_options=S3):
        (DeltaTable(uri, storage_options=S3)
         .merge(source=good, predicate="t.dwh_row_id = s.dwh_row_id",
                source_alias="s", target_alias="t")
         .when_matched_update_all().when_not_matched_insert_all().execute())
    else:
        write_deltalake(uri, good, partition_by=["_batch_id"], storage_options=S3)
    if DeltaTable.is_deltatable(quri, storage_options=S3):
        DeltaTable(quri, storage_options=S3).delete(f"_batch_id = '{batch}'")
    write_deltalake(quri, bad, mode="append", partition_by=["_batch_id"],
                    schema_mode="merge", storage_options=S3)
