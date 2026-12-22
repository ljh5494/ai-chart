"""⚔️ AI와 대결 — 활발한 매매 + 자유 배율 (2026-12-22).

이종혁 님 제보·지시: "Ai 대결하는데 왜 매매안하지? 그리고 배율도 자유롭게 둬".

원인(수정 전 실측)
  · 짧은 대결에서 AI 매매가 안 보임 — 보유 20봉(5시간)·익절 증거금 +8%·손절 없음이라
    1시간~하루 대결에서는 포지션이 닫히지 않고 1~3개 열린 채로 남았다(1시간 대결 7판 중 4판 0건).
  · 배율이 사실상 1배 고정 — _bt_lev_for 가 점수 1.9 이상만 2배, 2.6 이상만 3배로 줘서
    72시간 40건 중 39건이 1배였다.

검사하는 것
  1) 지표 사건(EMA 교차·MACD 히스토그램 전환·볼린저 돌파·RSI 과매수/과매도·거래량·모멘텀)이
     방향·사유 키를 만들고, 구름대·추세만으로는(allow_weak 없이는) 진입하지 않는다.
  2) 자유 배율(_bt_lev_for): 확신도 사다리 5×→50×, 변동성(ATR) 상한, 1×~50× 범위.
  3) 기간별 청산 계획(_bt_exit_plan·_bt_tpsl): 1시간은 2봉(30분)·촘촘한 목표, 3일·7일은 16봉(4시간).
  4) 엔진(_bt_engine): 1시간 대결에서도 매매가 생기고, 여러 배율(≥2~3가지)이 나오며,
     손절·익절·시간·반대신호 청산이 모두 기록되고, 결정론(같은 시작 → 같은 일지)이 유지된다.
  5) 화면: btWhy 가 새 사유 키를 5개 언어로 바꾸고 btEndWhy 가 exit_stop(손절)을 안다.
     내 배율 슬라이더는 1×~100× 그대로 자유롭다(제한 없음 확인).

    python3 -m pytest tests/test_battle_ai_active_lev.py -q
"""
import importlib
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="battle-active-"))
os.environ.setdefault("ALERTS_WATCH", "0")
os.environ.setdefault("ALERTS_BACKUP", "0")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ.setdefault("PUBLIC_URL", "https://example.test")

A = importlib.import_module("app")
INDEX = os.path.join(_REPO, "index.html")
HTML = open(INDEX, encoding="utf-8").read()

NOW = 1766000000
BASE = {"BTCUSDT": 60000.0, "ETHUSDT": 3000.0, "SOLUSDT": 120.0, "XRPUSDT": 0.6, "DOGEUSDT": 0.08}
AMP = {"BTCUSDT": 0.05, "ETHUSDT": 0.07, "SOLUSDT": 0.10, "XRPUSDT": 0.08, "DOGEUSDT": 0.09}
DRIFT = {"BTCUSDT": 0.03, "ETHUSDT": -0.04, "SOLUSDT": 0.06, "XRPUSDT": -0.06, "DOGEUSDT": 0.02}


def synth15(market, bars=800, now=NOW):
    rows = []
    t0 = now - bars * 900
    for i in range(bars):
        px = BASE[market] * (1 + AMP[market] * math.sin(i / 9.0 + len(market)) + DRIFT[market] * i / bars)
        o = px * (1 + 0.001 * math.sin(i))
        rows.append([int(t0 + i * 900), round(o, 6), round(max(o, px) * 1.006, 6),
                     round(min(o, px) * 0.994, 6), round(px, 6), 1000 + (i % 5) * 120])
    return rows


def fake_candles(market, tf, count=300, to_sec=None, src=None):
    return synth15(market, 800, NOW)


def sig_P(n=3):
    """_bt_signal 이 읽는 배열만 담은 최소 캔들 묶음."""
    return {"t": list(range(n)), "o": [100.0] * n, "h": [101.0] * n, "l": [99.0] * n,
            "c": [100.0] * n, "v": [1000.0] * n, "rsi": [50.0] * n, "a": [None] * n, "b": [None] * n,
            "vol": [None] * n, "ema9": [None] * n, "ema21": [None] * n, "hist": [None] * n,
            "bbu": [None] * n, "bbl": [None] * n, "atrp": [None] * n}


