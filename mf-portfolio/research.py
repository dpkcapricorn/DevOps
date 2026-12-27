"""Optional, current stock context. Never an input to ranking or historical tests."""

import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from email.utils import parsedate_to_datetime
from statistics import mean
from urllib.parse import quote, urlencode, urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

import market


def _get(url):
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0 FundLedger/1.0"},
                            timeout=(4, 9))
    response.raise_for_status()
    return response


def _number(text):
    try:
        value = float(text.replace(",", "").replace("%", "").replace("−", "-").strip())
        return value if math.isfinite(value) else None
    except ValueError:
        return None


def _statement(soup, section):
    rows = {}
    for tr in soup.select(f"#{section} table tr"):
        cells = [" ".join(c.stripped_strings) for c in tr.select("td, th")]
        cells = [" ".join(cell.split()) for cell in cells]
        if len(cells) > 1:
            rows[cells[0].rstrip(" +")] = cells[1:]
    return rows


def _ratio(a, b):
    return round(a / b, 2) if a is not None and b is not None and b > 0 else None


def fundamentals(html):
    soup = BeautifulSoup(html, "html.parser")
    ratios = {}
    for item in soup.select("#top-ratios li"):
        key, value = item.select_one(".name"), item.select_one(".number")
        if key and value:
            ratios[key.get_text(strip=True)] = _number(value.get_text(strip=True))
    if not ratios or not soup.h1:
        raise ValueError("Company summary unavailable")
    metrics = {"P/E": ratios.get("Stock P/E"), "P/B": _ratio(ratios.get("Current Price"),
                                                           ratios.get("Book Value")),
               "Market cap ₹ Cr": ratios.get("Market Cap"), "ROE %": ratios.get("ROE"),
               "ROCE %": ratios.get("ROCE"), "Dividend yield %": ratios.get("Dividend Yield"),
               "Book value ₹": ratios.get("Book Value")}
    balance = _statement(soup, "balance-sheet")
    debt, capital, reserves = [
        _number(balance.get(key, [""])[-1]) for key in ("Borrowings", "Equity Capital", "Reserves")]
    metrics["Debt/equity"] = _ratio(debt, capital + reserves) if None not in (capital, reserves) else None
    income = _statement(soup, "profit-loss")
    period = income.get("", [""])[-1]
    if period:
        for key, label in (("EPS in Rs", f"EPS {period} ₹"), ("OPM %", f"Operating margin {period} %"),
                           ("Net Profit", f"Profit {period} ₹ Cr")):
            metrics[label] = _number(income.get(key, [""])[-1])
    quarters = _statement(soup, "quarters")
    dates = quarters.get("", [])
    latest = re.fullmatch(r"([A-Za-z]+) (\d{4})(.*)", dates[-1]) if dates else None
    prior = f"{latest[1]} {int(latest[2]) - 1}{latest[3]}" if latest else None
    if prior in dates:
        for key, label in (("Sales", "Sales YoY %"), ("Revenue", "Revenue YoY %"),
                           ("Net Profit", "Profit YoY %")):
            cells = quarters.get(key, [])
            if len(cells) == len(dates):
                newest, previous = _number(cells[-1]), _number(cells[dates.index(prior)])
                metrics[label] = (round(100 * (newest / previous - 1), 2)
                                  if newest is not None and previous and previous > 0 else None)
    return {"company": soup.h1.get_text(" ", strip=True), "metrics": metrics,
            "quarter": dates[-1] if dates else None,
            "balance": balance.get("", [None])[-1]}


def _fundamentals(symbol):
    root = f"https://www.screener.in/company/{quote(symbol, safe='')}/"
    for url in (root + "consolidated/", root):
        try:
            response = _get(url)
        except requests.HTTPError as exc:
            if exc.response.status_code == 404:
                continue
            raise
        if response.url not in (root, root + "consolidated/"):
            raise ValueError("Unexpected company")
        data = fundamentals(response.content)
        if (data["quarter"] or "").endswith("(S)") and url != root:
            continue
        return data | {"url": response.url}
    raise ValueError("No company page")


