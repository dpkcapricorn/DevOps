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

## Fixed baskets and entry timing

`timing.json.gz` extends these same frozen picks with historical closing prices,
not precomputed portfolio returns. `timing.py` joins to `replay.csv.gz` by
entry month and ticker. There are 96 original baskets and a final exit-only
month. Across all baskets there are 1,431 occupied slots and 1,373 distinct
stock/month pairs. A stock selected by two categories has two slots but one
entry signal. Missing slots stay in cash. No reranking takes place during a hold.

### Inputs and dates

- **Source:** [NSE archives](https://www.nseindia.com/all-reports). Equity
  `cmDDMONYYYYbhav.csv.zip` before 8 July 2024, then
  `BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip`. Index files:
  `ind_close_all_DDMMYYYY.csv`. The 11 April 2023 index file labels its rows
  `04-11-2023` in month-first format. The calendar uses available weekday
  closes and the original study's 12 November 2023 special session; other
  weekend sessions are excluded. All dates are IST.
- `days` contains each window's trading dates, starting 20 sessions before the
  first possible entry and ending ten sessions after the last possible reference
  close (except the exit-only window). `starts` indexes three reference closes:
  first session on/after the 11th, first on/after the 12th, and the next
  session after the latter. `levels` holds Nifty 100, Midcap 150, Smallcap 250
  and Nifty 50 price-index closes at each reference.
- Each `stocks` entry contains `prices` in rupees aligned with `days` and
  `exits` at the three reference closes one to six months later. Only completed
  exits through December 2026 are included. Nulls in the pre-entry history
  mean no quote was available; the technical windows require complete prices.
  Match renames by ISIN, otherwise use the same ticker across splits.
- `events` holds ex-date, share multiplier and estimated spin-off value per
  old share. Only apply events after the buy through the exit. The indicators
  normalize earlier events only through each observation. In addition to the
  adjustments above, longer paths include estimated credits of ₹261.85 per
  RELIANCE, ₹40 per TVSMOTOR and ₹40.20 per HINDUNILVR. Exit marks include
  the HDFC exchange and 1.14 TATACONSUM per TATACHEM after the March 2020
  demerger where applicable. No separate dividend or rights-issue model.

### How to interpret the test

This is an **entry-date sensitivity study**, not a point-in-time filing
database. Actual release timestamps are unknown. In particular, buying on
the 11th or 12th may use data unavailable before that close. The next-session
case is a proxy for reviewing after the market closes, not a guarantee of
availability or an exact executable price. Later revisions and the historical
universe also affect results. These are the same picks used to develop the
strategy, not a new out-of-sample validation.

Each cohort starts with fresh capital. All rules exit on the same monthly
reference date for each horizon; a delayed buyer spends less time invested.
Idle cash earns zero. Immediate entry uses the reference close. Fixed delay
uses the fifth subsequent close. For the remaining rules, evaluate each
stock from session 0 through 8 inclusive:

- close at least 2% below its reference close;
- close strictly above the mean of its last 20 closes including that observation;
- close strictly above the preceding five closes, excluding that observation.

Buy at the following session's close after the first trigger, or session 10
if none triggers. Non-triggering picks are not discarded. `Deadline buys` in
the download counts those fallback purchases. A basket with zero purchases
has a zero return, not a win. Costs apply at entry and exit. No stop-loss,
separate slippage or taxes. The comparison index invests at the reference
close, incurs no costs, and is held without intermediate rebalancing.

Fractional mode allocates 1/15 per slot (1/5 in category views), including
entry costs. Whole shares use the current planning capital, cap and rounding
setting, always with five slots per category. Each execution date sizes only
its own orders with the same 15-slot denominator. Only same-session rounding
cash can be pooled and remaining cash limits purchases. Different rules can
therefore buy different numbers of stocks. The results for these two sizing
modes are not interchangeable.

`Positive %` is the percentage of completed baskets with a net return above
zero. `Beat benchmark %` and `Beat Nifty 50 %` are strict outperformance
frequencies. `vs immediate (pp)` is the mean paired return difference in
percentage points. `Worst %` is the worst **ending** return, not intraperiod
drawdown. Multi-month baskets overlap and are not independent trials. The
means are not annualized, compounded or returns from repeatedly reinvesting
the same capital. To compare identical starting months for all six horizons,
end the entry-month filter at June 2026.

Run `python -m unittest -v test_timing` from `mf-portfolio/` to reconcile
all original one-month prices, adjusted returns and blended index returns,
and check the timing rules, fees, date windows and allocation results.
