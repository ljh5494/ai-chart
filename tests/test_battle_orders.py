"""🎯 예약 청산(익절 TP / 손절 SL) · 비율(%) 분할 청산 · 자는 사이 복기 테스트.

    python3 -m pytest tests/test_battle_orders.py -q

검사하는 것
  · 계산 — 비율만큼만 정산(그 비율의 증거금 + 손익 − 그 비율의 수수료), 50%+50% = 100%,
    남은 조각 $1 미만 정리, 익절/손절 판정, 봉 하나에서의 도달 판정.
  · 복기 — lastTickAt 이후 봉을 시간순으로: 청산가 먼저, 그다음 예약이 [저가, 고가]에
    들어온 봉 시각·목표가로 체결. 마감된 봉만 본다(진행 중 봉은 실시간 틱 몫).
  · 복기용 봉 고르기 — 자는 시간이 길면 1m → 5m → 15m 로 키워 1,200봉 안에 넣는다.
  · 화면 — 예약 카드·비율 버튼·빠른 %·취소·🌙 알림·내 체결·차트의 TP/SL 점선, 5개 언어.

계산은 quickjs 로 index.html 의 함수를 그대로 실행해 본다(서버 없이).
"""
import importlib
import json
import os
import re
import sys
import tempfile
import unittest

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="battle-order-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
sys.path.insert(0, os.path.dirname(HERE))

HTML = open(INDEX, encoding="utf-8").read()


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


CALC = ["btPnl", "btExit", "btPartExit", "btOrderKind", "btOrderHit", "btOrderInBar"]
PLAN = CALC + ["btReplayPlan"]


def ctx_with(names):
    ctx = quickjs.Context()
    ctx.eval("var BATTLE_FEE = 0.0005;\n" + "\n".join(body(n) for n in names))
    return ctx


def js(ctx, expr):
    return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))


class SplitTest(unittest.TestCase):
    """비율만큼만 정산 — 50% 를 두 번 = 100% 한 번."""

    @classmethod
    def setUpClass(cls):
        cls.missing = quickjs is None
        if cls.missing:
            return
        cls.ctx = ctx_with(CALC)

    def setUp(self):
        if self.missing:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")

    def test_half_of_long(self):
        out = js(self.ctx, "btPartExit('long', 100, 10, 500, 105, 50)")
        self.assertAlmostEqual(out["m"], 250.0, places=6)         # 그 비율의 증거금
        self.assertAlmostEqual(out["rest"], 250.0, places=6)      # 남는 증거금
        # 250 * (+5%) * 10배 = 125 이익 − 청산 수수료(250*10*0.05% = 1.25)
        self.assertAlmostEqual(out["usd"], 123.75, places=6)
        self.assertAlmostEqual(out["retPct"], 49.5, places=6)
        self.assertFalse(out["full"])

    def test_full_and_partial_add_up(self):
        """50% + 남은 50% 는 100% 한 번과 같은 돈이어야 한다(수수료 대칭)."""
        one = js(self.ctx, "btPartExit('long', 100, 10, 500, 105, 100)")
        self.assertTrue(one["full"])
        self.assertAlmostEqual(one["rest"], 0.0, places=6)
        self.assertAlmostEqual(one["usd"], 247.5, places=6)
        half = js(self.ctx, "btPartExit('long', 100, 10, 500, 105, 50)")
        rest = js(self.ctx, "btPartExit('long', 100, 10, %d, 105, 100)" % round(half["rest"]))
        self.assertAlmostEqual(half["usd"] + rest["usd"], one["usd"], places=6)

    def test_short_partial(self):
        out = js(self.ctx, "btPartExit('short', 100, 5, 200, 99, 50)")
        self.assertAlmostEqual(out["m"], 100.0, places=6)
        self.assertAlmostEqual(out["usd"], 4.75, places=6)        # 100*1%*5 = 5 − 0.25
        self.assertAlmostEqual(out["rest"], 100.0, places=6)

    def test_loss_capped_to_margin(self):
        """가격이 반대로 멀리 가도 그 조각의 증거금까지만 잃는다."""
        out = js(self.ctx, "btPartExit('long', 100, 100, 400, 50, 25)")
        self.assertAlmostEqual(out["m"], 100.0, places=6)
        self.assertAlmostEqual(out["usd"], -100.0, places=6)
        self.assertAlmostEqual(out["retPct"], -100.0, places=6)

    def test_tiny_remainder_is_closed_together(self):
        """남는 증거금이 $1 미만이면 조각을 남기지 않고 함께 정리한다."""
        out = js(self.ctx, "btPartExit('long', 100, 5, 1.5, 101, 50)")
        self.assertTrue(out["full"])
        self.assertAlmostEqual(out["m"], 1.5, places=6)
        self.assertAlmostEqual(out["rest"], 0.0, places=6)


