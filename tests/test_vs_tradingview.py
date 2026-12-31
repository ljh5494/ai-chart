"""영문 비교 랜딩(/vs/tradingview) 검증 — 2026-12-31.

목적: 「Free TradingView alternative」로 들어오는 미국·영어권 SEO·AI 검색 유입용 정적 페이지.
  - GET /vs/tradingview (및 /vs/tradingview/) 200 · text/html · 영어(html lang=en).
  - <title>·<meta description>·canonical·OG/Twitter·robots 메타.
  - 히어로 CTA: /?lang=en&r=vs-tv (Open Live Chart) · /?lang=en&r=vs-tv-game ($1 → $1,000,000 Game)
    + 안심 문구 "No signup · Educational chart only · No paid signals".
  - 정직한 비교표: ChartPing(무료·가입 없음) vs TradingView Basic(무료).
    TradingView 수치는 tradingview.com/pricing 에서 2026-12-31 확인한 값만 쓰고(as of Dec 2026),
    ChartPing 이 부족한 점(Pine Script 미지원 등)도 적는다.
  - JSON-LD: SoftwareApplication · FAQPage(보이는 FAQ 문구와 일치) · BreadcrumbList.
  - 실명(이종혁·Jonghyeok····ljh5494) 0건, 거래소 레퍼럴 링크·문구 0건.
  - sitemap.xml·llms.txt 연결, index.html 내부 링크.
  - 대역폭: brotli/gzip 압축 + ETag 304 + Cache-Control(public, max-age, no-transform).
  - ?qa=1 / ?no_track=1 이면 GA4 블록이 응답에서 빠진다(통계 오염 방지).

화면 없이 도는 단위 검사(Flask test_client + HTML 문자열 비교)다.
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
import xml.etree.ElementTree as ET

import brotli

_TMP = tempfile.mkdtemp(prefix="vstv-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
VS = os.path.join(ROOT, "vs-tradingview.html")
INDEX = os.path.join(ROOT, "index.html")
LLMS = os.path.join(ROOT, "llms.txt")
WEB = os.path.abspath(os.path.join(ROOT, "..", "..", "web-chart"))

A = importlib.import_module("app")

ORIGIN = "https://aichartping.com"
CANON = ORIGIN + "/vs/tradingview"
FORBIDDEN_NAMES = ("이종혁", "jonghyeok", "jong hyeok", "lee jonghyuk", "jonghyeok lee", "ljh5494")
REFERRAL_BITS = ("referral", "invite link", "invite code", "welcome reward", "sign up on okx",
                 "sign up on binance", "okx.com", "binance.com")
FAQ_COUNT = 8


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def ld_blocks(html):
    out = []
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        out.append(json.loads(raw))
    return out


class VsRouteTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_route_200_html_english(self):
        r = self.c.get("/vs/tradingview")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers.get("Content-Type", ""))
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="en">', html)
        # 화면에 보이는 본문(주석·스크립트·스타일 제외)에 한국어가 남아 있지 않은 영어 전용 페이지.
        body = re.sub(r"<!--.*?-->", "", html, flags=re.S)
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body, flags=re.S)
        visible = re.sub(r"<[^>]+>", " ", body)
        self.assertIsNone(re.search(r"[\uac00-\ud7a3]", visible))
        self.assertNotIn("__LANG__", html)

    def test_trailing_slash_200_and_healthz(self):
        r = self.c.get("/vs/tradingview/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Free TradingView alternative", r.get_data(as_text=True))
        h = self.c.get("/healthz")
        self.assertEqual(h.status_code, 200)
        self.assertTrue(h.get_json().get("ok"))

    def test_head_200(self):
        r = self.c.head("/vs/tradingview")
        self.assertEqual(r.status_code, 200)

    def test_seo_meta_title_desc_canonical_og_twitter(self):
        html = read(VS)
        self.assertIn("<title>Free TradingView Alternative — No Signup, Unlimited Indicators | ChartPing</title>", html)
        self.assertIn('<meta name="description" content="Free TradingView alternative with no signup: unlimited indicators, 20+ drawing tools and free Telegram price alerts. Honest side-by-side comparison with TradingView Basic (Dec 2026).">', html)
        self.assertIn('<meta name="robots" content="index,follow">', html)
        self.assertIn('<link rel="canonical" href="%s">' % CANON, html)
        self.assertIn('<link rel="alternate" hreflang="en" href="%s">' % CANON, html)
        self.assertIn('<link rel="alternate" hreflang="x-default" href="%s">' % CANON, html)
        # Open Graph
        self.assertIn('<meta property="og:type" content="website">', html)
        self.assertIn('<meta property="og:site_name" content="ChartPing">', html)
        self.assertIn('<meta property="og:url" content="%s">' % CANON, html)
        self.assertIn('<meta property="og:title" content="Free TradingView Alternative', html)
        self.assertIn('<meta property="og:image" content="%s/og-preview.png">' % ORIGIN, html)
        self.assertIn('<meta property="og:description" content="', html)
        # Twitter Card
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', html)
        self.assertIn('<meta name="twitter:title" content="Free TradingView Alternative', html)
        self.assertIn('<meta name="twitter:description" content="', html)
        self.assertIn('<meta name="twitter:image" content="%s/og-preview.png">' % ORIGIN, html)

    def test_hero_h1_value_prop_ctas_reassurance(self):
        html = read(VS)
        self.assertRegex(html, r"<h1>Free TradingView alternative — <span class=\"grad\">no signup, unlimited indicators</span></h1>")
        # 주 CTA — 라이브 차트로 (유입원 r=vs-tv).
        self.assertIn('id="ctaChart" href="/?lang=en&amp;r=vs-tv"', html)
        # 보조 CTA — $1 → $1,000,000 게임 (r=vs-tv-game).
        self.assertIn('id="ctaGame" href="/?lang=en&amp;r=vs-tv-game"', html)
        self.assertIn('id="ctaChartEnd" href="/?lang=en&amp;r=vs-tv"', html)
        self.assertIn('id="ctaGameEnd" href="/?lang=en&amp;r=vs-tv-game"', html)
        # 안심 문구.
        self.assertGreaterEqual(html.count("No signup · Educational chart only · No paid signals"), 2)
        # 내부 링크(앱 · whatif · 법적 페이지).
        self.assertIn('href="/?lang=en">Open chart</a>', html)
        self.assertIn('href="/whatif?lang=en">What-if calculator</a>', html)
        self.assertIn('href="/terms">Terms</a>', html)
        self.assertIn('href="/privacy">Privacy</a>', html)

    def test_keywords_present_naturally(self):
        low = read(VS).lower()
        # 타깃 키워드 3개: free tradingview alternative · free crypto chart no signup · free telegram crypto price alerts
        self.assertIn("free tradingview alternative", low)
        self.assertIn("free crypto chart with no signup", low)
        self.assertIn("free telegram crypto price alerts", low)
        self.assertIn("no signup", low)
        self.assertIn("price alerts", low)

    def test_honest_comparison_table_facts(self):
        html = read(VS)
        # 표 구조: ChartPing(무료·가입 없음) vs TradingView Basic(무료).
        self.assertIn('<th scope="col" class="us">ChartPing<span>Free · no signup</span></th>', html)
        self.assertIn('<th scope="col" class="tv">TradingView<span>Basic · free</span></th>', html)
        self.assertIn("<caption class=\"sr\">ChartPing (free, no signup) vs TradingView Basic (free) comparison, as of December 2026</caption>", html)
        # TradingView Basic — tradingview.com/pricing (2026-12-31 확인) 값.
        for needle in (
            "2</b><span class=\"d\">Indicators on indicators: 1",       # 지표 2개/차트
            "30 drawings per chart",                                       # 작도 30개/차트
            "3 active price alerts",                                       # 가격 알림 3개
            "Expire after 1 month",                                        # 알림 1개월 만료
            "Not included on Basic",                                       # 기술적 알림 미포함
            "Technical alerts start at Essential ($12.95/mo billed annually)",
            "150+ exchanges",                                              # 거래소 150+
            "50+ countries · 3.5M+ instruments",
            "1 chart per tab",
            "5K historical bars",
            "Pine Script + 150K+ community indicators",
            "Trading through selected brokers",
            "Paper-trading challenges not included on Basic",
            "AI Copilot is a paid add-on",
            "Desktop app not included on Basic",
            "Intraday intervals on a free plan are limited to certain exchanges; custom intervals not included",
        ):
            self.assertIn(needle, html, needle)
        # ChartPing — 코드·API 로 확인한 값만.
        for needle in (
            "13,966",                       # /api/load stock_total
            "6,000+ crypto markets",        # 여섯 거래소 /api/markets 합계 6,655 (2026-12-31)
            "6 crypto exchanges",
            "12 families: SMA, EMA, Bollinger Bands, Volume, VWAP, Supertrend, RSI, MACD, Stoch RSI, ATR, OBV, Ichimoku Cloud",
            "Up to 4 panes",
            "7 timeframes",
            "1m, 5m, 15m, 1h, 4h, 1d, 1w",
            "2 active alerts free · checked every 30 seconds",
            "RSI(14), volume surge, kimchi premium % and all-coin pump/drop watch",
            "Battle vs AI (1h–7d, 1×–100×), 10-min 100× survival, Friends duel, $1 → $1,000,000",
            "AI chart assistant",
        ):
            self.assertIn(needle, html, needle)
        # 확인하지 않은 수치는 쓰지 않는다(예전에 쓰던 14,774 미검증 수치).
        self.assertNotIn("14,774", html)

    def test_verified_as_of_date_and_source_link(self):
        html = read(VS)
        self.assertIn("as of December 2026", html)
        self.assertIn("December 31, 2026", html)
        self.assertIn("as of Dec 2026", html)
        self.assertIn('<a href="https://www.tradingview.com/pricing/" target="_blank" rel="noopener">tradingview.com/pricing</a>', html)
        # 상표 고지·비제휴.
        self.assertIn("TradingView is a trademark of TradingView, Inc.", html)
        self.assertIn("not affiliated with, endorsed by or sponsored by TradingView", html)

    def test_where_chartping_falls_short_is_honest(self):
        html = read(VS)
        self.assertIn('id="limits"', html)
        self.assertIn("Where ChartPing falls short", html)
        self.assertIn("No Pine Script or community scripts.", html)
        self.assertIn("No broker connection, fundamentals or options.", html)
        self.assertIn("A much smaller universe, run by one person.", html)
        # 표의 'TradingView 가 더 나은 점' 그룹에도 부족한 점을 적는다.
        self.assertIn("Where TradingView is stronger", html)
        self.assertIn("<td class=\"us\"><b>Not supported</b>", html)

    def test_no_real_name_no_referral(self):
        html = read(VS)
        low = html.lower()
        for name in FORBIDDEN_NAMES:
            self.assertFalse(name.lower() in low, "공개 페이지에 실명·계정 식별자가 들어갔습니다: " + name)
        for bit in REFERRAL_BITS:
            self.assertFalse(bit in low, "레퍼럴 링크·문구가 들어갔습니다: " + bit)
        # 모든 링크는 자체 경로 또는 tradingview.com 공식 요금 페이지만(거래소 링크 없음).
        for href in re.findall(r'href="([^"]+)"', html):
            if href.startswith("/") or href.startswith("#") or href.startswith(ORIGIN + "/"):
                continue
            self.assertIn(href, ("https://www.tradingview.com/pricing/",), "허용 밖 링크: " + href)
        # 외부 링크는 새 창 + noopener.
        self.assertIn('href="https://www.tradingview.com/pricing/" target="_blank" rel="noopener"', html)


class VsStructuredDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(VS)
        cls.blocks = ld_blocks(cls.html)

    def test_jsonld_parses_and_has_required_types(self):
        self.assertEqual(len(self.blocks), 3, "JSON-LD 블록은 3개여야 합니다")
        types = [b.get("@type") for b in self.blocks]
        self.assertEqual(types, ["SoftwareApplication", "FAQPage", "BreadcrumbList"])
        for b in self.blocks:
            self.assertEqual(b.get("@context"), "https://schema.org")

    def test_software_application_properties(self):
        app_ld = self.blocks[0]
        self.assertEqual(app_ld["name"], "ChartPing")
        self.assertEqual(app_ld["applicationCategory"], "FinanceApplication")
        self.assertEqual(app_ld["url"], ORIGIN + "/")
        self.assertTrue(app_ld["isAccessibleForFree"])
        self.assertEqual(app_ld["offers"]["@type"], "Offer")
        self.assertEqual(app_ld["offers"]["price"], "0")
        self.assertEqual(app_ld["offers"]["priceCurrency"], "USD")
        self.assertGreaterEqual(len(app_ld.get("featureList") or []), 8)
        # 별점(aggregateRating)은 실제 값이 없으므로 넣지 않는다(허위 구조화 데이터 금지).
        self.assertNotIn("aggregateRating", app_ld)
        self.assertNotIn("review", app_ld)

    def test_faqpage_question_count(self):
        faq = self.blocks[1]
        self.assertEqual(faq["@type"], "FAQPage")
        qs = faq["mainEntity"]
        self.assertEqual(len(qs), FAQ_COUNT)
        names = [q["name"] for q in qs]
        self.assertEqual(len(set(names)), FAQ_COUNT)
        for q in qs:
            self.assertEqual(q["@type"], "Question")
            ans = q["acceptedAnswer"]
            self.assertEqual(ans["@type"], "Answer")
            self.assertGreater(len(ans["text"]), 80, q["name"])

    def test_breadcrumb_items(self):
        bc = self.blocks[2]
        self.assertEqual(bc["@type"], "BreadcrumbList")
        items = bc["itemListElement"]
        self.assertEqual([i["position"] for i in items], [1, 2])
        self.assertEqual(items[0]["item"], ORIGIN + "/")
        self.assertEqual(items[1]["item"], CANON)

    def test_visible_faq_matches_jsonld_exactly(self):
        visible = re.findall(r'<article class="qa">\s*<h3>(.*?)</h3>\s*<p>(.*?)</p>\s*</article>', self.html, re.S)
        self.assertEqual(len(visible), FAQ_COUNT, "보이는 FAQ 개수가 JSON-LD 와 다릅니다")
        qs = self.blocks[1]["mainEntity"]
        for (vq, va), jq in zip(visible, qs):
            self.assertEqual(norm(vq), norm(jq["name"]))
            self.assertEqual(norm(va), norm(jq["acceptedAnswer"]["text"]))


class VsSearchExposureTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_sitemap_includes_vs_tradingview(self):
        r = self.c.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        root = ET.fromstring(r.data)
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        locs = {e.find(ns + "loc").text: (e.find(ns + "priority").text, e.find(ns + "lastmod").text)
                for e in root.findall(ns + "url")}
        self.assertIn(CANON, locs)
        prio, lastmod = locs[CANON]
        self.assertEqual(prio, "0.8")
        self.assertRegex(lastmod, r"^\d{4}-\d{2}-\d{2}$")
        # 기존 주소는 그대로 남는다.
        for keep in (ORIGIN + "/", ORIGIN + "/?lang=en", ORIGIN + "/whatif", ORIGIN + "/whatif?lang=en"):
            self.assertIn(keep, locs)

    def test_llms_txt_links_vs_page_with_one_line_summary(self):
        body = read(LLMS)
        self.assertIn("(" + CANON + ")", body)
        line = next((ln for ln in body.splitlines() if "(" + CANON + ")" in ln), "")
        self.assertTrue(line.startswith("- ["), line)
        self.assertIn("TradingView", line)
        self.assertIn("as of December 2026", line)
        # llms.txt 공개 문서에 실명(한글·영문)이 없음은 여기서도 확인(기존 GitHub 주소·문의 메일은 그대로).
        low = body.lower()
        for name in ("이종혁", "jonghyeok", "jong hyeok", "lee jonghyuk"):
            self.assertNotIn(name.lower(), low, name)

    def test_index_has_internal_links_to_vs_page(self):
        html = read(INDEX)
        self.assertGreaterEqual(html.count('href="/vs/tradingview"'), 2)
        # 1) 첫 화면 랜딩 하단 법적 줄(다섯 언어 공통으로 보이는 작은 링크).
        land = html[html.index('<div id="landB"'):html.index('<div id="app">')]
        self.assertIn('<a href="/vs/tradingview">vs TradingView</a>', land)
        legal_i = land.index('class="lb-legal"')
        self.assertLess(land.index('href="/vs/tradingview"'), land.index('</p>', legal_i))
        # 2) 소개 모달.
        about = html[html.index('id="modal-about"'):html.index('id="modal-a2hs"')]
        self.assertIn('<a href="/vs/tradingview">ChartPing vs TradingView', about)


class VsBandwidthTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_brotli_and_gzip_compression(self):
        plain = self.c.get("/vs/tradingview")
        self.assertEqual(plain.status_code, 200)
        self.assertFalse(plain.headers.get("Content-Encoding"))
        raw = plain.data
        self.assertGreater(len(raw), 10000)
        rb = self.c.get("/vs/tradingview", headers={"Accept-Encoding": "br"})
        self.assertEqual(rb.headers.get("Content-Encoding"), "br")
        self.assertEqual(brotli.decompress(rb.data), raw)
        self.assertLess(len(rb.data), len(raw) * 0.40)
        rg = self.c.get("/vs/tradingview", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(rg.headers.get("Content-Encoding"), "gzip")
        self.assertEqual(gzip.decompress(rg.data), raw)
        self.assertIn("Accept-Encoding", rb.headers.get("Vary") or "")

    def test_cache_headers_and_etag_304(self):
        r = self.c.get("/vs/tradingview")
        cc = r.headers.get("Cache-Control") or ""
        self.assertIn("public", cc)
        self.assertIn("max-age=600", cc)
        self.assertIn("no-transform", cc)     # Cloudflare 가 원본 brotli·ETag 를 그대로 통과
        et = r.headers.get("ETag")
        self.assertTrue(et)
        r2 = self.c.get("/vs/tradingview", headers={"If-None-Match": et})
        self.assertEqual(r2.status_code, 304)
        self.assertEqual(len(r2.data), 0)
        self.assertEqual(r2.headers.get("ETag"), et)
        # 압축 요청에도 ETag 가 같다(304 는 본문 0바이트).
        r3 = self.c.get("/vs/tradingview", headers={"Accept-Encoding": "br", "If-None-Match": et})
        self.assertEqual(r3.status_code, 304)
        self.assertEqual(len(r3.data), 0)

    def test_qa_strips_ga4_and_normal_has_guarded_ga4(self):
        for q in ("?qa=1", "?no_track=1", "?qa=1&r=vs-tv"):
            r = self.c.get("/vs/tradingview" + q)
            self.assertEqual(r.status_code, 200)
            html = r.get_data(as_text=True)
            self.assertNotIn("G-NRB23GLYB8", html, q)
            self.assertNotIn("googletagmanager", html, q)
            self.assertNotIn("gtag/js", html, q)
            self.assertIn("window.CC_NOTRACK='qa';", html, q)
        html = read(VS)
        self.assertNotIn('<script async src="https://www.googletagmanager.com/gtag/js', html)
        self.assertIn("var NOTRACK_KEY = 'cc2:notrack';", html)
        self.assertIn("localStorage.getItem(NOTRACK_KEY) === '1'", html)
        self.assertIn("/[?&](?:qa|no_track)=1(?:&|$)/.test(q)", html)
        self.assertIn("if (!off) {", html)
        self.assertIn("s.src = 'https://www.googletagmanager.com/gtag/js?id=G-NRB23GLYB8'", html)
        self.assertIn("window.gtag('config', 'G-NRB23GLYB8')", html)
        # CTA 클릭 이벤트는 통계 제외면 아무것도 보내지 않는다.
        self.assertIn("if (window.CC_NOTRACK) return;", html)
        self.assertIn("send('vs_cta'", html)

    def test_legal_pages_still_untouched(self):
        for path in ("/terms", "/privacy"):
            r = self.c.get(path, headers={"Accept-Encoding": "br, gzip"})
            self.assertEqual(r.status_code, 200, path)
            self.assertFalse(r.headers.get("Content-Encoding"), path)
            self.assertIn("no-transform", r.headers.get("Cache-Control") or "")


class VsCopySyncTest(unittest.TestCase):
    def test_web_chart_copy_matches_when_present(self):
        if not os.path.isdir(WEB):
            self.skipTest("web-chart/ 사본이 없는 환경")
        for name in ("vs-tradingview.html", "llms.txt", "app.py", "index.html"):
            with open(os.path.join(ROOT, name), "rb") as a, open(os.path.join(WEB, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), "%s 이 web-chart/ 와 다릅니다" % name)


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
