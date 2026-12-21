"""🛡️ 종목 전환 중 이전 종목 봉으로 인한 게임 오청산 — 2026-12-21.

이종혁 님 제보: "$1→100만 게임에서 BTCUSDT 롱 25x(진입 46,425.10 · 청산 44,660.95)를 들고
차트를 ETHUSDT → BTCUSDT 로 바꾸자 실제로는 청산가(44,660.95)에 닿지 않았는데 청산됐다고 떴다."

원인
  · setMarket 은 새 종목 봉이 올 때까지 이전 종목 캔들(S.candles)을 차트에 남겨 둔다(빈 차트 방지).
    그동안 S.market 은 새 종목이고 S.dataKey 는 ''(아직 새 종목 봉이 아님).
  · 게임 청산 판정이 쓰는 btPrice()·btWickCandle() 이 `m === S.market` 만 보고 S.candles 마지막 봉을
    그 종목 봉으로 가져갔다 → BTCUSDT 포지션에 ETHUSDT 15분봉(저가 1,511)의 저가가 들어와
    `1,511 <= 44,660.95` 로 즉시 오청산 → $1→100만 판은 이어서 파산 처리.
  · split 화면에서 paneActivate() 도 칸의 봉이 옛 종목 봉인데 S.dataKey 를 새 종목·봉으로 적어 같은 길을 열어 두었다.

검사하는 것
  1) btWickCandle — S.dataKey 가 '지금 종목|지금 봉'일 때만 차트 봉을 꼬리 기준으로 쓴다.
  2) btPrice — 시세(quote)가 없을 때도 dataKey 가 맞을 때만 차트 봉 종가를 쓴다.
  3) BTCUSDT 롱(청산 44,660.95) 보유 중 ETHUSDT 봉이 남은 채 BTCUSDT 차트로 바뀐 순간:
     btWickFeed·btWickHit 이 청산을 내지 않는다(실제 BTCUSDT 저가가 청산가를 찍으면 그때는 청산).
  4) paneActivate 의 S.dataKey 는 칸이 실제로 든 봉의 dataKey 일 때만 적는다.
  5) web-chart/index.html 동기화.

    python3 -m pytest tests/test_battle_false_liq.py -q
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


WICK_HARNESS = r"""
function num(v) { return (v === null || v === undefined || isNaN(v)) ? null : Number(v); }
var S = { market: 'BTCUSDT', tf: '15m', candles: [], dataKey: '', quotes: {} };
var BT_G1M = {};
var ETH_BAR = { time: 1797820200, open: 1510, high: 1513.63, low: 1506, close: 1511 };
var BTC_BAR = { time: 1797820200, open: 45850, high: 46025, low: 45800, close: 45950 };
var BTC_DIP = { time: 1797821100, open: 44700, high: 44800, low: 44600, close: 44700 };
function btOrderInBar(side, kind, target, low, high) {
  var tg = Number(target) || 0;
  if (!(tg > 0)) return false;
  if (side === 'short') return kind === 'sl' ? Number(high) >= tg : Number(low) <= tg;
  return kind === 'sl' ? Number(low) <= tg : Number(high) >= tg;
}
function btWickHit(side, kind, target, range) {
  if (!range) return false;
  return btOrderInBar(side, kind, target, range.lo, range.hi);
}
"""

WICK_RUNNER = r"""
function tickFeed(p) {
  // btTick 의 청산 판정 부분과 같은 순서 — btPrice → btWickCandle → btWickFeed → btWickHit
  var px = btPrice(p.m);
  if (px === null) return { px: null, liq: false, cnd: null };
  var cnd = btWickCandle(p.m);
  if (!p.wk) btWickInit(p.wk = {}, p.entry, cnd, p.t);
  var rng = btWickFeed(p.wk, px, cnd);
  return { px: px, cnd: cnd, lo: rng.lo, hi: rng.hi, liq: btWickHit(p.side, 'sl', p.liq, rng) };
}
var out = {};
var T0 = 1797781400000;                   // 진입 시각(ms) — 봉 시각(초)보다 200초 뒤
function newPos() {
  return { m: 'BTCUSDT', side: 'long', lev: 25, entry: 46425.10, liq: 44660.95, margin: 0.98, t: T0,
           wk: { lo: 46425.10, hi: 46425.10, at: T0, ct: 0, bLo: 0, bHi: 0 } };
}

// ① 종목 전환 직후 — ETHUSDT 봉이 남아 있고 dataKey 는 '' (새 BTCUSDT 봉이 아직 안 옴)
S.market = 'BTCUSDT'; S.tf = '15m'; S.dataKey = '';
S.candles = [ETH_BAR];
S.quotes = { BTCUSDT: { p: 45921.2 } };
var p = newPos();
out.switching = tickFeed(p);

// ② 새 BTCUSDT 봉이 도착(dataKey 일치) — 실제 BTCUSDT 저가 45,800 은 청산가 44,660.95 위
S.dataKey = 'BTCUSDT|15m'; S.candles = [BTC_BAR];
p = newPos();
out.fresh = tickFeed(p);

