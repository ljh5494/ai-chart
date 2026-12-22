"""이용약관(/terms) · 개인정보처리방침(/privacy) 페이지와 화면 법적 링크 검증.

2026-12-22 AppFor.ai 심사 반려 해소
  - "The ChartPing website does not publish terms of use or a privacy policy,
    and it does not name the company or the person with first and last name that runs it."
  - GET /terms   — 이용약관 (영문 기본 · ?lang=ko 한국어). 투자 자문·거래소 중개·실제 자금
    예치가 아닌 무료 모의투자·차트 정보 도구임을 명시. 운영자 Jonghyeok Lee (이종혁), 문의 ljh5494@gmail.com.
  - GET /privacy — 개인정보처리방침 (영문 기본 · ?lang=ko 한국어). 회원가입·로그인 없음,
    Google Analytics 4(G-NRB23GLYB8) 익명 통계(?qa=1·?no_track=1·?my=1 제외), 텔레그램 알림
    Chat ID, 로컬 스토리지, 향후 광고(AdSense) 안내. 운영자 Jonghyeok Lee (이종혁), 문의 ljh5494@gmail.com.
  - 화면: 소개 모달(#modal-about) · 랜딩 하단(.lb-bottom) · 모바일 하단 푸터(.safecta)에
    아주 작은 법적 링크(이용약관 · 개인정보처리방침 · 운영: 이종혁 / Terms · Privacy · Operator: Jonghyeok Lee).

화면 없이 도는 단위 검사(Flask test_client + HTML 문자열 비교)다.
"""
import importlib
import os
import re
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="legal-pages-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
INDEX = os.path.join(HERE, "..", "index.html")

A = importlib.import_module("app")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class LegalPagesRouteTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    # ── /terms ───────────────────────────────────────────
    def test_terms_200_english_default_and_required_items(self):
        r = self.c.get("/terms")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.mimetype or "")
        html = r.get_data(as_text=True)
        for token in ("Terms of Use", "Jonghyeok Lee", "이종혁", "ljh5494@gmail.com"):
            self.assertIn(token, html, token)
        self.assertIn('<html lang="en">', html)
        # 무료 모의투자·차트 정보 도구 — 투자 자문·중개·예치가 아님
        low = html.lower()
        for phrase in ("not a broker", "investment advice", "simulated", "paper trading",
                       "does not execute real trades", "no paid signal rooms"):
            self.assertIn(phrase, low, phrase)
        # 운영자·시행일·문의
        self.assertIn("Effective date: December 22, 2026", html)
        self.assertIn("Operator: Jonghyeok Lee (이종혁)", html)
        self.assertIn('href="mailto:ljh5494@gmail.com"', html)

    def test_terms_korean_variant(self):
        r = self.c.get("/terms?lang=ko")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="ko">', html)
        for token in ("이용약관", "Jonghyeok Lee", "이종혁", "ljh5494@gmail.com"):
            self.assertIn(token, html, token)
        for phrase in ("투자 자문", "증권사·거래소·투자자문사·금융회사가 아닙니다",
                       "모의투자", "유료 리딩방"):
            self.assertIn(phrase, html, phrase)
        self.assertIn("시행일: 2026년 12월 22일", html)
        self.assertIn("운영자: 이종혁 (Jonghyeok Lee)", html)

    # ── /privacy ─────────────────────────────────────────
    def test_privacy_200_english_default_and_required_items(self):
        r = self.c.get("/privacy")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.mimetype or "")
        html = r.get_data(as_text=True)
        for token in ("Privacy Policy", "Jonghyeok Lee", "이종혁", "ljh5494@gmail.com"):
            self.assertIn(token, html, token)
        self.assertIn('<html lang="en">', html)
        self.assertIn("Effective date: December 22, 2026", html)
        self.assertIn("Operator: Jonghyeok Lee (이종혁)", html)

    def test_privacy_is_honest_about_the_actual_implementation(self):
        html = self.c.get("/privacy").get_data(as_text=True)
        low = html.lower()
        # 회원가입/로그인 없음
        self.assertIn("no membership or login", low)
        # Google Analytics 4 측정 ID 와 제외 조건
        self.assertIn("G-NRB23GLYB8", html)
        for token in ("?qa=1", "?no_track=1", "?my=1", "cc2:notrack", "Google Analytics 4"):
            self.assertIn(token, html, token)
        # 익명 방문 집계 — 원본 IP 를 저장하지 않음
        self.assertIn("raw ip address is not stored", low)
        self.assertIn("/api/track", html)
        # 텔레그램 알림 Chat ID
        self.assertIn("Telegram chat ID", html)
        # 브라우저 로컬 스토리지
        self.assertIn("localStorage", html)
        # 향후 광고(AdSense) 안내
        self.assertIn("Google AdSense", html)
        # 문의 폼
        self.assertIn("Inquiries you send", html)

    def test_privacy_korean_variant(self):
        r = self.c.get("/privacy?lang=ko")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('<html lang="ko">', html)
        for token in ("개인정보처리방침", "Jonghyeok Lee", "이종혁", "ljh5494@gmail.com",
                      "G-NRB23GLYB8", "?qa=1", "?no_track=1", "localStorage", "AdSense"):
            self.assertIn(token, html, token)
        self.assertIn("시행일: 2026년 12월 22일", html)
        self.assertIn("운영자: 이종혁 (Jonghyeok Lee)", html)
        self.assertIn("회원가입이나 로그인이 없으며", html)

    def test_language_defaults_and_switcher(self):
        # 알 수 없는 lang 값은 영문으로
        html = self.c.get("/terms?lang=fr").get_data(as_text=True)
        self.assertIn('<html lang="en">', html)
        # 영문 페이지에서 한국어로 오가는 링크, 한국어 페이지에서 영문으로 오가는 링크
        en = self.c.get("/terms").get_data(as_text=True)
        self.assertIn('href="/terms?lang=ko"', en)
        ko = self.c.get("/terms?lang=ko").get_data(as_text=True)
        self.assertIn('href="/terms" hreflang="en"', ko)
        en_p = self.c.get("/privacy").get_data(as_text=True)
        self.assertIn('href="/privacy?lang=ko"', en_p)
        ko_p = self.c.get("/privacy?lang=ko").get_data(as_text=True)
        self.assertIn('href="/privacy" hreflang="en"', ko_p)

    def test_pages_cross_link_and_have_canonical(self):
        for path in ("/terms", "/privacy"):
            html = self.c.get(path).get_data(as_text=True)
            self.assertIn('href="/terms"', html)
            self.assertIn('href="/privacy"', html)
            self.assertIn('rel="canonical" href="https://aichartping.com%s"' % path, html)
            self.assertIn('rel="icon"', html)
            self.assertIn('href="/"', html)
            self.assertIn("<h1>", html)

    def test_cache_control_no_cache_and_no_transform(self):
        # no-transform — Cloudflare 이메일 난독화가 문의 이메일을 [email protected] 로 바꾸지 않게.
        for path in ("/terms", "/privacy"):
            r = self.c.get(path)
            cc = r.headers.get("Cache-Control") or ""
            self.assertIn("no-cache", cc)
            self.assertIn("no-transform", cc)

    def test_contact_email_is_wrapped_in_email_off_for_cloudflare(self):
        # Cloudflare Email Address Obfuscation 이 <a href="mailto:..."> 를 바꾸지 않도록
        # <!--email_off--> 로 감싼다. 라이브 HTML 원문에도 이메일이 그대로 남아야 한다.
        for path in ("/terms", "/privacy", "/terms?lang=ko", "/privacy?lang=ko"):
            html = self.c.get(path).get_data(as_text=True)
            anchor = '<a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a>'
            self.assertIn(anchor, html, path)
            self.assertIn("<!--email_off-->", html, path)
            self.assertIn("<!--/email_off-->", html, path)
            self.assertEqual(html.count("<!--email_off-->" + anchor + "<!--/email_off-->"),
                             html.count(anchor), path)


class LegalLinksInFrontendTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def _block(self, start_marker, end_marker):
        i = self.html.index(start_marker)
        j = self.html.index(end_marker, i)
        return self.html[i:j]

    def test_about_modal_has_tiny_legal_links_and_operator(self):
        i = self.html.index('id="modal-about"')
        j = self.html.index("</div>\n</div>", i)
        block = self.html[i:j]
        self.assertIn('class="ab-legal"', block)
        self.assertIn('href="/terms"', block)
        self.assertIn('href="/privacy"', block)
        self.assertIn('data-en="Terms"', block)
        self.assertIn('data-en="Privacy"', block)
        self.assertIn("이용약관", block)
        self.assertIn("개인정보처리방침", block)
        self.assertIn("운영: 이종혁", block)
        self.assertIn("Operator: Jonghyeok Lee", block)
        # 기존 소개 모달 요소는 그대로
        for keep in ('class="ab-safe"', 'class="ab-install"', 'class="ab-lic"', 'id="aboutClose"'):
            self.assertIn(keep, block, keep)

    def test_landing_bottom_has_legal_links_in_five_languages(self):
        i = self.html.index('<div class="lb-bottom">')
        j = self.html.index("</div>\n  </div>\n</div>", i)
        block = self.html[i:j]
        self.assertIn('class="lb-legal"', block)
        self.assertIn('href="/terms"', block)
        self.assertIn('href="/privacy"', block)
        for word in ("이용약관", "개인정보처리방침", "운영: 이종혁",
                     "Terms", "Privacy", "Operator: Jonghyeok Lee", "利用規約", "使用條款", "Términos"):
            self.assertIn(word, block, word)

    def test_mobile_bottom_footer_has_legal_line(self):
        i = self.html.index('<div class="safecta" id="safeCta">')
        j = self.html.index("</div>", self.html.index("</button>", i))
        block = self.html[i:j]
        self.assertIn('class="safecta-legal"', block)
        self.assertIn('href="/terms"', block)
        self.assertIn('href="/privacy"', block)
        self.assertIn("이용약관", block)
        self.assertIn("개인정보처리방침", block)
        self.assertIn("운영: 이종혁", block)
        self.assertIn('data-en="Operator: Jonghyeok Lee"', block)
        # 기존 두 버튼은 그대로(순서: 설치 안내 → 문의 → 법적 링크)
        blk = block
        self.assertLess(blk.index('class="safecta-install"'), blk.index('id="safeCtaInq"'))
        self.assertLess(blk.index('id="safeCtaInq"'), blk.index('class="safecta-legal"'))

    def test_legal_css_rules_exist_and_reference_links(self):
        self.assertIn(".about .ab-legal{", self.html)
        self.assertIn(".safecta-legal{", self.html)
        self.assertIn("#landB .lb-legal{", self.html)
        self.assertIn("#landB .lb-legal a{", self.html)
        self.assertIn(".safecta-legal a{", self.html)
        self.assertIn(".about .ab-legal a{", self.html)
        # 광고 유입(.safecta 숨김) 규칙은 그대로 남는다
        self.assertIn("html[data-ad-inflow] .safecta{display:none !important;}", self.html)

    def test_tw_and_es_dictionaries_have_legal_terms(self):
        for key in ("'이용약관'", "'개인정보처리방침'", "'운영: 이종혁'"):
            self.assertEqual(self.html.count(key + ":"), 2, key)  # ZH · ES 사전에 한 번씩


if __name__ == "__main__":
    unittest.main()