def _ema(values, period):
    if len(values) < period:
        return []
    out = [mean(values[:period])]
    for v in values[period:]:
        out.append(out[-1] + 2 / (1 + period) * (v - out[-1]))
    return out


def indicators(prices):
    current = prices[-1]
    metrics = {"Close ₹": round(current, 2)}
    for n in (20, 50, 200):
        metrics[f"SMA {n} ₹"] = round(mean(prices[-n:]), 2) if len(prices) >= n else None
    for n in (21, 63):
        metrics[f"{n}-session %"] = (round(100 * (current / prices[-n-1] - 1), 2)
                                     if len(prices) > n else None)
    if len(prices) >= 15:
        changes = [b - a for a, b in zip(prices, prices[1:])]
        gain = mean(max(x, 0) for x in changes[:14])
        loss = mean(max(-x, 0) for x in changes[:14])
        for x in changes[14:]:
            gain = (13 * gain + max(x, 0)) / 14
            loss = (13 * loss + max(-x, 0)) / 14
        metrics["RSI 14"] = round(100 * gain / (gain + loss), 2) if gain + loss else 50
    macd = [a-b for a, b in zip(_ema(prices, 12)[14:], _ema(prices, 26))]
    signal = _ema(macd, 9)
    if macd:
        metrics["MACD"] = round(macd[-1], 2)
    if signal:
        metrics["MACD signal"] = round(signal[-1], 2)
    metrics["From high close %"] = round(100 * (current / max(prices) - 1), 2)
    metrics["High close ₹"] = round(max(prices), 2)
    metrics["Low close ₹"] = round(min(prices), 2)
    return metrics


def _technicals(symbol):
    ticker = symbol + ".NS"
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(ticker, safe="")
    data = _get(url + "?range=1y&interval=1d").json()["chart"]["result"][0]
    meta = data["meta"]
    if meta["currency"] != "INR" or meta["symbol"] != ticker:
        raise ValueError("Wrong security")
    now = market.now_ist()
    series = data["indicators"]["quote"][0]
    sessions = {}
    for ts, value, volume in zip(data["timestamp"], series["close"], series["volume"], strict=True):
        day = datetime.fromtimestamp(ts, market.report.IST).date()
        if day > now.date() or (day == now.date() and now.time() < time(15, 30)):
            continue
        if value and math.isfinite(value) and value > 0:
            sessions[day] = (value, volume)
    dates = sorted(sessions)
    prices = [sessions[d][0] for d in dates]
    metrics = indicators(prices)
    volumes = [sessions[d][1] for d in dates[-21:]]
    if len(volumes) == 21 and None not in volumes:
        metrics["Volume vs prior 20 ×"] = _ratio(volumes[-1], mean(volumes[:-1]))
    return {"company": meta.get("longName", symbol), "metrics": metrics,
            "day": dates[-1].isoformat(), "sessions": len(prices),
            "url": "https://finance.yahoo.com/quote/" + quote(ticker, safe="") + "/history/"}


POSITIVE = re.compile(r"\b(upgrades?|surges?|rall(?:y|ies)|wins?|gains?|rises?|jumps?|"
                      r"beats?|expands?|growth|approvals?|soars?|record high|profit up|higher)\b", re.I)
NEGATIVE = re.compile(r"\b(downgrades?|slumps?|falls?|drops?|loss(?:es)?|declines?|"
                      r"misses|plunges?|fraud|probes?|penalt(?:y|ies)|fines?|tumbles?|cuts?|"
                      r"record low|profit down|lower|abandons?)\b", re.I)


