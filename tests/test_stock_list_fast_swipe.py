"""주식 리스트 시세 고속 로딩 + 종목 목록 좌·우 스와이프 탭 전환 검증(2026-12-21).

고친 것:
  1) 주식 리스트 금액·등락률이 오래 '—'로 남던 것 — 종목마다 Yahoo chart 를 따로 불러
     8초 예산에 걸려 절반이 빠졌다. 이제 스냅샷 캐시(45초) → Yahoo spark 배치(10종씩 동시에)
     → 실패한 종목만 chart 보충 → 30분 안의 지난 스냅샷 폴백 순서로 채운다.
     화면은 보이는 줄을 최대 3묶음까지 동시에 요청하고, 실패하면 1s→2s→4s→8s→15s 간격으로
     다시 받으며, 마지막 값은 localStorage('cc2:stkq')에 남겨 다음에 열 때 먼저 깐다.
  2) 종목 리스트를 손가락으로 좌·우 스와이프하면 인접 탭으로 넘어간다(포인터 캡처 +
     touch-action:pan-y). 세로 스크롤·탭 줄 가로 스크롤·순서 바꾸기와 겹치지 않는다.

네트워크는 부르지 않는다(야후 호출은 갈아 끼운다). 화면 쪽은 index.html 의 실제 함수 본문을
잘라 확인한다(다른 UI 테스트와 같은 방식).
"""
import importlib
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

