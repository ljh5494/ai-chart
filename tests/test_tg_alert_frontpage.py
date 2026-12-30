"""🔔 텔레그램 가격 알림 전면 배치 (2026-12-30).

이종혁 님 지시: "텔레그램 알림을 전면 배치하자" (재방문 1명 정체 돌파).

검사하는 것
  1) 첫 화면 랜딩(#landB) — 5개 언어 '🔔 가격 알림' 카드(#lbAlert)가 대결 CTA 아래·
     「만약 그때 샀다면?」(#lbWhatif) 위에 있고, 누르면 랜딩을 걷고 알림 창(#sheet-alert)을 연다.
  2) 차트 화면 상단 — #bellChip 이 늘 보이는 버튼(🔔 + 넓은 화면 '알림' 글자 + 개수)이고,
     폰 폭에서는 아이콘만 남겨 가격·김프·언어 버튼과 겹치지 않는다. 하단 핵심 툴바 #barBell 도
     넓은 화면에서는 '알림' 글자를 붙인다.
  3) 알림 창 — 맨 위에 한 줄 가치 설명 + 지금 가격 기준 −3%·−5%·+3%·+5% 원터치 버튼.
     누르면 기존과 같은 흐름(수평선 하나 + /api/alerts 등록)을 그대로 쓴다. 다섯 언어.
  4) 지키는 것 — 게임 4종·/whatif·다국어 사전(JA·ZH·ES)·기존 알림(전체 코인·조건·반복) 그대로,
     리딩방/매매권유 표현 없음, 봇 토큰·ADMIN_TG_CHAT_ID 같은 비밀값 없음.

    python3 -m pytest tests/test_tg_alert_frontpage.py -q
"""
import importlib
import json
import os
import re
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, 'index.html')
HTML = open(INDEX, encoding='utf-8').read()
HANGUL = re.compile('[\uac00-\ud7a3]')

try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                    # noqa: BLE001
    _PW = False


