"""🎮 첫 방문자 투자 게임 즉시 진입 훅 — 게임 홍보 링크 자동 오픈 + 첫 방문 슬림 카드.

2026-12-19 이종혁 님 요청: "들어오자마자 어? 이게 뭐지? 하고 바로 투자 게임을 하면 좋은데" → 승인 "그래 좋아".

검사하는 것
  1) HTML — `#gameHook` 슬림 카드(제목·보조 한 줄·[바로 시작]·[차트만 보기]·✕), 기본 hidden, scrim 보다 아래 z-index.
  2) 5개 언어(ko·en·ja·zh-TW·es) — data-en/data-ja + ZH·ES(·JA) 사전에 카드 문구 4개가 모두 있다.
  3) 게임 유입 파라미터 — ?r=ig-ad-battle · ?r=game · ?play=1 · ?game=1 · ?mode=battle 자동 오픈,
     ?qa=1 이면 자동 오픈 안 함, ?duel= 초대 링크가 우선(깨지지 않음), 클린(/ja·?clean=1)은 안 엶.
     같은 탭 새로고침은 sessionStorage(cc2:gameHookAuto)로 한 번만, ?play=1 만 다시 연다.
  4) 첫 방문 카드 — 게임 유입이 아닌 첫 방문자에게 차트 로드 1.2초 뒤 한 번만(localStorage cc2:gameHookSeen),
     상단 🎮 버튼 등으로 게임을 열어도 seen 저장, 닫으면 다시 안 뜸.
  5) CSS — 폰은 하단 바(.safefoot·.safecta) 위, PC(760px 이상)는 우측 하단, 다크·라이트, 모션 줄이기.
  6) 브라우저(Playwright 가 Chromium 을 띄울 수 있으면) — 실제 동작·배치(390·1440)와 콘솔 오류 0건.
  7) repos/ai-chart 와 web-chart/index.html 동일 동기화.

    python3 -m pytest tests/test_first_visit_game_hook.py -q
"""
import importlib
import logging
import os
import re
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, 'index.html')
WEB_INDEX = os.path.join(REPO, '..', '..', 'web-chart', 'index.html')

try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                    # noqa: BLE001
    _PW = False

HTML = open(INDEX, encoding='utf-8').read()
HANGUL = re.compile('[\uac00-\ud7a3]')

