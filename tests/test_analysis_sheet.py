"""📊 분석 · 뉴스 · 내자산 시트 (2026-12-25) 회귀 테스트.

사용자가 승인한 시안(downloads/mockups-2026-12-25/01~03):
  · 차트 바 바로 아래 슬림 3버튼(#anStrip: 분석 · 뉴스 · 내자산) → #sheet-analysis 가 그 탭으로 열린다
  · 분석 탭: 과매수·과매도 게이지(실제 RSI 14) · 공포·탐욕 지수 · 펀딩비 · 핵심 가격대 · 한 줄 정리 · CTA 2개
  · 뉴스 탭: /api/news (limit=10) · 관련 기사 우선 · 새로고침 · 새 창 원문
  · 내자산 탭: localStorage(cc2:portfolio)에만 저장(서버 전송·API 키 없음) · 평가금액/손익/배분 ·
              평단선 토글(cc2:analysisEntryLine) · 추가/수정/삭제
  · 5개 언어(ko/en/ja/zh-TW/es) · XSS 이스케이프 · 다크/라이트 CSS
  · 탭 좌우 스와이프 전환(2026-12-25): #anBody 터치(passive) · |dx| ≥ 48 & |dx| > |dy| × 1.4 ·
              입력창/삭제 버튼 제외 · 양 끝 멈춤 · 방향 슬라이드 페이드 + prefers-reduced-motion · ←/→ 키

서버 테스트는 requests.get 을 갈아 끼워 네트워크를 부르지 않는다.

    python3 -m pytest tests/test_analysis_sheet.py -q
"""
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

try:
    import quickjs
except Exception:                                       # pragma: no cover
    quickjs = None

_TMP = tempfile.mkdtemp(prefix="analysis-sheet-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ["ALERTS_BACKUP"] = "0"
os.environ.setdefault("PUBLIC_URL", "https://example.test")
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "index.html")
WEB_INDEX = os.path.join(ROOT, "..", "..", "web-chart", "index.html")
sys.path.insert(0, ROOT)
A = importlib.import_module("app")


def read(path):
    with open(path, encoding="utf-8") as fp:
        return fp.read()


HTML = read(INDEX)


def body(name):
    """index.html 안의 `function name(...) { ... }` 본문(중괄호 균형)."""
    i = HTML.index("function " + name + "(")
    j = HTML.index("{", i)
    depth = 0
    for k in range(j, len(HTML)):
        if HTML[k] == "{":
            depth += 1
        elif HTML[k] == "}":
            depth -= 1
            if depth == 0:
                return HTML[i:k + 1]
    raise AssertionError("함수 끝을 찾지 못했습니다: " + name)


def an_const(name):
    i = HTML.index("var " + name + " = ")
    j = HTML.index(";\n", i)
    return HTML[i:j + 1]


