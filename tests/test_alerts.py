"""텔레그램 알림 기능 테스트 — 표준 라이브러리 unittest 만 쓴다(외부 의존성 없음).

    python3 -m unittest discover -s tests -v

네트워크는 부르지 않는다. 가격 조회·텔레그램 발송은 테스트 안에서 갈아 끼운다.
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

_TMP = tempfile.mkdtemp(prefix="alerts-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ["PRO_ACCESS_CODES"] = "PRO-TEST-CODE,SECOND-CODE"
os.environ["PUBLIC_URL"] = "https://example.test"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")

CLIENT = "client-test-0001"


class AlertLogicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alerts-case-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.TELEGRAM_BOT_TOKEN = ""
        A.PRO_ACCESS_CODES = ("PRO-TEST-CODE", "SECOND-CODE")
        A._BOT_INFO.update({"at": 0.0, "username": None, "enabled": False, "why": ""})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── 선 가격 계산 ──────────────────────────────────────
    def test_trendline_extrapolates_past_second_point(self):
        alert = {"kind": "trendline", "p1": {"t": 1000, "p": 10.0}, "p2": {"t": 2000, "p": 20.0}}
        self.assertAlmostEqual(A._line_at(alert, 2000), 20.0)
        self.assertAlmostEqual(A._line_at(alert, 3000), 30.0)      # 오른쪽 연장
        self.assertAlmostEqual(A._line_at(alert, 500), 5.0)        # 왼쪽도 같은 직선

    def test_trendline_downward_and_flat_guard(self):
        down = {"kind": "trendline", "p1": {"t": 0, "p": 100.0}, "p2": {"t": 100, "p": 0.0}}
        self.assertAlmostEqual(A._line_at(down, 150), -50.0)
        flat = {"kind": "trendline", "p1": {"t": 5, "p": 1.0}, "p2": {"t": 5, "p": 9.0}}
        self.assertIsNone(A._line_at(flat, 6))                     # 같은 시각 두 점은 선이 아니다

    def test_hline_uses_target_price(self):
        self.assertEqual(A._line_at({"kind": "hline", "targetPrice": 92_000}, 1), 92_000)
        self.assertIsNone(A._line_at({"kind": "hline"}, 1))

    # ── 판정 ─────────────────────────────────────────────
    def test_above_triggers_when_price_reaches_line(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "above"}
        self.assertIsNone(A._alert_hit(a, 99.0, 98.0, 0))
        self.assertIsNotNone(A._alert_hit(a, 100.0, 99.0, 0))
        self.assertIsNotNone(A._alert_hit(a, 101.0, 99.0, 0))

    def test_below_triggers_when_price_drops_to_line(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "below"}
        self.assertIsNone(A._alert_hit(a, 101.0, 102.0, 0))
        self.assertIsNotNone(A._alert_hit(a, 100.0, 101.0, 0))

    def test_cross_triggers_on_touch_or_crossing(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "cross"}
        self.assertIsNotNone(A._alert_hit(a, 100.00002, 99.0, 0))   # 닿음(허용 오차 안)
        self.assertIsNone(A._alert_hit(a, 101.0, 101.5, 0))         # 한참 위에서는 조용히
        hit = A._alert_hit(a, 100.4, 99.6, 0)                       # 위아래를 가로지름
        self.assertIsNotNone(hit)
        self.assertTrue(hit["crossed"])

    def test_trendline_cross_uses_time_extrapolated_price(self):
        a = {"kind": "trendline", "direction": "cross",
             "p1": {"t": 0, "p": 100.0}, "p2": {"t": 1000, "p": 200.0}}
        # t=2000 이면 선은 300. 지금 가격 299 → 허용 오차(0.06%) 안이면 닿은 것
        self.assertIsNotNone(A._alert_hit(a, 299.0, 305.0, 2000))
        self.assertIsNone(A._alert_hit(a, 250.0, 240.0, 2000))

    def test_bad_prices_are_ignored(self):
        a = {"kind": "hline", "targetPrice": 0, "direction": "cross"}
        self.assertIsNone(A._alert_hit(a, 100.0, 90.0, 0))
        self.assertIsNone(A._alert_hit({"kind": "hline", "targetPrice": 1}, None, 1, 0))

    # ── 잠든 사이 되짚기(replay) ─────────────────────────
    def test_replay_catches_wick_between_samples(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "cross"}
        bars = [[0, 98.0, 99.0, 97.0, 98.5, 1], [900, 98.5, 101.0, 98.0, 98.2, 1]]
        hit = A._alert_replay_hit(a, bars)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["ts"], 900)
        self.assertTrue(hit["crossed"])
        self.assertAlmostEqual(hit["px"], 101.0)
        self.assertIsNone(A._alert_replay_hit(a, [[0, 98.0, 99.0, 97.0, 98.5, 1]]))

    def test_replay_respects_direction(self):
        above = {"kind": "hline", "targetPrice": 100.0, "direction": "above"}
        self.assertIsNone(A._alert_replay_hit(above, [[0, 90.0, 99.0, 88.0, 95.0, 1]]))
        hit = A._alert_replay_hit(above, [[0, 90.0, 100.5, 88.0, 95.0, 1]])
        self.assertIsNotNone(hit)
        self.assertEqual(hit["side"], "high")
        below = {"kind": "hline", "targetPrice": 100.0, "direction": "below"}
        self.assertIsNone(A._alert_replay_hit(below, [[0, 110.0, 112.0, 101.0, 105.0, 1]]))
        hit = A._alert_replay_hit(below, [[0, 110.0, 112.0, 99.5, 105.0, 1]])
        self.assertIsNotNone(hit)
        self.assertEqual(hit["side"], "low")

    def test_replay_uses_line_at_each_candle_time(self):
        # 추세선: t=0 에서 100, t=1000 에서 200 → t=900 이면 190
        a = {"kind": "trendline", "direction": "cross",
             "p1": {"t": 0, "p": 100.0}, "p2": {"t": 1000, "p": 200.0}}
        self.assertIsNone(A._alert_replay_hit(a, [[900, 180.0, 185.0, 179.0, 181.0, 1]]))
        hit = A._alert_replay_hit(a, [[900, 180.0, 191.0, 179.0, 181.0, 1]])
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit["line"], 190.0)

    def test_replay_message_says_checked_and_candle(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "cross",
             "market": "BTCUSDT", "tf": "15m",
             "firedAt": 1_760_000_000, "lastCheck": 1_760_000_000,
             "firedBy": "replay", "firedBar": 1_759_999_100, "firedSide": "high"}
        txt = A._alert_message(a, 99.0, 100.0, True, "ko")
        self.assertIn("확인", txt)
        self.assertIn("15m봉 고가", txt)
        en = A._alert_message(a, 99.0, 100.0, True, "en")
        self.assertIn("Checked", en)
        self.assertIn("candle's high", en)

    # ── 저장소 ───────────────────────────────────────────
    def test_store_roundtrip_and_flock_under_threads(self):
        for i in range(40):
            def add(st, i=i):
                st.setdefault("alerts", []).append({"id": "x%d" % i})
            A._alerts_update(add)
        self.assertEqual(len(A._alerts_read()["alerts"]), 40)

    def test_gc_drops_old_triggered_and_expired_links(self):
        now = int(time.time())
        store = {
            "alerts": [
                {"id": "old", "triggered": 1, "firedAt": now - A.ALERTS_KEEP_SEC - 10},
                {"id": "new", "triggered": 1, "firedAt": now - 60},
                {"id": "live", "triggered": 0},
            ],
            "links": {"OLD": {"at": now - A.ALERTS_LINK_TTL - 10}, "LIVE": {"at": now}},
            "clients": {}, "tg": {"offset": 0},
        }
        A._alerts_gc(store, now)
        self.assertEqual([a["id"] for a in store["alerts"]], ["new", "live"])
        self.assertEqual(list(store["links"].keys()), ["LIVE"])

    def test_corrupt_file_does_not_break_read(self):
        with open(A.ALERTS_PATH, "w", encoding="utf-8") as fp:
            fp.write("{not json")
        self.assertEqual(A._alerts_read()["alerts"], [])

    # ── 연동 ─────────────────────────────────────────────
    def test_link_code_requires_token(self):
        c = A.app.test_client()
        r = c.post("/api/alerts/link-code", json={"clientId": CLIENT})
        self.assertEqual(r.status_code, 503)
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        r = c.post("/api/alerts/link-code", json={"clientId": CLIENT})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertRegex(body["code"], r"^[A-Z0-9]{8}$")
        self.assertEqual(body["url"], "https://t.me/my_chart_bot?start=" + body["code"])
        # 코드는 저장소에 남는다
        self.assertIn(body["code"], A._alerts_read()["links"])

    def test_link_status_matches_start_message(self):
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        c = A.app.test_client()
        code = "ABCD2345"
        A._alerts_update(lambda st: st.setdefault("links", {}).__setitem__(code, {"at": int(time.time())}))
        calls = {}

        def fake_call(method, params=None, timeout=8):
            calls["method"] = method
            if method == "getUpdates":
                return [{"update_id": 77, "message": {
                    "text": "/start " + code, "chat": {"id": 555001, "first_name": "종혁"}}}]
            return {}

        orig = A._tg_call
        A._tg_call = fake_call
        try:
            r = c.get("/api/alerts/link-status", query_string={"code": code, "clientId": CLIENT})
        finally:
            A._tg_call = orig
        body = r.get_json()
        self.assertTrue(body["linked"])
        self.assertEqual(body["chatId"], "555001")
        store = A._alerts_read()
        self.assertEqual(store["links"][code]["chatId"], "555001")
        self.assertEqual(store["clients"][CLIENT]["chatId"], "555001")
        self.assertEqual(store["tg"]["offset"], 78)          # 다음 polls 는 새 메시지부터


class AlertApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alerts-api-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ("PRO-TEST-CODE",)
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        self.sent = []
        self.orig_send = A._tg_send
        self.orig_price = A._alert_price
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.price = {"BTCUSDT": 100.0}
        A._alert_price = lambda market: self.price.get(market)
        self.candles = []
        self.orig_candles = A._alert_candles
        A._alert_candles = lambda market, tf, count: [list(r) for r in self.candles]
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send = self.orig_send
        A._alert_price = self.orig_price
        A._alert_candles = self.orig_candles
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, price=100.0, direction="above", market="BTCUSDT", pro=None):
        body = {"clientId": CLIENT, "chatId": "555001", "market": market, "tf": "15m",
                "kind": "hline", "label": "테스트", "targetPrice": price, "direction": direction,
                "drawId": "d1"}
        if pro:
            body["proKey"] = pro
        return self.c.post("/api/alerts", json=body)

    def test_free_limit_is_two(self):
        self.assertEqual(self.make(100.0).status_code, 200)
        self.assertEqual(self.make(101.0).status_code, 200)
        r = self.make(102.0)
        self.assertEqual(r.status_code, 402)
        self.assertEqual(r.get_json()["error"], "limit_reached")
        self.assertEqual(r.get_json()["maxFree"], 2)

    def test_pro_code_removes_limit(self):
        self.assertEqual(self.make(100.0).status_code, 200)
        self.assertEqual(self.make(101.0).status_code, 200)
        self.assertEqual(self.make(102.0).status_code, 402)          # 무료 2개 소진
        r = self.make(200.0, pro="PRO-TEST-CODE")
        self.assertEqual(r.status_code, 200)                         # 코드가 맞으면 통과
        self.assertTrue(r.get_json()["pro"])
        self.assertEqual(self.make(202.0, pro="PRO-TEST-CODE").status_code, 200)
        self.assertEqual(self.make(201.0, pro="NOPE").status_code, 402)   # 틀린 코드는 그대로 막힘

    def test_unlinked_client_cannot_create(self):
        A._alerts_update(lambda st: st["clients"].pop(CLIENT, None))
        r = self.make()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "not_linked")

    def test_list_hides_chat_id(self):
        r = self.make()
        self.assertEqual(r.status_code, 200)
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()
        self.assertEqual(body["used"], 1)
        self.assertEqual(body["freeLeft"], 1)
        self.assertEqual(body["chatTail"], "5001")
        self.assertNotIn("chatId", json.dumps(body))

    def test_watcher_sends_once_and_marks_triggered(self):
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        self.price["BTCUSDT"] = 99.0
        self.assertEqual(A._alerts_tick(), 0)          # 아직 아래
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(), 1)          # 돌파 → 1건 발송
        self.assertEqual(len(self.sent), 1)
        chat, text = self.sent[0]
        self.assertEqual(chat, "555001")
        self.assertIn("BTCUSDT", text)
        self.assertIn("example.test/?symbol=BTCUSDT&tf=15m", text)
        self.assertEqual(A._alerts_tick(), 0)          # 1회성 — 다시 보내지 않는다
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(A._alerts_read()["alerts"][0]["triggered"])
        # 울린 알림은 슬롯을 비워 준다
        self.assertEqual(self.make(120.0).status_code, 200)

    def test_failed_send_is_retried_then_given_up(self):
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        self.price["BTCUSDT"] = 101.0
        boom = lambda chat, text: (_ for _ in ()).throw(RuntimeError("chat not found"))
        A._tg_send = boom
        for _ in range(A.ALERTS_TRIES_MAX):
            A._alerts_tick()
            self.price["BTCUSDT"] = 101.0
        store = A._alerts_read()
        self.assertEqual(int(store["alerts"][0].get("tries") or 0), A.ALERTS_TRIES_MAX)
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.assertEqual(A._alerts_tick(), 0)          # 포기한 알림은 다시 보내지 않는다
        self.assertEqual(self.sent, [])

    def test_sleep_gap_replays_candles_and_sends(self):
        """잠든 사이 선을 넘었다 돌아온 구간을 봉 고가/저가로 잡아낸다."""
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        t0 = int(time.time()) - 1800
        self.price["BTCUSDT"] = 99.0
        self.candles = [[t0, 99.0, 99.5, 98.5, 99.0, 1]]
        self.assertEqual(A._alerts_tick(t0), 0)          # 첫 확인 — 아직 아래
        # 20분 잠들었다 깨어났다: 그 사이 100.4 까지 올랐다가 99.0 으로 돌아옴
        self.candles = [[t0, 99.0, 99.5, 98.5, 99.0, 1],
                        [t0 + 900, 99.0, 100.4, 98.8, 99.0, 1]]
        self.assertEqual(A._alerts_tick(t0 + 1200), 1)
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][1]
        self.assertIn("확인", text)
        self.assertIn("잠든 사이", text)
        a = A._alerts_read()["alerts"][0]
        self.assertTrue(a["triggered"])
        self.assertEqual(a["firedBy"], "replay")
        self.assertEqual(a["firedBar"], t0 + 900)
        self.assertAlmostEqual(a["firedPx"], 100.4)
        self.assertEqual(A._alerts_tick(t0 + 1230), 0)   # 1회성 — 다시 보내지 않는다
        self.assertEqual(len(self.sent), 1)

    def test_short_gap_does_not_fetch_candles(self):
        calls = []
        A._alert_candles = lambda market, tf, count: (calls.append(market), [])[1]
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        t0 = int(time.time()) - 120
        self.price["BTCUSDT"] = 99.0
        A._alerts_tick(t0)
        A._alerts_tick(t0 + 30)
        self.assertEqual(calls, [])
        self.assertEqual(self.sent, [])

    def test_list_and_health_expose_last_check(self):
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()
        self.assertIn("lastCheck", body["alerts"][0])
        self.assertFalse(body["alerts"][0]["replay"])
        t0 = int(time.time()) - 120
        self.price["BTCUSDT"] = 99.0
        A._alerts_tick(t0)
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()
        self.assertEqual(body["alerts"][0]["lastCheck"], t0)
        health = self.c.get("/api/alerts/health").get_json()
        self.assertEqual(health["lastCheck"], t0)
        self.assertGreaterEqual(health["staleSec"], 100)

    def test_trendline_alert_roundtrip(self):
        body = {"clientId": CLIENT, "chatId": "555001", "market": "BTCUSDT", "tf": "1h",
                "kind": "trendline", "direction": "cross", "drawId": "d9",
                "p1": {"t": 1000, "p": 90.0}, "p2": {"t": 2000, "p": 100.0}}
        r = self.c.post("/api/alerts", json=body)
        self.assertEqual(r.status_code, 200)
        a = r.get_json()["alert"]
        self.assertEqual(a["p1"], {"t": 1000, "p": 90.0})
        self.assertIsNone(a["targetPrice"])

    def test_bad_payloads_rejected(self):
        base = {"clientId": CLIENT, "chatId": "555001", "market": "BTCUSDT", "tf": "15m",
                "kind": "hline", "targetPrice": 100}
        self.assertEqual(self.c.post("/api/alerts", json={**base, "targetPrice": -1}).status_code, 400)
        self.assertEqual(self.c.post("/api/alerts", json={**base, "tf": "3h"}).status_code, 400)
        self.assertEqual(self.c.post("/api/alerts", json={**base, "kind": "star"}).status_code, 400)
        self.assertEqual(self.c.post("/api/alerts", json={**base, "market": "no such"}).status_code, 400)
        self.assertEqual(self.c.post("/api/alerts", json={**base, "clientId": ""}).status_code, 400)

    def test_duplicate_line_is_not_registered_twice(self):
        self.assertEqual(self.make(100.0).status_code, 200)
        r = self.make(100.0)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["duplicate"])
        self.assertEqual(len(A._alerts_read()["alerts"]), 1)

    def test_delete_and_rearm(self):
        aid = self.make(100.0).get_json()["alert"]["id"]
        wrong = self.c.delete("/api/alerts/" + aid, query_string={"clientId": "someone-else"})
        self.assertEqual(wrong.status_code, 404)
        ok = self.c.delete("/api/alerts/" + aid, query_string={"clientId": CLIENT})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(A._alerts_read()["alerts"], [])
        # 다시 무장 — 울린 알림을 다시 켜면 슬롯을 다시 쓴다
        aid2 = self.make(110.0).get_json()["alert"]["id"]
        A._alerts_update(lambda st: [a.update({"triggered": 1, "firedAt": int(time.time())})
                                    for a in st["alerts"] if a["id"] == aid2])
        r = self.c.post("/api/alerts/%s/rearm" % aid2, json={"clientId": CLIENT})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["alert"]["triggered"])

    def test_config_reports_bot_state(self):
        body = self.c.get("/api/alerts/config").get_json()
        self.assertTrue(body["enabled"])
        self.assertEqual(body["botUsername"], "my_chart_bot")
        self.assertEqual(body["maxFree"], 2)
        A.TELEGRAM_BOT_TOKEN = ""
        A._BOT_INFO.update({"at": 0.0})
        body = self.c.get("/api/alerts/config").get_json()
        self.assertFalse(body["enabled"])
        self.assertEqual(body["why"], "no_token")

    def test_health_endpoint_hides_secrets(self):
        self.make(100.0)
        body = self.c.get("/api/alerts/health").get_json()
        self.assertTrue(body["bot"])
        self.assertEqual(body["active"], 1)
        self.assertNotIn("123:abc", json.dumps(body))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TrackTest(unittest.TestCase):
    """레퍼럴 클릭 집계 — OKX 와 Binance 를 따로 센다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="track-")
        A.STATS_PATH = os.path.join(self.tmp, "stats.json")
        self.c = A.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_binance_and_okx_clicks_are_counted_separately(self):
        for ev in ("binance_click", "binance_click", "okx_click"):
            r = self.c.post("/api/track", json={"event": ev})
            self.assertEqual(r.status_code, 200)
        body = self.c.get("/api/stats").get_json()
        self.assertEqual(body["binance_clicks"], 2)
        self.assertEqual(body["okx_clicks"], 1)

    def test_unknown_event_is_rejected(self):
        self.assertEqual(self.c.post("/api/track", json={"event": "boom"}).status_code, 400)