class KindAndHitTest(unittest.TestCase):
    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")
        self.ctx = ctx_with(CALC)

    def test_kind_by_direction(self):
        self.assertEqual(js(self.ctx, "btOrderKind('long', 105, 100)"), "tp")
        self.assertEqual(js(self.ctx, "btOrderKind('long', 95, 100)"), "sl")
        self.assertEqual(js(self.ctx, "btOrderKind('short', 95, 100)"), "tp")
        self.assertEqual(js(self.ctx, "btOrderKind('short', 105, 100)"), "sl")
        self.assertEqual(js(self.ctx, "btOrderKind('long', 100, 100)"), "")
        self.assertEqual(js(self.ctx, "btOrderKind('long', 0, 100)"), "")

    def test_hit(self):
        self.assertTrue(js(self.ctx, "btOrderHit('long', 'tp', 105, 105)"))
        self.assertFalse(js(self.ctx, "btOrderHit('long', 'tp', 105, 104.9)"))
        self.assertTrue(js(self.ctx, "btOrderHit('long', 'sl', 95, 95)"))
        self.assertFalse(js(self.ctx, "btOrderHit('long', 'sl', 95, 95.1)"))
        self.assertTrue(js(self.ctx, "btOrderHit('short', 'tp', 95, 95)"))
        self.assertTrue(js(self.ctx, "btOrderHit('short', 'sl', 105, 105.2)"))
        self.assertFalse(js(self.ctx, "btOrderHit('short', 'sl', 105, 104.9)"))

    def test_hit_in_bar(self):
        # 봉 [저가 96, 고가 106] — 롱 익절 105 는 닿고, 손절 95 는 안 닿는다
        self.assertTrue(js(self.ctx, "btOrderInBar('long', 'tp', 105, 96, 106)"))
        self.assertFalse(js(self.ctx, "btOrderInBar('long', 'sl', 95, 96, 106)"))
        # 숏은 반대
        self.assertTrue(js(self.ctx, "btOrderInBar('short', 'tp', 96, 96, 106)"))
        self.assertFalse(js(self.ctx, "btOrderInBar('short', 'tp', 95, 96, 106)"))
        self.assertAlmostEqual(js(self.ctx, "btOrderInBar('long', 'tp', 0, 96, 106)"), False)

    def test_pick_tf(self):
        pick = body("btPickTf")
        ctx = quickjs.Context()
        ctx.eval("var BT_REPLAY_TFS = [[60, '1m'], [300, '5m'], [900, '15m'], [3600, '1h']];\n" + pick)
        self.assertEqual(js(ctx, "btPickTf(600)")["tf"], "1m")          # 10분
        self.assertEqual(js(ctx, "btPickTf(8*3600)")["tf"], "1m")      # 하룻밤 8시간
        self.assertEqual(js(ctx, "btPickTf(8*3600)")["sec"], 60)
        self.assertEqual(js(ctx, "btPickTf(30*3600)")["tf"], "5m")     # 30시간이면 5분봉
        self.assertEqual(js(ctx, "btPickTf(200*3600)")["tf"], "15m")   # 200시간이면 15분봉


