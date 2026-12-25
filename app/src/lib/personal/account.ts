// 계정 — 앱키로 들어온 사람(Worker GET /me)을 이 기기가 기억하는 층. 저장소 로직은 sync.ts 가 갖고 있으므로 여기서 다시 만들지 않는다.
//   econMe_v1 (localStorage) = { uid, name, role, viaBackup, keySelf?, status? } — 표시용 사본이다. 권한은 언제나 서버가 키 해시로 다시 본다.
//   keySelf:false = 운영자가 준 앱키를 본인이 바꾼 기록이 없다(내 계정 · 내 자산이 바꾸라고 한 줄 — members.ts needsOwnKey). 칸이 없으면 모름.
//   status:'paused' = 서버가 403(멈춤)으로 답한 뒤 남기는 표시(키·연결은 그대로 둔다 — 다시 풀리면 곧 돌아온다).
// sync.ts 는 화면 모듈(react · push · pin)을 끌고 와 node --test 로 못 불러오므로, 흐름은 makeAccount(deps) 에 두고
// 실제 deps 는 첫 호출 때 import('./sync') 로 가져온다(시험은 가짜를 꽂는다).
import { useSyncExternalStore } from 'react'
import { keyHash, meGet, type Me } from './remote.ts'
import { normalizeEntryKey } from './entryKey.ts'
import { setPendingPerson } from './who.ts'

export type { Me }
export const ME_KEY = 'econMe_v1'
export type SignInResult = 'ok' | 'bad' | 'paused' | 'rate' | 'offline'
export type StoredMe = Me & { status?: 'paused' }

export type Deps = {
  getKeyHash: () => string | null
  connectSync: (key: string, perm?: Promise<unknown>) => Promise<boolean>
  disableSync: (msg?: string) => void
  forgetDevice: () => Promise<void>
  dropPush?: () => Promise<void>   // 401 때 · 다른 사람이 들어올 때 이 브라우저 폰 알림 구독 끊기(push.dropLocalPush)
  wipeDevice?: () => Promise<boolean>   // 이 사람의 이 기기 자료 지우기(store.wipeDevice)
  flush?: () => Promise<unknown>   // 지우기 전에 못 올린 것 올려 보기(sync.flushEdits)
  flushMs?: number                 // 그 답을 기다리는 시간(기본 5초)
  resyncPush?: () => void          // 이용 정지가 풀렸을 때 폰 알림 구독을 다시 올리게(push.resyncPush)
}

/** 저장된 글 → Me. 모양이 틀리면 null. */
export function parseMe(raw: string | null): StoredMe | null {
  if (!raw) return null
  try {
    const j = JSON.parse(raw)
    if (!j || typeof j.uid !== 'string' || typeof j.name !== 'string' || (j.role !== 'owner' && j.role !== 'member')) return null
    const me: StoredMe = { uid: j.uid, name: j.name, role: j.role, viaBackup: j.viaBackup === true }
    if (typeof j.keySelf === 'boolean') me.keySelf = j.keySelf
    if (j.status === 'paused') me.status = 'paused'
    return me
  } catch { return null }
}

const rawMe = () => { try { return localStorage.getItem(ME_KEY) } catch { return null } }
const listeners = new Set<() => void>()
function notify() {
  listeners.forEach(f => f())
  try { window.dispatchEvent(new StorageEvent('storage', { key: ME_KEY })) } catch { /* window 없음(시험) */ }
}
// 키가 안 맞아(401) 끊겼다는 표시(이 탭) — 입장 관문이 why=lost 로 「키가 바뀌었거나 지워졌습니다」를 띄운다. 다시 들어오거나 나가면 지운다.
const LOST_KEY = 'econKeyLost_v1'
function setLost(on: boolean) {
  try { if (on) sessionStorage.setItem(LOST_KEY, '1'); else sessionStorage.removeItem(LOST_KEY) } catch { /* 막힌 저장소 = 표시 없음 */ }
}
/** 이 탭에서 키가 안 맞아(401) 끊겼나. */
export const keyWasLost = (): boolean => { try { return sessionStorage.getItem(LOST_KEY) === '1' } catch { return false } }
function writeMe(me: StoredMe | null, lost = false) {
  setLost(lost)
  try { if (me) localStorage.setItem(ME_KEY, JSON.stringify(me)); else localStorage.removeItem(ME_KEY) } catch { /* 못 남기면 이번 탭만 */ }
  notify()
}

