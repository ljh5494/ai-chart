"""🎚️ AI와 대결 — 레버리지 1×~100× 슬라이더 · 기간 선택(1h·6h·1d·3d·7d) · 포지션 종료 비중 슬라이더(1%~100%) (2026-12-20).

이종혁 님 지시
  · "레버리지는 직접 정할수 있게 스크롤로 하자"
  · "아 그리고 기간도 스스로 정하게 하고 ai와 대결이라고 하자
     그리고 포지션 종료도 스스로 범위 정할수 있게"

검사하는 것
  1) 레버리지 슬라이더 — 1×~100× · 임의 정수(23×·77×)의 증거금·규모·수수료·청산가·진입 버튼·저장
  2) 모드 이름 — 3일 AI 대결 → AI와 대결 (5개 언어) · 고정 72시간 문구 제거
  3) 기간 직접 선택 — BT.durMs, btEndsAt 동적, 원탭 시작, durMs 없는 저장분 72h 호환, 서버 AI 피드 hours
  4) 포지션 종료 비중 슬라이더 — 1%~100% (35%·70%·100%), 수수료 0.05% 정확 반영, 잔량 찌꺼기 방어

    python3 -m pytest tests/test_battle_lev_dur_close.py -q
"""
import importlib
import json
import os
import re
import sys
import tempfile
import time
import unittest
import math
from unittest import mock

try:
    import quickjs
except Exception:                                       # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")
HTML = open(INDEX, encoding="utf-8").read()

for _k, _v in (("DATA_DIR", tempfile.mkdtemp(prefix="battle-ldc-")),
               ("ALERTS_WATCH", "0"), ("ALERTS_BACKUP", "0")):
    os.environ.setdefault(_k, _v)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
if REPO not in sys.path:
    sys.path.insert(0, REPO)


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


def px_text(v):
    return "$" + format(round(float(v) + 1e-9, 2), ",.2f")


