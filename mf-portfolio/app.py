"""Run with: python -m streamlit run app.py --server.address=127.0.0.1"""

from datetime import date, datetime, time, timedelta
from uuid import uuid4

import pandas as pd
import streamlit as st

import balances
import ledger
import market
import research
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


def table(rows, name, *, height="auto", visible=None):
    if not rows:
        st.caption("No matching records.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, height=height, width="stretch",
                 column_order=visible)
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


today = market.now_ist().date()
requested = market.report.previous_month(today).strftime("%Y-%m")
seed = baseline()
with ledger.connect() as db:
    settings = ledger.DEFAULTS | ledger.records(db, "settings").get("current", {})
    events = ledger.entries(db)
    months = seed["months"] | ledger.records(db, "month")
    marks = seed["quotes"] | ledger.records(db, "quote")
    plans = ledger.records(db, "plan")
    insights = ledger.records(db, "research")

book = ledger.account(events)
latest = max(months)
day = max(marks)
prices = marks[day]["prices"]
month = months[latest]
enough = market.sufficient(month, settings["coverage"])
stale = (today - date.fromisoformat(day)).days > 3
current = latest == requested and day >= today.replace(day=12).isoformat() and not stale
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


@st.dialog("Import broker balances", width="large")
def import_balances():
    st.caption("Paste your private snapshot here. It stays on this PC. Use the statement date, "
               "number of stocks and total invested on the first line, then ticker, shares and "
               "total invested per stock. Use spaces, without commas or ₹ signs.")
    text = st.text_area("Broker snapshot", height=160, placeholder="2026-01-15 1 500.00\nABC 2 500.00")
    if not text.strip():
        return
    try:
        asof, targets = balances.parse(text, today)
        rows, after = balances.preview(events, asof, targets)
    except ValueError as exc:
        st.error(str(exc))
        return
    cost = sum(v for _, v in targets.values())
    st.write(f"**{asof}** · {len(rows)} stocks · {money(cost)} invested")
    st.dataframe(rows, hide_index=True, width="stretch")
    changed = sum(r["Action"] != "Skip" for r in rows)
    if not changed:
        st.success("All pasted holdings match. Nothing to import.")
        return
    opening = 0
    if not events:
        opening = ledger.paise(st.number_input("Actual opening funds ₹ (recorded as a deposit)",
                                               min_value=0.0, value=cost / 100, step=1.0))
    st.caption(f"{changed} differences · {len(rows) - changed} unchanged · "
               f"Cash after import: {money(after + opening)}")
    if after + opening < 0:
        st.error("Record the missing cash deposit first. Changing your limit does not add cash.")
        return
    st.warning("Only differences are recorded, as balances on the snapshot date, not individual "
               "trade dates. Cost corrections also adjust cash. Check that your broker cost includes "
               "the charges you want counted. Other tickers and prior journal entries stay in place.")
    if st.button("Apply reviewed balances", type="primary"):
        try:
            with ledger.connect() as db:
                balances.apply(db, events, asof, targets, opening)
        except ValueError as exc:
            st.error(str(exc))
        else:
            done(f"Imported {changed} differences. Use Refresh prices for the latest NSE close.")


def research_controls(symbols, key):
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button("Refresh research", icon=":material/query_stats:", key=f"research-{key}"):
            with st.spinner(f"Checking financials, daily prices and news for {len(symbols)} stocks…"):
                updated = research.refresh(symbols, insights)
                with ledger.connect() as db:
                    for symbol, data in updated.items():
                        ledger.save(db, "research", symbol, data)
            done(f"Research checked for {len(updated)} stocks. Review dates and missing sources below.")
        st.caption("Screener.in · Yahoo Finance · Google News India. Sends public symbols or "
                   "company names only. Research never changes your trades or rankings.")
    missing = [x for x in symbols if x not in insights]
    if missing:
        st.caption(f"{len(missing)} stocks not loaded yet. Refresh research to populate both pages.")
    warnings = [x for x in symbols if any(v.get("failed") for v in insights.get(x, {}).values())]
    if warnings:
        st.warning("Some sources failed for " + ", ".join(warnings) +
                   ". Last saved values are retained when available. Check individual dates below.")


