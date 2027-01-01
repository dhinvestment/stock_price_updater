import argparse
import datetime
import logging
import time
from pathlib import Path

from dotenv import load_dotenv

from stock_price_updater.config import AppConfig, ApiConfig
from stock_price_updater.updater import StockPriceUpdater

# DEFAULT_DB_1MIN = "/mnt/data/db/kor_data_storage/stock_price_korea_1580_1min.parquet"
# DEFAULT_DB_5MIN = "/mnt/data/db/kor_data_storage/stock_price_korea_1580_5min.parquet"
DEFAULT_DB_1MIN = r"C:\Users\2026\Desktop\workspace\db\backup\v8_market_cache_1min.parquet"
DEFAULT_DB_5MIN = r"C:\Users\2026\Desktop\workspace\db\backup\v8_market_cache_5min.parquet"
DEFAULT_CODE_LIST = "code_list.csv"


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="한국 증시 1분봉/5분봉 데이터를 Parquet 파일에 업데이트하는 도구"
    )
    parser.add_argument(
        "--code-list",
        default=DEFAULT_CODE_LIST,
        help="종목 코드 목록 CSV 파일 경로. `code` 컬럼 또는 단일 열 형식을 지원합니다.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        nargs="+",
        choices=[1, 5],
        default=[1, 5],
        help="업데이트할 분봉 간격. 1분봉, 5분봉 또는 둘 다 지정할 수 있습니다.",
    )
    parser.add_argument(
        "--db-path-1min",
        default=DEFAULT_DB_1MIN,
        help=f"1분봉 DB 경로 (기본: {DEFAULT_DB_1MIN})",
    )
    parser.add_argument(
        "--db-path-5min",
        default=DEFAULT_DB_5MIN,
        help=f"5분봉 DB 경로 (기본: {DEFAULT_DB_5MIN})",
    )
    parser.add_argument(
        "--env-file",
        default=".env",
        help="로드할 .env 파일 경로. 기본값은 .env입니다.",
    )
    parser.add_argument(
        "--start-date",
        help="기존 데이터가 없을 때 가져올 시작 날짜. YYYYMMDD 형식.",
    )
    parser.add_argument(
        "--end-date",
        help="기존 데이터가 없을 때 가져올 종료 날짜. YYYYMMDD 형식.",
    )
    parser.add_argument(
        "--default-days",
        type=int,
        default=7,
        help="기존 데이터가 없을 때 기본으로 가져올 과거 일 수.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB를 실제로 수정하지 않고 작업 흐름만 확인합니다.",
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="평일 20시마다 자동으로 업데이트합니다. 스크립트를 계속 실행해야 합니다.",
    )
    return parser.parse_args()


def _next_weekday_20pm(now: datetime.datetime) -> datetime.datetime:
    target = now.replace(hour=20, minute=0, second=0, microsecond=0)
    if now.weekday() < 5 and now < target:
        return target

    next_day = now + datetime.timedelta(days=1)
    while next_day.weekday() >= 5:
        next_day += datetime.timedelta(days=1)
    return next_day.replace(hour=20, minute=0, second=0, microsecond=0)


def main() -> int:
    setup_logging()
    args = parse_args()

    env_path = Path(args.env_file)
    if env_path.exists():
        logging.info("Loading environment variables from %s", env_path)
        load_dotenv(env_path)
    else:
        logging.warning("Environment file %s not found. Using current environment.", env_path)

    api_config = ApiConfig.from_env()
    app_config = AppConfig(
        code_list_path=args.code_list,
        env_file=args.env_file,
        intervals=args.interval,
        start_date=args.start_date,
        end_date=args.end_date,
        default_days=args.default_days,
        dry_run=args.dry_run,
        db_path_1min=args.db_path_1min,
        db_path_5min=args.db_path_5min,
        api_config=api_config,
    )

    updater = StockPriceUpdater(app_config)
    if args.schedule:
        logging.info("Running in schedule mode: 평일 20시에 자동 업데이트")
        while True:
            now = datetime.datetime.now()
            next_run = _next_weekday_20pm(now)
            wait_seconds = (next_run - now).total_seconds()
            logging.info("다음 업데이트 예정: %s (대기 %s초)", next_run, int(wait_seconds))
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            updater.update()     # 실패는 updater 가 로그로 남기고, 다음 주기가 다시 받는다
    elif updater.update():
        return 1                 # 종목 일부 실패 — run_daily_update.sh 가 set -e 로 여기서 멈춘다

    return 0
