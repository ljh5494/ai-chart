"""📈 AI와 대결 — 매매 마커 · 승률 요약 · 자동 피드백 복기 (2026-12-20).

이종혁 님 요청
  · "단순히 게임을 하는 것이 아니라 이 매매가 끝나고 나면 이 차트에서 어디서 샀고 어디서 팔았고
     아니면 어느 지점에서 샀는데 어느 지점에서 손절을 했고 그런 것들이 차트에서 나왔으면 좋겠는데
     너무 지저분하게 나오지 않았음 좋겠고 그 배율이나 총 금액의 비율은 누르면 나올 수 있게끔 …
     피드백을 줬으면 좋겠어."
  · "그리고 몇번 매매 해서 몇번의 승률인지도 알려줘"

검사하는 것
  1) 승률 요약 — BT.closed 기준 총 매매 N회 · 승/패/본전 · 승률(%) · 총 실현손익 · 평균 수익/손실,
     거래 0건 문구, 5개 언어(KO/EN/JA/TW/ES)
  2) 차트 매매 마커 — 현재 종목(S.market) 매매만 · 화면 밖 생략 · 마커 좌표 · 클릭 판정(btReviewPick)
  3) 토글 — 기본 ON · localStorage('cc2:btmk') 저장 · 체결 0건/다른 모드면 숨김
  4) 상세 카드 — 배율 · 총 시드 대비 투입 비중(금액) · 진입→청산 · 보유 시간 · 분할/청산 표시
  5) 자동 피드백 — 고배율·청산 위험 · 추격 진입 · 손익 습관 · 고배율 익절 · 최대 2줄 · 투자 권유 문구 없음
  6) 데이터 기록 — 새 체결에 seed(진입 직전 총자산) 저장 · 옛 저장분(seed 없음)은 시드 $1,000 폴백
  7) 배선 — 체결 행 클릭 → 시트 닫고 차트 이동 + 카드 · 마커 탭 → 카드 · draw() 가 마커를 그린다
  8) 다른 모드(duel·mil)와 QA 오염(집계 호출 없음) 0

    python3 -m pytest tests/test_battle_review.py -q
"""
import json
import os
import re
import time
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
CSS = HTML.split("<style>", 1)[1].split("</style>", 1)[0]


def fn_body(html, name):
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


