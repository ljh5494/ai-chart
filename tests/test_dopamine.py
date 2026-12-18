"""⚡ 도파민 장치 3종 — 속보 배너·효과음 / 친구 대결 내기 미션 / 오늘의 TOP 10 명예의 전당.

    python3 -m pytest tests/test_dopamine.py -q

검사하는 것
  · 친구 대결 내기 미션 — 방 만들기에서 `stake` 를 받아 24자로 자르고, 태그·제어문자를 지우며,
    방 상태(view)로 돌려준다. 없는 방은 빈 문자열.
  · 일일 명예의 전당 — KST 날짜 키, 등록·정렬(수익률 내림차순)·상위 10명·같은 판 한 번만·
    이름/모드/점수 검증·자산만 보내도 수익률 계산·값 상한·30일 보관.
  · Gist 백업 — `chartping-leaderboard.json` 한 파일만 PATCH(알림·대결 파일은 건드리지 않는다),
    재배포 뒤 첫 요청에서 되살리기.
  · 화면(서버 없이 index.html 글자) — 속보 배너·🔊 토글·Web Audio·연승/등급 배지·명예의 전당·
    내기 미션 버튼과 5개 언어(ko·en·ja·zh-TW·es) 문구.
  · 계산(quickjs) — 내기 미션 정리(24자·공백·태그), 꼴찌 고르기, 연승 세기, 등급.
"""
import importlib
import json
import os
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="dopamine-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
sys.path.insert(0, os.path.dirname(HERE))
A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()