def _dict(html, name):
    i = html.index('  var %s = {' % name)
    j = html.index('};  // ← %s 끝' % name, i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    return {eval(k): eval(v) for k, v in pairs}


def _fn_body(html, name):
    i = html.index('function ' + name + '(')
    j = html.index('{', html.index(')', i))
    depth = 0
    for k in range(j, len(html)):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
    raise AssertionError('함수 본문을 찾지 못함: %s' % name)


def _landing(html):
    return html[html.index('<div id="landB"'):html.index('<div id="app">')]


ARIA_KO = '알림 — 원하는 가격·급변동을 텔레그램으로'


class LandingAlertCardTest(unittest.TestCase):
    """1) 랜딩의 🔔 가격 알림 카드 — 5개 언어·위치·동작."""

    def setUp(self):
        self.land = _landing(HTML)

    def test_card_sits_between_alt_and_whatif(self):
        self.assertIn('id="lbAlert"', self.land)
        self.assertLess(self.land.index('id="lbAlt"'), self.land.index('id="lbAlert"'))
        self.assertLess(self.land.index('id="lbAlert"'), self.land.index('id="lbWhatif"'))
        self.assertLess(self.land.index('id="lbWhatif"'), self.land.index('id="lbSkip"'))

    def test_card_structure_bell_title_sub_arrow(self):
        i = self.land.index('id="lbAlert"')
        seg = self.land[:i][-260:] + self.land[i:]
        seg = seg[seg.rindex('<button', 0, seg.index('id="lbAlert"')):]
        seg = seg[:seg.index('</button>')]
        self.assertIn('class="lb-tg"', seg)
        self.assertIn('type="button"', seg)
        self.assertIn('class="lbt-ico"', seg)
        self.assertIn('>🔔</span>', seg)
        self.assertIn('class="lbt-tx"', seg)
        self.assertIn('class="lbt-t"', seg)
        self.assertIn('class="lbt-s"', seg)
        self.assertIn('class="lbt-go"', seg)

    def test_card_copy_in_five_languages(self):
        for word in ('원하는 가격 오면 텔레그램으로', 'We message you on Telegram at your price',
                     '希望価格に届いたらTelegramで', '到價就用 Telegram 通知你',
                     'Te avisamos por Telegram al llegar'):
            self.assertIn(word, self.land, word)
        for word in ('가격 알림 · 급등락 알림', 'Price &amp; big-move alerts',
                     '価格・急変動アラート', '價格・大幅波動通知', 'Alertas de precio y grandes movimientos'):
            self.assertIn(word, self.land, word)
        seg = self.land[self.land.index('id="lbAlert"'):self.land.index('id="lbWhatif"')]
        for lang in ('ko', 'en', 'ja', 'tw', 'es'):
            self.assertIn('lb-l lb-%s' % lang, seg, lang)

    def test_english_copy_has_no_hangul(self):
        seg = self.land[self.land.index('id="lbAlert"'):self.land.index('id="lbWhatif"')]
        en = re.findall(r'<span class="lb-l lb-en">(.*?)</span>', seg, re.S)
        self.assertGreaterEqual(len(en), 2)
        for s in en:
            self.assertIsNone(HANGUL.search(re.sub(r'<[^>]+>', '', s)), s)

    def test_card_has_brand_or_safety_free_copy_but_no_signal_room_words(self):
        seg = self.land[self.land.index('id="lbAlert"'):self.land.index('id="lbWhatif"')]
        for bad in ('리딩방 초대', '매수하세요', '매도하세요', '수익 보장', '원금 보장'):
            self.assertNotIn(bad, seg, bad)
        self.assertNotIn('이종혁', seg)                       # 새 카드에 실명을 넣지 않는다

    def test_click_hides_landing_and_opens_alert_sheet(self):
        bind = _fn_body(HTML, 'lpBind')
        self.assertIn("tga = $('lbAlert')", bind)
        self.assertIn("tga.addEventListener('click', function () { lpGo('alert'); })", bind)
        go = _fn_body(HTML, 'lpGo')
        self.assertIn("kind === 'alert'", go)
        self.assertIn("AL_SRC = 'landing'", go)
        self.assertIn('removeAttribute(\'data-land\')', go)

    def test_card_css_is_tappable_and_readable(self):
        land_css = HTML[HTML.index('<style id="landCss">'):]
        land_css = land_css[:land_css.index('</style>')]
        i = land_css.index('#landB .lb-tg{')
        blk = land_css[i:i + 420]
        self.assertIn('display:flex', blk)
        self.assertIn('border-radius:16px', blk)
        self.assertIn('width:100%', blk)
        self.assertIn('border:1px solid rgba(255,176,0,.42)', blk)
        self.assertIn('#landB .lb-tg:active{', land_css)
        self.assertIn('#landB .lb-tg .lbt-t{', land_css)
        self.assertIn('#landB .lb-tg .lbt-s{', land_css)


class ChartAlertEntryTest(unittest.TestCase):
    """2) 차트 화면 — 상단 #bellChip · 하단 #barBell 원탭 입구."""

    def setUp(self):
        self.html = HTML

    def test_header_chip_is_always_visible_button(self):
        m = re.search(r'<button type="button" class="bellchip" id="bellChip"', self.html)
        self.assertIsNotNone(m)
        i = self.html.index('id="bellChip"')
        tag = self.html[i:i + 900]
        tag = tag[:tag.index('</button>')]
        self.assertIn('class="bc-i"', tag)
        self.assertIn('>🔔</i>', tag)
        self.assertIn('class="bc-t"', tag)
        self.assertIn('>알림</span>', tag)
        self.assertIn('class="bc-n" id="bellChipN"', tag)
        self.assertIn('aria-label="%s"' % ARIA_KO, tag)
        self.assertIn('data-en-attr="aria-label title"', tag)
        # CSS — 한때 display:none 이던 것을 늘 보이게 바꿨다
        css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]
        i = css.index('.bellchip{')
        blk = css[i:i + 400]
        self.assertIn('display:inline-flex', blk)
        self.assertNotIn('display:none', blk)
        self.assertIn('.bellchip.on{', css)
        self.assertIn('.bellchip .bc-n{display:none;}', css)          # 폰 폭에서 개수만 접는다
        self.assertIn('@media (min-width:600px){ .bellchip .bc-t{display:inline;} }', css)

    def test_bottom_bar_bell_gets_label_on_wide_screens(self):
        i = self.html.index('id="barBell"')
        tag = self.html[i:i + 900]
        tag = tag[:tag.index('</button>')]
        self.assertIn('class="bbell-i"', tag)
        self.assertIn('class="bbell-t"', tag)
        self.assertIn('>알림</span>', tag)
        self.assertIn('aria-label="%s"' % ARIA_KO, tag)
        css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]
        self.assertIn('.bbell .bbell-t{display:none;', css)
        self.assertIn('@media (min-width:600px){', css)
        i = css.index('@media (min-width:600px){\n    .btools .bic.bbell')
        self.assertIn('.bbell .bbell-t{display:inline;}', css[i:i + 220])

    def test_bell_button_count_is_written_to_the_new_span(self):
        sync = _fn_body(self.html, 'syncAlerts')
        self.assertIn("el.bellChipN.textContent = String(total)", sync)
        self.assertNotIn("el.bellChip.textContent = '🔔 '", sync)
        self.assertIn("bellChipN: $('bellChipN')", self.html)

    def test_every_entry_passes_its_source(self):
        # 기존 호출부(줄·커서·단축키…)는 그대로 두고, 새 입구가 AL_SRC 만 세우고 같은 함수를 부른다.
        self.assertIn('function openAlertSheet(drawId, atPrice)', self.html)
        self.assertIn("var AL_SRC = 'other'", self.html)
        for src in ('header', 'bar', 'landing'):
            self.assertIn("AL_SRC = '%s'" % src, self.html, src)
            self.assertIn("openAlertSheet(null)", self.html)
        sheet = _fn_body(self.html, 'openAlertSheet')
        self.assertIn("alertTgTrack('alert_open', { src: AL_SRC", sheet)
        self.assertIn("AL_SRC = 'other';", sheet)

    def test_alerts_chip_is_not_hidden_by_narrow_screen_rules(self):
        mq = self.html[self.html.index('@media (max-width:430px){'):]
        mq = mq[:mq.index('\n  }') + 4]
        self.assertNotIn('#bellChip', mq)
        # 하단 🔔 도 폰 폭 규칙에서 숨기지 않는다
        self.assertNotIn('#barBell', self.html[self.html.index('@media (max-width:379px){'):][:400])


