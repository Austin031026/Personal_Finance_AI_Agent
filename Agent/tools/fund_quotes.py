#!/usr/bin/env python3
"""Fetch fund quote snapshots for QQ/OpenClaw replies."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "shared_data"
DEFAULT_CACHE_DIR = ROOT / "shared_data" / "cache" / "funds"
TIMEOUT_SECONDS = 8

JSONP_PATTERN = re.compile(r"jsonpgz\((.*)\);?", re.S)
NAME_PATTERN = re.compile(r'var\s+fS_name\s*=\s*"([^"]*)"')
CODE_PATTERN = re.compile(r'var\s+fS_code\s*=\s*"([^"]*)"')
NET_WORTH_PATTERN = re.compile(r"var\s+Data_netWorthTrend\s*=\s*(\[.*?\]);", re.S)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)
    cache_dir = Path(args.cache_dir or os.environ.get("FUND_CACHE_DIR") or DEFAULT_CACHE_DIR)
    codes = args.codes or load_profile_codes(data_dir)
    if args.period in {"current-week", "previous-week"}:
        as_of = parse_date(args.as_of) if args.as_of else date.today()
        payload = build_weekly_payload(codes, as_of=as_of, period=args.period)
    else:
        payload = build_quotes_payload(codes, cache_dir=cache_dir, no_cache=args.no_cache)
    output(payload, args.format)
    return 0 if payload["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch latest fund estimate/net-value movement.")
    parser.add_argument("codes", nargs="*", help="Fund codes. Defaults to shared_data/profile.json fundCodes.")
    parser.add_argument("--data-dir", default="", help="Shared data directory. Defaults to ../shared_data.")
    parser.add_argument("--cache-dir", default="", help="Fund cache directory. Defaults to shared_data/cache/funds.")
    parser.add_argument("--format", choices=("qq", "json"), default="qq")
    parser.add_argument("--no-cache", action="store_true", help="Do not read cached quotes when online sources fail.")
    parser.add_argument("--period", choices=("latest", "current-week", "previous-week"), default="latest", help="latest shows the newest quote; previous-week/current-week shows trading-day history.")
    parser.add_argument("--as-of", default="", help="Anchor date YYYY-MM-DD for weekly periods. Defaults to today.")
    return parser


def build_quotes_payload(codes: list[str], cache_dir: Path, no_cache: bool = False) -> dict:
    clean_codes = dedupe_codes(codes)
    if not clean_codes:
        return {"ok": False, "funds": [], "reply": "你还没有设置基金代码。可以先在 shared_data/profile.json 里加 fundCodes。"}
    cache_dir.mkdir(parents=True, exist_ok=True)
    funds = [quote_for(code, cache_dir=cache_dir, no_cache=no_cache) for code in clean_codes]
    return {
        "ok": any(item.get("ok") for item in funds),
        "funds": funds,
        "generatedAt": now_iso(),
        "reply": format_qq_reply(funds),
    }


def build_weekly_payload(codes: list[str], as_of: date, period: str) -> dict:
    clean_codes = dedupe_codes(codes)
    if not clean_codes:
        return {"ok": False, "funds": [], "reply": "你还没有设置基金代码。可以先在 shared_data/profile.json 里加 fundCodes。"}
    offset = -1 if period == "previous-week" else 0
    start, end = week_bounds(as_of, offset)
    funds = [weekly_for(code, start, end, period) for code in clean_codes]
    return {
        "ok": any(item.get("ok") for item in funds),
        "type": "fund_weekly",
        "period": period,
        "start": start.isoformat(),
        "endExclusive": end.isoformat(),
        "funds": funds,
        "generatedAt": now_iso(),
        "reply": format_weekly_reply(funds, start, end, period),
    }


def quote_for(code: str, cache_dir: Path, no_cache: bool = False) -> dict:
    errors = []
    for fetcher in (fetch_estimate_jsonp, fetch_latest_net_worth):
        try:
            quote = fetcher(code)
            quote["ok"] = True
            quote["fetchedAt"] = now_iso()
            write_cache(cache_dir, quote)
            return quote
        except Exception as exc:
            errors.append(f"{fetcher.__name__}: {safe_error(exc)}")

    if not no_cache:
        cached = read_cache(cache_dir, code)
        if cached:
            cached["ok"] = True
            cached["source"] = "cache"
            cached["errors"] = errors
            return cached

    return {
        "ok": False,
        "fundcode": code,
        "name": "未知基金",
        "source": "unavailable",
        "errors": errors,
        "error": "联网获取失败，也没有可用缓存。",
    }


def weekly_for(code: str, start: date, end: date, period: str) -> dict:
    try:
        history = fetch_fund_history(code)
        daily = [item for item in history["daily"] if start <= parse_date(item["date"]) < end]
        weekly_return = compound_return([item["dailyGrowth"] for item in daily])
        return {
            "ok": True,
            "fundcode": history["fundcode"],
            "name": history["name"],
            "period": period,
            "start": start.isoformat(),
            "endExclusive": end.isoformat(),
            "tradingDayCount": len(daily),
            "daily": daily,
            "weeklyReturn": weekly_return,
            "source": history["source"],
            "fetchedAt": now_iso(),
        }
    except Exception as exc:
        return {
            "ok": False,
            "fundcode": code,
            "name": "未知基金",
            "period": period,
            "start": start.isoformat(),
            "endExclusive": end.isoformat(),
            "daily": [],
            "weeklyReturn": 0.0,
            "source": "unavailable",
            "error": safe_error(exc),
        }


def fetch_estimate_jsonp(code: str) -> dict:
    raw = fetch_text(f"https://fundgz.1234567.com.cn/js/{code}.js")
    match = JSONP_PATTERN.search(raw.strip())
    if not match:
        raise ValueError("invalid fundgz JSONP")
    quote = json.loads(match.group(1))
    growth = parse_float(quote.get("gszzl"))
    return enrich({
        "fundcode": str(quote.get("fundcode") or code),
        "name": str(quote.get("name") or ""),
        "jzrq": str(quote.get("jzrq") or ""),
        "dwjz": str(quote.get("dwjz") or ""),
        "gsz": str(quote.get("gsz") or ""),
        "gszzl": format_number(growth),
        "gztime": str(quote.get("gztime") or ""),
        "quoteKind": "estimate",
        "source": "fundgz.1234567.com.cn",
    })


def fetch_latest_net_worth(code: str) -> dict:
    raw = fetch_text(f"https://fund.eastmoney.com/pingzhongdata/{code}.js")
    history = parse_eastmoney_history(raw, code)
    if not history["daily"]:
        raise ValueError("empty net-worth trend")
    latest = history["daily"][-1]
    return enrich({
        "fundcode": history["fundcode"],
        "name": history["name"],
        "jzrq": latest["date"],
        "dwjz": format_number(latest["netValue"], digits=4),
        "gsz": "",
        "gszzl": format_number(latest["dailyGrowth"]),
        "gztime": latest["date"],
        "quoteKind": "latest_net_value",
        "source": history["source"],
    })


def fetch_fund_history(code: str) -> dict:
    raw = fetch_text(f"https://fund.eastmoney.com/pingzhongdata/{code}.js")
    return parse_eastmoney_history(raw, code)


def parse_eastmoney_history(raw: str, code: str) -> dict:
    name_match = NAME_PATTERN.search(raw)
    code_match = CODE_PATTERN.search(raw)
    trend_match = NET_WORTH_PATTERN.search(raw)
    if not trend_match:
        raise ValueError("missing Data_netWorthTrend")
    trend = json.loads(trend_match.group(1))
    if not trend:
        raise ValueError("empty net-worth trend")
    daily = []
    for item in trend:
        daily.append({
            "date": date.fromtimestamp(float(item["x"]) / 1000).isoformat(),
            "netValue": round(parse_float(item.get("y")), 4),
            "dailyGrowth": round(parse_float(item.get("equityReturn")), 2),
        })
    return {
        "fundcode": code_match.group(1) if code_match else code,
        "name": name_match.group(1) if name_match else "",
        "daily": daily,
        "source": "fund.eastmoney.com",
    }


def enrich(quote: dict) -> dict:
    growth = parse_float(quote.get("gszzl"))
    quote["estimatedGrowthValue"] = round(growth, 2)
    quote["direction"] = "上涨" if growth > 0 else "下跌" if growth < 0 else "持平"
    abs_growth = abs(growth)
    if abs_growth >= 2:
        quote["riskLabel"] = "波动较高"
    elif abs_growth >= 1:
        quote["riskLabel"] = "中等波动"
    else:
        quote["riskLabel"] = "低波动"
    return quote


def format_qq_reply(funds: list[dict]) -> str:
    if not funds:
        return "你还没有设置基金代码。"
    lines = ["📈 基金涨幅速览"]
    today = date.today().isoformat()
    stale_count = 0
    for item in funds:
        if not item.get("ok"):
            lines.append(f"{item.get('fundcode', '')}：获取失败，{item.get('error', '暂无数据')}")
            continue
        growth = parse_float(item.get("gszzl"))
        sign = "+" if growth > 0 else ""
        name = item.get("name") or "未知基金"
        code = item.get("fundcode") or ""
        day = item.get("gztime") or item.get("jzrq") or ""
        kind = "估算" if item.get("quoteKind") == "estimate" else "最新净值"
        if str(item.get("jzrq") or "")[:10] != today and str(item.get("gztime") or "")[:10] != today:
            stale_count += 1
        lines.append(f"{code} {name}：{sign}{growth:.2f}%（{kind}，{day}，{item.get('riskLabel', '')}）")
    if stale_count:
        lines.append("提示：有数据不是今天更新，可能因为现在是非交易日/接口未出最新估值。")
    lines.append("只做行情展示和风险理解，不构成投资建议。")
    return "\n".join(lines)


def format_weekly_reply(funds: list[dict], start: date, end: date, period: str) -> str:
    label = "上周" if period == "previous-week" else "本周"
    lines = [f"📈 基金{label}涨跌（{start.isoformat()} 至 {(end - timedelta(days=1)).isoformat()}）"]
    for item in funds:
        code = item.get("fundcode") or ""
        if not item.get("ok"):
            lines.append(f"{code}：获取失败，{item.get('error', '暂无数据')}")
            continue
        name = item.get("name") or "未知基金"
        weekly = parse_float(item.get("weeklyReturn"))
        sign = "+" if weekly > 0 else ""
        lines.append(f"{code} {name}：{label}累计 {sign}{weekly:.2f}%")
        daily = item.get("daily") or []
        if daily:
            daily_text = "；".join(format_daily_growth(day) for day in daily)
            lines.append("交易日：" + daily_text)
        else:
            lines.append("这段时间没有净值交易日数据。")
    lines.append("颗粒度：能到每个交易日净值涨跌；周末/节假日没有单独涨跌。")
    lines.append("只做行情展示和风险理解，不构成投资建议。")
    return "\n".join(lines)


def format_daily_growth(item: dict) -> str:
    growth = parse_float(item.get("dailyGrowth"))
    sign = "+" if growth > 0 else ""
    return f"{item.get('date')} {sign}{growth:.2f}%"


def load_profile_codes(data_dir: Path) -> list[str]:
    profile = read_json(data_dir / "profile.json", {})
    codes = profile.get("fundCodes") if isinstance(profile, dict) else []
    return [str(code) for code in codes] if isinstance(codes, list) else []


def dedupe_codes(codes: list[str]) -> list[str]:
    result = []
    seen = set()
    for code in codes:
        clean = re.sub(r"\D", "", str(code))
        if not clean or clean in seen:
            continue
        seen.add(clean)
        result.append(clean)
    return result


def fetch_text(url: str) -> str:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 OpenClaw fund quote", "Accept": "*/*"})
    with urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return resp.read().decode("utf-8-sig", errors="replace")


def write_cache(cache_dir: Path, quote: dict) -> None:
    code = str(quote.get("fundcode") or "")
    if not code:
        return
    path = cache_dir / f"{code}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(quote, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_cache(cache_dir: Path, code: str) -> dict:
    path = cache_dir / f"{code}.json"
    value = read_json(path, {})
    return value if isinstance(value, dict) and value.get("fundcode") else {}


def read_json(path: Path, default):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return default
    return json.loads(text)


def parse_float(value) -> float:
    try:
        return float(str(value).strip() or 0)
    except (TypeError, ValueError):
        return 0.0


def compound_return(values: list[float]) -> float:
    total = 1.0
    for value in values:
        total *= 1 + parse_float(value) / 100
    return round((total - 1) * 100, 2)


def week_bounds(as_of: date, offset: int) -> tuple[date, date]:
    monday = as_of - timedelta(days=as_of.weekday())
    start = monday + timedelta(days=offset * 7)
    return start, start + timedelta(days=7)


def parse_date(value: str) -> date:
    return date.fromisoformat(value.strip())


def format_number(value: float, digits: int = 2) -> str:
    return f"{float(value):.{digits}f}"


def safe_error(exc: Exception) -> str:
    return str(exc).replace("\n", " ")[:160]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def output(payload: dict, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("reply", json.dumps(payload, ensure_ascii=False)))


if __name__ == "__main__":
    raise SystemExit(main())