// ③ 시세가 아직 없을 때 — dataKey 불일치면 이전 ETH 봉 종가(1,511)를 BTC 현재가로 쓰지 않는다
S.dataKey = ''; S.candles = [ETH_BAR]; S.quotes = {};
p = newPos();
out.noQuoteSwitch = tickFeed(p);

// ④ dataKey 가 맞으면 시세가 없어도 차트 봉 종가(45,950)를 쓴다
S.dataKey = 'BTCUSDT|15m'; S.candles = [BTC_BAR];
p = newPos();
out.noQuoteFresh = tickFeed(p);

// ⑤ 진짜로 청산가를 찍은 BTCUSDT 봉(저가 44,600)이면 그때는 청산이 맞다
S.dataKey = 'BTCUSDT|15m'; S.candles = [BTC_BAR, BTC_DIP];
p = newPos();
out.realLiq = tickFeed(p);

// ⑥ 1분 꼬리 피드(BT_G1M)가 신선하면 차트 봉보다 그것을 우선한다(기존 동작 유지)
S.dataKey = ''; S.candles = [ETH_BAR]; S.quotes = { BTCUSDT: { p: 45921.2 } };
BT_G1M = { BTCUSDT: { time: 1797821100, low: 45890, high: 45950, close: 45920, at: Date.now() } };
p = newPos();
out.minuteFeed = tickFeed(p);

// ⑦ 다른 종목(m !== S.market)은 차트 봉을 쓰지 않는다
BT_G1M = {};
S.market = 'ETHUSDT'; S.tf = '15m'; S.dataKey = 'ETHUSDT|15m'; S.candles = [ETH_BAR];
out.otherMarket = btWickCandle('BTCUSDT');
JSON.stringify(out);
"""


class FalseLiqStaticTest(unittest.TestCase):
    def test_wick_candle_requires_matching_data_key(self):
        wc = fn_body(HTML, "btWickCandle")
        self.assertIn("S.dataKey === (m + '|' + S.tf)", wc)

    def test_bt_price_requires_matching_data_key(self):
        bp = fn_body(HTML, "btPrice")
        self.assertIn("S.dataKey === (m + '|' + S.tf)", bp)

    def test_pane_activate_takes_pane_data_key(self):
        pa = fn_body(HTML, "paneActivate")
        self.assertIn("to.dataKey === (S.market + '|' + S.tf)", pa)

    def test_web_chart_index_synced(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/index.html 없음")
        with open(WEB_INDEX, encoding="utf-8") as f:
            self.assertEqual(f.read(), HTML, "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class FalseLiqJsTest(unittest.TestCase):
    def run_harness(self):
        c = quickjs.Context()
        src = (WICK_HARNESS + "\n"
               + fn_body(HTML, "btWickInit") + "\n"
               + fn_body(HTML, "btWickFeed") + "\n"
               + fn_body(HTML, "btPrice") + "\n"
               + fn_body(HTML, "btWickCandle") + "\n"
               + WICK_RUNNER)
        c.eval(src)
        return json.loads(c.eval("JSON.stringify(out)"))

    def test_switch_window_never_false_liquidates(self):
        r = self.run_harness()
        # ① ETHUSDT 봉(저가 1,511)이 남은 전환 순간 — 청산 아님, 꼬리에도 1,511 이 안 들어간다
        sw = r["switching"]
        self.assertEqual(sw["px"], 45921.2)
        self.assertIsNone(sw["cnd"])
        self.assertFalse(sw["liq"])
        self.assertEqual(sw["lo"], 45921.2)
        # ② 새 BTCUSDT 봉이 오면 그 봉의 저가(45,800)를 본다 — 여전히 청산 아님
        fr = r["fresh"]
        self.assertIsNotNone(fr["cnd"])
        self.assertEqual(fr["lo"], 45800)
        self.assertFalse(fr["liq"])
        # ③ 시세도 없고 dataKey 도 안 맞으면 현재가 없음(null) — 이전 종목 종가 1,511 을 쓰지 않는다
        self.assertIsNone(r["noQuoteSwitch"]["px"])
        self.assertFalse(r["noQuoteSwitch"]["liq"])
        # ④ dataKey 가 맞으면 시세가 없어도 차트 봉 종가 45,950
        self.assertEqual(r["noQuoteFresh"]["px"], 45950)
        self.assertFalse(r["noQuoteFresh"]["liq"])
        # 5) 실제 청산가를 찍은 봉이면 청산이 맞다
        self.assertTrue(r["realLiq"]["liq"])
        self.assertEqual(r["realLiq"]["lo"], 44600)
        # ⑥ 1분 피드가 신선하면 그것을 우선
        self.assertEqual(r["minuteFeed"]["lo"], 45890)
        self.assertFalse(r["minuteFeed"]["liq"])
        # ⑦ 다른 종목은 차트 봉을 쓰지 않는다
        self.assertIsNone(r["otherMarket"])


if __name__ == "__main__":
    unittest.main()
