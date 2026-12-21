"""🛠️ Gist 백업 낭비 제거 · 60초 최소 간격 · 403 백오프 · 대결 락 분리 회귀 테스트 (2026-12-22).

    python3 -m pytest tests/test_backup_quota_backoff.py -q

검사하는 것
  · 알림 30초 감시 틱(_alerts_tick)이 lastCheck·lastPx·lastValue·scanCoins·scanHits 와
    기준점 캐시(scanb)만 바꾼 저장은 Gist 백업(_backup_note_save → _backup_kick)을 깨우지 않는다.
    알림 생성·삭제·발송(울림)처럼 의미 있는 변경은 여전히 백업을 깨운다.
  · 최소 간격 상향 — ALERTS_BACKUP_MIN_GAP 60초, DUEL_PUSH_GAP 60초.
  · Gist 403(레이트리밋) → Retry-After / X-RateLimit-Reset / 기본 60초 백오프를 기록하고
    그동안 알림·대결 push 를 건너뛰며, 30초 감시 루프(_backup_heartbeat · _duel_heartbeat)가
    때가 되면 다시 올린다.
  · _duel_update 는 파일 저장 뒤 DUEL_LOCK·flock 을 놓고 Gist 로 올린다 —
    느린 Gist PATCH 동안에도 다른 저장이 잠금 없이 들어오고, 최신 스냅샷 직렬화는
    별도 백업 락(DUEL_SNAP_LOCK)으로 보호된다.
"""
import fcntl
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="backup-quota-test-")
os.environ.setdefault("DATA_DIR", _TMP)
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
A = importlib.import_module("app")

CLIENT = "client-bq-0001"


class _Resp(object):
    def __init__(self, body=None, status=200, headers=None):
        self._body = body or {}
        self.status_code = status
        self.headers = headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %s" % self.status_code)


class ConstantsTest(unittest.TestCase):
    def test_minimum_backup_gaps_are_60_seconds(self):
        self.assertEqual(A.ALERTS_BACKUP_MIN_GAP, 60)
        self.assertEqual(A.DUEL_PUSH_GAP, 60)
        self.assertEqual(A.GIST_403_BACKOFF, 60)

    def test_force_create_end_still_bypass_gap(self):
        # force=True 경로(방 만들기·시작·종료)는 그대로 — 기존 test_duel ForceBackupTest 가 지킨다.
        src = open(os.path.join(REPO, "app.py"), encoding="utf-8").read()
        self.assertIn("_duel_update(fn, force=True, quick=True)", src)
        self.assertIn("_duel_update(fn, force=True)", src)


class _AlertsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bq-alerts-case-")
        self.orig = {
            "ALERTS_PATH": A.ALERTS_PATH, "ALERTS_LOCK_PATH": A.ALERTS_LOCK_PATH,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "TELEGRAM_BOT_TOKEN": A.TELEGRAM_BOT_TOKEN,
            "PRO_ACCESS_CODES": A.PRO_ACCESS_CODES,
        }
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.ALERTS_BACKUP_GIST_ID = "gist-bq"
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = "tok-bq"
        A.ALERTS_BACKUP_OFF = False
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ("PRO-BQ",)
        A._BOT_INFO.update({"at": time.time(), "username": "bq_bot", "enabled": True, "why": ""})
        A._BACKUP.update({"mode": "gist", "started": True, "thread": None,
                          "running": False, "again": False, "restoreTried": True,
                          "seqSaved": 0, "seqPushed": 0, "lastAt": 0.0, "okAt": 0,
                          "err": "", "restoredAt": 0, "restored": 0, "pushed": 0,
                          "skipped": 0, "fail": 0, "sha": "", "http": 0})
        A._SCAN_HIST.clear()
        A._SCAN_STATE.update({"at": 0, "coins": 0, "err": ""})
        A._gist_backoff_clear()
        self.kicks = []
        self.orig_kick = A._backup_kick
        A._backup_kick = lambda: self.kicks.append(1)
        A._alerts_update(lambda st: A._alerts_bind_client(st, CLIENT, "555001", "종혁"))
        A._BACKUP.update({"seqSaved": 0, "seqPushed": 0})
        self.kicks[:] = []

    def tearDown(self):
        A._backup_kick = self.orig_kick
        A._gist_backoff_clear()
        for key, val in self.orig.items():
            setattr(A, key, val)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def store(self):
        with open(A.ALERTS_PATH, encoding="utf-8") as fp:
            return json.load(fp)

    def reset_kicks(self):
        self.kicks[:] = []
        A._BACKUP.update({"seqSaved": 0, "seqPushed": 0})


