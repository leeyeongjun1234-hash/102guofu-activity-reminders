from __future__ import annotations

import argparse
import csv
import re
from functools import lru_cache
from zipfile import ZipFile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from workday_calendar import adjusted_setup_rules, has_fixed_sunday_setup


SOURCE = Path("102国服活动排期表.xlsx")
OUTPUT = Path("每日活动提醒.txt")
ACTIVITY_MAPPING_SOURCE = Path("活动与礼包对应关系.xlsx")
YEAR = 2026
FORCED_ACTIVITY_ID_NAMES = {"落潮海岸", "黑骑士", "珍宝商店", "自选周卡", "特化蚁对决", "蚁后对决"}
EIGHT_FIFTEEN_ACTIVITIES = {"特化蚁对决", "蚁后对决"}
NINE_O_CLOCK_ACTIVITIES = {"旅行虫"}
EVOLUTION_RECHARGE_ACTIVITY_LINES = [
    "1900180：连续充值（进化开启第一套）",
    "1900133: 连续充值（进化开启第二套）",
    "1900162: 连续充值（进化开启第三套）",
    "1900135：连续充值（进化开启第四套）",
    "1900136: 连续充值（变异（41≤开服时间≤69））",
    "1900163: 连续充值（开服时间70天且未开第一套进化）",
]
EVOLUTION_RECHARGE_RANGE_ACTIVITY_LINE = "1900084：【国服】五日随心储"
DISPLAY_NAME_OVERRIDES = {
    "进化连冲": "\n".join(EVOLUTION_RECHARGE_ACTIVITY_LINES),
    "风中飞翔活动": "1000361：风中飞翔（含bp）",
    "旅行虫": "1000122：小游戏-瓢虫大冒险",
}
MARMOT_SHIELD_MAIL_TITLE = "土拨鼠、罩子、邮件"
MARMOT_PACKAGE_LINE = "32364: 火力全开：进攻土拨鼠（26/6/30版本）"
MARMOT_MAIL_ITEMS = [
    "204115：野怪饲料 * 30000",
    "202042：2小时兵蚁孵化加速 * 10",
    "202044：2小时治愈加速 * 10",
    "204042：奇异蜜露V * 1",
    "200077：100钻石 * 4",
    "203001：巢穴保护8小时 * 1",
]
WEEKEND_VIP_ACTIVITY_LINE = "1000198: VIP商店-周末狂欢"
MIGRATION_PACKAGE_LINE = "29184: 全新征途：迁徙必备！"
MIGRATION_PACKAGE_DAYS = 8
CODED_TITLE_RE = re.compile(r"^\s*(\d{5,7})\s*[:：]\s*(.+)$")
EXPLICIT_TIME_RANGE_RE = re.compile(
    r"(?P<start>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s*"
    r"(?:~|～|——|—|–|----)\s*"
    r"(?P<end>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})"
)
DIRECT_ACTION_NAMES = {"礼包+分组预设+活动确认", "活动预设+公布分组"}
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


DURATIONS = [
    ("功勋商店", "10年", None),
    ("战斗礼包", "1天", 1),
    ("最强限定：战斗特供", "1天", 1),
    ("土拨鼠", "1天", 1),
    ("罩子", "1天", 1),
    ("邮件", "1天", 1),
    # 「野怪星级转换 礼包」的限时特供比它所属的标头展示活动长，须排在「标头展示活动」之前
    ("野怪星级转换", "8天", 8),
    ("标头展示活动", "6天", 6),
    ("强力野怪", "6天", 6),
    ("洞穴探险", "6天", 6),
    ("蚁群派对", "6天", 6),
    ("落潮海岸", "6天", 6),
    ("珍宝商店", "6天", 6),
    ("双倍券BP活动", "4天", 4),
    ("拼图折扣活动", "6天", 6),
    ("5代买蚂蚁送觉醒活动", "6天", 6),
    ("蜂群宝藏", "3天", 3),
    ("惊喜转盘", "7天", 7),
    ("常规大事典", "7天", 7),
    ("常规小事典", "7天", 7),
    ("自选周卡", "7天", 7),
    ("端午节签到", "10天", 10),
    ("特化蚁的馈赠", "10天", 10),
    ("无限寻宝", "2天", 2),
    ("蚁群狂欢", "3天", 3),
    ("蚁群嘉年华", "5天", 5),
    ("旅行虫", "7天", 7),
    ("旱季来临", "7天", 7),
    ("回归自然", "7天", 7),
    ("万物新生", "7天", 7),
    ("潮起潮落", "7天", 7),
    ("风中飞翔活动", "6天", 6),
    ("野怪孵化周", "7天", 7),
    ("十连抽", "3天", 3),
    ("双倍盛典", "4天", 4),
    ("进化连冲", "7天", 7),
    ("新野怪连储", "7天", 7),
    ("新变异连储", "7天", 7),
    ("蚁后对决", "45天", 45),
    ("特化蚁对决", "14天", 14),
    ("联盟远征", "7天", 7),
    ("区域迁徙", "3天", 3),
    ("世界BOSS", "6天", 6),
    ("蚂蚁寻宝", "7天", 7),
    ("本服联盟GVE", "5天", 5),
    ("跨服联盟GVE", "5天", 5),
    ("通服跨服联盟GVE", "5天", 5),
    ("黑骑士", "1天", 1),
    ("VIP商店", "2天", 2),
]


