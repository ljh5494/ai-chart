"""10초 시황(/api/market-pulse) 502·레이더(/api/screener) 빈 결과 회귀 테스트 (2026-12-20).

    python3 -m unittest tests.test_pulse_screener_resilience -v

2026-12-20 라이브 장애: Render 공유 IP 에서 OKX 로 펀딩비 24종·캔들 40종을 동시에 부르면
`/api/market-pulse` 는 6.9초 만에 502(`pulse_unavailable`), `/api/screener?tf=15m·1h` 는
6.68초 만에 `{"done":0,"n":40,"partial":true,"rows":[]}` 였다.
원인: 각 스레드가 www.okx.com 부터 미러 5개를 차례로 돌며 429 뒤 0.5초씩 쉬어 예산을 다 썼고,
성공 캐시가 없으면 그대로 실패했다.

여기서 확인하는 것: 대량 OKX 호출 회로(호스트 쿨다운·대량 회로), 비트겟 폴백(펀딩비·캔들),
stale 캐시 반환, 부분 실패 보고. 네트워크는 부르지 않는다(requests.get 을 갈아 끼운다).
"""
import importlib
import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="pulse-screen-"))
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")


def _candles(n=60, tfsec=900, start_price=100.0):
    """OKX·비트겟이 주는 모양의 캔들 [ms, 시, 고, 저, 종, 거래량, ...] 60개(확정봉까지)."""
    end = (int(time.time()) // tfsec) * tfsec - tfsec
    out = []
    for i in range(n):
        ts = end - (n - 1 - i) * tfsec
        p = start_price + i * 0.5
        out.append([str(ts * 1000), str(p), str(p + 1), str(p - 1), str(p + 0.2), str(10 + i)])
    return out


class _FakeSession:
    """연결을 재사용하는 _BULK_SESSION 자리. 테스트 핸들러로 모든 대량 요청을 받는다."""

    def __init__(self, handler=None):
        self.handler = handler
        self.calls = []

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        if self.handler is None:
            raise AssertionError("unexpected bulk request: " + url)
        return self.handler(url, params=params, **kw)


class _Res:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload
        self.text = ""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP %s" % self.status_code)

    def json(self):
        return self._payload


def _okx_quotes(n=40):
    """거래대금 상위 n종(OKX 시세 모양). 1등 BTC, 2등 ETH."""
    qs = [{"m": "BTCUSDT", "p": 46000.0, "r": -0.01, "v": 99_000_000.0},
          {"m": "ETHUSDT", "p": 3000.0, "r": 0.02, "v": 50_000_000.0}]
    for i in range(2, n):
        qs.append({"m": "C%02dUSDT" % i, "p": 10.0 + i, "r": 0.01, "v": 10_000_000.0 - i * 1000})
    return qs[:n]


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pulse-screen-cache-")
        self.orig = {
            "CACHE_DIR": A.CACHE_DIR,
            "request_get": A.requests.get,
            "bulk_session": A._BULK_SESSION,
            "good_host": A._OKX_GOOD_HOST,
            "okx_down": A._OKX_DOWN_UNTIL,
            "host_down": dict(A._OKX_HOST_DOWN),
            "bulk_down": A._OKX_BULK_DOWN_UNTIL,
            "bulk_fails": A._OKX_BULK_FAILS,
            "fail_limit": A.OKX_BULK_FAIL_LIMIT,
            "bg_down": A._BG_BULK_DOWN_UNTIL,
            "bg_fails": A._BG_BULK_FAILS,
            "pace_gap": A._PACE_GAP,
            "bg_pace_gap": A._BG_PACE_GAP,
            "pulse_symbols": A.PULSE_SYMBOLS,
            "screen_job_budget": A.SCREEN_JOB_BUDGET,
            "screen_inline_wait": A.SCREEN_INLINE_WAIT,
            "pulse_inline_wait": A.PULSE_INLINE_WAIT,
        }
        A.CACHE_DIR = self.tmp
        A._OKX_GOOD_HOST = A.OKX_HOSTS[0]
        A._OKX_DOWN_UNTIL = 0.0
        A._OKX_HOST_DOWN.clear()
        A._OKX_BULK_DOWN_UNTIL = 0.0
        A._OKX_BULK_FAILS = 0
        A._BG_BULK_DOWN_UNTIL = 0.0
        A._BG_BULK_FAILS = 0
        A._PACE_GAP = 0.001
        A._BG_PACE_GAP = 0.001
        A._PACE[0] = 0.0
        A._BG_PACE[0] = 0.0
        # 백그라운드 스캔·시황 작업이 테스트 안에서 빨리 끝나도록 짧게 둔다.
        A.SCREEN_JOB_BUDGET = 1.5
        A.SCREEN_INLINE_WAIT = 1.5
        A.PULSE_INLINE_WAIT = 1.0
        A._SCREEN_JOBS.clear()
        A._PULSE_JOB["current"] = None
        self.http = _FakeSession()
        A._BULK_SESSION = self.http
        self.client = A.app.test_client()

    def _wait_jobs(self, timeout=5.0):
        """백그라운드 스크리너·시황 스레드가 끝날 때까지 기다린다(다음 테스트로 fake 가 새지 않게)."""
        for job in list(A._SCREEN_JOBS.values()):
            job["event"].wait(timeout)
        job = A._PULSE_JOB.get("current")
        if job:
            job["event"].wait(timeout)

    def tearDown(self):
        self._wait_jobs()
        A._SCREEN_JOBS.clear()
        A._PULSE_JOB["current"] = None
        A.CACHE_DIR = self.orig["CACHE_DIR"]
        A.requests.get = self.orig["request_get"]
        A._BULK_SESSION = self.orig["bulk_session"]
        A._OKX_GOOD_HOST = self.orig["good_host"]
        A._OKX_DOWN_UNTIL = self.orig["okx_down"]
        A._OKX_HOST_DOWN.clear()
        A._OKX_HOST_DOWN.update(self.orig["host_down"])
        A._OKX_BULK_DOWN_UNTIL = self.orig["bulk_down"]
        A._OKX_BULK_FAILS = self.orig["bulk_fails"]
        A.OKX_BULK_FAIL_LIMIT = self.orig["fail_limit"]
        A._BG_BULK_DOWN_UNTIL = self.orig["bg_down"]
        A._BG_BULK_FAILS = self.orig["bg_fails"]
        A._PACE_GAP = self.orig["pace_gap"]
        A._BG_PACE_GAP = self.orig["bg_pace_gap"]
        A.PULSE_SYMBOLS = self.orig["pulse_symbols"]
        A.SCREEN_JOB_BUDGET = self.orig["screen_job_budget"]
        A.SCREEN_INLINE_WAIT = self.orig["screen_inline_wait"]
        A.PULSE_INLINE_WAIT = self.orig["pulse_inline_wait"]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patch_http(self, handler):
        """대량 호출(_BULK_SESSION)과 단건 호출(requests.get)을 같은 fake 로 바꿔 끼운다."""
        A.requests.get = handler
        A._BULK_SESSION = _FakeSession(handler)
        self.http = A._BULK_SESSION

    def _write_quotes(self, qs):
        A._cache_write("okx_quotes", {"ts": int(time.time()), "x": "okx", "q": qs})
        return qs

    def _age_cache(self, name, age):
        path = os.path.join(self.tmp, name + ".json")
        old = time.time() - age
        os.utime(path, (old, old))


class OkxBulkCircuitTest(_Base):
    def test_bulk_get_prefers_good_host_and_skips_cooling_hosts(self):
        calls = []
        A._OKX_GOOD_HOST = A.OKX_HOSTS[2]
        A._OKX_HOST_DOWN[A.OKX_HOSTS[0]] = time.time() + 60

        def fake(url, params=None, **kw):
            calls.append(url)
            return _Res(200, {"code": "0", "data": [["1"]]})

        self._patch_http(fake)
        data = A._okx_bulk_get("/api/v5/market/candles", {}, time.time() + 3)
        self.assertEqual(data, [["1"]])
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith(A.OKX_HOSTS[2]))

    def test_bulk_429_opens_only_the_bulk_circuit_and_stops_hammering(self):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            return _Res(429, {})

        self._patch_http(fake)
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                A._okx_bulk_get("/api/v5/market/candles", {}, time.time() + 3)
        self.assertGreater(A._OKX_BULK_DOWN_UNTIL, time.time())
        self.assertEqual(A._OKX_DOWN_UNTIL, 0.0)       # 차트 캔들(_get)은 막지 않는다
        n = len(calls)
        self.assertLessEqual(n, 4)                      # 미러 5개를 다 돌지 않는다
        with self.assertRaises(RuntimeError):
            A._okx_bulk_get("/api/v5/market/candles", {}, time.time() + 3)
        self.assertEqual(len(calls), n)                 # 회로가 열리면 네트워크를 부르지 않는다

    def test_good_host_is_remembered_for_other_calls(self):
        def fake(url, params=None, **kw):
            if url.startswith(A.OKX_HOSTS[0]):
                return _Res(429, {})
            return _Res(200, {"code": "0", "data": ["x"]})

        self._patch_http(fake)
        A._okx_bulk_get("/api/v5/public/funding-rate", {}, time.time() + 3)
        self.assertEqual(A._OKX_GOOD_HOST, A.OKX_HOSTS[1])


