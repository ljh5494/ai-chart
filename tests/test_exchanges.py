"""6개 거래소(OKX·Binance·Upbit·Bithumb·Bitget·Coinbase) 연동 테스트.

    python3 -m unittest discover -s tests -v

네트워크는 부르지 않는다. 거래소 응답은 테스트 안에서 갈아 끼운다(`app._ex_json`).
"""
import importlib
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="exchanges-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")


class SymbolTest(unittest.TestCase):
    def test_prefix_is_parsed_and_okx_is_default(self):
        self.assertEqual(A.split_symbol("BTCUSDT"), ("okx", "BTCUSDT"))
        self.assertEqual(A.split_symbol("OKX:BTCUSDT"), ("okx", "BTCUSDT"))
        self.assertEqual(A.split_symbol("BINANCE:BTCUSDT"), ("binance", "BTCUSDT"))
        self.assertEqual(A.split_symbol("UPBIT:KRW-BTC"), ("upbit", "KRW-BTC"))
        self.assertEqual(A.split_symbol("BITHUMB:BTC_KRW"), ("bithumb", "BTC_KRW"))
        self.assertEqual(A.split_symbol("BITGET:ETHUSDC"), ("bitget", "ETHUSDC"))
        self.assertEqual(A.split_symbol("COINBASE:BTC-USD"), ("coinbase", "BTC-USD"))
        self.assertEqual(A.split_symbol("upbit:krw-eth"), ("upbit", "KRW-ETH"))

    def test_bithumb_v2_market_code_is_normalized_to_v1(self):
        self.assertEqual(A.split_symbol("BITHUMB:KRW-BTC"), ("bithumb", "BTC_KRW"))

    def test_unknown_prefix_falls_back_to_okx(self):
        self.assertEqual(A.split_symbol("FOO:BTCUSDT"), ("okx", "FOO:BTCUSDT"))

    def test_symbol_of_keeps_okx_unprefixed(self):
        self.assertEqual(A.symbol_of("okx", "BTCUSDT"), "BTCUSDT")
        self.assertEqual(A.symbol_of("upbit", "KRW-BTC"), "UPBIT:KRW-BTC")
        self.assertEqual(A.symbol_of("coinbase", "BTC-USD"), "COINBASE:BTC-USD")

    def test_base_and_quote(self):
        cases = {
            "BTCUSDT": ("BTC", "USDT"),
            "ETHUSDC": ("ETH", "USDC"),
            "UPBIT:KRW-BTC": ("BTC", "KRW"),
            "BITHUMB:BTC_KRW": ("BTC", "KRW"),
            "BITHUMB:KRW-ETH": ("ETH", "KRW"),
            "COINBASE:BTC-USD": ("BTC", "USD"),
            "BITGET:SOLBULLUSDT": ("SOLBULL", "USDT"),
        }
        for market, (base, quote) in cases.items():
            self.assertEqual(A.base_of(market), base, market)
            self.assertEqual(A.quote_of(market), quote, market)

    def test_every_exchange_symbol_is_crypto(self):
        for market in ("BTCUSDT", "OKX:BTCUSDT", "BINANCE:BTCUSDT", "UPBIT:KRW-BTC",
                       "BITHUMB:BTC_KRW", "BITGET:BTCUSDT", "COINBASE:BTC-USD"):
            self.assertEqual(A.kind_of(market), "crypto", market)
            self.assertTrue(A.is_crypto(market), market)
            self.assertTrue(A.crypto_ok(market), market)

    def test_native_code_shape_is_checked(self):
        self.assertTrue(A.crypto_ok("UPBIT:KRW-BTC"))
        self.assertFalse(A.crypto_ok("UPBIT:BTCUSDT"))
        self.assertFalse(A.crypto_ok("COINBASE:BTCUSDT"))
        self.assertFalse(A.crypto_ok("BITHUMB:BTC-USDT"))
        self.assertFalse(A.crypto_ok("BINANCE:BTC"))

    def test_stocks_are_still_stocks(self):
        self.assertEqual(A.kind_of("NVDA"), "us")
        self.assertEqual(A.kind_of("005930.KS"), "kr")
        self.assertFalse(A.is_crypto("NVDA"))
        self.assertEqual(A.name_of("UPBIT:KRW-BTC"), "비트코인")
        self.assertEqual(A.unit_of("BINANCE:BTCUSDT"), "USDT")
        self.assertEqual(A.unit_of("UPBIT:KRW-BTC"), "원")
        self.assertEqual(A.unit_of("COINBASE:BTC-USD"), "달러")

    def test_exchange_meta_lists_six_in_order(self):
        meta = A.exchange_meta()
        self.assertEqual([m["id"] for m in meta], list(A.EXCHANGE_IDS))
        self.assertEqual(meta[2]["name"], "Upbit")
        self.assertEqual(meta[5]["ccy"], "USD")