/** 이 기기가 기억하는 사람 — 없으면 null. */
export const readMe = (): StoredMe | null => parseMe(rawMe())

// useSyncExternalStore 는 같은 값에 같은 객체를 돌려줘야 한다 — 저장된 글이 같으면 이전 파싱 결과를 쓴다.
let snapRaw: string | null | undefined, snapMe: StoredMe | null = null
function snapshot(): StoredMe | null {
  const r = rawMe()
  if (r !== snapRaw) { snapRaw = r; snapMe = parseMe(r) }
  return snapMe
}
function subscribe(f: () => void) {
  listeners.add(f)
  const onStorage = (e: StorageEvent) => { if (!e.key || e.key === ME_KEY) f() }   // 다른 탭에서 바뀐 것
  try { window.addEventListener('storage', onStorage) } catch { /* window 없음 */ }
  return () => { listeners.delete(f); try { window.removeEventListener('storage', onStorage) } catch { /* 같음 */ } }
}
/** 화면용 훅(얇게): 저장된 me 를 구독한다. */
export const useMe = (): StoredMe | null => useSyncExternalStore(subscribe, snapshot, () => null)

/** 키가 안 맞음(401)을 어디서 받았든 같은 뒷정리 — me 삭제 + 끊긴 표시(연결 끊기 · 폰 알림 구독 끊기는 부른 쪽이 한다). 기기 기록은 그대로. */
export const clearMe = (): void => writeMe(null, true)
/** 멈춤(403)을 어디서 받았든 같은 뒷정리 — 표시만 남기고 키 · 연결은 그대로. */
export function markPaused(): void { const cur = readMe(); if (cur && cur.status !== 'paused') writeMe({ ...cur, status: 'paused' }, keyWasLost()) }

/** 앱키를 직접 바꾼 뒤(sync.ts changeKey) — 「앱키 바꾸기」 안내를 다음 열기까지 기다리지 않고 내린다. */
export function markOwnKey(): void { const cur = readMe(); if (cur?.keySelf === false) writeMe({ ...cur, keySelf: true }, keyWasLost()) }

