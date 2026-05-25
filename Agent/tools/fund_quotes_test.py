import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import fund_quotes


class FundQuotesTest(unittest.TestCase):
    def test_parse_latest_net_worth_from_eastmoney_js(self):
        sample = '''
        var fS_name = "测试基金";
        var fS_code = "000001";
        var Data_netWorthTrend = [{"x":1778774400000,"y":1.2345,"equityReturn":1.23,"unitMoney":""}];
        '''
        with patch("fund_quotes.fetch_text", return_value=sample):
            quote = fund_quotes.fetch_latest_net_worth("000001")

        self.assertEqual(quote["fundcode"], "000001")
        self.assertEqual(quote["name"], "测试基金")
        self.assertEqual(quote["jzrq"], "2026-05-15")
        self.assertEqual(quote["dwjz"], "1.2345")
        self.assertEqual(quote["gszzl"], "1.23")
        self.assertEqual(quote["quoteKind"], "latest_net_value")
        self.assertEqual(quote["direction"], "上涨")

    def test_weekly_payload_contains_trading_day_granularity(self):
        sample = '''
        var fS_name = "测试基金";
        var fS_code = "000001";
        var Data_netWorthTrend = [
          {"x":1777824000000,"y":1.0000,"equityReturn":0.10,"unitMoney":""},
          {"x":1777910400000,"y":1.0100,"equityReturn":1.00,"unitMoney":""},
          {"x":1777996800000,"y":1.0050,"equityReturn":-0.50,"unitMoney":""},
          {"x":1778083200000,"y":1.0200,"equityReturn":1.49,"unitMoney":""}
        ];
        '''
        with patch("fund_quotes.fetch_text", return_value=sample):
            payload = fund_quotes.build_weekly_payload(["000001"], fund_quotes.parse_date("2026-05-16"), "previous-week")

        fund = payload["funds"][0]
        self.assertEqual(fund["tradingDayCount"], 4)
        self.assertEqual(fund["daily"][0]["date"], "2026-05-04")
        self.assertIn("交易日：2026-05-04 +0.10%", payload["reply"])
        self.assertIn("颗粒度：能到每个交易日净值涨跌", payload["reply"])

    def test_parse_estimate_jsonp(self):
        sample = 'jsonpgz({"fundcode":"000001","name":"测试基金","jzrq":"2026-05-15","dwjz":"1.0000","gsz":"1.0123","gszzl":"1.23","gztime":"2026-05-15 15:00"});'
        with patch("fund_quotes.fetch_text", return_value=sample):
            quote = fund_quotes.fetch_estimate_jsonp("000001")

        self.assertEqual(quote["quoteKind"], "estimate")
        self.assertEqual(quote["estimatedGrowthValue"], 1.23)
        self.assertEqual(quote["riskLabel"], "中等波动")

    def test_reply_mentions_stale_data(self):
        reply = fund_quotes.format_qq_reply(
            [
                {
                    "ok": True,
                    "fundcode": "000001",
                    "name": "测试基金",
                    "gszzl": "-0.50",
                    "jzrq": "2026-05-15",
                    "gztime": "2026-05-15",
                    "quoteKind": "latest_net_value",
                    "riskLabel": "低波动",
                }
            ]
        )

        self.assertIn("000001 测试基金：-0.50%", reply)
        self.assertIn("不构成投资建议", reply)


if __name__ == "__main__":
    unittest.main()
