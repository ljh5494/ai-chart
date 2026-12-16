"""종목 서랍 주식·지수 시세 누락 수정 검증(2026-12-16).

고친 버그:
  loadAllQuotes() 가 모든 시세 묶음(OKX·다른 거래소·주식 24개씩)을 Promise.all 로 묶고
  전부 성공해야만 applyQuotes 를 불렀다. 단 하나라도 reject 되면 catch 가 전부 버려
  서랍의 주식·지수가 '—' 로 남고 '시세 N종 불러오는 중' 에서 멈췄다.

이 파일은 index.html 의 실제 함수 본문을 잘라 확인한다(화면 없이 도는 단위 검사).
"""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, '..', 'index.html')
WEB_INDEX = os.path.join(HERE, '..', '..', '..', 'web-chart', 'index.html')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class WatchQuotesIncrementalTest(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def body(self, fn_name):
        """`function 이름(...) {` 부터 짝이 맞는 닫는 중괄호까지."""
        i = self.html.index('function ' + fn_name + '(')
        j = self.html.index('{', self.html.index(')', i))
        depth = 0
        for k in range(j, len(self.html)):
            if self.html[k] == '{':
                depth += 1
            elif self.html[k] == '}':
                depth -= 1
                if depth == 0:
                    return self.html[j:k + 1]
        self.fail('function %s not balanced' % fn_name)

    # ── 1. 묶음마다 도착하는 대로 반영 ──────────────────────
    def test_quote_chunk_applies_each_job_and_swallows_only_its_own_failure(self):
        chunk = self.body('quoteChunk')
        self.assertIn('applyQuotes(data)', chunk)
        self.assertIn('catch', chunk)
        self.assertIn('return null', chunk)
        # 오래된 세대의 응답은 반영하지 않는다
        self.assertIn('gen !== S.seqQuotes', chunk)

    def test_load_all_quotes_no_longer_waits_for_all_and_drops_all_on_one_failure(self):
        fn = self.body('loadAllQuotes')
        self.assertNotIn('Promise.all(jobs).then(function (res)', fn)
        self.assertNotIn('res.forEach', fn)
        # 모든 job 을 quoteChunk 로 감싸 Promise.all 한다(개별 job 의 성공·실패가 서로를 막지 않음)
        self.assertIn('jobs.map(function (job) { return quoteChunk(job, gen); })', fn)
        self.assertIn('Promise.all(chunks)', fn)
        # 주식 목록은 rowList(S.stocks 포함)에서 빠짐없이 모은다
        self.assertIn('rowList().map(function (r) { return r.m; }).filter(function (m) { return !isCrypto(m); })', fn)
        # 24개씩 분할 요청은 그대로
        self.assertIn('ci += 24', fn)
        self.assertIn('api/stock-tickers?markets=', fn)
        # 끝나면 잠금 해제
        self.assertIn('S.allBusy = null', fn)
        self.assertIn('S.allTs = Date.now()', fn)

    def test_load_tab_quotes_uses_quote_chunk_for_crypto_and_every_stock_batch(self):
        fn = self.body('loadTabQuotes')
        self.assertNotIn('.then(applyQuotes)', fn)
        self.assertNotIn('Promise.all(jobs).catch(function () {})', fn)
        self.assertIn('jobs.map(function (job) { return quoteChunk(job); })', fn)
        self.assertIn('ci += 24', fn)
        self.assertIn('api/stock-tickers?markets=', fn)
        # 전체(ALL) 탭에서도 !isCrypto 종목을 코인 120개 제한과 무관하게 따로 모은다
        self.assertIn('crypto = list.filter(isCrypto).slice(0, 120), stocks = list.filter(function (m) { return !isCrypto(m); })', fn)
        self.assertIn('refreshWatchLive()', fn)

    def test_load_quotes_and_load_quotes_for_are_per_job_safe(self):
        for name in ('loadQuotes', 'loadQuotesFor'):
            fn = self.body(name)
            self.assertIn('quoteChunk(job)', fn)
            self.assertNotIn('.then(applyQuotes)', fn)

    # ── 2. 서랍 실시간 갱신 ─────────────────────────────────
    def test_apply_quotes_refreshes_open_sheet_live(self):
        fn = self.body('applyQuotes')
        self.assertIn('refreshWatchLive()', fn)
        self.assertNotIn("updateWatchQuotes();", fn)

    def test_refresh_watch_live_updates_values_and_rerenders_for_value_sorts(self):
        fn = self.body('refreshWatchLive')
        self.assertIn("document.body.dataset.sheet !== 'sheet-watch'", fn)
        self.assertIn("L.watch.sort === 'chg' || L.watch.sort === 'vol'", fn)
        self.assertIn('renderWatch()', fn)
        self.assertIn('updateWatchQuotes()', fn)

    def test_watch_load_note_counts_missing_quotes_and_updates_sub(self):
        upd = self.body('updateWatchQuotes')
        self.assertIn('watchLoadNote()', upd)
        self.assertIn('el.wSub.textContent', upd)
        note = self.body('watchLoadNote')
        self.assertIn('!S.quotes[r.m]', note)
        self.assertIn('불러오는 중', note)

    # ── 3. 배포본 동기화 ────────────────────────────────────
    def test_web_chart_copy_matches(self):
        if not os.path.exists(WEB_INDEX):
            self.skipTest('web-chart 사본 없음')
        self.assertEqual(read(WEB_INDEX), self.html, 'web-chart/index.html 이 원본과 다릅니다')


if __name__ == '__main__':
    unittest.main()
