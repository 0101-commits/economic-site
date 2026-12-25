// 사람 표 — 입장 키 · uid · 해석기 · 마이그레이션. (Workers KV: env.ECON_PORTFOLIO)
// KV 칸: user:<uid> · ukey:<keyHash> = uid · users:index = [uid,…]
// 주의: KV .list() 는 쓰지 않는다(무료 한도). worker.js 를 import 하지 않는다(순환 방지).
// 상태 · 키의 기준은 그 사람 설정 DO(prefs.js PrefsHub 의 auth)이고 user:<uid> 는 사본이다(KV 는 다른 지역에서 1분 넘게 옛 값이 보일 수 있다).
//   바꾸는 함수는 모두 askAuth(DO) → KV 차례로 한다.
import { authOf, authStep, callPrefsHub, kstDay } from './prefs.js';

export const ENTRY_ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'; // 31자
const UID_ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789'; // 36자
const ENTRY_RE = /^ECOM[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{12}$/;

export async function sha256Hex(s) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(String(s)));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}

// 상수 시간 비교 — 앞에서부터 몇 글자가 맞는지 응답 시간으로 새지 않게.
export function hexEq(a, b) {
  a = String(a); b = String(b);
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

export function normalizeEntryKey(raw) {
  const s = String(raw == null ? '' : raw);
  const squeezed = s.replace(/[\s-]+/g, '').toUpperCase();
  if (ENTRY_RE.test(squeezed)) {
    return `ECOM-${squeezed.slice(4, 8)}-${squeezed.slice(8, 12)}-${squeezed.slice(12, 16)}`;
  }
  return s.trim();
}

// 거절 표본: limit(알파벳 길이의 배수) 미만인 바이트만 받아 편향을 없앤다.
function randomChars(alphabet, n) {
  const m = alphabet.length;
  const limit = 256 - (256 % m);
  let out = '';
  while (out.length < n) {
    const buf = new Uint8Array(32);
    crypto.getRandomValues(buf);
    for (const b of buf) {
      if (b < limit) { out += alphabet[b % m]; if (out.length === n) break; }
    }
  }
  return out;
}

export function newEntryKey() {
  const c = randomChars(ENTRY_ALPHABET, 12);
  return `ECOM-${c.slice(0, 4)}-${c.slice(4, 8)}-${c.slice(8, 12)}`;
}
export function newUid() { return randomChars(UID_ALPHABET, 12); }

// ---- 캐시 ----
const CACHE_TTL_MS = 60_000, REJECT_MAX = 500;
const cache = new Map(); // keyHash → {result, at} — 통과한 키
const rejected = new Map(); // 거절한 키 — 아무 해시나 들어오므로 500개까지만 기억한다
let indexCache = null; // {kv, index, at} — 로그인 확인용 명단(고치는 곳은 늘 새로 읽는다)
export function _clearUserCache() { cache.clear(); rejected.clear(); indexCache = null; }

const kvGet = (env, k) => env.ECON_PORTFOLIO.get(k, 'json');
const kvGetRaw = (env, k) => env.ECON_PORTFOLIO.get(k);
const kvPut = (env, k, v) => env.ECON_PORTFOLIO.put(k, typeof v === 'string' ? v : JSON.stringify(v));
const kvDel = (env, k) => env.ECON_PORTFOLIO.delete(k);

async function readIndex(env) { return await kvGet(env, 'users:index'); }
async function loginIndex(env) {
  const c = indexCache;
  if (c && c.kv === env.ECON_PORTFOLIO && Date.now() - c.at < CACHE_TTL_MS) return c.index;
  const index = await readIndex(env);
  if (Array.isArray(index)) indexCache = { kv: env.ECON_PORTFOLIO, index, at: Date.now() };
  return index;
}

// 자격 검사 · 바꾸기 — 그 사람 설정 DO 에 묻는다(want 는 prefs.js authStep). 답 { auth, prev } 또는 { error, status }.
//   DO 바인딩이 없거나(시험 · 옛 배포) 배포 중이라 객체가 아직 옛 코드면(404) KV 기록만으로 같은 규칙을 돌린다. DO 가 안 되면 503(down).
export async function askAuth(env, rec, want) {
  const kv = authOf(rec);
  if (env.PREFS) {
    for (let left = 2; ; left--) { // 한 번 더 묻는다(배포 때마다 객체가 다시 뜬다). 답만 잃은 바꾸기는 두 번 해도 결과가 같다(authStep).
      let r = null;
      try { r = await callPrefsHub(env, `prefs:${rec.uid}`, '/auth', { method: 'POST', body: JSON.stringify({ kv, ...want }) }); }
      catch (_) { /* 아래 */ }
      if (r && r.status === 200 && r.j) {
        // 바꾸다 끊겨 뒤처진 사본을 고쳐 쓴다(DO 가 5분에 한 번만 알려 준다) — 앞 키 · 앞 상태로 계속 읽히지 않게.
        if (r.j.late) await putUserCopy(env, rec, r.j.late).catch(() => {});
        return r.j;
      }
      if (r && r.status === 404) break;
      if (left <= 1) return { error: 'prefs_unavailable', status: 503, down: true };
    }
  }
  return authStep(null, kv, want);
}
// 사본에 적을 기록 — 자격 칸은 늘 기준 것으로 덮는다(빈 칸은 적지 않는다).
function withAuth(rec, a) {
  const out = { ...rec, rev: a.rev, status: a.status, keyHash: a.keyHash };
  for (const k of ['backupKeyHash', 'keySelf', 'pushRev']) { if (a[k]) out[k] = a[k]; else delete out[k]; }
  return out;
}
// 사본 쓰기 — 쓴 뒤 기준을 다시 본다. 그 사이 판이 올라갔으면(정지 · 재발급 · 지우기) 새 판으로 고쳐 써, 늦게 끝난 쓰기가 운영자 결정을 덮지 않게 한다.
async function putUserCopy(env, rec, auth) {
  let copy = withAuth(rec, auth);
  await kvPut(env, `user:${rec.uid}`, copy);
  for (let i = 0; env.PREFS && i < 3; i++) {
    const now = await askAuth(env, copy, {});
    if (now.error === 'not_found') { // 그 사이 지워졌다
      await kvDel(env, `ukey:${auth.keyHash}`); await kvDel(env, `user:${rec.uid}`);
      break;
    }
    if (now.error || now.auth.rev === copy.rev) break;
    await new Promise(r => setTimeout(r, 1100)); // KV 는 같은 칸에 1초에 한 번만 쓸 수 있다
    const next = withAuth(rec, now.auth);
    try { await kvPut(env, `user:${rec.uid}`, next); copy = next; } catch (_) { /* 다음 바퀴에 다시 */ }
  }
  return copy;
}
// 폰 알림 등록 목록에서 지금도 쓰는 것만 — 키 바꾸기 · 재발급 · 정지 전에 넣은 등록(r 이 pushRev 보다 낮다)은 어디서 읽어도 뺀다.
export const liveSubs = (subs, u) => (Array.isArray(subs) ? subs : []).filter(s => (Number(s && s.r) || 0) >= (Number(u && u.pushRev) || 0));

export async function resolveUser(env, keyHash, legacyHash) {
  const hit = cache.get(keyHash) || rejected.get(keyHash);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.result;
  const result = await resolveUncached(env, keyHash, legacyHash);
  // 사람 표가 없을 때(legacy)의 답은 캐시하지 않는다 — 옛 키 바꾸기·시크릿 교체가 바로 반영돼야 한다.
  if (result._legacyMode || result.status === 503) return result;
  cache.delete(keyHash); rejected.delete(keyHash);
  (result.user ? cache : rejected).set(keyHash, { result, at: Date.now() });
  if (rejected.size > REJECT_MAX) rejected.delete(rejected.keys().next().value);
  return result;
}

const CREATE_GRACE_MS = 10 * 60_000;
// legacyHash = 옛 동기화 키의 해시, 또는 그것을 읽는 함수(사람 표가 없을 때만 부른다).
async function resolveUncached(env, keyHash, legacyHash) {
  const index = await loginIndex(env);
  if (!Array.isArray(index)) {
    if ((await kvGetRaw(env, 'auth:migrated')) === '1') return { status: 503, error: 'users_index_missing' }; // 닫힌 채로 실패
    const legacy = typeof legacyHash === 'function' ? await legacyHash() : legacyHash;
    if (keyHash && legacy && hexEq(keyHash, legacy)) {
      return { user: { uid: keyHash.slice(0, 16), role: 'owner', status: 'active', name: '마스터', legacy: true }, _legacyMode: true };
    }
    return { status: 401, error: 'unauthorized', _legacyMode: true, noKey: !legacy };
  }
  const uid = keyHash ? await kvGetRaw(env, `ukey:${keyHash}`) : null;
  if (!uid) return { status: 401, error: 'unauthorized' };
  let rec = await kvGet(env, `user:${uid}`);
  if (!rec) return { status: 401, error: 'unauthorized' };
  // 명단에 없는 사람은 들이지 않는다. 방금 만든 사람은 명단이 늦게 보일 수 있어 10분은 기록만 보고, 마스터는 명단이 깨져도 잠그지 않는다.
  if (rec.role !== 'owner' && !index.includes(uid) && !(Date.now() - Date.parse(rec.createdAt) < CREATE_GRACE_MS)) {
    return { status: 401, error: 'unauthorized' };
  }
  // ukey: 칸만 믿지 않는다 — 재발급 · 예비 키 재발급 중 옛 ukey: 지우기가 실패해 남아도, 기록의 키와 맞지 않으면 401.
  const holds = r => hexEq(keyHash, r.keyHash) || (!!r.backupKeyHash && hexEq(keyHash, r.backupKeyHash));
  if (!holds(rec) && env.PREFS) { // 키를 막 바꿔 사본이 아직 옛것일 수 있다 — 기준에 한 번 묻는다
    const r = await askAuth(env, rec, { expect: keyHash });
    if (r.auth) rec = withAuth(rec, r.auth);
  }
  if (!holds(rec)) return { status: 401, error: 'unauthorized' };
  if (rec.status === 'paused') return { status: 403, error: 'paused' };
  return { user: { ...rec, viaBackup: !!rec.backupKeyHash && hexEq(keyHash, rec.backupKeyHash) } };
}

async function insertUser(env, { name, role, keyHash, uid = newUid() }) {
  const user = {
    uid, name, role, status: 'active', keyHash, createdAt: new Date().toISOString(),
  };
  await kvPut(env, `user:${uid}`, user);
  await kvPut(env, `ukey:${keyHash}`, uid);
  const index = (await readIndex(env)) || [];
  if (!index.includes(uid)) index.push(uid);
  await kvPut(env, 'users:index', index);
  _clearUserCache();
  return user;
}

export async function createUser(env, { name, role = 'member' }) {
  const key = newEntryKey();
  const keyHash = await sha256Hex(normalizeEntryKey(key));
  if (!Array.isArray(await readIndex(env))) return { status: 409, error: "no_owner" };
  const user = await insertUser(env, { name, role, keyHash });
  return { user, key };
}

export async function listUsers(env) {
  const index = (await readIndex(env)) || [];
  const out = [];
  for (const uid of index) { const u = await kvGet(env, `user:${uid}`); if (u) out.push(u); }
  return out;
}

export async function patchUser(env, uid, { name, status } = {}) {
  const u = await kvGet(env, `user:${uid}`);
  if (!u) return { status: 404, error: 'not_found' };
  if (status !== undefined && status !== "active" && status !== "paused") return { status: 400, error: "bad_patch" };
  if (name !== undefined) {
    const n = typeof name === "string" ? name.trim() : "";
    if (n.length < 1 || n.length > 20) return { status: 400, error: "bad_patch" };
    u.name = n;
  }
  const pause = status === 'paused';
  const r = await askAuth(env, u, status === undefined ? {} : { set: { status }, dropPush: pause });
  if (r.error) return r;
  let user;
  try {
    if (status === 'active') await kvPut(env, `ukey:${r.auth.keyHash}`, uid); // 정지할 때 기록을 못 써서 지웠을 수 있다
    user = await putUserCopy(env, u, r.auth);
  } catch (e) {
    if (!pause) throw e;
    // 기록을 못 써도 접속은 막는다 — 기준은 이미 정지라 저장이 막혔고, 키 칸을 지우면(지우기 한도는 쓰기와 따로다) 읽기도 막힌다.
    await kvDel(env, `ukey:${r.auth.keyHash}`);
  }
  // 정지한 사람의 폰 알림 등록을 비운다 — 그 기기를 다른 사람이 이어 쓸 수 있다. 정지를 푼 뒤 앱을 열면 다시 등록된다.
  if (pause) await kvDel(env, `push:${uid}`).catch(() => {});
  _clearUserCache();
  if (!user) return { status: 502, error: 'pause_not_saved', message: '접속은 막았지만 기록을 저장하지 못했습니다. 잠시 뒤 이용 정지를 한 번 더 눌러 주세요.' };
  return { user };
}

export async function rekeyUser(env, uid) {
  const u = await kvGet(env, `user:${uid}`);
  if (!u) return { status: 404, error: 'not_found' };
  // 마스터 자신은 여기서 재발급하지 않는다 — 앱키 해시만 얻은 사람이 새 앱키를 받아 주인을 내쫓을 수 있다.
  // 마스터는 원문을 아는 사람만 되는 /sync-key 로 바꾼다(12-23 보안 점검).
  if (u.role === 'owner') return { status: 403, error: 'owner_rekey_forbidden' };
  const key = newEntryKey();
  const keyHash = await sha256Hex(normalizeEntryKey(key));
  // 예비 키(backupKeyHash)는 별도 자격이라 rekeyUser 가 건드리지 않는다(재발급은 issueBackupKey).
  // 재발급 = 키를 잃었거나 도난당함 → 그 키로 넣어 둔 폰 알림 구독도 끊는다(새 키로 기기마다 다시 켠다).
  const r = await askAuth(env, u, { set: { keyHash, keySelf: false }, dropPush: true });
  if (r.error) return r;
  try {
    await kvPut(env, `ukey:${keyHash}`, uid);
    await putUserCopy(env, u, r.auth);
  } finally { // 새 키를 못 적어도 옛 키는 끊는다 — 운영자가 다시 누르면 새 키가 나온다
    await dropOldKeys(env, uid, [u.keyHash, r.prev.keyHash], keyHash);
    _clearUserCache();
  }
  return { key };
}
// 바뀐 키 칸과 폰 알림 등록 치우기 — 남아도 쓰이지 않는다(기록의 키 · pushRev 와 맞춰 본다). 그래서 실패해도 바꾸기는 끝난 것이다.
async function dropOldKeys(env, uid, hashes, keep) {
  for (const h of new Set(hashes)) if (h && h !== keep) await kvDel(env, `ukey:${h}`).catch(() => {});
  await kvDel(env, `push:${uid}`).catch(() => {});
}

// 지우기는 여러 번 해도 된다 — 명단을 못 고치고 멈췄으면 사람 기록을 남겨 목록에 그대로 보이게 하고, 다시 누르면 이어서 끝낸다.
export async function deleteUser(env, uid) {
  const u = await kvGet(env, `user:${uid}`);
  if (!u && !((await readIndex(env)) || []).includes(uid)) return { status: 404, error: 'not_found' };
  // 기록이 없어 누구인지 모르면, 마스터가 따로 확인될 때만 잇는다.
  if (u ? u.role === 'owner' : ((await getOwner(env)) || { uid }).uid === uid) return { status: 403, error: 'owner_undeletable' };
  // 기준에 지움 표시를 먼저 남긴다. DO 가 안 되면 그대로 잇는다 — 명단에서 빠지면 로그인되지 않는다(resolveUncached).
  const r = await askAuth(env, u || { uid }, { set: { deleted: true } });
  for (const x of [u, r.prev]) for (const h of x ? [x.keyHash, x.backupKeyHash] : []) if (h) await kvDel(env, `ukey:${h}`);
  const days = Array.from({ length: 32 }, (_, i) => `hold:${uid}:prev:${kstDay(Date.now() - i * 86400000)}`); // 보유 이전 판(30일 보관)
  await Promise.all([...['prefs', 'push', 'hold', 'snaps', 'fired', 'aiq', 'seen'].map(p => `${p}:${uid}`), ...days].map(k => kvDel(env, k)));
  _clearUserCache();
  try { await kvPut(env, 'users:index', ((await readIndex(env)) || []).filter(x => x !== uid)); }
  catch (_) {
    return { status: 502, error: 'delete_not_saved', message: '접속은 막고 자료도 지웠지만 명단에서 빼지 못했습니다. 잠시 뒤 지우기를 한 번 더 눌러 주세요.' };
  }
  await kvDel(env, `user:${uid}`);
  _clearUserCache();
  return { ok: true };
}

// currentKey = 지금 마스터 앱키 원문. 앱키 해시만 얻은 사람이 예비 앱키를 새로 받아 마스터를 바꾸지 못하게 한다(12-23 보안 점검).
// 예비 앱키로 들어온 상태에서는 만들 수 없다 — 먼저 /sync-key 로 마스터 앱키를 새로 정한다.
export async function issueBackupKey(env, ownerUid, currentKey) {
  const u = await kvGet(env, `user:${ownerUid}`);
  if (!u || u.role !== 'owner') return { status: 404, error: 'not_found' };
  const cur = typeof currentKey === 'string' ? normalizeEntryKey(currentKey) : '';
  const key = newEntryKey();
  const keyHash = await sha256Hex(normalizeEntryKey(key));
  const r = await askAuth(env, u, { expect: cur ? await sha256Hex(cur) : '', keyOnly: true, set: { backupKeyHash: keyHash } });
  if (r.error) return r.down ? r : { status: 403, error: 'current_key_wrong' };
  await kvPut(env, `ukey:${keyHash}`, ownerUid);
  await putUserCopy(env, u, r.auth);
  for (const h of new Set([u.backupKeyHash, r.prev.backupKeyHash])) if (h && h !== keyHash) await kvDel(env, `ukey:${h}`); // 이전 예비 키 폐기
  _clearUserCache();
  return { key };
}

// 마지막 접속일은 user 기록이 아니라 자기 칸 seen:<uid> 에만 쓴다(뜨거운 경로가 user 기록을 다시 쓰면 멈춤·삭제와 경합한다).
export async function readSeen(env, uid) { return await kvGetRaw(env, `seen:${uid}`); }

export async function touchSeen(env, user, kstDay) {
  if (!user || user.legacy || user._seenDay === kstDay) return;
  user._seenDay = kstDay; // 캐시된 같은 객체라 이 isolate 에선 하루 한 번만 읽는다
  if ((await kvGetRaw(env, `seen:${user.uid}`)) === kstDay) return;
  await kvPut(env, `seen:${user.uid}`, kstDay);
}

async function copyKey(env, from, to, opts) {
  const v = await kvGetRaw(env, from);
  if (v != null) await (opts ? env.ECON_PORTFOLIO.put(to, v, opts) : env.ECON_PORTFOLIO.put(to, v));
}

// 복사를 모두 끝낸 뒤 user · ukey · users:index 를 마지막에 쓴다(index = "이전 끝" 표시).
// 중간에 실패하면 다음 호출이 처음부터 다시 복사한다(같은 값 덮어쓰기라 안전).
export async function migrateOwner(env, legacyHash) {
  const idx = await readIndex(env);
  if (Array.isArray(idx)) {
    let uid = await kvGetRaw(env, `ukey:${legacyHash}`);
    if (!uid) { const o = (await listUsers(env)).find(u => u.role === 'owner'); uid = o && o.uid; }
    if (uid) {
      if (!(await kvGetRaw(env, 'auth:migrated'))) await kvPut(env, 'auth:migrated', '1');
      return { uid, created: false };
    }
  }
  const uid = newUid();
  const h16 = legacyHash.slice(0, 16);
  await copyKey(env, `prefs:${h16}`, `prefs:${uid}`);
  await copyKey(env, `push:${h16}`, `push:${uid}`);
  await copyKey(env, `fired:${h16}`, `fired:${uid}`);
  await copyKey(env, "portfolio:encHoldings", `hold:${uid}`);
  const kstNow = Date.now() + 9 * 3600 * 1000;
  for (let i = 0; i < 30; i++) {
    const day = new Date(kstNow - i * 86400000).toISOString().slice(0, 10);
    const expirationTtl = Math.max(1, 30 - i) * 86400;
    await copyKey(env, `portfolio:encHoldings:prev:${day}`, `hold:${uid}:prev:${day}`, { expirationTtl });
  }
  await insertUser(env, { name: "마스터", role: "owner", keyHash: legacyHash, uid });
  await kvPut(env, 'auth:migrated', '1'); // index 다음 — 영구 이전 표시
  return { uid, created: true };
}

export async function getOwner(env) {
  const index = await readIndex(env);
  if (!Array.isArray(index)) return null;
  for (const uid of index) { const u = await kvGet(env, `user:${uid}`); if (u && u.role === 'owner') return u; }
  return null;
}

// 본인 키 바꾸기 — provenHash = 이 요청이 원문으로 증명한 지금 키의 해시. 기준(DO)의 키가 그대로이고 이용 중일 때만 바뀐다.
// 새 ukey 를 먼저 쓰고 옛 ukey 를 마지막에 지운다(중간 실패해도 어느 한쪽 키로는 들어올 수 있다).
// 옛 키로 넣어 둔 폰 알림 구독도 끊는다 — 키가 새어 바꾸는 때, 그 사이 등록된 기기로 알림이 계속 가지 않게.
//   바꾼 기기는 답을 받은 뒤 스스로 다시 등록한다. 그 등록을 지우지 않도록 여기서 지우기를 끝내고 답한다.
export async function setUserKeyHash(env, uid, newHash, provenHash) {
  const u = await kvGet(env, `user:${uid}`);
  if (!u) return { status: 404, error: 'not_found' };
  await kvPut(env, `ukey:${newHash}`, uid);
  const r = await askAuth(env, u, { expect: provenHash || u.keyHash, set: { keyHash: newHash, keySelf: true }, dropPush: true });
  if (r.error) {
    if (!r.down) await kvDel(env, `ukey:${newHash}`); // DO 답을 못 받았으면 바뀌었을 수도 있다 — 새 키 칸을 남긴다(기준과 안 맞으면 쓰이지 않는다)
    return r;
  }
  try { await putUserCopy(env, u, r.auth); }
  catch (e) {
    // 사본을 못 썼다 — 지금 앱키가 계속 통하도록 기준을 되돌린다. 되돌리지 못하면 새 키로 들어올 수 있게 새 키 칸을 남긴다.
    //   바꾸기 답을 한 번 잃었으면 prev 가 이미 새 키다 — 앞 키를 모르니 되돌리지 않는다.
    const { keyHash, keySelf, pushRev } = r.prev;
    const back = keyHash === newHash ? r.prev
      : await askAuth(env, withAuth(u, r.auth), { expect: newHash, set: { keyHash, keySelf, pushRev } });
    if (back !== r.prev && !back.error) await kvDel(env, `ukey:${newHash}`);
    _clearUserCache();
    throw e;
  }
  await dropOldKeys(env, uid, [u.keyHash, r.prev.keyHash], newHash);
  _clearUserCache();
  return { ok: true };
}