class RowTest(unittest.TestCase):
    def test_rows_are_sorted_deduped_and_cut_at_to(self):
        rows = [[300, 3, 4, 2, 3.5, 10], [100, 1, 2, 0.5, 1.5, 5],
                [300, 3.1, 4.1, 2.1, 3.9, 11], [200, 2, 3, 1.5, 2.5, 7]]
        out = A._finish_rows(rows)
        self.assertEqual([r[0] for r in out], [100, 200, 300])
        self.assertEqual(out[-1][4], 3.9)
        self.assertEqual([r[0] for r in A._finish_rows(rows, 300)], [100, 200])

    def test_leveraged_tokens_are_dropped_but_real_coins_kept(self):
        keep = A._without_leverage(["BTC", "BTCUP", "ETH", "ETHBULL", "XRPBEAR", "JUP", "SUPER", "BULL"])
        self.assertNotIn("BTCUP", keep)
        self.assertNotIn("ETHBULL", keep)
        self.assertNotIn("XRPBEAR", keep)
        self.assertNotIn("BULL", keep)
        self.assertIn("JUP", keep)      # 뒤의 'UP' 은 이름의 일부일 뿐이다
        self.assertIn("SUPER", keep)
        self.assertIn("BTC", keep)


def _fake_json(routes):
    """URL 조각 -> 응답. 어느 것도 맞지 않으면 실패(네트워크를 타지 않게)."""
    calls = []

    def fake(url, params=None, timeout=None, headers=None):
        calls.append((url, dict(params or {})))
        for frag, body in routes.items():
            if frag in url:
                return body(params or {}) if callable(body) else body
        raise AssertionError("unexpected url: " + url)

    return fake, calls