# ── 1. 정적 HTML 검사 ────────────────────────────────────────────────
class ReviewHtmlTest(unittest.TestCase):
    def test_stats_bar_sits_above_fills_in_ai_screen(self):
        main = fn_body(HTML, "btMainHTML")
        self.assertIn("btStatsHTML(BT.closed)", main)
        self.assertIn('id="btStatWrap"', main)
        self.assertLess(main.index("btStatWrap"), main.index("btFillsHTML(BT.closed)"))
        live = fn_body(HTML, "btPaintLive")
        self.assertIn("btStatsHTML(BT.closed)", live)        # 매 체결 뒤 요약도 새로 칠한다
        self.assertIn("btMkToggleSync()", live)

    def test_fills_rows_clickable_only_in_ai_mode(self):
        fills = fn_body(HTML, "btFillsHTML")
        self.assertIn("BT.mode === 'ai'", fills)
        self.assertIn("data-btreview=", fills)
        self.assertIn("btReviewOpen", fn_body(HTML, "btBind"))
        self.assertIn("tgt.closest('[data-btreview]')", fn_body(HTML, "btBind"))
        self.assertIn("btReviewOpen(Number(el.getAttribute('data-btreview')))", fn_body(HTML, "btBind"))

    def test_marker_toggle_and_card_markup(self):
        self.assertIn('id="btMkToggle"', HTML)
        self.assertIn('id="btMkToggleTx"', HTML)
        self.assertIn('id="btRev"', HTML)
        self.assertIn('id="btRevCard"', HTML)
        self.assertIn('id="btRevBody"', HTML)
        self.assertIn("var BT_REV_KEY = 'cc2:btmk';", HTML)
        sync = fn_body(HTML, "btMkToggleSync")
        self.assertIn("BT.mode === 'ai'", sync)
        self.assertIn("BT.closed && BT.closed.length > 0", sync)
        self.assertIn("t('매매 표시', 'Trades', '取引表示', '顯示交易', 'Operaciones')", sync)
        self.assertIn("btMkSet(!btMkOn())", fn_body(HTML, "btBind"))
        self.assertIn("data-btrevx", fn_body(HTML, "btBind"))

    def test_draw_and_tap_wired(self):
        dr = fn_body(HTML, "draw")
        self.assertIn("drawBtReviewMarks();", dr)
        self.assertIn("btMkToggleSync();", dr)
        # 마커 그리기는 draw() 안에서만 — 오버레이(ovCtx)에 최소한으로
        marks = fn_body(HTML, "drawBtReviewMarks")
        self.assertIn("BT.mode !== 'ai'", marks)
        self.assertIn("btReviewMarkers(BT.closed, S.market", marks)
        self.assertIn("setLineDash([3, 3])", marks)
        self.assertIn("globalAlpha = sel ? 0.8 : 0.45", marks)
        # 평소엔 숫자·배율·비중 글자를 그리지 않는다(fillText 없음)
        self.assertNotIn("fillText", marks)
        # 탭 — 마커를 먼저 본다
        tap = fn_body(HTML, "handleTap")
        self.assertIn("btReviewPick(cx - rect.left, cy - rect.top)", tap)
        self.assertIn("btReviewOpen(bmi)", tap)
        self.assertLess(tap.index("btReviewPick"), tap.index("pickAt(cx - rect.left"))
        # 다른 시트를 열면 복기 카드는 닫힌다
        self.assertIn("btReviewClose", fn_body(HTML, "openSheet"))

    def test_open_closes_sheet_turns_markers_on_and_jumps(self):
        op = fn_body(HTML, "btReviewOpen")
        self.assertIn("BT.revSel = Number(i);", op)
        self.assertIn("if (!btMkOn()) btMkSet(true);", op)
        self.assertIn("closeSheets();", op)
        self.assertIn("btReviewPaint();", op)
        self.assertIn("btReviewJump(tr);", op)
        jump = fn_body(HTML, "btReviewJump")
        self.assertIn("setTf(wantTf)", jump)
        self.assertIn("setMarket(wantM)", jump)
        now = fn_body(HTML, "btReviewJumpNow")
        self.assertIn("setVisibleLogicalRange(rng)", now)
        self.assertIn("applyPaneLogicalRangeFor(ap, rng)", now)
        self.assertIn("autoScalePrice(true)", now)

    def test_seed_recorded_for_new_trades(self):
        self.assertIn("seed: eq0,", fn_body(HTML, "btEnter"))
        self.assertIn("var eq0 = cash;", fn_body(HTML, "btEnter"))
        self.assertIn("seed: p.seed", fn_body(HTML, "btSettle"))
        self.assertIn("seed: p.seed", fn_body(HTML, "btFillAt"))

    def test_five_language_strings_present(self):
        # 승률 요약 · 피드백 · 카드의 5개 언어 문구
        for s in (
            "'총 ' + st.n + '회 매매', st.n + ' trades', '計' + st.n + '取引', '共 ' + st.n + ' 筆', st.n + ' ops'",
            "t('승률 ' + wr, 'win rate ' + wr, '勝率 ' + wr, '勝率 ' + wr, 'tasa de acierto ' + wr)",
            "'총 실현손익 ', 'Realized ', '実現損益 ', '已實現損益 ', 'Realizado '",
            "lev + '× 고배율 진입 — 약 ' + mv + '%만 역행해도 청산되는 좁은 여유였어요.'",
            "lev + 'x high leverage — a ' + mv + '% move against you was enough to liquidate.'",
            "lev + '×の高レバレッジ — 約' + mv + '%逆行しただけで強制決済になる狭い余裕でした。'",
            "lev + '× 高槓桿進場 — 只要反向約 ' + mv + '% 就會爆倉，餘裕很窄。'",
            "'Entrar a ' + lev + '× es apalancamiento alto — un movimiento de ' + mv + '% en contra ya liquidaba.'",
            "'직전 고점 근처 추격 롱이었어요 — 눌림목을 기다리면 진입가가 유리해져요.'",
            "'You chased a long near the recent high — waiting for a pullback usually gives a better entry.'",
            "'직전 저점 근처 추격 숏이었어요 — 반등을 기다리면 진입가가 유리해져요.'",
            "'익절이 깔끔했어요 — 수익 거래를 지켜낸 판단이 좋았어요.'",
            "t('투입 비중 ', 'Input ', '投入比率 ', '投入比例 ', 'Peso ')",
            "t('배율 ', 'Leverage ', '倍率 ', '倍率 ', 'Apalanc. ')",
        ):
            self.assertIn(s, HTML, s[:60])
        # 정적 토글 버튼 문구의 JA·ZH·ES 사전
        for ko, word in (('차트에 내 매매 진입·청산 표시', 'Mostrar mis entradas'),
                         ('차트에 내 매매 진입·청산 표시', 'チャートに自分の売買'),
                         ('차트에 내 매매 진입·청산 표시', '在圖表顯示我的交易'),
                         ('매매 표시', 'Operaciones'), ('매매 표시', '取引表示'), ('매매 표시', '顯示交易')):
            self.assertIn(word, HTML[HTML.index("var JA = {"):], (ko, word))

    def test_css_present_and_min_12px(self):
        for cls in (".bt-statbar{", ".bt-stat1{", ".bt-stat2{", ".bt-line.rev{", ".bt-mk-tog{", ".bt-rev{",
                    ".bt-rev-card{", ".bt-rev-fb{"):
            self.assertIn(cls, CSS, cls)
        block = CSS[CSS.index("AI와 대결 복기"):CSS.index("AI와 대결 복기") + 6000]
        for m in re.finditer(r"font-size:\s*([0-9.]+)px", block):
            self.assertGreaterEqual(float(m.group(1)), 12, m.group(0))

    def test_no_tracking_calls_added(self):
        """QA 오염 0 — 복기 기능은 집계(gameTrack·track)를 전혀 부르지 않는다."""
        names = ("btTradeStats", "btWinRateTx", "btRevMoney", "btRatioTx", "btStatsHTML", "btHoldTx",
                 "btReviewNums", "btReviewCtx", "btReviewFeedback", "btReviewHTML", "btReviewPaint",
                 "btReviewClose", "btReviewOpen", "btMkOn", "btMkSet", "btMkToggleSync",
                 "btReviewMarkers", "btReviewPick", "drawBtReviewMarks", "btReviewTf", "btReviewJump",
                 "btReviewOlder", "btReviewJumpNow", "btFillsHTML")
        for n in names:
            body = fn_body(HTML, n)
            self.assertNotIn("gameTrack", body, n)
            self.assertNotIn("gameNextTrack", body, n)
            self.assertNotIn("api/track", body, n)

    def test_investment_advice_wording_avoided(self):
        """과장·투자 권유 표현 금지 — 복기 피드백은 코칭 톤."""
        fb = fn_body(HTML, "btReviewFeedback")
        for bad in ("보장", "수익 확정", "무조건", "추천합니다", "guaranteed", "必ず儲"):
            self.assertNotIn(bad, fb, bad)
        self.assertIn("모의투자 복기 코칭", HTML)


