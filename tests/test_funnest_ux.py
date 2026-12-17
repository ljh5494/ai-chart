"""펀네스트(Funnel) UX 장점 3가지 + 한국어 기본 캔들 색 + 분할 묶음 안정성 — 화면 단위 검사.

2026-12-17 이종혁 님 승인("3가지 UX 장점 전부 차트핑에 적용하고 배포해 줘")과 추가 지시.

 1) 캔들 색 전환 (글로벌 ↔ 한국식)
    - 글로벌: 상승 초록 #26a69a · 하락 빨강 #ef5350 / 한국식: 상승 빨강 #f04452 · 하락 파랑 #3182f6
    - 캔들·심지·거래량 막대·MACD 히스토그램·가격 배지·등락 글자(--up/--dn)가 모두 같은 색을 쓴다
    - 분할 화면 모든 칸에 즉시 적용하고, 고른 색은 localStorage(cc2:candle)에 남는다
    - 사용자가 직접 고른 기록이 없으면 화면 언어 기본값을 따른다 — 한국어는 한국식, 나머지는 글로벌

 2) 최고·최저 자동 표기 + 작도 자석
    - 보이는 구간(visibleLogicalRange)의 최고가 봉 위 / 최저가 봉 아래에 '최고/최저 가격' 이름표
    - 작도·십자선보다 아래에 그리고, 범례·프리셋 칩·구름대 반전 이름표와 겹치지 않게 자리를 옮긴다
    - 더보기에서 켜고 끌 수 있고 기본은 켜짐(cc2:hl)
    - 자석은 툴바 🧲 버튼 + M(그리기 도중)·Alt+M, `?` 안내에도 들어간다

 3) 레이아웃 프리셋 1·2·3
    - 분할 배치·칸별 종목과 시간봉·켜 둔 지표·캔들 색을 3칸에 담고 한 번에 전환(cc2:presets)
    - 차트 위 L1 칩을 누르면 다음 번호, 빈 번호면 지금 화면이 담긴다. 배치 창의 1·2·3·저장·초기화도 있다
    - 화면이 바뀌면 지금 번호에 자동 저장하고, 처음 접속이면 1번이 자동으로 담긴다

 4) 분할 묶음(비트+이더 / 업비트+바이낸스) — 1번 칸이 하얗게 비던 것
    - 종목을 바꿀 때 이전 캔들은 새 봉이 올 때까지 남기고(clearChart(keepBars)), 지표·마커만 뗀다
    - 요청이 한 번 끊기면 1.2초 뒤 저절로 한 번 더 받고, 두 번 다 실패하면 그때 비우고 알린다
    (묶음을 10번 바꿔도 모든 칸에 캔들이 보이는지는 tests/test_split_pair_stability.py 가 브라우저로 확인한다.)
"""
import re
import unittest

from test_split_bugfix import INDEX, body, read

HANGUL = re.compile('[\uac00-\ud7a3]')


def t_first_arg_ranges(src):
    """t( 의 첫 번째 인자 구간 — 그 안의 한글은 4·5번째 인자로 번체·스페인어가 함께 간다."""
    out = []
    for m in re.finditer(r"\bt\(", src):
        i, depth, start = m.end(), 1, m.end()
        while i < len(src) and depth:
            c = src[i]
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
            elif c == ',' and depth == 1:
                out.append((start, i))
                break
            elif c in '\'"':
                q = c
                i += 1
                while i < len(src):
                    if src[i] == '\\':
                        i += 2
                        continue
                    if src[i] == q:
                        break
                    i += 1
            i += 1
    return out