export function makeAccount(deps: Deps) {
  /**
   * 앱키로 들어오기: 정규화 → 해시 → GET /me → ok 면 연결(connectSync — 설정 · 보유를 묻지 않고 맞춘다, 서버 우선)을 하고 me 를 저장한다.
   * perm = 들어가기 단추를 누른 그 순간 물은 폰 알림 허락(아이폰 · 사파리는 사용자 동작 안에서만 묻는다) — 연결이 이어지면 이 기기를 구독한다.
   */
  async function signIn(raw: string, perm?: Promise<unknown>): Promise<SignInResult> {
    let h: string
    try { h = await keyHash(normalizeEntryKey(raw)) } catch { return 'offline' }
    const r = await meGet(h)
    if (r.status === 401) return 'bad'
    if (r.status === 403) return 'paused'
    if (r.status === 429) return 'rate'
    if (r.status !== 200 || !r.me) return 'offline'   // 0 네트워크 · 503 서버 · 모양 틀림
    // 한 브라우저는 한 사람 폰 알림만 받는다(구독은 브라우저에 하나) — 다른 사람 · 다른 앱키가 쓰던 구독은 끊고 시작한다.
    // 연결(connectSync)이 새로 구독하므로 그보다 먼저. 못 끊어도 들어오기는 막지 않는다.
    const had = deps.getKeyHash()
    if (readMe()?.uid !== r.me.uid || (had && had !== h)) await deps.dropPush?.().catch(() => {})
    // 연결(connectSync)이 읽고 쓰는 기기 저장 이름이 이 사람 것이 되게, me 를 남기기 전에 들어오는 사람으로 알려 둔다(who.ts).
    // viaBackup(예비 앱키)도 같이 — 보유 맞춤이 이것을 보고 덮어쓰기를 막는다(holdSync.ts).
    setPendingPerson({ uid: r.me.uid, role: r.me.role, viaBackup: r.me.viaBackup })
    let linked = false
    try { linked = await deps.connectSync(raw, perm) } catch { linked = false }
    // 연결이 끝났는데 해시가 없으면 들어온 것이 아니다(묻는 단계는 없다 — 맞춤은 규칙대로 저절로).
    if (!linked || !deps.getKeyHash()) { setPendingPerson(null); return 'offline' }
    writeMe(r.me)
    setPendingPerson(null)
    return 'ok'
  }

  /** 앱을 열 때 서버에 다시 묻는다. 401 = 키가 더는 안 맞음 → 끊고 me 삭제 · 403 = 표시만 · 200 = 최신으로 갱신 · 그 밖(429 · 503 · 네트워크)은 그대로. */
  async function refreshMe(): Promise<void> {
    const h = deps.getKeyHash()
    if (!h) return
    const r = await meGet(h)
    // 기다리는 사이 다른 키로 들어왔거나 로그아웃했으면(해시가 바뀜) 옛 키의 답으로 이 기기의 로그인을 고치지 않는다.
    if (deps.getKeyHash() !== h) return
    if (r.status === 401) { clearMe(); deps.disableSync(); await deps.dropPush?.().catch(() => {}) }   // 끊긴 표시를 먼저(관문이 why=lost 로 보낸다)
    else if (r.status === 403) markPaused()
    else if (r.status === 200 && r.me) {
      if (readMe()?.status === 'paused') deps.resyncPush?.()   // 정지할 때 서버가 구독을 지웠다 — 풀린 것을 알면 바로 다시 올리게
      writeMe(r.me)
    }
  }

  /**
   * 나가기: 이 기기 연결을 잊고(폰 알림 구독 해제 · 해시 · 보유 열쇠 재료) me 를 지운다. wipe = 이 기기 자료도 지운다(같이 쓰는 기기).
   * 지우기는 연결을 끊은 뒤(비운 자료를 올리지 않게), me 를 지우기 전(누구 것인지 아는 동안). 못 지웠으면 false — 로그아웃은 된다.
   */
  async function signOut(wipe = false): Promise<boolean> {
    // 누른 사람을 붙잡아 둔다: 아래에서 기다리는 사이 401 이 오면 me 가 먼저 지워지고, 그러면 이름 뒤 uid 가 빠져 같은 기기의 마스터 자료가 대신 지워진다.
    const who = readMe()
    // 지우면 되돌릴 수 없으니 방금 고친 것부터 올려 본다. 못 올려도, 답이 늦어도 지운다 — 같이 쓰는 기기에 남기지 않는 쪽이 먼저다.
    if (wipe && deps.flush) await Promise.race([deps.flush().catch(() => {}), new Promise(r => setTimeout(r, deps.flushMs ?? 5_000))])
    await deps.forgetDevice()
    setPendingPerson(who)
    const ok = !wipe || (await deps.wipeDevice?.().catch(() => false)) === true
    setPendingPerson(null)
    writeMe(null)
    return ok
  }
  return { signIn, refreshMe, signOut }
}

// 실제 deps — sync.ts 는 첫 호출 때 불러온다(node 시험이 화면 모듈을 끌고 오지 않게).
let instance: ReturnType<typeof makeAccount> | null = null
const lazy = async () => {
  if (instance) return instance
  const [s, p, d] = await Promise.all([import('./sync'), import('../push'), import('./store')])
  return (instance ??= makeAccount({ getKeyHash: s.getKeyHash, connectSync: (k, perm) => s.connectSync(k, perm), disableSync: s.disableSync, forgetDevice: s.forgetDevice, flush: s.flushEdits, dropPush: p.dropLocalPush, resyncPush: p.resyncPush, wipeDevice: () => d.wipeDevice(s.getKeyHash) }))
}
export const signIn = async (raw: string, perm?: Promise<unknown>): Promise<SignInResult> => (await lazy()).signIn(raw, perm)
export const refreshMe = async (): Promise<void> => (await lazy()).refreshMe()
export const signOut = async (wipe = false): Promise<boolean> => (await lazy()).signOut(wipe)
