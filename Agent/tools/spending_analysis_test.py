import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import spending_analysis


class SpendingAnalysisTest(unittest.TestCase):
    def test_compare_uses_demo_previous_week_and_flags_big_items(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)
            (data_dir / "ledger_daily").mkdir(parents=True)
            (data_dir / "ledger_daily" / "2026-05-16.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "current-food",
                            "createdAt": "2026-05-16T08:00:00+08:00",
                            "amount": 33.14,
                            "category": "餐饮",
                            "rawText": "早餐",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data_dir / "demo_previous_week.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "demo-phone",
                            "createdAt": "2026-05-05T20:00:00+08:00",
                            "amount": 3299,
                            "category": "数码",
                            "rawText": "买手机",
                            "source": "demo",
                            "isDemo": True,
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data_dir / "income_monthly").mkdir(parents=True)
            (data_dir / "income_monthly" / "2026-05.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "phone-reimbursement",
                            "createdAt": "2026-05-16T10:00:00+08:00",
                            "amount": 3000,
                            "category": "报销",
                            "payer": "父母",
                            "rawText": "爸妈报销买手机",
                            "relatedExpenseId": "demo-phone",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            report = spending_analysis.build_compare_report(
                data_dir,
                spending_analysis.DEFAULT_GROUPS,
                date(2026, 5, 16),
                use_demo_previous=True,
            )

            self.assertTrue(report["demoDataUsed"])
            self.assertEqual(report["period"]["total"], 33.14)
            self.assertEqual(report["previousPeriod"]["total"], 3299)
            self.assertEqual(report["previousPeriod"]["groups"][0]["name"], "购物")
            self.assertEqual(report["previousPeriod"]["bigItems"][0]["title"], "买手机")
            self.assertEqual(report["previousPeriod"]["bigItems"][0]["reimbursedAmount"], 3000)
            self.assertEqual(report["previousPeriod"]["bigItems"][0]["netAmount"], 299)
            self.assertIn("上周大头", report["qqText"])
            self.assertIn("已报销 3000.00 元", report["qqText"])

    def test_weekly_summary_groups_food_and_transit(self):
        entries = [
            {"id": "food", "createdAt": "2026-05-16T08:00:00+08:00", "amount": 10, "category": "餐饮", "rawText": "早餐"},
            {"id": "metro", "createdAt": "2026-05-16T09:00:00+08:00", "amount": 3, "category": "交通", "rawText": "地铁"},
        ]
        report = spending_analysis.build_weekly_report(
            entries,
            spending_analysis.DEFAULT_GROUPS,
            date(2026, 5, 11),
            date(2026, 5, 18),
        )
        groups = {item["name"]: item for item in report["period"]["groups"]}

        self.assertEqual(groups["饮食"]["amount"], 10)
        self.assertEqual(groups["通勤出行"]["amount"], 3)
        self.assertIn("结构：", report["qqText"])

    def test_over_reimbursement_shows_surplus(self):
        entries = [
            {"id": "phone", "createdAt": "2026-05-16T20:00:00+08:00", "amount": 3299, "category": "数码", "rawText": "买手机"},
        ]
        incomes = [
            {
                "id": "reimbursed",
                "createdAt": "2026-05-16T21:00:00+08:00",
                "amount": 3500,
                "category": "报销",
                "relatedExpenseId": "phone",
                "rawText": "爸妈报销买手机",
            }
        ]

        report = spending_analysis.build_weekly_report(
            entries,
            spending_analysis.DEFAULT_GROUPS,
            date(2026, 5, 11),
            date(2026, 5, 18),
            income_entries=incomes,
        )

        item = report["period"]["bigItems"][0]
        self.assertEqual(item["netAmount"], 0)
        self.assertEqual(item["reimbursementSurplus"], 201)
        self.assertIn("覆盖原支出后多 201.00 元", report["qqText"])


if __name__ == "__main__":
    unittest.main()
