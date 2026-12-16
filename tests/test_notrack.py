"""본인·QA 접속 통계 제외 검증 (?qa=1 / ?no_track=1 / ?my=1 / ?my=0).

2026-12-16 요청
  - URL 에 qa=1 또는 no_track=1 이 있으면 GA4(gtag) 스크립트/전송과 /api/track·/api/stats
    카운팅을 아예 실행하지 않는다.
  - ?my=1 이면 localStorage 'cc2:notrack'='1' 로 저장해 이후 이 브라우저의 접속은 모두 제외,
    ?my=0 이면 해제한다.
  - 주소창의 ?my=1·?my=0 은 history.replaceState 로 정리한다.
  - 제외 상태면 ☕ 정보 모달 하단에 '통계 제외 중 (내 기기)' 작은 표시를 띄운다.
"""
import importlib
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="notrack-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
INDEX = os.path.join(HERE, '..', 'index.html')

A = importlib.import_module("app")


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def body(html, fn_name):
    i = html.index('function ' + fn_name + '(')
    j = html.index('{', html.index(')', i))
    depth = 0
    for k in range(j, len(html)):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
    raise AssertionError('함수 본문을 찾지 못함: %s' % fn_name)


class NoTrackClientTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── GA4 로딩 자체를 막는가 ─────────────────────────
    def test_no_static_gtag_script_tag(self):
        # 예전처럼 <script async src="...gtag/js..."> 가 정적으로 박혀 있으면 ?qa=1 이어도 로드된다.
        self.assertNotIn('<script async src="https://www.googletagmanager.com/gtag/js', self.html)
        # gtag 스크립트 주입은 제외 판정(!off) 안에서만 일어난다.
        head = self.html.split('/* 통계 제외 판정', 1)[1].split('</script>', 1)[0]
        self.assertIn('if (!off) {', head)
        injected = head.split('if (!off) {', 1)[1]
        self.assertIn("s.src = 'https://www.googletagmanager.com/gtag/js?id=G-NRB23GLYB8'", injected)
        self.assertIn("window.gtag('config', 'G-NRB23GLYB8')", injected)
        # 제외 판정보다 먼저 GA4 초기화가 나오면 안 된다.
        self.assertLess(head.index('var off = qaOn || saved;'), head.index("window.gtag('config'"))

    def test_head_script_reads_all_params_and_storage_key(self):
        head = self.html.split('/* 통계 제외 판정', 1)[1].split('</script>', 1)[0]
        self.assertIn("var NOTRACK_KEY = 'cc2:notrack';", head)
        self.assertIn('/[?&]my=1(?:&|$)/.test(q)', head)
        self.assertIn('/[?&]my=0(?:&|$)/.test(q)', head)
        self.assertIn('/[?&](?:qa|no_track)=1(?:&|$)/.test(q)', head)
        self.assertIn("localStorage.setItem(NOTRACK_KEY, '1')", head)
        self.assertIn('localStorage.removeItem(NOTRACK_KEY)', head)
        self.assertIn('var off = qaOn || saved;', head)
        self.assertIn("window.CC_NOTRACK = off ? (qaOn ? 'qa' : 'my') : '';", head)
        self.assertIn("de.setAttribute('data-notrack', window.CC_NOTRACK)", head)
        self.assertIn('history.replaceState(null', head)
        self.assertIn('u.searchParams.delete(\'my\')', head)
        # qa=1 은 새로고침해도 유지되도록 주소에서 지우지 않는다(삭제는 my 뿐).
        self.assertNotIn("searchParams.delete('qa')", head)

    # ── track() 가 아무것도 보내지 않는가 ──────────────
    def test_track_returns_early_when_notrack(self):
        fn = body(self.html, 'track')
        self.assertIn('if (window.CC_NOTRACK) return;', '\n'.join(fn.split('\n')[:4]))
        guard = fn.index('if (window.CC_NOTRACK) return;')
        self.assertLess(guard, fn.index('window.gtag('))
        self.assertLess(guard, fn.index("'/api/track'"))
        self.assertLess(guard, fn.index("sendBeacon('/api/track'"))

    def test_visit_track_call_is_still_behind_track_guard(self):
        # boot() 의 visit 는 track() 을 거치므로 가드가 걸린다. 직접 /api/track 호출이 새로 생기지 않았는지 확인.
        self.assertEqual(self.html.count("'/api/track'"), 2)  # sendBeacon + fetch (둘 다 track() 안)
        visit = self.html.split('function boot() {', 1)[1].split('track(\'visit\'', 1)[1][:200]
        self.assertIn('refFromParam()', visit)

    # ── 표시 ───────────────────────────────────────────
    def test_indicator_exists_in_about_modal_and_boot_unhides_it(self):
        self.assertIn('id="abNoTrack"', self.html)
        self.assertIn('통계 제외 중 (내 기기)', self.html)
        self.assertIn('data-en="Stats excluded (my device)"', self.html)
        self.assertIn("id=\"abNoTrack\"", self.html)
        # 기본은 hidden, boot() 에서 CC_NOTRACK 일 때만 보인다.
        tag = self.html.split('id="abNoTrack"', 1)[0].rsplit('<p', 1)[1]
        self.assertIn('hidden', self.html.split('id="abNoTrack"', 1)[1].split('>', 1)[0])
        self.assertIn("if (abNt && window.CC_NOTRACK) abNt.hidden = false;", self.html)
        self.assertIn('function boot() {', self.html)


class NoTrackServerTest(unittest.TestCase):
    """서버 이중 확인 — qa=1·no_track=1·notrack:true 로 들어온 카운트는 세지 않는다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="notrack-srv-")
        A.STATS_PATH = os.path.join(self.tmp, "stats.json")
        self.c = A.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_qa_query_does_not_count_pv(self):
        r = self.c.post("/api/track?qa=1", json={"event": "visit"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json().get("skipped"))
        r = self.c.post("/api/track?no_track=1", json={"event": "visit"})
        self.assertTrue(r.get_json().get("skipped"))
        r = self.c.post("/api/track", json={"event": "visit", "notrack": True})
        self.assertTrue(r.get_json().get("skipped"))
        self.assertEqual(self.c.get("/api/stats").get_json()["pv"], 0)

    def test_normal_visit_still_counts(self):
        r = self.c.post("/api/track", json={"event": "visit", "ref": "blog"})
        self.assertEqual(r.status_code, 200)
        body = self.c.get("/api/stats").get_json()
        self.assertEqual(body["pv"], 1)
        self.assertEqual(body["sources"].get("blog"), 1)
        # notrack:false 는 평소처럼 센다.
        self.c.post("/api/track", json={"event": "visit", "notrack": False})
        self.assertEqual(self.c.get("/api/stats").get_json()["pv"], 2)


if __name__ == "__main__":
    unittest.main()