@dataclass
class Reminder:
    setup_day: date
    start_day: date
    action: str
    raw: str
    detail_raw: str = ""


def week_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def clean_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value


def nonempty_lines(value: str) -> list[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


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


def normalize_marmot_package_lines(lines: list[str]) -> list[str]:
    normalized: list[str] = []
    for line in lines:
        normalized.extend(normalize_marmot_package_line(line))
    return normalized


def normalize_marmot_activity_text(value: str) -> str:
    return "\n".join(normalize_marmot_package_lines(value.splitlines()))


def normalized_direct_action(value: str) -> str:
    value = re.sub(r"【.*?】", "", value)
    value = re.sub(r"\s+", "", value)
    return value


def is_direct_action_line(value: str) -> bool:
    return normalized_direct_action(value) in DIRECT_ACTION_NAMES


def direct_action_name(value: str) -> str:
    lines = nonempty_lines(value)
    if not lines:
        return ""
    normalized = normalized_direct_action(lines[0])
    return normalized if normalized in DIRECT_ACTION_NAMES else ""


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


def parse_query_date(value: str | None) -> date:
    if not value:
        return date.today()
    return datetime.strptime(value, "%Y-%m-%d").date()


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
            (monday, "设置礼包+分组"),
            (monday + timedelta(days=2), "设置活动+公布分组"),
        ]
    elif "本服联盟GVE" in activity:
        rules = [(week_monday(start_day) - timedelta(days=7), "设置活动")]
    elif "跨服联盟GVE" in activity or "通服跨服联盟GVE" in activity:
        rules = [(week_monday(start_day) - timedelta(days=2), "设置活动")]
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


def load_reminders() -> list[Reminder]:
    with SOURCE.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))

    dates = parse_schedule_dates(rows[1])

    reminders: list[Reminder] = []
    activities_by_day: dict[date, list[str]] = defaultdict(list)
    for row in rows[2:]:
        row_context = clean_text("\n".join(value for value in row[:4] if value.strip()))
        direct_details = direct_details_by_day(row, dates)
        for col, start_day in dates.items():
            if col >= len(row):
                continue
            activity = normalize_marmot_activity_text(clean_text(row[col]))
            if not activity:
                continue
            if is_non_activity_note(activity):
                continue
            activities_by_day[start_day].append(activity)
            for setup_day, action in reminder_rules(activity, start_day, row_context):
                detail_raw = direct_detail_for_action(direct_details, setup_day, action)
                reminders.append(Reminder(setup_day, start_day, action, activity, detail_raw))

    for start_day, activities in activities_by_day.items():
        weekend = next((item for item in activities if is_weekend_carnival(item)), None)
        vip_store = next((item for item in activities if is_vip_store_activity(item)), None)
        if not weekend or not vip_store or any(WEEKEND_VIP_ACTIVITY_LINE in item for item in activities):
            continue

        vip_server = server_text(vip_store, start_day)
        linked_activity = f"{WEEKEND_VIP_ACTIVITY_LINE}\n服务器：{vip_server}"
        for setup_day, action in reminder_rules(weekend, start_day):
            reminders.append(Reminder(setup_day, start_day, action, linked_activity))
    return merge_weekend_vip_reminders(reminders)


def direct_details_by_day(row: list[str], dates: dict[int, date]) -> dict[date, str]:
    details: dict[date, str] = {}
    for col, day in dates.items():
        if col >= len(row):
            continue
        value = clean_text(row[col])
        if direct_action_name(value):
            details[day] = value
    return details


def direct_detail_for_action(direct_details: dict[date, str], setup_day: date, action: str) -> str:
    detail = direct_details.get(setup_day, "")
    detail_action = direct_action_name(detail)
    if action == "设置礼包+分组" and detail_action == "礼包+分组预设+活动确认":
        return detail
    if action == "设置活动+公布分组" and detail_action == "活动预设+公布分组":
        return detail
    return ""


