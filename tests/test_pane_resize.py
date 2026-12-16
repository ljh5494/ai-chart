"""지표 패널 높이 조절(분할선) + RSI·MACD 축 세로 스케일 검증.

사용자 요청(2026-12-16)
  1) 메인 차트와 RSI·MACD 패널 사이 경계선을 손가락·마우스로 위아래로 끌어 높이를 바꾼다
     (투명 히트 영역, 호버·드래그 시 파란 선, localStorage 저장, 최소·최대 높이)
  2) RSI·MACD 오른쪽 축도 세로로 늘이고 줄이며 옮길 수 있어야 한다(축 터치는 차트 엔진이 받는다)
  3) ↶ 복귀 버튼은 RSI·MACD 패널 스케일도 기본으로 되돌린다

화면 없이 index.html 의 실제 마크업·CSS·함수를 문자열로 확인한다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')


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


class PaneResizeTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_handles_in_markup(self):
        self.assertIn('id="pzRsi"', self.html)
        self.assertIn('id="pzMacd"', self.html)
        # 차트(priceWrap) → 분할선 → RSI → 분할선 → MACD 순서로 놓인다
        self.assertLess(self.html.index('id="priceWrap"'), self.html.index('id="pzRsi"'))
        self.assertLess(self.html.index('id="pzRsi"'), self.html.index('id="rsiWrap"'))
        self.assertLess(self.html.index('id="rsiWrap"'), self.html.index('id="pzMacd"'))
        self.assertLess(self.html.index('id="pzMacd"'), self.html.index('id="macdWrap"'))
        # 접근성: 구분선 역할 — 칸마다 한 쌍이므로 4개(2×2) 분할 화면 기준 8개
        self.assertEqual(self.html.count('role="separator"'), 8)

    def test_hit_area_css(self):
        css = self.html[self.html.index('.pz{'):self.html.index('body.pzdrag')]
        self.assertIn('height:18px', css)            # 잡기 편한 투명 히트 영역
        self.assertIn('touch-action:none', css)      # 손가락 드래그가 스크롤로 새지 않게
        self.assertIn('cursor:row-resize', css)
        self.assertIn('background:var(--blue)', css)  # 호버·드래그 파란 하이라이트
        self.assertIn('.pz.act', css)

    def test_drag_updates_height_and_saves(self):
        b = body(self.html, 'pzBind')
        self.assertIn('pointerdown', b)
        self.assertIn('pointermove', b)
        self.assertIn('clamp(', b)
        self.assertIn('PZ_MIN', b)
        self.assertIn('PZ_MIN_PRICE', b)     # 메인 차트 최소 높이
        self.assertIn('pzApply()', b)
        self.assertIn('pzSave()', b)
        self.assertIn("document.body.classList.add('pzdrag')", b)
        self.assertIn("handle.classList.add('act')", b)

    def test_storage_and_limits(self):
        lb = body(self.html, 'pzLoad')
        self.assertIn("LSget(PZ_KEY", lb)
        sb = body(self.html, 'pzSave')
        self.assertIn("LSset(PZ_KEY", sb)
        self.assertIn("PZ_KEY = 'cc2:paneH'", self.html)
        self.assertIn('PZ_MIN = 54', self.html)

    def test_apply_uses_inline_height(self):
        b = body(self.html, 'pzApply')
        self.assertIn("el.rsiWrap.style.height = PZH.rsi + 'px'", b)
        self.assertIn("el.macdWrap.style.height = PZH.macd + 'px'", b)
        # 지표를 숨긴 패널(.sub.empty)은 CSS !important 로 30px 이 유지된다
        self.assertIn('.sub.empty{height:30px !important;}', self.html)

    def test_show_only_when_pane_visible(self):
        b = body(self.html, 'pzShow')
        self.assertIn("classList.toggle('on'", b)
        self.assertIn("'off'", b)
        # 패널을 켜고 끄는 layoutPanes 가 분할선 표시도 갱신한다
        lp = body(self.html, 'layoutPanes')
        self.assertIn('pzShow()', lp)

    def test_bind_in_boot(self):
        boot = body(self.html, 'boot')
        self.assertIn('pzLoad()', boot)
        self.assertIn("pzBind(el.pzRsi, 'rsi')", boot)
        self.assertIn("pzBind(el.pzMacd, 'macd')", boot)
        self.assertIn('pzApply()', boot)

    def test_double_click_resets(self):
        b = body(self.html, 'pzBind')
        self.assertIn("'dblclick'", b)
        self.assertIn('pzReset(which)', b)


class SubAxisScaleTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_sub_charts_axis_scale_options(self):
        # RSI·MACD 차트에도 축 세로 줌·이동이 켜져 있어야 한다
        self.assertIn("axisPressedMouseMove: { time: false, price: true }", self.html)
        self.assertIn('vertTouchDrag: true', self.html)
        self.assertIn("mouseWheel: true, pinch: true", self.html)

    def test_axis_zone_helper(self):
        b = body(self.html, 'onSubAxisZone')
        self.assertIn('getBoundingClientRect', b)
        self.assertIn('subAxisWidth', b)
        sb = body(self.html, 'subAxisWidth')
        self.assertIn("priceScale('right').width()", sb)

    def test_axis_touch_does_not_select_indicator(self):
        # 칸마다 패널이 있으므로 한 곳(문서)에서 받아 그 패널이 속한 칸의 차트로 축을 판단한다
        i = self.html.index("function subPaneOf(node) {")
        block = self.html[i:i + 2400]
        self.assertIn('onSubAxisZone', block)
        self.assertIn('watchScale(60000)', block)      # 축을 만지는 동안 오버레이 다시 그리기
        self.assertIn('return;', block)

    def test_phead_does_not_cover_axis(self):
        # 패널 머리(RSI 14 close …)가 오른쪽 축을 덮으면 축 터치가 머리로 간다
        self.assertIn('max-width:calc(100% - 74px)', self.html)

    def test_manual_scale_shows_home_button(self):
        b = body(self.html, 'updateHomeBtn')
        self.assertIn('anyManualScale()', b)
        am = body(self.html, 'anyManualScale')
        self.assertIn("autoScale === false", am)

    def test_home_resets_pane_scale(self):
        h = body(self.html, 'homeView')
        self.assertIn('resetPaneScale()', h)
        rp = body(self.html, 'resetPaneScale')
        self.assertIn('autoScale: true', rp)
        self.assertIn("'rsi', 'macd'", rp)


class RenderSanityTest(unittest.TestCase):
    """새 함수·DOM 이 서로 어긋나지 않는지(참조만 하고 정의가 없는 이름)."""

    def setUp(self):
        self.html = read(INDEX)

    def test_functions_defined(self):
        for fn in ('pzLoad', 'pzSave', 'pzApply', 'pzShow', 'pzBind', 'pzReset',
                   'pzResizeCharts', 'pzPaneH', 'subAxisWidth', 'onSubAxisZone',
                   'anyManualScale', 'resetPaneScale'):
            self.assertIn('function %s(' % fn, self.html, '정의 없는 함수: %s' % fn)

    def test_el_refs_exist(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        for i in ('pzRsi', 'pzMacd', 'area', 'rsiWrap', 'macdWrap', 'priceWrap'):
            self.assertIn(i, ids)


if __name__ == '__main__':
    unittest.main()
