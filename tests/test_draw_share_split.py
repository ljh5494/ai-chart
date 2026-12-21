"""시간봉을 바꿔도 작도가 보인다 — 분할 화면·300→1,000 병합·붓 좌표 (2026-12-21 제보).

  "그리고 15분봉에 선그었는데 다른 시간봉에선 안보여 이것도 저번에 고쳤는데 또 그러네"

12-18 에 저장 키를 종목별로 합쳐(cc2:dw:<종목>) 한 화면에서 시간봉을 바꾸면 선이 따라오게 고쳤다.
그 뒤 들어온 분할 화면에서는 오버레이 판(#chrome 안의 #ov)이 '고른 칸' 안으로 옮겨 다녀서,
고르지 않은 칸(다른 시간봉을 띄운 칸)에는 같은 종목의 선이 아예 그려지지 않았다.

검증
  1) 고르지 않은 칸도 자기 캔버스(.pov)에 그 칸의 종목·봉으로 작도를 그린다 — 고른 칸은 #ov 그대로.
     다른 종목 칸·숨은 칸에서는 그리지 않고, 끝난 뒤 전역(S·charts.price·candleSeries·ovCtx)은 원래대로.
  2) draw()·범위 변경·paneLoad·paneFullFill·paneTick·saveDraws·paneActivate 가 모두 이 그리기를 부른다.
  3) 300→1,000 병합 때 칸의 보던 구간(p.view)도 앞에 붙은 봉 수만큼 민다 —
     안 그러면 그 칸을 나중에 골랐을 때 paneActivate 가 옛 인덱스로 되돌려 한 달 전 봉을 보여 준다.
  4) 붓·형광펜의 lx 는 그 봉에서 그린 점에만 민다 — 다른 봉에서 그린 점은 시각(t)으로 자리를 잡으므로
     lx 를 밀면 원래 봉으로 돌아왔을 때 점이 엉뚱한 곳으로 밀려 사라진다.
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:  # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def body(html, fn_name):
    m = re.search(r'function\s+' + re.escape(fn_name) + r'\s*\(', html)
    if not m:
        raise AssertionError('함수를 찾지 못함: %s' % fn_name)
    i = m.start()
    j = html.index('{', m.end() - 1)
    depth, k, n = 0, j, len(html)
    while k < n:
        c = html[k]
        if c in ('"', "'", '`'):
            q = c
            k += 1
            while k < n and html[k] != q:
                if html[k] == '\\':
                    k += 1
                k += 1
        elif c == '/' and k + 1 < n and html[k + 1] == '/':
            k = html.find('\n', k)
            if k < 0:
                break
            continue
        elif c == '/' and k + 1 < n and html[k + 1] == '*':
            k = html.find('*/', k + 2)
            if k < 0:
                break
            k += 1
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        k += 1
    raise AssertionError('함수 끝을 찾지 못함: %s' % fn_name)


PANEL_PRELUDE = r"""
var calls = [];
var S = { hideAll: false, market: 'BTCUSDT', tf: '15m', candles: [{ time: 1 }], idx: { 1: 0 }, draws: [{ id: 'activeOnly' }], theme: 'dark' };
var charts = { price: { name: 'chart0' } };
var candleSeries = { name: 'series0' };
var ovCtx = { name: 'ov0' };
var ovW = 390, ovH = 300;
var PANE_MAX = 4;
var DR = { BTCUSDT: [{ id: 'd1', type: 'trend', t1: 1, p1: 1, t2: 2, p2: 2 }] };
function migrateDraws(m) { return DR[m] || []; }
function drawValid(d) { return !!(d && d.type); }
function isElliott(t) { return false; }
function elVisible(d) { return true; }
function drawOne(d) { calls.push({ id: d.id, tf: S.tf, mkt: S.market, ch: charts.price && charts.price.name, se: candleSeries && candleSeries.name, ctx: ovCtx && ovCtx.name }); }
function mkCtx(name) {
  return { name: name, cleared: false, tf: null, setTransform: function () { this.tf = 'set'; },
           clearRect: function () { this.cleared = true; } };
}
var document = { createElement: function () {
  var cv = { className: '', width: 0, height: 0, style: {}, _ctx: null,
    getContext: function () { if (!this._ctx) this._ctx = mkCtx('paneCanvas'); return this._ctx; } };
  return cv;
} };
var window = { devicePixelRatio: 2 };
var SPL = { on: true, act: 0, pane: [null, null] };
function activePane() { return SPL.pane[SPL.act]; }
function paneAt(i) { return SPL.pane[i] || null; }
function mkPane(i, market, tf, chartName) {
  return { i: i, market: market, tf: tf, chart: { name: chartName }, series: { name: 'se' + i },
           candles: [{ time: 1 }], idx: { 1: 0 }, wrap: { clientWidth: 390, clientHeight: 300,
             appendChild: function (cv) { this.child = cv; } }, slot: { hidden: false }, ovC: null };
}
SPL.pane[0] = mkPane(0, 'BTCUSDT', '15m', 'chart0');
SPL.pane[1] = mkPane(1, 'BTCUSDT', '1h', 'chart1');
SPL.pane[0].ovC = { width: 0, height: 0, style: {}, _ctx: mkCtx('actOv'), getContext: function () { return this._ctx; } };
"""

PANEL_FUNCS = ['readDrawsFor', 'paneOvCanvas', 'clearPaneOv', 'drawPaneShapes', 'drawInactivePanes']


@unittest.skipIf(quickjs is None, 'quickjs 모듈 없음')
class InactivePaneDrawingTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.ctx = quickjs.Context()
        self.ctx.eval(PANEL_PRELUDE)
        self.ctx.eval('\n'.join(body(self.html, f) for f in PANEL_FUNCS))

    def ev(self, js):
        return json.loads(self.ctx.eval('JSON.stringify(' + js + ')'))

    def test_inactive_pane_draws_on_its_own_canvas_with_its_tf(self):
        res = self.ev('(function () { drawPaneShapes(SPL.pane[1]); return calls; })()')
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]['id'], 'd1')
        self.assertEqual(res[0]['tf'], '1h')            # 그 칸의 시간봉으로 좌표를 계산
        self.assertEqual(res[0]['ch'], 'chart1')        # 그 칸의 차트
        self.assertEqual(res[0]['se'], 'se1')           # 그 칸의 캔들 시리즈
        self.assertEqual(res[0]['ctx'], 'paneCanvas')   # 그 칸 전용 캔버스(p.ovC)
        st = self.ev('({w: SPL.pane[1].ovC.width, h: SPL.pane[1].ovC.height, sw: SPL.pane[1].ovC.style.width,'
                     ' cls: SPL.pane[1].ovC.className, attached: SPL.pane[1].wrap.child === SPL.pane[1].ovC})')
        self.assertEqual((st['w'], st['h']), (780, 600))   # 390×300 @2x
        self.assertEqual(st['sw'], '390px')
        self.assertEqual(st['cls'], 'pov')
        self.assertTrue(st['attached'])

    def test_globals_are_restored_after_drawing_inactive_pane(self):
        st = self.ev('(function () { drawPaneShapes(SPL.pane[1]); return { tf: S.tf, mkt: S.market, d: S.draws[0].id,'
                     ' ch: charts.price.name, se: candleSeries.name, ctx: ovCtx.name, w: ovW, h: ovH, c: S.candles[0].time }; })()')
        self.assertEqual(st, {'tf': '15m', 'mkt': 'BTCUSDT', 'd': 'activeOnly', 'ch': 'chart0',
                              'se': 'series0', 'ctx': 'ov0', 'w': 390, 'h': 300, 'c': 1})

    def test_active_pane_clears_its_extra_canvas_and_does_not_double_draw(self):
        res = self.ev('(function () { drawPaneShapes(SPL.pane[0]); return { n: calls.length, cleared: SPL.pane[0].ovC._ctx.cleared }; })()')
        self.assertEqual(res['n'], 0)               # 고른 칸은 #ov 가 draw() 에서 그린다
        self.assertTrue(res['cleared'])             # p.ovC 에 남은 옛 그림은 지운다

    def test_same_symbol_drawings_show_in_every_pane_of_that_symbol_only(self):
        res = self.ev('''(function () {
          drawInactivePanes();
          var a = calls.length;
          SPL.pane[1].market = 'ETHUSDT'; calls = [];
          drawPaneShapes(SPL.pane[1]);
          return { first: a, eth: calls.length };
        })()''')
        self.assertEqual(res['first'], 1)           # 15m·1h 둘 다 BTCUSDT → 안 고른 칸에 그려짐
        self.assertEqual(res['eth'], 0)             # ETHUSDT 칸에는 BTC 선이 가지 않는다

    def test_hidden_slot_and_single_layout_draw_nothing(self):
        res = self.ev('''(function () {
          SPL.pane[1].slot.hidden = true; drawPaneShapes(SPL.pane[1]);
          var hid = calls.length;
          SPL.pane[1].slot.hidden = false; SPL.on = false; drawInactivePanes();
          var single = calls.length;
          return { hid: hid, single: single };
        })()''')
        self.assertEqual(res, {'hid': 0, 'single': 0})

    def test_hide_all_respected(self):
        res = self.ev('(function () { S.hideAll = true; drawPaneShapes(SPL.pane[1]); return calls.length; })()')
        self.assertEqual(res, 0)


BRUSH_PRELUDE = r"""
var saved = 0;
function saveDraws() { saved++; }
var S = { tf: '1h', draws: [] };
function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
"""


@unittest.skipIf(quickjs is None, 'quickjs 모듈 없음')
class ShiftFreehandTest(unittest.TestCase):
    def setUp(self):
        html = read(INDEX)
        self.ctx = quickjs.Context()
        self.ctx.eval(BRUSH_PRELUDE)
        self.ctx.eval(body(html, 'shiftFreehand'))

    def test_shifts_only_points_drawn_on_current_timeframe(self):
        self.ctx.eval("""S.draws = [{ type: 'brush', pts: [
            { lx: 10, tf: '15m', t: 100, p: 1 }, { lx: 20, tf: '15m', t: 200, p: 1 } ] },
          { type: 'brush', pts: [ { lx: 30, tf: '1h', t: 300, p: 1 }, { lx: 40, tf: '1h', t: 400, p: 1 }, { lx: 50, t: 500, p: 1 } ] }];""")
        self.ctx.eval("shiftFreehand(700)")
        out = json.loads(self.ctx.eval("JSON.stringify(S.draws)"))
        self.assertEqual([p['lx'] for p in out[0]['pts']], [10, 20])      # 다른 봉(15m)에서 그린 붓은 그대로
        self.assertEqual([p['lx'] for p in out[1]['pts']], [730, 740, 750])   # 같은 봉(1h)·tf 없는 옛 점은 민다
        self.assertEqual(self.ctx.eval("saved"), 1)
        # 15m 로 돌아가면 lx 가 그대로라(ptScreenX 가 lx 사용) 원래 자리에 보인다
        self.ctx.eval("S.tf = '15m'; shiftFreehand(300)")
        out2 = json.loads(self.ctx.eval("JSON.stringify(S.draws)"))
        self.assertEqual([p['lx'] for p in out2[0]['pts']], [310, 320])   # 이제 15m 점만 민다
        self.assertEqual(out2[1]['pts'][0]['lx'], 730)                    # 1h 점은 그대로
        self.assertEqual(out2[1]['pts'][1]['lx'], 740)


class SplitDrawingWiringTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_css_and_functions_exist(self):
        h = self.html
        self.assertIn('.pov{position:absolute;left:0;top:0;z-index:3;pointer-events:none;}', h)
        for fn in ('readDrawsFor', 'paneOvCanvas', 'clearPaneOv', 'drawPaneShapes', 'drawInactivePanes'):
            self.assertIn('function %s(' % fn, h)

    def test_draw_and_range_redraw_inactive_panes(self):
        d = body(self.html, 'draw')
        self.assertIn('drawInactivePanes()', d)
        self.assertLess(d.index('drawInactivePanes()'), d.index('if (!S.candles.length || !ovW) return;'))
        bc = body(self.html, 'bindCoreChart')
        self.assertIn('drawPaneShapes(p)', bc)
        self.assertLess(bc.index('drawPaneShapes(p)'), bc.index('if (p !== activePane()) return;'))

    def test_load_merge_tick_save_clear_wiring(self):
        self.assertIn('drawInactivePanes()', body(self.html, 'saveDraws'))
        self.assertIn('drawPaneShapes(p)', body(self.html, 'paneLoad'))
        self.assertIn('drawPaneShapes(p)', body(self.html, 'paneFullFill'))
        self.assertIn('drawPaneShapes(p)', body(self.html, 'paneTick'))
        self.assertIn('clearPaneOv(p)', body(self.html, 'paneClear'))
        self.assertIn('clearPaneOv(p)', body(self.html, 'paneSetMarket'))
        self.assertIn('drawInactivePanes()', body(self.html, 'layoutPanes'))

    def test_pane_view_shifted_when_older_bars_merge(self):
        pf = body(self.html, 'paneFullFill')
        self.assertIn('if (p.view) p.view = { from: p.view.from + added, to: p.view.to + added };', pf)
        self.assertLess(pf.index('if (p.view) p.view ='), pf.index('setVisibleLogicalRange({ from: vr.from + added'))
        mo = body(self.html, 'mergeOlderActive')
        self.assertIn('if (ap && ap.view) ap.view = { from: ap.view.from + added, to: ap.view.to + added };', mo)

    def test_shift_freehand_checks_point_timeframe(self):
        sf = body(self.html, 'shiftFreehand')
        self.assertIn('if (p.tf && p.tf !== S.tf) return;', sf)
        self.assertIn("d.type !== 'brush' && d.type !== 'highlight' && d.type !== 'path'", sf)

    def test_web_chart_copy_is_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/index.html 없음')
        with open(WEB_INDEX, encoding='utf-8') as f:
            self.assertEqual(f.read(), self.html)


if __name__ == '__main__':
    unittest.main()
