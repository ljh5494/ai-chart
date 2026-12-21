"""2개 분할 화면(1단계) 검증 — 2026-12-16 사용자 요청.

요구사항
  1) 상단/접근 쉬운 바에 1개·2개 전환 버튼, 넓은 화면(>=768px)은 좌우 · 폰은 위아래 2분할
  2) 칸마다 종목·거래소·시간봉을 따로 고르고, 칸 머리에 종목·거래소·봉·현재가/등락률
  3) 누른 칸에 파란 활성 테두리, 하단 바·AI·그리기·지표·알림은 고른 칸에만
  4) 십자선 시간 동기화(봉이 다르면 그 시각이 속한 봉) + 무한 루프 가드
  5) '시간봉 같이 바꾸기' 스위치(기본 켜짐)
  6) 빠른 묶음 '비트+이더' · '업비트+바이낸스(김프)' 와 실시간 김프 % 배지
  7) 같은 심볼·봉 요청 공유(중복 요청 금지), document.hidden 일 때 자동 갱신 정지
  8) 레이아웃·스위치·칸별 종목/봉을 localStorage 에 저장·복원
  9) 기존 1개 화면 기능 보존 + 테스트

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


class SplitMarkupTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_two_slots_and_headers(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        for i in ('panes', 'slot0', 'slot1', 'priceWrap', 'priceWrap2',
                  'priceChart', 'priceChart2', 'phd0', 'phd1',
                  'phdN0', 'phdX0', 'phdT0', 'phdP0', 'phdC0',
                  'phdN1', 'phdX1', 'phdT1', 'phdP1', 'phdC1',
                  'splitKimp', 'chrome', 'sheet-layout', 'layoutBtn',
                  'laySeg', 'laySync', 'layBtcEth', 'layKimp'):
            self.assertIn(i, ids, '없는 요소: %s' % i)
        # 칸 2는 처음엔 감춰 둔다(1개 모드)
        slot1 = self.html[self.html.index('id="slot1"'):]
        self.assertIn('hidden', slot1[:80])

    def test_slot_order_and_chrome_moveable(self):
        h = self.html
        self.assertLess(h.index('id="panes"'), h.index('id="slot0"'))
        self.assertLess(h.index('id="slot0"'), h.index('id="priceWrap"'))
        self.assertLess(h.index('id="priceWrap"'), h.index('id="slot1"'))
        self.assertLess(h.index('id="slot1"'), h.index('id="priceWrap2"'))
        # 오버레이 판·범례·선택 바는 #chrome 하나로 묶여 있어 고른 칸으로 옮겨 다닐 수 있다
        ch = h[h.index('id="chrome"'):h.index('/#chrome')]
        for i in ('id="ov"', 'id="ovt"', 'id="legend"', 'id="selBar"', 'id="loadBar"'):
            self.assertIn(i, ch, '#chrome 안에 없음: %s' % i)

    def test_layout_button_in_bottom_bar(self):
        bar = self.html[self.html.index('class="bpill btools"'):]
        self.assertIn('id="layoutBtn"', bar[:600])
        self.assertIn('id="laySeg"', self.html)
        self.assertIn('data-lay="1"', self.html)
        self.assertIn('data-lay="2"', self.html)

    def test_split_kimp_pill(self):
        self.assertIn('id="splitKimp"', self.html)
        self.assertIn('class="splitkimp"', self.html)


class SplitCssTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.css = self.html[:self.html.index('</style>')]

    def test_column_then_row(self):
        self.assertIn('.panes{flex:1 1 auto;min-height:0;display:flex;flex-direction:column', self.css)
        self.assertIn('@media (min-width:768px)', self.css)
        block = self.css[self.css.index('@media (min-width:768px)'):]
        self.assertIn('.panes.split{flex-direction:row;}', block[:200])

    def test_active_border_and_headers(self):
        self.assertIn('.panes.split .slot.act > .pane::after{content:', self.css)
        self.assertIn('box-shadow:inset 0 0 0 2px rgba(41,98,255,.9)', self.css)
        self.assertIn('.phd{', self.css)
        self.assertIn('.panes.split .phd{display:flex;}', self.css)
        self.assertIn('align-items:center', self.css[self.css.index('.phd{'):self.css.index('.phd{') + 400])

    def test_kimp_pill_css(self):
        # 김프 배지는 2번 칸 머리 안에 붙어 차트·가격축을 가리지 않는다
        phd1 = self.html[self.html.index('id="phd1"'):self.html.index('id="priceWrap2"')]
        self.assertIn('id="splitKimp"', phd1)
        self.assertIn('.splitkimp.on{display:inline-flex;}', self.css)
        self.assertIn('.splitkimp{display:none', self.css)
        self.assertIn('margin-left:auto', self.css[self.css.index('.splitkimp{'):self.css.index('.splitkimp{') + 200])
        for k in ('.splitkimp.hot', '.splitkimp.rev', '.splitkimp.up2'):
            self.assertIn(k, self.css)


class SplitLogicTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_functions_defined(self):
        for fn in ('chartList', 'bindCoreChart', 'splitInit', 'splitSet', 'splitPaint',
                   'splitSave', 'paneActivate', 'paneMake1', 'paneLoad', 'paneTick',
                   'paneTickAll', 'updatePaneHeads', 'splitKimpPair', 'splitKimpRefresh',
                   'splitCrossFrom', 'paneTimeIndex', 'baseOf', 'candlesShared',
                   'paneSetMarket', 'splitPair', 'priceFmtFor', 'paneRecord'):
            self.assertIn('function %s(' % fn, self.html, '정의 없는 함수: %s' % fn)

    def test_crosshair_sync_with_guard(self):
        b = body(self.html, 'splitCrossFrom')
        self.assertIn('setCrosshairPosition', b)          # 다른 칸에 같은 시각 십자선
        self.assertIn('clearCrosshairPosition', b)
        self.assertIn('crossSync++', b)
        self.assertIn('finally { crossSync--; }', b)      # 무한 루프 방지
        self.assertIn('if (!SPL.on || crossSync) return;', b)
        # 봉이 다른 두 칸 — 그 시각이 속한(가장 가까운 이전) 봉을 이분 탐색으로 찾는다
        p = body(self.html, 'paneTimeIndex')
        self.assertIn('arr[mid].time <= tt', p)
        self.assertIn('return ans', p)
        # 고른 칸이 아닌 차트의 십자선도 다른 칸으로 넘긴다
        oc = body(self.html, 'onCross')
        self.assertIn('chart !== charts.price', oc)
        self.assertIn('splitCrossFrom(chart, param)', oc)

    def test_active_pane_swap(self):
        b = body(self.html, 'paneActivate')
        # 전역(S·charts.price·candleSeries·ov 판)을 고른 칸 것으로 갈아 끼운다
        for need in ('charts.price = to.chart', 'candleSeries = to.series',
                     'el.priceWrap = to.wrap', 'plateChrome(to)',
                     'loadDraws()', 'loadInds()', 'applyIndicators()', 'sizeCanvas()'):
            self.assertIn(need, b, 'paneActivate 에 없음: %s' % need)
        self.assertIn('S.candles = to.candles', b)
        # 나가는 칸의 상태를 기록해 둔다
        self.assertIn('from.market = S.market', b)
        self.assertIn('from.view = paneRange(from.chart)', b)

    def test_chrome_moves_into_active_pane(self):
        b = body(self.html, 'plateChrome')
        self.assertIn("$('chrome')", b)
        self.assertIn('to.wrap.appendChild(chrome)', b)

    def test_layout_toggle_and_storage(self):
        self.assertIn("var SP_KEY = 'cc2:split'", self.html)
        s = body(self.html, 'splitSet')
        self.assertIn('paneMake1()', s)
        self.assertIn("$('slot1').hidden = false", s)
        self.assertIn("$('slot1').hidden = true", s)
        self.assertIn("classList.add('split')", s)
        self.assertIn("classList.remove('split')", s)
        self.assertIn('splitSave()', s)
        sv = body(self.html, 'splitSave')
        self.assertIn('LSset(SP_KEY', sv)
        self.assertIn('syncTf: SPL.syncTf', sv)
        self.assertIn('v: 2', sv)                        # 저장 형식 버전(예전 '같이 바꾸기' 값을 넘긴다)
        self.assertIn('p: [{ market:', sv)              # 칸별 종목·봉
        si = body(self.html, 'splitInit')
        self.assertIn('LSget(SP_KEY', si)
        self.assertIn('SPL.syncTf = (st.v >= 2) ? (st.syncTf === true) : false;', si)   # 기본값 꺼짐(따로 보기)
        self.assertIn('splitSet(true, true)', si)

    def test_default_sync_tf_off(self):
        # 2026-12-16 요청: 기본은 '따로 보기'(OFF) — 스위치를 켜야 두 칸이 같이 바뀐다
        self.assertIn('syncTf: false', self.html)
        self.assertIn('aria-checked="false"', self.html)

    def test_sync_tf_applies_to_other_pane(self):
        b = body(self.html, 'setTf')
        self.assertIn('if (SPL.on && SPL.syncTf)', b)
        self.assertIn('otherPane()', b)
        self.assertIn('paneLoad(op, false)', b)

    def test_quick_pairs(self):
        b = body(self.html, 'splitPair')
        self.assertIn("'UPBIT:KRW-BTC'", b)
        self.assertIn("'BINANCE:BTCUSDT'", b)
        # OKX 는 기본 거래소 — 접두어 없는 심볼을 쓴다(OKX: 접두어는 서버가 404)
        self.assertIn("setMarket('BTCUSDT')", b)
        self.assertIn("paneSetMarket(1, 'ETHUSDT', tf)", b)
        self.assertIn('loadKimp(true)', b)

    def test_kimp_percent_formula(self):
        b = body(self.html, 'splitKimpRefresh')
        self.assertIn('(kp / (us * fx) - 1) * 100', b)
        self.assertIn('toFixed(2)', b)
        self.assertIn('usdkrw', b)
        p = body(self.html, 'splitKimpPair')
        self.assertIn("quoteOf(p.market) === 'KRW'", p)
        self.assertIn("kb !== ub", p)

    def test_no_duplicate_requests_and_hidden_pause(self):
        c = body(self.html, 'candlesShared')
        self.assertIn('CANDLE_REQ', c)
        self.assertIn('delete CANDLE_REQ[key]', c)
        # 2026-12-21 2단계 로딩: 첫 요청 FAST_BARS(300봉) → 뒤에서 fullSeriesFill 이 LOAD_BARS(1,000봉)
        self.assertIn('candlesShared(mkt, tf, FAST_BARS)', body(self.html, 'loadSeries'))
        self.assertIn('candlesShared(mkt, tf, LOAD_BARS)', body(self.html, 'fullSeriesFill'))
        self.assertIn('candlesShared(mkt, tf, 2)', body(self.html, 'tickCandles'))
        t = body(self.html, 'startTimers')
        self.assertIn('document.hidden', t)
        self.assertIn('paneTickAll()', t)
        self.assertIn('visibilitychange', t)

    def test_pane_quote_and_header(self):
        self.assertIn('(SPL.pane || []).forEach', body(self.html, 'quoteMarkets'))
        self.assertIn('updatePaneHeads()', body(self.html, 'applyQuotes'))
        h = body(self.html, 'updatePaneHeads')
        self.assertIn('nativeMarket(m)', h)
        self.assertIn('tfInfo(p.tf).s', h)
        self.assertIn('pxText(m, v)', h)
        self.assertIn('pctText(r)', h)

    def test_other_pane_refresh(self):
        b = body(self.html, 'paneTick')
        self.assertIn('candlesShared(mkt, tf, 2)', b)
        self.assertIn('p.series.update', b)
        a = body(self.html, 'paneTickAll')
        self.assertIn('i === SPL.act', a)     # 고른 칸은 기존 tickCandles 가 맡는다

    def test_theme_and_log_apply_to_both_panes(self):
        self.assertIn('(SPL.pane || [])', body(self.html, 'applyTheme'))
        self.assertIn('(SPL.pane || [])', body(self.html, 'setLogMode'))

    def test_click_selects_pane(self):
        b = body(self.html, 'bind')
        self.assertIn("closest('#slot0, #slot1')", b)
        self.assertIn('paneActivate(si)', b)
        self.assertIn("closest('.phd')", b)

    def test_both_panes_get_pointer_handlers(self):
        b = body(self.html, 'bind')
        self.assertIn('function onWraps(', b)
        self.assertIn("$('priceWrap2')", b)
        for fn in ('onGrabDown', 'onTapDown', 'onTapMove', 'onMeasureGate', 'onMeasureDown'):
            self.assertIn("onWraps('", b)
            self.assertIn(fn, b)

    def test_four_languages(self):
        for s in ("t('2개 화면', 'Two charts', '2画面', '2 個畫面')",
                  "t('1개 화면', 'One chart', '1画面', '1 個畫面')",
                  "t('김프 ', 'Kimchi ', 'キムチ ', '泡菜 ')"):
            self.assertIn(s, self.html)

    def test_web_chart_copy_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), read(INDEX), 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
