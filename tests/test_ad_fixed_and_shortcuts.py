"""광고칸 영구 고정 + 트레이딩뷰식 키보드 단축키 검증 (2026-12-17 사용자 요청).

사용자 요청
  "웹에서 광고칸은 고정이야 없어지지 않게 해줘 꺼지더라"
  "컴퓨터를 사용하니까 트레이딩뷰처럼 키보드 단축키를 사용할 수 있으면 좋겠어, 트레이딩뷰랑 똑같이 적용해줘"

 1) 종목 목록 위 광고 자리(#symAdSlot)
    - 닫기(✕) 버튼(#symAdClose)과 하루 숨김(adHidden / cc2:adhide) 로직을 없앤다.
    - 예전에 숨긴 브라우저에서도 항상 보이게 저장값을 지우고 hidden 속성을 떼어 낸다(pinAdSlot).
    - hidden 이 붙어 있어도 CSS 가 다시 보여 주고(.adslot[hidden]{display:flex}), 목록(.list) 밖
      고정 줄이라 목록을 스크롤해도 그 자리에 남는다.

 2) 키보드 단축키(트레이딩뷰식)
    - 입력칸(INPUT·TEXTAREA·SELECT·contentEditable)에서는 글자를 가로채지 않는다(Esc 만 예외).
    - Alt+T/H/V/F/B/S·Alt+C·Alt+A·Alt+L·Alt+R, Delete, Ctrl+Z/Y, ←→·+/-·↑↓, Space, 1~7, ?, Esc.
    - `?` 안내 창은 KR/EN/JA/TW/ES 다섯 언어로 뜨고, PC 상단 ? 버튼과 '더보기' 메뉴에서도 열린다.

이 파일은 index.html 의 실제 마크업·CSS·함수 본문을 확인한다(화면 없이 도는 단위 검사).
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def js_func_body(html, name):
    """function name(...) { ... } 본문을 괄호 짝으로 잘라 온다."""
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\([^)]*\)\s*{', html)
    if not m:
        raise AssertionError('함수를 찾지 못했습니다: ' + name)
    i = m.end()
    depth = 1
    while i < len(html) and depth:
        c = html[i]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
        elif c in '\'"`':
            q = c
            i += 1
            while i < len(html):
                if html[i] == '\\':
                    i += 2
                    continue
                if html[i] == q:
                    break
                i += 1
        i += 1
    return html[m.end():i - 1]


def block_between(html, start, end):
    i = html.index(start)
    j = html.index(end, i)
    return html[i:j]


class AdSlotAlwaysVisibleTest(unittest.TestCase):
    """목록 위 광고 자리는 닫히지도, 하루 숨겨지지도 않는다."""

    def setUp(self):
        self.html = read(INDEX)

    def sheet_watch(self):
        return block_between(self.html, 'id="sheet-watch"', 'id="wFlagPop"')

    def test_no_close_button_anywhere(self):
        self.assertNotIn('symAdClose', self.html, '광고 자리 닫기(✕) 버튼이 남아 있습니다')
        self.assertNotIn('class="adx"', self.html)

    def test_no_day_hide_logic(self):
        self.assertNotIn('adHidden', self.html, 'adHidden() 숨김 로직이 남아 있습니다')
        self.assertNotIn('adDayKey', self.html)
        self.assertNotIn("LSset('cc2:adhide'", self.html, '하루 숨김 저장이 남아 있습니다')
        self.assertIn('function pinAdSlot', self.html)

    def test_pin_ad_slot_clears_old_hidden_state(self):
        body = js_func_body(self.html, 'pinAdSlot')
        self.assertIn("LSdel('cc2:adhide')", body, '예전에 숨긴 브라우저의 저장값을 지워야 합니다')
        self.assertIn('el.symAdSlot.hidden = false', body)
        self.assertIn("el.symAdSlot.removeAttribute('hidden')", body)
        # 시작할 때(광고 자리 이벤트 묶음에서) 실제로 부른다
        self.assertIn('pinAdSlot();', self.html)
        self.assertIn('if (el.symAdSlot) {\n      pinAdSlot();', self.html)

    def test_css_shows_slot_even_with_hidden_attribute(self):
        self.assertIn('.adslot[hidden]{display:flex;}', self.html)
        css = self.html[self.html.index('  .adslot{'):]
        css = css[:css.index('}') + 1]
        self.assertIn('height:68px', css)
        self.assertIn('flex:0 0 auto', css, '목록과 함께 줄어들지 않는 고정 줄이어야 합니다')

    def test_slot_is_a_fixed_row_above_the_scrolling_list(self):
        sheet = self.sheet_watch()
        self.assertIn('id="symAdSlot"', sheet)
        self.assertLess(sheet.index('id="symAdSlot"'), sheet.index('id="wList"'))
        # 목록 스크롤 상자(#wList, .list) 안에 들어 있으면 스크롤과 함께 사라진다 — 밖이어야 한다
        list_open = sheet.index('class="list" id="wList"')
        self.assertGreater(list_open, sheet.index('id="symAdSlot"'))

    def test_ad_card_still_opens_inquiry_and_about(self):
        self.assertIn('el.symAdOpen.addEventListener', self.html)
        self.assertIn('el.symAdGo.addEventListener', self.html)
        self.assertIn("openInquiry('ad')", self.html)
        self.assertIn('el.about.hidden = false;', self.html)
        # 광고 코드·레퍼럴 스크립트는 여전히 넣지 않는다
        self.assertNotIn('adsbygoogle.js', self.html)

    def test_ad_slot_keeps_five_language_attributes(self):
        sheet = self.sheet_watch()
        self.assertIn('data-en="Ad space · partnerships welcome"', sheet)
        self.assertIn('data-ja="広告枠 · 提携のご相談は歓迎"', sheet)
        for ko in ('광고 · 제휴 문의 환영', '이 자리에 배너가 들어갈 수 있어요', '☕ 만든 사람'):
            self.assertIn("'%s'" % ko, self.html, '번체·스페인어 사전에 %s 가 없습니다' % ko)


class ShortcutKeysTest(unittest.TestCase):
    """트레이딩뷰식 키보드 단축키."""

    def setUp(self):
        self.html = read(INDEX)

    def kb(self):
        return js_func_body(self.html, 'shortcutKey')

    # ── 입력칸 보호 ─────────────────────────────────
    def test_typing_fields_are_protected(self):
        body = js_func_body(self.html, 'kbTyping')
        for tag in ("'INPUT'", "'TEXTAREA'", "'SELECT'"):
            self.assertIn(tag, body)
        self.assertIn('isContentEditable', body)
        # 입력 중에는 Esc 로 창만 닫고 나머지 단축키는 쉰다
        kb = self.kb()
        self.assertIn('var typing = kbTyping(ev.target) || kbTyping(document.activeElement);', kb)
        self.assertIn('if (typing) {', kb)
        self.assertIn("if (key === 'Escape' || key === 'Esc') kbEscape();", kb)
        # 한글 조합 중에는 건드리지 않는다
        self.assertIn('ev.isComposing', kb)

    def test_modal_or_sheet_open_yields_to_escape_only(self):
        kb = self.kb()
        self.assertIn('if (kbOpenModal() || document.body.dataset.sheet) {', kb)
        self.assertIn('ev.preventDefault(); kbEscape();', kb)
        # 열려 있는 그 창을 여는 키는 다시 누르면 닫힌다(? 안내창·fx 창)
        self.assertIn("if (kbModalOpen() && (key === '?' || (key === '/' && ev.shiftKey))) { ev.preventDefault(); closeShortcuts(); return; }", kb)
        self.assertIn("if (openSheetId === 'sheet-fx' && key === '/' && !ev.shiftKey) { ev.preventDefault(); kbFxToggle(); return; }", kb)

    # ── Alt 조합(브라우저 기본 동작 막기) ─────────────
    def test_alt_tools_and_prevent_default(self):
        kb = self.kb()
        self.assertIn('if (alt && !ctrl) {', kb)
        self.assertIn("var tools = { t: 'trend', h: 'hline', v: 'vline', f: 'fib', b: 'rr_long', s: 'rr_short' };", kb)
        # Alt+T·Alt+H·Alt+F 등은 브라우저 메뉴와 겹치므로 확실히 막는다
        self.assertIn('ev.preventDefault();\n        setTool(tools[L1]);', kb)
        for act in ("if (L1 === 'c')", "if (L1 === 'a')", "if (L1 === 'l')", "if (L1 === 'r')"):
            self.assertIn(act, kb)
        self.assertIn("if (L1 === 'a') { ev.preventDefault(); kbAlertToggle(); return; }", kb)
        self.assertIn("if (L1 === 'l') { ev.preventDefault(); setLogMode(!S.log); return; }", kb)
        self.assertIn("if (L1 === 'r') { ev.preventDefault(); homeView(); return; }", kb)

    def test_alt_letter_survives_macos_option_key(self):
        body = js_func_body(self.html, 'kbAltLetter')
        self.assertIn("if (/^Key[A-Za-z]$/.test(c)) return c.charAt(3).toLowerCase();", body)

    def test_reserved_alt_tools_are_mapped_to_real_chartping_tools(self):
        tools = block_between(self.html, 'var TOOL_DEF = {', 'function toolName')
        for k in ('trend', 'hline', 'vline', 'fib', 'rr_long', 'rr_short', 'cursor'):
            self.assertIn(k + ':', tools)

    # ── 지표·알림·로그·리셋 ─────────────────────────
    def test_slash_opens_indicator_sheet(self):
        kb = self.kb()
        self.assertIn("if (key === '/') { ev.preventDefault(); kbFxToggle(); return; }", kb)
        body = js_func_body(self.html, 'kbFxToggle')
        self.assertIn("document.body.dataset.sheet === 'sheet-fx'", body)
        self.assertIn('openSheet(\'sheet-fx\')', body)
        self.assertIn('renderFx();', body)
        alert = js_func_body(self.html, 'kbAlertToggle')
        self.assertIn('openAlertSheet(null)', alert)

    # ── 삭제·실행취소·다시 실행 ─────────────────────
    def test_delete_and_undo_redo(self):
        kb = self.kb()
        self.assertIn("if (key === 'Delete' || key === 'Backspace') { ev.preventDefault(); kbDeleteSel(); return; }", kb)
        self.assertIn('if (ctrl) {', kb)
        self.assertIn("if (ck === 'z') { ev.preventDefault(); if (ev.shiftKey) redoLast(); else undoLast(); return; }", kb)
        self.assertIn("if (ck === 'y') { ev.preventDefault(); redoLast(); return; }", kb)
        self.assertIn('var redoStack = [];', self.html)
        self.assertIn('function redoLast', self.html)
        self.assertIn("redoStack.push({ op: 'del', id: a.d.id });", self.html)
        self.assertIn("redoStack.push({ op: 'add', d: d, i: i });", self.html)
        self.assertIn("redoStack.push({ op: 'wipe', items: a.items.slice() });", self.html)
        # 새로 그리면 다시 실행 갈래는 사라진다
        self.assertIn('if (!redoBusy) redoStack = [];', self.html)
        # 잠금 중에는 Delete 를 막는다
        self.assertIn('if (S.lockAll) {', js_func_body(self.html, 'kbDeleteSel'))

    # ── 이동·확대 ─────────────────────────────────
    def test_arrows_and_zoom(self):
        kb = self.kb()
        self.assertIn("if (key === 'ArrowLeft') { ev.preventDefault(); kbPan(-1); return; }", kb)
        self.assertIn("if (key === 'ArrowRight') { ev.preventDefault(); kbPan(1); return; }", kb)
        self.assertIn("if (key === 'ArrowUp' || key === '+' || key === '=') { ev.preventDefault(); kbZoom(true); return; }", kb)
        self.assertIn("if (key === 'ArrowDown' || key === '-' || key === '_') { ev.preventDefault(); kbZoom(false); return; }", kb)
        pan = js_func_body(self.html, 'kbPan')
        self.assertIn('kbRange(', pan)
        zoom = js_func_body(self.html, 'kbZoom')
        self.assertIn('if (nw < 6 || nw > 3000) return null;', zoom)
        rng = js_func_body(self.html, 'kbRange')
        self.assertIn('applyPaneLogicalRangeFor(p, nr)', rng, '분할 화면에서도 고른 칸의 구간을 옮겨야 합니다')

    # ── 종목·시간봉 ────────────────────────────────
    def test_space_moves_to_next_symbol(self):
        kb = self.kb()
        self.assertIn("if (key === ' ' || key === 'Spacebar') {", kb)
        self.assertIn('kbNextSymbol();', kb)
        body = js_func_body(self.html, 'kbNextSymbol')
        self.assertIn('L.watch.view', body, '목록(정렬된 순서) 기준 다음 종목')
        self.assertIn('watchArr()', body, '목록이 없으면 관심종목 기준')
        self.assertIn('paneSetMarket(SPL.act, nx)', body, '분할 화면에서는 고른 칸의 종목을 바꾼다')

    def test_digits_switch_timeframe(self):
        kb = self.kb()
        self.assertIn("var KB_TF = ['1m', '5m', '15m', '1h', '4h', '1d', '1w'];", self.html)
        self.assertIn("if (key.length === 1 && key >= '1' && key <= '7') {", kb)
        self.assertIn('var tf = KB_TF[Number(key) - 1];', kb)
        tfs = block_between(self.html, 'var TFSEC = {', '};')
        for k in ('1m', '5m', '15m', '1h', '4h', '1d', '1w'):
            self.assertIn("'%s'" % k, tfs)

    def test_letter_typing_opens_search_with_first_char(self):
        kb = self.kb()
        self.assertIn('if (kbLetterChar(key)) {', kb)
        self.assertIn('openSymbolSheet(key);', kb)
        body = js_func_body(self.html, 'openSymbolSheet')
        self.assertIn('el.wSearch.value = String(seed);', body)
        self.assertIn("el.wSearch.dispatchEvent(new Event('input'))", body)
        self.assertIn('el.wSearch.focus()', body)
        self.assertIn("L.watch.tab = seeded ? 'all'", body, '글자로 찾을 때는 전체 종목에서 검색')
        letter = js_func_body(self.html, 'kbLetterChar')
        self.assertIn('if (/[a-zA-Z]/.test(k)) return true;', letter)
        self.assertIn('0x3131', letter, '한글 자모 키도 받는다')
        self.assertIn('0xAC00', letter)

    # ── Escape ────────────────────────────────────
    def test_escape_closes_topmost_thing_first(self):
        kb = self.kb()
        self.assertIn("if (key === 'Escape' || key === 'Esc') { ev.preventDefault(); kbEscape(); return; }", kb)
        esc = js_func_body(self.html, 'kbEscape')
        self.assertLess(esc.index('closeShortcuts()'), esc.index('kbOpenModal()'))
        self.assertLess(esc.index('closeSheets()'), esc.index("setTool('cursor')"))
        self.assertLess(esc.index("setTool('cursor')"), esc.index('selectDraw(null)'))
        self.assertIn("if (m.id === 'modal-text')", esc)
        self.assertIn('closeInquiry()', esc)


class ShortcutHelpModalTest(unittest.TestCase):
    """`?` 단축키 안내 창 — 다섯 언어 + PC/모바일에서 열 수 있는 입구."""

    def setUp(self):
        self.html = read(INDEX)

    def test_modal_markup_and_buttons_exist(self):
        self.assertIn('id="modal-shortcuts"', self.html)
        self.assertIn('id="kbdBody"', self.html)
        self.assertIn('id="kbdClose"', self.html)
        self.assertIn('id="kbdBtn"', self.html, 'PC 상단 ? 버튼')
        self.assertIn('id="moreKeys"', self.html, '더보기 메뉴의 키보드 단축키 항목')
        css = block_between(self.html, '  .kbd-md{', '  /* 광고·제휴 문의 창 */')
        self.assertIn('.kbd-body{', css)
        self.assertIn('.kbd-row kbd{', css)
        self.assertIn('html[data-wide] .ic.kbdic{display:grid;}', css, '? 버튼은 PC(넓은 화면)에서 보인다')

    def test_question_mark_toggles_the_modal(self):
        kb = js_func_body(self.html, 'shortcutKey')
        # Shift+/ 가 '?' 로 오지 않고 '/' + shiftKey 로 오는 브라우저도 있다
        self.assertIn("if (key === '?' || (key === '/' && ev.shiftKey)) { ev.preventDefault(); toggleShortcuts(); return; }", kb)
        self.assertIn("if (key === '/') { ev.preventDefault(); kbFxToggle(); return; }", kb)
        tog = js_func_body(self.html, 'toggleShortcuts')
        self.assertIn('if (kbModalOpen()) closeShortcuts(); else openShortcuts();', tog)

    def test_modal_lists_every_shortcut(self):
        body = js_func_body(self.html, 'renderShortcutModal')
        for k in ("['/']", "['Alt + A']", "['Alt + L']", "['Alt + T']", "['Alt + H']", "['Alt + V']",
                  "['Alt + F']", "['Alt + B']", "['Alt + S']", "['Alt + C']", "['Alt + R']",
                  "['Delete', 'Backspace']", "['Ctrl + Z', '⌘ + Z']", "['Ctrl + Y', 'Ctrl + Shift + Z', '⌘ + Shift + Z']",
                  "['←', '→']", "['+', '=', '↑']", "['-', '↓']", "['Esc']", "['Space']", "['?']"):
            self.assertIn(k, body, '안내 창에 %s 가 없습니다' % k)
        self.assertIn("'1', '2', '3', '4', '5', '6', '7'", body)

    def test_modal_is_translated_five_ways(self):
        body = js_func_body(self.html, 'renderShortcutModal')
        for s in ('Open / close the indicators window',            # EN
                  'インジケーター(fx)を開く・閉じる',                  # JA
                  '開啟／關閉指標(fx)',                                # TW
                  'Abrir / cerrar indicadores (fx)',                # ES
                  '지표(fx) 창 열기·닫기'):                            # KR
            self.assertIn(s, body)
        # 각 줄은 t(한국어, 영어, 일본어, 번체, 스페인어) 다섯 인자를 준다
        self.assertIn("t('지표 · 알림', 'Indicators & alerts', 'インジケーター・アラート', '指標與警報', 'Indicadores y alertas')", body)
        self.assertIn("t('종목 · 시간봉', 'Symbols & timeframes', '銘柄・時間足', '標的與週期', 'Símbolos e intervalos')", body)

    def test_modal_opens_from_button_and_more_menu(self):
        body = js_func_body(self.html, 'installShortcuts')
        self.assertIn("document.addEventListener('keydown', shortcutKey);", body)
        self.assertIn('el.kbdBtn.addEventListener', body)
        self.assertIn('el.moreKeys.addEventListener', body)
        self.assertIn('closeSheets();\n      openShortcuts();', body)
        self.assertIn('el.kbdClose.addEventListener', body)
        # 시작할 때 단축키를 붙인다
        self.assertIn('installShortcuts();', self.html)

    def test_help_strings_have_all_dictionaries(self):
        for s in ("'키보드 단축키'", "'키보드 단축키 안내'", "'키보드 단축키 (?)'"):
            self.assertEqual(self.html.count(s + ':'), 3, '%s 가 JA·ZH·ES 사전 세 곳에 있어야 합니다' % s)


if __name__ == '__main__':
    unittest.main()
