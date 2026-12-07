from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from cx_schedule.client import (
    CHINA_TZ,
    WEEKDAY_NAMES,
    extract_start_date_from_metadata,
    extract_week1_start_date,
    fetch_week_raw,
    parse_strict_date,
    parse_week_schedule,
    validate_week_number,
)
from cx_schedule.config import ScheduleConfig, load_config, save_config
from cx_schedule.qrcode_parser import ResolvedSource, parse_share_url, resolve_source

_STATELESS_METADATA_CACHE: dict[tuple[str, str], tuple[str, int]] = {}


def _now_iso() -> str:
    return datetime.now(tz=CHINA_TZ).isoformat(timespec="seconds")


def _validate_optional_start_date(start_date_str: str) -> str:
    cleaned = start_date_str.strip()
    if not cleaned:
        return ""
    return parse_strict_date(cleaned).isoformat()


def _resolve_authoritative_start_date(
    upstream_payload: dict[str, Any] | None,
    configured_start_date: str,
) -> str:
    upstream = extract_start_date_from_metadata(upstream_payload) if upstream_payload else ""
    return upstream or configured_start_date


def _ensure_start_date_from_week1(
    config: ScheduleConfig,
    resolved: ResolvedSource,
    existing_week1_payload: dict[str, Any] | None = None,
    timeout: float = 20.0,
) -> bool:
    if config.start_date:
        return False
    week1_payload = (
        existing_week1_payload
        if existing_week1_payload is not None
        else fetch_week_raw(resolved.api_url, resolved.curriculum_uuid, week=1, timeout=timeout)
    )
    config.start_date = extract_week1_start_date(week1_payload)
    return True


