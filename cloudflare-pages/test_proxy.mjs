// 넘김 장치(_worker.js) 자가 점검 — 원본 주소 조립 · 리다이렉트 고쳐 쓰기 · 메서드 제한 · noindex
// · 숫자 파일은 저장소에서(번호 → raw → raw main → 원본 차례) · 허용 목록이 collect_site.mjs 와 같은지.
// 실행: node cloudflare-pages/test_proxy.mjs   (전역 fetch 를 가짜로 바꾼다)
import fs from 'node:fs';
import worker, { DATA, DATA_FILES, DATA_DIRS, SLOW_MS } from './_worker.js';

let fail = 0;
const ok = (c, m) => { if (c) console.log('OK  ', m); else { fail++; console.log('FAIL', m); } };

let seen = null;
let reply = () => new Response('hi', { status: 200, headers: { 'content-type': 'text/html' } });
globalThis.fetch = async (url, init) => { seen = { url: String(url), init }; return reply(); };
const get = (path, method = 'GET', headers = {}) =>
  worker.fetch(new Request('https://ecom-terminal.pages.dev' + path, { method, headers }));

let r = await get('/');
ok(seen.url === 'https://0101-commits.github.io/economic-site/', 'GET / -> 원본 루트');
ok(r.status === 200 && (await r.text()) === 'hi', '본문 그대로');
ok(r.headers.get('x-robots-tag') === 'noindex', 'X-Robots-Tag: noindex');
ok(r.headers.get('content-security-policy') === "frame-ancestors 'self'" && r.headers.get('x-content-type-options') === 'nosniff', '보안 머리글');

await get('/js/app1.min.js?v=1');
ok(seen.url === 'https://0101-commits.github.io/economic-site/js/app1.min.js?v=1', '경로·쿼리 유지');

await get('/', 'GET', { accept: 'text/html', cookie: 'a=b', authorization: 'x', 'if-none-match': '"e"' });
const h = new Headers(seen.init.headers);
ok(h.get('accept') === 'text/html' && h.get('if-none-match') === '"e"', 'accept·if-none-match 전달');
ok(!h.has('cookie') && !h.has('authorization'), '쿠키·인증 머리는 전달하지 않음');
ok(seen.init.redirect === 'manual', "redirect:'manual'");

reply = () => new Response(null, { status: 301, headers: { location: 'https://0101-commits.github.io/economic-site/next/' } });
r = await get('/next');
ok(r.status === 301 && r.headers.get('location') === '/next/', '원본 301 Location -> /next/');
reply = () => new Response(null, { status: 301, headers: { location: 'https://0101-commits.github.io/economic-site//app/?a=1' } });
r = await get('/app');
ok(r.headers.get('location') === '/app/?a=1', 'Location 앞쪽 / 는 하나로 — 이 사이트 안의 경로로만');

// 이 사이트에 없는 모양의 주소는 원본에 묻지 않는다
for (const p of ['/..%2fother/x', '/..%2Fother/x', '/a%5cb', '/a%5Cb', '//app', '/next//x']) {
  seen = null; r = await get(p);
  ok(r.status === 404 && seen === null, `${p} -> 404 · 원본 호출 0번`);
}
reply = () => new Response('hi', { status: 200 });
await get('/next/?u=https%3A%2F%2Fx//y');
ok(seen && seen.url.endsWith('/economic-site/next/?u=https%3A%2F%2Fx//y'), '쿼리에 든 / 는 그대로 넘긴다');

reply = () => new Response('x', { status: 200 });
r = await get('/', 'POST');
ok(r.status === 405, 'POST -> 405');
r = await get('/', 'HEAD');
ok(r.status === 200, 'HEAD 허용');

// ── 숫자 파일: 배포 없이 저장소에서 ──────────────────────────────────────────
// 허용 목록 = scripts/collect_site.mjs 의 .json (두 곳에 손으로 적은 목록은 어긋난다 — 글자로 맞춰 본다)
const site = fs.readFileSync(new URL('../scripts/collect_site.mjs', import.meta.url), 'utf8');
const files = [...site.match(/const FILES = \[([\s\S]*?)\];/)[1].matchAll(/'([^']+)'/g)].map(m => m[1]).filter(f => f.endsWith('.json'));
const dirs = [...site.match(/const DIRS = \{([\s\S]*?)\};/)[1].matchAll(/(\w+): \[([^\]]*)\]/g)]
  .filter(m => m[2].includes("'.json'")).map(m => m[1]);
