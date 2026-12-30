"""대역폭 다이어트 — 응답 압축(brotli/gzip)·ETag 304·캐시 헤더 검증(2026-12-31).

Render 무료 대역폭(월 5 GB)을 넘겨 12/30~31 사이 사이트가 멈춘 뒤 넣은 절감 장치다.
  - `/`(index.html 1.79 MB) 는 Accept-Encoding 에 따라 brotli(우선) 또는 gzip 으로 압축돼 나간다.
  - 압축하지 않은 요청(Accept-Encoding 없음)에는 원래 본문 그대로 — 기존 동작 유지.
  - `/`·`/ja`·`/whatif`·`/api/load` 는 ETag 를 달고, 다시 물으면 304(본문 0바이트)로 답한다.
  - `/terms`·`/privacy` 는 no-cache, no-transform 그대로이고 origin 압축 대상에서 뺀다.
  - `/api/stock-catalog` 캐시는 30분 -> 6시간, `/api/load` 는 private, no-cache.
  - 김프 폴링 간격은 12초 -> 30초(index.html 두 곳).
"""
import brotli
import gzip
import importlib
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_TMP = tempfile.mkdtemp(prefix="bwdiet-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
sys.path.insert(0, ROOT)
A = importlib.import_module("app")
CLIENT = A.app.test_client()

INDEX = os.path.join(ROOT, "index.html")
WHATIF = os.path.join(ROOT, "whatif.html")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class AcceptEncodingPickTest(unittest.TestCase):
    def test_q_values(self):
        self.assertEqual(A._ae_quality("gzip, br;q=0.9", "br"), 0.9)
        self.assertEqual(A._ae_quality("gzip, deflate, br", "br"), 1.0)
        self.assertIsNone(A._ae_quality("gzip", "br"))
        self.assertEqual(A._ae_quality("br;q=0, gzip", "br"), 0.0)

    def test_pick_prefers_br_then_gzip(self):
        with A.app.test_request_context("/", headers={"Accept-Encoding": "gzip, deflate, br, zstd"}):
            self.assertEqual(A._accept_encoding_pick(), "br")
        with A.app.test_request_context("/", headers={"Accept-Encoding": "gzip"}):
            self.assertEqual(A._accept_encoding_pick(), "gzip")
        with A.app.test_request_context("/", headers={"Accept-Encoding": "br;q=0, gzip"}):
            self.assertEqual(A._accept_encoding_pick(), "gzip")
        with A.app.test_request_context("/"):
            self.assertIsNone(A._accept_encoding_pick())


class PageCompressionTest(unittest.TestCase):
    def test_index_plain_without_accept_encoding(self):
        r = CLIENT.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.headers.get("Content-Encoding"))
        self.assertEqual(len(r.data), os.path.getsize(INDEX))

    def test_index_brotli(self):
        r = CLIENT.get("/", headers={"Accept-Encoding": "gzip, deflate, br"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "br")
        self.assertIn("Accept-Encoding", r.headers.get("Vary") or "")
        plain = CLIENT.get("/").data
        self.assertEqual(brotli.decompress(r.data), plain)
        # 1.79 MB -> 0.5 MB 아래(실제로는 brotli q9 로 약 0.40 MB)
        self.assertLess(len(r.data), len(plain) * 0.30)

    def test_index_gzip(self):
        r = CLIENT.get("/", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "gzip")
        plain = CLIENT.get("/").data
        self.assertEqual(gzip.decompress(r.data), plain)
        self.assertLess(len(r.data), len(plain) * 0.40)

    def test_ja_clean_page_compresses_and_keeps_no_cache(self):
        r = CLIENT.get("/ja", headers={"Accept-Encoding": "br"})
        self.assertEqual(r.status_code, 200)
        cc = r.headers.get("Cache-Control") or ""
        self.assertIn("no-cache", cc)
        self.assertIn("no-transform", cc)
        self.assertEqual(r.headers.get("Content-Encoding"), "br")
        self.assertIn('id="modal-about"', brotli.decompress(r.data).decode("utf-8"))

    def test_index_sends_no_transform_so_cloudflare_passes_brotli_through(self):
        # 2026-12-31 라이브 확인: no-transform 이 없으면 Cloudflare 가 HTML 을 풀었다가 다시 압축해
        # 513 KB(ETag 없음)로 돌려보냈다. no-transform 이면 origin 의 brotli(약 369 KB)+ETag 가 그대로 간다.
        for path in ("/", "/index.html", "/?clean=1"):
            r = CLIENT.get(path)
            cc = r.headers.get("Cache-Control") or ""
            self.assertIn("no-cache", cc, path)
            self.assertIn("no-transform", cc, path)
            self.assertTrue(r.headers.get("ETag"), path)

    def test_whatif_compresses_and_keeps_no_transform(self):
        r = CLIENT.get("/whatif", headers={"Accept-Encoding": "br"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "br")
        cc = r.headers.get("Cache-Control") or ""
        self.assertIn("no-cache", cc)
        self.assertIn("no-transform", cc)
        plain = CLIENT.get("/whatif")
        self.assertEqual(brotli.decompress(r.data), plain.data)

    def test_legal_pages_are_not_touched(self):
        for path in ("/terms", "/privacy"):
            r = CLIENT.get(path, headers={"Accept-Encoding": "br, gzip"})
            self.assertEqual(r.status_code, 200, path)
            self.assertFalse(r.headers.get("Content-Encoding"), path)
            cc = r.headers.get("Cache-Control") or ""
            self.assertIn("no-cache", cc)
            self.assertIn("no-transform", cc)

    def test_tiny_json_not_compressed(self):
        # 1 KB 미만 응답은 압축해도 커지므로 그대로 보낸다.
        r = CLIENT.get("/healthz", headers={"Accept-Encoding": "br"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.headers.get("Content-Encoding"))


class PageEtagTest(unittest.TestCase):
    def test_index_etag_304(self):
        r = CLIENT.get("/")
        etag = r.headers.get("ETag")
        self.assertTrue(etag and etag.startswith('W/"'))
        r2 = CLIENT.get("/", headers={"If-None-Match": etag, "Accept-Encoding": "br"})
        self.assertEqual(r2.status_code, 304)
        self.assertEqual(r2.data, b"")
        # 다른 값이면 200
        r3 = CLIENT.get("/", headers={"If-None-Match": 'W/"nope"'})
        self.assertEqual(r3.status_code, 200)

    def test_ja_etag_304(self):
        r = CLIENT.get("/ja")
        etag = r.headers.get("ETag")
        self.assertTrue(etag)
        r2 = CLIENT.get("/ja", headers={"If-None-Match": etag})
        self.assertEqual(r2.status_code, 304)

    def test_whatif_etag_304(self):
        r = CLIENT.get("/whatif")
        etag = r.headers.get("ETag")
        self.assertTrue(etag)
        r2 = CLIENT.get("/whatif", headers={"If-None-Match": etag})
        self.assertEqual(r2.status_code, 304)
        # ?qa=1 이면 내용이 달라(GA4 블록 교체) 새 ETag
        r3 = CLIENT.get("/whatif?qa=1", headers={"If-None-Match": etag})
        self.assertEqual(r3.status_code, 200)
        self.assertNotEqual(r3.headers.get("ETag"), etag)


class ApiCacheHeaderTest(unittest.TestCase):
    def test_api_load_private_no_cache_and_etag(self):
        r = CLIENT.get("/api/load?lang=ko")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Cache-Control"), "private, no-cache")
        etag = r.headers.get("ETag")
        self.assertTrue(etag)
        r2 = CLIENT.get("/api/load?lang=ko", headers={"If-None-Match": etag})
        self.assertEqual(r2.status_code, 304)
        self.assertEqual(r2.data, b"")

    def test_stock_catalog_cache_six_hours(self):
        r = CLIENT.get("/api/stock-catalog")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Cache-Control"), "public, max-age=21600")
        # 기존 gzip 경로는 그대로 (이중 압축 금지)
        gz = CLIENT.get("/api/stock-catalog", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(gz.headers.get("Content-Encoding"), "gzip")
        self.assertEqual(gz.headers.get("Cache-Control"), "public, max-age=21600")
        self.assertEqual(gzip.decompress(gz.data), r.data)
        # brotli 압축본이 있으면 br 로 — gzip 보다 작다(워밍은 기다려서 확정)
        if A._brotli is not None:
            A._catalog_warm_br()
            br = CLIENT.get("/api/stock-catalog", headers={"Accept-Encoding": "gzip, br"})
            self.assertEqual(br.headers.get("Content-Encoding"), "br")
            self.assertEqual(br.headers.get("Cache-Control"), "public, max-age=21600")
            self.assertLess(len(br.data), len(gz.data))
            self.assertEqual(brotli.decompress(br.data), r.data)


class CatalogEtagAndFetchCacheTest(unittest.TestCase):
    def test_catalog_etag_304(self):
        r = CLIENT.get("/api/stock-catalog")
        etag = r.headers.get("ETag")
        self.assertTrue(etag)
        r2 = CLIENT.get("/api/stock-catalog", headers={"If-None-Match": etag, "Accept-Encoding": "gzip, br"})
        self.assertEqual(r2.status_code, 304)
        self.assertEqual(r2.data, b"")
        self.assertEqual(r2.headers.get("Cache-Control"), "public, max-age=21600")

    def test_frontend_api_opts_into_http_cache_for_catalog_and_load(self):
        html = read(INDEX)
        self.assertIn("path.indexOf('api/stock-catalog') === 0 ? 'default'", html)
        # /api/load 만 no-cache(304 재확인), 시세 등 나머지는 그대로 no-store
        self.assertIn("path.indexOf('api/load') === 0 ? 'no-cache' : 'no-store'", html)


class EncCacheTest(unittest.TestCase):
    def test_small_bodies_do_not_evict_big_page_cache(self):
        # 라이브 확인(2026-12-31): 예전에는 동적 JSON 까지 64건 캐시에 쌓여 통째로 비울 때
        # index.html brotli 압축본까지 지워졌다. 작은 본문은 캐시를 건드리지 않아야 한다.
        A._compressed_body(b"x" * 300_000, "br")
        before = set(A._ENC_CACHE)
        self.assertTrue(before)
        for i in range(200):
            A._compressed_body(("{\"i\":%d,\"p\":1.23}" % i).encode() * 30, "br")
        self.assertEqual(set(A._ENC_CACHE), before)
        self.assertLessEqual(len(A._ENC_CACHE), A._ENC_CACHE_MAX)


class FrontendKimpIntervalTest(unittest.TestCase):
    def test_kimp_poll_is_30s_both_places(self):
        html = read(INDEX)
        self.assertIn("Date.now() - S.kimpAt < 30000", html)
        self.assertIn("Date.now() - (S.kimpAt || 0) < 30000", html)
        self.assertNotIn("Date.now() - S.kimpAt < 12000", html)
        self.assertNotIn("Date.now() - (S.kimpAt || 0) < 12000", html)

    def test_web_chart_index_in_sync(self):
        web = os.path.abspath(os.path.join(ROOT, "..", "..", "web-chart", "index.html"))
        if not os.path.exists(web):
            self.skipTest("web-chart/index.html 없음")
        self.assertEqual(read(web), read(INDEX), "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


if __name__ == "__main__":
    unittest.main()