def research_table(rows, key, height="auto"):
    enriched = research.enrich(rows, insights)
    columns = list(rows[0])
    offset = columns.index("Ticker") + 1
    extra = ["P/E", "ROE %", "RSI 14", "Headline tone"]
    if any(r["Ticker"] in insights for r in rows) and st.checkbox(
            "Show all research columns", key=f"show-research-{key}"):
        extra = list(dict.fromkeys(k for row in enriched for k in row
                                   if k not in columns and k != "Research"))
    columns[offset:offset] = extra
    table(enriched, key, height=height, visible=columns + ["Research"])
    st.caption("Exports include all indicators. Research shows the technical close date or failed "
               "sources. Blank metrics mean unavailable, not zero.")
    st.subheader("Stock research")
    symbol = st.selectbox("Inspect stock", [r["Ticker"] for r in rows], key=f"inspect-{key}")
    data = insights.get(symbol, {})
    f, t, n = (data.get(k, {}) for k in ("fundamentals", "technicals", "news"))
    company = f.get("company") or t.get("company") or symbol
    st.text(company)
    left, right = st.columns(2)
    for col, section, title in ((left, f, "Fundamentals"), (right, t, "Technicals")):
        with col:
            st.markdown(f"**{title}**")
            if section.get("failed"):
                st.warning("Refresh failed. Any displayed data is cached.")
            if section.get("metrics"):
                if section is f:
                    source = "Consolidated" if "/consolidated/" in f["url"] else "Standalone"
                    st.caption(f"{source} · Quarter: {f['quarter'] or '—'} · Balance: {f['balance'] or '—'}")
                else:
                    st.caption(f"Close {t['day']} · {t['sessions']} sessions available (up to one year)")
                values = [{"Indicator": k, "Value": f"{v:,.2f}" if v is not None else "—"}
                          for k, v in section["metrics"].items()]
                st.dataframe(values, hide_index=True, width="stretch", height=320)
                st.caption(f"Checked {section['checked']} IST")
                st.link_button("Financial statements" if section is f else "Price history", section["url"])
            else:
                st.caption("No saved data. Try Refresh research.")
    st.markdown("**News & headline tone**")
    if n.get("failed"):
        st.warning("News refresh failed. Any displayed headlines are cached.")
    if n.get("checked"):
        st.caption(f"{n['tone']} · Checked {n['checked']} IST · Up to six recent headlines in 30 days. "
                   "Simple keyword counts, not article analysis or a buy/sell signal.")
    for index, item in enumerate(n.get("items", [])):
        label = {1: "Positive", 0: "Mixed / neutral", -1: "Negative"}[item["score"]]
        st.caption(f"{item['published']} IST · {item['source']} · {label}")
        st.link_button(item["title"], item["url"], key=f"news-{key}-{symbol}-{index}")
    st.link_button("Search Google News", n.get("url") or research.news_url(company))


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


def refresh_intraday(now):
    quotes = market.intraday(book.holdings)
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = ledger.records(db, "intraday")
        for ticker, quote in quotes.items():
            if quote["asof"] > previous.get(ticker, {}).get("asof", ""):
                ledger.save(db, "intraday", ticker, quote)
    st.session_state.price_check = now
    st.session_state.unavailable = sorted(book.holdings.keys() - quotes.keys())
    return len(quotes)


def refresh_prices():
    # A delayed or unavailable closing file must not block intraday valuation.
    closing_day = day
    messages = []
    with st.spinner("Checking public prices…"):
        try:
            asof, data = market.prices(today)
            write("quote", asof, data)
            closing_day = max(day, asof)
            messages.append(f"NSE close: {closing_day} IST.")
        except Exception as exc:
            st.session_state.close_error = f"NSE close not refreshed; keeping {day}. {exc}"
        now = market.now_ist()
        if (book.holdings and closing_day < today.isoformat()
                and now.weekday() < 5 and now.time() >= time(9, 15)):
            count = refresh_intraday(now)
            messages.append(f"Public intraday quotes: {count}/{len(book.holdings)}.")
    if messages:
        st.session_state.price_status = " ".join(messages)
    st.rerun()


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
            refresh_prices()
        st.caption("Public quotes · No broker API needed. Only ticker symbols are sent to Yahoo Finance.")
        with st.expander("Monthly data", icon=":material/calendar_month:"):
            refresh_panel()
        st.caption("Manual trades only · No orders sent")
    return page


