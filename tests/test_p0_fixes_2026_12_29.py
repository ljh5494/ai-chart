"""2026-12-29 P0 수정 검증 — 차트핑 실명 마스킹 · $1→$100만 도전장 링크 · 파산 결과 공유 · /whatif 랜딩 진입.

검사하는 것
  1) 명예의 전당 프라이버시(서버)
     · 공개 API 응답 어디에도 운영자 실명이 나오지 않는다 — 저장·조회할 때 익명 이름으로 바꾼다.
     · 이미 저장돼 있던 실명 행도 읽을 때 바로 익명이 되고(원격 Gist 사본도 고쳐 쓴다),
       실명을 변형(공백·영문 표기·붙여쓰기)해도 막는다. 이메일·전화번호처럼 보이는 이름도 익명.
     · 보통 닉네임은 그대로 남는다.
  2) $1→$100만 도전장 링크
     · chalUrl('mil') 은 ?lang=…&play=mil&r=mil-challenge — 친구 대결 탭(?r=challenge)으로 보내지 않는다.
     · ?play=mil 도착이면 head 가 첫 방문 랜딩을 띄우지 않고, ghBoot 가 ghOpenMil() 로 $1→$100만 게임 화면을 연다.
     · 다른 모드(ai·surv·duel)의 도전장 링크는 예전처럼 ?r=challenge 그대로.
  3) 파산(bust) 결과 화면
     · 결과 카드 저장(#mvShareImg)·텍스트 복사(#mvShareTxt)·즉시 재도전(#mvRetry)이 함께 뜬다.
     · mvCardCanvas 는 달성(goal)은 축하 카드, 파산은 최고 자산 기록 카드(도달한 마일스톤만 켜짐).
     · mvCopyText 는 파산 결과도 복사한다(최고 자산·매매 횟수·$1→$100만 도전 링크).
  4) /whatif 랜딩 진입
     · #landB 에 「만약 그때 샀다면?」 링크(#lbWhatif)가 5개 언어로 있고, 더보기 목록 첫 줄로 올렸다.

실명 문자열은 픽스처에 적지 않는다 — 앱의 법적 고지 상수에서 읽어 쓴다.

    python3 -m pytest tests/test_p0_fixes_2026_12_29.py -q
"""
import importlib
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

try:
    import quickjs
except Exception:                                     # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="p0-fix-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ.pop("GEMINI_API_KEY", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "index.html")
sys.path.insert(0, ROOT)
A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()


def real_name():
    """운영자 실명 — 새로 적지 않고 앱의 법적 고지 상수에서만 읽는다."""
    return A.LEGAL_OPERATOR_KO.split("(")[0].strip()


