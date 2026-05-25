import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import finance_memory


class FinanceMemoryTest(unittest.TestCase):
    def test_rules_parser_matches_shared_fixtures(self):
        fixtures = json.loads((ROOT / "shared_finance" / "parser_fixtures.json").read_text(encoding="utf-8"))

        for fixture in fixtures:
            with self.subTest(text=fixture["text"]):
                entry = finance_memory.parse_qq_message(fixture["text"], parser_mode="rules")
                self.assertEqual(entry["amount"], fixture["amount"])
                self.assertEqual(entry["category"], fixture["category"])
                self.assertEqual(entry["merchant"], fixture["merchant"])
                self.assertEqual(entry["source"], "qq")
                self.assertEqual(entry["channel"], "qq")

    def test_add_entry_writes_shared_ledger_and_rebuilds_memory(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)

            entry, count = finance_memory.add_entry(
                data_dir,
                "今天早上我吃了4¥的豆沙包",
                qq_user="12345",
                nickname="Austin",
                dry_run=False,
                parser_mode="rules",
            )

            self.assertEqual(count, 1)
            self.assertEqual(entry["amount"], 4)
            ledger = json.loads((data_dir / "ledger.json").read_text(encoding="utf-8"))
            memory = json.loads((data_dir / "memory.json").read_text(encoding="utf-8"))
            self.assertEqual(len(ledger), 1)
            self.assertEqual(memory["topCategories"][0]["category"], "餐饮")
            daily = json.loads((data_dir / "ledger_daily" / f"{entry['createdAt'][:10]}.json").read_text(encoding="utf-8"))
            self.assertEqual(len(daily), 1)
            self.assertEqual(daily[0]["id"], entry["id"])

    def test_payment_screenshot_waits_for_confirmation_before_writing_ledger(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)

            pending, pending_count = finance_memory.stage_payment_image(
                data_dir,
                amount=27.56,
                raw_text="支付成功 -27.56",
                image_path="/uploads/payment.png",
                qq_user="12345",
                nickname="Austin",
                dry_run=False,
            )

            self.assertEqual(pending_count, 1)
            self.assertEqual(pending["status"], "pending")
            self.assertFalse((data_dir / "ledger.json").exists())

            entry, count, confirmed = finance_memory.confirm_pending_payment(
                data_dir,
                text="打车回学校",
                qq_user="12345",
                nickname="Austin",
                parser_mode="rules",
                dry_run=False,
            )

            self.assertEqual(count, 1)
            self.assertEqual(entry["amount"], 27.56)
            self.assertEqual(entry["category"], "交通")
            self.assertEqual(entry["imagePath"], "/uploads/payment.png")
            self.assertEqual(entry["pendingId"], pending["id"])
            self.assertEqual(confirmed["status"], "confirmed")

            ledger = json.loads((data_dir / "ledger.json").read_text(encoding="utf-8"))
            pending_items = json.loads((data_dir / "pending_confirmations.json").read_text(encoding="utf-8"))
            daily = json.loads((data_dir / "ledger_daily" / f"{entry['createdAt'][:10]}.json").read_text(encoding="utf-8"))
            self.assertEqual(len(ledger), 1)
            self.assertEqual(len(daily), 1)
            self.assertEqual(daily[0]["pendingId"], pending["id"])
            self.assertEqual(pending_items[0]["status"], "confirmed")

    def test_cancel_payment_screenshot_does_not_write_ledger(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            data_dir = Path(raw_dir)
            finance_memory.stage_payment_image(
                data_dir,
                amount=8,
                raw_text="付款 8.00",
                qq_user="12345",
                dry_run=False,
            )

            cancelled = finance_memory.cancel_pending_payment(data_dir, qq_user="12345", dry_run=False)

            self.assertEqual(cancelled["status"], "cancelled")
            self.assertFalse((data_dir / "ledger.json").exists())
            pending_items = json.loads((data_dir / "pending_confirmations.json").read_text(encoding="utf-8"))
            self.assertEqual(pending_items[0]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
