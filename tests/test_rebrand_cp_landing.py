"""2026-12-21 ChartPing 리브랜딩 & 광고 랜딩 전환율 패키지 4종.

이종혁 님 확정 사항(대표님 직접 선택):
  - 로고: 처음 만든 CP 모노그램(downloads/logo-concepts-2026-12-21/logo-2-monogram-cp.png)
          → 화이트 C·P + 파란 상승선 + 파란 핑 도트, 배경 #0A0B0F
  - 첫 화면: 시안 B — YOU vs AI 라이브 VS 배틀 카드(concept-b.html)
  - 핵심 UX: 첫 화면 메인 CTA 는 `Enter 3-Day Battle →`(3일 AI 대결 바로 시작),
            보조 링크 `Challenge a friend instead`(친구 대결), ×·차트만 보기 1탭 차트,
            광고 유입(?r=ig-ad-*)에서는 하단 PWA 설치 배너·광고/제휴 문의 문구 숨김
  - 게임 결과 화면에 `친구에게 도전장 보내기`(Challenge a Friend) 바이럴 버튼

검사하는 것
  1) CP 모노그램 공식 에셋(logo-cp·icon-192·icon-512·icon-maskable-512·apple-touch-icon·favicon)
     — 파일 존재·크기·PNG 서명, head 링크·manifest·서비스 워커·app.py 라우트·bootSplash·시안 B 헤더·소개 모달
  2) 시안 B 랜딩(#landB) — 5개 언어(en 한국어 0자), 산세리프 스택(세리프 폴백 금지),
     PREVIEW(미리보기) 라벨, 실시간 BTC 배지 스켈레톤, CTA·친구 대결·닫기·차트만 보기,
     head 의 data-land/data-ad-inflow 판정, safecta 숨김 규칙
  3) 캔들 2단계 고속 로딩 — FAST_BARS=300 먼저 → 뒤에서 LOAD_BARS=1000 병합(loadOlder 앞 병합·시점 유지 재사용)
  4) 결과 화면 친구 도전장 버튼 — AI 대결·10분 서바이벌·친구 대결·$1→$100만 + 5개 언어 + 공유/복사 + ?r=challenge

    python3 -m pytest tests/test_rebrand_cp_landing.py -q
"""
import importlib
import os
import re
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, 'index.html')
WEB_INDEX = os.path.join(REPO, '..', '..', 'web-chart', 'index.html')
HANGUL = re.compile('[\uac00-\ud7a3]')

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='rebrand-test-'))
os.environ['ALERTS_WATCH'] = '0'
os.environ.pop('GEMINI_API_KEY', None)
sys.path.insert(0, REPO)
A = importlib.import_module('app')


def read(path, mode='r'):
    with open(path, mode, **({} if 'b' in mode else {'encoding': 'utf-8'})) as fp:
        return fp.read()


def fn_body(html, name):
    """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지 (문자열 안의 중괄호는 건너뛴다)."""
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


def png_size(path):
    raw = read(path, 'rb')[:32]
    assert raw[:8] == b'\x89PNG\r\n\x1a\n', path
    return struct.unpack('>II', raw[16:24])


def landing_block(html):
    i = html.index('<div id="landB"')
    # #landB 는 #app 바로 앞에서 끝난다 (안에 중첩 div 가 많아 #app 경계로 자른다)
    j = html.index('<div id="app">', i)
    return html[i:j]