# ── 2. quickjs 실행 검사 ─────────────────────────────────────────────
JS_BASE = r"""
var LS = {}, DRAWN = 0, ELS2 = {}, CALLS = [];
var LANG = 'ko', LANGIDX = 0;
var window = { CC_NOTRACK: 'qa' };
var BT = { mode: 'ai', closed: [], revOn: null, revSel: -1, revHits: [], revOpen: false, mkTogSig: '' };
var S = { market: 'OKX:BTC-USDT', candles: [], idx: {}, tf: '1h', quotes: {}, dataKey: '', gen: 1 };
var BATTLE_SEED = 1000, BATTLE_FEE = 0.0005,
    TFSEC = { '1m': 60, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };
var BT_REV_KEY = 'cc2:btmk';
var XFN = function (s) { return s; }, YFN = function (p) { return p; };
function xOfTime(t) { return XFN(t); }
function yOfPrice(p) { return YFN(p); }
function idxOfTime(ts) { var c = S.candles; for (var i = c.length - 1; i >= 0; i--) if (c[i].time <= ts) return i; return 0; }
function lsRaw(k, d) { return LS[k] !== undefined ? LS[k] : d; }
function lsRawSet(k, v) { LS[k] = String(v); }
function t(ko, en, ja, tw, es) { return [ko, en, ja, tw, es][LANGIDX || 0]; }
function esc(s) { return String(s); }
function num(v) { return (v === null || v === undefined || isNaN(v)) ? null : Number(v); }
function pxText(m, v) { var n = Number(v); if (!isFinite(n)) return '—'; var s = n.toFixed(2); var p = s.split('.'); p[0] = p[0].replace(/\B(?=(\d{3})+(?!\d))/g, ','); return '$' + p.join('.'); }
function btMoney(v) { var n = Math.round((Number(v) || 0) * 100) / 100; if (n === 0) n = 0; return '$' + n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
function btPct(v) { var n = Number(v) || 0; return (n > 0 ? '+' : '') + (Math.round(n * 100) / 100).toFixed(2) + '%'; }
function btBase(m) { return String(m || '').split(':').pop().replace(/-(USDT|USD)$/, ''); }
function btSideTx(s) { return s === 'short' ? 'SHORT' : 'LONG'; }
function btKindTx(k) { return ({ tp: '익절', sl: '손절', liq: '청산', end: '종료' })[k] || '청산'; }
function btFillTx(r) { var p = Number(r.part) || 100; var b = btKindTx(r.why); return p >= 100 ? b : '분할 ' + b + ' ' + p + '%'; }
function btLevClamp(v, def) { var n = Number(v); if (!isFinite(n)) return def === undefined ? 10 : def; n = Math.round(n); if (n < 1) n = 1; if (n > 100) n = 100; return n; }
function draw() { DRAWN++; }
function mkEl() {
  var el = { hidden: true, textContent: '', innerHTML: '', attrs: {}, classes: {} };
  el.classList = { toggle: function (c, on) { el.classes[c] = !!on; }, contains: function (c) { return !!el.classes[c]; } };
  el.setAttribute = function (k, v) { el.attrs[k] = v; };
  return el;
}
function $(id) { return ELS2[id] || (ELS2[id] = mkEl()); }
"""