# --------------------------------------------------------------------------- 화면 구조
class AnalysisMarkupTest(unittest.TestCase):
    def test_strip_sits_between_footer_and_safefoot(self):
        self.assertIn('class="anstrip" id="anStrip"', HTML)
        self.assertLess(HTML.index("</footer>"), HTML.index('id="anStrip"'))
        self.assertLess(HTML.index('id="anStrip"'), HTML.index('class="safefoot" id="safeFoot"'))
        # 안심 한 줄과 .safecta 사이에는 다른 화면 요소가 없다(기존 구조 보존)
        self.assertLess(HTML.index('class="safefoot" id="safeFoot"'), HTML.index('<div class="safecta" id="safeCta">'))
        seg = HTML[HTML.index('id="anStrip"'):]
        seg = seg[:seg.index("</nav>")]
        for tab in ("analysis", "news", "portfolio"):
            self.assertIn('data-antab="%s"' % tab, seg)
        for w in ("분석", "뉴스", "내자산"):
            self.assertIn(">" + w + "<", seg)
        for w in ("Analysis", "News", "My assets"):
            self.assertIn('data-en="%s"' % w, seg)
        for w in ("分析", "ニュース", "マイ資産"):
            self.assertIn('data-ja="%s"' % w, seg)
        # 기존 6아이콘 .btools 는 그대로 — 그 안에 새 버튼을 끼워 넣지 않는다
        bt = HTML[HTML.index('class="bpill btools"'):]
        bt = bt[:bt.index("</div>")]
        self.assertEqual(bt.count('class="bic'), 6)
        self.assertNotIn("anbtn", bt)

    def test_strip_css_slim_and_wide_centered(self):
        self.assertIn(".anstrip{flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:5px 8px 4px;", HTML)
        self.assertIn(".anstrip .anbtn{flex:1 1 0;min-width:0;height:30px;", HTML)
        self.assertIn("html[data-wide] .anstrip{justify-content:center;}", HTML)

    def test_sheet_structure(self):
        self.assertIn('<div class="sheet an" id="sheet-analysis">', HTML)
        seg = HTML[HTML.index('id="sheet-analysis"'):]
        seg = seg[:seg.index("<!-- 가격 알림")]
        self.assertIn('class="grab"', seg)
        self.assertIn("data-close", seg)
        self.assertIn('id="anSym"', seg)
        self.assertIn('id="anSub"', seg)
        self.assertIn('id="anTabs"', seg)
        self.assertIn('id="anBody"', seg)
        self.assertIn('id="anFoot" hidden', seg)
        self.assertIn('id="anAlertBtn"', seg)
        self.assertIn('id="anAskBtn"', seg)
        for tab in ("analysis", "news", "portfolio"):
            self.assertIn('data-antab="%s"' % tab, seg)
        # 시트 탭 버튼 static 문구의 번체·스페인어 사전
        self.assertIn("'분석': '分析'", HTML)
        self.assertIn("'분석': 'Análisis'", HTML)
        self.assertIn("'내자산': '我的資產'", HTML)
        self.assertIn("'내자산': 'Mis activos'", HTML)
        self.assertIn("'AI에게 더 묻기': '再問 AI'", HTML)
        self.assertIn("'AI에게 더 묻기': 'Preguntar más a la IA'", HTML)

    def test_sheet_closes_with_others_and_swipes(self):
        cs = body("closeSheets")
        self.assertIn("'sheet-analysis'", cs)
        # .sheet 이므로 initSheetSwipe 가 자동으로 붙는다(별도 목록 없음)
        self.assertIn("document.querySelectorAll('.sheet')", body("initSheetSwipe"))

    def test_sheet_css_dark_light(self):
        for css in (
            "#sheet-analysis{max-height:calc(88vh - var(--kb));}",
            ".an-card{background:rgba(255,255,255,.022);border:1px solid var(--line);border-radius:14px;",
            'html[data-theme="light"] .an-card{background:#fff;}',
            ".an-gbar{position:relative;height:10px;border-radius:999px;",
            ".an-gdot{position:absolute;top:50%;width:18px;height:18px;",
            ".an-2col{display:grid;grid-template-columns:1fr 1fr;gap:10px;",
            ".an-news.rel{border-color:rgba(41,98,255,.55);",
            ".an-trust{",
            ".an-alloc{display:flex;height:8px;",
            ".an-form{",
        ):
            self.assertIn(css, HTML)
        self.assertIn('html[data-theme="light"] .an-trust{color:#046b52;', HTML)
        self.assertIn('html[data-theme="light"] .an-news .an-src{color:#1f56e0;}', HTML)
        self.assertIn("html[data-wide] .an-body{padding:0 16px 12px;}", HTML)

    def test_applylang_and_theme_rerender_open_sheet(self):
        al = body("applyLang")
        self.assertIn("if (document.body.dataset.sheet === 'sheet-analysis') renderAnalysis();", al)
        at = body("applyTheme")
        self.assertIn("renderAnalysis()", at)

    def test_boot_binds_module(self):
        bt = body("boot")
        self.assertIn("anPflLoad()", bt)
        self.assertIn("anBind()", bt)