def is_non_activity_note(activity: str) -> bool:
    lines = nonempty_lines(activity)
    normalized = activity.replace(" ", "")
    if normalized in {
        "兑换",
        "兑换多一天",
        "这轮不开，等0602版本改竞技场规则",
    }:
        return True
    return bool(lines and is_direct_action_line(lines[0]))


def is_marmot_shield_mail(raw: str) -> bool:
    return "土拨鼠" in raw and "罩子" in raw and "邮件" in raw


def is_weekend_carnival(raw: str) -> bool:
    return "周末狂欢" in raw and ("31700" in raw or "32167" in raw)


def is_vip_store_activity(raw: str) -> bool:
    return "VIP商店" in raw


def is_weekend_vip_activity(raw: str) -> bool:
    return WEEKEND_VIP_ACTIVITY_LINE in raw


def merge_weekend_vip_reminders(reminders: list[Reminder]) -> list[Reminder]:
    weekend_by_key: dict[tuple[date, date], Reminder] = {}
    for item in reminders:
        # 同一单元格可能同时写了 VIP 商店和周末狂欢。
        # 这种情况本身就是完整卡片，不能当作“待合并的周末狂欢项”删除。
        if is_weekend_carnival(item.raw) and not is_weekend_vip_activity(item.raw):
            weekend_by_key[(item.setup_day, item.start_day)] = item

    linked_keys = {
        (item.setup_day, item.start_day)
        for item in reminders
        if is_weekend_vip_activity(item.raw)
        and not is_weekend_carnival(item.raw)
        and (item.setup_day, item.start_day) in weekend_by_key
    }
    merged: list[Reminder] = []
    for item in reminders:
        key = (item.setup_day, item.start_day)
        if (
            is_weekend_carnival(item.raw)
            and not is_weekend_vip_activity(item.raw)
            and key in linked_keys
        ):
            continue
        if is_weekend_vip_activity(item.raw) and not is_weekend_carnival(item.raw):
            weekend = weekend_by_key.get(key)
            if weekend is not None:
                merged.append(
                    Reminder(
                        item.setup_day,
                        item.start_day,
                        item.action,
                        f"{item.raw}\n\n{weekend.raw}",
                        item.detail_raw,
                    )
                )
                continue
        merged.append(item)
    return merged


def activity_name(raw: str) -> str:
    if re.match(r"^\s*1000151\s*[:：]", raw):
        return "蚁巢装扮兑换商店"
    if "功勋商店" in raw:
        return "延长功勋商店 / 功勋商店"
    if "战斗礼包" in raw or "最强限定：战斗特供" in raw:
        return "战斗礼包 / 最强限定：战斗特供"
    if "标头展示活动" in raw or "强力野怪" in raw:
        return "标头展示活动 / 强力野怪"
    if "新变异连储" in raw:
        return "新变异连储 & 7充5 / 随心储"
    if "新野怪连储" in raw:
        return "新野怪连储 & 7充5"
    if "跨服联盟GVE" in raw or "通服跨服联盟GVE" in raw:
        return "跨服联盟GVE / 通服跨服联盟GVE"
    if "特化蚁的馈赠" in raw:
        return "特化蚁的馈赠"
    if "蚁群嘉年华" in raw:
        return "蚁群嘉年华"
    for key, _, _ in DURATIONS:
        if key in raw:
            return key
    first_line = raw.splitlines()[0]
    first_line = re.sub(r"【.*?】", "", first_line)
    first_line = re.sub(r"[;；（(].*$", "", first_line)
    first_line = re.sub(r"\s*S?\d.*$", "", first_line).strip()
    return first_line or "未识别活动"


def inline_direct_title(raw: str) -> str | None:
    lines = nonempty_lines(raw)
    if len(lines) < 2 or not is_direct_action_line(lines[0]):
        return None

    match = CODED_TITLE_RE.match(lines[1])
    if not match:
        return None
    return lines[1]


GENERIC_PACKAGE_LINE_RE = re.compile(r"^\s*\d{5,6}\s*[:：]")
ACTIVITY_CODE_LINE_RE = re.compile(r"^\s*\d{7}\s*[:：]")
PACKAGE_META_PREFIXES = ("服务器", "时间", "开启时间", "每日刷新", "新服")


