"""🛠️ 새로고침 뒤 게임 진입가·청산가 선 복원 — 2026-12-21.

이종혁 님 제보: "차트를 새로고침하면 그전에 차트에 선으로 진입한거랑 청산금액선이 없어지네" (게임할때)

원인
  · 분할 화면(모바일 상하 2칸)에서 2번 칸을 골라 게임 포지션을 잡으면 그 칸 시장이 지금 차트(S.market)가 된다.
  · splitSave 는 고른 칸(act)·칸별 종목/시간봉을 저장하지만, splitInit 은 늘 SPL.act = 0 으로 되돌리고
    S.market·S.tf 를 1번 칸 것으로 덮어썼다.
  · 새로고침 뒤 btSyncLines() 는 S.market 과 다른 시장(p.m)의 포지션을 건너뛰므로
    진입가·청산가·TP/SL 선이 하나도 그려지지 않았다.

검사하는 것
  1) splitInit 이 저장된 고른 칸(act)을 되살려 그 칸을 고르고(paneActivate), 비어 있는 1번 칸도 불러온다(paneLoad).
     · act=0 · 범위 밖 값 · 분할 꺼짐은 예전 그대로.
  2) 되살린 화면에서 btSyncLines() 가 진입가·청산가·TP/SL 선을 다시 그린다(AI 대결·10분 서바이벌·$1→$1M).
  3) 이미 그린 뒤에는 서명(sig)이 같으면 다시 그리지 않는다(중복 방지 유지).
  4) splitSave 에 act 저장 · web-chart/index.html 동기화 · ?qa=1 선 확인 훅.

    python3 -m pytest tests/test_battle_line_reload.py -q
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                         # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")
HTML = open(INDEX, encoding="utf-8").read()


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


SPLIT_HARNESS = r"""
var SP_KEY = 'cc2:split';
var LS_STORE = {};
function LSget(k, d) { return LS_STORE[k] === undefined ? d : LS_STORE[k]; }
var S = { market: 'ETHUSDT', tf: '4h', inds: [], draws: [] };
var charts = { price: { name: 'price0' }, rsi: {}, macd: {} };
var candleSeries = { name: 's0' };
var SPL = { pane: [], act: 0, on: false, n: 1, syncTf: false, syncRange: false, def: null, defs: [] };
function paneRecord(i) {
  return { i: i, market: '', tf: '', candles: [], idx: {}, chart: null, series: null, loaded: false, busy: false };
}
function validSymbol(m) { return !!m; }
var TFSEC = { '1h': 3600, '4h': 14400 };
var calls = [];
function saveView() { calls.push(['saveView', S.market, S.tf]); }
function loadInds() {} function loadDraws() {} function applyIndicators() {}
function syncBarSym() {} function legendTitle() {} function renderTfRow() {}
function updatePaneHeads() {} function splitPaint() {}
function splitSave() { calls.push(['splitSave', SPL.act]); }
function splitSet(on, silent) {
  calls.push(['splitSet', on, silent]);
  SPL.on = on; SPL.act = 0;
  SPL.pane[1] = { i: 1, market: SPL.def.market, tf: SPL.def.tf, chart: {}, series: { name: 's1' }, loaded: false, busy: true };
}
function paneAt(i) { return SPL.pane[i] || null; }
function paneVisibleCount() { return SPL.n === 4 ? 4 : 2; }
function paneActivate(i, silent) {
  calls.push(['paneActivate', i, silent]);
  var to = SPL.pane[i];
  SPL.act = i; S.market = to.market; S.tf = to.tf;
}
function paneLoad(p, kv) { calls.push(['paneLoad', p.i, kv]); }
"""

SPLIT_RUNNER = r"""
var out = [];
function runSplit(pre) {
  LS_STORE = {};
  SPL = { pane: [], act: 0, on: false, n: 1, syncTf: false, syncRange: false, def: null, defs: [] };
  calls = [];
  S.market = 'ETHUSDT'; S.tf = '4h';
  charts = { price: { name: 'price0' }, rsi: {}, macd: {} };
  candleSeries = { name: 's0' };
  LS_STORE['cc2:split'] = pre;
  splitInit();
  return { act: SPL.act, on: SPL.on, n: SPL.n, market: S.market, tf: S.tf,
           panes: SPL.pane.map(function (p) { return p ? (p.market + ':' + p.tf) : null; }),
           calls: calls.slice() };
}
out.push(runSplit({ v: 2, on: true, n: 2, act: 1, p: [{ market: 'BTCUSDT', tf: '1h' }, { market: 'ETHUSDT', tf: '4h' }] }));
out.push(runSplit({ v: 2, on: true, n: 2, act: 0, p: [{ market: 'BTCUSDT', tf: '1h' }, { market: 'ETHUSDT', tf: '4h' }] }));
out.push(runSplit({ v: 2, on: true, n: 2, act: 7, p: [{ market: 'BTCUSDT', tf: '1h' }, { market: 'ETHUSDT', tf: '4h' }] }));
out.push(runSplit({ v: 2, on: false, n: 1, act: 1, p: [{ market: 'BTCUSDT', tf: '1h' }, { market: 'ETHUSDT', tf: '4h' }] }));
JSON.stringify(out);
"""

LINES_HARNESS = r"""
var LWC = { LineStyle: { Solid: 0, Dashed: 2 } };
function t(ko) { return ko; }
var S = { market: 'ETHUSDT' };
var SV = { on: false, pos: null, orders: [] };
var made = [];
function mkSeries(name) {
  return { name: name,
    createPriceLine: function (o) { var l = { opt: o, alive: true }; made.push(l); return l; },
    removePriceLine: function (l) { l.alive = false; } };
}
var candleSeries = mkSeries('s1');
"""

LINES_RUNNER = r"""
function prices() {
  return BT.lines.map(function (l) { return [l.opt.price, l.opt.color, l.opt.title, l.opt.lineStyle]; });
}
var out = {};
// ① 새로고침 직후 AI 대결 — 저장분에서 되살린 포지션 + TP/SL 예약
BT = { on: true, pos: [{ id: 'u1', m: 'ETHUSDT', side: 'long', lev: 10, entry: 1500, liq: 1350 }],
       orders: [{ id: 'o1', pid: 'u1', kind: 'tp', target: 1600, pct: 50 },
                { id: 'o2', pid: 'u1', kind: 'sl', target: 1400, pct: 25 }],
       sig: '', lines: [], lineSeries: null };