class ConditionAlertTest(unittest.TestCase):
    """조건 알림 — 김프 %·RSI·거래대금 급증을 값으로 판정한다.

    값 계산(봉·환율·업비트 시세)은 테스트 안에서 갈아 끼우고, 판정·등록·발송만 확인한다.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cond-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        self.orig_cache = A.CACHE_DIR
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ("PRO-TEST-CODE",)
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        self.sent = []
        self.orig_send = A._tg_send
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.orig_candles = A._alert_candles
        self.candles = []
        A._alert_candles = lambda market, tf, count: [list(r) for r in self.candles]
        self.orig_cond = A._cond_value
        self.cond = {"value": None}
        A._cond_value = lambda alert, now=None: self.cond["value"]
        self.orig_price = A._alert_price
        A._alert_price = lambda market: 100.0
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send = self.orig_send
        A._alert_candles = self.orig_candles
        A._cond_value = self.orig_cond
        A._alert_price = self.orig_price
        A.CACHE_DIR = self.orig_cache
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, **body):
        payload = {"clientId": CLIENT, "market": "BTCUSDT", "tf": "15m", "lang": "ko"}
        payload.update(body)
        return self.c.post("/api/alerts", json=payload)

    # ── 기준 비교 ─────────────────────────────────────────
    def test_kimp_threshold_above_and_below(self):
        a = {"kind": "kimp", "threshold": 2.0, "direction": "above"}
        self.assertIsNone(A._cond_hit(a, 1.99))
        hit = A._cond_hit(a, 2.0)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit["value"], 2.0)
        self.assertAlmostEqual(hit["line"], 2.0)
        b = {"kind": "kimp", "threshold": -1.0, "direction": "below"}
        self.assertIsNone(A._cond_hit(b, -0.4))
        self.assertIsNotNone(A._cond_hit(b, -1.2))          # 역프(마이너스 김프)

    def test_rsi_thresholds_both_sides(self):
        under = {"kind": "rsi", "threshold": 30, "direction": "below"}
        self.assertIsNone(A._cond_hit(under, 30.4))
        self.assertIsNotNone(A._cond_hit(under, 28.7))
        over = {"kind": "rsi", "threshold": 70, "direction": "above"}
        self.assertIsNone(A._cond_hit(over, 69.9))
        self.assertIsNotNone(A._cond_hit(over, 70.0))

    def test_vol_multiple_threshold(self):
        a = {"kind": "vol", "threshold": 3, "direction": "above"}
        self.assertIsNone(A._cond_hit(a, 2.99))
        self.assertIsNotNone(A._cond_hit(a, 3.0))

    def test_missing_values_never_fire(self):
        a = {"kind": "rsi", "threshold": 30, "direction": "below"}
        self.assertIsNone(A._cond_hit(a, None))
        self.assertIsNone(A._cond_hit({"kind": "rsi", "direction": "below"}, 10))
        self.assertIsNone(A._cond_hit({"kind": "star", "threshold": 1}, 10))

    # ── 값 계산 ──────────────────────────────────────────
    def _bars(self, closes, vols=None, start=1700000000, step=900):
        vols = vols or [10] * len(closes)
        return [[start + i * step, c, c, c, c, vols[i]] for i, c in enumerate(closes)]

    def _flush(self):
        """조건용 봉 캐시(15초)를 비운다 — 테스트에서는 매번 새 봉을 쓰도록."""
        shutil.rmtree(A.CACHE_DIR, ignore_errors=True)

    def test_rsi_value_uses_closed_candles_only(self):
        closes = list(range(100, 130))                       # 30봉 연속 상승 → RSI 100
        bars = self._bars(closes)
        last = bars[-1][0]
        self.candles = bars + [[last + 900, 40, 40, 40, 40, 99]]   # 아직 안 끝난 봉(무시되어야 함)
        self.assertAlmostEqual(A._cond_rsi("BTCUSDT", "15m", now=last + 900), 100.0, places=3)
        self._flush()
        self.candles = self._bars(list(range(130, 100, -1)))
        self.assertAlmostEqual(A._cond_rsi("BTCUSDT", "15m", now=last), 0.0, places=3)

    def test_rsi_value_none_when_not_enough_bars(self):
        self.candles = self._bars(list(range(100, 110)))
        self.assertIsNone(A._cond_rsi("BTCUSDT", "15m", now=1700000000 + 900 * 20))

    def test_volume_multiple_against_previous_20(self):
        vols = [10] * 20 + [45]
        rs = self._bars([100] * 21, vols)
        self.candles = rs
        self.assertAlmostEqual(A._cond_volx("BTCUSDT", "15m", now=rs[-1][0] + 900), 4.5, places=6)

    def test_volume_multiple_none_without_base(self):
        self.candles = self._bars([100] * 21, [0] * 21)
        self.assertIsNone(A._cond_volx("BTCUSDT", "15m", now=1700000000 + 900 * 30))

    def test_kimp_percentage_math(self):
        orig = (A.fetch_usdkrw, A.fetch_upbit, A.fetch_quotes)
        A.fetch_usdkrw = lambda: {"r": 1300.0, "src": "test"}
        A.fetch_upbit = lambda: {"u": {"BTC": {"p": 130_000_000.0}}}
        A.fetch_quotes = lambda: {"q": [{"m": "BTCUSDT", "p": 100_000.0},
                                        {"m": "ETHUSDT", "p": 3_000.0}]}
        try:
            # 100,000 USDT × 1,300 = 130,000,000 → 김프 0%
            self.assertAlmostEqual(A._cond_kimp("BTCUSDT"), 0.0, places=6)
            A.fetch_upbit = lambda: {"u": {"BTC": {"p": 133_900_000.0}}}
            self.assertAlmostEqual(A._cond_kimp("BTCUSDT"), 3.0, places=6)
            # 업비트에 없는 종목은 잴 수 없다
            self.assertIsNone(A._cond_kimp("ETHUSDT"))
            self.assertIsNone(A._cond_kimp("BTCUSDC"))        # 김프는 USDT 종목만
        finally:
            A.fetch_usdkrw, A.fetch_upbit, A.fetch_quotes = orig

    def test_cond_value_routes_by_kind(self):
        real = self.orig_cond          # setUp 에서 tick 테스트용으로 갈아 끼운 것을 되돌려 쓴다
        self.candles = self._bars([100] * 21, [10] * 20 + [30])
        now = self.candles[-1][0] + 900
        self.assertAlmostEqual(real({"kind": "vol", "market": "BTCUSDT", "tf": "15m"}, now), 3.0, places=6)
        self._flush()
        self.assertIsNone(real({"kind": "rsi", "market": "BTCUSDT", "tf": "3h"}, now))
        self.assertIsNone(real({"kind": "hline", "market": "BTCUSDT", "tf": "15m"}, now))

    # ── 문구 ─────────────────────────────────────────────
    def test_messages_name_the_condition(self):
        base = {"market": "BTCUSDT", "tf": "15m", "firedAt": 1760000000, "lastCheck": 1760000000}
        ko = A._alert_cond_message({"kind": "kimp", "threshold": 3, "direction": "above", **base}, 3.42, "ko")
        self.assertIn("김프", ko)
        self.assertIn("+3.42%", ko)
        self.assertIn("≥ 3.00%", ko)
        self.assertIn("example.test/?symbol=BTCUSDT&tf=15m", ko)
        rsi = A._alert_cond_message({"kind": "rsi", "threshold": 70, "direction": "above", **base}, 74.26, "ko")
        self.assertIn("RSI(14) 74.3", rsi)
        self.assertIn("15분봉", rsi)
        vol = A._alert_cond_message({"kind": "vol", "threshold": 3, "direction": "above", **base}, 4.2, "ko")
        self.assertIn("×4.20", vol)
        self.assertIn("직전 20봉", vol)
        en = A._alert_cond_message({"kind": "vol", "threshold": 3, "direction": "above", **base}, 4.2, "en")
        self.assertIn("Volume surge", en)
        self.assertIn("Checked", en)
        ja = A._alert_cond_message({"kind": "rsi", "threshold": 30, "direction": "below", **base}, 21.0, "ja")
        self.assertIn("RSI 通知", ja)
        self.assertIn("≤ 30", ja)

    # ── 등록·발송 ────────────────────────────────────────
    def test_create_kimp_condition_and_fire_once(self):
        r = self.add(kind="kimp", threshold=2.0, direction="above", label="김프 2%")
        self.assertEqual(r.status_code, 200)
        alert = r.get_json()["alert"]
        self.assertEqual(alert["kind"], "kimp")
        self.assertAlmostEqual(alert["threshold"], 2.0)
        self.cond["value"] = 1.4
        self.assertEqual(A._alerts_tick(), 0)                 # 아직 기준 아래
        self.assertEqual(self.sent, [])
        store = A._alerts_read()
        self.assertAlmostEqual(store["alerts"][0]["lastValue"], 1.4)
        self.cond["value"] = 2.6
        self.assertEqual(A._alerts_tick(), 1)                 # 넘었다 → 1건
        self.assertEqual(len(self.sent), 1)
        chat, text = self.sent[0]
        self.assertEqual(chat, "555001")
        self.assertIn("김프", text)
        self.assertIn("+2.60%", text)
        self.assertIn("김프 2%", text)
        self.assertEqual(A._alerts_tick(), 0)                 # 1회성
        self.assertEqual(len(self.sent), 1)
        fired = A._alerts_read()["alerts"][0]
        self.assertTrue(fired["triggered"])
        self.assertAlmostEqual(fired["firedPx"], 2.6)

    def test_create_rsi_condition_below(self):
        r = self.add(kind="rsi", threshold=30, direction="below", market="ETHUSDT", tf="1h")
        self.assertEqual(r.status_code, 200)
        self.cond["value"] = 34.0
        self.assertEqual(A._alerts_tick(), 0)
        self.cond["value"] = 28.2
        self.assertEqual(A._alerts_tick(), 1)
        self.assertIn("RSI(14) 28.2", self.sent[0][1])
        self.assertIn("1시간봉", self.sent[0][1])

    def test_create_vol_condition(self):
        r = self.add(kind="vol", threshold=3, direction="above", market="SOLUSDT", tf="4h")
        self.assertEqual(r.status_code, 200)
        self.cond["value"] = 5.1
        self.assertEqual(A._alerts_tick(), 1)
        self.assertIn("거래대금 급증", self.sent[0][1])
        self.assertIn("×5.10", self.sent[0][1])

    def test_condition_alert_retries_failed_send_with_same_value(self):
        self.add(kind="rsi", threshold=70, direction="above")
        self.cond["value"] = 80.0
        boom = lambda chat, text: (_ for _ in ()).throw(RuntimeError("chat not found"))
        A._tg_send = boom
        self.assertEqual(A._alerts_tick(), 0)                # 울렸지만 못 보냄
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.cond["value"] = None                            # 값을 못 재도 저장한 값으로 다시 보낸다
        self.assertEqual(A._alerts_tick(), 1)
        self.assertIn("RSI(14) 80.0", self.sent[0][1])

    def test_condition_without_value_does_not_touch_last_check(self):
        self.add(kind="kimp", threshold=2.0, direction="above")
        self.cond["value"] = None
        self.assertEqual(A._alerts_tick(), 0)
        self.assertIsNone(A._alerts_read()["alerts"][0].get("lastCheck"))

    def test_duplicate_condition_is_not_registered_twice(self):
        self.assertEqual(self.add(kind="kimp", threshold=2.0, direction="above").status_code, 200)
        r = self.add(kind="kimp", threshold=2.0, direction="above")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["duplicate"])
        self.assertEqual(len(A._alerts_read()["alerts"]), 1)
        self.assertEqual(self.add(kind="kimp", threshold=2.5, direction="above").status_code, 200)
        self.assertEqual(len(A._alerts_read()["alerts"]), 2)

    def test_bad_condition_payloads(self):
        self.assertEqual(self.add(kind="rsi", threshold=120, direction="above").status_code, 400)
        self.assertEqual(self.add(kind="rsi", threshold=30).status_code, 200)      # 방향 없으면 위로
        self.assertEqual(self.add(kind="vol", threshold=0.5, direction="above").status_code, 400)
        self.assertEqual(self.add(kind="kimp", threshold=2, market="ETHUSDC").status_code, 400)
        self.assertEqual(self.add(kind="kimp", threshold=None).status_code, 400)
        self.assertEqual(self.add(kind="kimp", threshold=2, tf="3h").status_code, 200)   # 김프는 봉을 안 본다

    def test_condition_uses_free_slot_then_pro_unlocks(self):
        self.assertEqual(self.add(kind="kimp", threshold=1, direction="above").status_code, 200)
        self.assertEqual(self.add(kind="rsi", threshold=70, direction="above").status_code, 200)
        self.assertEqual(self.add(kind="vol", threshold=3, direction="above").status_code, 402)
        r = self.add(kind="vol", threshold=3, direction="above", proKey="PRO-TEST-CODE")
        self.assertEqual(r.status_code, 200)
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT, "proKey": "PRO-TEST-CODE"}).get_json()
        self.assertTrue(body["pro"])
        self.assertEqual(body["used"], 3)
        self.assertEqual([a["kind"] for a in body["alerts"]], ["kimp", "rsi", "vol"])

    def test_config_lists_condition_kinds(self):
        body = self.c.get("/api/alerts/config").get_json()
        self.assertEqual(body["condKinds"], ["kimp", "rsi", "vol"])
        self.assertEqual(body["volBars"], 20)


class RepeatTagTest(unittest.TestCase):
    """반복 주기 표시 문구 — 1회·5분·10분을 세 언어로 짧게 적는다."""

    def test_tag_names_period_and_count(self):
        self.assertIn("🔁 5분마다 반복 (#2회)", A._alert_repeat_tag({"repeatSec": 300, "firedCount": 2}, "ko"))
        self.assertIn("🔁 every 5m (#2)", A._alert_repeat_tag({"repeatSec": 300, "firedCount": 2}, "en"))
        self.assertIn("🔁 5分ごと (#2回)", A._alert_repeat_tag({"repeatSec": 300, "firedCount": 2}, "ja"))
        self.assertIn("🔁 10분마다 반복 (#4회)", A._alert_repeat_tag({"repeatSec": 600, "firedCount": 4}, "ko"))
        self.assertIn("끌 수 있어요", A._alert_repeat_tag({"repeatSec": 600, "firedCount": 1}, "ko"))

    def test_one_shot_has_no_repeat_tag(self):
        self.assertEqual(A._alert_repeat_tag({"repeatSec": 0, "firedCount": 3}, "ko"), "")
        self.assertEqual(A._alert_repeat_tag({}, "ko"), "")
        self.assertEqual(A._alert_repeat_tag({"repeatSec": 123, "firedCount": 3}, "ko"), "")   # 허용값 밖

    def test_repeat_sec_reader_and_request_parser(self):
        self.assertEqual(A._alert_repeat_sec({"repeatSec": 300}), 300)
        self.assertEqual(A._alert_repeat_sec({"repeatSec": "600"}), 600)
        self.assertEqual(A._alert_repeat_sec({"repeatSec": 120}), 0)      # 허용값 밖은 1회로 본다
        self.assertEqual(A._alert_repeat_in({}), 0)
        self.assertEqual(A._alert_repeat_in({"repeatSec": 300}), 300)
        self.assertEqual(A._alert_repeat_in({"repeatMin": 10}), 600)
        self.assertIsNone(A._alert_repeat_in({"repeatSec": 60}))
        self.assertIsNone(A._alert_repeat_in({"repeatMin": 4}))
        self.assertIsNone(A._alert_repeat_in({"repeatSec": "abc"}))

    def test_repeat_due_needs_period_after_first(self):
        self.assertTrue(A._alert_repeat_due({"repeatSec": 300, "lastFiredAt": None}, 1000))
        self.assertFalse(A._alert_repeat_due({"repeatSec": 300, "lastFiredAt": 1000}, 1299))
        self.assertTrue(A._alert_repeat_due({"repeatSec": 300, "lastFiredAt": 1000}, 1300))
        self.assertFalse(A._alert_repeat_due({"repeatSec": 0, "lastFiredAt": None}, 1300))

    def test_line_message_carries_repeat_tag(self):
        a = {"kind": "hline", "targetPrice": 100.0, "direction": "above", "market": "BTCUSDT",
             "tf": "15m", "repeatSec": 600, "firedCount": 3,
             "firedAt": 1760000000, "lastCheck": 1760000000}
        txt = A._alert_message(a, 101.0, 100.0, False, "ko")
        self.assertIn("🔁 10분마다 반복 (#3회)", txt)
        self.assertIn("example.test/?symbol=BTCUSDT&tf=15m", txt)      # 링크는 그대로 남는다
        en = A._alert_message(a, 101.0, 100.0, False, "en")
        self.assertIn("🔁 every 10m (#3)", en)

    def test_condition_message_carries_repeat_tag(self):
        a = {"kind": "kimp", "threshold": 3, "direction": "above", "market": "BTCUSDT", "tf": "1h",
             "repeatSec": 300, "firedCount": 2, "firedAt": 1760000000, "lastCheck": 1760000000}
        txt = A._alert_cond_message(a, 3.42, "ko")
        self.assertIn("🔁 5분마다 반복 (#2회)", txt)
        ja = A._alert_cond_message(a, 3.42, "ja")
        self.assertIn("🔁 5分ごと (#2回)", ja)


class RepeatAlertTest(unittest.TestCase):
    """반복 주기 — 0 은 1회 잠금, 300·600 은 주기가 지날 때마다 다시 보낸다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="repeat-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        self.orig_cache = A.CACHE_DIR
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ("PRO-TEST-CODE",)
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        self.sent = []
        self.orig_send = A._tg_send
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.price = {"BTCUSDT": 100.0}
        self.orig_price = A._alert_price
        A._alert_price = lambda market: self.price.get(market)
        self.candles = []
        self.orig_candles = A._alert_candles
        A._alert_candles = lambda market, tf, count: [list(r) for r in self.candles]
        self.orig_cond = A._cond_value
        self.cond = {"value": None}
        A._cond_value = lambda alert, now=None: self.cond["value"]
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send = self.orig_send
        A._alert_price = self.orig_price
        A._alert_candles = self.orig_candles
        A._cond_value = self.orig_cond
        A.CACHE_DIR = self.orig_cache
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, price=100.0, direction="above", repeat=None, market="BTCUSDT"):
        body = {"clientId": CLIENT, "chatId": "555001", "market": market, "tf": "15m",
                "kind": "hline", "label": "반복", "targetPrice": price, "direction": direction}
        if repeat is not None:
            body["repeatSec"] = repeat
        return self.c.post("/api/alerts", json=body)

    def add_cond(self, **kw):
        body = {"clientId": CLIENT, "market": "BTCUSDT", "tf": "15m", "kind": "kimp",
                "threshold": 2.0, "direction": "above", "lang": "ko"}
        body.update(kw)
        return self.c.post("/api/alerts", json=body)

    def rec(self):
        return A._alerts_read()["alerts"][0]

    # ── 등록·검증 ────────────────────────────────────────
    def test_repeat_sec_is_stored_and_listed(self):
        r = self.make(100.0, repeat=300)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["alert"]["repeatSec"], 300)
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()
        self.assertEqual(body["alerts"][0]["repeatSec"], 300)
        self.assertEqual(body["alerts"][0]["firedCount"], 0)

    def test_default_is_once(self):
        self.assertEqual(self.make(100.0).get_json()["alert"]["repeatSec"], 0)

    def test_repeat_min_is_accepted(self):
        body = {"clientId": CLIENT, "market": "BTCUSDT", "tf": "15m", "kind": "hline",
                "targetPrice": 100.0, "direction": "above", "repeatMin": 5}
        r = self.c.post("/api/alerts", json=body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["alert"]["repeatSec"], 300)

    def test_bad_repeat_is_rejected(self):
        for bad in (120, -300, 60, 900, "abc", 5):
            r = self.make(100.0 + (bad if isinstance(bad, int) else 0), repeat=bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.get_json()["error"], "bad_repeat")
        self.assertEqual(A._alerts_read()["alerts"], [])

    def test_config_lists_repeat_choices(self):
        body = self.c.get("/api/alerts/config").get_json()
        self.assertEqual(body["repeatSecs"], [0, 300, 600])

    # ── 1회만 ────────────────────────────────────────────
    def test_once_fires_and_locks(self):
        self.make(100.0, repeat=0)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)
        a = self.rec()
        self.assertTrue(a["triggered"])
        self.assertEqual(a["firedCount"], 1)
        self.assertEqual(A._alerts_tick(t0 + 600), 0)      # 10분이 지나도 다시 보내지 않는다
        self.assertEqual(A._alerts_tick(t0 + 1800), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(A._alerts_read()["alerts"][0]["repeatSec"], 0)
        self.assertNotIn("🔁", self.sent[0][1])

    # ── 5분 반복 ─────────────────────────────────────────
    def test_repeat_5m_fires_each_period(self):
        self.make(100.0, repeat=300)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)            # 첫 발송
        a = self.rec()
        self.assertFalse(a["triggered"])                   # 잠그지 않는다(계속 지켜본다)
        self.assertEqual(a["firedCount"], 1)
        self.assertEqual(a["lastFiredAt"], t0)
        self.assertEqual(A._alerts_tick(t0 + 30), 0)       # 주기 전
        self.assertEqual(A._alerts_tick(t0 + 299), 0)
        self.assertEqual(A._alerts_tick(t0 + 300), 1)      # 5분 → 2번째
        self.assertIn("🔁 5분마다 반복 (#2회)", self.sent[-1][1])
        self.assertEqual(A._alerts_tick(t0 + 330), 0)
        self.assertEqual(A._alerts_tick(t0 + 599), 0)
        self.assertEqual(A._alerts_tick(t0 + 600), 1)      # 10분 → 3번째
        self.assertIn("🔁 5분마다 반복 (#3회)", self.sent[-1][1])
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.rec()["firedCount"], 3)

    def test_repeat_10m_fires_each_ten_minutes(self):
        self.make(100.0, repeat=600)
        t0 = 2_000_000_000
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)
        self.assertEqual(A._alerts_tick(t0 + 300), 0)      # 5분으로는 아직
        self.assertEqual(A._alerts_tick(t0 + 599), 0)
        self.assertEqual(A._alerts_tick(t0 + 600), 1)
        self.assertIn("🔁 10분마다 반복 (#2회)", self.sent[-1][1])

    def test_repeat_waits_while_condition_is_not_met(self):
        self.make(100.0, repeat=300)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)
        self.price["BTCUSDT"] = 99.0                       # 선 아래로 내려감
        self.assertEqual(A._alerts_tick(t0 + 400), 0)      # 주기는 지났지만 조건이 아니다
        self.assertEqual(A._alerts_tick(t0 + 700), 0)
        self.assertEqual(len(self.sent), 1)
        self.price["BTCUSDT"] = 100.5                      # 다시 위로
        self.assertEqual(A._alerts_tick(t0 + 730), 1)      # 조건이 다시 차면 보낸다
        self.assertIn("(#2회)", self.sent[-1][1])

    def test_repeat_condition_alert_fires_each_period(self):
        self.assertEqual(self.add_cond(repeatSec=300).status_code, 200)
        t0 = 1_700_000_000
        self.cond["value"] = 2.6
        self.assertEqual(A._alerts_tick(t0), 1)
        a = self.rec()
        self.assertFalse(a["triggered"])
        self.assertEqual(a["firedCount"], 1)
        self.assertEqual(A._alerts_tick(t0 + 30), 0)
        self.assertEqual(A._alerts_tick(t0 + 300), 1)
        self.assertIn("🔁 5분마다 반복 (#2회)", self.sent[-1][1])
        self.cond["value"] = 1.2                            # 기준 아래로 — 이번 주기는 조용히
        self.assertEqual(A._alerts_tick(t0 + 700), 0)
        self.cond["value"] = 2.8
        self.assertEqual(A._alerts_tick(t0 + 730), 1)       # 다시 차면 3번째
        self.assertIn("(#3회)", self.sent[-1][1])

    # ── 멈춤·실패·replay ────────────────────────────────
    def test_delete_stops_repeat(self):
        self.make(100.0, repeat=300)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)
        aid = self.rec()["id"]
        self.assertEqual(self.c.delete("/api/alerts/" + aid, query_string={"clientId": CLIENT}).status_code, 200)
        self.assertEqual(A._alerts_tick(t0 + 600), 0)       # 지운 알림은 다시 오지 않는다
        self.assertEqual(len(self.sent), 1)

    def test_repeat_retries_failed_send_with_same_count(self):
        self.make(100.0, repeat=300)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        boom = lambda chat, text: (_ for _ in ()).throw(RuntimeError("chat not found"))
        A._tg_send = boom
        self.assertEqual(A._alerts_tick(t0), 0)             # 울렸지만 못 보냄
        self.assertEqual(self.rec()["firedCount"], 1)
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.assertEqual(A._alerts_tick(t0 + 30), 1)        # 같은 회차를 다시 보낸다(새 회차 아님)
        self.assertIn("(#1회)", self.sent[-1][1])
        self.assertEqual(self.rec()["firedCount"], 1)

    def test_repeat_does_not_replay_after_first_fire(self):
        self.make(100.0, repeat=300)
        t0 = int(time.time()) - 3600
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0), 1)
        # 서버가 30분 잠든 사이 봉에서 선을 넘었다 — 이미 울린 반복 알림은 되짚지 않는다
        self.candles = [[t0 + 900, 100.0, 100.6, 99.8, 100.0, 1]]
        self.price["BTCUSDT"] = 99.0
        self.assertEqual(A._alerts_tick(t0 + 1800), 0)
        self.assertEqual(len(self.sent), 1)

    def test_repeat_still_replays_before_first_fire(self):
        self.make(100.0, repeat=300)
        t0 = int(time.time()) - 1800
        self.price["BTCUSDT"] = 99.0
        self.candles = [[t0, 99.0, 99.5, 98.5, 99.0, 1]]
        self.assertEqual(A._alerts_tick(t0), 0)
        self.candles = [[t0, 99.0, 99.5, 98.5, 99.0, 1],
                        [t0 + 900, 99.0, 100.4, 98.8, 99.0, 1]]
        self.assertEqual(A._alerts_tick(t0 + 1200), 1)      # 첫 발송은 되짚기로 잡는다
        a = self.rec()
        self.assertEqual(a["firedBy"], "replay")
        self.assertFalse(a["triggered"])
        self.assertIn("🔁 5분마다 반복 (#1회)", self.sent[-1][1])

    # ── 중복 등록·자리 ──────────────────────────────────
    def test_same_alert_with_other_period_updates_it(self):
        self.assertEqual(self.make(100.0).status_code, 200)          # 1회로 켜 둔 알림
        r = self.make(100.0, repeat=300)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["duplicate"])
        self.assertTrue(body["repeatChanged"])
        self.assertEqual(body["alert"]["repeatSec"], 300)
        alerts = A._alerts_read()["alerts"]
        self.assertEqual(len(alerts), 1)                             # 새로 만들지 않는다
        self.assertEqual(alerts[0]["repeatSec"], 300)

    def test_same_alert_same_period_is_plain_duplicate(self):
        self.make(100.0, repeat=600)
        r = self.make(100.0, repeat=600)
        self.assertTrue(r.get_json()["duplicate"])
        self.assertFalse(r.get_json()["repeatChanged"])

    def test_repeat_alert_keeps_its_slot(self):
        self.assertEqual(self.make(100.0, repeat=300).status_code, 200)
        self.assertEqual(self.make(101.0, repeat=300).status_code, 200)
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        A._alerts_tick(t0)                                           # 100 선이 울려도 자리는 그대로
        self.assertEqual(self.make(102.0, repeat=300).status_code, 402)

    def test_rearm_resets_repeat_count(self):
        aid = self.make(100.0, repeat=300).get_json()["alert"]["id"]
        t0 = 1_700_000_000
        self.price["BTCUSDT"] = 100.5
        A._alerts_tick(t0)
        A._alerts_tick(t0 + 300)
        self.assertEqual(self.rec()["firedCount"], 2)
        self.c.post("/api/alerts/%s/rearm" % aid, json={"clientId": CLIENT})
        self.assertEqual(A._alerts_read()["alerts"][0]["firedCount"], 0)