_TMP = tempfile.mkdtemp(prefix="stkfast-test-")
os.environ.setdefault("DATA_DIR", _TMP)
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
A = importlib.import_module("app")
CLIENT = A.app.test_client()
INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(ROOT, "..", "..", "web-chart", "index.html")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class StockQuoteFastServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stkfast-cache-")
        self.orig = {
            "CACHE_DIR": A.CACHE_DIR,
            "yf_get": A._yf_get,
            "spark_rows_safe": A._spark_rows_safe,
            "fetch_stock_quote": A.fetch_stock_quote,
            "fetch_stock_tickers": A.fetch_stock_tickers,
        }
        A.CACHE_DIR = self.tmp
        self._spark_state = dict(A._STK_SPARK_STATE)
        A._STK_SPARK_STATE.update({"fails": 0, "down_until": 0.0})

    def tearDown(self):
        # 백그라운드 새로고침 스레드가 테스트 밖(진짜 야후)으로 나가지 않게 끝날 때까지 기다린다
        for _ in range(200):
            with A._STK_REFRESH_LOCK:
                if not A._STK_REFRESHING:
                    break
            time.sleep(0.02)
        A.CACHE_DIR = self.orig["CACHE_DIR"]
        A._yf_get = self.orig["yf_get"]
        A._spark_rows_safe = self.orig["spark_rows_safe"]
        A.fetch_stock_quote = self.orig["fetch_stock_quote"]
        A.fetch_stock_tickers = self.orig["fetch_stock_tickers"]
        A._STK_SPARK_STATE.update(self._spark_state)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def backdate(self, market, seconds):
        path = os.path.join(A.CACHE_DIR, A._stk_snap_key(market) + ".json")
        old = time.time() - seconds
        os.utime(path, (old, old))

    # ── 1. Yahoo spark 배치 파싱 ─────────────────────────────
    def test_spark_parses_price_and_change_from_recent_closes(self):
        calls = []

        def fake_get(path, params, timeout=5.0):
            calls.append((path, dict(params), timeout))
            return {
                "AAPL": {"symbol": "AAPL", "close": [326.57, 328.73, 337.76],
                         "timestamp": [1797541200, 1797604200], "fulldayPrice": 336.92,
                         "fulldayChangePercent": -0.249},
                "005930.KS": {"symbol": "005930.KS", "close": [179000.0, 178100.0, 185600.0],
                              "timestamp": [1797834629], "fulldayPrice": 185600.0},
            }

        A._yf_get = fake_get
        rows = A._spark_rows(["AAPL", "005930.KS"])
        self.assertEqual(calls[0][0], "/v8/finance/spark")
        self.assertEqual(calls[0][1]["symbols"], "AAPL,005930.KS")
        self.assertEqual(calls[0][1]["range"], "5d")
        self.assertEqual(calls[0][1]["interval"], "1d")
        # 현재가 = 마지막 종가(chart meta 의 regularMarketPrice 와 같다), 등락률 = 직전 종가 대비
        self.assertEqual(rows["AAPL"]["p"], 337.76)
        self.assertAlmostEqual(rows["AAPL"]["r"], 337.76 / 328.73 - 1.0, places=5)
        self.assertEqual(rows["AAPL"]["t"], 1797604200.0)
        self.assertAlmostEqual(rows["005930.KS"]["r"], 185600.0 / 178100.0 - 1.0, places=5)
        # spark 에는 거래량이 없다 — 없는 값을 0 으로 꾸며 넣지 않는다
        self.assertNotIn("v", rows["AAPL"])

    def test_spark_chunk_stays_within_yahoo_limit(self):
        # Yahoo spark 는 한 요청에 20종을 넘기면 400 이다.
        self.assertLessEqual(A.STK_SPARK_CHUNK, 20)
        self.assertGreaterEqual(A.STK_SPARK_CHUNK, 1)

    # ── 2. 스냅샷 캐시 — 새 값이면 즉시 ──────────────────────
    def test_fresh_snapshot_returns_immediately_without_calling_yahoo(self):
        row = {"m": "AAPL", "p": 337.76, "r": 0.027, "v": 146212118.0, "t": 1797604200.0}
        A._stk_snap_put(row)
        calls = []
        A._spark_rows_safe = lambda *a, **k: calls.append("spark") or {}
        A.fetch_stock_quote = lambda m: calls.append("chart")
        t0 = time.time()
        rows, took = A.fetch_stock_tickers(["AAPL"], budget=4.5)
        wall = time.time() - t0
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["p"], 337.76)
        self.assertEqual(rows[0]["v"], 146212118.0)
        self.assertEqual(calls, [], "45초 안의 스냅샷은 야후에 다시 묻지 않는다")
        self.assertLess(took, 0.5)
        self.assertLess(wall, 0.5)

    # ── 3. 없는 종목은 spark 로 한꺼번에 ─────────────────────
    def test_cold_symbols_are_batched_with_spark_in_chunks(self):
        batches = []
        lock = __import__("threading").Lock()

        def fake_spark(symbols, timeout=None):
            with lock:
                batches.append(list(symbols))
            return {s: {"m": s, "p": 10.0, "r": 0.01, "t": 1.0} for s in symbols}

        A._spark_rows_safe = fake_spark
        chart_calls = []
        A.fetch_stock_quote = lambda m: chart_calls.append(m) or None
        syms = ["S%02d" % i for i in range(24)]
        rows, took = A.fetch_stock_tickers(syms, budget=4.5)
        self.assertEqual([r["m"] for r in rows], syms)
        expect_batches = (24 + A.STK_SPARK_CHUNK - 1) // A.STK_SPARK_CHUNK
        self.assertEqual(len(batches), expect_batches, "24종 → spark 상한(20) 안에서 묶음")
        self.assertTrue(all(len(b) <= A.STK_SPARK_CHUNK for b in batches))
        self.assertEqual(chart_calls, [], "spark 가 다 채우면 종목별 chart 는 부르지 않는다")

    def test_missing_symbols_are_filled_by_chart_fallback(self):
        A._spark_rows_safe = lambda *a, **k: {"AAA": {"m": "AAA", "p": 1.0, "r": 0.0, "t": 1.0}}
        A.fetch_stock_quote = lambda m: {"m": m, "p": 5.0, "r": 0.02, "v": 77.0, "t": 9.0}
        rows, took = A.fetch_stock_tickers(["AAA", "BBB"], budget=2.0)
        self.assertEqual([r["m"] for r in rows], ["AAA", "BBB"])
        self.assertEqual(rows[1]["v"], 77.0)
        # chart 로 채운 값도 스냅샷에 남는다 — 다음엔 즉시 응답
        calls = []
        A._spark_rows_safe = lambda *a, **k: calls.append(1) or {}
        A.fetch_stock_quote = lambda m: calls.append(2) or None
        rows2, _ = A.fetch_stock_tickers(["BBB"], budget=1.0)
        self.assertEqual(len(rows2), 1)
        self.assertEqual(calls, [])

    # ── 4. 실패해도 '—'로 고착되지 않는다 ─────────────────────
    def test_stale_snapshot_is_returned_when_yahoo_fails(self):
        A._stk_snap_put({"m": "AAPL", "p": 300.0, "r": 0.01, "v": 12.0, "t": 1.0})
        self.backdate("AAPL", 300)          # 45초 지나 오래된 스냅샷
        A._spark_rows_safe = lambda *a, **k: {}

        def fail(m):
            raise RuntimeError("yahoo down")

        A.fetch_stock_quote = fail
        rows, took = A.fetch_stock_tickers(["AAPL", "ZZZZ"], budget=1.0)
        self.assertEqual([r["m"] for r in rows], ["AAPL"])
        self.assertEqual(rows[0]["p"], 300.0)

    def test_snapshot_older_than_stale_window_is_dropped(self):
        A._stk_snap_put({"m": "AAPL", "p": 300.0, "r": 0.01, "t": 1.0})
        self.backdate("AAPL", A.STK_SNAP_STALE + 60)
        A._spark_rows_safe = lambda *a, **k: {}

        def fail(m):
            raise RuntimeError("yahoo down")

        A.fetch_stock_quote = fail
        rows, took = A.fetch_stock_tickers(["AAPL"], budget=1.0)
        self.assertEqual(rows, [])

    def test_stale_snapshot_answers_instantly_then_refreshes_in_background(self):
        A._stk_snap_put({"m": "AAPL", "p": 330.0, "r": 0.01, "v": 146212118.0,
                         "n": "Apple Inc.", "c": "USD", "t": 1.0})
        self.backdate("AAPL", 120)          # 45초 지나 오래된 스냅샷
        A._spark_rows_safe = lambda syms, timeout=None: {
            "AAPL": {"m": "AAPL", "p": 337.76, "r": 0.027, "t": 2.0}}
        t0 = time.time()
        rows, took = A.fetch_stock_tickers(["AAPL"], budget=4.5)
        wall = time.time() - t0
        # 지난 값을 기다리지 않고 바로 돌려준다(stale-while-revalidate)
        self.assertEqual(rows[0]["p"], 330.0)
        self.assertEqual(rows[0]["v"], 146212118.0)
        self.assertLess(wall, 0.5)
        # 뒤에서 새 값으로 바뀌고, 거래량·이름은 이전 스냅샷에서 이어 받는다
        new_row = None
        for _ in range(100):
            new_row, _age = A._stk_snap_get("AAPL")
            if new_row and new_row.get("p") == 337.76:
                break
            time.sleep(0.02)
        self.assertIsNotNone(new_row)
        self.assertEqual(new_row["p"], 337.76)
        self.assertEqual(new_row["v"], 146212118.0)
        self.assertEqual(new_row["n"], "Apple Inc.")
        # 이제는 45초 안의 새 값이라 즉시 응답
        rows2, took2 = A.fetch_stock_tickers(["AAPL"], budget=4.5)
        self.assertEqual(rows2[0]["p"], 337.76)

    def test_slow_spark_is_skipped_after_grace_and_circuit_breaks(self):
        orig_grace = A.STK_SPARK_GRACE
        A.STK_SPARK_GRACE = 0.25
        spark_calls = []

        def slow_spark(symbols, timeout=None):
            spark_calls.append(list(symbols))
            time.sleep(0.6)                     # Yahoo 가 spark 를 늦출 때
            return {s: {"m": s, "p": 99.0, "r": 0.09, "t": 1.0} for s in symbols}

        A._spark_rows_safe = slow_spark
        A.fetch_stock_quote = lambda m: {"m": m, "p": 5.0, "r": 0.02, "v": 77.0, "t": 9.0}
        try:
            t0 = time.time()
            rows, took = A.fetch_stock_tickers(["AAA"], budget=4.5)
            wall = time.time() - t0
            # 4.5초를 통으로 기다리지 않고 1초 안팎에 chart 값으로 돌아온다
            self.assertEqual([r["m"] for r in rows], ["AAA"])
            self.assertEqual(rows[0]["p"], 5.0)
            self.assertLess(wall, 1.5)
            self.assertEqual(A._STK_SPARK_STATE["fails"], 1)
            self.assertEqual(A._STK_SPARK_STATE["down_until"], 0.0)
            # 한 번 더 늦으면 3분 동안 spark 를 건넌다(회로 차단)
            rows2, _ = A.fetch_stock_tickers(["BBB"], budget=4.5)
            self.assertEqual([r["m"] for r in rows2], ["BBB"])
            self.assertGreater(A._STK_SPARK_STATE["down_until"], time.time())
            n_before = len(spark_calls)
            rows3, _ = A.fetch_stock_tickers(["CCC"], budget=4.5)
            self.assertEqual([r["m"] for r in rows3], ["CCC"])
            self.assertEqual(len(spark_calls), n_before, "회로가 열리면 spark 를 부르지 않는다")
        finally:
            A.STK_SPARK_GRACE = orig_grace

    def test_big_batch_does_not_storm_yahoo_chart_when_spark_fails(self):
        A._spark_rows_safe = lambda *a, **k: {}
        chart_calls = []
        A.fetch_stock_quote = lambda m: chart_calls.append(m) or {"m": m, "p": 1.0, "r": 0.0, "v": 1.0, "t": 1.0}
        big = ["B%03d" % i for i in range(60)]
        rows, took = A.fetch_stock_tickers(big, budget=1.5)
        self.assertGreater(len(big), A.STK_CHART_MAX)
        self.assertEqual(chart_calls, [], "인기주 110종 같은 큰 묶음은 chart 로 폭주하지 않는다")
        self.assertEqual(rows, [])
        # 작은 묶음(보이는 줄 19~24종)은 chart 보충을 한다
        small = ["S%02d" % i for i in range(8)]
        rows2, took2 = A.fetch_stock_tickers(small, budget=2.0)
        self.assertEqual([r["m"] for r in rows2], small)
        self.assertEqual(sorted(chart_calls), sorted(small))
        # chart 보충은 전체 합쳐 STK_CHART_PAR 개까지만 동시에
        self.assertLessEqual(A.STK_CHART_PAR, 8)
        self.assertIsNotNone(A._STK_CHART_SEM)

    # ── 5. API 예산·상한 ────────────────────────────────────
    def test_api_stock_tickers_uses_short_budget_and_caps_symbols(self):
        seen = {}

        def fake(syms, budget=8.0):
            seen["syms"] = list(syms)
            seen["budget"] = budget
            return [{"m": s, "p": 1.0, "r": 0.0} for s in syms], 0.02

        A.fetch_stock_tickers = fake
        raw = ",".join("S%03d" % i for i in range(140))
        r = CLIENT.get("/api/stock-tickers?markets=" + raw)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(seen["syms"]), 120)
        self.assertEqual(seen["budget"], A.STK_TICKERS_BUDGET)
        self.assertLessEqual(A.STK_TICKERS_BUDGET, 5.0, "예전 8초를 기다리지 않는다")


class StockListFrontendTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def body(self, fn_name):
        i = self.html.index("function " + fn_name + "(")
        j = self.html.index("{", self.html.index(")", i))
        depth = 0
        for k in range(j, len(self.html)):
            if self.html[k] == "{":
                depth += 1
            elif self.html[k] == "}":
                depth -= 1
                if depth == 0:
                    return self.html[j:k + 1]
        self.fail("function %s not balanced" % fn_name)

    # ── 1. 보이는 줄 시세 — 병렬 요청·실패 백오프·재시도 ──────────
    def test_visible_quotes_request_parallel_with_failure_backoff(self):
        fn = self.body("loadVisibleQuotes")
        self.assertNotIn("if (S.visBusy) return;", fn)
        self.assertIn("VIS_PAR", fn)
        self.assertIn("S.qWait[m]", fn)
        self.assertIn("need.length < WATCH_QN", fn)
        self.assertIn("api('api/stock-tickers?markets='", fn)
        self.assertIn("applyQuotes(d)", fn)
        self.assertIn("markQuoteFail(m)", fn)
        self.assertIn("S.qFail[m]", fn)
        self.assertIn("S.visTimer", fn)
        self.assertIn("loadVisibleQuotes()", fn)
        # 받은 지 60초 안 된 값은 다시 요청하지 않는다
        self.assertIn("VIS_QTTL", fn)
        self.assertIn("S.qAt[m]", fn)
        f = self.body("markQuoteFail")
        self.assertIn("Math.pow(2, n - 1)", f)
        self.assertIn("Math.min(15000", f)
        self.assertIn("var VIS_PAR = 3", self.html)
        self.assertIn("var VIS_QTTL = 60000", self.html)

    def test_scroll_and_poll_reload_newly_visible_rows(self):
        scroll = self.body("onWatchScroll")
        self.assertIn("nearWatchBottom()", scroll)
        self.assertIn("drawWatchRows(WATCH_CHUNK)", scroll)
        # 이미 그려 둔 줄 사이로 스크롤해 새로 보이는 줄도 시세를 받는다
        self.assertIn("else loadVisibleQuotes();", scroll)
        # 열어 둔 목록의 보이는 줄은 60초가 지나면 주기적으로 다시 받는다
        self.assertIn("if (document.body.dataset.sheet === 'sheet-watch') { S.visChain = 0; loadVisibleQuotes(); }",
                      self.html)

    # ── 2. 마지막 주식 시세 저장·복원 ─────────────────────────
    def test_stock_quote_snapshot_persisted_and_hydrated(self):
        self.assertIn("var STQ_KEY = 'cc2:stkq';", self.html)
        self.assertIn("S.flags = loadFlags();\n    loadStockQuoteSnap();", self.html)
        hyd = self.body("loadStockQuoteSnap")
        self.assertIn("LSget(STQ_KEY, null)", hyd)
        self.assertIn("isCrypto(m)", hyd)
        self.assertIn("S.quotes[m] =", hyd)
        save = self.body("saveStockQuoteSnap")
        self.assertIn("LSset(STQ_KEY, out)", save)
        self.assertIn("STQ_MAX", save)
        aq = self.body("applyQuotes")
        self.assertIn("S.qAt[q.m] = Date.now()", aq)
        self.assertIn("saveStockQuoteSnap()", aq)
        # 빠른 배치 응답에 빠진 거래량·이름은 이전 값으로 남긴다
        self.assertIn("if (q.v === undefined && old.v !== undefined) q.v = old.v;", aq)
        self.assertIn("if (!q.n && old.n) q.n = old.n;", aq)

    def test_rows_show_symbol_in_name_and_volume_in_its_own_column(self):
        # 2026-12-24 4열 정렬 헤더 개편: 이름 아래 둘째 줄은 심볼만 두고, 거래금액은 data-v 칸에 따로 그린다.
        # 시세가 없거나 거래금액이 비면 '—' (예전처럼 이름 줄에 '심볼 · 거래금액'으로 붙이지 않는다).
        draw = self.body("drawWatchRows")
        self.assertIn("'</b><span class=\"mono\">' + esc(r.m) + '</span></div></div>'", draw)
        self.assertIn("(q && num(q.v) !== null) ? fmtQvolCell(r.m, num(q.v)) : '—'", draw)
        self.assertNotIn("' · ' + esc(fmtQvol(r.m, num(q.v)))", draw)
        upd = self.body("updateWatchQuotes")
        self.assertIn("num(q.v) !== null ? fmtQvolCell(m, num(q.v)) : '—'", upd)

    # ── 3. 좌·우 스와이프 탭 전환 ─────────────────────────────
    def test_swipe_constants_and_direction(self):
        self.assertIn("var WTSW_DX = 56;", self.html)
        self.assertIn("var WTSW_RATIO = 1.4;", self.html)
        sw = self.body("swipeWatchTab")
        self.assertIn("var to = order[i + (dir > 0 ? 1 : -1)];", sw)
        self.assertIn("setWatchTab(to)", sw)
        self.assertIn("revealActiveTab();", sw)
        self.assertIn("scrollIntoView", sw)
        self.assertIn("classList.add(dir > 0 ? 'tab-swipe-l' : 'tab-swipe-r')", sw)
        self.assertIn("swipe-hit", sw)
        # 스와이프 피드백에 새 문구를 만들지 않는다(5개 언어 사전 그대로)
        self.assertNotIn("toast(", sw)

    def test_set_watch_tab_is_shared_with_tab_click(self):
        st = self.body("setWatchTab")
        self.assertIn("syncWatchChips();", st)
        self.assertIn("renderWatch();", st)
        self.assertIn("loadTabQuotes();", st)
        self.assertIn("loadAllQuotes();", st)
        self.assertIn("if (L.watch.tab !== 'watch' && L.watch.sort === 'manual') L.watch.sort = 'vol';", st)
        self.assertIn("setWatchTab(b.getAttribute('data-tab'), true);", self.html)
        self.assertIn("bindWatchSwipe();", self.html)
        tabs = self.body("watchSwipeTabs")
        self.assertIn("querySelectorAll('[data-tab]')", tabs)

    def test_swipe_gesture_guards_against_scroll_tabs_and_drag(self):
        b = self.body("bindWatchSwipe")
        self.assertIn("pointerdown", b)
        self.assertIn("pointermove", b)
        self.assertIn("pointerup", b)
        self.assertIn("pointercancel", b)
        self.assertIn("setPointerCapture", b)
        self.assertIn("releasePointerCapture", b)
        # 손가락·펜만(PC 마우스는 탭 클릭)
        self.assertIn("ev.pointerType === 'mouse'", b)
        # 순서 바꾸기 끌기 중에는 넘기지 않는다
        self.assertIn("if (DRG.on) return;", b)
        self.assertIn("if (WTSW.axis !== 'x' || DRG.on) return;", b)
        # 탭 줄(가로 스크롤 영역)·입력창·끌기 핸들은 제외
        self.assertIn("tg.closest('#wTabs, input, textarea, select, [data-tabs-scroll], [data-drag]')", b)
        # 방향 판정 — 가로가 세로의 1.4배를 넘고 10px 이상 움직여야 수평 손짓
        self.assertIn("Math.abs(dx) > Math.abs(dy) * WTSW_RATIO && Math.abs(dx) >= 12", b)
        self.assertIn("WTSW.axis = 'y'; WTSW.on = false;", b)
        self.assertIn("cancelLongPress();", b)
        # 왼쪽으로 밀면 다음 탭, 오른쪽으로 밀면 이전 탭
        self.assertIn("Math.abs(dx) < WTSW_DX || Math.abs(dx) <= Math.abs(dy) * WTSW_RATIO", b)
        self.assertIn("swipeWatchTab(dx < 0 ? 1 : -1);", b)
        # 세로 스크롤은 브라우저에 맡긴다
        self.assertIn("#wList{touch-action:pan-y;}", self.html)

    def test_swipe_feedback_animation_css(self):
        self.assertIn("#wList.tab-swipe-l{animation:wSwipeL .22s ease-out;}", self.html)
        self.assertIn("#wList.tab-swipe-r{animation:wSwipeR .22s ease-out;}", self.html)
        self.assertIn("@keyframes wSwipeL", self.html)
        self.assertIn("@keyframes wSwipeR", self.html)
        self.assertIn(".wrow #wTabs button.swipe-hit{animation:wTabHit .22s ease-out;}", self.html)
        self.assertIn("@keyframes wTabHit", self.html)
        # 색은 테마 변수를 쓰지 않는 투명도·이동만 — 다크/라이트 모두 그대로 보인다
        i = self.html.index("@keyframes wSwipeL")
        seg = self.html[i:i + 260]
        self.assertNotIn("color", seg.split("}")[0])

    def test_qa_watch_hooks_exposed_only_for_qa(self):
        i = self.html.index("function qaHooks()")
        seg = self.html[i:i + 600]
        self.assertIn("if (window.CC_NOTRACK !== 'qa') return;", seg)
        self.assertIn("watch: {", self.html)
        self.assertIn("stats: function () {", self.body("qaHooks"))

    def test_tabs_unchanged_for_five_languages(self):
        tabs = self.html[self.html.index('id="wTabs"'):]
        tabs = tabs[:tabs.index("</div>")]
        for tab in ("watch", "all", "crypto", "us", "kr", "jp", "tw", "es", "idx"):
            self.assertIn('data-tab="%s"' % tab, tabs)

    # ── 4. 배포본 동기화 ────────────────────────────────────
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart 사본 없음")
        self.assertEqual(read(WEB_INDEX), self.html, "web-chart/index.html 이 원본과 다릅니다")


if __name__ == "__main__":
    unittest.main()
