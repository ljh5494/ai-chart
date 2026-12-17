#!/usr/bin/env python3
"""한·미·일·대만 상장사 전 종목 목록을 공식/공개 소스에서 모아 data/stocks_catalog.json 을 만든다.

소스
  · 미국 : NASDAQ Trader Symbol Directory (nasdaqlisted.txt + otherlisted.txt) — 나스닥·NYSE·NYSE American·Arca·Cboe
  · 한국 : 네이버 증권 시세 목록(KOSPI·KOSDAQ) — KRX 상장법인목록이 이 서버 IP에서 403(Akamai)으로 막혀
           같은 상장 종목을 주는 공개 API로 대체. 6자리 코드만(코넥스는 Yahoo 심볼이 없어 제외).
  · 일본 : JPX(도쿄증권거래소) 상장종목 일람 data_j.xlsx — 프라임·스탠더드·그로스(내국주식)·외국주식
  · 대만 : TWSE OpenAPI 상장회사 기본자료 + TPEX OpenAPI 상장(上櫃)회사 기본자료
  · 홍콩 : 기존 대표 인기주 유지(전 종목 수집 대상 아님)

쓰는 법:  python3 tools/build_stock_catalog.py
결과:     data/stocks_catalog.json  (rows = [[심볼, 이름, kind], ...] · 인기주가 맨 앞)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "data", "stocks_catalog.json")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"


def get(url, timeout=90, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "application/json,text/plain,*/*",
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return res.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (i + 1))
    raise last


def get_json(url, **kw):
    return json.loads(get(url, **kw).decode("utf-8", "replace"))


# ── 미국 ────────────────────────────────────────────────────────────────
US_SKIP_WORDS = ("warrant", "right", " unit", "units", "preferred", "depositary share")


def tidy_name(raw):
    """'ATA Creativity Global - American Depositary Shares, each ...' → 'ATA Creativity Global'."""
    s = (raw or "").strip()
    for cut in (" - ", " – "):
        if cut in s:
            s = s.split(cut)[0]
    for tail in (" Common Stock", " Ordinary Shares", " Class A", " Class B", " Class C",
                 " Capital Stock", " American Depositary Shares", " ADS"):
        if s.endswith(tail):
            s = s[: -len(tail)]
    s = re.sub(r"\s+", " ", s).strip(" .,-")
    return s[:46].strip()


def us_rows():
    rows, seen = [], set()

    # 나스닥
    text = get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt").decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if "|" in ln]
    head = lines[0].split("|")
    for ln in lines[1:]:
        if ln.startswith("File Creation Time"):
            continue
        p = ln.split("|")
        if len(p) < len(head):
            continue
        rec = dict(zip(head, p))
        sym = (rec.get("Symbol") or "").strip().upper()
        name = rec.get("Security Name") or ""
        if not sym or "$" in sym or rec.get("Test Issue") == "Y" or rec.get("ETF") == "Y":
            continue
        if rec.get("NextShares") == "Y":
            continue
        if any(w in name.lower() for w in US_SKIP_WORDS):
            continue
        sym = sym.replace(".", "-")
        if not re.match(r"^[A-Z][A-Z0-9\-]{0,9}$", sym) or sym in seen:
            continue
        seen.add(sym)
        rows.append((sym, tidy_name(name) or sym, "us"))

    # NYSE · NYSE American · Arca · Cboe · IEX
    text = get("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt").decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if "|" in ln]
    head = lines[0].split("|")
    for ln in lines[1:]:
        if ln.startswith("File Creation Time"):
            continue
        p = ln.split("|")
        if len(p) < len(head):
            continue
        rec = dict(zip(head, p))
        sym = (rec.get("ACT Symbol") or "").strip().upper()
        name = rec.get("Security Name") or ""
        if not sym or "$" in sym or rec.get("Test Issue") == "Y" or rec.get("ETF") == "Y":
            continue
        if any(w in name.lower() for w in US_SKIP_WORDS):
            continue
        sym = sym.replace(".", "-")
        if not re.match(r"^[A-Z][A-Z0-9\-]{0,9}$", sym) or sym in seen:
            continue
        seen.add(sym)
        rows.append((sym, tidy_name(name) or sym, "us"))
    return rows


# ── 한국 ────────────────────────────────────────────────────────────────
def kr_rows():
    rows, seen = [], set()
    for market, suffix in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        page, total = 1, None
        while True:
            url = ("https://m.stock.naver.com/api/stocks/marketValue/%s?page=%d&pageSize=100" % (market, page))
            doc = get_json(url)
            items = doc.get("stocks") or []
            if total is None:
                total = int(doc.get("totalCount") or 0)
            if not items:
                break
            for it in items:
                if it.get("stockEndType") != "stock":
                    continue
                code = str(it.get("itemCode") or "").strip().upper()
                name = str(it.get("stockName") or "").strip()
                if not re.match(r"^[0-9]{5}[0-9A-Z]$", code) or code in seen:
                    continue
                seen.add(code)
                rows.append((code + suffix, name or code, "kr"))
            if page * 100 >= total:
                break
            page += 1
            time.sleep(0.15)
    return rows


# ── 일본 ────────────────────────────────────────────────────────────────
JP_KEEP = ("プライム（内国株式）", "スタンダード（内国株式）", "グロース（内国株式）", "外国株式")


def jp_rows():
    import openpyxl  # xlsx 읽기(개발용 의존성, 서버에서는 쓰지 않는다)

    data = get("https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xlsx")
    tmp = os.path.join(ROOT, "data", "_jpx.xlsx")
    with open(tmp, "wb") as f:
        f.write(data)
    wb = openpyxl.load_workbook(tmp, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows, seen = [], set()
    it = ws.iter_rows(values_only=True)
    next(it, None)  # 머리글
    for r in it:
        if not r or len(r) < 4:
            continue
        code, name, seg = r[1], r[2], str(r[3] or "")
        if code is None or not name:
            continue
        if seg not in JP_KEEP:
            continue
        code = str(code).strip()
        if not re.match(r"^[0-9]{4}$", code) or code in seen:
            continue
        seen.add(code)
        rows.append((code + ".T", re.sub(r"\s+", " ", str(name)).strip(), "jp"))
    wb.close()
    try:
        os.remove(tmp)
    except OSError:
        pass
    return rows


# ── 대만 ────────────────────────────────────────────────────────────────
def tw_rows():
    rows, seen = [], set()
    # 上市(TWSE)
    for it in get_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L"):
        code = str(it.get("公司代號") or "").strip()
        name = str(it.get("公司簡稱") or it.get("公司名稱") or "").strip()
        if not re.match(r"^[0-9]{4}$", code) or code in seen:
            continue
        seen.add(code)
        rows.append((code + ".TW", name or code, "tw"))
    # 上櫃(TPEX) → Yahoo '.TWO'
    for it in get_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"):
        code = str(it.get("SecuritiesCompanyCode") or "").strip()
        name = str(it.get("CompanyAbbreviation") or it.get("CompanyName") or "").strip()
        if not re.match(r"^[0-9]{4}$", code) or code in seen:
            continue
        seen.add(code)
        rows.append((code + ".TWO", name or code, "tw"))
    return rows


def popular_rows():
    """app.py 의 대표 인기주 목록(맨 앞에 오는 순서 그대로)."""
    sys.path.insert(0, ROOT)
    import app  # noqa: E402  (카탈로그 파일이 있으면 그것까지 읽고, 없으면 인기주만)

    out = []
    for sym, name in app._US_STOCKS:
        out.append([sym, name, "us"])
    for sym, name in app._KR_STOCKS:
        out.append([sym, name, "kr"])
    for sym, name in app._JP_STOCKS:
        out.append([sym, name, "jp"])
    for sym, name in app._TW_STOCKS:
        out.append([sym, name, "tw"])
    for sym, name in app._HK_STOCKS:
        out.append([sym, name, "hk"])
    for sym, name in app._ES_STOCKS:
        out.append([sym, name, "es"])
    for sym, name in app._LATAM_STOCKS:
        out.append([sym, name, "es"])
    for sym, name, kind in app._OTHER_STOCKS:
        out.append([sym, name, kind])
    return out


def main():
    started = time.time()
    pop = popular_rows()
    have = set(r[0] for r in pop)
    rows = [list(r) for r in pop]
    counts = OrderedDict((k, 0) for k in ("us", "kr", "jp", "tw"))
    errors = {}
    for kind, fn in (("us", us_rows), ("kr", kr_rows), ("jp", jp_rows), ("tw", tw_rows)):
        try:
            got = fn()
        except Exception as exc:  # noqa: BLE001
            errors[kind] = "%s: %s" % (type(exc).__name__, exc)
            print("[warn] %s 수집 실패 — %s" % (kind, errors[kind]))
            continue
        added = 0
        for sym, name, k in got:
            if sym in have:
                continue
            have.add(sym)
            rows.append([sym, name, k])
            added += 1
        counts[kind] = added
        print("[ok] %-3s %5d종 (중복 제외 후 추가)" % (kind, added))

    doc = OrderedDict()
    doc["generated"] = time.strftime("%Y-%m-%d")
    doc["source"] = {
        "us": "nasdaqtrader.com SymDir (nasdaqlisted/otherlisted)",
        "kr": "m.stock.naver.com marketValue KOSPI/KOSDAQ (KRX corpList 403 → 대체)",
        "jp": "jpx.co.jp data_j.xlsx",
        "tw": "openapi.twse.com.tw t187ap03_L + tpex mopsfin_t187ap03_O",
        "hk": "대표 인기주만",
    }
    doc["popular"] = len(pop)
    doc["counts"] = {k: sum(1 for r in rows if r[2] == k) for k in ("us", "kr", "jp", "tw", "hk", "idx")}
    doc["added"] = counts
    doc["errors"] = errors
    doc["rows"] = rows
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    size = os.path.getsize(OUT)
    print("[done] %d종 · %.0fKB · %.1fs → %s" % (len(rows), size / 1024.0, time.time() - started, OUT))
    print("[counts] %s" % doc["counts"])


if __name__ == "__main__":
    main()