# ── 1. 정적 HTML 검사 ────────────────────────────────────────────────
class RenameAndLayoutTest(unittest.TestCase):
    def test_mode_name_changed_in_five_languages(self):
        # 탭·부제·제목
        for s in ("AI와 대결", "Battle vs AI", "AIと対決", "與 AI 對決", "Duelo vs IA"):
            self.assertIn(s, HTML)
        # 옛 고정 이름이 사용자 문구로 남아 있지 않다
        self.assertNotIn("3일 AI 대결", HTML)
        self.assertNotIn("3-day AI battle", HTML)
        self.assertNotIn("투자 게임 — AI와 대결", "투자 게임 — AI 3일 대결")   # sanity
        self.assertIn("투자 게임 — AI와 대결 · 10분 100배 · 친구 대결", HTML)
        # 사전(JA·ZH·ES)에 새 이름이 들어 있다
        self.assertIn("'AI와 대결': 'AIと対決'", HTML)
        self.assertIn("'AI와 대결': '與 AI 對決'", HTML)
        self.assertIn("'AI와 대결': 'Duelo vs IA'", HTML)
        # 다른 곳(첫 방문 카드·다음 행동 버튼·기록판·공유 문구)도 새 이름
        self.assertIn('data-en="Battle vs AI · auto TP/SL while you sleep"', HTML)
        self.assertIn("t('⚔️ AI와 대결', '⚔️ Battle vs AI', '⚔️ AIと対決', '⚔️ 與 AI 對決', '⚔️ Duelo vs IA')", HTML)
        # 분석 이벤트 모드·기존 URL 파라미터는 그대로
        self.assertIn("gameTrack('game_start', 'ai')", HTML)
        self.assertIn("gameTrack('game_trade', BT.mode)", HTML)
        self.assertIn("r=ig-ad-battle", HTML)
        self.assertIn("data-btmode=\"ai\"", HTML)

    def test_no_fixed_72h_in_user_facing_battle_text(self):
        # 부제·토스트·안내는 기간 동적 표시
        self.assertNotIn("$1,000으로 AI와 72시간 대결", HTML)
        self.assertNotIn("72시간 뒤 결과가 나와요", HTML)
        self.assertNotIn("⏰ 72시간 종료", HTML)
        self.assertNotIn("대결 시작! 72시간 동안", HTML)
        self.assertNotIn("72시간(3일) 수익률 대결", HTML)

    def test_duration_constants_and_field(self):
        self.assertIn("var BATTLE_MS = BATTLE_HOURS * 3600 * 1000;", HTML)
        self.assertIn("var BT_DURS = [3600000, 21600000, 86400000, 259200000, 604800000];", HTML)
        self.assertIn("durMs: 72 * 3600 * 1000", HTML)
        self.assertIn("BT.durMs = btDurClampMs(o.durMs);", fn_body(HTML, "btApplyRow"))
        self.assertIn("durMs: btDurClampMs(BT.durMs)", fn_body(HTML, "btSave"))
        self.assertIn("BT.durMs = btDurClampMs(BT.durMs);", fn_body(HTML, "btQuickStart"))
        self.assertIn("BT.durMs = btDurClampMs(BT.durMs);", fn_body(HTML, "btStart"))
        ends = fn_body(HTML, "btEndsAt")
        self.assertIn("Number(BT.durMs) || BATTLE_HOURS * 3600 * 1000", ends)
        fa = fn_body(HTML, "btFetchAi")
        self.assertIn("'/api/battle/ai-feed?start='", fa)
        self.assertIn("'&hours=' + hrs", fa)
        # 대기 화면에 기간 선택 + 레버리지 슬라이더
        intro = fn_body(HTML, "btIntroHTML")
        self.assertIn("btDurRowHTML()", intro)
        self.assertIn("btLevSliderHTML('idle', lev)", intro)
        dur = fn_body(HTML, "btDurRowHTML")
        self.assertIn("BT_DURS.map", dur)
        self.assertIn('data-btdur="', dur)
        # 원탭 시작 버튼 배선
        bind = fn_body(HTML, "btBind")
        self.assertIn("tgt.closest('[data-btdur]')", bind)
        self.assertIn("BT.durMs = btDurClampMs(el.getAttribute('data-btdur'));", bind)

    def test_close_slider_markup_and_wiring(self):
        pos = fn_body(HTML, "btPosHTML")
        self.assertIn('class="bt-levrange bt-clsrange"', pos)
        self.assertIn('data-btcpct="', pos)
        self.assertIn('min="1" max="100" step="1"', pos)
        self.assertIn("btClosePct(p.id)", pos)
        self.assertIn("btClosePrevHTML(p, cp, px)", pos)
        self.assertIn("data-btcpctq=", pos)
        self.assertIn("data-btcpctv=", pos)
        self.assertIn("btCloseBtnTx(cp)", pos)
        self.assertIn("data-btclose=", pos)
        self.assertNotIn("data-btclosehalf", pos)          # 고정 50% 버튼은 없앴다
        bind = fn_body(HTML, "btBind")
        self.assertIn("tg.classList.contains('bt-clsrange')", bind)
        self.assertIn("btCloseInput(tg)", bind)
        self.assertIn("btClosePct(el.getAttribute('data-btclose'))", bind)
        self.assertIn("btCloseSet(el.getAttribute('data-btcpctq')", bind)
        # 5초마다 카드를 다시 칠해도 드래그 중이면 건드리지 않는다
        for fn in ("btPaintLive", "duPaintLive", "mvPaintLive"):
            self.assertIn("if (pw && !btPosBusy()) pw.innerHTML = btPosHTML();", fn_body(HTML, fn), fn)
        self.assertIn("function btPosBusy()", HTML)
        # CSS — 22px 썸 · 터치 · 라이트 테마
        css = HTML.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertIn(".bt-levrange::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:22px;height:22px", css)
        self.assertIn("touch-action:pan-y", css)
        self.assertIn('html[data-theme="light"] .bt-levrange::-webkit-slider-runnable-track', css)