def activity_variant_blocks(raw: str) -> list[str]:
    """Split one cell into independent coded activity blocks when applicable."""
    blocks = [
        "\n".join(line.strip() for line in block.splitlines() if line.strip())
        for block in re.split(r"\n\s*\n", raw)
        if block.strip()
    ]
    if len(blocks) < 2:
        return [raw]
    if not all(
        ACTIVITY_CODE_LINE_RE.match(block.splitlines()[0].strip())
        and any(line.strip().startswith(("服务器：", "服务器:")) for line in block.splitlines())
        for block in blocks
    ):
        return [raw]
    return blocks


def inline_coded_title(raw: str) -> str | None:
    """首行是说明性文字（本身不带活动编号）时，改用其下第一个带编号的标题行。

    例如「第1章（活动不需要在平台设置）\\n1000365: 欢庆四周年第1章\\n32466: ...」
    的标题应为 `1000365: 欢庆四周年第1章`，而不是被 generic 清洗成「第」。

    只认 7 位**活动**编号（ACTIVITY_CODE_LINE_RE），以免把 5~6 位的礼包行当成标题。
    """
    lines = nonempty_lines(raw)
    if len(lines) < 2 or ACTIVITY_CODE_LINE_RE.match(lines[0]):
        return None
    for line in lines[1:]:
        if ACTIVITY_CODE_LINE_RE.match(line):
            return line
        if GENERIC_PACKAGE_LINE_RE.match(line):
            break
    return None


def activity_note(raw: str) -> str:
    """提取单元格首行的括号说明（如「（活动不需要在平台设置）」），用于展示在活动标题旁。"""
    lines = nonempty_lines(raw)
    if not lines:
        return ""
    m = re.search(r"[（(]([^（）()]*不需要在平台设置[^（）()]*)[）)]", lines[0])
    if m:
        return f"（{m.group(1)}）"
    return ""


def generic_package_blocks(raw: str) -> list[tuple[list[str], list[str]]]:
    """通用识别活动内容下方的配套礼包分组。

    单元格内以空行分隔的每一段，若包含 5~6 位 ID 的礼包行，则视为一个礼包分组。
    返回 [(展示行, 附加信息行), ...]：
    - 展示行保留原始顺序（含紧跟礼包前的分组“服务器：”行）；
    - 附加信息行为该分组的服务器/时间/每日刷新/新服等元信息。
    """
    blocks = [block for block in re.split(r"\n\s*\n", raw) if block.strip()]
    results: list[tuple[list[str], list[str]]] = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not any(GENERIC_PACKAGE_LINE_RE.match(line) for line in lines):
            continue
        display: list[str] = []
        details: list[str] = []
        for index, line in enumerate(lines):
            next_line = lines[index + 1] if index + 1 < len(lines) else ""
            # 标题前的章节名/说明行（如「第1章（活动不需要在平台设置）」）：标题已用其下的 7 位编号行展示，此处跳过
            if (
                not ACTIVITY_CODE_LINE_RE.match(line)
                and not GENERIC_PACKAGE_LINE_RE.match(line)
                and ACTIVITY_CODE_LINE_RE.match(next_line)
            ):
                continue
            if ACTIVITY_CODE_LINE_RE.match(line):
                continue  # 活动标题行，卡片已单独展示
            if GENERIC_PACKAGE_LINE_RE.match(line):
                display.append(line)
                continue
            if line.startswith("服务器") and GENERIC_PACKAGE_LINE_RE.match(next_line):
                display.append(line)  # 分组服务器行，保留在礼包列表中
            elif line.startswith(PACKAGE_META_PREFIXES) or re.match(r"^\d{4}-\d{2}-\d{2}", line):
                details.append(line)
            else:
                display.append(line)
        if display:
            results.append((display, details))
    return results


def activity_scope_text(raw: str) -> str:
    lines = raw.splitlines()
    if not any(ACTIVITY_CODE_LINE_RE.match(line.strip()) for line in lines):
        return raw

    package_index = next(
        (index for index, line in enumerate(lines) if GENERIC_PACKAGE_LINE_RE.match(line.strip())),
        len(lines),
    )
    return "\n".join(lines[:package_index])


def normalize_mapping_text(value: str) -> str:
    return value.replace("\xa0", " ").replace("：", ":").strip()


def activity_key(value: str) -> str:
    value = normalize_mapping_text(value)
    value = re.sub(r"\s+", "", value)
    return value


