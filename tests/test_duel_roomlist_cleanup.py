"""🧹 친구 대결 로비 — '참여 중인 방' 목록 카드 제거 + ended/404 방 코드 조용히 정리 회귀 테스트 (2026-12-21).

    python3 -m pytest tests/test_duel_roomlist_cleanup.py -q

대표님 요청: 로비의 '참여 중인 방' 섹션을 아예 없애고, 끝나거나 서버에 없는 방 코드만
localStorage 에서 조용히 정리한다. ?duel=코드 초대 링크·대기실(waiting)·진행 중(running)
화면은 그대로 동작해야 하고, 오늘의 TOP 10 명예의 전당은 건드리지 않는다.

검사하는 것
  · 화면(정적) — 로비 HTML 에 '참여 중인 방' 카드·data-duopen·duRooms 가 없고, 방 만들기·초대 코드로 입장·
               명예의 전당(lbCardHTML)은 그대로. duOpenSaved 핸들러도 없애고, ?duel= 링크(duFromUrl)와
               duSheetHTML 의 waiting/ended/join/main 분기는 그대로. '오늘의 TOP 10 명예의 전당' 문구도 그대로.
  · 실행(quickjs) — ended(종료 표시·done·끝난 시각) 방은 로컬에서 바로 지워지고 waiting/running 은 남는다.
               서버가 404(no_room) 또는 ended 로 답한 방만 지우고, 연결 오류는 지우지 않는다.
               지금 보고 있는 방(BT.roomId)은 지우지 않는다. 로비 렌더가 이 정리를 실제로 부르고,
               0개·waiting·active·ended·섞임 어떤 상태에서도 로비 HTML 에 방 목록 카드가 안 나온다.
"""
import json
import os
import re
import unittest

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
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
# 1) 정적 검사 — 로비에서 '참여 중인 방' 섹션이 완전히 사라졌는지
# ══════════════════════════════════════════════════════════════════════
class LobbyStaticTest(unittest.TestCase):
    def test_my_rooms_section_removed_from_lobby_and_whole_page(self):
        lobby = fn_body(HTML, "duLobbyHTML")
        for gone in ("참여 중인 방", "My rooms", "参加中の部屋", "我參與的房間", "Mis salas",
                     "data-duopen", "duRooms", "duOpenSaved", "du-board", "'종료'", "'ended'"):
            self.assertNotIn(gone, lobby, "로비에 방 목록 흔적이 남아 있다: %r" % gone)
        # 페이지 어디에도 목록 카드·클릭 핸들러·저장 방 열기 함수가 남지 않는다
        self.assertNotIn("참여 중인 방", HTML)
        self.assertNotIn("data-duopen", HTML)
        self.assertNotIn("duOpenSaved", HTML)
        self.assertNotIn("duRooms(", HTML)

    def test_lobby_keeps_create_join_and_hall_of_fame(self):
        lobby = fn_body(HTML, "duLobbyHTML")
        self.assertIn('id="duCreate"', lobby)                 # 방 만들기
        self.assertIn('id="duJoinCode"', lobby)               # 초대 코드로 입장
        self.assertIn("duStakeChips()", lobby)
        self.assertIn("duMode", lobby)
        self.assertIn("duDur", lobby)
        self.assertIn("lbCardHTML()", lobby)                  # 오늘의 TOP 10 명예의 전당 그대로
        hall = fn_body(HTML, "lbCardHTML")
        self.assertIn("오늘의 TOP 10 명예의 전당", hall)
        self.assertIn("Today's Top 10 Hall of Fame", hall)
        self.assertIn("bt-hall", hall)
        # 로비 순서: 방 만들기 카드 → 초대 코드로 입장 → 명예의 전당
        self.assertLess(lobby.index("방 만들기"), lobby.index("초대 코드로 입장"))
        self.assertLess(lobby.index("초대 코드로 입장"), lobby.index("lbCardHTML()"))

    def test_lobby_runs_silent_cleanup_before_rendering(self):
        lobby = fn_body(HTML, "duLobbyHTML")
        self.assertIn("duPruneRooms();", lobby)
        self.assertIn("duPruneRemote();", lobby)
        self.assertLess(lobby.index("duPruneRooms();"), lobby.index("var h ="))
        self.assertLess(lobby.index("duPruneRemote();"), lobby.index("var h ="))

    def test_room_entry_paths_still_wired(self):
        # ?duel=코드 초대 링크 → 그 방 화면, 대기실·진행·종료 분기, 초대 코드 입장 그대로
        self.assertIn("?duel=", HTML)
        self.assertIn("function duFromUrl()", HTML)
        sheet = fn_body(HTML, "duSheetHTML")
        for part in ("duJoinHTML()", "duWaitHTML()", "duEndedHTML()", "duMainHTML()", "duLobbyHTML()"):
            self.assertIn(part, sheet)
        self.assertIn("function duOpen(code)", HTML)
        self.assertIn("function duEnterRoom(", HTML)
        self.assertIn("function duBeginTrading(", HTML)
        self.assertIn("function duLeave()", HTML)
        # 로비 클릭 위임: 방 만들기·코드 입장은 그대로, data-duopen 은 없다
        self.assertIn("tgt.closest('#duCreate')", HTML)
        self.assertIn("tgt.closest('#duJoinCode')", HTML)
        self.assertNotIn("data-duopen", HTML)


