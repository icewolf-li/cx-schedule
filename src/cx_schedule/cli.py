from __future__ import annotations

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import sys
from typing import Any

from cx_schedule.client import CHINA_TZ
from cx_schedule.client import parse_strict_date, validate_week_number
from cx_schedule.config import load_config
from cx_schedule.qrcode_parser import resolve_source
from cx_schedule.service import query_schedule


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except Exception:
                pass


def _format_human_output(result: dict[str, Any]) -> str:
    lines: list[str] = []
    semester_label = f"{result['school_year']} 第{result['semester']}学期"
    lines.append(
        f"课表信息: {semester_label} | 当前第 {result['current_week']} 周 / 共 {result['max_week']} 周 | 开学日期: {result['config']['start_date']}"
    )

    if result.get("query_mode") == "date":
        lines.append(
            f"查询目标: {result['target_date']} ({result['target_weekday']}, 第 {result['queried_week']} 周)"
        )
    else:
        lines.append(
            f"查询目标: 第 {result['queried_week']} 周 ({result['week_start_date']} ~ {result['week_end_date']})"
        )

    if result.get("start_date_auto_filled"):
        lines.append(
            f"提示: config 中开学日期为空，已自动查询第 1 周课表并回填 start_date={result['config']['start_date']}"
        )
    if result.get("note"):
        lines.append(f"说明: {result['note']}")

    lessons = result.get("lessons") or []
    if not lessons:
        lines.append("课程安排: 无课")
        return "\n".join(lines)

    lines.append(f"课程安排 (共 {len(lessons)} 场):")
    current_day = ""
    for lesson in lessons:
        day_header = f"{lesson['date']} ({lesson['weekday']})"
        if day_header != current_day:
            lines.append(f"\n[{day_header}]")
            current_day = day_header
        section_label = (
            f"第{lesson['start_section']}-{lesson['end_section']}节"
            if lesson["start_section"] != lesson["end_section"]
            else f"第{lesson['start_section']}节"
        )
        time_label = (
            f"{lesson['start_time']}-{lesson['end_time']}"
            if lesson["start_time"] and lesson["end_time"]
            else "时间未知"
        )
        location = lesson["location"] or lesson["online_location"] or "地点未知"
        teacher = lesson["teacher"] or "教师未知"
        lines.append(
            f"  - {section_label} ({time_label}) | {lesson['name']} | 地点: {location} | 教师: {teacher}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cx-schedule",
        description="解析超星学习通分享二维码/链接并查询指定周或指定日期的课表",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.json"),
        help="配置文件路径（默认: config.json）",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--week",
        type=int,
        help="查询指定周次（例如: --week 1）",
    )
    mode_group.add_argument(
        "--date",
        type=str,
        help="查询指定日期，格式 YYYY-MM-DD（例如: --date 2026-12-07）",
    )
    mode_group.add_argument(
        "--today",
        action="store_true",
        help="查询今天的课程（按 Asia/Shanghai 日期）",
    )
    parser.add_argument(
        "--no-merge",
        action="store_true",
        help="不合并同一门课的连续节次",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果",
    )
    parser.add_argument(
        "--save",
        type=Path,
        help="将解析后的 JSON 结果保存到指定文件",
    )
    parser.add_argument(
        "--decode-only",
        action="store_true",
        help="仅解析 config.json 中的二维码或分享链接，不发网络请求",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    _configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.save is not None and args.save.resolve() == args.config.resolve():
            raise ValueError("--save path cannot be the same file as --config.")

        if args.decode_only:
            config = load_config(args.config)
            resolved = resolve_source(config.source, args.config.parent)
            payload = {
                "source_type": resolved.source_type,
                "share_url": resolved.share_url,
                "api_url": resolved.api_url,
                "curriculum_uuid": resolved.curriculum_uuid,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        validate_week_number(args.week)
        target_date: date | None = None
        if args.today:
            target_date = datetime.now(tz=CHINA_TZ).date()
        elif args.date:
            target_date = parse_strict_date(args.date)

        result = query_schedule(
            config_path=args.config,
            week=args.week,
            target_date=target_date,
            merge_consecutive=not args.no_merge,
        )

        if args.save is not None:
            args.save.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(_format_human_output(result))
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
