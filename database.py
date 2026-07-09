import datetime
import logging
import os
from typing import Any, Dict, List, Optional

import fastparquet as fp
import pandas as pd

import json
from pathlib import Path

import tempfile
import shutil

PARQUET_COLUMNS = [
    "code",
    "trade_date",
    "trade_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
]


def _get_parquet_columns(path: str) -> Optional[List[str]]:
    if not os.path.exists(path):
        return None

    try:
        return fp.ParquetFile(path).columns
    except Exception as exc:
        logging.warning("Failed to read parquet schema from %s: %s", path, exc)
        return None


def _parse_datetime(record: Dict[str, Any]) -> Optional[datetime.datetime]:
    date_str = str(record.get("trade_date", "")).strip()
    time_str = str(record.get("trade_time", "")).strip().zfill(6)
    if not date_str:
        return None
    try:
        parsed_date = datetime.datetime.strptime(date_str, "%Y%m%d").date()
    except ValueError:
        return None

    try:
        parsed_time = datetime.datetime.strptime(time_str, "%H%M%S").time()
    except ValueError:
        try:
            parsed_time = datetime.datetime.strptime(time_str[:4], "%H%M").time()
        except ValueError:
            parsed_time = datetime.time(0, 0)

    return datetime.datetime.combine(parsed_date, parsed_time)


def _build_base_row(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    trade_date = str(record.get("trade_date", "")).strip()
    trade_time = str(record.get("trade_time", "")).strip()
    if not trade_date or not trade_time:
        logging.warning("Skipping invalid row for %s: %s", record.get("code"), record)
        return None

    return {
        "code": record.get("code"),
        "trade_date": trade_date,
        "trade_time": trade_time,
        "open": _to_float(record.get("open")),
        "high": _to_float(record.get("high")),
        "low": _to_float(record.get("low")),
        "close": _to_float(record.get("close")),
        "volume": _to_int(record.get("volume")),
    }

def _convert_to_schema(path: str, base_rows: List[Dict[str, Any]]) -> pd.DataFrame:
    output = []

    for row in base_rows:
        dt = _parse_datetime(row)
        if dt is None:
            continue

        output.append(
            {
                "datetime": dt,
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": row["volume"],
                "symbol": row["code"],
            }
        )

    return pd.DataFrame(
        output,
        columns=["datetime", "open", "high", "low", "close", "volume", "symbol"],
    )

def append_parquet(path: str, rows: List[Dict[str, Any]], dry_run: bool = False) -> int:
    if not rows:
        return 0

    normalized = []
    for record in rows:
        row = _build_base_row(record)
        if row is not None:
            normalized.append(row)

    if not normalized:
        return 0

    df_new = _convert_to_schema(path, normalized)
    if df_new.empty:
        return 0

    df_new = df_new.drop_duplicates(
        subset=["datetime", "symbol"],
        keep="last",
    ).sort_values(["symbol", "datetime"])

    if dry_run:
        return len(df_new)

    base_dir = os.path.dirname(path)
    stem = Path(path).stem
    append_dir = os.path.join(base_dir, f"{stem}_append")
    os.makedirs(append_dir, exist_ok=True)

    total_saved = 0

    df_new["trade_date"] = df_new["datetime"].dt.strftime("%Y%m%d")

    for trade_date, df_day in df_new.groupby("trade_date"):
        df_day = df_day.drop(columns=["trade_date"])

        append_path = os.path.join(
            append_dir,
            f"append_{trade_date}.parquet",
        )

        logging.info(
            "Saving daily append parquet date=%s rows=%d path=%s",
            trade_date,
            len(df_day),
            append_path,
        )

        if os.path.exists(append_path):
            df_old = pd.read_parquet(append_path)
            df_day = pd.concat([df_old, df_day], ignore_index=True)
            df_day = df_day.drop_duplicates(
                subset=["datetime", "symbol"],
                keep="last",
            ).sort_values(["symbol", "datetime"])

        tmp_path = append_path + ".tmp"

        df_day.to_parquet(
            tmp_path,
            engine="pyarrow",
            compression="snappy",
            index=False,
        )

        os.replace(tmp_path, append_path)

        total_saved += len(df_day)

    logging.info("Daily append parquet save completed files_dir=%s", append_dir)

    return len(df_new)

def get_latest_trade_date(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None

    columns = _get_parquet_columns(path)
    if not columns:
        return None

    read_columns = []
    if "trade_date" in columns:
        read_columns = ["trade_date"]
        parse_format = "%Y%m%d"
    elif "date" in columns:
        read_columns = ["date"]
        parse_format = None
    elif "datetime" in columns:
        read_columns = ["datetime"]
        parse_as_date = False
    elif "timestamp" in columns:
        read_columns = ["timestamp"]
        parse_as_date = False
    else:
        return None

    try:
        df = pd.read_parquet(path, columns=read_columns)
    except Exception as exc:
        logging.warning("Failed to read existing parquet file %s: %s", path, exc)
        return None

    if df.empty:
        return None

    column = read_columns[0]
    try:
        if column == "trade_date":
            dates = pd.to_datetime(df[column].astype(str), format=parse_format, errors="coerce")
        else:
            dates = pd.to_datetime(df[column], errors="coerce")
        dates = dates.dt.date
    except Exception as exc:
        logging.warning("Failed to parse date values from %s: %s", path, exc)
        return None

    dates = dates.dropna()
    if dates.empty:
        return None

    return dates.max().strftime("%Y%m%d")


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None

def _state_path_for(path: str) -> str:
    return str(Path(path).with_suffix(Path(path).suffix + ".state.json"))


def get_latest_trade_date_fast(path: str) -> Optional[str]:
    state_path = _state_path_for(path)

    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            latest = data.get("latest_trade_date")
            if latest:
                return latest
        except Exception as exc:
            logging.warning("Failed to read state file %s: %s", state_path, exc)

    return get_latest_trade_date(path)


def save_latest_trade_date(path: str, latest_trade_date: str) -> None:
    state_path = _state_path_for(path)
    os.makedirs(os.path.dirname(state_path), exist_ok=True)

    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "parquet_path": path,
                "latest_trade_date": latest_trade_date,
                "updated_at": datetime.datetime.now().isoformat(),
            },
            f,
            ensure_ascii=False,
            indent=2,
        )