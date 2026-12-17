"""일목균형표 구름대 반전 시그널(캔들 vs 미래 구름대 엇갈림) 검증.

2026-12-17 사용자 요청
  일목균형표(`ichi`)에서 미래 구름대(선행스팬 A·B, shift 봉 앞)가 양운↔음운으로 뒤집히는데
  지금 캔들은 그 반대편(구름대 아래/기준선 아래, 구름대 위/기준선 위)에 있는 자리를
  '☁️ 방향 엇갈림'으로 표시한다 — 캔들 아래 초록 ▲ / 위 빨강 ▼.
  지표 설정의 토글(기본 켜짐)로 끄고 켜며, 4개 언어(KR/EN/JA/TW)로 보이고,
  일목균형표를 끄거나 종목을 바꾸면 깨끗이 지워진다.

index.html 의 실제 함수를 quickjs 로 실행해 계산 결과를 보고, 나머지는 마크업·배선을 문자열로 확인한다
(네트워크는 부르지 않는다).
"""
import json
import os
import unittest

try:
    import quickjs
except Exception:                                    # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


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


HTML = read(INDEX)


def evaluate(fn_names, js, extra=''):
    """index.html 의 함수(들)를 quickjs 위에 올리고 js 를 실행해 JSON 으로 돌려받는다."""
    if quickjs is None:                              # pragma: no cover
        raise unittest.SkipTest('quickjs 가 없어 계산 검증을 건너뜁니다')
    ctx = quickjs.Context()
    ctx.eval('\n'.join(body(HTML, n) for n in fn_names) + '\n' + extra)
    return json.loads(ctx.eval("JSON.stringify((function(){" + js + "})())"))


def candles(closes, t0=1700000000, sec=3600):
    return [{'time': t0 + i * sec, 'open': c, 'high': c * 1.004, 'low': c * 0.996,
             'close': c, 'volume': 10.0} for i, c in enumerate(closes)]


def signals(cs, ic, sh):
    return evaluate(['ichiDivSignals'], 'return ichiDivSignals(%s, %s, %s);'
                    % (json.dumps(cs), json.dumps(ic), sh))


# shift=2 로 손으로 만든 구름대 — i=2 에서 미래 구름대가 음운(5·9)→양운(12·8)으로 뒤집힌다.
BULL_IC = {
    'spanA': [None, None, 30.0, 5.0, 12.0, None, None, None, None, None],
    'spanB': [None, None, 32.0, 9.0, 8.0, None, None, None, None, None],
    'kijun': [None, None, 25.0, 25.0, 25.0, None, None, None, None, None],
}
BEAR_IC = {
    'spanA': [None, None, 20.0, 12.0, 5.0, None, None, None, None, None],
    'spanB': [None, None, 18.0, 8.0, 9.0, None, None, None, None, None],
    'kijun': [None, None, 30.0, 30.0, 30.0, None, None, None, None, None],
}