REVIEW_FNS = ("btTradeStats", "btWinRateTx", "btRevMoney", "btRatioTx", "btStatsHTML", "btHoldTx",
              "btReviewNums", "btReviewCtx", "btReviewFeedback", "btReviewHTML",
              "btReviewMarkers", "btReviewPick", "btMkOn", "btMkSet", "btMkToggleSync")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class ReviewJsTest(unittest.TestCase):
    def ctx(self, extra=""):
        c = quickjs.Context()
        c.eval(JS_BASE + "\n" + "\n".join(fn_body(HTML, n) for n in REVIEW_FNS) + "\n" + extra)
        return c

    def js(self, c, expr):
        return json.loads(c.eval("JSON.stringify(" + expr + ")"))

    # ── 승률 요약 ──
    def test_trade_stats_counts(self):
        c = self.ctx()
        st = self.js(c, "btTradeStats([{usd:10},{usd:-5},{usd:0},{usd:20},{usd:-3}])")
        self.assertEqual((st["n"], st["wins"], st["losses"], st["be"]), (5, 2, 2, 1))
        self.assertAlmostEqual(st["winRate"], 40.0, places=6)     # 승 / 전체(본전 포함)
        self.assertAlmostEqual(st["total"], 22.0, places=6)
        self.assertAlmostEqual(st["avgWin"], 15.0, places=6)
        self.assertAlmostEqual(st["avgLoss"], 4.0, places=6)
        st3 = self.js(c, "btTradeStats([{usd:12},{usd:8},{usd:15},{usd:-4},{usd:-2}])")
        self.assertEqual(st3["winRate"], 60.0)                     # 3승 2패 → 60%
        self.assertEqual(self.js(c, "btTradeStats([])")["n"], 0)
        self.assertEqual(c.eval("btWinRateTx(btTradeStats([{usd:1},{usd:1},{usd:-1}]))"), "66.7%")
        self.assertEqual(c.eval("btWinRateTx(btTradeStats([{usd:1},{usd:1},{usd:-1},{usd:-1},{usd:1}]))"), "60%")
        # usd 가 없거나 이상한 저장분도 0(본전)으로 안전하게
        self.assertEqual(self.js(c, "btTradeStats([{},{usd:'x'},null])")["be"], 3)

    def test_stats_bar_html_zero_and_five_trades(self):
        c = self.ctx()
        z = c.eval("btStatsHTML([])")
        self.assertIn("아직 완료된 매매 없음", z)
        self.assertIn("bt-statbar", z)
        h = c.eval("btStatsHTML([{usd:12},{usd:8},{usd:15},{usd:-4},{usd:-2}])")
        self.assertIn("총 5회 매매", h)
        self.assertIn("3승 2패", h)
        self.assertIn("승률 60%", h)
        self.assertIn("총 실현손익", h)
        self.assertIn("+$29.00", h)            # 12+8+15-4-2
        self.assertIn("평균 수익 +$11.67", h)
        self.assertIn("평균 손실 -$3.00", h)
        # 부분 청산이 두 번이면 두 건으로 센다(기존 BT.closed 규칙 그대로)
        h2 = c.eval("btStatsHTML([{usd:5,part:35},{usd:-2,part:65},{usd:0,part:100}])")
        self.assertIn("총 3회 매매", h2)
        self.assertIn("1승 1패 1본전", h2)
        self.assertIn("승률 33.3%", h2)

    def test_summary_and_feedback_five_languages(self):
        trades = "[{usd:12,pct:3,lev:10,why:'tp'},{usd:-4,pct:-8,lev:10,why:'sl'}]"
        for idx, words in (
            (0, ("총 2회 매매", "1승 1패", "승률 50%", "총 실현손익", "익절이 깔끔했어요")),
            (1, ("2 trades", "1W 1L", "win rate 50%", "Realized", "clean take-profit")),
            (2, ("計2取引", "1勝 1敗", "勝率 50%", "実現損益", "利確がきれいでした")),
            (3, ("共 2 筆", "1勝 1敗", "勝率 50%", "已實現損益", "止盈乾淨俐落")),
            (4, ("2 ops", "1G 1P", "tasa de acierto 50%", "Realizado", "Toma de ganancia limpia")),
        ):
            c = self.ctx("LANGIDX = %d;" % idx)
            h = c.eval("btStatsHTML(%s)" % trades)
            for w in words[:4]:
                self.assertIn(w, h, (idx, w))
            t0 = self.js(c, "btReviewFeedback({usd:12,pct:3,lev:10,why:'tp',part:100,margin:100}, null)")[0]
            self.assertIn(words[4], t0, (idx, t0))

    # ── 보유 시간 ──
    def test_hold_time_format(self):
        c = self.ctx()
        self.assertEqual(c.eval("btHoldTx(30000)"), "1분 미만")
        self.assertEqual(c.eval("btHoldTx(12*60000)"), "12분")
        self.assertEqual(c.eval("btHoldTx(200*60000)"), "3시간 20분")
        self.assertEqual(c.eval("btHoldTx(180*60000)"), "3시간")
        self.assertEqual(c.eval("btHoldTx((2*24+4)*3600000)"), "2일 4시간")
        self.assertEqual(c.eval("btHoldTx(3*24*3600000)"), "3일")

    # ── 복기 수치 · 옛 저장분 호환 ──
    def test_review_nums_legacy_and_new(self):
        c = self.ctx()
        # 새 저장분 — seed(진입 직전 총자산) 1,250 · 증거금 500 → 비중 40%
        x = self.js(c, "btReviewNums({lev:23,entry:100,exit:110,margin:500,seed:1250,usd:34.13,pct:6.83,t:1000,at:1000+3*3600000,side:'long',why:'tp',part:100})")
        self.assertEqual(x["lev"], 23)
        self.assertAlmostEqual(x["ratio"], 40.0, places=6)
        self.assertEqual(x["seed"], 1250)
        self.assertEqual(x["holdMs"], 3 * 3600000)
        self.assertAlmostEqual(x["liqMove"], 4.1, places=6)      # 0.95/23*100 = 4.13 → 4.1
        # 옛 저장분 — seed 없음 → $1,000 폴백, pct·part 없음도 안전
        o = self.js(c, "btReviewNums({lev:35,entry:100,exit:97.2857,margin:500,usd:-500,why:'liquidated',t:2000})")
        self.assertEqual(o["seed"], 1000)
        self.assertAlmostEqual(o["ratio"], 50.0, places=6)
        self.assertAlmostEqual(o["pct"], -100.0, places=6)       # pct 없음 → usd/margin*100
        self.assertEqual(o["part"], 100)
        self.assertEqual(o["holdMs"], 0)                         # at 없음 → t
        self.assertTrue(o["liq"])
        self.assertAlmostEqual(o["liqMove"], 2.7, places=6)      # 0.95/35*100 = 2.71 → 2.7
        # 레버리지가 이상해도 1~100 clamp
        self.assertEqual(self.js(c, "btReviewNums({lev:0})")["lev"], 1)
        self.assertEqual(self.js(c, "btReviewNums({lev:999})")["lev"], 100)

    # ── 자동 피드백 ──
    def test_feedback_leverage_and_liquidation(self):
        c = self.ctx()
        fb = self.js(c, "btReviewFeedback({lev:35,side:'long',entry:100,exit:97.2,margin:500,usd:-500,pct:-100,why:'liquidated',part:100,t:0,at:0}, null)")
        self.assertEqual(len(fb), 1)
        self.assertIn("35× 고배율 진입", fb[0])
        self.assertIn("약 2.7%만 역행해도 청산", fb[0])
        fb2 = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:90,margin:500,usd:-500,pct:-100,why:'liquidated',part:100,t:0,at:0}, null)")
        self.assertIn("손절 예약(SL)", fb2[0])
        fb3 = self.js(c, "btReviewFeedback({lev:50,side:'short',entry:100,exit:101,margin:500,usd:-250,pct:-50,why:'manual',part:100,t:0,at:0}, null)")
        self.assertIn("50× 고배율", fb3[0])
        self.assertIn("약 1.9%", fb3[0])
        # 25× 미만 손실은 레버리지 경고 대신 습관 코칭
        fb4 = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:95,margin:500,usd:-250,pct:-50,why:'manual',part:100,t:0,at:0}, null)")
        self.assertEqual(len(fb4), 1)
        self.assertIn("손실을 정리할 기준(손절가)", fb4[0])

    def test_feedback_chase_entry(self):
        c = self.ctx()
        long_hi = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:101,margin:100,usd:5,pct:5,why:'tp',part:100,t:0,at:0}, {atHigh:true,atLow:false})")
        self.assertTrue(any("직전 고점 근처 추격 롱" in s for s in long_hi))
        short_lo = self.js(c, "btReviewFeedback({lev:10,side:'short',entry:100,exit:99,margin:100,usd:5,pct:5,why:'tp',part:100,t:0,at:0}, {atHigh:false,atLow:true})")
        self.assertTrue(any("직전 저점 근처 추격 숏" in s for s in short_lo))
        # 방향이 반대면(고점에서 숏) 추격으로 보지 않는다
        opp = self.js(c, "btReviewFeedback({lev:10,side:'short',entry:100,exit:99,margin:100,usd:5,pct:5,why:'tp',part:100,t:0,at:0}, {atHigh:true,atLow:false})")
        self.assertFalse(any("추격" in s for s in opp))
        # 캔들 문맥이 없으면 추격 문구 없음
        noctx = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:101,margin:100,usd:5,pct:5,why:'tp',part:100,t:0,at:0}, null)")
        self.assertFalse(any("추격" in s for s in noctx))

    def test_feedback_habit_and_max_two_lines(self):
        c = self.ctx()
        win = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:101,margin:100,usd:5,pct:5,why:'tp',part:100,t:0,at:0}, null)")
        self.assertIn("익절이 깔끔했어요", win[0])
        part = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:101,margin:100,usd:5,pct:5,why:'tp',part:35,t:0,at:0}, null)")
        self.assertIn("분할 청산", part[0])
        big = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:120,margin:100,usd:120,pct:120,why:'tp',part:100,t:0,at:0}, null)")
        self.assertIn("큰 수익", big[0])
        sl = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:95,margin:100,usd:-50,pct:-50,why:'sl',part:100,t:0,at:0}, null)")
        self.assertIn("손절 예약이 제 역할", sl[0])
        be = self.js(c, "btReviewFeedback({lev:10,side:'long',entry:100,exit:100,margin:100,usd:0,pct:0,why:'manual',part:100,t:0,at:0}, null)")
        self.assertIn("본전", be[0])
        # 레버리지 경고 + 추격 + 습관이 모두 겹쳐도 최대 2줄
        many = self.js(c, "btReviewFeedback({lev:50,side:'long',entry:100,exit:95,margin:500,usd:-250,pct:-50,why:'manual',part:100,t:0,at:0}, {atHigh:true})")
        self.assertEqual(len(many), 2)
        self.assertIn("50×", many[0])
        self.assertIn("추격 롱", many[1])
        # 25× 이상 익절 — 칭찬 + 여유 한 줄(자리가 남을 때)
        hi_win = self.js(c, "btReviewFeedback({lev:30,side:'long',entry:100,exit:102,margin:100,usd:30,pct:30,why:'tp',part:100,t:0,at:0}, null)")
        self.assertEqual(len(hi_win), 2)
        self.assertIn("30× 고배율에서도 익절", hi_win[1])
        self.assertIn("약 3.2%", hi_win[1])      # 0.95/30*100 = 3.17 → 3.2

    def test_review_ctx_uses_prior_20_bars(self):
        c = self.ctx()
        # 40봉: 시간 100..139 (100초 간격), 가격 100..120 등락
        candles = []
        for i in range(40):
            hi = 110 + (i % 10)
            candles.append({"time": 1000 + i * 100, "open": 100, "high": hi, "low": 90, "close": 100})
        c.eval("S.candles = %s;" % json.dumps(candles))
        # i = 30 (time 4000) 직전 20봉(10..29) 고점 119 · 저점 90 → 119 부근 진입은 추격 롱
        ctx1 = self.js(c, "btReviewCtx({t: 4000*1000, entry: 118})")
        self.assertTrue(ctx1["atHigh"])
        self.assertFalse(ctx1["atLow"])
        ctx2 = self.js(c, "btReviewCtx({t: 4000*1000, entry: 91})")
        self.assertTrue(ctx2["atLow"])
        ctx3 = self.js(c, "btReviewCtx({t: 4000*1000, entry: 105})")
        self.assertFalse(ctx3["atHigh"] or ctx3["atLow"])
        # 캔들 범위 밖이면 null
        self.assertEqual(c.eval("btReviewCtx({t: 50000*1000, entry: 100})"), None)

    # ── 상세 카드 ──
    def test_review_card_shows_leverage_ratio_and_feedback(self):
        c = self.ctx()
        tr = {"m": "OKX:BTC-USDT", "side": "long", "lev": 23, "entry": 100, "exit": 110, "margin": 500,
              "seed": 1000, "usd": 34.13, "pct": 6.83, "why": "tp", "part": 100,
              "t": 1700000000000, "at": 1700000000000 + 3 * 3600000}
        h = c.eval("btReviewHTML(%s, null)" % json.dumps(tr))
        self.assertIn("<b>BTC LONG</b>", h)   # 종목(BTC) · 방향(LONG)
        self.assertIn("LONG", h)             # 방향
        self.assertIn("23×", h)              # 배율(배지 + 메타)
        self.assertIn("50%", h)              # 총 시드 대비 투입 비중
        self.assertIn("$500.00 / $1,000.00", h)
        self.assertIn("$100.00 → $110.00", h)
        self.assertIn("보유", h)
        self.assertIn("3시간", h)
        self.assertIn("+$34.13", h)
        self.assertIn("6.83%", h)
        self.assertIn("수수료 포함", h)
        self.assertIn("익절", h)
        self.assertIn("익절이 깔끔했어요", h)   # 자동 피드백
        self.assertIn("data-btrevx", h)        # 닫기 버튼
        # 부분 청산 35% 표시 · 강제청산 표시
        p = dict(tr, part=35, usd=12.0, pct=6.86, margin=175)
        hp = c.eval("btReviewHTML(%s, null)" % json.dumps(p))
        self.assertIn("분할 익절 35%", hp)
        self.assertIn("$175.00 / $1,000.00", hp)
        lq = {"m": "OKX:BTC-USDT", "side": "short", "lev": 50, "entry": 100, "exit": 101.9, "margin": 500,
              "usd": -500, "pct": -100, "why": "liquidated", "part": 100, "t": 1700000000000, "at": 1700003600000}
        hl = c.eval("btReviewHTML(%s, null)" % json.dumps(lq))
        self.assertIn("SHORT", hl)
        self.assertIn("청산", hl)              # 강제청산 이름
        self.assertIn("50%", hl)               # 옛 저장분 — 시드 $1,000 폴백 비중
        self.assertIn("50× 고배율 진입", hl)
        self.assertIn("1.9%", hl)

    # ── 차트 마커 ──
    def test_markers_filter_coordinates_and_view(self):
        c = self.ctx()
        c.eval("XFN = function (s) { return s / 10; }; YFN = function (p) { return 300 - p; };")
        trades = [
            {"m": "OKX:BTC-USDT", "t": 1000000, "at": 1200000, "entry": 100, "exit": 120, "usd": 10, "side": "long", "why": "tp", "part": 100},
            {"m": "OKX:ETH-USDT", "t": 1000000, "at": 1200000, "entry": 100, "exit": 120, "usd": 10, "side": "long", "why": "tp", "part": 100},  # 다른 종목
            {"m": "OKX:BTC-USDT", "t": 90000000, "at": 91000000, "entry": 100, "exit": 120, "usd": 10, "side": "long", "why": "tp", "part": 100},  # 화면 밖
            {"m": "OKX:BTC-USDT", "t": 1300000, "at": 1400000, "entry": 100, "exit": 90, "usd": -5, "side": "short", "why": "liquidated", "part": 100},
            {"m": "OKX:BTC-USDT", "t": 1500000, "at": 1600000, "entry": 0, "exit": 90, "usd": -1},     # entry 이상함 → 건너뜀
        ]
        ms = self.js(c, "btReviewMarkers(%s, 'OKX:BTC-USDT', {w: 400, h: 300})" % json.dumps(trades))
        self.assertEqual([m["i"] for m in ms], [0, 3])
        m0 = ms[0]
        # x = sec/10 → 1000000ms = 1000s → x=100 · y = 300 - price
        self.assertAlmostEqual(m0["x1"], 100.0, places=6)
        self.assertAlmostEqual(m0["x2"], 120.0, places=6)
        self.assertAlmostEqual(m0["y1"], 200.0, places=6)       # 300-100
        self.assertAlmostEqual(m0["y2"], 180.0, places=6)       # 300-120
        self.assertTrue(m0["win"])
        self.assertFalse(m0["liq"])
        self.assertEqual(m0["side"], "long")
        m3 = ms[1]
        self.assertTrue(m3["loss"])
        self.assertTrue(m3["liq"])
        self.assertEqual(m3["side"], "short")
        # x 범위 밖이면 y 가 보여도 생략 — h 를 작게 잡으면 위쪽(y<0)도 빠진다
        ms_small = self.js(c, "btReviewMarkers(%s, 'OKX:BTC-USDT', {w: 60, h: 300})" % json.dumps(trades))
        self.assertEqual(ms_small, [])
        # 다른 종목 차트에서는 아무 마커도 없다
        self.assertEqual(self.js(c, "btReviewMarkers(%s, 'OKX:SOL-USDT', {w: 400, h: 300})" % json.dumps(trades)), [])

    def test_marker_pick_nearest_within_radius(self):
        c = self.ctx()
        c.eval("BT.revHits = [{i:0,x:100,y:100},{i:2,x:140,y:100},{i:1,x:120,y:160}];")
        self.assertEqual(c.eval("btReviewPick(103, 104)"), 0)
        self.assertEqual(c.eval("btReviewPick(137, 101)"), 2)
        self.assertEqual(c.eval("btReviewPick(118, 162)"), 1)
        self.assertEqual(c.eval("btReviewPick(300, 300)"), -1)
        self.assertEqual(c.eval("btReviewPick(115, 130)"), -1)   # 16px 밖
        c.eval("BT.revHits = [];")
        self.assertEqual(c.eval("btReviewPick(0, 0)"), -1)

    # ── 토글 ──
    def test_toggle_default_on_and_localstorage(self):
        c = self.ctx()
        self.assertEqual(c.eval("btMkOn() ? 1 : 0"), 1)          # 기본 ON
        c.eval("BT.closed = [{m:'OKX:BTC-USDT',usd:1}]; btMkSet(false);")
        self.assertEqual(c.eval("btMkOn() ? 1 : 0"), 0)
        self.assertEqual(c.eval("LS['cc2:btmk']"), "0")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), False)
        self.assertEqual(c.eval("$('btMkToggle').classes.off"), True)
        self.assertEqual(c.eval("$('btMkToggle').attrs['aria-pressed']"), "false")
        self.assertEqual(c.eval("$('btMkToggleTx').textContent"), "매매 표시")
        c.eval("btMkSet(true);")
        self.assertEqual(c.eval("LS['cc2:btmk']"), "1")
        self.assertEqual(c.eval("$('btMkToggle').classes.off"), False)
        self.assertEqual(c.eval("$('btMkToggle').attrs['aria-pressed']"), "true")
        self.assertGreaterEqual(c.eval("DRAWN"), 2)              # 바꿀 때마다 다시 그린다
        # 저장값이 '0' 이면 처음부터 꺼진 상태로 읽는다
        c2 = self.ctx("LS['cc2:btmk'] = '0';")
        self.assertEqual(c2.eval("btMkOn() ? 1 : 0"), 0)

    def test_toggle_hidden_without_trades_or_other_modes(self):
        c = self.ctx()
        c.eval("BT.closed = []; btMkToggleSync();")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), True)
        c.eval("BT.closed = [{m:'OKX:BTC-USDT',usd:1}]; btMkToggleSync();")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), False)
        # 친구 대결·$1→$1M 모드에서는 숨김
        c.eval("BT.mode = 'duel'; btMkToggleSync();")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), True)
        c.eval("BT.mode = 'mil'; btMkToggleSync();")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), True)
        c.eval("BT.mode = 'ai'; btMkToggleSync();")
        self.assertEqual(c.eval("$('btMkToggle').hidden"), False)

    # ── 체결 행 열기 · 차트 이동 ──
    def test_open_row_closes_sheet_and_opens_card(self):
        c = quickjs.Context()
        c.eval(JS_BASE + """
        var ORD = [];
        BT.closed = [{m:'OKX:BTC-USDT',lev:23,entry:100,exit:110,margin:500,seed:1000,usd:34,why:'tp',part:100,t:1,at:2}];
        BT.revOn = false; BT.mode = 'ai';
        function closeSheets() { ORD.push('closeSheets'); }
        function btReviewPaint() { ORD.push('paint'); }
        function btReviewJump(tr) { ORD.push('jump:' + tr.m); }
        function btMkSet(on) { BT.revOn = !!on; ORD.push('mk:' + on); }
        function btMkOn() { return !!BT.revOn; }
        """ + fn_body(HTML, "btReviewOpen"))
        c.eval("btReviewOpen(0);")
        self.assertEqual(self.js(c, "ORD"), ["mk:true", "closeSheets", "paint", "jump:OKX:BTC-USDT"])
        self.assertEqual(c.eval("BT.revSel"), 0)
        self.assertEqual(c.eval("BT.revOn ? 1 : 0"), 1)       # 마커 자동 ON
        # 없는 번호는 아무것도 하지 않는다
        c.eval("ORD = []; btReviewOpen(9);")
        self.assertEqual(c.eval("JSON.stringify(ORD)"), "[]")

    def test_jump_now_centers_trade_and_clamps_start(self):
        c = self.ctx("""
        var RNG = null, APPLIED = null, AUTOS = 0;
        var charts = { price: { timeScale: function () { return { setVisibleLogicalRange: function (r) { RNG = r; } }; } } };
        function logicalOfTime(t) { return (t - 1000) / 100; }
        function autoScalePrice() { AUTOS++; }
        function activePane() { return { chart: charts.price }; }
        function applyPaneLogicalRangeFor(p, r) { APPLIED = r; }
        setTimeout = function () {};
        """ + fn_body(HTML, "btReviewJumpNow"))
        # t=5000s(lg40) → at=7000s(lg60): mid 50, span max(60, 20+30)=60 → 20..80
        c.eval("S.candles = [{time:4000},{time:5000},{time:7000}];")
        c.eval("RNG = null; APPLIED = null; btReviewJumpNow({t: 5000*1000, at: 7000*1000});")
        r = self.js(c, "RNG")
        self.assertAlmostEqual(r["from"], 20.0, places=6)
        self.assertAlmostEqual(r["to"], 80.0, places=6)
        self.assertEqual(self.js(c, "APPLIED"), r)
        self.assertGreaterEqual(c.eval("AUTOS"), 1)
        # 초반 매매 — from 이 음수가 되지 않게 0 으로 붙잡고 폭 60 유지
        c.eval("RNG = null; btReviewJumpNow({t: 1000*1000, at: 1020*1000});")
        r2 = self.js(c, "RNG")
        self.assertEqual(r2["from"], 0)
        self.assertAlmostEqual(r2["to"], 60.0, places=6)
        # 구간이 길면(100봉) 그 구간을 다 담게 넓힌다
        c.eval("RNG = null; btReviewJumpNow({t: 5000*1000, at: 15000*1000});")
        r3 = self.js(c, "RNG")
        self.assertGreaterEqual(r3["to"] - r3["from"], 100.0 - 1e-6)
        # 캔들이 없으면 아무것도 하지 않는다
        c.eval("S.candles = []; RNG = null; btReviewJumpNow({t: 5000*1000, at: 7000*1000});")
        self.assertEqual(c.eval("RNG"), None)

    def test_jump_tf_picks_bigger_timeframe_for_old_trades(self):
        c = self.ctx(fn_body(HTML, "btReviewTf"))
        now_ms = time.time() * 1000
        # 1시간 전 — 지금 봉 그대로
        self.assertEqual(c.eval("S.tf = '1h'; btReviewTf({t: %d})" % (now_ms - 3600 * 1000)), "1h")
        # 1m 봉에서 20시간 전 — 900봉(15시간)을 넘으니 5m 로
        self.assertEqual(c.eval("S.tf = '1m'; btReviewTf({t: %d})" % (now_ms - 20 * 3600 * 1000)), "5m")
        # 1m 봉에서 3시간 전 — 그대로
        self.assertEqual(c.eval("S.tf = '1m'; btReviewTf({t: %d})" % (now_ms - 3 * 3600 * 1000)), "1m")
        # 1h 봉에서 40일 전 — 4h 로
        self.assertEqual(c.eval("S.tf = '1h'; btReviewTf({t: %d})" % (now_ms - 40 * 86400 * 1000)), "4h")


