#!/usr/bin/env python3
"""Saving goal and affordability helper for the QQ finance assistant."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "shared_data"
DEFAULT_USER_FILE = ROOT / "USER.md"
TIMEZONE = "Asia/Hong_Kong"

MONEY_PATTERN = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:¥|￥|元|块|rmb|RMB)?")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)
    user_file = Path(args.user_file or os.environ.get("FINANCE_USER_FILE") or DEFAULT_USER_FILE)
    as_of = parse_date(args.as_of) if getattr(args, "as_of", "") else today()

    if args.command == "balance":
        payload = balance_payload(data_dir, user_file, as_of)
        output(payload, args.format)
        return 0

    if args.command == "propose":
        payload = propose_goal(
            data_dir,
            user_file,
            as_of,
            text=args.text,
            qq_user=args.qq_user,
            nickname=args.nickname,
            target_amount=parse_float(args.target_amount),
            current_saved=parse_float(args.current_saved),
            deadline=args.deadline,
            dry_run=args.dry_run,
        )
        output(payload, args.format)
        return 0

    if args.command == "confirm":
        payload = confirm_goal(
            data_dir,
            user_file,
            as_of,
            text=args.text,
            qq_user=args.qq_user,
            nickname=args.nickname,
            goal_id=args.goal_id,
            dry_run=args.dry_run,
        )
        output(payload, args.format)
        return 0 if payload["ok"] else 1

    if args.command == "cancel":
        payload = cancel_goal(data_dir, qq_user=args.qq_user, goal_id=args.goal_id, dry_run=args.dry_run)
        output(payload, args.format)
        return 0 if payload["ok"] else 1

    if args.command == "list":
        payload = list_goals(data_dir, user_file, as_of)
        output(payload, args.format)
        return 0

    if args.command == "advise":
        payload = advise_purchase(
            data_dir,
            user_file,
            as_of,
            text=args.text,
            amount=parse_float(args.amount),
            recorded=args.recorded,
        )
        output(payload, args.format)
        return 0 if payload["ok"] else 1

    parser.print_help()
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage saving goals and affordability advice.")
    parser.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data.")
    parser.add_argument("--user-file", default="", help="USER.md path. Defaults to repo USER.md.")
    subparsers = parser.add_subparsers(dest="command")

    balance = subparsers.add_parser("balance", help="Show current budget balance and active saving goals.")
    add_common_args(balance)

    propose = subparsers.add_parser("propose", help="Stage a possible saving goal and ask for confirmation.")
    add_common_args(propose)
    propose.add_argument("--text", required=True, help="User message describing a possible goal.")
    propose.add_argument("--qq-user", default="", help="QQ user id or openid.")
    propose.add_argument("--nickname", default="", help="QQ nickname.")
    propose.add_argument("--target-amount", default="", help="Known target amount in CNY.")
    propose.add_argument("--current-saved", default="", help="Known saved amount in CNY.")
    propose.add_argument("--deadline", default="", help="Deadline YYYY-MM-DD.")
    propose.add_argument("--dry-run", action="store_true", help="Do not write goals.json.")

    confirm = subparsers.add_parser("confirm", help="Confirm the latest proposed saving goal.")
    add_common_args(confirm)
    confirm.add_argument("--text", default="", help="User confirmation text, optionally containing amount/deadline.")
    confirm.add_argument("--qq-user", default="", help="QQ user id or openid.")
    confirm.add_argument("--nickname", default="", help="QQ nickname.")
    confirm.add_argument("--goal-id", default="", help="Specific goal id. Defaults to latest proposed goal for this QQ user.")
    confirm.add_argument("--dry-run", action="store_true", help="Do not write goals.json.")

    cancel = subparsers.add_parser("cancel", help="Cancel the latest proposed or active saving goal.")
    cancel.add_argument("--format", choices=("qq", "json"), default="qq")
    cancel.add_argument("--qq-user", default="", help="QQ user id or openid.")
    cancel.add_argument("--goal-id", default="", help="Specific goal id. Defaults to latest proposed goal for this QQ user.")
    cancel.add_argument("--dry-run", action="store_true", help="Do not write goals.json.")

    list_cmd = subparsers.add_parser("list", help="List active saving goals.")
    add_common_args(list_cmd)

    advise = subparsers.add_parser("advise", help="Advise whether a planned or recorded expense is affordable.")
    add_common_args(advise)
    advise.add_argument("--text", required=True, help="Expense or desire, e.g. 我想吃150的自助.")
    advise.add_argument("--amount", default="", help="Expense amount if already parsed.")
    advise.add_argument("--recorded", action="store_true", help="The expense has already been recorded.")
    return parser


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--as-of", default="", help="Date in YYYY-MM-DD. Defaults to today.")
    parser.add_argument("--format", choices=("qq", "json"), default="qq")


def balance_payload(data_dir: Path, user_file: Path, as_of: date) -> dict:
    profile = load_user_profile(user_file)
    entries = load_entries(data_dir)
    incomes = load_income_entries(data_dir)
    goals = active_goals(load_goals(data_dir))
    balance = compute_balance(profile, entries, goals, as_of, incomes)
    return {
        "ok": True,
        "type": "balance",
        "balance": balance,
        "goals": [goal_progress(goal, as_of) for goal in goals],
        "reply": format_balance_reply(balance, goals, as_of),
    }


def propose_goal(
    data_dir: Path,
    user_file: Path,
    as_of: date,
    text: str,
    qq_user: str = "",
    nickname: str = "",
    target_amount: float = 0.0,
    current_saved: float = 0.0,
    deadline: str = "",
    dry_run: bool = False,
) -> dict:
    inferred = infer_goal(text, as_of)
    if target_amount <= 0:
        target_amount = inferred["targetAmount"]
    if current_saved <= 0:
        current_saved = inferred["currentSaved"]
    deadline = deadline.strip() or inferred["deadline"]
    goal = {
        "id": new_id(),
        "createdAt": now_iso(),
        "updatedAt": now_iso(),
        "status": "proposed",
        "source": "qq",
        "userId": qq_user.strip(),
        "nickname": nickname.strip(),
        "item": inferred["item"],
        "targetAmount": round(target_amount, 2),
        "currentSaved": round(max(current_saved, 0.0), 2),
        "deadline": deadline,
        "reason": text.strip(),
        "notes": [],
    }
    if not dry_run:
        goals = load_goals(data_dir)
        goals.append(goal)
        write_goals(data_dir, goals)

    balance = balance_payload(data_dir, user_file, as_of)["balance"]
    reply = format_goal_proposal_reply(goal, balance)
    return {"ok": True, "type": "goal_proposal", "goal": goal, "balance": balance, "reply": reply, "dryRun": dry_run}


def confirm_goal(
    data_dir: Path,
    user_file: Path,
    as_of: date,
    text: str = "",
    qq_user: str = "",
    nickname: str = "",
    goal_id: str = "",
    dry_run: bool = False,
) -> dict:
    goals = load_goals(data_dir)
    found, index = find_goal(goals, qq_user=qq_user, goal_id=goal_id, statuses={"proposed"})
    if found is None:
        return {"ok": False, "error": "当前没有待确认的攒钱计划。", "reply": "我这里没有待确认的攒钱计划。你可以说：我想月底买 Mac，预算 12000。"}

    inferred = infer_goal(text, as_of) if text.strip() else {"targetAmount": 0.0, "currentSaved": 0.0, "deadline": "", "item": found.get("item", "攒钱目标")}
    target = parse_float(found.get("targetAmount")) or inferred["targetAmount"]
    saved = parse_float(found.get("currentSaved")) or inferred["currentSaved"]
    deadline = str(found.get("deadline") or inferred["deadline"] or "").strip()
    item = str(found.get("item") or inferred["item"] or "攒钱目标").strip()

    if target <= 0:
        return {"ok": False, "goal": found, "reply": f"可以列入计划，但还缺目标金额。你可以回：{item} 预算 12000 元，截止月底。"}
    if not deadline:
        deadline = end_of_month(as_of).isoformat()

    updated = dict(found)
    updated.update({
        "updatedAt": now_iso(),
        "status": "active",
        "item": item,
        "targetAmount": round(target, 2),
        "currentSaved": round(max(saved, 0.0), 2),
        "deadline": deadline,
        "confirmedAt": now_iso(),
        "confirmationText": text.strip(),
        "nickname": nickname.strip() or found.get("nickname", ""),
    })
    if not dry_run:
        goals[index] = updated
        write_goals(data_dir, goals)

    profile = load_user_profile(user_file)
    balance = compute_balance(profile, load_entries(data_dir), active_goals([updated]), as_of, load_income_entries(data_dir))
    reply = format_goal_confirmed_reply(updated, balance, as_of)
    return {"ok": True, "type": "goal_confirmed", "goal": updated, "balance": balance, "reply": reply, "dryRun": dry_run}


def cancel_goal(data_dir: Path, qq_user: str = "", goal_id: str = "", dry_run: bool = False) -> dict:
    goals = load_goals(data_dir)
    found, index = find_goal(goals, qq_user=qq_user, goal_id=goal_id, statuses={"proposed", "active"})
    if found is None:
        return {"ok": False, "reply": "当前没有可取消的攒钱计划。"}
    updated = dict(found)
    updated["status"] = "cancelled"
    updated["updatedAt"] = now_iso()
    if not dry_run:
        goals[index] = updated
        write_goals(data_dir, goals)
    return {"ok": True, "goal": updated, "reply": f"已取消攒钱计划：{updated.get('item', '目标')}。", "dryRun": dry_run}


def list_goals(data_dir: Path, user_file: Path, as_of: date) -> dict:
    goals = active_goals(load_goals(data_dir))
    profile = load_user_profile(user_file)
    balance = compute_balance(profile, load_entries(data_dir), goals, as_of, load_income_entries(data_dir))
    progress = [goal_progress(goal, as_of) for goal in goals]
    return {"ok": True, "type": "goal_list", "goals": progress, "balance": balance, "reply": format_goal_list_reply(progress, balance)}


def advise_purchase(data_dir: Path, user_file: Path, as_of: date, text: str, amount: float = 0.0, recorded: bool = False) -> dict:
    if amount <= 0:
        amount = infer_purchase_amount(text)
    if amount <= 0:
        return {"ok": False, "reply": "我还没看出这笔大概多少钱。你可以说：我想吃 150 元自助，推荐吗？"}

    profile = load_user_profile(user_file)
    entries = load_entries(data_dir)
    incomes = load_income_entries(data_dir)
    goals = active_goals(load_goals(data_dir))
    balance = compute_balance(profile, entries, goals, as_of, incomes)
    recommendation = recommendation_for_amount(amount, balance, recorded=recorded)
    reply = format_purchase_reply(text, amount, balance, goals, recommendation, recorded)
    return {"ok": True, "type": "purchase_advice", "amount": round(amount, 2), "balance": balance, "recommendation": recommendation, "reply": reply}


def compute_balance(profile: dict, entries: list[dict], goals: list[dict], as_of: date, incomes: list[dict] | None = None) -> dict:
    incomes = incomes or []
    month = profile.get("currentMonth") or as_of.strftime("%Y-%m")
    budget = profile.get("monthlyAllowance", 0.0)
    carryover = profile.get("carryover", 0.0)
    extra_income = profile.get("extraIncome", 0.0)
    fixed_reserve = profile.get("fixedReserve", 0.0)
    known_remaining = profile.get("knownRemaining")
    spent = round(sum(amount(entry) for entry in entries if entry_month(entry) == month and amount(entry) > 0), 2)
    income_records_total = round(sum(amount(item) for item in incomes if entry_month(item) == month and amount(item) > 0), 2)
    base_available = round(budget + carryover + extra_income + income_records_total - fixed_reserve, 2)
    remaining = round(float(known_remaining), 2) if known_remaining is not None else round(base_available - spent, 2)
    next_month = first_day_next_month(as_of)
    days_left = max((next_month - as_of).days, 1)
    daily_available = round(remaining / days_left, 2)
    goal_daily_need = round(sum(goal_daily_saving(goal, as_of) for goal in goals), 2)
    free_daily_after_goals = round(daily_available - goal_daily_need, 2)
    return {
        "month": month,
        "monthlyAllowance": round(budget, 2),
        "previousRollover": round(carryover, 2),
        "manualExtraIncome": round(extra_income, 2),
        "incomeRecordsTotal": income_records_total,
        "extraIncome": round(extra_income + income_records_total, 2),
        "fixedReserve": round(fixed_reserve, 2),
        "baseAvailable": base_available,
        "monthSpent": spent,
        "estimatedRemaining": remaining,
        "daysLeftInMonth": days_left,
        "dailyAvailable": daily_available,
        "goalDailyNeed": goal_daily_need,
        "freeDailyAfterGoals": free_daily_after_goals,
        "missing": profile.get("missing", []),
    }


def recommendation_for_amount(value: float, balance: dict, recorded: bool = False) -> dict:
    remaining_after = round(balance["estimatedRemaining"] - (0 if recorded else value), 2)
    daily_after = round(remaining_after / max(balance["daysLeftInMonth"], 1), 2)
    free_after = round(daily_after - balance["goalDailyNeed"], 2)
    if remaining_after < 0 or free_after < 0:
        level = "不建议"
    elif value >= max(150.0, max(balance["freeDailyAfterGoals"], 0) * 2.0):
        level = "谨慎"
    else:
        level = "可以"
    return {
        "level": level,
        "remainingAfter": remaining_after,
        "dailyAfter": daily_after,
        "freeDailyAfterGoals": free_after,
    }


def infer_goal(text: str, as_of: date) -> dict:
    clean = text.strip()
    item = infer_item(clean)
    target_amount = infer_target_amount(clean)
    current_saved = infer_current_saved(clean)
    deadline = infer_deadline(clean, as_of)
    return {"item": item, "targetAmount": target_amount, "currentSaved": current_saved, "deadline": deadline}


def infer_item(text: str) -> str:
    lower = text.lower()
    if "macbook" in lower or "mac" in lower or "电脑" in text:
        return "新 Mac 电脑"
    if "旅游" in text or "旅行" in text or "出去玩" in text:
        return "月底旅游"
    match = re.search(r"(?:想买|想换|计划买|准备买|攒钱买)([^，。,.!！?？]+)", text)
    if match:
        return match.group(1).strip()[:24] or "攒钱目标"
    return "攒钱目标"


def infer_target_amount(text: str) -> float:
    budget_match = re.search(r"(?:预算|价格|大概|预计|目标|要|需要)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:¥|￥|元|块)?", text)
    if budget_match:
        return round(float(budget_match.group(1)), 2)
    amounts = all_amounts(text)
    if len(amounts) == 1 and amounts[0] >= 500:
        return amounts[0]
    return 0.0


def infer_current_saved(text: str) -> float:
    match = re.search(r"(?:已攒|已经攒|攒了|手上已有|已有)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:¥|￥|元|块)?", text)
    return round(float(match.group(1)), 2) if match else 0.0


def infer_purchase_amount(text: str) -> float:
    amounts = all_amounts(text)
    return amounts[0] if amounts else 0.0


def all_amounts(text: str) -> list[float]:
    result = []
    for match in MONEY_PATTERN.finditer(text):
        value = float(match.group(1))
        if value > 0:
            result.append(round(value, 2))
    return result


def infer_deadline(text: str, as_of: date) -> str:
    if "月底" in text or "这个月末" in text:
        return end_of_month(as_of).isoformat()
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if match:
        return match.group(1)
    month_day = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if month_day:
        month = int(month_day.group(1))
        day = int(month_day.group(2))
        year = as_of.year if month >= as_of.month else as_of.year + 1
        return date(year, month, day).isoformat()
    return ""


def format_balance_reply(balance: dict, goals: list[dict], as_of: date) -> str:
    income_bits = []
    if balance.get("manualExtraIncome", 0.0) > 0:
        income_bits.append(f"手动额外收入 {money(balance['manualExtraIncome'])}")
    if balance.get("incomeRecordsTotal", 0.0) > 0:
        income_bits.append(f"收入/报销记录 {money(balance['incomeRecordsTotal'])}")
    income_text = "，" + "，".join(income_bits) if income_bits else ""
    lines = [
        "我先按本地账本给你算了一下：",
        f"本月生活费 {money(balance['monthlyAllowance'])}，历史结转 {money(balance['previousRollover'])}{income_text}，本月已记消费 {money(balance['monthSpent'])}。",
        f"估算本月剩余 {money(balance['estimatedRemaining'])}，到月底约 {balance['daysLeftInMonth']} 天，日均可用 {money(balance['dailyAvailable'])}。",
    ]
    if balance["missing"]:
        lines.append("注意：" + "、".join(balance["missing"]) + " 还没设置，余额只是估算。")
    if goals:
        lines.append(f"已有攒钱计划每天合计要留 {money(balance['goalDailyNeed'])}，扣完目标后日均约 {money(balance['freeDailyAfterGoals'])}。")
    return "\n".join(lines)


def format_goal_proposal_reply(goal: dict, balance: dict) -> str:
    lines = [format_balance_reply(balance, [], today())]
    target = goal["targetAmount"]
    if target > 0:
        lines.append(f"我可以把“{goal['item']}”列入攒钱计划：目标 {money(target)}，已攒 {money(goal['currentSaved'])}。要保存吗？")
    else:
        lines.append(f"我可以把“{goal['item']}”列入攒钱计划。要保存的话，还需要你告诉我大概预算，比如：预算 12000 元，截止月底。")
    return "\n".join(lines)


def format_goal_confirmed_reply(goal: dict, balance: dict, as_of: date) -> str:
    progress = goal_progress(goal, as_of)
    return "\n".join([
        f"已列入攒钱计划：{goal['item']}。",
        f"目标 {money(goal['targetAmount'])}，还需 {money(progress['needToSave'])}，截止 {goal['deadline']}。",
        f"每天大概要留 {money(progress['dailySaving'])}；扣掉计划后，本月日均自由可用约 {money(balance['freeDailyAfterGoals'])}。",
    ])


def format_goal_list_reply(goals: list[dict], balance: dict) -> str:
    if not goals:
        return "当前还没有 active 的攒钱计划。"
    lines = ["当前攒钱计划："]
    for goal in goals:
        lines.append(f"- {goal['item']}：还需 {money(goal['needToSave'])}，每天约 {money(goal['dailySaving'])}，截止 {goal['deadline'] or '未设置'}")
    lines.append(f"扣掉这些计划后，本月日均自由可用约 {money(balance['freeDailyAfterGoals'])}。")
    return "\n".join(lines)


def format_purchase_reply(text: str, value: float, balance: dict, goals: list[dict], recommendation: dict, recorded: bool) -> str:
    prefix = "这笔已经记账，影响是：" if recorded else f"{recommendation['level']}：{text.strip()}"
    lines = [
        prefix,
        f"本月估算剩余 {money(balance['estimatedRemaining'])}，日均可用 {money(balance['dailyAvailable'])}。",
    ]
    if goals:
        goal_names = "、".join(str(goal.get("item") or "目标") for goal in goals[:3])
        lines.append(f"已有攒钱计划：{goal_names}；每天要先留 {money(balance['goalDailyNeed'])}。")
    lines.append(f"如果花 {money(value)}，之后日均自由可用约 {money(recommendation['freeDailyAfterGoals'])}。")
    if recommendation["level"] == "可以":
        lines.append("结论：可以安排，但记到账本里，别连续叠加大额消费。")
    elif recommendation["level"] == "谨慎":
        lines.append("结论：谨慎，可以吃但建议把它当成本周娱乐/社交预算。")
    else:
        lines.append("结论：不建议，会明显挤压生活费或攒钱计划。")
    return "\n".join(lines)


def goal_progress(goal: dict, as_of: date) -> dict:
    target = parse_float(goal.get("targetAmount"))
    saved = parse_float(goal.get("currentSaved"))
    need = max(target - saved, 0.0)
    deadline = str(goal.get("deadline") or "")
    days = days_until(deadline, as_of)
    daily = round(need / days, 2) if days > 0 else need
    return {
        "id": goal.get("id", ""),
        "item": goal.get("item", "攒钱目标"),
        "targetAmount": round(target, 2),
        "currentSaved": round(saved, 2),
        "needToSave": round(need, 2),
        "deadline": deadline,
        "days": days,
        "dailySaving": daily,
        "weeklySaving": round(daily * 7, 2),
        "status": goal.get("status", ""),
    }


def goal_daily_saving(goal: dict, as_of: date) -> float:
    return goal_progress(goal, as_of)["dailySaving"]


def load_user_profile(path: Path) -> dict:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    missing = []
    profile = {
        "currentMonth": field_text(text, "当前月份") or today().strftime("%Y-%m"),
        "monthlyAllowance": field_money(text, "本月生活费", missing),
        "carryover": field_money(text, "月初结转余额", missing),
        "extraIncome": field_money(text, "本月额外收入", missing),
        "fixedReserve": field_money(text, "本月固定预留", missing),
        "knownRemaining": field_money_optional(text, "当前已知剩余生活费"),
        "missing": missing,
    }
    return profile


def field_text(text: str, name: str) -> str:
    match = re.search(rf"-\s*{re.escape(name)}：(.+)", text)
    return match.group(1).strip() if match else ""


def field_money(text: str, name: str, missing: list[str]) -> float:
    value = field_money_optional(text, name)
    if value is None:
        missing.append(name)
        return 0.0
    return value


def field_money_optional(text: str, name: str) -> float | None:
    raw = field_text(text, name)
    if not raw or "未设置" in raw:
        return None
    match = MONEY_PATTERN.search(raw)
    return round(float(match.group(1)), 2) if match else None


def load_entries(data_dir: Path) -> list[dict]:
    daily_dir = data_dir / "ledger_daily"
    entries = []
    if daily_dir.exists():
        for path in sorted(daily_dir.glob("*.json")):
            entries.extend(read_json(path, []))
    if not entries:
        entries = read_json(data_dir / "ledger.json", [])
    return dedupe_entries(entries if isinstance(entries, list) else [])


def load_income_entries(data_dir: Path) -> list[dict]:
    monthly_dir = data_dir / "income_monthly"
    entries = []
    if monthly_dir.exists():
        for path in sorted(monthly_dir.glob("*.json")):
            value = read_json(path, [])
            if isinstance(value, list):
                entries.extend(value)
    if not entries:
        value = read_json(data_dir / "income.json", [])
        entries = value if isinstance(value, list) else []
    return dedupe_entries(entries if isinstance(entries, list) else [])


def load_goals(data_dir: Path) -> list[dict]:
    goals = read_json(data_dir / "goals.json", [])
    return goals if isinstance(goals, list) else []


def write_goals(data_dir: Path, goals: list[dict]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "goals.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(goals, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def active_goals(goals: list[dict]) -> list[dict]:
    return [goal for goal in goals if goal.get("status") == "active"]


def find_goal(goals: list[dict], qq_user: str = "", goal_id: str = "", statuses: set[str] | None = None) -> tuple[dict | None, int]:
    statuses = statuses or {"proposed", "active"}
    qq_user = qq_user.strip()
    goal_id = goal_id.strip()
    for index in range(len(goals) - 1, -1, -1):
        goal = goals[index]
        if goal.get("status") not in statuses:
            continue
        if goal_id and goal.get("id") != goal_id:
            continue
        if not goal_id and qq_user and goal.get("userId") != qq_user:
            continue
        return goal, index
    return None, -1


def dedupe_entries(entries: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for entry in entries:
        key = str(entry.get("id") or json.dumps(entry, ensure_ascii=False, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


def entry_month(entry: dict) -> str:
    return entry_date(entry).strftime("%Y-%m")


def entry_date(entry: dict) -> date:
    raw = str(entry.get("createdAt") or "")
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return today()


def amount(entry: dict) -> float:
    try:
        return round(float(entry.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def days_until(deadline: str, as_of: date) -> int:
    if not deadline:
        return max((first_day_next_month(as_of) - as_of).days, 1)
    try:
        target = date.fromisoformat(deadline)
    except ValueError:
        return max((first_day_next_month(as_of) - as_of).days, 1)
    return max((target - as_of).days + 1, 1)


def end_of_month(as_of: date) -> date:
    return first_day_next_month(as_of) - timedelta(days=1)


def first_day_next_month(as_of: date) -> date:
    if as_of.month == 12:
        return date(as_of.year + 1, 1, 1)
    return date(as_of.year, as_of.month + 1, 1)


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


def parse_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    match = MONEY_PATTERN.search(str(value))
    return round(float(match.group(1)), 2) if match else 0.0


def money(value: float) -> str:
    return f"{float(value):.2f} 元"


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(4)


def read_json(path: Path, default):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return default
    return json.loads(text)


def output(payload: dict, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("reply", json.dumps(payload, ensure_ascii=False)))


if __name__ == "__main__":
    raise SystemExit(main())
