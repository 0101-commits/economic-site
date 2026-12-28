// /prefs 설정 DO(PrefsHub · 데이터 신선도 6단계) 자가 점검 — 판 번호 · 409 + 지금 문서 · KV 거울은 바뀐 것만 · 날짜별 이전 판 30일 ·
// 판 확인(?v=1) 제한기 분리 · 키 대입 막기 · 인증은 그대로(legacy · 마스터 · 멤버 공간) · 공간 → DO 이름은 인증된 공간만 ·
// 키 바꾸기 · 사람 표 이전이 새 공간 DO 에 옮김 · 사람 지우기가 DO 도 지움 · 거울 실패 → alarm 다시 쓰기 · 발송기 읽기는 KV 거울 그대로.
// 가짜 KV · 가짜 DO 저장소 · 가짜 시계만 쓴다(바깥을 부르지 않는다).
//
// 실행: node cloudflare-worker/test_prefs_hub.mjs
import worker, { PrefsHub } from './worker.js';
import { PrefsHub as PrefsHubBase, ifMatchOk, kstDay } from './prefs.js';
import { createUser, normalizeEntryKey, _clearUserCache } from './users.js';
import { createHash } from 'crypto';

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`);
  if (!ok) fails++;
};
const sha = s => createHash('sha256').update(s).digest('hex');

// ── 가짜 시계 ─────────────────────────────
const realNow = Date.now;
let clock = Date.parse('2026-12-03T03:00:00Z');   // 12-03 12:00 KST
Date.now = () => clock;
const DAY = 86_400_000;

// ── 가짜 KV(쓰기 수 · 실패 스위치) ─────────────
const kv = new Map();
let kvPuts = 0, kvFail = false;
const hidden = new Set();   // 다른 지역이라 아직 안 보이는 KV 키
const KV = {
  get: async (k, t) => { const v = hidden.has(k) ? null : kv.get(k); return v == null ? null : (t === 'json' ? JSON.parse(v) : v); },
  put: async (k, v) => { if (kvFail) throw new Error('kv down'); kvPuts++; kv.set(k, v); },
  delete: async k => { kv.delete(k); },
};

// ── 가짜 DO 저장소 · 이름공간 ─────────────
function fakeState() {
  const data = new Map();
  const st = { data, rowWrites: 0, alarm: null };
  st.storage = {
    get: async k => (data.has(k) ? structuredClone(data.get(k)) : undefined),
    put: async (k, v) => {
      if (typeof k === 'object') { for (const [kk, vv] of Object.entries(k)) { data.set(kk, structuredClone(vv)); st.rowWrites++; } return; }
      data.set(k, structuredClone(v)); st.rowWrites++;
    },
    delete: async k => { for (const x of Array.isArray(k) ? k : [k]) { data.delete(x); st.rowWrites++; } },
    deleteAll: async () => { data.clear(); },
    list: async ({ prefix }) => new Map([...data].filter(([k]) => k.startsWith(prefix)).sort(([a], [b]) => (a < b ? -1 : 1))),
    getAlarm: async () => st.alarm,
    setAlarm: async t => { st.alarm = t; },
    deleteAlarm: async () => { st.alarm = null; },
  };
  st.blockConcurrencyWhile = fn => fn();
  return st;
}
const hubs = new Map();     // 이름 → { st, hub }
const names = [];           // idFromName 에 들어온 이름(공간 → DO 이름 감시)
let doDown = false;
const ns = env => ({
  idFromName: n => { names.push(n); return n; },
  get: id => ({
    fetch: async (u, init) => {
      if (doDown) throw new Error('do down');
      if (!hubs.has(id)) { const st = fakeState(); hubs.set(id, { st, hub: new PrefsHub(st, env) }); }
      return hubs.get(id).hub.fetch(new Request(u, init));
    },
  }),
});

// ── 제한기(센다) ──────────────────────────
const lim = () => { const l = { n: 0, ok: true, limit: async () => { l.n++; return { success: l.ok }; } }; return l; };
const AI = lim(), PL = lim(), UL = lim();
const env = {
  ALERTS_SYNC_KEY: 'fake-secret-for-test', ECON_PORTFOLIO: KV, PUSH_READ_KEY: 'fake-push-read-key',
  AI_LIMITER: AI, PREFS_LIMITER: PL, USER_LIMITER: UL, VAPID_PUBLIC_KEY: 'BFakePublicKeyForTestOnly',
};
env.PREFS = ns(env);
const KEY = sha('fake-secret-for-test');
const h16 = KEY.slice(0, 16);

const call = async (method, path, { hash = KEY, body, headers = {}, e = env } = {}) => {
  const h = { ...headers };
  if (hash) h['X-Sync-Key-Hash'] = hash;
  if (body !== undefined) h['content-type'] = 'application/json';
  const r = await worker.fetch(new Request('https://w.test' + path, {
    method, headers: h, body: body !== undefined ? JSON.stringify(body) : undefined,
  }), e, { waitUntil() {} });
  let j = null;
  try { j = await r.clone().json(); } catch (_) {}
  return { status: r.status, j, h: r.headers };
};
const W = ids => ids.map(id => ({ id, kind: /^\d/.test(id) ? 'stock' : 'indicator', addedAt: null }));
const today = () => kstDay(clock);

// ─────────────────────────────────────────────────────────────
console.log('If-Match 비교(prefs.js ifMatchOk)');
check('빈 값 · null = 저장본 없음', [ifMatchOk('', 0, null), ifMatchOk('null', 0, null), ifMatchOk('null', 1, 'x')], [true, true, false]);
check('숫자 = 판 번호', [ifMatchOk('3', 3, 'x'), ifMatchOk('"3"', 3, 'x'), ifMatchOk('2', 3, 'x')], [true, true, false]);
check('그 밖 = updatedAt(옛 화면)', [ifMatchOk('2026-12-01T00:00:00.000Z', 3, '2026-12-01T00:00:00.000Z'), ifMatchOk('*', 3, 'x')], [true, false]);

console.log('처음 열 때 KV 저장본을 한 번 읽어 온다(이전)');
const old = { v: 2, updatedAt: '2026-11-30T00:00:00.000Z', watch: W(['005930']), alerts: [], settings: { theme: 'system' }, scenarios: [] };
kv.set('prefs:' + h16, JSON.stringify(old));
let r = await call('GET', '/prefs');
check('GET → 옛 KV 문서 + 판 1', [r.status, r.j.updatedAt, r.j.watch.length, r.j.version], [200, old.updatedAt, 1, 1]);
check('처음 본 날이라 lastActiveDay 없음', r.j.lastActiveDay, null);
check('읽기는 KV 를 쓰지 않는다', kvPuts, 0);
check('DO 이름 = 인증된 legacy 공간', names.at(-1), 'prefs:' + h16);
kv.set('prefs:' + h16, JSON.stringify({ ...old, watch: [] }));   // 이전 뒤 KV 를 직접 고쳐도
check('이전 뒤에는 KV 를 다시 믿지 않는다', (await call('GET', '/prefs')).j.watch.length, 1);
kv.set('prefs:' + h16, JSON.stringify(old));

console.log('판 확인 GET /prefs?v=1');
r = await call('GET', '/prefs?v=1');
check('판 · 시각 · 마지막 접속일만', r.j, { version: 1, updatedAt: old.updatedAt, lastActiveDay: today() });
check('100바이트 안팎', JSON.stringify(r.j).length < 120, true);
check('no-store · 출처 제한 CORS', [r.h.get('cache-control'), r.h.get('access-control-allow-origin')], ['no-store', null]);
const hub0 = hubs.get('prefs:' + h16);
const rows0 = hub0.st.rowWrites;
for (let i = 0; i < 5; i++) await call('GET', '/prefs?v=1');
check('같은 날 판 확인은 DO 저장소를 쓰지 않는다(마지막 접속일 하루 한 번)', hub0.st.rowWrites - rows0, 0);

console.log('PUT — 판 번호 · 409 · 거울');
r = await call('PUT', '/prefs', { body: { watch: W(['005930', 'kospi']) }, headers: { 'If-Match': '1' } });
check('맞는 판 → 200 · 판 2', [r.status, r.j.version, r.j.watch.length], [200, 2, 2]);
const v2At = r.j.updatedAt;
check('KV 거울 1번 · 옛 모양(판 번호 · 접속일 칸 없음)', [kvPuts, Object.keys(JSON.parse(kv.get('prefs:' + h16)))], [1, ['v', 'updatedAt', 'watch', 'alerts', 'settings', 'scenarios']]);
check('거울 = DO 문서', JSON.parse(kv.get('prefs:' + h16)).updatedAt, v2At);
check('바뀐 저장은 거울 안전망 alarm 을 먼저 건다(저장 뒤 KV 쓰기 전 재시작 대비)', typeof hub0.st.alarm === 'number' && hub0.st.alarm > Date.now(), true);
r = await call('PUT', '/prefs', { body: { watch: W(['000660']) }, headers: { 'If-Match': '1' } });
check('낡은 판 → 409 + 지금 문서 · 판', [r.status, r.j.error, r.j.version, r.j.updatedAt, r.j.doc.version, r.j.doc.watch.length], [409, 'conflict', 2, v2At, 2, 2]);
check('409 는 KV 를 쓰지 않는다', kvPuts, 1);
r = await call('PUT', '/prefs', { body: { watch: W(['005930', 'kospi']) }, headers: { 'If-Match': v2At } });
check('옛 화면(If-Match = updatedAt) 도 통과 · 판 3', [r.status, r.j.version], [200, 3]);
check('내용이 같으면 판 · 시각은 올라도 KV 는 안 쓴다', [r.j.updatedAt > v2At, kvPuts], [true, 1]);
r = await call('PUT', '/prefs', { body: { watch: W(['005930']) } });
check('If-Match 없으면 덮어씀 · 거울 2번', [r.status, r.j.version, kvPuts], [200, 4, 2]);
r = await call('PUT', '/prefs', { body: { watch: W(['005930']), avgPrice: 1 } });
check('보유 이름은 DO 앞에서 400', [r.status, r.j.error], [400, 'tier2_field_rejected']);
check('본문 32KB 넘음 413', (await call('PUT', '/prefs', { body: { scenarios: [{ name: 'x', inputs: { s: 'a'.repeat(40000) } }] } })).status, 413);

console.log('동시 저장 — 같은 판으로 둘이 보내면 하나만');
const cur = (await call('GET', '/prefs?v=1')).j.version;
const [p1, p2] = await Promise.all([
  call('PUT', '/prefs', { body: { watch: W(['kospi']) }, headers: { 'If-Match': String(cur) } }),
  call('PUT', '/prefs', { body: { watch: W(['kosdaq']) }, headers: { 'If-Match': String(cur) } }),
]);
check('200 하나 · 409 하나', [p1.status, p2.status].sort(), [200, 409]);
const winner = p1.status === 200 ? p1 : p2, loser = p1.status === 200 ? p2 : p1;
check('진 쪽은 이긴 문서를 받는다', loser.j.doc.watch[0].id, winner.j.watch[0].id);
check('저장본 = 이긴 쪽', JSON.parse(kv.get('prefs:' + h16)).watch[0].id, winner.j.watch[0].id);

console.log('관심 그룹 — 칸이 없으면 저장본 그룹을 잇는다(worker.js _sanitizeGroups)');
r = await call('PUT', '/prefs', { body: { watch: W(['005930', '000660']), watchGroups: [{ name: '반도체', ids: ['005930', '000660'] }] } });
r = await call('PUT', '/prefs', { body: { watch: W(['005930']) } });
check('칸 없는 본문 → 관심 안의 id 만 이음', r.j.watchGroups, [{ name: '반도체', ids: ['005930'] }]);

console.log('이전 판 — 그날 첫 덮기만 · 30일');
const st0 = hub0.st;
const prevKeys = () => [...st0.data.keys()].filter(k => k.startsWith('prev:')).sort();
check('오늘 이전 판 하나', prevKeys(), ['prev:' + today()]);
check('그날 첫 덮기 직전 판(KV 에서 읽어 온 판 1)', st0.data.get('prev:' + today()).version, 1);
const day0 = today();
for (let i = 1; i <= 33; i++) {
  clock += DAY;
  _clearUserCache();
  await call('PUT', '/prefs', { body: { watch: W(['005930', i % 2 ? 'kospi' : 'kosdaq']) } });
  if (i === 1) check('다음 날 첫 덮기 → 새 판', prevKeys().length, 2);
}
const keys = prevKeys();
check('30일 지난 것은 지움(남은 판 ≤ 31)', [keys.length <= 31, keys.includes('prev:' + day0)], [true, false]);
check('가장 오래된 남은 판 ≥ 오늘-30일', keys[0].slice(5) >= kstDay(clock - 30 * DAY), true);
r = await call('GET', '/prefs?prev=1');
check('목록 GET ?prev=1 — 새것부터', [r.status, r.j.items.length === keys.length, r.j.items[0].day], [200, true, today()]);
const pick = r.j.items[3].day;
r = await call('GET', '/prefs?prev=' + pick);
check('한 판 GET ?prev=날짜', [r.status, r.j.day, typeof r.j.doc.updatedAt], [200, pick, 'string']);
check('모르는 날 404 · 틀린 꼴 400', [(await call('GET', '/prefs?prev=2020-01-01')).status, (await call('GET', '/prefs?prev=x')).status], [404, 400]);
const back = r.j.doc;
const ver = (await call('GET', '/prefs?v=1')).j.version;
r = await call('PUT', '/prefs', { body: back, headers: { 'If-Match': String(ver) } });
check('되돌리기 = 그 판을 보통 PUT', [r.status, r.j.watch.map(w => w.id)], [200, back.watch.map(w => w.id)]);

console.log('마지막 접속일 — 이 요청 전의 날');
clock += 40 * DAY; _clearUserCache();
const before = kstDay(clock - 40 * DAY);
r = await call('GET', '/prefs');
check('40일 만에 열면 그 전 날을 준다', r.j.lastActiveDay, before);
check('같은 날 다음 요청은 오늘', (await call('GET', '/prefs?v=1')).j.lastActiveDay, today());

console.log('판 확인 제한기 — PREFS_LIMITER 만 · 키 대입은 AI_LIMITER');
AI.n = 0; PL.n = 0;
for (let i = 0; i < 4; i++) await call('GET', '/prefs?v=1');
check('아는 키(이 isolate 에서 통과) 4번 → PREFS 4 · AI 0', [PL.n, AI.n], [4, 0]);
AI.n = 0; PL.n = 0;
for (let i = 0; i < 3; i++) await call('GET', '/prefs?v=1', { hash: sha('guess' + i) });
check('모르는 키 3번 → 인증 전에 AI 3', [PL.n, AI.n], [3, 3]);
AI.ok = false;
r = await call('GET', '/prefs?v=1', { hash: sha('guess-x') });
check('AI 한도가 차면 모르는 키는 인증 전에 429', r.status, 429);
check('아는 키는 AI 한도와 무관', (await call('GET', '/prefs?v=1')).status, 200);
check('받기 · 저장도 아는 키는 AI 한도와 무관(USER_LIMITER)', (await call('GET', '/prefs')).status, 200);
check('받기 · 모르는 키는 AI 한도에 걸림', (await call('GET', '/prefs', { hash: sha('guess-y') })).status, 429);
check('?v=1 에 prev 를 붙여도 이전 판은 받기 길(아는 키 = USER_LIMITER)', [(await call('GET', '/prefs?v=1&prev=1')).status, (await call('GET', '/prefs?prev=1&v=1')).status], [200, 200]);
UL.ok = false;
check('USER_LIMITER 한도 → 받기 · 저장 429', [(await call('GET', '/prefs')).status, (await call('GET', '/prefs?v=1&prev=1')).status], [429, 429]);
UL.ok = true;
check('USER_LIMITER 없음 → 503(fail-closed)', (await call('GET', '/prefs', { e: { ...env, USER_LIMITER: undefined } })).status, 503);
AI.ok = true; AI.n = 0; UL.n = 0;
r = await call('GET', '/prefs', { hash: sha('nope2') });
r = await call('GET', '/prefs', { hash: sha('nope2') });
check('틀린 키는 기억하지 않는다 — 두 번 다 401 · AI 2 · USER 2', [r.status, AI.n, UL.n], [401, 2, 2]);
AI.n = 0;
await call('GET', '/prefs');   // 아는 키로 만든다
AI.n = 0;
r = await call('GET', '/prefs', { headers: { 'X-Push-Read-Key': 'guess-read-key' } });
check('읽기 키 길은 아는 해시를 같이 보내도 AI_LIMITER 를 쓴다', [r.status, AI.n], [401, 1]);
AI.ok = true;
AI.n = 0; PL.n = 0; UL.n = 0;
r = await call('GET', '/prefs?v=1&prev=1');
check('?v=1&prev=1 = 이전 판 목록 · PREFS_LIMITER 안 씀 · 아는 키라 AI 안 씀', [r.status, Array.isArray(r.j.items), PL.n, AI.n, UL.n], [200, true, 0, 0, 1]);
PL.ok = false;
check('PREFS_LIMITER 한도 → 429', (await call('GET', '/prefs?v=1')).status, 429);
PL.ok = true;
check('PREFS_LIMITER 없음 → 그래도 됨(fail-open)', (await call('GET', '/prefs?v=1', { e: { ...env, PREFS_LIMITER: undefined } })).status, 200);
check('AI_LIMITER 없음 + 모르는 키 → 503(fail-closed)', (await call('GET', '/prefs?v=1', { hash: sha('g2'), e: { ...env, AI_LIMITER: undefined } })).status, 503);
check('틀린 키 → 401(DO 를 부르지 않음)', [(await call('GET', '/prefs?v=1', { hash: sha('nope') })).status, names.every(n => n === 'prefs:' + h16)], [401, true]);
check('헤더 없음 → 401', (await call('GET', '/prefs?v=1', { hash: '' })).status, 401);
check('남의 출처 → 403', (await call('GET', '/prefs?v=1', { headers: { Origin: 'https://evil.example' } })).status, 403);
r = await call('OPTIONS', '/prefs?v=1', { hash: '', headers: { Origin: 'https://ecom-terminal.pages.dev', 'Access-Control-Request-Method': 'GET' } });
check('판 확인 preflight = 출처 제한 CORS · 키 머리 허용', [r.status, r.h.get('access-control-allow-origin'), /x-sync-key-hash/.test(r.h.get('access-control-allow-headers'))], [204, 'https://ecom-terminal.pages.dev', true]);

console.log('발송기 읽기는 KV 거울 그대로');
const mirror = JSON.parse(kv.get('prefs:' + h16));
const namesBefore = names.length;
r = await call('GET', '/prefs?v=1', { hash: null, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } });
check('읽기 키 GET /prefs(?v 무시) = 거울 문서 전체', [r.status, r.j.updatedAt, Array.isArray(r.j.watch)], [200, mirror.updatedAt, true]);
check('읽기 키는 DO 를 부르지 않는다', names.length, namesBefore);
r = await call('GET', '/prefs/all', { hash: null, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } });
check('/prefs/all = 거울', r.j.users[0].prefs.updatedAt, mirror.updatedAt);
check('읽기 키 PUT 403', (await call('PUT', '/prefs', { hash: null, body: {}, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } })).status, 403);

console.log('DO 실패 → 503, KV 로 대신 쓰지 않음');
doDown = true;
const kp = kvPuts;
check('GET 503', [(await call('GET', '/prefs')).status, (await call('GET', '/prefs?v=1')).j.error], [503, 'prefs_unavailable']);
check('PUT 503 · KV 안 씀', [(await call('PUT', '/prefs', { body: { watch: [] } })).status, kvPuts], [503, kp]);
doDown = false;

console.log('거울 실패 → alarm 이 다시 쓴다');
kvFail = true;
const vNow = (await call('GET', '/prefs?v=1')).j.version;
r = await call('PUT', '/prefs', { body: { watch: W(['AAPL']) }, headers: { 'If-Match': String(vNow) } });
check('저장은 됨(DO 가 원본)', [r.status, r.j.watch[0].id], [200, 'AAPL']);
check('거울은 못 씀 · alarm 걸림', [JSON.parse(kv.get('prefs:' + h16)).watch[0] && JSON.parse(kv.get('prefs:' + h16)).watch[0].id !== 'AAPL', hub0.st.alarm > clock], [true, true]);
kvFail = false;
await hub0.hub.alarm();
check('alarm 뒤 거울 = DO', JSON.parse(kv.get('prefs:' + h16)).watch[0].id, 'AAPL');
const kp2 = kvPuts;
await hub0.hub.alarm();
check('같으면 alarm 은 쓰지 않는다', kvPuts, kp2);

console.log('DO 를 다시 깨워도 저장본 그대로(메모리 → storage)');
const verBefore = (await call('GET', '/prefs?v=1')).j;
const reborn = new PrefsHub(hub0.st, env);
hubs.set('prefs:' + h16, { st: hub0.st, hub: reborn });
r = await call('GET', '/prefs?v=1');
check('판 · 시각 유지', [r.j.version, r.j.updatedAt], [verBefore.version, verBefore.updatedAt]);

console.log('크기 상한 — 그룹을 이어 붙인 뒤에도 본다(DO 413)');
{
  class Small extends PrefsHubBase { get maxBytes() { return 300; } }
  const st = fakeState(); const h = new Small(st, { ECON_PORTFOLIO: KV });
  const put = body => h.fetch(new Request('https://prefs/doc', { method: 'PUT', headers: { 'X-Prefs-Space': 'prefs:small' }, body: JSON.stringify(body) }));
  check('작은 문서 200', (await put({ clean: { watch: [] }, ifMatch: null })).status, 200);
  check('큰 문서 413', (await put({ clean: { watch: W(Array.from({ length: 20 }, (_, i) => String(100000 + i))) }, ifMatch: null })).status, 413);
  check('공간 이름 꼴이 아니면 400', (await h.fetch(new Request('https://prefs/v', { headers: { 'X-Prefs-Space': 'push:x' } }))).status, 400);
  check('다른 공간 이름으로 오면 섞지 않고 500', (await h.fetch(new Request('https://prefs/v', { headers: { 'X-Prefs-Space': 'prefs:other' } }))).status, 500);
}

console.log('키 바꾸기(legacy) — 옛 공간 DO 문서를 새 공간 DO 로');
const oldDoc = (await call('GET', '/prefs')).j;
const NEWKEY = 'a new long passphrase for test';
const NH = sha(NEWKEY);
hidden.add('prefs:' + NH.slice(0, 16));   // 새 DO 가 KV 복사본을 아직 못 보는 지역에 있다고 치면 — DO 끼리 옮겨야 한다
r = await call('POST', '/sync-key', { hash: null, body: { currentKey: 'fake-secret-for-test', newKey: NEWKEY }, headers: { Origin: 'https://ecom-terminal.pages.dev' } });
check('키 바뀜', [r.status, r.j.changed], [200, true]);
hidden.delete('prefs:' + NH.slice(0, 16));
r = await call('GET', '/prefs', { hash: NH });
check('새 DO 는 KV 에서 못 읽고 /seed 로 받음', hubs.get('prefs:' + NH.slice(0, 16)).st.data.get('rec').version, 1);
check('새 공간 = 옛 문서(DO 로 옮김)', [r.status, r.j.watch.map(w => w.id), r.j.version], [200, oldDoc.watch.map(w => w.id), 1]);
check('옛 키 401', (await call('GET', '/prefs?v=1')).status, 401);

console.log('사람 표 이전 · 멤버 공간 · 사람 지우기');
// 키를 시크릿 키로 되돌리고(KV 해시 지움) 그 키로 이전한다 — 옛 공간 DO(prefs:<h16>)의 문서가 마스터 uid 공간 DO 로 간다.
kv.delete('auth:syncKeyHash'); _clearUserCache();
kv.delete('prefs:' + h16);   // KV 복사본이 없어도(다른 지역) DO 끼리 옮겨진다
const legacyDoc = (await call('GET', '/prefs')).j;
r = await call('POST', '/admin/migrate', { hash: null, body: { keyHash: KEY }, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } });
check('이전', [r.status, r.j.created], [200, true]);
const U = r.j.uid;
r = await call('GET', '/prefs');
check('마스터 = uid 공간 DO · 옛 문서', [names.at(-1), r.j.watch.map(w => w.id)], ['prefs:' + U, legacyDoc.watch.map(w => w.id)]);
const ownerVer = r.j.version;
await call('POST', '/admin/migrate', { hash: null, body: { keyHash: KEY }, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } });
check('다시 불러도 덮지 않는다', (await call('GET', '/prefs?v=1')).j.version, ownerVer);
const A = await createUser(env, { name: '갑' });
const hA = sha(normalizeEntryKey(A.key));
r = await call('PUT', '/prefs', { hash: hA, body: { watch: W(['000660']) }, headers: { 'If-Match': 'null' } });
check('멤버 PUT → prefs:<uid> DO · 판 1', [r.status, names.at(-1), r.j.version], [200, 'prefs:' + A.user.uid, 1]);
check('멤버 거울 prefs:<uid>', JSON.parse(kv.get('prefs:' + A.user.uid)).watch[0].id, '000660');
check('마스터 문서는 안 섞임', (await call('GET', '/prefs')).j.watch.map(w => w.id), legacyDoc.watch.map(w => w.id));
check('멤버 판 확인', (await call('GET', '/prefs?v=1', { hash: hA })).j.version, 1);
check('DO 이름은 인증된 공간뿐', names.every(n => n === 'prefs:' + h16 || n === 'prefs:' + NH.slice(0, 16) || n === 'prefs:' + U || n === 'prefs:' + A.user.uid), true);
r = await call('DELETE', '/admin/users/' + A.user.uid, { headers: { Origin: 'https://ecom-terminal.pages.dev' } });
check('사람 지우기', r.status, 200);
check('그 사람 DO 저장소도 비움(지움 표시만 남음)', [...hubs.get('prefs:' + A.user.uid).st.data].map(([k, v]) => [k, v.deleted]), [['auth', true]]);
check('지운 키 401', (await call('GET', '/prefs?v=1', { hash: hA })).status, 401);

console.log('자격 사본이 뒤처졌을 때 — 고쳐 쓰라는 알림(late)은 자격을 확인할 때만, 5분에 한 번');
{
  const hub = new PrefsHub(fakeState(), env), was = { rev: 0, status: 'active', keyHash: sha('앞 키') }, now = { ...was, rev: 1, keyHash: sha('새 키') };
  const late = async (want, copy = was) => (await (await hub.fetch(new Request('https://prefs/auth', {
    method: 'POST', headers: { 'X-Prefs-Space': 'prefs:latecopy' }, body: JSON.stringify({ kv: copy, ...want }) }))).json()).late;
  const mine = { expect: now.keyHash };
  await late({ set: { keyHash: now.keyHash } });
  check('막 바꿨으면 알리지 않는다', await late(mine), undefined);
  clock += 5 * 60_000 + 1;
  check('확인이 아니면(기준만 볼 때) 알리지 않는다', await late({}), undefined);
  const told = (await late(mine)) || {};
  check('5분 뒤 확인할 때 한 번 알린다', [told.rev, told.keyHash === now.keyHash, await late(mine)], [1, true, undefined]);
  clock += 5 * 60_000 + 1;
  check('사본이 따라왔으면 알리지 않고, 아직이면 앞 키로 물어도 알린다', [await late(mine, now), !!(await late({ expect: was.keyHash }))], [undefined, true]);
}

console.log('설정 거울 하루 몫 — 멤버가 60번을 넘기면 저장은 그대로 받고 KV 는 한 시간에 한 번만');
{
  const M = await createUser(env, { name: '을' }), hM = sha(normalizeEntryKey(M.key)), space = 'prefs:' + M.user.uid;
  const save = (i, hash = hM) => call('PUT', '/prefs', { hash, body: { watch: W([String(100000 + i)]) } });
  const seen = (k = space) => JSON.parse(kv.get(k)).watch[0].id;
  const fire = async () => { const { st, hub } = hubs.get(space); st.alarm = null; await hub.alarm(); };
  await call('GET', '/me', { hash: hM });   // 마지막 접속일(하루 한 번)은 여기서 쓰고 끝낸다
  kvPuts = 0;
  for (let i = 1; i <= 60; i++) await save(i);
  check('60번까지는 바로 KV 에도', [kvPuts, seen()], [60, '100060']);
  r = await save(61);
  check('61번째도 저장은 된다 · KV 에는 아직 앞 판', [r.status, r.j.version, kvPuts, seen()], [200, 61, 60, '100060']);
  check('다른 기기는 바로 새 판을 받는다', (await call('GET', '/prefs', { hash: hM })).j.watch[0].id, '100061');
  clock += 5 * 60_000; await fire();
  check('걸려 있던 확인 때 마지막 판이 나간다', [kvPuts, seen()], [61, '100061']);
  const t0 = clock;
  for (let i = 62; i <= 90; i++) { clock += 60_000; await save(i); }
  check('그 뒤 29번 더 저장해도 KV 쓰기 0 · 예약은 처음 것 그대로(1시간 뒤)', [kvPuts, hubs.get(space).st.alarm - (t0 + 60_000)], [61, 3_600_000]);
  clock = t0 + 60_000 + 3_600_000; await fire();
  check('한 시간 뒤 마지막 판 하나만', [kvPuts, seen()], [62, '100090']);
  kvPuts = 0;
  for (let i = 1; i <= 65; i++) await save(i, KEY);
  check('마스터는 세지 않는다', [kvPuts, seen('prefs:' + U)], [65, '100065']);
  clock = Date.parse(new Date(clock + DAY).toISOString().slice(0, 10) + 'T00:00:01Z');
  await call('GET', '/me', { hash: hM }); kvPuts = 0;
  await save(91);
  check('다음 날(UTC)에는 다시 바로', [kvPuts, seen()], [1, '100091']);
}

Date.now = realNow;
if (fails) { console.log(`\n${fails}건 실패`); process.exit(1); }
console.log('\n전부 통과');
