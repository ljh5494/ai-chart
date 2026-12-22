"""⚔️ 나 vs 차트핑 AI · 3일(72시간) 수익률 대결 테스트.

    python3 -m unittest discover -s tests -v

검사하는 것
  · 서버 AI 엔진 — 같은 시작 시각이면 언제 물어도 같은 매매 일지(결정론), 1~3배,
    72시간 뒤에 끝남, 청산 규칙(레버리지의 95% 손실)이 화면 계산과 같음.
  · /api/battle/ai-feed — start 검증(400)·응답 모양·짧은 캐시·no-store.
  · 화면 — 하단 ⚔️ 버튼·시트·5개 언어 문구·'모의투자 게임, 실제 투자 권유 아님' 한 줄,
    청산가/손익 계산(btLiq·btPnl)을 quickjs 로 실제 실행해 서버와 같은지.

네트워크는 부르지 않는다 — 캔들은 테스트가 만든 값으로 갈아 끼운다.
"""
import importlib
import json
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="battle-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ["PUBLIC_URL"] = "https://example.test"

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
WEB_INDEX = os.path.join(HERE, "..", "..", "..", "web-chart", "index.html")

sys.path.insert(0, os.path.dirname(HERE))
A = importlib.import_module("app")

HTML = open(INDEX, encoding="utf-8").read()

NOW = 1766000000          # 고정 시계 — 파동을 결정론으로 만들기 위해
BASE = {"BTCUSDT": 60000.0, "ETHUSDT": 3000.0, "SOLUSDT": 120.0,
        "XRPUSDT": 0.6, "DOGEUSDT": 0.08}
AMP = {"BTCUSDT": 0.05, "ETHUSDT": 0.07, "SOLUSDT": 0.10, "XRPUSDT": 0.08, "DOGEUSDT": 0.09}
DRIFT = {"BTCUSDT": 0.03, "ETHUSDT": -0.04, "SOLUSDT": 0.06, "XRPUSDT": -0.06, "DOGEUSDT": 0.02}


def synth(market, bars=300, now=NOW):
    """종목마다 다른 사인파 — 같은 값이면 언제나 같은 봉."""
    rows = []
    t0 = now - bars * 3600
    for i in range(bars):
        px = BASE[market] * (1 + AMP[market] * math.sin(i / 9.0 + len(market)) + DRIFT[market] * i / bars)
        o = px * (1 + 0.001 * math.sin(i))
        rows.append([int(t0 + i * 3600), round(o, 6), round(max(o, px) * 1.006, 6),
                     round(min(o, px) * 0.994, 6), round(px, 6), 1000 + (i % 5) * 120])
    return rows


def fake_candles(market, tf, count=300, to_sec=None, src=None):
    return synth(market, 300, NOW)


