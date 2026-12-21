"""🎮 투자 게임 이용자 수·행동 집계 (GA4 + 서버 /api/stats의 game).

2026-12-19 이종혁 님 요청: "응 그것도 해주고 게임 이용하는 사람도 얼마나되는지 집계해줘"

검사하는 것
  1) 서버(/api/track · /api/stats)
     · game_open / game_start / game_trade / game_finish 를 모드(ai·surv·duel·mil)별로 센다.
     · unique_openers·unique_players 는 IP·브라우저 해시로 익명 중복 제거(원문 IP·UA 저장 없음).
     · game 이벤트가 pv·uv·sources(방문 집계)를 오염시키지 않는다.
     · ?qa=1 · ?no_track=1 · notrack:true 는 게임 이벤트도 세지 않는다(이중 확인).
     · 잘못된 event·game_mode 는 400 bad_event / bad_mode, 모르는 entry 는 무시(opens 는 셈).
     · 응답 game 객체는 항상 모든 키가 0 기본값으로 있고, 재배포 리셋을 note 에 밝힌다.
  2) 화면(index.html)
     · GA4 는 window.gtag('event', name, {game_mode, entry}), 서버는 track() 경유 /api/track(keepalive/beacon).
     · 통계 제외(?qa=1·?no_track=1·?my=1 저장)면 gameTrack 이 즉시 빠져나간다.
     · 게임 시트 열기(game_open, entry auto/hook/button/duel_link) · 판 시작 · 실제 매매 · 판 종료 지점 연결.
  3) quickjs 로 track()/gameTrack() 실제 실행 — 보내는 본문·gtag 인자·제외 동작 확인.
  4) repos/ai-chart 와 web-chart 동일 동기화.

    python3 -m pytest tests/test_game_analytics.py -q
"""
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

try:
    import quickjs
except Exception:                                       # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="game-analytics-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")
sys.path.insert(0, REPO)

A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()

GAME_KEYS = ("unique_openers", "unique_players", "opens", "starts", "trades", "finishes", "entries")
MODES = ("ai", "surv", "duel", "mil")
ENTRIES = ("auto", "hook", "button", "duel_link")


def fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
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


