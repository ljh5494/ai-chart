"""📰 /api/news 종목 뉴스 폴백 · 502 제거 (2027-01-01).

사용자 신고: 차트핑에서 "뉴스가 안불러와져".
라이브 원인: Yahoo 뉴스 검색이 심볼만으로는 기사를 0건 주는 시장(대만 .TW·홍콩 .HK·
  코스닥 지수 ^KQ11·통화쌍 USDJPY=X)에서 /api/news 가 502 를 냈고, Cloudflare 가 5xx
  본문을 지워 화면엔 '뉴스를 불러오지 못했어요 · HTTP 502' 만 떴다.

고친 것:
  · fetch_stock_news: 심볼 → 영어 정식명 → 통화쌍(USD/JPY) → 대표 시장 검색어(^KQ11→Korea)
    순서로 더 찾아본다. 직접 찾은 기사 rel=1, 대신 끌어온 시황 rel=0.
  · /api/news: 주식 뉴스가 하나도 없어도 502 대신 200 + 빈 목록.
    코인 RSS 가 안 열려도 502 대신 200 + error='news_unavailable'.
  · 화면(loadAiNews·anLoadNews): error 필드를 오류 안내 + 다시 시도로 보여 준다.

네트워크를 부르지 않는다 — Yahoo/Naver 함수를 갈아 끼운다.
"""
import importlib
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="news-fallback-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
A = importlib.import_module("app")
CLIENT = A.app.test_client()

with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as _fp:
    HTML = _fp.read()


def yf_item(i):
    return {
        "t": "기사 %d" % i,
        "s": "Wire",
        "u": "https://example.test/news/%d" % i,
        "at": 1798760000 - i * 60,
        "rel": 1,
    }


def clear_stock_cache(market):
    path = os.path.join(A.CACHE_DIR, "stknews_" + A._cache_slug(market) + ".json")
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


class FetchStockNewsFallbackTest(unittest.TestCase):
    def setUp(self):
        for m in ("2330.TW", "0700.HK", "USDJPY=X", "^KQ11", "005930.KS", "AAPL", "ZZZZZZ"):
            clear_stock_cache(m)

    def test_tw_stock_falls_back_to_longname(self):
        calls = []

        def fake_yf(query, limit=8):
            calls.append(query)
            if query == "Taiwan Semiconductor Manufacturing Company Limited":
                return [yf_item(i) for i in range(limit)]
            return []

        with mock.patch.object(A, "_yf_news", side_effect=fake_yf), \
                mock.patch.object(A, "_stock_longname", return_value="Taiwan Semiconductor Manufacturing Company Limited"):
            rows = A.fetch_stock_news("2330.TW", 10)
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["t"], "기사 0")
        self.assertTrue(all(r["rel"] == 1 for r in rows))     # 정식명으로 찾은 종목 기사 → 관련
        self.assertEqual(calls[0], "2330.TW")                  # 심볼을 먼저 시도
        self.assertIn("Taiwan Semiconductor Manufacturing Company Limited", calls)

    def test_hk_stock_and_jp_stock_use_longname(self):
        for market, name in (("0700.HK", "Tencent Holdings Limited"),):
            clear_stock_cache(market)
            with mock.patch.object(A, "_yf_news", side_effect=lambda q, limit=8: [yf_item(0)] if q == name else []), \
                    mock.patch.object(A, "_stock_longname", return_value=name):
                rows = A.fetch_stock_news(market, 10)
            self.assertEqual(len(rows), 1, market)
            self.assertEqual(rows[0]["rel"], 1, market)

    def test_fx_pair_query(self):
        self.assertEqual(A._fx_pair_query("USDJPY=X"), "USD/JPY")
        self.assertEqual(A._fx_pair_query("EURUSD=X"), "EUR/USD")
        self.assertEqual(A._fx_pair_query("KRW=X"), "")
        self.assertEqual(A._fx_pair_query("AAPL"), "")

    def test_usdjpy_fx_falls_back_to_slash_pair(self):
        calls = []

        def fake_yf(query, limit=8):
            calls.append(query)
            if query == "USD/JPY":
                return [yf_item(i) for i in range(limit)]
            return []

        with mock.patch.object(A, "_yf_news", side_effect=fake_yf), \
                mock.patch.object(A, "_stock_longname", return_value=None):
            rows = A.fetch_stock_news("USDJPY=X", 10)
        self.assertEqual(len(rows), 10)
        self.assertEqual(calls, ["USDJPY=X", "USD/JPY"])
        self.assertEqual(rows[0]["rel"], 1)

    def test_kosdaq_index_falls_back_to_market_proxy_with_rel0(self):
        calls = []

        def fake_yf(query, limit=8):
            calls.append(query)
            if query == "Korea":
                return [yf_item(0), yf_item(1)]
            return []

        with mock.patch.object(A, "_yf_news", side_effect=fake_yf), \
                mock.patch.object(A, "_stock_longname", return_value="Kosdaq Composite Index"):
            rows = A.fetch_stock_news("^KQ11", 10)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["rel"] == 0 for r in rows))      # 시장 시황은 '관련' 표시를 붙이지 않는다
        self.assertEqual(calls[-1], "Korea")
        self.assertEqual(A.STOCK_NEWS_MARKET_QUERY["^KQ11"], "Korea")

    def test_aapl_symbol_query_alone_is_enough(self):
        calls = []
        with mock.patch.object(A, "_yf_news", side_effect=lambda q, limit=8: calls.append(q) or [yf_item(i) for i in range(limit)]), \
                mock.patch.object(A, "_stock_longname", side_effect=AssertionError("정식명 조회까지 갈 필요 없음")):
            rows = A.fetch_stock_news("AAPL", 10)
        self.assertEqual(len(rows), 10)
        self.assertEqual(calls, ["AAPL"])

    def test_kr_stock_naver_first_then_kospi_proxy_rel0(self):
        naver = [{"t": "삼성전자 기사", "s": "네이버금융", "u": "https://n.news.naver.com/1", "at": 1798760000, "rel": 1}]

        def fake_yf(query, limit=8):
            if query == "KOSPI":
                return [yf_item(0), yf_item(1)]
            return []

        with mock.patch.object(A, "_naver_stock_news", return_value=naver), \
                mock.patch.object(A, "_yf_news", side_effect=fake_yf), \
                mock.patch.object(A, "_stock_longname", return_value=None):
            rows = A.fetch_stock_news("005930.KS", 10)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["rel"], 1)                    # 네이버 종목 뉴스
        self.assertTrue(all(r["rel"] == 0 for r in rows[1:]))  # KOSPI 시황 대체

    def test_result_is_cached_for_five_minutes(self):
        with mock.patch.object(A, "_yf_news", side_effect=lambda q, limit=8: [yf_item(0)]), \
                mock.patch.object(A, "_stock_longname", return_value=None):
            A.fetch_stock_news("ZZZZZZ", 10)
        with mock.patch.object(A, "_yf_news", side_effect=AssertionError("캐시를 써야 함")):
            rows = A.fetch_stock_news("ZZZZZZ", 10)
        self.assertEqual(len(rows), 1)


