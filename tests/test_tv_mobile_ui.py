"""트레이딩뷰 모바일 스타일 UI 검증.

사용자가 준 트레이딩뷰 모바일 화면 녹화(2026-12-16)에 맞춰 넣은 네 가지를 본다.
  1) 지표 빠른 조작 바 — 지표 이름을 탭하면 [👁 숨기기][⚙ 설정][🗑 삭제][⋯] 가 뜨고,
     눈은 지표를 **지우지 않고** 숨긴다(on=false). 범례에 흐리게 남아 다시 켤 수 있다.
  2) 지표 범례 접기(^) 와 보조지표 패널 머리(RSI 14 close · 보라/노랑 값)
  3) 십자선 표시 + ↶ 최근 봉/자동 스케일 복귀 버튼
  4) 알약형 하단 바 — [종목 + 시간대] [그리기 · 지표 · ⋯], 예전 기능은 전부 남아 있다.
  5) RSI 30~70 연보라 음영 밴드 + 70·50·30 점선

이 파일은 index.html 의 실제 마크업·함수·CSS 문자열을 확인한다(화면 없이 도는 단위 검사).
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


class TvMobileUiTest(unittest.TestCase):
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

    # ── 1. 지표 빠른 조작 바 ───────────────────────────
    def test_quick_bar_carries_eye_gear_trash_more(self):
        bar = self.body('indQuickBarHtml')
        for attr in ('data-eye=', 'data-gear=', 'data-x=', 'data-imore='):
            self.assertIn(attr, bar)
        # 눈 아이콘은 보임/가림 두 모양(가림은 빗금)
        self.assertIn('QB_EYE', bar)
        self.assertIn('QB_EYE_OFF', bar)
        self.assertIn('aria-pressed', bar)

    def test_quick_bar_shows_only_on_the_selected_row(self):
        # 범례는 고른 줄에만 빠른 조작 바를 붙이고, 그 줄에 파란 테두리(.sel)를 준다
        lg = self.body('legendRender')
        self.assertIn("(sel ? indQuickBarHtml(c) : '')", lg)
        self.assertIn("(sel ? ' sel' : '')", lg)
        self.assertIn("data-ind=", lg)
        self.assertIn('.qbar', self.html)
        self.assertIn('.lg-row.sel{border-color:rgba(41,98,255,.92)', self.html.replace(' ', ''))

    def test_tapping_a_row_selects_the_indicator(self):
        self.assertIn('function selectInd(', self.html)
        self.assertIn('S.indSel = (S.indSel === id) ? null : id;', self.html)
        self.assertIn("tg.closest('[data-ind]')", self.html)
        # 차트의 지표선을 콕 탭해도 골라진다
        self.assertIn('function pickIndAt(', self.html)
        self.assertIn('var pid = pickIndAt(', self.html)

    def test_eye_hides_without_deleting(self):
        tog = self.body('toggleInd')
        self.assertIn('c.on = !c.on;', tog)
        self.assertNotIn('filter', tog)          # 지우지 않는다
        self.assertNotIn('splice', tog)
        self.assertIn('applyIndicators();', tog)
        # 숨긴 지표도 범례에 남아 흐리게 보인다
        lg = self.body('legendRender')
        self.assertIn("(c.on ? '' : ' off')", lg)
        self.assertIn('.lg-row.off .lg-name', self.html)

    def test_delete_still_removes_the_indicator(self):
        d = self.body('delInd')
        self.assertIn('S.inds.filter(function (x) { return x.id !== id; })', d)
        self.assertIn('if (S.indSel === id) S.indSel = null;', d)

    def test_hidden_rsi_keeps_its_panel_header(self):
        # 눈으로 숨겨도 패널 머리(이름·눈)가 남아 바로 되살릴 수 있다
        pane = self.body('indsHas')          # 숨김(on=false)과 무관하게 패널은 남는다
        self.assertNotIn('if (!c.on) return;', pane)
        self.assertIn("if (which === 'rsi' && c.type === 'rsi') on = true;", pane)

    # ── 2. 범례 접기 + 보조지표 패널 머리 ───────────────
    def test_legend_fold_button(self):
        self.assertIn('id="lgFold"', self.html)
        self.assertIn('function setLegendFold(', self.html)
        self.assertIn("el.legend.classList.toggle('folded', !!on);", self.html)
        self.assertIn("var FOLDK = 'cc2:lgfold';", self.html)
        self.assertIn('#legend.folded .lg-lines{display:none;}', self.html)
        self.assertIn("setLegendFold(LSget(FOLDK, false), true);", self.html)

    def test_subpanel_head_shows_name_and_two_values(self):
        self.assertIn('id="rsiHead"', self.html)
        self.assertIn('id="rsiV1"', self.html)
        self.assertIn('id="rsiV2"', self.html)
        self.assertIn('id="macdHead"', self.html)
        head = self.body('syncPaneHead')
        self.assertIn("(c.type === 'rsi' ? ' close' : '')", head)
        self.assertIn('paneValueText(c, i)', head)
        self.assertIn('paneValueText2(c, i)', head)
        # 보라(RSI) · 노랑(MA) 색
        self.assertIn('.phead .ph-v1{color:#ab47bc;}', self.html)
        self.assertIn('.phead .ph-v2{color:#f7c948;}', self.html)
        # 머리를 탭하면 같은 빠른 조작 바
        self.assertIn('closest(\'.phead\')', self.html)

    # ── 3. ↶ 복귀 버튼 ────────────────────────────────
    def test_home_button_restores_default_view(self):
        self.assertIn('id="homeBtn"', self.html)
        self.assertIn('function homeView(', self.html)
        hv = self.body('homeView')
        self.assertIn('autoScalePrice(true);', hv)
        self.assertIn('setVisibleLogicalRange', hv)
        up = self.body('updateHomeBtn')
        self.assertIn("el.homeBtn.classList.toggle('on', show);", up)
        self.assertIn('.homebtn.on{display:grid;}', self.html)
        # 기본 보기는 불러온 직후의 실제 구간을 기억한다
        self.assertIn('window.requestAnimationFrame(rememberHomeView);', self.html)
        self.assertIn('function rememberHomeView(', self.html)

    def test_crosshair_dashed_and_axis_labels(self):
        self.assertIn('crosshair: {', self.html)
        self.assertIn('style: LWC.LineStyle.Dashed', self.html)
        self.assertIn('labelBackgroundColor', self.html)

    # ── 4. 알약형 하단 바 ─────────────────────────────
    def test_bottom_bar_has_two_pills(self):
        foot = self.html.split('<footer class="bar">', 1)[1].split('</footer>', 1)[0]
        self.assertEqual(foot.count('class="bpill'), 2)
        self.assertIn('id="barSym"', foot)
        self.assertIn('id="barTf"', foot)
        self.assertIn('id="tfBtn"', foot)
        self.assertIn('id="drawBtn"', foot)
        self.assertIn('id="fxBtn"', foot)
        self.assertIn('id="moreBtn"', foot)
        self.assertIn('.bpill{', self.html)

    def test_timeframe_chip_opens_a_sheet_with_every_timeframe(self):
        self.assertIn('id="sheet-tf"', self.html)
        self.assertIn('id="tfGrid"', self.html)
        rt = self.body('renderTfRow')
        self.assertIn('el.tfRow.innerHTML = html;', rt)
        self.assertIn('el.tfGrid.innerHTML = html;', rt)
        self.assertIn("if (el.barTf) el.barTf.textContent = tfInfo(S.tf).s;", rt)
        for tf in ('1m', '5m', '15m', '1h', '4h', '1d', '1w'):
            self.assertIn("k: '%s'" % tf, self.html)

    def test_more_sheet_keeps_every_old_footer_button(self):
        more = self.html.split('<div class="sheet" id="sheet-more">', 1)[1].split('</div>\n</div>', 1)[0]
        for old in ('id="shareBtn"', 'id="pulseBtn"', 'id="radarBtn"', 'id="moreAlert"'):
            self.assertIn(old, more)
        self.assertIn('id="moreElliott"', more)
        self.assertIn('id="moreTheme"', more)
        self.assertIn('id="moreReload"', more)
        self.assertIn("if (el.moreBtn) el.moreBtn.addEventListener('click', function () { openSheet('sheet-more'); });", self.html)
        # 시트 닫기 목록에도 들어 있어야 한다
        self.assertIn("'sheet-tf', 'sheet-more'", self.html)

    def test_old_features_are_still_reachable(self):
        # 거래소 6곳 · AI · 텔레그램 알림 · 언어 3개 · 엘리어트 · 재기 · 안심 푸터
        for piece in ('id="exBtn"', 'id="exMenu"', 'id="aiBtn"', 'id="bellChip"',
                      'id="langBtn"', 'id="langMenu"', 'id="kimpBadge"',
                      'id="elBar"', 'id="mBar"', 'id="selBar"', 'id="strip"',
                      'class="safefoot"', 'id="liveBtn"', 'id="themeBtn"', 'id="reloadBtn"'):
            self.assertIn(piece, self.html)
        self.assertIn("var LANGS = [", self.html)
        for code in ("'ko'", "'en'", "'ja'"):
            self.assertIn('code: ' + code, self.html)
        for ex in ('okx', 'binance', 'upbit', 'bithumb', 'bitget', 'coinbase'):
            self.assertIn("id: '%s'" % ex, self.html)

    # ── 5. RSI 30~70 밴드와 기준선 ─────────────────────
    def test_rsi_band_is_a_purple_baseline_between_30_and_70(self):
        self.assertIn('function rsiBandSeries(', self.html)
        band = self.body('rsiBandSeries')
        self.assertIn('addBaselineSeries', band)
        self.assertIn('baseValue: { type: \'price\', price: lo }', band)
        self.assertIn('value: up', band)
        # 연보라 반투명 — 다크/라이트 각각
        self.assertIn('rgba(155,110,255,', self.html)
        self.assertIn('rgba(124,58,237,', self.html)
        self.assertIn('function bandColors(', self.html)
        self.assertIn("kind: 'band'", self.html)
        # 테마를 바꿔도 밴드 색이 따라간다
        self.assertIn('retintBands();', self.body('applyTheme'))

    def test_rsi_dashed_lines_at_70_50_30(self):
        apply_ind = self.body('applyIndicators')
        i = apply_ind.index("cfg.type === 'rsi'")
        rsi_block = apply_ind[i:i + 3000]
        self.assertEqual(rsi_block.count('createPriceLine('), 3)
        self.assertIn('price: up', rsi_block)
        self.assertIn('price: (up + lo) / 2', rsi_block)
        self.assertIn('price: lo', rsi_block)
        self.assertIn('lineStyle: LWC.LineStyle.Dashed', rsi_block)

    def test_rsi_moving_average_line(self):
        self.assertIn("if (type === 'rsi') return { type: 'rsi', on: true, length: 14, upper: 70, lower: 30, ma: 14 };", self.html)
        apply_ind = self.body('applyIndicators')
        self.assertIn("var rma = maLen >= 2 ? smaArr(rr, maLen) : null;", apply_ind)
        self.assertIn("color: '#f7c948'", apply_ind)

    # ── 6. 선택 마커 ─────────────────────────────────
    def test_selected_indicator_shows_ring_markers(self):
        self.assertIn('function drawMarksOn(', self.html)
        mk = self.body('drawMarksOn')
        self.assertIn('timeToCoordinate', mk)
        self.assertIn('priceToCoordinate', mk)
        self.assertIn('ctx.arc(x, y, 3.6, 0, Math.PI * 2);', mk)
        self.assertIn('drawIndMarks();', self.body('draw'))
        self.assertIn('S.indSeries', self.html)
        # 보조지표 패널에도 표시판(canvas)이 있다
        self.assertIn('id="ovRsi"', self.html)
        self.assertIn('id="ovMacd"', self.html)

    # ── 7. web-chart 동기화 ─────────────────────────
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
