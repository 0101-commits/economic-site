// /screen-error 자가 점검 — 화면 이름과 횟수만 센다 · 우리 화면에서 온 것만 받는다 · 하루 쓰기 상한 · 감시가 읽는 모양.
//
// 실행: node cloudflare-worker/test_screen_error.mjs
import fs from 'node:fs';
import worker, { LiveHub } from './worker.js';

const SITE = 'https://ecom-terminal.pages.dev';
const store = new Map(), puts = [];                      // 세는 곳(LiveHub)의 저장 칸과 쓴 기록
const hub = new LiveHub({ storage: { get: async (k) => structuredClone(store.get(k)), put: async (k, v) => { puts.push(k); store.set(k, structuredClone(v)); } } }, {});
const LIVE = { idFromName: (n) => n, get: (id) => ({ fetch: (u, i) => (id === 'main' ? hub : null).fetch(new Request(u, i)) }) };
const kvPuts = [], ECON_PORTFOLIO = { get: async () => null, put: async (k) => { kvPuts.push(k); } };
const pass = { limit: async () => ({ success: true }) };
const env = { LIVE, ECON_PORTFOLIO, ERR_LIMITER: pass, PROXY_LIMITER: pass };
const post = (body, { origin = SITE, e = env } = {}) => worker.fetch(new Request('https://w.test/screen-error', {
  method: 'POST', body: typeof body === 'string' ? body : JSON.stringify(body), headers: { 'content-type': 'text/plain', ...(origin ? { Origin: origin } : {}) },
}), e, { waitUntil() {} });
const read = async () => { const r = await worker.fetch(new Request('https://w.test/screen-error'), env, { waitUntil() {} }); return { r, j: await r.json() }; };

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { console.log(`  OK   ${label}`); return; }
  fails++;
  console.log(`  FAIL ${label}: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`);
};

const realNow = Date.now;
let now = Date.parse('2026-12-29T07:14:00Z');            // 16:14 KST
Date.now = () => now;

console.log('받지 않는 것');
check('출처 없음 → 403', (await post({ s: '/' }, { origin: null })).status, 403);
check('다른 사이트 → 403', (await post({ s: '/' }, { origin: 'https://evil.test' })).status, 403);
check('개발 화면(localhost) → 403', (await post({ s: '/' }, { origin: 'http://127.0.0.1:5173' })).status, 403);
check('목록에 없는 이름 → 400', (await post({ s: '/market?a=kr&code=005930' })).status, 400);
check('객체 기본 이름 → 400', (await post({ s: 'constructor' })).status, 400);
check('JSON 이 아님 → 400', (await post('x')).status, 400);
check('긴 본문 → 거절', [400, 413].includes((await post({ s: '/', m: 'x'.repeat(5000) })).status), true);
check('횟수 제한에 걸림 → 429', (await post({ s: '/' }, { e: { ...env, ERR_LIMITER: { limit: async () => ({ success: false }) } } })).status, 429);
check('횟수 제한 설정이 없음 → 503', (await post({ s: '/' }, { e: { LIVE } })).status, 503);
check('거절한 것은 적지 않는다', puts.length, 0);
check('세는 곳이 없음 → 503', (await post({ s: '/' }, { e: { ...env, LIVE: undefined } })).status, 503);

console.log('세기');
const first = await post({ s: '/market?a=kr', message: 'Rendered more hooks', uid: 'u1', code: '005930' });
check('받음 → 204', first.status, 204);
check('응답은 우리 화면에만', first.headers.get('access-control-allow-origin'), SITE);
now += 60e3;
await post({ s: '/market?a=kr' });
await post({ s: '그 밖' });
check('이름 · 횟수 · 시각만 적는다', store.get('screrr')['2026-12-29'], {
  '/market?a=kr': [2, '2026-12-29T07:14:00.000Z', '2026-12-29T07:15:00.000Z'], '그 밖': [1, '2026-12-29T07:15:00.000Z', '2026-12-29T07:15:00.000Z'],
});

console.log('읽기(감시)');
now = Date.parse('2026-12-29T15:30:00Z');                // 12-30 00:30 KST — 날이 바뀌어도 어제 것이 보인다
await post({ s: '/my' });
const { r, j } = await read();
check('어제 · 오늘', Object.keys(j.days), ['2026-12-29', '2026-12-30']);
check('화면 이름을 함께 준다', j.days['2026-12-29'][0], { s: '/market?a=kr', name: '시장 · 국내', n: 2, first: '2026-12-29T07:14:00.000Z', last: '2026-12-29T07:15:00.000Z' });
check('오늘 것', j.days['2026-12-30'].map(x => [x.name, x.n]), [['내 자산', 1]]);
check('담아 두지 않는다', r.headers.get('cache-control'), 'no-store');
const same = puts.length; await read();
check('읽기만 하면 적지 않는다', puts.length, same);
now += 86400e3; await read();
check('어제 것보다 오래된 것은 지운다', Object.keys(store.get('screrr')), ['2026-12-30', '2026-12-31']);

console.log('하루 쓰기 상한');
const before = puts.length, region = () => ({ ...env, ECON_PORTFOLIO: { ...ECON_PORTFOLIO } });   // KV 는 지역마다 늦게 보인다 = 여기서는 늘 비어 보인다
for (let i = 0; i < 9; i++) check(`${i + 1}번째도 받는다`, (await post({ s: '/' }, { e: region() })).status, 204);
check('여러 지역에서 와도 한 화면은 다섯 번까지만 적는다', [puts.length - before, store.get('screrr')['2026-12-31']['/'][0]], [5, 5]);
await post({ s: '/my' });
check('한 화면이 몫을 다 써도 다른 화면 오류는 적는다', puts.length, before + 6);
check('KV 에는 적지 않는다(쓰기 몫을 보유 저장과 나눠 쓴다)', kvPuts, []);

console.log('화면 목록 = app/src/lib/usage.ts SCREENS');
const src = fs.readFileSync(new URL('../app/src/lib/usage.ts', import.meta.url), 'utf8');
const list = [.../SCREENS[^=]*= \[([\s\S]*?)\n\]/.exec(src)[1].matchAll(/\['([^']+)', '([^']+)'\]/g)].map(m => [m[1], m[2]]);
check('목록을 읽었다', list.length >= 15, true);
store.clear();
for (const [s] of list) await post({ s });
check('이름이 모두 같다', (await read()).j.days['2026-12-31'].map(x => [x.s, x.name]), list);

Date.now = realNow;
console.log(fails ? `\n실패 ${fails}건` : '\n전부 통과');
process.exit(fails ? 1 : 0);