def news_url(company, rss=False):
    path = "rss/search" if rss else "search"
    params = {"q": f'"{company}" shares when:30d', "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    return "https://news.google.com/" + path + "?" + urlencode(params)


def headlines(xml, now, company, symbol):
    channel = ElementTree.fromstring(xml).find("channel")
    if channel is None:
        raise ValueError("Not a news feed")
    items = {}
    for item in channel.findall("item"):
        link = item.findtext("link") or ""
        if not link.startswith("https://news.google.com/") or urlsplit(link).hostname != "news.google.com":
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(now.tzinfo)
        except (TypeError, ValueError, OverflowError):
            continue
        if not now - timedelta(days=30) <= published <= now:
            continue
        source = item.findtext("source") or ""
        title = (item.findtext("title") or "").removesuffix(" - " + source).strip()
        aliases = (symbol, " ".join(company.split()[:2]).strip("()"))
        if not any(re.search(r"\b" + re.escape(alias) + r"\b", title, re.I) for alias in aliases):
            continue
        if re.search(r"live (?:NSE|BSE)|share price$|stock price$|stock price,|^compare |"
                     r"stock price & chart|share price (?:live|today)|stock analysis$|market cap(?:$| –)", title, re.I):
            continue
        key = re.sub(r"\W+", "", title.casefold())
        score = int(bool(POSITIVE.search(title))) - int(bool(NEGATIVE.search(title)))
        row = {"title": title, "source": source, "url": link, "score": score,
               "published": published.strftime("%Y-%m-%d %H:%M")}
        if key not in items or items[key]["published"] < row["published"]:
            items[key] = row
    stories = sorted(items.values(), key=lambda r: r["published"], reverse=True)[:6]
    total = sum(r["score"] for r in stories)
    tone = "Positive" if total > 0 else "Negative" if total < 0 else "Mixed / neutral"
    return {"items": stories, "tone": tone if stories else "No headlines"}


def _stock(symbol):
    result = {}
    for key, fetch in (("fundamentals", _fundamentals), ("technicals", _technicals)):
        try:
            result[key] = fetch(symbol)
        except (OSError, ValueError, KeyError, IndexError, TypeError, OverflowError, AttributeError):
            continue
    company = next((v["company"] for v in result.values()
                    if isinstance(v.get("company"), str) and v["company"]), symbol)
    company = re.sub(r"\s+(?:ltd\.?|limited)$", "", company, flags=re.I)
    try:
        result["news"] = headlines(_get(news_url(company, rss=True)).content,
                                   market.now_ist(), company, symbol)
        result["news"]["url"] = news_url(company)
    except (OSError, ValueError, TypeError, LookupError, ElementTree.ParseError):
        pass
    return symbol, result


def refresh(symbols, previous):
    """Replace successful sections independently; date and flag retained sections."""
    stamp = market.now_ist().strftime("%Y-%m-%d %H:%M")
    out = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for symbol, fresh in pool.map(_stock, sorted(set(symbols))):
            stock = {}
            for key in ("fundamentals", "technicals", "news"):
                if key in fresh:
                    stock[key] = fresh[key] | {"checked": stamp}
                else:
                    stock[key] = previous.get(symbol, {}).get(key, {}) | {"failed": True}
            out[symbol] = stock
    return out


def enrich(rows, cache):
    expanded = []
    for row in rows:
        stock = cache.get(row["Ticker"], {})
        fundamentals = stock.get("fundamentals", {})
        technicals = stock.get("technicals", {})
        f, t = fundamentals.get("metrics", {}), technicals.get("metrics", {})
        news = stock.get("news", {})
        failed = [k for k, v in stock.items() if v.get("failed")]
        summary = {"P/E": f.get("P/E"), "ROE %": f.get("ROE %"), "RSI 14": t.get("RSI 14"),
                   "Headline tone": news.get("tone", "Unavailable" if stock else "Not loaded"),
                   "Research": "Check: " + ", ".join(failed) if failed else
                   (technicals.get("day") or "Not loaded")}
        result = {}
        for key, value in row.items():
            result[key] = value
            if key == "Ticker":
                result.update(summary)
        result.update(f)
        result.update(t)
        result["Headlines"] = len(news["items"]) if "items" in news else None
        result["Results quarter"] = fundamentals.get("quarter")
        result["Balance sheet"] = fundamentals.get("balance")
        result["Finance checked IST"] = fundamentals.get("checked")
        result["Technical close"] = technicals.get("day")
        result["News checked IST"] = news.get("checked")
        expanded.append(result)
    return expanded
