"""캔들이 비지 않게 하는 장치 — OKX 도메인 폴백, 대체 거래소 폴백, 바이낸스 IP 차단 회피.

    python3 -m unittest tests.test_candle_resilience -v

네트워크는 부르지 않는다. requests.get / 거래소 함수를 테스트 안에서 갈아 끼운다.

2026-12-17 라이브 장애: Render 무료 서버에서 `aws.okx.com` DNS 실패(그 전 주 도메인도 실패)로
OKX 봉이 `candle_unavailable` → 빈 화면, 바이낸스는 공유 IP 가 418 로 IP 차단.
"""
import importlib
import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="candle-resilience-"))
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")

ROWS = [[1704067200, 1.0, 2.0, 0.5, 1.5, 10.0]]


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="candle-cache-")
        self.orig = {
            "CACHE_DIR": A.CACHE_DIR,
            "request_get": A.requests.get,
            "okx_candles": A._okx_candles,
            "bn_candles": A._bn_candles,
            "bg_candles": A._bg_candles,
            "krw_candles": A._krw_candles,
            "ex_json": A._ex_json,
            "good_host": A._OKX_GOOD_HOST,
            "okx_down": A._OKX_DOWN_UNTIL,
            "bn_ban": A._BN_BAN_UNTIL,
        }
        A.CACHE_DIR = self.tmp
        A._OKX_GOOD_HOST = A.OKX_HOSTS[0]
        A._OKX_DOWN_UNTIL = 0.0
        A._BN_BAN_UNTIL = 0.0
        A._STALE_CANDLES.clear()

    def tearDown(self):
        A.CACHE_DIR = self.orig["CACHE_DIR"]
        A.requests.get = self.orig["request_get"]
        A._okx_candles = self.orig["okx_candles"]
        A._bn_candles = self.orig["bn_candles"]
        A._bg_candles = self.orig["bg_candles"]
        A._krw_candles = self.orig["krw_candles"]
        A._ex_json = self.orig["ex_json"]
        A._OKX_GOOD_HOST = self.orig["good_host"]
        A._OKX_DOWN_UNTIL = self.orig["okx_down"]
        A._BN_BAN_UNTIL = self.orig["bn_ban"]
        A._STALE_CANDLES.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


