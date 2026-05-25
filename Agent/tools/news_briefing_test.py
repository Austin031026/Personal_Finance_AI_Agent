import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import news_briefing


class NewsBriefingTest(unittest.TestCase):
    def test_parse_rss_sample(self):
        sample = """
        <rss>
          <channel>
            <item>
              <title>Markets rise as inflation cools</title>
              <link>https://example.com/markets</link>
              <description><![CDATA[<p>Investors watched rates and consumer prices.</p>]]></description>
              <pubDate>Sat, 16 May 2026 03:00:00 GMT</pubDate>
            </item>
          </channel>
        </rss>
        """

        items = news_briefing.parse_rss(sample, news_briefing.Feed("Test RSS", "https://example.com/rss", "business"))

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Markets rise as inflation cools")
        self.assertIn("Investors watched rates", items[0]["summary"])
        self.assertIn("财经/市场", items[0]["tags"])

    def test_parse_atom_sample(self):
        sample = """
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>Anthropic raises new funding after Claude release</title>
            <link href="https://example.com/anthropic" rel="alternate" />
            <summary>Investors watched the AI model company's valuation.</summary>
            <updated>2026-05-16T03:00:00Z</updated>
          </entry>
        </feed>
        """

        items = news_briefing.parse_rss(sample, news_briefing.Feed("Atom AI", "https://example.com/feed", "ai"))

        self.assertEqual(items[0]["link"], "https://example.com/anthropic")
        self.assertIn("AI/科技投资", items[0]["tags"])

    def test_selection_caps_politics_and_prioritizes_ai_interest(self):
        items = [
            {
                "title": "Celebrity attends a red carpet event",
                "summary": "Entertainment update.",
                "source": "Example",
                "section": "world",
                "published": "2026-05-16T03:00:00+00:00",
                "tags": ["综合"],
            },
            {
                "title": "Government announces new election policy",
                "summary": "The president discussed diplomacy.",
                "source": "Politics RSS",
                "section": "politics",
                "published": "2026-05-16T02:00:00+00:00",
                "tags": ["政治/国际"],
            },
            {
                "title": "Anthropic raises funding after Claude model release",
                "summary": "AI investors watched valuation and startup financing.",
                "source": "AI RSS",
                "section": "ai",
                "published": "2026-05-16T01:00:00+00:00",
                "tags": ["AI/科技投资"],
            },
            {
                "title": "Another government election update",
                "summary": "The president discussed policy.",
                "source": "Politics RSS",
                "section": "politics",
                "published": "2026-05-16T00:00:00+00:00",
                "tags": ["政治/国际"],
            },
        ]

        ranked = news_briefing.rank_items(items, interests=["AI科技投资"], query="最近有哪些新闻", fund_codes=[])
        selected = news_briefing.select_items(ranked, limit=3, query="最近有哪些新闻")
        categories = [item["category"] for item in selected]

        self.assertEqual(categories.count("政治/国际"), 1)
        self.assertIn("AI/科技投资", categories)
        self.assertIn("政治/国际", categories)

    def test_payload_does_not_fallback_to_demo_news(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "profile.json").write_text(
                json.dumps({"interestKeywords": ["基金入门"], "fundCodes": ["501019"]}, ensure_ascii=False),
                encoding="utf-8",
            )
            cache_dir = data_dir / "cache"
            with patch("news_briefing.fetch_all_feeds", return_value=[]):
                payload = news_briefing.build_payload("近期新闻", data_dir=data_dir, cache_dir=cache_dir, no_cache=False)

        self.assertFalse(payload["ok"])
        self.assertNotIn("Demo", payload["reply"])
        self.assertIn("不会用 demo 新闻", payload["reply"])

    def test_generic_institutional_loan_is_not_campus_risk(self):
        tags = news_briefing.tags_for("AIIB OKs $250m loan for Beijing natural gas project", "business")

        self.assertIn("财经/市场", tags)
        self.assertNotIn("校园风险", tags)

    def test_generic_corporate_fraud_is_not_campus_risk(self):
        tags = news_briefing.tags_for("Company agrees to settle civil fraud case", "business")

        self.assertNotIn("校园风险", tags)

    def test_similar_rss_titles_are_deduped(self):
        first = "AIIB loans $250m for Beijing coal-to-gas conversion"
        second = "AIIB OKs $250m loan for Beijing's natural gas project"

        self.assertTrue(news_briefing.is_duplicate_title(second, [first]))

    def test_daily_tip_mentions_ai_investment_when_ai_interest_exists(self):
        ranked = [
            {
                "title": "Kimi maker Moonshot AI discusses model updates",
                "category": "AI/科技投资",
            }
        ]

        tip = news_briefing.build_daily_tip(ranked, interests=["AI科技投资"])

        self.assertIn("未上市", tip["text"])
        self.assertIn("Kimi", tip["text"])

    def test_cache_fallback_formats_qq_reply(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            root = Path(raw_dir)
            data_dir = root / "data"
            cache_dir = root / "cache"
            data_dir.mkdir()
            cache_dir.mkdir()
            (data_dir / "profile.json").write_text(
                json.dumps({"interestKeywords": ["预算管理"], "fundCodes": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            (cache_dir / "qq-recent-2026-05-16.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "title": "Consumer prices shift household budgets",
                                "summary": "Students may need to watch weekly spending.",
                                "source": "BBC Business",
                                "section": "business",
                                "link": "https://example.com",
                                "published": "2026-05-16T02:00:00+00:00",
                                "tags": ["消费/预算"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with patch("news_briefing.fetch_all_feeds", return_value=[]):
                payload = news_briefing.build_payload("近期新闻", data_dir=data_dir, cache_dir=cache_dir)

        self.assertTrue(payload["ok"])
        self.assertEqual(payload["source"], "cache")
        self.assertIn("近期 Day Brief", payload["reply"])
        self.assertIn("今日", payload["reply"].splitlines()[1])
        self.assertIn("Consumer prices", payload["reply"])
        self.assertIn("核心：Students may need to watch weekly spending.", payload["reply"])
        self.assertNotIn("BBC Business", payload["reply"])
        self.assertNotIn("05-16", payload["reply"])
        self.assertIn("tips", payload["reply"])

    def test_core_summary_is_one_short_sentence(self):
        text = "第一句话说明核心信息。第二句话是额外背景，不应该默认展示。"

        self.assertEqual(news_briefing.core_summary(text), "第一句话说明核心信息。")

    def test_core_summary_skips_question_and_boilerplate(self):
        text = "你会先看什么？36氪获悉，近日，网易新闻接入DeepSeek-V4大模型。后面是背景。"

        self.assertEqual(news_briefing.core_summary(text), "网易新闻接入DeepSeek-V4大模型。")


if __name__ == "__main__":
    unittest.main()