class CandleSchemeTest(unittest.TestCase):
    """캔들 색 두 벌과 전환."""

    def setUp(self):
        self.html = read(INDEX)

    def test_scheme_constants(self):
        b = body(self.html, 'candleColors') and self.html
        self.assertIn("global: { up: '#26a69a', dn: '#ef5350'", b)
        self.assertIn("korean: { up: '#f04452', dn: '#3182f6'", b)
        self.assertIn("var UP = CANDLE_SCHEMES.global.up, DN = CANDLE_SCHEMES.global.dn", b)

    def test_storage_key_and_toggle(self):
        self.assertIn("var CANDLEK = 'cc2:candle';", self.html)
        self.assertIn('function applyCandleScheme(', self.html)
        self.assertIn('function toggleCandleScheme()', self.html)
        self.assertIn("LSset(CANDLEK, S.candle)", self.html)
        # 버튼 두 곳(상단 아이콘 · 더보기 줄)이 같은 토글을 부른다
        self.assertIn("if (el.candleBtn) el.candleBtn.addEventListener('click'", self.html)
        self.assertIn("if (el.moreCandle) el.moreCandle.addEventListener('click'", self.html)
        self.assertIn('toggleCandleScheme();', self.html)

    def test_volume_and_macd_follow_scheme(self):
        # 거래량 막대 색은 데이터에 색이 박히므로 hexA(UP/DN) 로 칠하고, 색을 바꿀 때 지표를 다시 그린다
        self.assertIn("color: c.close >= c.open ? hexA(UP, .42) : hexA(DN, .42)", self.html)
        self.assertIn('color: hv >= 0 ? A_UP : A_DN', self.html)
        b = body(self.html, 'applyCandleScheme')
        self.assertIn('applyIndicators()', b)
        self.assertIn('paneDrawInds(p, true)', b)      # 고르지 않은 칸의 거래량도 다시
        self.assertIn('paintCandleSeries()', b)

    def test_all_panes_get_new_candle_colors(self):
        b = body(self.html, 'paintCandleSeries')
        self.assertIn('upColor: c.up, downColor: c.dn, wickUpColor: c.up, wickDownColor: c.dn', b)
        self.assertIn('(SPL.pane || []).forEach', b)     # 분할 화면 모든 칸
        self.assertIn('set(candleSeries)', b)

    def test_change_percent_text_follows_scheme(self):
        # 등락률 글자색(--up/--dn)도 캔들 색을 따른다 — 한국식이면 오르는 값이 빨갛다
        b = body(self.html, 'applyCandleCss')
        self.assertIn("r.setProperty('--up'", b)
        self.assertIn("r.setProperty('--dn'", b)
        self.assertIn('c.upL : c.up', b)
        self.assertIn('c.dnL : c.dn', b)
        # 테마를 바꿔도 다시 계산한다
        self.assertIn('applyCandleCss()', body(self.html, 'applyTheme'))

    def test_default_follows_language(self):
        b = body(self.html, 'defaultCandleScheme')
        self.assertIn("isKo() ? 'korean' : 'global'", b)
        boot = body(self.html, 'boot')
        self.assertIn('S.candle = candleManual() || defaultCandleScheme();', boot)
        self.assertIn('setCandlePalette(S.candle);', boot)
        # 언어를 바꾸면(직접 고른 기록이 없을 때) 그 언어 기본값을 따라간다
        self.assertIn('candleFollowLang();', body(self.html, 'applyLang'))
        self.assertIn('if (candleManual()) { refreshCandleUI(); return; }', body(self.html, 'candleFollowLang'))

    def test_manual_choice_is_not_overwritten_by_language(self):
        b = body(self.html, 'applyCandleScheme')
        self.assertIn('if (followLang) localStorage.removeItem(CANDLEK); else LSset(CANDLEK, S.candle);', b)

    def test_ui_swatch_and_rows(self):
        self.assertIn('id="candleBtn"', self.html)
        self.assertIn('id="candleSwUp"', self.html)
        self.assertIn('id="candleSwDn"', self.html)
        self.assertIn('id="moreCandle"', self.html)
        self.assertIn('id="moreCandleV"', self.html)
        sw = body(self.html, 'paintCandleSwatch')
        self.assertIn("el.candleSwUp.setAttribute('fill', c.up)", sw)
        self.assertIn("el.candleSwDn.setAttribute('fill', c.dn)", sw)
        b = body(self.html, 'refreshCandleUI')
        self.assertIn('paintCandleSwatch();', b)     # 라벨을 다시 그릴 때 스와치도 같이
        self.assertIn("el.moreCandleV.textContent = nm", b)
        # 좁은 폰에서는 ⋯ 메뉴로 쓰고, 넓은 화면에서만 상단 아이콘을 보인다
        mq = self.html[self.html.index('@media (max-width:430px)'):]
        self.assertIn('#candleBtn{display:none;}', mq[:mq.index('\n  }') + 4])


