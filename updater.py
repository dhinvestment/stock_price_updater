import datetime
import logging
from typing import Iterable, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from stock_price_updater.api import KoreaInvestApiClient
from stock_price_updater.config import AppConfig
from stock_price_updater.loader import load_codes
from stock_price_updater.database import (
    append_parquet,
    get_latest_trade_date_fast,
    save_latest_trade_date,
)

class StockPriceUpdater:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.api_client = KoreaInvestApiClient(config.api_config)

    def _normalize_from_date(self, path: str) -> str:
        """Determine the next date to fetch for the given parquet path.

        Each interval file is treated separately: the latest saved date is read
        from the specified parquet file, and the next missing date is returned.
        """
        if self.config.start_date:
            return self.config.start_date

        latest_date = get_latest_trade_date_fast(path)
        if latest_date:
            last_date = datetime.datetime.strptime(latest_date, "%Y%m%d").date()
            next_date = last_date + datetime.timedelta(days=1)
            return next_date.strftime("%Y%m%d")

        return (
            datetime.date.today() - datetime.timedelta(days=self.config.default_days - 1)
        ).strftime("%Y%m%d")

    def update(self) -> dict[int, list[str]]:
        """간격별로 업데이트하고, 실패한 종목이 있는 간격만 {간격: 종목 목록} 으로 돌려준다."""
        codes = load_codes(self.config.code_list_path)
        failures: dict[int, list[str]] = {}
        for interval in self.config.intervals:
            path = self.config.db_path_for_interval(interval)
            failed = self._update_interval(codes, interval, path)
            if failed:
                failures[interval] = failed
        return failures

    def _update_interval(
        self,
        codes: Iterable[str],
        interval: int,
        path: str,
    ) -> list[str]:
        from_date = self._normalize_from_date(path)
        to_date = (
            self.config.end_date
            if self.config.end_date
            else datetime.date.today().strftime("%Y%m%d")
        )

        if from_date > to_date:
            if self.config.start_date:      # 직접 준 날짜 범위가 거꾸로인 것은 잘못된 입력
                raise ValueError(
                    f"Invalid date range: from_date={from_date}, to_date={to_date}"
                )
            logging.info(
                "Interval=%s already up to date for %s. 최신 데이터가 있습니다.",
                interval,
                path,
            )
            return []

        code_list = list(codes)

        logging.info(
            "Updating interval=%s file=%s for %d codes from=%s to=%s",
            interval,
            path,
            len(code_list),
            from_date,
            to_date,
        )

        # 병렬 요청 전에 토큰을 1회 선발급/캐시 로드
        if code_list:
            self.api_client._authenticate(
                {
                    "code": code_list[0],
                    "interval": interval,
                    "from_date": from_date,
                    "to_date": to_date,
                    "query_date": to_date,
                    "to_time": "153000",
                }
            )        

        def fetch_one(code: str) -> Optional[list[dict]]:
            """실패하면 None — 데이터가 없는 것([])과 구분한다."""
            try:
                logging.debug(
                    "Fetching code=%s interval=%s from=%s to=%s",
                    code,
                    interval,
                    from_date,
                    to_date,
                )

                client = KoreaInvestApiClient(self.config.api_config)
                records = client.fetch_minute_candles(code, interval, from_date, to_date)

                for record in records:
                    record["code"] = code

                logging.info("Fetched %d rows for code=%s", len(records), code)
                return records

            except Exception:
                logging.exception("Failed to fetch code=%s interval=%s", code, interval)
                return None

        all_records = []
        failed: list[str] = []
        max_workers = 6

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(fetch_one, code): code
                for code in code_list
            }

            completed = 0

            for future in as_completed(futures):
                code = futures[future]
                records = future.result()
                if records is None:
                    failed.append(code)
                    records = []
                all_records.extend(records)

                completed += 1
                logging.info(
                    "Progress interval=%s %d/%d code=%s rows=%d total_rows=%d",
                    interval,
                    completed,
                    len(code_list),
                    code,
                    len(records),
                    len(all_records),
                )

        inserted = append_parquet(path, all_records, dry_run=self.config.dry_run)
        logging.info("Appended %d records to %s", inserted, path)

        if failed:
            # 받은 것은 저장했지만 상태 날짜는 그대로 둔다 — 다음 실행이 같은 날짜부터 다시 받는다.
            logging.error(
                "Interval=%s %d/%d codes failed (from=%s to=%s), state not advanced: %s",
                interval,
                len(failed),
                len(code_list),
                from_date,
                to_date,
                ",".join(sorted(failed)),
            )
        elif inserted > 0 and not self.config.dry_run:
            save_latest_trade_date(path, to_date)
        return sorted(failed)