class NewsApiNo502Test(unittest.TestCase):
    def setUp(self):
        for m in ("ZZZZZZ", "2330.TW"):
            clear_stock_cache(m)

    def test_stock_with_no_news_returns_200_empty_items(self):
        with mock.patch.object(A, "_yf_news", return_value=[]), \
                mock.patch.object(A, "_stock_longname", return_value=None):
            r = CLIENT.get("/api/news?market=ZZZZZZ&symbol=ZZZZZZ&limit=10&qa=1")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["items"], [])
        self.assertNotIn("error", body)
        self.assertEqual(body["market"], "ZZZZZZ")

    def test_stock_news_exception_returns_200_empty_items(self):
        with mock.patch.object(A, "fetch_stock_news", side_effect=RuntimeError("boom")):
            r = CLIENT.get("/api/news?market=2330.TW&symbol=2330&limit=10&qa=1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["items"], [])

    def test_tw_stock_returns_fallback_items_200(self):
        def fake_yf(query, limit=8):
            if query == "Taiwan Semiconductor Manufacturing Company Limited":
                return [yf_item(i) for i in range(limit)]
            return []

        with mock.patch.object(A, "_yf_news", side_effect=fake_yf), \
                mock.patch.object(A, "_stock_longname", return_value="Taiwan Semiconductor Manufacturing Company Limited"):
            r = CLIENT.get("/api/news?market=2330.TW&symbol=2330&limit=10&qa=1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()["items"]), 10)

    def test_crypto_feed_down_returns_200_error_field(self):
        with mock.patch.object(A, "fetch_news_all", side_effect=RuntimeError("rss down")):
            r = CLIENT.get("/api/news?market=OKX:BTCUSDT&symbol=BTC&limit=10&qa=1")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["error"], "news_unavailable")
        self.assertEqual(body["items"], [])

    def test_crypto_ok_still_works(self):
        payload = {"i": [{"t": "비트코인 5만달러 돌파", "s": "블록미디어", "u": "https://example.test/btc",
                          "at": 1798760000}], "ts": 1798760000}
        with mock.patch.object(A, "fetch_news_all", return_value=payload):
            r = CLIENT.get("/api/news?market=OKX:BTCUSDT&symbol=BTC&limit=10&qa=1")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["rel"], 1)

    def test_no_route_branch_calls_fail_502_for_news(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        i = src.index("@app.get(\"/api/news\")")
        j = src.index("\n\n\n", i)
        block = src[i:j]
        self.assertNotIn("_fail(", block)
        self.assertIn("error=\"news_unavailable\"", block)


class ClientErrorHandlingTest(unittest.TestCase):
    def _body(self, name):
        i = HTML.index("function " + name + "(")
        j = HTML.index("{", i)
        depth = 0
        for k in range(j, len(HTML)):
            if HTML[k] == "{":
                depth += 1
            elif HTML[k] == "}":
                depth -= 1
                if depth == 0:
                    return HTML[i:k + 1]
        raise AssertionError(name)

    def test_ai_news_handles_error_field(self):
        b = self._body("loadAiNews")
        self.assertIn("if (j.error)", b)
        self.assertIn("news_unavailable", b)
        self.assertIn("뉴스 서버가 잠시 응답하지 않아요", b)

    def test_analysis_news_handles_error_field(self):
        b = self._body("anLoadNews")
        self.assertIn("j.error", b)
        self.assertIn("news_unavailable", b)
        # 기존 호출 줄은 그대로(다른 테스트가 이 문자열을 확인한다)
        self.assertIn("api('api/news?market=' + encodeURIComponent(m) + '&symbol=' + encodeURIComponent(base) + '&limit=10')", b)

    def test_analysis_news_empty_items_still_has_empty_state(self):
        b = self._body("anNewsHtml")
        self.assertIn("지금은 이 종목 관련 기사가 없어요.", b)
        self.assertIn("news-refresh", b)

    def test_fallback_news_marked_not_related_uses_existing_ui(self):
        # rel=0 이면 '관련' 배지를 붙이지 않는다(기존 렌더링 그대로).
        b = self._body("anNewsHtml")
        self.assertRegex(b, re.escape("var rel = !!(it && it.rel);"))


if __name__ == "__main__":
    unittest.main()
