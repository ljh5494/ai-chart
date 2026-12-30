"""🔔 알림 창 '원하는 가격 직접 입력' (2026-12-30).

이종혁 님 요청: "근데 알람에서 가격을 쓸수있게 해줘".

검사하는 것
  1) 알림 창(#sheet-alert) 맨 위 — 프리셋(▼3%·▲3%·▼5%·▲5%) 바로 아래에 목표 가격을 직접
     치는 칸(#alPriceIn)이 스크롤 없이 놓여 있다. inputmode="decimal", 현재가 placeholder,
     콤마·글자·두 번째 소수점은 바로 정리, 지금 가격 대비 % 힌트가 실시간으로 붙는다.
  2) '알림 등록'(data-act="price-add") — 텔레그램 미연결이면 그 가격을 선(AL.vline)으로
     보존한 채 봇 연결 버튼(.al-card.tg [data-act="tg-code"])으로 안내/스크롤하고,
     연결돼 있으면 그 가격에 수평선을 만들어 기존 alAdd() 로 /api/alerts 에 등록한다.
  3) 원터치 프리셋을 누르면 그 가격이 입력칸에도 채워진다(미세 조정 가능).
  4) 다섯 언어(KO/EN/JA/ZH-TW/ES) 문구, 리딩방·매매권유 표현 0건, 실명·비밀값 0건.
  5) quickjs 로 실제 JS 실행 — 정리·파싱·%힌트·미연결/연결 등록 흐름.

    python3 -m pytest tests/test_alert_price_input.py -q
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INDEX = os.path.join(REPO, 'index.html')
HTML = open(INDEX, encoding='utf-8').read()
HANGUL = re.compile('[\uac00-\ud7a3]')

try:
    import quickjs
except Exception:                                    # noqa: BLE001
    quickjs = None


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


def _css(html):
    return html.split('<style>', 1)[1].split('</style>', 1)[0]


QUICKJS_PRELUDE = r"""
var LANG = 'ko';
var S = { market: 'KRW-BTC', lastPx: 100000, candles: [] };
var AL = { priceIn: '', linked: false, vline: null, drawId: null, tab: 'line', dir: 'cross', err: '', busy: false };
var LOG = [];
function t(ko,en,ja,zh,es){ return LANG==='en'?en:(LANG==='ja'?ja:(LANG==='tw'?zh:(LANG==='es'?es:ko))); }
function fmtPrice(v,m){ return String(v); }
function esc(s){ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
function num(v){ return (v===null||v===undefined||isNaN(v))?null:Number(v); }
function toast(m){ LOG.push('toast:'+m); }
function renderAlertSheet(){ LOG.push('render'); }
function alAdd(){ LOG.push('alAdd'); }
function alertTgTrack(n,e){ LOG.push('track:'+n+':'+JSON.stringify(e)); }
function $(id){ return null; }
var el = { alBody: { querySelector: function(s){ LOG.push('qs:'+s); return { scrollIntoView: function(o){ LOG.push('scroll'); } }; } } };
"""

QUICKJS_FNS = ['alCleanPriceRaw', 'alParsePrice', 'alPlainNum', 'alPriceHintText',
               'alUpdatePriceHint', 'alPriceInputHtml', 'alScrollToConnect', 'alPriceAdd',
               'alCurPrice', 'alPriceQuickHtml']


def _ctx():
    ctx = quickjs.Context()
    ctx.eval(QUICKJS_PRELUDE + '\n'.join(_fn_body(HTML, n) for n in QUICKJS_FNS))
    return ctx


class PriceInputMarkupTest(unittest.TestCase):
    """1) 입력칸 위치·속성·라벨."""

    def setUp(self):
        self.quick = _fn_body(HTML, 'alPriceQuickHtml')
        self.input = _fn_body(HTML, 'alPriceInputHtml')

    def test_input_comes_right_below_presets_in_the_top_block(self):
        self.assertIn('al-qkp', self.quick)
        self.assertIn('alPriceInputHtml(base)', self.quick)
        self.assertGreater(self.quick.index('alPriceInputHtml(base)'), self.quick.index('al-qkp'))
        # 프리셋이 없는(현재가를 아직 모를 때) 경우에도 입력칸은 열린다
        self.assertNotIn("if (!base) return h;", self.quick)
        self.assertIn("var base = alCurPrice();", self.quick)
        # 알림 창의 맨 처음 블록은 그대로 가치 한 줄 + 프리셋 + 입력칸
        sheet = _fn_body(HTML, 'renderAlertSheet')
        self.assertGreaterEqual(sheet.count('alPriceQuickHtml() + alAllCoinHtml()'), 3)

    def test_input_attributes_decimal_placeholder_and_button(self):
        s = self.input
        self.assertIn('id="alPriceIn"', s)
        self.assertIn('type="text"', s)
        self.assertIn('inputmode="decimal"', s)
        self.assertIn('autocomplete="off"', s)
        self.assertIn('enterkeyhint="done"', s)
        self.assertIn('for="alPriceIn"', s)
        self.assertIn('id="alPriceHint"', s)
        self.assertIn('aria-live="polite"', s)
        self.assertIn('fmtPrice(base, S.market)', s)                 # 현재가를 placeholder 로
        self.assertIn('data-act="price-add"', s)
        self.assertIn('al-btn al-px-go', s)
        self.assertIn('value="\' + esc(raw) + \'"', s)               # 다시 그려도 입력값 유지

    def test_register_button_is_not_inside_the_preset_grid(self):
        # 원터치 프리셋 4개(.al-qkp button)와 등록 버튼이 섞이지 않는다
        ctx = _ctx()
        out = ctx.eval('alPriceQuickHtml()')
        qkp = out[out.index('class="al-qkp"'):out.index('class="al-px"')]
        self.assertEqual(qkp.count('data-act="qk:'), 4)
        self.assertNotIn('price-add', qkp)
        self.assertIn('data-act="price-add"', out)

    def test_labels_in_five_languages(self):
        for word in ('원하는 가격 직접 입력', 'Or type your own price', '希望価格を直接入力',
                     '直接輸入想要的價格', 'O escribe tu propio precio'):
            self.assertIn(word, self.input, word)
        for word in ('알림 등록', 'Set alert', '通知を設定', '設定通知', 'Crear alerta'):
            self.assertIn(word, self.input, word)
        hint = _fn_body(HTML, 'alPriceHintText')
        for word in ('지금 가격 대비 % 표시', 'Shows % vs now', '現在価格との差を表示',
                     '顯示與現價的差距', '% frente al precio actual'):
            self.assertIn(word, hint, word)

    def test_non_korean_labels_have_no_hangul(self):
        for s in ('Or type your own price', '希望価格を直接入力', '直接輸入想要的價格', 'O escribe tu propio precio',
                  'Set alert', '通知を設定', '設定通知', 'Crear alerta',
                  'Shows % vs now', '現在価格との差を表示', '顯示與現價的差距', '% frente al precio actual'):
            self.assertIsNone(HANGUL.search(s), s)

    def test_css_input_is_readable_and_tappable(self):
        css = _css(HTML)
        i = css.index('.al-px-row input{')
        blk = css[i:i + 320]
        self.assertIn('font-size:16px', blk)                        # iOS 확대 방지
        self.assertIn('border-radius:8px', blk)
        self.assertIn('.al-px-row .al-btn{', css)
        self.assertIn('flex:0 0 auto', css[css.index('.al-px-row .al-btn{'):][:120])
        self.assertIn('.al-px-h.up{', css)
        self.assertIn('.al-px-h.dn{', css)
        self.assertIn('html[data-theme="light"] .al-px-row input{background:#fff;}', css)


class PriceInputFlowTest(unittest.TestCase):
    """2) 등록 버튼·프리셋·연결 안내 흐름(코드 구조)."""

    def test_price_add_uses_existing_line_alert_flow(self):
        fn = _fn_body(HTML, 'alPriceAdd')
        self.assertIn("AL.vline = { type: 'hline', p: v, id: '' };", fn)
        self.assertIn('AL.drawId = null;', fn)
        self.assertIn('alAdd();', fn)
        self.assertIn("alertTgTrack('alert_price'", fn)
        act = _fn_body(HTML, 'alAct')
        self.assertIn("if (act === 'price-add') return alPriceAdd();", act)

    def test_unlinked_keeps_price_and_points_to_bot_connect(self):
        fn = _fn_body(HTML, 'alPriceAdd')
        self.assertIn('if (!AL.linked)', fn)
        self.assertIn('renderAlertSheet();', fn)
        self.assertIn('alScrollToConnect();', fn)
        sc = _fn_body(HTML, 'alScrollToConnect')
        self.assertIn('.al-card.tg [data-act="tg-code"]', sc)
        self.assertIn('scrollIntoView', sc)
        self.assertNotIn('alAdd();', sc)

    def test_preset_also_fills_the_input(self):
        fn = _fn_body(HTML, 'alQuickPct')
        self.assertIn('AL.priceIn = alPlainNum(lvl);', fn)

    def test_typing_cleans_and_updates_hint_live(self):
        bind = _fn_body(HTML, 'bindAlertSheet')
        self.assertIn("n.id === 'alPriceIn'", bind)
        self.assertIn('alCleanPriceRaw(n.value)', bind)
        self.assertIn('AL.priceIn = raw;', bind)
        self.assertIn('alUpdatePriceHint();', bind)
        self.assertIn("ev.key === 'Enter'", bind)
        self.assertIn('alPriceAdd();', bind)

    def test_opening_with_cursor_price_prefills_and_fresh_open_clears(self):
        fn = _fn_body(HTML, 'openAlertSheet')
        self.assertIn("AL.priceIn = AL.vline ? alPlainNum(atp) : '';", fn)

    def test_30s_refresh_does_not_redraw_while_typing(self):
        clk = _fn_body(HTML, 'alStartClock')
        self.assertIn('alLoadList(true)', clk)
        load = _fn_body(HTML, 'alLoadList')
        self.assertIn('soft', load)
        self.assertIn('INPUT|TEXTAREA', load)


@unittest.skipIf(quickjs is None, 'quickjs 가 없어 실행 검사를 건너뜁니다')
class PriceInputJsTest(unittest.TestCase):
    """3) quickjs 로 실제 JS 실행 — 정리·파싱·%힌트·등록 흐름."""

    def test_commas_and_junk_are_cleaned(self):
        ctx = _ctx()
        cases = {
            '95,000,000': '95000000',
            ' 123 456 ': '123456',
            '₩1,234.5': '1234.5',
            '1.2.3': '1.23',
            'abc': '',
            '12a3b4': '1234',
        }
        for raw, want in cases.items():
            self.assertEqual(ctx.eval('alCleanPriceRaw(%s)' % json.dumps(raw)), want, raw)

    def test_parse_rejects_zero_and_garbage_and_keeps_decimals(self):
        ctx = _ctx()
        self.assertIsNone(ctx.eval("alParsePrice('0')"))
        self.assertIsNone(ctx.eval("alParsePrice('.')"))
        self.assertIsNone(ctx.eval("alParsePrice('')"))
        self.assertEqual(ctx.eval("alParsePrice('0.00001234')"), 0.00001234)
        self.assertEqual(ctx.eval("alParsePrice('95,000,000')"), 95000000)

    def test_plain_num_never_uses_exponent(self):
        ctx = _ctx()
        self.assertEqual(ctx.eval('alPlainNum(1e-7)'), '0.0000001')
        self.assertEqual(ctx.eval('alPlainNum(0.00001234)'), '0.00001234')
        self.assertEqual(ctx.eval('alPlainNum(92350000)'), '92350000')
        self.assertEqual(ctx.eval('alPlainNum(0)'), '')

    def test_hint_percent_above_below_equal_and_empty(self):
        ctx = _ctx()
        up = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '103256'))"))
        dn = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '95000'))"))
        eq = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '100000'))"))
        empty = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, ''))"))
        zero = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '0'))"))
        self.assertEqual((up['cls'], up['txt']), ('up', '지금보다 3.26% 위 ▲'))
        self.assertEqual((dn['cls'], dn['txt']), ('dn', '지금보다 5% 아래 ▼'))
        self.assertEqual((eq['cls'], eq['txt']), ('', '지금 가격과 같아요'))
        self.assertEqual(empty['txt'], '지금 가격 대비 % 표시')
        self.assertEqual(zero['txt'], '0보다 큰 숫자를 넣어 주세요')

    def test_hint_translates_to_all_languages(self):
        ctx = _ctx()
        expect = {
            'en': ('3.26% above now ▲', '5% below now ▼'),
            'ja': ('現在より3.26%高い ▲', '現在より5%低い ▼'),
            'tw': ('比現價高 3.26% ▲', '比現價低 5% ▼'),
            'es': ('3.26% por encima ▲', '5% por debajo ▼'),
        }
        for lang, (up_txt, dn_txt) in expect.items():
            ctx.eval("LANG = %s;" % json.dumps(lang))
            up = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '103256'))"))
            dn = json.loads(ctx.eval("JSON.stringify(alPriceHintText(100000, '95000'))"))
            self.assertEqual(up['txt'], up_txt, lang)
            self.assertEqual(dn['txt'], dn_txt, lang)
            self.assertIsNone(HANGUL.search(up['txt']), lang)

    def test_input_html_shows_current_price_placeholder_and_typed_value(self):
        ctx = _ctx()
        ctx.eval("AL.priceIn = '95,000';")
        out = ctx.eval('alPriceInputHtml(100000)')
        self.assertIn('placeholder="100000"', out)
        self.assertIn('value="95000"', out)
        self.assertIn('지금보다 5% 아래 ▼', out)
        self.assertIn('class="al-px-h mono dn"', out)

    def test_linked_registers_at_the_typed_price(self):
        ctx = _ctx()
        ctx.eval("AL.linked = true; AL.priceIn = '95,000'; alPriceAdd();")
        al = json.loads(ctx.eval('JSON.stringify(AL)'))
        log = json.loads(ctx.eval('JSON.stringify(LOG)'))
        self.assertEqual(al['vline'], {'type': 'hline', 'p': 95000, 'id': ''})
        self.assertEqual(al['dir'], 'below')
        self.assertIsNone(al['drawId'])
        self.assertEqual(al['priceIn'], '95000')
        self.assertIn('alAdd', log)
        self.assertIn('track:alert_price:{"dir":"below","linked":"yes"}', log)
        self.assertNotIn('render', log)          # alAdd 안에서 목록을 새로 받는다

    def test_unlinked_preserves_price_and_scrolls_to_connect(self):
        ctx = _ctx()
        ctx.eval("AL.linked = false; AL.priceIn = '120,000'; alPriceAdd();")
        al = json.loads(ctx.eval('JSON.stringify(AL)'))
        log = json.loads(ctx.eval('JSON.stringify(LOG)'))
        self.assertEqual(al['vline'], {'type': 'hline', 'p': 120000, 'id': ''})
        self.assertEqual(al['dir'], 'above')
        self.assertEqual(al['priceIn'], '120000')
        self.assertNotIn('alAdd', log)
        self.assertIn('render', log)
        self.assertIn('qs:.al-card.tg [data-act="tg-code"]', log)
        self.assertIn('scroll', log)
        self.assertIn('track:alert_price:{"dir":"above","linked":"no"}', log)

    def test_same_as_current_uses_cross(self):
        ctx = _ctx()
        ctx.eval("AL.linked = true; AL.priceIn = '100000'; alPriceAdd();")
        al = json.loads(ctx.eval('JSON.stringify(AL)'))
        self.assertEqual(al['dir'], 'cross')

    def test_empty_or_invalid_price_does_not_register(self):
        ctx = _ctx()
        for raw in ('', '0', '.', 'abc'):
            ctx.eval('LOG = []; AL.vline = null; AL.priceIn = %s; alPriceAdd();' % json.dumps(raw))
            log = json.loads(ctx.eval('JSON.stringify(LOG)'))
            self.assertNotIn('alAdd', log, raw)
            self.assertEqual(len([x for x in log if x.startswith('toast:')]), 1, raw)
            self.assertIsNone(ctx.eval('AL.vline'), raw)

    def test_typed_price_set_without_known_current_price_still_works(self):
        ctx = _ctx()
        ctx.eval("S.lastPx = null; S.candles = []; AL.linked = true; AL.priceIn = '12.5'; alPriceAdd();")
        al = json.loads(ctx.eval('JSON.stringify(AL)'))
        self.assertEqual(al['vline']['p'], 12.5)
        self.assertEqual(al['dir'], 'cross')


class PriceInputSafetyTest(unittest.TestCase):
    """4) 안전 문구·비밀값."""

    def test_no_trade_call_or_signal_room_words(self):
        for name in ('alPriceQuickHtml', 'alPriceInputHtml', 'alPriceHintText', 'alPriceAdd', 'alScrollToConnect'):
            body = _fn_body(HTML, name)
            for bad in ('매수하세요', '매도하세요', '매수 추천', '매도 추천', '리딩방', '수익 보장', '원금 보장'):
                self.assertNotIn(bad, body, (name, bad))

    def test_no_leaked_name_or_secret_in_new_blocks(self):
        for name in ('alPriceQuickHtml', 'alPriceInputHtml', 'alPriceHintText', 'alPriceAdd'):
            body = _fn_body(HTML, name)
            for bad in ('이종혁', 'TELEGRAM_BOT_TOKEN', 'ADMIN_TG_CHAT_ID', 'api.telegram.org/bot'):
                self.assertNotIn(bad, body, (name, bad))

    def test_games_whatif_and_exclusions_untouched(self):
        for keep in ('id="sheet-battle"', 'data-btmode="mil"', 'id="mvStart"', 'href="/whatif"'):
            self.assertIn(keep, HTML, keep)
        self.assertIn("if (window.CC_NOTRACK) return;", _fn_body(HTML, 'alertTgTrack'))


if __name__ == '__main__':
    unittest.main()
