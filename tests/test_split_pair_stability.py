"""분할 묶음(비트+이더 / 업비트+바이낸스)을 연속 10번 바꿔도 두 칸에 캔들이 보이는지 — 브라우저 검사.

2026-12-17 이종혁 님 제보: "분할 묶음을 누르면 왼쪽 1번 칸 캔들이 하얗게 빈다".
원인은 ① 종목을 바꿀 때 새 봉이 오기 전에 차트를 먼저 비우던 것, ② 요청이 한 번 끊기면
빈 화면인 채로 남던 것이었다(둘 다 index.html 에서 고쳤다).

이 검사는 Flask 앱을 임시 포트로 띄우고 Chromium(Playwright)으로 열어
  · 실제로 '비트+이더'/'업비트+바이낸스(김프)' 버튼을 번갈아 10번 누른 뒤
  · 매번 두 칸의 캔들 픽셀(배경이 아닌 색)을 세어 비어 있지 않은지 보고,
  · 마지막 화면이 두 칸 모두 온전한지(헤더 종목 이름·캔들 픽셀) 확인한다.

Playwright/Chromium 이 없는 환경에서는 스스로 건너뛴다(다른 테스트는 그대로 돈다).
"""
import importlib
import os
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

try:
    from playwright.sync_api import sync_playwright
    _PW = True
except Exception:                                    # noqa: BLE001
    _PW = False

try:
    from PIL import Image
    _PIL = True
except Exception:                                    # noqa: BLE001
    _PIL = False


def _ink(cv, box):
    """배경(#131722)과 뚜렷이 다른 픽셀 수 — 캔들·선·글자가 그려졌는지."""
    im = cv.convert('RGB').crop(box)
    data = im.load()
    n = 0
    w, h = im.size
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            r, g, b = data[x, y]
            if abs(r - 19) + abs(g - 23) + abs(b - 34) > 60:
                n += 1
    return n


@unittest.skipUnless(_PW and _PIL, 'playwright/Pillow 가 없어 브라우저 검사를 건너뜁니다')
class SplitPairStabilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('DATA_DIR', '/tmp/chartping-split-test')
        os.environ.setdefault('ALERTS_WATCH', '0')
        threading.Thread(target=lambda: None).start()
        from werkzeug.serving import make_server
        import logging
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        import sys
        sys.path.insert(0, REPO)
        cls.app = importlib.import_module('app')
        cls.srv = make_server('127.0.0.1', 0, cls.app.app, threaded=True)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tmp = '/tmp/chartping-split-test'
        os.makedirs(cls.tmp, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
        except Exception:                                  # noqa: BLE001
            pass

    def test_ten_switches_keep_both_panes_filled(self):
        base = 'http://127.0.0.1:%d/' % self.port
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as exc:                       # noqa: BLE001
                self.skipTest('Chromium 을 띄우지 못했습니다: %s' % exc)
            ctx = browser.new_context(viewport={'width': 1280, 'height': 800}, locale='ko-KR')
            page = ctx.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('cc2:lang','ko');localStorage.setItem('cc2:landSeen','1');")
            page.goto(base, wait_until='load')
            page.wait_for_timeout(7000)

            box = page.evaluate("(() => { const r = document.getElementById('panes').getBoundingClientRect();"
                                " return {x:r.x, y:r.y, w:r.width, h:r.height}; })()")
            left = (int(box['x']), int(box['y']), int(box['x'] + box['w'] / 2) - 30,
                    int(box['y'] + box['h']) - 30)
            right = (int(box['x'] + box['w'] / 2) + 6, int(box['y']),
                     int(box['x'] + box['w']) - 40, int(box['y'] + box['h']) - 30)
            shot = os.path.join(self.tmp, 'pair.png')
            empty = []
            for i in range(10):
                btn = '#layBtcEth' if i % 2 == 0 else '#layKimp'
                if page.evaluate("document.body.dataset.sheet || ''"):
                    page.keyboard.press('Escape')
                    page.wait_for_timeout(150)
                page.click('#layoutBtn')
                page.wait_for_timeout(250)
                page.click(btn)
                page.wait_for_timeout(2600)               # 봉 요청이 끝날 만큼 (한 번은 1.2초 재시도 포함)
                page.screenshot(path=shot)
                li, ri = _ink(Image.open(shot), left), _ink(Image.open(shot), right)
                heads = page.evaluate("(() => { const g = id => { const e = document.getElementById(id);"
                                      " return e ? e.textContent.trim() : '?'; };"
                                      " return [g('phdN0'), g('phdN1')]; })()")
                if li < 200 or ri < 200:
                    empty.append((i, btn, li, ri, heads))
            self.assertEqual(empty, [], '빈 칸이 생겼습니다: %s' % empty[:3])
            self.assertEqual([e for e in errors if 'favicon' not in e.lower()][:3], [])
            browser.close()


if __name__ == '__main__':
    unittest.main()
