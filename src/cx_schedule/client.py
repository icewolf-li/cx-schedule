from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Any

import httpx

CHINA_TZ = timezone(timedelta(hours=8))
STRICT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEKDAY_NAMES = {
    1: "周一",
    2: "周二",
    3: "周三",
    4: "周四",
    5: "周五",
    6: "周六",
    7: "周日",
}
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


def parse_strict_date(date_str: str) -> date:
    cleaned = date_str.strip()
    if not STRICT_DATE_RE.match(cleaned):
        raise ValueError(f"Invalid date format '{date_str}'; expected YYYY-MM-DD.")
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date '{date_str}'; expected YYYY-MM-DD.") from exc


def validate_week_number(week: int | None) -> int | None:
    if week is None:
        return None
    if isinstance(week, bool) or not isinstance(week, int) or week < 1:
        raise ValueError(f"Invalid week number '{week}'; expected an integer >= 1.")
    return week


def fetch_week_raw(
    api_url: str,
    curriculum_uuid: str,
    week: int | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    validate_week_number(week)
    params: dict[str, Any] = {"curriculumUuid": curriculum_uuid}
    if week is not None:
        params["week"] = week

    try:
        response = httpx.get(
            api_url,
            params=params,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(
            f"Chaoxing timetable request failed with HTTP {exc.response.status_code}."
        ) from None
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Chaoxing timetable network error: {exc.__class__.__name__}.") from None
    except ValueError:
        raise RuntimeError("Chaoxing timetable endpoint returned invalid JSON.") from None
    if not isinstance(payload, dict) or payload.get("result") != 1:
        message = payload.get("msg") if isinstance(payload, dict) else "unexpected response"
        raise RuntimeError(f"Chaoxing API error: {message}")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("curriculum"), dict):
        raise RuntimeError("Chaoxing API returned empty curriculum data.")
    return payload


def epoch_ms_to_date_str(epoch_ms: int | float | None) -> str:
    if epoch_ms is None or isinstance(epoch_ms, bool):
        return ""
    try:
        numeric = float(epoch_ms)
    except (TypeError, ValueError):
        return ""
    if numeric <= 0:
        return ""
    dt = datetime.fromtimestamp(numeric / 1000.0, tz=CHINA_TZ)
    return dt.date().isoformat()


def extract_start_date_from_metadata(payload: dict[str, Any]) -> str:
    data = payload.get("data", {})
    curriculum = data.get("curriculum", {})
    for key in ("firstWeekDate", "firstWeekDateReal"):
        converted = epoch_ms_to_date_str(curriculum.get(key))
        if converted:
            return converted
    return ""


def extract_week1_start_date(week1_payload: dict[str, Any]) -> str:
    from_meta = extract_start_date_from_metadata(week1_payload)
    if from_meta:
        return from_meta

    data = week1_payload.get("data", {})
    lesson_array = data.get("lessonArray") or []
    for lesson in lesson_array:
        if not isinstance(lesson, dict):
            continue
        whole_day = lesson.get("wholeDay")
        day_of_week = lesson.get("dayOfWeek")
        if whole_day and isinstance(day_of_week, int) and 1 <= day_of_week <= 7:
            lesson_date = parse_strict_date(str(whole_day))
            monday = lesson_date - timedelta(days=day_of_week - 1)
            return monday.isoformat()

    raise RuntimeError("Unable to determine Week 1 start date from Chaoxing response.")


def resolve_time_slots(curriculum: dict[str, Any], queried_week: int) -> list[str]:
    weeks_configs = curriculum.get("weeksLessonTimeConfigArray")
    if isinstance(weeks_configs, list) and weeks_configs:
        week_str = str(queried_week)
        for item in weeks_configs:
            weeks_field = str(item.get("weeks") or "")
            if week_str in [part.strip() for part in weeks_field.split(",") if part.strip()]:
                time_config = item.get("timeConfig")
                if isinstance(time_config, list) and time_config:
                    return [str(slot) for slot in time_config]

    campus_configs = curriculum.get("campusLessonTimeConfigArray")
    if isinstance(campus_configs, list) and campus_configs:
        current_campus_id = ""
        extend_raw = curriculum.get("extend")
        if isinstance(extend_raw, str) and extend_raw.strip():
            try:
                extend_obj = json.loads(extend_raw)
                if isinstance(extend_obj, dict):
                    current_campus_id = str(extend_obj.get("currentCampusId") or "")
            except json.JSONDecodeError:
                current_campus_id = ""
        selected = campus_configs[0]
        if current_campus_id:
            for item in campus_configs:
                campus_name = str(item.get("name") or "")
                if hashlib.md5(campus_name.encode("utf-8")).hexdigest() == current_campus_id:
                    selected = item
                    break
        time_config = selected.get("timeConfig")
        if isinstance(time_config, list) and time_config:
            return [str(slot) for slot in time_config]

    default_slots = curriculum.get("lessonTimeConfigArray")
    if isinstance(default_slots, list):
        return [str(slot) for slot in default_slots]
    return []


def _section_bounds_to_times(
    start_section: int,
    end_section: int,
    time_slots: list[str],
    early_morning_section: int,
) -> tuple[str, str]:
    if not time_slots:
        return "", ""

    start_index = start_section - 1 + early_morning_section
    end_index = end_section - 1 + early_morning_section

    start_time = ""
    end_time = ""
    if 0 <= start_index < len(time_slots):
        start_time = time_slots[start_index].split("-", 1)[0].strip()
    if 0 <= end_index < len(time_slots):
        parts = time_slots[end_index].split("-", 1)
        end_time = parts[1].strip() if len(parts) == 2 else parts[0].strip()
    return start_time, end_time


def _flatten_lessons(lesson_array: list[dict[str, Any]]) -> list[dict[str, Any]]:
    flattened: list[dict[str, Any]] = []
    for item in lesson_array:
        if not isinstance(item, dict):
            continue
        flattened.append(item)
        conflicts = item.get("conflictLessons")
        if isinstance(conflicts, list):
            for conflict_item in conflicts:
                if isinstance(conflict_item, dict):
                    flattened.append(conflict_item)
    return flattened


def _merge_consecutive_lessons(
    lessons: list[dict[str, Any]],
    time_slots: list[str],
    early_morning_section: int,
) -> list[dict[str, Any]]:
    if not lessons:
        return []

    merged: list[dict[str, Any]] = []
    for current in lessons:
        matched_existing: dict[str, Any] | None = None
        for existing in reversed(merged):
            if existing["date"] != current["date"]:
                break
            same_course = (
                existing["day_of_week"] == current["day_of_week"]
                and existing["name"] == current["name"]
                and existing["course_no"] == current["course_no"]
                and existing["teacher"] == current["teacher"]
                and existing["location"] == current["location"]
                and existing["online_location"] == current["online_location"]
            )
            if same_course and existing["end_section"] + 1 == current["start_section"]:
                matched_existing = existing
                break

        if matched_existing is not None:
            matched_existing["end_section"] = current["end_section"]
            matched_existing["section_count"] = (
                matched_existing["end_section"] - matched_existing["start_section"] + 1
            )
            start_time, end_time = _section_bounds_to_times(
                matched_existing["start_section"],
                matched_existing["end_section"],
                time_slots,
                early_morning_section,
            )
            matched_existing["start_time"] = start_time
            matched_existing["end_time"] = end_time
            for class_name in current["class_names"]:
                if class_name and class_name not in matched_existing["class_names"]:
                    matched_existing["class_names"].append(class_name)
            matched_existing["lesson_ids"].extend(current["lesson_ids"])
        else:
            merged.append(
                {
                    **current,
                    "class_names": list(current["class_names"]),
                    "lesson_ids": list(current["lesson_ids"]),
                }
            )
    return merged


def parse_week_schedule(
    raw_payload: dict[str, Any],
    requested_week: int | None = None,
    merge_consecutive: bool = True,
    fallback_start_date: str = "",
    empty_lessons: bool = False,
) -> dict[str, Any]:
    data = raw_payload["data"]
    curriculum = data["curriculum"]

    current_week = int(curriculum.get("currentWeek") or 1)
    real_current_week = int(curriculum.get("realCurrentWeek") or current_week)
    max_week = int(curriculum.get("maxWeek") or 20)
    queried_week = int(requested_week) if requested_week is not None else current_week

    upstream_first_week = extract_start_date_from_metadata(raw_payload)
    first_week_date = upstream_first_week or fallback_start_date

    week_start_date = ""
    week_end_date = ""
    if first_week_date and 1 <= queried_week <= max_week:
        semester_start = date.fromisoformat(first_week_date)
        monday = semester_start + timedelta(days=(queried_week - 1) * 7)
        sunday = monday + timedelta(days=6)
        week_start_date = monday.isoformat()
        week_end_date = sunday.isoformat()

    early_morning_section = int(curriculum.get("earlyMorningSection") or 0)
    time_slots = resolve_time_slots(curriculum, queried_week)

    raw_lessons = [] if empty_lessons else _flatten_lessons(data.get("lessonArray") or [])
    parsed_lessons: list[dict[str, Any]] = []
    for item in raw_lessons:
        start_section = int(item.get("beginNumber") or 1)
        length = int(item.get("length") or 1)
        end_section = start_section + length - 1
        day_of_week = int(item.get("dayOfWeek") or 1)
        lesson_date = str(item.get("wholeDay") or "")
        if not lesson_date and week_start_date and 1 <= day_of_week <= 7:
            lesson_date = (
                date.fromisoformat(week_start_date) + timedelta(days=day_of_week - 1)
            ).isoformat()

        start_time, end_time = _section_bounds_to_times(
            start_section,
            end_section,
            time_slots,
            early_morning_section,
        )
        class_name = str(item.get("className") or "").strip()
        lesson_id = str(item.get("lessonId") or "").strip()

        parsed_lessons.append(
            {
                "date": lesson_date,
                "day_of_week": day_of_week,
                "weekday": WEEKDAY_NAMES.get(day_of_week, f"周{day_of_week}"),
                "name": str(item.get("name") or "").strip(),
                "teacher": str(item.get("teacherName") or "").strip(),
                "location": str(item.get("location") or "").strip(),
                "online_location": str(item.get("onlineLocation") or "").strip(),
                "start_section": start_section,
                "end_section": end_section,
                "section_count": length,
                "start_time": start_time,
                "end_time": end_time,
                "weeks": str(item.get("weeks") or "").strip(),
                "course_no": str(item.get("courseNo") or "").strip(),
                "class_names": [class_name] if class_name else [],
                "lesson_ids": [lesson_id] if lesson_id else [],
            }
        )

    parsed_lessons.sort(
        key=lambda entry: (
            entry["date"],
            entry["day_of_week"],
            entry["start_section"],
            entry["end_section"],
            entry["name"],
        )
    )

    if merge_consecutive:
        parsed_lessons = _merge_consecutive_lessons(
            parsed_lessons,
            time_slots,
            early_morning_section,
        )

    sys_time = data.get("sysTime")
    server_time = (
        datetime.fromtimestamp(float(sys_time) / 1000.0, tz=CHINA_TZ).isoformat()
        if sys_time and not isinstance(sys_time, bool) and float(sys_time) > 0
        else ""
    )

    return {
        "school_year": str(curriculum.get("schoolYear") or ""),
        "semester": curriculum.get("semester"),
        "first_week_date": first_week_date,
        "current_week": current_week,
        "real_current_week": real_current_week,
        "max_week": max_week,
        "queried_week": queried_week,
        "week_start_date": week_start_date,
        "week_end_date": week_end_date,
        "server_time": server_time,
        "time_slots": time_slots,
        "lesson_count": len(parsed_lessons),
        "lessons": parsed_lessons,
    }