class CpLogoAssetTest(unittest.TestCase):
    """1. CP 모노그램 공식 에셋 — 정사각 크기·배경 #0A0B0F·헤드/manifest/라우트 연결."""

    def test_square_png_assets_exist_with_expected_sizes(self):
        for name, size in (('logo-cp.png', (128, 128)), ('icon-192.png', (192, 192)),
                           ('icon-512.png', (512, 512)), ('icon-maskable-512.png', (512, 512)),
                           ('apple-touch-icon.png', (180, 180)), ('favicon-32.png', (32, 32))):
            path = os.path.join(REPO, name)
            self.assertTrue(os.path.isfile(path), name)
            self.assertEqual(png_size(path), size, name)
        self.assertTrue(os.path.isfile(os.path.join(REPO, 'favicon.ico')), 'favicon.ico')
        ico = read(os.path.join(REPO, 'favicon.ico'), 'rb')
        self.assertEqual(ico[:4], b'\x00\x00\x01\x00', 'ICO 서명')

    def test_icon_is_cp_monogram_on_dark_background(self):
        """아이콘이 빈 이미지가 아니다 — 배경은 #0A0B0F, 가운데에 화이트·파란 모노그램."""
        try:
            from PIL import Image
        except Exception:                                 # noqa: BLE001
            self.skipTest('PIL 없음')
        im = Image.open(os.path.join(REPO, 'logo-cp.png')).convert('RGB')
        w, h = im.size
        corner = im.getpixel((1, 1))
        self.assertEqual(corner, (10, 11, 15), '배경 #0A0B0F')
        raw = im.tobytes()
        px = [(raw[k], raw[k + 1], raw[k + 2]) for k in range(0, len(raw), 3)]
        white = sum(1 for r, g, b in px if r > 200 and g > 200 and b > 200)
        blue = sum(1 for r, g, b in px if b > 150 and r < 130)
        self.assertGreater(white, 500, '화이트 C·P 가 그려져 있어야 한다')
        self.assertGreater(blue, 50, '파란 상승선·핑 도트가 그려져 있어야 한다')
        # 로고가 가운데 자리 잡고 있다 — 가장자리 줄에는 로고 색이 없다
        edge = [im.getpixel((x, 0)) for x in range(w)] + [im.getpixel((0, y)) for y in range(h)]
        self.assertEqual(edge, [(10, 11, 15)] * len(edge))

    def test_head_links_and_manifest_and_sw_use_new_icons(self):
        html = read(INDEX)
        head = html[:html.index('</head>')]
        self.assertIn('<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png?v=2">', head)
        self.assertIn('<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v=2">', head)
        self.assertIn('<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png?v=2">', head)
        man = read(os.path.join(REPO, 'manifest.webmanifest'))
        for icon in ('/icon-192.png?v=2', '/icon-512.png?v=2', '/icon-maskable-512.png?v=2'):
            self.assertIn('"src": "' + icon + '"', man)      # ?v=2 — Cloudflare 예전 아이콘 캐시 회피
        sw = read(os.path.join(REPO, 'sw.js'))
        self.assertIn("var VERSION = 'ai-chart-pwa-2';", sw)      # 새 아이콘 캐시로 갱신
        self.assertIn('logo-cp', sw)
        self.assertIn('favicon-32', sw)

    def test_boot_splash_landing_and_about_show_cp_logo(self):
        html = read(INDEX)
        splash = html[html.index('<div id="bootSplash"'):html.index('<div id="landB"')]
        self.assertIn('<img class="bs-mark" src="/logo-cp.png" alt="" width="64" height="64">', splash)
        self.assertIn('Chart<span>Ping</span>', splash)            # 워드마크 유지
        land = landing_block(html)
        self.assertIn('<img class="lb-mark" src="/logo-cp.png" alt="" width="22" height="22">', land)
        self.assertIn('<img class="ab-logo" src="/logo-cp.png" alt="" width="18" height="18">', html)

    def test_app_serves_logo_and_favicons(self):
        c = A.app.test_client()
        for path, ctype in (('/logo-cp.png', 'image/png'), ('/favicon-32.png', 'image/png'),
                            ('/favicon.ico', 'image/')):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertTrue((r.mimetype or '').startswith(ctype), (path, r.mimetype))
        self.assertTrue(c.get('/logo-cp.png').data.startswith(b'\x89PNG'))