class SignalTest(unittest.TestCase):
    def test_ema_cross_up_is_event(self):
        P = sig_P(3)
        P["ema9"] = [100.0, 99.0, 101.0]
        P["ema21"] = [100.0, 100.0, 100.0]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "long")
        self.assertEqual(s["k"], "ema_cross_up")
        self.assertAlmostEqual(s["score"], 1.1, places=6)

    def test_ema_cross_down_is_event(self):
        P = sig_P(3)
        P["ema9"] = [100.0, 101.0, 99.0]
        P["ema21"] = [100.0, 100.0, 100.0]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "short")
        self.assertEqual(s["k"], "ema_cross_down")

    def test_macd_histogram_flip(self):
        P = sig_P(3)
        P["hist"] = [None, 0.2, -0.3]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "short")
        self.assertEqual(s["k"], "macd_bear")
        P["hist"] = [None, -0.2, 0.3]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "long")
        self.assertEqual(s["k"], "macd_bull")

    def test_bollinger_fresh_breakout_with_cloud_confluence(self):
        P = sig_P(3)
        P["a"] = [99.0, 99.0, 99.0]
        P["b"] = [98.0, 98.0, 98.0]
        P["c"] = [100.0, 101.0, 110.0]
        P["bbu"] = [105.0, 105.0, 109.0]
        P["bbl"] = [90.0, 90.0, 90.0]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "long")
        self.assertEqual(s["k"], "bb_up")                 # 같은 점수면 사건(돌파)을 사유로 고른다
        self.assertAlmostEqual(s["score"], 1.8, places=6)  # 바운드 0.9 + 구름대 0.9
        # 이미 밴드 위에 있던 봉(신선한 돌파 아님)은 사건이 아니다
        P["c"] = [100.0, 108.0, 110.0]
        P["bbu"] = [105.0, 105.0, 109.0]
        self.assertIsNone(A._bt_signal(P, 2))

    def test_rsi_only_when_fresh(self):
        P = sig_P(3)
        P["rsi"] = [50.0, 35.0, 28.0]
        s = A._bt_signal(P, 2)
        self.assertEqual(s["side"], "long")
        self.assertEqual(s["k"], "rsi_os")
        self.assertEqual(s["v"], 28.0)
        self.assertAlmostEqual(s["score"], 1.2 + (30.0 - 28.0) / 20.0, places=6)
        P["rsi"] = [50.0, 28.0, 29.0]                      # 계속 과매도만이라 새 사건이 아님
        self.assertIsNone(A._bt_signal(P, 2))

    def test_momentum_uses_atr_threshold(self):
        P = sig_P(6)
        P["a"] = [99.0] * 6
        P["b"] = [99.5] * 6                                 # 약한 구름(0.7)
        P["c"] = [100.0, 100.0, 100.0, 100.0, 100.0, 101.5]
        P["atrp"] = [None] * 5 + [0.3]
        s = A._bt_signal(P, 5)
        self.assertEqual(s["side"], "long")
        self.assertEqual(s["k"], "mom_up")
        self.assertEqual(s["v"], 1.5)
        self.assertAlmostEqual(s["score"], 0.7 + 0.8, places=6)
        P["c"][5] = 100.1                                  # 0.1% — 기준(0.8% vs 1.8×ATR) 미만
        self.assertIsNone(A._bt_signal(P, 5))

    def test_cloud_and_trend_only_need_allow_weak(self):
        n = 25
        P = sig_P(n)
        P["a"] = [99.0] * n
        P["b"] = [98.0] * n
        P["c"] = [100.0] * 24 + [101.0]                    # 20봉 이평 위 + 이평 상승
        self.assertIsNone(A._bt_signal(P, 24))             # 사건이 없으면 진입 방아쇠가 없다
        w = A._bt_signal(P, 24, allow_weak=True)           # 대결 시작 순간의 약한 첫 포지션
        self.assertEqual(w["side"], "long")
        self.assertEqual(w["k"], "cloud_bull")
        self.assertAlmostEqual(w["score"], 0.9 + 0.5, places=6)


