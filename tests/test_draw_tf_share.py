"""시간봉을 바꿔도 작도 공유 — 2026-12-18 사용자 제보.

  "내가 4시간봉에 줄을 그었는데 15분봉에서는 줄이 없어 이부분 고쳐야돼"

검증 항목
  1) 작도 저장 키가 종목별 통합(cc2:dw:<종목>)이다 — 4H에서 그린 추세선이 15m에서도 로드되고,
     15m에서 새로 그린 도형이 4H에서도 로드된다. 다른 종목(ETHUSDT)에는 섞이지 않는다.
  2) 예전 봉별 키(cc2:dw:<종목>:<봉>)는 첫 로드 때 통합 키로 자동 이전된다 — 유실 없이 합치고
     같은 id 는 하나만 남기며, id 없는 도형에는 새 id 를 붙인다. 저장에 실패하면 예전 키를 남겨 둔다.
     종목에 ':' 가 들어가는 심볼(UPBIT:KRW-BTC)도 예전 키로 오인하지 않는다.
  3) 시간↔x 변환은 봉 간격(tfSec)에 비례한다 — 4H의 과거 저점(15m에서는 화면 왼쪽 밖)과 미래 여백의
     점으로 그은 추세선이 15m 화면 안에서 정확한 기울기·가격 위치로 그려지고, 반대로 15m에서 그은
     선을 4H로 옮겨도 같은 가격 위치를 지난다.
  4) 붓·형광펜 점은 다른 봉에서 시각(t)으로 자리를 잡는다(tf 가 다르면 lx 를 쓰지 않음).
  5) 알림 개수는 종목 키 하나(S.market)에만 세어 봉마다 중복 집계되지 않는다.

index.html 의 실제 함수 본문을 꺼내 quickjs 로 실행한다(네트워크·브라우저 없음).
"""
import json
import math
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

