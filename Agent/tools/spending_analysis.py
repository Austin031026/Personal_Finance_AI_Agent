#!/usr/bin/env python3
"""Weekly spending analysis for the shared JSON ledger."""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "shared_data"
DEFAULT_GROUPS_PATH = ROOT / "shared_finance" / "category_groups.json"
TIMEZONE = "Asia/Hong_Kong"


DEFAULT_GROUPS = [
    {"name": "饮食", "categories": ["餐饮"], "keywords": ["早餐", "午饭", "晚饭", "食堂", "外卖", "奶茶", "咖啡", "聚餐", "大餐"]},
    {"name": "通勤出行", "categories": ["交通"], "keywords": ["地铁", "公交", "打车", "高德", "滴滴", "共享单车"]},
    {"name": "购物", "categories": ["生活用品", "数码", "服饰"], "keywords": ["手机", "电脑", "耳机", "衣服", "鞋", "日用品", "超市"]},
    {"name": "学习成长", "categories": ["学习"], "keywords": ["教材", "书", "课程", "打印", "考试"]},
    {"name": "社交娱乐", "categories": ["娱乐", "社交礼物"], "keywords": ["电影", "游戏", "礼物", "请客", "聚会"]},
    {"name": "工具订阅", "categories": ["AI工具"], "keywords": ["deepseek", "openai", "chatgpt", "api", "服务器", "云服务"]},
    {"name": "金融投资", "categories": ["基金"], "keywords": ["基金", "定投"]},
    {"name": "未分类", "categories": ["未分类"], "keywords": []},
]


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)
    groups = load_groups(Path(args.groups_path or os.environ.get("SPENDING_GROUPS_PATH") or DEFAULT_GROUPS_PATH))
    as_of = parse_date(args.as_of) if args.as_of else today()

    if args.command == "compare":
        report = build_compare_report(data_dir, groups, as_of, use_demo_previous=args.use_demo_previous)
        if args.save:
            path = save_report(data_dir, report)
            report["savedTo"] = str(path)
        output_report(report, args.format)
        return 0

    if args.command == "weekly":
        offset = 0 if args.period == "current" else -1
        start, end = week_bounds(as_of, offset)
        entries = entries_for_period(data_dir, start, end)
        demo_used = False
        if args.period == "previous" and args.use_demo_previous and not entries:
            entries = entries_for_period(data_dir, start, end, demo_only=True)
            demo_used = bool(entries)
        previous_entries = []
        if args.compare_previous:
            previous_start, previous_end = week_bounds(as_of, offset - 1)
            previous_entries = entries_for_period(data_dir, previous_start, previous_end)
        report = build_weekly_report(entries, groups, start, end, previous_entries=previous_entries, demo_used=demo_used, income_entries=load_income_entries(data_dir))
        if args.save:
            path = save_report(data_dir, report)
            report["savedTo"] = str(path)
        output_report(report, args.format)
        return 0

    parser.print_help()
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyze weekly spending by report groups.")
    parser.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data.")
    parser.add_argument("--groups-path", default="", help="Category group mapping path.")
    subparsers = parser.add_subparsers(dest="command")

    compare = subparsers.add_parser("compare", help="Compare current week with the previous week.")
    compare.add_argument("--as-of", default="", help="Date in YYYY-MM-DD. Defaults to today.")
    compare.add_argument("--format", choices=("qq", "json", "markdown"), default="qq")
    compare.add_argument("--use-demo-previous", action="store_true", help="Use shared_data/demo_previous_week.json if the previous week has no real entries.")
    compare.add_argument("--save", action="store_true", help="Save report JSON under shared_data/reports/weekly/.")

    weekly = subparsers.add_parser("weekly", help="Analyze one week.")
    weekly.add_argument("--period", choices=("current", "previous"), default="current")
    weekly.add_argument("--as-of", default="", help="Date in YYYY-MM-DD. Defaults to today.")
    weekly.add_argument("--format", choices=("qq", "json", "markdown"), default="qq")
    weekly.add_argument("--use-demo-previous", action="store_true", help="Use shared_data/demo_previous_week.json when period=previous and no real entries exist.")
    weekly.add_argument("--compare-previous", action="store_true", help="Compare this period with the week before it.")
    weekly.add_argument("--save", action="store_true", help="Save report JSON under shared_data/reports/weekly/.")
    return parser