class LandingBStructureTest(unittest.TestCase):
    """2. 시안 B — YOU vs AI 라이브 VS 배틀 카드 랜딩 구조·5개 언어·산세리프·미리보기 라벨."""

    def setUp(self):
        self.html = read(INDEX)
        self.land = landing_block(self.html)
        self.land_css = self.html[self.html.index('<style id="landCss">'):]
        self.land_css = self.land_css[:self.land_css.index('</style>')]

    def test_landing_sits_between_boot_splash_and_app(self):
        body = self.html.index('<body>')
        splash = self.html.index('<div id="bootSplash"')
        land = self.html.index('<div id="landB"')
        app = self.html.index('<div id="app">')
        self.assertLess(body, splash)
        self.assertLess(splash, land)
        self.assertLess(land, app)

    def test_design_pieces_present(self):
        for tok in ('class="lb-grid"', 'class="lb-card"', 'class="lb-vs-row"',
                    'class="lb-player lb-you"', 'class="lb-player lb-ai"', 'class="lb-medal"',
                    'class="lb-race-svg"', 'class="lb-card-foot"', 'class="lb-steps"',
                    'id="lbCta"', 'id="lbAlt"', 'id="lbX"', 'id="lbSkip"',
                    'id="lbPx"', 'id="lbChg"', 'id="lbTick"'):
            self.assertIn(tok, self.land, tok)
        # 322×78 경주 그래프(원본 시안 그대로)
        self.assertIn('viewBox="0 0 322 78"', self.land)

    def test_cta_and_alt_copy_in_five_languages(self):
        for s in ('3일간의 AI 대결 시작', 'Enter 3-Day Battle', '3日間 AI バトルに参加',
                  '進入 3 天 AI 對決', 'Entrar en la batalla de 3 días'):
            self.assertIn(s, self.land, s)
        for s in ('대신 친구에게 도전하기', 'Challenge a friend instead', '代わりに友達に挑戦',
                  '改為挑戰朋友', 'Mejor reta a un amigo'):
            self.assertIn(s, self.land, s)
        for s in ('차트만 보기', 'Just view the chart', 'チャートだけ見る', '只看圖表', 'Solo ver el gráfico'):
            self.assertIn(s, self.land, s)
        # 5개 언어 span 이 한 벌씩 (ko·en·ja·tw·es) — 각 언어는 EN 외 다른 언어 문구에도 들어 있다
        for lang in ('ko', 'en', 'ja', 'tw', 'es'):
            self.assertIn('lb-l lb-%s' % lang, self.land)

    def test_english_landing_text_has_zero_hangul(self):
        """en 문구 쌍(span class="lb-l lb-en")에는 한글이 한 글자도 없어야 한다."""
        m = re.search(r'<div id="landB".*?<div id="app">', self.html, re.S)
        en_spans = re.findall(r'<span class="lb-l lb-en">(.*?)</span>(?=<span class="lb-l lb-ja">)', m.group(0), re.S)
        self.assertGreaterEqual(len(en_spans), 15)
        for s in en_spans:
            txt = re.sub(r'<[^>]+>', '', s)
            self.assertIsNone(HANGUL.search(txt), txt)
            self.assertNotIn('lb-l', s)

    def test_sans_serif_stack_without_serif_fallback(self):
        self.assertIn('font-family:-apple-system,BlinkMacSystemFont,"Inter","Segoe UI",sans-serif;', self.land_css)
        # 세리프 폴백 금지 — sans-serif 외에 serif 계열 폰트가 붙지 않는다
        for val in re.findall(r'font-family:([^;}]+)', self.land_css):
            rest = val.replace('sans-serif', '')
            self.assertNotIn('serif', rest.lower(), val)
        self.assertNotIn('Georgia', self.land_css)
        self.assertNotIn('Times', self.land_css)

    def test_sample_race_is_labelled_preview_not_live_record(self):
        self.assertIn('PREVIEW · DAY 1', self.land)
        self.assertIn('미리보기 · DAY 1', self.land)
        self.assertIn('VISTA PREVIA · DÍA 1', self.land)
        self.assertNotIn('LIVE · DAY 1', self.land)          # 예시 그래프를 라이브 실적으로 보이지 않게
        self.assertIn('+8.4%', self.land)
        self.assertIn('+3.1%', self.land)

    def test_live_btc_badge_has_skeleton_before_quotes(self):
        self.assertIn('<span class="lb-px lb-sk" id="lbPx"></span>', self.land)
        self.assertIn('<span class="lb-chg lb-sk" id="lbChg"></span>', self.land)
        self.assertIn('@keyframes lbShim', self.land_css)
        fn = fn_body(self.html, 'lpPaintTick')
        self.assertIn("(S.quotes || {})['BTCUSDT']", fn)
        self.assertIn('lbPx', fn)
        self.assertIn('lbChg', fn)
        self.assertIn("px.className = 'lb-px'", fn)          # 스켈레톤(.lb-sk)을 걷어낸다
        self.assertIn('#landB .lb-px.lb-sk, #landB .lb-chg.lb-sk{', self.land_css)
        self.assertIn('lpPaintTick()', fn_body(self.html, 'updateHeader'))
        qm = fn_body(self.html, 'quoteMarkets')
        self.assertIn("m['BTCUSDT'] = 1", qm)

    def test_landing_display_rules_and_ad_inflow_safecta_hide(self):
        self.assertIn('#landB{display:none;}', self.land_css)
        self.assertIn('html[data-land] #landB{display:block;position:fixed;inset:0;z-index:200;', self.land_css)
        self.assertIn('html[data-land] #bootSplash{display:none !important;}', self.land_css)
        self.assertIn('#landB.lb-out{opacity:0;pointer-events:none;}', self.land_css)
        # 언어별 표시
        for lang in ('ko', 'en', 'ja', 'tw', 'es'):
            self.assertIn('html[data-land-lang="%s"] #landB .lb-%s' % (lang, lang), self.land_css)
        # 광고 유입 ?r=ig-ad-* → 하단 PWA 설치 배너·광고/제휴 문의(safecta) 숨김
        self.assertIn('html[data-ad-inflow] .safecta{display:none !important;}', self.html)

    def test_head_script_decides_landing_for_ad_and_first_visit(self):
        head = self.html[:self.html.index('<style>')]
        for tok in ("/(^|[-_])ig-ad($|[-_])/.test(landRv)", "de.setAttribute('data-ad-inflow', '1')",
                    "de.setAttribute('data-land-lang', bl)", "de.setAttribute('data-land', landKind)",
                    "ssG('cc2:landAuto') !== '1'", "lsG('cc2:landSeen') !== '1'",
                    "lsG('cc2:gameHookSeen') !== '1'", "landRv === 'challenge'",
                    "landKind = 'ad'", "landKind = 'first'"):
            self.assertIn(tok, head, tok)
        # 예전 부팅 스플래시 판정은 그대로 남아 있다
        self.assertIn("de.setAttribute('data-boot-lang', bl);", head)
        self.assertIn('window.__ccNoWebFont = true;', head)

    def test_landing_actions_wired_to_battle_and_duel(self):
        bind = fn_body(self.html, 'lpBind')
        self.assertIn("cta.addEventListener('click', function () { lpGo('battle'); })", bind)
        self.assertIn("alt.addEventListener('click', function () { lpGo('duel'); })", bind)
        self.assertIn("x.addEventListener('click', function () { lpGo('chart'); })", bind)
        self.assertIn("skip.addEventListener('click', function () { lpGo('chart'); })", bind)
        go = fn_body(self.html, 'lpGo')
        self.assertIn("kind === 'battle'", go)
        self.assertIn("kind === 'duel'", go)
        self.assertIn('ghOpenBattle()', go)
        self.assertIn('ghOpenDuel()', go)
        self.assertIn("GAME_ENTRY = (land === 'ad') ? 'auto' : 'hook'", go)
        self.assertIn("classList.add('lb-out')", go)
        self.assertIn("removeAttribute('data-land')", go)
        # ghBoot — 랜딩이 떠 있으면 랜딩이 맡고, ?r=challenge 면 친구 대결 방 만들기 탭
        gb = fn_body(self.html, 'ghBoot')
        self.assertIn('if (lpActive()) { try { lpBoot(); } catch (e) {} return; }', gb)
        self.assertIn("=== 'challenge'", gb)
        self.assertIn('ghOpenDuel()', gb)
        self.assertIn('ghInflow()', gb)
        self.assertIn('ghOpenBattle()', gb)
        duel = fn_body(self.html, 'ghOpenDuel')
        self.assertIn("btSwitchMode('duel')", duel)
        self.assertIn("openSheet('sheet-battle')", duel)
        # lpBoot — 봤음 기록 + 광고 유입은 한 탭에서 한 번
        lb = fn_body(self.html, 'lpBoot')
        self.assertIn('lsRawSet(LP_SEEN', lb)
        self.assertIn('lsRawSet(GH_SEEN', lb)
        self.assertIn("kind === 'ad'", lb)
        self.assertIn('ssSet(LP_AUTO', lb)
        self.assertIn('ssSet(GH_AUTO', lb)
        # boot() 가 lpBind 를 연결한다
        boot = fn_body(self.html, 'boot')
        self.assertIn('try { lpBind(); } catch (e) {}', boot)