class BinanceTest(unittest.TestCase):
    def setUp(self):
        self.orig = A._ex_json
        self.tmp = tempfile.mkdtemp(prefix="excase-")
        self.orig_cache = A.CACHE_DIR
        self.orig_ban = A._BN_BAN_UNTIL
        A._BN_BAN_UNTIL = 0.0          # 418 테스트가 남긴 '차단 중' 상태를 물려받지 않는다
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        os.makedirs(A.CACHE_DIR, exist_ok=True)

    def tearDown(self):
        A._ex_json = self.orig
        A.CACHE_DIR = self.orig_cache
        A._BN_BAN_UNTIL = self.orig_ban
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_klines_are_normalized_to_ohlcv(self):
        pages = []

        def klines(params):
            pages.append(params)
            # 바이낸스는 [시각, 시, 고, 저, 종, 거래량, ...] 오름차순
            return [[1704070800000, "3", "4", "2", "3.5", "11", 0],
                    [1704074400000, "3.5", "4.5", "3", "4", "12", 0]]

        A._ex_json, _calls = _fake_json({"/api/v3/klines": klines})
        rows = A._bn_candles("BTCUSDT", "1h", 300)
        self.assertEqual([r[0] for r in rows], [1704070800, 1704074400])
        self.assertEqual(rows[0][1:5], [3.0, 4.0, 2.0, 3.5])
        self.assertEqual(rows[-1][4], 4.0)
        self.assertEqual(pages[0]["symbol"], "BTCUSDT")
        self.assertEqual(pages[0]["interval"], "1h")
        self.assertNotIn("endTime", pages[0])

    def test_last_candles_are_served_when_binance_blocks_the_ip(self):
        # 418(과도한 요청 가중치)로 막히면 차트를 비우지 않고 마지막 성공 봉을 쓴다.
        A._STALE_CANDLES.clear()
        good = [[1704070800000, "3", "4", "2", "3.5", "11", 0]]
        A._ex_json, _calls = _fake_json({"/api/v3/klines": good})
        first = A._bn_candles("ETHUSDT", "1h", 300)
        self.assertEqual(len(first), 1)

        def boom(url, params=None, timeout=None, headers=None):
            raise RuntimeError("418 I'm a teapot")

        A._ex_json = boom
        again = A._bn_candles("ETHUSDT", "1h", 300)
        self.assertEqual([r[0] for r in again], [1704070800])
        self.assertIn(("binance", "ETHUSDT", "1h"), A._STALE_CANDLES)

    def test_klines_ask_for_history_before_to(self):
        seen = []

        def klines(params):
            seen.append(params)
            return [[1704067200000, "1", "2", "0.5", "1.5", "5", 0]]

        A._ex_json, _calls = _fake_json({"/api/v3/klines": klines})
        A._bn_candles("BTCUSDT", "1h", 300, 1704070800)
        self.assertEqual(seen[0]["endTime"], "1704070799999")    # `to` 바로 앞까지
        self.assertEqual(seen[0]["limit"], "300")

    def test_quotes_use_24h_open(self):
        tick = [{"symbol": "BTCUSDT", "lastPrice": "110", "openPrice": "100",
                 "highPrice": "120", "lowPrice": "90", "quoteVolume": "5000"},
                {"symbol": "ETHBTC", "lastPrice": "0.05", "openPrice": "0.04",
                 "highPrice": "0.06", "lowPrice": "0.03", "quoteVolume": "10"}]
        A._ex_json, _calls = _fake_json({"/api/v3/ticker/24hr": tick})
        rows = {r["m"]: r for r in A._qt_binance()}
        self.assertEqual(list(rows), ["BINANCE:BTCUSDT"])      # BTC 결제 마켓은 뺀다
        self.assertAlmostEqual(rows["BINANCE:BTCUSDT"]["r"], 0.1, places=6)
        self.assertEqual(rows["BINANCE:BTCUSDT"]["v"], 5000.0)

    def test_market_list_drops_leveraged_tokens(self):
        tick = [{"symbol": s + "USDT", "lastPrice": "1", "openPrice": "1",
                 "highPrice": "1", "lowPrice": "1", "quoteVolume": "1"}
                for s in ("BTC", "BTCUP", "JUP", "ETH")]
        A._ex_json, _calls = _fake_json({"/api/v3/ticker/24hr": tick})
        markets = [r["m"] for r in A._mk_binance()]
        self.assertIn("BINANCE:BTCUSDT", markets)
        self.assertIn("BINANCE:JUPUSDT", markets)
        self.assertNotIn("BINANCE:BTCUPUSDT", markets)


