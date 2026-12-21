"""인스타 광고 랜딩(?lang=en&r=ig-ad-battle) 부팅 성능·한국어 누수 방지 (2026-12-21).

배경(실측 GA4 · Playwright 390x844 Instagram UA, Slow 4G + 4x CPU):
  - 12/21 오전 ig-ad-battle 모바일 6명 전원 0초 이탈.
  - 1.49MB HTML(압축 411KB)이 다 받아질 때까지(약 5초) 기본 마크업인 한국어 화면
    ("게임"·"KR"·한국어 안내문)과 빈 차트가 보였고, Pretendard 한글 서브셋 20여 개(약 600KB)가
    문서 다운로드를 2배로 늦췄다. 시세(현재가·청산가)는 3~7초 걸리는 캔들 응답 뒤에야 받았다.

고친 것:
  1) head 에서 부팅 언어를 먼저 판정(LANG 과 같은 규칙) — 비한국어면 data-boot-lang(+광고 유입이면
     data-boot-ad)을 달고 한글 웹폰트(pfFont)를 걷는다(window.__ccNoWebFont).
  2) #bootSplash — 첫 페인트부터 광고와 같은 문구의 오버레이를 덮고 boot() 끝(data-boot-ready)에 걷는다.
     한국어 화면에는 아무 변화가 없다. JS 가 못 돌아도 12초 타이머가 걷는다.
  3) 시세는 캔들(loadSeries)을 기다리지 않고 병렬로 받고, 시세가 오면 대기 화면(btPaintIdle)도
     바로 다시 칠해 현재가·청산가가 빈 '—'로 남지 않는다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as fp:
        return fp.read()


def fn_body(html, name):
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
    raise AssertionError('함수 본문을 찾지 못함: ' + name)


class IgLandingBootTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 1. head 사전 언어 판정 ──────────────────────────────
    def test_head_boot_lang_runs_before_font_link(self):
        """data-boot-lang 판정 스크립트가 pfFont 링크보다 먼저 나와야 링크를 걷을 수 있다."""
        boot = self.html.index('/* 부팅 언어 사전 판정')
        font_link = self.html.index('<link id="pfFont" rel="stylesheet"')
        head_end = self.html.index('</head>')
        self.assertLess(boot, font_link)
        self.assertLess(font_link, head_end)

    def test_boot_lang_sets_attributes_and_skips_webfont(self):
        head = self.html[:self.html.index('<style>')]
        self.assertIn("if (String(location.pathname || '').replace(/\\/+$/, '') === '/ja') bl = 'ja';", head)
        self.assertIn('var bm = /[?&]lang=([^&#]*)/.exec(q);', head)
        self.assertIn("if (bl !== 'ko') {", head)
        self.assertIn("de.setAttribute('data-boot-lang', bl);", head)
        self.assertIn("if (bad) de.setAttribute('data-boot-ad', '1');", head)
        self.assertIn('window.__ccNoWebFont = true;', head)
        self.assertIn('}, 12000);', head)

    def test_ad_ref_matches_game_inflow_pattern(self):
        # ?r=ig-ad-battle · ?r=shorts-play 같은 게임 유입을 스플래시 광고 문구로 본다.
        head = self.html[:self.html.index('<style>')]
        self.assertIn(r"/(^|[-_])(game|battle|play|ad)($|[-_])/.test(rv)", head)

    def test_pretendard_still_linked_and_removed_only_when_no_webfont(self):
        # 한국어 화면: 예전처럼 head 에서 Pretendard 를 받는다.
        self.assertIn('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/', self.html)
        self.assertIn('pretendardvariable-dynamic-subset.css', self.html)
        self.assertIn('<link id="pfFont" rel="stylesheet"', self.html)
        # 비한국어 화면: 링크 바로 뒤 스크립트가 제거한다.
        i = self.html.index('<link id="pfFont"')
        j = self.html.index('</script>', i)
        strip = self.html[i:j]
        self.assertIn("if (window.__ccNoWebFont)", strip)
        self.assertIn("document.getElementById('pfFont')", strip)
        self.assertIn("f.parentNode.removeChild(f)", strip)

    # ── 2. 부팅 스플래시 ────────────────────────────────────
    def test_boot_splash_markup_sits_first_in_body(self):
        body = self.html.index('<body>')
        app = self.html.index('<div id="app">')
        splash = self.html.index('<div id="bootSplash" role="status" aria-live="polite">')
        self.assertLess(body, splash)
        self.assertLess(splash, app)
        blk = self.html[splash:self.html.index('<div id="app">', splash)]
        for s in ('Chart<span>Ping</span>', '3-Day Battle vs AI', '$1,000 · 3d vs AI · no sign-up',
                  'Crypto &amp; stock charts in one screen', 'Loading…', 'Cargando…', '読み込み中…', '載入中…'):
            self.assertIn(s, blk)

    def test_boot_splash_css_shows_only_before_boot_ready(self):
        css = self.html[self.html.index('<style>'):self.html.index('</style>')]
        self.assertIn('#bootSplash{display:none;}', css)
        self.assertIn('html[data-boot-lang]:not([data-boot-ready]) #bootSplash{display:flex;', css)
        self.assertIn('z-index:99999;', css)
        # 광고 랜딩에서만 광고 문구(.bs-ad), 그 밖에는 일반 문구(.bs-gen)
        self.assertIn('html[data-boot-lang="en"]:not([data-boot-ad]) #bootSplash .bs-gen.bs-en,', css)
        self.assertIn('html[data-boot-lang="en"][data-boot-ad] #bootSplash .bs-ad.bs-en,', css)
        # 한국어 화면에는 data-boot-lang 이 없어 스플래시 규칙이 걸리지 않는다
        self.assertNotIn('data-boot-lang="ko"', css)

    # ── 3. bootReady ───────────────────────────────────────
    def test_boot_ready_set_at_end_of_boot_and_in_show_err(self):
        fn = fn_body(self.html, 'bootReady')
        self.assertIn("if (de.getAttribute('data-boot-lang') && !de.getAttribute('data-boot-ready')) de.setAttribute('data-boot-ready', '1');", fn)
        boot = fn_body(self.html, 'boot')
        self.assertIn('try { ghBoot(); } catch (e) {}', boot)
        self.assertLess(boot.index('try { ghBoot(); } catch (e) {}'), boot.index('bootReady();'))
        self.assertLess(boot.index('bootReady();'), boot.index('setInterval(function () { updateClock();'))
        self.assertIn('bootReady();', fn_body(self.html, 'showErr'))
        # 차트 엔진이 없거나 buildCharts 가 실패해도 showErr 가 스플래시를 걷는다
        self.assertIn("showErr(t('차트 엔진을 불러오지 못했어요", boot)
        self.assertIn("showErr(t('차트를 준비하지 못했어요'", boot)

    # ── 4. 시세 병렬 로딩·대기 화면 즉시 갱신 ───────────────
    def test_quotes_are_fetched_in_parallel_with_candles(self):
        self.assertNotIn('loadSeries(false).then(function () { loadQuotes(); });', self.html)
        boot = fn_body(self.html, 'boot')
        self.assertGreaterEqual(boot.count('loadSeries(false);\n      loadQuotes();'), 2)  # 성공·catch 두 경로

    def test_bt_live_tick_repaints_idle_battle_screen(self):
        fn = fn_body(self.html, 'btLiveTick')
        self.assertIn("document.body.dataset.sheet === 'sheet-battle' && BT.mode === 'ai' && !BT.on", fn)
        self.assertIn('btPaintIdle();', fn)
        self.assertLess(fn.index('btPaintIdle();'), fn.index('if (!btGameLive()) return;'))
        self.assertIn('btGameLive()', fn)
        self.assertIn('btTick();', fn)
        self.assertIn('btMinuteFeed()', fn)

    # ── 5. web-chart 동기화 ────────────────────────────────
    def test_web_chart_copy_in_sync(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/index.html 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 을 repos/ai-chart 와 맞춰 주세요')


if __name__ == '__main__':
    unittest.main()
