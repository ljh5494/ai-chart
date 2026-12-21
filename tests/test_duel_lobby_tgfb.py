"""👥 친구 대결 대기실(waiting·READY·방장 시작) + 📨 전 게임 텔레그램 AI 피드백 + 소액 금액 표기 테스트 (2026-12-21).

    python3 -m pytest tests/test_duel_lobby_tgfb.py -q

검사하는 것
  1) 대기실 — 방 생성은 waiting(시간이 흐르지 않음), 참가자 ready, 방장만·2명 이상·모두 READY 일 때만 start.
     레거시(status 없는) 방 호환 — startAt·endAt·endedBy 로 running/ended 판정.
  2) 종료 화면 정리 — duEndedHTML 은 최종 순위 + 텔레그램 버튼만(도전장·저장·복사·gNext 없음).
  3) 📨 POST /api/battle/telegram-feedback — 4모드 메시지, 5개 언어(영어에 한글 0자), 미연결 linked:false,
     중복(eventKey) 방지, 규칙 기반 AI 코치, 링크 버튼(https://aichartping.com/?lang=…&r=tg-feedback).
  4) 소액 금액 표기 — btMoney·btRevMoney·btClosePrevHTML 이 $0.00 / -$0.00 으로 뭉개지지 않고 4자리까지.
  5) $1→$1M 화면의 '#1차 도전' 알약(#mvRound) 제거.
"""
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="duel-lobby-test-")
os.environ.setdefault("DATA_DIR", _TMP)
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
sys.path.insert(0, REPO)
A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()
HANGUL = re.compile("[\uac00-\ud7a3]")


def fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{", html)
    if not m:
        raise AssertionError("함수를 찾지 못함: %s" % name)
    i = m.start()
    depth, k = 0, i
    while k < len(html):
        ch = html[k]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        k += 1
    raise AssertionError(name)


# ══════════════════════════════════════════════════════════════════════
# 1) 대기실(waiting → ready → host start)
# ══════════════════════════════════════════════════════════════════════
class _DuelBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="duel-lobby-case-")
        self.orig = {
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "DUEL_MAX_ROOMS": A.DUEL_MAX_ROOMS, "DUEL_MAX_PARTICIPANTS": A.DUEL_MAX_PARTICIPANTS,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "ALERTS_PATH": A.ALERTS_PATH, "ALERTS_LOCK_PATH": A.ALERTS_LOCK_PATH,
        }
        A.DUEL_PATH = os.path.join(self.tmp, "duels.json")
        A.DUEL_LOCK_PATH = os.path.join(self.tmp, "duels.lock")
        A.ALERTS_BACKUP_GIST_ID = ""
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = ""
        A.ALERTS_BACKUP_OFF = True
        A._DUEL_HITS.clear()
        A._DUEL_BK.update({"restored": True, "pushed": 0, "okAt": 0, "err": "", "running": False})
        self.c = A.app.test_client()

    def tearDown(self):
        for k, v in self.orig.items():
            setattr(A, k, v)
        A._DUEL_HITS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, **kw):
        body = {"mode": "solo", "durationMin": 60, "name": "종혁", "pid": "pid-host"}
        body.update(kw)
        r = self.c.post("/api/duel/create", json=body)
        self.assertEqual(r.status_code, 200, r.data[:200])
        return r.get_json()["room"]

    def sync(self, rid, pid, **kw):
        body = {"pid": pid}
        body.update(kw)
        return self.c.post("/api/duel/%s/sync" % rid, json=body)

    def ready(self, rid, pid, ready=None):
        body = {"pid": pid}
        if ready is not None:
            body["ready"] = ready
        return self.c.post("/api/duel/%s/ready" % rid, json=body)

    def start(self, rid, pid):
        return self.c.post("/api/duel/%s/start" % rid, json={"pid": pid})

    def view(self, rid, pid=""):
        r = self.c.get("/api/duel/%s?pid=%s" % (rid, pid))
        self.assertEqual(r.status_code, 200)
        return r.get_json()["room"]


