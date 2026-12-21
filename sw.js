/* 차트핑(ChartPing) 서비스 워커
 *
 * 하는 일은 두 가지뿐이다.
 *   1) 안드로이드 Chrome 이 "앱 설치"를 권하는 조건(HTTPS + 매니페스트 + fetch 를 듣는
 *      서비스 워커)을 채운다.
 *   2) 화면(index.html)과 API 응답은 절대 캐시에 담지 않는다. 새 버전을 올렸는데 예전
 *      화면·예전 시세가 계속 보이는 일이 없도록, 모든 요청은 네트워크로 그대로 통과시킨다.
 *
 * 캐시에 남기는 것은 시간이 지나도 바뀌지 않는 아이콘뿐이고, 그것도 평소에는 네트워크에서
 * 새로 받아 쓰다가(네트워크 우선) 오프라인일 때만 복사본을 쓴다.
 */

var VERSION = 'ai-chart-pwa-2';
// 2026-12-21 CP 모노그램 로고로 교체 — 예전 아이콘 캐시는 activate 에서 지운다.
var ICON_RE = /^\/(icon-192|icon-512|icon-maskable-512|apple-touch-icon|favicon-32|logo-cp)\.png$/;

self.addEventListener('install', function (event) {
  // 새 워커를 기다리게 두지 않는다 — 배포하면 바로 다음 로드부터 새 코드로 돈다.
  self.skipWaiting();
  event.waitUntil(
    caches.open(VERSION).then(function (cache) {
      // ?v=2 — 2026-12-21 CP 모노그램 아이콘으로 교체하며 Cloudflare 의 예전 아이콘 캐시를 피한다.
      return cache.addAll(['/icon-192.png?v=2', '/icon-512.png?v=2', '/icon-maskable-512.png?v=2',
        '/apple-touch-icon.png?v=2', '/favicon-32.png?v=2', '/logo-cp.png']).catch(function () {});
    })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        return key === VERSION ? null : caches.delete(key);   // 예전 워커가 남긴 캐시는 지운다
      }));
    }).then(function () {
      return self.clients.claim();   // 이미 열려 있는 탭도 이 워커가 맡는다
    })
  );
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;                       // POST(/api/track 등)는 손대지 않는다
  var url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;         // 거래소·야후 등 바깥 시세 API는 브라우저에 맡긴다
  if (!ICON_RE.test(url.pathname)) return;                 // 화면·API·스크립트는 respondWith 를 부르지 않는다

  // 아이콘: 네트워크 우선, 실패하면(오프라인) 복사본
  event.respondWith(
    fetch(req).then(function (res) {
      if (res && res.ok) {
        var copy = res.clone();
        caches.open(VERSION).then(function (cache) { cache.put(req, copy); }).catch(function () {});
      }
      return res;
    }).catch(function () {
      return caches.match(req);
    })
  );
});
