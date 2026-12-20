"""🌊 더보기 › 엘리어트 파동 ①② 수정 회귀 테스트 (2026-12-20 사용자 제보).

제보: "여기 엘리어트 파동 눌러도 아무것도 안나오고 도구함이 나와"
원인: #moreElliott 핸들러가 아무 분석 없이 드로잉 도구함(#sheet-tools)만 열었다.
수정: 누르자마자 /api/elliott 자동 분석(주/대체 시나리오)을 돌려 차트에 그린다.
      모바일에선 파동을 그린 뒤 AI 시트를 내려 차트를 바로 보여 주고,
      AI 답변의 '✏️ 직접 작도하기' 와 도구함의 '✨ 자동 분석' 타일로 수동 작도를 오갈 수 있다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
APP = os.path.join(HERE, '..', 'app.py')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def js_func_body(html, name):
    """function name(...) { ... } 본문을 괄호 짝으로 잘라 온다(문자열 안의 괄호는 건너뛴다)."""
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


def block_after(html, needle, length=800):
    i = html.index(needle)
    return html[i:i + length]


class MoreElliottFixTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_more_elliott_no_longer_opens_the_tools_sheet(self):
        blk = block_after(self.html, "if (el.moreElliott) el.moreElliott.addEventListener('click'", 700)
        self.assertIn('runElliottAuto()', blk)
        self.assertNotIn("openSheet('sheet-tools')", blk)
        self.assertNotIn("scrollIntoView", blk)

    def test_run_elliott_auto_uses_fast_endpoint_and_draws(self):
        body = js_func_body(self.html, 'runElliottAuto')
        self.assertIn("'api/elliott?market='", body)
        self.assertIn("'&tf='", body)
        self.assertIn("'&lang='", body)
        self.assertIn(', 15000)', body)          # api() 시간 제한 — 회선이 멎어도 분석 중에 갇히지 않는다
        self.assertIn('applyAiActions(j.actions)', body)
        self.assertIn('openAi();', body)
        self.assertIn('closeSheets();', body)       # 모바일은 그린 뒤 시트를 내려 차트를 보여 준다
        self.assertIn('opts.keepOpen', body)
        self.assertIn("data-wide", body)
        self.assertIn('manual: 1', body)

    def test_rich_manual_drawing_is_one_tap_away(self):
        # AI 답변의 '직접 작도하기' 버튼 → startManualElliott → 파동 도구 바로 켜기
        chat = js_func_body(self.html, 'chatBubble')
        self.assertIn('data-elliott-manual="1"', chat)
        self.assertIn('startManualElliott', block_after(self.html, "el.aiBody.addEventListener('click'", 600))
        sm = js_func_body(self.html, 'startManualElliott')
        self.assertIn("setTool('elliott5')", sm)
        # 도구함의 파동 그룹 맨 앞에 '✨ 자동 분석' 타일
        bt = js_func_body(self.html, 'buildTools')
        self.assertIn("g[0] === 'elliott'", bt)
        self.assertIn('data-act="elliottAuto"', bt)
        tb = block_after(self.html, 'if (el.toolsBody) el.toolsBody.addEventListener', 1400)
        self.assertIn("act === 'elliottAuto'", tb)
        self.assertIn('runElliottAuto()', tb)

    def test_ai_chat_chip_uses_the_same_fast_path(self):
        chips = block_after(self.html, 'el.aiChips.addEventListener', 500)
        self.assertIn("if (askDraw(b) === 'elliott') { runElliottAuto({ keepOpen: true }); return; }", chips)

    def test_five_languages_cover_the_elliott_entry(self):
        i = self.html.index('data-draw="elliott"')
        i = self.html.rindex('<button', 0, i)
        chip = self.html[i:self.html.index('</button>', i)]
        for attr in ('data-q', 'data-q-ja', 'data-q-en', 'data-q-tw', 'data-q-es'):
            self.assertIn(attr + '=', chip, attr)
        # 일본어 화면에서 엘리어트 이름표가 영어로 떨어지지 않는다
        ja = self.html[self.html.index('var JA = {'):self.html.index('var ZH = {')]
        for key, val in (('엘리어트 파동 ①②', 'エリオット波動 ①②'),
                         ('🌊 엘리어트 파동', '🌊 エリオット波動'),
                         ('엘리어트 파동 주/대체 시나리오 비교', 'エリオット波動 メイン/代替シナリオ比較')):
            self.assertIn("'%s': '%s'" % (key, val), ja)
        # 서버 문구·클라이언트 문구 모두 5개 언어가 들어 있다
        for name in ('runElliottAuto', 'elliottAskText', 'startManualElliott'):
            body = js_func_body(self.html, name)
            for m in re.finditer(r"\bt\(\s*'((?:[^'\\]|\\.)*)'", body):
                # 괄호 깊이 1의 쉼표를 세는 기존 언어 테스트와 같은 셈
                depth, i, args = 1, m.start() + 2, 1
                while i < len(body) and depth:
                    c = body[i]
                    if c == '(':
                        depth += 1
                    elif c == ')':
                        depth -= 1
                    elif c == ',' and depth == 1:
                        args += 1
                    i += 1
                self.assertGreaterEqual(args, 5, (name, m.group(1)))
        # 번체·스페인어 화면 문구는 서버가 따로 만든다
        app_src = read(APP)
        para = app_src[app_src.index('def _elliott_scenario_para'):app_src.index('def elliott_answer')]
        self.assertIn('if lang == "tw":', para)
        self.assertIn('參考情境', para)


if __name__ == '__main__':
    unittest.main()
