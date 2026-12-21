"""🚨 친구 대결 '방 만들기' 무반응 핫픽스 회귀 테스트 (2026-12-21).

    python3 -m pytest tests/test_duel_create_hotfix.py -q

검사하는 것
  · 서버 — 같은 요청 id(cid)를 다시 보내면 새 방을 또 만들지 않고 만든 방을 돌려준다(중복 방 0).
            다른 pid·다른 cid·끝난 방·10분 지난 방은 새 방을 만든다. cid 없는 예전 요청도 그대로 동작.
  · 화면 — 빈 닉네임으로 누르면 화면 아래 토스트만 띄우던 것을, 닉네임 칸 아래 오류 + 포커스 +
           입력칸 실제 값 읽기로 바꿨는지. 버튼에 '방 만드는 중…' 표시, 서버 오류를 폼 안에 남김.
  · 실행(quickjs) — duCreate 를 실제로 돌려 빈 닉네임·입력 누락·서버 503 응답 세 경우를 확인.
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

_TMP = tempfile.mkdtemp(prefix="duel-hotfix-test-")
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


# ══════════════════════════════════════════════════════════════════════
# 1) 서버 — cid 멱등성
# ══════════════════════════════════════════════════════════════════════
class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="duel-hotfix-case-")
        self.orig = {
            "DUEL_PATH": A.DUEL_PATH, "DUEL_LOCK_PATH": A.DUEL_LOCK_PATH,
            "DUEL_MAX_ROOMS": A.DUEL_MAX_ROOMS, "DUEL_MAX_PARTICIPANTS": A.DUEL_MAX_PARTICIPANTS,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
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

    def create(self, **kw):
        body = {"mode": "solo", "durationMin": 60, "name": "종혁", "pid": "pid-host-1", "cid": "cid-abc-1"}
        body.update(kw)
        r = self.c.post("/api/duel/create", json=body)
        self.assertEqual(r.status_code, 200, r.data[:300])
        return r.get_json()

    def rooms(self):
        return A._duel_read().get("rooms") or {}


class CidIdempotencyTest(_Base):
    def test_same_cid_returns_same_room_and_no_duplicate(self):
        j1 = self.create(cid="cid-abc-1", pid="pid-host-1", name="종혁")
        j2 = self.create(cid="cid-abc-1", pid="pid-host-1", name="종혁")
        self.assertFalse(j1.get("reused"))
        self.assertTrue(j2.get("reused"))
        self.assertEqual(j1["room"]["id"], j2["room"]["id"])
        self.assertEqual(len(self.rooms()), 1)
        self.assertEqual(j2["room"]["count"], 1)          # 참가자가 두 번 늘지 않는다
        self.assertTrue(j2["isHost"])
        self.assertEqual(j2["pid"], "pid-host-1")

    def test_retry_after_redeploy_style_gap_is_same_room(self):
        # 첫 요청이 방을 만든 뒤 응답만 늦게 도착한 상황 — 같은 cid 로 다시 보내면 그 방 그대로.
        j1 = self.create(cid="cid-xyz-9", pid="pid-host-2", name="소민")
        rid = j1["room"]["id"]
        for _ in range(3):
            j = self.create(cid="cid-xyz-9", pid="pid-host-2", name="소민")
            self.assertEqual(j["room"]["id"], rid)
        self.assertEqual(len(self.rooms()), 1)

    def test_different_cid_creates_new_room(self):
        j1 = self.create(cid="cid-1", pid="pid-host-1")
        j2 = self.create(cid="cid-2", pid="pid-host-1")
        self.assertNotEqual(j1["room"]["id"], j2["room"]["id"])
        self.assertEqual(len(self.rooms()), 2)

    def test_same_cid_other_pid_creates_new_room(self):
        j1 = self.create(cid="cid-shared", pid="pid-host-1")
        j2 = self.create(cid="cid-shared", pid="pid-other-2")
        self.assertNotEqual(j1["room"]["id"], j2["room"]["id"])
        self.assertFalse(j2.get("reused"))

    def test_no_cid_still_creates_each_time(self):
        j1 = self.create(cid="", pid="pid-host-1")
        j2 = self.create(cid="", pid="pid-host-1")
        self.assertNotEqual(j1["room"]["id"], j2["room"]["id"])

    def test_cid_not_reused_after_room_ended(self):
        j1 = self.create(cid="cid-end", pid="pid-host-3", name="종혁")
        rid = j1["room"]["id"]
        r = self.c.post("/api/duel/%s/end" % rid, json={"pid": "pid-host-3"})
        self.assertEqual(r.status_code, 200)
        j2 = self.create(cid="cid-end", pid="pid-host-3", name="종혁")
        self.assertNotEqual(j2["room"]["id"], rid)
        self.assertFalse(j2.get("reused"))

    def test_cid_expires_after_ten_minutes(self):
        j1 = self.create(cid="cid-old", pid="pid-host-4", name="종혁")
        rid = j1["room"]["id"]
        store = A._duel_read()
        store["rooms"][rid]["createdAt"] = int(time.time() * 1000) - 11 * 60 * 1000
        A._duel_write(store, force=False)
        j2 = self.create(cid="cid-old", pid="pid-host-4", name="종혁")
        self.assertNotEqual(j2["room"]["id"], rid)
        self.assertFalse(j2.get("reused"))

    def test_cid_field_is_not_echoed_in_view(self):
        j = self.create(cid="cid-secret-1", pid="pid-host-5")
        self.assertNotIn("cid", j["room"])

    def test_cid_is_sanitised(self):
        j1 = self.create(cid="  ci d<script>1 ", pid="pid-host-6")
        rid = j1["room"]["id"]
        raw = self.rooms()[rid].get("cid") or ""
        self.assertEqual(raw, "cidscript1")
        j2 = self.create(cid="ci d<script>1", pid="pid-host-6")
        self.assertEqual(j2["room"]["id"], rid)


# ══════════════════════════════════════════════════════════════════════
# 2) 화면 — 폼 안 오류·입력값 읽기·'방 만드는 중…'
# ══════════════════════════════════════════════════════════════════════
class UiCreateHotfixTest(unittest.TestCase):
    def test_lobby_has_inline_error_boxes(self):
        lobby = fn_body(HTML, "duLobbyHTML")
        self.assertIn('id="duNameErr"', lobby)
        self.assertIn('id="duCreateErr"', lobby)
        self.assertIn("f.nameErr ? 'bad' : ''", lobby)
        self.assertIn("f.err ? '' : ' hidden'", lobby)
        self.assertIn("aria-busy=", lobby)

    def test_busy_label_in_five_languages(self):
        fn = fn_body(HTML, "duCreateLabel") + fn_body(HTML, "duCreateBusy")
        for s in ("방 만드는 중…", "Creating room…", "部屋を作成中…", "建立房間中…", "Creando sala…"):
            self.assertIn(s, fn)
        for s in ("방 만들기", "Create Room", "ルーム作成", "建立房間", "Crear sala"):
            self.assertIn(s, fn_body(HTML, "duCreateBusy"))

    def test_du_create_reads_live_dom_and_sends_cid(self):
        fn = fn_body(HTML, "duCreate")
        self.assertIn("var nameEl = $('duName');", fn)
        self.assertIn("f.name = nameEl.value;", fn)
        self.assertIn("duNameError(", fn)
        self.assertIn("duCreateBusy(true)", fn)
        self.assertIn("cid: DU.cid", fn)
        self.assertIn("'/api/duel/create'", fn)
        self.assertIn("duCreateFail(duErrMsg(", fn)
        self.assertIn("15000", fn)
        self.assertNotIn("if (DU.busy) return;", fn)
        self.assertIn("방을 만드는 중이에요", fn)

    def test_name_error_is_inline_and_focuses_input(self):
        fn = fn_body(HTML, "duNameError")
        self.assertIn("$('duNameErr')", fn)
        self.assertIn("box.hidden = false", fn)
        self.assertIn("inp.focus()", fn)
        self.assertIn("scrollIntoView", fn)
        self.assertIn("classList.add('bad')", fn)

    def test_form_remembers_nickname(self):
        fn = fn_body(HTML, "duFormState")
        self.assertIn("lsRaw('cc2:duelname', '')", fn)
        self.assertIn("lsRawSet('cc2:duelname', name)", fn_body(HTML, "duCreate"))
        self.assertIn("lsRawSet('cc2:duelname', name)", fn_body(HTML, "duJoinGo"))

    def test_du_fetch_reports_http_errors(self):
        fn = fn_body(HTML, "duFetch")
        self.assertIn("r.text()", fn)
        self.assertIn("'http_' + r.status", fn)
        self.assertIn("waitMs || 20000", fn)
        self.assertIn("duErrMsg", HTML)
        msg = fn_body(HTML, "duErrMsg")
        self.assertIn("code.indexOf('http_') === 0", msg)
        for s in ("서버가 잠시 문제가 있어요", "The server is having trouble",
                  "サーバーに一時的な問題があります", "伺服器暫時有問題", "El servidor tiene un problema temporal"):
            self.assertIn(s, msg)

    def test_bt_save_skips_junk_duel_key(self):
        fn = fn_body(HTML, "btSave")
        self.assertIn("if (BT.mode === 'duel' && !BT.roomId) return;", fn)

    def test_du_enter_room_clears_cid(self):
        self.assertIn("DU.notFoundCode = ''; DU.cid = '';", fn_body(HTML, "duEnterRoom"))


# ══════════════════════════════════════════════════════════════════════
# 3) quickjs 로 duCreate 실제 실행
# ══════════════════════════════════════════════════════════════════════
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class DuCreateRunTest(unittest.TestCase):
    HARNESS = r"""
    var OUT = { fetches: [], toasts: [], entered: null, tracks: [], focus: null, scrolled: false, store: {} };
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
               syncBusy: false, form: null, join: null, pendingRoom: null, pollBusy: false, rBusy: false, sBusy: false, notFoundCode: '' };
    var window = {};
    var TIMERS = { seq: 0, live: {}, cleared: [], every: [] };
    var setInterval = function (fn, ms) { var id = ++TIMERS.seq; TIMERS.live[id] = { fn: fn, ms: ms }; TIMERS.every.push([id, ms]); return id; };
    var clearInterval = function (id) { TIMERS.cleared.push(id); delete TIMERS.live[id]; };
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
    FUNCS = ("duFormState", "duNameError", "duCreateLabel", "duCreateBtnClass", "duCreateCdTick", "duCreateBusy", "duCreateFail", "duErrMsg", "duFetch", "duCreate")

    def make_ctx(self):
        ctx = quickjs.Context()
        src = self.HARNESS + "\n" + "\n\n".join(fn_body(HTML, n) for n in self.FUNCS)
        ctx.eval(src)
        return ctx

    def run_create(self, name_dom="", form_name="", resp=None):
        ctx = self.make_ctx()
        ctx.eval("ELS.duName.value = %s; DU.form = { mode: 'solo', minutes: 60, amount: 60, unit: 'min', "
                 "title: '', name: %s, teamA: '', teamB: '', team: 'A', stake: '', nameErr: '', err: '' };"
                 % (json.dumps(name_dom), json.dumps(form_name)))
        ctx.eval("RESP = %s;" % json.dumps(resp or {"status": 200, "text": "{}"}))
        ctx.eval("duCreate();")
        out = json.loads(ctx.eval("JSON.stringify(OUT)"))
        out["state"] = json.loads(ctx.eval("JSON.stringify({nameErrHidden: ELS.duNameErr.hidden, "
                                                    "nameErrText: ELS.duNameErr.textContent, "
                                                    "nameBad: ELS.duName.classList.contains('bad'), "
                                                    "btnText: ELS.duCreate.textContent, "
                                                    "btnBusy: ELS.duCreate.classList.contains('busy'), "
                                                    "createErrHidden: ELS.duCreateErr.hidden, "
                                                    "createErrText: ELS.duCreateErr.textContent, "
                                                    "cid: DU.cid, busy: DU.busy})"))
        return out

    def test_empty_name_shows_inline_error_no_request(self):
        o = self.run_create(name_dom="   ", form_name="")
        self.assertEqual(o["fetches"], [])
        self.assertIsNone(o["entered"])
        self.assertEqual(o["focus"], "duName")
        self.assertTrue(o["scrolled"])
        self.assertFalse(o["state"]["nameErrHidden"])
        self.assertIn("닉네임을 먼저 적어 주세요", o["state"]["nameErrText"])
        self.assertTrue(o["state"]["nameBad"])
        self.assertFalse(o["state"]["busy"])
        self.assertTrue(any("닉네임을 먼저 적어 주세요" in s for s in o["toasts"]))

    def test_dom_value_wins_when_input_event_missed(self):
        room = {"ok": True, "room": {"id": "ABC123", "status": "waiting", "board": []}, "pid": "pidtest001", "isHost": True}
        o = self.run_create(name_dom="소민", form_name="", resp={"status": 200, "text": json.dumps(room)})
        self.assertEqual(len(o["fetches"]), 1)
        f = o["fetches"][0]
        self.assertEqual(f["url"], "/api/duel/create")
        self.assertEqual(f["body"]["name"], "소민")
        self.assertTrue(f["body"]["cid"])
        self.assertEqual(o["entered"]["room"]["id"], "ABC123")
        self.assertEqual(o["entered"]["name"], "소민")
        self.assertEqual(o["store"].get("cc2:duelname"), "소민")
        self.assertEqual(o["tracks"], [["game_start", "duel"]])
        self.assertEqual(o["state"]["cid"], "")
        self.assertFalse(o["state"]["busy"])

    def test_server_error_json_shows_inline_message_and_resets_button(self):
        o = self.run_create(name_dom="종혁", form_name="종혁",
                            resp={"status": 429, "text": json.dumps({"ok": False, "error": "slow_down"})})
        self.assertEqual(len(o["fetches"]), 1)
        self.assertIsNone(o["entered"])
        self.assertTrue(any("잠깐 뒤에 다시 시도해 주세요" in s for s in o["toasts"]))
        self.assertFalse(o["state"]["createErrHidden"])
        self.assertIn("잠깐 뒤에 다시 시도해 주세요", o["state"]["createErrText"])
        self.assertFalse(o["state"]["btnBusy"])
        self.assertEqual(o["state"]["btnText"], "방 만들기")
        self.assertFalse(o["state"]["busy"])
        # 같은 요청 id(cid)를 남겨 둔 — 다시 누르면 이 id 로 재시도해 방이 둘 생기지 않는다
        self.assertEqual(o["state"]["cid"], o["fetches"][0]["body"]["cid"])

    def test_html_503_response_becomes_clear_server_message(self):
        o = self.run_create(name_dom="종혁", form_name="종혁",
                            resp={"status": 503, "text": "<html>Service Unavailable</html>"})
        self.assertEqual(len(o["fetches"]), 1)
        self.assertIsNone(o["entered"])
        self.assertTrue(any("서버가 잠시 문제가 있어요" in s for s in o["toasts"]))
        self.assertIn("서버가 잠시 문제가 있어요", o["state"]["createErrText"])
        self.assertEqual(o["state"]["btnText"], "방 만들기")
        self.assertFalse(o["state"]["busy"])


if __name__ == "__main__":
    unittest.main()