class IchiDivSignalsTest(unittest.TestCase):
    """계산 — 캔들 위치와 미래 구름대 방향이 엇갈리는 봉만 잡는다."""

    def test_bull_when_price_below_cloud(self):
        cs = candles([50, 50, 20, 50, 50, 50])
        out = signals(cs, BULL_IC, 2)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['i'], 2)
        self.assertTrue(out[0]['bull'])
        self.assertEqual(out[0]['time'], cs[2]['time'])

    def test_bear_when_price_above_cloud(self):
        cs = candles([50, 50, 90, 50, 50, 50])
        out = signals(cs, BEAR_IC, 2)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['i'], 2)
        self.assertFalse(out[0]['bull'])

    def test_no_signal_when_price_inside_cloud_and_above_kijun(self):
        # 구름대 하단 30 보다 위(31)이고 기준선 25 보다도 위 — 캔들이 이미 반전 쪽에 서 있다.
        cs = candles([50, 50, 31, 50, 50, 50])
        self.assertEqual(signals(cs, BULL_IC, 2), [])

    def test_bull_below_kijun_while_inside_cloud(self):
        # 구름대 안(31)이지만 기준선(35) 아래 — '기준선 아래' 조건으로 잡힌다.
        ic = dict(BULL_IC)
        ic['kijun'] = [None, None, 35.0, 35.0, 35.0, None, None, None, None, None]
        cs = candles([50, 50, 31, 50, 50, 50])
        out = signals(cs, ic, 2)
        self.assertEqual([o['i'] for o in out], [2])

    def test_kijun_fallback_when_cloud_missing(self):
        # 아직 구름대가 없는 구간(캔들 26봉 이전)은 기준선과 견준다 — 미래 구름대는 있고 지금 자리만 없다.
        ic = {'spanA': [None, None, None, 5.0, 12.0, None, None, None, None, None],
              'spanB': [None, None, None, 9.0, 8.0, None, None, None, None, None],
              'kijun': [None, None, 35.0, 35.0, 35.0, None, None, None, None, None]}
        cs = candles([50, 50, 30, 50, 50, 50])
        out = signals(cs, ic, 2)
        self.assertEqual([(o['i'], o['bull']) for o in out], [(2, True)])

    def test_needs_fresh_flip_not_standing_colour(self):
        # 파란 구름대가 이어지는 동안(직전 봉과 같은 색)은 아무리 캔들이 아래에 있어도 신호가 아니다.
        ic = {'spanA': [None, None, 30.0, 12.0, 12.0, 12.0, 12.0, 12.0, 12.0, 12.0],
              'spanB': [None, None, 32.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0],
              'kijun': [None, None, 25.0, 25.0, 25.0, 25.0, 25.0, 25.0, 25.0, 25.0]}
        cs = candles([10, 10, 10, 10, 10, 10])
        self.assertEqual(signals(cs, ic, 2), [])

    def test_flat_cloud_is_not_a_flip(self):
        # A == B 인 한 봉(음운으로 친다) — 색이 갈리지 않으면 신호 없음.
        ic = {'spanA': [None, None, 30.0, 8.0, 8.0, None, None, None, None, None],
              'spanB': [None, None, 32.0, 8.0, 8.0, None, None, None, None, None],
              'kijun': [None, None, 25.0, 25.0, 25.0, None, None, None, None, None]}
        cs = candles([10, 10, 10, 10, 10, 10])
        self.assertEqual(signals(cs, ic, 2), [])

    def test_bad_shift_or_empty_input(self):
        cs = candles([10, 10, 10, 10, 10, 10])
        self.assertEqual(signals(cs, BULL_IC, 0), [])
        self.assertEqual(signals(cs, BULL_IC, -3), [])
        self.assertEqual(evaluate(['ichiDivSignals'], 'return ichiDivSignals([], %s, 26);'
                                  % json.dumps(BULL_IC)), [])
        self.assertEqual(evaluate(['ichiDivSignals'], 'return ichiDivSignals(%s, null, 26);'
                                  % json.dumps(cs)), [])

    def test_end_to_end_with_real_ichi_calc(self):
        """실제 봉(OKX SOL-USDT 4시간 300봉, 2026-12-17 10시 기준)에서 양·음운 반전을 모두 잡는다."""
        rows = json.load(open(os.path.join(HERE, 'fixtures', 'ichi_sol_usdt_4h.json'), encoding='utf-8'))
        cs = [{'time': t, 'open': o, 'high': h, 'low': l, 'close': c} for t, o, h, l, c in rows]
        out = evaluate(['ichiMid', 'ichiCalc', 'ichiDivSignals'],
                       'var c=%s;var ic=ichiCalc(c,9,26,52,26);return ichiDivSignals(c,ic,26);' % json.dumps(cs))
        self.assertTrue(any(o['bull'] for o in out), '실제 봉에서 강세 반전이 있어야 한다')
        self.assertTrue(any(not o['bull'] for o in out), '실제 봉에서 약세 반전이 있어야 한다')
        times = [o['time'] for o in out]
        self.assertEqual(times, sorted(times))
        self.assertEqual(len(times), len(set(times)))
        # 잡힌 봉은 정말 구름대 아래이거나 기준선 아래여야 한다(규칙대로).
        spans = evaluate(['ichiMid', 'ichiCalc'],
                         'var c=%s;var ic=ichiCalc(c,9,26,52,26);'
                         'return {a:ic.spanA,b:ic.spanB,k:ic.kijun,cl:c.map(function(x){return x.close;})};' % json.dumps(cs))
        for o in out:
            i = o['i']
            a, b, k, cl = spans['a'][i], spans['b'][i], spans['k'][i], spans['cl'][i]
            if o['bull']:
                below = (a is not None and b is not None and cl <= min(a, b)) or (k is not None and cl < k)
                self.assertTrue(below, 'i=%d: 강세 신호인데 캔들이 구름대·기준선 위' % i)
            else:
                above = (a is not None and b is not None and cl >= max(a, b)) or (k is not None and cl > k)
                self.assertTrue(above, 'i=%d: 약세 신호인데 캔들이 구름대·기준선 아래' % i)


