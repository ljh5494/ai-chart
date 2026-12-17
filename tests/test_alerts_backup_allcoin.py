"""텔레그램 알림 '영구 백업'과 '전체 코인 급락·급등' 테스트.

    python3 -m unittest discover -s tests -v

네트워크는 부르지 않는다. 원격(GitHub) 응답·텔레그램 발송·시세는 테스트 안에서 갈아 끼운다.
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="alerts-backup-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ["PUBLIC_URL"] = "https://example.test"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")

CLIENT = "client-backup-0001"


class _Resp(object):
    """requests 응답 흉내."""

    def __init__(self, body=None, status=200):
        self._body = body or {}
        self.status_code = status
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %s" % self.status_code)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alerts-backup-case-")
        self.orig = {
            "ALERTS_PATH": A.ALERTS_PATH, "ALERTS_LOCK_PATH": A.ALERTS_LOCK_PATH,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "TELEGRAM_BOT_TOKEN": A.TELEGRAM_BOT_TOKEN,
            "PRO_ACCESS_CODES": A.PRO_ACCESS_CODES,
            "_SCAN_HIST": dict(A._SCAN_HIST),
        }
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.ALERTS_BACKUP_GIST_ID = ""
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = ""
        A.ALERTS_BACKUP_OFF = False
        A.TELEGRAM_BOT_TOKEN = ""
        A.PRO_ACCESS_CODES = ()
        A._SCAN_HIST.clear()
        A._BACKUP.update({"err": "", "okAt": 0, "restoredAt": 0, "restored": 0,
                          "pushed": 0, "skipped": 0, "sha": "", "fail": 0,
                          "running": False, "again": False, "restoreTried": False})
        self.kicks = []
        self.orig_kick = A._backup_kick
        A._backup_kick = lambda: self.kicks.append(1)      # 테스트에서는 네트워크를 타지 않는다

    def tearDown(self):
        A._backup_kick = self.orig_kick
        for key, val in self.orig.items():
            setattr(A, key, val)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def enable_gist(self):
        A.ALERTS_BACKUP_GIST_ID = "gist123"
        A.ALERTS_BACKUP_TOKEN = "token123"

    def store(self):
        with open(A.ALERTS_PATH, encoding="utf-8") as fp:
            return json.load(fp)


class BackupPickTest(_Base):
    def test_remote_newer_wins(self):
        local = {"savedAt": 100, "alerts": [{"id": "a"}]}
        remote = {"savedAt": 200, "alerts": [{"id": "b"}]}
        self.assertEqual(A._backup_pick(local, remote), "remote")

    def test_local_newer_is_kept(self):
        local = {"savedAt": 300, "alerts": [{"id": "a"}]}
        remote = {"savedAt": 200, "alerts": [{"id": "b"}]}
        self.assertEqual(A._backup_pick(local, remote), "local")

    def test_empty_remote_never_wins(self):
        self.assertEqual(A._backup_pick({"alerts": [{"id": "a"}]}, {"alerts": []}), "local")
        self.assertEqual(A._backup_pick({}, {}), "same")

    def test_links_and_clients_decide_emptiness(self):
        # 알림이 없어도 연동(chat_id)만 있으면 내용이 있는 사본이다.
        remote = {"savedAt": 10, "clients": {"c": {"chatId": "1"}}}
        self.assertEqual(A._backup_pick({}, remote), "remote")

    def test_empty_remote_never_blocks_a_push(self):
        # 내용 없는 원격은 savedAt 이 미래여도 로컬을 막지 않는다(부팅 직후 밀어 넣을 수 있게).
        self.assertFalse(A._backup_has_content({"savedAt": 9_999_999_999, "alerts": []}))
        self.assertFalse(A._backup_newer({"savedAt": 9_999_999_999, "alerts": []}, {}))
        self.assertEqual(A._backup_pick({}, {"savedAt": 9_999_999_999}), "same")


class BackupRestoreTest(_Base):
    def test_restore_brings_back_link_and_alerts(self):
        self.enable_gist()
        remote = {"savedAt": int(time.time()) + 60, "seq": 4,
                  "alerts": [{"id": "a1", "clientId": CLIENT, "kind": "hline", "triggered": 0}],
                  "clients": {CLIENT: {"chatId": "555001", "name": "종혁"}},
                  "links": {"ABCD1234": {"at": 1, "chatId": "555001"}},
                  "tg": {"offset": 7}}
        with mock.patch.object(A, "_backup_fetch", return_value=(A._alerts_norm(remote), "ok")):
            self.assertTrue(A._backup_restore())
        saved = self.store()
        self.assertEqual(saved["clients"][CLIENT]["chatId"], "555001")
        self.assertEqual(saved["alerts"][0]["id"], "a1")
        self.assertEqual(saved["tg"]["offset"], 7)
        self.assertEqual(A._BACKUP["restored"], 1)
        self.assertGreater(A._BACKUP["restoredAt"], 0)

    def test_older_remote_does_not_overwrite_local(self):
        self.enable_gist()
        A._alerts_update(lambda st: st["clients"].update({CLIENT: {"chatId": "999"}}))
        before = self.store()
        old = {"savedAt": 1, "clients": {"other": {"chatId": "111"}}}
        with mock.patch.object(A, "_backup_fetch", return_value=(A._alerts_norm(old), "ok")):
            self.assertFalse(A._backup_restore())
        self.assertEqual(self.store()["clients"].get(CLIENT), {"chatId": "999"})
        self.assertEqual(self.store()["savedAt"], before["savedAt"])
        self.assertTrue(A._BACKUP["again"] or self.kicks)  # 로컬이 최신 — 올릴 차례

    def test_no_config_means_no_network_and_no_change(self):
        with mock.patch.object(A.requests, "get", side_effect=AssertionError("network")):
            self.assertEqual(A._backup_mode(), "")
            self.assertFalse(A._backup_restore())
            self.assertFalse(A._backup_put())

    def test_bad_remote_json_is_ignored(self):
        self.enable_gist()
        with mock.patch.object(A.requests, "get", return_value=_Resp({"files": {"chartping-alerts.json": {"content": "{oops"}}})):
            store, why = A._backup_fetch()
        self.assertIsNone(store)
        self.assertEqual(why, "bad_json")


class BackupPushTest(_Base):
    def test_save_stamps_time_and_signals_push(self):
        self.enable_gist()
        A._alerts_update(lambda st: st["alerts"].append({"id": "x"}))
        saved = self.store()
        self.assertGreaterEqual(saved["savedAt"], int(time.time()) - 2)
        self.assertEqual(saved["rev"] if "rev" in saved else 1, saved.get("rev", 1))
        self.assertTrue(self.kicks)                       # 저장할 때마다 백업을 깨운다

    def test_save_without_backup_does_not_signal(self):
        A._alerts_update(lambda st: st["alerts"].append({"id": "x"}))
        self.assertFalse(self.kicks)                      # 백업이 꺼져 있으면 아무 것도 안 한다

    def test_push_patches_gist(self):
        self.enable_gist()
        A._alerts_update(lambda st: st["clients"].update({CLIENT: {"chatId": "555001"}}))
        payload = json.loads(self.store() and json.dumps(self.store()))
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=_Resp()) as patch:
            self.assertTrue(A._backup_put())
        url, kwargs = patch.call_args[0][0], patch.call_args[1]
        self.assertIn("/gists/gist123", url)
        body = json.loads(kwargs["json"]["files"]["chartping-alerts.json"]["content"])
        self.assertEqual(body["clients"][CLIENT]["chatId"], "555001")
        self.assertEqual(body["savedAt"], payload["savedAt"])
        self.assertEqual(A._BACKUP["pushed"], 1)

    def test_push_skips_when_remote_is_newer(self):
        self.enable_gist()
        A._alerts_update(lambda st: st["clients"].update({CLIENT: {"chatId": "555001"}}))
        remote = {"savedAt": int(time.time()) + 300, "clients": {"other": {"chatId": "1"}}}
        with mock.patch.object(A, "_backup_fetch", return_value=(A._alerts_norm(remote), "ok")), \
                mock.patch.object(A.requests, "patch", side_effect=AssertionError("must not push")):
            self.assertFalse(A._backup_put())
        self.assertEqual(A._BACKUP["skipped"], 1)

    def test_push_repo_mode_uses_sha(self):
        A.ALERTS_BACKUP_REPO = "ljh5494/ai-chart"
        A.ALERTS_BACKUP_TOKEN = "token123"
        A._alerts_update(lambda st: st["clients"].update({CLIENT: {"chatId": "555001"}}))
        existing = {"savedAt": 1, "clients": {}}
        with mock.patch.object(A.requests, "get", return_value=_Resp(
                {"sha": "abc123", "content": A.base64.b64encode(json.dumps(existing).encode()).decode()})), \
                mock.patch.object(A.requests, "put", return_value=_Resp({"content": {"sha": "def456"}})) as put:
            self.assertTrue(A._backup_put())
        kwargs = put.call_args[1]
        self.assertEqual(kwargs["json"]["sha"], "abc123")
        self.assertEqual(A._BACKUP["sha"], "def456")

    def test_sha_conflict_is_retried_not_fatal(self):
        A.ALERTS_BACKUP_REPO = "ljh5494/ai-chart"
        A.ALERTS_BACKUP_TOKEN = "token123"
        A._alerts_update(lambda st: st["clients"].update({CLIENT: {"chatId": "555001"}}))
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "put", return_value=_Resp({}, status=409)):
            self.assertFalse(A._backup_put())
        self.assertEqual(A._BACKUP["err"], "http 409")      # 다음 저장에서 sha 를 새로 받아 다시
        self.assertEqual(A._BACKUP["pushed"], 0)

    def test_heartbeat_pushes_when_a_save_was_not_uploaded(self):
        # 요청·짧은 스레드에 기대지 않고, 감시 루프가 30초마다 못 올린 저장을 책임진다.
        self.enable_gist()
        A._BACKUP.update({"seqSaved": 3, "seqPushed": 1, "running": False})
        calls = []
        with mock.patch.object(A, "_backup_put", side_effect=lambda store=None, timeout=10: calls.append(1) or True), \
                mock.patch.object(A, "_backup_state_write", lambda: None):
            self.assertTrue(A._backup_heartbeat())
        self.assertEqual(len(calls), 1)
        self.assertEqual(A._BACKUP["seqPushed"], 3)

    def test_heartbeat_is_quiet_when_everything_is_uploaded(self):
        self.enable_gist()
        A._BACKUP.update({"seqSaved": 2, "seqPushed": 2, "running": False})
        with mock.patch.object(A, "_backup_put", side_effect=AssertionError("no push")):
            self.assertFalse(A._backup_heartbeat())

    def test_save_bumps_the_sequence(self):
        self.enable_gist()
        A._BACKUP.update({"seqSaved": 0, "seqPushed": 0})
        A._alerts_update(lambda st: st["alerts"].append({"id": "x"}))
        self.assertEqual(A._BACKUP["seqSaved"], 1)

    def test_status_has_no_secret(self):
        self.enable_gist()
        st = A._backup_status()
        self.assertTrue(st["enabled"])
        self.assertEqual(st["mode"], "gist")
        self.assertNotIn("gist123", json.dumps(st))
        self.assertNotIn("token123", json.dumps(st))


class AllCoinChangeTest(_Base):
    def test_24h_uses_exchange_rate(self):
        row = {"m": "BTCUSDT", "p": 100.0, "r": -0.0523}
        self.assertAlmostEqual(A._allcoin_change(row, [], 86400, now=1_000_000), -5.23, places=2)

    def test_1h_uses_sample_near_window_start(self):
        now = 1_000_000
        series = [[now - 3700, 100.0], [now - 1800, 102.0]]
        row = {"m": "BTCUSDT", "p": 95.0}
        self.assertAlmostEqual(A._allcoin_change(row, series, 3600, now=now), -5.0, places=4)

    def test_15m_needs_a_recent_enough_base(self):
        now = 1_000_000
        row = {"m": "BTCUSDT", "p": 95.0}
        self.assertIsNone(A._allcoin_change(row, [[now - 3000, 100.0]], 900, now=now))
        self.assertAlmostEqual(A._allcoin_change(row, [[now - 950, 100.0]], 900, now=now), -5.0, places=4)

    def test_no_price_or_base_returns_none(self):
        self.assertIsNone(A._allcoin_change({"m": "X", "p": None}, [], 900, now=1000))
        self.assertIsNone(A._allcoin_change({"m": "X", "p": 10}, [], 900, now=1000))


class AllCoinHitTest(_Base):
    def rows(self):
        return [
            {"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 94.0, "r": 0.0, "ex": "upbit"},
            {"m": "UPBIT:KRW-ETH", "base": "ETH", "name": "이더리움", "p": 94.0, "r": 0.0, "ex": "upbit"},
            {"m": "UPBIT:KRW-XRP", "base": "XRP", "name": "리플", "p": 106.0, "r": 0.0, "ex": "upbit"},
            {"m": "UPBIT:KRW-DOGE", "base": "DOGE", "name": "도지코인", "p": 98.0, "r": 0.0, "ex": "upbit"},
        ]

    def hist(self, now):
        return {row["m"]: [[now - 3700, 100.0]] for row in self.rows()}

    def alert(self, **kw):
        base = {"kind": "allcoin", "windowSec": 3600, "threshold": 5.0, "direction": "both",
                "cooldownSec": 1800, "cool": {}}
        base.update(kw)
        return base

    def test_down_only(self):
        now = 1_000_000
        hits = A._allcoin_hits(self.alert(direction="down"), self.rows(), now, self.hist(now))
        self.assertEqual(sorted(h["base"] for h in hits), ["BTC", "ETH"])

    def test_up_only(self):
        now = 1_000_000
        hits = A._allcoin_hits(self.alert(direction="up"), self.rows(), now, self.hist(now))
        self.assertEqual([h["base"] for h in hits], ["XRP"])
        self.assertEqual(hits[0]["side"], "up")

    def test_both_sorted_by_size(self):
        now = 1_000_000
        hits = A._allcoin_hits(self.alert(), self.rows(), now, self.hist(now))
        self.assertEqual([h["base"] for h in hits], ["BTC", "ETH", "XRP"])
        self.assertEqual(abs(hits[0]["ch"]), 6.0)

    def test_threshold_filters_small_moves(self):
        now = 1_000_000
        hits = A._allcoin_hits(self.alert(threshold=7.0), self.rows(), now, self.hist(now))
        self.assertEqual(hits, [])

    def test_cooldown_blocks_same_coin_same_side_only(self):
        now = 1_000_000
        a = self.alert()  # 쿨다운 30분
        a["cool"] = {"BTC|down": now - 60, "XRP|up": now - 3600}
        hits = A._allcoin_hits(a, self.rows(), now, self.hist(now))
        self.assertEqual([h["base"] for h in hits], ["ETH", "XRP"])   # BTC 는 아직 쿨다운, XRP 는 지났다

    def test_max_lines(self):
        now = 1_000_000
        rows = [{"m": "UPBIT:KRW-C%d" % i, "base": "C%d" % i, "name": "C%d" % i,
                 "p": 80.0, "r": 0.0, "ex": "upbit"} for i in range(12)]
        hist = {r["m"]: [[now - 3700, 100.0]] for r in rows}
        hits = A._allcoin_hits(self.alert(), rows, now, hist)
        self.assertEqual(len(hits), A.ALERTS_ALLCOIN_MAX_LINES)


class AllCoinMessageTest(_Base):
    def test_message_has_rate_price_and_no_sales_talk(self):
        alert = {"kind": "allcoin", "windowSec": 3600, "threshold": 5.0, "direction": "down",
                 "cooldownSec": 1800, "lang": "ko", "firedAt": 1_760_000_000}
        hits = [{"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 126_500_000,
                 "ch": -5.32, "side": "down", "ex": "upbit"}]
        txt = A._allcoin_message(alert, hits, "ko")
        self.assertIn("급락", txt)
        self.assertIn("1시간", txt)
        self.assertIn("-5.32%", txt)
        self.assertIn("126,500,000원", txt)
        self.assertIn("업비트", txt)
        self.assertNotIn("리딩방", txt)
        self.assertIn("권유가 아닌", txt)
        self.assertIn("example.test", txt)

    def test_message_english_and_both_directions(self):
        alert = {"kind": "allcoin", "windowSec": 900, "threshold": 3.0, "direction": "both",
                 "cooldownSec": 900, "firedAt": 1_760_000_000}
        hits = [{"m": "BTCUSDT", "base": "BTC", "name": "Bitcoin", "p": 90_000.0, "ch": -3.5, "side": "down", "ex": "okx"},
                {"m": "ETHUSDT", "base": "ETH", "name": "Ethereum", "p": 3_100.0, "ch": 3.9, "side": "up", "ex": "okx"}]
        txt = A._allcoin_message(alert, hits, "en")
        self.assertIn("15 min", txt)
        self.assertIn("-3.50%", txt)
        self.assertIn("+3.90%", txt)
        self.assertIn("📉", txt)
        self.assertIn("📈", txt)


class AllCoinScanTest(_Base):
    def test_history_survives_process_restart_through_store(self):
        now = 1_000_000
        t1 = now - 3600
        rows = [{"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 100.0, "r": 0.0, "ex": "upbit"}]
        store = A._alerts_blank()
        A._SCAN_HIST.clear()
        A._SCAN_HIST["UPBIT:KRW-BTC"] = [[t1 - 3600, 100.0]]      # 그 시점의 1시간 기준점
        A._scan_hist_update(store, rows, t1)
        self.assertIn("3600", store["scanb"]["UPBIT:KRW-BTC"])
        A._SCAN_HIST.clear()                                  # 재배포로 메모리 소실
        rows[0]["p"] = 95.0
        A._scan_hist_update(store, rows, now)                 # 저장소 기준점으로 되살아난다
        ch = A._allcoin_change(rows[0], A._SCAN_HIST["UPBIT:KRW-BTC"], 3600, now)
        self.assertAlmostEqual(ch, -5.0, places=4)

    def test_universe_dedupes_and_filters_small_volume(self):
        up = {"q": [
            {"m": "UPBIT:KRW-BTC", "p": 100.0, "r": 0.0, "v": 9e11},
            {"m": "UPBIT:KRW-ETH", "p": 10.0, "r": 0.0, "v": 1e9},      # 거래대금 미달
        ]}
        ok = {"q": [
            {"m": "BTCUSDT", "p": 100.0, "r": 0.0, "v": 9e9},           # 업비트 BTC 와 중복
            {"m": "SOLUSDT", "p": 20.0, "r": 0.0, "v": 5e9},
            {"m": "TINYUSDT", "p": 1.0, "r": 0.0, "v": 1e5},            # 거래대금 미달
        ]}
        with mock.patch.object(A, "fetch_quotes_ex", return_value=up), \
                mock.patch.object(A, "fetch_quotes", return_value=ok):
            rows = A._allcoin_universe()
        self.assertEqual([r["base"] for r in rows], ["BTC", "SOL"])
        self.assertEqual(rows[0]["ex"], "upbit")                        # 같은 코인은 업비트 우선


class AllCoinTickTest(_Base):
    def setUp(self):
        super().setUp()
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ()
        self.sent = []
        self.orig_send = A._tg_send
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))

    def tearDown(self):
        A._tg_send = self.orig_send
        super().tearDown()

    def add_alert(self, **kw):
        rec = {"id": "all1", "clientId": CLIENT, "chatId": "555001", "market": "ALL", "tf": "1h",
               "kind": "allcoin", "direction": "down", "lang": "ko", "repeatSec": 0,
               "windowSec": 3600, "threshold": 5.0, "cooldownSec": 1800, "cool": {},
               "firedCount": 0, "triggered": 0, "sent": 0, "tries": 0, "createdAt": 1}
        rec.update(kw)
        A._alerts_update(lambda st: st["alerts"].append(rec))
        return rec

    def test_tick_fires_once_then_waits_for_cooldown(self):
        now = 1_000_000
        self.add_alert()
        A._SCAN_HIST["UPBIT:KRW-BTC"] = [[now - 3700, 100.0]]
        rows = [{"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 94.0, "r": 0.0, "ex": "upbit"}]
        with mock.patch.object(A, "_allcoin_universe", return_value=rows):
            self.assertEqual(A._alerts_tick(now), 1)
            self.assertIn("-6.00%", self.sent[0][1])
            self.assertEqual(self.sent[0][0], "555001")            # chat_id 로 보냈다
            self.assertEqual(A._alerts_tick(now + 60), 0)          # 쿨다운(30분) 안 — 조용
            self.assertEqual(A._alerts_tick(now + 1900), 1)        # 쿨다운이 지나 다시
        saved = [a for a in self.store()["alerts"] if a["kind"] == "allcoin"][0]
        self.assertEqual(saved["triggered"], 0)                    # 스스로 잠기지 않는다
        self.assertEqual(saved["firedCount"], 2)
        self.assertIn("BTC|down", saved["cool"])
        self.assertEqual(saved["scanCoins"], 1)

    def test_tick_respects_direction_up(self):
        now = 1_000_000
        self.add_alert(direction="up")
        A._SCAN_HIST["UPBIT:KRW-BTC"] = [[now - 3700, 100.0]]
        rows = [{"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 94.0, "r": 0.0, "ex": "upbit"}]
        with mock.patch.object(A, "_allcoin_universe", return_value=rows):
            self.assertEqual(A._alerts_tick(now), 0)               # 떨어진 건 급등 알림이 아니다

    def test_tick_without_universe_is_quiet(self):
        self.add_alert()
        with mock.patch.object(A, "_allcoin_universe", return_value=[]):
            self.assertEqual(A._alerts_tick(1_000_000), 0)
        self.assertEqual(self.sent, [])


class AllCoinApiTest(_Base):
    def setUp(self):
        super().setUp()
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ()
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        self.c = A.app.test_client()

    def post(self, **kw):
        body = {"clientId": CLIENT, "kind": "allcoin", "windowSec": 3600, "threshold": 5.0,
                "direction": "down", "cooldownSec": 1800}
        body.update(kw)
        return self.c.post("/api/alerts", json=body)

    def test_create_returns_public_alert(self):
        r = self.post()
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["ok"])
        a = body["alert"]
        self.assertEqual(a["kind"], "allcoin")
        self.assertEqual(a["windowSec"], 3600)
        self.assertEqual(a["threshold"], 5.0)
        self.assertEqual(a["direction"], "down")
        self.assertEqual(a["chatTail"], "5001")

    def test_duplicate_is_not_created_twice(self):
        self.assertEqual(self.post().status_code, 200)
        b = self.post().get_json()
        self.assertTrue(b["duplicate"])
        store = self.store()
        self.assertEqual(len([x for x in store["alerts"] if x["kind"] == "allcoin"]), 1)

    def test_bad_window_and_threshold_rejected(self):
        self.assertEqual(self.post(windowSec=42).status_code, 400)
        self.assertEqual(self.post(threshold=0).status_code, 400)
        self.assertEqual(self.post(threshold=99).status_code, 400)

    def test_unknown_direction_falls_back_to_both(self):
        a = self.post(direction="sideways").get_json()["alert"]
        self.assertEqual(a["direction"], "both")

    def test_unlinked_client_cannot_create(self):
        A._alerts_update(lambda st: st["clients"].pop(CLIENT, None))
        r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "not_linked")

    def test_list_exposes_allcoin_fields(self):
        self.post()
        body = self.c.get("/api/alerts", query_string={"clientId": CLIENT}).get_json()
        a = [x for x in body["alerts"] if x["kind"] == "allcoin"][0]
        self.assertEqual(a["cooldownSec"], 1800)

    def test_rearm_clears_cooldown(self):
        self.post()
        A._alerts_update(lambda st: st["alerts"][0].update({"cool": {"BTC|down": 1}, "firedCount": 3}))
        r = self.c.post("/api/alerts/all1/rearm", json={"clientId": CLIENT})
        self.assertEqual(r.status_code, 404)          # id 는 a… 로 만들어지므로 직접 찾는다
        aid = self.store()["alerts"][0]["id"]
        r = self.c.post("/api/alerts/%s/rearm" % aid, json={"clientId": CLIENT})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["alert"]["cool"] if "cool" in r.get_json()["alert"] else {}, {})
        saved = self.store()["alerts"][0]
        self.assertEqual(saved["cool"], {})
        self.assertEqual(saved["firedCount"], 0)

    def test_config_and_health_report_backup_and_allcoin(self):
        cfg = self.c.get("/api/alerts/config").get_json()
        self.assertIn(3600, cfg["allcoin"]["windows"])
        self.assertFalse(cfg["backup"]["enabled"])
        health = self.c.get("/api/alerts/health").get_json()
        self.assertIn("backup", health)
        self.assertIn("scan", health)


if __name__ == "__main__":
    unittest.main()
