"""차트핑(ChartPing) 리브랜딩 · 카톡 공유용 요약 카드 · 검색 색인 파일 검증.

2026-12-16 요청:
  1) 브랜드명을 '차트핑 (ChartPing)' 으로 통일 — title·og·twitter·META_I18N(4개 언어)·
     운영자 안내 모달·PWA 매니페스트. 네이버 서치어드바이저 소유확인 메타태그도 함께.
     (경쟁사 '트레이딩뷰 유료 기능' 문구는 없고 TradingView 엔진 라이선스 고지는 유지)
  2) 공유 창에 '김프·시세 요약 카드' 버튼 → 1080×1080 캔버스 요약 PNG 미리보기·저장·복사/공유.
     종목·거래소·현재가·등락률·시간봉, BTC 김치프리미엄(업비트 vs 바이낸스×환율),
     RSI(14) 구간 요약(매수·매도 권유 표현 금지), 하단 워터마크.
  3) /robots.txt · /sitemap.xml 서빙.
"""
import importlib
import os
import re
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="chartping-test-"))
os.environ.setdefault("ALERTS_WATCH", "0")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORK = os.path.dirname(os.path.dirname(ROOT))
sys.path.insert(0, ROOT)
A = importlib.import_module("app")

INDEX = os.path.join(ROOT, "index.html")
WEB = os.path.join(WORK, "web-chart")
OG_FILE = os.path.join(ROOT, "og-preview.png")
NAVER_META = '<meta name="naver-site-verification" content="d18ade48d04fc1f982c4fe470e2202d8989a3cb5" />'


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


