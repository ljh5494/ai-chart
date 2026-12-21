"""👥 친구·단체 대결(무가입 초대 링크 방) 테스트.

    python3 -m pytest tests/test_duel.py -q

검사하는 것
  · 방 만들기 — 6자리 코드·초대 링크·기간(30분~7일)·종료 시각 계산·제목·팀 이름 기본값.
  · 기간 검증 — 29분·10,081분·숫자가 아닌 값은 400.
  · 개인전 순위 — 수익률 내림차순, 수익률은 서버가 자산에서 다시 계산.
  · 단체전 — 팀 평균 수익률·팀 총자산·팀 내부 순위·우승 팀.
  · 종료 고정 — 끝난 방은 마지막 정산 1회만 반영하고 그 뒤로는 숫자가 바뀌지 않는다.
  · 정원(30명)·없는 방·이름 길이·곡선(상위 3명 + 나).
  · Gist 백업 — `chartping-duels.json` 한 파일만 PATCH 하고 알림 파일은 건드리지 않는다.
  · 화면 — 세 번째 탭·?duel= 자동 진입·방 만들기/입장·순위표·결과 카드·5개 언어 문구.

서버 테스트는 Flask test client 로, 화면 검사는 index.html 의 글자를 그대로 본다(서버 없이).
"""
import importlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="duel-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
sys.path.insert(0, os.path.dirname(HERE))
A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()

MIN30 = 30
WEEK = 10080


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="duel-case-")
        self.orig = {
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "DUEL_MAX_ROOMS": A.DUEL_MAX_ROOMS,
            "DUEL_MAX_PARTICIPANTS": A.DUEL_MAX_PARTICIPANTS,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "ALERTS_PATH": A.ALERTS_PATH,
        }
        A.DUEL_PATH = os.path.join(self.tmp, "duels.json")
        A.DUEL_LOCK_PATH = os.path.join(self.tmp, "duels.lock")
        A.ALERTS_BACKUP_GIST_ID = ""
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = ""
        A.ALERTS_BACKUP_OFF = True
        A._DUEL_HITS.clear()
        A._DUEL_BK.update({"restored": True, "pushed": 0, "okAt": 0, "err": "", "running": False})
        self.rl = mock.patch.object(A, "_duel_rate_ok", lambda *a, **k: True)
        self.rl.start()
        self.c = A.app.test_client()

    def tearDown(self):
        self.rl.stop()
        for k, v in self.orig.items():
            setattr(A, k, v)
        A._DUEL_HITS.clear()

    # ── 도우미 ──
    def make(self, **kw):
        """방 만들기 — name=None 이면 만든 사람을 참가자로 넣지 않는다(순위 계산을 단순하게)."""
        body = {"mode": "solo", "durationMin": 60, "name": "종혁", "pid": "pid-host"}
        body.update(kw)
        if body.get("name") is None:
            body.pop("name", None)
            body.pop("pid", None)
        r = self.c.post("/api/duel/create", json=body)
        self.assertEqual(r.status_code, 200, r.data[:200])
        return r.get_json()["room"]

    def sync(self, rid, pid, **kw):
        body = {"pid": pid}
        body.update(kw)
        return self.c.post("/api/duel/%s/sync" % rid, json=body)

    def board(self, rid, pid=""):
        r = self.c.get("/api/duel/%s?pid=%s" % (rid, pid))
        self.assertEqual(r.status_code, 200)
        return r.get_json()["room"]

    def store(self):
        return A._duel_read()


class CreateTest(_Base):
    def test_room_shape(self):
        before = int(time.time() * 1000)
        room = self.make(mode="team", durationMin=60, title="주말 대결", teamA="레드", teamB="블루")
        rid = room["id"]
        self.assertRegex(rid, r"^[A-Z0-9]{6}$")
        self.assertEqual(room["invite"], "https://aichartping.com/?duel=" + rid)
        self.assertEqual(room["mode"], "team")
        self.assertEqual(room["title"], "주말 대결")
        self.assertEqual(room["teamA"], "레드")
        self.assertEqual(room["teamB"], "블루")
        self.assertEqual(room["durationMin"], 60)
        # 2026-12-21 대기실(waiting) — 시간은 방장이 [게임 시작]을 누를 때 흐르기 시작한다.
        self.assertEqual(room["status"], "waiting")
        self.assertTrue(room["waiting"])
        self.assertFalse(room["ended"])
        self.assertEqual(room["startAt"], 0)
        self.assertEqual(room["endAt"], 0)
        self.assertGreaterEqual(room["createdAt"], before)
        self.assertFalse(room["canStart"])
        self.assertEqual(room["count"], 1)                    # 만든 사람이 바로 참가자
        self.assertEqual(room["board"][0]["name"], "종혁")
        self.assertTrue(room["board"][0]["host"])            # 만든 사람 = 방장
        self.assertFalse(room["board"][0]["ready"])
        self.assertEqual(room["limit"], 30)

    def test_defaults_without_name_and_title(self):
        r = self.c.post("/api/duel/create", json={"durationMin": MIN30})
        self.assertEqual(r.status_code, 200)
        room = r.get_json()["room"]
        self.assertEqual(room["mode"], "solo")
        self.assertEqual(room["title"], "차트핑 대결방")
        self.assertEqual(room["teamA"], "레드팀")
        self.assertEqual(room["teamB"], "블루팀")
        self.assertEqual(room["count"], 0)                     # 닉네임을 안 보내면 참가자 없음
        self.assertEqual(r.get_json()["pid"], "")

    def test_duration_bounds(self):
        self.assertEqual(self.make(durationMin=MIN30)["durationMin"], MIN30)
        self.assertEqual(self.make(durationMin=WEEK)["durationMin"], WEEK)
        self.assertEqual(self.make(durationMin=WEEK)["durationMin"], 7 * 24 * 60)
        for bad in (29, 0, -5, WEEK + 1, 99999):
            r = self.c.post("/api/duel/create", json={"durationMin": bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.get_json()["error"], "bad_duration")
        for junk in ("abc", None, [1, 2]):
            r = self.c.post("/api/duel/create", json={"durationMin": junk})
            self.assertEqual(r.status_code, 400, junk)

    def test_codes_are_unique(self):
        ids = set()
        for _ in range(12):
            ids.add(self.make()["id"])
        self.assertEqual(len(ids), 12)

    def test_room_limit(self):
        A.DUEL_MAX_ROOMS = 3
        for _ in range(3):
            self.make()
        r = self.c.post("/api/duel/create", json={"durationMin": 60})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.get_json()["error"], "room_limit")

    def test_rate_limit_wired(self):
        """만들기는 IP 기준으로 제한한다(테스트에서는 잠깐 풀어 두었을 뿐 함수는 살아 있다)."""
        self.rl.stop()
        try:
            allowed = [A._duel_rate_ok("c:test-ip", limit=3, window=3600) for _ in range(3)]
            self.assertEqual(allowed, [True, True, True])
            self.assertFalse(A._duel_rate_ok("c:test-ip", limit=3, window=3600))
        finally:
            A._DUEL_HITS.clear()
            self.rl.start()


