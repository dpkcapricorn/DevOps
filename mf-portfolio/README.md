# Fund Ledger · Indian mutual fund portfolio tracker

Plan monthly changes from public mutual fund disclosures and track what you
actually trade at your broker. There is no broker connection, login or order
submission. The starting selection is **November 2026**, priced at the
**18 December 2026 NSE close (IST)**. Your account starts empty.

## Run on a PC

1. Install [Python 3.12](https://www.python.org/downloads/) with pip. On
   Windows include the Python launcher and add Python to PATH. On Debian/Ubuntu
   install the matching `python3-venv` package.
2. Extract the whole ZIP into a writable folder. Open `mf-portfolio/`.
   In a full DevOps checkout keep the sibling `mutual-funds/` directory.
   The standalone ZIP already contains the two shared readers.
3. **Windows:** double-click `start.bat`. **macOS/Linux:** in this folder
   run `sh start.sh`. The launcher creates `.venv/` and installs packages on
   first use and when requirements change. Internet is needed for installation
   and data refreshes, not for browsing saved data or the historical backtest.
4. Keep the terminal open. If your browser doesn't open, visit the local URL
   printed there (normally `http://127.0.0.1:8501`). Stop with Ctrl+C.
   Start the same way next time. If you move the folder, recreate `.venv/`.

## Update an existing Windows installation

1. In the old app, check **Settings → Local data** for the exact database
   path. Stop the terminal with Ctrl+C. Copy `portfolio.sqlite3` to a safe
   backup folder. The default location is `%USERPROFILE%\.mf-portfolio\`.
2. Extract the new ZIP into a **different** folder. Leave the old installation
   and database in place. Double-click the new `start.bat` under the same
   Windows account. If you set `MF_PORTFOLIO_HOME`, use the same absolute path.
3. Confirm your holdings, cash and saved plans before making new entries.
   No migration or re-entry is required. If it opens empty, stop and
   compare the two **Local data** paths; do not re-enter any trades.

### Reconcile a broker snapshot (optional)

Go to **Portfolio → Import balances**. Paste a header (statement date in IST,
stock count, total invested in rupees) followed by one line per NSE ticker
(ticker, whole shares, **total invested**, not market value or unit price).
Use plain numbers without commas. For example, with fictional tickers:

```text
2026-01-15 2 510.75
ABC 2 310.75
XYZ 1 200.00
```

Press Ctrl+Enter to preview. Check the cost basis, charges and remaining cash
before clicking **Apply reviewed balances**. Matching positions are skipped,
unlisted tickers are untouched and new shares or cost corrections change cash
by the difference. Only an empty journal can add opening funds here. If the
journal has later transactions, fewer shares are reported or cash is short,
reconcile with your broker first. No sales or proceeds are inferred.

These are dated **Broker balance** entries, not executions. The journal shows
total basis for each such entry. Existing first-purchase dates are retained;
for new positions, holding days start at the snapshot. Earlier trades and
charges are not reconstructed. Click **Refresh prices**; until a usable quote
is available, imported balances show cost estimates. Do not enter the same
buys again. To replace a balance with actual fills, remove that balance first.
Older app versions cannot read these entries; restore the pre-import backup
before rolling back.

## Stock research

On **Monthly actions**, click **Refresh research** for all recommendations
and open positions. On **Portfolio**, the same button checks holdings only.
Both pages share a local cache. Only public tickers or company names are sent
to the data providers. This refresh is separate from **Refresh prices**.
P/E, ROE, RSI and headline tone appear next to each ticker. Use **Show all
research columns**, **Inspect stock** and the source links for detail.
CSV, Excel and newly saved plans include the available metrics.

- **Screener.in**: consolidated or standalone financials, valuation, dividend
  yield, return ratios, EPS, margins and debt/equity (borrowings divided by
  equity capital plus reserves). Quarterly growth uses a positive year-ago
  comparison. Check the statement period and basis, especially for banks.
- **Yahoo Finance**: up to one year of daily NSE closes, excluding today's
  session before 3:30 PM IST. Includes 20/50/200-session averages, Wilder RSI
  (14), MACD (12/26/9), 21/63-session returns, closing range and relative
  volume. Short histories leave some indicators blank.
- **Google News India**: up to six matching English headlines from the last
  30 days. Each headline scores +1 or −1 for positive or negative keywords,
  zero for both or neither. The sign of their sum gives the displayed tone.
  This is not article analysis; matches can be wrong or miss context.

Check the displayed dates. A failed source retains its last successful data
with a warning. Missing values are not zeros. Research does not affect
the selection, sizing, P&L or backtests.

## Intraday portfolio prices

Click **Refresh prices** in the sidebar. The app checks the official NSE close.
On weekdays from 9:15 AM IST, until today's closing file is available, it
also requests public NSE quotes for held tickers from Yahoo Finance. No broker
API is required. Only the ticker is included in each quote request, never
quantities, cash, notes or purchase prices.

On **Portfolio**, turn on **Auto-refresh every 5 minutes** to check public
quotes while the page stays open (weekdays 9:15 AM–3:45 PM IST). This
optional switch is off by default. Quotes can be delayed or missing, especially
on holidays. The **Mark** column shows the source and IST time or date. If a
request fails, the app retains an available same-day quote or a usable official
close. **Fill** means it has neither since the trade date; it uses your last
recorded price instead. Check with your broker before placing orders.

Intraday quotes change the displayed holdings value and unrealised P&L, not
your cash, trade history, saved plans or monthly targets. Once the market
closes, click **Refresh prices** again after the NSE file is published to
save the official closing checkpoint for performance history.

## Monthly checklist

Review on the first NSE trading day **on or after the 12th, around 7 PM IST**.
For the bundled example, the next review is **12 January 2027 IST**, comparing
December with November. The disclosure deadline does not guarantee that the
archive, supplemental comparisons or closing prices are ready.

1. **Monthly data → Fetch disclosures** in the sidebar. Check coverage,
   exclusions, month and quote date, then **Save reviewed disclosures**.
   Allow several GB of temporary disk space. Retry later if data is incomplete.
   You can fetch the prior two months individually for missing trend columns.
   **Refresh prices** saves a closing-price checkpoint without changing picks.
2. **Fund activity** shows the top ten buys, sales or new positions per fund
   category, three months of buyer counts and the scheme names for each ticker.
3. **Settings** controls picks per category (1–10), company cap, estimated
   charges, coverage and review alerts. Set **Maximum investment ₹ → Update
   limit** in the sidebar whenever your budget changes. It means the desired
   total allocation, including shares already held. It does not add cash.
4. **Monthly actions** rechecks every open holding, including last month's
   positions, after you save new disclosures. HOLD keeps your share count,
   ADD or TRIM adjusts it, and EXIT means the new target is zero. Save a
   plan before trading. A snapshot records the worksheet and settings; it never
   changes your account. Share quantities use the latest saved close, or a
   labelled more recent fill. Check live prices, events and settled cash at your
   broker. A stale close (over three days old) or an old disclosure period
   prevents saving a new plan.
5. **Portfolio → Record transaction**: enter the cash you actually allocated as
   a deposit before logging buys. Trade separately at your broker. Enter each
   actual fill with IST date, ticker, whole shares, price and total charges.
   Enter sales first if using their proceeds. Recheck the remaining quantities
   after partial fills. Record withdrawals, and enter a split/bonus using the
   new total quantity and post-action price; no adjustment happens automatically.
6. **History & backtest** shows transactions, closed shares, performance at saved
   closes and prior plans. To correct an error, remove the incorrect entry and
   re-enter it. The ledger rejects changes that leave negative cash or shares
   at any point. Same-day entries use recording order. Download tables as CSV
   or Excel. Keep those files private.

### Sizing and performance

By default ₹1,50,000 is split across 15 slots, with a 10% company cap and
estimated costs of 0.15% per side. Duplicate tickers combine before rounding.
Unused rounding cash can fund one share of an expensive pick without exceeding
the cap. If it still doesn't fit, check the reason in the worksheet and adjust
the limit or cap if appropriate. Unfilled slots remain cash. The funding gap
includes estimated charges and assumes projected sales fill. Changing a limit
can also create trims or exits. Stocks outside the new selection are marked
EXIT; profit and selling alerts alone never force a sale.

For example, with a ₹15,000 planning limit and a 10% cap, the most the
worksheet can allocate to one company is ₹1,500. If even one share costs
more, an unowned selection shows CASH. That is a budget constraint, not a
negative assessment of the stock. A held stock with a zero target shows
EXIT instead; check the reason, which may be sizing rather than a rank change.

Actual P&L uses weighted-average cost and your entered fees, not tax lots.
Account returns treat net deposits/withdrawals as start-of-interval flows.
The first checkpoint includes earlier trades; the equal-weight Nifty 100,
Midcap 150 and Smallcap 250 benchmark starts at the first available index
close. Missing holding prices skip checkpoints. Refresh regularly to build
history; no missing daily closes are reconstructed. Check mergers, renames,
dividends and tax separately.

The offline **Backtest** is a separate [96-month historical replay](data/README.md)
with 1–5 picks per category, adjustable dates, costs and cap, no rounding-cash
pooling and a simulated final sale. Use a 100% company cap to reproduce the
original uncapped study. It is not a forecast or the return of your account.

### Should I buy immediately or wait?

Go to **History & backtest → Entry & holding**. This offline study keeps
each month's original picks for one through six months, rather than replacing
them at the next review. It never changes your ledger or recommended trades.

1. Choose an entry date. The 11th and 12th are hypothetical: the archive does
   not tell us when every fund published. For an evening review, the default
   uses the next trading session's close.
2. Choose **All · equal slots** to study the picks regardless of share price,
   **All · whole shares** for your investment limit and cap, or one fund
   category. Set fees and the range of starting months. Later exits can
   extend beyond that range, up to December 2026.
3. Compare profitable baskets with the separate Nifty 50 and mandate benchmark
   win rates. Pick a horizon to compare an immediate purchase, a five-session
   wait, a 2% dip, the 20-day average and a five-day breakout. All rules use
   the same exit dates. Expand the results for CSV or Excel downloads.

Example: at ₹15,000, a 10% company cap, pooling on and 0.15% each side,
the next-session one-month test made money in 69/96 starts but beat Nifty 50
in only 50/96. Average return was 1.30% versus 2.14% for fractional slots.
Neither these overlapping observations nor the highest historical mean
guarantees future performance. See [method and data](data/README.md#fixed-baskets-and-entry-timing).

## Private data, backups and GitHub

Close the app and back up `~/.mf-portfolio/portfolio.sqlite3` (Windows:
`%USERPROFILE%\.mf-portfolio\portfolio.sqlite3`). Restore by copying the file
back while stopped. This local database is not encrypted. Keep it outside the
project; `MF_PORTFOLIO_HOME` overrides its directory. It holds your transactions,
settings, snapshots and refreshed data. Do not put credentials in the notes.

To create a separate GitHub project, run `py -3.12 export.py` on Windows or
`python3 export.py` on macOS/Linux from this directory. Extract the resulting
`mf-portfolio.zip` into a **new** folder and upload the extracted project,
including `.streamlit/config.toml`, `.gitignore` and `data/`. This explicit
file list excludes the database, local environment, private exports and later
paper baskets. You can also use the supplied standalone ZIP directly.

## Optional paper portfolio CLI

[November report](history/2026-11/report.md) · [Individual funds](history/2026-11/portfolio.csv).
This original fixed five-per-category fractional-share experiment uses separate
files, not your dashboard settings or actual trades. After setup, activate
`.venv` (`source .venv/bin/activate` or `.\.venv\Scripts\Activate.ps1`), then run:

```sh
python portfolio.py --check  # latest saved basket vs latest published NSE close
python portfolio.py          # freeze the previous month's picks, or show them if saved
```

- Run the second command **on or after the 12th IST, after market data is
  published**. It uses the last completed Indian calendar month. The 12 January
  run compares December holdings with November, values November's frozen picks,
  then saves December's new reference. A late run uses the latest available
  close, never a retroactive purchase on the 12th.
- `history/YYYY-MM/` is named by disclosure month. `report.md` shows the picks
  and previous basket's gross returns, `portfolio.csv` includes ISINs, prices
  and scheme names. Opening a saved month does not fetch or overwrite data.
  `--check` is read-only. Back up `history/` before moving or replacing the project.
  If you skip a month, there's no automatic backfill.
- New snapshots need internet and several GB of temporary space for the
  disclosure archive. To reuse a downloaded database, add
  `--database /path/to/portfolio.db`. To keep a separate experiment, add
  `--history /path/to/other-folder` to both commands. Run offline tests with
  `python -m unittest -v`.

## Rules and limitations

- Categories are **fund mandates**, not the companies' market-cap ranks.
  Compare ordinary equity share counts across the two disclosures. A buyer
  initiated or increased a holding. A seller trimmed or exited.
- **Large and mid:** at least three buying schemes and at most one selling
  scheme per category. Rank by buyers, then fresh entries. One large seller
  can outweigh several buyers, so check net shares too.
- **Small:** rank by funds moving from zero to positive shares, then by all
  buyers. Re-entries qualify. No seller limit. For both rules break remaining
  ties by gross shares added × disclosure-month closing price, then ticker.
- **CLI only:** five slots per category, each 1/15 of the portfolio. A repeat across categories
  occupies two slots; unused slots earn zero. Each period starts equal-weighted
  with theoretical fractional shares. Returns use closing prices adjusted for
  recorded splits/bonuses, without dividends, fees, slippage or tax. A missing
  price is not treated as a zero return. Review mergers, demergers, unusual
  movements and late or revised disclosures manually.
- Sources: [AMFI](https://www.amfiindia.com/spages/NAVAll.txt),
  [portfolio archive](https://github.com/captn3m0/india-mutual-funds-info/releases),
  [Fund Tracker India](https://fundtrackerindia.com/categories) for missing
  comparisons (rounded figures), [NSE](https://www.nseindia.com/all-reports)
  and [Tapetide](https://tapetide.com/insight/reports/bonus-shares-stock-splits/2026).
  A new selection needs archive pairs for at least 75% of schemes and final
  coverage of at least 90% in each category. The dashboard defaults to 95%
  per category and can require 100%. If insufficient, retry later.