class OkxHostTest(_Base):
    def _res(self, data):
        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return {"code": "0", "data": data, "msg": ""}
        return R()

    def test_dead_primary_host_falls_to_next_mirror(self):
        """www.okx.com 이 DNS 로 죽어도 app.okx.com 이 살아 있으면 캔들이 온다(실제 장애 모양)."""
        calls = []

        def fake_get(url, **kw):
            calls.append(url)
            if "www.okx.com" in url:
                raise A.requests.exceptions.ConnectionError("NameResolutionError: failed to resolve")
            return self._res([["1704067200000", "1", "2", "0.5", "1.5", "10"]])

        A.requests.get = fake_get
        rows = A.fetch_candles_ex("SOLUSDT", "1h", 5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(A._OKX_GOOD_HOST, "https://app.okx.com")
        self.assertTrue(any("www.okx.com" in u for u in calls))

    def test_aws_okx_is_not_a_host_any_more(self):
        """DNS 가 없는 aws.okx.com 을 계속 두드리면 대체 경로 시간만 잡아먹는다."""
        self.assertNotIn("https://aws.okx.com", A.OKX_HOSTS)
        self.assertGreaterEqual(len(A.OKX_HOSTS), 3)

    def test_all_hosts_fail_keeps_the_primary_reason(self):
        def fake_get(url, **kw):
            raise A.requests.exceptions.ConnectionError("NameResolutionError: failed to resolve")

        A.requests.get = fake_get
        with self.assertRaises(RuntimeError) as ctx:
            A._get("/api/v5/public/time", {})
        msg = str(ctx.exception)
        self.assertIn("www.okx.com", msg)          # 첫 도메인(정상 경로)의 이유가 남는다
        self.assertGreater(A._OKX_DOWN_UNTIL, time.time())   # 잠깐은 대체 거래소로 간다

    def test_recent_total_failure_skips_network(self):
        A._OKX_DOWN_UNTIL = time.time() + 30
        called = []

        def fake_get(url, **kw):
            called.append(url)
            raise AssertionError("network should be skipped")

        A.requests.get = fake_get
        with self.assertRaises(RuntimeError):
            A._get("/api/v5/public/time", {})
        self.assertEqual(called, [])


class CandleFallbackTest(_Base):
    def test_okx_failure_is_filled_from_binance(self):
        def okx_fail(native, tf, count, to_sec=None):
            raise RuntimeError("okx unreachable")

        A._okx_candles = okx_fail
        A._bn_candles = lambda native, tf, count, to_sec=None: ROWS
        src = {}
        rows = A.fetch_candles_ex("SOLUSDT", "1h", 5, None, src)
        self.assertEqual(rows, ROWS)
        self.assertEqual(src["fallback"], "binance")
        self.assertIn(("okx", "SOLUSDT", "1h"), A._STALE_CANDLES)

    def test_binance_failure_is_filled_from_okx(self):
        def bn_fail(native, tf, count, to_sec=None):
            raise RuntimeError('418 {"code":-1003,"msg":"Way too much request weight used"}')

        A._bn_candles = bn_fail
        A._okx_candles = lambda native, tf, count, to_sec=None: ROWS
        src = {}
        rows = A.fetch_candles_ex("BINANCE:BTCUSDT", "1h", 5, None, src)
        self.assertEqual(rows, ROWS)
        self.assertEqual(src["fallback"], "okx")

    def test_every_exchange_down_uses_last_saved_bars(self):
        key = A._cd_key("okx", "SOLUSDT", "1h")
        A._cache_write(key, {"ts": int(time.time()) - 3600, "rows": ROWS})
        old = time.time() - 3600
        os.utime(os.path.join(A.CACHE_DIR, key + ".json"), (old, old))   # 짧은 캐시(TTL)는 지난 상태
        A._okx_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("okx down"))
        A._bn_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("binance down"))
        A._bg_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bitget down"))
        src = {}
        rows = A.fetch_candles_ex("SOLUSDT", "1h", 5, None, src)
        self.assertEqual(rows, ROWS)
        self.assertEqual(src["fallback"], "stale")

    def test_nothing_available_raises_the_original_error(self):
        A._okx_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("okx unreachable"))
        A._bn_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("binance down"))
        A._bg_candles = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bitget down"))
        with self.assertRaises(RuntimeError) as ctx:
            A.fetch_candles_ex("SOLUSDT", "1h", 5)
        self.assertIn("okx unreachable", str(ctx.exception))

    def test_upbit_failure_is_filled_from_bithumb(self):
        seen = {}

        def krw(host, code, tf, count, to_sec=None, to_offset=0):
            seen[host] = code
            if "upbit" in host:
                raise RuntimeError("upbit down")
            return ROWS

        A._krw_candles = krw
        src = {}
        rows = A.fetch_candles_ex("UPBIT:KRW-BTC", "1h", 5, None, src)
        self.assertEqual(rows, ROWS)
        self.assertEqual(src["fallback"], "bithumb")
        self.assertEqual(seen[A.BITHUMB_HOST], "KRW-BTC")


class ShortCacheSizeTest(_Base):
    def test_a_two_bar_poll_does_not_shrink_the_300_bar_cache(self):
        many = [[1704067200 + i * 3600, 1, 2, 0.5, 1.5, 10] for i in range(300)]
        A._okx_candles = lambda native, tf, count, to_sec=None: many[-count:]
        first = A.fetch_candles_ex("SOLUSDT", "1h", 300)
        self.assertEqual(len(first), 300)
        two = A.fetch_candles_ex("SOLUSDT", "1h", 2)          # 1분마다 하는 2봉 갱신
        self.assertEqual(len(two), 2)
        again = A.fetch_candles_ex("SOLUSDT", "1h", 300)      # 화면이 다시 300봉을 부를 때
        self.assertEqual(len(again), 300)                    # 2봉으로 깎인 캐시를 주면 안 된다

    def test_cache_is_not_used_when_it_holds_fewer_bars_than_asked(self):
        A._okx_candles = lambda native, tf, count, to_sec=None: [[1704067200 + i * 3600, 1, 2, 0.5, 1.5, 10]
                                                                 for i in range(count)]
        A.fetch_candles_ex("SOLUSDT", "1h", 5)
        rows = A.fetch_candles_ex("SOLUSDT", "1h", 300)
        self.assertEqual(len(rows), 300)


