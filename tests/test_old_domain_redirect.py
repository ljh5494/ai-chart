"""구 도메인(ai-chart-nh1b.onrender.com) → aichartping.com 301 리다이렉트 검증.

2026-12-16 요청:
  - 옛 주소로 들어온 '페이지' 요청(GET/HEAD)은 새 주소로 **301** — 경로·쿼리스트링 유지
    (`/?r=medium` → `https://aichartping.com/?r=medium`).
  - Render 헬스체크(/healthz)·API(/api/)·robots/sitemap·정적 파일(PWA·차트 엔진)은 옛 도메인에서도 200.
  - Host 가 aichartping.com·localhost·127.0.0.1 이면 리다이렉트하지 않는다(무한 루프 방지).
  - 프록시 뒤에서는 X-Forwarded-Host 를 먼저 본다(Render gunicorn).
"""
import importlib
import os
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="olddomain-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

A = importlib.import_module("app")

OLD_HOST = "ai-chart-nh1b.onrender.com"
OLD_BASE = "http://" + OLD_HOST
NEW_BASE = "https://aichartping.com"
ORIGIN = "https://aichartping.com"


class OldDomainRedirectTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def get_old(self, path):
        return self.c.get(path, base_url=OLD_BASE)

    # ── 옛 도메인: 페이지는 301 ───────────────────────────
    def test_old_root_301(self):
        r = self.get_old("/")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/")

    def test_old_root_keeps_query(self):
        r = self.get_old("/?r=medium")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/?r=medium")

    def test_old_root_keeps_multiple_params(self):
        r = self.get_old("/?lang=en&r=medium")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/?lang=en&r=medium")

    def test_old_index_html_301(self):
        r = self.get_old("/index.html")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/index.html")

    def test_old_unknown_page_path_301(self):
        # 새 도메인에서 404 가 되더라도 페이지 이동은 유지한다(북마크·잘못된 링크가 새 주소로 모이게).
        r = self.get_old("/some-page?x=1")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/some-page?x=1")

    def test_old_head_301(self):
        r = self.c.head("/?r=medium", base_url=OLD_BASE)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/?r=medium")

    def test_old_post_not_redirected(self):
        # 페이지가 아닌 요청(POST)은 옛 도메인에서 리다이렉트하지 않는다(메서드가 301 로 바뀌면 안 됨).
        r = self.c.post("/", base_url=OLD_BASE)
        self.assertNotEqual(r.status_code, 301)

    # ── 옛 도메인: 예외 경로는 200 ────────────────────────
    def test_old_healthz_200(self):
        r = self.get_old("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json().get("ok"), True)

    def test_old_api_200(self):
        r = self.get_old("/api/stats")
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(r.get_json())

    def test_old_robots_200(self):
        r = self.get_old("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sitemap: " + ORIGIN + "/sitemap.xml", r.get_data(as_text=True))

    def test_old_sitemap_200(self):
        r = self.get_old("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        self.assertIn(ORIGIN + "/", r.get_data(as_text=True))

    def test_old_static_files_200(self):
        for path in ("/manifest.webmanifest", "/sw.js", "/draw-geom.js",
                     "/icon-192.png", "/apple-touch-icon.png",
                     "/vendor/lightweight-charts.standalone.production.js"):
            r = self.get_old(path)
            self.assertEqual(r.status_code, 200, path)
            r.close()
        # 파비콘도 2026-12-21 CP 모노그램으로 생겼다 — 옛 도메인에서도 200 으로 그대로 준다(리다이렉트 안 됨).
        r = self.get_old("/favicon.ico")
        self.assertEqual(r.status_code, 200)
        r.close()

    # ── 새 도메인·로컬: 리다이렉트 없음(루프 방지) ────────
    def test_new_domain_not_redirected(self):
        for path in ("/", "/?qa=1", "/?r=medium", "/?lang=ja"):
            r = self.c.get(path, base_url=NEW_BASE)
            self.assertEqual(r.status_code, 200, path)
            self.assertIsNone(r.headers.get("Location"), path)

    def test_local_not_redirected(self):
        for base in ("http://127.0.0.1:5000", "http://localhost:5000"):
            r = self.c.get("/?r=medium", base_url=base)
            self.assertEqual(r.status_code, 200, base)
            self.assertIsNone(r.headers.get("Location"), base)

    # ── X-Forwarded-Host (Render 프록시) ─────────────────
    def test_forwarded_host_old_301(self):
        r = self.c.get("/?r=medium", headers={"X-Forwarded-Host": OLD_HOST})
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/?r=medium")

    def test_forwarded_host_new_not_redirected(self):
        r = self.c.get("/", headers={"X-Forwarded-Host": "aichartping.com"})
        self.assertEqual(r.status_code, 200)

    def test_forwarded_host_wins_over_host(self):
        # 프록시가 Host 를 내부 주소로 바꿔도 원래 호스트(X-Forwarded-Host)로 판단한다.
        r = self.c.get("/?r=medium", base_url="http://localhost:8000",
                       headers={"X-Forwarded-Host": OLD_HOST})
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers["Location"], ORIGIN + "/?r=medium")


if __name__ == "__main__":
    unittest.main()
