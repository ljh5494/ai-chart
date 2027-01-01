"""시세 차트 웹 서버 — 코인(OKX) + 미국·한국 주식·지수·금·환율(Yahoo Finance).

독립 웹 배포판(web-chart). 미니앱(coin-chart)과 같은 데이터·화면을 쓰되,
누구나 접속하는 일반 웹 서버에서 돌도록 다음만 다르다.
  - `GET /`·`/draw-geom.js`·`/vendor/<path>` 로 정적 파일을 직접 내보낸다.
    화이트리스트 라우트만 열어 두어 소스(app.py·requirements.txt·Procfile 등)와
    캐시 파일은 어떤 경로로도 노출되지 않는다.
  - 캐시는 `DATA_DIR`(기본 /tmp/web_chart_cache) 아래에 쓴다. 클라우드 컨테이너는
    앱 디렉터리가 읽기 전용이거나 재배포 때 초기화되므로 /tmp 를 기본값으로 둔다.
  - 서버 환경변수 `GEMINI_API_KEY` 가 있으면 방문자가 키를 넣지 않아도 제미나이로
    답한다. 키 값 자체는 응답·로그·화면 어디에도 내보내지 않고, `/api/load` 에
    `serverAi` 불리언만 내려준다.

---

코인(OKX) + 미국·한국 주식·지수·금·환율(Yahoo Finance).

코인: OKX 글로벌 거래소 USDT/USDC 현물 마켓.
이 환경에서 바이낸스는 지역 제한(HTTP 451), 바이비트는 국가 차단(403),
게이트아이오는 응답 없음, MEXC는 마켓 목록이 6초 이상 걸려 제외했다.
OKX 공개 API는 0.1~0.5초에 응답하고 USDT 493개 / USDC 312개 현물 마켓과
1m~1w 캔들, 과거 캔들 페이징(`after`)을 모두 제공해 이곳을 쓴다.

주식·지수·금·환율: Yahoo Finance Chart/Search API 가 이 환경에서 0.05~0.1초로
응답한다(짧은 User-Agent 만 통과. 긴 Chrome UA·curl 은 429). 한국 종목(.KS/.KQ)도
같은 API 로 원화 시세가 온다. v7/quote 는 401 이라 종목별 chart meta 로 시세를 만든다.

응답 크기(192KB)와 10초 타임아웃을 지키기 위해 OKX 원본 응답에서 필요한 필드만
골라 짧은 키로 줄이고, 마켓 목록/시세/캔들은 파일 캐시로 재사용한다.

김치프리미엄은 업비트 KRW 시세와 OKX USDT 시세×원·달러 환율로 계산한다(코인 전용).
환율은 두나무 시세 CDN(quotation-api-cdn.dunamu.com)이 이 환경에서 이름 해석이
되지 않아, 실시간 값(regularMarketTime 이 수 초 이내)을 주는 Yahoo Finance
KRW=X 를 1순위로, 일별 갱신인 open.er-api.com 을 2순위로 둔다.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import datetime, timedelta, timezone

import base64
import copy
import gzip
import hashlib
import html
import ipaddress
import json
import math
import os
import re
import secrets
import threading
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote as _url_quote

try:
    import fcntl  # 워커끼리 통계 파일을 나눠 쓸 때 쓰는 파일 잠금(리눅스 전용)
except ImportError:  # pragma: no cover - 이 배포 환경은 항상 리눅스다
    fcntl = None

import requests
from flask import Flask, has_request_context, jsonify, redirect, request, send_from_directory, Response

# static_folder=None: Flask 기본 static 라우트(/static/<path>)를 끈다.
# 정적 파일은 아래 화이트리스트 라우트 세 개로만 나간다(app.py 등 소스는 어떤 경로로도 접근 불가).
app = Flask(__name__, static_folder=None)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")

DATA_DIR = os.environ.get("DATA_DIR", "/tmp/web_chart_cache")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
# 서버 공용 제미나이 키. 값은 절대 응답·로그·화면에 내보내지 않는다(bool 로만 알린다).
ENV_GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

# 서버 키로 부르는 AI 채팅은 호출마다 비용이 든다. 방문자(IP 해시)당 한도를 두어
# 한 사람이 몰아서 쓰거나 봇이 긁어도 요금이 새지 않게 한다(방문자가 자기 키를 넣으면 제한 없음).
AI_RATE_MIN = max(1, int(os.environ.get("AI_RATE_MIN", "6") or 6))     # 1분에 몇 번
AI_RATE_DAY = max(1, int(os.environ.get("AI_RATE_DAY", "40") or 40))   # 하루에 몇 번
AI_RATE_WINDOW = 60                                                     # 분당 창(초)

# 거래소 초대(레퍼럴) 링크. 화면(index.html)에는 절대 싣지 않고, 방문자 국가를 확인해
# 해외(비-KR·비-JP) 방문자이면서 화면 언어가 한국어·일본어가 아닐 때만 /api/load 의 refLinks 로 내려준다.
# (한국어 화면·한국 IP: 특금법상 가상자산 사업자 홍보로 읽힐 여지 차단.
#  일본어 화면·일본 IP: 일본 금융청 규제·네오앱(neoapp.jp) 심사 기준 대응으로 2026-12-18 추가.)
# 주소를 바꾸려면 Render 환경변수 OKX_REF_URL / BINANCE_REF_URL 만 고치면 된다.
OKX_REF_URL = os.environ.get("OKX_REF_URL", "https://okx.com/join/WTSPLKML").strip()
BINANCE_REF_URL = os.environ.get(
    "BINANCE_REF_URL", "https://www.binance.com/activity/referral-entry/CPA?ref=CPA_008K5NE5J7").strip()
IP_COUNTRY_TTL = 6 * 3600      # 국가 조회 결과 6시간 캐시
IP_COUNTRY_FAIL_TTL = 600      # 확인 실패는 10분만 기억(그 뒤 다시 시도)
IP_COUNTRY_TIMEOUT = 1.0       # 조회 한 번에 1초를 넘기지 않는다

# OKX 공개 API 도메인. Render 무료 서버가 쓰는 IP 에서 www.okx.com 이 잠깐 안 풀리거나
# 응답하지 않을 때가 있고, 예전 대체 도메인 aws.okx.com 은 지금 DNS 자체가 없다.
# 그래서 실제로 열려 있는 미러를 여러 개 두고, 마지막으로 성공한 도메인을 기억해 먼저 쓴다.
OKX_HOSTS = ("https://www.okx.com", "https://app.okx.com", "https://us.okx.com",
             "https://eea.okx.com", "https://www.okx.cab")
_OKX_GOOD_HOST = OKX_HOSTS[0]
_OKX_DOWN_UNTIL = 0.0     # 모든 도메인이 실패한 직후 잠깐은 다시 두드리지 않는다(초)
# 스크리너(40종)·펀딩비(24종)처럼 여러 종목을 한꺼번에 부를 때 쓰는 가벼운 회로(2026-12-20).
# OKX 레이트리밋(429)이나 지연이 오면 그 호스트를 잠깐 쉬게 하고, 실패가 이어지면
# 대량 호출만 멈춰 대체 거래소(비트겟)나 지난 캐시로 넘어간다(차트 캔들 _get 은 그대로 둔다).
_OKX_HOST_DOWN = {}       # host -> 쉬는 기간이 끝나는 시각
_OKX_BULK_DOWN_UNTIL = 0.0
_OKX_BULK_FAILS = 0
OKX_BULK_TIMEOUT = 2.2    # 대량 호출 한 건의 최대 대기(초)
OKX_HOST_PENALTY = 12.0   # 429·타임아웃이 난 호스트를 건너뛰는 시간(초)
OKX_BULK_DOWN = 12.0      # 대량 호출 실패가 이어질 때 OKX 를 쉬는 시간(초)
OKX_BULK_FAIL_LIMIT = 3   # 이만큼 연달아 실패하면 대량 호출 회로를 연다
HEADERS = {"Accept": "application/json", "User-Agent": "pickle-coin-chart/2.0"}
# 대량 호출(스크리너 40종·펀딩비 24종)은 연결을 재사용한다. requests.get 은 호출마다
# 새 Session 을 만들어 매번 TCP+TLS 핸드셰이크를 하고, Render 무료 0.15 CPU 에서는
# 4~6개만 동시에 해도 핸드셰이크가 타임아웃(1.5초)을 넘겨 쓰레드가 줄줄이 실패했다.
# 연결을 하나로 풀(pool)에 두고 다시 쓰면 핸드셰이크는 호스트당 한 번뿐이다.
_BULK_SESSION = requests.Session()
_BULK_SESSION.mount("https://", requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=8))
# 대량 호출이 어디서 막히는지 세는 진단용 숫자(?diag=1 응답에만 붙는다).
_BULK_DIAG = {"okx_ok": 0, "okx_429": 0, "okx_err": 0, "bg_ok": 0, "bg_429": 0, "bg_err": 0,
              "last_okx": "", "last_bg": ""}
TIMEOUT = 5
# 한 요청이 쓸 수 있는 전체 시간(대체 도메인 재시도 포함). 앱의 10초 제한을 넘기지 않는다.
DEADLINE = 8.0

# 김프/레이더용 외부 시세
WEB_HEADERS = {
    "Accept": "application/json",
    # iPhone UA 로 Yahoo 를 부르면 429 가 오고, 짧은 UA 는 통과한다. 하나로 통일한다.
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
}
FX_NAVER = "https://api.stock.naver.com/marketindex/exchange/FX_USDKRW"
FX_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/KRW=X"
FX_ERAPI = "https://open.er-api.com/v6/latest/USD"
UPBIT_TICKER = "https://api.upbit.com/v1/ticker/all"
FX_TTL = 300        # 환율 5분 파일 캐시
UPBIT_TTL = 8       # 업비트 전체 시세 8초 파일 캐시(초당 요청 제한 보호)
SCREEN_TTL = 45     # 스크리너 결과 45초 파일 캐시
SCAN_ROW_TTL = 180  # 종목별 RSI 스캔 결과 3분 캐시 — 새로고침마다 40종을 다시 부르지 않는다
SCREEN_TOP = 40     # 거래대금 상위 40종 스캔
SCREEN_JOB_BUDGET = 16.0  # 뒤에서 도는 스캔이 40종을 다 돌 시간(초). 응답은 이걸 기다리지 않는다
SCREEN_INLINE_WAIT = 4.6  # 한 번도 성공한 적 없는 콜드 요청만 첫 스캔을 이만큼 기다린다
SCREEN_QUOTES_MAX_AGE = 90  # 레이더 후보(거래대금 상위 40종)는 시세가 이만큼 낡아도 쓴다
SCREEN_WORKERS = 4      # 동시 스캔 스레드(8 → 4: 무료 0.15 CPU·핸드셰이크 경합 줄임)
BG_BULK_TIMEOUT = 2.2   # 비트겟 대체 호출 한 건의 최대 대기(초)
BG_BULK_DOWN = 10.0     # 비트겟 429 가 이어질 때 쉬는 시간(초)
BG_BULK_FAIL_LIMIT = 3

QUOTES = ("USDT", "USDC")
MARKET_RE = re.compile(r"^[A-Z0-9]{1,12}(USDT|USDC)$")

# 앱 타임프레임 -> (OKX bar, 초)
# 1D/1W는 UTC 기준 봉(1Dutc/1Wutc)을 써서 거래소 현지시간과 어긋나지 않게 한다.
TIMEFRAMES = {
    "1m": ("1m", 60),
    "5m": ("5m", 300),
    "15m": ("15m", 900),
    "1h": ("1H", 3600),
    "4h": ("4H", 14400),
    "1d": ("1Dutc", 86400),
    "1w": ("1Wutc", 604800),
}

# OKX는 코인 한글 이름을 주지 않아, 자주 보는 코인만 이름을 붙이고 나머지는 심볼로 보여준다.
NAMES = {
    "BTC": "비트코인", "ETH": "이더리움", "XRP": "리플", "SOL": "솔라나", "DOGE": "도지코인",
    "ADA": "에이다", "TRX": "트론", "BNB": "바이낸스코인", "LINK": "체인링크", "AVAX": "아발란체",
    "DOT": "폴카닷", "LTC": "라이트코인", "BCH": "비트코인캐시", "SHIB": "시바이누", "SUI": "수이",
    "APT": "앱토스", "TON": "톤코인", "NEAR": "니어프로토콜", "UNI": "유니스왑", "ATOM": "코스모스",
    "ETC": "이더리움클래식", "FIL": "파일코인", "ARB": "아비트럼", "OP": "옵티미즘", "INJ": "인젝티브",
    "SEI": "세이", "TIA": "셀레스티아", "PEPE": "페페", "WIF": "도그위햇", "BONK": "봉크",
    "HBAR": "헤데라", "ICP": "인터넷컴퓨터", "ALGO": "알고랜드", "VET": "비체인", "SAND": "샌드박스",
    "MANA": "디센트럴랜드", "AXS": "액시인피니티", "GRT": "더그래프", "AAVE": "에이브", "MKR": "메이커",
    "CRV": "커브", "LDO": "리도다오", "STX": "스택스", "RENDER": "렌더", "FET": "페치",
    "TAO": "비트텐서", "KAS": "카스파", "XLM": "스텔라루멘", "EOS": "이오스", "XTZ": "테조스",
    "THETA": "세타", "CHZ": "칠리즈", "ENJ": "엔진코인", "FLOW": "플로우", "IMX": "이뮤터블엑스",
    "RUNE": "토르체인", "KAVA": "카바", "ZEC": "지캐시", "DASH": "대시", "XMR": "모네로",
    "WLD": "월드코인", "JUP": "주피터", "PYTH": "피스네트워크", "ONDO": "온도파이낸스", "ENA": "에테나",
    "ETHFI": "에더파이", "JTO": "지토", "BLUR": "블러", "GMX": "지엠엑스", "DYDX": "디와이디엑스",
    "SNX": "신세틱스", "COMP": "컴파운드", "SUSHI": "스시스왑", "ANKR": "앵커", "CELO": "셀로",
    "ROSE": "오아시스", "MINA": "미나", "KSM": "쿠사마", "GLMR": "문빔", "ASTR": "아스타",
    "ZIL": "질리카", "IOTA": "아이오타", "NEO": "네오", "QTUM": "큐텀", "BAT": "베이직어텐션토큰",
    "ZRX": "제로엑스", "ENS": "이더리움네임서비스", "LPT": "라이브피어", "RPL": "로켓풀",
    "PENDLE": "펜들", "EIGEN": "아이겐레이어", "MOVE": "무브", "USDC": "USD코인", "USDT": "테더",
}


# --------------------------------------------------------------------------- 캐시
def _cache_read(name, ttl):
    path = os.path.join(CACHE_DIR, name + ".json")
    try:
        if time.time() - os.stat(path).st_mtime > ttl:
            return None
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return None


def _cache_write(name, obj):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        # 워커가 여러 개(gunicorn --workers 2)라 임시 파일 이름을 프로세스마다 다르게 둔다.
        # 같은 임시 파일을 동시에 쓰면 반쯤 쓴 JSON 이 남을 수 있다.
        tmp = os.path.join(CACHE_DIR, "%s.%d.tmp" % (name, os.getpid()))
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(obj, fp, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, os.path.join(CACHE_DIR, name + ".json"))
    except Exception:
        pass


# --------------------------------------------------------------------------- 방문·클릭 통계
# "몇 명 들어왔는지"만 세는 최소 카운터. 로그인·광고 없이 숫자 몇 개만 남긴다.
#   pv           화면이 열린 횟수(페이지뷰)
#   uv           방문자 수 — (IP+브라우저)를 무작위 salt 로 해시한 16자 집합의 크기
#   okx_clicks     OKX 레퍼럴 링크 클릭 수
#   binance_clicks Binance 레퍼럴 링크 클릭 수
#   share_clicks 공유 버튼 클릭 수
#   sources      유입 경로별 방문 수 {"blog": 3, "dc-us": 5} — 주소의 ?r= 값
# gunicorn 워커가 2개라 프로세스 메모리에만 두면 숫자가 갈라진다. 같은 컨테이너가
# 공유하는 DATA_DIR(/tmp) 아래 한 파일에 flock 을 걸고 더한다. 남기는 개인정보는
# 되돌릴 수 없는 해시뿐이고, 배포·슬립 재시작 때 /tmp 가 비면 0에서 다시 센다.
STATS_PATH = os.path.join(DATA_DIR, "stats.json")
_STATS_LOCK = threading.Lock()
_UV_MAX = 5000          # 방문자 해시를 이만큼만 보관한다(파일이 무한정 커지지 않게)
# 유입 경로 이름(?r=)으로 받아 주는 모양. 이 밖의 값은 버린다.
_REF_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
_SOURCES_MAX = 200      # 경로 이름을 이만큼만 보관한다(장난으로 파일이 커지지 않게)
# ── 🎮 투자 게임 이용자 집계 (2026-12-19) ─────────────────────────────
# 게임 시트를 연 사람(game_open) · 판을 시작한 사람(game_start) · 실제 매매 진입(game_trade) · 판 종료(game_finish).
# 방문자와 똑같이 IP·브라우저 해시(같은 salt)로만 중복을 지우고, 남기는 값은 숫자뿐이다.
GAME_EVENTS = ("game_open", "game_start", "game_trade", "game_finish")
GAME_MODES = ("ai", "surv", "duel", "mil")
GAME_ENTRIES = ("auto", "hook", "button", "duel_link")
GAME_COUNT_KEYS = {"game_start": "starts", "game_trade": "trades", "game_finish": "finishes"}
# ── 📱 홈 화면 앱 추가(A2HS)·PWA 실행 집계 (2026-12-22) ─────────────────────
# 홈 화면 추가 안내 팝업을 연 사람(a2hs_open) · 주소 복사(a2hs_copy) · 바로 설치하기 클릭/결과(a2hs_install) ·
# 홈 화면 아이콘(standalone)으로 연 사람(pwa_launch). 방문자·게임과 같은 익명 해시로 중복만 지우고 숫자만 남긴다.
A2HS_EVENTS = ("a2hs_open", "a2hs_copy", "a2hs_install", "pwa_launch")
A2HS_LOCS = ("bottom", "drawer", "about")
A2HS_OUTCOMES = ("accepted", "dismissed")
A2HS_VIAS = ("prompt", "appinstalled")
KST = timezone(timedelta(hours=9))


def _now_kst():
    return datetime.now(KST).isoformat(timespec="seconds")


# 서버(컨테이너)가 켜진 시각. 집계를 시작한 때를 알려 주는 값으로 쓴다.
PROCESS_STARTED = _now_kst()


def _stats_salt():
    """방문자 해시용 salt. 워커마다 달라지면 같은 사람이 두 번 세어지므로 파일로 공유한다."""
    path = os.path.join(DATA_DIR, "stats.salt")
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            os.write(fd, secrets.token_hex(16).encode("ascii"))
        finally:
            os.close(fd)
    except Exception:
        pass
    try:
        with open(path, "r", encoding="ascii") as fp:
            return fp.read().strip() or "no-salt"
    except Exception:
        return "no-salt"


def _visitor_hash(ip, ua):
    raw = "%s|%s" % (ip or "", (ua or "")[:300])
    return hashlib.sha256((_stats_salt() + raw).encode("utf-8")).hexdigest()[:16]


def _stats_load():
    try:
        with open(STATS_PATH, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


def _stats_save(d):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        # 워커가 여럿이라 임시 파일 이름을 프로세스마다 다르게 둔다.
        tmp = os.path.join(DATA_DIR, "stats.%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(d, fp, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, STATS_PATH)
    except Exception:
        pass


def _game_blank():
    """빈 게임 집계 틀 — 응답에는 항상 모든 키가 0으로 들어간다."""
    return {
        "opens": 0,
        "uv_open": {},
        "uv_play": {},
        "starts": {m: 0 for m in GAME_MODES},
        "trades": {m: 0 for m in GAME_MODES},
        "finishes": {m: 0 for m in GAME_MODES},
        "entries": {e: 0 for e in GAME_ENTRIES},
    }


def _game_norm(g):
    """파일에서 읽은 game 딕셔너리를 빠진 키 없이 정리한다."""
    out = _game_blank()
    if not isinstance(g, dict):
        return out
    try:
        out["opens"] = int(g.get("opens") or 0)
    except (TypeError, ValueError):
        out["opens"] = 0
    for k in ("uv_open", "uv_play"):
        src = g.get(k)
        out[k] = dict(src) if isinstance(src, dict) else {}
    for k in ("starts", "trades", "finishes"):
        src = g.get(k) if isinstance(g.get(k), dict) else {}
        for m in GAME_MODES:
            try:
                out[k][m] = int(src.get(m) or 0)
            except (TypeError, ValueError):
                out[k][m] = 0
    src = g.get("entries") if isinstance(g.get("entries"), dict) else {}
    for e in GAME_ENTRIES:
        try:
            out["entries"][e] = int(src.get(e) or 0)
        except (TypeError, ValueError):
            out["entries"][e] = 0
    return out


def _game_stats(d):
    """화면에 내보내는 게임 집계 — 익명 해시 집합의 크기와 횟수 숫자뿐."""
    g = _game_norm(d.get("game") if isinstance(d, dict) else None)
    return {
        "unique_openers": len(g["uv_open"]),
        "unique_players": len(g["uv_play"]),
        "opens": g["opens"],
        "starts": g["starts"],
        "trades": g["trades"],
        "finishes": g["finishes"],
        "entries": g["entries"],
    }


def _a2hs_blank():
    """빈 A2HS·PWA 집계 틀 — 응답에는 항상 모든 키가 0으로 들어간다."""
    return {
        "opens": 0,
        "uv_open": {},
        "copies": 0,
        "install_clicks": 0,
        "install_accepted": 0,
        "pwa_launches": 0,
        "uv_pwa": {},
        "locs": {l: 0 for l in A2HS_LOCS},
    }


def _a2hs_norm(a):
    """파일에서 읽은 a2hs 딕셔너리를 빠진 키 없이 정리한다."""
    out = _a2hs_blank()
    if not isinstance(a, dict):
        return out
    for k in ("opens", "copies", "install_clicks", "install_accepted", "pwa_launches"):
        try:
            out[k] = int(a.get(k) or 0)
        except (TypeError, ValueError):
            out[k] = 0
    for k in ("uv_open", "uv_pwa"):
        src = a.get(k)
        out[k] = dict(src) if isinstance(src, dict) else {}
    src = a.get("locs") if isinstance(a.get("locs"), dict) else {}
    for l in A2HS_LOCS:
        try:
            out["locs"][l] = int(src.get(l) or 0)
        except (TypeError, ValueError):
            out["locs"][l] = 0
    return out


def _a2hs_stats(d):
    """화면에 내보내는 A2HS·PWA 집계 — 익명 해시 집합의 크기와 횟수 숫자뿐."""
    a = _a2hs_norm(d.get("a2hs") if isinstance(d, dict) else None)
    return {
        "opens": a["opens"],
        "unique_openers": len(a["uv_open"]),
        "copies": a["copies"],
        "install_clicks": a["install_clicks"],
        "install_accepted": a["install_accepted"],
        "pwa_launches": a["pwa_launches"],
        "unique_pwa_users": len(a["uv_pwa"]),
        "locations": a["locs"],
    }


def _stats_add(event, ip="", ua="", ref="", mode="", entry="", loc="", outcome="", via=""):
    """이벤트 하나를 세어 파일에 더한다. 워커·스레드끼리 겹치지 않게 잠금을 건다."""
    with _STATS_LOCK:
        lockf = None
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(os.path.join(DATA_DIR, "stats.lock"), "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            d = _stats_load()
            if not d.get("started_at"):
                d["started_at"] = PROCESS_STARTED
            if event == "visit":
                d["pv"] = int(d.get("pv") or 0) + 1
                seen = d.get("uv")
                if not isinstance(seen, dict):
                    seen = {}
                vid = _visitor_hash(ip, ua)
                if vid not in seen:
                    seen[vid] = int(time.time())
                    if len(seen) > _UV_MAX:
                        # 오래된 방문자부터 버린다(그 뒤로는 uv 가 천천히 는다).
                        seen = dict(list(seen.items())[-_UV_MAX:])
                d["uv"] = seen
                # 채널별 유입(?r=blog, ?r=dc-us …). 주소에 표시가 없으면 세지 않는다.
                ref = str(ref or "").strip()
                if _REF_RE.match(ref):
                    src = d.get("sources")
                    if not isinstance(src, dict):
                        src = {}
                    if ref in src or len(src) < _SOURCES_MAX:
                        src[ref] = int(src.get(ref) or 0) + 1
                        d["sources"] = src
            elif event == "okx_click":
                d["okx_clicks"] = int(d.get("okx_clicks") or 0) + 1
            elif event == "binance_click":
                d["binance_clicks"] = int(d.get("binance_clicks") or 0) + 1
            elif event == "share_click":
                d["share_clicks"] = int(d.get("share_clicks") or 0) + 1
            elif event == "share_image":
                d["share_images"] = int(d.get("share_images") or 0) + 1
            elif event in GAME_EVENTS:
                # 🎮 게임 집계 — pv/uv/방문자 해시는 건드리지 않는다(게임 이벤트가 방문 수를 부풀리지 않게).
                g = _game_norm(d.get("game"))
                vid = _visitor_hash(ip, ua)
                if event == "game_open":
                    g["opens"] += 1
                    if entry in GAME_ENTRIES:
                        g["entries"][entry] += 1
                    seen = g["uv_open"]
                    if vid not in seen:
                        seen[vid] = int(time.time())
                        if len(seen) > _UV_MAX:
                            g["uv_open"] = seen = dict(list(seen.items())[-_UV_MAX:])
                elif event in GAME_COUNT_KEYS and mode in GAME_MODES:
                    g[GAME_COUNT_KEYS[event]][mode] += 1
                    if event in ("game_start", "game_trade"):
                        # 판을 시작했거나 실제로 매매한 사람 = 게임 이용자(고유). 연 사람(uv_open)과 따로 센다.
                        seen = g["uv_play"]
                        if vid not in seen:
                            seen[vid] = int(time.time())
                            if len(seen) > _UV_MAX:
                                g["uv_play"] = seen = dict(list(seen.items())[-_UV_MAX:])
                else:
                    return
                d["game"] = g
            elif event in A2HS_EVENTS:
                # 📱 홈 화면 앱 추가·PWA 실행 집계 — pv/uv/방문자 해시/게임 집계는 건드리지 않는다.
                a = _a2hs_norm(d.get("a2hs"))
                vid = _visitor_hash(ip, ua)
                if event == "a2hs_open":
                    a["opens"] += 1
                    if loc in A2HS_LOCS:
                        a["locs"][loc] += 1
                    seen = a["uv_open"]
                    if vid not in seen:
                        seen[vid] = int(time.time())
                        if len(seen) > _UV_MAX:
                            a["uv_open"] = seen = dict(list(seen.items())[-_UV_MAX:])
                elif event == "a2hs_copy":
                    a["copies"] += 1
                elif event == "a2hs_install":
                    if via == "appinstalled":
                        # appinstalled 는 [바로 설치하기] 클릭 없이(브라우저 메뉴 설치) 끝난 경우도 잡는다.
                        # 클릭 수는 늘리지 않고 결과(수락)만 더한다.
                        if outcome == "accepted":
                            a["install_accepted"] += 1
                    else:
                        a["install_clicks"] += 1
                        if outcome == "accepted":
                            a["install_accepted"] += 1
                elif event == "pwa_launch":
                    a["pwa_launches"] += 1
                    seen = a["uv_pwa"]
                    if vid not in seen:
                        seen[vid] = int(time.time())
                        if len(seen) > _UV_MAX:
                            a["uv_pwa"] = seen = dict(list(seen.items())[-_UV_MAX:])
                d["a2hs"] = a
            else:
                return
            _stats_save(d)
        except Exception:
            pass
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:
                pass


# --------------------------------------------------------------------------- OKX
def _fail(code, detail="", status=502):
    return jsonify(error=code, detail=str(detail)[:180]), status


def _get(path, params, timeout=TIMEOUT):
    """OKX 공개 API GET.

    도메인을 하나만 쓰면 그 도메인이 잠깐 안 풀릴 때(DNS 실패) 차트가 통째로 비므로,
    열려 있는 미러를 차례로 시도하고 마지막으로 성공한 도메인을 앞에 둔다. 다 실패하면
    첫 도메인의 이유를 살려서 알린다(예전에는 마지막 대체 도메인의 DNS 오류만 남았다).
    """
    global _OKX_GOOD_HOST, _OKX_DOWN_UNTIL
    if time.time() < _OKX_DOWN_UNTIL:
        raise RuntimeError("okx temporarily unreachable (just failed)")
    hosts = list(OKX_HOSTS)
    if _OKX_GOOD_HOST in hosts:
        hosts.remove(_OKX_GOOD_HOST)
        hosts.insert(0, _OKX_GOOD_HOST)
    start = time.time()
    errors = []
    # 도메인을 다 돌고 시간이 남으면 정상 경로(첫 도메인)를 한 번 더 두드린다 — DNS 한 번 튼 경우가 많다.
    for host in hosts + hosts[:1]:
        left = DEADLINE - (time.time() - start)
        if left < 1.0:
            break
        try:
            res = requests.get(host + path, params=params, timeout=min(timeout, left), headers=HEADERS)
            res.raise_for_status()
            payload = res.json()
            if str(payload.get("code", "0")) != "0":
                raise RuntimeError("okx %s: %s" % (payload.get("code"), payload.get("msg")))
            _OKX_GOOD_HOST = host
            _OKX_DOWN_UNTIL = 0.0
            return payload.get("data") or []
        except Exception as exc:  # noqa: BLE001
            errors.append("%s: %s" % (host.replace("https://", ""), str(exc)[:70]))
    _OKX_DOWN_UNTIL = time.time() + 20        # 20초는 대체 거래소로 바로 넘어간다
    raise RuntimeError("okx unreachable (" + " | ".join(errors[:4]) + ")")


def _okx_bulk_ready():
    now = time.time()
    return now >= _OKX_DOWN_UNTIL and now >= _OKX_BULK_DOWN_UNTIL


def _note_okx_bulk_fail():
    global _OKX_BULK_FAILS, _OKX_BULK_DOWN_UNTIL
    _OKX_BULK_FAILS += 1
    if _OKX_BULK_FAILS >= OKX_BULK_FAIL_LIMIT:
        _OKX_BULK_DOWN_UNTIL = time.time() + OKX_BULK_DOWN


def _okx_bulk_hosts():
    """잠깐 쉬는 호스트를 뺀 OKX 미러 목록. 마지막 성공 호스트(_OKX_GOOD_HOST)가 맨 앞."""
    now = time.time()
    hosts = [h for h in OKX_HOSTS if _OKX_HOST_DOWN.get(h, 0.0) <= now]
    if _OKX_GOOD_HOST in hosts:
        hosts.remove(_OKX_GOOD_HOST)
        hosts.insert(0, _OKX_GOOD_HOST)
    return hosts


def _okx_bulk_get(path, params, deadline, timeout=OKX_BULK_TIMEOUT):
    """스크리너 캔들·펀딩비처럼 여러 종목을 한꺼번에 부를 때 쓰는 가벼운 OKX GET.

    2026-12-20 장애: 40종·24종을 동시에 부르는데 각 스레드가 www.okx.com 부터 5개 미러를
    차례로 돌며 429 뒤 0.5초씩 쉬어, 6.6초/4.5초 예산을 다 쓰고도 한 건도 못 받았다.
    그래서 (1) 마지막 성공 호스트를 먼저 쓰고, (2) 한 요청은 두 곳까지만 시도하며,
    (3) 429·타임아웃이 난 호스트는 _OKX_HOST_DOWN 에 적어 다른 스레드가 건너뛰게 하고,
    (4) 실패가 이어지면 대량 호출 회로(_OKX_BULK_DOWN_UNTIL)를 열어 즉시 대체 거래소로 넘긴다.
    성공하면 _OKX_GOOD_HOST 를 갱신해 차트 캔들(_get)도 같은 호스트를 먼저 쓴다.
    """
    global _OKX_GOOD_HOST, _OKX_DOWN_UNTIL, _OKX_BULK_FAILS
    if not _okx_bulk_ready():
        raise RuntimeError("okx bulk cooling down")
    hosts = _okx_bulk_hosts()
    if not hosts:
        _note_okx_bulk_fail()
        raise RuntimeError("okx hosts cooling down")
    last = ""
    for host in hosts[:2]:
        if not _okx_bulk_ready():
            raise RuntimeError("okx bulk cooling down")
        left = deadline - time.time()
        if left < 0.35:
            raise RuntimeError("okx bulk deadline")
        try:
            res = _BULK_SESSION.get(host + path, params=params,
                                    timeout=min(timeout, left), headers=HEADERS)
            if res.status_code == 429:
                _OKX_HOST_DOWN[host] = time.time() + OKX_HOST_PENALTY
                _note_okx_bulk_fail()
                _BULK_DIAG["okx_429"] += 1
                last = "429"
                continue
            res.raise_for_status()
            body = res.json()
            if str(body.get("code", "0")) != "0":
                # 그 종목만 OKX 가 지원하지 않는 경우(잘못된 instId) — 호스트 탓이 아니다.
                return []
            if host != _OKX_GOOD_HOST:
                _OKX_GOOD_HOST = host
            _OKX_DOWN_UNTIL = 0.0
            _OKX_BULK_FAILS = 0
            _BULK_DIAG["okx_ok"] += 1
            return body.get("data") or []
        except Exception as exc:  # noqa: BLE001
            _OKX_HOST_DOWN[host] = time.time() + OKX_HOST_PENALTY
            _note_okx_bulk_fail()
            _BULK_DIAG["okx_err"] += 1
            _BULK_DIAG["last_okx"] = type(exc).__name__ + ":" + str(exc)[:50]
            last = str(exc)[:70]
    if not _okx_bulk_hosts():
        _OKX_BULK_DOWN_UNTIL = time.time() + OKX_BULK_DOWN
    raise RuntimeError("okx bulk unreachable (%s)" % last)


def _num(value, default=None):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def fetch_markets():
    """USDT·USDC 현물 마켓 목록. 30분 캐시."""
    cached = _cache_read("okx_markets", 1800)
    if cached and isinstance(cached, list) and cached and cached[0].get("q") in QUOTES:
        return cached
    # 전역 대기 잠금(single-flight)을 두지 않는다 — 2026-12-20 밤 Render에서 DNS/연결이
    # 멈춘 스레드 하나가 잠금을 쥐면, 그 잠금을 기다리는 gunicorn 스레드가 모두 멈춰
    # /healthz 까지 막혔다. 캐시가 비면 각자 받되, 실패는 대량 호출 회로와 stale 캐시로 막는다.
    data = _get("/api/v5/public/instruments", {"instType": "SPOT"})
    rows, seen = [], set()
    for item in data:
        if item.get("state") != "live":
            continue
        quote = (item.get("quoteCcy") or "").upper()
        base = (item.get("baseCcy") or "").upper()
        if quote not in QUOTES or not base:
            continue
        market = base + quote
        if market in seen or not MARKET_RE.match(market):
            continue
        seen.add(market)
        rows.append({
            "m": market,
            "k": NAMES.get(base, base),
            "e": base,
            "q": quote,
        })
    # USDT 마켓을 먼저, 그 안에서는 심볼 알파벳 순.
    rows.sort(key=lambda r: (r["q"] != "USDT", r["e"], r["m"]))
    if rows:
        _cache_write("okx_markets", rows)
    return rows


def market_index():
    return {row["m"]: row for row in fetch_markets()}


def _quote_row(item, market):
    price = _num(item.get("last"))
    if not price:
        return None
    # 등락률 기준은 일봉 시가 — OKX sodUtc0 는 UTC 0시(=한국 09:00) 시가라
    # 트레이딩뷰 일봉과 같은 시각에 리셋된다. 값이 비어 있을 때만 24h 시가로 대신한다.
    open_day = _num(item.get("sodUtc0")) or _num(item.get("open24h"))
    rate = ((price - open_day) / open_day) if open_day else 0.0
    return {
        "m": market,
        "p": price,
        "r": round(rate, 6),
        "v": round(_num(item.get("volCcy24h"), 0.0) or 0.0, 2),
        "h": _num(item.get("high24h")),
        "l": _num(item.get("low24h")),
    }


def fetch_quotes():
    """전체 현물 마켓 시세. 등락률은 일봉(UTC 0시·한국 09:00 리셋) 기준, 거래대금은 24h 누적. 3초 캐시."""
    cached = _cache_read("okx_quotes", 3)
    if cached and cached.get("q") and cached.get("x") == "okx":
        return cached
    index = market_index()
    data = _get("/api/v5/market/tickers", {"instType": "SPOT"})
    payload = {"ts": int(time.time()), "x": "okx", "q": []}
    for item in data:
        market = (item.get("instId") or "").replace("-", "")
        if market not in index:
            continue
        row = _quote_row(item, market)
        if row:
            payload["q"].append(row)
    if payload["q"]:
        _cache_write("okx_quotes", payload)
    return payload


def _cache_read_any(name):
    """TTL 을 무시하고 마지막으로 저장된 값을 읽는다(외부 API 장애 때 대체용)."""
    try:
        with open(os.path.join(CACHE_DIR, name + ".json"), "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return None


def _inst_id(market):
    for quote in QUOTES:
        if market.endswith(quote) and len(market) > len(quote):
            base = market[: -len(quote)]
            return base + "-" + quote
    return ""


def _rows_from(items):
    rows = []
    for item in items:
        try:
            stamp = int(float(item[0]) / 1000)
            rows.append([
                stamp,
                float(item[1]),
                float(item[2]),
                float(item[3]),
                float(item[4]),
                float(item[5]),
            ])
        except Exception:
            continue
    return rows


# --------------------------------------------------------------------------- 다중 거래소
# 화면은 심볼 앞에 거래소 접두어를 붙여 거래소를 고른다. 접두어가 없으면 예전처럼 OKX 다
# (기존 주소 ?symbol=BTCUSDT·즐겨찾기·작도 저장값이 그대로 살아 있게).
#   BTCUSDT · OKX:BTCUSDT   OKX      (USDT·USDC)
#   BINANCE:BTCUSDT         Binance  (USDT·USDC, data-api.binance.vision — api.binance.com 은 451)
#   UPBIT:KRW-BTC           Upbit    (원화)
#   BITHUMB:BTC_KRW         Bithumb  (원화, BITHUMB:KRW-BTC 로 보내도 같은 것으로 본다)
#   BITGET:BTCUSDT          Bitget   (USDT·USDC)
#   COINBASE:BTC-USD        Coinbase (달러)
# 시세·캔들·마켓 목록은 거래소별 함수로 나누고, 라우트가 심볼을 보고 갈라 준다.
# 한 요청에 여러 거래소 심볼을 섞어 보낼 수 있다(관심종목이 거래소를 섞어도 됨).
EXCHANGE_INFO = {
    "okx": {"name": "OKX", "ccy": "USDT", "kind": "usdt"},
    "binance": {"name": "Binance", "ccy": "USDT", "kind": "usdt"},
    "upbit": {"name": "Upbit", "ccy": "KRW", "kind": "krw"},
    "bithumb": {"name": "Bithumb", "ccy": "KRW", "kind": "krw"},
    "bitget": {"name": "Bitget", "ccy": "USDT", "kind": "usdt"},
    "coinbase": {"name": "Coinbase", "ccy": "USD", "kind": "usd"},
}
EXCHANGE_IDS = ("okx", "binance", "upbit", "bithumb", "bitget", "coinbase")

# 한 번에 돌려줄 수 있는 봉 개수 상한. 화면은 처음 그릴 때 1,000봉을 받고(첫 화면은 최근 90봉만
# 보여 주고, 축소·왼쪽 스크롤하면 받아 둔 과거 봉이 바로 나온다), 실시간 갱신은 2봉만 묻는다.
CANDLE_COUNT_MAX = 1200
CANDLE_COUNT_INIT = 1000

_SYMBOL_RE = re.compile(r"^([A-Z]{2,10}):(.+)$")
# 거래소별 마켓 코드 모양. 접두어를 떼고 남은 부분을 이걸로 검사한다.
_NATIVE_RE = {
    "okx": re.compile(r"^[A-Z0-9]{1,20}(USDT|USDC)$"),
    "binance": re.compile(r"^[A-Z0-9]{1,20}(USDT|USDC)$"),
    "bitget": re.compile(r"^[A-Z0-9]{1,20}(USDT|USDC)$"),
    "upbit": re.compile(r"^KRW-[A-Z0-9]{1,12}$"),
    "bithumb": re.compile(r"^[A-Z0-9]{1,12}_KRW$"),
    "coinbase": re.compile(r"^[A-Z0-9]{1,12}-USD$"),
}

MK_TTL = 1800           # 거래소 마켓 목록 30분 캐시(상장·폐지가 잦지 않다)
BN_TICK_TTL = 60        # 바이낸스 24h 시세 1분(응답 1MB·weight 80 이라 길게 둔다)
COINBASE_TTL = 120      # 코인베이스 상품 목록·시세 2분

BINANCE_HOSTS = ("https://data-api.binance.vision", "https://api.binance.com")
UPBIT_HOST = "https://api.upbit.com"
BITHUMB_HOST = "https://api.bithumb.com"
BITGET_HOST = "https://api.bitget.com"
COINBASE_EX_HOST = "https://api.exchange.coinbase.com"
COINBASE_HOST = "https://api.coinbase.com"

# 접두어 없는 코인 표기를 알아보는 모양(예전 주소·바깥 링크가 KRW-BTC 처럼 올 때).
_SHAPE_EX = (
    ("upbit", re.compile(r"^KRW-[A-Z0-9]{1,12}$")),
    ("bithumb", re.compile(r"^[A-Z0-9]{1,12}_KRW$")),
    ("coinbase", re.compile(r"^[A-Z0-9]{1,12}-USD$")),
)


def split_symbol(market):
    """심볼 -> (거래소 id, 거래소 마켓 코드). 접두어가 없으면 모양으로 알아보고, 그래도 모르면 OKX."""
    raw = re.sub(r"\s+", "", (market or "")).upper()
    if not raw:
        return "okx", ""
    hit = _SYMBOL_RE.match(raw)
    if not hit:
        # 접두어 없이 온 코인 표기(KRW-BTC·BTC_KRW·BTC-USD)는 각 거래소 것으로 받아 준다.
        for ex, shape in _SHAPE_EX:
            if shape.match(raw):
                return ex, raw
        return "okx", raw
    ex, rest = hit.group(1).lower(), hit.group(2)
    if ex not in EXCHANGE_INFO:
        return "okx", raw
    # 빗썸은 v1 표기(BTC_KRW)와 v2 표기(KRW-BTC)가 섞여 쓰인다. 하나로 맞춘다.
    if ex == "bithumb" and rest.startswith("KRW-"):
        rest = rest[4:] + "_KRW"
    return ex, rest


def symbol_of(ex, native):
    """(거래소, 마켓 코드) -> 화면·주소에 쓰는 심볼. OKX 는 접두어를 붙이지 않는다."""
    native = (native or "").upper()
    if not native:
        return ""
    return native if (ex or "okx") == "okx" else "%s:%s" % (str(ex).upper(), native)


def ex_of(market):
    return split_symbol(market)[0]


def native_of(market):
    return split_symbol(market)[1]


def base_of(market):
    """심볼 -> 코인 심볼(BTC). 거래소별 표기를 모두 받아 준다."""
    ex, native = split_symbol(market)
    if ex == "upbit":
        return native.split("-", 1)[-1] if "-" in native else native
    if ex == "bithumb":
        return native.rsplit("_", 1)[0] if "_" in native else native
    if ex == "coinbase":
        return native.rsplit("-", 1)[0] if "-" in native else native
    for q in ("USDT", "USDC"):
        if native.endswith(q) and len(native) > len(q):
            return native[: -len(q)]
    return native


def quote_of(market):
    """심볼 -> 결제 통화(KRW·USD·USDT·USDC)."""
    ex, native = split_symbol(market)
    if ex in ("upbit", "bithumb"):
        return "KRW"
    if ex == "coinbase":
        return "USD"
    return "USDC" if native.endswith("USDC") else "USDT"


def crypto_ok(market):
    """코인 심볼이 그 거래소 표기에 맞는지."""
    ex, native = split_symbol(market)
    if not native:
        return False
    return bool(_NATIVE_RE[ex].match(native))


def exchange_meta():
    """화면에 내려줄 거래소 목록(순서 고정)."""
    return [{"id": eid, "name": EXCHANGE_INFO[eid]["name"], "ccy": EXCHANGE_INFO[eid]["ccy"],
             "kind": EXCHANGE_INFO[eid]["kind"]} for eid in EXCHANGE_IDS]


def _ex_json(url, params=None, timeout=TIMEOUT, headers=None):
    """거래소 공개 API GET(JSON). 4xx·5xx 는 응답 본문 앞부분을 붙여 올린다(원인 파악용)."""
    res = requests.get(url, params=params, timeout=timeout,
                       headers=headers or HEADERS)
    if res.status_code >= 400:
        detail = ""
        try:
            detail = res.text[:120].replace("\n", " ")
        except Exception:  # noqa: BLE001
            pass
        extra = ""
        for h in ("Retry-After", "x-mbx-used-weight-1m", "x-mbx-banned-until"):
            v = res.headers.get(h)
            if v:
                extra += " %s=%s" % (h, v)
        raise RuntimeError("%s %s%s %s" % (res.status_code, detail, extra, url))
    return res.json()


def _pair_base(sym, quotes=("USDT", "USDC")):
    """BTCUSDT -> BTC. 결제 통화가 아니면 빈 문자열."""
    s = (sym or "").upper()
    for q in quotes:
        if s.endswith(q) and len(s) > len(q):
            return s[: -len(q)]
    return ""


def _without_leverage(bases, keep=None):
    """3배 레버리지 토큰(BTCUP·ETHBULL·BTCDOWN…)을 목록에서 뺀다.

    바이낸스·비트겟 시세에는 상장폐지된 레버리지 토큰이 아직 남아 있다. 이름만 보고
    자르면 JUP(주피터)·SUPER 같은 진짜 코인이 잘리므로, 뒤를 떼어 낸 이름이 실제 코인일
    때만 레버리지로 본다.
    """
    known = set(bases) | set(keep or ())
    out = set()
    drop = {"BULL", "BEAR", "UP", "DOWN"}
    for b in bases:
        if b in drop:
            continue
        # BTCUP·BTCDOWN 처럼 뒤를 떼면 실제 코인이 되는 이름만 레버리지로 본다(JUP 은 남는다).
        if b.endswith(("UP", "DOWN")) and b[:-2] in known:
            continue
        # ETHBULL·XRPBEAR 는 길이로 가른다(SUPER 처럼 'UP' 로 끝나는 코인을 건드리지 않게).
        if b.endswith(("BULL", "BEAR")) and len(b) > 4:
            continue
        out.add(b)
    return out


# ── Binance (data-api.binance.vision) ────────────────────────────────────────
def _bn_tick():
    """바이낸스 전 종목 24h 시세. 1분 파일 캐시(응답 1MB)."""
    cached = _cache_read("binance_tick", BN_TICK_TTL)
    if cached and cached.get("rows"):
        return cached["rows"]
    if time.time() < _BN_BAN_UNTIL:
        # 방금 IP 차단(418)을 맞았다 — 1MB 응답을 다시 받으려 6초씩 기다리지 않는다.
        old = _cache_read_any("binance_tick")
        if old and old.get("rows"):
            return old["rows"]
        raise RuntimeError("binance ip banned (recent)")
    first_err, last = None, None
    for host in BINANCE_HOSTS:
        try:
            data = _ex_json(host + "/api/v3/ticker/24hr", {"type": "MINI"}, timeout=6.0)
            rows = []
            for it in data or []:
                sym = str(it.get("symbol") or "").upper()
                price = _num(it.get("lastPrice"))
                if not sym or not price:
                    continue
                rows.append({
                    "s": sym,
                    "p": price,
                    "o": _num(it.get("openPrice")) or price,
                    "h": _num(it.get("highPrice")),
                    "l": _num(it.get("lowPrice")),
                    "v": _num(it.get("quoteVolume"), 0.0) or 0.0,
                })
            if not rows:
                raise RuntimeError("binance empty")
            _cache_write("binance_tick", {"ts": int(time.time()), "rows": rows})
            return rows
        except Exception as exc:  # noqa: BLE001
            last = exc
            if first_err is None:
                first_err = exc      # 정상 경로(data-api)의 이유를 남긴다
    raise (first_err or last) if (first_err or last) else RuntimeError("binance unavailable")


def _mk_binance():
    tick = _bn_tick()
    bases = []
    for t in tick:
        b = _pair_base(t.get("s"))
        if b:
            bases.append(b)
    keep = _without_leverage(bases)
    rows = []
    for t in tick:
        sym = t.get("s") or ""
        base = _pair_base(sym)
        if not base or base not in keep:
            continue
        rows.append({"m": symbol_of("binance", sym), "k": NAMES.get(base, base), "e": base,
                     "q": "USDC" if sym.endswith("USDC") else "USDT"})
    rows.sort(key=lambda r: (r["q"] != "USDT", r["e"], r["m"]))
    return rows


def _qt_binance():
    rows = []
    for t in _bn_tick():
        sym = t.get("s") or ""
        base = _pair_base(sym)
        if not base:
            continue
        op = t.get("o") or t.get("p")
        rows.append({
            "m": symbol_of("binance", sym),
            "p": t.get("p"),
            "r": round((t["p"] / op - 1) if op else 0.0, 6),
            "v": round(t.get("v") or 0.0, 2),
            "h": t.get("h"),
            "l": t.get("l"),
        })
    return rows


BN_TF = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d", "1w": "1w"}


# 바이낸스는 같은 IP 로 몰리면 418(과도한 요청 가중치)로 잠깐 막는다. Render 처럼 여러 서비스가
# 나눠 쓰는 IP 에서는 이 벽에 가끔 부딪히므로, 도메인을 바꾸고 연결을 새로 열어 몇 번 더 시도한다.
# (마지막 성공 봉은 파일 캐시에 남겨 두었다가 모두 막히면 그걸 내보낸다.)
BN_HOSTS_ALL = ("https://data-api.binance.vision", "https://api-gcp.binance.com",
                "https://api1.binance.com", "https://api2.binance.com",
                "https://api3.binance.com", "https://api4.binance.com")

_BN_BAN_UNTIL = 0.0      # 418·429·451(IP 차단)로 전부 막힌 뒤 이 시각까지는 건너뛴다


def _looks_ip_banned(exc):
    """바이낸스가 IP 단위로 막은 응답인지(가중치 초과·지역 차단). 아니면 심볼 오류일 수도 있다."""
    s = str(exc or "").lower()
    return any(k in s for k in ("418", "429", "451", "banned", "restricted location", "too much request"))


def _bn_klines(native, interval, want, end_ms=None):
    """바이낸스 캔들 한 쪽. 성공한 도메인을 기억해 다음에도 그 도메인부터 쓴다."""
    global _BN_KL_HOST, _BN_BAN_UNTIL
    if time.time() < _BN_BAN_UNTIL:
        # 방금 전부 막혔다 — 6개 도메인을 다시 두드리면 6초 넘게 기다리게 되므로 바로 대체 거래소로 간다.
        raise RuntimeError("binance ip ban (recent)")
    hosts = list(BN_HOSTS_ALL)
    if _BN_KL_HOST in hosts:
        hosts.remove(_BN_KL_HOST)
        hosts.insert(0, _BN_KL_HOST)
    params = {"symbol": native, "interval": interval, "limit": str(want)}
    if end_ms:
        params["endTime"] = str(int(end_ms))
    first_err, last_err = None, None
    # klines 가 막혔을 때 같은 데이터를 주는 uiKlines 도 한 번 시도한다(가중치 1, 응답 모양 같음).
    for host in hosts:
        for path in ("/api/v3/klines", "/api/v3/uiKlines"):
            try:
                data = _ex_json(host + path, params, timeout=5.0,
                                headers=dict(HEADERS, Connection="close"))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if first_err is None:
                    first_err = exc       # 첫 도메인(정상 경로)의 이유를 남긴다
                low = str(exc).lower()
                if "418" in low or "429" in low:
                    # 가중치 차단은 IP 단위라 다른 도메인도 같은 답을 준다. 6개 도메인을 다 돌면
                    # 8초를 기다리게 되므로 곧바로 대체 거래소로 넘긴다.
                    _BN_BAN_UNTIL = time.time() + 120
                    raise exc
                continue
            if isinstance(data, list) and data:
                _BN_KL_HOST = host
                _BN_KL_PATH = path
                return data
            last_err = RuntimeError("binance klines empty")
    err = first_err or last_err
    if err and _looks_ip_banned(err):
        # 418·429 는 잠깐(2분), 지역 제한(451)은 오래 바뀌지 않으므로 10분은 다시 두드리지 않는다.
        low = str(err).lower()
        _BN_BAN_UNTIL = time.time() + (600 if ("451" in low or "restricted" in low) else 120)
    raise err if err else RuntimeError("binance klines unavailable")


_BN_KL_HOST = BINANCE_HOSTS[0]
_BN_KL_PATH = "/api/v3/klines"


_STALE_CANDLES = {}     # (거래소, 마켓코드, 봉) -> 마지막 성공 봉을 대신 내보낸 시각(초)


def _bn_candles(native, tf, count, to_sec=None):
    interval = BN_TF.get(tf) or "1h"
    key = "bn_cd_%s_%s" % (_cache_slug(native), tf)
    rows, end_ms, guard = [], (int(to_sec) * 1000 - 1 if to_sec else None), 0
    try:
        # 바이낸스는 한 쪽 1,000봉 — 1,000봉은 요청 한 번으로 온다(1,200봉이면 두 번).
        while len(rows) < count and guard < 4:
            guard += 1
            want = min(count - len(rows), 1000)
            if want <= 0:
                break
            data = _bn_klines(native, interval, want, end_ms)
            if not isinstance(data, list) or not data:
                break
            for k in data:
                try:
                    rows.append([int(int(k[0]) / 1000), float(k[1]), float(k[2]), float(k[3]),
                                 float(k[4]), float(k[5])])
                except (IndexError, TypeError, ValueError):
                    continue
            if len(data) < want:
                break
            try:
                end_ms = int(data[0][0]) - 1
            except (IndexError, TypeError, ValueError):
                break
        out = _finish_rows(rows, to_sec)
        if out and to_sec is None:
            _cache_write(key, {"ts": int(time.time()), "rows": out})
        return out
    except Exception:
        # 바이낸스가 잠깐 막았을 때(418) 차트를 비우는 대신 마지막으로 받아 둔 봉을 내보낸다.
        old = _cache_read_any(key)
        old_rows = (old or {}).get("rows") or []
        if not old_rows:
            raise
        _STALE_CANDLES[("binance", native, tf)] = int(time.time())
        return old_rows[-count:]


# ── Upbit ────────────────────────────────────────────────────────────────────
def _mk_upbit():
    data = _ex_json(UPBIT_HOST + "/v1/market/all", {"isDetails": "false"}, timeout=6.0)
    rows = []
    for it in data or []:
        code = str(it.get("market") or "").upper()
        if not code.startswith("KRW-"):
            continue
        base = code[4:]
        rows.append({"m": symbol_of("upbit", code), "k": it.get("korean_name") or NAMES.get(base, base),
                     "e": it.get("english_name") or base, "q": "KRW"})
    rows.sort(key=lambda r: r["e"])
    return rows


def _qt_upbit():
    data = _ex_json(UPBIT_HOST + "/v1/ticker/all", {"quote_currencies": "KRW"}, timeout=5.0)
    rows = []
    for it in data or []:
        code = str(it.get("market") or "").upper()
        price = _num(it.get("trade_price"))
        if not code.startswith("KRW-") or not price:
            continue
        op = _num(it.get("opening_price")) or price     # 업비트 일봉(UTC 0시) 시가
        rows.append({
            "m": symbol_of("upbit", code),
            "p": price,
            "r": round((price / op - 1) if op else 0.0, 6),
            "v": round(_num(it.get("acc_trade_price_24h"), 0.0) or 0.0, 0),
            "h": _num(it.get("high_price")),
            "l": _num(it.get("low_price")),
        })
    return rows


# 업비트·빗썸 v2 는 캔들 응답 모양이 같다(초/원 단위 표기만 다르다).
KRW_TF = {
    "1m": ("minutes", 1), "5m": ("minutes", 5), "15m": ("minutes", 15),
    "1h": ("minutes", 60), "4h": ("minutes", 240), "1d": ("days", None), "1w": ("weeks", None),
}


def _iso_utc(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _parse_utc(text):
    """'2026-12-15T06:00:00' -> epoch 초. 실패하면 0."""
    try:
        return int(datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=timezone.utc).timestamp())
    except Exception:  # noqa: BLE001
        return 0


def _krw_candles(host, native, tf, count, to_sec=None, to_offset=0):
    """업비트·빗썸 캔들. `to` 해석이 달라서(업비트 UTC, 빗썸 KST) to_offset 으로 맞춘다."""
    kind, unit = KRW_TF.get(tf) or ("minutes", 60)
    path = ("/v1/candles/minutes/%d" % unit) if unit else ("/v1/candles/" + kind)
    rows, cursor, guard = [], to_sec, 0
    # 업비트·빗썸은 한 쪽 200봉 — 1,000봉이면 다섯 번을 이어 받는다.
    while len(rows) < count and guard < 8:
        guard += 1
        want = min(count - len(rows), 200)
        if want <= 0:
            break
        params = {"market": native, "count": want}
        if cursor:
            params["to"] = _iso_utc(int(cursor) + int(to_offset))
        data = _ex_json(host + path, params, timeout=5.0)
        if not isinstance(data, list) or not data:
            break
        for it in data:
            ts = _parse_utc(it.get("candle_date_time_utc"))
            o = _num(it.get("opening_price"))
            c = _num(it.get("trade_price"))
            if not ts or not o or not c:
                continue
            h = _num(it.get("high_price"))
            l = _num(it.get("low_price"))
            v = _num(it.get("candle_acc_trade_volume"), 0.0) or 0.0
            rows.append([ts, o, h if h is not None else c, l if l is not None else c, c, v])
        if len(data) < want:
            break
        try:
            cursor = min(r[0] for r in rows)
        except ValueError:
            break
    return _finish_rows(rows, to_sec)


# ── Bithumb ──────────────────────────────────────────────────────────────────
def _mk_bithumb():
    data = _ex_json(BITHUMB_HOST + "/v1/market/all", timeout=6.0)
    rows = []
    for it in data or []:
        code = str(it.get("market") or "").upper()
        if not code.startswith("KRW-"):
            continue
        base = code[4:]
        rows.append({"m": symbol_of("bithumb", base + "_KRW"),
                     "k": it.get("korean_name") or NAMES.get(base, base),
                     "e": it.get("english_name") or base, "q": "KRW"})
    rows.sort(key=lambda r: r["e"])
    return rows


def _qt_bithumb():
    """빗썸 v1 전체 시세(ALL_KRW). v2 에는 전 종목 시세가 없어 v1 을 쓴다."""
    body = _ex_json(BITHUMB_HOST + "/public/ticker/ALL_KRW", timeout=5.0)
    data = (body or {}).get("data") or {}
    if not isinstance(data, dict):
        raise RuntimeError("bithumb empty")
    rows = []
    for coin, it in data.items():
        if coin == "date" or not isinstance(it, dict):
            continue
        price = _num(it.get("closing_price"))
        if not price:
            continue
        op = _num(it.get("opening_price")) or price       # 빗썸 일봉(KST 0시) 시가
        rows.append({
            "m": symbol_of("bithumb", str(coin).upper() + "_KRW"),
            "p": price,
            "r": round((price / op - 1) if op else 0.0, 6),
            "v": round(_num(it.get("acc_trade_value_24H"), 0.0) or 0.0, 0),
            "h": _num(it.get("max_price")),
            "l": _num(it.get("min_price")),
        })
    return rows


# ── Bitget ───────────────────────────────────────────────────────────────────
def _bg_tick():
    cached = _cache_read("bitget_tick", 10)
    if cached and cached.get("rows"):
        return cached["rows"]
    body = _ex_json(BITGET_HOST + "/api/v2/spot/market/tickers", timeout=6.0)
    data = (body or {}).get("data") or []
    if not data:
        raise RuntimeError("bitget empty")
    _cache_write("bitget_tick", {"ts": int(time.time()), "rows": data})
    return data


def _bg_spot():
    """(마켓 코드, base) 목록 — USDT·USDC 현물만, 레버리지 토큰 제외."""
    data = _bg_tick()
    pairs = []
    bases = []
    for it in data:
        sym = str(it.get("symbol") or "").upper()
        base = _pair_base(sym)
        if base:
            pairs.append((sym, base))
            bases.append(base)
    keep = _without_leverage(bases)
    return [(sym, base) for sym, base in pairs if base in keep]


def _mk_bitget():
    rows = []
    for sym, base in _bg_spot():
        rows.append({"m": symbol_of("bitget", sym), "k": NAMES.get(base, base), "e": base,
                     "q": "USDC" if sym.endswith("USDC") else "USDT"})
    rows.sort(key=lambda r: (r["q"] != "USDT", r["e"], r["m"]))
    return rows


def _qt_bitget():
    rows = []
    keep = {s for s, _b in _bg_spot()}
    for it in _bg_tick():
        sym = str(it.get("symbol") or "").upper()
        if sym not in keep:
            continue
        price = _num(it.get("lastPr"))
        if not price:
            continue
        # 비트겟은 UTC 0시 시가(openUtc)와 그 기준 등락률을 함께 준다 — 다른 거래소 일봉과 같다.
        op = _num(it.get("openUtc")) or _num(it.get("open")) or price
        rows.append({
            "m": symbol_of("bitget", sym),
            "p": price,
            "r": round((price / op - 1) if op else 0.0, 6),
            "v": round(_num(it.get("quoteVolume"), 0.0) or 0.0, 2),
            "h": _num(it.get("high24h")),
            "l": _num(it.get("low24h")),
        })
    return rows


BG_TF = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1day", "1w": "1week"}


def _bg_candles(native, tf, count, to_sec=None):
    gran = BG_TF.get(tf) or "1h"
    rows, cursor, guard = [], to_sec, 0
    # 비트겟도 한 쪽 200봉까지 — 1,000봉이면 다섯 번을 이어 받는다.
    while len(rows) < count and guard < 8:
        guard += 1
        want = min(count - len(rows), 200)
        if want <= 0:
            break
        if cursor:
            path = "/api/v2/spot/market/history-candles"
            params = {"symbol": native, "granularity": gran, "limit": str(want),
                      "endTime": str(int(cursor) * 1000 - 1)}
        else:
            path = "/api/v2/spot/market/candles"
            params = {"symbol": native, "granularity": gran, "limit": str(want)}
        body = _ex_json(BITGET_HOST + path, params, timeout=5.0)
        data = (body or {}).get("data") or []
        if not data:
            break
        for it in data:
            try:
                rows.append([int(int(it[0]) / 1000), float(it[1]), float(it[2]), float(it[3]),
                             float(it[4]), float(it[5])])
            except (IndexError, TypeError, ValueError):
                continue
        if len(data) < want:
            break
        try:
            cursor = min(r[0] for r in rows)
        except ValueError:
            break
    return _finish_rows(rows, to_sec)


# ── Coinbase ─────────────────────────────────────────────────────────────────
def _cb_products(pages=2):
    """브로커리지 상품 목록(가격·24h 등락률·거래량 포함). 한 쪽 250개."""
    rows = []
    for i in range(max(1, pages)):
        body = _ex_json(COINBASE_HOST + "/api/v3/brokerage/market/products",
                        {"limit": 250, "offset": i * 250}, timeout=6.0)
        items = (body or {}).get("products") or []
        if not items:
            break
        rows.extend(items)
        if len(items) < 250:
            break
    return rows


def _cb_names():
    """상품 id -> 영어 이름(base_name). 상품 목록이 아직 없으면 빈 dict."""
    cached = _cache_read("coinbase_name", MK_TTL)
    if cached and isinstance(cached, dict):
        return cached
    try:
        rows = _cb_products(2)
    except Exception:  # noqa: BLE001
        return {}
    names = {}
    for it in rows:
        pid = str(it.get("product_id") or "").upper()
        if pid and it.get("base_name"):
            names[pid] = str(it.get("base_name"))
    if names:
        _cache_write("coinbase_name", names)
    return names


def _mk_coinbase():
    data = _ex_json(COINBASE_EX_HOST + "/products", timeout=6.0)
    names = _cb_names()
    rows = []
    for it in data or []:
        if str(it.get("status") or "") != "online" or it.get("trading_disabled"):
            continue
        if str(it.get("quote_currency") or "").upper() != "USD":
            continue
        pid = str(it.get("id") or "").upper()
        base = str(it.get("base_currency") or "").upper()
        if not pid or not base:
            continue
        rows.append({"m": symbol_of("coinbase", pid), "k": NAMES.get(base, base),
                     "e": names.get(pid) or base, "q": "USD"})
    rows.sort(key=lambda r: r["e"])
    return rows


def _qt_coinbase():
    rows = []
    for it in _cb_products(2):
        if str(it.get("product_type") or "SPOT") != "SPOT":
            continue
        if str(it.get("quote_currency_id") or "").upper() != "USD":
            continue
        pid = str(it.get("product_id") or "").upper()
        price = _num(it.get("price"))
        if not pid or not price:
            continue
        rate = _num(it.get("price_percentage_change_24h"), 0.0) or 0.0
        vol = _num(it.get("volume_24h"), 0.0) or 0.0
        rows.append({
            "m": symbol_of("coinbase", pid),
            "p": price,
            "r": round(rate / 100.0, 6),
            "v": round(vol * price, 2),          # volume_24h 는 코인 수량이라 달러로 환산
            "h": None,
            "l": None,
        })
    return rows


def _cb_stats(native):
    """코인베이스 한 상품의 24h 시세(전 종목 목록에 없을 때)."""
    body = _ex_json(COINBASE_EX_HOST + "/products/%s/stats" % _url_quote(native, safe=""), timeout=2.0)
    price = _num((body or {}).get("last"))
    if not price:
        return None
    op = _num((body or {}).get("open")) or price
    vol = _num((body or {}).get("volume"), 0.0) or 0.0
    return {"m": symbol_of("coinbase", native), "p": price,
            "r": round((price / op - 1) if op else 0.0, 6),
            "v": round(vol * price, 2),
            "h": _num((body or {}).get("high")), "l": _num((body or {}).get("low"))}


CB_TF = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}


def _agg_weeks(rows):
    """일봉을 월요일 00:00 UTC 기준 주봉으로 묶는다(OKX 1Wutc 와 같은 자리)."""
    out = []
    for row in rows:
        bucket = ((row[0] - 345600) // 604800) * 604800 + 345600
        if out and out[-1][0] == bucket:
            cur = out[-1]
            cur[2] = max(cur[2], row[2])
            cur[3] = min(cur[3], row[3])
            cur[4] = row[4]
            cur[5] += row[5]
        else:
            out.append([bucket, row[1], row[2], row[3], row[4], row[5]])
    return out


def _cb_page(native, gran, end_ts=None, want=300):
    params = {"granularity": int(gran)}
    if end_ts:
        params["end"] = _iso_utc(end_ts)
        params["start"] = _iso_utc(int(end_ts) - int(gran) * int(want))
    data = _ex_json(COINBASE_EX_HOST + "/products/%s/candles" % _url_quote(native, safe=""),
                    params, timeout=5.0)
    rows = []
    for it in data or []:
        try:
            # 코인베이스는 [시각, 저가, 고가, 시가, 종가, 거래량] 순서로 준다.
            rows.append([int(it[0]), float(it[3]), float(it[2]), float(it[1]),
                         float(it[4]), float(it[5])])
        except (IndexError, TypeError, ValueError):
            continue
    return rows


def _cb_candles(native, tf, count, to_sec=None):
    if tf == "4h":
        gran, mult = 3600, 4
    elif tf == "1w":
        gran, mult = 86400, 7
    elif tf == "1d":
        gran, mult = 86400, 1
    else:
        gran, mult = CB_TF.get(tf) or 3600, 1
    need = count * mult
    rows, end_ts, guard = [], to_sec, 0
    started = time.time()
    # 코인베이스는 한 쪽 300봉 — 4시간봉 1,000개면 1시간봉 4,000개를 열 네 번 이어 받는다.
    # 너무 오래 끌지 않게 두 바퀴째부터는 6초 예산을 지킨다.
    while len(rows) < need and guard < 20:
        guard += 1
        if guard > 1 and time.time() - started > 6.0:
            break
        page = _cb_page(native, gran, end_ts)
        if not page:
            break
        rows.extend(page)
        try:
            nxt = min(r[0] for r in page)
        except ValueError:
            break
        if end_ts and nxt >= int(end_ts):     # 더 과거로 못 가면 그만
            break
        end_ts = nxt
        if len(page) < 300 and not to_sec:
            break
    rows = _finish_rows(rows, to_sec)
    if mult == 4:
        rows = _agg_rows(rows, gran * mult)
    elif mult == 7:
        rows = _agg_weeks(rows)
    return rows[-count:] if len(rows) > count else rows


# ── 공통 ─────────────────────────────────────────────────────────────────────
def _finish_rows(rows, to_sec=None):
    """[시각, 시, 고, 저, 종, 거래량] 정리 — 오름차순, 같은 시각은 하나만, `to` 이전만."""
    rows = [r for r in (rows or []) if r and len(r) >= 6 and r[0] and r[1] and r[4]]
    rows.sort(key=lambda r: r[0])
    out, last = [], None
    for row in rows:
        if row[0] == last:
            out[-1] = row
            continue
        out.append(row)
        last = row[0]
    if to_sec:
        out = [r for r in out if r[0] < int(to_sec)]
    return out


def _okx_candles(native, tf, count, to_sec=None):
    """OKX 캔들. 도메인 폴백은 _get 이 맡는다.

    OKX 는 `/market/candles` 가 한 번에 300봉(history-candles 는 100봉)까지만 주므로,
    1,000봉 요청은 최근 봉부터 과거로 이어 받아 모은다.
    """
    inst = _inst_id(native)
    if not inst:
        raise RuntimeError("bad market")
    bar, _sec = TIMEFRAMES[tf]
    # 과거 캔들: history-candles 의 after 는 '이 시각보다 이전' 을 뜻한다.
    items, cursor, guard = [], (int(to_sec) * 1000 if to_sec else None), 0
    started = time.time()
    while len(items) < count and guard < 8:
        guard += 1
        if guard > 1 and time.time() - started > 6.0:
            break
        # 첫 회는 최근 봉(limit 300), 그 뒤로는 history-candles(limit 100) 로 과거를 이어 받는다.
        want = min(count - len(items), 300 if cursor is None else 100)
        if want <= 0:
            break
        try:
            if cursor is None:
                chunk = _get("/api/v5/market/candles",
                             {"instId": inst, "bar": bar, "limit": str(want)}, timeout=5.0)
            else:
                chunk = _get("/api/v5/market/history-candles", {
                    "instId": inst, "bar": bar, "limit": str(want), "after": str(cursor),
                }, timeout=3.0)
        except Exception:  # noqa: BLE001
            if items:
                break
            raise
        if not chunk:
            break
        items.extend(chunk)
        try:
            cursor = int(float(chunk[-1][0]))
        except (IndexError, TypeError, ValueError):
            break
        if len(chunk) < want:
            break
    if not items and to_sec:
        raise RuntimeError("history unavailable")
    return _finish_rows(_rows_from(items), to_sec)


def _candles_via(ex, native, tf, count, to_sec=None):
    """한 거래소에서만 캔들을 받는다(대체 거래소 시도 없음)."""
    if ex == "okx":
        return _okx_candles(native, tf, count, to_sec)
    if ex == "binance":
        return _bn_candles(native, tf, count, to_sec)
    if ex == "upbit":
        return _krw_candles(UPBIT_HOST, native, tf, count, to_sec)
    if ex == "bithumb":
        # v2 캔들 엔드포인트는 KRW-BTC 표기를 쓴다.
        code = native if native.startswith("KRW-") else "KRW-" + base_of("BITHUMB:" + native)
        # 빗썸의 `to` 는 KST 시각이다(업비트는 UTC). 9시간을 더해 같은 자리를 가리키게 한다.
        return _krw_candles(BITHUMB_HOST, code, tf, count, to_sec, to_offset=9 * 3600)
    if ex == "bitget":
        return _bg_candles(native, tf, count, to_sec)
    if ex == "coinbase":
        return _cb_candles(native, tf, count, to_sec)
    raise RuntimeError("unknown exchange")


# 거래소가 잠깐 막혔을 때 같은 코인을 대신 받아 올 거래소. 위에서부터 시도한다.
CANDLE_FALLBACKS = {
    "okx": ("binance", "bitget"),
    "binance": ("okx", "bitget"),
    "bitget": ("okx", "binance"),
    "upbit": ("bithumb",),
    "bithumb": ("upbit",),
    "coinbase": ("bitget",),
}
# 같은 내용을 몇 초 안에 다시 부르면 파일 캐시로 답한다(거래소 요청 가중치·차단 위험을 줄인다).
CANDLE_TTL = {"okx": 2, "binance": 5, "upbit": 3, "bithumb": 3, "bitget": 5, "coinbase": 10}


def _cd_key(ex, native, tf):
    return "cdl_%s_%s_%s" % (ex, _cache_slug(native), tf)


def _alt_native(ex, base):
    """코인 심볼(BTC)을 다른 거래소 표기로."""
    base = (base or "").upper()
    if not base or not re.fullmatch(r"[A-Z0-9]{1,20}", base):
        return ""
    if ex in ("okx", "binance", "bitget"):
        return base + "USDT"
    if ex == "upbit":
        return "KRW-" + base
    if ex == "bithumb":
        return base + "_KRW"
    if ex == "coinbase":
        return base + "-USD"
    return ""


def _candles_one(ex, native, tf, count, to_sec=None):
    """짧은 캐시를 앞에 두고 한 거래소에서 캔들을 받아, 마지막 성공 봉을 파일에 남긴다."""
    key = _cd_key(ex, native, tf)
    if to_sec is None:
        fresh = _cache_read(key, CANDLE_TTL.get(ex, 3))
        cached_rows = (fresh or {}).get("rows") or []
        # 캐시가 요청한 만큼 차 있을 때만 쓴다(화면은 처음에 1,000봉을 받고, 1분마다는 2봉만 묻는다).
        if len(cached_rows) >= count:
            return cached_rows[-count:]
    rows = _candles_via(ex, native, tf, count, to_sec)
    if rows and to_sec is None:
        old = _cache_read_any(key) or {}
        old_rows = old.get("rows") or []
        # 짧은 갱신(2봉)이 300봉 캐시를 깎아 다음 화면이 2봉만 받게 두지 않는다.
        if len(rows) >= len(old_rows) or time.time() - int(old.get("ts") or 0) > 30:
            _cache_write(key, {"ts": int(time.time()), "rows": rows})
    return rows


def fetch_candles_ex(market, tf, count=300, to_sec=None, src=None):
    """어느 거래소든 캔들 [시각, 시, 고, 저, 종, 거래량] 오름차순.

    고른 거래소가 막혀 있으면(OKX DNS 실패, 바이낸스 418 IP 차단 등) 같은 코인을 다른
    거래소에서 받아 화면이 비지 않게 한다. src 를 넘기면 실제로 어디서 받았는지
    src["fallback"] 에 적는다("binance" = 다른 거래소, "stale" = 마지막으로 받아 둔 봉).
    """
    ex, native = split_symbol(market)
    if tf not in TIMEFRAMES:
        tf = "1h"
    if not native or not _NATIVE_RE[ex].match(native):
        raise RuntimeError("bad market")
    count = max(2, min(int(count or 300), CANDLE_COUNT_MAX))
    try:
        return _candles_one(ex, native, tf, count, to_sec)
    except Exception as exc:  # noqa: BLE001
        err = exc
    base = base_of(market)
    for alt in CANDLE_FALLBACKS.get(ex, ()):
        alt_native = _alt_native(alt, base)
        if not alt_native or not _NATIVE_RE[alt].match(alt_native):
            continue
        try:
            rows = _candles_one(alt, alt_native, tf, count, to_sec)
        except Exception:  # noqa: BLE001
            continue
        if rows:
            if src is not None:
                src["fallback"] = alt
            _STALE_CANDLES[(ex, native, tf)] = int(time.time())
            return rows
    # 어느 거래소도 안 되면 이 거래소에서 마지막으로 받아 둔 봉을 내보낸다.
    old = _cache_read_any(_cd_key(ex, native, tf)) or {}
    old_rows = old.get("rows") or []
    if old_rows:
        if src is not None:
            src["fallback"] = "stale"
        _STALE_CANDLES[(ex, native, tf)] = int(time.time())
        return old_rows[-count:]
    raise err


def fetch_markets_ex(ex):
    """거래소별 마켓 목록 [{m, k, e, q}]."""
    ex = (ex or "okx").lower()
    if ex not in EXCHANGE_INFO:
        raise RuntimeError("unknown exchange")
    if ex == "okx":
        return fetch_markets()
    cached = _cache_read("mk_" + ex, MK_TTL)
    if cached and isinstance(cached, list) and cached:
        return cached
    try:
        rows = _MK_BUILDERS[ex]()
    except Exception:
        old = _cache_read_any("mk_" + ex)
        if old:
            return old
        raise
    if rows:
        _cache_write("mk_" + ex, rows)
    return rows


QT_TTL = {"okx": 3, "binance": 60, "upbit": 8, "bithumb": 8, "bitget": 10, "coinbase": COINBASE_TTL}


def fetch_quotes_ex(ex):
    """거래소별 전 종목 시세 {ts, x, q:[{m,p,r,v,h,l}]}."""
    ex = (ex or "okx").lower()
    if ex not in EXCHANGE_INFO:
        raise RuntimeError("unknown exchange")
    if ex == "okx":
        return fetch_quotes()
    cached = _cache_read("qt_" + ex, QT_TTL.get(ex, 10))
    if cached and cached.get("q"):
        return cached
    rows = _QT_BUILDERS[ex]()
    if not rows:
        old = _cache_read_any("qt_" + ex)
        if old and old.get("q"):
            old["stale"] = True
            return old
        raise RuntimeError("%s quotes empty" % ex)
    payload = {"ts": int(time.time()), "x": ex, "q": rows}
    _cache_write("qt_" + ex, payload)
    return payload


def market_index_ex(ex):
    return {row["m"]: row for row in fetch_markets_ex(ex)}


def coin_markets(base):
    """한 코인(BTC)이 어느 거래소에 어떤 심볼로 있는지 모은다 — 거래소 전환 목록.

    결제 통화가 여럿이면 USDT → USDC → KRW → USD 순으로 하나만 고른다.
    """
    base = re.sub(r"[^A-Z0-9]", "", (base or "").upper())[:12]
    if not base:
        return []
    order = {"USDT": 0, "USDC": 1, "KRW": 2, "USD": 3}
    out = []
    for ex in EXCHANGE_IDS:
        try:
            rows = fetch_markets_ex(ex)
        except Exception:  # noqa: BLE001
            continue
        hits = [r for r in rows if base_of(r["m"]) == base]
        if not hits:
            continue
        hits.sort(key=lambda r: order.get(r.get("q"), 9))
        row = hits[0]
        item = {"m": row["m"], "k": row.get("k") or base, "e": row.get("e") or base,
                "q": row.get("q") or quote_of(row["m"]), "x": ex}
        # 이미 받아 둔 시세가 있으면 가격도 같이 보여 준다(없으면 화면이 '—').
        cached = _cache_read_any("okx_quotes" if ex == "okx" else "qt_" + ex) or {}
        for q in cached.get("q") or []:
            if q.get("m") == row["m"]:
                item["p"] = q.get("p")
                item["r"] = q.get("r")
                break
        out.append(item)
    out.sort(key=lambda r: EXCHANGE_IDS.index(r["x"]))
    return out


_MK_BUILDERS = {
    "binance": _mk_binance,
    "upbit": _mk_upbit,
    "bithumb": _mk_bithumb,
    "bitget": _mk_bitget,
    "coinbase": _mk_coinbase,
}
_QT_BUILDERS = {
    "binance": _qt_binance,
    "upbit": _qt_upbit,
    "bithumb": _qt_bithumb,
    "bitget": _qt_bitget,
    "coinbase": _qt_coinbase,
}


# --------------------------------------------------------------------------- 주식·지수·원자재 (Yahoo Finance)
# OKX 는 코인만 준다. 미국·한국 주식과 지수·금·환율은 Yahoo Finance Chart/Search API 가
# 이 환경에서 0.05~0.1초로 응답해 1차 소스로 쓴다. 한국 종목(.KS/.KQ)도 같은 API 로 원화
# 시세가 그대로 온다(네이버 금융 폴링은 예비용으로만 쓴다).
# 주의: Yahoo 는 일부 UA(긴 Chrome UA·curl)에 429 를 준다. 짧은 UA 만 통과한다.
YF_HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
YF_HEADERS = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}
YF_TIMEOUT = 5.0
STOCK_TTL = 120         # 주식 캔들 2분 파일 캐시
STOCK_TTL_DAILY = 900   # 일·주봉은 15분 캐시
STOCK_QUOTE_TTL = 60    # 주식 시세 1분 파일 캐시
# ── 주식 리스트 고속 시세 (2026-12-21) ──
# 종목마다 Yahoo chart 를 따로 부르면 Render→Yahoo 왕복이 1~1.5초라 24종을 8개 스레드로
# 받으면 8초 예산을 넘겨 절반이 빠지고 화면에 '—'가 남았다. Yahoo spark 는 한 요청으로
# 수십 종을 돌려줘서 한 번에 채운다. 그 값은 45초 동안 다시 묻지 않고, 새 값을 못 받아도
# 30분 안의 지난 스냅샷을 돌려줘 '—'로 고착되지 않게 한다.
STK_SNAP_TTL = 45       # 이 안에 받아 둔 주식 시세 스냅샷은 그대로 쓴다(초)
STK_SNAP_STALE = 1800   # 새 값을 못 받을 때 대신 돌려줄 지난 스냅샷의 최대 나이(30분)
STK_SPARK_CHUNK = 20    # spark 한 요청에 묶는 종목 수 (Yahoo 상한 20 — 없는 종목이 섞여도 나머지는 정상으로 온다)
STK_SPARK_WORKERS = 4   # spark 요청을 동시에 보내는 수
STK_SPARK_TIMEOUT = 2.4 # spark 한 요청의 시간 제한(초)
STK_SPARK_GRACE = 1.2   # spark 응답을 이만큼(초)까지만 기다리고, 늦으면 종목별 chart 로 바로 넘어간다
STK_SPARK_DOWN_SEC = 180  # spark 가 두 번 늦으면 이 시간(3분) 동안은 chart 로만 받는다(Yahoo 가 spark 를 늦출 때)
STK_CHART_MAX = 30      # 이보다 많은 종목을 한꺼번에 chart 로 보충하지 않는다(인기주 110종 폭주 방지)
STK_CHART_PAR = 6       # 종목별 chart 보충은 전체 합쳐 이 수만큼만 동시에 — Yahoo 가 한꺼번에 몰리면 늦춰진다
_STK_SPARK_STATE = {"fails": 0, "down_until": 0.0}
_STK_CHART_SEM = threading.Semaphore(STK_CHART_PAR)
_STK_REFRESH_LOCK = threading.Lock()
_STK_REFRESHING = set()
STK_TICKERS_BUDGET = 4.5  # /api/stock-tickers 한 번이 기다리는 최대(초)
STOCK_NEWS_TTL = 300
STOCK_RE = re.compile(r"^[A-Z0-9.^=\-]{1,20}$")

# 앱 타임프레임 -> (Yahoo interval, range, 초). 4h 는 1시간봉 4개를 묶어 만든다.
STOCK_TF = {
    "1m": ("1m", "1d", 60),
    "5m": ("5m", "5d", 300),
    "15m": ("15m", "10d", 900),
    "1h": ("60m", "3mo", 3600),
    "4h": ("60m", "6mo", 14400),
    "1d": ("1d", "2y", 86400),
    "1w": ("1wk", "10y", 604800),
}
# Yahoo 가 보관하는 분봉 기간. 이보다 오래된 과거 봉은 요청해도 오지 않는다.
STOCK_INTRADAY_MAX = {"1m": 7 * 86400, "5m": 59 * 86400, "15m": 59 * 86400, "60m": 720 * 86400}
# 봉 하나가 실제로 차지하는 달력 시간의 배수 — 장중만 거래하고(하루 6.5시간) 주말·휴장이 있어서
# 분봉은 5.4 배(하루 26봉 × 주 5일), 일봉은 1.45 배, 주봉은 1.02 배. 1,000봉을 청할 때
# 어디까지 과거를 받아야 하는지 정할 때 쓴다(15m 1,000봉 ≈ 56일 — Yahoo 분봉 보관 안).
_STOCK_SPAN_FACTOR = {"1m": 5.6, "5m": 5.6, "15m": 5.6, "60m": 5.6, "1d": 1.5, "1wk": 1.02}
# STOCK_TF 의 range 값이 담는 달력 길이(초).
_STOCK_RNG_SEC = {"1d": 86400, "5d": 5 * 86400, "10d": 10 * 86400, "1mo": 30 * 86400,
                  "3mo": 90 * 86400, "6mo": 180 * 86400, "1y": 365 * 86400,
                  "2y": 730 * 86400, "5y": 1825 * 86400, "10y": 3650 * 86400}

# 기본 제공 종목. (심볼, 한글 이름)
_US_STOCKS = (
    ("NVDA", "엔비디아"), ("TSLA", "테슬라"), ("AAPL", "애플"), ("MSFT", "마이크로소프트"),
    ("AMZN", "아마존"), ("META", "메타"), ("GOOGL", "구글"), ("AMD", "AMD"),
    ("AVGO", "브로드컴"), ("PLTR", "팔란티어"), ("NFLX", "넷플릭스"), ("COIN", "코인베이스"),
    ("MSTR", "스트래티지"), ("SPY", "S&P500 ETF"), ("QQQ", "나스닥100 ETF"), ("INTC", "인텔"),
    ("TSM", "TSMC"), ("JPM", "JP모건"), ("V", "비자"), ("WMT", "월마트"),
    ("DIS", "디즈니"), ("BA", "보잉"), ("IONQ", "아이온큐"), ("SOXL", "반도체 3배"),
    ("TQQQ", "나스닥 3배"),
)
_KR_STOCKS = (
    ("005930.KS", "삼성전자"), ("000660.KS", "SK하이닉스"), ("005380.KS", "현대차"),
    ("035420.KS", "NAVER"), ("035720.KS", "카카오"), ("373220.KS", "LG에너지솔루션"),
    ("012450.KS", "한화에어로스페이스"), ("034020.KS", "두산에너빌리티"), ("207940.KS", "삼성바이오로직스"),
    ("105560.KS", "KB금융"), ("005490.KS", "POSCO홀딩스"), ("051910.KS", "LG화학"),
    ("006400.KS", "삼성SDI"), ("068270.KS", "셀트리온"), ("000270.KS", "기아"),
    ("055550.KS", "신한지주"), ("323410.KS", "카카오뱅크"), ("042700.KS", "한미반도체"),
    ("247540.KQ", "에코프로비엠"), ("086520.KQ", "에코프로"),
)
# 일본 주식(도쿄증권거래소, Yahoo 의 '.T' 심볼). 가격은 엔(¥).
_JP_STOCKS = (
    ("7203.T", "도요타"), ("6758.T", "소니"), ("7974.T", "닌텐도"),
    ("9984.T", "소프트뱅크"), ("8035.T", "도쿄일렉트론"), ("9983.T", "패스트리테일링"),
    ("6861.T", "키엔스"), ("8306.T", "미쓰비시UFJ"), ("4063.T", "신에츠화학"),
    ("6501.T", "히타치"),
)
# 대만 주식(대만증권거래소, Yahoo 의 '.TW' 심볼). 가격은 대만달러(NT$).
_TW_STOCKS = (
    ("2330.TW", "TSMC"), ("2317.TW", "훙하이"), ("2454.TW", "미디어텍"),
    ("2308.TW", "델타전자"), ("0050.TW", "위안타이 대만50"), ("2881.TW", "푸방금융"),
    ("2603.TW", "에버그린"), ("2412.TW", "중화전신"), ("2882.TW", "캐세이금융"),
    ("2303.TW", "UMC"),
)
# 홍콩 주식(홍콩거래소, Yahoo 의 '.HK' 심볼). 가격은 홍콩달러(HK$).
_HK_STOCKS = (
    ("0700.HK", "텐센트"), ("9988.HK", "알리바바"), ("3690.HK", "메이투안"),
    ("1299.HK", "AIA"), ("0005.HK", "HSBC"),
)
# 스페인 주식(마드리드증권거래소, Yahoo 의 '.MC' 심볼). 가격은 유로(€).
_ES_STOCKS = (
    ("SAN.MC", "산탄데르"), ("TEF.MC", "텔레포니카"), ("ITX.MC", "인디텍스"),
    ("IBE.MC", "이베르드롤라"), ("BBVA.MC", "BBVA"), ("REP.MC", "렙솔"),
    ("AMS.MC", "아마데우스"),
)
# 중남미 대표 주식 — 멕시코(.MX, 페소 MX$) · 브라질(.SA, 헤알 R$).
_LATAM_STOCKS = (
    ("AMXB.MX", "아메리카 모빌"), ("BIMBOA.MX", "그루포 빔보"), ("WALMEX.MX", "월마트 멕시코"),
    ("PETR4.SA", "페트로브라스"), ("VALE3.SA", "발레"), ("ITUB4.SA", "이타우 은행"),
)
# (심볼, 이름, 종류) — 종류: idx 지수 / cmdty 원자재 / fx 환율
_OTHER_STOCKS = (
    ("^IXIC", "나스닥 종합", "idx"), ("^GSPC", "S&P500", "idx"), ("^DJI", "다우존스", "idx"),
    ("^KS11", "코스피", "idx"), ("^KQ11", "코스닥", "idx"), ("^SOX", "필라델피아 반도체", "idx"),
    ("^N225", "닛케이225", "idx"),
    # 미국 10년물 국채선물(CBOT)·미국 10년물 국채금리 — ZN=F 처럼 '=' 가 들어간 Yahoo 심볼.
    ("ZN=F", "미국 10년물 국채선물", "idx"), ("^TNX", "미국 10년물 국채금리", "idx"),
    ("^TWII", "대만 가권지수", "tw"), ("^HSI", "항셍지수", "hk"),
    ("^IBEX", "IBEX 35", "idx"), ("^MXX", "멕시코 IPC", "idx"), ("^BVSP", "브라질 보베스파", "idx"),
    ("^MERV", "아르헨티나 메르발", "idx"),
    ("GC=F", "금 선물", "cmdty"), ("SI=F", "은 선물", "cmdty"), ("CL=F", "WTI 유가", "cmdty"),
    ("BZ=F", "브렌트유", "cmdty"), ("KRW=X", "원·달러 환율", "fx"), ("USDJPY=X", "엔·달러 환율", "fx"),
    ("TWD=X", "달러·대만달러 환율", "tw"), ("HKD=X", "달러·홍콩달러 환율", "hk"),
    ("EURUSD=X", "유로·달러 환율", "fx"), ("MXN=X", "달러·멕시코페소 환율", "fx"), ("BRL=X", "달러·브라질헤알 환율", "fx"),
)


def _build_stocks():
    rows = []
    for sym, name in _US_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "us", "e": sym})
    for sym, name in _KR_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "kr", "e": sym})
    for sym, name in _JP_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "jp", "e": sym})
    for sym, name in _TW_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "tw", "e": sym})
    for sym, name in _HK_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "hk", "e": sym})
    for sym, name in _ES_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "es", "e": sym})
    for sym, name in _LATAM_STOCKS:
        rows.append({"m": sym, "k": name, "kind": "es", "e": sym})
    for sym, name, kind in _OTHER_STOCKS:
        rows.append({"m": sym, "k": name, "kind": kind, "e": sym})
    return rows


# 한글 이름만 있으면 영어·일본어 화면에서 '005930.KS' 같은 코드만 보이므로, 화면용 이름을 따로 둔다.
STOCK_EN = {
    "005930.KS": "Samsung Electronics", "000660.KS": "SK Hynix", "005380.KS": "Hyundai Motor",
    "035420.KS": "NAVER", "035720.KS": "Kakao", "373220.KS": "LG Energy Solution",
    "012450.KS": "Hanwha Aerospace", "034020.KS": "Doosan Enerbility", "207940.KS": "Samsung Biologics",
    "105560.KS": "KB Financial", "005490.KS": "POSCO Holdings", "051910.KS": "LG Chem",
    "006400.KS": "Samsung SDI", "068270.KS": "Celltrion", "000270.KS": "Kia",
    "055550.KS": "Shinhan Financial", "323410.KS": "KakaoBank", "042700.KS": "Hanmi Semiconductor",
    "247540.KQ": "EcoPro BM", "086520.KQ": "EcoPro",
    "^IXIC": "Nasdaq Composite", "^GSPC": "S&P 500", "^DJI": "Dow Jones",
    "^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^SOX": "Philadelphia Semiconductor",
    "GC=F": "Gold futures", "SI=F": "Silver futures", "CL=F": "WTI crude",
    "BZ=F": "Brent crude", "KRW=X": "USD/KRW", "USDJPY=X": "USD/JPY",
    "^N225": "Nikkei 225",
    "ZN=F": "US 10Y T-Note Futures", "^TNX": "US 10Y Treasury Yield",
    "7203.T": "Toyota Motor", "6758.T": "Sony Group", "7974.T": "Nintendo",
    "9984.T": "SoftBank Group", "8035.T": "Tokyo Electron", "9983.T": "Fast Retailing",
    "6861.T": "Keyence", "8306.T": "Mitsubishi UFJ", "4063.T": "Shin-Etsu Chemical",
    "6501.T": "Hitachi",
    "2330.TW": "TSMC", "2317.TW": "Hon Hai Precision", "2454.TW": "MediaTek",
    "2308.TW": "Delta Electronics", "0050.TW": "Yuanta Taiwan 50", "2881.TW": "Fubon Financial",
    "2603.TW": "Evergreen Marine", "2412.TW": "Chunghwa Telecom", "2882.TW": "Cathay Financial",
    "2303.TW": "United Microelectronics",
    "0700.HK": "Tencent", "9988.HK": "Alibaba", "3690.HK": "Meituan",
    "1299.HK": "AIA Group", "0005.HK": "HSBC Holdings",
    "^TWII": "TAIEX", "^HSI": "Hang Seng Index", "TWD=X": "USD/TWD", "HKD=X": "USD/HKD",
    "SAN.MC": "Banco Santander", "TEF.MC": "Telefónica", "ITX.MC": "Inditex",
    "IBE.MC": "Iberdrola", "BBVA.MC": "BBVA", "REP.MC": "Repsol", "AMS.MC": "Amadeus IT Group",
    "AMXB.MX": "América Móvil", "BIMBOA.MX": "Grupo Bimbo", "WALMEX.MX": "Walmart de México",
    "PETR4.SA": "Petrobras", "VALE3.SA": "Vale", "ITUB4.SA": "Itaú Unibanco",
    "^IBEX": "IBEX 35", "^MXX": "IPC Mexico", "^BVSP": "Bovespa", "^MERV": "MERVAL",
    "EURUSD=X": "EUR/USD", "MXN=X": "USD/MXN", "BRL=X": "USD/BRL",
    "NVDA": "NVIDIA", "TSLA": "Tesla", "AAPL": "Apple", "MSFT": "Microsoft",
    "AMZN": "Amazon", "META": "Meta", "GOOGL": "Google", "AVGO": "Broadcom",
    "PLTR": "Palantir", "NFLX": "Netflix", "COIN": "Coinbase", "MSTR": "Strategy",
    "SPY": "S&P 500 ETF", "QQQ": "Nasdaq 100 ETF", "INTC": "Intel", "TSM": "TSMC",
    "JPM": "JPMorgan", "V": "Visa", "WMT": "Walmart", "DIS": "Disney",
    "BA": "Boeing", "IONQ": "IonQ", "SOXL": "Semiconductor 3x", "TQQQ": "Nasdaq 3x",
}
STOCK_JA = {
    "005930.KS": "サムスン電子", "000660.KS": "SKハイニックス", "005380.KS": "現代自動車",
    "035420.KS": "NAVER", "035720.KS": "カカオ", "373220.KS": "LGエナジーソリューション",
    "012450.KS": "ハンファエアロスペース", "034020.KS": "斗山エナビリティ", "207940.KS": "サムスンバイオロジクス",
    "105560.KS": "KBフィナンシャル", "005490.KS": "POSCOホールディングス", "051910.KS": "LG化学",
    "006400.KS": "サムスンSDI", "068270.KS": "セルトリオン", "000270.KS": "起亜",
    "055550.KS": "新韓金融", "323410.KS": "カカオバンク", "042700.KS": "ハンミ半導体",
    "247540.KQ": "エコプロBM", "086520.KQ": "エコプロ",
    "^IXIC": "ナスダック総合", "^GSPC": "S&P500", "^DJI": "ダウ平均",
    "^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^SOX": "フィラデルフィア半導体",
    "GC=F": "金先物", "SI=F": "銀先物", "CL=F": "WTI原油",
    "BZ=F": "ブレント原油", "KRW=X": "ドル円・ウォン", "USDJPY=X": "ドル円",
    "^N225": "日経225",
    "ZN=F": "米国10年国債先物", "^TNX": "米国10年債利回り",
    "7203.T": "トヨタ自動車", "6758.T": "ソニーグループ", "7974.T": "任天堂",
    "9984.T": "ソフトバンクG", "8035.T": "東京エレクトロン", "9983.T": "ファーストリテイリング",
    "6861.T": "キーエンス", "8306.T": "三菱UFJ", "4063.T": "信越化学工業",
    "6501.T": "日立製作所",
    "2330.TW": "TSMC（台湾積体電路）", "2317.TW": "鴻海精密工業", "2454.TW": "MediaTek",
    "2308.TW": "デルタ電子", "0050.TW": "元大台湾50", "2881.TW": "富邦金融",
    "2603.TW": "長栄海運", "2412.TW": "中華電信", "2882.TW": "国泰金融",
    "2303.TW": "聯華電子",
    "0700.HK": "テンセント", "9988.HK": "アリババ", "3690.HK": "美団",
    "1299.HK": "AIAグループ", "0005.HK": "HSBC",
    "SAN.MC": "サンタンデール銀行", "TEF.MC": "テレフォニカ", "ITX.MC": "インディテックス",
    "IBE.MC": "イベルドローラ", "BBVA.MC": "BBVA", "REP.MC": "レプソル", "AMS.MC": "アマデウス",
    "AMXB.MX": "アメリカ・モビル", "BIMBOA.MX": "ビンボ", "WALMEX.MX": "ウォルマート・メヒコ",
    "PETR4.SA": "ペトロブラス", "VALE3.SA": "ヴァレ", "ITUB4.SA": "イタウ・ウニバンコ",
    "^IBEX": "IBEX 35", "^MXX": "メキシコ IPC", "^BVSP": "ボベスパ", "^MERV": "メルバル",
    "EURUSD=X": "ユーロ/ドル", "MXN=X": "ドル/メキシコペソ", "BRL=X": "ドル/ブラジルレアル",
    "NVDA": "エヌビディア", "TSLA": "テスラ", "AAPL": "アップル", "MSFT": "マイクロソフト",
    "AMZN": "アマゾン", "META": "メタ", "GOOGL": "グーグル", "AVGO": "ブロードコム",
    "PLTR": "パランティア", "NFLX": "ネットフリックス", "COIN": "コインベース", "MSTR": "ストラテジー",
    "SPY": "S&P500 ETF", "QQQ": "ナスダック100 ETF", "INTC": "インテル", "TSM": "TSMC",
    "JPM": "JPモルガン", "V": "ビザ", "WMT": "ウォルマート", "DIS": "ディズニー",
    "BA": "ボーイング", "IONQ": "アイオンQ", "SOXL": "半導体3倍", "TQQQ": "ナスダック3倍",
}

# 번체(대만·홍콩) 화면 이름. 대만·홍콩 종목은 현지 표기를 그대로 쓴다.
STOCK_ZH = {
    "005930.KS": "三星電子", "000660.KS": "SK 海力士", "005380.KS": "現代汽車",
    "035420.KS": "NAVER", "035720.KS": "Kakao", "373220.KS": "LG 新能源",
    "012450.KS": "韓華航太", "034020.KS": "斗山能源", "207940.KS": "三星生物製劑",
    "105560.KS": "KB 金融", "005490.KS": "POSCO 控股", "051910.KS": "LG 化學",
    "006400.KS": "三星SDI", "068270.KS": "賽特瑞恩", "000270.KS": "起亞",
    "055550.KS": "新韓金融", "323410.KS": "Kakao Bank", "042700.KS": "韓美半導體",
    "247540.KQ": "EcoPro BM", "086520.KQ": "EcoPro",
    "^IXIC": "納斯達克綜合", "^GSPC": "S&P 500", "^DJI": "道瓊指數",
    "^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^SOX": "費城半導體",
    "GC=F": "黃金期貨", "SI=F": "白銀期貨", "CL=F": "WTI 原油",
    "BZ=F": "布蘭特原油", "KRW=X": "美元/韓元", "USDJPY=X": "美元/日圓",
    "^N225": "日經225",
    "ZN=F": "美國10年期公債期貨", "^TNX": "美國10年期公債殖利率",
    "7203.T": "豐田汽車", "6758.T": "索尼集團", "7974.T": "任天堂",
    "9984.T": "軟銀集團", "8035.T": "東京威力科創", "9983.T": "迅銷",
    "6861.T": "基恩斯", "8306.T": "三菱UFJ", "4063.T": "信越化學",
    "6501.T": "日立",
    "2330.TW": "台積電", "2317.TW": "鴻海", "2454.TW": "聯發科",
    "2308.TW": "台達電", "0050.TW": "元大台灣50", "2881.TW": "富邦金",
    "2603.TW": "長榮", "2412.TW": "中華電", "2882.TW": "國泰金",
    "2303.TW": "聯電",
    "0700.HK": "騰訊控股", "9988.HK": "阿里巴巴", "3690.HK": "美團",
    "1299.HK": "友邦保險", "0005.HK": "滙豐控股",
    "^TWII": "加權指數", "^HSI": "恆生指數", "TWD=X": "美元/台幣", "HKD=X": "美元/港幣",
    "SAN.MC": "桑坦德銀行", "TEF.MC": "西班牙電信", "ITX.MC": "Inditex",
    "IBE.MC": "伊比德羅拉", "BBVA.MC": "BBVA", "REP.MC": "Repsol", "AMS.MC": "Amadeus",
    "AMXB.MX": "美洲電信", "BIMBOA.MX": "賓堡集團", "WALMEX.MX": "沃爾瑪墨西哥",
    "PETR4.SA": "巴西石油", "VALE3.SA": "淡水河谷", "ITUB4.SA": "伊塔烏銀行",
    "^IBEX": "IBEX 35", "^MXX": "墨西哥 IPC", "^BVSP": "巴西聖保羅指數", "^MERV": "阿根廷 MERVAL",
    "EURUSD=X": "歐元/美元", "MXN=X": "美元/墨西哥披索", "BRL=X": "美元/巴西雷亞爾",
    "NVDA": "輝達", "TSLA": "特斯拉", "AAPL": "蘋果", "MSFT": "微軟",
    "AMZN": "亞馬遜", "META": "Meta", "GOOGL": "Google", "AVGO": "博通",
    "PLTR": "Palantir", "NFLX": "Netflix", "COIN": "Coinbase", "MSTR": "Strategy",
    "SPY": "S&P 500 ETF", "QQQ": "納斯達克100 ETF", "INTC": "英特爾", "TSM": "台積電 ADR",
    "JPM": "摩根大通", "V": "Visa", "WMT": "沃爾瑪", "DIS": "迪士尼",
    "BA": "波音", "IONQ": "IonQ", "SOXL": "半導體3倍", "TQQQ": "納斯達克3倍",
}

# 스페인어(스페인·중남미) 화면 이름. 브랜드·티커는 그대로 쓰고, 일반명사·지수 이름만 스페인어로 적는다.
STOCK_ES = dict(STOCK_EN)
STOCK_ES.update({
    "012450.KS": "Hanwha Aerospace", "034020.KS": "Doosan Enerbility", "207940.KS": "Samsung Biologics",
    "105560.KS": "KB Financial", "055550.KS": "Shinhan Financial", "042700.KS": "Hanmi Semiconductor",
    "^SOX": "Semiconductores de Filadelfia",
    "ZN=F": "Futuros del bono a 10 años de EE. UU.", "^TNX": "Rendimiento del bono a 10 años de EE. UU.",
    "GC=F": "Oro (futuros)", "SI=F": "Plata (futuros)", "CL=F": "Petróleo WTI", "BZ=F": "Petróleo Brent",
    "^N225": "Nikkei 225", "^TWII": "TAIEX", "^HSI": "Hang Seng",
    "^IBEX": "IBEX 35", "^MXX": "IPC México", "^BVSP": "Bovespa", "^MERV": "MERVAL",
    "EURUSD=X": "EUR/USD", "MXN=X": "USD/MXN", "BRL=X": "USD/BRL",
    "7203.T": "Toyota Motor", "6758.T": "Sony Group", "7974.T": "Nintendo", "9984.T": "SoftBank Group",
    "8035.T": "Tokyo Electron", "9983.T": "Fast Retailing", "6861.T": "Keyence", "8306.T": "Mitsubishi UFJ",
    "4063.T": "Shin-Etsu Chemical", "6501.T": "Hitachi",
    "2330.TW": "TSMC", "2317.TW": "Hon Hai Precision", "2454.TW": "MediaTek", "2308.TW": "Delta Electronics",
    "0050.TW": "Yuanta Taiwan 50", "2881.TW": "Fubon Financial", "2603.TW": "Evergreen Marine",
    "2412.TW": "Chunghwa Telecom", "2882.TW": "Cathay Financial", "2303.TW": "United Microelectronics",
    "0700.HK": "Tencent", "9988.HK": "Alibaba", "3690.HK": "Meituan", "1299.HK": "AIA Group", "0005.HK": "HSBC Holdings",
    "SAN.MC": "Banco Santander", "TEF.MC": "Telefónica", "ITX.MC": "Inditex", "IBE.MC": "Iberdrola",
    "BBVA.MC": "BBVA", "REP.MC": "Repsol", "AMS.MC": "Amadeus IT Group",
    "AMXB.MX": "América Móvil", "BIMBOA.MX": "Grupo Bimbo", "WALMEX.MX": "Walmart de México",
    "PETR4.SA": "Petrobras", "VALE3.SA": "Vale", "ITUB4.SA": "Itaú Unibanco",
    "SOXL": "Semiconductores 3x", "TQQQ": "Nasdaq 3x",
})

# 검색 보조 키워드 — 이름에 그대로 없는 말(채권·10y·bond 등)로도 찾히게 종목별로 더한다.
STOCK_KW = {
    "ZN=F": "채권 국채 10년물 10y 10-year treasury note t-note bond futures 선물 国債 先物 公債 期貨",
    "^TNX": "채권 국채 10년물 10y 10-year treasury yield bond 금리 利回り 殖利率 公債 十年期",
}

STOCKS = _build_stocks()
for _row in STOCKS:
    _row["e"] = STOCK_EN.get(_row["m"], _row["m"])
    _row["j"] = STOCK_JA.get(_row["m"], _row.get("e") or _row["m"])
    _row["z"] = STOCK_ZH.get(_row["m"], _row.get("e") or _row["m"])
    _row["s"] = STOCK_ES.get(_row["m"], _row.get("e") or _row["m"])
    _row["kw"] = STOCK_KW.get(_row["m"], "")
# 대표 인기주(위 목록). /api/load 가 처음 내려보내는 몫이고, 서랍의 처음 60줄도 여기서 시작한다.
STOCK_POPULAR = list(STOCKS)
STOCK_MAP = {row["m"]: row for row in STOCKS}

# 전 종목 목록(한·미·일·대만 상장사 + 대표 인기주). tools/build_stock_catalog.py 가 만든 정적 JSON 을
# 시작할 때 한 번만 읽는다(요청마다 다시 읽지 않는다). 파일이 없으면 인기주만으로 조용히 돈다.
CATALOG_PATH = os.path.join(BASE_DIR, "data", "stocks_catalog.json")
CATALOG_META = {}


def _load_stock_catalog():
    """data/stocks_catalog.json → [(심볼, 이름, 종류), ...]. 깨진 줄은 건너뛴다."""
    global CATALOG_META
    try:
        with open(CATALOG_PATH, encoding="utf-8") as fp:
            doc = json.load(fp)
    except Exception:  # noqa: BLE001
        return []
    out, seen = [], set()
    for row in doc.get("rows") or []:
        try:
            sym = str(row[0] or "").strip().upper()
            name = str(row[1] or "").strip() or sym
            kind = str(row[2] or "").strip() or "us"
        except Exception:  # noqa: BLE001
            continue
        if not sym or sym in seen or not STOCK_RE.match(sym):
            continue
        seen.add(sym)
        out.append((sym, name[:48], kind))
    CATALOG_META = {
        "generated": doc.get("generated") or "",
        "popular": int(doc.get("popular") or 0),
        "sources": doc.get("source") or {},
        "added": doc.get("added") or {},
    }
    return out


def _attach_catalog():
    """인기주 뒤에 전 종목을 잇는다(이미 있는 심볼은 인기주 것을 그대로 둔다)."""
    added = 0
    for sym, name, kind in _load_stock_catalog():
        if sym in STOCK_MAP:
            continue
        row = {"m": sym, "k": name, "kind": kind, "e": name, "j": name, "z": name, "s": name}
        STOCKS.append(row)
        STOCK_MAP[sym] = row
        added += 1
    return added


CATALOG_ADDED = _attach_catalog()
# 받아 둔 목록의 종류별 개수(탭 개수·서랍 머리글에 쓴다).
STOCK_GROUP_COUNTS = {}
for _row in STOCKS:
    STOCK_GROUP_COUNTS[_row["kind"]] = STOCK_GROUP_COUNTS.get(_row["kind"], 0) + 1

_CATALOG_BYTES = (None, None, None)   # (원본 JSON, gzip, brotli) — 첫 요청 때 한 번만 만든다.


def _catalog_bytes():
    """전 종목을 3형 배열로 만든 JSON 바이트(원본·gzip·brotli)를 한 번만 만들어 재사용한다.

    brotli(품질 10)는 느린 CPU 에서 몇 초 걸려 첫 요청 때는 gzip 으로 먼저 답하고, 압축본은 뒤에서 한 번만 만든다.
    """
    global _CATALOG_BYTES
    raw, gz, br = _CATALOG_BYTES
    if raw is not None:
        return raw, gz, br
    rows = [[row["m"], row["k"], row["kind"]] for row in STOCKS]
    doc = {"n": len(rows), "generated": CATALOG_META.get("generated") or "", "rows": rows}
    raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz = gzip.compress(raw, 6)
    _CATALOG_BYTES = (raw, gz, None)
    try:
        if _brotli is not None:
            threading.Thread(target=_catalog_warm_br, name="catalog-br", daemon=True).start()
    except Exception:  # noqa: BLE001
        pass
    return raw, gz, None


def kind_of(market):
    """심볼 종류: crypto / us / kr / jp / idx / cmdty / fx."""
    m = (market or "").strip().upper()
    row = STOCK_MAP.get(m)
    if row:
        return row["kind"]
    # 접두어가 붙은 심볼(UPBIT:KRW-BTC, OKX:BTCUSDT)과 접두어 없는 코인 표기(KRW-BTC·BTC_KRW·BTC-USD)는 코인이다.
    pref = _SYMBOL_RE.match(m)
    if pref and pref.group(1).lower() in EXCHANGE_INFO:
        return "crypto"
    if any(shape.match(m) for _ex, shape in _SHAPE_EX):
        return "crypto"
    if MARKET_RE.match(m):
        return "crypto"
    if m.endswith(".KS") or m.endswith(".KQ"):
        return "kr"
    # 대만·홍콩 주식과 그 지수·환율
    if m.endswith(".TW") or m.endswith(".TWO") or m in ("^TWII", "TWD=X"):
        return "tw"
    if m.endswith(".HK") or m in ("^HSI", "HKD=X"):
        return "hk"
    # 스페인(마드리드 .MC)·멕시코(.MX)·브라질(.SA) 주식
    if m.endswith(".MC") or m.endswith(".MX") or m.endswith(".SA"):
        return "es"
    if m.endswith(".T"):
        return "jp"
    if m.startswith("^"):
        return "idx"
    if m.endswith("=X"):
        return "fx"
    if m.endswith("=F"):
        return "cmdty"
    return "us"


def is_crypto(market):
    return kind_of(market) == "crypto"


def es_ccy(market):
    """스페인·중남미 주식의 통화 코드 — 마드리드(.MC) EUR, 멕시코(.MX) MXN, 브라질(.SA) BRL."""
    m = (market or "").strip().upper()
    if m.endswith(".MX"):
        return "MXN"
    if m.endswith(".SA"):
        return "BRL"
    return "EUR"


def unit_of(market, lang="ko"):
    """가격 단위 표기(문장에 쓴다). lang 은 번체 화면에서 元·港元, 스페인어 화면에서 euros 를 쓰기 위한 것."""
    m = (market or "").strip().upper()
    market = (market or "").strip().upper()
    if m == "USDJPY=X":
        return "엔"
    if m == "EURUSD=X":
        return "달러"
    if m == "MXN=X":
        return "페소"
    if m == "BRL=X":
        return "헤알"
    if m == "^TNX":
        return "%"
    kind = kind_of(m)
    lang_l = str(lang or "").lower()
    zh = lang_l.startswith(("tw", "zh"))
    es = lang_l.startswith("es")
    if kind == "crypto":
        ccy = quote_of(m)
        if es:
            return {"KRW": "wones", "USD": "dólares"}.get(ccy, ccy)
        return {"KRW": "원", "USD": "달러"}.get(ccy, ccy)
    if kind == "es":
        ccy = es_ccy(m)
        if es:
            return {"EUR": "euros", "MXN": "pesos mexicanos", "BRL": "reales brasileños"}.get(ccy, ccy)
        return {"EUR": "유로", "MXN": "멕시코 페소", "BRL": "브라질 헤알"}.get(ccy, ccy)
    if kind == "tw":
        return "元" if zh else "대만달러"
    if kind == "hk":
        return "港元" if zh else "홍콩달러"
    if kind in ("kr", "fx"):
        return "원"
    if kind == "jp":
        return "엔"
    if kind == "idx":
        return "pt"
    return "달러"


def name_of(market):
    market = (market or "").strip().upper()
    row = STOCK_MAP.get(market)
    if row:
        return row["k"]
    if kind_of(market) == "crypto":
        base = base_of(market)
        return NAMES.get(base, base)
    return market


def _cache_slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(text))[:40]


def _yf_get(path, params, timeout=YF_TIMEOUT):
    """Yahoo 공개 API GET. 주 도메인이 막히면 query2 로 한 번 더 시도한다."""
    last = None
    for host in YF_HOSTS:
        try:
            res = requests.get(host + path, params=params, timeout=timeout, headers=YF_HEADERS)
            res.raise_for_status()
            return res.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise last if last else RuntimeError("yahoo unavailable")


def _yf_chart(market, interval, rng=None, period1=None, period2=None, timeout=YF_TIMEOUT):
    params = {"interval": interval, "includePrePost": "false"}
    if period1 and period2:
        params["period1"] = int(period1)
        params["period2"] = int(period2)
    else:
        params["range"] = rng or "1mo"
    body = _yf_get("/v8/finance/chart/" + _url_quote(market, safe=""), params, timeout)
    chart = body.get("chart") or {}
    result = chart.get("result") or []
    if not result:
        err = chart.get("error") or {}
        raise RuntimeError("yahoo %s" % (err.get("code") or "empty"))
    return result[0]


def _yf_rows(node):
    """Yahoo 차트 응답 -> [ts, open, high, low, close, volume]. 값이 빈 봉은 버린다."""
    ts = node.get("timestamp") or []
    quote = ((node.get("indicators") or {}).get("quote") or [{}])[0] or {}
    op = quote.get("open") or []
    hi = quote.get("high") or []
    lo = quote.get("low") or []
    cl = quote.get("close") or []
    vol = quote.get("volume") or []
    rows = []
    for i, stamp in enumerate(ts):
        try:
            close = cl[i]
            if close is None:
                continue
            o = op[i] if op[i] is not None else close
            h = hi[i] if hi[i] is not None else close
            low = lo[i] if lo[i] is not None else close
            v = vol[i] if i < len(vol) and vol[i] is not None else 0
            rows.append([int(stamp), float(o), float(h), float(low), float(close), float(v)])
        except (IndexError, TypeError, ValueError):
            continue
    rows.sort(key=lambda r: r[0])
    return rows


_YF_DAY = 86400
_YF_DAILY_FILL_MAX = 10        # 최근 10거래일까지만 분봉으로 메운다(그보다 오래된 구멍은 그냥 둔다)
_YF_FILL_RNG = ((5, "5d"), (10, "10d"), (30, "1mo"), (60, "3mo"))


def _yf_day_bucket(ts, off):
    """분봉 시각을 이 심볼 일봉의 하루 칸으로 맞춘다(off = 그 심볼 일봉 시각의 UTC 자정 오프셋)."""
    return int((int(ts) - off) // _YF_DAY) * _YF_DAY + off


def _yf_day_offset(rows):
    """이 심볼 일봉이 하루를 찍는 시각(UTC 자정 기준 초) — Yahoo 는 장 시작 시각으로 찍는다.

    ^KS11 은 00:00 UTC(09:00 KST), 미국 지수는 14:30 UTC(09:30 ET) 처럼 심볼마다 다르다.
    분봉을 하루로 묶을 때 같은 기준을 써야 봉이 어긋나지 않는다.
    """
    for row in reversed(rows or []):
        if row and row[0]:
            return int(row[0]) % _YF_DAY
    return 0


def _yf_meta_bar(meta, off=0):
    """Yahoo meta 만으로 그 거래일 일봉 하나를 만든다(시가는 알 수 없어 현재가로 둔다)."""
    meta = meta or {}
    price = _num(meta.get("regularMarketPrice"))
    stamp = _num(meta.get("regularMarketTime"))
    if not price or not stamp:
        return None
    hi = _num(meta.get("regularMarketDayHigh")) or price
    lo = _num(meta.get("regularMarketDayLow")) or price
    vol = _num(meta.get("regularMarketVolume"), 0.0) or 0.0
    return [_yf_day_bucket(stamp, off), float(price), max(hi, price), min(lo, price),
            float(price), float(vol)]


def _yf_intraday_days(market, since, off):
    """15분봉을 하루짜리 일봉으로 묶는다(since 이후만). 못 받으면 빈 목록 — 보완은 덤이다."""
    days = int(max(0.0, time.time() - since) // _YF_DAY) + 2
    rng = "3mo"
    for limit, name in _YF_FILL_RNG:
        if days <= limit:
            rng = name
            break
    try:
        rows = _yf_rows(_yf_chart(market, "15m", rng=rng))
    except Exception:  # noqa: BLE001
        return []
    out = {}
    for row in rows:
        if row[0] < since:
            continue
        bucket = _yf_day_bucket(row[0], off)
        cur = out.get(bucket)
        if cur is None:
            out[bucket] = [bucket, row[1], row[2], row[3], row[4], row[5]]
        else:
            cur[2] = max(cur[2], row[2])
            cur[3] = min(cur[3], row[3])
            cur[4] = row[4]
            cur[5] += row[5]
    return [out[k] for k in sorted(out)]


def _yf_null_days(node, off):
    """일봉 응답에서 OHLC 가 비어 온 봉의 날짜 — Yahoo 가 빠뜨린 거래일의 신호.

    `_yf_rows` 는 close 가 None 인 봉을 그냥 버리기 때문에, 버리기 전에 원본에서
    빈 봉의 자리를 먼저 모아 둔다(중간에 구멍이 나도 찾을 수 있게).
    """
    ts = (node or {}).get("timestamp") or []
    quote = (((node or {}).get("indicators") or {}).get("quote") or [{}])[0] or {}
    cl = quote.get("close") or []
    out = []
    for i, stamp in enumerate(ts):
        if i < len(cl) and cl[i] is None:
            try:
                out.append(_yf_day_bucket(stamp, off))
            except (TypeError, ValueError):
                continue
    return out


def _yf_fill_daily(market, rows, node):
    """야후 일봉에서 최근 1~2거래일 봉의 OHLC 가 비어 오는 문제를 보완한다.

    `^KS11`·`^KQ11` 같은 지수는 interval=1d 응답에서 최근 봉의 open/high/low/close 가
    null 로 내려온다(2026-12-18 아침: 12/17 봉이 통째로 null). `_yf_rows` 가 그 봉을
    버리면 차트가 그 전날에서 멈추거나 하루가 빠진 채 그려지고, 현재가가 늦게 보인다.
    · 비어 온 날만 15분봉을 하루로 묶어 채운다 — 이미 온 봉은 건드리지 않고,
      분봉에도 봉이 없는 날(휴장일)은 자연히 건너뛴다.
    · 마지막 봉은 meta(regularMarketPrice·장중 고저)로 맞춘다 — 분봉이 없어도 오늘 봉은 남긴다.
    · 일봉이 아예 비어 오면 meta 한 봉으로 대신한다(빈 차트보다 낫다).
    """
    meta = (node or {}).get("meta") or {}
    if not rows:
        bar = _yf_meta_bar(meta)
        return [bar] if bar else rows
    off = _yf_day_offset(rows)
    seen = set(int(r[0]) for r in rows)
    first = int(rows[0][0])
    ctp = ((meta.get("currentTradingPeriod") or {}).get("regular") or {})
    tip = _num(ctp.get("start")) or _num(meta.get("regularMarketTime"))
    tip = _yf_day_bucket(tip, off) if tip else 0
    holes = [b for b in _yf_null_days(node, off) if b > first]
    if tip > int(rows[-1][0]):
        holes.append(tip)                    # 마지막 봉 뒤로 비어 있는 오늘(또는 그 뒤)
    holes = sorted(b for b in set(holes) if b not in seen)
    # 최근 것만 채운다(오래된 구멍은 일봉을 그대로 두는 편이 정확하다).
    holes = [b for b in holes if not tip or tip - b <= _YF_DAILY_FILL_MAX * _YF_DAY]
    if holes:
        for bar in _yf_intraday_days(market, holes[0], off):
            if bar[0] not in seen:
                rows.append(bar)
                seen.add(bar[0])
        rows.sort(key=lambda r: r[0])
    bar = _yf_meta_bar(meta, off)
    if bar and bar[0] == int(rows[-1][0]):
        cur = rows[-1]
        cur[2] = max(cur[2], bar[2])          # 장중 고가·저가는 넓히기만 한다
        cur[3] = min(cur[3], bar[3])
        cur[4] = bar[4]
        cur[5] = max(cur[5], bar[5])
    elif bar and bar[0] > int(rows[-1][0]) and bar[0] not in seen:
        rows.append(bar)
    return rows


def _agg_rows(rows, sec):
    """1시간봉을 4시간봉처럼 묶는다(시가는 첫 봉, 종가는 마지막 봉, 거래량은 합)."""
    out = []
    for row in rows:
        bucket = (row[0] // sec) * sec
        if out and out[-1][0] == bucket:
            cur = out[-1]
            cur[2] = max(cur[2], row[2])
            cur[3] = min(cur[3], row[3])
            cur[4] = row[4]
            cur[5] += row[5]
        else:
            out.append([bucket, row[1], row[2], row[3], row[4], row[5]])
    return out


def _quote_ccy(market):
    """캔들 응답에 붙는 통화 코드. 화면은 심볼 종류로 표시를 정하지만 응답만 보는 쪽도 있게 남긴다."""
    kind = kind_of(market)
    if kind == "crypto":
        return quote_of(market)
    if kind in ("us", "idx", "cmdty"):
        return "USD"
    if kind == "jp":
        return "JPY"
    return "KRW"


def fetch_stock_candles(market, tf, count=300, to_ts=None):
    """주식·지수·원자재 캔들. 장이 닫혀 있어도 마지막 거래일 봉이 그대로 온다."""
    market = (market or "").strip().upper()
    if not STOCK_RE.match(market) or kind_of(market) == "crypto":
        raise RuntimeError("bad symbol")
    if tf not in STOCK_TF:
        tf = "1h"
    interval, rng, sec = STOCK_TF[tf]
    want = max(10, min(int(count or 300), CANDLE_COUNT_MAX))
    now = int(time.time())
    key = "stk_%s_%s%s" % (_cache_slug(market), tf, ("_to%d" % int(to_ts)) if to_ts else "")

    if to_ts is None:
        cached = _cache_read(key, STOCK_TTL if sec < 86400 else STOCK_TTL_DAILY)
        if cached and cached.get("rows"):
            return cached["rows"][-want:]
        # 기본 range 는 300봉 안팎만 담는다. 1,000봉을 청했을 때는 그 만큼을 넣는 range/
        # 구간을 골라야 Yahoo 가 모자란 봉을 돌려주지 않는다(분봉은 Yahoo 보관 한도 안에서).
        limit = STOCK_INTRADAY_MAX.get(interval)
        span = int(sec * want * _STOCK_SPAN_FACTOR.get(interval, 5.6)) + 60
        if span > _STOCK_RNG_SEC.get(rng, 0) * 0.95:
            p2 = now
            p1 = p2 - (min(span, limit) if limit else span)
            node = _yf_chart(market, interval, period1=p1, period2=p2)
        else:
            node = _yf_chart(market, interval, rng=rng)
        rows = _yf_rows(node)
        if tf == "1d":
            # 일봉은 최근 봉이 null 로 비어 오는 일이 있어 meta·분봉으로 보완한다.
            rows = _yf_fill_daily(market, rows, node)
        if tf == "4h":
            rows = _agg_rows(rows, sec)
        if not rows:
            raise RuntimeError("empty candles")
        _cache_write(key, {"ts": now, "rows": rows})
        return rows[-want:]

    # 과거 봉 더 보기: period1~period2 로 그 구간만 받는다.
    limit = STOCK_INTRADAY_MAX.get(interval)
    span = int(sec * want * 2.4)
    p2 = min(int(to_ts), now)
    p1 = p2 - span
    if limit:
        oldest = now - limit
        if p1 < oldest:
            p1 = oldest
            if p2 - p1 < sec * 15:
                return []
    rows = _yf_rows(_yf_chart(market, interval, period1=p1, period2=p2))
    if tf == "4h":
        rows = _agg_rows(rows, sec)
    rows = [r for r in rows if r[0] < p2]
    return rows[-want:]


def fetch_stock_quote(market):
    """주식·지수 한 종목의 현재가·등락률·거래량. 1분 파일 캐시."""
    market = (market or "").strip().upper()
    key = "stkq_" + _cache_slug(market)
    cached = _cache_read(key, STOCK_QUOTE_TTL)
    if cached and cached.get("p"):
        return cached
    node = _yf_chart(market, "1d", rng="5d")
    meta = node.get("meta") or {}
    price = _num(meta.get("regularMarketPrice"))
    if price is None:
        rows = _yf_rows(node)
        price = rows[-1][4] if rows else None
    if not price:
        raise RuntimeError("no price")
    prev = _num(meta.get("previousClose")) or _num(meta.get("chartPreviousClose"))
    chg = _num(meta.get("regularMarketChangePercent"))
    if chg is None and prev:
        chg = (price / prev - 1) * 100.0
    row = {
        "m": market,
        "p": round(price, 4),
        "r": round((chg or 0.0) / 100.0, 6),
        "v": round(_num(meta.get("regularMarketVolume"), 0.0) or 0.0, 0),
        "h": _num(meta.get("regularMarketDayHigh")),
        "l": _num(meta.get("regularMarketDayLow")),
        "c": meta.get("currency"),
        "n": meta.get("shortName") or meta.get("longName"),
        "t": _num(meta.get("regularMarketTime")),
    }
    _cache_write(key, row)
    _stk_snap_put(row)
    return row


def _stk_snap_key(market):
    return "stkf_" + _cache_slug(market)


def _stk_snap_get(market):
    """저장된 주식 시세 스냅샷 (row, 나이 초). 없거나 30분이 넘었으면 (None, None)."""
    key = _stk_snap_key(market)
    path = os.path.join(CACHE_DIR, key + ".json")
    try:
        age = time.time() - os.stat(path).st_mtime
        if age > STK_SNAP_STALE:
            return None, None
        with open(path, "r", encoding="utf-8") as fp:
            row = json.load(fp)
        if not isinstance(row, dict) or row.get("p") is None:
            return None, None
        return row, age
    except Exception:  # noqa: BLE001
        return None, None


def _stk_snap_put(row):
    if row and row.get("m") and row.get("p") is not None:
        _cache_write(_stk_snap_key(row["m"]), row)


def _spark_rows(symbols, timeout=STK_SPARK_TIMEOUT):
    """Yahoo spark — 한 요청으로 여러 종목의 현재가·등락률을 받는다.

    응답 {심볼: {close:[...최근 5거래일 종가], timestamp:[...], fulldayPrice, ...}}.
    현재가 = 마지막 종가, 전일 종가 = 그 앞 종가다(chart meta 의 regularMarketPrice·
    regularMarketChangePercent 와 같은 값이 나온다). 거래량·이름·통화는 spark 에 없다.
    """
    out = {}
    syms = [s for s in (symbols or []) if s]
    if not syms:
        return out
    body = _yf_get("/v8/finance/spark",
                   {"symbols": ",".join(syms), "range": "5d", "interval": "1d"}, timeout=timeout)
    if not isinstance(body, dict):
        return out
    want = set(syms)
    for key, node in body.items():
        if not isinstance(node, dict):
            continue
        sym = str(node.get("symbol") or key or "").strip().upper()
        if sym not in want:
            continue
        closes = [_num(c) for c in (node.get("close") or [])]
        closes = [c for c in closes if c is not None and c > 0]
        price = closes[-1] if closes else _num(node.get("fulldayPrice"))
        if not price:
            continue
        prev = closes[-2] if len(closes) >= 2 else None
        chg = (price / prev - 1.0) * 100.0 if prev else None
        if chg is None:
            pct = _num(node.get("fulldayChangePercent"))
            if pct is not None:
                chg = pct
        row = {"m": sym, "p": round(price, 4), "r": round((chg or 0.0) / 100.0, 6)}
        stamps = [_num(t) for t in (node.get("timestamp") or [])]
        stamps = [t for t in stamps if t]
        row["t"] = stamps[-1] if stamps else float(int(time.time()))
        out[sym] = row
    return out


def _spark_rows_safe(symbols, timeout):
    try:
        return _spark_rows(symbols, timeout=timeout)
    except Exception:  # noqa: BLE001
        return {}


def _stk_quote_limited(market, deadline):
    """종목별 chart 보충 — 전체에서 STK_CHART_PAR 개까지만 동시에 부른다."""
    wait = max(0.05, min(1.2, deadline - time.time()))
    if not _STK_CHART_SEM.acquire(timeout=wait):
        return None
    try:
        return fetch_stock_quote(market)
    finally:
        _STK_CHART_SEM.release()


def _stk_spark_note(ok):
    """spark 가 제때 응답하는지 기록 — 두 번 늦으면 3분 동안 spark 를 건넌다(회로 차단)."""
    st = _STK_SPARK_STATE
    if ok:
        st["fails"] = 0
        return
    st["fails"] += 1
    if st["fails"] >= 2:
        st["down_until"] = time.time() + STK_SPARK_DOWN_SEC
        st["fails"] = 0


def _stk_refresh_bg(symbols):
    """지난 스냅샷을 돌려준 종목을 뒤에서 새 값으로 바꿔 둔다(응답은 이미 나갔다)."""
    todo = []
    with _STK_REFRESH_LOCK:
        for s in symbols:
            if s in _STK_REFRESHING:
                continue
            _STK_REFRESHING.add(s)
            todo.append(s)
    if not todo:
        return
    try:
        fresh = {}
        if time.time() >= _STK_SPARK_STATE["down_until"]:
            chunks = [todo[i:i + STK_SPARK_CHUNK] for i in range(0, len(todo), STK_SPARK_CHUNK)]
            ex = ThreadPoolExecutor(max_workers=max(1, min(STK_SPARK_WORKERS, len(chunks))))
            futs = []
            try:
                futs = [ex.submit(_spark_rows_safe, ch, STK_SPARK_TIMEOUT) for ch in chunks]
                for fut in as_completed(futs, timeout=STK_SPARK_TIMEOUT + 0.4):
                    try:
                        fresh.update(fut.result() or {})
                    except Exception:  # noqa: BLE001
                        pass
            except FuturesTimeout:
                pass
            finally:
                for fut in futs:
                    fut.cancel()
                ex.shutdown(wait=False)
        for m, row in fresh.items():
            old, _age = _stk_snap_get(m)
            old = old or {}
            for k in ("v", "n", "c", "h", "l"):
                if row.get(k) is None and old.get(k) is not None:
                    row[k] = old[k]
            _stk_snap_put(row)
        # spark 가 못 준 것은 종목별 chart 로 — 단, 한 번에 STK_CHART_MAX 종까지만
        rest = [m for m in todo if m not in fresh][:STK_CHART_MAX]
        if rest:
            ex2 = ThreadPoolExecutor(max_workers=max(1, min(STK_CHART_PAR, len(rest))))
            try:
                futs2 = [ex2.submit(_stk_quote_limited, m, time.time() + 4.0) for m in rest]
                for fut in as_completed(futs2, timeout=4.2):
                    try:
                        row = fut.result()
                    except Exception:  # noqa: BLE001
                        row = None
                    if row and row.get("m"):
                        _stk_snap_put(row)
            except FuturesTimeout:
                pass
            finally:
                for fut in futs2:
                    fut.cancel()
                ex2.shutdown(wait=False)
    finally:
        with _STK_REFRESH_LOCK:
            for s in todo:
                _STK_REFRESHING.discard(s)


def fetch_stock_tickers(symbols, budget=8.0):
    """여러 종목 시세를 한 번에 모은다 — 스냅샷 캐시 → Yahoo spark 배치 → 종목별 chart 보충.

    1) 45초 안에 받아 둔 스냅샷은 그대로 돌려준다(즉시 응답).
    2) 45초가 지났어도 30분 안의 스냅샷이 있으면 그 값을 바로 돌려주고 새 값은 뒤에서 받는다
       (stale-while-revalidate — 한 번 받아 둔 종목은 늘 즉시 응답).
    3) 스냅샷이 아예 없는 종목만 spark 한 요청(20종씩, 동시에 여러 묶음)으로 한꺼번에 받는다.
    4) 그래도 못 받은 종목은 종목별 chart(fetch_stock_quote)로 보충한다 (spark 가 느리면 1.2초 만에 넘어간다).
    """
    started = time.time()
    deadline = started + max(0.5, float(budget or 8.0))
    syms, seen = [], set()
    for s in symbols or []:
        s = (s or "").strip().upper()
        if s and s not in seen:
            seen.add(s)
            syms.append(s)
    if not syms:
        return [], 0.0

    got, stale, need, bg = {}, {}, [], []
    now = time.time()
    for s in syms:
        row, age = _stk_snap_get(s)
        if row and age is not None:
            if age <= STK_SNAP_TTL:
                got[s] = dict(row)
            else:
                stale[s] = dict(row)
                got[s] = dict(row)       # 지난 값이라도 바로 보여 준다 — 새 값은 뒤에서
                bg.append(s)
        else:
            need.append(s)
    if bg:
        try:
            threading.Thread(target=_stk_refresh_bg, args=(bg,), daemon=True).start()
        except Exception:  # noqa: BLE001
            pass

    if need:
        # 1) spark 배치 — 20종씩 묶어 동시에 부른다. 잠깐(GRACE)만 기다리고, 그 안에 못 오면
        #    (Yahoo 가 spark 를 늦출 때) 종목별 chart 로 바로 넘어간다 — 8초를 통으로 쓰지 않는다.
        fresh = {}
        if time.time() >= _STK_SPARK_STATE["down_until"]:
            chunks = [need[i:i + STK_SPARK_CHUNK] for i in range(0, len(need), STK_SPARK_CHUNK)]
            ex = ThreadPoolExecutor(max_workers=max(1, min(STK_SPARK_WORKERS, len(chunks))))
            futs = []
            spark_ok = False
            try:
                futs = [ex.submit(_spark_rows_safe, ch,
                                  max(0.8, min(STK_SPARK_TIMEOUT, deadline - time.time() - 0.5)))
                        for ch in chunks]
                # 큰 묶음은 chart 보충 없이 spark 만 보므로 잠깐 더 기다린다
                grace_cap = STK_SPARK_GRACE if len(need) <= STK_CHART_MAX else STK_SPARK_GRACE + 1.0
                grace = max(0.35, min(grace_cap, deadline - time.time() - 0.4))
                for fut in as_completed(futs, timeout=grace):
                    try:
                        fresh.update(fut.result() or {})
                    except Exception:  # noqa: BLE001
                        pass
                spark_ok = True
            except FuturesTimeout:
                spark_ok = False
            finally:
                for fut in futs:
                    fut.cancel()
                ex.shutdown(wait=False)
            _stk_spark_note(spark_ok)
        for m, row in fresh.items():
            old = stale.get(m) or {}
            for k in ("v", "n", "c", "h", "l"):
                if row.get(k) is None and old.get(k) is not None:
                    row[k] = old[k]
            _stk_snap_put(row)
            got[m] = row

        # 2) spark 가 못 준 종목만 종목별 chart 로 (남은 예산 안에서) 보충한다.
        #    단, 한 요청에 30종을 넘는 큰 묶음(인기주 110종 등)은 chart 로 폭주하지 않는다 —
        #    spark 가 늦을 때 수십 개 chart 요청이 한꺼번에 몰려 Yahoo 가 더 느려지고
        #    정작 보이는 줄의 작은 요청까지 말리던 것. 큰 묶음은 스냅샷·지난 값으로 답한다.
        missing = [m for m in need if m not in got]
        if missing and len(need) <= STK_CHART_MAX and time.time() < deadline - 0.2:
            ex2 = ThreadPoolExecutor(max_workers=max(1, min(12, len(missing))))
            futs2 = []
            try:
                futs2 = [ex2.submit(_stk_quote_limited, m, deadline) for m in missing]
                for fut in as_completed(futs2, timeout=max(0.2, deadline - time.time())):
                    try:
                        row = fut.result()
                    except Exception:  # noqa: BLE001
                        row = None
                    if row and row.get("m"):
                        _stk_snap_put(row)
                        got[row["m"]] = dict(row)
            except FuturesTimeout:
                pass
            finally:
                for fut in futs2:
                    fut.cancel()
                ex2.shutdown(wait=False)

    # 새 값을 못 받은 종목은 지난 스냅샷으로 채운다 — '—' 로 남기지 않는다.
    for m in syms:
        if m not in got and m in stale:
            got[m] = stale[m]
    rows = [got[m] for m in syms if m in got]
    return rows, round(time.time() - started, 2)


def _yf_search_quotes(q, limit=8):
    """Yahoo 종목 검색. 주식·ETF·지수·선물·환율만 남긴다."""
    body = _yf_get("/v1/finance/search", {
        "q": q, "quotesCount": max(4, limit), "newsCount": 0, "listsCount": 0,
        "enableFuzzyQuery": "true",
    })
    out = []
    for it in body.get("quotes") or []:
        sym = str(it.get("symbol") or "").strip().upper()
        typ = str(it.get("quoteType") or "")
        if typ not in ("EQUITY", "ETF", "INDEX", "FUTURE", "CURRENCY"):
            continue
        if not STOCK_RE.match(sym):
            continue
        # 애플 관련주 선물(SAAPL=F) 같은 잡음은 기본 목록에 있는 것만 남긴다.
        if typ == "FUTURE" and sym not in STOCK_MAP:
            continue
        name = it.get("shortname") or it.get("longname") or sym
        out.append({"m": sym, "k": str(name)[:40], "kind": kind_of(sym),
                    "x": it.get("exchDisp") or it.get("exchange") or ""})
    return out


# --------------------------------------------------------------------------- 구 도메인 → 새 도메인
# 예전 주소(ai-chart-nh1b.onrender.com)로 들어온 방문자를 새 주소(aichartping.com)로 **301 영구 이동**한다.
# 공유 링크·검색 색인·북마크가 모두 새 도메인으로 모이게 하려는 것. 경로와 쿼리스트링은 그대로 붙여 옮긴다
# (`/?r=medium` → `https://aichartping.com/?r=medium`).
#   - 아래 경로는 옛 도메인에서도 그대로 200 으로 응답한다. Render 헬스체크(/healthz), API(/api/),
#     robots·sitemap(네이버 서치어드바이저·검색봇의 옛 도메인 소유확인), 그리고 정적 파일(이미 설치된
#     PWA 의 서비스 워커·아이콘·차트 엔진)이 깨지지 않게 하려는 것이다.
#   - Host 가 aichartping.com 이거나 로컬(127.0.0.1·localhost)이면 절대 이동하지 않는다(무한 루프 방지).
#   - Host 는 Render 가 원래 값을 넣어 주는 X-Forwarded-Host 를 먼저 보고, 없으면 request.host 를 쓴다.
REDIRECT_FROM_HOSTS = frozenset(h.strip().lower() for h in
                                os.environ.get("OLD_HOSTS", "ai-chart-nh1b.onrender.com").split(",") if h.strip())
REDIRECT_TO_ORIGIN = (os.environ.get("SITE_URL", "https://aichartping.com").strip()
                      or "https://aichartping.com").rstrip("/")
REDIRECT_KEEP_PATHS = frozenset(("/healthz", "/robots.txt", "/sitemap.xml", "/llms.txt", "/favicon.ico",
                                 "/draw-geom.js", "/autodraw.js", "/manifest.webmanifest", "/sw.js"))
REDIRECT_KEEP_PREFIXES = ("/api/", "/vendor/")
REDIRECT_KEEP_SUFFIXES = (".png", ".ico", ".svg", ".jpg", ".jpeg", ".webp", ".gif",
                          ".js", ".css", ".webmanifest", ".json", ".txt", ".xml")


def _request_hostname():
    """요청이 실제로 불린 호스트(포트·공백 제거, 소문자). 프록시 헤더를 먼저 본다."""
    host = (request.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
    if not host:
        host = (request.host or "").strip()
    return host.split(":")[0].strip().lower()


@app.before_request
def redirect_old_domain():
    """옛 도메인의 페이지 요청을 새 도메인으로 301 한다(정적 파일·API·헬스체크는 제외)."""
    if request.method not in ("GET", "HEAD"):
        return None
    if _request_hostname() not in REDIRECT_FROM_HOSTS:
        return None
    path = request.path or "/"
    if path in REDIRECT_KEEP_PATHS or path.startswith(REDIRECT_KEEP_PREFIXES):
        return None
    if path.lower().endswith(REDIRECT_KEEP_SUFFIXES):
        return None
    target = REDIRECT_TO_ORIGIN + path
    query = request.query_string.decode("latin-1")
    if query:
        target += "?" + query
    res = redirect(target, code=301)
    res.headers["Cache-Control"] = "no-cache"
    return res


# --------------------------------------------------------------------------- 정적 파일
# 브라우저에 내보내는 파일은 이 몇 가지뿐이다 — 화면·차트 보조 스크립트·차트 엔진과, 홈 화면 앱(PWA)
# 에 쓰는 매니페스트·서비스 워커·아이콘. 그 밖의 경로는 열지 않는다.
# send_from_directory 는 경로 조작(..)을 막고 없는 파일은 404 로 돌려준다.
def _clean_index_response():
    """클린 진입(?clean=1 · /ja)용 index.html — 응답 단계에서 거래소 초대(레퍼럴) 링크 요소를 지운다."""
    with open(os.path.join(BASE_DIR, "index.html"), encoding="utf-8") as fp:
        html = _strip_referral_markup(fp.read())
    res = Response(html, mimetype="text/html")
    # no-transform: 앞단 Cloudflare 가 HTML 을 풀었다가 자기 방식으로 다시 압축해 ETag 를 지우고
    # 크기를 도로 키우기(1.79 MB -> 513 KB) 때문에 — origin 이 보낸 brotli(약 369 KB)와 ETag 를 그대로 통과시킨다.
    res.headers["Cache-Control"] = "no-cache, no-transform"
    return res


@app.get("/")
def page_index():
    if _is_clean_view():
        return _clean_index_response()
    res = send_from_directory(BASE_DIR, "index.html", max_age=0)
    # no-transform — _clean_index_response 와 같은 이유(Cloudflare 의 HTML 재압축·ETag 제거 막음).
    res.headers["Cache-Control"] = "no-cache, no-transform"
    return res


@app.get("/ja")
def page_ja():
    """일본어 전용·거래소 초대(레퍼럴) 링크 없는 클린 페이지(네오앱 재심사 안내 주소).

    / 와 같은 index.html 을 내려주되, 응답에서 초대 링크 요소를 지우고 화면(JS)도 CLEAN 모드로 돌아
    어느 나라 IP·브라우저 언어에서도 거래소 가입/특전 링크를 그리지 않는다.
    """
    return _clean_index_response()


@app.get("/ja/")
def page_ja_slash():
    # 끝에 / 를 붙여 들어오면 상대 경로가 /ja/... 로 풀려 깨지므로 /ja 로 보낸다(쿼리는 유지).
    qs = request.query_string.decode("latin-1")
    return redirect("/ja" + ("?" + qs if qs else ""), code=301)


@app.get("/index.html")
def page_index_file():
    return page_index()


@app.get("/draw-geom.js")
def page_draw_geom():
    return send_from_directory(BASE_DIR, "draw-geom.js", max_age=300)


@app.get("/autodraw.js")
def page_autodraw():
    # ✨ 자동작도 계산(지지·저항 겹침·추세선·피보나치·볼륨 프로파일·앵커 VWAP·오더블록) — 순수 JS
    return send_from_directory(BASE_DIR, "autodraw.js", max_age=300)


# ── 홈 화면 앱(PWA)
# 매니페스트·서비스 워커는 '늘 새것'을 받아야 해서 no-cache, 아이콘은 내용이 고정이라 오래 캐시한다.
# 매니페스트는 확장자만으로는 octet-stream 으로 나가므로 mimetype 을 직접 지정한다.
@app.get("/manifest.webmanifest")
def page_manifest():
    res = send_from_directory(BASE_DIR, "manifest.webmanifest", max_age=0)
    res.headers["Cache-Control"] = "no-cache"
    res.mimetype = "application/manifest+json"
    return res


@app.get("/sw.js")
def page_service_worker():
    # 서비스 워커 파일이 캐시되면 새 배포가 며칠씩 늦게 적용된다. 항상 재확인하게 둔다.
    res = send_from_directory(BASE_DIR, "sw.js", max_age=0)
    res.headers["Cache-Control"] = "no-cache"
    res.mimetype = "application/javascript"
    return res


@app.get("/icon-192.png")
def page_icon_192():
    return send_from_directory(BASE_DIR, "icon-192.png", max_age=86400 * 7)


@app.get("/icon-512.png")
def page_icon_512():
    return send_from_directory(BASE_DIR, "icon-512.png", max_age=86400 * 7)


@app.get("/icon-maskable-512.png")
def page_icon_maskable():
    return send_from_directory(BASE_DIR, "icon-maskable-512.png", max_age=86400 * 7)


@app.get("/apple-touch-icon.png")
def page_apple_touch_icon():
    # iOS 는 <link rel="apple-touch-icon"> 를 읽는다. 180x180 이 표준 크기다.
    return send_from_directory(BASE_DIR, "apple-touch-icon.png", max_age=86400 * 7)


@app.get("/favicon-32.png")
def page_favicon_32():
    # CP 모노그램 파비콘(32x32) — head 의 <link rel="icon"> 가 가리킨다.
    return send_from_directory(BASE_DIR, "favicon-32.png", max_age=86400 * 7)


@app.get("/logo-cp.png")
def page_logo_cp():
    # 2026-12-21 확정한 ChartPing 공식 로고(CP 모노그램 · 화이트 CP + 파란 상승선 + 핑 도트).
    # 랜딩 헤더·부팅 스플래시·소개 모달이 쓴다.
    return send_from_directory(BASE_DIR, "logo-cp.png", max_age=86400 * 7)


@app.get("/og-preview.png")
def page_og_preview():
    # 카카오톡·SNS 링크 미리보기용 1200x630 이미지(og:image / twitter:image).
    return send_from_directory(BASE_DIR, "og-preview.png", max_age=86400 * 7)


# --------------------------------------------------------------------------- 응답 압축 · ETag (대역폭 다이어트, 2026-12-31)
# Render 무료 대역폭(월 5 GB)을 넘겨 사이트가 멈춘 뒤 넣은 절감 장치다.
#  1) 큰 HTML(index.html 1.79 MB)·JSON 을 origin 에서 곧바로 brotli/gzip 으로 압축해 내보낸다.
#     앞단(Render 의 Cloudflare)이 다시 압축할 일이 없어 서비스가 내보내는 바이트가 그대로 줄어든다.
#  2) 바뀌지 않은 HTML 과 초기 데이터(/api/load)는 ETag 로 304(본문 0바이트)를 돌려준다.
#  3) /terms·/privacy 는 Cloudflare 이메일 난독화 보호(no-transform) 때문에 손대지 않는다.
try:
    import brotli as _brotli
    getattr(_brotli, "compress")
except Exception:  # pragma: no cover - brotli 가 없으면 gzip 만 쓴다
    _brotli = None

_COMPRESS_MIN = 1024                       # 이보다 짧은 응답은 압축해도 커지기만 한다
_COMPRESS_MIMES = ("text/html", "text/css", "text/plain", "text/javascript",
                   "application/javascript", "application/json", "application/xml",
                   "text/xml", "image/svg+xml", "application/manifest+json")
_NO_TOUCH_PATHS = ("/terms", "/privacy")   # no-transform 법적 페이지 — Cloudflare 이메일 난독화 유지
_ETAG_PATHS = ("/", "/index.html", "/ja", "/whatif", "/whatif/", "/vs/tradingview", "/vs/tradingview/", "/api/load")
_ENC_CACHE = {}                            # (원본 sha1, 인코딩) -> 압축 바이트 — 큰 본문(200 KB+)만
_ENC_LOCK = threading.Lock()
_ENC_CACHE_MAX = 8                         # 큰 HTML 변형(index·clean·ja) 몇 개만 — 잦은 JSON 이 밀어내지 않는다
_ENC_CACHE_MIN = 200_000


def _ae_quality(header, token):
    """Accept-Encoding 에서 token 의 q 값(없으면 None). 예: 'gzip, br;q=0.9' -> br:0.9"""
    found = None
    for part in (header or "").split(","):
        seg = part.strip().split(";")
        name = (seg[0] or "").strip().lower()
        if name != token:
            continue
        q = 1.0
        for p in seg[1:]:
            p = p.strip().lower()
            if p.startswith("q="):
                try:
                    q = float(p[2:])
                except ValueError:
                    q = 0.0
        found = q if found is None else max(found, q)
    return found


def _accept_encoding_pick():
    """클라이언트가 받는 압축 형식 — brotli 우선, 없으면 gzip. 둘 다 아니면 None."""
    enc = (request.headers.get("Accept-Encoding") or "").lower()
    if not enc:
        return None
    star = _ae_quality(enc, "*")
    qbr = _ae_quality(enc, "br")
    qgz = _ae_quality(enc, "gzip")
    if qbr is None:
        qbr = star
    if qgz is None:
        qgz = star
    if _brotli is not None and qbr and qbr > 0:
        return "br"
    if qgz and qgz > 0:
        return "gzip"
    return None


def _compressed_body(raw, enc):
    """본문 바이트를 enc(br/gzip)로 압축한다.

    큰 본문(index.html 등)만 결과를 캐시한다 — 작은 JSON 은 응답마다 내용이 달라 캐시가 쓸모없고,
    그런 항목이 캐시를 채우면 정리 때 index.html 압축본까지 지워지기 때문이다.
    """
    big = len(raw) >= _ENC_CACHE_MIN
    key = (hashlib.sha1(raw).hexdigest(), enc)
    if big:
        with _ENC_LOCK:
            hit = _ENC_CACHE.get(key)
        if hit is not None:
            return hit
    if enc == "br":
        if _brotli is None:
            return None
        out = _brotli.compress(raw, quality=9)       # 요청 길에서는 빠른 품질(1.79 MB -> 401 KB). 품질 11 은 Render 에서 3분 넘게 걸렸다
    else:
        out = gzip.compress(raw, 9)
    if big:
        with _ENC_LOCK:
            if len(_ENC_CACHE) >= _ENC_CACHE_MAX:
                _ENC_CACHE.clear()
            _ENC_CACHE[key] = out
    return out


def _catalog_warm_br():
    """전 종목 목록의 brotli 압축본을 뒤에서 한 번만 만든다(첫 요청은 gzip 으로 즉시 답한다)."""
    global _CATALOG_BYTES
    if _brotli is None:
        return
    try:
        raw, gz, br = _CATALOG_BYTES
        if raw is None or br is not None:
            return
        # 품질 10 — 11 과 거의 같고(126.5 vs 127.6 KB) 반으로 빨라 Render 처럼 느린 CPU 에서도
        # 뒤에서 몇 초 안에 끝난다(2026-12-31 라이브 확인: 품질 11 워밍은 3분이 넘게 걸려 걷어냈다).
        out = _brotli.compress(raw, quality=10)
        _CATALOG_BYTES = (raw, gz, out)
    except Exception:  # noqa: BLE001
        pass


def _bandwidth_diet_apply(resp):
    if request.method not in ("GET", "HEAD"):
        return resp
    path = request.path or "/"
    if path in _NO_TOUCH_PATHS:
        return resp
    mime = (resp.mimetype or "").lower()
    want_body = request.method == "GET" and resp.status_code == 200 and mime in _COMPRESS_MIMES
    etag_route = path in _ETAG_PATHS and resp.status_code == 200
    if not (want_body or etag_route):
        return resp
    if resp.direct_passthrough:
        resp.direct_passthrough = False
    raw = resp.get_data()
    if etag_route and raw:
        etag = 'W/"%s"' % hashlib.sha1(raw).hexdigest()[:20]
        resp.headers["ETag"] = etag
        inm = request.headers.get("If-None-Match") or ""
        if etag in inm or inm.strip() == "*":
            resp.status_code = 304
            resp.set_data(b"")
            return resp
    if not want_body or len(raw) < _COMPRESS_MIN or resp.headers.get("Content-Encoding"):
        return resp
    enc = _accept_encoding_pick()
    if not enc:
        return resp
    out = _compressed_body(raw, enc)
    if not out or len(out) >= len(raw):
        return resp
    resp.set_data(out)
    resp.headers["Content-Encoding"] = enc
    vary = resp.headers.get("Vary") or ""
    if "accept-encoding" not in vary.lower():
        resp.headers["Vary"] = (vary + ", Accept-Encoding") if vary else "Accept-Encoding"
    return resp


@app.after_request
def _bandwidth_diet(resp):
    """응답 압축(brotli/gzip) + ETag 304. 실패해도 원래 응답을 그대로 내보낸다."""
    try:
        return _bandwidth_diet_apply(resp)
    except Exception:  # noqa: BLE001
        return resp


SITE_ORIGIN = "https://aichartping.com"


@app.get("/robots.txt")
def page_robots():
    # 검색엔진(네이버·구글) 색인 허용과 사이트맵 위치.
    body = "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % SITE_ORIGIN
    res = Response(body, mimetype="text/plain")
    res.headers["Cache-Control"] = "public, max-age=3600"
    return res


@app.get("/llms.txt")
def page_llms_txt():
    # llmstxt.org 형식의 영문 안내(저장소 루트 llms.txt) — AI 어시스턴트·검색봇이 사이트 요약과 주요 주소를
    # 읽는 정적 파일이다. robots.txt·sitemap.xml 과 같은 방식으로 text/plain; charset=utf-8 로 내려준다.
    # 공개 문서이므로 운영자 실명은 적지 않는다(실명은 /terms·/privacy 법적 페이지에만).
    try:
        with open(os.path.join(BASE_DIR, "llms.txt"), encoding="utf-8") as fp:
            body = fp.read()
    except OSError:
        return Response("not found", status=404, mimetype="text/plain")
    res = Response(body, mimetype="text/plain")
    res.headers["Cache-Control"] = "public, max-age=3600"
    return res


@app.get("/sitemap.xml")
def page_sitemap():
    # 한국어(기본)와 언어별 주소(?lang=en/ja/tw)를 함께 알린다.
    today = time.strftime("%Y-%m-%d", time.gmtime())
    urls = [SITE_ORIGIN + "/"] + [SITE_ORIGIN + "/?lang=" + code for code in ("en", "ja", "tw", "es")]
    urls += [SITE_ORIGIN + "/whatif", SITE_ORIGIN + "/whatif?lang=en"]
    # 2026-12-31 — 영문 비교 랜딩(ChartPing vs TradingView Basic, as of Dec 2026). 영어권 SEO·AI 검색 유입용.
    urls += [SITE_ORIGIN + "/vs/tradingview"]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for i, u in enumerate(urls):
        pr = "1.0" if i == 0 else ("0.8" if (u.startswith(SITE_ORIGIN + "/whatif") or u.startswith(SITE_ORIGIN + "/vs/")) else "0.7")
        parts.append("  <url><loc>%s</loc><lastmod>%s</lastmod><changefreq>daily</changefreq>"
                     "<priority>%s</priority></url>" % (u, today, pr))
    parts.append("</urlset>")
    res = Response("\n".join(parts) + "\n", mimetype="application/xml")
    res.headers["Cache-Control"] = "public, max-age=3600"
    return res


# --------------------------------------------------------------------------- 법적 페이지
# 이용약관(/terms) · 개인정보처리방침(/privacy) — 2026-12-22 AppFor.ai 심사 반려
# ("약관·개인정보처리방침이 없고 운영자 성명이 없다") 해소용.
# 운영자 실명(Jonghyeok Lee · 이종혁)은 홍보 콘텐츠가 아닌 이 두 법적 페이지와
# 화면 아래 작은 법적 링크(소개 모달 · 랜딩 하단 · 모바일 하단)에만 적는다.
LEGAL_EMAIL = "ljh5494@gmail.com"
LEGAL_OPERATOR_EN = "Jonghyeok Lee (이종혁)"
LEGAL_OPERATOR_KO = "이종혁 (Jonghyeok Lee)"
LEGAL_EFFECTIVE_EN = "December 22, 2026"
LEGAL_EFFECTIVE_KO = "2026년 12월 22일"

_LEGAL_CSS = """
:root{color-scheme:light dark}
*{box-sizing:border-box}
body{margin:0;background:#f5f7fb;color:#161a24;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Apple SD Gothic Neo","Malgun Gothic",Roboto,"Noto Sans KR",sans-serif;font-size:15.5px;line-height:1.68;-webkit-text-size-adjust:100%}
a{color:#2456e6;text-underline-offset:2px}
.wrap{max-width:780px;margin:0 auto;padding:18px 20px 48px}
header.top{display:flex;align-items:center;justify-content:space-between;gap:10px 16px;flex-wrap:wrap;padding:10px 0 14px;border-bottom:1px solid #e1e5ef}
.brand{display:inline-flex;align-items:center;gap:8px;font-size:17px;font-weight:800;letter-spacing:-.01em;color:inherit;text-decoration:none}
.brand b{color:#2456e6}
nav.links{display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap;font-size:13px}
nav.links a{color:#4c566c;text-decoration:none}
nav.links a:hover{text-decoration:underline}
nav.links a.on{color:#161a24;font-weight:700}
nav.links .sep{color:#b8bfce}
main{margin-top:26px}
h1{margin:4px 0 8px;font-size:28px;line-height:1.24;letter-spacing:-.02em}
h2{margin:30px 0 6px;font-size:17px;line-height:1.35;letter-spacing:-.01em}
p{margin:8px 0}
ul{margin:8px 0;padding-left:20px}
li{margin:5px 0}
.meta{margin:0 0 20px;font-size:13.5px;color:#59637a}
.lead{font-size:16px}
.card{border:1px solid #e1e5ef;background:#fff;border-radius:14px;padding:12px 16px;margin:16px 0}
.card b{display:block;margin-bottom:3px}
code{font-size:.9em;background:#eaeef7;padding:1px 5px;border-radius:5px;word-break:break-all}
footer{display:flex;justify-content:space-between;gap:6px 16px;flex-wrap:wrap;margin-top:42px;padding-top:14px;border-top:1px solid #e1e5ef;font-size:12.5px;color:#6b7489}
footer a{color:inherit}
@media (prefers-color-scheme:dark){
body{background:#0b0e15;color:#e7eaf2}
a{color:#8ab2ff}
header.top,footer{border-color:#242a3a}
.brand b{color:#7fa8ff}
nav.links a{color:#9aa4b9}
nav.links a.on{color:#e7eaf2}
.meta{color:#9aa4b9}
.card{background:#121725;border-color:#242a3a}
code{background:#1b2132}
footer{color:#8b95aa}
}
@media (max-width:520px){h1{font-size:24px}.wrap{padding:14px 16px 40px}}
"""

_LEGAL_TERMS_EN = """
<h1>Terms of Use</h1>
<p class="meta">ChartPing · <a href="https://aichartping.com">aichartping.com</a> · Effective date: December 22, 2026<br>Operator: Jonghyeok Lee (이종혁) · Contact: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
<p class="lead">These Terms of Use ("Terms") govern your use of ChartPing, a free web charting and simulation service at https://aichartping.com (the "Service"), operated by Jonghyeok Lee, an individual operator (the "Operator", "we", "us"). By accessing or using the Service, you agree to these Terms. If you do not agree, please do not use the Service.</p>

<h2>1. What ChartPing is — and is not</h2>
<ul>
<li><b>ChartPing is an information and charting tool.</b> It shows market data, drawing tools, indicators, price and indicator alerts, and simulated trading games for information and education.</li>
<li><b>ChartPing is not a broker, dealer, exchange, investment adviser, or financial institution.</b> It does not execute real trades, accept deposits, hold customer funds, or intermediate any transaction on any exchange.</li>
<li><b>Nothing on ChartPing is investment advice.</b> No content is a recommendation, solicitation, or offer to buy or sell any financial instrument. You are solely responsible for your own investment decisions.</li>
<li><b>All trading is simulated.</b> The 3-day AI battle, survival mode and friend duels use virtual money (paper trading) only. No real money, assets or rewards can be deposited, withdrawn, or paid out through the Service.</li>
<li><b>No paid signal rooms or trading groups.</b> ChartPing does not run paid groups or signal rooms and never asks users to send money or deposit funds.</li>
</ul>

<h2>2. Market data and third-party sources</h2>
<p>Prices, candles, indices, exchange rates and other market data are obtained from public APIs of third-party providers, including OKX, Binance, Upbit, Bithumb, Bitget, Coinbase and Yahoo Finance. Data may be delayed, incomplete, or inaccurate, and may be changed or discontinued by the providers at any time. The Service is provided "as is" and "as available", without warranties of any kind, including accuracy, availability, or fitness for a particular purpose. Do not rely on the Service as the sole basis for any trading decision.</p>

<h2>3. Third-party links and referral links</h2>
<p>The Service may contain links to third-party websites, including optional referral (invite) links to cryptocurrency exchanges. Signing up through those links is entirely voluntary, and the terms and privacy policies of the relevant exchange apply to your relationship with it. Where you sign up through a referral link, the Operator may receive a referral commission from that exchange at no additional cost to you. This does not alter the content of the Service or constitute a recommendation of the exchange.</p>

<h2>4. Acceptable use</h2>
<p>You agree not to:</p>
<ul>
<li>use the Service in violation of any applicable law or regulation;</li>
<li>interfere with, disrupt, overload, or attempt to gain unauthorized access to the Service or its infrastructure;</li>
<li>scrape, copy, resell, or systematically extract data or functionality from the Service without permission, or use automated means that unfairly burden the Service;</li>
<li>misrepresent the Service as a broker, exchange, or source of investment advice.</li>
</ul>

<h2>5. Intellectual property</h2>
<p>The ChartPing name, logo, design, text and source code belong to the Operator or their respective owners. The chart engine uses TradingView Lightweight Charts™, Copyright (c) TradingView, Inc., licensed under the Apache License 2.0. Market data belongs to the respective exchanges and data providers.</p>

<h2>6. Changes and availability of the Service</h2>
<p>The Service is free and operated by an individual. We may modify, suspend, or discontinue all or part of the Service at any time without notice. We do not guarantee that the Service will be available at all times or free of errors.</p>

<h2>7. Disclaimer and limitation of liability</h2>
<p>To the fullest extent permitted by applicable law, the Operator is not liable for any direct, indirect, incidental, special, or consequential damages arising out of or relating to your use of, or inability to use, the Service, including any loss resulting from reliance on market data or other information shown in the Service. Nothing in these Terms limits any liability that cannot be limited under applicable law.</p>

<h2>8. Changes to these Terms</h2>
<p>We may update these Terms from time to time. The updated Terms will be posted on this page with a new effective date. Continued use of the Service after an update constitutes acceptance of the updated Terms.</p>

<h2>9. Governing law</h2>
<p>These Terms are governed by the laws of the Republic of Korea. Any dispute arising out of or in connection with the Service is subject to the jurisdiction of the competent courts of the Republic of Korea.</p>

<h2>10. Contact</h2>
<p>Operator: Jonghyeok Lee (이종혁)<br>Email: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
"""

_LEGAL_TERMS_KO = """
<h1>이용약관</h1>
<p class="meta">차트핑 (ChartPing) · <a href="https://aichartping.com">aichartping.com</a> · 시행일: 2026년 12월 22일<br>운영자: 이종혁 (Jonghyeok Lee) · 문의: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
<p class="lead">본 이용약관(이하 "약관")은 개인 운영자 이종혁(이하 "운영자")이 https://aichartping.com 에서 무료로 제공하는 웹 차트·모의투자 서비스 "차트핑(ChartPing)"(이하 "서비스")의 이용 조건을 정합니다. 서비스에 접속하거나 이용하면 본 약관에 동의하는 것으로 봅니다. 동의하지 않으시면 서비스를 이용하지 마세요.</p>

<h2>1. 차트핑이 하는 일 — 그리고 하지 않는 일</h2>
<ul>
<li><b>차트핑은 정보·차트 도구입니다.</b> 시세와 차트, 작도 도구, 지표, 가격·지표 알림, 모의투자 게임을 정보 제공과 학습 목적으로 보여 줍니다.</li>
<li><b>차트핑은 증권사·거래소·투자자문사·금융회사가 아닙니다.</b> 실제 매매를 체결하거나, 예치금을 받거나, 고객 자금을 보관하거나, 어느 거래소의 거래를 중개하지 않습니다.</li>
<li><b>차트핑의 어떤 내용도 투자 자문이 아닙니다.</b> 어떤 내용도 금융상품의 매수·매도를 권유하거나 청약을 권하는 것이 아닙니다. 투자 판단의 책임은 전적으로 이용자 본인에게 있습니다.</li>
<li><b>모든 거래는 모의투자입니다.</b> 3일 AI 대결, 100배 서바이벌, 친구 대결은 모두 가상 자금으로만 진행됩니다. 서비스를 통해 실제 돈이나 자산을 예치·출금·지급할 수 없습니다.</li>
<li><b>유료 리딩방·신호방을 운영하지 않습니다.</b> 차트핑은 유료방이나 리딩방을 운영하지 않으며, 송금이나 입금을 요구하지 않습니다.</li>
</ul>

<h2>2. 시세와 제3자 정보</h2>
<p>시세·캔들·지수·환율 등 시장 정보는 OKX, 바이낸스, 업비트, 빗썸, 비트겟, 코인베이스, Yahoo Finance 등 제3자 제공자의 공개 API에서 받아옵니다. 정보는 지연되거나 불완전하거나 부정확할 수 있고, 제공자가 언제든 바꾸거나 중단할 수 있습니다. 서비스는 "있는 그대로" 제공되며 정확성·가용성·특정 목적 적합성에 대한 보증을 하지 않습니다. 시세 정보만을 근거로 매매 판단을 내리지 마세요.</p>

<h2>3. 제3자 링크와 초대(레퍼럴) 링크</h2>
<p>서비스에는 제3자 웹사이트로 가는 링크가 있을 수 있으며, 여기에는 암호화폐 거래소의 선택적 초대(레퍼럴) 링크가 포함됩니다. 초대 링크를 통한 가입은 전적으로 자유이며, 해당 거래소와의 관계에는 그 거래소의 약관과 개인정보처리방침이 적용됩니다. 초대 링크로 가입하시면 운영자가 해당 거래소로부터 소개 수수료를 받을 수 있으나, 이용자에게 추가 비용은 없습니다. 이는 서비스 내용에 영향을 주지 않으며 거래소를 추천하는 의미가 아닙니다.</p>

<h2>4. 이용자의 의무</h2>
<p>이용자는 다음 행위를 하지 않기로 동의합니다.</p>
<ul>
<li>관련 법령을 위반하여 서비스를 이용하는 행위</li>
<li>서비스나 그 기반 시스템을 방해·과부하시키거나 무단으로 접근하려는 행위</li>
<li>허락 없이 데이터나 기능을 긁어 가거나 복제·재판매·체계적으로 추출하는 행위, 서비스에 부당한 부담을 주는 자동화 수단을 쓰는 행위</li>
<li>서비스를 증권사·거래소 또는 투자 자문으로 오인하게 하는 행위</li>
</ul>

<h2>5. 지식재산권</h2>
<p>차트핑의 이름, 로고, 디자인, 문구, 소스 코드는 운영자 또는 각 권리자의 소유입니다. 차트 엔진은 TradingView Lightweight Charts™(Copyright (c) TradingView, Inc., Apache License 2.0)를 사용합니다. 시세 정보는 각 거래소·데이터 제공자에 귀속됩니다.</p>

<h2>6. 서비스의 변경과 제공</h2>
<p>서비스는 개인 운영자가 무료로 제공합니다. 운영자는 사전 고지 없이 서비스의 전부 또는 일부를 변경·중단·종료할 수 있으며, 항상 이용 가능하거나 오류가 없음을 보장하지 않습니다.</p>

<h2>7. 면책과 책임의 한계</h2>
<p>관련 법령이 허용하는 최대 범위에서, 운영자는 서비스 이용 또는 이용 불가로 인해 발생하는 직접·간접·부수적·특별·결과적 손해(서비스에 표시된 시세나 정보에 의존하여 발생한 손해를 포함)에 대해 책임을 지지 않습니다. 본 약관은 법령상 제한할 수 없는 책임까지 제한하지 않습니다.</p>

<h2>8. 약관의 변경</h2>
<p>운영자는 본 약관을 수시로 개정할 수 있습니다. 개정 약관은 새 시행일과 함께 이 페이지에 게시됩니다. 개정 후에도 서비스를 계속 이용하면 개정 약관에 동의하는 것으로 봅니다.</p>

<h2>9. 준거법과 관할</h2>
<p>본 약관은 대한민국 법률에 따릅니다. 서비스와 관련한 분쟁은 대한민국 법원의 관할에 따릅니다.</p>

<h2>10. 문의</h2>
<p>운영자: 이종혁 (Jonghyeok Lee)<br>이메일: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
"""

_LEGAL_PRIVACY_EN = """
<h1>Privacy Policy</h1>
<p class="meta">ChartPing · <a href="https://aichartping.com">aichartping.com</a> · Effective date: December 22, 2026<br>Operator: Jonghyeok Lee (이종혁) · Contact: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
<p class="lead">ChartPing is a free web chart and simulation service at https://aichartping.com operated by Jonghyeok Lee (the "Operator", "we", "us"). It works without sign-up or login: there are no user accounts, and we do not ask for your name, email address, phone number or birthday. This Privacy Policy explains what limited information is processed when you use the Service, for what purposes, and the choices you have.</p>

<h2>1. Information we do not collect</h2>
<ul>
<li><b>No membership or login.</b> We do not collect account information such as your name, email address, phone number or date of birth.</li>
<li><b>No payments.</b> The Service is free, and we do not collect payment or card details.</li>
<li>We do not sell, rent or trade personal information.</li>
</ul>

<h2>2. Information processed when you use the Service</h2>
<div class="card"><b>(a) Usage analytics — Google Analytics 4</b>We use Google Analytics 4 (measurement ID <code>G-NRB23GLYB8</code>), provided by Google LLC, to understand visits and how the site is used: page views, language, device and browser type, referring page, and approximate location (country/city level, derived by Google from the IP address). GA4 uses cookies and similar identifiers in your browser. We use the results only as aggregated statistics. You can block cookies in your browser or install Google's opt-out add-on (<a href="https://tools.google.com/dlpage/gaoptout" target="_blank" rel="noopener">tools.google.com/dlpage/gaoptout</a>). Google's privacy policy: <a href="https://policies.google.com/privacy" target="_blank" rel="noopener">policies.google.com/privacy</a>.<br>If the address includes <code>?qa=1</code> or <code>?no_track=1</code>, or you have excluded your browser with <code>?my=1</code> (saved only in your browser's localStorage as <code>cc2:notrack</code>), the Google Analytics script is not loaded at all and your visit is not counted.</div>
<div class="card"><b>(b) Anonymous visit counters</b>The page sends small events to our server (<code>/api/track</code>): visit, clicks on share and exchange links, game start/trade/finish, and home-screen app events. For visits the server computes a one-way salted hash from the IP address and the browser's user-agent string and stores it with the time (the raw IP address is not stored), so that the same browser is counted once as a unique visitor. The counters contain no names or contact details and are used only as aggregate numbers.</div>
<div class="card"><b>(c) AI chart analysis (optional)</b>If you use the AI analysis feature, the symbol, timeframe, chart indicator summary and any question you type are sent from our server to Google's Gemini API to generate the answer. Please do not enter sensitive personal information in the AI question box.</div>
<div class="card"><b>(d) Telegram alerts (optional, only if you turn them on)</b>If you link your Telegram chat to receive alerts (price line, kimchi premium, RSI, volume), we store your Telegram chat ID, the Telegram display name/username provided by Telegram, the alert conditions you set (symbol, exchange, price or indicator value, direction) and the random client identifier of the linked browser. This is used only to send the alerts you asked for to your own chat with the bot and to check whether the conditions were met. You can stop at any time by turning alerts off in the app or blocking the bot, and you can ask us to delete the data by email.</div>
<div class="card"><b>(e) Friend duels</b>If you create or join a friend duel, the room ID, the nickname you enter, simulated positions/results and timestamps are stored on the server so that the participants see the same game. Leaderboard entries store only the nickname you entered.</div>
<div class="card"><b>(f) Inquiries you send</b>If you send an inquiry (ads, partnership, bug report, other), the contact you enter (email or Telegram ID) and your message are sent to the Operator's Telegram and stored on the server to reply to you. The hashed visitor key and country header are kept with it for spam prevention. Inquiries are not published.</div>
<div class="card"><b>(g) Local storage in your browser</b>Your watchlist, drawings, indicator and layout settings, language and theme, alert client identifier, simulated trading and game records, and the tracking exclusion flag are stored only in your browser's localStorage. They stay on your device and are not sent to us except as needed for the features described in (b)–(f).</div>

<h2>3. Storage and backup</h2>
<p>Alerts, duel rooms, visit statistics and inquiry records are stored on the Service's server. So that alerts and duel rooms are not lost when the server restarts or is redeployed, that data is also copied to the Operator's private backup storage (a private GitHub Gist); inquiries are kept in a file on the server. All of it is under the Operator's control and is not published.</p>

<h2>4. Cookies</h2>
<ul>
<li>No login cookies are used, because there are no logins.</li>
<li>When tracking is enabled, Google Analytics 4 sets first-party cookies and identifiers as described in 2(a).</li>
<li>Sites you open through links on ChartPing (for example an exchange referral link) may set their own cookies under their own privacy policies.</li>
</ul>

<h2>5. Advertising and third-party partners (future)</h2>
<p>The Service does not currently show advertisements. If we later display ads (for example Google AdSense) or add other analytics or affiliate tools, third-party vendors, including Google, may use cookies to serve ads based on your prior visits to this or other websites. Where required by law, we will ask for your consent first, and we will update this Policy with a new effective date before such a change. You can manage Google ad personalisation at <a href="https://myadsettings.google.com/" target="_blank" rel="noopener">myadsettings.google.com</a>.</p>

<h2>6. Purposes and retention</h2>
<p>We use the information only to operate and improve the Service, count visits, deliver the alerts and game features you choose to use, and reply to inquiries. Visit counters are kept as aggregate numbers, and the oldest visitor hashes drop off automatically. Alerts and duel rooms are kept while the alert or room exists; ended duel rooms are removed about 7 days later and waiting rooms after 24 hours. You may ask for earlier deletion. Inquiry records are kept only as long as needed to handle the inquiry. Information you ask us to delete is deleted without undue delay.</p>

<h2>7. Your rights</h2>
<p>You can ask us what information relates to you, to correct it, or to delete it (for example your Telegram chat ID or an inquiry record) by emailing <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a>. Depending on your region (for example Korea's Personal Information Protection Act, Japan's APPI, the EU GDPR, California's CCPA), you may have additional rights to access, correct, delete, restrict processing or object. We will respond in accordance with applicable law. In Korea you may also contact the Personal Information Protection Commission at <a href="https://www.privacy.go.kr" target="_blank" rel="noopener">privacy.go.kr</a>.</p>

<h2>8. International transfers</h2>
<p>Google Analytics 4 and the Gemini API are operated by Google LLC, and Google may process data in countries outside Korea, including the United States. We do not transfer data to other third countries except as needed to run these services.</p>

<h2>9. Children</h2>
<p>The Service is not directed to children under 14 (or the age of digital consent in your jurisdiction). We do not knowingly collect personal information from children. If you believe a child provided information to us, for example through a Telegram chat, contact us and we will delete it.</p>

<h2>10. Changes to this Policy</h2>
<p>We may update this Policy from time to time. The updated version will be posted on this page with a new effective date.</p>

<h2>11. Contact</h2>
<p>Operator: Jonghyeok Lee (이종혁)<br>Email: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
"""

_LEGAL_PRIVACY_KO = """
<h1>개인정보처리방침</h1>
<p class="meta">차트핑 (ChartPing) · <a href="https://aichartping.com">aichartping.com</a> · 시행일: 2026년 12월 22일<br>운영자: 이종혁 (Jonghyeok Lee) · 문의: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
<p class="lead">차트핑은 개인 운영자 이종혁(이하 "운영자")이 https://aichartping.com 에서 무료로 제공하는 웹 차트·모의투자 서비스입니다. 회원가입이나 로그인이 없으며, 계정을 만들지 않고 이름·이메일·전화번호·생년월일을 요구하지 않습니다. 본 개인정보처리방침은 서비스 이용 과정에서 처리되는 제한된 정보가 무엇인지, 어떤 목적으로 쓰이는지, 이용자가 어떤 선택을 할 수 있는지 안내합니다.</p>

<h2>1. 수집하지 않는 정보</h2>
<ul>
<li><b>회원가입·로그인이 없습니다.</b> 이름, 이메일, 전화번호, 생년월일 같은 계정 정보를 수집하지 않습니다.</li>
<li><b>결제가 없습니다.</b> 서비스는 무료이며 결제·카드 정보를 수집하지 않습니다.</li>
<li>개인정보를 판매·임대·거래하지 않습니다.</li>
</ul>

<h2>2. 서비스 이용 시 처리되는 정보</h2>
<div class="card"><b>(가) 이용 통계 — Google Analytics 4</b>방문과 이용 현황(페이지 조회, 언어, 기기·브라우저 종류, 유입 페이지, IP 주소에서 구글이 추정한 대략적 지역(국가·도시 수준))을 알기 위해 Google LLC가 제공하는 Google Analytics 4(측정 ID <code>G-NRB23GLYB8</code>)를 사용합니다. GA4는 브라우저의 쿠키와 유사한 식별자를 이용하며, 저희는 그 결과를 집계된 통계로만 사용합니다. 브라우저에서 쿠키를 차단하거나 구글의 차단 부가기능(<a href="https://tools.google.com/dlpage/gaoptout" target="_blank" rel="noopener">tools.google.com/dlpage/gaoptout</a>)을 설치해 거부할 수 있습니다. 구글 개인정보처리방침: <a href="https://policies.google.com/privacy" target="_blank" rel="noopener">policies.google.com/privacy</a>.<br>주소에 <code>?qa=1</code> 또는 <code>?no_track=1</code> 이 있거나, <code>?my=1</code> 로 이 브라우저의 통계를 제외해 두면(내 브라우저의 localStorage <code>cc2:notrack</code> 에만 저장) Google Analytics 스크립트를 아예 불러오지 않고 방문도 집계하지 않습니다.</div>
<div class="card"><b>(나) 서버의 익명 방문 집계</b>화면은 작은 이벤트(방문, 공유·거래소 링크 클릭, 게임 시작·매매·종료, 홈 화면 앱 이벤트)를 서버(<code>/api/track</code>)로 보냅니다. 방문 시 서버는 IP 주소와 브라우저 사용자 에이전트 문자열로 만든 단방향 해시(솔트를 섞은 값)와 시각만 저장하며 원본 IP 주소는 저장하지 않습니다. 같은 브라우저를 한 명의 방문자로 한 번만 세기 위한 것이며, 집계 숫자로만 사용합니다.</div>
<div class="card"><b>(다) AI 차트 분석(선택)</b>AI 분석 기능을 쓰면 종목, 시간봉, 차트 지표 요약과 직접 입력한 질문이 답변 생성을 위해 저희 서버에서 구글 Gemini API로 전송됩니다. AI 질문 칸에 민감한 개인정보를 적지 마세요.</div>
<div class="card"><b>(라) 텔레그램 알림(선택 — 직접 켤 때만)</b>텔레그램으로 알림(가격선, 김프, RSI, 거래대금)을 받도록 연동하면 텔레그램 대화 ID(chat ID), 텔레그램이 알려 주는 표시 이름·사용자 아이디, 설정한 알림 조건(종목·거래소·가격 또는 지표 값·방향), 연동한 브라우저의 무작위 식별자를 저장합니다. 요청하신 알림을 봇과의 1:1 대화로 보내고 조건 충족 여부를 확인하는 데에만 사용합니다. 앱에서 알림을 끄거나 봇을 차단하면 언제든 멈출 수 있고, 이메일로 저장 정보의 삭제를 요청할 수 있습니다.</div>
<div class="card"><b>(마) 친구 대결</b>친구 대결 방을 만들거나 참여하면 방 ID, 입력한 닉네임, 모의 포지션·결과, 시각이 참가자들이 같은 게임을 보도록 서버에 저장됩니다. 순위표에는 입력한 닉네임만 남습니다.</div>
<div class="card"><b>(바) 보내신 문의</b>문의(광고·제휴·버그·기타)를 보내면 입력한 연락처(이메일 또는 텔레그램 아이디)와 내용이 운영자 텔레그램으로 전달되고 답변을 위해 서버에 저장됩니다. 스팸 방지를 위해 방문자 해시와 국가 헤더가 함께 남습니다. 문의 내용은 공개되지 않습니다.</div>
<div class="card"><b>(사) 브라우저의 로컬 저장소</b>관심종목, 작도, 지표·화면 배치 설정, 언어와 테마, 알림 연동 식별자, 모의투자·게임 기록, 통계 제외 표시는 이용자 브라우저의 localStorage에만 저장됩니다. 위 (나)~(바) 기능에 필요한 경우를 제외하고 서버로 보내지 않습니다.</div>

<h2>3. 보관과 백업</h2>
<p>알림, 대결 방, 방문 통계, 문의 기록은 서비스 서버에 저장됩니다. 서버가 재시작되거나 다시 배포될 때 알림과 대결 방이 사라지지 않도록, 그 데이터는 운영자의 비공개 백업 저장소(비공개 GitHub Gist)에도 복사되며 문의는 서버의 파일로 보관됩니다. 모두 운영자만 접근할 수 있으며 공개되지 않습니다.</p>

<h2>4. 쿠키</h2>
<ul>
<li>로그인이 없으므로 로그인 쿠키를 쓰지 않습니다.</li>
<li>통계가 켜져 있을 때만 Google Analytics 4가 2(가)와 같이 자사 쿠키·식별자를 설정합니다.</li>
<li>차트핑의 링크로 여는 제3자 사이트(예: 거래소 초대 링크)는 그 사이트의 방침에 따라 자체 쿠키를 설정할 수 있습니다.</li>
</ul>

<h2>5. 광고·제휴 도구(향후)</h2>
<p>현재 서비스에는 광고가 없습니다. 앞으로 광고(예: Google AdSense)를 게재하거나 다른 분석·제휴 도구를 추가하게 되면, Google을 포함한 제3자 판매자가 이 사이트나 다른 사이트의 이전 방문 기록을 바탕으로 광고 쿠키를 사용할 수 있습니다. 법령상 필요한 경우에는 먼저 동의를 받고, 그 전에 새 시행일과 함께 본 방침을 개정해 알리겠습니다. 구글 광고 개인화 설정은 <a href="https://myadsettings.google.com/" target="_blank" rel="noopener">myadsettings.google.com</a> 에서 관리할 수 있습니다.</p>

<h2>6. 이용 목적과 보관 기간</h2>
<p>정보는 서비스 운영·개선, 방문 집계, 이용자가 요청한 알림·게임 기능 제공, 문의 답변에만 사용합니다. 방문 집계는 익명 숫자로 보관하며 오래된 방문자 해시부터 자동으로 버려집니다. 알림과 대결 방은 알림·방이 유지되는 동안 보관하고, 종료된 대결 방은 약 7일 뒤, 대기 중인 방은 24시간 뒤 정리됩니다. 그보다 먼저의 삭제를 요청할 수 있습니다. 문의 기록은 답변에 필요한 기간만 보관합니다. 삭제를 요청한 정보는 지체 없이 삭제합니다.</p>

<h2>7. 이용자의 권리</h2>
<p>본인과 관련된 정보의 확인, 정정, 삭제(예: 텔레그램 대화 ID, 문의 기록)를 <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a> 으로 요청할 수 있습니다. 거주 지역의 법률(예: 대한민국 개인정보 보호법, 일본 APPI, EU GDPR, 캘리포니아 CCPA)에 따라 열람·정정·삭제·처리 제한·반대 권리가 추가로 있을 수 있으며, 관계 법령에 따라 처리합니다. 국내에서는 개인정보보호위원회(<a href="https://www.privacy.go.kr" target="_blank" rel="noopener">privacy.go.kr</a>)에 불만을 제기할 수 있습니다.</p>

<h2>8. 국외 이전</h2>
<p>Google Analytics 4와 Gemini API는 Google LLC가 운영하며, 구글은 미국을 포함한 국외에서 데이터를 처리할 수 있습니다. 저희는 이 서비스 운영에 필요한 경우 외에는 다른 국가로 정보를 이전하지 않습니다.</p>

<h2>9. 아동</h2>
<p>서비스는 만 14세 미만 아동(또는 거주 지역의 디지털 동의 연령 미만)을 대상으로 하지 않으며, 아동의 개인정보를 알면서 수집하지 않습니다. 아동이 정보를 보냈다고 생각되면(예: 텔레그램 대화) 연락 주시면 삭제하겠습니다.</p>

<h2>10. 방침의 변경</h2>
<p>본 방침은 수시로 개정될 수 있으며, 개정본은 새 시행일과 함께 이 페이지에 게시됩니다.</p>

<h2>11. 문의</h2>
<p>운영자: 이종혁 (Jonghyeok Lee)<br>이메일: <a href="mailto:ljh5494@gmail.com">ljh5494@gmail.com</a></p>
"""


def _legal_lang():
    """법적 페이지 언어 — 기본 영문, ?lang=ko 면 한국어."""
    raw = (request.args.get("lang") or "").strip().lower()
    return "ko" if raw.startswith("ko") else "en"


def _legal_page_html(kind, lang):
    """이용약관(kind='terms') · 개인정보처리방침(kind='privacy') HTML."""
    ko = (lang == "ko")
    if kind == "terms":
        path = "/terms"
        body = _LEGAL_TERMS_KO if ko else _LEGAL_TERMS_EN
        page_title = "이용약관 (Terms of Use)" if ko else "Terms of Use"
        doc_title = "이용약관 (Terms of Use) · 차트핑 ChartPing" if ko else "Terms of Use · ChartPing"
        desc = ("차트핑(ChartPing) 이용약관 — 무료 차트·모의투자 도구이며 투자 자문·거래소 중개가 아닙니다. "
                "운영자: 이종혁 (Jonghyeok Lee).") if ko else (
                "ChartPing Terms of Use — a free charting and paper-trading tool, not investment advice "
                "or a broker. Operator: Jonghyeok Lee.")
        nav_terms = "이용약관" if ko else "Terms of Use"
        nav_privacy = "개인정보처리방침" if ko else "Privacy Policy"
    else:
        path = "/privacy"
        body = _LEGAL_PRIVACY_KO if ko else _LEGAL_PRIVACY_EN
        page_title = "개인정보처리방침 (Privacy Policy)" if ko else "Privacy Policy"
        doc_title = "개인정보처리방침 (Privacy Policy) · 차트핑 ChartPing" if ko else "Privacy Policy · ChartPing"
        desc = ("차트핑(ChartPing) 개인정보처리방침 — 회원가입·로그인 없음, GA4 익명 통계, 텔레그램 알림, "
                "브라우저 로컬 저장소. 운영자: 이종혁 (Jonghyeok Lee).") if ko else (
                "ChartPing Privacy Policy — no sign-up or login, anonymous Google Analytics 4 statistics, "
                "optional Telegram alerts, browser local storage. Operator: Jonghyeok Lee.")
        nav_terms = "이용약관" if ko else "Terms of Use"
        nav_privacy = "개인정보처리방침" if ko else "Privacy Policy"
    other_href = path if ko else (path + "?lang=ko")
    other_label = "English" if ko else "한국어"
    other_lang = "en" if ko else "ko"
    cur_lang = "ko" if ko else "en"
    on_terms = " class=\"on\"" if kind == "terms" else ""
    on_privacy = " class=\"on\"" if kind == "privacy" else ""
    qs_lang = "?lang=ko" if ko else ""
    terms_href = "/terms" + qs_lang
    privacy_href = "/privacy" + qs_lang
    footer_op = ("운영자: 이종혁 (Jonghyeok Lee)" if ko else "Operator: Jonghyeok Lee (이종혁)")
    foot_legal = (("<a href=\"/terms?lang=ko\">이용약관</a> · <a href=\"/privacy?lang=ko\">개인정보처리방침</a>") if ko
                  else ("<a href=\"/terms\">Terms of Use</a> · <a href=\"/privacy\">Privacy Policy</a>"))
    page = """<!doctype html>
<html lang="%s">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<meta name="description" content="%s">
<meta name="robots" content="index,follow">
<meta name="author" content="Jonghyeok Lee (이종혁)">
<link rel="canonical" href="https://aichartping.com%s">
<link rel="alternate" hreflang="en" href="https://aichartping.com%s">
<link rel="alternate" hreflang="ko" href="https://aichartping.com%s?lang=ko">
<link rel="alternate" hreflang="x-default" href="https://aichartping.com%s">
<link rel="icon" type="image/png" href="/favicon-32.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<style>%s</style>
</head>
<body>
<div class="wrap">
<header class="top">
  <a class="brand" href="/"><img src="/logo-cp.png" alt="" width="22" height="22"> Chart<b>Ping</b></a>
  <nav class="links" aria-label="Legal">
    <a%s href="%s">%s</a>
    <a%s href="%s">%s</a>
    <span class="sep">·</span>
    <a href="%s" hreflang="%s" lang="%s">%s</a>
    <span class="sep">·</span>
    <a href="/">ChartPing ↗</a>
  </nav>
</header>
<main>
%s
</main>
<footer>
  <span>© 2026 ChartPing · %s</span>
  <span>%s · <a href="mailto:%s">%s</a></span>
</footer>
</div>
</body>
</html>
""" % (
        cur_lang, doc_title, desc, path, path, path, path, _LEGAL_CSS,
        on_terms, terms_href, nav_terms,
        on_privacy, privacy_href, nav_privacy,
        other_href, other_lang, other_lang, other_label,
        body, footer_op, foot_legal, LEGAL_EMAIL, LEGAL_EMAIL)
    # Cloudflare 이메일 난독화(Email Address Obfuscation)가 문의 이메일을 [email protected] 로
    # 바꾸지 않도록 <!--email_off--> 로 감싼다(응답 헤더 no-transform 과 이중으로).
    anchor = '<a href="mailto:%s">%s</a>' % (LEGAL_EMAIL, LEGAL_EMAIL)
    page = page.replace(anchor, '<!--email_off-->' + anchor + '<!--/email_off-->')
    return page


@app.get("/terms")
def page_terms():
    """이용약관 — 영문 기본 · ?lang=ko 한국어."""
    res = Response(_legal_page_html("terms", _legal_lang()), mimetype="text/html")
    # no-transform: Cloudflare 가 이메일·링크를 바꾸지 않게 한다.
    res.headers["Cache-Control"] = "no-cache, no-transform"
    return res


@app.get("/privacy")
def page_privacy():
    """개인정보처리방침 — 영문 기본 · ?lang=ko 한국어."""
    res = Response(_legal_page_html("privacy", _legal_lang()), mimetype="text/html")
    res.headers["Cache-Control"] = "no-cache, no-transform"
    return res


# --------------------------------------------------------------------------- 타임머신 계산기 (/whatif)
# 2026-12-25 — 「만약 그때 샀다면?」 직통 페이지(사용자가 고른 2번 아이디어).
#   · 한국어 기본 · ?lang=en 영어. 쿼리에 lang 이 없으면 data-lang-auto="1" 로 내려보내고
#     화면 스크립트가 navigator.language(en*)로 한국어/영어를 고른다.
#   · 통계 제외(?qa=1·?no_track=1)면 응답에서 GA4 스크립트 블록(<!--GA4_START-->…<!--GA4_END-->)을
#     통째로 뺀다 — 방문 기록이 남지 않는다(localStorage 'cc2:notrack' === '1' 은 화면 스크립트가 막는다).
#   · 계산은 브라우저가 /api/candles(일봉)·/api/kimp(원·달러 환율)의 실제 값만 받아서 한다.
_WHATIF_I18N = {
    "ko": {
        "title": "만약 그때 샀다면? — 타임머신 계산기 · 차트핑",
        "desc": "그때 비트코인·엔비디아를 샀다면 지금 얼마? 실제 일봉 시세로 1초 만에 계산하고 공유 카드로 보내 보세요. 가입 없이 무료.",
    },
    "en": {
        "title": "What if I had bought then? — Time machine calculator · ChartPing",
        "desc": "What if you had bought Bitcoin or NVIDIA back then? See what it would be worth today from real daily prices and share a card. Free, no sign-up.",
    },
}
_WHATIF_GA4_RE = re.compile(r"<!--GA4_START-->.*?<!--GA4_END-->", re.S)
_WHATIF_QA_SCRIPT = "<script>window.CC_NOTRACK='qa';</script>"


def _whatif_render_lang():
    """(lang, 자동) — ?lang=en 이면 영어, ?lang=ko 면 한국어, 없으면 한국어로 내려보내고 화면이 브라우저 언어로 고른다."""
    raw = (request.args.get("lang") or "").strip().lower()
    if raw.startswith("en"):
        return "en", False
    if raw.startswith("ko"):
        return "ko", False
    return "ko", True


@app.get("/whatif")
@app.get("/whatif/")
def page_whatif():
    lang, auto = _whatif_render_lang()
    try:
        with open(os.path.join(BASE_DIR, "whatif.html"), encoding="utf-8") as fp:
            page = fp.read()
    except Exception:  # noqa: BLE001
        return Response("not found", status=404, mimetype="text/plain")
    msg = _WHATIF_I18N[lang]
    page = (page.replace("__LANG__", lang)
                .replace("__AUTO__", "1" if auto else "0")
                .replace("__TITLE__", html.escape(msg["title"], quote=True))
                .replace("__DESC__", html.escape(msg["desc"], quote=True)))
    qa = (str(request.args.get("qa") or "") == "1"
          or str(request.args.get("no_track") or "") == "1")
    if qa:
        page = _WHATIF_GA4_RE.sub(_WHATIF_QA_SCRIPT, page, count=1)
    res = Response(page, mimetype="text/html")
    res.headers["Cache-Control"] = "no-cache, no-transform"
    return res


# --------------------------------------------------------------------------- 영문 비교 랜딩 (/vs/tradingview)
# 2026-12-31 — 「Free TradingView alternative」로 들어오는 미국·영어권 SEO·AI 검색 유입용 정적 페이지.
#   · 영어 전용(html lang=en). 상대는 TradingView Basic(무료) 플랜 — 요금·제한은 tradingview.com/pricing 에서
#     2026-12-31 확인한 값만 쓰고(as of Dec 2026), ChartPing 이 부족한 점도 페이지에 그대로 적는다.
#   · 공개 페이지이므로 운영자 실명·거래소 레퍼럴 링크·문구는 넣지 않는다(실명은 /terms·/privacy 에만).
#   · 통계 제외(?qa=1·?no_track=1)면 응답에서 GA4 스크립트 블록(<!--GA4_START-->…<!--GA4_END-->)을 뺀다.
#   · 응답은 after_request 대역폭 다이어트가 brotli/gzip 압축 + ETag 304 로 처리하고,
#     여기서는 no-transform(Cloudflare 가 압축·ETag 를 그대로 통과)과 공개 캐시 헤더를 단다.
_VS_TRADINGVIEW_CC = "public, max-age=600, no-transform"


@app.get("/vs/tradingview")
@app.get("/vs/tradingview/")
def page_vs_tradingview():
    try:
        with open(os.path.join(BASE_DIR, "vs-tradingview.html"), encoding="utf-8") as fp:
            page = fp.read()
    except Exception:  # noqa: BLE001
        return Response("not found", status=404, mimetype="text/plain")
    qa = (str(request.args.get("qa") or "") == "1"
          or str(request.args.get("no_track") or "") == "1")
    if qa:
        page = _WHATIF_GA4_RE.sub(_WHATIF_QA_SCRIPT, page, count=1)
    res = Response(page, mimetype="text/html")
    res.headers["Cache-Control"] = _VS_TRADINGVIEW_CC
    return res


@app.get("/vendor/<path:filename>")
def page_vendor(filename):
    # vendor 폴더 안의 파일만. 차트 엔진은 배포 때마다 바뀌지 않으니 오래 캐시한다.
    return send_from_directory(VENDOR_DIR, filename, max_age=86400 * 7)


@app.get("/favicon.ico")
def page_favicon():
    # 2026-12-21 CP 모노그램 파비콘(16·32·48 멀티사이즈). 예전에는 빈 204 로 비워 두었다.
    return send_from_directory(BASE_DIR, "favicon.ico", max_age=86400 * 7)


@app.get("/healthz")
def healthz():
    # Render·Railway 헬스체크용. 외부 시세를 부르지 않고 즉시 응답한다.
    if request.args.get("diag") == "1":
        # 대역폭 다이어트 진단(?diag=1 일 때만, 숫자만)
        with _ENC_LOCK:
            sizes = sorted(len(v) for v in _ENC_CACHE.values())
        return jsonify(ok=True, brotli=bool(_brotli), encCache=sizes)
    return jsonify(ok=True)


@app.post("/api/track")
def api_track():
    """화면이 부르는 아주 작은 카운터 — 방문·OKX 클릭·공유 클릭."""
    body = request.get_json(silent=True) or {}
    # 통계 제외(?qa=1·?no_track=1, 본문 notrack)가 붙으면 세지 않는다.
    # 화면은 제외 상태에서 아예 보내지 않지만, 직접 부르는 경우까지 막는 이중 확인이다.
    if (str(request.args.get("qa") or "") == "1"
            or str(request.args.get("no_track") or "") == "1"
            or body.get("notrack") is True):
        resp = jsonify(ok=True, skipped=True)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    event = str(body.get("event") or "").strip().lower()
    if event not in ("visit", "okx_click", "binance_click", "share_click", "share_image") + GAME_EVENTS + A2HS_EVENTS:
        return jsonify(ok=False, error="bad_event"), 400
    mode = ""
    entry = ""
    loc = ""
    outcome = ""
    via = ""
    if event in GAME_EVENTS:
        # 🎮 게임 이벤트는 모드(ai/surv/duel/mil)가 반드시 있어야 하고, 모르는 값이면 거부한다.
        mode = str(body.get("game_mode") or body.get("mode") or "").strip().lower()
        if mode not in GAME_MODES:
            return jsonify(ok=False, error="bad_mode"), 400
        entry = str(body.get("entry") or "").strip().lower()
        if entry not in GAME_ENTRIES:
            entry = ""
        if event != "game_open":
            entry = ""             # 진입 경로는 시트를 연 이벤트에만 붙인다
    elif event in A2HS_EVENTS:
        # 📱 홈 화면 앱 추가·PWA 실행 — 모르는 loc 는 버리고(열림은 셈), 결과(outcome)는 반드시 있어야 한다.
        if event == "a2hs_open":
            loc = str(body.get("loc") or "").strip().lower()
            if loc not in A2HS_LOCS:
                loc = ""
        elif event == "a2hs_install":
            outcome = str(body.get("outcome") or "").strip().lower()
            if outcome not in A2HS_OUTCOMES:
                return jsonify(ok=False, error="bad_outcome"), 400
            via = str(body.get("via") or "").strip().lower()
            if via not in A2HS_VIAS:
                via = "prompt"
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    ref = str(body.get("ref") or "").strip()[:32]
    _stats_add(event, ip, request.headers.get("User-Agent", ""), ref, mode, entry, loc, outcome, via)
    resp = jsonify(ok=True)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/stats")
def api_stats():
    """지금까지의 숫자만 돌려준다(개인정보 없음)."""
    d = _stats_load()
    resp = jsonify(
        pv=int(d.get("pv") or 0),
        uv=len(d.get("uv") or {}),
        okx_clicks=int(d.get("okx_clicks") or 0),
        binance_clicks=int(d.get("binance_clicks") or 0),
        share_clicks=int(d.get("share_clicks") or 0),
        share_images=int(d.get("share_images") or 0),
        sources={str(k): int(v or 0) for k, v in (d.get("sources") or {}).items() if _REF_RE.match(str(k))},
        game=_game_stats(d),
        a2hs=_a2hs_stats(d),
        started_at=d.get("started_at") or PROCESS_STARTED,
        note="started_at(KST)부터 센 숫자입니다. Render 무료 서버가 잠들거나 다시 배포되면 0부터 다시 셉니다. 방문자는 IP·브라우저 정보를 익명 해시로만 구분하고, 밖으로 나가는 값은 숫자뿐입니다. 게임(game) 숫자도 같은 기간 같은 방식(익명 해시로 중복 제거)의 집계라 재배포·슬립 때 0부터 다시 셉니다. 홈 화면 앱 추가·실행(a2hs) 숫자도 같습니다.",
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------------------- 방문자 국가 · 레퍼럴
# 초대(레퍼럴) 링크를 어느 방문자에게 보낼지 정하는 데만 쓴다.
# IP 원문은 저장하지 않고, 조회용 키는 통계와 같은 해시를 쓴다(누가 어느 IP인지 남기지 않는다).
_IP_COUNTRY = {}               # ip hash -> (country | None, 확인한 시각)
_IP_COUNTRY_LOCK = threading.Lock()
IP_COUNTRY_URL = "https://api.country.is/%s"        # {"ip":..,"country":"US"} — 키 없이 쓸 수 있다
IP_COUNTRY_URL2 = "https://ipapi.co/%s/country/"      # "US" — 위가 막힐 때 대신


def _is_public_ip(ip):
    """사설·루프백·예약 IP 는 조회해도 의미가 없다."""
    try:
        a = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    return not (a.is_private or a.is_loopback or a.is_reserved or a.is_link_local
                or a.is_multicast or a.is_unspecified)


def _ip_country(ip):
    """IP 의 국가(ISO2 대문자). 확인하지 못하면 None. 6시간 캐시, 조회는 1초 안에 끝낸다."""
    ip = (ip or "").strip()
    if not _is_public_ip(ip):
        return None
    key = _visitor_hash(ip, "")
    now = time.time()
    with _IP_COUNTRY_LOCK:
        hit = _IP_COUNTRY.get(key)
        if hit and now - hit[1] < (IP_COUNTRY_TTL if hit[0] else IP_COUNTRY_FAIL_TTL):
            return hit[0]
    country = None
    try:
        res = requests.get(IP_COUNTRY_URL % _url_quote(ip), timeout=IP_COUNTRY_TIMEOUT, headers=HEADERS)
        if res.status_code == 200:
            country = str((res.json() or {}).get("country") or "").strip().upper()[:2] or None
    except Exception:  # noqa: BLE001
        country = None
    if not country:
        try:
            res = requests.get(IP_COUNTRY_URL2 % _url_quote(ip), timeout=IP_COUNTRY_TIMEOUT, headers=HEADERS)
            if res.status_code == 200:
                country = res.text.strip().upper()[:2] or None
        except Exception:  # noqa: BLE001
            country = None
    if country and not re.fullmatch(r"[A-Z]{2}", country):
        country = None
    with _IP_COUNTRY_LOCK:
        if len(_IP_COUNTRY) > 5000:
            for k in list(_IP_COUNTRY)[:1000]:
                _IP_COUNTRY.pop(k, None)
        _IP_COUNTRY[key] = (country, now)
    return country


def _visitor_country():
    """방문자 국가. CDN 이 붙여 주는 헤더(CF-IPCountry)가 있으면 그걸 먼저 쓰고, 없으면 IP 로 조회한다.

    X-Forwarded-For 는 방문자가 스스로 넣은 값일 수도 있어 하나만 믿지 않는다 — 앞쪽 후보 중
    **하나라도 KR 이면 KR** 으로 본다(한국 방문자가 헤더를 바꿔 해외로 보이게 할 수 없게).
    조회는 전체 1.2초 안에 끝내고, 확인하지 못한 값은 버린다(기본값이 숨김이라 안전한 쪽이다).
    """
    cf = (request.headers.get("CF-IPCountry") or "").strip().upper()
    if re.fullmatch(r"[A-Z]{2}", cf) and cf not in ("XX", "T1"):
        return cf
    ips = []
    for part in (request.headers.get("X-Forwarded-For") or "").split(","):
        ip = part.strip()
        if ip and ip not in ips:
            ips.append(ip)
    ra = request.remote_addr or ""
    if ra and ra not in ips:
        ips.append(ra)
    found = []
    deadline = time.time() + 1.2
    for ip in ips[:3]:
        if time.time() > deadline:
            break
        c = _ip_country(ip)
        if c:
            found.append(c)
    if "KR" in found:
        return "KR"
    return found[0] if found else None


CLEAN_QUERY_VALUES = ("1", "true", "yes", "on")


def _is_clean_view():
    """거래소 초대(레퍼럴) 링크를 어떤 나라 IP·브라우저 언어에서도 절대 내보내지 않는 '클린' 진입.

    - 주소에 ?clean=1 이 붙은 경우(심사·소개용 링크)
    - /ja 경로(일본어 전용·레퍼럴 없는 차트 도구 페이지 — 네오앱(neoapp.jp) 재심사 안내 주소)
    요청 문맥이 없으면(단위 시험에서 ref_links 를 직접 부를 때) False.
    """
    if not has_request_context():
        return False
    try:
        if (request.args.get("clean") or "").strip().lower() in CLEAN_QUERY_VALUES:
            return True
        if (request.path or "").rstrip("/") == "/ja":
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _strip_referral_markup(html):
    """클린 진입의 index.html 에서 거래소 초대(레퍼럴) 링크·특전 안내 요소를 통째로 지운다.

    화면(JS)이 숨기는 데 그치지 않고 응답 HTML 단계에서 없애, HTML 원문·DOM 어디에도
    거래소 가입/특전 링크가 남지 않게 한다(2026-12-19 네오앱 재심사 대응).
    """
    for pat in (
        r'<a\b[^>]*\bid="(?:sokxLink|abRefOkx|abRefBinance|wRefOkx|wRefBinance|rRefOkx|rRefBinance)"[^>]*>.*?</a>',
        r'<div\b[^>]*\bid="(?:wSrc|rFoot)"[^>]*>.*?</div>',
        r'<p\b[^>]*\bclass="(?:ab-ref|ab-note)"[^>]*>.*?</p>',
    ):
        html = re.sub(pat, "", html, flags=re.S)
    return html


def ref_links(lang="ko", clean=False):
    """방문자에게 보내도 되는 거래소 초대 링크. 하나라도 못 미루면 None(기본값은 숨김).

    - 클린 진입(?clean=1 · /ja)이면 언어·국가와 무관하게 내려주지 않는다.
    - 화면 언어가 한국어(ko)거나 일본어(ja)면 내려주지 않는다.
    - 국가를 확인하지 못하면(타임아웃·오류·사설 IP) 내려주지 않는다.
    - 한국(KR)·일본(JP)이면 내려주지 않는다.
    """
    if clean or _is_clean_view():
        return None
    lg = str(lang or "").strip().lower()
    if lg.startswith("ko") or lg.startswith("ja"):
        return None
    if not lg:
        return None       # 언어를 모르면 내려주지 않는다(한국어 화면이 기본값)
    if not (OKX_REF_URL and BINANCE_REF_URL):
        return None
    country = _visitor_country()
    if not country or str(country).strip().upper() in ("KR", "JP"):
        return None
    return {"okx": OKX_REF_URL, "binance": BINANCE_REF_URL, "country": country}


# --------------------------------------------------------------------------- 라우트
@app.get("/api/load")
def load():
    """모두가 같은 값으로 시작하는 정적 데이터만 돌려준다(현재가는 넣지 않는다)."""
    try:
        markets = fetch_markets()
    except Exception as exc:  # noqa: BLE001
        return _fail("markets_unavailable", exc)
    try:
        ref = ref_links(request.args.get("lang") or "ko")
    except Exception:  # noqa: BLE001
        ref = None
    resp = jsonify(
        exchange="okx",
        exchange_name="OKX",
        quote="USDT",
        quotes=list(QUOTES),
        # 거래소 전환용 목록(화면 상단 배지·종목 서랍 필터). 마켓 목록은 /api/markets 로 따로 받는다.
        exchanges=exchange_meta(),
        markets=markets,
        # 처음에는 대표 인기주만 내려보낸다(전 종목은 /api/stock-catalog 로 따로, 화면이 다 뜬 뒤에).
        stocks=STOCK_POPULAR,
        stock_total=len(STOCKS),
        stock_groups={
            "us": STOCK_GROUP_COUNTS.get("us", 0),
            "kr": STOCK_GROUP_COUNTS.get("kr", 0),
            "jp": STOCK_GROUP_COUNTS.get("jp", 0),
            "tw": STOCK_GROUP_COUNTS.get("tw", 0) + STOCK_GROUP_COUNTS.get("hk", 0),
            "es": STOCK_GROUP_COUNTS.get("es", 0),
            "idx": STOCK_GROUP_COUNTS.get("idx", 0) + STOCK_GROUP_COUNTS.get("cmdty", 0) + STOCK_GROUP_COUNTS.get("fx", 0),
        },
        windows=list(TIMEFRAMES.keys()),
        default="BTCUSDT",
        default_stock="NVDA",
        # 해외(비-KR) 방문자에게만 내려가는 거래소 초대 링크. 없으면 null.
        refLinks=ref,
        # 서버에 제미나이 키가 설정돼 있는지(불리언만). 키 값은 내보내지 않는다.
        serverAi=bool(ENV_GEMINI_KEY),
    )
    # 대역폭 다이어트(2026-12-31): 다시 열 때 ETag 로 304(본문 0바이트)를 받도록 브라우저에 저장해 둔다.
    # "no-cache" 라서 쓰기 전에 늘 서버에 확인하고, 바뀐 게 있을 때만 새 본문을 받는다.
    resp.headers["Cache-Control"] = "private, no-cache"
    return resp


@app.get("/api/stock-catalog")
def stock_catalog():
    """한·미·일·대만 상장사 전 종목 목록 — 가벼운 3항 배열 [[심볼, 이름, 종류], ...].

    화면(종목 서랍)은 /api/load 로 인기주만 먼저 받아 그리고, 다 뜬 뒤에 이 경로를 한 번 더 불러
    전 종목을 뒤에 잇는다(초기 로딩이 목록 용량에 묶이지 않게). 브라우저가 gzip 을 받으면
    500KB 짜리 JSON 이 100KB 남짓으로 내려간다.
    """
    raw, gz, br = _catalog_bytes()
    enc = (request.headers.get("Accept-Encoding") or "").lower()
    etag = 'W/"%s"' % hashlib.sha1(raw).hexdigest()[:20]
    if etag in (request.headers.get("If-None-Match") or ""):
        # 하드 새로고침에도 본문 없이 304만 — 목록은 하루에 한 번 바뀐다.
        res = Response(b"", status=304)
        res.headers["ETag"] = etag
        res.headers["Cache-Control"] = "public, max-age=21600"
        return res
    pick = _accept_encoding_pick()
    if pick == "br" and br is not None:
        body, encoding = br, "br"          # brotli — gzip 보다 약 17% 작다(152 KB -> 126 KB)
    elif "gzip" in enc:
        body, encoding = gz, "gzip"
    else:
        body, encoding = raw, None
    res = Response(body)
    res.headers["Content-Type"] = "application/json; charset=utf-8"
    if encoding:
        res.headers["Content-Encoding"] = encoding
        res.headers["Vary"] = "Accept-Encoding"
    res.headers["ETag"] = etag
    # 목록은 하루에 한 번 tools/build_stock_catalog.py 로 갱신한다 — 브라우저는 6시간 캐시
    # (2026-12-31 대역폭 다이어트: 30분 -> 6시간. 152 KB 를 30분마다 다시 받던 것을 줄인다).
    res.headers["Cache-Control"] = "public, max-age=21600"
    return res


@app.get("/api/tickers")
def tickers():
    """현재가/등락률/24h 거래대금.

    - `markets=` : 여러 거래소 심볼을 쉼표로 섮어 보낼 수 있다(BTCUSDT,UPBIT:KRW-BTC).
      거래소별로 갈라 받아 한 응답으로 합친다.
    - `x=` : 그 거래소의 전 종목 시세(서랍·레이더용).
    - 리가 없으면 예전처럼 OKX 전 종목.
    """
    raw = (request.args.get("markets") or "").strip().upper()
    ex_arg = (request.args.get("x") or "").strip().lower()

    if raw:
        groups = {}
        for part in (p.strip() for p in raw.split(",")):
            if not part or not crypto_ok(part):
                continue
            groups.setdefault(ex_of(part), set()).add(part)
        if not groups:
            return jsonify(ts=int(time.time()), x="", q=[])
        quotes, failed = [], []
        for ex in EXCHANGE_IDS:
            wanted = groups.get(ex)
            if not wanted:
                continue
            try:
                payload = fetch_quotes_ex(ex)
            except Exception:  # noqa: BLE001
                failed.append(ex)
                continue
            have = {q["m"]: q for q in payload.get("q") or [] if q.get("m") in wanted}
            quotes.extend(have[m] for m in wanted if m in have)
            if ex == "coinbase":        # 전 종목 목록에 없는 상품은 개별 stats 로 보충한다
                missing = [m for m in wanted if m not in have][:6]
                if missing:
                    quotes.extend(_coinbase_stats_some(missing))
        if not quotes and failed:
            return _fail("quote_unavailable", ",".join(failed))
        return jsonify(ts=int(time.time()), x="mixed" if len(groups) > 1 else next(iter(groups)), q=quotes)

    ex = ex_arg if ex_arg in EXCHANGE_INFO else "okx"
    try:
        payload = fetch_quotes_ex(ex)
    except Exception as exc:  # noqa: BLE001
        return _fail("quote_unavailable", exc)
    quotes = payload["q"]
    # limit: 거래대금 상위 N종만. 서랍이 거래소 목록을 받을 때 응답을 묘게잡기 위해 쓴다.
    try:
        limit = int(request.args.get("limit") or 0)
    except ValueError:
        limit = 0
    if 0 < limit < 5000:
        order = sorted(range(len(quotes)), key=lambda i: -(_num(quotes[i].get("v"), 0.0) or 0.0))
        quotes = [quotes[i] for i in order[:limit]]
    return jsonify(ts=payload["ts"], x=payload.get("x", ex), q=quotes)


def _coinbase_stats_some(symbols, budget=3.0):
    """코인베이스 개별 상품 시세(stats) — 전 종목 목록에 없는 심볼만."""
    out = []
    started = time.time()
    for sym in symbols:
        if time.time() - started > budget:
            break
        try:
            row = _cb_stats(native_of(sym))
        except Exception:  # noqa: BLE001
            continue
        if row:
            out.append(row)
    return out


@app.get("/api/markets")
def markets_route():
    """거래소별 마켓 목록(종목 서랍의 거래소 필터가 필요할 때만 받아 간다)."""
    ex = (request.args.get("x") or "okx").strip().lower()
    if ex not in EXCHANGE_INFO:
        return _fail("bad_exchange", ex, 400)
    try:
        rows = fetch_markets_ex(ex)
    except Exception as exc:  # noqa: BLE001
        return _fail("markets_unavailable", exc)
    return jsonify(x=ex, name=EXCHANGE_INFO[ex]["name"], ccy=EXCHANGE_INFO[ex]["ccy"],
                   ts=int(time.time()), markets=rows)


@app.get("/api/coin")
def coin_route():
    """한 코인이 각 거래소에 있는 심볼 — 상단 거래소 전환 목록."""
    base = (request.args.get("base") or "").strip().upper()
    if not base:
        market = (request.args.get("market") or "").strip().upper()
        base = base_of(market)
    base = re.sub(r"[^A-Z0-9]", "", base)[:12]
    if not base:
        return _fail("bad_base", base, 400)
    try:
        items = coin_markets(base)
    except Exception as exc:  # noqa: BLE001
        return _fail("markets_unavailable", exc)
    return jsonify(base=base, ts=int(time.time()), items=items)


@app.get("/api/stock-tickers")
def stock_tickers():
    """주식·지수·금·환율 시세. markets=NVDA,005930.KS 로 좁힐 수 있다(1분 캐시)."""
    raw = (request.args.get("markets") or "").strip().upper()
    if raw:
        syms = [s for s in (part.strip() for part in raw.split(",")) if s and STOCK_RE.match(s)]
    else:
        syms = [row["m"] for row in STOCKS]
    if not syms:
        return jsonify(ts=int(time.time()), q=[])
    try:
        rows, took = fetch_stock_tickers(syms[:120], budget=STK_TICKERS_BUDGET)
    except Exception as exc:  # noqa: BLE001
        return _fail("quote_unavailable", exc)
    return jsonify(ts=int(time.time()), ms=int(took * 1000), q=rows)


@app.get("/api/search")
def search():
    """종목 검색 — 기본 목록 + 코인(OKX + 이미 받아 온 다른 거래소) + Yahoo Finance 검색."""
    raw = re.sub(r"\s+", " ", (request.args.get("q") or "")).strip()[:40]
    low = raw.lower()
    items, seen = [], set()

    def add(market, name, kind):
        m = (market or "").strip().upper()
        if not m or m in seen:
            return
        if kind == "crypto":
            if not crypto_ok(m):
                return
        elif not STOCK_RE.match(m):
            return
        seen.add(m)
        items.append({"m": m, "k": name or m, "kind": kind})

    if low:
        for row in STOCKS:
            hay = " ".join((row.get("k") or "", row.get("e") or "", row.get("j") or "",
                            row.get("z") or "", row.get("kw") or "", row.get("m") or "")).lower()
            if low in hay:
                add(row["m"], row["k"], row["kind"])
                if items and items[-1]["m"] == row["m"].upper():
                    items[-1]["e"] = row.get("e") or ""
                    items[-1]["j"] = row.get("j") or ""
                    items[-1]["z"] = row.get("z") or ""
        try:
            for row in fetch_markets():
                if len(items) >= 14:
                    break
                if low in row["k"].lower() or low in row["e"].lower():
                    add(row["m"], row["k"], "crypto")
        except Exception:  # noqa: BLE001
            pass
        # 다른 거래소는 이미 파일 캐시에 있는 목록만 뒤진다(검색 한 번에 6개 목록을 받아 오지 않게).
        for ex in EXCHANGE_IDS:
            if ex == "okx" or len(items) >= 18:
                continue
            cached = _cache_read_any("mk_" + ex)
            for row in cached or []:
                if len(items) >= 18:
                    break
                if low in str(row.get("k") or "").lower() or low in str(row.get("e") or "").lower():
                    add(row["m"], row.get("k"), "crypto")
    # 목록에 없는 종목(IONQ, SOXL, 000270 등)은 Yahoo 검색으로 채운다.
    if low and len(items) < 12 and re.search(r"[a-z0-9]", low):
        try:
            for row in _yf_search_quotes(raw, 8):
                if len(items) >= 16:
                    break
                add(row["m"], row["k"], row["kind"])
        except Exception:  # noqa: BLE001
            pass
    return jsonify(q=raw, items=items[:20], ts=int(time.time()))


@app.get("/api/candles")
def candles():
    market = (request.args.get("market") or "").strip().upper()
    tf = (request.args.get("tf") or "1h").strip()
    if tf not in TIMEFRAMES:
        tf = "1h"
    try:
        count = int(request.args.get("count") or 300)
    except ValueError:
        count = 300
    count = max(2, min(count, CANDLE_COUNT_MAX))
    to_raw = (request.args.get("to") or "").strip()
    to_ms = None
    if to_raw:
        if not re.fullmatch(r"\d{9,13}", to_raw):
            return _fail("bad_to", to_raw, 400)
        to_ms = int(to_raw)
        if to_ms < 10 ** 11:
            to_ms *= 1000

    if not is_crypto(market):
        if not STOCK_RE.match(market):
            return _fail("bad_market", market, 400)
        try:
            rows = fetch_stock_candles(market, tf, count, int(to_ms / 1000) if to_ms else None)
        except Exception as exc:  # noqa: BLE001
            # Yahoo 에 없는 심볼은 404 로 알려 화면이 '그런 종목이 없다'를 구분하게 한다.
            detail = str(exc)
            if "404" in detail or "not found" in detail.lower():
                return _fail("no_candles", market, 404)
            return _fail("candle_unavailable", exc)
        return jsonify(
            market=market, tf=tf, kind=kind_of(market),
            quote=_quote_ccy(market),
            candles=rows, more=bool(to_ms is None),
            server=int(time.time()),
        )

    if not crypto_ok(market):
        return _fail("bad_market", market, 400)
    ex = ex_of(market)
    canonical = symbol_of(ex, native_of(market))     # KRW-BTC 처럼 접두어 없이 와도 목록과 맞춰 본다
    try:
        known = market_index_ex(ex)
    except Exception:  # noqa: BLE001
        known = {}
    if known and market not in known and canonical not in known:
        return _fail("no_candles", market, 404)

    src = {}
    try:
        out = fetch_candles_ex(market, tf, count, int(to_ms / 1000) if to_ms else None, src)
    except Exception as exc:  # noqa: BLE001
        return _fail("candle_unavailable", exc)

    if not out:
        return _fail("no_candles", market, 404)

    stale_at = _STALE_CANDLES.get((ex, native_of(market), tf))
    if stale_at and time.time() - stale_at > 120:
        stale_at = None
    if src.get("fallback") and src.get("fallback") != "stale":
        stale_at = None          # 대체 거래소 봉은 '마지막 봉' 안내가 아니라 fallback 으로 알린다
    return jsonify(
        market=market,
        tf=tf,
        ex=ex,
        quote=quote_of(market),
        candles=out,
        more=bool(to_ms is None),
        staleAt=stale_at,
        fallback=src.get("fallback"),
        server=int(time.time()),
    )


# --------------------------------------------------------------------------- 김프
def _fx_naver():
    """네이버 금융·하나은행 고시환율(국내에서 보는 값)."""
    res = requests.get(FX_NAVER, timeout=3.5, headers=WEB_HEADERS)
    res.raise_for_status()
    info = (res.json() or {}).get("exchangeInfo") or {}
    rate = _num(str(info.get("calcPrice") or info.get("closePrice") or "").replace(",", ""))
    if not rate or not (500 < rate < 3000):
        raise RuntimeError("naver fx bad")
    stamp = int(time.time())
    raw = str(info.get("localTradedAt") or "")
    if raw:
        try:
            from datetime import datetime
            stamp = int(datetime.fromisoformat(raw).timestamp())
        except Exception:  # noqa: BLE001
            pass
    return rate, stamp


def _fx_yahoo():
    res = requests.get(FX_YAHOO, params={"interval": "1m", "range": "1d"},
                       timeout=3.0, headers=WEB_HEADERS)
    res.raise_for_status()
    meta = (((res.json().get("chart") or {}).get("result") or [{}])[0] or {}).get("meta") or {}
    rate = _num(meta.get("regularMarketPrice"))
    if not rate or not (500 < rate < 3000):
        raise RuntimeError("yahoo fx bad")
    return rate, int(_num(meta.get("regularMarketTime"), time.time()) or time.time())


def _fx_erapi():
    res = requests.get(FX_ERAPI, timeout=3.0, headers=WEB_HEADERS)
    res.raise_for_status()
    body = res.json()
    rate = _num((body.get("rates") or {}).get("KRW"))
    if not rate or not (500 < rate < 3000):
        raise RuntimeError("er-api fx bad")
    return rate, int(_num(body.get("time_last_update_unix"), time.time()) or time.time())


def fetch_usdkrw():
    """원·당러 환율. 5분 파일 캐시.

    네이버(하나은행 고시) → Yahoo(실시간) → open.er-api(일별) → 예전 값 순서로
    시도한다. 두나무 quotation-api-cdn 은 이 환경에서 DNS 해석이 안 된다.
    """
    cached = _cache_read("usdkrw", FX_TTL)
    if cached and _num(cached.get("r")):
        return cached
    started = time.time()
    for name, fn in (("naver", _fx_naver), ("yahoo", _fx_yahoo), ("er-api", _fx_erapi)):
        if time.time() - started > 5.0:
            break
        try:
            rate, stamp = fn()
        except Exception:  # noqa: BLE001
            continue
        payload = {"r": round(rate, 4), "src": name, "t": stamp, "ts": int(time.time())}
        _cache_write("usdkrw", payload)
        return payload
    old = _cache_read_any("usdkrw")
    if old and _num(old.get("r")):
        old["stale"] = True
        return old
    raise RuntimeError("fx unavailable")


def fetch_upbit():
    """업비트 KRW 전종목 시세. 8초 캐시(업비트 초당 요청 제한 보호)."""
    cached = _cache_read("upbit_krw", UPBIT_TTL)
    if cached and cached.get("u"):
        return cached
    res = requests.get(UPBIT_TICKER, params={"quote_currencies": "KRW"},
                       timeout=4.5, headers=WEB_HEADERS)
    res.raise_for_status()
    data = res.json()
    if not isinstance(data, list) or not data:
        raise RuntimeError("upbit empty")
    out = {}
    for item in data:
        market = str(item.get("market") or "")
        if not market.startswith("KRW-"):
            continue
        base = market[4:].upper()
        price = _num(item.get("trade_price"))
        if not base or not price:
            continue
        out[base] = {
            "p": price,
            "r": round(_num(item.get("signed_change_rate"), 0.0) or 0.0, 6),
            "v": round(_num(item.get("acc_trade_price_24h"), 0.0) or 0.0, 0),
        }
    if not out:
        raise RuntimeError("upbit empty")
    payload = {"ts": int(time.time()), "u": out}
    _cache_write("upbit_krw", payload)
    return payload


BN_BTC_TTL = 20            # 바이낸스 BTCUSDT 현재가 20초 파일 캐시(요약 카드용)


def _bn_btc_spot():
    """바이낸스 BTCUSDT 현재가(달러) 한 줄 — 작은 응답이라 가볍다. 실패하면 마지막 성공값(stale=True)."""
    cached = _cache_read("bn_btc_spot", BN_BTC_TTL)
    if cached and _num(cached.get("p")):
        return _num(cached.get("p")), False
    if time.time() >= _BN_BAN_UNTIL:
        for host in BINANCE_HOSTS:
            try:
                data = _ex_json(host + "/api/v3/ticker/price", {"symbol": "BTCUSDT"}, timeout=3.0)
                p = _num((data or {}).get("price"))
                if p:
                    _cache_write("bn_btc_spot", {"ts": int(time.time()), "p": p})
                    return p, False
            except Exception:  # noqa: BLE001
                continue
    # IP 차단 중이거나 모두 실패 — 김프는 OKX BTCUSDT 로 대신 계산한다(_btc_kimp).
    old = _cache_read_any("bn_btc_spot")
    if old and _num(old.get("p")):
        return _num(old.get("p")), True
    return None, False


def _btc_kimp(up, rate, okx_quotes=None):
    """BTC 김치프리미엄 — 업비트 KRW-BTC ÷ (바이낸스 BTCUSDT × USD/KRW) - 1(%).

    바이낸스가 막혔을 때만 OKX BTCUSDT 로 대신한다(그때는 src='okx').
    """
    u = _num(((up.get("u") or {}).get("BTC") or {}).get("p"))
    if not u or not rate or rate <= 0:
        return None
    b, stale = _bn_btc_spot()
    src = "binance"
    if not b:
        src = "okx"
        for q in okx_quotes or []:
            if q.get("m") == "BTCUSDT":
                b = _num(q.get("p"))
                break
    if not b or b <= 0:
        return None
    ref = b * rate
    if ref <= 0:
        return None
    return {
        "u": round(u, 2), "b": round(b, 4), "fx": round(rate, 2), "src": src,
        "stale": bool(stale), "kp": round((u / ref - 1) * 100, 3), "ts": int(time.time()),
    }


@app.get("/api/kimp")
def kimp():
    """업비트 KRW vs OKX USDT×환율 — 공통 상장 코인의 김치프리미엄.

    btc 필드에는 업비트 KRW-BTC vs 바이낸스 BTCUSDT×환율 기준의 김치프리미엄도 함께 담는다
    (카톡방 공유용 요약 카드가 쓴다 — OKX 시세가 막혀도 이 값은 내려간다).
    """
    try:
        fx = fetch_usdkrw()
    except Exception as exc:  # noqa: BLE001
        return _fail("fx_unavailable", exc)
    try:
        up = fetch_upbit()
    except Exception as exc:  # noqa: BLE001
        up = _cache_read_any("upbit_krw")
        if not up or not up.get("u"):
            return _fail("upbit_unavailable", exc)
    try:
        quotes = fetch_quotes()
    except Exception:  # noqa: BLE001
        quotes = _cache_read_any("okx_quotes") or {"q": []}

    rate = _num(fx.get("r")) or 0.0
    uprows = up.get("u") or {}
    btc = _btc_kimp(up, rate, quotes.get("q"))
    rows = []
    for q in quotes.get("q") or []:
        market = q["m"]
        if not market.endswith("USDT"):
            continue
        base = market[:-4]
        u = uprows.get(base)
        if not u or rate <= 0:
            continue
        okx_usd = _num(q.get("p"))
        if not okx_usd:
            continue
        ref = okx_usd * rate
        if ref <= 0:
            continue
        rows.append({
            "m": market,
            "e": base,
            "k": NAMES.get(base, base),
            "o": okx_usd,
            "r": q.get("r", 0),
            "u": u["p"],
            "ur": u["r"],
            "uv": u["v"],
            "kp": round((u["p"] / ref - 1) * 100, 3),
        })
    rows.sort(key=lambda r: -r["kp"])
    # 심볼은 같아도 거래소마다 다른 자산을 가리키거나 가격이 굳은 경우가 있다(±50%대 김프).
    # 지우지는 않고 표시만 해서 레이더 목록에서 걸러 쓴다.
    KIMP_OUTLIER = 20.0
    outliers = sum(1 for r in rows if abs(r["kp"]) > KIMP_OUTLIER)
    return jsonify(
        usdkrw=rate,
        fx_src=fx.get("src"),
        fx_ts=fx.get("t"),
        fx_stale=bool(fx.get("stale")),
        upbit_ts=up.get("ts"),
        ts=int(time.time()),
        n=len(rows),
        outliers=outliers,
        rows=rows,
        btc=btc,
    )


# --------------------------------------------------------------------------- 레이더
SCREEN_TF = {"15m": ("15m", 900), "1h": ("1H", 3600), "4h": ("4H", 14400)}
_PACE_LOCK = threading.Lock()
_PACE = [0.0]
_PACE_GAP = 0.08
_BG_PACE_LOCK = threading.Lock()
_BG_PACE = [0.0]
_BG_PACE_GAP = 0.03
_BG_BULK_DOWN_UNTIL = 0.0
_BG_BULK_FAILS = 0


def _rsi(closes, period=14):
    """Wilder RSI. 봉이 모자라면 None."""
    if len(closes) < period + 1:
        return None
    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gain += d
        else:
            loss -= d
    avg_g, avg_l = gain / period, loss / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + (d if d > 0 else 0.0)) / period
        avg_l = (avg_l * (period - 1) + (-d if d < 0 else 0.0)) / period
    if avg_l <= 0:
        return 100.0 if avg_g > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_g / avg_l)


def _pace_slot():
    """OKX 캔들 제한은 IP 당 2초에 40요청이다. 40종을 한꺼번에 던지면 429 가 오므로
    요청 사이를 벌려 초당 약 16건으로 내려 보낸다(40종이면 2.5초 남짓)."""
    with _PACE_LOCK:
        now = time.time()
        slot = max(now, _PACE[0])
        _PACE[0] = slot + _PACE_GAP
    if slot > now:
        time.sleep(min(0.5, slot - now))


def _bg_pace_slot():
    """비트겟 대체 호출 간격(초당 ~30건). OKX 레이트리밋과 따로 센다."""
    with _BG_PACE_LOCK:
        now = time.time()
        slot = max(now, _BG_PACE[0])
        _BG_PACE[0] = slot + _BG_PACE_GAP
    if slot > now:
        time.sleep(min(0.3, slot - now))


def _bg_bulk_ok():
    return time.time() >= _BG_BULK_DOWN_UNTIL


def _note_bg_bulk_fail():
    global _BG_BULK_FAILS, _BG_BULK_DOWN_UNTIL
    _BG_BULK_FAILS += 1
    if _BG_BULK_FAILS >= BG_BULK_FAIL_LIMIT:
        _BG_BULK_DOWN_UNTIL = time.time() + BG_BULK_DOWN


def _scan_row(market, items, tfsec, now):
    """캔들 원본(OKX·비트겟 공통 [시각ms, 시, 고, 저, 종, 거래량, ...])로 RSI(14)·거래량 배수."""
    if not items:
        return None
    rows = _rows_from(items)
    rows.sort(key=lambda r: r[0])
    # 지금 만들어지는 중인 봉은 빼고 확정봉만 본다(RSI·거래량이 흔들리지 않게).
    if rows and rows[-1][0] + tfsec > now:
        rows = rows[:-1]
    if len(rows) < 25:
        return None
    closes = [r[4] for r in rows]
    vols = [r[5] for r in rows]
    rsi = _rsi(closes)
    if rsi is None:
        return None
    base = sum(vols[-21:-1]) / 20.0
    volx = (vols[-1] / base) if base > 0 else None
    return {
        "m": market,
        "e": market[:-4],
        "rsi": round(rsi, 1),
        "volx": round(volx, 2) if volx is not None else None,
        "c": closes[-1],
    }


def _scan_bitget(market, tf, tfsec, now, deadline):
    """OKX 캔들이 429·지연일 때 비트겟 현물 캔들로 같은 RSI·거래량을 잰다."""
    global _BG_BULK_FAILS
    if not _bg_bulk_ok():
        return None
    left = deadline - time.time()
    if left < 0.4:
        return None
    sym = market if market.endswith("USDT") else market + "USDT"
    gran = BG_TF.get(tf) or "15min"
    _bg_pace_slot()
    left = deadline - time.time()
    if left < 0.3:
        return None
    try:
        res = _BULK_SESSION.get(BITGET_HOST + "/api/v2/spot/market/candles",
                                params={"symbol": sym, "granularity": gran, "limit": "60"},
                                timeout=min(BG_BULK_TIMEOUT, left), headers=HEADERS)
        if res.status_code == 429:
            _note_bg_bulk_fail()
            _BULK_DIAG["bg_429"] += 1
            return None
        res.raise_for_status()
        body = res.json()
    except Exception as exc:  # noqa: BLE001
        _BULK_DIAG["bg_err"] += 1
        _BULK_DIAG["last_bg"] = type(exc).__name__ + ":" + str(exc)[:50]
        return None
    _BG_BULK_FAILS = 0
    _BULK_DIAG["bg_ok"] += 1
    return _scan_row(market, body.get("data") or [], tfsec, now)


def _scan_market(market, bar, tfsec, now, deadline, tf=None):
    """한 종목 캔들로 RSI(14)·거래량 배수를 계산한다. OKX 우선, 막히면 비트겟 폴백."""
    inst_id = _inst_id(market)
    if not inst_id:
        return None
    items = None
    left = deadline - time.time()
    if left >= 0.5 and _okx_bulk_ready():
        try:
            _pace_slot()
            items = _okx_bulk_get("/api/v5/market/candles",
                                  {"instId": inst_id, "bar": bar, "limit": "60"},
                                  deadline, timeout=min(OKX_BULK_TIMEOUT, left))
        except Exception:  # noqa: BLE001
            items = None
    if items:
        return _scan_row(market, items, tfsec, now)
    return _scan_bitget(market, tf or "15m", tfsec, now, deadline)


def _bounded_call(fn, timeout):
    """무거운 외부 호출이 예산을 다 쓰지 않게 정해진 시간만 기다린다(늦으면 None)."""
    ex = ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    try:
        return fut.result(timeout=max(0.1, timeout))
    except Exception:  # noqa: BLE001
        return None
    finally:
        fut.cancel()
        ex.shutdown(wait=False)


def _screener_quotes(deadline):
    """거래대금 상위 후보를 고를 시세 목록. OKX 가 느려도 예산을 통째로 쓰지 않는다."""
    fresh = _cache_read("okx_quotes", 3)
    if fresh and fresh.get("q"):
        return fresh.get("q") or []
    old = _cache_read_any("okx_quotes")
    oldq = (old or {}).get("q") or []
    # 거래대금 상위 40종 후보는 시세가 몇십 초 낡아도 거의 같다. 있으면 그걸 먼저 쓰고
    # 새 시세는 짧게만 기다린다(예전엔 12초 넘은 캐시를 버리고 최대 3.2초를 쓰다가
    # 정작 캔들 40종 스캔에는 예산이 3.4초만 남아 502 가 났다).
    if oldq and time.time() - int((old or {}).get("ts") or 0) <= SCREEN_QUOTES_MAX_AGE:
        return oldq
    if _okx_bulk_ready():
        # 캐시가 아예 없을 때는 뒤에서 도는 스캔이 넉넉히 기다린다(예산 16초).
        # 오래된 캐시가 있으면 그걸 쓰고 새 시세는 짧게만 기다린다.
        got = _bounded_call(fetch_quotes, max(0.6, min(4.0 if not oldq else 1.6, deadline - time.time() - 2.2)))
        if isinstance(got, dict) and got.get("q"):
            return got.get("q") or []
    if oldq:
        return oldq
    # OKX 시세가 아예 없으면 비트겟 현물 시세에서 후보를 고른다(오래 끌지 않게 시간 제한).
    wait_bg = max(0.6, min(4.0, deadline - time.time() - 1.2))
    bg = _bounded_call(lambda: fetch_quotes_ex("bitget"), wait_bg) or {}
    out = []
    for q in bg.get("q") or []:
        m = q.get("m") or ""
        if m.startswith("BITGET:"):
            q = dict(q)
            q["m"] = m.split(":", 1)[1]
        out.append(q)
    return out


def _run_screener(tf, budget=SCREEN_JOB_BUDGET, top=SCREEN_TOP):
    """OKX USDT 거래대금 상위 종목을 병렬 스캔한다. 예산 안에서 끝난 만큼만 돌려준다."""
    started = time.time()
    t0 = time.time()
    bar, tfsec = SCREEN_TF[tf]
    deadline = started + budget
    quotes = _screener_quotes(deadline)
    quotes_ms = int((time.time() - t0) * 1000)
    diag0 = dict(_BULK_DIAG)

    cand = [q for q in quotes if q["m"].endswith("USDT") and q.get("v")]
    cand.sort(key=lambda q: -_num(q.get("v"), 0) )
    tops = cand[:max(4, min(top, SCREEN_TOP))]
    now = int(time.time())

    rows, done, futs = [], 0, []
    # 종목별 스캔 결과를 3분간 재사용한다(RSI·거래대금 배수는 15분봉에서 천천히 변한다).
    # 45초마다 40종을 다시 부르면 OKX·비트겟 레이트리밋(429)을 부를 위험이 커진다.
    scanned = 0
    for q in tops:
        cached_row = _cache_read("scan_%s_%s" % (tf, _cache_slug(q["m"])), SCAN_ROW_TTL)
        if cached_row and cached_row.get("m") == q["m"]:
            rows.append(dict(cached_row))
            done += 1
    todo = [q for q in tops if q["m"] not in {r["m"] for r in rows}]
    ex = ThreadPoolExecutor(max_workers=SCREEN_WORKERS)
    try:
        futs = [ex.submit(_scan_market, q["m"], bar, tfsec, now, deadline, tf) for q in todo]
        for fut in as_completed(futs, timeout=max(0.5, deadline - time.time())):
            done += 1
            scanned += 1
            try:
                row = fut.result()
            except Exception:  # noqa: BLE001
                row = None
            if row:
                rows.append(row)
                _cache_write("scan_%s_%s" % (tf, _cache_slug(row["m"])), dict(row))
    except FuturesTimeout:
        pass
    finally:
        for fut in futs:
            fut.cancel()
        ex.shutdown(wait=False)

    by_market = {q["m"]: q for q in tops}
    for row in rows:
        q = by_market.get(row["m"]) or {}
        row["p"] = q.get("p")
        row["r"] = q.get("r", 0)
        row["v"] = q.get("v", 0)
        row["k"] = NAMES.get(row["e"], row["e"])
    rows.sort(key=lambda r: r["rsi"])

    payload = {
        "tf": tf,
        "ts": now,
        "n": len(tops),
        "done": done,
        "partial": done < len(tops) or len(rows) < done,
        "rows": rows,
    }
    _LAST_SCAN_DIAG.clear()
    _LAST_SCAN_DIAG.update({
        "quotes": len(cand), "quotes_ms": quotes_ms,
        "cached_rows": len(tops) - len(todo), "scanned": scanned,
        "ms": int((time.time() - started) * 1000),
        "okx_ok": _BULK_DIAG["okx_ok"] - diag0["okx_ok"],
        "okx_429": _BULK_DIAG["okx_429"] - diag0["okx_429"],
        "okx_err": _BULK_DIAG["okx_err"] - diag0["okx_err"],
        "bg_ok": _BULK_DIAG["bg_ok"] - diag0["bg_ok"],
        "bg_429": _BULK_DIAG["bg_429"] - diag0["bg_429"],
        "bg_err": _BULK_DIAG["bg_err"] - diag0["bg_err"],
        "last_okx": _BULK_DIAG["last_okx"], "last_bg": _BULK_DIAG["last_bg"],
        "okx_host": _OKX_GOOD_HOST, "okx_cooling": int(max(0.0, _OKX_BULK_DOWN_UNTIL - time.time())),
        "bg_cooling": int(max(0.0, _BG_BULK_DOWN_UNTIL - time.time())),
        "okx_down": int(max(0.0, _OKX_DOWN_UNTIL - time.time())),
    })
    return payload


_LAST_SCAN_DIAG = {}
_SCREEN_JOBS = {}          # tf -> {"event": Event, "out": dict, "thread": Thread}
_SCREEN_JOBS_LOCK = threading.Lock()


def _screener_job(tf):
    """tf 스크리너 스캔을 뒤에서 한 번만 돌린다(단일 실행). 이미 돌고 있으면 그 작업을 돌려준다."""
    with _SCREEN_JOBS_LOCK:
        job = _SCREEN_JOBS.get(tf)
        if job and job["thread"].is_alive():
            return job
        ev = threading.Event()
        out = {}

        def run():
            try:
                payload = _run_screener(tf, budget=SCREEN_JOB_BUDGET, top=SCREEN_TOP)
            except Exception:  # noqa: BLE001
                payload = None
            out["payload"] = payload
            # 40종이 다 모였을 때만 새 스크린 결과로 캐시한다. 일부만 받은 결과는
            # 종목별 캐시(scan_<tf>_*)에 남아 다음 스캔이 이어서 채운다.
            if payload and payload.get("rows") and len(payload["rows"]) >= (payload.get("n") or 0):
                _cache_write("screener_" + tf, payload)
            ev.set()

        t = threading.Thread(target=run, name="screener-refresh-" + tf, daemon=True)
        job = {"event": ev, "out": out, "thread": t}
        _SCREEN_JOBS[tf] = job
        t.start()
        return job


@app.get("/api/screener")
def screener():
    """OKX USDT 거래대금 상위 40종을 병렬 스캔해 RSI·거래량 급증을 찾는다.

    2026-12-23 장애: OKX 대량 호출이 느린 순간(무료 Render 0.15 CPU) 예산 안에 한 종목도
    못 받으면 라우트가 HTTP 502(scan_unavailable)를 냈고, Cloudflare 가 5xx 본문을 지워
    평문 `error code: 502` 로 바꿔 화면이 '스캔하지 못했어요'가 됐다.
    이제 응답은 200 JSON 만 내보낸다: 마지막 성공 결과를 바로(stale) 주고, 새 스캔은
    뒤에서 한 번만 돌려 채운다(stale-while-revalidate).
    """
    tf = (request.args.get("tf") or "15m").strip()
    if tf not in SCREEN_TF:
        tf = "15m"
    want_diag = bool(request.args.get("diag"))
    cached = _cache_read("screener_" + tf, SCREEN_TTL)
    if cached and cached.get("rows"):
        return jsonify(**cached)
    # 마지막 성공 결과가 있으면 바로 돌려주고 새 스캔은 뒤에서 돌린다(응답 ~0.05초).
    old = _cache_read_any("screener_" + tf)
    if old and old.get("rows"):
        _screener_job(tf)
        stale = dict(old)
        stale["stale"] = True
        stale["refreshing"] = True
        if want_diag:
            stale["diag"] = dict(_LAST_SCAN_DIAG)
        return jsonify(**stale)
    # 한 번도 성공한 적이 없는 콜드 요청만 첫 스캔을 짧게 기다린다(진행 중인 작업이 있으면 함께 기다린다).
    job = _screener_job(tf)
    job["event"].wait(SCREEN_INLINE_WAIT)
    payload = job["out"].get("payload")
    if payload and payload.get("rows"):
        if want_diag:
            payload["diag"] = dict(_LAST_SCAN_DIAG)
        return jsonify(**payload)
    # 지금 돌려줄 결과가 없어도 502 를 내지 않는다. 빈 결과 + partial/warming 으로 200 을 주고
    # 화면이 잠시 뒤 다시 묻는다(뒤에서 도는 스캔이 끝나면 다음 요청에 결과가 채워진다).
    empty = {
        "tf": tf, "ts": int(time.time()), "n": SCREEN_TOP, "done": 0,
        "partial": True, "stale": False, "warming": True, "rows": [],
    }
    if want_diag:
        empty["diag"] = dict(_LAST_SCAN_DIAG)
    return jsonify(**empty)


# --------------------------------------------------------------------------- AI 브리프
BRIEF_TTL = 30          # 30초 파일 캐시(요청)
BRIEF_BARS = 200        # 분석에 쓰는 확정봉 수
NEWS_TTL = 300          # 뉴스 원문 5분 캐시
NEWS_LIMIT = 10
NEWS_TIMEOUT = 4.0
# 이 환경에서 빠르게 열리는 무료 공개 RSS 두 곳(직접 테스트: 각 0.05~0.5초, 200 OK).
# CryptoCompare 뉴스 API 는 API 키 요구(401), 코인데스크 ARC 는 429 로 제외했다.
NEWS_FEEDS = (
    ("블록미디어", "https://www.blockmedia.co.kr/feed"),
    ("코인텔레그래프", "https://cointelegraph.com/rss"),
)

# 종목별 뉴스 관련도 판정 키워드. 없으면 심볼 자체로 찾는다.
NEWS_KEYWORDS = {
    "BTC": ["bitcoin", "btc", "비트코인"],
    "ETH": ["ethereum", "ether", "eth", "이더리움", "이더"],
    "XRP": ["xrp", "ripple", "리플"],
    "SOL": ["solana", "솔라나"],
    "DOGE": ["dogecoin", "도지코인", "도지"],
    "ADA": ["cardano", "에이다"],
    "TRX": ["tron", "트론"],
    "BNB": ["bnb", "바이낸스코인", "binance coin"],
    "LINK": ["chainlink", "체인링크"],
    "AVAX": ["avalanche", "아발란체"],
    "SUI": ["sui", "수이"],
    "TON": ["toncoin", "톤코인"],
    "TRUMP": ["trump", "트럼프"],
    "PEPE": ["pepe", "페페"],
    "WLD": ["worldcoin", "월드코인"],
    "XLM": ["stellar", "스텔라"],
    "HBAR": ["hedera", "헤데라"],
    "LTC": ["litecoin", "라이트코인"],
    "BCH": ["bitcoin cash", "비트코인캐시"],
    "ETC": ["ethereum classic", "이더리움클래식"],
}


def _fmt_price(v, market=None):
    """가격 표시. 주식·지수는 시장별 소수 자릿수로(한국은 원 단위 정수)."""
    if v is None:
        return "—"
    kind = kind_of(market) if market else None
    if kind == "kr":
        return format(int(round(v)), ",d")
    if kind == "crypto":
        ccy = quote_of(market) if market else "USDT"
        if ccy == "KRW":                      # 업비트·빗썸은 원 단위 정수로 본다
            return format(int(round(v)), ",d")
        if ccy == "USD" and abs(v) >= 1000:    # 코인베이스 달러 표기
            return format(v, ",.2f")
    if kind == "jp":
        return format(v, ",.0f") if float(v).is_integer() else format(v, ",.1f")
    if kind in ("tw", "hk", "es"):
        return format(v, ",.2f")
    if kind in ("us", "cmdty"):
        return format(v, ",.2f")
    if kind == "idx":
        # 미국 10년물 국채금리(^TNX)는 % 단위, 국채선물(ZN=F)은 1/32 포인트라 셋째 자리까지.
        if market and str(market).strip().upper() == "^TNX":
            return format(v, ",.3f") + "%"
        if market and str(market).strip().upper() == "ZN=F":
            return format(v, ",.3f")
        return format(v, ",.2f")
    if kind == "fx":
        return format(v, ",.2f")
    a = abs(v)
    if a >= 1000:
        d = 2
    elif a >= 1:
        d = 4
    elif a >= 0.1:
        d = 5
    elif a >= 0.01:
        d = 6
    else:
        d = 8
    return format(v, ",.%df" % d)


def _fp(v, brief):
    """브리프 dict 의 종목 기준 가격 표기."""
    return _fmt_price(v, (brief or {}).get("market"))


def _ema_series(vals, n):
    if len(vals) < n:
        return [None] * len(vals)
    k = 2.0 / (n + 1.0)
    out = [None] * (n - 1)
    e = sum(vals[:n]) / float(n)
    out.append(e)
    for v in vals[n:]:
        e = v * k + e * (1.0 - k)
        out.append(e)
    return out


def _ema_last(vals, n):
    arr = _ema_series(vals, n)
    return arr[-1] if arr else None


def _stdev(vals, n):
    if len(vals) < n:
        return None
    w = vals[-n:]
    m = sum(w) / float(n)
    return (sum((v - m) ** 2 for v in w) / float(n)) ** 0.5


def _macd_calc(closes, fast=12, slow=26, sig=9):
    """MACD(12,26,9). 최근 4봉 안의 골든/데드크로스도 함께 알려준다."""
    if len(closes) < slow + sig + 2:
        return None
    f = _ema_series(closes, fast)
    s = _ema_series(closes, slow)
    line = [(f[i] - s[i]) if (f[i] is not None and s[i] is not None) else None for i in range(len(closes))]
    start = 0
    for i, v in enumerate(line):
        if v is not None:
            start = i
            break
    vals = line[start:]
    sg = _ema_series(vals, sig)
    hist = [(vals[i] - sg[i]) if sg[i] is not None else None for i in range(len(vals))]
    good = [h for h in hist if h is not None]
    if not good:
        return None
    cross, bars = None, 0
    for i in range(max(1, len(hist) - 4), len(hist)):
        if hist[i] is None or hist[i - 1] is None:
            continue
        if hist[i - 1] <= 0 < hist[i]:
            cross, bars = "gold", len(hist) - 1 - i
        elif hist[i - 1] >= 0 > hist[i]:
            cross, bars = "dead", len(hist) - 1 - i
    return {"line": vals[-1], "signal": sg[-1], "hist": hist[-1], "cross": cross, "bars": bars}


def _atr(rows, n=14):
    if len(rows) < n + 1:
        return None
    trs = []
    for i in range(1, len(rows)):
        hi, lo, pc = rows[i][2], rows[i][3], rows[i - 1][4]
        trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)))
    w = trs[-n:]
    return sum(w) / float(len(w))


def _pivot_clusters(rows, tol, k=2):
    """프랙탈 스윙 고점·저점을 모아 tol 안에서 하나의 가격대로 묶는다."""
    highs, lows = [], []
    for i in range(k, len(rows) - k):
        win = rows[i - k:i + k + 1]
        hi, lo = rows[i][2], rows[i][3]
        if hi >= max(r[2] for r in win):
            highs.append(hi)
        if lo <= min(r[3] for r in win):
            lows.append(lo)
    clusters = []
    for p in sorted(highs + lows):
        if clusters and abs(p - clusters[-1]["lo"]) <= tol:
            c = clusters[-1]
            c["sum"] += p
            c["n"] += 1
            c["lo"] = min(c["lo"], p)
            c["hi"] = max(c["hi"], p)
            c["p"] = c["sum"] / c["n"]
        else:
            clusters.append({"p": p, "sum": p, "n": 1, "lo": p, "hi": p})
    return clusters


def _recent_candles(market, tf, count):
    """확정봉만 추린 캔들(코인 — 거래소 공통)."""
    sec = TIMEFRAMES[tf][1]
    rows = fetch_candles_ex(market, tf, count)
    now = int(time.time())
    if rows and rows[-1][0] + sec > now:   # 만들어지는 중인 봉은 빼고 확정봉만 본다
        rows = rows[:-1]
    return rows


def _analysis_candles(market, tf, count):
    """브리프·채팅 분석용 확정봉. 코인은 OKX, 주식·지수는 Yahoo."""
    if is_crypto(market):
        return _recent_candles(market, tf, count)
    rows = fetch_stock_candles(market, tf, count)
    sec = TIMEFRAMES[tf][1]
    now = int(time.time())
    # 분봉·시간봉은 만들어지는 중인 봉을 뺀다. 일봉·주봉은 오늘 봉의 종가가 현재가라 남긴다.
    if sec < 86400 and rows and rows[-1][0] + sec > now:
        rows = rows[:-1]
    return rows


def _kimp_one(base, price, budget_end):
    """한 종목의 김프(업비트 KRW vs OKX USDT×환율). 실패하면 None."""
    try:
        if not base or not price or time.time() > budget_end:
            return None
        fx = fetch_usdkrw()
        rate = _num(fx.get("r")) or 0.0
        if rate <= 0:
            return None
        up = fetch_upbit()
        row = (up.get("u") or {}).get(base)
        if not row or not _num(row.get("p")):
            return None
        ref = price * rate
        if ref <= 0:
            return None
        return {
            "kp": round((row["p"] / ref - 1) * 100, 2),
            "upbit": row["p"],
            "fx": round(rate, 2),
            "stale": bool(fx.get("stale")),
        }
    except Exception:  # noqa: BLE001
        return None


def _build_brief(market, tf):
    started = time.time()
    # 만들어지는 봉을 빼고 확정봉 200개를 쓰려고 한 개 더 받는다.
    rows = _analysis_candles(market, tf, BRIEF_BARS + 1)
    if len(rows) < 30:
        raise RuntimeError("not enough candles")
    return _brief_from_rows(market, tf, rows, started=started)


def _brief_from_rows(market, tf, rows, started=None, kimp_until=None):
    """확정봉 rows 로 차트 브리프(판단·추세·모멘텀·지지저항·거래량·김프)를 만든다.

    _build_brief(외부 캔들 조회)와 클라이언트 스냅샷 브리프(_snapshot_brief)가 같은 계산을 쓴다.
    """
    started = time.time() if started is None else started
    closes = [r[4] for r in rows]
    vols = [r[5] for r in rows]
    last = closes[-1]
    base = base_of(market)
    crypto = is_crypto(market)

    e20 = _ema_last(closes, 20)
    e50 = _ema_last(closes, 50)
    e200 = _ema_last(closes, 200)
    rsi = _rsi(closes)
    macd = _macd_calc(closes)
    mid = sum(closes[-20:]) / 20.0 if len(closes) >= 20 else None
    dev = _stdev(closes, 20)
    bb_up = (mid + 2 * dev) if (mid and dev) else None
    bb_dn = (mid - 2 * dev) if (mid and dev) else None
    bb_pct = None
    if bb_up and bb_dn and bb_up > bb_dn:
        bb_pct = (last - bb_dn) / (bb_up - bb_dn) * 100.0

    vbase = sum(vols[-21:-1]) / 20.0 if len(vols) >= 21 else None
    volx = (vols[-1] / vbase) if (vbase and vbase > 0) else None
    up_bar = rows[-1][4] >= rows[-1][1]

    atr = _atr(rows, 14)
    tol = max(last * 0.0022, (atr or 0) * 0.45)
    clusters = _pivot_clusters(rows, tol)
    for c in clusters:
        c.pop("sum", None)
        c["d"] = round((c["p"] / last - 1) * 100, 2) if last else 0.0
    supports = sorted([c for c in clusters if c["p"] < last * 0.9995], key=lambda c: -c["p"])[:3]
    resists = sorted([c for c in clusters if c["p"] > last * 1.0005], key=lambda c: c["p"])[:3]
    if not supports:   # 스윙 저점이 없으면 최근 60봉 최저가로 대신한다
        lo = min(r[3] for r in rows[-60:])
        if lo < last:
            supports = [{"p": lo, "n": 1, "lo": lo, "hi": lo, "d": round((lo / last - 1) * 100, 2)}]
    if not resists:
        hi = max(r[2] for r in rows[-60:])
        if hi > last:
            resists = [{"p": hi, "n": 1, "lo": hi, "hi": hi, "d": round((hi / last - 1) * 100, 2)}]
    # 스윙 포인트가 한두 개뿐이면 최근 구간 최저·최고를 보태 2~3개 가격대를 채운다.
    if len(supports) < 2:
        for span in (40, 100, 200):
            lo = min(r[3] for r in rows[-span:])
            if lo < last * 0.9995 and all(abs(lo - c["p"]) > tol for c in supports):
                supports.append({"p": lo, "n": 1, "lo": lo, "hi": lo, "d": round((lo / last - 1) * 100, 2)})
            if len(supports) >= 2:
                break
        supports.sort(key=lambda c: -c["p"])
    if len(resists) < 2:
        for span in (40, 100, 200):
            hi = max(r[2] for r in rows[-span:])
            if hi > last * 1.0005 and all(abs(hi - c["p"]) > tol for c in resists):
                resists.append({"p": hi, "n": 1, "lo": hi, "hi": hi, "d": round((hi / last - 1) * 100, 2)})
            if len(resists) >= 2:
                break
        resists.sort(key=lambda c: c["p"])

    # ── 종합 점수
    score = 0.0
    bull, bear = [], []
    if e20 and e50:
        if e20 > e50:
            score += 1.0
            bull.append("EMA20>50")
        else:
            score -= 1.0
            bear.append("EMA20<50")
    if e50 and e200:
        if e50 > e200:
            score += 0.6
        else:
            score -= 0.6
    if e20:
        if last > e20:
            score += 0.8
            bull.append("현재가 EMA20 위")
        else:
            score -= 0.8
            bear.append("현재가 EMA20 아래")
    if macd:
        if (macd["hist"] or 0) > 0:
            score += 1.0
            bull.append("MACD 양전")
        else:
            score -= 1.0
            bear.append("MACD 음전")
    rsi_state = "중립"
    if rsi is not None:
        if rsi >= 70:
            score -= 0.6
            rsi_state = "과매수"
            bear.append("RSI 과매수")
        elif rsi <= 30:
            score += 0.6
            rsi_state = "과매도"
            bull.append("RSI 과매도(반등 여지)")
        elif rsi >= 52:
            score += 0.5
            rsi_state = "상승 우위"
        elif rsi <= 48:
            score -= 0.5
            rsi_state = "하락 우위"
        else:
            rsi_state = "중립"
    if bb_pct is not None:
        if bb_pct > 100:
            score -= 0.5
            bear.append("볼린저 상단 이탈")
        elif bb_pct < 0:
            score += 0.5
            bull.append("볼린저 하단 이탈")

    if score >= 2.2:
        label, tone = "강세", "bull"
        tail = "단기 흐름은 위쪽을 향하고 있어요. 지지·저항 가격대와 거래량 변화를 함께 보면 구조를 읽기 좋습니다."
    elif score <= -2.2:
        label, tone = "약세", "bear"
        tail = "단기 흐름은 아래쪽을 향하고 있어요. 반등이 나와도 저항 가격대에서 지지받는지가 관찰 포인트입니다."
    else:
        label, tone = "중립 · 관망", "neu"
        tail = "방향이 아직 정해지지 않았어요. 지지와 저항 사이에서 가격이 어느 구간에 있는지가 관찰 포인트입니다."
    summary = "상승 신호 %d개, 하락 신호 %d개. %s" % (len(bull), len(bear), tail)

    # ── 추세
    if e20 and e50 and e200:
        if e20 > e50 > e200:
            align = "정배열"
        elif e20 < e50 < e200:
            align = "역배열"
        else:
            align = "혼조"
    else:
        align = "계산 불가"
    trend_parts = ["EMA 20·50·200 " + align]
    if e20:
        trend_parts.append("현재가가 EMA20보다 %+.2f%%" % ((last / e20 - 1) * 100))
    if e200:
        trend_parts.append("EMA200보다 %+.2f%%" % ((last / e200 - 1) * 100))
    trend_text = ", ".join(trend_parts) + "."

    # ── 모멘텀
    mom = []
    if rsi is not None:
        mom.append("RSI(14) %.1f (%s)" % (rsi, rsi_state))
    if macd:
        if macd["cross"] == "gold":
            mom.append("MACD %d봉 전 골든크로스" % macd["bars"] if macd["bars"] else "MACD 골든크로스")
        elif macd["cross"] == "dead":
            mom.append("MACD %d봉 전 데드크로스" % macd["bars"] if macd["bars"] else "MACD 데드크로스")
        else:
            mom.append("MACD 시그널선 %s" % ("위" if (macd["hist"] or 0) > 0 else "아래"))
    if bb_pct is not None:
        if bb_pct > 100:
            mom.append("볼린저밴드 상단 돌파")
        elif bb_pct < 0:
            mom.append("볼린저밴드 하단 이탈")
        elif bb_pct >= 80:
            mom.append("볼린저 상단 %d%% 근접" % round(bb_pct))
        elif bb_pct <= 20:
            mom.append("볼린저 하단 %d%% 근접" % round(bb_pct))
        else:
            mom.append("볼린저밴드 %d%% 위치" % round(bb_pct))
    mom_text = " · ".join(mom) + "."

    # ── 거래량
    if volx is None:
        vol_text = "거래량을 계산할 봉이 모자라요."
    elif volx >= 2.0:
        vol_text = "최근 봉 거래량이 20봉 평균의 %.1f배로 크게 늘었어요(%s)." % (volx, "양봉" if up_bar else "음봉")
    elif volx >= 1.2:
        vol_text = "최근 봉 거래량이 20봉 평균의 %.1f배로 조금 늘었어요(%s)." % (volx, "양봉" if up_bar else "음봉")
    elif volx <= 0.6:
        vol_text = "최근 봉 거래량이 20봉 평균의 %.1f배로 한산해요." % volx
    else:
        vol_text = "최근 봉 거래량이 20봉 평균의 %.1f배로 평소와 비슷해요." % volx

    # ── 지지·저항
    lv = []
    if supports:
        lv.append("지지 " + " / ".join(_fmt_price(c["p"], market) for c in supports))
    if resists:
        lv.append("저항 " + " / ".join(_fmt_price(c["p"], market) for c in resists))
    level_text = ", ".join(lv) + "." if lv else "뚜렷한 스윙 가격대를 찾지 못했어요."
    if supports and resists:
        level_text += " 현재가는 지지 %s에서 %+.1f%%, 저항 %s까지 %+.1f%% 떨어져 있어요." % (
            _fmt_price(supports[0]["p"], market), supports[0]["d"], _fmt_price(resists[0]["p"], market), resists[0]["d"])

    # ── 김프(코인 단위, 실패해도 브리프는 나간다)
    kimp = None
    if crypto and ex_of(market) == "okx":
        until = kimp_until if kimp_until is not None else started + 4.5
        wait = max(0.2, until - time.time())
        kimp = _bounded_call(lambda: _kimp_one(base, last, time.time() + wait), wait)
    kimp_text = None
    if kimp:
        if abs(kimp["kp"]) < 0.05:
            kimp_text = "업비트와 OKX 가격이 사실상 같아요(김프 %+.2f%%)." % kimp["kp"]
        else:
            kimp_text = "업비트가 OKX×환율보다 %+.2f%% %s 거래되고 있어요." % (
                kimp["kp"], "비싸게" if kimp["kp"] > 0 else "싸게")

    return {
        "market": market,
        "base": base,
        "name": name_of(market),
        "kind": kind_of(market),
        "unit": unit_of(market),
        "tf": tf,
        "price": last,
        "at": int(time.time()),
        "bars": len(rows),
        "verdict": {"label": label, "tone": tone, "score": round(score, 1),
                    "bull": len(bull), "bear": len(bear), "text": summary},
        "trend": {"align": align, "ema20": e20, "ema50": e50, "ema200": e200,
                  "text": trend_text},
        "momentum": {"rsi": round(rsi, 1) if rsi is not None else None,
                     "rsiState": rsi_state,
                     "macd": (macd["cross"] or "") if macd else "",
                     "macdBars": macd["bars"] if macd else None,
                     "macdHist": round(macd["hist"], 8) if (macd and macd["hist"] is not None) else None,
                     "bbPct": round(bb_pct, 1) if bb_pct is not None else None,
                     "bbUpper": bb_up, "bbLower": bb_dn,
                     "text": mom_text},
        "levels": {"supports": supports, "resistances": resists, "text": level_text},
        "volume": {"x": round(volx, 2) if volx is not None else None, "text": vol_text},
        "kimp": kimp,
        "kimpText": kimp_text,
    }


def _brief_en(d):
    """한국어로 만든 브리프를 영어 문장으로 바꾼다(숫자는 그대로)."""
    if not isinstance(d, dict) or not d.get("verdict"):
        return d
    v = d.get("verdict") or {}
    tone = v.get("tone") or "neu"
    v["label"] = {"bull": "Bullish", "bear": "Bearish"}.get(tone, "Neutral · wait")
    v["text"] = "%s bullish vs %s bearish signals. %s" % (
        v.get("bull", 0), v.get("bear", 0),
        {"bull": "The short-term flow points up; the support and resistance zones and any change in volume are what to watch next.",
         "bear": "The short-term flow points down; whether a bounce holds at resistance is the level to watch.",
         "neu": "No clear direction yet — ranging between support and resistance is the base case."}.get(tone, ""))
    t = d.get("trend") or {}
    align = {"정배열": "bullish stack", "역배열": "bearish stack"}.get(t.get("align") or "", "mixed")
    bits = ["EMA 20/50/200 %s" % align]
    price = d.get("price") or 0
    if t.get("ema20"):
        bits.append("price %+.2f%% vs EMA20" % ((price / t["ema20"] - 1) * 100))
    if t.get("ema200"):
        bits.append("%+.2f%% vs EMA200" % ((price / t["ema200"] - 1) * 100))
    t["text"] = ", ".join(bits) + "."
    m = d.get("momentum") or {}
    mom = []
    if m.get("rsi") is not None:
        state = m.get("rsiState") or ""
        state_map = {"과매수": "overbought", "과매도": "oversold", "상승 우위": "bullish bias",
                     "하락 우위": "bearish bias", "중립": "neutral"}
        mom.append("RSI(14) %.1f (%s)" % (m["rsi"], state_map.get(state, "neutral")))
        m["rsiState"] = state_map.get(state, "neutral")
    if m.get("macd"):
        mom.append("MACD %s cross" % ("golden" if m["macd"] == "gold" else "dead"))
    if m.get("bbPct") is not None:
        mom.append("Bollinger %d%%" % round(m["bbPct"]))
    m["text"] = " · ".join(mom) + "." if mom else ""
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    market = d.get("market")
    parts = []
    if sup:
        parts.append("Support " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("Resistance " + " / ".join(_fmt_price(p, market) for p in res))
    lv["text"] = (", ".join(parts) + ".") if parts else "No clear swing levels found."
    vl = d.get("volume") or {}
    if vl.get("x") is not None:
        vl["text"] = "The last bar's volume is %.1f× the 20-bar average." % vl["x"]
    else:
        vl["text"] = "Not enough bars to measure volume."
    if d.get("kimpText"):
        kp = (d.get("kimp") or {}).get("kp")
        if kp is not None:
            d["kimpText"] = "Upbit trades %+.2f%% %s than OKX×FX." % (kp, "higher" if kp > 0 else "lower")
    base = d.get("base") or market
    d["name"] = base
    return d


def _brief_ja(d):
    """한국어로 만든 브리프를 일본어 문장으로 바꾼다(숫자는 그대로)."""
    if not isinstance(d, dict) or not d.get("verdict"):
        return d
    v = d.get("verdict") or {}
    tone = v.get("tone") or "neu"
    v["label"] = {"bull": "強気", "bear": "弱気"}.get(tone, "中立 · 様子見")
    v["text"] = "強気シグナル %s · 弱気シグナル %s。%s" % (
        v.get("bull", 0), v.get("bear", 0),
        {"bull": "短期的な流れは上向きです。サポート・レジスタンスの価格帯と出来高の変化を合わせて見るのがポイントです。",
         "bear": "短期的な流れは下向きで、反発してもレジスタンスを抜ける必要があります。",
         "neu": "方向感はまだ不明瞭で、サポートとレジスタンスの間での推移が基本シナリオです。"}.get(tone, ""))
    v["text"] = v["text"].replace("分割买入", "分割買い")
    t = d.get("trend") or {}
    align = {"정배열": "強気配列", "역배열": "弱気配列"}.get(t.get("align") or "", "混在")
    bits = ["EMA 20/50/200 は%s" % align]
    price = d.get("price") or 0
    if t.get("ema20"):
        bits.append("価格はEMA20比 %+.2f%%" % ((price / t["ema20"] - 1) * 100))
    if t.get("ema200"):
        bits.append("EMA200比 %+.2f%%" % ((price / t["ema200"] - 1) * 100))
    t["text"] = "、".join(bits) + "。"
    t["align"] = align
    m = d.get("momentum") or {}
    mom = []
    if m.get("rsi") is not None:
        state = m.get("rsiState") or ""
        state_map = {"과매수": "買われすぎ", "과매도": "売られすぎ", "상승 우위": "上昇優勢",
                     "하락 우위": "下落優勢", "중립": "中立"}
        mom.append("RSI(14) %.1f (%s)" % (m["rsi"], state_map.get(state, "中立")))
        m["rsiState"] = state_map.get(state, "中立")
    if m.get("macd"):
        mom.append("MACD %sクロス" % ("ゴールデン" if m["macd"] == "gold" else "デッド"))
    if m.get("bbPct") is not None:
        mom.append("ボリンジャー %d%%" % round(m["bbPct"]))
    m["text"] = " · ".join(mom) + "。" if mom else ""
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    market = d.get("market")
    parts = []
    if sup:
        parts.append("サポート " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("レジスタンス " + " / ".join(_fmt_price(p, market) for p in res))
    lv["text"] = ("、".join(parts) + "。") if parts else "明確なスイング水準が見つかりませんでした。"
    vl = d.get("volume") or {}
    if vl.get("x") is not None:
        vl["text"] = "直近の足の出来高は20本平均の %.1f倍です。" % vl["x"]
    else:
        vl["text"] = "出来高を測る本数が足りません。"
    if d.get("kimpText"):
        kp = (d.get("kimp") or {}).get("kp")
        if kp is not None:
            d["kimpText"] = "UpbitはOKX×為替より %+.2f%% %s取引されています。" % (kp, "高く" if kp > 0 else "安く")
    base = d.get("base") or market
    d["name"] = base
    return d


def _brief_tw(d):
    """한국어로 만든 브리프를 번체 문장으로 바꾼다(숫자는 그대로)."""
    if not isinstance(d, dict) or not d.get("verdict"):
        return d
    v = d.get("verdict") or {}
    tone = v.get("tone") or "neu"
    v["label"] = {"bull": "偏多", "bear": "偏空"}.get(tone, "中性 · 觀望")
    v["text"] = "看多訊號 %s · 看空訊號 %s。%s" % (
        v.get("bull", 0), v.get("bear", 0),
        {"bull": "短線走勢偏多，接下來可以觀察支撐與壓力價位帶，以及成交量是否配合。",
         "bear": "短線走勢偏空，就算反彈也得先突破壓力。",
         "neu": "方向還不明朗，最可能的走勢是在支撐與壓力之間來回。"}.get(tone, ""))
    t = d.get("trend") or {}
    align = {"정배열": "多頭排列", "역배열": "空頭排列"}.get(t.get("align") or "", "混雜")
    bits = ["EMA 20/50/200 呈 %s" % align]
    price = d.get("price") or 0
    if t.get("ema20"):
        bits.append("價格較 EMA20 %+.2f%%" % ((price / t["ema20"] - 1) * 100))
    if t.get("ema200"):
        bits.append("較 EMA200 %+.2f%%" % ((price / t["ema200"] - 1) * 100))
    t["text"] = "、".join(bits) + "。"
    t["align"] = align
    m = d.get("momentum") or {}
    mom = []
    if m.get("rsi") is not None:
        state = m.get("rsiState") or ""
        state_map = {"과매수": "超買", "과매도": "超賣", "상승 우위": "偏多",
                     "하락 우위": "偏空", "중립": "中性"}
        mom.append("RSI(14) %.1f（%s）" % (m["rsi"], state_map.get(state, "中性")))
        m["rsiState"] = state_map.get(state, "中性")
    if m.get("macd"):
        mom.append("MACD %s交叉" % ("黃金" if m["macd"] == "gold" else "死亡"))
    if m.get("bbPct") is not None:
        mom.append("布林通道 %d%%" % round(m["bbPct"]))
    m["text"] = " · ".join(mom) + "。" if mom else ""
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    market = d.get("market")
    parts = []
    if sup:
        parts.append("支撐 " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("壓力 " + " / ".join(_fmt_price(p, market) for p in res))
    lv["text"] = ("、".join(parts) + "。") if parts else "找不到明確的波段價位。"
    vl = d.get("volume") or {}
    if vl.get("x") is not None:
        vl["text"] = "最近一根K線的成交量是 20 根平均的 %.1f 倍。" % vl["x"]
    else:
        vl["text"] = "K線數量不足，無法計算成交量。"
    if d.get("kimpText"):
        kp = (d.get("kimp") or {}).get("kp")
        if kp is not None:
            d["kimpText"] = "Upbit 比 OKX × 匯率 %+.2f%% %s交易。" % (kp, "貴" if kp > 0 else "便宜")
    base = d.get("base") or market
    d["name"] = base
    return d


def _brief_es(d):
    """한국어로 만든 브리프를 스페인어 문장으로 바꾼다(숫자는 그대로)."""
    if not isinstance(d, dict) or not d.get("verdict"):
        return d
    v = d.get("verdict") or {}
    tone = v.get("tone") or "neu"
    v["label"] = {"bull": "Alcista", "bear": "Bajista"}.get(tone, "Neutral · espera")
    v["text"] = "%s señales alcistas frente a %s bajistas. %s" % (
        v.get("bull", 0), v.get("bear", 0),
        {"bull": "El flujo a corto plazo apunta hacia arriba; las zonas de soporte y resistencia y el cambio de volumen son lo siguiente a vigilar.",
         "bear": "El flujo a corto plazo apunta hacia abajo; el nivel a vigilar es si el rebote aguanta en la resistencia.",
         "neu": "Aún no hay una dirección clara: moverse entre el soporte y la resistencia es el escenario base."}.get(tone, ""))
    t = d.get("trend") or {}
    align = {"정배열": "alineación alcista", "역배열": "alineación bajista"}.get(t.get("align") or "", "mixta")
    bits = ["EMA 20/50/200 con %s" % align]
    price = d.get("price") or 0
    if t.get("ema20"):
        bits.append("precio %+.2f%% frente a EMA20" % ((price / t["ema20"] - 1) * 100))
    if t.get("ema200"):
        bits.append("%+.2f%% frente a EMA200" % ((price / t["ema200"] - 1) * 100))
    t["text"] = ", ".join(bits) + "."
    t["align"] = align
    m = d.get("momentum") or {}
    mom = []
    if m.get("rsi") is not None:
        state = m.get("rsiState") or ""
        state_map = {"과매수": "sobrecompra", "과매도": "sobreventa", "상승 우위": "sesgo alcista",
                     "하락 우위": "sesgo bajista", "중립": "neutral"}
        mom.append("RSI(14) %.1f (%s)" % (m["rsi"], state_map.get(state, "neutral")))
        m["rsiState"] = state_map.get(state, "neutral")
    if m.get("macd"):
        mom.append("cruce %s del MACD" % ("dorado" if m["macd"] == "gold" else "de la muerte"))
    if m.get("bbPct") is not None:
        mom.append("Bollinger %d%%" % round(m["bbPct"]))
    m["text"] = " · ".join(mom) + "." if mom else ""
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    market = d.get("market")
    parts = []
    if sup:
        parts.append("Soporte " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("Resistencia " + " / ".join(_fmt_price(p, market) for p in res))
    lv["text"] = (", ".join(parts) + ".") if parts else "No se encontraron niveles de swing claros."
    vl = d.get("volume") or {}
    if vl.get("x") is not None:
        vl["text"] = "El volumen de la última vela es %.1f× la media de 20 velas." % vl["x"]
    else:
        vl["text"] = "No hay velas suficientes para medir el volumen."
    if d.get("kimpText"):
        kp = (d.get("kimp") or {}).get("kp")
        if kp is not None:
            d["kimpText"] = "Upbit cotiza %+.2f%% %s que OKX × tipo de cambio." % (kp, "más caro" if kp > 0 else "más barato")
    base = d.get("base") or market
    d["name"] = base
    return d


@app.get("/api/ai-brief")
def ai_brief():
    """현재 차트(코인·주식·지수)의 200봉 기술적 요약. 30초 파일 캐시."""
    market = (request.args.get("market") or "").strip().upper()
    crypto = is_crypto(market)
    if crypto:
        if not crypto_ok(market):
            return _fail("bad_market", market, 400)
    elif not STOCK_RE.match(market):
        return _fail("bad_market", market, 400)
    tf = (request.args.get("tf") or "15m").strip()
    if tf not in TIMEFRAMES:
        tf = "15m"
    if crypto:
        try:
            known = market_index_ex(ex_of(market))
        except Exception:  # noqa: BLE001
            known = {}
        if known and market not in known:
            return _fail("no_candles", market, 404)
    lang = _lang_of(request.args.get("lang"))
    key = "ai_brief_%s_%s" % (market, tf)
    cached = _cache_read(key, BRIEF_TTL)
    if cached and cached.get("verdict"):
        payload = dict(cached)
        payload["cached"] = True
        if lang == "en":
            payload = _brief_en(dict(payload))
        elif lang == "ja":
            payload = _brief_ja(dict(payload))
        elif lang == "tw":
            payload = _brief_tw(dict(payload))
        elif lang == "es":
            payload = _brief_es(dict(payload))
        return jsonify(**payload)
    try:
        data = _build_brief(market, tf)
    except Exception as exc:  # noqa: BLE001
        old = _cache_read_any(key)
        if old and old.get("verdict"):
            payload = dict(old)
            payload["cached"] = True
            payload["stale"] = True
            return jsonify(**payload)
        return _fail("brief_unavailable", exc)
    _cache_write(key, data)
    payload = dict(data)
    payload["cached"] = False
    if lang == "en":
        payload = _brief_en(dict(payload))
    elif lang == "ja":
        payload = _brief_ja(dict(payload))
    elif lang == "tw":
        payload = _brief_tw(dict(payload))
    elif lang == "es":
        payload = _brief_es(dict(payload))
    return jsonify(**payload)


# --------------------------------------------------------------------------- 뉴스
def _strip_tags(s):
    txt = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _feed_stamp(raw):
    try:
        return int(parsedate_to_datetime(raw.strip()).timestamp())
    except Exception:  # noqa: BLE001
        return 0


def _feed_items(source, url):
    res = requests.get(url, headers=WEB_HEADERS, timeout=NEWS_TIMEOUT)
    res.raise_for_status()
    root = ET.fromstring(res.content)
    out = []
    for it in root.iter("item"):
        title = _strip_tags(it.findtext("title"))
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        out.append({
            "t": title[:140],
            "s": source,
            "u": link.split("?")[0],
            "at": _feed_stamp(it.findtext("pubDate") or ""),
        })
    return out


def fetch_news_all():
    """블록미디어(한국어) + 코인텔레그래프(영어) RSS 를 합쳐 최신순으로 캐시한다."""
    cached = _cache_read("news_all", NEWS_TTL)
    if cached and cached.get("i"):
        return cached
    items, futs = [], []
    ex = ThreadPoolExecutor(max_workers=2)
    try:
        futs = [ex.submit(_feed_items, name, url) for name, url in NEWS_FEEDS]
        for fut in as_completed(futs, timeout=NEWS_TIMEOUT + 1.5):
            try:
                items.extend(fut.result())
            except Exception:  # noqa: BLE001
                continue
    except FuturesTimeout:
        pass
    finally:
        for fut in futs:
            fut.cancel()
        ex.shutdown(wait=False)
    if not items:
        old = _cache_read_any("news_all")
        if old and old.get("i"):
            old["stale"] = True
            return old
        raise RuntimeError("news unavailable")
    seen, uniq = set(), []
    for it in sorted(items, key=lambda x: -x["at"]):
        key = it["t"].lower()[:50]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)
    payload = {"ts": int(time.time()), "i": uniq[:40]}
    _cache_write("news_all", payload)
    return payload


def _kw_hit(text, words):
    low = (text or "").lower()
    for w in words:
        if re.search(r"[가-힣]", w):
            if w in low:
                return True
        elif re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low):
            return True
    return False


def _stock_longname(market):
    """종목의 영문 정식명(Yahoo 검색). 한국 종목 뉴스를 영어 이름으로 찾을 때 쓴다. 하루 캐시."""
    key = "stkname_" + _cache_slug(market)
    cached = _cache_read(key, 86400)
    if cached and cached.get("n"):
        return cached["n"]
    try:
        body = _yf_get("/v1/finance/search", {
            "q": market.split(".")[0], "quotesCount": 4, "newsCount": 0, "listsCount": 0,
        })
        for it in body.get("quotes") or []:
            if str(it.get("symbol") or "").strip().upper() != market:
                continue
            name = it.get("longname") or it.get("shortname")
            if name:
                _cache_write(key, {"n": name})
                return name
    except Exception:  # noqa: BLE001
        pass
    return None


def _yf_news(query, limit=8):
    body = _yf_get("/v1/finance/search", {
        "q": query, "quotesCount": 0, "newsCount": max(4, min(limit, 10)), "listsCount": 0,
    })
    items = []
    for it in body.get("news") or []:
        title = str(it.get("title") or "").strip()
        link = str(it.get("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        items.append({
            "t": title[:140],
            "s": str(it.get("publisher") or "Yahoo")[:30],
            "u": link.split("?")[0],
            "at": int(_num(it.get("providerPublishTime"), 0) or 0),
            "rel": 1,
        })
    return items


NAVER_STOCK_NEWS = "https://m.stock.naver.com/api/news/stock/%s"


def _naver_stock_news(code, limit=8):
    """네이버금융 종목 뉴스(한국어). 한국 주식에서 가장 관련도가 높다."""
    res = requests.get(NAVER_STOCK_NEWS % code, params={"pageSize": max(4, min(limit * 2, 30)), "page": 1},
                       timeout=4.5, headers=WEB_HEADERS)
    res.raise_for_status()
    groups = res.json()
    items, seen = [], set()
    for grp in (groups if isinstance(groups, list) else []):
        for it in (grp.get("items") or []):
            title = _strip_tags(it.get("title") or it.get("titleFull") or "")
            link = str(it.get("mobileNewsUrl") or "").strip()
            if not title or not link.startswith("http") or title in seen:
                continue
            seen.add(title)
            at = 0
            raw = str(it.get("datetime") or "")
            if len(raw) >= 12 and raw.isdigit():
                try:
                    from datetime import datetime, timezone, timedelta
                    stamp = datetime(int(raw[0:4]), int(raw[4:6]), int(raw[6:8]),
                                     int(raw[8:10]), int(raw[10:12]),
                                     tzinfo=timezone(timedelta(hours=9)))
                    at = int(stamp.timestamp())
                except Exception:  # noqa: BLE001
                    at = 0
            items.append({
                "t": title[:140],
                "s": str(it.get("officeName") or "네이버금융")[:20],
                "u": link.split("?")[0],
                "at": at,
                "rel": 1,
            })
    return items[:limit]


def _fx_pair_query(market):
    """통화쌍 심볼을 Yahoo 뉴스 검색어로 바꾼다: USDJPY=X → USD/JPY.

    Yahoo 뉴스 검색은 'USDJPY=X' 같은 심볼로는 기사를 0건 주지만 슬래시 표기로는 준다.
    """
    m = (market or "").upper()
    if len(m) == 8 and m.endswith("=X") and m[:6].isalpha():
        return m[:3] + "/" + m[3:6]
    return ""


# 심볼 그대로는 Yahoo 뉴스가 0건인 지수에 대신 보여 줄 시장 검색어(rel=0 대체 시황).
# ^KS11(코스피)은 심볼 그대로 기사가 잡히지만 ^KQ11(코스닥)은 0건이라 한국 시장 기사로 대체한다.
STOCK_NEWS_MARKET_QUERY = {
    "^KQ11": "Korea",
}


def fetch_stock_news(market, limit=8):
    """주식·지수 관련 뉴스. 한국 주식은 네이버금융, 나머지는 Yahoo 검색 뉴스. 5분 파일 캐시.

    2027-01-01: 심볼만으로는 Yahoo 뉴스가 0건인 시장(대만·홍콩 주식, 통화쌍, 코스닥 지수)이 있었다.
      그대로 두면 /api/news 가 502 를 내고 Cloudflare 가 5xx 본문을 지워 화면엔 'HTTP 502' 만 떴다.
      이제 심볼 → 영어 정식명 → 통화쌍(USD/JPY) → 대표 시장 검색어 순서로 더 찾아보고,
      그래도 없으면 빈 목록을 돌려준다(502 없음).
    """
    market = (market or "").strip().upper()
    if not market:
        return []
    key = "stknews_" + _cache_slug(market)
    cached = _cache_read(key, STOCK_NEWS_TTL)
    if cached is not None and isinstance(cached.get("i"), list):
        return cached["i"][:limit]
    started = time.time()
    kr = market.endswith(".KS") or market.endswith(".KQ")
    items = []
    if kr:
        try:
            items = _naver_stock_news(market.split(".")[0], limit)
        except Exception:  # noqa: BLE001
            items = []

    def add(query, rel):
        """Yahoo 뉴스 검색 결과를 items 에 덧붙인다. rel=1 직접 검색(종목·통화쌍), 0 대체 시황."""
        if not query or len(items) >= limit or time.time() - started > 6.0:
            return
        try:
            more = _yf_news(query, limit - len(items))
        except Exception:  # noqa: BLE001
            more = []
        have = {it["t"] for it in items}
        for it in more:
            if it["t"] in have:
                continue
            it["rel"] = rel
            items.append(it)
            if len(items) >= limit:
                break

    if kr:
        # 한국 종목도 영어 정식명으로 찾으면 미국 매체 기사가 나온다. 그것도 모자라면 KOSPI 시황
        if len(items) < limit:
            add(_stock_longname(market), 1)
        add("KOSPI", 0)
    else:
        add(market, 1)                          # 심볼 그대로(미국 주식·코스피·금·원달러 등)
        if len(items) < limit:
            add(_stock_longname(market), 1)     # 대만 .TW · 홍콩 .HK · 일본 .T 는 정식명으로 잡힌다
        if len(items) < limit:
            add(_fx_pair_query(market), 1)      # USDJPY=X → USD/JPY
        if not items:
            add(STOCK_NEWS_MARKET_QUERY.get(market, ""), 0)   # ^KQ11 → Korea
    if not items:
        old = _cache_read_any(key)
        return (old.get("i") or [])[:limit] if old else []
    _cache_write(key, {"ts": int(time.time()), "i": items})
    return items[:limit]


@app.get("/api/news")
def news():
    """최신 뉴스. symbol 에 맞는 기사는 rel=1 로 표시하고 위로 올린다.

    코인은 블록미디어·코인텔레그래프 RSS, 주식·지수는 Yahoo 검색 뉴스를 준다.
    2027-01-01: 뉴스 없음/일시 장애를 502 로 내면 Cloudflare 가 5xx 본문을 지워 화면엔 'HTTP 502'
    만 보였다. 이제 오류가 아니라 200 JSON 으로 답한다(빈 목록이면 화면이 '관련 기사 없음' 안내).
    """
    raw = (request.args.get("market") or "").strip().upper()
    symbol = re.sub(r"[^A-Z0-9]", "", (request.args.get("symbol") or "BTC").upper())[:12] or "BTC"
    try:
        limit = int(request.args.get("limit") or NEWS_LIMIT)
    except ValueError:
        limit = NEWS_LIMIT
    limit = max(4, min(limit, 12))
    if raw and STOCK_RE.match(raw) and not is_crypto(raw):
        try:
            rows = fetch_stock_news(raw, limit)
        except Exception:  # noqa: BLE001
            rows = []
        return jsonify(symbol=raw, market=raw, ts=int(time.time()), stale=False, items=(rows or [])[:limit])
    try:
        payload = fetch_news_all()
    except Exception:  # noqa: BLE001
        # RSS 가 잠시 안 열려도 5xx 대신 200 + error — 화면의 '다시 시도' 안내가 그대로 보이게.
        return jsonify(symbol=symbol, ts=int(time.time()), stale=False, error="news_unavailable", items=[])
    words = NEWS_KEYWORDS.get(symbol) or [symbol.lower()]
    rows = []
    for it in payload["i"]:
        rows.append({
            "t": it["t"],
            "s": it["s"],
            "u": it["u"],
            "at": it["at"],
            "rel": 1 if _kw_hit(it["t"], words) else 0,
        })
    rows.sort(key=lambda r: (-r["rel"], -r["at"]))
    return jsonify(symbol=symbol, ts=int(time.time()), stale=bool(payload.get("stale")), items=rows[:limit])


# --------------------------------------------------------------------------- AI 채팅 (Gemini 연동)
# Render Gunicorn worker timeout 기본값(30초) 안에서 [컨텍스트 수집 → 제미나이 호출]을 끝낸다.
# 2026-12-24: 예산이 11초라 앞단 수집(5~7초)이 끝나면 제미나이에 3초 남짓만 남았고, 1순위 모델이
# UNAVAILABLE 을 반환하면 2순위 모델을 시도조차 못 하고 timeout 폴백으로 떨어졌다.
# 전체 예산을 24초로 늘리고 컨텍스트 수집은 6초에서 끊되 제미나이 몫 16초는 절대 건드리지 않는다.
CHAT_BUDGET = 24.0
CTX_BUDGET = 6.0         # 컨텍스트 수집은 이 안에서 끊고, 있는 데이터로 진행한다
GEMINI_RESERVE = 16.0    # 컨텍스트 수집이 아무리 늦어도 제미나이에 이만큼(초)은 남겨 둔다
GEMINI_TRY_TIMEOUT = 10.0  # 모델 한 번 호출에 최대로 기다리는 시간(초)
# 2026-12 적 v1beta 목록에서 2.5/2.0 Flash 는 404(no_model)로 제거됐다. 후보는 앞에서부터 시도한다.
# 2026-12-15 라이브 측정(같은 프롬프트): 3.5-flash-lite 1.4초 · 3.6-flash 6.3초 · 3.8-flash 7.4초 넘게 걸려
# 시간 안에 끝나지 않았다. 채팅은 기다리는 시간이 중요해 가장 빠른 lite 를 먼저 쓰고, 무거운 모델은 뒤로 둔다.
# 2026-12-24 라이브 재측정: 3.5-flash-lite 1.1초 정상(가끔 503 UNAVAILABLE) → 그때 다음 후보로 넘어간다.
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash",
                 "gemini-flash-latest", "gemini-2.5-flash")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
GEMINI_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_DISCOVER_TTL = 3600      # 자동 탐색한 모델 목록은 프로세스 메모리에 1시간 캐시
GEMINI_SKIP_PARTS = ("-tts", "-live", "-image", "-audio", "-native-audio", "-transcribe", "-thinking", "embedding")
_GEMINI_DISCOVERED = {"ts": 0.0, "models": ()}
HIST_MAX = 12
HIST_CHARS = 700
MSG_CHARS = 700

# 제미나이에 주는 역할 지시. apiKey 는 어떤 형태로도 여기저기 남기지 않는다.
GEMINI_SYSTEM = (
    "너는 시세 차트 앱 '시세 차트' 안에서 사용자와 대화하는 AI 어시스턴트다. "
    "코인(OKX)·미국 주식·한국 주식·지수·금·환율 차트를 모두 다룬다. "
    "아래 제공되는 실시간 데이터(현재가·지표·지지저항·김프·스크리너·뉴스)를 근거로 한국어로 답한다.\n"
    "- 3~8문장으로, 말풍선에 들어가도록 짧고 구체적으로. 숫자는 실제 값을 인용한다.\n"
    "- 데이터에 없는 값은 추측하지 말고 '데이터에 없어요'라고 말한다.\n"
    "- 매수·매도·롱·숏 같은 매매 방향이나 진입가·손절가·목표가 같은 매매 리딩 표현은 쓰지 않고, 지지·저항 가격대와 지표 상태, 가격 구조만 객관적으로 설명한다.\n"
    "- 답변은 중립적인 기술 분석 설명으로 쓴다: '주요 지지·저항 구간', '가격대', '관찰할 조건'처럼 차트에서 읽히는 내용을 서술한다.\n"
    "- '지금 사라/팔아라', '진입·손절 잡아줘' 같은 매매 지시나 목표 수익률 제시는 하지 않는다. 필요하면 '지지 이탈 시 다음 관찰 구간'처럼 조건과 구간으로 서술한다.\n"
    "- 심볼은 화면에 나온 그대로 쓴다(코인 BTCUSDT, 미국 NVDA, 한국 005930.KS, 일본 7203.T, 지수 ^IXIC·^N225, 금 GC=F, 환율 KRW=X·USDJPY=X). "
    "가격 단위는 데이터의 단위를 따라 쓴다(한국 주식·환율은 원, 일본 주식은 엔, 미국 주식·금은 달러, 지수는 pt). "
    "마크다운은 **굵게**와 줄바꿈만 쓴다.\n"
    "- 김프는 코인 전용 지표다. 주식·지수에 김프를 말하지 않는다.\n"
    "- 사용자가 차트에 선을 그려 달라고 하면 앱이 지지·저항 수평선만 그려 준다. 롱/숏 포지션 박스나 진입가·손절가·목표가는 그리지 않는다. "
    "답변에서는 앱이 그린 지지·저항 가격대를 짧게 짚어만 주고, 그 가격대가 매매 추천이 아니라 기술적 참고 구간임을 한 번 밝힌다.\n"
    "- 엘리어트 파동을 물으면 앱이 ZigZag 스윙으로 3대 절대 법칙(2파 이탈·3파 최단·1·4파 겹침)을 통과한 후보를 주 시나리오로, 그리고 방향·파동 유형·시작점이 다른 유효 후보를 대체 시나리오로 두 개 그려 준다. "
    "파동 번호는 두 후보 그대로 말하고, 매매 신호가 아니라 참고 시나리오이며 각자의 무효화 기준(0점)을 함께 봐야 한다고 한 문장으로 짚는다. "
    "🌊/🔄 시나리오 안내 문단과 무효화 가격은 앱이 답변 끝에 자동으로 붙이므로, 너는 같은 문단을 다시 쓰지 않는다.\n"
    "- 투자 판단은 직접 하라는 말은 필요할 때만 한 번, 짧게."
)

GEMINI_SYSTEM_EN = (
    "You are the AI assistant inside a chart app called 'Live Chart'. "
    "It covers crypto (OKX), US stocks, Korean stocks, indices, gold and FX. "
    "Answer in English, based only on the live data below (price, indicators, support/resistance, kimchi premium, screener, news).\n"
    "- 3 to 8 sentences, short and specific enough for a chat bubble. Quote the real numbers.\n"
    "- Never guess a value that is not in the data; say 'not in the data'.\n"
    "- No trade calls: never use buy/sell, long/short, entry, stop, target or profit-taking terms. Describe support/resistance zones, indicator states and chart structure objectively.\n"
    "- Write neutral technical analysis: describe what the chart shows — key support and resistance zones, price zones, conditions to watch.\n"
    "- No trade instructions or target returns. Never say 'buy now / sell now' or 'give me the entry and stop'; frame it as zones, e.g. 'the next zone to watch if support breaks'.\n"
    "- Use the symbols exactly as shown (crypto BTCUSDT, US NVDA, Korea 005930.KS, Japan 7203.T, index ^IXIC/^N225, gold GC=F, FX KRW=X/USDJPY=X) "
    "and the data's own units (KRW for Korean stocks and FX, JPY for Japanese stocks, USD for US stocks and gold, pt for indices).\n"
    "Markdown: only **bold** and line breaks.\n"
    "- Kimchi premium applies to coins only; never mention it for stocks or indices.\n"
    "- When the user asks to draw on the chart, the app draws support/resistance horizontal lines only. It never draws long/short position boxes or entry/stop/target levels. "
    "Point at those zones briefly and note once that they are technical reference zones, not trade recommendations.\n"
    "- For Elliott wave questions the app draws two candidates: a main scenario that clears all three absolute rules (wave 2 not breaking the origin, wave 3 not the shortest, waves 1 and 4 not overlapping), and an alternate scenario that differs in direction, wave type or starting swing. "
    "Use both wave numberings, and say once, in one sentence, that they are reference scenarios rather than signals and that each one’s invalidation level (its origin) is what voids it. "
    "The app appends the 🌊 main / 🔄 alternate paragraphs with those invalidation prices at the end of your answer, so do not repeat them.\n"
    "- Only occasionally, briefly remind that the decision is theirs."
)

GEMINI_NOTICES_EN = {
    "bad_key": "🔑 Gemini rejected this API key. Check or create one at Google AI Studio (aistudio.google.com/apikey) "
               "and paste it into 🔑 Gemini key. For now here is the built-in analysis.",
    "quota": "⏳ Gemini's free quota is used up (per-minute or daily). Try again in a moment — "
             "here is the built-in analysis for now.",
    "blocked": "🛡️ Gemini could not answer this one (safety filter). Try rephrasing — "
               "here is the built-in analysis for now.",
    "timeout": "📡 Gemini was slow, so this is the built-in analysis. Please ask again shortly.",
    "network": "📡 Could not reach Gemini, so this is the built-in analysis. Please try again shortly.",
    "bad_request": "⚠️ Gemini could not understand the request. Try a shorter question — "
                   "here is the built-in analysis.",
    "empty": "🛡️ Gemini returned an empty answer. Please try rephrasing.",
    "no_model": "📡 No Gemini model is available right now. Here is the built-in analysis.",
    "unavailable": "📡 Gemini is unavailable right now, so this is the built-in analysis. Please try again shortly.",
}

GEMINI_SYSTEM_JA = (
    "あなたはチャートアプリ「チャート」の中でユーザーと会話するAIアシスタントです。"
    "暗号資産（OKX）・米国株・韓国株・日本株・指数・金・為替のチャートをすべて扱います。"
    "下に渡されるリアルタイムデータ（現在価格・指標・サポート/レジスタンス・キムチプレミアム・スクリーナー・ニュース）だけを根拠に、日本語で答えます。\n"
    "- 3〜8文で、吹き出しに収まる短く具体的な文。数字は実値を引用する。\n"
    "- データにない値は推測せず「データにありません」と言う。\n"
    "- 買い・売り・ロング・ショートなどの売買方向や、エントリー価格・損切り価格・目標価格のような売買を誘導する表現は使わず、サポート・レジスタンスの価格帯、指標の状態、価格構造だけを客観的に説明する。\n"
    "- 回答は中立的なテクニカル分析の説明にする。「主なサポート・レジスタンス帯」「価格帯」「注視する条件」のようにチャートから読める内容を述べる。\n"
    "- 「今買え／売れ」「エントリーと損切りを出して」のような売買指示や目標リターンの提示はしない。必要なら「サポートを割ったら次に見る帯」のように条件と価格帯で述べる。\n"
    "- シンボルは画面の表記のまま使う（暗号資産 BTCUSDT、米国 NVDA、韓国 005930.KS、日本 7203.T、指数 ^IXIC・^N225、金 GC=F、為替 KRW=X・USDJPY=X）。"
    "価格の単位はデータの単位に従う（韓国株・為替はウォン、日本株は円、米国株・金はドル、指数はpt）。"
    "マークダウンは**太字**と改行だけを使う。\n"
    "- キムチプレミアムは暗号資産専用の指標。株・指数では触れない。\n"
    "- ユーザーがチャートに線を描いてほしいと言ったら、アプリはサポート/レジスタンスの水平線だけを描く。ロング・ショートのポジションボックスやエントリー・損切り・目標の価格は描かない。"
    "回答ではアプリが描いた価格帯に短く触れ、それが売買推奨ではなくテクニカルな参考帯であることを一度添える。\n"
    "- エリオット波動を聞かれたら、アプリがZigZagスイングから3つの絶対規則（第2波が起点を超えない・第3波が最短でない・第1波と第4波が重ならない）を満たす候補をメインシナリオとして、方向・波の型・起点の違う有効候補を代替シナリオとして2つ描く。"
    "波の番号は両方の候補のままに伝え、売買シグナルではなく参考シナリオであり、それぞれの無効化水準（起点）とあわせて見るものだと一文で添える。 "
    "🌊/🔄 のシナリオ案内と無効化価格はアプリが回答の末尾に自動で付けるので、同じ段落は繰り返さない。\n"
    "- 投資判断はご自身で、という注意は必要なときだけ一度、短く。"
)

GEMINI_SYSTEM_TW = (
    "你是在圖表網站「走勢圖」裡與使用者對話的 AI 助手。"
    "你處理加密貨幣（OKX）、美股、韓股、日股、台股、港股、指數、黃金與匯率的圖表。"
    "只以下方提供的即時資料（現價、指標、支撐／壓力、泡菜溢價、篩選器、新聞）為依據，用繁體中文（台灣、香港讀者都看得懂的自然寫法）回答。\n"
    "- 3～8 句，短而具體，放得進對話泡泡。數字要引用實際值。\n"
    "- 資料沒有的數字不要猜，直接說「資料裡沒有」。\n"
    "- 不要斷定買進或賣出，也不要用做多、做空、進場價、停損價、目標價這類買賣誘導用語；只客觀說明支撐／壓力價位帶、指標狀態與價格結構。\n"
    "- 回答寫成中立的技術分析：「主要支撐與壓力帶」「價位帶」「要留意的條件」這種從圖表讀得出來的内容。\n"
    "- 不要給「現在買／賣」「幫我出場與停損」這類交易指令或報酬目標。必要時用「跌破支撐後下一個觀察帶」這種條件加價格區間的說法。\n"
    "- 代碼沿用畫面顯示的樣子（加密貨幣 BTCUSDT、美股 NVDA、韓股 005930.KS、日股 7203.T、台股 2330.TW、港股 0700.HK、指數 ^IXIC・^TWII・^HSI、黃金 GC=F、匯率 KRW=X・TWD=X）。"
    "價格單位依資料（韓股與韓元匯率為韓元、日股為日圓、台股為新台幣、港股為港幣、美股與黃金為美元、指數為點）。"
    "只使用 **粗體** 與換行，不要用其他 Markdown。\n"
    "- 泡菜溢價（김프）是加密貨幣專用指標，股票與指數不要提。\n"
    "- 使用者說想在圖表上畫線時，應用程式只會畫出支撐／壓力水平線，不會畫做多／做空的部位方框或進場、停損、目標價。"
    "回答時簡短提到應用程式畫出的價位帶，並說明那是技術參考帶，不是買賣建議。\n"
    "- 問到艾略特波浪時，應用程式會從 ZigZag 擺盪中挑出符合三條絕對規則（第2波不越過起點、第3波不是最短、第1波與第4波不重疊）的候選作為主要情境，"
    "再畫一個方向、波形、起點不同的有效候選作為替代情境。"
    "照兩個候選的波號說明，並用一句話補充那是參考情境而非買賣訊號，要連同各自的失效水位（起點）一起看。"
    "🌊/🔄 的情境說明與失效價位由應用程式自動加在回答末尾，不要重複同一段。\n"
    "- 需要時才用一句話簡短提醒投資判斷請自行負責。"
)

GEMINI_NOTICES_JA = {
    "bad_key": "🔑 GeminiがこのAPIキーを拒否しました。Google AI Studio（aistudio.google.com/apikey）でキーを確認するか新しく作り、🔑 Geminiキーに入れてください。まずはアプリ内蔵の分析で答えます。",
    "quota": "⏳ Geminiの無料枠の上限に達しました（分あたり・日あたり）。少し時間をおいて再度お試しください。いまはアプリ内蔵の分析で答えます。",
    "blocked": "🛡️ Geminiがこの質問への回答を作れませんでした（セーフティフィルタ）。聞き方を少し変えてみてください。まずはアプリ内蔵の分析で答えます。",
    "timeout": "📡 Geminiの応答が遅いため、いまはアプリ内蔵の分析で答えました。少し時間をおいてもう一度聞いてください。",
    "network": "📡 Geminiのサーバーに接続できず、アプリ内蔵の分析で答えました。少し時間をおいて再度お試しください。",
    "bad_request": "⚠️ Geminiがリクエストを理解できませんでした。質問を少し短くしてみてください。いまはアプリ内蔵の分析で答えます。",
    "empty": "🛡️ Geminiが空の回答を返しました。聞き方を少し変えて、もう一度聞いてください。",
    "no_model": "📡 いま使えるGeminiモデルが見つかりませんでした。アプリ内蔵の分析で答えます。",
    "unavailable": "📡 Geminiをいま使えないため、アプリ内蔵の分析で答えました。少し時間をおいて再度お試しください。",
}

GEMINI_NOTICES_TW = {
    "bad_key": "🔑 Gemini 拒絕了這把 API 金鑰。請到 Google AI Studio（aistudio.google.com/apikey）確認或重新建立金鑰，再貼到 🔑 Gemini 金鑰。現在先用應用程式內建的分析回答。",
    "quota": "⏳ Gemini 免費額度已用完（每分鐘或每日上限）。請稍後再試，現在先用內建分析回答。",
    "blocked": "🛡️ Gemini 無法回答這個問題（安全過濾）。換個說法再問問看，現在先用內建分析回答。",
    "timeout": "📡 Gemini 回應太慢，這次先用內建分析回答。請稍後再問一次。",
    "network": "📡 連不上 Gemini，這次先用內建分析回答。請稍後再試。",
    "bad_request": "⚠️ Gemini 看不懂這個請求。問題可以再短一點，現在先用內建分析回答。",
    "empty": "🛡️ Gemini 回了空白答案。請換個說法再問一次。",
    "no_model": "📡 目前找不到可用的 Gemini 模型。先用內建分析回答。",
    "unavailable": "📡 Gemini 目前不可用，這次先用內建分析回答。請稍後再試。",
}

# 번체(대만·홍콩) 질문 의도 판별 키워드. 앞쪽일수록 우선한다.
INTENT_WORDS_TW = (
    ("news", ("新聞", "消息", "新聞稿", "快訊", "最新", "news")),
    ("kimp", ("泡菜溢價", "김프", "溢價", "upbit", "匯率", "kimchi")),
    ("levels", ("支撐", "壓力", "壓力位", "支撐位", "關卡", "停損", "目標", "support", "resist")),
    ("scan", ("急漲", "急跌", "超賣幣", "超買幣", "掃描", "推薦", "標的", "哪個幣",
              "挑", "會漲", "雷達")),
    ("indicator", ("rsi", "macd", "布林", "指標", "動能", "超買", "超賣", "趨勢",
                   "均線", "ema", "成交量")),
    ("entry", ("買進", "賣出", "進場", "出場", "位置", "抱", "停利", "攤平", "怎麼樣", "如何")),
    ("help", ("可以做什麼", "有什麼", "幫我", "用法", "功能", "是誰", "你好", "嗨")),
)

GEMINI_SYSTEM_ES = (
    "Eres el asistente de IA dentro de la app de gráficos 「ChartPing」. "
    "Trabajas con criptomonedas (OKX), acciones de EE. UU., Corea, Japón, Taiwán, España y Latinoamérica, índices, oro y divisas. "
    "Responde en español (neutro, válido para España y Latinoamérica) usando solo los datos en tiempo real de abajo "
    "(precio, indicadores, soportes y resistencias, premium kimchi, screener, noticias).\n"
    "- De 3 a 8 frases, breves y concretas para un globo de chat. Cita las cifras reales.\n"
    "- No adivines valores que no estén en los datos; di «no está en los datos».\n"
    "- No des órdenes de compra o venta ni uses largo/corto, entrada, stop, objetivo o toma de ganancias. "
    "Describe de forma objetiva las zonas de soporte y resistencia, el estado de los indicadores y la estructura del precio.\n"
    "- Escribe análisis técnico neutro: «zonas clave de soporte y resistencia», «zona de precio», «condiciones a vigilar».\n"
    "- Nada de instrucciones de trading ni rentabilidades objetivo. Si hace falta, plantéalo como condiciones y rangos: "
    "«la próxima zona a vigilar si pierde el soporte».\n"
    "- Usa los símbolos tal como aparecen en pantalla (cripto BTCUSDT, EE. UU. NVDA, Corea 005930.KS, Japón 7203.T, "
    "Taiwán 2330.TW, Hong Kong 0700.HK, España SAN.MC, México AMXB.MX, Brasil PETR4.SA, índices ^IXIC·^IBEX·^MXX·^BVSP, oro GC=F, divisas KRW=X·EURUSD=X). "
    "Las unidades siguen a los datos (wones para Corea y KRW, yenes para Japón, dólares taiwaneses, dólares de Hong Kong, euros para España, pesos mexicanos, reales brasileños, dólares para EE. UU. y oro, pt para índices). "
    "Usa solo **negrita** y saltos de línea; nada más de Markdown.\n"
    "- El premium kimchi es solo para cripto; no lo menciones en acciones ni índices.\n"
    "- Si el usuario pide dibujar en el gráfico, la app solo dibuja líneas horizontales de soporte y resistencia. "
    "No dibuja cajas de posición larga/corta ni entrada, stop u objetivo. Menciona brevemente las zonas dibujadas y aclara una vez que son zonas de referencia técnica, no recomendaciones.\n"
    "- Si preguntan por ondas de Elliott, la app dibuja dos escenarios: principal (pasa las tres reglas absolutas: la onda 2 no rompe el origen, la onda 3 no es la más corta y las ondas 1 y 4 no se solapan) y alternativo (otro candidato válido con distinta dirección, tipo o inicio). "
    "Usa las dos numeraciones y añade en una frase que son escenarios de referencia, no señales, y que cada uno se invalida en su origen. "
    "La app añade al final los párrafos 🌊 principal / 🔄 alternativo con los precios de invalidación; no los repitas.\n"
    "- Solo cuando haga falta, recuerda en una frase breve que la decisión de invertir es del usuario."
)

GEMINI_NOTICES_ES = {
    "bad_key": "🔑 Gemini rechazó esta clave API. Revísala o crea una nueva en Google AI Studio (aistudio.google.com/apikey) y pégala en 🔑 Clave de Gemini. Por ahora responde el análisis interno.",
    "quota": "⏳ Se agotó la cuota gratuita de Gemini (por minuto o diaria). Inténtalo de nuevo en un momento; por ahora responde el análisis interno.",
    "blocked": "🛡️ Gemini no pudo responder a esto (filtro de seguridad). Prueba a reformularlo; por ahora responde el análisis interno.",
    "timeout": "📡 Gemini tardó demasiado, así que esta es el análisis interno. Vuelve a preguntar en un momento.",
    "network": "📡 No se pudo conectar con Gemini, así que esta es el análisis interno. Inténtalo de nuevo en un momento.",
    "bad_request": "⚠️ Gemini no entendió la petición. Prueba con una pregunta más corta; por ahora responde el análisis interno.",
    "empty": "🛡️ Gemini devolvió una respuesta vacía. Prueba a reformular la pregunta.",
    "no_model": "📡 Ahora mismo no hay ningún modelo de Gemini disponible. Responde el análisis interno.",
    "unavailable": "📡 Gemini no está disponible ahora, así que esta es el análisis interno. Inténtalo de nuevo en un momento.",
}

# 스페인어(스페인·중남미) 질문 의도 판별 키워드. 앞쪽일수록 우선한다.
INTENT_WORDS_ES = (
    ("news", ("noticia", "noticias", "novedad", "última hora", "news")),
    ("kimp", ("kimchi", "prima", "premium", "upbit", "tipo de cambio", "divisa")),
    ("levels", ("soporte", "resistencia", "nivel", "stop", "objetivo", "support", "resist")),
    ("scan", ("subida", "caída", "sobreventa", "sobrecompra", "escanear", "recomendar",
              "qué moneda", "cuál", "radar")),
    ("indicator", ("rsi", "macd", "bollinger", "indicador", "momento", "sobrecompra", "sobreventa",
                   "tendencia", "media", "ema", "volumen")),
    ("entry", ("comprar", "vender", "entrada", "salida", "posición", "mantener", "cómo va", "qué tal")),
    ("help", ("qué puedes", "qué hace", "ayuda", "cómo se usa", "funciones", "quién eres", "hola", "buenas")),
)

# 일본어 질문 의도 판별 키워드. 앞쪽일수록 우선한다.
INTENT_WORDS_JA = (
    ("news", ("ニュース", "材料", "記事", "速報", "ホット", "news")),
    ("kimp", ("キムチ", "プレミアム", "アップビット", "upbit", "為替", "kimchi")),
    ("levels", ("サポート", "レジスタンス", "支持", "抵抗", "ライン", "損切り", "利確", "ターゲット",
                "support", "resist")),
    ("scan", ("急騰", "急落", "売られすぎ", "買われすぎ", "スキャン", "おすすめ", "銘柄",
              "どのコイン", "上がるコイン", "レーダー")),
    ("indicator", ("rsi", "macd", "ボリンジャー", "インジケーター", "指標", "モメンタム", "トレンド",
                   "移動平均", "出来高", "ema")),
    ("entry", ("買い", "売り", "エントリー", "仕込み", "タイミング", "入る", "どう", "今の位置")),
    ("help", ("何ができ", "使い方", "機能", "誰", "こんにちは", "はじめまして")),
)

GEMINI_NOTICES = {
    "bad_key": ("🔑 제미나이가 이 API 키를 거부했어요. Google AI Studio(aistudio.google.com/apikey)에서 "
                "키를 다시 확인하거나 새로 만들어 🔑 Gemini 키에 넣어 주세요. 우선 앱 내장 분석으로 답할게요."),
    "quota": ("⏳ 제미나이 무료 사용 한도에 걸렸어요(분당·일일 제한). 잠시 뒤 다시 시도해 주세요. "
              "지금은 앱 내장 분석으로 답할게요."),
    "blocked": ("🛡️ 제미나이가 이 질문의 답을 만들지 못했어요(안전 필터). 질문을 조금 바꿔 보시고, "
                "우선 앱 내장 분석으로 답할게요."),
    "timeout": ("📡 제미나이 응답이 늦어 지금은 앱 내장 분석으로 답했어요. 잠시 뒤 다시 물어봐 주세요."),
    "network": ("📡 제미나이 서버에 연결하지 못해 앱 내장 분석으로 답했어요. 잠시 뒤 다시 시도해 주세요."),
    "bad_request": ("⚠️ 제미나이가 요청을 이해하지 못했어요. 질문을 조금 짧게 바꿔 보시고, "
                    "지금은 앱 내장 분석으로 답할게요."),
    "empty": ("🛡️ 제미나이가 빈 답을 돌려줬어요. 질문을 조금 바꿔 다시 물어봐 주세요."),
    "no_model": ("📡 지금 사용할 수 있는 제미나이 모델을 찾지 못했어요. 앱 내장 분석으로 답할게요."),
    "unavailable": ("📡 제미나이를 지금 쓰지 못해 앱 내장 분석으로 답했어요. 잠시 뒤 다시 시도해 주세요."),
}

# 질문 의도 판별용 키워드. 앞쪽일수록 우선한다.
INTENT_WORDS = (
    ("news", ("뉴스", "호재", "악재", "기사", "이슈", "속보", "소식")),
    ("kimp", ("김프", "김치", "프리미엄", "업비트", "환율")),
    ("levels", ("지지", "저항", "레벨", "라인", "손절", "목표가", "support", "resist")),
    ("scan", ("급등", "급락", "과매도 코인", "과매수 코인", "스캔", "추천", "종목", "어떤 코인",
              "골라", "오를 코인", "상승할 코인", "레이더")),
    ("indicator", ("rsi", "macd", "볼린저", "지표", "모멘텀", "과매수", "과매도", "추세",
                   "이평", "ema", "거래량")),
    ("entry", ("매수", "매도", "사도", "팔아", "진입", "자리", "존버", "익절", "물타기", "어때")),
    ("help", ("뭐 할 수", "무엇을", "도와", "사용법", "기능", "누구", "안녕", "반가")),
)


def _lang_of(value):
    """요청의 lang 값 → ko / en / ja / tw(대만·홍콩 번체)."""
    v = str(value or "").strip().lower()
    if v.startswith("ja"):
        return "ja"
    # zh, zh-tw, zh-hk, zh-hant, tw … 모두 번체 화면으로 본다.
    if v.startswith("zh") or v in ("tw", "tw-hant", "hant"):
        return "tw"
    if v.startswith("es"):
        return "es"
    if v.startswith("en"):
        return "en"
    return "ko"


def _ja_name(market):
    """일본어 문장에 쓰는 종목 이름 — 한글 이름 대신 일본어·영문 이름을 쓴다."""
    m = (market or "").strip().upper()
    if is_crypto(m):
        return base_of(m)
    row = STOCK_MAP.get(m)
    if row:
        return row.get("j") or row.get("e") or m
    return m or (market or "")


def _unit_of_ja(market):
    if (market or "").strip().upper() == "USDJPY=X":
        return "円"
    kind = kind_of(market)
    if kind == "crypto":
        ccy = quote_of(market)
        return {"KRW": "ウォン", "USD": "ドル"}.get(ccy, ccy)
    if kind in ("kr", "fx"):
        return "ウォン"
    if kind == "jp":
        return "円"
    if kind == "idx":
        return "pt"
    return "ドル"


def _compact(v):
    a = abs(v or 0)
    if a >= 1e9:
        return "%.2fB" % (v / 1e9)
    if a >= 1e6:
        return "%.2fM" % (v / 1e6)
    if a >= 1e3:
        return "%.1fK" % (v / 1e3)
    return "%.0f" % v


def _pct_text(r):
    if r is None:
        return "—"
    return "%+.2f%%" % (r * 100)


def _ago(ts):
    if not ts:
        return ""
    diff = int(time.time()) - int(ts)
    if diff < 60:
        return "방금"
    if diff < 3600:
        return "%d분 전" % (diff // 60)
    if diff < 86400:
        return "%d시간 전" % (diff // 3600)
    return "%d일 전" % (diff // 86400)


def _tf_word(tf):
    return {"1m": "1분봉", "5m": "5분봉", "15m": "15분봉", "1h": "1시간봉",
            "4h": "4시간봉", "1d": "일봉", "1w": "주봉"}.get(tf, tf + "봉")


def _tw_word(v):
    """한국어 판단 낱말(강세·약세·중립…)을 번체 한 낱말로. 모르는 값은 그대로."""
    return {"강세": "偏多", "약세": "偏空", "중립": "中性", "상승": "上升", "하락": "下降",
            "과매수": "超買", "과매도": "超賣", "보합": "持平"}.get(str(v or "").strip(), str(v or ""))


def _tf_word_tw(tf):
    """번체 화면용 봉 이름(15 分鐘K線 · 日K)."""
    return {"1m": "1 分鐘K線", "5m": "5 分鐘K線", "15m": "15 分鐘K線", "1h": "1 小時K線",
            "4h": "4 小時K線", "1d": "日K", "1w": "週K"}.get(tf, tf + " K線")


def _es_word(v):
    """한국어 판단 낱말(강세·약세·중립…)을 스페인어 한 낱말로. 모르는 값은 그대로."""
    return {"강세": "alcista", "약세": "bajista", "중립": "neutral", "상승": "subida", "하락": "bajada",
            "과매수": "sobrecompra", "과매도": "sobreventa", "보합": "lateral"}.get(str(v or "").strip(), str(v or ""))


def _tf_word_es(tf):
    """스페인어 화면용 봉 이름(velas de 15 min · velas diarias)."""
    return {"1m": "velas de 1 min", "5m": "velas de 5 min", "15m": "velas de 15 min", "1h": "velas de 1 h",
            "4h": "velas de 4 h", "1d": "velas diarias", "1w": "velas semanales"}.get(tf, "velas " + str(tf))


def _es_name(market):
    """스페인어 문장에 쓰는 종목 이름 — 스페인어 이름이 없으면 영어 이름·심볼."""
    m = (market or "").strip().upper()
    if is_crypto(m):
        return base_of(m)
    row = STOCK_MAP.get(m)
    if row:
        return row.get("s") or row.get("e") or row.get("k") or m
    return m or (market or "")


def _lang_name(market, lang="ko"):
    """알림 문장에 쓰는 종목 이름 — 화면 언어에 맞는다.

    예전에는 lang 과 상관없이 name_of()(한글 이름: 비트코인·이더리움)를 써서
    영어·일본어·번체·스페인어 텔레그램 알림에 한글이 그대로 나갔다.
    ko 는 한글 이름, 그 밖의 언어는 코인은 심볼(BTC·ETH), 주식은 그 언어 이름을 쓴다.
    """
    m = (market or "").strip().upper()
    if not m:
        return ""
    code = (lang or "ko").lower()
    if code.startswith("ja"):
        return _ja_name(m) or m
    if code.startswith(("tw", "zh")):
        if is_crypto(m):
            return base_of(m) or m
        row = STOCK_MAP.get(m)
        return (row.get("z") or row.get("e") or m) if row else m
    if code.startswith("es"):
        return _es_name(m) or m
    if code.startswith("en"):
        if is_crypto(m):
            return base_of(m) or m
        row = STOCK_MAP.get(m)
        return (row.get("e") or m) if row else m
    return name_of(m) or m


def _tf_word_en(tf):
    """영어 알림에 쓰는 봉 이름(1h bar · daily bar)."""
    return {"1m": "1m bar", "5m": "5m bar", "15m": "15m bar", "1h": "1h bar",
            "4h": "4h bar", "1d": "daily bar", "1w": "weekly bar"}.get(tf, (str(tf) + " bar") if tf else "bar")


def _tf_word_ja(tf):
    """일본어 알림에 쓰는 봉 이름(1時間足 · 日足)."""
    return {"1m": "1分足", "5m": "5分足", "15m": "15分足", "1h": "1時間足",
            "4h": "4時間足", "1d": "日足", "1w": "週足"}.get(tf, (str(tf) + "足") if tf else "足")


def _unit_of_es(market):
    """스페인어 문장에 쓰는 가격 단위(euros · pesos mexicanos · reales brasileños …)."""
    m = (market or "").strip().upper()
    kind = kind_of(m)
    if m == "USDJPY=X":
        return "yenes"
    if m == "EURUSD=X":
        return "dólares"
    if m == "MXN=X":
        return "pesos mexicanos"
    if m == "BRL=X":
        return "reales brasileños"
    if m == "^TNX":
        return "%"
    if kind == "crypto":
        ccy = quote_of(m)
        return {"KRW": "wones", "USD": "dólares"}.get(ccy, ccy)
    if kind == "es":
        return {"EUR": "euros", "MXN": "pesos mexicanos", "BRL": "reales brasileños"}.get(es_ccy(m), "euros")
    if kind in ("kr", "fx"):
        return "wones"
    if kind == "jp":
        return "yenes"
    if kind == "tw":
        return "dólares taiwaneses"
    if kind == "hk":
        return "dólares de Hong Kong"
    if kind == "idx":
        return "pt"
    return "dólares"


# ── 클라이언트 스냅샷 (브라우저가 화면에 들고 있는 현재 캔들·지표) ──────────────
# 사용자가 AI 질문을 보낼 때 화면의 최근 캔들(최대 210봉)·시세·지표를 숫자만 담아 보낸다.
# 서버는 엄격히 검증한 숫자만으로 브리프·시세를 바로 만들어 외부 캔들 조회 지연을 건너뛴다.
# 클라이언트가 보낸 문자열은 시장·시간봉 이름 확인 외에는 절대 쓰지 않는다(서버가 직접 포맷).
SNAP_VERSION = 1
SNAP_MAX_BYTES = 24576     # 직렬화 크기 상한(24KB — 210봉이 대략 12~16KB)
SNAP_MAX_BARS = 240
SNAP_MIN_BARS = 30
SNAP_MAX_AGE = 180         # 초 — 질문 시각(at)이 이보다 오래됐으면 버린다
SNAP_FUTURE_SKEW = 60
SNAP_IND_RANGES = {        # 화이트리스트: 이 키들의 유한한 숫자만 받는다
    "rsi": (0.0, 100.0),
    "ema20": (0.0, 1e12), "ema50": (0.0, 1e12), "ema200": (0.0, 1e12),
    "sma20": (0.0, 1e12), "sma50": (0.0, 1e12), "sma200": (0.0, 1e12),
    "macdHist": (-1e12, 1e12),
    "bbUpper": (0.0, 1e12), "bbLower": (0.0, 1e12),
    "bbPct": (-500.0, 500.0),
}


def _finite_num(v):
    """JSON 값이 유한한 숫자인지 — 문자열·불리언·NaN·Inf 는 None(거부)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _clean_client_snapshot(raw, market, tf, now=None):
    """브라우저 스냅샷 검증. 통과하면 정제한 숫자만 담은 dict, 아니면 None."""
    if not isinstance(raw, dict):
        return None
    if raw.get("v") != SNAP_VERSION:
        return None
    if str(raw.get("m") or "").upper() != market or str(raw.get("tf") or "") != tf:
        return None
    now = time.time() if now is None else now
    at = _finite_num(raw.get("at"))
    if at is None or at > now + SNAP_FUTURE_SKEW or now - at > SNAP_MAX_AGE:
        return None
    bars = raw.get("c")
    if not isinstance(bars, list) or not (SNAP_MIN_BARS <= len(bars) <= SNAP_MAX_BARS):
        return None
    tfsec = TIMEFRAMES[tf][1]
    rows, prev_t = [], None
    for b in bars:
        if not isinstance(b, (list, tuple)) or len(b) != 6:
            return None
        vals = [_finite_num(x) for x in b]
        if any(x is None for x in vals):
            return None
        t, o, h, l, c, v = vals
        if t <= 0 or o <= 0 or h <= 0 or l <= 0 or c <= 0 or v < 0:
            return None
        if t > 1e12 or o > 1e12 or h > 1e12 or l > 1e12 or c > 1e12 or v > 1e18:
            return None
        if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9 or h < l:
            return None
        ti = int(t)
        if prev_t is not None and ti <= prev_t:
            return None
        prev_t = ti
        rows.append([ti, o, h, l, c, v])
    try:
        size = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if size > SNAP_MAX_BYTES:
        return None
    px = _finite_num(raw.get("px"))
    if px is None or not (0 < px <= 1e12):
        return None
    # 현재가가 마지막 봉 종가와 2% 넘게 어긋나면 조작으로 보고 버린다.
    if abs(px / rows[-1][4] - 1.0) > 0.02:
        return None
    last_t = rows[-1][0]
    if is_crypto(market):
        # 코인 봉은 지금 진행 중인 봉(또는 직전 확정봉)이어야 신선하다 — 묵은 화면 스냅샷은 버린다.
        exp = int(now // tfsec) * tfsec
        if last_t < exp - 2 * tfsec or last_t > exp + tfsec * 0.5 + 60:
            return None
    else:
        if last_t < now - max(7 * 86400, tfsec * 4) or last_t > now + tfsec + 120:
            return None
    qin = raw.get("q") if isinstance(raw.get("q"), dict) else {}
    r = _finite_num(qin.get("r"))
    if r is not None and abs(r) > 5.0:
        r = None
    h24 = _finite_num(qin.get("h"))
    h24 = h24 if (h24 is not None and 0 < h24 <= 1e12) else None
    l24 = _finite_num(qin.get("l"))
    l24 = l24 if (l24 is not None and 0 < l24 <= 1e12) else None
    v24 = _finite_num(qin.get("v"))
    v24 = v24 if (v24 is not None and 0 <= v24 <= 1e18) else None
    iin = raw.get("ind") if isinstance(raw.get("ind"), dict) else {}
    ind = {}
    for k, (lo, hi) in SNAP_IND_RANGES.items():
        val = _finite_num(iin.get(k))
        if val is not None and lo <= val <= hi:
            ind[k] = val
    return {"market": market, "tf": tf, "at": at, "px": px, "rows": rows,
            "quote": {"r": r, "h": h24, "l": l24, "v": v24}, "ind": ind}


def _snapshot_quote(snap):
    """검증된 스냅샷으로 시세 행(quote)을 바로 만든다. 화면에 없던 값은 지어내지 않는다."""
    if not snap:
        return None
    if not (snap.get("rows") or []):
        return None
    q = snap.get("quote") or {}
    return {"m": snap["market"], "p": snap["px"], "r": q.get("r"),
            "v": q.get("v"), "h": q.get("h"), "l": q.get("l"), "src": "client"}


def _snapshot_brief(snap, market, tf):
    """검증된 스냅샷 캔들로 차트 브리프를 만든다(외부 캔들 조회 없이 서버가 직접 계산)."""
    if not snap:
        return None
    tfsec = TIMEFRAMES[tf][1]
    rows = list(snap.get("rows") or [])
    now = int(time.time())
    # 서버 브리프와 같이 만들어지는 중인 봉은 뺀다(일·주봉은 오늘 봉이 현재가라 남긴다).
    if tfsec < 86400 and rows and rows[-1][0] + tfsec > now:
        rows = rows[:-1]
    rows = rows[-(BRIEF_BARS + 1):]
    if len(rows) < 30:
        return None
    try:
        d = _brief_from_rows(market, tf, rows, started=time.time(), kimp_until=time.time() + 1.0)
    except Exception:  # noqa: BLE001
        return None
    if not d.get("verdict"):
        return None
    # 서버가 계산하지 못한 값(봉이 모자라 EMA200·RSI 가 None 등)만 화면 지표 숫자로 메운다.
    ind = snap.get("ind") or {}
    tr = d.get("trend") or {}
    for k in ("ema20", "ema50", "ema200"):
        if not tr.get(k) and ind.get(k):
            tr[k] = ind[k]
    mom = d.get("momentum") or {}
    if mom.get("rsi") is None and ind.get("rsi") is not None:
        mom["rsi"] = round(ind["rsi"], 1)
    if mom.get("macdHist") is None and ind.get("macdHist") is not None:
        mom["macdHist"] = ind["macdHist"]
    d["src"] = "client"
    d["snapAge"] = round(max(0.0, time.time() - snap.get("at", time.time())), 1)
    return d


# ── 인메모리 SWR 캐시 (같은 종목 연속 질문·Render 저CPU 경합 때 0.01초 응답) ──
# 파일 캐시(_cache_read)보다 먼저 본다. fresh 면 바로, stale 이면 낡은 값을 바로 돌려주고
# 뒤에서 한 번만 새로 받는다(stale-while-revalidate).
CHAT_MEM_BRIEF_TTL = 25    # 브리프 20~30초
CHAT_MEM_QUOTE_TTL = 20    # 시세 20초
CHAT_MEM_NEWS_TTL = 150    # 뉴스 120~180초
CHAT_MEM_SCREEN_TTL = 60   # 레이더 스캔 60~90초
CHAT_MEM_STALE = 300       # 이보다 오래된 메모리 값은 쓰지 않는다
CHAT_MEM_MAX = 128
_CHAT_MEM = {}             # key -> {"v": value, "t": 저장 시각, "busy": 갱신 중}
_CHAT_MEM_LOCK = threading.Lock()


def _chat_mem_clear():
    with _CHAT_MEM_LOCK:
        _CHAT_MEM.clear()


def _chat_mem_get(key):
    with _CHAT_MEM_LOCK:
        row = _CHAT_MEM.get(key)
        if not row or row.get("v") is None:
            return None, None
        return copy.deepcopy(row["v"]), time.time() - (row.get("t") or 0.0)


def _chat_mem_put(key, value):
    with _CHAT_MEM_LOCK:
        if len(_CHAT_MEM) >= CHAT_MEM_MAX and key not in _CHAT_MEM:
            oldest = min(_CHAT_MEM, key=lambda k: _CHAT_MEM[k].get("t") or 0.0)
            _CHAT_MEM.pop(oldest, None)
        _CHAT_MEM[key] = {"v": copy.deepcopy(value), "t": time.time(), "busy": False}


def _chat_mem_refresh(key, loader):
    """뒤에서 한 번만 새로 받는다(같은 키가 이미 갱신 중이면 건너뛴다)."""
    with _CHAT_MEM_LOCK:
        row = _CHAT_MEM.get(key)
        if row is None:
            _CHAT_MEM[key] = {"v": None, "t": 0.0, "busy": True}
        elif row.get("busy"):
            return
        else:
            row["busy"] = True

    def run():
        try:
            v = loader()
            if v:
                _chat_mem_put(key, v)
        except Exception:  # noqa: BLE001
            pass
        finally:
            with _CHAT_MEM_LOCK:
                r = _CHAT_MEM.get(key)
                if r is not None:
                    r["busy"] = False
                    if r.get("v") is None:
                        _CHAT_MEM.pop(key, None)

    threading.Thread(target=run, name="chat-mem-" + key[:24], daemon=True).start()


def _chat_cached(key, fresh_ttl, loader):
    v, age = _chat_mem_get(key)
    if v is not None:
        if age <= fresh_ttl:
            return v
        if age <= CHAT_MEM_STALE:
            _chat_mem_refresh(key, loader)
            return v
    v = loader()
    if v:
        _chat_mem_put(key, v)
    return v


def _chat_brief(market, tf, snapshot=None):
    """차트 분석 결과. 스냅샷 → 인메모리(SWR) → 파일 캐시(30초) → 직접 계산(실패 시 옛 값)."""
    if snapshot:
        snap = _snapshot_brief(snapshot, market, tf)
        if snap:
            return snap
    key = "brief|%s|%s" % (market, tf)

    def load():
        fkey = "ai_brief_%s_%s" % (market, tf)
        cached = _cache_read(fkey, BRIEF_TTL)
        if cached and cached.get("verdict"):
            return cached
        try:
            data = _build_brief(market, tf)
        except Exception:  # noqa: BLE001
            return _cache_read_any(fkey)
        _cache_write(fkey, data)
        return data

    return _chat_cached(key, CHAT_MEM_BRIEF_TTL, load)


def _chat_quote(market, snapshot=None):
    if snapshot:
        q = _snapshot_quote(snapshot)
        if q and q.get("p"):
            return q
    key = "quote|" + market

    def load():
        try:
            if is_crypto(market):
                for q in fetch_quotes_ex(ex_of(market)).get("q") or []:
                    if q.get("m") == market:
                        return q
                return None
            return fetch_stock_quote(market)
        except Exception:  # noqa: BLE001
            return None

    return _chat_cached(key, CHAT_MEM_QUOTE_TTL, load)


def _chat_news(base, limit=6, market=None):
    """코인은 블록미디어·코인텔레그래프, 주식·지수는 Yahoo 검색 뉴스. 인메모리 150초."""
    key = "news|%s|%s|%d" % (market or base, base, limit)

    def load():
        if market and not is_crypto(market):
            items = fetch_stock_news(market, limit)
            if items:
                return items
        try:
            payload = fetch_news_all()
        except Exception:  # noqa: BLE001
            return []
        words = NEWS_KEYWORDS.get(base) or [base.lower()]
        items = payload.get("i") or []
        rel = [it for it in items if _kw_hit(it.get("t") or "", words)]
        rest = [it for it in items if it not in rel]
        return (rel + rest)[:limit]

    return _chat_cached(key, CHAT_MEM_NEWS_TTL, load)


def _chat_screener():
    """레이더의 45초 캐시를 우선 쓰고, 없으면 짧게 다시 스캔한다.
    채팅용 축소 스캔은 별도 키에 두어 레이더 목록(40종)을 덮어쓰지 않는다. 인메모리 60초."""

    def load():
        cached = _cache_read("screener_15m", SCREEN_TTL)
        if cached and cached.get("rows"):
            return cached
        own = _cache_read("screener_chat", 90)
        if own and own.get("rows"):
            return own
        old = _cache_read_any("screener_15m")
        if old and old.get("rows") and time.time() - (old.get("ts") or 0) < 600:
            return old
        try:
            payload = _run_screener("15m", budget=2.8, top=26)
            if payload.get("rows"):
                if len(payload["rows"]) == payload["n"]:
                    _cache_write("screener_chat", payload)
                return payload
        except Exception:  # noqa: BLE001
            pass
        return old if (old and old.get("rows")) else None

    return _chat_cached("screen|15m", CHAT_MEM_SCREEN_TTL, load)


def _mentioned_market(message, current):
    """질문에 다른 종목 이름(한글·심볼)이 나오면 그 종목도 분석해 둔다."""
    if not message:
        return None
    low = message.lower()
    try:
        index = market_index()
    except Exception:  # noqa: BLE001
        index = {}
    for base, ko in NAMES.items():
        if base in ("USDT", "USDC"):
            continue
        market = base + "USDT"
        if market not in index or market == current:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(base.lower()) + r"(?![a-z0-9])", low):
            return market
        if ko and ko != base and ko in message:
            return market
    # 주식·지수: 기본 목록(1.4만 종)의 한글 이름과 심볼을 찾는다.
    # 매 질문마다 1.4만 행에 정규식을 새로 조립하면 Render 저CPU 에서 4초 가까이 걸려,
    # 한 번 만들어 둔 색인(이름 목록·심볼 사전)으로 찾는다.
    names, ticks = _stock_mention_index()
    for name, market in names:
        if market != current and name in message:
            return market
    for tok in re.findall(r"(?<![A-Z0-9])[A-Z0-9^=\-]{2,}(?![A-Z0-9])", message):
        market = ticks.get(tok)
        if market and market != current:
            return market
    return None


_STOCK_MENTION = {"names": None, "ticks": None}


def _stock_mention_index():
    """질문에서 다른 종목을 찾기 위한 주식 색인 — STOCKS 가 바뀌지 않으므로 한 번만 만든다."""
    idx = _STOCK_MENTION
    if idx["names"] is None:
        names, ticks = [], {}
        for row in STOCKS:
            m = row["m"]
            k = row.get("k") or ""
            if k and len(k) >= 2:
                names.append((k, m))
            tick = m.split(".")[0]
            if len(tick) >= 2 and tick not in ticks:
                ticks[tick] = m
        idx["names"] = names
        idx["ticks"] = ticks
    return idx["names"], idx["ticks"]


def _gather(market, tf, base, extra, budget=CTX_BUDGET, snapshot=None):
    """브리프·시세·뉴스(·코인 스크리너)를 병렬로 모은다. 늦은 항목은 버린다.

    snapshot(검증된 클라이언트 화면 스냅샷)이 있으면 브리프·시세는 외부 조회 없이 즉시 만들고,
    뉴스·레이더는 그대로 모은다(기능 100% 유지).
    """
    ctx = {"brief": None, "quote": None, "screen": None, "news": [],
           "extra": None, "extraMarket": extra}
    jobs = {
        "brief": lambda: _chat_brief(market, tf, snapshot),
        "quote": lambda: _chat_quote(market, snapshot),
        "news": lambda: _chat_news(base, 6, market),
    }
    # 레이더 스크리너는 코인 전용이다(주식 질문에는 돌리지 않는다).
    if is_crypto(market):
        jobs["screen"] = _chat_screener
    if extra:
        jobs["extra"] = lambda: _chat_brief(extra, tf)
    ex = ThreadPoolExecutor(max_workers=len(jobs))
    futs = {}
    try:
        for name, fn in jobs.items():
            futs[ex.submit(fn)] = name
        for fut in as_completed(futs, timeout=budget):
            try:
                ctx[futs[fut]] = fut.result()
            except Exception:  # noqa: BLE001
                pass
    except FuturesTimeout:
        pass
    finally:
        for fut in futs:
            fut.cancel()
        ex.shutdown(wait=False)
    return ctx


def _elliott_ctx_text(scenes, lang="ko"):
    """제미나이에게 주는 참고 파동 줄 — 앱이 이미 차트에 그렸다는 것과 각 시나리오의 무효화 0점.

    캔들 파동은 브리프 수집과 따로 계산되므로 ctx 에 자동으로 들어오지 않는다. 이 줄이 없으면
    모델이 '파동 데이터가 없다'고 답해 앱이 그린 도형과 답변이 서로 어긋난다.
    """
    lg = lang if lang in ("ko", "en", "ja", "tw", "es") else "ko"
    parts = []
    for s in _as_scene_list(scenes):
        label = "%s %s" % (_elliott_words(lg, s.get("dir")), _elliott_words(lg, s.get("kind")))
        marks = "0-A-B-C" if s.get("kind") == "corrective" else "0-1-2-3-4-5"
        if lg == "es":
            parts.append("  · %s = %s %s, invalidación en el origen %s" % (
                _elliott_words(lg, s.get("scenario") or "main"), label, marks,
                _fmt_price(s.get("invalidate"), s.get("market") or "")))
        elif lg == "en":
            parts.append("  · %s = %s %s, invalidation at origin %s" % (
                _elliott_words(lg, s.get("scenario") or "main"), label, marks,
                _fmt_price(s.get("invalidate"), s.get("market") or "")))
        else:
            parts.append("  · %s = %s %s, 무효화 기준 0점 %s" % (
                _elliott_words(lg, s.get("scenario") or "main"), label, marks,
                _fmt_price(s.get("invalidate"), s.get("market") or "")))
    if not parts:
        return ""
    if lg == "es":
        return "- Ondas de Elliott de referencia (candidatos que la app ya dibujó en el gráfico y pasan las tres reglas):\n" + "\n".join(parts)
    if lg == "en":
        return "- Elliott reference waves (candidates the app already drew that pass the three absolute rules):\n" + "\n".join(parts)
    return "- 엘리어트 참고 파동(앱이 이미 차트에 그려 둔 3대 법칙 통과 후보):\n" + "\n".join(parts)


def _ctx_text(ctx, market, tf, lang="ko"):
    """제미나이에게 주는 실시간 데이터 블록(사람이 읽는 한국어)."""
    if lang == "tw":
        return _ctx_text_tw(ctx, market, tf)
    if lang == "es":
        return _ctx_text_es(ctx, market, tf)
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    crypto = is_crypto(market)
    unit = unit_of(market)
    L = ["■ 지금 차트: %s(%s) · %s" % (market, name_of(market), _tf_word(tf))]
    if d:
        line = "- 현재가: %s %s" % (_fmt_price(d.get("price"), market), unit)
        if q and q.get("r") is not None:
            line += ", 전일대비 %s" % _pct_text(q["r"])
            if q.get("v"):
                line += ", 거래량 %s" % _compact(q["v"])
            if q.get("h") and q.get("l"):
                line += ", 당일 고가 %s / 저가 %s" % (_fmt_price(q["h"], market), _fmt_price(q["l"], market))
        L.append(line)
        v = d.get("verdict") or {}
        L.append("- 종합 판단: %s (상승 신호 %s · 하락 신호 %s) — %s" %
                 (v.get("label") or "—", v.get("bull", 0), v.get("bear", 0), v.get("text") or ""))
        t = d.get("trend") or {}
        if t.get("text"):
            L.append("- 추세: %s" % t["text"])
        m = d.get("momentum") or {}
        if m.get("text"):
            L.append("- 모멘텀: %s" % m["text"])
        lv = d.get("levels") or {}
        sup = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("supports") or [])
        res = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("resistances") or [])
        L.append("- 지지: %s / 저항: %s" % (sup or "없음", res or "없음"))
        vol = d.get("volume") or {}
        if vol.get("text"):
            L.append("- 거래량: %s" % vol["text"])
        if d.get("kimpText"):
            L.append("- 김프: %s (업비트 %s원)" % (d["kimpText"],
                                                format(int(round((d.get("kimp") or {}).get("upbit") or 0)), ",")))
        elif crypto:
            L.append("- 김프: 업비트 미상장으로 계산 불가")
        else:
            L.append("- 김프: 코인 전용 지표라 주식·지수에는 없음")
    else:
        L.append("- 차트 지표를 계산하지 못했어요(거래소 응답 지연)")

    scr = ctx.get("screen") or {}
    rows = [r for r in scr.get("rows") or [] if r.get("rsi") is not None]
    if rows:
        os_ = sorted(rows, key=lambda r: r["rsi"])[:3]
        ob = sorted(rows, key=lambda r: -r["rsi"])[:3]
        volx = sorted([r for r in rows if r.get("volx")], key=lambda r: -r["volx"])[:3]
        L.append("■ 스크리너(15분봉 · 거래대금 상위 %d종)" % (scr.get("n") or len(rows)))
        L.append("- RSI 낮은 순: " + ", ".join("%s(%s) %.1f" % (r["e"], r.get("k") or r["e"], r["rsi"]) for r in os_))
        L.append("- RSI 높은 순: " + ", ".join("%s(%s) %.1f" % (r["e"], r.get("k") or r["e"], r["rsi"]) for r in ob))
        if volx:
            L.append("- 거래량 급증: " + ", ".join("%s(%s) ×%.1f" %
                                            (r["e"], r.get("k") or r["e"], r["volx"]) for r in volx))
    news = ctx.get("news") or []
    if news:
        L.append("■ 최신 뉴스")
        for it in news[:6]:
            L.append("- [%s] %s (%s)" % (it.get("s"), it.get("t"), _ago(it.get("at"))))

    ex = ctx.get("extra") or {}
    if ex and ex.get("verdict"):
        em = ex.get("momentum") or {}
        elv = ex.get("levels") or {}
        esup = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("supports") or [])
        eres = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("resistances") or [])
        L.append("■ 질문에 나온 다른 종목: %s (%s)" % (ex.get("market"), ex.get("name")))
        L.append("- 현재가 %s %s, 판단 %s, RSI %s, MACD %s" %
                 (_fmt_price(ex.get("price"), ex.get("market")), unit_of(ex.get("market")),
                  (ex.get("verdict") or {}).get("label"),
                  (em.get("rsi") if em.get("rsi") is not None else "—"),
                  (em.get("macd") or "중립")))
        L.append("- 지지 %s / 저항 %s" % (esup or "없음", eres or "없음"))
    return "\n".join(L)


def _ctx_text_tw(ctx, market, tf):
    """제미나이에게 주는 실시간 데이터 블록(번체). 한국어 라벨이 섞이면 답변에 한글이 새므로
    판단·추세·모멘텀의 한국어 설명문은 넣지 않고 숫자와 번체 라벨만 적는다."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    crypto = is_crypto(market)
    unit = unit_of(market, "tw")
    L = ["■ 目前的圖表：%s（%s）· %s" % (market, STOCK_ZH.get(market) or name_of(market), _tf_word_tw(tf))]
    if d:
        line = "- 現價：%s %s" % (_fmt_price(d.get("price"), market), unit)
        if q and q.get("r") is not None:
            line += "，較前一日 %s" % _pct_text(q["r"])
            if q.get("v"):
                line += "，成交量 %s" % _compact(q["v"])
            if q.get("h") and q.get("l"):
                line += "，當日最高 %s / 最低 %s" % (_fmt_price(q["h"], market), _fmt_price(q["l"], market))
        L.append(line)
        v = d.get("verdict") or {}
        lab = {"강세": "偏多", "약세": "偏空", "중립": "中性"}.get(v.get("label") or "", "中性")
        L.append("- 綜合判斷：%s（偏多訊號 %s · 偏空訊號 %s）" % (lab, v.get("bull", 0), v.get("bear", 0)))
        m = d.get("momentum") or {}
        bits = []
        if m.get("rsi") is not None:
            bits.append("RSI(14) %.1f" % m["rsi"])
        if m.get("macd"):
            bits.append("MACD " + _tw_word(m.get("macd")))
        if bits:
            L.append("- 指標：" + " · ".join(bits))
        lv = d.get("levels") or {}
        sup = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("supports") or [])
        res = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("resistances") or [])
        L.append("- 支撐：%s / 壓力：%s" % (sup or "無", res or "無"))
        vol = d.get("volume") or {}
        if vol.get("x") is not None:
            L.append("- 成交量：20 根K線平均的 %.1f 倍" % float(vol["x"]))
        if d.get("kimpText"):
            L.append("- 泡菜溢價：%s" % d["kimpText"])
        elif crypto:
            L.append("- 泡菜溢價：Upbit 未上架，無法計算")
        else:
            L.append("- 泡菜溢價：僅適用加密貨幣，股票與指數沒有")
    else:
        L.append("- 目前算不出圖表指標（行情回應延遲）")

    scr = ctx.get("screen") or {}
    rows = [r for r in scr.get("rows") or [] if r.get("rsi") is not None]
    if rows:
        os_ = sorted(rows, key=lambda r: r["rsi"])[:3]
        ob = sorted(rows, key=lambda r: -r["rsi"])[:3]
        volx = sorted([r for r in rows if r.get("volx")], key=lambda r: -r["volx"])[:3]
        L.append("■ 篩選器（15 分鐘K線 · 成交金額前 %d 名）" % (scr.get("n") or len(rows)))
        L.append("- RSI 最低：" + ", ".join("%s %.1f" % (r["e"], r["rsi"]) for r in os_))
        L.append("- RSI 最高：" + ", ".join("%s %.1f" % (r["e"], r["rsi"]) for r in ob))
        if volx:
            L.append("- 成交量暴增：" + ", ".join("%s ×%.1f" % (r["e"], r["volx"]) for r in volx))
    news = ctx.get("news") or []
    if news:
        L.append("■ 最新新聞")
        for it in news[:6]:
            L.append("- [%s] %s" % (it.get("s"), it.get("t")))

    ex = ctx.get("extra") or {}
    if ex and ex.get("verdict"):
        em = ex.get("momentum") or {}
        elv = ex.get("levels") or {}
        esup = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("supports") or [])
        eres = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("resistances") or [])
        L.append("■ 問題中提到的其他標的：%s（%s）" % (ex.get("market"), STOCK_ZH.get(ex.get("market")) or ex.get("name")))
        L.append("- 現價 %s %s，RSI %s" % (_fmt_price(ex.get("price"), ex.get("market")),
                                          unit_of(ex.get("market"), "tw"),
                                          (em.get("rsi") if em.get("rsi") is not None else "—")))
        L.append("- 支撐 %s / 壓力 %s" % (esup or "無", eres or "無"))
    return "\n".join(L)


def _ctx_text_es(ctx, market, tf):
    """제미나이에게 주는 실시간 데이터 블록(스페인어). 한국어 라벨이 섞이면 답변에 한글이 새므로
    판단·추세·모멘텀의 한국어 설명문은 넣지 않고 숫자와 스페인어 라벨만 적는다."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    crypto = is_crypto(market)
    unit = _unit_of_es(market)
    L = ["■ Gráfico actual: %s (%s) · %s" % (market, _es_name(market), _tf_word_es(tf))]
    if d:
        line = "- Precio: %s %s" % (_fmt_price(d.get("price"), market), unit)
        if q and q.get("r") is not None:
            line += ", %s frente al día anterior" % _pct_text(q["r"])
            if q.get("v"):
                line += ", volumen %s" % _compact(q["v"])
            if q.get("h") and q.get("l"):
                line += ", máximo del día %s / mínimo %s" % (_fmt_price(q["h"], market), _fmt_price(q["l"], market))
        L.append(line)
        v = d.get("verdict") or {}
        lab = {"강세": "alcista", "약세": "bajista", "중립": "neutral"}.get(v.get("label") or "", "neutral")
        L.append("- Lectura general: %s (%s señales alcistas · %s bajistas)" % (lab, v.get("bull", 0), v.get("bear", 0)))
        m = d.get("momentum") or {}
        bits = []
        if m.get("rsi") is not None:
            bits.append("RSI(14) %.1f" % m["rsi"])
        if m.get("macd"):
            bits.append("MACD " + _es_word(m.get("macd")))
        if bits:
            L.append("- Indicadores: " + " · ".join(bits))
        lv = d.get("levels") or {}
        sup = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("supports") or [])
        res = ", ".join("%s(%+.2f%%)" % (_fmt_price(c["p"], market), c["d"]) for c in lv.get("resistances") or [])
        L.append("- Soporte: %s / Resistencia: %s" % (sup or "ninguno", res or "ninguna"))
        vol = d.get("volume") or {}
        if vol.get("x") is not None:
            L.append("- Volumen: %.1f× la media de 20 velas" % float(vol["x"]))
        if d.get("kimpText"):
            L.append("- Premium kimchi: %s" % d["kimpText"])
        elif crypto:
            L.append("- Premium kimchi: no cotiza en Upbit, no se puede calcular")
        else:
            L.append("- Premium kimchi: solo aplica a cripto, no a acciones ni índices")
    else:
        L.append("- No se pudieron calcular los indicadores del gráfico (retraso del mercado)")

    scr = ctx.get("screen") or {}
    rows = [r for r in scr.get("rows") or [] if r.get("rsi") is not None]
    if rows:
        os_ = sorted(rows, key=lambda r: r["rsi"])[:3]
        ob = sorted(rows, key=lambda r: -r["rsi"])[:3]
        volx = sorted([r for r in rows if r.get("volx")], key=lambda r: -r["volx"])[:3]
        L.append("■ Screener (velas de 15 min · top %d por volumen)" % (scr.get("n") or len(rows)))
        L.append("- RSI más bajo: " + ", ".join("%s %.1f" % (r["e"], r["rsi"]) for r in os_))
        L.append("- RSI más alto: " + ", ".join("%s %.1f" % (r["e"], r["rsi"]) for r in ob))
        if volx:
            L.append("- Volumen en alza: " + ", ".join("%s ×%.1f" % (r["e"], r["volx"]) for r in volx))
    news = ctx.get("news") or []
    if news:
        L.append("■ Últimas noticias")
        for it in news[:6]:
            L.append("- [%s] %s" % (it.get("s"), it.get("t")))

    ex = ctx.get("extra") or {}
    if ex and ex.get("verdict"):
        em = ex.get("momentum") or {}
        elv = ex.get("levels") or {}
        esup = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("supports") or [])
        eres = ", ".join(_fmt_price(c["p"], ex.get("market")) for c in elv.get("resistances") or [])
        L.append("■ Otro activo mencionado en la pregunta: %s (%s)" % (ex.get("market"), _es_name(ex.get("market")) or ex.get("name")))
        L.append("- Precio %s %s, RSI %s" % (_fmt_price(ex.get("price"), ex.get("market")),
                                            _unit_of_es(ex.get("market")),
                                            (em.get("rsi") if em.get("rsi") is not None else "—")))
        L.append("- Soporte %s / Resistencia %s" % (esup or "ninguno", eres or "ninguna"))
    return "\n".join(L)


def _ctx_meta(ctx):
    d = ctx.get("brief") or {}
    m = d.get("momentum") or {}
    k = d.get("kimp") or {}
    return {
        "price": d.get("price"),
        "level": (d.get("verdict") or {}).get("label"),
        "rsi": m.get("rsi"),
        "kimp": k.get("kp"),
        "news": len(ctx.get("news") or []),
        "scan": len((ctx.get("screen") or {}).get("rows") or []),
        "extra": (ctx.get("extra") or {}).get("market"),
        "src": (d.get("src") or "server") if d else None,
    }


# ── 내장(키 없음) 답변 ──────────────────────────────────────────────
# ── 일본어 내장 폴백(제미나이를 못 쓸 때) ───────────────────────────
def _jtf(tf):
    return {"1m": "1分足", "5m": "5分足", "15m": "15分足", "1h": "1時間足",
            "4h": "4時間足", "1d": "日足", "1w": "週足"}.get(tf, tf + "足")


def _jago(ts):
    if not ts:
        return ""
    diff = int(time.time()) - int(ts)
    if diff < 60:
        return "たった今"
    if diff < 3600:
        return "%d分前" % (diff // 60)
    if diff < 86400:
        return "%d時間前" % (diff // 3600)
    return "%d日前" % (diff // 86400)


def _j_levels(d):
    lv = d.get("levels") or {}
    sup = lv.get("supports") or []
    res = lv.get("resistances") or []
    if not sup and not res:
        m = d.get("momentum") or {}
        return "明確なスイングのサポート・レジスタンスが見つかりません。ボリンジャーの上限 %s / 下限 %s を暫定的な目安にしてください。" % (
            _fp(m.get("bbUpper"), d), _fp(m.get("bbLower"), d))
    bits = []
    if sup:
        bits.append("下は " + "、".join("%s(%+.2f%%)" % (_fp(c["p"], d), c["d"]) for c in sup[:3]) + " がサポート")
    if res:
        bits.append("上は " + "、".join("%s(%+.2f%%)" % (_fp(c["p"], d), c["d"]) for c in res[:3]) + " がレジスタンス")
    s = " · ".join(bits) + "です。"
    if sup and res:
        s += "現在値はサポート %s から %+.1f%%、レジスタンス %s まで %+.1f%% の位置にあります。" % (
            _fp(sup[0]["p"], d), sup[0]["d"], _fp(res[0]["p"], d), res[0]["d"])
    return s


def _j_indicator(d):
    m = d.get("momentum") or {}
    bits = []
    if m.get("rsi") is not None:
        state = {"과매수": "買われすぎ", "과매도": "売られすぎ", "상승 우위": "上昇優勢",
                 "하락 우위": "下落優勢", "중립": "中立"}.get(m.get("rsiState") or "", m.get("rsiState") or "中立")
        bits.append("RSI(14)は %.1f で%sです。" % (m["rsi"], state))
    if m.get("macd") == "gold":
        bits.append("MACDは%sゴールデンクロスで上向きです。" % (("%d本前の" % m["macdBars"]) if m.get("macdBars") else ""))
    elif m.get("macd") == "dead":
        bits.append("MACDは%sデッドクロスで下向きです。" % (("%d本前の" % m["macdBars"]) if m.get("macdBars") else ""))
    elif m.get("macdHist") is not None:
        bits.append("MACDはシグナル線の%sで%sです。" % (
            "上" if m["macdHist"] > 0 else "下", "プラス" if m["macdHist"] > 0 else "マイナス"))
    if m.get("bbPct") is not None:
        bb = m["bbPct"]
        where = "上限に張り付いています" if bb >= 80 else ("下限に張り付いています" if bb <= 20 else "中間帯です")
        bits.append("ボリンジャーバンドはバンド内 %d%% の位置で%s。" % (round(bb), where))
    s = " ".join(bits) if bits else "指標の値を計算できませんでした。"
    vol = (d.get("volume") or {}).get("text")
    if vol:
        s += " " + vol
    return s


def _j_kimp(d):
    k = d.get("kimp")
    if not is_crypto(d.get("market")):
        return ("キムチプレミアムはUpbitのウォン価格と海外取引所の価格を比べる暗号資産専用の指標です。"
                "いま見ている %s には該当しません。" % (d.get("name") or d.get("market") or "銘柄"))
    if not k:
        return ("Upbitに上場していないか為替を取得できず、このコインのキムチプレミアムは計算できません。"
                "BTCUSDT・ETHUSDT などの主要コインならすぐにお見せできます。")
    kp = k.get("kp") or 0.0
    s = "いまのキムチプレミアムは %+.2f%% です。 " % kp
    if kp > 0.05:
        s += "Upbitのウォン価格がOKX×為替より %.2f%% 高い水準です（Upbit %sウォン、適用為替 %sウォン）。" % (
            kp, format(int(round(k.get("upbit") or 0)), ","), format(int(round(k.get("fx") or 0)), ","))
    elif kp < -0.05:
        s += "UpbitのほうがOKX×為替より %.2f%% 安い水準です（Upbit %sウォン、適用為替 %sウォン）。" % (
            abs(kp), format(int(round(k.get("upbit") or 0)), ","), format(int(round(k.get("fx") or 0)), ","))
    else:
        s += "UpbitとOKXの価格はほぼ同じです。"
    s += " 通常は±1%以内が正常範囲で、+3%以上開くとウォンで買う側が相対的に不利になりえます。"
    return s


def _j_scan(ctx, market=None):
    if market and not is_crypto(market):
        return ("急騰・売られすぎのスクリーナーはOKXのコイン一覧を走査する機能なので、コインでのみ動きます。"
                "いま見ている銘柄は上のRSI・MACDとサポート・レジスタンスで見てください。")
    scr = ctx.get("screen") or {}
    rows = [r for r in scr.get("rows") or [] if r.get("rsi") is not None]
    if not rows:
        return "スクリーナーをいま実行できませんでした。レーダータブで「再スキャン」を押し、少し時間をおいてもう一度聞いてください。"
    os_ = sorted(rows, key=lambda r: r["rsi"])[:3]
    ob = sorted(rows, key=lambda r: -r["rsi"])[:3]
    volx = sorted([r for r in rows if r.get("volx")], key=lambda r: -r["volx"])[:3]
    s = "%d銘柄（15分足・売買代金上位）を走査しました。\n" % (scr.get("n") or len(rows))
    s += "・RSIが低い側: " + "、".join("%s %s" % (r.get("e") or r.get("k"), "%.1f" % r["rsi"]) for r in os_) + "\n"
    s += "・RSIが高い側: " + "、".join("%s %s" % (r.get("e") or r.get("k"), "%.1f" % r["rsi"]) for r in ob)
    if volx:
        s += "\n・出来高急増: " + "、".join("%s ×%.1f" % (r.get("e") or r.get("k"), r["volx"]) for r in volx)
    s += "\n売られすぎは反発の候補ですが、トレンドが弱いとさらに下げることもあるので、価格のサポート・レジスタンス帯もあわせて確認してください。コイン名を押すとそのチャートへ移ります。"
    return s


def _j_news(ctx, base, market=None):
    news = ctx.get("news") or []
    if not news:
        return "いまはニュースを取得できませんでした。ニュースタブで更新を押し、少し時間をおいてもう一度聞いてください。"
    rel = sum(1 for it in news if it.get("rel"))
    crypto = is_crypto(market) if market else True
    if crypto:
        s = "最新の暗号資産ニュース %d件です" % len(news)
        if rel and rel < len(news):
            s += "（%s 関連 %d件を先に）" % (base, rel)
        elif rel:
            s += "（%s 関連）" % base
    else:
        s = "%s 関連の最新ニュース %d件です" % (_ja_name(market), len(news))
    s += ":\n"
    for it in news:
        s += "・[%s] %s — %s\n" % (it.get("s"), it.get("t"), _jago(it.get("at")))
    s += "見出しだけで好材料・悪材料と決めるのは早いので、原文はニュースタブで開いて確認してください。"
    return s


def _j_entry(d):
    """売買ガイドではなく、現在価格のまわりのサポート・レジスタンス構造と指標の状態だけを説明する。"""
    lv = d.get("levels") or {}
    sup = lv.get("supports") or []
    res = lv.get("resistances") or []
    bits = []
    if sup:
        bits.append("価格の下のサポート帯は %s(%+.1f%%) で、終値がその下に抜けると次のサポート帯を確認する流れになります" %
                    (_fp(sup[0]["p"], d), sup[0]["d"]))
    if res:
        tgt = "価格の上のレジスタンス帯は %s(%+.1f%%)%s で、ここに届いたときに出来高が増えるかが注目点です" % (
            _fp(res[0]["p"], d), res[0]["d"],
            (", その次は %s(%+.1f%%)" % (_fp(res[1]["p"], d), res[1]["d"])) if len(res) > 1 else "")
        bits.append(tgt)
    if not bits:
        return "サポート・レジスタンスがはっきりしないため、価格帯を数字で示すのは難しいです。ボリンジャーバンドと出来高を見ながら値動きの構造を確認してください。"
    s = "。".join(bits) + "。"
    m = d.get("momentum") or {}
    if m.get("rsi") is not None and m["rsi"] >= 70:
        s += " RSIが %.0f で買われすぎの水準なので、短期的な変動が大きくなりやすい状態です。" % m["rsi"]
    elif m.get("rsi") is not None and m["rsi"] <= 30:
        s += " RSIが %.0f で売られすぎの水準なので反発の可能性もありますが、反発がレジスタンス帯で止まるかが注目点です。" % m["rsi"]
    s += " これはチャート構造と指標を整理したテクニカルな参考内容です。"
    return s


def _j_help():
    return ("私はこのチャート画面に付いたAIです。いま見ている暗号資産・株・指数のサポート/レジスタンス、"
            "RSI・MACDなどの指標、売られすぎ・急騰コイン、最新ニュースをリアルタイムのデータで答えます。"
            "キムチプレミアムは暗号資産でのみ表示します。下のクイック質問を押してもいいですし、"
            "「SOLはどう？」「NVDAはどう？」のように他の銘柄名を入れても探します。"
            "🔑 Geminiキーを接続すると、Geminiが会話の流れも踏まえて自由に答えます。")


def _builtin_answer_ja(message, ctx, market, tf, extra_market):
    """제미나이를 못 쓸 때 내는 일본어 요약(가격·판단·지지저항·지표 중심)."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    base = base_of(market)
    low = (message or "").lower()
    lead = ""
    ed = ctx.get("extra") or {}
    if extra_market and ed.get("verdict"):
        lead = "いま見ている %s の代わりに %s(%s) を基準にします。\n" % (
            market, ed.get("market"), _ja_name(ed.get("market")))
        d = ed
        q = None
        market = ed.get("market")
        base = base_of(market)

    wants = [name for name, words in INTENT_WORDS_JA if any(w in low for w in words)]
    if "help" in wants and not d.get("verdict"):
        return lead + _j_help()
    if "news" in wants:
        return lead + _j_news(ctx, base, market)
    if not d or not d.get("verdict"):
        msg = "チャート指標をいま計算できませんでした（価格データの遅延）。少し時間をおいてもう一度聞いてください。"
        if ctx.get("news"):
            msg += "\n" + _j_news(ctx, base, market)
        return lead + msg

    price = "%s(%s) は現在 %s %s" % (_ja_name(market), market, _fmt_price(d.get("price"), market), _unit_of_ja(market))
    if q and q.get("r") is not None:
        price += "、前日比 %s" % _pct_text(q["r"])
        if q.get("v"):
            price += " · 出来高 %s" % _compact(q["v"])
    price += "。"

    if "kimp" in wants:
        return lead + price + "\n" + _j_kimp(d)
    if "scan" in wants:
        return lead + _j_scan(ctx, market)
    if "levels" in wants:
        return lead + price + "\n" + _j_levels(d)
    if "indicator" in wants:
        return lead + price + "\n" + _j_indicator(d)

    v = d.get("verdict") or {}
    lab = {"강세": "強気", "약세": "弱気"}.get(v.get("label") or "", "中立")
    verdict = "%s での判断は%sです（強気シグナル %s · 弱気シグナル %s）。" % (
        _jtf(tf), lab, v.get("bull", 0), v.get("bear", 0))
    if "entry" in wants:
        return lead + price + "\n" + verdict + "\n" + _j_levels(d) + "\n" + _j_entry(d)
    if "help" in wants:
        return lead + _j_help()
    return lead + price + "\n" + verdict + "\n" + _j_levels(d) + "\n" + _j_indicator(d)


def _b_levels(d):
    lv = d.get("levels") or {}
    sup = lv.get("supports") or []
    res = lv.get("resistances") or []
    if not sup and not res:
        m = d.get("momentum") or {}
        return "뚜렷한 스윙 지지·저항을 찾지 못했어요. 볼린저 상단 %s / 하단 %s를 임시 경계로 보세요." % (
            _fp(m.get("bbUpper"), d), _fp(m.get("bbLower"), d))
    bits = []
    if sup:
        bits.append("아래로는 " + ", ".join("%s(%+.2f%%)" % (_fp(c["p"], d), c["d"]) for c in sup[:3]) + "가 지지")
    if res:
        bits.append("위로는 " + ", ".join("%s(%+.2f%%)" % (_fp(c["p"], d), c["d"]) for c in res[:3]) + "가 저항")
    s = " · ".join(bits) + "이에요."
    if sup and res:
        s += " 현재가는 지지 %s에서 %+.1f%%, 저항 %s까지 %+.1f%% 떨어져 있어요." % (
            _fp(sup[0]["p"], d), sup[0]["d"], _fp(res[0]["p"], d), res[0]["d"])
    return s


def _b_indicator(d):
    m = d.get("momentum") or {}
    bits = []
    if m.get("rsi") is not None:
        bits.append("RSI(14)는 %.1f로 %s예요." % (m["rsi"], m.get("rsiState") or "중립"))
    if m.get("macd") == "gold":
        bits.append("MACD는 %s골든크로스가 나서 상승 쪽이에요." %
                    (("%d봉 전 " % m["macdBars"]) if m.get("macdBars") else ""))
    elif m.get("macd") == "dead":
        bits.append("MACD는 %s데드크로스가 나서 하락 쪽이에요." %
                    (("%d봉 전 " % m["macdBars"]) if m.get("macdBars") else ""))
    elif m.get("macdHist") is not None:
        bits.append("MACD는 시그널선 %s에서 %s이에요." %
                    ("위" if m["macdHist"] > 0 else "아래", "양전" if m["macdHist"] > 0 else "음전"))
    if m.get("bbPct") is not None:
        bb = m["bbPct"]
        where = "상단에 붙어 있어요" if bb >= 80 else ("하단에 붙어 있어요" if bb <= 20 else "중간대예요")
        bits.append("볼린저밴드는 폭 안 %d%% 위치로 %s." % (round(bb), where))
    s = " ".join(bits) if bits else "지표 값을 계산하지 못했어요."
    vol = (d.get("volume") or {}).get("text")
    if vol:
        s += " " + vol
    return s


def _b_kimp(d):
    k = d.get("kimp")
    if not is_crypto(d.get("market")):
        return ("김프는 업비트 원화 시세와 해외 거래소 시세를 비교하는 코인 전용 지표예요. "
                "지금 보고 있는 %s에는 해당사항이 없어요." % (d.get("name") or d.get("market") or "종목"))
    if not k:
        return ("업비트에 상장되지 않았거나 환율을 받지 못해 이 코인의 김프는 계산하지 못했어요. "
                "BTCUSDT·ETHUSDT 같은 주요 코인에서는 바로 보여드릴 수 있어요.")
    kp = k.get("kp") or 0.0
    s = "지금 김프는 %+.2f%%예요. " % kp
    if kp > 0.05:
        s += "업비트 원화 가격이 OKX×환율보다 %.2f%% 비싸게 거래되고 있어요(업비트 %s원, 적용 환율 %s원)." % (
            kp, format(int(round(k.get("upbit") or 0)), ","), format(int(round(k.get("fx") or 0)), ","))
    elif kp < -0.05:
        s += "업비트가 OKX×환율보다 %.2f%% 싸게 거래되고 있어요(업비트 %s원, 적용 환율 %s원)." % (
            abs(kp), format(int(round(k.get("upbit") or 0)), ","), format(int(round(k.get("fx") or 0)), ","))
    else:
        s += "업비트와 OKX 가격이 사실상 같아요."
    s += " 보통 ±1% 안쪽은 정상 범위이고, +3% 이상 벌어지면 업비트 원화 가격이 해외 시세보다 크게 높다는 뜻이에요."
    return s


def _b_scan(ctx, market=None):
    if market and not is_crypto(market):
        return ("급등·과매도 스크리너는 OKX 코인 목록을 훑는 기능이라 코인에서만 돌아가요. "
                "지금 보고 있는 종목은 위의 RSI·MACD와 지지·저항으로 보시면 돼요.")
    scr = ctx.get("screen") or {}
    rows = [r for r in scr.get("rows") or [] if r.get("rsi") is not None]
    if not rows:
        return "스크리너를 지금 돌리지 못했어요. 레이더 탭에서 '다시 스캔'을 눌러 보시고, 잠시 뒤 다시 물어봐 주세요."
    os_ = sorted(rows, key=lambda r: r["rsi"])[:3]
    ob = sorted(rows, key=lambda r: -r["rsi"])[:3]
    volx = sorted([r for r in rows if r.get("volx")], key=lambda r: -r["volx"])[:3]
    s = "%d종(15분봉, 거래대금 상위)을 훑어봤어요.\n" % (scr.get("n") or len(rows))
    s += "· RSI 과매도 쪽: " + ", ".join("%s %s" % (r.get("k") or r["e"], "%.1f" % r["rsi"]) for r in os_) + "\n"
    s += "· RSI 과매수 쪽: " + ", ".join("%s %s" % (r.get("k") or r["e"], "%.1f" % r["rsi"]) for r in ob)
    if volx:
        s += "\n· 거래량 급증: " + ", ".join("%s ×%.1f" % (r.get("k") or r["e"], r["volx"]) for r in volx)
    s += "\n과매도는 반등 시도가 나올 수 있는 자리지만 추세가 약하면 더 밀릴 수 있는 구간이에요. 가격의 지지·저항 가격대를 함께 확인해 보세요. 코인 이름을 누르면 그 코인 차트로 바로 옮겨요."
    return s


def _b_news(ctx, base, market=None):
    news = ctx.get("news") or []
    if not news:
        return "지금은 뉴스를 가져오지 못했어요. 뉴스 탭에서 새로고침을 눌러 보시고, 잠시 뒤 다시 물어봐 주세요."
    rel = sum(1 for it in news if it.get("rel"))
    crypto = is_crypto(market) if market else True
    if crypto:
        s = "최신 코인 뉴스 %d건이에요" % len(news)
        if rel and rel < len(news):
            s += " (%s 관련 %d건 먼저)" % (base, rel)
        elif rel:
            s += " (%s 관련)" % base
    else:
        s = "%s 관련 최신 뉴스 %d건이에요" % (name_of(market), len(news))
    s += ":\n"
    for it in news:
        s += "· [%s] %s — %s\n" % (it.get("s"), it.get("t"), _ago(it.get("at")))
    s += "제목만 보면 호재·악재 판단은 이르니, 원문은 뉴스 탭에서 열어 확인해 보세요."
    return s


def _b_entry(d):
    """매매 가이드 대신 현재 가격 주변의 지지·저항 구조와 지표 상태만 객관적으로 설명한다."""
    lv = d.get("levels") or {}
    sup = lv.get("supports") or []
    res = lv.get("resistances") or []
    bits = []
    if sup:
        bits.append("가격 아래 지지 가격대는 %s(%+.1f%%)이고, 그 아래로 종가가 내려가면 다음 지지 구간을 확인하는 흐름이에요" %
                    (_fp(sup[0]["p"], d), sup[0]["d"]))
    if res:
        tgt = "가격 위 저항 가격대는 %s(%+.1f%%)%s이고, 이 가격대에 닿았을 때 거래량이 늘어나는지가 관찰 포인트예요" % (
            _fp(res[0]["p"], d), res[0]["d"],
            (", 다음 저항은 %s(%+.1f%%)" % (_fp(res[1]["p"], d), res[1]["d"])) if len(res) > 1 else "")
        bits.append(tgt)
    if not bits:
        return "지지·저항이 뚜렷하지 않아 가격대를 숫자로 제시하기 어려워요. 볼린저 밴드와 거래량을 보면서 가격 구조를 지켜보세요."
    s = ". ".join(bits) + "."
    m = d.get("momentum") or {}
    if m.get("rsi") is not None and m["rsi"] >= 70:
        s += " RSI가 %.0f로 과매수 구간이라 단기 변동성이 커질 수 있는 상태예요." % m["rsi"]
    elif m.get("rsi") is not None and m["rsi"] <= 30:
        s += " RSI가 %.0f로 과매도 구간이라 반등 시도가 나올 수 있는 상태예요. 반등이 저항 가격대에서 막히는지가 관찰 포인트입니다." % m["rsi"]
    s += " 이 설명은 차트 구조와 지표를 정리한 기술적 참고 내용이에요."
    return s


def _b_help():
    return ("저는 이 차트 화면에 붙은 AI예요. 지금 보고 있는 코인·주식·지수의 지지·저항, RSI·MACD 같은 지표, "
            "과매도·급등 코인, 최신 뉴스를 실시간 데이터로 답해요. 김프는 코인에서만 보여드려요. "
            "아래 빠른 질문을 눌러도 되고, 'SOL 어때?' '엔비디아 어때?'처럼 다른 종목 이름을 넣어도 찾아볼게요. "
            "🔑 Gemini 키를 연결하면 제미나이가 대화 맥락까지 살려 자유롭게 답해요.")


def _builtin_answer(message, ctx, market, tf, extra_market, lang="ko"):
    if lang == "en":
        return _builtin_answer_en(message, ctx, market, tf, extra_market)
    if lang == "ja":
        return _builtin_answer_ja(message, ctx, market, tf, extra_market)
    if lang == "tw":
        return _builtin_answer_tw(message, ctx, market, tf, extra_market)
    if lang == "es":
        return _builtin_answer_es(message, ctx, market, tf, extra_market)
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    base = base_of(market)
    low = (message or "").lower()

    # 다른 종목을 물었으면 그 종목 데이터로 답한다.
    lead = ""
    ed = ctx.get("extra") or {}
    if extra_market and ed.get("verdict"):
        lead = "지금 보고 있는 %s 대신 %s(%s) 기준으로 볼게요.\n" % (
            market, ed.get("market"), ed.get("name") or "")
        d = ed
        q = None
        market = ed.get("market")
        base = base_of(market)

    if not d or not d.get("verdict"):
        msg = "차트 지표를 지금 계산하지 못했어요(시세 응답 지연). 잠시 뒤 다시 물어봐 주세요."
        if ctx.get("news"):
            msg += "\n" + _b_news(ctx, base, market)
        return lead + msg

    price = "%s(%s) 지금 %s %s" % (name_of(market), market, _fmt_price(d.get("price"), market), unit_of(market))
    if q and q.get("r") is not None:
        price += ", 전일대비 %s" % _pct_text(q["r"])
        if q.get("v"):
            price += " · 거래량 %s" % _compact(q["v"])
    price += "."
    v = d.get("verdict") or {}
    verdict = "%s 기준 판단은 %s예요(상승 신호 %s · 하락 신호 %s)." % (
        _tf_word(tf), v.get("label") or "—", v.get("bull", 0), v.get("bear", 0))

    wants = [name for name, words in INTENT_WORDS if any(w in low for w in words)]

    if "news" in wants:
        return lead + _b_news(ctx, base, market)
    if "kimp" in wants:
        return lead + price + "\n" + _b_kimp(d)
    if "levels" in wants:
        return lead + price + "\n" + _b_levels(d) + "\n" + verdict
    if "scan" in wants:
        return lead + _b_scan(ctx, market)
    if "indicator" in wants:
        return lead + price + "\n" + _b_indicator(d)
    if "entry" in wants:
        return lead + price + "\n" + verdict + "\n" + _b_levels(d) + "\n" + _b_entry(d)
    if "help" in wants:
        return _b_help()

    return lead + price + "\n" + verdict + " " + (v.get("text") or "") + "\n" + _b_levels(d) + "\n" + _b_indicator(d)


def _builtin_answer_en(message, ctx, market, tf, extra_market):
    """제미나이를 못 쓸 때 내는 영어 요약(가격·판단·지지저항·지표만)."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    base = base_of(market)
    if extra_market and (ctx.get("extra") or {}).get("verdict"):
        ed = ctx["extra"]
        d = ed
        q = None
        market = ed.get("market") or market
        base = base_of(market)
    if not d or not d.get("verdict"):
        return "I couldn't compute the chart indicators just now (price feed delay). Please ask again in a moment."
    price = "%s (%s) is at %s %s" % (base, market, _fmt_price(d.get("price"), market), unit_of(market))
    if q and q.get("r") is not None:
        price += ", %s vs the previous close" % _pct_text(q["r"])
        if q.get("v"):
            price += ", 24h volume %s" % _compact(q["v"])
    price += "."
    v = d.get("verdict") or {}
    lab = {"강세": "bullish", "약세": "bearish"}.get(v.get("label") or "", "neutral")
    verdict = "On the %s chart the read is %s (%s bullish vs %s bearish signals)." % (
        tf, lab, v.get("bull", 0), v.get("bear", 0))
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    parts = [price, verdict]
    if sup:
        parts.append("Support " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("Resistance " + " / ".join(_fmt_price(p, market) for p in res))
    mom = d.get("momentum") or {}
    ind = []
    if mom.get("rsi") is not None:
        ind.append("RSI(14) %.1f" % mom["rsi"])
    if mom.get("macd"):
        ind.append("MACD %s" % mom["macd"])
    if ind:
        parts.append(" · ".join(ind))
    return "\n".join(parts)


def _builtin_answer_tw(message, ctx, market, tf, extra_market):
    """제미나이를 못 쓸 때 내는 번체(대만·홍콩) 요약 — 가격·판단·지지저항·지표."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    base = base_of(market)
    if extra_market and (ctx.get("extra") or {}).get("verdict"):
        ed = ctx["extra"]
        d = ed
        q = None
        market = ed.get("market") or market
        base = base_of(market)
    if not d or not d.get("verdict"):
        return "目前算不出圖表指標（行情回應延遲）。請稍後再問一次。"
    price = "%s（%s）現在是 %s %s" % (STOCK_ZH.get(market) or name_of(market), market,
                                      _fmt_price(d.get("price"), market), unit_of(market, "tw"))
    if q and q.get("r") is not None:
        price += "，較前一日收盤 %s" % _pct_text(q["r"])
        if q.get("v"):
            price += "，成交量 %s" % _compact(q["v"])
    price += "。"
    v = d.get("verdict") or {}
    lab = {"강세": "偏多", "약세": "偏空"}.get(v.get("label") or "", "中性")
    verdict = "%s 的判讀是%s（%s 個偏多訊號、%s 個偏空訊號）。" % (
        _tf_word_tw(tf), lab, v.get("bull", 0), v.get("bear", 0))
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    parts = [price, verdict]
    if sup:
        parts.append("支撐 " + " / ".join(_fmt_price(p, market) for p in sup))
    if res:
        parts.append("壓力 " + " / ".join(_fmt_price(p, market) for p in res))
    mom = d.get("momentum") or {}
    ind = []
    if mom.get("rsi") is not None:
        ind.append("RSI(14) %.1f" % mom["rsi"])
    if mom.get("macd"):
        ind.append("MACD %s" % _tw_word(mom["macd"]))
    if ind:
        parts.append(" · ".join(ind))
    low = (message or "").lower()
    wants = [name for name, words in INTENT_WORDS_TW if any(w in low for w in words)]
    if "news" in wants and ctx.get("news"):
        parts.append(_b_news(ctx, base, market))
    return "\n".join(parts)


def _b_news_es(ctx, base, market):
    news = ctx.get("news") or []
    if not news:
        return "No hay noticias recientes."
    out = ["📰 Últimas noticias"]
    for it in news[:4]:
        out.append("· [%s] %s" % (it.get("s"), it.get("t")))
    return "\n".join(out)


def _builtin_answer_es(message, ctx, market, tf, extra_market):
    """제미나이를 못 쓸 때 내는 스페인어 요약 — 가격·판단·지지저항·지표."""
    d = ctx.get("brief") or {}
    q = ctx.get("quote") or {}
    base = base_of(market)
    lead = ""
    ed = ctx.get("extra") or {}
    if extra_market and ed.get("verdict"):
        lead = "En lugar de %s, miro %s (%s).\n" % (market, ed.get("market"), _es_name(ed.get("market")))
        d = ed
        q = None
        market = ed.get("market")
        base = base_of(market)
    low = (message or "").lower()
    wants = [name for name, words in INTENT_WORDS_ES if any(w in low for w in words)]
    if "help" in wants and not d.get("verdict"):
        return lead + "Puedo resumir el gráfico actual (tendencia, RSI/MACD, soportes y resistencias), buscar monedas en sobreventa o contar las últimas noticias. Pregúntame por ejemplo «¿cómo va BTC?» o «dibuja soportes y resistencias»."
    if "news" in wants:
        return lead + _b_news_es(ctx, base, market)
    if not d or not d.get("verdict"):
        return lead + "No pude calcular los indicadores del gráfico ahora (retraso del mercado). Vuelve a preguntar en un momento."
    price = "%s (%s): %s %s" % (_es_name(market), market, _fmt_price(d.get("price"), market), _unit_of_es(market))
    if q and q.get("r") is not None:
        price += ", %s frente al cierre anterior" % _pct_text(q["r"])
        if q.get("v"):
            price += ", volumen %s" % _compact(q["v"])
    price += "."
    if "kimp" in wants:
        if is_crypto(market):
            kt = d.get("kimpText") or "No se pudo calcular el premium kimchi."
        else:
            kt = "El premium kimchi solo aplica a criptomonedas; no hay para acciones ni índices."
        return lead + price + "\n" + kt
    v = d.get("verdict") or {}
    lab = {"강세": "alcista", "약세": "bajista"}.get(v.get("label") or "", "neutral")
    verdict = "En %s la lectura es %s (%s señales alcistas frente a %s bajistas)." % (
        _tf_word_es(tf), lab, v.get("bull", 0), v.get("bear", 0))
    lv = d.get("levels") or {}
    sup = [c.get("p") for c in (lv.get("supports") or [])][:2]
    res = [c.get("p") for c in (lv.get("resistances") or [])][:2]
    parts = [price, verdict]
    if "levels" in wants or "entry" in wants or "indicator" in wants or not wants:
        if sup:
            parts.append("Soporte " + " / ".join(_fmt_price(p, market) for p in sup))
        if res:
            parts.append("Resistencia " + " / ".join(_fmt_price(p, market) for p in res))
    mom = d.get("momentum") or {}
    ind = []
    if mom.get("rsi") is not None:
        ind.append("RSI(14) %.1f" % mom["rsi"])
    if mom.get("macd"):
        ind.append("MACD %s" % _es_word(mom["macd"]))
    if ind:
        parts.append(" · ".join(ind))
    return lead + "\n".join(parts)


# ── 제미나이 호출 ──────────────────────────────────────────────────
def _gemini_body(ctx_text, message, history, lang="ko", thinking=True):
    """요청 본문. Gemini 3 Flash 는 기본 thinkingLevel 이 medium 이라 8.6초 예산에 늦어지므로
    low 로 낮춘다(모델이 thinkingConfig 를 거부해 400 이면 thinking 없이 재시도한다)."""
    contents = []
    for item in history if isinstance(history, list) else []:
        if not isinstance(item, dict):
            continue
        role = "model" if str(item.get("role") or "").lower() in ("assistant", "ai", "model") else "user"
        text = str(item.get("text") or item.get("content") or "").strip()[:HIST_CHARS]
        if not text:
            continue
        if not contents and role == "model":
            continue
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += "\n" + text
        else:
            contents.append({"role": role, "parts": [{"text": text}]})
    contents = contents[-HIST_MAX:]
    while contents and contents[0]["role"] == "model":
        contents.pop(0)
    contents.append({"role": "user", "parts": [{"text": message}]})
    gen = {"temperature": 0.7, "topP": 0.95, "maxOutputTokens": 1800}
    if thinking:
        # thinking 토큰도 maxOutputTokens 에 포함되므로 넉넉히 둔다.
        gen["thinkingConfig"] = {"thinkingLevel": "low"}
    return {
        "systemInstruction": {"parts": [{"text": (GEMINI_SYSTEM_TW if lang == "tw" else (GEMINI_SYSTEM_ES if lang == "es" else (GEMINI_SYSTEM_JA if lang == "ja" else (GEMINI_SYSTEM_EN if lang == "en" else GEMINI_SYSTEM)))) + "\n\n" + ctx_text}]},
        "contents": contents,
        "generationConfig": gen,
    }


def _gemini_text(res):
    try:
        data = res.json()
    except Exception:  # noqa: BLE001
        return ""
    cands = data.get("candidates") or []
    if not cands:
        return ""
    parts = ((cands[0] or {}).get("content") or {}).get("parts") or []
    out = []
    for part in parts:
        if not isinstance(part, dict) or part.get("thought"):
            continue
        txt = part.get("text")
        if txt:
            out.append(txt)
    return "\n".join(out).strip()


def _gemini_error(res):
    try:
        err = (res.json() or {}).get("error") or {}
        return str(err.get("status") or ""), str(err.get("message") or "")
    except Exception:  # noqa: BLE001
        return "", ""


def _gemini_rank(name):
    """자동 탐색 결과 정렬용. lite·preview 는 뒤로, 높은 버전을 앞으로."""
    ver = re.findall(r"(\d+)\.(\d+)", name)
    major, minor = (int(ver[0][0]), int(ver[0][1])) if ver else (0, 0)
    return (1 if "-lite" in name else 0, 1 if "preview" in name else 0, -major, -minor, len(name))


def _gemini_discover(api_key, deadline, exclude=()):
    """목록 API(GET /v1beta/models)로 generateContent 를 받는 최신 flash 모델을 찾는다.
    결과는 1시간 재사용하고, 키는 헤더로만 보내며 어떤 값도 응답·로그·플레이로 내보내지 않는다."""
    now = time.time()
    cached = tuple(_GEMINI_DISCOVERED.get("models") or ())
    if cached and now - float(_GEMINI_DISCOVERED.get("ts") or 0) < GEMINI_DISCOVER_TTL:
        return tuple(m for m in cached if m not in exclude)
    if deadline - now < 1.5:
        return ()
    try:
        res = requests.get(
            GEMINI_LIST_URL,
            headers={"x-goog-api-key": api_key},
            params={"pageSize": 200},
            timeout=min(3.0, max(1.0, deadline - now)),
        )
    except Exception:  # noqa: BLE001
        return ()
    if res.status_code != 200:
        return ()
    try:
        rows = (res.json() or {}).get("models") or []
    except Exception:  # noqa: BLE001
        return ()
    found = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        if name.startswith("models/"):
            name = name[len("models/"):]
        low = name.lower()
        if not name or "flash" not in low:
            continue
        if "generateContent" not in (row.get("supportedGenerationMethods") or []):
            continue
        if any(part in low for part in GEMINI_SKIP_PARTS):
            continue
        found.append(name)
    found = sorted(dict.fromkeys(found), key=_gemini_rank)[:4]
    _GEMINI_DISCOVERED["ts"] = now
    _GEMINI_DISCOVERED["models"] = tuple(found)
    return tuple(m for m in found if m not in exclude)


def _gemini_try(api_key, model, body, body_fast, deadline, trace=None):
    """모델 하나 호출. 반환: (텍스트|None, 오류코드|None, 중단여부).
    thinkingConfig 가 들어 있으면 400(미지원) 이거나 timeout 일 때 thinking 없이(body_fast) 한 번 더 시도한다.
    호출 하나에 최대 GEMINI_TRY_TIMEOUT(10초)만 기다리고, 남은 예산이 짧으면 그 안에서 끊는다.
    trace 를 주면 시도마다 (모델, 걸린 초, 결과)를 쌓는다(키는 담지 않는다)."""
    payload = body

    def _rec(t0, err, ok=False):
        if trace is not None:
            trace.append({"m": model, "s": round(time.time() - t0, 2), "r": "ok" if ok else (err or "ok")})

    for attempt in (0, 1):
        left = deadline - time.time()
        if left < 1.2:
            return None, "timeout", False
        t0 = time.time()
        has_thinking = "thinkingConfig" in (payload.get("generationConfig") or {})
        try:
            res = requests.post(
                GEMINI_URL % model,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=min(GEMINI_TRY_TIMEOUT, max(1.2, left)),
            )
        except requests.exceptions.Timeout:
            _rec(t0, "timeout")
            # thinking 때문에 늦었을 수 있다 — 남은 시간이 있으면 thinking 없이 빠른 본문으로 한 번 더.
            if attempt == 0 and has_thinking:
                payload = body_fast
                continue
            return None, "timeout", False
        except Exception:  # noqa: BLE001
            _rec(t0, "network")
            return None, "network", False

        if res.status_code == 200:
            text = _gemini_text(res)
            if text:
                _rec(t0, None, ok=True)
                return text, None, False
            try:
                reason = ((res.json().get("candidates") or [{}])[0] or {}).get("finishReason") or ""
            except Exception:  # noqa: BLE001
                reason = ""
            err = "blocked" if reason in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST") else "empty"
            _rec(t0, err + ("/" + reason if reason and err == "empty" else ""))
            return None, err, False

        code, msg = _gemini_error(res)
        low = (code + " " + msg).lower()
        if res.status_code == 429 or code == "RESOURCE_EXHAUSTED":
            _rec(t0, "quota")
            return None, "quota", False     # 다른 모델은 한도가 따로일 수 있어 다음 후보로
        if res.status_code in (401, 403) or "api key" in low or "api_key_invalid" in low or "unauthenticated" in low:
            _rec(t0, "bad_key")
            return None, "bad_key", True    # 키 문제는 다른 모델도 같다
        if res.status_code == 404 or code == "NOT_FOUND" or "not found" in low:
            _rec(t0, "no_model")
            return None, "no_model", False
        if res.status_code == 400:
            if attempt == 0 and has_thinking:
                _rec(t0, "bad_request(thinkingConfig 빼고 재시도)")
                payload = body_fast      # thinkingConfig 미지원 모델 → 없이 재시도
                continue
            _rec(t0, "bad_request")
            return None, "bad_request", False
        _rec(t0, "unavailable(%s)" % (code or res.status_code))
        return None, "unavailable", False
    return None, "bad_request", False


def _gemini_answer(api_key, ctx_text, message, history, deadline, lang="ko", trace=None):
    """반환: (답변 텍스트|None, 쓴 모델, 오류코드|None). api_key 는 절대 밖으로 내보내지 않는다.

    1순위 모델이 UNAVAILABLE(503)·quota(429)·no_model(404)·timeout 이어도 남은 예산 안에서
    2·3순위 후보를 차례로 시도한다(키 오류 bad_key 만 즉시 중단)."""
    body = _gemini_body(ctx_text, message, history, lang, thinking=True)
    body_fast = _gemini_body(ctx_text, message, history, lang, thinking=False)
    err = "unavailable"
    used = GEMINI_MODELS[0]
    models = list(GEMINI_MODELS)
    seen = set()
    discovered = False
    idx = 0
    while idx < len(models):
        model = models[idx]
        idx += 1
        if model in seen:
            continue
        seen.add(model)
        used = model
        if deadline - time.time() < 1.2:
            err = "timeout"
            break
        text, err, stop = _gemini_try(api_key, model, body, body_fast, deadline, trace)
        if text:
            return text, model, None
        if stop:
            return None, model, err
        # 후보가 모두 404 면 목록 API 로 최신 flash 모델을 찾아 한 번 더 시도한다.
        if err == "no_model" and not discovered and idx >= len(models):
            discovered = True
            models.extend(_gemini_discover(api_key, deadline, exclude=seen))
    return None, used, err


# ── AI 차트 작도 ─────────────────────────────────────────────────
# 사용자가 "차트에 지지·저항 그려줘" 처럼 요청하면 답변과 함께 actions 를 돌려주고,
# 프론트엔드가 그 값을 그리기 도형(hline / rr)으로 차트에 올린다.
# 한국어·영어·일본어 모두에서 작도 요청을 알아본다(실제 트레이더가 쓰는 말 위주).
DRAW_LEVEL_WORDS = ("지지", "저항", "레벨", "수평선", "라인", "support", "resistance", "resist", "level",
                    "サポート", "レジスタンス", "支持", "抵抗", "水平線", "ライン",
                    "支撐", "支撐位", "壓力", "壓力位", "關卡", "水平線", "趨勢線",
                    "soporte", "resistencia", "nivel", "línea", "linea", "horizontal",
                    "línea de tendencia", "linea de tendencia")
DRAW_RR_WORDS = ("진입", "손절", "익절", "손익비", "목표가", "포지션", "r:r", "rr", "롱", "숏",
                 "entry", "stop", "target", "profit", "long", "short", "risk reward", "r/r",
                 "エントリー", "損切り", "利確", "目標", "ポジション", "ロング", "ショート",
                 "リスクリワード", "逆指値",
                 "進場", "停損", "止損", "目標", "目標價", "做多", "做空", "風險報酬", "盈虧比",
                 "entrada", "stop", "objetivo", "meta", "posición", "posicion", "largo", "corto",
                 "riesgo beneficio", "riesgo-beneficio", "r:r")
DRAW_ACT_WORDS = ("그려", "그리", "그어", "작도", "찍어", "표시해", "표시 해", "표시하", "칠해",
                  "draw", "plot", "mark", "show me", "描いて", "描く", "引いて", "引く", "書いて",
                  "表示して", "描画", "チャートに",
                  "畫", "畫線", "畫出", "標示", "顯示", "標記", "幫我畫",
                  "dibuja", "dibujar", "dibújame", "traza", "trazar", "marca", "muestra", "muéstrame",
                  "muestrame", "enseña", "señala", "pinta")
DRAW_LEVEL_COLORS = ("#089981", "#26a69a", "#f23645", "#ff5252")
# 엘리어트를 말하는 말 — 이름을 직접 부르면 작도 요청으로, '파동'처럼 흐릿한 말은
# 묻는 말(그려·작도·보여·셈·분석…)과 함께일 때만 작도 요청으로 본다.
ELLIOTT_STRONG_WORDS = ("엘리어트", "엘리엇", "elliott", "エリオット", "艾略特", "艾略特波浪")
ELLIOTT_SOFT_WORDS = ("파동", "임펄스", "조정파", "impulse", "wave", "波動", "インパルス",
                      "波浪", "衝擊波", "修正波",
                      "onda", "ondas", "impulso", "corrección", "correccion")
ELLIOTT_ASK_WORDS = ("그려", "그리", "그어", "작도", "표시", "보여", "셈", "count", "분석", "어때",
                     "draw", "plot", "mark", "show", "analy", "描いて", "表示", "数え", "分析",
                     "畫", "標示", "顯示", "算", "數", "怎麼看",
                     "dibuja", "muestra", "cuenta", "cuéntame", "analiza", "cómo", "como")


# ── 엘리어트 파동: ZigZag 변곡점 · 3대 절대 법칙 · 피보나치 비율 ──────────────
# 작도 도구(elliott5 / elliott3)와 AI 참고 스케치가 같은 수학을 쓴다. 화면(index.html)의
# 실시간 검증도 같은 식을 쓴다 — 한쪽을 고치면 다른 쪽도 함께 고친다.
#   ① 2파는 0점을 넘지 않는다            상승: p2 > p0 / 하락: p2 < p0
#   ② 3파는 1파·5파보다 짧을 수 없다      |p3-p2| < |p1-p0| 그리고 < |p5-p4| 이면 위반
#   ③ 4파는 1파의 영역에 겹치지 않는다    상승: p4 > p1 / 하락: p4 < p1
ELLIOTT_SWING_PCT = 0.0035      # ZigZag 최소 변동폭(가격 대비) — 이보다 작은 흔들림은 스윙이 아니다
ELLIOTT_MAX_PIVOTS = 90         # 후보를 찾을 때 쓰는 최근 변곡점 수
ELLIOTT_FIB_LEVELS = (0.236, 0.382, 0.5, 0.618, 0.786, 1.0, 1.272, 1.618, 2.0, 2.618)
ELLIOTT_CIRCLED = {1: "①", 2: "②", 3: "③", 4: "④", 5: "⑤"}
ELLIOTT_ABC = {1: "Ⓐ", 2: "Ⓑ", 3: "Ⓒ"}


def elliott_dir(p0, p1):
    """1파 방향으로 임펄스 방향을 정한다: p1 > p0 이면 상승, 작으면 하락."""
    a, b = _num(p0), _num(p1)
    if a is None or b is None or a == b:
        return "flat"
    return "up" if b > a else "down"


def fib_label(ratio):
    """측정 비율을 피보나치 표준값에 붙여 이름을 준다(0.617 → '0.618', 1.63 → '1.618').

    표준값에서 5% 안이면 그 표준값, 아니면 실제 비율을 소수 셋째 자리까지 쓴다.
    """
    r = _num(ratio)
    if r is None or r != r:
        return ""
    best, gap = None, None
    for lv in ELLIOTT_FIB_LEVELS:
        d = abs(r - lv)
        score = min(d, d / lv)
        if gap is None or score < gap:
            best, gap = lv, score
    if best is not None and gap is not None and gap <= 0.05:
        return "%.3f" % best
    return "%.3f" % r


def zigzag_swings(rows, pct=ELLIOTT_SWING_PCT):
    """종가 ZigZag 변곡점 — [{'i': 봉 index, 'p': 가격, 'k': 'H'|'L'}], 고점·저점이 번갈아 나온다.

    rows 는 [시각, 시, 고, 저, 종, 거래량] 오름차순. 첫 점은 첫 변곡점의 반대편 극값(0점)이다.
    마지막 점은 아직 확정되지 않은 진행 중 스윙의 극값일 수 있다.
    """
    rows = rows or []
    n = len(rows)
    if n < 3:
        return []
    closes = []
    for r in rows:
        c = _num(r[4])
        if c is None or c <= 0:
            return []
        closes.append(float(c))
    thr = max(1e-6, abs(float(pct or ELLIOTT_SWING_PCT)))
    out = []
    direction = 0          # 0 모름 · 1 상승 · -1 하락
    ext_i, ext_p = 0, closes[0]
    for i in range(1, n):
        p = closes[i]
        if direction == 0:
            if p >= closes[0] * (1 + thr):
                direction, ext_i, ext_p = 1, i, p
            elif p <= closes[0] * (1 - thr):
                direction, ext_i, ext_p = -1, i, p
            continue
        if direction > 0:
            if p > ext_p:
                ext_i, ext_p = i, p
            elif p <= ext_p * (1 - thr):
                out.append({"i": ext_i, "p": ext_p, "k": "H"})
                direction, ext_i, ext_p = -1, i, p
        else:
            if p < ext_p:
                ext_i, ext_p = i, p
            elif p >= ext_p * (1 + thr):
                out.append({"i": ext_i, "p": ext_p, "k": "L"})
                direction, ext_i, ext_p = 1, i, p
    if direction != 0:                      # 진행 중인 마지막 스윙
        out.append({"i": ext_i, "p": ext_p, "k": "H" if direction > 0 else "L"})
    if not out:
        return []
    # 첫 변곡점 앞의 출발점(0점). 없으면 파동을 셀 수 없다.
    if out[0]["i"] > 0:
        seg = closes[:out[0]["i"] + 1]
        if out[0]["k"] == "H":                 # 첫 변곡점이 고점이면 그 전 최저가 0점
            j = min(range(len(seg)), key=lambda x: seg[x])
            out.insert(0, {"i": j, "p": closes[j], "k": "L"})
        else:
            j = max(range(len(seg)), key=lambda x: seg[x])
            out.insert(0, {"i": j, "p": closes[j], "k": "H"})
    return out


def elliott5_check(points):
    """0-1-2-3-4-5 여섯 가격을 3대 절대 법칙으로 검증하고 피보나치 비율을 잰다.

    반환: {'ready', 'ok', 'dir', 'violations': [{'rule','waves','ko','en','ja'}], 'fib': [...]}
    """
    p = [_num(v) for v in (points or [])]
    out = {"ready": False, "ok": False, "dir": "flat", "violations": [], "fib": []}
    if len(p) < 6 or any(v is None for v in p):
        return out
    out["ready"] = True
    d = elliott_dir(p[0], p[1])
    out["dir"] = d
    v = out["violations"]
    if d == "flat":
        v.append({"rule": "flat", "waves": [1],
                  "ko": "1파 길이가 0", "en": "Wave 1 has no length", "ja": "第1波の長さが0"})
        return out
    up = d == "up"
    if (up and p[2] <= p[0]) or ((not up) and p[2] >= p[0]):
        v.append({"rule": "w2_break", "waves": [2],
                  "ko": "2파가 0점을 이탈", "en": "Wave 2 broke the origin", "ja": "第2波が起点を超えた"})
    l1, l3, l5 = abs(p[1] - p[0]), abs(p[3] - p[2]), abs(p[5] - p[4])
    if l3 < l1 and l3 < l5:
        v.append({"rule": "w3_shortest", "waves": [3],
                  "ko": "3파가 가장 짧음", "en": "Wave 3 is the shortest", "ja": "第3波が最短"})
    if (up and p[4] <= p[1]) or ((not up) and p[4] >= p[1]):
        v.append({"rule": "w14_overlap", "waves": [1, 4],
                  "ko": "1·4파 겹침", "en": "Wave 1 and 4 overlap", "ja": "第1波と第4波が重なる"})
    out["fib"] = elliott5_fib(p)
    out["ok"] = not v
    return out


def elliott5_fib(p):
    """임펄스 파동의 피보나치 비율 라벨 — Ⓐ 없이 ② 0.618 · ③ 1.618 · ④ 0.382 · ⑤ 1.000."""
    l1 = abs(p[1] - p[0])
    l3 = abs(p[3] - p[2])
    out = []

    def add(wave, num, den):
        mark = "%s %s" % (ELLIOTT_CIRCLED.get(wave, ""), "")
        if not den or den <= 0 or num is None:
            out.append({"wave": wave, "ratio": None, "label": "", "text": mark.strip() + " —"})
            return
        r = abs(num) / den
        lab = fib_label(r)
        out.append({"wave": wave, "ratio": round(r, 4), "label": lab,
                    "text": mark.strip() + " " + lab})

    add(2, p[1] - p[2], l1)        # 2파 되돌림 / 1파
    add(3, p[3] - p[2], l1)        # 3파 확장 / 1파
    add(4, p[3] - p[4], l3)        # 4파 되돌림 / 3파
    add(5, p[5] - p[4], l1)        # 5파 확장 / 1파
    return out


def elliott3_check(points):
    """0-A-B-C 조정 파동 — B/A 되돌림과 C/A 확장을 잰다(B가 0점을 넘으면 위반)."""
    p = [_num(v) for v in (points or [])]
    out = {"ready": False, "ok": False, "dir": "flat", "violations": [], "fib": []}
    if len(p) < 4 or any(v is None for v in p):
        return out
    out["ready"] = True
    d = elliott_dir(p[0], p[1])
    out["dir"] = d
    la = abs(p[1] - p[0])
    v = out["violations"]
    if d == "flat" or not la:
        v.append({"rule": "flat", "waves": [1],
                  "ko": "A파 길이가 0", "en": "Wave A has no length", "ja": "A波の長さが0"})
        return out
    up = d == "up"
    if (up and p[2] <= p[0]) or ((not up) and p[2] >= p[0]):
        v.append({"rule": "b_break", "waves": [2],
                  "ko": "B파가 0점을 이탈", "en": "Wave B broke the origin", "ja": "B波が起点を超えた"})
    rb = abs(p[1] - p[2]) / la
    rc = abs(p[3] - p[2]) / la
    lb = fib_label(rb)
    lc = fib_label(rc)
    out["fib"] = [
        {"wave": "B", "ratio": round(rb, 4), "label": lb, "text": "Ⓑ " + lb},
        {"wave": "C", "ratio": round(rc, 4), "label": lc, "text": "Ⓒ " + lc},
    ]
    out["ok"] = not v
    return out


def elliott5_candidates(pivots):
    """스윙 목록에서 3대 법칙을 통과하는 임펄스 5파 후보들(최근 것부터)."""
    piv = pivots or []
    out = []
    for i in range(len(piv) - 6, -1, -1):
        w = piv[i:i + 6]
        vals = [x["p"] for x in w]
        chk = elliott5_check(vals)
        if not chk.get("ready") or not chk["ok"]:
            continue
        d = chk["dir"]
        l1, l3, l5 = abs(vals[1] - vals[0]), abs(vals[3] - vals[2]), abs(vals[5] - vals[4])
        if not l1 or not l3 or l5 <= 0:
            continue
        if l3 < l1 * 0.382:                 # 3파가 1파의 38.2%도 안 되면 임펄스로 보기 어렵다
            continue
        beyond = (vals[3] > vals[1]) if d == "up" else (vals[3] < vals[1])
        w2 = abs(vals[1] - vals[2]) / l1
        w3 = l3 / l1
        w5 = l5 / l1
        score = 1.0
        if beyond:
            score += 1.5                     # 3파가 1파를 넘어서야 임펄스다
        if 0.236 <= w2 <= 0.886:
            score += 0.6
        if 1.0 <= w3 <= 2.618:
            score += 0.8
        if 0.382 <= w5 <= 1.618:
            score += 0.4
        out.append({"i": i, "pts": w, "vals": vals, "check": chk, "score": round(score, 3)})
    return _elliott_recent_first(out)


def _elliott_recent_first(cands):
    """최근 스윙 안에서 끝나는 후보를 앞으로 — 며칠 전 모양보다 지금 차트의 파동이 먼저다.

    최근 4개 창 안에 끝나는 후보 중 점수가 가장 높은 것을 맨 앞에 두고, 나머지는 점수 순.
    """
    if not cands:
        return []
    end_max = max(c["i"] for c in cands)
    best = None
    for c in cands:
        if c["i"] < end_max - 3:
            continue
        if best is None or (c["score"], c["i"]) > (best["score"], best["i"]):
            best = c
    if best is None:
        best = cands[0]
    return [best] + [c for c in cands if c is not best]


def elliott3_candidates(pivots):
    """스윙 목록에서 조정 ABC 후보들(최근 것부터)."""
    piv = pivots or []
    out = []
    for i in range(len(piv) - 4, -1, -1):
        w = piv[i:i + 4]
        vals = [x["p"] for x in w]
        chk = elliott3_check(vals)
        if not chk.get("ready") or not chk["ok"]:
            continue
        d = chk["dir"]
        la, lb, lc = abs(vals[1] - vals[0]), abs(vals[2] - vals[1]), abs(vals[3] - vals[2])
        if not la or lb <= 0 or lc <= 0:
            continue
        extend = (vals[3] > vals[1]) if d == "up" else (vals[3] < vals[1])
        rb = lb / la
        rc = lc / la
        score = 1.0
        if extend:
            score += 1.0                     # C가 A를 넘어야 지그재그 조정이다
        if 0.236 <= rb <= 0.886:
            score += 0.6
        if 0.618 <= rc <= 1.618:
            score += 0.6
        out.append({"i": i, "pts": w, "vals": vals, "check": chk, "score": round(score, 3)})
    return _elliott_recent_first(out)


ELLIOTT_SCENARIO_MARK = {"main": "①", "alt": "②"}


def _elliott_words(lang, key):
    """엘리어트 안내 문구(ko/en/ja/tw)."""
    table = {
        "impulse": {"ko": "임펄스 5파", "en": "impulse 5-wave", "ja": "インパルス5波", "tw": "衝擊 5 波", "es": "impulso de 5 ondas"},
        "corrective": {"ko": "조정 ABC", "en": "ABC correction", "ja": "修正ABC波", "tw": "修正 ABC 波", "es": "corrección ABC"},
        "up": {"ko": "상승", "en": "upward", "ja": "上昇", "tw": "上升", "es": "alcista"},
        "down": {"ko": "하락", "en": "downward", "ja": "下落", "tw": "下跌", "es": "bajista"},
        "main": {"ko": "주 시나리오", "en": "main scenario", "ja": "メインシナリオ", "tw": "主要情境", "es": "escenario principal"},
        "alt": {"ko": "대체 시나리오", "en": "alternate scenario", "ja": "代替シナリオ", "tw": "替代情境", "es": "escenario alternativo"},
    }
    return (table.get(key) or {}).get(lang) or (table.get(key) or {}).get("ko") or ""


def _elliott_tag(lang, scenario, kind):
    """도형에 붙는 짧은 이름 — '주 임펄스' / '대체 ABC' 처럼 어느 시나리오인지 한눈에."""
    table = {
        ("main", "impulse"): {"ko": "주 임펄스", "en": "Main impulse", "ja": "メイン・インパルス", "tw": "主要衝擊", "es": "Impulso principal"},
        ("main", "corrective"): {"ko": "주 조정", "en": "Main ABC", "ja": "メイン修正", "tw": "主要修正", "es": "ABC principal"},
        ("alt", "impulse"): {"ko": "대체 임펄스", "en": "Alt impulse", "ja": "代替インパルス", "tw": "替代衝擊", "es": "Impulso alternativo"},
        ("alt", "corrective"): {"ko": "대체 ABC", "en": "Alt ABC", "ja": "代替ABC", "tw": "替代 ABC", "es": "ABC alternativo"},
    }
    row = table.get((scenario, kind)) or {}
    return row.get(lang) or row.get("ko") or ""


def _elliott_pool(pivots):
    """스윙에서 나온 모든 유효 후보 — [(kind, cand)] . 임펄스는 3대 법칙, 조정은 B 미이탈을 통과한 것만."""
    out = []
    for kind, cands in (("impulse", elliott5_candidates(pivots)),
                        ("corrective", elliott3_candidates(pivots))):
        for c in cands:
            out.append((kind, c))
    return out


def elliott_alt_pick(pivots, main_kind, main_cand):
    """주 시나리오와 다른 관점의 후보 하나(대체 시나리오). 없으면 (None, None).

    주 시나리오와 같은 창은 같은 시나리오이므로 빼고, 방향이 반대인 후보에 가장 큰 점수를,
    파동 유형(임펄스 ↔ 조정)이 다른 후보에 그다음 점수를 더한다. 출발점·끝점이 겹치는 후보는
    같은 스윙을 다시 센 것에 가까우므로 감점한다. 모두 3대 법칙(또는 ABC 규칙)을 통과한 객관적 후보다.
    """
    if not main_cand:
        return None, None
    main_pts = main_cand.get("pts") or [{}]
    main_vals = [round(float(v), 8) for v in (main_cand.get("vals") or [])]
    main_start = int(main_pts[0].get("i") or 0)
    main_end = int(main_pts[-1].get("i") or 0)
    main_dir = (main_cand.get("check") or {}).get("dir")
    best, best_key = (None, None), None
    for kind, cand in _elliott_pool(pivots):
        vals = [round(float(v), 8) for v in (cand.get("vals") or [])]
        if kind == main_kind and cand.get("i") == main_cand.get("i"):
            continue                                   # 같은 창 = 같은 시나리오
        if len(vals) == len(main_vals) and vals == main_vals:
            continue                                   # 같은 점들 = 같은 시나리오
        pts = cand.get("pts") or [{}]
        start = int(pts[0].get("i") or 0)
        end = int(pts[-1].get("i") or 0)
        if start == main_start and end == main_end:
            continue                                   # 시작·끝이 모두 겹치면 다른 셈으로 보기 어렵다
        score = float(cand.get("score") or 0)
        d = (cand.get("check") or {}).get("dir")
        if d != main_dir:
            score += 2.5                                # 방향이 반대인 관점을 먼저 본다
        if kind != main_kind:
            score += 1.0                                # 파동 유형이 다르면 다른 셈이다
        if start == main_start:
            score -= 1.2
        if end == main_end:
            score -= 0.6
        # 주 시나리오보다 한참 전에 끝난 셈은 '지금 차트의 다른 관점'으로 보기 어렵다 —
        # 몇 봉 전에 끝났는지에 따라 조금씩 깎되(0.02점/봉), 최대 2.2점까지만 깎는다.
        score -= min(2.2, 0.02 * max(0, main_end - end))
        key = (round(score, 4), int(cand.get("i") or 0))
        if best_key is None or key > best_key:
            best, best_key = (kind, cand), key
    return best


def _elliott_scene_obj(rows, market, tf, lang, scenario, kind, cand):
    """후보 하나를 화면·답변이 함께 쓰는 장면(scene)으로 만든다.

    scenario 는 'main'(주 시나리오) 또는 'alt'(대체 시나리오). 파동은 매매 신호가 아니라
    '법칙을 통과한 객관적 후보'이며, 무효화 기준 가격을 함께 준다.
    """
    vals = cand["vals"]
    pts = cand["pts"]
    points = []
    for k in range(len(vals)):
        bi = int(pts[k].get("i") or 0)
        bi = max(0, min(bi, len(rows) - 1))
        points.append({"t": int(rows[bi][0]), "p": _px_round(vals[k], market)})
    d = cand["check"]["dir"]
    origin = _px_round(vals[0], market)
    mark = ELLIOTT_SCENARIO_MARK.get(scenario, "")
    name = _elliott_words(lang, scenario)
    dirw = _elliott_words(lang, d)
    if kind == "impulse":
        label = {
            "ko": "%s %s · AI 참고 %s 임펄스 5파 0-1-2-3-4-5" % (mark, name, dirw),
            "en": "%s %s · AI reference %s impulse 5-wave 0-1-2-3-4-5" % (mark, name, dirw),
            "ja": "%s %s · AI参考 %sインパルス5波 0-1-2-3-4-5" % (mark, name, dirw),
            "tw": "%s %s · AI 參考 %s衝擊 5 波 0-1-2-3-4-5" % (mark, name, dirw),
            "es": "%s %s · referencia IA %s impulso de 5 ondas 0-1-2-3-4-5" % (mark, name, dirw),
        }.get(lang)
    else:
        label = {
            "ko": "%s %s · AI 참고 %s 조정 0-A-B-C" % (mark, name, dirw),
            "en": "%s %s · AI reference %s ABC correction" % (mark, name, dirw),
            "ja": "%s %s · AI参考 %s修正 0-A-B-C" % (mark, name, dirw),
            "tw": "%s %s · AI 參考 %s修正 0-A-B-C" % (mark, name, dirw),
            "es": "%s %s · referencia IA %s corrección ABC 0-A-B-C" % (mark, name, dirw),
        }.get(lang)
    fib_text = " · ".join(f["text"] for f in cand["check"]["fib"] if f.get("label"))
    price_txt = _fmt_price(origin, market)
    return {
        "market": market,
        "tf": tf,
        "scenario": scenario,
        "mark": mark,
        "tag": _elliott_tag(lang, scenario, kind),
        "kind": kind,
        "dir": d,
        "points": points,
        "label": label,
        "fib": cand["check"]["fib"],
        "fibText": fib_text,
        "violations": cand["check"]["violations"],
        "invalidate": origin,
        "score": cand["score"],
        "swings": 0,          # _elliott_scenes 가 실제 변곡점 수로 채운다
        "invalidateText": {
            "ko": "%s 무효화 기준 %s — 0점을 벗어나면 이 파동 셈은 무효" % (mark, price_txt),
            "en": "%s Invalidation %s — the count is void beyond the origin" % (mark, price_txt),
            "ja": "%s 無効化 %s — 起点を超えるとこの波の数え方は無効" % (mark, price_txt),
            "tw": "%s 失效基準 %s — 超過起點這個波數就算失效" % (mark, price_txt),
            "es": "%s Invalidación %s — si el precio supera el origen, este conteo deja de valer" % (mark, price_txt),
        }.get(lang),
    }


def _elliott_scenes(market, tf, lang="ko", count=200):
    """현재 캔들의 ZigZag 변곡점으로 주 시나리오 1개 + 대체 시나리오 1개를 만든다.

    반환: (scenes, why). scenes 는 [main] 또는 [main, alt] — 대체 시나리오는 주 시나리오와
    겹치지 않는 유효 후보 중 점수가 가장 높은 것 하나다. 둘 다 3대 법칙(또는 ABC 규칙)을 통과한다.
    """
    rows = _analysis_candles(market, tf, count)
    if len(rows) < 40:
        return None, {
            "ko": "봉이 모자라 파동을 셀 수 없어요. 더 긴 봉으로 바꿔 보세요.",
            "en": "Not enough candles to count waves — try a longer timeframe.",
            "ja": "足が足りず波を数えられません。より長い時間足に切り替えてください。",
            "tw": "K線不夠，無法數波。請換成更長的週期。",
            "es": "No hay velas suficientes para contar ondas — prueba con una temporalidad más larga.",
        }.get(lang, "봉이 모자라 파동을 셀 수 없어요.")
    pivots = zigzag_swings(rows)[-ELLIOTT_MAX_PIVOTS:]
    best5 = elliott5_candidates(pivots)
    best3 = elliott3_candidates(pivots)
    kind = None
    cand = None
    if best5 and (not best3 or best5[0]["score"] >= best3[0]["score"]):
        kind, cand = "impulse", best5[0]
    elif best3:
        kind, cand = "corrective", best3[0]
    if cand is None:
        return None, {
            "ko": "지금 스윙에서는 3대 법칙을 통과하는 파동 후보를 찾지 못했어요. 차트에 직접 점을 찍어 작도해 보세요(도구 ⋯ → 🌊 엘리어트 5파).",
            "en": "No wave candidate passes the three rules right now. Draw one yourself (Tools ⋯ → 🌊 Elliott 5-wave).",
            "ja": "いまのスイングでは3つの規則を通過する波の候補がありません。ご自身で描いてみてください（ツール ⋯ → 🌊 エリオット5波）。",
            "tw": "目前的波段找不到符合三大規則的波候選。可以在圖表上自己點出波（工具 ⋯ → 🌊 艾略特5波）。",
            "es": "Ahora mismo ningún candidato de ondas cumple las tres reglas. Puedes dibujarlo tú mismo (Herramientas ⋯ → 🌊 Elliott 5 ondas).",
        }.get(lang, "지금 스윙에서는 3대 법칙을 통과하는 파동 후보를 찾지 못했어요.")
    scenes = [_elliott_scene_obj(rows, market, tf, lang, "main", kind, cand)]
    akind, acand = elliott_alt_pick(pivots, kind, cand)
    if acand is not None:
        scenes.append(_elliott_scene_obj(rows, market, tf, lang, "alt", akind, acand))
    for s in scenes:
        s["swings"] = len(pivots)
    return scenes, None


def _elliott_scene(market, tf, lang="ko", count=200):
    """주 시나리오 하나만 필요할 때 쓰는 얇은 껍데기(예전 호출부·테스트 호환)."""
    scenes, why = _elliott_scenes(market, tf, lang, count)
    return (scenes[0] if scenes else None), why


def _as_scene_list(scene):
    """장면 하나(dict)든 목록이든 같은 목록으로 받는다 — 예전 호출부와 새 호출부를 함께 받기."""
    if not scene:
        return []
    if isinstance(scene, dict):
        return [scene]
    return [s for s in scene if isinstance(s, dict)]


def _elliott_actions(scene, lang="ko"):
    """참고 파동을 그리기 도형 actions 로. 프론트가 elliott5/elliott3 로 차트에 올린다.

    도형마다 scenario('main'|'alt')와 짧은 이름(tag)을 실어 보내 화면이 둘을 구분해 그린다.
    """
    acts = []
    for s in _as_scene_list(scene):
        acts.append({
            "type": "elliott5" if s["kind"] == "impulse" else "elliott3",
            "points": s["points"],
            "dir": s["dir"],
            "label": s["label"],
            "note": s.get("invalidateText") or "",
            "scenario": s.get("scenario") or "main",
            "tag": s.get("tag") or "",
            "ai": 1,
        })
    if not acts:
        return [], None
    return acts, None


def _elliott_scenario_para(s, lang="ko"):
    """시나리오 하나의 답변 문단 — 무엇을 어떻게 셌고 무효화 가격이 어디인지."""
    kind = s.get("kind") or "impulse"
    up = s.get("dir") == "up"
    price = _fmt_price(s.get("invalidate"), s.get("market") or "")
    fib = s.get("fibText") or ""
    scen = s.get("scenario") or "main"
    head = {
        "main": {"ko": "🌊 주 시나리오(Main)", "en": "🌊 Main scenario", "ja": "🌊 メインシナリオ",
                 "tw": "🌊 主要情境", "es": "🌊 Escenario principal"},
        "alt": {"ko": "🔄 대체 시나리오(Alt)", "en": "🔄 Alternate scenario", "ja": "🔄 代替シナリオ",
                "tw": "🔄 替代情境", "es": "🔄 Escenario alternativo"},
    }.get(scen, {}).get(lang) or ""
    if lang == "en":
        body = "%s — Reference scenario (a candidate that passes the objective rules): %s %s counted from the recent swing pivots." % (
            head, "an upward" if up else "a downward", _elliott_words(lang, kind))
        rules = {
            "impulse": "It clears all three absolute rules: wave 2 did not break the origin, wave 3 is not the shortest, and waves 1 and 4 do not overlap.",
            "corrective": "Its wave B does not break the origin.",
        }.get(kind, "")
        tail = "Invalidation is the origin at %s — if price leaves it, this count is void." % price
        fab = (" Fibonacci ratios: %s." % fib) if fib else ""
        return body + " " + rules + fab + " " + tail
    if lang == "ja":
        body = "%s — 参考シナリオ（客観的な規則を通過した候補）：直近のスイング転換点から数えた%s%sです。" % (
            head, _elliott_words(lang, s.get("dir")), _elliott_words(lang, kind))
        rules = {
            "impulse": "第2波が起点を超えない・第3波が最短でない・第1波と第4波が重ならない、3つの絶対規則をすべて満たしています。",
            "corrective": "B波が起点を超えていません。",
        }.get(kind, "")
        tail = "無効化の基準価格は起点 %s で、この価格を外れるとこの数え方は無効です。" % price
        fab = (" フィボナッチ比率は %s。" % fib) if fib else ""
        return body + " " + rules + fab + " " + tail
    if lang == "tw":
        body = "%s — 參考情境（通過客觀規則的候選）：從最近的波段轉折點數出的%s%s。" % (
            head, _elliott_words(lang, s.get("dir")), _elliott_words(lang, kind))
        rules = {
            "impulse": "第 2 波未越過起點、第 3 波不是最短、第 1 波與第 4 波不重疊，三大絕對規則全部通過。",
            "corrective": "B 波沒有越過起點。",
        }.get(kind, "")
        tail = "失效基準是起點 %s，價格離開這個價位，這個波數就算失效。" % price
        fab = (" 斐波那契比例：%s。" % fib) if fib else ""
        return body + " " + rules + fab + " " + tail
    if lang == "es":
        body = "%s — escenario de referencia (candidato que pasa las reglas objetivas): %s %s contado desde los últimos giros del swing." % (
            head, "un" if up else "una", _elliott_words(lang, kind))
        rules = {
            "impulse": "Cumple las tres reglas absolutas: la onda 2 no rompió el origen, la onda 3 no es la más corta y las ondas 1 y 4 no se solapan.",
            "corrective": "Su onda B no rompe el origen.",
        }.get(kind, "")
        tail = "La invalidación es el origen en %s: si el precio lo abandona, este conteo deja de valer." % price
        fab = (" Ratios de Fibonacci: %s." % fib) if fib else ""
        return body + " " + rules + fab + " " + tail
    body = "%s — 참고용 시나리오(객관적 법칙 통과 후보): 최근 스윙 변곡점으로 세어 본 %s %s입니다." % (
        head, _elliott_words(lang, s.get("dir")), _elliott_words(lang, kind))
    rules = {
        "impulse": "2파 이탈 없음 · 3파 최단 아님 · 1·4파 겹침 없음(3대 절대 법칙)을 모두 통과했어요.",
        "corrective": "B파가 0점을 넘지 않는 조정 후보예요.",
    }.get(kind, "")
    tail = "무효화 기준 가격은 0점 %s이며, 이 가격을 벗어나면 이 셈은 무효입니다." % price
    fab = (" 피보나치 비율은 %s." % fib) if fib else ""
    return body + " " + rules + fab + " " + tail


def elliott_answer(scene, lang="ko"):
    """엘리어트 답변末尾에 반드시 붙는 문단 — 주/대체 시나리오와 각각의 무효화 가격을 준다.

    주 시나리오가 무효화되면 대체 시나리오 관점으로 넘어가라는 안내까지 KR/EN/JA 로 넣는다.
    매매·진입 리딩 표현은 쓰지 않는다.
    """
    scenes = _as_scene_list(scene)
    if not scenes:
        return ""
    main, alt = None, None
    for s in scenes:
        if (s.get("scenario") or "main") == "alt" and alt is None:
            alt = s
        elif main is None:
            main = s
    if main is None:
        main = scenes[0]
    paras = [_elliott_scenario_para(main, lang)]
    main_price = _fmt_price(main.get("invalidate"), main.get("market") or "")
    if alt is not None:
        paras.append(_elliott_scenario_para(alt, lang))
        alt_price = _fmt_price(alt.get("invalidate"), alt.get("market") or "")
        paras.append(({
            "ko": "주 시나리오가 무효화되면(0점 %s 이탈) 대체 시나리오 관점으로 전환해 보세요 — 대체 시나리오는 0점 %s가 무효화 기준입니다. 파동 셈은 사람마다 달라질 수 있는 참고 도구이고, 매매 판단은 직접 하시는 몫입니다." % (main_price, alt_price),
            "en": "If the main scenario is invalidated (price leaving the origin at %s), switch to the alternate scenario's view — the alternate is invalidated at the origin %s. Wave counting is a reference tool that differs from person to person, and the trading decision is yours." % (main_price, alt_price),
            "ja": "メインシナリオが無効化されたら（起点 %s を外れたら）、代替シナリオの見方に切り替えてみてください — 代替シナリオの無効化は起点 %s です。波の数え方は人によって変わる参考ツールで、売買の判断はご自身のものです。" % (main_price, alt_price),
            "tw": "主情境失效時（越過起點 %s），請改看替代情境 — 替代情境的失效基準是起點 %s。波數算法因人而異，僅供參考，買賣判斷請自行負責。" % (main_price, alt_price),
            "es": "Si el escenario principal se invalida (el precio abandona el origen en %s), pasa a mirar el escenario alternativo: su invalidación es el origen %s. Contar ondas es una herramienta de referencia que varía según quien la mire, y la decisión de operar es tuya." % (main_price, alt_price),
        }).get(lang))
    else:
        paras.append(({
            "ko": "지금 스윙에서는 주 시나리오와 겹치지 않는 다른 유효 후보가 없어 대체 시나리오는 함께 그리지 않았어요. 파동 셈은 사람마다 달라질 수 있는 참고 도구이고, 매매 판단은 직접 하시는 몫입니다.",
            "en": "No separate valid candidate exists for an alternate scenario on this swing, so only the main scenario is drawn. Wave counting is a reference tool that differs from person to person, and the trading decision is yours.",
            "ja": "いまのスイングにはメインシナリオと重ならない別の有効候補がないため、代替シナリオは描いていません。波の数え方は人によって変わる参考ツールで、売買の判断はご自身のものです。",
            "tw": "目前的波段沒有與主情境重疊的其他有效候選，因此沒有畫替代情境。波數算法因人而異，僅供參考，買賣判斷請自行負責。",
            "es": "En este swing no hay otro candidato válido distinto del principal, así que no se dibuja escenario alternativo. Contar ondas es una herramienta de referencia que varía según quien la mire, y la decisión de operar es tuya.",
        }).get(lang))
    return "\n".join(p for p in paras if p)


def _draw_intent(message, body):
    """그리기 요청 종류: 'levels' | 'rr' | 'elliott' | None. 프론트가 draw 를 지정하면 그게 우선."""
    want = str((body or {}).get("draw") or "").strip().lower()
    if want in ("levels", "rr", "elliott"):
        return want
    low = (message or "").lower()
    # 엘리어트: 이름을 직접 말했으면 작도 요청으로 본다(파동을 물으면 작도가 답이다).
    if any(w in low for w in ELLIOTT_STRONG_WORDS):
        return "elliott"
    if any(w in low for w in ELLIOTT_SOFT_WORDS) and any(w in low for w in ELLIOTT_ASK_WORDS):
        return "elliott"
    if not any(w in low for w in DRAW_ACT_WORDS):
        return None
    if any(w in low for w in DRAW_RR_WORDS):
        return "rr"
    if any(w in low for w in DRAW_LEVEL_WORDS):
        return "levels"
    return None


def _px_round(v, market=None):
    kind = kind_of(market) if market else None
    if kind == "kr":
        return int(round(v))
    if kind == "jp":
        return int(round(v))
    if kind in ("us", "cmdty", "idx", "fx", "tw", "hk", "es"):
        return round(v, 2)
    a = abs(v or 0)
    if a >= 1000:
        d = 1
    elif a >= 10:
        d = 3
    elif a >= 0.1:
        d = 5
    elif a >= 0.001:
        d = 7
    else:
        d = 9
    return round(v, d)


def _ai_levels(d, lang="ko"):
    market = (d or {}).get("market")
    lv = d.get("levels") or {}
    sup = [c for c in (lv.get("supports") or []) if _num(c.get("p"))]
    res = [c for c in (lv.get("resistances") or []) if _num(c.get("p"))]
    sup = sorted(sup, key=lambda c: -c["p"])[:2]
    res = sorted(res, key=lambda c: c["p"])[:2]
    levels = []
    sup_word = {"en": "Support", "ja": "サポート", "tw": "支撐", "es": "Soporte"}.get(lang, "지지")
    res_word = {"en": "Resistance", "ja": "レジスタンス", "tw": "壓力", "es": "Resistencia"}.get(lang, "저항")
    for i, c in enumerate(sup):
        levels.append({"price": _px_round(c["p"], market), "label": "%s %d" % (sup_word, i + 1),
                       "color": DRAW_LEVEL_COLORS[0 if i == 0 else 1]})
    for i, c in enumerate(res):
        levels.append({"price": _px_round(c["p"], market), "label": "%s %d" % (res_word, i + 1),
                       "color": DRAW_LEVEL_COLORS[2 if i == 0 else 3]})
    if not levels:
        return [], {"en": "Could not compute clear support or resistance right now (exchange delay). Please ask again in a moment.",
                    "ja": "いまは明確なサポート・レジスタンスを計算できませんでした（取引所の応答遅延）。少し時間をおいてもう一度聞いてください。",
                    "tw": "目前無法算出明確的支撐或壓力（交易所回應延遲），請稍後再問一次。",
                    "es": "No se pudieron calcular soportes o resistencias claros ahora (retraso del exchange). Vuelve a preguntar en un momento."}.get(lang, "지금은 뚜렷한 지지·저항을 계산하지 못했어요(거래소 응답 지연). 잠시 뒤 다시 물어봐 주세요.")
    return [{"type": "draw_levels", "levels": levels}], None


def _safe_ai_actions(actions):
    """AI 가 돌려준 작도에서 롱/숏 포지션 박스(draw_rr)를 코드 레벨에서 잘라 낸다.

    프롬프트·내장 분석이 어떤 경로로 만들어 보내더라도 이 함수를 지나면
    진입가·손절가·목표가 박스는 응답에 실리지 않는다. 지지·저항 수평선(draw_levels)과
    엘리어트 참고 시나리오(elliott5/elliott3)는 그대로 통과한다.
    """
    out = []
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        if a.get("type") == "draw_rr":
            continue
        if a.get("side") in ("long", "short") and any(k in a for k in ("entry", "stop", "target")):
            continue
        out.append(a)
    return out


def _ai_actions(kind, brief, market, tf, lang="ko", scene=None, scene_note=None):
    if kind == "elliott":
        acts, note = _elliott_actions(scene, lang)
        if acts:
            return acts, None
        return [], scene_note or {
            "en": "No Elliott wave candidate passes the three rules right now. Draw one yourself from Tools.",
            "ja": "いまは3つの規則を通過するエリオット波の候補がありません。ツールからご自身で描いてみてください。",
            "tw": "目前找不到通過三大規則的艾略特波浪候選。可以在工具中自己畫看看。",
            "es": "Ahora mismo ningún candidato de ondas de Elliott cumple las tres reglas. Puedes dibujarlo tú mismo desde Herramientas."}.get(
                lang, "지금은 3대 법칙을 통과하는 엘리어트 파동 후보가 없어요. 도구에서 직접 그려 보세요.")
    if not brief or not brief.get("verdict"):
        return [], {"en": "The chart indicators could not be computed, so there are no levels to draw. Please ask again in a moment.",
                    "ja": "チャート指標を計算できず、描く水準を作れませんでした。少し時間をおいてもう一度聞いてください。",
                    "es": "No se pudieron calcular los indicadores del gráfico, así que no hay niveles que dibujar. Vuelve a preguntar en un momento."}.get(lang, "차트 지표를 계산하지 못해 그릴 레벨을 만들지 못했어요. 잠시 뒤 다시 물어봐 주세요.")
    # 'rr'(포지션 박스) 요청도 이제 롱/숏 포지션 박스(draw_rr)를 만들지 않는다.
    # 지지·저항 수평선 참고 표시만 허용한다.
    return _ai_levels(brief, lang)


# ── 서버 키 AI 호출 한도 ────────────────────────────────────────────
# 방문자마다 1분/하루 호출 수를 세어 넘으면 제미나이를 부르지 않고 내장 분석으로 답한다.
# 키는 IP 원문이 아니라 통계와 같은 해시(_visitor_hash)를 쓴다 — 누가 어느 IP인지 남기지 않는다.
_AI_RATE_LOCK = threading.Lock()
_AI_RATE = {}          # hash -> {"day": "YYYY-MM-DD", "n": int, "min": [ts, ...]}
_AI_RATE_MAX_KEYS = 4000

AI_RATE_NOTICES = {
    "ko": {
        "min": "⏳ 질문이 잠깐 몰렸어요. AI 답변은 1분에 %d번까지라, %d초 뒤에 다시 물어봐 주세요. "
               "지금은 앱 안에 있는 분석으로 답할게요. (내 Gemini 키를 🔑에 넣으면 이 제한 없이 쓸 수 있어요.)",
        "day": "⏳ 오늘 AI 질문 %d번을 다 썼어요. 내일 다시 열려요. "
               "지금은 앱 안에 있는 분석으로 답할게요. (내 Gemini 키를 🔑에 넣으면 이 제한 없이 쓸 수 있어요.)",
    },
    "en": {
        "min": "⏳ A lot of questions came in at once. AI answers are limited to %d a minute — "
               "please ask again in %d seconds. Here is the app's built-in analysis for now. "
               "(Adding your own Gemini key under 🔑 removes this limit.)",
        "day": "⏳ You have used today's %d AI questions. They reset tomorrow. "
               "Here is the app's built-in analysis for now. (Adding your own Gemini key under 🔑 removes this limit.)",
    },
    "tw": {
        "min": "⏳ 問題一時集中。AI 回答每分鐘最多 %d 次，請 %d 秒後再問。"
               "現在先用應用程式內建的分析回答。（在 🔑 填入自己的 Gemini 金鑰就能不受限。）",
        "day": "⏳ 今天的 %d 次 AI 提問已用完，明天會重新開放。"
               "現在先用內建分析回答。（在 🔑 填入自己的 Gemini 金鑰就能不受限。）",
    },
    "es": {
        "min": "⏳ Se acumularon muchas preguntas. Las respuestas de IA están limitadas a %d por minuto; "
               "vuelve a preguntar en %d segundos. Por ahora responde el análisis interno de la app. "
               "(Si pones tu propia clave de Gemini en 🔑 desaparece este límite.)",
        "day": "⏳ Ya usaste tus %d preguntas de IA de hoy. Se renuevan mañana. "
               "Por ahora responde el análisis interno de la app. (Con tu propia clave de Gemini en 🔑 no hay límite.)",
    },
    "ja": {
        "min": "⏳ 質問が一時的に集中しています。AIの回答は1分に%d回までです。%d秒後にもう一度お試しください。"
               "いまはアプリ内蔵の分析で答えます。（🔑にご自身のGeminiキーを入れると制限なく使えます。）",
        "day": "⏳ 本日のAI質問%d回を使い切りました。明日また使えます。"
               "いまはアプリ内蔵の分析で答えます。（🔑にご自身のGeminiキーを入れると制限なく使えます。）",
    },
}


def _kst_day(ts=None):
    """한국 시간 기준 날짜(YYYY-MM-DD). 하루 한도는 자정에 초기화된다."""
    return datetime.fromtimestamp(time.time() if ts is None else ts, KST).strftime("%Y-%m-%d")


def _ai_client_ip():
    """방문자 IP. Render 같은 프록시 뒤에서는 X-Forwarded-For 의 첫 값이 실제 방문자다."""
    fwd = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return fwd or (request.remote_addr or "")


def _ai_rate_key():
    return _visitor_hash(_ai_client_ip(), request.headers.get("User-Agent") or "")


# 한도 기록은 파일에도 남긴다 — gunicorn 워커가 둘이면 메모리만으로는 한도가 두 배가 된다.
AI_RATE_PATH = "ai_rate.json"


def _ai_rate_load():
    try:
        with open(os.path.join(DATA_DIR, AI_RATE_PATH), "r", encoding="utf-8") as fp:
            d = json.load(fp)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _ai_rate_save(d):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, "ai_rate.%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(d, fp, separators=(",", ":"))
        os.replace(tmp, os.path.join(DATA_DIR, AI_RATE_PATH))
    except Exception:  # noqa: BLE001
        pass


def _ai_rate_check(key, now=None):
    """한도 검사 + 1회 사용 기록. 반환: (허용?, 초과사유 'min'|'day'|None, 기다릴 초)."""
    now = time.time() if now is None else float(now)
    day = _kst_day(now)
    with _AI_RATE_LOCK:
        # 워커가 여럿이라 파일을 진짜 기록으로 두고, 열지 못하면 메모리로 대신한다.
        store, lockf = None, None
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(os.path.join(DATA_DIR, "ai_rate.lock"), "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            store = _ai_rate_load()
        except Exception:  # noqa: BLE001
            store = None
        if not isinstance(store, dict):
            store = _AI_RATE
        try:
            st = store.get(key)
            if not isinstance(st, dict) or st.get("day") != day:
                st = {"day": day, "n": 0, "min": []}
                store[key] = st
            mins = [t for t in (st.get("min") or []) if now - t < AI_RATE_WINDOW]
            st["min"] = mins
            if len(mins) >= AI_RATE_MIN:
                wait = int(AI_RATE_WINDOW - (now - mins[0])) + 1
                return False, "min", max(1, wait)
            if int(st.get("n") or 0) >= AI_RATE_DAY:
                return False, "day", 0
            mins.append(now)
            st["min"] = mins
            st["n"] = int(st.get("n") or 0) + 1
            # 방문자가 아주 많아지면 오래된 기록을 버려 파일·메모리를 묶어 둔다.
            if len(store) > _AI_RATE_MAX_KEYS:
                for k in list(store)[:1000]:
                    if k != key:
                        store.pop(k, None)
            if store is not _AI_RATE:
                _ai_rate_save(store)
            return True, None, 0
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:  # noqa: BLE001
                pass


def _ai_rate_notice(why, wait, lang="ko"):
    table = AI_RATE_NOTICES.get(lang) or AI_RATE_NOTICES["ko"]
    if why == "min":
        return table["min"] % (AI_RATE_MIN, wait)
    return table["day"] % AI_RATE_DAY


@app.get("/api/elliott")
def elliott_wave():
    """🌊 엘리어트 파동 자동 분석 — 캔들만으로 주/대체 시나리오를 계산해 바로 돌려준다.

    AI 채팅(/api/ai-chat)과 달리 제미나이를 부르지 않아 빠르고 호출 한도도 쓰지 않는다.
    응답: {ok, market, tf, lang, actions?, answer, note, at}
    """
    market = str(request.args.get("market") or "").strip().upper()
    tf = str(request.args.get("tf") or "15m").strip()
    if tf not in TIMEFRAMES:
        tf = "15m"
    lang = _lang_of(request.args.get("lang"))
    if is_crypto(market):
        if not crypto_ok(market):
            return _fail("bad_market", market, 400)
        try:
            known = market_index_ex(ex_of(market))
        except Exception:  # noqa: BLE001
            known = {}
        if known and market not in known:
            return _fail("no_candles", market, 404)
    elif not STOCK_RE.match(market):
        return _fail("bad_market", market, 400)
    try:
        scenes, why = _elliott_scenes(market, tf, lang)
    except Exception as exc:  # noqa: BLE001
        return _fail("candle_unavailable", exc)
    acts, _ = _elliott_actions(scenes, lang) if scenes else ([], None)
    acts = _safe_ai_actions(acts)
    out = {
        "ok": True,
        "market": market,
        "tf": tf,
        "lang": lang,
        "answer": elliott_answer(scenes, lang) if scenes else "",
        "note": "" if scenes else (why or ""),
        "at": int(time.time()),
    }
    if acts:
        out["actions"] = acts
    return jsonify(**out)


@app.post("/api/ai-chat")
def ai_chat():
    """차트 AI 채팅. apiKey 가 있으면 제미나이, 없으면 내장 분석으로 답한다."""
    started = time.time()
    body = request.get_json(silent=True) or {}
    market = str(body.get("market") or "").strip().upper()
    crypto = is_crypto(market)
    if crypto:
        if not crypto_ok(market):
            return _fail("bad_market", market, 400)
    elif not STOCK_RE.match(market):
        return _fail("bad_market", market, 400)
    tf = str(body.get("tf") or "15m").strip()
    if tf not in TIMEFRAMES:
        tf = "15m"
    # 브라우저 화면 스냅샷 — 엄격히 검증해 통과한 숫자만 쓴다(실패하면 None → 서버가 직접 수집).
    snap = _clean_client_snapshot(body.get("clientSnapshot"), market, tf)
    lang = _lang_of(body.get("lang"))
    message = re.sub(r"\s+", " ", str(body.get("message") or "")).strip()[:MSG_CHARS]
    if not message:
        return _fail("bad_message", "질문이 비어 있어요", 400)
    api_key = str(body.get("apiKey") or "").strip()[:220]
    # 방문자가 키를 넣지 않아도 서버 환경변수 키가 있으면 그 키로 답한다.
    # (방문자가 자기 키를 넣으면 그 키가 우선이다.) 키 값은 응답에 싣지 않는다.
    client_key = bool(api_key)
    if not api_key:
        api_key = ENV_GEMINI_KEY[:220]
    # 서버 키를 쓰는 질문만 한도를 건다(내 키를 넣은 방문자는 자기 요금으로 부르니 제한 없음).
    limited = None
    if api_key and not client_key:
        rate_ok, rate_why, rate_wait = _ai_rate_check(_ai_rate_key())
        if not rate_ok:
            limited = {"why": rate_why, "retry": rate_wait}
            api_key = ""       # 이번 질문은 제미나이를 부르지 않고 내장 분석으로 답한다
    history = body.get("history")
    if not isinstance(history, list):
        history = []

    if crypto:
        try:
            known = market_index_ex(ex_of(market))
        except Exception:  # noqa: BLE001
            known = {}
        if known and market not in known:
            return _fail("no_candles", market, 404)

    base = base_of(market)
    extra = _mentioned_market(message, market)
    kind = _draw_intent(message, body)
    # 컨텍스트 수집(스크리너 포함)에 시간을 다 쓰면 제미나이를 부를 틈이 없다.
    # 앞단 검증·수집이 늦어도 제미나이 몫(GEMINI_RESERVE초)은 절대 건드리지 않는다.
    ctx_budget = max(0.5, min(CTX_BUDGET, started + CHAT_BUDGET - GEMINI_RESERVE - time.time()))
    # 엘리어트 참고 파동은 캔들을 따로 받아야 해서 브리프 수집과 동시에 돌린다.
    ell_pool, ell_fut = None, None
    if kind == "elliott":
        ell_pool = ThreadPoolExecutor(max_workers=1)
        ell_fut = ell_pool.submit(_elliott_scenes, market, tf, lang)
    if snap is not None:
        ctx = _gather(market, tf, base, extra, ctx_budget, snapshot=snap)
    else:
        ctx = _gather(market, tf, base, extra, ctx_budget)
    scenes, scene_note = None, None
    if ell_fut is not None:
        try:
            scenes, scene_note = ell_fut.result(timeout=2.5)
        except Exception:  # noqa: BLE001
            # 캔들 조회가 늦거나 실패한 경우 — '후보가 없다'와 섮이지 않게 따로 알린다.
            scenes, scene_note = None, {
                "en": "The candle data came back too late to count waves. Please ask again in a moment.",
                "ja": "足の取得が遅く波を数えられませんでした。少し時間をおいて再度お試しください。",
                "tw": "K線資料回傳太晚，無法數波。請稍後再試一次。",
                "es": "Los datos de velas llegaron demasiado tarde para contar ondas. Vuelve a preguntar en un momento.",
            }.get(lang, "캔들 응답이 늦어 파동을 세지 못했어요. 잠시 뒤 다시 물어봐 주세요.")
        finally:
            ell_pool.shutdown(wait=False)
    ctx_sec = round(time.time() - started, 2)

    payload = {
        "ok": True,
        "mode": "builtin",
        "answer": _builtin_answer(message, ctx, market, tf, extra, lang),
        "at": int(time.time()),
        "market": market,
        "tf": tf,
        "gemini": None,
        "ctx": _ctx_meta(ctx),
    }
    # 차트에 직접 그려 달라는 요청이면 실시간 데이터로 actions 를 만들어 함께 보낸다.
    if kind:
        draws, note = _ai_actions(kind, ctx.get("brief"), market, tf, lang, scenes, scene_note)
        draws = _safe_ai_actions(draws)
        payload["draw"] = kind
        if draws:
            payload["actions"] = draws
        elif note:
            payload["actionsNote"] = note
    # 엘리어트는 어떤 모델이 답했든 '주/대체 참고 시나리오 + 무효화 가격'을 반드시 덧붙인다.
    ell_note = elliott_answer(scenes, lang) if scenes else ""
    if ell_note:
        payload["answer"] = (payload["answer"] or "").rstrip() + "\n\n" + ell_note
    if not api_key:
        if limited:
            payload["answer"] = _ai_rate_notice(limited["why"], limited["retry"], lang) + "\n\n" + payload["answer"]
            payload["limited"] = limited
            payload["gemini"] = {"model": None, "error": "rate_" + limited["why"], "tries": [], "ctxSec": ctx_sec}
        return jsonify(**payload)

    trace = []
    ctx_text = _ctx_text(ctx, market, tf, lang)
    ell_ctx = _elliott_ctx_text(scenes, lang)
    if ell_ctx:
        ctx_text = ctx_text + "\n" + ell_ctx
    text, model, error = _gemini_answer(api_key, ctx_text, message, history,
                                        started + CHAT_BUDGET, lang, trace)
    if text:
        payload["mode"] = "gemini"
        payload["answer"] = text + (("\n\n" + ell_note) if ell_note else "")
        payload["gemini"] = {"model": model, "error": None, "tries": trace, "ctxSec": ctx_sec}
        return jsonify(**payload)

    table = (GEMINI_NOTICES_TW if lang == "tw" else
             (GEMINI_NOTICES_ES if lang == "es" else
              (GEMINI_NOTICES_JA if lang == "ja" else (GEMINI_NOTICES_EN if lang == "en" else GEMINI_NOTICES))))
    notice = table.get(error) or table["unavailable"]
    payload["answer"] = notice + "\n\n" + payload["answer"]
    payload["gemini"] = {"model": model, "error": error, "tries": trace, "ctxSec": ctx_sec}
    return jsonify(**payload)


# --------------------------------------------------------------------------- 10초 시황
# 한국 코인러용 시장 온도 한 장: 공포·탐욕 + 펀딩비 롱/숏 쏠림 + 돈 몰리는 곳.
PULSE_RESP_TTL = 15      # 같은 화면을 여러 번 열 때 외부 호출을 아낀다
PULSE_FUND_TTL = 120     # OKX 펀딩비(무기한 선물) 2분
PULSE_FNG_TTL = 600      # 공포·탐욕 10분
PULSE_DEADLINE = 6.8     # 7초 안에 모든 항목을 모은다(응답 10초 제한 안쪽)
PULSE_INLINE_WAIT = 5.5  # 콜드(또는 ↻ 강제 갱신) 요청이 새 시황을 기다리는 최대 시간(초)
PULSE_FUND_OKX_BUDGET = 2.4   # OKX 펀딩비 1차 시도에 주는 시간(초)
PULSE_FUND_BUDGET = 6.1       # OKX + 비트겟 폴백 전체 시간(초) — PULSE_DEADLINE 안쪽
PULSE_FUND_WORKERS = 4        # 6 → 4: OKX 대량 429를 줄인다
FNG_URL = "https://api.alternative.me/fng/?limit=1"
FNG_KO = {
    "Extreme Fear": "극단적 공포", "Fear": "공포", "Neutral": "중립",
    "Greed": "탐욕", "Extreme Greed": "극단적 탐욕",
}
FNG_JA = {
    "Extreme Fear": "極度の恐怖", "Fear": "恐怖", "Neutral": "中立",
    "Greed": "強欲", "Extreme Greed": "極度の強欲",
}
FNG_TW = {
    "Extreme Fear": "極度恐懼", "Fear": "恐懼", "Neutral": "中立",
    "Greed": "貪婪", "Extreme Greed": "極度貪婪",
}
FNG_ES = {
    "Extreme Fear": "Miedo extremo", "Fear": "Miedo", "Neutral": "Neutral",
    "Greed": "Codicia", "Extreme Greed": "Codicia extrema",
}
# 한국에서 자주 보는 코인 위주. OKX 무기한 선물(USDT-SWAP)이 있는 것만 넣는다.
PULSE_SYMBOLS = (
    "BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "SUI", "LINK", "AVAX", "ADA",
    "TRX", "PEPE", "NEAR", "APT", "ARB", "OP", "LTC", "BCH", "HYPE", "ENA",
    "WLD", "TAO", "ONDO", "XLM",
)


def _funding_row(sym, fr, ft=None, pf=None, hrs=None, src=None):
    """펀딩비(비율)·정산시각으로 응답 행 하나를 만든다(OKX·비트겟 공통)."""
    hours = _num(hrs) if hrs is not None else 8.0
    if not (0.5 <= hours <= 24):
        hours = 8.0
    if hrs is None:
        ft_n, pf_n = _num(ft), _num(pf)
        if ft_n and pf_n and ft_n > pf_n:
            h = (ft_n - pf_n) / 3600000.0
            if 0.5 <= h <= 24:
                hours = round(h, 2)
    per = fr * 100.0
    ann = per * (24.0 / hours) * 365.0
    next_ms = _num(ft)
    row = {
        "e": sym,
        "m": sym + "USDT",
        "k": NAMES.get(sym, sym),
        "fr": round(per, 4),
        "hrs": round(hours, 2),
        "ann": round(ann, 1),
        "next": int(next_ms / 1000) if next_ms else None,
    }
    if src:
        row["src"] = src
    return row


def _funding_one(sym, deadline=None):
    """한 종목의 OKX 현재 펀딩비(%). 8시간·4시간 정산 간격을 구분해 연환산도 낸다."""
    inst = sym + "-USDT-SWAP"
    if deadline is None:
        deadline = time.time() + OKX_BULK_TIMEOUT + 0.5
    try:
        _pace_slot()
        data = _okx_bulk_get("/api/v5/public/funding-rate", {"instId": inst}, deadline)
    except Exception:  # noqa: BLE001
        return None
    item = (data or [{}])[0] if data else {}
    fr = _num(item.get("fundingRate"))
    if fr is None:
        return None
    return _funding_row(sym, fr, ft=item.get("fundingTime"),
                        pf=item.get("prevFundingTime"), src="okx")


def _funding_bitget_one(sym, deadline=None):
    """비트겟 USDT 무기한 선물 펀딩비 — OKX 대량 호출이 막힐 때의 공개 폴백."""
    global _BG_BULK_FAILS
    if not _bg_bulk_ok():
        return None
    if deadline is None:
        deadline = time.time() + BG_BULK_TIMEOUT + 0.3
    left = deadline - time.time()
    if left < 0.4:
        return None
    _bg_pace_slot()
    left = deadline - time.time()
    if left < 0.3:
        return None
    try:
        res = _BULK_SESSION.get(BITGET_HOST + "/api/v2/mix/market/current-fund-rate",
                                params={"symbol": sym + "USDT", "productType": "usdt-futures"},
                                timeout=min(BG_BULK_TIMEOUT, left), headers=HEADERS)
        if res.status_code == 429:
            _note_bg_bulk_fail()
            return None
        res.raise_for_status()
        body = res.json()
        item = (body.get("data") or [{}])[0]
        fr = _num(item.get("fundingRate"))
        if fr is None:
            return None
        _BG_BULK_FAILS = 0
        return _funding_row(sym, fr, ft=item.get("nextUpdate"),
                            hrs=_num(item.get("fundingRateInterval"), 8.0), src="bitget")
    except Exception:  # noqa: BLE001
        return None


def _gather_rows(fn, symbols, deadline, workers):
    """여러 종목을 병렬로 받아 {symbol: row} 로 모은다. 예산이 끝나면 받은 것만 돌려준다."""
    out, futs = {}, {}
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        for s in symbols:
            futs[ex.submit(fn, s, deadline)] = s
        for fut in as_completed(futs, timeout=max(0.2, deadline - time.time())):
            s = futs[fut]
            try:
                row = fut.result()
            except Exception:  # noqa: BLE001
                row = None
            if row:
                out[s] = row
    except FuturesTimeout:
        pass
    finally:
        for fut in futs:
            fut.cancel()
        ex.shutdown(wait=False)
    return out


def fetch_funding():
    """주요 24종 무기한 선물 펀딩비. 2분 파일 캐시.

    OKX 24종을 한꺼번에 부르다 429·지연이 나면 예산(2.6초) 안에 받은 것만 쓰고,
    못 받은 종목은 비트겟 USDT 선물 펀딩비로 채운다. 둘 다 안 되면 지난 캐시(stale).
    """
    cached = _cache_read("pulse_funding", PULSE_FUND_TTL)
    if cached and cached.get("rows"):
        return cached
    started = time.time()
    got = {}
    if _okx_bulk_ready():
        got = _gather_rows(_funding_one, PULSE_SYMBOLS,
                           started + PULSE_FUND_OKX_BUDGET, PULSE_FUND_WORKERS)
    missing = [s for s in PULSE_SYMBOLS if s not in got]
    if missing and _bg_bulk_ok():
        bg_deadline = started + PULSE_FUND_BUDGET
        if bg_deadline - time.time() >= 0.5:
            got.update(_gather_rows(_funding_bitget_one, missing, bg_deadline, PULSE_FUND_WORKERS))
    if not got:
        old = _cache_read_any("pulse_funding")
        if old and old.get("rows"):
            old["stale"] = True
            return old
        raise RuntimeError("funding unavailable")
    srcs = sorted({r.get("src") or "okx" for r in got.values()})
    # 아직 못 받은 종목은 지난 캐시에서 보충한다(값이 낡았으므로 stale).
    stale_filled = False
    if len(got) < len(PULSE_SYMBOLS):
        old = _cache_read_any("pulse_funding") or {}
        for r in old.get("rows") or []:
            e = r.get("e")
            if e in PULSE_SYMBOLS and e not in got:
                got[e] = r
                stale_filled = True
    rows = [got[s] for s in PULSE_SYMBOLS if s in got]
    payload = {"ts": int(time.time()), "rows": rows, "src": "+".join(srcs) or "okx"}
    if stale_filled:
        payload["stale"] = True
    # 너무 적게 모이면 캐시에 남기지 않는다(다음 호출이 다시 채운다).
    if not stale_filled and len(rows) >= (len(PULSE_SYMBOLS) * 3) // 4:
        _cache_write("pulse_funding", payload)
    return payload


def fetch_fng():
    """공포·탐욕 지수(alternative.me). 10분 캐시, 실패하면 생략 가능한 None."""
    cached = _cache_read("pulse_fng", PULSE_FNG_TTL)
    if cached and cached.get("v") is not None:
        return cached
    try:
        res = requests.get(FNG_URL, timeout=3.0, headers=WEB_HEADERS)
        res.raise_for_status()
        item = ((res.json() or {}).get("data") or [{}])[0]
        v = _num(item.get("value"))
        if v is None:
            raise RuntimeError("fng empty")
        label = str(item.get("value_classification") or "")
        payload = {
            "v": int(round(v)),
            "label": label,
            "ko": FNG_KO.get(label, "중립"),
            "en": label or "Neutral",
            "ja": FNG_JA.get(label, "中立"),
            "tw": FNG_TW.get(label, "中立"),
            "es": FNG_ES.get(label, "Neutral"),
            "at": int(_num(item.get("timestamp"), time.time()) or time.time()),
            "ts": int(time.time()),
        }
        _cache_write("pulse_fng", payload)
        return payload
    except Exception:  # noqa: BLE001
        old = _cache_read_any("pulse_fng")
        if old and old.get("v") is not None:
            old["stale"] = True
            return old
        return None


# --------------------------------------------------------------------------- /api/fear-greed · /api/funding
# 2026-12-25: 하단 시트 '분석' 탭(과매수·과매도 게이지 · 공포·탐욕 지수 · 펀딩비 · 핵심 가격대)이 쓰는 두 엔드포인트.
#  · /api/fear-greed — alternative.me 오늘+어제(limit=2)를 인메모리 SWR 캐시로 준다. 절대 502 를 내지 않는다:
#    어떤 실패든 200 JSON {ok:true, available:false} 로 돌려주고 화면이 '일시적으로 못 불러옴'을 보여 준다.
#  · /api/funding?symbol=BTC — 지금 차트 종목의 무기한 선물 펀딩비 한 줄(OKX → 비트겟 폴백).
#    /api/market-pulse 의 long·short 상위 목록에 없는 코인도 자기 펀딩비를 볼 수 있게 한다. 없으면 available:false.
FNG2_URL = "https://api.alternative.me/fng/?limit=2"
FNG2_TTL = 600            # 10분이면 충분하다(지수는 하루 한 번 갱신)
FNG2_STALE = 7200         # 2시간 안의 옛 값은 바로 내려주고 뒤에서 새로 받는다
FNG2_FAIL_COOLDOWN = 60   # 실패 직후엔 외부 호출을 잠시 쉰다
_FNG2 = {"v": None, "t": 0.0, "busy": False, "fail": 0.0}
_FNG2_LOCK = threading.Lock()


def _fng_row(item):
    v = _num((item or {}).get("value"))
    if v is None:
        return None
    label = str(item.get("value_classification") or "")
    return {
        "score": int(round(v)),
        "label": label,
        "ko": FNG_KO.get(label, "중립"),
        "ja": FNG_JA.get(label, "中立"),
        "tw": FNG_TW.get(label, "중립"),
        "es": FNG_ES.get(label, "Neutral"),
        "at": int(_num(item.get("timestamp"), time.time()) or time.time()),
    }


def _fng2_fetch():
    """alternative.me 공포·탐욕 지수 오늘·어제 두 줄."""
    res = requests.get(FNG2_URL, timeout=3.0, headers=WEB_HEADERS)
    res.raise_for_status()
    data = (res.json() or {}).get("data") or []
    today = _fng_row(data[0]) if data else None
    if not today:
        raise RuntimeError("fng empty")
    out = {"ok": True, "available": True, "ts": int(time.time())}
    out.update(today)
    prev = _fng_row(data[1]) if len(data) > 1 else None
    if prev:
        out["prev"] = prev
        out["delta"] = today["score"] - prev["score"]
    return out


def _fng2_refresh_async():
    def run():
        try:
            v = _fng2_fetch()
            with _FNG2_LOCK:
                _FNG2["v"] = v
                _FNG2["t"] = time.time()
                _FNG2["fail"] = 0.0
        except Exception:  # noqa: BLE001
            with _FNG2_LOCK:
                _FNG2["fail"] = time.time()
        finally:
            with _FNG2_LOCK:
                _FNG2["busy"] = False
    threading.Thread(target=run, name="fng2-refresh", daemon=True).start()


def _fng2_unavailable(reason="fng_unavailable"):
    return {"ok": True, "available": False, "reason": reason, "ts": int(time.time())}


def _fng2_get(force=False):
    """인메모리 SWR: 신선하면 그대로 · 낡았으면 바로 주고 뒤에서 갱신 · 없으면 지금 받아 본다. 실패는 200."""
    now = time.time()
    with _FNG2_LOCK:
        v, t, busy, fail = _FNG2["v"], _FNG2["t"], _FNG2["busy"], _FNG2["fail"]
    if v and not force:
        age = now - t
        if age <= FNG2_TTL:
            return dict(v, cached=True, stale=False)
        if age <= FNG2_STALE:
            spawn = False
            with _FNG2_LOCK:
                if not _FNG2["busy"]:
                    _FNG2["busy"] = True
                    spawn = True
            if spawn:
                _fng2_refresh_async()
            return dict(v, cached=True, stale=True)
    if not force and fail and now - fail < FNG2_FAIL_COOLDOWN:
        return dict(v, cached=True, stale=True) if v else _fng2_unavailable()
    if busy:
        return dict(v, cached=True, stale=True) if v else _fng2_unavailable("fng_warming")
    with _FNG2_LOCK:
        _FNG2["busy"] = True
    try:
        fresh = _fng2_fetch()
        with _FNG2_LOCK:
            _FNG2["v"] = fresh
            _FNG2["t"] = time.time()
            _FNG2["fail"] = 0.0
            _FNG2["busy"] = False
        return dict(fresh, cached=False, stale=False)
    except Exception:  # noqa: BLE001
        with _FNG2_LOCK:
            _FNG2["fail"] = time.time()
            _FNG2["busy"] = False
            v2 = _FNG2["v"]
        if v2:
            return dict(v2, cached=True, stale=True)
        return _fng2_unavailable()


@app.get("/api/fear-greed")
def fear_greed():
    """공포·탐욕 지수(오늘 점수·라벨·어제 대비 delta). 어떤 실패에도 200 JSON 만 내보낸다(502 금지)."""
    try:
        payload = _fng2_get(bool(request.args.get("force")))
    except Exception:  # noqa: BLE001
        payload = _fng2_unavailable()
    return jsonify(**payload)


# ── 종목별 펀딩비 한 줄 (분석 탭 '펀딩비 · 롱/숏 쏠림' 카드의 보충)
_FUND_MEM = {}            # symbol -> {"t", "row", "busy"}
_FUND_MEM_TTL = 120
_FUND_MEM_STALE = 1800
_FUND_MISS_TTL = 60       # 없는 종목은 1분 동안 다시 묻지 않는다
_FUND_LOCK = threading.Lock()


def _funding_symbol(raw):
    s = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())[:14]
    for suf in ("USDT", "USDC"):
        if s.endswith(suf) and len(s) > len(suf):
            s = s[:-len(suf)]
    return s


def _funding_fetch_symbol(sym):
    """OKX 무기한 선물 펀딩비 → 못 받으면 비트겟 폴백. 3.2초 예산."""
    deadline = time.time() + 3.2
    row = None
    try:
        if _okx_bulk_ready():
            row = _funding_one(sym, deadline)
    except Exception:  # noqa: BLE001
        row = None
    if not row:
        try:
            if _bg_bulk_ok():
                row = _funding_bitget_one(sym, deadline)
        except Exception:  # noqa: BLE001
            row = None
    return row


def _funding_row_public(row):
    return {k: row.get(k) for k in ("e", "m", "fr", "hrs", "ann", "next", "src") if k in row}


def _funding_store(sym, row):
    with _FUND_LOCK:
        _FUND_MEM[sym] = {"t": time.time(), "row": row, "busy": False}
        if len(_FUND_MEM) > 64:
            oldest = min(_FUND_MEM, key=lambda k: _FUND_MEM[k].get("t") or 0)
            if oldest != sym:
                _FUND_MEM.pop(oldest, None)


def _funding_refresh_async(sym):
    def run():
        try:
            row = _funding_fetch_symbol(sym)
            _funding_store(sym, row)
        except Exception:  # noqa: BLE001
            with _FUND_LOCK:
                e = _FUND_MEM.get(sym)
                if e:
                    e["busy"] = False
    threading.Thread(target=run, name="fund-refresh", daemon=True).start()


def _funding_available(sym, row, now, cached, stale):
    return dict(ok=True, available=True, symbol=sym, ts=int(now), cached=cached, stale=stale,
                row=_funding_row_public(row))


@app.get("/api/funding")
def funding():
    """종목 하나의 무기한 선물 펀딩비. 인메모리 SWR. 없거나 실패해도 200 JSON(available:false)."""
    try:
        sym = _funding_symbol(request.args.get("symbol"))
        now = time.time()
        if not sym:
            return jsonify(ok=True, available=False, symbol="", ts=int(now))
        with _FUND_LOCK:
            e = _FUND_MEM.get(sym)
            row = (e or {}).get("row")
            age = (now - (e.get("t") or 0.0)) if e else None
            busy = bool(e and e.get("busy"))
        if row and age is not None and age <= _FUND_MEM_TTL:
            return jsonify(**_funding_available(sym, row, now, True, False))
        if e is not None and age is not None and age <= _FUND_MEM_STALE:
            if row:
                if not busy:
                    with _FUND_LOCK:
                        if sym in _FUND_MEM:
                            _FUND_MEM[sym]["busy"] = True
                    _funding_refresh_async(sym)
                return jsonify(**_funding_available(sym, row, now, True, True))
            if age <= _FUND_MISS_TTL:
                return jsonify(ok=True, available=False, symbol=sym, ts=int(now), cached=True)
        if busy:
            return jsonify(ok=True, available=False, symbol=sym, ts=int(now), busy=True)
        with _FUND_LOCK:
            _FUND_MEM.setdefault(sym, {})["busy"] = True
        try:
            fresh = _funding_fetch_symbol(sym)
        except Exception:  # noqa: BLE001
            fresh = None
        _funding_store(sym, fresh)
        if fresh:
            return jsonify(**_funding_available(sym, fresh, time.time(), False, False))
        return jsonify(ok=True, available=False, symbol=sym, ts=int(time.time()), cached=False)
    except Exception:  # noqa: BLE001
        return jsonify(ok=True, available=False, symbol="", ts=int(time.time()))


def _pulse_kimp(quotes=None):
    """김프(업비트 KRW vs OKX USDT×환율). 실패해도 시황은 나간다.
    quotes 를 넘기면 이미 받아 둔 시세를 그대로 쓴다(대용량 시세를 두 번 받지 않게)."""
    try:
        fx = fetch_usdkrw()
        rate = _num(fx.get("r")) or 0.0
        up = fetch_upbit()
        if quotes is None:
            quotes = fetch_quotes()
    except Exception:  # noqa: BLE001
        return None
    if rate <= 0:
        return None
    uprows = up.get("u") or {}
    kp = {}
    for q in quotes.get("q") or []:
        m = q.get("m") or ""
        if not m.endswith("USDT"):
            continue
        base = m[:-4]
        u = uprows.get(base)
        p = _num(q.get("p"))
        if not u or not p:
            continue
        ref = p * rate
        if ref <= 0 or not u.get("p"):
            continue
        val = (u["p"] / ref - 1) * 100.0
        if abs(val) > 20.0:      # 심볼 불일치·가격이 굳은 경우
            continue
        kp[base] = round(val, 3)
    return {
        "fx": round(rate, 2),
        "src": fx.get("src"),
        "stale": bool(fx.get("stale")),
        "ts": int(time.time()),
        "kp": kp,
    }


def _pulse_prev(max_age=1800):
    prev = _cache_read_any("pulse_prev")
    if not prev or not prev.get("ts"):
        return None
    if time.time() - _num(prev.get("ts"), 0) > max_age:
        return None
    return prev


def _pulse_flow(quotes, kp_map, prev, now):
    """거래대금이 빨려드는 코인과 김프가 급변한 코인."""
    prev_v = (prev or {}).get("v") or {}
    prev_kp = (prev or {}).get("kp") or {}
    age = now - _num((prev or {}).get("ts"), 0)
    hours = age / 3600.0 if age >= 20 else 0.0
    items, vol_top = [], []
    for q in quotes.get("q") or []:
        m = q.get("m") or ""
        if not m.endswith("USDT"):
            continue
        v = _num(q.get("v")) or 0.0
        if v < 200000:
            continue
        base = m[:-4]
        row = {
            "m": m, "e": base, "k": NAMES.get(base, base),
            "p": q.get("p"), "r": q.get("r"), "v": round(v, 0),
        }
        why, score = [], 0.0
        if hours > 0:
            pv = _num(prev_v.get(m))
            if pv is not None and v >= pv:
                per_h = (v - pv) / hours
                pace = v / 24.0
                if pace > 0:
                    spd = per_h / pace
                    if spd >= 1.6:
                        row["spd"] = round(spd, 2)
                        score += min(3.0, (spd - 1.0) * 1.2)
                        why.append("거래대금 ×%.1f 속도" % spd)
        kp = _num(kp_map.get(base))
        if kp is not None:
            row["kp"] = round(kp, 2)
            pk = _num(prev_kp.get(base))
            if pk is not None:
                d = kp - pk
                if abs(d) >= 0.05:
                    row["kpd"] = round(d, 3)
                    score += min(2.4, abs(d) * 5)
                    why.append("김프 %+.2f%%p 급변" % d)
            if abs(kp) >= 2.0:
                score += min(1.6, abs(kp) * 0.4)
                why.append("김프 %+.1f%%" % kp)
        if why:
            row["why"] = why
            row["s"] = round(score, 2)
            items.append(row)
        vol_top.append(row)
    items.sort(key=lambda r: -r.get("s", 0))
    out = items[:7]
    if len(out) < 5:      # 비교할 이전 값이 없을 때(첫 호출)는 거래대금 상위로 대신한다
        vol_top.sort(key=lambda r: -_num(r.get("v"), 0))
        have = {r["m"] for r in out}
        for row in vol_top:
            if len(out) >= 5:
                break
            if row["m"] in have:
                continue
            row = dict(row)
            row["why"] = ["24h 거래대금 %s USDT" % _compact(_num(row.get("v"), 0))]
            row["s"] = 0
            out.append(row)
    return out


def _pulse_temp(fng, btc, kimp, fund_rows):
    """공포·탐욕 + 펀딩 평균 + BTC 일봉 등락(UTC 0시·한국 09:00 리셋)을 0~100 온도로 묶는다."""
    parts, weights = [], []
    if fng and fng.get("v") is not None:
        parts.append(float(fng["v"]))
        weights.append(0.5)
    anns = [_num(r.get("ann")) for r in fund_rows]
    anns = [a for a in anns if a is not None]
    if anns:
        avg = sum(anns) / len(anns)
        parts.append(clamp_num((avg + 60.0) / 120.0 * 100.0, 0, 100))
        weights.append(0.25)
    if btc and _num(btc.get("r")) is not None:
        parts.append(clamp_num((_num(btc.get("r")) * 100.0 + 8.0) / 16.0 * 100.0, 0, 100))
        weights.append(0.25)
    if not parts:
        return None
    score = sum(p * w for p, w in zip(parts, weights)) / sum(weights)
    score = int(round(score))
    if score < 20:
        word, word_en, word_ja, word_tw, word_es = "극단적 공포", "Extreme fear", "極度の恐怖", "極度恐懼", "Miedo extremo"
    elif score < 40:
        word, word_en, word_ja, word_tw, word_es = "공포", "Fear", "恐怖", "恐懼", "Miedo"
    elif score < 60:
        word, word_en, word_ja, word_tw, word_es = "중립", "Neutral", "中立", "中立", "Neutral"
    elif score < 80:
        word, word_en, word_ja, word_tw, word_es = "탐욕", "Greed", "強欲", "貪婪", "Codicia"
    else:
        word, word_en, word_ja, word_tw, word_es = "극단적 탐욕", "Extreme greed", "極度の強欲", "極度貪婪", "Codicia extrema"
    return {"score": score, "word": word, "word_en": word_en, "word_ja": word_ja, "word_tw": word_tw, "word_es": word_es}


def clamp_num(v, a, b):
    return a if v < a else (b if v > b else v)


@app.get("/api/market-pulse")
def market_pulse():
    """10초 시황: 시장 온도 + 펀딩비 롱/숏 쏠림 + 거래대금·김프 급변.

    2026-12-23: 펀딩비 24종·시세를 예산 안에 못 받으면 502(pulse_unavailable)를 냈고
    Cloudflare 가 5xx 본문을 지워 레이더 기본 탭(⚡ 시황)이 '불러오지 못했어요'가 됐다.
    이제 200 JSON 만 내보낸다: 지난 시황이 있으면 바로(stale) 주고 새 값은 뒤에서 갱신하며,
    아직 아무 값도 없으면 warming:true 로 200 을 준다(화면이 잠시 뒤 다시 묻는다).
    """
    force = bool(request.args.get("force"))
    want_diag = bool(request.args.get("diag"))
    if not force:
        cached = _cache_read("pulse_resp", PULSE_RESP_TTL)
        if cached and cached.get("temp"):
            payload = dict(cached)
            payload["cached"] = True
            if want_diag:
                payload["diag"] = {}
            return jsonify(**payload)
    old = _cache_read_any("pulse_resp")
    has_old = bool(old and old.get("temp"))
    if has_old and not force:
        # 지난 시황을 바로 돌려주고 새 값은 뒤에서 한 번만 계산한다.
        _pulse_job_start()
        payload = dict(old)
        payload["cached"] = True
        payload["stale"] = True
        payload["refreshing"] = True
        return jsonify(**payload)
    # 콜드 요청(또는 ↻ 강제 갱신)만 새 계산 결과를 잠그고 기다린다.
    job = _pulse_job_start()
    job["event"].wait(PULSE_INLINE_WAIT)
    fresh = job["out"].get("payload")
    if fresh:
        payload = dict(fresh)
        if want_diag:
            payload["diag"] = job["out"].get("diag") or {}
        return jsonify(**payload)
    if has_old:
        payload = dict(old)
        payload["cached"] = True
        payload["stale"] = True
        payload["refreshing"] = job["thread"].is_alive()
        if want_diag:
            payload["diag"] = job["out"].get("diag") or {}
        return jsonify(**payload)
    empty = {
        "ok": True, "ts": int(time.time()), "warming": True, "partial": True, "cached": False,
        "temp": {}, "funding": {"n": 0, "avg": 0, "avgAnn": 0, "stale": False},
        "long": [], "short": [], "flow": [],
    }
    if want_diag:
        empty["diag"] = job["out"].get("diag") or {}
    return jsonify(**empty)


_PULSE_JOB = {"current": None}
_PULSE_JOB_LOCK = threading.Lock()


def _pulse_job_start():
    """시황 계산을 뒤에서 한 번만 돌린다(단일 실행). 이미 돌고 있으면 그 작업을 돌려준다."""
    with _PULSE_JOB_LOCK:
        job = _PULSE_JOB.get("current")
        if job and job["thread"].is_alive():
            return job
        ev = threading.Event()
        out = {}

        def run():
            try:
                out["payload"], out["diag"] = _pulse_compute()
            except Exception:  # noqa: BLE001
                out["payload"], out["diag"] = None, None
            finally:
                ev.set()

        t = threading.Thread(target=run, name="pulse-refresh", daemon=True)
        job = {"event": ev, "out": out, "thread": t}
        _PULSE_JOB["current"] = job
        t.start()
        return job


def _pulse_compute():
    """시황 응답 한 벌을 만든다(펀딩비·시세·김프·공포탐욕). 펀딩비를 하나도 못 받으면 (None, diag)."""
    started = time.time()

    def _quotes_kimp():
        """시세를 한 번 받고(최대 4초) 그걸로 김프까지 계산한다(최대 2.5초)."""
        quotes = _bounded_call(fetch_quotes, 4.0)
        kimp = _bounded_call(lambda: _pulse_kimp(quotes), 2.5)
        return quotes, kimp

    # 곁들이는 항목(시세·김프)이 OKX 지연에 끌려 시황 전체를 늦추지 않게 시간을 묶어 둔다.
    jobs = {
        "fund": fetch_funding,
        "fng": lambda: _bounded_call(fetch_fng, 3.2),
        "qk": _quotes_kimp,
    }
    got = {}
    futs = {}
    ex = ThreadPoolExecutor(max_workers=4)
    try:
        for name, fn in jobs.items():
            futs[ex.submit(fn)] = name
        for fut in as_completed(futs, timeout=PULSE_DEADLINE):
            name = futs[fut]
            try:
                got[name] = fut.result()
            except Exception:  # noqa: BLE001
                got[name] = None
    except FuturesTimeout:
        pass
    finally:
        for fut in futs:
            fut.cancel()
        ex.shutdown(wait=False)

    qk = got.get("qk") or (None, None)
    quotes = qk[0] or {}
    kimp = qk[1] or {}
    fund_d = got.get("fund") or {}
    diag = {
        "fund_rows": len(fund_d.get("rows") or []), "fund_src": fund_d.get("src"),
        "fund_stale": bool(fund_d.get("stale")),
        "quotes": bool(quotes.get("q") if isinstance(quotes, dict) else None),
        "kimp": bool(kimp), "fng": bool(got.get("fng")),
        "okx_cooling": int(max(0.0, _OKX_BULK_DOWN_UNTIL - time.time())),
        "bg_cooling": int(max(0.0, _BG_BULK_DOWN_UNTIL - time.time())),
        "okx_last": _BULK_DIAG["last_okx"], "bg_last": _BULK_DIAG["last_bg"],
        "ms": int((time.time() - started) * 1000),
    }

    fund = got.get("fund") or {}
    rows = list(fund.get("rows") or [])
    if not rows:
        return None, diag
    qmap = {q.get("m"): q for q in (quotes.get("q") or [])}
    for r in rows:
        q = qmap.get(r.get("m")) or {}
        r["p"] = q.get("p")
        r["r"] = q.get("r")
    fng = got.get("fng")
    kp_map = kimp.get("kp") or {}
    btc = qmap.get("BTCUSDT") or {}

    anns = sorted(rows, key=lambda r: -(_num(r.get("ann"), 0) or 0))
    longs = [r for r in anns if (_num(r.get("ann"), 0) or 0) > 0][:5]
    shorts = [r for r in sorted(rows, key=lambda r: (_num(r.get("ann"), 0) or 0)) if (_num(r.get("ann"), 0) or 0) < 0][:5]
    avg_ann = sum((_num(r.get("ann"), 0) or 0) for r in rows) / float(len(rows))

    payload = {
        "ok": True,
        "ts": int(time.time()),
        "ms": int((time.time() - started) * 1000),
        "temp": {
            "fng": fng,
            "btc": {"m": "BTCUSDT", "p": btc.get("p"), "r": btc.get("r"), "v": btc.get("v")},
            "fx": kimp.get("fx"),
            "fxSrc": kimp.get("src"),
            "fxStale": bool(kimp.get("stale")),
            "kimp": _num(kp_map.get("BTC")),
            "nKimp": len(kp_map),
            "score": _pulse_temp(fng, btc, kimp, rows),
        },
        "funding": {
            "n": len(rows),
            "avg": round(avg_ann / (24.0 / 8.0) / 365.0, 4),
            "avgAnn": round(avg_ann, 1),
            "stale": bool(fund.get("stale")),
            "src": fund.get("src"),
        },
        "long": longs,
        "short": shorts,
        "flow": _pulse_flow(quotes, kp_map, _pulse_prev(), int(time.time())),
        "cached": False,
    }
    # 다음 호출의 거래대금·김프 변화량을 재려고 지금 값을 남긴다.
    try:
        top = sorted((q for q in quotes.get("q") or [] if q.get("v")),
                     key=lambda q: -(_num(q.get("v"), 0) or 0))[:180]
        _cache_write("pulse_prev", {
            "ts": int(time.time()),
            "v": {q["m"]: q["v"] for q in top},
            "kp": {k: v for k, v in list(kp_map.items())[:400]},
        })
    except Exception:  # noqa: BLE001
        pass
    if payload["temp"]["score"]:
        _cache_write("pulse_resp", payload)
    return payload, diag


# --------------------------------------------------------------------------- 텔레그램 실시간 알림
# 차트를 꺼 두어도 그어 둔 수평선·추세선에 가격이 닿거나 넘으면 텔레그램으로 알린다.
#  - 봇 토큰은 환경변수 TELEGRAM_BOT_TOKEN 으로만 받는다. 값은 응답·로그·화면에 내보내지 않는다.
#    토큰이 없어도 앱은 그대로 돌고, 화면에는 "운영자가 봇 설정 중" 안내만 나간다.
#  - 알림·연동 정보는 DATA_DIR/alerts.json 한 파일에 flock 을 걸고 쓴다(gunicorn 워커 2개가 공유).
#  - 가격 감시 스레드는 워커 하나만 돈다(alerts.loop.lock 을 비차단 flock 으로 잡은 쪽).
#  - 무료 Render 는 15분쯤 놀면 프로세스가 잠들어 감시도 멈춘다. /healthz 를 주기적으로
#    찔러 두면 깨어 있으므로 README 에 적어 두었다.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
PRO_ACCESS_CODES = tuple(c.strip() for c in os.environ.get("PRO_ACCESS_CODES", "").split(",") if c.strip())
PUBLIC_URL = (os.environ.get("PUBLIC_URL", "https://aichartping.com").strip()
              or "https://aichartping.com").rstrip("/")
ALERTS_PATH = os.path.join(DATA_DIR, "alerts.json")
ALERTS_LOCK_PATH = os.path.join(DATA_DIR, "alerts.lock")
ALERTS_LOOP_LOCK_PATH = os.path.join(DATA_DIR, "alerts.loop.lock")
ALERTS_LOCK = threading.Lock()
ALERTS_INTERVAL = 30          # 가격 감시 주기(초)
ALERTS_MAX_FREE = 2           # 무료로 동시에 켜 둘 수 있는 알림 수
ALERTS_MAX_KEEP = 600         # 파일이 무한정 커지지 않게 보관하는 알림 수
ALERTS_KEEP_SEC = 7 * 86400   # 울린 알림은 이만큼만 남긴다
ALERTS_LINK_TTL = 1800        # 연동 코드 유효 시간(초)
ALERTS_TRIES_MAX = 5          # 발송 실패를 이만큼 견디고 포기
ALERTS_REPLAY_GAP = ALERTS_INTERVAL + 10   # 확인 간격이 이보다 벌어지면 잠든 사이 봉을 되짚는다
ALERTS_REPLAY_BARS_MAX = 300  # 되짚을 때 받는 봉 수 상한(OKX candles 최대치)
ALERTS_REPLAY_KEEP = 86400    # 되짚기 실행 기록을 남겨 두는 시간(초) — /api/alerts/health 가 읽는다
ALERTS_COND_KINDS = ("kimp", "rsi", "vol")   # 선이 아니라 '값'으로 판정하는 조건 알림
ALERT_REPEAT_SECS = (0, 300, 600)             # 반복 주기(초) — 0 은 1회만, 300·600 은 5분·10분마다
ALERTS_VOL_BARS = 20          # 거래대금 급증을 견줄 직전 봉 수
ALERTS_BAR_TTL = 15           # 조건 판정용 봉 15초 캐시(30초 감시에서 중복 요청을 막는다)
# ── 전체 코인 급락·급등 알림 ─────────────────────────────
# 종목을 하나하나 고르지 않아도, 정한 시간 창 동안 크게 움직인 코인을 한 번에 알린다.
# 24시간 창은 거래소가 주는 등락률을 그대로 쓰고, 15분·1시간 창은 감시 스레드가 모은
# 가격 표본으로 잰다(표본의 기준점은 저장소에 남겨 재배포 뒤에도 바로 쓴다).
ALERTS_ALLCOIN_WINDOWS = (900, 3600, 86400)        # 15분 · 1시간 · 24시간
ALERTS_ALLCOIN_COOLDOWNS = (900, 1800, 3600)       # 같은 코인·같은 방향 반복을 막는 시간
ALERTS_ALLCOIN_WINDOW_DEF = 3600
ALERTS_ALLCOIN_THRESHOLD_DEF = 5.0                 # %
ALERTS_ALLCOIN_COOLDOWN_DEF = 1800
ALERTS_ALLCOIN_MAX_LINES = 5                       # 한 통에 적는 코인 수
ALERTS_ALLCOIN_MIN_VOL_USD = 1_000_000             # 거래대금 하한(달러) — 잡코인 소음 줄이기
ALERTS_ALLCOIN_MIN_VOL_KRW = 2_000_000_000         # 거래대금 하한(원)
ALERTS_ALLCOIN_MAX_COINS = 240
ALERTS_SCAN_KEEP = 7500        # 가격 표본을 두는 시간(125분) — 1시간 창 기준점이 재배포 뒤에도 살아남게
ALERTS_SCAN_STEP = 60          # 표본 간격(초)
ALERTS_SCAN_BASE_GRACE = 45    # 기준점을 '창 시작'보다 살짝 뒤까지 허용(초)
ALERTS_SCAN_BASE_SLACK = 2.0   # 기준점 나이가 창의 몇 배까지 늘어나도 되는지
_SCAN_HIST = {}                # market -> [[ts, price], ...] (감시 스레드만 쓴다)
_SCAN_STATE = {"at": 0, "coins": 0, "err": ""}
TG_TIMEOUT = 8
# 텔레그램 연동·알림의 영구 백업 — Render 무료 서버는 재배포할 때 DATA_DIR(/tmp)이 비어
# 연결(chat_id)·알림 규칙이 사라진다. 그래서 바뀔 때마다 @ljh5494 의 비공개 Gist(또는
# 비공개 저장소 파일)에 JSON 한 벌을 올려 두고, 서버가 뜰 때 그것부터 되살린다.
#   ALERTS_BACKUP_GIST_ID + ALERTS_BACKUP_TOKEN   (Gist 한 파일)
#   ALERTS_BACKUP_REPO=owner/name + GITHUB_TOKEN  (저장소 파일, ALERTS_BACKUP_PATH)
# 토큰·Gist ID 는 응답·로그·화면 어디에도 내보내지 않는다. 둘 다 없으면 백업은 조용히 꺼진다.
ALERTS_BACKUP_GIST_ID = os.environ.get("ALERTS_BACKUP_GIST_ID", "").strip()
ALERTS_BACKUP_REPO = os.environ.get("ALERTS_BACKUP_REPO", "").strip()
ALERTS_BACKUP_TOKEN = (os.environ.get("ALERTS_BACKUP_TOKEN")
                       or os.environ.get("GITHUB_TOKEN") or "").strip()
ALERTS_BACKUP_PATH = (os.environ.get("ALERTS_BACKUP_PATH", "chartping-alerts.json").strip()
                      or "chartping-alerts.json")
ALERTS_BACKUP_OFF = os.environ.get("ALERTS_BACKUP", "1") == "0"
ALERTS_BACKUP_GIST_FILE = "chartping-alerts.json"
ALERTS_BACKUP_MIN_GAP = 60       # 저장이 몰려도 GitHub 에 이 간격보다 자주 올리지 않는다(2026-12-22 5→60초)
ALERTS_BACKUP_GH = "https://api.github.com"
_BACKUP = {"mode": "", "started": False, "thread": None, "kicklock": threading.Lock(),
           "running": False, "again": False, "restoreTried": False,
           "seqSaved": 0, "seqPushed": 0,
           "lastAt": 0.0, "okAt": 0, "err": "", "restoredAt": 0, "restored": 0,
           "pushed": 0, "skipped": 0, "fail": 0, "sha": "", "http": 0}
_BOT_INFO = {"at": 0.0, "username": None, "enabled": False, "why": ""}
_WATCHER = {"thread": None, "owner": False}
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # 0·O·1·I 는 뺀다(손으로 옮겨 적기 쉽게)


def _alerts_blank():
    return {"seq": 0, "alerts": [], "links": {}, "clients": {}, "replays": {}, "tg": {"offset": 0}}


def _alerts_norm(d):
    """어떤 모양의 dict 든 저장소 모양으로 맞춘다(파일·원격 백업 공통)."""
    base = _alerts_blank()
    if not isinstance(d, dict):
        return base
    base.update(d)
    if not isinstance(base.get("alerts"), list):
        base["alerts"] = []
    for key in ("links", "clients", "replays"):
        if not isinstance(base.get(key), dict):
            base[key] = {}
    if not isinstance(base.get("tg"), dict):
        base["tg"] = {"offset": 0}
    if not isinstance(base.get("scanb"), dict):
        base.pop("scanb", None)
    return base


def _alerts_read():
    """알림 저장소를 읽는다. 깨졌거나 없으면 빈 저장소."""
    try:
        with open(ALERTS_PATH, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        if isinstance(d, dict):
            return _alerts_norm(d)
    except Exception:  # noqa: BLE001
        pass
    return _alerts_blank()


def _alerts_save(store, notify=True):
    try:
        # savedAt·rev 는 '어느 사본이 최신인가'를 가리는 표식이다(원격 백업과 견줄 때 쓴다).
        store["savedAt"] = int(time.time())
        store["rev"] = int(_num(store.get("rev"), 0) or 0) + 1
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, "alerts.%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(store, fp, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, ALERTS_PATH)
    except Exception:  # noqa: BLE001
        pass
    if notify:
        _backup_note_save()


# 30초 감시 틱(_alerts_tick)이 매 차수 바꾸기만 하는 '확인용' 값. 이 값만 달라진 저장은
# Gist 백업을 깨우지 않는다 — 예전에는 이것 때문에 30초마다 올려 시간당 100회 한도를 다 썼다.
_ALERT_TICK_FIELDS = ("lastCheck", "lastPx", "lastValue", "scanCoins", "scanHits")


def _alerts_backup_sig(store):
    """백업할 '의미 있는 내용'만 추린 지문 — 틱 확인용 값·기준점 캐시(scanb)·savedAt/rev 는 뺀다."""
    if not isinstance(store, dict):
        return ""
    view = {}
    for key, val in store.items():
        if key in ("savedAt", "rev", "scanb"):
            continue
        if key == "alerts" and isinstance(val, list):
            view[key] = [
                ({k: v for k, v in a.items() if k not in _ALERT_TICK_FIELDS} if isinstance(a, dict) else a)
                for a in val
            ]
        else:
            view[key] = val
    try:
        return json.dumps(view, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:  # noqa: BLE001
        return repr(view)


# ── 영구 백업(비공개 Gist · 비공개 저장소) ────────────────────
def _backup_mode():
    """켜져 있으면 'gist' 또는 'repo', 아니면 ''."""
    if ALERTS_BACKUP_OFF or not ALERTS_BACKUP_TOKEN:
        return ""
    if ALERTS_BACKUP_GIST_ID:
        return "gist"
    if ALERTS_BACKUP_REPO and "/" in ALERTS_BACKUP_REPO:
        return "repo"
    return ""


def _backup_headers():
    return {
        "Authorization": "Bearer " + ALERTS_BACKUP_TOKEN,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "chartping-alerts-backup",
    }


# ── GitHub 403(레이트리밋) 백오프 ───────────────────────────────
# Gist 쓰기(gist_update)는 시간당 100회 제한이 있고, 넘기면 403 + Retry-After 또는
# X-RateLimit-Reset 헤더가 온다. 그 시각까지는 push 를 건너뛰고(헤더가 없으면 기본
# 안전 백오프 60초), 30초마다 도는 감시 루프에서 때가 됐는지 보고 다시 올린다.
# 워커가 둘이라 파일로도 공유해 한 워커가 쉬면 다른 워커도 같이 쉰다.
GIST_403_BACKOFF = 60          # 헤더가 없는 403 의 기본 안전 백오프(초)
GIST_403_BACKOFF_MAX = 3600    # 헤더의 시각이 이상하게 멀어도 이 이상은 쉬지 않는다
GIST_BACKOFF_FILE = "gist_backoff.json"
_GIST_BACKOFF = {"until": 0.0, "at": 0, "wait": 0}
_GIST_BACKOFF_LOCK = threading.Lock()


def _gist_backoff_path():
    return os.path.join(DATA_DIR, GIST_BACKOFF_FILE)


def _gist_backoff_until():
    """403 백오프가 끝나는 시각(epoch 초) — 메모리와 워커 공유 파일 중 더 늦은 쪽."""
    until = float(_GIST_BACKOFF.get("until") or 0.0)
    try:
        with open(_gist_backoff_path(), "r", encoding="utf-8") as fp:
            row = json.load(fp)
        if isinstance(row, dict):
            until = max(until, float(row.get("until") or 0.0))
    except Exception:  # noqa: BLE001
        pass
    return until


def _gist_backoff_remaining(now=None):
    """403 백오프가 남은 초(0 이면 지금 올려도 된다)."""
    now = time.time() if now is None else float(now)
    return max(0.0, _gist_backoff_until() - now)


def _gist_backoff_clear():
    """403 백오프를 지운다(점검·테스트용)."""
    with _GIST_BACKOFF_LOCK:
        _GIST_BACKOFF.update({"until": 0.0, "at": 0, "wait": 0})
    try:
        os.remove(_gist_backoff_path())
    except Exception:  # noqa: BLE001
        pass


def _gist_backoff_note(res, now=None):
    """Gist 403 응답을 받으면 헤더에서 쉴 시각을 읽어 기록하고 그 초를 돌려준다.

    Retry-After(초 또는 HTTP 날짜) → X-RateLimit-Reset(epoch 초) → 기본 안전 백오프(60초).
    """
    now = time.time() if now is None else float(now)
    wait = float(GIST_403_BACKOFF)
    headers = getattr(res, "headers", None)

    def _h(name):
        if not headers:
            return None
        try:
            v = headers.get(name)
        except Exception:  # noqa: BLE001
            v = None
        if v is None:
            try:
                for k, vv in headers.items():
                    if str(k).lower() == name.lower():
                        return vv
            except Exception:  # noqa: BLE001
                pass
        return v

    retry_after = _h("Retry-After")
    if retry_after is not None and str(retry_after).strip():
        s = str(retry_after).strip()
        try:
            wait = max(1.0, float(s))
        except (TypeError, ValueError):
            try:
                dt = parsedate_to_datetime(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                wait = max(1.0, dt.timestamp() - now)
            except Exception:  # noqa: BLE001
                pass
    else:
        reset = _h("X-RateLimit-Reset")
        if reset is not None and str(reset).strip():
            try:
                r = float(str(reset).strip())
                if r > now:
                    wait = max(1.0, r - now + 2.0)     # 리셋 직전에 걸치지 않게 2초 여유
            except (TypeError, ValueError):
                pass
    wait = min(max(1.0, wait), float(GIST_403_BACKOFF_MAX))
    until = now + wait
    with _GIST_BACKOFF_LOCK:
        _GIST_BACKOFF.update({"until": max(float(_GIST_BACKOFF.get("until") or 0.0), until),
                              "at": int(now), "wait": int(round(wait))})
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = _gist_backoff_path() + ".%d.tmp" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump({"until": _GIST_BACKOFF["until"], "at": int(now),
                           "wait": int(round(wait))}, fp)
            os.replace(tmp, _gist_backoff_path())
        except Exception:  # noqa: BLE001
            pass
    return wait


def _backup_remote_url():
    if _backup_mode() == "gist":
        return ALERTS_BACKUP_GH + "/gists/" + ALERTS_BACKUP_GIST_ID
    return ALERTS_BACKUP_GH + "/repos/" + ALERTS_BACKUP_REPO + "/contents/" + ALERTS_BACKUP_PATH


def _backup_fetch(timeout=8):
    """원격 백업을 읽어 (저장소, 사유) 로 돌려준다. 없거나 실패하면 (None, 사유)."""
    mode = _backup_mode()
    if not mode:
        return None, "off"
    try:
        res = requests.get(_backup_remote_url(), headers=_backup_headers(), timeout=timeout)
        if res.status_code == 404:
            return None, "not_found"
        if res.status_code in (401, 403):
            return None, "auth"
        res.raise_for_status()
        data = res.json() or {}
        if mode == "gist":
            files = data.get("files") or {}
            row = files.get(ALERTS_BACKUP_GIST_FILE) or (next(iter(files.values())) if files else {}) or {}
            body = row.get("content")
            if body is None and row.get("raw_url"):
                body = requests.get(row["raw_url"], timeout=timeout).text
        else:
            _BACKUP["sha"] = str(data.get("sha") or "")
            body = base64.b64decode(data.get("content") or "").decode("utf-8", "replace")
        if not body:
            return None, "empty"
        try:
            store = _alerts_norm(json.loads(body))
        except Exception:  # noqa: BLE001
            return None, "bad_json"
        return store, "ok"
    except Exception as exc:  # noqa: BLE001
        _BACKUP["err"] = str(exc)[:120]
        return None, "net"


def _backup_has_content(store):
    return bool(isinstance(store, dict) and (store.get("alerts") or store.get("clients") or store.get("links")))


def _backup_newer(remote, local):
    """원격이 '내용이 있고' 더 새로울 때만 True. 빈 원격(savedAt 만 있는)은 언제나 로컬이 이긴다."""
    if not _backup_has_content(remote):
        return False
    r = _num((remote or {}).get("savedAt")) or 0
    l = _num((local or {}).get("savedAt")) or 0
    return r > l


def _backup_pick(local, remote):
    """둘 중 어느 사본이 최신인지 — 'remote' · 'local' · 'same'."""
    if not isinstance(remote, dict):
        return "local"
    if not _backup_has_content(remote):
        return "local" if _backup_has_content(local) else "same"
    if _backup_newer(remote, local):
        return "remote"
    if _backup_has_content(local):
        return "local"
    return "same"


def _backup_payload(store=None):
    """올릴 JSON 글. 저장 시각은 넣지 않는다(올리는 사이 값이 흔들리지 않게)."""
    store = store if isinstance(store, dict) else _alerts_read()
    return json.dumps(store, ensure_ascii=False, separators=(",", ":"))


def _backup_put(store=None, timeout=10):
    """원격에 한 벌 올린다. 원격이 더 새로우면 올리지 않는다(다른 워커·이전 배포가 덮어쓰지 않게)."""
    mode = _backup_mode()
    if not mode:
        return False
    if _gist_backoff_remaining() > 0:
        return False                              # 403 레이트리밋 백오프 중 — 아껴 둔다
    store = store if isinstance(store, dict) else _alerts_read()
    remote, why = _backup_fetch(timeout=timeout)   # 올리기 전에 최신 여부를 먼저 본다
    if _backup_newer(remote, store):
        _BACKUP["skipped"] = int(_BACKUP.get("skipped") or 0) + 1
        _BACKUP["err"] = "remote_newer"
        return False
    body = _backup_payload(store)
    res = None
    for attempt in range(2):
        if mode == "gist":
            res = requests.patch(_backup_remote_url(), headers=_backup_headers(), timeout=timeout,
                                 json={"files": {ALERTS_BACKUP_GIST_FILE: {"content": body}}})
        else:
            payload = {"message": "chartping alerts backup %s" % datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "content": base64.b64encode(body.encode("utf-8")).decode("ascii")}
            if _BACKUP.get("sha"):
                payload["sha"] = _BACKUP["sha"]
            res = requests.put(_backup_remote_url(), headers=_backup_headers(), timeout=timeout, json=payload)
            if res.status_code in (409, 422):          # 다른 쪽이 먼저 올렸다 — sha 를 다시 받아 한 번 더
                _BACKUP["sha"] = ""
                _backup_fetch(timeout=timeout)
                continue
            break
        if res.status_code in (409, 423) and attempt == 0:
            time.sleep(1.5)                           # 워커 둘이 동시에 올렸다 — 조금 뒤 한 번 더
            continue
        break
    if res is not None and mode == "gist" and res.status_code in (409, 423):
        _BACKUP["skipped"] = int(_BACKUP.get("skipped") or 0) + 1
        _BACKUP["err"] = "http %s" % res.status_code
        return False
    if res is not None:
        _BACKUP["http"] = int(res.status_code)       # 점검용 — 응답 코드만 남긴다(내용은 안 남김)
    if res is not None and res.status_code in (403, 429):
        _gist_backoff_note(res)                      # 레이트리밋 — 헤더가 가리키는 시각까지 쉰다
        _BACKUP["err"] = "http %s" % res.status_code
        return False
    if res.status_code >= 400:
        _BACKUP["err"] = "http %s" % res.status_code
        return False
    try:
        out = res.json() or {}
        if mode == "repo":
            _BACKUP["sha"] = str(((out.get("content") or {}).get("sha")) or "")
    except Exception:  # noqa: BLE001
        pass
    _BACKUP.update({"okAt": int(time.time()), "err": "", "fail": 0})
    _BACKUP["pushed"] = int(_BACKUP.get("pushed") or 0) + 1
    return True


def _backup_restore(force=False):
    """서버가 뜰 때(또는 강제로) 원격 사본을 되살린다. 되살렸으면 True."""
    if not _backup_mode():
        return False
    remote, why = _backup_fetch()
    if not isinstance(remote, dict):
        _BACKUP["err"] = why if why != "not_found" else ""
        return False
    local = _alerts_read()
    pick = _backup_pick(local, remote)
    if pick == "remote":
        def fn(store):
            store.clear()
            store.update(remote)
            return True
        _alerts_update(fn)
        _BACKUP["restored"] = int(_BACKUP.get("restored") or 0) + 1
        _BACKUP["restoredAt"] = int(time.time())
        _backup_state_write()
        return True
    if pick == "local":
        _backup_kick()                   # 로컬이 더 새롭다 — 원격을 이쪽으로 맞춘다
    return False


def _backup_note_save():
    """저장이 일어났다는 신호만 남긴다(파일 잠금 안에서 네트워크를 타지 않는다)."""
    if _BACKUP["mode"] or _backup_mode():
        _BACKUP["seqSaved"] = int(_BACKUP.get("seqSaved") or 0) + 1
        _backup_kick()


def _backup_heartbeat():
    """감시 루프가 도는 김에 한 번 — 아직 못 올린 저장이 있으면 여기서 직접 올린다.

    요청·스레드에 기대지 않고 30초마다 도는 감시 스레드가 책임지므로, 워커 안에서
    짧은 스레드가 못 뜨는 상황에서도 백업이 멈추지 않는다. 403 백오프 중에는 건너뛰고
    때가 되면(백오프 끝) 이 30초 루프가 다시 올린다.
    """
    if not _backup_mode():
        return False
    if int(_BACKUP.get("seqSaved") or 0) <= int(_BACKUP.get("seqPushed") or 0):
        return False
    if _BACKUP.get("running"):
        return False                       # 이미 올리는 중
    if _gist_backoff_remaining() > 0:
        return False                       # 403 레이트리밋 백오프 — 때가 되면 다시
    if (time.time() - float(_BACKUP.get("lastAt") or 0)) < ALERTS_BACKUP_MIN_GAP:
        return False                       # 최소 간격(60초) 안 — 조금 뒤에
    seq = int(_BACKUP.get("seqSaved") or 0)
    _BACKUP["lastAt"] = time.time()
    ok = _backup_put(timeout=6)
    if ok:
        _BACKUP["seqPushed"] = max(int(_BACKUP.get("seqPushed") or 0), seq)
    _backup_state_write()
    return ok


def _backup_kick():
    """백업 한 번을 '짧게 사는 스레드'로 띄운다.

    예전처럼 오래 사는 작업 스레드 하나에 기대지 않는다. gunicorn 워커 안에서 그 스레드가
    한 번이라도 죽으면 그 워커의 백업이 영영 멈추기 때문이다. 지금은 저장이 일어날 때마다
    새 스레드가 한 번 올리고 끝나며, 올리는 중에 또 저장되면 한 번 더 올린다(합치기).
    """
    if not _backup_mode():
        return False
    lock = _BACKUP["kicklock"]
    with lock:
        if _BACKUP.get("running"):
            _BACKUP["again"] = True
            return False
        _BACKUP["running"] = True

    def run():
        try:
            while True:
                with lock:
                    _BACKUP["again"] = False
                if _gist_backoff_remaining() > 0:
                    # 403 백오프 — 여기서 오래 재우지 않고 물러난다. 30초 감시 루프가 때가 되면 다시 올린다.
                    with lock:
                        _BACKUP["running"] = False
                    return
                gap = ALERTS_BACKUP_MIN_GAP - (time.time() - float(_BACKUP.get("lastAt") or 0))
                if gap > 0:
                    time.sleep(gap)
                    continue                       # 자는 사이 생긴 백오프·again 을 위에서 다시 본다
                _BACKUP["lastAt"] = time.time()
                seq = int(_BACKUP.get("seqSaved") or 0)
                if _backup_put():
                    _BACKUP["seqPushed"] = max(int(_BACKUP.get("seqPushed") or 0), seq)
                _backup_state_write()
                with lock:
                    if not _BACKUP.get("again"):
                        _BACKUP["running"] = False
                        return
        except Exception as exc:  # noqa: BLE001
            _BACKUP["err"] = str(exc)[:120]
            _backup_state_write()
            with lock:
                _BACKUP["running"] = False

    try:
        threading.Thread(target=run, name="alerts-backup", daemon=True).start()
    except Exception as exc:  # noqa: BLE001
        _BACKUP["err"] = str(exc)[:120]
        with lock:
            _BACKUP["running"] = False
        return False
    return True


def _backup_start():
    """앱이 뜨면 먼저 원격 사본을 되살리고, 그 뒤로는 바뀔 때마다 올린다."""
    _BACKUP["mode"] = _backup_mode()
    if not _BACKUP["mode"] or _BACKUP["started"]:
        return False

    def boot():
        try:
            _backup_restore()
        except Exception as exc:  # noqa: BLE001
            _BACKUP["err"] = str(exc)[:120]
        # 한 번은 올려 본다 — 토큰이 살아 있는지(/api/alerts/backup 의 lastOkAt) 바로 보이게.
        # 원격이 더 새로우면 _backup_put 이 스스로 건넌다.
        _backup_kick()

    _BACKUP["started"] = True
    try:
        th = threading.Thread(target=boot, name="alerts-backup-boot", daemon=True)
        th.start()
        _BACKUP["thread"] = th
    except Exception:  # noqa: BLE001
        _BACKUP["started"] = False
        return False
    return True


def _backup_lazy():
    """요청이 들어올 때 한 번 — 뜰 때 되살리기가 실패했거나 빈 저장소면 원격 사본을 다시 확인한다."""
    if _BACKUP.get("restoreTried") or not _backup_mode():
        return
    _BACKUP["restoreTried"] = True
    store = _alerts_read()
    if store.get("alerts") or store.get("clients") or store.get("links"):
        return

    def run():
        try:
            _backup_restore()
        except Exception as exc:  # noqa: BLE001
            _BACKUP["err"] = str(exc)[:120]

    try:
        threading.Thread(target=run, name="alerts-backup-restore", daemon=True).start()
    except Exception:  # noqa: BLE001
        pass


@app.before_request
def _backup_lazy_hook():
    """뜰 때 되살리기를 놓쳐도, 첫 요청에서 한 번 더 원격 사본을 확인한다(응답을 막지 않는다)."""
    try:
        _backup_lazy()
    except Exception:  # noqa: BLE001
        pass
    return None


def _backup_state_path():
    return os.path.join(DATA_DIR, "backup_status.json")


def _backup_state_write():
    """백업 상태를 파일에도 적는다 — 워커가 둘이라 메모리 카운터만 보면 어느 워커가 답했는지에 따라 달라진다."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = _backup_state_path() + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump({"okAt": _BACKUP.get("okAt") or 0, "err": _BACKUP.get("err") or "",
                       "pushed": int(_BACKUP.get("pushed") or 0),
                       "skipped": int(_BACKUP.get("skipped") or 0),
                       "restored": int(_BACKUP.get("restored") or 0),
                       "restoredAt": _BACKUP.get("restoredAt") or 0,
                       "http": int(_BACKUP.get("http") or 0),
                       "at": int(time.time())}, fp)
        os.replace(tmp, _backup_state_path())
    except Exception:  # noqa: BLE001
        pass


def _backup_state_read():
    try:
        with open(_backup_state_path(), "r", encoding="utf-8") as fp:
            d = json.load(fp)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _backup_status():
    """밖으로 내보내는 백업 상태(토큰·Gist ID 는 넣지 않는다)."""
    saved = _backup_state_read()               # 워커가 여럿이라 지금까지의 기록은 파일에서 읽는다
    ok_at = max(int(_BACKUP.get("okAt") or 0), int(saved.get("okAt") or 0))
    restored_at = max(int(_BACKUP.get("restoredAt") or 0), int(saved.get("restoredAt") or 0))
    err = _BACKUP.get("err") or saved.get("err") or ""
    return {
        "enabled": bool(_backup_mode()),
        "mode": _backup_mode(),
        "lastOkAt": ok_at or None,
        "lastError": err,
        "lastHttp": int(_BACKUP.get("http") or saved.get("http") or 0) or None,
        "restoredAt": restored_at or None,
        "restored": int(_BACKUP.get("restored") or 0) + int(saved.get("restored") or 0),
        "pushed": int(_BACKUP.get("pushed") or 0) + int(saved.get("pushed") or 0),
        "skipped": int(_BACKUP.get("skipped") or 0) + int(saved.get("skipped") or 0),
        "started": bool(_BACKUP.get("started")),
        "running": bool(_BACKUP.get("running")),
        "backoffSec": int(_gist_backoff_remaining() + 0.999) or 0,
        "pid": os.getpid(),
    }


class _AlertLimit(Exception):
    """무료 알림 개수를 넘겼을 때. 라우트에서 402 로 돌려준다."""

    def __init__(self, used=ALERTS_MAX_FREE, max_free=ALERTS_MAX_FREE):
        super().__init__("limit_reached")
        self.used = used
        self.max_free = max_free


def _alerts_update(fn, tick=False):
    """잠금 안에서 저장소를 읽어 fn(store) 를 부르고 저장한다. fn 이 예외를 던지면 저장하지 않는다.

    tick=True 는 30초 감시 틱의 저장 — lastCheck·lastPx·lastValue·scanCoins·scanHits 와
    기준점 캐시(scanb)만 달라졌으면 파일은 저장하되 Gist 백업은 깨우지 않는다.
    알림 생성·수정·삭제·발송 상태 변경처럼 의미 있는 변경이 있을 때만 올린다.
    """
    lockf = None
    with ALERTS_LOCK:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(ALERTS_LOCK_PATH, "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            store = _alerts_read()
            before = _alerts_backup_sig(store) if tick else None
            out = fn(store)
            notify = (not tick) or (_alerts_backup_sig(store) != before)
            _alerts_save(store, notify=notify)
            return out
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:  # noqa: BLE001
                pass


def _alerts_gc(store, now=None):
    """오래된 것들을 버린다 — 울린 지 7일 지난 알림, 만료된 연동 코드, 넘치게 쌓인 알림."""
    now = int(now or time.time())
    keep, dropped = [], []
    for a in store.get("alerts") or []:
        if not isinstance(a, dict):
            continue
        if a.get("triggered") and (now - int(_num(a.get("firedAt"), now) or now)) > ALERTS_KEEP_SEC:
            dropped.append(a)
            continue
        keep.append(a)
    if len(keep) > ALERTS_MAX_KEEP:
        keep.sort(key=lambda a: int(_num(a.get("createdAt"), 0) or 0))
        keep = keep[-ALERTS_MAX_KEEP:]
    store["alerts"] = keep
    # 되짚기 실행 기록도 하루가 지나면 버린다(운영 점검이 보는 값이라 무한정 두지 않는다).
    book = store.get("replays")
    if isinstance(book, dict):
        for key in [k for k, v in book.items()
                    if not isinstance(v, dict)
                    or (now - int(_num(v.get("at"), 0) or 0)) > ALERTS_REPLAY_KEEP]:
            book.pop(key, None)
        store["replays"] = book
    links = {}
    for code, row in (store.get("links") or {}).items():
        if not isinstance(row, dict):
            continue
        if row.get("chatId"):
            links[code] = row                     # 이미 연결된 코드는 남긴다(재확인용)
        elif (now - int(_num(row.get("at"), 0) or 0)) < ALERTS_LINK_TTL:
            links[code] = row
    store["links"] = links
    return store


# ── 텔레그램 API ──────────────────────────────────────────────
def _tg_call(method, params=None, timeout=TG_TIMEOUT):
    """텔레그램 봇 API 호출. 실패하면 예외. 토큰은 주소에만 쓰고 어디에도 남기지 않는다."""
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("bot token not configured")
    url = "https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/" + method
    res = requests.post(url, json=(params or {}), timeout=timeout)
    try:
        payload = res.json()
    except Exception:  # noqa: BLE001
        raise RuntimeError("telegram http %s" % res.status_code)
    if not payload.get("ok"):
        raise RuntimeError(str(payload.get("description") or "telegram error")[:120])
    return payload.get("result")


def _tg_bot_info(max_age=1800):
    """봇 이름(@username). 없으면 enabled False. 값은 30분 캐시."""
    now = time.time()
    if _BOT_INFO["at"] and (now - _BOT_INFO["at"]) < max_age:
        return dict(_BOT_INFO)
    if not TELEGRAM_BOT_TOKEN:
        _BOT_INFO.update({"at": now, "username": None, "enabled": False, "why": "no_token"})
        return dict(_BOT_INFO)
    try:
        me = _tg_call("getMe", {}, timeout=6) or {}
        name = str(me.get("username") or "").strip()
        _BOT_INFO.update({"at": now, "username": name or None, "enabled": bool(name), "why": "" if name else "no_username"})
    except Exception as exc:  # noqa: BLE001
        _BOT_INFO.update({"at": now, "username": None, "enabled": False, "why": str(exc)[:80]})
    return dict(_BOT_INFO)


def _tg_send(chat_id, text):
    return _tg_call("sendMessage", {
        "chat_id": int(chat_id),
        "text": text,
        "disable_web_page_preview": True,
    })


def _tg_send_markup(chat_id, text, reply_markup=None):
    """버튼(인라인 키보드)을 붙인 텔레그램 메시지 — 게임 복기 피드백의 링크 버튼에 쓰인다."""
    params = {
        "chat_id": int(chat_id),
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_markup:
        params["reply_markup"] = reply_markup
    return _tg_call("sendMessage", params)


# ── 알림 판정 ────────────────────────────────────────────────
_ALERT_TZ = timezone(timedelta(hours=9))      # 텔레그램에 적는 시각은 KST 로 통일한다.


def _alert_clock(ts, with_seconds=True):
    """텔레그램에 적는 확인 시각 — 오늘이면 시:분(:초), 다른 날이면 날짜까지."""
    stamp = _num(ts)
    if not stamp:
        return ""
    try:
        when = datetime.fromtimestamp(int(stamp), _ALERT_TZ)
        today = datetime.now(_ALERT_TZ).date()
        if when.date() != today:
            return when.strftime("%m/%d %H:%M")
        return when.strftime("%H:%M:%S" if with_seconds else "%H:%M")
    except Exception:  # noqa: BLE001
        return ""


def _alert_ago(ts, lang="ko"):
    """확인한 지 얼마나 지났는지 — 서버가 오래 잠들어 있던 감시는 눈에 띄어야 한다."""
    stamp = _num(ts)
    if not stamp:
        return ""
    s = max(0, int(time.time() - stamp))
    code = (lang or "ko").lower()
    if code.startswith("en"):
        if s < 10:
            return "just now"
        if s < 60:
            return "%ds ago" % s
        if s < 3600:
            return "%dm ago" % (s // 60)
        return "%dh ago" % (s // 3600) if s < 86400 else "%dd ago" % (s // 86400)
    if code.startswith(("tw", "zh")):
        if s < 10:
            return "剛剛"
        if s < 60:
            return "%d 秒前" % s
        if s < 3600:
            return "%d 分鐘前" % (s // 60)
        return "%d 小時前" % (s // 3600) if s < 86400 else "%d 天前" % (s // 86400)
    if code.startswith("es"):
        if s < 10:
            return "ahora mismo"
        if s < 60:
            return "hace %d s" % s
        if s < 3600:
            return "hace %d min" % (s // 60)
        return "hace %d h" % (s // 3600) if s < 86400 else "hace %d d" % (s // 86400)
    if code.startswith("ja"):
        if s < 10:
            return "たった今"
        if s < 60:
            return "%d秒前" % s
        if s < 3600:
            return "%d分前" % (s // 60)
        return "%d時間前" % (s // 3600) if s < 86400 else "%d日前" % (s // 86400)
    if s < 10:
        return "방금"
    if s < 60:
        return "%d초 전" % s
    if s < 3600:
        return "%d분 전" % (s // 60)
    return "%d시간 전" % (s // 3600) if s < 86400 else "%d일 전" % (s // 86400)


def _line_at(alert, ts):
    """그은 선이 시각 ts 에서 갖는 가격. 추세선은 두 점을 잇는 직선을 오른쪽으로 연장한다."""
    if not isinstance(alert, dict):
        return None
    if alert.get("kind") != "trendline":
        return _num(alert.get("targetPrice"))
    p1 = alert.get("p1") or {}
    p2 = alert.get("p2") or {}
    t1, t2 = _num(p1.get("t")), _num(p2.get("t"))
    v1, v2 = _num(p1.get("p")), _num(p2.get("p"))
    if t1 is None or t2 is None or v1 is None or v2 is None or t1 == t2:
        return None
    return v1 + (v2 - v1) * (float(ts) - t1) / (t2 - t1)


def _alert_hit(alert, px, prev_px, ts):
    """지금 가격이 알림 조건을 채웠는지. 채웠으면 {line, crossed, near}, 아니면 None."""
    px = _num(px)
    if px is None or not (px > 0):
        return None
    line = _line_at(alert, ts)
    if line is None or not (line > 0):
        return None
    tol = max(line * 0.0006, 1e-12)
    near = abs(px - line) <= tol
    prev = _num(prev_px)
    crossed = (prev is not None and prev > 0 and (prev - line) * (px - line) <= 0)
    direction = str(alert.get("direction") or "cross")
    if direction == "above":
        hit = px >= line
    elif direction == "below":
        hit = px <= line
    else:
        hit = near or crossed
    if not hit:
        return None
    return {"line": line, "crossed": bool(crossed and not near), "near": bool(near)}


def _alert_replay_hit(alert, candles):
    """잠든 사이 지나간 봉들을 훑어 조건 충족을 찾는다.

    30초 표본 하나로는 꼬리를 놓치지만, 봉의 고가·저가는 놓치지 않는다. 각 봉의
    고가/저가를 '그 봉 시각'에서의 선 값(_line_at)과 견주어, 마지막 확인 뒤에
    선을 넘었다가 돌아온 구간까지 잡는다. 찾으면 {line, crossed, near, ts, side, px}.
    """
    direction = str(alert.get("direction") or "cross")
    for row in candles or []:
        try:
            ts, hi, lo = int(row[0]), float(row[2]), float(row[3])
        except (TypeError, ValueError, IndexError):
            continue
        line = _line_at(alert, ts)
        if line is None or not (line > 0):
            continue
        tol = max(line * 0.0006, 1e-12)
        if direction == "above":
            hit = hi >= line
            crossed = bool(hit and lo <= line)      # 아래에서 올라와 넘은 봉
            side, px = "high", hi
        elif direction == "below":
            hit = lo <= line
            crossed = bool(hit and hi >= line)
            side, px = "low", lo
        else:
            hit = lo <= line + tol and hi >= line - tol
            crossed = bool(hit and lo <= line <= hi)
            side = "high" if abs(hi - line) <= abs(lo - line) else "low"
            px = hi if side == "high" else lo
        if hit:
            return {"line": line, "crossed": crossed, "near": not crossed,
                    "ts": ts, "side": side, "px": px}
    return None


def _alert_replay_window(bars, tf, last_check, want=None):
    """되짚기 창을 '마지막 확인 뒤'로 자르고, 300봉 상한에 앞이 잘렸는지 함께 알려 준다.

    확인 간격이 길어 필요 봉 수가 ALERTS_REPLAY_BARS_MAX(300)를 넘으면 fetch 단계
    (_alert_candles)에서 앞쪽이 잘려 나간다. 그때 그냥 조용하면 '그 사이 아무 일도
    없었다'와 '그 구간은 보지 못했다'를 읽는 사람이 구분할 수 없다. 그래서 잘린 구간을
    uncheckedFrom(마지막으로 확인했던 시각) ~ checkedFrom(실제로 되짚은 첫 봉)으로 적는다.
    """
    sec = TIMEFRAMES.get(tf, (None, ALERTS_INTERVAL))[1] or ALERTS_INTERVAL
    last_check = int(_num(last_check) or 0)
    window = []
    for r in (bars or []):
        if not isinstance(r, (list, tuple)) or not r:
            continue
        ts = _num(r[0])
        if ts is None or ts + sec <= last_check:
            continue
        window.append(r)
    checked_from = int(_num(window[0][0])) if window else None
    first_needed = (last_check // sec) * sec if last_check else None
    truncated = bool(checked_from is not None and first_needed is not None
                     and checked_from > first_needed)
    unchecked = (int(checked_from - first_needed) // sec) if truncated else 0
    return {
        "window": window,
        "sec": sec,
        "bars": len(window),
        "needBars": int(want if want is not None else len(window)),
        "capBars": ALERTS_REPLAY_BARS_MAX,
        "checkedFrom": checked_from,
        "uncheckedFrom": last_check if truncated else None,
        "uncheckedBars": max(0, unchecked),
        "truncated": truncated,
    }


def _alerts_replay_book(store, runs, now=None):
    """되짚기 '실행(run)' 기록을 저장소에 적는다 — 종목·봉마다 마지막 한 번.

    상한 절단은 한 번의 fetch 성질이라, 그것으로 여러 알림이 함께 판정된다. 그래서
    알림 하나하나가 아니라 실행 단위로 적어야 서로 어긋나지 않는다.
    """
    now = int(now or time.time())
    book = store.get("replays")
    if not isinstance(book, dict):
        book = {}
    for (market, tf), row in (runs or {}).items():
        book["%s|%s" % (market, tf)] = row
    for key in [k for k, v in book.items()
                if not isinstance(v, dict)
                or (now - int(_num(v.get("at"), 0) or 0)) > ALERTS_REPLAY_KEEP]:
        book.pop(key, None)
    store["replays"] = book
    return book


# ── 조건 알림 판정(김프 % · RSI · 거래대금 급증) ──────────────
# 선에 닿았는지가 아니라 '지금 값'이 기준을 넘었는지로 판정한다. 값 계산은 네트워크를
# 타므로 _alerts_tick 이 잠금 밖에서 미리 재 두고, 잠금 안에서는 숫자만 견준다.
def _cond_candles(market, tf, now=None):
    """조건 판정용 확정봉. 만들어지는 중인 봉은 빼서 값이 봉마다 흔들리지 않게 한다."""
    sec = TIMEFRAMES.get(tf or "", (None, 0))[1]
    if not sec or not market:
        return []
    key = "cond_bars_%s_%s" % (_cache_slug(market), _cache_slug(tf))
    cached = _cache_read(key, ALERTS_BAR_TTL)
    rows = (cached or {}).get("rows")
    if not rows:
        rows = _alert_candles(market, tf, ALERTS_VOL_BARS + 40)
        if rows:
            _cache_write(key, {"rows": rows})
    cut = int(now or time.time())
    return [r for r in rows or [] if r[0] + sec <= cut]


def _cond_rsi(market, tf, now=None):
    """지정 종목·타임프레임의 확정봉 RSI(14). 봉이 모자라면 None."""
    rows = _cond_candles(market, tf, now)
    if len(rows) < 16:
        return None
    return _rsi([r[4] for r in rows])


def _cond_volx(market, tf, now=None):
    """최신 확정봉 거래량 ÷ 직전 20봉 평균. 3.2 면 '3.2배'."""
    rows = _cond_candles(market, tf, now)
    if len(rows) < ALERTS_VOL_BARS + 1:
        return None
    vols = [r[5] for r in rows]
    base = sum(vols[-ALERTS_VOL_BARS - 1:-1]) / float(ALERTS_VOL_BARS)
    if not (base > 0):
        return None
    return vols[-1] / base


def _cond_kimp(market):
    """업비트 KRW 와 OKX USDT×환율이 겹치는 종목의 김프(%). 겹치지 않으면 None."""
    market = (market or "").strip().upper()
    # 거래소 접두어가 붙은 알림(BINANCE:BTCUSDT 등)이 저장돼 있어도 OKX 표기(BTCUSDT)로 바꿔 계산한다.
    # (예전에는 base 가 'BINANCE:BTC' 가 돼 업비트에서 못 찾고 항상 None → 영원히 울리지 않았다.)
    if market.endswith("USDT") and ":" in market:
        market = (base_of(market) or "") + "USDT"
    if not market.endswith("USDT"):
        return None
    base = market[:-4]
    try:
        rate = _num((fetch_usdkrw() or {}).get("r")) or 0.0
    except Exception:  # noqa: BLE001
        return None
    if rate <= 0:
        return None
    try:
        up = fetch_upbit()
    except Exception:  # noqa: BLE001
        up = _cache_read_any("upbit_krw") or {}
    upbit = _num(((up.get("u") or {}).get(base) or {}).get("p"))
    if not upbit or upbit <= 0:
        return None
    try:
        quotes = fetch_quotes()
    except Exception:  # noqa: BLE001
        return None
    okx = None
    for q in quotes.get("q") or []:
        if q.get("m") == market:
            okx = _num(q.get("p"))
            break
    if not okx or okx <= 0:
        return None
    ref = okx * rate
    if ref <= 0:
        return None
    return (upbit / ref - 1) * 100.0


def _cond_value(alert, now=None):
    """조건 알림 하나의 지금 값(김프 % · RSI · 거래대금 배수). 못 재면 None."""
    alert = alert or {}
    kind = str(alert.get("kind") or "")
    market = str(alert.get("market") or "")
    tf = str(alert.get("tf") or "")
    if kind == "kimp":
        return _cond_kimp(market)
    if kind == "rsi":
        return _cond_rsi(market, tf, now)
    if kind == "vol":
        return _cond_volx(market, tf, now)
    return None


def _cond_hit(alert, value):
    """조건을 채웠는지. 채웠으면 {"value", "line"} — line 은 기준값(저장·메시지용)."""
    alert = alert or {}
    if str(alert.get("kind") or "") not in ALERTS_COND_KINDS:
        return None
    v = _num(value)
    thr = _num((alert or {}).get("threshold"))
    if v is None or thr is None:
        return None
    below = str(alert.get("direction") or "above") == "below"
    hit = (v <= thr) if below else (v >= thr)
    if not hit:
        return None
    return {"value": v, "line": thr}


def _cond_value_text(alert, value):
    """조건 값을 종류별 단위로 적는다 — 김프 +3.42%, RSI 28.3, 거래량 ×4.21."""
    kind = str((alert or {}).get("kind") or "")
    v = _num(value)
    if v is None:
        return "—"
    if kind == "kimp":
        return "%+.2f%%" % v
    if kind == "rsi":
        return "%.1f" % v
    if kind == "vol":
        return "×%.2f" % v
    return "%.4g" % v


def _cond_target_text(alert, lang="ko"):
    """등록한 기준값을 사람이 읽는 형태로 — '≥ 3.00%', '≤ 30', '≥ 3.0배'."""
    kind = str((alert or {}).get("kind") or "")
    thr = _num((alert or {}).get("threshold"))
    if thr is None:
        return "—"
    sign = "≤" if str(alert.get("direction") or "above") == "below" else "≥"
    if kind == "rsi":
        return "%s %.0f" % (sign, thr)
    if kind == "vol":
        code = str(lang or "").lower()
        if code.startswith("es") or code.startswith("en"):
            return "%s %.1f×" % (sign, thr)
        if code.startswith("ja"):
            return "%s %.1f倍" % (sign, thr)
        if code.startswith(("tw", "zh")):
            return "%s %.1f倍" % (sign, thr)
        return "%s %.1f배" % (sign, thr)
    return "%s %.2f%%" % (sign, thr)


def _allcoin_window_name(sec, lang="ko"):
    """15분·1시간·24시간을 언어별로."""
    sec = int(_num(sec) or ALERTS_ALLCOIN_WINDOW_DEF)
    code = (lang or "ko").lower()
    if code.startswith("en"):
        return {900: "15 min", 3600: "1 hour", 86400: "24 hours"}.get(sec, "%d min" % (sec // 60))
    if code.startswith(("tw", "zh")):
        return {900: "15 分鐘", 3600: "1 小時", 86400: "24 小時"}.get(sec, "%d 分鐘" % (sec // 60))
    if code.startswith("es"):
        return {900: "15 min", 3600: "1 h", 86400: "24 h"}.get(sec, "%d min" % (sec // 60))
    if code.startswith("ja"):
        return {900: "15分", 3600: "1時間", 86400: "24時間"}.get(sec, "%d分" % (sec // 60))
    return {900: "15분", 3600: "1시간", 86400: "24시간"}.get(sec, "%d분" % (sec // 60))


def _allcoin_dir_name(mode, lang="ko"):
    mode = str(mode or "both").lower()
    code = (lang or "ko").lower()
    if code.startswith("en"):
        return {"down": "drop", "up": "rise"}.get(mode, "drop or rise")
    if code.startswith(("tw", "zh")):
        return {"down": "急跌", "up": "急漲"}.get(mode, "急跌或急漲")
    if code.startswith("es"):
        return {"down": "caída", "up": "subida"}.get(mode, "caída o subida")
    if code.startswith("ja"):
        return {"down": "急落", "up": "急騰"}.get(mode, "急落・急騰")
    return {"down": "급락", "up": "급등"}.get(mode, "급락·급등")


def _allcoin_where(market, lang="ko"):
    """어느 거래소 시세인지 — 업비트 / OKX."""
    ex = ex_of(market)
    code = (lang or "ko").lower()
    if ex == "upbit":
        return "업비트" if code.startswith("ko") else ("Upbit" if not code.startswith(("ja", "tw", "zh")) else "Upbit")
    if ex == "okx":
        return "OKX"
    return ex.upper()


# ── 전체 코인 급락·급등 — 감시·판정 ─────────────────────────
def _allcoin_row(q):
    """거래소 시세 한 줄을 전체 코인 감시용 모양으로."""
    market = str(q.get("m") or "")
    return {
        "m": market,
        "base": base_of(market),
        "name": name_of(market),
        "p": _num(q.get("p")),
        "r": _num(q.get("r")) or 0.0,
        "v": _num(q.get("v")) or 0.0,
        "ex": ex_of(market),
    }


def _allcoin_universe(now=None):
    """전체 코인 감시 대상 — 업비트 KRW 상위 + OKX USDT 상위(거래대금 순, 같은 코인은 업비트 우선).

    두 거래소 모두 전 종목을 한 번에 주므로 요청은 두 번뿐이다. 거래대금이 작은 잡코인은
    빼서 알림이 소음이 되지 않게 하고, 같은 코인이 두 거래소에 있으면 원화(업비트)를 남긴다.
    """
    rows, seen = [], set()
    try:
        up = [q for q in (fetch_quotes_ex("upbit").get("q") or [])
              if (_num(q.get("v")) or 0) >= ALERTS_ALLCOIN_MIN_VOL_KRW and _num(q.get("p"))]
    except Exception:  # noqa: BLE001
        up = []
    up.sort(key=lambda q: -(_num(q.get("v")) or 0))
    for q in up:
        row = _allcoin_row(q)
        if not row["base"] or row["base"] in seen:
            continue
        seen.add(row["base"])
        rows.append(row)
    try:
        ok = [q for q in (fetch_quotes().get("q") or [])
              if (_num(q.get("v")) or 0) >= ALERTS_ALLCOIN_MIN_VOL_USD and _num(q.get("p"))]
    except Exception:  # noqa: BLE001
        ok = []
    ok.sort(key=lambda q: -(_num(q.get("v")) or 0))
    for q in ok:
        row = _allcoin_row(q)
        if not row["base"] or row["base"] in seen:
            continue
        seen.add(row["base"])
        rows.append(row)
    return rows[:ALERTS_ALLCOIN_MAX_COINS]


def _scan_hist_seed(store):
    """재배포 뒤에도 창 기준점을 바로 쓸 수 있게, 저장소에 남긴 기준점을 메모리 표본으로 되살린다."""
    if _SCAN_HIST:
        return
    book = (store or {}).get("scanb")
    if not isinstance(book, dict):
        return
    for market, row in book.items():
        if not isinstance(row, dict):
            continue
        series = []
        for key in sorted(row.keys(), key=lambda k: -(_num(k) or 0)):
            pair = row.get(key)
            if isinstance(pair, (list, tuple)) and len(pair) >= 2 and _num(pair[1]):
                series.append([int(_num(pair[0]) or 0), float(_num(pair[1]))])
        if series:
            series.sort(key=lambda s: s[0])
            _SCAN_HIST[str(market)] = series


def _scan_hist_update(store, rows, now=None):
    """가격 표본을 한 차례 남기고, 창별 기준점을 저장소에 적는다(가벼운 요약만).

    표본은 메모리에만 두고(75분), 저장소에는 창마다 '창 시작 가까이의 가격' 한 쌍만 남긴다.
    재배포로 메모리가 날아가도 이 기준점으로 다음 차수부터 바로 15분·1시간 변화를 잴 수 있다.
    """
    now = int(now or time.time())
    _scan_hist_seed(store)
    cut = now - ALERTS_SCAN_KEEP
    for row in rows or []:
        market, px = str(row.get("m") or ""), _num(row.get("p"))
        if not market or not px or px <= 0:
            continue
        series = _SCAN_HIST.get(market) or []
        if not series or (now - int(series[-1][0] or 0)) >= ALERTS_SCAN_STEP:
            series.append([now, float(px)])
        series = [s for s in series if int(s[0] or 0) >= cut][-160:]
        _SCAN_HIST[market] = series
    book = {}
    for market, series in _SCAN_HIST.items():
        per = {}
        for window in ALERTS_ALLCOIN_WINDOWS:
            if window >= 86400:
                continue                  # 24시간은 거래소 등락률을 그대로 쓴다
            base = _scan_base(series, window, now)
            if base is not None:
                per[str(window)] = [int(base[0]), round(float(base[1]), 10)]
        if per:
            book[market] = per
    if book:
        store["scanb"] = book
    else:
        store.pop("scanb", None)
    _SCAN_STATE.update({"at": now, "coins": len(rows or [])})
    return _SCAN_HIST


def _scan_base(series, window, now=None):
    """창 시작(now-window)에 가장 가까운, 그보다 이전 표본 (ts, price). 없으면 None."""
    window = int(_num(window) or 0)
    if window <= 0 or not series:
        return None
    now = int(now or time.time())
    target = now - window
    best = None
    for row in series:
        try:
            ts, px = int(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if ts <= target + ALERTS_SCAN_BASE_GRACE and px > 0:
            best = (ts, px)
    if best is None:
        return None
    # 서버가 오래 잠들어 표본이 성기면 '1시간'이 3시간 전 값과 견줘지는 일이 생긴다 — 그런 기준점은 버린다.
    if (now - best[0]) > window * ALERTS_SCAN_BASE_SLACK + 120:
        return None
    return best


def _allcoin_change(row, series, window, now=None):
    """창 동안의 등락률(%). 24시간은 거래소 값, 그보다 짧은 창은 표본 기준점으로 잰다."""
    window = int(_num(window) or ALERTS_ALLCOIN_WINDOW_DEF)
    px = _num((row or {}).get("p"))
    if not px or px <= 0:
        return None
    if window >= 86400:
        r = _num((row or {}).get("r"))
        return None if r is None else r * 100.0
    base = _scan_base(series or [], window, now)
    if not base or not (base[1] > 0):
        return None
    return (px / base[1] - 1.0) * 100.0


def _allcoin_hits(alert, rows, now=None, hist=None):
    """지금 기준을 넘은 코인 목록(쿨다운에 걸린 코인은 뺐다). 큰 것부터 최대 5개."""
    alert = alert or {}
    now = int(now or time.time())
    window = int(_num(alert.get("windowSec")) or ALERTS_ALLCOIN_WINDOW_DEF)
    thr = abs(_num(alert.get("threshold")) or 0)
    if thr <= 0:
        return []
    mode = str(alert.get("direction") or "both").lower()
    if mode not in ("up", "down", "both"):
        mode = "both"
    cool = alert.get("cool") if isinstance(alert.get("cool"), dict) else {}
    cd = int(_num(alert.get("cooldownSec")) or 0)
    hist = hist if isinstance(hist, dict) else _SCAN_HIST
    out = []
    for row in rows or []:
        ch = _allcoin_change(row, (hist or {}).get(row.get("m")) or [], window, now)
        if ch is None:
            continue
        side = "down" if ch <= -thr else ("up" if ch >= thr else "")
        if not side or (mode != "both" and mode != side):
            continue
        key = "%s|%s" % (row.get("base") or row.get("m"), side)
        if cd > 0 and (now - int(_num(cool.get(key)) or 0)) < cd:
            continue                       # 같은 코인·같은 방향은 쿨다운이 지나야 다시
        hit = dict(row)
        hit.update({"ch": round(ch, 2), "side": side, "key": key})
        out.append(hit)
    out.sort(key=lambda h: -abs(h["ch"]))
    return out[:ALERTS_ALLCOIN_MAX_LINES]


def _allcoin_message(alert, hits, lang="ko"):
    """전체 코인 알림 텔레그램 문구 — 변동률·가격만 적는다(매수·매도 권유 없음)."""
    alert = alert or {}
    code = (lang or "ko").lower()
    en = code.startswith("en")
    ja = code.startswith("ja")
    tw = code.startswith(("tw", "zh"))
    es = code.startswith("es")
    window = int(_num(alert.get("windowSec")) or ALERTS_ALLCOIN_WINDOW_DEF)
    thr = abs(_num(alert.get("threshold")) or 0)
    mode = str(alert.get("direction") or "both").lower()
    win_txt = _allcoin_window_name(window, lang)
    dir_txt = _allcoin_dir_name(mode, lang)
    cd = int(_num(alert.get("cooldownSec")) or ALERTS_ALLCOIN_COOLDOWN_DEF)
    cd_txt = ("%d min" % max(1, cd // 60)) if (en or es) else ("%d분" % max(1, cd // 60))
    if tw:
        cd_txt = "%d 分鐘" % max(1, cd // 60)
    if ja:
        cd_txt = "%d分" % max(1, cd // 60)
    thr_txt = ("-%.2f%%" % thr) if mode == "down" else (("+%.2f%%" % thr) if mode == "up" else "±%.2f%%" % thr)
    if en:
        head = "🔔 ChartPing all-coin %s alert" % dir_txt
        cond = "%s: %s or more" % (win_txt, thr_txt)
        foot = "Checked %s KST · same coin %s apart · price data only, not a buy or sell call"
    elif tw:
        head = "🔔 走勢圖 全市場%s通知" % dir_txt
        cond = "%s內 %s 以上" % (win_txt, thr_txt)
        foot = "檢查 %s KST · 同一幣種每 %s 一次 · 僅價格變動資訊，非買賣建議"
    elif es:
        head = "🔔 ChartPing alerta de %s en todas las monedas" % dir_txt
        cond = "%s: %s o más" % (win_txt, thr_txt)
        foot = "Comprobado %s KST · misma moneda cada %s · solo datos de precio, no es una recomendación"
    elif ja:
        head = "🔔 チャートピン 全市場%s通知" % dir_txt
        cond = "%sで %s 以上" % (win_txt, thr_txt)
        foot = "確認 %s KST · 同じコインは %s ごと · 売買推奨ではなく価格変動の情報です"
    else:
        head = "🔔 차트핑 전체 코인 %s 알림" % dir_txt
        cond = "%s 동안 %s 이상" % (win_txt, thr_txt)
        foot = "확인 %s KST · 같은 코인은 %s에 한 번 · 매수·매도 권유가 아닌 가격 변동 안내"
    lines = []
    for hit in (hits or [])[:ALERTS_ALLCOIN_MAX_LINES]:
        mark = ""
        if mode == "both":
            mark = ("📉 " if str(hit.get("side")) == "down" else "📈 ")
        price = _fmt_price(_num(hit.get("p")), hit.get("m"))
        unit = unit_of(hit.get("m"), lang)
        nm = _lang_name(hit.get("m") or "", lang) or hit.get("name") or hit.get("base")
        lines.append("· %s%s %+.2f%% · %s%s (%s)" % (
            mark, nm, float(hit.get("ch") or 0), price, unit,
            _allcoin_where(hit.get("m"), lang)))
    if not lines:
        return ""
    clock = _alert_clock(_num(alert.get("firedAt")) or int(time.time()))
    body = head + "\n\n" + cond + "\n" + "\n".join(lines)
    body += "\n\n" + (foot % (clock, cd_txt))
    return body + "\n" + PUBLIC_URL + "/"


def _alert_cond_message(alert, value, lang="ko"):
    """조건 알림 텔레그램 문구. 값·기준·확인 시각·차트 링크를 한 통에 담는다."""
    alert = alert or {}
    kind = str(alert.get("kind") or "")
    market = str(alert.get("market") or "")
    tf = str(alert.get("tf") or "")
    code = (lang or "ko").lower()
    en = code.startswith("en")
    ja = code.startswith("ja")
    tw = code.startswith(("tw", "zh"))
    es = code.startswith("es")
    name = _lang_name(market, lang) or market
    tf_nm = {"1m": "1분", "5m": "5분", "15m": "15분", "1h": "1시간",
             "4h": "4시간", "1d": "일", "1w": "주"}.get(tf, tf)
    link = "%s/?symbol=%s&tf=%s" % (PUBLIC_URL, _url_quote(market), _url_quote(tf))
    val_txt = _cond_value_text(alert, value)
    thr_txt = _cond_target_text(alert, lang)
    unit_txt = tf_nm + "봉" if kind in ("rsi", "vol") else ""
    if en:
        tf_nm = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h",
                 "4h": "4h", "1d": "daily", "1w": "weekly"}.get(tf, tf)
        unit_txt = (tf_nm + " bar") if kind in ("rsi", "vol") else ""
    elif ja:
        tf_nm = {"1m": "1分", "5m": "5分", "15m": "15分", "1h": "1時間",
                 "4h": "4時間", "1d": "日", "1w": "週"}.get(tf, tf)
        unit_txt = (tf_nm + "足") if kind in ("rsi", "vol") else ""
    elif tw:
        tf_nm = {"1m": "1 分鐘", "5m": "5 分鐘", "15m": "15 分鐘", "1h": "1 小時",
                 "4h": "4 小時", "1d": "日", "1w": "週"}.get(tf, tf)
        unit_txt = (tf_nm + "K線") if kind in ("rsi", "vol") else ""
    elif es:
        tf_nm = {"1m": "1 min", "5m": "5 min", "15m": "15 min", "1h": "1 h",
                 "4h": "4 h", "1d": "diario", "1w": "semanal"}.get(tf, tf)
        unit_txt = (tf_nm + " · velas") if kind in ("rsi", "vol") else ""
    if kind == "kimp":
        if en:
            head, line = "🔔 Kimchi premium alert", "%s (%s) premium %s\now %s" % (name, market, val_txt, thr_txt)
        elif tw:
            head, line = "🔔 走勢圖 泡菜溢價通知", "%s（%s）溢價 %s\n基準 %s" % (name, market, val_txt, thr_txt)
        elif es:
            head, line = "🔔 Alerta de premium kimchi · ChartPing", "%s (%s) premium %s\nreferencia %s" % (name, market, val_txt, thr_txt)
        elif ja:
            head, line = "🔔 キムチプレミアム通知", "%s %s\n基準 %s" % (name, val_txt, thr_txt)
        else:
            head, line = "🔔 차트핑 김프 알림", "%s (%s) 김프 %s\n기준 %s" % (name, market, val_txt, thr_txt)
    elif kind == "rsi":
        if en:
            head = "🔔 RSI alert"
            line = "%s %s RSI(14) %s\nlevel %s" % (name, unit_txt, val_txt, thr_txt)
        elif tw:
            head = "🔔 RSI 通知"
            line = "%s %s RSI(14) %s\n基準 %s" % (name, unit_txt, val_txt, thr_txt)
        elif es:
            head = "🔔 Alerta de RSI · ChartPing"
            line = "%s %s RSI(14) %s\nnivel %s" % (name, unit_txt, val_txt, thr_txt)
        elif ja:
            head = "🔔 RSI 通知"
            line = "%s %s RSI(14) %s\n基準 %s" % (name, unit_txt, val_txt, thr_txt)
        else:
            head = "🔔 차트핑 RSI 알림"
            line = "%s %s RSI(14) %s\n기준 %s" % (name, unit_txt, val_txt, thr_txt)
    else:
        if en:
            head = "🔔 Volume surge alert"
            line = "%s %s volume %s (vs 20-bar average)\nlevel %s" % (name, unit_txt, val_txt, thr_txt)
        elif tw:
            head = "🔔 成交金額暴增通知"
            line = "%s %s 成交量 %s（相對前 20 根K線平均）\n基準 %s" % (name, unit_txt, val_txt, thr_txt)
        elif es:
            head = "🔔 Alerta de volumen · ChartPing"
            line = "%s %s volumen %s (frente a la media de 20 velas)\nnivel %s" % (name, unit_txt, val_txt, thr_txt)
        elif ja:
            head = "🔔 出来高急増の通知"
            line = "%s %s 出来高 %s（直前20本平均比）\n基準 %s" % (name, unit_txt, val_txt, thr_txt)
        else:
            head = "🔔 차트핑 거래대금 급증 알림"
            line = "%s %s 거래량 %s (직전 20봉 평균 대비)\n기준 %s" % (name, unit_txt, val_txt, thr_txt)
    if alert.get("label"):
        line += "\n· " + str(alert.get("label"))[:40]
    rep = _alert_repeat_tag(alert, lang)
    if rep:
        line += "\n" + rep
    clock = _alert_clock(_num(alert.get("firedAt")) or _num(alert.get("lastCheck")))
    ago = _alert_ago(_num(alert.get("firedAt")) or _num(alert.get("lastCheck")), lang)
    if clock:
        stamp = (("Checked %s KST" % clock) if en else
                 (("Comprobado %s KST" % clock) if es else
                  (("確認 %s KST" % clock) if ja else
                   (("檢查 %s KST" % clock) if tw else ("확인 %s KST" % clock)))))
        if ago:
            stamp += " · " + ago
        line += "\n" + stamp
    return head + "\n\n" + line + "\n" + link


def _alert_message(alert, px, line, crossed, lang="ko"):
    market = str(alert.get("market") or "")
    what = "추세선" if alert.get("kind") == "trendline" else "수평선"
    tf = str(alert.get("tf") or "")
    link = "%s/?symbol=%s&tf=%s" % (PUBLIC_URL, _url_quote(market), _url_quote(tf))
    price_txt = _fmt_price(line, market)
    now_txt = _fmt_price(px, market)
    code = (lang or "ko").lower()
    en = code.startswith("en")
    ja = code.startswith("ja")
    tw = code.startswith(("tw", "zh"))
    es = code.startswith("es")
    name = _lang_name(market, lang) or market
    verb = (("crossed" if crossed else "reached") if en else
            (("superó" if crossed else "tocó") if es else
             (("突破" if crossed else "到達") if ja else
              (("突破" if crossed else "觸及") if tw else ("돌파" if crossed else "도달")))))
    if en:
        what = "trendline" if alert.get("kind") == "trendline" else "horizontal line"
        head = "🔔 Price alert"
        body = "%s (%s) %s %s %s\nNow %s · %s" % (name, market, what, price_txt, verb, now_txt, _tf_word_en(tf))
    elif tw:
        what = "趨勢線" if alert.get("kind") == "trendline" else "水平線"
        head = "🔔 走勢圖 價格通知"
        body = "%s（%s）%s %s %s\n現在 %s · %s" % (name, market, what, price_txt, verb, now_txt, _tf_word_tw(tf))
    elif es:
        what = "línea de tendencia" if alert.get("kind") == "trendline" else "línea horizontal"
        head = "🔔 Alerta de precio · ChartPing"
        body = "%s (%s) %s %s %s\nAhora %s · %s" % (name, market, what, price_txt, verb, now_txt, _tf_word_es(tf))
    elif ja:
        what = "トレンドライン" if alert.get("kind") == "trendline" else "水平線"
        head = "🔔 チャート価格アラート"
        body = "%s %s %s を%s\n現在 %s · %s" % (name, what, price_txt, verb, now_txt, _tf_word_ja(tf))
    else:
        head = "🔔 차트핑 알림"
        body = "%s %s %s %s\n지금 %s · %s봉" % (name, what, price_txt, verb, now_txt, tf)
    if alert.get("label"):
        body += "\n· " + str(alert.get("label"))[:40]
    rep = _alert_repeat_tag(alert, lang)
    if rep:
        body += "\n" + rep
    # 마지막 확인 시각 — 잠들었던 감시가 '건강해 보이지' 않게 메시지에도 적는다.
    # replay 로 잡힌 알림은 언제 확인해서 어느 봉에서 걸렸는지를 함께 적는다.
    clock = _alert_clock(_num(alert.get("firedAt")) or _num(alert.get("lastCheck")))
    ago = _alert_ago(_num(alert.get("firedAt")) or _num(alert.get("lastCheck")), lang)
    replay = str(alert.get("firedBy") or "") == "replay"
    bar_clock = _alert_clock(_num(alert.get("firedBar")), with_seconds=False) if replay else ""
    side_txt = ""
    if replay and bar_clock:
        high = str(alert.get("firedSide") or "high") != "low"
        if en:
            side_txt = "caught on the %s %s candle's %s" % (bar_clock, _tf_word_en(tf), "high" if high else "low")
        elif tw:
            side_txt = "休眠期間在 %s %s 的%s偵測到" % (bar_clock, tf, "最高價" if high else "最低價")
        elif es:
            side_txt = "detectado en la vela %s %s (%s)" % (bar_clock, tf, "máximo" if high else "mínimo")
        elif ja:
            side_txt = "停止中 %s %sの%sで検出" % (bar_clock, _tf_word_ja(tf), "高値" if high else "安値")
        else:
            side_txt = "잠든 사이 %s %s봉 %s에서 닿음" % (bar_clock, tf, "고가" if high else "저가")
    stamp = ""
    if clock:
        if en:
            stamp = "Checked %s KST" % clock
        elif tw:
            stamp = "檢查 %s KST" % clock
        elif es:
            stamp = "Comprobado %s KST" % clock
        elif ja:
            stamp = "確認 %s KST" % clock
        else:
            stamp = "확인 %s KST" % clock
        stamp += (" · " + side_txt) if side_txt else ((" · " + ago) if ago else "")
        body += "\n" + stamp
    # 300봉 상한에 앞이 잘렸으면, 보지 못한 구간을 평문 한 줄로 분명히 적는다.
    # '조용했다'와 '보지 못했다'는 다른 말이다.
    if replay and int(_num(alert.get("firedTruncated"), 0) or 0):
        cut = _alert_clock(_num(alert.get("firedCheckedFrom")) or _num(alert.get("firedUncheckedFrom")),
                           with_seconds=False)
        n = int(_num(alert.get("firedBars"), 0) or 0) or ALERTS_REPLAY_BARS_MAX
        if cut:
            if en:
                body += "\n\u26a0\ufe0f checked the most recent %d bars only — nothing before %s was examined" % (n, cut)
            elif tw:
                body += "\n\u26a0\ufe0f 只檢查了最近 %d 根K線 — %s 之前的區間並未檢查" % (n, cut)
            elif es:
                body += "\n\u26a0\ufe0f solo se comprobaron las últimas %d velas — no se examinó nada antes de %s" % (n, cut)
            elif ja:
                body += "\n\u26a0\ufe0f 直近%d本のみ確認しました — %s 以前は未確認です" % (n, cut)
            else:
                body += "\n\u26a0\ufe0f 최근 %d봉만 확인했습니다 — %s 이전 구간은 보지 못했습니다" % (n, cut)
    return head + "\n\n" + body + "\n" + link


# ── 가격 조회(감시용) ────────────────────────────────────────
def _alert_price(market):
    """감시용 현재가. 코인은 거래소 시세 한 건(20초 캐시), 주식·지수는 Yahoo(1분 캐시)."""
    market = (market or "").strip().upper()
    if not market:
        return None
    if kind_of(market) == "crypto":
        cached = _cache_read("alert_px_" + _cache_slug(market), 20)
        p = _num((cached or {}).get("p"))
        if p:
            return p
        ex = ex_of(market)
        try:
            if ex == "okx":
                inst = _inst_id(market)
                if not inst:
                    return None
                data = _get("/api/v5/market/ticker", {"instId": inst}, timeout=4)
                p = _num((data[0] or {}).get("last")) if data else None
            else:
                p = None
                for q in fetch_quotes_ex(ex).get("q") or []:
                    if q.get("m") == market:
                        p = _num(q.get("p"))
                        break
        except Exception:  # noqa: BLE001
            return None
        if p:
            _cache_write("alert_px_" + _cache_slug(market), {"p": p, "ts": int(time.time())})
        return p
    try:
        row = fetch_stock_quote(market)
    except Exception:  # noqa: BLE001
        return None
    return _num((row or {}).get("p"))


def _alert_candles(market, tf, count):
    """알림 replay 용 최근 봉 [시각, 시가, 고가, 저가, 종가, 거래량]. 만들어지는 중인 봉도 넣는다."""
    market = (market or "").strip().upper()
    if not market or tf not in TIMEFRAMES:
        return []
    want = max(3, min(int(count or 3), ALERTS_REPLAY_BARS_MAX))
    rows = []
    if is_crypto(market):
        try:
            rows = fetch_candles_ex(market, tf, want)
        except Exception:  # noqa: BLE001
            return []
    else:
        try:
            rows = fetch_stock_candles(market, tf, want)
        except Exception:  # noqa: BLE001
            return []
    rows.sort(key=lambda r: r[0])
    out, last = [], None
    for row in rows:
        if row[0] == last:
            out[-1] = row          # 같은 시각 봉은 마지막 것만
            continue
        out.append(row)
        last = row[0]
    return out


def _alert_owner_match(alert, client_id="", chat_id=None):
    if not isinstance(alert, dict):
        return False
    if client_id and str(alert.get("clientId") or "") == client_id:
        return True
    if chat_id is not None and str(alert.get("chatId") or "") == str(chat_id):
        return True
    return False


def _alerts_active_count(store, client_id="", chat_id=None):
    return sum(1 for a in (store.get("alerts") or [])
               if not a.get("triggered") and _alert_owner_match(a, client_id, chat_id))


def _alerts_mark_sent(store, alert_id, at):
    for a in store.get("alerts") or []:
        if a.get("id") == alert_id:
            a["sent"] = 1
            a["sentAt"] = at
            a["tries"] = 0
            a.pop("err", None)
            break


def _alerts_mark_failed(store, alert_id, err):
    for a in store.get("alerts") or []:
        if a.get("id") == alert_id:
            a["tries"] = int(_num(a.get("tries"), 0) or 0) + 1
            a["err"] = str(err)[:100]
            break


def _cond_key(alert):
    """같은 값를 재는 알림을 한 번에 묶는 열쇠(종류|종목|봉)."""
    alert = alert or {}
    return "%s|%s|%s" % (alert.get("kind") or "", alert.get("market") or "", alert.get("tf") or "")


# ── 반복 주기(1회만 · 5분마다 · 10분마다) ──────────────────────
def _alert_repeat_sec(alert):
    """알림의 반복 주기(초). 0·300·600 만 인정하고, 모르는 값은 0(1회만)으로 본다."""
    v = _num((alert or {}).get("repeatSec"))
    if v is None:
        return 0
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return v if v in ALERT_REPEAT_SECS else 0


def _alert_repeat_in(body):
    """등록 요청의 반복 주기 — repeatSec(초) 또는 repeatMin(분). 허용값 밖이면 None."""
    body = body or {}
    raw = body.get("repeatSec")
    if raw is None or str(raw).strip() == "":
        mins = body.get("repeatMin")
        if mins is None or str(mins).strip() == "":
            return 0
        m = _num(mins)
        if m is None:
            return None
        raw = float(m) * 60.0
    v = _num(raw)
    if v is None:
        return None
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return v if v in ALERT_REPEAT_SECS else None


def _alert_repeat_due(alert, now=None, sec=None):
    """반복 알림을 지금 또 보낼 때인가 — 첫 발송은 늘 보내고, 그 뒤로는 주기가 지나야 한다."""
    if sec is None:
        sec = _alert_repeat_sec(alert)
    if sec <= 0:
        return False
    last = _num((alert or {}).get("lastFiredAt"))
    if last is None:
        return True
    return (int(now or time.time()) - int(last)) >= sec


def _alert_mark_fired(alert, now, sec=None):
    """울린 순간을 적는다. 반복 알림은 회차를 세고 잠그지 않고, 1회 알림은 그대로 잠근다."""
    if sec is None:
        sec = _alert_repeat_sec(alert)
    alert["firedAt"] = now
    alert["lastFiredAt"] = now
    alert["firedCount"] = int(_num(alert.get("firedCount"), 0) or 0) + 1
    alert["triggered"] = 0 if sec > 0 else 1


def _alert_repeat_tag(alert, lang="ko"):
    """메시지 아래에 붙는 반복 표시 — 몇 번째 반복인지와 차트에서 끌 수 있음을 짧게."""
    sec = _alert_repeat_sec(alert)
    if sec <= 0:
        return ""
    n = int(_num((alert or {}).get("firedCount"), 0) or 0)
    n = n if n > 0 else 1
    mins = sec // 60
    code = (lang or "ko").lower()
    if code.startswith("en"):
        return "🔁 every %dm (#%d) · turn it off in the chart's 🔔 alerts" % (mins, n)
    if code.startswith(("tw", "zh")):
        return "🔁 每 %d 分鐘 (#%d 次) · 可在圖表的 🔔 通知中關掉" % (mins, n)
    if code.startswith("es"):
        return "🔁 cada %d min (#%d) · desactívala en 🔔 Alertas del gráfico" % (mins, n)
    if code.startswith("ja"):
        return "🔁 %d分ごと (#%d回) · チャートの🔔アラートで止められます" % (mins, n)
    return "🔁 %d분마다 반복 (#%d회) · 차트 🔔 알림에서 끌 수 있어요" % (mins, n)


def _alert_job(a, px, line):
    if str((a or {}).get("kind") or "") == "allcoin":
        # 울릴 때 골라 둔 코인 목록을 그대로 적는다(다시 보낼 때도 같은 내용).
        return {
            "id": a.get("id"),
            "chatId": a.get("chatId"),
            "text": _allcoin_message(a, a.get("firedList") or [], a.get("lang")),
        }
    if str((a or {}).get("kind") or "") in ALERTS_COND_KINDS:
        # 조건 알림은 울린 순간의 값을 그대로 적는다(다시 보낼 때도 같은 값).
        return {
            "id": a.get("id"),
            "chatId": a.get("chatId"),
            "text": _alert_cond_message(a, _num(a.get("firedPx")), a.get("lang")),
        }
    return {
        "id": a.get("id"),
        "chatId": a.get("chatId"),
        "text": _alert_message(a, px, line, bool(a.get("firedCrossed")), a.get("lang")),
    }


def _alerts_tick(now=None):
    """한 차수 가격 감시. 조건을 채운 알림을 텔레그램으로 보낸다.

    반복 주기(repeatSec)가 없는 알림은 1회성으로 잠그고, 5분·10분 반복 알림은 조건이
    이어지는 동안 주기가 지날 때마다 다시 보낸다(지나간 봉 되짚기는 첫 발송에만).
    발송에 실패한 알림은 '울렸지만 아직 못 보낸'(sent=0) 상태로 남겨 다음 차수에
    같은 내용을 다시 보낸다. ALERTS_TRIES_MAX 번 실패하면 포기한다.
    """
    if not TELEGRAM_BOT_TOKEN:
        return 0
    now = int(now or time.time())
    snap = _alerts_read()
    rows = [a for a in (snap.get("alerts") or []) if isinstance(a, dict)]
    if not rows:
        return 0
    watch = [a for a in rows if (not a.get("triggered"))
             or (not a.get("sent") and int(_num(a.get("tries"), 0) or 0) < ALERTS_TRIES_MAX)]
    # 선 알림은 '지금 가격'이 필요하고, 조건 알림은 자기 값(김프·RSI·거래대금)이 필요하다.
    all_watch = [a for a in watch if str(a.get("kind") or "") == "allcoin" and not a.get("triggered")]
    line_watch = [a for a in watch if str(a.get("kind") or "") not in ALERTS_COND_KINDS
                  and str(a.get("kind") or "") != "allcoin"]
    cond_watch = [a for a in watch if str(a.get("kind") or "") in ALERTS_COND_KINDS]
    markets = sorted({str(a.get("market") or "") for a in line_watch if a.get("market")})
    prices = {}
    for market in markets:
        px = _alert_price(market)
        if px:
            prices[market] = px
    # 전체 코인 — 감시 대상 시세를 한 번만 받아 두고(네트워크는 잠금 밖), 잠금 안에서 견준다.
    universe = []
    if all_watch:
        try:
            universe = _allcoin_universe(now)
        except Exception as exc:  # noqa: BLE001
            universe = []
            _SCAN_STATE["err"] = str(exc)[:80]
    # 조건 값도 잠금 밖에서 재 둔다(같은 종목·봉은 한 번만 잰다).
    conds = {}
    for a in cond_watch:
        if a.get("triggered"):
            continue                       # 발송 재시도는 울릴 때 저장한 값을 쓴다
        key = _cond_key(a)
        if key in conds:
            continue
        try:
            conds[key] = _cond_value(a, now)
        except Exception:  # noqa: BLE001
            conds[key] = None
    if not prices and not conds and not universe and not any(a.get("triggered") for a in cond_watch):
        return 0

    # 마지막 확인에서 이번 차수까지 벌어진 간격이 한 틱보다 크면(서버가 잠들었거나
    # 요청이 밀렸거나) 그 사이 봉을 미리 받아 둔다. 네트워크는 잠금 밖에서 끝낸다.
    gaps = {}
    for a in line_watch:
        if a.get("triggered"):
            continue
        last_check = _num(a.get("lastCheck"))
        tf = str(a.get("tf") or "")
        market = str(a.get("market") or "")
        if not last_check or tf not in TIMEFRAMES or market not in prices:
            continue
        gap = now - int(last_check)
        if gap <= ALERTS_REPLAY_GAP:
            continue
        gaps[(market, tf)] = max(gaps.get((market, tf)) or 0, gap)
    replays = {}
    replay_runs = {}
    for (market, tf), gap in gaps.items():
        sec = TIMEFRAMES[tf][1]
        need = int(gap // sec) + 3
        rows_ = _alert_candles(market, tf, need)
        if not rows_:
            continue
        run = _alert_replay_window(rows_, tf, now - int(gap), need)
        replays[(market, tf)] = {"bars": rows_, "run": run}
        replay_runs[(market, tf)] = {
            "market": market, "tf": tf, "at": now,
            "from": int(now - gap), "to": int(run["checkedFrom"] or now),
            "bars": run["bars"], "needBars": need, "capBars": ALERTS_REPLAY_BARS_MAX,
            "truncated": bool(run["truncated"]),
            "uncheckedFrom": run["uncheckedFrom"],
            "uncheckedBars": run["uncheckedBars"],
        }

    def fn(store):
        _alerts_gc(store, now)
        if all_watch and universe:
            _scan_hist_update(store, universe, now)
        out = []
        for a in store.get("alerts") or []:
            rep = _alert_repeat_sec(a)
            if str(a.get("kind") or "") == "allcoin":
                # 전체 코인 — 스스로는 잠기지 않고(계속 감시), 넘은 코인만 쿨다운을 두고 알린다.
                if not universe:
                    continue
                hits = _allcoin_hits(a, universe, now)
                a["lastCheck"] = now
                a["scanCoins"] = len(universe)
                a["scanHits"] = len(hits)
                if not hits:
                    continue
                a["firedAt"] = now
                a["lastFiredAt"] = now
                a["firedCount"] = int(_num(a.get("firedCount"), 0) or 0) + 1
                a["triggered"] = 0
                a["sent"] = 0
                a["firedList"] = [{k: h.get(k) for k in ("m", "base", "name", "p", "ch", "side", "ex")}
                                  for h in hits]
                cool = a.get("cool") if isinstance(a.get("cool"), dict) else {}
                for h in hits:
                    cool[h.get("key")] = now
                a["cool"] = {k: int(_num(v) or 0) for k, v in cool.items()
                             if now - int(_num(v) or 0) <= 7 * 86400}
                out.append(_alert_job(a, None, None))
                continue
            if a.get("triggered"):
                # 울렸지만 발송이 실패한 알림 — 같은 내용을 다시 보낸다(다시 판정하지 않는다).
                if a.get("sent") or int(_num(a.get("tries"), 0) or 0) >= ALERTS_TRIES_MAX:
                    continue
                if str(a.get("kind") or "") in ALERTS_COND_KINDS:
                    val = _num(a.get("firedPx"))
                    if val is None:
                        continue
                    out.append(_alert_job(a, val, _num(a.get("firedLine"))))
                    continue
                px = prices.get(str(a.get("market") or "")) or _num(a.get("firedPx"))
                line = _num(a.get("firedLine")) or _line_at(a, now)
                if not px or not line:
                    continue
                out.append(_alert_job(a, px, line))
                continue
            if (rep > 0 and int(_num(a.get("firedCount"), 0) or 0) > 0
                    and not a.get("sent")
                    and int(_num(a.get("tries"), 0) or 0) < ALERTS_TRIES_MAX):
                # 반복 알림도 발송에 실패한 차수는 같은 내용으로 다시 보낸다.
                if str(a.get("kind") or "") in ALERTS_COND_KINDS:
                    val = _num(a.get("firedPx"))
                    if val is None:
                        continue
                    out.append(_alert_job(a, val, _num(a.get("firedLine"))))
                    continue
                px = prices.get(str(a.get("market") or "")) or _num(a.get("firedPx"))
                line = _num(a.get("firedLine")) or _line_at(a, now)
                if not px or not line:
                    continue
                out.append(_alert_job(a, px, line))
                continue
            market = str(a.get("market") or "")
            tf = str(a.get("tf") or "")
            if str(a.get("kind") or "") in ALERTS_COND_KINDS:
                # 조건 알림: 지금 값을 기준과 견준다. 값을 못 재면 확인 시각도 남기지 않는다.
                val = conds.get(_cond_key(a))
                if val is None:
                    continue
                a["lastValue"] = round(val, 4)
                a["lastCheck"] = now
                res = _cond_hit(a, val)
                if not res:
                    continue
                if rep > 0 and not _alert_repeat_due(a, now, rep):
                    continue                   # 조건은 채워졌지만 반복 주기가 아직 안 지났다
                _alert_mark_fired(a, now, rep)
                a["firedPx"] = res["value"]
                a["firedLine"] = res["line"]
                a["firedCrossed"] = 0
                a["firedBy"] = "tick"
                a.pop("firedBar", None)
                a.pop("firedSide", None)
                a["sent"] = 0
                out.append(_alert_job(a, res["value"], res["line"]))
                continue
            px = prices.get(market)
            if not px:
                continue
            # ① 잠든 사이 봉을 되짚는다(간격이 벌어졌을 때만). ② 그래도 없으면 지금 표본으로.
            # 반복 알림은 한 번 울린 뒤로는 되짚지 않는다 — 지나간 봉으로 무한 반복하지 않게.
            res, how, win = None, "tick", None
            last_check = _num(a.get("lastCheck"))
            pack = replays.get((market, tf)) or {}
            already = int(_num(a.get("firedCount"), 0) or 0) > 0
            if last_check and pack and not (rep > 0 and already):
                win = _alert_replay_window(pack.get("bars") or [], tf, last_check,
                                           pack.get("needBars"))
                res = _alert_replay_hit(a, win["window"])
                if res:
                    how = "replay"
            if not res:
                res = _alert_hit(a, px, _num(a.get("lastPx")), now)
            a["lastPx"] = px
            a["lastCheck"] = now
            if not res:
                continue
            if rep > 0 and not _alert_repeat_due(a, now, rep):
                continue                       # 닿아 있지만 반복 주기가 아직 안 지났다
            _alert_mark_fired(a, now, rep)
            a["firedPx"] = res.get("px") if how == "replay" else px
            a["firedLine"] = res["line"]
            a["firedCrossed"] = 1 if res["crossed"] else 0
            a["firedBy"] = how
            if how == "replay":
                a["firedBar"] = res.get("ts")
                a["firedSide"] = res.get("side") or "high"
                # 잘린 채로 판정됐으면 '못 본 구간'을 알림에 그대로 남긴다(메시지·API 공통).
                a["firedTruncated"] = 1 if (win or {}).get("truncated") else 0
                a["firedUncheckedFrom"] = (win or {}).get("uncheckedFrom")
                a["firedCheckedFrom"] = (win or {}).get("checkedFrom")
                a["firedBars"] = (win or {}).get("bars")
            else:
                a.pop("firedBar", None)
                a.pop("firedSide", None)
                a.pop("firedTruncated", None)
                a.pop("firedUncheckedFrom", None)
                a.pop("firedCheckedFrom", None)
                a.pop("firedBars", None)
            a["sent"] = 0
            out.append(_alert_job(a, px, res["line"]))
        if replay_runs:
            _alerts_replay_book(store, replay_runs, now)
        return out

    try:
        jobs = _alerts_update(fn, tick=True) or []
    except Exception:  # noqa: BLE001
        return 0

    sent = 0
    for job in jobs:
        try:
            _tg_send(job.get("chatId"), job.get("text") or "")
            sent += 1
            try:
                _alerts_update(lambda st, jid=job.get("id"): _alerts_mark_sent(st, jid, now))
            except Exception:  # noqa: BLE001
                pass
        except Exception as exc:  # noqa: BLE001
            try:
                _alerts_update(lambda st, jid=job.get("id"), e=str(exc)[:100]:
                               _alerts_mark_failed(st, jid, e))
            except Exception:  # noqa: BLE001
                pass
    return sent


def _alerts_watcher():
    """감시 루프. alerts.loop.lock 을 잡은 워커 하나만 돈다(나머지 워커는 조용히 물러난다)."""
    lockf = None
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        lockf = open(ALERTS_LOOP_LOCK_PATH, "a+")
        if fcntl:
            try:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lockf.close()
                return
        _WATCHER["owner"] = True
    except Exception:  # noqa: BLE001
        return
    time.sleep(3)
    while True:
        try:
            _alerts_tick()
        except Exception:  # noqa: BLE001
            pass
        try:
            _backup_heartbeat()          # 아직 못 올린 저장이 있으면 여기서 확실히 올린다
        except Exception:  # noqa: BLE001
            pass
        try:
            _duel_heartbeat()            # 403 백오프가 끝난 뒤 못 올린 대결 저장이 있으면 여기서 올린다
        except Exception:  # noqa: BLE001
            pass
        time.sleep(ALERTS_INTERVAL)


def _alerts_start():
    """앱이 뜰 때 감시 스레드를 하나 띄운다(토큰이 없으면 감시할 것도 없다)."""
    th = _WATCHER.get("thread")
    if th is not None and th.is_alive():
        return
    try:
        th = threading.Thread(target=_alerts_watcher, name="alerts-watcher", daemon=True)
        th.start()
        _WATCHER["thread"] = th
    except Exception:  # noqa: BLE001
        pass


if TELEGRAM_BOT_TOKEN and os.environ.get("ALERTS_WATCH", "1") != "0":
    _alerts_start()
# 재배포로 /tmp 가 비더라도 연동·알림이 살아나게, 뜰 때 원격 사본부터 되살린다.
_backup_start()


# ── 라우트 ──────────────────────────────────────────────────
def _client_clean(v):
    return re.sub(r"[^A-Za-z0-9_-]", "", str(v or ""))[:48]


def _chat_clean(v):
    s = str(v if v is not None else "").strip()
    if re.match(r"^-?\d{4,20}$", s):
        return s
    return ""


def _market_clean(market):
    m = str(market or "").strip().upper()
    if not m or len(m) > 24:
        return ""
    if MARKET_RE.match(m) or STOCK_MAP.get(m):
        return m
    if crypto_ok(m):        # 거래소 접두어가 붙은 코인 알림(BINANCE:BTCUSDT 등)
        return m
    if re.match(r"^[A-Z0-9.^=\-]{1,20}$", m):
        return m
    return ""


def _pro_ok(code):
    code = str(code or "").strip()
    if not code or not PRO_ACCESS_CODES:
        return False
    return code in PRO_ACCESS_CODES


def _pro_from_request(body=None):
    body = body or {}
    return _pro_ok(body.get("proKey") or request.headers.get("X-Pro-Key") or request.args.get("proKey"))


def _alert_public(a, now=None):
    """밖으로 내보내는 알림 모양. chatId 는 끝 4자리만 보여 준다."""
    chat = str(a.get("chatId") or "")
    return {
        "id": a.get("id"),
        "market": a.get("market"),
        "tf": a.get("tf"),
        "kind": a.get("kind"),
        "label": a.get("label") or "",
        "targetPrice": a.get("targetPrice"),
        "p1": a.get("p1") or None,
        "p2": a.get("p2") or None,
        "direction": a.get("direction") or "cross",
        "threshold": a.get("threshold"),
        "lastValue": a.get("lastValue"),
        "windowSec": a.get("windowSec"),
        "cooldownSec": a.get("cooldownSec"),
        "scanCoins": a.get("scanCoins"),
        "scanHits": a.get("scanHits"),
        "repeatSec": _alert_repeat_sec(a),
        "firedCount": int(_num(a.get("firedCount"), 0) or 0),
        "lastFiredAt": a.get("lastFiredAt"),
        "drawId": a.get("drawId") or "",
        "createdAt": a.get("createdAt"),
        "triggered": bool(a.get("triggered")),
        "sent": bool(a.get("sent")),
        "firedAt": a.get("firedAt"),
        "firedPx": a.get("firedPx"),
        "lastCheck": a.get("lastCheck"),
        "replay": str(a.get("firedBy") or "") == "replay",
        "firedBar": a.get("firedBar"),
        "firedSide": a.get("firedSide") or "",
        "replayTruncated": bool(a.get("firedTruncated")),
        "replayUncheckedFrom": a.get("firedUncheckedFrom"),
        "replayCheckedFrom": a.get("firedCheckedFrom"),
        "replayBars": a.get("firedBars"),
        "failed": bool(a.get("tries") and int(_num(a.get("tries"), 0) or 0) >= ALERTS_TRIES_MAX),
        "chatTail": chat[-4:] if chat else "",
    }


@app.get("/api/alerts/config")
def api_alerts_config():
    """알림 화면이 처음 여는 설정 — 봇이 준비됐는지, 무료 한도, 감시 주기."""
    info = _tg_bot_info()
    resp = jsonify(
        ok=True,
        enabled=bool(info.get("enabled")),
        botUsername=info.get("username"),
        why=info.get("why") or "",
        maxFree=ALERTS_MAX_FREE,
        interval=ALERTS_INTERVAL,
        publicUrl=PUBLIC_URL,
        condKinds=list(ALERTS_COND_KINDS),
        volBars=ALERTS_VOL_BARS,
        repeatSecs=list(ALERT_REPEAT_SECS),
        allcoin={"windows": list(ALERTS_ALLCOIN_WINDOWS),
                 "cooldowns": list(ALERTS_ALLCOIN_COOLDOWNS),
                 "windowDefault": ALERTS_ALLCOIN_WINDOW_DEF,
                 "thresholdDefault": ALERTS_ALLCOIN_THRESHOLD_DEF,
                 "cooldownDefault": ALERTS_ALLCOIN_COOLDOWN_DEF,
                 "maxLines": ALERTS_ALLCOIN_MAX_LINES,
                 "minVolUsd": ALERTS_ALLCOIN_MIN_VOL_USD,
                 "minVolKrw": ALERTS_ALLCOIN_MIN_VOL_KRW,
                 "coins": _SCAN_STATE.get("coins") or None},
        backup=_backup_status(),
        watch="loop" if _WATCHER.get("owner") else ("on" if _WATCHER.get("thread") else "off"),
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/alerts/link-code")
def api_alerts_link_code():
    """텔레그램 연동 코드를 만들어 딥링크를 돌려준다. 코드는 30분만 산다."""
    body = request.get_json(silent=True) or {}
    client_id = _client_clean(body.get("clientId"))
    if not client_id:
        return jsonify(ok=False, error="bad_client"), 400
    info = _tg_bot_info()
    if not info.get("enabled"):
        return jsonify(ok=False, error="bot_not_ready"), 503
    code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    now = int(time.time())

    def fn(store):
        _alerts_gc(store, now)
        store.setdefault("links", {})[code] = {"at": now, "clientId": client_id}
        return code

    _alerts_update(fn)
    resp = jsonify(ok=True, code=code, botUsername=info.get("username"),
                   url="https://t.me/%s?start=%s" % (info.get("username"), code),
                   expiresIn=ALERTS_LINK_TTL)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _tg_take_updates():
    """getUpdates 로 새 메시지를 받아 /start 코드를 찾는다. (네트워크는 잠금 밖에서)"""
    store = _alerts_read()
    offset = int(_num((store.get("tg") or {}).get("offset"), 0) or 0)
    try:
        updates = _tg_call("getUpdates", {"offset": offset, "timeout": 0, "limit": 20,
                                         "allowed_updates": ["message"]}, timeout=6) or []
    except Exception:  # noqa: BLE001
        return {"ok": False, "linked": None, "updates": []}
    found = []
    top = offset
    for up in updates:
        try:
            up_id = int(up.get("update_id") or 0)
            top = max(top, up_id + 1)
            msg = up.get("message") or {}
            chat = msg.get("chat") or {}
            chat_id = chat.get("id")
            text = str(msg.get("text") or "")
            if chat_id is None or not text:
                continue
            token = ""
            m = re.search(r"/start\s+([A-Za-z0-9]{4,16})", text)
            if m:
                token = m.group(1).upper()
            else:
                m2 = re.search(r"\b([A-Z0-9]{8})\b", text.upper())
                if m2:
                    token = m2.group(1)
            if not token:
                continue
            name = " ".join(x for x in [chat.get("first_name"), chat.get("last_name")] if x) \
                or chat.get("username") or chat.get("title") or ""
            found.append({"code": token, "chatId": str(chat_id),
                          "name": str(name)[:40], "username": chat.get("username") or ""})
        except Exception:  # noqa: BLE001
            continue
    return {"ok": True, "linked": found, "offset": top}


def _alerts_bind_client(store, client_id, chat_id, name="", now=None):
    now = int(now or time.time())
    store.setdefault("clients", {})[client_id] = {"chatId": str(chat_id), "name": name or "",
                                                  "at": now}


@app.get("/api/alerts/link-status")
def api_alerts_link_status():
    """연동 확인 — 코드로 들어온 /start 메시지를 찾아 chat_id 를 묶는다."""
    code = re.sub(r"[^A-Za-z0-9]", "", request.args.get("code") or "").upper()[:16]
    client_id = _client_clean(request.args.get("clientId"))
    if not code:
        return jsonify(ok=False, error="bad_code"), 400
    store = _alerts_read()
    row = (store.get("links") or {}).get(code) or {}
    if row.get("chatId"):
        if client_id:
            _alerts_update(lambda st: _alerts_bind_client(st, client_id, row.get("chatId"), row.get("name") or ""))
        return jsonify(ok=True, linked=True, chatId=str(row.get("chatId")),
                       name=row.get("name") or "", chatTail=str(row.get("chatId"))[-4:])
    if not TELEGRAM_BOT_TOKEN:
        return jsonify(ok=False, error="bot_not_ready"), 503
    got = _tg_take_updates()
    if not got.get("ok"):
        return jsonify(ok=True, linked=False, note="telegram_unreachable")
    matched = None

    def fn(st):
        nonlocal matched
        _alerts_gc(st)
        tg = st.setdefault("tg", {})
        tg["offset"] = max(int(_num(tg.get("offset"), 0) or 0), int(got.get("offset") or 0))
        for row2 in got.get("linked") or []:
            target = (st.get("links") or {}).get(row2["code"])
            if not target:
                continue
            target["chatId"] = row2["chatId"]
            target["name"] = row2.get("name") or ""
            target["username"] = row2.get("username") or ""
            target["at"] = int(time.time())
            if code == row2["code"]:
                matched = dict(row2)
            if client_id and code == row2["code"]:
                _alerts_bind_client(st, client_id, row2["chatId"], row2.get("name") or "")
        return matched

    matched = _alerts_update(fn)
    if matched:
        resp = jsonify(ok=True, linked=True, chatId=str(matched.get("chatId")),
                       name=matched.get("name") or "", chatTail=str(matched.get("chatId"))[-4:])
        resp.headers["Cache-Control"] = "no-store"
        return resp
    resp = jsonify(ok=True, linked=False)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/alerts/link-chat")
def api_alerts_link_chat():
    """Chat ID 를 직접 넣어 연동한다. 봇이 그 대화를 볼 수 있는지 확인하고 인사 한 줄을 보낸다."""
    body = request.get_json(silent=True) or {}
    client_id = _client_clean(body.get("clientId"))
    chat_id = _chat_clean(body.get("chatId"))
    if not client_id or not chat_id:
        return jsonify(ok=False, error="bad_request"), 400
    info = _tg_bot_info()
    if not info.get("enabled"):
        return jsonify(ok=False, error="bot_not_ready"), 503
    try:
        _tg_send(chat_id, "✅ 차트핑 알림이 이 대화로 연결됐어요.\n"
                          "이제 차트에서 🔔 알림을 켜면 앱을 꺼 두어도 여기로 알려 드립니다.\n"
                          "English: This chat is now linked to your price alerts.")
    except RuntimeError as exc:
        return jsonify(ok=False, error="telegram_failed", detail=str(exc)[:120]), 400
    name = ""
    try:
        chat = _tg_call("getChat", {"chat_id": int(chat_id)}, timeout=6) or {}
        name = str(chat.get("first_name") or chat.get("title") or chat.get("username") or "")[:40]
    except Exception:  # noqa: BLE001
        pass
    _alerts_update(lambda st: _alerts_bind_client(st, client_id, chat_id, name))
    return jsonify(ok=True, linked=True, chatId=chat_id, name=name, chatTail=chat_id[-4:])


@app.post("/api/alerts/test")
def api_alerts_test():
    body = request.get_json(silent=True) or {}
    client_id = _client_clean(body.get("clientId"))
    chat_id = _chat_clean(body.get("chatId"))
    store = _alerts_read()
    bound = ((store.get("clients") or {}).get(client_id) or {}).get("chatId")
    chat_id = chat_id or str(bound or "")
    if not client_id or not chat_id:
        return jsonify(ok=False, error="not_linked"), 400
    if bound and str(bound) != chat_id:
        return jsonify(ok=False, error="not_linked"), 403
    try:
        _tg_send(chat_id, "🔔 테스트 알림이 도착했어요. 이 대화로 실시간 알림이 갑니다.\n"
                          "English: Test alert — real-time alerts will arrive here.")
    except RuntimeError as exc:
        return jsonify(ok=False, error="telegram_failed", detail=str(exc)[:120]), 400
    return jsonify(ok=True)


@app.get("/api/alerts")
def api_alerts_list():
    client_id = _client_clean(request.args.get("clientId"))
    pro = _pro_from_request()
    if not client_id:
        return jsonify(ok=False, error="bad_client"), 400
    store = _alerts_read()
    mine = [a for a in (store.get("alerts") or []) if str(a.get("clientId") or "") == client_id]
    mine.sort(key=lambda a: int(_num(a.get("createdAt"), 0) or 0))
    bound = (store.get("clients") or {}).get(client_id) or {}
    used = sum(1 for a in mine if not a.get("triggered"))
    resp = jsonify(
        ok=True,
        pro=pro,
        maxFree=ALERTS_MAX_FREE,
        limit=(ALERTS_MAX_KEEP if pro else ALERTS_MAX_FREE),
        used=used,
        freeLeft=(ALERTS_MAX_KEEP if pro else max(0, ALERTS_MAX_FREE - used)),
        chatLinked=bool(bound.get("chatId")),
        chatName=bound.get("name") or "",
        chatTail=str(bound.get("chatId") or "")[-4:],
        alerts=[_alert_public(a) for a in mine],
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


class _NotLinked(Exception):
    """텔레그램 연동 전에는 알림을 만들 수 없다(봇이 모르는 대화로 보내는 일을 막는다)."""


@app.post("/api/alerts")
def api_alerts_create():
    """텔레그램 알림 등록. 무료는 동시에 2개까지, PRO_ACCESS_CODES 로 풀린다.

    kind: hline | trendline (선에 닿으면) · kimp | rsi | vol (값이 기준을 넘으면).
    """
    body = request.get_json(silent=True) or {}
    client_id = _client_clean(body.get("clientId"))
    chat_id = _chat_clean(body.get("chatId"))
    market = _market_clean(body.get("market"))
    tf = str(body.get("tf") or "").strip().lower()
    kind = str(body.get("kind") or "hline").strip().lower()
    if kind in ("trend", "trendline"):
        kind = "trendline"
    cond = kind in ALERTS_COND_KINDS
    allc = kind == "allcoin"
    direction = str(body.get("direction") or "cross").strip().lower()
    if direction not in ("above", "below", "cross"):
        direction = "cross"
    if cond and direction not in ("above", "below"):
        direction = "above"
    allcoin_window, allcoin_cool = 0, 0
    if allc:
        # 전체 코인 — 종목을 고르지 않으므로 시장 대신 '창·기준·방향·쿨다운'을 받는다.
        allcoin_window = int(_num(body.get("windowSec")) or ALERTS_ALLCOIN_WINDOW_DEF)
        if allcoin_window not in ALERTS_ALLCOIN_WINDOWS:
            return jsonify(ok=False, error="bad_window"), 400
        all_thr = _num(body.get("threshold"))
        if all_thr is None or not (0.5 <= abs(float(all_thr)) <= 50.0):
            return jsonify(ok=False, error="bad_threshold"), 400
        mode = str(body.get("direction") or "both").strip().lower()
        direction = mode if mode in ("up", "down") else "both"
        allcoin_cool = int(_num(body.get("cooldownSec")) or ALERTS_ALLCOIN_COOLDOWN_DEF)
        if allcoin_cool not in ALERTS_ALLCOIN_COOLDOWNS:
            allcoin_cool = ALERTS_ALLCOIN_COOLDOWN_DEF
        market = "ALL"
        tf = ""
    label = str(body.get("label") or "").strip()[:40]
    lang = _lang_of(body.get("lang"))
    repeat_sec = _alert_repeat_in(body)
    if not client_id:
        return jsonify(ok=False, error="bad_client"), 400
    if repeat_sec is None:
        return jsonify(ok=False, error="bad_repeat"), 400     # 0·300·600 밖의 주기는 받지 않는다
    if not market:
        return jsonify(ok=False, error="bad_market"), 400
    if tf not in TIMEFRAMES:
        if cond and kind == "kimp":
            tf = "1h"                       # 김프는 봉을 안 보지만 링크에 쓸 봉은 있다
        elif allc:
            tf = "1h"                       # 전체 코인은 봉을 안 본다(링크 기본값만)
        else:
            return jsonify(ok=False, error="bad_tf"), 400
    if kind not in ("hline", "trendline") and not cond and not allc:
        return jsonify(ok=False, error="bad_kind"), 400
    if kind == "kimp":
        # 김프는 업비트 KRW 와 OKX USDT 를 견준다 — 거래소 접두어가 붙어 와도(BINANCE:BTCUSDT) OKX 표기로 맞춘다.
        if market.endswith("USDT") and ":" in market:
            market = (base_of(market) or "") + "USDT"
        if len(market) <= 4 or not market.endswith("USDT"):
            return jsonify(ok=False, error="bad_market"), 400   # 김프는 업비트 KRW 와 견줄 USDT 종목만

    now = int(time.time())
    rec = {
        "id": "a" + secrets.token_hex(5),
        "clientId": client_id,
        "chatId": chat_id,
        "market": market,
        "tf": tf,
        "kind": kind,
        "label": label,
        "direction": direction,
        "lang": lang,
        "repeatSec": repeat_sec,
        "firedCount": 0,
        "lastFiredAt": None,
        "drawId": re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("drawId") or ""))[:24],
        "createdAt": now,
        "triggered": 0,
        "firedAt": None,
        "firedPx": None,
        "lastPx": None,
        "tries": 0,
    }
    if cond:
        thr = _num(body.get("threshold"))
        if thr is None:
            return jsonify(ok=False, error="bad_threshold"), 400
        if kind == "kimp" and not (-100.0 < thr < 100.0):
            return jsonify(ok=False, error="bad_threshold"), 400
        if kind == "rsi" and not (0.0 < thr < 100.0):
            return jsonify(ok=False, error="bad_threshold"), 400
        if kind == "vol" and not (1.0 <= thr <= 1000.0):
            return jsonify(ok=False, error="bad_threshold"), 400
        rec["threshold"] = round(float(thr), 4)
        rec["lastValue"] = None
        rec["targetPrice"] = None
        rec["p1"] = rec["p2"] = None
    elif allc:
        rec["threshold"] = round(abs(float(all_thr)), 2)
        rec["windowSec"] = allcoin_window
        rec["cooldownSec"] = allcoin_cool
        rec["cool"] = {}
        rec["targetPrice"] = None
        rec["p1"] = rec["p2"] = None
        rec["lastValue"] = None
    elif kind == "hline":
        target = _num(body.get("targetPrice"))
        if target is None or not (target > 0):
            return jsonify(ok=False, error="bad_price"), 400
        rec["targetPrice"] = target
        rec["p1"] = rec["p2"] = None
    else:
        p1 = body.get("p1") or {}
        p2 = body.get("p2") or {}
        t1, t2 = _num(p1.get("t")), _num(p2.get("t"))
        v1, v2 = _num(p1.get("p")), _num(p2.get("p"))
        if t1 is None or t2 is None or v1 is None or v2 is None or t1 == t2 or min(v1, v2) <= 0:
            return jsonify(ok=False, error="bad_points"), 400
        rec["p1"] = {"t": int(t1), "p": float(v1)}
        rec["p2"] = {"t": int(t2), "p": float(v2)}
        rec["targetPrice"] = None
    pro = _pro_from_request(body)

    def fn(store):
        _alerts_gc(store, now)
        bound = ((store.get("clients") or {}).get(client_id) or {}).get("chatId")
        if not bound or not TELEGRAM_BOT_TOKEN:
            raise _NotLinked()
        rec["chatId"] = str(bound)
        if not pro and _alerts_active_count(store, client_id) >= ALERTS_MAX_FREE:
            raise _AlertLimit(_alerts_active_count(store, client_id), ALERTS_MAX_FREE)
        # 같은 자리 같은 조건이 이미 켜져 있으면 새로 만들지 않는다.
        dup = None
        for a in store.get("alerts") or []:
            if (str(a.get("clientId") or "") == client_id and not a.get("triggered")
                    and a.get("market") == market and a.get("kind") == kind
                    and a.get("direction") == direction and a.get("tf") == tf):
                if kind == "hline" and abs((_num(a.get("targetPrice")) or 0) - rec["targetPrice"]) <= 1e-12:
                    dup = a
                elif kind == "trendline" and (a.get("p1") or {}) == rec["p1"] and (a.get("p2") or {}) == rec["p2"]:
                    dup = a
                elif cond and abs((_num(a.get("threshold")) or 0) - rec["threshold"]) <= 1e-9:
                    dup = a
                elif (allc and int(_num(a.get("windowSec")) or 0) == rec.get("windowSec")
                      and abs((_num(a.get("threshold")) or 0) - rec["threshold"]) <= 1e-9):
                    dup = a
                if dup is not None:
                    break
        if dup is not None:
            # 반복 주기만 달라졌으면 알림을 하나 더 만들지 않고 그 주기를 바꾼다.
            changed = _alert_repeat_sec(dup) != repeat_sec
            if changed:
                dup["repeatSec"] = repeat_sec
            return {"dup": _alert_public(dup), "used": _alerts_active_count(store, client_id),
                    "repeatChanged": changed}
        store.setdefault("alerts", []).append(rec)
        return {"dup": None, "used": _alerts_active_count(store, client_id), "repeatChanged": False}

    try:
        out = _alerts_update(fn)
    except _NotLinked:
        return jsonify(ok=False, error="not_linked"), 400
    except _AlertLimit as lim:
        resp = jsonify(ok=False, error="limit_reached", maxFree=lim.max_free, used=lim.used, pro=False)
        resp.status_code = 402
        return resp
    return jsonify(ok=True, alert=(out or {}).get("dup") or _alert_public(rec), used=(out or {}).get("used", 1),
                   maxFree=ALERTS_MAX_FREE, pro=pro, duplicate=bool((out or {}).get("dup")),
                   repeatChanged=bool((out or {}).get("repeatChanged")))


@app.delete("/api/alerts/<alert_id>")
def api_alerts_delete(alert_id):
    client_id = _client_clean(request.args.get("clientId") or (request.get_json(silent=True) or {}).get("clientId"))
    if not client_id:
        return jsonify(ok=False, error="bad_client"), 400
    gone = {"n": 0}

    def fn(store):
        keep = []
        for a in store.get("alerts") or []:
            if str(a.get("id")) == str(alert_id) and str(a.get("clientId") or "") == client_id:
                gone["n"] += 1
                continue
            keep.append(a)
        store["alerts"] = keep
        return gone["n"]

    n = _alerts_update(fn)
    if not n:
        return jsonify(ok=False, error="not_found"), 404
    return jsonify(ok=True, deleted=n)


@app.post("/api/alerts/<alert_id>/rearm")
def api_alerts_rearm(alert_id):
    body = request.get_json(silent=True) or {}
    client_id = _client_clean(body.get("clientId"))
    pro = _pro_from_request(body)
    if not client_id:
        return jsonify(ok=False, error="bad_client"), 400
    hit = {"a": None}

    def fn(store):
        _alerts_gc(store)
        for a in store.get("alerts") or []:
            if str(a.get("id")) == str(alert_id) and str(a.get("clientId") or "") == client_id:
                if str(a.get("kind") or "") == "allcoin":
                    # 전체 코인 알림은 스스로 잠기지 않으니 '다시 시작'은 쿨다운·회차를 비운다.
                    a.update({"cool": {}, "firedCount": 0, "lastFiredAt": None, "firedAt": None,
                              "tries": 0, "sent": 0})
                    a.pop("err", None)
                    hit["a"] = _alert_public(a)
                    return hit["a"]
                if not a.get("triggered"):
                    # 반복 알림은 이미 울렸어도 '다시 시작'이면 회차를 처음부터 센다(다음 칙에 한 번 더).
                    if _alert_repeat_sec(a) > 0 and int(_num(a.get("firedCount"), 0) or 0) > 0:
                        a.update({"firedCount": 0, "lastFiredAt": None, "firedAt": None,
                                  "tries": 0, "sent": 0})
                        a.pop("err", None)
                    hit["a"] = _alert_public(a)
                    return hit["a"]
                if not pro and _alerts_active_count(store, client_id) >= ALERTS_MAX_FREE:
                    raise _AlertLimit(_alerts_active_count(store, client_id), ALERTS_MAX_FREE)
                a.update({"triggered": 0, "firedAt": None, "firedPx": None, "lastPx": None,
                          "lastValue": None, "tries": 0, "firedCount": 0, "lastFiredAt": None})
                a.pop("err", None)
                hit["a"] = _alert_public(a)
                return hit["a"]
        return None

    try:
        out = _alerts_update(fn)
    except _AlertLimit as lim:
        resp = jsonify(ok=False, error="limit_reached", maxFree=lim.max_free, used=lim.used)
        resp.status_code = 402
        return resp
    if not out:
        return jsonify(ok=False, error="not_found"), 404
    return jsonify(ok=True, alert=out)


@app.get("/api/alerts/backup")
def api_alerts_backup():
    """영구 백업 상태(운영 점검용) — 토큰·Gist ID 는 내보내지 않는다."""
    resp = jsonify(ok=True, **_backup_status())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/alerts/health")
def api_alerts_health():
    """운영 점검용 — 봇·감시 상태와 알림 수(토큰·chat_id 는 내보내지 않는다)."""
    store = _alerts_read()
    alerts = store.get("alerts") or []
    book = store.get("replays") if isinstance(store.get("replays"), dict) else {}
    runs = sorted([dict(v) for v in book.values() if isinstance(v, dict)],
                  key=lambda v: int(_num(v.get("at"), 0) or 0), reverse=True)[:20]
    return jsonify(
        ok=True,
        bot=bool(TELEGRAM_BOT_TOKEN),
        botUsername=_tg_bot_info().get("username"),
        watcher="loop" if _WATCHER.get("owner") else ("on" if _WATCHER.get("thread") else "off"),
        interval=ALERTS_INTERVAL,
        maxFree=ALERTS_MAX_FREE,
        replayGap=ALERTS_REPLAY_GAP,
        replayBarsMax=ALERTS_REPLAY_BARS_MAX,
        replays=runs,
        proCodes=len(PRO_ACCESS_CODES),
        lastCheck=max([int(_num(a.get("lastCheck"), 0) or 0) for a in alerts] or [0]) or None,
        staleSec=(int(time.time()) - max([int(_num(a.get("lastCheck"), 0) or 0) for a in alerts] or [0]))
        if any(_num(a.get("lastCheck")) for a in alerts) else None,
        active=sum(1 for a in alerts if not a.get("triggered")),
        triggered=sum(1 for a in alerts if a.get("triggered")),
        clients=len(store.get("clients") or {}),
        allcoinActive=sum(1 for a in alerts if str(a.get("kind") or "") == "allcoin" and not a.get("triggered")),
        scan={"at": _SCAN_STATE.get("at") or None, "coins": _SCAN_STATE.get("coins") or 0,
              "err": _SCAN_STATE.get("err") or "", "hist": len(_SCAN_HIST)},
        backup=_backup_status(),
        inquiryAdmins=len(_inquiry_admin_ids()),
    )


# --------------------------------------------------------------------------- 문의 접수 (광고·제휴)
# 방문자가 광고·제휴·버그·기타 문의를 남기면 운영자 텔레그램으로 바로 보낸다.
#  - 받는 사람은 환경변수 ADMIN_TG_CHAT_ID(쉼표로 여러 명). 보내는 봇 토큰은 위 알림용
#    TELEGRAM_BOT_TOKEN 을 그대로 쓴다. 토큰·chat_id 는 응답·로그·화면 어디에도 내보내지 않는다.
#  - 텔레그램이 설정되지 않았거나 발송이 실패해도 문의는 DATA_DIR/inquiries.jsonl 에 남긴다(유실 없음).
#  - 스팸 방지: 같은 방문자 60초 쿨다운·하루 20건, 길이 제한, 사람에게는 보이지 않는 칸(허니팟).
#    남기는 방문자 정보는 (IP+브라우저) 해시와 CDN 헤더가 알려 준 국가뿐이다.
ADMIN_TG_CHAT_ID = os.environ.get("ADMIN_TG_CHAT_ID", "").strip()
INQUIRY_FILE = "inquiries.jsonl"
INQUIRY_RATE_FILE = "inquiry_rate.json"
INQUIRY_MIN_GAP = 60          # 같은 방문자의 다음 문의까지 최소 간격(초)
INQUIRY_DAY_MAX = 20          # 같은 방문자의 하루 최대 문의 수
INQUIRY_CONTACT_MIN = 3
INQUIRY_CONTACT_MAX = 120
INQUIRY_MSG_MIN = 5
INQUIRY_MSG_MAX = 1500
INQUIRY_KEEP = 300            # 파일에 남겨 두는 최근 문의 수(넘치면 오래된 것부터 버린다)
INQUIRY_FILE_MAX = 512 * 1024  # 이 크기를 넘으면 INQUIRY_KEEP 줄만 남긴다
INQUIRY_CATS = ("ad", "bug", "etc")
INQUIRY_CAT_LABEL = {"ad": "광고·제휴", "bug": "버그·오류", "etc": "기타"}
_INQUIRY_LOCK = threading.Lock()


def _inquiry_admin_ids():
    """운영자 텔레그램 chat_id 목록. 환경변수는 부를 때마다 읽는다(배포 없이 바꿔도 다음 요청부터 적용)."""
    raw = os.environ.get("ADMIN_TG_CHAT_ID", ADMIN_TG_CHAT_ID) or ""
    out = []
    for part in re.split(r"[,\s;]+", str(raw)):
        part = part.strip()
        if re.fullmatch(r"-?\d{4,20}", part) and part not in out:
            out.append(part)
    return tuple(out)


def _inquiry_clean(text, limit):
    """제어문자를 지우고 공백을 정리한다. 줄바꿈은 살린다(문의 내용)."""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text if text is not None else ""))
    s = re.sub(r"[ \t\f\v]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:limit]


def _inquiry_country():
    """CDN 헤더가 알려 준 국가만 본다(문의 접수는 빨라야 하므로 IP 조회는 하지 않는다)."""
    cf = (request.headers.get("CF-IPCountry") or "").strip().upper()
    if re.fullmatch(r"[A-Z]{2}", cf) and cf not in ("XX", "T1"):
        return cf
    for key in ("X-Vercel-IP-Country", "X-Country-Code"):
        v = (request.headers.get(key) or "").strip().upper()
        if re.fullmatch(r"[A-Z]{2}", v) and v not in ("XX", "T1"):
            return v
    return ""


def _inquiry_rate_path():
    return os.path.join(DATA_DIR, INQUIRY_RATE_FILE)


def _inquiry_rate_check(key, now=None):
    """같은 방문자의 쿨다운·하루 한도 검사. 통과하면 1건으로 기록한다.

    반환: (허용?, 사유 'slow'|'day'|'', 기다릴 초). 워커가 둘이라 파일에 flock 을 걸고 센다.
    """
    now = time.time() if now is None else float(now)
    day = _kst_day(now)
    path = _inquiry_rate_path()
    lock_path = path + ".lock"
    lockf = None
    with _INQUIRY_LOCK:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(lock_path, "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            try:
                with open(path, "r", encoding="utf-8") as fp:
                    book = json.load(fp)
                if not isinstance(book, dict):
                    book = {}
            except Exception:  # noqa: BLE001
                book = {}
            row = book.get(key) if isinstance(book.get(key), dict) else {}
            last = _num(row.get("last")) or 0
            used = int(_num(row.get("n"), 0) or 0) if row.get("day") == day else 0
            if now - last < INQUIRY_MIN_GAP:
                return False, "slow", int(INQUIRY_MIN_GAP - (now - last)) + 1
            if used >= INQUIRY_DAY_MAX:
                return False, "day", 0
            book[key] = {"last": int(now), "day": day,
                         "n": used + 1 if row.get("day") == day else 1}
            # 오래된 방문자 기록은 버린다(파일이 무한정 커지지 않게).
            cut = int(now) - 86400
            book = {k: v for k, v in book.items()
                    if isinstance(v, dict) and (_num(v.get("last")) or 0) >= cut}
            tmp = path + ".%d.tmp" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(book, fp, separators=(",", ":"))
            os.replace(tmp, path)
            return True, "", 0
        except Exception:  # noqa: BLE001
            # 기록을 못 남기는 상황이면 문의를 막지 않는다(운영자가 놓치는 쪽이 더 나쁘다).
            return True, "", 0
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:  # noqa: BLE001
                pass


def _inquiry_store(rec):
    """문의를 파일에 한 줄로 남긴다. 텔레그램이 죽어 있어도 여기에는 남는다."""
    path = os.path.join(DATA_DIR, INQUIRY_FILE)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        if os.path.getsize(path) > INQUIRY_FILE_MAX:
            with open(path, "r", encoding="utf-8") as fp:
                lines = [ln for ln in fp.read().splitlines() if ln.strip()]
            keep = lines[-INQUIRY_KEEP:]
            tmp = path + ".%d.tmp" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as fp:
                fp.write("\n".join(keep) + "\n")
            os.replace(tmp, path)
    except Exception as exc:  # noqa: BLE001
        app.logger.warning("inquiry store failed: %s", str(exc)[:80])


def _inquiry_tg_text(rec):
    """운영자 텔레그램에 보낼 글. 방문자가 적은 연락처로 그대로 답장할 수 있게 담는다."""
    when = ""
    try:
        when = datetime.fromtimestamp(int(rec.get("at") or time.time()), _ALERT_TZ).strftime("%m/%d %H:%M")
    except Exception:  # noqa: BLE001
        pass
    cat = INQUIRY_CAT_LABEL.get(str(rec.get("cat") or ""), INQUIRY_CAT_LABEL["etc"])
    lines = ["📩 시세 차트 문의 · " + cat,
             "보낸 곳: " + str(rec.get("contact") or "—")]
    tail = []
    if rec.get("lang"):
        tail.append(str(rec["lang"]).upper())
    if rec.get("country"):
        tail.append(str(rec["country"]))
    if when:
        tail.append(when + " KST")
    if tail:
        lines.append(" · ".join(tail))
    lines.append("번호: " + str(rec.get("id") or ""))
    lines.append("")
    lines.append(str(rec.get("message") or ""))
    return "\n".join(lines)


@app.post("/api/inquiry")
def api_inquiry():
    """광고·제휴·버그 문의 접수 — 운영자 텔레그램으로 보내고 파일에도 남긴다."""
    body = request.get_json(silent=True) or {}
    # 허니팟: 화면에 보이지 않는 칸. 봇이 채웠으면 아무것도 하지 않고 성공으로 답한다.
    if str(body.get("hp") or "").strip():
        return jsonify(ok=True, delivered=False)
    contact = _inquiry_clean(body.get("contact"), INQUIRY_CONTACT_MAX)
    message = _inquiry_clean(body.get("message"), INQUIRY_MSG_MAX)
    cat = str(body.get("cat") or body.get("category") or "etc").strip().lower()[:8]
    if cat not in INQUIRY_CATS:
        cat = "etc"
    lang = str(body.get("lang") or "").strip().lower()[:5]
    lang = lang if lang in ("ko", "en", "ja", "tw", "es") else ""
    if len(contact) < INQUIRY_CONTACT_MIN:
        return jsonify(ok=False, error="contact_short"), 400
    if len(message) < INQUIRY_MSG_MIN:
        return jsonify(ok=False, error="message_short"), 400
    key = _visitor_hash(_ai_client_ip(), request.headers.get("User-Agent") or "")
    allowed, why, wait = _inquiry_rate_check(key)
    if not allowed:
        resp = jsonify(ok=False, error=("too_many" if why == "day" else "slow_down"), retryAfter=wait)
        resp.status_code = 429
        resp.headers["Retry-After"] = str(max(1, int(wait or 1)))
        return resp
    now = int(time.time())
    rec = {
        "id": "iq_%s_%s" % (datetime.fromtimestamp(now, _ALERT_TZ).strftime("%y%m%d%H%M%S"),
                             "".join(secrets.choice("23456789abcdefghjkmnpqrstuvwxyz") for _ in range(4))),
        "at": now,
        "cat": cat,
        "contact": contact,
        "message": message,
        "lang": lang,
        "country": _inquiry_country(),
        "visitor": key,
        "delivered": False,
    }
    admins = _inquiry_admin_ids()
    if admins and TELEGRAM_BOT_TOKEN:
        text = _inquiry_tg_text(rec)
        for chat_id in admins:
            try:
                _tg_send(chat_id, text)
                rec["delivered"] = True
            except Exception as exc:  # noqa: BLE001
                # 실패해도 문의는 파일에 남는다 — 토큰·chat_id 는 로그에 쓰지 않는다.
                app.logger.warning("inquiry telegram failed (%s): %s", rec["id"], str(exc)[:80])
    else:
        app.logger.warning("inquiry queued to file (%s): telegram not configured", rec["id"])
    _inquiry_store(rec)
    resp = jsonify(ok=True, delivered=bool(rec["delivered"]), id=rec["id"])
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# ⚔️ AI 대결 — 나 vs 차트핑 AI · 3일(72시간) 수익률 대결
#
# 가입·로그인이 없다. 내 대결 상태(포지션·현금)는 브라우저 localStorage 가 들고,
# AI 쪽은 이 서버가 '대결 시작 시각(start)' 하나만 받아 **실제 캔들로 다시 계산**한다.
# 같은 start 면 언제 물어도 같은 매매 일지가 나오는 결정론적 엔진이라, 대결별 상태를
# 서버에 저장할 필요가 없다 — Render 가 재배포로 /tmp 를 비워도 대결이 이어진다.
#
# AI 는 주요 코인 5종(BTC·ETH·SOL·XRP·DOGE)의 **15분봉**에서 차트핑이 이미 쓰는 지표
# (RSI 14, 일목균형표 구름대, EMA 9/21, MACD 히스토그램, 볼린저 20·2, 거래량 배수,
# 20봉 추세, 4봉 모멘텀, ATR 14 변동성)로 롱/숏을 잡고, 청산 규칙은 화면의 내 포지션과
# 똑같이 '레버리지의 95% 손실'에서 본다.
# 2026-12-18: 1시간봉 → 15분봉. 72시간을 288봉으로 훑어 15분마다 새로 판단한다.
# 2026-12-22 이종혁 님 "Ai 대결하는데 왜 매매안하지? 그리고 배율도 자유롭게 둬":
#   · 진입은 차트 지표의 '사건'(돌파·교차·과열·거래량·모멘텀)마다, 기간(1h~7d)에 맞춘
#     익절·손절(ATR 배수)·보유 봉 수로 짧은 대결에서도 몇 번씩 사고팔고,
#   · 배율은 1×~50× 자유 — 신호 확신도(score) 사다리 + 변동성(ATR) 상한 + 손절 시
#     총자산의 5%만 잃도록 증거금을 줄인다.
# ---------------------------------------------------------------------------
BATTLE_HOURS = 72
BATTLE_MAX_HOURS = 168      # 대결 기간 직접 선택 — 1시간 ~ 7일(168시간), 기본 72시간(3일)
BATTLE_SEED = 1000.0
BATTLE_LEV_MAX = 50          # AI 자유 배율 상한(1×~50×) — 확신도·변동성으로 정한다(2026-12-22)
BATTLE_FEE = 0.0005          # 한쪽 0.05% (진입·청산 각각)
BATTLE_MAX_POS = 3
BATTLE_HOLD_BARS = 20        # 최대 보유 봉 수(15분봉 20개 = 5시간) — 기간별 실제 값은 BATTLE_TF_PLAN
BATTLE_TAKE_PCT = 50.0       # 익절 상한(증거금 대비 %)
BATTLE_STOP_PCT = 50.0       # 손절 상한(증거금 대비 %)
BATTLE_MARGIN_FRAC = 0.25    # 한 포지션 증거금 상한(주문 가능 현금의 25%)
BATTLE_RISK_FRAC = 0.05      # 손절 한 번에 총자산의 5%까지만 잃게 증거금을 줄인다
BATTLE_COOLDOWN_BARS = 1     # 포지션이 끝난 코인은 1봉 쉬고 다시 본다(1시간 대결은 0)
BATTLE_UNIVERSE = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT")
_BATTLE_CACHE = {}
_BATTLE_LOCK = threading.Lock()
_BATTLE_HITS = {}


def _bt_rsi_series(closes, period=14):
    """Wilder RSI 전체 시계열. 봉이 모자란 자리는 None."""
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gain += d
        else:
            loss -= d
    avg_g, avg_l = gain / period, loss / period
    out[period] = 50.0 if avg_l <= 0 and avg_g <= 0 else (
        100.0 if avg_l <= 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l))
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + (d if d > 0 else 0.0)) / period
        avg_l = (avg_l * (period - 1) + (-d if d < 0 else 0.0)) / period
        out[i] = 100.0 if avg_l <= 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _bt_cloud(highs, lows):
    """일목균형표 선행스팬 A·B 를 '지금 봉' 자리로 옮긴 배열(26봉 앞당김)."""
    n = len(highs)
    a = [None] * n
    b = [None] * n
    tenkan, kijun, span_b = [None] * n, [None] * n, [None] * n
    for i in range(n):
        if i >= 8:
            tenkan[i] = (max(highs[i - 8:i + 1]) + min(lows[i - 8:i + 1])) / 2.0
        if i >= 25:
            kijun[i] = (max(highs[i - 25:i + 1]) + min(lows[i - 25:i + 1])) / 2.0
        if i >= 51:
            span_b[i] = (max(highs[i - 51:i + 1]) + min(lows[i - 51:i + 1])) / 2.0
    for i in range(n):
        j = i - 26
        if j >= 0 and tenkan[j] is not None and kijun[j] is not None:
            a[i] = (tenkan[j] + kijun[j]) / 2.0
            b[i] = span_b[j]
    return a, b


def _bt_ema_series(vals, period):
    """EMA 전체 시계열(첫 값은 period개 단순평균에서 시작). 봉이 모자란 자리는 None."""
    n = len(vals)
    out = [None] * n
    if period <= 0 or n < period:
        return out
    k = 2.0 / (period + 1.0)
    prev = sum(vals[:period]) / float(period)
    out[period - 1] = prev
    for i in range(period, n):
        prev = vals[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def _bt_atr_series(highs, lows, closes, period=14):
    """Wilder ATR — 봉마다의 진폭(TR)을 평활한 변동성. 봉이 모자란 자리는 None."""
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    tr = [0.0] * n
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    prev = sum(tr[1:period + 1]) / float(period)
    out[period] = prev
    for i in range(period + 1, n):
        prev = (prev * (period - 1) + tr[i]) / float(period)
        out[i] = prev
    return out


def _bt_prep(rows):
    """캔들 [시각, 시, 고, 저, 종, 거래량] → 지표가 붙은 배열 묶음.

    2026-12-22 이종혁 님 제보: "Ai 대결하는데 왜 매매안하지? 그리고 배율도 자유롭게 둬".
    AI 가 15분봉마다 지표 근거로 실제로 사고팔도록 지표를 넓혔다 — 일목 구름대·RSI 14·
    거래량 배수·20봉 추세에 **EMA 9/21, MACD(12,26,9) 히스토그램, 볼린저(20,2),
    ATR(14) 변동성, 4봉 모멘텀**을 더한다.
    """
    t = [int(r[0]) for r in rows]
    o = [float(r[1]) for r in rows]
    h = [float(r[2]) for r in rows]
    l = [float(r[3]) for r in rows]
    c = [float(r[4]) for r in rows]
    v = [float(r[5] or 0) for r in rows]
    n = len(c)
    a, b = _bt_cloud(h, l)
    vol = [None] * n
    for i in range(20, n):
        avg = sum(v[i - 19:i + 1]) / 20.0
        vol[i] = avg if avg > 0 else None
    ema9 = _bt_ema_series(c, 9)
    ema21 = _bt_ema_series(c, 21)
    ema12 = _bt_ema_series(c, 12)
    ema26 = _bt_ema_series(c, 26)
    macd = [None] * n
    for i in range(n):
        if ema12[i] is not None and ema26[i] is not None:
            macd[i] = ema12[i] - ema26[i]
    hist = [None] * n
    first = next((i for i, x in enumerate(macd) if x is not None), None)
    if first is not None and n > first + 8:
        prev = None
        k = 2.0 / 10.0
        for i in range(first, n):
            if prev is None:
                if i >= first + 8:
                    prev = sum(macd[i - 8:i + 1]) / 9.0
                    hist[i] = macd[i] - prev
            else:
                prev = macd[i] * k + prev * (1.0 - k)
                hist[i] = macd[i] - prev
    bb_up = [None] * n
    bb_lo = [None] * n
    for i in range(19, n):
        seg = c[i - 19:i + 1]
        mid = sum(seg) / 20.0
        sd = (sum((x - mid) ** 2 for x in seg) / 20.0) ** 0.5
        bb_up[i] = mid + 2.0 * sd
        bb_lo[i] = mid - 2.0 * sd
    atr = _bt_atr_series(h, l, c)
    atr_pct = [None] * n
    for i in range(n):
        if atr[i] is not None and c[i] > 0:
            atr_pct[i] = atr[i] / c[i] * 100.0
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v,
            "rsi": _bt_rsi_series(c), "a": a, "b": b, "vol": vol,
            "ema9": ema9, "ema21": ema21, "hist": hist,
            "bbu": bb_up, "bbl": bb_lo, "atr": atr, "atrp": atr_pct,
            "idx": {ts: i for i, ts in enumerate(t)}}


# 신호의 '사건' — 새로 생긴 돌파·교차·과열만 진입 방아쇠가 된다(구름대·20봉 추세는 방향 확신만 더한다).
# 추세가 이어지는 동안 같은 자리에서 계속 재진입하지 않게 하고, 대결 시작 순간에 사건이 하나도
# 없으면 구름대·추세만으로도 첫 포지션을 잡는다(allow_weak=True).
_BT_EVENT_KEYS = ("rsi_os", "rsi_ob", "ema_cross_up", "ema_cross_down",
                  "macd_bull", "macd_bear", "bb_up", "bb_down",
                  "vol_break", "mom_up", "mom_down")
_BT_EVENTS = set(_BT_EVENT_KEYS)


def _bt_signal(P, i, allow_weak=False):
    """한 봉이 마감된 자리에서의 AI 판단. 신호가 약하면 None.

    반환: {"side": "long"|"short", "score": 확신도, "k": 대표 지표 사유 키, "v": 값}.
    score 가 높을수록 여러 지표가 같은 방향을 가리킨 것 → _bt_lev_for 가 배율을 키운다.
    """
    if i is None or i < 1 or i >= len(P["t"]):
        return None
    c = P["c"][i]
    bull, bear = [], []
    a, b = P["a"][i], P["b"][i]
    if a is not None and b is not None:
        top, bot = max(a, b), min(a, b)
        if c > top and a > b:
            bull.append((0.9, "cloud_bull", None))
        elif c > top:
            bull.append((0.7, "cloud_bull", None))
        elif c < bot and a < b:
            bear.append((0.9, "cloud_bear", None))
        elif c < bot:
            bear.append((0.7, "cloud_bear", None))
    r = P["rsi"][i]
    rp = P["rsi"][i - 1]
    if r is not None:
        if r <= 30 and (rp is None or rp > 30):
            bull.append((1.2 + (30.0 - r) / 20.0, "rsi_os", round(r, 1)))
        elif r >= 70 and (rp is None or rp < 70):
            bear.append((1.2 + (r - 70.0) / 20.0, "rsi_ob", round(r, 1)))
    e9, e21 = P["ema9"][i], P["ema21"][i]
    p9, p21 = P["ema9"][i - 1], P["ema21"][i - 1]
    if e9 is not None and e21 is not None and p9 is not None and p21 is not None:
        if p9 <= p21 and e9 > e21:
            bull.append((1.1, "ema_cross_up", None))
        elif p9 >= p21 and e9 < e21:
            bear.append((1.1, "ema_cross_down", None))
    hst, hst_p = P["hist"][i], P["hist"][i - 1]
    if hst is not None and hst_p is not None:
        if hst_p <= 0 < hst:
            bull.append((1.0, "macd_bull", None))
        elif hst_p >= 0 > hst:
            bear.append((1.0, "macd_bear", None))
    u, lw = P["bbu"][i], P["bbl"][i]
    if u is not None and P["bbu"][i - 1] is not None and P["bbl"][i - 1] is not None:
        if c > u and P["c"][i - 1] <= P["bbu"][i - 1]:
            bull.append((0.9, "bb_up", None))
        elif c < lw and P["c"][i - 1] >= P["bbl"][i - 1]:
            bear.append((0.9, "bb_down", None))
    va = P["vol"][i]
    if va and P["v"][i] > 1.6 * va:
        body = (c - P["o"][i]) / (P["o"][i] or 1.0) * 100.0
        mult = round(P["v"][i] / va, 1)
        if body >= 0.25:
            bull.append((0.9, "vol_break", mult))
        elif body <= -0.25:
            bear.append((0.9, "vol_break", mult))
    if i >= 20:
        ma = sum(P["c"][i - 19:i + 1]) / 20.0
        ma_prev = sum(P["c"][i - 20:i]) / 20.0
        if c > ma and ma > ma_prev:
            bull.append((0.5, "trend_up", None))
        elif c < ma and ma < ma_prev:
            bear.append((0.5, "trend_down", None))
    at = P["atrp"][i]
    if at and i >= 4:
        mom = (c / P["c"][i - 4] - 1.0) * 100.0
        thr = max(0.8, 1.8 * at)
        if mom >= thr:
            bull.append((0.8, "mom_up", round(mom, 2)))
        elif mom <= -thr:
            bear.append((0.8, "mom_down", round(mom, 2)))
    bs = sum(w for w, _, _ in bull)
    ss = sum(w for w, _, _ in bear)
    if not allow_weak:
        # 사건(돌파·교차·과열…)이 있는 쪽만 신호로 친다. 구름대·20봉 추세(cloud_*, trend_*)는
        # 같은 방향의 확신(점수)만 보탠다 — 진입 방아쇠는 사건이어야 같은 자리에서 계속 재진입하지 않는다.
        if not any(k in _BT_EVENTS for _, k, _ in bull):
            bull = []
        if not any(k in _BT_EVENTS for _, k, _ in bear):
            bear = []
        bs = sum(w for w, _, _ in bull)
        ss = sum(w for w, _, _ in bear)

    def _top(lst):
        # 점수가 같으면 사건(돌파·교차) 지표를 대표 사유로 고른다 — 일지에 실제 방아쇠가 보이게.
        return max(lst, key=lambda x: (x[0], 1 if x[1] in _BT_EVENTS else 0))

    if bull and bs >= ss and bs >= 1.0:
        top = _top(bull)
        return {"side": "long", "score": bs - 0.35 * ss, "k": top[1], "v": top[2]}
    if bear and ss > bs and ss >= 1.0:
        top = _top(bear)
        return {"side": "short", "score": ss - 0.35 * bs, "k": top[1], "v": top[2]}
    return None


def _bt_liq(entry, side, lev):
    """화면(btLiq)과 같은 청산가 — 레버리지의 95%를 잃는 자리."""
    lev = max(1.0, min(100.0, float(lev or 1)))
    move = 0.95 / lev
    return entry * (1.0 + move) if side == "short" else entry * (1.0 - move)


def _bt_lev_for(score, atr_pct=None):
    """신호 확신도(score)와 15분봉 변동성(ATR%)으로 AI 의 배율을 자유롭게 정한다 — 1×~50×.

    2026-12-22 이종혁 님: "배율도 자유롭게 둬". 예전에는 점수가 아주 높아야 2~3배가 되어
    사실상 1배 고정이었다(실측 72시간 40건 중 39건 1배).
    ① 확신도 사다리 — 지표가 여러 개 같은 방향이면 점수가 커지고 배율이 커진다(5×→50×).
    ② 변동성 상한 — 청산(증거금 95% 손실)이 15분봉 ATR 의 2.2배보다 가까우면 배율을 낮춘다.
    """
    if score is None:
        return 5
    lev = 5
    for need, val in ((3.6, 50), (3.0, 30), (2.5, 20), (2.1, 15), (1.7, 10), (1.35, 7)):
        if score >= need:
            lev = val
            break
    if atr_pct and atr_pct > 0:
        cap = int(0.95 / (2.2 * atr_pct / 100.0))
        lev = min(lev, max(1, cap))
    return int(max(1, min(BATTLE_LEV_MAX, lev)))


# 기간별 AI 매매 계획 — (최대 기간(시간), 익절 ATR배수, 손절 ATR배수, 최대 보유 봉 수, 익절 상한 %, 손절 상한 %).
# 짧은 대결은 목표를 촘촘히 잡아 안에서 끊임없이 사고팔고, 긴 대결은 수수료(0.05%×레버리지)가
# 잔손익을 갉아먹지 않게 15분봉 ATR 몇 배 폭으로 크게 잡는다.
BATTLE_TF_PLAN = (
    (1,   1.0, 0.8,  2, 20.0, 16.0),    # 1시간 — 30분 보유
    (6,   1.4, 1.0,  5, 30.0, 30.0),    # 6시간 — 75분 보유
    (24,  2.2, 1.5, 12, 40.0, 40.0),    # 1일   — 3시간 보유
    (72,  2.6, 1.8, 16, 45.0, 45.0),    # 3일   — 4시간 보유
    (168, 2.6, 1.8, 16, 50.0, 50.0),    # 7일   — 4시간 보유
)


def _bt_exit_plan(hours):
    """대결 기간(hours)에 맞는 AI 청산 계획 — (tp_atr, sl_atr, hold_bars, cap_tp%, cap_sl%)."""
    try:
        h = int(hours or BATTLE_HOURS)
    except Exception:  # noqa: BLE001
        h = BATTLE_HOURS
    for row in BATTLE_TF_PLAN:
        if h <= row[0]:
            return row[1:]
    return BATTLE_TF_PLAN[-1][1:]


def _bt_tpsl(lev, atr_pct, plan):
    """포지션의 익절·손절 폭(증거금 대비 %) — 15분봉 ATR×배율로 정하고 바닥·상한을 씌운다."""
    tp_atr, sl_atr, _hold, cap_tp, cap_sl = plan
    atr = max(0.05, float(atr_pct or 0.3))
    tp = max(2.5, min(cap_tp, tp_atr * atr * lev))
    sl = max(2.0, min(cap_sl, sl_atr * atr * lev))
    return tp, sl


BATTLE_FETCH_WAIT = 14      # 캔들 다섯 종목을 차례로 받으며 기다려 주는 최대 시간(초)


def _bt_bars(market, hours=BATTLE_HOURS):
    # 15분봉 — 워밍업 약 110봉 + 대결 기간(시간×4봉). 기본 72시간은 450봉, 7일(168시간)이면 792봉.
    #  (CANDLE_COUNT_MAX 1200 안에서 넉넉히)
    h = max(1, min(BATTLE_MAX_HOURS, int(hours or BATTLE_HOURS)))
    count = max(450, min(1150, h * 4 + 120))
    return fetch_candles_ex(market, "15m", count)


def _bt_engine(start, now, hours=BATTLE_HOURS):
    """start~now 사이 AI 의 실제 매매 일지·자산 곡선.

    hours: 대결 기간(시간). 기본 72시간(3일) · 화면에서 1h·6h·1d·3d·7d 를 고르면 그 기간에 맞춰
    start + hours 에서 멈춘다.
    """
    try:
        hours = int(hours or BATTLE_HOURS)
    except Exception:  # noqa: BLE001
        hours = BATTLE_HOURS
    hours = max(1, min(BATTLE_MAX_HOURS, hours))
    end = start + hours * 3600
    stop = min(end, now)
    data = {}

    def _one(m):
        try:
            rows = _bt_bars(m, hours)
        except Exception as exc:  # noqa: BLE001
            return m, None, "err:%s" % str(exc)[:60]
        if len(rows) < 40:
            return m, None, "short:%d" % len(rows)
        return m, rows, None

    # 캔들은 화면과 똑같이 **한 종목씩 차례로** 받는다(화면의 /api/candles 와 같은 경로).
    # 동시에 다섯을 던지면 OKX 가 잠깐 막혀(429) 다른 거래소 대체로 넘어가며 9초를 넘겼다.
    # 전체 시간이 BATTLE_FETCH_WAIT 를 넘으면 받은 것까지만 쓰고 계산한다.
    got = []
    started = time.time()
    for m in BATTLE_UNIVERSE:
        if time.time() - started > BATTLE_FETCH_WAIT:
            break
        got.append(_one(m))
    # 받은 순서가 아니라 정해진 순서(BTC·ETH·SOL·XRP·DOGE)로 넣는다 —
    # 점수가 같을 때 어느 코인을 먼저 잡는지가 흔들리면 '같은 시작 → 같은 일지'가 깨진다.
    order = {m: i for i, m in enumerate(BATTLE_UNIVERSE)}
    why = []
    for m, rows, err in sorted(got, key=lambda r: order.get(r[0], 99)):
        if rows:
            data[m] = _bt_prep(rows)
        elif err:
            why.append("%s %s" % (m, err))
    if not data:
        raise RuntimeError("no_candles " + (" | ".join(why) if why else "timeout"))

    ref = data.get("BTCUSDT") or list(data.values())[0]
    times = [ts for ts in ref["t"] if start <= ts <= stop]
    if not times:
        times = [stop]

    plan = _bt_exit_plan(hours)
    _tp_atr, _sl_atr, hold_bars, _cap_tp, _cap_sl = plan
    cooldown = 0 if hours <= 1 else BATTLE_COOLDOWN_BARS

    cash = BATTLE_SEED
    pos = []
    trades = []
    curve = []
    seq = [0]
    last_close = {}

    def _bt_ret(p, px):
        move = (px / p["px"] - 1.0) if p["px"] else 0.0
        if p["side"] == "short":
            move = -move
        return move * p["lev"]

    def mark(px_of):
        eq = cash
        for p in pos:
            eq += p["margin"] * (1.0 + _bt_ret(p, px_of(p["m"])))
        return eq

    def close_pos(p, px, ts, why, wv=None):
        nonlocal cash
        pnl = p["margin"] * _bt_ret(p, px)
        fee = p["margin"] * p["lev"] * BATTLE_FEE
        cash += max(0.0, p["margin"] + pnl) - fee
        tr = {"id": p["id"], "m": p["m"], "side": p["side"], "lev": p["lev"],
              "px": round(p["px"], 8), "t": p["t"], "margin": round(p["margin"], 2),
              "closeT": int(ts), "closePx": round(px, 8),
              "retPct": round(pnl / p["margin"] * 100.0 if p["margin"] else 0.0, 2),
              "pnl": round(pnl, 2), "reason": p["reason"], "exit": {"k": why, "v": wv}}
        trades.append(tr)

    def open_pos(m, i, sig, ts, px):
        nonlocal cash
        P = data[m]
        atr_pct = P["atrp"][i] if i is not None and 0 <= i < len(P["atrp"]) else None
        lev = _bt_lev_for(sig["score"], atr_pct)
        tp_pct, sl_pct = _bt_tpsl(lev, atr_pct, plan)
        equity = cash
        for q in pos:
            equity += q["margin"]
        cap = cash * BATTLE_MARGIN_FRAC
        if sl_pct > 0:
            cap = min(cap, equity * BATTLE_RISK_FRAC / (sl_pct / 100.0))
        margin = round(min(cap, cash), 2)
        if margin < 10:
            return False
        fee = margin * lev * BATTLE_FEE
        cash -= margin + fee
        seq[0] += 1
        if sig["side"] == "short":
            tp_px = px * (1.0 - tp_pct / 100.0 / lev)
            sl_px = px * (1.0 + sl_pct / 100.0 / lev)
        else:
            tp_px = px * (1.0 + tp_pct / 100.0 / lev)
            sl_px = px * (1.0 - sl_pct / 100.0 / lev)
        pos.append({"id": "bt%d" % seq[0], "m": m, "side": sig["side"], "lev": lev,
                    "px": px, "t": ts, "margin": margin, "bar": 0,
                    "liq": _bt_liq(px, sig["side"], lev),
                    "tp": tp_px, "sl": sl_px, "tpPct": round(tp_pct, 2), "slPct": round(sl_pct, 2),
                    "reason": {"k": sig["k"], "v": sig["v"]}})
        return True

    # ① 시작 직전에 마감된 봉으로 첫 판단 — 시작하자마자 AI 가 움직이게.
    #    사건(돌파·교차·과열·거래량·모멘텀) 신호가 하나도 없으면 구름대·추세만으로도 시작 포지션을 잡는다.
    def _start_signal(P):
        i = None
        for ts in P["t"]:
            if ts + 900 <= start:
                i = P["idx"][ts]
            else:
                break
        return i, _bt_signal(P, i)

    picked = []
    for m, P in data.items():
        i, sig = _start_signal(P)
        if sig:
            picked.append((sig["score"], order.get(m, 99), m, i, sig))
    if not picked:
        for m, P in data.items():
            i, _ = _start_signal(P)
            sig = _bt_signal(P, i, allow_weak=True)
            if sig:
                picked.append((sig["score"], order.get(m, 99), m, i, sig))
    picked.sort(key=lambda x: (-x[0], x[1]))
    for sc, _o, m, i, sig in picked:
        if len(pos) >= BATTLE_MAX_POS:
            break
        open_pos(m, i, sig, start, data[m]["c"][i])

    for ts in times:
        # 1) 봉의 고·저로 청산·손절·익절을 본다.
        for p in list(pos):
            P = data.get(p["m"])
            if not P:
                continue
            i = P["idx"].get(ts)
            if i is None:
                p["bar"] += 1
                continue
            p["bar"] += 1
            hi, lo, cl, op = P["h"][i], P["l"][i], P["c"][i], P["o"][i]
            # 갭으로 청산가 너머에서 열리면 그 자리에서 청산
            if p["side"] == "long" and op <= p["liq"]:
                close_pos(p, op, ts, "liquidated")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            if p["side"] == "short" and op >= p["liq"]:
                close_pos(p, op, ts, "liquidated")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            # 같은 봉에서 손절·익절이 모두 닿으면 손절을 먼저 본다(보수적).
            if p["side"] == "long" and lo <= p["sl"]:
                close_pos(p, p["sl"], ts, "exit_stop")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            if p["side"] == "short" and hi >= p["sl"]:
                close_pos(p, p["sl"], ts, "exit_stop")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            if p["side"] == "long" and hi >= p["tp"]:
                close_pos(p, p["tp"], ts, "exit_take")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            if p["side"] == "short" and lo <= p["tp"]:
                close_pos(p, p["tp"], ts, "exit_take")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
            if p["bar"] >= hold_bars:
                close_pos(p, cl, ts, "exit_time")
                pos.remove(p)
                last_close[p["m"]] = ts
                continue
        # 2) 반대 신호가 세면 접고, 새 신호가 세면 들어간다.
        cands = []
        for m, P in data.items():
            i = P["idx"].get(ts)
            sig = _bt_signal(P, i)
            if sig:
                cands.append((sig["score"], order.get(m, 99), m, sig, P["c"][i], i))
        cands.sort(key=lambda x: (-x[0], x[1]))
        for p in list(pos):
            for sc, _o, m, sig, px, _i in cands:
                if m != p["m"]:
                    continue
                if sig["side"] != p["side"] and sig["score"] >= 1.2:
                    close_pos(p, px, ts, "exit_rev")
                    pos.remove(p)
                    last_close[p["m"]] = ts
                break
        for sc, _o, m, sig, px, i in cands:
            if len(pos) >= BATTLE_MAX_POS:
                break
            if m in [p["m"] for p in pos]:
                continue
            if cooldown and m in last_close and ts - last_close[m] <= cooldown * 900:
                continue
            open_pos(m, i, sig, ts, px)

        def _px_now(mm, _ts=ts):
            P = data[mm]
            i = P["idx"].get(_ts)
            return P["c"][i if i is not None else len(P["c"]) - 1]
        curve.append([int(ts), round(mark(_px_now), 2)])

    open_rows = []
    for p in pos:
        P = data[p["m"]]
        px = P["c"][-1]
        open_rows.append({"id": p["id"], "m": p["m"], "side": p["side"], "lev": p["lev"],
                          "px": round(p["px"], 8), "t": p["t"], "margin": round(p["margin"], 2),
                          "liq": round(p["liq"], 8), "pxNow": round(px, 8),
                          "retPct": round(_bt_ret(p, px) * 100.0, 2),
                          "reason": p["reason"]})
    equity = round(mark(lambda mm: data[mm]["c"][-1]), 2)
    win = len([t for t in trades if t["pnl"] > 0])
    return {
        "start": int(start), "now": int(now), "end": int(end), "hours": hours,
        "seed": BATTLE_SEED, "universe": list(data.keys()),
        "ai": {
            "cash": round(cash, 2), "equity": equity,
            "retPct": round((equity / BATTLE_SEED - 1.0) * 100.0, 2),
            "trades": trades[-40:], "open": open_rows,
            "curve": curve[-160:],
            "win": win, "loss": len(trades) - win, "closed": len(trades),
        },
    }

def _bt_rate_ok(key, limit=40, window=60):
    now = time.time()
    hits = _BATTLE_HITS.get(key) or []
    hits = [h for h in hits if now - h < window]
    if len(hits) >= limit:
        _BATTLE_HITS[key] = hits
        return False
    hits.append(now)
    _BATTLE_HITS[key] = hits
    if len(_BATTLE_HITS) > 4000:
        for k in [k for k, v in list(_BATTLE_HITS.items()) if not v or now - v[-1] > 600]:
            _BATTLE_HITS.pop(k, None)
    return True


@app.get("/api/battle/ai-feed")
def battle_ai_feed():
    """⚔️ AI와 대결의 매매 일지 — start(대결 시작 시각)만 받아 결정론적으로 다시 계산한다.

    hours(선택, 1~168) — 고른 대결 기간. 없으면 기본 72시간(3일).
    """
    raw = (request.args.get("start") or "").strip()
    if not re.fullmatch(r"\d{9,13}", raw):
        return _fail("bad_start", raw, 400)
    start = int(raw)
    if start > 10 ** 11:
        start //= 1000
    raw_h = (request.args.get("hours") or "").strip()
    hours = BATTLE_HOURS
    if raw_h:
        try:
            hours = int(round(float(raw_h)))
        except Exception:  # noqa: BLE001
            return _fail("bad_hours", raw_h, 400)
        if hours < 1 or hours > BATTLE_MAX_HOURS:
            return _fail("bad_hours", raw_h, 400)
    now = int(time.time())
    if start > now:
        start = now
    if start < now - 40 * 86400:
        return _fail("bad_start", raw, 400)
    if not _bt_rate_ok(_ai_rate_key()):
        resp, status = _fail("slow_down", None, 429)
        resp.headers["Retry-After"] = "30"
        return resp, status

    key = (start, hours, now // 20)
    ck = (start, hours)
    with _BATTLE_LOCK:
        hit = _BATTLE_CACHE.get(ck)
    if hit and hit[0] == key[2]:
        payload = hit[1]
    else:
        try:
            payload = _bt_engine(start, now, hours)
        except Exception as exc:  # noqa: BLE001
            return _fail("battle_unavailable", exc)
        with _BATTLE_LOCK:
            _BATTLE_CACHE[ck] = (key[2], payload)
            if len(_BATTLE_CACHE) > 64:
                for k in list(_BATTLE_CACHE)[:-32]:
                    _BATTLE_CACHE.pop(k, None)
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp

# ══════════════════════════════════════════════════════════════════════
# 👥 친구·단체 대결 — 무가입 초대 링크 방
#
#   방 하나에 최대 30명이 같은 기간(최소 30분 ~ 최대 7일) 동안 $1,000 로 겨룬다.
#   개인전(solo)은 수익률 순위, 단체전(team)은 A/B 팀 평균 수익률 + 팀 총자산.
#   매매는 각자 브라우저에서 돌고(⚔️ 3일 AI 대결과 같은 엔진), 서버에는 방 코드·
#   닉네임·수익률 숫자만 오간다. 초대 링크는 https://aichartping.com/?duel=코드.
#
#   Render 무료 서버는 재배포할 때 DATA_DIR(/tmp)이 비므로, 바뀔 때마다 알림 백업과
#   같은 비공개 Gist 에 `chartping-duels.json` 한 파일로 올려 두고 서버가 뜰 때 되살린다.
#   ⚠️ 알림 백업(`chartping-alerts.json`)은 절대 건드리지 않는다 — PATCH 에 그 파일을
#   싣지 않으므로 Gist 안의 다른 파일은 그대로 남는다.
DUEL_SEED = 1000.0
DUEL_MIN_MIN = 30
DUEL_MAX_MIN = 7 * 24 * 60                 # 10,080분 = 7일
DUEL_MAX_PARTICIPANTS = 30
DUEL_MAX_ROOMS = 100
DUEL_KEEP_SEC = 7 * 86400                  # 끝난 방은 7일 뒤 정리
DUEL_HIST_MAX = 240
DUEL_FINAL_GRACE = 600                     # 종료 뒤 최종 정산 1회를 허용하는 시간(초)
DUEL_NAME_MAX = 16
DUEL_TEAM_MAX = 12
DUEL_TITLE_MAX = 40
DUEL_STAKE_MAX = 24                      # 내기 미션(재미로 정하는 한 줄) — 돈·송금 없음
DUEL_WAIT_KEEP_SEC = 24 * 3600           # 대기실(waiting) 방은 만든 지 24시간이 지나면 정리한다
DUEL_STATUSES = ("waiting", "running", "ended")
DUEL_PATH = os.path.join(DATA_DIR, "duels.json")
DUEL_LOCK_PATH = os.path.join(DATA_DIR, "duels.lock")
DUEL_LOCK = threading.Lock()
DUEL_GIST_FILE = "chartping-duels.json"
DUEL_PUSH_GAP = 60           # Gist 에는 이 간격보다 자주 올리지 않는다(2026-12-22 20→60초 · 요청을 오래 붙잡지 않게)
DUEL_FORCE_WAIT = 4.0        # 방을 만들거나 끝낼 때 — 앞선 올리기가 끝나기를 이만큼만 기다린다
DUEL_CREATE_WAIT = 0.15      # 방 만들기 응답에서 Gist 올리기를 기다려 주는 최대 시간(초) — 남은 올리기는 짧은 스레드가 잇는다(2026-12-21)
DUEL_SNAP_LOCK = threading.Lock()   # Gist로 보낼 최신 스냅샷 읽기·직렬화만 보호하는 별도 백업 락(저장 락 DUEL_LOCK과 분리 — 2026-12-22)
_DUEL_HITS = {}
_DUEL_FLUSH_LOCK = threading.Lock()
_DUEL_BK = {"seqSaved": 0, "seqPushed": 0, "running": False, "again": False,
            "lastAt": 0.0, "err": "", "okAt": 0, "pushed": 0, "skipped": 0,
            "restored": False, "restoredAt": 0, "warned": False,
            "saved": 0, "kicked": 0, "busySkip": 0, "backoffSkip": 0,
            "threadErr": "", "pushing": False}


class _DuelFull(Exception):
    """방 정원(30명) 또는 방 개수 상한(100개)을 넘겼다."""


def _duel_blank():
    return {"seq": 0, "rev": 0, "savedAt": 0, "rooms": {}}


def _duel_norm(d):
    """어떤 모양의 dict 든 저장소 모양으로 맞춘다(파일·원격 백업 공통)."""
    base = _duel_blank()
    if not isinstance(d, dict):
        return base
    base.update(d)
    if not isinstance(base.get("rooms"), dict):
        base["rooms"] = {}
    return base


def _duel_read():
    try:
        with open(DUEL_PATH, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        if isinstance(d, dict):
            return _duel_norm(d)
    except Exception:  # noqa: BLE001
        pass
    return _duel_blank()


def _duel_write_file(store):
    """원자적으로 파일에만 쓴다(워커가 둘이어도 반쯤 쓰인 파일을 읽지 않게). Gist 백업은 부르는 쪽이 따로 깨운다."""
    try:
        store["savedAt"] = int(time.time())
        store["rev"] = int(_num(store.get("rev"), 0) or 0) + 1
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, "duels.%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(store, fp, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, DUEL_PATH)
    except Exception:  # noqa: BLE001
        pass
    _DUEL_BK["seqSaved"] = int(_DUEL_BK.get("seqSaved") or 0) + 1
    _DUEL_BK["saved"] = int(_DUEL_BK.get("saved") or 0) + 1


def _duel_write(store, force=False, quick=False):
    """파일에 쓰고 Gist 백업을 깨운다.

    force=True 면 Gist 백업의 간격을 건너뛴다(방 생성·시작·종료 직후의 저장).
    quick=True 면 Gist 올리기를 DUEL_CREATE_WAIT 만큼만 기다리고 응답한다(방 만들기 — 2026-12-21).
    _duel_update 는 저장소 잠금 안에서는 _duel_write_file 만 부르고, 잠금을 놓은 뒤
    _duel_kick 을 따로 부른다(2026-12-22 — 느린 Gist 왕복 동안 저장 락을 쥐지 않는다).
    """
    _duel_write_file(store)
    if quick:
        _duel_kick(force=force, wait=DUEL_CREATE_WAIT)
    else:
        _duel_kick(force=force)


def _duel_update(fn, force=False, quick=False):
    """잠금 안에서 저장소를 읽어 fn(store) 를 부르고 저장한다. fn 이 예외를 던지면 저장하지 않는다.

    force=True 는 방 생성·시작·종료처럼 직후에 재배포돼도 Gist 에 남아야 하는 저장이다.
    quick=True 는 그 올리기를 짧게만 기다리고 응답한다(방 만들기 응답 속도 — 2026-12-21).
    2026-12-22: 파일 저장이 끝나면 DUEL_LOCK·flock 을 먼저 놓고 Gist 로 올린다 —
    느린 Gist PATCH(quick=False, 최악 수십초)를 잠금을 쥔 채 기다리지 않아 다른 요청이
    줄 서지 않는다. 올릴 때는 별도 백업 락(DUEL_SNAP_LOCK)으로 최신 스냅샷을 직렬화한다.
    """
    lockf = None
    with DUEL_LOCK:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(DUEL_LOCK_PATH, "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            store = _duel_read()
            out = fn(store)
            _duel_gc(store)
            _duel_write_file(store)
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:  # noqa: BLE001
                pass
    if quick:
        _duel_kick(force=force, wait=DUEL_CREATE_WAIT)
    else:
        _duel_kick(force=force)
    return out


def _duel_status(room, now_ms=None):
    """방 상태 — 새 방은 waiting → (방장 시작) running → ended.

    status 가 없는 2026-12-21 이전 방(레거시)은 startAt·endAt·endedBy 로 판정해
    이미 진행 중이거나 끝난 방이 깨지지 않게 한다. 명시적 running·waiting 이라도
    endAt 이 지났거나 과거로 적혀 있으면 ended 로 본다.
    """
    if not isinstance(room, dict):
        return "ended"
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    st = str(room.get("status") or "").strip().lower()
    end_at = int(_num(room.get("endAt"), 0) or 0)
    if st == "waiting":
        if end_at and now_ms >= end_at:
            return "ended"
        return "waiting"
    if room.get("endedAt") or room.get("endedBy") or st == "ended":
        return "ended"
    if end_at and now_ms >= end_at:
        return "ended"
    if st == "running":
        return "running"
    # status 없는 레거시 방 — 시작 시각이 있으면 진행 중, 없으면 대기실
    return "running" if int(_num(room.get("startAt"), 0) or 0) > 0 else "waiting"


def _duel_gc(store, now=None):
    """끝난 지 7일 지난 방·하루 지난 대기실·넘치게 쌓인 방을 버린다."""
    now_ms = int((now or time.time()) * 1000)
    rooms = store.get("rooms") or {}

    def _dead(row):
        end_at = int(_num(row.get("endAt"), 0) or 0)
        if end_at > 0:
            return (now_ms - end_at) > DUEL_KEEP_SEC * 1000
        created = int(_num(row.get("createdAt"), 0) or 0)
        return created <= 0 or (now_ms - created) > DUEL_WAIT_KEEP_SEC * 1000

    for rid in [r for r, row in rooms.items() if not isinstance(row, dict) or _dead(row)]:
        rooms.pop(rid, None)
    extra = len(rooms) - DUEL_MAX_ROOMS
    if extra > 0:
        old = sorted(rooms.items(), key=lambda kv: int(_num((kv[1] or {}).get("endAt"), 0) or 0)
                     or int(_num((kv[1] or {}).get("createdAt"), 0) or 0))
        for rid, _row in old[:extra]:
            rooms.pop(rid, None)
    store["rooms"] = rooms
    return store


def _duel_code(rooms):
    """초대 링크에 쓰는 짧은 코드 — 손으로 옮겨 적기 쉽게 0·O·1·I 를 뺀 32자 6자리."""
    for _ in range(60):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        if code not in rooms:
            return code
    raise _DuelFull()


def _duel_name(raw, fallback=""):
    s = re.sub(r"[\x00-\x1f\x7f<>]", "", str(raw or "")).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:DUEL_NAME_MAX] or fallback


def _duel_team(raw):
    v = str(raw or "").strip().upper()
    return v if v in ("A", "B") else "A"


def _duel_stake(raw):
    """내기 미션 — 꼴찌가 하기로 한 한 줄(최대 24자).

    재미로 정하는 문구일 뿐이고 금전 결제·송금 기능은 두지 않는다. 태그는 지우고
    줄바꿈·탭은 한 칸으로 바꾸며, 공백은 한 칸으로 줄인다(방 제목·닉네임과 같은 규칙).
    """
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(raw or ""))
    s = s.replace("<", "").replace(">", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:DUEL_STAKE_MAX]


def _duel_rate_ok(key, limit=60, window=60):
    now = time.time()
    hits = _DUEL_HITS.get(key) or []
    hits = [h for h in hits if now - h < window]
    if len(hits) >= limit:
        _DUEL_HITS[key] = hits
        return False
    hits.append(now)
    _DUEL_HITS[key] = hits
    if len(_DUEL_HITS) > 4000:
        for k in [k for k, v in list(_DUEL_HITS.items()) if not v or now - v[-1] > 3600]:
            _DUEL_HITS.pop(k, None)
    return True


def _duel_board(room):
    """참가자 순위 — 수익률 내림차순(같으면 자산·참가 순). 단체전은 팀 내 순위도 붙인다."""
    rows = []
    for pid, p in (room.get("participants") or {}).items():
        if not isinstance(p, dict):
            continue
        eq = float(_num(p.get("equity"), DUEL_SEED) or 0.0)
        ret = float(_num(p.get("returnPct"), (eq / DUEL_SEED - 1.0) * 100.0) or 0.0)
        rows.append({
            "id": str(p.get("id") or pid),
            "name": str(p.get("name") or ""),
            "host": bool(room.get("creator")) and str(p.get("id") or pid) == str(room.get("creator")),
            "ready": bool(p.get("ready")),
            "team": (p.get("team") if p.get("team") in ("A", "B") else None),
            "equity": round(eq, 2),
            "returnPct": round(ret, 2),
            "cash": round(float(_num(p.get("cash"), 0.0) or 0.0), 2),
            "posCount": int(_num(p.get("posCount"), 0) or 0),
            "tradesCount": int(_num(p.get("tradesCount"), 0) or 0),
            "busted": bool(p.get("busted")),
            "updatedAt": int(_num(p.get("updatedAt"), 0) or 0),
            "joinedAt": int(_num(p.get("joinedAt"), 0) or 0),
        })
    rows.sort(key=lambda r: (-r["returnPct"], -r["equity"], r["joinedAt"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
        r["trank"] = 0
    if room.get("mode") == "team":
        for team in ("A", "B"):
            n = 0
            for r in rows:
                if r["team"] == team:
                    n += 1
                    r["trank"] = n
    return rows


def _duel_teams(room, board):
    """단체전 집계 — 팀 평균 수익률·팀 총자산. 개인전이면 None."""
    if room.get("mode") != "team":
        return None
    out = {}
    for key, name, default in (("A", room.get("teamA"), "레드팀"), ("B", room.get("teamB"), "블루팀")):
        mem = [r for r in board if r["team"] == key]
        total = sum(r["equity"] for r in mem)
        avg = (sum(r["returnPct"] for r in mem) / len(mem)) if mem else 0.0
        out[key] = {"key": key, "name": str(name or default), "count": len(mem),
                    "avg": round(avg, 2), "total": round(total, 2)}
    a, b = out["A"], out["B"]
    if abs(a["avg"] - b["avg"]) < 0.005:
        out["lead"] = "A" if a["total"] > b["total"] else ("B" if b["total"] > a["total"] else None)
    else:
        out["lead"] = "A" if a["avg"] > b["avg"] else "B"
    return out


DUEL_CURVE_MAX = 60          # 순위 그래프에 올리는 점 개수(가로 화면 폭이 좁아 이 정도면 충분하다)


def _duel_curves(room, board, keep_ids):
    """상위 참가자들의 수익률 곡선 — [시각, 수익률%] 로 줄여서 내보낸다(그래프용)."""
    out = {}
    parts = room.get("participants") or {}
    for pid in keep_ids:
        p = parts.get(pid)
        if not isinstance(p, dict):
            continue
        pts = []
        for row in (p.get("history") or []):
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            ts = int(_num(row[0], 0) or 0)
            eq = float(_num(row[1], DUEL_SEED) or DUEL_SEED)
            pts.append([ts, round((eq / DUEL_SEED - 1.0) * 100.0, 2)])
        if len(pts) > DUEL_CURVE_MAX:
            step = (len(pts) + DUEL_CURVE_MAX - 1) // DUEL_CURVE_MAX
            pts = pts[::step] + [pts[-1]]
        out[pid] = pts
    return out


def _duel_view(room, now=None, pid=""):
    """밖으로 내보내는 방 상태 — 순위표·팀 집계·우승자까지."""
    now_ms = int((now or time.time()) * 1000)
    status = _duel_status(room, now_ms)
    board = _duel_board(room)
    teams = _duel_teams(room, board)
    end_at = int(_num(room.get("endAt"), 0) or 0)
    ended = status == "ended"
    waiting = status == "waiting"
    creator = str(room.get("creator") or "")
    others = [r for r in board if r["id"] != creator]
    ready_n = sum(1 for r in others if r["ready"])
    view = {
        "id": str(room.get("id") or ""),
        "title": str(room.get("title") or ""),
        "mode": "team" if room.get("mode") == "team" else "solo",
        "teamA": str(room.get("teamA") or "레드팀"),
        "teamB": str(room.get("teamB") or "블루팀"),
        "durationMin": int(_num(room.get("durationMin"), DUEL_MIN_MIN) or DUEL_MIN_MIN),
        "createdAt": int(_num(room.get("createdAt"), 0) or 0),
        "startAt": int(_num(room.get("startAt"), 0) or 0),
        "endAt": end_at,
        "now": now_ms,
        "status": status,                 # waiting(대기실) · running(진행 중) · ended(종료)
        "waiting": waiting,
        "ended": ended,
        "creator": creator,
        "endedBy": str(room.get("endedBy") or ""),
        "stake": str(room.get("stake") or ""),
        "count": len(board),
        "limit": DUEL_MAX_PARTICIPANTS,
        "readyCount": ready_n,            # 방장을 뺀 참가자 중 READY 인원
        "playerCount": len(others),       # 방장을 뺀 참가자 수
        # 방장이 지금 [게임 시작]을 누를 수 있는지 — 친구가 최소 1명 있고 모두 READY 일 때만
        "canStart": bool(waiting and len(board) >= 2 and others and all(r["ready"] for r in others)),
        "invite": "https://aichartping.com/?duel=" + str(room.get("id") or ""),
        "board": board,
        "teams": teams,
        "winner": None,
        "curves": {},
    }
    keep = [r["id"] for r in board[:3]]
    pid = str(pid or "")
    if pid and pid not in keep and pid in (room.get("participants") or {}):
        keep.append(pid)
    # 방을 만든 사람에게는 처음부터 "방장"이라고 알려 준다 — 화면이 🏁 방 종료를 띄울 수 있게.
    view["isHost"] = bool(pid) and pid == str(room.get("creator") or "")
    view["curves"] = _duel_curves(room, board, keep)
    if ended:
        if view["mode"] == "team":
            lead = teams.get("lead") if teams else None
            if lead:
                t = teams[lead]
                view["winner"] = {"kind": "team", "team": lead, "name": t["name"],
                                  "avg": t["avg"], "total": t["total"]}
            else:
                view["winner"] = {"kind": "team", "team": None, "name": "",
                                  "avg": teams["A"]["avg"] if teams else 0, "total": 0}
        elif board:
            top = board[0]
            view["winner"] = {"kind": "solo", "id": top["id"], "name": top["name"],
                              "returnPct": top["returnPct"], "equity": top["equity"]}
    return view


def _duel_join(room, body, now_ms):
    """참가자 등록 — 같은 pid 면 같은 사람(닉네임만 갱신)."""
    pid = str(body.get("pid") or "").strip()[:24]
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,24}", pid or ""):
        pid = secrets.token_hex(8)
    parts = room.setdefault("participants", {})
    p = parts.get(pid)
    if p is None:
        if len(parts) >= DUEL_MAX_PARTICIPANTS:
            raise _DuelFull()
        name = _duel_name(body.get("name"), "참가자" + pid[:3].upper())
        p = {"id": pid, "name": name,
             "team": _duel_team(body.get("team")) if room.get("mode") == "team" else None,
             "equity": DUEL_SEED, "returnPct": 0.0, "cash": DUEL_SEED,
             "posCount": 0, "tradesCount": 0, "busted": False,
             "ready": False, "readyAt": 0,
             "joinedAt": now_ms, "updatedAt": 0, "final": False,
             "history": [[now_ms, DUEL_SEED]]}
        parts[pid] = p
    else:
        name = _duel_name(body.get("name"), "")
        if name:
            p["name"] = name
        if room.get("mode") == "team" and str(body.get("team") or "").strip():
            p["team"] = _duel_team(body.get("team"))
    return pid, p


def _duel_sync_participant(p, body, now_ms, ended):
    """수익률·자산을 받아 적는다. 끝난 방은 마지막 정산 1회만 반영하고 그 뒤로는 고정."""
    if ended and p.get("final"):
        return False
    if p.get("stopped") and not ended:
        return False                        # 이미 내 매매를 끝낸 참가자
    eq_raw = body.get("equity")
    eq = _num(eq_raw)
    if eq is None:
        r = _num(body.get("returnPct"))
        if r is not None:
            eq = DUEL_SEED * (1.0 + r / 100.0)
        else:
            eq = _num(p.get("equity"), DUEL_SEED)
    eq = max(0.0, min(1e9, float(eq if eq is not None else DUEL_SEED)))
    p["equity"] = round(eq, 2)
    # 수익률은 서버가 자산에서 다시 계산한다(클라이언트 숫자를 그대로 믿지 않는다).
    p["returnPct"] = round((eq / DUEL_SEED - 1.0) * 100.0, 2)
    cash = _num(body.get("cash"))
    if cash is not None:
        p["cash"] = round(max(0.0, min(1e9, float(cash))), 2)
    for key, cap in (("posCount", 50), ("tradesCount", 100000)):
        v = _num(body.get(key))
        if v is not None:
            p[key] = int(max(0, min(cap, int(v))))
    p["busted"] = bool(body.get("busted")) if "busted" in body else bool(p.get("busted"))
    p["updatedAt"] = now_ms
    hist = p.get("history")
    if not isinstance(hist, list):
        hist = []
    if eq_raw is not None or not hist:
        last = hist[-1] if hist and isinstance(hist[-1], (list, tuple)) else None
        if not last or now_ms - int(_num(last[0], 0) or 0) >= 10000 or abs(float(_num(last[1], 0) or 0) - p["equity"]) > 0.004:
            hist.append([now_ms, p["equity"]])
    p["history"] = hist[-DUEL_HIST_MAX:]
    if body.get("stop"):
        p["stopped"] = True
    if ended:
        p["final"] = True
    return True


def _duel_room_or_error(room_id):
    rid = str(room_id or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{4,12}", rid or ""):
        return None, _fail("bad_room", rid, 400)
    store = _duel_read()
    room = (store.get("rooms") or {}).get(rid)
    if not isinstance(room, dict) and not _DUEL_BK.get("restored"):
        _duel_ensure_restored()                  # 재배포로 /tmp 가 비었을 수 있다
        store = _duel_read()
        room = (store.get("rooms") or {}).get(rid)
    if not isinstance(room, dict):
        return None, _fail("no_room", rid, 404)
    return room, None


def _duel_no_store(resp, status=None):
    resp.headers["Cache-Control"] = "no-store"
    return resp if status is None else (resp, status)


# ── Gist 영구 백업(chartping-duels.json 한 파일) ──────────────────────
def _duel_backup_on():
    return _backup_mode() == "gist"


def _duel_fetch_remote(timeout=8):
    """Gist 에서 대결 방 파일만 읽는다(알림 파일은 건드리지 않는다)."""
    if not _duel_backup_on():
        return None, "off"
    try:
        res = requests.get(_backup_remote_url(), headers=_backup_headers(), timeout=timeout)
        if res.status_code == 404:
            return None, "not_found"
        if res.status_code in (401, 403):
            return None, "auth"
        res.raise_for_status()
        files = (res.json() or {}).get("files") or {}
        row = files.get(DUEL_GIST_FILE) or {}
        body = row.get("content")
        if body is None and row.get("raw_url"):
            body = requests.get(row["raw_url"], timeout=timeout).text
        if not body:
            return None, "empty"
        try:
            return _duel_norm(json.loads(body)), "ok"
        except Exception:  # noqa: BLE001
            return None, "bad_json"
    except Exception as exc:  # noqa: BLE001
        _DUEL_BK["err"] = str(exc)[:120]
        return None, "net"


def _duel_state_path():
    return os.path.join(DATA_DIR, "duel_backup_status.json")


def _duel_state_write():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = _duel_state_path() + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump({"okAt": int(_DUEL_BK.get("okAt") or 0), "err": _DUEL_BK.get("err") or "",
                       "pushed": int(_DUEL_BK.get("pushed") or 0),
                       "skipped": int(_DUEL_BK.get("skipped") or 0),
                       "restoredAt": int(_DUEL_BK.get("restoredAt") or 0),
                       "saved": int(_DUEL_BK.get("saved") or 0),
                       "kicked": int(_DUEL_BK.get("kicked") or 0),
                       "busySkip": int(_DUEL_BK.get("busySkip") or 0),
                       "backoffSkip": int(_DUEL_BK.get("backoffSkip") or 0),
                       "threadErr": _DUEL_BK.get("threadErr") or "",
                       "running": bool(_DUEL_BK.get("running")),
                       "at": int(time.time())}, fp)
        os.replace(tmp, _duel_state_path())
    except Exception:  # noqa: BLE001
        pass


def _duel_state_read():
    try:
        with open(_duel_state_path(), "r", encoding="utf-8") as fp:
            d = json.load(fp)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _duel_snapshot():
    """Gist 로 올릴 최신 저장소의 JSON 글 — 저장소 잠금(DUEL_LOCK)과 별개인 백업 락(DUEL_SNAP_LOCK)만 잡는다."""
    with DUEL_SNAP_LOCK:
        store = _duel_read()
        return json.dumps(store, ensure_ascii=False, separators=(",", ":"))


def _duel_push(timeout=10):
    """Gist 에 대결 방 파일 한 벌을 올린다 — PATCH 본문에 이 파일만 넣는다(다른 파일 보존).

    워커가 둘이라 같은 Gist 를 동시에 고치면 GitHub 이 409(Conflict)를 준다 — 그것도
    서버가 잠깐 거절한 것이라 0.35초 뒤 한 번은 다시 보낸다. 방을 만들거나 끝낸 저장이
    여기서 빠지면 Gist 에 그 방이 없어 재배포 뒤에 사라지기 때문이다.
    403(레이트리밋)이면 헤더가 가리키는 시각까지 백오프를 걸고 이번 올리기는 포기한다.
    """
    if not _duel_backup_on():
        return False
    if _gist_backoff_remaining() > 0:
        return False
    body = _duel_snapshot()
    last_err = ""
    for attempt in range(2):
        if attempt:
            time.sleep(0.35)
        try:
            res = requests.patch(_backup_remote_url(), headers=_backup_headers(), timeout=timeout,
                                 json={"files": {DUEL_GIST_FILE: {"content": body}}})
        except Exception as exc:  # noqa: BLE001
            _DUEL_BK["err"] = str(exc)[:120]
            _duel_state_write()
            return False
        if res.status_code < 400:
            _DUEL_BK.update({"okAt": int(time.time()), "err": "", "http": 0})
            _DUEL_BK["pushed"] = int(_DUEL_BK.get("pushed") or 0) + 1
            _duel_state_write()
            return True
        last_err = "http %s" % res.status_code
        _DUEL_BK["http"] = int(res.status_code)
        if res.status_code in (403, 429):
            _gist_backoff_note(res)        # 레이트리밋 — Retry-After/X-RateLimit-Reset 또는 기본 60초까지 쉰다
            break
        if res.status_code not in (409, 500, 502, 503, 504):
            break
    _DUEL_BK["err"] = last_err
    _duel_state_write()
    return False


def _duel_kick(force=False, wait=None):
    """저장이 일어나면 Gist 에도 한 벌 올린다.

    보통은 **부른 요청 안에서**(timeout 5초) 끝낸다 — 백그라운드로만 미뤄 두면
    Render 에서 그 스레드가 멈춘 채 남아 백업이 영영 안 되는 일이 있었다(2026-12-18).
    wait 를 주면(방 만들기 — 2026-12-21) 그 시간만 기다렸다 돌아가고, 남은 올리기는
    짧게 사는 스레드 하나가 이어서 끝낸다. 응답이 Gist 왕복(1~3초)에 묶이지 않으면서도
    실패하면 `_DUEL_BK['err']` 로그가 남고 다음 저장 때 다시 올라간다.

    force=True 는 20초 간격을 건너뛰고 지금 올린다 — 방을 만들거나 끝낸 순간의 저장은
    그 직후 재배포로 날아가면 안 되는데, 직전 올리기에 밀려 빠지면 Gist 에 새 방·종료가
    없어 되살리기에서 사라졌다(2026-12-18). 다른 올리기가 도는 중이면 잠깐 기다렸다 올린다.
    """
    _DUEL_BK["kicked"] = int(_DUEL_BK.get("kicked") or 0) + 1
    if not _duel_backup_on():
        return False
    if _gist_backoff_remaining() > 0:
        # GitHub 403 레이트리밋 백오프 — 때가 되면 30초 감시 루프와 다음 저장이 다시 올린다.
        _DUEL_BK["backoffSkip"] = int(_DUEL_BK.get("backoffSkip") or 0) + 1
        return False
    quick = wait is not None
    wait_s = max(0.0, float(wait or 0.0))
    deadline = time.time() + ((min(DUEL_FORCE_WAIT, wait_s) if quick else DUEL_FORCE_WAIT) if force else 0.0)
    while True:
        now = time.time()
        with _DUEL_FLUSH_LOCK:
            if not _DUEL_BK.get("pushing"):
                if not force and now - float(_DUEL_BK.get("lastAt") or 0) < DUEL_PUSH_GAP:
                    return False
                _DUEL_BK["pushing"] = True
                _DUEL_BK["lastAt"] = now
                break
            if not force or now >= deadline:
                if force and quick:
                    # 도는 올리기는 이 저장 전의 내용을 올리는 중 — 끝난 직후 새 내용을 한 번 더 올린다.
                    _DUEL_BK["again"] = True
                _DUEL_BK["busySkip"] = int(_DUEL_BK.get("busySkip") or 0) + 1
                return False
        time.sleep(0.05)

    res = {"ok": False}

    def run():
        try:
            seq = int(_DUEL_BK.get("seqSaved") or 0)
            res["ok"] = _duel_push(timeout=5)
            if res["ok"]:
                _DUEL_BK["seqPushed"] = max(int(_DUEL_BK.get("seqPushed") or 0), seq)
        except Exception as exc:  # noqa: BLE001
            _DUEL_BK["err"] = str(exc)[:120]
        finally:
            if _DUEL_BK.get("again"):
                _DUEL_BK["again"] = False
                try:
                    seq2 = int(_DUEL_BK.get("seqSaved") or 0)
                    ok2 = _duel_push(timeout=5)
                    res["ok"] = ok2 or res["ok"]
                    if ok2:
                        _DUEL_BK["seqPushed"] = max(int(_DUEL_BK.get("seqPushed") or 0), seq2)
                except Exception as exc:  # noqa: BLE001
                    _DUEL_BK["err"] = str(exc)[:120]
            _DUEL_BK["pushing"] = False
            _duel_state_write()

    if not quick:
        run()
        return bool(res["ok"])
    th = threading.Thread(target=run, name="duel-push", daemon=True)
    th.start()
    th.join(wait_s)
    return bool(res["ok"])


def _duel_heartbeat():
    """감시 루프가 30초마다 — 못 올린 대결 저장이 있고 403 백오프가 끝났으면 여기서 다시 올린다."""
    if not _duel_backup_on():
        return False
    if int(_DUEL_BK.get("seqSaved") or 0) <= int(_DUEL_BK.get("seqPushed") or 0):
        return False
    if _DUEL_BK.get("pushing"):
        return False
    if _gist_backoff_remaining() > 0:
        return False
    if (time.time() - float(_DUEL_BK.get("lastAt") or 0)) < DUEL_PUSH_GAP:
        return False
    return bool(_duel_kick(force=True))


def _duel_restore(force=False):
    """서버가 뜬 뒤 처음 대결 요청이 오면 원격 사본을 되살린다(로컬이 비었을 때만)."""
    if _DUEL_BK.get("restored") and not force:
        return False
    _DUEL_BK["restored"] = True
    if not _duel_backup_on():
        return False
    local = _duel_read()
    if (local.get("rooms") or {}) and not force:
        return False
    remote, why = _duel_fetch_remote()
    if not isinstance(remote, dict):
        _DUEL_BK["err"] = why if why != "not_found" else ""
        return False
    if not (remote.get("rooms") or {}):
        return False
    local.clear()
    local.update(remote)
    _duel_write(local)
    _DUEL_BK["restoredAt"] = int(time.time())
    return True


def _duel_ensure_restored():
    """이 프로세스에서 처음 대결 요청이 오면 원격 사본을 한 번 되살린다(동기, ~1초).

    비동기로 미뤄 두면 재배포 직후 첫 요청이 되살리기 전에 방을 찾아 404 가 났다
    (2026-12-18). 한 번만 하는 일이라 그 자리에서 끝내는 편이 정확하다.
    """
    if _DUEL_BK.get("restored"):
        return False
    try:
        return _duel_restore()
    except Exception as exc:  # noqa: BLE001
        _DUEL_BK["err"] = str(exc)[:120]
        _DUEL_BK["restored"] = True
        return False


# ── API ──────────────────────────────────────────────────────────────
@app.post("/api/duel/create")
def duel_create():
    """방 만들기 — 만든 사람은 바로 참가자로 들어간다(닉네임을 보내면)."""
    _duel_ensure_restored()
    if not _duel_rate_ok("c:" + _ai_rate_key(), limit=20, window=3600):
        return _duel_no_store(*_fail("slow_down", None, 429))
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _fail("bad_body", None, 400)
    mode = "team" if str(body.get("mode") or "").strip().lower() == "team" else "solo"
    raw_dur = body.get("durationMin")
    try:
        dur = int(round(float(raw_dur)))
    except (TypeError, ValueError):
        return _fail("bad_duration", raw_dur, 400)
    if dur < DUEL_MIN_MIN or dur > DUEL_MAX_MIN:
        return _fail("bad_duration", dur, 400)
    title = _duel_name(body.get("title"), "") or ""
    title = title[:DUEL_TITLE_MAX]
    team_a = _duel_name(body.get("teamA"), "레드팀")[:DUEL_TEAM_MAX]
    team_b = _duel_name(body.get("teamB"), "블루팀")[:DUEL_TEAM_MAX]
    stake = _duel_stake(body.get("stake"))
    now_ms = int(time.time() * 1000)
    # 같은 버튼을 두 번 눌렀거나(응답이 느려 다시 보낸 경우 포함) 클라이언트가 같은 요청 id(cid)를
    # 다시 보내면 **새 방을 또 만들지 않고 그 방을 돌려준다** — 방 여러 개가 생기지 않게(2026-12-21 핫픽스).
    cid = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("cid") or ""))[:40]
    pid_in = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("pid") or ""))[:24]
    state = {"reused": False}

    def fn(store):
        rooms = store.setdefault("rooms", {})
        if cid and pid_in:
            for row0 in rooms.values():
                if (isinstance(row0, dict) and str(row0.get("cid") or "") == cid
                        and str(row0.get("creator") or "") == pid_in
                        and (now_ms - int(_num(row0.get("createdAt"), 0) or 0)) < 10 * 60 * 1000
                        and _duel_status(row0, now_ms) in ("waiting", "running")):
                    state["reused"] = True
                    return row0, pid_in
        live = [r for r in rooms.values() if isinstance(r, dict)
                and _duel_status(r, now_ms) in ("waiting", "running")]
        if len(live) >= DUEL_MAX_ROOMS:
            raise _DuelFull()
        rid = _duel_code(rooms)
        # 새 방은 대기실(waiting) — 방장이 [게임 시작]을 누르는 순간 startAt·endAt 이 정해진다.
        room = {
            "id": rid,
            "title": title or "차트핑 대결방",
            "mode": mode,
            "teamA": team_a or "레드팀",
            "teamB": team_b or "블루팀",
            "stake": stake,
            "durationMin": dur,
            "status": "waiting",
            "createdAt": now_ms,
            "startAt": 0,
            "endAt": 0,
            "participants": {},
        }
        pid = ""
        if str(body.get("name") or "").strip():
            pid, _p = _duel_join(room, body, now_ms)
        room["creator"] = pid_in or pid
        room["cid"] = cid
        rooms[rid] = room
        return room, pid

    try:
        # 방 만들기는 Gist 올리기를 짧게만 기다리고 응답한다 — 나머지는 짧은 스레드가 잇는다(2026-12-21).
        room, pid = _duel_update(fn, force=True, quick=True)
    except _DuelFull:
        return _duel_no_store(*_fail("room_limit", None, 429))
    view = _duel_view(room, pid=pid)
    payload = {"ok": True, "room": view, "pid": pid, "isHost": view["isHost"],
               "reused": bool(state.get("reused"))}
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/duel/<room_id>")
def duel_get(room_id):
    """방 상태 — 순위표·팀 집계(초대 링크로 들어온 사람도 여기서 먼저 본다)."""
    _duel_ensure_restored()
    room, err = _duel_room_or_error(room_id)
    if room is None:
        return err
    resp = jsonify({"ok": True, "room": _duel_view(room, pid=(request.args.get("pid") or ""))})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/duel/<room_id>/sync")
def duel_sync(room_id):
    """입장 + 수익률 동기화 — 방 상태(순위표)를 갱신해 돌려준다."""
    _duel_ensure_restored()
    room, err = _duel_room_or_error(room_id)
    if room is None:
        return err
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _fail("bad_body", None, 400)
    pid_in = str(body.get("pid") or "").strip()
    if not _duel_rate_ok("s:" + _ai_rate_key() + ":" + pid_in[:24], limit=40, window=60):
        return _duel_no_store(*_fail("slow_down", None, 429))
    now_ms = int(time.time() * 1000)
    rid = str(room.get("id") or "").upper()
    ended = _duel_status(room, now_ms) == "ended"
    final = bool(body.get("final"))
    state = {"changed": False}

    def fn(store):
        cur = (store.get("rooms") or {}).get(rid)
        if not isinstance(cur, dict):
            return None
        try:
            pid, p = _duel_join(cur, body, now_ms)
        except _DuelFull:
            state["full"] = True
            return cur
        state["pid"] = pid
        grace_ms = DUEL_FINAL_GRACE * 1000
        allowed = (not ended) or (final and now_ms - int(_num(cur.get("endAt"), 0) or 0) <= grace_ms)
        if allowed:
            state["changed"] = _duel_sync_participant(p, body, now_ms, ended)
        elif final and ended and not p.get("final"):
            # 종료 뒤 허용 시간이 지났어도 아직 정산 전이면 한 번은 남겨 둔다.
            state["changed"] = _duel_sync_participant(p, body, now_ms, True)
        cur["participants"][pid] = p
        return cur

    room2 = _duel_update(fn)
    if room2 is None:
        return _fail("no_room", rid, 404)
    if state.get("full"):
        return _duel_no_store(*_fail("room_full", DUEL_MAX_PARTICIPANTS, 409))
    view = _duel_view(room2, pid=pid_in)
    payload = {"ok": True, "room": view, "pid": state.get("pid") or pid_in,
               "changed": bool(state.get("changed")), "ended": view["ended"]}
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/duel/<room_id>/ready")
def duel_ready(room_id):
    """대기실 READY — 친구(비방장)가 준비됐다고 표시한다(ready 를 보내면 그 값, 없으면 토글)."""
    _duel_ensure_restored()
    room, err = _duel_room_or_error(room_id)
    if room is None:
        return err
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _fail("bad_body", None, 400)
    pid = str(body.get("pid") or "").strip()[:24]
    if not pid:
        return _fail("bad_pid", None, 400)
    if not _duel_rate_ok("r:" + _ai_rate_key() + ":" + pid, limit=60, window=60):
        return _duel_no_store(*_fail("slow_down", None, 429))
    rid = str(room.get("id") or "").upper()
    now_ms = int(time.time() * 1000)
    state = {"error": None}

    def fn(store):
        cur = (store.get("rooms") or {}).get(rid)
        if not isinstance(cur, dict):
            state["error"] = _fail("no_room", rid, 404)
            return None
        stt = _duel_status(cur, now_ms)
        if stt != "waiting":
            state["error"] = _fail("not_waiting", stt, 409)
            return None
        p = (cur.get("participants") or {}).get(pid)
        if not isinstance(p, dict):
            state["error"] = _fail("not_member", pid, 404)
            return None
        if str(cur.get("creator") or "") == pid:
            state["error"] = _fail("host_not_ready", pid, 400)   # 방장은 READY 대신 게임 시작
            return None
        want = body.get("ready")
        p["ready"] = (not bool(p.get("ready"))) if want is None else bool(want)
        p["readyAt"] = now_ms if p["ready"] else 0
        return cur

    room2 = _duel_update(fn)
    if state["error"] is not None:
        return _duel_no_store(state["error"][0], state["error"][1])
    resp = jsonify(ok=True, room=_duel_view(room2, pid=pid), pid=pid)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/duel/<room_id>/start")
def duel_start(room_id):
    """방장이 [게임 시작] — 방장만, 참가자 2명 이상, 비방장 모두 READY 일 때만 시작한다."""
    _duel_ensure_restored()
    room, err = _duel_room_or_error(room_id)
    if room is None:
        return err
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _fail("bad_body", None, 400)
    pid = str(body.get("pid") or "").strip()[:24]
    if not _duel_rate_ok("st:" + _ai_rate_key(), limit=30, window=60):
        return _duel_no_store(*_fail("slow_down", None, 429))
    rid = str(room.get("id") or "").upper()
    now_ms = int(time.time() * 1000)
    state = {"error": None}

    def fn(store):
        cur = (store.get("rooms") or {}).get(rid)
        if not isinstance(cur, dict):
            state["error"] = _fail("no_room", rid, 404)
            return None
        stt = _duel_status(cur, now_ms)
        if stt != "waiting":
            state["error"] = _fail("not_waiting", stt, 409)
            return None
        creator = str(cur.get("creator") or "")
        if not creator or creator != pid:
            state["error"] = _fail("not_host", pid, 403)
            return None
        parts = cur.get("participants") or {}
        others = [p for k, p in parts.items() if isinstance(p, dict) and k != creator]
        if len(parts) < 2 or not others:
            state["error"] = _fail("need_players", len(parts), 409)
            return None
        not_ready = [k for k, p in parts.items()
                     if k != creator and isinstance(p, dict) and not p.get("ready")]
        if not_ready:
            state["error"] = _fail("not_ready", "%d/%d" % (len(others) - len(not_ready), len(others)), 409)
            return None
        dur = int(_num(cur.get("durationMin"), DUEL_MIN_MIN) or DUEL_MIN_MIN)
        cur["status"] = "running"
        cur["startAt"] = now_ms
        cur["endAt"] = now_ms + dur * 60000
        cur["startedAt"] = now_ms
        cur["startedBy"] = creator
        return cur

    room2 = _duel_update(fn, force=True)
    if state["error"] is not None:
        return _duel_no_store(state["error"][0], state["error"][1])
    if room2 is None:
        return _fail("no_room", rid, 404)
    resp = jsonify(ok=True, room=_duel_view(room2, pid=pid))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/duel/<room_id>/end")
def duel_end(room_id):
    """방 전체 조기 종료 — 방장이 누르면 그 자리에서 끝난다(최종 순위·우승 확정)."""
    _duel_ensure_restored()
    room, err = _duel_room_or_error(room_id)
    if room is None:
        return err
    body = request.get_json(silent=True) or {}
    pid = str(body.get("pid") or "").strip()
    rid = str(room.get("id") or "").upper()
    now_ms = int(time.time() * 1000)
    if _duel_status(room, now_ms) == "ended":
        return _duel_no_store(*_fail("already_ended", rid, 409))
    if not room.get("creator") or str(room.get("creator")) != pid:
        return _duel_no_store(*_fail("not_host", pid, 403))

    def fn(store):
        cur = (store.get("rooms") or {}).get(rid)
        if not isinstance(cur, dict):
            return None
        if _duel_status(cur, now_ms) == "ended":
            return None
        cur["status"] = "ended"
        cur["endAt"] = now_ms
        cur["endedBy"] = "host"
        cur["endedAt"] = now_ms
        return cur

    room2 = _duel_update(fn, force=True)
    if room2 is None:
        return _fail("no_room", rid, 404)
    resp = jsonify(ok=True, room=_duel_view(room2, pid=pid))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/duel/backup/push")
def duel_backup_push():
    """점검용 — 지금 방 목록을 Gist 에 한 번 올려 보고 결과를 그대로 알려 준다(토큰·Gist ID 는 숨긴다)."""
    if not _duel_rate_ok("bk:" + _ai_rate_key(), limit=6, window=60):
        return _duel_no_store(*_fail("slow_down", None, 429))
    t0 = time.time()
    err = ""
    try:
        ok = _duel_push(timeout=8)
    except Exception as exc:  # noqa: BLE001
        ok = False
        err = str(exc)[:160]
    resp = jsonify(ok=bool(ok), err=err or _DUEL_BK.get("err") or "",
                   http=_DUEL_BK.get("http") or None,
                   ms=int((time.time() - t0) * 1000),
                   enabled=bool(_duel_backup_on()),
                   backoffSec=int(_gist_backoff_remaining() + 0.999) or 0,
                   rooms=len((_duel_read().get("rooms") or {})))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/duel")
def duel_status():
    """점검용 — 방 개수와 백업 상태(코드·닉네임 같은 내용은 내보내지 않는다)."""
    _duel_ensure_restored()
    store = _duel_read()
    rooms = store.get("rooms") or {}
    now_ms = int(time.time() * 1000)
    live = [r for r in rooms.values() if isinstance(r, dict)
            and _duel_status(r, now_ms) in ("waiting", "running")]
    saved = _duel_state_read()
    return jsonify(ok=True, rooms=len(rooms), live=len(live), limit=DUEL_MAX_ROOMS,
                   people=sum(len((r.get("participants") or {})) for r in live),
                   backup={"enabled": bool(_duel_backup_on()),
                           "lastOkAt": max(int(_DUEL_BK.get("okAt") or 0), int(saved.get("okAt") or 0)) or None,
                           "pushed": int(_DUEL_BK.get("pushed") or 0) + int(saved.get("pushed") or 0),
                           "restoredAt": max(int(_DUEL_BK.get("restoredAt") or 0), int(saved.get("restoredAt") or 0)) or None,
                           "http": int(_DUEL_BK.get("http") or 0) or None,
                           "saved": int(saved.get("saved") or 0) + int(_DUEL_BK.get("saved") or 0),
                           "kicked": int(saved.get("kicked") or 0) + int(_DUEL_BK.get("kicked") or 0),
                           "busySkip": int(saved.get("busySkip") or 0),
                           "backoffSkip": int(saved.get("backoffSkip") or 0) + int(_DUEL_BK.get("backoffSkip") or 0),
                           "backoffSec": int(_gist_backoff_remaining() + 0.999) or 0,
                           "running": bool(saved.get("running")) or bool(_DUEL_BK.get("running")),
                           "threadErr": saved.get("threadErr") or _DUEL_BK.get("threadErr") or "",
                           "error": _DUEL_BK.get("err") or saved.get("err") or ""})


# ══════════════════════════════════════════════════════════════════════
# 📨 전 게임 종료 → 텔레그램 AI 매매 복기 피드백 (2026-12-21)
#
#   네 모드(ai·surv·duel·mil)가 끝나면 결과 화면의 버튼(또는 자동 발송)으로
#   그 판의 기록과 AI 코치 복기 1~3줄을 텔레그램으로 보낸다.
#   · 텔레그램 연동은 알림과 같은 클라이언트(clientId ↔ chatId, Gist 영구 저장)를
#     그대로 재사용한다 — 새 가입·DB 없음.
#   · AI 코치는 외부 AI 호출 없이 규칙·통계 기반으로 항상 즉시 같은 답을 만든다.
#   · 메시지에는 닉네임·실명을 넣지 않고(친구 대결 우승자 이름만), 모의투자 고지
#     한 줄과 재방문 링크 버튼(https://aichartping.com/?lang=…&r=tg-feedback)을 붙인다.
# ══════════════════════════════════════════════════════════════════════
TGFB_MODES = ("ai", "surv", "duel", "mil")
TGFB_MAX_TRADES = 40
TGFB_SEEN_TTL = 1800                     # 같은 eventKey 는 30분 안에 한 번만 보낸다
TGFB_RATE_LIMIT = 12                     # 클라이언트당 10분에 12번까지
TGFB_RATE_WINDOW = 600
TGFB_HITS = {}
TGFB_SEEN = {}
TGFB_LINK_URL = "https://aichartping.com/?lang=%s&r=tg-feedback"
TGFB_MIL_STEPS = (10, 100, 1000, 10000, 100000, 1000000)


def _tgf_rate_ok(client_id):
    now = time.time()
    key = str(client_id or "")[:64]
    hits = [h for h in (TGFB_HITS.get(key) or []) if now - h < TGFB_RATE_WINDOW]
    if len(hits) >= TGFB_RATE_LIMIT:
        TGFB_HITS[key] = hits
        return False
    hits.append(now)
    TGFB_HITS[key] = hits
    if len(TGFB_HITS) > 2000:
        for k in [k for k, v in list(TGFB_HITS.items()) if not v or now - v[-1] > TGFB_RATE_WINDOW * 2]:
            TGFB_HITS.pop(k, None)
    return True


def _tgf_seen_get(key):
    if not key:
        return False
    now = time.time()
    if len(TGFB_SEEN) > 4000:
        for k in [k for k, ts in list(TGFB_SEEN.items()) if now - ts > TGFB_SEEN_TTL]:
            TGFB_SEEN.pop(k, None)
    ts = TGFB_SEEN.get(key)
    return bool(ts and (now - ts) <= TGFB_SEEN_TTL)


def _tgf_seen_put(key):
    if key:
        TGFB_SEEN[key] = time.time()


def _tgf_t(lang, ko, en, ja, tw, es):
    """5개 언어 문구 — lang 코드에 맞는 것 하나를 돌려준다(없으면 한국어)."""
    return {"ko": ko, "en": en, "ja": ja, "tw": tw, "es": es}.get(lang, ko)


def _tgf_pct(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "0.00%"
    if v != v or v in (float("inf"), float("-inf")):
        v = 0.0
    return ("+%.2f%%" % v) if v >= 0 else ("%.2f%%" % v)


def _tgf_money(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = 0.0
    if v != v or v in (float("inf"), float("-inf")):
        v = 0.0
    return "${:,.2f}".format(v)


def _tgf_ratio(pct):
    """승률·비중 표기 — 정수면 소수 없이(60%), 아니면 소수 한 자리(66.7%)."""
    r = round(float(pct or 0.0), 1)
    return ("%d%%" % round(r)) if abs(r - round(r)) < 1e-9 else ("%.1f%%" % r)


def _tgf_num(v, lo=None, hi=None, default=0.0):
    n = _num(v)
    if n is None:
        return default
    try:
        n = float(n)
    except (TypeError, ValueError):
        return default
    if n != n or n in (float("inf"), float("-inf")):
        return default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def _tgf_parse(body):
    """요청 정리 — 모드·언어·결과 숫자·체결 목록(최대 40건)만 깨끗하게 받는다."""
    if not isinstance(body, dict):
        return None
    client_id = _client_clean(body.get("clientId"))
    mode = str(body.get("mode") or "").strip().lower()
    if mode not in TGFB_MODES:
        return None
    lang = _lang_of(body.get("lang"))
    event_key = re.sub(r"[^A-Za-z0-9:_-]", "", str(body.get("eventKey") or ""))[:64]
    raw_res = body.get("result") if isinstance(body.get("result"), dict) else {}
    win = str(raw_res.get("win") or "").strip().lower()
    res = {
        "returnPct": _tgf_num(raw_res.get("returnPct"), -100.0, 1e9),
        "equity": _tgf_num(raw_res.get("equity"), 0.0, 1e12),
        "aiPct": (_tgf_num(raw_res.get("aiPct"), -100.0, 1e9) if raw_res.get("aiPct") is not None else None),
        "win": win if win in ("me", "ai", "draw") else "",
        "rank": int(_tgf_num(raw_res.get("rank"), 0, 9999)),
        "of": int(_tgf_num(raw_res.get("of"), 0, 9999)),
        "goal": bool(raw_res.get("goal")),
        "peak": _tgf_num(raw_res.get("peak"), 0.0, 1e12),
        "ms": int(_tgf_num(raw_res.get("ms"), 0, 12)),
        "round": int(_tgf_num(raw_res.get("round"), 1, 999)),
        "winner": _duel_name(raw_res.get("winner"), "")[:DUEL_NAME_MAX],
        "title": _duel_name(raw_res.get("title"), "")[:DUEL_TITLE_MAX],
    }
    trades = []
    raw_trades = body.get("trades")
    if isinstance(raw_trades, list):
        for row in raw_trades[-TGFB_MAX_TRADES:]:
            if not isinstance(row, dict):
                continue
            why = re.sub(r"[^a-z]", "", str(row.get("why") or "").lower())[:12]
            trades.append({
                "side": "short" if str(row.get("side") or "").strip().lower() == "short" else "long",
                "lev": _tgf_num(row.get("lev"), 1.0, 100.0, 1.0),
                "usd": _tgf_num(row.get("usd"), -1e9, 1e9),
                "pct": _tgf_num(row.get("pct"), -100.0, 1e7),
                "why": why,
                "part": _tgf_num(row.get("part"), 1.0, 100.0, 100.0),
                "t": _tgf_num(row.get("t"), 0.0, 4e12),
                "at": _tgf_num(row.get("at"), 0.0, 4e12),
                "margin": _tgf_num(row.get("margin"), 0.0, 1e9),
                "seed": _tgf_num(row.get("seed"), 0.0, 1e12),
            })
    return {"clientId": client_id, "mode": mode, "lang": lang, "eventKey": event_key,
            "res": res, "trades": trades}


def _tgf_record(trades):
    """체결 목록 → 복기 통계(승률·손익비·최고 한 방·최대 레버리지·연속 재진입·평균 비중)."""
    rows = trades or []
    n = len(rows)
    wins = [r for r in rows if r["usd"] > 0]
    losses = [r for r in rows if r["usd"] < 0]
    ws = sum(r["usd"] for r in wins)
    ls = -sum(r["usd"] for r in losses)
    best = max(rows, key=lambda r: r["pct"]) if rows else None
    max_lev = max([r["lev"] for r in rows], default=0)
    liq = sum(1 for r in rows if r["why"].startswith("liq"))
    sl = sum(1 for r in rows if r["why"] in ("sl", "stop"))
    tp = sum(1 for r in rows if r["why"] == "tp")
    # 손실로 끝난 직후 1분 안에 다시 진입한 횟수 — 진입 시각 순으로 이어 본다.
    ordered = sorted(rows, key=lambda r: (r["t"], r["at"]))
    fast = 0
    for i in range(1, len(ordered)):
        prev, cur = ordered[i - 1], ordered[i]
        if prev["usd"] < 0 and cur["t"] and prev["at"] and 0 <= cur["t"] - prev["at"] <= 60000:
            fast += 1
    ratios = [r["margin"] / r["seed"] * 100.0 for r in rows if r["seed"] > 0 and r["margin"] > 0]
    return {
        "n": n, "wins": len(wins), "losses": len(losses), "be": n - len(wins) - len(losses),
        "winRate": (len(wins) / n * 100.0) if n else 0.0,
        "total": ws - ls, "avgWin": (ws / len(wins)) if wins else 0.0,
        "avgLoss": (ls / len(losses)) if losses else 0.0,
        "profitFactor": (ws / ls) if ls > 0 else None,
        "best": best, "maxLev": int(round(max_lev)), "liq": liq, "sl": sl, "tp": tp,
        "fastReentry": fast, "avgSize": (sum(ratios) / len(ratios)) if ratios else 0.0,
    }


def _tgf_side(lang, side):
    if side == "short":
        return _tgf_t(lang, "숏", "short", "ショート", "空單", "corto")
    return _tgf_t(lang, "롱", "long", "ロング", "多單", "largo")


def _tgf_mil_step(ms):
    """도달 마일스톤 표기 — $10 · $100 · $1K · $10K · $100K · $1M."""
    ms = int(ms or 0)
    if ms <= 0:
        return "$1"
    v = TGFB_MIL_STEPS[min(ms, len(TGFB_MIL_STEPS)) - 1]
    if v >= 1000000:
        return "$1M"
    if v >= 1000:
        return "$%dK" % (v // 1000)
    return "$%d" % v


def _tgf_coach(lang, st):
    """규칙·통계 기반 AI 코치 복기 — 1~3줄(외부 AI 호출 없음 · 같은 입력이면 같은 답)."""
    def L(ko, en, ja, tw, es):
        return _tgf_t(lang, ko, en, ja, tw, es)

    out = []
    n = st["n"]
    wr_tx = _tgf_ratio(st["winRate"])
    lev = st["maxLev"]
    mv = round(95.0 / max(1, lev), 1)
    if n == 0:
        out.append(L(
            "매매 없이 끝났어요 — 다음 판에는 작은 비중으로 한 번 진입해 보세요.",
            "No trades this time — on the next run, try one entry with a small size.",
            "取引なしで終了しました — 次の対局では小さめの比率で一度入ってみましょう。",
            "這次沒有交易 — 下一局試著用小倉位進場一次看看。",
            "Sin operaciones esta vez — en la próxima prueba, entra una vez con tamaño pequeño."))
    # ① 청산 · 고배율
    if st["liq"] > 0 and lev >= 25:
        out.append(L(
            "%d× 고배율에서 청산 %d회 — 약 %s%%만 역행해도 청산되는 좁은 여유였어요. SL 예약을 먼저 걸거나 비중을 줄여 보세요." % (lev, st["liq"], mv),
            "Liquidated %d time(s) at %d× — a %s%% move against you was enough. Set a stop-loss (SL) first or use a smaller size." % (st["liq"], lev, mv),
            "%d×の高レバレッジで強制決済%d回 — 約%s%%の逆行で決済される狭い余裕でした。先にSL予約を置くか比率を下げましょう。" % (lev, st["liq"], mv),
            "在 %d× 高槓桿被強平 %d 次 — 反向約 %s%% 就會爆倉，餘裕很窄。先設好 SL 預約或降低倉位。" % (lev, st["liq"], mv),
            "Liquidado %d vez(ces) a %d× — un movimiento de %s%% en contra ya bastaba. Pon un stop-loss (SL) antes o baja el tamaño." % (st["liq"], lev, mv)))
    elif st["liq"] > 0:
        out.append(L(
            "청산 %d회 — 진입과 동시에 손절 예약(SL)을 걸어 두면 전액 손실을 피할 수 있어요." % st["liq"],
            "Liquidated %d time(s) — a saved stop-loss (SL) placed at entry avoids the full loss." % st["liq"],
            "強制決済%d回 — 参入と同時にSL予約を置けば全額損失を避けられます。" % st["liq"],
            "被強平 %d 次 — 進場同時設好止損預約（SL）就能避免全額虧損。" % st["liq"],
            "Liquidado %d vez(ces) — un stop-loss (SL) puesto al entrar evita la pérdida total." % st["liq"]))
    elif lev >= 25 and st["total"] < 0:
        out.append(L(
            "최대 %d× 고배율 — 약 %s%% 역행이면 청산되는 좁은 여유였어요. 다음 판은 레버리지를 낮추거나 SL을 먼저 걸어 보세요." % (lev, mv),
            "Max %d× is high leverage — a %s%% move against you would liquidate. Next run, lower the leverage or set an SL first." % (lev, mv),
            "最大%d×の高レバレッジ — 約%s%%逆行で強制決済される狭い余裕でした。次の対局はレバレッジを下げるかSLを先に置きましょう。" % (lev, mv),
            "最高 %d× 高槓桿 — 反向約 %s%% 就會爆倉，餘裕很窄。下一局降低槓桿或先設 SL。" % (lev, mv),
            "Máximo %d× es apalancamiento alto — un %s%% en contra liquidaría. Baja el apalancamiento o pon un SL primero." % (lev, mv)))
    # ② 승률 · 손익비
    if n >= 3:
        if st["winRate"] >= 60 and st["total"] > 0:
            out.append(L(
                "승률 %s로 안정적이었어요 — 이긴 판의 수익을 지키는 게 다음 숙제예요." % wr_tx,
                "A steady %s win rate — the next step is protecting the profit from your winners." % wr_tx,
                "勝率%sで安定していました — 勝ちの利益を守るのが次の課題です。" % wr_tx,
                "勝率 %s 很穩定 — 下一步是守住獲利。" % wr_tx,
                "Una tasa de acierto estable del %s — el siguiente paso es proteger la ganancia de las buenas." % wr_tx))
        elif st["winRate"] < 40:
            out.append(L(
                "승률 %s — 진입 기준을 하나로 좁히면 결과가 달라져요." % wr_tx,
                "%s win rate — narrowing your entry rule to one clear setup will change the results." % wr_tx,
                "勝率%s — 参入基準を一つに絞ると結果が変わります。" % wr_tx,
                "勝率 %s — 把進場條件收斂成一條，結果就會不同。" % wr_tx,
                "Acierto del %s — si reduces tu regla de entrada a una sola clara, los resultados cambian." % wr_tx))
        elif st["losses"] > 0 and st["wins"] > 0 and st["profitFactor"] is not None and st["profitFactor"] < 1:
            out.append(L(
                "평균 수익 %s보다 평균 손실 %s이 커요 — 이기는 판은 이익을 더 크게 가져가는 연습이 필요해요." % (_tgf_money(st["avgWin"]), _tgf_money(st["avgLoss"])),
                "Average loss %s is bigger than average win %s — practise taking larger profit on the trades you win." % (_tgf_money(st["avgLoss"]), _tgf_money(st["avgWin"])),
                "平均利益 %sより平均損失 %sの方が大きいです — 勝つ取引はもっと大きく利確する練習が必要です。" % (_tgf_money(st["avgWin"]), _tgf_money(st["avgLoss"])),
                "平均虧損 %s 大於平均獲利 %s — 練習在賺的時候多拿一點。" % (_tgf_money(st["avgLoss"]), _tgf_money(st["avgWin"])),
                "La pérdida media %s supera la ganancia media %s — practica sacar más beneficio en las que ganas." % (_tgf_money(st["avgLoss"]), _tgf_money(st["avgWin"]))))
    # ③ 최고 한 방 · 연속 재진입 · 비중
    best = st["best"]
    if best and best["pct"] >= 20:
        out.append(L(
            "최고 한 방은 %s (%d× %s) — 그 타이밍이 왜 통했는지 차트에서 한 번 복기해 보세요." % (_tgf_pct(best["pct"]), int(round(best["lev"])), _tgf_side(lang, best["side"])),
            "Your best trade was %s (%d× %s) — review on the chart why that timing worked." % (_tgf_pct(best["pct"]), int(round(best["lev"])), _tgf_side(lang, best["side"])),
            "最高の一発は %s（%d× %s）— そのタイミングがなぜ効いたかチャートで振り返ってみましょう。" % (_tgf_pct(best["pct"]), int(round(best["lev"])), _tgf_side(lang, best["side"])),
            "最佳一筆是 %s（%d× %s）— 到圖表上複盤那時機為什麼有效。" % (_tgf_pct(best["pct"]), int(round(best["lev"])), _tgf_side(lang, best["side"])),
            "Tu mejor operación fue %s (%d× %s) — revisa en el gráfico por qué funcionó ese timing." % (_tgf_pct(best["pct"]), int(round(best["lev"])), _tgf_side(lang, best["side"]))))
    if st["fastReentry"] >= 2:
        out.append(L(
            "손실 직후 1분 안에 다시 들어간 게 %d번 — 한 박자 쉬어가는 규칙을 정해 보세요." % st["fastReentry"],
            "You re-entered within a minute after a loss %d time(s) — set a rule to pause one beat." % st["fastReentry"],
            "損失直後1分以内に再参入したのが%d回 — 一拍置くルールを決めてみましょう。" % st["fastReentry"],
            "虧損後 1 分鐘內又進場有 %d 次 — 訂一個先停一拍再進的規則。" % st["fastReentry"],
            "Volviste a entrar en menos de un minuto tras una pérdida %d vez(ces) — define una pausa de un momento." % st["fastReentry"]))
    if n >= 2 and st["avgSize"] > 50:
        out.append(L(
            "한 판에 시드의 평균 %d%%를 걸었어요 — 비중을 나눠 1회 손실을 줄여 보세요." % round(st["avgSize"]),
            "You staked an average %d%% of your equity per trade — split your size to cut the damage of one loss." % round(st["avgSize"]),
            "1回あたり平均でシードの%d%%を投入しました — 比率を分けて1回の損失を減らしましょう。" % round(st["avgSize"]),
            "每筆平均投入本金的 %d%% — 分批進場可減少單次虧損。" % round(st["avgSize"]),
            "Arriesgaste de media un %d%% del capital por operación — divide el tamaño para reducir una pérdida." % round(st["avgSize"])))
    # ④ 다음 판 개선 팁 1줄 — 항상 마지막에, 전체 3줄 이하
    if lev >= 25:
        tip = L(
            "다음 판 팁: 레버리지를 10× 이하로 낮추고 SL 예약을 진입과 함께 걸어 보세요.",
            "Next-run tip: keep leverage at 10× or below and set a saved SL as you enter.",
            "次の対局のヒント：レバレッジは10×以下にして、参入と同時にSL予約を置きましょう。",
            "下一局建議：槓桿降到 10× 以下，進場同時設好 SL 預約。",
            "Consejo para la próxima: usa 10× o menos y pon un SL programado al entrar.")
    elif n >= 3 and st["winRate"] < 40:
        tip = L(
            "다음 판 팁: 진입 전 추세 방향을 한 번 확인하고 같은 실수를 줄여 보세요.",
            "Next-run tip: check the trend direction once before entering and cut the same mistake.",
            "次の対局のヒント：参入前にトレンド方向を一度確認し、同じミスを減らしましょう。",
            "下一局建議：進場前先確認一次趨勢方向，減少同樣的失誤。",
            "Consejo para la próxima: confirma una vez la dirección de la tendencia antes de entrar.")
    else:
        tip = L(
            "다음 판 팁: 진입과 동시에 손절 예약(SL)을 걸고, 한 판 비중은 시드의 20~30%로 나눠 보세요.",
            "Next-run tip: set a saved stop-loss (SL) at entry and keep each position to 20–30% of your equity.",
            "次の対局のヒント：参入と同時に損切り予約(SL)を置き、1回の比率はシードの20〜30%に分けましょう。",
            "下一局建議：進場同時設好止損預約（SL），單筆倉位分成本金的 20~30%。",
            "Consejo para la próxima: pon un stop-loss (SL) programado al entrar y usa un 20–30% del capital por posición.")
    out = out[:2]
    out.append(tip)
    return out[:3]


def _tgf_message(mode, lang, res, st, coach):
    """텔레그램 메시지 본문 — 게임 모드·결과·기록·AI 코치·모의투자 고지(5개 언어)."""
    def L(ko, en, ja, tw, es):
        return _tgf_t(lang, ko, en, ja, tw, es)

    mode_name = {
        "ai": L("AI와 대결", "Battle vs AI", "AIと対決", "與 AI 對決", "Duelo vs IA"),
        "surv": L("10분 100배 서바이벌", "10-min 100× Survival", "10分100倍サバイバル", "10分鐘100倍生存戰", "Supervivencia 10 min a 100×"),
        "duel": L("친구·단체 대결", "Friend & Group Duel", "友達・団体対決", "好友・團體對決", "Duelo con amigos"),
        "mil": L("$1 → $1,000,000 챌린지", "$1 → $1,000,000 Challenge", "$1 → $1,000,000 チャレンジ", "$1 → $1,000,000 挑戰", "Reto $1 → $1,000,000"),
    }[mode]
    lines = [L("📊 차트핑 AI 매매 복기 — ", "📊 ChartPing AI trade review — ", "📊 ChartPing AI 取引レビュー — ", "📊 ChartPing AI 交易複盤 — ",
               "📊 Revisión IA de ChartPing — ") + mode_name]
    pct_tx = _tgf_pct(res["returnPct"])
    eq_tx = _tgf_money(res["equity"])
    if mode == "ai":
        ai_tx = "—" if res["aiPct"] is None else _tgf_pct(res["aiPct"])
        w = res["win"]
        verdict = (L("승리", "win", "勝ち", "勝利", "victoria") if w == "me"
                   else (L("패배", "loss", "負け", "落敗", "derrota") if w == "ai"
                         else L("무승부", "draw", "引き分け", "平手", "empate")))
        lines.append(L("나 %s (%s) vs AI %s → %s" % (pct_tx, eq_tx, ai_tx, verdict),
                       "Me %s (%s) vs AI %s → %s" % (pct_tx, eq_tx, ai_tx, verdict),
                       "私 %s (%s) vs AI %s → %s" % (pct_tx, eq_tx, ai_tx, verdict),
                       "我 %s (%s) vs AI %s → %s" % (pct_tx, eq_tx, ai_tx, verdict),
                       "Yo %s (%s) vs IA %s → %s" % (pct_tx, eq_tx, ai_tx, verdict)))
    elif mode == "surv":
        lines.append(L("최종 수익률 %s (%s)" % (pct_tx, eq_tx),
                       "Final return %s (%s)" % (pct_tx, eq_tx),
                       "最終リターン %s (%s)" % (pct_tx, eq_tx),
                       "最終報酬率 %s (%s)" % (pct_tx, eq_tx),
                       "Rentabilidad final %s (%s)" % (pct_tx, eq_tx)))
    elif mode == "duel":
        rank, of = res["rank"], res["of"]
        rk_tx = ("%d / %d" % (rank, of)) if rank else (("— / %d" % of) if of else "—")
        base = L("내 순위 %s · 수익률 %s (%s)" % (rk_tx, pct_tx, eq_tx),
                 "My rank %s · return %s (%s)" % (rk_tx, pct_tx, eq_tx),
                 "私の順位 %s · リターン %s (%s)" % (rk_tx, pct_tx, eq_tx),
                 "我的排名 %s · 報酬率 %s (%s)" % (rk_tx, pct_tx, eq_tx),
                 "Mi puesto %s · rentabilidad %s (%s)" % (rk_tx, pct_tx, eq_tx))
        win_tx = (" · " + L("우승 ", "winner ", "優勝 ", "優勝 ", "ganador ") + res["winner"]) if res["winner"] else ""
        lines.append(base + win_tx)
    else:
        if res["goal"]:
            lines.append(L("🏆 $1,000,000 달성! · $1.00 → %s (%s)" % (eq_tx, pct_tx),
                           "🏆 $1,000,000 reached! · $1.00 → %s (%s)" % (eq_tx, pct_tx),
                           "🏆 $1,000,000 達成！ · $1.00 → %s (%s)" % (eq_tx, pct_tx),
                           "🏆 達成 $1,000,000！ · $1.00 → %s (%s)" % (eq_tx, pct_tx),
                           "🏆 ¡$1,000,000 alcanzados! · $1.00 → %s (%s)" % (eq_tx, pct_tx)))
        else:
            peak_tx = _tgf_money(res["peak"])
            step_tx = _tgf_mil_step(res["ms"])
            lines.append(L("💀 파산 · 최고 자산 %s · 도달 %s" % (peak_tx, step_tx),
                           "💀 Wiped out · peak %s · reached %s" % (peak_tx, step_tx),
                           "💀 破産 · 最高資産 %s · 到達 %s" % (peak_tx, step_tx),
                           "💀 破產 · 最高資產 %s · 到達 %s" % (peak_tx, step_tx),
                           "💀 Sin capital · máximo %s · alcanzado %s" % (peak_tx, step_tx)))
    # 기록 줄
    if st["n"]:
        best_tx = "—"
        if st["best"]:
            best_tx = "%s (%d× %s)" % (_tgf_pct(st["best"]["pct"]), int(round(st["best"]["lev"])),
                                       _tgf_side(lang, st["best"]["side"]))
        wr_tx = _tgf_ratio(st["winRate"])
        avg_w = _tgf_money(st["avgWin"]) if st["wins"] else "—"
        avg_l = ("-" + _tgf_money(st["avgLoss"])) if st["losses"] else "—"
        lines.append(L("기록: 매매 %d회 · 승률 %s · 평균 수익 %s / 평균 손실 %s · 최고 한 방 %s · 최대 레버리지 %d×" % (st["n"], wr_tx, avg_w, avg_l, best_tx, st["maxLev"]),
                       "Record: %d trades · win rate %s · avg win %s / avg loss %s · best trade %s · max leverage %d×" % (st["n"], wr_tx, avg_w, avg_l, best_tx, st["maxLev"]),
                       "記録: 取引%d回 · 勝率%s · 平均利益 %s / 平均損失 %s · 最高の一発 %s · 最大レバレッジ %d×" % (st["n"], wr_tx, avg_w, avg_l, best_tx, st["maxLev"]),
                       "紀錄：交易 %d 次 · 勝率 %s · 平均獲利 %s / 平均虧損 %s · 最佳一筆 %s · 最大槓桿 %d×" % (st["n"], wr_tx, avg_w, avg_l, best_tx, st["maxLev"]),
                       "Registro: %d operaciones · acierto %s · ganancia media %s / pérdida media %s · mejor operación %s · máx. apalancamiento %d×" % (st["n"], wr_tx, avg_w, avg_l, best_tx, st["maxLev"])))
    else:
        lines.append(L("기록: 매매 0회", "Record: 0 trades", "記録: 取引0回", "紀錄：交易 0 次", "Registro: 0 operaciones"))
    lines.append(L("🤖 AI 코치 복기", "🤖 AI coach review", "🤖 AIコーチの振り返り", "🤖 AI 教練複盤", "🤖 Revisión del coach IA"))
    lines.extend(coach)
    lines.append(L("⚠️ 모의투자 게임 기록 · 실제 투자 권유 아님",
                   "⚠️ Simulated game record · not investment advice",
                   "⚠️ 模擬投資ゲームの記録 · 投資勧誘ではありません",
                   "⚠️ 模擬投資遊戲紀錄 · 非投資建議",
                   "⚠️ Registro de juego simulado · no es asesoramiento de inversión"))
    return "\n".join(lines)


def _tgf_markup(lang):
    """재방문 유도 인라인 버튼 — 차트에서 내 타점 복기하기."""
    label = _tgf_t(lang,
                   "📊 차트에서 내 타점 복기하기",
                   "📊 Review my entries on the chart",
                   "📊 チャートで自分のエントリーを振り返る",
                   "📊 在圖表上複盤我的進場點",
                   "📊 Revisar mis entradas en el gráfico")
    return {"inline_keyboard": [[{"text": label, "url": TGFB_LINK_URL % lang}]]}


@app.post("/api/battle/telegram-feedback")
def battle_telegram_feedback():
    """게임 종료 → 텔레그램 기록·AI 복기 피드백.

    본문: clientId · mode(ai/surv/duel/mil) · lang · eventKey · result{...} · trades[...]
    응답: linked(연결 여부) · sent · duplicate · feedback(코치 1~3줄) · chatTail.
    텔레그램 미연결이면 linked:false — 화면이 1탭 연결(link-code)을 띄운 뒤 다시 보낸다.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _fail("bad_body", None, 400)
    parsed = _tgf_parse(body)
    if not parsed or not parsed["clientId"]:
        return _fail("bad_request", None, 400)
    client_id = parsed["clientId"]
    if not _tgf_rate_ok(client_id):
        resp = jsonify(ok=False, error="slow_down")
        resp.status_code = 429
        resp.headers["Cache-Control"] = "no-store"
        return resp
    store = _alerts_read()
    bound = ((store.get("clients") or {}).get(client_id) or {}).get("chatId")
    if not bound:
        resp = jsonify(ok=True, linked=False, sent=False, needLink=True)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    if not TELEGRAM_BOT_TOKEN:
        resp = jsonify(ok=False, linked=True, sent=False, error="bot_not_ready")
        resp.status_code = 503
        resp.headers["Cache-Control"] = "no-store"
        return resp
    mode, lang, res = parsed["mode"], parsed["lang"], parsed["res"]
    dedupe_key = (client_id + ":" + parsed["eventKey"]) if parsed["eventKey"] else ""
    if _tgf_seen_get(dedupe_key):
        resp = jsonify(ok=True, linked=True, sent=True, duplicate=True, eventKey=parsed["eventKey"],
                       chatTail=str(bound)[-4:], feedback=[])
        resp.headers["Cache-Control"] = "no-store"
        return resp
    st = _tgf_record(parsed["trades"])
    coach = _tgf_coach(lang, st)
    text = _tgf_message(mode, lang, res, st, coach)
    try:
        _tg_send_markup(bound, text, _tgf_markup(lang))
    except RuntimeError as exc:
        resp = jsonify(ok=False, linked=True, sent=False, error="telegram_failed", detail=str(exc)[:120])
        resp.status_code = 400
        resp.headers["Cache-Control"] = "no-store"
        return resp
    _tgf_seen_put(dedupe_key)
    resp = jsonify(ok=True, linked=True, sent=True, duplicate=False, eventKey=parsed["eventKey"],
                   chatTail=str(bound)[-4:], feedback=coach)
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ══════════════════════════════════════════════════════════════════════
# 🏆 일일 TOP 10 명예의 전당 (KST 날짜 기준)
#
#   10분 100배 서바이벌·3일 AI 대결을 마치면 그 판의 수익률을 여기에 남긴다.
#   KST 날짜로 하루를 나누고 그날의 상위 10명을 돌려준다. 서버가 받는 것은
#   닉네임·모드·수익률·자산·매매 횟수뿐이다(계정·IP 는 저장하지 않는다).
#   방·알림 백업과 같은 비공개 Gist 에 `chartping-leaderboard.json` 한 파일로 올려
#   두고, 재배포로 DATA_DIR(/tmp)이 비면 서버가 뜬 뒤 첫 요청에서 되살린다.
#   ⚠️ PATCH 본문에 이 파일만 싣는다 — 알림·대결 파일은 그대로 남는다.
LB_PATH = os.path.join(DATA_DIR, "leaderboard.json")
LB_LOCK_PATH = os.path.join(DATA_DIR, "leaderboard.lock")
LB_LOCK = threading.Lock()
LB_GIST_FILE = "chartping-leaderboard.json"
LB_DAYS = 30                 # 최근 30일치만 남긴다
LB_TOP = 10                  # 명예의 전당에 보이는 인원
LB_KEEP_ROWS = 50            # 하루에 보관하는 최대 행(상위 50개만 — 파일이 커지지 않게)
LB_NAME_MAX = 16
LB_ANON_NAME = "Anonymous Trader"      # 실명·연락처가 보드에 오르면 공개 API 에서는 이 이름으로 바꿔 내보낸다
LB_PCT_MIN = -100.0
LB_PCT_MAX = 100000.0
LB_PCT_MAX_MIL = 100000000.0     # 💰 $1 → $1,000,000 은 +99,999,900% 까지(상한 1억%)
LB_BK = {"restored": False, "okAt": 0, "err": "", "pushed": 0, "saved": 0,
         "lastAt": 0.0, "pushing": False}


def _lb_day(ts=None):
    """KST 날짜 키 — 한국 시간 자정에 하루가 바뀐다."""
    return datetime.fromtimestamp(float(ts or time.time()), KST).strftime("%Y-%m-%d")


def _lb_blank():
    return {"days": {}, "savedAt": 0}


def _lb_private_keys():
    """공개 보드에 절대 내보내지 않는 이름 조각 — 법적 고지(운영자 표기)의 실명을 뽑아 쓴다.

    실명 값을 코드에 새로 적지 않고 LEGAL_OPERATOR_KO/EN 에서 이미 쓰는 표기만 빌려 온다.
    """
    toks = set()
    for raw in (LEGAL_OPERATOR_KO, LEGAL_OPERATOR_EN):
        s = re.sub(r"\([^)]*\)", " ", str(raw or ""))
        for tok in re.split(r"\s+", s):
            k = re.sub(r"[^0-9a-z\uac00-\ud7a3]", "", tok.lower())
            if len(k) >= 2:
                toks.add(k)
    # 'First Last' 처럼 두 낱말 이름은 붙여 쓴 모양도 막는다(3자 이하 영문 성은 제외).
    keep = {k for k in toks if len(k) >= 4 or re.search(r"[\uac00-\ud7a3]", k)}
    for a in list(keep):
        for b in list(keep):
            if a != b:
                toks.add(a + b)
    return {k for k in toks if k in keep or len(k) >= 4}


def _lb_is_private_name(s):
    k = re.sub(r"[^0-9a-z\uac00-\ud7a3]", "", str(s or "").lower())
    if not k:
        return False
    return any(p and p in k for p in _lb_private_keys())


def _lb_safe_name(raw):
    """명예의 전당에 저장·공개할 이름 — 실명·연락처가 보이면 익명으로 바꾼다(2026-12-29)."""
    s = _duel_name(raw, "")[:LB_NAME_MAX]
    if not s:
        return ""
    if _lb_is_private_name(s):
        return LB_ANON_NAME
    flat = re.sub(r"[\s._-]", "", s)
    if "@" in s or re.search(r"\d{6,}", flat):       # 이메일·전화번호·주민번호 조각
        return LB_ANON_NAME
    return s


def _lb_norm(d):
    """어떤 모양의 dict 든 저장소 모양으로 맞춘다(파일·원격 백업 공통)."""
    base = _lb_blank()
    if not isinstance(d, dict):
        return base
    days = d.get("days")
    if not isinstance(days, dict):
        days = {}
    out = {}
    for day, row in days.items():
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day or "")):
            continue
        if isinstance(row, list):                       # 예전 모양(행만 있는 날)도 받아 준다
            row = {"rows": row, "n": len(row)}
        if not isinstance(row, dict):
            continue
        rows = [r for r in (row.get("rows") or []) if isinstance(r, dict) and _num(r.get("pct")) is not None]
        for r in rows:                                  # 예전에 저장된 실명도 읽을 때 바로 익명으로
            r["name"] = _lb_safe_name(r.get("name"))
        out[day] = {"rows": rows[:LB_KEEP_ROWS], "n": int(_num(row.get("n"), len(rows)) or len(rows))}
    base["days"] = out
    base["savedAt"] = int(_num(d.get("savedAt"), 0) or 0)
    return base


def _lb_read():
    try:
        with open(LB_PATH, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        if isinstance(d, dict):
            return _lb_norm(d)
    except Exception:  # noqa: BLE001
        pass
    return _lb_blank()


def _lb_gc(store, now=None):
    """오래된 날과 넘치게 쌓인 행을 버린다."""
    days = store.get("days") or {}
    keep = sorted(days.keys())[-LB_DAYS:]
    for day in [d for d in days if d not in keep]:
        days.pop(day, None)
    for day, row in days.items():
        if not isinstance(row, dict):
            days[day] = {"rows": [], "n": 0}
            continue
        rows = sorted([r for r in (row.get("rows") or []) if isinstance(r, dict)],
                      key=lambda r: (-float(_num(r.get("pct"), 0) or 0), int(_num(r.get("at"), 0) or 0)))
        row["rows"] = rows[:LB_KEEP_ROWS]
        row["n"] = int(_num(row.get("n"), len(rows)) or len(rows))
    store["days"] = days
    return store


def _lb_write(store, push=True):
    """원자적으로 파일에 쓴다. 저장이 있으면 Gist 에도 한 벌 올린다(10초에 한 번)."""
    try:
        store["savedAt"] = int(time.time())
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, "leaderboard.%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(store, fp, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, LB_PATH)
    except Exception:  # noqa: BLE001
        pass
    LB_BK["saved"] = int(LB_BK.get("saved") or 0) + 1
    if push:
        _lb_push_soft()


def _lb_update(fn):
    """잠금 안에서 저장소를 읽어 fn(store) 를 부르고 저장한다.

    Gist 올리기는 잠금 밖에서 따로 한다(느린 네트워크가 다른 요청을 붙잡지 않게).
    """
    lockf = None
    with LB_LOCK:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            lockf = open(LB_LOCK_PATH, "a+")
            if fcntl:
                fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
            store = _lb_read()
            out = fn(store)
            _lb_gc(store)
            _lb_write(store, push=False)
            return out
        finally:
            try:
                if lockf is not None:
                    if fcntl:
                        fcntl.flock(lockf.fileno(), fcntl.LOCK_UN)
                    lockf.close()
            except Exception:  # noqa: BLE001
                pass


def _lb_sorted(day_row):
    rows = [r for r in ((day_row or {}).get("rows") or []) if isinstance(r, dict)]
    rows.sort(key=lambda r: (-float(_num(r.get("pct"), 0) or 0), int(_num(r.get("at"), 0) or 0)))
    return rows


def _lb_public(row, rank):
    """밖으로 내보내는 한 줄 — 닉네임·모드·수익률·자산·매매 횟수만. 실명은 익명으로 바꿔 내보낸다."""
    mode = row.get("mode")
    nm = _lb_safe_name(row.get("name"))
    return {"rank": rank,
            "name": nm,
            "anon": bool(nm == LB_ANON_NAME),
            "mode": "surv" if mode == "surv" else ("mil" if mode == "mil" else "ai"),
            "pct": round(float(_num(row.get("pct"), 0) or 0), 2),
            "eq": round(float(_num(row.get("eq"), 0) or 0), 2),
            "trades": int(_num(row.get("trades"), 0) or 0),
            "at": int(_num(row.get("at"), 0) or 0)}


def _lb_view(store, day, limit=LB_TOP):
    row = (store.get("days") or {}).get(day) or {}
    rows = _lb_sorted(row)
    return {"day": day, "count": int(_num(row.get("n"), len(rows)) or len(rows)),
            "top": [_lb_public(r, i + 1) for i, r in enumerate(rows[:limit])]}


# ── Gist 영구 백업(chartping-leaderboard.json 한 파일) ────────────────
def _lb_backup_on():
    return _backup_mode() == "gist"


def _lb_raw_needs_scrub(d):
    """원격 사본에 실명·연락처처럼 지워야 할 이름이 남아 있었나(되올렸을 때 바로 고쳐 쓸지 판단)."""
    days = d.get("days") if isinstance(d, dict) else None
    if not isinstance(days, dict):
        return False
    for row in days.values():
        rows = row.get("rows") if isinstance(row, dict) else (row if isinstance(row, list) else [])
        for r in (rows or []):
            if not isinstance(r, dict):
                continue
            raw = _duel_name(r.get("name"), "")[:LB_NAME_MAX]
            if _lb_safe_name(raw) != raw:
                return True
    return False


def _lb_fetch_remote(timeout=8):
    """(정리한 저장소, 이유, 이름을 고쳐 써야 하는지) — 원격 사본을 읽는다."""
    if not _lb_backup_on():
        return None, "off", False
    try:
        res = requests.get(_backup_remote_url(), headers=_backup_headers(), timeout=timeout)
        if res.status_code == 404:
            return None, "not_found", False
        if res.status_code in (401, 403):
            return None, "auth", False
        res.raise_for_status()
        files = (res.json() or {}).get("files") or {}
        row = files.get(LB_GIST_FILE) or {}
        body = row.get("content")
        if body is None and row.get("raw_url"):
            body = requests.get(row["raw_url"], timeout=timeout).text
        if not body:
            return None, "empty", False
        try:
            raw = json.loads(body)
            scrub = _lb_raw_needs_scrub(raw)         # _lb_norm 이 원본 행을 고치므로 먼저 본다
            return _lb_norm(raw), "ok", scrub
        except Exception:  # noqa: BLE001
            return None, "bad_json", False
    except Exception as exc:  # noqa: BLE001
        LB_BK["err"] = str(exc)[:120]
        return None, "net", False


def _lb_push(timeout=8):
    """Gist 에 명예의 전당 파일 한 벌을 올린다(PATCH 본문에 이 파일만 — 다른 파일 보존)."""
    if not _lb_backup_on():
        return False
    body = json.dumps(_lb_read(), ensure_ascii=False, separators=(",", ":"))
    last_err = ""
    for attempt in range(2):
        if attempt:
            time.sleep(0.35)
        try:
            res = requests.patch(_backup_remote_url(), headers=_backup_headers(), timeout=timeout,
                                 json={"files": {LB_GIST_FILE: {"content": body}}})
        except Exception as exc:  # noqa: BLE001
            LB_BK["err"] = str(exc)[:120]
            return False
        if res.status_code < 400:
            LB_BK.update({"okAt": int(time.time()), "err": ""})
            LB_BK["pushed"] = int(LB_BK.get("pushed") or 0) + 1
            return True
        last_err = "http %s" % res.status_code
        if res.status_code not in (409, 500, 502, 503, 504):
            break
    LB_BK["err"] = last_err
    return False


def _lb_push_soft(gap=10.0):
    """저장 직후 한 번만 올린다(짧게 기다린다). 올리기가 겹치면 건너뛰고 다음 저장이 올린다."""
    if not _lb_backup_on():
        return False
    now = time.time()
    if LB_BK.get("pushing") or now - float(LB_BK.get("lastAt") or 0) < gap:
        return False
    LB_BK["pushing"] = True
    LB_BK["lastAt"] = now
    try:
        return _lb_push(timeout=5)
    except Exception as exc:  # noqa: BLE001
        LB_BK["err"] = str(exc)[:120]
        return False
    finally:
        LB_BK["pushing"] = False


def _lb_restore(force=False):
    """서버가 뜬 뒤 첫 요청에서 원격 사본을 되살린다(로컬이 비었을 때만)."""
    if LB_BK.get("restored") and not force:
        return False
    LB_BK["restored"] = True
    if not _lb_backup_on():
        return False
    local = _lb_read()
    if (local.get("days") or {}) and not force:
        return False
    remote, why, scrub = _lb_fetch_remote()
    if not isinstance(remote, dict):
        LB_BK["err"] = why if why != "not_found" else ""
        return False
    if not (remote.get("days") or {}):
        return False
    local.clear()
    local.update(remote)
    _lb_write(local, push=False)
    if scrub:                              # 원격에 남아 있던 실명을 익명으로 고쳐 쓴다
        try:
            _lb_push_soft()
        except Exception:  # noqa: BLE001
            pass
    return True


def _lb_ensure_restored():
    if LB_BK.get("restored"):
        return False
    try:
        return _lb_restore()
    except Exception as exc:  # noqa: BLE001
        LB_BK["err"] = str(exc)[:120]
        LB_BK["restored"] = True
        return False


@app.get("/api/battle/leaderboard")
def battle_leaderboard():
    """오늘의 TOP 10 — ?day=YYYY-MM-DD 로 지난 날도 볼 수 있다."""
    _lb_ensure_restored()
    day = str(request.args.get("day") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
        day = _lb_day()
    store = _lb_read()
    view = _lb_view(store, day)
    view.update(ok=True, today=_lb_day(),
                limit=LB_TOP, keepDays=LB_DAYS,
                backup={"enabled": bool(_lb_backup_on()),
                        "lastOkAt": int(LB_BK.get("okAt") or 0) or None,
                        "error": LB_BK.get("err") or ""})
    resp = jsonify(view)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/battle/leaderboard")
def battle_leaderboard_add():
    """끝난 한 판을 오늘의 명예의 전당에 올린다 — 같은 판(id)은 한 번만 쌓인다."""
    _lb_ensure_restored()
    if not _duel_rate_ok("lb:" + _ai_rate_key(), limit=40, window=3600):
        return _duel_no_store(*_fail("slow_down", None, 429))
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _duel_no_store(*_fail("bad_body", None, 400))
    mode = str(body.get("mode") or "").strip().lower()
    if mode not in ("surv", "ai", "mil"):
        return _duel_no_store(*_fail("bad_mode", mode, 400))
    name = _lb_safe_name(body.get("name"))
    if not name:
        return _duel_no_store(*_fail("bad_name", None, 400))
    eq = _num(body.get("equity"))
    pct = _num(body.get("returnPct"))
    if pct is None and eq is None:
        return _duel_no_store(*_fail("bad_score", None, 400))
    if eq is None:
        seed = 1.0 if mode == "mil" else DUEL_SEED
        eq = seed * (1.0 + float(pct) / 100.0)
    if pct is None:
        seed = 1.0 if mode == "mil" else DUEL_SEED
        pct = (float(eq) / seed - 1.0) * 100.0
    pct = max(LB_PCT_MIN, min(LB_PCT_MAX_MIL if mode == "mil" else LB_PCT_MAX, round(float(pct), 2)))
    eq = max(0.0, min(1e9, round(float(eq), 2)))
    trades = int(max(0, min(100000, int(_num(body.get("trades"), 0) or 0))))
    rid = str(body.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", rid or ""):
        rid = secrets.token_hex(6)
    at = int(time.time() * 1000)
    day = _lb_day()
    out = {"rank": 0, "of": 0, "kept": True}

    def fn(store):
        days = store.setdefault("days", {})
        row = days.get(day)
        if not isinstance(row, dict):
            row = {"rows": [], "n": 0}
        rows = [r for r in (row.get("rows") or []) if isinstance(r, dict)]
        for i, r in enumerate(_lb_sorted({"rows": rows})):
            if str(r.get("id") or "") == rid:          # 같은 판을 다시 보내면 그대로 둔다
                out["of"] = int(_num(row.get("n"), len(rows)) or len(rows))
                out["rank"] = i + 1
                out["kept"] = True
                return store
        new = {"id": rid, "name": name, "mode": mode, "pct": pct, "eq": eq, "trades": trades, "at": at}
        rows.append(new)
        rows.sort(key=lambda r: (-float(_num(r.get("pct"), 0) or 0), int(_num(r.get("at"), 0) or 0)))
        rank = next((i + 1 for i, r in enumerate(rows) if str(r.get("id") or "") == rid), 0)
        row["n"] = int(_num(row.get("n"), 0) or 0) + 1
        row["rows"] = rows[:LB_KEEP_ROWS]
        days[day] = row
        store["days"] = days
        out["of"] = row["n"]
        out["rank"] = rank
        out["kept"] = 0 < rank <= LB_KEEP_ROWS
        return store

    store = _lb_update(fn)
    if store is None:
        return _duel_no_store(*_fail("no_store", None, 503))
    _lb_push_soft()                       # 잠금 밖에서 Gist 에도 한 벌(10초에 한 번)
    view = _lb_view(store, day)
    resp = jsonify(ok=True, rank=out["rank"], of=out["of"], day=day,
                   kept=bool(out["kept"]), top=view["top"], count=view["count"],
                   id=rid)
    resp.headers["Cache-Control"] = "no-store"
    return resp


if __name__ == "__main__":
    # 로컬 확인용. 배포에서는 Procfile 의 gunicorn 이 PORT 를 받아 띄운다.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8765")), debug=False)
