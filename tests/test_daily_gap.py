"""야후 일봉의 빈 최근 거래일 보완 — `^KS11` 12/17 봉이 null 로 오던 문제.

    python3 -m pytest tests/test_daily_gap.py -q

2026-12-18 아침 점검: Yahoo `8/finance/chart/%5EKS11?interval=1d` 응답에서 12/17 봉의
open/high/low/close 가 전부 null 이고 12/18(오늘) 봉만 왔다. 그 봉을 그냥 버리면 차트에
12/17 이 통째로 빠지고, 마지막 봉이 멈춰 현재가가 하루~이틀 늦게 보인다(meta 의
regularMarketPrice·1h/15m 분봉은 정상). 그래서 일봉만 골라 분봉·meta 로 보완한다.

네트워크는 부르지 않는다. `_yf_chart` 를 테스트 안에서 갈아 끼운다.
"""
import importlib
import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="daily-gap-"))
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
A = importlib.import_module("app")

DAY = 86400
# 실제 응답에서 가져온 시각(UTC) — 한국 일봉은 00:00 UTC(09:00 KST), 미국은 14:30 UTC.
D14 = 1797206400      # 2026-12-14 00:00
D15 = D14 + DAY       # 12-15
D16 = D14 + 2 * DAY   # 12-16
D17 = D14 + 3 * DAY   # 12-17
D18 = D14 + 4 * DAY   # 12-18
US_OPEN = 14 * 3600 + 1800      # 14:30 UTC = 09:30 ET


def daily_node(rows, meta=None):
    """Yahoo 일봉 응답 모양. rows = [(ts, o, h, l, c, v)] — 값이 None 인 봉도 그대로 넣는다."""
    def col(i):
        return [r[i] for r in rows]

    node = {"timestamp": col(0),
            "indicators": {"quote": [{"open": col(1), "high": col(2), "low": col(3),
                                      "close": col(4), "volume": col(5)}]}}
    if meta is not None:
        node["meta"] = meta
    return node


def intraday_node(bars):
    """15분봉 응답 모양. bars = [(ts, o, h, l, c, v)]."""
    return daily_node(bars)


def ks11_daily(with_today=True):
    rows = [(D14, 5163.16, 5192.72, 5115.62, 5131.24, 185600),
            (D15, 5105.12, 5105.40, 4899.99, 5010.04, 232400),
            (D16, 4883.31, 5079.62, 4862.12, 5039.69, 252800),
            (D17, None, None, None, None, None)]          # ← 실제로 비어 오던 봉
    if with_today:
        rows.append((D18, 5145.57, 5180.83, 5125.33, 5167.26, 36337))
    return daily_node(rows, ks11_meta())


def ks11_meta(price=5172.0, stamp=D18 + 35 * 60):
    return {"symbol": "^KS11", "currency": "KRW", "exchangeTimezoneName": "Asia/Seoul",
            "regularMarketPrice": price, "regularMarketTime": stamp,
            "regularMarketDayHigh": 5180.83, "regularMarketDayLow": 5125.33,
            "regularMarketVolume": 40000,
            "currentTradingPeriod": {"regular": {"start": D18, "end": D18 + 6 * 3600 + 1800,
                                                 "gmtoffset": 32400}}}


def ks11_15m():
    """12/17 하루(09:00~15:30 KST)를 15분봉으로 — 합치면 시 5192.30 고 5192.30 저 5103.24 종 5142.77."""
    bars = [(D17 + 1 * 3600, 5192.30, 5192.30, 5140.00, 5141.00, 40000),
            (D17 + 2 * 3600, 5141.00, 5150.00, 5103.24, 5130.00, 60000),
            (D17 + 3 * 3600, 5130.00, 5140.00, 5110.00, 5120.00, 30000),
            (D17 + 4 * 3600, 5120.00, 5160.00, 5115.00, 5142.77, 39423),
            (D18 + 35 * 60, 5145.57, 5180.83, 5125.33, 5170.00, 20000)]
    return intraday_node(bars)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="daily-gap-cache-")
        self.orig = {"CACHE_DIR": A.CACHE_DIR, "yf_chart": A._yf_chart}
        A.CACHE_DIR = self.tmp
        self.calls = []

    def tearDown(self):
        A.CACHE_DIR = self.orig["CACHE_DIR"]
        A._yf_chart = self.orig["yf_chart"]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def serve(self, daily, intraday=None):
        """`_yf_chart` 를 갈아 끼운다 — interval 별로 다른 응답을 준다."""
        def fake(market, interval, rng=None, period1=None, period2=None, timeout=None):
            self.calls.append(interval)
            if interval == "1d":
                return daily
            if intraday is None:
                raise RuntimeError("yahoo 15m boom")
            return intraday()
        A._yf_chart = fake