def load_xlsx_rows(path: Path) -> list[list[str]]:
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(path) as xlsx:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in xlsx.namelist():
            root = ET.fromstring(xlsx.read("xl/sharedStrings.xml"))
            for item in root.findall("a:si", ns):
                shared_strings.append("".join(text.text or "" for text in item.findall(".//a:t", ns)))

        sheet = ET.fromstring(xlsx.read("xl/worksheets/sheet1.xml"))
        rows: list[list[str]] = []
        for row in sheet.findall(".//a:sheetData/a:row", ns):
            values: list[str] = []
            for cell in row.findall("a:c", ns):
                ref = cell.attrib.get("r", "")
                col_match = re.match(r"([A-Z]+)", ref)
                col_index = column_index(col_match.group(1)) if col_match else len(values)
                while len(values) < col_index:
                    values.append("")

                cell_type = cell.attrib.get("t")
                value_node = cell.find("a:v", ns)
                value = "" if value_node is None or value_node.text is None else value_node.text
                if cell_type == "s" and value:
                    value = shared_strings[int(value)]
                elif cell_type == "inlineStr":
                    value = "".join(text.text or "" for text in cell.findall(".//a:t", ns))
                values.append(normalize_mapping_text(value))
            rows.append(values)
    return rows


def column_index(column: str) -> int:
    index = 0
    for char in column:
        index = index * 26 + ord(char) - ord("A") + 1
    return index - 1


@lru_cache(maxsize=1)
def regular_activity_id_map() -> dict[str, str]:
    if not ACTIVITY_MAPPING_SOURCE.exists():
        return {}

    mapping: dict[str, str] = {}
    for row in load_xlsx_rows(ACTIVITY_MAPPING_SOURCE)[1:]:
        name = row[0] if len(row) > 0 else ""
        activity_id = row[1] if len(row) > 1 else ""
        is_regular = row[2] if len(row) > 2 else ""
        if name and activity_id and (is_regular == "1" or name in FORCED_ACTIVITY_ID_NAMES):
            mapping[activity_key(name)] = activity_id
    return mapping


def display_activity_name(raw: str) -> str:
    if WEEKEND_VIP_ACTIVITY_LINE in raw:
        return WEEKEND_VIP_ACTIVITY_LINE
    if is_marmot_shield_mail(raw):
        return MARMOT_SHIELD_MAIL_TITLE
    direct_title = inline_direct_title(raw)
    if direct_title:
        return direct_title
    coded_title = inline_coded_title(raw)
    if coded_title:
        return coded_title
    name = activity_name(raw)
    if name in DISPLAY_NAME_OVERRIDES:
        return DISPLAY_NAME_OVERRIDES[name]
    if name == "土拨鼠":
        return MARMOT_PACKAGE_LINE
    mapped = regular_activity_id_map().get(activity_key(name))
    if mapped:
        return mapped
    inline_id = re.match(r"\s*(\d{5,7})[:：]\s*([^\n]+)", raw)
    if inline_id:
        inline_name = normalize_mapping_text(f"{inline_id.group(1)}:{inline_id.group(2)}")
        return normalize_marmot_package_line(inline_name)[0]
    return name


def duration_for(name: str, raw: str) -> tuple[str, int | None]:
    if "功勋商店" in name:
        return "10年", None
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith(("时间：", "开启时间：")):
            continue
        explicit_duration = re.search(r"[（(]\s*(\d+)\s*天\s*[)）]", line)
        if explicit_duration:
            days = int(explicit_duration.group(1))
            return f"{days}天", days
        explicit_range = EXPLICIT_TIME_RANGE_RE.search(line)
        if explicit_range:
            start = datetime.strptime(explicit_range.group("start"), "%Y-%m-%d %H:%M:%S")
            end = datetime.strptime(explicit_range.group("end"), "%Y-%m-%d %H:%M:%S")
            days = round((end - start).total_seconds() / 86400)
            if days > 0:
                return f"{days}天", days
    for key, label, days in DURATIONS:
        if key in name or key in raw:
            return label, days
    return "未知", 1


def weeks_between(day: date, base: date) -> int | None:
    delta_days = (day - base).days
    if delta_days % 7:
        return None
    return delta_days // 7


def cycles_between(day: date, base: date, days: int) -> int | None:
    delta_days = (day - base).days
    if delta_days % days:
        return None
    return delta_days // days


def rotating_recharge_server(start_day: date) -> str | None:
    cycles = cycles_between(start_day, date(2026, 6, 15), 14)
    if cycles is None:
        return None
    return f"S1-S{854 + cycles * 2}"


def evolution_recharge_server_text(raw: str, start_day: date | None = None) -> str:
    source_server = raw_server_text(raw, start_day)
    return "\n".join(
        [
            *EVOLUTION_RECHARGE_ACTIVITY_LINES,
            "服务器：平台设置全服，实际开启读取配置",
            EVOLUTION_RECHARGE_RANGE_ACTIVITY_LINE,
            f"服务器：{source_server}",
        ]
    )


