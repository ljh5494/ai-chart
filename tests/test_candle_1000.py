"""처음 봉 1,000개 — 서버 상한·거래소별 이어 받기·Yahoo 구간·화면 요청 개수.

    python3 -m pytest tests/test_candle_1000.py -q

네트워크는 부르지 않는다. 거래소 응답(`_ex_json`)·Yahoo 차트를 테스트 안에서 갈아 끼운다.

2026-12-17 이종혁 님 요청("응 처음부터 더 길게 뜨면 좋겠어") — 15분봉 기준 초기 캔들을
300봉에서 1,000봉으로 늘린다. 첫 화면(최근 90봉)은 그대로 두고, 축소·왼쪽 스크롤하면
추가 요청 없이 과거 봉이 나오게 한다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="candle-1000-"))
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
A = importlib.import_module("app")

INDEX = os.path.join(ROOT, "index.html")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


def okx_chunk(start_ms, n, step_ms=900_000):
    """OKX 응답 모양(최신 봉이 앞): [ts, o, h, l, c, vol, ...] 문자열."""
    return [[str(start_ms - i * step_ms), "1.0", "2.0", "0.5", "1.5", "10", "0", "0", "1"]
            for i in range(n)]


def klines(n, end_ms, step_s=900):
    """바이낸스 klines 모양(오름차순)."""
    return [[end_ms - (n - 1 - i) * step_s * 1000, "1.0", "2.0", "0.5", "1.5", "10",
             end_ms, "0", 0, "0", "0", "0"] for i in range(n)]


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts))


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="candle-1000-cache-")
        self.orig = {
            "CACHE_DIR": A.CACHE_DIR,
            "ex_json": A._ex_json,
            "yf_chart": A._yf_chart,
            "okx_get": A._get,
        }
        A.CACHE_DIR = self.tmp

    def tearDown(self):
        A.CACHE_DIR = self.orig["CACHE_DIR"]
        A._ex_json = self.orig["ex_json"]
        A._yf_chart = self.orig["yf_chart"]
        A._get = self.orig["okx_get"]
        shutil.rmtree(self.tmp, ignore_errors=True)


class ServerCapTest(unittest.TestCase):
    """`/api/candles` 의 count 상한이 1,000봉 이상으로 열렸는지."""

    def setUp(self):
        self.client = A.app.test_client()
        self.calls = []
        self.orig = {"candles": A.fetch_candles_ex, "index": A.market_index_ex,
                     "stock": A.fetch_stock_candles}

    def tearDown(self):
        A.fetch_candles_ex = self.orig["candles"]
        A.market_index_ex = self.orig["index"]
        A.fetch_stock_candles = self.orig["stock"]

    def test_route_passes_1000_through(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append(count)
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        res = self.client.get("/api/candles?market=BTCUSDT&tf=15m&count=1000")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.calls, [1000])

    def test_absurd_count_is_clamped_to_the_cap(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append(count)
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        self.client.get("/api/candles?market=BTCUSDT&tf=15m&count=99999")
        self.assertEqual(self.calls, [A.CANDLE_COUNT_MAX])
        self.assertGreaterEqual(A.CANDLE_COUNT_MAX, 1000)

    def test_default_count_is_unchanged(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append(count)
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        self.client.get("/api/candles?market=BTCUSDT&tf=15m")
        self.assertEqual(self.calls, [300])

    def test_two_bar_tick_stays_small(self):
        """실시간 갱신(2봉)은 그대로 가볍게 — 상한을 키워도 요청이 무거워지지 않는다."""
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append(count)
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        self.client.get("/api/candles?market=BTCUSDT&tf=15m&count=2")
        self.assertEqual(self.calls, [2])

    def test_old_bar_requests_still_work(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append((count, to_sec))
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        self.client.get("/api/candles?market=BTCUSDT&tf=15m&count=300&to=1704067200000")
        self.assertEqual(self.calls, [(300, 1704067200)])


class OkxPagingTest(_Base):
    """OKX 는 한 번에 300봉(history 100봉) — 1,000봉이면 과거로 이어 받아야 한다."""

    def test_1000_candles_are_paged_from_okx(self):
        now_ms = int(time.time() * 1000) // 900_000 * 900_000
        asked = []

        def fake_get(path, params=None, timeout=None, host=None):
            asked.append((path, dict(params or {})))
            if path == "/api/v5/market/candles":
                return okx_chunk(now_ms, 300)
            after = int((params or {})["after"])
            return okx_chunk(after - 900_000, 100)

        A._get = fake_get
        rows = A._okx_candles("BTCUSDT", "15m", 1000)
        self.assertEqual(len(rows), 1000)
        self.assertEqual(asked[0][0], "/api/v5/market/candles")
        # 300 + 100×7 = 1,000 — 최근 봉부터 과거로 이어 받는다
        self.assertEqual(sum(1 for p, _ in asked if p == "/api/v5/market/history-candles"), 7)
        self.assertEqual([r[0] for r in rows], sorted(r[0] for r in rows))     # 오름차순
        self.assertEqual(len(set(r[0] for r in rows)), 1000)                   # 겹침 없음

    def test_small_request_is_a_single_call(self):
        now_ms = int(time.time() * 1000) // 900_000 * 900_000
        asked = []
        A._get = lambda path, params=None, timeout=None, host=None: (
            asked.append(path) or okx_chunk(now_ms, int((params or {}).get("limit"))))
        rows = A._okx_candles("BTCUSDT", "15m", 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(asked, ["/api/v5/market/candles"])

    def test_okx_failure_on_first_page_still_raises_for_fallback(self):
        def boom(*a, **kw):
            raise RuntimeError("HTTP 500")
        A._get = boom
        with self.assertRaises(Exception):
            A._okx_candles("BTCUSDT", "15m", 1000)


class UpbitPagingTest(_Base):
    """업비트·빗썸은 한 쪽 200봉 — 1,000봉이면 다섯 번을 이어 받는다."""

    def test_1000_candles_are_paged_from_upbit(self):
        base = int(time.time()) // 900 * 900
        pages = []

        def fake_json(url, params=None, timeout=None, **kw):
            n = int((params or {}).get("count") or 200)
            cursor = (params or {}).get("to")
            # 가상의 페이지: to 가 있으면 그 시각 '이전'부터(업비트와 같다)
            end = int(time.mktime(time.strptime(cursor, "%Y-%m-%dT%H:%M:%S")) - time.timezone) - 900 if cursor else base
            pages.append(n)
            out = []
            for i in range(n):
                ts = end - i * 900
                out.append({"candle_date_time_utc": iso(ts), "opening_price": 1.0,
                            "high_price": 2.0, "low_price": 0.5, "trade_price": 1.5,
                            "candle_acc_trade_volume": 10.0})
            return out

        A._ex_json = fake_json
        rows = A._krw_candles(A.UPBIT_HOST, "KRW-BTC", "15m", 1000)
        self.assertEqual(len(rows), 1000)
        self.assertEqual(pages, [200] * 5)
        self.assertEqual(len(set(r[0] for r in rows)), 1000)


class BinancePagingTest(_Base):
    def test_1000_candles_come_in_one_request(self):
        asked = []

        def fake_klines(native, interval, limit, end_ms=None):
            asked.append(limit)
            return klines(min(limit, 1000), end_ms or int(time.time() * 1000))

        orig = A._bn_klines
        A._bn_klines = fake_klines
        try:
            rows = A._bn_candles("BTCUSDT", "15m", 1000)
        finally:
            A._bn_klines = orig
        self.assertEqual(len(rows), 1000)
        self.assertEqual(asked, [1000])


class StockRangeTest(_Base):
    """Yahoo 주식 15m — 처음 받는 범위가 300봉(약 10일)에 묶이지 않고 1,000봉을 담아야 한다."""

    def test_15m_initial_load_widens_the_yahoo_window(self):
        base = int(time.time()) // 900 * 900
        calls = []

        def fake_chart(market, interval, rng=None, period1=None, period2=None, timeout=None):
            calls.append({"rng": rng, "p1": period1, "p2": period2})
            # 요청 구간 안의 15분봉(장중만 있는 셈으로 하루 26개만 채운다)
            start = int(period1) if period1 else int(period2) - 10 * 86400
            end = int(period2) if period2 else base
            stamps, t = [], start
            while t < end:
                stamps.append(t)
                t += 900
                if len(stamps) >= 1400:
                    break
            n = len(stamps)
            return {"timestamp": stamps,
                    "indicators": {"quote": [{"open": [1.0] * n, "high": [2.0] * n,
                                             "low": [0.5] * n, "close": [1.5] * n,
                                             "volume": [10.0] * n}]}}

        A._yf_chart = fake_chart
        rows = A.fetch_stock_candles("NVDA", "15m", 1000)
        self.assertGreaterEqual(len(rows), 1000)
        self.assertTrue(calls[0]["p1"], "1,000봉이면 range 대신 period1~period2 로 넓게 받아야 한다")
        span_days = (calls[0]["p2"] - calls[0]["p1"]) / 86400.0
        self.assertGreater(span_days, 30, "15m 1,000봉은 30일보다 긴 구간이 필요하다")
        self.assertLessEqual(span_days, 60, "Yahoo 15m 보관 한도(약 60일)를 넘으면 안 된다")

    def test_small_request_still_uses_the_small_default_range(self):
        calls = []

        def fake_chart(market, interval, rng=None, period1=None, period2=None, timeout=None):
            calls.append({"rng": rng, "p1": period1})
            n = 100
            return {"timestamp": list(range(n)),
                    "indicators": {"quote": [{"open": [1.0] * n, "high": [2.0] * n,
                                             "low": [0.5] * n, "close": [1.5] * n,
                                             "volume": [10.0] * n}]}}

        A._yf_chart = fake_chart
        A.fetch_stock_candles("NVDA", "15m", 100)
        self.assertEqual(calls[0], {"rng": "10d", "p1": None})

    def test_crypto_count_cap_applies_to_stock_too(self):
        self.assertGreaterEqual(A.CANDLE_COUNT_MAX, 1000)


class FrontendTest(unittest.TestCase):
    """화면이 처음에 1,000봉을 청하고, 첫 화면 줌은 그대로 두는지."""

    def setUp(self):
        self.html = read(INDEX)

    def test_load_bars_is_1000(self):
        self.assertIn("var LOAD_BARS = 1000;", self.html)

    def test_main_and_split_initial_load_ask_for_1000(self):
        """2026-12-21 2단계 고속 로딩 — 첫 요청은 FAST_BARS(300봉 · 콜드 0.27~0.36초), 1,000봉(LOAD_BARS)은 뒤에서 합친다."""
        def body(fn):
            i = self.html.index("function " + fn)
            j = self.html.index("\n  function ", i + 10)
            return self.html[i:j]

        self.assertIn("var FAST_BARS = 300;", self.html)
        self.assertIn("candlesShared(mkt, tf, FAST_BARS)", body("loadSeries"))
        self.assertIn("fullSeriesFill(mkt, tf, gen)", body("loadSeries"))
        self.assertIn("candlesShared(mkt, tf, LOAD_BARS)", body("fullSeriesFill"))
        self.assertIn("mergeOlderActive(rows)", body("fullSeriesFill"))
        self.assertIn("candlesShared(mkt, tf, FAST_BARS)", body("paneLoad"))
        self.assertIn("paneFullFill(p, reqId, mkt, tf)", body("paneLoad"))
        self.assertIn("candlesShared(mkt, tf, LOAD_BARS)", body("paneFullFill"))
        self.assertIn("candlesShared(mkt, tf, 2)", body("tickCandles"))

    def test_older_scroll_loading_keeps_small_pages(self):
        i = self.html.index("function loadOlder")
        j = self.html.index("\n  function ", i + 10)
        self.assertIn("candlesApi(mkt, tf, 300, oldest)", self.html[i:j])

    def test_first_screen_zoom_is_still_90_bars(self):
        self.assertIn("n - 90", self.html)
        self.assertNotIn("n - 1000", self.html)


if __name__ == "__main__":
    unittest.main()