def body(fn_name):
    """index.html 의 `function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
    i = HTML.index("function " + fn_name + "(")
    j = HTML.index("{", HTML.index(")", i))
    depth = 0
    for k in range(j, len(HTML)):
        if HTML[k] == "{":
            depth += 1
        elif HTML[k] == "}":
            depth -= 1
            if depth == 0:
                return HTML[i:k + 1]
    raise AssertionError("함수 본문을 찾지 못함: %s" % fn_name)


# ── 1. 명예의 전당 실명 마스킹(서버) ───────────────────────────────────
class LeaderboardPrivacyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="p0-lb-")
        self.orig = {k: getattr(A, k) for k in (
            "LB_PATH", "LB_LOCK_PATH", "ALERTS_BACKUP_GIST_ID", "ALERTS_BACKUP_REPO",
            "ALERTS_BACKUP_TOKEN", "ALERTS_BACKUP_OFF")}
        A.LB_PATH = os.path.join(self.tmp, "leaderboard.json")
        A.LB_LOCK_PATH = os.path.join(self.tmp, "leaderboard.lock")
        A.ALERTS_BACKUP_GIST_ID = ""
        A.ALERTS_BACKUP_REPO = ""
        A.ALERTS_BACKUP_TOKEN = ""
        A.ALERTS_BACKUP_OFF = True
        A.LB_BK.update({"restored": True, "okAt": 0, "err": "", "pushed": 0, "saved": 0,
                        "lastAt": 0.0, "pushing": False})
        self.rl = mock.patch.object(A, "_duel_rate_ok", lambda *a, **k: True)
        self.rl.start()
        self.c = A.app.test_client()

    def tearDown(self):
        self.rl.stop()
        for k, v in self.orig.items():
            setattr(A, k, v)

    def post(self, **kw):
        b = {"mode": "ai", "name": "Tester99", "returnPct": 12.3, "equity": 1123.0,
             "trades": 4, "id": "ai-1767000000000"}
        b.update(kw)
        return self.c.post("/api/battle/leaderboard", json=b)

    def test_operator_real_name_never_returned(self):
        nm = real_name()
        r = self.post(name=nm)
        self.assertEqual(r.status_code, 200, r.data[:300])
        j = r.get_json()
        self.assertEqual(j["top"][0]["name"], A.LB_ANON_NAME)
        self.assertTrue(j["top"][0]["anon"])
        self.assertNotIn(nm, r.get_data(as_text=True))
        g = self.c.get("/api/battle/leaderboard")
        self.assertNotIn(nm, g.get_data(as_text=True))
        self.assertEqual(g.get_json()["top"][0]["name"], A.LB_ANON_NAME)
        # 저장 파일에도 실명이 남지 않는다
        with open(A.LB_PATH, encoding="utf-8") as fp:
            self.assertNotIn(nm, fp.read())

    def test_real_name_variants_are_masked(self):
        nm = real_name()
        en = A.LEGAL_OPERATOR_EN.split("(")[0].strip()      # 영문 표기
        for raw in (nm, " ".join(nm), "  " + nm + "  ", en, en.lower(), en.replace(" ", ""),
                    nm + " trader"):
            self.assertEqual(A._lb_safe_name(raw), A.LB_ANON_NAME, raw)
        for raw in ("me@example.com", "010-1234-5678", "9001011234567"):
            self.assertEqual(A._lb_safe_name(raw), A.LB_ANON_NAME, raw)
        # 보통 닉네임은 그대로
        for raw in ("Tester99", "고래 지갑", "whale_77", "Player-2048"):
            self.assertEqual(A._lb_safe_name(raw), raw, raw)

    def test_previously_stored_real_name_masked_on_read(self):
        nm = real_name()
        day = A._lb_day()
        store = {"days": {day: {"rows": [
            {"id": "ai-old", "name": nm, "mode": "ai", "pct": -48.61, "eq": 514.0,
             "trades": 22, "at": 1798501299091}], "n": 1}}, "savedAt": 1}
        with open(A.LB_PATH, "w", encoding="utf-8") as fp:
            json.dump(store, fp, ensure_ascii=False)
        self.assertTrue(A._lb_raw_needs_scrub(store))
        g = self.c.get("/api/battle/leaderboard")
        self.assertEqual(g.status_code, 200)
        self.assertNotIn(nm, g.get_data(as_text=True))
        top = g.get_json()["top"][0]
        self.assertEqual(top["name"], A.LB_ANON_NAME)
        self.assertTrue(top["anon"])
        self.assertEqual(top["pct"], -48.61)
        # 읽은 저장소도 이미 익명
        self.assertEqual(A._lb_read()["days"][day]["rows"][0]["name"], A.LB_ANON_NAME)
        self.assertFalse(A._lb_raw_needs_scrub(A._lb_read()))

    def test_restore_from_remote_fixes_stored_name(self):
        nm = real_name()
        day = A._lb_day()
        remote = {"days": {day: {"rows": [
            {"id": "ai-old", "name": nm, "mode": "ai", "pct": -48.61, "eq": 514.0,
             "trades": 22, "at": 1}], "n": 1}}, "savedAt": 1}
        A.ALERTS_BACKUP_GIST_ID = "GIST-P0"
        A.ALERTS_BACKUP_TOKEN = "tok"
        A.ALERTS_BACKUP_OFF = False
        A.LB_BK["restored"] = False
        A.LB_BK["lastAt"] = 0.0
        try:
            os.remove(A.LB_PATH)
        except OSError:
            pass
        patched = {}

        class R:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"files": {A.LB_GIST_FILE: {"content": json.dumps(remote)}}}

        def fake_patch(url, headers=None, timeout=None, json=None):
            patched["files"] = json.get("files") if json else {}
            return R()

        with mock.patch.object(A.requests, "get", lambda *a, **k: R()), \
                mock.patch.object(A.requests, "patch", fake_patch):
            g = self.c.get("/api/battle/leaderboard")
        self.assertEqual(g.status_code, 200)
        self.assertNotIn(nm, g.get_data(as_text=True))
        self.assertEqual(g.get_json()["top"][0]["name"], A.LB_ANON_NAME)
        # 원격 사본에도 익명 이름으로 고쳐 썼다
        sent = patched.get("files") or {}
        self.assertIn(A.LB_GIST_FILE, sent)
        self.assertNotIn(nm, sent[A.LB_GIST_FILE]["content"])
        self.assertIn(A.LB_ANON_NAME, sent[A.LB_GIST_FILE]["content"])

    def test_client_renders_anonymous_label(self):
        b = body("lbInnerHTML")
        self.assertIn("r.anon", b)
        for s in ("익명 트레이더", "Anonymous Trader", "匿名トレーダー", "匿名交易者", "Trader anónimo"):
            self.assertIn(s, b, s)
        form = body("lbFormHTML")
        self.assertIn("실명 대신", form)


# ── 2. $1→$100만 도전장 링크 ────────────────────────────────────────────
class MilChallengeLinkTest(unittest.TestCase):
    def test_chal_url_is_mode_specific(self):
        b = body("chalUrl")
        self.assertIn("'&play=mil&r=mil-challenge'", b)
        self.assertIn("'&r=challenge'", b)
        # 각 모드의 도전장 문구가 자기 도착 링크를 쓴다
        self.assertIn("chalUrl('mil')", body("mvChallengeText"))
        self.assertEqual(body("mvChallengeText").count("chalUrl('mil')"), 2)
        self.assertIn("chalUrl('ai')", body("btChallengeText"))
        self.assertIn("chalUrl('surv')", body("svChallengeText"))
        self.assertIn("chalUrl('duel')", body("duChallengeText"))
        for fn in ("btChallengeText", "svChallengeText", "duChallengeText"):
            self.assertNotIn("chalUrl()", body(fn), fn)          # 예전 무인자 호출이 남지 않는다

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 건너뜁니다")
    def test_chal_url_quickjs(self):
        ctx = quickjs.Context()
        ctx.eval("var LANG='en';" + body("chalUrl"))
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(chalUrl('mil'))")),
                         "https://aichartping.com/?lang=en&play=mil&r=mil-challenge")
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(chalUrl('ai'))")),
                         "https://aichartping.com/?lang=en&r=challenge")
        self.assertEqual(json.loads(ctx.eval("JSON.stringify(chalUrl())")),
                         "https://aichartping.com/?lang=en&r=challenge")

    def test_head_skips_landing_for_play_mil(self):
        head = HTML[:HTML.index("<style>")]
        self.assertIn("var playMilP = /[?&]play=mil(?:&|$)/i.test(q);", head)
        self.assertIn("var explicitP = play1P || playMilP ||", head)
        self.assertIn("!play1P && !playMilP", head)
        self.assertIn("|| /[?&](?:play=(?:1|mil)|game=1)(?:&|$)/i.test(q)", head)

    def test_gh_boot_opens_mil_sheet_for_play_mil(self):
        gi = body("ghInflow")
        self.assertIn("p === 'mil'", gi)
        gb = body("ghBoot")
        self.assertIn("queryParam('play')", gb)
        self.assertIn("=== 'mil'", gb)
        self.assertIn("ghOpenMil()", gb)
        self.assertLess(gb.index("ghOpenMil()"), gb.index("=== 'challenge'"))   # play=mil 을 먼저 본다
        om = body("ghOpenMil")
        self.assertIn("btSwitchMode('mil')", om)
        self.assertIn("openSheet('sheet-battle')", om)
        self.assertIn("btRender()", om)
        self.assertIn("btWake()", om)
        self.assertNotIn("ghOpenDuel", om)


# ── 3. 파산(bust) 결과 화면 공유·텍스트 복사 ───────────────────────────
class BustResultShareTest(unittest.TestCase):
    def test_bust_result_has_share_copy_retry(self):
        res = body("mvResultHTML")
        self.assertEqual(res.count('id="mvShareImg"'), 2)       # 달성·파산 두 갈래 모두
        self.assertEqual(res.count('id="mvShareTxt"'), 2)
        self.assertIn('id="mvRetry"', res)
        # 파산 갈래(함수 뒤쪽)에 공유·복사·재도전 버튼이 있다
        tail = res[res.rindex("var reached"):]
        for tok in ('id="mvShareImg"', 'id="mvShareTxt"', 'id="mvRetry"', "chalBtnHTML()"):
            self.assertIn(tok, tail, tok)

    def test_canvas_handles_bust_peak(self):
        c = body("mvCardCanvas")
        self.assertIn("var win = !!res.goal;", c)
        self.assertIn("var shown = win ? (res.my || MIL_GOAL) : peak;", c)
        self.assertIn("res.peak", c)
        self.assertIn("'💀 '", c)
        self.assertIn("var on = i < msN;", c)
        save = body("mvSaveCard")
        self.assertIn("res.goal ?", save)

    def test_copy_text_handles_bust(self):
        t = body("mvCopyText")
        self.assertIn("if (res.goal)", t)
        self.assertIn("res.peak", t)
        self.assertIn("play=mil", t)
        self.assertIn("파산 · 최고 자산", t)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 건너뜁니다")
    def test_copy_text_bust_quickjs(self):
        ctx = quickjs.Context()
        pre = ("var LANG='ko'; var COPIED=''; var MIL_SEED=1; var MIL_GOAL=1000000;\n"
               "function t(ko,en,ja,tw,es){return ko;}\n"
               "function btCopy(s){COPIED=s;}\n"
               "var BT={res:{bust:true,peak:250,round:3,trades:7,ms:2},closed:[],round:3};\n")
        ctx.eval(pre + "\n".join(body(f) for f in ("btMoney", "mvCommas", "mvRoundTx", "mvRetTx", "mvCopyText")))
        ctx.eval("mvCopyText();")
        got = json.loads(ctx.eval("JSON.stringify(COPIED)"))
        self.assertIn("$250", got)
        self.assertIn("+24,900%", got)
        self.assertIn("파산", got)
        self.assertIn("#3차 도전", got)
        self.assertIn("7회", got)
        self.assertIn("play=mil", got)
        self.assertNotIn("달성!", got)
        # 달성 결과는 예전 문구 그대로
        ctx.eval("BT.res={goal:true,my:1000000,round:2,trades:123}; mvCopyText();")
        got2 = json.loads(ctx.eval("JSON.stringify(COPIED)"))
        self.assertIn("$1,000,000 달성!", got2)

    @unittest.skipIf(quickjs is None, "quickjs 가 없어 건너뜁니다")
    def test_bust_card_canvas_quickjs(self):
        ctx = quickjs.Context()
        pre = r"""
