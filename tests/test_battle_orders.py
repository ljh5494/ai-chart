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
WICK = ["btOrderInBar", "btWickInit", "btWickFeed", "btWickHit"]
PLAN = CALC + WICK + ["btReplayPlan"]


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


class WickTest(unittest.TestCase):
    """
    주문을 건 뒤 지켜본 가격 범위 — 5초 폴링 사이 꼬리(틱 스침)로도 손절·익절을 놓치지 않는다.
    단, 주문을 걸기 전의 꼬리로 곧바로 오작동 체결되면 안 된다.
    """

    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")
        self.ctx = ctx_with(WICK)

    def feed(self, r_expr, px, candle=None):
        c = "null" if candle is None else json.dumps(candle)
        return js(self.ctx, "btWickFeed(%s, %s, %s)" % (r_expr, json.dumps(px), c))

    def make(self, px, candle=None, at=1000500):
        c = "null" if candle is None else json.dumps(candle)
        self.ctx.eval("var r = btWickInit({}, %s, %s, %d);" % (json.dumps(px), c, at))
        return "r"

    def test_tick_dip_and_recover_triggers_long_sl(self):
        """롱 손절 95 — 99 로 내려가고 94.8 을 스친 뒤 99.5 로 반등해도 체결돼야 한다."""
        self.make(100, {"time": 1000, "low": 99, "high": 101})
        self.feed("r", 99)
        self.assertFalse(js(self.ctx, "btWickHit('long','sl',95,r)"))
        self.feed("r", 94.8)
        self.feed("r", 99.5)                               # 반등해도 스친 저가가 남는다
        self.assertTrue(js(self.ctx, "btWickHit('long','sl',95,r)"))
        self.assertAlmostEqual(js(self.ctx, "r.lo"), 94.8, places=6)
        self.assertAlmostEqual(js(self.ctx, "r.hi"), 100.0, places=6)

    def test_short_sl_and_long_tp_wick(self):
        """숏 손절은 고가가, 롱 익절은 고가가 닿으면 잡는다."""
        self.make(100, {"time": 1000, "low": 99, "high": 100.5})
        self.feed("r", 100, {"time": 1000, "low": 99, "high": 104})
        self.assertFalse(js(self.ctx, "btWickHit('short','sl',105,r)"))
        self.feed("r", 100, {"time": 1000, "low": 99, "high": 105.4})
        self.assertTrue(js(self.ctx, "btWickHit('short','sl',105,r)"))
        self.assertTrue(js(self.ctx, "btWickHit('long','tp',105,r)"))

    def test_pre_order_wick_in_same_candle_ignored(self):
        """주문 전에 이미 찍혀 있던 꼬리(기준선 94)로는 바로 체결되지 않는다."""
        self.make(100, {"time": 1000, "low": 94, "high": 101})
        self.feed("r", 99.5, {"time": 1000, "low": 94, "high": 101})
        self.assertFalse(js(self.ctx, "btWickHit('long','sl',95,r)"))
        # 주문 뒤에 기준선보다 더 멀리 간 꼬리(93.8)가 새로 생기면 그때 잡는다
        self.feed("r", 99.5, {"time": 1000, "low": 93.8, "high": 101})
        self.assertTrue(js(self.ctx, "btWickHit('long','sl',95,r)"))

    def test_new_candle_after_order_full_range(self):
        """주문 뒤에 시작한 봉은 고저 전체가 주문 이후 가격 — 반등한 현재가 99.5 여도 저가 94.9 로 잡는다."""
        self.make(100, {"time": 1000, "low": 98, "high": 101})
        self.feed("r", 99.5, {"time": 1060, "low": 94.9, "high": 100.2})
        self.assertTrue(js(self.ctx, "btWickHit('long','sl',95,r)"))
        self.assertFalse(js(self.ctx, "btWickHit('long','tp',105,r)"))

    def test_candle_started_before_order_without_baseline_ignored(self):
        """큰 시간봉처럼 주문 전에 시작한 봉인데 기준선이 없으면 보수적으로 건너뛴다."""
        self.make(100, {"time": 1000, "low": 98, "high": 101})
        self.feed("r", 99.5, {"time": 900, "low": 90, "high": 105})
        self.assertFalse(js(self.ctx, "btWickHit('long','sl',95,r)"))
        self.assertFalse(js(self.ctx, "btWickHit('long','tp',105,r)"))

    def test_no_candle_legacy_order_uses_ticks_only(self):
        self.make(100, None)
        self.feed("r", 99.5, {"time": 1000, "low": 90, "high": 105})
        self.assertFalse(js(self.ctx, "btWickHit('long','sl',95,r)"))
        self.feed("r", 94.5)
        self.assertTrue(js(self.ctx, "btWickHit('long','sl',95,r)"))

    def test_null_range_and_bad_target(self):
        self.assertFalse(js(self.ctx, "btWickHit('long','sl',95,null)"))
        self.assertFalse(js(self.ctx, "btOrderInBar('long','sl',0,90,100)"))

    # ── 실제 btTick 한 바퀴 — 반등한 현재가여도 새 봉 꼬리로 손절 체결 ──
    TICK_STUB = """
    var BATTLE_FEE = 0.0005;
    var document = { body: { dataset: { sheet: '' } }, hidden: false };
    var BT = { on: true, done: false, mode: 'ai', orders: [], pos: [], closed: [], curve: [],
               cash: 1000, lastTickAt: 0, lastSaved: 0, moon: [], oBusy: false };
    var SV = { on: false, orders: [], pos: null };
    var S = { market: 'BTCUSDT', candles: [] };
    var BT_G1M = {};
    function btWickCandle(m){ return (m === S.market && S.candles.length) ? S.candles[S.candles.length - 1] : null; }
    var fills = [], saves = 0;
    function svTick(){} function duPoll(){} function duBustNews(){} function btNewsTick(){}
    function btPrice(m){ return 99.5; }
    function t(s){ return s; }
    function toast(){}
    function btBase(m){ return m; }
    function btPct(v){ return String(v); }
    function btSettle(i, px, why){ BT.pos.splice(i, 1); }
    function newsLiq(){}
    function btPosIndex(id){ for (var i = 0; i < BT.pos.length; i++) if (BT.pos[i].id === id) return i; return -1; }
    function btDropOrder(id){ BT.orders = BT.orders.filter(function (o) { return o.id !== id; }); }
    function btFillAt(i, kind, pct, px, at){ fills.push([kind, pct, px]); BT.pos.splice(i, 1); BT.orders = []; return { full: true }; }
    function btFillToast(){}
    function btSave(){ saves++; }
    function btEquity(){ return 1000; }
    function btEndsAt(){ return Date.now() + 86400000; }
    function btFinish(){}
    function mvTick(){} function mvPaintLive(){} function btPaintLive(){} function btFetchAi(){} function duSync(){}
    """

    def tick_ctx(self):
        ctx = quickjs.Context()
        ctx.eval(self.TICK_STUB + "\n" + "\n".join(body(n) for n in ["btOrderHit", "btOrderInBar", "btWickInit", "btWickFeed", "btWickHit", "btTick"]))
        return ctx

    def test_btTick_fills_sl_on_new_candle_wick_after_rebound(self):
        ctx = self.tick_ctx()
        ctx.eval("""
        S.candles = [{ time: 1060, open: 100, high: 100.2, low: 94.9, close: 99.5 }];
        BT.pos = [{ id: 'p1', m: 'BTCUSDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 80, t: 1000000 }];
        BT.orders = [btWickInit({ id: 'o1', pid: 'p1', m: 'BTCUSDT', side: 'long', kind: 'sl', target: 95, pct: 100, at: 1000500 },
                                100, { time: 1000, low: 98, high: 101 }, 1000500)];
        btTick();
        """)
        self.assertEqual(js(ctx, "fills"), [["sl", 100, 95]])

    def test_btTick_does_not_fill_on_pre_order_wick(self):
        ctx = self.tick_ctx()
        ctx.eval("""
        S.candles = [{ time: 1000, open: 100, high: 101, low: 94, close: 99.5 }];
        BT.pos = [{ id: 'p1', m: 'BTCUSDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 80, t: 1000000 }];
        BT.orders = [btWickInit({ id: 'o1', pid: 'p1', m: 'BTCUSDT', side: 'long', kind: 'sl', target: 95, pct: 100, at: 1000500 },
                                100, { time: 1000, low: 94, high: 101 }, 1000500)];
        btTick();
        """)
        self.assertEqual(js(ctx, "fills"), [])
        self.assertEqual(js(ctx, "BT.orders.length"), 1)

    def test_btTick_fills_sl_on_current_tick(self):
        ctx = self.tick_ctx()
        ctx.eval("""
        S.candles = [{ time: 1000, open: 100, high: 101, low: 99, close: 99.5 }];
        BT.pos = [{ id: 'p1', m: 'BTCUSDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 80, t: 1000000 }];
        BT.orders = [btWickInit({ id: 'o1', pid: 'p1', m: 'BTCUSDT', side: 'long', kind: 'sl', target: 99.8, pct: 50, at: 1000500 },
                                100, { time: 1000, low: 99, high: 101 }, 1000500)];
        btTick();
        """)
        self.assertEqual(js(ctx, "fills"), [["sl", 50, 99.8]])

    def test_btTick_liquidates_on_wick(self):
        """청산가도 꼬리로 잡는다 — 저가 79.5 가 청산가 80 을 스쳤다."""
        ctx = self.tick_ctx()
        ctx.eval("S.candles = [{ time: 1060, open: 100, high: 100.2, low: 79.5, close: 99.5 }];"
                 "BT.pos = [{ id: 'p1', m: 'BTCUSDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 80, t: 1000000 }];"
                 "BT.orders = []; btTick();")
        self.assertEqual(js(ctx, "BT.pos.length"), 0)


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

    def test_order_placed_mid_candle_ignores_pre_order_wick(self):
        """주문을 건 봉(1000)의 기준선 저가 94 보다 더 내려간 적이 없으면 주문 전 꼬리로 체결하지 않는다."""
        o = {"id": "o1", "pid": "p1", "kind": "sl", "target": 95, "pct": 100,
             "at": 1000500, "ct": 1000, "bLo": 94, "bHi": 101}
        out = self.plan([o], [[1000, 100, 101, 94, 99, 10]])
        self.assertEqual(out["fills"], [])
        # 주문 뒤에 기준선보다 더 멀리 간 꼬리(93.5)가 새로 생기면 그 봉에서 잡는다
        out2 = self.plan([o], [[1000, 100, 101, 93.5, 99, 10]])
        self.assertEqual(len(out2["fills"]), 1)
        self.assertEqual(out2["fills"][0]["oid"], "o1")

    def test_order_before_candle_uses_full_range(self):
        """주문이 봉 시작보다 먼저면 그 봉의 고저 전체가 주문 이후다."""
        o = {"id": "o1", "pid": "p1", "kind": "sl", "target": 95, "pct": 100,
             "at": 990000, "ct": 900, "bLo": 99, "bHi": 101}
        out = self.plan([o], [[1000, 100, 101, 94, 99, 10]])
        self.assertEqual(len(out["fills"]), 1)

    def test_order_mid_candle_without_baseline_is_skipped(self):
        """기준선 없는 옛 예약은 주문 전 시작 봉을 건너뛰어 오작동을 막는다."""
        o = {"id": "o1", "pid": "p1", "kind": "sl", "target": 95, "pct": 100, "at": 1000500}
        out = self.plan([o], [[1000, 100, 101, 94, 99, 10]])
        self.assertEqual(out["fills"], [])