class KrwExchangeTest(unittest.TestCase):
    """업비트·빗썸 — 같은 모양의 캔들 응답, `to` 해석만 다르다."""

    def setUp(self):
        self.orig = A._ex_json
        self.tmp = tempfile.mkdtemp(prefix="excase-")
        self.orig_cache = A.CACHE_DIR
        self.orig_ban = A._BN_BAN_UNTIL
        A._BN_BAN_UNTIL = 0.0          # 418 테스트가 남긴 '차단 중' 상태를 물려받지 않는다
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        os.makedirs(A.CACHE_DIR, exist_ok=True)

    def tearDown(self):
        A._ex_json = self.orig
        A.CACHE_DIR = self.orig_cache
        A._BN_BAN_UNTIL = self.orig_ban
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _candle(utc):
        return {"market": "KRW-BTC", "candle_date_time_utc": utc,
                "opening_price": 100, "high_price": 110, "low_price": 90,
                "trade_price": 105, "candle_acc_trade_volume": 3}

    @staticmethod
    def _page_before(end_utc, n):
        """end_utc 바로 앞 n시간의 봉(최신이 먼저 — 실제 응답과 같은 순서)."""
        from datetime import datetime, timedelta, timezone
        t0 = datetime.strptime(end_utc, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        return [{"market": "KRW-BTC", "candle_date_time_utc":
                 (t0 - timedelta(hours=i + 1)).strftime("%Y-%m-%dT%H:%M:%S"),
                 "opening_price": 100, "high_price": 110, "low_price": 90,
                 "trade_price": 105, "candle_acc_trade_volume": 3} for i in range(n)]

    def test_upbit_candles_use_utc_to(self):
        seen = []

        def candles(params):
            seen.append(params)
            if "to" in params:
                return self._page_before(params["to"], 100)
            return self._page_before("2026-12-14T00:00:00", 200)   # 한 쪽에 200봉까지

        A._ex_json, _calls = _fake_json({"/v1/candles/minutes/60": candles})
        rows = A._krw_candles(A.UPBIT_HOST, "KRW-BTC", "1h", 300)
        self.assertEqual(len(rows), 300)
        self.assertEqual(rows[0][1], 100)     # 시가
        self.assertEqual(rows[0][4], 105)     # 종가
        self.assertEqual(rows[0][5], 3)       # 거래량
        # 업비트는 보낸 `to` 를 UTC 로 읽는다 — 첫 쪽의 가장 오래된 봉 시각 그대로
        self.assertEqual(seen[0]["count"], 200)
        self.assertEqual(seen[1]["to"], "2026-12-05T16:00:00")   # 첫 쪽에서 가장 오래된 봉

    def test_bithumb_candles_send_kst_to(self):
        seen = []

        def candles(params):
            seen.append(params)
            if "to" in params:
                return self._page_before("2026-12-06T01:00:00", 100)   # KST 로 보낸 `to` 앞 100봉
            return self._page_before("2026-12-14T00:00:00", 200)

        A._ex_json, _calls = _fake_json({"/v1/candles/minutes/60": candles})
        A.fetch_candles_ex("BITHUMB:BTC_KRW", "1h", 300)
        self.assertEqual(seen[0]["market"], "KRW-BTC")     # v2 엔드포인트 표기로 보낸다
        # 빗썸은 `to` 를 KST 로 읽는다 — 같은 자리를 가리키려면 9시간을 더해 보낸다
        self.assertEqual(seen[1]["to"], "2026-12-06T01:00:00")

    def test_upbit_quotes_use_day_open(self):
        A._ex_json, _calls = _fake_json({"/v1/ticker/all": [
            {"market": "KRW-BTC", "trade_price": 110, "opening_price": 100,
             "high_price": 120, "low_price": 90, "acc_trade_price_24h": 1234},
            {"market": "BTC-ETH", "trade_price": 1, "opening_price": 1,
             "high_price": 1, "low_price": 1, "acc_trade_price_24h": 1}]})
        rows = A._qt_upbit()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["m"], "UPBIT:KRW-BTC")
        self.assertAlmostEqual(rows[0]["r"], 0.1, places=6)
        self.assertEqual(rows[0]["v"], 1234.0)

    def test_bithumb_quotes_skip_the_date_key(self):
        A._ex_json, _calls = _fake_json({"/public/ticker/ALL_KRW": {"data": {
            "date": "1797318000000",
            "BTC": {"closing_price": "110", "opening_price": "100", "max_price": "120",
                    "min_price": "90", "acc_trade_value_24H": "987654"},
            "NOPE": {"closing_price": "0"},
        }}})
        rows = A._qt_bithumb()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["m"], "BITHUMB:BTC_KRW")
        self.assertAlmostEqual(rows[0]["r"], 0.1, places=6)


