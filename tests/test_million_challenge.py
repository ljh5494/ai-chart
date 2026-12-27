"""💰 '$1 → $1,000,000 만들기' — 네 번째 투자 게임 모드.

    python3 -m pytest tests/test_million_challenge.py -q

검사하는 것
  · 계산(quickjs) — 로그 스케일 진행률($1=0%, $10=16.7%, $1K=50%, $1M=100%), 마일스톤 인덱스,
    진입 가능 여부(최소 1센트), 주문 미리보기(시드 $1·100배·100%에서도 현금이 음수가 되지 않음),
    분할 청산의 '남은 조각' 기준(기존 $1 / 💰 모드 1센트)과 자는 동안 복기(btReplayPlan).
  · 서버 — 명예의 전당이 mil 모드를 받아 보존하고(+99,999,900% 까지), 자산만 보내도
    $1 시드 기준 수익률로 계산하며, 모르는 모드는 여전히 거절한다.
  · 화면(index.html) — 4번째 탭·5개 언어, 시드 $1·목표 $1,000,000·기간 제한 없음·기간 회차·로그
    진행률·마일스톤 배지·속보/효과음·파산 즉시 $1 재도전·목표 달성 결과 카드(Canvas)·기록판·
    명예의 전당·모의투자 고지·예약 청산/오프라인 복기 연결·모바일 4탭 반응형 CSS.
  · 2026-12-28 검수 — ↻ 다시 시작 버튼(진행 중 언제든 · 한 번 더 확인 뒤 $1.00 초기화),
    증거금 1센트에서 25% 분할 청산·예약이 0원 체결로 사라지던 반올림 버그, 현금 $0일 때
    '비중 100%로' 안내가 틀리던 문구, 10분 서바이벌 탭에서 다른 모드 선이 남던 문제.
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

_TMP = tempfile.mkdtemp(prefix="million-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
sys.path.insert(0, os.path.dirname(HERE))
A = importlib.import_module("app")
HTML = open(INDEX, encoding="utf-8").read()

MV_START = HTML.index('// ── 💰 $1 → $1,000,000 만들기 (네 번째 게임)')
MV_END = HTML.index("if (document.readyState === 'loading') {", MV_START)
MV = HTML[MV_START:MV_END]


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


def js(ctx, expr):
    return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))


# ── 1. 계산(quickjs) ───────────────────────────────────────────────────
@unittest.skipIf(quickjs is None, "quickjs 가 없어 계산 검증을 건너뜁니다")
class CalcTest(unittest.TestCase):
    def ctx(self, pre=""):
        ctx = quickjs.Context()
        base = ("var MIL_SEED = 1, MIL_GOAL = 1000000, BATTLE_FEE = 0.0005, MIL_DUST = 0.01;\n"
                "var MIL_STEPS = [10, 100, 1000, 10000, 100000, 1000000];\n"
                "var BT = { mode: 'mil', cash: 1, lev: 100, alloc: 100 };\n")
        ctx.eval(base + pre + "\n" + "\n".join(body(n) for n in (
            "btPnl", "btExit", "btPartExit", "btOrderInBar", "btDust",
            "mvProgress", "mvIndex", "mvCanOpen", "mvPreview", "mvMoney", "mvCommas", "mvStepLabel", "mvRetTx",
            "btReplayPlan")))
        return ctx

    def test_progress_log_scale(self):
        ctx = self.ctx()
        cases = [(0, 0.0), (0.5, 0.0), (1, 0.0), (10, 1 / 6.0), (100, 1 / 3.0),
                 (1000, 0.5), (10000, 2 / 3.0), (100000, 5 / 6.0), (1000000, 1.0), (5000000, 1.0)]
        for eq, want in cases:
            got = ctx.eval("mvProgress(%s)" % eq)
            self.assertAlmostEqual(got, want, places=6, msg="progress(%s)" % eq)
        # $1 → $10 변화가 눈에 보인다(0% → 16.7%)
        self.assertGreater(ctx.eval("mvProgress(10)"), 0.16)
        self.assertEqual(round(ctx.eval("mvProgress(10)") * 100, 1), 16.7)

    def test_index_milestones(self):
        ctx = self.ctx()
        for eq, want in [(0.99, 0), (1, 0), (9.99, 0), (10, 1), (99.99, 1), (100, 2), (999, 2),
                         (1000, 3), (10000, 4), (100000, 5), (999999, 5), (1000000, 6), (2000000, 6)]:
            self.assertEqual(ctx.eval("mvIndex(%s)" % eq), want, "index(%s)" % eq)

    def test_can_open_minimum_one_cent(self):
        ctx = self.ctx()
        for cash, want in [(0, False), (0.005, False), (0.01, False), (0.02, True), (0.05, True), (1, True)]:
            self.assertEqual(bool(ctx.eval("mvCanOpen(%s)" % cash)), want, "canOpen(%s)" % cash)

    def test_preview_one_dollar_seed(self):
        ctx = self.ctx()
        # $1 · 100배 · 100% → 증거금 $0.95 + 수수료 $0.05 = $1.00 (현금이 음수가 안 된다)
        ctx.eval("BT = { mode:'mil', cash: 1, lev: 100, alloc: 100 };")
        pv = js(ctx, "mvPreview()")
        self.assertAlmostEqual(pv["margin"], 0.95, places=2)
        self.assertAlmostEqual(pv["fee"], 0.05, places=2)
        self.assertGreaterEqual(pv["cash"] - pv["margin"] - pv["fee"], -1e-9)
        self.assertAlmostEqual(pv["notional"], 95.0, places=2)
        # $1 · 5배 · 50% → 증거금 $0.50, 포지션 $2.50
        ctx.eval("BT = { mode:'mil', cash: 1, lev: 5, alloc: 50 };")
        pv2 = js(ctx, "mvPreview()")
        self.assertAlmostEqual(pv2["margin"], 0.50, places=2)
        self.assertAlmostEqual(pv2["notional"], 2.50, places=2)
        self.assertGreaterEqual(pv2["cash"] - pv2["margin"] - pv2["fee"], 0.0)
        # $1 · 100배 · 25% → 증거금 $0.25
        ctx.eval("BT = { mode:'mil', cash: 1, lev: 100, alloc: 25 };")
        self.assertAlmostEqual(js(ctx, "mvPreview()")["margin"], 0.25, places=2)

    def test_partial_exit_dust_threshold(self):
        ctx = self.ctx()
        # 💰 모드(남은 조각 1센트 기준) — $0.95 증거금도 50% 분할 청산이 된다
        half = js(ctx, "btPartExit('long', 100, 10, 0.95, 101, 50, 0.01)")
        self.assertAlmostEqual(half["m"], 0.48, places=2)
        self.assertAlmostEqual(half["rest"], 0.47, places=2)
        self.assertFalse(half["full"])
        # 기존 모드 기본값($1 미만 조각은 정리)은 그대로 — 마진 $0.95 는 통째로 정리
        old = js(ctx, "btPartExit('long', 100, 10, 0.95, 101, 50)")
        self.assertTrue(old["full"])
        self.assertEqual(old["rest"], 0)
        # 남은 조각이 1센트 미만이면 함께 정리
        tiny = js(ctx, "btPartExit('long', 100, 10, 0.01, 101, 50, 0.01)")
        self.assertTrue(tiny["full"])
        # btDust — 지금 모드에 따라 기준이 달라진다
        ctx.eval("BT = { mode: 'mil' };")
        self.assertEqual(ctx.eval("btDust()"), 0.01)
        ctx.eval("BT = { mode: 'ai' };")
        self.assertEqual(ctx.eval("btDust()"), 1)

    def test_replay_overnight_partial_tp_with_dust(self):
        ctx = self.ctx()
        pos = {"id": "p1", "m": "BTC", "side": "long", "lev": 10, "entry": 100, "margin": 1, "liq": 90.5}
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 101, "pct": 50}]
        candles = [[1000000, 100, 102, 99, 101.5]]
        t0 = 1000000 * 1000
        a = js(ctx, "btReplayPlan(%s, %s, %s, %d, %d, 60000, 0.01)" % (
            json.dumps(pos), json.dumps(orders), json.dumps(candles), t0 - 1, t0 + 60000))
        self.assertEqual(len(a["fills"]), 1)
        self.assertFalse(a["fills"][0]["full"])
        self.assertAlmostEqual(a["left"], 0.5, places=2)
        # 기존 기준(dust 없음 = $1)이면 조각이 $1 미만이라 통째로 정리된다
        b = js(ctx, "btReplayPlan(%s, %s, %s, %d, %d, 60000)" % (
            json.dumps(pos), json.dumps(orders), json.dumps(candles), t0 - 1, t0 + 60000))
        self.assertTrue(b["fills"][0]["full"])
        self.assertEqual(b["left"], 0)

    def test_partial_exit_never_zero_cent(self):
        ctx = self.ctx()
        # 증거금 1센트에 25%·49% — 반올림으로 0원 체결(아무 일도 없음)이 되지 않고 1센트를 통째로 정리한다
        for pct in (1, 25, 49):
            r = js(ctx, "btPartExit('long', 100, 10, 0.01, 101, %d, 0.01)" % pct)
            self.assertAlmostEqual(r["m"], 0.01, places=2, msg="pct %d" % pct)
            self.assertEqual(r["rest"], 0, "pct %d" % pct)
            self.assertTrue(r["full"], "pct %d" % pct)
            self.assertGreater(r["usd"], 0, "pct %d" % pct)
        # 2센트 증거금 25% — 1센트만 닫고 1센트는 남는다
        two = js(ctx, "btPartExit('long', 100, 10, 0.02, 101, 25, 0.01)")
        self.assertAlmostEqual(two["m"], 0.01, places=2)
        self.assertAlmostEqual(two["rest"], 0.01, places=2)
        self.assertFalse(two["full"])
        # 기존 모드 기본값($1 미만 조각은 정리)과 섞이지 않는다 — $1.50 의 50% 는 그대로 통째로
        old = js(ctx, "btPartExit('long', 100, 10, 1.5, 101, 50)")
        self.assertTrue(old["full"])

    def test_replay_tp_on_one_cent_margin_fills(self):
        ctx = self.ctx()
        # 1센트 증거금에 25% 익절 예약 — 0원 체결로 예약만 사라지지 않고 1센트를 정리한다
        pos = {"id": "p1", "m": "BTC", "side": "long", "lev": 10, "entry": 100, "margin": 0.01, "liq": 90.5}
        orders = [{"id": "o1", "pid": "p1", "kind": "tp", "target": 101, "pct": 25}]
        candles = [[1000000, 100, 102, 99.5, 101.5]]
        t0 = 1000000 * 1000
        a = js(ctx, "btReplayPlan(%s, %s, %s, %d, %d, 60000, 0.01)" % (
            json.dumps(pos), json.dumps(orders), json.dumps(candles), t0 - 1, t0 + 60000))
        self.assertEqual(len(a["fills"]), 1)
        self.assertTrue(a["fills"][0]["full"])
        self.assertAlmostEqual(a["fills"][0]["m"], 0.01, places=2)
        self.assertGreater(a["fills"][0]["usd"], 0)
        self.assertEqual(a["left"], 0)

    def test_money_and_round_text(self):
        ctx = self.ctx()
        self.assertEqual(ctx.eval("mvMoney(1000000)"), "$1,000,000")
        self.assertEqual(ctx.eval("mvMoney(10)"), "$10")
        self.assertEqual(ctx.eval("mvStepLabel(1000)"), "$1K")
        self.assertEqual(ctx.eval("mvStepLabel(1000000)"), "$1M")
        self.assertEqual(ctx.eval("mvStepLabel(10)"), "$10")
        # $1 → $1,000,000 은 +99,999,900%
        self.assertEqual(ctx.eval("mvRetTx(1000000)"), "+99,999,900%")
        self.assertEqual(ctx.eval("mvRetTx(1)"), "0.00%")
        self.assertEqual(ctx.eval("mvRetTx(10)"), "+900.00%")


# ── 2. 서버 — 명예의 전당 mil 모드 ─────────────────────────────────────
class LeaderboardMilTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="million-lb-")
        self.orig = {
            "LB_PATH": A.LB_PATH, "LB_LOCK_PATH": A.LB_LOCK_PATH,
            "ALERTS_BACKUP_GIST_ID": A.ALERTS_BACKUP_GIST_ID,
            "ALERTS_BACKUP_REPO": A.ALERTS_BACKUP_REPO,
            "ALERTS_BACKUP_TOKEN": A.ALERTS_BACKUP_TOKEN,
            "ALERTS_BACKUP_OFF": A.ALERTS_BACKUP_OFF,
        }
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
        b = {"mode": "mil", "name": "종혁", "returnPct": 99999900.0, "equity": 1000000.0,
             "trades": 123, "id": "mil-1766000000000"}
        b.update(kw)
        return self.c.post("/api/battle/leaderboard", json=b)

    def test_mil_record_round_trip(self):
        r = self.post()
        self.assertEqual(r.status_code, 200, r.data[:300])
        j = r.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["rank"], 1)
        self.assertEqual(j["top"][0]["mode"], "mil")
        self.assertEqual(j["top"][0]["eq"], 1000000.0)
        self.assertAlmostEqual(j["top"][0]["pct"], 99999900.0, places=2)
        # 다시 조회해도 mil 모드가 보존된다
        g = self.c.get("/api/battle/leaderboard").get_json()
        self.assertEqual(g["top"][0]["mode"], "mil")
        self.assertEqual(g["top"][0]["name"], "종혁")

    def test_mil_equity_only_uses_one_dollar_seed(self):
        r = self.post(returnPct=None, equity=1000000.0, id="mil-1766000000001")
        self.assertEqual(r.status_code, 200, r.data[:300])
        top = r.get_json()["top"][0]
        self.assertEqual(top["mode"], "mil")
        self.assertAlmostEqual(top["pct"], 99999900.0, places=2)

    def test_mil_pct_above_old_cap_survives(self):
        # 예전 상한(100,000%)이면 잘렸을 +99,999,900% 가 그대로 남는다
        self.post(returnPct=5000000.0, equity=50001.0, id="mil-1766000000002")
        g = self.c.get("/api/battle/leaderboard").get_json()
        self.assertAlmostEqual(g["top"][0]["pct"], 5000000.0, places=2)
        # 다른 모드는 예전 상한 그대로
        r = self.post(mode="surv", returnPct=999999.0, equity=9999999.0, id="sv-1766000000003")
        self.assertEqual(r.status_code, 200)
        g2 = self.c.get("/api/battle/leaderboard").get_json()
        surv = [x for x in g2["top"] if x["mode"] == "surv"][0]
        self.assertLessEqual(surv["pct"], 100000.0)

    def test_unknown_mode_still_rejected(self):
        self.assertEqual(self.post(mode="duel").status_code, 400)
        self.assertEqual(self.post(mode="weird").status_code, 400)


# ── 2b. 시나리오(quickjs 모의) — 시작→마일스톤→파산→재도전→목표 달성 ──
@unittest.skipIf(quickjs is None, "quickjs 가 없어 시나리오 검증을 건너뜁니다")
class ScenarioTest(unittest.TestCase):
    def setUp(self):
        self.ctx = quickjs.Context()
        pre = """