class FundingFallbackTest(_Base):
    def test_funding_okx_429_falls_back_to_bitget(self):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            if "bitget.com" in url:
                return _Res(200, {"code": "00000", "data": [{
                    "symbol": "BTCUSDT", "fundingRate": "0.0001",
                    "fundingRateInterval": "8", "nextUpdate": "1797782400000"}]})
            return _Res(429, {})

        self._patch_http(fake)
        got = A.fetch_funding()
        self.assertEqual(len(got["rows"]), len(A.PULSE_SYMBOLS))
        self.assertTrue(all(r["src"] == "bitget" for r in got["rows"]))
        self.assertEqual(got["src"], "bitget")
        self.assertFalse(got.get("stale"))
        btc = [r for r in got["rows"] if r["e"] == "BTC"][0]
        self.assertEqual(btc["m"], "BTCUSDT")
        self.assertAlmostEqual(btc["fr"], 0.01)
        self.assertEqual(btc["hrs"], 8.0)
        self.assertAlmostEqual(btc["ann"], 10.95, delta=0.06)
        self.assertEqual(btc["next"], 1797782400)
        self.assertTrue(any("bitget.com" in u for u in calls))
        self.assertGreater(A._OKX_BULK_DOWN_UNTIL, time.time())

    def test_funding_okx_partial_is_filled_from_bitget(self):
        A.PULSE_SYMBOLS = ("BTC", "ETH", "SOL", "XRP", "DOGE")
        A.OKX_BULK_FAIL_LIMIT = 100        # 이 테스트에서는 회로를 열지 않고 부분 성공을 만든다

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                return _Res(200, {"code": "00000", "data": [{
                    "fundingRate": "-0.0002", "fundingRateInterval": "4",
                    "nextUpdate": "1797782400000"}]})
            if (params or {}).get("instId") == "BTC-USDT-SWAP":
                return _Res(200, {"code": "0", "data": [{
                    "fundingRate": "0.00005", "fundingTime": "1797782400000",
                    "prevFundingTime": "1797768000000"}]})   # 4시간 간격
            return _Res(429, {})

        self._patch_http(fake)
        got = A.fetch_funding()
        by = {r["e"]: r for r in got["rows"]}
        self.assertEqual(set(by), set(A.PULSE_SYMBOLS))
        self.assertEqual(by["BTC"]["src"], "okx")
        self.assertEqual(by["BTC"]["hrs"], 4.0)
        self.assertAlmostEqual(by["BTC"]["ann"], 10.95, delta=0.06)
        self.assertEqual(by["ETH"]["src"], "bitget")
        self.assertEqual(by["ETH"]["hrs"], 4.0)
        self.assertAlmostEqual(by["ETH"]["fr"], -0.02)
        self.assertEqual(got["src"], "bitget+okx")

    def test_funding_okx_success_does_not_call_bitget(self):
        A.PULSE_SYMBOLS = ("BTC", "ETH")
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            return _Res(200, {"code": "0", "data": [{
                "fundingRate": "0.0001", "fundingTime": "1797782400000",
                "prevFundingTime": "1797753600000"}]})         # 8시간 간격

        self._patch_http(fake)
        got = A.fetch_funding()
        self.assertEqual(got["src"], "okx")
        self.assertEqual(len(got["rows"]), 2)
        self.assertTrue(all(u.startswith("https://") and "okx" in u for u in calls))
        self.assertFalse(any("bitget.com" in u for u in calls))

    def test_funding_all_fail_returns_stale_cache(self):
        A._cache_write("pulse_funding", {"ts": int(time.time()) - 600, "rows": [
            {"e": "BTC", "m": "BTCUSDT", "k": "비트코인", "fr": 0.01, "hrs": 8.0,
             "ann": 10.9, "next": 1}]})
        self._age_cache("pulse_funding", 600)
        self._patch_http(lambda url, **kw: _Res(500, {}))
        got = A.fetch_funding()
        self.assertTrue(got.get("stale"))
        self.assertEqual(len(got["rows"]), 1)

    def test_funding_all_fail_without_cache_raises(self):
        self._patch_http(lambda url, **kw: _Res(500, {}))
        with self.assertRaises(RuntimeError):
            A.fetch_funding()

    def test_market_pulse_serves_stale_response_instead_of_502(self):
        self._patch_http(lambda url, **kw: _Res(500, {}))
        A._cache_write("pulse_resp", {
            "ok": True, "ts": int(time.time()) - 3600,
            "temp": {"score": 42, "word": "중립", "btc": {}, "fng": None},
            "funding": {"n": 24, "avg": 0.01, "avgAnn": 10.9, "stale": False},
            "long": [], "short": [], "flow": []})
        self._age_cache("pulse_resp", 3600)
        r = self.client.get("/api/market-pulse")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("stale"))
        self.assertTrue(j.get("cached"))
        self.assertEqual(j["temp"]["score"], 42)

    def test_market_pulse_cold_failure_returns_200_warming_not_502(self):
        # 예전에는 502(pulse_unavailable)를 냈고 Cloudflare 가 본문을 지워 'error code: 502' 평문이 됐다.
        # 이제는 200 JSON + warming 이다(화면이 잠시 뒤 다시 묻는다).
        self._patch_http(lambda url, **kw: _Res(500, {}))
        r = self.client.get("/api/market-pulse")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("warming"))
        self.assertTrue(j.get("partial"))
        self.assertEqual(j.get("long"), [])

    def test_market_pulse_cold_success_fills_payload(self):
        rows = [A._funding_row(s, 0.0001, ft="1797782400000", pf="1797753600000", src="okx")
                for s in A.PULSE_SYMBOLS]
        orig = (A.fetch_funding, A.fetch_fng, A.fetch_quotes, A._pulse_kimp)
        A.fetch_funding = lambda: {"ts": int(time.time()), "rows": [dict(r) for r in rows], "src": "okx"}
        A.fetch_fng = lambda: {"v": 50, "ko": "중립", "en": "Neutral", "label": "Neutral", "ts": int(time.time())}
        A.fetch_quotes = lambda: {"ts": int(time.time()), "q": [
            {"m": "BTCUSDT", "p": 46000.0, "r": 0.01, "v": 9e7}]}
        A._pulse_kimp = lambda quotes=None: {"fx": 1300.0, "src": "naver", "stale": False,
                                             "ts": int(time.time()), "kp": {"BTC": 1.2}}
        try:
            r = self.client.get("/api/market-pulse?qa=1")
        finally:
            A.fetch_funding, A.fetch_fng, A.fetch_quotes, A._pulse_kimp = orig
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("ok"))
        self.assertFalse(j.get("warming"))
        self.assertEqual(j["funding"]["n"], len(A.PULSE_SYMBOLS))
        self.assertIsInstance(j["temp"]["score"], dict)
        # 다음 요청은 15초 캐시로 바로 답한다
        self._wait_jobs()
        r2 = self.client.get("/api/market-pulse?qa=1")
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.get_json().get("cached"))

    def test_market_pulse_stale_served_at_once_and_refresh_runs(self):
        A._cache_write("pulse_resp", {
            "ok": True, "ts": int(time.time()) - 3600,
            "temp": {"score": 42, "word": "중립", "btc": {}, "fng": None},
            "funding": {"n": 24, "avg": 0.01, "avgAnn": 10.9, "stale": False},
            "long": [], "short": [], "flow": []})
        self._age_cache("pulse_resp", 3600)
        self._patch_http(lambda url, **kw: _Res(500, {}))
        t0 = time.time()
        r = self.client.get("/api/market-pulse")
        elapsed = time.time() - t0
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("stale"))
        self.assertTrue(j.get("refreshing"))
        self.assertEqual(j["temp"]["score"], 42)
        self.assertLess(elapsed, 1.0)       # 외부 호출을 기다리지 않고 바로 돌려준다


