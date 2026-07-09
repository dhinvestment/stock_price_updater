#!/bin/bash

set -e

cd /home/kwak/stock_price_updater

STATE_FILE="/mnt/backup_data/stock_price_korea_1580_1min.parquet.state.json"
DB_PATH="/mnt/backup_data/stock_price_korea_1580_1min.parquet"

LATEST=$(python3 - << END
import json
with open("$STATE_FILE", "r") as f:
    print(json.load(f)["latest_trade_date"])
END
)

START_DATE=$(date -d "${LATEST} +1 day" +%Y%m%d)
END_DATE=$(date -d "yesterday" +%Y%m%d)

echo "latest=$LATEST start=$START_DATE end=$END_DATE"

if [ "$START_DATE" -gt "$END_DATE" ]; then
    echo "Already up to date"
    exit 0
fi

CUR="$START_DATE"

while [ "$CUR" -le "$END_DATE" ]; do

    WEEKDAY=$(date -d "$CUR" +%u)

    if [ "$WEEKDAY" -le 5 ]; then

        echo "Updating $CUR"

        PYTHONPATH=/home/kwak python3 -m stock_price_updater \
          --code-list code_list.csv \
          --env-file .env \
          --interval 1 \
          --start-date "$CUR" \
          --end-date "$CUR" \
          --db-path-1min "$DB_PATH"

    else
        echo "Skip weekend $CUR"
    fi

    CUR=$(date -d "${CUR} +1 day" +%Y%m%d)

done

python3 make_5min.py

echo "Done"