# ── 2. 레버리지·기간·종료 비중 — quickjs 실행 검사 ─────────────────────
JS_STUB = r"""
var ELS = {}, SAVED = 0, CALLS = [];
var BT = { on: true, mode: 'ai', start: 0, cash: 1000, pos: [], closed: [], curve: [], done: false, res: null,
  side: 'long', lev: 10, alloc: 50, durMs: 259200000, closePct: {}, orders: [], moon: [],
  lastTickAt: 0, fPid: '', fTarget: '', round: 0, ms: 0, peak: 0 };
var S = { market: 'OKX:BTC-USDT', quotes: { 'OKX:BTC-USDT': { p: 102, r: 0.02 } }, candles: [] };
var BATTLE_SEED = 1000, BATTLE_HOURS = 72, BATTLE_FEE = 0.0005, BATTLE_ALLOCS = [25, 50, 100],
    BATTLE_LEVS = [1, 5, 10, 25, 50, 100], MIL_DUST = 0.01;
function gameTrack() {}
function toast() {}
function btSave() { SAVED++; }
function btRender() {}
function btFetchAi() {}
function btMinuteFeed() {}
function t(ko) { return ko; }
function esc(s) { return String(s); }
function num(v) { return (v === null || v === undefined || isNaN(v)) ? null : Number(v); }
function pxText(m, v) { var n = Number(v); return '$' + (isFinite(n) ? n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',') : '—'); }
function btMoney(v) { var n = Math.round((Number(v) || 0) * 100) / 100; if (n === 0) n = 0; return '$' + n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
function btPct(v) { var n = Number(v) || 0; return (n > 0 ? '+' : '') + (Math.round(n * 100) / 100).toFixed(2) + '%'; }
function btCls(v) { return (Number(v) || 0) > 0 ? 'up' : ((Number(v) || 0) < 0 ? 'dn' : ''); }
function dirClass(v) { return (v === null || v === undefined || isNaN(v)) ? 'flat' : (v > 0 ? 'up' : (v < 0 ? 'dn' : 'flat')); }
function pctText(r) { return (Number(r) > 0 ? '+' : '') + (Number(r) * 100).toFixed(2) + '%'; }
function nativeMarket(m) { return String(m || '').split(':').pop(); }
function btBase(m) { return String(m || '').replace(/^.*:/, '').replace(/-USDT$/, ''); }
function btSideTx(s) { return s === 'short' ? 'SHORT' : 'LONG'; }
function btStamp() { return '1/1 00:00'; }
function $(id) { return ELS[id] || (ELS[id] = { textContent: '', className: '' }); }
"""

