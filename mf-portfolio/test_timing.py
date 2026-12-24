import unittest
from statistics import mean

import ledger
import replay
import timing


class TimingTests(unittest.TestCase):
    def test_all_one_month_exits_and_benchmarks_match_existing_replay(self):
        windows = timing.panels()
        for i, period in enumerate(replay._history().values()):
            here, later = windows[i:i+2]
            self.assertEqual(later["days"][later["starts"][2]], period.end)
            benchmark = mean(b/a for a, b in zip(here["levels"][2][:3], later["levels"][2][:3]))
            self.assertAlmostEqual(benchmark, period.benchmark)
            for symbol, quote in period.quotes.items():
                stock = here["stocks"][symbol]
                self.assertEqual(stock["prices"][here["starts"][2]], quote.price)
                end = timing.adjusted(stock, period.start, period.end, stock["exits"][0][2])
                self.assertAlmostEqual(end / quote.price, quote.growth)

    def test_complete_cohorts_and_equal_slot_returns(self):
        rows = timing.study()
        self.assertEqual(len(rows), 2805)
        summary = [r for r in timing.summarize(rows) if r["Entry rule"] == "Immediate"]
        self.assertEqual([r["Baskets"] for r in summary], [96, 95, 94, 93, 92, 91])
        self.assertEqual([r["Profitable"] for r in summary], [68, 67, 64, 67, 66, 63])
        self.assertAlmostEqual(summary[0]["Mean %"], 2.138748, places=6)
        self.assertAlmostEqual(summary[-1]["Mean %"], 11.000095, places=6)
        self.assertEqual(summary[0]["Beat Nifty 50 %"], 62.5)
        # Match an independently computed, fee-inclusive, equal-slot one-month investment.
        for row, period in zip((r for r in rows if r["Months"] == 1 and r["Entry rule"] == "Immediate"),
                               replay._history().values(), strict=True):
            expected = sum(period.quotes[x].growth * 0.9985 / 1.0015 - 1 for _, x in period.picks)
            self.assertAlmostEqual(row["Return %"], 100 * expected / 15)

    def test_technical_rules_observe_then_trade_and_have_deadlines(self):
        prices = [100] * 31
        for rule in timing.RULES[2:]:
            self.assertEqual(timing.entry(prices, 20, rule), 30)
        prices[21:24] = [98, 99, 104]
        self.assertEqual(timing.entry(prices, 20, "2% pullback"), 22)
        self.assertEqual(timing.entry(prices, 20, "5-day breakout"), 24)
        self.assertEqual(timing.entry(prices, 20, "Above 20-day average"), 24)
        # Missing pre-listing history is not a zero close.
        self.assertEqual(timing.entry([None]*20 + list(range(100, 111)), 20,
                                      "Above 20-day average"), 30)
        self.assertEqual(timing.entry([100]*20 + [102]*11, 20, "5-day breakout"), 21)
        self.assertEqual(timing.entry(prices, 20, "Wait 5 sessions"), 25)

    def test_same_exits_and_no_incomplete_horizons(self):
        for anchor, expected in enumerate(["2018-12-11", "2018-12-12", "2018-12-13"]):
            rows = timing.study(anchor, start="2018-12", end="2018-12")
            self.assertEqual({r["Reference"] for r in rows}, {expected})
            for h in range(1, 7):
                matched = [r for r in rows if r["Months"] == h]
                self.assertEqual(len(matched), 5)
                self.assertEqual(len({(r["Exit"], r["Benchmark %"]) for r in matched}), 1)
                for r in matched:
                    self.assertAlmostEqual(r["vs immediate (pp)"], r["Return %"] - matched[0]["Return %"])
        last = timing.study(start="2026-11")
        self.assertEqual({r["Months"] for r in last}, {1})

    def test_whole_shares_and_idle_cash(self):
        settings = ledger.DEFAULTS | {"capital": 15000}
        summary = timing.summarize(timing.study(settings=settings))
        self.assertEqual(summary[0]["Profitable"], 69)
        self.assertAlmostEqual(summary[0]["Mean %"], 1.295857, places=6)
        self.assertAlmostEqual(summary[0]["Avg stocks"], 9.958333, places=6)
        self.assertAlmostEqual(summary[0]["Beat Nifty 50 %"], 100 * 50 / 96)
        cash = timing.study(category="Large", start="2021-02", end="2021-02")
        self.assertTrue(all(r["Return %"] == 0 and r["Stocks"] == 0 for r in cash))
        self.assertEqual(timing.summarize(cash)[0]["Profitable"], 0)

    def test_category_returns_and_repeated_names_are_weighted_by_slot(self):
        groups = [timing.study(category=c) for c in replay.CATEGORIES]
        for combined, *parts in zip(timing.study(), *groups, strict=True):
            self.assertAlmostEqual(combined["Return %"], mean(p["Return %"] for p in parts))
            self.assertAlmostEqual(combined["Benchmark %"], mean(p["Benchmark %"] for p in parts))

    def test_invalid_input(self):
        for args in ({"anchor": 4}, {"fee_pct": -1}, {"category": "Other"},
                     {"category": "Small", "settings": ledger.DEFAULTS},
                     {"start": "2025-01", "end": "2024-12"}):
            with self.assertRaises(ValueError):
                timing.study(**args)
