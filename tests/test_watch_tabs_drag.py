"""종목 서랍 탭 줄 — PC 마우스 드래그 스크롤·휠 가로 스크롤·끝 탭 가림 수정 검증.

사용자가 영상(2026-12-17)으로 알려 준 문제:
  · 종목 서랍 위쪽 탭 줄에서 오른쪽 `전체 / USDT / USDC` 필터 때문에 `지수·금` 탭이 잘려 보인다.
  · PC에서 마우스로 끌어 옆으로 넘길 수 없다.

이 파일은 index.html 의 실제 CSS·마크업·함수 문자열을 확인한다(화면 없이 도는 단위 검사).
"""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class WatchTabsDragTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def body(self, fn_name):
        """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
        i = self.html.index('function ' + fn_name + '(')
        j = self.html.index('{', self.html.index(')', i))
        depth = 0
        for k in range(j, len(self.html)):
            if self.html[k] == '{':
                depth += 1
            elif self.html[k] == '}':
                depth -= 1
                if depth == 0:
                    return self.html[j:k + 1]
        self.fail('function %s not balanced' % fn_name)

    def css(self, selector):
        i = self.html.index(selector + '{')
        return self.html[i + len(selector) + 1:self.html.index('}', i)]

    # ── 1. 탭 줄이 끝까지 넘어가고 마지막 탭이 다 보인다 ───────────────
    def test_tabs_row_scrolls_and_keeps_right_gap(self):
        css = self.css('.wrow #wTabs')
        self.assertIn('overflow-x:auto', css)
        self.assertIn('flex:1 1 auto', css)
        self.assertIn('min-width:0', css)
        # 오른쪽 끝까지 밀었을 때 '지수·금' 탭이 필터에 붙지 않게 여백을 둔다
        self.assertIn('padding-right:10px', css)
        self.assertIn('scroll-padding:0 10px', css)
        # 가로로 넘길 때 화면이 옆으로 밀리지 않게
        self.assertIn('overscroll-behavior-x:contain', css)
        # 넘길 것이 있을 때만 넘길 수 있다는 손모양(can-scroll)
        self.assertIn('.wrow #wTabs.can-scroll, .segs.sm.can-scroll{cursor:grab;}', self.html)
        self.assertIn("classList.toggle('can-scroll', hMaxLeft(box) > 2)", self.html)

    def test_drag_state_styles(self):
        self.assertIn('.wrow #wTabs.dragging{cursor:grabbing;}', self.html)
        # 끄는 동안에는 버튼이 눌리지 않는다
        self.assertIn('.wrow #wTabs.dragging button{pointer-events:none;}', self.html)
        # 더 넘길 것이 있다는 표시(오른쪽 흐림)
        self.assertIn('.wrow #wTabs.fade-r{', self.html)
        fade = self.css('.wrow #wTabs.fade-r')
        self.assertIn('mask-image:linear-gradient', fade)
        self.assertIn('-webkit-mask-image:linear-gradient', fade)
        self.assertIn('.wrow #wTabs.fade-l{', self.html)
        self.assertIn('.wrow #wTabs.fade-l.fade-r{', self.html)

    def test_filters_and_sort_share_one_row(self):
        # 2026-12-17: 카테고리(1줄) + [거래소][마켓] · 정렬(1줄) — 두 줄로 줄였다.
        sheet = self.html[self.html.index('id="sheet-watch"'):]
        sheet = sheet[:sheet.index('id="symAdSlot"')]
        self.assertIn('id="wFilterRow"', sheet)
        self.assertLess(sheet.index('id="wTabs"'), sheet.index('id="wFilterRow"'))
        self.assertLess(sheet.index('id="wFilterRow"'), sheet.index('id="wSort"'))
        row = sheet[sheet.index('id="wFilterRow"'):]
        # 한 줄 안에 왼쪽 거래소·마켓, 오른쪽 정렬이 같이 있다
        for token in ('id="wExSel"', 'id="wQSel"', 'id="wSort"'):
            self.assertIn(token, row)
        self.assertLess(row.index('id="wExSel"'), row.index('id="wQSel"'))
        self.assertLess(row.index('id="wQSel"'), row.index('id="wSort"'))
        # 옛 4줄 구조(마켓 줄·거래소 칩 줄·정렬 줄 따로)는 없어졌다
        self.assertNotIn('id="wQuoteRow"', self.html)
        self.assertNotIn('id="wExRow"', self.html)
        # 주식 탭에서는 거래소·마켓 드롭다운을 숨긴다
        self.assertIn('el.wQSel.hidden = onlyStock', self.body('syncWatchChips'))
        self.assertIn('el.wExSel.hidden = onlyStock', self.body('syncWatchChips'))
        # 탭 버튼은 절대 줄어들지 않는다(글자가 잘리지 않게)
        self.assertIn('flex:0 0 auto', self.css('.segs button'))
        self.assertIn('white-space:nowrap', self.css('.segs button'))

    # ── 2. 마우스 드래그 스크롤 ────────────────────────────────
    def test_hscroll_helper_exists(self):
        for fn in ('bindHScroll', 'syncTabsFade', 'revealActiveTab', 'hMaxLeft'):
            self.body(fn)

    def test_drag_only_for_mouse_and_after_threshold(self):
        b = self.body('bindHScroll')
        # 손가락·펜은 브라우저 기본 스크롤을 그대로 쓴다
        self.assertIn("ev.pointerType !== 'mouse'", b)
        self.assertIn('hMaxLeft(box) < 2', b)
        # 4px 넘게 움직였을 때만 끌기로 본다(살짝 흔들린 클릭은 그대로)
        self.assertIn('Math.abs(dx) < 4', b)
        self.assertIn("classList.add('dragging')", b)
        self.assertIn('box.scrollLeft = st.left - dx', b)

    def test_drag_suppresses_the_click_that_follows(self):
        b = self.body('bindHScroll')
        self.assertIn("box.addEventListener('click'", b)
        self.assertIn('ev.stopPropagation()', b)
        self.assertIn('st.mute', b)
        # 놓치는 순간은 창에서 잡는다(줄 밖에서 손을 떼도 드래그가 끝난다)
        self.assertIn("window.addEventListener('pointerup', end, true)", b)
        self.assertIn("window.addEventListener('pointercancel', end, true)", b)

    def test_wheel_scrolls_horizontally_but_yields_at_ends(self):
        b = self.body('bindHScroll')
        self.assertIn("box.addEventListener('wheel'", b)
        self.assertIn('ev.deltaY', b)
        self.assertIn('ev.deltaX', b)
        self.assertIn('ev.deltaMode === 1', b)
        self.assertIn('if (next < 0 || next > max) return;', b)
        self.assertIn('{ passive: false }', b)

    def test_binding_is_attached_to_the_tab_row(self):
        self.assertIn("bindHScroll(el.wTabs, 'tabs')", self.html)

    # ── 3. 고른 탭이 잘려 있으면 보이게 ──────────────────────────
    def test_active_tab_is_revealed(self):
        r = self.body('revealActiveTab')
        self.assertIn("querySelector('[data-tab].on')", r)
        self.assertIn('getBoundingClientRect', r)
        self.assertIn('Math.min(hMaxLeft(box)', r)
        # 탭을 고를 때와 서랍을 열 때 모두 맞춘다
        self.assertIn('revealActiveTab();', self.body('syncWatchChips'))
        self.assertIn('setTimeout(revealActiveTab, 60);', self.body('openSymbolSheet'))

    def test_fade_updates_on_scroll_and_resize(self):
        b = self.body('bindHScroll')
        self.assertIn("box.addEventListener('scroll', paint", b)
        self.assertIn("window.addEventListener('resize'", b)
        # 종목 수가 늦게 채워져도 바로 맞춘다
        self.assertIn('new MutationObserver(paint).observe(box', b)
        f = self.body('syncTabsFade')
        self.assertIn("classList.toggle('fade-r'", f)
        self.assertIn("classList.toggle('fade-l'", f)

    # ── 4. 배포본 동기화 ─────────────────────────────────────
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
