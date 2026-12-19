import csv
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import report
import sources
from sources import Change


class MonthlyReportTests(unittest.TestCase):
    def test_previous_month(self):
        self.assertEqual(report.previous_month(date(2027, 1, 12)), date(2026, 12, 1))
        self.assertEqual(report.previous_month(date(2024, 3, 1)), date(2024, 2, 1))

    def test_amfi_deduplicates_plans_and_ignores_blended_categories(self):
        lines = []
        for category in (*sources.CATEGORIES, "Large & Mid"):
            lines.append(f"Open Ended Schemes(Equity Scheme - {category} Cap Fund)")
            for i in range(20):
                for plan in ("Direct", "Regular"):
                    lines.append(f"{i};-;-;Example {i} {category} Cap Fund;{plan};Growth")
        self.assertEqual(len(sources.scheme_list("\n".join(lines))), 60)

    def test_adjustments_and_missing_actions(self):
        html = """
            <table><tr><th>Nov 2026</th><td>2</td></tr></table>
            <table><thead><tr><th>Ex-date</th></tr></thead><tbody>
            <tr><th><a href="/stocks/A">A</a></th><td>Bonus issue</td><td>1:1</td><td>2 Nov 2026</td></tr>
            <tr><th><a href="/stocks/B">B</a></th><td>Stock split</td><td>1 → 5</td><td>5 Nov 2026</td></tr>
            </tbody></table>"""
        month = date(2026, 11, 1)
        factors = sources.action_factors(html, month)
        self.assertEqual(sources.action_factors(html, month, after=date(2026, 11, 2),
                                                through=date(2026, 11, 5)), {"B": 5})
        self.assertEqual(sources.action_factors(html, month, through=date(2026, 11, 4)),
                         {"A": 2})
        self.assertEqual(sources.compare({"A": 10, "B": 5, "C": 7},
                                         {"A": 20, "B": 28, "D": 1}, factors),
                         [Change("B", 3, False), Change("C", -7, False), Change("D", 1, True)])
        with self.assertRaisesRegex(ValueError, "Only 2 of 3"):
            sources.action_factors(html.replace("<td>2</td>", "<td>3</td>"), month)

    def test_archive_matches_changed_ids_ignores_futures_and_missing_baseline(self):
        funds = {"xmidcapfund": ("Mid", "X Mid Cap Fund"), "ymidcapfund": ("Mid", "Y Mid Cap Fund")}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "holdings.db"
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE schemes(scheme_id, name);
                    INSERT INTO schemes VALUES (1,'X Midcap Fund (equity)'),
                      (2,'X Mid Cap Fund'), (3,'Y Mid Cap Fund');
                    CREATE TABLE holdings(scheme_id,period,isin,quantity,section,subsection);
                    INSERT INTO holdings VALUES
                      (1,'2026-10','INE000A01018',10,'Equity',''),
                      (2,'2026-11','INE000A01026',45,'Equity',''),
                      (2,'2026-11','INE000A01026',100,'Futures',''),
                      (3,'2026-11','INE000A01026',500,'Equity','');
                """)
            securities = {"INE000A01018": ("X", "Example", 50), "INE000A01026": ("X", "Example", 10)}
            result = sources.archive_changes(path, ("2026-10", "2026-11"), funds, securities, {"X": 5})
            self.assertEqual(result, {"xmidcapfund": [Change("X", -5, False)]})

    @patch("sources.get")
    def test_supplement_requires_correct_month_and_complete_rows(self, get):
        html = """<section><h2>Changes, Nov 2026 vs Oct 2026</h2>
            <span>2 stocks · by share count</span><table>
            <tr><th>A</th><td data-act="New">New</td><td>—</td><td>1.50 lakh</td><td>+1.50 lakh</td></tr>
            </table><details data-more="rows.json"></details></section>"""
        more = """<tr><th>B</th><td data-act="Added">Added</td><td>3.75 lakh</td>
            <td>5.25 lakh</td><td>+1.50 lakh</td></tr>"""
        get.return_value = Mock(content=html)
        get.return_value.json.return_value = {"changes": more}
        oct_, nov = date(2026, 10, 1), date(2026, 11, 1)
        self.assertEqual(sources.tracker_changes("url", oct_, nov, {"B": 1.4}),
                         [Change("A", 150000, True)])
        with self.assertRaisesRegex(ValueError, "No comparison"):
            sources.tracker_changes("url", nov, date(2026, 12, 1), {})
        get.return_value.json.return_value = {"changes": ""}
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            sources.tracker_changes("url", oct_, nov, {})

    def test_coverage_is_required_in_each_category(self):
        funds = {c: (c, c) for c in sources.CATEGORIES}
        with self.assertRaisesRegex(ValueError, "Small-cap"):
            report.check_coverage(funds, {"Large": [], "Mid": []})

    def test_ranking_and_csv_distinguish_breadth_from_net_shares(self):
        funds = {"a": ("Large", "A"), "b": ("Large", "B"), "c": ("Large", "C"),
                 "d": ("Mid", "D"), "e": ("Small", "E")}
        changes = {"a": [Change("X", 10, True), Change("Y", 200, False), Change("Z", 3, True)],
                   "b": [Change("X", 5, False), Change("Y", 10, False)],
                   "c": [Change("X", -30, False)], "d": [], "e": []}
        quotes = {symbol: (symbol, 10) for symbol in "XYZ"}
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            summary = report.write_report(output, ("2026-10", "2026-11"), funds, changes, quotes, {}, {})
            self.assertIn("| X · X | 2 | 1 | 1 |", summary)
            with (output / "stocks.csv").open(encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual([r["Ticker"] for r in rows], ["X", "Y", "Z"])
            self.assertEqual(rows[0]["Net shares"], "-15")
            self.assertEqual(rows[0]["Reduced or exited"], "C")
            self.assertIn("Z · Z", summary.split("### Most new positions")[1])
            self.assertNotIn("Y · Y", summary.split("### Most new positions")[1])