class SyncTest(_Base):
    def test_join_and_return_pct_computed_by_server(self):
        room = self.make()
        rid = room["id"]
        r = self.sync(rid, "pid-b", name="소민", equity=1100, returnPct=999)
        self.assertEqual(r.status_code, 200)
        rows = {x["id"]: x for x in r.get_json()["room"]["board"]}
        self.assertEqual(rows["pid-b"]["equity"], 1100.0)
        self.assertEqual(rows["pid-b"]["returnPct"], 10.0)     # 클라이언트 숫자를 믿지 않고 다시 계산

    def test_same_pid_updates_name_not_duplicates(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1010)
        self.sync(rid, "pid-b", name="소민2", equity=1020)
        view = self.board(rid)
        self.assertEqual(view["count"], 2)
        names = [x["name"] for x in view["board"]]
        self.assertIn("소민2", names)

    def test_name_trimmed_to_16(self):
        rid = self.make()["id"]
        long_name = "가" * 40
        r = self.sync(rid, "pid-b", name=long_name)
        row = [x for x in r.get_json()["room"]["board"] if x["id"] == "pid-b"][0]
        self.assertEqual(len(row["name"]), 16)

    def test_empty_name_gets_fallback(self):
        rid = self.make()["id"]
        r = self.sync(rid, "pid-b", name="   ")
        row = [x for x in r.get_json()["room"]["board"] if x["id"] == "pid-b"][0]
        self.assertTrue(row["name"])

    def test_room_full(self):
        A.DUEL_MAX_PARTICIPANTS = 3
        rid = self.make()["id"]                  # 1명
        self.sync(rid, "pid-2", name="둘")
        self.sync(rid, "pid-3", name="셋")
        r = self.sync(rid, "pid-4", name="넷")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "room_full")
        self.assertEqual(self.board(rid)["count"], 3)

    def test_unknown_room(self):
        self.assertEqual(self.c.get("/api/duel/ZZZZZZ").status_code, 404)
        self.assertEqual(self.sync("ZZZZZZ", "pid-x", name="a").status_code, 404)
        self.assertEqual(self.c.get("/api/duel/!!").status_code, 400)
        self.assertEqual(self.c.get("/api/duel/").status_code, 404)

    def test_lowercase_room_id_works(self):
        rid = self.make()["id"]
        r = self.c.get("/api/duel/%s" % rid.lower())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["room"]["id"], rid)

    def test_history_points(self):
        rid = self.make()["id"]
        for eq in (1000, 1010, 1020):
            self.sync(rid, "pid-b", name="소민", equity=eq)
        room = self.store()["rooms"][rid]
        hist = room["participants"]["pid-b"]["history"]
        self.assertGreaterEqual(len(hist), 1)
        self.assertEqual(hist[-1][1], 1020.0)


class SoloRankingTest(_Base):
    def test_order_by_return_desc(self):
        rid = self.make()["id"]                     # 종혁 1000 (0%)
        self.sync(rid, "pid-b", name="소민", equity=1250)     # +25%
        self.sync(rid, "pid-c", name="민수", equity=900)      # -10%
        self.sync(rid, "pid-d", name="지우", equity=1000)     # 0%
        view = self.board(rid)
        self.assertEqual([x["rank"] for x in view["board"]], [1, 2, 3, 4])
        self.assertEqual([x["name"] for x in view["board"]], ["소민", "종혁", "지우", "민수"])
        self.assertEqual([x["returnPct"] for x in view["board"]], [25.0, 0.0, 0.0, -10.0])
        self.assertIsNone(view["teams"])
        self.assertFalse(view["ended"])
        self.assertIsNone(view["winner"])

    def test_solo_has_no_team_ranks(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1100)
        for row in self.board(rid)["board"]:
            self.assertEqual(row["trank"], 0)
            self.assertIsNone(row["team"])

    def test_curves_include_top3_and_me(self):
        rid = self.make()["id"]
        for i, eq in enumerate((1200, 1150, 1100, 1050)):
            for step in (eq - 20, eq):
                self.sync(rid, "pid-%d" % i, name="p%d" % i, equity=step)
        view = self.board(rid, pid="pid-3")
        curves = view["curves"]
        self.assertEqual(len(curves), 4)            # 상위 3명 + 나(pid-3)
        for pid, pts in curves.items():
            for row in pts:
                self.assertEqual(len(row), 2)
                self.assertLessEqual(abs(row[1]), 100.0)   # 퍼센트로 내려온다


