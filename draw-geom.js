/* 코인 차트 — 그리기 도형 화면 히트 테스트 (순수 함수만, DOM/캔버스 없음)
   손가락이 탭한 지점에서 선분·사각형 테두리·점까지의 픽셀 거리를 재서 가장 가까운 도형을 고른다. */
(function (root) {
  'use strict';

  function hypot(x, y) { return Math.sqrt(x * x + y * y); }
  function clamp01(t) { return t < 0 ? 0 : (t > 1 ? 1 : t); }

  // 점 (px,py) 에서 선분 (x1,y1)-(x2,y2) 까지의 최단 거리(px). 길이 0인 선분은 점 거리.
  function segDist(px, py, x1, y1, x2, y2) {
    var dx = x2 - x1, dy = y2 - y1;
    var len2 = dx * dx + dy * dy;
    if (!(len2 > 1e-9)) return hypot(px - x1, py - y1);
    var t = clamp01(((px - x1) * dx + (py - y1) * dy) / len2);
    return hypot(px - (x1 + t * dx), py - (y1 + t * dy));
  }

  // 사각형 테두리까지의 거리. 안쪽이면 가장 가까운 변까지의 거리.
  function rectEdgeDist(px, py, x, y, w, h) {
    var x0 = Math.min(x, x + w), x1 = Math.max(x, x + w);
    var y0 = Math.min(y, y + h), y1 = Math.max(y, y + h);
    if (px >= x0 && px <= x1 && py >= y0 && py <= y1) {
      return Math.min(px - x0, x1 - px, py - y0, y1 - py);
    }
    var cx = px < x0 ? x0 : (px > x1 ? x1 : px);
    var cy = py < y0 ? y0 : (py > y1 ? y1 : py);
    return hypot(px - cx, py - cy);
  }

  function inRect(px, py, x, y, w, h) {
    var x0 = Math.min(x, x + w), x1 = Math.max(x, x + w);
    var y0 = Math.min(y, y + h), y1 = Math.max(y, y + h);
    return px >= x0 && px <= x1 && py >= y0 && py <= y1;
  }

  // 손익비(rr) 박스 — 방향은 '손절가가 진입가 아래인가'로 정해진다. 아래면 롱, 위면 숏.
  // (목표를 어느 쪽에 두는지가 아니라 손절 위치가 방향을 정한다. 라벨·색과 기하가 어긋나지 않게)
  function rrSide(entry, stop) {
    var e = Number(entry), s = Number(stop);
    if (!isFinite(e) || !isFinite(s)) return 'long';
    return s < e ? 'long' : 'short';
  }

  // 손익비 = |목표-진입| ÷ |진입-손절|. 손절이 진입과 같으면 0.
  function rrRatio(entry, stop, target) {
    var e = Number(entry), t = Number(target), risk = Math.abs(e - Number(stop));
    if (!isFinite(e) || !isFinite(t) || !(risk > 0)) return 0;
    return Math.abs(t - e) / risk;
  }

  // 방향에 맞는 목표가(기본 1:2). 손절 쪽으로 넘어가면 진입선 바로 너머에 둔다.
  function rrTarget(entry, stop, side, ratio) {
    var e = Number(entry), risk = Math.abs(e - Number(stop));
    var k = (isFinite(ratio) && ratio > 0) ? ratio : 2;
    var eps = Math.max(e * 0.0001, 1e-8);
    if (side !== 'short') return Math.max(e + risk * k, e + eps);
    return Math.max(Math.min(e - risk * k, e - eps), 1e-8);
  }

  // 진입선 기준 거울처럼 뒤집기 — 롱↔숏, 손익비는 그대로.
  function rrFlip(entry, stop, target) {
    var e = Number(entry);
    return { stop: 2 * e - Number(stop), target: 2 * e - Number(target) };
  }

  // 목표가를 수익 쪽에 가둔다(목표 핸들을 진입선 너머로 끌어도 박스가 뒤집히지 않게).
  function rrClampTarget(entry, stop, side, target) {
    var e = Number(entry), t = Number(target), eps = Math.max(e * 0.0001, 1e-8);
    if (!isFinite(e) || !isFinite(t)) return t;
    if (side !== 'short') return Math.max(t, e + eps);
    return Math.min(t, Math.max(e - eps, 1e-8));
  }

  // 손익비(rr) 도형의 화면 기하: 진입선 + 수익(목표) 구간·손절 구간 박스.
  // 두 박스는 안쪽을 탭해도 그 도형을 고를 수 있게 inside 로 둔다.
  function rrGeom(x1, x2, entryY, stopY, targetY) {
    var xa = Math.min(x1, x2), xb = Math.max(x1, x2);
    var w = Math.max(1, xb - xa);
    return {
      segs: [[xa, entryY, xb, entryY]],
      rects: [
        { x: xa, y: Math.min(entryY, targetY), w: w, h: Math.max(1, Math.abs(targetY - entryY)), inside: true, kind: 'tp' },
        { x: xa, y: Math.min(entryY, stopY), w: w, h: Math.max(1, Math.abs(stopY - entryY)), inside: true, kind: 'sl' }
      ],
      pts: [[xa, entryY], [xb, entryY]]
    };
  }

  // 도형 하나까지의 거리.
  // 도형: { segs:[[x1,y1,x2,y2],...], rects:[{x,y,w,h,inside}], pts:[[x,y],...] }
  //   rects[].inside 가 true 면 사각형 안쪽도 닿은 것으로 본다(메모 라벨 상자).
  function shapeDist(px, py, s) {
    if (!s) return Infinity;
    var best = Infinity, d, i, g, r, p;
    if (s.segs) {
      for (i = 0; i < s.segs.length; i++) {
        g = s.segs[i];
        if (!g || g.length < 4) continue;
        d = segDist(px, py, g[0], g[1], g[2], g[3]);
        if (d < best) best = d;
      }
    }
    if (s.rects) {
      for (i = 0; i < s.rects.length; i++) {
        r = s.rects[i];
        if (!r) continue;
        d = (r.inside && inRect(px, py, r.x, r.y, r.w, r.h))
          ? 0 : rectEdgeDist(px, py, r.x, r.y, r.w, r.h);
        if (d < best) best = d;
      }
    }
    if (s.pts) {
      for (i = 0; i < s.pts.length; i++) {
        p = s.pts[i];
        if (!p) continue;
        d = hypot(px - p[0], py - p[1]);
        if (d < best) best = d;
      }
    }
    return best;
  }

  // tol(px) 안에 들어온 도형 중 가장 가까운 것의 index. 같은 거리면 나중에 그린(위에 있는) 도형.
  // 없으면 -1.
  function pick(shapes, px, py, tol) {
    if (!shapes || !shapes.length) return -1;
    var limit = (typeof tol === 'number' && isFinite(tol) && tol > 0) ? tol : 22;
    var best = -1, bestD = limit;
    for (var i = 0; i < shapes.length; i++) {
      var d = shapeDist(px, py, shapes[i]);
      if (d <= bestD) { best = i; bestD = d; }
    }
    return best;
  }

  // tol 안에 있는 것들을 가까운 순서로 전부 (디버그·테스트용)
  function hits(shapes, px, py, tol) {
    var limit = (typeof tol === 'number' && isFinite(tol) && tol > 0) ? tol : 22;
    var out = [];
    for (var i = 0; i < (shapes || []).length; i++) {
      var d = shapeDist(px, py, shapes[i]);
      if (d <= limit) out.push({ i: i, d: d });
    }
    out.sort(function (a, b) { return a.d - b.d; });
    return out;
  }

  var api = {
    segDist: segDist,
    rectEdgeDist: rectEdgeDist,
    inRect: inRect,
    rrGeom: rrGeom,
    rrSide: rrSide,
    rrRatio: rrRatio,
    rrTarget: rrTarget,
    rrFlip: rrFlip,
    rrClampTarget: rrClampTarget,
    shapeDist: shapeDist,
    pick: pick,
    hits: hits
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CCGeom = api;
})(typeof window !== 'undefined' ? window : this);
