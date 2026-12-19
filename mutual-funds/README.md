# Monthly Indian mutual fund buying

Find the five stocks bought by the most large-, mid- and small-cap equity schemes,
plus the five most common **new positions** in each category.

**When to run:** the 12th of each month, around 9 AM IST. Under
[SEBI's March 2026 master circular, §6.1.1](https://www.sebi.gov.in/sebi_data/attachdocs/mar-2026/1774024028162.pdf),
monthly equity portfolios are due within 10 calendar days of month-end. The
archive may need additional time. For example, a run on 12 January 2027
compares 31 December 2026 with 30 November 2026, not a partial January.

## Run on GitHub (no Python installation)

Once the workflow is on the repository's default branch, with Actions enabled:

1. Open **Actions → Monthly mutual fund buying → Run workflow**.
2. Leave the month blank for the last completed month in India, or enter `YYYY-MM`.
3. Open the finished run for the summary, then download the **mutual-funds** artifact
   for the full CSVs. Save a copy before the repository's artifact retention expires.

**Optional automatic run:** in **Settings → Secrets and variables → Actions →
Variables → New repository variable**, set `MF_MONTHLY_ENABLED` to `true`.
The report job then runs on the 12th at 9 AM IST (GitHub may delay it).
Remove the variable to stop automatic reports. Manual runs remain available.
No API keys are needed. The workflow has read-only repository permissions and
does not commit reports. To reuse it elsewhere, copy this directory and
[`../.github/workflows/mutual-funds.yml`](../.github/workflows/mutual-funds.yml)
to the same paths on that repository's default branch.

## Run locally

Use Python 3.12, internet access and several GB of temporary disk space.
From the repository root on Linux/macOS:

```sh
cd mutual-funds
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python report.py
```

On Windows use `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`
in PowerShell. On subsequent runs, activate the environment and run
`python report.py` again. To rerun a specific month:

```sh
python report.py --month 2026-11
```

Each run writes `reports/YYYY-MM/` (same-month reruns replace the files):

- `report.md` — both sets of top-five tables, ties at the buyer cutoff and exclusions.
- `stocks.csv` — all changed stocks in scope, including the names of schemes
  that initiated, added, trimmed or exited and the aggregate change in shares.
- `coverage.csv` — current AMFI scheme list with comparison source or exclusion.

`--output PATH` changes the parent folder. `--database PATH` uses an already
decompressed `portfolio.db` rather than downloading the archive again. Other
sources are still read online. Run `python -m unittest -v` for offline tests.

## How to read the results

- The universe comes from [AMFI](https://www.amfiindia.com/spages/NAVAll.txt).
  The category is the **fund's mandate**, not a filter on the company's market cap.
  Plans and options count once. Index funds, ETFs and blended mandates are excluded.
- Compare month-end equity share quantities from the
  [AMC disclosure archive](https://github.com/captn3m0/india-mutual-funds-info/releases).
  Track ordinary equities matched by ISIN to [NSE closing files](https://www.nseindia.com/all-reports)
  and quoted at the target month-end. Use [Tapetide](https://tapetide.com/insight/reports)
  for split and bonus factors. Derivatives and price changes alone do not count.
- For missing pairs, try [Fund Tracker India](https://fundtrackerindia.com/categories)
  only when the comparison names both requested months and the full set of changes is
  available. Its share quantities may be rounded. Historical runs use the current
  scheme roster; older comparisons may have fewer funds or miss renamed schemes.
- A **buyer** increased shares, including purchases from zero. **New** means absent
  at the preceding month-end, not necessarily the first purchase ever. Rank by
  buyers, then new positions (reverse these for the new-position table), then
  gross additions valued at the closing price, then ticker. Net shares include
  all decreases, so a widely bought stock can still show net selling.
- The run stops if the archive supplies fewer than 75% of current schemes or final
  coverage falls below 90% in any category. Check exclusions even on successful
  runs. If filings are late, rerun after the next archive update. The script never
  silently substitutes an older month.

Monthly snapshots cannot identify intramonth trades, actual purchase prices or
every corporate restructuring. Check unusual changes against the original AMC
files before relying on them. This is a research screen, not investment advice.
