"""종목 목록 4열 정렬 헤더 (2026-12-24) 검증.

사용자가 보낸 참고 이미지 스타일:
  자산명 ⬍ | 현재가 ⬍ | 전일(24H) · 변동 ⬍ | 거래금액 ⬍
  · 목록(#wList) 바로 위 고정 헤더(#wSortHdr) — 예전 둘째 줄의 정렬 버튼(#wSort)은 화면에서만 숨김
  · 헤더와 각 행(.row.w4)이 같은 CSS 그리드 열 폭(--wpx·--wch·--wvol)을 써서 열이 수직으로 맞는다
  · 각 열을 누르면 그 기준으로 정렬, 같은 열을 다시 누르면 내림차순 ↔ 오름차순
  · 값이 없는 행은 어느 방향이든 맨 뒤 / 등락률 기준은 코인 24H·주식 전일

JS 를 실행할 수 없으므로 화면 구조·코드 표식으로 확인한다(다른 UI 테스트와 같은 방식).
"""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(ROOT, "..", "..", "..", "web-chart", "index.html")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


HTML = read(INDEX)


def body(name):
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


class SortHeaderMarkupTest(unittest.TestCase):
    def test_header_sits_right_above_list(self):
        sheet = HTML[HTML.index('id="sheet-watch"'):]
        self.assertIn('id="wSortHdr"', sheet)
        self.assertIn('class="wsorthd" id="wSortHdr"', sheet)
        self.assertLess(sheet.index('id="wExt"'), sheet.index('id="wSortHdr"'))
        self.assertLess(sheet.index('id="wSortHdr"'), sheet.index('id="wList"'))
        # 목록 스크롤 상자 밖에 있어야 스크롤과 함께 사라지지 않는다
        self.assertLess(sheet.index('id="wSortHdr"'), sheet.index('class="list" id="wList"'))

    def test_old_sort_buttons_are_hidden_not_removed(self):
        # 기존 id·버튼은 남겨 두고 화면에서만 숨긴다(기존 상태·테스트 호환)
        self.assertIn("#wSort{display:none;}", HTML)
        self.assertIn(".wrow.wfilters #wSort{flex:0 0 auto;margin-left:auto;}", HTML)
        seg = HTML[HTML.index('id="wSort"'):]
        seg = seg[:seg.index("</div>")]
        for v in ("chg", "vol", "name"):
            self.assertIn('data-sort="%s"' % v, seg)

    def test_header_columns_are_the_four_columns(self):
        fn = body("renderSortHeader")
        for key in ("name", "price", "chg", "vol"):
            self.assertIn("k: '%s'" % key, fn)
        self.assertIn('data-wsort="', fn)
        self.assertIn('class="ws-ic"', fn)
        # 위/아래 두 셰브론을 따로 그려 성 방향만 진하게
        self.assertIn('class="u"', fn)
        self.assertIn('class="d"', fn)
        self.assertIn("' on ' + dir", fn)
        self.assertIn("aria-sort=", fn)

    def test_chevron_active_direction_css(self):
        self.assertIn(".wsorthd .wshb.on.asc .ws-ic .u{opacity:1;}", HTML)
        self.assertIn(".wsorthd .wshb.on.desc .ws-ic .d{opacity:1;}", HTML)
        self.assertIn(".wsorthd .ws-ic .u,.wsorthd .ws-ic .d{fill:currentColor;opacity:.28;}", HTML)
        # 라이트 테마에서도 변수 대신 옅은 회색 바·진한 활성 글자
        self.assertIn('html[data-theme="light"] .wsorthd{background:rgba(19,23,34,.05);}', HTML)
        self.assertIn('html[data-theme="light"] .wsorthd .wshb.on{color:#131722;}', HTML)

    def test_header_and_row_share_grid_columns(self):
        self.assertIn("#sheet-watch{--wpx:76px;--wch:84px;--wvol:64px;--wgap:5px;}", HTML)
        grid = "grid-template-columns:minmax(0,1fr) var(--wpx) var(--wch) var(--wvol)"
        self.assertIn(".wsorthd{display:grid;" + grid, HTML)
        self.assertIn(".row.w4{display:grid;" + grid, HTML)
        draw = body("drawWatchRows")
        self.assertIn("'<div class=\"row w4'", draw)
        self.assertIn('class="wc-name"', draw)
        self.assertIn('class="mono wc wc-px" data-p="', draw)
        self.assertIn("<span class=\"mono wc wc-ch ' + dirClass(rt)", draw)
        self.assertIn('class="mono wc wc-vol" data-v="', draw)
        # 기존 기능(깃발·별·끌기 핸들)은 이름 칸 안에 그대로
        self.assertIn("data-fg=", draw)
        self.assertIn("data-star=", draw)
        self.assertIn("data-drag=", draw)
        self.assertIn("⠿", draw)
        upd = body("updateWatchQuotes")
        self.assertIn("'mono wc wc-ch ' + dirClass(num(q.r))", upd)

    def test_base_word_is_underlined(self):
        fn = body("renderSortHeader")
        self.assertIn('class="ws-base"', fn)
        self.assertIn(".wsorthd .wshb .ws-base{text-decoration:underline;", HTML)


