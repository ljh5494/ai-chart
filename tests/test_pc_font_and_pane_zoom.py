"""PC 화면 두 가지 제보 수정 검증 — 2026-12-17.

이종혁 님이 Windows PC 브라우저에서 직접 보며 제보한 두 가지:

  1) "글자체가 너무 얇고 옛날 컴퓨터 글자체 같다"
     — 웹폰트(Pretendard)를 실제로 불러오고, Windows 의 맑은 고딕·굴림 폴백 대신 같은 모양으로 그린다.
       예전에는 숫자·기호 자리에 로드하지 않는 "JetBrains Mono" 를 적어 두어 Windows 에서
       굴림/Consolas 로 떨어졌다. 숫자는 tabular-nums 로 폭을 고정하고, 본문 기본 무게를 살짝 올린다.

  2) "분할해서 볼때 각각 클로즈업이 안돼 다같이 움직여"
     — 같은 시간봉이면 무조건 칸끼리 확대·이동을 맞추던 것을 기본 OFF 로 바꾼다. 각 칸이 따로
       줌·패닝되고, 화면 배치 시트의 스위치('줌·이동 같이 움직이기', 기본 OFF)로만 함께 움직인다.

화면 없이 index.html 의 실제 문자열·함수 본문을 확인한다(네트워크는 부르지 않는다).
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


def css_block(html, selector_line):
    """한 CSS 규칙(선택자 줄부터 닫는 중괄호까지)을 그대로 돌려준다."""
    i = html.index(selector_line)
    j = html.index('{', i)
    depth = 0
    for k in range(j, len(html)):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
    raise AssertionError('CSS 규칙을 찾지 못함: %s' % selector_line)


class PcFontTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 1. Pretendard 웹폰트를 실제로 불러온다 ─────────────────────────
    def test_pretendard_web_font_is_linked(self):
        self.assertIn('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/', self.html)
        self.assertIn('pretendardvariable-dynamic-subset.css', self.html)
        self.assertIn('<link rel="preconnect" href="https://cdn.jsdelivr.net"', self.html)
        # <link> 는 head 안, 화면 스타일보다 앞에 둔다(FOUC·깜빡임 방지)
        head_end = self.html.index('</head>')
        self.assertLess(self.html.index('pretendardvariable-dynamic-subset.css'), head_end)

    def test_font_stacks_start_with_pretendard_and_fall_back_on_windows(self):
        root = css_block(self.html, '  :root{')
        self.assertIn('--font-ui:', root)
        self.assertIn('--font-num:', root)
        ui = re.search(r'--font-ui:([^;]+);', root).group(1)
        num = re.search(r'--font-num:([^;]+);', root).group(1)
        for stack in (ui, num):
            self.assertTrue(stack.startswith('"Pretendard Variable"'), stack)   # 파일에 있는 이름 그대로
            self.assertIn('Pretendard', stack)
        # CDN 이 막혀도 Windows 에서 굴림으로 떨어지지 않게 맑은 고딕을 폴백에 둔다
        self.assertIn('"Malgun Gothic"', ui)
        self.assertIn('"맑은 고딕"', ui)
        self.assertTrue(ui.rstrip().endswith('sans-serif'), ui)

    def test_body_uses_variable_font_and_readable_weight(self):
        b = css_block(self.html, '  html,body{')
        self.assertIn('font-family:var(--font-ui)', b)
        self.assertIn('font-weight:450', b)                      # 400 은 Windows 에서 얇아 보였다
        self.assertIn('font-variant-numeric:tabular-nums', b)     # 숫자 폭 고정
        self.assertIn('-webkit-font-smoothing:antialiased', b)
        self.assertIn('-moz-osx-font-smoothing:grayscale', b)
        self.assertIn('text-rendering:optimizeLegibility', b)

    def test_no_unloaded_jetbrains_mono_stack_left(self):
        # 로드하지 않는 폰트를 1순위로 적어 두면 Windows 에서 monospace(굴림·Consolas)로 떨어진다.
        self.assertNotIn('"JetBrains Mono",monospace', self.html)
        self.assertNotIn('"JetBrains Mono", monospace', self.html)
        self.assertNotIn('font-family:"JetBrains Mono"', self.html)
        self.assertIn('.mono{font-family:var(--font-num)', self.html)
        # 숫자 자리(.mono 등)는 공용 변수를 쓴다
        self.assertGreaterEqual(self.html.count('font-family:var(--font-num)'), 40)

    def test_chart_axis_font_matches_page_font(self):
        b = body(self.html, 'chartOpts')
        self.assertIn('fontFamily:', b)
        self.assertIn('"Pretendard Variable"', b)
        self.assertIn('"Malgun Gothic"', b)      # 웹폰트가 막힌 Windows 에서도 같은 계열
        self.assertNotIn('"JetBrains Mono"', b)
        # 캔버스에 직접 쓰는 글씨(워터마크·배지·공유 카드)도 같은 폰트로 — 로드하지 않는 폰트를 앞세우지 않는다.
        self.assertNotIn('"JetBrains Mono",', self.html)

    def test_font_load_does_not_break_when_cdn_blocked(self):
        # 막혀도 화면이 멈추지 않도록 스크립트로 기다리지 않고 CSS 링크만 둔다(font-display: swap).
        head = self.html[:self.html.index('</head>')]
        self.assertNotIn('document.fonts.ready.then(block', head)
        self.assertIn('font-family:var(--font-ui)', self.html)

    def test_no_css_font_size_below_12px(self):
        # 기존 규칙 유지 확인(폰트를 손대다 작은 글씨가 늘지 않게)
        css = self.html[self.html.index('<style>'):self.html.index('</style>')]
        sizes = [float(x) for x in re.findall(r'font-size\s*:\s*(\d+(?:\.\d+)?)px', css)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 12)


class PaneIndependentZoomTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 2. 분할 화면 — 칸마다 따로 클로즈업이 기본 ─────────────────────
    def test_state_defaults_to_independent_zoom(self):
        self.assertIn('syncRange: false', self.html)
        si = body(self.html, 'splitInit')
        self.assertIn('SPL.syncRange = (st.syncRange === true);', si)   # 저장값이 true 일 때만 같이

    def test_setting_is_saved_and_restored(self):
        sv = body(self.html, 'splitSave')
        self.assertIn('syncRange: SPL.syncRange', sv)
        self.assertIn('v: 2,', sv)

    def test_zoom_sync_helper_and_gates(self):
        self.assertIn('function paneZoomSyncOn() { return !!(SPL.on && SPL.syncRange); }', self.html)
        bc = body(self.html, 'bindCoreChart')
        # 다른 칸으로 범위를 넘기는 유일한 통로가 이 스위치로 막혀 있어야 한다
        self.assertIn('if (paneZoomSyncOn() && panesSameTf())', bc)
        self.assertIn('syncSameTfRangeToOther(p, r, tr)', bc)
        self.assertNotIn('if (SPL.on && panesSameTf())', bc)
        # 칸 안(가격·RSI·MACD)의 정렬은 스위치와 무관하게 그대로 — 한 칸의 패널은 늘 같이 움직인다
        self.assertIn("['price', 'rsi', 'macd']", bc)
        self.assertIn('p._progRange', bc)

    def test_pane_load_does_not_drag_other_panes(self):
        b = body(self.html, 'paneLoad')
        self.assertIn('if (paneZoomSyncOn()) syncSameTfRangeToOther(p, defR);', b)
        self.assertIn('if (paneZoomSyncOn()) syncSameTfRangeToOther(p, vr);', b)
        ls = body(self.html, 'loadSeries')
        self.assertIn('if (curP && paneZoomSyncOn()) syncSameTfRangeToOther(curP, finalR);', ls)

    def test_pane_switch_restores_its_own_view(self):
        pa = body(self.html, 'paneActivate')
        self.assertIn('if (to.view && !(paneZoomSyncOn() && panesSameTf()))', pa)
        self.assertTrue(pa.index('setVisibleLogicalRange(to.view)') < pa.index('loadSeries(false)'))

    def test_layout_sheet_has_zoom_toggle_off_by_default(self):
        self.assertIn('id="layRangeSync"', self.html)
        sheet = self.html[self.html.index('id="sheet-layout"'):]
        row = sheet[:sheet.index('빠른 묶음')]
        self.assertIn('role="switch"', row)
        self.assertIn('aria-checked="false"', row)          # 기본 OFF
        self.assertIn('줌·이동 같이 움직이기', row)
        self.assertIn('data-en="Link zoom &amp; pan"', row)  # 영어·일본어 화면도 같은 자리
        self.assertIn('data-ja="拡大・移動を連動"', row)

    def test_toggle_click_flips_state_and_persists(self):
        m = re.search(r"var layRangeSync = \$\('layRangeSync'\);.*?\n    if \(\$\('layBtcEth'\)\)", self.html, re.S)
        self.assertIsNotNone(m)
        h = m.group(0)
        self.assertIn('SPL.syncRange = !SPL.syncRange;', h)
        self.assertIn('splitSave();', h)
        self.assertIn('splitPaint();', h)
        self.assertIn('toast(', h)

    def test_paint_reflects_switch_state(self):
        p = body(self.html, 'splitPaint')
        self.assertIn("$('layRangeSync')", p)
        self.assertIn("setAttribute('aria-checked', SPL.syncRange ? 'true' : 'false')", p)

    def test_crosshair_and_timeframe_link_untouched(self):
        # 십자선 동기화·시간봉 같이 바꾸기는 예전 기본값 그대로 둔다(이번 제보와 무관).
        self.assertIn('crossSync', self.html)
        self.assertIn('if (SPL.on && SPL.syncTf)', self.html)
        self.assertIn('SPL.syncTf = (st.v >= 2) ? (st.syncTf === true) : false;', self.html)

    def test_layout_sheet_notes_explain_independent_zoom(self):
        sheet = self.html[self.html.index('id="sheet-layout"'):]
        self.assertIn('분할 화면의 각 칸은 기본이', sheet)
        self.assertIn('줌·이동 같이 움직이기', sheet)


if __name__ == '__main__':
    unittest.main()
