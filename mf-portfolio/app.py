"""Run with: python -m streamlit run app.py --server.address=127.0.0.1"""

from datetime import date, datetime
from uuid import uuid4

import pandas as pd
import streamlit as st

import ledger
import market
import strategy
from downloads import spreadsheets

st.set_page_config(page_title="Fund Ledger", page_icon=":material/account_balance_wallet:",
                   layout="wide")
st.html("""<style>
.block-container {padding-top: 2.4rem; padding-bottom: 3rem; max-width: 1440px;}
[data-testid="stMetricValue"] {font-size:clamp(1.25rem,2vw,1.9rem); font-weight:600;}
[data-testid="stSidebar"] [role="radiogroup"] {gap:0.7rem;}
[data-testid="stSidebar"] [role="radiogroup"] p {font-size:1rem;}
h1 {letter-spacing:-.035em;} h3 {letter-spacing:-.02em;}
</style>""")


def money(n):
    """Format paise using Indian grouping."""
    whole, frac = divmod(abs(int(n)), 100)
    prefix, last = str(whole)[:-3], str(whole)[-3:]
    while prefix:
        last = prefix[-2:] + "," + last
        prefix = prefix[:-2]
    return ("−" if n < 0 else "") + f"₹{last}.{frac:02d}"


def metrics(items):
    for col, (label, value) in zip(st.columns(len(items)), items):
        col.metric(label, value)


def table(rows, name, *, height="auto"):
    if not rows:
        st.caption("No matching records.")
        return
    st.dataframe(rows, hide_index=True, height=height, width="stretch")
    with st.expander("Export table", icon=":material/download:"):
        csv, xlsx = spreadsheets(rows)
        with st.container(horizontal=True):
            st.download_button("CSV", csv, f"{name}.csv", "text/csv", key=f"csv-{name}",
                               on_click="ignore")
            st.download_button("Excel", xlsx, f"{name}.xlsx",
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               key=f"xlsx-{name}", on_click="ignore")


def done(message):
    st.session_state.notice = message
    st.rerun()


def write(kind, key, value):
    with ledger.connect() as db:
        ledger.save(db, kind, key, value)


@st.cache_data(show_spinner=False)
def baseline():
    return market.seed()


today = datetime.now(market.report.IST).date()
requested = market.report.previous_month(today).strftime("%Y-%m")
seed = baseline()
with ledger.connect() as db:
    settings = ledger.DEFAULTS | ledger.records(db, "settings").get("current", {})
    events = ledger.entries(db)
    months = seed["months"] | ledger.records(db, "month")
    marks = seed["quotes"] | ledger.records(db, "quote")
    plans = ledger.records(db, "plan")

book = ledger.account(events)
latest = max(months)
day = max(marks)
prices = marks[day]["prices"]
month = months[latest]
enough = market.sufficient(month, settings["coverage"])
stale = (today - date.fromisoformat(day)).days > 3
current = latest == requested and day >= today.replace(day=12).isoformat() and not stale
positions = strategy.holdings(book, day, prices, today)
checkpoints = ledger.history(events, marks)


@st.dialog("Record a broker transaction", width="medium")
def transaction():
    st.caption("Completed activity only. Enter cash deposits before buys. No orders are sent.")
    kind = st.segmented_control("Type", ["Deposit", "Withdrawal", "Buy", "Sell", "Split/bonus"],
                                default="Buy" if book.cash else "Deposit", selection_mode="single")
    if not kind:
        return
    cash = kind in ("Deposit", "Withdrawal")
    token = st.session_state.fill_token
    with st.form(f"entry-{kind}-{token}"):
        day_entered = st.date_input("Transaction date (IST)", value=today, max_value=today)
        symbol, qty, fees = "", 0, 0
        if not cash:
            if kind == "Buy":
                symbol = st.text_input("NSE ticker", placeholder="e.g. HINDUNILVR")
            else:
                symbol = st.selectbox("Held ticker", list(sorted(book.holdings)), index=None,
                                      accept_new_options=True) or ""
            qty = st.number_input("New total shares" if kind == "Split/bonus" else "Shares filled",
                                  min_value=1, step=1)
        price = st.number_input("Amount ₹" if cash else
                                ("Post-action price ₹" if kind == "Split/bonus" else "Fill price ₹"),
                                min_value=0.0, step=0.01, format="%.2f")
        if kind in ("Buy", "Sell"):
            fees = st.number_input("Total actual charges ₹", min_value=0.0, step=0.01, format="%.2f")
        note = st.text_input("Note or broker reference (optional)", max_chars=160)
        if st.form_submit_button(f"Record {kind.lower()}", type="primary"):
            try:
                with ledger.connect() as db:
                    ledger.post(db, day_entered.isoformat(), kind, symbol, qty, ledger.paise(price),
                                ledger.paise(fees), note, token, today)
            except ValueError as exc:
                st.error(str(exc))
            else:
                done(f"{kind} recorded in your local ledger.")


