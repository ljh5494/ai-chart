"""종목 서랍 — 등락률 정렬 토글(↓/↑/해제)과 둘째 줄 재구성 테스트.

2026-12-17 지시:
  1) 등락률 버튼을 한 번 누르면 ↓(많이 오른 순), 한 번 더 누르면 ↑(많이 떨어진 순),
     또 누르면 정렬 해제(지정 순서/거래대금) — 버튼에 화살표가 보이게. 5개 언어.
  2) 상단 회색 막대 4줄을 2줄로: ① 카테고리 탭(숫자 없이) ② [거래소▾][마켓▾] + 정렬.

JS 를 실행할 수 없으므로 화면 구조·코드 표식으로 확인한다(다른 UI 테스트와 같은 방식).
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "index.html")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


HTML = read(INDEX)


def body(name):
    """function name( ... ) { ... } 본문(중괄호 균형)."""
    i = HTML.index("function " + name + "(")
    j = HTML.index("{", i)
    depth = 0
    for k in range(j, len(HTML)):
        if HTML[k] == "{":
            depth += 1
        elif HTML[k] == "}":
            depth -= 1
            if depth == 0:
                return HTML[i:k + 1]
    raise AssertionError("함수 끝을 찾지 못했습니다: " + name)


class SortToggleTest(unittest.TestCase):
    def test_sort_row_has_three_sorts_and_no_manual_button(self):
        seg = HTML[HTML.index('id="wSort"'):]
        seg = seg[:seg.index("</div>")]
        for v in ("chg", "vol", "name"):
            self.assertIn('data-sort="%s"' % v, seg)
        # '지정' 버튼은 뺐다 — 등락률을 세 번 누르면 지정 순서로 돌아온다.
        self.assertNotIn('data-sort="manual"', HTML)

    def test_change_button_cycles_desc_asc_off(self):
        h = HTML[HTML.index("el.wSort.addEventListener('click'"):]
        h = h[:h.index("    });")]
        self.assertIn("if (L.watch.sort !== 'chg') {", h)
        self.assertIn("L.watch.sort = 'chg';", h)
        self.assertIn("L.watch.dir = 'desc';", h)
        self.assertIn("} else if (L.watch.dir !== 'asc') {", h)
        self.assertIn("L.watch.dir = 'asc';", h)
        # 세 번째 누름 — 관심 탭은 지정 순서, 다른 탭은 거래대금 순으로 되돌린다
        self.assertIn("(L.watch.tab === 'watch') ? 'manual' : 'vol'", h)
        # 방향을 바꿀 때마다 화면과 목록을 다시 그린다
        self.assertIn("syncWatchChips();", h)
        self.assertIn("renderWatch();", h)

    def test_sort_button_shows_arrow(self):
        sc = body("syncWatchChips")
        self.assertIn("var arrow = (L.watch.sort === 'chg' && L.watch.dir === 'asc') ? '↑' : '↓';", sc)
        self.assertIn("' ' + arrow", sc)
        self.assertIn("aria-label", sc)

    def test_sorting_respects_direction_and_keeps_nulls_last(self):
        r = body("renderWatch")
        self.assertIn("var chgDir = L.watch.dir === 'asc' ? 1 : -1;", r)
        self.assertIn("return chgDir * (ra - rb);", r)
        # 시세가 없는 줄은 어느 방향이든 뒤로
        self.assertIn("if (ra === null) return 1;", r)
        self.assertIn("if (rb === null) return -1;", r)

    def test_default_direction_is_descending(self):
        self.assertIn("sort: 'manual', dir: 'desc'", HTML)

    def test_toast_explains_each_state_in_five_languages(self):
        for token in ("정렬 해제 — 지정한 순서로 돌아갔어요",
                      "Sort cleared — back to your own order",
                      "並び替え解除 — 指定した順に戻りました",
                      "取消排序 — 回到自訂順序",
                      "Orden cancelado — vuelve a tu orden",
                      "등락률 ↓ — 많이 오른 순",
                      "Change ↓ — biggest rise first",
                      "変動率 ↓ — 上昇の大きい順",
                      "漲跌 ↓ — 漲最多的在前",
                      "Cambio ↓ — mayores subidas",
                      "등락률 ↑ — 많이 떨어진 순",
                      "Change ↑ — biggest drop first",
                      "変動率 ↑ — 下落の大きい順",
                      "漲跌 ↑ — 跌最多的在前",
                      "Cambio ↑ — mayores caídas"):
            self.assertIn(token, HTML)

    def test_change_label_translated_in_five_languages(self):
        self.assertIn("t('등락률', 'Change', '変動率', '漲跌', 'Cambio')", HTML)


class TwoRowLayoutTest(unittest.TestCase):
    def sheet(self):
        s = HTML[HTML.index('id="sheet-watch"'):]
        return s[:s.index('id="wList"')]

    def test_first_row_is_category_tabs_without_counts(self):
        sheet = self.sheet()
        tabs = sheet[sheet.index('id="wTabs"'):]
        tabs = tabs[:tabs.index("</div>")]
        for tab in ("watch", "all", "crypto", "us", "kr", "jp", "tw", "es", "idx"):
            self.assertIn('data-tab="%s"' % tab, tabs)
        self.assertNotIn('class="n"', tabs)
        self.assertNotIn("data-cnt", tabs)
        self.assertNotIn('id="wCnt"', tabs)

    def test_second_row_has_exchange_market_and_sort(self):
        sheet = self.sheet()
        row = sheet[sheet.index('id="wFilterRow"'):]
        row = row[:row.index("id=\"wSort\"") + 400]
        self.assertIn('id="wExSel"', row)
        self.assertIn('id="wQSel"', row)
        self.assertIn('id="wSort"', row)
        self.assertIn("<select", row)
        # 마켓 드롭다운 항목
        for q in ("ALL", "USDT", "USDC"):
            self.assertIn('value="%s"' % q, row)

    def test_exchange_select_lists_every_exchange(self):
        r = body("renderExChips")
        self.assertIn("EX_LIST.forEach", r)
        self.assertIn("el.wExSel.innerHTML", r)
        self.assertIn("value=\"ALL\"", r)

    def test_filters_use_change_events(self):
        self.assertIn("el.wExSel.addEventListener('change'", HTML)
        self.assertIn("el.wQSel.addEventListener('change'", HTML)
        self.assertIn("setWatchEx(el.wExSel.value)", HTML)
        self.assertIn("L.watch.q = el.wQSel.value || 'ALL';", HTML)

    def test_stock_tabs_hide_both_dropdowns(self):
        sc = body("syncWatchChips")
        self.assertIn("el.wQSel.hidden = onlyStock;", sc)
        self.assertIn("el.wExSel.hidden = onlyStock;", sc)
        self.assertIn("if (!onlyStock) renderExChips();", sc)

    def test_select_styles_are_compact(self):
        css = HTML[HTML.index(".wsel{"):]
        css = css[:css.index("}")]
        self.assertIn("appearance:none", css)
        self.assertIn("max-width:34%", css)
        self.assertIn("background-image:url(", css)
        self.assertIn(".wrow.wfilters #wSort{flex:0 0 auto;margin-left:auto;}", HTML)

    def test_old_four_row_blocks_are_gone(self):
        for gone in ('id="wQuoteRow"', 'id="wExRow"', 'id="wQuote"'):
            self.assertNotIn(gone, HTML)

    def test_counts_no_longer_written_by_js(self):
        self.assertNotIn("el.wCnt.textContent", HTML)
        self.assertNotIn("el.wAll.textContent", HTML)


if __name__ == "__main__":
    unittest.main()
