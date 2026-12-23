// POST /portfolio 보존 규칙 검사 — GitHub 파일 API 는 가짜(fetch 가로채기), KV 도 가짜.
// 실행: node cloudflare-worker/test_portfolio.mjs
//   ① 보유 암호문만 온 요청 → KV 에만 쓰고 GitHub 커밋 0회(committed:false)
//   ② alerts 미동봉 + settings 동봉 → 파일에 남은 조건은 KV 로 옮기고 파일에는 빈 목록으로 커밋(조건은 공개하지 않는다)
//   ③ alerts 동봉 → KV 에만 쓰고 커밋하지 않음 · GET 은 KV 의 조건 · KV 에서 읽힌 뒤에만 파일을 비움
//   ④ 보유 암호문을 덮을 때 덮기 전 판을 portfolio:encHoldings:prev:<한국 날짜> 에 그날 첫 판만 남김(30일, B5)
import worker from './worker.js';
import { createHash } from 'crypto';

const sha = s => createHash('sha256').update(s).digest('hex');
const kv = new Map();
const kvOpts = new Map();
const KV = { get: async (k, t) => { const v = kv.get(k); return v == null ? null : (t === 'json' ? JSON.parse(v) : v); },
             put: async (k, v, o) => { kv.set(k, v); kvOpts.set(k, o); } };
const env = { ALERTS_SYNC_KEY: 'fake-secret-for-test', ECON_PORTFOLIO: KV, GH_DISPATCH_TOKEN: 'fake-token',
              AI_LIMITER: { limit: async () => ({ success: true }) } };
const KEY = sha('fake-secret-for-test');

// 가짜 GitHub: 현재 파일 = 알림 1개(KOSPI 2,900 이상)·관심 1종목·전역 ON
const prev = { version: 1, updatedAt: '2026-10-01T00:00:00Z', settings: { enabled: true, frequency: 'daily' },
               alerts: [{ id: 'a1', type: 'price_above', symbol: '^KS11', name: 'KOSPI', market: 'KR', value: 2900, enabled: true }],
               tracking: { items: [{ symbol: '005930', name: '삼성전자', market: 'KR' }] } };
const b64 = s => Buffer.from(s, 'utf8').toString('base64');
const puts = [];
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  if (u.startsWith('https://api.github.com/repos/') && u.includes('/contents/')) {
    if ((init.method || 'GET') === 'GET') return new Response(JSON.stringify({ sha: 'abc', content: b64(JSON.stringify(prev)) }), { status: 200 });
    puts.push(JSON.parse(init.body));
    return new Response(JSON.stringify({ content: { sha: 'def' } }), { status: 200 });
  }
  return realFetch(url, init);
};

const post = async body => {
  const r = await worker.fetch(new Request('https://w.test/portfolio', {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ keyHash: KEY, ...body }),
  }), env, { waitUntil() {} });
  return { status: r.status, j: await r.json() };
};
const decodePut = p => JSON.parse(Buffer.from(p.content, 'base64').toString('utf8'));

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
check('GitHub PUT 0회', puts.length, 0);
check('KV 에 저장됨', !!kv.get('portfolio:encHoldings'), true);
check('처음 올림엔 이전 판 없음', [...kv.keys()].some(k => k.startsWith('portfolio:encHoldings:prev')), false);

console.log('② alerts 미동봉 + settings 동봉');
r = await post({ settings: { enabled: false, frequency: 'daily' } });
check('200', r.status, 200);
check('PUT 1회', puts.length, 1);
let cfg = decodePut(puts[0]);
check('파일에는 조건 없음', cfg.alerts, []);
check('조건은 KV 로(1개·KOSPI)', JSON.parse(kv.get('portfolio:alerts')).map(a => a.name), ['KOSPI']);
check('커밋 글에 조건 수 없음', /알림/.test(puts[0].message), false);
check('기존 tracking 보존', cfg.tracking && cfg.tracking.items.length, 1);
check('settings 는 새 값(OFF)', cfg.settings.enabled, false);

console.log('③ 조건은 KV 에만');
r = await post({ alerts: [] });
check('커밋 없음 · KV 비움', [r.j.count, puts.length, kv.get('portfolio:alerts')], [0, 1, '[]']);
const jobs = [];
const get = async () => {
  const x = await worker.fetch(new Request('https://w.test/portfolio', { headers: { 'X-Sync-Key-Hash': KEY } }), env, { waitUntil: p => jobs.push(p) });
  const j = await x.json(); await Promise.all(jobs.splice(0)); return j;
};
kv.delete('portfolio:alerts');
let g = await get();
check('첫 읽기 — KV 에 넣기만, 파일은 그대로', [g.alerts.length, JSON.parse(kv.get('portfolio:alerts')).length, puts.length], [1, 1, 1]);
g = await get();
cfg = decodePut(puts[1]);
check('다음 읽기 — 파일을 비우고 나머지는 그대로', [g.alerts.length, puts.length, cfg.alerts, cfg.tracking.items.length, cfg.settings.enabled], [1, 2, [], 1, true]);
const goodPut = KV.put;
KV.put = async () => { throw new Error('kv'); };
kv.delete('portfolio:alerts');
r = await post({ settings: { enabled: true } });
check('KV 에 못 넣으면 파일을 비우지 않음', [r.status, puts.length], [502, 2]);
g = await get();
check('KV 가 막혀도 읽기는 파일로', [g.alerts.length, puts.length], [1, 2]);
KV.put = goodPut;
const goodGet = KV.get;
kv.set('portfolio:alerts', '[]');
KV.get = async (k, t) => { if (k === 'portfolio:alerts') throw new Error('kv'); return goodGet.call(KV, k, t); };
g = await get();
r = await post({ settings: { enabled: true } });
check('KV 를 못 읽으면 옛 값으로 덮지도 파일을 비우지도 않음', [g.alerts.length, kv.get('portfolio:alerts'), r.status, puts.length], [1, '[]', 502, 2]);
KV.get = goodGet;
kv.delete('portfolio:alerts');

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

globalThis.fetch = realFetch;
console.log(fails ? `\n실패 ${fails}건` : '\n전부 통과');
process.exit(fails ? 1 : 0);
