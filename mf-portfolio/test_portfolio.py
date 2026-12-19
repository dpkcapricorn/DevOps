import csv
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import portfolio
from report import Stock
from sources import Change


class PortfolioTests(unittest.TestCase):
    def test_low_selling_measures_breadth_not_net_shares(self):
        stocks = [
            Stock("TOOFEW", "", 10, added=["A", "B"]),
            Stock("TOOMANY", "", 10, added=list("ABCDE"), sold=["X", "Y"]),
            Stock("QUALIFIES", "", 10, new=["A"], added=["B", "C"], sold=["X"], net=-100),
        ]
        for category in ("Large", "Mid"):
            self.assertEqual(portfolio.select(category, stocks), [stocks[2]])

    def test_fresh_entries_then_breadth_then_value_then_ticker(self):
        stocks = [Stock("OLD", "", 100, added=list("ABCDEFG")),
                  Stock("NEW", "", 1, new=["A", "B"], sold=["Y", "Z"]),
                  Stock("WIDE", "", 1, new=["A"], added=["B", "C"])]
        stocks += [Stock(x, "", p, new=["A"], increases=10)
                   for x, p in [("X", 5), ("B", 10), ("A", 10)]]
        picks = portfolio.select("Small", stocks)
        self.assertEqual([s.symbol for s in picks], ["NEW", "WIDE", "A", "B", "X"])

    @patch("sources.get")
    def test_adjustments_span_new_year_and_exclude_entry_date(self, get):
        def calendar(month, days):
            events = "".join(f'<tr><th><a href="/stocks/X">X</a></th><td>Bonus issue</td>'
                             f'<td>1:1</td><td>{d} {month}</td></tr>' for d in days)
            return (f"<table><tr><th>{month}</th><td>{len(days)}</td></tr></table>"
                    f"<table><thead><tr><th>Ex-date</th></tr></thead><tbody>{events}</tbody></table>")

        get.side_effect = [unittest.mock.Mock(content=calendar("Dec 2026", [18, 22])),
                           unittest.mock.Mock(content=calendar("Jan 2027", [12, 14]))]
        factors = portfolio.holding_factors(date(2026, 12, 18), date(2027, 1, 12))
        self.assertEqual(factors, {"X": 4})

    @patch("portfolio.holding_factors", return_value={"X": 2})
    @patch("report.disclosures")
    @patch("sources.latest_close")
    def test_freeze_check_then_roll_over_with_cash_and_split(self, close, load, factors):
        funds = {k: ("Large", k) for k in "ABC"}
        funds.update(D=("Mid", "D"), E=("Small", "E"))
        changes = {k: [Change("X", 50, True)] for k in funds}
        quotes = {"X": ("Example", 99)}
        load.return_value = (("2026-10", "2026-11"), funds, changes, quotes, {}, {})
        close.return_value = (date(2026, 12, 18), {"OLD": ("X", "Example", 100)})
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = portfolio.run(root, date(2026, 12, 19))
            self.assertEqual(original, portfolio.run(root, date(2026, 12, 24)))
            close.assert_called_once()
            load.assert_called_once()
            with (root / "2026-11/portfolio.csv").open(encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([r["Category"] for r in rows], ["Large", "Small"])
            self.assertEqual(rows[0]["Close INR"], "100.00")
            close.return_value = (date(2027, 1, 12), {"NEW": ("X", "Example", 55)})
            mark = portfolio.run(root, date(2027, 1, 12), check=True)
            self.assertIn("Combined: +1.33%", mark)
            self.assertFalse((root / "2026-12").exists())
            load.return_value = (("2026-11", "2026-12"), funds, changes, quotes, {}, {})
            next_report = portfolio.run(root, date(2027, 1, 12))
            self.assertIn(mark, next_report)
            self.assertEqual(original, (root / "2026-11/report.md").read_text(encoding="utf-8"))

    @patch("sources.latest_close")
    def test_no_premature_reference_or_silent_missing_prices(self, close):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "12th"):
                portfolio.run(root, date(2027, 1, 10))
            close.return_value = (date(2027, 1, 11), {})
            with self.assertRaisesRegex(ValueError, "close"):
                portfolio.run(root, date(2027, 1, 12))
            with self.assertRaisesRegex(ValueError, "price"):
                portfolio.snapshot({"Small": {"X": Stock("X", "", 1, new=["A"])}},
                                   date(2027, 1, 12), {})
            self.assertEqual(list(root.iterdir()), [])

    def test_seed_is_the_frozen_15_stock_portfolio(self):
        seed = portfolio.HERE / "history/2026-11/portfolio.csv"
        with seed.open(encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual({r["Date"] for r in rows}, {"2026-12-18"})
        self.assertEqual([r["Ticker"] for r in rows], [
            "HINDUNILVR", "DLF", "DMART", "VBL", "BPCL",
            "MFSL", "LGEINDIA", "MPHASIS", "NAUKRI", "DIXON",
            "URBANCO", "ITCHOTELS", "ANGELONE", "ZETWERK", "SFCTECH",
        ])
