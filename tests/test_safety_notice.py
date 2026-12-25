"""안심 안내 문구 검증 — '리딩방·매매 유도·입금 요구 없음'이 KR·EN·JA 세 언어로
텔레그램 카드(연결 버튼보다 위), 하단 푸터, AI 패널, 운영자 안내 모달에 들어 있는지 본다.

문구가 한 언어에서만 지워지거나, 카드에서 연결 버튼 아래로 밀리면 실패한다.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')

# 세 언어로 반드시 남아 있어야 하는 문구 조각(한 곳이라도 사라지면 실패).
TG_KO = '개인용 1:1 가격 알림봇 — 리딩방·채팅방 초대, 매수/매도 유도, 입금 요구 일절 없음'
TG_EN = 'Personal 1:1 alert bot — No signal groups, no chat rooms, no trade calls, never asks for funds'
TG_JA = '個人用1対1通知ボット — 勧誘グループ・売買指示・入金要求は一切ありません'

FOOT_KO = '리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 · 소스 공개'
FOOT_EN = 'No signal groups, no trade calls, no deposits · no sign-up, no install · source public'
FOOT_JA = '勧誘・売買指示・入金要求なし · 登録・インストール不要 · ソース公開'

AI_KO = '리딩방·매매 유도·입금 요구 없음 · 회원가입·설치 없이 쓰는 개인용 차트'
AI_EN = 'No signal groups, no trade calls, no deposits · a personal chart with no sign-up or install'
AI_JA = '勧誘グループ・売買指示・入金要求なし · 登録・インストール不要の個人用チャート'

AB_KO = '리딩방·유료방 초대, 매수/매도 유도, 입금·송금 요구는 하지 않습니다.'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class SafetyNoticeTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    # ── 텔레그램 카드 ────────────────────────────────
    def test_telegram_card_strings_exist_in_three_languages(self):
        for phrase in (TG_KO, TG_EN, TG_JA):
            self.assertIn(phrase, self.html)

    def test_every_telegram_card_puts_the_notice_above_the_connect_button(self):
        # 카드 만드는 곳은 두 군데: alTgCardHtml(조건 판·선 없음) 과 renderAlertSheet(선 판).
        self.assertEqual(self.html.count('function alSafeHtml()'), 1)
        self.assertIn("'</span></div>' + alSafeHtml() + inner", self.html)
        self.assertIn('html += alSafeHtml();', self.html)

        # 그 두 카드 안에서 안심 문구가 '텔레그램 봇 연결하기' 버튼보다 앞(위)에 온다.
        card_helper = self.html.split('function alTgCardHtml(title) {', 1)[1].split('\n  }', 1)[0]
        self.assertIn('alSafeHtml()', card_helper)
        self.assertNotIn('tg-code', card_helper)  # 버튼은 alTgStatusHtml 안 → 문구가 먼저

        line_tab = self.html.split("html += '<div class=\"al-card tg\">'", 1)[1][:900]
        self.assertLess(line_tab.find('alSafeHtml()'), line_tab.find('tg-code'))

    def test_condition_cards_share_the_same_notice(self):
        # 조건 판(김프·RSI·거래대금)은 alTgCardHtml 을 쓰므로 같은 문구가 그대로 붙는다.
        self.assertEqual(self.html.count('alTgCardHtml('), 3)  # 정의 1 + 호출 2

    # ── 하단 푸터 ────────────────────────────────────
    def test_bottom_footer_line_in_three_languages(self):
        foot = re.search(r'<div class="safefoot"[^>]*>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(foot, '하단 안심 푸터(.safefoot)가 없다')
        block = foot.group(0)
        self.assertIn(FOOT_KO, block)
        self.assertIn(FOOT_EN, block)
        self.assertIn(FOOT_JA, block)
        self.assertIn('data-en=', block)
        self.assertIn('data-ja=', block)

    def test_footer_sits_under_the_toolbar_and_keeps_the_home_bar_inset(self):
        # 푸터는 하단 툴바 바로 아래, #app 안에 있다(첫 화면에서 보인다).
        # 2026-12-25: 차트 바 바로 아래에 슬림 '분석 · 뉴스 · 내자산' 줄(#anStrip)이 들어가, 푸터와 안심 한 줄 사이에 놓인다.
        self.assertRegex(self.html, r'</footer>\n(?:  <!--[\s\S]*?-->\n)?  <nav class="anstrip" id="anStrip"[\s\S]*?</nav>\n  <div class="safefoot"')
        bar_css = self.html.split('.bar{', 1)[1].split('}', 1)[0]
        self.assertNotIn('safe-area', bar_css)  # 안전영역은 safefoot 이 맡는다
        foot_css = self.html.split('.safefoot{', 1)[1].split('}', 1)[0]
        self.assertIn('env(safe-area-inset-bottom)', foot_css)

    # ── AI 패널·운영자 안내 ──────────────────────────
    def test_ai_panel_note_in_three_languages(self):
        note = re.search(r'<div class="ai-safe" id="aiSafeNote"[^>]*>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(note, 'AI 패널 안심 한 줄(#aiSafeNote)이 없다')
        self.assertIn(AI_KO, note.group(1))
        self.assertIn(AI_EN, note.group(0))
        self.assertIn(AI_JA, note.group(0))

    def test_about_modal_explains_the_promise(self):
        self.assertIn('class="ab-safe"', self.html)
        about = self.html.split('class="ab-safe"', 1)[1].split('</p>', 1)[0]
        self.assertIn(AB_KO, about)
        self.assertIn('no signal groups', about.lower())
        self.assertIn('勧誘', about)

    # ── 화면에 실제로 그려지려면 언어 사전을 한 번 거쳐야 한다 ──
    def test_static_language_swap_covers_the_new_nodes(self):
        # data-en 이 붙은 노드는 applyLangStatic 이 화면 문구를 바꿔 준다.
        self.assertIn("document.querySelectorAll('[data-en]')", self.html)
        for m in re.finditer(r'<(div|p)\b[^>]*id="(safeFoot|aiSafeNote)"[^>]*>', self.html, re.S):
            self.assertIn('data-en=', m.group(0))
            self.assertIn('data-ja=', m.group(0))

    # ── 배포본 동기화 (web-chart 는 저장소 밖이라 있을 때만 확인) ──
    def test_deployed_copy_is_in_sync_when_present(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart/ 사본이 없는 환경')
        self.assertEqual(read(WEB_INDEX), self.html)


if __name__ == '__main__':
    unittest.main()
