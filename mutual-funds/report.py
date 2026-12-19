"""Rank common Indian mutual fund purchases for a completed month."""

import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import sources

IST = timezone(timedelta(hours=5, minutes=30))


def previous_month(month):
    return (month.replace(day=1) - timedelta(days=1)).replace(day=1)


@dataclass
class Stock:
    symbol: str
    name: str
    price: float
    new: list = field(default_factory=list)
    added: list = field(default_factory=list)
    sold: list = field(default_factory=list)
    increases: int = 0
    net: int = 0

    @property
    def buyers(self):
        return len(self.new) + len(self.added)

    def rank(self, fresh=False):
        counts = (len(self.new), self.buyers) if fresh else (self.buyers, len(self.new))
        return (-counts[0], -counts[1], -self.increases * self.price, self.symbol)


def aggregate(funds, changes, quotes):
    groups = {category: {} for category in sources.CATEGORIES}
    for fund, entries in changes.items():
        category, name = funds[fund]
        group = groups[category]
        for change in entries:
            if change.symbol not in quotes:
                continue
            if change.symbol not in group:
                group[change.symbol] = Stock(change.symbol, *quotes[change.symbol])
            stock = group[change.symbol]
            stock.net += change.shares
            if change.shares > 0:
                stock.increases += change.shares
                (stock.new if change.fresh else stock.added).append(name)
            elif change.shares < 0:
                stock.sold.append(name)
    return groups


def check_coverage(funds, changes):
    coverage = {}
    for category in sources.CATEGORIES:
        expected = {k for k, (c, _) in funds.items() if c == category}
        matched = len(expected.intersection(changes))
        if not expected or matched < 0.9 * len(expected):
            raise ValueError(
                f"{category}-cap: only {matched}/{len(expected)} schemes comparable. "
                "Need 90% in every category. Retry after disclosures are available."
            )
        coverage[category] = f"{matched}/{len(expected)}"
    return coverage


def table(stocks, fresh):
    ordered = sorted(stocks, key=lambda s: s.rank(fresh))
    rows = [s for s in ordered if (s.new if fresh else s.buyers)]
    lines = ["| Stock | Buyers | New | Sellers | Net shares (lakh) |",
             "|---|---:|---:|---:|---:|"]
    for s in rows[:5]:
        lines.append(f"| {s.symbol} · {s.name} | {s.buyers} | {len(s.new)} | "
                     f"{len(s.sold)} | {s.net / 100_000:+,.2f} |")
    if not fresh and len(rows) > 5:
        tied = [s.symbol for s in rows[5:] if s.buyers == rows[4].buyers]
        if tied:
            lines += ["", f"Also at {rows[4].buyers} buyers: {', '.join(tied)}."]
    return lines if rows else ["No qualifying purchases."]


