"""미국 10년물 국채선물(ZN=F)·미국 10년물 국채금리(^TNX) 추가 검증.

2026-12-17 지수(idx) 카테고리에 넣은 두 종목을 본다.
  1) 종목 목록·네 언어 이름(한국어·영어·일본어·번체)·검색 키워드
  2) '=' 가 들어간 Yahoo 심볼(ZN=F)의 종류 판별·심볼 검사·캔들/시세 API 동작(URL 인코딩 포함)
  3) 검색(/api/search, 화면 서랍)에서 10년물·국채·선물·금리·ZN=F·TNX 로 찾힘
  4) 가격 표기 — 선물은 소수 셋째 자리, 금리는 셋째 자리 + '%'
"""
import importlib
import json
import os
import re
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="us10y-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
INDEX = os.path.join(ROOT, "index.html")

A = importlib.import_module("app")
CLIENT = A.app.test_client()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def js_func_body(html, name):
    """function name(...) { ... } 본문을 괄호 짝으로 잘라 온다."""
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\([^)]*\)\s*{', html)
    if not m:
        raise AssertionError("함수를 찾지 못했습니다: " + name)
    i = m.end()
    depth = 1
    while i < len(html) and depth:
        c = html[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c in "'\"`":
            q = c
            i += 1
            while i < len(html):
                if html[i] == "\\":
                    i += 2
                    continue
                if html[i] == q:
                    break
                i += 1
        i += 1
    return html[m.end():i]


NAMES = {
    "ZN=F": {
        "k": "미국 10년물 국채선물",
        "e": "US 10Y T-Note Futures",
        "j": "米国10年国債先物",
        "z": "美國10年期公債期貨",
    },
    "^TNX": {
        "k": "미국 10년물 국채금리",
        "e": "US 10Y Treasury Yield",
        "j": "米国10年債利回り",
        "z": "美國10年期公債殖利率",
    },
}


def fake_yf_get(calls):
    """야후 차트 응답을 흉내 낸다. 실제 경로(인코딩 포함)는 calls 에 남긴다."""
    now = 1797470000

    def _get(path, params, timeout=5.0):
        calls.append((path, dict(params or {})))
        ts = [now - 3600 * (119 - i) for i in range(120)]
        base = 106.0 if "ZN" in path else 4.8
        step = 0.01 if "ZN" in path else 0.001
        closes = [round(base + step * (i % 7), 6) for i in range(120)]
        q = {
            "open": closes,
            "high": [c + 0.02 for c in closes],
            "low": [c - 0.02 for c in closes],
            "close": closes,
            "volume": [100] * 120,
        }
        return {"chart": {"result": [{
            "timestamp": ts, "indicators": {"quote": [q]},
            "meta": {"symbol": path.rsplit("/", 1)[-1], "currency": "USD"},
        }], "error": None}}

    return _get


class ListAndNamesTest(unittest.TestCase):
    def test_both_symbols_in_idx_group(self):
        for sym in NAMES:
            row = A.STOCK_MAP.get(sym)
            self.assertIsNotNone(row, sym)
            self.assertEqual(row["kind"], "idx", sym)
            self.assertEqual(A.kind_of(sym), "idx", sym)
            self.assertEqual(row.get("q"), None)   # 코인 필드(q)가 붙지 않는다
            self.assertIn(row, A.STOCK_POPULAR)

    def test_four_language_names(self):
        for sym, names in NAMES.items():
            row = A.STOCK_MAP[sym]
            for lang, want in names.items():
                self.assertEqual(row[lang], want, "%s %s" % (sym, lang))

    def test_stock_regex_accepts_symbols(self):
        for sym in NAMES:
            self.assertRegex(sym, A.STOCK_RE)

    def test_catalog_matches_popular(self):
        """data/stocks_catalog.json 맨 앞(인기주)에 두 종목이 들어 있고 중복은 없다."""
        doc = json.load(open(os.path.join(ROOT, "data", "stocks_catalog.json"), encoding="utf-8"))
        pop = [r["m"] for r in A.STOCK_POPULAR]
        self.assertEqual([r[0] for r in doc["rows"][:len(pop)]], pop)
        self.assertEqual(doc["popular"], len(pop))
        syms = [r[0] for r in doc["rows"]]
        self.assertEqual(len(syms), len(set(syms)))
        for sym in NAMES:
            self.assertIn(sym, syms)
        self.assertEqual(doc["counts"]["idx"], 13)   # 2026-12-17 스페인·중남미 지수 4종 추가(^IBEX·^MXX·^BVSP·^MERV)
        self.assertEqual(doc["counts"]["es"], 13)    # 스페인 7 + 중남미 6

    def test_stock_catalog_api_has_symbols(self):
        doc = json.loads(CLIENT.get("/api/stock-catalog").data)
        by = {r[0]: r for r in doc["rows"]}
        for sym in NAMES:
            self.assertIn(sym, by)
            self.assertEqual(by[sym][2], "idx")


class ApiTest(unittest.TestCase):
    def test_load_sends_new_symbols_with_language_names(self):
        old = A.fetch_markets
        A.fetch_markets = lambda: []
        try:
            res = CLIENT.get("/api/load")
        finally:
            A.fetch_markets = old
        self.assertEqual(res.status_code, 200, res.data[:200])
        d = res.get_json()
        rows = {r["m"]: r for r in d["stocks"]}
        for sym, names in NAMES.items():
            self.assertIn(sym, rows)
            r = rows[sym]
            for lang, want in names.items():
                self.assertEqual(r[lang], want, "%s %s" % (sym, lang))
            self.assertTrue(r.get("kw"), "%s 검색 키워드가 비었습니다" % sym)
        self.assertEqual(d["stock_groups"]["idx"], 22)   # 지수 13(^IBEX·^MXX·^BVSP·^MERV 포함) + 원자재 4 + 환율 5
        self.assertEqual(d["stock_groups"]["es"], 13)    # 스페인 7 + 중남미 6

    def test_search_korean_keywords(self):
        old_mk, old_yf = A.fetch_markets, A._yf_search_quotes
        A.fetch_markets = lambda: []
        A._yf_search_quotes = lambda *a, **k: []
        try:
            for q in ("10년물", "국채", "선물", "금리", "ZN=F", "TNX"):
                items = CLIENT.get("/api/search?q=" + q).get_json()["items"]
                syms = [it["m"] for it in items]
                self.assertTrue(set(syms) & set(NAMES), "%s 검색 결과: %s" % (q, syms))
            # '선물' 은 선물만, '금리' 는 금리만
            fut = [it["m"] for it in CLIENT.get("/api/search?q=선물").get_json()["items"]]
            yld = [it["m"] for it in CLIENT.get("/api/search?q=금리").get_json()["items"]]
            self.assertIn("ZN=F", fut)
            self.assertNotIn("^TNX", fut)
            self.assertIn("^TNX", yld)
            self.assertNotIn("ZN=F", yld)
            # 다른 언어 이름으로도 찾힌다
            for q, sym in (("Treasury", "^TNX"), ("10Y T-Note", "ZN=F"),
                           ("国債", "ZN=F"), ("利回り", "^TNX"), ("公債", "^TNX")):
                syms = [it["m"] for it in CLIENT.get("/api/search?q=" + q).get_json()["items"]]
                self.assertIn(sym, syms, "%s 검색 결과: %s" % (q, syms))
        finally:
            A.fetch_markets, A._yf_search_quotes = old_mk, old_yf

    def test_search_result_carries_localized_names(self):
        old_mk, old_yf = A.fetch_markets, A._yf_search_quotes
        A.fetch_markets = lambda: []
        A._yf_search_quotes = lambda *a, **k: []
        try:
            items = CLIENT.get("/api/search?q=ZN=F").get_json()["items"]
            hit = [it for it in items if it["m"] == "ZN=F"][0]
            self.assertEqual(hit["e"], NAMES["ZN=F"]["e"])
            self.assertEqual(hit["j"], NAMES["ZN=F"]["j"])
            self.assertEqual(hit["z"], NAMES["ZN=F"]["z"])
        finally:
            A.fetch_markets, A._yf_search_quotes = old_mk, old_yf

    def test_candles_api_with_equals_and_caret(self):
        calls = []
        old = A._yf_get
        A._yf_get = fake_yf_get(calls)
        try:
            for sym, enc in (("ZN=F", "ZN%3DF"), ("^TNX", "%5ETNX")):
                calls.clear()
                r = CLIENT.get("/api/candles?market=%s&tf=1h&count=100" % sym)
                self.assertEqual(r.status_code, 200, "%s → %s" % (sym, r.data[:200]))
                d = r.get_json()
                self.assertEqual(d["market"], sym)
                self.assertEqual(d["kind"], "idx")
                self.assertEqual(d["quote"], "USD")
                self.assertEqual(len(d["candles"]), 100)
                self.assertTrue(all(len(c) == 6 for c in d["candles"]))
                self.assertEqual(d["candles"], sorted(d["candles"], key=lambda c: c[0]))
                self.assertTrue(any(enc in p for p, _ in calls), "%s 경로 인코딩: %s" % (sym, calls))
        finally:
            A._yf_get = old

    def test_stock_tickers_accepts_symbols(self):
        got = {}

        def fake(syms, budget=8.0):
            got["syms"] = list(syms)
            return [{"m": s, "p": 1.0, "r": 0.0} for s in syms], 0.01

        old = A.fetch_stock_tickers
        A.fetch_stock_tickers = fake
        try:
            r = CLIENT.get("/api/stock-tickers?markets=ZN=F,%5ETNX")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(got["syms"], ["ZN=F", "^TNX"])
            self.assertEqual([q["m"] for q in r.get_json()["q"]], ["ZN=F", "^TNX"])
        finally:
            A.fetch_stock_tickers = old

    def test_quote_api_with_equals_symbol(self):
        """시세 캐시 파일 이름(_cache_slug)이 '=' 에서 깨지지 않는다."""
        self.assertEqual(A._cache_slug("ZN=F"), "ZN_F")
        self.assertEqual(A._cache_slug("^TNX"), "_TNX")
        self.assertNotEqual(A._cache_slug("ZN=F"), A._cache_slug("^TNX"))

    def test_server_price_and_unit_text(self):
        self.assertEqual(A._fmt_price(106.65625, "ZN=F"), "106.656")
        self.assertEqual(A._fmt_price(4.895, "^TNX"), "4.895%")
        self.assertEqual(A._fmt_price(430.5, "^GSPC"), "430.50")
        self.assertEqual(A.unit_of("^TNX"), "%")
        self.assertEqual(A.unit_of("ZN=F"), "pt")
        self.assertEqual(A._quote_ccy("ZN=F"), "USD")
        self.assertEqual(A._quote_ccy("^TNX"), "USD")


class ClientHtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)

    def test_kind_and_symbol_validation(self):
        body = js_func_body(self.html, "kindOf")
        self.assertIn("/=F$/.test(m)", body)
        self.assertIn("/^\\^/.test(m)", body)
        self.assertIn("if (row && row.kind) return row.kind;", body)
        v = js_func_body(self.html, "validSymbol")
        self.assertIn("=F$", v)
        self.assertIn("[A-Z0-9.^=\\-]{1,20}", v)

    def test_search_includes_all_languages_and_keywords(self):
        body = js_func_body(self.html, "searchHay")
        for field in ("r.k", "r.e", "r.j", "r.z", "r.kw", "r.m"):
            self.assertIn(field, body, field)
        rw = js_func_body(self.html, "renderWatch")
        self.assertIn("searchHay(r).indexOf(term)", rw)
        self.assertNotIn("(r.k + ' ' + r.e + ' ' + r.m)", rw)
        # rowList 가 z·kw 를 버리지 않는다
        rl = js_func_body(self.html, "rowList")
        self.assertIn("z: s.z, kw: s.kw", rl)

    def test_load_mapping_keeps_keywords(self):
        self.assertIn("kw: s.kw || ''", self.html)

    def test_bond_price_formatting(self):
        fp = js_func_body(self.html, "fmtPrice")
        self.assertIn("isBondSym(m)", fp)
        self.assertIn("fixedNum(v, 3)", fp)
        bond = js_func_body(self.html, "isBondSym")
        self.assertIn("'ZN=F'", bond)
        self.assertIn("'^TNX'", bond)
        px = js_func_body(self.html, "pxText")
        self.assertIn("'^TNX'", px)
        self.assertIn("+ '%'", px)

    def test_price_axis_precision_and_percent(self):
        pf = js_func_body(self.html, "priceFmtFor")
        self.assertIn("m === 'ZN=F' || m === '^TNX'", pf)
        self.assertIn("d = 3", pf)
        self.assertIn("toFixed(3) + '%'", pf)


if __name__ == "__main__":
    unittest.main()
