"""운영자 안내 문구 + 거래소 초대(레퍼럴) 노출 차단 검증.

2026-12-16 사용자 지시
  1) '☕ 이 차트를 만든 사람' 모달에서 '광고도 없습니다/no ads/広告もありません/也沒有廣告' 를 빼고
     '회원가입 없이 바로 쓸 수 있습니다 / No sign-up required / 登録不要ですぐに使えます /
      無需註冊即可直接使用' 로 바꾼다(추후 광고를 넣을 계획).
  2) 한국어 화면·한국 IP 에서는 OKX·바이낸스 초대 버튼이 **절대 렌더링되지 않아야** 한다.
     (사용자 폰 캡처에서 한국어 화면인데 모달에 두 버튼이 보였다 — CSS display:flex 가
      hidden 속성을 이기고 있었고, JS 도 href 만 지우고 있었다.)
"""
import importlib
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="refhide-test-")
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


class AboutTextTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_no_ads_phrase_anywhere(self):
        for bad in ('회원가입도 광고도 없습니다', 'No sign-up, no ads', '登録も広告もありません',
                    '広告もありません', '也沒有廣告'):
            self.assertNotIn(bad, self.html, '광고 없음 문구가 남아 있습니다: %s' % bad)

    def test_new_phrase_all_languages(self):
        # 2026-12-16 요청: '트레이딩뷰 유료 기능' 비교 문구를 빼고 기능 소개로 바꾼다(4개 언어)
        self.assertIn('다중 지표·작도·김프·분할 화면·AI 분석을 회원가입 없이 무료로 쓸 수 있는 웹차트예요.', self.html)
        self.assertIn('a web chart you can use free, with no sign-up.', self.html)
        self.assertIn('登録なしで無料で使えるウェブチャートです。', self.html)
        self.assertIn('免註冊就能免費使用的網頁圖表。', self.html)
        # 경쟁사 유료 기능 비교 문구는 어디에도 남기지 않는다
        for bad in ('트레이딩뷰 유료 기능', "TradingView's paid features", 'TradingViewの有料機能', 'TradingView 的付費功能'):
            self.assertNotIn(bad, self.html, '경쟁사 비교 문구가 남아 있습니다: %s' % bad)

    def test_ja_dict_keys_match_new_source(self):
        # JA·ZH 사전은 한국어 원문을 key 로 쓴다 — 원문을 바꾸면 key 도 같이 바뀌어야 번역이 산다.
        self.assertIn("'다중 지표·작도·김프·분할 화면·AI 분석을 회원가입 없이 무료로 쓸 수 있는 웹차트예요.':", self.html)

    def test_engine_license_notice(self):
        # Apache 2.0 NOTICE 취지 — 엔진 이름·저작권자·TradingView 링크를 정보 창에 남긴다
        self.assertIn('TradingView Lightweight Charts™', self.html)
        self.assertIn('Copyright (c) TradingView, Inc.', self.html)
        self.assertIn('https://www.tradingview.com/', self.html)
        self.assertIn('https://www.apache.org/licenses/LICENSE-2.0', self.html)
        self.assertIn('attributionLogo: true', self.html)


class RefHiddenTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_hidden_beats_display_rules(self):
        # 레퍼럴 버튼(.ab-okx)·초대 링크(.sokx)·시세 푸터(.okx-foot)는 display:flex 라
        # hidden 만으로는 숨지 않았다. 전역 규칙으로 hidden 이 이기게 한다.
        self.assertIn('[hidden]{display:none !important;}', self.html)

    def test_ref_on_blocks_korean_and_kr(self):
        b = body(self.html, 'refOn')
        self.assertIn("if (LANG === 'ko') return false;", b)
        self.assertIn('KR', b)
        self.assertIn('S.refLinks.country', b)

    def test_ref_on_blocks_japanese_and_jp(self):
        # 2026-12-18: 일본어 화면·일본 IP 에서도 거래소 초대 링크를 그리지 않는다(네오앱 재심사).
        b = body(self.html, 'refOn')
        self.assertIn("LANG === 'ja'", b)
        self.assertIn("'JP'", b)

    def test_set_ref_anchor_clears_href_and_display(self):
        b = body(self.html, 'setRefAnchor')
        self.assertIn("n.removeAttribute('href')", b)
        self.assertIn("n.setAttribute('hidden', '')", b)
        self.assertIn("n.style.display = 'none'", b)
        self.assertIn("n.style.display = ''", b)

    def test_apply_ref_hides_box_and_footers(self):
        b = body(self.html, 'applyRef')
        for token in ("el.wSrc.style.display", "el.rFoot.style.display",
                      "abRef.style.display", "abNote.style.display"):
            self.assertIn(token, b)

    def test_about_modal_rechecks_on_open(self):
        i = self.html.index("el.donBtn.addEventListener('click'")
        block = self.html[i:i + 400]
        self.assertIn('applyRef()', block)

    def test_all_ref_anchors_are_wired(self):
        b = body(self.html, 'applyRef')
        for anchor in ('sokxLink', 'wRefOkx', 'wRefBinance', 'rRefOkx', 'rRefBinance',
                       'abRefOkx', 'abRefBinance'):
            self.assertIn(anchor, b)


class ServerRefLinksTest(unittest.TestCase):
    def setUp(self):
        self._orig = A._visitor_country

    def tearDown(self):
        A._visitor_country = self._orig

    def test_korean_language_never_gets_links(self):
        A._visitor_country = lambda: 'US'
        self.assertIsNone(A.ref_links('ko'))
        self.assertIsNone(A.ref_links('ko-KR'))

    def test_kr_country_never_gets_links(self):
        A._visitor_country = lambda: 'KR'
        for lang in ('en', 'ja', 'tw', 'zh-TW', 'es'):
            self.assertIsNone(A.ref_links(lang), lang)

    def test_unknown_country_never_gets_links(self):
        A._visitor_country = lambda: ''
        self.assertIsNone(A.ref_links('en'))

    def test_overseas_non_korean_gets_links(self):
        A._visitor_country = lambda: 'US'
        got = A.ref_links('tw')
        self.assertIsNotNone(got)
        self.assertTrue(got['okx'])

    def test_japanese_language_never_gets_links(self):
        A._visitor_country = lambda: 'US'
        for lang in ('ja', 'ja-JP', 'JA'):
            self.assertIsNone(A.ref_links(lang), lang)

    def test_japan_country_never_gets_links(self):
        A._visitor_country = lambda: 'JP'
        for lang in ('en', 'ja', 'tw', 'zh-TW', 'es'):
            self.assertIsNone(A.ref_links(lang), lang)

    def test_japan_country_lowercase_never_gets_links(self):
        A._visitor_country = lambda: 'jp'
        self.assertIsNone(A.ref_links('en'))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
