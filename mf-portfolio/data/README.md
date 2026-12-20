# Public starting data

`activity.json.gz` contains September–November 2026 aggregate changes by
scheme with the 18 December 2026 NSE close (IST) and three index levels.
September and October use archive pairs only (34/35 large, 33/34 mid and
35/37 small). November includes seven supplemental comparisons from Fund
Tracker India (35/35 large, 34/34 mid, 36/37 small). These snapshots populate
the initial research views, not your positions or transaction history.
Later refreshes are stored in the private local database.

## Step 6 replay inputs

`replay.csv.gz` is a frozen, gzip-compressed UTF-8 CSV, not a live price feed.
It contains 96 monthly baskets from **December 2018 through November 2026**
(entry months), closing on 15 December 2026. It is separate from `history/`,
which names paper portfolios by **disclosure** month. No network, database,
or Streamlit installation is needed to run `replay.py`.

## Source and construction

This is the next-session, whole-share variant of the Step 6 research run
(`sixrun.py`, `nd` dates; `sixhold.py` selections). It uses the NSE **close**
on the session after the first available session on or after the 12th (IST).
The start of each holding period is the end of the preceding one.

- Compare consecutive [archived mutual fund disclosures](https://github.com/captn3m0/india-mutual-funds-info/releases)
  for ordinary equity quantities, matching by ISIN and adjusting share counts.
  November 2018 through October 2026 signals use the preceding month's holdings
  as the baseline. The historical fund universe varies: 19–34 large, 19–33 mid
  and 12–35 small fund comparisons per month.
- Keep up to five ranked stocks per fund category. Large and mid require at
  least three buyers and at most one seller; sort by buyers then fresh entries.
  Small requires a fresh entry; sort by fresh entries then buyers. Break ties
  by gross additions valued at disclosure-month close, then ticker.
- Use [NSE equity bhavcopies and index closes](https://www.nseindia.com/all-reports)
  and [Tapetide split/bonus records](https://tapetide.com/insight/reports/bonus-shares-stock-splits/2026).
  The research calculations also handle ticker changes, the HDFC exchange
  (42 HDFCBANK shares per 25 HDFC), and estimated spin-off credits of ₹39.85
  per MOTHERSUMI and ₹50 per GUJGASLTD share. These are valuation assumptions,
  not actual cash payments.

## CSV and accounting conventions

Each `Start`/`End` pair has 15 rows, ordered by `Category` (Large, Mid, Small)
then `Rank` (1–5). Of 1,440 slots, 1,431 are filled. The remaining nine have
blank security fields: two large slots each in November 2020 and January 2021,
and all five large slots in February 2021.

- `Symbol` and `Entry INR` are the entry ticker and unadjusted closing price
  used to size whole shares. `Successor` is the ticker at exit. `Growth` is
  the adjusted end value per original share divided by `Entry INR` (1.05 = +5%).
- `Benchmark growth` is one plus the arithmetic mean of the same-period price
  returns of Nifty 100, Nifty Midcap 150 and Nifty Smallcap 250. Apply it once
  per month, compounding from the selected starting capital without fees.
- For *n* ranks per category, each slot gets 1/(3*n*) of the account. Combine
  repeated symbols before applying the per-stock cap and rounding down. Vacant,
  capped and unaffordable allocations stay in cash earning zero. If cash cannot
  cover trading costs, resize once with twice the per-side fee rate reserved.
- Costs apply to net changes in each holding, plus the final sale. One-way
  turnover is half the sum of absolute rebalance trades divided by opening
  account value. It excludes liquidation; skip the first row (zero) when
  averaging rollovers. Drawdown is measured at period ends from the running
  peak including initial capital.

The file stores inputs, not precomputed portfolio values or the underlying
scheme archive. It cannot regenerate ranks, test other execution dates, or
verify publication times. Coverage, revised filings, historical classifications
and corporate-action estimates can bias results. No dividends, taxes, liquidity
constraints or separate slippage model are included. These are hypothetical
returns, not fills or forecasts.

Run `python -m unittest -v test_replay` from `mf-portfolio/` to check the data
and reference results. With ₹150,000, five slots per category, no effective
stock cap and 0.15% per side, the full run ends at ₹924,387.57 after liquidation
versus ₹478,171.17 for the benchmark.