T_END = 1797552000          # 2026-12-18 00:00 UTC (14400·900 의 공배수)
T_13D = T_END - 13 * 86400  # 4H 봉 78개 전 = 2026-12-05 00:00 UTC


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def body(html, fn_name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지 (문자열·주석은 건너뛴다)."""
    m = re.search(r'function\s+' + re.escape(fn_name) + r'\s*\(', html)
    if not m:
        raise AssertionError('함수를 찾지 못함: %s' % fn_name)
    i = m.start()
    j = html.index('{', m.end() - 1)
    depth = 0
    k = j
    n = len(html)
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


PRELUDE = r"""
var localStorage = (function () {
  var m = {};
  return {
    getItem: function (k) { return Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null; },
    setItem: function (k, v) { m[k] = String(v); },
    removeItem: function (k) { delete m[k]; },
    key: function (i) { var ks = Object.keys(m); return (i >= 0 && i < ks.length) ? ks[i] : null; },
    get length() { return Object.keys(m).length; }
  };
})();
var S = { market: 'BTCUSDT', tf: '4h', candles: [], idx: {}, draws: [] };
var TFSEC = { '1m': 60, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800 };
var DK = 'cc2:dw:';
var DRAWTYPES = ['hline', 'hray', 'vline', 'trend', 'ray', 'extline', 'channel', 'fib', 'box', 'circle',
                 'triangle', 'arrow', 'arrow_up', 'arrow_down', 'brush', 'highlight', 'path', 'text', 'rr',
                 'elliott5', 'elliott3'];
var EL_N = { elliott5: 6, elliott3: 4 };
var P2TYPES = ['trend', 'ray', 'extline', 'channel', 'fib', 'box', 'circle', 'triangle', 'arrow'];
var el = {
  drCount: { textContent: '' },
  bellCount: { textContent: '' }, moreAlertN: { textContent: '' },
  bellBtn: { classList: { toggle: function () {} } },
  barBellCount: { textContent: '' },
  bellChip: { textContent: '', classList: { toggle: function () {} } },
  barBell: { classList: { toggle: function () {} } }
};
var __lsfail = '';
function LSget(k, d) { try { var v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } }
function LSset(k, v) { if (k === __lsfail) return false; try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } }
function LSdel(k) { try { localStorage.removeItem(k); } catch (e) {} }
function num(v) { if (v === null || v === undefined || v === '') return null; var n = Number(v); return isFinite(n) ? n : null; }
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function newDrawId() { newDrawId.n = (newDrawId.n || 0) + 1; return 'gen' + newDrawId.n; }
function renderDrawCount() {}
function syncAlerts() {}
function normRR() {}
function alertCapable(d) { return !!d && (d.type === 'hline' || d.type === 'trend'); }
function activeAlertCount() {
  var n = 0;
  (S.draws || []).forEach(function (d) { if (d.alert && alertCapable(d)) n++; });
  return n;
}
// 보이는 구간: 논리 210~303(마지막 90봉 + 오른쪽 여백 3봉)을 폭 390px 에, 봉 간격 4.2px
var VIS = { from: 210, span: 93, k: 4.2, w: 390 };
function visLogical() { return VIS; }
var TS = { from: 210, k: 4.2 };
function logicalToX(lg) { return (lg - TS.from) * TS.k; }
"""

DRAW_FUNCS = ['drawKey', 'drawLegacyKey', 'drawLegacyParts', 'drawTfRank', 'drawLegacyKeys',
              'mergeDrawLists', 'migrateDraws', 'migrateAllDraws', 'loadDraws', 'saveDraws',
              'isElliott', 'elNeed', 'elPtsValid', 'drawValid']
TIME_FUNCS = ['barSec', 'logicalOfTime', 'timeOfLogical', 'xOfTime', 'ptScreenX']
ALERT_FUNCS = ['syncAlerts']


def make_ctx(html, funcs):
    ctx = quickjs.Context()
    ctx.eval(PRELUDE)
    src = '\n'.join(body(html, f) for f in funcs)
    ctx.eval(src)
    return ctx


def bars(n, sec, end):
    """일정 간격 봉 목록 — time 만 의미가 있고 가격은 아무 값이면 된다."""
    first = end - (n - 1) * sec
    return [{'time': first + i * sec, 'open': 100.0 + i, 'high': 101.0 + i,
             'low': 99.0 + i, 'close': 100.5 + i} for i in range(n)]


def seed(ctx, key, val):
    """localStorage 에 LSset 과 같은 JSON 문자열로 넣는다."""
    ctx.eval("localStorage.setItem(%s, %s)" % (json.dumps(key), json.dumps(json.dumps(val, ensure_ascii=False))))


def ls_keys(ctx):
    return json.loads(ctx.eval(
        "(function(){var a=[];for(var i=0;i<localStorage.length;i++)a.push(localStorage.key(i));"
        "return JSON.stringify(a);})()"))


def ls_get(ctx, key):
    return json.loads(ctx.eval("JSON.stringify(LSget(%s, null))" % json.dumps(key)))


def trend(id_=None, t1=1000, p1=100.0, t2=2000, p2=110.0):
    d = {'type': 'trend', 't1': t1, 'p1': p1, 't2': t2, 'p2': p2}
    if id_:
        d['id'] = id_
    return d


def hline(id_=None, p=100.0):
    d = {'type': 'hline', 'p': p}
    if id_:
        d['id'] = id_
    return d


@unittest.skipIf(quickjs is None, 'quickjs 모듈 없음')
class DrawStorageShareTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_draw_key_is_symbol_wide(self):
        ctx = make_ctx(self.html, DRAW_FUNCS + ['syncAlerts'])
        self.assertEqual(ctx.eval("drawKey()"), 'cc2:dw:BTCUSDT')
        ctx.eval("S.market = 'UPBIT:KRW-BTC'; S.tf = '15m';")
        self.assertEqual(ctx.eval("drawKey()"), 'cc2:dw:UPBIT:KRW-BTC')
        self.assertEqual(ctx.eval("drawLegacyKey('BTCUSDT', '4h')"), 'cc2:dw:BTCUSDT:4h')

    def test_legacy_key_parser(self):
        ctx = make_ctx(self.html, DRAW_FUNCS)
        r = json.loads(ctx.eval("JSON.stringify(drawLegacyParts('cc2:dw:BTCUSDT:4h'))"))
        self.assertEqual(r, {'market': 'BTCUSDT', 'tf': '4h'})
        r = json.loads(ctx.eval("JSON.stringify(drawLegacyParts('cc2:dw:UPBIT:KRW-BTC:15m'))"))
        self.assertEqual(r, {'market': 'UPBIT:KRW-BTC', 'tf': '15m'})
        self.assertIsNone(ctx.eval("drawLegacyParts('cc2:dw:BTCUSDT')"))
        self.assertIsNone(ctx.eval("drawLegacyParts('cc2:dw:BTCUSDT:9x')"))
        self.assertIsNone(ctx.eval("drawLegacyParts('cc2:other')"))

    def test_migrate_merges_without_loss_and_dedupes(self):
        ctx = make_ctx(self.html, DRAW_FUNCS)
        seed(ctx, 'cc2:dw:BTCUSDT', [trend('dup', p1=100.0), hline('base1', p=41000.0)])
        seed(ctx, 'cc2:dw:BTCUSDT:4h', [
            trend('dup', p1=999.0),                 # 같은 id — 통합 저장소 것이 남아야 한다
            trend('t4', p1=42000.0),
            {'type': 'box', 't1': 1000, 'p1': 1.0, 't2': 2000, 'p2': 2.0},   # id 없음 → 새 id
            {'id': 'bad1', 'type': 'bogus'},                                   # 잘못된 도형은 거른다
            {'id': 'bad2', 'type': 'trend', 't1': 1},                          # 값이 빠짐
        ])
        seed(ctx, 'cc2:dw:BTCUSDT:15m', [trend('t15', p1=43000.0), trend('dup', p1=888.0)])
        seed(ctx, 'cc2:dw:BTCUSDT:1d', [hline('h1d', p=44000.0)])
        seed(ctx, 'cc2:dw:ETHUSDT:1h', [trend('e1', p1=3000.0)])
        seed(ctx, 'cc2:dw:UPBIT:KRW-BTC:4h', [hline('u1', p=60000000.0)])
        seed(ctx, 'cc2:other', {'keep': 1})

        ctx.eval("migrateAllDraws();")
        merged = ls_get(ctx, 'cc2:dw:BTCUSDT')
        self.assertIsInstance(merged, list)
        ids = [d['id'] for d in merged]
        self.assertEqual(len(ids), len(set(ids)), '중복 id 가 남았다: %s' % ids)
        self.assertEqual(set(['dup', 'base1', 't4', 't15', 'h1d']) - set(ids), set())
        self.assertEqual([d['id'] for d in merged].count('dup'), 1)
        self.assertEqual(len(merged), 6)             # dup·base1·t4·(id 없는 box)·t15·h1d
        dup = [d for d in merged if d['id'] == 'dup'][0]
        self.assertEqual(dup['p1'], 100.0, '통합 저장소의 도형이 먼저 남아야 한다')
        box = [d for d in merged if d['type'] == 'box'][0]
        self.assertTrue(box['id'].startswith('gen'))
        self.assertEqual([d['type'] for d in merged if d['id'] in ('bad1', 'bad2')], [])

        keys = ls_keys(ctx)
        for gone in ('cc2:dw:BTCUSDT:4h', 'cc2:dw:BTCUSDT:15m', 'cc2:dw:BTCUSDT:1d',
                     'cc2:dw:ETHUSDT:1h', 'cc2:dw:UPBIT:KRW-BTC:4h'):
            self.assertNotIn(gone, keys, '예전 키가 남았다: %s' % gone)
        self.assertIn('cc2:dw:ETHUSDT', keys)
        self.assertIn('cc2:dw:UPBIT:KRW-BTC', keys)
        self.assertIn('cc2:other', keys)
        self.assertEqual([d['id'] for d in ls_get(ctx, 'cc2:dw:ETHUSDT')], ['e1'])
        self.assertEqual([d['id'] for d in ls_get(ctx, 'cc2:dw:UPBIT:KRW-BTC')], ['u1'])

        # 두 번째 호출은 아무것도 바꾸지 않는다(멱등)
        before = json.dumps(ls_get(ctx, 'cc2:dw:BTCUSDT'), sort_keys=True)
        ctx.eval("migrateAllDraws();")
        self.assertEqual(json.dumps(ls_get(ctx, 'cc2:dw:BTCUSDT'), sort_keys=True), before)

    def test_migration_keeps_legacy_when_save_fails(self):
        ctx = make_ctx(self.html, DRAW_FUNCS)
        seed(ctx, 'cc2:dw:SOLUSDT:15m', [trend('s1', p1=150.0)])
        ctx.eval("__lsfail = 'cc2:dw:SOLUSDT';")
        merged = json.loads(ctx.eval("JSON.stringify(migrateDraws('SOLUSDT'))"))
        self.assertEqual([d['id'] for d in merged], ['s1'])
        keys = ls_keys(ctx)
        self.assertIn('cc2:dw:SOLUSDT:15m', keys, '저장 실패 때 예전 키를 지우면 유실된다')
        self.assertNotIn('cc2:dw:SOLUSDT', keys)
        ctx.eval("__lsfail = ''; migrateDraws('SOLUSDT');")
        keys = ls_keys(ctx)
        self.assertNotIn('cc2:dw:SOLUSDT:15m', keys)
        self.assertEqual([d['id'] for d in ls_get(ctx, 'cc2:dw:SOLUSDT')], ['s1'])

    def test_drawings_shared_across_timeframes_and_kept_per_symbol(self):
        ctx = make_ctx(self.html, DRAW_FUNCS)
        seed(ctx, 'cc2:dw:BTCUSDT:4h', [trend('t4', t1=T_13D, p1=40787.1, t2=T_END, p2=44506.8)])
        seed(ctx, 'cc2:dw:ETHUSDT:1h', [hline('e1', p=3000.0)])

        # 15m 으로 전환해도 4H 에서 그린 선이 그대로 로드된다
        ctx.eval("S.market = 'BTCUSDT'; S.tf = '15m'; S.draws = []; loadDraws();")
        ids = json.loads(ctx.eval("JSON.stringify(S.draws.map(function(d){return d.id;}))"))
        self.assertEqual(ids, ['t4'])

        # 15m 에서 새로 그린 도형은 통합 키에 저장되고 4H 로 바꿔도 보인다
        ctx.eval("S.draws.push({id:'new15', type:'trend', t1:%d, p1:43000, t2:%d, p2:44600}); saveDraws();"
                 % (T_END - 2 * 86400, T_END))
        self.assertIn('cc2:dw:BTCUSDT', ls_keys(ctx))
        self.assertNotIn('cc2:dw:BTCUSDT:15m', ls_keys(ctx))
        ctx.eval("S.tf = '4h'; S.draws = []; loadDraws();")
        ids = json.loads(ctx.eval("JSON.stringify(S.draws.map(function(d){return d.id;}))"))
        self.assertEqual(set(ids), {'t4', 'new15'})

        # 다른 종목은 섞이지 않는다
        ctx.eval("S.market = 'ETHUSDT'; S.tf = '1h'; S.draws = []; loadDraws();")
        ids = json.loads(ctx.eval("JSON.stringify(S.draws.map(function(d){return d.id;}))"))
        self.assertEqual(ids, ['e1'])
        # 다시 BTCUSDT 로 돌아오면 두 선이 그대로
        ctx.eval("S.market = 'BTCUSDT'; S.tf = '15m'; S.draws = []; loadDraws();")
        ids = json.loads(ctx.eval("JSON.stringify(S.draws.map(function(d){return d.id;}))"))
        self.assertEqual(set(ids), {'t4', 'new15'})

    def test_alerts_counted_once_per_symbol(self):
        ctx = make_ctx(self.html, DRAW_FUNCS + ALERT_FUNCS)
        seed(ctx, 'cc2:alerts', {'BTCUSDT:15m': 2, 'BTCUSDT:4h': 2, 'ETHUSDT': 1})
        ctx.eval("S.market = 'BTCUSDT'; S.tf = '15m'; S.draws = [{id:'h', type:'hline', p:100, alert:1}];")
        ctx.eval("syncAlerts();")
        all_ = ls_get(ctx, 'cc2:alerts')
        self.assertEqual(all_, {'BTCUSDT': 1, 'ETHUSDT': 1})
        ctx.eval("S.tf = '4h'; syncAlerts();")
        self.assertEqual(ls_get(ctx, 'cc2:alerts'), {'BTCUSDT': 1, 'ETHUSDT': 1})
        ctx.eval("S.draws = []; syncAlerts();")
        self.assertEqual(ls_get(ctx, 'cc2:alerts'), {'ETHUSDT': 1})


@unittest.skipIf(quickjs is None, 'quickjs 모듈 없음')
class TimeframeCoordinateTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.ctx = make_ctx(self.html, DRAW_FUNCS + TIME_FUNCS)
        self.c4 = bars(300, 14400, T_END)
        self.c15 = bars(300, 900, T_END)

    def _set(self, tf, candles):
        self.ctx.eval("S.tf = %s; S.candles = %s;" % (json.dumps(tf), json.dumps(candles)))

    def test_logical_and_time_scale_by_tfsec(self):
        self._set('15m', self.c15)
        first15 = self.c15[0]['time']
        self.assertAlmostEqual(self.ctx.eval("logicalOfTime(%d)" % T_13D),
                               (T_13D - first15) / 900.0, places=9)
        self.assertLess(self.ctx.eval("logicalOfTime(%d)" % T_13D), -900.0)
        # 미래 여백 — 마지막 15m 봉 뒤로 15분 간격(tfSec)에 비례
        self.assertAlmostEqual(self.ctx.eval("logicalOfTime(%d)" % (T_END + 1800)),
                               299 + 1800 / 900.0, places=9)
        # 안쪽 시각은 봉 사이도 비율로
        mid = first15 + 123 * 900 + 300
        self.assertAlmostEqual(self.ctx.eval("logicalOfTime(%d)" % mid), 123 + 300 / 900.0, places=9)
        # 시각 → 논리 → 시각 왕복
        for t in (T_13D, mid, T_END + 1800):
            rt = self.ctx.eval("timeOfLogical(logicalOfTime(%d))" % t)
            self.assertAlmostEqual(rt, t, delta=1.0)
        # 4H 로 바꾸면 같은 시각이 4H 간격으로 계산된다
        self._set('4h', self.c4)
        self.assertAlmostEqual(self.ctx.eval("logicalOfTime(%d)" % T_END), 299.0, places=9)
        self.assertAlmostEqual(self.ctx.eval("logicalOfTime(%d)" % (T_END + 3600)),
                               299 + 3600 / 14400.0, places=9)

    def test_4h_trend_with_offleft_past_and_future_margin_on_15m(self):
        """4H 저점(과거, 15m 화면 왼쪽 밖) ~ 미래 여백 점 → 15m 화면 안에서 같은 직선."""
        self._set('15m', self.c15)
        p1, p2 = 40787.10, 44506.80
        t1 = T_13D            # 4H 봉 시각 (15m 첫 봉보다 ~9.5일 앞)
        t2 = T_END + 1800     # 마지막 봉 뒤 30분(미래 여백 2봉)
        x1 = self.ctx.eval("xOfTime(%d)" % t1)
        x2 = self.ctx.eval("xOfTime(%d)" % t2)
        self.assertTrue(math.isfinite(x1) and math.isfinite(x2))
        self.assertLess(x1, -1000.0, '과거 점은 화면 왼쪽 밖이어야 한다')
        self.assertGreater(x2, 350.0)
        # 화면 안 여러 x 에서 직선 위 가격(화면 좌표로 보간) == 같은 시각의 원래 추세선 가격
        for x in (0.0, 97.5, 210.0, 378.0):
            from_screen = p1 + (p2 - p1) * (x - x1) / (x2 - x1)
            lg = 210.0 + x / 4.2
            ts = self.ctx.eval("timeOfLogical(%f)" % lg)
            from_time = p1 + (p2 - p1) * (ts - t1) / (t2 - t1)
            self.assertAlmostEqual(from_screen, from_time, delta=0.02,
                                   msg='x=%.1f 에서 4H→15m 추세선 가격이 어긋남' % x)

    def test_15m_trend_maps_back_to_4h(self):
        """15m 에서 그은 선을 4H 로 옮겨도 같은 시각·가격을 지난다."""
        p1, p2 = 43000.0, 44600.0
        t1 = self.c15[100]['time']      # 12/16 무렵 (15m 봉 시각)
        t2 = T_END + 1800
        self._set('4h', self.c4)
        x1 = self.ctx.eval("xOfTime(%d)" % t1)
        x2 = self.ctx.eval("xOfTime(%d)" % t2)
        self.assertTrue(math.isfinite(x1) and math.isfinite(x2))
        for x in (20.0, 150.0, 330.0):
            from_screen = p1 + (p2 - p1) * (x - x1) / (x2 - x1)
            lg = 210.0 + x / 4.2
            ts = self.ctx.eval("timeOfLogical(%f)" % lg)
            from_time = p1 + (p2 - p1) * (ts - t1) / (t2 - t1)
            self.assertAlmostEqual(from_screen, from_time, delta=0.05,
                                   msg='x=%.1f 에서 15m→4H 추세선 가격이 어긋남' % x)

    def test_brush_point_uses_time_on_other_timeframe(self):
        ctx = self.ctx
        t_mid = self.c15[150]['time']
        self._set('15m', self.c15)
        sx_other = ctx.eval("ptScreenX({lx: 50, t: %d, tf: '4h', p: 44000})" % t_mid)
        sx_time = ctx.eval("xOfTime(%d)" % t_mid)
        self.assertAlmostEqual(sx_other, sx_time, places=6)
        self.assertNotAlmostEqual(sx_other, ctx.eval("logicalToX(50)"), places=3)
        # 같은 봉이면 봉 눈금(lx)을 그대로 쓴다
        self.assertAlmostEqual(ctx.eval("ptScreenX({lx: 50, t: %d, tf: '15m', p: 44000})" % t_mid),
                               ctx.eval("logicalToX(50)"), places=6)
        # 예전 점(t·tf 없음)은 lx 로 그린다
        self.assertAlmostEqual(ctx.eval("ptScreenX({lx: 50, p: 44000})"),
                               ctx.eval("logicalToX(50)"), places=6)


class WiringTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_index_wiring(self):
        self.assertIn("function drawKey(m) { return DK + (m || S.market); }", self.html)
        self.assertNotIn("DK + S.market + ':' + S.tf", self.html)
        ld = body(self.html, 'loadDraws')
        self.assertIn('migrateDraws(S.market)', ld)
        self.assertIn('function migrateAllDraws()', self.html)
        boot = self.html[self.html.index('function boot()'):]
        self.assertLess(boot.index('migrateAllDraws()'), boot.index('loadDraws();'))
        # 알림 점검도 통합 키(cc2:dw:<종목>)의 종목 이름을 그대로 쓴다
        coa = body(self.html, 'checkOtherAlerts')
        self.assertIn('drawLegacyParts(k)', coa)
        self.assertIn('k.slice(DK.length)', coa)
        # 붓·형광펜 점에 시각(t)과 봉(tf)을 함께 저장한다
        self.assertIn("return { lx: lg, t: timeOfLogical(lg), tf: S.tf, p: pr, x: x, y: y };", self.html)
        self.assertIn('S.stroke.pts.push({ lx: sp.lx, t: sp.t, tf: sp.tf, p: sp.p })', self.html)

    def test_web_chart_copy_identical(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 없음')
        self.assertEqual(read(INDEX), read(WEB_INDEX), 'web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요')


if __name__ == '__main__':
    unittest.main()