def body(fn_name):
    """index.html 의 `function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    i = HTML.index("function " + fn_name + "(")
    j = HTML.index("{", HTML.index(")", i))
    depth = 0
    for k in range(j, len(HTML)):
        if HTML[k] == "{":
            depth += 1
        elif HTML[k] == "}":
            depth -= 1
            if depth == 0:
                return HTML[i:k + 1]
    raise AssertionError("함수 본문을 찾지 못함: %s" % fn_name)


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch.object(A, "fetch_candles_ex", fake_candles)
        self.patch.start()
        A._BATTLE_CACHE.clear()

    def tearDown(self):
        self.patch.stop()

    def test_deterministic(self):
        """전광판이 아니라 일지다 — 같은 시작 시각이면 두 번 물어도 똑같아야 한다."""
        start = NOW - 30 * 3600
        one = A._bt_engine(start, NOW)
        two = A._bt_engine(start, NOW)
        self.assertEqual(json.dumps(one, sort_keys=True), json.dumps(two, sort_keys=True))
        self.assertGreater(len(one["ai"]["curve"]), 5)

    def test_seed_and_72h(self):
        start = NOW - 30 * 3600
        out = A._bt_engine(start, NOW)
        self.assertEqual(out["seed"], 1000.0)
        self.assertEqual(out["hours"], 72)
        self.assertEqual(out["end"], start + 72 * 3600)
        self.assertEqual(out["start"], start)
        ai = out["ai"]
        for tr in ai["trades"]:
            self.assertLessEqual(tr["closeT"], out["end"])
            self.assertGreaterEqual(tr["t"], start)

    def test_ai_leverage_free_1_to_50(self):
        """AI 는 1~50배를 신호 확신도·변동성에 맞춰 자유롭게 쓴다(2026-12-22 '배율도 자유롭게 둬')."""
        out = A._bt_engine(NOW - 60 * 3600, NOW)
        ai = out["ai"]
        self.assertTrue(ai["trades"] or ai["open"], "합성 파동에서는 거래가 나와야 한다")
        self.assertEqual(A.BATTLE_LEV_MAX, 50)
        levs = set()
        for tr in ai["trades"] + ai["open"]:
            self.assertGreaterEqual(tr["lev"], 1)
            self.assertLessEqual(tr["lev"], A.BATTLE_LEV_MAX)
            self.assertIn(tr["side"], ("long", "short"))
            self.assertLessEqual(tr["margin"], 1000.0)
            self.assertTrue(tr["reason"]["k"])
            levs.add(tr["lev"])
        self.assertGreaterEqual(len(levs), 2, "배율이 신호마다 달라야 한다: %s" % levs)

    def test_bars_are_15m(self):
        """AI 는 15분봉으로 판단한다 — 72시간을 288봉으로 훑어 15분마다 새로 본다."""
        calls = []
        with mock.patch.object(A, "fetch_candles_ex",
                               lambda m, tf, n, *a, **k: (calls.append((m, tf, n)) or fake_candles(m, tf, n))):
            A._bt_engine(NOW - 6 * 3600, NOW)
        self.assertTrue(calls)
        for _m, tf, n in calls:
            self.assertEqual(tf, "15m")
            self.assertGreaterEqual(n, 288 + 60)      # 72시간 + 워밍업
        self.assertGreaterEqual(A.BATTLE_HOLD_BARS * 15 * 60, 4 * 3600)   # 4시간 이상은 들고 간다
        self.assertLessEqual(A.BATTLE_HOLD_BARS * 15 * 60, 6 * 3600)
        # 2026-12-22: 기간별 계획 — 짧은 대결은 촘촘히, 긴 대결은 15분봉 ATR 몇 배 폭으로
        self.assertLessEqual(A.BATTLE_TAKE_PCT, A.BATTLE_TF_PLAN[-1][4])
        self.assertLessEqual(A.BATTLE_STOP_PCT, A.BATTLE_TF_PLAN[-1][5])
        self.assertEqual(A._bt_exit_plan(1)[2], 2)          # 1시간 대결 — 2봉(30분) 보유
        self.assertEqual(A._bt_exit_plan(72)[2], 16)        # 3일 대결 — 16봉(4시간) 보유
        for h in (1, 6, 24, 72, 168):
            self.assertLessEqual(A._bt_exit_plan(h)[2], A.BATTLE_HOLD_BARS)

    def test_liquidation_same_as_screen(self):
        """청산은 '레버리지의 95%를 잃는 자리' — 100배 롱이면 -0.95%."""
        self.assertAlmostEqual(A._bt_liq(100.0, "long", 100), 99.05, places=6)
        self.assertAlmostEqual(A._bt_liq(100.0, "short", 100), 100.95, places=6)
        self.assertAlmostEqual(A._bt_liq(50000.0, "long", 10), 50000.0 * (1 - 0.095), places=6)
        self.assertAlmostEqual(A._bt_liq(100.0, "long", 1), 5.0, places=6)

    def test_expired_battle_stops_at_72h(self):
        """대결이 끝난 뒤에 물어도 72시간에서 멈춘 일지를 준다."""
        start = NOW - 100 * 3600
        out = A._bt_engine(start, NOW)
        self.assertEqual(out["end"], start + 72 * 3600)
        self.assertLessEqual(max([t["closeT"] for t in out["ai"]["trades"]] or [0]), out["end"])


class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch.object(A, "fetch_candles_ex", fake_candles)
        self.patch.start()
        A._BATTLE_CACHE.clear()
        A._BATTLE_HITS.clear()
        self.client = A.app.test_client()

    def tearDown(self):
        self.patch.stop()

    def test_bad_start(self):
        for q in ("", "?start=", "?start=abc", "?start=12"):
            r = self.client.get("/api/battle/ai-feed" + q)
            self.assertEqual(r.status_code, 400, q)

    def test_too_old_start(self):
        r = self.client.get("/api/battle/ai-feed?start=%d" % (int(time.time()) - 60 * 86400))
        self.assertEqual(r.status_code, 400)

    def test_payload(self):
        start = int(time.time()) - 5 * 3600
        with mock.patch.object(A, "_bt_engine", wraps=A._bt_engine) as eng:
            r = self.client.get("/api/battle/ai-feed?start=%d" % start)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers.get("Cache-Control"), "no-store")
            j = r.get_json()
        self.assertEqual(j["start"], start)
        self.assertEqual(j["seed"], 1000.0)
        self.assertEqual(j["hours"], 72)
        self.assertEqual(j["universe"], list(A.BATTLE_UNIVERSE))
        for k in ("equity", "retPct", "trades", "open", "curve", "win", "loss"):
            self.assertIn(k, j["ai"])

    def test_short_cache(self):
        """20초 창 안에서는 같은 계산을 다시 하지 않는다(캔들 요청을 아낀다)."""
        start = int(time.time()) - 6 * 3600
        with mock.patch.object(A, "_bt_engine", wraps=A._bt_engine) as eng:
            self.client.get("/api/battle/ai-feed?start=%d" % start)
            self.client.get("/api/battle/ai-feed?start=%d" % start)
            self.assertEqual(eng.call_count, 1)

    def test_rate_limited(self):
        start = int(time.time()) - 3 * 3600
        codes = []
        for _ in range(A._bt_rate_ok.__defaults__[0] + 2):
            codes.append(self.client.get("/api/battle/ai-feed?start=%d" % start).status_code)
        self.assertIn(429, codes)


class ScreenTest(unittest.TestCase):
    def test_toolbar_button_and_sheet(self):
        self.assertIn('id="barBattle"', HTML)
        self.assertIn('class="bic bbattle"', HTML)
        self.assertIn('id="sheet-battle"', HTML)
        self.assertIn('id="btBody"', HTML)
        # 시트를 닫을 때 함께 닫히는 목록에 들어 있어야 다른 시트와 겹치지 않는다
        self.assertIn("'sheet-layout', 'sheet-battle'", HTML)
        # ⚔️ 버튼은 차트를 열 때 연결된다
        self.assertIn("function btBind()", HTML)
        self.assertIn("btLoad();\n    btDemo();\n    btBind();", HTML)
        # 아주 좁은 화면(≤339px)에서는 하단바가 넘쳐 ⋯ 버튼이 잘리므로 ⚔️ 를 숨기고,
        # [⋯ 더보기] 안에 같은 입구를 둔다.
        self.assertIn('id="moreBattle"', HTML)
        self.assertIn("var more = $('moreBattle');", HTML)
        self.assertIn("@media (max-width:339px)", HTML)

    def test_no_signup_no_payment(self):
        """가입·로그인·결제 없이 localStorage 만 쓴다."""
        self.assertIn("cc2:battle", HTML)
        self.assertNotIn("/api/battle/login", HTML)
        self.assertNotIn("/api/battle/pay", HTML)

    def test_simulation_notice(self):
        """리딩방 오해 방지 — 모의투자 게임이라는 한 줄이 5개 언어로 있다."""
        self.assertIn("모의투자 게임입니다 — 실제 투자·매수 권유가 아닙니다.", HTML)
        for s in ("Simulated trading game — not investment advice",
                  "模擬投資ゲームです — 実際の投資・売買の勧誘ではありません",
                  "模擬投資遊戲 — 非實際投資建議或買賣誘導",
                  "Juego de inversión simulada — no es asesoramiento"):
            self.assertIn(s, HTML)

    def test_five_languages(self):
        """새 문구는 모두 t(한국어, 영어, 일본어, 번체, 스페인어) 다섯 자리로 들어간다."""
        for s in ("Me vs ChartPing AI", "私 vs ChartPing AI", "我 vs ChartPing AI", "Yo vs ChartPing AI"):
            self.assertIn(s, HTML)
        # 2026-12-20 첫 화면 개편 — 별도 [⚔️ 대결 시작] 버튼이 원탭 [📈 롱]·[📉 숏] 카드로 바뀌었다.
        # 부제는 고른 기간(BT.durMs)이 동적으로 들어간다(기본 3일=72h).
        for s in ("'$1,000으로 AI와 ' + d + ' 대결 · 가입 없음'", "'$1,000 · ' + d + ' vs AI · no sign-up'",
                  "'$1,000でAIと' + d + '対決 · 登録不要'", "'$1,000 與 AI ' + d + '對決 · 免註冊'",
                  "'$1,000 · ' + d + ' contra la IA · sin registro'"):
            self.assertIn(s, HTML)
        # 모드 이름 — 3일 AI 대결 → AI와 대결 (5개 언어)
        for s in ("'AI와 대결'", "'Battle vs AI'", "'AIと対決'", "'與 AI 對決'", "'Duelo vs IA'"):
            self.assertIn(s, HTML)
        self.assertIn("'롱 (Long)', 'Long', 'ロング', '多單', 'Largo'", HTML)
        self.assertIn("'숏 (Short)', 'Short', 'ショート', '空單', 'Corto'", HTML)

    def test_ai_trade_log_uses_real_reasons(self):
        for k in ("cloud_bull", "cloud_bear", "rsi_os", "rsi_ob", "vol_break", "trend_up", "trend_down"):
            self.assertIn("case '" + k + "'", HTML)

    def test_chart_lines(self):
        """내 진입가·청산가를 차트에 깐다."""
        self.assertIn("createPriceLine", HTML)
        self.assertIn("function btSyncLines()", HTML)
        self.assertIn("btSyncLines();", HTML)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
    def test_js_liq_and_pnl_match_server(self):
        ctx = quickjs.Context()
        ctx.eval(body("btLiq") + "\n" + body("btPnl") + """
        function probe(entry, side, lev, margin, px) {
          var r = btPnl(side, entry, lev, margin, px);
          return { liq: btLiq(entry, side, lev), pct: r.pct, usd: r.usd };
        }""")
        out = json.loads(ctx.eval("JSON.stringify(probe(100, 'long', 100, 500, 99.05))"))
        self.assertAlmostEqual(out["liq"], A._bt_liq(100, "long", 100), places=6)
        self.assertAlmostEqual(out["pct"], -95.0, places=4)      # 청산가에서 증거금의 95% 손실
        self.assertAlmostEqual(out["usd"], -475.0, places=4)
        short = json.loads(ctx.eval("JSON.stringify(probe(100, 'short', 10, 100, 101))"))
        self.assertAlmostEqual(short["pct"], -10.0, places=4)
        self.assertAlmostEqual(short["liq"], A._bt_liq(100, "short", 10), places=6)
        # 손실은 증거금까지만(그 아래로는 안 내려간다)
        deep = json.loads(ctx.eval("JSON.stringify(probe(100, 'long', 25, 200, 10))"))
        self.assertAlmostEqual(deep["usd"], -200.0, places=6)
        self.assertAlmostEqual(deep["pct"], -100.0, places=6)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
    def test_js_exit_fee(self):
        """진입하자마자 같은 값에 청산하면 두 번의 수수료만큼만 잃는다(AI 와 같은 0.05%)."""
        ctx = quickjs.Context()
        ctx.eval("var BATTLE_FEE = 0.0005;" + body("btPnl") + "\n" + body("btExit"))
        out = json.loads(ctx.eval("JSON.stringify(btExit('long', 100, 50, 250, 100))"))
        self.assertAlmostEqual(out["usd"], -6.25, places=4)      # 250 × 50 × 0.0005
        self.assertAlmostEqual(out["pct"], -2.5, places=4)
        win = json.loads(ctx.eval("JSON.stringify(btExit('short', 100, 10, 100, 90))"))
        self.assertAlmostEqual(win["usd"], 100 * 10 * 0.10 - 0.5, places=4)
        # 청산가에서도 손실은 증거금을 넘지 않는다(수수료 포함)
        liq = json.loads(ctx.eval("JSON.stringify(btExit('long', 100, 100, 500, %f))" % A._bt_liq(100, 'long', 100)))
        self.assertAlmostEqual(liq["usd"], -500.0, places=2)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
    def test_js_allocation_keeps_cash_non_negative(self):
        """100배·100%로 들어가도 수수료 때문에 현금이 음수가 되지 않는다."""
        src = body("btPreview")
        ctx = quickjs.Context()
        ctx.eval("""
        var BATTLE_SEED = 1000, BATTLE_FEE = 0.0005;
        var BT = { cash: 1000, side: 'long', lev: 100, alloc: 100 };
        """ + src + """
        function probe(cash, lev, alloc) {
          BT.cash = cash; BT.lev = lev; BT.alloc = alloc;
          var pv = btPreview();
          return { margin: pv.margin, fee: pv.fee, left: cash - pv.margin - pv.fee, notional: pv.notional };
        }""")
        out = json.loads(ctx.eval("JSON.stringify(probe(1000, 100, 100))"))
        self.assertGreaterEqual(out["left"], -0.01)
        self.assertAlmostEqual(out["fee"], out["margin"] * 100 * 0.0005, places=2)
        self.assertAlmostEqual(out["notional"], out["margin"] * 100, places=2)
        half = json.loads(ctx.eval("JSON.stringify(probe(1000, 5, 50))"))
        self.assertAlmostEqual(half["left"], 500.0 - 500.0 * 5 * 0.0005, places=2)


class SurvivalTest(unittest.TestCase):
    """🔥 10분 100배 서바이벌 — 두 번째 모드(같은 시트 안의 탭)."""

    def test_tabs(self):
        self.assertIn('id="btTabs"', HTML)
        self.assertIn('data-btmode="ai"', HTML)
        self.assertIn('data-btmode="surv"', HTML)
        self.assertIn("lsRawSet('cc2:btmode'", HTML)

    def test_rules_600s_fixed_100x(self):
        self.assertIn("var SV_SECONDS = 600;", HTML)
        self.assertIn("var SV_LEV = 100;", HTML)
        self.assertIn("var SV_SEED = 1000;", HTML)
        # 서바이벌 주문에는 레버리지 고르는 줄이 없다(100배 고정)
        sv = HTML[HTML.index('function svMainHTML()'):HTML.index('function svPosHTML()')]
        self.assertNotIn('data-btlev', sv)
        self.assertIn('100x', sv)

    def test_storage_and_best(self):
        self.assertIn("var SV_KEY = 'cc2:battle10';", HTML)
        self.assertIn("var SVBEST_KEY = 'cc2:btbest';", HTML)
        self.assertIn('function btBestNote(', HTML)
        self.assertIn('function svBest(', HTML)

    def test_result_card_and_copy(self):
        self.assertIn('function svCardCanvas(', HTML)
        self.assertIn("btSaveCard('surv')", HTML)
        self.assertIn('function svCopyText(', HTML)

    def test_five_languages(self):
        for s in ('10分100倍サバイバル', '10分鐘100倍生存戰', 'Supervivencia 10 min a 100×',
                  '10-minute 100× survival', '10분 100배 서바이벌'):
            self.assertIn(s, HTML)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
    def test_js_preview_100x_100pct(self):
        """100배·100%로 시작해도 수수료 때문에 현금이 음수가 되지 않고, 청산가는 -0.95%."""
        ctx = quickjs.Context()
        ctx.eval("""
        var BATTLE_SEED = 1000, BATTLE_FEE = 0.0005, SV_SEED = 1000, SV_LEV = 100;
        var SV = { cash: 1000, side: 'long', alloc: 100 };
        """ + body("svPreview") + "\n" + body("btLiq"))
        out = json.loads(ctx.eval("JSON.stringify(svPreview())"))
        self.assertGreaterEqual(out["cash"] - out["margin"] - out["fee"], -0.01)
        self.assertAlmostEqual(out["notional"], out["margin"] * 100, places=2)
        liq = json.loads(ctx.eval("JSON.stringify(btLiq(100, 'long', 100))"))
        self.assertAlmostEqual(liq, 99.05, places=6)          # 1%만 반대로 가도 청산

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
    def test_js_best_record_keeps_max(self):
        ctx = quickjs.Context()
        ctx.eval("var lsRawSet = function () {}; var btBestSave = function () {}; var BTBEST = {};")
        ctx.eval(body("btBestNote"))
        first = ctx.eval("JSON.stringify([btBestNote('surv', 42.0, 1420), BTBEST.surv.pct, BTBEST.surv.eq])")
        self.assertEqual(json.loads(first), [True, 42.0, 1420.0])
        worse = ctx.eval("JSON.stringify([btBestNote('surv', -10.0, 900), BTBEST.surv.pct])")
        self.assertEqual(json.loads(worse), [False, 42.0])
        better = ctx.eval("JSON.stringify([btBestNote('surv', 83.4, 1834), BTBEST.surv.pct])")
        self.assertEqual(json.loads(better), [True, 83.4])


class SyncTest(unittest.TestCase):
    def test_web_chart_in_sync(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart 사본이 없습니다")
        with open(WEB_INDEX, encoding="utf-8") as f:
            self.assertEqual(f.read(), HTML, "web-chart/index.html 이 원본과 다릅니다")


if __name__ == "__main__":
    unittest.main()