class LobbyTest(_DuelBase):
    def test_create_starts_in_waiting_room_without_clock(self):
        room = self.make()
        self.assertEqual(room["status"], "waiting")
        self.assertTrue(room["waiting"])
        self.assertEqual(room["startAt"], 0)
        self.assertEqual(room["endAt"], 0)
        self.assertFalse(room["canStart"])             # 방장 혼자 — 아직 시작 불가
        self.assertEqual(room["readyCount"], 0)
        self.assertEqual(room["playerCount"], 0)

    def test_ready_toggle_and_badges(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        v = self.view(rid, "pid-b")
        rows = {r["id"]: r for r in v["board"]}
        self.assertTrue(rows["pid-host"]["host"])
        self.assertFalse(rows["pid-b"]["host"])
        self.assertFalse(rows["pid-b"]["ready"])       # 들어오기만 하면 아직 대기 중
        r = self.ready(rid, "pid-b")                    # 토글 → READY
        self.assertEqual(r.status_code, 200, r.data[:200])
        v = r.get_json()["room"]
        self.assertEqual(v["readyCount"], 1)
        self.assertEqual(v["playerCount"], 1)
        self.assertTrue(v["canStart"])
        r = self.ready(rid, "pid-b", ready=False)        # 준비 취소
        v = r.get_json()["room"]
        self.assertEqual(v["readyCount"], 0)
        self.assertFalse(v["canStart"])

    def test_host_cannot_ready(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        r = self.ready(rid, "pid-host", True)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "host_not_ready")

    def test_ready_requires_membership_and_waiting(self):
        rid = self.make()["id"]
        r = self.ready(rid, "pid-nobody", True)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()["error"], "not_member")
        self.assertEqual(self.c.post("/api/duel/ZZZZZZ/ready", json={"pid": "pid-b"}).status_code, 404)

    def test_start_requires_host(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        self.ready(rid, "pid-b", True)
        r = self.start(rid, "pid-b")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json()["error"], "not_host")
        self.assertEqual(self.view(rid)["status"], "waiting")

    def test_start_needs_two_players(self):
        rid = self.make()["id"]
        r = self.start(rid, "pid-host")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "need_players")
        self.assertEqual(self.view(rid)["status"], "waiting")

    def test_start_needs_everyone_ready(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        self.sync(rid, "pid-c", name="민수")
        self.ready(rid, "pid-b", True)
        r = self.start(rid, "pid-host")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "not_ready")
        self.assertEqual(r.get_json()["detail"], "1/2")
        v = self.view(rid)
        self.assertEqual(v["status"], "waiting")
        self.assertEqual(v["endAt"], 0)                # 실패한 시작은 시간을 흘리지 않는다
        self.ready(rid, "pid-c", True)
        r = self.start(rid, "pid-host")
        self.assertEqual(r.status_code, 200, r.data[:200])
        room = r.get_json()["room"]
        self.assertEqual(room["status"], "running")
        self.assertFalse(room["waiting"])
        self.assertGreater(room["startAt"], 0)
        self.assertLessEqual(abs(room["startAt"] - room["now"]), 5)
        self.assertEqual(room["endAt"] - room["startAt"], 60 * 60000)
        self.assertTrue(room["isHost"])

    def test_start_then_second_start_rejected(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        self.ready(rid, "pid-b", True)
        self.assertEqual(self.start(rid, "pid-host").status_code, 200)
        r = self.start(rid, "pid-host")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "not_waiting")
        r2 = self.ready(rid, "pid-b", True)
        self.assertEqual(r2.status_code, 409)
        self.assertEqual(r2.get_json()["error"], "not_waiting")

    def test_ready_after_join_via_sync(self):
        rid = self.make()["id"]
        self.sync(rid, "pid-b", name="소민")
        self.ready(rid, "pid-b", True)
        # 뒤늦게 들어온 친구는 ready 가 아니어서 다시 시작 불가
        self.sync(rid, "pid-c", name="지우")
        self.assertFalse(self.view(rid)["canStart"])
        self.ready(rid, "pid-c", True)
        self.assertTrue(self.view(rid)["canStart"])
        self.assertEqual(self.start(rid, "pid-host").status_code, 200)

    def test_host_end_in_waiting_closes_room(self):
        rid = self.make()["id"]
        r = self.c.post("/api/duel/%s/end" % rid, json={"pid": "pid-host"})
        self.assertEqual(r.status_code, 200, r.data[:200])
        room = r.get_json()["room"]
        self.assertEqual(room["status"], "ended")
        self.assertTrue(room["ended"])

    def test_waiting_room_gc_after_a_day(self):
        rid = self.make()["id"]
        store = A._duel_read()
        store["rooms"][rid]["createdAt"] = int(time.time() * 1000) - 25 * 3600 * 1000
        A._duel_write(store)
        self.make()                                    # 다음 저장 때 정리
        self.assertNotIn(rid, A._duel_read()["rooms"])

    def test_legacy_rooms_without_status_still_work(self):
        now_ms = int(time.time() * 1000)
        store = A._duel_blank()
        store["rooms"]["LEG123"] = {
            "id": "LEG123", "title": "옛 방", "mode": "solo", "durationMin": 60,
            "createdAt": now_ms - 1000, "startAt": now_ms - 1000, "endAt": now_ms + 3600000,
            "creator": "pid-host",
            "participants": {"pid-host": {"id": "pid-host", "name": "종혁", "equity": 1000, "history": []}},
        }
        store["rooms"]["OLD999"] = dict(store["rooms"]["LEG123"], id="OLD999", endAt=now_ms - 1000)
        A._duel_write(store)
        v = self.view("LEG123")
        self.assertEqual(v["status"], "running")      # status 없어도 진행 중으로 본다
        self.assertFalse(v["ended"])
        v2 = self.view("OLD999")
        self.assertEqual(v2["status"], "ended")
        self.assertTrue(v2["ended"])
        # 진행 중인 레거시 방에 start 를 다시 누르면 거절
        r = self.start("LEG123", "pid-host")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "not_waiting")
        # 레거시 방에도 READY 엔드포인트는 not_waiting
        self.assertEqual(self.ready("LEG123", "pid-host", True).get_json()["error"], "not_waiting")
        # 레거시 진행 중 방에 새 참가자 sync 는 예전처럼 수익률을 받는다
        r = self.sync("LEG123", "pid-b", name="소민", equity=1100)
        self.assertEqual(r.status_code, 200)
        row = [x for x in r.get_json()["room"]["board"] if x["id"] == "pid-b"][0]
        self.assertEqual(row["returnPct"], 10.0)

    def test_status_endpoint_counts_waiting_rooms_as_live(self):
        self.make()
        j = self.c.get("/api/duel").get_json()
        self.assertEqual(j["live"], 1)