def record_button():
    if st.button("Record transaction", icon=":material/add:", type="primary"):
        st.session_state.fill_token = uuid4().hex
        transaction()


def coverage(data):
    st.caption("   ·   ".join(f"{cat} {value}" for cat, value in data["coverage"].items())
               + f"   ·   {data['supplemental']} supplemental comparisons")
    if data["missing"]:
        st.caption("Excluded: " + ", ".join(data["missing"]))


def refresh_panel():
    st.write("**Review date:** first NSE session on or after the 12th, around 7 PM IST.")
    st.caption("Preview the last completed month before saving. Allow several GB of temporary "
               "disk space for the archive. The 10th is the disclosure deadline, not a data guarantee.")
    period = requested
    options = [period]
    for _ in range(2):
        options.append(market.previous(options[-1]))
    selected = st.selectbox("Disclosure month", options)
    if st.button("Fetch disclosures", icon=":material/cloud_download:"):
        st.session_state.pop("preview", None)
        try:
            with st.spinner("Comparing scheme portfolios and checking coverage…"):
                data = market.load_month(date.fromisoformat(selected + "-01"))
                asof, quotes = market.prices(today)
                st.session_state.preview = (data, asof, quotes)
        except Exception as exc:
            st.error(f"Refresh failed. Saved records are unchanged. {exc}")
    if "preview" not in st.session_state or st.session_state.preview[0]["month"] != selected:
        return
    data, asof, quotes = st.session_state.preview
    st.write(f"**{selected} preview**  ·  NSE close {asof}")
    coverage(data)
    if not market.sufficient(data, settings["coverage"]):
        st.warning("Coverage below your minimum. Retry after the archive updates.")
        return
    if selected == requested and asof < today.replace(day=12).isoformat():
        st.warning("Wait for the first published close on or after the 12th.")
        return
    st.write("Selected: " + ", ".join(market.ranks(data, settings["slots"])))
    if st.button("Save reviewed disclosures", type="primary"):
        with ledger.connect() as db:
            ledger.save(db, "month", selected, data)
            ledger.save(db, "quote", asof, quotes)
        del st.session_state.preview
        done(f"{selected} disclosures saved. Broker holdings and previous plans were not changed.")


def sidebar():
    with st.sidebar:
        st.markdown("## :material/account_balance_wallet: Fund Ledger")
        st.caption("INDIA   /   LOCAL WORKSPACE")
        page = st.radio("Workspace", ["Portfolio", "Monthly actions", "Fund activity",
                                      "History & backtest", "Settings"], label_visibility="collapsed")
        st.divider()
        with st.form("capital"):
            limit = st.number_input("Maximum investment ₹", min_value=1000,
                                    value=int(settings["capital"]), step=5000,
                                    help="Total target, including existing holdings. This is not a deposit.")
            if st.form_submit_button("Update limit", width="stretch"):
                write("settings", "current", settings | {"capital": limit})
                done("Investment limit updated. No cash or trades were recorded.")
        st.caption(f"Recorded cash  ·  {money(book.cash)}")
        st.divider()
        st.markdown(f"**Disclosures**  ·  {latest}  \n**NSE close**  ·  {day} IST")
        if not current or not enough:
            st.warning("Historical preview · refresh before acting.")
        if st.button("Refresh prices", icon=":material/refresh:", width="stretch"):
            try:
                with st.spinner("Loading public NSE files…"):
                    asof, data = market.prices(today)
                write("quote", asof, data)
                done(f"NSE prices saved for {asof} IST.")
            except Exception as exc:
                st.error(f"Prices not updated: {exc}")
        with st.expander("Monthly data", icon=":material/calendar_month:"):
            refresh_panel()
        st.caption("Manual fills only · No broker connection")
    return page


