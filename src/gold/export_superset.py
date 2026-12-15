from pathlib import Path
import sys
import duckdb
from deltalake import DeltaTable

sys.path.insert(0, "src")
from common import S3, table_uri

out_dir = Path("data/gold_db")
out_dir.mkdir(parents=True, exist_ok=True)
con = duckdb.connect(str(out_dir / "lakehouse_gold.duckdb"))

for name in ("report_party_share_state_year", "report_district_race", "report_county_party_share"):
    ds = DeltaTable(table_uri("gold", name), storage_options=S3).to_pyarrow_dataset()
    con.register("src_tbl", ds)
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM src_tbl")
    print(f"Exported gold.{name}")

con.close()