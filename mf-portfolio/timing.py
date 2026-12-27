"""Independent fixed-basket studies, not a compounding or monthly rotation simulation."""

import csv
import gzip
import json
from collections import defaultdict
from functools import cache
from statistics import mean, median

import replay
import strategy
from ledger import paise


DATA = replay.DATA.with_name("timing.json.gz")
ANCHORS = ("11th close", "12th close", "Next close after 12th review")
RULES = ("Immediate", "Wait 5 sessions", "2% pullback", "Above 20-day average", "5-day breakout")
MAX_HOLD = 6


@cache
def panels():
    with gzip.open(DATA, "rt", encoding="utf-8") as stream:
        windows = json.load(stream)
    if len(windows) != len(replay.months()) + 1:
        raise ValueError("Timing data and monthly selections cover different dates")
    with gzip.open(replay.DATA, "rt", encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(stream)
        for month, window in enumerate(windows[:-1]):
            picks = defaultdict(list)
            for _ in range(15):
                r = next(rows)
                if window["days"][window["starts"][2]] != r["Start"]:
                    raise ValueError("Mismatched timing window")
                if r["Symbol"]:
                    picks[r["Symbol"]].append((r["Category"], int(r["Rank"]), None))
            if picks.keys() != window["stocks"].keys():
                raise ValueError("Incomplete timing data for " + r["Start"])
            for ticker, stock in window["stocks"].items():
                if (len(stock["prices"]) != len(window["days"])
                        or len(stock["exits"]) != min(MAX_HOLD, len(windows) - month - 1)
                        or not all(stock["prices"][window["starts"][0]:])):
                    raise ValueError(f"Missing timing price for {ticker} in {r['Start']}")
            window["picks"] = dict(picks)
    return windows


def adjusted(stock, first, last, price):
    """Value of one original share, including only actions during this holding."""
    qty, credit = 1, 0
    for day, factor, amount in stock["events"]:
        if first < day <= last:
            credit += qty * amount
            qty *= factor
    return price * qty + credit


def entry(prices, start, rule):
    """Return execution index. Technical signals never fill on the signal close."""
    if rule == "Immediate":
        return start
    if rule == "Wait 5 sessions":
        return start + 5
    if rule not in RULES:
        raise ValueError("Unknown entry rule")
    for i in range(start, start + 9):
        if rule == "2% pullback":
            triggered = prices[i] <= prices[start] * 0.98
        elif rule == "Above 20-day average":
            window = prices[i-19:i+1]
            triggered = all(window) and prices[i] > sum(window) / 20
        else:
            window = prices[i-5:i]
            triggered = all(window) and prices[i] > max(window)
        if triggered:
            return i + 1
    return start + 10


def _orders(window, picks, anchor, rule, settings):
    start = window["starts"][anchor]
    days = window["days"]
    orders = defaultdict(dict)
    for ticker, ranks in picks.items():
        stock = window["stocks"][ticker]
        signal = stock["prices"]
        if stock["events"]:
            signal = [adjusted(stock, days[0], d, p) if p else None
                      for p, d in zip(signal, days, strict=True)]
        i = entry(signal, start, rule)
        orders[i][ticker] = ranks
    remaining = paise(settings["capital"]) if settings else None
    for i, batch in sorted(orders.items()):
        prices = {x: paise(window["stocks"][x]["prices"][i]) for x in batch}
        if settings:
            # Only pool rounding cash within this session. No future fill is known today.
            quantities, _, _ = strategy.size(batch, prices, settings)
        for x, ranks in sorted(batch.items(), key=lambda item: (min(r[1] for r in item[1]), item[0])):
            if settings:
                # Separate entry dates cannot borrow for fees from a future sale.
                fee_rate = round(settings["fee"] * 100)
                affordable = remaining * 10000 // ((10000 + fee_rate) * prices[x])
                spent = min(quantities[x], affordable) * prices[x]
                remaining -= spent + (spent * fee_rate + 5000) // 10000
                weight = spent / paise(settings["capital"])
            else:
                weight = len(ranks) / 15
            yield x, i, weight


def study(anchor=2, category="All", fee_pct=0.15, settings=None, start=None, end=None):
    """Run all timing rules on the same dates. End limits entry months, not exit dates."""
    if anchor not in range(3) or category not in ("All", *replay.CATEGORIES):
        raise ValueError("Unknown entry date or category")
    if not 0 <= fee_pct <= 5:
        raise ValueError("Cost per side must be between 0 and 5%")
    if settings is not None:
        if category != "All":
            raise ValueError("Whole-share sizing uses all three mandates")
        settings = settings | {"slots": 5, "fee": fee_pct}
    months = replay.months()
    start, end = start or months[0], end or months[-1]
    if start not in months or end not in months or start > end:
        raise ValueError("Invalid entry month range")
    windows = panels()
    rows = []
    fee = fee_pct / 100
    for index, month in enumerate(months):
        if not start <= month <= end:
            continue
        w = windows[index]
        picks = {x: [r for r in ranks if category in ("All", r[0])]
                 for x, ranks in w["picks"].items()}
        picks = {x: ranks for x, ranks in picks.items() if ranks}
        base = w["starts"][anchor]
        initial = w["days"][base]
        benchmarks = []
        for later in windows[index+1:index+1+MAX_HOLD]:
            levels = [100 * (q/p - 1) for p, q in zip(w["levels"][anchor], later["levels"][anchor])]
            ref = mean(levels[:3]) if category == "All" else levels[replay.CATEGORIES.index(category)]
            benchmarks.append((later["days"][later["starts"][anchor]], ref, levels[3]))
        for rule in RULES:
            returns = [0.0] * len(benchmarks)
            delays = []
            for x, i, weight in _orders(w, picks, anchor, rule, settings):
                if not weight:
                    continue
                delays.append(i-base)
                stock = w["stocks"][x]
                if not settings:
                    # Fractional slots include the entry fee within their capital.
                    weight *= (1 if category == "All" else 3) / (1 + fee)
                for j, (exit_day, _, _) in enumerate(benchmarks):
                    value = adjusted(stock, w["days"][i], exit_day, stock["exits"][j][anchor])
                    growth = value / stock["prices"][i]
                    returns[j] += 100 * weight * (growth * (1 - fee) - (1 + fee))
            if rule == "Immediate":
                immediate = returns
            for h, (exit_day, ref, nifty) in enumerate(benchmarks, 1):
                result = returns[h-1]
                rows.append({"Entry month": month, "Reference": initial, "Exit": exit_day,
                             "Months": h, "Entry rule": rule, "Stocks": len(delays),
                             "Wait sessions": mean(delays) if delays else None,
                             "Deadline buys": delays.count(10), "Return %": result,
                             "Benchmark %": ref, "Nifty 50 %": nifty,
                             "vs immediate (pp)": result - immediate[h-1]})
    return rows


def summarize(rows):
    """Frequencies use all completed cohorts, including uninvested cash months."""
    groups = defaultdict(list)
    for row in rows:
        groups[row["Entry rule"], row["Months"]].append(row)
    summary = []
    for (rule, h), cohort in sorted(groups.items(), key=lambda k: (k[0][1], RULES.index(k[0][0]))):
        returns = [r["Return %"] for r in cohort]
        count = len(cohort)
        wins = sum(v > 0 for v in returns)

        def beat(key):
            return 100 * sum(r["Return %"] > r[key] for r in cohort) / count

        summary.append({
            "Months": h, "Entry rule": rule, "Baskets": count, "Profitable": wins,
            "Positive %": 100 * wins / count, "Mean %": mean(returns), "Median %": median(returns),
            "Worst %": min(returns), "Best %": max(returns),
            "Beat benchmark %": beat("Benchmark %"), "Beat Nifty 50 %": beat("Nifty 50 %"),
            "Avg stocks": mean(r["Stocks"] for r in cohort),
            "vs immediate (pp)": mean(r["vs immediate (pp)"] for r in cohort),
            "Beat immediate %": (100 * sum(r["vs immediate (pp)"] > 1e-10 for r in cohort) / count
                                 if rule != "Immediate" else None),
        })
    return summary