KO_TITLE = '가입 없이 $1,000으로 AI랑 100배 한 판?'
KO_SUB = 'AI와 대결 · 자는 동안 자동 청산'
KO_GO = '바로 시작'
KO_NO = '차트만 보기'
EN_TITLE = 'Try $1,000 vs AI at 100x — no signup'
EN_SUB = 'Battle vs AI · auto TP/SL while you sleep'
JA_TITLE = '登録なしで $1,000 を AI と 100倍で勝負？'
TW_TITLE = '免註冊，用 $1,000 跟 AI 100倍對決一局？'
TW_SUB = '與 AI 對決 · 睡覺時自動停利停損'
ES_TITLE = '¿$1,000 contra la IA a 100x? Sin registro'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _dict(html, name, end_marker=None):
    i = html.index('  var %s = {' % name)
    j = html.index(end_marker or ('};  // ← %s 끝' % name), i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    return {eval(k): eval(v) for k, v in pairs}


def _fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\([^)]*\)\s*{', html)
    if not m:
        raise AssertionError('함수를 찾지 못함: %s' % name)
    i = m.end() - 1
    depth = 0
    k = i
    while k < len(html):
        ch = html[k]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        elif ch in '\'"`':
            q = ch
            k += 1
            while k < len(html):
                if html[k] == '\\':
                    k += 2
                    continue
                if html[k] == q:
                    break
                k += 1
        k += 1
    raise AssertionError('함수 본문을 찾지 못함: %s' % name)


class GameHookHtmlTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML

    def _card(self):
        i = self.html.index('<div class="gamehook" id="gameHook"')
        j = self.html.index('\n</div>', i) + len('\n</div>')
        return self.html[i:j]

    def test_card_markup_exists_and_is_hidden_by_default(self):
        c = self._card()
        self.assertIn('id="gameHook"', c)
        self.assertIn('role="dialog"', c)
        self.assertRegex(c, r'\bhidden>')
        self.assertIn('id="ghGo"', c)
        self.assertIn('id="ghNo"', c)
        self.assertIn('id="ghX"', c)
        # 제목·보조 한 줄·버튼 2개 순서
        self.assertLess(c.index('gh-title'), c.index('gh-sub'))
        self.assertLess(c.index('gh-sub'), c.index('id="ghGo"'))
        self.assertLess(c.index('id="ghGo"'), c.index('id="ghNo"'))

    def test_card_comes_after_scrim_with_lower_z_index(self):
        self.assertLess(self.html.index('id="scrim"'), self.html.index('id="gameHook"'))
        css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]
        hook = css[css.index('.gamehook{'):css.index('.gamehook{') + 400]
        self.assertIn('position:fixed', hook)
        m = re.search(r'z-index:(\d+)', hook)
        self.assertIsNotNone(m)
        self.assertLess(int(m.group(1)), 20)          # scrim 20 · sheet 21 아래

    def test_card_copy_ko_en_ja(self):
        c = self._card()
        self.assertIn('>' + KO_TITLE + '<', c)
        self.assertIn('>' + KO_SUB + '<', c)
        self.assertIn('>' + KO_GO + '<', c)
        self.assertIn('>' + KO_NO + '<', c)
        self.assertIn('data-en="%s"' % EN_TITLE, c)
        self.assertIn('data-en="%s"' % EN_SUB, c)
        self.assertIn('data-en="Play now"', c)
        self.assertIn('data-en="Chart only"', c)
        self.assertIn('data-ja="%s"' % JA_TITLE, c)
        # 접근성 라벨(닫기·게임)도 5개 언어 사전 키를 그대로 쓴다
        self.assertIn('aria-label="투자 게임"', c)
        self.assertIn('aria-label="닫기"', c)


class GameHookI18nTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML
        self.ja = _dict(self.html, 'JA')
        self.zh = _dict(self.html, 'ZH')
        self.es = _dict(self.html, 'ES')

    def test_zh_and_es_dictionaries_have_all_card_phrases(self):
        self.assertEqual(self.zh.get(KO_TITLE), TW_TITLE)
        self.assertEqual(self.zh.get(KO_SUB), TW_SUB)
        self.assertEqual(self.zh.get(KO_GO), '立即開始')
        self.assertEqual(self.zh.get(KO_NO), '只看圖表')
        self.assertEqual(self.es.get(KO_TITLE), ES_TITLE)
        self.assertIn('Duelo vs IA', self.es.get(KO_SUB, ''))
        self.assertEqual(self.es.get(KO_GO), 'Empezar ya')
        self.assertEqual(self.es.get(KO_NO), 'Solo ver gráfico')
        self.assertEqual(self.ja.get(KO_TITLE), JA_TITLE)
        self.assertEqual(self.ja.get(KO_GO), '今すぐ挑戦')
        self.assertEqual(self.ja.get(KO_NO), 'チャートだけ見る')

    def test_no_hangul_in_non_korean_values(self):
        for d, name in ((self.zh, 'ZH'), (self.es, 'ES')):
            for k in (KO_TITLE, KO_SUB, KO_GO, KO_NO):
                self.assertIsNone(HANGUL.search(d[k]), (name, k, d[k]))
        for k in (KO_TITLE, KO_SUB, KO_GO, KO_NO):
            self.assertIsNone(HANGUL.search(self.ja[k]), ('JA', k, self.ja[k]))