# --------------------------------------------------------------------------- 로직(소스 표식)
class AnalysisLogicTest(unittest.TestCase):
    def test_gauge_uses_live_rsi(self):
        ad = body("anData")
        self.assertIn("anRsi14(closes)", ad)
        self.assertIn("window.CCAuto.emaLast(closes, 20)", ad)
        self.assertIn("window.CCAuto.emaLast(closes, 60)", ad)
        rsi = body("anRsi14")
        self.assertIn("rsiArr(closes, 14)", rsi)
        g = body("anGaugeHtml")
        self.assertIn("anRsiZone(d.rsi)", g)
        self.assertIn("class=\"an-gbar\"", g)
        self.assertIn("class=\"an-gdot ", g)
        self.assertIn("과매수", g)
        self.assertIn("과매도", g)
        self.assertIn("Overbought", g)
        self.assertIn("Sobrecompra", g)
        self.assertIn("買われすぎ", g)
        self.assertIn("超買", g)

    def test_levels_from_autodraw_or_recent_high_low(self):
        lv = body("anLevels")
        self.assertIn("AUTO.on && window.CCAuto", lv)
        self.assertIn("autoCompute()", lv)
        self.assertIn("window.CCAuto.plan(r, AUTO)", lv)
        self.assertIn("n - 60", lv)
        self.assertIn("out.basis = 'auto'", lv)
        self.assertIn("out.basis = 'hl'", lv)
        hl = body("anLevelsHtml")
        for w in ("자동작도 기준", "최근 60봉 고가·저가 기준", "1차 저항선", "1차 지지선", "이평 배열", "EMA20 > EMA60"):
            self.assertIn(w, hl)
        self.assertIn("d.kp", hl)
        self.assertIn("김프", hl)

    def test_fear_greed_crypto_vs_stock_temperature(self):
        tc_ = body("anTwoColHtml")
        self.assertIn("api('api/fear-greed'", body("anLoadFng"))
        self.assertIn("anLoadFng(false)", tc_)
        self.assertIn("anFngLabel(f.prev)", tc_)
        self.assertIn("anChartTemp(d)", tc_)
        # 주식·지수는 코인 공포·탐욕이 아니라 차트 온도라고 밝힌다
        self.assertIn("차트 온도", tc_)
        self.assertIn("공포·탐욕 아님", tc_)
        self.assertIn("not crypto F&G", tc_)
        self.assertIn("주식·지수·금·환율은 펀딩비가 없어요", tc_)
        temp = body("anChartTemp")
        self.assertIn("d.rsi", temp)
        self.assertIn("d.ema20 > d.ema60 ? 12 : -12", temp)

    def test_funding_reuses_market_pulse_then_symbol_endpoint(self):
        pf = body("anPulseFunding")
        self.assertIn("(p.long || []).concat(p.short || [])", pf)
        gf = body("anGetFunding")
        self.assertIn("anPulseFunding(base)", gf)
        self.assertIn("state: 'loading', need: base", gf)
        lf = body("anLoadFunding")
        self.assertIn("api('api/funding?symbol='", lf)
        self.assertIn("j.available && j.row", lf)
        self.assertIn("anKickPulse()", body("anAnalysisHtml"))
        self.assertIn("loadPulse(false)", body("anKickPulse"))
        self.assertIn("fundingTag(ann)", body("anTwoColHtml"))
        self.assertIn("롱 우세", body("anTwoColHtml"))
        self.assertIn("숏 우세", body("anTwoColHtml"))

    def test_transient_failures_auto_retry(self):
        # 첫 로드의 일시 실패(fng_warming·502)로 '—'가 굳지 않게 잠시 뒤 다시 묻는다
        lf = body("anLoadFng")
        self.assertIn("function fngRetry(j)", lf)
        self.assertIn("(AN.fngTry || 0) >= 3", lf)
        self.assertIn("anLoadFng(true)", lf)
        self.assertIn("fng_warming", lf)
        lfn = body("anLoadFunding")
        self.assertIn("function schedule(ms)", lfn)
        self.assertIn("tries >= 2", lfn)
        self.assertIn("AN.ftimer[base]", lfn)

    def test_summary_is_rule_based_and_disclaimed(self):
        st = body("anSummaryText")
        for w in ("RSI ", "EMA20", "overbought — chasing here is risky", "매수 지시", "추격 매수는 부담스러운 자리예요", "買われすぎ圏です", "超買區間", "sobrecompra"):
            if w == "매수 지시":
                self.assertNotIn(w, st)
                continue
            self.assertIn(w, st)
        sm = body("anSummaryHtml")
        self.assertIn("투자 권유 아님", sm)
        self.assertIn("Not investment advice", sm)
        self.assertIn("投資勧誘ではありません", sm)
        self.assertIn("非投資建議", sm)
        self.assertIn("No es asesoramiento", sm)
        # 목표가·수익 보장 표현이 없다
        for bad in ("목표가", "수익 보장", "guaranteed", "확정 수익"):
            self.assertNotIn(bad, st)
            self.assertNotIn(bad, sm)

    def test_ctas_prefill_alert_and_open_ai(self):
        pf = body("anPaintFoot")
        self.assertIn("b.__anPrice = lv.p", pf)
        self.assertIn("돌파 알림", pf)
        bind = body("anBind")
        self.assertIn("openAlertSheet(null, p)", bind)
        ask = body("anAskAI")
        self.assertIn("A.tab = 'chat'", ask)
        self.assertIn("openAi()", ask)
        self.assertIn("el.aiInput.value = q", ask)
        self.assertIn("S.market", ask)