# ── 1. 서버 ──────────────────────────────────────────────────────────────
class GameStatsServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="game-analytics-srv-")
        A.STATS_PATH = os.path.join(self.tmp, "stats.json")
        self.c = A.app.test_client()
        self.ip = [0]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, body, ip="203.0.113.10", ua="TestBrowser/1.0", query=""):
        return self.c.post("/api/track" + query, json=body,
                           headers={"X-Forwarded-For": ip, "User-Agent": ua})

    def stats(self):
        r = self.c.get("/api/stats")
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def test_default_game_object_has_all_zero_keys(self):
        g = self.stats()["game"]
        self.assertEqual(set(g.keys()), set(GAME_KEYS))
        self.assertEqual(g["unique_openers"], 0)
        self.assertEqual(g["unique_players"], 0)
        self.assertEqual(g["opens"], 0)
        self.assertEqual(g["starts"], {m: 0 for m in MODES})
        self.assertEqual(g["trades"], {m: 0 for m in MODES})
        self.assertEqual(g["finishes"], {m: 0 for m in MODES})
        self.assertEqual(g["entries"], {e: 0 for e in ENTRIES})

    def test_game_open_counts_entries_and_unique_openers(self):
        for entry, mode in (("auto", "ai"), ("hook", "ai"), ("button", "surv"), ("duel_link", "duel")):
            r = self.post({"event": "game_open", "game_mode": mode, "entry": entry})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertTrue(r.get_json().get("ok"))
        g = self.stats()["game"]
        self.assertEqual(g["opens"], 4)
        self.assertEqual(g["unique_openers"], 1)          # 같은 IP·UA = 같은 익명 방문자
        self.assertEqual(g["entries"], {"auto": 1, "hook": 1, "button": 1, "duel_link": 1})
        # 다른 사람(IP·UA 다름)이 열면 고유 인원이 는다
        self.post({"event": "game_open", "game_mode": "ai", "entry": "button"}, ip="198.51.100.7", ua="Other/9")
        g = self.stats()["game"]
        self.assertEqual(g["opens"], 5)
        self.assertEqual(g["unique_openers"], 2)
        self.assertEqual(g["entries"]["button"], 2)

    def test_starts_trades_finishes_per_mode_and_unique_players(self):
        self.post({"event": "game_open", "game_mode": "ai", "entry": "button"})
        self.post({"event": "game_start", "game_mode": "ai"})
        self.post({"event": "game_start", "game_mode": "ai"})          # 같은 사람 두 판 → 고유는 1
        self.post({"event": "game_trade", "game_mode": "ai"})
        self.post({"event": "game_finish", "game_mode": "ai"})
        self.post({"event": "game_start", "game_mode": "surv"}, ip="198.51.100.20")
        self.post({"event": "game_trade", "game_mode": "mil"}, ip="198.51.100.30")
        self.post({"event": "game_finish", "game_mode": "mil"}, ip="198.51.100.30")
        self.post({"event": "game_start", "game_mode": "duel"}, ip="198.51.100.40")
        self.post({"event": "game_finish", "game_mode": "duel"}, ip="198.51.100.40")
        self.post({"event": "game_finish", "game_mode": "surv"}, ip="198.51.100.20")
        g = self.stats()["game"]
        self.assertEqual(g["starts"], {"ai": 2, "surv": 1, "duel": 1, "mil": 0})
        self.assertEqual(g["trades"], {"ai": 1, "surv": 0, "duel": 0, "mil": 1})
        self.assertEqual(g["finishes"], {"ai": 1, "surv": 1, "duel": 1, "mil": 1})
        # 연 사람(1)보다 판을 시작·매매한 사람(4: ip10·20·30·40)이 따로 센다
        self.assertEqual(g["unique_openers"], 1)
        self.assertEqual(g["unique_players"], 4)

    def test_game_events_do_not_pollute_visit_pv_uv_sources(self):
        self.post({"event": "game_open", "game_mode": "ai", "entry": "auto"})
        self.post({"event": "game_start", "game_mode": "ai"})
        self.post({"event": "game_trade", "game_mode": "ai"})
        self.post({"event": "game_finish", "game_mode": "ai"})
        s = self.stats()
        self.assertEqual(s["pv"], 0)
        self.assertEqual(s["uv"], 0)
        self.assertEqual(s["sources"], {})
        self.assertEqual(s["game"]["opens"], 1)
        # 일반 방문은 그대로 pv·uv·sources 에만 쌓인다
        self.post({"event": "visit", "ref": "blog"})
        s = self.stats()
        self.assertEqual(s["pv"], 1)
        self.assertEqual(s["uv"], 1)
        self.assertEqual(s["sources"].get("blog"), 1)
        self.assertEqual(s["game"]["opens"], 1)

    def test_qa_and_no_track_skip_game_events(self):
        self.post({"event": "game_open", "game_mode": "ai", "entry": "auto"}, query="?qa=1")
        r = self.post({"event": "game_start", "game_mode": "ai"}, query="?no_track=1")
        self.assertTrue(r.get_json().get("skipped"))
        self.post({"event": "game_trade", "game_mode": "mil", "notrack": True})
        g = self.stats()["game"]
        self.assertEqual(g["opens"], 0)
        self.assertEqual(g["unique_openers"], 0)
        self.assertEqual(g["unique_players"], 0)
        self.assertEqual(sum(g["starts"].values()), 0)
        self.assertEqual(sum(g["trades"].values()), 0)

    def test_bad_event_and_bad_mode_are_rejected(self):
        self.assertEqual(self.post({"event": "game_boo", "game_mode": "ai"}).status_code, 400)
        self.assertEqual(self.post({"event": "boom"}).status_code, 400)
        r = self.post({"event": "game_start", "game_mode": "poker"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json().get("error"), "bad_mode")
        r = self.post({"event": "game_open"})             # game_mode 없음 → 거부
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json().get("error"), "bad_mode")
        self.assertEqual(self.stats()["game"]["opens"], 0)
        self.assertEqual(self.stats()["game"]["unique_players"], 0)

    def test_unknown_entry_is_ignored_but_open_still_counts(self):
        r = self.post({"event": "game_open", "game_mode": "ai", "entry": "popup<script>"})
        self.assertEqual(r.status_code, 200)
        g = self.stats()["game"]
        self.assertEqual(g["opens"], 1)
        self.assertEqual(g["entries"], {e: 0 for e in ENTRIES})
        # entry 없이 열어도 opens 는 센다
        self.post({"event": "game_open", "game_mode": "surv"})
        self.assertEqual(self.stats()["game"]["opens"], 2)

    def test_response_is_anonymous_numbers_only_and_note_is_honest(self):
        self.post({"event": "game_open", "game_mode": "ai", "entry": "button"})
        s = self.stats()
        text = json.dumps(s, ensure_ascii=False)
        self.assertNotIn("203.0.113.10", text)          # IP 원문 없음
        self.assertNotIn("TestBrowser", text)           # UA 원문 없음
        self.assertNotIn("uv_open", s["game"])          # 해시 집합은 밖으로 내보내지 않는다
        self.assertNotIn("uv_play", s["game"])
        self.assertIn("게임(game)", s["note"])
        self.assertIn("0부터 다시", s["note"])
        # 파일에도 IP·UA 원문은 없다(해시만)
        raw = open(A.STATS_PATH, encoding="utf-8").read()
        self.assertNotIn("203.0.113.10", raw)
        self.assertNotIn("TestBrowser", raw)