class ReplayTest(unittest.TestCase):
    """자는 사이 지나간 봉으로 체결 — 청산가 먼저, 그다음 예약."""

    POS = {"id": "p1", "m": "BTCUSDT", "side": "long", "entry": 100, "lev": 10,
           "margin": 500, "liq": 90.5}
    FROM = 990000                    # ms — 990초
    TO = 1200000                     # ms — 1200초

    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")
        self.ctx = ctx_with(PLAN)

    def plan(self, orders, candles, pos=None, frm=None, to=None):
        expr = ("btReplayPlan(%s, %s, %s, %d, %d, 60000)" % (
            json.dumps(pos or self.POS), json.dumps(orders), json.dumps(candles),
            self.FROM if frm is None else frm, self.TO if to is None else to))
        return js(self.ctx, expr)

    def test_tp_fills_at_target_price_and_candle_time(self):
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 105, "pct": 50}]
        candles = [[1000, 100, 106, 99, 104, 10]]
        out = self.plan(orders, candles)
        self.assertIsNone(out["liq"])
        self.assertEqual(len(out["fills"]), 1)
        f = out["fills"][0]
        self.assertEqual(f["oid"], "o1")
        self.assertEqual(f["kind"], "tp")
        self.assertAlmostEqual(f["target"], 105.0)      # 체결가는 목표가
        self.assertEqual(f["at"], 1000000)              # 그 봉 시각
        self.assertAlmostEqual(f["m"], 250.0)
        self.assertAlmostEqual(f["usd"], 123.75)
        self.assertAlmostEqual(out["left"], 250.0)

    def test_liquidation_comes_first(self):
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 105, "pct": 100}]
        candles = [[1000, 100, 106, 90, 92, 10]]        # 저가 90 ≤ 청산가 90.5
        out = self.plan(orders, candles)
        self.assertEqual(out["fills"], [])              # 청산이 먼저 — 예약은 체결되지 않는다
        self.assertAlmostEqual(out["liq"]["price"], 90.5)
        self.assertEqual(out["liq"]["at"], 1000000)

    def test_stop_loss_first_when_both_in_bar(self):
        """한 봉에 익절·손절이 다 들어 있으면 진입가에 가까운(먼저 닿을) 손절부터."""
        orders = [{"id": "tp", "pid": "p1", "kind": "tp", "target": 105, "pct": 50},
                  {"id": "sl", "pid": "p1", "kind": "sl", "target": 97, "pct": 100}]
        candles = [[1000, 100, 106, 96, 104, 10]]
        out = self.plan(orders, candles)
        self.assertEqual([f["oid"] for f in out["fills"]], ["sl"])
        self.assertAlmostEqual(out["left"], 0.0)

    def test_orders_apply_one_after_another(self):
        orders = [{"id": "a", "pid": "p1", "kind": "tp", "target": 103, "pct": 50},
                  {"id": "b", "pid": "p1", "kind": "tp", "target": 106, "pct": 100}]
        candles = [[1000, 100, 110, 99, 108, 10]]
        out = self.plan(orders, candles)
        self.assertEqual([f["oid"] for f in out["fills"]], ["a", "b"])
        self.assertAlmostEqual(out["fills"][0]["m"], 250.0)
        self.assertAlmostEqual(out["fills"][1]["m"], 250.0)     # 남은 250 을 전부
        self.assertAlmostEqual(out["left"], 0.0)

    def test_candles_are_walked_in_order(self):
        """먼저 닿은 봉에서 체결되고, 그 뒤 봉은 보지 않는다(전량이면)."""
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 105, "pct": 100}]
        candles = [[1060, 100, 104, 99, 103, 10],
                   [1120, 103, 106, 102, 105, 10]]
        out = self.plan(orders, candles)
        self.assertEqual(len(out["fills"]), 1)
        self.assertEqual(out["fills"][0]["at"], 1120000)

    def test_only_closed_candles_inside_window(self):
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 105, "pct": 50}]
        # 900초 봉은 lastTickAt(990초) 전에 마감 — 보지 않는다
        out = self.plan(orders, [[900, 100, 106, 99, 105, 10]])
        self.assertEqual(out["fills"], [])
        # 1200초 봉은 아직 마감 전(to=1200초다) — 실시간 틱이 맡는다
        out2 = self.plan(orders, [[1200, 100, 106, 99, 105, 10]])
        self.assertEqual(out2["fills"], [])
        # 1140초 봉은 창 안에서 마감 — 체결
        out3 = self.plan(orders, [[1140, 100, 106, 99, 105, 10]])
        self.assertEqual(len(out3["fills"]), 1)

    def test_other_positions_orders_ignored(self):
        orders = [{"id": "x", "pid": "p2", "kind": "tp", "target": 105, "pct": 50}]
        out = self.plan(orders, [[1000, 100, 106, 99, 104, 10]])
        self.assertEqual(out["fills"], [])

    def test_short_position(self):
        pos = dict(self.POS, side="short", entry=100, liq=109.5)
        orders = [{"id": "t", "pid": "p1", "kind": "tp", "target": 95, "pct": 100}]
        out = self.plan(orders, [[1000, 100, 101, 94, 96, 10]], pos=pos)
        self.assertEqual(len(out["fills"]), 1)
        self.assertAlmostEqual(out["fills"][0]["target"], 95.0)
        self.assertGreater(out["fills"][0]["usd"], 0)


