// POST /portfolio 보존 규칙 검사 — 공개 파일과 KV 는 가짜(fetch 가로채기).
// 실행: node cloudflare-worker/test_portfolio.mjs
//   ① 보유 암호문만 온 요청 → 보유 칸에만 쓴다(committed:false)
//   ② 관심종목과 알림 설정 → KV portfolio:config 에만 쓴다. 온 것만 바꾸고 나머지는 저장본(처음엔 공개 파일)을 잇는다. GitHub 에는 쓰지 않는다
//   ③ 알림 조건 → KV portfolio:alerts 에만 쓴다. 저장본을 못 읽으면 덮지 않는다
//   ⑤ 수집 작업이 받아 가는 길 → 읽기 열쇠로만, 관심종목과 알림 설정만
//   ④ 보유 암호문을 덮을 때 덮기 전 판을 portfolio:encHoldings:prev:<한국 날짜> 에 그날 첫 판만 남김(30일, B5)
import worker from './worker.js';
import { createHash } from 'crypto';

const sha = s => createHash('sha256').update(s).digest('hex');
const kv = new Map();
const kvOpts = new Map();
const KV = { get: async (k, t) => { const v = kv.get(k); return v == null ? null : (t === 'json' ? JSON.parse(v) : v); },
             put: async (k, v, o) => { kv.set(k, v); kvOpts.set(k, o); } };
const env = { ALERTS_SYNC_KEY: 'fake-secret-for-test', ECON_PORTFOLIO: KV, PUSH_READ_KEY: 'fake-read-key',
              AI_LIMITER: { limit: async () => ({ success: true }) } };
const KEY = sha('fake-secret-for-test');

// 공개 파일(처음 한 번만 읽는다) = 관심 1종목 · 전역 ON. 저장소에 쓰려는 요청이 오면 센다
const prev = { version: 1, updatedAt: '2026-10-01T00:00:00Z', settings: { enabled: true, defaultLimit: 'daily' }, alerts: [],
               tracking: { groups: [{ id: 'g_default', name: '관심' }], items: [{ symbol: '005930', name: '삼성전자', market: 'KR', secType: 'stock', group: 'g_default' }] } };
let file = () => new Response(JSON.stringify(prev), { status: 200 });
let api = 0, raws = 0;
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  if (u.startsWith('https://api.github.com/')) { api++; return new Response('{}', { status: 200 }); }
  if (u === 'https://raw.githubusercontent.com/0101-commits/economic-site/main/alerts_config.json') { raws++; return file(); }
  return realFetch(url, init);
};
const saved = () => JSON.parse(kv.get('portfolio:config') || 'null');