# ── 2. 화면(index.html) 정적 검사 ─────────────────────────────────────────
class GameAnalyticsHtmlTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML

    def test_game_track_uses_track_and_respects_notrack(self):
        fn = fn_body(self.html, "gameTrack")
        guard = fn.index("if (window.CC_NOTRACK) return;")
        self.assertLess(guard, fn.index("track("))
        for name in ("game_open", "game_start", "game_trade", "game_finish"):
            self.assertIn("'" + name + "'", fn)
        for mode in MODES:
            self.assertIn("'" + mode + "'", fn)
        self.assertIn("track(name, null, { game_mode: m, entry: e })", fn)

    def test_gtag_sends_game_mode_and_entry(self):
        fn = fn_body(self.html, "track")
        self.assertIn("window.gtag('event', ev, extra)", fn)
        guard = fn.index("if (window.CC_NOTRACK) return;")
        self.assertLess(guard, fn.index("window.gtag("))
        self.assertLess(guard, fn.index("'/api/track'"))
        # 게임 이벤트도 기존 /api/track 두 경로(sendBeacon·fetch keepalive)만 쓴다 — 새 직접 호출 없음
        self.assertEqual(self.html.count("'/api/track'"), 2)
        self.assertIn("keepalive: true", fn)
        self.assertIn("sendBeacon('/api/track'", fn)

    def test_open_sheet_emits_game_open_with_entry(self):
        osb = fn_body(self.html, "openSheet")
        self.assertIn("if (id === 'sheet-battle')", osb)
        self.assertIn("gameTrack('game_open'", osb)
        self.assertIn("GAME_ENTRY || 'button'", osb)
        # 진입 경로 4가지가 실제 호출부에 있다
        self.assertIn("GAME_ENTRY = 'auto';", self.html)                 # 게임 홍보 링크 자동 오픈
        self.assertIn("if (GAME_ENTRY !== 'auto') GAME_ENTRY = 'hook';", self.html)   # 첫 방문 카드
        self.assertIn("openSheet('sheet-battle', 'duel_link')", self.html)               # ?duel= 초대
        # 상단 🎮·하단 ⚔️ 버튼은 entry 없이 openSheet('sheet-battle') → 기본 'button'
        self.assertIn("openSheet('sheet-battle')", self.html)

    def test_game_start_trade_finish_wired_for_all_modes(self):
        # 시작
        self.assertIn("gameTrack('game_start', 'ai')", fn_body(self.html, "btStart"))
        self.assertIn("gameTrack('game_start', 'surv')", fn_body(self.html, "svStart"))
        self.assertIn("gameTrack('game_start', 'mil')", fn_body(self.html, "mvStart"))
        self.assertEqual(fn_body(self.html, "duCreate").count("gameTrack('game_start', 'duel')"), 1)
        self.assertEqual(fn_body(self.html, "duJoinGo").count("gameTrack('game_start', 'duel')"), 1)
        # 실제 매매 진입 — 모든 조기 반환 뒤에만 온다
        be = fn_body(self.html, "btEnter")
        self.assertIn("gameTrack('game_trade', BT.mode)", be)
        self.assertLess(be.index("BT.pos.push("), be.index("gameTrack('game_trade', BT.mode)"))
        self.assertLess(be.index("gameTrack('game_trade', BT.mode)"), be.rindex("toast("))
        se = fn_body(self.html, "svEnter")
        self.assertIn("gameTrack('game_trade', 'surv')", se)
        self.assertLess(se.index("SV.pos = {"), se.index("gameTrack('game_trade', 'surv')"))
        me = fn_body(self.html, "mvEnter")
        self.assertIn("gameTrack('game_trade', 'mil')", me)
        self.assertLess(me.index("BT.pos.push("), me.index("gameTrack('game_trade', 'mil')"))
        # 종료·파산·중간 마감
        self.assertEqual(fn_body(self.html, "btFinish").count("gameTrack('game_finish'"), 1)
        self.assertIn("if (!wasDone) gameTrack('game_finish', BT.mode)", fn_body(self.html, "btFinish"))
        self.assertIn("gameTrack('game_finish', 'surv')", fn_body(self.html, "svFinish"))
        self.assertIn("gameTrack('game_finish', 'mil')", fn_body(self.html, "mvFinish"))
        self.assertIn("gameTrack('game_finish', 'mil')", fn_body(self.html, "mvBust"))
        self.assertIn("if (!wasDone) gameTrack('game_finish', 'duel')", fn_body(self.html, "duFinish"))
        self.assertIn("if (!wasDone) gameTrack('game_finish', 'duel')", fn_body(self.html, "duStopMine"))


    def test_open_sheet_second_param_entry_fixed(self):
        # 2026-12-20 버그: openSheet(id) 가 둘째 인자 entry 를 받지 않아 ReferenceError →
        # gameTrack('game_open') 이 조용히 빠져 opens·entries·unique_openers 가 0 이었다.
        self.assertRegex(self.html, r"function\s+openSheet\s*\(\s*id\s*,\s*entry\s*\)")
        osb = fn_body(self.html, "openSheet")
        self.assertIn("var ge = entry || GAME_ENTRY || 'button';", osb)
        self.assertIn("GAME_ENTRY = '';", osb)
        self.assertIn("gameTrack('game_open'", osb)
        self.assertIn("openSheet('sheet-battle', 'duel_link')", self.html)