class TeamRankingTest(_Base):
    def test_team_average_total_and_lead(self):
        room = self.make(mode="team", teamA="레드", teamB="블루", name=None)
        rid = room["id"]
        self.sync(rid, "pid-a1", name="A1", team="A", equity=1100)   # +10
        self.sync(rid, "pid-a2", name="A2", team="A", equity=960)    # -4  → 평균 +3
        self.sync(rid, "pid-b1", name="B1", team="B", equity=1070)   # +7
        self.sync(rid, "pid-b2", name="B2", team="B", equity=1060)   # +6  → 평균 +6.5
        view = self.board(rid)
        T = view["teams"]
        self.assertEqual(T["A"]["name"], "레드")
        self.assertEqual(T["A"]["count"], 2)
        self.assertAlmostEqual(T["A"]["avg"], 3.0, places=2)
        self.assertAlmostEqual(T["A"]["total"], 2060.0, places=2)
        self.assertAlmostEqual(T["B"]["avg"], 6.5, places=2)
        self.assertAlmostEqual(T["B"]["total"], 2130.0, places=2)
        self.assertEqual(T["lead"], "B")
        # 팀 내부 순위
        ranks = {x["id"]: x["trank"] for x in view["board"]}
        self.assertEqual(ranks["pid-a1"], 1)
        self.assertEqual(ranks["pid-a2"], 2)
        self.assertEqual(ranks["pid-b1"], 1)
        self.assertEqual(ranks["pid-b2"], 2)
        # 전체 순위는 여전히 수익률 순
        self.assertEqual(view["board"][0]["id"], "pid-a1")

    def test_team_participant_needs_team(self):
        room = self.make(mode="team")
        rid = room["id"]
        r = self.sync(rid, "pid-x", name="팀없음")
        row = [x for x in r.get_json()["room"]["board"] if x["id"] == "pid-x"][0]
        self.assertEqual(row["team"], "A")          # 값이 없으면 A팀

    def test_winner_is_team_when_ended(self):
        room = self.make(mode="team", durationMin=MIN30, name=None)
        rid = room["id"]
        self.sync(rid, "pid-b1", name="B1", team="B", equity=1300)
        self.sync(rid, "pid-a1", name="A1", team="A", equity=1010)
        store = self.store()
        store["rooms"][rid]["endAt"] = int(time.time() * 1000) - 1000
        A._duel_write(store)
        view = self.board(rid)
        self.assertTrue(view["ended"])
        self.assertEqual(view["winner"]["kind"], "team")
        self.assertEqual(view["winner"]["team"], "B")
        self.assertAlmostEqual(view["winner"]["avg"], 30.0, places=2)   # B팀 한 명 +30%