def overview():
    st.title("Portfolio")
    st.caption("Actual holdings from your journal. Planning capital and recommendations never count as trades.")
    invested = sum(p.cost for p in book.holdings.values())
    market_value = sum(ledger.paise(row["Value ₹"]) for row in positions)
    unrealised = market_value - invested
    metrics([("Account value", money(market_value + book.cash)), ("Cash", money(book.cash)),
             ("Unrealised P&L", money(unrealised)), ("Realised P&L", money(book.realised))])
    with st.container(horizontal=True, vertical_alignment="center"):
        record_button()
        st.caption(f"Net deposits {money(book.funded)}   ·   Open cost {money(invested)}"
                   f"   ·   Charges {money(book.fees)}")
    if positions:
        st.subheader("Holdings")
        for ticker in sorted(book.holdings.keys() & month["actions"].keys()):
            st.warning(f"{ticker}: {latest} share multiplier ×{month['actions'][ticker]}. "
                       "Reconcile with the broker if held on the ex-date. No automatic adjustment.")
        if any(r["Mark"].startswith("Fill") for r in positions):
            st.warning("Some values use the last fill instead of a current close. Check prices and corporate actions.")
        table(positions, "holdings")
    else:
        st.info("Start with a deposit, then record purchases after they fill at your broker. "
                "Review proposed quantities under Monthly actions.")
        st.subheader("Current selection")
        st.caption("Research only · No shares have been added to your account.")
        coverage(month)
        for col, cat in zip(st.columns(3), market.sources.CATEGORIES):
            with col.container(border=True):
                st.markdown(f"**{cat} cap**")
                st.caption("Fresh entries" if cat == "Small" else "3+ buyers · at most 1 seller")
                chosen = market.portfolio.select(cat, market.stocks(month, cat), settings["slots"])
                for i, stock in enumerate(chosen, 1):
                    st.text(f"{i:>2}   {stock.symbol}")
    if len(checkpoints) > 1:
        st.subheader("Account growth vs Nifty blend")
        st.line_chart(pd.DataFrame(checkpoints).set_index("Date")[["Growth %", "Nifty blend %"]],
                      y_label="Growth (%)", height=260)
        st.caption("Saved price checkpoints only. Blends Nifty 100, Midcap 150 and Smallcap 250 equally.")


def actions():
    st.title("Monthly actions")
    coverage(month)
    st.caption("Compare your actual shares with the current strategy. Prior ranks use the same settings. "
               "Figures are indicative, not broker orders.")
    if not enough:
        st.error("Coverage below your minimum. Fetch and review a more complete month.")
        return
    try:
        result = strategy.plan(months, day, prices, book, settings)
    except ValueError as exc:
        st.error(str(exc))
        record_button()
        return
    rows = result["rows"]
    metrics([("Target holdings", money(result["target"])), ("Purchases", money(result["buys"])),
             ("Sales", money(result["sells"])), ("Estimated charges", money(result["charges"]))])
    if result["cash_after"] < 0:
        st.warning(f"Additional cash needed: {money(-result['cash_after'])} after estimated sales. "
                   "Reduce the investment limit or record actual funding before entering buys.")
    else:
        st.success("Estimated cash after trades: " + money(result["cash_after"]))
    if not current:
        st.warning("This is an older screen. Refresh disclosures and prices to save a new plan.")
    if stale:
        st.warning("The price file is more than three days old. Check for a newer close.")
    if any(p.last > day for p in book.holdings.values()):
        st.warning("For trades after the last close, this worksheet uses your last fill price. "
                   "Refresh prices before trading.")
    st.caption("EXIT and TRIM release cash; ADD and BUY require cash. HOLD keeps the current share count. "
               "CASH means no affordable allocation. Review flags never force a sale.")
    table(rows, "actions", height=500)
    with st.container(horizontal=True):
        if st.button("Save plan snapshot", disabled=not current, icon=":material/bookmark:"):
            stamp = datetime.now(market.report.IST).isoformat(timespec="microseconds")
            write("plan", stamp, result | {"coverage": month["coverage"]})
            done("Saved an immutable plan in History. No fills recorded.")
        record_button()
    st.caption("Confirm quantities and fills with your broker. Verify split, bonus and merger entries before trading.")