class BitgetTest(unittest.TestCase):
    def setUp(self):
        self.orig = A._ex_json
        self.tmp = tempfile.mkdtemp(prefix="excase-")
        self.orig_cache = A.CACHE_DIR
        self.orig_ban = A._BN_BAN_UNTIL
        A._BN_BAN_UNTIL = 0.0          # 418 테스트가 남긴 '차단 중' 상태를 물려받지 않는다
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        os.makedirs(A.CACHE_DIR, exist_ok=True)

    def tearDown(self):
        A._ex_json = self.orig
        A.CACHE_DIR = self.orig_cache
        A._BN_BAN_UNTIL = self.orig_ban
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_candles_are_mapped_and_history_is_paged(self):
        # 비트겟은 한 번에 200봉까지만 주므로 300봉을 부르면 history-candles 로 한 쪽 더 받는다.
        seen = []

        def route(params):
            seen.append(params)
            if "endTime" in params:
                return {"code": "00000", "data": [["1704067200000", "1", "2", "0.5", "1.5", "7", "7"]]}
            return {"code": "00000", "data": [
                [str(1704070800000 + i * 3600000), "2", "3", "1", "2.5", "8", "8"]
                for i in range(200)]}

        A._ex_json, _calls = _fake_json({"history-candles": route, "/market/candles": route})
        rows = A._bg_candles("BTCUSDT", "1h", 300)
        self.assertEqual(len(rows), 201)
        self.assertEqual(rows[0][0], 1704067200)          # 가장 오래된 봉이 맨 앞
        self.assertEqual(rows[0][5], 7.0)                 # 기본 거래량(6번째 칸)
        self.assertEqual(seen[0]["limit"], "200")
        self.assertEqual(seen[1]["endTime"], "1704070799999")   # 이어지는 봉 바로 앞부터

    def test_quotes_use_utc_open(self):
        A._ex_json, _calls = _fake_json({"/market/tickers": {"code": "00000", "data": [
            {"symbol": "BTCUSDT", "lastPr": "110", "openUtc": "100", "high24h": "120",
             "low24h": "90", "quoteVolume": "5555"},
            {"symbol": "ETHBTC", "lastPr": "1", "openUtc": "1", "high24h": "1",
             "low24h": "1", "quoteVolume": "1"}]}})
        rows = {r["m"]: r for r in A._qt_bitget()}
        self.assertEqual(list(rows), ["BITGET:BTCUSDT"])
        self.assertAlmostEqual(rows["BITGET:BTCUSDT"]["r"], 0.1, places=6)