class CandleFastLoadTest(unittest.TestCase):
    """3. 캔들 2단계 고속 로딩 — 300봉 먼저 → 뒤에서 1,000봉 조용히 병합."""

    def setUp(self):
        self.html = read(INDEX)

    def test_fast_and_full_bar_constants(self):
        self.assertIn('var LOAD_BARS = 1000;', self.html)
        self.assertIn('var FAST_BARS = 300;', self.html)

    def test_load_series_draws_300_first_then_fills_1000(self):
        ls = fn_body(self.html, 'loadSeries')
        self.assertIn('candlesShared(mkt, tf, FAST_BARS)', ls)
        self.assertIn('fullSeriesFill(mkt, tf, gen)', ls)
        self.assertNotIn('candlesShared(mkt, tf, LOAD_BARS)', ls)      # 첫 요청은 300봉만
        fill = fn_body(self.html, 'fullSeriesFill')
        self.assertIn('candlesShared(mkt, tf, LOAD_BARS)', fill)
        self.assertIn('mergeOlderActive(rows)', fill)
        self.assertIn('gen !== S.gen', fill)                            # 종목·봉이 바뀌면 늦게 온 응답은 버린다
        mo = fn_body(self.html, 'mergeOlderActive')
        self.assertIn('older.concat(S.candles)', mo)
        self.assertIn('shiftFreehand(added)', mo)
        self.assertIn('S.homeRange.from + added', mo)
        self.assertIn('setVisibleLogicalRange({ from: vr.from + added, to: vr.to + added })', mo)

    def test_split_pane_load_also_does_two_stage(self):
        pl = fn_body(self.html, 'paneLoad')
        self.assertIn('candlesShared(mkt, tf, FAST_BARS)', pl)
        self.assertIn('paneFullFill(p, reqId, mkt, tf)', pl)
        pf = fn_body(self.html, 'paneFullFill')
        self.assertIn('candlesShared(mkt, tf, LOAD_BARS)', pf)
        self.assertIn('older.concat(p.candles)', pf)
        self.assertIn('p.reqId !== reqId', pf)
        self.assertIn('p.homeRange.from + added', pf)

    def test_tick_and_load_older_unchanged(self):
        self.assertIn('candlesShared(mkt, tf, 2)', fn_body(self.html, 'tickCandles'))
        lo = fn_body(self.html, 'loadOlder')
        self.assertIn('candlesApi(mkt, tf, 300, oldest)', lo)
        self.assertIn('mergeOlderActive(rows)', lo)


