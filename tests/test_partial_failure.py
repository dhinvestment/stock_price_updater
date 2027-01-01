"""종목 일부 실패 · 이미 최신 · 토큰 캐시 권한 (네트워크 없음, 임시 폴더).

실행: python -m unittest discover -s tests
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if "stock_price_updater" not in sys.modules:      # 저장소 폴더 자체가 패키지다
    spec = importlib.util.spec_from_file_location(
        "stock_price_updater", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    sys.modules["stock_price_updater"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["stock_price_updater"])

from stock_price_updater import api, cli, updater  # noqa: E402
from stock_price_updater.config import ApiConfig  # noqa: E402
from stock_price_updater.database import get_latest_trade_date_fast, save_latest_trade_date  # noqa: E402

TODAY = datetime.date.today().strftime("%Y%m%d")


class FakeClient:
    failing: set[str] = set()
    calls: list[str] = []

    def __init__(self, config) -> None:
        pass

    def _authenticate(self, args) -> None:
        pass

    def fetch_minute_candles(self, code, interval, from_date, to_date):
        FakeClient.calls.append(code)
        if code in FakeClient.failing:
            raise RuntimeError("HTTP 500")
        return [{"trade_date": to_date, "trade_time": "090100", "open": "1", "high": "1",
                 "low": "1", "close": "1", "volume": "1"}]


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "codes.csv").write_text("code\n000001\n000002\n", encoding="utf-8")
        self.db = str(self.dir / "one.parquet")
        save_latest_trade_date(self.db, "20200101")
        FakeClient.failing, FakeClient.calls = set(), []
        for patcher in (mock.patch.object(updater, "KoreaInvestApiClient", FakeClient),
                        mock.patch.dict(os.environ, {"KOREA_INVEST_API_URL_TEMPLATE": "http://x.invalid"}),
                        mock.patch.object(cli, "setup_logging", lambda: None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *extra: str) -> int:
        argv = ["x", "--code-list", str(self.dir / "codes.csv"), "--env-file", str(self.dir / "none"),
                "--interval", "1", "--db-path-1min", self.db, *extra]
        with mock.patch.object(sys, "argv", argv):
            return cli.main()

    def saved_files(self) -> list[str]:
        return sorted(p.name for p in (self.dir / "one_append").glob("*.parquet"))

    def test_partial_failure_keeps_state_and_returns_nonzero(self):
        FakeClient.failing = {"000002"}
        with self.assertLogs(level="ERROR") as log:
            self.assertEqual(self.run_cli(), 1)
        self.assertIn("000002", "\n".join(log.output))
        self.assertEqual(get_latest_trade_date_fast(self.db), "20200101")
        self.assertEqual(self.saved_files(), [f"append_{TODAY}.parquet"])    # 받은 것은 저장

        FakeClient.failing = set()
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(get_latest_trade_date_fast(self.db), TODAY)

    def test_already_up_to_date_is_not_an_error(self):
        save_latest_trade_date(self.db, TODAY)
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(FakeClient.calls, [])

    def test_reversed_range_given_by_hand_is_still_an_error(self):
        with self.assertRaises(ValueError):
            self.run_cli("--start-date", "20200105", "--end-date", "20200101")


class TokenCacheTest(unittest.TestCase):
    def test_cache_is_replaced_without_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = api.KoreaInvestApiClient(ApiConfig(url_template="http://x.invalid"))
            client.token_cache_path = Path(tmp) / "token_cache.json"
            client.token_cache_path.write_text("{}", encoding="utf-8")
            os.chmod(client.token_cache_path, 0o644)
            client.access_token = "fake"
            client._save_token_cache()
            saved = json.loads(client.token_cache_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["access_token"], "fake")
            self.assertEqual(os.listdir(tmp), ["token_cache.json"])
            if os.name == "posix":      # Windows 는 권한 비트가 없다
                self.assertEqual(stat.S_IMODE(client.token_cache_path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