# ── 2b. 🎯 게임 '다음 행동 연결' 버튼 (2026-12-20) ─────────────────────────
class GameNextActionHtmlTest(unittest.TestCase):
    def test_next_action_bar_has_three_buttons(self):
        fn = fn_body(HTML, "gNextHTML")
        for act in ("other_mode", "autodraw", "alert"):
            self.assertIn('data-gnext="' + act + '"', fn)
        self.assertIn("알림 걸기", fn)
        # 다른 게임 한 판 라벨(모드별)과 5개 언어 t(...) 인자
        tg = fn_body(HTML, "gNextTarget")
        for label in ("10분 100배", "AI와 대결", "$1→$1M", "10-min 100×", "10分100倍", "10分鐘100倍", "10 min a 100×"):
            self.assertIn(label, tg)
        # 5개 언어 t(...) 인자 — 각 버튼 문구가 5개 언어로 들어 있다
        self.assertIn("'Set alert'", fn)
        self.assertIn("'アラート設定'", fn)
        self.assertIn("'設定通知'", fn)
        self.assertIn("'Crear alerta'", fn)
        self.assertIn("'Auto-draw '", fn)
        self.assertIn("자동작도", fn)
        self.assertIn("自動描画", fn)
        self.assertIn("自動畫線", fn)
        self.assertIn("'Auto-dibujo '", fn)

    def test_next_action_wired_in_all_modes_progress_and_result(self):
        # 2026-12-21 대표님: "ai대결, 자동작도 알림걸기도 없애줘" — 다음 행동 버튼 줄을 모든 게임 화면에서 제거.
        # (함수 정의 gNextHTML 은 남겨 두되 어느 게임 화면도 더 이상 부르지 않는다.)
        for name in ("btMainHTML", "svMainHTML", "mvMainHTML", "duMainHTML",
                     "btResultHTML", "svResultHTML", "mvResultHTML", "duResultHTML", "duEndedHTML"):
            self.assertEqual(fn_body(HTML, name).count("gNextHTML()"), 0, name)
        self.assertEqual(HTML.count("+= gNextHTML()"), 0)
        self.assertNotIn("if (!BT.done) h += gNextHTML();", HTML)
        self.assertNotIn("if (!SV.done) h += gNextHTML();", HTML)

    def test_next_action_click_handler_and_tracking(self):
        self.assertIn("tgt.closest('[data-gnext]')", fn_body(HTML, "btBind"))
        self.assertIn("gNextTap(el.getAttribute('data-gnext')", fn_body(HTML, "btBind"))
        tap = fn_body(HTML, "gNextTap")
        for act in ("other_mode", "autodraw", "alert"):
            self.assertIn("gameNextTrack('" + act + "')", tap)
        self.assertIn("btSwitchMode(to)", tap)
        self.assertIn("closeSheets();", tap)
        self.assertIn("openAutoSheet()", tap)
        self.assertIn("openAlertSheet(null)", tap)
        self.assertIn("AUTO.on = true", tap)
        self.assertIn("AL.tab = 'rsi'", tap)
        # GA4 game_next_action — 통계 제외 가드 뒤에 gtag, action 파라미터
        nt = fn_body(HTML, "gameNextTrack")
        guard = nt.index("if (window.CC_NOTRACK) return;")
        self.assertLess(guard, nt.index("window.gtag('event', 'game_next_action', { action: action })"))
        self.assertIn("action !== 'other_mode' && action !== 'autodraw' && action !== 'alert'", nt)