def computed_server_text(raw: str, start_day: date) -> str | None:
    name = activity_name(raw)

    if name == "VIP商店":
        weeks = weeks_between(start_day, date(2026, 6, 20))
        if weeks is not None:
            return f"S1-S{855 + weeks}"

    if name in {"万物新生", "潮起潮落", "旱季来临", "回归自然"}:
        weeks = weeks_between(start_day, date(2026, 6, 16))
        if weeks is not None and weeks >= 0:
            return f"S1-S{852 + weeks}"

    if name == "土拨鼠":
        cycles = cycles_between(start_day, date(2026, 6, 14), 14)
        if cycles is not None:
            return f"S1-S{854 + cycles * 2}"

    if name == "延长功勋商店 / 功勋商店":
        weeks = weeks_between(start_day, date(2026, 6, 15))
        if weeks is not None:
            return f"S{854 + weeks}"

    if name == "战斗礼包 / 最强限定：战斗特供":
        return "全服"

    if name == "进化连冲":
        return evolution_recharge_server_text(raw, start_day)

    if name in {"新野怪连储 & 7充5", "新变异连储 & 7充5 / 随心储"}:
        return rotating_recharge_server(start_day)

    if name == "联盟远征":
        weeks = weeks_between(start_day, date(2026, 6, 15))
        if weeks is not None:
            return f"S1-S{854 + weeks}"

    if name == "本服联盟GVE":
        weeks = weeks_between(start_day, date(2026, 6, 22))
        if weeks is not None:
            return f"S{857 + weeks}"

    if name == "跨服联盟GVE / 通服跨服联盟GVE":
        weeks = weeks_between(start_day, date(2026, 6, 15))
        if weeks is not None:
            server = 855 + weeks
            if "通服跨服联盟GVE" in raw:
                return f"S{server}，S1-S{853 + weeks}"
            return f"S{server}"

    return None


def raw_server_text(raw: str, start_day: date | None = None) -> str:
    scope_raw = activity_scope_text(raw)
    raw_one_line = " ".join(scope_raw.split())
    if re.search(r"服务器[:：]\s*全服", raw_one_line):
        return "全服"
    if any(re.match(r"全服\s*(?:[，,。;；]|$)", line.strip()) for line in raw.splitlines()):
        return "全服"

    explicit_servers = []
    for line in scope_raw.splitlines():
        line = line.strip()
        if not line.startswith("服务器"):
            continue
        server_value = re.sub(r"^服务器[:：]\s*", "", line)
        server_value = re.sub(r"^服务器[:：]\s*", "", server_value)
        for item in re.findall(r"S\s*\d+\s*[-~～—–]+\s*S?\s*(?:xxx|\d+)|S\s*\d+|S\s*xxx|(?<![\d.])1\s*[-~～—–]+\s*(?:xxx|XXX|\d+)", server_value, re.I):
            explicit_servers.append(normalize_server(item))
    if explicit_servers:
        return "，".join(dict.fromkeys(explicit_servers))

    if "功勋商店" in raw:
        merit = re.search(r"功勋商店\s*(\d+|xxx)", raw_one_line, re.I)
        if merit:
            return f"S{merit.group(1)}"

    if "黑骑士" in raw:
        client = re.search(r"客户端\s*(S?\d+\s*[-~～]\s*S?\d+|S?\d+)", raw_one_line)
        mini = re.search(r"小程序\s*(S?\d+\s*[-~～]\s*S?\d+|S?\d+)", raw_one_line)
        parts = []
        if client:
            parts.append(f"客户端 {normalize_server(client.group(1))}")
        if mini:
            parts.append(f"小程序 {normalize_server(mini.group(1))}")
        if parts:
            return "；".join(parts)

    # 通服跨服联盟GVE：范围之外还有一个单独的通服服务器（如 "通服跨服联盟GVE S859 ... S1-S857" → S1-S857，S859）
    if "通服跨服联盟GVE" in raw_one_line:
        single = re.search(r"通服跨服联盟GVE\s*S?(\d+)", raw_one_line, re.I)
        ranges = re.findall(r"S\s*\d+\s*[-~～—–]+\s*S?\s*(?:xxx|\d+)", raw_one_line, re.I)
        parts = [normalize_server(item) for item in ranges]
        if single:
            parts.append(f"S{single.group(1)}")
        if parts:
            return "，".join(dict.fromkeys(parts))

    # 本服/跨服联盟 GVE 的排期表用“开 S875”标记本批次服务器。
    if "联盟GVE" in raw_one_line:
        single = re.search(r"联盟GVE\s*开\s*S?(\d+)", raw_one_line, re.I)
        if single:
            return f"S{single.group(1)}"

    server_matches = re.findall(r"S\s*\d+\s*[-~～—–]+\s*S?\s*(?:xxx|\d+)|S\s*xxx", raw_one_line, re.I)
    if server_matches:
        return "，".join(dict.fromkeys(normalize_server(item) for item in server_matches))

    range_matches = re.findall(r"(?<![\d.])1\s*[-~～—–]+\s*(?:xxx|XXX|\d+)", raw_one_line)
    if range_matches:
        return "，".join(dict.fromkeys(normalize_server(item) for item in range_matches))

    bracket = re.search(r"【([^】]*\d+\s*[-~～]\s*\d+[^】]*)】", raw_one_line)
    if bracket:
        return bracket.group(1).strip()

    if start_day is not None:
        computed = computed_server_text(raw, start_day)
        if computed:
            return computed

    return "排期表未标明"


