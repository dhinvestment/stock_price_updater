import csv
from typing import List


def load_codes(path: str) -> List[str]:
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        rows = list(reader)

    if not rows:
        raise ValueError(f"Empty code list: {path}")

    header = [column.strip().lower() for column in rows[0]]
    if "code" in header:
        codes = [row[header.index("code")].strip() for row in rows[1:] if row and row[0].strip()]
    else:
        codes = [row[0].strip() for row in rows if row and row[0].strip()]

    unique_codes = sorted({code for code in codes if code})
    if not unique_codes:
        raise ValueError(f"No valid stock codes found in {path}")
    return unique_codes
