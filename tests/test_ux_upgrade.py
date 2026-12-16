"""UX 개선 4건 검증 — ① AI 롱/숏 포지션 박스 차단 ② 첫 화면 🔔 알림 버튼
③ 최소 글씨 크기 12px ④ 카카오톡·SNS 미리보기 OG 이미지(1200x630)와 메타 태그.

    python3 -m unittest discover -s tests -v
"""
import os
import re
import struct
import sys
import tempfile
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ux-upgrade-test-"))
os.environ.setdefault("ALERTS_WATCH", "0")
os.environ.setdefault("PUBLIC_URL", "https://example.test")
os.environ.setdefault("PRO_ACCESS_CODES", "PRO-TEST-CODE")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import importlib  # noqa: E402

A = importlib.import_module("app")

INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "web-chart", "index.html")
OG_FILE = os.path.join(ROOT, "og-preview.png")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


BRIEF = {
    "market": "005930.KS", "base": "005930", "name": "삼성전자", "kind": "kr",
    "unit": "원", "tf": "15m", "price": 72000.0, "at": 1765860000, "bars": 200,
    "verdict": {"label": "강세", "tone": "bull", "score": 3.1, "bull": 5, "bear": 1,
                "text": "상승 신호 5개, 하락 신호 1개. 지지·저항 가격대와 거래량 변화를 함께 보면 구조를 읽기 좋습니다."},
    "trend": {"align": "정배열", "ema20": 71000.0, "ema50": 70500.0, "ema200": 69000.0,
              "text": "EMA 20·50·200 정배열."},
    "momentum": {"rsi": 58.2, "rsiState": "상승 우위", "macd": "gold", "macdBars": 3,
                 "macdHist": 12.0, "bbPct": 62.0, "bbUpper": 74000.0, "bbLower": 69000.0,
                 "text": "RSI(14) 58.2 (상승 우위)."},
    "levels": {"supports": [{"p": 71000.0, "n": 2, "lo": 70800.0, "hi": 71200.0, "d": -1.39},
                            {"p": 70000.0, "n": 1, "lo": 69900.0, "hi": 70100.0, "d": -2.78}],
               "resistances": [{"p": 73500.0, "n": 2, "lo": 73300.0, "hi": 73700.0, "d": 2.08},
                               {"p": 75000.0, "n": 1, "lo": 74900.0, "hi": 75100.0, "d": 4.17}],
               "text": "지지 71,000 / 저항 73,500."},
    "volume": {"x": 1.3, "text": "최근 봉 거래량이 20봉 평균의 1.3배로 조금 늘었어요(양봉)."},
    "kimp": None, "kimpText": None,
}


def fake_ctx():
    return {"brief": dict(BRIEF), "quote": {"r": 0.012, "v": 1234567},
            "screen": {"rows": [], "n": 0}, "news": [], "extra": None}


