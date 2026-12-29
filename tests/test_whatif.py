"""「만약 그때 샀다면?」 타임머신 계산기(/whatif) 페이지 검증.

2026-12-25 — 사용자가 유입·공유·재방문 돌파구로 직접 고른 2번 아이디어.
  - GET /whatif (및 /whatif/) : 독립 직통 페이지, 한국어 기본 · ?lang=en 영어.
  - 쿼리에 lang 이 없으면 data-lang-auto="1" 로 내려보내고 화면 JS 가 navigator.language(en*)로 고른다.
  - sitemap.xml 에 https://aichartping.com/whatif 추가.
  - 통계 제외(?qa=1·?no_track=1)면 서버가 응답에서 GA4 스크립트 블록을 통째로 뺀다(GA4 미포함).
    정상 응답에서도 localStorage 'cc2:notrack' === '1' 이면 GA4 를 불러오지 않는다(index.html 과 같은 규칙).
  - 계산 근거: /api/candles 일봉(1d)·/api/kimp 원·달러 환율(usdkrw). 프리셋 종목은 실제로 1d 봉이
    오는 것만: BTC·ETH·SOL·XRP·DOGE(USDT) · NVDA·TSLA·AAPL(미국 주식).
  - 공유: 결과 카드 PNG(Canvas 1080×1350) · 결과 링크 복사 · 한 줄 텍스트 복사 · 본 차트 이동(?sym=…&r=whatif).
  - GA4 이벤트 whatif_view · whatif_calc · whatif_share · whatif_to_chart. 실명 노출 0건.

화면 없이 도는 단위 검사(Flask test_client + HTML 문자열 비교)다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="whatif-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
INDEX = os.path.join(ROOT, "index.html")
WHATIF = os.path.join(ROOT, "whatif.html")
WEB = os.path.abspath(os.path.join(ROOT, "..", "..", "web-chart"))

A = importlib.import_module("app")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class WhatIfRouteTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def get(self, path):
        return self.c.get(path)

    # ── 라우트·언어 ──────────────────────────────────────
    def test_whatif_200_korean_default_auto(self):
        r = self.get("/whatif")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.mimetype or "")
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="ko"', html)
        self.assertIn('data-lang-auto="1"', html)
        self.assertIn("만약 그때 샀다면?", html)
        self.assertIn("만약 그때 샀다면? — 타임머신 계산기 · 차트핑", html)
        self.assertNotIn("__LANG__", html)
        self.assertNotIn("__AUTO__", html)
        self.assertNotIn("__TITLE__", html)
        self.assertNotIn("__DESC__", html)
        # 화면 아래 고정 안심 문구.
        self.assertIn("가입 없음 · 실제 시세 기반 참고/재미용 · 투자 권유 아님", html)
        # 공개 페이지에 운영자 실명은 적지 않는다.
        self.assertNotIn("이종혁", html)
        self.assertNotIn("Jonghyeok", html)

    def test_whatif_trailing_slash_200(self):
        r = self.get("/whatif/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("만약 그때 샀다면?", r.get_data(as_text=True))

    def test_whatif_lang_en(self):
        r = self.get("/whatif?lang=en")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="en"', html)
        self.assertIn('data-lang-auto="0"', html)
        self.assertIn("What if I had bought then? — Time machine calculator · ChartPing", html)
        self.assertIn("What if I had bought?", html)
        self.assertIn("No sign-up · Real market data, for fun & reference only · Not investment advice", html)
        self.assertNotIn("이종혁", html)

    def test_whatif_lang_ko_explicit_turns_auto_off(self):
        r = self.get("/whatif?lang=ko")
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="ko"', html)
        self.assertIn('data-lang-auto="0"', html)

    def test_whatif_auto_language_script_uses_navigator_language(self):
        html = read(WHATIF)
        # lang 쿼리가 없을 때만 navigator.language(en*)로 영어를 고른다.
        self.assertIn("navigator.language", html)
        self.assertIn("indexOf('en') === 0 ? 'en'", html)
        # 화면 안 KO | EN 토글.
        self.assertIn('id="langKo"', html)
        self.assertIn('id="langEn"', html)
        self.assertIn(">KO</a>", html)
        self.assertIn(">EN</a>", html)

    # ── 통계 제외(QA) — ?qa=1 이면 GA4 가 응답에 아예 없다 ──
    def test_whatif_qa_strips_ga4_from_response(self):
        for q in ("?qa=1", "?no_track=1", "?lang=en&qa=1"):
            r = self.get("/whatif" + q)
            self.assertEqual(r.status_code, 200)
            html = r.get_data(as_text=True)
            self.assertNotIn("G-NRB23GLYB8", html, q)
            self.assertNotIn("googletagmanager", html, q)
            self.assertNotIn("gtag/js", html, q)
            self.assertIn("CC_NOTRACK='qa'", html, q)

    def test_whatif_normal_has_guarded_ga4_only(self):
        html = self.get("/whatif").get_data(as_text=True)
        # 정적으로 박힌 gtag 스크립트 태그가 없어야 제외 판정이 가능하다(index.html 과 같은 구조).
        self.assertNotIn('<script async src="https://www.googletagmanager.com/gtag/js', html)
        self.assertIn('data-notrack', html)
        self.assertIn("var NOTRACK_KEY = 'cc2:notrack';", html)
        self.assertIn("localStorage.getItem(NOTRACK_KEY) === '1'", html)
        self.assertIn("/[?&](?:qa|no_track)=1(?:&|$)/.test(q)", html)
        self.assertIn("var off = qaOn || saved;", html)
        head = html.split("/* 통계 제외 판정", 1)[1].split("</script>", 1)[0]
        self.assertIn("if (!off) {", head)
        injected = head.split("if (!off) {", 1)[1]
        self.assertIn("s.src = 'https://www.googletagmanager.com/gtag/js?id=G-NRB23GLYB8'", injected)
        self.assertIn("window.gtag('config', 'G-NRB23GLYB8')", injected)
        self.assertLess(head.index("var off = qaOn || saved;"), head.index("window.gtag('config'"))
        # GA4 이벤트 4종 — 통계 제외면 trackEvent 가 아무것도 보내지 않는다.
        for ev in ("whatif_view", "whatif_calc", "whatif_share", "whatif_to_chart"):
            self.assertIn("'" + ev + "'", html, ev)
        self.assertIn("if (window.CC_NOTRACK) return;", html)

    # ── 실제 API 데이터 기반 계산 ────────────────────────
    def test_whatif_uses_real_api_only_and_supported_presets(self):
        html = read(WHATIF)
        # 시세: /api/candles 일봉. 환율: /api/kimp(usdkrw) → 없으면 KRW=X 일봉 종가.
        self.assertIn("'/api/candles?market='", html)
        self.assertIn("'&tf=1d&count='", html)
        self.assertIn("'/api/kimp'", html)
        self.assertIn("j.usdkrw", html)
        self.assertIn("'KRW=X'", html)
        # 프리셋 종목 8개 — 모두 /api/candles 1d 봉이 실제로 오는 심볼.
        for tok in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT",
                    "NVDA", "TSLA", "AAPL"):
            self.assertIn(tok, html, tok)
        # 가짜 환율 금지 — 환율을 못 받으면 계산하지 않고 안내한다.
        self.assertIn("errFx", html)
        self.assertIn("no fx", html)
        # 날짜·금액 프리셋 + 직접 입력(input type=date · 숫자 입력).
        for p in ("data-preset=\"1m\"", "data-preset=\"3m\"", "data-preset=\"6m\"", "data-preset=\"1y\""):
            self.assertIn(p, html, p)
        self.assertIn('type="date" id="dateInput"', html)
        self.assertIn("AMT_PRESETS", html)
        self.assertIn("inputmode=\"numeric\"", html)

    def test_whatif_calculation_and_adjust_notes(self):
        html = read(WHATIF)
        # 매수일 종가 → 최신 캔들 종가 평가, 최고·최저점 기준 금액·날짜 계산.
        self.assertIn("var pct = (nowP / buyP - 1) * 100;", html)
        self.assertIn("highAmt: amount * (hi.h / buyP)", html)
        self.assertIn("lowAmt: amount * (lo.l / buyP)", html)
        self.assertIn("adjEarly", html)
        self.assertIn("adjNext", html)
        self.assertIn("adjLate", html)
        self.assertIn("findBuy", html)

    # ── 차트·공유·CTA ────────────────────────────────────
    def test_whatif_chart_svg_marks(self):
        html = read(WHATIF)
        self.assertIn("<svg viewBox=", html)
        self.assertIn("<path d=\"' + dArea", html)
        self.assertIn("chartBuy", html)
        self.assertIn("chartPeak", html)
        self.assertIn("chartNow", html)
        self.assertIn("#ffd166", html)     # 최고점 점
        self.assertIn("#16c784", html)     # 수익(상승색)
        self.assertIn("#f6465d", html)     # 손실(하락색)

    def test_whatif_share_card_and_buttons(self):
        html = read(WHATIF)
        # 공유 카드 PNG 1080×1350, 워터마크.
        self.assertIn("cv.width = W; cv.height = H;", html)
        self.assertIn("var W = 1080, H = 1350;", html)
        self.assertIn("'aichartping.com/whatif'", html)
        # 버튼 3개 + 카드 미리보기.
        self.assertIn('id="btnImg"', html)
        self.assertIn('id="btnLink"', html)
        self.assertIn('id="btnText"', html)
        self.assertIn('id="cardPreview"', html)
        self.assertIn("navigator.share", html)
        self.assertIn("navigator.canShare({ files: [file] })", html)
        self.assertIn("a.download = fname", html)
        # 결과 링크 — sym·amt·date·lang 로 같은 결과가 복원된다.
        for k in ("p.set('sym'", "p.set('amt'", "p.set('date'", "p.set('lang'"):
            self.assertIn(k, html, k)
        for k in ("params.get('sym')", "params.get('amt')", "params.get('date')"):
            self.assertIn(k, html, k)
        # 본 차트 이동 CTA — /?sym=…&r=whatif (영어면 ?lang=en&sym=…&r=whatif).
        self.assertIn("'/?lang=en&sym='", html)
        self.assertIn("'/?sym='", html)
        self.assertIn("'&r=whatif'", html)
        self.assertIn('id="ctaChart"', html)

    def test_whatif_responsive_and_design_tokens(self):
        html = read(WHATIF)
        self.assertIn("--bg:#0b0f17", html)
        self.assertIn("/logo-cp.png", html)
        self.assertIn("@media (min-width:720px)", html)
        # 모바일 390px·PC 넓은 화면 모두 한 파일에서 반응형.
        self.assertIn("viewport-fit=cover", html)


class WhatIfLinksAndSitemapTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_sitemap_includes_whatif(self):
        r = self.c.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("https://aichartping.com/whatif", body)
        self.assertIn("https://aichartping.com/whatif?lang=en", body)

    def test_index_links_to_whatif_once_in_more_sheet(self):
        html = read(INDEX)
        # 2026-12-29 — 「더보기」 시트의 링크는 그대로 두고(첫 줄로 올림), 첫 화면 랜딩(#landB)에도
        #   「만약 그때 샀다면?」 바로가기(#lbWhatif)를 한 곳 더 둔다. 그 외에 href="/whatif" 는 없다.
        self.assertEqual(html.count('href="/whatif"'), 2)
        self.assertIn('id="moreWhatif"', html)
        pos_link = html.index('id="moreWhatif"')
        pos_list = html.index('id="moreList"')
        pos_end = html.index('<!-- 종목 / 관심종목', pos_list)
        self.assertLess(pos_list, pos_link)
        self.assertLess(pos_link, pos_end)
        # 더보기 목록의 첫 줄 — 맨 위에서 한눈에 보인다.
        self.assertLess(pos_link, html.index('id="moreAlert"', pos_list))
        self.assertIn("'/whatif?lang=en'", html)
        # 랜딩 바로가기 — #landB 안, 보조 버튼(#lbAlt) 아래·차트만 보기(#lbSkip) 위.
        land = html[html.index('<div id="landB"'):html.index('<div id="app">')]
        self.assertIn('id="lbWhatif"', land)
        self.assertIn('href="/whatif"', land)
        self.assertLess(land.index('id="lbAlt"'), land.index('id="lbWhatif"'))
        self.assertLess(land.index('id="lbWhatif"'), land.index('id="lbSkip"'))
        for lang in ('ko', 'en', 'ja', 'tw', 'es'):
            self.assertIn('lb-l lb-%s' % lang, land[land.index('id="lbWhatif"'):land.index('id="lbSkip"')], lang)
        # 영어 화면이면 영어 계산기(/whatif?lang=en)로 연다.
        bind = html[html.index('function lpBind()'):html.index('function lpBoot()')]
        self.assertIn("$('lbWhatif')", bind)
        self.assertIn("'/whatif?lang=en'", bind)

    def test_web_chart_copy_matches_when_present(self):
        if not os.path.isdir(WEB):
            self.skipTest("web-chart/ 사본이 없는 환경")
        with open(WHATIF, "rb") as a, open(os.path.join(WEB, "whatif.html"), "rb") as b:
            self.assertEqual(a.read(), b.read(), "whatif.html 이 web-chart/ 와 다릅니다")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