class AlertSheetQuickTest(unittest.TestCase):
    """3) 알림 창 — 한 줄 가치 설명 + 지금 가격 원터치 프리셋."""

    def setUp(self):
        self.html = HTML

    def test_value_line_in_five_languages(self):
        fn = _fn_body(self.html, 'alPriceQuickHtml')
        self.assertIn('원하는 가격·급변동 오면 텔레그램으로 바로 쏴드려요', fn)
        self.assertIn('We send a Telegram message when your price', fn)
        self.assertIn('希望価格・急変動になったらTelegramですぐお知らせ', fn)
        self.assertIn('到價或大幅波動時，馬上用 Telegram 通知你', fn)
        self.assertIn('Te avisamos por Telegram en cuanto llegue tu precio', fn)
        self.assertIn('로그인 없음, 무료', fn)
        self.assertNotIn('매수', fn)
        self.assertNotIn('매도', fn)

    def test_four_presets_around_current_price(self):
        fn = _fn_body(self.html, 'alPriceQuickHtml')
        self.assertIn("var rows = [[-3, '▼'], [3, '▲'], [-5, '▼'], [5, '▲']];", fn)
        self.assertIn('data-act="qk:', fn)
        self.assertIn('alCurPrice()', fn)
        self.assertIn("'한 번에 걸기'", fn)
        cur = _fn_body(self.html, 'alCurPrice')
        self.assertIn('S.lastPx', cur)
        self.assertIn('S.candles[S.candles.length - 1].close', cur)

    def test_sheet_always_starts_with_the_value_line_and_presets(self):
        sheet = _fn_body(self.html, 'renderAlertSheet')
        self.assertGreaterEqual(sheet.count('alPriceQuickHtml() + alAllCoinHtml()'), 3)

    def test_preset_uses_the_same_line_alert_flow(self):
        fn = _fn_body(self.html, 'alQuickPct')
        self.assertIn("AL.vline = { type: 'hline', p: lvl, id: '' }", fn)
        self.assertIn("AL.dir = pct > 0 ? 'above' : 'below'", fn)
        self.assertIn('alAdd();', fn)                        # 기존 등록 함수 그대로
        act = _fn_body(self.html, 'alAct')
        self.assertIn("if (act.indexOf('qk:') === 0) return alQuickPct(num(act.slice(3)))", act)
        # 미연결이면 등록 대신 연결 버튼으로 안내한다
        self.assertIn('tg-code', fn)
        self.assertIn('텔레그램을 한 번 연결하면', fn)

    def test_preset_css_two_columns_and_readable(self):
        css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]
        i = css.index('.al-qkp{')
        self.assertIn('grid-template-columns:1fr 1fr', css[i:i + 200])
        self.assertIn('.al-qkp button{', css)
        self.assertIn('min-height:34px', css[css.index('.al-qkp button{'):][:300])
        self.assertIn('html[data-theme="light"] .al-lead{', css)
        self.assertIn('html[data-theme="light"] .al-qkp button.up{', css)
        # 12px 미만 글씨 금지 규칙(기존 전체 검사)과 같은 톤
        for size in re.findall(r'\.al-(?:lead|qk)[^{]*\{[^}]*font-size:(\d+(?:\.\d+)?)px', css):
            self.assertGreaterEqual(float(size), 12)


