"""2개 화면의 칸별 보조지표(RSI·MACD)·시간봉 따로 보기·엔진 라이선스 고지·초보자 알림 프리셋 검증.

2026-12-16 사용자 요청 4가지
  1) '시간봉 같이 바꾸기' 기본값을 OFF(따로 보기)로 — 스위치를 켜야 두 칸이 같이 바뀐다
     (예전에 syncTf: true 가 저장된 사용자도 저장 버전(v)으로 한 번 새 기본값으로 넘긴다)
  2) 2개 화면에서 두 칸이 각자의 종목·시간봉에 맞는 RSI(보라 밴드 포함)·MACD를 동시에 표시.
     칸마다 지표 설정·계산값·패널 머리·높이가 따로 살아남고, PC(좌우)·폰(위아래)에서 찌그러지지 않는다
  3) 차트 엔진 라이선스 표기 — 모든 차트 생성 옵션에 layout.attributionLogo,
     정보 창에 Copyright (c) TradingView, Inc. · Apache 2.0 · tradingview.com 링크,
     '트레이딩뷰 유료 기능…' 같은 경쟁사 비교 문구는 4개 언어 모두에서 제거
  4) 초보자용 원터치 알림 프리셋(RSI 30 이하 / 70 이상) — 4개 언어, 매매 권유 표현 없음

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


class PanePanelMarkupTest(unittest.TestCase):
    """칸마다 보조지표 패널 한 벌씩 — 마크업·CSS."""

    def setUp(self):
        self.html = read(INDEX)

    def test_each_pane_has_its_own_panels(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        for i in ('rsiWrap', 'rsiChart', 'ovRsi', 'rsiHead', 'pzRsi', 'macdWrap', 'macdChart', 'pzMacd',
                  'rsiWrap2', 'rsiChart2', 'ovRsi2', 'rsiHead2', 'pzRsi2',
                  'macdWrap2', 'macdChart2', 'ovMacd2', 'macdHead2', 'pzMacd2'):
            self.assertIn(i, ids, '없는 요소: %s' % i)

    def test_panels_live_inside_their_slot(self):
        h = self.html
        slot0 = h[h.index('id="slot0"'):h.index('id="slot1"')]
        slot1 = h[h.index('id="slot1"'):h.index('id="strip"')]
        for i in ('id="rsiWrap"', 'id="macdWrap"', 'id="pzRsi"', 'id="pzMacd"'):
            self.assertIn(i, slot0, '1번 칸 안에 없음: %s' % i)
        for i in ('id="rsiWrap2"', 'id="macdWrap2"', 'id="pzRsi2"', 'id="pzMacd2"'):
            self.assertIn(i, slot1, '2번 칸 안에 없음: %s' % i)

    def test_panels_tagged_with_pane_and_kind(self):
        self.assertIn('id="rsiWrap2" data-sub="rsi" data-pane="1"', self.html)
        self.assertIn('id="macdWrap" data-sub="macd" data-pane="0"', self.html)
        self.assertIn('id="rsiHead2" data-phead="rsi" data-pane="1"', self.html)
        self.assertIn('id="macdHead" data-phead="macd" data-pane="0"', self.html)

    def test_panel_heights_are_fixed_inside_a_slot(self):
        self.assertIn('.slot > .pane.sub{flex:0 0 auto;min-height:0;}', self.html)
        self.assertIn('#rsiWrap,#rsiWrap2{height:124px;}', self.html)
        self.assertIn('#macdWrap,#macdWrap2{height:128px;}', self.html)
        self.assertIn('.slot{display:flex;flex-direction:column;flex:1 1 0;min-height:0;min-width:0;position:relative;}', self.html)


class PaneDrawingTest(unittest.TestCase):
    """칸마다 자기 지표를 그리는 구조 — 그리기 다리·상태 분리·호출 지점."""

    def setUp(self):
        self.html = read(INDEX)

    def test_pane_helpers_defined(self):
        for fn in ('paneUI', 'paneMakeSubs', 'paneDrawInds', 'paneCharts', 'paneOfAnyChart',
                   'paneDataOf', 'layoutPanesFor', 'layoutAllPanes', 'updatePaneHeadFor', 'indsForTf'):
            self.assertIn('function %s(' % fn, self.html, '정의 없는 함수: %s' % fn)

    def test_draw_bridge_swaps_state_and_restores(self):
        b = body(self.html, 'paneDrawInds')
        # 그리는 동안만 전역을 그 칸 것으로 바꾼다
        self.assertIn('charts.price = p.chart', b)
        self.assertIn('charts.rsi = p.rsiChart', b)
        self.assertIn('S.candles = p.candles', b)
        self.assertIn('S.inds = p.inds', b)
        self.assertIn('applyIndicators()', b)
        self.assertIn('finally', b)                    # 끝나면 반드시 되돌린다
        self.assertIn('p.layers = S.layers', b)        # 칸의 시리즈 목록으로 저장
        self.assertIn('IDX_SILENT = (p !== activePane())', b)   # 안 고른 칸은 범례·머리를 건드리지 않는다

    def test_pane_state_is_per_pane(self):
        r = body(self.html, 'paneRecord')
        for k in ('rsiChart', 'macdChart', 'inds', 'layers', 'calc', 'indSeries', 'data'):
            self.assertIn(k + ':', r, '칸 기록에 없는 상태: %s' % k)
        a = body(self.html, 'paneActivate')
        self.assertIn('S.layers = to.layers', a)
        self.assertIn('S.calc = to.calc', a)
        self.assertIn('charts.rsi = to.rsiChart', a)
        self.assertIn('layoutAllPanes()', a)

    def test_second_pane_gets_its_panels(self):
        m = body(self.html, 'paneMake1')
        self.assertIn('paneMakeSubs(p)', m)
        s = body(self.html, 'paneMakeSubs')
        self.assertIn('LWC.createChart(ui.rsiCv', s)
        self.assertIn('LWC.createChart(ui.macdCv', s)
        self.assertIn('bindCoreChart(ch)', s)

    def test_non_active_pane_redraws_its_own_indicators(self):
        load = body(self.html, 'paneLoad')
        self.assertIn('paneDrawInds(p, true)', load)
        tick = body(self.html, 'paneTick')
        self.assertIn('paneDrawInds(p, true)', tick)
        split = body(self.html, 'splitSet')
        self.assertIn('paneDrawInds(p1, true)', split)

    def test_range_sync_is_inside_one_pane(self):
        b = body(self.html, 'bindCoreChart')
        self.assertIn('paneOfAnyChart(ch)', b)
        self.assertIn("['price', 'rsi', 'macd']", b)
        self.assertIn('paneDataOf(p)', b)
        self.assertIn('if (p !== activePane()) return;', b)   # 오버레이·과거봉 더 받기는 고른 칸만


class SplitTfDefaultTest(unittest.TestCase):
    """'시간봉 같이 바꾸기' 기본 꺼짐(따로 보기)."""

    def setUp(self):
        self.html = read(INDEX)

    def test_state_default_off(self):
        self.assertIn('syncTf: false, syncRange: false, ready: false', self.html)
        self.assertIn('aria-checked="false"', self.html)

    def test_stored_setting_migrates_once(self):
        b = body(self.html, 'splitInit')
        self.assertIn('SPL.syncTf = (st.v >= 2) ? (st.syncTf === true) : false;', b)
        sv = body(self.html, 'splitSave')
        self.assertIn('v: 2,', sv)

    def test_switch_still_links_when_on(self):
        b = body(self.html, 'setTf')
        self.assertIn('if (SPL.on && SPL.syncTf)', b)
        self.assertIn('otherPane()', b)
        self.assertIn('paneLoad(op, false)', b)

    def test_note_explains_separate_default(self):
        self.assertIn('시간봉은 기본이 \'따로 보기\'예요', self.html)
        self.assertIn('Timeframes are separate by default', self.html)


class EngineLicenseTest(unittest.TestCase):
    """차트 엔진 라이선스 표기 + 경쟁사 비교 문구 제거."""

    def setUp(self):
        self.html = read(INDEX)

    def test_attribution_logo_on_every_chart(self):
        o = body(self.html, 'chartOpts')
        self.assertIn('attributionLogo: true', o)
        # 모든 차트가 chartOpts() 로 만들어지는지(옵션이 빠진 createChart 가 없는지)
        lines = [ln for ln in self.html.splitlines() if 'LWC.createChart(' in ln]
        self.assertGreaterEqual(len(lines), 6)
        for ln in lines:
            self.assertIn('chartOpts(', ln, 'chartOpts 없이 만든 차트: %s' % ln.strip())

    def test_about_modal_has_notice_and_link(self):
        self.assertIn('TradingView Lightweight Charts™', self.html)
        self.assertIn('Copyright (c) TradingView, Inc.', self.html)
        self.assertIn('https://www.tradingview.com/', self.html)
        self.assertIn('https://www.apache.org/licenses/LICENSE-2.0', self.html)
        self.assertIn('class="ab-lic"', self.html)

    def test_paid_feature_comparison_removed_everywhere(self):
        for bad in ('트레이딩뷰 유료 기능', "TradingView's paid features",
                    'TradingViewの有料機能', 'TradingView 的付費功能'):
            self.assertNotIn(bad, self.html, '경쟁사 비교 문구가 남아 있습니다: %s' % bad)

    def test_new_intro_in_four_languages(self):
        self.assertIn('다중 지표·작도·김프·분할 화면·AI 분석을 회원가입 없이 무료로 쓸 수 있는 웹차트예요.', self.html)
        self.assertIn('a web chart you can use free, with no sign-up.', self.html)
        self.assertIn('登録なしで無料で使えるウェブチャートです。', self.html)
        self.assertIn('免註冊就能免費使用的網頁圖表。', self.html)


class AlertPresetTest(unittest.TestCase):
    """초보자용 원터치 알림 프리셋."""

    def setUp(self):
        self.html = read(INDEX)

    def test_presets_defined(self):
        b = body(self.html, 'alQuickPresetsHtml')
        self.assertIn('data-act="quick:rsi-down"', b)
        self.assertIn('data-act="quick:rsi-up"', b)
        self.assertIn('RSI 30 이하', b)
        self.assertIn('RSI 70 이상', b)

    def test_presets_in_all_languages(self):
        b = body(self.html, 'alQuickPresetsHtml')
        self.assertIn('Tell me when it has dropped a lot (RSI 30 or below)', b)
        self.assertIn('大きく下がったら知らせる（RSI 30 以下）', b)
        self.assertIn('跌很多時通知我（RSI 30 以下）', b)

    def test_presets_avoid_trade_calls(self):
        b = body(self.html, 'alQuickPresetsHtml')
        for bad in ('매수', '매도', '팔 때', '살 때', 'buy', 'sell'):
            self.assertNotIn(bad, b, '매매 권유 표현이 들어 있습니다: %s' % bad)

    def test_quick_action_fills_rsi_condition(self):
        b = body(self.html, 'alAct')
        self.assertIn("act.indexOf('quick:')", b)
        self.assertIn("AL.tab = 'rsi'", b)
        self.assertIn("AL.thr = '70'", b)
        self.assertIn("AL.cdir = 'above'", b)
        self.assertIn("AL.thr = '30'", b)
        self.assertIn("AL.cdir = 'below'", b)

    def test_presets_show_at_top_of_sheet(self):
        r = body(self.html, 'renderAlertSheet')
        self.assertGreaterEqual(r.count('alQuickPresetsHtml()'), 3)   # 선·조건·안내 세 갈래 모두


class WebCopySyncTest(unittest.TestCase):
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 복사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), read(INDEX), 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
