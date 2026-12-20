"""Offline, whole-share replay of the frozen Step 6 monthly selections."""

import csv
import gzip
import math
from collections import Counter
from datetime import date
from functools import cache
from itertools import groupby, product
from operator import itemgetter
from pathlib import Path
from typing import NamedTuple


DATA = Path(__file__).with_name("data") / "replay.csv.gz"
CATEGORIES = ("Large", "Mid", "Small")
RANKS = range(1, 6)


class Quote(NamedTuple):
    price: float
    successor: str
    growth: float


class Period(NamedTuple):
    start: str
    end: str
    benchmark: float
    picks: list[tuple[int, str]]
    quotes: dict[str, Quote]


def _positive(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid replay price or growth factor: {text!r}")
    return value


def _period(rows):
    start, end = rows[0][:2]
    benchmark = _positive(rows[0][-1])
    picks, quotes = [], {}
    seen = set()
    # An empty slot is an explicit row, not a missing or unpriced security.
    for row, (category, rank) in zip(rows, product(CATEGORIES, RANKS), strict=True):
        d, e, group, position, symbol, price, successor, growth, index = row
        if (d, e, group, position, _positive(index)) != (start, end, category, str(rank), benchmark):
            raise ValueError(f"Inconsistent replay dates, ranks or benchmark at {start}")
        if not symbol and not any((price, successor, growth)):
            continue
        if not symbol or not successor or (category, symbol) in seen:
            raise ValueError(f"Missing or duplicate replay symbol at {start}: {symbol}")
        quote = Quote(_positive(price), successor, _positive(growth))
        if symbol in quotes and quotes[symbol] != quote:
            raise ValueError(f"Conflicting quotes for {symbol} at {start}")
        seen.add((category, symbol))
        quotes[symbol] = quote
        picks.append((rank, symbol))
    return Period(start, end, benchmark, picks, quotes)


@cache
def _history():
    history = {}
    previous_end = None
    with gzip.open(DATA, "rt", encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        if next(rows, None) != ["Start", "End", "Category", "Rank", "Symbol", "Entry INR",
                                "Successor", "Growth", "Benchmark growth"]:
            raise ValueError("Unexpected replay CSV header")
        for start, group in groupby(rows, key=itemgetter(0)):
            period = _period(list(group))
            d, e = date.fromisoformat(start), date.fromisoformat(period.end)
            if (previous_end and previous_end != start) or (e.year - d.year) * 12 + e.month - d.month != 1:
                raise ValueError(f"Discontinuous replay data at {start}")
            history[start[:7]] = period
            previous_end = period.end
    if len(history) != 96 or "2018-12" not in history or "2026-11" not in history:
        raise ValueError("Expected 96 monthly entries from 2018-12 through 2026-11")
    return history


def months():
    """Return available entry months, in chronological order."""
    return list(_history())


def _rebalance(period, previous, value, slots, cap, fee):
    counts = Counter(symbol for rank, symbol in period.picks if rank <= slots)
    total = slots * len(CATEGORIES)

    def size(budget):
        target = {}
        for symbol, count in counts.items():
            allocation = min(budget * count / total, budget * cap)
            price = period.quotes[symbol].price
            shares = math.floor(allocation / price)
            if shares:
                target[symbol] = shares * price
        # Net carried holdings against the new target before charging either side.
        traded = math.fsum(abs(target.get(x, 0) - previous.get(x, 0))
                           for x in previous.keys() | target.keys())
        return target, traded

    target, traded = size(value)
    if sum(target.values()) + fee * traded > value:
        # Step 6 reserves both sides' fees only when rounding left too little cash.
        target, traded = size(value * (1 - 2 * fee))
    return target, traded


def run(capital=150000, fee_pct=0.15, slots=5, start="2018-12", end="2026-11", cap_pct=100):
    """Replay inclusive entry months; cap each consolidated ticker, liquidate at the end.

    Cash is measured after sizing. Turnover is one-way rebalance volume, excluding
    initial funding and final liquidation. Monetary outputs are rounded to paise;
    the simulation carries full precision between months.
    """
    history = _history()
    if start not in history or end not in history or start > end:
        raise ValueError("Choose an ordered range of available entry months")
    if type(slots) is not int or slots not in RANKS:
        raise ValueError("Choose 1 to 5 slots per category")
    if not math.isfinite(capital) or capital <= 0:
        raise ValueError("Capital must be positive and finite")
    if not 0 <= fee_pct < 50 or not 0 <= cap_pct <= 100:
        raise ValueError("Fee must be in [0, 50) and cap in [0, 100] percent")

    fee, cap = fee_pct / 100, cap_pct / 100
    value = peak = benchmark = capital
    previous = Counter()
    results = []
    for month, period in history.items():
        if not start <= month <= end:
            continue
        target, traded = _rebalance(period, previous, value, slots, cap, fee)
        costs = traded * fee
        cash = value - costs - sum(target.values())
        marked = Counter()
        for symbol, invested in target.items():
            quote = period.quotes[symbol]
            marked[quote.successor] += invested * quote.growth
        holdings = sum(marked.values())
        liquidation = holdings * fee if month == end else 0
        closing = cash + holdings - liquidation
        benchmark *= period.benchmark
        peak = max(peak, closing)
        results.append({
            "Month": month, "Start": period.start, "End": period.end,
            "Value": round(closing, 2), "Benchmark": round(benchmark, 2),
            "Return %": 100 * (closing / value - 1),
            "Cash": round(cash, 2), "Costs": round(costs + liquidation, 2),
            "Drawdown %": 100 * (closing / peak - 1),
            "Turnover %": 50 * traded / value if month != start else 0.0,
        })
        previous, value = marked, closing
    return results
