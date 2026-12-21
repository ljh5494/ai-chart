"""📱 홈 화면에 앱으로 추가 방법 버튼 · 안내 팝업 검증 (2026-12-22).

대표님 요청: "그럼 저기에 앱으로 추가 하는 방법으로 버튼을 만들고 누르면 하는 방법을 간단히 뜨게 해줘"

1) 설치 안내 세 곳(.safecta-install 하단 CTA · .don-install 후원 서랍 · .ab-install 소개 창)이
   <button type="button" ... data-a2hs-open> 버튼이고, 세 곳 모두 같은 짧은 문구(5개 언어)를 쓴다.
2) 누르면 #modal-a2hs 팝업이 열린다(openA2hs → el.a2hs.hidden = false).
   Esc(KB_MODALS 맨 앞) · 바깥 터치 · [닫기] 버튼으로 닫힌다.
3) 팝업 내용: iPhone(Safari) 3단계 · Android(Chrome) 2단계 · 인앱 브라우저 배지(UA 감지) ·
   [🔗 주소 복사](#a2hsCopy) · [닫기](#a2hsClose) · (beforeinstallprompt 가 있으면) [바로 설치하기](#a2hsInstallDirect).
4) 주소 복사: https://aichartping.com/?r=a2hs (비한국어 화면은 &lang=...) → copyText → toast 안내.
5) 5개 언어: ko 원문 + data-en + data-ja + ZH·ES 사전(한국어 원문이 key). ZH·ES·EN·JA 값에 한글 없음.
6) CSS: 다크·라이트 모두 읽기 좋은 배지·단계 목록·직접 설치 버튼, [hidden] 숨김 유지,
   광고 유입(?r=ig-ad-*)에서 .safecta 를 숨기는 기존 규칙 그대로.

화면 없이 도는 단위 검사(HTML·CSS·사전 문자열 비교)다.
"""
import html as H
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')
HANGUL = re.compile('[\uac00-\ud7a3]')

KO_LABEL = '📱 홈 화면에 앱으로 추가 방법 ›'
EN_LABEL = '📱 How to add to your home screen ›'
JA_LABEL = '📱 ホーム画面に追加する方法 ›'
TW_LABEL = '📱 如何加到主畫面當 App ›'
ES_LABEL = '📱 Cómo añadir a la pantalla de inicio ›'

KO_TITLE = '📱 홈 화면에 앱으로 추가'
KO_INAPP = '지금 앱 안 브라우저로 열려 있어요 — 먼저 Safari나 Chrome으로 열어 주세요'
KO_IOS1 = ('카톡·인스타·네이버 같은 앱 안 브라우저라면 ⋯ → 「Safari로 열기」 '
           '(또는 아래 주소 복사 → Safari에 붙여넣기)')
KO_IOS2 = '하단의 공유(↑) 버튼 누르기'
KO_IOS3 = '아래로 내려 「홈 화면에 추가」 선택 (안 보이면 「더 보기」·「동작 편집」)'
KO_AND1 = '오른쪽 위 ⋮ 메뉴 누르기'
KO_AND2 = '「앱 설치」 또는 「홈 화면에 추가」 선택'
KO_DIRECT = '바로 설치하기'
KO_COPY = '🔗 주소 복사'
KO_CLOSE = '닫기'

