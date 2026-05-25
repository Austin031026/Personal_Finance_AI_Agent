#!/usr/bin/env python3
"""QQ Bot finance memory tool backed by the shared JSON ledger."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - fcntl is available on macOS/Linux.
    fcntl = None

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python 3.9+ normally has zoneinfo.
    ZoneInfo = None


DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "shared_data"
DEFAULT_RULES_PATH = Path(__file__).resolve().parents[1] / "shared_finance" / "rules.json"
TIMEZONE = "Asia/Shanghai"
DAILY_LEDGER_DIRNAME = "ledger_daily"
DAY_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

AMOUNT_PATTERNS = (
    (re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:¥|￥|元|块|rmb)", re.IGNORECASE), 1.0),
    (re.compile(r"(?:¥|￥)\s*([0-9]+(?:\.[0-9]+)?)"), 1.0),
    (re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:毛|角)"), 0.1),
    (re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*分"), 0.01),
)

DEFAULT_RULES = {
    "categories": [
        {"name": "餐饮", "keywords": ["吃", "早餐", "午饭", "晚饭", "夜宵", "包子", "豆沙包", "大饼", "煎饼", "烧饼", "食堂", "外卖", "奶茶", "咖啡", "饭", "餐", "面", "汉堡"]},
        {"name": "交通", "keywords": ["打车", "高德", "滴滴", "地铁", "公交", "车费", "路费", "火车", "机票", "共享单车"]},
        {"name": "AI工具", "keywords": ["deepseek", "openai", "chatgpt", "api", "token", "大模型", "模型调用", "扣费", "网页", "服务器", "云服务", "域名"]},
        {"name": "社交礼物", "keywords": ["礼物", "送给", "请客", "聚会", "生日", "纪念日", "红包", "520"]},
        {"name": "学习", "keywords": ["书", "教材", "课程", "打印", "文具", "论文", "考试", "网课", "资料"]},
        {"name": "生活用品", "keywords": ["洗发", "纸巾", "牙膏", "宿舍", "超市", "日用品", "药", "快递"]},
        {"name": "娱乐", "keywords": ["电影", "游戏", "演出", "ktv", "会员", "音乐", "剧本杀", "桌游"]},
        {"name": "数码", "keywords": ["耳机", "手机", "iphone", "ipone", "苹果手机", "苹果", "电脑", "mac", "macbook", "键盘", "鼠标", "充电", "数码", "平板"]},
        {"name": "服饰", "keywords": ["衣服", "鞋", "裤", "外套", "帽子", "穿搭"]},
        {"name": "基金", "keywords": ["基金", "定投", "净值", "持仓", "指数", "收益率"]},
    ],
    "merchants": [
        {"keyword": "deepseek", "name": "DeepSeek API"},
        {"keyword": "openai", "name": "OpenAI API"},
        {"keyword": "chatgpt", "name": "ChatGPT"},
        {"keyword": "高德", "name": "高德打车"},
        {"keyword": "滴滴", "name": "滴滴出行"},
        {"keyword": "美团", "name": "美团"},
        {"keyword": "饿了么", "name": "饿了么"},
        {"keyword": "淘宝", "name": "淘宝"},
        {"keyword": "京东", "name": "京东"},
        {"keyword": "拼多多", "name": "拼多多"},
        {"keyword": "瑞幸", "name": "瑞幸"},
        {"keyword": "星巴克", "name": "星巴克"},
        {"keyword": "校园卡", "name": "校园卡"},
        {"keyword": "食堂", "name": "食堂"},
    ],
}


def main() -> int:
    parser = build_parser()
    argv = normalize_argv(sys.argv[1:])
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)

    if args.command == "add":
        entry, count = add_entry(data_dir, args.text, args.qq_user, args.nickname, args.dry_run, args.parser)
        print_json({
            "ok": True,
            "entry": entry,
            "ledger": str(data_dir / "ledger.json"),
            "dailyLedgerDir": str(daily_ledger_dir(data_dir)),
            "count": count,
            "dryRun": args.dry_run,
            "parser": args.parser,
        })
        return 0

    if args.command == "stage-payment":
        amount = parse_json_float(args.amount)
        if amount <= 0:
            print_json({"ok": False, "error": "amount must be positive"})
            return 1
        pending, pending_count = stage_payment_image(
            data_dir,
            amount=amount,
            raw_text=args.raw_text,
            image_path=args.image_path,
            qq_user=args.qq_user,
            nickname=args.nickname,
            merchant=args.merchant,
            confidence=parse_json_float(args.confidence),
            dry_run=args.dry_run,
        )
        print_json({
            "ok": True,
            "pending": pending,
            "pendingCount": pending_count,
            "reply": payment_confirmation_prompt(pending),
            "pendingFile": str(data_dir / "pending_confirmations.json"),
            "dryRun": args.dry_run,
        })
        return 0

    if args.command == "confirm-payment":
        try:
            entry, count, pending = confirm_pending_payment(
                data_dir,
                text=args.text,
                qq_user=args.qq_user,
                nickname=args.nickname,
                pending_id=args.pending_id,
                dry_run=args.dry_run,
                parser_mode=args.parser,
            )
        except LookupError as exc:
            print_json({"ok": False, "error": str(exc), "pendingFile": str(data_dir / "pending_confirmations.json")})
            return 1
        print_json({
            "ok": True,
            "entry": entry,
            "pending": pending,
            "ledger": str(data_dir / "ledger.json"),
            "dailyLedgerDir": str(daily_ledger_dir(data_dir)),
            "count": count,
            "reply": "已根据你的补充把这张付款截图记到账本。",
            "dryRun": args.dry_run,
            "parser": args.parser,
        })
        return 0

    if args.command == "cancel-payment":
        try:
            pending = cancel_pending_payment(data_dir, qq_user=args.qq_user, pending_id=args.pending_id, dry_run=args.dry_run)
        except LookupError as exc:
            print_json({"ok": False, "error": str(exc), "pendingFile": str(data_dir / "pending_confirmations.json")})
            return 1
        print_json({
            "ok": True,
            "pending": pending,
            "reply": "好，这张付款截图我先不记账。",
            "dryRun": args.dry_run,
        })
        return 0

    if args.command == "summary":
        with data_lock(data_dir):
            profile = load_profile(data_dir)
            ensure_profile(data_dir, profile)
            entries = load_entries(data_dir)
            memory = rebuild_memory(data_dir, entries, profile)
        print_json({
            "ok": True,
            "profile": profile,
            "count": len(entries),
            "memory": memory,
            "ledger": str(data_dir / "ledger.json"),
            "dailyLedgerDir": str(daily_ledger_dir(data_dir)),
        })
        return 0

    if args.command == "sync-daily":
        with data_lock(data_dir):
            entries = load_entries(data_dir)
            daily = rebuild_daily_ledgers(data_dir, entries)
        print_json({
            "ok": True,
            "ledger": str(data_dir / "ledger.json"),
            "dailyLedgerDir": str(daily_ledger_dir(data_dir)),
            "days": daily,
        })
        return 0

    parser.print_help()
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write QQ finance messages into the shared JSON ledger.")
    subparsers = parser.add_subparsers(dest="command")

    add = subparsers.add_parser("add", help="Parse and append one QQ message.")
    add.add_argument("--text", required=True, help="QQ user message, for example: 今天早上我吃了4¥的豆沙包")
    add.add_argument("--qq-user", default="", help="QQ user id or openid.")
    add.add_argument("--nickname", default="", help="QQ nickname shown to the assistant.")
    add.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")
    add.add_argument("--parser", choices=("auto", "llm", "rules"), default="auto", help="auto uses LLM when configured, then falls back to local rules.")
    add.add_argument("--dry-run", action="store_true", help="Parse without writing ledger.json.")

    stage = subparsers.add_parser("stage-payment", help="Stage an unclear payment screenshot and ask the user what it was for.")
    stage.add_argument("--amount", required=True, help="Amount recognized from the payment screenshot, in CNY yuan.")
    stage.add_argument("--raw-text", default="", help="OCR text or short image summary.")
    stage.add_argument("--image-path", default="", help="Saved image path or URL, if available.")
    stage.add_argument("--qq-user", default="", help="QQ user id or openid.")
    stage.add_argument("--nickname", default="", help="QQ nickname shown to the assistant.")
    stage.add_argument("--merchant", default="", help="Merchant/payee recognized from the screenshot, if any.")
    stage.add_argument("--confidence", default="0.35", help="Recognition confidence from 0 to 1.")
    stage.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")
    stage.add_argument("--dry-run", action="store_true", help="Build pending payment without writing pending_confirmations.json.")

    confirm = subparsers.add_parser("confirm-payment", help="Confirm the latest staged payment screenshot with the user's purpose text.")
    confirm.add_argument("--text", required=True, help="User's answer describing what the payment was for.")
    confirm.add_argument("--qq-user", default="", help="QQ user id or openid.")
    confirm.add_argument("--nickname", default="", help="QQ nickname shown to the assistant.")
    confirm.add_argument("--pending-id", default="", help="Specific pending payment id. Defaults to the latest pending item for this QQ user.")
    confirm.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")
    confirm.add_argument("--parser", choices=("auto", "llm", "rules"), default="auto", help="auto uses LLM when configured, then falls back to local rules.")
    confirm.add_argument("--dry-run", action="store_true", help="Parse confirmation without writing ledger.json.")

    cancel = subparsers.add_parser("cancel-payment", help="Cancel the latest staged payment screenshot.")
    cancel.add_argument("--qq-user", default="", help="QQ user id or openid.")
    cancel.add_argument("--pending-id", default="", help="Specific pending payment id. Defaults to the latest pending item for this QQ user.")
    cancel.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")
    cancel.add_argument("--dry-run", action="store_true", help="Cancel without writing pending_confirmations.json.")

    summary = subparsers.add_parser("summary", help="Print shared ledger summary.")
    summary.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")

    sync_daily = subparsers.add_parser("sync-daily", help="Rebuild per-day ledger JSON files from ledger.json.")
    sync_daily.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data from this tool.")
    return parser


def normalize_argv(argv: list[str]) -> list[str]:
    commands = {"add", "stage-payment", "confirm-payment", "cancel-payment", "summary", "sync-daily", "-h", "--help"}
    if argv and argv[0] not in commands:
        return ["add", "--text", " ".join(argv)]
    return argv


def add_entry(data_dir: Path, text: str, qq_user: str, nickname: str, dry_run: bool, parser_mode: str = "auto") -> tuple[dict, int]:
    memory = load_memory(data_dir)
    entry = parse_qq_message(text, qq_user=qq_user, nickname=nickname, parser_mode=parser_mode, memory=memory)
    if dry_run:
        return entry, 0

    with data_lock(data_dir):
        profile = load_profile(data_dir)
        ensure_profile(data_dir, profile)
        entries = load_entries(data_dir)
        entries.append(entry)
        write_ledger(data_dir, entries)
        rebuild_memory(data_dir, entries, profile)
        return entry, len(entries)


def stage_payment_image(
    data_dir: Path,
    amount: float,
    raw_text: str = "",
    image_path: str = "",
    qq_user: str = "",
    nickname: str = "",
    merchant: str = "",
    confidence: float = 0.35,
    dry_run: bool = False,
) -> tuple[dict, int]:
    pending = {
        "id": new_id(),
        "createdAt": now_iso(),
        "updatedAt": now_iso(),
        "status": "pending",
        "type": "payment_image",
        "source": "qq_image",
        "channel": "qq",
        "userId": qq_user.strip(),
        "nickname": nickname.strip(),
        "amount": round(amount, 2),
        "merchant": merchant.strip(),
        "imagePath": image_path.strip(),
        "rawText": raw_text.strip(),
        "confidence": round(clamp(confidence or 0.35, 0.1, 0.99), 2),
    }
    if dry_run:
        return pending, 0

    with data_lock(data_dir):
        pending_items = load_pending_confirmations(data_dir)
        pending_items.append(pending)
        write_pending_confirmations(data_dir, pending_items)
        return pending, len([item for item in pending_items if item.get("status") == "pending"])


def confirm_pending_payment(
    data_dir: Path,
    text: str,
    qq_user: str = "",
    nickname: str = "",
    pending_id: str = "",
    dry_run: bool = False,
    parser_mode: str = "auto",
) -> tuple[dict, int, dict]:
    text = text.strip()
    if not text:
        raise LookupError("confirmation text is required")

    with data_lock(data_dir):
        pending_items = load_pending_confirmations(data_dir)
        pending, _ = find_pending_payment(pending_items, qq_user=qq_user, pending_id=pending_id)
        memory = load_memory(data_dir)

    amount = round(parse_json_float(pending.get("amount")), 2)
    parse_text = f"{text}，花了{amount:g}元"
    entry = parse_qq_message(parse_text, qq_user=qq_user or pending.get("userId", ""), nickname=nickname or pending.get("nickname", ""), parser_mode=parser_mode, memory=memory)
    entry["source"] = "qq"
    entry["channel"] = "qq"
    entry["parser"] = entry.get("parser", "qq_rules") + "_image_confirmed"
    entry["rawText"] = "付款截图确认：" + text
    entry["amount"] = amount
    entry["imagePath"] = pending.get("imagePath", "")
    entry["pendingId"] = pending.get("id", "")
    entry["confirmationText"] = text
    if pending.get("merchant"):
        entry["screenshotMerchant"] = pending["merchant"]
    entry["advice"] = ["已根据你的补充把这张付款截图记到账本。"] + trim_advice(entry.get("advice"))[:1]

    confirmed = dict(pending)
    confirmed["status"] = "confirmed"
    confirmed["updatedAt"] = now_iso()
    confirmed["confirmationText"] = text
    confirmed["confirmedEntryId"] = entry["id"]

    if dry_run:
        return entry, 0, confirmed

    with data_lock(data_dir):
        pending_items = load_pending_confirmations(data_dir)
        _, index = find_pending_payment(pending_items, pending_id=pending.get("id", ""))
        profile = load_profile(data_dir)
        ensure_profile(data_dir, profile)
        entries = load_entries(data_dir)
        entries.append(entry)
        pending_items[index] = confirmed
        write_ledger(data_dir, entries)
        write_pending_confirmations(data_dir, pending_items)
        rebuild_memory(data_dir, entries, profile)
        return entry, len(entries), confirmed


def cancel_pending_payment(data_dir: Path, qq_user: str = "", pending_id: str = "", dry_run: bool = False) -> dict:
    with data_lock(data_dir):
        pending_items = load_pending_confirmations(data_dir)
        pending, index = find_pending_payment(pending_items, qq_user=qq_user, pending_id=pending_id)
        cancelled = dict(pending)
        cancelled["status"] = "cancelled"
        cancelled["updatedAt"] = now_iso()
        if dry_run:
            return cancelled
        pending_items[index] = cancelled
        write_pending_confirmations(data_dir, pending_items)
        return cancelled


def payment_confirmation_prompt(pending: dict) -> str:
    amount = parse_json_float(pending.get("amount"))
    return f"我识别到一张付款截图，金额约 {amount:.2f} 元，但银行/支付截图里的商户字段不一定等于真实用途。你直接回一句这笔实际是干啥的就行，比如“打车回学校”或“午饭”。"


def parse_qq_message(text: str, qq_user: str = "", nickname: str = "", parser_mode: str = "auto", memory: dict | None = None) -> dict:
    entry = parse_qq_message_rules(text, qq_user=qq_user, nickname=nickname)
    if parser_mode == "rules":
        return entry
    try:
        return parse_qq_message_llm(text, qq_user=qq_user, nickname=nickname, memory=memory or {})
    except Exception as exc:
        if parser_mode == "llm":
            raise
        if str(exc) != "llm not configured":
            entry["advice"] = ["大模型抽取不可用：" + safe_user_error(exc) + "。已使用本地规则解析。"] + entry["advice"]
        return entry


def parse_qq_message_rules(text: str, qq_user: str = "", nickname: str = "") -> dict:
    raw = text.strip()
    amount = parse_amount(raw)
    category, confidence = classify_category(raw)
    merchant = detect_merchant(raw)

    if amount > 0:
        confidence += 0.18
    if merchant:
        confidence += 0.08
    confidence = min(confidence, 0.95)

    entry = {
        "id": new_id(),
        "createdAt": now_iso(),
        "source": "qq",
        "channel": "qq",
        "userId": qq_user.strip(),
        "nickname": nickname.strip(),
        "parser": "qq_rules",
        "rawText": raw,
        "amount": amount,
        "category": category or "未分类",
        "merchant": merchant,
        "confidence": round(confidence, 2),
        "advice": [],
    }
    entry["advice"] = build_advice(entry)
    return entry


def parse_qq_message_llm(text: str, qq_user: str = "", nickname: str = "", memory: dict | None = None) -> dict:
    extracted = extract_expense_with_llm(text.strip(), memory or {})
    return build_llm_entry(text, extracted, qq_user=qq_user, nickname=nickname)


def build_llm_entry(text: str, extracted: dict, qq_user: str = "", nickname: str = "") -> dict:
    entry = parse_qq_message_rules(text, qq_user=qq_user, nickname=nickname)
    entry["parser"] = "qq_llm"
    entry["amount"] = round(parse_json_float(extracted.get("amount")), 2)
    category = str(extracted.get("category") or "").strip()
    if category:
        entry["category"] = normalize_category(category)
    merchant = str(extracted.get("merchant") or "").strip()
    if merchant and merchant not in {"未知", "unknown", "Unknown", "无"}:
        entry["merchant"] = merchant
    confidence = parse_json_float(extracted.get("confidence"))
    if confidence > 0:
        entry["confidence"] = round(clamp(confidence, 0.1, 0.99), 2)
    advice = trim_advice(extracted.get("advice"))
    entry["advice"] = advice if advice else build_advice(entry)
    return entry


def extract_expense_with_llm(text: str, memory: dict) -> dict:
    base_url = first_non_empty(os.environ.get("LLM_BASE_URL"), os.environ.get("OPENAI_BASE_URL"))
    model = first_non_empty(os.environ.get("LLM_MODEL"), os.environ.get("OPENAI_MODEL"))
    api_key = first_non_empty(os.environ.get("LLM_API_KEY"), os.environ.get("OPENAI_API_KEY"), os.environ.get("DEEPSEEK_API_KEY"))
    if not base_url and os.environ.get("DEEPSEEK_API_KEY"):
        base_url = "https://api.deepseek.com"
    if not model and os.environ.get("DEEPSEEK_API_KEY"):
        model = "deepseek-chat"
    if not base_url or not model:
        raise RuntimeError("llm not configured")

    messages = [
        {"role": "system", "content": expense_system_prompt()},
        {"role": "user", "content": "本地记忆摘要：" + compact_memory(memory) + "\n用户输入：" + text},
    ]
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 500,
        "response_format": {"type": "json_object"},
    }
    try:
        content = chat_completion(base_url, api_key, payload)
    except RuntimeError:
        payload.pop("response_format", None)
        content = chat_completion(base_url, api_key, payload)
    return json.loads(extract_json_object(content))


def chat_completion(base_url: str, api_key: str, payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(chat_completions_url(base_url), data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    if api_key:
        request.add_header("Authorization", "Bearer " + api_key)

    try:
        with urllib.request.urlopen(request, timeout=14) as response:
            response_body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError("llm status " + str(exc.code) + ": " + truncate(detail, 500)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc

    parsed = json.loads(response_body)
    choices = parsed.get("choices") or []
    if not choices:
        raise RuntimeError("llm returned empty choices")
    message = choices[0].get("message") or {}
    content = str(message.get("content") or "").strip()
    if not content:
        raise RuntimeError("llm returned empty content")
    return content


def expense_system_prompt() -> str:
    return """你是大学生理财陪伴产品里的记账抽取 agent。