class IchiMarkerTest(unittest.TestCase):
    """마커 — 기능별로 묶어 관리하고 일목균형표 몫만 지운다."""

    REG = ('var markerSets = new WeakMap();' +
           body(HTML, 'setFeatureMarkers'))

    def test_merge_and_clear_only_own_feature(self):
        if quickjs is None:                          # pragma: no cover
            self.skipTest('quickjs 없음')
        ctx = quickjs.Context()
        ctx.eval(self.REG)
        calls = ctx.eval('var got=[];var s={setMarkers:function(m){got.push(m);}};'
                         'setFeatureMarkers(s,"ichi",[{time:3,text:"a"}]);'
                         'setFeatureMarkers(s,"alert",[{time:1,text:"b"}]);'
                         'setFeatureMarkers(s,"ichi",[]);'
                         'JSON.stringify(got[got.length-1]);')
        self.assertEqual(json.loads(calls), [{'time': 1, 'text': 'b'}])

    def test_markers_sorted_by_time(self):
        if quickjs is None:                          # pragma: no cover
            self.skipTest('quickjs 없음')
        ctx = quickjs.Context()
        ctx.eval(self.REG)
        got = ctx.eval('var got=[];var s={setMarkers:function(m){got.push(m);}};'
                       'setFeatureMarkers(s,"ichi",[{time:9},{time:2},{time:5}]);'
                       'JSON.stringify(got[got.length-1]);')
        self.assertEqual([m['time'] for m in json.loads(got)], [2, 5, 9])

    def test_series_without_setmarkers_is_safe(self):
        if quickjs is None:                          # pragma: no cover
            self.skipTest('quickjs 없음')
        ctx = quickjs.Context()
        ctx.eval(self.REG)
        self.assertEqual(ctx.eval('setFeatureMarkers(null,"ichi",[{time:1}]);setFeatureMarkers({},"ichi",[{time:1}]);1'), 1)


class IchiMarkerWiringTest(unittest.TestCase):
    """배선 — 반전 마커가 캔들 시리즈에 붙고, 끄면 지워지고, 4개 언어로 보인다."""

    def test_apply_indicators_feeds_ichi_marks(self):
        fn = body(HTML, 'applyIndicators')
        self.assertIn('var ichiMarks = [];', fn)
        # 고른 칸은 오버레이 판이 직접 그리고(drawIchiSignals), 나머지 칸만 엔진 마커를 쓴다.
        call = "setFeatureMarkers(candleSeries, 'ichi', ichiMarksOnOverlay(candleSeries) ? [] : ichiMarks);"
        self.assertIn(call, fn)
        self.assertLess(fn.index('var ichiMarks = [];'), fn.index('S.inds.forEach'))
        # 지표를 다 그린 뒤에 건다 — 순서가 뒤집히면 지운 뒤 다시 걸리지 않는다.
        self.assertLess(fn.index('S.inds.forEach'), fn.index(call))

    def test_overlay_pane_skips_engine_marks(self):
        # 고른 칸이면 엔진 마커를 비우고(오버레이가 그림), 다른 칸이면 엔진 마커를 건다.
        fn = body(HTML, 'ichiMarksOnOverlay')
        self.assertIn('activePane()', fn)
        self.assertIn('p.series === series', fn)
        self.assertIn('!ovCtx', fn)                      # 판이 없으면 엔진 마커로 돌아간다
        self.assertIn('drawIchiSignals();', body(HTML, 'draw'))

    def test_marker_shape_and_text(self):
        fn = body(HTML, 'applyIndicators')
        self.assertIn("ichiDivSignals(S.candles, ic, sh)", fn)
        self.assertIn("position: idiv[mj].bull ? 'belowBar' : 'aboveBar'", fn)
        self.assertIn("shape: idiv[mj].bull ? 'arrowUp' : 'arrowDown'", fn)
        self.assertIn("'#26a69a' : '#ef5350'", fn)
        for txt in ('▲ 양운반전', '▲ Cloud Bull', '▲ 陽転乖離', '▲ 轉陽背離',
                    '▼ 음운반전', '▼ Cloud Bear', '▼ 陰転乖離', '▼ 轉陰背離'):
            self.assertIn(txt, fn)

    def test_divergence_off_means_no_markers(self):
        fn = body(HTML, 'applyIndicators')
        self.assertIn("(cfg.div === false) ? [] : ichiDivSignals", fn)

    def test_calc_keeps_signals(self):
        self.assertIn('div: idiv', body(HTML, 'applyIndicators'))