var LANG='ko'; var MIL_SEED=1, MIL_GOAL=1000000, MIL_STEPS=[10,100,1000,10000,100000,1000000];
var BT={res:{bust:true,peak:250,round:3,trades:7,ms:2,at:1767000000000},round:3};
var FILL=[];
var g={createLinearGradient:function(){return {addColorStop:function(){}};},fillRect:function(){},
  beginPath:function(){},arc:function(){},fill:function(){},stroke:function(){},roundRect:function(){},
  rect:function(){},fillText:function(s){FILL.push(String(s));}};
var document={createElement:function(){return {getContext:function(){return g;},width:0,height:0};}};
function t(ko,en,ja,tw,es){return ko;}
function pad2(n){return (n<10?'0':'')+n;}
function btCardBadgeText(){return 'badge';}
"""
        fns = ("btMoney", "mvCommas", "mvRoundTx", "mvRetTx", "mvStepLabel", "mvCardCanvas")
        ctx.eval(pre + "\n".join(body(f) for f in fns))
        ctx.eval("mvCardCanvas();")
        fills = json.loads(ctx.eval("JSON.stringify(FILL)"))
        joined = "\n".join(fills)
        self.assertIn("$250", joined)
        self.assertIn("+24,900%", joined)
        self.assertIn("파산! 최고 기록", joined)
        self.assertIn("단계 2/6", joined)
        self.assertNotIn("$1,000,000 달성!", joined)


# ── 4. /whatif 랜딩 진입 ────────────────────────────────────────────────
class WhatIfLandingEntryTest(unittest.TestCase):
    def test_landing_link_and_languages(self):
        land = HTML[HTML.index('<div id="landB"'):HTML.index('<div id="app">')]
        i = land.index('id="lbWhatif"')
        j = land.index('id="lbSkip"')
        link = land[land.rindex("<a ", 0, i):j]
        self.assertIn('href="/whatif"', link)
        for s in ("만약 그때 샀다면?", "What if I bought then?", "あの時買っていたら？",
                  "那時候買了會怎樣？", "¿Y si hubiera comprado?"):
            self.assertIn(s, link, s)
        # 영어 문구에는 한글이 없다
        en = re.search(r'<span class="lb-l lb-en">(.*?)</span>', link).group(1)
        self.assertIsNone(re.search(r"[\uac00-\ud7a3]", en), en)
        bind = body("lpBind")
        self.assertIn("lbWhatif", bind)
        self.assertIn("'/whatif?lang=en'", bind)
        self.assertIn("wf.addEventListener('click', wfHref)", bind)
        self.assertIn("#landB .lb-whatif{", HTML)


if __name__ == "__main__":
    unittest.main()