def activity():
    st.title("Fund activity")
    cols = st.columns(3)
    key = cols[0].selectbox("Month", sorted(months, reverse=True))
    category = cols[1].selectbox("Fund mandate", market.sources.CATEGORIES)
    mode = cols[2].selectbox("Ranking", ["Most bought", "Most sold", "Fresh entries"])
    coverage(months[key])
    rows = market.activity(months, key, category, mode)
    st.subheader(f"Top 10 · {mode.lower()}")
    st.caption("Dated columns show the number of buyers by month. Missing snapshots are blank. "
               "A buyer increased shares; a seller reduced or exited.")
    table([{k: v for k, v in r.items() if k not in ("Started", "Increased", "Reduced or exited")}
           for r in rows[:10]], "top-ten")
    if rows:
        st.subheader("Scheme breakdown")
        ticker = st.selectbox("Search by ticker", [r["Ticker"] for r in rows])
        row = next(r for r in rows if r["Ticker"] == ticker)
        st.write(row["Company"])
        for col, key in zip(st.columns(3), ["Started", "Increased", "Reduced or exited"]):
            col.markdown(f"**{key}**")
            col.text(row[key].replace("; ", "\n") or "None")
        with st.expander("Full ranking and scheme names"):
            table(rows, "fund-activity")


def journal():
    record_button()
    if not events:
        st.info("Your local account has no recorded transactions.")
        return
    rows = [{"ID": e["id"], "Date": e["day"], "Type": e["kind"], "Ticker": e["ticker"],
             "Shares": e["qty"], "Price or cash ₹": e["price"]/100,
             "Fees ₹": e["fees"]/100, "Note": e["note"]} for e in reversed(events)]
    table(rows, "journal")
    with st.expander("Correct an entry"):
        selected = st.selectbox("Remove an incorrect record, then enter its replacement",
                                [r["ID"] for r in rows])
        confirm = st.checkbox(f"Remove transaction #{selected}", key=f"remove-{selected}")
        if st.button("Remove record", disabled=not confirm):
            try:
                with ledger.connect() as db:
                    ledger.remove(db, selected)
                done("Transaction removed.")
            except ValueError as exc:
                st.error(str(exc))
    if book.sales:
        st.subheader("Closed shares · profit analysis")
        gains = [r["Realised ₹"] for r in book.sales]
        st.caption(f"{sum(v > 0 for v in gains)} profitable sales out of {len(gains)}. "
                   "Uses weighted-average cost, not tax lots.")
        table(book.sales, "realised")


def history():
    st.title("History & backtest")
    view = st.segmented_control("View", ["Transactions", "Performance", "Saved plans", "Backtest"],
                                default="Transactions", label_visibility="collapsed")
    if view == "Transactions":
        journal()
    elif view == "Saved plans":
        if not plans:
            st.info("Use Save plan snapshot in Monthly actions to keep a dated decision record.")
            return
        stamp = st.selectbox("Saved at (IST)", sorted(plans, reverse=True))
        plan = plans[stamp]
        st.caption(f"Disclosures {plan['month']} · Close {plan['date']} · "
                   f"Investment limit {money(ledger.paise(plan['settings']['capital']))}")
        table(plan["rows"], "saved-plan")
        with st.expander("Settings at review"):
            st.json(plan["settings"])
    elif view == "Performance":
        if not checkpoints:
            st.info("Add a deposit and refresh prices after the transaction date to create a checkpoint.")
            return
        frame = pd.DataFrame(checkpoints)
        st.caption("Cash flows are counted at the start of each interval. The first return includes "
                   "earlier trades; the benchmark starts at the first available index close. "
                   "Drawdowns are measured only at saved checkpoints.")
        st.line_chart(frame.set_index("Date")[["Growth %", "Nifty blend %", "Drawdown %"]],
                      y_label="Percent", height=270)
        period = st.radio("Period", ["Monthly", "Annual", "Every close"], horizontal=True)
        if period != "Every close":
            length = 7 if period == "Monthly" else 4
            frame = frame.groupby(frame["Date"].str[:length]).tail(1).copy()
        index = 100 + frame["Growth %"]
        frame["Period return %"] = ((index / index.shift(fill_value=100)) - 1) * 100
        table(frame.round(2).to_dict("records"), "performance")
    elif view == "Backtest":
        backtest()


