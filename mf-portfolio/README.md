# Indian mutual fund paper portfolio

Follow one basket from each month's published scheme portfolios. This is a paper
experiment, not a trading service. It places no orders and needs no API keys.

**Start here:** [November 2026 results](history/2026-11/report.md) ·
[CSV with the individual funds](history/2026-11/portfolio.csv).
The first reference is the **18 December 2026 NSE close (IST)**, the last
available close when the screen was run. These are reference prices, not fills.
The next run is **12 January 2027 IST, after NSE publishes the close**.
If the 12th is a holiday or the data is late, retry after the next available close.

## Local setup

Use Python 3.12. In the DevOps repository, enter `mf-portfolio/`, leaving
`mutual-funds/` beside it for the shared data readers. **For a standalone copy**,
run `python3 export.py` from this directory (`py -3.12 export.py` on Windows).
Extract `mf-portfolio.zip` anywhere and enter its `mf-portfolio/` directory.
It includes the readers and November baseline, not your later local history.
You can run the following commands in either version.

Linux/macOS:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python portfolio.py
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python portfolio.py
```

## Each month

Activate the environment again, then run:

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
- Five slots per category, each 1/15 of the portfolio. A repeat across categories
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
  coverage of at least 90% in each category. If insufficient, retry later.
