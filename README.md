# AI Chart — a free live chart for crypto, stocks & FX

**▶ Live demo: <https://aichartping.com/?r=github>** — open it in a browser. No signup, no install, no wallet connection, no indicator limit. All of the source is in this repository, so you can check exactly what the page does before you use it.

![AI Chart in action — switching between six exchanges, Elliott wave main/alternative scenarios, the Telegram alert sheet and the 10-second market pulse](docs/ai-chart-demo.gif)

*The 16-second clip above is a real session on the live site: the OKX → Upbit (₩) exchange switch, the Elliott wave main ① / alternative ② scenarios and the Telegram alert and market-pulse sheets. Still frame: [`docs/ai-chart-demo-poster.png`](docs/ai-chart-demo-poster.png).*

![AI Chart — BTCUSDT 4h chart with Fibonacci, R:R box and live Kimchi premium](docs/screenshot.png)

It is one Flask app (`app.py` + `index.html`) that serves a fast dark chart with no indicator limit and
answers its own price, indicator and news calls from public APIs (OKX for crypto, Yahoo Finance for
everything else). No account, no subscription, no wallet connection.

- **Unlimited indicators (12 built-in)** — price overlay: SMA, EMA, Bollinger Bands, Volume, **VWAP** (volume-weighted average price, resets each UTC day by default), **Supertrend** (ATR 10 × 3.0, up/down trend drawn in the theme's up/down colours) and Ichimoku (with the Kumo cloud and cloud-reversal signals: a ▲/▼ marker where the future cloud flips 陽/陰 while the candle still sits on the other side); lower panels: RSI, MACD, **Stoch RSI** (14/14/3/3 with 20/50/80 dashed lines and a 20~80 band), **ATR** (Wilder 14) and **OBV** (on-balance volume). Every indicator has its own settings (period, multiplier, colour, line width) and all are calculated in the browser — add as many as you like.
- **Unlimited drawings** — trend lines, rays, horizontal lines, parallel channels, rectangles, Fibonacci retracement, long/short risk-reward boxes, brushes, highlighter, text. A magnet (🧲 / `M`) snaps them to the nearest candle's open, high, low or close, and the visible range's highest and lowest price are tagged on the chart.
- **Red-up or green-up candles** — one tap flips between the global scheme (green up, red down) and the Korean one (red up, blue down): candles, wicks, volume, MACD and every up/down figure follow it. Korean screens start red-up, others green-up.
- **Layout presets 1·2·3** — keep the split layout, each chart's symbol and timeframe, the indicators you have on and the candle colours in three slots (the `L1` chip at the top right steps through them) and bring a whole screen back in one tap.
- **Any market, any of six exchanges** — the same coin on **OKX, Binance, Upbit (₩), Bithumb (₩), Bitget or Coinbase ($)**: tap the exchange
  badge next to the symbol and the chart switches to that exchange's own candles, times and prices (805 OKX pairs plus ~5,000 markets across the six).
  US / Korean / Japanese stocks, indices (`^N225`, `^GSPC`…), gold and FX come from Yahoo Finance; Japanese names and `¥` prices are localized.
- **Alerts that outlive the tab** — the server watches your lines every 30 s and pushes a Telegram message when price touches or crosses them, even with the site closed. Condition alerts cover the kimchi premium (%), RSI(14) and volume surges (×N of the 20-bar average). Two alerts free, no account.
- **One-tap chart image** — the 🔗 share sheet renders the candles, volume, indicators and your drawings into one PNG with a small site watermark; on a phone it goes straight into the native share sheet (KakaoTalk etc.).
- **AI on the chart** — ask in plain language and it draws support/resistance or an entry/stop/target box, or explains the current setup (Google Gemini 3.x, with a built-in fallback when no key is set).
- **Log scale, light/dark theme, PWA install, `EN / 한국어 / 日本語` UI** — language follows the browser and the AI answers in the same language.

> Hosted on Render's free tier: after 15 minutes with no visitors the instance sleeps, so the first load
> can take 20–30 seconds. A free uptime pinger on `/healthz` keeps it warm.

---

## 시세 차트 · AI 코인·주식 분석 — 독립 웹 서버 배포판


코인(OKX) + 미국·한국·일본 주식·지수·금·환율(Yahoo Finance) 시세를 한 화면에서 보는 차트 사이트입니다.
지표는 개수 제한 없이 **12종** — 본판: SMA·EMA·볼린저밴드·거래량·**VWAP**·**Supertrend**·**일목균형표(一目均衡表, 구름대 포함)**, 하단 패널: RSI·MACD·**Stoch RSI**·**ATR**·**OBV** 를 켜고 끄며 씁니다(전부 브라우저에서 계산 — 서버 부하 없음).
- **VWAP** — HLC3(고·저·종 평균)을 거래량으로 가중한 누적 평균가. 기본은 UTC 일자(00:00)가 바뀔 때마다 새로 누적하고, 설정에서 일자 리셋을 끄면 차트 처음부터 누적합니다. 두께(1~4px)·색 설정.
- **Supertrend** — ATR(기간 10) × 배수(3.0) 밴드로 추세를 따라가는 추세선. 상승 구간은 테마 상승색, 하락 구간은 하락색(한국식/글로벌 캔들 색을 따름)으로 그려집니다. 기간·배수 설정.
- **Stoch RSI** — RSI(14)를 다시 스토캐스틱(14)으로 돌린 0~100 오실레이터. %K(3)·%D(3) 두 선, 80/50/20 점선과 20~80 밴드.
- **ATR** — Wilder 평활 True Range(기본 14). 현재값·십자선 추적.
- **OBV** — 종가가 오르면 거래량을 더하고 내리면 빼는 누적 거래량(축약 표기).
- 지표 목록(fx 시트)은 **본판 지표 / 하단 패널**로 나눠 보여 주고, 추가 피커에서도 두 분류로 고를 수 있습니다.
일목균형표에는 **구름대 반전 시그널**이 붙습니다 — 미래 구름대(선행스팬 A·B)가 양운↔음운으로 뒤집히는 자리에서 캔들이 아직 반대편(구름대 아래/기준선 아래, 위/기준선 위)에 있으면 캔들 아래 초록 ▲ · 위 빨강 ▼ 로 표시합니다(지표 설정에서 끌 수 있습니다).
일본 주식(`7203.T` 등 `.T` 심볼)과 닛케이225(`^N225`)는 엔(`¥`) 단위로 표시됩니다.
원본은 Pickle 미니앱 `mini-apps/coin-chart/` 이고, 이 저장소(`ljh5494/ai-chart`)는 **아무나 접속할 수 있는 일반 웹 서버**에
올리도록 복제·수정한 패키지입니다. 미니앱 쪽 파일은 이 패키지와 무관하게 그대로입니다.

**저장소:** <https://github.com/ljh5494/ai-chart> — 앱 파일이 저장소 **루트**에 있습니다.

## 구성

```
ai-chart/   (저장소 루트)
  app.py                                        Flask 서버 + 외부 시세 API 프록시
  index.html                                    화면(차트·관심종목·레이더·AI 패널)
  draw-geom.js                                  차트 드로잉 보조 스크립트
  vendor/lightweight-charts.standalone.production.js   차트 엔진(TradingView Lightweight Charts)
  manifest.webmanifest                          PWA 매니페스트(홈 화면 앱 이름·색·아이콘)
  sw.js                                         서비스 워커 — 설치 조건용, 화면·API는 캐시하지 않음
  icon-192.png / icon-512.png                   앱 아이콘(any)
  icon-maskable-512.png                         앱 아이콘(동그랗게 잘리는 자리 대비, maskable)
  apple-touch-icon.png                          iOS 홈 화면 아이콘 180x180
  requirements.txt                              flask / requests / gunicorn
  Procfile                                      gunicorn 실행 명령
  README.md                                     이 문서
```

## 미니앱과 달라진 점

| 항목 | 미니앱(coin-chart) | 웹 배포판(web-chart) |
|---|---|---|
| 정적 파일 | Pickle 앱이 파일을 직접 읽어 표시 | `GET /`, `GET /draw-geom.js`, `GET /vendor/<파일>`, PWA(`/manifest.webmanifest`·`/sw.js`·`/icon-*.png`·`/apple-touch-icon.png`) 라우트로 서버가 내보냄 |
| 소스 노출 | 앱 내부 파일 | `app.py`·`requirements.txt`·`Procfile`·캐시 파일은 **어떤 경로로도 접근 불가**(화이트리스트 라우트만 존재, `/app.py` → 404) |
| 캐시 위치 | 앱 폴더 아래 `cache/` | `DATA_DIR`(기본 `/tmp/web_chart_cache`) 아래 `cache/` |
| 첫 데이터 | Pickle이 `window.initialData` 주입 | 브라우저가 `GET api/load` 를 직접 호출 |
| AI 키 | 방문자가 자기 키 입력 | 서버 환경변수 `GEMINI_API_KEY` 가 있으면 키 없이 바로 Gemini, 방문자가 자기 키를 넣으면 그 키 우선 |
| `prompt:` 링크 | Pickle 앱에 질문 전달 | 사이트 자체 AI 채팅으로 질문 전송 |

### 홈 화면 앱(PWA)

- **iPhone(사파리)**: 공유 → **홈 화면에 추가**. 주소창 없는 전체 화면으로 열리고, 아이콘과 이름은 `apple-touch-icon.png`·`AI Chart`.
  노치·홈바 자리는 `env(safe-area-inset-*)` 로 비워 둔다(`black-translucent` 상태바).
- **Android(Chrome)**: 메뉴 → **앱 설치**(또는 주소창의 설치 배너). 매니페스트의 `display: standalone`.
- **업데이트가 갇히지 않게**: `sw.js` 는 `install` 에서 `skipWaiting()`, `activate` 에서 `clients.claim()` 만 하고
  **화면(`/`)·API 응답은 절대 캐시하지 않는다**(`fetch` 에서 `respondWith` 를 부르지 않고 그대로 통과).
  아이콘만 네트워크 우선 + 오프라인 때 복사본. `/`·`/sw.js` 는 `Cache-Control: no-cache` 로 내보낸다.

### 언어 (KR / EN / JA)

- 상단 언어 버튼을 누르면 **KR → EN → JA → KR** 순서로 바뀝니다(`localStorage` 키 `cc2:lang`).
- 처음 온 사람은 브라우저 언어를 따라갑니다(한국어 → KR, 일본어 → JA, 그 밖 → EN).
- 화면 문구는 `index.html` 의 `JA` 사전(한국어 원문 key)과 `t(한국어, 영어, 일본어)` 로, API 응답은
  `lang` 파라미터(`ko`/`en`/`ja`)로 언어를 고릅니다. `/api/ai-chat`·`/api/ai-brief`·`/api/market-pulse` 모두 지원합니다.
- AI 작도 명령은 한국어·영어·일본어(`サポートライン`·`レジスタンス`·`利確`·`損切り`, `support`·`resistance`·`target`·`stop` 등)를 알아듣습니다.

### 여러 거래소 (OKX · Binance · Upbit · Bithumb · Bitget · Coinbase)

코인 심볼 앞에 거래소 접두어를 붙여 거래소를 고릅니다. **접두어가 없으면 지금까지처럼 OKX** 라서
예전 주소(`?symbol=BTCUSDT`)·즐겨찾기·작도 저장값이 그대로 살아 있습니다.

| 거래소 | 심볼 예 | 결제 통화 | 공개 API |
|---|---|---|---|
| OKX (기본) | `BTCUSDT` · `OKX:BTCUSDT` | USDT·USDC | `www.okx.com/api/v5` |
| Binance | `BINANCE:BTCUSDT` | USDT·USDC | `data-api.binance.vision/api/v3` (⚠️ `api.binance.com` 은 Render 미국 IP 에서 451) |
| Upbit | `UPBIT:KRW-BTC` | 원화 | `api.upbit.com/v1` |
| Bithumb | `BITHUMB:BTC_KRW` (`BITHUMB:KRW-BTC` 도 같은 것) | 원화 | `api.bithumb.com/v1` (캔들·마켓), `public/ticker/ALL_KRW` (전 종목 시세) |
| Bitget | `BITGET:BTCUSDT` | USDT·USDC | `api.bitget.com/api/v2/spot` |
| Coinbase | `COINBASE:BTC-USD` | 달러 | `api.exchange.coinbase.com` (캔들·상품), `api.coinbase.com/api/v3/brokerage` (시세) |

- **화면**: 종목 옆 거래소 배지를 누르면 그 코인을 취급하는 거래소 목록(`/api/coin`)이 열리고, 고르면 바로 그 거래소 차트로 바뀝니다.
  종목 서랍(`🪙 코인`)에는 거래소 필터 칩이 있어 거래소별 마켓 목록을 훑고 검색할 수 있습니다(목록은 `/api/markets` 로 그때그때 받습니다).
- **통화 표기**: 업비트·빗썸은 `₩`(원 단위 정수), 코인베이스는 `$`, OKX·바이낸스·비트겟은 USDT/USDC 소수 표기.
- **봉**: 1m·5m·15m·1h·4h·1d·1w 모두 거래소 자체 캔들을 그대로 씁니다(과거 봉 더 보기 포함).
  4h·1d·1w 의 시작 시각은 거래소마다 다릅니다(OKX·바이낸스 UTC, 빗썸 KST, 비트겟 UTC+8, 코인베이스는 1h/1d 봉을 묶어 만듦).
- **등락률**: OKX `sodUtc0`·업비트·빗썸 `opening_price`·비트겟 `openUtc` 는 일봉 시가 기준, 바이낸스·코인베이스는 24시간 기준입니다.
- **캐시**: 마켓 목록 30분, 시세는 거래소별 3~120초(바이낸스 1분, 코인베이스 2분). 파일 캐시가 `/tmp` 아래라 재배포하면 다시 받습니다.

### 화면·API

- 화면: `/`
- API: `/api/load`, `/api/tickers`, `/api/stock-tickers`, `/api/search`, `/api/candles`,
  `/api/markets`(거래소 마켓 목록), `/api/coin`(한 코인의 거래소별 심볼),
  `/api/kimp`, `/api/screener`, `/api/ai-brief`, `/api/news`, `/api/ai-chat`(POST), `/api/market-pulse`
- `/api/ai-chat` 의 `draw` 값은 `levels`(지지·저항선) · `rr`(가격대 시나리오 박스) · `elliott`(참고 파동 스케치) 세 가지입니다.
- 알림 API: `/api/alerts/config`, `/api/alerts`(GET·POST), `/api/alerts/<id>`(DELETE),
  `/api/alerts/<id>/rearm`(POST), `/api/alerts/link-code`(POST), `/api/alerts/link-status`,
  `/api/alerts/link-chat`(POST), `/api/alerts/test`(POST), `/api/alerts/health`
- 상태 확인: `/healthz` → `{"ok": true}` (외부 API를 부르지 않고 즉시 응답)
- 방문 카운터: `/api/track`(POST) · `/api/stats` — 서버 메모리 기준이라 재시작하면 0부터입니다(빠른 실시간용).

## 방문자 집계 (GA4)

화면(`index.html` head)에 Google 애널리틱스 4 태그가 들어 있습니다. Render 무료 서버가 잠들거나 다시
배포해도 방문자·국가·유입 경로는 구글 쪽에 **누적**으로 쌓입니다.

- 속성: `AI Chart` 계정 / `AI Chart Web` 속성 (보고 시간대 Asia/Seoul, 통화 KRW)
- 데이터 스트림: `AI Chart Web (Render)` = `https://aichartping.com`
- **측정 ID: `G-NRB23GLYB8`** (태그를 바꿀 때는 `index.html` 에서 이 값을 함께 바꾸세요)
- 대시보드: <https://analytics.google.com/> → 보고서 → **실시간**(Realtime) / **사용자 획득** / **인구통계 세부정보**
- 화면의 공유·거래소 클릭은 `share_click` 같은 이름의 GA4 이벤트로도 함께 남습니다(방문은 GA 의 `page_view`).
- 측정 ID는 원래 웹페이지 소스에 공개되는 값입니다. 쿠키를 막았거나 광고 차단기를 쓴 브라우저에서는 태그가 조용히 넘어갑니다.

## 환경변수

| 이름 | 필수 | 설명 |
|---|---|---|
| `GEMINI_API_KEY` | 선택 | Google AI Studio 키(`AIza…`). 넣으면 방문자가 키를 입력하지 않아도 AI 채팅이 Gemini로 답합니다. 없으면 사이트 내장 분석으로만 답합니다(차트·시세·뉴스는 그대로 동작). |
| `DATA_DIR` | 선택 | 캐시·알림 파일의 상위 경로. 기본 `/tmp/web_chart_cache`. |
| `TELEGRAM_BOT_TOKEN` | 선택 | 텔레그램 봇 토큰(`@BotFather` 에서 발급). 넣으면 차트를 꺼 둬도 오는 실시간 알림이 켜집니다. 없으면 화면에 "운영자가 봇 설정 중" 안내만 나가고 나머지는 그대로 동작합니다. |
| `ADMIN_TG_CHAT_ID` | 선택 | 광고·제휴 문의(`POST /api/inquiry`)를 받을 운영자 텔레그램 chat_id. 쉼표로 여러 명(`123456789,987654321`). 없으면 문의는 서버의 `DATA_DIR/inquiries.jsonl` 에만 쌓입니다(텔레그램 발송 실패 때도 마찬가지). |
| `PRO_ACCESS_CODES` | 선택 | 쉼표로 구분한 Pro 코드. 이 코드를 넣은 사용자는 무료 2개 제한 없이 알림을 등록합니다(예: `PRO-ABC123,PRO-DEF456`). |
| `PUBLIC_URL` | 선택 | 알림 메시지에 넣는 사이트 주소. 기본 `https://aichartping.com`. |
| `ALERTS_WATCH` | 선택 | `0` 이면 가격 감시 스레드를 끕니다(테스트용). |
| `ALERTS_BACKUP_GIST_ID` + `ALERTS_BACKUP_TOKEN` | 선택 | 텔레그램 연동·알림을 **비공개 Gist** 에 영구 백업합니다(재배포해도 살아남음). `ALERTS_BACKUP_TOKEN` 은 `gist` 권한이 있는 GitHub 토큰입니다. |
| `ALERTS_BACKUP_REPO` + `GITHUB_TOKEN` | 선택 | Gist 대신 **비공개 저장소 파일**에 백업합니다(`owner/name`). 파일 경로는 `ALERTS_BACKUP_PATH`(기본 `chartping-alerts.json`). |
| `ALERTS_BACKUP` | 선택 | `0` 이면 영구 백업을 끕니다(테스트용). |
| `OKX_REF_URL` | 선택 | OKX 초대(레퍼럴) 주소. **화면 소스에는 들어가지 않고**, 서버가 방문자 국가·언어를 확인해 해외(비-KR)·비한국어 방문자에게만 `/api/load` 의 `refLinks` 로 내려줍니다. |
| `BINANCE_REF_URL` | 선택 | 바이낸스 추천 주소. 위와 같은 조건에서만 내려갑니다. |
| `AI_RATE_MIN` / `AI_RATE_DAY` | 선택 | 서버 키로 부르는 AI 채팅 한도. 기본 분당 6회·하루 40회(방문자 IP 해시 기준). 방문자가 자기 Gemini 키를 넣으면 제한 없음. |
| `PORT` | 자동 | Render·Railway·Cloudtype이 주입합니다. Procfile이 이 값을 씁니다. |

키는 서버가 응답·로그·화면 어디에도 내보내지 않습니다. `/api/load` 에는 `serverAi: true|false` 불리언만 내려갑니다.
키를 바꾸려면 호스팅 콘솔에서 환경변수 값만 고치고 재배포하면 됩니다(코드 수정 없음).

### 유료 API 보호 · 거래소 초대 링크

- **AI 호출 한도**: 서버 `GEMINI_API_KEY` 로 답할 때는 방문자(IP 해시)마다 1분 `AI_RATE_MIN`(기본 6)회,
  하루 `AI_RATE_DAY`(기본 40)회로 막습니다. 넘으면 제미나이를 부르지 않고 앱 내장 분석으로 답하며
  "질문이 잠깐 몰렸어요 / 오늘 한도를 다 썼어요 + 내 키를 넣으면 제한 없음" 안내를 함께 보냅니다.
  방문자가 자기 Gemini 키(`🔑`)를 넣으면 그 키로 부르므로 한도가 없습니다.
- **거래소 초대 링크**: OKX·바이낸스 추천 주소는 `index.html` 에 하드코딩하지 않습니다.
  `/api/load?lang=…` 요청마다 `X-Forwarded-For` 첫 IP(또는 `CF-IPCountry` 헤더)로 국가를 확인하고,
  **국가를 확인하지 못했거나 한국(KR)이면, 또는 화면 언어가 한국어면 `refLinks: null`**(아무것도 안 내려줌)입니다.
  확실한 해외(비-KR) IP + 비한국어 화면에만 `refLinks: {okx, binance, country}` 가 내려가고,
  화면은 그 값이 있을 때만 버튼을 그립니다. 국가 조회는 `api.country.is` → `ipapi.co` 순서로 1초 타임아웃,
  IP 해시 기준 6시간 캐시(실패는 10분)입니다.

## 알림(텔레그램) 설정

차트에서 수평선·추세선을 고르고 **🔔 알림** 을 누르면 두 가지를 고를 수 있습니다.

1. **브라우저 알림** — 이 탭을 켜 둔 동안만 울립니다(서버 불필요).
2. **텔레그램 실시간 알림** — 사이트를 닫아도 서버가 30초마다 가격을 보고 텔레그램으로 보냅니다.

켜는 순서:

1. 텔레그램에서 <https://t.me/BotFather> → `/newbot` → 이름·아이디를 정하면 **토큰**(`123456:ABC-…`)이 나옵니다.
2. 호스팅 콘솔 환경변수에 `TELEGRAM_BOT_TOKEN` = 그 토큰을 넣고 재배포합니다.
3. 사이트에서 선을 고르고 🔔 → **① 텔레그램 봇 연결하기** → 나온 8자리 코드가 적힌 `t.me/<봇>?start=CODE` 링크를 눌러 텔레그램에서 **시작** 을 누릅니다. 3초마다 자동으로 연결을 확인합니다(Chat ID 를 직접 넣어도 됩니다).
4. 연결되면 선마다 **위로 넘으면 / 아래로 내려가면 / 닿으면** 을 골라 등록합니다. 무료는 동시에 **2개**, `PRO_ACCESS_CODES` 코드를 넣으면 무제한입니다.

### 조건 알림 — 김프 % · RSI · 거래대금 급증

🔔 시트 위쪽 탭에서 **가격선 / 김프 % / RSI / 거래대금** 을 고르면, 선을 긋지 않아도 값으로 알림을 걸 수 있습니다. 레이더(기술적 포착) 목록의 행마다 붙은 🔔 로도 같은 시트가 열립니다.

| 종류(`kind`) | 판정값 | 등록 예 |
|---|---|---|
| `kimp` | 업비트 KRW ÷ (OKX USDT × 환율) − 1, % | BTC 김프 **≥ 3%**(역프는 음수, `≤ -1%`) |
| `rsi` | 지정 종목·봉의 RSI(14), **확정봉만** | 15분봉 RSI **≤ 30**, 1시간봉 **≥ 70** |
| `vol` | 최신 확정봉 거래량 ÷ 직전 20봉 평균 | **≥ 3배** 급증 |

- 판정은 `_cond_hit` 하나로 통일했습니다(`direction: above` → `값 ≥ threshold`, `below` → `값 ≤ threshold`). 값 계산은 `_cond_kimp`·`_cond_rsi`·`_cond_volx` 가 네트워크(잠금 밖)에서 미리 재고, 감시 루프는 숫자만 견줍니다.
- 같은 종목·봉의 값은 한 차수에 한 번만 잽니다(`_cond_key`). 조건용 봉은 15초 파일 캐시(`ALERTS_BAR_TTL`)를 씁니다.
- 등록 API 는 같은 엔드포인트입니다: `POST /api/alerts` 에 `{kind, market, tf, direction, threshold}`. 무료 2개 제한·Pro 해제·1회성 발송·재무장·`lastCheck` 표시는 선 알림과 똑같이 동작합니다.
- 김프는 업비트 KRW 와 견줄 수 있는 **USDT 종목만** 등록됩니다(`ETHUSDC` 등은 400). RSI 는 0~100 밖, 거래대금 배수는 1 미만이면 400입니다.

운영 메모:

- 알림·연동 정보는 `DATA_DIR/alerts.json` 한 파일에 flock 을 걸고 씁니다. gunicorn 워커가 2개여도 감시 스레드는 `alerts.loop.lock` 을 잡은 **한 워커만** 돕니다.
- 봇 토큰은 응답·로그·화면 어디에도 나가지 않습니다. `/api/alerts/config` 는 `enabled`·`botUsername` 만, `/api/alerts/health` 는 숫자와 상태만 돌려줍니다.
- 울린 알림은 1회성입니다(다시 켜려면 목록에서 ↻). 발송에 실패하면 5회까지 같은 내용을 다시 보냅니다.
- **잠든 사이 구간은 캔들로 다시 확인합니다.** 마지막 확인에서 이번 차수까지 간격이 한 틱(30초)보다 벌어지면, 그 구간 봉의 고가·저가를 각 봉 시각의 선 값과 견줘 넘었다 돌아온 구간까지 잡습니다(`_alert_replay_hit`). 넘었다 돌아온 봉으로 잡히면 메시지에 "잠든 사이 12:30 15분봉 고가에서 닿음"처럼 어느 봉에서 걸렸는지 적습니다.
- **확인 시각을 드러냅니다.** `GET /api/alerts` 의 각 알림에 `lastCheck`(마지막 확인 epoch 초)가 있고, 화면 목록에는 "마지막 확인 12초 전"(3분 넘으면 주황색)으로, 텔레그램 메시지에는 "확인 12:34:05 KST"로 적습니다. `/api/alerts/health` 의 `lastCheck`·`staleSec` 로 감시가 멈춘 상태를 밖에서도 볼 수 있습니다.
- **무료 인스턴스는 15분 미접속 시 잠들고, 그동안에는 감시도 멈춥니다.** 24시간 알림이 필요하면 ① 유료 인스턴스, 또는 ② <https://cron-job.org> · UptimeRobot 같은 무료 모니터로 `https://<주소>/healthz` 를 5~10분마다 찔러 깨어 있게 하세요.
- 재배포·슬립 재시작 때 `/tmp` 가 비면 등록된 알림도 사라집니다. **영구 백업을 켜면 살아납니다** — 아래 "영구 백업" 참고(안 켜면 지속 보관은 디스크가 붙은 유료 플랜에서 `DATA_DIR` 을 그 경로로 지정).

### 영구 백업 — 재배포해도 텔레그램 연결·알림이 지워지지 않게

무료 인스턴스는 재배포할 때 `DATA_DIR`(`/tmp`)이 비어 텔레그램 연결(`chat_id`)과 알림 규칙이 전부 사라집니다. 그래서 바뀔 때마다 `alerts.json` 한 벌을 외부에 올려 두고, 서버가 뜰 때 그것부터 되살립니다.

1. 비공개 Gist(또는 비공개 저장소)를 하나 만들고 파일 이름을 `chartping-alerts.json` 으로 둡니다(내용은 `{}` 로 시작해도 됩니다).
2. 환경변수에 `ALERTS_BACKUP_GIST_ID=<Gist ID>` 와 `ALERTS_BACKUP_TOKEN=<gist 권한 토큰>` 을 넣고 재배포합니다. 저장소를 쓰려면 `ALERTS_BACKUP_REPO=owner/name` + `GITHUB_TOKEN`.
3. 확인: `GET /api/alerts/backup` 이 `{"enabled": true, "mode": "gist", "restoredAt": …}` 를 돌려주고, `/api/alerts/health` 의 `backup` 에 마지막 성공 시각이 찍힙니다.

- 저장(`savedAt`)이 더 새로운 쪽이 이깁니다. 올리기 전에 원격을 먼저 읽어 보므로, 이전 배포 인스턴스가 새 사본을 덮어쓰지 않습니다.
- Gist ID·토큰은 응답·로그·화면 어디에도 나가지 않습니다(`/api/alerts/backup` 은 상태만).

### 전체 코인 급락·급등 알림 (`kind: allcoin`)

종목을 하나하나 고르지 않아도, 정한 시간 창 동안 크게 움직인 코인을 텔레그램 한 통으로 알립니다. 🔔 시트 **맨 위 카드**에서 `1시간 -5%` / `1시간 +5%` 를 버튼 한 번으로 켜고, "직접 설정"에서 15분·1시간·24시간 / 3·5·10·15% / 급락·급등·둘 다 / 같은 코인 재알림(15분·30분·1시간)을 고릅니다.

- 대상: **업비트 KRW** 와 **OKX USDT** 의 거래대금 상위 코인(업비트 20억 원·OKX 100만 달러 이상, 최대 240종). 같은 코인은 원화(업비트) 쪽만 씁니다.
- 24시간 창은 거래소가 주는 등락률을 그대로, 15분·1시간 창은 감시 스레드가 모은 가격 표본으로 잽니다. 표본의 창 기준점은 `alerts.json` 의 `scanb` 에 남겨 **재배포 뒤에도 바로** 쓸 수 있습니다.
- 같은 코인·같은 방향은 쿨다운(기본 30분)이 지나야 다시 알립니다. 문구는 **변동률·가격만** 적고 매수·매도 권유나 리딩방 초대는 넣지 않습니다.
- 등록: `POST /api/alerts` 에 `{kind: "allcoin", windowSec, threshold, direction, cooldownSec}`. `windowSec` 은 900·3600·86400, `direction` 은 `down`·`up`·`both` 만 받습니다.

## 광고·제휴 문의 (웹 문의 창 → 텔레그램)

목록 위 광고 자리(`#symAdSlot`, "광고 · 제휴 문의 환영")는 **늘 고정으로 보입니다**(2026-12-17) — 닫기(✕)도, 하루 숨김도 없습니다. 예전에 '오늘은 닫기'를 눌렀던 브라우저도 `pinAdSlot()` 이 저장값(`cc2:adhide`)을 지우고 `hidden` 속성을 떼어 내 다시 보여 주고, 목록(`.list`) 밖의 고정 줄이라 목록을 끝까지 스크롤해도 그 자리에 남습니다. 이 자리를 누르면 **문의 창**이 바로 열립니다. `☕ 만든 사람` 모달 안의 `📩 문의 보내기` 버튼도 같은 창입니다.

- 방문자는 **분류(광고·제휴 / 버그·오류 / 기타) · 연락처 · 내용**만 적고 `보내기`를 누릅니다. 개인 이메일·텔레그램 계정을 화면에 두지 않고, 남긴 글은 서버가 **운영자 텔레그램(`ADMIN_TG_CHAT_ID`)**으로 바로 보냅니다. 네 언어(KR/EN/JA/TW) 모두 번역돼 있습니다.
- `POST /api/inquiry` — `{contact, message, cat, lang, hp}` 를 받아 검증하고 발송합니다. 텔레그램이 없거나 실패해도 문의는 `DATA_DIR/inquiries.jsonl` 에 남아 유실되지 않습니다. 응답의 `delivered` 는 운영자에게 실제로 갔는지를 알려 줍니다.
- 스팸 방지: 같은 방문자(IP+브라우저 해시) **60초 쿨다운**, **하루 20건**, 연락처 120자·내용 1500자 제한, 화면에 보이지 않는 칸(허니팟). 남기는 방문자 정보는 해시와 CDN 헤더의 국가뿐입니다.
- 받는 사람은 환경변수 `ADMIN_TG_CHAT_ID`(쉼표로 여러 명). 종혁 님 chat_id 등록 방법: 사이트 🔔 알림 연결처럼 봇(`@Aichart_ljh_bot`)과 1:1 대화를 한 번 열면 chat_id 를 알 수 있고, 그 값을 환경변수에 넣고 재배포하면 됩니다.

## 키보드 단축키 (PC · 트레이딩뷰식, 2026-12-17)

PC에서 트레이딩뷰와 같은 손버릇으로 쓰도록 단축키를 붙였습니다. `?`(Shift+/)로 안내 창이 열리고(KR/EN/JA/TW/ES 22줄), 넓은 화면 상단 `?` 버튼과 `⋯` 더보기의 `키보드 단축키` 에서도 열립니다.

| 키 | 하는 일 |
|---|---|
| `/` | 지표(fx) 창 열기·닫기 |
| `Alt + A` · `Alt + L` · `Alt + R` | 알림 창 · 로그 스케일 · 차트 초기화(최근 봉·자동 스케일) |
| `Alt + T` / `Alt + H` / `Alt + V` / `Alt + F` | 추세선 / 수평선 / 수직선 / 피보나치 되돌림 |
| `Alt + B` / `Alt + S` / `Alt + C` | 롱 포지션 / 숏 포지션 / 커서(그리기 취소) |
| `Delete` · `Backspace` | 선택한 그리기 삭제 |
| `Ctrl/⌘ + Z` · `Ctrl + Y` · `Ctrl/⌘ + Shift + Z` | 실행 취소 · 다시 실행 |
| `←` `→` · `+` `=` `↑` · `-` `↓` | 차트 좌우 이동 · 확대 · 축소 |
| `Space` | 다음 종목(지금 목록·관심종목 순서) |
| `1`~`7` | 시간봉 1m·5m·15m·1H·4H·1D·1W |
| 글자 키 | 종목 서랍이 열리고 검색창에 첫 글자 입력 |
| `Esc` | 열린 것부터 하나씩 닫기(단축키 창 → 모달 → 서랍 → 그리기 모드 → 선택) |

- 입력창(`INPUT`·`TEXTAREA`·`SELECT`·contentEditable)에 커서가 있으면 단축키는 쉬고 `Esc` 만 동작합니다(글자·Backspace 를 가로채지 않음). 한글 조합 중(`isComposing`)에도 건드리지 않습니다.
- `Alt + T`·`Alt + H`·`Alt + F` 처럼 브라우저 메뉴와 겹치는 키는 `preventDefault()` 로 막아 차트가 먹습니다. Alt 를 누른 글자는 macOS 의 특수문자(†) 대신 `event.code`(KeyT)로 읽습니다.
- 다시 실행은 `redoStack` 으로 실행 취소를 한 번 더 뒤집습니다(새로 그리면 그 갈래는 사라짐).
- 분할 화면에서는 지금 고른 칸에 걸립니다(이동·확대는 그 칸의 차트 묶음, Space 는 그 칸의 종목).

## 트레이딩뷰 모바일 스타일 조작

폰 화면을 트레이딩뷰 모바일 앱과 같은 감각으로 쓰도록 맞춘 부분입니다(2026-12-16, 사용자 화면 녹화 참고).

- **지표 빠른 조작 바** — 범례의 지표 이름(EMA·볼린저·볼륨)이나 보조지표 머리(RSI·MACD)를 탭하면 그 줄이 파란 테두리 상자가 되고 `[👁 숨기기] [⚙ 설정] [🗑 삭제] [⋯]` 네 버튼이 그 안에 붙습니다. 차트의 지표선을 콕 탭해도 같은 일이 일어납니다.
- **숨기기 ≠ 삭제** — 눈을 누르면 `on=false` 로 바뀌어 선·패널 내용만 사라지고, 범례 줄은 흐리게(눈에 빗금) 남습니다. 다시 누르면 그 자리에서 그대로 돌아옵니다. RSI·MACD·Stoch RSI·ATR·OBV 패널은 머리만 남기고 높이가 30px 로 줄어 차트 자리를 비켜 줍니다. 삭제(🗑)만 지표를 실제로 뺍니다.
- **지표 범례 접기(`^`)** — 범례 아래 작은 셰브론으로 지표 줄을 접어 차트를 넓게 봅니다(상태는 `cc2:lgfold` 에 기억).
- **보조지표 머리** — `RSI 14 close` + 보라(RSI)·노랑(RSI 이동평균) 현재값을 한 줄로 보여 주고, 십자선을 움직이면 그 봉의 값으로 따라갑니다.
- **RSI 30~70 연보라 밴드** — 베이스라인 시리즈(값 70 · 기저 30)로 구간을 칠하고, 70·50·30 에 회색 점선을 긋습니다. 라이트/다크 테마에 맞춰 밴드 색이 바뀝니다.
- **`↶` 복귀 버튼** — 차트를 밀거나 확대해 기본 보기(최근 90봉)에서 벗어나면 왼쪽 아래에 떠서, 한 번에 최근 봉 + 자동 스케일로 돌아옵니다.
- **알약형 하단 바** — `[₿ BTCUSDT ⌄ | 1H ⌄]` 와 `[✎ 그리기 | fx 지표 | ⋯]` 두 알약. 시간대는 칩을 누르면 시트로 열리고, 공유·알림·10초 시황·레이더·엘리어트·테마·새로고침은 `⋯` 더보기 시트에 모였습니다(넓은 화면에서는 예전처럼 시간대가 하단바에 나열).

## 분할 화면 (1개 / 2개)

하단 바 `▥` 버튼(또는 배치 시트)에서 **1개 / 2개**를 고르면 차트를 두 칸으로 나눠 봅니다(2026-12-16, 1단계).

- **배치** — 넓은 화면(768px~)은 좌우, 폰은 위아래로 나눕니다. 칸마다 작은 머리(`.phd`)가 붙어 **종목 · 거래소 · 시간봉 · 현재가/등락률**을 보여 주고, 머리의 종목/봉을 누르면 그 칸이 골라진 뒤 하단 바와 같은 시트(종목·시간대)가 열립니다.
- **고른 칸** — 칸을 탭하면 그 칸에 파란 테두리가 켜지고, 하단 바(종목·시간봉·그리기·지표·알림)와 AI 분석이 그 칸에만 걸립니다. 구현은 전역 상태(`S.market`·`S.tf`·`S.candles`, `charts.price`, `candleSeries`, 오버레이 판 `#ov`/`#ovt`, `el.priceWrap`)을 고른 칸의 것으로 갈아 끼우는 방식(`paneActivate`)이라, 그리기·지표·알림·AI 코드는 예전 그대로입니다. 오버레이 판·범례·선택 바는 `#chrome`(display:contents) 하나로 묶여 고른 칸 안으로 옮겨 다닙니다.
- **칸별 상태** — 종목·봉·지표는 칸마다 따로입니다(지표는 `cc2:in:<봉>` 로 저장되므로 칸을 오가면 그 봉의 것이 그대로 돌아옵니다). **작도는 종목별로 공유**됩니다(`cc2:dw:<종목>` 하나에 저장 — 2026-12-18부터 시간봉을 바꿔도 그 종목에서 그린 추세선·수평선·도형이 같은 시각·가격 위치에 그대로 보입니다). 예전에 봉별로 저장된 `cc2:dw:<종목>:<봉>` 키는 첫 로드 때 id 중복을 걸러 통합 키로 자동 이전합니다. 지표(EMA·볼린저·RSI·MACD·일목)는 고른 칸에만 그려집니다.
- **십자선 시간 동기화** — 한 칸에 커서(또는 손가락)를 대면 다른 칸에도 같은 시각의 십자선이 서고, 두 칸의 봉이 다르면 그 시각이 속한(가장 가까운 이전) 봉에 맞춥니다(`setCrosshairPosition` + `crossSync` 재진입 가드로 무한 루프 방지).
- **시간봉 같이 바꾸기**(기본 ON) — 켜져 있으면 고른 칸의 봉을 바꿀 때 다른 칸도 같이 바뀌고, 끄면 고른 칸만 바뀝니다.
- **빠른 묶음** — `비트+이더`(OKX BTCUSDT / OKX ETHUSDT), `업비트+바이낸스(김프)`(UPBIT:KRW-BTC / BINANCE:BTCUSDT). 김프 짝이면 2번 칸 머리에 **실시간 김프 %** 배지(`김프 +1.24%`)가 붙습니다 — `업비트 원화가 ÷ (바이낸스 USDT가 × USD/KRW 환율) - 1` 로 계산하고 환율은 `/api/kimp` 의 `usdkrw`(12초 캐시)를 씁니다.
- **속도** — 같은 심볼·거래소·봉을 두 칸이 같이 보면 `candlesShared` 가 진행 중인 요청 하나를 함께 씁니다(중복 요청 없음). 시세(`/api/tickers`)도 두 칸 종목을 한 번에 받고, 고른 칸이 아닌 칸의 마지막 봉은 10초마다 따라갑니다. `document.hidden`(안 보이는 탭)일 때는 자동 갱신을 멈추고 탭으로 돌아오면 바로 한 번 맞춥니다.
- **기억** — 레이아웃(1/2)·스위치·칸별 종목과 봉을 `localStorage` `cc2:split` 에 남겨 새로고침·재접속 때 그대로 복원합니다. 첫 화면은 늘 1번 칸을 엽니다(2번 칸 내용도 그대로).
- 다음 단계에서 4개(2×2)를 붙일 수 있도록 칸은 `SPL.pane[i]` 배열 구조로 두었습니다(칸 추가 = `paneRecord(i)` + 슬롯 DOM).

## 종목 목록 (풀스크린 왓치리스트)

종목을 고르는 창은 하단 바텀시트가 아니라 **화면 전체를 채우는 풀스크린 목록**입니다(2026-12-16 개편). 반쯤 올라오던 시트 때문에 한 번에 5~6종밖에 보이지 않던 것을, 한 화면에 10종 이상 보이게 넓혔습니다.

- **배치(위→아래):** `종목 n개` + 우측 상단 `✕` 닫기 → 🔍 검색 → 분류 탭(관심·전체·코인·미국·한국·일본·대만·지수) + USDT/USDC → 거래소 칩 → 정렬(지정·거래대금·등락률·이름) → 플래그 필터 → **광고 자리** → 목록 → 시세 출처 → `☕ 운영자 후원·문의`.
- **화면 전체:** `.sheet.full` 이 `top:0; bottom:var(--kb); max-height:none; padding-top:env(safe-area-inset-top)` 로 노치·홈바를 지키고, 컴퓨터(넓은) 화면에서는 가운데 720px 폭의 전면 패널로 열립니다. 제목줄(`.sh`)을 아래로 끌어 닫는 손짓과 `✕` 는 그대로입니다.
- **끌어서 순서 바꾸기:** '지정' 정렬 + 관심 탭(검색어 없음)에서 행 오른쪽 `⠿` 핸들을 잡거나 행을 360ms 길게 누르면 그 행이 살짝 떠오르고(그림자), 손가락·마우스를 따라 움직입니다. 빠진 자리는 점선 상자로 남고, 손을 떼면 그 자리에 끼워 넣은 뒤 `localStorage`(`cc2:wl:<종목>`)의 `o` 값을 1…n 으로 다시 매겨 저장합니다. 검색·플래그로 가려진 종목은 원래 자리 순서를 지킵니다. 목록 끝에 닿으면 자동으로 스크롤되어 긴 목록도 한 번에 옮길 수 있고, 시트를 끌어내려 닫는 제스처와 싸우지 않도록 드래그 중에는 `touchmove` 를 막습니다(예전 `▲ / ▼` 버튼은 없앴습니다).
- **플래그(색태그):** 행 왼쪽 깃발을 누르면 없음/빨강/파랑/초록/주황/보라/시안/핑크 중 하나를 고를 수 있고(`cc2:fl:<종목>`), 색이 하나라도 붙으면 정렬 줄 아래에 색별 개수가 붙은 필터 칩이 나타납니다.
- **광고 자리:** 목록 첫 행 위 `#symAdSlot`(높이 68px, 둥근 카드)에 지금은 `광고 · 제휴 문의 환영 / 이 자리에 배너가 들어갈 수 있어요` 안내 카드가 들어 있습니다(4개 언어, `✕` 로 닫으면 그날은 숨김 — `cc2:adhide`). 실제 광고는 이 블록 안쪽만 구글 AdSense `<ins>` 태그나 제휴 배너로 바꾸면 되고, 카드 자체를 누르면 `☕ 이 차트를 만든 사람` 안내(후원·문의)가 열립니다. 한국 IP·한국어 화면에는 거래소 초대(레퍼럴) 링크를 넣지 않는 원칙은 그대로입니다.
- **전 종목(2026-12-16):** 한국 2,691 · 미국 5,742 · 일본 3,496 · 대만 1,995 — 모두 13,944종(대표 인기주 87종이 맨 앞). 목록은 `data/stocks_catalog.json` 에 정적 파일로 두고 서버가 시작할 때 한 번 읽습니다. 화면은 `/api/load` 로 인기주만 먼저 받아 그리고, 다 뜬 뒤 `/api/stock-catalog`(3항 배열 `[심볼, 이름, 종류]`, gzip 152KB)를 한 번 더 받아 뒤에 잇습니다.
- **점진 렌더링:** 정렬·검색 결과 중 처음 60줄만 DOM 에 그리고, 스크롤이 끝에 가까워지면 60줄씩 덧그립니다. 검색은 늘 전 종목 배열에서 하므로 중소형주도 바로 찾힙니다.
- **시세 지연 로딩:** 일괄 요청은 대표 인기주 + 관심종목 + 지금 연 종목만. 서랍에 그려 둔 줄 중 화면에 보이는 구간의 시세 없는 종목을 **24개씩** `/api/stock-tickers?markets=…` 로 받아 채웁니다(한 손짓에 최대 8묶음). 정렬은 시세가 없는 종목을 뒤로 밀고, 스크롤이 멈춘 뒤(400ms)에만 순서를 다시 잡아 보던 줄이 튀지 않습니다.
- **목록 갱신:** `python3 tools/build_stock_catalog.py` — 미국 NASDAQ Trader Symbol Directory, 한국 네이버 증권 시세 목록(KRX 상장법인목록이 이 서버 IP에서 403), 일본 JPX `data_j.xlsx`, 대만 TWSE·TPEX OpenAPI 에서 다시 모아 `data/stocks_catalog.json` 을 덮어씁니다(약 60초, 13,900여 종).

## 차트 이미지 저장·공유

상단 🔗 공유(또는 공유 시트)에서 **📸 차트 이미지 저장·공유** 를 누르면 지금 화면을 한 장의 PNG 로 합성합니다.

- 구성: 종목·봉·현재가 헤더 → 캔들 본판(`chart.takeScreenshot()`) → 작도 오버레이(`#ov` 캠버스) → RSI/MACD 패널 → 아래 줄에 만든 시각(KST)과 오른쪽 아래 워터마크 `aichartping.com`.
- 해상도: 화면 폭의 2~3배(가로 목표 1400px).
- 폰에서 `navigator.canShare({files})` 를 지원하면 네이티브 공유 시트로 바로 보내고(카카오톡·단톡방), 아니면 PNG 다운로드로 돌아갑니다. GA4·`/api/track` 에 `share_image` 로 같이 셉니다.

## ⚔️ 나 vs 차트핑 AI 대결 (3일 AI 대결 · 10분 100배 서바이벌)

하단 툴바의 작은 **⚔️** 버튼(또는 [⋯ 더보기] → **AI 대결**)과 **상단 바의 큰 🎮 투자 게임 버튼**으로 여는 모의투자 게임입니다. 🎮 버튼은 심볼·거래소 배지 바로 오른쪽에 있어 처음 온 사람도 바로 알아보게 금색→주황 그라데이션·큰 아이콘(20px, PC 22px)·굵은 라벨로 꾸몄고(다크·라이트 테마 모두 진한 글자), 은은한 발광 애니메이션이 돕니다(`prefers-reduced-motion` 이면 끔). 평소 화면에는 버튼 하나만 있고, 규칙·주문·일지는 시트 안에서만 보입니다. 시트 위 탭 두 개로 두 가지 모드를 오갑니다 — **⚔️ 3일 AI 대결**(72시간, 상대는 차트핑 AI)과 **🔥 10분 100배 서바이벌**(600초, 상대 없이 내 기록).

- **가입·로그인 없음.** 내 대결(현금·포지션·수익률 곡선)은 이 브라우저의 `localStorage` `cc2:battle` 하나에 들어 있습니다.
- **같은 $1,000 · 72시간.** 시작 버튼을 누른 시각부터 72시간을 세고, 끝나면 수익률이 높은 쪽이 이깁니다.
- **내 매매** — 지금 차트에 보고 있는 종목(코인·주식)을 롱/숏으로 진입합니다. 레버리지 **1·5·10·25·50·100배**, 투자 비중 **25·50·100%**. 증거금·포지션 크기·**예상 청산가**가 바로 계산되고, 청산가에 닿으면 자동으로 `💀 청산!`(증거금 전액 손실) 처리됩니다. 언제든 [종료]로 익절·손절할 수 있고, 내 진입가·청산가는 차트 위에 `롱 10x` / `청산` 선으로 깔립니다.
- **청산 규칙**(화면 `btLiq` = 서버 `_bt_liq`): `0.95 / 레버리지` 만큼 불리하게 움직이면 청산 — 100배 롱이면 **-0.95%**, 100배 숏이면 **+0.95%**. 수수료는 진입·청산 각 0.05%(포지션 크기 기준)로 AI 와 같은 조건입니다.
- **차트핑 AI** — BTC·ETH·SOL·XRP·DOGE **15분봉**에서 지표(일목균형표 구름대, RSI 14, EMA 9/21 교차, MACD 히스토그램 전환, 볼린저 20·2 돌파, 거래량 1.6배 돌파, 20봉 추세, 4봉 모멘텀)의 **사건**(돌파·교차·과열)이 생기면 진입하고, 사유를 한 줄로 남깁니다(`ETHUSDT 롱 15x 1,423.52 · EMA 9/21 골든크로스`). **배율은 1×~50× 자유** — 확신도(점수) 사다리와 15분봉 ATR 변동성 상한으로 정하고, 손절 한 번에 총자산의 5%까지만 잃게 증거금을 줄입니다. 대결 기간에 맞췄 청산 계획(`BATTLE_TF_PLAN`)으로 1시간은 2봉(30분) 보유·익절/손절 1.0/0.8 ATR, 3일은 16봉(4시간)·2.6/1.8 ATR, 최대 3개 포지션·반대 신호(점수 1.2 이상) 청산으로 운용합니다 — 15분마다 새 봉이 마감될 때마다 다시 판단하므로 하루에도 여러 번 갈아탑니다. 매매마다 이유가 함께 남습니다(`ETHUSDT 롱 15x 1,423.52 · 거래량 2.2배 돌파`). 2026-12-22 이전에는 1~3배·5시간 보유·익절 +8%로 고정돼 짧은 대결에서 매매가 잘 안 보였습니다.
- **AI 는 서버가 '시작 시각'만으로 다시 계산합니다** — `GET /api/battle/ai-feed?start=<unix초>`. 실제 캔들을 그대로 훑는 결정론 엔진이라 같은 시작이면 언제 물어도 같은 일지가 나오고, 대결별 상태를 서버에 저장하지 않아 Render 가 재배포로 `/tmp` 를 비워도 대결이 이어집니다(20초 계산 캐시·방문자당 분당 40회 제한).
- **결과 공유** — 끝나면 승패와 두 사람의 수익률 곡선을 담은 **결과 카드 PNG**(`chartping-battle-YYYY-MM-DD.png`)를 저장하거나 텍스트를 복사할 수 있습니다.
- **5개 언어**(KR·EN·JA·TW·ES)로 나오고, 시트 맨 아래에 늘 `🎮 모의투자 게임입니다 — 실제 투자·매수 권유가 아닙니다.` 한 줄이 붙습니다. 상단 🎮 버튼 라벨은 넓은 화면에서 `투자 게임` / `Investing game` / `投資ゲーム` / `投資遊戲` / `Juego de inversión`, 좁은 화면(≤600px)에서는 `🎮 게임` / `Game` / `ゲーム` / `遊戲` / `Juego` 로 짧아집니다.
- **상단 바 반응형**(겹침 없이) — ≤860px 에서는 바로 아래 차트 범례에 있는 종목 이름·코드를 접고, ≤767px 에서는 ⋯ 메뉴에도 있는 아이콘(테마·새로고침·캔들 색·자동 갱신)을 접습니다. ≤600px 에서는 등락률도 접고 짧은 라벨로 바꿉니다. ≤430px 에서는 김프 배지의 긴 접두어(`Kimchi`·`キムチ`·`泡菜` — 일본어 `キムチプレミアム` 로 길던 것도 `キムチ` 로 줄임)를 접어 숫자만 남기고(한국어 화면 390~430px 은 `김프 +1.2%` 그대로), ≤339px 에서는 김프 배지만 숨깁니다(레이더 › 김프 탭에 그대로 있음).
- 좁은 폰(≤339px)에서는 하단바가 넘쳐 `⋯` 가 잘리므로 ⚔️ 를 숨기고 [⋯ 더보기] 안의 같은 줄로 들어갑니다.

### 🔥 10분 100배 서바이벌 (두 번째 모드)

- **시작 $1,000 · 100배 고정 · 10분(600초)** — 레버리지를 고르는 줄이 없고, 비중만 25·50·100%에서 고릅니다. 1%만 반대로 가도 청산(`0.95/100` = **-0.95%**)되고, 끝나면 남은 자산이 기록입니다.
- 롱/숏 진입과 청산을 몇 번이든 반복할 수 있고(포지션은 한 번에 하나), [⏹ 지금 마감하고 결과 보기]로 일찍 끝낼 수도 있습니다.
- **최고 기록**은 이 브라우저의 `localStorage` `cc2:btbest` 에 남고(첫 기록은 "첫 기록 저장!", 갱신되면 "최고 기록 갱신!"), 결과는 **결과 카드 PNG**(`chartping-survival-YYYY-MM-DD.png`)나 텍스트로 공유합니다.
- 상태 키는 `cc2:battle10`, 고른 탭은 `cc2:btmode`. 10분이 지난 뒤 화면을 열어도 남은 포지션을 지금 시세로 정리해 결과를 확정합니다. 아이콘만 있는 ⚔️ 버튼은 12px 이상 규칙(가독성)과 좁은 화면 폭 안에서 맞췄습니다.

### 👥 친구·단체 대결 (세 번째 모드 · 초대 링크)

- **초대 링크 하나로 1:1부터 30명까지.** 만든 사람이 방 코드를 받아 `https://aichartping.com/?duel=AB12CD` 를 카톡·단톡방에 보내면, 친구는 링크만 누르고 **닉네임만 적으면** 바로 참가합니다(가입·설치 없음).
- **기간은 최소 30분 ~ 최대 7일** 자유 지정 — 빠른 버튼 `30분 · 1시간 · 6시간 · 24시간 · 3일 · 7일`, 또는 숫자+단위(분/시간/일)로 직접 입력. 범위를 벗어나면 화면에서 잘라 주고, 서버도 `durationMin` 을 30~10,080분으로 다시 검증합니다(아니면 400 `bad_duration`).
- **두 가지 모드** — **개인전**(`solo`, 1:1·다인 순위전, 수익률 내림차순)과 **단체전**(`team`, 레드팀 vs 블루팀 — 팀 이름은 직접 정하고, 입장할 때 팀을 고름). 단체전은 **팀 평균 수익률**로 이기고 팀 총자산과 **팀 내부 순위**도 함께 보여 줍니다.
- **매매는 3일 AI 대결과 같은 엔진** — 1·5·10·25·50·100배, 롱/숏, 🎯 예약 청산(익절·손절)+25/50/75/100% 분할 매도, 자는 사이 분봉 복기, 수수료 0.05%, 차트 위 진입가·청산가·TP/SL 선까지 그대로 씁니다. 방마다 `localStorage` 키가 따로(`cc2:duel:방코드`)라 방 두 개를 오가도 서로 덮어쓰지 않습니다.
- **서버에는 숫자만** — `POST /api/duel/create`(방 만들기) · `GET /api/duel/<id>`(순위표·팀 집계·상위 3명 수익률 곡선) · `POST /api/duel/<id>/sync`(입장·수익률 동기화, 8초에 한 번). 참가자 id 는 브라우저가 만든 토큰이라 닉네임이 겹쳐도 나를 가립니다. 수익률은 서버가 자산에서 다시 계산하고, **끝난 방은 마지막 정산 1회만** 반영한 뒤 고정합니다.
- **영구 백업** — 방 목록은 알림 백업과 같은 비공개 Gist 에 `chartping-duels.json` 한 파일로 올려 두고 서버가 뜰 때 되살립니다. PATCH 본문에 그 파일만 넣으므로 알림 파일(`chartping-alerts.json`)은 건드리지 않습니다. 방은 정원 30명·활성 100개, 끝난 방은 7일 뒤 정리합니다.
- **초대 보내기** — 방 화면 위 `📋 초대 링크 복사` 옆의 **`📤 바로 공유`** 를 누르면 `navigator.share` 로 폰의 공유 시트(카카오톡·문자·메신저)가 바로 열립니다. 문구는 "차트핑 친구 대결방에 초대합니다! (기간 · 개인전/단체전) 👉 링크" 이고, 공유 시트가 없는 PC 브라우저에서는 같은 문구+링크를 클립보드에 넣고 안내만 띄웁니다.
- **결과 공유** — 끝나면 우승자(팀)·내 순위·상위 5명이 담긴 **결과 카드 PNG**(`chartping-friend-duel-YYYY-MM-DD.png`)와 텍스트를 만들 수 있고, 화면·문구는 5개 언어(KR·EN·JA·TW·ES)입니다.
- **🏁 대결 종료(중간 마감)** — 진행 중에도 버튼 하나로 끝낼 수 있습니다(AI 대결·10분 서바이벌·친구 대결 공통, 두 번 눌러 확인). **방장**이 누르면 이 방 전체가 그 자리에서 끝나 최종 순위·우승팀이 확정되고(`POST /api/duel/<id>/end`), 일반 참가자가 누르면 **내 포지션만** 지금 시세로 정산하고 방은 계속됩니다(그 참가자의 숫자는 서버가 더 받지 않음). AI 대결은 지금 시세로 포지션을 정리하고 그 시점 AI 자산과 비교해 승·무·패를 확정합니다.
- **🏆 기록판** — 끝난 대결(⚔️ 3일 AI 대결 · 🔥 10분 100배 · 👥 친구 대결)이 이 브라우저(`localStorage` `cc2:battle_records`, 최근 40개)에 자동으로 쌓입니다. 날짜·모드·방 제목·승패(친구 대결은 순위와 우승자)·내 수익률·자산·매매 수가 한 줄로 보이고, `📸` 를 누르면 그 기록만으로 **결과 카드 PNG** 를 다시 그려 저장·공유합니다. 대결 시트 아래쪽과 친구 대결 로비에 붙어 있습니다.

### ⚡ 도파민 장치 3종 (속보·효과음 / 내기 미션 / 명예의 전당)

- **📣 실시간 역전·청산 속보** — 1등이 바뀌면(`🔥 역전! {닉네임} 1위 탈환!` — AI 대결은 나 ↔ AI, 친구 대결은 순위표 1위 교체) 또는 누군가 청산당하면(`💥 {배수}x 청산! {닉네임} -100% 퇴장`) 대결 시트 위에 3초짜리 배너가 뜹니다(초록→호박 그라데이션 = 역전, 빨강 = 청산). 역전은 10초에 한 번만 울려 너무 잦은 깜빡임을 막습니다.
- **🔊 효과음(Web Audio, 외부 음원 없음)** — 오실레이터로 만드는 세 가지 소리: **역전 팡파레**(도미솔도), **수익 청산 딩동**(익절 체결), **강제 청산 경고음**(내림 세 번). 시트 제목줄의 `🔊/🔇` 로 끄고 켜며 `localStorage` `cc2:sfx` 에 기억합니다(기본 ON). 브라우저 자동재생 정책 때문에 첫 손가락·클릭 뒤에만 울리고, 그전에는 배너만 뜨고 조용히 넘어갑니다.
- **🎲 친구 대결 내기 미션** — 방 만들기에 선택 항목으로 **없음 · ☕ 커피 쏘기 · 🍗 치킨 내기 · 🍽️ 점심 사기 · 직접 입력(24자)** 이 있고 `POST /api/duel/create` 의 `stake` 로 갑니다(태그 제거·공백 정리·24자 제한). 방 위쪽 카드와 초대 문구(`navigator.share`·텍스트 복사)에 그대로 보이고, 끝나면 결과 화면과 결과 카드 PNG에 **🏆 1등 우승자 · 😅 꼴찌 미션 수행자(2명 이상일 때) · 🎲 내기 미션**이 함께 찍힙니다. 재미로 정하는 문구만 다루고 **금전 결제·송금 기능은 두지 않습니다**.
- **🏆 오늘의 TOP 10 명예의 전당** — `POST /api/battle/leaderboard` 로 판이 끝날 때 기록을 올리고(닉네임·모드·수익률·자산·매매 수뿐, 계정·IP 없음), `GET /api/battle/leaderboard` 가 KST 날짜의 상위 10명을 돌려줍니다. 닉네임을 한 번 적으면 이 브라우저(`cc2:lbname`)에 기억해 다음 판부터 자동으로 올라가고, `?day=YYYY-MM-DD` 로 지난 날도 볼 수 있습니다. 저장은 `chartping-leaderboard.json` 한 파일로 같은 비공개 Gist에 백업하고(최근 30일, 하루 상위 50행), 재배포 뒤 첫 요청에서 되살립니다.
- **🔥 연승 · 성과 배지** — 이 브라우저의 🏆 기록판으로 셉니다. **연승**은 최근 기록부터 이어진 우승 수(친구 대결 1위 · AI 대결 승 · 10분은 최고 기록 갱신)이고, **등급**은 끝낸 판 수로 `🥉 루키`(1~4) → `🥈 헌터`(5~14) → `🥇 킹`(15~29) → `👑 전설`(30+). 대결 시트 맨 위·친구 대결 순위표(내 줄)·결과 화면·결과 카드 PNG에 함께 나옵니다.

코드 위치: 속보·효과음은 `index.html` 의 `NEWS`/`sfxPlay`/`btNewsTick`/`duBustNews`/`newsLiq`, 배지·명예의 전당은 `btStreakOf`/`btGradeOf`/`lbCardHTML`/`lbSubmit`/`lbInnerHTML`, 서버는 `app.py` 의 `_lb_*` / `battle_leaderboard` / `_duel_stake`. 테스트는 `tests/test_dopamine.py`.

코드 위치: 엔진·엔드포인트는 `app.py` 의 `BATTLE_*` 상수와 `_bt_rsi_series` / `_bt_cloud` / `_bt_ema_series` / `_bt_atr_series` / `_bt_signal` / `_bt_liq` / `_bt_lev_for` / `_bt_exit_plan` / `_bt_tpsl` / `_bt_engine` / `battle_ai_feed`, 화면은 `index.html` 의 `btLiq` / `btPnl` / `btExit` / `btPreview` / `btTick` / `btRender` / `btCardCanvas` / `btSyncLines` 와 서바이벌의 `svPreview` / `svTick` / `svFinish` / `svCardCanvas` / `btPaintChart`. 테스트는 `tests/test_battle_ai.py`(같은 시작 → 같은 일지, 자유 배율 1~50배, 청산가 일치, 100배 수수료, 최고 기록, 5개 언어·모의투자 안내, web-chart 동기화)와 `tests/test_battle_ai_active_lev.py`(지표 사유 키, 확신도·변동성 배율 사다리, 기간별 청산 계획, 1시간 대결 활동성, 손절·익절 청산 기록, 화면 사유 번역)입니다.

## 엘리어트 파동 작도 · 3대 법칙 검증

작도 도구 시트(✎ → **파동** 묶음)에 두 가지가 있고, AI 채팅의 **🌊 엘리어트 파동** 프리셋과 같은 수학을 씁니다.

| 도구(`type`) | 점 | 하는 일 |
|---|---|---|
| `elliott5` | 0-1-2-3-4-5 (6점) | 임펄스 파동. 방향은 `p1 > p0` 이면 상승, 작으면 하락으로 자동 판정 |
| `elliott3` | 0-A-B-C (4점) | 조정 파동. `B/A` 되돌림과 `C/A` 확장 비율을 자동 표기 |

- **찍는 법**: 점을 차례로 탭하거나, 누른 채 끌어 놓은 자리에 한 점씩 찍습니다. 진행 중에도 선·번호·피보나치 비율이 미리 보이고, 마지막 점을 찍으면 저장됩니다(찍는 도중 [취소]로 접기).
- **3대 절대 법칙 실시간 검증**(작도 중·핸들 드래그 중 모두):
  1. **2파 이탈** — 상승 `p2 ≤ p0`, 하락 `p2 ≥ p0` 이면 위반
  2. **3파 최단** — `|p3-p2|` 가 `|p1-p0|`·`|p5-p4|` 보다 둘 다 작으면 위반
  3. **1·4파 겹침** — 상승 `p4 ≤ p1`, 하락 `p4 ≥ p1` 이면 위반
  어긴 파동 선은 **빨간 점선**으로 바뀌고 위쪽 배지에 `⚠️ 1·4파 겹침` 처럼 사유가, 모두 통과하면 `✅ 법칙 적합` 이 붙습니다. 선택 바에도 같은 문구와 피보나치 비율이 나옵니다.
- **피보나치 자동 라벨**: `②`(2파/1파) · `③`(3파/1파) · `④`(4파/3파) · `⑤`(5파/1파). 측정값이 표준값(0.236·0.382·0.5·0.618·0.786·1·1.272·1.618·2·2.618) 5% 안이면 그 표준값으로(0.617 → `0.618`), 아니면 실제 비율을 셋째 자리까지 적습니다.
- **무효화 기준**: 0점 가격에 점선과 `무효화 <가격>` 라벨을 함께 그립니다(주 시나리오는 빨간색, 대체 시나리오는 보라색).
- 기존 드로잉과 똑같이 동작합니다 — 원형 핸들로 점 이동·본체 이동, 자석(🧲), 복제(📋), 잠금/숨기기, 지우개/실행취소, `localStorage` 저장, 차트 PNG 에 포함.

### AI 참고 파동 스케치 — 주 시나리오 + 대체 시나리오

- 프리셋 **🌊 엘리어트 파동**(또는 "엘리어트 파동 그려줘"·"파동 셈 보여줘"·"draw the elliott wave count") 이면 `POST /api/ai-chat` 이 `draw: "elliott"` 로 처리됩니다.
- 서버는 확정봉 200개의 **종가 ZigZag 변곡점**(최소 변동폭 `ELLIOTT_SWING_PCT` 0.35%)을 뽑아, 점 6개(임펄스)·4개(조정) 창을 최근 것부터 훑으며 3대 법칙을 통과하는 후보를 고릅니다. 점수는 3파가 1파를 넘었는지·2파 되돌림·3파 확장·5파 크기로 매기고, 최근 몇 스윙 안에서 끝나는 후보를 우선합니다.
- 그중 점수가 가장 높은 하나가 **주 시나리오(Main)**, 주 시나리오와 겹치지 않는 유효 후보 중 점수가 가장 높은 하나가 **대체 시나리오(Alt)** 입니다(`elliott_alt_pick()`). 대체 후보 고르는 순서: ① 방향이 반대(+2.5) → ② 파동 유형이 다름(임펄스 ↔ 조정, +1.0) → 시작점이 같으면 감점(−1.2)·끝점이 같으면 감점(−0.6) → 주 시나리오보다 오래 전에 끝난 셈은 봉당 0.02점(최대 −2.2). 같은 창(같은 점들)은 후보에서 아예 뺍니다. 둘 다 3대 법칙(임펄스) 또는 B 미이탈(조정)을 통과한 객관적 후보입니다.
- 고른 후보는 `actions: [{type: "elliott5"|"elliott3", scenario: "main"|"alt", tag: "대체 ABC", points: [{t, p}...]}]` 로 내려와 차트에 그리기 도형으로 올라갑니다(그리기·지우기·복사 모두 기존 도구 그대로).
- **비교 토글 바**: 두 시나리오가 차트에 함께 있으면 차트 오른쪽 위에 `🌊 [① 주 시나리오] [② 대체 시나리오] [둘 다] ✕` 바가 뜹니다. `①`은 주 시나리오만, `②`는 대체 시나리오만(보라 반투명 점선), `둘 다`는 겹쳐서 비교합니다. 고른 상태는 `localStorage`(`cc2:elScen`)에 남고, 한 도형을 지우거나 ✕를 누르면 바가 숨습니다. 가려 둔 시나리오는 지우개·핸들 선택에도 잡히지 않습니다.
- 답변 끝에는 **반드시** `🌊 주 시나리오(Main)` 과 `🔄 대체 시나리오(Alt)` 문단이 각자의 **무효화 기준 가격**과 함께 붙고(대체 후보가 없으면 그렇다고 밝힙니다), "주 시나리오가 무효화되면 대체 시나리오 관점으로 전환" 안내와 "파동 셈은 사람마다 다를 수 있는 참고 도구" 문장이 KR/EN/JA 로 이어집니다(`elliott_answer()`). 제미나이가 답한 경우에도 같은 문단을 덧붙입니다. 매매·진입 리딩 표현은 쓰지 않습니다.
- 후보가 없으면 `actionsNote` 로 이유를 알리고, 작도 도구로 직접 찍도록 안내합니다.

코드 위치: 법칙·비율·ZigZag·후보 고르기·답변 문구는 `app.py` 의 `zigzag_swings` / `elliott5_check` / `elliott5_fib` / `elliott3_check` / `elliott5_candidates` / `elliott3_candidates` / `elliott_alt_pick` / `_elliott_scenes` / `_elliott_actions` / `elliott_answer`, 화면 쪽 실시간 검증·작도·비교 바는 `index.html` 의 `elCheck` / `elFib5` / `drawElliott` / `syncElBar` / `setElScen`. 두 곳의 식은 같게 유지합니다(한쪽을 고치면 다른 쪽도 함께).

## 배포 방법

앱 파일이 저장소 루트에 있으므로 **Root Directory / Root Path 는 비워 두거나 `/`(저장소 루트)** 로 지정하면 됩니다.
시작 명령은 `Procfile` 을 읽는 서비스면 그대로 두고, 직접 입력하는 서비스면 아래 명령을 넣으세요.

```
gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4
```

### 1) Render (무료 플랜 가능)

1. 코드를 GitHub 저장소(`ljh5494/ai-chart`, `main` 브랜치)에 올립니다.
2. <https://dashboard.render.com> → **New +** → **Web Service** → 저장소 선택.
3. 입력값:
   - **Name**: 원하는 이름(예: `ai-chart`)
   - **Region**: Singapore 권장(한국에서 가장 가깝습니다)
   - **Root Directory**: 비워 두기(저장소 루트)
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4`
   - **Instance Type**: Free
4. **Environment** 탭 → **Add Environment Variable** → `GEMINI_API_KEY` = AI Studio 키.
   (키 없이 올려도 사이트는 뜹니다. 나중에 추가해도 됩니다.)
5. **Create Web Service** → 첫 빌드가 끝나면 `https://<이름>.onrender.com` 으로 접속.
6. 무료 플랜은 15분 미접속 시 잠들고, 다음 접속에 30~60초 걸립니다. 첫 화면이 늦게 뜨면 잠깐 기다리세요.

### 2) Cloudtype (한국 리전, 무료 플랜)

1. <https://cloudtype.io> 가입 → **새 프로젝트** → **GitHub 저장소 연결**.
2. **Python** 템플릿 선택 → 저장소·브랜치 선택(`main`).
3. **Root Directory**: 비워 두기(저장소 루트)
4. **빌드 명령**: `pip install -r requirements.txt`
5. **시작 명령**: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4`
   (Cloudtype은 `$PORT` 대신 `--bind 0.0.0.0:8080` + **포트번호 8080** 지정이 더 확실합니다. 실행 로그의 안내 포트를 따르세요.)
6. **환경변수**에 `GEMINI_API_KEY` 추가.
7. **배포** → 생성된 도메인(예: `https://<이름>.cloudtype.app`)으로 접속.
8. 무료 플랜은 일정 시간 미접속 시 슬립 상태가 됩니다. 로그에서 재기동을 확인하세요.

### 3) Railway

1. <https://railway.app> → **New Project** → **Deploy from GitHub repo**.
2. 저장소를 고르고, 서비스 **Settings** 에서:
   - **Root Directory**: 비워 두기(저장소 루트)
   - Railway는 `Procfile` 의 `web:` 줄을 자동으로 시작 명령으로 씁니다. 비어 있으면 `Start Command` 에 위 gunicorn 명령을 직접 넣으세요.
3. **Variables** 탭 → **New Variable** → `GEMINI_API_KEY` = AI Studio 키.
4. **Settings → Networking → Generate Domain** 으로 공개 주소를 만듭니다(없으면 외부에서 접속 불가).
5. 무료 크레딧이 소진되면 서비스가 멈춥니다. 사용량을 확인하세요.

### 배포 후 확인

```bash
curl -s https://<주소>/healthz                      # {"ok": true}
curl -s https://<주소>/api/load | head -c 200       # markets/stocks/serverAi
curl -s -o /dev/null -w '%{http_code}\n' https://<주소>/app.py   # 404 여야 함
curl -s https://<주소>/api/alerts/config            # enabled·botUsername·maxFree
curl -s https://<주소>/api/alerts/health            # 봇·감시 상태·알림 수(비밀값 없음)
curl -s https://<주소>/ | grep -o 'G-[A-Z0-9]\{8,\}' | head -1   # GA4 측정 ID 가 화면에 실려 있는지
```

## 테스트

```bash
cd ai-chart
python3 -m unittest discover -s tests -v     # 682개 — 네트워크를 부르지 않는다
```

- `tests/test_alerts.py` — 선 알림 판정·텔레그램·Pro 코드·flock 저장
- `tests/test_ai_limits.py` — AI 호출 한도·방문자 국가 판별
- `tests/test_exchanges.py` — 6개 거래소 심볼 해석·캔들 정규화·페이지 넘김·시세·라우트
- `tests/test_candle_1000.py` — 처음 봉 1,000개(서버 상한 1,200·OKX 300/100봉 이어 받기·업비트 200봉 다섯 쪽·바이낸스 한 번·Yahoo 구간 넓히기·실시간 2봉 유지·첫 화면 90봉 유지)
- `tests/test_elliott.py` — ZigZag 변곡점·3대 절대 법칙(상승/하락·위반별)·피보나치 비율·참고 스케치(무효화·문구·언어)·주/대체 시나리오 2개(서로 다름·법칙 통과·`scenario` 필드·답변 문구)·작도 의도 인식
- `tests/test_split_pane_indicators.py` — 2개 화면에서 두 칸이 각자 RSI·MACD 패널을 동시에(칸별 지표·패널·머리·높이)·'시간봉 같이 바꾸기' 기본 꺼짐(따로 보기, 저장 버전 v)·차트 엔진 라이선스 고지(attributionLogo·Apache 2.0·TradingView 링크)·초보자 원터치 알림 프리셋(4개 언어, 매매 권유 표현 없음)
- `tests/test_tv_mobile_ui.py` — 트레이딩뷰 모바일 스타일 UI: 지표 빠른 조작 바(숨기기·설정·삭제·더보기)·숨김은 삭제가 아님·보조지표 머리/두 값·범례 접기·↶ 복귀·알약형 하단 바와 예전 기능 보존·RSI 30~70 밴드와 70/50/30 점선·선택 마커
- `tests/test_indicators_5pack.py` — 보조지표 5종 풀세트(2027-01-01): VWAP·Supertrend(본판 오버레이)·Stoch RSI·ATR·OBV(하단 패널) 계산 정확도(quickjs로 실제 함수 실행)·패널 5종 마크업/머리/십자선 추적·설정(기간·배수·두께·리셋)·숨기기/삭제·2개 화면 칸별 패널·5개 언어·`cc2:in:<봉>` 하위 호환·여러 패널이 열렸을 때 높이 자동 축소·web-chart 동기화
- `tests/test_watch_fullscreen.py` — 종목 목록 풀스크린(`.sheet.full`·안전영역·720px)·검색→탭→정렬→광고→목록 순서·`✕` 닫기·⠿ 핸들 드래그(예전 ▲▼ 없음)·`watchReorder` 저장과 가려진 행 보존·광고 자리 68px·**닫히지 않음**·4개 언어·플래그 7색과 필터
- `tests/test_ad_fixed_and_shortcuts.py` — 광고칸 영구 고정(닫기·하루 숨김 없음, `pinAdSlot` 이 예전 저장값 청소, 목록 스크롤 상자 밖 고정 줄) · 트레이딩뷰 단축키(`/`·Alt 조합·Delete·Ctrl+Z/Y·이동·확대·Space·1~7·글자 검색·Esc 순서) · 입력창 보호 · `?` 안내 창 5개 언어 22줄

## 로컬에서 실행

```bash
cd ai-chart
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
GEMINI_API_KEY=AIza... PORT=8765 python3 app.py     # 또는: gunicorn app:app --bind 0.0.0.0:8765
# 브라우저에서 http://127.0.0.1:8765
```

## 참고

- 외부 시세 API 키는 필요 없습니다(OKX·Yahoo Finance 공개 API). 다만 클라우드 리전에 따라 OKX가 차단될 수 있습니다.
  `/api/load` 가 502 `markets_unavailable` 을 돌려주면 US/Singapore 리전으로 바꿔 보세요.
- 캐시는 컨테이너 재시작 시 사라집니다(성능에만 영향). 텔레그램 알림 목록도 `/tmp` 에 있어 재시작 때 비워집니다.

## 라이선스 · 오픈소스 고지

- 차트 엔진: **TradingView Lightweight Charts™** — Copyright (c) TradingView, Inc., [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).
  전문은 [`vendor/lightweight-charts.standalone.production.js`](vendor/lightweight-charts.standalone.production.js) 머리말과
  [`vendor/NOTICE`](vendor/NOTICE) 에 있습니다. 차트를 만들 때 `layout.attributionLogo` 를 켜 두고, 화면의
  `☕ 이 차트를 만든 사람` 창에도 엔진 이름·저작권자·[tradingview.com](https://www.tradingview.com/) 링크를 함께 적습니다.
- 나머지 코드(`app.py`, `index.html`)는 이 저장소의 것입니다.
- 무료 플랜의 슬립·콜드스타트를 피하려면 유료 인스턴스나 주기적 헬스체크 핑을 쓰세요.
- 이 사이트는 투자 정보 참고용이며 매수·매도 추천이 아닙니다.