def js_func_body(html, name):
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*{", html)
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
        i += 1
    return html[m.start():i]


class BrandingTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.head = self.html[:self.html.index("</head>")]

    def test_head_title_og_twitter_carry_chartping(self):
        for needle in (
            '<title>차트핑 (ChartPing) · ',
            '<meta property="og:title" content="차트핑 (ChartPing) · ',
            '<meta name="twitter:title" content="차트핑 (ChartPing) · ',
            '<meta property="og:site_name" content="차트핑 (ChartPing)">',
            '<meta property="og:description" content="차트핑 (ChartPing) — ',
            '<meta name="twitter:description" content="차트핑 (ChartPing) — ',
            '<meta name="description" content="차트핑 (ChartPing) — ',
        ):
            self.assertIn(needle, self.head, needle)

    def test_og_image_version_bumped_to_v4(self):
        self.assertIn('https://aichartping.com/og-preview.png?v=4', self.head)
        self.assertEqual(self.head.count("og-preview.png?v=4"), 2)   # og:image + twitter:image
        self.assertNotIn("og-preview.png?v=3", self.head)

    def test_naver_site_verification_meta(self):
        self.assertIn(NAVER_META, self.head)

    def test_meta_i18n_four_languages_carry_brand(self):
        i = self.html.index("var META_I18N = {")
        block = self.html[i:self.html.index("};", i) + 2]
        for code in ("ko", "en", "ja", "tw", "es"):
            self.assertIn("%s: { title: " % code, block)
        self.assertEqual(block.count("ChartPing"), 10)      # 언어 5개 × (제목+설명)
        self.assertIn("ko: { title: '차트핑 (ChartPing)", block)
        self.assertIn("tw: { title: 'ChartPing（차트핑）", block)
        self.assertIn("ja: { title: 'ChartPing（チャートピング）", block)
        self.assertIn("es: { title: 'ChartPing — Deja de mirar gráficos", block)

    def test_sync_title_uses_brand(self):
        body = js_func_body(self.html, "syncTitle")
        self.assertIn("차트핑 (ChartPing)", body)
        self.assertNotIn("AI 분석'", body)

    def test_about_modal_has_brand_and_keeps_license(self):
        self.assertIn('class="ab-brand"', self.html)
        self.assertIn("<b>차트핑 · ChartPing</b>", self.html)
        # 엔진 라이선스 고지는 그대로, 경쟁사 유료 기능 비교 문구는 없다
        self.assertIn("TradingView Lightweight Charts™", self.html)
        self.assertIn("Copyright (c) TradingView, Inc.", self.html)
        for bad in ("트레이딩뷰 유료 기능", "TradingView's paid features"):
            self.assertNotIn(bad, self.html)

    def test_pwa_names_use_brand(self):
        self.assertIn('<meta name="apple-mobile-web-app-title" content="차트핑">', self.head)
        self.assertIn('<meta name="application-name" content="차트핑 (ChartPing)">', self.head)
        man = read(os.path.join(ROOT, "manifest.webmanifest"))
        self.assertIn('"name": "차트핑 (ChartPing)"', man)
        self.assertIn('"short_name": "차트핑"', man)

    def test_og_preview_png_is_1200x630(self):
        with open(OG_FILE, "rb") as fp:
            raw = fp.read(32)
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", raw[16:24])
        self.assertEqual((w, h), (1200, 630))


class SummaryCardTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_share_modal_has_summary_card_button_four_languages(self):
        i = self.html.index('id="modal-share"')
        block = self.html[i:i + 2200]
        self.assertIn('id="shCard"', block)
        self.assertIn('data-en="🃏 Kimchi / market summary card"', block)
        self.assertIn('data-ja="🃏 キムチ・相場まとめカード"', block)
        self.assertIn("'🃏 김프·시세 요약 카드':", self.html)     # 번체 ZH 사전
        self.assertIn("'🃏 김프·시세 요약 카드': '🃏 泡菜溢價・行情摘要卡'", self.html)

    def test_preview_modal_has_image_and_save_copy_buttons(self):
        i = self.html.index('id="modal-card"')
        block = self.html[i:i + 1800]
        for el in ("cardPrev", "cardSave", "cardShare", "cardClose", "cardSub"):
            self.assertIn('id="%s"' % el, block, el)
        self.assertIn("<img", block)
        # 4개 언어 버튼 문구
        for s in ("📥 이미지 저장", "📋 복사 · 공유", "📥 Save image", "📥 画像を保存", "📥 儲存圖片"):
            self.assertIn(s, self.html)
        # 번체 사전 값에 한글이 섞이지 않는다
        self.assertIn("'📥 이미지 저장': '📥 儲存圖片'", self.html)
        self.assertIn("'📋 복사 · 공유': '📋 複製・分享'", self.html)

    def test_canvas_builder_covers_required_fields(self):
        self.assertIn("var CARD_WM_BRAND = \"차트핑 (ChartPing) · 네이버에 '차트핑' 검색\";", self.html)
        body = js_func_body(self.html, "buildSummaryCanvas")
        self.assertIn("cv.width = W; cv.height = H;", body)
        self.assertIn("var W = 1080, H = 1080", body)
        # 종목·거래소·시간봉·현재가·등락률
        for s in ("nameOf(S.market)", "symLine(S.market)", "tfInfo(S.tf).n", "pxText(S.market, p)",
                  "pctText(r)"):
            self.assertIn(s, body, s)
        # 김치프리미엄(업비트 vs 바이낸스×환율) + 출처
        self.assertIn("김치프리미엄 (BTC)", body)
        self.assertIn("Binance BTCUSDT", body)
        self.assertIn("btc.kp", body)
        self.assertIn("btc.fx", body)
        # RSI(14) 와 구간 요약 — 권유 표현 없음
        self.assertIn("cardRsiValue()", body)
        for s in ("과매도 구간 (30 이하)", "중립 구간", "과열 구간 (70 이상)",
                  "Oversold (30 or below)", "Neutral", "Overbought (70 or above)",
                  "売られすぎ (30以下)", "買われすぎ (70以上)", "超賣區間 (30以下)", "超買區間 (70以上)"):
            self.assertIn(s, body, s)
        self.assertIn("RSI (14)", body)
        # 하단 워터마크 두 줄
        self.assertIn("CARD_WM_BRAND", body)
        self.assertIn("WATERMARK", body)
        self.assertIn("※ 투자 권유가 아닌 정보 제공용입니다.", body)

    def test_rsi_uses_wilder_14(self):
        body = js_func_body(self.html, "cardRsiValue")
        self.assertIn("rsiArr(closes, 14)", body)
        self.assertIn("closes.length < 15", body)

    def test_no_buy_or_sell_advice_wording_in_card_code(self):
        code = js_func_body(self.html, "buildSummaryCanvas")
        code += js_func_body(self.html, "openSummaryCard")
        for bad in ("매수 추천", "매도 추천", "매수하세요", "매도하세요", "사세요", "파세요",
                    "strong buy", "strong sell"):
            self.assertNotIn(bad, code, bad)
        self.assertNotIn("추천", code)
        # 'not investment advice' 안내만 허용 (권유 문구 아님)
        self.assertIn("not investment advice", code)

    def test_kimp_refresh_before_drawing(self):
        # 카드를 열 때 /api/kimp 를 강제로 새로 받아 최신 김프를 쓴다.
        body = js_func_body(self.html, "btcKimpNow")
        self.assertIn("loadKimp(true)", body)
        self.assertIn("LSget('cc2:kimpBtc'", body)
        open_body = js_func_body(self.html, "openSummaryCard")
        self.assertIn("btcKimpNow()", open_body)

    def test_buttons_are_wired_and_elements_registered(self):
        for s in ("shCard: $('shCard')", "cardBox: $('modal-card')", "cardPrev: $('cardPrev')",
                  "cardSave: $('cardSave')", "cardShare: $('cardShare')", "cardClose: $('cardClose')"):
            self.assertIn(s, self.html, s)
        self.assertIn("el.shCard.addEventListener('click', function () { closeShare(); openSummaryCard(); })",
                      self.html)
        self.assertIn("el.cardSave.addEventListener('click', function () { saveSummaryCard(); })", self.html)
        self.assertIn("el.cardShare.addEventListener('click', function () { shareSummaryCard(); })", self.html)
        self.assertIn("el.cardClose.addEventListener('click', function () { closeSummaryCard(); })", self.html)

    def test_copy_share_and_save_helpers_exist(self):
        for fn in ("saveSummaryCard", "copySummaryCard", "shareSummaryCard", "summaryCardFileName"):
            body = js_func_body(self.html, fn)
            self.assertTrue(len(body) > 40, fn)
        self.assertIn("downloadBlob(summaryCardBlob", js_func_body(self.html, "saveSummaryCard"))
        self.assertIn("ClipboardItem", js_func_body(self.html, "copySummaryCard"))
        self.assertIn("navigator.share", js_func_body(self.html, "shareSummaryCard"))


class KimchiBtcAndIndexFilesTest(unittest.TestCase):
    def setUp(self):
        self.client = A.app.test_client()

    def test_btc_kimp_uses_upbit_div_binance_times_fx(self):
        up = {"u": {"BTC": {"p": 73000000}}}
        with mock.patch.object(A, "_bn_btc_spot", return_value=(50000.0, False)):
            b = A._btc_kimp(up, 1400.0, [])
        self.assertEqual(b["src"], "binance")
        self.assertEqual(b["fx"], 1400.0)
        self.assertAlmostEqual(b["kp"], round((73000000 / (50000 * 1400) - 1) * 100, 3), places=3)

    def test_btc_kimp_falls_back_to_okx_when_binance_blocked(self):
        up = {"u": {"BTC": {"p": 73000000}}}
        with mock.patch.object(A, "_bn_btc_spot", return_value=(None, False)):
            b = A._btc_kimp(up, 1400.0, [{"m": "BTCUSDT", "p": 48000.0}])
        self.assertEqual(b["src"], "okx")
        self.assertAlmostEqual(b["kp"], round((73000000 / (48000 * 1400) - 1) * 100, 3), places=3)

    def test_btc_kimp_none_without_upbit_btc(self):
        with mock.patch.object(A, "_bn_btc_spot", return_value=(50000.0, False)):
            self.assertIsNone(A._btc_kimp({"u": {}}, 1400.0, []))
        with mock.patch.object(A, "_bn_btc_spot", return_value=(50000.0, False)):
            self.assertIsNone(A._btc_kimp({"u": {"BTC": {"p": 73000000}}}, 0, []))

    def test_api_kimp_includes_btc_field(self):
        fx = {"r": 1400.0, "src": "test", "t": 1, "ts": 1}
        up = {"u": {"BTC": {"p": 72000000, "r": 0.01, "v": 1000},
                    "ETH": {"p": 3000000, "r": 0.02, "v": 500}}, "ts": 1}
        quotes = {"q": [{"m": "BTCUSDT", "p": 50000.0, "r": 0.01, "v": 100},
                        {"m": "ETHUSDT", "p": 2100.0, "r": 0.01, "v": 50}], "ts": 1}
        with mock.patch.object(A, "fetch_usdkrw", return_value=fx), \
                mock.patch.object(A, "fetch_upbit", return_value=up), \
                mock.patch.object(A, "fetch_quotes", return_value=quotes), \
                mock.patch.object(A, "_bn_btc_spot", return_value=(50000.0, False)):
            res = self.client.get("/api/kimp")
        self.assertEqual(res.status_code, 200)
        d = res.get_json()
        self.assertIsNotNone(d.get("btc"))
        self.assertEqual(d["btc"]["src"], "binance")
        self.assertAlmostEqual(d["btc"]["kp"], round((72000000 / (50000 * 1400) - 1) * 100, 3), places=3)
        self.assertEqual(d["n"], len(d["rows"]))
        self.assertEqual(len(d["rows"]), 2)

    def test_api_kimp_still_returns_btc_when_okx_quotes_fail(self):
        fx = {"r": 1400.0, "src": "test", "t": 1, "ts": 1}
        up = {"u": {"BTC": {"p": 72000000}}, "ts": 1}
        with mock.patch.object(A, "fetch_usdkrw", return_value=fx), \
                mock.patch.object(A, "fetch_upbit", return_value=up), \
                mock.patch.object(A, "fetch_quotes", side_effect=RuntimeError("okx down")), \
                mock.patch.object(A, "_cache_read_any", return_value=None), \
                mock.patch.object(A, "_bn_btc_spot", return_value=(50000.0, False)):
            res = self.client.get("/api/kimp")
        self.assertEqual(res.status_code, 200)
        d = res.get_json()
        self.assertIsNotNone(d.get("btc"))
        self.assertEqual(d["rows"], [])

    def test_robots_txt(self):
        res = self.client.get("/robots.txt")
        self.assertEqual(res.status_code, 200)
        self.assertTrue((res.mimetype or "").startswith("text/plain"))
        body = res.get_data(as_text=True)
        self.assertIn("User-agent: *", body)
        self.assertIn("Allow: /", body)
        self.assertIn("Sitemap: https://aichartping.com/sitemap.xml", body)

    def test_sitemap_xml(self):
        res = self.client.get("/sitemap.xml")
        self.assertEqual(res.status_code, 200)
        self.assertIn("xml", res.mimetype or "")
        body = res.get_data(as_text=True)
        root = ET.fromstring(body)
        self.assertTrue(root.tag.endswith("urlset"))
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        locs = [e.text for e in root.findall(ns + "url/" + ns + "loc")]
        self.assertEqual(locs[0], "https://aichartping.com/")
        for code in ("en", "ja", "tw", "es"):
            self.assertIn("https://aichartping.com/?lang=" + code, locs)
        # 2026-12-25 「만약 그때 샀다면?」 타임머신 계산기(/whatif) 추가.
        self.assertIn("https://aichartping.com/whatif", locs)
        self.assertIn("https://aichartping.com/whatif?lang=en", locs)
        # 2026-12-31 영문 비교 랜딩(/vs/tradingview) 추가.
        self.assertIn("https://aichartping.com/vs/tradingview", locs)
        self.assertEqual(len(locs), 8)


class SyncTest(unittest.TestCase):
    def test_web_chart_copy_matches_when_present(self):
        if not os.path.isdir(WEB):
            self.skipTest("web-chart/ 사본이 없는 환경")
        for name in ("index.html", "app.py", "whatif.html", "vs-tradingview.html", "llms.txt", "og-preview.png", "manifest.webmanifest", "sw.js"):
            with open(os.path.join(ROOT, name), "rb") as a, open(os.path.join(WEB, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), name + " 가 web-chart/ 와 다릅니다")


if __name__ == "__main__":
    unittest.main()
