import os
import duckdb
import pyarrow as pa
from dotenv import load_dotenv
from deltalake import DeltaTable, write_deltalake

load_dotenv()
S3 = {
    "AWS_ENDPOINT_URL": os.environ["S3_ENDPOINT"],
    "AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ID"],
    "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_ACCESS_KEY"],
    "AWS_REGION": os.environ["AWS_REGION"],
    "AWS_ALLOW_HTTP": "true",
}
uri = f"s3://{os.environ['S3_BUCKET']}/test/hello"

lot = pa.table({"id": [1, 2, 3], "valeur": [10.0, 20.0, 30.0]})
write_deltalake(uri, lot, mode="overwrite", storage_options=S3)

dt = DeltaTable(uri, storage_options=S3)
print("version:", dt.version())

con = duckdb.connect()
con.register("t", dt.to_pyarrow_dataset())
print(con.sql("SELECT sum(valeur) FROM t").fetchall())