class ScreenTest(unittest.TestCase):
    """화면·문구 — 예약 카드, 비율 버튼, 알림 배너, 차트 선, 5개 언어."""

    def test_order_card_parts(self):
        for s in ('id="btOrdCard"', "data-btordpct", "data-btordq", "data-btordx",
                  'id="btOrdTarget"', 'id="btOrdAdd"', 'id="btOrdList"',
                  "btOrderCardHTML", "btPaintOrdCard", "btOrderAdd",
                  "btOrderCancel", "btOrderQuick", "btOrderPct"):
            self.assertIn(s, HTML)

    def test_partial_close_buttons(self):
        self.assertIn("data-btclosehalf", HTML)
        self.assertIn("data-svclosehalf", HTML)
        self.assertIn("function btClose(id, pct)", HTML)
        self.assertIn("function svClose(pct)", HTML)

    def test_orders_persisted(self):
        """"가입·로그인 없이 localStorage — 예약과 마지막 확인 시각도 함께 저장한다."""
        self.assertIn("orders: BT.orders || []", HTML)
        self.assertIn("lastTickAt: BT.lastTickAt || 0", HTML)
        self.assertIn("orders: SV.orders || []", HTML)
        self.assertIn("lastTickAt: SV.lastTickAt || 0", HTML)
        self.assertNotIn("/api/battle/order", HTML)

    def test_offline_replay_wired(self):
        self.assertIn("function btReplayPlan(", HTML)
        self.assertIn("function btCatchUp(", HTML)
        self.assertIn("function svCatchUp(", HTML)
        self.assertIn("function btWake()", HTML)
        self.assertIn("btWake();", HTML)
        self.assertIn("60000", HTML)                    # 60초 넘게 안 봤으면 복기
        self.assertIn("/api/candles", HTML)

    def test_candle_fetch_uses_chart_path(self):
        """복기는 화면과 같은 경로(candlesApi)로 봉을 받는다 — 거래소 폴백·직접 호출 포함."""
        self.assertIn("candlesApi(m, pick.tf, cnt)", HTML)
        self.assertIn("btPickTf(", HTML)

    def test_moon_banner(self):
        self.assertIn("btMoonHTML", HTML)
        self.assertIn("data-btmoonx", HTML)
        self.assertIn("🌙", HTML)
        self.assertIn("btMoonToast", HTML)

    def test_chart_lines_for_orders(self):
        """차트에 예약선 — TP 는 하늘색, SL 은 빨간 점선 + 'TP 50%' 이름표."""
        self.assertIn("o.kind === 'tp' ? '#0ea5e9' : '#ef5350'", HTML)
        self.assertIn("(o.kind === 'tp' ? 'TP ' : 'SL ') + o.pct + '%'", HTML)
        self.assertIn("LWC.LineStyle.Dashed", HTML)

    def test_five_languages(self):
        for s in ("🎯 예약 청산 (익절 · 손절)", "Saved exit (TP · SL)", "予約決済（利確・損切）",
                  "預約平倉（止盈・止損）", "Salida programada (TP · SL)",
                  "목표 가격", "Target price", "目標価格", "目標價格", "Precio objetivo",
                  "예약 걸기", "Set order", "予約する", "設定預約", "Programar",
                  "취소", "Anular", "내 체결", "My fills", "自分の約定", "我的成交", "Mis ejecuciones",
                  "분할 ", "partial ", "分割 ", "分批 ", "parcial "):
            self.assertIn(s, HTML)

    def test_no_sub_12px_font_in_new_css(self):
        """새 CSS 규칙의 글씨는 12px 이상(모바일 가독성 규칙)."""
        start = HTML.index("/* ── 🎯 예약 청산(익절·손절) · 비율 분할 청산 ── */")
        end = HTML.index("</style>", start)
        block = HTML[start:end]
        for m in re.finditer(r"font-size:([\d.]+)px", block):
            self.assertGreaterEqual(float(m.group(1)), 12, m.group(0))


if __name__ == "__main__":
    unittest.main()