class IchiOverlayMarkerTest(unittest.TestCase):
    """오버레이 마커 — 캔들·구름대 위에 그려지고, 이름표는 칸 안으로 밀리며 겹치지 않는다."""

    def test_drawn_on_overlay_after_clouds(self):
        # 구름대 채우기 위에 그린다(엔진 마커처럼 시리즈 아래로 깔리지 않게).
        fn = body(HTML, 'draw')
        self.assertIn('drawIchiClouds();', fn)
        self.assertIn('drawIchiSignals();', fn)
        self.assertLess(fn.index('drawIchiClouds();'), fn.index('drawIchiSignals();'))
        # 작도·십자선보다는 아래(선을 가리지 않게).
        self.assertLess(fn.index('drawIchiSignals();'), fn.index('drawDraft();'))

    def test_uses_bar_high_low_and_signal_time(self):
        fn = body(HTML, 'drawIchiSignals')
        self.assertIn('S.candles[sg.i]', fn)
        self.assertIn('yOfPrice(sg.bull ? bar.low : bar.high)', fn)
        self.assertIn('xOfTime(sg.time)', fn)
        self.assertIn("if (!c.on || c.type !== 'ichi') continue;", fn)
        self.assertIn('var sigs = k && k.div;', fn)     # div=false/없음이면 아무것도 안 그린다

    def test_both_shapes_and_four_languages(self):
        fn = body(HTML, 'drawIchiSignals')
        self.assertIn("var tipY = up ? y + 7 : y - 7;", fn)
        self.assertIn("var baseY = up ? tipY + 9 : tipY - 9;", fn)
        for txt in ('양운반전', 'Cloud Bull', '陽転乖離', '轉陽背離',
                    '음운반전', 'Cloud Bear', '陰転乖離', '轉陰背離'):
            self.assertIn(txt, fn)
        # 이름표는 판을 깔고 써서 봉·선 위에서도 읽힌다.
        self.assertIn('roundRect(ovCtx, box.x, box.y, bw, bh, 4);', fn)

    def test_label_box_stays_inside_pane(self):
        if quickjs is None:                             # pragma: no cover
            self.skipTest('quickjs 없음')
        ctx = quickjs.Context()
        ctx.eval(body(HTML, 'ichiLabelBox'))
        out = json.loads(ctx.eval('JSON.stringify(['
            'ichiLabelBox(300, 100, true, 60, 15, 800),'
            'ichiLabelBox(5, 100, true, 60, 15, 800),'
            'ichiLabelBox(795, 100, false, 60, 15, 800),'
            'ichiLabelBox(300, 4, false, 60, 15, 800)])'))
        # 강세: 화살표 밑변 아래 / 약세: 위 — 봉 쪽으로 글자가 올라가지 않는다.
        self.assertGreaterEqual(out[0]['y'], 100 + 3)
        self.assertLessEqual(out[2]['y'] + 15, 100 - 3 + 0.001)
        for o in out[:3]:
            self.assertGreaterEqual(o['x'], 2)
            self.assertLessEqual(o['x'] + 60, 800 - 2 + 0.001)
        self.assertGreaterEqual(out[3]['y'], 2)          # 칸 위로 넘치면 안쪽으로 당긴다

    def test_label_clash_keeps_arrow_only(self):
        if quickjs is None:                             # pragma: no cover
            self.skipTest('quickjs 없음')
        ctx = quickjs.Context()
        ctx.eval(body(HTML, 'ichiLabelClash'))
        got = json.loads(ctx.eval('JSON.stringify(['
            'ichiLabelClash(100, 100, 60, 15, []),'
            'ichiLabelClash(102, 120, 60, 15, [{x:100,y:100,w:60,h:15}]),'
            'ichiLabelClash(140, 120, 60, 15, [{x:100,y:100,w:60,h:15}])])'))
        self.assertFalse(got[0])                         # 놓인 이름표가 없으면 그린다
        self.assertTrue(got[1])                          # 겹치면 글자는 건너뛴다
        self.assertFalse(got[2])                         # 아래로 비켜 놓았으면 그린다

    def test_split_pane_falls_back_to_engine_marks(self):
        # 분할 화면에서 안 고른 칸은 판이 없으므로 엔진 마커가 그 칸 몫을 맡는다.
        self.assertIn("setFeatureMarkers(p.series, 'ichi', null);", body(HTML, 'paneClear'))
        self.assertIn('applyIndicators();', body(HTML, 'paneDrawInds'))