class ScreenTest(unittest.TestCase):
    """화면·문구 — 예약 카드, 비율 버튼, 알림 배너, 차트 선, 5개 언어."""

    def test_order_card_parts(self):
        for s in ('id="btOrdCard"', "data-btordpct", "data-btordq", "data-btordx",
                  'id="btOrdTarget"', 'id="btOrdAdd"', 'id="btOrdList"',
                  "btOrderCardHTML", "btPaintOrdCard", "btOrderAdd",
                  "btOrderCancel", "btOrderQuick", "btOrderPct"):
            self.assertIn(s, HTML)

    def test_partial_close_buttons(self):
        # 2026-12-20 — 포지션 카드의 고정 50% 버튼은 종료 비중 슬라이더(1%~100%) + [종료 실행]으로 바뀌었다
        self.assertIn("data-btcpct", HTML)
        self.assertIn("class=\"bt-levrange bt-clsrange\"", HTML)
        self.assertIn("data-btcpctq", HTML)
        self.assertIn("function btClose(id, pct)", HTML)
        self.assertIn("data-svclosehalf", HTML)          # 10분 서바이벌은 기존 그대로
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

    def test_live_and_wick_wired(self):
        """시세·봉이 갱신될 때마다 즉시 체크 + 주문 뒤 꼬리 범위로 예약 체결(4개 모드 공통)."""
        self.assertIn("function btWickInit(", HTML)
        self.assertIn("function btWickFeed(", HTML)
        self.assertIn("function btWickHit(", HTML)
        self.assertIn("btLiveTick();", body("applyQuotes"))       # 시세가 들어오는 즉시
        self.assertIn("btLiveTick();", body("tickCandles"))       # 새 봉·갱신된 고저로 즉시
        self.assertIn("btTick();", body("btLiveTick"))
        self.assertIn("btWickFeed(od, px, cnd)", body("btTick"))
        self.assertIn("btWickHit(p.side, 'sl', p.liq, prng)", body("btTick"))   # 청산가도 꼬리로
        self.assertIn("btWickFeed(od, px, scnd)", body("svTick"))
        self.assertIn("btWickHit(SV.pos.side, 'sl', SV.pos.liq, spr)", body("svTick"))
        self.assertIn("btWake(true)", HTML)                       # 백그라운드에서 돌아오면 복기
        self.assertIn("btWickInit(", body("btOrderAdd"))          # 주문을 건 순간의 봉 고저를 기준선으로
        # 차트가 1시간·일봉이어도 게임 종목은 1분봉 꼬리를 본다
        self.assertIn("function btMinuteFeed(", HTML)
        self.assertIn("function btWickCandle(", HTML)
        self.assertIn("btWickCandle(p.m)", body("btTick"))
        self.assertIn("btWickCandle(SV.pos.m)", body("svTick"))
        self.assertIn("btMinuteFeed()", body("btLiveTick"))
        self.assertIn("btMinuteFeed(true)", body("btEnter"))
        # 차트 자동 갱신이 꺼져 있어도 게임 틱은 돌고, 게임 시세는 계속 받는다
        self.assertIn("if (typeof btTick === 'function') btTick();", body("startTimers"))
        self.assertIn("btGameLive()", body("startTimers"))
        self.assertIn("btGameLive()", body("btLiveTick"))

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