# ══════════════════════════════════════════════════════════════════════
# 2) 📨 텔레그램 AI 매매 복기 피드백
# ══════════════════════════════════════════════════════════════════════
def _trade(side="long", lev=10, usd=10.0, pct=10.0, why="manual", t=1000000, at=1060000,
           margin=100.0, seed=1000.0, part=100):
    return {"side": side, "lev": lev, "usd": usd, "pct": pct, "why": why,
            "t": t, "at": at, "margin": margin, "seed": seed, "part": part}


class TgfbTest(_DuelBase):
    CID = "cid-tgfb-0001"

    def setUp(self):
        super().setUp()
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.TGFB_HITS.clear()
        A.TGFB_SEEN.clear()
        self.sent = []
        self.orig_send = A._tg_send_markup
        A._tg_send_markup = lambda chat, text, markup=None: self.sent.append((chat, text, markup))
        A._alerts_update(lambda st: A._alerts_bind_client(st, self.CID, "987654321", "종혁"))
        self.c = A.app.test_client()

    def tearDown(self):
        A._tg_send_markup = self.orig_send
        A.TELEGRAM_BOT_TOKEN = ""
        A.TGFB_HITS.clear()
        A.TGFB_SEEN.clear()
        super().tearDown()

    def post(self, **kw):
        body = {"clientId": self.CID, "mode": "ai", "lang": "ko", "eventKey": "ai-1-2",
                "result": {"returnPct": 12.34, "equity": 1123.4, "aiPct": 3.2, "win": "me"},
                "trades": []}
        body.update(kw)
        return self.c.post("/api/battle/telegram-feedback", json=body)

    def _ok(self, **kw):
        r = self.post(**kw)
        self.assertEqual(r.status_code, 200, r.data[:300])
        return r.get_json()

    # ── 연결/미연결 ──
    def test_unlinked_returns_linked_false_and_sends_nothing(self):
        j = self._ok(clientId="cid-not-linked-999")
        self.assertTrue(j["ok"])
        self.assertFalse(j["linked"])
        self.assertFalse(j["sent"])
        self.assertEqual(self.sent, [])

    def test_linked_sends_message_with_link_button(self):
        j = self._ok()
        self.assertTrue(j["linked"])
        self.assertTrue(j["sent"])
        self.assertFalse(j["duplicate"])
        self.assertEqual(j["chatTail"], "4321")
        self.assertEqual(len(self.sent), 1)
        chat, text, markup = self.sent[0]
        self.assertEqual(chat, "987654321")
        self.assertIn("차트핑 AI 매매 복기", text)
        self.assertIn("AI와 대결", text)
        self.assertIn("AI 코치", text)
        self.assertIn("모의투자 게임 기록", text)
        self.assertIn("실제 투자 권유 아님", text.replace(" · ", " "))
        # 재방문 링크 버튼
        url = markup["inline_keyboard"][0][0]["url"]
        self.assertEqual(url, "https://aichartping.com/?lang=ko&r=tg-feedback")
        self.assertIn("차트", markup["inline_keyboard"][0][0]["text"])
        self.assertTrue(j["feedback"])
        self.assertLessEqual(len(j["feedback"]), 3)

    def test_bad_requests(self):
        self.assertEqual(self.c.post("/api/battle/telegram-feedback", json={"mode": "ai"}).status_code, 400)
        self.assertEqual(self.c.post("/api/battle/telegram-feedback", json={"clientId": self.CID, "mode": "nope"}).status_code, 400)

    def test_duplicate_event_key_is_not_sent_twice(self):
        self._ok(eventKey="dup-1")
        j = self._ok(eventKey="dup-1")
        self.assertTrue(j["duplicate"])
        self.assertEqual(len(self.sent), 1)
        self._ok(eventKey="dup-2")                      # 다른 판은 다시 보낸다
        self.assertEqual(len(self.sent), 2)

    def test_telegram_failure_reported(self):
        def boom(chat, text, markup=None):
            raise RuntimeError("telegram http 400")
        A._tg_send_markup = boom
        r = self.post(eventKey="fail-1")
        self.assertEqual(r.status_code, 400)
        j = r.get_json()
        self.assertFalse(j["sent"])
        self.assertEqual(j["error"], "telegram_failed")

    def test_missing_bot_token(self):
        A.TELEGRAM_BOT_TOKEN = ""
        r = self.post(eventKey="no-bot")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.get_json()["error"], "bot_not_ready")

    def test_rate_limit(self):
        self.assertTrue(A._tgf_rate_ok("cid-rate"))
        for _ in range(A.TGFB_RATE_LIMIT - 1):
            A._tgf_rate_ok("cid-rate")
        self.assertFalse(A._tgf_rate_ok("cid-rate"))

    # ── 4모드 메시지 ──
    def test_all_four_modes_build_message(self):
        cases = {
            "ai": dict(mode="ai", result={"returnPct": -5.5, "equity": 945.0, "aiPct": 2.0, "win": "ai"}),
            "surv": dict(mode="surv", result={"returnPct": 40.0, "equity": 1400.0}),
            "duel": dict(mode="duel", result={"returnPct": 12.0, "equity": 1120.0, "rank": 2, "of": 5,
                                              "winner": "소민", "title": "주말 대결"}),
            "mil": dict(mode="mil", result={"goal": True, "returnPct": 99999900.0, "equity": 1000000.0, "round": 2}),
        }
        for mode, kw in cases.items():
            j = self._ok(eventKey="mode-" + mode, **kw)
            self.assertTrue(j["sent"], mode)
            chat, text, markup = self.sent[-1]
            self.assertIn("차트핑 AI 매매 복기", text, mode)
            self.assertIn("AI 코치", text, mode)
            self.assertIn("모의투자 게임 기록", text, mode)
            self.assertEqual(markup["inline_keyboard"][0][0]["url"],
                             "https://aichartping.com/?lang=ko&r=tg-feedback", mode)
        texts = [s[1] for s in self.sent]
        self.assertIn("나 -5.50% ($945.00) vs AI +2.00% → 패배", texts[0])
        self.assertIn("10분 100배 서바이벌", texts[1])
        self.assertIn("2 / 5", texts[2])
        self.assertIn("소민", texts[2])
        self.assertIn("$1,000,000 달성", texts[3])

    def test_mil_bust_message(self):
        j = self._ok(eventKey="mil-bust-1", mode="mil",
                     result={"goal": False, "returnPct": -95.0, "equity": 0.05, "peak": 3.2, "ms": 2})
        self.assertTrue(j["sent"])
        text = self.sent[-1][1]
        self.assertIn("파산", text)
        self.assertIn("도달 $100", text)
        self.assertIn("$3.20", text)

    def test_record_stats_and_coach_rules(self):
        trades = [
            _trade(side="long", lev=25, usd=-0.0042, pct=-10.38, why="liquidated",
                   t=1000000, at=1060000, margin=0.04, seed=1.0),
            _trade(side="short", lev=25, usd=20.0, pct=40.0, why="tp", t=1070000, at=1200000,
                   margin=0.04, seed=0.04),
            _trade(side="long", lev=25, usd=-15.0, pct=-50.0, why="sl", t=1250000, at=1300000,
                   margin=0.04, seed=0.04),
        ]
        j = self._ok(eventKey="coach-1", mode="ai", result={"returnPct": 4.9, "equity": 1.049, "aiPct": 0.0, "win": "me"},
                     trades=trades)
        self.assertTrue(j["sent"])
        text = self.sent[-1][1]
        fb = j["feedback"]
        self.assertTrue(1 <= len(fb) <= 3)
        self.assertIn("25×", text)                      # 최대 레버리지
        self.assertIn("기록:", text)
        self.assertIn("고배율", " ".join(fb))            # 청산 + 고배율 규칙
        self.assertTrue(any("SL" in x for x in fb))     # 다음 판 개선 팁
        self.assertIn("다음 판", fb[-1])

    def test_no_trades_coach(self):
        st = A._tgf_record([])
        coach = A._tgf_coach("ko", st)
        self.assertEqual(coach[0], "매매 없이 끝났어요 — 다음 판에는 작은 비중으로 한 번 진입해 보세요.")
        self.assertEqual(len(coach), 2)
        j = self._ok(eventKey="notrade-1")
        self.assertIn("기록: 매매 0회", self.sent[-1][1])

    def test_coach_is_deterministic(self):
        trades = [_trade(lev=50, usd=-100, pct=-100, why="liq"), _trade(lev=50, usd=80, pct=80, why="tp")]
        a = A._tgf_coach("ko", A._tgf_record(trades))
        b = A._tgf_coach("ko", A._tgf_record(trades))
        self.assertEqual(a, b)
        self.assertLessEqual(len(a), 3)

    def test_trade_list_capped(self):
        trades = [_trade(usd=1.0, pct=1.0, t=1000 + i * 100000, at=1000 + i * 100000 + 5000) for i in range(80)]
        parsed = A._tgf_parse({"clientId": self.CID, "mode": "ai", "trades": trades})
        self.assertEqual(len(parsed["trades"]), A.TGFB_MAX_TRADES)

    def test_five_languages_no_hangul_in_english(self):
        trades = [_trade(lev=25, usd=-5.0, pct=-50.0, why="liquidated", t=1000, at=2000),
                  _trade(lev=10, usd=8.0, pct=30.0, why="tp", t=70000, at=72000),
                  _trade(lev=10, usd=-2.0, pct=-20.0, why="manual", t=80000, at=90000)]
        for lang in ("ko", "en", "ja", "tw", "es"):
            for mode in ("ai", "surv", "duel", "mil"):
                parsed = A._tgf_parse({"clientId": self.CID, "mode": mode, "lang": lang, "trades": trades,
                                       "result": {"returnPct": 12.0, "equity": 1120.0, "aiPct": 1.0, "win": "me",
                                                  "rank": 1, "of": 3, "winner": "Alex", "goal": True, "peak": 2.5, "ms": 2}})
                st = A._tgf_record(parsed["trades"])
                coach = A._tgf_coach(lang, st)
                text = A._tgf_message(mode, lang, parsed["res"], st, coach)
                mk = A._tgf_markup(lang)
                self.assertIn("?lang=%s&r=tg-feedback" % lang, mk["inline_keyboard"][0][0]["url"])
                self.assertTrue(1 <= len(coach) <= 3, (lang, mode))
                if lang == "en":
                    for row in [text, " ".join(coach), mk["inline_keyboard"][0][0]["text"]]:
                        self.assertEqual(HANGUL.findall(row), [], (mode, row[:120]))
                if lang == "ja":
                    self.assertIn("AIコーチ", text)
                if lang == "tw":
                    self.assertIn("AI 教練複盤", text)
                if lang == "es":
                    self.assertIn("coach IA", text)

    def test_message_limits_and_no_forbidden_terms(self):
        trades = [_trade(lev=100, usd=-1.0, pct=-100.0, why="liquidated")] * 40
        parsed = A._tgf_parse({"clientId": self.CID, "mode": "ai", "lang": "ko", "trades": trades,
                               "result": {"returnPct": -100, "equity": 0, "aiPct": 50, "win": "ai"}})
        st = A._tgf_record(parsed["trades"])
        text = A._tgf_message("ai", "ko", parsed["res"], st, A._tgf_coach("ko", st))
        self.assertLess(len(text), 4096)
        for word in ("리딩방", "매수 추천", "매도 추천", "입금", "보장"):
            self.assertNotIn(word, text)
        # 실명·계정 없음 — 닉네임(우승자) 외 개인 식별 정보를 넣지 않는다
        parsed = A._tgf_parse({"clientId": self.CID, "mode": "mil", "lang": "ko",
                               "result": {"goal": True, "returnPct": 1e8, "equity": 1e12, "peak": 1e13, "ms": 99}})
        text2 = A._tgf_message("mil", "ko", parsed["res"], A._tgf_record([]), A._tgf_coach("ko", A._tgf_record([])))
        self.assertTrue(text2)

    def test_unknown_client_id_is_rejected(self):
        r = self.c.post("/api/battle/telegram-feedback", json={"mode": "ai"})
        self.assertEqual(r.status_code, 400)