class HostEndTest(_Base):
    def test_host_can_end_room_early(self):
        room = self.make(mode="team", durationMin=60, pid="pid-host")
        rid = room["id"]
        self.sync(rid, "pid-b", name="소민", team="B", equity=1100)
        r = self.c.post("/api/duel/%s/end" % rid, json={"pid": "pid-host"})
        self.assertEqual(r.status_code, 200, r.data[:200])
        view = r.get_json()["room"]
        self.assertTrue(view["ended"])
        self.assertEqual(view["endedBy"], "host")
        self.assertEqual(view["winner"]["kind"], "team")

    def test_only_host_can_end(self):
        room = self.make(durationMin=60, pid="pid-host")
        rid = room["id"]
        self.sync(rid, "pid-b", name="소민", equity=1100)
        r = self.c.post("/api/duel/%s/end" % rid, json={"pid": "pid-b"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json()["error"], "not_host")
        self.assertFalse(self.board(rid)["ended"])

    def test_participant_stop_freezes_numbers(self):
        """참가자가 '내 매매 종료'를 보내면 그 뒤 숫자는 더 이상 바뀌지 않는다."""
        rid = self.make(durationMin=60, name=None)["id"]
        self.sync(rid, "pid-b", name="소민", equity=1100)
        r = self.sync(rid, "pid-b", name="소민", equity=1100, final=True, stop=True)
        self.assertEqual(r.status_code, 200)
        r2 = self.sync(rid, "pid-b", name="소민", equity=1500)
        rows = {x["id"]: x for x in r2.get_json()["room"]["board"]}
        self.assertEqual(rows["pid-b"]["equity"], 1100.0)
        self.assertFalse(r2.get_json()["room"]["ended"])

    def test_creator_recorded(self):
        room = self.make(pid="pid-host")
        self.assertEqual(self.board(room["id"])["creator"], "pid-host")
        room2 = self.make(name=None)
        self.assertEqual(self.board(room2["id"])["creator"], "")


class EndLockTest(_Base):
    def _end_room(self, rid, offline=1000):
        store = self.store()
        store["rooms"][rid]["endAt"] = int(time.time() * 1000) - offline
        A._duel_write(store)

    def test_after_end_numbers_are_frozen(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1050)
        self._end_room(rid)
        r = self.sync(rid, "pid-b", name="소민", equity=2000)
        self.assertEqual(r.status_code, 200)
        rows = {x["id"]: x for x in r.get_json()["room"]["board"]}
        self.assertEqual(rows["pid-b"]["equity"], 1050.0)      # 끝난 방은 그대로 고정

    def test_final_settlement_allowed_once(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1050)
        self._end_room(rid)
        r = self.sync(rid, "pid-b", name="소민", equity=1090, final=True)
        rows = {x["id"]: x for x in r.get_json()["room"]["board"]}
        self.assertEqual(rows["pid-b"]["equity"], 1090.0)      # 마지막 정산 1회는 반영
        r2 = self.sync(rid, "pid-b", name="소민", equity=5000, final=True)
        rows2 = {x["id"]: x for x in r2.get_json()["room"]["board"]}
        self.assertEqual(rows2["pid-b"]["equity"], 1090.0)     # 그 뒤로는 고정

    def test_final_after_grace_still_recorded_once(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1050)
        self._end_room(rid, offline=30 * 60000)               # 허용 시간(10분)보다 훨씬 뒤
        r = self.sync(rid, "pid-b", name="소민", equity=1111, final=True)
        rows = {x["id"]: x for x in r.get_json()["room"]["board"]}
        self.assertEqual(rows["pid-b"]["equity"], 1111.0)

    def test_ended_solo_winner(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민", equity=1250)
        self._end_room(rid)
        view = self.board(rid)
        self.assertEqual(view["winner"]["kind"], "solo")
        self.assertEqual(view["winner"]["name"], "소민")
        self.assertEqual(view["winner"]["returnPct"], 25.0)


class HousekeepingTest(_Base):
    def test_old_rooms_are_dropped(self):
        rid = self.make()["id"]
        store = self.store()
        store["rooms"][rid]["endAt"] = int(time.time() * 1000) - 8 * 86400 * 1000
        A._duel_write(store)
        self.make()                                  # 다음 저장 때 정리된다
        self.assertNotIn(rid, self.store()["rooms"])

    def test_recent_ended_room_kept(self):
        rid = self.make()["id"]
        store = self.store()
        store["rooms"][rid]["endAt"] = int(time.time() * 1000) - 3600 * 1000
        A._duel_write(store)
        self.make()
        self.assertIn(rid, self.store()["rooms"])

    def test_status_endpoint(self):
        self.make()
        j = self.c.get("/api/duel").get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["live"], 1)
        self.assertEqual(j["limit"], 100)
        self.assertIn("backup", j)
        self.assertNotIn("rooms", [k for k in j if isinstance(j[k], dict) and "id" in j[k]])


class _Resp(object):
    def __init__(self, body=None, status=200):
        self._body = body or {}
        self.status_code = status
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %s" % self.status_code)


class BackupTest(_Base):
    def setUp(self):
        super().setUp()
        A.ALERTS_BACKUP_GIST_ID = "gist-123"
        A.ALERTS_BACKUP_TOKEN = "tok"
        A.ALERTS_BACKUP_OFF = False
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        # 저장할 때마다 도는 백그라운드 업로드는 끄고, 올리기 자체만 직접 검사한다.
        self.kick = mock.patch.object(A, "_duel_kick", lambda *a, **k: False)
        self.kick.start()

    def tearDown(self):
        self.kick.stop()
        super().tearDown()

    def test_push_touches_only_duel_file(self):
        room = self.make()
        calls = []

        def fake_patch(url, headers=None, timeout=None, json=None):
            calls.append((url, json))
            return _Resp({"id": "gist-123"})

        with mock.patch.object(A.requests, "patch", fake_patch):
            self.assertTrue(A._duel_push())
        self.assertEqual(len(calls), 1)
        url, body = calls[0]
        self.assertIn("gist-123", url)
        self.assertEqual(list(body["files"].keys()), [A.DUEL_GIST_FILE])
        self.assertEqual(A.DUEL_GIST_FILE, "chartping-duels.json")
        self.assertNotIn("chartping-alerts.json", json.dumps(body))
        payload = json.loads(body["files"][A.DUEL_GIST_FILE]["content"])
        self.assertIn(room["id"], payload["rooms"])

    def test_fetch_reads_duel_file_among_others(self):
        """Gist 안에 알림 파일·대결 파일이 같이 있어도 대결 파일만 읽는다."""
        duel_body = json.dumps({"seq": 3, "rooms": {"ABC123": {"id": "ABC123", "endAt": 1}}})
        gist = {"files": {
            "chartping-alerts.json": {"content": json.dumps({"seq": 9, "alerts": [{"x": 1}]})},
            A.DUEL_GIST_FILE: {"content": duel_body},
        }}
        with mock.patch.object(A.requests, "get", lambda *a, **k: _Resp(gist)):
            store, why = A._duel_fetch_remote()
        self.assertEqual(why, "ok")
        self.assertIn("ABC123", store["rooms"])
        self.assertNotIn("alerts", store)

    def test_alerts_backup_still_reads_its_own_file(self):
        """알림 백업 쪽도 자기 파일만 본다(대결 파일이 섞여도 안전)."""
        gist = {"files": {
            "chartping-alerts.json": {"content": json.dumps({"seq": 4, "alerts": [{"id": "a1"}]})},
            A.DUEL_GIST_FILE: {"content": json.dumps({"rooms": {"ZZZ999": {"id": "ZZZ999"}}})},
        }}
        with mock.patch.object(A.requests, "get", lambda *a, **k: _Resp(gist)):
            store, why = A._backup_fetch()
        self.assertEqual(why, "ok")
        self.assertEqual([a["id"] for a in store["alerts"]], ["a1"])

    def test_restore_when_local_empty(self):
        remote = {"seq": 2, "rooms": {"QQQ111": {"id": "QQQ111", "endAt": int(time.time() * 1000) + 60000,
                                                "participants": {}}}}
        with mock.patch.object(A.requests, "get",
                               lambda *a, **k: _Resp({"files": {A.DUEL_GIST_FILE: {"content": json.dumps(remote)}}})):
            with mock.patch.object(A.requests, "patch", lambda *a, **k: _Resp({})):
                A._DUEL_BK["restored"] = False
                self.assertTrue(A._duel_restore())
        self.assertIn("QQQ111", A._duel_read()["rooms"])

    def test_backup_silent_without_token(self):
        A.ALERTS_BACKUP_TOKEN = ""
        self.assertFalse(A._duel_backup_on())
        self.assertFalse(A._duel_push())
        self.assertEqual(A._duel_fetch_remote()[0], None)

    def test_409_is_retried_once(self):
        """워커 둘이 같은 Gist 를 동시에 고쳐 409 가 오면 한 번 더 보낸다(2026-12-18 라이브)."""
        self.make()
        codes = []

        def fake_patch(url, headers=None, timeout=None, json=None):
            codes.append(1)
            status = 409 if len(codes) == 1 else 200
            return _Resp({"id": "gist-123"}, status=status)

        with mock.patch.object(A.requests, "patch", fake_patch):
            self.assertTrue(A._duel_push())
        self.assertEqual(len(codes), 2)
        self.assertEqual(A._DUEL_BK.get("http"), 0)            # 성공하면 지난 오류 코드는 지운다
        self.assertEqual(A._DUEL_BK.get("err"), "")

    def test_409_twice_is_reported(self):
        self.make()
        codes = []

        def fake_patch(url, headers=None, timeout=None, json=None):
            codes.append(1)
            return _Resp({}, status=409)

        with mock.patch.object(A.requests, "patch", fake_patch):
            self.assertFalse(A._duel_push())
        self.assertEqual(len(codes), 2)
        self.assertEqual(A._DUEL_BK.get("http"), 409)


class ForceBackupTest(_Base):
    """방 만들기·끝내기 저장은 20초 간격을 건너뛰고 바로 Gist 에 올린다.

    2026-12-18: 직전 올리기와 20초 안에 겹치면 새 방·방 종료가 Gist 에 안 올라가
    재배포 뒤 방이 사라졌다. 그 두 저장만 force 로 즉시 올린다.
    """

    def setUp(self):
        super().setUp()
        A.ALERTS_BACKUP_GIST_ID = "gist-123"
        A.ALERTS_BACKUP_TOKEN = "tok"
        A.ALERTS_BACKUP_OFF = False
        A._DUEL_BK.update({"pushing": False, "lastAt": 0.0, "busySkip": 0, "err": ""})
        self.patched = []

    def tearDown(self):
        A._DUEL_BK.update({"pushing": False, "lastAt": 0.0})
        super().tearDown()

    def _patched(self):
        def fake_patch(url, headers=None, timeout=None, json=None):
            self.patched.append(json)
            return _Resp({"id": "gist-123"})
        return mock.patch.object(A.requests, "patch", fake_patch)

    def pushed_rooms(self):
        self.assertEqual(len(self.patched), 1, "Gist 에 한 번 올라가야 한다")
        body = json.loads(self.patched[0]["files"][A.DUEL_GIST_FILE]["content"])
        self.assertEqual(list(self.patched[0]["files"].keys()), [A.DUEL_GIST_FILE])
        return body["rooms"]

    def test_create_pushes_right_away_even_after_a_push(self):
        A._DUEL_BK["lastAt"] = time.time()          # 방금 올렸다 — 보통은 20초 쉰다
        with self._patched():
            self.assertFalse(A._duel_kick())        # 강제가 아니면 이 자리에서 건너뛴다
        self.assertEqual(self.patched, [])
        A._DUEL_BK["lastAt"] = time.time()
        with self._patched():
            room = self.make()
        self.assertIn(room["id"], self.pushed_rooms())

    def test_end_pushes_right_away_even_after_a_push(self):
        with self._patched():
            room = self.make()
        self.patched[:] = []
        A._DUEL_BK["lastAt"] = time.time()
        with self._patched():
            r = self.c.post("/api/duel/%s/end" % room["id"], json={"pid": "pid-host"})
        self.assertEqual(r.status_code, 200, r.data[:200])
        rooms = self.pushed_rooms()
        self.assertEqual(rooms[room["id"]]["endedBy"], "host")
        self.assertTrue(rooms[room["id"]]["endedAt"])

    def test_sync_keeps_the_20_second_gap(self):
        """잦은 수익률 동기화는 그대로 20초 간격 — Gist 를 두드리지 않는다."""
        with self._patched():
            room = self.make()
        self.patched[:] = []
        A._DUEL_BK["lastAt"] = time.time()
        with self._patched():
            self.sync(room["id"], "pid-host", equity=1050)
        self.assertEqual(self.patched, [])

    def test_force_waits_for_a_running_push(self):
        """다른 올리기가 도는 중이면 잠깐 기다렸다 이어서 올린다(그냥 건너뛰지 않는다)."""
        A._DUEL_BK.update({"pushing": True, "lastAt": time.time()})

        def release():
            time.sleep(0.3)
            A._DUEL_BK["pushing"] = False

        th = threading.Thread(target=release)
        th.start()
        with self._patched():
            self.assertTrue(A._duel_kick(force=True))
        th.join()
        self.assertEqual(len(self.patched), 1)

    def test_running_push_is_skipped_without_force(self):
        A._DUEL_BK.update({"pushing": True, "lastAt": 0.0})
        with self._patched():
            self.assertFalse(A._duel_kick())
        self.assertEqual(self.patched, [])


class HostFlagTest(_Base):
    """방을 만든 사람에게는 처음부터 방장이라고 알려 준다.

    2026-12-18 스크린샷: 방장에게도 `🏁 내 매매 종료`가 떴다 — 만들기 응답이
    `_duel_view(room)` 으로 pid 없이 나가 화면이 방장을 가릴 수 없었다.
    """

    def test_create_response_says_host(self):
        r = self.c.post("/api/duel/create", json={"mode": "solo", "durationMin": 60,
                                                 "name": "종혁", "pid": "pid-host"})
        self.assertEqual(r.status_code, 200, r.data[:200])
        j = r.get_json()
        self.assertTrue(j["isHost"])
        self.assertTrue(j["room"]["isHost"])
        self.assertEqual(j["room"]["creator"], "pid-host")

    def test_other_people_are_not_host(self):
        room = self.make()
        self.assertTrue(self.board(room["id"], pid="pid-host")["isHost"])
        self.assertFalse(self.board(room["id"], pid="pid-other")["isHost"])
        self.assertFalse(self.board(room["id"])["isHost"])        # pid 없이 보면 방장이 아니다

    def test_created_without_a_nickname_has_no_host(self):
        room = self.make(name=None)
        self.assertFalse(self.board(room["id"], pid="pid-host")["isHost"])

    def test_sync_and_end_keep_the_host_flag(self):
        room = self.make()
        self.assertTrue(self.sync(room["id"], "pid-host").get_json()["room"]["isHost"])
        j = self.c.post("/api/duel/%s/end" % room["id"], json={"pid": "pid-host"}).get_json()
        self.assertTrue(j["room"]["isHost"])


# ── 화면(index.html) ────────────────────────────────────────
def duel_module():
    """친구 대결 JS 모듈 본문 — 5개 언어 검사 범위."""
    i = HTML.index('// ── 👥 친구·단체 대결 (세 번째 모드)')
    j = HTML.index('// ── 🔥 10분 100배 서바이벌 (두 번째 모드)')
    return HTML[i:j]


class UiTest(unittest.TestCase):
    def test_third_tab_exists(self):
        self.assertIn('<button data-btmode="duel">👥', HTML)
        self.assertIn('<button data-btmode="ai"', HTML)
        self.assertIn('<button data-btmode="surv"', HTML)

    def test_pending_invite_room_is_not_overwritten(self):
        """초대 링크로 연 방은 다른 방 동기화에 덮이지 않는다(엉뚱한 방에 참가하는 사고 방지)."""
        mod = duel_module()
        self.assertIn('pendingRoom', mod)
        self.assertNotIn('DU.pending =', mod)
        self.assertIn('var room = DU.pendingRoom || duRoomNow();', mod)   # 참가 카드·참가 요청 둘 다
        self.assertEqual(mod.count('var room = DU.pendingRoom || duRoomNow();'), 2)

    def test_url_entry(self):
        self.assertIn('function duFromUrl()', HTML)
        self.assertIn("/[?&]duel=([A-Za-z0-9]{4,12})/", HTML)
        self.assertIn('duFromUrl(); } catch (e) {}', HTML)          # 부팅에서 부른다
        self.assertIn("'https://aichartping.com/?duel='", HTML)

    def test_create_form_pieces(self):
        for token in ('data-dumode="solo"', 'data-dumode="team"', 'id="duTeamA"', 'id="duTeamB"',
                      '<button data-dudur="', 'id="duAmt"', 'id="duUnit"',
                      'id="duApply"', 'id="duName"', 'id="duTitle"', 'id="duCreate"',
                      'id="duCode"', 'id="duJoinCode"'):
            self.assertIn(token, HTML, token)
        # 빠른 기간 버튼 — 30분 · 1시간 · 6시간 · 24시간 · 3일 · 7일
        self.assertIn("DUEL_DURS = [30, 60, 360, 1440, 4320, 10080]", HTML)

    def test_time_bounds_helpers(self):
        self.assertIn("Math.max(30, Math.min(10080", HTML)          # 30분~7일로 잘라 낸다

    def test_records_board(self):
        """🏆 기록판 — 세 모드가 끝나면 cc2:battle_records 에 쌓이고 다시 카드로 볼 수 있다."""
        self.assertIn("var REC_KEY = 'cc2:battle_records'", HTML)
        mod = duel_module()
        self.assertIn('btRecAdd({ id: \'duel-\' + BT.roomId', HTML)
        self.assertIn("btRecAdd({ id: 'ai-' + BT.start", HTML)
        self.assertIn("btRecAdd({ id: 'sv-' + SV.start", HTML)
        self.assertIn('function btRecCard(r)', HTML)          # 기록에서 결과 카드를 다시 그린다
        self.assertIn("data-btrec=", HTML)
        self.assertIn("'#btRecAll'", HTML)
        # 2026-12-21 대표님: "기록판도 필요없어" — 게임 화면에서 🏆 기록판 섹션 제거(저장·카드 함수는 남김)
        self.assertEqual(HTML.count('h += btRecordsHTML();'), 0)
        self.assertIn('function btRecordsHTML()', HTML)

    def test_early_end_buttons(self):
        """🏁 대결 종료 — AI 대결과 친구 대결 모두, 두 번 눌러 확인."""
        self.assertIn("id=\"btEnd\"", HTML)
        self.assertIn('function btEndTap()', HTML)
        self.assertIn("BT.endAsk = true", HTML)
        self.assertIn('function btFinish(', HTML)
        self.assertIn("id=\"duEnd\"", HTML)
        self.assertIn('function duEndTap()', HTML)
        self.assertIn("'/api/duel/' + encodeURIComponent(BT.roomId) + '/end'", HTML)
        self.assertIn('function duStopMine()', HTML)
        self.assertIn("btRecAdd({ id: 'duel-' + BT.roomId + '-' + BT.pid", HTML)   # 내 매매 종료도 기록에
        self.assertIn('function btRecDel(', HTML)
        self.assertIn("if (document.body.dataset.sheet === 'sheet-battle') btRender();   // 방장이 끝낸", HTML)
        # '내 매매 종료' 상태도 새로고침 뒤 되살아난다(결과 화면 유지)
        self.assertIn("(o.on || (BT.mode === 'duel' && o.done))", HTML)
        # 방장만 방 전체를 끝낼 수 있고, 참가자는 내 매매만
        self.assertIn('room.creator', HTML)

    def test_host_flag_is_read_from_the_server(self):
        """서버가 준 room.isHost 를 먼저 믿고, 없으면 creator 로 가린다(2026-12-18 방장 오표시)."""
        self.assertIn('function duAmHost(room)', HTML)
        self.assertIn('if (room.isHost === true) return true;', HTML)
        self.assertEqual(HTML.count('var host = duAmHost(room);'), 2)   # 종료 카드·종료 버튼 둘 다
        self.assertNotIn("var host = String(room.creator", HTML)

    def test_notfound_invite_banner(self):
        """?duel=없는코드 — 로비 위에 왜 안 들어가지지가 남아 있어야 한다(토스트는 금방 사라진다)."""
        self.assertIn('function duNotFoundHTML()', HTML)
        self.assertIn('duNotFoundHTML() +', HTML)                   # 어느 화면이든 맨 위에 붙인다
        self.assertIn('body.innerHTML = duNotFoundHTML() + duSheetHTML();', HTML)
        self.assertIn('DU.notFoundCode = code;', HTML)               # 못 찾았을 때 코드를 남기고
        self.assertIn("DU.notFoundCode = '';", HTML)                 # 찾았거나 방에 들어가면 지운다
        self.assertIn("notFoundCode: ''", HTML)
        self.assertIn('class="du-warn"', HTML)
        self.assertIn('.du-warn{', HTML)
        for word in ('방이 만료되었거나', 'expired', '期限切れ', '已過期', 'caducado'):
            self.assertIn(word, HTML)

    def test_share_button_uses_web_share_api(self):
        """📤 바로 공유 — 폰은 공유 시트, PC 처럼 없으면 문구+링크 복사로 넘어간다."""
        mod = duel_module()
        self.assertIn('id="duShare"', mod)
        self.assertIn('navigator.share({ title: title, text: text, url: url })', mod)
        self.assertIn("duShareInvite()", HTML)
        self.assertIn("'#duShare'", HTML)
        self.assertIn('AbortError', mod)                 # 사용자가 취소하면 조용히
        # 폴백은 문구(링크 포함)를 복사한다
        self.assertIn('btCopy(text)', mod)
        # 초대 문구에 기간·모드·링크가 들어간다
        self.assertIn("duDurText(room.durationMin || 60) + ' · ' + kind", mod)
        self.assertIn("' 👉 ' + duInvite(BT.roomId)", mod)

    def test_share_strings_in_five_languages(self):
        for line in ("t('바로 공유', 'Share now', 'すぐ共有', '立即分享', 'Compartir')",
                     "t('차트핑 친구 대결방에 초대합니다!', 'Join my ChartPing friend duel!', 'ChartPing 友達対決に招待します！', '邀請你加入 ChartPing 好友對決！', '¡Te invito a mi duelo de ChartPing!')"):
            self.assertIn(line, HTML, line[:30])

    def test_join_and_room_screen_pieces(self):
        for token in ('id="duJoinGo"', 'id="duJoinName"', 'data-duteam="A"', 'data-duteam="B"',
                      'id="duCopy"', 'id="duBoardWrap"', 'id="duTeamsWrap"', 'id="duMyRank"',
                      '#duShareImg', '#duShareTxt', 'function duCardCanvas()'):
            self.assertIn(token, HTML, token)

    def test_tp_sl_card_in_friend_duel(self):
        """친구 대결에서도 🎯 예약 청산(익절·손절) 카드와 분할 매도 버튼이 그대로 보인다."""
        mod = duel_module()
        self.assertIn('btOrderCardHTML()', mod)          # 예약 청산 카드
        self.assertIn("t('🎯 예약 청산 (익절 · 손절)'", HTML)
        self.assertIn("'%</button>';", HTML)          # 25/50/75/100% 버튼
        self.assertIn("btFillAt(", HTML)                  # 분할 매도 계산
        self.assertIn("btReplayPlan(", HTML)              # 자는 동안 분봉 복기

    def test_engine_is_shared_with_ai_battle(self):
        """매매 엔진 재사용 — 주문 카드·포지션·예약 청산을 그대로 쓴다."""
        mod = duel_module()
        self.assertIn('btOrderPanelHTML(true)', mod)
        self.assertIn('btPosHTML()', mod)
        self.assertIn('btOrderCardHTML()', mod)
        self.assertIn('btFillsHTML(BT.closed)', mod)
        self.assertIn('function btOrderPanelHTML(duel)', HTML)
        self.assertIn('btOrderPanelHTML(false)', HTML)              # 3일 AI 대결도 같은 카드
        # 종료 시각·동기화 주소
        self.assertIn("if (BT.mode === 'duel') return Number(BT.endAt) || 0;", HTML)
        self.assertIn("'/api/duel/' + encodeURIComponent(BT.roomId) + '/sync'", HTML)

    def test_end_and_sync_hooked_into_tick(self):
        self.assertIn('if (BT.mode === \'duel\') duFinish(true);', HTML)
        self.assertIn('duSync(false);', HTML)
        self.assertIn('duPoll();', HTML)

    def test_modes_switch_saves_before_load(self):
        self.assertIn('function btSwitchMode(mode)', HTML)
        self.assertIn('function btKey()', HTML)
        self.assertIn("return DUEL_KEY + (BT.roomId || '-');", HTML)

    def test_five_language_strings(self):
        """모듈 안의 t() 호출은 모두 5개 언어를 채운다."""
        mod = duel_module()
        bad = []
        for m in re.finditer(r"\bt\(", mod):
            i = m.end()
            depth = 1
            args, cur = [], ''
            while i < len(mod) and depth:
                ch = mod[i]
                if ch in '\'"':
                    q = ch
                    i += 1
                    while i < len(mod) and mod[i] != q:
                        if mod[i] == '\\':
                            i += 1
                        cur += mod[i]
                        i += 1
                    i += 1
                    continue
                if ch in '([{':
                    depth += 1
                elif ch in ')]}':
                    depth -= 1
                    if depth == 0:
                        break
                elif ch == ',' and depth == 1:
                    args.append(cur.strip())
                    cur = ''
                    i += 1
                    continue
                cur += ch
                i += 1
            args.append(cur.strip())
            if len(args) != 5 or not all(a for a in args):
                bad.append(args[:6])
        self.assertEqual(bad[:3], [], '5개 언어가 빠진 t() 호출: %s' % bad[:3])

    def test_key_labels_in_all_languages(self):
        for line in ("t('친구·단체 대결', 'Friends & group duel', '友達・グループ対決', '好友・團體對決', 'Duelo con amigos y grupos')",
                     "t('개인전 (1:1·다인전)', 'Solo (1:1 or many)', '個人戦（1:1・多人数）', '個人賽（1:1・多人）', 'Individual (1:1 o varios)')",
                     "t('단체전 (팀 대결)', 'Team battle', '団体戦（チーム対決）', '團體賽（隊伍對決）', 'Equipos')",
                     "t('기간 — 최소 30분 · 최대 7일', 'Period — 30 minutes to 7 days', '期間 — 最短30分・最長7日', '期間 — 最短 30 分鐘・最長 7 天', 'Periodo — de 30 minutos a 7 días')",
                     "t('방 만들기', 'Create Room', 'ルーム作成', '建立房間', 'Crear sala')",
                     "t('친구 초대 링크', 'Invite link', '招待リンク', '邀請連結', 'Enlace de invitación')",
                     "t('초대 링크 복사', 'Copy invite link', '招待リンクをコピー', '複製邀請連結', 'Copiar enlace')"):
            self.assertIn(line, HTML, line[:40])

    def test_static_dicts_have_tab_label(self):
        for dict_name in ('JA', 'ZH', 'ES'):
            i = HTML.index('  var %s = {' % dict_name)
            j = HTML.index('\n  };', i)
            self.assertIn("'친구 대결'", HTML[i:j], dict_name)


class HostJsTest(unittest.TestCase):
    """방장 가리기 — quickjs 로 index.html 의 duAmHost 를 그대로 실행한다."""

    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 화면 계산을 건너뜁니다")
        self.ctx = quickjs.Context()
        self.ctx.eval("var BT = { pid: 'pid-host' };\n" + js_func(HTML, 'duAmHost'))

    def js(self, expr):
        return json.loads(self.ctx.eval("JSON.stringify(" + expr + ")"))

    def test_server_flag_wins(self):
        self.assertTrue(self.js("duAmHost({ isHost: true, creator: '' })"))
        self.assertFalse(self.js("duAmHost({ isHost: false, creator: 'pid-host' })"))

    def test_falls_back_to_creator(self):
        self.assertTrue(self.js("duAmHost({ creator: 'pid-host' })"))
        self.assertFalse(self.js("duAmHost({ creator: 'pid-other' })"))
        self.assertFalse(self.js("duAmHost({ creator: '' })"))
        self.assertFalse(self.js("duAmHost(null)"))


class CalcTest(unittest.TestCase):
    """기간 표기 — quickjs 로 index.html 의 함수를 그대로 실행한다."""

    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")
        self.ctx = quickjs.Context()
        self.ctx.eval("function pad2(n){return n<10?'0'+n:''+n;}\n"
                      "function t(ko,en,ja,zh,es){return ko;}\n" + js_func(HTML, 'duClock') + "\n" +
                      js_func(HTML, 'duDurText') + "\n" + js_func(HTML, 'duDurBtn'))

    def js(self, expr):
        return json.loads(self.ctx.eval("JSON.stringify(" + expr + ")"))

    def test_clock(self):
        self.assertEqual(self.js("duClock(60000)"), "00:01:00")
        self.assertEqual(self.js("duClock(3600000)"), "01:00:00")
        self.assertEqual(self.js("duClock(90 * 60000)"), "01:30:00")
        self.assertEqual(self.js("duClock(25 * 3600000)"), "1일 01:00:00")
        self.assertEqual(self.js("duClock(-5)"), "00:00:00")

    def test_duration_text(self):
        self.assertEqual(self.js("duDurText(30)"), "30분")
        self.assertEqual(self.js("duDurText(60)"), "1시간")
        self.assertEqual(self.js("duDurText(360)"), "6시간")
        self.assertEqual(self.js("duDurText(1440)"), "1일")
        self.assertEqual(self.js("duDurText(10080)"), "7일")
        self.assertEqual(self.js("duDurBtn(1440)"), "24시간")


def js_func(html, name):
    i = html.index('function ' + name + '(')
    j = html.index('{', html.index(')', i))
    depth = 0
    k = j
    while k < len(html):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        k += 1
    raise AssertionError(name)


if __name__ == '__main__':
    unittest.main()
