"""llms.txt — llmstxt.org 형식 AI 안내 파일(/llms.txt) 검증.

2026-12-27 — Stepthrough Maker Notes #2 팁(사용자 승인 "3번은 그렇게해"):
  - 저장소 루트 llms.txt 를 GET /llms.txt 가 text/plain; charset=utf-8 · 200 으로 내려준다(robots·sitemap 과 같은 방식).
  - llmstxt.org 표준: H1 하나(# ChartPing) → blockquote 한 줄 요약 → H2 섹션의 링크 목록.
  - 실제로 있는 페이지만 가리킨다: 영문/한국어 앱, /whatif(영문·한국어), GitHub 저장소, /terms, /privacy.
  - 안심 문구: no signup · no wallet connection · no paid signal rooms · no real-money trading (simulation only).
  - 공개 문서에 운영자 실명(이종혁 · Jonghyeok Lee)은 0건 — 실명은 /terms·/privacy 법적 페이지에만.
  - 옛 도메인에서도 /llms.txt 는 301 없이 200.
"""
import importlib
import os
import re
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="llms-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
LLMS_FILE = os.path.join(ROOT, "llms.txt")
WEB = os.path.abspath(os.path.join(ROOT, "..", "..", "web-chart"))

A = importlib.import_module("app")

ORIGIN = "https://aichartping.com"
OLD_HOST = "ai-chart-nh1b.onrender.com"
REQUIRED_URLS = [
    ORIGIN + "/?lang=en",
    ORIGIN + "/",
    ORIGIN + "/whatif?lang=en",
    ORIGIN + "/whatif",
    "https://github.com/ljh5494/ai-chart",
    ORIGIN + "/terms",
    ORIGIN + "/privacy",
]
FORBIDDEN_NAMES = ("이종혁", "jonghyeok", "jong hyeok", "lee jonghyuk", "jonghyeok lee")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class LlmsTxtRouteTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_file_exists_at_repo_root(self):
        self.assertTrue(os.path.isfile(LLMS_FILE), "repos/ai-chart/llms.txt 가 없습니다")

    def test_route_200_text_plain_utf8(self):
        r = self.c.get("/llms.txt")
        self.assertEqual(r.status_code, 200)
        ct = r.headers.get("Content-Type", "")
        self.assertIn("text/plain", ct)
        self.assertIn("charset=utf-8", ct.lower())
        self.assertEqual(r.headers.get("Cache-Control"), "public, max-age=3600")
        body = r.get_data(as_text=True)
        self.assertTrue(body.startswith("# ChartPing\n"))
        self.assertEqual(body.strip(), read(LLMS_FILE).strip(), "응답 본문이 llms.txt 파일과 다릅니다")

    def test_head_200(self):
        r = self.c.head("/llms.txt")
        self.assertEqual(r.status_code, 200)

    def test_old_domain_serves_200_not_redirect(self):
        r = self.c.get("/llms.txt", base_url="http://" + OLD_HOST)
        self.assertEqual(r.status_code, 200)
        self.assertIn("# ChartPing", r.get_data(as_text=True))

    def test_new_domain_200_no_redirect(self):
        r = self.c.get("/llms.txt", base_url=ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.headers.get("Location"))

    def test_not_robots_replaced(self):
        # robots.txt 는 그대로다 — sitemap 줄은 유지되고 llms.txt 라우트가 그것을 가리지 않는다.
        r = self.c.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sitemap: " + ORIGIN + "/sitemap.xml", r.get_data(as_text=True))


class LlmsTxtContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = read(LLMS_FILE)
        cls.lines = cls.body.splitlines()

    def test_llmstxt_org_structure(self):
        # H1 은 문서 맨 첫 줄에 하나만, 바로 다음에 blockquote(>) 요약.
        self.assertTrue(self.lines[0].startswith("# "))
        h1 = [ln for ln in self.lines if ln.startswith("# ")]
        self.assertEqual(h1, ["# ChartPing"])
        first_nonblank = next(i for i, ln in enumerate(self.lines) if i > 0 and ln.strip())
        self.assertEqual(first_nonblank, 2, "H1 다음 줄은 비고 그다음이 blockquote 여야 합니다")
        self.assertTrue(self.lines[2].startswith("> "), "요약은 blockquote(>) 한 줄이어야 합니다")
        # H2 섹션이 하나 이상 있고, 그 아래 마크다운 링크 목록이 있다.
        h2 = [ln for ln in self.lines if ln.startswith("## ")]
        self.assertGreaterEqual(len(h2), 3)
        self.assertIn("## Optional", h2)
        self.assertRegex(self.body, r"\n- \[[^\]]+\]\(https://[^)]+\)")

    def test_summary_reassurance_line(self):
        quote = self.lines[2]
        self.assertIn("No signup", quote)
        self.assertIn("no wallet connection", quote)
        self.assertIn("no paid signal rooms", quote)
        self.assertIn("no real-money trading (simulation only)", quote)
        self.assertIn("차트핑", quote)

    def test_required_urls_present(self):
        for u in REQUIRED_URLS:
            self.assertIn(u, self.body, "필수 주소 누락: " + u)

    def test_all_links_are_known_https_hosts(self):
        links = re.findall(r"\]\((https?://[^)\s]+)\)", self.body)
        self.assertGreaterEqual(len(links), 6)
        for u in links:
            self.assertTrue(u.startswith("https://"), "http 링크: " + u)
        # 마크다운 링크가 아닌 괄호 없는 링크도 있어야 한다(한국어 /whatif).
        self.assertIn("Korean version: " + ORIGIN + "/whatif", self.body)

    def test_feature_and_game_names(self):
        for needle in (
            "six exchanges", "OKX", "Binance", "Upbit", "Bithumb", "Bitget", "Coinbase",
            "Ichimoku", "RSI", "MACD", "Bollinger", "Auto draw",
            "AI chart assistant", "Gemini API",
            "Analysis / News / My assets", "localStorage", "no API keys",
            "Battle vs AI", "10-min 100x survival", "Friends duel", "$1 to $1,000,000",
            "Telegram alerts", "PWA",
            "Korean, English, Japanese, Traditional Chinese, Spanish",
        ):
            self.assertIn(needle, self.body, "내용 누락: " + needle)

    def test_not_a_broker_and_simulation_only(self):
        low = self.body.lower()
        self.assertIn("not a broker", low)
        self.assertIn("paper trading with virtual money", low)
        self.assertIn("nothing on the site is investment advice", low)
        self.assertIn("no deposit requests", low)

    def test_no_operator_real_name(self):
        low = self.body.lower()
        for name in FORBIDDEN_NAMES:
            self.assertNotIn(name.lower(), low, "공개 llms.txt 에 실명이 들어갔습니다: " + name)

    def test_web_chart_copy_matches_when_present(self):
        if not os.path.isdir(WEB):
            self.skipTest("web-chart/ 사본이 없는 환경")
        copy = os.path.join(WEB, "llms.txt")
        self.assertTrue(os.path.isfile(copy), "web-chart/llms.txt 사본이 없습니다")
        self.assertEqual(read(copy).strip(), self.body.strip(), "web-chart/llms.txt 이 원본과 다릅니다")


if __name__ == "__main__":
    unittest.main()