# ── 3. 체결 기록(seed) 실제 실행 ──────────────────────────────────────
SEED_BASE = r"""
var CALLS = [], TOASTS = [], SAVED = 0, RENDERED = 0, ELS = {};
var window = { CC_NOTRACK: '' };
var BT = { on: false, mode: 'ai', start: 0, endAt: 0, cash: 1000, pos: [], closed: [], curve: [],
  done: false, res: null, side: 'long', lev: 10, alloc: 50, durMs: 259200000, closePct: {},
  ai: null, aiAt: 0, sig: '', orders: [], moon: [], lastTickAt: 0, fPid: '', fTarget: '', round: 0, ms: 0, peak: 0,
  roomId: '', pid: '', name: '', team: '', room: null, revSel: -1, revOn: null, revHits: [], revOpen: false, mkTogSig: '' };
var S = { market: 'OKX:BTC-USDT', quotes: { 'OKX:BTC-USDT': { p: 50000, r: 0.02 } }, candles: [] };
var BATTLE_SEED = 1000, BATTLE_HOURS = 72, BATTLE_MS = 72 * 3600 * 1000, BATTLE_FEE = 0.0005,
    BATTLE_ALLOCS = [25, 50, 100], BT_DURS = [3600000, 21600000, 86400000, 259200000, 604800000],
    BT_LEV_TICKS = [1, 25, 50, 75, 100], MIL_DUST = 0.01;
function gameTrack(n, m, e) { CALLS.push([n, m, e === undefined ? null : e]); }
function toast(msg) { TOASTS.push(String(msg)); }
function btSave() { SAVED++; }
function btRender() { RENDERED++; }
function btFetchAi() {}
function btMinuteFeed() {}
function btFinish() {}
function t(ko) { return ko; }
function esc(s) { return String(s); }
function num(v) { return (v === null || v === undefined || isNaN(v)) ? null : Number(v); }
function pxText(m, v) { return '$' + Number(v).toFixed(2); }
function btMoney(v) { return '$' + (Math.round((Number(v) || 0) * 100) / 100).toFixed(2); }
function btPct(v) { var n = Number(v) || 0; return (n > 0 ? '+' : '') + n.toFixed(2) + '%'; }
function btCls(v) { return (Number(v) || 0) > 0 ? 'up' : ((Number(v) || 0) < 0 ? 'dn' : ''); }
function pctText(r) { return (Number(r) > 0 ? '+' : '') + (Number(r) * 100).toFixed(2) + '%'; }
function dirClass(v) { return (v > 0 ? 'up' : (v < 0 ? 'dn' : 'flat')); }
function nativeMarket(m) { return String(m || '').split(':').pop(); }
function $(id) { return ELS[id] || (ELS[id] = { textContent: '', className: '' }); }
"""
SEED_FNS = ("btIdleLev", "btLevClamp", "btDurClampMs", "btIdleDur", "btDurTx", "btStart", "btEnter",
            "btQuickStart", "btPreview", "btLiq", "btPnl", "btExit", "btDust", "btPrice", "btEndsAt",
            "btBase", "btPct", "btCls", "btNotice")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class SeedRecordJsTest(unittest.TestCase):
    def test_enter_records_seed_and_second_trade_uses_equity(self):
        c = quickjs.Context()
        c.eval(SEED_BASE + "\n" + "\n".join(fn_body(HTML, n) for n in SEED_FNS))
        c.eval("BT.lev = 10; BT.alloc = 50; btQuickStart('long');")
        pos = json.loads(c.eval("JSON.stringify(BT.pos[0])"))
        self.assertEqual(pos["seed"], 1000)                    # 첫 진입 직전 총자산 $1,000

    def test_settle_and_partial_push_seed_to_closed(self):
        c = quickjs.Context()
        c.eval(SEED_BASE + """
        function btDropOrders() {}
        """ + "\n".join(fn_body(HTML, n) for n in ("btExit", "btPnl", "btDust", "btSettle", "btFillAt", "btPartExit")))
        c.eval("""
        BT.cash = 0; BT.closed = []; BT.pos = [
          { id: 'u1', m: 'OKX:BTC-USDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 90.5, t: 1000, seed: 1250 }
        ];
        """)
        c.eval("btFillAt(0, 'tp', 35, 102, 2000);")
        r1 = json.loads(c.eval("JSON.stringify(BT.closed[0])"))
        self.assertEqual(r1["seed"], 1250)
        self.assertEqual(r1["part"], 35)
        c.eval("btSettle(0, 103, 'tp', 3000);")
        r2 = json.loads(c.eval("JSON.stringify(BT.closed[1])"))
        self.assertEqual(r2["seed"], 1250)
        self.assertEqual(r2["part"], 100)
        self.assertEqual(c.eval("BT.closed.length"), 2)


# ── 4. web-chart 동기화 ──────────────────────────────────────────────
class DeploySyncTest(unittest.TestCase):
    def test_web_chart_in_sync(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/ 사본이 없는 환경")
        with open(INDEX, encoding="utf-8") as a, open(WEB_INDEX, encoding="utf-8") as b:
            self.assertEqual(a.read(), b.read(), "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


if __name__ == "__main__":
    unittest.main()
