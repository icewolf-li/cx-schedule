---
name: cx-schedule
description: Query a personal Chaoxing (超星学习通) shared timetable without login using a share QR code or share URL. Use when the user asks about today's classes, tomorrow's classes, a specific date's schedule, a specific week's timetable, classroom locations, teachers, or free time slots. Do not use for editing a timetable.
---

# Chaoxing Shared Timetable (`cx-schedule`)

Query personal Chaoxing (学习通) courses via the unauthenticated shared timetable JSON API (`/curriculum/getOtherLessons`), with exact class times, classroom locations, teachers, and merged consecutive periods.

## Setup

1. Copy `config.example.json` in this skill directory to `config.json` (never commit `config.json` or personal QR images).
2. Set `source` to either:
   - your decoded Chaoxing share URL (`https://kb.chaoxing.com/res/app/curriculum/schedule.html?curriculumUuid=...`) — recommended, zero image-decoding dependencies; or
   - a local QR code image path (decode once with `--with pillow --with zxing-cpp --decode-only`, then paste the URL into `source`).
3. Leave `start_date` empty (`""`) on first run: after the first successful fetch, the script automatically queries Week 1 and fills in Week 1 Monday (`YYYY-MM-DD`).
4. Leave `api_key` empty (`""`) for local skill use (only needed if reusing the same config for a public HTTP MCP server).

## Commands

Run commands relative to this skill directory (or pass `--config <path/to/config.json>`):

```powershell
# Decode QR image once to obtain share URL (only needs pillow + zxing-cpp here)
uv run --with pillow --with zxing-cpp scripts/query_schedule.py --decode-only

# Query today's classes (Asia/Shanghai) as structured JSON
uv run scripts/query_schedule.py --today --json

# Query a specific date (YYYY-MM-DD)
uv run scripts/query_schedule.py --date 2026-12-09 --json

# Query a specific week or current week
uv run scripts/query_schedule.py --week 14 --json
uv run scripts/query_schedule.py --json
```

## Workflow for Agents

1. Determine whether the user is asking about today (`--today`), a concrete date (`--date YYYY-MM-DD`), or a week (`--week N` / default current week).
2. Run `scripts/query_schedule.py` with `--json` to get structured JSON containing `lessons`, `time_slots`, `queried_week`, `current_week`, `max_week`, and `first_week_date`.
3. Summarize the classes clearly in chronological order with period range (`start_section`-`end_section`), exact clock time (`start_time`-`end_time`), course name, classroom location, and teacher. If `lessons` is empty, explicitly report no classes (and include `note` if the date is outside semester weeks).
