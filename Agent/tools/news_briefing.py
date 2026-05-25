#!/usr/bin/env python3
"""Build an on-demand recent news briefing for QQ/OpenClaw replies."""

from __future__ import annotations

import argparse
import email.utils
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "shared_data"
DEFAULT_CACHE_DIR = ROOT / "shared_data" / "cache" / "news"
TIMEOUT_SECONDS = 8
DEFAULT_LIMIT = 5

FEEDS = [
    {"source": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "section": "ai"},
    {"source": "VentureBeat AI", "url": "https://venturebeat.com/category/ai/feed/", "section": "ai"},
    {"source": "OpenAI News", "url": "https://openai.com/news/rss.xml", "section": "ai"},
    {"source": "机器之心", "url": "https://www.jiqizhixin.com/rss", "section": "ai"},
    {"source": "量子位", "url": "https://www.qbitai.com/feed", "section": "ai"},
    {"source": "36氪", "url": "https://36kr.com/feed", "section": "tech_cn"},
    {"source": "虎嗅", "url": "https://www.huxiu.com/rss/0.xml", "section": "tech_cn"},
    {"source": "BBC Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml", "section": "business"},
    {"source": "China Daily Business", "url": "https://www.chinadaily.com.cn/rss/bizchina_rss.xml", "section": "business"},
    {"source": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "section": "world"},
    {"source": "NPR Politics", "url": "https://feeds.npr.org/1014/rss.xml", "section": "politics"},
    {"source": "NYTimes World", "url": "https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "section": "world"},
]

TAG_RE = re.compile(r"<[^>]+>")

POLITICS_KEYWORDS = [
    "politics",
    "political",
    "election",
    "president",
    "government",
    "parliament",
    "minister",
    "policy",
    "sanction",
    "diplomacy",
    "war",
    "conflict",
    "military",
    "china",
    "chinese",
    "us",
    "u.s.",
    "usa",
    "russia",
    "ukraine",
    "israel",
    "gaza",
    "taiwan",
    "hong kong",
    "trump",
    "xi",
    "政治",
    "选举",
    "总统",
    "政府",
    "议会",
    "外交",
    "制裁",
    "战争",
    "冲突",
    "军事",
    "中国",
    "美国",
    "俄罗斯",
    "乌克兰",
    "以色列",
    "加沙",
    "台湾",
    "香港",
]

INTEREST_EXPANSIONS = {
    "AI科技投资": [
        "ai",
        "artificial intelligence",
        "generative ai",
        "large language model",
        "llm",
        "model",
        "foundation model",
        "agent",
        "anthropic",
        "claude",
        "openai",
        "chatgpt",
        "kimi",
        "moonshot",
        "moonshot ai",
        "deepseek",
        "qwen",
        "gemini",
        "xai",
        "mistral",
        "nvidia",
        "amd",
        "semiconductor",
        "chip",
        "startup",
        "funding",
        "financing",
        "valuation",
        "ipo",
        "stock",
        "shares",
        "人工智能",
        "生成式ai",
        "生成式AI",
        "大模型",
        "基础模型",
        "模型",
        "智能体",
        "融资",
        "估值",
        "上市",
        "股价",
        "股票",
        "投资",
        "芯片",
        "算力",
        "英伟达",
        "寒武纪",
        "月之暗面",
        "Kimi",
        "Anthropic",
        "OpenAI",
        "DeepSeek",
        "通义千问",
        "阿里云",
        "腾讯混元",
        "字节豆包",
        "豆包",
        "百度文心",
        "智谱",
        "MiniMax",
        "阶跃星辰",
        "零一万物",
    ],
    "基金入门": [
        "fund",
        "funds",
        "etf",
        "market",
        "markets",
        "stock",
        "stocks",
        "bond",
        "bonds",
        "rate",
        "rates",
        "interest rate",
        "inflation",
        "investment",
        "investor",
        "基金",
        "市场",
        "股票",
        "债券",
        "利率",
        "通胀",
        "投资",
        "理财",
    ],
    "校园金融风险": [
        "scam",
        "phishing",
        "cyber",
        "telecom fraud",
        "online fraud",
        "payment fraud",
        "student loan",
        "student debt",
        "payday loan",
        "consumer loan",
        "credit card fraud",
        "identity theft",
        "诈骗",
        "刷单",
        "校园贷",
        "网贷",
        "消费贷",
        "债务",
        "信用卡",
        "盗刷",
        "验证码",
    ],
    "预算管理": [
        "budget",
        "spending",
        "consumer",
        "prices",
        "price",
        "cost of living",
        "inflation",
        "retail",
        "消费",
        "预算",
        "开支",
        "物价",
        "价格",
        "通胀",
        "零售",
    ],
}

QUERY_EXPANSIONS = {
    "AI": INTEREST_EXPANSIONS["AI科技投资"],
    "ai": INTEREST_EXPANSIONS["AI科技投资"],
    "人工智能": INTEREST_EXPANSIONS["AI科技投资"],
    "科技": INTEREST_EXPANSIONS["AI科技投资"],
    "大模型": INTEREST_EXPANSIONS["AI科技投资"],
    "融资": INTEREST_EXPANSIONS["AI科技投资"],
    "股票": INTEREST_EXPANSIONS["AI科技投资"] + INTEREST_EXPANSIONS["基金入门"],
    "Anthropic": INTEREST_EXPANSIONS["AI科技投资"],
    "Kimi": INTEREST_EXPANSIONS["AI科技投资"],
    "政治": POLITICS_KEYWORDS,
    "时政": POLITICS_KEYWORDS,
    "国际": POLITICS_KEYWORDS,
    "财经": INTEREST_EXPANSIONS["基金入门"] + INTEREST_EXPANSIONS["预算管理"],
    "基金": INTEREST_EXPANSIONS["基金入门"],
    "诈骗": INTEREST_EXPANSIONS["校园金融风险"],
    "风险": INTEREST_EXPANSIONS["校园金融风险"],
    "预算": INTEREST_EXPANSIONS["预算管理"],
    "消费": INTEREST_EXPANSIONS["预算管理"],
}


@dataclass(frozen=True)
class Feed:
    source: str
    url: str
    section: str


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    data_dir = Path(args.data_dir or os.environ.get("SHARED_DATA_DIR") or os.environ.get("FINANCE_DATA_DIR") or DEFAULT_DATA_DIR)
    cache_dir = Path(args.cache_dir or os.environ.get("NEWS_CACHE_DIR") or DEFAULT_CACHE_DIR)
    payload = build_payload(
        query=args.query,
        data_dir=data_dir,
        cache_dir=cache_dir,
        limit=args.limit,
        no_cache=args.no_cache,
    )
    output(payload, args.format)
    return 0 if payload.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch recent RSS news and format a concise QQ briefing.")
    parser.add_argument("--query", default="", help="User request, for example: 近期新闻 / 最近政治新闻 / 基金相关新闻")
    parser.add_argument("--data-dir", default="", help="Shared data directory. Defaults to shared_data.")
    parser.add_argument("--cache-dir", default="", help="News cache directory. Defaults to shared_data/cache/news.")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Maximum number of news items in QQ reply.")
    parser.add_argument("--format", choices=("qq", "json"), default="qq")
    parser.add_argument("--no-cache", action="store_true", help="Do not read cached RSS results when online fetch fails.")
    return parser


def build_payload(query: str, data_dir: Path, cache_dir: Path, limit: int = DEFAULT_LIMIT, no_cache: bool = False) -> dict:
    profile = load_profile(data_dir)
    interests = load_interests(profile)
    fund_codes = [str(code) for code in profile.get("fundCodes") or [] if str(code).strip()]
    fetched = fetch_all_feeds(default_feeds())
    source = "online"

    if fetched:
        write_cache(cache_dir, fetched)
    elif not no_cache:
        fetched = read_latest_cache(cache_dir)
        source = "cache" if fetched else "unavailable"
    else:
        source = "unavailable"

    if not fetched:
        reply = "近期新闻暂时获取不到：在线 RSS 请求失败，且没有可用缓存。我不会用 demo 新闻顶上。"
        return {
            "ok": False,
            "source": source,
            "generatedAt": now_iso(),
            "profileInterests": interests,
            "fundCodes": fund_codes,
            "items": [],
            "tip": {},
            "reply": reply,
        }

    ranked = rank_items(fetched, interests=interests, query=query, fund_codes=fund_codes)
    selected = select_items(ranked, limit=max(1, limit), query=query)
    tip = build_daily_tip(ranked, interests=interests)
    reply = format_qq_reply(selected, tip=tip, interests=interests, fund_codes=fund_codes, source=source)
    return {
        "ok": bool(selected),
        "source": source,
        "generatedAt": now_iso(),
        "profileInterests": interests,
        "fundCodes": fund_codes,
        "items": selected,
        "tip": tip,
        "reply": reply,
    }


def default_feeds() -> list[Feed]:
    return [Feed(**feed) for feed in FEEDS]


def fetch_all_feeds(feeds: list[Feed]) -> list[dict]:
    items: list[dict] = []
    seen = set()
    seen_titles: list[str] = []
    for feed in feeds:
        for item in fetch_feed(feed):
            title = item.get("title", "")
            key = normalize_title(title)
            if not key or key in seen or is_duplicate_title(title, seen_titles):
                continue
            seen.add(key)
            seen_titles.append(title)
            items.append(item)
    return items


def fetch_feed(feed: Feed) -> list[dict]:
    try:
        body = fetch_text(feed.url)
        return parse_rss(body, feed)
    except (ET.ParseError, OSError, TimeoutError, URLError, ValueError):
        return []


def parse_rss(body: str | bytes, feed: Feed) -> list[dict]:
    if isinstance(body, bytes):
        body = body.decode("utf-8-sig", errors="replace")
    root = ET.fromstring(body)
    if local_name(root.tag) == "feed":
        return parse_atom(root, feed)
    channel = first_child(root, "channel")
    if channel is None:
        raise ValueError("missing RSS channel")
    items = []
    for node in children_named(channel, "item"):
        title = clean_text(child_text(node, "title"))
        if not title:
            continue
        description = clean_text(child_text(node, "description") or child_text(node, "summary"))
        link = clean_text(child_text(node, "link"))
        published_dt = parse_rss_date(child_text(node, "pubDate") or child_text(node, "published"))
        items.append(
            {
                "title": title,
                "source": feed.source,
                "section": feed.section,
                "link": link,
                "summary": summarize(description),
                "published": published_dt.isoformat(timespec="seconds"),
                "tags": tags_for(title + " " + description, feed.section),
            }
        )
    return items


def parse_atom(root: ET.Element, feed: Feed) -> list[dict]:
    items = []
    for node in children_named(root, "entry"):
        title = clean_text(child_text(node, "title"))
        if not title:
            continue
        description = clean_text(child_text(node, "summary") or child_text(node, "content"))
        link = atom_link(node)
        published_dt = parse_rss_date(child_text(node, "published") or child_text(node, "updated"))
        items.append(
            {
                "title": title,
                "source": feed.source,
                "section": feed.section,
                "link": link,
                "summary": summarize(description),
                "published": published_dt.isoformat(timespec="seconds"),
                "tags": tags_for(title + " " + description, feed.section),
            }
        )
    return items


def rank_items(items: list[dict], interests: list[str], query: str = "", fund_codes: list[str] | None = None) -> list[dict]:
    fund_codes = fund_codes or []
    interest_terms = build_interest_terms(interests)
    query_terms = build_query_terms(query)
    ranked = []
    for item in items:
        text = f"{item.get('title', '')} {item.get('summary', '')} {item.get('source', '')}"
        lower = text.lower()
        tags = tags_for(text, item.get("section", ""))
        category = category_for(tags, item.get("section", ""))
        matched_interests = [term for term in interest_terms if keyword_in_text(term, lower)]
        matched_query = [term for term in query_terms if keyword_in_text(term, lower)]
        politics_hits = [term for term in POLITICS_KEYWORDS if keyword_in_text(term, lower)]
        score = recency_score(item.get("published"))
        score += min(len(matched_interests), 4) * 3.0
        score += min(len(matched_query), 5) * 2.5
        if category == "AI/科技投资":
            score += 4.0
        if item.get("section") in {"ai", "tech_cn"}:
            score += 1.5
        if politics_hits:
            score += 1.0
        if item.get("section") == "politics":
            score += 1.0
        if item.get("section") == "world" and politics_hits:
            score += 0.5
        if fund_codes and any(keyword_in_text(term, lower) for term in INTEREST_EXPANSIONS["基金入门"]):
            score += 1.0
        enriched = dict(item)
        enriched["tags"] = tags
        enriched["category"] = category
        enriched["score"] = round(score, 2)
        enriched["matchedKeywords"] = sorted(set(matched_interests + matched_query + politics_hits))[:10]
        ranked.append(enriched)
    return sorted(ranked, key=lambda item: (item.get("score", 0), parse_item_time(item.get("published"))), reverse=True)


def select_items(ranked: list[dict], limit: int, query: str = "") -> list[dict]:
    selected: list[dict] = []
    seen = set()

    def add(item: dict) -> None:
        if len(selected) >= limit:
            return
        key = normalize_title(item.get("title", ""))
        if not key or key in seen:
            return
        seen.add(key)
        selected.append(item)

    explicit_politics = wants_topic(query, {"政治", "时政", "国际"})
    politics_limit = min(2 if explicit_politics else 1, limit)
    politics = [item for item in ranked if item.get("category") == "政治/国际"]
    non_politics = [item for item in ranked if item.get("category") != "政治/国际"]
    interest_items = [
        item
        for item in non_politics
        if item.get("matchedKeywords") or item.get("category") in {"AI/科技投资", "校园风险", "消费/预算", "财经/市场"}
    ]

    if explicit_politics:
        for item in politics[:politics_limit]:
            add(item)

    interest_quota = max(0, limit - politics_limit)
    for item in interest_items:
        if len(selected) >= interest_quota and politics:
            break
        add(item)

    if politics:
        current_politics = sum(1 for item in selected if item.get("category") == "政治/国际")
        for item in politics:
            if current_politics >= politics_limit:
                break
            before = len(selected)
            add(item)
            if len(selected) > before:
                current_politics += 1

    for item in non_politics:
        add(item)
    return selected


def build_daily_tip(ranked: list[dict], interests: list[str]) -> dict:
    risk_item = first_by_category(ranked, "校园风险")
    if risk_item:
        return {
            "title": "今日反诈小 tips",
            "text": "遇到“退款理赔、账号异常、屏幕共享、验证码、先转账验证身份”这类话术，先挂断再去官方 App 核验；验证码和屏幕共享都不要给。",
            "relatedTitle": risk_item.get("title", ""),
        }

    if "AI科技投资" in interests or first_by_category(ranked, "AI/科技投资"):
        return {
            "title": "今日理财小 tips",
            "text": "AI 公司融资或发新模型，不等于立刻有股票机会。Anthropic、Kimi/月之暗面这类公司多为未上市，普通投资者通常只能间接受益或承担概念炒作波动。",
            "relatedTitle": first_by_category(ranked, "AI/科技投资").get("title", "") if first_by_category(ranked, "AI/科技投资") else "",
        }

    tips = [
        "看财经新闻时先分清“事实、预期、观点”：事实能验证，预期会变化，观点不能直接当决策。",
        "本月预算不要只看总余额，最好看“剩余天数日均可用”，这样能更早发现月底压力。",
        "陌生链接让你填银行卡、验证码或身份证照片时，先停手；正规机构一般不会在聊天里要完整敏感信息。",
    ]
    index = datetime.now().date().toordinal() % len(tips)
    return {"title": "今日理财小 tips", "text": tips[index], "relatedTitle": ""}


def first_by_category(items: list[dict], category: str) -> dict:
    for item in items:
        if item.get("category") == category:
            return item
    return {}


def format_qq_reply(items: list[dict], tip: dict, interests: list[str], fund_codes: list[str], source: str) -> str:
    if not items:
        return "近期新闻暂时没有可用结果。"
    interest_text = "、".join(interests) if interests else "未设置兴趣词"
    if fund_codes:
        interest_text += f"；关注基金 {', '.join(fund_codes)}"
    lines = ["近期 Day Brief"]
    if tip:
        lines.append(f"{tip.get('title', '今日小 tips')}：{tip.get('text', '')}")
        lines.append("")
    lines.append(f"主线：{interest_text}；时政只保留 1-2 条重点")
    lines.append("")
    for index, item in enumerate(items, start=1):
        title = item.get("title", "").strip()
        category = item.get("category") or "综合"
        lines.append(f"{index}. [{category}] {title}")
        lines.append(f"   核心：{core_summary(item.get('summary') or '')}")
    lines.append("可回“展开第2条”或“展开tips”。新闻只做信息了解，不构成投资建议。")
    return "\n".join(lines)


def load_profile(data_dir: Path) -> dict:
    path = data_dir / "profile.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def load_interests(profile: dict) -> list[str]:
    raw = profile.get("interestKeywords")
    if not isinstance(raw, list):
        return []
    result = []
    seen = set()
    for item in raw:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def build_interest_terms(interests: list[str]) -> list[str]:
    terms = []
    for interest in interests:
        terms.append(interest)
        terms.extend(INTEREST_EXPANSIONS.get(interest, []))
    return dedupe_terms(terms)


def build_query_terms(query: str) -> list[str]:
    terms = [part for part in re.split(r"[\s,，。；;、]+", query or "") if part]
    for key, expanded in QUERY_EXPANSIONS.items():
        if key in (query or ""):
            terms.extend(expanded)
    return dedupe_terms(terms)


def wants_topic(query: str, keywords: set[str]) -> bool:
    if not query:
        return False
    return any(keyword in query for keyword in keywords)


def tags_for(text: str, section: str = "") -> list[str]:
    lower = text.lower()
    tags: list[str] = []
    if section == "ai" or any(keyword_in_text(term, lower) for term in INTEREST_EXPANSIONS["AI科技投资"]):
        tags.append("AI/科技投资")
    if section in {"politics", "world"} and any(keyword_in_text(term, lower) for term in POLITICS_KEYWORDS):
        tags.append("政治/国际")
    elif section == "politics":
        tags.append("政治/国际")
    if any(keyword_in_text(term, lower) for term in INTEREST_EXPANSIONS["基金入门"]):
        tags.append("财经/市场")
    if any(keyword_in_text(term, lower) for term in INTEREST_EXPANSIONS["校园金融风险"]):
        tags.append("校园风险")
    if any(keyword_in_text(term, lower) for term in INTEREST_EXPANSIONS["预算管理"]):
        tags.append("消费/预算")
    if section == "business" and "财经/市场" not in tags:
        tags.append("财经/市场")
    return dedupe_terms(tags) or ["综合"]


def category_for(tags: list[str], section: str = "") -> str:
    priority = ["AI/科技投资", "政治/国际", "校园风险", "财经/市场", "消费/预算"]
    for tag in priority:
        if tag in tags:
            return tag
    if section == "world":
        return "政治/国际"
    if section == "business":
        return "财经/市场"
    return "综合"


def keyword_in_text(keyword: str, lower_text: str) -> bool:
    keyword = keyword.strip().lower()
    if not keyword:
        return False
    if re.search(r"^[a-z0-9 .-]+$", keyword):
        pattern = r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])"
        return re.search(pattern, lower_text) is not None
    return keyword in lower_text