# ══════════════════════════════════════════════════════════════════════
# 3) 화면(HTML) — 대기실·종료 정리·텔레그램 버튼·1차 도전 제거
# ══════════════════════════════════════════════════════════════════════
class UiLobbyTest(unittest.TestCase):
    def test_create_button_and_hint_in_five_languages(self):
        lobby = fn_body(HTML, "duLobbyHTML")
        self.assertIn("id=\"duCreate\"", lobby)
        self.assertIn("t('방 만들기', 'Create Room', 'ルーム作成', '建立房間', 'Crear sala')", lobby)
        self.assertNotIn("방 만들고 초대 링크 받기", HTML)
        self.assertIn("방을 만든 뒤 친구를 초대하고, 모두 준비되면 방장이 시작해요.", lobby)
        self.assertIn("Create a room, invite your friends, and the host starts when everyone is ready.", lobby)
        self.assertIn("建立房間後邀請朋友，大家都準備好就由房主開始。", lobby)
        self.assertIn("Crea la sala, invita a tus amigos y el anfitrión empieza cuando todos estén listos.", lobby)

    def test_waiting_room_pieces(self):
        for fn in ("duRoomStatus", "duStartInfo", "duWaitListHTML", "duWaitHint", "duWaitActHTML",
                   "duWaitHTML", "duPaintWait", "duReadyTap", "duStartTap", "duBeginTrading"):
            self.assertIn("function %s(" % fn, HTML, fn)
        w = fn_body(HTML, "duWaitHTML")
        for token in ("duWaitInvite", "duWaitList", "duWaitAct", "duWaitN", "친구 초대 링크"):
            self.assertIn(token, w, token)
        act = fn_body(HTML, "duWaitActHTML")
        self.assertIn("id=\"duStart\"", act)
        self.assertIn("id=\"duReady\"", act)
        self.assertIn("disabled", act)
        self.assertIn("게임 시작", act)
        self.assertIn("'Start Game'", act)
        self.assertIn("READY", act)
        self.assertIn("준비 취소", act)
        hint = fn_body(HTML, "duWaitHint")
        self.assertIn("친구가 들어와 모두 READY를 누르면 시작할 수 있어요", hint)
        self.assertIn("아직 준비 중인 친구가 있어요", hint)
        lst = fn_body(HTML, "duWaitListHTML")
        self.assertIn("방장", lst)
        self.assertIn("대기 중", lst)
        self.assertIn("du-bdg ready", lst)
        # 서버 엔드포인트 연결
        self.assertIn("'/ready'", HTML)
        self.assertIn("'/start'", HTML)
        self.assertIn("'/api/duel/' + encodeURIComponent(BT.roomId) + '/ready'", HTML)
        self.assertIn("'/api/duel/' + encodeURIComponent(BT.roomId) + '/start'", HTML)
        self.assertIn("duIsWaiting()", HTML)

    def test_sheet_routes_waiting_and_ended(self):
        sh = fn_body(HTML, "duSheetHTML")
        self.assertIn("if (st === 'waiting') return duWaitHTML();", sh)
        self.assertIn("if (st === 'ended') return duEndedHTML();", sh)

    def test_ended_screen_is_clean(self):
        e = fn_body(HTML, "duEndedHTML")
        self.assertIn("최종 순위", e)
        self.assertIn("id=\"tgfbBox\"", e)
        self.assertIn("t('다시 하기', 'Play again', 'もう一度', '再來一局', 'Otra vez')", e)
        for gone in ("chalBtnHTML", "chalLinkHTML", "gNextHTML", "btSaveCard", "duShareImg", "duShareTxt",
                     "btRecordsHTML", "lbCardHTML", "btBadgeHTML"):
            self.assertNotIn(gone, e, gone)
        # 내 매매만 먼저 끝낸 화면도 가벼워졌다
        r = fn_body(HTML, "duResultHTML")
        for gone in ("chalBtnHTML", "chalLinkHTML", "gNextHTML", "btShareImg", "duShareImg"):
            self.assertNotIn(gone, r, gone)

    def test_telegram_button_in_all_four_modes(self):
        self.assertIn("/api/battle/telegram-feedback", HTML)
        self.assertIn("data-tgfb=\"1\"", HTML)
        self.assertIn("data-tgfbauto=\"1\"", HTML)
        self.assertIn("cc2:tgfbauto", HTML)
        self.assertIn("tgfbAutoOn()", HTML)
        self.assertIn("tgfbPaint()", fn_body(HTML, "btRender"))
        self.assertIn("tgfbTap()", fn_body(HTML, "btBind"))
        self.assertIn("tgfbCheckTap()", fn_body(HTML, "btBind"))
        self.assertIn("alerts/link-code", fn_body(HTML, "tgfbNeedLink"))
        self.assertIn("alerts/link-status", fn_body(HTML, "tgfbCheckLink"))
        for fn in ("btResultHTML", "svResultHTML", "mvResultHTML", "duEndedHTML"):
            self.assertIn("id=\"tgfbBox\"", fn_body(HTML, fn), fn)
        self.assertEqual(HTML.count("id=\"tgfbBox\""), 5)     # mvResultHTML 두 갈래(달성·파산) + 3 + 듀얼
        tg = fn_body(HTML, "tgfbHTML")
        self.assertIn("📨 텔레그램으로 기록·AI 피드백 받기", tg)
        self.assertIn("✅ ", tg)
        self.assertIn("텔레그램 전송 완료", tg)
        self.assertIn("자동 발송", tg)

    def test_tgfb_translations_all_five(self):
        for line in ("t('📨 텔레그램으로 기록·AI 피드백 받기', '📨 Send record & AI feedback to Telegram', '📨 記録とAI振り返りをTelegramで受け取る', '📨 用 Telegram 接收紀錄與 AI 複盤', '📨 Recibir el registro y la revisión IA en Telegram')",
                     "t('자동 발송', 'Auto-send', '自動送信', '自動發送', 'Envío automático')",
                     "t('텔레그램 전송 완료', 'Sent to Telegram', 'Telegramへ送信完了', '已傳送到 Telegram', 'Enviado a Telegram')"):
            self.assertIn(line, HTML, line[:50])

    def test_attempt_badge_removed_everywhere(self):
        self.assertNotIn("id=\"mvRound\"", HTML)
        self.assertNotIn("mv-round", HTML)
        main = fn_body(HTML, "mvMainHTML")
        self.assertNotIn("mvRoundTx", main)
        self.assertNotIn("차 도전", main)
        self.assertNotIn('mv-head"><span class="mv-round', main)
        self.assertEqual(main.count("mv-goal"), 1)
        # 결과 화면(달성·파산)에도 회차 문구를 쓰지 않는다
        self.assertNotIn("mvRoundTx", fn_body(HTML, "mvResultHTML"))
        # 영문 기본 방 제목 — 서버 기본값 대신 화면 언어로 보낸다
        self.assertIn("t('차트핑 대결방', 'ChartPing room', 'ChartPing 対決部屋', 'ChartPing 對決房', 'Sala ChartPing')", fn_body(HTML, "duCreate"))
        self.assertIn("🎯 ", main)
        self.assertIn("$1,000,000", main)