# --------------------------------------------------------------------------- 탭 좌우 스와이프
class AnalysisSwipeTest(unittest.TestCase):
    def test_body_touch_listeners_are_passive(self):
        bs = body("anBindSwipe")
        self.assertIn("var body = $('anBody');", bs)
        for ev in ("touchstart", "touchmove", "touchend", "touchcancel"):
            self.assertIn("body.addEventListener('" + ev + "'", bs)
        # 세로 스크롤을 막지 않도록 터치 리스너는 모두 passive
        self.assertEqual(bs.count("{ passive: true }"), 4)
        self.assertNotIn("passive: false", bs)
        self.assertNotIn("preventDefault", bs)
        self.assertIn("anBindSwipe();", body("anBind"))
        self.assertIn("body.__anSwipeBound", bs)

    def test_threshold_and_direction_guard(self):
        self.assertIn("var AN_SW_DX = 48;", HTML)
        self.assertIn("var AN_SW_RATIO = 1.4;", HTML)
        self.assertIn("var AN_TABS_ORDER = ['analysis', 'news', 'portfolio'];", HTML)
        ok = body("anSwipeOk")
        self.assertIn("Math.abs(dx) >= AN_SW_DX", ok)
        self.assertIn("Math.abs(dx) > Math.abs(dy) * AN_SW_RATIO", ok)
        bs = body("anBindSwipe")
        self.assertIn("if (!anSwipeOk(dx, dy)) return;", bs)
        # 왼쪽으로 밀면(dx<0) 다음 탭, 오른쪽으로 밀면(dx>0) 이전 탭
        self.assertIn("anSwipeGo(dx < 0 ? 1 : -1)", bs)

    def test_swipe_stops_at_ends_and_reuses_anTab(self):
        tg = body("anSwipeTarget")
        self.assertIn("AN_TABS_ORDER.indexOf(AN.tab)", tg)
        self.assertIn("AN_TABS_ORDER[i + (dir > 0 ? 1 : -1)] || ''", tg)
        go = body("anSwipeGo")
        self.assertIn("if (!to) return false;", go)
        self.assertIn("anTab(to);", go)              # 탭 버튼 클릭과 같은 전환 함수
        self.assertNotIn("openSheet", go)
        # 활성 탭 표시·스크롤 초기화·지연 로드/새로고침은 기존 경로 그대로
        self.assertIn("anOnOpen();", body("anTab"))
        ra = body("renderAnalysis")
        self.assertIn("var top = (prevTab === AN.tab) ? body.scrollTop : 0;", ra)
        self.assertIn("tabs[i].classList.toggle('on', on);", ra)

    def test_input_and_control_exclusion(self):
        i = HTML.index("var AN_SW_IGNORE = ")
        seg = HTML[i:HTML.index(";", i)]
        for sel in ("input", "textarea", "select", "[contenteditable]", "button.an-del", '[data-an-act="pfl-del"]', ".an-gbar", "[data-no-swipe]"):
            self.assertIn(sel, seg)
        bs = body("anBindSwipe")
        self.assertIn("tg.closest(AN_SW_IGNORE)", bs)
        self.assertIn("if (document.body.dataset.sheet !== 'sheet-analysis') return;", bs)
        self.assertIn("if (!ev.touches || ev.touches.length !== 1) return;", bs)   # 두 손가락(확대)은 그대로
        self.assertIn("ev.target", bs)

    def test_slide_animation_css_and_reduced_motion(self):
        for css in (
            "#anBody.an-swipe-l{animation:anSwipeL .2s ease-out;}",
            "#anBody.an-swipe-r{animation:anSwipeR .2s ease-out;}",
            "@keyframes anSwipeL{0%{opacity:.35;transform:translateX(24px);}100%{opacity:1;transform:translateX(0);}}",
            "@keyframes anSwipeR{0%{opacity:.35;transform:translateX(-24px);}100%{opacity:1;transform:translateX(0);}}",
            "@media (prefers-reduced-motion:reduce){ #anBody.an-swipe-l,#anBody.an-swipe-r{animation:none;} }",
        ):
            self.assertIn(css, HTML)
        ra = body("renderAnalysis")
        self.assertIn("body.classList.add(ni > oi ? 'an-swipe-l' : 'an-swipe-r');", ra)
        self.assertIn("clearTimeout(AN.swTimer);", ra)
        self.assertIn("}, 240);", ra)
        self.assertIn("swTimer: 0", HTML)

    def test_keyboard_arrows_on_tab_bar(self):
        ab = body("anBind")
        self.assertIn("ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight'", ab)
        self.assertIn("anSwipeGo(ev.key === 'ArrowRight' ? 1 : -1)", ab)
        self.assertIn("tabs.querySelector('[data-antab=\"" + "' + AN.tab + '" + "\"]')", ab)
        # 탭 클릭 전환은 그대로 동작한다
        self.assertIn("anTab(b.getAttribute('data-antab'));", ab)


class NewsTabLogicTest(unittest.TestCase):
    def test_news_reuses_api_and_escapes(self):
        ln = body("anLoadNews")
        self.assertIn("api('api/news?market=' + encodeURIComponent(m) + '&symbol=' + encodeURIComponent(base) + '&limit=10')", ln)
        html = body("anNewsHtml")
        self.assertIn("관련 기사 우선 정렬", html)
        self.assertIn("data-an-act=\"news-refresh\"", html)
        self.assertIn("an-relbadge", html)
        self.assertIn("it.rel", html)
        self.assertIn("esc(base)", html)
        self.assertIn("esc(srcLabel(it.s))", html)
        self.assertIn("esc(it.t)", html)
        self.assertIn("esc(safe)", html)
        self.assertIn("/^https?:\\/\\//i.test(u)", html)
        self.assertIn('target="_blank" rel="noopener"', html)
        self.assertIn("원문 보기", html)
        self.assertIn("Read original", html)
        self.assertIn("原文を見る", html)
        self.assertIn("查看原文", html)
        self.assertIn("Ver original", html)
        # 오류·빈 목록 상태와 다시 시도
        self.assertIn("뉴스를 불러오지 못했어요", html)
        self.assertIn("지금은 이 종목 관련 기사가 없어요.", html)
        self.assertIn("다시 시도", html)

    def test_relative_time_five_languages(self):
        ag = body("anAgo")
        for w in ("분 전", "m ago", "分前", "分鐘前", "hace ", "시간 전", "시간 전"):
            self.assertIn(w, ag)


