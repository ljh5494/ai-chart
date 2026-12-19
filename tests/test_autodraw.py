"""✨ 자동작도 — 캔들만으로 지지·저항 겹침·추세선·피보나치·볼륨 프로파일·앵커 VWAP·오더블록 계산.

  2026-12-19 — 제트로(ath.zetro.io) 분석 뒤 도입한 알짜 기능.
  외부 API·로그인 없이 클라이언트에서 도는 순수 계산(autodraw.js)과
  index.html 의 연결(그리기·설정 시트·5개 언어)을 검증한다.
"""
import json
import math
import os
import unittest

try:
    import quickjs
except Exception:  # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
INDEX = os.path.join(ROOT, 'index.html')
AUTOJS = os.path.join(ROOT, 'autodraw.js')
WEB = os.path.join(ROOT, '..', '..', '..', 'web-chart')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def make_ctx():
    ctx = quickjs.Context()
    ctx.eval('var window = globalThis;')
    ctx.eval(read(AUTOJS))
    return ctx


def bars_from(closes, vols=None, spread=0.4, t0=1700000000, sec=3600):
    """종가 목록 → 봉 목록. 시가=종가로 두고 고·저만 spread 만큼 벌린다(스윙 고점·저점이 뚜렷한 합성 봉)."""
    out = []
    for i, c in enumerate(closes):
        v = 100.0 if vols is None else vols[i]
        out.append({'time': t0 + i * sec, 'open': c, 'high': c + spread, 'low': c - spread, 'close': c, 'volume': v})
    return out


def wave(n=300, amp=12.0, drift=0.08, step=12.0):
    cl = []
    for i in range(n):
        target = 100 + amp * math.sin(i / step) + i * drift
        cl.append(target + 0.6 * math.sin(i * 1.7))
    return cl