SV = { on: false, pos: null, orders: [] };
made = []; candleSeries = mkSeries('s-reload');
btSyncLines();
out.ai = prices();
btSyncLines();                                      // 첫 호출 뒤 서명(lineSeries)이 한 번 안정된다(기존 동작)
var settled = made.length;
btSyncLines(); btSyncLines();                       // 서명이 같으면 다시 그리지 않는다
out.againAdded = made.length - settled;
out.kept = BT.lines.length;
// ② 10분 100배 서바이벌 — 숏 100배 포지션 저장분
BT = { on: false, pos: [], orders: [], sig: '', lines: [], lineSeries: null };
SV = { on: true, pos: { id: 's1', m: 'ETHUSDT', side: 'short', lev: 100, entry: 1500, liq: 1514 }, orders: [] };
made = []; candleSeries = mkSeries('s-reload2');
btSyncLines();
out.surv = prices();
// ③ $1→$1M(mil) — 같은 BT.pos 경로 + 다른 시장(ETHUSDT)이 지금 화면
BT = { on: true, mode: 'mil', pos: [{ id: 'm1', m: 'ETHUSDT', side: 'short', lev: 25, entry: 1500, liq: 1571 }],
       orders: [], sig: '', lines: [], lineSeries: null };
SV = { on: false, pos: null, orders: [] };
made = []; candleSeries = mkSeries('s-reload3'); S.market = 'ETHUSDT';
btSyncLines();
out.mil = prices();
// ④ 화면 시장이 다르면(분할 1번 칸 BTCUSDT) 그리지 않는다 — splitInit 되살림이 필요한 이유
BT = { on: true, pos: [{ id: 'u1', m: 'ETHUSDT', side: 'long', lev: 10, entry: 1500, liq: 1350 }],
       orders: [], sig: '', lines: [], lineSeries: null };