def build_compare_report(data_dir: Path, groups: list[dict], as_of: date, use_demo_previous: bool = False) -> dict:
    current_start, current_end = week_bounds(as_of, 0)
    previous_start, previous_end = week_bounds(as_of, -1)
    current_entries = entries_for_period(data_dir, current_start, current_end)
    previous_entries = entries_for_period(data_dir, previous_start, previous_end)
    demo_used = False
    if use_demo_previous and not previous_entries:
        previous_entries = entries_for_period(data_dir, previous_start, previous_end, demo_only=True)
        demo_used = bool(previous_entries)

    incomes = load_income_entries(data_dir)
    report = build_weekly_report(current_entries, groups, current_start, current_end, previous_entries=previous_entries, demo_used=demo_used, income_entries=incomes)
    report["type"] = "weekly_compare"
    report["previousPeriod"] = summarize_period(previous_entries, groups, previous_start, previous_end, incomes)
    report["comparison"] = compare_periods(report["period"], report["previousPeriod"])
    report["insights"] = build_compare_insights(report)
    report["qqText"] = format_compare_qq(report)
    return report


def build_weekly_report(entries: list[dict], groups: list[dict], start: date, end: date, previous_entries: list[dict] | None = None, demo_used: bool = False, income_entries: list[dict] | None = None) -> dict:
    income_entries = income_entries or []
    period = summarize_period(entries, groups, start, end, income_entries)
    report = {
        "type": "weekly",
        "generatedAt": now_iso(),
        "period": period,
        "demoDataUsed": demo_used,
        "insights": build_weekly_insights(period),
    }
    if previous_entries is not None:
        previous_start = start - timedelta(days=7)
        previous_end = start
        previous = summarize_period(previous_entries, groups, previous_start, previous_end, income_entries)
        report["previousPeriod"] = previous
        report["comparison"] = compare_periods(period, previous)
    report["qqText"] = format_weekly_qq(report)
    return report


def summarize_period(entries: list[dict], groups: list[dict], start: date, end: date, income_entries: list[dict] | None = None) -> dict:
    income_entries = income_entries or []
    valid = [entry for entry in entries if amount(entry) > 0]
    total = round(sum(amount(entry) for entry in valid), 2)
    days = max((end - start).days, 1)
    group_items = summarize_groups(valid, groups, total)
    category_items = summarize_categories(valid, total)
    daily_items = summarize_daily(valid, start, end)
    related_reimbursements = reimbursements_for_expenses(income_entries, valid)
    big_items = detect_big_items(valid, total, related_reimbursements)
    income_summary = summarize_income_records(income_entries, start, end)
    return {
        "label": f"{start.isoformat()} 至 {(end - timedelta(days=1)).isoformat()}",
        "start": start.isoformat(),
        "endExclusive": end.isoformat(),
        "entryCount": len(valid),
        "total": total,
        "netAfterLinkedReimbursements": round(total - sum(min(item.get("reimbursedAmount", 0.0), item.get("amount", 0.0)) for item in compact_reimbursed_entries(valid, related_reimbursements)), 2),
        "reimbursementSurplus": round(sum(item.get("reimbursementSurplus", 0.0) for item in compact_reimbursed_entries(valid, related_reimbursements)), 2),
        "dailyAverage": round(total / days, 2),
        "groups": group_items,
        "categories": category_items,
        "daily": daily_items,
        "income": income_summary,
        "bigItems": big_items,
        "uncertainEntries": [compact_entry(entry) for entry in valid if is_uncertain(entry)],
    }


def summarize_groups(entries: list[dict], groups: list[dict], total: float) -> list[dict]:
    buckets: dict[str, dict] = {}
    for entry in entries:
        group = group_for_entry(entry, groups)
        item = buckets.setdefault(group, {"name": group, "amount": 0.0, "count": 0, "entries": []})
        item["amount"] += amount(entry)
        item["count"] += 1
        item["entries"].append(compact_entry(entry))
    result = []
    for item in buckets.values():
        value = round(item["amount"], 2)
        result.append({
            "name": item["name"],
            "amount": value,
            "percent": percent(value, total),
            "count": item["count"],
            "topEntries": sorted(item["entries"], key=lambda entry: entry["amount"], reverse=True)[:3],
        })
    return sorted(result, key=lambda item: item["amount"], reverse=True)


