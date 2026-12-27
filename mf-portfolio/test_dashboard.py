import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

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

    def test_new_fill_invalidates_cached_price_only_after_commit(self):
        ledger.save(self.db, "intraday", "ABC", {"price": 12345})
        self.db.commit()
        with self.assertRaises(ValueError):
            self.fill("Buy", 100, 12000, day="2026-12-19")
        self.assertIn("ABC", ledger.records(self.db, "intraday"))
        self.fill("Buy", 1, 12000, day="2026-12-19")
        self.assertEqual(ledger.records(self.db, "intraday"), {})


class PublicQuoteTests(unittest.TestCase):
    @patch("market.now_ist")
    @patch("market.requests.get")
    def test_intraday_quotes_validate_ticker_currency_time_and_price(self, get, clock):
        now = datetime(2026, 12, 21, 12, 6, tzinfo=market.report.IST)
        clock.return_value = now
        meta = {"symbol": "M&M.NS", "currency": "INR", "regularMarketPrice": 123.45,
                "regularMarketTime": int(now.timestamp())}
        response = get.return_value
        response.json.return_value = {"chart": {"result": [{"meta": meta}]}}
        self.assertEqual(market.intraday(["M&M", "M&M"]),
                         {"M&M": {"price": 12345, "asof": now.isoformat()}})
        self.assertIn("M%26M.NS", get.call_args.args[0])
        self.assertEqual(get.call_count, 1)
        for invalid in ({"symbol": "XYZ.NS"}, {"currency": "USD"}, {"regularMarketPrice": 0},
                        {"regularMarketPrice": float("nan")}, {"regularMarketTime": 0},
                        {"regularMarketTime": int(now.timestamp()) + 600}):
            with self.subTest(invalid=invalid):
                response.json.return_value = {"chart": {"result": [{"meta": meta | invalid}]}}
                self.assertEqual(market.intraday(["M&M"]), {})
        response.json.return_value = {"chart": {"result": None}}
        self.assertEqual(market.intraday(["M&M"]), {})
        get.side_effect = TimeoutError()
        self.assertEqual(market.intraday(["M&M"]), {})

    def test_public_marks_are_distinct_from_historical_closes_and_fills(self):
        today = date(2026, 12, 21)
        book = ledger.Account(holdings={
            "ABC": ledger.Position(2, 20000, "2026-12-21", "2026-12-21", 10000),
            "DEF": ledger.Position(1, 12000, "2026-12-17", "2026-12-17", 12000)})
        quotes = {"ABC": {"price": 10405, "asof": "2026-12-21T11:17:00+05:30"}}
        rows = strategy.holdings(book, "2026-12-18", {"DEF": 11500}, today, quotes)
        self.assertEqual([r["P&L ₹"] for r in rows], [8.10, -5])
        self.assertIn("11:17:00 IST", rows[0]["Mark"])
        self.assertIn("NSE close", rows[1]["Mark"])
        closed = strategy.holdings(book, "2026-12-21", {"ABC": 10100}, today, quotes)
        self.assertEqual(closed[0]["Price ₹"], 101)
        old = strategy.holdings(book, "2026-12-18", {}, today + timedelta(days=1), quotes)
        self.assertEqual(old[0]["Mark"], "Fill · 2026-12-21")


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

    def test_next_month_rechecks_open_positions_and_explains_skipped_shares(self):
        initial = self.plan(capital=15000)
        skipped = next(r for r in initial["rows"] if r["Ticker"] == "DIXON")
        self.assertEqual(skipped["Action"], "CASH")
        self.assertIn("1,500.00", skipped["Reason"])
        november = self.months["2026-11"]
        groups = dict(november["groups"])
        groups["Large"] = [s for s in groups["Large"] if s["symbol"] != "DLF"]
        months = self.months | {"2026-12": november | {"groups": groups, "month": "2026-12"}}
        book = ledger.Account(holdings={
            r["Ticker"]: ledger.Position(r["Target"], 100000, self.day, self.day, 10000)
            for r in initial["rows"] if r["Target"]})
        updated = strategy.plan(months, "2027-01-12", self.prices, book,
                                ledger.DEFAULTS | {"capital": 15000})
        rows = {r["Ticker"]: r for r in updated["rows"]}
        self.assertTrue(book.holdings.keys() <= rows.keys())
        self.assertEqual(rows["DLF"]["Action"], "EXIT")
        self.assertEqual(rows["DLF"]["Prior rank"], "Large 2")
        self.assertEqual(rows["BPCL"]["Action"], "HOLD")