class AlertLanguagesAndSafetyTest(unittest.TestCase):
    """4) 다국어 사전·안전 문구·비밀값."""

    def test_new_aria_label_in_all_three_dictionaries(self):
        ja, zh, es = _dict(HTML, 'JA'), _dict(HTML, 'ZH'), _dict(HTML, 'ES')
        for d in (ja, zh, es):
            self.assertIn(ARIA_KO, d)
        self.assertIn('価格アラート', ja[ARIA_KO])
        self.assertIn('價格通知', zh[ARIA_KO])
        self.assertIn('Alertas de precio', es[ARIA_KO])
        self.assertIsNone(HANGUL.search(zh[ARIA_KO]))
        self.assertIsNone(HANGUL.search(es[ARIA_KO]))

    def test_no_secret_or_admin_chat_id_in_page(self):
        for bad in ('TELEGRAM_BOT_TOKEN', 'ADMIN_TG_CHAT_ID', 'api.telegram.org/bot'):
            self.assertNotIn(bad, HTML)

    def test_existing_alert_features_stay(self):
        # 기존 알림 기능(전체 코인·조건 탭·반복·안심 문구)은 그대로 있다
        for keep in ('function alAllCoinHtml()', 'function alTabsHtml()', 'function alRepeatChipsHtml()',
                     "act === 'tg-add'", "act === 'tg-code'", 'function alQuickPresetsHtml()',
                     '개인용 1:1 가격 알림봇'):
            self.assertIn(keep, HTML, keep)
        self.assertIn("'sheet-alert', 'sheet-tf'", HTML.replace('"', "'"))

    def test_games_and_whatif_untouched(self):
        for keep in ('id="sheet-battle"', 'data-btmode="mil"', 'id="mvStart"',
                     'id="moreWhatif"', 'id="lbWhatif"', 'href="/whatif"'):
            self.assertIn(keep, HTML, keep)