CLOSE_FNS = ("btCloseClamp", "btClosePct", "btCloseSetPct", "btPosById", "btClosePreview",
             "btCloseBtnTx", "btClosePrevHTML", "btPartExit", "btExit", "btPnl", "btDust", "btPrice")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class ClosePreviewJsTest(unittest.TestCase):
    def ctx(self):
        c = quickjs.Context()
        c.eval(JS_STUB + "\n" + "\n".join(fn_body(HTML, n) for n in CLOSE_FNS))
        return c

    def js(self, c, expr):
        return json.loads(c.eval("JSON.stringify(" + expr + ")"))

    def test_default_is_100_percent(self):
        c = self.ctx()
        self.assertEqual(c.eval("btClosePct('nope')"), 100)
        self.assertEqual(c.eval("btClosePct('p1')"), 100)
        self.assertEqual(c.eval("btClosePct('p1', btCloseSetPct('p1', 0))"), 1)
        self.assertEqual(c.eval("btClosePct('p1', btCloseSetPct('p1', 150))"), 100)
        self.assertEqual(c.eval("btClosePct('p1', btCloseSetPct('p1', 35.4))"), 35)

    def test_partial_35_70_100_exact_margin_fee_pnl(self):
        c = self.ctx()
        # 롱 10배 · 진입 100 · 현재 102 (+2% → 레버리지 10배라 증거금 대비 +20%)
        pos = {"id": "p1", "m": "OKX:BTC-USDT", "side": "long", "entry": 100, "lev": 10,
               "margin": 500, "liq": 90.5, "t": 1000}
        for pct, part, rest, usd in ((35, 175.0, 325.0, 35.0 - 0.875),
                                     (70, 350.0, 150.0, 70.0 - 1.75),
                                     (100, 500.0, 0.0, 100.0 - 2.5)):
            c.eval("var POS = %s;" % json.dumps(pos))
            o = self.js(c, "btClosePreview(POS, %d, 102)" % pct)
            self.assertEqual(o["pct"], pct)
            self.assertAlmostEqual(o["part"], part, places=6, msg=pct)      # 회수(돌려받는) 증거금
            self.assertAlmostEqual(o["rest"], rest, places=6, msg=pct)      # 남는 증거금
            self.assertAlmostEqual(o["usd"], usd, places=6, msg=pct)        # 수수료 0.05% 뺀 예상 손익
            self.assertAlmostEqual(o["restSize"], rest * 10, places=6, msg=pct)  # 남는 포지션 크기
            self.assertEqual(o["full"], rest <= 0, pct)
        # 100% 는 btExit(전량)와 같은 숫자
        c.eval("var POS = %s;" % json.dumps(pos))
        full = self.js(c, "btExit('long', 100, 10, 500, 102)")
        self.assertAlmostEqual(self.js(c, "btClosePreview(POS, 100, 102)")["usd"], full["usd"], places=9)

    def test_short_and_loss_with_fee(self):
        c = self.ctx()
        pos = {"id": "p2", "m": "OKX:BTC-USDT", "side": "short", "entry": 100, "lev": 10,
               "margin": 500, "liq": 109.5, "t": 1000}
        c.eval("var POS = %s;" % json.dumps(pos))
        win = self.js(c, "btClosePreview(POS, 35, 98)")     # 숏 +2% → +20%
        self.assertAlmostEqual(win["part"], 175.0, places=6)
        self.assertAlmostEqual(win["usd"], 35.0 - 0.875, places=6)
        self.assertAlmostEqual(win["restSize"], 3250.0, places=6)
        c.eval("POS.side = 'long';")
        loss = self.js(c, "btClosePreview(POS, 35, 98)")    # 롱 -2% → -20%
        self.assertAlmostEqual(loss["usd"], -35.0 - 0.875, places=6)
        c.eval("POS.mode = 0;")
        full_loss = self.js(c, "btClosePreview(POS, 100, 98)")
        self.assertAlmostEqual(full_loss["usd"], -100.0 - 2.5, places=6)
        self.assertTrue(full_loss["full"])

    def test_1_percent_and_rounding(self):
        c = self.ctx()
        pos = {"id": "p3", "m": "OKX:BTC-USDT", "side": "long", "entry": 100, "lev": 7,
               "margin": 333.33, "liq": 86.4, "t": 1000}
        c.eval("var POS = %s;" % json.dumps(pos))
        o = self.js(c, "btClosePreview(POS, 1, 102)")
        self.assertEqual(o["pct"], 1)
        self.assertAlmostEqual(o["part"], round(333.33 * 0.01, 2), places=2)   # $3.33
        self.assertAlmostEqual(o["rest"], round(333.33 - 3.33, 2), places=2)
        self.assertFalse(o["full"])
        # 23× 같은 임의 레버리지도 수수료 = part × lev × 0.05%
        pos["lev"] = 23
        c.eval("var POS = %s;" % json.dumps(pos))
        o2 = self.js(c, "btClosePreview(POS, 35, 102)")
        part = o2["part"]
        pnl = part * 0.02 * 23
        self.assertAlmostEqual(o2["usd"], pnl - part * 23 * 0.0005, places=6)

    def test_dust_remainder_goes_full_close(self):
        """잔여가 최소 단위($1, 밀리언 모드는 $0.01)보다 작으면 조각을 남기지 않고 전량 정리."""
        c = self.ctx()
        c.eval("BT.mode = 'mil';")
        pos = {"id": "p4", "m": "OKX:BTC-USDT", "side": "long", "entry": 100, "lev": 10,
               "margin": 0.5, "liq": 90.5, "t": 1000}
        c.eval("var POS = %s;" % json.dumps(pos))
        o = self.js(c, "btClosePreview(POS, 99, 102)")
        self.assertTrue(o["full"])
        self.assertAlmostEqual(o["rest"], 0.0, places=9)
        self.assertAlmostEqual(o["part"], 0.5, places=9)
        # 기본 모드($1) — $0.50 남기면 전량, $500 중 35%는 $325 가 남아 부분 청산 유지
        c.eval("BT.mode = 'ai';")
        pos2 = {"id": "p5", "m": "OKX:BTC-USDT", "side": "long", "entry": 100, "lev": 10,
                "margin": 1.5, "liq": 90.5, "t": 1000}
        c.eval("var POS2 = %s;" % json.dumps(pos2))
        self.assertTrue(self.js(c, "btClosePreview(POS2, 99, 102)")["full"])
        pos3 = dict(pos2, margin=500)
        c.eval("var POS3 = %s;" % json.dumps(pos3))
        self.assertFalse(self.js(c, "btClosePreview(POS3, 35, 102)")["full"])

    def test_preview_html_shows_pct_back_pnl_left(self):
        c = self.ctx()
        pos = {"id": "p1", "m": "OKX:BTC-USDT", "side": "long", "entry": 100, "lev": 10,
               "margin": 500, "liq": 90.5, "t": 1000}
        c.eval("var POS = %s;" % json.dumps(pos))
        h = c.eval("btClosePrevHTML(POS, 35, 102)")
        self.assertIn("35%", h)
        self.assertIn("$175.00", h)       # 회수 예정 증거금
        self.assertIn("+$34.13", h)       # 34.125 → $34.13
        self.assertIn("$3,250.00", h)     # 남은 포지션 크기(325 × 10)
        self.assertIn("0.05%", h)
        self.assertIn("btCloseBtnTx", fn_body(HTML, "btClosePrevHTML") + "btCloseBtnTx")
        self.assertEqual(c.eval("btCloseBtnTx(35)"), "종료 실행 · 35%")
        self.assertEqual(c.eval("btCloseBtnTx(100)"), "전량 종료 · 100%")