class ChallengeFriendButtonTest(unittest.TestCase):
    """4. 결과 화면 친구 도전장 버튼 — 4개 모드 결과 카드 + 5개 언어 + 공유/복사 + 링크."""

    def setUp(self):
        self.html = read(INDEX)

    def test_every_result_card_has_challenge_button_and_duel_room_link(self):
        # 2026-12-21 친구 대결 종료 화면(duResultHTML·duEndedHTML)은 '최종 순위 + 텔레그램 버튼'만 남기고 정리했다.
        for name, n in (('btResultHTML', 1), ('svResultHTML', 1), ('duResultHTML', 0), ('duEndedHTML', 0), ('mvResultHTML', 2)):
            body = fn_body(self.html, name)
            self.assertEqual(body.count('chalBtnHTML()'), n, name)
            self.assertEqual(body.count('chalLinkHTML()'), n, name)
        # btChal 은 결과 버튼 묶음 안에서 첫 버튼
        bt = fn_body(self.html, 'btResultHTML')
        self.assertLess(bt.index('chalBtnHTML()'), bt.index('id="btShareImg"'))

    def test_challenge_button_copy_in_five_languages(self):
        btn = fn_body(self.html, 'chalBtnHTML')
        self.assertIn('id="btChal"', btn)
        self.assertIn("'🤝 친구에게 도전장 보내기', '🤝 Challenge a Friend', '🤝 友達に挑戦状を送る', '🤝 向朋友下戰帖', '🤝 Retar a un amigo'", btn)
        link = fn_body(self.html, 'chalLinkHTML')
        self.assertIn('data-duelgo="1"', link)
        self.assertIn("'👥 친구 대결 방 만들기 →', '👥 Create a friend duel room →', '👥 友達対決の部屋を作る →', '👥 建立好友對決房間 →', '👥 Crear sala de duelo con amigos →'", link)

    @staticmethod
    def _t_args(body):
        """함수 본문의 첫 t(...) 호출에서 최상위 인자 5개를 뽑는다(문자열·+·식별자 지원)."""
        m = re.search(r'(?<![\w$.])t\s*\(', body)
        if not m:
            raise AssertionError('t(...) 호출 없음')
        i = m.end() - 1
        depth = 0
        args, cur, q, k = [], '', None, i
        while k < len(body):
            ch = body[k]
            if q:
                cur += ch
                if ch == '\\':
                    cur += body[k + 1]
                    k += 2
                    continue
                if ch == q:
                    q = None
            elif ch in '\'"`':
                q = ch
                cur += ch
            elif ch == '(':
                depth += 1
                cur += ch
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
                cur += ch
            elif ch == ',' and depth == 1:
                args.append(cur.strip())
                cur = ''
            else:
                cur += ch
            k += 1
        return args

    @staticmethod
    def _literal_text(arg):
        """인자 식에서 작은따옴표 문자열 리터럴만 이어 붙인다(변수·표현식은 뺀다)."""
        return ''.join(re.findall(r"'((?:[^'\\]|\\.)*)'", arg))

    def test_challenge_messages_have_five_languages_and_no_hangul_outside_ko(self):
        for fn in ('chalBtnHTML', 'chalLinkHTML', 'btChallengeText', 'svChallengeText',
                   'duChallengeText', 'mvChallengeText'):
            body = fn_body(self.html, fn)
            if fn.endswith('Text'):
                # 2026-12-29 — 모드별 도착 링크: $1→$100만은 자기 게임(?play=mil)으로, 나머지는 ?r=challenge
                mode = {'btChallengeText': 'ai', 'svChallengeText': 'surv',
                        'duChallengeText': 'duel', 'mvChallengeText': 'mil'}[fn]
                self.assertIn("chalUrl('%s')" % mode, body, fn)
            calls = [body]
            if fn == 'mvChallengeText':
                # 결과(달성) 분기와 파산 분기에 t(...) 가 하나씩 — 둘 다 5개 언어
                parts = body.split('return ')
                calls = [x for x in parts if 't(' in x]
                self.assertGreaterEqual(len(calls), 2, fn)
            for blk in calls:
                args = self._t_args(blk)
                self.assertEqual(len(args), 5, (fn, args))
                for arg in args[1:4 + 1]:                 # en·ja·tw·es 리터럴에 한글 없음
                    self.assertIsNone(HANGUL.search(self._literal_text(arg)), (fn, arg))

    def test_challenge_share_uses_navigator_share_or_clipboard_copy(self):
        cs = fn_body(self.html, 'chalShare')
        self.assertIn('navigator.share', cs)
        self.assertIn("navigator.share({ title: 'ChartPing', text: txt })", cs)
        self.assertIn('btCopy(txt)', cs)
        cu = fn_body(self.html, 'chalUrl')
        self.assertIn("'https://aichartping.com/?lang=' + encodeURIComponent(LANG)", cu)
        self.assertIn("'&play=mil&r=mil-challenge'", cu)      # $1→$100만 도전장은 자기 게임 화면으로
        self.assertIn("'&r=challenge'", cu)                  # 나머지 모드는 친구 대결 탭으로
        share = fn_body(self.html, 'btChallengeShare')
        for fn in ('svChallengeText', 'duChallengeText', 'mvChallengeText', 'btChallengeText'):
            self.assertIn(fn + '()', share)

    def test_bind_handlers_for_challenge_and_duel_room(self):
        bind = fn_body(self.html, 'btBind')
        self.assertIn("tgt.closest('#btChal')", bind)
        self.assertIn('btChallengeShare()', bind)
        self.assertIn("tgt.closest('[data-duelgo]')", bind)
        self.assertIn("btSwitchMode('duel')", bind)
        css = self.html[self.html.index('<style>'):self.html.index('</style>')]
        self.assertIn('.bt-go.chal{', css)
        self.assertIn('.bt-duelgo{', css)

    def test_no_new_tracking_calls_in_challenge_flow(self):
        for fn in ('chalShare', 'btChallengeShare', 'btChallengeText', 'svChallengeText',
                   'duChallengeText', 'mvChallengeText', 'chalUrl', 'chalBtnHTML', 'chalLinkHTML'):
            body = fn_body(self.html, fn)
            self.assertNotIn('gameTrack', body, fn)
            self.assertNotIn('track(', body, fn)


