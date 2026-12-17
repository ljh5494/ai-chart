"""스페인어(ES — 스페인·중남미) 확장 검증.

2026-12-17 국가별 확장 순번(스페인·중남미)으로 넣은 것을 본다.
  1) 언어 목록에 ES(Español)가 있고, 브라우저 언어 es-ES·es-419·es-MX 를 알아본다
  2) 스페인어 사전(ES)이 ZH 사전의 모든 문구 + 화면 전용 문구를 덮고, 값에 한글이 없다
  3) 스페인(.MC)·멕시코(.MX)·브라질(.SA) 주식과 IBEX 35·IPC Mexico·Bovespa·MERVAL·EURUSD=X 등
     — 화면(index.html)과 서버(app.py)가 같은 종목을 안다
  4) AI 분석 프롬프트·폴백·작도 명령·알림 문구·시황(FNG)이 스페인어를 지원한다

화면은 문자열 검사(화면 없이 도는 단위 검사), 서버는 app.py 를 그대로 불러 확인한다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="es-test-")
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


HANGUL = re.compile('[\uac00-\ud7a3]')


def es_dict(html):
    """index.html 의 ES 사전을 {키: 값} 으로 읽는다."""
    i = html.index('  var ES = {')
    j = html.index('};  // ← ES 끝', i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    out = {}
    for k, v in pairs:
        out[eval(k)] = eval(v)
    return out


def zh_dict(html):
    i = html.index('  var ZH = {')
    j = html.index('};  // ← ZH 끝', i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    return {eval(k): eval(v) for k, v in pairs}


class LangSwitchTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_langs_has_es(self):
        self.assertRegex(self.html, r"\{ code: 'es', tag: 'ES', flag: '🇪🇸', label: 'Español' \}")

    def test_browser_language_detection(self):
        # es 로 시작하는 브라우저 언어는 모두 스페인어 화면으로 보낸다(es-ES·es-419·es-MX).
        i = self.html.index('var LANG = (function () {')
        block = self.html[i:i + 2400]
        self.assertIn("nav.indexOf('es') === 0", block)
        self.assertIn("return 'es'", block)
        self.assertIn("q.indexOf('es-') === 0", block)

    def test_lang_query_param(self):
        self.assertIn("/[?&]lang=([^&#]*)/.exec(location.search", self.html)
        self.assertIn("if (q && LANG_CODES.indexOf(q) >= 0) return q;", self.html)

    def test_t_has_fifth_argument(self):
        self.assertIn('function t(ko, en, ja, zh, es) {', self.html)
        i = self.html.index('function t(ko, en, ja, zh, es) {')
        body = self.html[i:i + 500]
        self.assertIn("if (LANG === 'es') return es || ES[ko] || en || ko;", body)

    def test_is_es_helper(self):
        self.assertIn("function isEs() { return LANG === 'es'; }", self.html)

    def test_meta_i18n_es(self):
        for code in ('ko', 'en', 'ja', 'tw', 'es'):
            self.assertIn("%s: { title: " % code, self.html)
        self.assertIn("es: { title: 'ChartPing — Deja de mirar gráficos", self.html)

    def test_apply_lang_static_uses_es(self):
        i = self.html.index('function applyLangStatic() {')
        body = self.html[i:i + 1200]
        self.assertIn("if (LANG === 'es') return ES[ko] || en || ko;", body)

    def test_chart_locale_es(self):
        self.assertIn("'es-ES'", self.html)
        self.assertIn("var MONTH_ES = ['ene', 'feb', 'mar',", self.html)


class EsDictTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.es = es_dict(self.html)
        self.zh = zh_dict(self.html)

    def test_dictionary_size(self):
        self.assertGreaterEqual(len(self.es), 700, '스페인어 사전이 너무 적습니다: %d' % len(self.es))
        self.assertGreaterEqual(len(self.es), len(self.zh), '번체 사전 문구를 다 덮지 못했습니다')

    def test_covers_every_zh_key(self):
        missing = [k for k in self.zh if k not in self.es]
        self.assertEqual(missing[:10], [], '번체 사전에는 있는데 스페인어에 빠진 문구: %s' % missing[:10])

    def test_safety_footer_lines(self):
        key = '🛡️ 리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 · 소스 공개'
        self.assertIn(key, self.es)
        self.assertIn('Sin grupos de señales', self.es[key])
        key2 = '🛡️ 리딩방·유료방 초대, 매수/매도 유도, 입금·송금 요구는 하지 않습니다. 텔레그램 알림은 신청한 본인과 1:1로만 오가고, 회원가입·설치·결제 없이 쓸 수 있어요.'
        self.assertIn('grupos de señales', self.es[key2])
        self.assertIn('1:1', self.es[key2])

    def test_telegram_safe_badge(self):
        key = '개인용 1:1 가격 알림봇 — 리딩방·채팅방 초대, 매수/매도 유도, 입금 요구 일절 없음'
        self.assertIn(key, self.es)
        self.assertIn('Bot personal', self.es[key])
        self.assertIn('1:1', self.es[key])

    def test_new_ui_words(self):
        # 지표 빠른 조작 바·구름대 반전 시그널·패널 높이·스페인 탭
        for ko, word in (('숨기기', 'Ocultar'), ('더보기', 'Más'), ('지표 범례 접기/펼치기', 'leyenda'),
                         ('패널 높이 조절', 'altura del panel'), ('스페인·중남미', 'España'),
                         ('구름대 반전 시그널', 'nube'), ('일목균형표 · 구름대', 'Ichimoku')):
            self.assertIn(ko, self.es, '스페인어 사전에 빠진 문구: %s' % ko)
            self.assertIn(word, self.es[ko])

    def test_chart_words(self):
        for ko, word in (('추세선', 'tendencia'), ('수평선', 'horizontal'), ('피보나치', 'Fibonacci'),
                         ('지지', 'Soporte'), ('저항', 'Resistencia'), ('알림', 'Alerta'),
                         ('텔레그램 실시간 알림', 'Telegram')):
            self.assertIn(ko, self.es, '스페인어 사전에 빠진 문구: %s' % ko)
            self.assertIn(word, self.es[ko])

    def test_no_hangul_leak_in_values(self):
        bad = []
        for k, v in self.es.items():
            if HANGUL.search(v):
                bad.append((k, v))
                break
        self.assertEqual(bad[:5], [], '스페인어 값에 한글이 남았습니다: %s' % bad[:5])

    def test_static_html_strings_covered(self):
        """data-en 이 붙은 정적 HTML 글자·aria-label 의 한국어 원문도 ES 사전에 있다."""
        import html as H
        missing = []
        for m in re.finditer(r'<([a-zA-Z0-9]+)\b([^>]*\bdata-en="[^"]*"[^>]*)>(.*?)</\1>', self.html, re.S):
            attrs, inner = m.group(2), m.group(3)
            if 'data-en-attr' in attrs:
                for am in re.finditer(r'([a-z-]+)="([^"]*)"', attrs):
                    if am.group(1) in ('aria-label', 'title', 'placeholder'):
                        k = H.unescape(am.group(2))
                        if HANGUL.search(k) and k not in self.es:
                            missing.append(k[:50])
            else:
                k = H.unescape(re.sub(r'<[^>]+>', '', inner)).strip()
                if k and HANGUL.search(k) and k not in self.es:
                    missing.append(k[:50])
        self.assertEqual(sorted(set(missing))[:8], [], '정적 HTML 스페인어 누락: %s' % sorted(set(missing))[:8])


def js_func_body(html, name):
    """function name(...) { ... } 본문을 괄호 짝으로 잘라 온다."""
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


def tool_defs(html):
    """TOOL_DEF 의 한 줄씩을 {키: {n,e,j,z,s,...}} 로 읽는다."""
    i = html.index('var TOOL_DEF = {')
    j = html.index('\n  };', i)
    out = {}
    for line in html[i:j].split('\n'):
        m = re.match(r"\s*(\w+)\s*:\s*\{(.*)\},?\s*$", line)
        if not m:
            continue
        fields = dict(re.findall(r"(\w+)\s*:\s*'((?:[^'\\]|\\.)*)'", m.group(2)))
        out[m.group(1)] = fields
    return out


def tool_groups(html):
    i = html.index('var TOOL_GROUPS = [')
    j = html.index('];', i)
    rows = re.findall(r"\[([^\[\]]*)\]", html[i:j])
    return [re.findall(r"'((?:[^'\\]|\\.)*)'", r) for r in rows]


class DrawToolboxEsTest(unittest.TestCase):
    """그리기 도구함(30종 이름·9개 그룹)이 스페인어로도 나오는지."""

    def setUp(self):
        self.html = read(INDEX)
        self.tools = tool_defs(self.html)
        self.groups = tool_groups(self.html)

    def test_tool_count(self):
        self.assertGreaterEqual(len(self.tools), 28, '도구 정의가 28종보다 적습니다: %d' % len(self.tools))

    def test_every_tool_has_es_name(self):
        missing = [k for k, f in self.tools.items() if not f.get('s')]
        self.assertEqual(missing, [], '스페인어 이름이 빠진 도구: %s' % missing)
        for k, f in self.tools.items():
            self.assertFalse(HANGUL.search(f['s']), '%s 의 스페인어 이름에 한글: %s' % (k, f['s']))
            self.assertTrue(f.get('e'), '%s 에 영어 이름이 없습니다' % k)
            self.assertTrue(f.get('j'), '%s 에 일본어 이름이 없습니다' % k)
            self.assertTrue(f.get('z'), '%s 에 번체 이름이 없습니다' % k)

    def test_tool_names_are_unique_per_group(self):
        for g in self.groups:
            names = [self.tools[k]['s'] for k in self.tools if self.tools[k].get('g') == g[0]]
            self.assertEqual(len(names), len(set(names)), '그룹 %s 의 스페인어 이름이 겹칩니다: %s' % (g[0], names))

    def test_groups_have_spanish(self):
        for g in self.groups:
            self.assertEqual(len(g), 6, '그룹 줄에 스페인어가 빠졌습니다: %s' % g)
            self.assertTrue(g[5])
            self.assertFalse(HANGUL.search(g[5]), '그룹 스페인어 이름에 한글: %s' % g[5])

    def test_toolname_switches_for_es(self):
        body = js_func_body(self.html, 'toolName')
        self.assertIn("if (isEs()) return d.s || ES[d.n] || d.e || d.n;", body)
        body2 = js_func_body(self.html, 'toolGroupName')
        self.assertIn("if (isEs()) return g[5] || g[2] || g[1];", body2)

    def test_toast_translates_for_es(self):
        self.assertIn('if (isEs()) msg = ES[msg] || EN_TOAST[msg] || msg;', self.html)

    def test_all_t_calls_cover_es(self):
        """t('한글', ...) 은 5번째 인자를 주거나 ES 사전에 key 가 있어야 한다."""
        es = es_dict(self.html)
        missing = []
        for m in re.finditer(r"\bt\(\s*'((?:[^'\\]|\\.)*)'", self.html):
            key = m.group(1)
            if not HANGUL.search(key) or key in es:
                continue
            depth, i, args = 1, m.start() + 2, 1
            while i < len(self.html) and depth:
                c = self.html[i]
                if c == '(':
                    depth += 1
                elif c == ')':
                    depth -= 1
                elif c == ',' and depth == 1:
                    args += 1
                i += 1
            if args < 5:
                line = self.html.count('\n', 0, m.start()) + 1
                missing.append((line, key[:40]))
        self.assertEqual(missing[:8], [], '스페인어가 빠진 t() 호출: %s' % missing[:8])


class EsStockTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_frontend_kinds(self):
        self.assertIn("if (/\\.MC$|\\.MX$|\\.SA$/.test(m)) return 'es';", self.html)
        self.assertIn("if (k === 'es') return esCcy(m).sym + fmtPrice(v, m);", self.html)
        self.assertIn("function esCcy(m) {", self.html)

    def test_frontend_tab(self):
        self.assertIn('data-tab="es"', self.html)
        self.assertIn('data-cnt="es"', self.html)
        self.assertIn("L.watch.tab === 'es'", self.html)

    def test_frontend_name_uses_s(self):
        self.assertIn('if (isEs()) return r.s || r.e || r.k || r.m || \'\';', self.html)
        # 서버가 내려준 스페인어 이름(s)이 S.stocks → S.mmap 행으로 옮겨져야 화면에 스페인어 이름이 뜬다.
        self.assertIn("j: s.j, z: s.z, s: s.s,", self.html)
        self.assertIn("j: s.j, z: s.z, s: s.s, kw: s.kw || '', kind: s.kind || kindOf(s.m) };", self.html)

    def test_frontend_kind_badges(self):
        self.assertIn("var KIND_BADGE_ES = {", self.html)
        self.assertIn("if (isEs()) return KIND_BADGE_ES[k] || '';", self.html)

    def test_server_kind_and_unit(self):
        for m in ('SAN.MC', 'TEF.MC', 'ITX.MC', 'IBE.MC', 'BBVA.MC', 'REP.MC', 'AMS.MC',
                  'AMXB.MX', 'BIMBOA.MX', 'WALMEX.MX', 'PETR4.SA', 'VALE3.SA', 'ITUB4.SA'):
            self.assertEqual(A.kind_of(m), 'es', m)
        self.assertEqual(A.kind_of('^IBEX'), 'idx')
        self.assertEqual(A.kind_of('^MXX'), 'idx')
        self.assertEqual(A.kind_of('^BVSP'), 'idx')
        self.assertEqual(A.kind_of('EURUSD=X'), 'fx')
        self.assertEqual(A.kind_of('7203.T'), 'jp')     # 기존 일본 주식은 그대로
        self.assertEqual(A.unit_of('SAN.MC'), '유로')
        self.assertEqual(A.unit_of('SAN.MC', 'es'), 'euros')
        self.assertEqual(A.unit_of('PETR4.SA', 'es'), 'reales brasileños')
        self.assertEqual(A.es_ccy('AMXB.MX'), 'MXN')
        self.assertEqual(A.es_ccy('VALE3.SA'), 'BRL')

    def test_server_price_format(self):
        self.assertEqual(A._fmt_price(9.98, 'SAN.MC'), '9.98')
        self.assertEqual(A._fmt_price(57.84, 'ITX.MC'), '57.84')
        self.assertEqual(A._fmt_price(18643.8, '^IBEX'), '18,643.80')

    def test_server_stock_rows(self):
        rows = {r['m']: r for r in A.STOCK_POPULAR}
        self.assertIn('SAN.MC', rows)
        self.assertEqual(rows['SAN.MC']['kind'], 'es')
        self.assertEqual(rows['SAN.MC']['s'], 'Banco Santander')
        self.assertEqual(rows['TEF.MC']['e'], 'Telefónica')
        self.assertEqual(rows['^IBEX']['s'], 'IBEX 35')
        self.assertEqual(rows['^MXX']['s'], 'IPC México')
        self.assertEqual(rows['^BVSP']['s'], 'Bovespa')
        self.assertGreaterEqual(sum(1 for r in A.STOCKS if r['kind'] == 'es'), 13)

    def test_load_reports_es_group(self):
        old = A.fetch_markets
        A.fetch_markets = lambda: []
        try:
            res = A.CLIENT.get("/api/load") if hasattr(A, "CLIENT") else None
        finally:
            A.fetch_markets = old
        # 라우트 테스트는 다른 파일에 있고, 여기서는 목록만 확인한다.
        self.assertEqual(A.STOCK_GROUP_COUNTS.get('es'), 13)
        # 카탈로그(data/stocks_catalog.json) 맨 앞이 인기주 순서와 같아야 한다.
        self.assertEqual(A.STOCKS[70]['m'], 'SAN.MC')


class EsAiTest(unittest.TestCase):
    def test_lang_of(self):
        for v in ('es', 'es-ES', 'es-419', 'es-MX', 'es-AR', 'ES'):
            self.assertEqual(A._lang_of(v), 'es', v)
        self.assertEqual(A._lang_of('tw'), 'tw')
        self.assertEqual(A._lang_of('ja'), 'ja')
        self.assertEqual(A._lang_of('en'), 'en')
        self.assertEqual(A._lang_of('ko'), 'ko')

    def test_system_prompt(self):
        self.assertIn('español', A.GEMINI_SYSTEM_ES)
        self.assertIn('ChartPing', A.GEMINI_SYSTEM_ES)
        self.assertIn('IBEX', A.GEMINI_SYSTEM_ES)
        self.assertIn('SAN.MC', A.GEMINI_SYSTEM_ES)

    def test_notices(self):
        for key in ('bad_key', 'quota', 'blocked', 'timeout', 'network', 'bad_request', 'empty',
                    'no_model', 'unavailable'):
            self.assertIn(key, A.GEMINI_NOTICES_ES)
        self.assertIn('es', A.AI_RATE_NOTICES)

    def test_intent_words(self):
        self.assertTrue(A.INTENT_WORDS_ES)
        low = 'muéstrame el soporte y la resistencia'
        wants = [name for name, words in A.INTENT_WORDS_ES if any(w in low for w in words)]
        self.assertIn('levels', wants)

    def test_draw_words(self):
        for w in ('soporte', 'resistencia', 'línea de tendencia', 'entrada', 'stop', 'objetivo', 'largo', 'corto'):
            self.assertTrue(any(w in x for x in
                                (A.DRAW_LEVEL_WORDS + A.DRAW_RR_WORDS + A.DRAW_ACT_WORDS)),
                            '작도 단어에 빠짐: %s' % w)

    def test_draw_intent_es(self):
        self.assertEqual(A._draw_intent('dibuja el soporte y la resistencia', {}), 'levels')
        self.assertEqual(A._draw_intent('muéstrame la entrada y el stop', {}), 'rr')
        self.assertEqual(A._draw_intent('ondas de Elliott, ¿cómo la ves?', {}), 'elliott')

    def test_builtin_answer_es(self):
        ctx = {
            'brief': {'market': 'SAN.MC', 'price': 9.98,
                      'verdict': {'label': '강세', 'bull': 5, 'bear': 2},
                      'levels': {'supports': [{'p': 9.5, 'd': -2.5}],
                                 'resistances': [{'p': 10.5, 'd': 3.0}]},
                      'momentum': {'rsi': 58.4}},
            'quote': {'r': 0.0123},
        }
        out = A._builtin_answer_es('¿cómo va?', ctx, 'SAN.MC', '15m', None)
        self.assertIn('Banco Santander', out)
        self.assertIn('Soporte', out)
        self.assertIn('Resistencia', out)
        self.assertIn('euros', out)
        self.assertNotIn('지지', out)
        self.assertFalse(HANGUL.search(out), '스페인어 내장 답변에 한글: %s' % out)

    def test_ctx_text_es_no_hangul(self):
        ctx = {
            'brief': {'market': 'SAN.MC', 'price': 9.98,
                      'verdict': {'label': '강세', 'bull': 5, 'bear': 2, 'text': '한국어 설명'},
                      'levels': {'supports': [{'p': 9.5, 'd': -2.5}],
                                 'resistances': [{'p': 10.5, 'd': 3.0}]},
                      'momentum': {'rsi': 58.4, 'macd': 'gold'}},
            'quote': {'r': 0.0123},
        }
        out = A._ctx_text_es(ctx, 'SAN.MC', '15m')
        self.assertIn('Banco Santander', out)
        self.assertIn('Soporte', out)
        self.assertFalse(HANGUL.search(out), '스페인어 컨텍스트에 한글: %s' % out)

    def test_alert_message_es(self):
        alert = {'market': 'SAN.MC', 'tf': '15m', 'kind': 'hline', 'lang': 'es'}
        msg = A._alert_message(alert, 9.98, 10.0, False, 'es')
        self.assertIn('🔔', msg)
        self.assertIn('Ahora', msg)
        self.assertIn('línea horizontal', msg)
        self.assertIn('Banco Santander', msg)
        self.assertNotIn('도달', msg)
        self.assertFalse(HANGUL.search(msg), '스페인어 알림에 한글: %s' % msg)
        cond = {'market': 'BTCUSDT', 'tf': '15m', 'kind': 'rsi', 'lang': 'es', 'threshold': 70, 'direction': 'above'}
        cmsg = A._alert_cond_message(cond, 71.2, 'es')
        self.assertIn('RSI', cmsg)
        self.assertIn('nivel', cmsg)
        self.assertNotIn('기준', cmsg)
        self.assertFalse(HANGUL.search(cmsg), '스페인어 조건 알림에 한글: %s' % cmsg)

    def test_alert_ago_es(self):
        import time
        self.assertEqual(A._alert_ago(time.time() - 90, 'es'), 'hace 1 min')
        self.assertEqual(A._alert_ago(time.time() - 5, 'es'), 'ahora mismo')

    def test_alert_repeat_es(self):
        alert = {'repeatSec': 300, 'firedCount': 2}
        self.assertIn('cada 5 min', A._alert_repeat_tag(alert, 'es'))

    def test_brief_es(self):
        d = {
            'market': 'SAN.MC', 'price': 9.98, 'base': 'SAN.MC',
            'verdict': {'label': '강세', 'tone': 'bull', 'bull': 5, 'bear': 2, 'text': '한국어 문장'},
            'trend': {'align': '정배열', 'ema20': 9.8, 'ema200': 8.9, 'text': '한국어'},
            'momentum': {'rsi': 58.4, 'rsiState': '상승 우위', 'macd': 'gold', 'bbPct': 72, 'text': '한국어'},
            'levels': {'supports': [{'p': 9.5}], 'resistances': [{'p': 10.5}], 'text': '한국어'},
            'volume': {'x': 1.4, 'text': '한국어'},
        }
        out = A._brief_es(dict(d))
        self.assertEqual(out['verdict']['label'], 'Alcista')
        blob = ' '.join(str(x) for x in (out['verdict']['text'], out['trend']['text'],
                                         out['momentum']['text'], out['levels']['text'],
                                         out['volume']['text']))
        self.assertIn('señales alcistas', out['verdict']['text'])
        self.assertIn('Soporte', blob)
        self.assertIn('Resistencia', blob)
        self.assertFalse(HANGUL.search(blob), '스페인어 브리프에 한글: %s' % blob)
        self.assertEqual(out['momentum']['rsiState'], 'sesgo alcista')

    def test_elliott_labels_es(self):
        self.assertEqual(A._elliott_words('es', 'main'), 'escenario principal')
        self.assertEqual(A._elliott_words('es', 'impulse'), 'impulso de 5 ondas')
        self.assertEqual(A._elliott_tag('es', 'alt', 'corrective'), 'ABC alternativo')
        for key in ('impulse', 'corrective', 'up', 'down', 'main', 'alt'):
            self.assertNotIn('\uac00', A._elliott_words('es', key))

    def test_pulse_word_es(self):
        temp = A._pulse_temp({'v': 12}, {'r': 0.01}, None, [])
        self.assertIn('word_es', temp)
        self.assertEqual(temp['word_es'], 'Miedo')
        for ko, es in (('Extreme Fear', 'Miedo extremo'), ('Fear', 'Miedo'), ('Neutral', 'Neutral'),
                       ('Greed', 'Codicia'), ('Extreme Greed', 'Codicia extrema')):
            self.assertEqual(A.FNG_ES[ko], es)

    def test_sitemap_has_es(self):
        res = A.app.test_client().get("/sitemap.xml")
        body = res.get_data(as_text=True)
        self.assertIn("?lang=es", body)


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