def write_report(output, periods, funds, changes, quotes, extra, factors):
    coverage = check_coverage(funds, changes)
    groups = aggregate(funds, changes, quotes)
    output.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Indian mutual fund buying · {periods[1]} vs {periods[0]}", "",
        f"Compared **{len(changes)} of {len(funds)}** current AMFI schemes. "
        f"{len(changes) - len(extra)} from the archive, {len(extra)} from Fund Tracker India.",
        "", "Buyers include new positions. Sellers include exits. Net shares include sellers; "
        "one lakh = 100,000 shares. Counts measure breadth, not money invested.", "",
    ]
    missing = sorted(funds[k][1] for k in funds.keys() - changes.keys())
    if missing:
        lines += ["**Excluded (no usable pair):** " + ", ".join(missing), ""]
    for category, group in groups.items():
        lines += [f"## {category}-cap funds · {coverage[category]} compared", "",
                  "### Most buyers", "", *table(group.values(), False), "",
                  "### Most new positions", "", *table(group.values(), True), ""]
    lines += [
        "### Method", "",
        "Grouped by fund mandate. NSE equity positions only. Ties use the other count, "
        "then gross shares added × closing price, then symbol. New means absent at the "
        "previous month-end. Rounded supplemental figures are approximate. Monthly snapshots "
        "are not transaction logs or investment recommendations.", "",
        "Corporate action factors checked: " +
        (", ".join(f"{s} ×{f}" for s, f in sorted(factors.items())) or "none"), "",
        f"[AMFI]({sources.AMFI}) · [Portfolio archive](https://github.com/captn3m0/india-mutual-funds-info/releases) · "
        f"[Fund Tracker India]({sources.TRACKER}/categories) · "
        f"[Corporate actions]({sources.ACTIONS}{periods[1][:4]}) · "
        "[NSE](https://www.nseindia.com/all-reports)", "",
    ]
    summary = "\n".join(lines)
    (output / "report.md").write_text(summary, encoding="utf-8")
    with (output / "stocks.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Month", "Fund category", "Ticker", "Company", "Buyers", "New",
                         "Sellers", "Net shares", "New positions", "Increased", "Reduced or exited"])
        for category, group in groups.items():
            for stock in sorted(group.values(), key=Stock.rank):
                writer.writerow([periods[1], category, stock.symbol, stock.name, stock.buyers,
                                 len(stock.new), len(stock.sold), stock.net,
                                 *("; ".join(sorted(names)) for names in
                                   (stock.new, stock.added, stock.sold))])
    with (output / "coverage.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Category", "Scheme", "Comparison source"])
        for k, (category, name) in sorted(funds.items(), key=lambda item: item[1]):
            writer.writerow([category, name, extra.get(k, "Archive" if k in changes else "Excluded")])
    return summary


def disclosures(month, database=None):
    """Load the same matched scheme universe for every screen."""
    previous = previous_month(month)
    periods = (previous.strftime("%Y-%m"), month.strftime("%Y-%m"))
    funds = sources.scheme_list(sources.get(sources.AMFI).content.decode("utf-8-sig"))
    factors = sources.action_factors(sources.get(sources.ACTIONS + str(month.year)).content, month)
    old, new = sources.exchange(previous), sources.exchange(month)
    # Match unchanged ISINs even after ticker renames. For a split the two
    # different ISINs normally have the same ticker, so they also join.
    securities = old | new
    quotes = {symbol: (name, price) for symbol, name, price in new.values()}
    with TemporaryDirectory() as tmp:
        if database is None:
            database = Path(tmp) / "portfolio.db"
            sources.download_archive(database)
        changes = sources.archive_changes(database, periods, funds, securities, factors)
    if len(changes) < len(funds) * 0.75:
        raise ValueError(f"Only {len(changes)}/{len(funds)} pairs available in the archive for "
                         f"{periods[1]}. Check release availability and retry.")
    extra = sources.supplement(funds, changes, previous, month, factors)
    return periods, funds, changes, quotes, extra, factors


def run(month, database, output):
    periods, funds, changes, quotes, extra, factors = disclosures(month, database)
    return write_report(output / periods[1], periods, funds, changes, quotes, extra, factors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", help="YYYY-MM (default: last completed month in India)")
    parser.add_argument("--database", type=Path, help="Use an already decompressed portfolio.db")
    parser.add_argument("--output", type=Path, default=Path("reports"), help="Report parent folder")
    args = parser.parse_args()
    current = datetime.now(IST).date().replace(day=1)
    try:
        month = datetime.strptime(args.month, "%Y-%m").date() if args.month else previous_month(current)
    except ValueError:
        parser.error("Use YYYY-MM, e.g. 2026-11")
    if month >= current:
        parser.error("Choose a completed month")
    print(f"Comparing month-end disclosures for {month:%Y-%m}…", file=sys.stderr)
    try:
        print(run(month, args.database, args.output))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Report not generated: {exc}\n")


if __name__ == "__main__":
    main()
