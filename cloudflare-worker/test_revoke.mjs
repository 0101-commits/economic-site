// 이용 정지 · 재발급 · 지우기가 되돌아가지 않는지 — 사람의 상태 · 키의 기준은 그 사람 설정 DO(PrefsHub) 한 곳이고 KV user:<uid> 는 사본이다.
// KV 는 다른 지역에서 늦게 보인다: 지역 둘(운영자 쪽 · 멤버 쪽)을 두고, 멤버 쪽은 운영자가 손대기 전 값을 한동안 보게 한다(자기가 쓴 것은 바로 보인다).
// 본인 키 바꾸기 · 이용 정지가 폰 알림 등록을 비우는 규칙과, 새 등록이 지워지지 않는 차례도 여기서 본다.
// 가짜 KV · 가짜 DO 저장소 · 가짜 키만 쓴다(바깥을 부르지 않는다).
//
// 실행: node cloudflare-worker/test_revoke.mjs
import worker, { PrefsHub } from './worker.js';
import { createUser, migrateOwner, normalizeEntryKey, _clearUserCache } from './users.js';
import { createHash } from 'crypto';

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`);
  if (!ok) fails++;
};
const sha = s => createHash('sha256').update(s).digest('hex');
globalThis.fetch = async () => { throw new Error('시험은 바깥을 부르지 않는다'); };

// ── KV: 진짜 값 하나(base) + 지역 둘 ─────────────
const base = new Map();
const val = (v, t) => (v == null ? null : t === 'json' ? JSON.parse(v) : v);
let failPut = null;   // 키 → true 면 그 쓰기가 실패한다
let gate = null;      // { key, hit, open } — 멤버 쪽이 그 칸에 쓸 때 open 이 풀릴 때까지 기다린다
const put = async (k, v) => { if (failPut && failPut(k)) throw new Error('kv put failed'); base.set(k, v); };
const opKV = { get: async (k, t) => val(base.get(k), t), put, delete: async k => { base.delete(k); } };
let old = null;       // 멤버 쪽이 보는 옛 값(null = 다 퍼졌다)
const mine = new Map();
const memKV = {
  get: async (k, t) => val(mine.has(k) ? mine.get(k) : (old || base).get(k), t),
  put: async (k, v) => {
    if (gate && k === gate.key) { const g = gate; gate = null; g.hit(); await g.open; }
    await put(k, v); if (old) mine.set(k, v);
  },
  delete: async k => { base.delete(k); if (old) mine.set(k, undefined); },
};
const freeze = () => { old = new Map(base); mine.clear(); _clearUserCache(); };
const thaw = () => { old = null; mine.clear(); _clearUserCache(); };

// ── 가짜 DO 저장소 · 이름공간(두 지역이 같은 DO 를 부른다) ─────────────
function fakeState() {
  const data = new Map();
  const st = { data, alarm: null };
  st.storage = {
    get: async k => (data.has(k) ? structuredClone(data.get(k)) : undefined),
    put: async (k, v) => {
      if (typeof k === 'object') { for (const [kk, vv] of Object.entries(k)) data.set(kk, structuredClone(vv)); return; }
      data.set(k, structuredClone(v));
    },
    delete: async k => { for (const x of Array.isArray(k) ? k : [k]) data.delete(x); },
    deleteAll: async () => { data.clear(); },
    list: async ({ prefix }) => new Map([...data].filter(([k]) => k.startsWith(prefix)).sort(([a], [b]) => (a < b ? -1 : 1))),
    getAlarm: async () => st.alarm,
    setAlarm: async t => { st.alarm = t; },
    deleteAlarm: async () => { st.alarm = null; },
  };
  st.blockConcurrencyWhile = fn => fn();
  return st;
}
const hubs = new Map();
let doDown = false;
let doFault = null;   // '메서드 /경로' → 'no' 부르지 못했다 · 'lost' 처리는 됐는데 답을 잃었다 · 'old' 객체가 아직 옛 코드다(모르는 경로 404)
const PREFS = {
  idFromName: n => n,
  get: id => ({
    fetch: async (u, init) => {
      const fault = doDown ? 'no' : doFault && doFault((init.method || 'GET') + ' ' + new URL(u).pathname);
      if (fault === 'no') throw new Error('do down');
      if (fault === 'old') return new Response('{"error":"not_found"}', { status: 404 });
      if (!hubs.has(id)) { const st = fakeState(); hubs.set(id, { st, hub: new PrefsHub(st, OP) }); }
      const res = await hubs.get(id).hub.fetch(new Request(u, init));
      if (fault === 'lost') throw new Error('do answer lost');
      return res;
    },
  }),
};

const lim = { limit: async () => ({ success: true }) };
const mkEnv = KV => ({
  ALERTS_SYNC_KEY: 'fake-secret-for-test', ECON_PORTFOLIO: KV, GH_DISPATCH_TOKEN: 'fake-token', PUSH_READ_KEY: 'fake-push-read-key',
  VAPID_PUBLIC_KEY: 'BFakePublicKeyForTestOnly', AI_LIMITER: lim, USER_LIMITER: lim, PREFS_LIMITER: lim, PREFS,
});
const OP = mkEnv(opKV), MEM = mkEnv(memKV);
const OWNER = sha('fake-secret-for-test');

let last = null;
const call = async (env, method, path, { hash = OWNER, body, headers = {} } = {}) => {
  if (env !== last) { _clearUserCache(); last = env; }   // 지역이 다르면 메모리도 다르다
  const h = { ...headers };
  if (hash) h['X-Sync-Key-Hash'] = hash;
  if (body !== undefined) h['content-type'] = 'application/json';
  const r = await worker.fetch(new Request('https://w.test' + path, {
    method, headers: h, body: body !== undefined ? JSON.stringify(body) : undefined }), env, { waitUntil() {} });
  let j = null;
  try { j = await r.clone().json(); } catch (_) { /* 본문 없음 */ }
  return { status: r.status, j };
};
const changeKey = (env, currentKey, newKey) => call(env, 'POST', '/sync-key', { hash: null, body: { currentKey, newKey } });
const enc = n => ({ alg: 'AES-256-GCM', kdf: 'PBKDF2-SHA256', iter: 1000, salt: 'c2FsdA==', iv: 'aXY=', ciphertext: 'Y3Q' + n });
const sub = ep => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/' + ep, expirationTime: null, keys: { p256dh: 'B'.repeat(40), auth: 'A'.repeat(16) } });
const eps = list => (list || []).map(s => s.endpoint.split('/').pop());
const rec = uid => val(base.get('user:' + uid), 'json');
const member = async name => { const c = await createUser(OP, { name }); return { uid: c.user.uid, key: c.key, hash: sha(normalizeEntryKey(c.key)) }; };
const patch = (uid, body) => call(OP, 'PATCH', '/admin/users/' + uid, { body });
const allSubs = async uid => (await call(OP, 'GET', '/push/subscriptions/all', { hash: null, headers: { 'X-Push-Read-Key': 'fake-push-read-key' } }))
  .j.users.find(u => u.uid === uid)?.subs;
let nkN = 0;
const freshKey = () => `member-picked-key-${++nkN}-long`;

const owner = await migrateOwner(OP, OWNER);
check('사람 표 준비', [owner.created, (await call(OP, 'GET', '/me')).j.role], [true, 'owner']);

console.log('운영자가 끊은 뒤 — 늦게 보이는 지역에서도 그대로 끊겨 있다');
for (const [name, act, want] of [
  ['이용 정지', uid => patch(uid, { status: 'paused' }), [403, 'paused']],
  ['재발급', uid => call(OP, 'POST', '/admin/users/' + uid + '/rekey'), [401, 'unauthorized']],
  ['지우기', uid => call(OP, 'DELETE', '/admin/users/' + uid), [401, 'unauthorized']],
]) {
  const p = await member('갑');
  check(`${name} 전에는 저장된다`, (await call(MEM, 'PUT', '/snaps', { hash: p.hash, body: { encSnaps: enc(1) } })).status, 200);
  freeze();
  const done = await act(p.uid);
  check(`${name} 200`, done.status, 200);
  const nk = freshKey();
  const r = await changeKey(MEM, p.key, nk);
  check(`${name} 뒤에는 앱키를 바꾸지 못한다`, [r.status, r.j.error], want);
  const writes = [
    ['PUT /snaps', () => call(MEM, 'PUT', '/snaps', { hash: p.hash, body: { encSnaps: enc(2) } })],
    ['PUT /prefs', () => call(MEM, 'PUT', '/prefs', { hash: p.hash, body: { watch: [{ id: '005930', kind: 'stock' }] } })],
    ['PUT /push/subscribe', () => call(MEM, 'PUT', '/push/subscribe', { hash: p.hash, body: sub('late') })],
    ['POST /portfolio', () => call(MEM, 'POST', '/portfolio', { hash: null, body: { keyHash: p.hash, encHoldings: enc(3) } })],
  ];
  const got = [];
  for (const [, w] of writes) got.push((await w()).status);
  check(`${name} 뒤에는 저장도 거절(${writes.map(w => w[0]).join(' · ')})`, got, writes.map(() => want[0]));
  thaw();
  check(`${name} 뒤 다 퍼지면 새로 고른 키는 401`, (await call(MEM, 'GET', '/me', { hash: sha(nk) })).status, 401);
  check(`${name} 뒤 옛 키는 ${want[0]}`, (await call(MEM, 'GET', '/me', { hash: p.hash })).status, want[0]);
  if (name === '재발급') check('재발급한 키는 통한다', (await call(MEM, 'GET', '/me', { hash: sha(normalizeEntryKey(done.j.key)) })).status, 200);
  if (name === '이용 정지') {
    check('기록은 정지 그대로 · 키도 그대로', [rec(p.uid).status, rec(p.uid).keyHash === p.hash], ['paused', true]);
    check('정지 해제하면 옛 키로 다시 쓴다', [(await patch(p.uid, { status: 'active' })).status, (await call(MEM, 'PUT', '/snaps', { hash: p.hash, body: { encSnaps: enc(4) } })).status], [200, 200]);
  }
  if (name === '지우기') {
    check('사람 기록 · 자료 칸이 되살아나지 않는다', ['user', 'snaps', 'hold', 'push', 'prefs'].filter(k => base.has(k + ':' + p.uid)), []);
    check('명단에도 없다', val(base.get('users:index'), 'json').includes(p.uid), false);
  }
}

console.log('지운 사람의 설정 DO — 지움 표시만 남고 문서는 다시 만들어지지 않는다');
{
  const p = await member('을');
  await call(OP, 'PUT', '/prefs', { hash: p.hash, body: { watch: [{ id: '000660', kind: 'stock' }] } });
  freeze();
  check('지우기 200', (await call(OP, 'DELETE', '/admin/users/' + p.uid)).status, 200);
  const st = hubs.get('prefs:' + p.uid).st;
  check('문서 · 이전 판은 비우고 지움 표시만 남긴다', [[...st.data.keys()], !!(st.data.get('auth') || {}).deleted], [['auth'], true]);
  const g = await call(MEM, 'GET', '/prefs', { hash: p.hash });
  check('늦게 보이는 지역의 GET /prefs 도 401', g.status, 401);
  check('읽기가 문서를 다시 만들지 않는다', [...st.data.keys()], ['auth']);
  thaw();
}

console.log('진행 중이던 키 바꾸기와 겹쳐도 운영자 결정이 남는다');
for (const [name, act, wantRec] of [
  ['이용 정지', uid => patch(uid, { status: 'paused' }), 'paused'],
  ['지우기', uid => call(OP, 'DELETE', '/admin/users/' + uid), null],
]) {
  const p = await member('병'), nk = freshKey();
  let hit, open;
  const reached = new Promise(r => { hit = r; });
  gate = { key: 'user:' + p.uid, hit, open: new Promise(r => { open = r; }) };
  const going = changeKey(MEM, p.key, nk);
  await reached;                       // 키 바꾸기는 허락됐고 기록 사본을 쓰는 중이다
  check(`${name} 200`, (await act(p.uid)).status, 200);
  open();
  await going;
  _clearUserCache();
  check(`${name}: 늦게 끝난 쓰기가 결정을 덮지 않는다`, (rec(p.uid) || { status: null }).status, wantRec);
  const after = await call(OP, 'GET', '/me', { hash: sha(nk) });
  check(`${name}: 새 키로도 못 들어온다`, after.status === 401 || after.status === 403, true);
}

// 더 이른 때: 지금 앱키는 확인했고 바꾸기는 아직 기준(설정 DO)에 닿지 않았다 — 확인한 그 앱키가 그대로일 때만 바뀐다.
for (const [name, act, want] of [
  ['이용 정지', uid => patch(uid, { status: 'paused' }), [403, 'paused']],
  ['재발급', uid => call(OP, 'POST', '/admin/users/' + uid + '/rekey'), [401, 'unauthorized']],
  ['지우기', uid => call(OP, 'DELETE', '/admin/users/' + uid), [401, 'unauthorized']],
]) {
  const p = await member('병'), nk = freshKey();
  let hit, open;
  const reached = new Promise(r => { hit = r; });
  gate = { key: 'ukey:' + sha(nk), hit, open: new Promise(r => { open = r; }) };
  const going = changeKey(MEM, p.key, nk);
  await reached;
  const did = await act(p.uid);
  open();
  const r = await going;
  _clearUserCache();
  check(`${name} 뒤에 닿은 키 바꾸기는 거절된다`, [did.status, r.status, r.j.error], [200, ...want]);
  check(`${name}: 거절된 새 키는 남지 않는다`, [base.has('ukey:' + sha(nk)), (await call(OP, 'GET', '/me', { hash: sha(nk) })).status], [false, 401]);
  if (did.j.key) check('재발급한 키는 그대로 통한다', (await call(OP, 'GET', '/me', { hash: sha(normalizeEntryKey(did.j.key)) })).status, 200);
}

console.log('본문이 늦게 온 저장 — 확인한 뒤에 앱키가 바뀌었거나 이용 정지됐으면 쓰지 않는다');
/** 본문을 붙들고 있는 요청 — reading 은 서버가 본문을 기다리기 시작한 때, send() 는 본문을 보내기. */
const held = (method, path, hash, obj) => {
  let hit, send;
  const reading = new Promise(r => { hit = r; }), sent = new Promise(r => { send = r; });
  const body = new ReadableStream({ async pull(c) {
    hit(); await sent;
    c.enqueue(new TextEncoder().encode(JSON.stringify(obj))); c.close();
  } }, { highWaterMark: 0 });
  _clearUserCache();
  const going = worker.fetch(new Request('https://w.test' + path, { method, duplex: 'half', body, headers: { 'X-Sync-Key-Hash': hash } }), OP, { waitUntil() {} });
  return { reading, send, going };
};
for (const [name, act, want] of [
  ['본인 키 바꾸기', p => changeKey(OP, p.key, freshKey()), 401],
  ['재발급', p => call(OP, 'POST', '/admin/users/' + p.uid + '/rekey'), 401],
  ['이용 정지', p => patch(p.uid, { status: 'paused' }), 403],
  ['지우기', p => call(OP, 'DELETE', '/admin/users/' + p.uid), 401],
]) {
  for (const [path, space, obj] of [
    ['/snaps', 'snaps:', { encSnaps: enc(1) }],
    ['/prefs', 'prefs:', { watch: [{ id: '005930', kind: 'stock' }] }],
    ['/push/subscribe', 'push:', sub('late')],
  ]) {
    const p = await member('늦');
    const h = held('PUT', path, p.hash, obj);
    await h.reading;
    const did = (await act(p)).status;
    h.send();
    const r = await h.going, d = hubs.get('prefs:' + p.uid);
    check(`${name} 뒤에 온 ${path} 본문은 ${want} · 쓰지 않는다`,
      [did, r.status, base.has(space + p.uid), !!(d && d.st.data.get('rec') && d.st.data.get('rec').doc)], [200, want, false, false]);
  }
}
{
  // 마스터의 요청도 같다 — 앱키를 바꾼 뒤에 닿은 본문은 옛 키로 멤버를 만들거나 새 키로 넣은 것을 덮지 못한다.
  let key = 'fake-secret-for-test';
  const names = async () => (await call(OP, 'GET', '/admin/users', { hash: sha(key) })).j.users.map(u => u.name);
  const swap = async nk => { const r = await changeKey(OP, key, nk); key = nk; return r.status; };
  const target = await member('그대로');
  for (const [name, method, path, obj, prep, seen, want] of [
    ['멤버 만들기', 'POST', '/admin/users', { name: '늦은사람' }, null, async () => (await names()).includes('늦은사람'), false],
    ['멤버 정지', 'PATCH', '/admin/users/' + target.uid, { status: 'paused' }, null, async () => rec(target.uid).status, 'active'],
    ['하루 기록', 'PUT', '/snaps', { encSnaps: enc(7) }, () => call(OP, 'PUT', '/snaps', { hash: sha(key), body: { encSnaps: enc(8) } }),
      async () => val(base.get('snaps:' + owner.uid), 'json').ciphertext, 'Y3Q8'],
    ['폰 알림 등록', 'PUT', '/push/subscribe', sub('late-owner'), () => call(OP, 'PUT', '/push/subscribe', { hash: sha(key), body: sub('new-owner') }),
      async () => eps(val(base.get('push:' + owner.uid), 'json')), ['new-owner']],
    ['설정', 'PUT', '/prefs', { watch: [{ id: '000660', kind: 'stock' }] }, null,
      async () => ((await call(OP, 'GET', '/prefs', { hash: sha(key) })).j.watch || []).length, 0],
  ]) {
    const h = held(method, path, sha(key), obj);
    await h.reading;
    const did = await swap(freshKey());
    if (prep) await prep();
    h.send();
    check(`마스터 ${name}: 앱키를 바꾼 뒤에 온 본문은 401 · 그대로다`, [did, (await h.going).status, await seen()], [200, 401, want]);
  }
  check('본문이 너무 크면 413', (await call(OP, 'PUT', '/snaps', { hash: sha(key), body: { encSnaps: 'x'.repeat(140000) } })).status, 413);
  await call(OP, 'DELETE', '/push/subscribe', { hash: sha(key), body: { endpoint: sub('new-owner').endpoint } });
  await swap('fake-secret-for-test');
}

console.log('명단(users:index)에 없는 사람은 들이지 않는다');
{
  const p = await member('정');
  const idx = val(base.get('users:index'), 'json').filter(x => x !== p.uid);
  base.set('users:index', JSON.stringify(idx)); _clearUserCache();
  check('만든 직후에는 명단이 늦게 보여도 들어온다', (await call(OP, 'GET', '/me', { hash: p.hash })).status, 200);
  base.set('user:' + p.uid, JSON.stringify({ ...rec(p.uid), createdAt: new Date(Date.now() - 3600e3).toISOString() })); _clearUserCache();
  check('만든 지 오래됐는데 명단에 없으면 401', (await call(OP, 'GET', '/me', { hash: p.hash })).status, 401);
  base.set('users:index', JSON.stringify(idx.filter(x => x !== owner.uid))); _clearUserCache();
  check('마스터는 명단이 깨져도 잠기지 않는다', (await call(OP, 'GET', '/me')).status, 200);
  base.set('users:index', JSON.stringify([...idx, p.uid])); _clearUserCache();
}

console.log('기준(DO)과 사본(KV)이 어긋난 때 — 잠기지 않는다');
{
  const p = await member('무'), nk = freshKey();
  failPut = k => k === 'user:' + p.uid;
  const r = await changeKey(OP, p.key, nk);
  failPut = null; _clearUserCache();
  check('기록을 못 쓰면 502', r.status, 502);
  check('지금 앱키가 그대로 통한다 · 새 키는 401', [(await call(OP, 'PUT', '/snaps', { hash: p.hash, body: { encSnaps: enc(1) } })).status,
    (await call(OP, 'GET', '/me', { hash: sha(nk) })).status], [200, 401]);

  const q = await member('기'), nk2 = freshKey();
  failPut = k => { if (k !== 'user:' + q.uid) return false; doDown = true; return true; };   // 되돌리기도 못 한 때
  await changeKey(OP, q.key, nk2);
  failPut = null; doDown = false; _clearUserCache();
  check('기준만 새 키인 채 멈춰도 새 키로 들어오고 저장된다', [(await call(OP, 'GET', '/me', { hash: sha(nk2) })).status,
    (await call(OP, 'PUT', '/snaps', { hash: sha(nk2), body: { encSnaps: enc(1) } })).status], [200, 200]);

  doDown = true;
  check('설정 저장소가 안 되면 멤버 저장은 503', (await call(OP, 'PUT', '/snaps', { hash: p.hash, body: { encSnaps: enc(2) } })).status, 503);
  check('마스터 저장은 KV 기록으로 확인하고 받는다', (await call(OP, 'PUT', '/snaps', { body: { encSnaps: enc(2) } })).status, 200);
  check('멤버 정지는 503 · 아무것도 안 바뀐다', [(await patch(p.uid, { status: 'paused' })).status, rec(p.uid).status], [503, 'active']);
  doDown = false;

  let n = 0;
  doFault = path => (path === 'POST /auth' && ++n === 2 ? 'lost' : null);   // 1 = 저장 전 확인 · 2 = 바꾸기
  const nk3 = freshKey(), lost = await changeKey(OP, p.key, nk3);
  doFault = null; _clearUserCache();
  check('바꾸기 답을 잃어도 한 번 더 물어 끝낸다 · 새 키로 들어온다', [lost.status, n > 2, (await call(OP, 'GET', '/me', { hash: sha(nk3) })).status], [200, true, 200]);

  // 바꾸기 답을 한 번 잃고 기록까지 못 쓴 때 — 되돌릴 앞 키를 모르므로 새 키를 그대로 살려 둔다
  const y = await member('신2'), nk4 = freshKey();
  n = 0;
  doFault = path => (path === 'POST /auth' && ++n === 2 ? 'lost' : null);
  failPut = k => k === 'user:' + y.uid;
  const both = await changeKey(OP, y.key, nk4);
  doFault = null; failPut = null; _clearUserCache();
  check('답도 잃고 기록도 못 쓰면 502 · 그래도 새 키로 들어와 저장된다', [both.status, (await call(OP, 'GET', '/me', { hash: sha(nk4) })).status,
    (await call(OP, 'PUT', '/snaps', { hash: sha(nk4), body: { encSnaps: enc(1) } })).status], [502, 200, 200]);

  // 바꾸다 끊기면 사본에는 앞 키 · 앞 상태가 남는다 — 5분이 지난 뒤 그 사람이 들어오거나 저장하면 사본을 고쳐, 읽기도 기준과 같아진다
  const realNow = Date.now; let later = 0; Date.now = () => realNow() + later;
  const read = async k => { _clearUserCache(); return (await call(OP, 'GET', '/me', { hash: sha(k) })).status; };
  const save = async (k, i) => (await call(OP, 'PUT', '/snaps', { hash: sha(k), body: { encSnaps: enc(i) } })).status;
  const w = await member('신3');
  doFault = path => (path === 'POST /auth' ? 'lost' : null);
  const cut = await call(OP, 'PATCH', '/admin/users/' + w.uid, { body: { status: 'paused' } });
  doFault = null;
  check('답을 끝내 못 받은 이용 정지는 503 · 저장은 바로 막힌다', [cut.status, await save(w.key, 1)], [503, 403]);
  let copies = 0;
  failPut = k => { if (k === 'user:' + y.uid || k === 'user:' + w.uid) copies++; return false; };
  await read(nk4); await save(w.key, 2);
  check('5분이 안 됐으면 사본을 다시 쓰지 않는다(늦게 보이는 것뿐일 수 있다)', copies, 0);
  later = 6 * 60_000;
  check('5분 뒤 새 키로 들어오면 앞 키로는 읽지도 못한다', [await read(nk4), await read(y.key), await read(nk4)], [200, 401, 200]);
  check('5분 뒤 정지된 사람이 저장하면 읽기도 막힌다', [await save(w.key, 3), await read(w.key)], [403, 403]);
  for (let i = 0; i < 5; i++) { await read(y.key); await read(nk4); await save(w.key, 4 + i); }
  check('사본은 한 번씩만 고쳐 쓴다', copies, 2);
  failPut = null; Date.now = realNow;

  // 새 코드가 올라가는 몇 초 동안 객체가 아직 옛 코드여도(자격 경로를 모른다) KV 기록으로 같은 규칙을 돌린다
  const v = await member('신4'), nk5 = freshKey();
  doFault = path => (path === 'POST /auth' || path === 'POST /quota' ? 'old' : null);
  const roll = [await save(v.key, 1), (await changeKey(OP, v.key, nk5)).status, await read(v.key), await save(nk5, 2),
    (await call(OP, 'PATCH', '/admin/users/' + v.uid, { body: { status: 'paused' } })).status, await read(nk5), await save(nk5, 3)];
  doFault = null;
  check('배포 중에도 저장 · 앱키 바꾸기 · 이용 정지가 된다', roll, [200, 200, 401, 200, 200, 403, 403]);

  // 화면이 먼저 끊어져도 끝까지 마치게 Worker 에 맡긴다(waitUntil)
  const kept = [], ctx = { waitUntil: p => { kept.push(p); } };
  const send = (method, path, body, hash) => worker.fetch(new Request('https://w.test' + path, { method,
    headers: { 'content-type': 'application/json', ...(hash ? { 'X-Sync-Key-Hash': hash } : {}) }, body: JSON.stringify(body) }), OP, ctx);
  const done = async () => (await Promise.all(kept.splice(0))).filter(x => x instanceof Response).map(x => x.status);
  await send('PATCH', '/admin/users/' + w.uid, { status: 'active' }, OWNER);
  const viaAdmin = await done();
  await send('POST', '/sync-key', { currentKey: nk4, newKey: freshKey() });
  check('이용 정지 · 앱키 바꾸기는 화면이 끊어져도 끝까지 마친다', [viaAdmin, await done()], [[200], [200]]);

  // 사본을 고쳐 쓰는 일이 한 번 실패해도 다시 한다: 늦게 끝난 키 바꾸기 → 그 사이의 정지로 되돌려 쓰기(첫 시도 실패)
  const z = await member('경');
  let hit, open, puts = 0;
  const reached = new Promise(r => { hit = r; });
  gate = { key: 'user:' + z.uid, hit, open: new Promise(r => { open = r; }) };
  const going = changeKey(MEM, z.key, freshKey());
  await reached;
  await patch(z.uid, { status: 'paused' });
  failPut = k => k === 'user:' + z.uid && ++puts === 2;
  open(); await going;
  failPut = null; _clearUserCache();
  check('되돌려 쓰기가 한 번 실패해도 정지가 남는다', [puts >= 3, rec(z.uid).status], [true, 'paused']);
}

console.log('지우는 중에 설정 저장소가 안 되면');
{
  const del = uid => call(OP, 'DELETE', '/admin/users/' + uid);
  const join = async name => { const p = await member(name); await call(OP, 'PUT', '/prefs', { hash: p.hash, body: { watch: [{ id: '005930', kind: 'stock' }] } }); return p; };
  const store = uid => [...hubs.get('prefs:' + uid).st.data.keys()].sort();
  const p = await join('신');
  doDown = true;
  check('끝까지 안 되면 지우되 남은 것을 알린다', (await del(p.uid)).j, { ok: true, prefsLeft: true });
  doDown = false; _clearUserCache();
  check('그래도 그 사람은 못 들어온다', (await call(OP, 'GET', '/me', { hash: p.hash })).status, 401);
  let n = 0;
  const q = await join('임');
  doFault = path => (path === 'DELETE /doc' && ++n === 1 ? 'no' : null);
  check('비우기가 한 번 실패하면 다시 한다', [(await del(q.uid)).j, store(q.uid)], [{ ok: true }, ['auth']]);
  const s = await join('계');
  freeze();
  doFault = path => (path === 'POST /auth' ? 'no' : null);
  const d = await del(s.uid);
  doFault = null; last = null;
  check('지움 표시를 먼저 못 남겨도 비울 때 남긴다', [d.j, store(s.uid)], [{ ok: true }, ['auth']]);
  check('늦게 보이는 지역에서 저장 · 키 바꾸기 거절', [(await call(MEM, 'PUT', '/snaps', { hash: s.hash, body: { encSnaps: enc(1) } })).status, (await changeKey(MEM, s.key, freshKey())).status], [401, 401]);
  thaw();
}

console.log('README 「마지막 복구」 — 예비 앱키 해시를 KV 에 손으로 넣는다');
{
  const bk = await call(OP, 'POST', '/admin/backup-key', { body: { currentKey: 'fake-secret-for-test' } });
  check('예비 앱키 200', bk.status, 200);
  const tmp = 'temporary-recovery-key-1234', th = sha(tmp);
  base.set('user:' + owner.uid, JSON.stringify({ ...rec(owner.uid), backupKeyHash: th }));
  base.set('ukey:' + th, owner.uid); _clearUserCache();
  check('손으로 넣은 예비 앱키로 들어온다', (await call(OP, 'GET', '/me', { hash: th })).j.viaBackup, true);
  const nk = 'owner-picked-new-key-1234';
  check('그 키로 마스터 앱키를 새로 정한다', (await changeKey(OP, tmp, nk)).status, 200);
  check('새 마스터 앱키로 저장된다', (await call(OP, 'PUT', '/snaps', { hash: sha(nk), body: { encSnaps: enc(1) } })).status, 200);
  check('옛 마스터 앱키는 401', (await call(OP, 'GET', '/me')).status, 401);
  // KV 사본을 못 써 DO 가 몇 판 앞서 있어도, README 대로 판(rev)에 100 을 더해 고치면 손으로 넣은 값이 이긴다
  const tmp2 = 'temporary-recovery-key-5678', th2 = sha(tmp2), cur = rec(owner.uid);
  const { hub } = hubs.get('prefs:' + owner.uid) || { hub: {} };
  hub.auth = { ...hub.auth, rev: cur.rev + 3, backupKeyHash: undefined };
  base.set('user:' + owner.uid, JSON.stringify({ ...cur, backupKeyHash: th2, rev: cur.rev + 100 }));
  base.set('ukey:' + th2, owner.uid); _clearUserCache();
  check('판에 100 을 더해 고친 예비 앱키로 저장까지 된다', (await call(OP, 'PUT', '/snaps', { hash: th2, body: { encSnaps: enc(2) } })).status, 200);
  check('되돌리기', (await changeKey(OP, nk, 'fake-secret-for-test')).status, 200);
}

console.log('본인 키 바꾸기 — 폰 알림 등록을 비우고, 바꾼 기기는 다시 등록한다');
{
  const p = await member('경');
  await call(OP, 'PUT', '/push/subscribe', { hash: p.hash, body: sub('other') });
  check('바꾸기 전 등록 1', eps(await allSubs(p.uid)), ['other']);
  const nk = freshKey();
  freeze();                            // 멤버 쪽은 한동안 옛 등록 목록을 본다
  check('키 바꾸기 200', (await changeKey(OP, p.key, nk)).status, 200);
  check('옛 키로 넣은 등록에는 더 보내지 않는다', eps(await allSubs(p.uid)), []);
  // 바꾼 기기가 곧바로 다시 등록한다 — 늦게 보이는 지역에서 옛 목록과 합쳐져도 옛 등록은 살아나지 않는다.
  mine.set('ukey:' + sha(nk), base.get('ukey:' + sha(nk))); mine.set('user:' + p.uid, base.get('user:' + p.uid));
  const put1 = await call(MEM, 'PUT', '/push/subscribe', { hash: sha(nk), body: sub('mine') });
  check('다시 등록 200 · 처음 보는 주소 · 1대', [put1.status, put1.j.known, put1.j.count], [200, false, 1]);
  thaw();
  check('보내는 곳 = 다시 등록한 기기뿐', eps(await allSubs(p.uid)), ['mine']);
  check('발송기가 받는 모양은 그대로(주소 · 만료 · 열쇠)', Object.keys((await allSubs(p.uid))[0]).sort(), ['endpoint', 'expirationTime', 'keys']);
  check('화면의 기기 수도 1', (await call(OP, 'GET', '/push/subscribe', { hash: sha(nk) })).j.count, 1);
  check('운영자 목록의 기기 수도 1', (await call(OP, 'GET', '/admin/users')).j.users.find(u => u.uid === p.uid).pushCount, 1);
}
{
  // 지우기는 답하기 전에 끝난다 — 답을 받은 기기가 넣은 새 등록이 뒤늦게 지워지지 않는다.
  const p = await member('신'), nk = freshKey();
  await call(OP, 'PUT', '/push/subscribe', { hash: p.hash, body: sub('old') });
  const order = [];
  const slow = { ...opKV, delete: async k => { await new Promise(r => setTimeout(r, 30)); base.delete(k); order.push('del ' + k.split(':')[0]); } };
  const env = { ...OP, ECON_PORTFOLIO: slow };
  await changeKey(env, p.key, nk);
  order.push('답');
  await call(env, 'PUT', '/push/subscribe', { hash: sha(nk), body: sub('new') });
  await new Promise(r => setTimeout(r, 80));
  check('push 지우기가 답보다 먼저 끝난다', order.indexOf('del push') >= 0 && order.indexOf('del push') < order.indexOf('답'), true);
  check('새 등록이 남아 있다', eps(await allSubs(p.uid)), ['new']);
}
{
  // 마스터도 같은 규칙이다(단수 경로 /push/subscriptions · 정리 /push/prune).
  const RK = { 'X-Push-Read-Key': 'fake-push-read-key' };
  await call(OP, 'PUT', '/push/subscribe', { body: sub('o-old') });
  const nk = 'owner-picked-second-key-5678';
  await changeKey(OP, 'fake-secret-for-test', nk);
  await call(OP, 'PUT', '/push/subscribe', { hash: sha(nk), body: sub('o-new') });
  const g = await call(OP, 'GET', '/push/subscriptions', { hash: null, headers: RK });
  check('마스터: 다시 등록한 기기뿐', eps(g.j.subs), ['o-new']);
  const pr = await call(OP, 'PUT', '/push/prune', { hash: null, headers: RK, body: { endpoints: [sub('o-new').endpoint] } });
  check('정리(prune)도 그대로 된다', [pr.j.removed, pr.j.count], [1, 0]);
  await changeKey(OP, nk, 'fake-secret-for-test');
}

console.log('이용 정지 — 그 사람 폰 알림 등록을 비운다');
{
  const a = await member('임'), b = await member('계');
  await call(OP, 'PUT', '/push/subscribe', { hash: a.hash, body: sub('shared-phone') });
  await patch(a.uid, { name: '임2' });
  check('이름만 바꾸면 등록은 그대로', eps(await allSubs(a.uid)), ['shared-phone']);
  const before = base.get('push:' + a.uid);
  await patch(a.uid, { status: 'paused' });
  check('정지하면 등록 칸을 지운다', base.has('push:' + a.uid), false);
  base.set('push:' + a.uid, before);   // 지운 칸이 다른 지역에서 아직 보이는 때 — 그래도 아래 규칙은 같다
  await call(OP, 'PUT', '/push/subscribe', { hash: b.hash, body: sub('shared-phone') });
  await patch(a.uid, { status: 'active' });
  check('정지를 풀어도 앞사람 칸에 그 기기가 없다', [eps(await allSubs(a.uid)), eps(await allSubs(b.uid))], [[], ['shared-phone']]);
  await call(OP, 'PUT', '/push/subscribe', { hash: a.hash, body: sub('own-phone') });
  check('풀린 뒤 앱을 열면 다시 등록된다', eps(await allSubs(a.uid)), ['own-phone']);
}

if (fails) { console.log(`\n${fails}건 실패`); process.exit(1); }
console.log('\n전부 통과');