def server_text(raw: str, start_day: date | None = None) -> str:
    if activity_name(raw) == "进化连冲":
        return evolution_recharge_server_text(raw, start_day)
    return raw_server_text(raw, start_day)


def normalize_server(value: str) -> str:
    value = value.strip().replace("～", "-").replace("~", "-").replace("—", "-").replace("–", "-")
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"-+", "-", value)
    value = re.sub(r"^1-", "S1-S", value)
    value = re.sub(r"^1-", "S1-S", value, flags=re.I)
    value = re.sub(r"(?i)^S(\d+)-(\d+|xxx)$", r"S\1-S\2", value)
    value = re.sub(r"(?i)^S(\d+)-S?(\d+|xxx)$", r"S\1-S\2", value)
    value = re.sub(r"(?i)^Sxxx$", "Sxxx", value)
    return value


def time_range(start_day: date, duration_label: str, days: int | None, name: str = "") -> str:
    start_hour = 8
    start_minute = 15 if name in EIGHT_FIFTEEN_ACTIVITIES else 0
    if name in NINE_O_CLOCK_ACTIVITIES:
        start_hour = 9
    start = datetime(start_day.year, start_day.month, start_day.day, start_hour, start_minute, 0)
    if days is None:
        end = datetime(start_day.year + 10, start_day.month, start_day.day, 7, 59, 59) + timedelta(days=1)
    elif name in EIGHT_FIFTEEN_ACTIVITIES or name in NINE_O_CLOCK_ACTIVITIES:
        # 特殊首日开启时间只影响开始时刻，结束日仍按标准 07:59:59 结束。
        end = datetime(start_day.year, start_day.month, start_day.day, 7, 59, 59) + timedelta(days=days)
    else:
        end = start + timedelta(days=days) - timedelta(seconds=1)
    return f"{start:%Y-%m-%d %H:%M:%S} ~ {end:%Y-%m-%d %H:%M:%S}（{duration_label}） UTC+8"


def display_server_group(value: str) -> str:
    return value.replace("-", "~")


def migration_package_setup_lines(item: Reminder) -> list[str]:
    # 礼包在迁徙开启周的前一周周三 08:00 开始，持续 8 天。
    # 从活动所在周推导，避免设置日因休息日提前后带偏礼包时间。
    package_start_day = week_monday(item.start_day) - timedelta(days=5)
    return [
        MIGRATION_PACKAGE_LINE,
        "设置礼包+分组",
        f"时间：{time_range(package_start_day, f'{MIGRATION_PACKAGE_DAYS}天', MIGRATION_PACKAGE_DAYS)}",
        f"服务器范围：{display_server_group(server_text(item.raw, item.start_day))}",
        "新服不自动开启，每日刷新，Pop3",
    ]


def migration_activity_setup_lines(item: Reminder) -> list[str]:
    duration_label, days = duration_for("区域迁徙", item.raw)
    days = days or 3
    start = datetime(item.start_day.year, item.start_day.month, item.start_day.day, 9, 0, 0)
    end = datetime(item.start_day.year, item.start_day.month, item.start_day.day, 7, 59, 59) + timedelta(days=days)
    server = server_text(item.raw, item.start_day)
    group = display_server_group(server)
    if server == "排期表未标明":
        scope_line = "范围：S1，排期表未标明"
    else:
        scope_line = f"范围：S1，{group}；{group}为1组"
    return [
        "活动预设+公布分组",
        display_activity_name(item.raw),
        f"时间：{start:%Y-%m-%d %H:%M:%S} - {end:%Y-%m-%d %H:%M:%S} UTC+8【{duration_label}】",
        scope_line,
        "备注：",
        "1. 北京时间09:00:00开启，避免跨天结算问题",
        "2. 1服确认已选，分组已设置",
    ]


