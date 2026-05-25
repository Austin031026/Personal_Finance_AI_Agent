import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import saving_goals


USER_MD = """# USER.md

## 用户基础信息

- 当前月份：2026-05

## 本月生活费状态

- 本月生活费：3000
- 月初结转余额：500
- 本月额外收入：0
- 本月固定预留：200
- 当前已知剩余生活费：未设置
"""


class SavingGoalsTest(unittest.TestCase):
    def test_propose_and_confirm_mac_goal(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir) / "shared_data"
            user_file = Path(raw_dir) / "USER.md"
            data_dir.mkdir()
            user_file.write_text(USER_MD, encoding="utf-8")
            (data_dir / "ledger.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "food",
                            "createdAt": "2026-05-16T12:00:00+08:00",
                            "amount": 600,
                            "category": "餐饮",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            proposal = saving_goals.propose_goal(
                data_dir,
                user_file,
                date(2026, 5, 16),
                text="我的 mac 内存不够用了，想换一个新的，有国补好划算，帮我看看手上有多少钱",
                qq_user="u1",
                nickname="Austin",
            )
            self.assertEqual(proposal["goal"]["item"], "新 Mac 电脑")
            self.assertIn("还需要你告诉我大概预算", proposal["reply"])

            confirmed = saving_goals.confirm_goal(
                data_dir,
                user_file,
                date(2026, 5, 16),
                text="同意，预算 12000 元，截止月底，已经攒了 3000",
                qq_user="u1",
                nickname="Austin",
            )

            self.assertTrue(confirmed["ok"])
            self.assertEqual(confirmed["goal"]["status"], "active")
            self.assertEqual(confirmed["goal"]["targetAmount"], 12000)
            self.assertEqual(confirmed["goal"]["currentSaved"], 3000)
            self.assertEqual(confirmed["goal"]["deadline"], "2026-05-31")
            self.assertIn("每天大概要留", confirmed["reply"])

    def test_advise_purchase_uses_active_goal(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir) / "shared_data"
            user_file = Path(raw_dir) / "USER.md"
            data_dir.mkdir()
            user_file.write_text(USER_MD, encoding="utf-8")
            (data_dir / "ledger.json").write_text("[]", encoding="utf-8")
            (data_dir / "goals.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "goal",
                            "status": "active",
                            "item": "新 Mac 电脑",
                            "targetAmount": 12000,
                            "currentSaved": 3000,
                            "deadline": "2026-05-31",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            advice = saving_goals.advise_purchase(
                data_dir,
                user_file,
                date(2026, 5, 16),
                text="我想吃一个150的自助，推荐吗",
            )

            self.assertTrue(advice["ok"])
            self.assertIn(advice["recommendation"]["level"], {"谨慎", "不建议"})
            self.assertIn("新 Mac 电脑", advice["reply"])
            self.assertIn("150.00 元", advice["reply"])

    def test_balance_includes_monthly_income_records(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir) / "shared_data"
            user_file = Path(raw_dir) / "USER.md"
            data_dir.mkdir()
            user_file.write_text(USER_MD, encoding="utf-8")
            (data_dir / "ledger.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "phone",
                            "createdAt": "2026-05-05T20:00:00+08:00",
                            "amount": 3299,
                            "category": "数码",
                            "rawText": "买手机",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data_dir / "income_monthly").mkdir()
            (data_dir / "income_monthly" / "2026-05.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "reimbursed",
                            "createdAt": "2026-05-16T10:00:00+08:00",
                            "amount": 3000,
                            "category": "报销",
                            "relatedExpenseId": "phone",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            payload = saving_goals.balance_payload(data_dir, user_file, date(2026, 5, 16))

            self.assertEqual(payload["balance"]["incomeRecordsTotal"], 3000)
            self.assertEqual(payload["balance"]["estimatedRemaining"], 3001)
            self.assertIn("收入/报销记录 3000.00 元", payload["reply"])


if __name__ == "__main__":
    unittest.main()
