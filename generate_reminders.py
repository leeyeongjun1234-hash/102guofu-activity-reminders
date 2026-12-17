from __future__ import annotations

import csv
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from daily_reminder import (
    WEEKEND_VIP_ACTIVITY_LINE,
    is_weekend_carnival,
    is_vip_store_activity,
    server_text,
)
from workday_calendar import adjusted_setup_rules, has_fixed_sunday_setup


SOURCE = Path("102国服活动排期表.xlsx")
OUTPUT = Path("活动设置提醒.tsv")
YEAR = 2026
MARMOT_PACKAGE_LINE = "32364: 火力全开：进攻土拨鼠（26/6/30版本）"
SPECIAL_SETUP_OVERRIDES = {
    ("1000334", date(2026, 12, 22)): date(2026, 12, 17),
    ("30432", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000380", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000381", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000340", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000151", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000152", date(2026, 12, 22)): date(2026, 12, 17),
    ("1000150", date(2026, 11, 10)): date(2026, 11, 10),
    ("1000340", date(2026, 11, 10)): date(2026, 11, 10),
    ("1000151", date(2026, 11, 10)): date(2026, 11, 10),
    ("30432", date(2026, 11, 10)): date(2026, 11, 10),
    ("1000905", date(2026, 11, 2)): date(2026, 11, 1),
    ("土拨鼠、罩子、邮件", date(2026, 10, 11)): date(2026, 10, 10),
    ("32364", date(2026, 7, 26)): date(2026, 7, 24),
    ("1000296", date(2026, 7, 27)): date(2026, 7, 24),
    ("1000927", date(2026, 7, 27)): date(2026, 7, 25),
    ("1000927", date(2026, 9, 28)): date(2026, 9, 24),
    ("进化连冲", date(2026, 9, 7)): date(2026, 9, 5),
    ("进化连冲", date(2026, 11, 30)): date(2026, 11, 28),
    ("自选周卡", date(2026, 11, 30)): date(2026, 11, 28),
    ("1000198", date(2026, 11, 7)): date(2026, 11, 6),
    ("32364", date(2026, 10, 18)): date(2026, 10, 16),
    ("1900148", date(2026, 10, 19)): date(2026, 10, 16),
    ("1000202", date(2026, 10, 19)): date(2026, 10, 16),
    ("1000372", date(2026, 10, 19)): date(2026, 10, 16),
}


def week_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def clean_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value


def normalize_marmot_package_line(value: str) -> list[str]:
    line = value.strip()
    if not (
        "火力全开" in line
        and "土拨鼠" in line
        and ("29145" in line or "32364" in line)
    ):
        return [value]

    wrapped = line.startswith(("（", "("))
    package = f"（{MARMOT_PACKAGE_LINE}）" if wrapped else MARMOT_PACKAGE_LINE
    server_match = re.search(
        r"(?:[）)]\s*)?((?:S\s*)?1\s*[-~～—–]\s*(?:xxx|XXX|\d+)|S\s*\d+\s*[-~～—–]\s*S?\s*(?:xxx|XXX|\d+))\s*(?:[）)]\s*)?$",
        line,
        re.I,
    )
    if server_match:
        return [package, server_match.group(1).strip()]
    return [package]


def normalize_marmot_activity_text(value: str) -> str:
    lines: list[str] = []
    for line in value.splitlines():
        lines.extend(normalize_marmot_package_line(line))
    return "\n".join(lines)


def is_weekend_carnival(raw: str) -> bool:
    return "周末狂欢" in raw and ("31700" in raw or "32167" in raw)


def is_vip_store_activity(raw: str) -> bool:
    return "VIP商店" in raw


def parse_month_day(value: str, year: int = YEAR) -> date | None:
    match = re.fullmatch(r"\s*(\d{1,2})月(\d{1,2})日\s*", value or "")
    if not match:
        return None
    return date(year, int(match.group(1)), int(match.group(2)))


def parse_schedule_dates(values: list[str]) -> dict[int, date]:
    """按日期表头的顺序推断跨年日期，支持跨多个年份的排期表。"""
    dates: dict[int, date] = {}
    current_year = YEAR
    previous_month: int | None = None
    for col, value in enumerate(values):
        match = re.fullmatch(r"\s*(\d{1,2})月(\d{1,2})日\s*", value or "")
        if not match:
            continue
        month = int(match.group(1))
        if previous_month is not None and month < previous_month:
            current_year += 1
        dates[col] = parse_month_day(value, current_year)  # type: ignore[assignment]
        previous_month = month
    return dates


def reminder_rules(activity: str, start_day: date, row_context: str = "") -> list[tuple[date, str]]:
    context = f"{activity}\n{row_context}"
    for activity_id, special_start_day in SPECIAL_SETUP_OVERRIDES:
        if activity_id in context and start_day == special_start_day:
            return [(SPECIAL_SETUP_OVERRIDES[(activity_id, special_start_day)], "设置活动")]

    if "特化蚁对决" in activity:
        return [(start_day - timedelta(days=1), "设置活动")]

    if has_fixed_sunday_setup(activity, row_context):
        rules = [(week_monday(start_day) - timedelta(days=1), "设置活动")]
    elif "区域迁徙" in activity:
        monday = week_monday(start_day) - timedelta(days=7)
        rules = [
            (monday, "区域迁徙：设置礼包+分组"),
            (monday + timedelta(days=2), "区域迁徙：设置活动+公布分组"),
        ]
    elif "本服联盟GVE" in activity:
        rules = [(week_monday(start_day) - timedelta(days=7), "本服联盟GVE：设置活动")]
    elif "跨服联盟GVE" in activity:
        rules = [(week_monday(start_day) - timedelta(days=2), "跨服联盟GVE：设置活动")]
    elif "VIP商店" in activity or "黑骑士" in activity:
        rules = [(week_monday(start_day), "设置活动")]
    elif "联盟远征" in activity or "功勋商店" in activity:
        rules = [(start_day, "设置活动")]
    elif "29145" in activity or "32364" in activity or "火力全开" in activity:
        rules = [(start_day - timedelta(days=1), "设置活动")]
    elif "土拨鼠" in activity:
        rules = [(start_day - timedelta(days=2), "设置活动")]
    elif "自选周卡" in activity or "进化连冲" in activity:
        rules = [(start_day - timedelta(days=3), "设置活动")]
    else:
        rules = [(start_day - timedelta(days=1), "设置活动")]
    return adjusted_setup_rules(rules, activity, row_context)


def main() -> None:
    with SOURCE.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))

    if len(rows) < 2:
        raise SystemExit("排期表缺少日期行")

    dates = parse_schedule_dates(rows[1])

    reminders: dict[date, list[tuple[date, str, str]]] = defaultdict(list)
    activities_by_day: dict[date, list[str]] = defaultdict(list)
    for row in rows[2:]:
        row_context = clean_text("\n".join(value for value in row[:4] if value.strip()))
        for col, start_day in dates.items():
            if col >= len(row):
                continue
            activity = normalize_marmot_activity_text(clean_text(row[col]))
            if not activity:
                continue
            activities_by_day[start_day].append(activity)
            for setup_day, action in reminder_rules(activity, start_day, row_context):
                reminders[setup_day].append((start_day, action, activity))

    for start_day, activities in activities_by_day.items():
        weekend = next((item for item in activities if is_weekend_carnival(item)), None)
        vip_store = next((item for item in activities if is_vip_store_activity(item)), None)
        if not weekend or not vip_store or any(WEEKEND_VIP_ACTIVITY_LINE in item for item in activities):
            continue

        linked_activity = (
            f"{WEEKEND_VIP_ACTIVITY_LINE}\n"
            f"服务器：{server_text(vip_store, start_day)}\n\n"
            f"{weekend}"
        )
        for setup_day, action in reminder_rules(weekend, start_day):
            reminders[setup_day].append((start_day, action, linked_activity))

    linked_weekend_days = {
        start_day
        for start_day, activities in activities_by_day.items()
        if any(is_weekend_carnival(item) for item in activities)
        and any(is_vip_store_activity(item) for item in activities)
    }
    for setup_day, entries in reminders.items():
        reminders[setup_day] = [
            entry
            for entry in entries
            if not (
                entry[0] in linked_weekend_days
                and is_weekend_carnival(entry[2])
                and WEEKEND_VIP_ACTIVITY_LINE not in entry[2]
            )
        ]

    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(["设置日期", "活动开启日期", "提醒内容", "排期表活动内容"])
        for setup_day in sorted(reminders):
            for start_day, action, activity in sorted(reminders[setup_day], key=lambda item: item[0]):
                writer.writerow(
                    [
                        f"{setup_day.month}月{setup_day.day}日",
                        f"{start_day.month}月{start_day.day}日",
                        action,
                        activity,
                    ]
                )

    print(f"生成完成：{OUTPUT}")
    print(f"提醒日期数：{len(reminders)}")
    print(f"提醒条目数：{sum(len(items) for items in reminders.values())}")


if __name__ == "__main__":
    main()
