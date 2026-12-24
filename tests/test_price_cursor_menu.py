"""가격 커서 (+) 퀵 액션 시트 (2026-12-24) 검증.

사용자가 보낸 참고 스크린샷(트레이딩뷰 스타일):
  · 십자선의 가격 태그 바로 왼쪽(가격축 경계)에 (+) 버튼이 붙어 십자선 높이(y)를 따라간다
  · (+) 또는 가격 태그를 누르면 그 가격 P 로 하단 시트(#sheet-cursor)가 열린다
      🔔 알림 추가 — {SYM}에 대해 {P}으로 알림 추가 → 기존 가격 알림 창(#sheet-alert)에 P 가 미리 채워진다
      ➖ 수평선 그리기 — {P}에 수평선 그리기 → addDraw({type:'hline', p:P})
      ⚔️ 예약 청산 / 모의투자 — 진행 중 포지션이 있으면 BT.fTarget 에 P 를 채워 대결 창을 연다
  · 시트 바깥·ESC·닫기 핸들로 닫힌다
  · 터치에서는 손을 뗀 뒤 잠깐 남겨 두고, 다른 곳을 누르거나 스크롤하면 숨긴다

JS 를 실행할 수 없으므로 화면 구조·코드 표식으로 확인한다(다른 UI 테스트와 같은 방식).
"""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(ROOT, "..", "..", "web-chart", "index.html")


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


class CursorPlusMarkupTest(unittest.TestCase):
    def test_plus_button_lives_in_chrome_next_to_overlay(self):
        chrome = HTML[HTML.index('<div id="chrome">'):HTML.index("</div><!-- /#chrome -->")]
        self.assertIn('id="cxPlus"', chrome)
        self.assertIn('class="cxplus" id="cxPlus" hidden', chrome)
        # 오버레이 판(#ovt) 바로 뒤에 있어 십자선·작도 위에 그려진다
        self.assertLess(chrome.index('id="ovt"'), chrome.index('id="cxPlus"'))
        self.assertIn('aria-label="가격 빠른 메뉴', chrome)
        self.assertIn('data-en-attr="aria-label"', chrome)

    def test_sheet_has_three_action_rows(self):
        seg = HTML[HTML.index('id="sheet-cursor"'):]
        seg = seg[:seg.index("<!-- 가격 알림")]
        self.assertIn('<div class="sheet" id="sheet-cursor">', HTML)
        self.assertIn('class="grab"', seg)
        self.assertIn('data-close', seg)
        for cid, act in (("cxAlert", "alert"), ("cxHline", "hline"), ("cxGame", "game")):
            self.assertIn('id="%s"' % cid, seg)
            self.assertIn('data-cx="%s"' % act, seg)
        self.assertIn('id="cxAlertTx"', seg)
        self.assertIn('id="cxHlineTx"', seg)
        self.assertIn('id="cxGameTx"', seg)
        self.assertIn('id="cxSub"', seg)

    def test_sheet_closes_with_others(self):
        cs = body("closeSheets")
        self.assertIn("'sheet-cursor'", cs)
        self.assertIn("'sheet-alert'", cs)
        os_ = body("openSheet")
        self.assertIn("cxHide()", os_)

    def test_css_dark_light_and_touch_target(self):
        self.assertIn(".cxplus{position:absolute;z-index:8;width:28px;height:28px;", HTML)
        self.assertIn(".cxplus.on{display:flex;}", HTML)
        self.assertIn('html[data-theme="light"] .cxplus{', HTML)
        self.assertIn(".cx-row{display:flex;align-items:center;gap:12px;width:100%;min-height:56px;", HTML)
        self.assertIn('html[data-theme="light"] .cx-row:active{', HTML)
        self.assertIn('html[data-theme="light"] .cx-ic{', HTML)