const post = async body => {
  const r = await worker.fetch(new Request('https://w.test/portfolio', {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ keyHash: KEY, ...body }),
  }), env, { waitUntil() {} });
  return { status: r.status, j: await r.json() };
};

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`);
  if (!ok) fails++;
};

const enc = { alg: 'AES-256-GCM', kdf: 'PBKDF2-SHA256', iter: 600000, salt: 'c2FsdA==', iv: 'aXZpdml2aXZpdg==', ciphertext: 'Y2lwaGVy' };

console.log('① 보유 암호문만');
let r = await post({ encHoldings: enc });
check('200', r.status, 200);
check('committed:false', r.j.committed, false);
check('관심종목 칸은 그대로(없음)', saved(), null);
check('KV 에 저장됨', !!kv.get('portfolio:encHoldings'), true);
check('처음 올림엔 이전 판 없음', [...kv.keys()].some(k => k.startsWith('portfolio:encHoldings:prev')), false);

const get = async (headers = { 'X-Sync-Key-Hash': KEY }) => {
  const x = await worker.fetch(new Request('https://w.test/portfolio', { headers }), env, { waitUntil() {} });
  return { status: x.status, j: await x.json() };
};
console.log('② 관심종목과 알림 설정은 KV 에');
let g = await get();
check('아직 저장한 적 없음 → 공개 파일의 것을 보여 줌', [g.status, g.j.tracking.items.length, g.j.settings.enabled, saved()], [200, 1, true, null]);
file = () => new Response('x', { status: 503 });
r = await post({ settings: { enabled: false, defaultLimit: 'daily' } });
check('저장본도 파일도 못 읽으면 저장하지 않음(덮으면 관심종목을 잃는다)', [r.status, saved()], [502, null]);
g = await get();
check('읽기도 실패로 알림', [g.status, g.j.error], [502, 'github_read_failed']);
file = () => new Response(JSON.stringify(prev), { status: 200 });
r = await post({ settings: { enabled: false, defaultLimit: 'daily' } });
check('설정만 옴 → 설정은 새 값, 관심종목은 파일의 것', [r.status, r.j.trackingCount, saved().settings.enabled, saved().tracking.items.map(x => x.symbol)], [200, 1, false, ['005930']]);
check('저장본 모양은 파일과 같음(수집 작업이 그대로 옮긴다)', [Object.keys(saved()), saved().alerts], [Object.keys(prev).filter(k => k !== 'tracking').concat('tracking'), []]);
file = () => { throw new Error('저장한 뒤에는 파일을 읽지 않는다'); };
raws = 0;
r = await post({ tracking: { groups: prev.tracking.groups, items: [...prev.tracking.items, { symbol: '000660', name: 'SK하이닉스', market: 'KR', secType: 'stock', group: 'g_default' }] } });
check('관심종목만 옴 → 설정(OFF)은 그대로', [r.status, r.j.trackingCount, saved().settings.enabled], [200, 2, false]);
g = await get();
check('읽기는 KV 에서', [g.j.tracking.items.length, g.j.settings.enabled, raws], [2, false, 0]);

console.log('③ 조건은 KV 에만');
r = await post({ alerts: [{ id: 'a1', type: 'price_above', symbol: '^KS11', name: 'KOSPI', market: 'KR', value: 2900, enabled: true }] });
const was = kv.get('portfolio:config');
check('조건만 옴 → 관심종목 칸은 안 씀', [r.j.committed, r.j.count, JSON.parse(kv.get('portfolio:alerts')).map(x => x.name), saved().alerts], [false, 1, ['KOSPI'], []]);
g = await get();
check('읽기는 조건도 함께', g.j.alerts.map(x => x.name), ['KOSPI']);
r = await post({ settings: { enabled: true } });
check('설정만 옴 → 조건은 그대로', [r.j.count, JSON.parse(kv.get('portfolio:alerts')).length], [1, 1]);
r = await post({ alerts: [] });
check('빈 목록이 오면 비움', [r.j.count, kv.get('portfolio:alerts')], [0, '[]']);
kv.set('portfolio:config', was);
const goodPut = KV.put, goodGet = KV.get;
KV.put = async () => { throw new Error('kv'); };
r = await post({ settings: { enabled: true } });
check('KV 에 못 쓰면 실패로 알림', [r.status, r.j.error, kv.get('portfolio:config')], [502, 'kv_write_failed', was]);
KV.put = goodPut;
KV.get = async (k, t) => { if (k === 'portfolio:config') throw new Error('kv'); return goodGet.call(KV, k, t); };
r = await post({ settings: { enabled: true } });
g = await get();
check('KV 를 못 읽으면 옛 값으로 덮지 않음', [r.status, g.status, kv.get('portfolio:config')], [502, 502, was]);
KV.get = goodGet;
check('저장소에 쓰려는 요청 0번', api, 0);

console.log('④ 보유 덮어쓰기 → 날짜별 이전 판(그날 첫 판만)');
const realNow = Date.now;
Date.now = () => Date.parse('2026-10-07T15:30:00Z');   // 한국 10/8 00:30 — 날짜는 한국 기준
const DAY1 = 'portfolio:encHoldings:prev:2026-10-08';
const first = kv.get('portfolio:encHoldings');
const enc2 = { ...enc, iv: 'aXZpdml2aXZpdjI=', ciphertext: 'Y2lwaGVyMg==' };
r = await post({ encHoldings: enc2 });
check('200', r.status, 200);
check('그날 이전 판 = 덮기 전 값', kv.get(DAY1), first);
check('이전 판 30일 뒤 사라짐', kvOpts.get(DAY1), { expirationTtl: 30 * 86400 });
check('지금 판 = 새 값', JSON.parse(kv.get('portfolio:encHoldings')).ciphertext, 'Y2lwaGVyMg==');
const enc3 = { ...enc, iv: 'aXZpdml2aXZpdjM=', ciphertext: 'Y2lwaGVyMw==' };
r = await post({ encHoldings: enc3 });
check('같은 날 두 번째 덮기 → 그날 첫 판 그대로(좋은 판을 밀어내지 못함)', [r.status, kv.get(DAY1)], [200, first]);
r = await post({ keyHash: sha('x'), encHoldings: enc });
check('틀린 키 → 401 · 이전 판 그대로', [r.status, kv.get(DAY1)], [401, first]);
Date.now = () => Date.parse('2026-10-08T15:30:00Z');
const before = kv.get('portfolio:encHoldings');
r = await post({ encHoldings: enc2 });
check('다음 날엔 새 칸에 그날 첫 판', [kv.get('portfolio:encHoldings:prev:2026-10-09'), kv.get(DAY1)], [before, first]);
Date.now = realNow;

console.log('⑤ 수집 작업이 받아 가는 길');
const read = (k) => get({ 'X-Push-Read-Key': k });
g = await read('fake-read-key');
check('관심종목과 알림 설정만(조건 · 보유 없음)', [g.status, Object.keys(g.j), JSON.stringify(g.j.config) === was], [200, ['ok', 'config'], true]);
g = await read('wrong');
check('틀린 열쇠 → 401', [g.status, g.j.config], [401, undefined]);
g = await get({});
check('열쇠 없음 → 401', g.status, 401);
kv.delete('portfolio:config');
g = await read('fake-read-key');
check('저장한 적 없음 → 빈 값(공개 파일을 되돌려 주지 않는다)', [g.status, g.j.config], [200, null]);
KV.get = async (k, t) => { if (k === 'portfolio:config') throw new Error('kv'); return goodGet.call(KV, k, t); };
g = await read('fake-read-key');
check('KV 를 못 읽음 → 503', g.status, 503);
KV.get = goodGet;

globalThis.fetch = realFetch;
console.log(fails ? `\n실패 ${fails}건` : '\n전부 통과');
process.exit(fails ? 1 : 0);