class ScreenerResilienceTest(_Base):
    def test_screener_fills_rows_from_okx_without_bitget(self):
        self._write_quotes(_okx_quotes(6))
        bitget_calls = []

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                bitget_calls.append(url)
                return _Res(500, {})
            return _Res(200, {"code": "0", "data": _candles(60)})

        self._patch_http(fake)
        p = A._run_screener("15m", budget=4, top=6)
        self.assertEqual(p["n"], 6)
        self.assertEqual(p["done"], 6)
        self.assertEqual(len(p["rows"]), 6)
        self.assertFalse(p["partial"])
        self.assertEqual(bitget_calls, [])
        self.assertTrue(all("rsi" in r and r.get("p") is not None for r in p["rows"]))

    def test_screener_429_falls_back_to_bitget_candles(self):
        self._write_quotes(_okx_quotes(8))
        okx_calls, bg_calls = [], []

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                bg_calls.append(url)
                return _Res(200, {"code": "00000", "data": _candles(60)})
            okx_calls.append(url)
            return _Res(429, {})

        self._patch_http(fake)
        p = A._run_screener("15m", budget=4, top=8)
        self.assertEqual(p["n"], 8)
        self.assertEqual(len(p["rows"]), 8)
        self.assertFalse(p["partial"])
        self.assertEqual(len(bg_calls), 8)
        self.assertLessEqual(len(okx_calls), 8)      # 8종 × 미러 5개 = 40번을 돌지 않는다
        self.assertGreater(A._OKX_BULK_DOWN_UNTIL, time.time())

    def test_screener_partial_failure_reports_done_and_partial(self):
        self._write_quotes(_okx_quotes(10))

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                if (params or {}).get("symbol") == "ETHUSDT":
                    return _Res(200, {"code": "00000", "data": _candles(60)})
                return _Res(400, {})
            raise A.requests.exceptions.Timeout("slow okx")

        self._patch_http(fake)
        p = A._run_screener("1h", budget=4, top=10)
        self.assertEqual(p["n"], 10)
        self.assertEqual(p["done"], 10)
        self.assertEqual(len(p["rows"]), 1)
        self.assertEqual(p["rows"][0]["e"], "ETH")
        self.assertTrue(p["partial"])

    def test_screener_route_caches_complete_scan(self):
        self._write_quotes(_okx_quotes(4))
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            if "bitget.com" in url:
                return _Res(500, {})
            return _Res(200, {"code": "0", "data": _candles(60)})

        self._patch_http(fake)
        r1 = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r1.status_code, 200)
        j1 = r1.get_json()
        self.assertEqual(j1["n"], 4)
        self.assertEqual(len(j1["rows"]), 4)
        self.assertFalse(j1["partial"])
        n_calls = len(calls)
        r2 = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(len(r2.get_json()["rows"]), 4)
        self.assertEqual(len(calls), n_calls)        # 45초 캐시로 새 호출 없음

    def test_screener_empty_scan_serves_stale_cache(self):
        A._cache_write("screener_15m", {
            "tf": "15m", "ts": 1, "n": 2, "done": 2, "partial": False,
            "rows": [{"m": "BTCUSDT", "e": "BTC", "rsi": 30.0, "volx": 1.2, "c": 1.0,
                      "p": 1.0, "r": 0.0, "v": 1.0, "k": "비트코인"}]})
        self._age_cache("screener_15m", 600)
        self._write_quotes(_okx_quotes(5))
        self._patch_http(lambda url, **kw: _Res(503, {}))
        r = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("stale"))
        self.assertEqual(len(j["rows"]), 1)

    def test_screener_reuses_per_symbol_rows_between_refreshes(self):
        self._write_quotes(_okx_quotes(4))
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            if "bitget.com" in url:
                return _Res(500, {})
            return _Res(200, {"code": "0", "data": _candles(60)})

        self._patch_http(fake)
        p1 = A._run_screener("15m", budget=4, top=4)
        self.assertEqual(len(p1["rows"]), 4)
        n1 = len(calls)
        # 스크리너 45초 캐시와 무관하게 종목별 스캔 캐시(3분)로 다시 부르지 않는다
        p2 = A._run_screener("15m", budget=4, top=4)
        self.assertEqual(len(p2["rows"]), 4)
        self.assertFalse(p2["partial"])
        self.assertEqual(len(calls), n1)

    def test_screener_cold_failure_returns_200_warming_not_502(self):
        # OKX·비트겟이 모두 막혀도 502 대신 200 JSON(warming)을 돌려줘야 한다.
        self._patch_http(lambda url, **kw: _Res(503, {}))
        r = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(j.get("rows"), [])
        self.assertTrue(j.get("partial"))
        self.assertTrue(j.get("warming"))
        self.assertEqual(j.get("tf"), "15m")

    def test_screener_cold_fast_scan_returns_rows_with_diag(self):
        self._write_quotes(_okx_quotes(40))

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                return _Res(500, {})
            return _Res(200, {"code": "0", "data": _candles(60)})

        self._patch_http(fake)
        r = self.client.get("/api/screener?tf=15m&diag=1&qa=1")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(len(j["rows"]), 40)
        self.assertFalse(j.get("partial"))
        self.assertNotIn("stale", j)
        self.assertIn("diag", j)
        self.assertEqual(j["diag"]["okx_ok"], 40)
        self.assertIn("okx_down", j["diag"])
        self._wait_jobs()
        # 40종이 다 모였으면 새 캐시로 남아 다음 요청은 즉시 같은 결과를 받는다
        r2 = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(len(r2.get_json()["rows"]), 40)
        self.assertNotIn("stale", r2.get_json())

    def test_screener_stale_served_immediately_then_refresh_replaces_it(self):
        A._cache_write("screener_15m", {
            "tf": "15m", "ts": 1, "n": 2, "done": 2, "partial": False,
            "rows": [{"m": "BTCUSDT", "e": "BTC", "rsi": 30.0, "volx": 1.2, "c": 1.0,
                      "p": 1.0, "r": 0.0, "v": 1.0, "k": "비트코인"}]})
        self._age_cache("screener_15m", 600)
        self._write_quotes(_okx_quotes(40))

        def fake(url, params=None, **kw):
            if "bitget.com" in url:
                return _Res(500, {})
            return _Res(200, {"code": "0", "data": _candles(60)})

        self._patch_http(fake)
        t0 = time.time()
        r = self.client.get("/api/screener?tf=15m")
        elapsed = time.time() - t0
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("stale"))
        self.assertTrue(j.get("refreshing"))
        self.assertEqual(len(j["rows"]), 1)        # 지난 결과를 바로
        self.assertLess(elapsed, 1.0)               # 스캔을 기다리지 않는다
        self._wait_jobs()                           # 뒤에서 40종 스캔 완료
        r2 = self.client.get("/api/screener?tf=15m")
        self.assertEqual(r2.status_code, 200)
        j2 = r2.get_json()
        self.assertNotIn("stale", j2)
        self.assertEqual(len(j2["rows"]), 40)

    def test_screener_background_job_is_single_flight(self):
        self._write_quotes(_okx_quotes(40))
        self._patch_http(lambda url, params=None, **kw: (
            _Res(500, {}) if "bitget.com" in url else _Res(200, {"code": "0", "data": _candles(60)})))
        j1 = A._screener_job("15m")
        j2 = A._screener_job("15m")
        self.assertIs(j1, j2)                       # 동시에 두 벌을 돌리지 않는다
        self._wait_jobs()
        self.assertEqual(len(A._SCREEN_JOBS["15m"]["out"]["payload"]["rows"]), 40)

    def test_screener_stale_response_keeps_diag_flag(self):
        A._cache_write("screener_1h", {
            "tf": "1h", "ts": 1, "n": 1, "done": 1, "partial": False,
            "rows": [{"m": "BTCUSDT", "e": "BTC", "rsi": 30.0, "volx": 1.2, "c": 1.0,
                      "p": 1.0, "r": 0.0, "v": 1.0, "k": "비트코인"}]})
        self._age_cache("screener_1h", 600)
        self._patch_http(lambda url, **kw: _Res(503, {}))
        r = self.client.get("/api/screener?tf=1h&diag=1")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j.get("stale"))
        self.assertIn("diag", j)
        self.assertIn("quotes", j["diag"])
        self._wait_jobs()


if __name__ == "__main__":
    unittest.main()