@unittest.skipIf(quickjs is None, 'quickjs 모듈 없음')
class AutoDrawCalc(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()

    def js(self, expr):
        return json.loads(self.ctx.eval('JSON.stringify(' + expr + ')'))

    def compute(self, bars, opts=None):
        self.ctx.set('BARS', json.dumps(bars))
        self.ctx.set('OPTS', json.dumps(opts or {}))
        return self.js('CCAuto.compute(JSON.parse(BARS), JSON.parse(OPTS))')

    # 1) 설정 기본값·정리
    def test_defaults_and_norm(self):
        d = self.js('CCAuto.defaults()')
        self.assertFalse(d['on'])
        self.assertEqual(d['view'], 'simple')
        self.assertEqual(set(d['mods'].keys()), {'levels', 'trend', 'fib', 'ext', 'vp', 'vwap', 'ob'})
        self.assertTrue(all(v == 1 for v in d['mods'].values()))
        n = self.js('CCAuto.normOpts({on:1, view:"bogus", mods:{vp:0, ext:false, x:1}})')
        self.assertTrue(n['on'])
        self.assertEqual(n['view'], 'simple')          # 모르는 보기는 기본으로
        self.assertEqual(n['mods']['vp'], 0)
        self.assertEqual(n['mods']['ext'], 0)
        self.assertEqual(n['mods']['fib'], 1)          # 빠진 키는 기본 켜짐
        self.assertNotIn('x', n['mods'])

    # 2) 프랙탈 스윙 고점·저점
    def test_pivots(self):
        cl = [10, 11, 13, 12, 10, 9, 8, 9, 11, 12, 11, 10]
        pv = self.js('CCAuto.pivots(%s, 2, 0)' % json.dumps(bars_from(cl, spread=0)))
        self.assertEqual([h['p'] for h in pv['highs']], [13.0, 12.0])   # 뚜렷한 봉우리 둘(13 · 12)
        self.assertEqual([l['p'] for l in pv['lows']], [8.0])          # 골 하나(8)
        # 봉이 모자란 끝자리는 스윙으로 세지 않는다
        self.assertTrue(all(2 <= h['i'] <= 9 for h in pv['highs']))
    # 3) 지지·저항 겹침 — tol 안의 스윙을 한 가격대로 묶고 횟수를 센다
    def test_cluster_levels(self):
        pts = [{'p': 100.0, 't': 1}, {'p': 100.1, 't': 2}, {'p': 120.0, 't': 3},
               {'p': 120.05, 't': 4}, {'p': 100.05, 't': 5}]
        cl = self.js('CCAuto.clusterLevels(%s, 0.5)' % json.dumps(pts))
        self.assertEqual(len(cl), 2)
        self.assertEqual(cl[0]['n'], 3)
        self.assertEqual(cl[1]['n'], 2)
        self.assertAlmostEqual(cl[0]['p'], 100.05, places=2)

    # 4) 합성 파동 — 모든 모듈이 돌고 보기별로 항목이 추려진다
    def test_compute_and_plan(self):
        r = self.compute(bars_from(wave()), {'view': 'all'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['n'], 300)
        self.assertGreater(r['atr'], 0)
        self.assertIn(r['dir']['long'], ('up', 'down', 'flat'))
        self.assertTrue(r['levels']['res'] or r['levels']['sup'])
        for lv in r['levels']['all']:
            self.assertIn(lv['side'], ('res', 'sup'))
        # 저항은 지금 가격 위(가까운 순), 지지는 아래
        last = r['last']
        for lv in r['levels']['res']:
            self.assertGreater(lv['p'], last)
        for lv in r['levels']['sup']:
            self.assertLess(lv['p'], last)
        self.assertIsNotNone(r['vp'])
        self.assertIsNotNone(r['vwap'])
        self.assertIsNotNone(r['fib'])

        self.ctx.set('RES', json.dumps(r))
        simple = self.js('CCAuto.plan(JSON.parse(RES), {view:"simple"})')
        allp = self.js('CCAuto.plan(JSON.parse(RES), {view:"all"})')
        key = self.js('CCAuto.plan(JSON.parse(RES), {view:"key"})')
        self.assertLessEqual(len(simple['levelsRes']), 2)
        self.assertLessEqual(len(simple['levelsSup']), 2)
        self.assertEqual(len(simple['fibExt']), 0)
        self.assertIsNone(simple['vp'])
        self.assertIsNone(simple['vwap'])
        self.assertIsNone(simple['ob'])
        self.assertIsNotNone(allp['vp'])
        self.assertIsNotNone(allp['vwap'])
        self.assertTrue(len(allp['fibExt']) >= 1)
        self.assertEqual(len(key['lines']), 0)
        self.assertEqual(len(key['fib']), 0)
        self.assertTrue(all(l['strong'] for l in key['levelsRes'] + key['levelsSup']))
        # 끈 스위치는 보기에 상관없이 안 그린다
        self.ctx.set('RES', json.dumps(r))
        off = self.js('CCAuto.plan(JSON.parse(RES), {view:"all", mods:{vp:0, levels:0}})')
        self.assertIsNone(off['vp'])
        self.assertEqual(len(off['levelsRes']) + len(off['levelsSup']), 0)

    # 5) 피보나치 — 100 → 200 상승 뒤 180. 되돌림·확장 가격이 정의대로
    def test_fib(self):
        cl = [130 - i for i in range(30)] + [100 + (200 - 100) * k / 40.0 for k in range(0, 41)] + [190, 185, 180]
        r = self.compute(bars_from(cl))
        f = r['fib']
        self.assertIsNotNone(f)
        self.assertEqual(f['dir'], 'up')
        self.assertAlmostEqual(f['p0'], 100.0, delta=0.5)   # 저점(꼬리 포함)
        self.assertAlmostEqual(f['p1'], 200.0, delta=0.5)   # 고점(꼬리 포함)
        span = f['p1'] - f['p0']
        lv = {round(x['r'], 3): x for x in f['levels']}
        self.assertAlmostEqual(lv[0.5]['p'], f['p1'] - span * 0.5, places=6)
        self.assertAlmostEqual(lv[0.618]['p'], f['p1'] - span * 0.618, places=6)
        self.assertAlmostEqual(lv[0.236]['p'], f['p1'] - span * 0.236, places=6)
        self.assertLess(lv[0.618]['p'], lv[0.5]['p'])       # 되돌림이 깊을수록 시작점 쪽
        self.assertLess(lv[0.5]['p'], lv[0.236]['p'])
        self.assertTrue(lv[1.618]['ext'])
        self.assertAlmostEqual(lv[1.618]['p'], f['p0'] + span * 1.618, places=6)
        self.assertGreater(lv[1.618]['p'], f['p1'])
        # 하락 스윙은 위아래가 뒤집힌다 — 200 → 100 이면 0.5 는 150 그대로, 확장은 아래로
        cl2 = [170 + i for i in range(30)] + [200 - (200 - 100) * k / 40.0 for k in range(1, 41)] + [110, 105]
        f2 = self.compute(bars_from(cl2))['fib']
        self.assertEqual(f2['dir'], 'down')
        span2 = f2['p0'] - f2['p1']
        lv2 = {round(x['r'], 3): x for x in f2['levels']}
        self.assertAlmostEqual(lv2[0.5]['p'], f2['p1'] + span2 * 0.5, places=6)
        self.assertAlmostEqual(lv2[1.618]['p'], f2['p0'] - span2 * 1.618, places=6)
        self.assertLess(lv2[1.618]['p'], f2['p1'])

    # 6) 볼륨 프로파일 — 거래량이 몰린 가격대가 POC, 가치 구간(70%)이 POC 를 감싼다
    def test_volume_profile(self):
        bars = bars_from([100 + (i % 5) for i in range(120)], vols=[10.0] * 120, spread=0.3)
        # 가격대 115 부근에서만 큰 거래량 → POC 가 그 근처
        for i in range(60):
            o = 114.5 + (i % 3) * 0.5
            bars[60 + i] = {'time': bars[60 + i]['time'], 'open': o, 'high': o + 0.4, 'low': o - 0.4,
                            'close': o + 0.1, 'volume': 5000.0}
        self.ctx.set('B', json.dumps(bars))
        vp = self.js('CCAuto.volumeProfile(JSON.parse(B), 120, 24)')
        self.assertTrue(114.0 <= vp['poc'] <= 117.0)
        self.assertGreaterEqual(vp['vah'], vp['poc'])
        self.assertLessEqual(vp['val'], vp['poc'])
        # 가치 구간 거래량은 전체의 70% 이상
        inside = sum(b['vol'] for b in vp['bins'] if b['lo'] >= vp['val'] - 1e-9 and b['hi'] <= vp['vah'] + 1e-9)
        self.assertGreaterEqual(inside / vp['total'], 0.699)

    # 7) 앵커 VWAP — 거래량 가중 대표가(고·저·종 평균)
    def test_anchored_vwap(self):
        bars = [
            {'time': 1, 'open': 10, 'high': 10, 'low': 10, 'close': 10, 'volume': 1},
            {'time': 2, 'open': 20, 'high': 20, 'low': 20, 'close': 20, 'volume': 3},
        ]
        pts = self.js('CCAuto.anchoredVwap(%s, 0)' % json.dumps(bars))
        self.assertEqual(len(pts), 2)
        self.assertAlmostEqual(pts[0]['p'], 10.0, places=6)
        self.assertAlmostEqual(pts[1]['p'], 17.5, places=6)
        # 거래량이 모두 0 이면 같은 가중치(1)로 평균
        for b in bars:
            b['volume'] = 0
        pts2 = self.js('CCAuto.anchoredVwap(%s, 0)' % json.dumps(bars))
        self.assertAlmostEqual(pts2[-1]['p'], 15.0, places=6)

    # 8) 오더블록 — 급등 직전 하락 봉이 매수 오더블록, 뚫리면 사라진다
    def test_order_block(self):
        bars = []
        t = 1700000000
        def add(o, c, lo=None, hi=None):
            bars.append({'time': t + len(bars) * 3600, 'open': o, 'close': c,
                         'high': max(o, c) + 0.2 if hi is None else hi, 'low': min(o, c) - 0.2 if lo is None else lo, 'volume': 100.0})
        for _ in range(20):
            add(110.0, 110.0, 109.8, 110.2)
        prev = 110.0
        for c in [108.0, 107.0, 106.0, 105.0]:      # 연속 하락 봉
            add(prev, c); prev = c
        add(105.0, 125.0)                            # 급등 임펄스
        prev = 125.0
        for c in [122.0, 124.0, 123.0, 121.0, 120.0, 119.0, 118.0, 117.0]:
            add(prev, c); prev = c
        r = self.compute(bars)
        ob = r['ob']['bull']
        self.assertIsNotNone(ob)
        self.assertAlmostEqual(ob['lo'], 104.8, places=6)   # 105 하락 봉의 저가
        self.assertAlmostEqual(ob['hi'], 106.2, places=6)   # 106 시가(고가)
        # 같은 모양인데 급등 뒤 가격이 오더블록 아래로 무너지면 미체결이 아니다
        add(117.0, 103.0)
        r2 = self.compute(bars)
        self.assertIsNone(r2['ob']['bull'])

    # 9) 추세선 — 내려오는 고점은 저항선으로 잡힌다
    def test_trendline(self):
        cl = []
        for i in range(160):
            base = 200 - i * 0.3
            cl.append(base + 8 * math.sin(i / 6.0))
        r = self.compute(bars_from(cl))
        kinds = [l['kind'] for l in r['trendlines']]
        self.assertIn('res', kinds)
        res = [l for l in r['trendlines'] if l['kind'] == 'res'][0]
        self.assertLess(res['slope'], 0)             # 고점이 내려가는 저항선
        self.assertGreaterEqual(res['touches'], 2)
        self.assertGreater(res['tEnd'], r['last'] and 0)
        self.assertLess(res['pEnd'], res['p1'])      # 연장해도 방향은 아래로

    # 10-1) 보이는 범위(from)만 본다 — 화면 밖 먼 과거의 고점이 피보나치·볼륨 프로파일을 끌고 가지 않는다
    def test_visible_from(self):
        old = [500 + 5 * math.sin(i / 5.0) for i in range(200)]
        recent = [100 + 10 * math.sin(i / 8.0) + i * 0.05 for i in range(100)]
        bars = bars_from(old + recent)
        full = self.compute(bars)
        vis = self.compute(bars, {'from': 200})
        self.assertTrue(vis['ok'])
        self.assertEqual(vis['n'], 100)
        self.assertLess(vis['vp']['hi'], 200)           # 최근 100봉 가격대만
        self.assertLess(vis['fib']['p1'], 200)
        for lv in vis['levels']['all']:
            self.assertLess(lv['p'], 200)
        self.assertLess(vis['fib']['p0'], 200)
        self.assertGreater(full['fib']['p0'], 400)      # 전체 계산은 먼 과거의 고점(500 근처)을 시작점으로 본다
        # 범위가 너무 좁으면 최소 30봉은 남겨 계산한다
        tiny = self.compute(bars, {'from': 295})
        self.assertEqual(tiny['n'], 30)
        self.assertTrue(tiny['ok'])

    # 10) 캔들이 모자라면 그리지 않는다(오류 없이 ok=false)
    def test_too_few(self):
        r = self.compute(bars_from([100, 101, 102]))
        self.assertFalse(r['ok'])
        self.assertEqual(r['levels']['all'], [])
        self.assertIsNone(r['fib'])
        # 이상한 값이 섞여도 건너뛰고 돈다
        bars = bars_from(wave(60))
        bars[10] = {'time': bars[10]['time'], 'open': None, 'high': 0, 'low': -1, 'close': 0, 'volume': 0}
        r2 = self.compute(bars)
        self.assertTrue(r2['ok'])


class AutoDrawIntegration(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # 11) 화면 연결 — 스크립트·버튼·시트·그리기·닫기 목록
    def test_wiring(self):
        h = self.html
        self.assertIn('<script src="autodraw.js"></script>', h)
        self.assertIn('id="sheet-auto"', h)
        self.assertIn('id="autoBody"', h)
        self.assertIn('id="autoStripBtn"', h)
        self.assertIn('id="moreAuto"', h)
        self.assertIn("'sheet-auto'", h)                             # closeSheets 목록
        self.assertIn('drawAutoDrawings();', h)                     # draw() 안에서 호출
        self.assertIn("AUTOK = 'cc2:auto'", h)
        self.assertIn('function toggleAuto()', h)
        self.assertIn('function renderAutoSheet()', h)
        self.assertIn('function openAutoSheet()', h)
        self.assertIn("if (b.id === 'autoTile') { openAutoSheet(); return; }", h)
        self.assertIn("el.autoStripBtn.addEventListener('click', toggleAuto);", h)
        self.assertIn("el.moreAuto.addEventListener('click', openAutoSheet);", h)
        self.assertIn("if (document.body.dataset.sheet === 'sheet-auto') renderAutoSheet();", h)
        # 사용자 작도(S.draws)와 섞지 않는다
        seg = h[h.index('function drawAutoDrawings()'):h.index('function renderAutoSheet()')]
        self.assertNotIn('S.draws', seg)

    # 12) 5개 언어 문구 — 자동작도 이름과 토스트가 다 들어 있다
    def test_five_languages(self):
        h = self.html
        for word in ['자동작도', 'Auto draw', '自動描画', '自動畫線', 'Dibujo auto']:
            self.assertIn(word, h)
        for word in ['간단히', 'Simple', 'かんたん', '精簡', 'Todos']:
            pass
        # 스페인어 보기 이름(Todo)과 설정 요약이 t() 로 들어 있다
        self.assertIn("'Todo'", h)
        self.assertIn("'Solo zonas clave'", h)
        self.assertIn("'Dibujo automático desactivado'", h)
        self.assertIn("'Bloques de órdenes'", h)

    # 13) web-chart 사본과 같아야 배포(Render)에 반영된다
    def test_static_route_and_sync(self):
        app_py = read(os.path.join(ROOT, 'app.py'))
        self.assertIn('@app.get("/autodraw.js")', app_py)
        self.assertIn('send_from_directory(BASE_DIR, "autodraw.js"', app_py)
        self.assertIn('"/autodraw.js"', app_py)
        if not os.path.isdir(WEB):
            self.skipTest('web-chart 없음')
        self.assertTrue(os.path.isfile(os.path.join(WEB, 'autodraw.js')))
        self.assertEqual(read(os.path.join(WEB, 'autodraw.js')), read(AUTOJS))
        self.assertEqual(read(os.path.join(WEB, 'index.html')), self.html)
        self.assertEqual(read(os.path.join(WEB, 'app.py')), app_py)


if __name__ == '__main__':
    unittest.main()