def recency_score(value: str | None) -> float:
    published = parse_item_time(value)
    if not published:
        return 0.0
    age_hours = max(0.0, (datetime.now(timezone.utc) - published.astimezone(timezone.utc)).total_seconds() / 3600)
    if age_hours <= 24:
        return 5.0
    if age_hours <= 72:
        return 3.0
    if age_hours <= 168:
        return 1.5
    return 0.0


def fetch_text(url: str) -> str:
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 OpenClaw QQ news briefing",
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        },
    )
    with urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return resp.read().decode("utf-8-sig", errors="replace")


def write_cache(cache_dir: Path, items: list[dict]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"qq-recent-{time.strftime('%Y-%m-%d')}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"generatedAt": now_iso(), "items": items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_latest_cache(cache_dir: Path) -> list[dict]:
    try:
        paths = sorted(cache_dir.glob("qq-recent-*.json"), reverse=True)
    except OSError:
        return []
    for path in paths:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items = value.get("items") if isinstance(value, dict) else value
        if isinstance(items, list) and items:
            return [item for item in items if isinstance(item, dict)]
    return []


def clean_text(text: str | None) -> str:
    text = TAG_RE.sub("", text or "")
    text = text.replace("\ufffd", "")
    text = html.unescape(text)
    return " ".join(text.split())


def summarize(text: str, limit: int = 96) -> str:
    text = clean_text(text)
    if not text:
        return "暂无摘要。"
    return text[:limit] + ("..." if len(text) > limit else "")


def core_summary(text: str, limit: int = 68) -> str:
    text = clean_text(text).strip(" -_")
    if not text or text == "暂无摘要。":
        return "这条主要看标题里的事件动向，想了解背景可以继续展开。"
    parts = re.split(r"(?<=[。！？!?])|(?<=[.!?])\s+", text)
    candidates = [part.strip() for part in parts if part.strip()]
    sentence = next((part for part in candidates if not part.endswith(("？", "?"))), candidates[0] if candidates else text)
    sentence = strip_news_boilerplate(sentence)
    sentence = sentence.rstrip("…")
    if len(sentence) > limit:
        sentence = sentence[:limit].rstrip(" ，,。；;：:") + "..."
    return sentence


def strip_news_boilerplate(text: str) -> str:
    prefixes = [
        "36氪获悉，近日，",
        "36氪获悉，",
        "据悉，",
        "据了解，",
        "近日，",
    ]
    for prefix in prefixes:
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def parse_rss_date(value: str | None) -> datetime:
    if value:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone()
        except (TypeError, ValueError):
            pass
    return datetime.now().astimezone()


def parse_item_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def format_time(value: str | None) -> str:
    parsed = parse_item_time(value)
    if not parsed:
        return "时间未知"
    return parsed.astimezone().strftime("%m-%d %H:%M")


def first_child(node: ET.Element, name: str) -> ET.Element | None:
    for child in list(node):
        if local_name(child.tag) == name:
            return child
    return None


def children_named(node: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in list(node) if local_name(child.tag) == name]


def child_text(node: ET.Element, name: str) -> str:
    child = first_child(node, name)
    return child.text if child is not None and child.text else ""


def atom_link(node: ET.Element) -> str:
    fallback = ""
    for child in children_named(node, "link"):
        href = clean_text(child.attrib.get("href") or "")
        if not href:
            continue
        rel = child.attrib.get("rel", "alternate")
        if rel == "alternate":
            return href
        if not fallback:
            fallback = href
    return fallback


def local_name(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def normalize_title(title: str) -> str:
    return re.sub(r"\W+", "", title.lower())


def is_duplicate_title(title: str, existing_titles: list[str]) -> bool:
    current = title_tokens(title)
    if not current:
        return False
    for existing in existing_titles:
        previous = title_tokens(existing)
        if not previous:
            continue
        overlap = len(current & previous) / max(1, min(len(current), len(previous)))
        if overlap >= 0.56 and len(current & previous) >= 4:
            return True
    return False


def title_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", title.lower())
    stopwords = {
        "the",
        "a",
        "an",
        "and",
        "or",
        "for",
        "to",
        "of",
        "in",
        "on",
        "s",
        "new",
    }
    return {word for word in words if len(word) >= 2 and word not in stopwords}


def dedupe_terms(terms: list[str]) -> list[str]:
    result = []
    seen = set()
    for term in terms:
        clean = str(term).strip()
        if not clean:
            continue
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(clean)
    return result


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def output(payload: dict, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("reply", json.dumps(payload, ensure_ascii=False)))


if __name__ == "__main__":
    raise SystemExit(main())