var LANG = 'ko';
function t(ko, en) { return LANG === 'en' ? en : ko; }
var MIL_SEED = 1, MIL_GOAL = 1000000, MIL_STEPS = [10, 100, 1000, 10000, 100000, 1000000];
var MIL_DUST = 0.01, BATTLE_FEE = 0.0005;
var BT = { mode: 'mil', on: false, start: 0, cash: 1, pos: [], closed: [], curve: [], done: false, res: null,
           orders: [], moon: [], round: 0, ms: 0, peak: 0, sig: '' };
var BTBEST = {}, NEWS_LOG = [], REC_LOG = [], LB_CALLED = 0, RENDERED = 0, SAVED = 0;
var MV = { rst: false };
var document = { body: { dataset: { sheet: '' } } };
function btSave() { SAVED++; } function btRender() { RENDERED++; } function btBestSave() {}
function toast() {} function btEquity() { return BT.cash; } function btSettle() {}
function btStamp() { return '12/18 17:00'; } function btCls() { return ''; } function btPct(v) { return v + '%'; }
function newsFlash(k, s) { NEWS_LOG.push([k, s]); return true; }
function btRecAdd(r) { for (var i = 0; i < REC_LOG.length; i++) if (REC_LOG[i].id === r.id) return false; REC_LOG.push(r); return true; }
function lbAuto() { LB_CALLED++; return true; }
function gameTrack(name, mode, entry) { GAME_LOG.push([name, mode, entry]); }   // 2026-12-19 게임 집계 스텁
var GAME_LOG = [];
"""
        fns = ["mvRoundTx", "mvMoney", "mvCommas", "mvStepLabel", "mvRetTx", "mvProgress", "mvIndex",
               "mvCanOpen", "mvAnnounce", "mvNoteBest", "mvStart", "mvTick", "mvFinish", "mvResolve", "mvBust",
               "mvRestartLabel", "mvRestartBoxHTML", "mvRestartAsk", "mvRestartCancel", "mvRestart"]
        self.ctx.eval(pre + "\n".join(body(f) for f in fns))

    def ev(self, js):
        return json.loads(self.ctx.eval("JSON.stringify(" + js + ")"))

    def test_full_lifecycle(self):
        c = self.ctx
        c.eval("mvStart()")
        self.assertEqual(self.ev("[BT.round, BT.cash, BT.ms, BT.peak, BT.on]"), [1, 1, 0, 1, True])
        # $10 돌파 — 속보("mile") + 배지 1칸
        c.eval("BT.cash = 10; mvTick();")
        self.assertEqual(self.ev("BT.ms"), 1)
        self.assertEqual(self.ev("NEWS_LOG.slice(-1)[0][0]"), "mile")
        self.assertIn("$10", self.ev("NEWS_LOG.slice(-1)[0][1]"))
        # 한 번에 $250 — $100 마일스톤까지 넘어간다
        c.eval("BT.cash = 250; mvTick();")
        self.assertEqual(self.ev("BT.ms"), 2)
        self.assertIn("$100", self.ev("NEWS_LOG.slice(-1)[0][1]"))
        self.assertEqual(self.ev("BT.peak"), 250)
        self.assertEqual(self.ev("REC_LOG.length"), 0)          # 도전 중에는 기록판에 안 남는다
        # 파산 — 더는 진입할 수 없는 금액
        c.eval("BT.cash = 0.005; mvTick();")
        self.assertTrue(self.ev("BT.done"))
        self.assertTrue(self.ev("BT.res.bust"))
        self.assertEqual(self.ev("BT.res.peak"), 250)
        self.assertEqual(self.ev("REC_LOG.length"), 1)
        self.assertEqual(self.ev("REC_LOG[0].win"), "lose")
        self.assertEqual(self.ev("BTBEST.mil.peak"), 250)
        self.assertEqual(self.ev("NEWS_LOG.slice(-1)[0][0]"), "liq")
        # 즉시 재도전 — #2차 도전, 시드 $1
        c.eval("mvStart();")
        self.assertEqual(self.ev("[BT.round, BT.cash, BT.ms, BT.done, BT.peak]"), [2, 1, 0, False, 1])
        # 목표 달성 — 축하 결과·기록판(승)·명예의 전당 자동 등록
        c.eval("BT.cash = 1000000; mvTick();")
        self.assertTrue(self.ev("BT.done"))
        self.assertTrue(self.ev("BT.res.goal"))
        self.assertEqual(self.ev("BT.res.my"), 1000000)
        self.assertEqual(self.ev("BT.ms"), 6)
        self.assertEqual(self.ev("REC_LOG.length"), 2)
        self.assertEqual(self.ev("REC_LOG[1].win"), "win")
        self.assertEqual(self.ev("REC_LOG[1].round"), 2)
        self.assertGreater(self.ev("REC_LOG[1].myPct"), 99999900 - 1)
        self.assertEqual(self.ev("LB_CALLED"), 1)
        self.assertTrue(self.ev("BTBEST.mil.goal"))
        self.assertEqual(self.ev("NEWS_LOG.slice(-1)[0][0]"), "mile")
        self.assertIn("$1,000,000", self.ev("NEWS_LOG.slice(-1)[0][1]"))
        # 두 번 불러도 같은 판은 한 번만
        c.eval("mvTick(); mvFinish(false); mvResolve();")
        self.assertEqual(self.ev("REC_LOG.length"), 2)
        # 목표 뒤 한 번 더 — #3차 도전
        c.eval("mvStart();")
        self.assertEqual(self.ev("[BT.round, BT.cash, BT.done]"), [3, 1, False])

    def test_restart_button_asks_then_resets_the_run(self):
        c = self.ctx
        c.eval("mvStart()")
        c.eval("""
          BT.cash = 0.37;
          BT.pos = [{ id: 'u1', m: 'BTCUSDT', side: 'long', lev: 100, entry: 100, margin: 0.4, liq: 99.05, t: Date.now() }];
          BT.orders = [{ id: 'o1', pid: 'u1', m: 'BTCUSDT', kind: 'tp', target: 105, pct: 50, at: Date.now() }];
          BT.closed = [{ m: 'BTCUSDT', side: 'long', lev: 10, entry: 100, exit: 101, margin: 0.5,
                         pct: 10, usd: 0.05, t: Date.now(), at: Date.now(), why: 'manual', part: 100 }];
          BT.curve = [[BT.start, 1], [Date.now(), 1.2]];
          BT.moon = [{ m: 'BTCUSDT', kind: 'tp', pct: 50, usd: 0.1, at: Date.now() }];
          BT.ms = 1; BT.peak = 12.5;
          mvRestartAsk();
        """)
        # ① 누르면 확인 단계 — 아직 지우지 않는다
        self.assertTrue(self.ev("MV.rst"))
        self.assertEqual(self.ev("[BT.cash, BT.pos.length, BT.orders.length, BT.closed.length]"), [0.37, 1, 1, 1])
        # ② 취소하면 그대로
        c.eval("mvRestartCancel();")
        self.assertFalse(self.ev("MV.rst"))
        self.assertEqual(self.ev("[BT.cash, BT.pos.length, BT.orders.length, BT.closed.length]"), [0.37, 1, 1, 1])
        # ③ 확인 — 잔고 $1.00 · 포지션·예약·체결·곡선·마일스톤·최고 자산·결과를 비우고 새 판(#2차) 시작
        saved0 = self.ev("SAVED")
        c.eval("mvRestartAsk(); mvRestart();")
        self.assertFalse(self.ev("MV.rst"))
        self.assertEqual(self.ev("[BT.on, BT.cash, BT.round, BT.ms, BT.peak, BT.done, BT.res]"),
                         [True, 1, 2, 0, 1, False, None])
        self.assertEqual(self.ev("[BT.pos.length, BT.orders.length, BT.closed.length, BT.moon.length]"), [0, 0, 0, 0])
        self.assertEqual(self.ev("BT.curve.length"), 1)
        self.assertEqual(self.ev("BT.curve[0][1]"), 1)
        self.assertGreater(self.ev("SAVED"), saved0)                     # localStorage 저장도 새 상태로 덮어쓴다
        self.assertEqual(self.ev("GAME_LOG.slice(-1)[0][0]"), "game_start")   # 새 판 시작 집계
        self.assertEqual(self.ev("GAME_LOG.slice(-1)[0][1]"), "mil")
        # ④ 또 누르면 #3차
        c.eval("mvRestart();")
        self.assertEqual(self.ev("[BT.round, BT.cash, BT.done]"), [3, 1, False])

    def test_restart_ignored_on_result_screen(self):
        c = self.ctx
        c.eval("mvStart(); BT.cash = 0.005; mvTick();")     # 파산 → done
        self.assertTrue(self.ev("BT.done"))
        c.eval("mvRestartAsk();")
        self.assertFalse(self.ev("MV.rst"))                # 완료·파산 화면에서는 확인 상자를 열지 않는다
        # 결과 화면은 1탭 버튼(#mvRetry · #mvAgain → mvStart)으로 바로 다시 시작한다
        c.eval("mvRestart();")                             # 직접 불러도 안전하게 새 판(#2차)
        self.assertEqual(self.ev("[BT.round, BT.done, BT.cash, BT.on]"), [2, False, 1, True])


# ── 3. 화면(index.html) ────────────────────────────────────────────────
class UiTest(unittest.TestCase):
    def test_fourth_tab_and_languages(self):
        self.assertIn('<button data-btmode="mil">💰', HTML)
        self.assertIn('data-btmode="ai"', HTML)
        self.assertIn('data-btmode="surv"', HTML)
        self.assertIn('data-btmode="duel"', HTML)
        self.assertIn('data-en="$1 → $1M"', HTML)
        self.assertIn('>$1→100만</span>', HTML)          # 한국어 탭 라벨
        for dict_name, want in (("JA", "'$1→100만': '$1→100万'"),
                                ("ZH", "'$1→100만': '$1→100萬'"),
                                ("ES", "'$1→100만': '$1 → $1M'")):
            i = HTML.index("  var %s = {" % dict_name)
            j = HTML.index("\n  };", i)
            self.assertIn(want, HTML[i:j], dict_name)

    def test_rules_constants(self):
        self.assertIn("var MIL_KEY = 'cc2:battle1m';", HTML)
        self.assertIn("var MIL_SEED = 1;", HTML)
        self.assertIn("var MIL_GOAL = 1000000;", HTML)
        self.assertIn("var MIL_STEPS = [10, 100, 1000, 10000, 100000, 1000000];", HTML)
        self.assertIn("var MIL_DUST = 0.01;", HTML)
        # 기간 제한 없음
        self.assertIn("if (BT.mode === 'mil') return Infinity;", HTML)
        # 모드별 저장 키
        key = body("btKey")
        self.assertIn("if (BT.mode === 'mil') return MIL_KEY;", key)
        # 탭 클릭·모드 전환·부팅에서 mil 허용
        self.assertIn("(raw === 'surv' || raw === 'duel' || raw === 'mil') ? raw : 'ai'", HTML)
        self.assertIn("(m === 'surv' || m === 'duel' || m === 'mil') ? m : 'ai'", HTML)
        self.assertIn("(mode === 'surv' || mode === 'duel' || mode === 'mil') ? mode : 'ai'", HTML)

    def test_mv_functions_exist(self):
        for fn in ("mvStart", "mvEnter", "mvTick", "mvFinish", "mvBust", "mvResolve", "mvProgress",
                   "mvIndex", "mvCanOpen", "mvPreview", "mvIntroHTML", "mvOrderPanelHTML", "mvMainHTML",
                   "mvResultHTML", "mvPaintLive", "mvCardCanvas", "mvSaveCard", "mvCopyText",
                   "mvRoundTx", "mvRetTx", "mvNoteBest", "mvAnnounce", "mvQaSet"):
            self.assertIn("function %s(" % fn, HTML, fn)

    def test_start_goal_milestones_ui(self):
        intro = body("mvIntroHTML")
        self.assertIn("id=\"mvStart\"", intro)
        self.assertIn("$1,000,000", intro)
        main = body("mvMainHTML")
        for token in ("id=\"mvEq\"", "id=\"mvProg\"", "id=\"mvPct\"", "id=\"mvNext\"",
                      "id=\"mvSteps\"", "mv-step"):
            self.assertIn(token, main, token)
        # 2026-12-21 대표님: "#1차 도전 배지는 없애줘" — 왼쪽 회차 알약 제거, 오른쪽 🎯 목표만 유지
        self.assertNotIn("mvRound", main)
        self.assertNotIn("mv-round", main)
        self.assertIn("🎯 ", main)
        self.assertIn("$1,000,000", main)
        # 도전 회차 문구 자체는 기록·결과 카드용으로 남긴다 — #1차 도전 / #2차 도전
        self.assertIn("'#' + k + '차 도전'", MV)
        # 로그 스케일 진행률 + 퍼센트
        self.assertIn("mvProgress(eq)", main)
        self.assertIn(".toFixed(1) + '%</b>", main)
        # 다음 목표 안내
        self.assertIn("다음 목표", main)

    def test_trade_ui_leverage_and_orders(self):
        panel = body("mvOrderPanelHTML")
        self.assertIn("BATTLE_LEVS.map", panel)            # 1×~100×
        self.assertIn("data-btside=\"long\"", panel)
        self.assertIn("data-btside=\"short\"", panel)
        self.assertIn("BATTLE_ALLOCS.map", panel)
        self.assertIn("id=\"btGo\"", panel)
        # 진입은 mil 전용(mvEnter) — 시드 $1 허용
        self.assertIn("if (BT.mode === 'mil') { mvEnter(); return; }", body("btEnter"))
        # 포지션 카드(종료 비중 슬라이더 1~100% + 종료 실행)는 AI와 대결과 같은 btPosHTML 을 그대로 쓴다
        self.assertIn("btPosHTML()", body("mvMainHTML"))
        self.assertIn("data-btcpct", body("btPosHTML"))
        self.assertIn("data-btclose=", body("btPosHTML"))
        # 🎯 예약 청산 카드 + 자는 동안 오프라인 체결(btCatchUp → btReplayPlan, btDust)
        self.assertIn("btOrderCardHTML()", body("mvMainHTML"))
        self.assertIn("btReplayPlan(p, BT.orders, r.rows, from, end, r.ms, btDust())", HTML)
        self.assertIn("btPartExit(p.side, p.entry, p.lev, p.margin, px, pct, btDust())", HTML)
        self.assertIn("btOrderCardHTML();", HTML)

    def test_milestone_dopamine(self):
        # 속보 배너(newsFlash 'mile') + 효과음 + 배지 점등 + 파산 즉시 재도전
        self.assertIn("newsFlash('mile'", MV)
        self.assertIn("kind === 'mile'", HTML)
        self.assertIn("bt-news", HTML)
        self.assertIn("mv-step", body("mvMainHTML"))
        bust = body("mvBust")
        self.assertIn("btRecAdd(", bust)
        self.assertIn("newsFlash('liq'", bust)
        res = body("mvResultHTML")
        self.assertIn("id=\"mvRetry\"", res)               # 파산 즉시 $1 재도전 버튼
        self.assertIn("id=\"mvShareImg\"", res)            # 축하 결과 카드 PNG
        self.assertIn("id=\"mvShareTxt\"", res)
        self.assertIn("lbRankHTML()", res)
        self.assertIn("btBadgeHTML()", res)

    def test_result_card_and_records(self):
        card = body("mvCardCanvas")
        self.assertIn("1080", card)
        self.assertIn("$1 → $1,000,000", card)
        self.assertIn("'aichartping.com'", card)
        self.assertIn("btSaveCanvas(mvCardCanvas()", body("mvSaveCard"))
        # 기록판·명예의 전당 연동
        self.assertIn("'mil'", body("mvResolve"))
        self.assertIn("lbAuto()", body("mvResolve"))
        self.assertIn("m === 'mil'", body("btRecModeTx"))
        self.assertIn("r.mode === 'mil'", body("btRecResultTx"))
        self.assertIn("function btRecPctTx(", HTML)
        self.assertIn("BT.mode === 'mil' && BT.done && BT.res && BT.res.goal", body("lbPending"))
        self.assertIn("r.mode === 'mil' ? btMoney(r.eq)", body("lbInnerHTML"))
        self.assertIn('("surv", "ai", "mil")', open(os.path.join(HERE, "..", "app.py"), encoding="utf-8").read())

    def test_safety_notice_kept(self):
        for fn in ("mvIntroHTML", "mvMainHTML", "mvCardCanvas"):
            self.assertIn("btNotice()" if fn != "mvCardCanvas" else "모의투자 게임 · 실제 투자·매수 권유 아님", body(fn), fn)
        self.assertIn("모의투자 게임입니다 — 실제 투자·매수 권유가 아닙니다.", HTML)
        self.assertIn("'🎮 Simulated trading game", HTML)

    def test_bind_and_sheet_wiring(self):
        b = body("btBind")
        for tok in ("#mvStart", "#mvRetry", "#mvAgain", "#mvShareImg", "#mvShareTxt"):
            self.assertIn(tok, b, tok)
        self.assertIn("mvStart()", b)
        self.assertIn("mvSaveCard()", b)
        self.assertIn("mvCopyText()", b)
        # btRender / btPaintLive / btTick / btSheetTitle 연결
        self.assertIn("body.innerHTML = BT.on ? mvMainHTML() : mvIntroHTML();", body("btRender"))
        self.assertIn("if (BT.mode === 'mil') { mvPaintLive(); return; }", body("btPaintLive"))
        self.assertIn("mvTick();", body("btTick"))
        self.assertIn("if (BT.mode === 'mil') {", body("btSheetTitle"))
        self.assertIn("if (BT.mode === 'mil') return;", body("btClockOnly"))
        # 저장분 복구 — goal 이면 기록판·전당에 다시 올리게 mvResolve
        self.assertIn("if (BT.done && BT.res && BT.res.goal) mvResolve();", body("btLoadTrade"))

    def test_five_languages_in_mv_module(self):
        bad = []
        k = 0
        while True:
            k = MV.find("t(", k)
            if k < 0:
                break
            if k > 0 and (MV[k - 1].isalnum() or MV[k - 1] in "_$."):
                k += 1
                continue
            if MV[k + 2:k + 3] not in ("'", '"'):
                k += 1
                continue
            a, depth, cur, args, s, esc = k + 2, 1, "", [], None, False
            while a < len(MV):
                ch = MV[a]
                if s:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == s:
                        s = None
                    cur += ch
                else:
                    if ch in "'\"":
                        s = ch
                        cur += ch
                    elif ch in "([{":
                        depth += 1
                        cur += ch
                    elif ch in ")]}":
                        depth -= 1
                        if depth == 0:
                            args.append(cur.strip())
                            break
                        cur += ch
                    elif ch == "," and depth == 1:
                        args.append(cur.strip())
                        cur = ""
                    else:
                        cur += ch
                a += 1
            if len(args) != 5 or not all(args):
                bad.append(MV[max(0, k - 40):k + 80])
            k = a
        self.assertEqual(bad[:3], [], "5개 언어가 빠진 t() 호출: %s" % bad[:3])
        for s in ("$1 → $1,000,000 チャレンジ", "$1 → $1,000,000 挑戰", "Reto $1 → $1,000,000",
                  "💰 Start with $1", "💰 $1로 도전 시작", "💰 $1→100만"):
            self.assertIn(s, HTML, s)

    def test_restart_button_ui_languages_and_bind(self):
        main = body("mvMainHTML")
        self.assertIn('id="mvRestart"', main)
        self.assertIn("MV.rst && !BT.done ? mvRestartBoxHTML() : ''", main)
        # 완료·파산 화면에서는 헤더의 다시 시작 버튼을 숨긴다 — 결과 카드의 1탭 버튼(#mvAgain · #mvRetry)이 맡는다
        self.assertIn("BT.done ? '' : '<button type=\"button\" class=\"mv-rst\" id=\"mvRestart\"", main)
        box = body("mvRestartBoxHTML")
        for tok in ('id="mvRstBox"', 'id="mvRestartCancel"', 'id="mvRestartGo"'):
            self.assertIn(tok, box, tok)
        self.assertIn("$1.00부터 새로 시작해요", box)
        for s in ("Restart now from $1.00?", "今すぐ $1.00 からやり直しますか？",
                  "現在從 $1.00 重新開始嗎？", "¿Reiniciar ahora desde $1.00?"):
            self.assertIn(s, box, s)
        lbl = body("mvRestartLabel")
        for s in ("↻ 다시 시작", "↻ Restart", "↻ 最初から", "↻ 重新開始", "↻ Reiniciar"):
            self.assertIn(s, lbl, s)
        b = body("btBind")
        for tok in ("#mvRestart", "#mvRestartCancel", "#mvRestartGo", "mvRestartAsk()", "mvRestartCancel()"):
            self.assertIn(tok, b, tok)
        rst = body("mvRestart")
        self.assertIn("BT.pos = []; BT.orders = []; BT.closed = []; BT.curve = [];", rst)
        self.assertIn("BT.moon = []; BT.done = false; BT.res = null; BT.oBusy = false;", rst)
        self.assertIn("mvStart();", rst)
        # 브라우저 팝업(window.confirm)을 쓰지 않는다 — 화면 안 인라인 확인 상자
        self.assertNotIn("confirm(", body("mvRestartAsk") + body("mvRestartCancel") + rst + box)
        # CSS — 헤드 줄 안에서 줄바꿈 없이 겹치지 않게
        for cls in (".mv-rst{", ".mv-rstbox{", ".mv-rsttx{", ".mv-rstbtns{", ".mv-rstbtns button{"):
            self.assertIn(cls, HTML, cls)
        self.assertIn("white-space:nowrap", HTML.split(".mv-rst{", 1)[1].split("}", 1)[0])
        self.assertIn('aria-label="\' + esc(mvRestartLabel())', main)

    def test_no_cash_message_and_bust_rule_text(self):
        ent = body("mvEnter")
        self.assertIn("cash < 0.02", ent)
        self.assertIn("현금이 없어요 — 포지션을 정리하거나 비중을 낮춰 보세요", ent)
        self.assertIn("No cash left — close a position or lower the size", ent)
        panel = body("mvOrderPanelHTML")
        self.assertIn("cash < 0.02", panel)
        self.assertIn("현금이 없어요 — 포지션을 정리하거나 비중을 낮춰 보세요", panel)
        # 파산 기준 안내 — 실제로는 1센트만 남아도 새 진입이 안 되므로 $0.01 기준으로 적는다
        intro = body("mvIntroHTML")
        self.assertIn("$0.01 이하로 남아 새로 진입할 수 없게 되면 파산", intro)
        self.assertNotIn("자산이 $0이 되면 파산", intro)

    def test_surv_tab_does_not_draw_other_modes_lines(self):
        sl = body("btSyncLines")
        self.assertIn("if (BT.mode !== 'surv' && BT.on) BT.pos.forEach(function (p) { jobs.push(p); });", sl)
        self.assertIn("BT.mode === 'surv' ? [] : (BT.orders || [])", sl)
        self.assertIn("BT.mode !== 'surv' && BT.on && BT.pos", body("btScalePrices"))

    def test_mobile_four_tabs_css(self):
        self.assertIn(".bt-tabs button.on[data-btmode=\"mil\"]", HTML)
        # 좁은 폰(360~430px)에서는 2×2 로 접어 넘침 없이
        self.assertRegex(HTML, r"@media \(max-width:520px\)\{\s*\.bt-tabs\{display:grid;grid-template-columns:1fr 1fr;")
        # mv-hero 스타일 (mv-round 알약 스타일은 2026-12-21 제거)
        for cls in (".mv-hero", ".mv-prog", ".mv-steps", ".mv-step.on", ".mv-step.next"):
            self.assertIn(cls, HTML, cls)
        self.assertNotIn(".mv-round", HTML)


# ── 2c. 10분 서바이벌 탭 — 다른 모드($1→$1M·AI 대결) 포지션 선이 섞이지 않는다 ──
@unittest.skipIf(quickjs is None, "quickjs 가 없어 건너뜁니다")
class SurvModeLineGuardTest(unittest.TestCase):
    def test_surv_mode_ignores_bt_positions_for_scale(self):
        ctx = quickjs.Context()
        src = ("var BT_SCALE_MAX_RATIO = 6;\n"
               "var BT = { mode: 'surv', on: true, pos: [{ id: 'p1', m: 'BTCUSDT', entry: 100, liq: 90 }],"
               " orders: [{ id: 'o1', pid: 'p1', target: 110, pct: 50, kind: 'tp' }] };\n"
               "var SV = { on: false, pos: null, orders: [] };\n"
               "var S = { market: 'BTCUSDT', tf: '15m', dataKey: 'BTCUSDT|15m' };\n"
               "var SPL = { act: 0, pane: [] };\n"
               "function paneAt(i) { return null; }\n"
               + body("btScalePrices") + "\n" + body("btScaleRange"))
        ctx.eval(src)
        self.assertEqual(js(ctx, "btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m')"), [])
        ctx.eval("BT.mode = 'mil';")
        self.assertEqual(js(ctx, "btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m')"), [100, 90, 110])
        ctx.eval("BT.mode = 'ai';")
        self.assertEqual(js(ctx, "btScalePrices('BTCUSDT', '15m', 'BTCUSDT|15m')"), [100, 90, 110])


if __name__ == "__main__":
    unittest.main()
