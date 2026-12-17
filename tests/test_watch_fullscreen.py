"""종목 목록 풀스크린 개편 + 끌어서 순서 바꾸기 + 광고 자리 검증.

사용자가 준 트레이딩뷰 모바일 왓치리스트 화면(2026-12-16)에 맞춰
  1) 종목 시트를 화면 전체(100dvh)로 열고, 검색·탭·정렬·닫기(✕)를 위에 모은다.
  2) ▲▼ 대신 ⠿ 핸들(또는 길게 누르기)로 행을 끌어 순서를 바꾸고 localStorage 에 저장한다.
  3) 검색/탭 아래·목록 첫 행 위에 광고 자리(#symAdSlot, 68px)를 둔다 — 닫히지 않고 늘 고정(2026-12-17).
  4) 색 플래그(빨강/파랑/초록/주황/보라/시안/핑크)와 색 필터는 보너스 기능으로 들어 있다.

이 파일은 index.html 의 실제 마크업·함수·CSS 문자열을 확인한다(화면 없이 도는 단위 검사).
"""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class WatchFullScreenTest(unittest.TestCase):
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

    def sheet(self):
        i = self.html.index('id="sheet-watch"')
        return self.html[i - 40:i + 6000]

    # ── 1. 풀스크린 ──────────────────────────────────
    def test_watch_sheet_is_full_screen(self):
        self.assertIn('<div class="sheet full" id="sheet-watch">', self.html)
        css = self.html[self.html.index('  .sheet.full{'):]
        css = css[:css.index('}') + 1]
        self.assertIn('top:0', css)
        self.assertIn('bottom:var(--kb)', css)
        self.assertIn('max-height:none', css)
        self.assertIn('border-radius:0', css)
        # 노치·홈바 안전영역을 지킨다
        self.assertIn('padding-top:env(safe-area-inset-top)', css)
        self.assertIn('html[data-wide] .sheet.full{max-width:720px', self.html)

    def test_header_has_close_button_and_search_above_tabs(self):
        sheet = self.sheet()
        self.assertIn('id="wClose"', sheet)
        self.assertIn('>✕</button>', sheet)
        self.assertIn('data-close', sheet)
        self.assertLess(sheet.index('id="wClose"'), sheet.index('id="wSearch"'))
        # 검색 → 분류 탭 → 둘째 줄(거래소·마켓·정렬) → 광고 → 목록 순서
        order = ['id="wSearch"', 'id="wTabs"', 'id="wFilterRow"', 'id="wSort"',
                 'id="symAdSlot"', 'id="wExt"', 'id="wList"']
        at = [sheet.index(x) for x in order]
        self.assertEqual(at, sorted(at), '검색·탭·정렬·광고·목록 순서가 어긋났습니다')
        # 하단 후원·문의 버튼은 그대로
        self.assertIn('id="donBtn"', sheet)
        self.assertLess(sheet.index('id="wList"'), sheet.index('id="donBtn"'))

    def test_swipe_down_close_still_bound(self):
        # 풀스크린에서도 제목줄(.sh) 끌어내리기 닫기는 그대로 동작한다.
        self.assertIn("document.querySelectorAll('.sheet')", self.html)
        self.assertIn('initSheetSwipe()', self.html)
        self.assertIn("tg.closest('.grab, .sh')", self.html)

    # ── 2. 끌어서 순서 바꾸기 ────────────────────────
    def test_render_watch_uses_drag_handle_instead_of_arrows(self):
        # 줄 하나를 그리는 일은 이제 점진 렌더링 함수(drawWatchRows)가 맡는다.
        ren = self.body('drawWatchRows')
        self.assertIn('data-drag=', ren)
        self.assertIn('⠿', ren)
        self.assertNotIn('data-up=', ren)
        self.assertNotIn('data-down=', ren)
        self.assertNotIn('▲', ren)
        # '지정' 정렬 + 관심 탭 + 검색어 없음일 때만 손잡이를 보여 준다
        self.assertIn("L.watch.manual = isWatch && L.watch.sort === 'manual' && !term;", self.body('renderWatch'))
        self.assertIn('var manual = !!L.watch.manual;', ren)

    def test_drag_engine_functions(self):
        for fn in ('beginDrag', 'dragMoveTo', 'endDrag', 'dragBlockTouch', 'watchReorder',
                   'unsetFloat', 'cancelLongPress', 'onDragMove', 'onDragUp'):
            self.body(fn)
        # 끌고 있는 행은 떠오르고, 빠진 자리는 점선 상자로 남는다
        self.assertIn('.row.floating{', self.html)
        self.assertIn('.row-ph{', self.html)
        # 손가락을 따라오게 하고, 놓으면 끼워 넣는다
        mv = self.body('dragMoveTo')
        self.assertIn("DRG.el.style.top", mv)
        self.assertIn('insertBefore(DRG.ph', mv)
        end = self.body('endDrag')
        self.assertIn('insertBefore(row, ph)', end)
        self.assertIn('watchReorder(order)', end)

    def test_drag_saves_order_and_keeps_hidden_rows(self):
        re = self.body('watchReorder')
        self.assertIn("LSset(WK + m, w)", re)
        self.assertIn('w.o = n + 1', re)
        # 가려진 종목은 원래 자리 순서를 지킨다
        self.assertIn('set[cur[i]] ? visible[k++] : cur[i]', re)

    def test_drag_starts_from_handle_or_long_press(self):
        # ⠿ 핸들은 바로, 행은 360ms 길게 눌러 시작
        i = self.html.index("el.wList.addEventListener('pointerdown'")
        block = self.html[i:i + 1800]
        self.assertIn("tg.closest('[data-drag]')", block)
        self.assertIn('beginDrag(row, ev.clientY)', block)
        self.assertIn('}, 360);', block)
        self.assertIn('bindDragWindow()', block)
        # 시트를 끌어내려 닫는 제스처와 싸우지 않게 터치 이동을 막는다
        self.assertIn("window.addEventListener('touchmove', dragBlockTouch", self.html)
        # 끌고 난 직후의 클릭으로 종목이 열리지 않게
        self.assertIn('Date.now() - DRG.doneAt < 500', self.html)

    # ── 3. 광고 자리 ─────────────────────────────────
    def test_ad_slot_sits_above_the_list(self):
        sheet = self.sheet()
        self.assertIn('id="symAdSlot"', sheet)
        # 광고 자리에는 닫기(✕) 버튼이 없다 — 절대 닫히지 않는다.
        self.assertNotIn('id="symAdClose"', sheet)
        self.assertLess(sheet.index('id="wSort"'), sheet.index('id="symAdSlot"'))
        self.assertLess(sheet.index('id="symAdSlot"'), sheet.index('id="wList"'))
        css = self.html[self.html.index('  .adslot{'):]
        css = css[:css.index('}') + 1]
        self.assertIn('height:68px', css)
        self.assertIn('border-radius:11px', css)
        # 광고 코드·레퍼럴 없이 안내 카드만 (한국 IP 레퍼럴 금지 유지)
        self.assertIn('광고 · 제휴 문의 환영', sheet)
        # 실제 광고 스크립트는 아직 넣지 않는다(주석의 교체 안내만)
        self.assertNotIn('adsbygoogle.js', self.html)
        self.assertNotIn('<ins class="adsbygoogle"', self.html)

    def test_ad_slot_never_closes(self):
        """광고 자리는 하루 숨김도, 닫기 버튼도 없다 — 목록 위 고정 줄로 늘 보인다."""
        self.assertNotIn('symAdClose', self.html)
        self.assertNotIn('adHidden', self.html)
        self.assertNotIn('syncAdSlot', self.html)
        self.assertNotIn("LSset('cc2:adhide'", self.html)
        # 예전에 숨긴 브라우저도 다시 보이게: 저장값을 지우고 hidden 속성을 떼어 낸다
        self.assertIn('function pinAdSlot', self.html)
        self.assertIn("LSdel('cc2:adhide')", self.html)
        self.assertIn('pinAdSlot();', self.html)
        # hidden 이 붙어 있어도 CSS 가 flex 로 다시 보여 준다
        self.assertIn('.adslot[hidden]{display:flex;}', self.html)
        self.assertIn('el.symAdOpen.addEventListener', self.html)
        self.assertIn('el.symAdGo.addEventListener', self.html)
        self.assertIn('el.about.hidden = false;', self.html)

    def test_ad_slot_is_translated_into_four_languages(self):
        sheet = self.sheet()
        self.assertIn('data-en="Ad space · partnerships welcome"', sheet)
        self.assertIn('data-ja="広告枠 · 提携のご相談は歓迎"', sheet)
        for ko in ('광고 · 제휴 문의 환영', '이 자리에 배너가 들어갈 수 있어요', '☕ 만든 사람'):
            self.assertIn("'%s'" % ko, self.html, '번체(ZH) 사전에 %s 가 없습니다' % ko)

    # ── 4. 플래그 ────────────────────────────────────
    def test_flag_colors_and_filter(self):
        flags = self.html[self.html.index('var FLAGS = ['):]
        flags = flags[:flags.index('];')]
        for k in ("k: 'r'", "k: 'b'", "k: 'g'", "k: 'o'", "k: 'p'", "k: 'c'", "k: 'k'"):
            self.assertIn(k, flags)
        self.assertIn('data-fg=', self.body('drawWatchRows'))
        self.assertIn('id="wFlagFilter"', self.html)
        self.assertIn('data-fset=', self.body('openFlagPop'))
        self.assertIn("var FK = 'cc2:fl:'", self.html)
        # 플래그 필터는 목록 거르기에 실제로 쓰인다
        self.assertIn("fw === 'none' ? '' : fw", self.body('renderWatch'))

    def test_flag_strings_in_four_languages(self):
        for fn in ('renderFlagChips', 'openFlagPop'):
            pass
        self.assertIn("t('플래그', 'Flag', 'フラグ', '旗標')", self.html)
        self.assertIn("t('전체', 'All', 'すべて', '全部')", self.html)
        self.assertIn("t('없음', 'None', 'なし', '無')", self.html)

    # ── 5. 배포본 동기화 ─────────────────────────────
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
