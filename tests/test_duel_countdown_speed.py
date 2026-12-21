"""⏱️ 친구 대결 '방 만들기' 3→2→1 카운트다운·응답 속도 개선 회귀 테스트 (2026-12-21).

    python3 -m pytest tests/test_duel_countdown_speed.py -q

검사하는 것
  · 서버 — 방 만들기 응답은 Gist 올리기를 DUEL_CREATE_WAIT 만큼만 기다리고 빨리 돌아온다.
           남은 올리기는 짧게 사는 스레드가 마저 끝내 Gist 에 새 방이 들어간다.
           다른 올리기가 도는 중이면 4초를 기다리지 않고 again 표시만 남기고, 도는 올리기가
           끝난 직후 새 방까지 한 번 더 올라간다. 403 실패는 로그가 남고 다음 저장에서 다시 올린다.
           방 끝내기(force, quick 아님)는 예전처럼 응답 전에 올리기를 끝낸다.
  · 화면 — 버튼이 방 만드는 중… 3 → 2 → 1 → 거의 다 됐어요(5개 언어)로 이어지고,
           성공·실패·시트 닫기(언마운트)에서 clearInterval 로 타이머를 정리하고 버튼을 되돌린다.
           진행 바 CSS(.cd/.almost)와 시트가 열렸을 때 토스트를 시트 위로 올리는 처리.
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

_TMP = tempfile.mkdtemp(prefix="duel-cd-test-")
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


def fn_body(html, name):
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


class _Resp:
    def __init__(self, body=None, status=200):
        self._body = body or {}
        self.status_code = status
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %s" % self.status_code)


# ══════════════════════════════════════════════════════════════════════
# 1) 서버 — 방 만들기 응답은 빠르게, Gist 올리기는 짧은 스레드가 잇는다
# ══════════════════════════════════════════════════════════════════════
class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="duel-cd-case-")
        self.orig = {
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "DUEL_MAX_ROOMS": A.DUEL_MAX_ROOMS, "DUEL_MAX_PARTICIPANTS": A.DUEL_MAX_PARTICIPANTS,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
            "DUEL_CREATE_WAIT": A.DUEL_CREATE_WAIT,
        }
        A.DUEL_PATH = os.path.join(self.tmp, "duels.json")
        A.DUEL_LOCK_PATH = os.path.join(self.tmp, "duels.lock")
        A.ALERTS_BACKUP_GIST_ID = "gist-123"
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = "tok"
        A.ALERTS_BACKUP_OFF = False
        A._DUEL_HITS.clear()
        A._gist_backoff_clear()
        A._DUEL_BK.update({"restored": True, "pushed": 0, "okAt": 0, "err": "", "http": 0,
                           "kicked": 0, "busySkip": 0, "backoffSkip": 0, "saved": 0,
                           "seqSaved": 0, "seqPushed": 0,
                           "pushing": False, "again": False, "lastAt": 0.0})
        self.rl = mock.patch.object(A, "_duel_rate_ok", lambda *a, **k: True)
        self.rl.start()
        self.c = A.app.test_client()

    def tearDown(self):
        # 백그라운드 올리기 스레드가 남아 있으면 mock 이 걷히기 전에 끝나게 기다린다.
        for _ in range(100):
            if not A._DUEL_BK.get("pushing"):
                break
            time.sleep(0.03)
        A._DUEL_BK.update({"pushing": False, "again": False, "lastAt": 0.0})
        A._gist_backoff_clear()
        self.rl.stop()
        for k, v in self.orig.items():
            setattr(A, k, v)
        A._DUEL_HITS.clear()

    def post_create(self, **kw):
        body = {"mode": "solo", "durationMin": 60, "name": "종혁", "pid": "pid-host-1", "cid": "cid-cd-1"}
        body.update(kw)
        t0 = time.time()
        r = self.c.post("/api/duel/create", json=body)
        return r, time.time() - t0

    def wait_pushing_done(self, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and A._DUEL_BK.get("pushing"):
            time.sleep(0.02)
        self.assertFalse(A._DUEL_BK.get("pushing"), "올리기 스레드가 끝나야 한다")

    def pushed_rooms(self, payload):
        self.assertEqual(list(payload["files"].keys()), [A.DUEL_GIST_FILE])
        return json.loads(payload["files"][A.DUEL_GIST_FILE]["content"])["rooms"]


class FastCreateBackupTest(_Base):
    def test_create_returns_fast_and_background_thread_finishes_gist_push(self):
        patched = []
        done = threading.Event()

        def slow_patch(url, headers=None, timeout=None, json=None):
            time.sleep(0.6)                     # 라이브 Gist 왕복처럼 느린 올리기
            patched.append(json)
            done.set()
            return _Resp({"id": "gist-123"})

        with mock.patch.object(A.requests, "patch", slow_patch):
            r, dt = self.post_create()
            self.assertEqual(r.status_code, 200, r.data[:200])
            self.assertLess(dt, 0.5, "방 만들기 응답이 느린 Gist 올리기를 기다리지 않는다 (%.2fs)" % dt)
            rid = r.get_json()["room"]["id"]
            self.assertIn(rid, A._duel_read()["rooms"], "로컬 파일에는 응답 전에 이미 저장돼 있다")
            self.assertTrue(done.wait(3.0), "짧은 스레드가 Gist 로 마저 올려야 한다")
            self.wait_pushing_done()
        self.assertEqual(len(patched), 1)
        self.assertIn(rid, self.pushed_rooms(patched[0]))
        self.assertGreaterEqual(A._DUEL_BK.get("pushed"), 1)
        self.assertEqual(A._DUEL_BK.get("err"), "")

    def test_create_has_pushed_already_when_gist_is_quick(self):
        """Gist 가 바로 응답하면(테스트 mock·빠른 회선) 응답 시점에 이미 올라가 있다."""
        A.DUEL_CREATE_WAIT = 1.0
        patched = []

        def fast_patch(url, headers=None, timeout=None, json=None):
            patched.append(json)
            return _Resp({"id": "gist-123"})

        with mock.patch.object(A.requests, "patch", fast_patch):
            r, dt = self.post_create()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(patched), 1)
        self.assertIn(r.get_json()["room"]["id"], self.pushed_rooms(patched[0]))
        self.assertLess(dt, 0.9)

    def test_create_while_another_push_is_running_queues_followup_push(self):
        """다른 올리기가 도는 중이면 4초까지 기다리지 않고 again 만 남기고, 끝나면 새 방까지 올린다."""
        patched = []
        first_started = threading.Event()
        release = threading.Event()

        def blocking_patch(url, headers=None, timeout=None, json=None):
            patched.append(json)
            if len(patched) == 1:
                first_started.set()
                release.wait(4.0)
            return _Resp({"id": "gist-123"})

        with mock.patch.object(A.requests, "patch", blocking_patch):
            A._duel_kick(force=True, wait=0)              # 첫 올리기 — 빈 저장소를 올리는 중
            self.assertTrue(first_started.wait(1.0))
            r, dt = self.post_create(cid="cid-busy-1")
            self.assertEqual(r.status_code, 200, r.data[:200])
            self.assertLess(dt, 0.5, "도는 올리기를 기다리느라 응답이 늦어지면 안 된다 (%.2fs)" % dt)
            rid = r.get_json()["room"]["id"]
            self.assertFalse(release.is_set())
            release.set()                                # 첫 올리기 완료 → again 로 새 방까지 이어서 올린다
            end = time.time() + 3.0
            while time.time() < end and len(patched) < 2:
                time.sleep(0.02)
            self.wait_pushing_done()
        self.assertGreaterEqual(len(patched), 2, "again 로 한 번 더 올라가야 한다")
        self.assertNotIn(rid, self.pushed_rooms(patched[0]))
        self.assertIn(rid, self.pushed_rooms(patched[-1]))
        self.assertEqual(A._DUEL_BK.get("err"), "")

    def test_background_push_403_is_logged_and_next_save_retries(self):
        calls = []

        def failing_patch(url, headers=None, timeout=None, json=None):
            calls.append(json)
            return _Resp({}, status=403)

        with mock.patch.object(A.requests, "patch", failing_patch):
            r, dt = self.post_create(cid="cid-403-1")
            self.assertEqual(r.status_code, 200)
            self.assertLess(dt, 0.5)
            rid1 = r.get_json()["room"]["id"]
            self.wait_pushing_done()
        self.assertEqual(len(calls), 1, "403 은 재시도 대상이 아니다")
        self.assertEqual(A._DUEL_BK.get("err"), "http 403")
        self.assertEqual(A._DUEL_BK.get("http"), 403)
        self.assertIn("http 403", str(A._duel_state_read().get("err")))
        # 2026-12-22: 403 을 받으면 헤더(없으면 기본 60초)만큼 백오프 — 백오프 동안의 저장은 Gist 를 두드리지 않는다.
        self.assertGreater(A._gist_backoff_remaining(), 0)
        self.assertLessEqual(A._gist_backoff_remaining(), A.GIST_403_BACKOFF + 1)
        during = []
        with mock.patch.object(A.requests, "patch", lambda *a, **k: during.append(1) or _Resp({}, status=403)):
            r_skip, _ = self.post_create(cid="cid-403-backoff", pid="pid-host-3")
            self.assertEqual(r_skip.status_code, 200)
            self.wait_pushing_done()
        self.assertEqual(during, [], "403 백오프 중에는 push 를 건너뛴다")
        self.assertGreaterEqual(A._DUEL_BK.get("backoffSkip"), 1)
        # 백오프가 풀린 뒤(리셋 시각 경과) 다음 저장(방 만들기)에서 지금 저장소 전체(새 방 포함)를 다시 올린다
        A._gist_backoff_clear()
        ok = []

        def passing_patch(url, headers=None, timeout=None, json=None):
            ok.append(json)
            return _Resp({"id": "gist-123"})

        A._DUEL_BK["lastAt"] = 0.0
        with mock.patch.object(A.requests, "patch", passing_patch):
            r2, _ = self.post_create(cid="cid-403-2", pid="pid-host-2")
            self.assertEqual(r2.status_code, 200)
            rid2 = r2.get_json()["room"]["id"]
            self.wait_pushing_done()
        self.assertEqual(len(ok), 1)
        rooms = self.pushed_rooms(ok[0])
        self.assertIn(rid1, rooms)
        self.assertIn(rid2, rooms)
        self.assertEqual(A._DUEL_BK.get("err"), "")
        self.assertEqual(A._DUEL_BK.get("http"), 0)

    def test_end_still_waits_for_gist_push_before_responding(self):
        A.ALERTS_BACKUP_OFF = True
        A.ALERTS_BACKUP_TOKEN = ""
        r, _ = self.post_create(cid="cid-end-1")
        self.assertEqual(r.status_code, 200)
        rid = r.get_json()["room"]["id"]
        A.ALERTS_BACKUP_OFF = False
        A.ALERTS_BACKUP_TOKEN = "tok"
        A._DUEL_BK.update({"pushing": False, "again": False, "lastAt": 0.0, "err": ""})
        patched = []

        def slow_patch(url, headers=None, timeout=None, json=None):
            time.sleep(0.3)
            patched.append(json)
            return _Resp({"id": "gist-123"})

        with mock.patch.object(A.requests, "patch", slow_patch):
            t0 = time.time()
            r2 = self.c.post("/api/duel/%s/end" % rid, json={"pid": "pid-host-1"})
            dt = time.time() - t0
        self.assertEqual(r2.status_code, 200, r2.data[:200])
        self.assertGreaterEqual(dt, 0.28, "방 끝내기는 예전처럼 응답 전에 올리기를 끝낸다")
        self.assertEqual(len(patched), 1)
        self.assertTrue(self.pushed_rooms(patched[0])[rid].get("endedBy"))


# ══════════════════════════════════════════════════════════════════════
# 2) 화면 — 정적 검사(5개 언어·CSS·토스트·언마운트)
# ══════════════════════════════════════════════════════════════════════
class UiCountdownStaticTest(unittest.TestCase):
    def test_countdown_labels_in_five_languages(self):
        fn = fn_body(HTML, "duCreateLabel")
        # 단계 숫자가 붙는 문구와 3초 뒤 "거의 다 됐어요" 문구 모두 5개 언어
        for s in ("방 만드는 중… ", "Creating room… ", "部屋を作成中… ", "建立房間中… ", "Creando sala… "):
            self.assertIn(s, fn)
        for s in ("방 만드는 중… 거의 다 됐어요", "Creating room… Almost ready…",
                  "部屋を作成中… まもなく完了…", "建立房間中… 快完成了…", "Creando sala… Casi listo…"):
            self.assertIn(s, fn)
        # 비한국어 문구에 한글이 섞이지 않는다(en 포함 4개 언어)
        m = re.search(r"t\('방 만드는 중… 거의 다 됐어요', '([^']+)', '([^']+)', '([^']+)', '([^']+)'\)", fn)
        self.assertIsNotNone(m, "거의 다 됐어요 5개 언어 t(...) 호출을 찾지 못함")
        en, ja, tw, es = m.groups()
        self.assertEqual(en, "Creating room… Almost ready…")
        hangul = re.compile(r"[\uac00-\ud7a3]")
        for s in (en, ja, tw, es):
            self.assertIsNone(hangul.search(s), "비한국어 문구에 한글: %r" % s)
        m2 = re.search(r"t\('방 만드는 중… ', '([^']+)', '([^']+)', '([^']+)', '([^']+)'\)", fn)
        self.assertIsNotNone(m2)
        for s in m2.groups():
            self.assertIsNone(hangul.search(s), "비한국어 문구에 한글: %r" % s)

    def test_countdown_timer_and_unmount_cleanup_wired(self):
        busy = fn_body(HTML, "duCreateBusy")
        self.assertIn("setInterval(duCreateCdTick, 1000)", busy)
        self.assertIn("clearInterval(DU.cdTimer)", busy)
        tick = fn_body(HTML, "duCreateCdTick")
        self.assertIn("3 - Math.floor(elapsed / 1000)", tick)
        self.assertIn("duCreateBusy(false)", tick)
        self.assertIn("duCreateBusy(false)", fn_body(HTML, "duCreate"))     # 성공 시 정리
        self.assertIn("duCreateBusy(false)", fn_body(HTML, "duCreateFail"))  # 실패 시 정리
        close = HTML[HTML.index("function closeSheets()"):]
        close = close[:close.index("\n  }")]
        self.assertIn("duCreateBusy(false)", close)                          # 시트 닫기(언마운트)
        self.assertIn("DU.busy = false", close)
        lobby = fn_body(HTML, "duLobbyHTML")
        self.assertIn("duCreateBtnClass()", lobby)
        self.assertIn("duCreateLabel(DU.cdStep || 0)", lobby)
        cls = fn_body(HTML, "duCreateBtnClass")
        self.assertIn("almost", cls)
        self.assertIn("cd", cls)

    def test_progress_bar_and_breathing_css(self):
        self.assertIn(".bt-go.busy.cd::after", HTML)
        self.assertIn(".bt-go.busy.almost::after", HTML)
        self.assertIn("@keyframes duCdFill", HTML)
        self.assertIn("@keyframes duCdSlide", HTML)
        self.assertIn("@keyframes duCdBreathe", HTML)
        self.assertIn("prefers-reduced-motion", HTML)

    def test_toast_rises_above_open_sheet_and_stays_click_through(self):
        toast = fn_body(HTML, "toast")
        self.assertIn("getBoundingClientRect", toast)
        self.assertIn("dataset.sheet", toast)
        self.assertIn("el.toast.style.top", toast)
        self.assertIn("pointer-events:none", HTML[HTML.index(".toast{"):HTML.index(".toast{") + 400])


# ══════════════════════════════════════════════════════════════════════
# 3) quickjs — 버튼 3 → 2 → 1 → 거의 다 됐어요 & 성공·실패 정리 실행
# ══════════════════════════════════════════════════════════════════════
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class CountdownRunTest(unittest.TestCase):
    HARNESS = r"""
    var OUT = { fetches: [], toasts: [], entered: null, tracks: [], focus: null, scrolled: false, store: {},
                timers: [], cleared: [] };
    function mkClassList(el) {
      return { add: function (c) { el._cls[c] = 1; }, remove: function (c) { delete el._cls[c]; },
               toggle: function (c, on) { if (on) el._cls[c] = 1; else delete el._cls[c]; },
               contains: function (c) { return !!el._cls[c]; } };
    }
    function mkEl(id, value) {
      var e = { id: id, value: value || '', textContent: '', hidden: true, _cls: {}, attrs: {},
                setAttribute: function (k, v) { this.attrs[k] = v; }, getAttribute: function (k) { return this.attrs[k]; },
                focus: function () { OUT.focus = this.id; },
                scrollIntoView: function () { OUT.scrolled = true; } };
      e.classList = mkClassList(e);
      return e;
    }
    var ELS = { duName: mkEl('duName', ''), duTitle: mkEl('duTitle', ''), duStake: mkEl('duStake', ''),
                duNameErr: mkEl('duNameErr', ''), duCreateErr: mkEl('duCreateErr', ''),
                duCreate: mkEl('duCreate', '') };
    ELS.duCreate.textContent = '방 만들기';
    var $ = function (id) { return ELS[id] || null; };
    var t = function (ko) { return ko; };
    function toast(m) { OUT.toasts.push(m); }
    function lsRaw(k, d) { return (k in OUT.store) ? OUT.store[k] : d; }
    function lsRawSet(k, v) { OUT.store[k] = String(v); }
    function btStakeNorm(v) { return String(v || '').trim(); }
    function duPid() { return 'pidtest001'; }
    function gameTrack(a, b) { OUT.tracks.push([a, b]); }
    function duEnterRoom(room, pid, name, team) { OUT.entered = { room: room, pid: pid, name: name, team: team }; }
    var DU = { code: '', room: null, busy: false, busyAt: 0, cid: '', joinBusy: false, at: 0, syncAt: 0,
               syncBusy: false, form: null, join: null, pendingRoom: null, pollBusy: false, rBusy: false, sBusy: false,
               cdAt: 0, cdStep: 0, cdTimer: null, notFoundCode: '' };
    var window = {};
    var TIMER = { seq: 0, live: {} };
    var setInterval = function (fn, ms) { var id = ++TIMER.seq; TIMER.live[id] = { fn: fn, ms: ms }; OUT.timers.push([id, ms]); return id; };
    var clearInterval = function (id) { delete TIMER.live[id]; OUT.cleared.push(id); };
    var setTimeout = function () { return 0; };
    var clearTimeout = function () {};
    var RESP = null;
    function thenable(v, isErr) {
      return { then: function (f, g) { try { var nv = f ? f(v) : v; return nv && nv.then ? nv : thenable(nv, false); }
                                         catch (e) { return g ? thenable(g(e), true) : thenable(undefined, true); } },
               catch: function (g) { return isErr ? thenable(g(v), false) : thenable(v, false); } };
    }
    function fetch(url, opt) {
      OUT.fetches.push({ url: url, method: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null });
      var r = RESP;
      return thenable({ ok: r.status >= 200 && r.status < 300, status: r.status,
                        text: function () { return thenable(r.text, false); } }, false);
    }
    """
    FUNCS = ("duFormState", "duNameError", "duCreateLabel", "duCreateBtnClass", "duCreateCdTick",
             "duCreateBusy", "duCreateFail", "duErrMsg", "duFetch", "duCreate")

    def make_ctx(self):
        ctx = quickjs.Context()
        src = self.HARNESS + "\n" + "\n\n".join(fn_body(HTML, n) for n in self.FUNCS)
        ctx.eval(src)
        return ctx

    def state(self, ctx):
        return json.loads(ctx.eval("JSON.stringify({ text: ELS.duCreate.textContent, "
                                   "busy: ELS.duCreate.classList.contains('busy'), "
                                   "cd: ELS.duCreate.classList.contains('cd'), "
                                   "almost: ELS.duCreate.classList.contains('almost'), "
                                   "aria: ELS.duCreate.getAttribute('aria-busy'), "
                                   "step: DU.cdStep, timer: DU.cdTimer, "
                                   "timers: OUT.timers.length, cleared: OUT.cleared.slice() })"))

    def test_button_counts_3_2_1_then_almost_and_cleans_up(self):
        ctx = self.make_ctx()
        ctx.eval("DU.busy = true; duCreateBusy(true);")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만드는 중… 3")
        self.assertTrue(s["busy"]); self.assertTrue(s["cd"]); self.assertFalse(s["almost"])
        self.assertEqual(s["aria"], "true")
        self.assertEqual(s["timers"], 1)
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(OUT.timers[0])")), [1, 1000])
        self.assertEqual(s["timer"], 1)

        ctx.eval("DU.cdAt = Date.now() - 1000; TIMER.live[1].fn();")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만드는 중… 2")
        self.assertTrue(s["cd"]); self.assertFalse(s["almost"])

        ctx.eval("DU.cdAt = Date.now() - 2000; TIMER.live[1].fn();")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만드는 중… 1")
        self.assertTrue(s["cd"]); self.assertFalse(s["almost"])

        ctx.eval("DU.cdAt = Date.now() - 3000; TIMER.live[1].fn();")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만드는 중… 거의 다 됐어요")
        self.assertTrue(s["almost"]); self.assertFalse(s["cd"])

        ctx.eval("DU.cdAt = Date.now() - 5000; TIMER.live[1].fn();")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만드는 중… 거의 다 됐어요")
        self.assertEqual(s["timers"], 1, "타이머는 하나만 돌아야 한다")

        ctx.eval("duCreateBusy(false);")
        s = self.state(ctx)
        self.assertEqual(s["text"], "방 만들기")
        self.assertFalse(s["busy"]); self.assertFalse(s["cd"]); self.assertFalse(s["almost"])
        self.assertEqual(s["aria"], "false")
        self.assertEqual(s["cleared"], [1])
        self.assertEqual(s["timer"], None)
        self.assertEqual(s["step"], 0)

    def _form(self, ctx, resp):
        ctx.eval("ELS.duName.value = '종혁'; DU.form = { mode: 'solo', minutes: 60, amount: 60, unit: 'min', "
                 "title: '', name: '종혁', teamA: '', teamB: '', team: 'A', stake: '', nameErr: '', err: '' };")
        ctx.eval("RESP = %s;" % json.dumps(resp))

    def test_success_clears_interval_and_restores_button(self):
        ctx = self.make_ctx()
        room = {"ok": True, "room": {"id": "ABC123", "status": "waiting", "board": []}, "pid": "pidtest001", "isHost": True}
        self._form(ctx, {"status": 200, "text": json.dumps(room)})
        ctx.eval("duCreate();")
        out = json.loads(ctx.eval("JSON.stringify(OUT)"))
        s = self.state(ctx)
        self.assertEqual(out["entered"]["room"]["id"], "ABC123")
        self.assertEqual(s["cleared"], [1])
        self.assertEqual(s["text"], "방 만들기")
        self.assertFalse(s["busy"]); self.assertEqual(s["timer"], None)
        self.assertEqual(s["step"], 0)

    def test_error_clears_interval_and_restores_button(self):
        ctx = self.make_ctx()
        self._form(ctx, {"status": 429, "text": json.dumps({"ok": False, "error": "slow_down"})})
        ctx.eval("duCreate();")
        s = self.state(ctx)
        self.assertEqual(s["cleared"], [1])
        self.assertEqual(s["text"], "방 만들기")
        self.assertFalse(s["busy"]); self.assertEqual(s["timer"], None)
        self.assertTrue(any("잠깐 뒤에 다시 시도해 주세요" in m for m in json.loads(ctx.eval("JSON.stringify(OUT.toasts)"))))


if __name__ == "__main__":
    unittest.main()
