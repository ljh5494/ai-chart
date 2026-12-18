"""AI 호출 한도 · 거래소 초대(레퍼럴) 링크 국가 판별 테스트 — 표준 라이브러리 unittest 만 쓴다.

    python3 -m unittest discover -s tests -v

네트워크는 부르지 않는다. 국가 조회(requests.get)·제미나이 호출·시세 수집은 테스트 안에서 갈아 끼운다.
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ai-limits-test-"))
os.environ.setdefault("ALERTS_WATCH", "0")
# 다른 테스트 파일(test_alerts)이 쓰는 값과 같게 맞춰, 어느 파일이 먼저 로드되어도 결과가 같게 한다.
os.environ.setdefault("PUBLIC_URL", "https://example.test")
os.environ.setdefault("PRO_ACCESS_CODES", "PRO-TEST-CODE,SECOND-CODE")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib  # noqa: E402

A = importlib.import_module("app")


class FakeResp:
    def __init__(self, status=200, body=None, text=""):
        self.status_code = status
        self._body = body
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ai-limits-case-")
        A.DATA_DIR = self.tmp
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        A._IP_COUNTRY.clear()
        A._AI_RATE.clear()
        # 마켓 목록은 캐시로 대신해 OKX 를 부르지 않게 한다.
        A._cache_write("okx_markets", [{"m": "BTCUSDT", "k": "비트코인", "e": "BTC", "q": "USDT"}])
        self._orig = {
            "_visitor_country": A._visitor_country,
            "_ai_client_ip": A._ai_client_ip,
            "_ip_country": A._ip_country,
            "_gather": A._gather,
            "_builtin_answer": A._builtin_answer,
            "_gemini_answer": A._gemini_answer,
            "_mentioned_market": A._mentioned_market,
            "ENV_GEMINI_KEY": A.ENV_GEMINI_KEY,
            "AI_RATE_MIN": A.AI_RATE_MIN,
            "AI_RATE_DAY": A.AI_RATE_DAY,
        }
        A._gather = lambda market, tf, base, extra, budget=None: {"brief": None}
        A._builtin_answer = lambda *a, **k: "내장 분석 답변"
        A._gemini_answer = lambda *a, **k: ("제미나이 답변", "gemini-test", None)
        A._mentioned_market = lambda message, market: None

    def tearDown(self):
        for k, v in self._orig.items():
            setattr(A, k, v)
        A._IP_COUNTRY.clear()
        A._AI_RATE.clear()


class CountryLookupTest(Base):
    def _patch_requests(self, calls):
        """requests.get 을 갈아 끼우고 호출 기록을 남긴다."""

        def fake_get(url, **kwargs):
            calls.append(url)
            if "country.is" in url:
                return FakeResp(200, {"ip": "8.8.8.8", "country": "us"})
            return FakeResp(200, text="US\n")

        A.requests.get = fake_get

    def tearDown(self):
        import requests
        requests.get = self._requests_get
        super().tearDown()

    def setUp(self):
        super().setUp()
        import requests
        self._requests_get = requests.get

    def test_private_and_invalid_ips_are_not_looked_up(self):
        self.assertFalse(A._is_public_ip("127.0.0.1"))
        self.assertFalse(A._is_public_ip("10.1.2.3"))
        self.assertFalse(A._is_public_ip("192.168.0.9"))
        self.assertFalse(A._is_public_ip(""))
        self.assertFalse(A._is_public_ip("not-an-ip"))
        self.assertTrue(A._is_public_ip("8.8.8.8"))
        self.assertIsNone(A._ip_country("192.168.0.9"))

    def test_country_is_response_is_parsed_and_cached(self):
        calls = []
        self._patch_requests(calls)
        self.assertEqual(A._ip_country("8.8.8.8"), "US")
        self.assertEqual(len(calls), 1)
        # 두 번째는 캐시에서 바로 나온다(네트워크 호출 없음).
        self.assertEqual(A._ip_country("8.8.8.8"), "US")
        self.assertEqual(len(calls), 1)

    def test_falls_back_to_second_provider(self):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if "country.is" in url:
                raise RuntimeError("timeout")
            return FakeResp(200, text="jp")

        A.requests.get = fake_get
        self.assertEqual(A._ip_country("1.1.1.1"), "JP")
        self.assertEqual(len(calls), 2)

    def test_failure_returns_none_and_is_remembered(self):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            raise RuntimeError("down")

        A.requests.get = fake_get
        self.assertIsNone(A._ip_country("1.1.1.1"))
        self.assertEqual(len(calls), 2)          # 두 곳 모두 시도
        self.assertIsNone(A._ip_country("1.1.1.1"))
        self.assertEqual(len(calls), 2)          # 실패도 기억해 다시 부르지 않는다

    def test_cf_ip_country_header_wins(self):
        A._ip_client_marker = None
        A._ai_client_ip = lambda: "8.8.8.8"
        with A.app.test_request_context("/", headers={"CF-IPCountry": "de"}):
            self.assertEqual(A._visitor_country(), "DE")
        with A.app.test_request_context("/", headers={"CF-IPCountry": "XX"}):
            A._visitor_country = lambda: None          # XX 는 모르는 값 → 조회로 넘어간다
            self.assertIsNone(A._visitor_country())

    def test_korean_ip_anywhere_in_forwarded_for_hides(self):
        """X-Forwarded-For 는 방문자가 바꿀 수 있으니, 앞쪽 후보 중 하나라도 KR 이면 KR 으로 본다."""
        seen = {"8.8.8.8": "US", "175.223.1.1": "KR"}
        A._ip_country = lambda ip: seen.get(ip)
        with A.app.test_request_context("/", headers={"X-Forwarded-For": "8.8.8.8, 175.223.1.1"}):
            self.assertEqual(A._visitor_country(), "KR")
        with A.app.test_request_context("/", headers={"X-Forwarded-For": "8.8.8.8"}):
            self.assertEqual(A._visitor_country(), "US")
        with A.app.test_request_context("/", headers={"X-Forwarded-For": ""}, environ_base={"REMOTE_ADDR": "175.223.1.1"}):
            self.assertEqual(A._visitor_country(), "KR")

    def test_x_forwarded_for_first_ip_is_used(self):
        with A.app.test_request_context("/", headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"}):
            self.assertEqual(A._ai_client_ip(), "203.0.113.9")
            self.assertTrue(len(A._ai_rate_key()) >= 8)
        with A.app.test_request_context("/", environ_base={"REMOTE_ADDR": "198.51.100.4"}):
            self.assertEqual(A._ai_client_ip(), "198.51.100.4")


class RefLinksTest(Base):
    def test_korean_country_hides_links(self):
        A._visitor_country = lambda: "KR"
        self.assertIsNone(A.ref_links("en"))
        self.assertIsNone(A.ref_links("ja"))

    def test_unknown_country_hides_links(self):
        A._visitor_country = lambda: None
        self.assertIsNone(A.ref_links("en"))

    def test_foreign_and_non_korean_gets_links(self):
        A._visitor_country = lambda: "US"
        links = A.ref_links("en")
        self.assertIsInstance(links, dict)
        self.assertTrue(links["okx"].startswith("http"))
        self.assertTrue(links["binance"].startswith("http"))
        self.assertEqual(links["country"], "US")
        # 2026-12-18: 일본어 화면·일본 IP 에는 거래소 초대 링크를 내려주지 않는다(네오앱 재심사 대응).
        self.assertIsNone(A.ref_links("ja"))

    def test_japanese_country_hides_links(self):
        A._visitor_country = lambda: "JP"
        for lang in ("en", "ja", "tw", "es"):
            self.assertIsNone(A.ref_links(lang), lang)

    def test_korean_language_hides_links_even_abroad(self):
        A._visitor_country = lambda: "US"
        self.assertIsNone(A.ref_links("ko"))
        self.assertIsNone(A.ref_links("ko-KR"))
        self.assertIsNone(A.ref_links(""))

    def test_load_route_carries_ref_links_only_when_allowed(self):
        client = A.app.test_client()
        A._visitor_country = lambda: "US"
        body = client.get("/api/load?lang=en").get_json()
        self.assertIsInstance(body.get("refLinks"), dict)
        self.assertTrue(body["refLinks"]["okx"].startswith("http"))
        body = client.get("/api/load?lang=ko").get_json()
        self.assertIsNone(body.get("refLinks"))
        body = client.get("/api/load?lang=ja").get_json()
        self.assertIsNone(body.get("refLinks"))
        A._visitor_country = lambda: "KR"
        body = client.get("/api/load?lang=en").get_json()
        self.assertIsNone(body.get("refLinks"))
        A._visitor_country = lambda: None
        body = client.get("/api/load?lang=en").get_json()
        self.assertIsNone(body.get("refLinks"))

    def test_page_html_has_no_referral_urls(self):
        """화면 소스(index.html)에 거래소 초대 주소·추천 코드가 남아 있지 않아야 한다."""
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "index.html")
        with open(path, "r", encoding="utf-8") as fp:
            page = fp.read()
        for needle in ("WTSPLKML", "CPA_008K5NE5J7", "okx.com/join", "binance.com/activity"):
            self.assertNotIn(needle, page)


class AiRateLimitTest(Base):
    def test_minute_limit_blocks_then_frees_after_window(self):
        now = 1_800_000_000.0
        for _ in range(A.AI_RATE_MIN):
            ok, why, _wait = A._ai_rate_check("k1", now)
            self.assertTrue(ok, why)
        ok, why, wait = A._ai_rate_check("k1", now)
        self.assertFalse(ok)
        self.assertEqual(why, "min")
        self.assertGreater(wait, 0)
        # 창(60초)이 지나면 다시 열린다.
        ok, why, _wait = A._ai_rate_check("k1", now + A.AI_RATE_WINDOW + 0.1)
        self.assertTrue(ok, why)

    def test_daily_limit(self):
        A.AI_RATE_MIN = 1000
        A.AI_RATE_DAY = 3
        now = 1_800_000_000.0
        for _ in range(3):
            self.assertTrue(A._ai_rate_check("k2", now)[0])
        ok, why, _wait = A._ai_rate_check("k2", now + 120)
        self.assertFalse(ok)
        self.assertEqual(why, "day")
        # 다음 날(한국 시간 자정 이후)에는 다시 열린다.
        ok, why, _wait = A._ai_rate_check("k2", now + 24 * 3600)
        self.assertTrue(ok, why)

    def test_keys_are_counted_apart(self):
        now = 1_800_000_000.0
        for _ in range(A.AI_RATE_MIN):
            A._ai_rate_check("a", now)
        self.assertFalse(A._ai_rate_check("a", now)[0])
        self.assertTrue(A._ai_rate_check("b", now)[0])

    def test_limit_survives_between_workers(self):
        """gunicorn 워커가 여럿이라 한도 기록은 파일에 남는다(메모리를 비워도 유지)."""
        now = 1_800_000_000.0
        for _ in range(A.AI_RATE_MIN):
            self.assertTrue(A._ai_rate_check("w", now)[0])
        A._AI_RATE.clear()                      # 다른 워커의 메모리라고 치자
        ok, why, _wait = A._ai_rate_check("w", now)
        self.assertFalse(ok)
        self.assertEqual(why, "min")

    def _chat(self, client, payload):
        return client.post("/api/ai-chat", json=payload).get_json()

    def test_server_key_requests_are_limited(self):
        A.ENV_GEMINI_KEY = "server-key"
        client = A.app.test_client()
        base = {"market": "NVDA", "tf": "15m", "message": "차트 어때", "lang": "ko"}
        for _ in range(A.AI_RATE_MIN):
            body = self._chat(client, dict(base))
            self.assertNotIn("limited", body)
            self.assertEqual(body["mode"], "gemini")
        body = self._chat(client, dict(base))
        self.assertEqual(body["mode"], "builtin")          # 내장 분석으로 대신 답한다
        self.assertEqual(body["limited"]["why"], "min")
        self.assertIn("질문", body["answer"])
        self.assertEqual(body["gemini"]["error"], "rate_min")

    def test_client_supplied_key_is_not_limited(self):
        A.ENV_GEMINI_KEY = "server-key"
        client = A.app.test_client()
        for _ in range(A.AI_RATE_MIN + 3):
            body = self._chat(client, {"market": "NVDA", "tf": "15m", "message": "차트 어때",
                                       "lang": "ko", "apiKey": "AIza-mine"})
            self.assertNotIn("limited", body)
            self.assertEqual(body["mode"], "gemini")


if __name__ == "__main__":
    unittest.main()
