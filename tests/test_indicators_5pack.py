"""📈 차트핑 보조지표 5종 풀세트 (2027-01-01) — VWAP · Supertrend · Stoch RSI · ATR · OBV.

사용자 선택: "보조지표 몇개 더 추가 할까?" → "⚡ 5종 풀세트 (위 3종 + ATR + OBV) — 분석파까지 한 번에"

  - VWAP      : 본판 오버레이. HLC3 × 거래량 누적 평균, 기본은 UTC 일자(00:00) 리셋. 두께·색·리셋 설정.
  - Supertrend: 본판 오버레이. ATR(10) × 3.0, 상승/하락 추세를 테마 상승색(UP)/하락색(DN) 두 선으로 나눠 그림.
  - Stoch RSI : 하단 패널. RSI(14)→Stoch(14)→%K(3)/%D(3), 80/50/20 점선 + 20~80 밴드, 0~100 고정 스케일.
  - ATR       : 하단 패널. Wilder 평활 True Range(14).
  - OBV       : 하단 패널. 종가 방향에 따른 거래량 누적.

모두 브라우저에서 봉 값만으로 계산한다(서버 요청 0). 이 파일은
  1) 실제 계산 함수를 quickjs 로 실행해 Python 참조 구현과 값이 같은지 보고(정확도·경계값)
  2) 마크업·배선·설정·숨기기/삭제·분할 칸·높이 자동 축소·5개 언어·저장 하위 호환·문서/비교표·web-chart 동기화를
     문자열로 확인한다(네트워크는 부르지 않는다).
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                        # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
README = os.path.join(HERE, '..', 'README.md')
VS = os.path.join(HERE, '..', 'vs-tradingview.html')
LLMS = os.path.join(HERE, '..', 'llms.txt')
WEB = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'web-chart'))
FIXTURE = os.path.join(HERE, 'fixtures', 'ichi_sol_usdt_4h.json')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def body(html, fn_name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    i = html.index('function ' + fn_name + '(')
    j = html.index('{', html.index(')', i))
    depth = 0
    for k in range(j, len(html)):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
    raise AssertionError('함수 본문을 찾지 못함: %s' % fn_name)


def candles():
    """고정 픽스처 300봉(4h) + 결정적 거래량."""
    raw = json.load(open(FIXTURE, encoding='utf-8'))
    out = []
    for i, r in enumerate(raw):
        out.append({'time': int(r[0]), 'open': float(r[1]), 'high': float(r[2]),
                    'low': float(r[3]), 'close': float(r[4]),
                    'volume': round(((i * 37) % 100 + 1) * 1.5, 4)})
    return out


# ── Python 참조 구현 (교과서 정의를 그대로 옮김) ──────────────────────────
def ref_vwap(cs, reset=True):
    out, pv, vv, day = [], 0.0, 0.0, None
    for b in cs:
        if reset:
            d = b['time'] // 86400
            if d != day:
                day, pv, vv = d, 0.0, 0.0
        tp = (b['high'] + b['low'] + b['close']) / 3.0
        vol = b['volume'] if b['volume'] > 0 else 0.0
        pv += tp * vol
        vv += vol
        out.append(pv / vv if vv > 0 else None)
    return out


def ref_tr(cs):
    out = []
    for i, b in enumerate(cs):
        pc = cs[i - 1]['close'] if i > 0 else b['close']
        out.append(max(b['high'] - b['low'], abs(b['high'] - pc), abs(b['low'] - pc)))
    return out


def ref_wilder(vals, n):
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    prev = sum(vals[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(vals)):
        prev = (prev * (n - 1) + vals[i]) / n
        out[i] = prev
    return out


def ref_supertrend(cs, period=10, mult=3.0):
    atr = ref_wilder(ref_tr(cs), period)
    up = [None] * len(cs)
    dn = [None] * len(cs)
    d = [0] * len(cs)
    fu = fl = None
    for i, b in enumerate(cs):
        if atr[i] is None:
            continue
        hl2 = (b['high'] + b['low']) / 2.0
        bu, bl = hl2 + mult * atr[i], hl2 - mult * atr[i]
        if fu is None:
            fu, fl, d[i] = bu, bl, 1
        else:
            pc = cs[i - 1]['close']
            fu = bu if (bu < fu or pc > fu) else fu
            fl = bl if (bl > fl or pc < fl) else fl
            if d[i - 1] < 0:
                d[i] = 1 if b['close'] > fu else -1
            else:
                d[i] = -1 if b['close'] < fl else 1
        if d[i] > 0:
            up[i] = fl
        else:
            dn[i] = fu
    return up, dn, d


def ref_rsi(closes, n):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gain = loss = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        if ch >= 0:
            gain += ch
        else:
            loss -= ch
    gain /= n
    loss /= n
    out[n] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        gain = (gain * (n - 1) + (ch if ch > 0 else 0)) / n
        loss = (loss * (n - 1) + (-ch if ch < 0 else 0)) / n
        out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def ref_stochrsi(closes, rsi_n=14, stoch_n=14, k_n=3, d_n=3):
    r = ref_rsi(closes, rsi_n)
    raw = [None] * len(closes)
    for i in range(stoch_n - 1, len(closes)):
        win = r[i - stoch_n + 1:i + 1]
        if any(x is None for x in win) or r[i] is None:
            continue
        hi, lo = max(win), min(win)
        raw[i] = 0.0 if hi == lo else (r[i] - lo) / (hi - lo) * 100.0

    def sma(vals, n):
        out = [None] * len(vals)
        for i in range(n - 1, len(vals)):
            win = vals[i - n + 1:i + 1]
            if any(x is None for x in win):
                continue
            out[i] = sum(win) / n
        return out
    k = sma(raw, k_n)
    return raw, k, sma(k, d_n)


def ref_obv(cs):
    out = [None] * len(cs)
    if not cs:
        return out
    v = 0.0
    out[0] = 0.0
    for i in range(1, len(cs)):
        vol = cs[i]['volume'] if cs[i]['volume'] > 0 else 0.0
        if cs[i]['close'] > cs[i - 1]['close']:
            v += vol
        elif cs[i]['close'] < cs[i - 1]['close']:
            v -= vol
        out[i] = v
    return out


CALC_FNS = ('vwapCalc', 'trArr', 'wilderArr', 'atrCalc', 'supertrendCalc',
            'smaSkipNull', 'stochRsiCalc', 'obvCalc', 'rsiArr', 'smaArr', 'emaArr')


def make_ctx():
    html = read(INDEX)
    ctx = quickjs.Context()
    for fn in CALC_FNS:
        ctx.eval(body(html, fn))
    return ctx


def js_json(ctx, expr):
    return json.loads(ctx.eval('JSON.stringify(' + expr + ')'))


def close_enough(a, b, tol=1e-7):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


class CalcAccuracyTest(unittest.TestCase):
    """실제 index.html 계산 함수(quickjs) vs Python 참조 구현."""

    @classmethod
    def setUpClass(cls):
        if quickjs is None:                              # pragma: no cover
            raise unittest.SkipTest('quickjs 없음')
        cls.ctx = make_ctx()
        cls.cs = candles()
        cls.ctx.eval('var CS = ' + json.dumps(cls.cs) + ';')

    def assertArr(self, got, ref, tol=1e-7):
        self.assertEqual(len(got), len(ref))
        for i, (g, r) in enumerate(zip(got, ref)):
            if not close_enough(g, r, tol):
                self.fail('index %d: js=%r != ref=%r' % (i, g, r))

    def test_vwap_resets_each_utc_day(self):
        got = js_json(self.ctx, 'vwapCalc(CS, true)')
        self.assertArr(got, ref_vwap(self.cs, True))
        # UTC 일자가 바뀌는 봉에서 그날의 첫 봉 값은 그 봉의 HLC3 그대로(누적 초기화)
        days = [b['time'] // 86400 for b in self.cs]
        boundary = next(i for i in range(1, len(days)) if days[i] != days[i - 1])
        b = self.cs[boundary]
        self.assertAlmostEqual(got[boundary], (b['high'] + b['low'] + b['close']) / 3.0, places=6)

    def test_vwap_without_daily_reset(self):
        got = js_json(self.ctx, 'vwapCalc(CS, false)')
        self.assertArr(got, ref_vwap(self.cs, False))

    def test_atr_wilder_14(self):
        got = js_json(self.ctx, 'atrCalc(CS, 14)')
        ref = ref_wilder(ref_tr(self.cs), 14)
        self.assertArr(got, ref)
        self.assertIsNone(got[12])
        self.assertIsNotNone(got[13])
        # Wilder 첫 값 = True Range 14개 단순평균
        tr = ref_tr(self.cs)
        self.assertAlmostEqual(got[13], sum(tr[:14]) / 14, places=9)
        # 다음 값 = (이전 ATR×13 + TR)/14
        self.assertAlmostEqual(got[14], (got[13] * 13 + tr[14]) / 14, places=9)

    def test_supertrend_up_down(self):
        got = js_json(self.ctx, 'supertrendCalc(CS, 10, 3)')
        up, dn, d = ref_supertrend(self.cs, 10, 3)
        self.assertArr(got['up'], up)
        self.assertArr(got['dn'], dn)
        self.assertEqual(got['dir'], d)
        # 상승 추세 봉은 아래 밴드(up), 하락 추세 봉은 위 밴드(dn)만 값이 있다
        for i in range(len(self.cs)):
            if d[i] > 0:
                self.assertIsNone(got['dn'][i])
                self.assertIsNotNone(got['up'][i])
            elif d[i] < 0:
                self.assertIsNone(got['up'][i])
                self.assertIsNotNone(got['dn'][i])
        # 추세 전환이 한 번 이상은 있어야 한다(300봉 변동성 데이터)
        self.assertTrue(any(d[i] != d[i - 1] for i in range(1, len(d)) if d[i] and d[i - 1]))

    def test_stoch_rsi_k_d(self):
        got = js_json(self.ctx, 'stochRsiCalc(CS.map(function(b){return b.close;}), 14, 14, 3, 3)')
        raw, k, d = ref_stochrsi([b['close'] for b in self.cs], 14, 14, 3, 3)
        self.assertArr(got['raw'], raw)
        self.assertArr(got['k'], k)
        self.assertArr(got['d'], d)
        # 첫 유효 위치 — RSI 14(인덱스 14부터) → Stoch 14 → SMA 3 → SMA 3
        self.assertIsNone(got['k'][28])
        self.assertIsNotNone(got['k'][29])
        self.assertIsNone(got['d'][30])
        self.assertIsNotNone(got['d'][31])
        for v in got['k']:
            if v is not None:
                self.assertGreaterEqual(v, -1e-9)
                self.assertLessEqual(v, 100 + 1e-9)
        for v in got['d']:
            if v is not None:
                self.assertGreaterEqual(v, -1e-9)
                self.assertLessEqual(v, 100 + 1e-9)

    def test_obv(self):
        got = js_json(self.ctx, 'obvCalc(CS)')
        self.assertArr(got, ref_obv(self.cs))
        # 오르면 +거래량, 내리면 -거래량, 같으면 그대로
        i = next(i for i in range(1, len(self.cs)) if self.cs[i]['close'] > self.cs[i - 1]['close'])
        self.assertAlmostEqual(got[i] - got[i - 1], self.cs[i]['volume'], places=9)

    def test_edge_cases(self):
        # 빈 배열 · 짧은 배열 — 오류 없이 null/빈 배열
        self.assertEqual(js_json(self.ctx, 'vwapCalc([], true)'), [])
        self.assertEqual(js_json(self.ctx, 'obvCalc([])'), [])
        self.assertEqual(js_json(self.ctx, 'atrCalc(CS.slice(0, 5), 14)'), [None] * 5)
        self.assertEqual(js_json(self.ctx, 'supertrendCalc(CS.slice(0, 5), 10, 3).dir'), [0] * 5)
        # 거래량 0 → VWAP 은 값이 없다(null)
        self.assertEqual(js_json(self.ctx, 'vwapCalc(CS.slice(0, 3).map(function(b){return {time:b.time,high:b.high,low:b.low,close:b.close,volume:0};}), true)'), [None, None, None])
        # 가격이 평평하면(최고=최저) Stoch RSI raw 는 0 (0 나눗셈 없음)
        flat = [{'time': 1700000000 + i * 3600, 'open': 100, 'high': 100, 'low': 100, 'close': 100, 'volume': 1} for i in range(60)]
        self.ctx.eval('var FLAT = ' + json.dumps(flat) + ';')
        raw = js_json(self.ctx, 'stochRsiCalc(FLAT.map(function(b){return b.close;}), 14, 14, 3, 3).raw')
        self.assertTrue(all(v == 0 for v in raw if v is not None))
        # OBV — 종가가 같은 봉은 거래량을 더하지도 빼지도 않는다
        eq = [{'time': 1700000000 + i * 3600, 'open': 1, 'high': 1, 'low': 1, 'close': 1, 'volume': 5} for i in range(3)]
        self.assertEqual(js_json(self.ctx, 'obvCalc(%s)' % json.dumps(eq)), [0, 0, 0])

    def test_supertrend_flips_on_cross(self):
        # 단순 합성 데이터: 꾸준히 오르다가 크게 빠지면 하락 추세로 바뀐다
        cs = []
        px = 100.0
        for i in range(60):
            p = px + i * 1.0 if i < 40 else px + 40 - (i - 39) * 4.0
            cs.append({'time': 1700000000 + i * 3600, 'open': p - 0.3, 'high': p + 0.5, 'low': p - 0.5, 'close': p, 'volume': 10})
        self.ctx.eval('var SYN = ' + json.dumps(cs) + ';')
        got = js_json(self.ctx, 'supertrendCalc(SYN, 10, 3)')
        d = got['dir']
        self.assertEqual(d[39], 1)                     # 상승 구간은 상승 추세
        self.assertEqual(d[-1], -1)                    # 급락 뒤에는 하락 추세


class DefinitionAndWiringTest(unittest.TestCase):
    """마크업·설정·배선(문자열)."""

    def setUp(self):
        self.html = read(INDEX)

    def test_defaults_and_names(self):
        d = body(self.html, 'indDefault')
        self.assertIn("if (type === 'vwap') return { type: 'vwap', on: true, width: 2, resetDay: true };", d)
        self.assertIn("if (type === 'supertrend') return { type: 'supertrend', on: true, period: 10, mult: 3 };", d)
        self.assertIn("if (type === 'stochrsi') return { type: 'stochrsi', on: true, rsi: 14, stoch: 14, k: 3, d: 3, upper: 80, lower: 20 };", d)
        self.assertIn("if (type === 'atr') return { type: 'atr', on: true, period: 14 };", d)
        self.assertIn("if (type === 'obv') return { type: 'obv', on: true };", d)
        nm = body(self.html, 'indName')
        for bits in ("'VWAP'", "'Supertrend ' + (c.period || 10)", "'Stoch RSI '", "'ATR ' + (c.period || 14)", "'OBV'"):
            self.assertIn(bits, nm)
        col = body(self.html, 'indColor')
        for bits in ("c.type === 'vwap'", "c.type === 'supertrend'", "c.type === 'stochrsi'", "c.type === 'atr'", "c.type === 'obv'"):
            self.assertIn(bits, col)

    def test_parameter_defs_all_five_languages(self):
        p = body(self.html, 'paramDefs')
        for bits in ("c.type === 'vwap'", "c.type === 'supertrend'", "c.type === 'stochrsi'", "c.type === 'atr'",
                     "['width'", "['period'", "['mult'", "['rsi'", "['stoch'", "['k'", "['d'"):
            self.assertIn(bits, p)
        # 5개 언어 라벨
        for bits in ("'두께', 'Width', '太さ', '粗細', 'Grosor'",
                     "'기간', 'Period', '期間', '週期', 'Periodo'",
                     "'배수', 'Mult', '倍率', '倍數', 'Multiplicador'",
                     "'스토캐스틱', 'Stoch Length', 'ストキャス期間', '隨機週期', 'Periodo estocástico'",
                     "'%K 스무딩', '%K Smooth', '%K平滑', '%K 平滑', 'Suavizado %K'"):
            self.assertIn(bits, p)

    def test_panels_five_kinds_and_dynamic_dom(self):
        # 공통 목록 — 패널 5종(RSI·MACD 는 HTML, Stoch RSI·ATR·OBV 는 JS 가 붙임)
        self.assertIn("var SUB_KINDS = ['rsi', 'macd', 'stoch', 'atr', 'obv'];", self.html)
        self.assertIn("var SUB_TYPE = { rsi: 'rsi', macd: 'macd', stoch: 'stochrsi', atr: 'atr', obv: 'obv' };", self.html)
        self.assertIn("var SUB_NEW = ['stoch', 'atr', 'obv'];", self.html)
        sb = body(self.html, 'subDomBuild')
        # 분할선(role=separator)은 기존 HTML 의 8개를 늘리지 않고 JS 로 속성만 붙인다
        self.assertIn("pz.setAttribute('role', 'separator')", sb)
        self.assertNotIn('role="separator"', sb)
        self.assertIn("wrap.setAttribute('data-sub', kind)", sb)
        self.assertIn("head.setAttribute('data-phead', SUB_TYPE[kind])", sb)
        self.assertIn("slot.appendChild(pz); slot.appendChild(wrap);", sb)
        # 기존 HTML 의 정적 분할선은 8개 그대로
        self.assertEqual(self.html.count('role="separator"'), 8)
        # CSS 기본 높이
        self.assertIn('#stochWrap,#stochWrap2,#stochWrap3,#stochWrap4{height:124px;}', self.html)
        self.assertIn('#atrWrap,#atrWrap2,#atrWrap3,#atrWrap4{height:112px;}', self.html)
        self.assertIn('#obvWrap,#obvWrap2,#obvWrap3,#obvWrap4{height:112px;}', self.html)
        # 부팅 때 DOM 을 먼저 붙인 뒤 높이·분할선을 잡는다
        boot = body(self.html, 'boot')
        self.assertIn('subDomBuild();', boot)
        self.assertLess(boot.index('subDomBuild();'), boot.index('pzLoad()'))
        # 새 분할선도 드래그로 높이 조절
        self.assertIn("pzBind((pi === 0 ? el : paneUI(pi))['pz' + Cap], kind)", boot)

    def test_apply_indicators_branches(self):
        a = body(self.html, 'applyIndicators')
        for t in ('vwap', 'supertrend', 'stochrsi', 'atr', 'obv'):
            self.assertIn("cfg.type === '%s'" % t, a)
        # VWAP — 본판 위 선, 두께 설정 반영, 리셋 옵션
        self.assertIn('var vwW = clamp(Math.round(Number(cfg.width) || 2), 1, 4);', a)
        self.assertIn('vwapCalc(S.candles, cfg.resetDay !== false)', a)
        self.assertIn('addLine(charts.price', a)
        # Supertrend — 테마 상승/하락색 두 선
        self.assertIn('supertrendCalc(S.candles, stP, stM)', a)
        self.assertIn('color: UP, lineWidth: 1.7', a)
        self.assertIn('color: DN, lineWidth: 1.7', a)
        # Stoch RSI — 하단 stoch 패널, 0~100 고정, 80/50/20 점선, 20~80 밴드
        self.assertIn('stochRsiCalc(closes, srR, srS, srK, srD)', a)
        self.assertIn('charts.stoch', a)
        self.assertIn('priceRange: { minValue: 0, maxValue: 100 }', a)
        st = a[a.index("cfg.type === 'stochrsi'"):a.index("cfg.type === 'atr'")]
        self.assertEqual(st.count('createPriceLine('), 3)
        self.assertIn('price: srUp', st)
        self.assertIn('price: 50', st)
        self.assertIn('price: srLo', st)
        self.assertIn('rsiBandSeries(charts.stoch, srUp, srLo)', st)
        self.assertIn('paneData.stoch = true', st)
        # ATR · OBV — 각자 하단 패널
        self.assertIn('atrCalc(S.candles, atrP)', a)
        self.assertIn('obvCalc(S.candles)', a)
        self.assertIn('paneData.atr = true', a)
        self.assertIn('paneData.obv = true', a)
        self.assertIn('charts.atr', a)
        self.assertIn('charts.obv', a)

    def test_charts_and_panes_generalized(self):
        self.assertIn('var charts = { price: null, rsi: null, macd: null, stoch: null, atr: null, obv: null };', self.html)
        self.assertIn('var paneData = { price: false, rsi: false, macd: false, stoch: false, atr: false, obv: false };', self.html)
        pc = body(self.html, 'paneCharts')
        self.assertIn('charts.stoch, charts.atr, charts.obv', pc)
        self.assertIn('p.stochChart, p.atrChart, p.obvChart', pc)
        pr = body(self.html, 'paneRecord')
        for k in ('stochChart:', 'atrChart:', 'obvChart:'):
            self.assertIn(k, pr)
        self.assertIn('stoch: false, atr: false, obv: false', pr)
        ms = body(self.html, 'paneMakeSubs')
        self.assertIn('SUB_NEW.forEach', ms)
        self.assertIn('bindCoreChart(ch)', ms)
        pd = body(self.html, 'paneDrawInds')
        for k in ('charts.stoch = p.stochChart', 'charts.atr = p.atrChart', 'charts.obv = p.obvChart'):
            self.assertIn(k, pd)
        pa = body(self.html, 'paneActivate')
        for k in ('charts.stoch = to.stochChart', 'charts.atr = to.atrChart', 'charts.obv = to.obvChart'):
            self.assertIn(k, pa)
        self.assertIn('p0.stochChart = charts.stoch;', body(self.html, 'splitInit'))
        bc = body(self.html, 'bindCoreChart')
        self.assertIn("['price', 'rsi', 'macd'].concat(SUB_NEW)", bc)
        self.assertIn('paneCharts(p)', body(self.html, 'paneOfAnyChart'))

    def test_heads_values_and_legend(self):
        lr = body(self.html, 'legendRender')
        self.assertIn('SUB_TYPES.indexOf(c.type) < 0', lr)
        self.assertIn("var SUB_TYPES = ['rsi', 'macd', 'stochrsi', 'atr', 'obv'];", self.html)
        pv = body(self.html, 'paneValueText')
        for k in ("c.type === 'stochrsi'", "c.type === 'atr'", "c.type === 'obv'"):
            self.assertIn(k, pv)
        pv2 = body(self.html, 'paneValueText2')
        self.assertIn("c.type === 'stochrsi'", pv2)
        self.assertIn('k.d ? k.d[i]', pv2)
        sh = body(self.html, 'syncPaneHeads')
        self.assertIn('SUB_NEW.forEach', sh)
        self.assertIn("el[kind + 'Head']", sh)
        sv = body(self.html, 'syncPaneValues')
        self.assertIn('SUB_NEW.forEach', sv)      # 십자선 추적 — 머리의 %K/%D·ATR·OBV 값이 따라간다
        up = body(self.html, 'updatePaneHeadFor')
        self.assertIn('SUB_NEW.forEach', up)
        self.assertIn('paneValueText(c, i, calc)', up)
        iv = body(self.html, 'indValueText')
        for k in ("c.type === 'vwap'", "c.type === 'supertrend'", "c.type === 'stochrsi'", "c.type === 'atr'", "c.type === 'obv'"):
            self.assertIn(k, iv)
        self.assertIn("(k.dir && k.dir[i] > 0) ? '▲ ' : '▼ '", iv)
        # 선택 마커 표시판도 새 패널을 돈다
        dm = body(self.html, 'drawIndMarks')
        self.assertIn('SUB_KINDS.length', dm)
        self.assertIn("el['ov' + Cap]", dm)
        ia = body(self.html, 'indValueArr')
        self.assertIn("c.type === 'supertrend'", ia)

    def test_resize_fit_and_toggle(self):
        for fn in ('subPanesFit', 'subUiOf', 'pzStyleSubChart', 'subDomBuild'):
            self.assertIn('function %s(' % fn, self.html)
        pa = body(self.html, 'pzApply')
        self.assertIn('subPanesFit();', pa)
        self.assertIn("SUB_NEW.forEach", pa)
        self.assertIn('if (el.rsiWrap) el.rsiWrap.style.height = PZH.rsi', pa)   # 기존 줄 보존
        self.assertIn('PZH = { rsi: 124, macd: 128, stoch: 124, atr: 112, obv: 112 }', self.html)
        fit = body(self.html, 'subPanesFit')
        self.assertIn('PZ_MIN_PRICE', fit)
        self.assertIn('Math.max(36, Math.round(o.want * k2))', fit)
        self.assertIn('subPanesFit();', body(self.html, 'layoutPanes'))
        # 숨김(eye) → empty 30px → 다시 보이기 · 설정/삭제는 기존 경로 그대로
        lp = body(self.html, 'layoutPanesFor')
        self.assertIn('SUB_KINDS.forEach', lp)
        self.assertIn("wrap.classList.toggle('empty', has && !on);", lp)
        self.assertIn('idx === lastLive', lp)
        # 높이 저장(cc2:paneH)도 5종 모두
        self.assertIn('SUB_KINDS.forEach(function (k) { o[k] = Math.round(PZH[k]); });', body(self.html, 'pzSave'))
        self.assertIn('SUB_KINDS.forEach', body(self.html, 'pzLoad'))

    def test_settings_sheet_and_picker(self):
        rf = body(self.html, 'renderFx')
        # VWAP 리셋 체크박스(기본 켜짐) + 색 입력에서 Supertrend 제외
        self.assertIn('data-rst=', rf)
        self.assertIn("c.resetDay === false ? '' : ' checked'", rf)
        self.assertIn('UTC 일자마다 리셋', rf)
        self.assertIn('Reset each UTC day', rf)
        self.assertIn('UTC日ごとにリセット', rf)
        self.assertIn('每日 UTC 重置', rf)
        self.assertIn('Reiniciar cada día UTC', rf)
        self.assertIn("c.type !== 'vol' && c.type !== 'supertrend'", rf)
        # 목록 분류(본판 / 하단 패널)
        self.assertIn('본판 지표', rf)
        self.assertIn('하단 패널', rf)
        self.assertIn("html += '<div class=\"igrp\">'", rf)
        self.assertIn('.igrp{', self.html)
        # 체크박스 변경 처리 — 기존 div 토글 바로 뒤, data-id 처리 앞
        handlers = self.html[self.html.index("el.fxList.addEventListener('change'"):]
        seg = handlers[:handlers.index("var pid = t.getAttribute('data-id');")]
        self.assertIn("t.getAttribute('data-rst')", seg)
        self.assertIn('cr.resetDay = !!t.checked;', seg)
        # 추가 피커에 5종 + 두 분류
        g = self.html[self.html.index("el.fxAdd.addEventListener('click'"):]
        for bits in ("['vwap', 'VWAP'", "['supertrend', 'Supertrend'", "['stochrsi', 'Stoch RSI'",
                     "['atr', 'ATR'", "['obv', 'OBV'", '본판 오버레이', '하단 패널', 'fxgrp'):
            self.assertIn(bits, g)
        # Supertrend 는 테마 상승색 견본
        self.assertIn("if (type === 'supertrend') col = UP;", body(self.html, 'addInd'))

    def test_five_languages(self):
        h = self.html
        # 추가 피커 설명 — 한국어·영어·일본어·번체·스페인어
        for bits in ("'거래량 가중 평균가', 'Volume weighted average price', '出来高加重平均価格', '成交量加權均價', 'Precio medio ponderado por volumen'",
                     "'ATR 추세 전환선', 'ATR trend reversal line', 'ATRトレンド転換線', 'ATR 趨勢轉向線', 'Línea de tendencia ATR'",
                     "'스토캐스틱 RSI 오실레이터', 'Stochastic RSI oscillator', 'ストキャスティックRSI', '隨機 RSI 震盪指標', 'Oscilador RSI estocástico'",
                     "'평균 진폭 · 변동성', 'Average true range', '平均真の値幅・変動性', '平均真實波幅', 'Rango verdadero promedio'",
                     "'거래량 누적 지표', 'On-balance volume', '出来高累積指標', '能量潮累計', 'Volumen acumulado'"):
            self.assertIn(bits, h)
        # 목록 분류 머리글 5개 언어
        for bits in ("'본판 지표', 'Price chart', 'メイン指標', '主圖指標', 'En el precio'",
                     "'하단 패널', 'Lower panels', '下部パネル', '下方面板', 'Paneles inferiores'"):
            self.assertIn(bits, h)
        # 머리 이름(지표 이름)은 라틴 문자 그대로 — 5개 언어 공통 표기
        for nm in ('VWAP', 'Supertrend', 'Stoch RSI', 'ATR', 'OBV'):
            self.assertIn(nm, h)


class StorageCompatTest(unittest.TestCase):
    """기존 cc2:in:<봉> 저장 포맷 하위 호환."""

    def test_old_saved_indicators_still_load(self):
        if quickjs is None:                              # pragma: no cover
            self.skipTest('quickjs 없음')
        html = read(INDEX)
        ctx = quickjs.Context()
        extra = ('function indColor(c){return c.color || "#2962ff";}'
                 'function LSset(){} function LSget(){return null;}'
                 'var UP = "#26a69a";')
        ctx.eval(body(html, 'indDefault') + '\n' + body(html, 'indsParse') + '\n' + extra)
        old = [{'type': 'ema', 'on': True, 'length': 20, 'color': '#2962ff', 'id': 'ema20'},
               {'type': 'rsi', 'on': False, 'length': 14, 'upper': 70, 'lower': 30, 'id': 'rsi1'},
               {'type': 'macd', 'on': True, 'fast': 12, 'slow': 26, 'signal': 9, 'id': 'macd1'},
               {'type': 'ichi', 'on': True, 'id': 'ichi1'}]
        ctx.eval('var OLD = ' + json.dumps(old) + ';')
        got = js_json(ctx, 'indsParse(OLD)')
        self.assertEqual(len(got), 4)
        self.assertEqual(got[0]['length'], 20)
        self.assertFalse(got[1]['on'])                   # 숨김 상태 유지
        self.assertEqual(got[2]['signal'], 9)
        self.assertTrue(got[3]['div'])                   # 예전 저장값에 없던 새 기본값은 채워진다

    def test_new_saved_indicators_round_trip(self):
        if quickjs is None:                              # pragma: no cover
            self.skipTest('quickjs 없음')
        html = read(INDEX)
        ctx = quickjs.Context()
        extra = ('function indColor(c){return c.color || "#2962ff";}'
                 'function LSset(){} function LSget(){return null;}'
                 'var UP = "#26a69a";')
        ctx.eval(body(html, 'indDefault') + '\n' + body(html, 'indsParse') + '\n' + extra)
        new = [{'type': 'vwap', 'on': True, 'width': 3, 'resetDay': False, 'color': '#00bcd4', 'id': 'v1'},
               {'type': 'supertrend', 'on': True, 'period': 10, 'mult': 2.5, 'id': 'st1'},
               {'type': 'stochrsi', 'on': True, 'rsi': 7, 'stoch': 14, 'k': 3, 'd': 3, 'upper': 80, 'lower': 20, 'id': 'sr1'},
               {'type': 'atr', 'on': True, 'period': 21, 'id': 'at1'},
               {'type': 'obv', 'on': True, 'id': 'ob1'},
               {'type': 'vwap', 'on': True, 'id': 'v2'}]
        ctx.eval('var NEW = ' + json.dumps(new) + ';')
        got = js_json(ctx, 'indsParse(NEW)')
        self.assertEqual(got[0]['width'], 3)
        self.assertIs(got[0]['resetDay'], False)
        self.assertEqual(got[1]['mult'], 2.5)
        self.assertEqual(got[2]['rsi'], 7)
        self.assertEqual(got[3]['period'], 21)
        self.assertTrue(got[4]['on'])
        # 기본값이 빠진 새 저장값도 기본값으로 채워진다
        self.assertEqual(got[5]['width'], 2)
        self.assertIs(got[5]['resetDay'], True)
        # 공통 기본값(이름 있는 id)은 유지
        self.assertEqual(got[2]['id'], 'sr1')

    def test_ind_default_does_not_break_existing_types(self):
        html = read(INDEX)
        d = body(html, 'indDefault')
        for bits in ("if (type === 'sma') return { type: 'sma', on: true, length: 20 };",
                     "if (type === 'ema') return { type: 'ema', on: true, length: 20 };",
                     "if (type === 'bb') return { type: 'bb', on: true, length: 20, mult: 2 };",
                     "if (type === 'rsi') return { type: 'rsi', on: true, length: 14, upper: 70, lower: 30, ma: 14 };",
                     "if (type === 'macd') return { type: 'macd', on: true, fast: 12, slow: 26, signal: 9 };",
                     "return { type: 'vol', on: true };"):
            self.assertIn(bits, d)


class DocsAndSyncTest(unittest.TestCase):
    def test_readme_lists_twelve_indicators(self):
        r = read(README)
        self.assertIn('Unlimited indicators (12 built-in)', r)
        for nm in ('VWAP', 'Supertrend', 'Stoch RSI', 'ATR', 'OBV'):
            self.assertIn(nm, r)
        self.assertIn('**12종**', r)
        self.assertIn('tests/test_indicators_5pack.py', r)

    def test_vs_tradingview_matches_twelve(self):
        v = read(VS)
        self.assertIn('12 families: SMA, EMA, Bollinger Bands, Volume, VWAP, Supertrend, RSI, MACD, Stoch RSI, ATR, OBV, Ichimoku Cloud', v)
        self.assertIn('ChartPing has 12 built-in indicator families', v)
        self.assertNotIn('7 built-in indicator families', v)
        self.assertNotIn('7 families:', v)

    def test_llms_txt_lists_new_indicators(self):
        l = read(LLMS)
        self.assertIn('12 built-in', l)
        for nm in ('VWAP', 'Supertrend', 'Stoch RSI', 'ATR', 'OBV'):
            self.assertIn(nm, l)

    def test_web_chart_synced(self):
        if not os.path.isdir(WEB):                       # pragma: no cover
            self.skipTest('web-chart 복사본 없음')
        for rel in ('index.html', 'vs-tradingview.html', 'llms.txt', 'README.md'):
            self.assertEqual(read(os.path.join(WEB, rel)), read(os.path.join(HERE, '..', rel)),
                             'web-chart/%s 이 원본과 다릅니다' % rel)


if __name__ == '__main__':
    unittest.main()
