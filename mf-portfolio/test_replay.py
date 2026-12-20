import csv
import gzip
import unittest
from statistics import mean
from unittest.mock import patch

import replay


class ReplayTests(unittest.TestCase):
    def test_step_six_whole_share_reference(self):
        rows = replay.run()
        self.assertEqual(len(rows), 96)
        self.assertEqual([row["Month"] for row in rows], replay.months())
        self.assertEqual(rows[0]["Start"], "2018-12-13")
        self.assertEqual(rows[-1]["End"], "2026-12-15")
        self.assertEqual(rows[-1]["Value"], 924387.57)
        self.assertEqual(rows[-1]["Benchmark"], 478171.17)
        self.assertEqual(round(sum(row["Costs"] for row in rows)), 100676)
        self.assertAlmostEqual(min(row["Drawdown %"] for row in rows), -31.210, places=3)
        self.assertAlmostEqual(mean(row["Turnover %"] for row in rows[1:]), 85.16, places=2)
        self.assertEqual(sum(row["Return %"] > 0 for row in rows), 68)

    def test_fresh_capital_and_liquidation_for_each_range(self):
        for start, end, fee, value in [
            ("2018-12", "2019-11", 0.15, 155979.82),
            ("2018-12", "2021-11", 0.15, 275127.12),
            ("2021-12", "2026-11", 0.15, 482392.82),
            ("2025-12", "2026-11", 0.15, 183737.18),
            ("2018-12", "2026-11", 0.30, 720649.89),
        ]:
            with self.subTest(start=start, end=end, fee=fee):
                rows = replay.run(start=start, end=end, fee_pct=fee)
                self.assertEqual(rows[0]["Month"], start)
                self.assertEqual(rows[-1]["Month"], end)
                self.assertEqual(rows[-1]["Value"], value)

    def test_reserve_fees_and_net_trades_after_rename(self):
        def period(d, e, symbol, successor):
            return replay.Period(d, e, 1.01, [(1, symbol)] * 3,
                                 {symbol: replay.Quote(10, successor, 1)})

        history = {
            "2018-12": period("2018-12-13", "2019-01-15", "OLD", "NEW"),
            "2019-01": period("2019-01-15", "2019-02-13", "NEW", "NEW"),
        }
        with patch.object(replay, "_history", return_value=history):
            first, last = replay.run(capital=1000, fee_pct=1, slots=1, end="2019-01")
        # 100 shares leave no room for fees. Resize to 98 and carry them forward.
        self.assertEqual((first["Costs"], first["Cash"], first["Value"]), (9.8, 10.2, 990.2))
        self.assertEqual(first["Turnover %"], 0)
        # Buy just one share; liquidate all 99 at the end, not at the rebalance.
        self.assertEqual((last["Costs"], last["Cash"], last["Value"]), (10, 0.1, 980.2))
        self.assertAlmostEqual(last["Turnover %"], 100 * 10 / (2 * 990.2))
        self.assertAlmostEqual(last["Return %"], -100 * 10 / 990.2)
        self.assertAlmostEqual(last["Drawdown %"], -1.98)
        self.assertEqual(last["Benchmark"], 1020.10)

    def test_combine_duplicate_slots_before_rounding_and_capping(self):
        # GET&D ranks first twice. Only a combined ₹2,000 allocation buys one.
        args = dict(start="2024-10", end="2024-10", slots=1, capital=3000, fee_pct=0)
        row, = replay.run(**args)
        self.assertEqual(row["Cash"], 3000 - 1864.40)
        self.assertEqual(row["Value"], 2913)
        capped, = replay.run(**args, cap_pct=50)
        self.assertEqual(capped["Cash"], 3000)
        self.assertEqual(capped["Value"], 3000)

    def test_snapshot_vacancies_and_split(self):
        history = replay._history()
        self.assertEqual(sum(len(p.picks) for p in history.values()), 1431)
        self.assertEqual(len(history["2021-02"].picks), 10)
        row, = replay.run(start="2021-02", end="2021-02")
        self.assertGreaterEqual(row["Cash"], 50000 - row["Costs"])
        quote = history["2022-04"].quotes["JUBLFOOD"]
        self.assertAlmostEqual(quote.price * quote.growth, 5 * 475.30)

    def test_reject_corrupt_rows(self):
        with gzip.open(replay.DATA, "rt", newline="") as stream:
            rows = list(csv.reader(stream))[1:16]
        with self.assertRaises(ValueError):
            replay._period(rows[:-1])
        for column, bad in [(1, "2019-01-16"), (3, "2"), (5, "nan"), (6, ""), (7, "0"), (8, "1")]:
            with self.subTest(column=column), self.assertRaises(ValueError):
                altered = rows[0].copy()
                altered[column] = bad
                replay._period([altered, *rows[1:]])

    def test_reject_invalid_inputs(self):
        for args in ({"slots": 0}, {"slots": 6}, {"slots": 2.5}, {"capital": 0},
                     {"capital": float("inf")}, {"fee_pct": -1}, {"cap_pct": 101},
                     {"start": "2018-11"}, {"start": "2020-01", "end": "2019-12"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                replay.run(**args)
