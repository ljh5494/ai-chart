"""광고·제휴 문의 창(프론트) 테스트 — HTML·JS 글자를 직접 확인한다.

    python3 -m unittest discover -s tests -v
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "index.html")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


class InquiryUiTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def body(self, el_id):
        """id 를 가진 요소의 바깥 HTML 덩어리(대충 다음 닫는 태그까지)를 잘라 온다."""
        i = self.html.index('id="%s"' % el_id)
        return self.html[max(0, i - 400):i + 2600]

    def test_modal_has_contact_message_and_send(self):
        b = self.body("modal-inquiry")
        for el in ("inqContact", "inqMsg", "inqSend", "inqCats", "inqErr", "inqHp", "inqDoneBody"):
            self.assertIn('id="%s"' % el, b, el)
        self.assertIn('maxlength="120"', b)
        self.assertIn('maxlength="1000"', b)

    def test_categories_are_the_three_kinds(self):
        b = self.body("inqCats")
        for cat in ("ad", "bug", "etc"):
            self.assertIn('data-cat="%s"' % cat, b)

    def test_ad_slot_opens_the_inquiry_directly(self):
        self.assertIn("openInquiry('ad')", self.html)
        i = self.html.index("if (el.symAdOpen) el.symAdOpen.addEventListener")
        self.assertIn("openInquiry('ad')", self.html[i:i + 240])
        # '☕ 만든 사람' 버튼은 그대로 운영자 안내를 연다.
        i = self.html.index("if (el.symAdGo) el.symAdGo.addEventListener")
        self.assertIn("openAbout", self.html[i:i + 120])

    def test_about_modal_has_inquiry_button(self):
        self.assertIn('id="aboutInq"', self.html)
        self.assertIn("if (el.aboutInq) el.aboutInq.addEventListener", self.html)

    def test_sends_to_the_inquiry_endpoint(self):
        i = self.html.index("function inqSubmit()")
        body = self.html[i:i + 3000]
        self.assertIn("fetch('/api/inquiry'", body)
        self.assertIn("method: 'POST'", body)
        self.assertIn("hp:", body)             # 허니팟 값도 함께 보낸다
        self.assertIn("lang: LANG", body)      # 화면 언어를 함께 남긴다

    def test_no_personal_contact_is_printed_on_the_page(self):
        # 방문자는 연락처를 '적는' 것이지 운영자 계정을 보는 게 아니다.
        for bad in ("@Aichart_ljh_bot", "ljh5494@gmail.com", "ljh5494@naver.com"):
            self.assertNotIn(bad, self.html)

    def test_four_languages_cover_the_inquiry_window(self):
        b = self.body("modal-inquiry")
        # 영어·일본어는 붙은 글자(data-en/data-ja), 번체는 ZH 사전이 맡는다.
        self.assertGreaterEqual(b.count("data-en="), 8)
        self.assertGreaterEqual(b.count("data-ja="), 8)
        for key in ("📩 광고·제휴·문의", "광고·제휴", "버그·오류", "기타", "연락처",
                    "문의 내용", "📩 문의 보내기", "✅ 문의를 보냈어요."):
            self.assertIn("'%s':" % key, self.html, key)

    def test_error_messages_have_all_four_languages(self):
        i = self.html.index("function inqSubmit()")
        body = self.html[i:i + 4000]
        for ko in ("연락처를 적어 주세요", "문의 내용을 5자 이상", "보내지 못했어요", "방금 보냈어요"):
            self.assertIn(ko, body)

    def test_success_hides_the_form(self):
        i = self.html.index("function inqDone()")
        body = self.html[i:i + 400]
        self.assertIn("inqFormBody", body)
        self.assertIn("hidden = true", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
