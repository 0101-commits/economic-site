// 계정 — 앱키로 들어온 사람(Worker GET /me)을 이 기기가 기억하는 층. 저장소 로직은 sync.ts 가 갖고 있으므로 여기서 다시 만들지 않는다.
//   econMe_v1 (localStorage) = { uid, name, role, viaBackup, keySelf?, status? } — 표시용 사본이다. 권한은 언제나 서버가 키 해시로 다시 본다.
//   keySelf:false = 운영자가 준 앱키를 본인이 바꾼 기록이 없다(내 계정 · 내 자산이 바꾸라고 한 줄 — members.ts needsOwnKey). 칸이 없으면 모름.
//   status:'paused' = 서버가 403(멈춤)으로 답한 뒤 남기는 표시(키·연결은 그대로 둔다 — 다시 풀리면 곧 돌아온다).
//   k = 이 기록이 어느 앱키의 것인지(who.keyTag). 지금 앱키의 것이 아니면 자료를 맞추지 않고 서버에 다시 묻는다(sync.ts syncHash · tick).
// sync.ts 는 화면 모듈(react · push · pin)을 끌고 와 node --test 로 못 불러오므로, 흐름은 makeAccount(deps) 에 두고
// 실제 deps 는 첫 호출 때 import('./sync') 로 가져온다(시험은 가짜를 꽂는다).
import { useSyncExternalStore } from 'react'
import { keyHash, meGet, type Me } from './remote.ts'
import { normalizeEntryKey } from './entryKey.ts'
import { keyTag, stalePage } from './who.ts'
import { canStore, write } from './scoped.ts'

export type { Me }
export const ME_KEY = 'econMe_v1'
/** 「이 기기 자료도 지우기」로 나가는 중이라는 표시 { uid, by }(signOut). 남아 있으면 그사이 앱이 꺼진 것이라 sync.finishLeave 가 마저 지운다. by = 이때까지는 누른 탭에 맡긴다. */
export const LEAVING_KEY = 'econLeaving_v1'
export type SignInResult = 'ok' | 'bad' | 'paused' | 'rate' | 'offline' | 'storage'
export type StoredMe = Me & { status?: 'paused'; k?: string }

