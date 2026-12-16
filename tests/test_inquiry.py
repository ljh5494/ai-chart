"""광고·제휴 문의 접수(/api/inquiry) 테스트 — 표준 라이브러리 unittest 만 쓴다.

    python3 -m unittest discover -s tests -v

네트워크는 부르지 않는다. 텔레그램 발송(_tg_send)은 테스트 안에서 갈아 끼운다.
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

_TMP = tempfile.mkdtemp(prefix="inquiry-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ.pop("ADMIN_TG_CHAT_ID", None)
os.environ["PUBLIC_URL"] = "https://example.test"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")

ADMIN = "8090212927"


class InquiryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="inquiry-case-")
        self.orig_data = A.DATA_DIR
        A.DATA_DIR = self.tmp
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.ADMIN_TG_CHAT_ID = ADMIN
        os.environ["ADMIN_TG_CHAT_ID"] = ADMIN
        self.orig_gap = A.INQUIRY_MIN_GAP
        self.orig_day = A.INQUIRY_DAY_MAX
        self.orig_max = A.INQUIRY_FILE_MAX
        A.INQUIRY_MIN_GAP = 60
        A.INQUIRY_DAY_MAX = 20
        self.sent = []
        self.orig_send = A._tg_send
        A._tg_send = lambda chat, text: self.sent.append((chat, text))
        self.c = A.app.test_client()

    def tearDown(self):
        A.DATA_DIR = self.orig_data
        A.ADMIN_TG_CHAT_ID = ""
        os.environ.pop("ADMIN_TG_CHAT_ID", None)
        A.INQUIRY_MIN_GAP = self.orig_gap
        A.INQUIRY_DAY_MAX = self.orig_day
        A.INQUIRY_FILE_MAX = self.orig_max
        A._tg_send = self.orig_send
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── 도우미 ─────────────────────────────────────────────
    def post(self, **kw):
        body = {"contact": "someone@example.com", "message": "배너 광고 단가와 기간을 알려 주세요.",
                "cat": "ad", "lang": "ko"}
        body.update(kw)
        return self.c.post("/api/inquiry", json=body)

    def stored(self):
        path = os.path.join(self.tmp, A.INQUIRY_FILE)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fp:
            return [json.loads(ln) for ln in fp.read().splitlines() if ln.strip()]

    # ── 정상 접수 ──────────────────────────────────────────
    def test_inquiry_is_sent_to_admin_telegram_and_stored(self):
        r = self.post()
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["delivered"])
        self.assertEqual(len(self.sent), 1)
        chat, text = self.sent[0]
        self.assertEqual(chat, ADMIN)
        self.assertIn("광고·제휴", text)
        self.assertIn("someone@example.com", text)
        self.assertIn("배너 광고 단가와 기간", text)
        rows = self.stored()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cat"], "ad")
        self.assertEqual(rows[0]["contact"], "someone@example.com")
        self.assertTrue(rows[0]["delivered"])
        self.assertTrue(rows[0]["id"].startswith("iq_"))
        # 방문자 IP 는 그대로 남기지 않는다(해시만).
        self.assertNotIn("127.0.0.1", json.dumps(rows[0], ensure_ascii=False))

    def test_response_and_store_never_carry_bot_token_or_chat_id(self):
        r = self.post()
        payload = json.dumps(r.get_json(), ensure_ascii=False)
        self.assertNotIn("123:abc", payload)
        self.assertNotIn(ADMIN, payload)
        self.assertNotIn("123:abc", json.dumps(self.stored(), ensure_ascii=False))

    def test_message_keeps_newlines_and_drops_control_chars(self):
        r = self.post(message="첫 줄\x00입니다\n둘째 줄\n\n\n\n넷째 줄")
        self.assertEqual(r.status_code, 200)
        msg = self.stored()[0]["message"]
        self.assertIn("\n", msg)
        self.assertNotIn("\x00", msg)
        self.assertNotIn("\n\n\n", msg)

    def test_long_message_and_contact_are_capped(self):
        r = self.post(contact="a" * 300, message="가" * 4000)
        self.assertEqual(r.status_code, 200)
        row = self.stored()[0]
        self.assertEqual(len(row["contact"]), A.INQUIRY_CONTACT_MAX)
        self.assertEqual(len(row["message"]), A.INQUIRY_MSG_MAX)

    # ── 텔레그램이 없거나 실패해도 문의는 남는다 ───────────────
    def test_without_admin_id_it_still_stores_and_answers_ok(self):
        A.ADMIN_TG_CHAT_ID = ""
        os.environ.pop("ADMIN_TG_CHAT_ID", None)
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        self.assertFalse(r.get_json()["delivered"])
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.stored()), 1)

    def test_telegram_failure_keeps_the_inquiry(self):
        def boom(chat, text):
            raise RuntimeError("telegram http 502")
        A._tg_send = boom
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        self.assertFalse(r.get_json()["delivered"])
        self.assertEqual(len(self.stored()), 1)

    def test_without_bot_token_nothing_is_sent(self):
        A.TELEGRAM_BOT_TOKEN = ""
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["delivered"])
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.stored()), 1)

    # ── 검증 ──────────────────────────────────────────────
    def test_short_contact_and_message_are_rejected(self):
        r = self.post(contact="ab")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "contact_short")
        r = self.post(message="짧음")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "message_short")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.stored(), [])

    def test_unknown_category_falls_back_to_etc(self):
        r = self.post(cat="spam-spam")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.stored()[0]["cat"], "etc")
        self.assertIn("기타", self.sent[0][1])

    def test_missing_body_is_rejected_cleanly(self):
        r = self.c.post("/api/inquiry", json={})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "contact_short")

    def test_honeypot_swallows_the_request(self):
        r = self.post(hp="http://spam.example")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.stored(), [])

    # ── 스팸 방지 ───────────────────────────────────────────
    def test_same_visitor_is_cooled_down_for_a_minute(self):
        self.assertEqual(self.post().status_code, 200)
        r = self.post()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.get_json()["error"], "slow_down")
        self.assertGreaterEqual(r.get_json()["retryAfter"], 1)
        self.assertTrue(r.headers.get("Retry-After"))
        self.assertEqual(len(self.stored()), 1)
        # 1분이 지나면 다시 받는다.
        now = time.time()
        ok, why, wait = A._inquiry_rate_check(A._visitor_hash("9.9.9.9", "ua"), now=now)
        self.assertTrue(ok)
        ok, why, wait = A._inquiry_rate_check(A._visitor_hash("9.9.9.9", "ua"), now=now + 61)
        self.assertTrue(ok)

    def test_daily_cap(self):
        A.INQUIRY_MIN_GAP = 0
        A.INQUIRY_DAY_MAX = 3
        for _ in range(3):
            self.assertEqual(self.post().status_code, 200)
        r = self.post()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.get_json()["error"], "too_many")
        self.assertEqual(len(self.stored()), 3)

    def test_other_visitor_is_not_blocked(self):
        self.assertEqual(self.post().status_code, 200)
        r = self.post()
        self.assertEqual(r.status_code, 429)
        # 다른 IP·브라우저는 따로 센다.
        r2 = self.c.post("/api/inquiry", json={"contact": "other@example.com",
                                               "message": "다른 사람의 문의입니다.", "cat": "etc"},
                         headers={"X-Forwarded-For": "8.8.4.4", "User-Agent": "other-browser"})
        self.assertEqual(r2.status_code, 200)

    # ── 저장·운영 ───────────────────────────────────────────
    def test_file_is_trimmed_to_the_last_rows(self):
        A.INQUIRY_MIN_GAP = 0
        A.INQUIRY_FILE_MAX = 10           # 다음 한 줄에서 바로 넘치게
        for i in range(5):
            self.assertEqual(self.post(message="문의 %d 번째 내용입니다" % i).status_code, 200)
        rows = self.stored()
        self.assertLessEqual(len(rows), A.INQUIRY_KEEP)
        self.assertIn("문의 4 번째 내용입니다", json.dumps(rows, ensure_ascii=False))

    def test_admin_ids_are_parsed_and_bad_values_ignored(self):
        os.environ["ADMIN_TG_CHAT_ID"] = " 11112222 , 33334444,not-a-number, 11112222 "
        self.assertEqual(A._inquiry_admin_ids(), ("11112222", "33334444"))
        os.environ["ADMIN_TG_CHAT_ID"] = "123"
        self.assertEqual(A._inquiry_admin_ids(), ())

    def test_two_admins_both_get_the_message(self):
        os.environ["ADMIN_TG_CHAT_ID"] = "11112222,33334444"
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual([c for c, _ in self.sent], ["11112222", "33334444"])

    def test_health_reports_admin_count_without_ids(self):
        body = self.c.get("/api/alerts/health").get_json()
        self.assertEqual(body["inquiryAdmins"], 1)
        self.assertNotIn(ADMIN, json.dumps(body, ensure_ascii=False))

    def test_telegram_text_has_category_contact_and_kst_time(self):
        rec = {"id": "iq_test", "at": int(time.time()), "cat": "bug",
               "contact": "@someone", "message": "지표가 안 보여요", "lang": "ja", "country": "JP"}
        text = A._inquiry_tg_text(rec)
        self.assertIn("버그·오류", text)
        self.assertIn("@someone", text)
        self.assertIn("지표가 안 보여요", text)
        self.assertIn("JP", text)
        self.assertIn("KST", text)
        self.assertIn("iq_test", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
