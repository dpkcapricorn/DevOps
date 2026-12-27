import tempfile
import unittest
from datetime import date
from pathlib import Path

import balances
import ledger
import strategy


class BalanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = self.enterContext(ledger.connect(Path(tmp.name)))
        self.today = date(2026, 5, 8)
        self.day, self.targets = balances.parse(
            "2026-05-07 3 415.33\nABC 2 150\nXYZ 3 240.33\nDEF 1 25", self.today)

    def post(self, kind, symbol, qty, amount, day="2026-05-01"):
        ledger.post(self.db, day, kind, symbol, qty, amount, 0, "",
                    str(len(ledger.entries(self.db))), self.today)

    def test_reconcile_only_changes_and_repeat(self):
        self.post("Deposit", "", 0, 100000)
        self.post("Buy", "ABC", 2, 7500)
        self.post("Buy", "XYZ", 3, 8000)
        self.post("Buy", "OTHER", 1, 5000)
        original = ledger.entries(self.db)
        rows, after = balances.preview(original, self.day, self.targets)
        self.assertEqual([r["Action"] for r in rows], ["Skip", "Correct cost", "New"])
        self.assertEqual(after, 53467)
        balances.apply(self.db, original, self.day, self.targets)
        updated = ledger.entries(self.db)
        self.assertEqual(updated[:4], original)
        self.assertEqual(len(updated), 6)
        book = ledger.account(updated)
        self.assertEqual((book.cash, book.funded, book.realised), (after, 100000, 0))
        self.assertEqual(book.holdings["XYZ"].cost, 24033)
        self.assertEqual(book.holdings["XYZ"].since, "2026-05-01")
        balances.apply(self.db, updated, self.day, self.targets)
        self.assertEqual(updated, ledger.entries(self.db))
        with self.assertRaises(ValueError):
            ledger.remove(self.db, 3)
        with self.assertRaises(ValueError):
            self.post("Buy", "XYZ", 1, 100)

    def test_opening_funds_and_following_partial_sale(self):
        balances.apply(self.db, [], self.day, self.targets, opening_cash=50000)
        self.post("Sell", "XYZ", 1, 9500, "2026-05-08")
        book = ledger.account(ledger.entries(self.db))
        self.assertEqual(book.holdings["XYZ"].qty, 2)
        self.assertEqual(book.realised, 1489)
        self.assertEqual(book.cash, 17967)
        with self.assertRaisesRegex(ValueError, "later transactions"):
            balances.preview(ledger.entries(self.db), self.day, self.targets)

    def test_balance_is_not_a_fill_or_market_price(self):
        balances.apply(self.db, [], self.day, {"ABC": (3, 50000)}, opening_cash=50000)
        book = ledger.account(ledger.entries(self.db))
        row, = strategy.holdings(book, "2026-05-06", {"ABC": 12000}, self.today)
        self.assertTrue(row["Mark"].startswith("Cost estimate"))
        self.assertEqual((row["Value ₹"], row["P&L ₹"]), (500, 0))
        row, = strategy.holdings(book, self.day, {"ABC": 17000}, self.today)
        self.assertEqual(row["P&L ₹"], 10)

    def test_no_partial_import_or_inferred_sale(self):
        with self.assertRaises(ValueError):
            balances.apply(self.db, [], self.day, self.targets, opening_cash=500)
        self.assertEqual(ledger.entries(self.db), [])
        self.post("Deposit", "", 0, 100000)
        self.post("Buy", "XYZ", 1, 8000)
        original = ledger.entries(self.db)
        self.assertEqual(balances.preview(original, self.day, self.targets)[0][1]["Action"], "Increase")
        balances.apply(self.db, original, self.day, self.targets)
        with self.assertRaisesRegex(ValueError, "changed"):
            balances.apply(self.db, original, self.day, self.targets)
        updated = ledger.entries(self.db)
        with self.assertRaises(ValueError):
            balances.apply(self.db, updated, self.day, {"OTHER": (1, 3000), "DEF": (1, 2600)})
        self.assertEqual(updated, ledger.entries(self.db))
        with self.assertRaises(ValueError):
            balances.preview(updated, self.day, {"XYZ": (2, 15000)})

    def test_invalid_duplicate_and_incomplete_snapshots(self):
        for text in ["", "2026-05-09 1 30\nAAA 1 30", "2026-05-07 2 30\nAAA 1 30",
                     "2026-05-07 2 40\nAAA 1 20\naaa 1 20", "2026-05-07 1 20\nAAA 0 20",
                     "2026-05-07 1 21\nAAA 1 20", "2026-05-07 1 20\nAAA 1 20.007"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                balances.parse(text, self.today)
