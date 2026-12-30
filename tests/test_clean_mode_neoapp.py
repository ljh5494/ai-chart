"""거래소 초대(레퍼럴) 링크 없는 '클린' 진입 검증 — 네오앱(neoapp.jp) 재심사 대응(2026-12-19).

네오앱 심사자가 2026-12-18 스마트폰 너비로 https://aichartping.com/?lang=ja 를 열었을 때
거래소 가입·특전 링크가 보여 재심사가 보류됐다. 그래서:
  1) /ja 경로와 ?clean=1 은 어느 나라 IP·어느 브라우저 언어(한국어 포함)에서도
     거래소 초대(레퍼럴) 링크를 단 하나도 그리지 않는 '클린' 진입이다.
  2) 클린 진입의 응답 HTML 에서는 초대 링크·특전 안내 요소를 아예 지우고,
     화면(JS)도 CLEAN 모드로 refOn() 을 항상 false 로 만든다.
  3) /api/load 는 lang=ja 이거나 clean=1 이면 refLinks 를 내려주지 않는다
     (해외 IP 로 시뮬레이션해도).
  4) 평소 주소(/)의 해외 방문자 경험은 그대로다(마크업 유지).
"""
import importlib
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="clean-mode-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
INDEX = os.path.join(HERE, '..', 'index.html')

A = importlib.import_module("app")

NEW_BASE = "https://aichartping.com"
OLD_BASE = "http://ai-chart-nh1b.onrender.com"

REF_IDS = ("sokxLink", "abRefOkx", "abRefBinance", "wRefOkx", "wRefBinance",
           "rRefOkx", "rRefBinance", "wSrc", "rFoot")
REF_CLASSES = ('class="ab-okx', 'class="ab-ref"', 'class="ab-note"',
               'class="sokx"', 'class="okx-foot"')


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


class CleanRefLinksApiTest(unittest.TestCase):
    """서버: /api/load 의 refLinks."""

    def setUp(self):
        self.c = A.app.test_client()
        self._orig = A._visitor_country
        # 가장 허용적인 환경(해외 IP)으로 시뮬레이션 — 이때도 클린·일본어는 링크가 없어야 한다.
        A._visitor_country = lambda: 'US'

    def tearDown(self):
        A._visitor_country = self._orig

    def load(self, qs):
        r = self.c.get('/api/load?' + qs, base_url=NEW_BASE)
        self.assertEqual(r.status_code, 200, qs)
        return r.get_json()

    def test_normal_overseas_english_still_gets_links(self):
        # 기준선: 평소 주소의 해외 영어 방문자는 그대로 초대 링크를 받는다(경험 유지).
        d = self.load('lang=en')
        self.assertIsNotNone(d.get('refLinks'))
        self.assertTrue(d['refLinks'].get('okx'))

    def test_clean_query_blocks_links_for_overseas_english(self):
        for val in ('1', 'true', 'yes', 'on', 'TRUE'):
            d = self.load('lang=en&clean=' + val)
            self.assertIsNone(d.get('refLinks'), 'clean=%s' % val)

    def test_clean_query_blocks_links_for_other_languages(self):
        for lang in ('en', 'tw', 'es'):
            d = self.load('lang=%s&clean=1' % lang)
            self.assertIsNone(d.get('refLinks'), lang)

    def test_clean_zero_is_not_clean(self):
        d = self.load('lang=en&clean=0')
        self.assertIsNotNone(d.get('refLinks'))

    def test_japanese_language_never_gets_links(self):
        for qs in ('lang=ja', 'lang=ja-JP', 'lang=JA'):
            d = self.load(qs)
            self.assertIsNone(d.get('refLinks'), qs)

    def test_japanese_with_korean_ip_never_gets_links(self):
        A._visitor_country = lambda: 'KR'
        d = self.load('lang=ja')
        self.assertIsNone(d.get('refLinks'))

    def test_japanese_with_japanese_ip_never_gets_links(self):
        A._visitor_country = lambda: 'JP'
        d = self.load('lang=ja')
        self.assertIsNone(d.get('refLinks'))

    def test_clean_does_not_even_look_up_country(self):
        def boom():
            raise AssertionError('클린 진입에서는 국가 조회를 하면 안 된다')
        A._visitor_country = boom
        d = self.load('lang=en&clean=1')
        self.assertIsNone(d.get('refLinks'))

    def test_ref_links_direct_clean_argument(self):
        self.assertIsNone(A.ref_links('en', clean=True))
        self.assertIsNotNone(A.ref_links('en'))