def _query_by_date_core(
    api_url: str,
    curriculum_uuid: str,
    target_date: date,
    configured_start_date: str,
    known_max_week: int | None,
    cached_default_payload: dict[str, Any] | None,
    cached_week1_payload: dict[str, Any] | None,
    merge_consecutive: bool,
    timeout: float,
) -> tuple[dict[str, Any], str, int]:
    default_payload = cached_default_payload
    week1_payload = cached_week1_payload
    start_date_str = configured_start_date
    max_week = known_max_week

    if default_payload is not None:
        max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or max_week or 20)
        upstream_start = extract_start_date_from_metadata(default_payload)
        if upstream_start:
            start_date_str = upstream_start

    if not start_date_str:
        if default_payload is None:
            default_payload = fetch_week_raw(api_url, curriculum_uuid, week=None, timeout=timeout)
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
        start_date_str = extract_start_date_from_metadata(default_payload)
        if not start_date_str:
            if week1_payload is None:
                week1_payload = fetch_week_raw(api_url, curriculum_uuid, week=1, timeout=timeout)
            start_date_str = extract_week1_start_date(week1_payload)
            max_week = int(week1_payload["data"]["curriculum"].get("maxWeek") or max_week or 20)

    semester_start = date.fromisoformat(start_date_str)
    computed_week = ((target_date - semester_start).days // 7) + 1

    if computed_week < 1:
        base_payload = default_payload or week1_payload or fetch_week_raw(
            api_url, curriculum_uuid, week=None, timeout=timeout
        )
        max_week = int(base_payload["data"]["curriculum"].get("maxWeek") or max_week or 20)
        parsed = parse_week_schedule(
            base_payload,
            requested_week=computed_week,
            merge_consecutive=merge_consecutive,
            fallback_start_date=start_date_str,
            empty_lessons=True,
        )
        parsed["note"] = (
            f"Target date {target_date.isoformat()} is before semester start date {start_date_str}."
        )
    else:
        if max_week is None:
            default_payload = default_payload or fetch_week_raw(
                api_url, curriculum_uuid, week=None, timeout=timeout
            )
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
            authoritative_start = _resolve_authoritative_start_date(default_payload, start_date_str)
            if authoritative_start != start_date_str:
                start_date_str = authoritative_start
                semester_start = date.fromisoformat(start_date_str)
                computed_week = ((target_date - semester_start).days // 7) + 1

        if computed_week < 1:
            base_payload = default_payload or fetch_week_raw(
                api_url, curriculum_uuid, week=None, timeout=timeout
            )
            parsed = parse_week_schedule(
                base_payload,
                requested_week=computed_week,
                merge_consecutive=merge_consecutive,
                fallback_start_date=start_date_str,
                empty_lessons=True,
            )
            parsed["note"] = (
                f"Target date {target_date.isoformat()} is before semester start date {start_date_str}."
            )
        elif computed_week > max_week:
            base_payload = default_payload or week1_payload or fetch_week_raw(
                api_url, curriculum_uuid, week=None, timeout=timeout
            )
            parsed = parse_week_schedule(
                base_payload,
                requested_week=computed_week,
                merge_consecutive=merge_consecutive,
                fallback_start_date=start_date_str,
                empty_lessons=True,
            )
            parsed["note"] = (
                f"Target date {target_date.isoformat()} falls in week {computed_week}, "
                f"which exceeds max_week ({max_week})."
            )
        else:
            if computed_week == 1 and week1_payload is not None:
                raw_payload = week1_payload
            elif (
                default_payload is not None
                and int(default_payload["data"]["curriculum"].get("currentWeek") or 0)
                == computed_week
            ):
                raw_payload = default_payload
            else:
                raw_payload = fetch_week_raw(
                    api_url, curriculum_uuid, week=computed_week, timeout=timeout
                )
            max_week = int(raw_payload["data"]["curriculum"].get("maxWeek") or max_week)
            authoritative_start = _resolve_authoritative_start_date(raw_payload, start_date_str)
            if authoritative_start != start_date_str:
                start_date_str = authoritative_start
                recomputed_week = ((target_date - date.fromisoformat(start_date_str)).days // 7) + 1
                if recomputed_week != computed_week:
                    return _query_by_date_core(
                        api_url=api_url,
                        curriculum_uuid=curriculum_uuid,
                        target_date=target_date,
                        configured_start_date=start_date_str,
                        known_max_week=max_week,
                        cached_default_payload=default_payload,
                        cached_week1_payload=week1_payload,
                        merge_consecutive=merge_consecutive,
                        timeout=timeout,
                    )
            parsed = parse_week_schedule(
                raw_payload,
                requested_week=computed_week,
                merge_consecutive=merge_consecutive,
                fallback_start_date=start_date_str,
            )
            target_iso = target_date.isoformat()
            filtered = [item for item in parsed["lessons"] if item["date"] == target_iso]
            parsed["lessons"] = filtered
            parsed["lesson_count"] = len(filtered)

    parsed["query_mode"] = "date"
    parsed["target_date"] = target_date.isoformat()
    parsed["target_weekday"] = WEEKDAY_NAMES.get(target_date.isoweekday(), "")
    return parsed, start_date_str, max_week


def query_schedule(
    config_path: Path,
    week: int | None = None,
    target_date: date | None = None,
    merge_consecutive: bool = True,
    timeout: float = 20.0,
) -> dict[str, Any]:
    if target_date is not None and week is not None:
        raise ValueError("Cannot specify both 'week' and 'target_date' at the same time.")
    validate_week_number(week)

    config = load_config(config_path)
    config.start_date = _validate_optional_start_date(config.start_date)
    resolved = resolve_source(config.source, config_path.parent)

    auto_filled_start_date = False

    if target_date is not None:
        cached_default_payload: dict[str, Any] | None = None
        cached_week1_payload: dict[str, Any] | None = None

        if not config.start_date:
            cached_default_payload = fetch_week_raw(
                resolved.api_url,
                resolved.curriculum_uuid,
                week=None,
                timeout=timeout,
            )
            cached_week1_payload = fetch_week_raw(
                resolved.api_url,
                resolved.curriculum_uuid,
                week=1,
                timeout=timeout,
            )
            config.start_date = extract_week1_start_date(cached_week1_payload)
            auto_filled_start_date = True

        parsed, resolved_start_date, _ = _query_by_date_core(
            api_url=resolved.api_url,
            curriculum_uuid=resolved.curriculum_uuid,
            target_date=target_date,
            configured_start_date=config.start_date,
            known_max_week=None,
            cached_default_payload=cached_default_payload,
            cached_week1_payload=cached_week1_payload,
            merge_consecutive=merge_consecutive,
            timeout=timeout,
        )
        if resolved_start_date:
            config.start_date = resolved_start_date
    else:
        if week is not None:
            default_payload = fetch_week_raw(
                resolved.api_url,
                resolved.curriculum_uuid,
                week=None,
                timeout=timeout,
            )
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
            if week > max_week:
                raise ValueError(f"Requested week {week} exceeds semester max_week ({max_week}).")
            current_week = int(default_payload["data"]["curriculum"].get("currentWeek") or 0)
            raw_payload = (
                default_payload
                if current_week == week
                else fetch_week_raw(
                    resolved.api_url,
                    resolved.curriculum_uuid,
                    week=week,
                    timeout=timeout,
                )
            )
        else:
            raw_payload = fetch_week_raw(
                resolved.api_url,
                resolved.curriculum_uuid,
                week=None,
                timeout=timeout,
            )
        if not config.start_date:
            existing_week1 = raw_payload if week == 1 else None
            auto_filled_start_date = _ensure_start_date_from_week1(
                config,
                resolved,
                existing_week1_payload=existing_week1,
                timeout=timeout,
            )
        parsed = parse_week_schedule(
            raw_payload,
            requested_week=week,
            merge_consecutive=merge_consecutive,
            fallback_start_date=config.start_date,
        )
        parsed["query_mode"] = "week" if week is not None else "current_week"

    config.last_query_time = _now_iso()
    save_config(config_path, config)

    parsed["source_type"] = resolved.source_type
    parsed["config"] = config.to_safe_dict()
    parsed["start_date_auto_filled"] = auto_filled_start_date
    return parsed


def query_schedule_stateless(
    share_url: str,
    week: int | None = None,
    target_date: date | None = None,
    start_date_hint: str = "",
    merge_consecutive: bool = True,
    timeout: float = 20.0,
) -> dict[str, Any]:
    if target_date is not None and week is not None:
        raise ValueError("Cannot specify both 'week' and 'target_date' at the same time.")
    validate_week_number(week)
    validated_hint = _validate_optional_start_date(start_date_hint)

    api_url, curriculum_uuid = parse_share_url(share_url)
    cache_key = (api_url, curriculum_uuid)
    cached_entry = _STATELESS_METADATA_CACHE.get(cache_key)
    cached_start_date = validated_hint or (cached_entry[0] if cached_entry else "")
    known_max_week = cached_entry[1] if cached_entry else None

    if target_date is not None:
        parsed, resolved_start_date, resolved_max_week = _query_by_date_core(
            api_url=api_url,
            curriculum_uuid=curriculum_uuid,
            target_date=target_date,
            configured_start_date=cached_start_date,
            known_max_week=known_max_week,
            cached_default_payload=None,
            cached_week1_payload=None,
            merge_consecutive=merge_consecutive,
            timeout=timeout,
        )
        if resolved_start_date:
            _STATELESS_METADATA_CACHE[cache_key] = (resolved_start_date, resolved_max_week)
    else:
        if week is not None:
            default_payload = fetch_week_raw(api_url, curriculum_uuid, week=None, timeout=timeout)
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
            if week > max_week:
                raise ValueError(f"Requested week {week} exceeds semester max_week ({max_week}).")
            current_week = int(default_payload["data"]["curriculum"].get("currentWeek") or 0)
            raw_payload = (
                default_payload
                if current_week == week
                else fetch_week_raw(api_url, curriculum_uuid, week=week, timeout=timeout)
            )
        else:
            raw_payload = fetch_week_raw(api_url, curriculum_uuid, week=None, timeout=timeout)

        resolved_start_date = extract_start_date_from_metadata(raw_payload) or cached_start_date
        if not resolved_start_date:
            week1_payload = (
                raw_payload
                if week == 1
                else fetch_week_raw(api_url, curriculum_uuid, week=1, timeout=timeout)
            )
            resolved_start_date = extract_week1_start_date(week1_payload)

        parsed = parse_week_schedule(
            raw_payload,
            requested_week=week,
            merge_consecutive=merge_consecutive,
            fallback_start_date=resolved_start_date,
        )
        if parsed["first_week_date"]:
            _STATELESS_METADATA_CACHE[cache_key] = (parsed["first_week_date"], parsed["max_week"])
        parsed["query_mode"] = "week" if week is not None else "current_week"

    return parsed
