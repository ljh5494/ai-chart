"""🎮 상단 '투자 게임' 버튼 — 크고 눈에 띄는 게임 입구.

2026-12-18 이종혁 님 요청: "상단에 투자 게임이라고 아이콘을 크게 만들어서 사람들이 바로 알 수 있게끔 눈에 띄게끔".

검사하는 것
  1) HTML — <header class="top"> 안, 심볼 묶음(.top-l) 오른쪽에 #topGame 버튼(큰 🎮 아이콘 + '투자 게임' 라벨).
     좁은 화면에서는 '게임' 짧은 라벨(.tg-short)로 바뀐다. 하단 ⚔️(#barBattle)는 그대로 남는다.
  2) 다섯 언어(ko·en·ja·zh-TW·es) — data-en/data-ja + JA·ZH·ES 사전에 라벨과 aria-label 이 모두 있다.
  3) 클릭 — #topGame 을 누르면 기존 대결 시트(#sheet-battle)가 열린다(⚔️ 하단 버튼과 같은 동작).
  4) CSS — 눈에 띄는 그라데이션·큰 아이콘(20px 이상), 라이트/다크 테마, 반응형(≤860/≤767/≤600/≤430/≤379)·모션 줄이기.
  5) 브라우저(Playwright 가 있으면) — 1440·430·390·360px 에서 상단바가 넘치거나 버튼끼리 겹치지 않고,
     #topGame 이 잘리지 않으며, 누르면 대결 시트가 실제로 열린다.

    python3 -m pytest tests/test_top_game_button.py -q
"""
import importlib
import os
import re
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, 'index.html')

try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                    # noqa: BLE001
    _PW = False

HTML = open(INDEX, encoding='utf-8').read()
HANGUL = re.compile('[\uac00-\ud7a3]')

ARIA_KO = '투자 게임 — AI 3일 대결 · 10분 100배 · 친구 대결'