# ── 3. quickjs — track()/gameTrack() 실제 실행 ─────────────────────────────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class GameTrackJsTest(unittest.TestCase):
    def ctx(self, notrack=""):
        ctx = quickjs.Context()
        base = (
            "var SENT = [], G4 = [];\n"
            "var window = { CC_NOTRACK: %s, gtag: function () { G4.push(Array.prototype.slice.call(arguments)); } };\n"
            "var navigator = { sendBeacon: function (url, blob) { SENT.push([url, String(blob.__body)]); return true; } };\n"
            "function Blob(parts, opt) { this.__body = (parts || []).join(''); }\n"
            "var fetch = function () { return { catch: function () {} }; };\n"
        ) % json.dumps(notrack)
        ctx.eval(base + fn_body(HTML, "track") + "\n" + fn_body(HTML, "gameTrack"))
        return ctx

    def test_game_open_sends_gtag_params_and_beacon_body(self):
        ctx = self.ctx()
        ctx.eval("gameTrack('game_open', 'surv', 'hook')")
        sent = json.loads(ctx.eval("JSON.stringify(SENT)"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "/api/track")
        self.assertEqual(json.loads(sent[0][1]), {"event": "game_open", "game_mode": "surv", "entry": "hook"})
        g4 = json.loads(ctx.eval("JSON.stringify(G4)"))
        self.assertEqual(g4[0][0], "event")
        self.assertEqual(g4[0][1], "game_open")
        self.assertEqual(g4[0][2], {"game_mode": "surv", "entry": "hook"})

    def test_mode_falls_back_to_ai_and_entry_is_sanitized(self):
        ctx = self.ctx()
        ctx.eval("gameTrack('game_start', 'poker', 'bad entry')")
        sent = json.loads(ctx.eval("JSON.stringify(SENT)"))
        self.assertEqual(json.loads(sent[0][1]), {"event": "game_start", "game_mode": "ai", "entry": ""})
        ctx2 = self.ctx()
        ctx2.eval("gameTrack('game_open', 'mil', 'popup')")
        sent2 = json.loads(ctx2.eval("JSON.stringify(SENT)"))
        self.assertEqual(json.loads(sent2[0][1])["entry"], "")

    def test_unknown_event_is_not_sent(self):
        ctx = self.ctx()
        ctx.eval("gameTrack('visit', 'ai', '')")
        ctx.eval("gameTrack('boom', 'ai', '')")
        self.assertEqual(ctx.eval("SENT.length"), 0)
        self.assertEqual(ctx.eval("G4.length"), 0)

    def test_notrack_blocks_everything(self):
        for flag in ("qa", "my"):
            ctx = self.ctx(notrack=flag)
            ctx.eval("gameTrack('game_open', 'ai', 'auto')")
            ctx.eval("gameTrack('game_start', 'ai', '')")
            self.assertEqual(ctx.eval("SENT.length"), 0, flag)
            self.assertEqual(ctx.eval("G4.length"), 0, flag)

    def test_regular_visit_has_no_game_params(self):
        ctx = self.ctx()
        ctx.eval("track('visit', 'blog')")
        sent = json.loads(ctx.eval("JSON.stringify(SENT)"))
        self.assertEqual(json.loads(sent[0][1]), {"event": "visit", "ref": "blog"})
        g4 = json.loads(ctx.eval("JSON.stringify(G4)"))
        # 방문은 GA 의 page_view 가 세므로 gtag 이벤트를 따로 보내지 않는다(예전 그대로)
        self.assertEqual(g4, [])


# ── 3b. quickjs — openSheet() 실제 실행(2026-12-20 game_open 누락 회귀) ──────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class OpenSheetGameOpenJsTest(unittest.TestCase):
    def ctx(self):
        ctx = quickjs.Context()
        base = (
            "var OPENED = [], GAME_ENTRY = '', BT = { mode: 'surv' };\n"
            "function gameTrack(name, mode, entry) { OPENED.push([name, mode, entry]); }\n"
            "function closeSheets() {}\n"
            "function ghMarkSeen() {}\n"
            "function ghHide() {}\n"
            "function resetSheetDrag() {}\n"
            "function $(id) { return { classList: { add: function () {}, remove: function () {}, toggle: function () {} } }; }\n"
            "var document = { documentElement: { setAttribute: function () {}, removeAttribute: function () {}, hasAttribute: function () { return false; } }, body: { dataset: {} } };\n"
            "var el = { scrim: { style: {}, classList: { add: function () {}, remove: function () {}, toggle: function () {} } } };\n"
        )
        ctx.eval(base + fn_body(HTML, "openSheet"))
        return ctx

    def opened(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(OPENED)"))

    def test_auto_open_counts_with_entry_auto(self):
        ctx = self.ctx()
        ctx.eval("GAME_ENTRY = 'auto'; openSheet('sheet-battle');")
        self.assertEqual(self.opened(ctx), [["game_open", "surv", "auto"]])
        self.assertEqual(ctx.eval("GAME_ENTRY"), "")          # 한 번 쓰고 비운다

    def test_hook_button_and_duel_link_entries(self):
        ctx = self.ctx()
        ctx.eval("GAME_ENTRY = 'hook'; openSheet('sheet-battle');")
        ctx.eval("GAME_ENTRY = ''; openSheet('sheet-battle');")
        ctx.eval("openSheet('sheet-battle', 'duel_link');")
        ctx.eval("openSheet('sheet-other');")                  # 다른 시트는 세지 않는다
        self.assertEqual(self.opened(ctx), [
            ["game_open", "surv", "hook"],
            ["game_open", "surv", "button"],
            ["game_open", "surv", "duel_link"],
        ])

    def test_mode_is_tracked_tab(self):
        ctx = self.ctx()
        ctx.eval("BT.mode = 'mil'; GAME_ENTRY = ''; openSheet('sheet-battle');")
        ctx.eval("BT.mode = 'mil'; openSheet('sheet-battle', 'duel_link');")
        self.assertEqual(self.opened(ctx)[0], ["game_open", "mil", "button"])
        self.assertEqual(self.opened(ctx)[1], ["game_open", "mil", "duel_link"])


# ── 3c. quickjs — 다음 행동 연결(gNext*) 실제 실행 ──────────────────────────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class GameNextActionJsTest(unittest.TestCase):
    def ctx(self, notrack=""):
        ctx = quickjs.Context()
        base = (
            "var SENT = [], G4 = [];\n"
            "var window = { CC_NOTRACK: %s, gtag: function () { G4.push(Array.prototype.slice.call(arguments)); } };\n"
            "var GAME_ENTRY = '', BT = { mode: 'ai' }, SV = {}, S = { market: 'OKX:BTC-USDT', tf: '15m' };\n"
            "function t(ko) { return ko; }\n"
            "function esc(s) { return String(s); }\n"
            "function btBase(m) { return String(m || '').split(':').pop().replace(/[-_](USDT|USDC|USD|KRW)$/, '').replace(/^(USDT|USDC)[-_]/, ''); }\n"
        ) % json.dumps(notrack)
        js = (fn_body(HTML, "gameNextTrack") + "\n" + fn_body(HTML, "gNextTarget") + "\n" +
              fn_body(HTML, "gNextCoin") + "\n" + fn_body(HTML, "gNextCoinName") + "\n" +
              fn_body(HTML, "gNextHTML"))
        ctx.eval(base + js)
        return ctx

    def test_track_sends_gtag_game_next_action_only(self):
        ctx = self.ctx()
        ctx.eval("gameNextTrack('other_mode'); gameNextTrack('autodraw'); gameNextTrack('alert');")
        ctx.eval("gameNextTrack('boom'); gameNextTrack('');")
        g4 = json.loads(ctx.eval("JSON.stringify(G4)"))
        self.assertEqual([g[1] for g in g4], ["game_next_action", "game_next_action", "game_next_action"])
        self.assertEqual([g[2]["action"] for g in g4], ["other_mode", "autodraw", "alert"])
        self.assertEqual(g4[0][0], "event")
        self.assertEqual(ctx.eval("SENT.length"), 0)          # /api/track(서버 집계)는 건드리지 않는다

    def test_notrack_blocks_game_next_action(self):
        for flag in ("qa", "my"):
            ctx = self.ctx(notrack=flag)
            ctx.eval("gameNextTrack('autodraw'); gameNextTrack('alert'); gameNextTrack('other_mode');")
            self.assertEqual(ctx.eval("G4.length"), 0, flag)

    def test_target_cycle(self):
        ctx = self.ctx()
        res = json.loads(ctx.eval("JSON.stringify([gNextTarget('ai').m, gNextTarget('surv').m, gNextTarget('mil').m, gNextTarget('duel').m])"))
        self.assertEqual(res, ["surv", "mil", "ai", "ai"])
        self.assertEqual(json.loads(ctx.eval("JSON.stringify([gNextTarget('ai').icon, gNextTarget('surv').icon, gNextTarget('mil').icon])")),
                         ["🔥", "💰", "⚔️"])

    def test_html_three_buttons_use_last_traded_coin(self):
        ctx = self.ctx()
        ctx.eval("BT.mode = 'ai'; BT.pos = []; BT.closed = [{ m: 'OKX:ETH-USDT' }, { m: 'OKX:SOL-USDT' }];")
        out = ctx.eval("gNextHTML()")
        self.assertIn('data-gnext="other_mode" data-gnext-mode="surv"', out)
        self.assertIn('data-gnext="autodraw"', out)
        self.assertIn('data-gnext="alert"', out)
        self.assertIn('SOL 자동작도', out)                     # 방금 거래한 종목
        self.assertIn('>10분 100배<', out)
        self.assertIn('>알림 걸기<', out)
        # 포지션이 열려 있으면 그 종목
        ctx.eval("BT.pos = [{ m: 'OKX:XRP-USDT' }]; BT.closed = [{ m: 'OKX:SOL-USDT' }];")
        self.assertIn('XRP 자동작도', ctx.eval("gNextHTML()"))
        # 거래가 없으면 지금 차트 종목
        ctx.eval("BT.pos = []; BT.closed = []; SV = {};")
        self.assertIn('BTC 자동작도', ctx.eval("gNextHTML()"))
        # 생존 모드에서는 SV 기준
        ctx.eval("BT.mode = 'surv'; BT.pos = [{ m: 'OKX:BTC-USDT' }]; SV = { pos: { m: 'OKX:DOGE-USDT' }, closed: [] };")
        self.assertIn('DOGE 자동작도', ctx.eval("gNextHTML()"))
        # BTCUSDT 처럼 붙여 쓴 종목 코드도 짧은 이름(BTC)으로
        ctx.eval("BT.mode = 'ai'; BT.pos = []; BT.closed = []; SV = {}; S.market = 'BTCUSDT';")
        self.assertIn('BTC 자동작도', ctx.eval("gNextHTML()"))
        self.assertNotIn('BTCUSDT', ctx.eval("gNextHTML()"))


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class GameNextTapJsTest(unittest.TestCase):
    def ctx(self):
        ctx = quickjs.Context()
        base = (
            "var LOG = [], BT = { mode: 'ai', pos: [{ m: 'OKX:ETH-USDT' }], closed: [] }, SV = {}, S = { market: 'OKX:BTC-USDT', tf: '15m' };\n"
            "var AUTO = { on: false }, AL = { tab: 'line' }, COND = { rsi: { dir: 'below' } };\n"
            "function gameNextTrack(a) { LOG.push('track:' + a); }\n"
            "function btSwitchMode(m) { LOG.push('mode:' + m); BT.mode = m; }\n"
            "function closeSheets() { LOG.push('close'); }\n"
            "function focusCoin(m, tf) { LOG.push('focus:' + m); S.market = m; }\n"
            "function autoChanged(fromSw) { LOG.push('auto:' + fromSw); }\n"
            "function openAutoSheet() { LOG.push('openAuto'); }\n"
            "function openAlertSheet(id) { LOG.push('openAlert:' + id); }\n"
            "function $(id) { return { scrollTop: 50 }; }\n"
            "function setTimeout(fn) { fn(); return 1; }\n"
            "function t(ko) { return ko; }\nfunction esc(s) { return String(s); }\n"
            "function btBase(m) { return String(m || '').split(':').pop().replace(/-(USDT|USD|KRW)$/, ''); }\n"
        )
        js = "\n".join(fn_body(HTML, n) for n in ("gNextTarget", "gNextCoin", "gNextCoinName", "gNextFocus", "gNextTap"))
        ctx.eval(base + js)
        return ctx

    def log(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(LOG)"))

    def test_other_mode_switches_tab(self):
        ctx = self.ctx()
        ctx.eval("BT.mode = 'ai'; gNextTap('other_mode', 'surv');")
        self.assertEqual(self.log(ctx), ["track:other_mode", "mode:surv"])
        ctx2 = self.ctx()
        ctx2.eval("BT.mode = 'surv'; gNextTap('other_mode', '');")
        self.assertEqual(self.log(ctx2), ["track:other_mode", "mode:mil"])
        ctx3 = self.ctx()
        ctx3.eval("BT.mode = 'mil'; gNextTap('other_mode', 'mil');")   # 같은 모드면 다음 모드로
        self.assertEqual(self.log(ctx3), ["track:other_mode", "mode:ai"])

    def test_autodraw_closes_game_focuses_coin_turns_on_and_opens_sheet(self):
        ctx = self.ctx()
        ctx.eval("BT.mode = 'ai'; gNextTap('autodraw', '');")
        log = self.log(ctx)
        self.assertEqual(log, ["track:autodraw", "close", "focus:OKX:ETH-USDT", "auto:true", "openAuto"])
        self.assertEqual(ctx.eval("AUTO.on ? 1 : 0"), 1)
        # 이미 켜져 있으면 다시 켜지 않는다
        ctx2 = self.ctx()
        ctx2.eval("AUTO.on = true; gNextTap('autodraw', '');")
        self.assertNotIn("auto:true", self.log(ctx2))
        self.assertIn("openAuto", self.log(ctx2))

    def test_alert_opens_telegram_condition_sheet_for_coin(self):
        ctx = self.ctx()
        ctx.eval("BT.mode = 'ai'; gNextTap('alert', '');")
        log = self.log(ctx)
        self.assertEqual(log, ["track:alert", "close", "focus:OKX:ETH-USDT", "openAlert:null"])
        self.assertEqual(ctx.eval("AL.tab"), "rsi")
        self.assertEqual(ctx.eval("AL.cdir"), "below")
        # 이미 그 종목 차트면 focusCoin 을 부르지 않는다
        ctx2 = self.ctx()
        ctx2.eval("BT.pos = []; S.market = 'OKX:BTC-USDT'; gNextTap('alert', '');")
        self.assertEqual(self.log(ctx2), ["track:alert", "close", "openAlert:null"])


# ── 4. 배포 동기화 ────────────────────────────────────────────────────────
class GameAnalyticsDeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/ 사본이 없는 환경")
        with open(INDEX, encoding="utf-8") as a, open(WEB_INDEX, encoding="utf-8") as b:
            self.assertEqual(a.read(), b.read(), "web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요")
        wa = os.path.join(REPO, "..", "..", "web-chart", "app.py")
        if os.path.exists(wa):
            with open(os.path.join(REPO, "app.py"), encoding="utf-8") as a, open(wa, encoding="utf-8") as b:
                self.assertEqual(a.read(), b.read(), "web-chart/app.py 를 repos/ai-chart 와 맞춰 주세요")


if __name__ == "__main__":
    unittest.main()