# ══════════════════════════════════════════════════════════════════════
# 2) 실행(quickjs) — 정리 동작 + 어떤 상태에서도 목록 카드 없음
# ══════════════════════════════════════════════════════════════════════
HARNESS = r"""
    var OUT = { gets: [], halls: [] };
    var STORE = {};
    var localStorage = {
      get length() { return Object.keys(STORE).length; },
      key: function (i) { var ks = Object.keys(STORE); return i < ks.length ? ks[i] : null; },
      getItem: function (k) { return Object.prototype.hasOwnProperty.call(STORE, k) ? STORE[k] : null; },
      setItem: function (k, v) { STORE[k] = String(v); },
      removeItem: function (k) { delete STORE[k]; }
    };
    function lsRaw(k, d) { var v = localStorage.getItem(k); return (v === null || v === '') ? d : v; }
    function lsRawSet(k, v) { if (localStorage.getItem(k) !== String(v)) localStorage.setItem(k, String(v)); }
    var DUEL_KEY = 'cc2:duel:';
    var DUEL_LAST = 'cc2:duellast';
    var DU = { pruneBusy: false, pruneAt: 0, busy: false, cdStep: 0, form: null };
    var BT = { roomId: '', mode: 'duel' };
    var DUEL_DURS = [30, 60, 360, 1440, 4320, 10080];
    var t = function (ko) { return ko; };
    function esc(s) { return String(s == null ? '' : s); }
    function btStakeNorm(v) { return String(v || '').trim(); }
    function thenable(v, isErr) {
      return { then: function (f, g) { try { var nv = f ? f(v) : v; return nv && nv.then ? nv : thenable(nv, false); }
                                         catch (e) { return g ? thenable(g(e), true) : thenable(undefined, true); } },
               catch: function (g) { return isErr ? thenable(g(v), false) : thenable(v, false); } };
    }
    var RESP = {};
    function duGet(id) {
      OUT.gets.push(id);
      var r = RESP[id];
      if (r === 'net') return thenable(undefined, true);
      if (!r) return thenable({ ok: false, error: 'no_room', status: 404 }, false);
      return thenable(r, false);
    }
    // 로비 렌더용 최소 스텁 — 실제 duLobbyHTML 이 부르는 것들
    function duFormState() { return { mode: 'solo', minutes: 60, amount: 60, unit: 'min', title: '', name: '종혁',
                                      teamA: '', teamB: '', team: 'A', stake: '', nameErr: '', err: '' }; }
    function duDurBtn(m) { return String(m); }
    function duDurText(m) { return String(m); }
    function duStakeChips() { return '<div id="duStakeQuick"></div>'; }
    function duCreateBtnClass() { return 'bt-go'; }
    function duCreateLabel() { return '방 만드는 중'; }
    function btNotice() { return 'notice'; }
    function lbCardHTML() { OUT.halls.push(1); return '<div class="bt-card bt-hall"><div class="bt-h">🏆 오늘의 TOP 10 명예의 전당</div><div id="btHall"></div></div>'; }
    var Date = { now: function () { return 1797900000000; } };   // 2026-12-21 고정 시각
"""

FUNCS = ("duRoomStatus", "duRoomKeys", "duRoomDrop", "duPruneRooms", "duPruneRemote", "duLobbyHTML")

NOW = 1797900000000
PAST = NOW - 3600 * 1000
FUTURE = NOW + 3600 * 1000


def room_row(rid, status, end_at=0, done=False, title="차트핑 대결방"):
    rm = {"id": rid, "title": title, "mode": "solo", "status": status, "count": 1}
    if status == "ended":
        rm["ended"] = True
    return {"roomId": rid, "pid": "pidme001", "name": "종혁", "done": done, "on": status == "running",
            "start": PAST, "endAt": end_at, "room": rm, "cash": 1000, "pos": [], "closed": [], "curve": []}