def summarize_categories(entries: list[dict], total: float) -> list[dict]:
    buckets: dict[str, dict] = {}
    for entry in entries:
        category = str(entry.get("category") or "未分类")
        item = buckets.setdefault(category, {"category": category, "amount": 0.0, "count": 0})
        item["amount"] += amount(entry)
        item["count"] += 1
    result = []
    for item in buckets.values():
        value = round(item["amount"], 2)
        result.append({"category": item["category"], "amount": value, "percent": percent(value, total), "count": item["count"]})
    return sorted(result, key=lambda item: item["amount"], reverse=True)


def summarize_daily(entries: list[dict], start: date, end: date) -> list[dict]:
    totals: dict[str, float] = {}
    current = start
    while current < end:
        totals[current.isoformat()] = 0.0
        current += timedelta(days=1)
    for entry in entries:
        day = entry_day(entry)
        if day in totals:
            totals[day] += amount(entry)
    return [{"date": day, "amount": round(value, 2)} for day, value in totals.items()]


def detect_big_items(entries: list[dict], total: float, related_reimbursements: dict[str, list[dict]] | None = None) -> list[dict]:
    related_reimbursements = related_reimbursements or {}
    threshold = max(120.0, total * 0.3 if total else 0)
    items = []
    for entry in entries:
        value = amount(entry)
        category = str(entry.get("category") or "")
        raw = str(entry.get("rawText") or "")
        is_social_meal = category == "餐饮" and value >= 150
        is_shopping = category in {"数码", "服饰", "生活用品"} and value >= 200
        if value >= threshold or is_social_meal or is_shopping:
            reason = "大额支出"
            if is_social_meal:
                reason = "餐饮/社交大额"
            if is_shopping:
                reason = "购物大额"
            compact = {**compact_entry(entry), "reason": reason, "rawText": raw}
            attach_reimbursement(compact, related_reimbursements.get(str(entry.get("id") or ""), []))
            items.append(compact)
    return sorted(items, key=lambda item: item["amount"], reverse=True)[:5]


def compare_periods(current: dict, previous: dict) -> dict:
    current_total = current["total"]
    previous_total = previous["total"]
    delta = round(current_total - previous_total, 2)
    rate = None
    if previous_total > 0:
        rate = round(delta / previous_total * 100, 1)
    group_deltas = []
    previous_groups = {item["name"]: item for item in previous.get("groups", [])}
    current_groups = {item["name"]: item for item in current.get("groups", [])}
    for name in sorted(set(previous_groups) | set(current_groups)):
        now_value = current_groups.get(name, {}).get("amount", 0.0)
        before_value = previous_groups.get(name, {}).get("amount", 0.0)
        item_delta = round(now_value - before_value, 2)
        item_rate = round(item_delta / before_value * 100, 1) if before_value > 0 else None
        group_deltas.append({"name": name, "current": now_value, "previous": before_value, "delta": item_delta, "deltaPercent": item_rate})
    group_deltas.sort(key=lambda item: abs(item["delta"]), reverse=True)
    return {"delta": delta, "deltaPercent": rate, "groupDeltas": group_deltas}


def build_weekly_insights(period: dict) -> list[str]:
    insights = []
    if period["total"] <= 0:
        return ["这一周还没有可分析的消费流水。"]
    top_group = period["groups"][0] if period["groups"] else None
    if top_group:
        insights.append(f"{top_group['name']}是最大支出项，占比 {top_group['percent']:.1f}%。")
    for item in period["bigItems"][:2]:
        if item.get("reimbursedAmount", 0.0) > 0:
            insights.append(f"大额提醒：{item['title']} {money(item['amount'])}，{reimbursement_phrase(item)}。")
        else:
            insights.append(f"大额提醒：{item['title']} {money(item['amount'])}，属于{item['reason']}。")
    if period["uncertainEntries"]:
        insights.append("有未分类或低置信度记录，建议补充用途，避免周报失真。")
    return insights


