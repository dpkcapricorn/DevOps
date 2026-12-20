import tempfile
import unittest
from datetime import date
from pathlib import Path

import ledger
import market
import strategy


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = self.enterContext(ledger.connect(Path(tmp.name)))
        self.fill("Deposit", 0, 100000)

    def fill(self, kind, qty, price, fee=0, day="2026-01-02", token=None):
        ledger.post(self.db, day, kind, "ABC" if qty else "", qty, price, fee, "",
                    token or str(len(ledger.entries(self.db))), date(2026, 12, 19))
        return ledger.account(ledger.entries(self.db))

    def test_partial_sale_with_charges_and_split(self):
        self.fill("Buy", 3, 10000, 15)
        self.fill("Buy", 2, 15000, 15)
        self.fill("Split/bonus", 10, 6500)
        book = self.fill("Sell", 4, 9000, 10)
        self.assertEqual(book.holdings["ABC"].cost, 36018)
        self.assertEqual(book.realised, 11978)
        self.assertEqual(book.cash, 75960)
        book = self.fill("Sell", 6, 9100)
        self.assertFalse(book.holdings)
        self.assertEqual(book.realised, book.cash - book.funded)

    def test_invalid_or_duplicate_events_are_atomic(self):
        self.fill("Buy", 5, 15000, token="A")
        book = self.fill("Buy", 5, 15000, token="A")
        self.assertEqual(book.cash, 25000)
        for args in [("Withdrawal", 0, 25001), ("Sell", 6, 10), ("Buy", 1, 25000, 1),
                     ("Buy", 1, 1, 0, "2025-12-01"), ("Buy", 0, 5)]:
            with self.assertRaises(ValueError):
                self.fill(*args)
        with self.assertRaises(ValueError):
            ledger.remove(self.db, 1)
        self.assertEqual(len(ledger.entries(self.db)), 2)

    def test_cash_flows_are_not_profit(self):
        self.fill("Buy", 5, 10000)
        self.fill("Deposit", 0, 50000, day="2026-02-02")
        series = ledger.history(ledger.entries(self.db), {
            "2026-01-03": {"prices": {"ABC": 10000}, "indices": [100]*3},
            "2026-02-03": {"prices": {"ABC": 13000}, "indices": [110]*3}})
        self.assertAlmostEqual(series[1]["Growth %"], 10)
        self.assertAlmostEqual(series[1]["Nifty blend %"], 10)
        self.assertEqual(series[1]["P&L ₹"], 150)


class WorksheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = market.seed()
        cls.months = data["months"]
        cls.day = max(data["quotes"])
        cls.prices = data["quotes"][cls.day]["prices"]

    def plan(self, book=None, **settings):
        return strategy.plan(self.months, self.day, self.prices, book or ledger.Account(),
                             ledger.DEFAULTS | settings)

    def test_spare_cash_funds_dixon_without_depositing_money(self):
        strict = self.plan(flexible=False)
        self.assertEqual(strict["target"], 13223976)
        flex = self.plan()
        self.assertEqual(flex["target"], 14518176)
        self.assertLess(-flex["cash_after"], 15000000)
        self.assertEqual(len([r for r in flex["rows"] if r["Action"] == "BUY"]), 15)
        self.assertTrue(any(r["Ticker"] == "VBL" and "Net selling" in r["Review"]
                            for r in flex["rows"]))
        self.assertTrue(market.sufficient(self.months["2026-11"], 95))
        self.assertFalse(market.sufficient(self.months["2026-11"], 100))

    def test_budget_and_concentration_limit(self):
        for capital in [1000, 50000, 150000, 1000000]:
            for slots in [1, 5, 10]:
                for cap in [5, 10, 100]:
                    result = self.plan(capital=capital, slots=slots, cap=cap)
                    self.assertLessEqual(result["target"] + result["charges"], capital*100)
                    for r in result["rows"]:
                        self.assertLessEqual(r["Weight %"], cap)
        quantities, _, _ = strategy.size({"X": [("Large", 1, None), ("Mid", 3, None)]},
                                          {"X": 10000}, ledger.DEFAULTS)
        self.assertEqual(quantities["X"], 150)

    def test_actual_positions_and_missing_marks(self):
        book = ledger.Account()
        for symbol, qty in [("DLF", 12), ("DMART", 1), ("BPCL", 80), ("AXISBANK", 1)]:
            book.holdings[symbol] = ledger.Position(qty, qty*10000, self.day, self.day, 10000)
        actions = {r["Ticker"]: r["Action"] for r in self.plan(book)["rows"]}
        self.assertEqual([actions[s] for s in ("DLF", "DMART", "BPCL", "AXISBANK")],
                         ["HOLD", "ADD", "TRIM", "EXIT"])
        book.holdings["UNKNOWN"] = book.holdings["DLF"]
        with self.assertRaisesRegex(ValueError, "UNKNOWN"):
            self.plan(book)

    def test_activity_trend_names(self):
        row = market.activity(self.months, "2026-11", "Small", "Fresh entries")[0]
        self.assertEqual((row["Ticker"], row["New"], row["2026-11"]), ("URBANCO", 6, 6))
        self.assertIn("2026-09", row)
        self.assertIn("Small Cap", row["Started"])