只返回 JSON，不要 Markdown，不要解释。
任务：从用户自然语言中抽取一条消费流水。
金额统一换算成人民币元，数字类型。例如 6毛钱=0.6，5角=0.5，三块五如果能判断则为3.5。
category 必须从以下集合中选择：餐饮、交通、学习、AI工具、社交礼物、生活用品、娱乐、数码、服饰、基金、未分类。
DeepSeek/OpenAI/ChatGPT/API/token/云服务/做网页/服务器 等开发或模型调用支出归为 AI工具。
如果没有真实花钱金额，amount 为 0，confidence 降低。
advice 给 1-2 条短建议，适合大学生预算管理，不提供投资建议。
返回字段：description, amount, category, merchant, confidence, advice。""".strip()


def chat_completions_url(base_url: str) -> str:
    base_url = base_url.rstrip("/")
    if base_url.endswith("/chat/completions"):
        return base_url
    if base_url.endswith("/v1"):
        return base_url + "/chat/completions"
    return base_url + "/v1/chat/completions"


def extract_json_object(content: str) -> str:
    content = content.strip()
    if content.startswith("```json"):
        content = content.removeprefix("```json")
    elif content.startswith("```"):
        content = content.removeprefix("```")
    if content.endswith("```"):
        content = content.removesuffix("```")
    content = content.strip()
    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        return content[start : end + 1]
    return content


def parse_amount(raw: str) -> float:
    for pattern, multiplier in AMOUNT_PATTERNS:
        match = pattern.search(raw)
        if match:
            return round(float(match.group(1)) * multiplier, 2)

    expression = re.search(r"(?:花了|用了|消费|付了|买了|吃了|是)\s*([0-9]+(?:\.[0-9]+)?(?:\s*[+＋]\s*[0-9]+(?:\.[0-9]+)?)+)", raw)
    if expression:
        parts = re.split(r"[+＋]", expression.group(1))
        return round(sum(float(part.strip()) for part in parts if part.strip()), 2)

    bare_amount = re.search(r"(?:花了|用了|消费|付了|买了|吃了|花费了|支出)\s*([0-9]+(?:\.[0-9]+)?)", raw)
    if bare_amount:
        return round(float(bare_amount.group(1)), 2)

    if "半" in raw and ("元" in raw or "块" in raw):
        return 0.5

    value = parse_chinese_money(raw)
    return value if value is not None else 0.0


def parse_chinese_money(raw: str) -> float | None:
    cn = r"[零〇一二两三四五六七八九十百]+"
    yuan_pattern = re.compile(rf"({cn})\s*(?:块|元)(?:钱)?\s*({cn})?\s*(?:毛|角)?\s*({cn})?\s*分?")
    jiao_pattern = re.compile(rf"({cn})\s*(?:毛|角)")
    fen_pattern = re.compile(rf"({cn})\s*分")

    match = yuan_pattern.search(raw)
    if match:
        yuan = chinese_number(match.group(1))
        if yuan is None:
            return None
        value = float(yuan)
        if match.group(2):
            jiao = chinese_number(match.group(2))
            if jiao is not None:
                value += jiao / 10
        if match.group(3):
            fen = chinese_number(match.group(3))
            if fen is not None:
                value += fen / 100
        return round(value, 2)

    match = jiao_pattern.search(raw)
    if match:
        jiao = chinese_number(match.group(1))
        return round(jiao / 10, 2) if jiao is not None else None

    match = fen_pattern.search(raw)
    if match:
        fen = chinese_number(match.group(1))
        return round(fen / 100, 2) if fen is not None else None

    return None


def chinese_number(value: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if value == "十":
        return 10
    if "百" in value:
        left, _, right = value.partition("百")
        hundreds = 1 if not left else single_chinese_digit(left, digits)
        if hundreds is None:
            return None
        rest = 0
        if right:
            parsed = chinese_number(right.lstrip("零〇"))
            if parsed is None:
                return None
            rest = parsed
        return hundreds * 100 + rest
    if "十" in value:
        left, _, right = value.partition("十")
        tens = 1 if not left else single_chinese_digit(left, digits)
        if tens is None:
            return None
        ones = 0
        if right:
            ones = single_chinese_digit(right, digits)
            if ones is None:
                return None
        return tens * 10 + ones
    if len(value) == 1:
        return single_chinese_digit(value, digits)

    total = 0
    for char in value:
        if char not in digits:
            return None
        total = total * 10 + digits[char]
    return total


def single_chinese_digit(value: str, digits: dict[str, int]) -> int | None:
    return digits.get(value) if len(value) == 1 else None


def classify_category(raw: str) -> tuple[str, float]:
    text = raw.lower()
    for category in load_finance_rules().get("categories", []):
        name = str(category.get("name") or "").strip()
        keywords = category.get("keywords") or []
        for keyword in keywords:
            if str(keyword).lower() in text:
                return name, 0.62
    return "未分类", 0.28


def detect_merchant(raw: str) -> str:
    text = raw.lower()
    for merchant in load_finance_rules().get("merchants", []):
        keyword = str(merchant.get("keyword") or "").strip()
        name = str(merchant.get("name") or "").strip()
        if keyword and keyword.lower() in text:
            return name
    return ""


def build_advice(entry: dict) -> list[str]:
    if entry["amount"] <= 0:
        return ["这条 QQ 记录缺少金额，补充金额后才能进入预算统计。"]
    if entry["category"] == "餐饮" and entry["amount"] >= 35:
        return ["这笔餐饮偏高，可以标记为聚餐或特殊支出，避免误判日常饭费。"]
    if entry["category"] == "交通" and entry["amount"] >= 25:
        return ["交通支出较高，适合和地铁、公交或拼车方案做一次比较。"]
    if entry["category"] == "基金":
        return ["基金相关记录只做学习和风险理解，不构成投资建议。"]
    if entry["category"] == "AI工具":
        return ["AI/API 调用属于低频工具支出，建议单独观察月度累计。"]
    return ["已从 QQ 消息记录到共享本地流水。"]


_RULES_CACHE: dict | None = None


def load_finance_rules() -> dict:
    global _RULES_CACHE
    if _RULES_CACHE is not None:
        return _RULES_CACHE

    path = Path(os.environ.get("FINANCE_RULES_PATH") or DEFAULT_RULES_PATH)
    rules = DEFAULT_RULES
    try:
        loaded = read_json(path, {})
        if is_valid_rules(loaded):
            rules = loaded
    except (OSError, json.JSONDecodeError):
        rules = DEFAULT_RULES
    _RULES_CACHE = rules
    return rules


def is_valid_rules(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("categories"), list) and isinstance(value.get("merchants"), list)


def allowed_categories() -> set[str]:
    return {str(category.get("name") or "").strip() for category in load_finance_rules().get("categories", [])} | {"未分类"}


def normalize_category(category: str) -> str:
    if category in allowed_categories():
        return category
    lower = category.lower()
    if "api" in lower or "ai" in lower or "模型" in category:
        return "AI工具"
    if "礼物" in category or "社交" in category:
        return "社交礼物"
    return "未分类"


def trim_advice(value) -> list[str]:
    if isinstance(value, str):
        raw_items = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []

    items: list[str] = []
    for item in raw_items:
        item = str(item).strip()
        if not item:
            continue
        items.append(item)
        if len(items) == 2:
            break
    return items


def parse_json_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().rstrip("%")
    try:
        return float(text)
    except ValueError:
        return 0.0


def first_non_empty(*values) -> str:
    for value in values:
        value = str(value or "").strip()
        if value:
            return value
    return ""


def compact_memory(memory: dict) -> str:
    budget = parse_json_float(memory.get("monthlyBudget")) or 0
    parts = [f"月预算 {budget:.2f} 元"]
    categories = memory.get("topCategories") or []
    if isinstance(categories, list) and categories:
        summary = []
        for item in categories[:4]:
            if not isinstance(item, dict):
                continue
            summary.append(f"{item.get('category', '未分类')} {parse_json_float(item.get('total')):.2f}元/{int(parse_json_float(item.get('count')))}次")
        if summary:
            parts.append("高频分类：" + "；".join(summary))
    tags = memory.get("knowledgeTags") or []
    if isinstance(tags, list) and tags:
        parts.append("知识标签：" + "、".join(str(tag) for tag in tags))
    return "；".join(parts)


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[:limit] + "..."


def safe_user_error(exc: Exception) -> str:
    message = str(exc).replace("\n", " ").replace("\r", " ")
    return truncate(message or "未知错误", 180)


def load_profile(data_dir: Path) -> dict:
    profile = read_json(data_dir / "profile.json", {})
    if not isinstance(profile, dict):
        profile = {}
    profile.setdefault("monthlyBudget", 3000)
    profile.setdefault("fundCodes", ["501019", "110022", "161725"])
    profile.setdefault("interestKeywords", ["基金入门", "校园金融风险", "预算管理"])
    return profile


def ensure_profile(data_dir: Path, profile: dict) -> None:
    profile_path = data_dir / "profile.json"
    if not profile_path.exists():
        write_json(profile_path, profile)


def load_entries(data_dir: Path) -> list[dict]:
    entries = read_json(data_dir / "ledger.json", [])
    return entries if isinstance(entries, list) else []


def write_ledger(data_dir: Path, entries: list[dict]) -> dict[str, int]:
    write_json(data_dir / "ledger.json", entries)
    return rebuild_daily_ledgers(data_dir, entries)


def daily_ledger_dir(data_dir: Path) -> Path:
    return data_dir / DAILY_LEDGER_DIRNAME


def rebuild_daily_ledgers(data_dir: Path, entries: list[dict]) -> dict[str, int]:
    daily_dir = daily_ledger_dir(data_dir)
    daily_dir.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        day = entry_day(entry)
        grouped.setdefault(day, []).append(entry)

    for path in daily_dir.glob("*.json"):
        if DAY_PATTERN.match(path.stem) and path.stem not in grouped:
            path.unlink()

    for day, day_entries in sorted(grouped.items()):
        write_json(daily_dir / f"{day}.json", day_entries)
    return {day: len(grouped[day]) for day in sorted(grouped)}


def entry_day(entry: dict) -> str:
    created_at = str(entry.get("createdAt") or "").strip()
    day = created_at[:10]
    if DAY_PATTERN.match(day):
        return day
    return now_iso()[:10]


def load_memory(data_dir: Path) -> dict:
    memory = read_json(data_dir / "memory.json", {})
    return memory if isinstance(memory, dict) else {}


def load_pending_confirmations(data_dir: Path) -> list[dict]:
    pending = read_json(data_dir / "pending_confirmations.json", [])
    return pending if isinstance(pending, list) else []


def write_pending_confirmations(data_dir: Path, pending_items: list[dict]) -> None:
    write_json(data_dir / "pending_confirmations.json", pending_items)


def find_pending_payment(pending_items: list[dict], qq_user: str = "", pending_id: str = "") -> tuple[dict, int]:
    pending_id = pending_id.strip()
    qq_user = qq_user.strip()
    for index in range(len(pending_items) - 1, -1, -1):
        item = pending_items[index]
        if item.get("status") != "pending" or item.get("type") != "payment_image":
            continue
        if pending_id and item.get("id") != pending_id:
            continue
        if not pending_id and qq_user and item.get("userId") != qq_user:
            continue
        return item, index
    if pending_id:
        raise LookupError("没有找到这条待确认付款截图。")
    raise LookupError("当前没有待确认的付款截图。")


def rebuild_memory(data_dir: Path, entries: list[dict], profile: dict) -> dict:
    category_totals: dict[str, dict] = {}
    merchant_hints: dict[str, int] = {}
    tag_set: set[str] = set()

    for entry in entries:
        category = entry.get("category") or "未分类"
        amount = float(entry.get("amount") or 0)
        item = category_totals.setdefault(category, {"category": category, "count": 0, "total": 0.0, "average": 0.0})
        item["count"] += 1
        item["total"] = round(item["total"] + amount, 2)
        item["average"] = round(item["total"] / item["count"], 2)

        merchant = entry.get("merchant") or ""
        if merchant:
            merchant_hints[merchant] = merchant_hints.get(merchant, 0) + 1

        raw = (entry.get("rawText") or "").lower()
        if "基金" in raw or "定投" in raw:
            tag_set.add("fund_beginner")
        elif "信用卡" in raw or "花呗" in raw or "借呗" in raw:
            tag_set.add("credit_risk")
        elif "预算" in raw or "生活费" in raw:
            tag_set.add("budget_awareness")

    top_categories = sorted(category_totals.values(), key=lambda item: item["total"], reverse=True)[:6]
    notes = ["local memory 只保存在共享目录 shared_data/memory.json。"]
    if top_categories:
        notes.append("已根据历史流水更新偏好分类和商户线索。")

    memory = {
        "updatedAt": now_iso(),
        "monthlyBudget": profile.get("monthlyBudget", 3000),
        "topCategories": top_categories,
        "merchantHints": merchant_hints,
        "knowledgeTags": sorted(tag_set),
        "notes": notes,
    }
    write_json(data_dir / "memory.json", memory)
    return memory


def read_json(path: Path, default):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return default
    return json.loads(text)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


@contextmanager
def data_lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_path = data_dir / ".finance.lock"
    with lock_path.open("a+", encoding="utf-8") as lock:
        if fcntl is not None:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def now_iso() -> str:
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo(TIMEZONE)).isoformat(timespec="microseconds")
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(4)


def print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