def build_compare_insights(report: dict) -> list[str]:
    insights = build_weekly_insights(report["period"])
    comparison = report["comparison"]
    previous = report["previousPeriod"]
    if previous["total"] > 0:
        trend = "增加" if comparison["delta"] > 0 else "减少"
        insights.insert(0, f"本周较上周{trend} {money(abs(comparison['delta']))}。")
    for item in comparison["groupDeltas"][:3]:
        if abs(item["delta"]) >= 50:
            direction = "增加" if item["delta"] > 0 else "减少"
            insights.append(f"{item['name']}较上周{direction} {money(abs(item['delta']))}。")
    for item in previous.get("bigItems", [])[:2]:
        if item.get("reimbursedAmount", 0.0) > 0:
            insights.append(f"上周大头：{item['title']} {money(item['amount'])}，{reimbursement_phrase(item)}。")
        else:
            insights.append(f"上周大头：{item['title']} {money(item['amount'])}，{item['reason']}。")
    return dedupe(insights)[:6]


def format_compare_qq(report: dict) -> str:
    period = report["period"]
    previous = report["previousPeriod"]
    comparison = report["comparison"]
    demo_note = "（上周使用模拟数据）" if report.get("demoDataUsed") else ""
    trend = compare_text(comparison)
    lines = [
        "📊 本周消费对比" + demo_note,
        f"本周：{money(period['total'])}；上周：{money(previous['total'])}；{trend}",
        "本周结构：" + format_group_line(period["groups"]),
    ]
    if previous["bigItems"]:
        lines.append("上周大头：" + "；".join(format_big_item(item) for item in previous["bigItems"][:2]))
    if period["bigItems"]:
        lines.append("本周大头：" + "；".join(format_big_item(item) for item in period["bigItems"][:2]))
    if period.get("income", {}).get("total", 0.0) > 0:
        lines.append("本周收入/报销：" + format_income_line(period["income"]))
    if period["uncertainEntries"]:
        lines.append(f"待确认：有 {len(period['uncertainEntries'])} 条未分类/低置信度记录，建议补用途。")
    suggestion = choose_compare_suggestion(report)
    if suggestion:
        lines.append("建议：" + suggestion)
    return "\n".join(lines)


def format_weekly_qq(report: dict) -> str:
    period = report["period"]
    demo_note = "（模拟数据）" if report.get("demoDataUsed") else ""
    lines = [
        "📊 周消费分析" + demo_note,
        f"周期：{period['label']}",
        f"总支出：{money(period['total'])}，日均 {money(period['dailyAverage'])}，{period['entryCount']} 笔。",
        "结构：" + format_group_line(period["groups"]),
    ]
    if period["bigItems"]:
        lines.append("大额：" + "；".join(format_big_item(item) for item in period["bigItems"][:3]))
    if period.get("income", {}).get("total", 0.0) > 0:
        lines.append("本周收入/报销：" + format_income_line(period["income"]))
    if period["uncertainEntries"]:
        lines.append(f"待确认：{len(period['uncertainEntries'])} 条记录可能影响分类。")
    return "\n".join(lines)


def format_group_line(groups: list[dict]) -> str:
    if not groups:
        return "暂无消费结构。"
    return "；".join(f"{item['name']} {money(item['amount'])}({item['percent']:.1f}%)" for item in groups[:4])


def format_big_item(item: dict) -> str:
    base = f"{item['title']} {money(item['amount'])}"
    if item.get("reimbursedAmount", 0.0) > 0:
        base += f"（{reimbursement_phrase(item)}）"
    return base


def reimbursement_phrase(item: dict) -> str:
    if item.get("reimbursementSurplus", 0.0) > 0:
        return f"已报销 {money(item['reimbursedAmount'])}，覆盖原支出后多 {money(item['reimbursementSurplus'])}"
    return f"已报销 {money(item['reimbursedAmount'])}，净影响 {money(item['netAmount'])}"


def format_income_line(summary: dict) -> str:
    categories = summary.get("categories") or []
    if not categories:
        return money(summary.get("total", 0.0))
    top = "；".join(f"{item['category']} {money(item['amount'])}" for item in categories[:3])
    return f"{money(summary.get('total', 0.0))}（{top}）"