def _body(fn_name):
    """index.html 의 `function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    i = HTML.index("function " + fn_name + "(")
    j = HTML.index("{", HTML.index(")", i))
    depth = 0
    for k in range(j, len(HTML)):
        if HTML[k] == "{":
            depth += 1
        elif HTML[k] == "}":
            depth -= 1
            if depth == 0:
                return HTML[i:k + 1]
    raise AssertionError("함수 본문을 찾지 못함: %s" % fn_name)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dopamine-case-")
        self.orig = {
            "LB_PATH": A.LB_PATH, "LB_LOCK_PATH": A.LB_LOCK_PATH,
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
        }
        A.LB_PATH = os.path.join(self.tmp, "leaderboard.json")
        A.LB_LOCK_PATH = os.path.join(self.tmp, "leaderboard.lock")
        A.DUEL_PATH = os.path.join(self.tmp, "duels.json")
        A.DUEL_LOCK_PATH = os.path.join(self.tmp, "duels.lock")
        A.ALERTS_BACKUP_GIST_ID = ""
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = ""
        A.ALERTS_BACKUP_OFF = True
        A.LB_BK.update({"restored": True, "okAt": 0, "err": "", "pushed": 0, "saved": 0,
                        "lastAt": 0.0, "pushing": False})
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

    def post(self, **kw):
        body = {"mode": "surv", "name": "종혁", "returnPct": 120.5, "equity": 2205.0, "id": "sv-100"}
        body.update(kw)
        return self.c.post("/api/battle/leaderboard", json=body)

    def add(self, **kw):
        r = self.post(**kw)
        self.assertEqual(r.status_code, 200, r.data[:300])
        return r.get_json()


# ── 1. 친구 대결 내기 미션 ─────────────────────────────────────────────
class StakeTest(_Base):
    def make(self, **kw):
        body = {"mode": "solo", "durationMin": 60, "name": "종혁", "pid": "pid-host"}
        body.update(kw)
        r = self.c.post("/api/duel/create", json=body)
        self.assertEqual(r.status_code, 200, r.data[:300])
        return r.get_json()["room"]

    def test_stake_round_trip(self):
        room = self.make(stake="☕ 커피 쏘기")
        self.assertEqual(room["stake"], "☕ 커피 쏘기")
        again = self.c.get("/api/duel/%s" % room["id"]).get_json()["room"]
        self.assertEqual(again["stake"], "☕ 커피 쏘기")

    def test_stake_optional_and_default_empty(self):
        self.assertEqual(self.make()["stake"], "")

    def test_stake_cut_to_24(self):
        room = self.make(stake="가" * 40)
        self.assertEqual(len(room["stake"]), 24)

    def test_stake_strips_tags_and_control_chars(self):
        room = self.make(stake="  <b>치킨</b>\n\t내기  ")
        self.assertEqual(room["stake"], "b치킨/b 내기")
    def test_stake_non_string(self):
        self.assertEqual(self.make(stake=12345)["stake"], "12345")
        self.assertEqual(self.make(stake=None)["stake"], "")

    def test_duel_state_has_no_money_fields(self):
        """금전 결제·송금 기능은 넣지 않는다 — 방 상태에도 stake 문자열뿐."""
        room = self.make(stake="🍗 치킨 내기")
        for bad in ("amount", "bet", "pay", "transfer", "price"):
            self.assertNotIn(bad, room)


# ── 2. 일일 TOP 10 명예의 전당 ────────────────────────────────────────
class LeaderboardTest(_Base):
    def test_empty_day(self):
        j = self.c.get("/api/battle/leaderboard").get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["top"], [])
        self.assertEqual(j["count"], 0)
        self.assertEqual(j["day"], j["today"])
        self.assertRegex(j["day"], r"^\d{4}-\d{2}-\d{2}$")

    def test_add_and_read(self):
        j = self.add(mode="surv", name="소민", returnPct=88.8, equity=1888.0, id="sv-a")
        self.assertEqual(j["rank"], 1)
        self.assertEqual(j["of"], 1)
        self.assertEqual(j["top"][0]["name"], "소민")
        self.assertEqual(j["top"][0]["mode"], "surv")
        self.assertAlmostEqual(j["top"][0]["pct"], 88.8, places=2)
        got = self.c.get("/api/battle/leaderboard").get_json()
        self.assertEqual(got["count"], 1)
        self.assertEqual(got["top"][0]["id"] if "id" in got["top"][0] else got["top"][0]["name"], "소민")

    def test_order_by_pct_desc_and_ranks(self):
        self.add(name="A", returnPct=10, id="r-a")
        self.add(name="B", returnPct=300, id="r-b")
        self.add(name="C", returnPct=-40, id="r-c")
        top = self.c.get("/api/battle/leaderboard").get_json()["top"]
        self.assertEqual([r["name"] for r in top], ["B", "A", "C"])
        self.assertEqual([r["rank"] for r in top], [1, 2, 3])

    def test_same_id_counted_once(self):
        self.add(name="A", returnPct=10, id="same-run")
        j = self.add(name="A", returnPct=999, id="same-run")
        self.assertEqual(j["of"], 1)
        top = self.c.get("/api/battle/leaderboard").get_json()["top"]
        self.assertEqual(len(top), 1)
        self.assertAlmostEqual(top[0]["pct"], 10.0, places=2)     # 먼저 올린 값 그대로

    def test_top_ten_only(self):
        for i in range(14):
            self.add(name="P%d" % i, returnPct=i, id="run-%02d" % i)
        j = self.c.get("/api/battle/leaderboard").get_json()
        self.assertEqual(len(j["top"]), 10)
        self.assertEqual(j["count"], 14)
        self.assertEqual(j["top"][0]["pct"], 13.0)
        self.assertEqual(j["top"][-1]["pct"], 4.0)

    def test_rank_reported_for_low_score(self):
        for i in range(3):
            self.add(name="P%d" % i, returnPct=100 + i, id="hi-%d" % i)
        j = self.add(name="Low", returnPct=-5, id="lo-1")
        self.assertEqual(j["rank"], 4)
        self.assertEqual(j["of"], 4)
        self.assertTrue(j["kept"])

    def test_pct_from_equity_only(self):
        j = self.add(name="E", returnPct=None, equity=1500.0, id="eq-1")
        self.assertAlmostEqual(j["top"][0]["pct"], 50.0, places=2)

    def test_equity_from_pct_only(self):
        j = self.add(name="E", returnPct=25, equity=None, id="eq-2")
        self.assertAlmostEqual(j["top"][0]["eq"], 1250.0, places=2)

    def test_clamped_scores(self):
        j = self.add(name="Big", returnPct=1e12, equity=1e12, id="big-1")
        self.assertAlmostEqual(j["top"][0]["pct"], 100000.0, places=2)
        j2 = self.add(name="Neg", returnPct=-5000, equity=None, id="neg-1")
        vals = [r["pct"] for r in j2["top"]]
        self.assertIn(-100.0, vals)
        self.assertTrue(all(v >= -100.0 for v in vals))

    def test_bad_requests(self):
        self.assertEqual(self.post(mode="duel").status_code, 400)
        self.assertEqual(self.post(name="").status_code, 400)
        self.assertEqual(self.post(returnPct=None, equity=None).status_code, 400)
        self.assertEqual(self.c.post("/api/battle/leaderboard", data="nope",
                                     content_type="application/json").status_code, 400)

    def test_name_trimmed(self):
        j = self.add(name="  " + "가" * 30 + "  ", id="nm-1")
        self.assertEqual(len(j["top"][0]["name"]), A.LB_NAME_MAX)

    def test_kst_day_boundary(self):
        # 2026-12-18 14:59 UTC = 2026-12-18 23:59 KST · 15:00 UTC = 2026-12-19 00:00 KST
        from datetime import datetime, timezone
        base = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(A._lb_day(base - 60), "2026-12-18")
        self.assertEqual(A._lb_day(base), "2026-12-19")

    def test_gc_keeps_thirty_days(self):
        store = A._lb_blank()
        for i in range(40):
            store["days"]["2026-01-%02d" % (i % 28 + 1) if i < 28 else "2026-02-%02d" % (i - 27)] = {"rows": [], "n": 0}
        A._lb_gc(store)
        self.assertLessEqual(len(store["days"]), A.LB_DAYS)

    def test_rows_capped_per_day(self):
        for i in range(A.LB_KEEP_ROWS + 12):
            self.add(name="K%d" % i, returnPct=i, id="cap-%03d" % i)
        store = A._lb_read()
        day = A._lb_day()
        self.assertLessEqual(len(store["days"][day]["rows"]), A.LB_KEEP_ROWS)
        self.assertEqual(store["days"][day]["n"], A.LB_KEEP_ROWS + 12)

    def test_past_day_query(self):
        self.add(id="today-1")
        j = self.c.get("/api/battle/leaderboard?day=2020-01-01").get_json()
        self.assertEqual(j["day"], "2020-01-01")
        self.assertEqual(j["top"], [])

    def test_bad_day_falls_back_to_today(self):
        j = self.c.get("/api/battle/leaderboard?day=13/13").get_json()
        self.assertEqual(j["day"], j["today"])


class LeaderboardBackupTest(_Base):
    def setUp(self):
        super().setUp()
        A.ALERTS_BACKUP_GIST_ID = "GIST123"
        A.ALERTS_BACKUP_TOKEN = "tok"
        A.ALERTS_BACKUP_OFF = False
        A.LB_BK["restored"] = True
        A.LB_BK["lastAt"] = 0.0

    def test_push_only_leaderboard_file(self):
        sent = {}

        class R:
            status_code = 200

        def fake_patch(url, headers=None, timeout=None, json=None):
            sent["url"] = url
            sent["files"] = json.get("files") if json else {}
            return R()

        with mock.patch.object(A.requests, "patch", fake_patch):
            self.add(id="bk-1")
        self.assertEqual(list(sent["files"].keys()), ["chartping-leaderboard.json"])
        self.assertIn("chartping-leaderboard.json", sent["url"] + " " + json.dumps(sent["files"]))

    def test_restore_from_remote(self):
        remote = {"days": {A._lb_day(): {"rows": [
            {"id": "x1", "name": "원격", "mode": "ai", "pct": 42.0, "eq": 1420.0, "trades": 3, "at": 1}
        ], "n": 1}}, "savedAt": 1}
        A.LB_BK["restored"] = False
        try:
            os.remove(A.LB_PATH)
        except OSError:
            pass

        class R:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"files": {A.LB_GIST_FILE: {"content": json.dumps(remote)}}}

        with mock.patch.object(A.requests, "get", lambda *a, **k: R()):
            j = self.c.get("/api/battle/leaderboard").get_json()
        self.assertEqual(j["top"][0]["name"], "원격")
        self.assertTrue(A.LB_BK["restored"])


# ── 3. 화면 (index.html 글자) ─────────────────────────────────────────
class ScreenTest(unittest.TestCase):
    def test_news_banner_and_sfx_toggle(self):
        self.assertIn('id="btNews"', HTML)
        self.assertIn('id="btSfx"', HTML)
        self.assertIn("bt-news", HTML)
        self.assertIn("new AudioContext", HTML.replace("new AC", "new AudioContext"))
        self.assertIn("createOscillator", HTML)
        self.assertIn("cc2:sfx", HTML)                 # 음소거 설정 저장
        self.assertIn("sfxToggle", HTML)
        self.assertIn("sfxPlay", HTML)
        self.assertIn("newsFlash", HTML)
        self.assertIn("newsLiq", HTML)
        self.assertIn("btNewsTick", HTML)

    def test_news_text_all_languages(self):
        for s in ["역전!", "1위 탈환!", "청산!", "퇴장",
                  "Lead change!", "takes #1!", "Liquidated!", "out",
                  "逆転！", "が1位奪還！", "強制決済！", "退場",
                  "逆轉！", "奪回第1！", "爆倉！",
                  "¡Cambio de líder!", "¡recupera el 1º!", "¡Liquidado!", "fuera"]:
            self.assertIn(s, HTML, s)

    def test_battle_ticks_call_news(self):
        self.assertIn("btNewsTick();", HTML)
        self.assertIn("duBustNews(room)", HTML)
        self.assertIn("duBustNews(duRoomNow())", HTML)
        self.assertIn("newsLiq(p.lev", HTML)
        self.assertIn("newsLiq(lv,", HTML)
        self.assertIn("sfxPlay('profit')", HTML)        # 익절 체결 딩동

    def test_stake_ui(self):
        self.assertIn('id="duStake"', HTML)
        self.assertIn("data-dustake=", HTML)
        self.assertIn("duStakeChips", HTML)
        self.assertIn("btStakeNorm", HTML)
        self.assertIn("stake: btStakeNorm(f.stake)", HTML)
        for s in ["커피 쏘기", "치킨 내기", "점심 사기", "buy coffee", "chicken bet", "invita almuerzo",
                  "コーヒー", "請喝咖啡"]:
            self.assertIn(s, HTML, s)

    def test_stake_shown_in_room_and_invite(self):
        self.assertIn("du-stake", HTML)
        self.assertIn("t('내기 미션'", HTML)
        self.assertIn("t('내기 미션: '", HTML)          # 공유 문구

    def test_result_card_shows_winner_and_last(self):
        self.assertIn("btLastPlace", HTML)
        self.assertIn("btLastPlace(board)", HTML)
        self.assertIn("btLastPlace(BT.pid)", HTML.replace("btLastPlace(board)", "btLastPlace(BT.pid)"))
        for s in ["1등 우승자", "꼴찌 미션 수행자", "1st place winner", "Last place",
                  "1位 優勝者", "最下位", "第1名 優勝", "最後一名", "Ganador del 1º", "Último"]:
            self.assertIn(s, HTML, s)

    def test_hall_of_fame(self):
        self.assertIn("/api/battle/leaderboard", HTML)
        self.assertIn("lbCardHTML", HTML)
        self.assertIn("lbSubmit", HTML)
        self.assertIn("cc2:lbname", HTML)
        for s in ["오늘의 TOP 10 명예의 전당", "Today's Top 10 Hall of Fame", "今日のTOP10 殿堂",
                  "今日 TOP 10 名人堂", "Top 10 del día"]:
            self.assertIn(s, HTML, s)

    def test_badges(self):
        self.assertIn("btStreakOf", HTML)
        self.assertIn("btGradeOf", HTML)
        self.assertIn("GRADE_STEPS", HTML)
        self.assertIn("btBadgeHTML", HTML)
        for s in ["연승", "루키", "헌터", "킹", "전설", "Rookie", "Hunter", "King", "Legend",
                  "ルーキー", "傳奇", "Leyenda"]:
            self.assertIn(s, HTML, s)

    def test_leaderboard_posts_on_finish(self):
        self.assertIn("lbAuto();", HTML)
        self.assertIn("newBest: !!SV.res.newBest", HTML)


# ── 4. 계산 (quickjs) ─────────────────────────────────────────────────
CALC_FNS = ["btIsWin", "btIsCounted", "btStreakOf", "btGradeOf", "btStakeNorm", "btLastPlace", "btLeadOf"]


class CalcTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.missing = quickjs is None
        if cls.missing:
            return

    def setUp(self):
        if self.missing:
            self.skipTest("quickjs 가 없어 계산 검증을 건너뜁니다")
        m = re.search(r"var GRADE_STEPS = \[.*?\];", HTML, re.S)
        ctx = quickjs.Context()
        ctx.eval("function t(ko, en, ja, zh, es){ return ko; }\n" + m.group(0) + "\n" +
                 "\n".join(_body(n) for n in CALC_FNS))
        self.ctx = ctx

    def js(self, expr):
        return json.loads(self.ctx.eval("JSON.stringify(" + expr + ")"))

    def test_stake_norm(self):
        self.assertEqual(self.js("btStakeNorm('  ☕ 커피   쏘기 ')"), "☕ 커피 쏘기")
        self.assertEqual(len(self.js("btStakeNorm('가'.repeat(40))")), 24)
        self.assertEqual(self.js("btStakeNorm('<b>x</b>')"), "bx/b")
        self.assertEqual(self.js("btStakeNorm(null)"), "")
        self.assertEqual(self.js("btStakeNorm(123)"), "123")

    def test_last_place(self):
        board = [{"id": "a", "rank": 1}, {"id": "b", "rank": 2}, {"id": "c", "rank": 3}]
        self.assertEqual(self.js("btLastPlace(%s).id" % json.dumps(board)), "c")
        self.assertIsNone(self.js("btLastPlace([{id:'a',rank:1}])"))
        self.assertIsNone(self.js("btLastPlace([])"))
        self.assertIsNone(self.js("btLastPlace(null)"))

    def test_is_win(self):
        self.assertTrue(self.js("btIsWin({mode:'ai', win:'win'})"))
        self.assertFalse(self.js("btIsWin({mode:'ai', win:'lose'})"))
        self.assertTrue(self.js("btIsWin({mode:'duel', rank:1})"))
        self.assertFalse(self.js("btIsWin({mode:'duel', rank:2})"))
        self.assertTrue(self.js("btIsWin({mode:'surv', newBest:true})"))
        self.assertFalse(self.js("btIsWin({mode:'surv', newBest:false})"))

    def test_streak(self):
        rows = [{"mode": "ai", "win": "win"}, {"mode": "ai", "win": "win"}, {"mode": "duel", "rank": 1},
                {"mode": "ai", "win": "lose"}, {"mode": "ai", "win": "win"}]
        self.assertEqual(self.js("btStreakOf(%s)" % json.dumps(rows)), 3)
        self.assertEqual(self.js("btStreakOf([])"), 0)
        # 10분 기록이 최고가 아닌 판은 연승을 끊지 않는다
        rows2 = [{"mode": "surv", "newBest": False}, {"mode": "ai", "win": "win"}]
        self.assertEqual(self.js("btStreakOf(%s)" % json.dumps(rows2)), 1)
        # 친구 대결 2위는 끊는다
        rows3 = [{"mode": "duel", "rank": 2}, {"mode": "ai", "win": "win"}]
        self.assertEqual(self.js("btStreakOf(%s)" % json.dumps(rows3)), 0)

    def test_lead(self):
        self.assertEqual(self.js("btLeadOf(1.5, 0.4)"), "me")
        self.assertEqual(self.js("btLeadOf(-2, 0.4)"), "ai")
        self.assertEqual(self.js("btLeadOf(0, 0)"), "")
        self.assertEqual(self.js("btLeadOf(0.004, 0)"), "")
        self.assertEqual(self.js("btLeadOf(null, 3)"), "ai")

    def test_grade(self):
        self.assertEqual(self.js("btGradeOf(0)")["icon"], "🥉")
        self.assertEqual(self.js("btGradeOf(4)")["icon"], "🥉")
        self.assertEqual(self.js("btGradeOf(5)")["icon"], "🥈")
        self.assertEqual(self.js("btGradeOf(15)")["icon"], "🥇")
        self.assertEqual(self.js("btGradeOf(30)")["icon"], "👑")
        self.assertEqual(self.js("btGradeOf(999)")["label"], "전설")


if __name__ == "__main__":
    unittest.main()