class CoinbaseTest(unittest.TestCase):
    def setUp(self):
        self.orig = A._ex_json
        self.tmp = tempfile.mkdtemp(prefix="excase-")
        self.orig_cache = A.CACHE_DIR
        self.orig_ban = A._BN_BAN_UNTIL
        A._BN_BAN_UNTIL = 0.0          # 418 테스트가 남긴 '차단 중' 상태를 물려받지 않는다
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        os.makedirs(A.CACHE_DIR, exist_ok=True)

    def tearDown(self):
        A._ex_json = self.orig
        A.CACHE_DIR = self.orig_cache
        A._BN_BAN_UNTIL = self.orig_ban
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_candles_are_reordered_to_ohlc(self):
        # 코인베이스는 [시각, 저가, 고가, 시가, 종가, 거래량]
        A._ex_json, _calls = _fake_json({"/candles": [
            [1704070800, 2, 4, 3, 3.5, 11],
            [1704067200, 1, 3, 2, 2.5, 10]]})
        rows = A._cb_candles("BTC-USD", "1h", 2)
        self.assertEqual([r[0] for r in rows], [1704067200, 1704070800])
        self.assertEqual(rows[0][1:5], [2.0, 3.0, 1.0, 2.5])

    def test_four_hour_bars_are_built_from_hourly(self):
        hourly = []
        for i in range(4):
            hourly.append([1704067200 + i * 3600, 1 + i, 2 + i, 0.5 + i, 1.5 + i, 10])
        A._ex_json, _calls = _fake_json({"/candles": hourly})
        rows = A._cb_candles("BTC-USD", "4h", 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 1704067200)
        self.assertEqual(rows[0][1], 0.5)     # 첫 봉 시가
        self.assertEqual(rows[0][2], 5.0)     # 가장 높은 고가
        self.assertEqual(rows[0][4], 4.5)     # 마지막 봉 종가
        self.assertEqual(rows[0][5], 40)      # 거래량 합

    def test_weekly_bars_start_on_monday_utc(self):
        # 2024-01-01 은 월요일(UTC) — 그 주 일봉 넷을 묶는다.
        base = 1704067200
        daily = [[base + i * 86400, 1, 2, 0.5, 1.5, 1] for i in range(7)]
        A._ex_json, _calls = _fake_json({"/candles": daily})
        rows = A._cb_candles("BTC-USD", "1w", 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], base)
        self.assertEqual(rows[0][5], 7)

    def test_market_list_and_quotes_use_usd_only(self):
        products = [
            {"id": "BTC-USD", "base_currency": "BTC", "quote_currency": "USD",
             "status": "online", "trading_disabled": False},
            {"id": "BTC-USDT", "base_currency": "BTC", "quote_currency": "USDT",
             "status": "online", "trading_disabled": False},
            {"id": "OLD-USD", "base_currency": "OLD", "quote_currency": "USD",
             "status": "offline", "trading_disabled": False},
        ]
        A._ex_json, _calls = _fake_json({"/products": products})
        rows = A._mk_coinbase()
        self.assertEqual([r["m"] for r in rows], ["COINBASE:BTC-USD"])

        A._ex_json, _calls = _fake_json({"/brokerage/market/products": {"products": [
            {"product_id": "BTC-USD", "price": "100", "price_percentage_change_24h": "4.5",
             "volume_24h": "2", "product_type": "SPOT", "quote_currency_id": "USD"}]}})
        quotes = A._qt_coinbase()
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0]["p"], 100.0)
        self.assertAlmostEqual(quotes[0]["r"], 0.045, places=6)
        self.assertEqual(quotes[0]["v"], 200.0)      # 수량 × 가격 = 달러