class SortHeaderBehaviorTest(unittest.TestCase):
    def test_header_click_toggles_direction(self):
        h = HTML[HTML.index("el.wSortHdr.addEventListener('click'"):]
        h = h[:h.index("    });")]
        self.assertIn("var v = b.getAttribute('data-wsort');", h)
        # 같은 열을 다시 누르면 내림차순 ↔ 오름차순
        self.assertIn("if (L.watch.sort === v) {", h)
        self.assertIn("L.watch.dir = (L.watch.dir === 'asc') ? 'desc' : 'asc';", h)
        # 새 열: 자산명은 가나다 순부터, 숫자 열은 큰 값부터
        self.assertIn("L.watch.sort = v;", h)
        self.assertIn("L.watch.dir = (v === 'name') ? 'asc' : 'desc';", h)
        self.assertIn("syncWatchChips();", h)
        self.assertIn("renderWatch();", h)
        self.assertIn("if (L.watch.sort !== 'manual') loadAllQuotes();", h)

    def test_each_sort_uses_direction_and_keeps_nulls_last(self):
        r = body("renderWatch")
        for d in ("var nameDir = L.watch.dir === 'asc' ? 1 : -1;",
                  "var chgDir = L.watch.dir === 'asc' ? 1 : -1;",
                  "var pxDir = L.watch.dir === 'asc' ? 1 : -1;",
                  "var volDir = L.watch.dir === 'asc' ? 1 : -1;"):
            self.assertIn(d, r)
        self.assertIn("return nameDir * String(ka).localeCompare(", r)
        self.assertIn("return chgDir * (ra - rb);", r)
        self.assertIn("return pxDir * (pa - pb);", r)
        self.assertIn("return volDir * (va - vb);", r)
        # 현재가 — 원시 가격(p) 기준
        self.assertIn("L.watch.sort === 'price'", r)
        self.assertIn("var pa = num((S.quotes[a.m] || {}).p), pb = num((S.quotes[b.m] || {}).p);", r)
        # 값이 없는 행은 어느 방향이든 뒤
        for a, b in (("ra", "rb"), ("pa", "pb"), ("va", "vb")):
            self.assertIn("if (%s === null) return 1;" % a, r)
            self.assertIn("if (%s === null) return -1;" % b, r)

    def test_live_requotes_resort_price_too(self):
        fn = body("refreshWatchLive")
        self.assertIn("L.watch.sort === 'chg' || L.watch.sort === 'vol' || L.watch.sort === 'price'", fn)

    def test_render_watch_draws_header(self):
        self.assertIn("renderSortHeader();", body("renderWatch"))

    def test_chg_base_follows_tab_and_list(self):
        fn = body("watchChgBase24")
        # 코인은 24H(24시간), 주식·지수는 전일 종가
        self.assertIn("if (tab === 'crypto') return true;", fn)
        self.assertIn("for (var i = 0; i < arr.length && i < 300; i++)", fn)
        self.assertIn("return coin > 0 && stock === 0;", fn)
        h = body("renderSortHeader")
        self.assertIn("var base = is24 ? '24H' : t('전일', 'Prev', '前日', '前日', 'Prev');", h)
        # 가짜 기간(1주·1개월 등)은 넣지 않는다
        for fake in ("1주", "1개월", "30일", "7일"):
            self.assertNotIn(fake, h)

    def test_labels_in_five_languages(self):
        h = body("renderSortHeader")
        for tok in ("t('자산명', 'Asset', '資産名', '資產名稱', 'Activo')",
                    "t('현재가', 'Price', '現在値', '現價', 'Precio')",
                    "t('변동', 'Change', '変動', '漲跌', 'Cambio')",
                    "t('거래금액', 'Volume', '売買代金', '成交額', 'Volumen')",
                    "t('전일', 'Prev', '前日', '前日', 'Prev')",
                    "24H"):
            self.assertIn(tok, h)

    def test_volume_cell_format(self):
        fn = body("fmtQvolCell")
        self.assertIn("if (isCrypto(m)) return fmtQvol(m, v);", fn)
        self.assertIn("return fmtCompact(v);", fn)
        # 주식은 통화 기호를 붙이지 않는다(값은 주식 수)
        self.assertNotIn("fmtUsd(v)", fn.split("if (isCrypto(m))")[-1])


class DeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_matches_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart 사본 없음")
        self.assertEqual(read(WEB_INDEX), HTML)


if __name__ == "__main__":
    unittest.main()
