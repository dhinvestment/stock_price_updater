import json
from pathlib import Path

import pyarrow.parquet as pq


def create_state(parquet_path: str):
    pf = pq.ParquetFile(parquet_path)

    # 마지막 row group만 읽기
    table = pf.read_row_group(pf.num_row_groups - 1)
    df = table.to_pandas()

    latest = df["datetime"].max()

    state = {
        "parquet_path": parquet_path,
        "latest_trade_date": latest.strftime("%Y%m%d"),
        "latest_datetime": str(latest),
    }

    state_path = parquet_path + ".state.json"

    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    print(state)


create_state(r"C:\Users\2026\Desktop\workspace\db\backup\v8_market_cache_1min.parquet")