class IchiToggleTest(unittest.TestCase):
    """옵션 — 지표 설정 시트의 토글, 기본 켜짐, 저장·복원."""

    def test_default_on(self):
        fn = body(HTML, 'indDefault')
        self.assertIn("senkou: 52, shift: 26, div: true", fn)

    def test_saved_off_survives(self):
        if quickjs is None:                      # pragma: no cover
            self.skipTest('quickjs 없음')
        extra = ('function indColor(c){return c.color || "#2962ff";}'
                 'function LSset(){} function LSget(){return null;}')
        ctx = quickjs.Context()
        ctx.eval(body(HTML, 'indDefault') + '\n' + body(HTML, 'indsParse') + '\n' + extra)
        got = json.loads(ctx.eval('JSON.stringify([indsParse([{type:"ichi",on:true,div:false}])[0],'
                                  'indsParse([{type:"ichi",on:true}])[0],'
                                  'indsParse([{type:"ichi",on:true,div:true}])[0]])'))
        self.assertFalse(got[0]['div'])          # 끈 채로 저장한 설정은 그대로 복원
        self.assertTrue(got[1]['div'])           # 예전 저장값(div 없음)은 기본 켜짐
        self.assertTrue(got[2]['div'])

    def test_div_off_is_not_lost_by_param_edit(self):
        # 숫자 파라미터를 고쳐 다시 저장해도 div=false 가 살아 있어야 한다(saveInds 는 S.inds 를 그대로 쓴다).
        # 2026-12-17 — 지표 설정을 저장할 때 레이아웃 프리셋에도 같이 담는다(presetTouch).
        # 저장하는 값은 예전과 똑같이 S.inds 그대로다.
        self.assertIn('function saveInds() { LSset(IK + S.tf, S.inds); try { presetTouch(); } catch (e) {} }', HTML)
        self.assertIn("cd.div = !!t.checked;", HTML)

    def test_checkbox_in_settings_sheet(self):
        fn = body(HTML, 'renderFx')
        self.assertIn("data-div=", fn)
        self.assertIn("c.div === false ? '' : ' checked'", fn)
        for txt in ('구름대 반전 시그널', 'Cloud reversal signals', '雲の転換シグナル', '雲帶反轉訊號'):
            self.assertIn(txt, fn)

    def test_checkbox_saves_and_redraws(self):
        html_handlers = HTML[HTML.index("el.fxList.addEventListener('change'"):]
        seg = html_handlers[:html_handlers.index("var pid = t.getAttribute('data-id');")]
        self.assertIn("t.getAttribute('data-div')", seg)
        self.assertIn('cd.div = !!t.checked;', seg)
        self.assertIn('saveInds();', seg)
        self.assertIn('applyIndicators();', seg)

    def test_split_panes_use_the_same_rule(self):
        # 칸마다 applyIndicators 를 자기 차트·시리즈로 돌리므로 마커도 칸마다 따로 붙는다.
        fn = body(HTML, 'paneDrawInds')
        self.assertIn('candleSeries = p.series;', fn)
        self.assertIn('applyIndicators();', fn)

    def test_pane_clear_drops_markers(self):
        # 종목을 바꾸거나 칸을 비울 때 이전 종목의 마커가 남지 않는다.
        self.assertIn("setFeatureMarkers(p.series, 'ichi', null);", body(HTML, 'paneClear'))


class IchiWebChartSyncTest(unittest.TestCase):
    def test_web_chart_has_the_feature(self):
        web = read(WEB_INDEX)
        for needle in ('function ichiDivSignals(', 'setFeatureMarkers', 'data-div=', '구름대 반전 시그널'):
            self.assertIn(needle, web)


if __name__ == '__main__':
    unittest.main()
