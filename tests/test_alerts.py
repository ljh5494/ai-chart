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
