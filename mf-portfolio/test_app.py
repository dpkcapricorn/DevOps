import io
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

import ledger
import market
from downloads import spreadsheets


class AppTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(ledger, "DATA", Path(tmp.name)))
        self.app = self.open_app()

    def open_app(self):
        return AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=15).run()

    def page(self, name):
        self.app.sidebar.radio[0].set_value(name).run()
        self.assertFalse(self.app.exception)

    def press(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.assertFalse(self.app.exception)

    def number(self, label, value):
        next(n for n in self.app.number_input if n.label == label).set_value(value)

    def test_new_limit_deposit_and_partial_fill_survive_restart(self):
        self.number("Maximum investment ₹", 200000)
        self.press("Update limit")
        self.assertEqual(self.app.metric[1].value, "₹0.00")
        self.press("Record transaction")
        self.number("Amount ₹", 50000.0)
        self.press("Record deposit")
        self.press("Record transaction")
        next(t for t in self.app.text_input if t.label == "NSE ticker").set_value("dlf")
        self.number("Shares filled", 3)
        self.number("Fill price ₹", 793.0)
        self.number("Total actual charges ₹", 4.0)
        self.press("Record buy")
        self.app = self.open_app()
        self.assertEqual(self.app.sidebar.number_input[0].value, 200000)
        self.assertEqual(self.app.metric[1].value, "₹47,617.00")
        self.page("Monthly actions")
        row = self.app.dataframe[0].value.set_index("Ticker").loc["DLF"]
        self.assertEqual((row["Action"], row["Held"], row["Change"]), ("ADD", 3, row["Target"] - 3))

    def test_settings_history_rankings_and_replay(self):
        self.page("Settings")
        self.number("Stocks per category", 4)
        self.press("Save settings")
        self.page("Fund activity")
        self.assertEqual(len(self.app.dataframe[0].value), 10)
        self.page("History & backtest")
        self.app.segmented_control[0].set_value("Backtest").run()
        self.assertEqual(self.app.number_input[0].value, 4)
        self.assertEqual(len(self.app.dataframe[0].value), 96)
        self.assertFalse(self.app.exception)

    def test_entry_view_switches_budget_dates_and_horizons_without_trades(self):
        self.number("Maximum investment ₹", 15000)
        self.press("Update limit")
        self.page("History & backtest")
        self.app.segmented_control[0].set_value("Entry & holding").run()
        self.assertEqual(self.app.dataframe[0].value["Baskets"].tolist(), [96, 95, 94, 93, 92, 91])
        next(s for s in self.app.selectbox if s.label == "Basket").set_value("All · whole shares")
        next(s for s in self.app.selectbox if s.label == "First possible entry").set_value("12th close")
        self.app.radio[0].set_value(6).run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.dataframe[1].value["Mean %"].iloc[0], 7.29)
        self.assertEqual(len(self.app.dataframe[3].value), 2805)
        with ledger.connect() as db:
            self.assertEqual(ledger.entries(db), [])
            self.assertEqual(ledger.records(db, "plan"), {})

    @patch("market.now_ist")
    @patch("market.prices", side_effect=OSError("Close delayed"))
    @patch("market.intraday")
    def test_refresh_with_existing_ledger_and_missing_close(self, intraday, close, clock):
        clock.return_value = datetime(2026, 12, 21, 12, 6, tzinfo=market.report.IST)
        day = clock.return_value.date()
        with ledger.connect() as db:
            ledger.post(db, day.isoformat(), "Deposit", "", 0, 1500000, 0, "", "1", day)
            ledger.post(db, day.isoformat(), "Buy", "DLF", 1, 79000, 0, "", "2", day)
            ledger.post(db, day.isoformat(), "Buy", "VBL", 2, 42500, 0, "", "3", day)
            journal = ledger.entries(db)
        self.app = self.open_app()
        self.assertEqual(self.app.metric[2].value, "₹0.00")
        intraday.return_value = {"DLF": {"price": 78550, "asof": "2026-12-21T12:03:00+05:30"}}
        self.press("Refresh prices")
        self.assertEqual(self.app.metric[2].value, "−₹4.50")
        self.assertTrue(any("VBL" in w.value for w in self.app.warning))
        self.assertTrue(any("Close delayed" in w.value for w in self.app.warning))
        self.app = self.open_app()
        self.assertEqual(self.app.metric[2].value, "−₹4.50")
        intraday.return_value = {"DLF": {"price": 75000, "asof": "2026-12-21T11:00:00+05:30"},
                                 "VBL": {"price": 43000, "asof": "2026-12-21T12:05:00+05:30"}}
        self.app.toggle[0].set_value(True).run()
        self.assertEqual(self.app.metric[2].value, "₹5.50")
        self.assertEqual(close.call_count, 1)
        self.page("Monthly actions")
        self.assertEqual(self.app.dataframe[0].value.set_index("Ticker").loc["DLF", "Price ₹"], 790)
        with ledger.connect() as db:
            self.assertEqual(ledger.entries(db), journal)
            self.assertEqual(ledger.records(db, "quote"), {})

    def test_failed_fetch_preserves_previous_data(self):
        with patch.object(market, "load_month", side_effect=ValueError("Incomplete")):
            self.press("Fetch disclosures")
        self.assertIn("Incomplete", self.app.error[0].value)
        with ledger.connect() as db:
            self.assertEqual(ledger.records(db, "month"), {})
            self.assertEqual(ledger.records(db, "quote"), {})

    @patch("research.refresh")
    def test_balance_import_and_shared_stock_research(self, refresh):
        self.press("Import balances")
        self.app.text_area[0].set_value("2025-02-03 1 1600.00\nDLF 2 1600.00").run()
        self.number("Actual opening funds ₹ (recorded as a deposit)", 2000.0)
        self.press("Apply reviewed balances")
        self.assertEqual(self.app.metric[1].value, "₹400.00")
        refresh.return_value = {"DLF": {
            "fundamentals": {"company": "Example", "url": "https://www.screener.in/company/DLF/",
                             "checked": "2025-02-03 12:00", "quarter": None, "balance": None,
                             "metrics": {"P/E": 22.1}},
            "news": {"tone": "No headlines", "items": [], "checked": "2025-02-03 12:00"}}}
        self.press("Refresh research")
        self.assertEqual(self.app.dataframe[0].value["P/E"].iloc[0], 22.1)
        self.app = self.open_app()
        self.page("Monthly actions")
        row = self.app.dataframe[0].value.set_index("Ticker").loc["DLF"]
        self.assertEqual((row["Held"], row["P/E"], row["Headline tone"]), (2, 22.1, "No headlines"))
        refresh.assert_called_once_with(["DLF"], {})

    def test_spreadsheet_exports_keep_notes_literal(self):
        csv, xlsx = spreadsheets([{"Note": "=1+1", "Change": -5}])
        self.assertIn("'=1+1,-5", csv.decode("utf-8-sig"))
        with ZipFile(io.BytesIO(xlsx)) as archive:
            self.assertNotIn(b"<f>", archive.read("xl/worksheets/sheet1.xml"))
