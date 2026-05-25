import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import income_memory


class IncomeMemoryTest(unittest.TestCase):
    def test_add_reimbursement_links_phone_expense_and_splits_monthly(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)
            (data_dir / "ledger.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "phone-expense",
                            "createdAt": "2026-05-05T20:15:00+08:00",
                            "rawText": "买手机",
                            "amount": 3299,
                            "category": "数码",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            income, count = income_memory.add_income(
                data_dir,
                text="爸比把买手机的钱报销了3k",
                qq_user="u1",
                nickname="Austin",
                income_date="2026-05-16",
            )

            self.assertEqual(count, 1)
            self.assertEqual(income["amount"], 3000)
            self.assertEqual(income["category"], "报销")
            self.assertEqual(income["payer"], "父母")
            self.assertEqual(income["relatedExpenseId"], "phone-expense")
            self.assertTrue((data_dir / "income_monthly" / "2026-05.json").exists())

            summary = income_memory.summarize_income(data_dir, "2026-05")
            self.assertEqual(summary["total"], 3000)
            self.assertIn("买手机", summary["reply"])

    def test_income_amount_prefers_money_unit_over_date(self):
        self.assertEqual(income_memory.infer_income_amount("2026-05-16 爸妈报销买手机3000元"), 3000)
        self.assertEqual(income_memory.infer_income_amount("爸比报销买手机3k"), 3000)

    def test_add_pair_records_expense_and_reimbursement_together(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)

            payload = income_memory.add_expense_reimbursement_pair(
                data_dir,
                text="买手机花了3299，我爸给我报销了3500",
                qq_user="u1",
                nickname="Austin",
                income_date="2026-05-16",
                parser_mode="rules",
            )

            self.assertTrue(payload["ok"])
            self.assertEqual(payload["expense"]["amount"], 3299)
            self.assertEqual(payload["expense"]["category"], "数码")
            self.assertEqual(payload["income"]["amount"], 3500)
            self.assertEqual(payload["income"]["relatedExpenseId"], payload["expense"]["id"])
            self.assertIn("多 201.00 元", payload["reply"])

            ledger = json.loads((data_dir / "ledger.json").read_text(encoding="utf-8"))
            income = json.loads((data_dir / "income_monthly" / "2026-05.json").read_text(encoding="utf-8"))
            self.assertEqual(len(ledger), 1)
            self.assertEqual(len(income), 1)

    def test_pair_amounts_support_reimbursement_first(self):
        inferred = income_memory.infer_pair_amounts("我爸报销了3000，因为我买手机花了3299")
        self.assertEqual(inferred["expenseAmount"], 3299)
        self.assertEqual(inferred["incomeAmount"], 3000)


if __name__ == "__main__":
    unittest.main()