export type Deps = {
  getKeyHash: () => string | null
  connectSync: (key: string, perm: Promise<unknown> | undefined, me: Me) => Promise<boolean>   // 해시와 me 를 함께 적는다(sync.remember)
  disableSync: (msg?: string) => void
  forgetDevice: () => Promise<unknown>   // 부르는 순간 로그인을 지운다. 약속 = 폰 알림 구독까지 끊은 때
  dropPush?: () => Promise<void>   // 401 때 · 다른 사람이 들어올 때 이 브라우저 폰 알림 구독 끊기(push.dropLocalPush)
  wipeDevice?: () => () => boolean   // 지금 사람의 이 기기 자료를 지우는 함수 만들기(store.wipeDevice)
  flush?: () => Promise<unknown>   // 지우기 전에 못 올린 것 올려 보기(sync.flushEdits)
  flushMs?: number                 // 그 답을 기다리는 시간(기본 5초)
  resyncPush?: () => void          // 이용 정지가 풀렸을 때 폰 알림 구독을 다시 올리게(push.resyncPush)
  keyChanging?: () => boolean      // 이 브라우저에서 앱키를 바꾸는 중(sync.keyChanging) — 그사이 401 은 바뀐 결과다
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
    if (typeof j.k === 'string') me.k = j.k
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

/** 앱키 해시 h 의 사람으로 적는다(null = 지움). 해시와 함께 적는 sync.remember 와 서버에 다시 물은 refreshMe 만 부른다. */
export const saveMe = (me: StoredMe | null, h = ''): void => writeMe(me && { ...me, k: keyTag(h) })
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
    if (!canStore()) return 'storage'   // 로그인은 브라우저에 하나라 못 적으면 로그인할 수 없다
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
    // 사람(me)은 연결이 앱키 해시와 함께 적는다 — 따로 적으면 그 사이 한 사람의 자료가 다른 사람의 앱키로 오간다(sync.remember).
    // viaBackup(예비 앱키)도 거기 든다 — 보유 맞춤이 이것을 보고 덮어쓰기를 막는다(holdSync.ts).
    let linked = false
    try { linked = await deps.connectSync(raw, perm, r.me) } catch { linked = false }
    // 연결이 끝났는데 해시가 없으면 들어온 것이 아니다(묻는 단계는 없다 — 맞춤은 규칙대로 저절로).
    return linked && deps.getKeyHash() ? 'ok' : 'offline'
  }

  /** 앱을 열 때 서버에 다시 묻는다. 401 = 키가 더는 안 맞음 → 끊고 me 삭제 · 403 = 표시만 · 200 = 최신으로 갱신 · 그 밖(429 · 503 · 네트워크)은 그대로. */
  async function refreshMe(): Promise<void> {
    const h = deps.getKeyHash()
    if (!h) return
    const r = await meGet(h)
    // 기다리는 사이 다른 키로 들어왔거나 로그아웃했으면(해시가 바뀜) 옛 키의 답으로 이 기기의 로그인을 고치지 않는다.
    if (deps.getKeyHash() !== h) return
    if (r.status === 401) { if (deps.keyChanging?.()) return; clearMe(); deps.disableSync(); await deps.dropPush?.().catch(() => {}) }   // 끊긴 표시를 먼저(관문이 why=lost 로 보낸다)
    else if (r.status === 403) markPaused()
    else if (r.status === 200 && r.me) {
      if (readMe()?.status === 'paused') deps.resyncPush?.()   // 정지할 때 서버가 구독을 지웠다 — 풀린 것을 알면 바로 다시 올리게
      saveMe(r.me, h)
    }
  }

  /**
   * 나가기: 로그인(해시 · 보유 열쇠 재료 · me)을 지우고 폰 알림 구독을 끊는다. wipe = 이 기기 자료도 지운다(같이 쓰는 기기).
   * 로그인 · me · 자료는 기다리는 곳 없이 한 번에 지운다 — 창을 바로 닫아도 남지 않고, 비운 자료를 올리지 않고, 그사이 들어온 다른 사람 것을 지우지 않게.
   * 자료를 못 지웠으면 false — 로그아웃은 된다.
   */
  async function signOut(wipe = false): Promise<boolean> {
    if (stalePage()) return !wipe   // 앞사람 화면이다 — 앞사람은 이미 나갔고, 지금 로그인한 사람의 로그인 · 자료는 건드리지 않는다
    const who = readMe()?.uid, erase = wipe ? deps.wipeDevice?.() : undefined   // 지울 이름은 누른 순간 정한다(scoped.eraser)
    let off: Promise<unknown> | undefined, ok = !wipe
    const leave = () => {
      if (off) return
      const mine = (readMe()?.uid ?? who) === who   // 그사이 다른 탭에서 다른 사람이 들어왔으면 그 로그인은 그대로 둔다
      off = mine ? deps.forgetDevice() : Promise.resolve()
      if (wipe) ok = erase?.() === true
      if (mine) writeMe(null)
    }
    // 지우면 되돌릴 수 없으니 방금 고친 것부터 올려 본다. 못 올려도, 답이 늦어도 지운다 — 같이 쓰는 기기에 남기지 않는 쪽이 먼저다. 그래서 올리는 사이 창을 닫아도 지우고 나간다.
    // 폰에서 다른 앱으로 넘어갈 때(hidden)도 — 그대로 앱이 꺼지면 pagehide 는 오지 않는다. 아무 신호 없이 꺼지면 적어 둔 표시를 보고 다음에 열 때 마저 지운다.
    if (wipe && deps.flush) {
      const ms = deps.flushMs ?? 5_000
      write(LEAVING_KEY, { uid: who, by: Date.now() + ms + 1_000 })
      const hide = () => { if (document.visibilityState === 'hidden') leave() }
      try { window.addEventListener('pagehide', leave); document.addEventListener('visibilitychange', hide) } catch { /* 화면 없음(시험) */ }
      await Promise.race([deps.flush().catch(() => {}), new Promise(r => setTimeout(r, ms))])
      try { window.removeEventListener('pagehide', leave); document.removeEventListener('visibilitychange', hide) } catch { /* 같음 */ }
    }
    leave()
    if (!wipe) await off   // 지웠으면 부른 쪽이 화면을 새로 연다 — 기다렸다 열면 그사이 다음 사람이 넣던 앱키가 지워진다. 못 끊은 폰 알림은 새 화면이 끊는다(startSync)
    return ok
  }
  return { signIn, refreshMe, signOut }
}

// 실제 deps — sync.ts 는 첫 호출 때 불러온다(node 시험이 화면 모듈을 끌고 오지 않게).
let instance: ReturnType<typeof makeAccount> | null = null
const lazy = async () => {
  if (instance) return instance
  const [s, p, d] = await Promise.all([import('./sync'), import('../push'), import('./store')])
  return (instance ??= makeAccount({ getKeyHash: s.getKeyHash, connectSync: s.connectSync, disableSync: s.disableSync, forgetDevice: s.forgetDevice, flush: s.flushEdits, dropPush: p.dropLocalPush, resyncPush: p.resyncPush, keyChanging: s.keyChanging, wipeDevice: d.wipeDevice }))
}
export const signIn = async (raw: string, perm?: Promise<unknown>): Promise<SignInResult> => (await lazy()).signIn(raw, perm)
export const refreshMe = async (): Promise<void> => (await lazy()).refreshMe()
export const signOut = async (wipe = false): Promise<boolean> => (await lazy()).signOut(wipe)
