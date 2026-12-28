// ecom-terminal.pages.dev 앞단 — 화면(코드)은 GitHub Pages 원본을 비추고, 숫자 파일은 배포 없이 저장소에서 바로 내준다.
// GET/HEAD 만 받고, 요청 머리는 화이트리스트만 넘기며, 원본의 리다이렉트는 상대 경로로 고쳐 쓴다.
//
// 숫자 파일(2026-11-07) — 배포가 하루 411번이었고 그중 404번이 데이터 커밋 때문이었다. 배포는 GitHub 쪽 일시 장애로
// 가끔 실패해 실패 알림이 쌓였다. 그래서 숫자 파일은 배포를 거치지 않는다:
//   ① main 최신 커밋 번호 = git 공개 주소 info/refs(토큰 없음, 20초 재사용)
//   ② raw.githubusercontent.com/<번호>/<경로> — 번호가 박힌 주소는 내용이 안 바뀌어 오래 캐시해도 된다
//   ②' ①·② 가 실패하거나 2.5초 안에 답이 없으면 R2 사본(바인딩 DATA_COPY, scripts/r2_copy.py 가 커밋 뒤 올린다).
//      바인딩이 없으면 이 단계는 없는 것과 같다. 사본을 먼저 읽지 않는 까닭 = 올리기가 멈추면 옛 숫자가 나간다
//   ③ ①·② 가 안 되면 raw 의 main 주소(GitHub CDN 이 최대 5분 붙잡는다 — 질의 꼬리도 무시, 2026-11-07 실측)
//   ④ 그것도 안 되면 GitHub Pages 원본(코드 배포 · 6시간마다 배포분이라 늦을 수 있다)
// 어느 길로 나갔는지는 머리 x-ecom-src 에 적는다 — watchdog 이 사이트 숫자가 저장소보다 늦은지 본다.
// 내주는 경로는 scripts/collect_site.mjs 의 허용 목록 중 .json 과 같아야 한다(test_proxy.mjs 가 맞춰 본다).
const ORIGIN = 'https://0101-commits.github.io/economic-site';
const REPO = '0101-commits/economic-site';
const PASS = ['accept', 'accept-language', 'if-none-match', 'if-modified-since'];
const UA = 'ecom-terminal-pages';
const SHA_TTL_MS = 20000;

export const DATA_FILES = [
  'data.json', 'data_meta.json', 'merblog.json', 'mer_signals.json',
  'fundamentals.json', 'link_status.json', 'alerts_state.json', 'history.json',
];
export const DATA_DIRS = ['bundles', 'events', 'briefs'];
const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
export const DATA = new RegExp(
  `^/(?:${DATA_FILES.map(esc).join('|')}|(?:${DATA_DIRS.join('|')})(?:/[\\w.-]+)+\\.json)$`);

let memo = { sha: null, at: 0 };   // 같은 isolate 안에서 20초 재사용(Cache API 와 이중)

async function headSha() {
  const now = Date.now();
  if (memo.sha && now - memo.at < SHA_TTL_MS) return memo.sha;
  const key = new Request('https://ecom-terminal.internal/head-sha');
  try {
    const hit = await caches.default.match(key);
    if (hit) {
      // 캐시에 든 번호의 '받은 시각'을 그대로 잇는다 — now 로 다시 찍으면 메모(20초) + 캐시(20초)가 겹쳐 최대 40초 묵는다.
      const at = Number(hit.headers.get('x-sha-at')) || 0;
      if (at && now - at < SHA_TTL_MS) { memo = { sha: await hit.text(), at }; return memo.sha; }
    }
  } catch (_) { /* 캐시 없이 간다 */ }
  const r = await fetch(`https://github.com/${REPO}.git/info/refs?service=git-upload-pack`, { headers: { 'user-agent': UA } });
  if (!r.ok) throw new Error(`refs ${r.status}`);
  const m = (await r.text()).match(/([0-9a-f]{40}) refs\/heads\/main\b/);
  if (!m) throw new Error('refs: main 없음');
  memo = { sha: m[1], at: now };
  try { await caches.default.put(key, new Response(m[1], { headers: { 'cache-control': `max-age=${SHA_TTL_MS / 1000}`, 'x-sha-at': String(now) } })); }
  catch (_) { /* 메모만으로 충분 */ }
  return m[1];
}

async function raw(ref, path, request, cacheTtl, src) {
  const r = await fetch(`https://raw.githubusercontent.com/${REPO}/${ref}${path}`, {
    method: request.method, headers: { 'user-agent': UA }, cf: { cacheEverything: true, cacheTtl },
  });
  if (!r.ok) throw new Error(`raw ${r.status}`);
  const h = new Headers({
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'max-age=15',
    'access-control-allow-origin': '*',
    'x-robots-tag': 'noindex',
    'x-ecom-src': src,
  });
  const etag = r.headers.get('etag');
  if (etag) {
    h.set('etag', etag);
    if (request.headers.get('if-none-match') === etag) return new Response(null, { status: 304, headers: h });
  }
  return new Response(request.method === 'HEAD' ? null : r.body, { status: 200, headers: h });
}

