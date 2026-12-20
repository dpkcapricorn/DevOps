"""Freeze a monthly Indian mutual fund paper portfolio or check the last one."""

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
# The standalone ZIP bundles these two modules beside this script.
if not (HERE / "sources.py").exists():
    sys.path.insert(0, str(HERE.parent / "mutual-funds"))

import report
import sources

SLOTS = 5


def select(category, stocks, slots=SLOTS):
    fresh = category == "Small"
    if fresh:
        eligible = [s for s in stocks if s.new]
    else:
        eligible = [s for s in stocks if s.buyers >= 3 and len(s.sold) <= 1]
    return sorted(eligible, key=lambda stock: stock.rank(fresh))[:slots]


def snapshot(groups, session, prices):
    quotes = {symbol: (isin, price) for isin, (symbol, _, price) in prices.items()}
    rows = []
    for category, group in groups.items():
        for rank, stock in enumerate(select(category, group.values()), start=1):
            if stock.symbol not in quotes or quotes[stock.symbol][1] <= 0:
                raise ValueError(f"No usable reference price for {stock.symbol} on {session}")
            isin, close = quotes[stock.symbol]
            rows.append({
                "Date": session.isoformat(), "Category": category, "Rank": rank,
                "Ticker": stock.symbol, "ISIN": isin, "Company": stock.name,
                "Close INR": f"{close:.2f}", "Buyers": stock.buyers, "New": len(stock.new),
                "Sellers": len(stock.sold), "Net shares": stock.net,
                "New positions": "; ".join(sorted(stock.new)),
                "Increased": "; ".join(sorted(stock.added)),
                "Reduced or exited": "; ".join(sorted(stock.sold)),
            })
    if not rows:
        raise ValueError("No eligible stocks in any category; check the disclosures")
    return rows


def holding_factors(start, end):
    """Adjust only for ex-dates after entry, up to and including the mark."""
    factors = defaultdict(lambda: 1)
    month = start.replace(day=1)
    calendars = {}
    while month <= end:
        if month.year not in calendars:
            calendars[month.year] = sources.get(sources.ACTIONS + str(month.year)).content
        for ticker, multiplier in sources.action_factors(
            calendars[month.year], month, after=start, through=end
        ).items():
            factors[ticker] *= multiplier
        month = (month + timedelta(days=32)).replace(day=1)
    return factors


def performance(path, session, prices):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    start = date.fromisoformat(rows[0]["Date"])
    if session < start:
        raise ValueError(f"Latest close {session} is before the saved reference {start}")
    if session == start:
        return f"No new NSE close since the {start} reference."
    factors = holding_factors(start, session)
    by_symbol = {quote[0]: quote for quote in prices.values()}
    lines = [f"## Previous basket · {start} to {session} (IST)", "",
             "| Category | Ticker | Start ₹ | Close ₹ | Share factor | Return |",
             "|---|---|---:|---:|---:|---:|"]
    gains = {category: 0.0 for category in sources.CATEGORIES}
    for row in rows:
        category, symbol = row["Category"], row["Ticker"]
        quote = prices.get(row["ISIN"])
        # After a split the ISIN can change. Do not guess at other replacements.
        if quote is None and symbol in factors:
            quote = by_symbol.get(symbol)
        if not quote or quote[2] <= 0:
            raise ValueError(f"Check missing quote or corporate action for {symbol} on {session}")
        factor = factors.get(symbol, factors.get(quote[0], 1))
        gain = quote[2] * factor / float(row["Close INR"]) - 1
        gains[category] += gain / SLOTS
        lines.append(f"| {category} | {symbol} | {row['Close INR']} | {quote[2]:.2f} | "
                     f"{factor} | {gain:+.2%} |")
    lines += ["", " · ".join(f"{c}: {gain:+.2%}" for c, gain in gains.items()),
              f" · **Combined: {sum(gains.values()) / len(gains):+.2%}**", "",
              "Equal-slot price returns, including cash slots. No dividends, costs or taxes."]
    return "\n".join(lines)


def summary(periods, rows, coverage, missing, extra):
    lines = [f"# Paper portfolio · {periods[1]} vs {periods[0]}", "",
             f"Reference: NSE close on **{rows[0]['Date']}** (IST). Not an executed trade.",
             "Equal weights: 1/15 each, unused slots in cash. Categories refer to funds.", "",
             f"Supplemental comparisons: {len(extra)}. Excluded: {', '.join(missing) or 'none'}.", ""]
    for category in sources.CATEGORIES:
        rule = "most fresh entries" if category == "Small" else "≥3 buyers, ≤1 seller"
        lines += [f"## {category} · {rule} · {coverage[category]} schemes", "",
                  "| Ticker | Company | Buyers | New | Sellers | Net shares | Close ₹ |",
                  "|---|---|---:|---:|---:|---:|---:|"]
        for r in rows:
            if r["Category"] == category:
                lines.append(f"| {r['Ticker']} | {r['Company']} | {r['Buyers']} | {r['New']} | "
                             f"{r['Sellers']} | {r['Net shares']:+,} | {r['Close INR']} |")
        lines.append("")
    return "\n".join(lines)


def run(history, today, database=None, check=False):
    month = report.previous_month(today)
    target = history / month.strftime("%Y-%m")
    if check:
        saved = sorted(history.glob("????-??/portfolio.csv"))
        if not saved:
            raise ValueError("No saved portfolio to check")
        return performance(saved[-1], *sources.latest_close(today))
    if target.exists():
        return (target / "report.md").read_text(encoding="utf-8")
    if today.day < 12:
        raise ValueError("Run on or after the 12th IST, or use --check for the previous basket")
    session, prices = sources.latest_close(today)
    if session < today.replace(day=12):
        raise ValueError("Wait for the first published NSE close on or after the 12th IST")
    periods, funds, changes, quotes, extra, _ = report.disclosures(month, database)
    coverage = report.check_coverage(funds, changes)
    rows = snapshot(report.aggregate(funds, changes, quotes), session, prices)
    missing = sorted(funds[k][1] for k in funds.keys() - changes.keys())
    text = summary(periods, rows, coverage, missing, extra)
    prior = history / periods[0] / "portfolio.csv"
    if prior.exists():
        try:
            text += "\n" + performance(prior, session, prices) + "\n"
        except (ValueError, OSError) as exc:
            text += f"\nPrevious basket not valued: {exc}\n"
    else:
        text += f"\nNo saved basket for {periods[0]} to compare.\n"

    # Publish both files together; never overwrite a previously frozen month.
    history.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=history) as tmp:
        staging = Path(tmp) / "basket"
        staging.mkdir()
        with (staging / "portfolio.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        (staging / "report.md").write_text(text, encoding="utf-8")
        staging.rename(target)
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Mark the latest basket without saving")
    parser.add_argument("--history", type=Path, default=HERE / "history", help="Folder for snapshots")
    parser.add_argument("--database", type=Path, help="Use a decompressed portfolio.db")
    args = parser.parse_args()
    try:
        print(run(args.history, datetime.now(report.IST).date(), args.database, args.check))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Portfolio unavailable: {exc}\n")


if __name__ == "__main__":
    main()
