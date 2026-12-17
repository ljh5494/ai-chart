"""대만·홍콩 번체(ZH-TW) 확장 검증.

2026-12-16 국가별 확장 순번(대만·홍콩)으로 넣은 것을 본다.
  1) 언어 목록에 TW(繁體中文)가 있고, 브라우저 언어 zh-TW·zh-HK·zh-Hant 를 알아본다
  2) 번체 사전(ZH)이 넉넉히 채워져 있고, 특히 오늘 새로 넣은 화면 문구
     (지표 빠른 조작 바·범례 접기·하단 안심 푸터·텔레그램 안심 배지·300봉 경고)가 들어 있다
  3) 대만·홍콩 주식과 통화(NT$·HK$) — 화면(index.html)과 서버(app.py)가 같은 종목을 안다
  4) AI 분석 프롬프트·폴백·작도 명령·알림 문구가 번체를 지원한다

화면은 문자열 검사(화면 없이 도는 단위 검사), 서버는 app.py 를 그대로 불러 확인한다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="zhtw-test-")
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


def zh_dict(html):
    """index.html 의 ZH 사전을 {키: 값} 으로 읽는다."""
    i = html.index('var ZH = {')
    j = html.index('};  // ← ZH 끝', i)
    body = html[i:j]
    pairs = re.findall(r"^\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')\s*,?\s*$", body, re.M)
    out = {}
    for k, v in pairs:
        out[eval(k)] = eval(v)
    return out


class LangSwitchTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_langs_has_tw(self):
        self.assertRegex(self.html, r"\{ code: 'tw', tag: 'TW', flag: '🇹🇼', label: '繁體中文' \}")

    def test_browser_language_detection(self):
        # zh 로 시작하는 브라우저 언어는 모두 번체 화면으로 보낸다(zh-TW·zh-HK·zh-Hant).
        i = self.html.index('var LANG = (function () {')
        block = self.html[i:i + 1800]
        self.assertIn("nav.indexOf('zh') === 0", block)
        self.assertIn("return 'tw'", block)
        # 저장값이 예전 'zh' 로 남아 있어도 tw 로 읽는다.
        self.assertIn("v === 'zh'", block)

    def test_lang_query_param(self):
        # 홍보·공유 링크에 붙인 ?lang=tw 로 바로 번체 화면이 열린다.
        self.assertIn("/[?&]lang=([^&#]*)/.exec(location.search", self.html)
        self.assertIn("if (q && LANG_CODES.indexOf(q) >= 0) return q;", self.html)

    def test_t_has_fourth_argument(self):
        # 2026-12-17 스페인어(es)가 다섯 번째 인자로 붙어 시그니처가 다섯 칸이 됐다.
        self.assertIn('function t(ko, en, ja, zh, es) {', self.html)
        i = self.html.index('function t(ko, en, ja, zh, es) {')
        body = self.html[i:i + 500]
        self.assertIn("if (LANG === 'tw') return zh || ZH[ko] || en || ko;", body)

    def test_meta_i18n_tw(self):
        # 네 언어 모두 공유 카드용 제목·설명을 따로 갖는다(번체 화면은 번체 문구).
        for code in ('ko', 'en', 'ja', 'tw'):
            self.assertIn("%s: { title: " % code, self.html)
        self.assertIn("tw: { title: 'ChartPing（차트핑）— 別再一直盯盤", self.html)


class ZhDictTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)
        self.zh = zh_dict(self.html)

    def test_dictionary_size(self):
        self.assertGreaterEqual(len(self.zh), 500, '번체 사전이 너무 적습니다: %d' % len(self.zh))

    def test_safety_footer_lines(self):
        # 하단 안심 푸터 — 리딩방·매매 유도·입금 요구 없음
        self.assertIn('🛡️ 리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 · 소스 공개', self.zh)
        self.assertIn('沒有帶單群組', self.zh['🛡️ 리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 · 소스 공개'])
        self.assertIn('🛡️ 리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 쓰는 개인용 차트', self.zh)
        self.assertIn('🛡️ 리딩방·유료방 초대, 매수/매도 유도, 입금·송금 요구는 하지 않습니다. 텔레그램 알림은 신청한 본인과 1:1로만 오가고, 회원가입·설치·결제 없이 쓸 수 있어요.', self.zh)

    def test_telegram_safe_badge(self):
        key = '개인용 1:1 가격 알림봇 — 리딩방·채팅방 초대, 매수/매도 유도, 입금 요구 일절 없음'
        self.assertIn(key, self.zh)
        self.assertIn('機器人', self.zh[key])

    def test_new_ui_words(self):
        # 지표 빠른 조작 바·범례 접기·패널 분할선
        for ko, word in (('숨기기', '隱藏'), ('더보기', '更多'), ('지표 범례 접기/펼치기', '圖例'),
                         ('패널 높이 조절', '面板高度'), ('대만·홍콩', '台股')):
            self.assertIn(ko, self.zh, '번체 사전에 빠진 문구: %s' % ko)
            self.assertIn(word, self.zh[ko])

    def test_chart_words(self):
        for ko in ('추세선', '수평선', '피보나치', '지지', '저항', '알림', '텔레그램 실시간 알림'):
            self.assertIn(ko, self.zh, '번체 사전에 빠진 문구: %s' % ko)

    def test_no_hangul_leak_in_values(self):
        # 번체 화면 값에 한글이 섞이면 읽을 수 없다(브랜드·심볼 예외).
        allowed = set('김프')
        bad = []
        for k, v in self.zh.items():
            for ch in v:
                if '\uac00' <= ch <= '\ud7a3' and ch not in allowed:
                    bad.append((k, v))
                    break
        self.assertEqual(bad[:5], [], '번체 값에 한글이 남았습니다: %s' % bad[:5])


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


def strip_comments(js):
    """줄·불록 주석 제거(문자열 안은 건드리지 않는다)."""
    out = []
    i = 0
    n = len(js)
    while i < n:
        c = js[i]
        if c in '\'"`':
            q = c
            out.append(c)
            i += 1
            while i < n:
                out.append(js[i])
                if js[i] == '\\':
                    if i + 1 < n:
                        out.append(js[i + 1])
                    i += 2
                    continue
                if js[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if c == '/' and i + 1 < n and js[i + 1] == '/':
            j = js.find('\n', i)
            i = n if j < 0 else j
            continue
        if c == '/' and i + 1 < n and js[i + 1] == '*':
            j = js.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def t_first_arg_ranges(js):
    """t(...) 의 1번째 인자 구간 [(start, end)] — 이 안의 한글은 번역을 거친다."""
    out = []
    for m in re.finditer(r'\bt\(', js):
        i = m.end()
        depth = 1
        while i < len(js) and depth:
            c = js[i]
            if c in '\'"`':
                q = c
                i += 1
                while i < len(js):
                    if js[i] == '\\':
                        i += 2
                        continue
                    if js[i] == q:
                        break
                    i += 1
            elif c in '([{':
                depth += 1
            elif c in ')]}':
                depth -= 1
                if depth == 0:
                    out.append((m.end(), i))
                    break
            elif c == ',' and depth == 1:
                out.append((m.end(), i))
                break
            i += 1
    return out


def tool_defs(html):
    """TOOL_DEF 의 한 줄씩을 {키: {n,e,j,z,...}} 로 읽는다."""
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
    out = []
    for r in rows:
        out.append(re.findall(r"'((?:[^'\\]|\\.)*)'", r))
    return out


class DrawToolboxTwTest(unittest.TestCase):
    """그리기 도구함(28종 이름·9개 그룹)이 네 언어로 모두 나오는지 — 2026-12-16 사용자 제보 재발 방지."""

    def setUp(self):
        self.html = read(INDEX)
        self.tools = tool_defs(self.html)
        self.groups = tool_groups(self.html)

    def test_tool_count(self):
        self.assertGreaterEqual(len(self.tools), 28, '도구 정의가 28종보다 적습니다: %d' % len(self.tools))

    def test_every_tool_has_tw_name(self):
        missing = [k for k, f in self.tools.items() if not f.get('z')]
        self.assertEqual(missing, [], '번체 이름이 빠진 도구: %s' % missing)
        for k, f in self.tools.items():
            self.assertFalse(HANGUL.search(f['z']), '%s 의 번체 이름에 한글: %s' % (k, f['z']))
            self.assertTrue(f.get('e'), '%s 에 영어 이름이 없습니다' % k)
            self.assertTrue(f.get('j'), '%s 에 일본어 이름이 없습니다' % k)
            self.assertFalse(HANGUL.search(f.get('e') or ''), '%s 의 영어 이름에 한글' % k)
            self.assertFalse(HANGUL.search(f.get('j') or ''), '%s 의 일본어 이름에 한글' % k)

    def test_tool_names_are_unique_per_group(self):
        # 그룹 안에서 번체 이름이 겹치면 어느 도구인지 알 수 없다.
        for g in self.groups:
            names = [self.tools[k]['z'] for k in self.tools if self.tools[k].get('g') == g[0]]
            self.assertEqual(len(names), len(set(names)), '그룹 %s 의 번체 이름이 겹칩니다: %s' % (g[0], names))

    def test_groups_have_five_fields(self):
        # [키, 한국어, 영어, 일본어, 번체] + 2026-12-17 스페인어(g[5]) — 5~6칸.
        for g in self.groups:
            self.assertIn(len(g), (5, 6), '그룹 줄 칸 수가 이상합니다: %s' % g)
            self.assertFalse(HANGUL.search(g[4]), '그룹 번체 이름에 한글: %s' % g[4])
            self.assertFalse(HANGUL.search(g[2]), '그룹 영어 이름에 한글: %s' % g[2])
            if len(g) == 6:
                self.assertTrue(g[5])
                self.assertFalse(HANGUL.search(g[5]), '그룹 스페인어 이름에 한글: %s' % g[5])

    def test_toolname_switches_for_tw(self):
        body = js_func_body(self.html, 'toolName')
        self.assertIn("if (isTw()) return d.z", body)
        self.assertIn('ZH[d.n]', body)

    def test_build_tools_uses_group_name(self):
        body = js_func_body(self.html, 'buildTools')
        self.assertIn('toolGroupName(g)', body)
        body2 = js_func_body(self.html, 'toolGroupName')
        self.assertIn("if (isTw()) return g[4]", body2)

    def test_toast_translates_for_tw(self):
        # toast()/showErr() 로만 나가는 안내문(사전 key)도 번체로 바뀌어야 한다.
        self.assertIn('if (isTw()) msg = ZH[msg] || EN_TOAST[msg] || msg;', self.html)

    def test_render_functions_do_not_hardcode_korean(self):
        """화면을 그리는 함수 안의 한글은 t() 1번째 인자이거나 ZH 사전 key 이어야 한다."""
        zh = zh_dict(self.html)
        funcs = ['buildTools', 'updateHint', 'updateSelBar', 'drawLabel', 'renderDrawList',
                 'renderPulse', 'flowWhy', 'alWhere', 'renderFx']
        bad = []
        for name in funcs:
            body = strip_comments(js_func_body(self.html, name))
            ranges = t_first_arg_ranges(body)
            for m in re.finditer(r"'((?:[^'\\]|\\.)*)'", body):
                s = m.group(1)
                if not HANGUL.search(s) or s in zh:
                    continue
                if any(a <= m.start() and m.end() <= b for a, b in ranges):
                    continue
                bad.append((name, s[:40]))
        self.assertEqual(bad[:8], [], '번체로 바뀌지 않는 하드코딩 한글: %s' % bad[:8])

    def test_all_t_calls_cover_tw(self):
        """t('한글', ...) 은 4번째 인자를 주거나 ZH 사전에 key 가 있어야 한다."""
        zh = zh_dict(self.html)
        missing = []
        for m in re.finditer(r"\bt\(\s*'((?:[^'\\]|\\.)*)'", self.html):
            key = m.group(1)
            if not HANGUL.search(key) or key in zh:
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
            if args < 4:
                line = self.html.count('\n', 0, m.start()) + 1
                missing.append((line, key[:40]))
        self.assertEqual(missing[:8], [], '번체가 빠진 t() 호출: %s' % missing[:8])


class TwStockTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_frontend_kinds(self):
        self.assertIn("if (/\\.TW$|\\.TWO$/.test(m)) return 'tw';", self.html)
        self.assertIn("if (/\\.HK$/.test(m)) return 'hk';", self.html)
        self.assertIn("if (m === '^TWII') return 'tw';", self.html)
        self.assertIn("if (m === '^HSI') return 'hk';", self.html)

    def test_frontend_currency(self):
        self.assertIn("if (k === 'tw') return 'NT$' + fmtPrice(v, m);", self.html)
        self.assertIn("if (k === 'hk') return 'HK$' + fmtPrice(v, m);", self.html)

    def test_frontend_tab(self):
        self.assertIn('data-tab="tw"', self.html)
        # 대만·홍콩은 한 탭에서 함께 본다
        self.assertIn("if (tab === 'tw') return kindGroup(m) === 'tw' || kindGroup(m) === 'hk';", self.html)

    def test_frontend_name_uses_z(self):
        self.assertIn('if (isTw()) return r.z || r.e || r.k || r.m || \'\';', self.html)

    def test_server_kind_and_unit(self):
        self.assertEqual(A.kind_of('2330.TW'), 'tw')
        self.assertEqual(A.kind_of('0050.TW'), 'tw')
        self.assertEqual(A.kind_of('^TWII'), 'tw')
        self.assertEqual(A.kind_of('TWD=X'), 'tw')
        self.assertEqual(A.kind_of('0700.HK'), 'hk')
        self.assertEqual(A.kind_of('^HSI'), 'hk')
        self.assertEqual(A.kind_of('HKD=X'), 'hk')
        self.assertEqual(A.kind_of('7203.T'), 'jp')   # 기존 일본 주식은 그대로
        self.assertEqual(A.unit_of('2330.TW', 'tw'), '元')
        self.assertEqual(A.unit_of('0700.HK', 'tw'), '港元')
        self.assertEqual(A.unit_of('2330.TW'), '대만달러')

    def test_server_price_format(self):
        self.assertEqual(A._fmt_price(2000, '2330.TW'), '2,000.00')
        self.assertEqual(A._fmt_price(345.4, '0700.HK'), '345.40')
        self.assertEqual(A._fmt_price(7203, '7203.T'), '7,203')

    def test_server_stock_rows(self):
        rows = {r['m']: r for r in A.STOCKS}
        self.assertIn('2330.TW', rows)
        self.assertEqual(rows['2330.TW']['kind'], 'tw')
        self.assertEqual(rows['2330.TW']['z'], '台積電')
        self.assertEqual(rows['2317.TW']['z'], '鴻海')
        self.assertEqual(rows['0700.HK']['z'], '騰訊控股')
        self.assertEqual(rows['^TWII']['kind'], 'tw')
        # 화면(tab)이 세는 수
        self.assertGreaterEqual(A.STOCKS and len(A._TW_STOCKS), 8)
        self.assertGreaterEqual(len(A._HK_STOCKS), 4)


class TwAiTest(unittest.TestCase):
    def test_lang_of(self):
        for v in ('tw', 'zh', 'zh-TW', 'zh-HK', 'zh-Hant', 'zh-MO'):
            self.assertEqual(A._lang_of(v), 'tw', v)
        self.assertEqual(A._lang_of('ja'), 'ja')
        self.assertEqual(A._lang_of('en'), 'en')
        self.assertEqual(A._lang_of('ko'), 'ko')

    def test_system_prompt(self):
        self.assertIn('繁體中文', A.GEMINI_SYSTEM_TW)
        self.assertIn('台股', A.GEMINI_SYSTEM_TW)

    def test_notices(self):
        for key in ('bad_key', 'quota', 'blocked', 'timeout', 'network', 'bad_request', 'empty',
                    'no_model', 'unavailable'):
            self.assertIn(key, A.GEMINI_NOTICES_TW)
        self.assertIn('tw', A.AI_RATE_NOTICES)

    def test_draw_words(self):
        for w in ('支撐', '壓力', '趨勢線', '進場', '停損', '做多', '做空'):
            self.assertTrue(any(w in x for x in
                                (A.DRAW_LEVEL_WORDS + A.DRAW_RR_WORDS + A.DRAW_ACT_WORDS)),
                            '작도 단어에 빠짐: %s' % w)

    def test_draw_intent_tw(self):
        self.assertEqual(A._draw_intent('幫我畫支撐壓力', {}), 'levels')
        self.assertEqual(A._draw_intent('畫一下進場和停損', {}), 'rr')
        self.assertEqual(A._draw_intent('艾略特波浪怎麼看', {}), 'elliott')

    def test_builtin_answer_tw(self):
        ctx = {
            'brief': {'market': '2330.TW', 'price': 2000.0,
                      'verdict': {'label': '강세', 'bull': 5, 'bear': 2},
                      'levels': {'supports': [{'p': 1950.0, 'd': -2.5}],
                                 'resistances': [{'p': 2060.0, 'd': 3.0}]},
                      'momentum': {'rsi': 58.4}},
            'quote': {'r': 0.0123},
        }
        out = A._builtin_answer_tw('現在怎麼樣', ctx, '2330.TW', '15m', None)
        self.assertIn('台積電', out)
        self.assertIn('支撐', out)
        self.assertIn('壓力', out)
        self.assertNotIn('지지', out)

    def test_alert_message_tw(self):
        alert = {'market': '2330.TW', 'tf': '15m', 'kind': 'hline', 'lang': 'tw'}
        msg = A._alert_message(alert, 2000.0, 1950.0, False, 'tw')
        self.assertIn('🔔', msg)
        self.assertIn('現在', msg)
        self.assertIn('水平線', msg)
        self.assertNotIn('도달', msg)
        cond = {'market': '2330.TW', 'tf': '15m', 'kind': 'rsi', 'lang': 'tw'}
        cmsg = A._alert_cond_message(cond, 71.2, 'tw')
        self.assertIn('RSI', cmsg)
        self.assertIn('基準', cmsg)
        self.assertNotIn('기준', cmsg)

    def test_alert_ago_tw(self):
        import time
        self.assertEqual(A._alert_ago(time.time() - 90, 'tw'), '1 分鐘前')
        self.assertEqual(A._alert_ago(time.time() - 5, 'tw'), '剛剛')

    def test_brief_tw(self):
        d = {
            'market': '2330.TW', 'price': 2000.0, 'base': '2330.TW',
            'verdict': {'label': '강세', 'tone': 'bull', 'bull': 5, 'bear': 2, 'text': '한국어 문장'},
            'trend': {'align': '정배열', 'ema20': 1950.0, 'ema200': 1800.0, 'text': '한국어'},
            'momentum': {'rsi': 58.4, 'rsiState': '상승 우위', 'macd': 'gold', 'bbPct': 72, 'text': '한국어'},
            'levels': {'supports': [{'p': 1950.0}], 'resistances': [{'p': 2060.0}], 'text': '한국어'},
            'volume': {'x': 1.4, 'text': '한국어'},
        }
        out = A._brief_tw(dict(d))
        self.assertEqual(out['verdict']['label'], '偏多')
        blob = ' '.join(str(x) for x in (out['verdict']['text'], out['trend']['text'],
                                         out['momentum']['text'], out['levels']['text'],
                                         out['volume']['text']))
        self.assertIn('偏多', out['verdict']['text'])
        self.assertIn('支撐', blob)
        self.assertIn('壓力', blob)
        for ch in blob:
            self.assertFalse('\uac00' <= ch <= '\ud7a3', '번체 브리프에 한글: %s' % blob)
        self.assertEqual(out['momentum']['rsiState'], '偏多')

    def test_elliott_labels_tw(self):
        self.assertEqual(A._elliott_words('tw', 'main'), '主要情境')
        self.assertEqual(A._elliott_words('tw', 'impulse'), '衝擊 5 波')
        self.assertEqual(A._elliott_tag('tw', 'alt', 'corrective'), '替代 ABC')
        for key in ('impulse', 'corrective', 'up', 'down', 'main', 'alt'):
            self.assertNotIn('\uac00', A._elliott_words('tw', key))

    def test_pulse_word_tw(self):
        temp = A._pulse_temp({'v': 12}, {'r': 0.01}, None, [])
        self.assertIn('word_tw', temp)
        self.assertEqual(temp['word_tw'], '恐懼')
        for ko, tw in (('Extreme Fear', '極度恐懼'), ('Fear', '恐懼'), ('Neutral', '中立'),
                       ('Greed', '貪婪'), ('Extreme Greed', '極度貪婪')):
            self.assertEqual(A.FNG_TW[ko], tw)


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