class RouteTest(unittest.TestCase):
    """라우트가 심볼을 보고 거래소를 갈라 주는지(거래소 응답은 갈아 끼운다)."""

    def setUp(self):
        self.client = A.app.test_client()
        self.orig = {
            "candles": A.fetch_candles_ex, "quotes": A.fetch_quotes_ex,
            "markets": A.fetch_markets_ex, "index": A.market_index_ex,
        }
        self.calls = []

    def tearDown(self):
        A.fetch_candles_ex = self.orig["candles"]
        A.fetch_quotes_ex = self.orig["quotes"]
        A.fetch_markets_ex = self.orig["markets"]
        A.market_index_ex = self.orig["index"]

    def test_candles_route_passes_prefixed_symbol_and_reports_exchange(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            self.calls.append((market, tf, count, to_sec))
            return [[1704067200, 1, 2, 0.5, 1.5, 10]]

        A.fetch_candles_ex = fake
        A.market_index_ex = lambda ex: {}
        res = self.client.get("/api/candles?market=UPBIT:KRW-BTC&tf=4h&count=5")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["market"], "UPBIT:KRW-BTC")
        self.assertEqual(body["ex"], "upbit")
        self.assertEqual(body["quote"], "KRW")
        self.assertEqual(body["candles"][0][4], 1.5)
        self.assertEqual(self.calls[0], ("UPBIT:KRW-BTC", "4h", 5, None))

    def test_candles_route_rejects_a_market_its_exchange_does_not_have(self):
        A.market_index_ex = lambda ex: {"UPBIT:KRW-ETH": {"m": "UPBIT:KRW-ETH"}}
        res = self.client.get("/api/candles?market=UPBIT:KRW-NOPE&tf=1h")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json()["error"], "no_candles")

    def test_candles_route_accepts_legacy_okx_symbol(self):
        A.fetch_candles_ex = lambda market, tf, count=300, to_sec=None, src=None: [[1704067200, 1, 2, 0.5, 1.5, 10]]
        A.market_index_ex = lambda ex: {}
        body = self.client.get("/api/candles?market=BTCUSDT&tf=1h").get_json()
        self.assertEqual(body["ex"], "okx")
        self.assertEqual(body["quote"], "USDT")

    def test_tickers_route_merges_several_exchanges(self):
        def quotes(ex):
            return {"ts": 1, "x": ex, "q": [
                {"m": A.symbol_of(ex, {"okx": "BTCUSDT", "upbit": "KRW-BTC",
                                       "coinbase": "BTC-USD"}[ex]), "p": 1.0, "r": 0.0, "v": 1.0,
                 "h": None, "l": None}]}

        A.fetch_quotes_ex = quotes
        A._cb_stats = lambda native: None
        res = self.client.get("/api/tickers?markets=BTCUSDT,UPBIT:KRW-BTC,COINBASE:BTC-USD")
        body = res.get_json()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(body["x"], "mixed")
        self.assertEqual(sorted(q["m"] for q in body["q"]),
                         ["BTCUSDT", "COINBASE:BTC-USD", "UPBIT:KRW-BTC"])

    def test_tickers_route_single_exchange_filter(self):
        A.fetch_quotes_ex = lambda ex: {"ts": 1, "x": ex, "q": [
            {"m": "UPBIT:KRW-BTC", "p": 1, "r": 0, "v": 1, "h": None, "l": None},
            {"m": "UPBIT:KRW-ETH", "p": 1, "r": 0, "v": 1, "h": None, "l": None}]}
        body = self.client.get("/api/tickers?x=upbit&markets=UPBIT:KRW-ETH").get_json()
        self.assertEqual([q["m"] for q in body["q"]], ["UPBIT:KRW-ETH"])

    def test_markets_route_lists_one_exchange(self):
        A.fetch_markets_ex = lambda ex: [{"m": A.symbol_of(ex, "KRW-BTC"), "k": "비트코인",
                                          "e": "Bitcoin", "q": "KRW"}]
        body = self.client.get("/api/markets?x=upbit").get_json()
        self.assertEqual(body["x"], "upbit")
        self.assertEqual(body["markets"][0]["m"], "UPBIT:KRW-BTC")
        self.assertEqual(self.client.get("/api/markets?x=nope").status_code, 400)

    def test_coin_route_lists_every_exchange_for_one_coin(self):
        rows = {
            "okx": [{"m": "BTCUSDT", "k": "비트코인", "e": "BTC", "q": "USDT"},
                    {"m": "BTCUSDC", "k": "비트코인", "e": "BTC", "q": "USDC"}],
            "upbit": [{"m": "UPBIT:KRW-BTC", "k": "비트코인", "e": "Bitcoin", "q": "KRW"}],
            "coinbase": [{"m": "COINBASE:BTC-USD", "k": "비트코인", "e": "Bitcoin", "q": "USD"}],
        }
        A.fetch_markets_ex = lambda ex: rows.get(ex, [])
        body = self.client.get("/api/coin?base=btc").get_json()
        self.assertEqual([i["x"] for i in body["items"]], ["okx", "upbit", "coinbase"])
        self.assertEqual(body["items"][0]["m"], "BTCUSDT")          # USDT 마켓을 먼저 고른다
        self.assertEqual(body["items"][1]["m"], "UPBIT:KRW-BTC")

    def test_load_route_carries_exchange_list(self):
        A.fetch_markets_ex = self.orig["markets"]
        body = self.client.get("/api/load").get_json()
        self.assertEqual([e["id"] for e in body["exchanges"]], list(A.EXCHANGE_IDS))
        self.assertEqual(body["default"], "BTCUSDT")


class AlertMarketTest(unittest.TestCase):
    def test_prefixed_symbol_is_accepted_for_alerts(self):
        self.assertEqual(A._market_clean("BINANCE:BTCUSDT"), "BINANCE:BTCUSDT")
        self.assertEqual(A._market_clean("UPBIT:KRW-BTC"), "UPBIT:KRW-BTC")
        self.assertEqual(A._market_clean("BTCUSDT"), "BTCUSDT")
        self.assertEqual(A._market_clean("NVDA"), "NVDA")
        self.assertEqual(A._market_clean("bad script <script>"), "")


if __name__ == "__main__":
    unittest.main()
