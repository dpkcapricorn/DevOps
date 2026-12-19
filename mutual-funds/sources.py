"""Read public month-end disclosures. Dates passed to these functions are month starts."""

import csv
import io
import re
import sqlite3
import sys
import zipfile
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote

import requests
import zstandard
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ARCHIVE = "https://github.com/captn3m0/india-mutual-funds-info/releases/latest/download/portfolio.db.zst"
AMFI = "https://www.amfiindia.com/spages/NAVAll.txt"
TRACKER = "https://fundtrackerindia.com"
ACTIONS = "https://tapetide.com/insight/reports/bonus-shares-stock-splits/"
CATEGORIES = ("Large", "Mid", "Small")

http = requests.Session()
http.mount("https://", HTTPAdapter(max_retries=Retry(
    total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504)
)))


def get(url, **kwargs):
    response = http.get(url, timeout=(10, 90), **kwargs)
    response.raise_for_status()
    return response


def download_archive(path: Path):
    with get(ARCHIVE, stream=True) as response, path.open("wb") as output:
        zstandard.ZstdDecompressor().copy_stream(response.raw, output)


def key(name):
    """Ignore punctuation, former names and explanatory text after the fund name."""
    return re.sub("[^a-z0-9]", "", name.lower().split("(")[0])


def scheme_list(text):
    # NAVAll contains several plan/option rows for the very same portfolio.
    funds = {}
    category = None
    for line in text.splitlines():
        if "Schemes(" in line:
            match = re.fullmatch(
                r"Open Ended Schemes\(Equity Schemes? - (Large|Mid|Small) Cap Fund\)",
                line.strip(),
            )
            category = match[1] if match else None
        elif category and line[:1].isdigit() and ";" in line:
            name = line.split(";")[3].split(" - Direct")[0].split(" - Regular")[0]
            funds[key(name)] = (category, name.split("(")[0].strip())
    for cat in CATEGORIES:
        if sum(c == cat for c, _ in funds.values()) < 20:
            raise ValueError(f"AMFI returned too few {cat}-cap schemes; check the NAV file format")
    return funds


def exchange(month):
    """Use the final trading session, walking back over holidays and weekends."""
    day = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return latest_close(day)[1]


def latest_close(day):
    """Return the actual session date along with its equity prices."""
    for offset in range(8):
        session = day - timedelta(days=offset)
        url = ("https://archives.nseindia.com/content/cm/"
               f"BhavCopy_NSE_CM_0_0_0_{session:%Y%m%d}_F_0000.csv.zip")
        try:
            response = get(url)
        except requests.HTTPError as exc:
            if exc.response.status_code == 404:
                continue
            raise
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            with archive.open(archive.namelist()[0]) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                result = {
                    row["ISIN"]: (row["TckrSymb"], row["FinInstrmNm"], float(row["ClsPric"]))
                    for row in reader if row["TradDt"] == session.isoformat()
                    and row["SctySrs"] in {"EQ", "BE", "BZ", "SM", "ST"}
                }
        if len(result) < 1000:
            raise ValueError(f"Incomplete NSE trading file: {session}")
        return session, result
    raise ValueError(f"No NSE close in the eight days ending {day}")


def action_factors(html, month, *, after=None, through=None):
    """Share multipliers in this month, optionally limited to (after, through]."""
    soup = BeautifulSoup(html, "html.parser")
    period = month.strftime("%b %Y")
    tables = [t for t in soup.select("table") if "Ex-date" in t.get_text()]
    totals = [tr for tr in soup.select("tr") if tr.find(["th", "td"])
              and tr.find(["th", "td"]).get_text(strip=True) == period]
    if not tables or not totals:
        raise ValueError(f"Missing corporate action calendar for {period}")
    expected = int(totals[0].find_all("td")[-1].get_text(strip=True))
    # The page also has a short upcoming-events table; use only the full calendar.
    calendar = max(tables, key=lambda t: len(t.select("tr")))
    factors = defaultdict(lambda: Fraction(1))
    seen = 0
    for row in calendar.select("tbody tr"):
        cells = [cell.get_text(strip=True) for cell in row.find_all(["th", "td"])]
        if not cells[3].endswith(period):
            continue
        seen += 1
        if after or through:
            ex_date = month.replace(day=int(cells[3].split()[0]))
            if (after and ex_date <= after) or (through and ex_date > through):
                continue
        link = row.select_one('a[href^="/stocks/"]')
        if not link:
            continue
        symbol = unquote(link["href"].split("/")[-1])
        if cells[1] == "Bonus issue":
            bonus, held = map(int, cells[2].split(":"))
            factors[symbol] *= Fraction(held + bonus, held)
        elif cells[1] == "Stock split":
            old, new = map(int, cells[2].split("→"))
            factors[symbol] *= Fraction(new, old)
        else:
            raise ValueError(f"Unknown corporate action: {cells}")
    if seen != expected:
        raise ValueError(f"Only {seen} of {expected} corporate actions parsed for {period}")
    return dict(factors)


