"""Public data only: keep disclosure rankings separate from tradable reference quotes."""

import csv
import gzip
import io
import json
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from urllib.parse import quote

import requests

import portfolio
from ledger import paise
from portfolio import report, sources

INDEX = ("Nifty 100", "Nifty Midcap 150", "Nifty Smallcap 250")


def now_ist():
    return datetime.now(report.IST)


def _public_quote(ticker):
    """Request just an NSE symbol, never quantities, costs or account details."""
    symbol = ticker + ".NS"
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(symbol, safe="")
    try:
        response = requests.get(url, params={"range": "1d", "interval": "1m"},
                                headers={"User-Agent": "Mozilla/5.0 FundLedger/1.0"},
                                timeout=(3, 6))
        response.raise_for_status()
        meta = response.json()["chart"]["result"][0]["meta"]
        if meta["symbol"] != symbol or meta["currency"] != "INR":
            return None
        price = meta["regularMarketPrice"]
        if type(price) not in (int, float) or not math.isfinite(price) or price < 0.01:
            return None
        stamp = datetime.fromtimestamp(meta["regularMarketTime"], report.IST)
        now = now_ist()
        if stamp.date() != now.date() or stamp > now:
            return None
        return {"price": paise(price), "asof": stamp.isoformat(timespec="seconds")}
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        # A missing listing, invalid response or timeout must not discard other quotes.
        return None


def intraday(tickers):
    symbols = sorted(set(tickers))
    with ThreadPoolExecutor(max_workers=4) as pool:
        return {s: q for s, q in zip(symbols, pool.map(_public_quote, symbols)) if q}


def indices(session):
    url = f"https://archives.nseindia.com/content/indices/ind_close_all_{session:%d%m%Y}.csv"
    rows = csv.DictReader(io.StringIO(sources.get(url).content.decode("utf-8-sig")))
    values = {r["Index Name"].strip(): float(r["Closing Index Value"]) for r in rows
              if r["Index Date"].strip() == session.strftime("%d-%m-%Y")
              and r["Index Name"].strip() in INDEX}
    return [values[name] for name in INDEX]


def prices(today):
    session, quotes = sources.latest_close(today)
    try:
        benchmark = indices(session)
    except (OSError, ValueError, KeyError):
        benchmark = None  # An index delay should not prevent marking the holdings.
    return session.isoformat(), {
        "prices": {x: paise(p) for x, _, p in quotes.values() if p > 0},
        "indices": benchmark,
    }


def load_month(month, database=None):
    periods, funds, changes, quotes, extra, factors = report.disclosures(month, database)
    groups = report.aggregate(funds, changes, quotes)
    return {
        "month": periods[1], "coverage": report.check_coverage(funds, changes),
        "missing": sorted(funds[k][1] for k in funds.keys() - changes.keys()),
        "supplemental": len(extra), "actions": {x: str(v) for x, v in factors.items()},
        "groups": {c: [asdict(stock) for stock in stocks.values()] for c, stocks in groups.items()},
    }


def seed():
    with gzip.open(portfolio.HERE / "data" / "activity.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def previous(key):
    return report.previous_month(date.fromisoformat(key + "-01")).strftime("%Y-%m")


def sufficient(month, threshold):
    for count in month["coverage"].values():
        actual, expected = map(int, count.split("/"))
        if actual * 100 < threshold * expected:
            return False
    return True


def stocks(month, category):
    return [report.Stock(**data) for data in month["groups"][category]]


def ranked(group, mode):
    if mode == "Most sold":
        return sorted((s for s in group if s.sold),
                      key=lambda s: (-len(s.sold), s.buyers, -(s.increases - s.net)*s.price, s.symbol))
    fresh = mode == "Fresh entries"
    return sorted((s for s in group if (s.new if fresh else s.buyers)), key=lambda s: s.rank(fresh))


def ranks(month, slots):
    picks = {}
    if month:
        for category in sources.CATEGORIES:
            group = stocks(month, category)
            for rank, stock in enumerate(portfolio.select(category, group, slots), 1):
                picks.setdefault(stock.symbol, []).append((category, rank, stock))
    return picks


def activity(months, key, category, mode):
    keys = [previous(previous(key)), previous(key), key]
    trend = {m: {s.symbol: s.buyers for s in stocks(months[m], category)}
             for m in keys if m in months}
    rows = []
    for s in ranked(stocks(months[key], category), mode):
        rows.append({"Ticker": s.symbol, "Company": s.name, "Buyers": s.buyers,
                     "New": len(s.new), "Sellers": len(s.sold), "Net shares": s.net,
                     **{m: trend[m].get(s.symbol, 0) if m in trend else None for m in keys},
                     "Started": "; ".join(sorted(s.new)), "Increased": "; ".join(sorted(s.added)),
                     "Reduced or exited": "; ".join(sorted(s.sold))})
    return rows