@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class RoomCleanupRunTest(unittest.TestCase):
    def make_ctx(self):
        ctx = quickjs.Context()
        src = HARNESS + "\n" + "\n\n".join(fn_body(HTML, n) for n in FUNCS)
        ctx.eval(src)
        return ctx

    def seed(self, ctx, rows, extra=None):
        store = {}
        for rid, row in rows.items():
            store["cc2:duel:" + rid] = json.dumps(row)
        store["cc2:duelme"] = "pidme001"
        store["cc2:duelname"] = "종혁"
        store["cc2:duellast"] = extra.get("last", "") if extra else ""
        ctx.eval("STORE = {}; OUT.gets = []; RESP = %s;" % json.dumps((extra or {}).get("resp", {})))
        for k, v in store.items():
            ctx.eval("STORE[%s] = %s;" % (json.dumps(k), json.dumps(v)))

    def keys(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(Object.keys(STORE).sort())"))

    def duel_keys(self, ctx):
        return [k for k in self.keys(ctx) if k.startswith("cc2:duel:")]

    # ── 로컬 정리 ────────────────────────────────────────────────
    def test_prune_rooms_drops_ended_locally_and_keeps_waiting_and_running(self):
        ctx = self.make_ctx()
        rows = {
            "END001": room_row("END001", "ended", end_at=PAST),                 # status ended
            "END002": room_row("END002", "running", end_at=PAST - 120000),      # 끝난 시각 지남
            "END003": room_row("END003", "running", end_at=FUTURE, done=True),  # 내 매매 종료 표시
            "WAIT01": room_row("WAIT01", "waiting", end_at=0),                  # 대기실 — 유지
            "RUN001": room_row("RUN001", "running", end_at=FUTURE),             # 진행 중 — 유지
        }
        self.seed(ctx, rows, {"last": "END001"})
        n = int(ctx.eval("duPruneRooms()"))
        self.assertEqual(n, 3)
        self.assertEqual(self.duel_keys(ctx), ["cc2:duel:RUN001", "cc2:duel:WAIT01"])
        # 마지막으로 들어간 방이 지워진 방이면 cc2:duellast 도 비운다
        self.assertEqual(ctx.eval("lsRaw('cc2:duellast', '')"), "")
        # 남의 키(duelme·duelname)는 건드리지 않는다
        self.assertEqual(ctx.eval("STORE['cc2:duelme']"), "pidme001")
        self.assertEqual(ctx.eval("STORE['cc2:duelname']"), "종혁")

    def test_prune_rooms_keeps_room_being_viewed(self):
        ctx = self.make_ctx()
        rows = {"END001": room_row("END001", "ended", end_at=PAST),
                "WAIT01": room_row("WAIT01", "waiting", end_at=0)}
        self.seed(ctx, rows)
        ctx.eval("BT.roomId = 'END001';")
        n = int(ctx.eval("duPruneRooms()"))
        self.assertEqual(n, 0, "지금 보고 있는 방 화면은 그대로 둔다")
        self.assertIn("cc2:duel:END001", self.duel_keys(ctx))

    # ── 서버 확인 정리 ──────────────────────────────────────────
    def test_prune_remote_drops_404_and_ended_only(self):
        ctx = self.make_ctx()
        rows = {
            "WAIT01": room_row("WAIT01", "waiting", end_at=0),
            "RUN001": room_row("RUN001", "running", end_at=FUTURE),
            "GONE01": room_row("GONE01", "waiting", end_at=0),      # 서버에 없음 → 404
            "END9": room_row("END9", "waiting", end_at=0),          # 서버가 ended 로 답함
            "NET001": room_row("NET001", "waiting", end_at=0),      # 연결 오류 → 유지
        }
        resp = {
            "WAIT01": {"ok": True, "room": {"id": "WAIT01", "status": "waiting", "endAt": 0}},
            "RUN001": {"ok": True, "room": {"id": "RUN001", "status": "running", "endAt": FUTURE}},
            "GONE01": {"ok": False, "error": "no_room", "status": 404},
            "END9": {"ok": True, "room": {"id": "END9", "status": "ended", "endAt": PAST, "ended": True}},
            "NET001": "net",
        }
        self.seed(ctx, rows, {"resp": resp})
        ctx.eval("duPruneRemote();")
        self.assertEqual(self.duel_keys(ctx), ["cc2:duel:NET001", "cc2:duel:RUN001", "cc2:duel:WAIT01"])
        self.assertEqual(sorted(json.loads(ctx.eval("JSON.stringify(OUT.gets)"))),
                         ["END9", "GONE01", "NET001", "RUN001", "WAIT01"])
        self.assertFalse(bool(ctx.eval("DU.pruneBusy")))
        # 곧바로 다시 불러도 30초 안에는 서버에 또 묻지 않는다
        ctx.eval("duPruneRemote();")
        self.assertEqual(len(json.loads(ctx.eval("JSON.stringify(OUT.gets)"))), 5)

    def test_prune_remote_with_nothing_saved_makes_no_request(self):
        ctx = self.make_ctx()
        ctx.eval("STORE = {};")
        ctx.eval("duPruneRemote();")
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(OUT.gets)")), [])

    # ── 로비 렌더 — 어떤 상태에서도 목록 카드 없음 ──────────────
    def _lobby(self, ctx):
        return ctx.eval("duLobbyHTML()")

    def _assert_clean_lobby(self, html):
        for gone in ("참여 중인 방", "My rooms", "data-duopen", "du-board", "du-row"):
            self.assertNotIn(gone, html)
        self.assertIn('id="duCreate"', html)
        self.assertIn("방 만들기", html)
        self.assertIn('id="duJoinCode"', html)
        self.assertIn("초대 코드로 입장", html)
        self.assertIn("🏆 오늘의 TOP 10 명예의 전당", html)

    def test_lobby_hides_room_list_when_zero_rooms(self):
        ctx = self.make_ctx()
        self.seed(ctx, {})
        html = self._lobby(ctx)
        self._assert_clean_lobby(html)

    def test_lobby_hides_room_list_with_waiting_room(self):
        ctx = self.make_ctx()
        self.seed(ctx, {"WAIT01": room_row("WAIT01", "waiting", end_at=0)},
                  {"resp": {"WAIT01": {"ok": True, "room": {"id": "WAIT01", "status": "waiting"}}}})
        html = self._lobby(ctx)
        self._assert_clean_lobby(html)
        self.assertIn("cc2:duel:WAIT01", self.duel_keys(ctx))       # 대기실 코드는 유지

    def test_lobby_hides_room_list_with_running_room(self):
        ctx = self.make_ctx()
        self.seed(ctx, {"RUN001": room_row("RUN001", "running", end_at=FUTURE)},
                  {"resp": {"RUN001": {"ok": True, "room": {"id": "RUN001", "status": "running", "endAt": FUTURE}}}})
        html = self._lobby(ctx)
        self._assert_clean_lobby(html)
        self.assertIn("cc2:duel:RUN001", self.duel_keys(ctx))       # 진행 중 방 코드는 유지

    def test_lobby_hides_room_list_with_ended_room_and_prunes_it(self):
        ctx = self.make_ctx()
        self.seed(ctx, {"END001": room_row("END001", "ended", end_at=PAST)}, {"last": "END001"})
        html = self._lobby(ctx)
        self._assert_clean_lobby(html)
        self.assertEqual(self.duel_keys(ctx), [])                   # 끝난 방은 저장소에서도 지워진다
        self.assertEqual(ctx.eval("lsRaw('cc2:duellast', '')"), "")

    def test_lobby_hides_room_list_with_mixed_rooms_and_prunes_gone(self):
        ctx = self.make_ctx()
        rows = {
            "WAIT01": room_row("WAIT01", "waiting", end_at=0),
            "RUN001": room_row("RUN001", "running", end_at=FUTURE),
            "END001": room_row("END001", "ended", end_at=PAST),
            "GONE01": room_row("GONE01", "waiting", end_at=0),
        }
        resp = {
            "WAIT01": {"ok": True, "room": {"id": "WAIT01", "status": "waiting"}},
            "RUN001": {"ok": True, "room": {"id": "RUN001", "status": "running", "endAt": FUTURE}},
            "GONE01": {"ok": False, "error": "no_room", "status": 404},
        }
        self.seed(ctx, rows, {"resp": resp})
        html = self._lobby(ctx)
        self._assert_clean_lobby(html)
        # ended 는 로컬에서, 404 는 서버 확인으로 사라지고 waiting/running 만 남는다
        self.assertEqual(self.duel_keys(ctx), ["cc2:duel:RUN001", "cc2:duel:WAIT01"])
        self.assertEqual(len(json.loads(ctx.eval("JSON.stringify(OUT.halls)"))), 1, "명예의 전당은 한 번 그대로 그린다")


if __name__ == "__main__":
    unittest.main()