class HighLowAndMagnetTest(unittest.TestCase):
    """최고·최저 표기와 자석 모드."""

    def setUp(self):
        self.html = read(INDEX)

    def test_high_low_uses_visible_range(self):
        b = body(self.html, 'drawHighLow')
        self.assertIn('paneRange(charts.price)', b)          # 보이는 구간(visibleLogicalRange)
        self.assertIn('if (!hi || b.high > hi.high) hi = b;', b)
        self.assertIn('if (!lo || b.low < lo.low) lo = b;', b)
        self.assertIn('pxText(S.market, price)', b)
        self.assertIn('t(\'최고 \'', b)
        self.assertIn('t(\'최저 \'', b)

    def test_labels_drawn_under_drawings(self):
        b = body(self.html, 'draw')
        self.assertLess(b.index('drawIchiSignals()'), b.index('drawHighLow(sigBoxes)'))
        self.assertLess(b.index('drawHighLow(sigBoxes)'), b.index('drawOne(S.draws[i])'))
        self.assertLess(b.index('drawHighLow(sigBoxes)'), b.index('drawBadge()'))

    def test_labels_avoid_legend_chip_and_ichimoku(self):
        b = body(self.html, 'drawHighLow')
        self.assertIn('legendBoxInPlot()', b)
        self.assertIn('presetChipBox()', b)
        self.assertIn('ichiLabelClash(', b)
        self.assertIn('function legendBoxInPlot()', self.html)
        self.assertIn('function presetChipBox()', self.html)

    def test_toggle_default_on(self):
        self.assertIn("S.hl = LSget('cc2:hl', true) !== false;", body(self.html, 'boot'))
        self.assertIn('function setHighLow(on, silent)', self.html)
        self.assertIn("LSset('cc2:hl', S.hl)", body(self.html, 'setHighLow'))
        self.assertIn('id="moreHL"', self.html)
        self.assertIn("if (el.moreHL) el.moreHL.addEventListener('click'", self.html)
        b = body(self.html, 'refreshHlUI')
        self.assertIn("el.moreHLV.textContent = S.hl ? 'ON' : 'OFF'", b)

    def test_magnet_shortcuts(self):
        self.assertIn('id="magnetBtn"', self.html)                    # 툴바 🧲 (기존)
        kb = body(self.html, 'shortcutKey')
        self.assertIn("if (L1 === 'm') { ev.preventDefault(); toggleFlag('magnet'); return; }", kb)
        self.assertIn("(key === 'm' || key === 'M') && S.tool && S.tool !== 'cursor'", kb)
        self.assertIn("toggleFlag('magnet');", kb)

    def test_shortcut_guide_lists_magnet_and_presets(self):
        b = body(self.html, 'renderShortcutModal')
        self.assertIn("kbRow(['M', 'Alt + M']", b)
        self.assertIn("kbRow(['Alt + 1', 'Alt + 2', 'Alt + 3']", b)


