"""메인 차트 화면 맨 아래(안심 한 줄 밑 빈 공간) — 핸드폰 모드 전용 앱 설치 안내·광고/제휴·텔레그램 문의 검증.

2026-12-19 사용자가 아이폰 스크린샷(IMG_1674)의 빈 공간을 화살표로 가리키며
"홈화면에 앱으로 추가 문구를 저기 화살표친 빈공간에 넣어줘 그리고 밑에 작게 광고 환영 텔레그램 문의도 넣어줘"라고 요청했다.
  1) 마크업: #app 맨 아래 .safefoot(#safeFoot) 바로 다음에 .safecta(#safeCta)가 온다.
     안에 ① .safecta-install(소개 모달 .ab-install 과 같은 문구·data-en·data-ja) ② 작은 문의 버튼 #safeCtaInq.
  2) 표시: 기본 display:none, 폰 폭(767px 이하)이면서 넓은 화면 모드(data-wide)가 아닐 때만 flex. PC 에서는 숨는다.
  3) 5개 언어: ko(원문)·en(data-en)·ja(data-ja)·tw(ZH 사전)·es(ES 사전).
  4) 테마: 다크·라이트 모두 은은한 푸른 둥근 박스(앱 설치)와 작은 파란 글씨(문의 버튼).
  5) 안전영역: 폰에서는 .safecta 가 safe-area-inset-bottom 여백을 대신 맡고 .safefoot 은 아랫여백을 줄인다.
  6) 동작: #safeCtaInq 를 누르면 기존 문의 창(openInquiry('ad') → #modal-inquiry)이 열려
     적은 글이 운영자 텔레그램으로 간다. 화면에 공개 텔레그램 아이디·t.me 주소는 두지 않는다.

화면 없이 도는 단위 검사(HTML·CSS·사전 문자열 비교)다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')

KO_INSTALL = ('📱 홈 화면에 앱으로 추가 — iPhone은 공유 → 홈 화면에 추가, '
              'Android는 메뉴 → 앱 설치')
EN_INSTALL = ('📱 Add it to your home screen — iPhone: Share → Add to Home Screen / '
              'Android: Menu → Install app')
JA_INSTALL = ('📱 ホーム画面にアプリとして追加 — iPhone: 共有 → ホーム画面に追加 / '
              'Android: メニュー → アプリをインストール')

KO_INQ = '광고·제휴 환영 · 텔레그램 문의'
EN_INQ = 'Ads · partnerships welcome · Telegram inquiry'
JA_INQ = '広告・提携 歓迎 · Telegram お問い合わせ'
TW_INQ = '歡迎廣告・合作 · Telegram 洽詢'
ES_INQ = 'Publicidad y colaboraciones · consulta por Telegram'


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


def cta_block(html):
    i = html.index('<div class="safecta" id="safeCta">')
    j = html.index('</div>', html.index('</button>', i)) + len('</div>')
    return html[i:j]


class SafeCtaMarkupTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_cta_sits_inside_app_right_below_safe_foot(self):
        foot_end = self.html.index('</div>', self.html.index('id="safeFoot"')) + len('</div>')
        cta = self.html.index('<div class="safecta" id="safeCta">')
        # 안심 한 줄(.safefoot) 닫힘 뒤, #app 이 닫히기 전
        self.assertLess(foot_end, cta)
        app_end = self.html.index('</div>\n\n<div class="scrim"', cta)
        self.assertLess(cta, app_end)
        # 툴바(</footer>) → 안심 한 줄 → .safecta 순서
        self.assertLess(self.html.index('</footer>'), self.html.index('id="safeFoot"'))
        self.assertLess(self.html.index('id="safeFoot"'), cta)
        # 안심 한 줄과 .safecta 사이에 다른 화면 요소가 없다(주석만)
        between = self.html[foot_end:cta]
        between = re.sub(r'<!--[\s\S]*?-->', '', between)
        self.assertEqual(between.strip(), '')

    def test_install_line_reuses_the_about_modal_text_and_attributes(self):
        modal = tag_with_class(self.html, 'ab-install')
        hint = tag_with_class(self.html, 'safecta-install')
        self.assertTrue(modal, '소개 모달의 .ab-install 이 사라졌습니다')
        self.assertTrue(hint, '.safecta-install 이 없습니다')
        self.assertEqual(re.search(r'>([^<>]+)</p>$', hint).group(1), KO_INSTALL)
        for attr, val in (('data-en', EN_INSTALL), ('data-ja', JA_INSTALL)):
            mh = re.search(r'%s="([^"]*)"' % attr, hint)
            mm = re.search(r'%s="([^"]*)"' % attr, modal)
            self.assertIsNotNone(mh, 'safecta-install 에 %s 가 없습니다' % attr)
            self.assertEqual(mh.group(1), val)
            self.assertEqual(mh.group(1), mm.group(1))

    def test_inquiry_button_is_small_clickable_and_has_three_inline_languages(self):
        b = tag_with_class(self.html, 'safecta-inq')
        self.assertTrue(b, '.safecta-inq 버튼이 없습니다')
        self.assertTrue(b.startswith('<button type="button" class="safecta-inq" id="safeCtaInq"'))
        # 문의 버튼은 <p> 설치 안내 바로 밑에 온다
        blk = cta_block(self.html)
        self.assertLess(blk.index('class="safecta-install"'), blk.index('id="safeCtaInq"'))
        self.assertEqual(re.search(r'>([^<>]+)</button>$', b).group(1), KO_INQ)
        self.assertIn('data-en="%s"' % EN_INQ, b)
        self.assertIn('data-ja="%s"' % JA_INQ, b)
        self.assertNotIn('data-en-attr', b)

    def test_no_public_telegram_handle_or_address_is_printed(self):
        blk = cta_block(self.html)
        for bad in ('t.me/', 'telegram.me', '@Aichart', '@aichart', 'ljh5494', 'http'):
            self.assertNotIn(bad, blk)
        # 문의 버튼은 기존 문의 창 경로만 쓴다(가짜 텔레그램 아이디를 만들지 않는다)
        self.assertNotIn('t.me/', self.html)

    def test_previous_watch_sheet_hint_is_still_there(self):
        # 7e6a6a7 의 종목 서랍 안 .don-install 은 그대로 둔다(중복이지만 가벼운 안내).
        self.assertEqual(self.html.count('class="don-install"'), 1)


class SafeCtaCssTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def rule(self, selector):
        i = self.html.index(selector)
        j = self.html.index('}', i)
        return self.html[i:j + 1]

    def test_default_is_hidden_so_desktop_never_shows_it(self):
        base = self.rule('.safecta{')
        flat = base.replace(' ', '')
        self.assertIn('display:none', flat)
        self.assertIn('flex-direction:column', flat)
        self.assertIn('flex:0 0 auto', base)
        self.assertIn('background:var(--panel)', flat)

    def test_shown_only_on_phone_media_and_not_wide_mode(self):
        m = re.search(
            r'@media \(max-width:767px\)\{\s*'
            r'html:not\(\[data-wide\]\) \.safecta\{display:flex;\}\s*'
            r'html:not\(\[data-wide\]\) \.safefoot\{padding:2px 8px 1px;line-height:1\.3;\}\s*\}',
            self.html)
        self.assertIsNotNone(m, '폰 전용 .safecta 표시 규칙이 없습니다')
        outside = self.html.replace(m.group(0), '')
        for mm in re.finditer(r'\.safecta\{([^}]*)\}', outside):
            self.assertNotIn('display:flex', mm.group(1).replace(' ', ''))
        # 넓은 화면 판정은 JS 의 data-wide(760px 이상)와 같은 모드 기준을 쓴다
        self.assertIn("window.innerWidth >= 760) document.documentElement.setAttribute('data-wide'", self.html)

    def test_install_box_is_soft_blue_rounded_in_both_themes(self):
        inst = self.rule('.safecta-install{')
        self.assertIn('border-radius:9px', inst)
        self.assertIn('background:rgba(41,98,255,.10)', inst)
        self.assertIn('border:1px solid rgba(41,98,255,.28)', inst)
        self.assertIn('color:var(--tx)', inst)
        lt = self.rule('html[data-theme="light"] .safecta-install{')
        self.assertIn('background:rgba(41,98,255,.07)', lt)
        self.assertIn('border-color:rgba(41,98,255,.22)', lt)

    def test_inquiry_button_is_small_and_readable_in_both_themes(self):
        inq = self.rule('.safecta-inq{')
        self.assertIn('font-size:12px', inq)
        self.assertIn('border:0', inq)
        self.assertIn('background:transparent', inq)
        self.assertIn('color:#8ea9ff', inq)           # 다크 테마
        lt = self.rule('html[data-theme="light"] .safecta-inq{')
        self.assertIn('color:#1f56e0', lt)             # 라이트 테마

    def test_cta_takes_over_the_home_bar_safe_area_on_phone(self):
        # 2026-12-19: 숨은 시트 그림자를 없애고, 억지 28px 최소값 없이 홈 인디케이터 여백만 둔다
        base = self.rule('.safecta{')
        self.assertIn('env(safe-area-inset-bottom)', base)
        self.assertIn('padding:2px 10px calc(2px + env(safe-area-inset-bottom))', base)
        self.assertNotIn('max(28px', base)
        # 기본 .safefoot 의 안전영역 규칙은 그대로(PC 등 .safecta 가 숨을 때 safefoot 이 맡는다)
        foot = self.html.split('.safefoot{', 1)[1].split('}', 1)[0]
        self.assertIn('env(safe-area-inset-bottom)', foot)

    def test_cta_is_compact_so_the_chart_gets_the_height(self):
        # 설치 안내 상자·문의 버튼의 위아래 여백과 줄간격을 줄여 차트 영역을 넓혔다
        self.assertIn('padding:4px 8px;border-radius:9px', self.rule('.safecta-install{'))
        self.assertIn('font-size:12px;line-height:1.35', self.rule('.safecta-install{'))
        self.assertIn('padding:1px 8px;border-radius:7px', self.rule('.safecta-inq{'))
        self.assertIn('font-size:12px;line-height:1.3', self.rule('.safecta-inq{'))
        self.assertIn('gap:1px', self.rule('.safecta{'))

    def test_text_wraps_within_the_box(self):
        inst = self.rule('.safecta-install{')
        self.assertIn('word-break:keep-all', inst)
        self.assertIn('overflow-wrap:break-word', inst)
        self.assertIn('width:100%', inst)
        self.assertIn('max-width:440px', inst)


class SafeCtaBottomBandFixTest(unittest.TestCase):
    """2026-12-19 아이폰 실제 화면(IMG_1676)의 '회색 그림자 띠 + 맨 밑 흰 빈 공간' 근본 수정."""

    def setUp(self):
        self.html = read(INDEX)

    def test_hidden_sheets_paint_nothing_so_no_shadow_band(self):
        # 닫힌 시트는 visibility:hidden + box-shadow 없음 — 화면 밑으로 새어 나오던 그림자 띠 제거
        m = re.search(r'\.sheet:not\(\.on\)\{([^}]*)\}', self.html)
        self.assertIsNotNone(m, '닫힌 시트를 감추는 규칙이 없습니다')
        body = m.group(1).replace(' ', '')
        self.assertIn('visibility:hidden', body)
        self.assertIn('box-shadow:none!important', body)
        self.assertIn('visibility0slinear.22s', body)   # 닫히는 0.22초가 끝난 뒤 감춘다
        # 여는 순간(.on)에는 바로 보이고 transform 애니메이션만 유지
        on = re.search(r'\.sheet\.on\{visibility:visible;([^}]*)\}', self.html)
        self.assertIsNotNone(on, '열린 시트를 바로 보이게 하는 규칙이 없습니다')
        self.assertIn('transition:transform .22s cubic-bezier(.22,.85,.24,1)', on.group(1))
        self.assertIn('.sheet.on{transform:translateY(0);}', self.html)
        # 원래의 시트 열림·드래그 규칙은 그대로
        self.assertIn('.sheet.dragging{transition:none !important', self.html)
        self.assertIn('html[data-wide] .sheet.ai.on{transform:translateX(0);}', self.html)
        self.assertIn("s.classList.add('on');", self.html)
        self.assertIn("s.classList.remove('on');", self.html)

    def test_ios_standalone_uses_full_screen_100vh_not_dvh(self):
        # iOS 26 홈 화면 앱은 100dvh 가 상태줄 높이만큼 짧아 맨 밑에 흰 띠가 남는다(WebKit 313800)
        i = self.html.index('@media (display-mode: standalone), (display-mode: fullscreen){')
        blk = self.html[i:self.html.index('}', self.html.index('#app{height:100vh;}', i)) + 1]
        self.assertIn('html,body{height:100vh;}', blk)
        self.assertIn('#app{height:100vh;}', blk)
        # 브라우저 탭은 종전처럼 100dvh (주소줄 접힘·펼침을 따라간다)
        self.assertIn('#app{height:100vh;height:100dvh;', self.html)
        # 이 미디어쿼리는 #app 기본 규칙 뒤에 와야 이긴다
        self.assertLess(self.html.index('#app{height:100vh;height:100dvh;'), i)


class SafeCtaI18nTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.zh = dict_block(self.html, 'ZH', '// ← ZH 끝')
        self.es = dict_block(self.html, 'ES', '// ← ES 끝')

    def test_five_languages_cover_the_inquiry_button(self):
        self.assertEqual(self.zh.get(KO_INQ), TW_INQ)
        self.assertEqual(self.es.get(KO_INQ), ES_INQ)
        hangul = re.compile('[\uac00-\ud7a3]')
        for text in (EN_INQ, JA_INQ, TW_INQ, ES_INQ):
            self.assertIsNone(hangul.search(text), text)

    def test_install_line_has_tw_and_es_dictionary_entries(self):
        # 설치 안내는 기존 .ab-install 키를 그대로 쓰므로 ZH·ES 사전에도 이미 있다
        self.assertIn(KO_INSTALL, self.zh)
        self.assertIn(KO_INSTALL, self.es)

    def test_apply_lang_static_translates_data_en_elements(self):
        i = self.html.index('function applyLangStatic() {')
        body = self.html[i:i + 1800]
        self.assertIn("querySelectorAll('[data-en]')", body)
        self.assertIn("if (LANG === 'tw') return ZH[ko] || en || ko;", body)
        self.assertIn("if (LANG === 'es') return ES[ko] || en || ko;", body)
        self.assertIn("if (LANG === 'ja') return ja || JA[ko] || en || ko;", body)
        self.assertIn("n.textContent = pick(n.__ko, en, ja);", body)


class SafeCtaWiringTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_click_opens_the_existing_inquiry_modal_with_ad_category(self):
        self.assertIn("safeCtaInq: $('safeCtaInq'),", self.html)
        i = self.html.index("if (el.safeCtaInq) el.safeCtaInq.addEventListener('click'")
        body = self.html[i:i + 300]
        self.assertIn("openInquiry('ad')", body)
        self.assertIn('function openInquiry(cat)', self.html)
        self.assertIn('id="modal-inquiry"', self.html)
        # 문의 창은 광고·제휴 분류가 있고, 서버(/api/inquiry)가 운영자 텔레그램으로 보낸다
        self.assertIn('data-cat="ad"', self.html)
        self.assertIn("fetch('/api/inquiry'", self.html)
        self.assertIn('ADMIN_TG_CHAT_ID', read(os.path.join(HERE, '..', 'app.py')))

    def test_block_is_untouched_by_clean_mode(self):
        # 클린 진입(/ja · ?clean=1)은 거래소 초대 링크만 지운다 — 이 안내·문의 버튼은 그대로 남는다
        blk = cta_block(self.html)
        self.assertNotIn('data-ref', blk)
        self.assertNotIn('ab-okx', blk)
        self.assertNotIn('refLinks', blk)


class SafeCtaDeploySyncTest(unittest.TestCase):
    def test_deployed_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/ 사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), read(INDEX))


if __name__ == '__main__':
    unittest.main()
