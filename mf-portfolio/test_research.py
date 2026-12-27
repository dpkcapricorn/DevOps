import unittest
from datetime import datetime
from unittest.mock import patch

import market
import research


class ResearchTests(unittest.TestCase):
    def test_ratios_and_comparable_quarters(self):
        data = research.fundamentals("""
        <h1>Example Ltd</h1>
        <ul id="top-ratios">
        <li><span class="name">Current Price</span><span class="number">1,234</span></li>
        <li><span class="name">Book Value</span><span class="number">100</span></li>
        <li><span class="name">Stock P/E</span><span class="number"></span></li>
        <li><span class="name">ROE</span><span class="number">-2.5</span></li></ul>
        <section id="quarters"><table>
        <tr><th></th><th>Sep 2025</th><th>Jun 2026</th><th>Sep 2026</th></tr>
        <tr><td>Sales +</td><td>80</td><td>20</td><td>100</td></tr>
        <tr><td>Net Profit +</td><td>-8</td><td>2</td><td>10</td></tr>
        </table></section>
        <section id="balance-sheet"><table>
        <tr><th></th><th>Sep 2026</th></tr>
        <tr><td>Borrowings +</td><td>100</td></tr>
        <tr><td>Equity Capital</td><td>25</td></tr>
        <tr><td>Reserves</td><td>175</td></tr></table></section>""")
        metrics = data["metrics"]
        self.assertEqual(metrics["P/B"], 12.34)
        self.assertEqual(metrics["Debt/equity"], 0.5)
        self.assertEqual(metrics["ROE %"], -2.5)
        self.assertEqual(metrics["Sales YoY %"], 25)
        self.assertIsNone(metrics["Profit YoY %"])
        self.assertIsNone(metrics["P/E"])
        self.assertEqual(data["quarter"], "Sep 2026")

    def test_trend_flat_and_short_price_series(self):
        up = research.indicators(list(range(1, 201)))
        self.assertEqual((up["RSI 14"], up["MACD"], up["MACD signal"]), (100, 7, 7))
        self.assertEqual(up["SMA 200 ₹"], 100.5)
        self.assertEqual(research.indicators([10]*20)["RSI 14"], 50)
        short = research.indicators(list(range(19, 0, -1)))
        self.assertEqual(short["RSI 14"], 0)
        self.assertIsNone(short["SMA 20 ₹"])
        self.assertNotIn("MACD", short)

    @patch("research.market.now_ist")
    @patch("research._get")
    def test_daily_prices_exclude_incomplete_session_and_wrong_symbol(self, get, clock):
        now = datetime(2026, 5, 8, 13, 0, tzinfo=market.report.IST)
        clock.return_value = now
        quote = {"meta": {"currency": "INR", "symbol": "ABC.NS"},
                 "timestamp": [now.timestamp() - 86400, now.timestamp()],
                 "indicators": {"quote": [{"close": [110, 150], "volume": [10, 20]}]}}
        get.return_value.json.return_value = {"chart": {"result": [quote]}}
        result = research._technicals("ABC")
        self.assertEqual((result["day"], result["metrics"]["Close ₹"]), ("2026-05-07", 110))
        with self.assertRaises(ValueError):
            research._technicals("XYZ")

    def test_news_deduplicated_recent_and_company_specific(self):
        now = datetime(2026, 5, 8, 15, 0, tzinfo=market.report.IST)
        def item(title, date="08 May 2026", link="https://news.google.com/rss/articles/a"):
            return (f"<item><title>{title} - Daily</title><link>{link}</link><source>Daily</source>"
                    f"<pubDate>{date} 06:00:00 GMT</pubDate></item>")
        xml = ("<rss><channel>" + item("ABC wins contract")*2 + item("Other falls")
               + item("ABC falls", "20 Jan 2026") + item("ABC declines", "09 May 2026")
               + item("ABC loss", link="https://example.com/") + item("ABC Share Price Today")
               + item("ABC profits gain but sales fall") + "</channel></rss>")
        news = research.headlines(xml, now, "Example", "ABC")
        self.assertEqual(news["tone"], "Positive")
        self.assertEqual(len(news["items"]), 2)
        self.assertEqual(news["items"][0]["published"], "2026-05-08 11:30")
        self.assertEqual(research.headlines(xml, now, "XYZ", "XYZ")["tone"], "No headlines")

    @patch("research._get", side_effect=TimeoutError)
    def test_failure_retains_cache_and_never_changes_positions(self, get):
        previous = {"ABC": {"fundamentals": {"checked": "earlier", "metrics": {"P/E": 20}}}}
        refreshed = research.refresh(["ABC", "ABC"], previous)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(refreshed["ABC"]["fundamentals"]["checked"], "earlier")
        self.assertTrue(refreshed["ABC"]["news"]["failed"])
        original = [{"Ticker": "ABC", "Action": "HOLD", "Target": 5}]
        row, = research.enrich(original, refreshed)
        self.assertEqual((row["P/E"], row["Headline tone"], row["Action"]), (20, "Unavailable", "HOLD"))
        self.assertNotIn("P/E", original[0])
