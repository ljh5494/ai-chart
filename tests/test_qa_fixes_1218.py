"""2026-12-18 전 기능 QA 에서 나온 버그 수정 검증.

  1) [심각 A] 종목 전환 직후 이전 종목 가격·등락률·범례·지표 잔존
  2) [심각 B] 김프 짝 전환 직후 엉터리 김프(-99.93%)
  3) [심각 C] 영어·일본어·번체 알림에 한글 코인명·'1시간봉' + 옛 브랜드명
  4) [중요 D] 김프 알림 시장 정규화(비-OKX 거래소) · 계산 불가 시 등록 차단
  5) [중요 E] 숏 포지션 예약 청산 '빠른 %' 버튼 방향·색·라벨
  6) 다국어/UX — t()의 빈 문자열 처리, PC 툴팁 title, 김프 토스트,
     10분 100배 기록판 결과, 레이더 일부 스캔 지연 안내

네트워크·브라우저는 쓰지 않는다. 서버 문구는 app 모듈을 직접 불러 확인하고,
프런트엔드는 index.html 소스의 해당 판단·문구가 들어 있는지 확인한다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

_TMP = tempfile.mkdtemp(prefix="qa1218-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ["PRO_ACCESS_CODES"] = "PRO-TEST-CODE"
os.environ["PUBLIC_URL"] = "https://example.test"

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
A = importlib.import_module("app")

with open(os.path.join(REPO, "index.html"), encoding="utf-8") as _f:
    HTML = _f.read()

HANGUL = re.compile(r"[\uac00-\ud7a3]")


def _fn_block(src, name, size=1600):
    i = src.index("function %s(" % name)
    return src[i:i + size]


class AlertLangTest(unittest.TestCase):
    """[심각 C] 언어별 알림 문구 — 한글 이름·'1시간봉'·옛 브랜드 제거."""

    base = {"market": "BTCUSDT", "tf": "1h", "firedAt": 1760000000, "lastCheck": 1760000000}

    def test_lang_name_crypto_and_stock(self):
        self.assertEqual(A._lang_name("BTCUSDT", "ko"), "비트코인")
        self.assertEqual(A._lang_name("BTCUSDT", "en"), "BTC")
        self.assertEqual(A._lang_name("BTCUSDT", "ja"), "BTC")
        self.assertEqual(A._lang_name("BTCUSDT", "tw"), "BTC")
        self.assertEqual(A._lang_name("BTCUSDT", "es"), "BTC")
        self.assertEqual(A._lang_name("AAPL", "en"), "Apple")
        self.assertEqual(A._lang_name("AAPL", "ja"), "アップル")
        self.assertEqual(A._lang_name("AAPL", "tw"), "蘋果")
        self.assertEqual(A._lang_name("AAPL", "es"), "Apple")
        self.assertEqual(A._lang_name("AAPL", "ko"), "애플")

    def test_cond_rsi_localized(self):
        a = {"kind": "rsi", "threshold": 30, "direction": "below", **self.base}
        self.assertIn("비트코인 1시간봉 RSI(14) 28.4", A._alert_cond_message(a, 28.4, "ko"))
        en = A._alert_cond_message(a, 28.4, "en")
        self.assertIn("BTC 1h bar RSI(14) 28.4", en)
        self.assertIsNone(HANGUL.search(en))
        ja = A._alert_cond_message(a, 28.4, "ja")
        self.assertIn("BTC 1時間足 RSI(14) 28.4", ja)
        self.assertIsNone(HANGUL.search(ja))
        tw = A._alert_cond_message(a, 28.4, "tw")
        self.assertIn("BTC 1 小時K線 RSI(14) 28.4", tw)
        self.assertIsNone(HANGUL.search(tw))
        es = A._alert_cond_message(a, 28.4, "es")
        self.assertIn("BTC 1 h · velas RSI(14) 28.4", es)
        self.assertIsNone(HANGUL.search(es))

    def test_cond_vol_and_kimp_localized(self):
        vol = {"kind": "vol", "threshold": 3, "direction": "above", **self.base}
        en = A._alert_cond_message(vol, 4.2, "en")
        self.assertIn("BTC 1h bar volume ×4.20", en)
        self.assertIn("≥ 3.0×", en)
        self.assertIsNone(HANGUL.search(en))
        ja = A._alert_cond_message(vol, 4.2, "ja")
        self.assertIn("BTC 1時間足 出来高", ja)
        self.assertIn("≥ 3.0倍", ja)
        self.assertIsNone(HANGUL.search(ja))
        kimp = {"kind": "kimp", "threshold": 3, "direction": "above", **self.base}
        en_k = A._alert_cond_message(kimp, 3.21, "en")
        self.assertIn("BTC (BTCUSDT) premium +3.21%", en_k)
        self.assertIsNone(HANGUL.search(en_k))
        ja_k = A._alert_cond_message(kimp, 3.21, "ja")
        self.assertIn("BTC +3.21%", ja_k)
        self.assertIsNone(HANGUL.search(ja_k))

    def test_line_alert_localized(self):
        a = {"kind": "hline", "targetPrice": 45000, "direction": "above", **self.base}
        en = A._alert_message(a, 45100, 45000, True, "en")
        self.assertIn("BTC (BTCUSDT) horizontal line 45,000.00 crossed", en)
        self.assertIn("Now 45,100.00 · 1h bar", en)
        self.assertIsNone(HANGUL.search(en))
        ja = A._alert_message(a, 45100, 45000, True, "ja")
        self.assertIn("BTC 水平線", ja)
        self.assertIn("1時間足", ja)
        self.assertIsNone(HANGUL.search(ja))
        tw = A._alert_message(a, 45100, 45000, True, "tw")
        self.assertIn("BTC（BTCUSDT）水平線", tw)
        self.assertIsNone(HANGUL.search(tw))
        es = A._alert_message(a, 45100, 45000, True, "es")
        self.assertIn("BTC (BTCUSDT) línea horizontal", es)
        self.assertIsNone(HANGUL.search(es))
        ko = A._alert_message(a, 45100, 45000, True, "ko")
        self.assertIn("비트코인 수평선", ko)

    def test_allcoin_localized(self):
        alert = {"kind": "allcoin", "windowSec": 900, "threshold": 3, "direction": "both",
                 "cooldownSec": 900, "firedAt": 1760000000}
        hits = [{"m": "BTCUSDT", "base": "BTC", "name": "비트코인", "p": 90000, "ch": -3.5,
                 "side": "down"}]
        en = A._allcoin_message(alert, hits, "en")
        self.assertIn("· 📉 BTC -3.50%", en)
        self.assertIsNone(HANGUL.search(en))
        ja = A._allcoin_message(alert, hits, "ja")
        self.assertIsNone(HANGUL.search(ja))
        tw = A._allcoin_message(alert, hits, "tw")
        self.assertIsNone(HANGUL.search(tw))
        es = A._allcoin_message(alert, hits, "es")
        self.assertIsNone(HANGUL.search(es))
        ko = A._allcoin_message(alert, hits, "ko")
        self.assertIn("비트코인 -3.50%", ko)

    def test_korean_headers_use_chartping_brand(self):
        cases = [
            ({"kind": "kimp", "threshold": 3, "direction": "above", **self.base}, 3.0, "🔔 차트핑 김프 알림"),
            ({"kind": "rsi", "threshold": 30, "direction": "below", **self.base}, 28.0, "🔔 차트핑 RSI 알림"),
            ({"kind": "vol", "threshold": 3, "direction": "above", **self.base}, 4.0, "🔔 차트핑 거래대금 급증 알림"),
        ]
        for a, v, head in cases:
            txt = A._alert_cond_message(a, v, "ko")
            self.assertIn(head, txt)
            self.assertNotIn("시세 차트", txt)
        line = A._alert_message({"kind": "hline", "targetPrice": 1, "direction": "above", **self.base},
                                2, 1, True, "ko")
        self.assertIn("🔔 차트핑 알림", line)
        self.assertNotIn("시세 차트", line)
        al = {"kind": "allcoin", "windowSec": 3600, "threshold": 5, "direction": "down",
              "cooldownSec": 1800, "firedAt": 1760000000}
        hits = [{"m": "UPBIT:KRW-BTC", "base": "BTC", "name": "비트코인", "p": 100, "ch": -6.0,
                 "side": "down"}]
        txt = A._allcoin_message(al, hits, "ko")
        self.assertIn("🔔 차트핑 전체 코인 급락 알림", txt)


class KimpNormalizeTest(unittest.TestCase):
    """[중요 D] 김프 알림 시장 정규화 — 비-OKX 표기도 OKX 기준으로 계산·저장."""

    CLIENT = "qa1218-client"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qa1218-kimp-")
        A.ALERTS_PATH = os.path.join(self.tmp, "alerts.json")
        A.ALERTS_LOCK_PATH = os.path.join(self.tmp, "alerts.lock")
        A.TELEGRAM_BOT_TOKEN = "123:abc"
        A.PRO_ACCESS_CODES = ()
        A._BOT_INFO.update({"at": time.time(), "username": "my_chart_bot", "enabled": True, "why": ""})
        A._alerts_update(lambda st: A._alerts_bind_client(st, self.CLIENT, "555001", "종혁"))
        self.orig = (A.fetch_usdkrw, A.fetch_upbit, A.fetch_quotes)
        A.fetch_usdkrw = lambda: {"r": 1350.0}
        A.fetch_upbit = lambda: {"u": {"BTC": {"p": 90_000_000}}}
        A.fetch_quotes = lambda: {"q": [{"m": "BTCUSDT", "p": 60_000}]}
        self.c = A.app.test_client()

    def tearDown(self):
        A.fetch_usdkrw, A.fetch_upbit, A.fetch_quotes = self.orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cond_kimp_accepts_prefixed_market(self):
        v1 = A._cond_kimp("BTCUSDT")
        v2 = A._cond_kimp("BINANCE:BTCUSDT")
        v3 = A._cond_kimp("OKX:BTCUSDT")
        self.assertIsNotNone(v1)
        self.assertAlmostEqual(v1, v2, places=9)
        self.assertAlmostEqual(v1, v3, places=9)
        self.assertIsNone(A._cond_kimp("UPBIT:KRW-BTC"))

    def test_create_kimp_normalizes_market(self):
        body = {"clientId": self.CLIENT, "chatId": "555001", "market": "BINANCE:BTCUSDT",
                "tf": "1h", "kind": "kimp", "direction": "above", "threshold": 3.0}
        r = self.c.post("/api/alerts", json=body)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["alert"]["market"], "BTCUSDT")
        saved = [a for a in A._alerts_read()["alerts"] if a["kind"] == "kimp"][0]
        self.assertEqual(saved["market"], "BTCUSDT")

    def test_create_kimp_rejects_non_usdt(self):
        body = {"clientId": self.CLIENT, "chatId": "555001", "market": "UPBIT:KRW-BTC",
                "tf": "1h", "kind": "kimp", "direction": "above", "threshold": 3.0}
        r = self.c.post("/api/alerts", json=body)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "bad_market")

    def test_frontend_kimp_market_and_label(self):
        blk = _fn_block(HTML, "alCondMarket", 600)
        self.assertIn("return base + 'USDT'", blk)
        self.assertNotIn("return /USDT$/.test(S.market) ? S.market : 'BTCUSDT'", blk)
        # 계산 기준 라벨은 서버 계산(업비트−OKX)과 일치
        self.assertIn("김프 (업비트−OKX)", HTML)
        # 현재값을 계산할 수 없으면 등록을 막는다
        self.assertIn("if (kind === 'kimp' && alCondNow('kimp') === null)", HTML)


class FrontendStaleDataTest(unittest.TestCase):
    """[심각 A·B] 종목·김프 전환 직후 이전 종목 데이터 잔존 방지."""

    def test_data_key_freshness_helpers(self):
        self.assertIn("function barsFresh() {", HTML)
        self.assertIn("function paneFresh(p) {", HTML)
        b = _fn_block(HTML, "barsFresh", 400)
        self.assertIn("S.dataKey === (S.market + '|' + S.tf)", b)
        p = _fn_block(HTML, "paneFresh", 400)
        self.assertIn("p.dataKey === (p.market + '|' + p.tf)", p)
        self.assertIn("p.loaded", p)

    def test_last_bar_close_and_header_gated(self):
        lb = _fn_block(HTML, "lastBarClose", 300)
        self.assertIn("if (!barsFresh()) return null;", lb)
        uh = _fn_block(HTML, "updateHeader", 900)
        self.assertIn("el.hdrPrice.textContent = '—'", uh)
        self.assertIn("el.hdrChg.textContent = ''", uh)
        lv = _fn_block(HTML, "legendValues", 700)
        self.assertIn("if (!n || !barsFresh())", lv)
        self.assertIn("ref.textContent = '—'", lv)

    def test_pane_heads_and_split_kimp_gated(self):
        uh = HTML.index("function updatePaneHeads()")
        seg = HTML[uh:uh + 900]
        self.assertIn("paneFresh(p) ? lastCloseOf(p) : null", seg)
        sk = _fn_block(HTML, "splitKimpRefresh", 1200)
        self.assertIn("paneFresh(pr.krw) ? lastCloseOf(pr.krw) : null", sk)
        self.assertIn("paneFresh(pr.usd) ? lastCloseOf(pr.usd) : null", sk)
        self.assertIn("김프 계산 중…", sk)

    def test_active_pane_datakey_set_on_load(self):
        i = HTML.index("S.dataKey = mkt + '|' + tf;")
        seg = HTML[i:i + 260]
        self.assertIn("reindex();", seg)
        self.assertIn("if (ap) ap.dataKey = S.dataKey;", seg)

    def test_request_timeout_and_retry(self):
        self.assertIn("var API_TIMEOUT = 12000;", HTML)
        api = _fn_block(HTML, "api", 1600)
        self.assertIn("new AbortController()", api)
        self.assertIn("AbortError", api)
        self.assertIn("요청 시간이 초과됐어요", api)
        self.assertIn("function fetchTimeout(url, ms)", HTML)
        bn = _fn_block(HTML, "bnDirectCandles", 700)
        self.assertIn("fetchTimeout(url, 8000)", bn)
        okx = _fn_block(HTML, "okxDirectCandles", 2600)
        self.assertIn("fetchTimeout(url, 6000)", okx)
        self.assertIn("var inst = okxInstId(market);", okx)
        oi = _fn_block(HTML, "okxInstId", 500)
        self.assertIn("m[1] + '-' + m[2]", oi)


class FrontendUxFixTest(unittest.TestCase):
    """[중요 E] 숏 포지션 빠른 % 버튼 + [다국어/UX 보완]."""

    def test_short_quick_percent_labels_and_colors(self):
        blk = _fn_block(HTML, "btOrderCardHTML", 1800)
        self.assertIn("var isTp = side === 'short' ? (q < 0) : (q > 0);", blk)
        self.assertIn("(isTp ? 'up' : 'dn')", blk)
        self.assertIn("t('익절 ', 'TP ', '利確 ', '止盈 ', 'TP ')", blk)
        self.assertIn("t('손절 ', 'SL ', '損切 ', '止損 ', 'SL ')", blk)
        self.assertIn(".bt-ordq.lbl button{font-size:12px;", HTML)

    def test_t_empty_english_stays_empty(self):
        t = _fn_block(HTML, "t", 1400)
        self.assertIn("(en !== undefined && en !== null) ? en : ko", t)
        self.assertNotIn("if (LANG === 'en') return en || ko;", t)

    def test_pc_tooltips_have_title_translation(self):
        for bid in ("barBattle", "barBell", "moreBattle"):
            m = re.search(r'id="%s"[^>]*>' % bid, HTML)
            self.assertIsNotNone(m, bid)
            tag = m.group(0)
            self.assertIn('data-en-attr="aria-label title"', tag)
            self.assertIn('title="', tag)

    def test_kimp_toast_localized(self):
        blk = _fn_block(HTML, "showKimpDetail", 1200)
        self.assertNotIn("toast('업비트에 없는 코인이에요')", blk)
        self.assertIn("업비트·OKX 양쪽에 있는 코인만", blk)

    def test_surv_record_result_done(self):
        blk = _fn_block(HTML, "btRecResultTx", 900)
        self.assertIn("if (r.mode === 'surv') return t('완료', 'Done'", blk)

    def test_radar_partial_scan_message(self):
        blk = _fn_block(HTML, "renderTech", 2600)
        self.assertIn("if (!d.rows.length && d.partial)", blk)
        self.assertIn("일부 스캔 지연 · 다시 시도해 주세요", blk)


if __name__ == "__main__":
    unittest.main()