class CleanHtmlTest(unittest.TestCase):
    """서버: /ja · ?clean=1 페이지 HTML 에서 초대 링크 요소가 통째로 빠진다."""

    def setUp(self):
        self.c = A.app.test_client()

    def assert_stripped(self, html, where):
        for rid in REF_IDS:
            self.assertNotIn('id="%s"' % rid, html, '%s: id=%s 가 남아 있음' % (where, rid))
        for cls in REF_CLASSES:
            self.assertNotIn(cls, html, '%s: %s 가 남아 있음' % (where, cls))
        # 차트 도구 핵심 요소는 그대로다.
        self.assertIn('id="modal-about"', html, where)
        self.assertIn('id="donBtn"', html, where)
        self.assertIn('id="sheet-watch"', html, where)
        self.assertIn('id="sheet-battle"', html, where)
        self.assertIn('ChartPing', html, where)

    def test_ja_page_strips_referral_markup(self):
        r = self.c.get('/ja', base_url=NEW_BASE)
        self.assertEqual(r.status_code, 200)
        # no-cache — 늘 서버에 확인한다. no-transform — Cloudflare 가 HTML 을 재압축해 ETag 를 지우지 않게(2026-12-31).
        cc = r.headers.get('Cache-Control') or ''
        self.assertIn('no-cache', cc)
        self.assertIn('no-transform', cc)
        html = r.get_data(as_text=True)
        self.assert_stripped(html, '/ja')

    def test_clean_query_page_strips_referral_markup(self):
        for path in ('/?lang=ja&clean=1', '/?clean=1', '/?lang=en&clean=1', '/index.html?clean=1'):
            r = self.c.get(path, base_url=NEW_BASE)
            self.assertEqual(r.status_code, 200, path)
            html = r.get_data(as_text=True)
            self.assert_stripped(html, path)

    def test_normal_page_keeps_markup_for_overseas_visitors(self):
        # 평소 주소는 초대 링크 요소(숨긴 상태)를 그대로 둔다 — 해외 방문자 경험 유지.
        r = self.c.get('/', base_url=NEW_BASE)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('id="abRefOkx"', html)
        self.assertIn('id="abRefBinance"', html)
        self.assertIn('id="sokxLink"', html)
        self.assertIn('id="wSrc"', html)
        self.assertIn('id="rFoot"', html)

    def test_ja_slash_redirects_to_ja(self):
        r = self.c.get('/ja/', base_url=NEW_BASE)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers.get('Location'), '/ja')
        r = self.c.get('/ja/?lang=ja', base_url=NEW_BASE)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers.get('Location'), '/ja?lang=ja')

    def test_old_domain_ja_redirects_to_new_domain(self):
        r = self.c.get('/ja', base_url=OLD_BASE)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r.headers.get('Location'), NEW_BASE + '/ja')

    def test_clean_response_contains_no_referral_urls(self):
        for path in ('/ja', '/?lang=ja&clean=1', '/?clean=1'):
            html = self.c.get(path, base_url=NEW_BASE).get_data(as_text=True)
            for bad in ('okx.com/join', 'binance.com/activity/referral'):
                self.assertNotIn(bad, html, path)


class CleanClientScriptTest(unittest.TestCase):
    """화면(JS): CLEAN 이면 refOn() 이 항상 false, 초대 링크 노드는 DOM 에서 제거."""

    def setUp(self):
        self.html = read(INDEX)

    def test_clean_var_detects_query_and_ja_path(self):
        i = self.html.index('var CLEAN = (function ()')
        block = self.html[i:i + 500]
        self.assertIn('clean=(1|true|yes|on)', block)
        self.assertIn("=== '/ja'", block)

    def test_ja_path_forces_japanese_language(self):
        i = self.html.index('var LANG = (function ()')
        block = self.html[i:i + 500]
        self.assertIn("=== '/ja') return 'ja'", block)

    def test_ref_on_always_false_in_clean(self):
        b = body(self.html, 'refOn')
        self.assertIn('if (CLEAN) return false;', b)
        # 첫 판단이어야 한다(Korean/JA 체크보다 먼저).
        self.assertLess(b.index('if (CLEAN) return false;'), b.index("if (LANG === 'ko') return false;"))

    def test_apply_ref_removes_nodes_in_clean(self):
        b = body(self.html, 'applyRef')
        self.assertIn('if (CLEAN) {', b)
        for rid in ('sokxLink', 'wRefOkx', 'wRefBinance', 'rRefOkx', 'rRefBinance',
                    'abRefOkx', 'abRefBinance'):
            self.assertIn("'%s'" % rid, b)
        self.assertIn('removeChild', b)
        self.assertIn('#modal-about .ab-ref', b)
        self.assertIn('#modal-about .ab-note', b)

    def test_api_load_calls_send_clean_flag(self):
        lines = [ln for ln in self.html.splitlines() if 'api/load?lang=' in ln and '//' not in ln.split('api/load')[0]]
        self.assertEqual(len(lines), 2, lines)
        for ln in lines:
            self.assertIn('refQuery()', ln)
        rq = body(self.html, 'refQuery')
        self.assertIn("'&clean=1'", rq)
        self.assertIn('CLEAN', rq)


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