def portfolio_values(auto):
    now = market.now_ist()
    last = st.session_state.get("price_check")
    if (auto and now.weekday() < 5 and time(9, 15) <= now.time() < time(15, 45)
            and day < now.date().isoformat() and (not last or now - last >= timedelta(minutes=4))):
        refresh_intraday(now)
    with ledger.connect() as db:
        quotes = ledger.records(db, "intraday")
    positions = strategy.holdings(book, day, prices, now.date(), quotes)
    invested = sum(p.cost for p in book.holdings.values())
    market_value = sum(ledger.paise(row["Value ₹"]) for row in positions)
    unrealised = market_value - invested
    metrics([("Account value", money(market_value + book.cash)), ("Cash", money(book.cash)),
             ("Unrealised P&L", money(unrealised)), ("Realised P&L", money(book.realised))])
    st.caption(f"Net deposits {money(book.funded)}   ·   Open cost {money(invested)}"
               f"   ·   Charges {money(book.fees)}")
    if positions:
        st.subheader("Holdings")
        st.caption("Public prices may be delayed. Mark shows the source and quote time in IST. "
                   "P&L is measured against your actual average cost, including recorded fees.")
        if day < now.date().isoformat():
            missing = [s for s in st.session_state.get("unavailable", []) if s in book.holdings]
            if missing:
                st.warning("No new public quote for " + ", ".join(missing) +
                           ". Check the saved price or fill shown under Mark.")
            delayed = [r["Ticker"] for r in positions if r["Mark"].startswith("Yahoo") and
                       now - datetime.fromisoformat(quotes[r["Ticker"]]["asof"]) > timedelta(minutes=20)]
            if delayed:
                st.warning("Quotes over 20 minutes old: " + ", ".join(delayed) + ".")
        for ticker in sorted(book.holdings.keys() & month["actions"].keys()):
            st.warning(f"{ticker}: {latest} share multiplier ×{month['actions'][ticker]}. "
                       "Reconcile with the broker if held on the ex-date. No automatic adjustment.")
        if any(r["Mark"].startswith("Fill") for r in positions):
            st.warning("Fill means no usable public price yet. Use Refresh prices or check the NSE ticker.")
        if any(r["Mark"].startswith("Cost estimate") for r in positions):
            st.warning("Imported balances without a recent quote are valued at cost. "
                       "Use Refresh prices before relying on P&L.")
        research_table(positions, "holdings")


