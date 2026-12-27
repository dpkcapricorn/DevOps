"""Reconcile a privately pasted, dated broker holdings snapshot against the local ledger."""

import re
from datetime import date

import ledger


def _cost(text):
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", text):
        raise ValueError("Use total invested rupees without commas and up to two decimals.")
    return ledger.paise(text)


def parse(text, today):
    lines = [line.split() for line in text.strip().splitlines() if line.strip()]
    if not lines or len(lines[0]) != 3:
        raise ValueError("First line: YYYY-MM-DD number-of-stocks total-invested.")
    day, count, total = lines[0]
    if date.fromisoformat(day).isoformat() != day or day > today.isoformat():
        raise ValueError("Use an ISO snapshot date no later than today.")
    targets = {}
    for fields in lines[1:]:
        if len(fields) != 3:
            raise ValueError("Each holding needs: NSE ticker, share count and total invested.")
        symbol, shares, cost = fields
        symbol = symbol.upper()
        if symbol in targets or not re.fullmatch(r"[A-Z0-9&.-]{1,30}", symbol):
            raise ValueError(f"Invalid or repeated ticker: {symbol}")
        if not re.fullmatch(r"[1-9]\d{0,8}", shares) or _cost(cost) < int(shares):
            raise ValueError("Each holding needs positive whole shares and a positive cost.")
        targets[symbol] = (int(shares), _cost(cost))
    if not targets or count != str(len(targets)) or sum(v for _, v in targets.values()) != _cost(total):
        raise ValueError("The holding count or total cost doesn't match the first line. Check the paste.")
    return day, targets


def preview(events, day, targets):
    book = ledger.account(events)
    if any(e["day"] > day for e in events):
        raise ValueError("There are later transactions. Use a newer broker snapshot.")
    rows = []
    cash = book.cash
    for symbol, (qty, cost) in targets.items():
        held = book.holdings.get(symbol)
        current, basis = (held.qty, held.cost) if held else (0, 0)
        if qty < current or (qty > current and cost <= basis):
            raise ValueError(f"{symbol}: reconcile sales or corporate actions manually first.")
        action = ("New" if not held else "Increase" if current < qty else
                  "Correct cost" if cost != basis else "Skip")
        cash += basis - cost
        rows.append({"Ticker": symbol, "Action": action, "Local shares": current,
                     "Broker shares": qty, "Local cost ₹": basis / 100, "Broker cost ₹": cost / 100,
                     "Cash change ₹": (basis - cost) / 100})
    return rows, cash


def apply(db, expected, day, targets, opening_cash=0):
    """Check the preview inside the write lock; either all differences apply or none."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        events = ledger.entries(db)
        if events != expected:
            raise ValueError("Your ledger changed. Reopen the import and review the differences.")
        rows, cash = preview(events, day, targets)
        if opening_cash and (events or opening_cash < 0):
            raise ValueError("Opening funding is available only in an empty journal.")
        if cash + opening_cash < 0:
            raise ValueError("Not enough journal cash. Record actual funding first.")
        if opening_cash:
            db.execute("""INSERT INTO journal(day,kind,ticker,qty,price,fees,note,token)
                          VALUES(?,'Deposit','',0,?,0,'Opening funds confirmed on import',?)""",
                       (day, opening_cash, "opening:" + day))
        # Apply refunds before debits so the replay also stays non-negative between rows.
        for row in sorted(rows, key=lambda r: -r["Cash change ₹"]):
            if row["Action"] == "Skip":
                continue
            symbol = row["Ticker"]
            qty, cost = targets[symbol]
            token = f"balance:{day}:{symbol}"
            if db.execute("SELECT 1 FROM journal WHERE token=?", (token,)).fetchone():
                raise ValueError(f"{symbol}: already imported for this date. Review the journal.")
            db.execute("""INSERT INTO journal(day,kind,ticker,qty,price,fees,note,token)
                          VALUES(?,'Broker balance',?,?,?,0,?,?)""",
                       (day, symbol, qty, cost, "Total invested cost; not a dated execution", token))
            db.execute("DELETE FROM records WHERE kind='intraday' AND key=?", (symbol,))
        ledger.account(ledger.entries(db))