class RepeatFrontendWiringTest(unittest.TestCase):
    """index.html 의 배선 — 반복 주기 칩·목록 배지·전송 필드가 실제로 들어 있는지 본다."""

    def setUp(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "index.html"), encoding="utf-8") as fp:
            self.html = fp.read()

    def test_chips_exist_with_three_choices(self):
        self.assertIn("function alRepeatChipsHtml()", self.html)
        self.assertIn("var AL_REPS = [0, 300, 600]", self.html)      # 1회만·5분·10분
        self.assertIn('data-act="rep:', self.html)
        self.assertIn("if (act.indexOf('rep:') === 0)", self.html)   # 칩을 누르면 AL.rep 이 바뀐다

    def test_repeat_choice_is_sent_with_both_registrations(self):
        # 선 알림(alAdd)과 조건 알림(alCondAdd) 모두 repeatSec 을 보낸다
        self.assertEqual(self.html.count("repeatSec: AL.rep || 0"), 2)
        self.assertIn("repeatSec: AL.rep || 0", self.html)

    def test_repeat_choice_is_remembered(self):
        self.assertIn("lsRaw('cc2:rep'", self.html)
        self.assertIn("AL.rep = alRepRead();", self.html)

    def test_list_shows_repeat_badge_and_count(self):
        self.assertIn("al-repb", self.html)                          # 1회 / 🔁 5분 반복 / 🔁 10분 반복
        self.assertIn("'🔁 ' + repBadge", self.html)

    def test_duplicate_with_other_period_is_explained(self):
        self.assertIn("b.repeatChanged", self.html)