def overview():
    st.title("Portfolio")
    with st.container(horizontal=True, vertical_alignment="center"):
        record_button()
        if st.button("Import balances", icon=":material/file_upload:"):
            import_balances()
        auto = bool(book.holdings) and st.toggle(
            "Auto-refresh every 5 minutes", help="Public portfolio quotes only, weekdays "
            "9:15 AM–3:45 PM IST while this page is open. Quotes can be delayed.")
    if book.holdings:
        research_controls(list(book.holdings), "holdings")
    st.fragment(run_every="5m" if auto else None)(portfolio_values)(auto)
    if not book.holdings:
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
    st.caption(f"Every holding is compared with the {latest} selection, including previous months’ buys. "
               "Targets use closing prices or newer fills, not intraday moves. Prior ranks use the same settings.")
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
                   "See Portfolio for intraday prices.")
    cap = strategy.company_cap(settings)
    st.info(f"Company limit: {settings['cap']:g}% of {money(ledger.paise(settings['capital']))} "
            f"= {money(cap)}. CASH means a ranked pick cannot fit as a whole share under the cap "
            "or available allocation. It is not a sell signal.")
    st.caption("HOLD keeps your shares. BUY or ADD increases them. TRIM reduces them. EXIT means "
               "the stock dropped out or its target is now zero. Check the reason before trading.")
    research_controls([r["Ticker"] for r in rows], "actions")
    with st.container(horizontal=True):
        if st.button("Save plan snapshot", disabled=not current, icon=":material/bookmark:"):
            stamp = datetime.now(market.report.IST).isoformat(timespec="microseconds")
            write("plan", stamp, result | {"coverage": month["coverage"],
                                         "rows": research.enrich(rows, insights)})
            done("Saved an immutable plan in History. No fills recorded.")
        record_button()
    research_table(rows, "actions", height=500)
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
             "Shares": e["qty"], "Price, cash or total basis ₹": e["price"]/100,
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
    view = st.segmented_control("View", ["Transactions", "Performance", "Saved plans", "Backtest",
                                         "Entry & holding"],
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
    elif view == "Entry & holding":
        entry_study()


def entry_study():
    import replay
    import timing

    st.subheader("Buy now or wait? · Fixed baskets")
    st.caption("Each month starts a separate basket of up to five stocks per fund category. "
               "No monthly replacements. Results are historical frequencies, not forecasts.")
    st.info("The archive lacks exact publication times. The 11th and 12th assume the picks were "
            "known before that close. For an evening review, use the next close after the 12th review.")
    a, b, c = st.columns(3)
    anchor = a.selectbox("First possible entry", timing.ANCHORS, index=2)
    scope = b.selectbox("Basket", ["All · equal slots", "All · whole shares", *replay.CATEGORIES])
    fee = c.number_input("Trading cost per side %", 0.0, 5.0, float(settings["fee"]), step=0.05)
    choices = replay.months()
    start, end = st.select_slider("Entry months", choices, value=(choices[0], choices[-1]))
    whole = scope == "All · whole shares"
    category = scope if scope in replay.CATEGORIES else "All"
    if whole:
        st.caption(f"Fresh {money(ledger.paise(settings['capital']))} per basket · "
                   f"{settings['cap']:g}% company cap · "
                   f"same-session pooling {'on' if settings['flexible'] else 'off'}. "
                   "Uninvested money earns zero. No trades are recorded.")
    else:
        st.caption("Equal slots use fractional shares to isolate the picks. Vacancies stay in cash. "
                   "Choose All · whole shares to use your budget and company cap.")
    rows = timing.study(timing.ANCHORS.index(anchor), category, fee, settings if whole else None,
                        start, end)
    summary = timing.summarize(rows)
    immediate = [r for r in summary if r["Entry rule"] == "Immediate"]
    st.markdown("#### Buy immediately · 1 to 6 months")
    ref = ("equal parts Nifty 100, Midcap 150 and Smallcap 250" if category == "All" else
           market.INDEX[replay.CATEGORIES.index(category)])
    st.caption(f"Benchmark: {ref}. Positive means strictly above zero after both fees. "
               "Later entries have fewer completed exits. Overlapping baskets are not independent.")
    frame = pd.DataFrame(immediate).drop(columns=["Entry rule", "vs immediate (pp)", "Beat immediate %"])
    table(frame.round(2).to_dict("records"), "fixed-baskets")
    st.markdown("#### Compare entry rules")
    horizon = st.radio("Months from the reference date", [r["Months"] for r in immediate],
                       horizontal=True)
    comparison = [r for r in summary if r["Months"] == horizon]
    best = max(comparison, key=lambda row: row["Mean %"])
    st.write(f"Highest historical mean: **{best['Entry rule']}** ({best['Mean %']:+.2f}%). "
             f"{best['Profitable']} of {best['Baskets']} baskets gained; "
             f"lowest return: {best['Worst %']:+.2f}%.")
    st.caption("Same picks, reference dates and exits. Waiting leaves less time invested. "
               "The difference is in percentage points (pp); Beat immediate counts strictly better baskets.")
    columns = ["Entry rule", "Positive %", "Mean %", "vs immediate (pp)", "Beat immediate %",
               "Median %", "Worst %", "Beat benchmark %", "Beat Nifty 50 %", "Avg stocks"]
    table(pd.DataFrame(comparison)[columns].round(2).to_dict("records"), "entry-comparison")
    with st.expander("How entries and exits work"):
        st.markdown("""
- **Immediate** buys at the reference close. **Wait 5 sessions** buys five trading sessions later.
- **2% pullback** waits for a close at least 2% below the reference. **Above 20-day average**
  needs a close above its 20-session mean. **5-day breakout** needs a close above the previous five closes.
- Each stock is checked separately, from the reference through session 8. Buy at the **next**
  close after a signal, or at session 10 if none occurs. No future close is used to trigger a trade.
- Exit on the corresponding monthly reference date, moving holidays forward. Entry-month filters
  do not truncate later exits. History ends in December 2026. No dividends, taxes or separate
  slippage; corporate actions are approximate. See `data/README.md` for sources and limitations.
""")
    with st.expander("All horizons and individual baskets · CSV / Excel"):
        table(pd.DataFrame(summary).round(3).to_dict("records"), "timing-summary", height=300)
        table(pd.DataFrame(rows).round(4).to_dict("records"), "timing-baskets", height=320)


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
                "[NSE](https://www.nseindia.com/all-reports) · [Yahoo Finance](https://finance.yahoo.com/) · "
                "[Fund Tracker India](https://fundtrackerindia.com/categories) · "
                "[Tapetide](https://tapetide.com/insight/reports/bonus-shares-stock-splits/2026)")


page = sidebar()
if "price_status" in st.session_state:
    st.info(st.session_state.pop("price_status"))
if "close_error" in st.session_state:
    st.warning(st.session_state.pop("close_error"))
if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))
{"Portfolio": overview, "Monthly actions": actions, "Fund activity": activity,
 "History & backtest": history, "Settings": preferences}[page]()