class LeverageTest(unittest.TestCase):
    def test_free_leverage_ladder_5_to_50(self):
        self.assertEqual(A._bt_lev_for(1.0), 5)
        self.assertEqual(A._bt_lev_for(1.35), 7)
        self.assertEqual(A._bt_lev_for(1.7), 10)
        self.assertEqual(A._bt_lev_for(2.1), 15)
        self.assertEqual(A._bt_lev_for(2.5), 20)
        self.assertEqual(A._bt_lev_for(3.0), 30)
        self.assertEqual(A._bt_lev_for(3.6), 50)
        self.assertEqual(A._bt_lev_for(99.0), 50)          # 상한 50×
        self.assertEqual(A._bt_lev_for(None), 5)
        for sc in (0.0, 0.5, 1.0, 2.2, 3.3, 10.0):
            for atr in (None, 0.05, 0.35, 2.0, 50.0):
                lv = A._bt_lev_for(sc, atr)
                self.assertGreaterEqual(lv, 1)
                self.assertLessEqual(lv, A.BATTLE_LEV_MAX)
                self.assertEqual(A.BATTLE_LEV_MAX, 50)

    def test_volatility_cap_keeps_liquidation_away_from_atr(self):
        # ATR 1% → 0.95/(2.2×0.01)=43 → 50×가 43×로 낮춰진다
        self.assertEqual(A._bt_lev_for(3.6, 1.0), 43)
        # ATR 2% → 21×
        self.assertEqual(A._bt_lev_for(3.6, 2.0), 21)
        # ATR 50% → 1× 바닥
        self.assertEqual(A._bt_lev_for(3.6, 50.0), 1)

    def test_period_plan_and_tpsl(self):
        p1 = A._bt_exit_plan(1)
        p6 = A._bt_exit_plan(6)
        p24 = A._bt_exit_plan(24)
        p72 = A._bt_exit_plan(72)
        p168 = A._bt_exit_plan(168)
        self.assertEqual((p1[2], p6[2], p24[2], p72[2], p168[2]), (2, 5, 12, 16, 16))
        # 짧은 대결일수록 보유 봉 수가 짧다(1시간 대결에서도 사고팔 수 있게)
        self.assertLessEqual(p1[2], p6[2])
        self.assertLessEqual(p6[2], p24[2])
        for p in (p1, p6, p24, p72, p168):
            self.assertLessEqual(p[3], A.BATTLE_TAKE_PCT)
            self.assertLessEqual(p[4], A.BATTLE_STOP_PCT)
        # 3일 계획 · 15분봉 ATR 0.5% · 20배 → 익절 26%(증거금), 손절 18%
        tp, sl = A._bt_tpsl(20, 0.5, p72)
        self.assertAlmostEqual(tp, 2.6 * 0.5 * 20, places=6)
        self.assertAlmostEqual(sl, 1.8 * 0.5 * 20, places=6)
        # 1시간 계획은 상한(20%·16%)에 물린다
        tp1, sl1 = A._bt_tpsl(50, 1.0, p1)
        self.assertEqual((tp1, sl1), (20.0, 16.0))


class EngineActivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch.object(A, "fetch_candles_ex", fake_candles)
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    def setUp(self):
        A._BATTLE_CACHE.clear()

    def test_1h_battle_is_no_longer_silent(self):
        """1시간 대결에서도 AI 가 실제로 포지션을 열고 닫는다(수정 전 7판 중 4판 0건)."""
        closed_counts = []
        for k in range(8):
            out = A._bt_engine(NOW - 3600 - k * 1800, NOW, 1)["ai"]
            closed_counts.append(out["closed"] + len(out["open"]))
            for tr in out["trades"]:
                self.assertTrue(tr["reason"]["k"])
                self.assertGreaterEqual(tr["lev"], 1)
                self.assertLessEqual(tr["lev"], 50)
        self.assertGreaterEqual(min(closed_counts), 1)
        self.assertGreaterEqual(sum(closed_counts) / len(closed_counts), 3.0)

    def test_free_leverage_and_reasons_vary(self):
        out = A._bt_engine(NOW - 72 * 3600, NOW, 72)["ai"]
        self.assertGreaterEqual(out["closed"], 20)
        levs = set(t["lev"] for t in out["trades"] + out["open"])
        self.assertGreaterEqual(len(levs), 3, "배율이 여러 값으로 나와야 한다: %s" % levs)
        self.assertLessEqual(max(levs), A.BATTLE_LEV_MAX)
        allowed = set(A._BT_EVENT_KEYS) | {"cloud_bull", "cloud_bear", "trend_up", "trend_down"}
        for tr in out["trades"] + out["open"]:
            self.assertIn(tr["reason"]["k"], allowed, tr["reason"])
            self.assertIn(tr["exit"]["k"] if "exit" in tr else "open",
                          ("liquidated", "exit_stop", "exit_take", "exit_time", "exit_rev", "open"))
        # 손절·익절이 둘 다 기록돼야 한다(수정 전에는 손절이 없었다)
        exits = set(t["exit"]["k"] for t in out["trades"])
        self.assertIn("exit_stop", exits)
        self.assertIn("exit_take", exits)

    def test_risk_limits(self):
        out = A._bt_engine(NOW - 3600, NOW, 1)["ai"]
        self.assertTrue(out["trades"] or out["open"])
        for tr in out["trades"] + out["open"]:
            self.assertGreater(tr["margin"], 0)
            self.assertLessEqual(tr["margin"], 1000.0 * A.BATTLE_MARGIN_FRAC + 0.01)
        for p in out["open"]:
            # 청산가는 화면 btLiq 와 같은 공식 — 레버리지의 95% 손실
            self.assertAlmostEqual(p["liq"], round(A._bt_liq(p["px"], p["side"], p["lev"]), 8), places=6)
        self.assertGreaterEqual(out["equity"], 0.0)

    def test_deterministic_again(self):
        one = A._bt_engine(NOW - 30 * 3600, NOW, 72)
        two = A._bt_engine(NOW - 30 * 3600, NOW, 72)
        self.assertEqual(json.dumps(one, sort_keys=True), json.dumps(two, sort_keys=True))
        self.assertGreater(len(one["ai"]["curve"]), 5)


class ScreenReasonTest(unittest.TestCase):
    def test_btwhy_handles_every_new_reason_key(self):
        for k in A._BT_EVENT_KEYS + ("cloud_bull", "cloud_bear", "trend_up", "trend_down"):
            self.assertIn("case '%s':" % k, HTML, k)
        for s in ("EMA 9/21 골든크로스", "EMA 9/21 데드크로스",
                  "MACD 히스토그램 양전환", "MACD 히스토그램 음전환",
                  "볼린저 상단 돌파", "볼린저 하단 이탈",
                  "1시간 모멘텀 +", "1시간 모멘텀 "):
            self.assertIn(s, HTML)

    def test_btendwhy_knows_stop_loss(self):
        i = HTML.index("function btEndWhy(k)")
        blk = HTML[i:i + 1400]
        self.assertIn("case 'exit_stop':", blk)
        self.assertIn("t('손절', 'stop loss', '損切り', '止損', 'stop loss')", blk)

    def test_user_leverage_slider_still_free_1_to_100(self):
        sl = HTML[HTML.index("function btLevSliderHTML("):HTML.index("function btLevPaint(")]
        self.assertIn('min="1" max="100" step="1"', sl)
        self.assertIn("btLevClamp", HTML)
        self.assertIn("if (n > 100) n = 100;", HTML)      # 상한은 100× — 그 아래는 어떤 정수든
        self.assertIn("BT_LEV_TICKS = [1, 25, 50, 75, 100]", HTML)


if __name__ == "__main__":
    unittest.main()
