import io
import tempfile
import unittest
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

    def test_failed_fetch_preserves_previous_data(self):
        with patch.object(market, "load_month", side_effect=ValueError("Incomplete")):
            self.press("Fetch disclosures")
        self.assertIn("Incomplete", self.app.error[0].value)
        with ledger.connect() as db:
            self.assertEqual(ledger.records(db, "month"), {})
            self.assertEqual(ledger.records(db, "quote"), {})

    def test_spreadsheet_exports_keep_notes_literal(self):
        csv, xlsx = spreadsheets([{"Note": "=1+1", "Change": -5}])
        self.assertIn("'=1+1,-5", csv.decode("utf-8-sig"))
        with ZipFile(io.BytesIO(xlsx)) as archive:
            self.assertNotIn(b"<f>", archive.read("xl/worksheets/sheet1.xml"))