class GameHookCssTest(unittest.TestCase):
    def setUp(self):
        self.html = HTML
        self.css = self.html.split('<style>', 1)[1].split('</style>', 1)[0]

    def test_phone_card_sits_above_bottom_bars(self):
        i = self.css.index('.gamehook{')
        blk = self.css[i:self.css.index('}', i) + 1]
        self.assertIn('left:10px', blk)
        self.assertIn('right:10px', blk)
        self.assertIn('border-radius:16px', blk)
        self.assertIn('backdrop-filter:blur(14px)', blk)

    def test_pc_card_is_bottom_right_panel(self):
        i = self.css.index('@media (min-width:760px){')
        blk = self.css[i:i + 160]
        self.assertIn('.gamehook{left:auto;right:20px;width:372px;', blk)

    def test_light_theme_and_reduced_motion(self):
        self.assertIn('html[data-theme="light"] .gamehook{', self.css)
        self.assertIn('html[data-theme="light"] .gamehook .gh-title{color:#131722;}', self.css)
        self.assertIn('@media (prefers-reduced-motion:reduce){ .gamehook{transition:none;} }', self.css)

    def test_no_font_size_below_12_inside_card_css(self):
        i = self.css.index('/* ── 🎮 첫 방문자 슬림 카드')
        j = self.css.index('@media (min-width:1500px){html[data-wide] #app{max-width:1560px;}}', i)
        sizes = [float(x) for x in re.findall(r'font-size\s*:\s*(\d+(?:\.\d+)?)px', self.css[i:j])]
        self.assertTrue(sizes)
        self.assertEqual([s for s in sizes if s < 12], [])


class GameHookLogicTest(unittest.TestCase):
    """화면(index.html) 안의 훅 함수들이 요구사항대로 연결됐는지 문자열로 확인한다."""

    def setUp(self):
        self.html = HTML

    def test_state_keys_and_12s_timer(self):
        b = _fn_body(self.html, 'ghChartLoaded')
        self.assertIn("'cc2:gameHookSeen'", self.html)
        self.assertIn("'cc2:gameHookAuto'", self.html)
        self.assertIn('setTimeout', b)
        self.assertIn('1200', b)
        self.assertIn('ghShowCard()', b)

    def test_inflow_params(self):
        b = _fn_body(self.html, 'ghInflow')
        self.assertIn("queryParam('r')", b)
        self.assertIn('(game|battle|play)', b)              # ?r=ig-ad-battle · ?r=game …
        self.assertIn("queryParam('play')", b)              # ?play=1
        self.assertIn("queryParam('game')", b)              # ?game=1
        self.assertIn("queryParam('mode')", b)              # ?mode=battle
        self.assertIn("m === 'battle'", b)
        # 자동 오픈은 ghBoot 의 ghInflow().auto 분기에서만
        gb = _fn_body(self.html, 'ghBoot')
        self.assertIn('ghInflow()', gb)
        self.assertIn('info.auto', gb)
        self.assertIn('ghOpenBattle()', gb)

    def test_qa_and_duel_and_clean_are_excluded(self):
        qa = _fn_body(self.html, 'ghQa')
        self.assertIn('[?&]qa=1', qa)
        du = _fn_body(self.html, 'ghDuelParam')
        self.assertIn('[?&]duel=', du)
        gb = _fn_body(self.html, 'ghBoot')
        self.assertIn('ghQa()', gb)
        self.assertIn('CLEAN', gb)
        self.assertIn('ghDuelParam()', gb)
        # 기존 친구 대결 초대 진입은 그대로 남아 있다
        self.assertIn('duFromUrl(); } catch (e) {}', self.html)

    def test_auto_open_once_per_tab_unless_play_param(self):
        gb = _fn_body(self.html, 'ghBoot')
        self.assertIn("ssGet(GH_AUTO, '') === '1'", gb)
        self.assertIn('!info.play', gb)
        self.assertIn("ssSet(GH_AUTO, '1')", gb)

    def test_auto_open_uses_battle_sheet_default_ai_tab(self):
        ob = _fn_body(self.html, 'ghOpenBattle')
        self.assertIn("if (BT.mode !== 'ai') btSwitchMode('ai')", ob)
        self.assertIn("openSheet('sheet-battle')", ob)
        self.assertIn('btRender()', ob)
        self.assertIn('btFetchAi(true)', ob)
        self.assertIn('btWake()', ob)

    def test_opening_game_marks_seen_and_other_sheets_hide_card(self):
        osb = _fn_body(self.html, 'openSheet')
        self.assertIn("id === 'sheet-battle'", osb)
        self.assertIn('ghMarkSeen()', osb)
        self.assertIn('ghHide()', osb)
        # 상단 🎮 버튼 기존 동작은 그대로
        self.assertIn("tg.addEventListener('click', function () {\n        openSheet('sheet-battle');", self.html)

    def test_card_buttons_and_no_reopen(self):
        b = _fn_body(self.html, 'ghShowCard')
        self.assertIn('if (document.body.dataset.sheet) return;', b)
        self.assertIn('ghMarkSeen()', b)
        self.assertIn('ghPlace()', b)
        self.assertIn("c.classList.add('on')", b)
        bind = _fn_body(self.html, 'ghBind')
        self.assertIn("go.addEventListener('click', function () { ghMarkSeen(); ghOpenBattle(); })", bind)
        self.assertIn("no.addEventListener('click', function () { ghMarkSeen(); })", bind)
        self.assertIn("x.addEventListener('click', function () { ghMarkSeen(); })", bind)

    def test_card_placed_above_bottom_bar_by_js(self):
        b = _fn_body(self.html, 'ghPlace')
        self.assertIn("document.querySelector('footer.bar')", b)
        self.assertIn('getBoundingClientRect()', b)
        self.assertIn('c.style.bottom', b)

    def test_hooks_wired_into_boot_and_chart_load(self):
        boot = self.html[self.html.index('function boot() {'):]
        self.assertIn('try { ghBind(); } catch (e) {}', boot)
        self.assertIn('try { ghBoot(); } catch (e) {}', boot)
        ls = _fn_body(self.html, 'loadSeries')
        self.assertIn('try { ghChartLoaded(); } catch (e) {}', ls)


class GameHookDeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/ 사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), read(INDEX))


# ── 브라우저 검사 ────────────────────────────────────────────────
@unittest.skipUnless(_PW, 'playwright 가 없어 브라우저 검사를 건너뜁니다')
class GameHookBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('DATA_DIR', '/tmp/chartping-gamehook-test')
        os.environ.setdefault('ALERTS_WATCH', '0')
        os.environ.setdefault('ALERTS_BACKUP', '0')
        os.environ.pop('TELEGRAM_BOT_TOKEN', None)
        sys.path.insert(0, REPO)
        from werkzeug.serving import make_server
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cls.app = importlib.import_module('app')
        cls.srv = make_server('127.0.0.1', 0, cls.app.app, threaded=True)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.makedirs('/tmp/chartping-gamehook-test', exist_ok=True)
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
        except Exception as exc:                       # noqa: BLE001
            self.skipTest('Chromium 을 띄우지 못했습니다: %s' % str(exc)[:120])

    def _page(self, browser, w=390, h=844, theme=None, land_seen=False):
        ctx = browser.new_context(viewport={'width': w, 'height': h}, locale='en-US')
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append('pageerror: ' + str(e)[:150]))
        page.on('console', lambda m: errors.append('console: ' + m.text[:150]) if m.type == 'error' else None)
        if theme:
            page.add_init_script("try{localStorage.setItem('cc2:theme', JSON.stringify(%r));}catch(e){}" % theme)
        if land_seen:
            # 2026-12-21 첫 화면 랜딩(시안 B)을 이미 본 브라우저 — 옛 첫 방문 슬림 카드(#gameHook) 흐름만 검사한다.
            page.add_init_script("try{localStorage.setItem('cc2:landSeen','1');}catch(e){}")
        return ctx, page, errors

    GEO_JS = r"""() => {
      const R = (e) => { if (!e) return null; const r = e.getBoundingClientRect();
        return {x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom}; };
      const g = document.getElementById('gameHook');
      const cs = g ? getComputedStyle(g) : null;
      const tab = document.querySelector('#btTabs .on');
      return {
        sheet: document.body.dataset.sheet || '',
        hidden: g ? g.hidden : null,
        on: g ? g.classList.contains('on') : null,
        display: cs ? cs.display : '',
        text: g ? g.innerText.replace(/\s+/g, ' ').trim() : '',
        card: R(g), bar: R(document.querySelector('footer.bar')),
        area: R(document.querySelector('main.area')),
        vw: window.innerWidth, vh: window.innerHeight,
        tabMode: tab ? tab.getAttribute('data-btmode') : '',
        seen: (() => { try { return localStorage.getItem('cc2:gameHookSeen'); } catch (e) { return 'ERR'; } })(),
        auto: (() => { try { return sessionStorage.getItem('cc2:gameHookAuto'); } catch (e) { return 'ERR'; } })(),
        theme: document.documentElement.getAttribute('data-theme') || ''
      };
    }"""

    LAND_JS = r"""() => {
      const b = document.getElementById('landB');
      const cs = b ? getComputedStyle(b) : null;
      return {
        land: document.documentElement.getAttribute('data-land') || '',
        display: cs ? cs.display : '',
        text: b ? b.innerText.replace(/\\s+/g, ' ').trim() : '',
        seen: (() => { try { return localStorage.getItem('cc2:landSeen'); } catch (e) { return 'ERR'; } })(),
        auto: (() => { try { return sessionStorage.getItem('cc2:landAuto'); } catch (e) { return 'ERR'; } })()
      };
    }"""

    def test_ad_link_shows_landing_then_cta_opens_battle_once_per_tab(self):
        """2026-12-21 — ?r=ig-ad-* 광고 유입은 시안 B 랜딩을 먼저 보여 주고, CTA 로 3일 AI 대결을 연다."""
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errors = self._page(br, 390, 844)
            page.goto(self.base + '?lang=en&r=ig-ad-battle&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("document.getElementById('landB') && getComputedStyle(document.getElementById('landB')).display !== 'none'", timeout=15000)
            ld = page.evaluate(self.LAND_JS)
            self.assertEqual(ld['land'], 'ad')
            self.assertEqual(ld['display'], 'block')
            self.assertIn('beat the AI?', ld['text'])
            self.assertIn('Enter 3-Day Battle', ld['text'])
            self.assertIn('Challenge a friend instead', ld['text'])
            self.assertIn('PREVIEW', ld['text'])               # 예시 수익률은 미리보기라고 밝힌다
            self.assertIsNone(HANGUL.search(ld['text']), ld['text'])
            self.assertEqual(ld['seen'], '1')
            self.assertEqual(ld['auto'], '1')
            self.assertEqual(page.evaluate(self.GEO_JS)['sheet'], '')   # 아직 게임 창은 열리지 않았다
            # CTA → 랜딩이 닫히고 3일 AI 대결 시트가 바로 열린다
            page.click('#lbCta')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=8000)
            page.wait_for_timeout(400)                          # 랜딩 페이드아웃(0.24s)
            d = page.evaluate(self.GEO_JS)
            self.assertEqual(d['sheet'], 'sheet-battle')
            self.assertEqual(d['tabMode'], 'ai')
            self.assertTrue(d['hidden'])
            self.assertEqual(d['seen'], '1')
            self.assertEqual(d['auto'], '1')
            self.assertIn('AI', d['text'])
            self.assertEqual(page.evaluate(self.LAND_JS)['land'], '')
            # 닫기(배경 클릭) → 평소 차트 화면
            page.mouse.click(20, 80)
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate(self.GEO_JS)['sheet'], '')
            # 같은 탭 새로고침 — 랜딩도 게임 창도 다시 튀어나오지 않는다
            page.reload(wait_until='load', timeout=60000)
            page.wait_for_timeout(1500)
            self.assertEqual(page.evaluate(self.GEO_JS)['sheet'], '')
            self.assertEqual(page.evaluate(self.LAND_JS)['display'], 'none')
            # ?play=1 을 명시하면 랜딩 없이 곧바로 대결 시트를 연다
            page.goto(self.base + '?lang=en&r=ig-ad-battle&play=1&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=15000)
            self.assertEqual(page.evaluate(self.GEO_JS)['tabMode'], 'ai')
            self.assertEqual(page.evaluate(self.LAND_JS)['display'], 'none')
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_other_game_params_and_qa_exclusion(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            for q in ('?lang=en&r=game&no_track=1', '?lang=en&play=1&no_track=1',
                      '?lang=en&game=1&no_track=1', '?lang=en&mode=battle&no_track=1'):
                ctx, page, errors = self._page(br, 390, 844)
                page.goto(self.base + q, wait_until='load', timeout=60000)
                page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=15000)
                self.assertEqual(page.evaluate(self.GEO_JS)['tabMode'], 'ai', q)
                self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:2], [], q)
                ctx.close()
            # QA 제외 — ?qa=1 이면 자동으로 열지도, 카드를 띄우지도 않는다
            ctx, page, errors = self._page(br, 390, 844)
            page.goto(self.base + '?lang=en&r=ig-ad-battle&qa=1', wait_until='load', timeout=60000)
            page.wait_for_timeout(2600)
            d = page.evaluate(self.GEO_JS)
            self.assertEqual(d['sheet'], '')
            self.assertTrue(d['hidden'])
            self.assertIsNone(d['seen'])
            self.assertIsNone(page.evaluate("document.documentElement.getAttribute('data-land')"))   # 랜딩도 뜨지 않는다
            ctx.close()
            # 클린 진입(/ja · ?clean=1)은 심사 페이지라 훅을 띄우지 않는다(레퍼럴 0건 유지)
            for path in ('ja', '?lang=en&clean=1&no_track=1', '?lang=en&r=ig-ad-battle&clean=1&no_track=1'):
                ctx, page, errors = self._page(br, 390, 844)
                page.goto(self.base + path, wait_until='load', timeout=60000)
                page.wait_for_timeout(2600)
                d = page.evaluate(self.GEO_JS)
                self.assertEqual(d['sheet'], '', path)
                self.assertTrue(d['hidden'], path)
                self.assertIsNone(d['seen'], path)
                self.assertIsNone(page.evaluate("document.documentElement.getAttribute('data-land')"), path)
                refs = page.evaluate("document.querySelectorAll('#sokxLink,#abRefOkx,#abRefBinance,#wRefOkx,#wRefBinance,#rRefOkx,#rRefBinance').length")
                self.assertEqual(refs, 0, path)
                ctx.close()
            br.close()

    def test_first_visit_card_mobile_placement_and_buttons(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errors = self._page(br, 390, 844, land_seen=True)
            page.goto(self.base + '?lang=en&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function(
                "(() => { const g = document.getElementById('gameHook');"
                " return g && !g.hidden && g.classList.contains('on'); })()", timeout=15000)
            page.wait_for_timeout(500)                      # 나타나는 전환(0.3s)이 끝난 뒤 배치를 잰다
            d = page.evaluate(self.GEO_JS)
            for s in (EN_TITLE, EN_SUB, 'Play now', 'Chart only'):
                self.assertIn(s, d['text'])
            self.assertEqual(d['seen'], '1')                   # 본 적 있음 → 다시 안 뜸
            self.assertEqual(d['sheet'], '')
            c, bar, area = d['card'], d['bar'], d['area']
            # 화면 안에 있고, 하단 바 바로 위(겹침 0), 캔들 한가운데를 가리지 않는다(아래쪽 1/3 안)
            self.assertGreaterEqual(c['x'], 0)
            self.assertLessEqual(c['right'], d['vw'] + 0.5)
            self.assertLessEqual(c['bottom'], bar['y'] - 4)
            self.assertGreater(c['bottom'], bar['y'] - 24)
            self.assertGreater(c['y'], area['y'] + area['h'] * 0.6)
            self.assertLess(c['h'], 135)
            # [차트만 보기] → 닫히고 새로고침해도 다시 안 뜬다
            page.click('#ghNo')
            page.wait_for_timeout(300)
            self.assertTrue(page.evaluate(self.GEO_JS)['hidden'])
            page.reload(wait_until='load', timeout=60000)
            page.wait_for_timeout(2600)
            self.assertTrue(page.evaluate(self.GEO_JS)['hidden'])
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            ctx.close()

            # [바로 시작] → 3일 AI 대결 창 오픈
            ctx, page, errors = self._page(br, 390, 844, land_seen=True)
            page.goto(self.base + '?lang=ko&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function(
                "(() => { const g = document.getElementById('gameHook');"
                " return g && !g.hidden && g.classList.contains('on'); })()", timeout=15000)
            page.wait_for_timeout(500)                      # 나타나는 전환(0.3s)이 끝난 뒤 배치를 잰다
            d = page.evaluate(self.GEO_JS)
            for s in (KO_TITLE, KO_SUB, KO_GO, KO_NO):
                self.assertIn(s, d['text'])
            page.click('#ghGo')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=5000)
            self.assertEqual(page.evaluate(self.GEO_JS)['tabMode'], 'ai')
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_first_visit_card_pc_bottom_right_and_light_theme(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errors = self._page(br, 1440, 900, theme='light', land_seen=True)
            page.goto(self.base + '?lang=en&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function(
                "(() => { const g = document.getElementById('gameHook');"
                " return g && !g.hidden && g.classList.contains('on'); })()", timeout=15000)
            page.wait_for_timeout(500)                      # 나타나는 전환(0.3s)이 끝난 뒤 배치를 잰다
            d = page.evaluate(self.GEO_JS)
            self.assertEqual(d['theme'], 'light')
            c, bar = d['card'], d['bar']
            self.assertGreater(c['x'], d['vw'] / 2)            # 우측 하단
            self.assertLessEqual(c['right'], d['vw'] - 8)
            self.assertLessEqual(c['bottom'], bar['y'] - 4)
            self.assertLess(c['w'], 420)
            self.assertIn(EN_TITLE, d['text'])
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_non_game_languages_card_text_no_hangul(self):
        # 게임 유입이 아닌 일반 첫 방문(예: ?r=github)이라 카드가 뜬다 — en 이 아닌 언어에 한글이 없어야 한다
        expect = {'en': EN_TITLE, 'ja': JA_TITLE, 'tw': TW_TITLE, 'es': ES_TITLE}
        with sync_playwright() as pw:
            br = self._launch(pw)
            for lang, head in expect.items():
                ctx, page, errors = self._page(br, 390, 844, land_seen=True)
                page.goto(self.base + '?lang=%s&no_track=1' % lang, wait_until='load', timeout=60000)
                page.wait_for_function(
                    "(() => { const g = document.getElementById('gameHook');"
                    " return g && !g.hidden && g.classList.contains('on'); })()", timeout=15000)
                page.wait_for_timeout(500)                  # 전환(0.3s)이 끝난 뒤 배치를 잰다
                d = page.evaluate(self.GEO_JS)
                self.assertIn(head, d['text'], lang)
                self.assertIsNone(HANGUL.search(d['text']), (lang, d['text']))
                self.assertLessEqual(d['card']['right'], d['vw'] + 0.5, lang)
                self.assertLessEqual(d['card']['bottom'], d['bar']['y'] - 4, lang)
                self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:2], [], lang)
                ctx.close()
            br.close()

    def test_top_game_button_marks_seen_before_card_appears(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errors = self._page(br, 390, 844, land_seen=True)
            page.goto(self.base + '?lang=en&no_track=1', wait_until='domcontentloaded', timeout=60000)
            page.wait_for_selector('#topGame', timeout=15000)
            page.wait_for_timeout(400)
            page.click('#topGame')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=5000)
            page.wait_for_timeout(1800)                         # 1.2초 타이머가 지난 뒤에도
            d = page.evaluate(self.GEO_JS)
            self.assertEqual(d['seen'], '1')
            self.assertTrue(d['hidden'])                        # 카드는 뒤늦게 뜨지 않는다
            page.keyboard.press('Escape')
            page.wait_for_timeout(500)
            self.assertTrue(page.evaluate(self.GEO_JS)['hidden'])
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()


if __name__ == '__main__':
    unittest.main()