class ReplayTruncationTest(unittest.TestCase):
    """300봉 상한에 되짚기가 잘렸을 때 — run 단위 truncated 표시·텔레그램 평문 한 줄·경계."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="replay-trunc-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        self.orig_cache = A.CACHE_DIR
        A.CACHE_DIR = os.path.join(self.tmp, "cache")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ("PRO-TEST-CODE",)
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        self.sent = []
        self.orig_send = A._tg_send
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.price = {"BTCUSDT": 99.0}
        self.orig_price = A._alert_price
        A._alert_price = lambda market: self.price.get(market)
        self.candles = []
        self.orig_candles = A._alert_candles
        # 실제 _alert_candles 처럼 count 를 300봉에서 자른다(잘림이 테스트에서도 일어나게).
        A._alert_candles = lambda market, tf, count: \
            [list(r) for r in self.candles][-max(3, min(int(count or 3), A.ALERTS_REPLAY_BARS_MAX)):]
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send = self.orig_send
        A._alert_price = self.orig_price
        A._alert_candles = self.orig_candles
        A.CACHE_DIR = self.orig_cache
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── 도우미 ──────────────────────────────────────────
    def make(self, tf="1m", price=100.0):
        body = {"clientId": CLIENT, "chatId": "555001", "market": "BTCUSDT", "tf": tf,
                "kind": "hline", "label": "잘림", "targetPrice": price, "direction": "above",
                "lang": "ko"}
        r = self.c.post("/api/alerts", json=body)
        self.assertEqual(r.status_code, 200)
        return r.get_json()["alert"]

    def bars(self, now, count, hit_ts=None, sec=60):
        """now 가 들어 있는 봉까지 count 개의 1분봉. hit_ts 봉만 고가 101 로 선을 넘긴다."""
        end = (int(now) // sec) * sec
        rows = []
        for i in range(count):
            ts = end - (count - 1 - i) * sec
            hi = 101.0 if (hit_ts is not None and ts == hit_ts) else 99.4
            rows.append([ts, 99.2, hi, 98.8, 99.3, 1])
        return rows

    def set_last_check(self, ts):
        A._alerts_update(lambda st: st["alerts"][0].update({"lastCheck": int(ts), "lastPx": 99.0}))

    def rec(self):
        return A._alerts_read()["alerts"][0]

    def runs(self):
        return A._alerts_read().get("replays") or {}

    # ── 경계 단위 테스트(순수 계산) ────────────────────
    def test_window_helper_marks_400_bar_gap_truncated(self):
        now = 1_700_000_000
        rows = self.bars(now, 300)                       # 300봉만 받았다
        win = A._alert_replay_window(rows, "1m", now - 400 * 60, 403)
        self.assertTrue(win["truncated"])
        self.assertEqual(win["uncheckedFrom"], now - 400 * 60)      # 미확인 시작
        self.assertEqual(win["checkedFrom"], rows[0][0])            # 실제로 본 첫 봉
        self.assertGreater(win["uncheckedBars"], 0)
        self.assertEqual(win["capBars"], A.ALERTS_REPLAY_BARS_MAX)

    def test_window_helper_299_bar_gap_is_not_truncated(self):
        now = 1_700_000_000
        rows = self.bars(now, 300)                       # 302봉 요청 → 300봉으로 잘려도 덮인다
        win = A._alert_replay_window(rows, "1m", now - 299 * 60, 302)
        self.assertFalse(win["truncated"])
        self.assertIsNone(win["uncheckedFrom"])
        self.assertEqual(win["uncheckedBars"], 0)

    def test_window_helper_without_bars_is_quiet(self):
        win = A._alert_replay_window([], "1m", 1_700_000_000, 10)
        self.assertFalse(win["truncated"])
        self.assertIsNone(win["checkedFrom"])
        self.assertEqual(win["window"], [])

    # ── 1분봉 400봉 갭 — 잘림 + 메시지 ──────────────────
    def test_400_bar_gap_sets_truncated_and_warns_in_message(self):
        self.make()
        now = int(time.time())
        last = (now // 60) * 60 - 400 * 60
        self.set_last_check(last)
        hit_ts = (now // 60) * 60 - 30 * 60              # 최근 300봉 안에서 선을 넘음
        self.candles = self.bars(now, 430, hit_ts=hit_ts)
        self.assertEqual(A._alerts_tick(now), 1)          # 되짚기로 잡아 보낸다
        a = self.rec()
        self.assertEqual(a["firedBy"], "replay")
        self.assertEqual(a["firedBar"], hit_ts)
        self.assertEqual(a["firedTruncated"], 1)
        self.assertEqual(a["firedUncheckedFrom"], last)
        self.assertEqual(a["firedBars"], A.ALERTS_REPLAY_BARS_MAX)
        txt = self.sent[-1][1]
        self.assertIn("최근 300봉만 확인했습니다", txt)
        boundary = A._alert_clock(a["firedCheckedFrom"], with_seconds=False)
        self.assertTrue(boundary)
        self.assertIn(boundary + " 이전 구간은 보지 못했습니다", txt)

    def test_400_bar_gap_is_visible_in_api_and_health(self):
        aid = self.make()["id"]
        now = int(time.time())
        last = (now // 60) * 60 - 400 * 60
        self.set_last_check(last)
        self.candles = self.bars(now, 430, hit_ts=(now // 60) * 60 - 30 * 60)
        A._alerts_tick(now)
        row = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()["alerts"][0]
        self.assertEqual(row["id"], aid)
        self.assertTrue(row["replay"])
        self.assertTrue(row["replayTruncated"])
        self.assertEqual(row["replayUncheckedFrom"], last)
        health = self.c.get("/api/alerts/health").get_json()
        self.assertEqual(health["replayBarsMax"], A.ALERTS_REPLAY_BARS_MAX)
        run = health["replays"][0]
        self.assertEqual(run["market"], "BTCUSDT")
        self.assertEqual(run["tf"], "1m")
        self.assertIs(run["truncated"], True)
        self.assertEqual(run["uncheckedFrom"], last)
        self.assertEqual(run["from"], last)
        self.assertEqual(run["bars"], A.ALERTS_REPLAY_BARS_MAX)
        self.assertGreater(run["needBars"], A.ALERTS_REPLAY_BARS_MAX)

    def test_blind_stretch_is_not_claimed_as_checked(self):
        # 선을 넘은 봉이 잘려 나간 100봉(못 본 구간)에만 있으면 알리지 않는다 —
        # 대신 '그 구간은 보지 못했다'를 run 에 남긴다.
        self.make()
        now = int(time.time())
        last = (now // 60) * 60 - 400 * 60
        self.set_last_check(last)
        self.candles = self.bars(now, 430, hit_ts=(now // 60) * 60 - 350 * 60)
        self.assertEqual(A._alerts_tick(now), 0)
        self.assertEqual(self.sent, [])
        self.assertFalse(self.rec().get("triggered"))
        run = self.runs()["BTCUSDT|1m"]
        self.assertIs(run["truncated"], True)
        self.assertEqual(run["uncheckedFrom"], last)

    # ── 299봉 갭 — 잘리지 않음 ─────────────────────────
    def test_299_bar_gap_is_not_truncated_and_message_is_plain(self):
        self.make()
        now = int(time.time())
        last = (now // 60) * 60 - 299 * 60
        self.set_last_check(last)
        self.candles = self.bars(now, 430, hit_ts=(now // 60) * 60 - 30 * 60)
        self.assertEqual(A._alerts_tick(now), 1)
        a = self.rec()
        self.assertEqual(a["firedBy"], "replay")
        self.assertEqual(a["firedTruncated"], 0)
        self.assertIsNone(a.get("firedUncheckedFrom"))
        txt = self.sent[-1][1]
        self.assertIn("잠든 사이", txt)                   # 되짚기는 했다
        self.assertNotIn("보지 못했습니다", txt)          # 잘리지 않았으니 경고는 없다
        self.assertNotIn("최근", txt)
        self.assertIs(self.runs()["BTCUSDT|1m"]["truncated"], False)

    def test_english_message_uses_promised_sentence(self):
        self.make()
        now = int(time.time())
        last = (now // 60) * 60 - 400 * 60
        self.set_last_check(last)
        self.candles = self.bars(now, 430, hit_ts=(now // 60) * 60 - 30 * 60)
        A._alerts_tick(now)
        a = self.rec()
        txt = A._alert_message(a, a.get("firedPx"), 100.0, True, "en")
        self.assertIn("checked the most recent 300 bars only", txt)
        self.assertIn("was examined", txt)
        ja = A._alert_message(a, a.get("firedPx"), 100.0, True, "ja")
        self.assertIn("直近300本のみ確認しました", ja)

    def test_old_run_records_are_pruned(self):
        now = int(time.time())
        A._alerts_update(lambda st: st.setdefault("replays", {}).update({
            "OLD|1m": {"at": now - A.ALERTS_REPLAY_KEEP - 60, "market": "OLD", "tf": "1m"},
            "NEW|1m": {"at": now - 60, "market": "NEW", "tf": "1m"},
        }))
        A._alerts_update(lambda st: A._alerts_gc(st, now))
        self.assertEqual(sorted(self.runs().keys()), ["NEW|1m"])


class ReplayTruncationFrontendTest(unittest.TestCase):
    """알림 목록에도 '봉 일부만 봤다'가 드러나는지(index.html 배선)."""

    def setUp(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "index.html"), encoding="utf-8") as fp:
            self.html = fp.read()

    def test_list_row_shows_truncated_badge(self):
        self.assertIn("a.replayTruncated", self.html)
        self.assertIn("a.replayBars", self.html)
        self.assertIn("봉만 확인", self.html)
