#!/usr/bin/env python3
"""Income and reimbursement memory tool backed by shared JSON files."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date, datetime
from pathlib import Path

from finance_memory import (
    data_lock,
    ensure_profile,
    load_entries as load_ledger_entries,
    load_profile,
    new_id,
    now_iso,
    parse_amount,
    parse_qq_message,
    rebuild_memory,
    read_json,
    write_json,
    write_ledger,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "shared_data"
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
MONEY_PATTERN = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(k|K|千|万|¥|￥|元|块|rmb|RMB)?")

INCOME_CATEGORIES = {"生活费", "报销", "兼职", "奖学金", "红包", "退款", "其他收入"}
EXPENSE_KEYWORDS = ("手机", "电脑", "mac", "Mac", "耳机", "自助", "大餐", "旅游", "旅行", "机票", "酒店", "衣服", "鞋")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)

    if args.command == "add":
        income, count = add_income(
            data_dir,
            text=args.text,
            qq_user=args.qq_user,
            nickname=args.nickname,
            amount=parse_float(args.amount),
            category=args.category,
            payer=args.payer,
            related_expense_id=args.related_expense_id,
            income_date=args.date,
            dry_run=args.dry_run,
        )
        payload = {
            "ok": True,
            "income": income,
            "count": count,
            "incomeFile": str(data_dir / "income.json"),
            "monthlyIncomeDir": str(monthly_income_dir(data_dir)),
            "reply": format_add_reply(income),
            "dryRun": args.dry_run,
        }
        output(payload, args.format)
        return 0

    if args.command == "add-pair":
        payload = add_expense_reimbursement_pair(
            data_dir,
            text=args.text,
            qq_user=args.qq_user,
            nickname=args.nickname,
            expense_amount=parse_float(args.expense_amount),
            income_amount_value=parse_float(args.income_amount),
            payer=args.payer,
            income_date=args.date,
            dry_run=args.dry_run,
            parser_mode=args.parser,
        )
        payload["incomeFile"] = str(data_dir / "income.json")
        payload["monthlyIncomeDir"] = str(monthly_income_dir(data_dir))
        payload["ledger"] = str(data_dir / "ledger.json")
        output(payload, args.format)
        return 0 if payload["ok"] else 1

    if args.command == "summary":
        month = args.month or today_month()
        payload = summarize_income(data_dir, month)
        output(payload, args.format)
        return 0

    if args.command == "sync-monthly":
        with data_lock(data_dir):
            incomes = load_incomes(data_dir)
            monthly = rebuild_monthly_incomes(data_dir, incomes)
        output({"ok": True, "incomeFile": str(data_dir / "income.json"), "monthlyIncomeDir": str(monthly_income_dir(data_dir)), "months": monthly}, args.format)
        return 0

    parser.print_help()
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write income/reimbursement records into shared JSON files.")
    parser.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data.")
    subparsers = parser.add_subparsers(dest="command")

    add = subparsers.add_parser("add", help="Parse and append one income or reimbursement record.")
    add.add_argument("--text", required=True, help="Income text, e.g. 爸妈报销了我买手机的3000元")
    add.add_argument("--amount", default="", help="Known income amount in CNY.")
    add.add_argument("--category", default="", help="生活费/报销/兼职/奖学金/红包/退款/其他收入.")
    add.add_argument("--payer", default="", help="Who paid this income, e.g. 父母.")
    add.add_argument("--related-expense-id", default="", help="Expense id this reimbursement/return is linked to.")
    add.add_argument("--date", default="", help="Income date YYYY-MM-DD. Defaults to now.")
    add.add_argument("--qq-user", default="", help="QQ user id or openid.")
    add.add_argument("--nickname", default="", help="QQ nickname.")
    add.add_argument("--format", choices=("qq", "json"), default="json")
    add.add_argument("--dry-run", action="store_true", help="Parse without writing income.json.")

    pair = subparsers.add_parser("add-pair", help="Append one expense and its reimbursement from the same user message.")
    pair.add_argument("--text", required=True, help="Text containing both expense and reimbursement, e.g. 买手机花了3299，爸妈报销3000.")
    pair.add_argument("--expense-amount", default="", help="Known expense amount in CNY.")
    pair.add_argument("--income-amount", default="", help="Known reimbursement amount in CNY.")
    pair.add_argument("--payer", default="", help="Who reimbursed it, e.g. 父母.")
    pair.add_argument("--date", default="", help="Income date YYYY-MM-DD. Defaults to now.")
    pair.add_argument("--qq-user", default="", help="QQ user id or openid.")
    pair.add_argument("--nickname", default="", help="QQ nickname.")
    pair.add_argument("--parser", choices=("auto", "llm", "rules"), default="auto")
    pair.add_argument("--format", choices=("qq", "json"), default="json")
    pair.add_argument("--dry-run", action="store_true", help="Parse without writing ledger.json or income.json.")

    summary = subparsers.add_parser("summary", help="Summarize income records for one month.")
    summary.add_argument("--month", default="", help="YYYY-MM. Defaults to current month.")
    summary.add_argument("--format", choices=("qq", "json"), default="qq")

    sync = subparsers.add_parser("sync-monthly", help="Rebuild monthly income JSON files from income.json.")
    sync.add_argument("--format", choices=("qq", "json"), default="json")
    return parser


def add_income(
    data_dir: Path,
    text: str,
    qq_user: str = "",
    nickname: str = "",
    amount: float = 0.0,
    category: str = "",
    payer: str = "",
    related_expense_id: str = "",
    income_date: str = "",
    dry_run: bool = False,
) -> tuple[dict, int]:
    text = text.strip()
    created_at = created_at_for_date(income_date)
    amount = amount if amount > 0 else infer_income_amount(text)
    category = normalize_category(category) or infer_category(text)
    payer = payer.strip() or infer_payer(text)

    entries = load_expenses(data_dir)
    related = find_related_expense(entries, related_expense_id=related_expense_id, text=text, income_amount=amount, income_month=created_at[:7])

    income = {
        "id": new_id(),
        "createdAt": created_at,
        "source": "qq",
        "channel": "qq",
        "userId": qq_user.strip(),
        "nickname": nickname.strip(),
        "parser": "income_rules",
        "rawText": text,
        "amount": round(amount, 2),
        "category": category,
        "payer": payer,
        "confidence": confidence_for_income(amount, category, related),
        "relatedExpenseId": related.get("id", "") if related else "",
        "relatedExpenseTitle": expense_title(related) if related else "",
        "relatedExpenseAmount": round(expense_amount(related), 2) if related else 0.0,
        "relatedExpenseDate": expense_date(related) if related else "",
        "note": build_note(category, related),
    }

    if dry_run:
        return income, 0

    with data_lock(data_dir):
        incomes = load_incomes(data_dir)
        incomes.append(income)
        write_incomes(data_dir, incomes)
        return income, len(incomes)


def add_expense_reimbursement_pair(
    data_dir: Path,
    text: str,
    qq_user: str = "",
    nickname: str = "",
    expense_amount: float = 0.0,
    income_amount_value: float = 0.0,
    payer: str = "",
    income_date: str = "",
    dry_run: bool = False,
    parser_mode: str = "auto",
) -> dict:
    text = text.strip()
    inferred = infer_pair_amounts(text)
    expense_amount = expense_amount if expense_amount > 0 else inferred["expenseAmount"]
    income_amount_value = income_amount_value if income_amount_value > 0 else inferred["incomeAmount"]
    if expense_amount <= 0 or income_amount_value <= 0:
        return {
            "ok": False,
            "error": "need both expense amount and reimbursement amount",
            "reply": "我看到了消费/报销的意思，但没稳定识别出两个金额。你可以说：买手机花了3299元，爸妈报销3000元。",
        }

    expense_text = infer_expense_text(text, inferred.get("expensePosition", -1))
    if not has_expense_context(expense_text):
        expense_text = text
    expense = parse_qq_message(expense_text, qq_user=qq_user, nickname=nickname, parser_mode=parser_mode, memory={})
    expense["amount"] = round(expense_amount, 2)
    expense["rawText"] = expense_text.strip() or text
    expense["pairedReimbursement"] = True
    expense["advice"] = trim_pair_advice(expense.get("advice"))

    created_at = created_at_for_date(income_date)
    income = {
        "id": new_id(),
        "createdAt": created_at,
        "source": "qq",
        "channel": "qq",
        "userId": qq_user.strip(),
        "nickname": nickname.strip(),
        "parser": "income_rules_pair",
        "rawText": text,
        "amount": round(income_amount_value, 2),
        "category": infer_category(text),
        "payer": payer.strip() or infer_payer(text),
        "confidence": 0.92,
        "relatedExpenseId": expense["id"],
        "relatedExpenseTitle": expense_title(expense),
        "relatedExpenseAmount": round(expense_amount, 2),
        "relatedExpenseDate": expense_date(expense),
        "note": build_note("报销", expense),
    }
    expense["relatedIncomeId"] = income["id"]

    if dry_run:
        return {
            "ok": True,
            "type": "expense_reimbursement_pair",
            "expense": expense,
            "income": income,
            "ledgerCount": 0,
            "incomeCount": 0,
            "reply": format_pair_reply(expense, income),
            "dryRun": True,
        }

    with data_lock(data_dir):
        profile = load_profile(data_dir)
        ensure_profile(data_dir, profile)
        entries = load_ledger_entries(data_dir)
        entries.append(expense)
        write_ledger(data_dir, entries)
        rebuild_memory(data_dir, entries, profile)

        incomes = load_incomes(data_dir)
        incomes.append(income)
        write_incomes(data_dir, incomes)

    return {
        "ok": True,
        "type": "expense_reimbursement_pair",
        "expense": expense,
        "income": income,
        "ledgerCount": len(entries),
        "incomeCount": len(incomes),
        "reply": format_pair_reply(expense, income),
        "dryRun": False,
    }


def summarize_income(data_dir: Path, month: str) -> dict:
    incomes = [item for item in load_incomes(data_dir) if income_month(item) == month and income_amount(item) > 0]
    total = round(sum(income_amount(item) for item in incomes), 2)
    by_category: dict[str, dict] = {}
    reimbursements = []
    for item in incomes:
        category = item.get("category") or "其他收入"
        bucket = by_category.setdefault(category, {"category": category, "amount": 0.0, "count": 0})
        bucket["amount"] += income_amount(item)
        bucket["count"] += 1
        if category in {"报销", "退款"}:
            reimbursements.append(compact_income(item))
    categories = []
    for bucket in by_category.values():
        value = round(bucket["amount"], 2)
        categories.append({"category": bucket["category"], "amount": value, "count": bucket["count"], "percent": percent(value, total)})
    categories.sort(key=lambda item: item["amount"], reverse=True)
    payload = {"ok": True, "month": month, "total": total, "count": len(incomes), "categories": categories, "reimbursements": reimbursements}
    payload["reply"] = format_summary_reply(payload)
    return payload


def write_incomes(data_dir: Path, incomes: list[dict]) -> dict[str, int]:
    write_json(data_dir / "income.json", incomes)
    return rebuild_monthly_incomes(data_dir, incomes)


def rebuild_monthly_incomes(data_dir: Path, incomes: list[dict]) -> dict[str, int]:
    target_dir = monthly_income_dir(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[dict]] = {}
    for item in incomes:
        month = income_month(item)
        grouped.setdefault(month, []).append(item)

    for path in target_dir.glob("*.json"):
        if MONTH_PATTERN.match(path.stem) and path.stem not in grouped:
            path.unlink()

    for month, items in sorted(grouped.items()):
        write_json(target_dir / f"{month}.json", items)
    return {month: len(grouped[month]) for month in sorted(grouped)}


def load_incomes(data_dir: Path) -> list[dict]:
    monthly_dir = monthly_income_dir(data_dir)
    if monthly_dir.exists():
        items = []
        for path in sorted(monthly_dir.glob("*.json")):
            value = read_json(path, [])
            if isinstance(value, list):
                items.extend(value)
        if items:
            return dedupe(items)
    value = read_json(data_dir / "income.json", [])
    return dedupe(value if isinstance(value, list) else [])


def load_expenses(data_dir: Path) -> list[dict]:
    daily_dir = data_dir / "ledger_daily"
    entries = []
    if daily_dir.exists():
        for path in sorted(daily_dir.glob("*.json")):
            value = read_json(path, [])
            if isinstance(value, list):
                entries.extend(value)
    if not entries:
        value = read_json(data_dir / "ledger.json", [])
        entries = value if isinstance(value, list) else []
    return dedupe(entries)


def monthly_income_dir(data_dir: Path) -> Path:
    return data_dir / "income_monthly"


def infer_income_amount(text: str) -> float:
    bare_numbers = []
    for match in MONEY_PATTERN.finditer(text):
        raw = float(match.group(1))
        unit = match.group(2) or ""
        if unit.lower() == "k" or unit == "千":
            value = raw * 1000
        elif unit == "万":
            value = raw * 10000
        elif unit:
            value = raw
        else:
            bare_numbers.append(raw)
            continue
        if value > 0:
            return round(value, 2)
    parsed = parse_amount(text)
    if parsed > 0:
        return parsed
    if has_income_context(text) and bare_numbers:
        return round(bare_numbers[-1], 2)
    return 0.0


def infer_pair_amounts(text: str) -> dict:
    mentions = money_mentions(text)
    expense_candidates = [(role_score(item, "expense"), item) for item in mentions]
    income_candidates = [(role_score(item, "income"), item) for item in mentions]
    expense_candidates = [item for item in expense_candidates if item[0] > 0]
    income_candidates = [item for item in income_candidates if item[0] > 0]
    expense = max(expense_candidates, key=lambda item: (item[0], -item[1]["start"]))[1] if expense_candidates else {}
    income = max(income_candidates, key=lambda item: (item[0], item[1]["start"]))[1] if income_candidates else {}

    if not expense and len(mentions) >= 2 and has_income_context(text):
        expense = mentions[0]
    if not income and len(mentions) >= 2 and has_income_context(text):
        income = mentions[-1]
    if expense and income and expense["start"] == income["start"] and len(mentions) >= 2:
        income = mentions[-1] if expense["start"] != mentions[-1]["start"] else mentions[0]

    return {
        "expenseAmount": round(float(expense.get("value") or 0), 2),
        "incomeAmount": round(float(income.get("value") or 0), 2),
        "expensePosition": int(expense.get("start", -1)) if expense else -1,
        "incomePosition": int(income.get("start", -1)) if income else -1,
    }


def money_mentions(text: str) -> list[dict]:
    result = []
    for match in MONEY_PATTERN.finditer(text):
        raw = float(match.group(1))
        unit = match.group(2) or ""
        value = raw
        if unit.lower() == "k" or unit == "千":
            value *= 1000
        elif unit == "万":
            value *= 10000
        start, end = match.span()
        if not unit and looks_like_date_number(text, start, end):
            continue
        clause_start, clause_end = clause_bounds(text, start)
        context = text[clause_start:clause_end]
        if unit or has_income_context(context) or has_expense_context(context):
            result.append({"value": round(value, 2), "start": start, "end": end, "unit": unit, "context": context, "clauseStart": clause_start})
    return result


def clause_bounds(text: str, position: int) -> tuple[int, int]:
    left_marks = [text.rfind(mark, 0, position) for mark in ("，", ",", "。", "；", ";", "\n")]
    right_marks = [text.find(mark, position) for mark in ("，", ",", "。", "；", ";", "\n")]
    start = max(left_marks) + 1
    ends = [item for item in right_marks if item >= 0]
    end = min(ends) if ends else len(text)
    return start, end


def role_score(item: dict, role: str) -> int:
    keywords = (
        ("花", "买", "付", "消费", "用了", "付款", "支出", "吃", "订", "充", "下单")
        if role == "expense"
        else ("收入", "报销", "退", "发了", "给我", "转我", "兼职", "工资", "生活费", "红包", "奖学金", "还给我", "补给")
    )
    context = str(item.get("context") or "")
    local_start = int(item.get("start", 0)) - int(item.get("clauseStart", 0))
    best = 0
    for keyword in keywords:
        before = context.rfind(keyword, 0, local_start)
        if before >= 0:
            distance = local_start - before
            best = max(best, max(1, 80 - distance))
        after = context.find(keyword, local_start)
        if after >= 0:
            distance = after - local_start
            best = max(best, max(1, 30 - distance))
    return best


def looks_like_date_number(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 1) : start]
    after = text[end : min(len(text), end + 1)]
    return before in {"-", "/"} or after in {"-", "/"}


def has_expense_context(text: str) -> bool:
    return any(word in text for word in ("花", "买", "付", "消费", "用了", "付款", "支出", "吃", "订", "充", "下单"))


def infer_expense_text(text: str, expense_position: int) -> str:
    if expense_position >= 0:
        start = max(text.rfind("，", 0, expense_position), text.rfind(",", 0, expense_position), text.rfind("。", 0, expense_position), text.rfind("；", 0, expense_position)) + 1
        ends = [pos for pos in (text.find("，", expense_position), text.find(",", expense_position), text.find("。", expense_position), text.find("；", expense_position)) if pos >= 0]
        end = min(ends) if ends else len(text)
        segment = text[start:end].strip()
        segment = re.sub(r"^(因为|由于|是因为)", "", segment).strip()
        if segment:
            return segment
    for keyword in ("报销", "退款", "退回", "给我转", "转我", "还给我"):
        index = text.find(keyword)
        if index > 0:
            return text[:index].strip("，,。；; ")
    return text


def infer_category(text: str) -> str:
    if any(word in text for word in ("报销", "补给", "给我报", "给我打回来", "给我转回来", "还给我", "报了")):
        return "报销"
    if any(word in text for word in ("退款", "退回", "退了", "退钱")):
        return "退款"
    if "生活费" in text:
        return "生活费"
    if any(word in text for word in ("兼职", "工资", "薪水", "劳务")):
        return "兼职"
    if "奖学金" in text:
        return "奖学金"
    if "红包" in text:
        return "红包"
    return "其他收入"


def infer_payer(text: str) -> str:
    if any(word in text for word in ("爸比", "爸爸", "妈妈", "父母", "爸妈", "家里")):
        return "父母"
    if any(word in text for word in ("学校", "学院", "老师")):
        return "学校"
    if any(word in text for word in ("公司", "老板", "兼职")):
        return "兼职方"
    if any(word in text for word in ("商家", "平台", "淘宝", "京东", "拼多多", "美团")):
        return "平台/商家"
    if "朋友" in text or "同学" in text:
        return "朋友/同学"
    return ""


def find_related_expense(entries: list[dict], related_expense_id: str, text: str, income_amount: float, income_month: str) -> dict:
    related_expense_id = related_expense_id.strip()
    if related_expense_id:
        for entry in entries:
            if str(entry.get("id") or "") == related_expense_id:
                return entry
        return {}

    keywords = [keyword for keyword in EXPENSE_KEYWORDS if keyword.lower() in text.lower()]
    if not keywords:
        return {}
    candidates = []
    for entry in entries:
        haystack = " ".join(str(entry.get(key) or "") for key in ("rawText", "merchant", "note", "category")).lower()
        if not any(keyword.lower() in haystack for keyword in keywords):
            continue
        value = expense_amount(entry)
        if income_amount > 0 and value < income_amount * 0.5:
            continue
        same_month_bonus = 1 if expense_date(entry).startswith(income_month) else 0
        candidates.append((same_month_bonus, value, str(entry.get("createdAt") or ""), entry))
    if not candidates:
        return {}
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def confidence_for_income(amount: float, category: str, related: dict) -> float:
    score = 0.55
    if amount > 0:
        score += 0.2
    if category != "其他收入":
        score += 0.1
    if related:
        score += 0.1
    return round(min(score, 0.95), 2)


def has_income_context(text: str) -> bool:
    return any(word in text for word in ("收入", "报销", "退", "发了", "给我", "转我", "兼职", "工资", "生活费", "红包", "奖学金"))


def normalize_category(value: str) -> str:
    value = value.strip()
    if value in INCOME_CATEGORIES:
        return value
    return ""


def created_at_for_date(value: str) -> str:
    value = value.strip()
    if not value:
        return now_iso()
    parsed = date.fromisoformat(value)
    return datetime.combine(parsed, datetime.min.time()).isoformat() + "+08:00"


def compact_income(item: dict) -> dict:
    return {
        "id": item.get("id", ""),
        "date": income_date(item),
        "title": item.get("rawText", "")[:24],
        "amount": income_amount(item),
        "category": item.get("category", "其他收入"),
        "payer": item.get("payer", ""),
        "relatedExpenseId": item.get("relatedExpenseId", ""),
        "relatedExpenseTitle": item.get("relatedExpenseTitle", ""),
        "relatedExpenseAmount": item.get("relatedExpenseAmount", 0.0),
    }


def format_add_reply(income: dict) -> str:
    category = income.get("category") or "收入"
    payer = f"（{income['payer']}）" if income.get("payer") else ""
    lines = [f"已记录：{category}{payer} {money(income_amount(income))}。"]
    if income.get("relatedExpenseId"):
        lines.append("已关联消费：" + reimbursement_relation_text(income))
    return "\n".join(lines)


def format_summary_reply(payload: dict) -> str:
    lines = [f"{payload['month']} 收入/报销：{money(payload['total'])}，{payload['count']} 笔。"]
    if payload["categories"]:
        lines.append("结构：" + "；".join(f"{item['category']} {money(item['amount'])}({item['percent']:.1f}%)" for item in payload["categories"]))
    if payload["reimbursements"]:
        top = payload["reimbursements"][0]
        if top.get("relatedExpenseId"):
            lines.append("报销关联：" + reimbursement_relation_text(top))
    return "\n".join(lines)


def format_pair_reply(expense: dict, income: dict) -> str:
    return "\n".join([
        f"已同时记录：消费 {expense_title(expense)} {money(expense_amount(expense))}；报销 {money(income_amount(income))}。",
        "关联结果：" + reimbursement_relation_text(income),
    ])


def reimbursement_relation_text(income: dict) -> str:
    expense_value = parse_float(income.get("relatedExpenseAmount"))
    income_value = income_amount(income)
    net = round(expense_value - income_value, 2)
    title = income.get("relatedExpenseTitle") or "原消费"
    if net > 0:
        return f"{title} {money(expense_value)}，已回款 {money(income_value)}，净影响约 {money(net)}。"
    if net < 0:
        return f"{title} {money(expense_value)}，已回款 {money(income_value)}，覆盖原支出后多 {money(abs(net))}。"
    return f"{title} {money(expense_value)}，已回款 {money(income_value)}，净影响 0.00 元。"


def build_note(category: str, related: dict) -> str:
    if category in {"报销", "退款"} and related:
        return "这条收入用于解释对应大额消费，不直接删除或抵消原消费流水。"
    return ""


def income_month(item: dict) -> str:
    return income_date(item)[:7] or today_month()


def income_date(item: dict) -> str:
    raw = str(item.get("createdAt") or "")
    return raw[:10] if len(raw) >= 10 else date.today().isoformat()


def income_amount(item: dict) -> float:
    return parse_float(item.get("amount"))


def expense_date(entry: dict) -> str:
    raw = str(entry.get("createdAt") or "")
    return raw[:10] if len(raw) >= 10 else ""


def expense_amount(entry: dict | None) -> float:
    if not entry:
        return 0.0
    return parse_float(entry.get("amount"))


def expense_title(entry: dict | None) -> str:
    if not entry:
        return ""
    return str(entry.get("rawText") or entry.get("category") or "消费")[:24]


def percent(value: float, total: float) -> float:
    return round(value / total * 100, 1) if total > 0 else 0.0


def parse_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    match = MONEY_PATTERN.search(str(value))
    if not match:
        return 0.0
    raw = float(match.group(1))
    unit = match.group(2) or ""
    if unit.lower() == "k" or unit == "千":
        raw *= 1000
    elif unit == "万":
        raw *= 10000
    return round(raw, 2)


def dedupe(items: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for item in items:
        key = str(item.get("id") or json.dumps(item, ensure_ascii=False, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def today_month() -> str:
    return date.today().strftime("%Y-%m")


def money(value) -> str:
    return f"{parse_float(value):.2f} 元"


def trim_pair_advice(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value[:2] if str(item).strip()]


def output(payload: dict, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("reply", json.dumps(payload, ensure_ascii=False)))


if __name__ == "__main__":
    raise SystemExit(main())
