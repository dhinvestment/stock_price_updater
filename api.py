import datetime
import json
import logging
import os
import tempfile
import time
import urllib.parse
from typing import Any, Dict, List, Optional

import requests
from requests.exceptions import RequestException

from stock_price_updater.config import ApiConfig
from pathlib import Path

class KoreaInvestApiClient:
    def __init__(self, config: ApiConfig) -> None:
        self.config = config
        self.access_token: Optional[str] = None
        self.token_expiry: Optional[datetime.datetime] = None
        self.token_cache_path = Path(__file__).resolve().parent / "token_cache.json"

    def _render_value(self, value: Any, args: dict[str, Any]) -> Any:
        if isinstance(value, str):
            return value.format(**args)
        if isinstance(value, dict):
            return {key: self._render_value(val, args) for key, val in value.items()}
        if isinstance(value, list):
            return [self._render_value(item, args) for item in value]
        return value

    def _extract_path(self, payload: Any, path: str) -> Any:
        if not path:
            return payload
        current = payload
        for segment in path.split("."):
            if isinstance(current, dict) and segment in current:
                current = current[segment]
            else:
                return None
        return current

    def _send_request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, Any],
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
        data_body: Optional[Any] = None,
    ) -> requests.Response:
        max_attempts = 4
        backoff = 1.0

        for attempt in range(1, max_attempts + 1):
            try:
                request_kwargs: dict[str, Any] = {
                    "headers": headers,
                    "timeout": 30,
                }
                if params is not None:
                    request_kwargs["params"] = params
                if json_body is not None:
                    request_kwargs["json"] = json_body
                elif data_body is not None:
                    request_kwargs["data"] = data_body

                response = requests.request(method, url, **request_kwargs)
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    if attempt == max_attempts:
                        response.raise_for_status()
                    logging.warning(
                        "Request to %s failed with status %s. Retrying in %.1f sec (attempt %d/%d).",
                        url,
                        response.status_code,
                        backoff,
                        attempt,
                        max_attempts,
                    )
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                response.raise_for_status()
                return response
            except RequestException as exc:
                if attempt == max_attempts:
                    raise
                logging.warning(
                    "Request exception for %s: %s. Retrying in %.1f sec (attempt %d/%d).",
                    url,
                    exc,
                    backoff,
                    attempt,
                    max_attempts,
                )
                time.sleep(backoff)
                backoff *= 2

        raise RuntimeError("Failed to send HTTP request.")

    def _normalize_record(self, record: dict[str, Any]) -> dict[str, Any]:
        mapping = self.config.field_mapping
        return {
            "trade_date": record.get(mapping.date_field),
            "trade_time": record.get(mapping.time_field),
            "open": record.get(mapping.open_field),
            "high": record.get(mapping.high_field),
            "low": record.get(mapping.low_field),
            "close": record.get(mapping.close_field),
            "volume": record.get(mapping.volume_field),
        }

    def _extract_records(self, response_json: Any) -> List[dict[str, Any]]:
        payload = self._extract_path(response_json, self.config.response_root)
        if payload is None:
            raise ValueError("Could not locate response root. Check KOREA_INVEST_API_RESPONSE_ROOT.")

        if isinstance(payload, dict):
            if self.config.response_records_field in payload:
                payload = payload[self.config.response_records_field]
            else:
                return [self._normalize_record(payload)]

        if isinstance(payload, list):
            return [self._normalize_record(item) for item in payload if isinstance(item, dict)]

        raise ValueError("Unexpected API response format: expected list or dict.")

    def _load_token_cache(self) -> bool:
        if not self.token_cache_path.exists():
            return False

        try:
            with self.token_cache_path.open("r", encoding="utf-8") as f:
                data = json.load(f)

            token = data.get("access_token")
            expiry_raw = data.get("token_expiry")

            if not token:
                return False

            if expiry_raw:
                expiry = datetime.datetime.fromisoformat(expiry_raw)
                if datetime.datetime.utcnow() >= expiry:
                    return False
                self.token_expiry = expiry
            else:
                self.token_expiry = None

            self.access_token = token
            logging.debug("Using cached access token from %s", self.token_cache_path)
            return True

        except Exception as exc:
            logging.warning("Failed to load token cache: %s", exc)
            return False

    def _save_token_cache(self) -> None:
        try:
            data = {
                "access_token": self.access_token,
                "token_expiry": self.token_expiry.isoformat() if self.token_expiry else None,
                "saved_at": datetime.datetime.utcnow().isoformat(),
            }

            # mkstemp 은 0600 으로 만든다. 새 파일로 바꿔 끼우므로 예전의 넓은 권한도 남지 않는다.
            fd, tmp = tempfile.mkstemp(
                prefix="token_cache.", suffix=".tmp", dir=str(self.token_cache_path.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.token_cache_path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)

            logging.info("Saved access token cache to %s", self.token_cache_path)

        except Exception as exc:
            logging.warning("Failed to save token cache: %s", exc)

    def _needs_authentication(self) -> bool:
        if not self.config.auth_url:
            return False
        if self.access_token is None:
            return True
        if self.token_expiry is None:
            return False
        return datetime.datetime.utcnow() >= self.token_expiry

    def _build_auth_args(self, args: dict[str, Any]) -> dict[str, Any]:
        auth_args = dict(args)
        for source in (self.config.headers, self.config.auth_headers):
            if isinstance(source, dict):
                for key, value in source.items():
                    if isinstance(value, str) and key not in auth_args:
                        auth_args[key] = value
        return auth_args

    def _authenticate(self, args: dict[str, Any]) -> None:
        if not self._needs_authentication():
            return

        if self._load_token_cache():
            return

        auth_args = self._build_auth_args(args)
        url = self.config.auth_url
        headers = self._render_value(self.config.auth_headers, auth_args)
        auth_body = self.config.auth_body_template
        if auth_body is None:
            auth_body = "grant_type=client_credentials&appkey={appkey}&appsecret={appsecret}"
        auth_body = self._render_value(auth_body, auth_args)

        request_kwargs: dict[str, Any] = {}
        if isinstance(auth_body, str):
            content_type = headers.get("content-type", "")
            if content_type.lower() == "application/x-www-form-urlencoded":
                form_data: dict[str, str] = {}
                for pair in auth_body.split("&"):
                    if "=" in pair:
                        key, value = pair.split("=", 1)
                        form_data[key] = value
                request_kwargs["data"] = form_data
            else:
                request_kwargs["data"] = auth_body
        elif isinstance(auth_body, dict):
            request_kwargs["json"] = auth_body

        logging.info("Authenticating with %s", url)
        response = self._send_request(
            self.config.auth_method,
            url,
            headers=headers,
            json_body=request_kwargs.get("json"),
            data_body=request_kwargs.get("data"),
        )

        payload = response.json()
        token = self._extract_path(payload, self.config.auth_response_token_field)
        if not token:
            raise ValueError("Failed to obtain auth token. Check KOREA_INVEST_API_AUTH_RESPONSE_TOKEN_FIELD.")

        self.access_token = token
        expires_in = self._extract_path(payload, self.config.auth_response_expires_field)
        if isinstance(expires_in, (int, float)):
            self.token_expiry = datetime.datetime.utcnow() + datetime.timedelta(seconds=int(expires_in) - 10)
        else:
            self.token_expiry = None

        self._save_token_cache()

    def _prepare_headers(self, args: dict[str, Any]) -> dict[str, Any]:
        headers = self._render_value(self.config.headers, args)
        if self.access_token:
            headers = dict(headers)
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers

    def fetch_minute_candles(
    self,
    code: str,
    interval: int,
    from_date: str,
    to_date: str,
    ) -> List[dict[str, Any]]:
        all_records: List[dict[str, Any]] = []
        seen_keys = set()

        start_date = datetime.datetime.strptime(from_date, "%Y%m%d").date()
        end_date = datetime.datetime.strptime(to_date, "%Y%m%d").date()

        current_date = end_date
        while current_date >= start_date:
            # 주말 제외: 월=0, 화=1, ..., 토=5, 일=6
            if current_date.weekday() >= 5:
                current_date -= datetime.timedelta(days=1)
                continue

            query_date = current_date.strftime("%Y%m%d")
            cursor_time = "153000"
            page = 1

            while cursor_time >= "090000":
                args = {
                    "code": code,
                    "interval": interval,
                    "from_date": from_date,
                    "to_date": to_date,
                    "query_date": query_date,
                    "to_time": cursor_time,
                }

                self._authenticate(args)

                url = self.config.url_template.format(**args)
                headers = self._prepare_headers(args)
                params = self._render_value(self.config.params, args)

                logging.debug(
                    "Fetching interval=%s code=%s query_date=%s cursor_time=%s page=%s url=%s",
                    interval,
                    code,
                    query_date,
                    cursor_time,
                    page,
                    url,
                )

                if self.config.method == "GET":
                    response = self._send_request(
                        self.config.method,
                        url,
                        headers=headers,
                        params=params,
                    )
                elif self.config.method == "POST":
                    response = self._send_request(
                        self.config.method,
                        url,
                        headers=headers,
                        params=params,
                        json_body=None,
                    )
                else:
                    raise ValueError(f"Unsupported HTTP method: {self.config.method}")

                records = self._extract_records(response.json())

                if not records:
                    break

                logging.debug(
                    "Fetched page rows=%d code=%s query_date=%s cursor_time=%s",
                    len(records),
                    code,
                    query_date,
                    cursor_time,
                )

                min_dt = None

                for record in records:
                    trade_date = str(record.get("trade_date", "")).strip()
                    trade_time = str(record.get("trade_time", "")).strip().zfill(6)

                    if not trade_date or not trade_time:
                        continue

                    # 일별분봉 API에서는 요청한 날짜만 저장
                    if trade_date != query_date:
                        continue

                    try:
                        dt = datetime.datetime.strptime(
                            trade_date + trade_time,
                            "%Y%m%d%H%M%S",
                        )
                    except ValueError:
                        continue

                    key = (code, trade_date, trade_time)
                    if key in seen_keys:
                        continue

                    seen_keys.add(key)
                    all_records.append(record)

                    if min_dt is None or dt < min_dt:
                        min_dt = dt

                if min_dt is None:
                    break

                next_dt = min_dt - datetime.timedelta(seconds=1)
                cursor_time = next_dt.strftime("%H%M%S")
                page += 1

                if cursor_time < "090000":
                    break

                if page > 30:
                    logging.warning(
                        "Stopping pagination by page limit code=%s query_date=%s",
                        code,
                        query_date,
                    )
                    break

                time.sleep(0.05)

            current_date -= datetime.timedelta(days=1)

        logging.debug(
            "Fetched total rows=%d for code=%s from=%s to=%s",
            len(all_records),
            code,
            from_date,
            to_date,
        )

        return all_records