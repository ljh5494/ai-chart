"""📱 홈 화면 앱 추가(A2HS)·PWA 실행 집계 (GA4 + 서버 /api/stats의 a2hs).

2026-12-22 이종혁 님 승인: "그래"

검사하는 것
  1) 서버(/api/track · /api/stats)
     · a2hs_open(팝업 열림, loc bottom/drawer/about) · a2hs_copy(주소 복사) ·
       a2hs_install(바로 설치하기 클릭 + outcome accepted/dismissed, via prompt/appinstalled) ·
       pwa_launch(홈 화면 standalone 실행) 를 센다.
     · 최상위 "a2hs" 객체: opens · unique_openers · copies · install_clicks · install_accepted ·
       pwa_launches · unique_pwa_users (+ loc 별 locations).
     · unique_openers·unique_pwa_users 는 IP·브라우저 해시로 익명 중복 제거(원문 저장 없음).
     · a2hs 이벤트가 pv·uv·sources(방문 집계)와 game(게임 집계)을 오염시키지 않는다(반대도).
     · ?qa=1 · ?no_track=1 · notrack:true 는 a2hs 이벤트도 세지 않는다(이중 확인).
     · 잘못된 event·outcome 은 400, 모르는 loc 는 버리되 열림(opens)은 센다.
     · 기존 /api/stats 최상위 필드(pv·uv·okx_clicks·...·game·started_at·note)는 그대로 있다.
  2) 화면(index.html)
     · a2hsTrack(name, extra) → track() 경유(GA4 gtag + /api/track), 통계 제외면 즉시 빠져나간다.
     · [data-a2hs-open] 3곳(하단 bottom · 서랍 drawer · 소개 창 about) → a2hs_open{loc}.
     · 주소 복사 → a2hs_copy. 바로 설치하기 → userChoice 결과 accepted/dismissed 로 a2hs_install,
       appinstalled → accepted(via appinstalled) — 같은 페이지에서 중복 전송 금지.
     · pwa_launch: display-mode standalone 또는 navigator.standalone === true, 세션당 1회, boot() 에서 호출.
  3) quickjs 로 track()/a2hsTrack()/pwaLaunchTrack() 실제 실행 — 보내는 본문·gtag 인자·제외·세션 1회.
  4) repos/ai-chart 와 web-chart 동일 동기화.

    python3 -m pytest tests/test_a2hs_analytics.py -q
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

_TMP = tempfile.mkdtemp(prefix="a2hs-analytics-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.setdefault("PUBLIC_URL", "https://example.test")
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, "index.html")
WEB_INDEX = os.path.join(REPO, "..", "..", "web-chart", "index.html")
sys.path.insert(0, REPO)

A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()

A2HS_KEYS = ("opens", "unique_openers", "copies", "install_clicks", "install_accepted",
             "pwa_launches", "unique_pwa_users", "locations")
LOCS = ("bottom", "drawer", "about")
EVENTS = ("a2hs_open", "a2hs_copy", "a2hs_install", "pwa_launch")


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
class A2hsStatsServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="a2hs-analytics-srv-")
        A.STATS_PATH = os.path.join(self.tmp, "stats.json")
        self.c = A.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, body, ip="203.0.113.10", ua="TestBrowser/1.0", query=""):
        return self.c.post("/api/track" + query, json=body,
                           headers={"X-Forwarded-For": ip, "User-Agent": ua})

    def stats(self):
        r = self.c.get("/api/stats")
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def test_default_a2hs_object_has_all_zero_keys(self):
        s = self.stats()
        a = s["a2hs"]
        self.assertEqual(set(a.keys()), set(A2HS_KEYS))
        self.assertEqual(a["opens"], 0)
        self.assertEqual(a["unique_openers"], 0)
        self.assertEqual(a["copies"], 0)
        self.assertEqual(a["install_clicks"], 0)
        self.assertEqual(a["install_accepted"], 0)
        self.assertEqual(a["pwa_launches"], 0)
        self.assertEqual(a["unique_pwa_users"], 0)
        self.assertEqual(a["locations"], {l: 0 for l in LOCS})

    def test_existing_top_level_fields_are_preserved(self):
        s = self.stats()
        for k in ("pv", "uv", "okx_clicks", "binance_clicks", "share_clicks", "share_images",
                  "sources", "game", "started_at", "note"):
            self.assertIn(k, s, "기존 필드 %s 가 빠졌습니다" % k)
        self.assertIn("게임(game)", s["note"])
        self.assertIn("0부터 다시", s["note"])
        self.assertIn("a2hs", s["note"])

    def test_open_counts_locations_and_unique_openers(self):
        for loc in ("bottom", "drawer", "about", "bottom"):
            r = self.post({"event": "a2hs_open", "loc": loc})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertTrue(r.get_json().get("ok"))
        a = self.stats()["a2hs"]
        self.assertEqual(a["opens"], 4)
        self.assertEqual(a["unique_openers"], 1)          # 같은 IP·UA = 같은 익명 방문자
        self.assertEqual(a["locations"], {"bottom": 2, "drawer": 1, "about": 1})
        # 다른 사람(IP·UA 다름)이 열면 고유 인원이 는다
        self.post({"event": "a2hs_open", "loc": "bottom"}, ip="198.51.100.7", ua="Other/9")
        a = self.stats()["a2hs"]
        self.assertEqual(a["opens"], 5)
        self.assertEqual(a["unique_openers"], 2)
        self.assertEqual(a["locations"]["bottom"], 3)

    def test_unknown_or_missing_loc_is_ignored_but_open_still_counts(self):
        r = self.post({"event": "a2hs_open", "loc": "popup<script>"})
        self.assertEqual(r.status_code, 200)
        self.post({"event": "a2hs_open"})
        a = self.stats()["a2hs"]
        self.assertEqual(a["opens"], 2)
        self.assertEqual(a["locations"], {l: 0 for l in LOCS})

    def test_copy_increments_copies(self):
        for _ in range(3):
            self.assertEqual(self.post({"event": "a2hs_copy"}).status_code, 200)
        self.assertEqual(self.stats()["a2hs"]["copies"], 3)

    def test_install_clicks_and_accepted(self):
        # userChoice accepted → 클릭 + 수락
        self.post({"event": "a2hs_install", "outcome": "accepted", "via": "prompt"})
        # userChoice dismissed → 클릭만
        self.post({"event": "a2hs_install", "outcome": "dismissed", "via": "prompt"})
        # via 생략은 prompt 로 본다
        self.post({"event": "a2hs_install", "outcome": "accepted"})
        a = self.stats()["a2hs"]
        self.assertEqual(a["install_clicks"], 3)
        self.assertEqual(a["install_accepted"], 2)

    def test_appinstalled_records_acceptance_without_click(self):
        # appinstalled 는 [바로 설치하기] 클릭 없이(브라우저 메뉴 설치) 끝난 경우도 잡는다 — 수락만 더한다.
        self.post({"event": "a2hs_install", "outcome": "accepted", "via": "appinstalled"})
        self.post({"event": "a2hs_install", "outcome": "dismissed", "via": "appinstalled"})
        a = self.stats()["a2hs"]
        self.assertEqual(a["install_clicks"], 0)
        self.assertEqual(a["install_accepted"], 1)
        # 모르는 via 는 prompt 로 본다
        self.post({"event": "a2hs_install", "outcome": "accepted", "via": "weird"})
        a = self.stats()["a2hs"]
        self.assertEqual(a["install_clicks"], 1)
        self.assertEqual(a["install_accepted"], 2)

    def test_bad_outcome_is_rejected(self):
        for bad in ({}, {"outcome": "clicked"}, {"outcome": "ACCEPTED<script>"}, {"outcome": "yes"}):
            r = self.post(dict({"event": "a2hs_install"}, **bad))
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.get_json().get("error"), "bad_outcome")
        self.assertEqual(self.stats()["a2hs"]["install_clicks"], 0)
        self.assertEqual(self.stats()["a2hs"]["install_accepted"], 0)

    def test_pwa_launch_counts_launches_and_unique_users(self):
        self.post({"event": "pwa_launch"})
        self.post({"event": "pwa_launch"})                # 같은 사람 두 번 → 횟수만 는다
        self.post({"event": "pwa_launch"}, ip="198.51.100.20", ua="Phone/2")
        a = self.stats()["a2hs"]
        self.assertEqual(a["pwa_launches"], 3)
        self.assertEqual(a["unique_pwa_users"], 2)

    def test_a2hs_events_do_not_pollute_visits_or_game(self):
        for body in ({"event": "a2hs_open", "loc": "bottom"}, {"event": "a2hs_copy"},
                     {"event": "a2hs_install", "outcome": "accepted", "via": "prompt"},
                     {"event": "pwa_launch"}):
            self.assertEqual(self.post(body).status_code, 200)
        s = self.stats()
        self.assertEqual(s["pv"], 0)
        self.assertEqual(s["uv"], 0)
        self.assertEqual(s["sources"], {})
        self.assertEqual(s["game"]["opens"], 0)
        self.assertEqual(s["game"]["unique_openers"], 0)
        self.assertEqual(s["game"]["unique_players"], 0)
        # 일반 방문·게임은 a2hs 를 건드리지 않는다
        self.post({"event": "visit", "ref": "blog"})
        self.post({"event": "game_open", "game_mode": "ai", "entry": "button"})
        s = self.stats()
        self.assertEqual(s["pv"], 1)
        self.assertEqual(s["uv"], 1)
        self.assertEqual(s["sources"].get("blog"), 1)
        self.assertEqual(s["game"]["opens"], 1)
        self.assertEqual(s["a2hs"]["opens"], 1)
        self.assertEqual(s["a2hs"]["copies"], 1)
        self.assertEqual(s["a2hs"]["install_clicks"], 1)
        self.assertEqual(s["a2hs"]["pwa_launches"], 1)

    def test_qa_and_no_track_skip_a2hs_events(self):
        cases = [({"event": "a2hs_open", "loc": "bottom"}, "?qa=1"),
                 ({"event": "a2hs_copy"}, "?no_track=1"),
                 ({"event": "a2hs_install", "outcome": "accepted", "via": "prompt"}, "?qa=1"),
                 ({"event": "pwa_launch"}, "?no_track=1")]
        for body, q in cases:
            r = self.post(body, query=q)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.get_json().get("skipped"), body)
        r = self.post({"event": "a2hs_open", "loc": "drawer", "notrack": True})
        self.assertTrue(r.get_json().get("skipped"))
        a = self.stats()["a2hs"]
        self.assertEqual(a["opens"], 0)
        self.assertEqual(a["unique_openers"], 0)
        self.assertEqual(a["copies"], 0)
        self.assertEqual(a["install_clicks"], 0)
        self.assertEqual(a["install_accepted"], 0)
        self.assertEqual(a["pwa_launches"], 0)
        self.assertEqual(a["unique_pwa_users"], 0)
        self.assertEqual(a["locations"], {l: 0 for l in LOCS})

    def test_response_is_anonymous_numbers_only(self):
        self.post({"event": "a2hs_open", "loc": "bottom"})
        self.post({"event": "pwa_launch"})
        s = self.stats()
        text = json.dumps(s, ensure_ascii=False)
        self.assertNotIn("203.0.113.10", text)           # IP 원문 없음
        self.assertNotIn("TestBrowser", text)            # UA 원문 없음
        self.assertNotIn("uv_open", s["a2hs"])           # 해시 집합은 밖으로 내보내지 않는다
        self.assertNotIn("uv_pwa", s["a2hs"])
        raw = open(A.STATS_PATH, encoding="utf-8").read()
        self.assertNotIn("203.0.113.10", raw)
        self.assertNotIn("TestBrowser", raw)

    def test_unknown_event_is_still_rejected(self):
        self.assertEqual(self.post({"event": "a2hs_boom"}).status_code, 400)
        self.assertEqual(self.post({"event": "boom"}).status_code, 400)


# ── 2. 화면(index.html) 정적 검사 ─────────────────────────────────────────
class A2hsAnalyticsHtmlTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML

    def test_a2hs_track_uses_track_and_respects_notrack(self):
        fn = fn_body(self.html, "a2hsTrack")
        guard = fn.index("if (window.CC_NOTRACK) return;")
        self.assertLess(guard, fn.index("track("))
        for name in EVENTS:
            self.assertIn("'" + name + "'", fn)
        for loc in LOCS:
            self.assertIn("'" + loc + "'", fn)
        self.assertIn("'accepted'", fn)
        self.assertIn("'dismissed'", fn)
        self.assertIn("'appinstalled'", fn)
        self.assertIn("A2HS_ACCEPT_SENT", fn)
        self.assertIn("track('a2hs_open', null, { loc: loc })", fn)
        self.assertIn("track('a2hs_install', null, { outcome: o, via: v })", fn)
        # 기존 /api/track 두 경로(sendBeacon·fetch keepalive)만 쓴다 — 새 직접 호출 없음
        self.assertEqual(self.html.count("'/api/track'"), 2)

    def test_loc_mapping_from_the_three_button_classes(self):
        fn = fn_body(self.html, "a2hsLocOf")
        self.assertIn("safecta-install", fn)
        self.assertIn("return 'bottom';", fn)
        self.assertIn("don-install", fn)
        self.assertIn("return 'drawer';", fn)
        self.assertIn("ab-install", fn)
        self.assertIn("return 'about';", fn)
        self.assertEqual(len(re.findall(r'<button[^>]*\bdata-a2hs-open\b', self.html)), 3)

    def test_button_click_emits_a2hs_open_with_loc(self):
        i = self.html.index("var a2hsBtns = document.querySelectorAll('[data-a2hs-open]');")
        body = self.html[i:i + 520]
        self.assertIn("a2hsTrack('a2hs_open', { loc: a2hsLocOf(this) });", body)
        self.assertIn('openA2hs();', body)
        self.assertLess(body.index("a2hsTrack('a2hs_open'"), body.index('openA2hs();'))

    def test_copy_button_emits_a2hs_copy(self):
        i = self.html.index("if (el.a2hsCopy) el.a2hsCopy.addEventListener('click'")
        body = self.html[i:i + 400]
        self.assertIn("a2hsTrack('a2hs_copy');", body)
        self.assertLess(body.index("a2hsTrack('a2hs_copy');"), body.index('copyText(a2hsUrl())'))

    def test_direct_install_click_emits_outcome_from_user_choice(self):
        i = self.html.index("if (el.a2hsInstallDirect) el.a2hsInstallDirect.addEventListener('click'")
        body = self.html[i:i + 900]
        self.assertIn("var ev = A2HS_PROMPT;", body)
        self.assertIn("try { ev.prompt(); } catch (e) {}", body)
        self.assertIn("ev.userChoice.then", body)
        self.assertIn("res.outcome === 'accepted'", body)
        self.assertIn("'accepted' : 'dismissed'", body)
        self.assertIn("a2hsTrack('a2hs_install'", body)
        self.assertIn("via: 'prompt'", body)

    def test_appinstalled_emits_accepted_and_dedupes_with_user_choice(self):
        i = self.html.index("window.addEventListener('appinstalled'")
        body = self.html[i:i + 420]
        self.assertIn("A2HS_PROMPT = null;", body)
        self.assertIn("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'appinstalled' });", body)
        # accepted 는 A2HS_ACCEPT_SENT 로 한 페이지에서 한 번만 보낸다(userChoice accepted 뒤 appinstalled 중복 방지)
        fn = fn_body(self.html, "a2hsTrack")
        self.assertIn("if (A2HS_ACCEPT_SENT) return;", fn)
        self.assertIn("A2HS_ACCEPT_SENT = true;", fn)

    def test_pwa_launch_detects_standalone_once_per_session(self):
        fn = fn_body(self.html, "pwaLaunchTrack")
        self.assertIn("if (window.CC_NOTRACK) return false;", fn)
        self.assertIn("window.matchMedia('(display-mode: standalone)').matches", fn)
        self.assertIn("navigator.standalone === true", fn)
        self.assertIn("ssGet('cc2:pwa_launch', '')", fn)
        self.assertIn("ssSet('cc2:pwa_launch', '1')", fn)
        self.assertIn("a2hsTrack('pwa_launch')", fn)
        # boot() 의 track('visit') 바로 다음에 호출
        boot = fn_body(self.html, "boot")
        self.assertIn("track('visit', refFromParam());", boot)
        self.assertIn("try { pwaLaunchTrack(); } catch (e) {}", boot)
        self.assertLess(boot.index("track('visit'"), boot.index("pwaLaunchTrack();"))
        self.assertIn("var A2HS_ACCEPT_SENT = false;", self.html)


# ── 3. quickjs — track()/a2hsTrack() 실제 실행 ──────────────────────────────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class A2hsTrackJsTest(unittest.TestCase):
    def ctx(self, notrack="", accept_sent="false"):
        ctx = quickjs.Context()
        base = (
            "var SENT = [], G4 = [];\n"
            "var window = { CC_NOTRACK: %s, gtag: function () { G4.push(Array.prototype.slice.call(arguments)); } };\n"
            "var navigator = { sendBeacon: function (url, blob) { SENT.push([url, String(blob.__body)]); return true; } };\n"
            "function Blob(parts, opt) { this.__body = (parts || []).join(''); }\n"
            "var fetch = function () { return { catch: function () {} }; };\n"
            "var A2HS_ACCEPT_SENT = %s;\n"
        ) % (json.dumps(notrack), accept_sent)
        ctx.eval(base + fn_body(HTML, "track") + "\n" + fn_body(HTML, "a2hsTrack"))
        return ctx

    def sent(self, ctx):
        out = json.loads(ctx.eval("JSON.stringify(SENT)"))
        return [(u, json.loads(b)) for u, b in out]

    def g4(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(G4)"))

    def test_a2hs_open_sends_loc_to_gtag_and_server(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_open', { loc: 'bottom' });")
        ctx.eval("a2hsTrack('a2hs_open', { loc: 'drawer' });")
        ctx.eval("a2hsTrack('a2hs_open', { loc: 'about' });")
        self.assertEqual(self.sent(ctx), [
            ("/api/track", {"event": "a2hs_open", "loc": "bottom"}),
            ("/api/track", {"event": "a2hs_open", "loc": "drawer"}),
            ("/api/track", {"event": "a2hs_open", "loc": "about"}),
        ])
        g = self.g4(ctx)
        self.assertEqual([x[:2] for x in g], [["event", "a2hs_open"]] * 3)
        self.assertEqual([x[2] for x in g], [{"loc": "bottom"}, {"loc": "drawer"}, {"loc": "about"}])

    def test_open_loc_is_sanitized(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_open', { loc: 'popup<script>' });")
        ctx.eval("a2hsTrack('a2hs_open');")
        self.assertEqual(self.sent(ctx), [
            ("/api/track", {"event": "a2hs_open", "loc": ""}),
            ("/api/track", {"event": "a2hs_open", "loc": ""}),
        ])

    def test_copy_sends_event_without_extra_params(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_copy');")
        self.assertEqual(self.sent(ctx), [("/api/track", {"event": "a2hs_copy"})])
        self.assertEqual(self.g4(ctx), [["event", "a2hs_copy"]])

    def test_install_outcomes_and_appinstalled_dedupe(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'dismissed', via: 'prompt' });")
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'prompt' });")
        # userChoice accepted 뒤 appinstalled 가 또 와도 accepted 는 한 번만
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'appinstalled' });")
        # 그 뒤 dismissed 는 여전히 센다
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'dismissed', via: 'prompt' });")
        self.assertEqual(self.sent(ctx), [
            ("/api/track", {"event": "a2hs_install", "outcome": "dismissed", "via": "prompt"}),
            ("/api/track", {"event": "a2hs_install", "outcome": "accepted", "via": "prompt"}),
            ("/api/track", {"event": "a2hs_install", "outcome": "dismissed", "via": "prompt"}),
        ])
        self.assertTrue(ctx.eval("A2HS_ACCEPT_SENT"))

    def test_appinstalled_without_prompt_click_records_accepted_once(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'appinstalled' });")
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'appinstalled' });")
        self.assertEqual(self.sent(ctx), [
            ("/api/track", {"event": "a2hs_install", "outcome": "accepted", "via": "appinstalled"}),
        ])

    def test_bad_outcome_and_unknown_event_are_not_sent(self):
        ctx = self.ctx()
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'clicked' });")
        ctx.eval("a2hsTrack('a2hs_install', {});")
        ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'weird' });")
        ctx.eval("a2hsTrack('boom');")
        ctx.eval("a2hsTrack('visit');")
        # via 'weird' 는 prompt 로 정리돼 전송된다
        self.assertEqual(self.sent(ctx), [
            ("/api/track", {"event": "a2hs_install", "outcome": "accepted", "via": "prompt"}),
        ])

    def test_notrack_blocks_every_a2hs_event(self):
        for flag in ("qa", "my"):
            ctx = self.ctx(notrack=flag)
            ctx.eval("a2hsTrack('a2hs_open', { loc: 'bottom' });")
            ctx.eval("a2hsTrack('a2hs_copy');")
            ctx.eval("a2hsTrack('a2hs_install', { outcome: 'accepted', via: 'prompt' });")
            ctx.eval("a2hsTrack('pwa_launch');")
            self.assertEqual(ctx.eval("SENT.length"), 0, flag)
            self.assertEqual(ctx.eval("G4.length"), 0, flag)
            self.assertFalse(ctx.eval("A2HS_ACCEPT_SENT"), flag)


# ── 4. quickjs — pwaLaunchTrack() 실제 실행 ────────────────────────────────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 실행 검증을 건너뜁니다")
class PwaLaunchTrackJsTest(unittest.TestCase):
    def ctx(self, standalone_media="false", nav_standalone="false", notrack=""):
        ctx = quickjs.Context()
        base = (
            "var SENT = [], G4 = [], STORE = {}, MEDIA = %s, NAVSTAND = %s;\n"
            "var window = { CC_NOTRACK: %s, gtag: function () { G4.push(Array.prototype.slice.call(arguments)); },\n"
            "  matchMedia: function (q) { return { matches: (q.indexOf('(display-mode: standalone)') >= 0) ? MEDIA : false }; } };\n"
            "var navigator = { standalone: NAVSTAND, sendBeacon: function (url, blob) { SENT.push([url, String(blob.__body)]); return true; } };\n"
            "var sessionStorage = { getItem: function (k) { return (k in STORE) ? STORE[k] : null; },\n"
            "  setItem: function (k, v) { STORE[k] = String(v); } };\n"
            "function Blob(parts, opt) { this.__body = (parts || []).join(''); }\n"
            "var fetch = function () { return { catch: function () {} }; };\n"
            "var A2HS_ACCEPT_SENT = false;\n"
        ) % (standalone_media, nav_standalone, json.dumps(notrack))
        js = (fn_body(HTML, "ssGet") + "\n" + fn_body(HTML, "ssSet") + "\n" +
              fn_body(HTML, "track") + "\n" + fn_body(HTML, "a2hsTrack") + "\n" +
              fn_body(HTML, "pwaLaunchTrack"))
        ctx.eval(base + js)
        return ctx

    def test_browser_tab_is_not_a_pwa_launch(self):
        ctx = self.ctx()
        self.assertFalse(ctx.eval("pwaLaunchTrack()"))
        self.assertEqual(ctx.eval("SENT.length"), 0)
        self.assertEqual(ctx.eval("G4.length"), 0)

    def test_display_mode_standalone_sends_once_per_session(self):
        ctx = self.ctx(standalone_media="true")
        self.assertTrue(ctx.eval("pwaLaunchTrack()"))
        self.assertFalse(ctx.eval("pwaLaunchTrack()"))        # 같은 세션 두 번째는 안 보낸다
        self.assertEqual(self.sent(ctx), [("/api/track", {"event": "pwa_launch"})])
        self.assertEqual(self.g4(ctx), [["event", "pwa_launch"]])
        self.assertEqual(ctx.eval("STORE['cc2:pwa_launch']"), "1")

    def test_ios_navigator_standalone_is_detected(self):
        ctx = self.ctx(nav_standalone="true")
        self.assertTrue(ctx.eval("pwaLaunchTrack()"))
        self.assertEqual(self.sent(ctx), [("/api/track", {"event": "pwa_launch"})])

    def test_notrack_does_not_send_or_mark_session(self):
        ctx = self.ctx(standalone_media="true", notrack="qa")
        self.assertFalse(ctx.eval("pwaLaunchTrack()"))
        self.assertEqual(ctx.eval("SENT.length"), 0)
        self.assertEqual(ctx.eval("G4.length"), 0)
        self.assertFalse(ctx.eval("'cc2:pwa_launch' in STORE"))
        # 같은 세션이라도 통계 제외가 풀린 뒤에는 한 번 보낸다
        ctx.eval("window.CC_NOTRACK = '';")
        self.assertTrue(ctx.eval("pwaLaunchTrack()"))
        self.assertEqual(ctx.eval("SENT.length"), 1)

    def sent(self, ctx):
        out = json.loads(ctx.eval("JSON.stringify(SENT)"))
        return [(u, json.loads(b)) for u, b in out]

    def g4(self, ctx):
        return json.loads(ctx.eval("JSON.stringify(G4)"))


# ── 5. 배포 사본 동기화 ────────────────────────────────────────────────────
class A2hsDeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_is_byte_identical_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest("web-chart/ 사본이 없는 환경")
        self.assertEqual(open(WEB_INDEX, "rb").read(), open(INDEX, "rb").read())


if __name__ == "__main__":
    unittest.main()
