"""✨ 내 포지션 카드 → 차트 이동 + 진입·청산선 Y축 자동 포함 — 2026-12-21.

이종혁 님 승인 UX 개선 2가지
  1) 게임 '내 포지션' 카드의 종목·포지션 정보 줄을 탭하면 그 포지션 종목(p.m) 차트로 이동하고
     모바일에서는 게임 시트를 닫아 차트와 진입·청산선을 바로 보여 준다.
     · 종료 버튼 · 종료 비중 슬라이더 · 예약 청산(TP/SL) 카드는 버튼 밖의 별도 영역이라
       안쪽 컨트롤을 눌러도 차트 이동이 일어나지 않는다.
     · 이미 그 종목 차트면 다시 불러오지 않는다. 탭 가능한 힌트('차트 보기 ↗')는 5개 언어.
  2) 진입가·청산가(및 TP/SL) 선이 지금 캔들 가격 범위 밖이어도 Y축 자동 범위(autoScale)에
     포함돼 기본 보기에서 잘리지 않는다 — 캔들 시리즈의 autoscaleInfoProvider 사용.
     · 포지션이 없거나 다른 종목 차트면 기존 스케일과 완전히 동일(original() 그대로 반환).
     · <=0 · NaN · Infinity 같은 비상값은 무시.
     · 1x 청산가처럼 너무 먼 값(캔들 범위의 BT_SCALE_MAX_RATIO 배를 넘는 값)은 건너뛰어
       캔들이 납작해지지 않게 한다 — 5x~100x 는 한 화면에 들어온다.

    python3 -m pytest tests/test_pos_card_chart_yscale.py -q
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                         # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")
HTML = open(INDEX, encoding="utf-8").read()


def fn_body(html, name):
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*{", html)
    if not m:
        raise AssertionError("함수를 찾지 못함: %s" % name)
    start = m.start()
    i = m.end() - 1
    depth = 0
    k = i
    while k < len(html):
        ch = html[k]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return html[start:k + 1]
        elif ch in "'\"`":
            q = ch
            k += 1
            while k < len(html):
                if html[k] == "\\":
                    k += 2
                    continue
                if html[k] == q:
                    break
                k += 1
        k += 1
    raise AssertionError("함수 본문을 찾지 못함: %s" % name)


class PosCardStaticTest(unittest.TestCase):
    def test_pos_card_header_is_button_and_controls_stay_outside(self):
        pos = fn_body(HTML, "btPosHTML")
        self.assertIn('class="bt-posgo" data-btposgo="', pos)
        self.assertIn("btPosGoTx()", pos)                       # 힌트 문구(5개 언어)
        go = pos.index('data-btposgo="')
        endgo = pos.index("</button>", go)
        cls = pos.index("bt-cls", endgo)
        self.assertLess(go, endgo)                              # 버튼이 먼저 닫히고
        self.assertLess(endgo, cls)                             # 슬라이더·종료 버튼은 그 밖(뒤)
        self.assertIn("bt-clsrange", pos[cls:])
        self.assertIn("data-btclose=", pos[cls:])
        # 탭 버튼 안에는 컨트롤이 없어야 한다 — 종료·슬라이더·예약 마크업이 버튼 앞에 오면 안 됨
        go_markup = pos[pos.index("'<button type=\"button\" class=\"bt-posgo\""):endgo]
        for ctl in ("bt-clsrange", "data-btclose", "data-btcpctq", "bt-ord"):
            self.assertNotIn(ctl, go_markup)

    def test_survival_pos_card_header_is_button_and_close_buttons_outside(self):
        sv = fn_body(HTML, "svPosHTML")
        self.assertIn('class="bt-posgo" data-btposgo="', sv)
        self.assertIn("btPosGoTx()", sv)
        go = sv.index('data-btposgo="')
        endgo = sv.index("</button>", go)
        pb = sv.index('<div class="bt-pbtns">', endgo)
        self.assertLess(go, endgo)
        self.assertLess(endgo, pb)
        self.assertIn("data-svclose", sv[pb:])
        self.assertIn("data-svclosehalf", sv[pb:])
        go_markup = sv[sv.index("'<button type=\"button\" class=\"bt-posgo\""):endgo]
        self.assertNotIn("data-svclose", go_markup)

    def test_hint_translated_five_languages(self):
        b = fn_body(HTML, "btPosGoTx")
        for s in ("차트 보기", "View chart", "チャートを見る", "查看圖表", "Ver chart"):
            self.assertIn(s, b)
        self.assertIn("↗", fn_body(HTML, "btPosHTML"))
        self.assertIn("↗", fn_body(HTML, "svPosHTML"))

    def test_click_delegation_and_navigation_logic(self):
        bind = fn_body(HTML, "btBind")
        self.assertIn("tgt.closest('[data-btposgo]')", bind)
        self.assertIn("btPosGo(el.getAttribute('data-btposgo'))", bind)
        go = fn_body(HTML, "btPosGo")
        self.assertIn("if (m !== S.market)", go)                # 이미 그 종목이면 유지
        self.assertIn("setMarket(m)", go)
        self.assertIn("isWideLayout()", go)                     # 모바일에서만 시트 닫기
        self.assertIn("if (!wide)", go)
        self.assertIn("closeSheets()", go)

    def test_css_hint_and_pointer(self):
        css = HTML.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertIn(".bt-posgo{", css)
        self.assertIn("cursor:pointer", css.split(".bt-posgo{", 1)[1].split("}", 1)[0])
        self.assertIn(".bt-posgo-h{", css)
        self.assertIn('html[data-theme="light"] .bt-posgo-h{', css)
        self.assertIn(".bt-pr2{display:block", css)

    def test_autoscale_provider_wired_on_every_candle_series(self):
        bc = fn_body(HTML, "buildCharts")
        self.assertIn("autoscaleInfoProvider: btScaleProvider(candleSeries)", bc)
        pm = fn_body(HTML, "paneMakeAt")
        self.assertIn("autoscaleInfoProvider: btScaleProvider(p.series)", pm)
        sl = fn_body(HTML, "btSyncLines")
        self.assertIn("btScaleApply(candleSeries)", sl)
        for fn in ("btScalePrices", "btScaleRange", "btScaleCtx", "btScaleProvider", "btScaleApply"):
            self.assertIn("function " + fn + "(", HTML)

    def test_qa_scale_hook_is_qa_only(self):
        q = fn_body(HTML, "qaHooks")
        self.assertIn("if (window.CC_NOTRACK !== 'qa') return;", q)
        self.assertIn("scale: function ()", q)

    def test_web_chart_index_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/index.html 없음")
        with open(WEB_INDEX, encoding="utf-8") as f:
            self.assertEqual(f.read(), HTML, "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


SCALE_HARNESS = r"""
var BT_SCALE_MAX_RATIO = 6;
var BT = { on: false, pos: [], orders: [] };
var SV = { on: false, pos: null, orders: [] };
var S = { market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' };
var SPL = { act: 0, pane: [] };
var candleSeries = null;
function paneAt(i) { return SPL.pane[i] || null; }
"""

SCALE_RUNNER = r"""
var out = {};
function orig(lo, hi, margins) {
  var obj = { priceRange: { minValue: lo, maxValue: hi } };
  if (margins) obj.margins = margins;
  return function () { return obj; };
}

// ① btScaleRange — 비상값 무시 · 범위 밖 선 포함
out.inside = btScaleRange(100, 200, [150]);
out.invalid = btScaleRange(100, 200, [0, -5, NaN, Infinity, -Infinity, 'abc', null, undefined]);
out.expand = btScaleRange(100, 200, [90, 220]);
out.expandEntry = btScaleRange(100, 200, [150, 90]);

// ② 실제 숫자 — BTCUSDT 15m 최근 90봉(2026-12-21 라이브): 45,508.9 ~ 47,445.1 · 진입 45,762.5
var C_LO = 45508.9, C_HI = 47445.1, E = 45762.5;
out.levels = {};
[1, 5, 10, 25, 50, 100].forEach(function (lev) {
  var liq = lev === 1 ? E * 0.05 : E * (1 - 0.95 / lev);
  var r = btScaleRange(C_LO, C_HI, [E, liq]);
  out.levels[lev] = {
    liq: liq, min: r.minValue, max: r.maxValue,
    liqIn: r.minValue <= liq + 1e-9, spanRatio: (r.maxValue - r.minValue) / (C_HI - C_LO)
  };
});
// ③ 아주 먼 TP 는 건너뛰고 가까운 진입·청산은 포함 — 캔들 범위의 6배 상한
out.farTp = btScaleRange(100, 110, [108, 105, 40]);         // 40 은 -60% — span 70 > 60 skip (108·105 는 안쪽이라 포함)
out.mixed = btScaleRange(100, 110, [50, 105, 95]);          // 50 먼저? 95(가까움)·105 → span 100-50=50 ≤ 60 포함
out.hugeSpan = btScaleRange(100, 110, [108, 109, 105, 60]);
out.zeroSpan = btScaleRange(100, 100, [90]);

// ④ btScalePrices — 현재 차트 종목·dataKey 가 맞는 포지션만
BT = { on: true, orders: [{ id: 'o1', pid: 'a', target: 110, pct: 50, kind: 'tp' }, { id: 'o2', pid: 'x', target: 999, pct: 50, kind: 'sl' }],
       pos: [{ id: 'a', m: 'BTCUSDT', entry: 100, liq: 90 }, { id: 'b', m: 'ETHUSDT', entry: 2000, liq: 1990 }] };
SV = { on: false, pos: null, orders: [] };
out.pricesOk = btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m');
out.pricesWrongKey = btScalePrices('BTCUSDT', '15m', '');
out.pricesOtherTf = btScalePrices('BTCUSDT', '15m', 'BTCUSDT|1h');
out.pricesOtherMkt = btScalePrices('ETHUSDT', '15m', 'ETHUSDT|15m');   // BTC 는 빠지고 ETH 만
// 비상값은 건너뛴다
BT = { on: true, orders: [], pos: [{ id: 'c', m: 'BTCUSDT', entry: NaN, liq: 0 }, { id: 'd', m: 'BTCUSDT', entry: -1, liq: -3 }] };
out.pricesBad = btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m');
// BT.on 이 꺼져 있으면 BT 포지션은 빠지고 SV 만
BT = { on: false, orders: [], pos: [{ id: 'a', m: 'BTCUSDT', entry: 100, liq: 90 }] };
SV = { on: true, pos: { id: 's1', m: 'BTCUSDT', entry: 100, liq: 95, lev: 100 }, orders: [{ id: 'so', pid: 's1', target: 105, pct: 25, kind: 'tp' }] };
out.pricesSurv = btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m');
BT = { on: false, orders: [], pos: [] };
SV = { on: false, pos: null, orders: [] };
out.pricesNone = btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m');

// 5) btScaleProvider — original() 을 그대로/넓혀 돌려준다(이 시리즈는 지금 고른 차트 시리즈)
S = { market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' };
SPL.pane = [];
candleSeries = 'SER';
var o1 = orig(45000, 47000);
var pBtc = btScaleProvider('SER')(o1);
out.provNone = (pBtc === o1());                              // 포지션 없으면 같은 결과 그대로
BT = { on: true, orders: [{ id: 'o1', pid: 'p1', target: 46000, pct: 50, kind: 'tp' }],
       pos: [{ id: 'p1', m: 'ETHUSDT', entry: 2000, liq: 1900 }] };   // 다른 종목
out.provOther = (btScaleProvider('SER')(o1) === o1());
BT = { on: true, orders: [], pos: [{ id: 'p1', m: 'BTCUSDT', entry: 46000, liq: 44300 }] };
S.dataKey = '';                                              // 봉이 아직 안 왔을 때
out.provNoData = (btScaleProvider('SER')(o1) === o1());
S.dataKey = 'BTCUSDT|15m';
var r1 = btScaleProvider('SER')(o1);
out.provExpand = { min: r1.priceRange.minValue, max: r1.priceRange.maxValue };
// margins 가 있으면 보존
var mg = { above: 1, below: 2 };
var r2 = btScaleProvider('SER')(orig(45000, 47000, mg));
out.provMargins = r2.margins;
// original 이 null 이면 null
out.provNull = btScaleProvider('SER')(function () { return null; });

// 6) btScaleCtx — 비활성 분할 칸은 그 칸의 시장·dataKey 를 본다
(function () {
  var s0 = { name: 's0' }, s1 = { name: 's1' };
  candleSeries = s0;
  SPL = { act: 0, pane: [
    { series: s0, market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' },
    { series: s1, market: 'ETHUSDT', tf: '1h', dataKey: 'ETHUSDT|1h' }] };
  var ctx0 = btScaleCtx(s0), ctx1 = btScaleCtx(s1), ctxX = btScaleCtx({ name: 'nope' });
  out.ctx0 = [ctx0.market, ctx0.tf, ctx0.dataKey];
  out.ctx1 = [ctx1.market, ctx1.tf, ctx1.dataKey];
  out.ctxX = [ctxX.market, ctxX.tf, ctxX.dataKey];
})();
JSON.stringify(out);
"""


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class ScalePureJsTest(unittest.TestCase):
    def run_js(self):
        c = quickjs.Context()
        src = (SCALE_HARNESS + "\n" + fn_body(HTML, "btScalePrices") + "\n" + fn_body(HTML, "btScaleRange")
               + "\n" + fn_body(HTML, "btScaleCtx") + "\n" + fn_body(HTML, "btScaleProvider") + "\n" + SCALE_RUNNER)
        c.eval(src)
        return json.loads(c.eval("JSON.stringify(out)"))

    def test_range_inside_invalid_and_expand(self):
        r = self.run_js()
        self.assertEqual(r["inside"], {"minValue": 100, "maxValue": 200, "added": 1})
        self.assertEqual(r["invalid"], {"minValue": 100, "maxValue": 200, "added": 0})
        self.assertEqual(r["expand"], {"minValue": 90, "maxValue": 220, "added": 2})
        self.assertEqual(r["expandEntry"], {"minValue": 90, "maxValue": 200, "added": 2})

    def test_leverage_levels_5x_to_100x_included_and_1x_is_not_squashed(self):
        r = self.run_js()
        lv = r["levels"]
        self.assertFalse(lv["1"]["liqIn"])                      # 1x 청산가(0 근처)는 건너뛴다
        self.assertLess(lv["1"]["spanRatio"], 1.0001)           # 캔들 범위 그대로 — 납작해지지 않음
        for k in ("5", "10", "25", "50", "100"):
            self.assertTrue(lv[k]["liqIn"], "%sx 청산가가 범위에 들어와야 함" % k)
            self.assertLessEqual(lv[k]["spanRatio"], 6 + 1e-9)  # 상한 6배
            self.assertGreaterEqual(lv[k]["min"], lv[k]["liq"] - 1e-9)
        self.assertLess(lv["100"]["spanRatio"], lv["5"]["spanRatio"])

    def test_far_targets_skipped_and_span_cap(self):
        r = self.run_js()
        self.assertEqual(r["farTp"], {"minValue": 100, "maxValue": 110, "added": 2})   # 40(-60%) 은 skip
        self.assertEqual(r["mixed"], {"minValue": 50, "maxValue": 110, "added": 3})    # 100..110 + 50(span 60) 까지
        for key in ("farTp", "mixed", "hugeSpan"):
            span = r[key]["maxValue"] - r[key]["minValue"]
            self.assertLessEqual(span, 60 + 1e-9)
        self.assertEqual(r["zeroSpan"], {"minValue": 100, "maxValue": 100, "added": 0})

    def test_scale_prices_filters_by_market_and_data_key(self):
        r = self.run_js()
        self.assertEqual(r["pricesOk"], [100, 90, 110])
        self.assertEqual(r["pricesWrongKey"], [])
        self.assertEqual(r["pricesOtherTf"], [])
        self.assertEqual(r["pricesOtherMkt"], [2000, 1990])
        self.assertEqual(r["pricesBad"], [])
        self.assertEqual(r["pricesSurv"], [100, 95, 105])
        self.assertEqual(r["pricesNone"], [])

    def test_provider_returns_original_when_no_position_or_other_chart(self):
        r = self.run_js()
        self.assertTrue(r["provNone"])
        self.assertTrue(r["provOther"])
        self.assertTrue(r["provNoData"])
        self.assertIsNone(r["provNull"])

    def test_provider_expands_to_include_entry_and_liq(self):
        r = self.run_js()
        self.assertEqual(r["provExpand"], {"min": 44300, "max": 47000})
        self.assertEqual(r["provMargins"], {"above": 1, "below": 2})

    def test_scale_ctx_uses_pane_own_market_for_inactive_pane(self):
        r = self.run_js()
        self.assertEqual(r["ctx0"], ["BTCUSDT", "15m", "BTCUSDT|15m"])
        self.assertEqual(r["ctx1"], ["ETHUSDT", "1h", "ETHUSDT|1h"])
        self.assertEqual(r["ctxX"], ["", "", ""])


POSGO_HARNESS = r"""
function t(ko) { return ko; }
function nameOf(m) { return m === 'BTCUSDT' ? '비트코인' : '이더리움'; }
function validSymbol(m) { return !!m; }
var S = { market: 'ETHUSDT' };
var WIDE = false;
var calls = [];
function setMarket(m) { calls.push(['setMarket', m]); S.market = m; }
function closeSheets() { calls.push(['closeSheets']); }
function isWideLayout() { return WIDE; }
function toast(msg) { calls.push(['toast', msg]); }
"""

POSGO_RUNNER = r"""
var out = {};
function reset(mk, wide) { S.market = mk; WIDE = wide; calls = []; }

// ① 모바일 · ETHUSDT 차트 + BTCUSDT 포지션 → 차트 전환 + 시트 닫기
reset('ETHUSDT', false);
btPosGo('BTCUSDT');
out.mobileSwitch = { market: S.market, calls: calls.slice() };

// ② 모바일 · 이미 그 종목이면 다시 불러오지 않고 시트만 닫기
reset('ETHUSDT', false);
btPosGo('ETHUSDT');
out.mobileSame = { market: S.market, calls: calls.slice() };

// ③ PC(넓은 화면) → 차트만 전환, 시트는 그대로
reset('ETHUSDT', true);
btPosGo('BTCUSDT');
out.wideSwitch = { market: S.market, calls: calls.slice() };

// ④ 빈 값·잘못된 값은 아무 일도 안 한다
reset('ETHUSDT', false);
btPosGo('');
btPosGo(null);
out.empty = { market: S.market, calls: calls.slice() };
JSON.stringify(out);
"""


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class PosGoJsTest(unittest.TestCase):
    def run_js(self):
        c = quickjs.Context()
        c.eval(POSGO_HARNESS + "\n" + fn_body(HTML, "btPosGoTx") + "\n" + fn_body(HTML, "btPosGo")
               + "\n" + POSGO_RUNNER)
        return json.loads(c.eval("JSON.stringify(out)"))

    def test_mobile_switches_market_and_closes_sheet(self):
        r = self.run_js()
        self.assertEqual(r["mobileSwitch"]["market"], "BTCUSDT")
        names = [c[0] for c in r["mobileSwitch"]["calls"]]
        self.assertIn("setMarket", names)
        self.assertIn("closeSheets", names)
        self.assertLess(names.index("setMarket"), names.index("closeSheets"))

    def test_same_market_keeps_chart_and_still_closes_sheet_on_mobile(self):
        r = self.run_js()
        self.assertEqual(r["mobileSame"]["market"], "ETHUSDT")
        names = [c[0] for c in r["mobileSame"]["calls"]]
        self.assertNotIn("setMarket", names)
        self.assertIn("closeSheets", names)

    def test_wide_screen_keeps_sheet_open(self):
        r = self.run_js()
        self.assertEqual(r["wideSwitch"]["market"], "BTCUSDT")
        names = [c[0] for c in r["wideSwitch"]["calls"]]
        self.assertIn("setMarket", names)
        self.assertNotIn("closeSheets", names)

    def test_empty_market_does_nothing(self):
        r = self.run_js()
        self.assertEqual(r["empty"]["calls"], [])


SYNC_HARNESS = r"""
var BT_SCALE_MAX_RATIO = 6;
var LWC = { LineStyle: { Solid: 0, Dashed: 2 } };
function t(ko) { return ko; }
var SPL = { act: 0, pane: [] };
var S = { market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' };
var SV = { on: false, pos: null, orders: [] };
var made = [];
function mkSeries(name) {
  return { name: name, opts: null, applies: 0,
    createPriceLine: function (o) { var l = { opt: o, alive: true }; made.push(l); return l; },
    removePriceLine: function (l) { l.alive = false; },
    applyOptions: function (o) { this.applies++; for (var k in o) this.opts = this.opts || {}, this.opts[k] = o[k]; } };
}
var candleSeries = mkSeries('s1');
function paneAt(i) { return SPL.pane[i] || null; }
var origObj = { priceRange: { minValue: 45000, maxValue: 47000 } };
function original() { return origObj; }
"""

SYNC_RUNNER = r"""
var out = {};
SPL.pane = [{ series: candleSeries, market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' }];
BT = { on: true, pos: [{ id: 'u1', m: 'BTCUSDT', side: 'long', lev: 25, entry: 46000, liq: 44300 }],
       orders: [], sig: '', lines: [], lineSeries: null };
btSyncLines();
var pr = candleSeries.opts && candleSeries.opts.autoscaleInfoProvider;
out.hasProvider = typeof pr === 'function';
var res = pr ? pr(original) : null;
out.withPos = res && res.priceRange ? [res.priceRange.minValue, res.priceRange.maxValue] : null;
out.applies = candleSeries.applies;

// 다른 종목 차트로 바뀜 — 선은 지워지고 provider 는 original 그대로 돌려준다
S.market = 'ETHUSDT'; S.dataKey = 'ETHUSDT|15m';
btSyncLines();
pr = candleSeries.opts.autoscaleInfoProvider;
out.otherLines = BT.lines.length;
out.otherSame = pr ? (pr(original) === origObj) : null;

// dataKey 가 아직 안 맞을 때(봉 오는 중)는 넓히지 않는다
S.market = 'BTCUSDT'; S.dataKey = '';
btSyncLines();
pr = candleSeries.opts.autoscaleInfoProvider;
out.noDataSame = pr ? (pr(original) === origObj) : null;

// 봉 도착(dataKey 일치) — sig 가 달라져 다시 계산된다(provider 가 넓힌다)
S.dataKey = 'BTCUSDT|15m';
btSyncLines();
pr = candleSeries.opts.autoscaleInfoProvider;
res = pr ? pr(original) : null;
out.afterData = res && res.priceRange ? [res.priceRange.minValue, res.priceRange.maxValue] : null;

// 포지션이 모두 끝나면 선을 지우고 provider 도 원래대로
BT.pos = []; BT.sig = '';
btSyncLines();
pr = candleSeries.opts.autoscaleInfoProvider;
out.closedLines = BT.lines.length;
out.closedSame = pr ? (pr(original) === origObj) : null;
JSON.stringify(out);
"""


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class SyncScaleJsTest(unittest.TestCase):
    def run_js(self):
        c = quickjs.Context()
        fns = ["btClearLines", "btSyncLines", "btScalePrices", "btScaleRange", "btScaleCtx",
               "btScaleProvider", "btScaleApply"]
        src = SYNC_HARNESS + "\n" + "\n".join(fn_body(HTML, n) for n in fns) + "\n" + SYNC_RUNNER
        c.eval(src)
        return json.loads(c.eval("JSON.stringify(out)"))

    def test_lines_apply_autoscale_provider_and_include_entry_liq(self):
        r = self.run_js()
        self.assertTrue(r["hasProvider"])
        self.assertEqual(r["withPos"], [44300, 47000])
        self.assertGreaterEqual(r["applies"], 1)

    def test_other_market_or_no_data_keeps_default_scale(self):
        r = self.run_js()
        self.assertEqual(r["otherLines"], 0)
        self.assertTrue(r["otherSame"])
        self.assertTrue(r["noDataSame"])

    def test_data_arrival_and_position_close_refresh_provider(self):
        r = self.run_js()
        self.assertEqual(r["afterData"], [44300, 47000])
        self.assertEqual(r["closedLines"], 0)
        self.assertTrue(r["closedSame"])


if __name__ == "__main__":
    unittest.main()
