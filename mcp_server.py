from __future__ import annotations

from datetime import date, datetime
import hmac
import os
from pathlib import Path
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken, TokenVerifier

from cx_schedule.client import CHINA_TZ, parse_strict_date, validate_week_number
from cx_schedule.config import ScheduleConfig, load_config
from cx_schedule.service import query_schedule_stateless


class BearerTokenVerifier(TokenVerifier):
    def __init__(self, expected_token: str) -> None:
        super().__init__()
        try:
            self._expected_bytes = expected_token.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("Configured CX_API_KEY / api_key must be valid ASCII.") from exc

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            provided_bytes = token.encode("ascii")
        except UnicodeEncodeError:
            return None
        if hmac.compare_digest(provided_bytes, self._expected_bytes):
            return AccessToken(token=token, client_id="cx-schedule", scopes=["schedule:read"])
        return None


def _first_nonempty(*values: str | None) -> str:
    for value in values:
        if value is not None:
            cleaned = value.strip()
            if cleaned:
                return cleaned
    return ""


def _read_optional_config() -> ScheduleConfig:
    config_path = Path(os.getenv("CX_CONFIG_PATH") or (ROOT_DIR / "config.json"))
    if not config_path.exists():
        return ScheduleConfig()
    try:
        return load_config(config_path)
    except Exception:
        return ScheduleConfig()


def _runtime_settings() -> tuple[str, str, str]:
    env_share = _first_nonempty(os.getenv("CX_SHARE_URL"))
    env_start = _first_nonempty(os.getenv("CX_START_DATE"))
    env_key = _first_nonempty(os.getenv("CX_API_KEY"), os.getenv("CX_BEARER_TOKEN"))
    cfg = _read_optional_config() if not (env_share and env_start and env_key) else ScheduleConfig()
    cfg_url = cfg.source if cfg.source.startswith(("http://", "https://")) else ""
    share_url = _first_nonempty(env_share, cfg_url)
    start_date = _first_nonempty(env_start, cfg.start_date)
    api_key = _first_nonempty(env_key, cfg.api_key)
    return share_url, start_date, api_key


_, _, _STARTUP_API_KEY = _runtime_settings()
mcp = FastMCP(
    "cx-schedule",
    auth=BearerTokenVerifier(_STARTUP_API_KEY) if _STARTUP_API_KEY else None,
)
app = mcp.http_app(stateless_http=True)


def _run_query(*, week: int | None = None, target_date: date | None = None) -> dict[str, Any]:
    validate_week_number(week)
    share_url, start_date, _ = _runtime_settings()
    if not share_url:
        raise RuntimeError("Missing CX_SHARE_URL environment variable (or URL in config.json).")
    return query_schedule_stateless(share_url, week=week, target_date=target_date, start_date_hint=start_date)


@mcp.tool
def get_today_schedule() -> dict[str, Any]:
    """Return today's classes in Asia/Shanghai time."""
    return _run_query(target_date=datetime.now(tz=CHINA_TZ).date())


@mcp.tool
def get_date_schedule(target_date: str) -> dict[str, Any]:
    """Return classes for a specific date formatted as YYYY-MM-DD."""
    return _run_query(target_date=parse_strict_date(target_date))


@mcp.tool
def get_week_schedule(week: int | None = None) -> dict[str, Any]:
    """Return classes for a specific week number, or the current week if omitted."""
    return _run_query(week=week)


if __name__ == "__main__":
    mcp.run()