def compare_text(comparison: dict) -> str:
    delta = comparison["delta"]
    if delta == 0:
        return "与上周持平"
    direction = "多" if delta > 0 else "少"
    rate = comparison.get("deltaPercent")
    rate_text = f"，{rate:+.1f}%" if rate is not None else ""
    return f"较上周{direction} {money(abs(delta))}{rate_text}"


def choose_compare_suggestion(report: dict) -> str:
    period = report["period"]
    previous = report["previousPeriod"]
    if period["uncertainEntries"]:
        return "先补齐未分类记录，再看占比会更准。"
    if previous.get("bigItems"):
        if any(item.get("reimbursedAmount", 0.0) > 0 for item in previous.get("bigItems", [])):
            return "报销已单独入账，消费结构仍按原始支出看；净影响可参考括号里的金额。"
        return "大额购物/聚餐建议单独标记，避免和日常饭费混在一起。"
    if period.get("groups"):
        top_group = period["groups"][0]
        return f"本周重点关注{top_group['name']}，它占了 {top_group['percent']:.1f}%。"
    return ""


def output_report(report: dict, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif output_format == "markdown":
        print(report.get("qqText", ""))
    else:
        print(report.get("qqText", ""))


def save_report(data_dir: Path, report: dict) -> Path:
    start = parse_date(report["period"]["start"])
    iso_year, iso_week, _ = start.isocalendar()
    target = data_dir / "reports" / "weekly" / f"{iso_year}-W{iso_week:02d}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def entries_for_period(data_dir: Path, start: date, end: date, demo_only: bool = False) -> list[dict]:
    entries = load_demo_entries(data_dir) if demo_only else load_ledger_entries(data_dir)
    return [entry for entry in dedupe_entries(entries) if start <= entry_date(entry) < end]


def load_ledger_entries(data_dir: Path) -> list[dict]:
    daily_dir = data_dir / "ledger_daily"
    if daily_dir.exists():
        entries = []
        for path in sorted(daily_dir.glob("*.json")):
            entries.extend(read_json(path, []))
        if entries:
            return entries
    return read_json(data_dir / "ledger.json", [])


def load_demo_entries(data_dir: Path) -> list[dict]:
    return read_json(data_dir / "demo_previous_week.json", [])


def load_income_entries(data_dir: Path) -> list[dict]:
    monthly_dir = data_dir / "income_monthly"
    if monthly_dir.exists():
        entries = []
        for path in sorted(monthly_dir.glob("*.json")):
            value = read_json(path, [])
            if isinstance(value, list):
                entries.extend(value)
        if entries:
            return dedupe_entries(entries)
    value = read_json(data_dir / "income.json", [])
    return dedupe_entries(value if isinstance(value, list) else [])


def summarize_income_records(incomes: list[dict], start: date, end: date) -> dict:
    valid = [item for item in incomes if start <= income_date(item) < end and amount(item) > 0]
    total = round(sum(amount(item) for item in valid), 2)
    categories: dict[str, dict] = {}
    for item in valid:
        category = str(item.get("category") or "其他收入")
        bucket = categories.setdefault(category, {"category": category, "amount": 0.0, "count": 0})
        bucket["amount"] += amount(item)
        bucket["count"] += 1
    category_items = []
    for bucket in categories.values():
        value = round(bucket["amount"], 2)
        category_items.append({"category": bucket["category"], "amount": value, "count": bucket["count"], "percent": percent(value, total)})
    category_items.sort(key=lambda item: item["amount"], reverse=True)
    return {
        "total": total,
        "count": len(valid),
        "categories": category_items,
        "reimbursements": [compact_income(item) for item in valid if str(item.get("category") or "") in {"报销", "退款"}],
    }


def reimbursements_for_expenses(incomes: list[dict], entries: list[dict]) -> dict[str, list[dict]]:
    entry_ids = {str(entry.get("id") or "") for entry in entries}
    related: dict[str, list[dict]] = {}
    for item in incomes:
        expense_id = str(item.get("relatedExpenseId") or "")
        if expense_id and expense_id in entry_ids and amount(item) > 0:
            related.setdefault(expense_id, []).append(item)
    return related


def attach_reimbursement(item: dict, reimbursements: list[dict]) -> None:
    reimbursed = round(sum(amount(record) for record in reimbursements), 2)
    if reimbursed <= 0:
        item["reimbursedAmount"] = 0.0
        item["netAmount"] = item["amount"]
        item["reimbursementSurplus"] = 0.0
        return
    item["reimbursedAmount"] = reimbursed
    item["netAmount"] = round(max(item["amount"] - reimbursed, 0.0), 2)
    item["reimbursementSurplus"] = round(max(reimbursed - item["amount"], 0.0), 2)
    item["reimbursements"] = [compact_income(record) for record in reimbursements]


def compact_reimbursed_entries(entries: list[dict], related_reimbursements: dict[str, list[dict]]) -> list[dict]:
    result = []
    for entry in entries:
        compact = compact_entry(entry)
        attach_reimbursement(compact, related_reimbursements.get(str(entry.get("id") or ""), []))
        if compact.get("reimbursedAmount", 0.0) > 0:
            result.append(compact)
    return result


def dedupe_entries(entries: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for entry in entries:
        entry_id = str(entry.get("id") or "")
        key = entry_id or json.dumps(entry, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


def load_groups(path: Path) -> list[dict]:
    value = read_json(path, {})
    groups = value.get("groups") if isinstance(value, dict) else None
    if not isinstance(groups, list) or not groups:
        return DEFAULT_GROUPS
    return groups


def group_for_entry(entry: dict, groups: list[dict]) -> str:
    category = str(entry.get("category") or "未分类")
    text = " ".join(str(entry.get(key) or "") for key in ("rawText", "merchant", "note")).lower()
    for group in groups:
        if category in set(group.get("categories") or []):
            return str(group.get("name") or "未分类")
    for group in groups:
        for keyword in group.get("keywords") or []:
            if str(keyword).lower() in text:
                return str(group.get("name") or "未分类")
    return "未分类"


def entry_date(entry: dict) -> date:
    raw = str(entry.get("createdAt") or "")
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return today()


def entry_day(entry: dict) -> str:
    return entry_date(entry).isoformat()


def amount(entry: dict) -> float:
    try:
        return round(float(entry.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def compact_entry(entry: dict) -> dict:
    raw = str(entry.get("rawText") or "").strip()
    title = raw.replace("付款截图确认：", "")[:24] or str(entry.get("category") or "消费")
    return {
        "id": entry.get("id", ""),
        "date": entry_day(entry),
        "title": title,
        "amount": amount(entry),
        "category": entry.get("category", "未分类"),
        "merchant": entry.get("merchant", ""),
        "source": entry.get("source", ""),
    }


def compact_income(item: dict) -> dict:
    return {
        "id": item.get("id", ""),
        "date": income_date(item).isoformat(),
        "title": str(item.get("rawText") or item.get("category") or "收入")[:24],
        "amount": amount(item),
        "category": item.get("category", "其他收入"),
        "payer": item.get("payer", ""),
        "relatedExpenseId": item.get("relatedExpenseId", ""),
    }


def income_date(item: dict) -> date:
    raw = str(item.get("createdAt") or "")
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return today()


def is_uncertain(entry: dict) -> bool:
    category = str(entry.get("category") or "")
    confidence = entry.get("confidence")
    try:
        confidence_value = float(confidence)
    except (TypeError, ValueError):
        confidence_value = 1.0
    return category in {"", "未分类"} or confidence_value < 0.5


def week_bounds(as_of: date, offset: int) -> tuple[date, date]:
    monday = as_of - timedelta(days=as_of.weekday())
    start = monday + timedelta(days=offset * 7)
    return start, start + timedelta(days=7)


def today() -> date:
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo(TIMEZONE)).date()
    return datetime.now().date()


def now_iso() -> str:
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo(TIMEZONE)).isoformat(timespec="seconds")
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_date(value: str) -> date:
    return date.fromisoformat(value.strip())


def percent(value: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return round(value / total * 100, 1)


def money(value: float) -> str:
    return f"{float(value):.2f} 元"


def dedupe(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def read_json(path: Path, default):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return default
    return json.loads(text)


if __name__ == "__main__":
    raise SystemExit(main())
