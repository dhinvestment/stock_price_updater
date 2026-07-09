from pathlib import Path
import os
import pandas as pd

SRC_DIR = Path("/mnt/backup_data/stock_price_korea_1580_1min_append")
OUT_DIR = Path("/mnt/backup_data/stock_price_korea_1580_5min_append")

OUT_DIR.mkdir(parents=True, exist_ok=True)


def build_5min_from_1min(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["datetime"] = pd.to_datetime(df["datetime"])

    df = df.drop_duplicates(
        subset=["symbol", "datetime"],
        keep="last",
    ).sort_values(["symbol", "datetime"])

    df_5m = (
        df.set_index("datetime")
        .groupby("symbol")
        .resample("5min", label="right", closed="right")
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()    
    )
    df_5m = df_5m[df_5m["datetime"].dt.strftime("%H%M%S") != "090000"]

    return df_5m[["datetime", "open", "high", "low", "close", "volume", "symbol"]]


files = sorted(SRC_DIR.glob("append_*.parquet"))

if not files:
    raise FileNotFoundError(f"No append parquet files found in {SRC_DIR}")

for src_path in files:
    out_path = OUT_DIR / src_path.name
    tmp_path = str(out_path) + ".tmp"

    if out_path.exists():
        print(f"skip existing: {out_path.name}")
        continue

    print(f"processing: {src_path.name}")

    df_1m = pd.read_parquet(src_path)
    df_5m = build_5min_from_1min(df_1m)

    df_5m.to_parquet(
        tmp_path,
        engine="pyarrow",
        compression="snappy",
        index=False,
    )

    os.replace(tmp_path, out_path)

    print(
        f"saved: {out_path.name} "
        f"rows={len(df_5m)} "
        f"symbols={df_5m['symbol'].nunique()} "
        f"min={df_5m['datetime'].min()} "
        f"max={df_5m['datetime'].max()}"
    )