class AlertsTickBackupTest(_AlertsBase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.orig_send = A._tg_send
        self.orig_price = A._alert_price
        self.orig_candles = A._alert_candles
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.price = {"BTCUSDT": 99.0}
        A._alert_price = lambda market: self.price.get(market)
        A._alert_candles = lambda market, tf, count: []
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send = self.orig_send
        A._alert_price = self.orig_price
        A._alert_candles = self.orig_candles
        super().tearDown()

    def make(self, price=100.0, direction="above"):
        return self.c.post("/api/alerts", json={
            "clientId": CLIENT, "chatId": "555001", "market": "BTCUSDT", "tf": "15m",
            "kind": "hline", "label": "테스트", "targetPrice": price, "direction": direction,
            "drawId": "d1"})

    def test_plain_tick_updates_check_fields_without_waking_gist_backup(self):
        r = self.make(100.0, "above")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.kicks, "알림 생성은 의미 있는 변경 — 백업을 깨운다")
        self.reset_kicks()
        t0 = int(time.time())
        self.price["BTCUSDT"] = 99.0
        self.assertEqual(A._alerts_tick(t0), 0)
        self.assertEqual(A._alerts_tick(t0 + 30), 0)
        self.assertEqual(self.kicks, [], "30초 틱의 단순 확인값 갱신으로 Gist 백업을 깨우면 안 된다")
        self.assertEqual(A._BACKUP["seqSaved"], 0)
        a = self.store()["alerts"][0]
        self.assertEqual(a["lastCheck"], t0 + 30)         # 파일 저장(확인 시각)은 그대로 한다
        self.assertEqual(a["lastPx"], 99.0)

    def test_tick_that_fires_still_wakes_gist_backup(self):
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        self.reset_kicks()
        t0 = int(time.time())
        self.price["BTCUSDT"] = 99.0
        A._alerts_tick(t0)
        self.assertEqual(self.kicks, [])
        self.price["BTCUSDT"] = 100.5
        self.assertEqual(A._alerts_tick(t0 + 30), 1)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.kicks, "알림이 울림(발송 상태 변경) — 백업을 깨운다")
        self.assertGreaterEqual(A._BACKUP["seqSaved"], 1)

    def test_delete_still_wakes_gist_backup(self):
        rid = self.make(100.0, "above").get_json()["alert"]["id"]
        self.reset_kicks()
        r = self.c.delete("/api/alerts/%s?clientId=%s" % (rid, CLIENT))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.kicks, "알림 삭제 — 백업을 깨운다")

    def test_allcoin_tick_check_only_and_scanb_do_not_wake_backup(self):
        now = int(time.time())
        A._alerts_update(lambda st: st["alerts"].append({
            "id": "ac1", "clientId": CLIENT, "chatId": "555001", "kind": "allcoin",
            "market": "ALL", "tf": "1h", "direction": "both", "lang": "ko",
            "windowSec": 3600, "threshold": 5.0, "cooldownSec": 1800,
            "triggered": 0, "sent": 1, "firedCount": 0, "createdAt": now,
            "lastCheck": 0, "cool": {}}))
        self.reset_kicks()
        # 1시간 창 기준점이 잡히도록 지난 표본을 하나 심어 둔다(scanb 가 실제로 쓰이고 바뀌는지 보려고)
        A._SCAN_HIST["BTCUSDT"] = [[now - 3605, 95.0]]
        universe = [{"m": "BTCUSDT", "base": "BTC", "name": "비트코인", "p": 100.0, "r": 0.0, "ex": "okx"},
                    {"m": "ETHUSDT", "base": "ETH", "name": "이더리움", "p": 50.0, "r": 0.0, "ex": "okx"}]
        with mock.patch.object(A, "_allcoin_universe", lambda now=None: list(universe)), \
                mock.patch.object(A, "_allcoin_hits", lambda a, rows, now=None, hist=None: []):
            self.assertEqual(A._alerts_tick(now), 0)
            universe[0]["p"] = 101.0
            self.assertEqual(A._alerts_tick(now + 60), 0)
            self.assertEqual(A._alerts_tick(now + 120), 0)
        self.assertEqual(self.kicks, [], "전체 코인 틱의 확인값·scanb 기준점 갱신은 백업 대상이 아니다")
        saved = self.store()
        self.assertIn("scanb", saved)                      # 기준점 캐시는 파일에 남는다
        self.assertEqual(saved["alerts"][0]["lastCheck"], now + 120)

    def test_tick_flag_ignores_only_scanb_and_check_fields(self):
        self.assertEqual(self.make(100.0, "above").status_code, 200)
        self.reset_kicks()

        def trivial(store):
            a = store["alerts"][0]
            a["lastCheck"] = int(time.time())
            a["lastPx"] = 99.5
            a["lastValue"] = 12.34
            a["scanCoins"] = 240
            a["scanHits"] = 0
            store["scanb"] = {"BTCUSDT": {"3600": [1, 2.0]}}

        A._alerts_update(trivial, tick=True)
        self.assertEqual(self.kicks, [], "틱 확인값·scanb 만 바뀌면 백업을 깨우지 않는다")

        def meaningful(store):
            store["alerts"][0]["triggered"] = 1

        A._alerts_update(meaningful, tick=True)
        self.assertTrue(self.kicks, "발송 상태 변경은 틱 안에서도 의미 있는 변경 — 백업을 깨운다")

    def test_allcoin_tick_that_hits_wakes_backup(self):
        now = int(time.time())
        A._alerts_update(lambda st: st["alerts"].append({
            "id": "ac1", "clientId": CLIENT, "chatId": "555001", "kind": "allcoin",
            "market": "ALL", "tf": "1h", "direction": "both", "lang": "ko",
            "windowSec": 3600, "threshold": 5.0, "cooldownSec": 1800,
            "triggered": 0, "sent": 1, "firedCount": 0, "createdAt": now,
            "lastCheck": 0, "cool": {}}))
        self.reset_kicks()
        universe = [{"m": "BTCUSDT", "base": "BTC", "name": "비트코인", "p": 94.0, "r": 0.0, "ex": "okx"}]
        hits = [{"key": "okx|BTCUSDT|down", "m": "BTCUSDT", "base": "BTC", "name": "비트코인",
                 "p": 94.0, "ch": -6.0, "side": "down", "ex": "okx"}]
        with mock.patch.object(A, "_allcoin_universe", lambda now=None: list(universe)), \
                mock.patch.object(A, "_allcoin_hits", lambda a, rows, now=None, hist=None: list(hits)):
            self.assertEqual(A._alerts_tick(now), 1)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.kicks)


