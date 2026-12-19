/* 차트핑 ✨ 자동작도 — 캔들(OHLCV)만으로 차트에 그릴 참고선을 계산한다.
   지지·저항 겹침(스윙 고점·저점이 tol 안에 몇 번 겹쳤나), 추세선, 피보나치 되돌림·확장,
   볼륨 프로파일(POC·VAH·VAL), 앵커 VWAP, 오더블록.

   순수 계산만 있다 — DOM·캔버스·네트워크를 모른다. 그리기는 index.html 의 drawAuto() 가 한다.
   (다른 거래소·종목·시간봉에서도 같은 규칙으로 동작하고, 외부 API·로그인이 필요 없다.) */
(function (root) {
  'use strict';

  var MOD_KEYS = ['levels', 'trend', 'fib', 'ext', 'vp', 'vwap', 'ob'];
  var RETRACE = [0.236, 0.382, 0.5, 0.618, 0.786];
  var EXT = [1.272, 1.618];
  var VIEWS = ['simple', 'all', 'key'];

  function num(v) { v = Number(v); return isFinite(v) ? v : null; }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

  // 기본 설정 — 보기는 '간단히'(핵심만), 스위치는 모두 켜 둔 채 처음엔 꺼져 있다(사용자가 누를 때만 그린다).
  function defaults() {
    return { on: false, view: 'simple',
      mods: { levels: 1, trend: 1, fib: 1, ext: 1, vp: 1, vwap: 1, ob: 1 } };
  }

  // 저장된 설정을 안전하게 정리한다(모르는 값·빠진 키는 기본값).
  function normOpts(o) {
    var d = defaults();
    o = (o && typeof o === 'object') ? o : {};
    var out = {
      on: !!o.on,
      view: (VIEWS.indexOf(o.view) >= 0) ? o.view : d.view,
      mods: {}
    };
    var m = (o.mods && typeof o.mods === 'object') ? o.mods : {};
    for (var i = 0; i < MOD_KEYS.length; i++) {
      var k = MOD_KEYS[i];
      out.mods[k] = (m[k] === undefined || m[k] === null) ? d.mods[k] : (m[k] ? 1 : 0);
    }
    return out;
  }

  // ── 지표 ────────────────────────────────────────────────
  function emaLast(closes, n) {
    if (!closes || closes.length < n || !(n > 0)) return null;
    var k = 2 / (n + 1), s = 0, i, e;
    for (i = 0; i < n; i++) s += closes[i];
    e = s / n;
    for (i = n; i < closes.length; i++) e = closes[i] * k + e * (1 - k);
    return isFinite(e) ? e : null;
  }

  function atrCalc(c, n) {
    n = n || 14;
    if (!c || c.length < n + 1) return null;
    var s = 0, i, tr;
    for (i = c.length - n; i < c.length; i++) {
      tr = Math.max(c[i].high - c[i].low,
                    Math.abs(c[i].high - c[i - 1].close),
                    Math.abs(c[i].low - c[i - 1].close));
      if (isFinite(tr)) s += tr;
    }
    return s > 0 ? s / n : null;
  }

  // 프랙탈 스윙 고점·저점. 왼쪽과 같거나 오른쪽이 같으면 봉 하나만 남기려고 한쪽은 엄격 부등호.
  function pivots(c, k, from) {
    k = k || 2;
    from = Math.max(from || 0, k);
    var highs = [], lows = [], n = c.length, i, j, hi, lo, okh, okl;
    for (i = from; i <= n - 1 - k; i++) {
      hi = c[i].high; lo = c[i].low; okh = true; okl = true;
      for (j = i - k; j < i; j++) {
        if (c[j].high > hi || c[j].high === hi) okh = false;
        if (c[j].low < lo || c[j].low === lo) okl = false;
      }
      if (okh) { for (j = i + 1; j <= i + k; j++) if (c[j].high >= hi) { okh = false; break; } }
      if (okl) { for (j = i + 1; j <= i + k; j++) if (c[j].low <= lo) { okl = false; break; } }
      if (okh) highs.push({ i: i, t: c[i].time, p: hi });
      if (okl) lows.push({ i: i, t: c[i].time, p: lo });
    }
    return { highs: highs, lows: lows };
  }

  // 가격대 묶기 — tol 안에 들어오는 스윙 점들을 한 가격대로 묶고 몇 번 겹쳤는지(n)를 센다.
  function clusterLevels(pts, tol) {
    var sorted = pts.slice().sort(function (a, b) { return a.p - b.p; });
    var out = [], cur = null, i, q;
    for (i = 0; i < sorted.length; i++) {
      q = sorted[i];
      if (cur && (q.p - cur.hi) <= tol && (q.p - cur.lo) <= tol * 2.5) {
        cur.sum += q.p; cur.n++;
        cur.hi = Math.max(cur.hi, q.p);
        cur.lo = Math.min(cur.lo, q.p);
        cur.lastT = Math.max(cur.lastT, q.t);
      } else {
        cur = { sum: q.p, n: 1, hi: q.p, lo: q.p, firstT: q.t, lastT: q.t };
        out.push(cur);
      }
    }
    return out.map(function (cl) {
      return { p: cl.sum / cl.n, n: cl.n, lo: cl.lo, hi: cl.hi, firstT: cl.firstT, lastT: cl.lastT };
    });
  }

  // 추세선 — 같은 종류의 스윙 점 두 개를 이은 선 중, (1) 다른 스윙이 tol 안에 닿는 횟수가 많고
  // (2) 봉이 선을 크게 뚫은 적이 적고 (3) 더 긴 구간을 잇는 것을 고른다.
  function bestLine(c, points, kind, from, tol) {
    var n = c.length, lastClose = c[n - 1].close, best = null, i, j, k;
    for (i = 0; i < points.length; i++) {
      for (j = i + 1; j < points.length; j++) {
        var a = points[i], b = points[j];
        if (a.i < from || b.i - a.i < 4) continue;
        var s = (b.p - a.p) / (b.i - a.i);
        if (!isFinite(s) || s === 0) continue;
        if (Math.abs(s * (n - 1 - a.i)) > lastClose * 0.8) continue;
        // 끝점(마지막 봉)에서 선이 가격의 반대편에 있으면 안 된다 — 저항선은 위, 지지선은 아래.
        // 그리고 너무 멀리 벗어난 선(급한 기울기로 화면 머리 위를 가로지르는 선)은 버린다.
        var lvEnd = a.p + s * (n - 1 - a.i);
        if (kind === 'res' && (lvEnd < lastClose * 0.97 || lvEnd > lastClose * 1.12)) continue;
        if (kind === 'sup' && (lvEnd > lastClose * 1.03 || lvEnd < lastClose * 0.88)) continue;
        var touch = 0, lv, q;
        for (k = 0; k < points.length; k++) {
          q = points[k];
          if (q.i < a.i || q.i > n - 1) continue;
          lv = a.p + s * (q.i - a.i);
          if (Math.abs(q.p - lv) <= tol) touch++;
        }
        if (touch < 2) continue;
        var viol = 0;
        for (k = a.i + 1; k < n; k++) {
          lv = a.p + s * (k - a.i);
          if (kind === 'res') { if (c[k].high > lv + tol) viol++; }
          else { if (c[k].low < lv - tol) viol++; }
        }
        if (viol > Math.max(2, Math.floor((n - a.i) * 0.05))) continue;
        var score = touch * 3 - viol * 4 + ((b.i - a.i) / Math.max(10, n - from)) * 2;
        if (!best || score > best.score) {
          best = { score: score, kind: kind, i1: a.i, t1: a.t, p1: a.p, i2: b.i, t2: b.t, p2: b.p,
                   touches: touch, viol: viol, slope: s };
        }
      }
    }
    return best;
  }

  // 피보나치 — 최근 구간의 가장 큰 스윙(최저점↔최고점)을 잡는다. 어느 쪽이 먼저였는지로 상승/하락이 정해진다.
  function fibSwing(c, from, atrV) {
    var n = c.length, i, iLo = -1, iHi = -1, lo = Infinity, hi = -Infinity;
    for (i = from; i < n; i++) {
      if (c[i].low < lo) { lo = c[i].low; iLo = i; }
      if (c[i].high > hi) { hi = c[i].high; iHi = i; }
    }
    if (iLo < 0 || iHi < 0 || iLo === iHi) return null;
    var up = iLo < iHi;
    var p0 = up ? lo : hi, p1 = up ? hi : lo;
    var i0 = up ? iLo : iHi, i1 = up ? iHi : iLo;
    var size = Math.abs(p1 - p0);
    if (!(size > 0)) return null;
    if (atrV && size < atrV * 2.2) return null;
    if (Math.abs(iHi - iLo) < 6) return null;
    return { dir: up ? 'up' : 'down', p0: p0, p1: p1, t0: c[i0].time, t1: c[i1].time, i0: i0, i1: i1, size: size };
  }

  function fibLevels(sw) {
    var out = [], i, r, p;
    if (!sw) return out;
    for (i = 0; i < RETRACE.length; i++) {
      r = RETRACE[i];
      p = sw.p1 - (sw.p1 - sw.p0) * r;      // 되돌림 r — 0 은 끝점(p1), 1 은 시작점(p0)
      out.push({ r: r, p: p, ext: false });
    }
    for (i = 0; i < EXT.length; i++) {
      r = EXT[i];
      p = sw.p0 + (sw.p1 - sw.p0) * r;      // 확장 — 진행 방향으로 끝점 너머
      out.push({ r: r, p: p, ext: true });
    }
    return out;
  }

  // 볼륨 프로파일 — 최근 bars 봉의 거래량을 가격대(bins)에 나눠 쌓는다.
  function volumeProfile(c, bars, bins) {
    bars = bars || 240; bins = bins || 24;
    var n = c.length, from = Math.max(0, n - bars), i, j;
    if (n - from < 5) return null;
    var hi = -Infinity, lo = Infinity, total = 0, upT = 0, dnT = 0;
    for (i = from; i < n; i++) {
      if (c[i].high > hi) hi = c[i].high;
      if (c[i].low < lo) lo = c[i].low;
      var v0 = c[i].volume > 0 ? c[i].volume : 0;
      total += v0;
      if (c[i].close >= c[i].open) upT += v0; else dnT += v0;
    }
    if (!(hi > lo) || !(total > 0)) return null;
    var w = (hi - lo) / bins, arr = [];
    for (j = 0; j < bins; j++) arr.push({ lo: lo + j * w, hi: lo + (j + 1) * w, vol: 0, up: 0, dn: 0 });
    for (i = from; i < n; i++) {
      var vv = c[i].volume > 0 ? c[i].volume : 0;
      if (!vv) continue;
      var a = Math.max(lo, c[i].low), z = Math.min(hi, c[i].high);
      var upBar = c[i].close >= c[i].open;
      if (!(z > a)) {
        var idx0 = clamp(Math.floor((c[i].close - lo) / w), 0, bins - 1);
        arr[idx0].vol += vv;
        if (upBar) arr[idx0].up += vv; else arr[idx0].dn += vv;
        continue;
      }
      var first = clamp(Math.floor((a - lo) / w), 0, bins - 1);
      var last = clamp(Math.floor((z - lo) / w), 0, bins - 1);
      for (j = first; j <= last; j++) {
        var ov = Math.min(z, arr[j].hi) - Math.max(a, arr[j].lo);
        if (ov <= 0) continue;
        var share = vv * ov / (z - a);
        arr[j].vol += share;
        if (upBar) arr[j].up += share; else arr[j].dn += share;
      }
    }
    var pocI = 0;
    for (j = 1; j < bins; j++) if (arr[j].vol > arr[pocI].vol) pocI = j;
    // 가치 구간(거래량 70%) — POC 에서 위아래 이웃 중 거래량이 큰 쪽으로 넓힌다.
    var need = total * 0.7, got = arr[pocI].vol, top = pocI, bot = pocI;
    while (got < need && (top < bins - 1 || bot > 0)) {
      var upNext = top < bins - 1 ? arr[top + 1].vol : -1;
      var dnNext = bot > 0 ? arr[bot - 1].vol : -1;
      if (upNext >= dnNext) { top++; got += upNext; } else { bot--; got += dnNext; }
    }
    return {
      bins: arr, hi: hi, lo: lo, width: w,
      poc: (arr[pocI].lo + arr[pocI].hi) / 2, pocI: pocI,
      vah: arr[top].hi, val: arr[bot].lo,
      total: total, up: upT, dn: dnT, maxVol: arr[pocI].vol
    };
  }

  // 앵커 VWAP — 고른 봉부터 지금까지 거래량 가중 평균가(대표가 = 고·저·종 평균).
  function anchoredVwap(c, start) {
    var n = c.length, i, sumPV = 0, sumV = 0, pts = [];
    if (!n) return null;
    start = clamp(start || 0, 0, n - 1);
    var anyVol = false;
    for (i = start; i < n; i++) if (c[i].volume > 0) { anyVol = true; break; }
    for (i = start; i < n; i++) {
      var v = anyVol ? (c[i].volume > 0 ? c[i].volume : 0) : 1;
      var tp = (c[i].high + c[i].low + c[i].close) / 3;
      sumPV += tp * v; sumV += v;
      if (sumV > 0) pts.push({ t: c[i].time, p: sumPV / sumV });
    }
    return pts.length >= 2 ? pts : null;
  }

  // 오더블록 — 급한 움직임 바로 앞의 반대 봉(상승 전 하락 봉 = 매수 오더블록, 하락 전 상승 봉 = 매도).
  // 그 뒤로 가격이 뚫지 않아 아직 남아 있는(미체결) 것만, 지금 가격의 아래·위에 있는 것만 쓴다.
  function orderBlocks(c, atrV) {
    var n = c.length, last = c[n - 1].close, out = { bull: null, bear: null };
    var need = (atrV || last * 0.003) * 1.4;
    var stop = Math.max(1, n - 140), i, j, k;
    for (i = n - 2; i >= stop && (!out.bull || !out.bear); i--) {
      if (!out.bull && c[i].close < c[i].open) {
        for (j = i + 1; j <= Math.min(n - 1, i + 3); j++) {
          if (c[j].close > c[i].high && (c[j].close - c[i].low) >= need) {
            var ok = true;
            for (k = j; k < n; k++) if (c[k].low < c[i].low) { ok = false; break; }
            if (ok && last > c[i].high) {
              out.bull = { t1: c[i].time, t2: c[n - 1].time, lo: c[i].low, hi: c[i].high,
                           mid: (c[i].low + c[i].high) / 2, i1: i, i2: j };
            }
            break;
          }
        }
      }
      if (!out.bear && c[i].close > c[i].open) {
        for (j = i + 1; j <= Math.min(n - 1, i + 3); j++) {
          if (c[j].close < c[i].low && (c[i].high - c[j].close) >= need) {
            var ok2 = true;
            for (k = j; k < n; k++) if (c[k].high > c[i].high) { ok2 = false; break; }
            if (ok2 && last < c[i].low) {
              out.bear = { t1: c[i].time, t2: c[n - 1].time, lo: c[i].low, hi: c[i].high,
                           mid: (c[i].low + c[i].high) / 2, i1: i, i2: j };
            }
            break;
          }
        }
      }
    }
    return out;
  }

  // 장기 추세(EMA50 vs EMA200) · 단기 추세(현재가 vs EMA20 과 최근 방향).
  function trendDir(closes) {
    var n = closes.length, last = closes[n - 1];
    var e20 = emaLast(closes, 20), e50 = emaLast(closes, 50), e200 = emaLast(closes, 200);
    var long = 'flat', short = 'flat';
    if (e50 !== null && e200 !== null) {
      long = e50 > e200 * 1.0005 ? 'up' : (e50 < e200 * 0.9995 ? 'down' : 'flat');
    } else if (e50 !== null) {
      long = last > e50 ? 'up' : (last < e50 ? 'down' : 'flat');
    }
    var ref = e20 !== null ? e20 : e50;
    if (ref !== null) {
      var prev = closes[Math.max(0, n - 6)];
      if (last > ref && last >= prev) short = 'up';
      else if (last < ref && last <= prev) short = 'down';
      else short = last > ref ? 'up' : (last < ref ? 'down' : 'flat');
    }
    return { long: long, short: short };
  }

  // ── 전체 계산 ────────────────────────────────────────────
  // opts.from 을 주면 그 봉부터 지금까지(보이는 범위)만 보고 계산한다 — 지지·저항·피보나치·볼륨 프로파일이
  // 화면 밖 먼 과거에 끌려가지 않게 한다(사용자가 차트에 보이는 구간에서 자리를 잡는다).
  function compute(candles, opts) {
    var o = normOpts(opts);
    var src = candles || [];
    var from0 = (opts && opts.from > 0) ? Math.floor(opts.from) : 0;
    if (from0 > 0) {
      if (from0 > src.length - 30) from0 = Math.max(0, src.length - 30);
      src = src.slice(from0);
    }
    var c = [], i;
    if (src) {
      for (i = 0; i < src.length; i++) {
        var b = src[i];
        if (!b || !(b.high > 0) || !(b.low > 0) || !(b.close > 0) || !isFinite(b.time)) continue;
        c.push({ time: b.time, open: (b.open > 0 ? b.open : b.close), high: b.high, low: b.low,
                 close: b.close, volume: b.volume > 0 ? b.volume : 0 });
      }
    }
    var out = {
      ok: false, view: o.view, mods: o.mods, n: c.length, last: null, atr: null,
      levels: { res: [], sup: [], all: [] },
      trendlines: [], fib: null, vp: null, vwap: null, vwapAnchor: null,
      ob: { bull: null, bear: null },
      dir: { long: 'flat', short: 'flat' },
      summary: { nextUp: null, nextDown: null, vaPos: '' }
    };
    if (c.length < 30) return out;

    var n = c.length, last = c[n - 1].close;
    var atrV = atrCalc(c, 14) || last * 0.005;
    var closes = [];
    for (i = 0; i < n; i++) closes.push(c[i].close);
    var fromSR = Math.max(0, n - 240), fromFib = Math.max(0, n - 180), fromLineLong = Math.max(0, n - 240),
        fromLineShort = Math.max(0, n - 90);

    out.ok = true; out.last = last; out.atr = atrV;
    out.dir = trendDir(closes);

    // 1) 지지·저항 겹침
    var tol = Math.max(last * 0.0018, atrV * 0.45);
    var pv2 = pivots(c, 2, fromSR);
    var pts = pv2.highs.concat(pv2.lows);
    var cl = clusterLevels(pts, tol);
    var res = [], sup = [];
    for (i = 0; i < cl.length; i++) {
      var lv = cl[i];
      if (Math.abs(lv.p / last - 1) < 0.0008) continue;       // 지금 가격 위에 겹친 선은 뺀다
      var item = { p: lv.p, n: lv.n, lo: lv.lo, hi: lv.hi, d: (lv.p / last - 1) * 100,
                   side: lv.p > last ? 'res' : 'sup', strong: lv.n >= 2 };
      if (item.side === 'res') res.push(item); else sup.push(item);
    }
    res.sort(function (a, b) { return a.p - b.p; });               // 가까운 저항부터
    sup.sort(function (a, b) { return b.p - a.p; });               // 가까운 지지부터
    out.levels = { res: res, sup: sup, all: res.concat(sup) };

    // 2) 추세선 — 긴 구간(240봉)과 짧은 구간(90봉)에서 각각 저항·지지 하나씩
    var pv3 = pivots(c, 3, fromLineLong);
    var longLines = [bestLine(c, pv3.highs, 'res', fromLineLong, tol),
                     bestLine(c, pv3.lows, 'sup', fromLineLong, tol)];
    var shortLines = null;
    if (fromLineShort > fromLineLong + 30) {
      var pv3s = pivots(c, 3, fromLineShort);
      shortLines = [bestLine(c, pv3s.highs, 'res', fromLineShort, tol * 0.85),
                    bestLine(c, pv3s.lows, 'sup', fromLineShort, tol * 0.85)];
    }
    function finishLine(l, span) {
      if (!l) return null;
      var barSec = n > 1 ? Math.max(1, Math.round((c[n - 1].time - c[n - 2].time) || 60)) : 60;
      var iEnd = n - 1 + Math.max(2, Math.round((n - 1 - l.i1) * 0.08));
      var pEnd = l.p1 + l.slope * (iEnd - l.i1);
      var tEnd = c[n - 1].time + (iEnd - (n - 1)) * barSec;
      if (!(pEnd > 0)) return null;
      return { kind: l.kind, span: span, t1: l.t1, p1: l.p1, t2: l.t2, p2: l.p2,
               tEnd: tEnd, pEnd: pEnd, touches: l.touches, slope: l.slope };
    }
    var lines = [];
    for (i = 0; i < longLines.length; i++) { var fl = finishLine(longLines[i], 'long'); if (fl) lines.push(fl); }
    if (shortLines) for (i = 0; i < shortLines.length; i++) {
      var fs = finishLine(shortLines[i], 'short');
      if (fs) {
        // 긴 선과 거의 같은 선이면 중복으로 넣지 않는다(기울기·끝값이 가까우면).
        var dup = false;
        for (var q = 0; q < lines.length; q++) {
          if (lines[q].kind === fs.kind && Math.abs(lines[q].pEnd - fs.pEnd) < atrV * 0.6 &&
              Math.abs(lines[q].slope - fs.slope) < Math.abs(lines[q].slope) * 0.25 + 1e-12) dup = true;
        }
        if (!dup) lines.push(fs);
      }
    }
    out.trendlines = lines;

    // 3) 피보나치 되돌림·확장
    var sw = fibSwing(c, fromFib, atrV);
    if (sw) {
      out.fib = { dir: sw.dir, p0: sw.p0, p1: sw.p1, t0: sw.t0, t1: sw.t1, i0: sw.i0, i1: sw.i1,
                  size: sw.size, levels: fibLevels(sw) };
    }

    // 4) 볼륨 프로파일
    out.vp = volumeProfile(c, Math.min(240, n), 24);

    // 5) 앵커 VWAP — 피보나치 스윙 시작(또는 최근 120봉 최저·최고)에서
    var anchorI = sw ? Math.min(sw.i0, sw.i1) : Math.max(0, n - 120);
    if (anchorI < 0 || anchorI >= n - 1) anchorI = Math.max(0, n - 60);
    out.vwapAnchor = anchorI;
    out.vwap = anchoredVwap(c, anchorI);

    // 6) 오더블록
    out.ob = orderBlocks(c, atrV);

    // 7) 요약 — 다음 목표(가장 가까운 위·아래), 가치 구간에서 지금 위치
    var nextUp = res.length ? res[0].p : null;
    var nextDown = sup.length ? sup[0].p : null;
    if (out.fib) {
      for (i = 0; i < out.fib.levels.length; i++) {
        var fp = out.fib.levels[i].p;
        if (!out.fib.levels[i].ext && fp > last * 1.0008 && (nextUp === null || fp < nextUp)) nextUp = fp;
      }
    }
    out.summary.nextUp = nextUp;
    out.summary.nextDown = nextDown;
    if (out.vp) out.summary.vaPos = last > out.vp.vah ? 'above' : (last < out.vp.val ? 'below' : 'inside');
    return out;
  }

  // 화면에 그릴 항목을 보기·스위치에 맞춰 추린다(그리기 함수와 설정 시트가 같이 본다).
  function plan(res, opts) {
    var o = normOpts(opts);
    var p = { levelsRes: [], levelsSup: [], lines: [], fib: [], fibExt: [], golden: null,
              vp: null, vwap: null, ob: null };
    if (!res || !res.ok) return p;
    var m = o.mods, view = o.view;
    // 지지·저항
    if (m.levels) {
      var pr = res.levels.res, ps = res.levels.sup, i;
      if (view === 'key') {
        for (i = 0; i < pr.length && p.levelsRes.length < 5; i++) if (pr[i].strong) p.levelsRes.push(pr[i]);
        for (i = 0; i < ps.length && p.levelsSup.length < 5; i++) if (ps[i].strong) p.levelsSup.push(ps[i]);
      } else if (view === 'simple') {
        for (i = 0; i < pr.length && p.levelsRes.length < 2; i++) if (pr[i].strong) p.levelsRes.push(pr[i]);
        for (i = 0; i < ps.length && p.levelsSup.length < 2; i++) if (ps[i].strong) p.levelsSup.push(ps[i]);
        // 겹친 자리가 하나도 없으면 가장 가까운 한 개씩은 보여 준다.
        if (!p.levelsRes.length && pr.length) p.levelsRes.push(pr[0]);
        if (!p.levelsSup.length && ps.length) p.levelsSup.push(ps[0]);
      } else {
        for (i = 0; i < pr.length && p.levelsRes.length < 4; i++) p.levelsRes.push(pr[i]);
        for (i = 0; i < ps.length && p.levelsSup.length < 4; i++) p.levelsSup.push(ps[i]);
      }
    }
    // 추세선
    if (m.trend && res.trendlines.length) {
      if (view === 'key') { /* 겹친 자리만 — 추세선은 그리지 않는다 */ }
      else if (view === 'simple') {
        var best = res.trendlines.slice().sort(function (a, b) { return b.touches - a.touches; })[0];
        if (best) p.lines.push(best);
      } else {
        p.lines = res.trendlines.slice(0, 4);
      }
    }
    // 피보나치
    if (m.fib && res.fib && view !== 'key') {
      var lv = res.fib.levels, simple = view === 'simple';
      for (i = 0; i < lv.length; i++) {
        if (lv[i].ext) continue;
        if (simple && (lv[i].r === 0.236 || lv[i].r === 0.786)) continue;
        p.fib.push(lv[i]);
      }
      if (!simple && m.ext) for (i = 0; i < lv.length; i++) if (lv[i].ext) p.fibExt.push(lv[i]);
      var a = null, b = null;
      for (i = 0; i < p.fib.length; i++) {
        if (p.fib[i].r === 0.382) a = p.fib[i].p;
        if (p.fib[i].r === 0.618) b = p.fib[i].p;
      }
      if (a !== null && b !== null) p.golden = { hi: Math.max(a, b), lo: Math.min(a, b), t0: res.fib.t0, t1: res.fib.t1 };
    }
    // 볼륨 프로파일·앵커 VWAP·오더블록 — '전부' 보기에서만
    if (view === 'all') {
      if (m.vp && res.vp) p.vp = res.vp;
      if (m.vwap && res.vwap) p.vwap = res.vwap;
      if (m.ob && res.ob) p.ob = res.ob;
    }
    return p;
  }

  var api = {
    MOD_KEYS: MOD_KEYS,
    RETRACE: RETRACE,
    EXT: EXT,
    defaults: defaults,
    normOpts: normOpts,
    emaLast: emaLast,
    atrCalc: atrCalc,
    pivots: pivots,
    clusterLevels: clusterLevels,
    fibSwing: fibSwing,
    fibLevels: fibLevels,
    volumeProfile: volumeProfile,
    anchoredVwap: anchoredVwap,
    orderBlocks: orderBlocks,
    trendDir: trendDir,
    compute: compute,
    plan: plan
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CCAuto = api;
})(typeof window !== 'undefined' ? window : this);
