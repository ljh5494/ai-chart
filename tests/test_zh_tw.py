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
        block = self.html[i:i + 900]
        self.assertIn("nav.indexOf('zh') === 0", block)
        self.assertIn("return 'tw'", block)
        # 저장값이 예전 'zh' 로 남아 있어도 tw 로 읽는다.
        self.assertIn("v === 'zh'", block)

    def test_t_has_fourth_argument(self):
        self.assertIn('function t(ko, en, ja, zh) {', self.html)
        i = self.html.index('function t(ko, en, ja, zh) {')
        body = self.html[i:i + 400]
        self.assertIn("if (LANG === 'tw') return zh || ZH[ko] || en || ko;", body)

    def test_meta_i18n_tw(self):
        self.assertIn('tw: { title: \'走勢圖 · AI 分析\'', self.html)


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


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
