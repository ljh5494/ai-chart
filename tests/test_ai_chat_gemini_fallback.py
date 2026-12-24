"""AI 채팅(/api/ai-chat) 제미나이 응답 지연·폴백 회귀 테스트 — 표준 라이브러리 unittest 만 쓴다.

    python3 -m unittest tests.test_ai_chat_gemini_fallback -v

네트워크는 부르지 않는다. requests.post·_gather·_gemini_* 는 테스트 안에서 갈아 끼운다.

2026-12-24 라이브 실측: 앞단 컨텍스트 수집이 5~7초를 먹어 11초 예산 중 제미나이 몫이 3초 남짓만
남았고, 1순위 모델(gemini-3.5-flash-lite)이 UNAVAILABLE(503)을 반환하면 남은 0.83초 때문에
2순위 모델을 시도조차 못 하고 timeout 내장 폴백으로 떨어졌다.
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ai-chat-gemini-test-"))
os.environ.setdefault("ALERTS_WATCH", "0")
os.environ.setdefault("PUBLIC_URL", "https://example.test")
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib  # noqa: E402
import requests  # noqa: E402

A = importlib.import_module("app")


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.text = ""

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def ok_resp(text):
    return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


def err_resp(status, code, msg=""):
    return FakeResp(status, {"error": {"status": code, "message": msg}})


def _model_of(url):
    return url.split("/models/")[1].split(":")[0]


class GeminiFallbackTest(unittest.TestCase):
    def setUp(self):
        self._post = A.requests.post
        self._discover = A._gemini_discover
        A._gemini_discover = lambda *a, **k: ()      # 목록 API 로 나가지 않게

    def tearDown(self):
        A.requests.post = self._post
        A._gemini_discover = self._discover

    # ── 예산 상수 ──────────────────────────────────────────────
    def test_budget_constants_keep_gemini_share_under_render_timeout(self):
        self.assertGreaterEqual(A.CHAT_BUDGET, 20.0)
        self.assertLessEqual(A.CHAT_BUDGET, 24.0)             # Render Gunicorn 30초 worker timeout 안쪽
        self.assertLess(A.CHAT_BUDGET, 30.0)
        self.assertLessEqual(A.CTX_BUDGET, 6.0)               # 수집은 6초에서 끊는다
        self.assertGreaterEqual(A.GEMINI_RESERVE, 14.0)       # 제미나이 몫 14~16초 보장
        self.assertGreaterEqual(A.CHAT_BUDGET - A.CTX_BUDGET, A.GEMINI_RESERVE)
        self.assertGreaterEqual(A.GEMINI_TRY_TIMEOUT, 9.0)
        self.assertLessEqual(A.GEMINI_TRY_TIMEOUT, 10.0)

    # ── 모델 폴백 ──────────────────────────────────────────────
    def test_first_model_unavailable_falls_through_to_second_model(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "timeout": timeout, "body": json})
            if _model_of(url) == "gemini-3.5-flash-lite":
                return err_resp(503, "UNAVAILABLE", "The model is overloaded. Please try again later.")
            return ok_resp("두 번째 모델 답변")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "지금 추세?", [], time.time() + A.GEMINI_RESERVE,
                                            "ko", trace)
        self.assertEqual(text, "두 번째 모델 답변")
        self.assertEqual(model, "gemini-3.6-flash")
        self.assertIsNone(err)
        self.assertEqual([_model_of(c["url"]) for c in calls], ["gemini-3.5-flash-lite", "gemini-3.6-flash"])
        self.assertEqual(calls[0]["timeout"], A.GEMINI_TRY_TIMEOUT)   # 16초 예산이어도 한 모델은 최대 10초
        self.assertEqual(trace[0]["m"], "gemini-3.5-flash-lite")
        self.assertEqual(trace[0]["r"], "unavailable(UNAVAILABLE)")
        self.assertEqual(trace[1]["m"], "gemini-3.6-flash")
        self.assertEqual(trace[1]["r"], "ok")
        self.assertNotIn("test-key", repr(trace))                      # 키는 trace 에 남지 않는다

    def test_quota_and_no_model_fall_through(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(_model_of(url))
            name = _model_of(url)
            if name == "gemini-3.5-flash-lite":
                return err_resp(429, "RESOURCE_EXHAUSTED", "Quota exceeded")
            if name == "gemini-3.6-flash":
                return err_resp(404, "NOT_FOUND", "models/... is not found")
            return ok_resp("세 번째 모델 답변")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", trace)
        self.assertEqual(text, "세 번째 모델 답변")
        self.assertEqual(model, "gemini-3.8-flash")
        self.assertIsNone(err)
        self.assertEqual([t["r"] for t in trace], ["quota", "no_model", "ok"])

    def test_bad_key_stops_immediately(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(_model_of(url))
            return err_resp(403, "PERMISSION_DENIED", "API key not valid")

        A.requests.post = fake_post
        text, model, err = A._gemini_answer("bad-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", [])
        self.assertIsNone(text)
        self.assertEqual(err, "bad_key")
        self.assertEqual(calls, ["gemini-3.5-flash-lite"])            # 키 오류는 다른 모델도 같다

    # ── thinkingConfig 타임아웃 재시도 · 호출 상한 ────────────────
    def test_timeout_retries_same_model_without_thinking(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "body": json, "timeout": timeout})
            if len(calls) == 1:
                raise requests.exceptions.Timeout("slow")
            return ok_resp("빠른 본문 답변")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", trace)
        self.assertEqual(text, "빠른 본문 답변")
        self.assertEqual(model, "gemini-3.5-flash-lite")
        self.assertIsNone(err)
        self.assertEqual(len(calls), 2)
        self.assertEqual(_model_of(calls[0]["url"]), "gemini-3.5-flash-lite")
        self.assertIn("thinkingConfig", calls[0]["body"]["generationConfig"])
        self.assertEqual(_model_of(calls[1]["url"]), "gemini-3.5-flash-lite")
        self.assertNotIn("thinkingConfig", calls[1]["body"]["generationConfig"])
        self.assertEqual([t["r"] for t in trace], ["timeout", "ok"])

    def test_timeout_twice_moves_on_to_next_model(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            name = _model_of(url)
            calls.append(name)
            if name == "gemini-3.5-flash-lite":
                raise requests.exceptions.Timeout("slow twice")
            return ok_resp("다음 모델 답변")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", trace)
        self.assertEqual(text, "다음 모델 답변")
        self.assertEqual(model, "gemini-3.6-flash")
        self.assertEqual(calls, ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash"])
        self.assertEqual([t["r"] for t in trace], ["timeout", "timeout", "ok"])

    def test_per_try_timeout_never_exceeds_ten_seconds_or_remaining_budget(self):
        seen = []

        def fake_post(url, headers=None, json=None, timeout=None):
            seen.append(timeout)
            return ok_resp("답변")

        A.requests.post = fake_post
        # 남은 예산 16초 → 호출 상한 10초
        A._gemini_answer("test-key", "ctx", "질문", [], time.time() + 16.0, "ko", [])
        # 남은 예산 5초 → 남은 시간 안에서 끊는다
        A._gemini_answer("test-key", "ctx", "질문", [], time.time() + 5.0, "ko", [])
        self.assertEqual(len(seen), 2)
        self.assertLessEqual(seen[0], A.GEMINI_TRY_TIMEOUT)
        self.assertGreaterEqual(seen[0], A.GEMINI_TRY_TIMEOUT - 0.05)
        self.assertLessEqual(seen[1], 5.0)
        self.assertGreater(seen[1], 1.2)

    def test_400_with_thinking_retries_fast_body(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(json)
            if len(calls) == 1:
                return err_resp(400, "INVALID_ARGUMENT", "Unknown name \"thinkingConfig\"")
            return ok_resp("빠른 본문 답변")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", trace)
        self.assertEqual(text, "빠른 본문 답변")
        self.assertIn("thinkingConfig", calls[0]["generationConfig"])
        self.assertNotIn("thinkingConfig", calls[1]["generationConfig"])
        self.assertEqual(trace[0]["r"], "bad_request(thinkingConfig 빼고 재시도)")
        self.assertEqual(trace[1]["r"], "ok")

    def test_exhausted_deadline_skips_network_entirely(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(url)
            return ok_resp("이건 불리면 안 된다")

        A.requests.post = fake_post
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + 0.5, "ko", [])
        self.assertIsNone(text)
        self.assertEqual(err, "timeout")
        self.assertEqual(calls, [])

    def test_all_models_fail_returns_error_with_full_trace(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(_model_of(url))
            return err_resp(503, "UNAVAILABLE", "overloaded")

        A.requests.post = fake_post
        trace = []
        text, model, err = A._gemini_answer("test-key", "ctx", "질문", [], time.time() + A.GEMINI_RESERVE, "ko", trace)
        self.assertIsNone(text)
        self.assertEqual(err, "unavailable")
        self.assertEqual(calls, list(A.GEMINI_MODELS))       # 남은 예산으로 모든 후보를 시도한다
        self.assertEqual([t["m"] for t in trace], list(A.GEMINI_MODELS))


class ChatRouteBudgetTest(unittest.TestCase):
    """앞단 수집이 느려도 /api/ai-chat 이 제미나이 몫(GEMINI_RESERVE초)을 지키는지."""

    def setUp(self):
        self._orig = {k: getattr(A, k) for k in
                      ("_gather", "_mentioned_market", "_gemini_answer", "ENV_GEMINI_KEY",
                       "DATA_DIR", "CACHE_DIR", "CHAT_BUDGET", "CTX_BUDGET", "GEMINI_RESERVE")}
        self.tmp = tempfile.mkdtemp(prefix="ai-chat-route-")
        A.DATA_DIR = self.tmp
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        A.ENV_GEMINI_KEY = ""

    def tearDown(self):
        for k, v in self._orig.items():
            setattr(A, k, v)

    def _empty_ctx(self):
        return {"brief": None, "quote": None, "screen": None, "news": [], "extra": None, "extraMarket": None}

    def _post_chat(self, seen):
        def fake_answer(api_key, ctx_text, message, history, deadline, lang="ko", trace=None):
            seen["left"] = deadline - time.time()
            return "제미나이 답변", "gemini-3.5-flash-lite", None

        A._gemini_answer = fake_answer
        resp = A.app.test_client().post("/api/ai-chat", json={
            "market": "NVDA", "tf": "15m", "lang": "ko",
            "message": "지금 추세 어때", "apiKey": "AIza-test-key"})
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()

    def test_slow_prework_is_subtracted_from_context_budget(self):
        seen = {}

        def slow_mentioned(message, market):
            time.sleep(3.0)                 # 앞단 검증(마켓 조회 등)이 3초 걸렸다고 치자
            return None

        def fake_gather(market, tf, base, extra, budget=None):
            seen["ctxBudget"] = budget
            return self._empty_ctx()

        A._mentioned_market = slow_mentioned
        A._gather = fake_gather
        data = self._post_chat(seen)
        self.assertEqual(data["mode"], "gemini")
        # 24 - 16 - 3 = 5초 안쪽으로 줄어든다
        self.assertLessEqual(seen["ctxBudget"], A.CHAT_BUDGET - A.GEMINI_RESERVE - 2.5)
        self.assertGreaterEqual(seen["ctxBudget"], 4.0)
        self.assertGreaterEqual(seen["left"], A.GEMINI_RESERVE - 0.5)

    def test_context_using_all_its_budget_still_leaves_gemini_reserve(self):
        # 시험 시간을 줄으려고 같은 비율의 작은 예산으로 바꿔 끼운다(8 - 5 - 1 = 2초 수집).
        A.CHAT_BUDGET, A.GEMINI_RESERVE, A.CTX_BUDGET = 8.0, 5.0, 2.0
        seen = {}

        def slow_mentioned(message, market):
            time.sleep(1.0)
            return None

        def slow_gather(market, tf, base, extra, budget=None):
            seen["ctxBudget"] = budget
            time.sleep(budget or 0.0)       # 수집이 예산을 꽉 쓴다
            return self._empty_ctx()

        A._mentioned_market = slow_mentioned
        A._gather = slow_gather
        data = self._post_chat(seen)
        self.assertEqual(data["mode"], "gemini")
        self.assertLessEqual(seen["ctxBudget"], 2.05)
        self.assertGreaterEqual(seen["left"], A.GEMINI_RESERVE - 0.3)

    def test_gemini_timeout_turns_into_builtin_notice(self):
        def none_answer(api_key, ctx_text, message, history, deadline, lang="ko", trace=None):
            return None, "gemini-3.5-flash-lite", "timeout"

        def fake_gather(market, tf, base, extra, budget=None):
            return self._empty_ctx()

        A._mentioned_market = lambda message, market: None
        A._gather = fake_gather
        A._gemini_answer = none_answer
        resp = A.app.test_client().post("/api/ai-chat", json={
            "market": "NVDA", "tf": "15m", "lang": "ko",
            "message": "지금 추세 어때", "apiKey": "AIza-test-key"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "builtin")
        self.assertEqual(data["gemini"]["error"], "timeout")


if __name__ == "__main__":
    unittest.main()