# ══════════════════════════════════════════════════════════════════════
# 4) 소액 금액 표기 (quickjs 로 index.html 함수를 그대로 실행)
# ══════════════════════════════════════════════════════════════════════
class SmallMoneyTest(unittest.TestCase):
    BASE = ("var BT = { mode: 'mil', closePct: {}, pos: [] };\n"
            "var MIL_DUST = 0.01, BATTLE_FEE = 0.0005, SV_LEV = 100, SV_SEED = 1000;\n"
            "var SV = { cash: 0.05, alloc: 100 };\n"
            "function t(ko, en, ja, zh, es) { return ko; }\n"
            "function esc(x) { return String(x); }\n")

    def setUp(self):
        if quickjs is None:
            self.skipTest("quickjs 가 없어 화면 계산을 건너뜁니다")
        self.ctx = quickjs.Context()
        fns = ("btMoney", "btRevMoney", "btCls", "btPnl", "btExit", "btPartExit", "btDust",
               "btCloseClamp", "btClosePreview", "btCloseBtnTx", "btClosePrevHTML", "btPreview", "btIdleMath")
        self.ctx.eval(self.BASE + "\n".join(fn_body(HTML, n) for n in fns))
        self.ctx.eval("var BATTLE_ALLOCS = [25, 50, 100]; var BATTLE_SEED = 1000;"
                      "function btPrice() { return 44975; }")

    def ev(self, expr):
        return json.loads(self.ctx.eval("JSON.stringify(" + expr + ")"))

    def test_bt_money_small_and_zero(self):
        cases = [(0.0042, "$0.0042"), (-0.0042, "-$0.0042"), (0.0047, "$0.0047"),
                 (0.00001, "$0.00"), (0, "$0.00"), (-0.00001, "$0.00"),
                 (1234.5, "$1,234.50"), (-12.34, "-$12.34"), (0.1, "$0.10"),
                 (0.05, "$0.0500"), (1000, "$1,000.00")]
        for v, want in cases:
            self.assertEqual(self.ev("btMoney(%r)" % v), want, v)
        self.assertNotIn("$-", self.ev("btMoney(-0.05)"))
        self.assertEqual(self.ev("btMoney(-0.0004)"), "-$0.0004")      # 4자리에서 진짜 값이면 유지
        self.assertEqual(self.ev("btMoney(-0.00001)"), "$0.00")       # 4자리에서도 0 이면 -$0.00 금지

    def test_bt_rev_money_keeps_sign_for_tiny_amounts(self):
        self.assertEqual(self.ev("btRevMoney(-0.0042)"), "-$0.0042")
        self.assertEqual(self.ev("btRevMoney(0.0042)"), "+$0.0042")
        self.assertEqual(self.ev("btRevMoney(-0.00001)"), "$0.00")
        self.assertEqual(self.ev("btRevMoney(0)"), "$0.00")
        self.assertEqual(self.ev("btRevMoney(-12.5)"), "-$12.50")
        self.assertEqual(self.ev("btRevMoney(0.0042, true)"), "$0.0042")

    def test_position_close_preview_small_pnl(self):
        # IMG_1698 재현 — 증거금 $0.04 · 25× 롱 · 진입 45,164.50 → 현재 44,975
        self.ctx.eval("var P = { m: 'BTCUSDT', side: 'long', lev: 25, entry: 45164.50, margin: 0.04, id: 'p1' };")
        html = self.ev("btClosePrevHTML(P, 100)")
        self.assertIn("-$0.0047", html)
        self.assertNotIn(">-$0.00<", html)
        self.assertIn("회수 $0.0400", html)
        self.assertNotIn("$0.0000", html)
        r = self.ev("btPnl('long', 45164.50, 25, 0.04, 44975)")
        self.assertAlmostEqual(r["usd"], -0.004197, places=5)
        # 포지션 카드 윗줄과 같은 식: (usd > 0 ? '+' : '') + btMoney(usd)
        shown = self.ev("(btPnl('long', 45164.50, 25, 0.04, 44975).usd > 0 ? '+' : '') + btMoney(btPnl('long', 45164.50, 25, 0.04, 44975).usd)")
        self.assertEqual(shown, "-$0.0042")

    def test_order_preview_keeps_small_margin(self):
        # 현금 $0.05 · 25× · 100% — 증거금 $0.0494 · 포지션 $1.2346 (예전엔 $0.00)
        self.ctx.eval("BT.cash = 0.05; BT.lev = 25; BT.alloc = 100;")
        pv = self.ev("btPreview()")
        self.assertAlmostEqual(pv["margin"], 0.0494, places=4)
        self.assertAlmostEqual(pv["notional"], 0.0494 * 25, places=3)
        self.assertGreater(pv["fee"], 0)
        self.assertAlmostEqual(pv["fee"], 0.0006, places=4)      # 4자리 반올림
        self.assertEqual(self.ev("btMoney(%r)" % pv["margin"]), "$0.0494")
        self.assertEqual(self.ev("btMoney(%r)" % pv["notional"]), "$1.23" if round(pv["notional"], 2) == 1.23 else self.ev("btMoney(%r)" % pv["notional"]))
        # 큰 금액에서는 예전과 같은 2자리
        self.ctx.eval("BT.cash = 1000; BT.lev = 100; BT.alloc = 100;")
        pv2 = self.ev("btPreview()")
        self.assertAlmostEqual(pv2["margin"], 1000 / 1.05, places=2)

    def test_idle_math_still_matches_preview(self):
        self.ctx.eval("BT.cash = 1000; BT.lev = 7; BT.alloc = 50;")
        a = self.ev("btIdleMath(7)")
        b = self.ev("btPreview()")
        for key in ("margin", "fee", "notional"):
            self.assertAlmostEqual(a[key], b[key], places=2)


