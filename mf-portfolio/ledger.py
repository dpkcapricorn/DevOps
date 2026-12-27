"""Local account journal. Money in the ledger is always integer paise."""

import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

DEFAULTS = dict(capital=150000, slots=5, cap=10.0, fee=0.15, coverage=95,
                flexible=True, profit=0, sell_rank=5)
DATA = Path(os.environ.get("MF_PORTFOLIO_HOME", Path.home() / ".mf-portfolio"))


def paise(rupees):
    return int((Decimal(str(rupees)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


@contextmanager
def connect(folder=None):
    if folder is None:
        folder = DATA
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "portfolio.sqlite3", timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS journal (
                id INTEGER PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL,
                ticker TEXT NOT NULL, qty INTEGER NOT NULL, price INTEGER NOT NULL,
                fees INTEGER NOT NULL, note TEXT NOT NULL, token TEXT UNIQUE NOT NULL
            );
            CREATE TABLE IF NOT EXISTS records (
                kind TEXT NOT NULL, key TEXT NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY (kind,key)
            );
        """)
        with db:
            yield db


def save(db, kind, key, value):
    db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (kind, key, json.dumps(value)))


def records(db, kind):
    return {r["key"]: json.loads(r["data"]) for r in db.execute(
        "SELECT key,data FROM records WHERE kind=? ORDER BY key", (kind,))}


def entries(db):
    return [dict(row) for row in db.execute("SELECT * FROM journal ORDER BY day,id")]


@dataclass
class Position:
    qty: int
    cost: int
    since: str
    last: str
    price: int
    from_balance: bool = False


@dataclass
class Account:
    cash: int = 0
    funded: int = 0
    realised: int = 0
    fees: int = 0
    holdings: dict = field(default_factory=dict)
    sales: list = field(default_factory=list)

    def apply(self, event):
        day, kind, symbol, qty, price, fee = (event[k] for k in
                                             ("day", "kind", "ticker", "qty", "price", "fees"))
        if not all(type(n) is int and n >= 0 for n in (price, qty, fee)):
            raise ValueError("Use whole shares and non-negative prices and charges.")
        if kind in ("Deposit", "Withdrawal"):
            if not price or qty or fee or symbol:
                raise ValueError("Enter a positive cash amount only.")
            amount = price if kind == "Deposit" else -price
            self.funded += amount
            self.cash += amount
        else:
            if not re.fullmatch(r"[A-Z0-9&.-]{1,30}", symbol) or not qty:
                raise ValueError("Enter the NSE ticker and a positive whole quantity.")
            if not price:
                raise ValueError("Enter a positive price.")
            position = self.holdings.get(symbol)
            if kind == "Buy":
                cost = qty * price + fee
                self.cash -= cost
                if position:
                    qty += position.qty
                    cost += position.cost
                self.holdings[symbol] = Position(qty, cost, position.since if position else day,
                                                 day, price)
            elif kind == "Sell":
                if not position or position.qty < qty:
                    raise ValueError(f"Not enough {symbol} shares on {day}. Check trade order.")
                proceeds = qty * price - fee
                basis = (position.cost * qty + position.qty // 2) // position.qty
                self.cash += proceeds
                self.realised += proceeds - basis
                self.sales.append({"Date": day, "Ticker": symbol, "Shares": qty,
                                   "Days since first buy": (date.fromisoformat(day) -
                                                            date.fromisoformat(position.since)).days,
                                   "Cost ₹": basis / 100, "Proceeds ₹": proceeds / 100,
                                   "Realised ₹": (proceeds - basis) / 100})
                position.qty -= qty
                position.cost -= basis
                position.last, position.price = day, price
                position.from_balance = False
                if not position.qty:
                    del self.holdings[symbol]
            elif kind == "Split/bonus":
                if not position or fee:
                    raise ValueError("Adjust an existing position without fees.")
                position.qty, position.last, position.price = qty, day, price
                position.from_balance = False
            elif kind == "Broker balance":
                # The broker reports total invested cost, not execution price or proceeds.
                if fee or (position and position.qty > qty):
                    raise ValueError("Record sales separately before importing balances.")
                self.cash -= price - (position.cost if position else 0)
                self.holdings[symbol] = Position(qty, price, position.since if position else day,
                                                 day, (price + qty // 2) // qty, from_balance=True)
            else:
                raise ValueError("Unknown transaction type")
            self.fees += fee
        if self.cash < 0:
            raise ValueError(f"Cash would be negative on {day}. Record the deposit or sale first.")


def account(events):
    book = Account()
    for event in events:
        book.apply(event)
    return book


def post(db, day, kind, ticker, qty, price, fees, note, token, today):
    """Replay inside a write transaction so a backdated fill cannot invalidate later ones."""
    if date.fromisoformat(day) > today:
        raise ValueError("A completed transaction cannot be in the future.")
    with db:
        symbol = ticker.strip().upper()
        if symbol and db.execute("""SELECT 1 FROM journal WHERE ticker=? AND kind='Broker balance'
                                    AND day>?""", (symbol, day)).fetchone():
            raise ValueError("Remove the later broker balance for this ticker before backdating.")
        entry = db.execute("""INSERT INTO journal(day,kind,ticker,qty,price,fees,note,token)
                              VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(token) DO NOTHING""",
                           (day, kind, symbol, qty, price, fees, note, token))
        account(entries(db))
        if entry.rowcount and symbol and day == today.isoformat():
            db.execute("DELETE FROM records WHERE kind='intraday' AND key=?", (symbol,))


def remove(db, entry_id):
    with db:
        row = db.execute("SELECT day,ticker FROM journal WHERE id=?", (entry_id,)).fetchone()
        if row and db.execute("""SELECT 1 FROM journal WHERE ticker=? AND kind='Broker balance'
                                 AND (day>? OR (day=? AND id>?))""",
                              (row["ticker"], row["day"], row["day"], entry_id)).fetchone():
            raise ValueError("Remove the later broker balance for this ticker first.")
        db.execute("DELETE FROM journal WHERE id=?", (entry_id,))
        account(entries(db))


def history(events, quotes):
    """Mark cash flows at the start of each day; only report fully priced checkpoints."""
    book = Account()
    by_day = {}
    for event in events:
        by_day.setdefault(event["day"], []).append(event)
    series = []
    previous = 0
    flows = 0
    growth = benchmark = peak = 1
    last_indices = None
    for day in sorted(by_day.keys() | quotes.keys()):
        if not events or day < events[0]["day"]:
            continue
        for event in by_day.get(day, []):
            before = book.funded
            book.apply(event)
            flows += book.funded - before
        if day not in quotes:
            continue
        prices = quotes[day]["prices"]
        if any(not prices.get(x) for x in book.holdings):
            continue
        total = book.cash + sum(prices[x] * p.qty for x, p in book.holdings.items())
        if previous + flows > 0:
            growth *= total / (previous + flows)
        previous, flows = total, 0
        peak = max(peak, growth)
        indices = quotes[day].get("indices")
        if indices and last_indices:
            benchmark *= sum(x / y for x, y in zip(indices, last_indices)) / 3
        if indices:
            last_indices = indices
        series.append({"Date": day, "Account ₹": total / 100, "P&L ₹": (total - book.funded) / 100,
                       "Growth %": (growth - 1) * 100, "Drawdown %": (growth / peak - 1) * 100,
                       "Nifty blend %": (benchmark - 1) * 100 if indices else None})
    return series