class PortfolioTabLogicTest(unittest.TestCase):
    def test_local_only_storage_no_server_upload(self):
        self.assertIn("var AN_PFL_KEY = 'cc2:portfolio';", HTML)
        self.assertIn("var AN_LINE_KEY = 'cc2:analysisEntryLine';", HTML)
        ld = body("anPflLoad")
        self.assertIn("LSget(AN_PFL_KEY, [])", ld)
        sv = body("anPflSave")
        self.assertIn("LSset(AN_PFL_KEY, AN.pfl)", sv)
        self.assertNotIn("api(", sv)
        self.assertNotIn("fetch(", sv)
        # 보유 종목을 서버로 보내는 POST/PUT 이 코드 어디에도 없다
        self.assertNotIn("cc2:portfolio", body("anLoadPflQuotes"))
        for fn in ("anPflCalc", "anFormSave", "anFormDelete", "anToggleEntry", "anPflHtml"):
            self.assertNotIn("method: 'POST'", body(fn))
        self.assertNotIn("method:'POST'", body("anPflHtml"))
        # 읽기 전용 시세 조회는 기존 엔드포인트만 GET 으로
        q = body("anLoadPflQuotes")
        self.assertIn("api('api/tickers?markets='", q)
        self.assertIn("api('api/stock-tickers?markets='", q)

    def test_quote_retry_when_a_symbol_is_missing(self):
        # 일시 지연·시간 초과로 한 종목 시세가 비면 4초 뒤 최대 3번까지 다시 묻는다(라이브 502 대비)
        q = body("anLoadPflQuotes")
        self.assertIn("var miss = AN.pfl.some(", q)
        self.assertIn("(AN.qTry || 0) < 3", q)
        self.assertIn("}, 4000);", q)
        html = body("anPflHtml")
        self.assertIn("불러오는 중…", html)
        self.assertIn("시세 없음", html)

    def test_trust_banner_five_languages(self):
        html = body("anPflHtml")
        self.assertIn("내 폰/PC 브라우저에만 저장 · 서버 전송 / API 키 없음", html)
        self.assertIn("Saved only in this browser · nothing sent to a server · no API key", html)
        self.assertIn("この端末のブラウザにのみ保存 · サーバー送信 / APIキーなし", html)
        self.assertIn("僅保存在你的手機／電腦瀏覽器 · 不會傳到伺服器 · 不用 API 金鑰", html)
        self.assertIn("Se guarda solo en tu navegador · nada se envía al servidor · sin clave API", html)
        self.assertIn('class="an-trust"', html)

    def test_valuation_pnl_allocation(self):
        calc = body("anPflCalc")
        self.assertIn("anKrwPer(ccy)", calc)
        self.assertIn("anKimpFor(h.sym)", calc)
        self.assertIn("pnlPct", calc)
        html = body("anPflHtml")
        self.assertIn("총 평가금액 (실시간 시세 반영)", html)
        self.assertIn("평가손익 ", html)
        self.assertIn("anShortMoney", html)
        self.assertIn("class=\"an-alloc\"", html)
        self.assertIn("class=\"an-legend\"", html)
        self.assertIn('data-an-act="pfl-open"', html)
        self.assertIn('data-an-act="pfl-edit"', html)
        self.assertIn('data-an-act="pfl-line"', html)
        self.assertIn('data-an-act="pfl-add"', html)
        self.assertIn("차트에 내 평단선 표시", html)
        self.assertIn("Show my avg line on chart", html)
        self.assertIn("チャートに平均線を表示", html)
        self.assertIn("在圖表顯示均價線", html)
        self.assertIn("Mostrar mi línea de media", html)
        self.assertIn("아직 저장한 종목이 없어요", html)
        self.assertIn("No assets saved yet", html)

    def test_row_click_switches_chart(self):
        os_ = body("anOpenSym")
        self.assertIn("validSymbol(sym)", os_)
        self.assertIn("setMarket(sym)", os_)
        self.assertIn("closeSheets()", os_)
        self.assertIn("rememberStock(sym", os_)

    def test_entry_line_toggle_draws_dashed_price_line(self):
        sl = body("anSyncEntryLine")
        self.assertIn("createPriceLine({", sl)
        self.assertIn("LWC.LineStyle.Dashed", sl)
        self.assertIn("axisLabelVisible: true", sl)
        self.assertIn("AN.entry ? anHoldingFor(S.market) : null", sl)
        self.assertIn("removePriceLine(AN.line)", sl)
        tg = body("anToggleEntry")
        self.assertIn("LSset(AN_LINE_KEY, AN.entry)", tg)
        self.assertIn("anSyncEntryLine()", body("draw"))
        self.assertIn("anSyncEntryLine", HTML[HTML.index("function draw()"):HTML.index("function draw()") + 600])

    def test_add_edit_delete_form_validation(self):
        fh = body("anFormHtml")
        self.assertIn('id="anSymInput"', fh)
        self.assertIn('id="anQtyInput"', fh)
        self.assertIn('id="anAvgInput"', fh)
        self.assertIn('id="anSug"', fh)
        self.assertIn('inputmode="decimal"', fh)
        self.assertIn('data-an-act="pfl-save"', fh)
        self.assertIn('data-an-act="pfl-cancel"', fh)
        self.assertIn('data-an-act="pfl-del"', fh)
        self.assertIn("validSymbol(symU)", fh)
        sv = body("anFormSave")
        self.assertIn("!(qty > 0)", sv)
        self.assertIn("!(avg > 0)", sv)
        self.assertIn("!validSymbol(sym)", sv)
        self.assertIn("anPflSave()", sv)
        dl = body("anFormDelete")
        self.assertIn("AN.pfl.filter", dl)
        self.assertIn("anPflSave()", dl)
        self.assertIn("api('api/search?q='", body("anFormSearch"))

    def test_five_language_strings_in_portfolio(self):
        html = body("anPflHtml") + body("anFormHtml")
        for w in ("종목 추가", "Add asset", "銘柄を追加", "新增標的", "Añadir activo",
                  "수정", "Edit", "編集", "編輯", "Editar",
                  "삭제", "Delete", "削除", "刪除", "Eliminar",
                  "저장", "Save", "保存", "儲存", "Guardar"):
            self.assertIn(w, html)