def _dict(html, name):
    i = html.index('  var %s = {' % name)
    j = html.index('};  // ← %s 끝' % name, i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    return {eval(k): eval(v) for k, v in pairs}


def _fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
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


class TopGameButtonHtmlTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML
        self.head_end = self.html.index('</header>')
        self.top = self.html[self.html.index('<header class="top">'):self.head_end]

    def test_button_is_in_top_header_before_price_group(self):
        self.assertIn('id="topGame"', self.top)
        self.assertLess(self.top.index('class="exwrap"'), self.top.index('id="topGame"'))
        self.assertLess(self.top.index('id="topGame"'), self.top.index('class="top-r"'))
        self.assertIn('class="topgame"', self.top)
        self.assertIn('type="button"', self.top)
        self.assertIn('aria-haspopup="dialog"', self.top)

    def test_big_game_icon_and_full_short_labels(self):
        b = self.top[self.top.index('id="topGame"'):]
        b = b[:b.index('</button>')]
        self.assertIn('class="tg-ico"', b)                 # 큰 🎮 아이콘
        self.assertIn('>🎮</i>', b)
        self.assertRegex(b, r'<em class="tg-full"[^>]*>투자 게임</em>')
        self.assertRegex(b, r'<em class="tg-short"[^>]*>게임</em>')
        self.assertIn('aria-label="%s"' % ARIA_KO, b)
        self.assertIn('data-en-attr="aria-label title"', b)
        # 하단 ⚔️ 버튼은 그대로 남는다
        self.assertIn('id="barBattle"', self.html)
        self.assertIn('id="moreBattle"', self.html)

    def test_click_opens_the_same_battle_sheet(self):
        bind = _fn_body(self.html, 'btBind')
        self.assertIn("var tg = $('topGame');", bind)
        i = bind.index("var tg = $('topGame');")
        blk = bind[i:i + 1200]
        self.assertIn("openSheet('sheet-battle')", blk)
        self.assertIn('btRender();', blk)
        self.assertIn('btFetchAi(true);', blk)
        self.assertIn('btWake();', blk)
        self.assertIn("tg.addEventListener('click'", blk)
        # 기존 하단 ⚔️ 버튼과 같은 시트다
        self.assertIn("openSheet('sheet-battle')", bind[:i])
        self.assertIn('sheet-battle', self.html)


class TopGameButtonLangTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML

    def test_static_attributes_have_english_and_japanese(self):
        self.assertIn('data-en="Investing game"', self.html)
        self.assertIn('data-en="Game"', self.html)
        self.assertIn('data-ja="投資ゲーム"', self.html)
        self.assertIn('data-ja="ゲーム"', self.html)
        self.assertIn('data-en="Investing game — 3-day AI battle, 10-min 100×, friend duel"', self.html)
        self.assertIn('data-ja="投資ゲーム — AI3日対決・10分100倍・友達対決"', self.html)

    def test_dictionaries_cover_all_five_languages(self):
        ja, zh, es = _dict(self.html, 'JA'), _dict(self.html, 'ZH'), _dict(self.html, 'ES')
        self.assertEqual(ja['투자 게임'], '投資ゲーム')
        self.assertEqual(zh['투자 게임'], '投資遊戲')
        self.assertEqual(es['투자 게임'], 'Juego de inversión')
        self.assertEqual(ja['게임'], 'ゲーム')
        self.assertEqual(zh['게임'], '遊戲')
        self.assertEqual(es['게임'], 'Juego')
        for d in (ja, zh, es):
            self.assertIn(ARIA_KO, d)
        self.assertIn('AI3日対決', ja[ARIA_KO])
        self.assertIn('投資遊戲', zh[ARIA_KO])
        self.assertIn('Juego de inversión', es[ARIA_KO])
        # ZH 사전의 새 문구는 ES 사전에도 있어야 한다
        for k in ('투자 게임', '게임', ARIA_KO):
            self.assertIn(k, es)

    def test_btlanglabels_updates_aria_with_five_languages(self):
        b = _fn_body(self.html, 'btLangLabels')
        self.assertIn("var tg = $('topGame');", b)
        i = b.index("var tg = $('topGame');")
        blk = b[i:i + 520]
        self.assertIn("tg.setAttribute('aria-label'", blk)
        for word in ("'투자 게임 — AI 3일 대결 · 10분 100배 · 친구 대결'", 'Investing game — 3-day AI battle',
                     '投資ゲーム — AI3日対決', '投資遊戲 — AI 3天對決', 'Juego de inversión — duelo IA'):
            self.assertIn(word, blk, word)

    def test_no_hangul_in_non_korean_values(self):
        for name in ('JA', 'ZH', 'ES'):
            d = _dict(self.html, name)
            if name == 'JA':
                continue                       # 일본어 사전은 한국어 원문을 key 로 쓴다 — 값만 본다
            for k in ('투자 게임', '게임', ARIA_KO):
                self.assertIsNone(HANGUL.search(d[k]), (name, k, d[k]))


class TopGameButtonCssTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML
        self.css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]

    def test_eye_catching_style_dark_and_light(self):
        i = self.css.index('.topgame{')
        blk = self.css[i:i + 500]
        self.assertIn('linear-gradient', blk)
        self.assertIn('font-weight:800', blk)
        self.assertIn('border-radius:999px', blk)
        self.assertIn('animation:tgGlow', blk)
        self.assertIn('@keyframes tgGlow', self.css)
        self.assertIn('html[data-theme="light"] .topgame{', self.css)
        self.assertIn('prefers-reduced-motion:reduce', self.css)
        # 큰 아이콘 — 20px 이상
        m = re.search(r'\.topgame \.tg-ico\{[^}]*font-size:(\d+)px', self.css)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 20)
        m2 = re.search(r'@media \(min-width:900px\)\{[\s\S]*?html\[data-wide\] \.topgame \.tg-ico\{font-size:(\d+)px', self.css)
        self.assertIsNotNone(m2)
        self.assertGreaterEqual(int(m2.group(1)), 22)

    def test_short_label_only_on_narrow_screens(self):
        self.assertIn('.topgame .tg-short{display:none;}', self.css)
        i = self.css.index('@media (max-width:600px){')
        blk = self.css[i:i + 600]
        self.assertIn('.topgame .tg-full{display:none;}', blk)
        self.assertIn('.topgame .tg-short{display:inline', blk)
        self.assertIn('#hdrChg{display:none;}', blk)

    def test_responsive_does_not_collide_with_other_top_buttons(self):
        self.assertIn('@media (max-width:860px){', self.css)
        i = self.css.index('@media (max-width:860px){')
        self.assertIn('.top-l #topName, .top-l #topCode{display:none;}', self.css[i:i + 220])
        j = self.css.index('@media (max-width:767px){\n    #liveBtn')
        self.assertIn('#liveBtn, #themeBtn, #reloadBtn, #candleBtn{display:none;}', self.css[j:j + 200])
        self.assertIn('@media (max-width:379px){', self.css)
        self.assertIn('@media (max-width:339px){', self.css)
        # 폰 폭에서 김프 배지의 긴 접두어를 접는다(숫자만 남겨 자리를 낸다)
        self.assertIn('.kimp .kp-f{display:none;}', self.css)
        self.assertIn('html[lang="ko"] .kimp .kp-f{display:inline;}', self.css)

    def test_kimp_badge_prefix_is_own_span_and_short_in_ja_tw(self):
        b = _fn_body(self.html, 'updateKimpBadge')
        self.assertIn('<span class="kp-f">', b)
        self.assertIn("t('김프 ', 'Kimchi ', 'キムチ ', '泡菜 ', 'Kimchi ')", b)
        self.assertIn("(v >= 0 ? '+' : '') + v.toFixed(2) + '%'", b)

    def test_no_css_font_size_below_12(self):
        sizes = [float(x) for x in re.findall(r'font-size\s*:\s*(\d+(?:\.\d+)?)px', self.css)]
        self.assertEqual([s for s in sizes if s < 12], [])