TW = {
    KO_LABEL: TW_LABEL,
    KO_TITLE: '📱 加到主畫面當 App',
    KO_INAPP: '目前在 App 內建瀏覽器中 — 請先用 Safari 或 Chrome 開啟',
    KO_IOS1: '若在 App 內建瀏覽器（KakaoTalk、Instagram、NAVER 等）：點 ⋯ →「在 Safari 中開啟」（或按下方「複製網址」→ 貼到 Safari）',
    KO_IOS2: '按下方的分享（↑）按鈕',
    KO_IOS3: '往下滑，選「加到主畫面」（找不到時：「更多」／「編輯動作」）',
    KO_AND1: '點右上角的 ⋮ 選單',
    KO_AND2: '選「安裝應用程式」或「加到主畫面」',
    KO_DIRECT: '立即安裝',
    KO_COPY: '🔗 複製網址',
    KO_CLOSE: '關閉',
}
ES = {
    KO_LABEL: ES_LABEL,
    KO_TITLE: '📱 Añadir a la pantalla de inicio',
    KO_INAPP: 'Estás en el navegador integrado de una app — ábrelo primero en Safari o Chrome',
    KO_IOS1: 'Si estás en el navegador de una app (KakaoTalk, Instagram, Naver…): toca ⋯ → «Abrir en Safari» (o copia la dirección y pégala en Safari)',
    KO_IOS2: 'Toca el botón Compartir (↑) de abajo',
    KO_IOS3: 'Baja y elige «Añadir a pantalla de inicio» (si no aparece: Más / Editar acciones)',
    KO_AND1: 'Toca el menú ⋮ de arriba a la derecha',
    KO_AND2: 'Elige «Instalar app» o «Añadir a pantalla de inicio»',
    KO_DIRECT: 'Instalar ahora',
    KO_COPY: '🔗 Copiar dirección',
    KO_CLOSE: 'Cerrar',
}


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


def modal_block(html):
    i = html.index('<div class="modal" id="modal-a2hs" hidden>')
    j = html.index('<!-- 광고·제휴 문의 보내기', i)
    return html[i:j]


def tag_with_class(html, cls):
    m = re.search(r'<[a-z]+\b[^>]*\bclass="[^"]*\b%s\b[^"]*"[^>]*>[\s\S]*?</[a-z]+>' % re.escape(cls), html)
    return m.group(0) if m else ''


