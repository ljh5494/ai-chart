"""PC용 4개(2×2) 분할 화면 검증 — 2026-12-16.

요구사항
  1) 화면 배치 시트에 1개 / 2개 / 4개(2×2) 버튼. PC(>=768px)는 2행 2열 그리드.
     모바일(<768px)은 4개 버튼을 숨기고, 4개 상태로 열려도 위아래 2개만 표시(데이터는 4개분 유지)
  2) 4칸 모두 독립(종목·거래소·시간봉·그리기·보조지표) + 십자선 4칸 시간 동기화
     + 같은 시간봉 칸들끼리 보이는 기간·확대/이동 동기화 + 빠른 묶음은 1·2번 칸에만(3·4번 유지)
  3) 이전 종목 선 잔존 방지(paneClear·reqId), 범례 섞임 방지, 하단 시간봉 일치,
     중복 요청 공유(candlesShared), document.hidden 자동 갱신 정지 유지 + 4칸 분산 로드
  4) localStorage 에 4칸 종목·시간봉·배치 저장 및 새로고침 복원

화면 없이 index.html 의 실제 마크업·CSS·함수 본문을 문자열로 확인한다(네트워크는 부르지 않는다).
"""
import os
import re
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


class QuadMarkupTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_four_slots_and_headers(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        for i in ('slot0', 'slot1', 'slot2', 'slot3',
                  'priceWrap', 'priceWrap2', 'priceWrap3', 'priceWrap4',
                  'priceChart', 'priceChart2', 'priceChart3', 'priceChart4',
                  'phd0', 'phd1', 'phd2', 'phd3'):
            self.assertIn(i, ids, '없는 요소: %s' % i)
        for n in range(4):
            for p in ('phdN', 'phdX', 'phdT', 'phdP', 'phdC'):
                self.assertIn('%s%d' % (p, n), ids, '없는 칸 머리: %s%d' % (p, n))
        # 3·4번 칸은 처음엔 감춰 둔다
        for sid in ('slot2', 'slot3'):
            seg = self.html[self.html.index('id="%s"' % sid):]
            self.assertIn('hidden', seg[:80])

    def test_quad_slots_have_own_indicator_panels(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        for suf, pn in (('3', '2'), ('4', '3')):
            for i in ('rsiWrap' + suf, 'rsiChart' + suf, 'ovRsi' + suf, 'rsiHead' + suf,
                      'pzRsi' + suf, 'macdWrap' + suf, 'macdChart' + suf, 'ovMacd' + suf,
                      'macdHead' + suf, 'pzMacd' + suf, 'rsiV1' + suf, 'macdV1' + suf):
                self.assertIn(i, ids, '없는 요소: %s' % i)
            self.assertIn('id="rsiWrap%s" data-sub="rsi" data-pane="%s"' % (suf, pn), self.html)
            self.assertIn('id="macdHead%s" data-phead="macd" data-pane="%s"' % (suf, pn), self.html)
        # 칸마다 분할선 한 쌍 — 4칸 = 8개
        self.assertEqual(self.html.count('role="separator"'), 8)

    def test_layout_sheet_has_four_option(self):
        self.assertIn('data-lay="4"', self.html)
        self.assertIn('4개(2×2)', self.html)
        seg = self.html[self.html.index('id="laySeg"'):self.html.index('id="laySeg"') + 500]
        for k in ('data-lay="1"', 'data-lay="2"', 'data-lay="4"'):
            self.assertIn(k, seg)

    def test_pui_ids_cover_four_panes(self):
        b = body(self.html, 'paneUI')
        self.assertIn('PUI_IDS[i] || PUI_IDS[0]', b)
        self.assertIn("var PUI = [null, null, null, null];", self.html)
        i = self.html.index('var PUI_IDS = [')
        block = self.html[i:self.html.index('];', i)]
        for key in ('priceWrap3', 'priceChart3', 'rsiWrap3', 'macdWrap3',
                    'priceWrap4', 'priceChart4', 'rsiWrap4', 'macdWrap4'):
            self.assertIn(key, block)


class QuadCssTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.css = self.html[:self.html.index('</style>')]

    def test_quad_two_by_two_grid_on_wide_screens(self):
        self.assertIn('.panes.quad{display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;', self.css)
        self.assertIn('.panes.quad .slot{background:var(--bg);}', self.css)
        # 4칸에서 RSI·MACD 패널이 가격 차트를 덮지 않게 높이 제한
        self.assertIn('.panes.quad .slot > .pane.sub{max-height:72px;}', self.css)

    def test_mobile_hides_four_option_and_extra_slots(self):
        mob = self.css[self.css.index('@media (max-width:767px)'):]
        self.assertIn('.panes.quad #slot2,.panes.quad #slot3{display:none;}', mob[:300])
        self.assertIn('#laySeg [data-lay="4"]{display:none;}', mob[:300])
        self.assertIn('.panes.quad{display:flex;flex-direction:column;', mob[:300])


class QuadLogicTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_state_and_helpers(self):
        self.assertIn('var PANE_MAX = 4;', self.html)
        self.assertIn('pane: [null, null, null, null]', self.html)
        self.assertIn('n: 1, act: 0', self.html)
        for fn in ('isWideLayout', 'paneCount', 'paneVisibleCount', 'applyPaneSlots',
                   'quadPanesUp', 'paneOnResize', 'paneMake', 'paneMakeAt', 'sameTfOthers'):
            self.assertIn('function %s(' % fn, self.html, '정의 없는 함수: %s' % fn)
        v = body(self.html, 'paneVisibleCount')
        self.assertIn('paneCount() === 4 && !isWideLayout()', v)
        self.assertIn('paneVisibleCount', v)

    def test_wide_threshold_is_768(self):
        b = body(self.html, 'isWideLayout')
        self.assertIn('window.innerWidth >= 768', b)

    def test_split_set_accepts_layout_count_and_quad(self):
        b = body(self.html, 'splitSet')
        self.assertIn('function splitSet(on, silent, nOpt)', b)
        self.assertIn('want !== 4', b)
        self.assertIn("classList.toggle('quad', want === 4)", b)
        self.assertIn('quadPanesUp()', b)
        self.assertIn('applyPaneSlots()', b)
        self.assertIn('$(\'slot2\').hidden = true', b)
        self.assertIn('$(\'slot3\').hidden = true', b)
        self.assertIn("t('4개 화면 (2×2)', 'Four charts (2×2)'", b)

    def test_layout_buttons_pass_count(self):
        b = body(self.html, 'bind')
        self.assertIn("splitSet(lay !== '1', false, lay === '4' ? 4 : 2)", b)
        self.assertIn("if (!b || b.disabled) return;", b)

    def test_mobile_disables_four_button_in_paint(self):
        b = body(self.html, 'splitPaint')
        self.assertIn('PANE_MAX', b)
        self.assertIn("seg.querySelector('[data-lay=\"4\"]')", b)
        self.assertIn('b4.hidden = narrow;', b)
        self.assertIn('b4.disabled = narrow;', b)
        self.assertIn("SPL.n === 4 ? '4' : '2'", b)

    def test_apply_slots_hides_on_mobile_but_keeps_state(self):
        b = body(self.html, 'applyPaneSlots')
        self.assertIn('paneVisibleCount()', b)
        self.assertIn('sl.hidden = !show;', b)
        self.assertIn("classList.toggle('quad', SPL.on && SPL.n === 4)", b)
        # 폰 폭에서 3·4번 칸을 숨기는 것은 표시만 — SPL.n 과 칸 기록은 그대로
        self.assertNotIn('SPL.n = 2', b)

    def test_quad_slots_do_not_load_all_at_once(self):
        b = body(self.html, 'quadPanesUp')
        self.assertIn('k * 90', b)            # 3·4번 칸 캔들 요청을 조금씩 나눠 보낸다
        self.assertIn('paneLoad(pp, false)', b)

    def test_pane_make_defaults_for_quad(self):
        b = body(self.html, 'paneMakeAt')
        self.assertIn("'SOLUSDT'", b)
        self.assertIn("'NVDA'", b)
        self.assertIn("$('slot' + i)", b)
        self.assertIn('chartOpts(', b)
        self.assertIn('bindCoreChart(p.chart)', b)
        m = body(self.html, 'paneMake1')
        self.assertIn('paneMakeSubs(p)', m)

    def test_crosshair_syncs_to_all_other_panes(self):
        b = body(self.html, 'splitCrossFrom')
        self.assertIn('PANE_MAX', b)
        self.assertIn('dp === sp', b)
        self.assertIn('setCrosshairPosition', b)
        self.assertIn('clearCrosshairPosition', b)
        self.assertIn('for (var di = 0; di < PANE_MAX; di++)', b)

    def test_independent_ticks_heads_and_layout_cover_four(self):
        for fn in ('paneTickAll', 'updatePaneHeads', 'syncPaneHeads', 'layoutAllPanes', 'pzShow'):
            b = body(self.html, fn)
            self.assertIn('PANE_MAX', b, '%s 가 4칸을 돌지 않는다' % fn)
        # 4칸 각자의 패널 높이도 함께 맞춘다
        b = body(self.html, 'pzApply')
        self.assertIn('pj < PANE_MAX', b)
        # 4칸 각자의 캔들 요청 토큰·비우기(이전 종목 잔존 0건)는 기존 그대로
        self.assertIn('p.reqId !== reqId', body(self.html, 'paneLoad'))
        self.assertIn('lay.chart.removeSeries(lay.series)', body(self.html, 'paneClear'))
        # 2026-12-21 2단계 로딩: 먼저 FAST_BARS(300봉), 뒤에서 LOAD_BARS(1,000봉)를 paneFullFill 이 합친다
        self.assertIn('candlesShared(mkt, tf, FAST_BARS)', body(self.html, 'paneLoad'))
        self.assertIn('candlesShared(mkt, tf, LOAD_BARS)', body(self.html, 'paneFullFill'))
        self.assertIn('document.hidden', body(self.html, 'startTimers'))

    def test_same_tf_range_sync_to_every_same_tf_pane(self):
        b = body(self.html, 'syncSameTfRangeToOther')
        self.assertIn('sameTfOthers(src)', b)
        self.assertIn('for (var k = 0; k < others.length; k++)', b)
        self.assertIn('applyPaneLogicalRangeFor(o, lr2)', b)
        self.assertIn('paneRangeSync++', b)
        self.assertIn('paneRangeSync--', b)
        s = body(self.html, 'sameTfOthers')
        self.assertIn('o.tf === p.tf', s)
        self.assertIn('o === p', s)
        # 바인딩된 차트 구독은 그대로 같은 시간봉 칸들을 동기화한다
        bc = body(self.html, 'bindCoreChart')
        self.assertIn('syncSameTfRangeToOther(p, r, tr)', bc)

    def test_kimp_pair_finds_across_four_panes(self):
        b = body(self.html, 'splitKimpPair')
        self.assertIn('PANE_MAX', b)
        self.assertIn('quoteOf(p.market) === \'KRW\'', b)
        self.assertIn('kb !== ub', b)

    def test_sync_tf_switch_applies_to_every_other_pane(self):
        b = body(self.html, 'setTf')
        self.assertIn('if (SPL.on && SPL.syncTf)', b)
        self.assertIn('(SPL.pane || []).forEach', b)
        self.assertIn('paneClear(q)', b)

    def test_storage_saves_and_restores_four_panes(self):
        sv = body(self.html, 'splitSave')
        self.assertIn('v: 2,', sv)
        self.assertIn('n: SPL.n', sv)
        self.assertIn('syncTf: SPL.syncTf', sv)
        self.assertIn('p: [{ market:', sv)
        for k in ('p2.market', 'p3.market'):
            self.assertIn(k, sv)
        si = body(self.html, 'splitInit')
        self.assertIn('SPL.n = (st.n === 4) ? 4 : ((st.n === 2 || st.on) ? 2 : 1);', si)
        self.assertIn('SPL.defs = [', si)
        self.assertIn("'SOLUSDT'", si)
        self.assertIn("'NVDA'", si)
        self.assertIn('splitSet(true, true)', si)
        self.assertIn('SPL.syncTf = (st.v >= 2) ? (st.syncTf === true) : false;', si)

    def test_resize_reapplies_slots_on_window_resize(self):
        boot = body(self.html, 'boot')
        self.assertIn("window.addEventListener('resize', paneOnResize)", boot)
        for i in (2, 3):
            self.assertIn("pzBind(paneUI(%d).pzRsi, 'rsi')" % i, boot)
            self.assertIn("pzBind(paneUI(%d).pzMacd, 'macd')" % i, boot)
        b = body(self.html, 'bind')
        self.assertIn("$('priceWrap3')", b)
        self.assertIn("$('priceWrap4')", b)
        self.assertIn("tg.closest('#slot2, #slot3')", b)
        self.assertIn("String(slot.id || '').replace('slot', '')", b)

    def test_quick_pair_keeps_third_and_fourth_panes(self):
        b = body(self.html, 'splitPair')
        self.assertIn("setMarket('BTCUSDT')", b)
        self.assertIn("paneSetMarket(1, 'ETHUSDT', tf)", b)
        self.assertIn("paneSetMarket(1, 'BINANCE:BTCUSDT', tf)", b)
        self.assertNotIn('paneSetMarket(2', b)
        self.assertNotIn('paneSetMarket(3', b)
        # 1개일 때만 켠다 — 이미 4개면 4개 배치를 유지한 채 1·2번 칸에만 적용
        ss = body(self.html, 'splitSet')
        self.assertIn('var want = on ? (nOpt || SPL.n || 2) : 1;', ss)

    def test_theme_and_log_cover_all_panes(self):
        self.assertIn('(SPL.pane || []).forEach', body(self.html, 'applyTheme'))
        self.assertIn('(SPL.pane || []).forEach', body(self.html, 'setLogMode'))
        self.assertIn('(SPL.pane || []).forEach', body(self.html, 'quoteMarkets'))

    def test_web_chart_copy_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
