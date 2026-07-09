import io
import requests
import pandas as pd

OUT = "us_symbols.csv"

url = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"

headers = {
    "User-Agent": "Mozilla/5.0"
}

r = requests.get(url, headers=headers, timeout=30)
r.raise_for_status()

sp500 = pd.read_csv(io.StringIO(r.text))

df = pd.DataFrame({
    "symbol": (
        sp500["Symbol"]
        .astype(str)
        .str.replace(".", "-", regex=False)
        .str.strip()
    )
})

df = (
    df.dropna()
      .drop_duplicates()
      .sort_values("symbol")
      .reset_index(drop=True)
)

df.to_csv(OUT, index=False)

print(f"saved: {OUT}")
print(f"symbols: {len(df)}")
print(df.head())
print(df.tail())