@unittest.skipUnless(_PW, 'playwright 가 없어 브라우저 검사를 건너뜁니다')
class AlertFrontpageBrowserTest(unittest.TestCase):
    """실제 브라우저 — 폰·PC 상단바 배치와 랜딩/상단/하단 원탭 동작."""

    @classmethod
    def setUpClass(cls):
        import logging
        os.environ.setdefault('DATA_DIR', '/tmp/chartping-tgalert-test')
        os.environ.setdefault('ALERTS_WATCH', '0')
        os.environ.setdefault('ALERTS_BACKUP', '0')
        os.environ.pop('TELEGRAM_BOT_TOKEN', None)
        os.makedirs('/tmp/chartping-tgalert-test', exist_ok=True)
        sys.path.insert(0, REPO)
        from werkzeug.serving import make_server
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cls.app = importlib.import_module('app')
        cls.srv = make_server('127.0.0.1', 0, cls.app.app, threaded=True)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = 'http://127.0.0.1:%d/' % cls.port

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
        except Exception:                              # noqa: BLE001
            pass

    def _launch(self, pw):
        try:
            return pw.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
        except Exception:                              # noqa: BLE001
            exe = os.environ.get('CHROME_PATH')
            if not exe:
                self.skipTest('Chromium 을 띄우지 못했습니다(기본 런처)')
            return pw.chromium.launch(executable_path=exe,
                                      args=['--no-sandbox', '--disable-dev-shm-usage'],
                                      env=dict(os.environ))

    def _page(self, br, w=390, h=844, locale='ko-KR', fresh_landing=False):
        ctx = br.new_context(viewport={'width': w, 'height': h}, locale=locale)
        page = ctx.new_page()
        errs = []
        page.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:200]))
        page.on('console', lambda m: errs.append('console: ' + m.text[:200]) if m.type == 'error' else None)
        pre = "try{localStorage.setItem('cc2:notrack','1');"
        if not fresh_landing:
            pre += "localStorage.setItem('cc2:landSeen','1');localStorage.setItem('cc2:gameHookSeen','1');"
        pre += "}catch(e){}"
        page.add_init_script(pre)
        return ctx, page, errs

    HEAD = r"""() => {
      const vis = (el) => { if (!el) return null; const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden') return null;
        const r = el.getBoundingClientRect(); return [r.x, r.right, r.width, r.height]; };
      const top = document.querySelector('header.top');
      const out = {vw: window.innerWidth, over: [], overlaps: [],
                   overflow: top.scrollWidth > top.clientWidth + 1};
      const ids = ['topName','topCode','exBtn','topGame','hdrPrice','hdrChg','kimpBadge','bellChip',
                   'liveBtn','langBtn','aiBtn','kbdBtn','candleBtn','themeBtn','reloadBtn'];
      const items = [];
      ids.forEach((id) => { const r = vis(document.getElementById(id)); if (r && r[2] > 0) items.push([id, r]); });
      items.sort((a, b) => a[1][0] - b[1][0]);
      for (let i = 1; i < items.length; i++) {
        const [n0, a] = items[i - 1], [n1, b] = items[i];
        if (b[0] < a[1] - 0.5) out.overlaps.push([n0, n1, Math.round(a[1] - b[0])]);
      }
      items.forEach(([n, r]) => { if (r[1] > window.innerWidth + 0.5 || r[0] < -0.5) out.over.push([n, r]); });
      out.bell = vis(document.getElementById('bellChip'));
      out.bellText = (document.getElementById('bellChip') || {}).innerText || '';
      out.barBell = vis(document.getElementById('barBell'));
      out.barBellText = (document.getElementById('barBell') || {}).innerText || '';
      return out;
    }"""

    def test_header_and_bar_fit_at_phone_and_pc_widths(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            for w, h, label in ((360, 780, False), (390, 844, False), (430, 900, False), (1440, 900, True)):
                ctx, page, errs = self._page(br, w, h)
                page.goto(self.base + '?lang=ko&qa=1', wait_until='load', timeout=60000)
                page.wait_for_timeout(2600)
                d = page.evaluate(self.HEAD)
                self.assertEqual(d['over'], [], '%dpx 넘침: %s' % (w, d['over']))
                self.assertEqual(d['overlaps'], [], '%dpx 겹침: %s' % (w, d['overlaps']))
                self.assertFalse(d['overflow'], '%dpx 상단바 scrollWidth 초과' % w)
                self.assertIsNotNone(d['bell'], '%dpx 🔔 상단 입구가 안 보인다' % w)
                self.assertGreaterEqual(d['bell'][2], 24)
                self.assertIn('🔔', d['bellText'])
                self.assertEqual('알림' in d['bellText'], label, '%dpx 상단 🔔 글자' % w)
                self.assertIsNotNone(d['barBell'], '%dpx 하단 🔔' % w)
                self.assertEqual('알림' in d['barBellText'], label, '%dpx 하단 🔔 글자' % w)
                self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [], '%dpx JS 오류' % w)
                ctx.close()
            br.close()

    def test_clicking_the_header_bell_opens_the_sheet_with_presets(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errs = self._page(br, 390, 844)
            page.goto(self.base + '?lang=ko&qa=1', wait_until='load', timeout=60000)
            page.wait_for_timeout(2600)
            page.click('#bellChip')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-alert'", timeout=8000)
            page.wait_for_timeout(500)
            d = page.evaluate("""() => ({
              lead: (document.querySelector('.al-lead-tx') || {}).textContent || '',
              qk: Array.from(document.querySelectorAll('.al-qkp button')).map(b => b.innerText.replace(/\\s+/g, ' ').trim()),
              acts: Array.from(document.querySelectorAll('.al-qkp button')).map(b => b.getAttribute('data-act')),
              allcoin: !!document.querySelector('.al-card.allcoin'),
              tabs: Array.from(document.querySelectorAll('.al-tabs button')).map(b => b.innerText.trim())
            })""")
            self.assertIn('텔레그램으로 바로 쏴드려요', d['lead'])
            self.assertEqual(d['acts'], ['qk:-3', 'qk:3', 'qk:-5', 'qk:5'])
            self.assertEqual(len(d['qk']), 4)
            for t in d['qk']:
                self.assertRegex(t, r'[▲▼] \d% [\d,\.]+', t)
            self.assertTrue(d['allcoin'])                       # 기존 전체 코인 카드 유지
            self.assertEqual(d['tabs'], ['가격선', '김프 %', 'RSI', '거래대금'])
            # 미연결 상태 — 프리셋을 누르면 등록 대신 연결 안내를 띄우고 오류가 없다
            page.click('.al-qkp button[data-act="qk:-3"]')
            page.wait_for_timeout(600)
            self.assertEqual(page.evaluate("document.querySelector('.al-err') ? 1 : 0"), 0)
            self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_landing_card_opens_the_sheet(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errs = self._page(br, 390, 844, fresh_landing=True)
            page.goto(self.base + '?lang=ko&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("getComputedStyle(document.getElementById('landB')).display !== 'none'", timeout=15000)
            d = page.evaluate("""() => {
              const a = document.getElementById('lbAlert'); const r = a.getBoundingClientRect();
              return {text: a.innerText.replace(/\\s+/g, ' ').trim(),
                      rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
                      inView: r.top >= 0 && r.bottom <= window.innerHeight};
            }""")
            self.assertIn('원하는 가격 오면 텔레그램으로', d['text'])
            self.assertGreaterEqual(d['rect'][2], 300)          # 폭을 꽉 채운 카드
            self.assertTrue(d['inView'], '첫 화면 안에 카드가 보여야 한다')
            page.click('#lbAlert')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-alert'", timeout=8000)
            page.wait_for_timeout(400)
            self.assertIsNone(page.evaluate("document.documentElement.getAttribute('data-land')"))
            self.assertTrue(page.evaluate("document.getElementById('sheet-alert').classList.contains('on')"))
            self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()


if __name__ == '__main__':
    unittest.main()
