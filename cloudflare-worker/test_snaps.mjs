// 스냅샷 · 마스터 암호 덩어리 경로 자가 점검 — GET/PUT /snaps, GET /hold/owner, GET·PUT /snaps/owner.
// 가짜 KV · 가짜 키만 쓴다. 실행: node cloudflare-worker/test_snaps.mjs
import worker, { PrefsHub } from './worker.js';
import { createHash } from 'crypto';
import { migrateOwner, createUser, normalizeEntryKey, deleteUser } from './users.js';

const sha = s => createHash('sha256').update(s).digest('hex');
const kv = new Map();
const KV = { get: async (k, t) => { const v = kv.get(k); return v == null ? null : (t === 'json' ? JSON.parse(v) : v); },
             put: async (k, v) => { kv.set(k, v); }, delete: async k => { kv.delete(k); } };
const env = { ALERTS_SYNC_KEY: 'fake-secret-for-test', ECON_PORTFOLIO: KV, AI_LIMITER: { limit: async () => ({ success: true }) }, USER_LIMITER: { limit: async () => ({ success: true }) },
  PUSH_READ_KEY: 'fake-read', PUSH_WRITE_KEY: 'fake-write' };
const KEY = sha('fake-secret-for-test');
const RK = { 'X-Push-Read-Key': 'fake-read' }, WK = { 'X-Push-Write-Key': 'fake-write' };
const call = async (method, path, { hash = KEY, body, headers = {}, raw } = {}) => {
  const h = { ...headers };
  if (hash) h['X-Sync-Key-Hash'] = hash;
  if (body !== undefined || raw !== undefined) h['content-type'] = 'application/json';
  const r = await worker.fetch(new Request('https://w.test' + path, { method, headers: h,
    body: raw !== undefined ? raw : (body !== undefined ? JSON.stringify(body) : undefined) }), env, { waitUntil() {} });
  let j = null; try { j = await r.clone().json(); } catch (_) {}
  return { status: r.status, j, r };
};
const enc = n => ({ alg: 'AES-256-GCM', kdf: 'PBKDF2-SHA256', iter: 1000, salt: 'c2FsdA==', iv: 'aXY=', ciphertext: 'Y3Q' + n });
let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`);
  if (!ok) fails++;
};

console.log('legacy(사람 표 없음) — 주인 옛 칸');
kv.set('portfolio:encHoldings', JSON.stringify(enc('H0')));
check('GET /hold/owner 옛 칸', (await call('GET', '/hold/owner', { hash: null, headers: RK })).j, { ok: true, encHoldings: enc('H0') });
check('PUT /snaps 200', (await call('PUT', '/snaps', { body: { encSnaps: enc('S0') } })).status, 200);
check('snaps:<h16> 에 저장', kv.has('snaps:' + KEY.slice(0, 16)), true);
check('GET /snaps/owner 같은 칸', (await call('GET', '/snaps/owner', { hash: null, headers: RK })).j.encSnaps.ciphertext, 'Y3QS0');
check('legacy PUT /snaps/owner', (await call('PUT', '/snaps/owner', { hash: null, headers: WK, body: { encSnaps: enc('S1') } })).status, 200);
check('legacy GET /snaps 로 보임', (await call('GET', '/snaps')).j.encSnaps.ciphertext, 'Y3QS1');

console.log('마이그레이션 뒤 — 공간 = uid');
const U = (await migrateOwner(env, KEY)).uid;
kv.set('hold:' + U, JSON.stringify(enc('H1')));
check('GET /hold/owner = hold:<uid>', (await call('GET', '/hold/owner', { hash: null, headers: RK })).j.encHoldings.ciphertext, 'Y3QH1');
check('빈 snaps:<uid> → null', (await call('GET', '/snaps')).j, { ok: true, encSnaps: null });
check('PUT /snaps → snaps:<uid>', (await call('PUT', '/snaps', { body: { encSnaps: enc('S2') } })).status, 200);
check('snaps:<uid> 내용', JSON.parse(kv.get('snaps:' + U)).ciphertext, 'Y3QS2');
check('덩어리만 보내도 받음', (await call('PUT', '/snaps', { body: enc('S3') })).status, 200);
check('GET /snaps/owner', (await call('GET', '/snaps/owner', { hash: null, headers: RK })).j.encSnaps.ciphertext, 'Y3QS3');
check('PUT /snaps/owner → snaps:<uid>', [(await call('PUT', '/snaps/owner', { hash: null, headers: WK, body: { encSnaps: enc('S4') } })).status, JSON.parse(kv.get('snaps:' + U)).ciphertext], [200, 'Y3QS4']);

console.log('권한');
check('읽기 키로 PUT /snaps/owner 403', (await call('PUT', '/snaps/owner', { hash: null, headers: RK, body: { encSnaps: enc('X') } })).status, 403);
check('키 없이 PUT /snaps/owner 403', (await call('PUT', '/snaps/owner', { hash: null, body: { encSnaps: enc('X') } })).status, 403);
check('틀린 쓰기 키 403', (await call('PUT', '/snaps/owner', { hash: null, headers: { 'X-Push-Write-Key': 'nope' }, body: { encSnaps: enc('X') } })).status, 403);
check('쓰기 키로는 GET 못 함 401', (await call('GET', '/snaps/owner', { hash: null, headers: WK })).status, 401);
check('틀린 읽기 키 401', [(await call('GET', '/hold/owner', { hash: null, headers: { 'X-Push-Read-Key': 'nope' } })).status, (await call('GET', '/snaps/owner', { hash: null })).status], [401, 401]);
check('동기화 키 해시로 /snaps/owner 안 됨', (await call('GET', '/snaps/owner')).status, 401);
check('/hold/owner PUT 405', (await call('PUT', '/hold/owner', { hash: null, headers: WK, body: { encSnaps: enc('X') } })).status, 405);
check('/snaps/owner 가 바뀌지 않음', JSON.parse(kv.get('snaps:' + U)).ciphertext, 'Y3QS4');
const saveW = env.PUSH_WRITE_KEY; delete env.PUSH_WRITE_KEY;
check('쓰기 시크릿 없으면 503', (await call('PUT', '/snaps/owner', { hash: null, headers: WK, body: { encSnaps: enc('X') } })).status, 503);
env.PUSH_WRITE_KEY = saveW;
check('브라우저 /snaps 키 없음 401', (await call('GET', '/snaps', { hash: null })).status, 401);
check('브라우저 /snaps 틀린 키 401', (await call('GET', '/snaps', { hash: sha('x') })).status, 401);

console.log('멤버 공간 분리');
const A = await createUser(env, { name: '갑' }), B = await createUser(env, { name: '을' });
const hA = sha(normalizeEntryKey(A.key)), hB = sha(normalizeEntryKey(B.key));
check('A PUT /snaps', (await call('PUT', '/snaps', { hash: hA, body: { encSnaps: enc('SA') } })).status, 200);
check('A 는 자기 것을 읽음', (await call('GET', '/snaps', { hash: hA })).j.encSnaps.ciphertext, 'Y3QSA');
check('B 는 A 것을 못 봄', (await call('GET', '/snaps', { hash: hB })).j.encSnaps, null);
check('주인 것도 안 섞임', (await call('GET', '/snaps')).j.encSnaps.ciphertext, 'Y3QS4');
check('/snaps/owner 는 주인 것', (await call('GET', '/snaps/owner', { hash: null, headers: RK })).j.encSnaps.ciphertext, 'Y3QS4');
check('멤버가 /snaps/owner 에 자기 키로 PUT 못 함', (await call('PUT', '/snaps/owner', { hash: hA, body: { encSnaps: enc('X') } })).status, 403);
check('멤버가 /hold/owner 못 읽음', (await call('GET', '/hold/owner', { hash: hA })).status, 401);

console.log('찌꺼기 거절');
const bad = async b => (await call('PUT', '/snaps', { body: b })).status;
check('빈 본문', await bad({}), 400);
check('알고리즘 틀림', await bad({ encSnaps: { ...enc(1), alg: 'AES-128-CBC' } }), 400);
check('kdf 틀림', await bad({ encSnaps: { ...enc(1), kdf: 'none' } }), 400);
check('iter 범위 밖', [await bad({ encSnaps: { ...enc(1), iter: 0 } }), await bad({ encSnaps: { ...enc(1), iter: 3000000 } })], [400, 400]);
check('base64 아님', await bad({ encSnaps: { ...enc(1), ciphertext: '<script>' } }), 400);
check('필드 빠짐', await bad({ encSnaps: { alg: 'AES-256-GCM', kdf: 'PBKDF2-SHA256', iter: 10, salt: 'YQ==' } }), 400);
check('문자열 덩어리', await bad({ encSnaps: 'plain' }), 400);
check('깨진 JSON', (await call('PUT', '/snaps', { raw: '{nope' })).status, 400);
check('너무 큼 413', (await call('PUT', '/snaps', { body: { encSnaps: { ...enc(1), ciphertext: 'A'.repeat(140000) } } })).status, 413);
check('owner PUT 도 거절', (await call('PUT', '/snaps/owner', { hash: null, headers: WK, body: { encSnaps: { ...enc(1), iv: '' } } })).status, 400);
const dirty = await call('PUT', '/snaps', { hash: hA, body: { encSnaps: { ...enc('SA2'), extra: '<b>x</b>', note: 'amount 1000' } } });
check('여분 필드는 버리고 저장', [dirty.status, Object.keys(JSON.parse(kv.get('snaps:' + A.user.uid))).sort()], [200, ['alg', 'ciphertext', 'iter', 'iv', 'kdf', 'salt']]);
check('거절된 뒤에도 주인 칸 그대로', JSON.parse(kv.get('snaps:' + U)).ciphertext, 'Y3QS4');

console.log('CORS · 메서드');
const op = await worker.fetch(new Request('https://w.test/snaps', { method: 'OPTIONS', headers: { Origin: 'https://ecom-terminal.pages.dev' } }), env, {});
check('OPTIONS /snaps 204 + PUT 허용', [op.status, /PUT/.test(op.headers.get('Access-Control-Allow-Methods') || '')], [204, true]);
check('POST /snaps 405', (await call('POST', '/snaps', { body: {} })).status, 405);
check('owner 경로엔 CORS 헤더 없음', (await call('GET', '/snaps/owner', { hash: null, headers: RK })).r.headers.get('Access-Control-Allow-Origin'), null);

console.log('사람 삭제');
kv.set('hold:' + A.user.uid, JSON.stringify(enc('HA')));
check('삭제 전 snaps:<uidA> 있음', kv.has('snaps:' + A.user.uid), true);
check('deleteUser', (await deleteUser(env, A.user.uid)).ok, true);
check('snaps:<uidA> · hold:<uidA> 지워짐', [kv.has('snaps:' + A.user.uid), kv.has('hold:' + A.user.uid)], [false, false]);
check('남의 snaps 는 그대로', [kv.has('snaps:' + U), JSON.parse(kv.get('snaps:' + U)).ciphertext], [true, 'Y3QS4']);

console.log('730건 크기 덩어리');
const big = { ...enc('BIG'), ciphertext: 'A'.repeat(62000) };   // ~46KB 평문의 base64 ≈ 61K — 보유 한도(60000) 초과
check('PUT /snaps 62000자 200', (await call('PUT', '/snaps', { body: { encSnaps: big } })).status, 200);
check('GET /snaps 그대로 돌려줌', (await call('GET', '/snaps')).j.encSnaps.ciphertext.length, 62000);
check('PUT /snaps/owner 62000자 200', (await call('PUT', '/snaps/owner', { hash: null, headers: WK, body: { encSnaps: big } })).status, 200);
check('GET /snaps/owner 그대로', (await call('GET', '/snaps/owner', { hash: null, headers: RK })).j.encSnaps.ciphertext.length, 62000);
kv.set('hold:' + U, JSON.stringify(big));
check('GET /hold/owner 도 60000자 한도', (await call('GET', '/hold/owner', { hash: null, headers: RK })).j.encHoldings, null);
check('상한 120000자는 통과', (await call('PUT', '/snaps', { body: { encSnaps: { ...enc(1), ciphertext: 'A'.repeat(120000) } } })).status, 200);
check('120001자는 400', (await call('PUT', '/snaps', { body: { encSnaps: { ...enc(1), ciphertext: 'A'.repeat(120001) } } })).status, 400);

console.log('멤버 하루 저장 횟수(60) — KV 쓰기 한도(하루 1,000)를 사람마다 나눠 쓴다');
{
  // 셈은 그 사람 설정 DO 가 한다 — 가짜 DO 저장소
  const hubs = new Map(), stores = new Map(); let doDown = false;   // hubs 를 비우면 객체가 다시 뜬 것이다(저장소는 남는다)
  const state = () => {
    const data = new Map(); let alarm = null;
    return { blockConcurrencyWhile: fn => fn(), storage: {
      get: async k => data.get(k), delete: async k => { for (const x of [k].flat()) data.delete(x); },
      put: async (k, v) => { for (const [a, b] of typeof k === 'object' ? Object.entries(k) : [[k, v]]) data.set(a, structuredClone(b)); },
      list: async ({ prefix }) => new Map([...data].filter(([k]) => k.startsWith(prefix))),
      getAlarm: async () => alarm, setAlarm: async t => { alarm = t; }, deleteAlarm: async () => { alarm = null; } } };
  };
  env.PREFS = { idFromName: n => n, get: id => ({ fetch: async (u, init) => {
    if (doDown) throw new Error('do down');
    if (!stores.has(id)) stores.set(id, state());
    if (!hubs.has(id)) hubs.set(id, new PrefsHub(stores.get(id), env));
    return hubs.get(id).fetch(new Request(u, init));
  } }) };
  env.VAPID_PUBLIC_KEY = 'BFakePublicKeyForTestOnly'; env.GH_DISPATCH_TOKEN = 'fake-token';   // 멤버 저장은 GitHub 을 부르지 않는다
  const real = Date.now; let now = Date.parse('2026-12-25T10:00:00Z'); Date.now = () => now;
  const put0 = KV.put; let puts = 0;
  KV.put = async (k, v) => { if (!k.startsWith('seen:')) puts++; return put0(k, v); };
  const join = async name => { const u = await createUser(env, { name }); return { uid: u.user.uid, key: u.key, hash: sha(normalizeEntryKey(u.key)) }; };
  const M = await join('무'), N = await join('기');
  const snap = async (hash, i) => { const r = await call('PUT', '/snaps', { hash, body: { encSnaps: enc(i) } }); return r.j && r.j.error ? [r.status, r.j.error] : r.status; };
  const spam = async (hash, n, from = 0) => { const out = new Set(); for (let i = 0; i < n; i++) out.add(await snap(hash, from + i)); return [...out]; };
  const sub = n => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/' + n, expirationTime: null, keys: { p256dh: 'B'.repeat(40), auth: 'A'.repeat(16) } });
  const push = (method, body, hash = M.hash) => call(method, '/push/subscribe', { hash, body });
  const hold = (hash, i) => call('POST', '/portfolio', { hash: null, body: { keyHash: hash, encHoldings: enc(i) } });
  const change = (currentKey, newKey) => call('POST', '/sync-key', { hash: null, body: { currentKey, newKey } });

  puts = 0;
  check('첫 등록 200', [(await push('PUT', sub('a'))).j.known, puts], [false, 1]);
  const again = []; for (let i = 0; i < 70; i++) again.push((await push('PUT', sub('a'))).j.known);
  check('같은 등록을 다시 올리면 쓰지 않는다(앱이 열릴 때마다 온다)', [new Set(again).size, again[0], puts], [1, true, 1]);
  check('없는 주소를 지우라고 해도 쓰지 않는다', [(await push('DELETE', { endpoint: sub('zz').endpoint })).status, puts], [200, 1]);
  check('열쇠가 바뀐 같은 주소는 새로 쓴다', [(await push('PUT', { ...sub('a'), keys: { p256dh: 'C'.repeat(40), auth: 'A'.repeat(16) } })).j.known, puts], [true, 2]);
  check('보유 저장도 센다', (await hold(M.hash, 1)).status, 200);
  check('스냅샷 57번까지 200(모두 60번)', await spam(M.hash, 57), [200]);
  puts = 0;
  check('61번째는 429 write_quota', await snap(M.hash, 99), [429, 'write_quota']);
  const over = await push('PUT', sub('b'));
  check('답에 상한과 안내 글', [over.j.limit, /오전 9시/.test(over.j.message || '')], [60, true]);
  check('등록 · 등록 지우기 · 보유도 429', [over.status, (await push('DELETE', { endpoint: sub('a').endpoint })).status, (await hold(M.hash, 2)).status], [429, 429, 429]);
  check('막힌 요청은 KV 에 쓰지 않는다', puts, 0);
  check('읽기는 그대로 · 지금 키도 그대로', [(await call('GET', '/snaps', { hash: M.hash })).status, (await call('GET', '/me', { hash: M.hash })).status], [200, 200]);
  check('설정 저장(/prefs)은 막지 않는다', (await call('PUT', '/prefs', { hash: M.hash, body: { watch: [{ id: '005930', kind: 'stock' }] } })).status, 200);
  check('다른 멤버와 마스터는 그대로 200', [await spam(N.hash, 1), await spam(KEY, 65)], [[200], [200]]);
  now = Date.parse('2026-12-26T00:00:01Z');
  check('다음 날(UTC) 다시 200', await snap(M.hash, 100), 200);

  // 앱키 바꾸기는 저장과 따로 하루 5번. 바뀌면 보유 · 스냅샷 · 폰 알림 등록을 새 앱키로 다시 올릴 몫(적어도 5번)을 남긴다.
  let keyN = 0;
  const h = p => sha(normalizeEntryKey(p.key));
  const turn = async p => { const nk = `member new passphrase ${++keyN}`, r = await change(p.key, nk); if (r.status === 200) p.key = nk; return r; };
  const reup = async (p, i) => [(await hold(h(p), i)).status, await snap(h(p), i), (await push('PUT', sub('k' + i), h(p))).status];
  check('저장 몫을 다 쓴 날에도 앱키는 바뀐다', [await spam(h(M), 59), await snap(h(M), 101), (await turn(M)).status], [[200], [429, 'write_quota'], 200]);
  check('앞 앱키로는 더 저장하지 못한다', await snap(M.hash, 102), [401, 'unauthorized']);
  hubs.clear();
  check('새 앱키로 보유 · 스냅샷 · 폰 알림 등록을 다시 올린다(객체가 다시 떠도)', await reup(M, 1), [200, 200, 200]);
  hubs.clear();
  check('남기는 몫은 5번뿐이다', [await spam(h(M), 2), await snap(h(M), 103)], [[200], [429, 'write_quota']]);
  for (const n of [56, 58]) {
    const P = await join('거의');
    check(`저장 ${n}번 뒤에 바꿔도 셋 다 올라간다`, [await spam(h(P), n), (await turn(P)).status, await reup(P, n)], [[200], 200, [200, 200, 200]]);
  }
  const L = await join('적게');
  check('적게 쓴 날에는 남은 몫 그대로다', [await spam(h(L), 10), (await turn(L)).status, await spam(h(L), 50), await snap(h(L), 104)], [[200], 200, [200], [429, 'write_quota']]);
  let kept = 65;   // M 이 오늘 저장한 횟수
  const turns = [];
  for (let i = 0; i < 4; i++) { turns.push((await turn(M)).status); for (let k = 0; k < 9 && await snap(h(M), 105) === 200; k++) kept++; }
  check('앱키는 하루 5번까지 바뀌고, 그날 받는 저장은 많아야 85번이다', [turns, kept], [[200, 200, 200, 200], 85]);
  hubs.clear();
  const sixth = await turn(M);
  check('6번째는 429 · 상한과 안내 글', [sixth.status, sixth.j.error, sixth.j.limit, /앱키.*오전 9시/.test(sixth.j.message || '')], [429, 'write_quota', 5, true]);
  check('지금 앱키는 그대로 통한다', (await call('GET', '/me', { hash: h(M) })).status, 200);
  const re = await call('POST', '/admin/users/' + M.uid + '/rekey');
  M.key = re.j.key;
  check('운영자 재발급은 세지 않고, 같은 몫을 남긴다', [re.status, await reup(M, 6)], [200, [200, 200, 200]]);
  now = Date.parse('2026-12-27T00:00:01Z');
  check('다음 날(UTC) 앱키를 다시 바꿀 수 있다', (await turn(M)).status, 200);

  doDown = true; puts = 0;
  check('셈을 못 하면 멤버는 503 · 쓰지 않는다', [await snap(N.hash, 1), puts], [[503, 'prefs_unavailable'], 0]);
  check('마스터는 그대로 200', await snap(KEY, 1), 200);
  Date.now = real; KV.put = put0; delete env.PREFS;
}

if (fails) { console.log(`\n${fails}건 실패`); process.exit(1); }
console.log('\n전부 통과');