class LayoutPresetTest(unittest.TestCase):
    """레이아웃 프리셋 1·2·3."""

    def setUp(self):
        self.html = read(INDEX)

    def test_storage_and_shape(self):
        self.assertIn("var PREK = 'cc2:presets';", self.html)
        b = body(self.html, 'presetSnapshot')
        self.assertIn('n: n, candle: candleScheme(), panes: panes', b)
        self.assertIn('presetInds(inds)', b)
        params = self.html[self.html.index('var PRE_PARAMS = ['):]
        params = params[:params.index('];') + 2]
        for key in ("'length'", "'fast'", "'tenkan'", "'upper'"):
            self.assertIn(key, params)
        self.assertIn('PRE_PARAMS.forEach', body(self.html, 'presetInds'))

    def test_first_visit_seeds_slot_one(self):
        b = body(self.html, 'presetInit')
        self.assertIn('if (!PRE.slots[1] || !PRE.slots[1].panes', b)
        self.assertIn('presetStore(1)', b)
        self.assertIn('presetInit();', body(self.html, 'boot'))

    def test_apply_restores_layout_panes_indicators_colors(self):
        b = body(self.html, 'presetApply')
        self.assertIn("applyCandleScheme(s.candle, true, !candleManual())", b)
        self.assertIn('splitSet(want >= 2, true, want >= 2 ? want : 2)', b)
        self.assertIn('indsParse(p0.inds)', b)
        self.assertIn('paneClear(p)', b)
        self.assertIn('paneLoad(p, false)', b)
        self.assertIn('refreshPresetUI()', b)
        # 빈 번호를 누르면 지금 화면이 담긴다
        self.assertIn('if (!s || !s.panes || !s.panes.length) {', b)
        self.assertIn('presetStore(k);', b)

    def test_autosave_on_changes(self):
        self.assertIn('try { presetTouch(); } catch (e) {}', body(self.html, 'splitSave'))
        self.assertIn('try { presetTouch(); } catch (e) {}', body(self.html, 'saveInds'))
        self.assertIn('presetTouch();', body(self.html, 'applyCandleScheme'))
        self.assertIn('presetTouch();', body(self.html, 'setHighLow'))
        b = body(self.html, 'presetTouch')
        self.assertIn('if (!PRE.ready || Date.now() < PRE.until) return;', b)
        self.assertIn('presetStore(PRE.cur);', b)

    def test_ui_chip_and_sheet(self):
        self.assertIn('id="preCycle"', self.html)
        self.assertIn('id="preCycleN"', self.html)
        self.assertIn('id="layPreSeg"', self.html)
        self.assertIn('id="layPreSave"', self.html)
        self.assertIn('id="layPreReset"', self.html)
        b = body(self.html, 'refreshPresetUI')
        self.assertIn("el.preCycleN.textContent = String(PRE.cur)", b)
        self.assertIn("b.setAttribute('title', presetTitle(k))", b)
        # 누를 때마다 1 → 2 → 3 → 1
        self.assertIn('presetApply(PRE.cur >= 3 ? 1 : PRE.cur + 1)', self.html)
        # 더블클릭·오른쪽 클릭은 지금 화면을 그 번호에 덮어쓴다
        self.assertIn("b.addEventListener('dblclick'", body(self.html, 'bindPresetChips'))
        self.assertIn("b.addEventListener('contextmenu'", body(self.html, 'bindPresetChips'))

    def test_alt_digits_switch_presets(self):
        kb = body(self.html, 'shortcutKey')
        self.assertIn('presetApply(altD)', kb)
        ad = body(self.html, 'kbAltDigit')
        self.assertIn("if (/^Digit[1-9]$/.test(c)) return Number(c.charAt(5));", ad)


