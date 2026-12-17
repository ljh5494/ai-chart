"""전 종목(한·미·일·대만) 목록과 서랍 점진 렌더링·보이는 구간 시세 지연 로딩 검증(2026-12-16).

    python3 -m unittest discover -s tests -v

서버 쪽은 Flask 테스트 클라이언트로, 화면 쪽은 index.html 의 실제 함수 본문을 잘라 확인한다.
네트워크(거래소·야후)는 부르지 않는다.
"""
import gzip
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

_TMP = tempfile.mkdtemp(prefix="catalog-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
sys.path.insert(0, ROOT)
A = importlib.import_module("app")
CLIENT = A.app.test_client()
INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(ROOT, "..", "..", "web-chart", "index.html")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class CatalogDataTest(unittest.TestCase):
    def setUp(self):
        self.doc = json.load(open(os.path.join(ROOT, "data", "stocks_catalog.json"), encoding="utf-8"))
        self.rows = self.doc["rows"]

    def test_every_market_is_present_in_real_numbers(self):
        counts = {}
        for r in self.rows:
            counts[r[2]] = counts.get(r[2], 0) + 1
        # 실제 상장사 수 규모(한국 2,600여 · 미국 5,700여 · 일본 3,400여 · 대만 1,900여)
        self.assertGreater(counts.get("kr", 0), 2000, counts)
        self.assertGreater(counts.get("us", 0), 4000, counts)
        self.assertGreater(counts.get("jp", 0), 3000, counts)
        self.assertGreater(counts.get("tw", 0), 1500, counts)
        self.assertGreater(len(self.rows), 12000)

    def test_every_symbol_passes_stock_regex(self):
        for r in self.rows:
            self.assertRegex(r[0], A.STOCK_RE, r)
            self.assertLessEqual(len(r[0]), 20, r)

    def test_popular_rows_come_first_and_are_not_duplicated(self):
        pop = [row["m"] for row in A.STOCK_POPULAR]
        self.assertEqual([r[0] for r in self.rows[:len(pop)]], pop)
        self.assertEqual(len(pop), len(set(pop)))
        syms = [r[0] for r in self.rows]
        self.assertEqual(len(syms), len(set(syms)), "중복 심볼")

    def test_app_catalog_is_popular_plus_data_file(self):
        self.assertEqual(len(A.STOCKS), len(self.rows))
        self.assertGreater(A.CATALOG_ADDED, 12000)
        for row in A.STOCKS:
            self.assertIn("kind", row)
            self.assertTrue(row["k"])


class CatalogApiTest(unittest.TestCase):
    def test_load_sends_popular_only_and_reports_total(self):
        d = CLIENT.get("/api/load").get_json()
        self.assertEqual(len(d["stocks"]), len(A.STOCK_POPULAR))
        self.assertEqual(d["stock_total"], len(A.STOCKS))
        self.assertGreater(d["stock_groups"]["kr"], 2000)
        self.assertGreater(d["stock_groups"]["us"], 4000)
        self.assertGreater(d["stock_groups"]["jp"], 3000)
        self.assertGreater(d["stock_groups"]["tw"], 1500)
        # 초기 응답이 목록 때문에 커지지 않는다(인기주만)
        self.assertLess(len(json.dumps(d["stocks"])), 40000)

    def test_stock_catalog_route_is_compact_and_gzipped(self):
        plain = CLIENT.get("/api/stock-catalog")
        self.assertEqual(plain.status_code, 200)
        gz = CLIENT.get("/api/stock-catalog", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(gz.headers.get("Content-Encoding"), "gzip")
        self.assertLess(len(gz.data), len(plain.data) * 0.5)
        doc = json.loads(gzip.decompress(gz.data))
        self.assertEqual(doc["n"], len(A.STOCKS))
        self.assertEqual(len(doc["rows"]), len(A.STOCKS))
        # 3항 배열(심볼·이름·종류)로만 내려간다
        first = doc["rows"][0]
        self.assertEqual(len(first), 3)
        self.assertEqual(first[0], A.STOCK_POPULAR[0]["m"])

    def test_stock_tickers_still_answers_for_catalog_symbols(self):
        # 서버는 캐시에 없는 심볼도 24개 배치로 받아 준다(야후 호출은 갈아 끼운다).
        calls = []

        def fake(syms, budget=8.0):
            calls.append(list(syms))
            return [{"m": s, "p": 1.0, "r": 0.0} for s in syms], 0.01

        old = A.fetch_stock_tickers
        A.fetch_stock_tickers = fake
        try:
            r = CLIENT.get("/api/stock-tickers?markets=005930.KS,2330.TW,7203.T,6488.TWO,NVDA")
            self.assertEqual(r.status_code, 200)
            self.assertEqual([q["m"] for q in r.get_json()["q"]],
                             ["005930.KS", "2330.TW", "7203.T", "6488.TWO", "NVDA"])
            self.assertEqual(len(calls[0]), 5)
        finally:
            A.fetch_stock_tickers = old


class ProgressiveRenderTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def body(self, fn_name):
        i = self.html.index('function ' + fn_name + '(')
        j = self.html.index('{', self.html.index(')', i))
        depth = 0
        for k in range(j, len(self.html)):
            if self.html[k] == '{':
                depth += 1
            elif self.html[k] == '}':
                depth -= 1
                if depth == 0:
                    return self.html[j:k + 1]
        self.fail('function %s not balanced' % fn_name)

    def test_render_watch_draws_only_first_chunk(self):
        fn = self.body('renderWatch')
        self.assertIn('L.watch.view = arr', fn)
        self.assertIn('L.watch.drawn = 0', fn)
        self.assertIn('drawWatchRows(', fn)
        # 전 종목을 한 번에 for 문으로 돌지 않는다
        self.assertNotIn('for (var i = 0; i < arr.length; i++) {', fn)

    def test_chunk_size_is_sixty_and_appends(self):
        self.assertIn('var WATCH_CHUNK = 60', self.html)
        fn = self.body('drawWatchRows')
        self.assertIn("el.wList.insertAdjacentHTML('beforeend', html)", fn)
        self.assertIn('L.watch.drawn = to', fn)
        self.assertIn('loadVisibleQuotes()', fn)

    def test_scroll_appends_next_chunk(self):
        fn = self.body('onWatchScroll')
        self.assertIn('nearWatchBottom()', fn)
        self.assertIn('drawWatchRows(WATCH_CHUNK)', fn)
        self.assertIn('el.wList.addEventListener(\'scroll\', onWatchScroll', self.html)

    def test_visible_rows_load_quotes_twenty_four_at_a_time(self):
        self.assertIn('var WATCH_QN = 24', self.html)
        fn = self.body('loadVisibleQuotes')
        self.assertIn('S.qWait[m]', fn)
        self.assertIn('need.length < WATCH_QN', fn)
        self.assertIn("api('api/stock-tickers?markets='", fn)
        self.assertIn('applyQuotes(d)', fn)
        # 실패해도 다음 묶음을 이어서 받는다
        self.assertIn('loadVisibleQuotes()', fn)

    def test_sort_keeps_unloaded_rows_at_the_back(self):
        fn = self.body('renderWatch')
        self.assertIn("if (ra === null) return 1;", fn)
        self.assertIn("if (rb === null) return -1;", fn)

    def test_catalog_is_merged_after_first_paint(self):
        fn = self.body('loadStockCatalog')
        self.assertIn("api('api/stock-catalog')", fn)
        self.assertIn('S.stocks.push(', fn)
        self.assertIn('S.mmap[m] =', fn)
        boot = self.html[self.html.index('setTimeout(function () { loadStockCatalog(); }'):]
        self.assertTrue(boot[:80].startswith('setTimeout(function () { loadStockCatalog(); }'))
        # 한 번 실패해도 포기하지 않고 다시 받아 본다(배포 직후 502·느린 회선)
        self.assertIn('setTimeout(function () { loadStockCatalog(); }, 4000 * S.catalogTries)', fn)
        # 서랍을 열 때 아직 안 왔으면 한 번 더
        self.assertIn('if (!S.catalogDone) loadStockCatalog();', self.html)

    def test_tab_labels_stay_light_without_counts(self):
        # 2026-12-17: 탭마다 붙던 종목 수 숫자를 뺐다(막대가 무거워 보이고 탭이 잘렸다).
        self.assertNotIn('data-cnt=', self.html)
        self.assertNotIn('id="wCnt"', self.html)
        self.assertNotIn('id="wAll"', self.html)
        self.assertIn('function renderTabCounts()', self.html)
        for tab in ('kr', 'us', 'jp', 'tw'):
            self.assertIn('data-tab="%s"' % tab, self.html)


class WebChartSyncTest(unittest.TestCase):
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), read(INDEX), 'web-chart/index.html 이 원본과 다릅니다')


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