async function copy(env, path, request, why) {
  if (!env?.DATA_COPY) return null;
  try {
    const o = await env.DATA_COPY.get(path.slice(1));
    if (!o) return null;
    const h = new Headers({
      'content-type': 'application/json; charset=utf-8', 'cache-control': 'max-age=15',
      'access-control-allow-origin': '*', 'x-robots-tag': 'noindex', 'x-ecom-src': `r2 (${why})`, etag: o.httpEtag,
    });
    if (request.headers.get('if-none-match') ?.replace(/^W\//, '') === o.httpEtag) return new Response(null, { status: 304, headers: h });
    return new Response(request.method === 'HEAD' ? null : o.body, { status: 200, headers: h });
  } catch (_) { return null; }
}

export const SLOW_MS = 2500;
// 느릴 때 사본을 내줄 파일 = 수집 런이 커밋할 때마다 사본도 새로 올라가는 것만. events/ 등은 다른 런도 써서 사본이 늦다(실패 때만 쓴다)
const SLOW_OK = /^\/(?:data(?:_meta)?\.json|bundles\/)/;

async function fromRepo(request, path, env, ctx) {
  let why;
  const repo = (async () => { const sha = await headSha(); return raw(sha, path, request, 86400, `repo@${sha.slice(0, 7)}`); })();
  try {
    let timer;
    const slow = env?.DATA_COPY && SLOW_OK.test(path) ? new Promise(r => { timer = setTimeout(r, SLOW_MS, null); }) : repo;
    const first = await Promise.race([repo, slow]).finally(() => clearTimeout(timer));
    if (first) return first;
    const c = await copy(env, path, request, 'slow');
    if (c) ctx?.waitUntil?.(repo.catch(() => {}));   // 늦은 답도 끝까지 받아 커밋 번호 캐시를 채운다
    return c || await repo;                      // 사본에 없는 파일이면 느린 답이라도 기다린다
  } catch (e) { why = String(e.message || e).slice(0, 40); }
  const c = await copy(env, path, request, why);
  if (c) return c;
  try { return await raw('main', path, request, 60, `repo-main (${why})`); }
  catch (e) { why += ` · ${String(e.message || e).slice(0, 40)}`; }
  const res = await mirror(request, new URL(request.url));
  const h = new Headers(res.headers);
  h.set('x-ecom-src', `pages (${why})`);
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: h });
}

async function mirror(request, u) {
  const headers = new Headers();
  for (const k of PASS) { const v = request.headers.get(k); if (v) headers.set(k, v); }
  const res = await fetch(ORIGIN + u.pathname + u.search, { method: request.method, headers, redirect: 'manual' });
  const out = new Headers(res.headers);
  const loc = out.get('location');
  if (loc) {
    try {
      const l = new URL(loc, ORIGIN + u.pathname);
      const base = new URL(ORIGIN + '/');
      if (l.origin === base.origin && l.pathname.startsWith(base.pathname)) {
        // 앞쪽 / 는 하나로 — 이 사이트 안의 경로로만 돌려보낸다
        out.set('location', '/' + l.pathname.slice(base.pathname.length).replace(/^\/+/, '') + l.search + l.hash);
      }
    } catch (_) { /* 그대로 둔다 */ }
  }
  out.set('x-robots-tag', 'noindex');
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: out });
}

// 모든 응답에 붙이는 보안 머리글. 화면의 CSP 는 meta 로 나가는데 frame-ancestors 는 meta 에서 듣지 않아 여기서 붙인다
const SECURE = {
  'content-security-policy': "frame-ancestors 'self'",
  'x-frame-options': 'SAMEORIGIN',
  'x-content-type-options': 'nosniff',
  'referrer-policy': 'strict-origin-when-cross-origin',
};
function secure(res) {
  const h = new Headers(res.headers);
  for (const [k, v] of Object.entries(SECURE)) h.set(k, v);
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: h });
}

export default {
  async fetch(request, env, ctx) { return secure(await route(request, env, ctx)); },
};

async function route(request, env, ctx) {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return new Response('Method Not Allowed', { status: 405, headers: { allow: 'GET, HEAD' } });
  }
  const u = new URL(request.url);
  // 이 사이트에 없는 모양의 주소(/ 가 겹치거나 / · \ 를 바꿔 적은 것)는 원본에 묻지 않고 404
  if (/%2f|%5c|\\|\/\//i.test(u.pathname)) return new Response('Not Found', { status: 404 });
  if (DATA.test(u.pathname)) return fromRepo(request, u.pathname, env, ctx);
  return mirror(request, u);
}