class SplitPairBlankFixTest(unittest.TestCase):
    """분할 묶음을 바꿀 때 1번 칸이 하얗게 비던 것."""

    def setUp(self):
        self.html = read(INDEX)

    def test_clear_chart_can_keep_old_candles(self):
        pc = body(self.html, 'paneClear')
        self.assertIn('function paneClear(p, keepBars)', self.html)
        self.assertIn('if (!keepBars) {', pc)
        self.assertIn('p.series.setData([])', pc)
        self.assertIn('function clearChart(keepBars)', self.html)
        # 종목을 바꿀 때(고른 칸·다른 칸 모두) 이전 캔들을 남긴다
        self.assertIn('clearChart(true);', body(self.html, 'setMarket'))
        self.assertIn('paneClear(p, true);', body(self.html, 'paneSetMarket'))

    def test_failed_request_retries_once(self):
        b = body(self.html, 'loadSeries')
        self.assertIn('function loadSeries(keepView, isRetry)', self.html)
        self.assertIn('if (!isRetry) {', b)
        self.assertIn('LS_RETRY = setTimeout(', b)
        self.assertIn('loadSeries(keepView, true)', b)
        self.assertIn('paneClear(apx);', b)                   # 두 번 다 실패하면 그때 비운다
        pl = body(self.html, 'paneLoad')
        self.assertIn('function paneLoad(p, keepView, isRetry)', self.html)
        self.assertIn('paneLoad(p, keepView, true)', pl)
        self.assertIn('paneClear(p);', pl)

    def test_split_pair_does_not_clear_pane_zero_data(self):
        b = body(self.html, 'splitPair')
        self.assertNotIn('S.candles = [];', b)
        self.assertIn("setMarket('BTCUSDT')", b)
        self.assertIn("paneSetMarket(1, 'ETHUSDT', tf)", b)


class NewStringsI18nTest(unittest.TestCase):
    """새 문구는 다섯 언어(KO·EN·JA·TW·ES)를 모두 갖는다 — t() 다섯 번째 인자."""

    CANDS = ['refreshCandleUI', 'candleSchemeName', 'applyCandleScheme', 'refreshHlUI', 'setHighLow',
             'drawHighLow', 'presetTitle', 'presetApply', 'presetReset', 'presetRestore', 'refreshPresetUI']

    def setUp(self):
        self.html = read(INDEX)

    def test_every_new_t_call_has_five_arguments(self):
        bad = []
        for fn in self.CANDS:
            src = body(self.html, fn)
            for m in re.finditer(r"\bt\(\s*'", src):
                # t( ... ) 인자 개수 — 문자열 안의 쉼표는 세지 않는다
                i, depth, args = m.start() + 2, 1, 1
                while i < len(src) and depth:
                    c = src[i]
                    if c == '(':
                        depth += 1
                    elif c == ')':
                        depth -= 1
                    elif c == ',' and depth == 1:
                        args += 1
                    elif c in '\'"':
                        q = c
                        i += 1
                        while i < len(src):
                            if src[i] == '\\':
                                i += 2
                                continue
                            if src[i] == q:
                                break
                            i += 1
                    i += 1
                if args < 5:
                    bad.append((fn, src[m.start():m.start() + 40]))
        self.assertEqual(bad[:6], [], '다섯 언어가 빠진 t() 호출: %s' % bad[:6])

    def test_no_hardcoded_korean_in_new_renderers(self):
        zh = {}
        i = self.html.index('var ZH = {')
        j = self.html.index('};  // ← ZH 끝', i)
        for line in self.html[i:j].split('\n'):
            m = re.match(r"\s*('(?:[^'\\]|\\.)*')\s*:\s*('(?:[^'\\]|\\.)*')", line)
            if m:
                zh[eval(m.group(1))] = eval(m.group(2))
        bad = []
        for fn in ('refreshCandleUI', 'refreshHlUI', 'refreshPresetUI'):
            src = body(self.html, fn)
            ranges = t_first_arg_ranges(src)
            for m in re.finditer(r"'((?:[^'\\]|\\.)*)'", src):
                s = m.group(1)
                if not HANGUL.search(s) or s in zh:
                    continue
                # t('한글', ...) 의 첫 인자라면 번체/스페인어가 4·5번째 인자로 간다 — 통과
                if any(a <= m.start() and m.end() <= b for a, b in ranges):
                    continue
                bad.append((fn, s[:30]))
        self.assertEqual(bad[:5], [], '번체로 안 바뀌는 한글 문구: %s' % bad[:5])


if __name__ == '__main__':
    unittest.main()
