from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from typing import Any


@dataclass
class ScheduleConfig:
    start_date: str = ""
    source: str = ""
    last_query_time: str = ""
    api_key: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "start_date": self.start_date,
            "source": self.source,
            "last_query_time": self.last_query_time,
            "api_key": self.api_key,
        }

    def to_safe_dict(self) -> dict[str, Any]:
        source_kind = "url" if self.source.startswith(("http://", "https://")) else ("qrcode" if self.source else "")
        return {
            "start_date": self.start_date,
            "source_type": source_kind,
            "last_query_time": self.last_query_time,
            "api_key_configured": bool(self.api_key),
        }


def load_config(config_path: Path) -> ScheduleConfig:
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    raw_data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"Config file must contain a JSON object: {config_path}")
    return ScheduleConfig(
        start_date=str(raw_data.get("start_date") or "").strip(),
        source=str(raw_data.get("source") or "").strip(),
        last_query_time=str(raw_data.get("last_query_time") or "").strip(),
        api_key=str(raw_data.get("api_key") or "").strip(),
    )


def save_config(config_path: Path, config: ScheduleConfig) -> None:
    content = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
    parent = config_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".cx_config_", suffix=".tmp", dir=str(parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, config_path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