class AlertsBackupGapBackoffTest(_AlertsBase):
    def test_heartbeat_respects_60s_minimum_gap(self):
        A._BACKUP.update({"seqSaved": 5, "seqPushed": 0, "running": False, "lastAt": time.time()})
        calls = []
        with mock.patch.object(A, "_backup_put",
                               side_effect=lambda store=None, timeout=10: calls.append(1) or True), \
                mock.patch.object(A, "_backup_state_write", lambda: None):
            self.assertFalse(A._backup_heartbeat())
            self.assertEqual(calls, [], "마지막 push 뒤 60초 안에는 다시 올리지 않는다")
            A._BACKUP["lastAt"] = time.time() - 61
            self.assertTrue(A._backup_heartbeat())
        self.assertEqual(len(calls), 1)
        self.assertEqual(A._BACKUP["seqPushed"], 5)

    def test_put_on_403_with_ratelimit_reset_skips_until_reset(self):
        reset = int(time.time()) + 300
        res = _Resp({}, status=403, headers={"X-RateLimit-Remaining": "0",
                                             "X-RateLimit-Reset": str(reset)})
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=res) as patch:
            self.assertFalse(A._backup_put())
        self.assertEqual(patch.call_count, 1)
        self.assertEqual(A._BACKUP["err"], "http 403")
        self.assertEqual(A._BACKUP["http"], 403)
        rem = A._gist_backoff_remaining()
        self.assertGreater(rem, 290)
        self.assertLessEqual(rem, 302)
        # 백오프 중에는 GET·PATCH 모두 하지 않는다
        with mock.patch.object(A, "_backup_fetch", side_effect=AssertionError("no fetch")), \
                mock.patch.object(A.requests, "patch", side_effect=AssertionError("no patch")):
            self.assertFalse(A._backup_put())
            self.assertFalse(A._backup_heartbeat())

    def test_put_on_403_with_retry_after_uses_header_seconds(self):
        res = _Resp({}, status=403, headers={"Retry-After": "45"})
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=res):
            self.assertFalse(A._backup_put())
        rem = A._gist_backoff_remaining()
        self.assertGreater(rem, 40)
        self.assertLessEqual(rem, 46)

    def test_put_on_403_without_headers_uses_default_safety_backoff(self):
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=_Resp({}, status=403)):
            self.assertFalse(A._backup_put())
        rem = A._gist_backoff_remaining()
        self.assertGreater(rem, 55)
        self.assertLessEqual(rem, 61)

    def test_put_on_429_is_treated_as_rate_limit_backoff(self):
        res = _Resp({}, status=429, headers={"Retry-After": "30"})
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=res):
            self.assertFalse(A._backup_put())
        self.assertEqual(A._BACKUP["err"], "http 429")
        self.assertGreater(A._gist_backoff_remaining(), 25)

    def test_after_backoff_expires_push_succeeds_and_clears_error(self):
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=_Resp({}, status=403)):
            self.assertFalse(A._backup_put())
        A._gist_backoff_clear()
        self.assertEqual(A._gist_backoff_remaining(), 0)
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch", return_value=_Resp({"id": "gist-bq"})) as patch:
            self.assertTrue(A._backup_put())
        self.assertEqual(patch.call_count, 1)
        self.assertEqual(A._BACKUP["err"], "")
        self.assertEqual(A._BACKUP["http"], 200)

    def test_backup_status_exposes_backoff_seconds_without_secrets(self):
        A._gist_backoff_note(_Resp({}, status=403, headers={"Retry-After": "90"}))
        st = A._backup_status()
        self.assertGreater(st["backoffSec"], 85)
        self.assertLessEqual(st["backoffSec"], 91)
        self.assertNotIn("gist-bq", json.dumps(st))
        self.assertNotIn("tok-bq", json.dumps(st))

    def test_backoff_is_shared_through_file_between_workers(self):
        # 다른 워커가 메모리엔 모르지만 파일(gist_backoff.json)에 적어 둔 백오프도 따른다.
        with open(A._gist_backoff_path(), "w", encoding="utf-8") as fp:
            json.dump({"until": time.time() + 120}, fp)
        self.assertGreater(A._gist_backoff_remaining(), 110)
        A._gist_backoff_clear()
        self.assertEqual(A._gist_backoff_remaining(), 0)


class DuelBackupLockBackoffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bq-duel-case-")
        self.orig = {
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "DUEL_CREATE_WAIT": A.DUEL_CREATE_WAIT,
        }
        A.DUEL_PATH = os.path.join(self.tmp, "duels.json")
        A.DUEL_LOCK_PATH = os.path.join(self.tmp, "duels.lock")
        A.ALERTS_BACKUP_GIST_ID = "gist-bq"
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = "tok-bq"
        A.ALERTS_BACKUP_OFF = False
        A._DUEL_HITS.clear()
        A._gist_backoff_clear()
        A._DUEL_BK.update({"restored": True, "pushed": 0, "okAt": 0, "err": "", "http": 0,
                           "kicked": 0, "busySkip": 0, "backoffSkip": 0, "saved": 0,
                           "seqSaved": 0, "seqPushed": 0, "running": False,
                           "pushing": False, "again": False, "lastAt": 0.0})
        self.orig_snap = A.requests.patch
        A._duel_write_file(A._duel_blank())           # 빈 저장소로 시작
        A._DUEL_BK.update({"seqSaved": 0, "seqPushed": 0, "pushed": 0})

    def tearDown(self):
        for _ in range(100):
            if not A._DUEL_BK.get("pushing"):
                break
            time.sleep(0.02)
        A._DUEL_BK.update({"pushing": False, "again": False, "lastAt": 0.0})
        A._gist_backoff_clear()
        for key, val in self.orig.items():
            setattr(A, key, val)
        A._DUEL_HITS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_room(self, rid):
        def fn(store):
            store.setdefault("rooms", {})[rid] = {
                "id": rid, "title": rid, "mode": "solo", "durationMin": 60,
                "status": "waiting", "createdAt": int(time.time() * 1000), "endAt": 0,
                "participants": {}}
            return rid
        return fn

    def test_duel_update_releases_save_lock_before_slow_gist_push(self):
        started = threading.Event()
        release = threading.Event()
        bodies = []

        def slow_patch(url, headers=None, timeout=None, json=None):
            if not bodies:
                bodies.append(json)
                started.set()
                release.wait(5.0)
            else:
                bodies.append(json)
            return _Resp({"id": "gist-bq"})

        errors = []

        def first():
            try:
                A._duel_update(self._add_room("ROOMAA"), force=True)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        with mock.patch.object(A.requests, "patch", slow_patch):
            th = threading.Thread(target=first, daemon=True)
            th.start()
            self.assertTrue(started.wait(2.0), "첫 push 가 시작돼야 한다")

            # 1) 느린 Gist PATCH 가 도는 중인데도 다른 저장이 저장 락 없이 바로 들어온다
            t0 = time.time()
            A._duel_update(self._add_room("ROOMBB"))
            dt = time.time() - t0
            self.assertLess(dt, 0.5, "Gist push 를 기다리느라 저장이 막히면 안 된다 (%.2fs)" % dt)
            self.assertIn("ROOMBB", A._duel_read()["rooms"])

            # 2) flock 도 풀려 있다(워커 간 파일 잠금)
            fd = open(A.DUEL_LOCK_PATH, "a+")
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
            finally:
                fd.close()

            release.set()
            th.join(5.0)
            for _ in range(100):
                if not A._DUEL_BK.get("pushing"):
                    break
                time.sleep(0.02)
        self.assertEqual(errors, [])
        self.assertIn("ROOMAA", json.loads(bodies[0]["files"][A.DUEL_GIST_FILE]["content"])["rooms"])
        # ROOMBB 는 아직 Gist 에 못 올라간 저장 — 30초 감시 루프가 때가 되면 올린다
        self.assertGreater(A._DUEL_BK.get("seqSaved"), A._DUEL_BK.get("seqPushed"))
        A._DUEL_BK["lastAt"] = time.time() - 61
        with mock.patch.object(A.requests, "patch", slow_patch):
            self.assertTrue(A._duel_heartbeat())
        pushed = json.loads(bodies[-1]["files"][A.DUEL_GIST_FILE]["content"])["rooms"]
        self.assertIn("ROOMAA", pushed)
        self.assertIn("ROOMBB", pushed)
        self.assertEqual(A._DUEL_BK.get("seqPushed"), A._DUEL_BK.get("seqSaved"))

    def test_duel_push_serializes_latest_snapshot_under_backup_lock(self):
        done = threading.Event()
        result = {"ok": None}
        st = A._duel_blank()
        self._add_room("SNAPA")(st)
        A._duel_write_file(st)
        A.DUEL_SNAP_LOCK.acquire()
        try:
            def run():
                result["ok"] = A._duel_push(timeout=2)
                done.set()
            th = threading.Thread(target=run, daemon=True)
            th.start()
            time.sleep(0.2)
            self.assertFalse(done.is_set(), "최신 스냅샷 직렬화는 별도 백업 락(DUEL_SNAP_LOCK)을 잡는다")
        finally:
            A.DUEL_SNAP_LOCK.release()
        with mock.patch.object(A.requests, "patch", return_value=_Resp({"id": "gist-bq"})):
            self.assertTrue(done.wait(2.0), "백업 락이 풀리면 push 가 이어서 끝난다")
        self.assertTrue(result["ok"])

    def test_duel_403_sets_backoff_skips_pushes_and_heartbeat_retries_after(self):
        calls = []
        res_403 = _Resp({}, status=403, headers={"Retry-After": "90"})

        def failing_patch(url, headers=None, timeout=None, json=None):
            calls.append(json)
            return res_403

        with mock.patch.object(A.requests, "patch", failing_patch):
            A._duel_update(self._add_room("ROOM403A"), force=True)
        self.assertEqual(len(calls), 1, "403 은 같은 자리에서 재시도하지 않는다")
        self.assertEqual(A._DUEL_BK.get("err"), "http 403")
        self.assertEqual(A._DUEL_BK.get("http"), 403)
        rem = A._gist_backoff_remaining()
        self.assertGreater(rem, 85)
        self.assertLessEqual(rem, 91)

        # 백오프 중에는 force 저장도, 감시 루프도 push 를 건드리지 않는다
        with mock.patch.object(A.requests, "patch", side_effect=AssertionError("no patch during backoff")):
            A._duel_update(self._add_room("ROOM403B"), force=True, quick=True)
            self.assertFalse(A._duel_heartbeat())
        self.assertGreaterEqual(A._DUEL_BK.get("backoffSkip"), 1)
        self.assertGreater(A._DUEL_BK.get("seqSaved"), A._DUEL_BK.get("seqPushed"))

        # 백오프가 풀리면 30초 감시 루프(_duel_heartbeat)가 최신 스냅샷을 다시 올린다
        A._gist_backoff_clear()
        A._DUEL_BK["lastAt"] = time.time() - 61
        ok_bodies = []

        def passing_patch(url, headers=None, timeout=None, json=None):
            ok_bodies.append(json)
            return _Resp({"id": "gist-bq"})

        with mock.patch.object(A.requests, "patch", passing_patch):
            self.assertTrue(A._duel_heartbeat())
        self.assertEqual(len(ok_bodies), 1)
        rooms = json.loads(ok_bodies[0]["files"][A.DUEL_GIST_FILE]["content"])["rooms"]
        self.assertIn("ROOM403A", rooms)
        self.assertIn("ROOM403B", rooms)
        self.assertEqual(A._DUEL_BK.get("err"), "")
        self.assertEqual(A._DUEL_BK.get("http"), 0)

    def test_heartbeat_respects_60s_gap_without_backoff(self):
        st = A._duel_blank()
        self._add_room("ROOMGAP")(st)
        A._duel_write_file(st)
        A._DUEL_BK["lastAt"] = time.time()
        with mock.patch.object(A.requests, "patch", side_effect=AssertionError("no patch in gap")):
            self.assertFalse(A._duel_heartbeat())
        A._DUEL_BK["lastAt"] = time.time() - 61
        with mock.patch.object(A.requests, "patch", return_value=_Resp({"id": "gist-bq"})) as patch:
            self.assertTrue(A._duel_heartbeat())
        self.assertEqual(patch.call_count, 1)

    def test_backoff_is_shared_between_alerts_and_duel_pushes(self):
        with mock.patch.object(A, "_backup_fetch", return_value=(None, "not_found")), \
                mock.patch.object(A.requests, "patch",
                                  return_value=_Resp({}, status=403, headers={"Retry-After": "70"})):
            self.assertFalse(A._backup_put())
        self.assertGreater(A._gist_backoff_remaining(), 60)
        st = A._duel_blank()
        self._add_room("ROOMSH")(st)
        A._duel_write_file(st)
        with mock.patch.object(A.requests, "patch", side_effect=AssertionError("shared backoff")):
            self.assertFalse(A._duel_kick(force=True))
        self.assertGreaterEqual(A._DUEL_BK.get("backoffSkip"), 1)

    def test_duel_status_reports_backoff_seconds(self):
        A._gist_backoff_note(_Resp({}, status=403, headers={"Retry-After": "40"}))
        c = A.app.test_client()
        j = c.get("/api/duel").get_json()
        self.assertTrue(j["ok"])
        self.assertGreater(j["backup"]["backoffSec"], 35)
        self.assertLessEqual(j["backup"]["backoffSec"], 41)


if __name__ == "__main__":
    unittest.main()