@unittest.skipUnless(_PW, 'playwright 가 없어 브라우저 검사를 건너뜁니다')
class TopGameButtonBrowserTest(unittest.TestCase):
    """실제 브라우저에서 상단바 배치와 클릭 동작을 확인한다."""

    JS = r"""() => {
      const vw = window.innerWidth;
      const out = {vw, over: [], overlaps: []};
      const top = document.querySelector('header.top');
      const g = document.getElementById('topGame');
      if (!g) return {err: 'no topGame'};
      const vis = (el) => { if (!el) return null; const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden' || el.hidden) return null;
        const r = el.getBoundingClientRect(); return {x: r.x, r: r.right, w: r.width, h: r.height}; };
      const gr = vis(g);
      const lab = vis(g.querySelector('.tg-full')) || vis(g.querySelector('.tg-short'));
      out.game = gr; out.label = lab;
      out.text = g.innerText.trim();
      out.ico = vis(g.querySelector('.tg-ico'));
      out.overflows = top.scrollWidth > top.clientWidth + 1;
      if (!gr || gr.w < 40 || gr.h < 20) out.over.push(['topGame too small', gr]);
      if (gr && (gr.r > vw + 0.5 || gr.x < -0.5)) out.over.push(['topGame offscreen', gr]);
      if (lab && lab.w < 10) out.over.push(['label hidden', lab]);
      if (g.scrollWidth > g.clientWidth + 1) out.over.push(['topGame clipped', g.scrollWidth, g.clientWidth]);
      const ids = ['topName','topCode','exBtn','topGame','hdrPrice','hdrChg','kimpBadge','langBtn','aiBtn','liveBtn','candleBtn','themeBtn','reloadBtn','kbdBtn'];
      const items = [];
      for (const id of ids) { const e = document.getElementById(id); const r = vis(e); if (r && r.w > 0) items.push([id, r]); }
      items.sort((a, b) => a[1].x - b[1].x);
      for (let i = 1; i < items.length; i++) {
        const [n0, a] = items[i-1], [n1, b] = items[i];
        if (b.x < a.r - 0.5) out.overlaps.push([n0, n1, Math.round(a.r - b.x)]);
      }
      for (const [n, r] of items) if (r.r > vw + 0.5 || r.x < -0.5) out.over.push([n, Math.round(r.x), Math.round(r.r)]);
      out.rightMost = Math.max(...items.map(([, r]) => r.r));
      return out;
    }"""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('DATA_DIR', '/tmp/chartping-topgame-test')
        os.environ.setdefault('ALERTS_WATCH', '0')
        os.environ.setdefault('ALERTS_BACKUP', '0')
        os.environ.pop('TELEGRAM_BOT_TOKEN', None)
        sys.path.insert(0, REPO)
        from werkzeug.serving import make_server
        import logging
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cls.app = importlib.import_module('app')
        cls.srv = make_server('127.0.0.1', 0, cls.app.app, threaded=True)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.makedirs('/tmp/chartping-topgame-test', exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
        except Exception:                              # noqa: BLE001
            pass

    def test_layout_and_click_at_pc_and_phone_widths(self):
        base = 'http://127.0.0.1:%d/?qa=1' % self.port
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as exc:                   # noqa: BLE001
                self.skipTest('Chromium 을 띄우지 못했습니다: %s' % exc)
            for w, h, short in ((1440, 900, False), (430, 900, True), (390, 844, True), (360, 780, True)):
                ctx = browser.new_context(viewport={'width': w, 'height': h}, locale='ko-KR')
                page = ctx.new_page()
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.add_init_script("try{localStorage.setItem('cc2:lang','ko');}catch(e){}")
                page.goto(base, wait_until='load', timeout=60000)
                page.wait_for_timeout(3000)
                d = page.evaluate(self.JS)
                self.assertEqual(d.get('over'), [], '%dpx 상단바 넘침: %s' % (w, d.get('over')))
                self.assertEqual(d.get('overlaps'), [], '%dpx 버튼 겹침: %s' % (w, d.get('overlaps')))
                self.assertFalse(d.get('overflows'), '%dpx header scrollWidth 초과' % w)
                self.assertLessEqual(d['rightMost'], w + 0.5, '%dpx 오른쪽 버튼이 화면 밖' % w)
                self.assertIn('🎮', d['text'])
                self.assertIn('게임', d['text'])
                self.assertIsNotNone(d['ico'])
                self.assertGreaterEqual(d['ico']['w'], 14)
                self.assertGreaterEqual(d['ico']['h'], 14)
                if short:
                    self.assertEqual(d['text'].replace('\n', ' '), '🎮 게임')
                else:
                    self.assertEqual(d['text'].replace('\n', ' '), '🎮 투자 게임')
                # 누르면 대결 시트가 열린다
                page.click('#topGame')
                page.wait_for_timeout(900)
                st = page.evaluate("""() => {
                  const s = document.getElementById('sheet-battle');
                  return {sheet: document.body.dataset.sheet || '', on: s.classList.contains('on'),
                          tabs: Array.from(s.querySelectorAll('#btTabs [data-btmode]')).map(b => b.getAttribute('data-btmode'))};
                }""")
                self.assertEqual(st['sheet'], 'sheet-battle', '%dpx 클릭 후 대결 시트' % w)
                self.assertTrue(st['on'])
                self.assertEqual(st['tabs'], ['ai', 'surv', 'duel', 'mil'])   # 💰 $1→100만 네 번째 탭(2026-12-18)
                page.keyboard.press('Escape')
                page.wait_for_timeout(400)
                self.assertFalse(page.evaluate("document.body.dataset.sheet || ''"))
                self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [], '%dpx JS 오류' % w)
                ctx.close()
            browser.close()


if __name__ == '__main__':
    unittest.main()
