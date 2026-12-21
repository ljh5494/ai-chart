"""🎮 3일 AI 대결 첫 화면 심플화 · 원탭(1-Tap) 즉시 시작 (2026-12-20).

이종혁 님 지시: "그래 왜 시작안하지?" → "그래 너무 버튼이 많으면 어려워보이기도해 심플하게"
                → "하지만 모의투자는 실제같이"

검사하는 것
  1) 첫 화면(대기, !BT.on)만 심플한 원탭 주문 카드
     · 3줄 설명서(.bt-rules)·별도 [⚔️ 대결 시작](#btStart) 버튼이 없다.
     · 상단 한 줄 부제(5개 언어) · 현재 종목·실시간 가격·등락 · $1,000 시드 · 증거금/포지션/수수료.
     · 레버리지 칩은 10× · 50× · 100× 셋만(BT_IDLE_LEVS — 1·5·25 없음).
     · 커다란 버튼은 [📈 롱] [📉 숏] 둘뿐 — 각 버튼에 방향별 청산가(btLiq) 표시(5개 언어).
     · 하단 면책 한 줄(btNotice) 유지.
  2) 원탭 동작 (quickjs 로 btQuickStart·btStart·btEnter 실제 실행)
     · 한 번 누르면 btStart() 1회(game_start 'ai' 1회) + btEnter() 1회(game_trade 'ai' 1회) — 중복 호출 없음.
     · 실제 매매 규칙 그대로: 현재가(btPrice)로 진입 · 수수료 0.05%(=btPreview) · 증거금 · 청산가(btLiq).
     · 롱/숏 · 10×/50×/100× 모두. 시세가 없으면 대결만 시작하고 안내 토스트(오류 없음).
     · 두 번 누르면(이미 BT.on) 아무것도 더 하지 않는다.
     · 첫 화면 미리보기(btIdleMath)가 진행 화면의 실제 주문 미리보기(btPreview)와 같은 숫자다.
  3) 들어간 뒤 모의투자 화면(진행 중)은 그대로 — 주문 카드 6단계 레버리지·비중·예약 청산·분할 매도 등.
  4) 네 모드 탭은 그대로 동작하고, 비활성 탭은 더 조용하게(배경·테두리 없음) 정리됐다.
  5) repos/ai-chart 와 web-chart/index.html 동기화.

    python3 -m pytest tests/test_battle_one_tap.py -q
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                       # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")

HTML = open(INDEX, encoding="utf-8").read()


def fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*{", html)
    if not m:
        raise AssertionError("함수를 찾지 못함: %s" % name)
    start = m.start()
    i = m.end() - 1
    depth = 0
    k = i
    while k < len(html):
        ch = html[k]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return html[start:k + 1]
        elif ch in "'\"`":
            q = ch
            k += 1
            while k < len(html):
                if html[k] == "\\":
                    k += 2
                    continue
                if html[k] == q:
                    break
                k += 1
        k += 1
    raise AssertionError("함수 본문을 찾지 못함: %s" % name)


class OneTapHtmlTest(unittest.TestCase):
    def test_idle_intro_is_simple_card(self):
        fn = fn_body(HTML, "btIntroHTML")
        self.assertNotIn("bt-rules", fn)                 # 3줄 설명서 제거
        self.assertNotIn('id="btStart"', fn)             # 별도 시작 버튼 제거
        self.assertNotIn("Start the battle", fn)
        self.assertNotIn("⚔️ 대결 시작", fn)
        # 원탭 롱·숏 버튼 2개 + 기간 선택 한 줄 + 레버리지 1×~100× 슬라이더
        self.assertIn('id="btLong"', fn)
        self.assertIn('id="btShort"', fn)
        self.assertIn('data-btgo="long"', fn)
        self.assertIn('data-btgo="short"', fn)
        self.assertIn("btDurRowHTML()", fn)
        self.assertIn("btLevSliderHTML('idle', lev)", fn)
        self.assertIn("btIdleSubTx(dur)", fn)
        self.assertNotIn("BT_IDLE_LEVS", fn)
        self.assertNotIn("data-btidlev", fn)
        # 살아 있는 현재가·등락 · 주문 미리보기 · 청산가 · 면책 한 줄
        self.assertIn("id=\"btIdlePx\"", fn)
        self.assertIn("id=\"btIdleChg\"", fn)
        self.assertIn("id=\"btIdleSym\"", fn)
        self.assertIn('id="btIdleSize"', fn)
        self.assertIn('id="btIdleFee"', fn)
        self.assertIn("btIdleMath(lev)", fn)
        self.assertIn("btLiq(px, 'long', lev)", fn)
        self.assertIn("btLiq(px, 'short', lev)", fn)
        self.assertIn("btNotice()", fn)
        self.assertIn("bt-idle-ticket", fn)

    def test_leverage_slider_is_1_to_100_range(self):
        """레버리지 3칩(10×·50×·100×) → 1×~100× 슬라이더 + 초미니 눈금(1·25·50·75·100×)."""
        self.assertIn("var BT_LEV_TICKS = [1, 25, 50, 75, 100];", HTML)
        self.assertNotIn("BT_IDLE_LEVS", HTML)
        fn = fn_body(HTML, "btLevSliderHTML")
        self.assertIn('type="range"', fn)
        self.assertIn('min="1" max="100" step="1"', fn)
        self.assertIn('class="bt-levrange"', fn)
        self.assertIn('data-levscope="', fn)
        self.assertIn("btLevTicksHTML(scope, v)", fn)
        self.assertIn("btLevClamp(val, 10)", fn)
        tk = fn_body(HTML, "btLevTicksHTML")
        self.assertIn('data-levq="', tk)
        self.assertIn("BT_LEV_TICKS.map", tk)
        self.assertIn("×</button>", tk)
        cl = fn_body(HTML, "btLevClamp")
        self.assertIn("if (n < 1) n = 1;", cl)
        self.assertIn("if (n > 100) n = 100;", cl)
        idle = fn_body(HTML, "btIdleLev")
        self.assertIn("btLevClamp(BT.lev, 10)", idle)
        # 슬라이더를 끄는 동안(input) 실시간 갱신 · change 시 저장
        bind = fn_body(HTML, "btBind")
        self.assertIn("btLevInput(tg)", bind)
        self.assertIn("btLevCommit(tg)", bind)
        self.assertIn("tg.classList.contains('bt-levrange')", bind)
        inp = fn_body(HTML, "btLevInput")
        self.assertIn("BT.lev = v;", inp)
        self.assertIn("btPaintIdle();", inp)
        self.assertIn("btPaintOrderCalc();", inp)
        com = fn_body(HTML, "btLevCommit")
        self.assertIn("btSave();", com)
        live = fn_body(HTML, "btPaintLive")
        self.assertIn("btPaintOrderCalc();", live)
        calc = fn_body(HTML, "btPaintOrderCalc")
        for tok in ("btCalcMargin", "btCalcSize", "btCalcLiq", "btGo", "btLevPaint('order', lev)"):
            self.assertIn(tok, calc)
        idlep = fn_body(HTML, "btPaintIdle")
        for tok in ("btIdleSize", "btIdleFee", "btIdleMargin", "btIdleSeed", "btLevPaint('idle', lev)"):
            self.assertIn(tok, idlep)

    def test_quick_start_wiring(self):
        fn = fn_body(HTML, "btQuickStart")
        self.assertIn("if (BT.mode !== 'ai' || BT.on) return;", fn)
        self.assertIn("BT.lev = btIdleLev();", fn)
        self.assertIn("BT.durMs = btDurClampMs(BT.durMs);", fn)
        self.assertIn("BT.side = side === 'short' ? 'short' : 'long';", fn)
        self.assertLess(fn.index("btStart();"), fn.index("btEnter();"))
        bind = fn_body(HTML, "btBind")
        self.assertIn("tgt.closest('[data-btgo]')", bind)
        self.assertIn("btQuickStart(el.getAttribute('data-btgo'))", bind)
        self.assertIn("tgt.closest('[data-levq]')", bind)
        self.assertIn("tgt.closest('[data-btdur]')", bind)
        # 기존 진행 화면 진입 버튼(#btGo)과의 연결은 그대로
        self.assertIn("tgt.closest('#btGo')", bind)
        self.assertIn("btEnter(); return;", bind)

    def test_idle_byline_and_buttons_in_five_languages(self):
        # 부제는 고른 기간이 동적으로 들어간다
        for s in ("'$1,000으로 AI와 ' + d + ' 대결 · 가입 없음'", "'$1,000 · ' + d + ' vs AI · no sign-up'",
                  "'$1,000でAIと' + d + '対決 · 登録不要'", "'$1,000 與 AI ' + d + '對決 · 免註冊'",
                  "'$1,000 · ' + d + ' contra la IA · sin registro'"):
            self.assertIn(s, HTML)
        for s in ("'롱 (Long)'", "'Long'", "'ロング'", "'多單'", "'Largo'",
                  "'숏 (Short)'", "'Short'", "'ショート'", "'空單'", "'Corto'"):
            self.assertIn(s, HTML)
        for s in ("'레버리지', 'Leverage', 'レバレッジ', '槓桿', 'Apalancamiento'",
                  "'청산가', 'Liquidation', '強制決済価格', '爆倉價', 'Liquidación'",
                  "'수수료 0.05%', 'Fee 0.05%', '手数料 0.05%', '手續費 0.05%', 'Comisión 0.05%'"):
            self.assertIn(s, HTML)

    def test_progress_screen_keeps_all_real_trading_details(self):
        """들어간 뒤(진행 중) 모의투자 화면은 하나도 줄이지 않는다."""
        main = fn_body(HTML, "btMainHTML")
        for s in ("btOrderPanelHTML(false)", "btEndCardHTML()", "btOrderCardHTML()",
                  "btPosHTML()", "btFillsHTML(BT.closed)", "btFeedHTML()",
                  "btNotice()"):
            self.assertIn(s, main)
        # 2026-12-21 대표님: 다음 행동 버튼 줄(AI와 대결·자동작도·알림 걸기)과 기록판 제거
        self.assertNotIn("gNextHTML()", main)
        self.assertNotIn("btRecordsHTML()", main)
        panel = fn_body(HTML, "btOrderPanelHTML")
        # 진행 중 주문창도 같은 1×~100× 슬라이더 — 6단계 버튼 그리드는 없앴다
        self.assertIn("btLevSliderHTML('order', lev)", panel)
        self.assertNotIn("BATTLE_LEVS.map", panel)
        self.assertIn("BATTLE_ALLOCS.map", panel)        # 투입 비중 25·50·100 그대로
        self.assertIn('id="btGo"', panel)
        self.assertIn('id="btAlloc"', panel)
        self.assertIn('id="btSide"', panel)
        self.assertIn('id="btCalcLiq"', panel)
        self.assertIn("btLiq(px, BT.side, lev)", panel)
        self.assertIn("btPreview()", panel)
        self.assertEqual(HTML.count("var BATTLE_LEVS = [1, 5, 10, 25, 50, 100];"), 1)
        # 예약 청산·종료 슬라이더·분할 매도·곡선 등 진행 중 기능 그대로
        for name in ("btOrderCardHTML", "btOrderAdd", "btClose", "btPartExit", "btSparkPaint",
                     "btClosePreview", "btCloseInput", "btCloseSet"):
            self.assertIn("function " + name + "(", HTML)

    def test_mode_tabs_kept_and_quieter(self):
        i = HTML.index('<div class="bt-tabs" id="btTabs">')
        blk = HTML[i:HTML.index("</div>", i)]
        for mode in ("ai", "surv", "duel", "mil"):
            self.assertIn('data-btmode="' + mode + '"', blk)
        self.assertIn("AI와 대결", blk)                   # 3일 AI 대결 → AI와 대결
        css = HTML.split("<style>", 1)[1].split("</style>", 1)[0]
        j = css.index("  .bt-tabs{display:flex;")
        tabs = css[j:j + 2600]
        self.assertIn("background:transparent", tabs)    # 비활성 탭은 배경 없이 조용히
        self.assertIn("border:1px solid transparent", tabs)
        self.assertIn("color:var(--faint)", tabs)
        self.assertIn(".bt-tabs button.on{", tabs)
        self.assertIn("height:28px", tabs)               # 폰에서 한 단계 낮게

    def test_live_idle_price_hook_wired(self):
        tick = fn_body(HTML, "btTick")
        self.assertIn("if (!BT.on) {", tick)
        self.assertLess(tick.index("if (!BT.on) {"), tick.index("btPaintIdle();"))
        live = fn_body(HTML, "btPaintLive")
        self.assertIn("if (!BT.on) { btPaintIdle(); return; }", live)
        idle = fn_body(HTML, "btPaintIdle")
        for s in ("btIdlePx", "btIdleChg", "btIdleSym", "btIdleLiqL", "btIdleLiqS"):
            self.assertIn(s, idle)


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class OneTapJsTest(unittest.TestCase):
    BASE = r"""
    var CALLS = [], TOASTS = [], SAVED = 0, RENDERED = 0, ELS = {};
    var window = { CC_NOTRACK: '' };
    var BT = { on: false, mode: 'ai', start: 0, endAt: 0, cash: 1000, pos: [], closed: [], curve: [],
      done: false, res: null, side: 'long', lev: 10, alloc: 50, durMs: 259200000, closePct: {},
      ai: null, aiAt: 0, sig: '',
      orders: [], moon: [], lastTickAt: 0, fPid: '', fTarget: '', round: 0, ms: 0, peak: 0,
      roomId: '', pid: '', name: '', team: '', room: null };
    var S = { market: 'OKX:BTC-USDT', quotes: { 'OKX:BTC-USDT': { p: 50000, r: 0.02 } }, candles: [] };
    var BATTLE_SEED = 1000, BATTLE_HOURS = 72, BATTLE_MS = 72 * 3600 * 1000, BATTLE_FEE = 0.0005,
        BATTLE_ALLOCS = [25, 50, 100], BT_DURS = [3600000, 21600000, 86400000, 259200000, 604800000],
        BT_LEV_TICKS = [1, 25, 50, 75, 100];
    function gameTrack(n, m, e) { CALLS.push([n, m, e === undefined ? null : e]); }
    function toast(msg) { TOASTS.push(String(msg)); }
    function btSave() { SAVED++; }
    function btRender() { RENDERED++; }
    function btFetchAi() {}
    function btMinuteFeed() {}
    function btFinish() { CALLS.push(['finish', null, null]); }
    function t(ko) { return ko; }
    function esc(s) { return String(s); }
    function num(v) { return (v === null || v === undefined || isNaN(v)) ? null : Number(v); }
    function pxText(m, v) { var n = Number(v); return '$' + (isFinite(n) ? n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',') : '—'); }
    function btMoney(v) { var n = Math.round((Number(v) || 0) * 100) / 100; if (n === 0) n = 0; return '$' + n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
    function pctText(r) { return (Number(r) > 0 ? '+' : '') + (Number(r) * 100).toFixed(2) + '%'; }
    function dirClass(v) { return (v === null || v === undefined || isNaN(v)) ? 'flat' : (v > 0 ? 'up' : (v < 0 ? 'dn' : 'flat')); }
    function nativeMarket(m) { return String(m || '').split(':').pop(); }
    function $(id) { return ELS[id] || (ELS[id] = { textContent: '', className: '' }); }
    """
    FNS = ("btIdleLev", "btLevClamp", "btLevTicksHTML", "btLevSliderHTML", "btLevPaint",
           "btLevInput", "btLevCommit", "btPaintOrderCalc",
           "btDurClampMs", "btIdleDur", "btDurTx", "btIdleSubTx", "btDurRowHTML",
           "btIdleMath", "btBase", "btPct", "btCls", "btLiq", "btPnl", "btExit",
           "btPreview", "btPrice", "btEndsAt", "btStart", "btEnter", "btQuickStart",
           "btNotice", "btIntroHTML", "btPaintIdle")

    def ctx(self):
        ctx = quickjs.Context()
        ctx.eval(self.BASE + "\n" + "\n".join(fn_body(HTML, n) for n in self.FNS))
        return ctx

    def calls(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(CALLS)"))

    def test_one_tap_long_10x_uses_real_trade_math(self):
        ctx = self.ctx()
        ctx.eval("btQuickStart('long')")
        self.assertEqual(self.calls(ctx), [["game_start", "ai", None], ["game_trade", "ai", None]])
        self.assertEqual(ctx.eval("BT.on ? 1 : 0"), 1)
        self.assertEqual(ctx.eval("BT.pos.length"), 1)
        pos = json.loads(ctx.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos["m"], "OKX:BTC-USDT")
        self.assertEqual(pos["side"], "long")
        self.assertEqual(pos["lev"], 10)
        self.assertEqual(pos["entry"], 50000)                 # 실제 현재가(btPrice)로 진입
        self.assertAlmostEqual(pos["margin"], 500.0, places=2)
        self.assertAlmostEqual(pos["liq"], 50000 * (1 - 0.95 / 10), places=4)   # 청산가 btLiq
        self.assertAlmostEqual(ctx.eval("BT.cash"), 1000 - 500 - 2.5, places=2)  # 수수료 0.05%×10배=2.5
        self.assertGreaterEqual(ctx.eval("SAVED"), 2)
        self.assertGreaterEqual(ctx.eval("RENDERED"), 2)
        self.assertIn("롱 10x", json.loads(ctx.eval("JSON.stringify(TOASTS)"))[-1])
        self.assertEqual(ctx.eval("BT.side"), "long")

    def test_one_tap_short_50x(self):
        ctx = self.ctx()
        ctx.eval("BT.lev = 50; btQuickStart('short');")
        self.assertEqual(self.calls(ctx), [["game_start", "ai", None], ["game_trade", "ai", None]])
        pos = json.loads(ctx.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos["side"], "short")
        self.assertEqual(pos["lev"], 50)
        self.assertAlmostEqual(pos["margin"], 500.0, places=2)
        self.assertAlmostEqual(pos["liq"], 50000 * (1 + 0.95 / 50), places=4)
        self.assertAlmostEqual(ctx.eval("BT.cash"), 1000 - 500 - 12.5, places=2)   # 500×50×0.0005
        self.assertIn("숏 50x", json.loads(ctx.eval("JSON.stringify(TOASTS)"))[-1])

    def test_one_tap_100x(self):
        ctx = self.ctx()
        ctx.eval("BT.lev = 100; btQuickStart('long');")
        pos = json.loads(ctx.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos["lev"], 100)
        self.assertAlmostEqual(pos["liq"], 50000 * (1 - 0.95 / 100), places=4)
        self.assertAlmostEqual(ctx.eval("BT.cash"), 1000 - 500 - 25, places=2)      # 500×100×0.0005
        self.assertAlmostEqual(pos["margin"], 500.0, places=2)

    def test_one_tap_any_integer_leverage_23x_and_77x(self):
        """1~100 사이 임의 정수 레버리지(23×·77×)도 오차 없이 진입·청산가·수수료·규모가 맞다."""
        ctx = self.ctx()
        ctx.eval("BT.lev = 23; btQuickStart('long');")
        pos = json.loads(ctx.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos["lev"], 23)
        self.assertAlmostEqual(pos["margin"], 500.0, places=2)
        self.assertAlmostEqual(pos["liq"], 50000 * (1 - 0.95 / 23), places=4)
        self.assertAlmostEqual(ctx.eval("BT.cash"), 1000 - 500 - 500 * 23 * 0.0005, places=2)   # 5.75
        self.assertIn("롱 23x", json.loads(ctx.eval("JSON.stringify(TOASTS)"))[-1])

        ctx2 = self.ctx()
        ctx2.eval("BT.lev = 77; btQuickStart('short');")
        pos2 = json.loads(ctx2.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos2["lev"], 77)
        self.assertEqual(pos2["side"], "short")
        self.assertAlmostEqual(pos2["liq"], 50000 * (1 + 0.95 / 77), places=4)
        self.assertAlmostEqual(ctx2.eval("BT.cash"), 1000 - 500 - 500 * 77 * 0.0005, places=2)  # 19.25
        self.assertIn("숏 77x", json.loads(ctx2.eval("JSON.stringify(TOASTS)"))[-1])

    def test_no_price_starts_battle_only_with_toast(self):
        ctx = self.ctx()
        ctx.eval("S.market = 'OKX:NEW-USDT'; delete S.quotes['OKX:NEW-USDT']; btQuickStart('long');")
        self.assertEqual(self.calls(ctx), [["game_start", "ai", None]])   # game_trade 없음
        self.assertEqual(ctx.eval("BT.on ? 1 : 0"), 1)
        self.assertEqual(ctx.eval("BT.pos.length"), 0)
        self.assertIn("시세가 없어요", json.loads(ctx.eval("JSON.stringify(TOASTS)"))[-1])

    def test_double_tap_is_ignored(self):
        ctx = self.ctx()
        ctx.eval("btQuickStart('long');")
        n = ctx.eval("CALLS.length")
        pos = ctx.eval("BT.pos.length")
        ctx.eval("btQuickStart('short');")
        self.assertEqual(ctx.eval("CALLS.length"), n)
        self.assertEqual(ctx.eval("BT.pos.length"), pos)
        self.assertEqual(ctx.eval("BT.pos[0].side"), "long")

    def test_idle_lev_keeps_any_int_1_to_100_and_clamps(self):
        """BT.lev 가 1~100 정수면 그대로, 범위 밖이면 1~100 clamp, 숫자가 아니면 기본 10×."""
        ctx = self.ctx()
        for lev, want in ((1, 1), (5, 5), (7, 7), (23, 23), (25, 25), (50, 50), (77, 77), (100, 100),
                          (0, 1), (-5, 1), (150, 100)):
            ctx.eval("BT.lev = %d;" % lev)
            self.assertEqual(ctx.eval("btIdleLev()"), want, lev)
        ctx.eval("BT.lev = undefined;")
        self.assertEqual(ctx.eval("btIdleLev()"), 10)
        ctx.eval("BT.lev = 'abc';")
        self.assertEqual(ctx.eval("btIdleLev()"), 10)
        self.assertEqual(ctx.eval("btLevClamp(23.4, 10)"), 23)
        self.assertEqual(ctx.eval("btLevClamp(77.6, 10)"), 78)

    def test_idle_preview_matches_real_order_preview(self):
        ctx = self.ctx()
        for lev in (1, 7, 10, 23, 50, 77, 100):
            for alloc in (25, 50, 100):
                ctx.eval("BT.cash = BATTLE_SEED; BT.lev = %d; BT.alloc = %d;" % (lev, alloc))
                a = json.loads(ctx.eval("JSON.stringify(btIdleMath(%d))" % lev))
                b = json.loads(ctx.eval("JSON.stringify(btPreview())"))
                for key in ("margin", "fee", "notional"):
                    self.assertAlmostEqual(a[key], b[key], places=2, msg=(lev, alloc, key))
                self.assertEqual(a["cash"], 1000)
                self.assertEqual(a["alloc"], alloc)

    def test_intro_html_slider_ticks_duration_and_two_buttons(self):
        ctx = self.ctx()
        ctx.eval("BT.lev = 50; BT.cash = 42; BT.alloc = 50;")     # 어제 남은 현금은 무시하고 새 $1,000 시드
        html = ctx.eval("btIntroHTML()")
        # 1×~100× 슬라이더 — 50× 선택
        self.assertRegex(html, r'<input type="range" class="bt-levrange" id="btIdleLev" data-levscope="idle" min="1" max="100" step="1" value="50"')
        self.assertIn('id="btIdleLevVal">50×</b>', html)
        # 초미니 눈금 5개(1·25·50·75·100×) — data-levq, 50×만 on
        for l in (1, 25, 50, 75, 100):
            self.assertIn('data-levq="%d"' % l, html)
        self.assertEqual(html.count("data-levq="), 5)
        self.assertRegex(html, r'data-levq="50" class="on">50×')
        self.assertNotIn("data-btidlev", html)
        # 기간 선택 칩 5개(1h·6h·1d·3d·7d) — 기본 3d=72h 가 on
        for ms in (3600000, 21600000, 86400000, 259200000, 604800000):
            self.assertIn('data-btdur="%d"' % ms, html)
        self.assertRegex(html, r'data-btdur="259200000" class="on">3일')
        self.assertIn('id="btIdleSub">$1,000으로 AI와 3일 대결 · 가입 없음', html)
        self.assertIn('id="btLong"', html)
        self.assertIn('id="btShort"', html)
        self.assertIn("📈 롱 (Long)", html)
        self.assertIn("📉 숏 (Short)", html)
        self.assertNotIn("bt-rules", html)
        self.assertNotIn('id="btStart"', html)
        # 현재 종목·실시간 가격·등락
        self.assertIn("BTC-USDT", html)
        self.assertIn("$50,000.00", html)
        self.assertIn("+2.00%", html)
        # $1,000 시드 · 증거금(50%) · 포지션 · 수수료 0.05% — 50배 기준
        self.assertIn("$1,000.00", html)
        self.assertIn("$500.00", html)
        self.assertIn("(50%)", html)
        self.assertIn("$25,000.00", html)
        self.assertIn("$12.50", html)
        # 방향별 청산가
        self.assertIn("$49,050.00", html)      # 롱 50×: 50,000 × (1 − 0.95/50)
        self.assertIn("$50,950.00", html)      # 숏 50×: 50,000 × (1 + 0.95/50)
        self.assertIn("모의투자 게임입니다", html)

    def test_intro_html_any_value_23x_77x(self):
        ctx = self.ctx()
        for lev in (23, 77):
            ctx.eval("BT.lev = %d; BT.alloc = 50;" % lev)
            html = ctx.eval("btIntroHTML()")
            self.assertIn('value="%d"' % lev, html)
            self.assertIn('id="btIdleLevVal">%d×</b>' % lev, html)
            self.assertIn(px_text(500 * lev), html)                           # 포지션 규모
            self.assertIn(px_text(round(500 * lev * 0.0005 + 1e-9, 2)), html)  # 수수료 0.05%
            self.assertIn(px_text(50000 * (1 - 0.95 / lev)), html)            # 롱 청산가
            self.assertIn(px_text(50000 * (1 + 0.95 / lev)), html)            # 숏 청산가

    def test_paint_idle_updates_live_numbers_and_slider(self):
        ctx = self.ctx()
        ctx.eval("S.quotes['OKX:BTC-USDT'] = { p: 51000, r: -0.015 }; btPaintIdle();")
        px = json.loads(ctx.eval("JSON.stringify(ELS.btIdlePx)"))
        self.assertEqual(px["textContent"], "$51,000.00")
        self.assertIn("dn", px["className"])
        chg = json.loads(ctx.eval("JSON.stringify(ELS.btIdleChg)"))
        self.assertEqual(chg["textContent"], "-1.50%")
        self.assertIn("dn", chg["className"])
        liq_l = json.loads(ctx.eval("JSON.stringify(ELS.btIdleLiqL)"))["textContent"]
        liq_s = json.loads(ctx.eval("JSON.stringify(ELS.btIdleLiqS)"))["textContent"]
        self.assertIn("$46,155.00", liq_l)     # 51,000 × 0.905
        self.assertIn("$55,845.00", liq_s)     # 51,000 × 1.095
        # 슬라이더를 23×로 옮기는 순간 — 값·규모·수수료·청산가가 그 자리에서 바뀐다
        ctx.eval("BT.lev = 23; btPaintIdle();")
        self.assertEqual(ctx.eval("ELS.btIdleLevVal.textContent"), "23×")
        self.assertEqual(ctx.eval("ELS.btIdleLev.value"), "23")
        self.assertEqual(ctx.eval("ELS.btIdleSize.textContent"), "$11,500.00")
        self.assertEqual(ctx.eval("ELS.btIdleFee.textContent"), "$5.75")
        self.assertEqual(ctx.eval("ELS.btIdleLiqL.textContent"), px_text(51000 * (1 - 0.95 / 23)))
        self.assertEqual(ctx.eval("ELS.btIdleLiqS.textContent"), px_text(51000 * (1 + 0.95 / 23)))
        # 대결 중(BT.on)에는 대기 화면을 건드리지 않는다
        ctx.eval("BT.on = true; ELS.btIdlePx.textContent = 'KEEP'; btPaintIdle();")
        self.assertEqual(ctx.eval("ELS.btIdlePx.textContent"), "KEEP")

    def test_lev_input_drives_order_calc_live_for_any_int(self):
        """주문창 레버리지 슬라이더 input — 증거금·포지션·청산가·진입 버튼이 즉시 갱신."""
        ctx = self.ctx()
        ctx.eval("""BT.on = true; BT.cash = 1000; BT.alloc = 50; BT.side = 'long'; BT.lev = 10;
                   btLevInput({ value: '23', getAttribute: function (k) { return k === 'data-levscope' ? 'order' : ''; },
                                style: { setProperty: function () {} } });""")
        self.assertEqual(ctx.eval("BT.lev"), 23)
        self.assertEqual(ctx.eval("ELS.btLevVal.textContent"), "23×")
        self.assertEqual(ctx.eval("ELS.btCalcMargin.textContent"), "$500.00")
        self.assertEqual(ctx.eval("ELS.btCalcSize.textContent"), "$11,500.00")
        self.assertEqual(ctx.eval("ELS.btCalcLiq.textContent"), px_text(50000 * (1 - 0.95 / 23)))
        self.assertEqual(ctx.eval("ELS.btGo.textContent"), "롱 23x · 진입")
        ctx.eval("""BT.side = 'short'; BT.lev = 77;
                   btLevInput({ value: '77', getAttribute: function (k) { return k === 'data-levscope' ? 'order' : ''; },
                                style: { setProperty: function () {} } });""")
        self.assertEqual(ctx.eval("BT.lev"), 77)
        self.assertEqual(ctx.eval("ELS.btLevVal.textContent"), "77×")
        self.assertEqual(ctx.eval("ELS.btCalcSize.textContent"), "$38,500.00")
        self.assertEqual(ctx.eval("ELS.btCalcLiq.textContent"), px_text(50000 * (1 + 0.95 / 77)))
        self.assertEqual(ctx.eval("ELS.btGo.textContent"), "숏 77x · 진입")
        # change — 저장(btSave)
        n = ctx.eval("SAVED")
        ctx.eval("""btLevCommit({ value: '35', getAttribute: function (k) { return k === 'data-levscope' ? 'order' : ''; },
                                style: { setProperty: function () {} } });""")
        self.assertEqual(ctx.eval("SAVED"), n + 1)
        self.assertEqual(ctx.eval("BT.lev"), 35)

    def test_duration_selection_dynamic_ends_at(self):
        """기간 1h·6h·1d·3d·7d — btEndsAt 이 고른 기간 그대로, 원탭 시작도 그 기간으로."""
        ctx = self.ctx()
        for ms, ko in ((3600000, "1시간"), (21600000, "6시간"), (86400000, "1일"),
                       (259200000, "3일"), (604800000, "7일")):
            ctx.eval("BT.durMs = %d; BT.start = 1000000;" % ms)
            self.assertEqual(ctx.eval("btEndsAt()"), 1000000 + ms, ms)
            self.assertEqual(ctx.eval("btIdleDur()"), ms, ms)
            self.assertEqual(ctx.eval("btDurTx(%d)" % ms), ko, ms)
        # 부제·기간 칩 — 고른 기간이 그대로 들어간다
        ctx.eval("BT.durMs = 21600000;")
        html = ctx.eval("btIntroHTML()")
        self.assertIn('id="btIdleSub">$1,000으로 AI와 6시간 대결 · 가입 없음', html)
        self.assertRegex(html, r'data-btdur="21600000" class="on">6시간')
        # 원탭 시작 — 고른 기간으로 대결이 시작된다
        ctx.eval("BT.durMs = 21600000; BT.lev = 10; btQuickStart('long');")
        self.assertEqual(ctx.eval("BT.durMs"), 21600000)
        self.assertEqual(ctx.eval("btEndsAt()"), ctx.eval("BT.start") + 21600000)
        # 범위 밖은 1시간~7일로 clamp, 없으면 기본 72시간(3일) — 옛 저장분 호환
        self.assertEqual(ctx.eval("btDurClampMs(0)"), 72 * 3600 * 1000)
        self.assertEqual(ctx.eval("btDurClampMs(undefined)"), 72 * 3600 * 1000)
        self.assertEqual(ctx.eval("btDurClampMs(60000)"), 3600000)
        self.assertEqual(ctx.eval("btDurClampMs(99 * 86400000)"), 7 * 86400000)
        ctx.eval("delete BT.durMs; BT.start = 5000;")
        self.assertEqual(ctx.eval("btEndsAt()"), 5000 + 72 * 3600 * 1000)
        self.assertEqual(ctx.eval("btIdleDur()"), 259200000)


def px_text(v):
    return "$" + format(round(float(v) + 1e-9, 2), ",.2f")


class OneTapDeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/ 사본이 없는 환경")
        with open(INDEX, encoding="utf-8") as a, open(WEB_INDEX, encoding="utf-8") as b:
            self.assertEqual(a.read(), b.read(), "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


# ── 브라우저(Playwright 가 Chromium 을 띄울 수 있으면) — 실제 원탭 클릭과 집계 1회씩 ──
try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                       # pragma: no cover
    _PW = False


@unittest.skipUnless(_PW, "playwright 가 없어 브라우저 검사를 건너뜁니다")
class OneTapBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib
        import logging
        import sys
        import tempfile
        import threading
        os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="chartping-1tap-br-"))
        os.environ.setdefault("ALERTS_WATCH", "0")
        os.environ.setdefault("ALERTS_BACKUP", "0")
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        sys.path.insert(0, REPO)
        from werkzeug.serving import make_server
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        cls.app = importlib.import_module("app")
        cls.srv = make_server("127.0.0.1", 0, cls.app.app, threaded=True)
        cls.base = "http://127.0.0.1:%d/" % cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
        except Exception:                               # noqa: BLE001
            pass

    def _launch(self, pw):
        try:
            return pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        except Exception as exc:                        # noqa: BLE001
            self.skipTest("Chromium 을 띄우지 못했습니다: %s" % str(exc)[:120])

    def _open_battle(self, page, url):
        # 2026-12-21 첫 화면 랜딩(시안 B)을 이미 본 브라우저로 둔다 — 옛 차트 → 🎮 버튼 흐름 검사
        page.add_init_script("try{localStorage.setItem('cc2:landSeen','1');}catch(e){}")
        page.goto(url, wait_until="load", timeout=60000)
        page.wait_for_selector("#topGame", timeout=15000)
        page.wait_for_timeout(600)
        page.click("#topGame")
        page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=8000)
        page.wait_for_selector("#btLong", timeout=8000)

    def _wait_price(self, page):
        """원탭 진입은 실제 현재가가 있어야 체결된다 — 시세가 올 때까지 잠깐 기다린다."""
        try:
            page.wait_for_function(
                "(() => { const p = document.querySelector('#btIdlePx');"
                " return p && p.textContent.trim() !== '—'; })()", timeout=20000)
        except Exception:                               # noqa: BLE001
            self.skipTest("테스트 환경에서 시세를 받지 못해 원탭 진입을 재현할 수 없습니다")

    def test_idle_card_then_tap_long_enters_progress(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx = br.new_context(viewport={"width": 390, "height": 844}, locale="en-US")
            page = ctx.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:150]))
            self._open_battle(page, self.base + "?lang=en&no_track=1")
            page.wait_for_timeout(400)
            d = page.evaluate("""() => {
              const q = s => document.querySelector(s);
              const r = q('#btIdleLev');
              return {
                range: r ? { type: r.type, min: r.min, max: r.max, step: r.step, value: r.value } : null,
                levVal: q('#btIdleLevVal') ? q('#btIdleLevVal').innerText : '',
                ticks: Array.from(document.querySelectorAll('#btIdleLevTicks button')).map(b => b.innerText),
                durs: Array.from(document.querySelectorAll('#btIdleDur button')).map(b => b.innerText),
                durOn: q('#btIdleDur .on') ? q('#btIdleDur .on').innerText : '',
                rules: !!q('.bt-rules'), start: !!q('#btStart'),
                longBtn: !!q('#btLong'), shortBtn: !!q('#btShort'),
                sub: q('.bt-idle-sub') ? q('.bt-idle-sub').innerText : '',
                btns: Array.from(document.querySelectorAll('#btBody .bt-bigbtn')).length
              };
            }""")
            self.assertEqual(d["range"], {"type": "range", "min": "1", "max": "100", "step": "1", "value": "10"})
            self.assertEqual(d["levVal"], "10×")
            self.assertEqual(d["ticks"], ["1×", "25×", "50×", "75×", "100×"])
            self.assertEqual(d["durs"], ["1h", "6h", "1d", "3d", "7d"])
            self.assertEqual(d["durOn"], "3d")
            self.assertFalse(d["rules"])
            self.assertFalse(d["start"])
            self.assertTrue(d["longBtn"] and d["shortBtn"])
            self.assertEqual(d["btns"], 2)
            self.assertIn("no sign-up", d["sub"])
            self._wait_price(page)
            # 기간을 6h로 → 부제가 바뀐다
            page.click('#btIdleDur [data-btdur="21600000"]')
            page.wait_for_selector('#btIdleDur [data-btdur="21600000"].on', timeout=4000)
            sub6 = page.evaluate("() => document.querySelector('#btIdleSub').innerText")
            self.assertIn("6h vs AI", sub6)
            # 레버리지 슬라이더를 35×로 → 드래그(input)하는 그 자리에서 미리보기 숫자가 바뀐다
            d35 = page.evaluate("""() => {
              const q = s => document.querySelector(s);
              const r = q('#btIdleLev');
              r.value = '35';
              r.dispatchEvent(new Event('input', { bubbles: true }));
              return { levVal: q('#btIdleLevVal').innerText,
                       calc: q('.bt-idle-calc').innerText.replace(/\\s+/g, ' '),
                       liqL: q('#btIdleLiqL').innerText, liqS: q('#btIdleLiqS').innerText,
                       before: JSON.parse(localStorage.getItem('cc2:battle') || 'null') };
            }""")
            self.assertEqual(d35["levVal"], "35×")
            self.assertIn("$17,500.00", d35["calc"])       # 포지션 = 500 × 35
            self.assertIn("$8.75", d35["calc"])            # 수수료 0.05% × 35
            # change → 저장(btSave)
            page.evaluate("""() => { const r = document.querySelector('#btIdleLev');
              r.dispatchEvent(new Event('change', { bubbles: true })); }""")
            page.wait_for_timeout(150)
            # 원탭 [Long] → 바로 진행 화면(실시간 자산·내 포지션)
            page.click("#btLong")
            page.wait_for_selector("#btMyEq", timeout=8000)
            page.wait_for_timeout(600)
            st = page.evaluate("""() => {
              const q = s => document.querySelector(s);
              const p = JSON.parse(localStorage.getItem('cc2:battle') || '{}');
              return { myEq: q('#btMyEq') ? q('#btMyEq').innerText : '',
                       posText: q('#btPosWrap') ? q('#btPosWrap').innerText.replace(/\\s+/g, ' ') : '',
                       idleGone: !q('#btLong'),
                       saved: p };
            }""")
            self.assertTrue(st["idleGone"])
            self.assertTrue(st["myEq"].startswith("$"))
            self.assertIn("LONG 35x", st["posText"])
            sv = st["saved"]
            self.assertTrue(sv.get("on"))
            self.assertEqual(sv.get("lev"), 35)
            self.assertEqual(sv.get("durMs"), 21600000)          # 고른 기간 6h 로 시작
            self.assertEqual(sv.get("side"), "long")
            self.assertEqual(len(sv.get("pos") or []), 1)
            p0 = sv["pos"][0]
            self.assertEqual(p0["lev"], 35)
            self.assertEqual(p0["side"], "long")
            self.assertAlmostEqual(p0["liq"], p0["entry"] * (1 - 0.95 / 35), places=2)
            self.assertAlmostEqual(sv["cash"], 1000 - 500 - 500 * 35 * 0.0005, places=2)   # 수수료 0.05%×35배=8.75
            self.assertEqual([e for e in errs if "favicon" not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_one_tap_sends_game_start_and_trade_once_each(self):
        """원탭 한 번에 game_start 'ai' 1회 · game_trade 'ai' 1회(중복 없음) — 통계 제외가 아닌 방문."""
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx = br.new_context(viewport={"width": 390, "height": 844}, locale="en-US")
            page = ctx.new_page()
            page.add_init_script("""
              window.__SENT = [];
              var _origBeacon = navigator.sendBeacon ? navigator.sendBeacon.bind(navigator) : null;
              navigator.sendBeacon = function (url, blob) {
                try {
                  if (String(url).indexOf('/api/track') >= 0) {
                    Promise.resolve(blob && blob.text ? blob.text() : blob).then(function (txt) { window.__SENT.push(String(txt)); });
                    return true;
                  }
                } catch (e) {}
                return _origBeacon ? _origBeacon(url, blob) : false;
              };
            """)
            # ?play=1 — 게임 링크 자동 오픈(또는 첫 방문 카드)로 원탭 화면을 연다
            page.goto(self.base + "?lang=en&play=1", wait_until="load", timeout=60000)
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=15000)
            page.wait_for_selector("#btLong", timeout=8000)
            page.wait_for_timeout(400)
            self._wait_price(page)
            page.click("#btShort")
            page.wait_for_selector("#btMyEq", timeout=8000)
            page.wait_for_timeout(900)
            raw_sent = page.evaluate("window.__SENT || []")
            evs = []
            for raw in raw_sent:
                try:
                    evs.append(json.loads(raw))
                except Exception:                       # noqa: BLE001
                    pass
            names = [(e.get("event"), e.get("game_mode")) for e in evs if str(e.get("event", "")).startswith("game_")]
            self.assertEqual(names.count(("game_start", "ai")), 1, names)
            self.assertEqual(names.count(("game_trade", "ai")), 1, names)
            self.assertLessEqual(names.count(("game_open", "ai")), 1, names)
            trade = [e for e in evs if e.get("event") == "game_trade"][0]
            self.assertEqual(trade.get("game_mode"), "ai")
            st = page.evaluate("JSON.parse(localStorage.getItem('cc2:battle') || '{}')")
            self.assertEqual(st.get("side"), "short")
            self.assertEqual(st.get("lev"), 10)
            self.assertEqual(len(st.get("pos") or []), 1)
            ctx.close()
            br.close()

    def test_ad_link_auto_opens_new_idle_card(self):
        """광고 링크(?r=ig-ad-battle) → 시안 B 랜딩 CTA 한 번이면 새 원탭 첫 화면이 뜬다."""
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx = br.new_context(viewport={"width": 390, "height": 844}, locale="en-US")
            page = ctx.new_page()
            page.goto(self.base + "?lang=en&r=ig-ad-battle&no_track=1", wait_until="load", timeout=60000)
            page.wait_for_function("getComputedStyle(document.getElementById('landB')).display !== 'none'", timeout=15000)
            page.click("#lbCta")
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=8000)
            page.wait_for_selector("#btLong", timeout=8000)
            d = page.evaluate("""() => ({
              long: !!document.querySelector('#btLong'), short: !!document.querySelector('#btShort'),
              rules: !!document.querySelector('.bt-rules'), start: !!document.querySelector('#btStart'),
              on: !!(JSON.parse(localStorage.getItem('cc2:battle') || '{}').on)
            })""")
            self.assertTrue(d["long"] and d["short"])
            self.assertFalse(d["rules"] or d["start"])
            self.assertFalse(d["on"])                     # 아직 시작 전 — 첫 화면(대기)
            ctx.close()
            br.close()


if __name__ == "__main__":
    unittest.main()