def js_func_body(html, name):
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\([^)]*\)\s*{', html)
    if not m:
        raise AssertionError('함수를 찾지 못했습니다: ' + name)
    i = m.end()
    depth = 1
    while i < len(html) and depth:
        c = html[i]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
        elif c in '\'"`':
            q = c
            i += 1
            while i < len(html):
                if html[i] == '\\':
                    i += 2
                    continue
                if html[i] == q:
                    break
                i += 1
        i += 1
    return html[m.end():i]


class A2hsTriggerButtonsTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_three_install_hints_are_now_tap_buttons(self):
        # 기존 정적 안내 <p> 3곳이 모두 <button type="button" ... data-a2hs-open> 로 바뀌었다
        self.assertEqual(len(re.findall(r'<button[^>]*\bdata-a2hs-open\b', self.html)), 3)
        for cls in ('safecta-install', 'don-install', 'ab-install'):
            self.assertIn('<button type="button" class="%s" data-a2hs-open' % cls, self.html)
            self.assertNotIn('<p class="%s"' % cls, self.html)
        # 세 버튼 모두 타입 지정(폼 전송 방지)과 팝업을 여는 표식이 있다
        for m in re.finditer(r'<button[^>]*data-a2hs-open[^>]*>', self.html):
            self.assertIn('type="button"', m.group(0))

    def test_all_three_share_the_same_short_label_and_translations(self):
        for cls in ('safecta-install', 'don-install', 'ab-install'):
            b = tag_with_class(self.html, cls)
            self.assertTrue(b, '.%s 버튼이 없습니다' % cls)
            self.assertEqual(re.search(r'>([^<>]+)</button>$', b).group(1), KO_LABEL)
            self.assertIn('data-en="%s"' % EN_LABEL, b)
            self.assertIn('data-ja="%s"' % JA_LABEL, b)

    def test_label_is_short_enough_for_one_tap_and_keeps_ad_inflow_rule(self):
        # 광고 유입(?r=ig-ad-*)에서는 하단 .safecta 를 숨기는 기존 규칙 그대로
        self.assertIn('html[data-ad-inflow] .safecta{display:none !important;}', self.html)
        # 짧은 문구 — 기존 두 줄짜리 설명보다 짧다
        self.assertLess(len(KO_LABEL), 30)

    def test_five_languages_cover_the_button_label(self):
        zh = dict_block(self.html, 'ZH', '// ← ZH 끝')
        es = dict_block(self.html, 'ES', '// ← ES 끝')
        self.assertEqual(zh.get(KO_LABEL), TW_LABEL)
        self.assertEqual(es.get(KO_LABEL), ES_LABEL)
        for text in (EN_LABEL, JA_LABEL, TW_LABEL, ES_LABEL):
            self.assertIsNone(HANGUL.search(text), text)


class A2hsModalMarkupTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.modal = modal_block(self.html)

    def test_modal_exists_hidden_with_all_parts(self):
        self.assertIn('<div class="modal" id="modal-a2hs" hidden>', self.html)
        for part in ('id="a2hsTitle"', 'id="a2hsInApp"', 'id="a2hsIos"', 'id="a2hsAnd"',
                     'id="a2hsInstallDirect"', 'id="a2hsCopy"', 'id="a2hsClose"'):
            self.assertIn(part, self.modal, '%s 가 팝업에 없습니다' % part)
        # 인앱 배지와 직접 설치 버튼은 기본이 숨김(hidden) — 열 때 조건에 맞춰 보여 준다
        self.assertRegex(self.modal, r'<div class="a2hs-inapp" id="a2hsInApp" hidden\b')
        self.assertRegex(self.modal, r'<button type="button" class="a2hs-direct" id="a2hsInstallDirect" hidden\b')

    def test_ios_has_three_steps_and_android_two(self):
        ios = self.modal[self.modal.index('id="a2hsIos"'):self.modal.index('id="a2hsAnd"')]
        andr = self.modal[self.modal.index('id="a2hsAnd"'):self.modal.index('id="a2hsInstallDirect"')]
        self.assertEqual(ios.count('<li '), 3)
        self.assertEqual(andr.count('<li '), 2)
        for text in (KO_IOS1, KO_IOS2, KO_IOS3):
            self.assertIn(text, ios)
        for text in (KO_AND1, KO_AND2):
            self.assertIn(text, andr)
        # 단계 순서: 공유 버튼 → 홈 화면에 추가 / Android 는 메뉴 → 설치·추가
        self.assertIn('공유(↑)', ios)
        self.assertIn('홈 화면에 추가', ios)
        self.assertIn('⋮', andr)
        self.assertIn('앱 설치', andr)

    def test_buttons_and_static_texts(self):
        self.assertIn('>%s<' % KO_TITLE, self.modal)
        self.assertIn('>%s<' % KO_INAPP, self.modal)
        self.assertIn('>%s<' % KO_DIRECT, self.modal)
        copy = tag_with_class(self.modal, 'primary')
        self.assertIn('id="a2hsCopy"', copy)
        self.assertEqual(re.search(r'>([^<>]+)</button>$', copy).group(1), KO_COPY)
        close = self.modal[self.modal.index('id="a2hsClose"') - 80:]
        self.assertIn('id="a2hsClose"', close)
        self.assertIn('>%s</button>' % KO_CLOSE, close)


class A2hsModalI18nTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.modal = modal_block(self.html)
        self.zh = dict_block(self.html, 'ZH', '// ← ZH 끝')
        self.es = dict_block(self.html, 'ES', '// ← ES 끝')

    def test_every_static_string_in_the_modal_is_covered_in_five_languages(self):
        nodes = []
        for m in re.finditer(r'<([a-zA-Z0-9]+)\b([^>]*\bdata-en="[^"]*"[^>]*)>(.*?)</\1>', self.modal, re.S):
            attrs, inner = m.group(2), m.group(3)
            self.assertNotIn('data-en-attr', attrs)
            ko = H.unescape(re.sub(r'<[^>]+>', '', inner)).strip()
            if not ko or not HANGUL.search(ko):
                continue
            nodes.append(ko)
            self.assertIn(ko, self.zh, '번체 사전에 빠진 문구: %s' % ko[:40])
            self.assertIn(ko, self.es, '스페인어 사전에 빠진 문구: %s' % ko[:40])
            self.assertRegex(attrs, r'\bdata-ja="[^"]+"', '일본어 data-ja 가 없는 문구: %s' % ko[:40])
            self.assertIn(ko, ES, '테스트 표에 없는 문구: %s' % ko[:40])
        # 모든 문구가 실제로 팝업에 있다
        for ko in (KO_TITLE, KO_INAPP, KO_IOS1, KO_IOS2, KO_IOS3, KO_AND1, KO_AND2, KO_DIRECT, KO_COPY):
            self.assertIn(ko, nodes)

    def test_dictionary_values_match_and_have_no_hangul(self):
        for ko, tw in TW.items():
            self.assertEqual(self.zh.get(ko), tw, '번체 번역이 다릅니다: %s' % ko[:30])
            self.assertIsNone(HANGUL.search(tw), tw)
        for ko, es in ES.items():
            self.assertEqual(self.es.get(ko), es, '스페인어 번역이 다릅니다: %s' % ko[:30])
            self.assertIsNone(HANGUL.search(es), es)
        # 팝업의 data-ja·data-en 값에도 한글이 없다
        for m in re.finditer(r'data-(?:en|ja)="([^"]*)"', self.modal):
            self.assertIsNone(HANGUL.search(H.unescape(m.group(1))), m.group(1)[:40])

    def test_apply_lang_static_covers_the_modal_nodes(self):
        # data-en 이 붙은 노드는 applyLangStatic 이 언어에 맞춰 글자를 바꾼다(팝업 포함)
        i = self.html.index('function applyLangStatic() {')
        body = self.html[i:i + 1800]
        self.assertIn("querySelectorAll('[data-en]')", body)
        self.assertIn("if (LANG === 'es') return ES[ko] || en || ko;", body)
        self.assertIn("if (LANG === 'tw') return ZH[ko] || en || ko;", body)


class A2hsModalCssTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def rule(self, selector):
        i = self.html.index(selector)
        j = self.html.index('}', i)
        return self.html[i:j + 1]

    def test_install_buttons_have_pointer_and_font_reset(self):
        for sel in ('.safecta-install{', '.don-install{', '.ab-install{'):
            body = self.rule(sel)
            self.assertIn('cursor:pointer', body, sel)
            self.assertIn('font-family:inherit', body, sel)
        # 누를 때 살짝 진해지는 피드백 — 다크·라이트 모두
        self.assertIn('.safecta-install:active,.don-install:active,.ab-install:active{', self.html)
        self.assertIn('html[data-theme="light"] .safecta-install:active', self.html)

    def test_inapp_badge_and_steps_are_readable_in_both_themes(self):
        badge = self.rule('.a2hs-inapp{')
        self.assertIn('font-size:12px', badge)
        self.assertIn('border:1px solid', badge)
        lt = self.rule('html[data-theme="light"] .a2hs-inapp{')
        self.assertIn('color:#6b4a00', lt)
        steps = self.rule('.a2hs-steps{')
        self.assertIn('font-size:12px', steps)
        self.assertIn('color:var(--tx)', steps)
        self.assertIn('line-height:1.55', steps)
        self.assertIn('.a2hs-steps li{', self.html)

    def test_direct_install_button_and_hidden_rule(self):
        direct = self.rule('.a2hs-direct{')
        self.assertIn('display:block', direct)
        # [주소 복사](파란 단색)와 구분되는 보라-파랑 그라데이션
        self.assertIn('background:linear-gradient(135deg,rgba(41,98,255,.92),rgba(150,90,255,.9))', direct)
        self.assertIn('color:#fff', direct)
        # display:block 이 [hidden] 의 기본 숨김을 덮지 않게 명시 규칙을 둔다
        self.assertIn('.a2hs-direct[hidden]{display:none;}', self.html)


class A2hsModalJsTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.modal = modal_block(self.html)

    def test_element_map_and_modal_wiring(self):
        for key, ident in (('a2hs', 'modal-a2hs'), ('a2hsClose', 'a2hsClose'), ('a2hsCopy', 'a2hsCopy'),
                           ('a2hsInApp', 'a2hsInApp'), ('a2hsIos', 'a2hsIos'), ('a2hsAnd', 'a2hsAnd'),
                           ('a2hsInstallDirect', 'a2hsInstallDirect')):
            self.assertIn("%s: $('%s')" % (key, ident), self.html)
        self.assertIn("var a2hsBtns = document.querySelectorAll('[data-a2hs-open]');", self.html)
        self.assertIn('openA2hs();', self.html)
        self.assertIn("if (el.a2hsClose) el.a2hsClose.addEventListener('click', closeA2hs);", self.html)
        self.assertIn("if (el.a2hs) el.a2hs.addEventListener('click', function (ev) { if (ev.target === el.a2hs) closeA2hs(); });",
                      self.html)

    def test_open_shows_os_specific_steps_and_inapp_badge(self):
        body = js_func_body(self.html, 'openA2hs')
        self.assertIn('el.a2hs.hidden = false;', body)
        self.assertIn('el.a2hsInApp.hidden = !A2HS_INAPP;', body)
        self.assertIn('el.a2hsIos.hidden = A2HS_AND;', body)
        self.assertIn('el.a2hsAnd.hidden = A2HS_IOS;', body)
        self.assertIn('el.a2hsInstallDirect.hidden = !A2HS_PROMPT;', body)
        close = js_func_body(self.html, 'closeA2hs')
        self.assertIn('el.a2hs.hidden = true;', close)

    def test_inapp_browser_detection_covers_kakaotalk_instagram_naver_line_twitter(self):
        i = self.html.index('var A2HS_INAPP = /')
        line = self.html[i:self.html.index(';', i)]
        for token in ('KAKAOTALK', 'Instagram', 'FBAN', 'FBAV', 'NAVER', 'Line\\/', 'Twitter', 'DaumApps'):
            self.assertIn(token, line, '인앱 브라우저 감지에 %s 가 없습니다' % token)
        self.assertIn("var A2HS_IOS = /iPhone|iPad|iPod/.test(navigator.userAgent)", self.html)
        self.assertIn("var A2HS_AND = /Android/i.test(navigator.userAgent);", self.html)

    def test_escape_closes_the_a2hs_modal_first(self):
        # 두 겹(소개 창 위에 앱 추가 팝업)일 때도 팝업부터 닫히게 KB_MODALS 맨 앞에 둔다
        self.assertIn("var KB_MODALS = ['modal-a2hs', 'modal-text'", self.html)
        esc = js_func_body(self.html, 'kbEscape')
        self.assertIn('else m.hidden = true;', esc)

    def test_copy_address_button_copies_the_canonical_url_and_toasts(self):
        url = js_func_body(self.html, 'a2hsUrl')
        self.assertIn("'https://aichartping.com/?r=a2hs'", url)
        self.assertIn("'&lang=' + encodeURIComponent(LANG)", url)
        i = self.html.index("if (el.a2hsCopy) el.a2hsCopy.addEventListener('click'")
        body = self.html[i:i + 1400]
        self.assertIn('copyText(a2hsUrl()).then(function (ok) {', body)
        self.assertIn("toast(t('주소를 복사했어요", body)
        self.assertIn("주소를 복사했어요 — Safari 주소창에 붙여넣어 열어 주세요", body)
        self.assertIn("'Address copied — paste it into the Safari address bar'", body)
        self.assertIn("'Dirección copiada — pégala en la barra de Safari'", body)

    def test_beforeinstallprompt_enables_direct_install_button(self):
        i = self.html.index("window.addEventListener('beforeinstallprompt'")
        body = self.html[i:i + 500]
        self.assertIn('ev.preventDefault();', body)
        self.assertIn('A2HS_PROMPT = ev;', body)
        j = self.html.index("if (el.a2hsInstallDirect) el.a2hsInstallDirect.addEventListener('click'")
        click = self.html[j:j + 700]
        self.assertIn('var ev = A2HS_PROMPT;', click)
        self.assertIn('try { ev.prompt(); } catch (e) {}', click)
        self.assertIn('ev.userChoice.then', click)
        self.assertIn("window.addEventListener('appinstalled'", self.html)


class A2hsDeploySyncTest(unittest.TestCase):
    def test_deployed_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/ 사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), read(INDEX))


if __name__ == '__main__':
    unittest.main()
