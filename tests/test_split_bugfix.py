"""분할 화면 4대 버그 수정 검증 — 2026-12-16.

  1) 묶음·종목·시간봉을 바꿀 때 이 칸의 캔들·거래량·모든 지표 시리즈(EMA·볼린저·RSI·MACD·거래량)를
     차트에서 실제로 떼어 내고 비운다. 칸마다 요청 토큰(reqId)을 두어 늦게 온 이전 응답은 버린다.
  2) 범례는 활성 칸 자신의 데이터만 쓴다 — 다른 칸을 그리는 동안(IDX_BUSY)이나 다른 칸 차트의
     십자선 이벤트로 이 칸 범례가 섞이지 않는다.
  3) 하단 시간봉 버튼·바 표시는 활성 칸의 실제 시간봉과 일치 — 복원·묶음 전환·칸 전환 뒤에도 맞춘다.
  4) 두 칸의 시간봉이 같으면 초기 로드·묶음 전환·시간봉 맞춤 때 같은 시간 범위로 맞추고,
     한쪽을 확대·이동하면 다른 칸도 같은 시간 범위로 따라 움직인다(재진입/무한 루프 가드).

화면 없이 index.html 의 실제 함수 본문을 문자열로 확인한다(네트워크는 부르지 않는다).
"""
import os
import unittest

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


class SplitBugfixTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 1. 이전 종목 캔들·지표선 잔존 + 레이스 컨디션 ─────────────────
    def test_clear_pane_removes_series_from_charts(self):
        b = body(self.html, 'paneClear')
        # 배열만 비우지 않고 차트에서 시리즈를 실제로 뗀다(EMA·볼린저·거래량·RSI·MACD 모두 layers 에 있음)
        self.assertIn('lay.chart.removeSeries(lay.series)', b)
        self.assertIn('p.series.setData([])', b)
        self.assertIn('p.layers = [];', b)
        self.assertIn('p.indSeries = {};', b)
        self.assertIn('p.calc = {};', b)
        self.assertIn('p.candles = [];', b)
        self.assertIn('p.loaded = false;', b)
        self.assertIn('p.reqId = (p.reqId || 0) + 1;', b)
        # 가격축 자동 스케일로 되돌려 이전 종목 가격 범위가 캔들을 납작하게 만들지 않는다
        self.assertIn('autoScale: true', b)
        self.assertIn('p.rsiChart, p.macdChart', b)

    def test_clear_chart_uses_pane_clear(self):
        b = body(self.html, 'clearChart')
        # 2026-12-17 — 종목을 바꾸는 동안 칸이 하얗게 비지 않도록 clearChart(keepBars) 로
        # 캔들은 새 봉이 올 때까지 남긴다(지표·마커는 paneClear 가 그대로 뗀다).
        self.assertIn('paneClear(ap, keepBars)', b)
        self.assertNotIn('ap.candles = S.candles; ap.idx = S.idx;', b)   # 예전 반쪽짜리 비우기 제거

    def test_pane_load_has_request_token_and_discards_stale(self):
        b = body(self.html, 'paneLoad')
        self.assertIn('var reqId = p.reqId = (p.reqId || 0) + 1;', b)
        self.assertIn('if (p.reqId !== reqId) return null;', b)
        self.assertIn('if (p.reqId === reqId) p.busy = false;', b)       # 늦은 응답이 새 요청의 busy 를 끄지 않게
        self.assertIn('paneDrawInds(p, true)', b)
        # 구간은 지표를 다 그린 뒤에 정한다(엔진의 setVisibleLogicalRange 는 다음 프레임에 적용)
        self.assertLess(b.index('paneDrawInds(p, true)'), b.index('applyPaneLogicalRangeFor(p, defR)'))
        self.assertIn('syncSameTfRangeToOther(p, defR)', b)
        self.assertIn('p.indsTf !== tf', b)

    def test_pane_tick_checks_token(self):
        b = body(self.html, 'paneTick')
        self.assertIn('reqId = p.reqId', b)
        self.assertIn('p.reqId !== reqId', b)

    def test_pane_set_market_clears_old_pane_series(self):
        b = body(self.html, 'paneSetMarket')
        # 2026-12-17 — 이전 종목 캔들은 새 봉이 올 때까지 남긴다(paneClear(p, true)).
        self.assertIn('paneClear(p, true)', b)
        self.assertIn('paneLoad(p, false)', b)
        self.assertNotIn('p.layers = []; p.indSeries = {};', b)          # 예전: 시리즈를 차트에서 안 떼고 초기화만

    def test_sync_tf_other_pane_clears_series(self):
        b = body(self.html, 'setTf')
        self.assertIn('if (SPL.on && SPL.syncTf)', b)
        self.assertIn('paneClear(op)', b)
        self.assertIn('op.inds = null', b)
        self.assertIn('paneLoad(op, false)', b)

    def test_active_load_series_token_and_order(self):
        b = body(self.html, 'loadSeries')
        self.assertIn('ap.reqId = (ap.reqId || 0) + 1;', b)
        self.assertIn('if (ap && activePane() !== ap) return;', b)
        # applyIndicators 가 끝난 뒤에 기본 구간을 적용한다
        self.assertLess(b.index('applyIndicators();'), b.index('applyPaneLogicalRangeFor(curP, defR)'))
        self.assertIn('syncSameTfRangeToOther(curP, finalR)', b)
        # 일목균형표 미래 구간도 반환값으로 함께 맞춘다
        self.assertIn('var ir = revealIchiFuture(', b)

    def test_pane_activate_cancels_pending_request(self):
        b = body(self.html, 'paneActivate')
        self.assertIn('to.reqId = (to.reqId || 0) + 1;', b)
        self.assertIn('to.busy = false;', b)
        self.assertIn('else setLoading(false);', b)

    # ── 2. 범례 섞임 방지 ─────────────────────────────────────────────
    def test_crosshair_ignored_during_other_pane_draw(self):
        oc = body(self.html, 'onCross')
        self.assertIn('if (IDX_BUSY) return;', oc)
        self.assertIn('var ap = activePane();', oc)
        self.assertIn('chart !== ap.chart', oc)
        self.assertIn('chart !== charts.price', oc)
        self.assertIn('splitCrossFrom(chart, param)', oc)

    def test_legend_values_never_runs_on_swapped_globals(self):
        b = body(self.html, 'legendValues')
        self.assertIn('if (IDX_BUSY) return;', b)
        # 시고저종·지표 값은 S.candles(활성 칸 자신의 봉)에서만 읽는다
        self.assertIn('var b = S.candles[i];', b)

    def test_pane_draw_bridge_sets_idx_busy(self):
        b = body(self.html, 'paneDrawInds')
        self.assertIn('IDX_BUSY = p;', b)
        self.assertIn('IDX_SILENT = (p !== activePane())', b)

    # ── 3. 하단 시간봉 버튼 표시 일치 ─────────────────────────────────
    def test_tf_row_synced_after_restore_pair_switch_and_toggle(self):
        si = body(self.html, 'splitInit')
        self.assertLess(si.index('renderTfRow();'), si.index('if (st.on) splitSet(true, true);'))
        self.assertIn('updatePaneHeads();', si)
        ss = body(self.html, 'splitSet')
        self.assertLess(ss.index('renderTfRow();'), ss.index('splitSave();', ss.index('renderTfRow();')))
        sp = body(self.html, 'splitPair')
        self.assertIn('renderTfRow();', sp)
        pa = body(self.html, 'paneActivate')
        self.assertIn('renderTfRow();', pa)

    # ── 4. 같은 시간봉 두 칸의 기간·확대/이동 동기화 ───────────────────
    def test_range_sync_helpers_defined(self):
        for fn in ('paneBarSec', 'paneLogicalToTimes', 'paneTimesToLogical', 'panesSameTf',
                   'sameTfOther', 'applyPaneLogicalRangeFor', 'syncSameTfRangeToOther'):
            self.assertIn('function %s(' % fn, self.html, '정의 없는 함수: %s' % fn)

    def test_same_tf_condition_and_guards(self):
        p = body(self.html, 'panesSameTf')
        self.assertIn('a.loaded && b.loaded', p)
        self.assertIn('a.tf === b.tf', p)
        a = body(self.html, 'applyPaneLogicalRangeFor')
        self.assertIn('setVisibleLogicalRange({ from: r.from, to: r.to })', a)
        self.assertIn('p._progRange = { from: r.from, to: r.to };', a)   # 프로그램 적용 표시
        self.assertIn('clearTimeout(p._progTimer)', a)
        s = body(self.html, 'syncSameTfRangeToOther')
        self.assertIn('paneTimesToLogical(o, tr)', s)
        self.assertIn('paneRangeSync++', s)
        self.assertIn('paneRangeSync--', s)
        self.assertIn('Math.abs(cur.from - lr2.from) < 0.6', s)          # 이미 같으면 다시 넣지 않는다

    def test_range_conversion_by_time(self):
        a = body(self.html, 'paneLogicalToTimes')
        self.assertIn('TFSEC', self.html)
        self.assertIn('arr[n - 1].time + (x - (n - 1)) * sec', a)
        b = body(self.html, 'paneTimesToLogical')
        self.assertIn('arr[mid].time <= tt', b)
        self.assertIn('(tt - arr[0].time) / sec', b)

    def test_bind_core_chart_syncs_other_pane_when_same_tf(self):
        b = body(self.html, 'bindCoreChart')
        # 기존 칸 안 동기화 유지
        self.assertIn('paneOfAnyChart(ch)', b)
        self.assertIn("['price', 'rsi', 'macd']", b)
        self.assertIn('paneDataOf(p)', b)
        self.assertIn('if (p !== activePane()) return;', b)
        # 같은 시간봉 두 칸이면 다른 칸도 같은 시간 범위로 — 무한 루프 방지 가드 포함
        self.assertIn('if (IDX_BUSY) return;', b)
        self.assertIn('panesSameTf()', b)
        self.assertIn('syncSameTfRangeToOther(p, r, tr)', b)
        self.assertIn('fromProg', b)
        self.assertIn('p._progRange', b)
        self.assertIn('Math.abs(curO.from - oR.from) > 0.75', b)

    def test_view_restore_skipped_when_same_tf(self):
        b = body(self.html, 'paneActivate')
        # 칸을 고를 때 저장해 둔 구간을 되살리되, '줌·이동 같이 움직이기'가 켜져 같은 시간봉이면 그대로 둔다.
        self.assertIn('if (to.view && !(paneZoomSyncOn() && panesSameTf()))', b)

    def test_web_chart_copy_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