class DeploySyncTest(unittest.TestCase):
    def test_web_chart_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/ 사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), read(INDEX))
        for name in ('app.py', 'manifest.webmanifest', 'sw.js', 'logo-cp.png', 'favicon-32.png', 'favicon.ico',
                     'icon-192.png', 'icon-512.png', 'icon-maskable-512.png', 'apple-touch-icon.png'):
            wp = os.path.join(REPO, '..', '..', 'web-chart', name)
            if not os.path.exists(wp):
                self.skipTest('web-chart/ 사본이 없는 환경')
            with open(os.path.join(REPO, name), 'rb') as a, open(wp, 'rb') as b:
                self.assertEqual(a.read(), b.read(), name + ' 가 web-chart/ 와 다릅니다')


# ── 브라우저 검사 (Playwright 가 있으면) ───────────────────────────────
try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                    # noqa: BLE001
    _PW = False


@unittest.skipUnless(_PW, 'playwright 가 없어 브라우저 검사를 건너뜁니다')
class LandingBrowserTest(unittest.TestCase):
    """실제 브라우저 — 시안 B 랜딩 표시·CTA/친구 대결/건너뛰기·?r=challenge 도착."""

    @classmethod
    def setUpClass(cls):
        import logging
        import threading
        from werkzeug.serving import make_server
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cls.srv = make_server('127.0.0.1', 0, A.app, threaded=True)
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
        except Exception as exc:                       # noqa: BLE001
            self.skipTest('Chromium 을 띄우지 못했습니다: %s' % str(exc)[:120])

    def _page(self, br, locale='en-US'):
        ctx = br.new_context(viewport={'width': 390, 'height': 844}, locale=locale)
        page = ctx.new_page()
        errs = []
        page.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:150]))
        page.on('console', lambda m: errs.append('console: ' + m.text[:150]) if m.type == 'error' else None)
        return ctx, page, errs

    LAND = ("(() => { const b = document.getElementById('landB'); const cs = getComputedStyle(b);"
            " return {land: document.documentElement.getAttribute('data-land') || '', display: cs.display,"
            " text: b.innerText.replace(/\\s+/g, ' ').trim()}; })()")

    def test_ad_landing_alt_opens_friend_duel_tab(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errs = self._page(br, 'en-US')
            page.goto(self.base + '?lang=en&r=ig-ad-battle&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("getComputedStyle(document.getElementById('landB')).display !== 'none'", timeout=15000)
            d = page.evaluate(self.LAND)
            self.assertEqual(d['land'], 'ad')
            self.assertIsNone(HANGUL.search(d['text']), d['text'])
            self.assertIn('beat the AI?', d['text'])
            self.assertIn('PREVIEW', d['text'])
            page.click('#lbAlt')
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=8000)
            page.wait_for_timeout(400)
            tab = page.evaluate("document.querySelector('#btTabs .on').getAttribute('data-btmode')")
            self.assertEqual(tab, 'duel')
            self.assertEqual(page.evaluate(self.LAND)['land'], '')
            self.assertIn('Create a room', page.evaluate("document.getElementById('btBody').innerText"))
            self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_first_visit_shows_landing_once_and_skip_reveals_chart(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errs = self._page(br, 'ko-KR')
            page.goto(self.base + '?lang=ko&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("getComputedStyle(document.getElementById('landB')).display !== 'none'", timeout=15000)
            d = page.evaluate(self.LAND)
            self.assertEqual(d['land'], 'first')
            self.assertIn('이길 수 있을까?', d['text'])
            self.assertIn('3일간의 AI 대결 시작', d['text'])
            self.assertIn('차트만 보기', d['text'])
            page.click('#lbSkip')
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate(self.LAND)['land'], '')
            self.assertEqual(page.evaluate(self.LAND)['display'], 'none')
            self.assertEqual(page.evaluate("document.body.dataset.sheet || ''"), '')
            # 같은 브라우저 새로고침 — 랜딩이 다시 뜨지 않는다
            page.reload(wait_until='load', timeout=60000)
            page.wait_for_timeout(1200)
            self.assertEqual(page.evaluate(self.LAND)['display'], 'none')
            self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()

    def test_challenge_link_opens_duel_room_tab_directly(self):
        with sync_playwright() as pw:
            br = self._launch(pw)
            ctx, page, errs = self._page(br, 'en-US')
            page.goto(self.base + '?lang=en&r=challenge&no_track=1', wait_until='load', timeout=60000)
            page.wait_for_function("document.body.dataset.sheet === 'sheet-battle'", timeout=15000)
            self.assertEqual(page.evaluate("document.querySelector('#btTabs .on').getAttribute('data-btmode')"), 'duel')
            self.assertEqual(page.evaluate(self.LAND)['display'], 'none')
            self.assertEqual([e for e in errs if 'favicon' not in e.lower()][:3], [])
            ctx.close()
            br.close()


if __name__ == '__main__':
    unittest.main()