def direct_detail_lines(detail_raw: str) -> list[str] | None:
    title = inline_direct_title(detail_raw)
    if not title:
        return None

    title = normalize_marmot_package_line(title)[0]
    lines = normalize_marmot_package_lines(nonempty_lines(detail_raw))
    return [title, lines[0], *lines[2:]]


def custom_reminder_lines(item: Reminder) -> list[str] | None:
    if activity_name(item.raw) == "区域迁徙" and item.action == "设置礼包+分组":
        return direct_detail_lines(item.detail_raw) or migration_package_setup_lines(item)

    if activity_name(item.raw) == "区域迁徙" and item.action == "设置活动+公布分组":
        return migration_activity_setup_lines(item)

    if item.detail_raw:
        return direct_detail_lines(item.detail_raw)

    return direct_detail_lines(item.raw)


def compact_one_day_range(start_day: date) -> str:
    start = datetime(start_day.year, start_day.month, start_day.day, 8, 0, 0)
    end = start + timedelta(days=1) - timedelta(seconds=1)
    return f"{start:%Y-%m-%d %H:%M:%S}~{end:%Y-%m-%d %H:%M:%S}"


def marmot_shield_mail_text(start_day: date) -> str:
    active_range = compact_one_day_range(start_day)
    mail_time = datetime(start_day.year, start_day.month, start_day.day, 16, 0, 11) - timedelta(days=1)
    lines = [
        "土拨鼠服：",
        MARMOT_PACKAGE_LINE,
        f"时间：{active_range} UTC+8",
        "新服不自动开启，每日刷新 pop2",
        f"区域征战服：保护罩【{active_range} UTC+8】定时24h【赛季外，区域征战范围服 】",
        f"邮件，赛季外，定时：{mail_time:%Y-%m-%d %H:%M:%S}",
        *MARMOT_MAIL_ITEMS,
    ]
    return "\n".join(lines)


def labeled_text(label: str, value: str) -> str:
    if "\n" in value:
        return f"{label}：\n{value}"
    return f"{label}：{value}"


def render(reminders: list[Reminder], target: date) -> str:
    todays = [item for item in reminders if item.setup_day == target]
    todays.sort(key=lambda item: (item.start_day, activity_name(item.raw), item.raw))

    header = f"{target:%Y-%m-%d} 今日需要设置的活动"
    if not todays:
        return f"{header}\n\n今天没有需要设置的活动。\n"

    chunks = [header]
    for item in todays:
        variants = activity_variant_blocks(item.raw)
        if len(variants) > 1:
            for variant in variants:
                variant_item = Reminder(item.setup_day, item.start_day, item.action, variant, item.detail_raw)
                rendered_variant = render([variant_item], target)
                chunks.append(rendered_variant.split("\n\n", 1)[1].rstrip("\n"))
            continue

        custom_lines = custom_reminder_lines(item)
        if custom_lines:
            chunks.append("\n".join(custom_lines))
            continue

        if is_marmot_shield_mail(item.raw):
            chunks.append(marmot_shield_mail_text(item.start_day))
            continue

        name = display_activity_name(item.raw)
        note = activity_note(item.raw)
        if note:
            name = f"{name}{note}"
        base_name = activity_name(item.raw)
        duration_label, days = duration_for(base_name, item.raw)
        action_line = "" if item.action == "设置活动" else f"{item.action}\n"
        server = server_text(item.raw, item.start_day)
        server_line = server if base_name == "进化连冲" else labeled_text("服务器", server)
        chunk_lines = [
            name,
            f"{action_line}开始时间~结束时间",
            server_line,
            f"时间：{time_range(item.start_day, duration_label, days, base_name)}",
        ]
        for display, details in generic_package_blocks(item.raw):
            chunk_lines.append("配套礼包：")
            chunk_lines.extend(display)
            chunk_lines.extend(details)
        chunks.append("\n".join(chunk_lines))
    return "\n\n".join(chunks) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="生成每日活动设置提醒")
    parser.add_argument("--date", help="指定提醒日期，例如 2026-06-08")
    args = parser.parse_args()

    target = parse_query_date(args.date)
    text = render(load_reminders(), target)
    OUTPUT.write_text(text, encoding="utf-8")
    print(text)
    print(f"已写入：{OUTPUT}")


if __name__ == "__main__":
    main()