# --------------------------------------------------------------------------- 실행(quickjs)
@unittest.skipUnless(quickjs, "quickjs 없음")
class AnalysisRuntimeTest(unittest.TestCase):
    def _ctx(self, extra=""):
        ctx = quickjs.Context()
        ctx.eval(
            "function num(v){return (v===null||v===undefined||isNaN(v))?null:Number(v);}"
            "function clamp(v,a,b){return v<a?a:(v>b?b:v);}"
            "function esc(s){return String(s===null||s===undefined?'':s)"
            ".replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')"
            ".replace(/\\\"/g,'&quot;').replace(/'/g,'&#39;');}"
            + an_const("AN_CCY_SYM") + "\n"
            + body("groupNum") + body("trimZero") + body("anGroup") + body("anDecs") + body("anMoney")
            + body("anKrwText") + body("anShortMoney") + body("anQty") + body("anFrFmt")
            + body("anPflSanitize") + body("anAgo")
            + "var LANG='ko'; function t(ko,en,ja,zh,es){return ko;}"
            + "function validSymbol(m){return /^[A-Z0-9]{1,12}(USDT|USDC)$/.test(m)||/\\.KS$/.test(m)||/^[A-Z]{1,5}$/.test(m);}"
            + extra
        )
        return ctx

    def test_esc_blocks_html_injection(self):
        ctx = self._ctx()
        out = ctx.eval("esc('<img src=x onerror=alert(1)>\"&\\'')")
        self.assertEqual(out, "&lt;img src=x onerror=alert(1)&gt;&quot;&amp;&#39;")

    def test_portfolio_sanitize_rejects_bad_and_duplicates(self):
        ctx = self._ctx()
        raw = json.dumps([
            {"sym": "BTCUSDT", "qty": 0.14, "avg": 43500},
            {"sym": "BTCUSDT", "qty": 1, "avg": 1},
            {"sym": "005930.KS", "qty": 50, "avg": 65260},
            {"sym": "NVDA", "qty": 0, "avg": 100},
            {"sym": "ETHUSDT", "qty": 2.3, "avg": -5},
            {"sym": "<script>", "qty": 1, "avg": 1},
            "junk",
        ])
        out = json.loads(ctx.eval("JSON.stringify(anPflSanitize(%s))" % raw))
        self.assertEqual([r["sym"] for r in out], ["BTCUSDT", "005930.KS"])
        self.assertAlmostEqual(out[0]["qty"], 0.14)
        self.assertAlmostEqual(out[1]["avg"], 65260)

    def test_money_and_kmoney_formats(self):
        ctx = self._ctx()
        self.assertEqual(ctx.eval("anKrwText(18420000)"), "₩18,420,000")
        self.assertEqual(ctx.eval("anMoney(43500,'USD')"), "$43,500")
        self.assertEqual(ctx.eval("anMoney(65260,'KRW')"), "₩65,260")
        self.assertEqual(ctx.eval("anMoney(0.14,'USD')"), "$0.14")
        self.assertEqual(ctx.eval("anShortMoney(2030000,'KRW')"), "₩2.0M")
        self.assertEqual(ctx.eval("anShortMoney(-947000,'KRW')"), "−₩947k")
        self.assertEqual(ctx.eval("anFrFmt(0.018)"), "+0.018%")
        self.assertEqual(ctx.eval("anFrFmt(-0.0026)"), "−0.0026%")

    def test_ago_relative_time(self):
        ctx = self._ctx()
        now = int(time.time())
        ctx.eval("var NOW = %d;" % now)
        self.assertEqual(ctx.eval("anAgo(NOW-23*60)"), "23분 전")
        self.assertEqual(ctx.eval("anAgo(NOW-3600*2)"), "2시간 전")
        self.assertEqual(ctx.eval("anAgo(NOW-86400*3)"), "3일 전")
        self.assertEqual(ctx.eval("anAgo(NOW-10)"), "방금")


