# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "httpx>=0.29.0",
# ]
# ///
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
from urllib.parse import parse_qs, urlparse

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


def configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except Exception:
                pass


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


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".cx_skill_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def decode_qr_image(image_path: Path) -> str:
    if not image_path.exists():
        raise FileNotFoundError(f"QR code image not found: {image_path}")
    try:
        from PIL import Image
        import zxingcpp
    except ImportError as exc:
        raise RuntimeError(
            "QR image decoding requires pillow and zxing-cpp. "
            "Run with: uv run --with pillow --with zxing-cpp scripts/query_schedule.py --decode-only"
        ) from exc
    with Image.open(image_path) as image:
        results = zxingcpp.read_barcodes(image)
    for barcode in results:
        if barcode.text and barcode.text.strip():
            return barcode.text.strip()
    raise ValueError(f"No readable QR code found in image: {image_path}")


def parse_share_url(share_url: str) -> tuple[str, str]:
    parsed = urlparse(share_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Invalid Chaoxing share URL: expected an http(s) URL.")
    uuid_values = parse_qs(parsed.query).get("curriculumUuid")
    if not uuid_values or not uuid_values[0].strip():
        raise ValueError("Missing curriculumUuid query parameter in Chaoxing share URL.")
    path = parsed.path or ""
    mctx = ""
    if "/res/" in path:
        mctx = path.split("/res/", 1)[0]
    elif "/curriculum/" in path:
        mctx = path.split("/curriculum/", 1)[0]
    api_url = f"{parsed.scheme}://{parsed.netloc}{mctx}/curriculum/getOtherLessons"
    return api_url, uuid_values[0].strip()


def resolve_source(source: str, base_dir: Path) -> tuple[str, str, str, str]:
    cleaned = source.strip()
    if not cleaned:
        raise ValueError("Config field 'source' is empty.")
    if cleaned.startswith(("http://", "https://")):
        api_url, curriculum_uuid = parse_share_url(cleaned)
        return "url", cleaned, api_url, curriculum_uuid
    candidate = Path(cleaned)
    image_path = candidate if candidate.is_absolute() else (base_dir / candidate if (base_dir / candidate).exists() else candidate)
    share_url = decode_qr_image(image_path)
    api_url, curriculum_uuid = parse_share_url(share_url)
    return "qrcode", share_url, api_url, curriculum_uuid


def fetch_week_raw(api_url: str, curriculum_uuid: str, week: int | None = None) -> dict[str, Any]:
    validate_week_number(week)
    params: dict[str, Any] = {"curriculumUuid": curriculum_uuid}
    if week is not None:
        params["week"] = week
    try:
        response = httpx.get(api_url, params=params, headers=DEFAULT_HEADERS, follow_redirects=True, timeout=20.0)
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Chaoxing timetable request failed with HTTP {exc.response.status_code}.") from None
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Chaoxing timetable network error: {exc.__class__.__name__}.") from None
    except ValueError:
        raise RuntimeError("Chaoxing timetable endpoint returned invalid JSON.") from None
    if not isinstance(payload, dict) or payload.get("result") != 1:
        raise RuntimeError(f"Chaoxing API error: {payload.get('msg') if isinstance(payload, dict) else 'unexpected response'}")
    if not isinstance(payload.get("data"), dict) or not isinstance(payload["data"].get("curriculum"), dict):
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
    return datetime.fromtimestamp(numeric / 1000.0, tz=CHINA_TZ).date().isoformat()


def extract_start_date_from_metadata(payload: dict[str, Any]) -> str:
    curriculum = payload.get("data", {}).get("curriculum", {})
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
    for lesson in data.get("lessonArray") or []:
        if not isinstance(lesson, dict):
            continue
        whole_day = lesson.get("wholeDay")
        day_of_week = lesson.get("dayOfWeek")
        if whole_day and isinstance(day_of_week, int) and 1 <= day_of_week <= 7:
            return (parse_strict_date(str(whole_day)) - timedelta(days=day_of_week - 1)).isoformat()
    raise RuntimeError("Unable to determine Week 1 start date.")


def resolve_time_slots(curriculum: dict[str, Any], queried_week: int) -> list[str]:
    weeks_configs = curriculum.get("weeksLessonTimeConfigArray")
    if isinstance(weeks_configs, list) and weeks_configs:
        week_str = str(queried_week)
        for item in weeks_configs:
            if week_str in [p.strip() for p in str(item.get("weeks") or "").split(",") if p.strip()]:
                if isinstance(item.get("timeConfig"), list) and item["timeConfig"]:
                    return [str(slot) for slot in item["timeConfig"]]
    campus_configs = curriculum.get("campusLessonTimeConfigArray")
    if isinstance(campus_configs, list) and campus_configs:
        current_campus_id = ""
        extend_raw = curriculum.get("extend")
        if isinstance(extend_raw, str) and extend_raw.strip():
            try:
                current_campus_id = str(json.loads(extend_raw).get("currentCampusId") or "")
            except Exception:
                current_campus_id = ""
        selected = campus_configs[0]
        if current_campus_id:
            for item in campus_configs:
                if hashlib.md5(str(item.get("name") or "").encode("utf-8")).hexdigest() == current_campus_id:
                    selected = item
                    break
        if isinstance(selected.get("timeConfig"), list) and selected["timeConfig"]:
            return [str(slot) for slot in selected["timeConfig"]]
    default_slots = curriculum.get("lessonTimeConfigArray")
    return [str(slot) for slot in default_slots] if isinstance(default_slots, list) else []


def section_times(start_section: int, end_section: int, slots: list[str], early_morning: int) -> tuple[str, str]:
    if not slots:
        return "", ""
    s_idx = start_section - 1 + early_morning
    e_idx = end_section - 1 + early_morning
    start_t = slots[s_idx].split("-", 1)[0].strip() if 0 <= s_idx < len(slots) else ""
    end_t = ""
    if 0 <= e_idx < len(slots):
        parts = slots[e_idx].split("-", 1)
        end_t = parts[1].strip() if len(parts) == 2 else parts[0].strip()
    return start_t, end_t


def parse_week(
    raw_payload: dict[str, Any],
    requested_week: int | None,
    merge: bool,
    fallback_start_date: str,
    empty_lessons: bool = False,
) -> dict[str, Any]:
    data = raw_payload["data"]
    curriculum = data["curriculum"]
    current_week = int(curriculum.get("currentWeek") or 1)
    max_week = int(curriculum.get("maxWeek") or 20)
    queried_week = int(requested_week) if requested_week is not None else current_week
    first_week_date = extract_start_date_from_metadata(raw_payload) or fallback_start_date
    week_start = ""
    week_end = ""
    if first_week_date and 1 <= queried_week <= max_week:
        monday = date.fromisoformat(first_week_date) + timedelta(days=(queried_week - 1) * 7)
        week_start = monday.isoformat()
        week_end = (monday + timedelta(days=6)).isoformat()

    early_morning = int(curriculum.get("earlyMorningSection") or 0)
    slots = resolve_time_slots(curriculum, queried_week)

    flattened: list[dict[str, Any]] = []
    if not empty_lessons:
        for item in data.get("lessonArray") or []:
            if isinstance(item, dict):
                flattened.append(item)
                conflicts = item.get("conflictLessons")
                if isinstance(conflicts, list):
                    for conflict in conflicts:
                        if isinstance(conflict, dict):
                            flattened.append(conflict)

    lessons: list[dict[str, Any]] = []
    for item in flattened:
        start_sec = int(item.get("beginNumber") or 1)
        length = int(item.get("length") or 1)
        end_sec = start_sec + length - 1
        dow = int(item.get("dayOfWeek") or 1)
        lesson_date = str(item.get("wholeDay") or "")
        if not lesson_date and week_start and 1 <= dow <= 7:
            lesson_date = (date.fromisoformat(week_start) + timedelta(days=dow - 1)).isoformat()
        start_t, end_t = section_times(start_sec, end_sec, slots, early_morning)
        lessons.append(
            {
                "date": lesson_date,
                "day_of_week": dow,
                "weekday": WEEKDAY_NAMES.get(dow, f"周{dow}"),
                "name": str(item.get("name") or "").strip(),
                "teacher": str(item.get("teacherName") or "").strip(),
                "location": str(item.get("location") or "").strip(),
                "online_location": str(item.get("onlineLocation") or "").strip(),
                "start_section": start_sec,
                "end_section": end_sec,
                "section_count": length,
                "start_time": start_t,
                "end_time": end_t,
                "weeks": str(item.get("weeks") or "").strip(),
                "course_no": str(item.get("courseNo") or "").strip(),
            }
        )

    lessons.sort(key=lambda x: (x["date"], x["day_of_week"], x["start_section"], x["end_section"], x["name"]))

    if merge:
        merged: list[dict[str, Any]] = []
        for curr in lessons:
            matched = None
            for prev in reversed(merged):
                if prev["date"] != curr["date"]:
                    break
                if (
                    prev["day_of_week"] == curr["day_of_week"]
                    and prev["name"] == curr["name"]
                    and prev["course_no"] == curr["course_no"]
                    and prev["teacher"] == curr["teacher"]
                    and prev["location"] == curr["location"]
                    and prev["online_location"] == curr["online_location"]
                    and prev["end_section"] + 1 == curr["start_section"]
                ):
                    matched = prev
                    break
            if matched is not None:
                matched["end_section"] = curr["end_section"]
                matched["section_count"] = matched["end_section"] - matched["start_section"] + 1
                matched["start_time"], matched["end_time"] = section_times(
                    matched["start_section"], matched["end_section"], slots, early_morning
                )
            else:
                merged.append(dict(curr))
        lessons = merged

    return {
        "school_year": str(curriculum.get("schoolYear") or ""),
        "semester": curriculum.get("semester"),
        "first_week_date": first_week_date,
        "current_week": current_week,
        "max_week": max_week,
        "queried_week": queried_week,
        "week_start_date": week_start,
        "week_end_date": week_end,
        "time_slots": slots,
        "lesson_count": len(lessons),
        "lessons": lessons,
    }


def main() -> None:
    configure_utf8_stdio()
    default_config = Path(__file__).resolve().parent.parent / "config.json"
    parser = argparse.ArgumentParser(description="Standalone Chaoxing shared timetable query script")
    parser.add_argument("--config", type=Path, default=default_config)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--week", type=int)
    group.add_argument("--date", type=str)
    group.add_argument("--today", action="store_true")
    parser.add_argument("--no-merge", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--decode-only", action="store_true")
    args = parser.parse_args()

    try:
        validate_week_number(args.week)
        target_date: date | None = (
            datetime.now(tz=CHINA_TZ).date()
            if args.today
            else (parse_strict_date(args.date) if args.date else None)
        )

        config_path: Path = args.config
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError(f"Config file must contain a JSON object: {config_path}")
        source_type, share_url, api_url, curriculum_uuid = resolve_source(
            str(cfg.get("source") or ""), config_path.parent
        )

        if args.decode_only:
            print(
                json.dumps(
                    {
                        "source_type": source_type,
                        "share_url": share_url,
                        "api_url": api_url,
                        "curriculum_uuid": curriculum_uuid,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return

        start_date_raw = str(cfg.get("start_date") or "").strip()
        start_date = parse_strict_date(start_date_raw).isoformat() if start_date_raw else ""

        if target_date is not None:
            default_payload = fetch_week_raw(api_url, curriculum_uuid, week=None)
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
            week1_payload = None
            upstream_start = extract_start_date_from_metadata(default_payload)
            if upstream_start:
                start_date = upstream_start
                cfg["start_date"] = start_date
            elif not start_date:
                week1_payload = fetch_week_raw(api_url, curriculum_uuid, week=1)
                start_date = extract_week1_start_date(week1_payload)
                cfg["start_date"] = start_date
            computed_week = ((target_date - date.fromisoformat(start_date)).days // 7) + 1
            if computed_week < 1:
                result = parse_week(
                    default_payload, computed_week, not args.no_merge, start_date, empty_lessons=True
                )
                result["note"] = (
                    f"Target date {target_date.isoformat()} is before semester start date {start_date}."
                )
            elif computed_week > max_week:
                result = parse_week(
                    default_payload, computed_week, not args.no_merge, start_date, empty_lessons=True
                )
                result["note"] = (
                    f"Target date {target_date.isoformat()} falls in week {computed_week}, exceeding max_week ({max_week})."
                )
            else:
                if computed_week == 1 and week1_payload is not None:
                    raw = week1_payload
                elif int(default_payload["data"]["curriculum"].get("currentWeek") or 0) == computed_week:
                    raw = default_payload
                else:
                    raw = fetch_week_raw(api_url, curriculum_uuid, computed_week)
                result = parse_week(raw, computed_week, not args.no_merge, start_date)
                result["lessons"] = [
                    item for item in result["lessons"] if item["date"] == target_date.isoformat()
                ]
                result["lesson_count"] = len(result["lessons"])
            result["query_mode"] = "date"
            result["target_date"] = target_date.isoformat()
            result["target_weekday"] = WEEKDAY_NAMES.get(target_date.isoweekday(), "")
        else:
            default_payload = fetch_week_raw(api_url, curriculum_uuid, week=None)
            max_week = int(default_payload["data"]["curriculum"].get("maxWeek") or 20)
            if args.week is not None and args.week > max_week:
                raise ValueError(f"Requested week {args.week} exceeds semester max_week ({max_week}).")
            if args.week is None or int(default_payload["data"]["curriculum"].get("currentWeek") or 0) == args.week:
                raw = default_payload
            else:
                raw = fetch_week_raw(api_url, curriculum_uuid, args.week)
            if not start_date:
                week1_payload = raw if args.week == 1 else fetch_week_raw(api_url, curriculum_uuid, week=1)
                start_date = extract_week1_start_date(week1_payload)
                cfg["start_date"] = start_date
            result = parse_week(raw, args.week, not args.no_merge, start_date)
            result["query_mode"] = "week" if args.week is not None else "current_week"

        cfg["last_query_time"] = datetime.now(tz=CHINA_TZ).isoformat(timespec="seconds")
        atomic_write_json(config_path, cfg)

        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"第 {result['queried_week']} 周 / 共 {result['max_week']} 周 | 开学日期: {start_date}")
            if result.get("note"):
                print(f"说明: {result['note']}")
            if not result["lessons"]:
                print("课程安排: 无课")
            for lesson in result["lessons"]:
                sec = (
                    f"第{lesson['start_section']}-{lesson['end_section']}节"
                    if lesson["start_section"] != lesson["end_section"]
                    else f"第{lesson['start_section']}节"
                )
                loc = lesson["location"] or lesson["online_location"] or "地点未知"
                print(
                    f"- {lesson['date']} ({lesson['weekday']}) {sec} {lesson['start_time']}-{lesson['end_time']} | {lesson['name']} | {loc} | {lesson['teacher']}"
                )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