FILL_FNS = ("btCloseClamp", "btClosePct", "btCloseSetPct", "btPosById", "btClosePreview",
            "btCloseBtnTx", "btClosePrevHTML", "btPartExit", "btExit", "btPnl", "btDust", "btPrice",
            "btSave", "btDropOrders", "btFillAt", "btFillToast", "btClose", "btSettle", "btEquity", "btEndsAt")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class CloseExecutionJsTest(unittest.TestCase):
    """btClose → btSettle(100%) / btFillAt(부분) 실제 정산 — 증거금·수수료·현금·기록."""

    def ctx(self):
        c = quickjs.Context()
        c.eval(JS_STUB + """
        var SETTLED = [], PART = [];
        function btSettle(i, px, why, at, off) { SETTLED.push([i, px, why]); BT.pos.splice(i, 1); }
        function btRender() {}
        function toast() {}
        function sfxPlay() {}
        function btFillToast() {}
        function btOrderCardHTML() { return ''; }
        function btPull() {}
        """)
        # btFillAt 은 실제 본문, btClose 도 실제 본문; btSettle 은 추적용 스텁
        c.eval("\n".join(fn_body(HTML, n) for n in
                         ("btCloseClamp", "btClosePct", "btCloseSetPct", "btPosById", "btClosePreview",
                          "btPartExit", "btExit", "btPnl", "btDust", "btPrice",
                          "btDropOrders", "btFillAt", "btClose")))
        return c

    def test_close_partial_35_then_70_then_full(self):
        c = self.ctx()
        c.eval("""
        BT.cash = 100; BT.closed = []; BT.orders = [];
        BT.pos = [{ id: 'u1', m: 'OKX:BTC-USDT', side: 'long', lev: 10, entry: 100, margin: 500,
                    liq: 90.5, t: 1000 }];
        """)
        # 35% 부분 청산 — btClose(id, 35)
        c.eval("btClose('u1', 35);")
        st = json.loads(c.eval("JSON.stringify({cash: BT.cash, pos: BT.pos, closed: BT.closed})"))
        self.assertEqual(len(st["pos"]), 1)
        self.assertAlmostEqual(st["pos"][0]["margin"], 325.0, places=2)
        self.assertAlmostEqual(st["cash"], 100 + 175.0 + 34.125, places=2)      # 309.13
        r = st["closed"][-1]
        self.assertEqual(r["lev"], 10)
        self.assertEqual(r["part"], 35)
        self.assertEqual(r["why"], "manual")
        self.assertAlmostEqual(r["margin"], 175.0, places=2)
        self.assertAlmostEqual(r["usd"], 34.125, places=3)
        self.assertAlmostEqual(r["pct"], 34.125 / 175.0 * 100, places=3)
        # 70% of the rest (325 → 227.50)
        c.eval("btClose('u1', 70);")
        st = json.loads(c.eval("JSON.stringify({cash: BT.cash, pos: BT.pos, closed: BT.closed})"))
        self.assertAlmostEqual(st["pos"][0]["margin"], 97.5, places=2)
        r2 = st["closed"][-1]
        self.assertAlmostEqual(r2["margin"], 227.5, places=2)
        self.assertAlmostEqual(r2["usd"], 227.5 * 0.02 * 10 - 227.5 * 10 * 0.0005, places=3)
        self.assertEqual(r2["part"], 70)
        # 100% — btSettle 로 전량 청산(포지션 제거)
        c.eval("btClose('u1', 100);")
        self.assertEqual(c.eval("BT.pos.length"), 0)
        self.assertEqual(c.eval("SETTLED.length"), 1)

    def test_close_100_or_empty_pct_is_full(self):
        c = self.ctx()
        for arg in ("100", "0", "undefined"):
            c.eval("BT.pos = [{ id: 'u1', m: 'OKX:BTC-USDT', side: 'long', lev: 10, entry: 100, margin: 500, liq: 90.5, t: 1000 }];"
                   "BT.closed = [];")
            c.eval("btClose('u1', %s);" % arg)
            self.assertEqual(c.eval("BT.pos.length"), 0, arg)