S.market = 'BTCUSDT';
made = []; candleSeries = mkSeries('s-pane0');
btSyncLines();
out.otherMarket = made.length;
// ⑤ 포지션이 다 끝나면 남은 선을 지운다
S.market = 'ETHUSDT';
BT.lines = []; BT.sig = '';
BT.on = true; BT.pos = [{ id: 'u1', m: 'ETHUSDT', side: 'long', lev: 10, entry: 1500, liq: 1350 }];
btSyncLines();
var had = BT.lines.length;
BT.pos = []; BT.sig = '';
btSyncLines();
out.cleared = { had: had, left: BT.lines.length, alive: made.filter(function (l) { return l.alive; }).length };
JSON.stringify(out);
"""


class LineReloadStaticTest(unittest.TestCase):
    def test_split_save_keeps_active_pane_and_init_restores_it(self):
        sv = fn_body(HTML, "splitSave")
        self.assertIn("act: SPL.act", sv)                     # 고른 칸 번호를 저장한다
        si = fn_body(HTML, "splitInit")
        self.assertIn("Number(st.act)", si)                   # 저장된 고른 칸을 읽어
        self.assertIn("paneVisibleCount()", si)               # 지금 보이는 칸 범위 안일 때만
        self.assertIn("paneActivate(wantAct, true)", si)      # 그 칸을 다시 고른다
        self.assertIn("paneLoad(p0r, false)", si)             # 비어 있는 1번 칸도 봉을 불러 둔다
        self.assertIn("if (st.on) splitSet(true, true);", si)  # 기존 복원 순서는 그대로
        self.assertNotIn("SPL.act = wantAct", si)             # act 는 paneActivate 가 맞춘다(전역 교체 포함)

    def test_bt_sync_lines_still_called_from_draw(self):
        d = fn_body(HTML, "draw")
        self.assertLess(d.index("btSyncLines();"), d.index("if (!S.candles.length || !ovW) return;"))
        self.assertIn("function btSyncLines()", HTML)
        self.assertIn("createPriceLine", fn_body(HTML, "btSyncLines"))

    def test_qa_lines_hook_only_for_qa(self):
        q = fn_body(HTML, "qaHooks")
        self.assertIn("if (window.CC_NOTRACK !== 'qa') return;", q)
        self.assertIn("lines: function ()", q)

    def test_web_chart_index_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/index.html 없음")
        with open(WEB_INDEX, encoding="utf-8") as f:
            self.assertEqual(f.read(), HTML, "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class LineReloadJsTest(unittest.TestCase):
    def split_ctx(self):
        c = quickjs.Context()
        c.eval(SPLIT_HARNESS + "\n" + fn_body(HTML, "splitInit") + "\n" + SPLIT_RUNNER)
        return json.loads(c.eval("JSON.stringify(out)"))

    def test_split_init_restores_saved_active_pane(self):
        r = self.split_ctx()
        restored, act0, bad, off = r
        # 2번 칸(ETHUSDT 4h)을 고른 채 저장 → 새로고침 뒤에도 그 칸이 지금 화면
        self.assertEqual(restored["act"], 1)
        self.assertEqual(restored["market"], "ETHUSDT")
        self.assertEqual(restored["tf"], "4h")
        self.assertEqual(restored["panes"][0], "BTCUSDT:1h")
        self.assertIn(["paneActivate", 1, True], restored["calls"])
        self.assertIn(["paneLoad", 0, False], restored["calls"])   # 1번 칸도 빈 차트로 남지 않게
        # 1번 칸을 골랐던 경우 · 잘못된 번호 · 분할 꺼짐은 예전 그대로
        for x in (act0, bad, off):
            self.assertEqual(x["act"], 0)
            self.assertEqual(x["market"], "BTCUSDT")
            self.assertEqual(x["tf"], "1h")
            self.assertFalse([c for c in x["calls"] if c[0] == "paneActivate"])
        self.assertFalse([c for c in act0["calls"] if c[0] == "paneLoad"])
        self.assertFalse([c for c in bad["calls"] if c[0] == "paneLoad"])
        self.assertEqual(off["on"], False)
        self.assertIn(["splitSave", 0], off["calls"])

    def test_bt_sync_lines_redraws_entry_liq_tp_sl_after_reload(self):
        c = quickjs.Context()
        c.eval(LINES_HARNESS + "\n" + fn_body(HTML, "btClearLines") + "\n" + fn_body(HTML, "btSyncLines")
               + "\nvar BT = null;\n" + LINES_RUNNER)
        r = json.loads(c.eval("JSON.stringify(out)"))
        # ① AI 대결 — 진입가(초록 실선 '롱 10x') · 청산가(주황 점선 '청산') · TP/SL 예약선
        self.assertEqual(len(r["ai"]), 4)
        self.assertEqual(r["ai"][0], [1500, "#089981", "롱 10x", 0])
        self.assertEqual(r["ai"][1], [1350, "#ff9800", "청산", 2])
        self.assertEqual(r["ai"][2], [1600, "#0ea5e9", "TP 50%", 2])
        self.assertEqual(r["ai"][3], [1400, "#ef5350", "SL 25%", 2])
        self.assertEqual(r["againAdded"], 0)                       # 이미 그렸으면 다시 안 그린다
        self.assertEqual(r["kept"], 4)                              # 다시 그려도 선은 포지션당 진입·청산·TP·SL 네 개
        # ② 10분 100배 — 숏 100배 진입가·청산가
        self.assertEqual(r["surv"], [[1500, "#f23645", "숏 100x", 0], [1514, "#ff9800", "청산", 2]])
        # ③ $1→$1M — 같은 포지션 경로로 진입가·청산가
        self.assertEqual(len(r["mil"]), 2)
        self.assertEqual(r["mil"][0][2], "숏 25x")
        self.assertEqual(r["mil"][1][2], "청산")
        # ④ 다른 시장 화면이면 안 그린다(그래서 새로고침 때 고른 칸 복원이 필요)
        self.assertEqual(r["otherMarket"], 0)
        # ⑤ 전부 청산되면 선을 지운다
        self.assertEqual(r["cleared"]["had"], 2)
        self.assertEqual(r["cleared"]["left"], 0)
        self.assertEqual(r["cleared"]["alive"], 0)


if __name__ == "__main__":
    unittest.main()
