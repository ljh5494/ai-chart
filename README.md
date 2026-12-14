# 시세 차트 · AI 코인·주식 분석 — 독립 웹 서버 배포판

코인(OKX) + 미국·한국 주식·지수·금·환율(Yahoo Finance) 시세를 한 화면에서 보는 차트 사이트입니다.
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
  requirements.txt                              flask / requests / gunicorn
  Procfile                                      gunicorn 실행 명령
  README.md                                     이 문서
```

## 미니앱과 달라진 점

| 항목 | 미니앱(coin-chart) | 웹 배포판(web-chart) |
|---|---|---|
| 정적 파일 | Pickle 앱이 파일을 직접 읽어 표시 | `GET /`, `GET /draw-geom.js`, `GET /vendor/<파일>` 라우트로 서버가 내보냄 |
| 소스 노출 | 앱 내부 파일 | `app.py`·`requirements.txt`·`Procfile`·캐시 파일은 **어떤 경로로도 접근 불가**(화이트리스트 라우트만 존재, `/app.py` → 404) |
| 캐시 위치 | 앱 폴더 아래 `cache/` | `DATA_DIR`(기본 `/tmp/web_chart_cache`) 아래 `cache/` |
| 첫 데이터 | Pickle이 `window.initialData` 주입 | 브라우저가 `GET api/load` 를 직접 호출 |
| AI 키 | 방문자가 자기 키 입력 | 서버 환경변수 `GEMINI_API_KEY` 가 있으면 키 없이 바로 Gemini, 방문자가 자기 키를 넣으면 그 키 우선 |
| `prompt:` 링크 | Pickle 앱에 질문 전달 | 사이트 자체 AI 채팅으로 질문 전송 |

### 화면·API

- 화면: `/`
- API: `/api/load`, `/api/tickers`, `/api/stock-tickers`, `/api/search`, `/api/candles`,
  `/api/kimp`, `/api/screener`, `/api/ai-brief`, `/api/news`, `/api/ai-chat`(POST), `/api/market-pulse`
- 상태 확인: `/healthz` → `{"ok": true}` (외부 API를 부르지 않고 즉시 응답)

## 환경변수

| 이름 | 필수 | 설명 |
|---|---|---|
| `GEMINI_API_KEY` | 선택 | Google AI Studio 키(`AIza…`). 넣으면 방문자가 키를 입력하지 않아도 AI 채팅이 Gemini로 답합니다. 없으면 사이트 내장 분석으로만 답합니다(차트·시세·뉴스는 그대로 동작). |
| `DATA_DIR` | 선택 | 캐시 폴더의 상위 경로. 기본 `/tmp/web_chart_cache`. |
| `PORT` | 자동 | Render·Railway·Cloudtype이 주입합니다. Procfile이 이 값을 씁니다. |

키는 서버가 응답·로그·화면 어디에도 내보내지 않습니다. `/api/load` 에는 `serverAi: true|false` 불리언만 내려갑니다.
키를 바꾸려면 호스팅 콘솔에서 환경변수 값만 고치고 재배포하면 됩니다(코드 수정 없음).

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
```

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
- 캐시는 컨테이너 재시작 시 사라집니다(성능에만 영향, 기능 문제 없음).
- 무료 플랜의 슬립·콜드스타트를 피하려면 유료 인스턴스나 주기적 헬스체크 핑을 쓰세요.
- 이 사이트는 투자 정보 참고용이며 매수·매도 추천이 아닙니다.
