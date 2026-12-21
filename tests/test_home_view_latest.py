"""↶ 최근 봉 복귀(Alt+R·homeView) 가 항상 '지금 최신 봉'에 닿는지 + 결과 카드 PNG 도메인.

  · 과거 봉이 앞에 더 붙어(prepend) S.candles 가 길어지면 S.homeRange 의 옛 논리 인덱스는
    차트 중간을 가리킨다. homeView() 는 폭만 참고하고 끝점을 언제나 n + 3(최신 봉)에 둔다.
  · homeView 의 toast 문구는 5개 언어(ko·en·ja·zh-TW·es)를 모두 넘긴다.
  · 결과 카드 PNG(btCardCanvas·btRecCard·duCardCanvas·svCardCanvas) 하단 주소는 aichartping.com.
  · web-chart/index.html 사본과 같다(있을 때만 확인).

quickjs 로 index.html 의 실제 함수 본문(defaultViewRange·latestViewRange·homeView)을 실행해
과거 봉 prepend 뒤 homeView() 가 최신 봉(to >= n)을 보이는지 확인한다.
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def body(html, fn_name):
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


STUB = """
var applied = null, toastMsg = null, drew = 0;
var S = { candles: [], homeRange: null };
var charts = { price: { timeScale: function () {
  return { setVisibleLogicalRange: function (r) { applied = { from: r.from, to: r.to }; } };
} } };
var homeBusy = false;
var PT = { homeRange: null };
function autoScalePrice(s) {}
function resetPaneScale() {}
function applyPaneRange(r) { if (!applied) applied = { from: r.from, to: r.to }; }
function updateHomeBtn() {}
function draw() { drew++; }
function t() { return ''; }
function toast(m) { toastMsg = m; }
function activePane() { return PT; }
function makeCandles(n) { var a = []; for (var i = 0; i < n; i++) a.push({ time: i * 600 }); return a; }
"""


class HomeViewLatestTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 소스 구조 ──────────────────────────────────────────
    def test_home_view_uses_latest_range_not_stale_home_range(self):
        hv = body(self.html, 'homeView')
        self.assertNotIn('S.homeRange || defaultViewRange()', hv)
        self.assertIn('latestViewRange()', hv)
        self.assertIn('setVisibleLogicalRange', hv)
        lr = body(self.html, 'latestViewRange')
        self.assertIn('to: n + 3', lr)
        self.assertIn('S.candles.length', lr)
        # 과거 봉 prepend 때 기본 보기 인덱스도 같이 민다 — loadOlder 와 2단계 로딩이 함께 쓰는 mergeOlderActive
        lo = body(self.html, 'loadOlder')
        self.assertIn('mergeOlderActive(rows)', lo)
        self.assertIn('candlesApi(mkt, tf, 300, oldest)', lo)
        mo = body(self.html, 'mergeOlderActive')
        self.assertIn('S.homeRange.from + added', mo)

    def test_home_view_toast_all_five_languages(self):
        hv = body(self.html, 'homeView')
        m = re.search(r"toast\(t\((.*?)\)\);", hv, re.S)
        self.assertIsNotNone(m, 'homeView 의 toast(t(...)) 를 찾지 못함')
        args = [a.strip() for a in re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(1))]
        self.assertEqual(len(args), 5, 'toast 는 ko·en·ja·zh-TW·es 5개 언어여야 함: %r' % (args,))
        self.assertIn('최근 봉', args[0])
        self.assertEqual(args[3], '回到最新K線')
        self.assertEqual(args[4], 'De vuelta a las últimas velas')

    # ── 실제 실행(quickjs) ─────────────────────────────────
    @unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검증을 건너뜁니다')
    def _ctx(self):
        ctx = quickjs.Context()
        ctx.eval(STUB + body(self.html, 'defaultViewRange') + '\n'
                 + body(self.html, 'latestViewRange') + '\n'
                 + body(self.html, 'homeView'))
        return ctx

    @unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검증을 건너뜁니다')
    def test_after_prepend_home_view_shows_latest_bars(self):
        ctx = self._ctx()
        # 300봉일 때 기억한 기본 보기(최신 90봉 + 오른쪽 여백 3)
        out = json.loads(ctx.eval("""
          (function () {
            S.candles = makeCandles(300);
            S.homeRange = { from: 210, to: 303 };
            // 과거 봉 300개를 앞에 더 붙였다 — S.candles 는 600, S.homeRange 는 옛 좌표 그대로
            S.candles = makeCandles(600);
            applied = null;
            homeView();
            return JSON.stringify({ applied: applied, home: S.homeRange, n: S.candles.length,
                                    paneHome: PT.homeRange, toast: toastMsg });
          })()
        """))
        n = out['n']
        self.assertEqual(n, 600)
        self.assertIsNotNone(out['applied'])
        self.assertGreaterEqual(out['applied']['to'], n, '최신 봉이 보이지 않는다: %r' % (out['applied'],))
        self.assertEqual(out['applied']['to'], n + 3)
        self.assertEqual(out['applied']['from'], n - 90)      # 폭은 기억한 기본 보기(90봉) 그대로
        self.assertEqual(out['home'], out['applied'])           # 다음 비교(↶ 버튼)도 최신 기준으로
        self.assertEqual(out['paneHome'], out['applied'])

    @unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검증을 건너뜁니다')
    def test_stale_middle_range_is_ignored(self):
        ctx = self._ctx()
        out = json.loads(ctx.eval("""
          (function () {
            S.candles = makeCandles(600);
            // 예전 인덱스(차트 중간, 20~113)가 남아 있어도 끝점은 최신 봉이어야 한다
            S.homeRange = { from: 20, to: 113 };
            applied = null;
            homeView();
            return JSON.stringify({ applied: applied });
          })()
        """))
        self.assertGreaterEqual(out['applied']['to'], 600)
        self.assertEqual(out['applied']['to'], 603)
        self.assertEqual(out['applied']['from'], 510)            # 폭(93)만 참고, 중간(20)은 버림

    @unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검증을 건너뜁니다')
    def test_remembered_narrow_width_is_kept(self):
        ctx = self._ctx()
        out = json.loads(ctx.eval("""
          (function () {
            S.candles = makeCandles(600);
            S.homeRange = { from: 510, to: 553 };   // 확대해 둔 폭(43 → 보이는 봉 40개)
            applied = null;
            homeView();
            return JSON.stringify({ applied: applied });
          })()
        """))
        self.assertEqual(out['applied'], {'from': 560, 'to': 603})

    @unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검증을 건너뜁니다')
    def test_no_home_range_and_short_history(self):
        ctx = self._ctx()
        out = json.loads(ctx.eval("""
          (function () {
            var res = {};
            S.candles = makeCandles(600); S.homeRange = null;
            applied = null; homeView(); res.full = applied;
            S.candles = makeCandles(30); S.homeRange = null;
            applied = null; homeView(); res.short = applied;
            return JSON.stringify(res);
          })()
        """))
        self.assertEqual(out['full'], {'from': 510, 'to': 603})
        self.assertEqual(out['short'], {'from': 0, 'to': 33})


class ResultCardDomainTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_no_bare_chartping_com(self):
        bare = re.findall(r"(?<!ai)chartping\.com", self.html)
        self.assertEqual(bare, [], '옛 도메인 chartping.com 이 %d곳 남아 있음' % len(bare))

    def test_card_canvases_print_aichartping_dot_com(self):
        for fn in ('btCardCanvas', 'btRecCard', 'duCardCanvas', 'svCardCanvas', 'mvCardCanvas'):
            b = body(self.html, fn)
            self.assertIn("fillText('aichartping.com'", b, '%s 하단 주소' % fn)
        self.assertEqual(self.html.count("fillText('aichartping.com'"), 5)   # + 💰 $1→$1M 축하 카드(2026-12-18)
        self.assertEqual(self.html.count("'aichartping.com · '"), 4)   # + 💰 $1→$1M 복사 텍스트

    def test_web_chart_copy_in_sync(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