class FillHoleTest(_Base):
    def test_missing_middle_day_is_filled_from_15m(self):
        """12/17 봉이 null 이어도 15분봉을 하루로 묶어 채운다(12/16 은 건드리지 않는다)."""
        self.serve(ks11_daily(), ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        stamps = [r[0] for r in rows]
        self.assertIn(D17, stamps, "12/17 봉이 빠지면 안 된다")
        bar = [r for r in rows if r[0] == D17][0]
        self.assertAlmostEqual(bar[1], 5192.30, places=2)     # 시가 = 그날 첫 15분봉
        self.assertAlmostEqual(bar[2], 5192.30, places=2)     # 고가 = 하루 최고
        self.assertAlmostEqual(bar[3], 5103.24, places=2)     # 저가 = 하루 최저
        self.assertAlmostEqual(bar[4], 5142.77, places=2)     # 종가 = 마지막 15분봉
        self.assertAlmostEqual(bar[5], 169423, places=0)      # 거래량 = 합
        self.assertEqual(len(rows), len(set(stamps)), "같은 날 봉이 두 번 들어가면 안 된다")
        self.assertEqual([r[0] for r in rows], sorted(stamps))
        old = [r for r in rows if r[0] == D16][0]
        self.assertAlmostEqual(old[4], 5039.69, places=2)     # 이미 온 봉은 그대로
        self.assertIn("15m", self.calls, "빈 날이 있으면 분봉으로 확인한다")

    def test_last_bar_takes_meta_price(self):
        """마지막 봉 종가는 meta 현재가로 맞춘다 — 현재가가 하루 늦게 보이지 않게."""
        self.serve(ks11_daily(), ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        self.assertEqual(rows[-1][0], D18)
        self.assertAlmostEqual(rows[-1][4], 5172.0, places=2)
        self.assertGreaterEqual(rows[-1][2], 5180.83)         # 고가는 넓히기만 한다
        self.assertLessEqual(rows[-1][3], 5125.33)

    def test_meta_high_low_never_shrinks_the_bar(self):
        """meta 장중 고저가 봉보다 좁아도 봉의 고저를 깎지 않는다."""
        self.serve(ks11_daily(), ks11_15m)
        meta = ks11_meta(price=5000.0)
        meta["regularMarketDayHigh"] = 5050.0
        meta["regularMarketDayLow"] = 4990.0
        self.serve(daily_node([(D16, 4883.31, 5079.62, 4862.12, 5039.69, 252800),
                               (D18, 5145.57, 5180.83, 5125.33, 5167.26, 36337)], meta), ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        bar = rows[-1]
        self.assertAlmostEqual(bar[4], 5000.0, places=2)
        self.assertGreaterEqual(bar[2], 5180.83)
        self.assertLessEqual(bar[3], 5125.33)

    def test_tail_gap_is_filled_too(self):
        """오늘 봉이 아예 안 와도(마지막 봉이 그 전날) 분봉으로 오늘까지 채운다."""
        self.serve(ks11_daily(with_today=False), ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        stamps = [r[0] for r in rows]
        self.assertIn(D17, stamps)
        self.assertIn(D18, stamps)
        self.assertEqual(rows[-1][0], D18)

    def test_us_symbol_buckets_by_session_start(self):
        """미국 지수(14:30 UTC 봉)도 분봉을 같은 하루 칸으로 묶는다 — 시각이 어긋나면 안 된다."""
        u14, u15 = D16 + US_OPEN, D17 + US_OPEN
        daily = daily_node([(u14, 7000.0, 7100.0, 6990.0, 7050.0, 1000),
                            (u15, None, None, None, None, None),
                            (D18 + US_OPEN, 7100.0, 7200.0, 7090.0, 7196.6, 1200)],
                           {"regularMarketPrice": 7196.6, "regularMarketTime": D18 + US_OPEN + 3600,
                            "regularMarketDayHigh": 7200.0, "regularMarketDayLow": 7090.0,
                            "regularMarketVolume": 1200,
                            "currentTradingPeriod": {"regular": {"start": D18 + US_OPEN}}})
        intraday = intraday_node([(u15 + 1800, 7100.0, 7150.0, 7050.0, 7100.0, 500),
                                  (u15 + 7200, 7100.0, 7160.0, 7040.0, 7120.0, 500)])
        self.serve(daily, lambda: intraday)
        rows = A.fetch_stock_candles("^GSPC", "1d", 5)
        self.assertIn(u15, [r[0] for r in rows], "미국 봉 시각(14:30 UTC)으로 채워야 한다")
        bar = [r for r in rows if r[0] == u15][0]
        self.assertAlmostEqual(bar[1], 7100.0, places=2)
        self.assertAlmostEqual(bar[3], 7040.0, places=2)
        self.assertAlmostEqual(bar[4], 7120.0, places=2)


class NoFillTest(_Base):
    def test_complete_daily_makes_no_extra_request(self):
        """빈 봉이 없으면 분봉을 부르지 않는다(평소 요청 수 그대로)."""
        daily = daily_node([(D16, 4883.31, 5079.62, 4862.12, 5039.69, 252800),
                            (D17, 5192.30, 5192.30, 5103.24, 5142.77, 169423),
                            (D18, 5145.57, 5180.83, 5125.33, 5167.26, 36337)], ks11_meta())
        self.serve(daily, ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        self.assertEqual(self.calls, ["1d"])
        self.assertEqual(len(rows), 3)

    def test_no_meta_leaves_rows_alone(self):
        """meta 가 없으면(다른 응답 모양) 손대지 않고 그대로 돌려준다."""
        daily = daily_node([(D16, 4883.31, 5079.62, 4862.12, 5039.69, 252800),
                            (D17, 5192.30, 5192.30, 5103.24, 5142.77, 169423)])
        self.serve(daily, ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        self.assertEqual([r[0] for r in rows], [D16, D17])
        self.assertAlmostEqual(rows[-1][4], 5142.77, places=2)
        self.assertEqual(self.calls, ["1d"])

    def test_intraday_failure_still_returns_daily(self):
        """분봉이 죽어도 일봉은 그대로 나가고, 오늘 봉은 meta 로 남긴다."""
        self.serve(ks11_daily(), intraday=None)          # 15m 는 예외
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        stamps = [r[0] for r in rows]
        self.assertNotIn(D17, stamps)                    # 분봉이 없으면 채울 수 없다
        self.assertEqual(rows[-1][0], D18)
        self.assertAlmostEqual(rows[-1][4], 5172.0, places=2)

    def test_holiday_gap_is_not_invented(self):
        """휴장일은 15분봉에도 봉이 없다 — 없는 날을 만들어 넣지 않는다."""
        self.serve(ks11_daily(), lambda: intraday_node([(D18 + 35 * 60, 5145.57, 5180.83,
                                                         5125.33, 5170.0, 20000)]))
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        stamps = [r[0] for r in rows]
        self.assertNotIn(D17, stamps)
        self.assertEqual(stamps, sorted(set(stamps)))


class EmptyDailyTest(_Base):
    def test_meta_bar_replaces_empty_daily(self):
        """일봉이 통째로 비어 와도 meta 현재가로 한 봉은 그린다(빈 차트보다 낫다)."""
        self.serve(daily_node([], ks11_meta()), ks11_15m)
        rows = A.fetch_stock_candles("^KS11", "1d", 5)
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0][4], 5172.0, places=2)

    def test_empty_without_meta_still_errors(self):
        """meta 도 없으면 예전처럼 empty candles — 이상한 봉을 지어내지 않는다."""
        self.serve(daily_node([], None), ks11_15m)
        with self.assertRaises(RuntimeError):
            A.fetch_stock_candles("^KS11", "1d", 5)


class HelperTest(unittest.TestCase):
    def test_day_bucket_keeps_session_start(self):
        self.assertEqual(A._yf_day_bucket(D17, 0), D17)
        self.assertEqual(A._yf_day_bucket(D17 + 6 * 3600, 0), D17)
        u = D17 + US_OPEN
        self.assertEqual(A._yf_day_bucket(u + 3600, US_OPEN), u)

    def test_day_offset_reads_the_symbols_bar_time(self):
        self.assertEqual(A._yf_day_offset([[D17, 1, 1, 1, 1, 0]]), 0)
        self.assertEqual(A._yf_day_offset([[D17 + US_OPEN, 1, 1, 1, 1, 0]]), US_OPEN)
        self.assertEqual(A._yf_day_offset([]), 0)


if __name__ == "__main__":
    unittest.main()