@unittest.skipUnless(quickjs, "quickjs 없음")
class AnalysisSwipeRuntimeTest(unittest.TestCase):
    def _ctx(self):
        ctx = quickjs.Context()
        ctx.eval(
            "var AN = {tab: 'analysis'};"
            + an_const("AN_TABS_ORDER") + "\n"
            + an_const("AN_SW_DX") + "\n"
            + an_const("AN_SW_RATIO") + "\n"
            + body("anSwipeTarget") + body("anSwipeOk")
        )
        return ctx

    def test_direction_order_and_stop_at_ends(self):
        ctx = self._ctx()
        ctx.eval("AN.tab = 'analysis'")
        self.assertEqual(ctx.eval("anSwipeTarget(1)"), "news")
        self.assertEqual(ctx.eval("anSwipeTarget(-1)"), "")          # 처음에서 이전 없음
        ctx.eval("AN.tab = 'news'")
        self.assertEqual(ctx.eval("anSwipeTarget(1)"), "portfolio")
        self.assertEqual(ctx.eval("anSwipeTarget(-1)"), "analysis")
        ctx.eval("AN.tab = 'portfolio'")
        self.assertEqual(ctx.eval("anSwipeTarget(1)"), "")           # 끝에서 다음 없음(돌지 않음)
        self.assertEqual(ctx.eval("anSwipeTarget(-1)"), "news")

    def test_threshold_and_axis_ratio(self):
        ctx = self._ctx()
        # 48px 미만은 넘기지 않는다
        self.assertFalse(ctx.eval("anSwipeOk(-47, 0)"))
        self.assertTrue(ctx.eval("anSwipeOk(-48, 0)"))
        self.assertTrue(ctx.eval("anSwipeOk(48, 0)"))
        # 세로 이동이 크면(|dx| <= |dy| * 1.4) 세로 스크롤로 본다
        self.assertFalse(ctx.eval("anSwipeOk(-60, 43)"))   # 60 <= 60.2
        self.assertTrue(ctx.eval("anSwipeOk(-60, 42)"))    # 60 > 58.8
        self.assertFalse(ctx.eval("anSwipeOk(-40, -20)"))
        self.assertTrue(ctx.eval("anSwipeOk(-80, -20)"))


# --------------------------------------------------------------------------- 서버: /api/fear-greed
class _Res:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload
        self.text = ""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP %s" % self.status_code)

    def json(self):
        return self._payload


def _fng_payload(v_today=42, v_yest=38):
    return {"data": [
        {"value": str(v_today), "value_classification": "Fear", "timestamp": "1798156800"},
        {"value": str(v_yest), "value_classification": "Extreme Fear", "timestamp": "1798070400"},
    ]}


class FearGreedEndpointTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()
        self._orig_get = A.requests.get
        self.calls = []
        with A._FNG2_LOCK:
            A._FNG2.update({"v": None, "t": 0.0, "busy": False, "fail": 0.0})
        self._orig_refresh = A._fng2_refresh_async

    def tearDown(self):
        A.requests.get = self._orig_get
        A._fng2_refresh_async = self._orig_refresh
        with A._FNG2_LOCK:
            A._FNG2.update({"v": None, "t": 0.0, "busy": False, "fail": 0.0})

    def _mock(self, mode="ok", payload=None):
        calls = self.calls

        def fake(url, **kw):
            calls.append(url)
            if mode == "ok":
                return _Res(200, payload if payload is not None else _fng_payload())
            raise RuntimeError("network down")
        A.requests.get = fake

    def test_fresh_fetch_shape_and_cache(self):
        self._mock("ok")
        r = self.c.get("/api/fear-greed")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertTrue(d["ok"] and d["available"])
        self.assertEqual(d["score"], 42)
        self.assertEqual(d["label"], "Fear")
        self.assertEqual(d["ko"], "공포")
        self.assertEqual(d["ja"], "恐怖")
        self.assertEqual(d["tw"], "恐懼")
        self.assertEqual(d["es"], "Miedo")
        self.assertEqual(d["prev"]["score"], 38)
        self.assertEqual(d["delta"], 4)
        self.assertFalse(d["cached"])
        # 두 번째 호출은 인메모리 캐시 — 외부 호출 없음
        r2 = self.c.get("/api/fear-greed")
        d2 = r2.get_json()
        self.assertTrue(d2["cached"])
        self.assertEqual(d2["score"], 42)
        self.assertEqual(len(self.calls), 1)
        # limit=2 로 오늘+어제를 함께 받는다
        self.assertIn("limit=2", self.calls[0])

    def test_missing_yesterday_has_no_delta(self):
        self._mock("ok", {"data": [{"value": "61", "value_classification": "Greed", "timestamp": "1798156800"}]})
        d = self.c.get("/api/fear-greed").get_json()
        self.assertTrue(d["available"])
        self.assertEqual(d["score"], 61)
        self.assertNotIn("prev", d)
        self.assertNotIn("delta", d)

    def test_stale_cache_served_and_refresh_spawned(self):
        self._mock("ok")
        self.c.get("/api/fear-greed")
        spawned = []
        A._fng2_refresh_async = lambda: spawned.append(1)
        with A._FNG2_LOCK:
            A._FNG2["t"] = time.time() - (A.FNG2_TTL + 5)
        d = self.c.get("/api/fear-greed").get_json()
        self.assertTrue(d["available"])
        self.assertTrue(d["stale"])
        self.assertTrue(d["cached"])
        self.assertEqual(spawned, [1])
        # 뒤에서 새로 받아 t 가 갱신되면 신선한 값으로 돌려준다
        with A._FNG2_LOCK:
            A._FNG2["t"] = time.time()
        d2 = self.c.get("/api/fear-greed").get_json()
        self.assertFalse(d2["stale"])

    def test_failure_without_cache_is_200_available_false_never_502(self):
        self._mock("fail")
        r = self.c.get("/api/fear-greed")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertTrue(d["ok"])
        self.assertFalse(d["available"])
        self.assertEqual(len(self.calls), 1)
        # 실패 직후엔 쿨다운 — 외부 호출을 되풀이하지 않는다
        d2 = self.c.get("/api/fear-greed").get_json()
        self.assertFalse(d2["available"])
        self.assertEqual(len(self.calls), 1)

    def test_force_refresh_refetches(self):
        self._mock("ok")
        self.c.get("/api/fear-greed")
        self._mock("ok", _fng_payload(55, 42))
        d = self.c.get("/api/fear-greed?force=1").get_json()
        self.assertEqual(d["score"], 55)
        self.assertFalse(d["cached"])
        self.assertEqual(len(self.calls), 2)

    def test_force_failure_falls_back_to_last_value(self):
        self._mock("ok")
        self.c.get("/api/fear-greed")
        self._mock("fail")
        d = self.c.get("/api/fear-greed?force=1").get_json()
        self.assertTrue(d["available"])
        self.assertTrue(d["stale"])
        self.assertEqual(d["score"], 42)

    def test_route_registered(self):
        rules = {r.rule for r in A.app.url_map.iter_rules()}
        self.assertIn("/api/fear-greed", rules)
        self.assertIn("/api/funding", rules)