class BinanceBanTest(_Base):
    def test_418_marks_a_short_ban(self):
        def fake_json(url, params=None, timeout=None, headers=None):
            raise RuntimeError('418 {"code":-1003,"msg":"Way too much request weight used; IP banned"}')

        A._ex_json = fake_json
        with self.assertRaises(RuntimeError):
            A._bn_klines("BTCUSDT", "1h", 5)
        self.assertGreater(A._BN_BAN_UNTIL, time.time())

    def test_418_on_first_host_stops_the_sweep(self):
        """가중치 차단은 IP 단위라 다른 도메인도 같은 답 — 6개 도메인을 다 도는 8초를 없앤다."""
        calls = []

        def fake_json(url, params=None, timeout=None, headers=None):
            calls.append(url)
            raise RuntimeError('418 {"code":-1003,"msg":"Way too much request weight used"}')

        A._ex_json = fake_json
        with self.assertRaises(RuntimeError):
            A._bn_klines("BTCUSDT", "1h", 5)
        self.assertEqual(len(calls), 1)

    def test_bad_symbol_does_not_ban(self):
        def fake_json(url, params=None, timeout=None, headers=None):
            raise RuntimeError('400 {"code":-1121,"msg":"Invalid symbol."}')

        A._ex_json = fake_json
        with self.assertRaises(RuntimeError):
            A._bn_klines("NOTACOINUSDT", "1h", 5)
        self.assertEqual(A._BN_BAN_UNTIL, 0.0)

    def test_while_banned_no_host_is_called(self):
        A._BN_BAN_UNTIL = time.time() + 60
        A._ex_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network should be skipped"))
        with self.assertRaises(RuntimeError):
            A._bn_klines("BTCUSDT", "1h", 5)


class SymbolShapeTest(_Base):
    def test_unprefixed_exchange_symbols_are_recognized(self):
        self.assertEqual(A.split_symbol("KRW-BTC"), ("upbit", "KRW-BTC"))
        self.assertEqual(A.split_symbol("BTC_KRW"), ("bithumb", "BTC_KRW"))
        self.assertEqual(A.split_symbol("BTC-USD"), ("coinbase", "BTC-USD"))
        self.assertEqual(A.split_symbol("BTCUSDT"), ("okx", "BTCUSDT"))
        # 접두어가 붙은 표기는 그대로
        self.assertEqual(A.split_symbol("UPBIT:KRW-BTC"), ("upbit", "KRW-BTC"))

    def test_shape_symbols_are_crypto(self):
        for m in ("KRW-BTC", "BTC_KRW", "BTC-USD"):
            self.assertEqual(A.kind_of(m), "crypto", m)
            self.assertTrue(A.crypto_ok(m), m)


class RouteFallbackTest(_Base):
    def setUp(self):
        super().setUp()
        self.client = A.app.test_client()
        self.orig_route = {"candles": A.fetch_candles_ex, "index": A.market_index_ex}
        A.market_index_ex = lambda ex: {}

    def tearDown(self):
        A.fetch_candles_ex = self.orig_route["candles"]
        A.market_index_ex = self.orig_route["index"]
        super().tearDown()

    def test_route_reports_which_exchange_filled_the_chart(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            src["fallback"] = "binance"
            return ROWS

        A.fetch_candles_ex = fake
        body = self.client.get("/api/candles?market=SOLUSDT&tf=1h&count=5").get_json()
        self.assertEqual(body["fallback"], "binance")
        self.assertIsNone(body["staleAt"])       # '마지막 봉' 안내와 헷갈리지 않게

    def test_route_accepts_unprefixed_upbit_symbol(self):
        seen = {}

        def fake(market, tf, count=300, to_sec=None, src=None):
            seen["market"] = market
            return ROWS

        A.fetch_candles_ex = fake
        res = self.client.get("/api/candles?market=KRW-BTC&tf=1h&count=5")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(seen["market"], "KRW-BTC")
        self.assertEqual(body["ex"], "upbit")
        self.assertEqual(body["quote"], "KRW")

    def test_another_exchange_is_not_marked_stale_by_a_fallback(self):
        """바이낸스 대신 OKX 봉으로 그렸다는 표시가 비트겟 화면에 '마지막 봉'으로 새면 안 된다."""
        A._STALE_CANDLES[("binance", "BTCUSDT", "1h")] = int(time.time())
        A.fetch_candles_ex = lambda market, tf, count=300, to_sec=None, src=None: ROWS
        body = self.client.get("/api/candles?market=BITGET:BTCUSDT&tf=1h&count=5").get_json()
        self.assertIsNone(body["staleAt"])

    def test_stale_bars_still_mark_stale_at(self):
        def fake(market, tf, count=300, to_sec=None, src=None):
            src["fallback"] = "stale"
            A._STALE_CANDLES[("okx", "SOLUSDT", "1h")] = int(time.time())
            return ROWS

        A.fetch_candles_ex = fake
        body = self.client.get("/api/candles?market=SOLUSDT&tf=1h&count=5").get_json()
        self.assertEqual(body["fallback"], "stale")
        self.assertIsNotNone(body["staleAt"])


if __name__ == "__main__":
    unittest.main()
