import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


def _load_json_env(name: str, default: str = "{}") -> Dict[str, Any]:
    raw = os.getenv(name, default)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {name}: {exc}") from exc


@dataclass
class ApiFieldMapping:
    date_field: str = "date"
    time_field: str = "time"
    open_field: str = "open"
    high_field: str = "high"
    low_field: str = "low"
    close_field: str = "close"
    volume_field: str = "volume"


@dataclass
class ApiConfig:
    url_template: str
    method: str = "GET"
    headers: Dict[str, Any] = field(default_factory=dict)
    params: Dict[str, Any] = field(default_factory=dict)
    body_template: Optional[str] = None
    auth_url: Optional[str] = None
    auth_method: str = "POST"
    auth_headers: Dict[str, Any] = field(default_factory=dict)
    auth_body_template: Optional[str] = None
    auth_response_token_field: str = "access_token"
    auth_response_expires_field: str = "expires_in"
    response_root: str = ""
    response_records_field: str = "data"
    field_mapping: ApiFieldMapping = field(default_factory=ApiFieldMapping)

    @classmethod
    def from_env(cls) -> "ApiConfig":
        url_template = os.getenv("KOREA_INVEST_API_URL_TEMPLATE")
        if not url_template:
            raise RuntimeError("Missing environment variable: KOREA_INVEST_API_URL_TEMPLATE")

        method = os.getenv("KOREA_INVEST_API_METHOD", "GET").upper()
        headers = _load_json_env("KOREA_INVEST_API_HEADERS_JSON", "{}")
        params = _load_json_env("KOREA_INVEST_API_PARAMS_JSON", "{}")
        body_template = os.getenv("KOREA_INVEST_API_BODY_TEMPLATE", "") or None

        auth_url = os.getenv("KOREA_INVEST_API_AUTH_URL", "") or None
        auth_method = os.getenv("KOREA_INVEST_API_AUTH_METHOD", "POST").upper()
        auth_headers = _load_json_env("KOREA_INVEST_API_AUTH_HEADERS_JSON", "{}")
        auth_body_template = os.getenv("KOREA_INVEST_API_AUTH_BODY_TEMPLATE", "") or None
        auth_response_token_field = os.getenv("KOREA_INVEST_API_AUTH_RESPONSE_TOKEN_FIELD", "access_token")
        auth_response_expires_field = os.getenv("KOREA_INVEST_API_AUTH_RESPONSE_EXPIRES_FIELD", "expires_in")

        field_mapping = ApiFieldMapping(
            date_field=os.getenv("KOREA_INVEST_API_DATE_FIELD", "date"),
            time_field=os.getenv("KOREA_INVEST_API_TIME_FIELD", "time"),
            open_field=os.getenv("KOREA_INVEST_API_OPEN_FIELD", "open"),
            high_field=os.getenv("KOREA_INVEST_API_HIGH_FIELD", "high"),
            low_field=os.getenv("KOREA_INVEST_API_LOW_FIELD", "low"),
            close_field=os.getenv("KOREA_INVEST_API_CLOSE_FIELD", "close"),
            volume_field=os.getenv("KOREA_INVEST_API_VOLUME_FIELD", "volume"),
        )

        return cls(
            url_template=url_template,
            method=method,
            headers=headers,
            params=params,
            body_template=body_template,
            auth_url=auth_url,
            auth_method=auth_method,
            auth_headers=auth_headers,
            auth_body_template=auth_body_template,
            auth_response_token_field=auth_response_token_field,
            auth_response_expires_field=auth_response_expires_field,
            response_root=os.getenv("KOREA_INVEST_API_RESPONSE_ROOT", ""),
            response_records_field=os.getenv("KOREA_INVEST_API_RESPONSE_RECORDS_FIELD", "data"),
            field_mapping=field_mapping,
        )


@dataclass
class AppConfig:
    code_list_path: str
    env_file: str
    intervals: list[int]
    start_date: Optional[str]
    end_date: Optional[str]
    default_days: int
    dry_run: bool
    db_path_1min: str
    db_path_5min: str
    api_config: ApiConfig

    def db_path_for_interval(self, interval: int) -> str:
        if interval == 1:
            return self.db_path_1min
        if interval == 5:
            return self.db_path_5min
        raise ValueError(f"Unsupported interval: {interval}")

    def table_name(self, interval: int) -> str:
        return f"ohlcv_{interval}min"