# --------------------------------------------------------------------------- 서버: /api/funding
class FundingEndpointTest(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()
        with A._FUND_LOCK:
            A._FUND_MEM.clear()
        self._orig_fetch = A._funding_fetch_symbol
        self._orig_ready = A._okx_bulk_ready
        self.fetches = []

    def tearDown(self):
        A._funding_fetch_symbol = self._orig_fetch
        A._okx_bulk_ready = self._orig_ready
        with A._FUND_LOCK:
            A._FUND_MEM.clear()

    def _row(self, sym):
        return {"e": sym, "m": sym + "USDT", "k": sym, "fr": 0.018, "hrs": 8.0, "ann": 19.7, "next": 1798185600, "src": "okx"}

    def test_fetch_and_cache(self):
        def fake(sym):
            self.fetches.append(sym)
            return self._row(sym)
        A._funding_fetch_symbol = fake
        r = self.c.get("/api/funding?symbol=BTCUSDT")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertTrue(d["ok"] and d["available"])
        self.assertEqual(d["symbol"], "BTC")
        self.assertAlmostEqual(d["row"]["fr"], 0.018)
        self.assertFalse(d["cached"])
        self.assertEqual(self.fetches, ["BTC"])
        d2 = self.c.get("/api/funding?symbol=btc").get_json()
        self.assertTrue(d2["cached"] and d2["available"])
        self.assertEqual(self.fetches, ["BTC"])

    def test_missing_symbol_returns_200_available_false_and_miss_cache(self):
        def fake(sym):
            self.fetches.append(sym)
            return None
        A._funding_fetch_symbol = fake
        d = self.c.get("/api/funding?symbol=NOPE").get_json()
        self.assertEqual(d["ok"], True)
        self.assertFalse(d["available"])
        # 없는 종목은 1분 동안 다시 묻지 않는다
        d2 = self.c.get("/api/funding?symbol=NOPE").get_json()
        self.assertFalse(d2["available"])
        self.assertEqual(self.fetches, ["NOPE"])

    def test_exception_returns_200_available_false(self):
        def fake(sym):
            raise RuntimeError("boom")
        A._funding_fetch_symbol = fake
        r = self.c.get("/api/funding?symbol=ETH")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertFalse(d["available"])

    def test_empty_symbol(self):
        r = self.c.get("/api/funding")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertFalse(d["available"])
        self.assertEqual(d["symbol"], "")

    def test_stale_served_with_background_refresh(self):
        A._funding_fetch_symbol = lambda sym: self._row(sym)
        self.c.get("/api/funding?symbol=SOL")
        spawned = []
        orig = A._funding_refresh_async
        A._funding_refresh_async = lambda sym: spawned.append(sym)
        try:
            with A._FUND_LOCK:
                A._FUND_MEM["SOL"]["t"] = time.time() - (A._FUND_MEM_TTL + 5)
            d = self.c.get("/api/funding?symbol=SOL").get_json()
            self.assertTrue(d["available"] and d["stale"] and d["cached"])
            self.assertEqual(spawned, ["SOL"])
        finally:
            A._funding_refresh_async = orig

    def test_symbol_normalizer(self):
        self.assertEqual(A._funding_symbol("BTCUSDT"), "BTC")
        self.assertEqual(A._funding_symbol(" eth "), "ETH")
        self.assertEqual(A._funding_symbol("BTCUSDC"), "BTC")
        self.assertEqual(A._funding_symbol("nvidia"), "NVIDIA")
        self.assertEqual(A._funding_symbol(""), "")


# --------------------------------------------------------------------------- 동기화
class SyncTest(unittest.TestCase):
    def test_web_chart_copy_is_in_sync(self):
        if not os.path.isfile(WEB_INDEX):
            self.skipTest("web-chart copy 없음")
        self.assertEqual(read(WEB_INDEX), HTML)

    def test_app_copy_is_in_sync(self):
        web_app = os.path.join(os.path.dirname(WEB_INDEX), "app.py")
        if not os.path.isfile(web_app):
            self.skipTest("web-chart copy 없음")
        self.assertEqual(read(web_app), read(os.path.join(ROOT, "app.py")))


if __name__ == "__main__":
    unittest.main()