def backtest():
    import replay
    st.subheader("Monthly rotation · historical simulation")
    st.caption("Offline study. Whole shares, next-session closes after each monthly review. "
               "Up to five per category; unused cash stays idle. No spare-cash pooling, dividends or taxes. "
               "Historical availability and some corporate actions are approximate.")
    choices = replay.months()
    a, b = st.columns(2)
    start = a.selectbox("First entry month", choices)
    end = b.selectbox("Last entry month", [m for m in choices if m >= start], index=None,
                      placeholder=f"Latest · {choices[-1]}") or choices[-1]
    c, d, e = st.columns(3)
    slots = c.number_input("Picks per category", 1, 5, min(settings["slots"], 5))
    fee = d.number_input("Cost per side %", 0.0, 5.0, float(settings["fee"]), step=0.05)
    cap = e.number_input("Company limit %", 1.0, 100.0, float(settings["cap"]), step=1.0)
    rows = replay.run(capital=settings["capital"], fee_pct=fee, slots=slots,
                      start=start, end=end, cap_pct=cap)
    last = rows[-1]
    growth = last["Value"] / settings["capital"]
    metrics([("Final value", money(ledger.paise(last["Value"]))),
             ("Nifty blend", money(ledger.paise(last["Benchmark"]))),
             ("CAGR" if len(rows) >= 12 else "Return",
              f"{(growth ** (12/len(rows)) - 1 if len(rows) >= 12 else growth - 1):.2%}"),
             ("Worst drawdown", f"{min(r['Drawdown %'] for r in rows):.2f}%")])
    frame = pd.DataFrame(rows).set_index("End")
    st.line_chart(frame[["Value", "Benchmark"]], y_label="Value (₹)", height=290)
    table(pd.DataFrame(rows).round(2).to_dict("records"), "simulation", height=310)


def preferences():
    st.title("Settings")
    st.caption("Change the total planning limit in the sidebar. Deposits and withdrawals belong in the journal.")
    with st.form("strategy"):
        a, b = st.columns(2)
        slots = a.number_input("Stocks per category", 1, 10, settings["slots"])
        cap = b.number_input("Maximum per company %", 1.0, 100.0, float(settings["cap"]))
        fee = a.number_input("Estimated cost per side %", 0.0, 5.0, settings["fee"], step=0.05)
        coverage_min = b.number_input("Minimum coverage per category %", 90, 100, settings["coverage"])
        profit = a.number_input("Profit review % · 0 disables", 0, 10000, settings["profit"])
        sold = b.number_input("Most-sold warning · top N", 0, 50, settings["sell_rank"])
        flexible = st.checkbox("Pool unused rounding cash for a first share of expensive picks",
                               value=settings["flexible"])
        st.caption("Never exceeds the total or company limit. Unfilled research slots stay in cash. "
                   "Profit and selling alerts are for review only; the rankings determine exits.")
        if st.form_submit_button("Save settings", type="primary"):
            write("settings", "current", dict(capital=settings["capital"], slots=slots, cap=cap,
                                             fee=fee, coverage=coverage_min, profit=profit,
                                             sell_rank=sold, flexible=flexible))
            done("Strategy settings saved.")
    st.subheader("Local data")
    st.code(str(ledger.DATA / "portfolio.sqlite3"), language=None)
    st.caption("Back up this private file with the app stopped. Never commit it to GitHub. "
               "This app does not request broker credentials or place orders.")
    st.markdown("Sources: [AMFI](https://www.amfiindia.com/spages/NAVAll.txt) · "
                "[AMC archive](https://github.com/captn3m0/india-mutual-funds-info/releases) · "
                "[NSE](https://www.nseindia.com/all-reports) · "
                "[Fund Tracker India](https://fundtrackerindia.com/categories) · "
                "[Tapetide](https://tapetide.com/insight/reports/bonus-shares-stock-splits/2026)")


page = sidebar()
if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))
{"Portfolio": overview, "Monthly actions": actions, "Fund activity": activity,
 "History & backtest": history, "Settings": preferences}[page]()