@dataclass(frozen=True)
class Change:
    symbol: str
    shares: int
    fresh: bool


def compare(before, after, factors):
    changes = []
    for symbol in sorted(before.keys() | after.keys()):
        old = before.get(symbol, 0)
        adjusted = int(old * factors.get(symbol, 1))
        delta = after.get(symbol, 0) - adjusted
        if delta:
            changes.append(Change(symbol, delta, old == 0))
    return changes


def archive_changes(path, periods, funds, securities, factors):
    """Match current AMFI names, not unstable SQLite IDs, across both snapshots."""
    holdings = defaultdict(lambda: defaultdict(int))
    snapshots = defaultdict(set)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        ids = {}
        for scheme_id, name in db.execute("SELECT scheme_id, name FROM schemes"):
            title = key(name)
            matches = [fund for fund in funds if fund in title]
            if len(matches) == 1:
                ids[scheme_id] = matches[0]
        rows = db.execute("""
            SELECT scheme_id, period, isin, quantity, section, subsection
            FROM holdings WHERE period IN (?, ?) AND quantity > 0
            AND isin LIKE 'INE____01___'
        """, periods)
        for scheme_id, period, isin, qty, section, subsection in rows:
            if scheme_id not in ids or re.search("deriv|futur", f"{section} {subsection}", re.I):
                continue
            if isin in securities:
                symbol = securities[isin][0]
                snapshots[ids[scheme_id], period].add(scheme_id)
                holdings[ids[scheme_id], period][symbol] += int(qty)
    changes = {}
    for fund in funds:
        old, new = (holdings[fund, period] for period in periods)
        # Multiple IDs in the same month could be duplicate filings. Do not sum them.
        if all(len(snapshots[fund, period]) == 1 for period in periods):
            changes[fund] = compare(old, new, factors)
    return changes


def quantity(text):
    if text == "—":
        return 0
    number, _, unit = text.replace("−", "-").replace(",", "").partition(" ")
    return round(float(number) * {"": 1, "lakh": 100_000, "cr": 10_000_000}[unit])


def tracker_changes(url, previous, month, factors):
    page = BeautifulSoup(get(url).content, "html.parser")
    title = f"Changes, {month:%b %Y} vs {previous:%b %Y}"
    section = next((h.find_parent("section") for h in page.select("h2")
                    if h.get_text(strip=True) == title), None)
    if section is None:
        raise ValueError(f"No comparison for {title}")
    count = re.search(r"(\d+) stocks? · by share count", section.get_text())
    rows = section.select("tr:has([data-act])")
    if section.select_one("[data-more]"):
        more = get(url + "/rows.json").json()["changes"]
        rows += BeautifulSoup(more, "html.parser").select("tr:has([data-act])")
    if not count or len(rows) != int(count[1]):
        raise ValueError("Incomplete change table")
    changes = []
    for row in rows:
        symbol = row.th.get_text(strip=True)
        status, old, new, delta = [td.get_text(strip=True) for td in row.select("td")[:4]]
        shares = quantity(delta)
        if symbol in factors:
            shares = quantity(new) - int(quantity(old) * factors[symbol])
        if shares:
            changes.append(Change(symbol, shares, status == "New"))
    if len({x.symbol for x in changes}) != len(changes):
        raise ValueError("Duplicate stock rows")
    return changes


def supplement(funds, changes, previous, month, factors):
    """Only use a dated, complete scheme comparison when the archive is missing a pair."""
    extra = {}
    for category in CATEGORIES:
        missing = {k for k, (c, _) in funds.items() if c == category and k not in changes}
        if not missing:
            continue
        try:
            page = get(f"{TRACKER}/category/{category.lower()}-cap")
        except requests.RequestException as exc:
            print(f"Supplement unavailable: {exc}", file=sys.stderr)
            continue
        for link in BeautifulSoup(page.content, "html.parser").select('table a[href^="/scheme/"]'):
            fund = key(link.get_text(strip=True))
            if fund not in missing:
                continue
            url = TRACKER + link["href"]
            try:
                changes[fund] = tracker_changes(url, previous, month, factors)
                extra[fund] = url
            except (requests.RequestException, ValueError, KeyError) as exc:
                print(f"Skipping {fund}: {exc}", file=sys.stderr)
    return extra