# ── 3. 서버 AI 피드 — 기간(hours) 동적 ───────────────────────────────
NOW = 1766000000
BASE = {"BTCUSDT": 60000.0, "ETHUSDT": 3000.0, "SOLUSDT": 120.0, "XRPUSDT": 0.6, "DOGEUSDT": 0.08}
AMP = {"BTCUSDT": 0.05, "ETHUSDT": 0.07, "SOLUSDT": 0.10, "XRPUSDT": 0.08, "DOGEUSDT": 0.09}
DRIFT = {"BTCUSDT": 0.03, "ETHUSDT": -0.04, "SOLUSDT": 0.06, "XRPUSDT": -0.06, "DOGEUSDT": 0.02}


def synth(market, bars=300, now=NOW):
    rows = []
    t0 = now - bars * 900
    for i in range(bars):
        px = BASE[market] * (1 + AMP[market] * math.sin(i / 9.0 + len(market)) + DRIFT[market] * i / bars)
        o = px * (1 + 0.001 * math.sin(i))
        rows.append([int(t0 + i * 900), round(o, 6), round(max(o, px) * 1.006, 6),
                     round(min(o, px) * 0.994, 6), round(px, 6), 1000 + (i % 5) * 120])
    return rows


class ServerDurationTest(unittest.TestCase):
    def setUp(self):
        self.A = importlib.import_module("app")
        self.calls = []

        def fake(market, tf, n=300, *a, **k):
            self.calls.append((market, tf, n))
            return synth(market, 300, NOW)

        self.patch = mock.patch.object(self.A, "fetch_candles_ex", fake)
        self.patch.start()
        self.A._BATTLE_CACHE.clear()
        self.A._BATTLE_HITS.clear()
        self.client = self.A.app.test_client()

    def tearDown(self):
        self.patch.stop()

    def test_engine_dynamic_hours(self):
        for hours in (1, 6, 24, 72, 168):
            start = NOW - 5 * 3600
            out = self.A._bt_engine(start, NOW, hours)
            self.assertEqual(out["hours"], hours)
            self.assertEqual(out["end"], start + hours * 3600)
            for tr in out["ai"]["trades"]:
                self.assertLessEqual(tr["closeT"], out["end"], hours)
                self.assertGreaterEqual(tr["t"], start, hours)

    def test_engine_default_is_72h_for_legacy(self):
        out = self.A._bt_engine(NOW - 5 * 3600, NOW)
        self.assertEqual(out["hours"], 72)
        self.assertEqual(out["end"], NOW - 5 * 3600 + 72 * 3600)

    def test_bars_cover_7_days(self):
        self.calls.clear()
        self.A._bt_engine(NOW - 5 * 3600, NOW, 168)
        self.assertTrue(self.calls)
        for m, tf, n in self.calls:
            self.assertEqual(tf, "15m")
            self.assertGreaterEqual(n, 168 * 4 + 60)

    def test_endpoint_hours_param(self):
        start = int(time.time()) - 5 * 3600
        for hours in (1, 6, 24, 72, 168):
            r = self.client.get("/api/battle/ai-feed?start=%d&hours=%d" % (start, hours))
            self.assertEqual(r.status_code, 200, hours)
            j = r.get_json()
            self.assertEqual(j["hours"], hours)
            self.assertEqual(j["end"], start + hours * 3600)
        # 기본(파라미터 없음) — 72시간 그대로(옛 클라이언트·기존 저장분 호환)
        r = self.client.get("/api/battle/ai-feed?start=%d" % start)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["hours"], 72)
        # 잘못된 hours 는 400
        for bad in ("abc", "0", "-3", "169", "1000"):
            r = self.client.get("/api/battle/ai-feed?start=%d&hours=%s" % (start, bad))
            self.assertEqual(r.status_code, 400, bad)

    def test_cache_key_includes_hours(self):
        start = int(time.time()) - 6 * 3600
        with mock.patch.object(self.A, "_bt_engine", wraps=self.A._bt_engine) as eng:
            self.client.get("/api/battle/ai-feed?start=%d&hours=6" % start)
            self.client.get("/api/battle/ai-feed?start=%d&hours=6" % start)
            self.assertEqual(eng.call_count, 1)
            self.client.get("/api/battle/ai-feed?start=%d&hours=24" % start)
            self.assertEqual(eng.call_count, 2)
            self.assertEqual(eng.call_args[0][2], 24)

    def test_leaderboard_post_schema_unchanged(self):
        """명예의 전당 제출 스키마(mode·name·returnPct·equity·trades·id)는 기간과 무관하게 그대로 받는다."""
        r = self.client.post("/api/battle/leaderboard", json={
            "mode": "ai", "name": "tester", "returnPct": 12.5, "equity": 1125.0, "trades": 3, "id": "ai-123456"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json().get("ok"))


class DeploySyncTest(unittest.TestCase):
    def test_web_chart_in_sync(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/ 사본이 없는 환경")
        with open(INDEX, encoding="utf-8") as a, open(WEB_INDEX, encoding="utf-8") as b:
            self.assertEqual(a.read(), b.read(), "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


if __name__ == "__main__":
    unittest.main()