class AiNoPositionBoxTest(unittest.TestCase):
    """AI 내장 분석·응답에서 롱/숏 포지션 박스(draw_rr)를 만들지 않는다."""

    def test_ai_rr_generator_is_gone(self):
        self.assertFalse(hasattr(A, "_ai_rr"), "AI 손익비 박스 생성기가 남아 있으면 안 된다")

    def test_rr_request_only_returns_support_resistance_lines(self):
        acts, note = A._ai_actions("rr", BRIEF, "005930.KS", "15m", "ko")
        self.assertIsNone(note)
        self.assertTrue(acts)
        self.assertEqual([a["type"] for a in acts], ["draw_levels"])
        blob = repr(acts)
        self.assertNotIn("draw_rr", blob)
        for bad_key in ("'side'", "'entry'", "'stop'", "'target'"):
            self.assertNotIn(bad_key, blob)

    def test_sanitizer_strips_any_position_box_action(self):
        acts = [
            {"type": "draw_rr", "entry": 1, "stop": 2, "target": 3, "side": "short"},
            {"type": "draw_levels", "levels": [{"price": 1, "label": "지지 1"}]},
            {"side": "long", "entry": 1, "stop": 2, "target": 3},
            {"type": "elliott5", "points": []},
        ]
        out = A._safe_ai_actions(acts)
        self.assertEqual([a["type"] for a in out], ["draw_levels", "elliott5"])
        self.assertNotIn("draw_rr", repr(out))

    def test_ai_chat_draw_rr_never_returns_position_box(self):
        orig = {k: getattr(A, k) for k in
                ("_gather", "_mentioned_market", "_gemini_answer", "_builtin_answer", "ENV_GEMINI_KEY", "DATA_DIR")}
        tmp = tempfile.mkdtemp(prefix="ux-ai-chat-")
        try:
            A.DATA_DIR = tmp
            A.ENV_GEMINI_KEY = ""
            A._gather = lambda market, tf, base, extra, budget=None: fake_ctx()
            A._mentioned_market = lambda message, market: None
            A._gemini_answer = lambda *a, **k: ("진입 29,500 숏, 손절 30,000, 목표 28,000", "gemini", None)
            resp = A.app.test_client().post("/api/ai-chat", json={
                "market": "005930.KS", "tf": "15m", "lang": "ko",
                "message": "차트에 진입 손절 목표 그려줘", "draw": "rr"})
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            acts = data.get("actions") or []
            self.assertTrue(acts, "지지·저항 참고선은 돌려줄 수 있다")
            self.assertFalse(any(a.get("type") == "draw_rr" for a in acts))
            for a in acts:
                self.assertEqual(a.get("type"), "draw_levels")
                self.assertNotIn("side", a)
                self.assertNotIn("entry", a)
                self.assertNotIn("stop", a)
                self.assertNotIn("target", a)
        finally:
            for k, v in orig.items():
                setattr(A, k, v)

    def test_builtin_answers_avoid_trade_leading_words(self):
        # 한국어: 매수/진입을 물어도 매매 리딩 대신 지지·저항 구조와 지표 상태만 말한다.
        ko = A._builtin_answer("지금 매수 진입 어때?", fake_ctx(), "005930.KS", "15m", None, "ko")
        for w in ("매수", "매도", "숏", "롱", "진입", "손절", "목표가", "익절", "손익비"):
            self.assertNotIn(w, ko, w)
        self.assertIn("지지", ko)

        # 영어: short-term 같은 일반 표현은 빼고 거래 지시 단어만 금지.
        en = A._builtin_answer("Should I buy now?", fake_ctx(), "005930.KS", "15m", None, "en")
        for pat in (r"\bbuy\b", r"\bsell\b", r"\bentry\b", r"\bstop\b", r"\btarget\b",
                    r"\blong\b", r"\bshort\b"):
            self.assertIsNone(re.search(pat, en, re.I), pat)

        # 일본어
        ja_brief = dict(BRIEF)
        ja_brief.update({"market": "7203.T", "base": "7203", "name": "トヨタ", "unit": "円"})
        ja_ctx = fake_ctx()
        ja_ctx["brief"] = ja_brief
        ja = A._builtin_answer("今買い時？", ja_ctx, "7203.T", "15m", None, "ja")
        for w in ("エントリー", "損切り", "利確", "ロング", "ショート", "目標"):
            self.assertNotIn(w, ja, w)

        # 번체(대만·홍콩)
        tw_brief = dict(BRIEF)
        tw_brief.update({"market": "2330.TW", "base": "2330", "name": "台積電", "unit": "TWD"})
        tw_ctx = fake_ctx()
        tw_ctx["brief"] = tw_brief
        tw = A._builtin_answer("現在可以買嗎？", tw_ctx, "2330.TW", "15m", None, "tw")
        for w in ("做多", "做空", "進場", "停損", "目標價", "買進", "賣出"):
            self.assertNotIn(w, tw, w)

    def test_gemini_prompts_ban_trade_leading_terms(self):
        self.assertIn("롱/숏 포지션 박스", A.GEMINI_SYSTEM)
        self.assertIn("진입가·손절가·목표가", A.GEMINI_SYSTEM)
        self.assertIn("never draws long/short position boxes", A.GEMINI_SYSTEM_EN)
        self.assertIn("ロング・ショートのポジションボックス", A.GEMINI_SYSTEM_JA)
        self.assertIn("做多／做空的部位方框", A.GEMINI_SYSTEM_TW)
        for prompt in (A.GEMINI_SYSTEM, A.GEMINI_SYSTEM_EN, A.GEMINI_SYSTEM_JA, A.GEMINI_SYSTEM_TW):
            self.assertNotIn("entry/stop/target) box", prompt)
            self.assertNotIn("価格シナリオ（エントリー", prompt)

    def test_frontend_ignores_draw_rr_and_quick_chip_is_levels(self):
        html = read(INDEX)
        body = html[html.index("function applyAiActions("):html.index("function askQ(")]
        self.assertIn("a.type === 'draw_rr'", body)
        self.assertNotIn("type: 'rr'", body)
        self.assertNotIn('data-draw="rr"', html)
        self.assertIn('data-draw="levels"', html)
        # 수동 손익비 도구는 그대로 남는다.
        self.assertIn('data-tool="rr_long"', html)
        self.assertIn('data-tool="rr_short"', html)
        self.assertIn("function drawRR(d)", html)


class BellButtonTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_bell_button_lives_in_the_first_screen_main_bar(self):
        footer = self.html[self.html.index('<footer class="bar">'):self.html.index("</footer>", self.html.index('<footer class="bar">'))]
        self.assertIn('id="barBell"', footer)
        self.assertIn('id="barBellCount"', footer)
        self.assertIn('aria-label="알림', footer)
        # 그리기 도구줄(.strip)이나 더보기 시트 안이 아니라 항상 보이는 하단 메인 바에 있다.
        self.assertNotIn('id="barBell"', self.html[:self.html.index('<footer class="bar">')])

    def test_bell_button_opens_the_alert_sheet(self):
        self.assertIn("barBell: $('barBell'), barBellCount: $('barBellCount')", self.html)
        i = self.html.index("if (el.barBell) el.barBell.addEventListener('click'")
        self.assertIn("openAlertSheet(null)", self.html[i:i + 140])
        i = self.html.index("function syncAlerts()")
        self.assertIn("el.barBellCount.textContent = String(n)", self.html[i:i + 900])
        self.assertIn(".bbell", self.html)

    def test_narrow_screen_hides_only_duplicate_topbar_icons(self):
        mq = self.html[self.html.index("@media (max-width:430px)"):]
        mq = mq[:mq.index("\n  }") + 4]
        self.assertIn("#liveBtn, #themeBtn, #reloadBtn{display:none;}", mq)
        self.assertNotIn("#barBell", mq)


class ReadableFontTest(unittest.TestCase):
    def test_no_css_font_size_below_12px(self):
        html = read(INDEX)
        css = html.split("<style>", 1)[1].split("</style>", 1)[0]
        sizes = [float(x) for x in re.findall(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", css)]
        self.assertTrue(sizes)
        self.assertEqual([s for s in sizes if s < 12], [], "12px 미만 CSS 글씨가 남아 있다")
        self.assertIn("font-size:12px", css)


class OgPreviewTest(unittest.TestCase):
    def test_og_image_file_is_1200x630_png(self):
        self.assertTrue(os.path.isfile(OG_FILE), "og-preview.png 가 없다")
        with open(OG_FILE, "rb") as fp:
            raw = fp.read(32)
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", raw[16:24])
        self.assertEqual((w, h), (1200, 630))

    def test_og_image_route_serves_png(self):
        resp = A.app.test_client().get("/og-preview.png")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual((resp.mimetype or ""), "image/png")
        self.assertTrue(resp.data.startswith(b"\x89PNG"))

    def test_head_has_absolute_og_and_twitter_meta(self):
        html = read(INDEX)
        head = html[:html.index("</head>")]
        url = "https://ai-chart-nh1b.onrender.com/og-preview.png"
        # ?v=3 은 카카오톡·SNS 가 예전 그림을 캐시로 보여 주지 않게 붙이는 버전 표시다(2026-12-16 차트핑 배지).
        for needle in (
            '<meta property="og:image" content="%s' % url,
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            '<meta property="og:description"',
            '<meta name="twitter:card" content="summary_large_image">',
            '<meta name="twitter:image" content="%s' % url,
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
        ):
            self.assertIn(needle, head, needle)
        self.assertIn('og-preview.png?v=3', head)

    def test_web_chart_copy_is_synced(self):
        if os.path.isfile(WEB_INDEX):
            self.assertEqual(read(WEB_INDEX), read(INDEX))


if __name__ == "__main__":
    unittest.main()