ok(JSON.stringify([...files].sort()) === JSON.stringify([...DATA_FILES].sort()), `DATA_FILES = collect_site FILES 의 .json (${files.length})`);
ok(JSON.stringify([...dirs].sort()) === JSON.stringify([...DATA_DIRS].sort()), `DATA_DIRS = collect_site DIRS 의 .json 폴더 (${dirs.join(',')})`);
for (const p of ['/data.json', '/bundles/home.json', '/events/latest.json', '/events/history/a-1.json', '/briefs/2026-11-07.json'])
  ok(DATA.test(p), `숫자 파일: ${p}`);
for (const p of ['/alerts_config.json', '/toss_snapshot.json', '/bundles/x.js', '/js/app1.js', '/next/bundles/home.json', '/bundles/', '/legacy.html', '/data.json/x'])
  ok(!DATA.test(p), `숫자 파일 아님: ${p}`);

const SHA = 'a'.repeat(40);
let calls = [];
let refs = () => new Response(`001e# service=git-upload-pack\n${'b'.repeat(40)} refs/heads/mainx\n${SHA} refs/heads/main\n`, { status: 200 });
let rawRes = () => new Response('{"x":1}', { status: 200, headers: { etag: '"e1"', 'content-type': 'text/plain' } });
reply = () => new Response('old', { status: 200, headers: { 'content-type': 'application/json' } });
globalThis.fetch = async (url, init) => {
  const u = String(url); calls.push(u); seen = { url: u, init };
  if (u.includes('/info/refs')) return refs();
  if (u.startsWith('https://raw.githubusercontent.com/')) return rawRes(u);
  return reply();
};

// ① 번호 조회 실패 → raw 의 main 주소
refs = () => new Response('no', { status: 500 });
calls = []; r = await get('/data_meta.json');
ok(calls[1] === 'https://raw.githubusercontent.com/0101-commits/economic-site/main/data_meta.json', '번호 실패 → raw main');
ok(r.status === 200 && r.headers.get('x-ecom-src').startsWith('repo-main (refs 500'), `x-ecom-src = ${r.headers.get('x-ecom-src')}`);

// ② raw 도 실패 → GitHub Pages 원본(경로·쿼리 그대로)
rawRes = () => new Response('', { status: 503 });
calls = []; r = await get('/data.json?v=2');
ok(calls.at(-1) === 'https://0101-commits.github.io/economic-site/data.json?v=2', 'raw 도 실패 → Pages 원본');
ok(r.status === 200 && (await r.text()) === 'old' && r.headers.get('x-ecom-src').startsWith('pages (refs 500'), `x-ecom-src = ${r.headers.get('x-ecom-src')}`);

// ③ 정상 — main 줄만 정확히 고른다(mainx 아님) · 번호 주소 · json 머리 · 원본은 안 부른다
refs = () => new Response(`${'b'.repeat(40)} refs/heads/mainx\n${SHA} refs/heads/main\n`, { status: 200 });
rawRes = () => new Response('{"x":1}', { status: 200, headers: { etag: '"e1"', 'content-type': 'text/plain' } });
calls = []; r = await get('/bundles/home.json?t=9');
ok(calls[0].includes('/info/refs') && calls[1] === `https://raw.githubusercontent.com/0101-commits/economic-site/${SHA}/bundles/home.json`, '번호 → raw/<번호>/경로');
ok(seen.init.cf && seen.init.cf.cacheTtl === 86400, '번호 주소는 오래 캐시');
ok(r.status === 200 && (await r.text()) === '{"x":1}', '본문 그대로');
ok(r.headers.get('x-ecom-src') === `repo@${SHA.slice(0, 7)}`, 'x-ecom-src = repo@번호');
ok(r.headers.get('content-type').startsWith('application/json') && r.headers.get('etag') === '"e1"', 'json 머리 · etag');
ok(!calls.some(u => u.includes('github.io')), '원본은 안 부른다');

// ④ 20초 안의 다음 요청은 번호를 다시 묻지 않는다 · 같은 etag 면 304
calls = []; r = await get('/data.json', 'GET', { 'if-none-match': '"e1"' });
ok(!calls.some(u => u.includes('/info/refs')), '번호 재사용(20초)');
ok(r.status === 304 && (await r.text()) === '', 'if-none-match 일치 → 304');
r = await get('/data.json', 'HEAD');
ok(r.status === 200 && (await r.text()) === '', 'HEAD → 본문 없음');

