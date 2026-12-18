"""종목 서랍의 '운영자 후원 · 문의' 아래 — 핸드폰 모드 전용 앱 설치 안내 검증.

2026-12-18 사용자 요청("저 문구를 운영자 후원 문의 밑 빈공간에 넣자 이건 핸드폰 모드에서만")으로
종목 서랍(#sheet-watch) 맨 아래 .don-foot 바로 밑에 홈 화면 추가 안내(.don-install)를 넣었다.
  1) 마크업: #sheet-watch 안에서 #donBtn(.don-foot) 다음에 .don-install 이 온다.
  2) 문구: 소개 모달의 .ab-install 과 같은 한국어 원문·data-en·data-ja 를 그대로 쓴다.
  3) 다국어: ZH·ES 사전에 같은 한국어 원문 키가 있어 tw·es 에서도 번역된다(5개 언어).
  4) 표시: 기본은 display:none, 폰 폭(767px 이하)이면서 넓은 화면 모드(data-wide)가 아닐 때만 block.
     PC(넓은 화면)에서는 display:none 으로 숨는다.
  5) 테마: 다크·라이트 모두 은은한 푸른 테두리 박스로 읽기 좋게 표시한다.

화면 없이 도는 단위 검사(HTML·CSS·사전 문자열 비교)다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')

KO_TEXT = ('📱 홈 화면에 앱으로 추가 — iPhone은 공유 → 홈 화면에 추가, '
           'Android는 메뉴 → 앱 설치')
EN_TEXT = ('📱 Add it to your home screen — iPhone: Share → Add to Home Screen / '
           'Android: Menu → Install app')
JA_TEXT = ('📱 ホーム画面にアプリとして追加 — iPhone: 共有 → ホーム画面に追加 / '
           'Android: メニュー → アプリをインストール')
TW_TEXT = '📱 加到主畫面當 App — iPhone 用分享 → 加到主畫面，Android 用選單 → 安裝 App'
ES_TEXT = '📱 Añadir a la pantalla de inicio — en iPhone: Compartir → Añadir a inicio; en Android: Menú → Instalar app'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def dict_block(html, name, end_marker):
    i = html.index('var %s = {' % name)
    j = html.index(end_marker, i)
    body = html[i:j]
    pairs = re.findall(
        r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    return {eval(k): eval(v) for k, v in pairs}


def tag_with_class(html, cls):
    """class 에 cls 가 들어간 첫 태그의 원문(여는 태그부터 닫는 태그까지)."""
    m = re.search(r'<[a-z]+\b[^>]*\bclass="[^"]*\b%s\b[^"]*"[^>]*>[\s\S]*?</[a-z]+>' % re.escape(cls), html)
    return m.group(0) if m else ''


class DonInstallMarkupTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def sheet(self):
        i = self.html.index('<div class="sheet full" id="sheet-watch">')
        j = self.html.index('<!-- 플래그 고르기', i)
        return self.html[i:j]

    def test_install_hint_is_inside_watch_sheet_right_after_donate_foot(self):
        sheet = self.sheet()
        self.assertIn('<p class="don-install"', sheet)
        self.assertIn('class="don-foot"', sheet)
        self.assertIn('id="donBtn"', sheet)
        # 목록 → 운영자 후원 버튼 → 앱 설치 안내 순서
        self.assertLess(sheet.index('id="wList"'), sheet.index('id="donBtn"'))
        self.assertLess(sheet.index('id="donBtn"'), sheet.index('<p class="don-install"'))
        # .don-foot 바깥(닫는 </div> 뒤)에 붙는다 — 버튼과 겹치지 않는 별도 상자
        foot_end = sheet.index('</div>', sheet.index('class="don-foot"'))
        self.assertLess(foot_end, sheet.index('<p class="don-install"'))

    def test_korean_text_and_attributes_match_the_about_modal_install_line(self):
        modal = tag_with_class(self.html, 'ab-install')
        hint = tag_with_class(self.sheet(), 'don-install')
        self.assertTrue(modal, '소개 모달의 .ab-install 이 사라졌습니다')
        self.assertTrue(hint, '.don-install 이 없습니다')
        # 한국어 원문 — 화면 본문 전체가 같은 문구여야 ZH·ES 사전 키와 맞는다
        ko = re.search(r'>([^<>]+)</p>$', hint).group(1)
        self.assertEqual(ko, KO_TEXT)
        # data-en / data-ja 도 모달과 똑같이 재사용
        for attr, val in (('data-en', EN_TEXT), ('data-ja', JA_TEXT)):
            mh = re.search(r'%s="([^"]*)"' % attr, hint)
            mm = re.search(r'%s="([^"]*)"' % attr, modal)
            self.assertIsNotNone(mh, 'don-install 에 %s 가 없습니다' % attr)
            self.assertEqual(mh.group(1), val)
            self.assertEqual(mh.group(1), mm.group(1))
        # 소개 모달의 설치 안내는 그대로 유지된다
        self.assertEqual(re.search(r'>([^<>]+)</p>$', modal).group(1), KO_TEXT)

    def test_hint_is_plain_text_not_a_button(self):
        # 안내 문구일 뿐 눌러야 하는 버튼이 아니다(운영자 후원 버튼 #donBtn 은 그대로).
        hint = tag_with_class(self.sheet(), 'don-install')
        self.assertTrue(hint.startswith('<p class="don-install"'))
        self.assertNotIn('<button', hint)
        self.assertNotIn('data-en-attr', hint)
        # 문구 전체를 감싸는 한 덩어리 — 자식 요소로 쪼개지 않는다
        inner = hint[hint.index('>') + 1:hint.rindex('</p>')]
        self.assertNotIn('<', inner)

    def test_only_one_don_install_hint(self):
        self.assertEqual(self.html.count('class="don-install"'), 1)


class DonInstallCssTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def rule(self, selector):
        i = self.html.index(selector)
        j = self.html.index('}', i)
        return self.html[i:j + 1]

    def test_default_is_hidden_so_desktop_never_shows_it(self):
        base = self.rule('.don-install{')
        self.assertIn('display:none', base.replace(' ', ''))
        self.assertIn('font-size:12px', base.replace(' ', ''))
        self.assertIn('border-radius:', base)
        self.assertIn('border:1px solid rgba(41,98,255,.28)', base)
        self.assertIn('flex:0 0 auto', base)

    def test_shown_only_on_phone_media_and_not_wide_mode(self):
        # 기본 display:none 을 뒤집는 규칙은 폰 폭 미디어쿼리 안에서만,
        # 넓은 화면 모드(data-wide)가 아닐 때만 적용된다.
        m = re.search(r'@media \(max-width:767px\)\{\s*html:not\(\[data-wide\]\) \.don-install\{display:block;\}\s*\}', self.html)
        self.assertIsNotNone(m, '폰 전용 .don-install 표시 규칙이 없습니다')
        # 미디어쿼리 밖에서 .don-install 을 block 으로 켜는 규칙이 없어야 PC에서 숨는다
        outside = self.html.replace(m.group(0), '')
        for mm in re.finditer(r'\.don-install\{([^}]*)\}', outside):
            self.assertNotIn('display:block', mm.group(1).replace(' ', ''))
        # 넓은 화면 판정은 JS 의 data-wide(760px 이상)와 같은 모드 기준을 쓴다
        self.assertIn("window.innerWidth >= 760) document.documentElement.setAttribute('data-wide'", self.html)

    def test_light_theme_box_is_readable(self):
        lt = self.rule('html[data-theme="light"] .don-install{')
        self.assertIn('background:rgba(41,98,255,.07)', lt)
        self.assertIn('border-color:rgba(41,98,255,.22)', lt)
        # 글자색은 테마 변수(--tx)를 쓴다 — 다크·라이트 모두 대비가 유지된다
        self.assertIn('color:var(--tx)', self.rule('.don-install{'))

    def test_hint_wraps_within_the_box_and_respects_safe_area(self):
        base = self.rule('.don-install{')
        # 좁은 폰에서도 넘치지 않게 줄바꿈 규칙
        self.assertIn('word-break:keep-all', base)
        self.assertIn('overflow-wrap:break-word', base)
        # 시트는 홈 바 안전영역을 padding-bottom 으로 비워 둔다 — 안내 상자는 그 위에 놓인다
        sheet_css = self.html[self.html.index('  .sheet{'):]
        sheet_css = sheet_css[:sheet_css.index('}') + 1]
        self.assertIn('padding-bottom:max(12px, env(safe-area-inset-bottom))', sheet_css)
        # 상자 좌우 여백은 12px — 화면 밖으로 넘치지 않는다
        self.assertIn('margin:2px 12px 2px', base)


class DonInstallI18nTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.zh = dict_block(self.html, 'ZH', '// ← ZH 끝')
        self.es = dict_block(self.html, 'ES', '// ← ES 끝')

    def test_five_languages_cover_the_hint(self):
        # ko(원문)·en(data-en)·ja(data-ja) + tw(ZH 사전)·es(ES 사전)
        self.assertEqual(self.zh.get(KO_TEXT), TW_TEXT)
        self.assertEqual(self.es.get(KO_TEXT), ES_TEXT)

    def test_dictionaries_have_no_hangul_left_in_the_hint(self):
        hangul = re.compile('[\uac00-\ud7a3]')
        self.assertIsNotNone(self.zh.get(KO_TEXT))
        self.assertIsNotNone(self.es.get(KO_TEXT))
        self.assertIsNone(hangul.search(self.zh[KO_TEXT]))
        self.assertIsNone(hangul.search(self.es[KO_TEXT]))
        self.assertIsNone(hangul.search(EN_TEXT))
        self.assertIsNone(hangul.search(JA_TEXT))

    def test_apply_lang_static_translates_data_en_elements(self):
        # data-en 이 붙은 요소는 applyLangStatic 이 언어에 맞춰 글자를 바꾼다
        # (tw·es 는 한국어 원문을 키로 ZH·ES 사전을 본다).
        i = self.html.index('function applyLangStatic() {')
        body = self.html[i:i + 1800]
        self.assertIn("querySelectorAll('[data-en]')", body)
        self.assertIn("if (LANG === 'tw') return ZH[ko] || en || ko;", body)
        self.assertIn("if (LANG === 'es') return ES[ko] || en || ko;", body)
        self.assertIn("if (LANG === 'ja') return ja || JA[ko] || en || ko;", body)
        self.assertIn("n.textContent = pick(n.__ko, en, ja);", body)


if __name__ == '__main__':
    unittest.main()
