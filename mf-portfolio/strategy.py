"""Turn disclosure slots into a whole-share worksheet, never a broker order."""

from datetime import date, datetime

import market
from ledger import paise


def mark(x, position, day, prices, today, quote):
    """Prefer the official close once published. Never mark from before the fill date."""
    if quote:
        stamp = datetime.fromisoformat(quote["asof"])
        if stamp.date() == today and today.isoformat() >= position.last and (
                today.isoformat() > day or not prices.get(x)):
            return quote["price"], f"Yahoo · {stamp:%Y-%m-%d %H:%M:%S} IST"
    if day >= position.last and prices.get(x, 0) > 0:
        return prices[x], f"NSE close · {day}"
    if position.from_balance:
        return position.price, f"Cost estimate · {position.last}"
    return position.price, f"Fill · {position.last}"


def holdings(book, day, prices, today, intraday=None):
    quotes = intraday or {}
    rows = []
    for x, p in book.holdings.items():
        price, source = mark(x, p, day, prices, today, quotes.get(x))
        value = p.cost if source.startswith("Cost estimate") else p.qty * price
        rows.append({"Ticker": x, "Shares": p.qty, "Average ₹": round(p.cost / p.qty / 100, 2),
                     "Price ₹": price / 100, "Value ₹": value / 100, "P&L ₹": (value - p.cost) / 100,
                     "P&L %": round(100 * (value / p.cost - 1), 2),
                     "Days": (today - date.fromisoformat(p.since)).days,
                     "Mark": source})
    return rows


def company_cap(settings):
    return paise(settings["capital"]) * round(settings["cap"] * 100) // 10000


def size(picks, prices, settings):
    """Size slots independently, pooling only rounding leftovers for expensive names."""
    budget = paise(settings["capital"])
    cap = company_cap(settings)
    slots = settings["slots"] * 3
    # Round down first; reserve charges only if spare cash does not already cover them.
    investable = (budget - len(picks)) * 10000 // (10000 + round(settings["fee"] * 100))
    limit = min(investable, budget * sum(map(len, picks.values())) // slots)
    for amount in (budget, investable):
        targets = {x: min(cap, amount * len(ranks) // slots) // prices[x]
                   for x, ranks in picks.items()}
        available = limit - sum(targets[x] * prices[x] for x in targets)
        if available >= 0:
            break
    pooled = set()
    if settings["flexible"]:
        for x in sorted(picks, key=lambda t: (min(r for _, r, _ in picks[t]), t)):
            if not targets[x] and prices[x] <= min(cap, available):
                targets[x] = 1
                available -= prices[x]
                pooled.add(x)
    return targets, pooled, cap


def plan(months, day, prices, book, settings):
    key = max(months)
    current = months[key]
    picks = market.ranks(current, settings["slots"])
    old = market.ranks(months.get(market.previous(key)), settings["slots"])
    sellers = {}
    for category in market.sources.CATEGORIES:
        group = market.stocks(current, category)
        for stock in market.ranked(group, "Most sold")[:settings["sell_rank"]]:
            sellers.setdefault(stock.symbol, []).append(category)
    needed = set(picks) | book.holdings.keys()
    missing = sorted(x for x in needed if not prices.get(x))
    if missing:
        raise ValueError("No current quote. Check renames, suspensions or corporate actions: "
                         + ", ".join(missing))
    if any(p.from_balance and p.last > day for p in book.holdings.values()):
        raise ValueError("Refresh prices for a closing date on or after the imported balances "
                         "before planning trades. Invested cost is not a market quote.")
    newer = {x: p.price for x, p in book.holdings.items() if p.last > day}
    prices = prices | newer
    if not picks:
        raise ValueError("No qualifying stocks. Verify the disclosures before planning.")
    targets, pooled, cap = size(picks, prices, settings)
    rows = []
    buys = sells = charges = 0
    for x in sorted(needed):
        price = prices[x]
        p = book.holdings.get(x)
        owned = p.qty if p else 0
        target = targets.get(x, 0)
        delta = target - owned
        if not target:
            action = "EXIT" if owned else "CASH"
        elif not owned:
            action = "BUY"
        else:
            action = "ADD" if delta > 0 else "TRIM" if delta < 0 else "HOLD"
        value = delta * price
        fee = (abs(value) * round(settings["fee"] * 100) + 5000) // 10000
        buys += max(0, value)
        sells += max(0, -value)
        charges += fee
        gain = round((price * owned / p.cost - 1) * 100, 2) if p else None
        alerts = []
        ranks = picks.get(x, [])
        if x in newer:
            alerts.append(f"Fill price · {p.last}")
        if x in sellers:
            alerts.append("Most sold: " + ", ".join(sellers[x]))
        if any(s.net < 0 for _, _, s in ranks):
            alerts.append("Net selling")
        if len(ranks) > 1:
            alerts.append(f"{len(ranks)} slots combined")
        if gain is not None and settings["profit"] and gain >= settings["profit"]:
            alerts.append("Profit review")
        if not ranks:
            reason = "Outside current selection"
        elif not target:
            reason = (f"One share exceeds ₹{cap / 100:,.2f} cap" if price > cap
                      else "Insufficient slot budget")
        elif x in pooled:
            reason = "One share from spare cash"
        else:
            reason = " / ".join(f"{c}: {len(s.new)} new" if c == "Small"
                                else f"{c}: {s.buyers} buyers, {len(s.sold)} sellers"
                                for c, _, s in ranks)
        rows.append({"Action": action, "Ticker": x, "Held": owned, "Target": target,
                     "Change": delta, "Price ₹": price / 100, "Trade ₹": abs(value) / 100,
                     "Est. fee ₹": fee / 100, "Review": " · ".join(alerts), "Reason": reason,
                     "Prior rank": ", ".join(f"{c} {r}" for c, r, _ in old.get(x, [])),
                     "Rank": ", ".join(f"{c} {r}" for c, r, _ in ranks),
                     "Avg. cost ₹": round(p.cost / owned / 100, 2) if p else None,
                     "P&L %": gain, "Weight %": round(price * target / settings["capital"], 2)})
    rows.sort(key=lambda r: ("EXIT", "TRIM", "HOLD", "ADD", "BUY", "CASH").index(r["Action"]))
    return {"month": key, "date": day, "rows": rows, "settings": settings,
            "buys": buys, "sells": sells, "charges": charges,
            "target": sum(prices[x] * qty for x, qty in targets.items()),
            "cash_after": book.cash + sells - buys - charges}