// ④-2 번호 묵음은 메모 + 캐시를 합쳐 20초 상한 — 캐시에서 이은 번호는 '받은 시각'을 그대로 이어 간다(now 로 다시 찍지 않음)
{
  const realNow = Date.now; const T0 = realNow.call(Date) + 60000;
  const store = new Map();
  globalThis.caches = { default: { match: async k => store.get(k.url)?.clone(), put: async (k, res) => { store.set(k.url, res); } } };
  Date.now = () => T0;                                  // 메모는 ④ 로 이미 만료(T0 는 60초 뒤)
  calls = []; await get('/data.json');
  ok(calls.some(u => u.includes('/info/refs')), '메모 만료 · 캐시 비어 있음 → 번호 조회');
  Date.now = () => T0 + 5000; calls = []; await get('/data.json');
  ok(!calls.some(u => u.includes('/info/refs')), '5초 뒤 → 메모로');
  Date.now = () => T0 + 19000; calls = []; await get('/data.json');
  ok(!calls.some(u => u.includes('/info/refs')), '19초 뒤 → 아직 재사용');
  Date.now = () => T0 + 21000; calls = []; await get('/data.json');
  ok(calls.some(u => u.includes('/info/refs')), '21초 뒤 → 다시 조회(캐시가 남아 있어도 최대 20초)');
  Date.now = () => T0 + 41000; store.clear(); store.set('https://ecom-terminal.internal/head-sha', new Response(SHA, { headers: { 'x-sha-at': String(T0 + 21000 - 0) } }));
  calls = []; await get('/data.json');                  // 새 isolate 가정: 메모는 만료, 캐시에 20초 된 번호
  ok(calls.some(u => u.includes('/info/refs')), '캐시의 번호가 20초 넘음 → 조회(두 겹으로 40초 묵지 않음)');
  Date.now = realNow; delete globalThis.caches;
}

// ⑤ 허용 목록 밖은 저장소로 안 간다
calls = []; await get('/alerts_config.json');
ok(calls.length === 1 && calls[0] === 'https://0101-commits.github.io/economic-site/alerts_config.json', 'alerts_config.json 은 원본(404)으로만');

// ②' R2 사본 — 저장소가 실패하거나 느릴 때만, 사본이 없으면 종전 차례 그대로
{
  const asked = [];
  const bucket = has => ({ get: async k => { asked.push(k); return has ? { body: '{"r2":1}', httpEtag: '"r"' } : null; } });
  const via = (has, headers = {}) => worker.fetch(new Request('https://ecom-terminal.pages.dev/bundles/home.json', { headers }), { DATA_COPY: bucket(has) });
  rawRes = () => new Response('', { status: 503 });
  r = await via(true);
  ok((await r.text()) === '{"r2":1}' && r.headers.get('x-ecom-src').startsWith('r2 ('), '저장소 실패 → R2 사본');
  ok(asked[0] === 'bundles/home.json', 'R2 열쇠 = 앞 빗금 뺀 경로');
  ok((await via(true, { 'if-none-match': '"r"' })).status === 304, 'R2 etag 같으면 304');
  r = await via(false);
  ok(r.headers.get('x-ecom-src').startsWith('pages ('), '사본에 없으면 다음 차례');
  rawRes = () => new Promise(res => setTimeout(res, SLOW_MS + 400, new Response('{"x":1}', { status: 200 })));
  r = await via(true);
  ok((await r.text()) === '{"r2":1}', '저장소가 느리면 R2 사본');
  r = await via(false);
  ok((await r.text()) === '{"x":1}', '느려도 사본이 없으면 저장소 답을 기다린다');
  r = await worker.fetch(new Request('https://ecom-terminal.pages.dev/events/latest.json'), { DATA_COPY: bucket(true) });
  ok((await r.text()) === '{"x":1}', '다른 런도 쓰는 파일은 느려도 저장소 답을 기다린다');
  rawRes = () => new Response('{"x":1}', { status: 200 });
  asked.length = 0; r = await via(true);
  ok((await r.text()) === '{"x":1}' && asked.length === 0, '저장소가 제때 답하면 R2 를 안 읽는다');
}

process.exit(fail ? 1 : 0);