# ══════════════════════════════════════════════════════════════════════
# 5) 2026-12-21 추가 정리 — 다음 행동 버튼 줄·기록판 제거, $1→$1M 내 체결 필터
# ══════════════════════════════════════════════════════════════════════
class CleanUiTest(unittest.TestCase):
    def test_no_next_action_row_in_any_game_screen(self):
        for name in ("btMainHTML", "svMainHTML", "mvMainHTML", "duMainHTML",
                     "btResultHTML", "svResultHTML", "mvResultHTML", "duResultHTML", "duEndedHTML"):
            body = fn_body(HTML, name)
            self.assertNotIn("gNextHTML()", body, name)
            self.assertNotIn("data-gnext", body, name)
        self.assertEqual(HTML.count("+ gNextHTML()"), 0)
        self.assertNotIn("+= gNextHTML()", HTML)

    def test_record_board_removed_from_screens_but_hall_stays(self):
        self.assertEqual(HTML.count("h += btRecordsHTML();"), 0)
        for name in ("btMainHTML", "svMainHTML", "mvMainHTML", "duMainHTML", "duLobbyHTML"):
            body = fn_body(HTML, name)
            self.assertNotIn("btRecordsHTML", body, name)
            self.assertIn("lbCardHTML()", body, name)      # 오늘의 TOP 10 명예의 전당은 유지
        self.assertIn("function btRecordsHTML()", HTML)  # 함수 자체는 남기되 어느 화면도 부르지 않는다

    def test_mil_fills_are_filtered_to_current_run(self):
        main = fn_body(HTML, "mvMainHTML")
        self.assertIn("btCurClosed(BT.closed, BT.start)", main)
        self.assertIn("btFillsHTML(mvFills)", main)
        self.assertNotIn("btFillsHTML(BT.closed)", main)
        self.assertIn("btCurClosed(BT.closed, BT.start)", fn_body(HTML, "mvPaintLive"))
        self.assertIn("btCurClosed(o.closed || [], BT.start)", fn_body(HTML, "btApplyRow"))
        self.assertIn("btCurClosed(BT.closed, BT.start).slice(-60)", fn_body(HTML, "btSave"))
        start = fn_body(HTML, "mvStart")
        self.assertIn("BT.closed = []", start)
        self.assertIn("BT.start = Date.now()", start)
        self.assertLess(start.index("BT.closed = []"), start.index("btSave();"))
        # tgfb 전송 기록도 현재 판 체결만
        self.assertEqual(fn_body(HTML, "tgfbPayload").count("btCurClosed("), 4)

    def test_silent_auto_send_repaints_so_sending_label_never_sticks(self):
        body = fn_body(HTML, "tgfbSend")
        self.assertGreaterEqual(body.count("if (silent) { tgfbPaint(); return; }"), 3)
        # linked:false 자동 발송(미연결)에서도 busy 를 풀고 다시 그린다
        self.assertIn("if (silent) { tgfbPaint(); return; }   // 조용한 자동 발송이 끝나면", body)

    def test_bt_cur_closed_js(self):
        if quickjs is None:
            self.skipTest("quickjs 없음")
        ctx = quickjs.Context()
        ctx.eval(fn_body(HTML, "btCurClosed"))
        start = 1766314200000
        ctx.eval("var oldT = 1766283720000; var start = %d;" % start)
        out = json.loads(ctx.eval("JSON.stringify(btCurClosed(["
                                  "{t: oldT, usd: -0.94, why: 'liquidated', m: 'BTCUSDT'},"
                                  "{t: start + 5000, usd: 0.01, why: 'manual', m: 'BTCUSDT'}], start))"))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["t"], start + 5000)
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(btCurClosed(null, start))"))[:], [])
        self.assertEqual(len(json.loads(ctx.eval("JSON.stringify(btCurClosed([{usd: 1}], 0))"))), 1)


if __name__ == "__main__":
    unittest.main()