class CursorPlusLogicTest(unittest.TestCase):
    def test_on_cross_feeds_the_plus_button(self):
        oc = body("onCross")
        self.assertIn("cxCross(param)", oc)
        cc = body("cxCross")
        self.assertIn("coordinateToPrice(y)", cc)
        self.assertIn("paneWidth()", cc)
        self.assertIn("plotBox()", cc)
        # 가격축 경계(플롯 오른쪽 끝)에 붙여 십자선 높이를 따라간다
        self.assertIn("pw - bw - 3", cc)
        self.assertIn("clamp(y - bh / 2", cc)
        self.assertIn("btn.hidden = false", cc)

    def test_price_uses_symbol_tick_and_decimals(self):
        snap = body("cxSnap")
        self.assertIn("priceFmt && priceFmt.minMove", snap)
        self.assertIn("Math.round(v / mm) * mm", snap)
        rc = body("cxRenderSheet")
        self.assertIn("fmtPrice(P, m)", rc)

    def test_touch_keeps_button_then_hides_on_other_tap_or_scroll(self):
        self.assertIn("var CX_GRACE = 4500;", HTML)
        lost = body("cxLost")
        self.assertIn("CX.graceUntil = Date.now() + CX_GRACE", lost)
        self.assertIn("setTimeout", lost)
        # 마우스가 차트 밖으로 나가 (+) 위로 올라간 경우엔 유지
        self.assertIn("matches(':hover')", lost)
        bind = body("cxBind")
        self.assertIn("closest('#cxPlus')", bind)
        self.assertIn("cxHide();", bind)
        self.assertIn("addEventListener('scroll'", bind)
        # 십자선 가격 태그(가격축)를 직접 눌러도 같은 메뉴
        self.assertIn("function axisTagTap(ev)", bind)
        self.assertIn("onAxisZone(ev)", bind)
        # 터치 입력 감지(pointerdown pointerType touch)
        self.assertIn("ev.pointerType === 'touch'", bind)
        self.assertIn("CX.inputTouch", HTML)
        b = body("bind")
        self.assertIn("cxBind()", b)

    def test_hline_action_uses_existing_draw_store(self):
        run = body("cxRun")
        self.assertIn("addDraw({ type: 'hline', p: P })", run)
        self.assertIn("finishDraw(toolName('hline')", run)
        self.assertIn("openAlertSheet(null, P)", run)

    def test_alert_prefills_price_and_direction(self):
        oa = body("openAlertSheet")
        self.assertIn("function openAlertSheet(drawId, atPrice)", oa)
        self.assertIn("AL.vline = (atp !== null && atp > 0) ? { type: 'hline', p: atp, id: '' } : null;", oa)
        self.assertIn("if (drawId || AL.vline) AL.tab = 'line'", oa)
        # 현재가 대비 위면 above, 아래면 below 자동 선택(기존 로직이 가상 선에도 적용된다)
        self.assertIn("AL.dir = last < lp ? 'above' : (last > lp ? 'below' : 'cross')", oa)
        ad = body("alDraw")
        self.assertIn("return AL.vline || null;", ad)
        ed = body("alEnsureDraw")
        self.assertIn("addDraw({ type: 'hline', p: num(v.p) })", ed)
        self.assertIn("AL.drawId = nd.id", ed)
        self.assertIn("alEnsureDraw()", body("alAdd"))
        self.assertIn("alEnsureDraw()", body("alToggleBrowser"))
        self.assertIn("vline: null", HTML[HTML.index("var AL = {"):HTML.index("var AL = {") + 700])

    def test_game_action_prefills_order_or_opens_battle(self):
        gp = body("cxGamePos")
        self.assertIn("BT.mode === 'surv'", gp)
        self.assertIn("SV.on && SV.pos", gp)
        self.assertIn("BT.on && BT.pos", gp)
        go = body("cxGameOpen")
        self.assertIn("BT.fTarget = String(P)", go)
        self.assertIn("openSheet('sheet-battle')", go)
        self.assertIn("btRender()", go)
        self.assertIn("btOrderKind", go)
        self.assertIn("btSwitchMode", go)
        rc = body("cxRenderSheet")
        self.assertIn("cxGamePos()", rc)
        self.assertIn("예약 청산 (익절·손절) 가격 채우기", rc)
        self.assertIn("모의투자 · AI 대결 열기", rc)

    def test_five_languages(self):
        rc = body("cxRenderSheet")
        for w in ("알림 추가", "Add a price alert", "アラートに追加", "新增價格提醒", "Añadir alerta de precio"):
            self.assertIn(w, rc)
        for w in ("수평선 그리기", "Draw a horizontal line", "水平線を引く", "畫水平線", "Dibujar línea horizontal"):
            self.assertIn(w, rc)
        for w in ("모의투자 · AI 대결 열기", "Open paper trading / AI battle", "模擬投資・AI対決を開く", "開啟模擬交易", "Abrir simulación / duelo IA"):
            self.assertIn(w, rc)
        for w in ("예약 청산 (익절·손절) 가격 채우기", "Prefill take-profit / stop", "予約決済（利確・損切）の価格を入れる", "填入預約平倉", "Rellenar salida (TP·SL)"):
            self.assertIn(w, rc)
        go = body("cxGameOpen")
        for w in ("예약 가격을 채웠어요", "order price filled", "予約価格を入れました", "已填入預約價格", "precio de orden rellenado"):
            self.assertIn(w, go)
        # 정적 시트 제목·버튼의 번체·스페인어 사전
        self.assertIn("'가격 빠른 메뉴': '價格快速選單'", HTML)
        self.assertIn("'가격 빠른 메뉴': 'Acciones rápidas de precio'", HTML)
        self.assertIn('data-en="Quick price actions"', HTML)

    def test_qa_hook_exposes_cursor_state(self):
        self.assertIn("cursor: function () {", HTML)
        self.assertIn("sel: CX.selPrice, selSym: CX.selSym", HTML)

    def test_web_chart_copy_is_in_sync(self):
        if not os.path.isfile(WEB_INDEX):
            self.skipTest("web-chart copy 없음")
        self.assertEqual(read(WEB_INDEX), HTML)


if __name__ == "__main__":
    unittest.main()
