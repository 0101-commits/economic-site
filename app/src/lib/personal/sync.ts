// 앱키로 들어온 기기끼리 저절로 맞춤 — ① 관심 · 알림 조건 · 표시 설정 · 렌즈 시나리오(Worker /prefs)와 ② 보유(/portfolio 의 잠근 덩어리, holdSync.ts).
// ③ 폰 알림 구독은 lib/push.ts 가 같은 앱키 해시로 한다. 사람에게 묻지 않는다 — 어느 쪽을 남길지는 syncRules.ts 규칙 하나.
// /prefs 문서에 보유(portfolioV1)·스냅샷·원장은 없다. 보내는 문서는 remote.ts toServer 가 아래 저장소 세 곳에서만 만든다.
// 보유는 앱키에서 만든 재료로 잠근 덩어리(e2e.ts)로만 /portfolio 에 올린다. 스냅샷(날짜 · 평가액 · 원금)도 같은 재료로 잠가 /snaps 에만 올린다(snapSync.ts). 원장은 어디로도 보내지 않는다.
//
// 규칙
//   앱키    화면에서 받은 앱키 원문은 저장하지 않는다. 들어올 때(원문이 손에 있을 때) 두 가지로 바꿔 둔다:
//           SHA-256 해시 → sessionStorage econSyncHash_v1(이 탭) + localStorage econSyncHashKeep_v1(기억 — 새 탭이 PIN 없이 잇는다, 결정 D10),
//           보유 재료(e2e.ts holdKeyOf) → localStorage econHoldKey_v1. 기억 해시와 재료는 수명이 같다 —
//           「이 기기에서 나가기」 · 앱키가 틀려(401) 끊김 · 이 기기 데이터 지우기(store.ts wipeKeys) · 다른 탭에서 지움(storage 이벤트) 때 함께 지운다.
//   새 입장 앱키 → 해시 · 재료 → GET /prefs. 맞춘 기록(설정 econPrefsSync_v1 · 보유 econHoldSync_v1)을 지우고 맞춘다 — 서버에 있으면 서버 것,
//           없으면 이 기기 것을 올린다(syncRules 1 · 3). 기기에 다른 것이 있었으면 한 벌(…:prev) 남긴다. 서버에 못 닿으면 들어오지 않는다.
//   보내기  1초마다 이 기기 문서를 비교해, 바뀐 뒤 2초 조용하면 PUT(If-Match = 마지막으로 본 판 번호 — 옛 Worker 면 updatedAt, remote.ifMatchOf).
//           바뀐 것을 본 때를 editAt 으로 적어 둔다.
//           요청 사이는 6초 이상 — Worker AI_LIMITER 가 /ai·/portfolio 와 같은 바구니로 IP 당 분당 10회다.
//           탭을 숨기거나 닫는 순간 못 보낸 것이 있으면 바로 보낸다.
//   409     다른 기기가 먼저 저장했다 → 409 에 실려 온 지금 문서(옛 Worker 면 다시 받음)로 규칙대로(둘 다 바뀜 = 나중 것). 진 쪽은 econPrefsV1:prev 에 한 벌.
//           서버 문서로 덮었으면 화면 위에 짧게 알린다(note — App.tsx).
//   401     앱키가 틀렸거나 다른 기기가 앱키를 바꿨다 → 해시 · 재료를 지우고 이 기기에서 나간다(같은 브라우저의 다른 탭이 바꾼 것이면 새 해시로 잇는다).
//   받기    앱을 열 때 받고, 그 뒤로는 판 확인(GET /prefs?v=1 — 판 번호 · 시각만)을 보이는 동안 15초마다 · 초점 · 다시 온라인 · 탭으로 돌아올 때 묻는다.
//           판이 바뀌었을 때만 문서를 받는다. 못 보낸 것이 있으면 묻지 않는다(먼저 보내고, 겹치면 409 가 가른다). 숨으면 묻지 않는다.
//           판 확인은 Worker 제한기가 따로(PREFS_LIMITER)라 GAP_MS 와 무관하고, 실패는 조용히 넘긴다(401 · 403 만 아래처럼). 보유는 돌아올 때 맞춘다(1분에 한 번까지).
//   90일    처음 받은 문서의 lastActiveDay(이 사람이 어느 기기에서든 앱을 쓴 마지막 날)로 자동 강등을 본다(store.quietIfAway — housekeeping.ts 머리 주석).
//   알리기  서버 내용으로 덮은 뒤 키마다 storage 이벤트를 쏜다 — 다른 탭에서 바뀐 것과 같은 길로 화면이 다시 읽는다. 보유를 받으면 holdRev 가 오른다.
//   기기만  화면 모드 · 금액 단위 · 90일 자동 강등은 문서에 없다(remote.ts syncedOf) — 받을 때도 이 기기 값을 둔다(명세 S9).
//   옛 범위 기록 econSyncScope_v1({ prefs, hold })은 읽지 않는다 — 끔이 남아 있어도 모두 맞춘다(사용자 요청). 이름은 지우기 목록에만 남는다.
// ponytail: 바뀜 감지는 1초 폴링(저장소 세 곳 읽기). 쓰는 곳(관심 별·알림·설정·렌즈·다른 탭)에 손대지 않으려고 고른 방식이다.
//   쓰는 곳이 늘어 폴링이 무거워지면 저장 함수마다 알림을 쏘는 방식으로 바꾼다.
import { useSyncExternalStore } from 'react'
import { samePin } from '../pin'
import { dropLocalPush, ensurePush, pushSubscribed, pushUsable, resyncPush, subscribePush, unsubscribePush } from '../push'
import { clearMe, markOwnKey, markPaused } from './account'
import { KEY_MIN, normalizeEntryKey, strongEntryKey } from './entryKey'
import { applyUpdown, KEYS, quietIfAway, readPrefs, storeKey, writePrefs } from './store'
import { fromServer, ifMatchOf, keyChangeText, keyHash, portfolioGet, portfolioPost, prefsCall, prefsVersion, sameVersion, snapsGet, snapsPut, syncedOf, syncKeyChange, toServer, type Local, type PrefsDoc, type Reply } from './remote'
import { normGroups } from '../watchGroups'
import { holdKeyOf, relockBlob } from './e2e'
import { prefsStep, type PrefsRec } from './syncRules'
import { makeHoldSync, nextHold, noteHoldEdit, noteHoldNames, resetHoldRec, type HoldResult, type HoldState } from './holdSync'
import { keepPrev, read, readSnaps, write, writeSnaps } from './scoped'
import { makeSnapSync, relockSnapBlob, type SnapRec } from './snapSync'
import { currentPerson } from './who'

const HASH_KEY = 'econSyncHash_v1'
const KEEP_KEY = 'econSyncHashKeep_v1'
const QUIET_MS = 2_000                 // 바뀐 뒤 이만큼 조용하면 보낸다
const GAP_MS = 6_000                   // 요청 사이 최소 간격(분당 10회 아래)
const RETRY_MS = 60_000                // 서버에 못 닿았을 때 다시 해 볼 때까지
const PULL_MS = 60_000                 // 탭으로 돌아올 때 보유를 다시 맞추는 최소 간격
const POLL_MS = 15_000                 // 보이는 동안 판 확인 간격(결정 D5 「거의 실시간」)
const NOTE_MS = 8_000                  // 화면 위 짧은 알림이 떠 있는 시간
const HEX64 = /^[0-9a-f]{64}$/

function readHex(s: () => Storage, k: string): string | null {
  try { const h = s().getItem(k); return h && HEX64.test(h) ? h : null } catch { return null }
}
/** 앱키 해시(64자 hex) — 없으면 null. 웹 푸시(/push/subscribe)도 이것으로 인증한다. */
export const getKeyHash = () => readHex(() => sessionStorage, HASH_KEY)
const keptHash = () => readHex(() => localStorage, KEEP_KEY)
const holdKey = () => readHex(() => localStorage, KEYS.holdKey)

// ── 설정 맞춘 기록(사람별, 값 없음 — syncRules.PrefsRec) ─────────
const readPrefsRec = (): PrefsRec => { const r = read<unknown>(storeKey('econPrefsSync_v1'), {}); return r && typeof r === 'object' && !Array.isArray(r) ? (r as PrefsRec) : {} }
const writePrefsRec = (r: PrefsRec) => write(storeKey('econPrefsSync_v1'), r)

// ── 화면에 보이는 상태 ───────────────────────────────────
/**
 * linked = 이 탭에 앱키 해시가 있음 · on = 설정을 주고받는 중(= linked — 범위 스위치는 없어졌다) · at = 마지막으로 맞춘 때(설정 · 보유)
 * · hold = 보유 맞춤 한 줄(holdSync.HoldState — 예전 암호 칸 · 예비 앱키 · 안내) · holdRev = 보유를 받을 때마다 1씩(내 자산이 다시 읽는다)
 * · pushAt = 들어오며 폰 알림을 켠 때(화면이 구독 상태를 다시 읽는다).
 */
export type SyncStatus = { linked: boolean; on: boolean; busy: boolean; msg: string; note: string; at: number | null; rev: number; hold: HoldState; holdRev: number; pushAt: number }
let st: SyncStatus = { linked: getKeyHash() != null, on: getKeyHash() != null, busy: false, msg: '', note: '', at: null, rev: 0, hold: { kind: '', text: '' }, holdRev: 0, pushAt: 0 }
const subs = new Set<() => void>()
function set(p: Partial<SyncStatus>) { st = { ...st, ...p }; subs.forEach(f => f()) }
const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f) } }
/** note = 화면 위 짧은 알림(다른 기기에서 바꾼 것을 받아 덮었을 때). NOTE_MS 뒤 저절로 지우고, 닫기 단추는 clearNote. */
let noteTimer = 0
function showNote(note: string) {
  clearTimeout(noteTimer)
  set({ note })
  noteTimer = window.setTimeout(() => set({ note: '' }), NOTE_MS)
}
export function clearNote() { clearTimeout(noteTimer); if (st.note) set({ note: '' }) }
/** rev 는 서버 내용으로 이 기기를 덮을 때마다 1씩 오른다 — 상태를 들고 있는 화면은 이때 다시 읽는다. */
export const useSyncStatus = () => useSyncExternalStore(subscribe, () => st)
/** 입장 관문(App.tsx)용: 이 탭에 앱키 해시가 있나 — 들어옴 · 끊김(401 포함) 때 바로 다시 그린다(값이 같으면 그리지 않는다). */
export const useHasKey = () => useSyncExternalStore(subscribe, () => getKeyHash() != null)
/** 알림 화면의 범위 문구 — on = 조건을 서버가 봄, push = 이 기기 폰 알림 구독. */
export const scopeText = (on: boolean, push: boolean) => (on ? (push ? '폰 알림 켜짐' : '이 기기 폰 알림 꺼짐') : '이 기기만 — 폰 알림 없음')

// ── 이 기기 저장소 세 곳 ─────────────────────────────────
function readJson(k: string): unknown { try { return JSON.parse(localStorage.getItem(k) || 'null') } catch { return null } }

function readLocal(): Local {
  const w = readJson(storeKey('econ_watch_v1')), sc = readJson(storeKey('econ_scenarios_v1')), p = readPrefs(), g = readJson(storeKey('econWatchGroups_v1'))
  const watch = Array.isArray(w) ? w.filter((x): x is string => typeof x === 'string') : []
  return {
    watch,
    ...(Array.isArray(g) ? { watchGroups: normGroups(g, watch) } : {}),   // 그룹을 만든 적 없으면 칸 없이(옛 지문과 같게)
    alerts: p.alerts, settings: syncedOf(p.settings),
    scenarios: Array.isArray(sc) ? sc.filter(x => x && typeof x.name === 'string') : [],
  }
}

function writeLocal(l: Local) {
  const put = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch { /* 저장 못 하면 이번 화면만 그대로 */ } }
  put(storeKey('econ_watch_v1'), l.watch)
  if (l.watchGroups) put(storeKey('econWatchGroups_v1'), l.watchGroups)   // 칸 없는 문서는 이 기기 그룹을 건드리지 않는다
  put(storeKey('econ_scenarios_v1'), l.scenarios)
  const cur = readPrefs()
  writePrefs({ ...cur, alerts: l.alerts, settings: { ...cur.settings, ...l.settings } })   // 금액 단위 · 자동 강등은 이 기기 값 그대로
  applyUpdown(l.settings.updown)
  for (const key of [storeKey('econ_watch_v1'), storeKey('econWatchGroups_v1'), storeKey('econPrefsV1'), storeKey('econ_scenarios_v1')]) window.dispatchEvent(new StorageEvent('storage', { key }))
}

const fp = () => JSON.stringify(readLocal())

// ── 서버와 주고받기 ─────────────────────────────────────
let prev: PrefsDoc | null = null   // 마지막으로 본 서버 문서(updatedAt · 관심 담은 때)
let sent = ''                      // 서버와 같다고 아는 이 기기 문서(지문)
let seen = '', changedAt = 0, lastReq = 0, lastPoll = 0, retryAt = 0, busy = false, timer = 0
let awayChecked = false            // 이번 열기(이 앱키)에서 90일 자동 강등을 이미 봤나 — 처음 받은 문서의 lastActiveDay 로 한 번만
let changing = false               // 앱키 바꾸는 중(changeKey) — 주고받기를 멈춘다
let permAsk: Promise<unknown> | null = null   // 들어가기 단추를 누른 순간 물어 둔 알림 허락(connectSync)

/** 마지막 요청 시각 — /ai 도 /prefs · /portfolio 와 분당 10회를 나눠 쓴다(GAP_MS). 홈 질문칸이 보내기 직전에 읽고 알린다. */
export const lastReqAt = () => lastReq
export const noteReq = () => { lastReq = Date.now() }

function errText(r: Reply): string {
  if (r.status === 0) return 'ecom에 연결하지 못했습니다. 1분 뒤 다시 시도합니다.'
  if (r.status === 429) return '요청이 많아 1분 뒤 다시 시도합니다.'
  if (r.error === 'sync_key_not_configured') return '앱키가 아직 설정되지 않았습니다. 모임 운영자에게 문의해 주세요.'
  if (r.error === 'forbidden_origin') return '이 주소에서는 ecom과 자료를 주고받을 수 없습니다.'
  if (r.error === 'tier2_field_rejected') return '보유 정보로 보이는 항목이 포함되어 저장하지 않았습니다.'
  if (r.status === 413) return '저장할 내용이 너무 커서 ecom이 받지 않았습니다. 관심·알림 조건을 줄여 주세요.'
  if (r.status === 400) return `ecom이 받지 않았습니다(${r.error ?? r.status}).`
  return `ecom이 받지 않았습니다(${r.error ?? r.status}). 1분 뒤 다시 시도합니다.`
}
/** 같은 내용을 다시 보내도 또 거절되는 응답 — 이 기기 것이 다시 바뀔 때까지 기다린다. */
const refused = (r: Reply) => r.status === 400 || r.status === 413

const KEY_LOST = '앱키가 맞지 않아 로그아웃됐습니다. 앱키로 다시 로그인해 주세요.'
const PREFS_KEPT = '다른 기기에서 나중에 바꾼 설정을 받았습니다. 이 기기에서 바꾼 것은 따로 남겨 두었습니다.'
const PREFS_PULLED = '다른 기기에서 바꾼 내용을 불러왔어요'
/** 401: 같은 브라우저의 다른 탭이 앱키를 바꿨으면(기억 해시가 다르면) 그 해시로 잇고, 아니면 끊는다. */
function lost(h: string) {
  if (changing) return   // 앱키 바꾸는 중 — 옛 해시로 나간 요청의 401 은 바뀐 결과다
  const k = keptHash()
  if (k && k !== h) adopt(k)
  else { clearMe(); disableSync(KEY_LOST); void dropLocalPush() }   // account.refreshMe 의 401 과 같은 뒷정리(끊긴 표시를 먼저 · 이 브라우저 폰 알림 구독도 끊는다)
}

/** 요청 한 번 + 공통 처리. 해시가 없거나 401 이면(끊는다) null. 받지 못한 응답(409 제외)은 알림 글을 남긴다. */
async function call(put?: Parameters<typeof prefsCall>[1]): Promise<Reply | null> {
  const h = getKeyHash()
  if (!h) return null
  busy = true; set({ busy: true }); lastReq = Date.now()
  const r = await prefsCall(h, put)
  busy = false; set({ busy: false })
  if (getKeyHash() !== h) return null   // 기다리는 사이 나갔거나 다른 앱키로 들어왔다 — 이 답으로 이 기기를 덮지 않는다
  if (r.status === 401) { lost(h); return null }
  if (r.status === 403) markPaused()   // 멈춤 — 앱키 · 연결은 그대로, 표시만(account.refreshMe 의 403 과 같다)
  if (!r.doc && r.status !== 409) set({ msg: errText(r) })
  return r
}

/** 서버 문서와 같아졌다(f = 이 기기 지문) — 맞춘 기록을 새로 둔다. 그사이 이 기기에서 또 바꿨으면 바꾼 때는 남긴다. */
function agree(f: string, srvAt: string | null) {
  const r = readPrefsRec()
  writePrefsRec({ base: f, srvAt, ...(r.editAt && fp() !== f ? { editAt: r.editAt } : {}) })
}

/** 서버 문서로 이 기기를 덮는다. 안내 글 · 화면 위 알림(note)은 실제로 바뀐 것이 있을 때만. */
function apply(doc: PrefsDoc, msg = '', note = '') {
  const was = fp()
  prev = doc
  writeLocal(fromServer(doc))
  sent = seen = fp()
  writePrefsRec({ base: sent, srvAt: doc.updatedAt })
  set({ msg: sent === was ? '' : msg, at: Date.now(), rev: st.rev + 1 })
  if (note && sent !== was) showNote(note)
}

/** 처음 받은 문서로 90일 자동 강등을 한 번 본다(lastActiveDay 칸이 있는 Worker 만 — 옛 Worker 는 칸이 없어 보지 않는다). */
function checkAway(doc: PrefsDoc) {
  if (awayChecked || !('lastActiveDay' in doc)) return
  awayChecked = true
  quietIfAway(typeof doc.lastActiveDay === 'string' ? doc.lastActiveDay : null)
}

/**
 * 서버 문서를 받은 뒤 규칙대로(syncRules.prefsStep): 서버 것으로 덮거나 · 이 기기 것을 올리거나 · 기록만 새로.
 * 둘 다 바뀌었으면 나중 것이 이기고 진 쪽은 econPrefsV1:prev 에 한 벌. quiet = 새 입장(안내 글 없음). depth = 409 를 따라온 횟수.
 * conflict = 409 로 받은 문서 — 덮으면 화면 위에 「다른 기기에서 바꾼 내용을 불러왔어요」.
 */
async function settlePrefs(doc: PrefsDoc, quiet = false, depth = 0, conflict = false): Promise<boolean> {
  const rec = readPrefsRec(), local = readLocal(), f = JSON.stringify(local)
  const s = prefsStep(rec, local, f, doc)
  prev = doc
  seen = f
  if (s.keep === 'device') keepPrev('econPrefsV1', { side: 'device', at: rec.editAt ?? null, data: local })
  if (s.keep === 'server') keepPrev('econPrefsV1', { side: 'server', at: doc.updatedAt, data: fromServer(doc) })
  if (s.act === 'pull') { apply(doc, s.keep === 'device' && !quiet ? PREFS_KEPT : '', conflict && !quiet ? PREFS_PULLED : ''); return true }
  if (s.act === 'push') return pushPrefs(false, depth)
  sent = f
  agree(f, doc.updatedAt)
  set({ at: Date.now() })
  return true
}

/** 서버 내용을 받아 규칙대로 맞춘다(앱을 열 때 · 판 확인에서 판이 바뀌었을 때). */
export async function pullPrefs(): Promise<boolean> {
  if (busy) return false
  const r = await call()
  if (!r) return false
  if (!r.doc) { retryAt = Date.now() + RETRY_MS; return false }
  const ok = await settlePrefs(r.doc)
  checkAway(r.doc)
  return ok
}

/**
 * 판 확인 한 번 — 판 번호 · 바뀐 시각만 묻고, 마지막으로 본 문서와 다를 때만 받는다. busy · lastReq 를 건드리지 않는다(화면을 다시 그리지 않게).
 * 401 은 끊기(같은 브라우저 다른 탭이 바꾼 키면 잇기), 403 은 멈춤 표시. 그 밖의 실패는 조용히 — 다음 판 확인이 다시 묻는다.
 */
async function pollPrefs() {
  const h = getKeyHash(), p0 = prev
  if (!h || !p0) return
  lastPoll = Date.now()
  const v = await prefsVersion(h)
  if (getKeyHash() !== h) return
  if (v.status === 401) { lost(h); return }
  if (v.status === 403) { markPaused(); retryAt = Date.now() + RETRY_MS; return }   // 멈춤 — 1분에 한 번만 다시 묻는다(모르는 해시라 묻을 때마다 AI_LIMITER 를 쓴다)
  if (v.status !== 200 || prev !== p0 || sameVersion(p0, v)) return   // 그사이 이 기기가 보내거나 받았으면 그 결과가 더 새것이다
  if (busy || changing || Date.now() < retryAt || fp() !== sent) return
  await pullPrefs()
}
/** 곧 판을 묻게 한다 — 초점 · 다시 온라인 · 탭으로 돌아옴. 앞 판 확인과는 3초 넘게 띄운다(초점이 잦게 오가도 제한기에 닿지 않게). */
const pollSoon = () => { lastPoll = Math.min(lastPoll, Date.now() - POLL_MS + 3_000) }
/** 다시 온라인 — 못 닿아 걸어 둔 1분 기다림(retryAt)도 푼다. 그래야 못 보낸 것을 곧 보내고 판도 곧 묻는다. */
const onOnline = () => { retryAt = 0; pollSoon() }

/** 이 기기 문서를 올린다(전체 교체). 409 면 서버 문서를 받아 규칙대로(두 번까지). */
export async function pushPrefs(keepalive = false, depth = 0): Promise<boolean> {
  if (busy && !keepalive) return false
  const local = readLocal(), f = JSON.stringify(local)
  const r = await call({ body: toServer(local, prev, new Date().toISOString()), ifMatch: ifMatchOf(prev), keepalive })
  if (!r) return false
  if (r.status === 409) {
    // 지금 문서가 409 에 실려 오면 그것으로(옛 Worker 는 다시 받는다)
    const doc = r.cur ?? (await call())?.doc
    if (doc && depth < 2) return settlePrefs(doc, false, depth + 1, true)
    retryAt = Date.now() + RETRY_MS
    return false
  }
  if (!r.doc) {
    if (refused(r)) sent = f
    else retryAt = Date.now() + RETRY_MS
    return false
  }
  prev = r.doc
  sent = f
  agree(f, r.doc.updatedAt)
  set({ msg: '', at: Date.now() })
  return true
}

async function tick() {
  if (!getKeyHash()) { stop(); if (st.linked) set({ linked: false, on: false }); return }
  const now = Date.now()
  if (changing || busy || now < retryAt) return
  if (!prev) { await pullPrefs(); return }   // 서버 문서를 이 탭에서 아직 못 봤으면 받는 것부터
  const f = fp()
  if (f !== seen) {
    seen = f; changedAt = now
    // 이 기기에서 바꿨다 — 바꾼 때를 남긴다(둘 다 바뀌었을 때 「나중」을 가린다, syncRules 6)
    if (f !== sent) writePrefsRec({ ...readPrefsRec(), editAt: new Date(now).toISOString() })
    return
  }
  if (f !== sent) { if (now - changedAt >= QUIET_MS && now - lastReq >= GAP_MS) await pushPrefs(); return }
  if (now - lastPoll >= POLL_MS && document.visibilityState === 'visible') await pollPrefs()
}

function begin() { if (!timer) timer = window.setInterval(() => void tick(), 1000); set({ linked: true, on: true }) }
function stop() { if (timer) clearInterval(timer); timer = 0 }

/** 같은 브라우저의 다른 탭이 들어오거나 앱키를 바꾼 해시로 이 탭도 잇는다. */
function adopt(h: string) {
  try { sessionStorage.setItem(HASH_KEY, h) } catch { disableSync(KEY_LOST); return }
  prev = null; sent = ''; retryAt = 0; awayChecked = false
  set({ msg: '', hold: { kind: '', text: '' } })
  begin()
}

function onVisibility() {
  if (!getKeyHash()) return
  if (document.visibilityState === 'hidden') { if (prev && fp() !== sent) void pushPrefs(true); return }
  checkPushSoon(3_000)
  if (Date.now() - lastHold > PULL_MS) void syncAll()
  if (!prev || busy || Date.now() < retryAt) return
  if (fp() !== sent) void pushPrefs()
  else pollSoon()
}

/**
 * 다른 탭의 일을 따라간다.
 *   기억 해시가 새 값으로 바뀜 → 그 탭이 들어왔거나 앱키를 바꿨다 → 이 탭도 그 해시로 잇는다(옛 해시로 401 을 받아 새 기억까지 지우지 않게).
 *   기억 해시 · 설정 문서가 지워짐 → 「이 기기에서 나가기」나 「이 기기 데이터 지우기」 → 이 탭도 끊는다 — 그대로 두면 이 탭이 비워진 저장소를
 *   기본값 문서로 읽어 서버에 올리고, 서버의 알림 조건이 사라진다.
 * 같은 탭 안에서 이 앱이 쏘는 storage 이벤트(writeLocal · tidyAlerts · 알림 시트)는 storageArea 가 없어 걸리지 않는다.
 */
function onStorage(e: StorageEvent) {
  if (e.storageArea !== localStorage) return
  if (e.key === KEEP_KEY && e.newValue && HEX64.test(e.newValue)) { if (e.newValue !== getKeyHash()) adopt(e.newValue); return }
  if (e.newValue !== null || (e.key !== KEEP_KEY && e.key !== storeKey('econPrefsV1'))) return
  if (getKeyHash()) disableSync('다른 탭에서 로그아웃하거나 이 기기 자료를 지워 이 탭도 로그아웃됐습니다.')
}

/** 앱이 뜰 때 한 번(main.tsx). 이 탭에 해시가 없으면 기억한 해시를 옮겨 오고(PIN 없이), 있으면 설정 · 보유를 맞추고 감시를 시작한다. */
export function startSync() {
  // 옛 화면이 예전에 localStorage 에 남긴 비밀(앱키 해시 · 평단가 암호 원문)은 새 화면이 쓰지 않는다 — 열자마자 지운다(B3).
  for (const k of ['pfSyncKeyHash', 'pfHoldingsPass']) { try { localStorage.removeItem(k) } catch { /* 막힌 저장소 */ } }
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('storage', onStorage)
  window.addEventListener('focus', pollSoon)
  window.addEventListener('online', onOnline)
  const kept = keptHash()
  if (!getKeyHash() && kept) { try { sessionStorage.setItem(HASH_KEY, kept) } catch { /* 막힌 저장소 = 잇지 않음 */ } }
  if (getKeyHash()) { begin(); void syncAll(); checkPushSoon(10_000) }
}

let pushTimer = 0
/**
 * 폰 알림 구독을 서버에 다시 올린다(push.ts ensurePush 머리 주석 — 서버에서 빠진 구독 되살리기). 앱을 열거나 들어온 직후엔
 * /prefs · /portfolio 요청이 몰려 분당 10회에 걸리므로 조금 뒤에 한다. 실패하면 70초 뒤 한 번 더(그래도 안 되면 다음 열기).
 */
function checkPushSoon(ms: number, retry = true) {
  if (pushTimer) return
  pushTimer = window.setTimeout(async () => {
    pushTimer = 0
    if (!getKeyHash()) return
    try { if (await ensurePush(getKeyHash)) set({ pushAt: Date.now() }) }
    catch { if (retry) checkPushSoon(70_000, false) }
  }, ms)
}

// ── 들어오기 · 나가기 · 앱키 바꾸기 ─────────────
function fail(msg: string) { set({ busy: false, msg }); return false }

/**
 * 들어오기(account.signIn 이 부른다): 앱키 원문은 여기서 해시 · 재료로만 바꾸고 어디에도 남기지 않는다. 묻지 않는다 — 서버 우선으로 맞춘다.
 * perm = 들어가기 단추를 누른 그 순간에 물은 알림 허락(아이폰 · 사파리는 사용자 동작 안에서만 묻는다) — 허락이 있으면 이 기기를 구독한다.
 */
export async function connectSync(key: string, perm?: Promise<unknown>): Promise<boolean> {
  permAsk = perm ?? null
  if (!key.trim()) return fail('앱키를 넣어 주세요.')
  set({ busy: true, msg: '' })
  let h: string, mat: string
  try { [h, mat] = await Promise.all([keyHash(key), holdKeyOf(key)]) } catch { return fail('보안 연결(https)이 아닌 주소에서는 들어갈 수 없습니다. https 주소로 접속하세요.') }
  const r = await prefsCall(h)
  if (r.status === 401) return fail('앱키가 맞지 않습니다.')
  if (!r.doc) return fail(r.status === 0 ? 'ecom에 연결하지 못했습니다. 잠시 뒤 다시 시도하세요.' : r.status === 429 ? '요청이 많습니다. 1분 뒤 다시 시도하세요.' : errText(r))
  set({ busy: false })
  try { sessionStorage.setItem(HASH_KEY, h) } catch { return fail('이 탭에 앱키 확인 기록을 남길 수 없어 로그인할 수 없습니다.') }
  try { localStorage.setItem(KEEP_KEY, h); localStorage.setItem(KEYS.holdKey, mat) } catch { /* 기억 못 하면 이 탭에서만 잇는다 */ }
  // 새 입장: 맞춘 기록을 지워 서버 우선으로(syncRules 3). 하루 기록은 지우지 않고 표시만 한다 — 다른 기기에서 앱키를 바꾸다 옛 재료로 남은 판을 이 기기 기록으로 되살린다.
  writePrefsRec({}); resetHoldRec(); snaps.relockLater()
  prev = null; sent = ''; retryAt = 0; awayChecked = false
  set({ msg: '', hold: { kind: '', text: '' } })
  begin()
  await settlePrefs(r.doc, true)
  checkAway(r.doc)
  void syncAll()
  void autoPush()
  return true
}

/** 들어오면 폰 알림도 켠다. 허락을 못 받았으면 그대로 둔다 — 설정 › 내 계정의 스위치로 켠다. */
async function autoPush() {
  const p = permAsk
  permAsk = null
  if (!pushUsable() || ((await p) ?? Notification.permission) !== 'granted') return
  await subscribePush(getKeyHash).catch(() => checkPushSoon(70_000))   // 들어올 때 요청이 몰려 429 면 조금 뒤 다시(조용히 넘기면 스위치만 켜짐)
  set({ pushAt: Date.now() })
}

/** 「이 기기에서 나가기」: 이 기기 폰 알림 구독을 끊고(해시가 필요하니 먼저) 해시 · 기억 · 보유 재료를 지운다. 이 기기 자료와 서버에 맡긴 것은 그대로. */
export async function forgetDevice() {
  await unsubscribePush(getKeyHash).catch(() => {})
  disableSync()
}

/** 끊기: 이 탭의 해시 · 기억 해시 · 보유 재료를 지운다. 이 기기 자료와 서버에 맡긴 것은 그대로 둔다. */
export function disableSync(msg = '') {
  try { sessionStorage.removeItem(HASH_KEY) } catch { /* 막힌 저장소 = 원래 없음 */ }
  for (const k of [KEEP_KEY, KEYS.holdKey]) { try { localStorage.removeItem(k) } catch { /* 같음 */ } }
  stop()
  prev = null; sent = ''; retryAt = 0
  set({ linked: false, on: false, busy: false, msg, hold: { kind: '', text: '' } })
}

/**
 * 앱키 바꾸기(명세 B5). '' = 바뀜. 새 앱키는 16자 이상(entryKey.strongEntryKey) · 지금 앱키와 다름 · 잠금 PIN 과 다름(앞의 둘은 서버도 다시 본다).
 * 지금 앱키는 이 탭 해시와 먼저 견준다(틀린 앱키로 서버를 두드리지 않게). 서버 보유를 확인하지 못하면 바꾸지 않는다.
 * 바뀌면 이 탭 해시 · 기억 해시 · 보유 재료를 새 앱키로 바꾸고, 서버 보유를 새 재료로 다시 잠가 올리고, 이 기기 폰 알림 구독을 새 공간으로 옮긴다.
 * /prefs 는 서버가 옛 공간 문서를 새 공간으로 옮겨 두므로 다음 맞춤이 그것을 받는다(옮기지 못해 비어 있으면 이 기기 것을 올린다).
 * 다른 기기는 새 앱키로 다시 들어와야 한다(옛 해시는 401).
 */
export async function changeKey(cur: string, next: string): Promise<string> {
  const h = getKeyHash()
  if (!h) return '먼저 앱키로 로그인해 주세요.'
  const n = normalizeEntryKey(next)
  if (!strongEntryKey(next)) return `새 앱키는 ${KEY_MIN}자 이상이어야 합니다.`
  if (n === normalizeEntryKey(cur)) return '지금 앱키와 다른 앱키를 쓰세요.'
  set({ busy: true, msg: '' })
  changing = true
  let free = () => {}
  try {
    // PIN 과 같은지는 samePin 으로 견준다 — checkPin 이면 실패로 세어 잠금 대기가 걸린다. 옛 화면 PIN 은 아무 글자일 수 있다.
    for (const p of new Set([next, n])) if (await samePin(p)) return '잠금 PIN과 다른 앱키를 쓰세요.'
    if ((await keyHash(cur)) !== h) return keyChangeText({ status: 401 })
    const first = syncSnaps()   // 하루 기록을 먼저 맞춰 둔다 — 아래에서 새 재료로 못 올려도 맞춘 기록으로 되살린다(snapSync.ts relockLater)
    // 다 바꿀 때까지 다른 하루 기록 맞춤은 기다린다 — 옛 앱키로 올린 답이 바뀐 뒤에 오면 기록이 서버 판과 어긋난다.
    snapTail = first.then(() => new Promise<void>(ok => { free = ok }))
    await first
    // 옛 재료는 지금 앱키 원문에서 만든다 — 재료를 기억하지 않은 기기도 서버 판을 옮긴다.
    const [nh, mat, old] = await Promise.all([keyHash(n), holdKeyOf(n), holdKeyOf(cur)])
    // 보유: 서버 판을 옛 재료로 풀어 새 재료로 미리 잠가 둔다. 올리기는 앱키가 바뀐 뒤(새 해시로).
    const relock = await relockBlob(await portfolioGet(h), old, mat)
    if (relock === false) return '보유를 확인하지 못해 앱키를 바꾸지 않았습니다. 잠시 뒤 다시 시도해 주세요.'
    // 스냅샷도 같은 재료로 잠겨 있다 — 같은 차례로 미리 새 재료로 다시 잠근다(예비 앱키 기기는 올리지 않으니 건너뛴다).
    // 못 가져오거나 못 풀어도 앱키 바꾸기를 막지 않는다: 아래 relockLater 가 다음 맞춤에 맡긴다.
    const snapRelock = currentPerson()?.viaBackup === true ? null : await relockSnapBlob(await snapsGet(h).catch(() => ({ ok: false, status: 0 })), old, mat)
    const r = await syncKeyChange(cur, next)
    if (r.status !== 200) return keyChangeText(r)
    try { sessionStorage.setItem(HASH_KEY, nh); localStorage.setItem(KEEP_KEY, nh); localStorage.setItem(KEYS.holdKey, mat) } catch { /* 막힌 저장소 — 다음에 들어올 때 다시 */ }
    markOwnKey()
    prev = null; sent = ''; retryAt = 0   // 다음 맞춤이 새 공간을 받는다(서버가 옮겨 둔 문서 — 비어 있으면 이 기기 것을 올린다)
    if (relock) {
      const p = await portfolioPost(nh, relock)
      if (p.ok) await hold.noteUploaded(relock)
      else set({ hold: { kind: 'error', text: '보유를 새 앱키로 다시 잠그지 못했습니다. 내 자산에서 바꾸기 전 앱키를 한 번 넣으면 옮겨집니다.' } })
    }
    // 못 올렸으면 다음 맞춤이 새 재료로 올린다. 그사이 서버 판이 달라졌을 수 있어, 옛 재료가 손에 있을 때 한 번 더 읽어 둔다(이 한 번은 3초까지만 기다린다).
    if (!snapRelock || !(await snapsPut(nh, snapRelock)).ok) {
      snaps.relockLater()
      await Promise.race([snaps.adopt(old).catch(() => {}), new Promise(ok => setTimeout(ok, 3_000))])
    }
    // 앱키가 바뀌면 서버가 이 사람 구독을 비운다 — 이 기기 것을 바로 다시 올리고, 못 올리면 12시간을 기다리지 않고 조금 뒤 다시.
    if (await pushSubscribed().catch(() => false)) { resyncPush(); await subscribePush(getKeyHash).catch(() => checkPushSoon(70_000)) }
    return ''
  } finally { changing = false; free(); set({ busy: false }) }
}

// ── 보유 — holdSync.ts(규칙 · 기록 · 진 쪽 한 벌). 여기는 언제 돌릴지와 화면 상태만 ─────────
// 돌리는 때: 들어올 때 · 앱을 열 때 · 탭으로 돌아올 때(1분에 한 번까지) · 내 자산을 열 때 · 보유 저장 2초 뒤.
// 화면엔 보유 값을 보이지 않으므로 PIN 잠금 앞(앱을 열 때)에서 돌아도 된다 — 보유를 보이는 곳은 PinGate 안의 내 자산뿐이다.
const hold = makeHoldSync({
  hash: getKeyHash, mat: holdKey, backup: () => currentPerson()?.viaBackup === true,
  get: h => { lastReq = Date.now(); return portfolioGet(h) },
  post: (h, e) => { lastReq = Date.now(); return portfolioPost(h, e) },
  lost,
})
let holdTail: Promise<unknown> = Promise.resolve(), holdQueued: Promise<HoldResult> | null = null, holdTimer = 0, lastHold = 0

/** 맞춤 한 번(차례대로 — 겹치지 않게). 자동 맞춤은 기다리는 것이 있으면 그것 하나로 합친다. */
function runHold(o: { old?: string; drop?: boolean } = {}): Promise<HoldResult> {
  const auto = !o.old && !o.drop
  if (auto && holdQueued) return holdQueued
  const p = holdTail.then(() => { if (auto) holdQueued = null; lastHold = Date.now(); return hold.run(o) })
    .then(r => {
      set({ hold: nextHold(st.hold, r), ...(r.pulled ? { holdRev: st.holdRev + 1 } : {}), ...(r.pulled || r.pushed ? { at: Date.now() } : {}) })
      return r
    }, () => ({ pulled: false, pushed: false, state: st.hold }))
  if (auto) holdQueued = p
  holdTail = p
  return p
}
/** 묻지 않고 하는 보유 맞춤. 받았으면 true. */
export const syncHoldings = async (): Promise<boolean> => (getKeyHash() ? (await runHold()).pulled : false)
/** 이 기기 자료를 지우기 전에 — 아직 못 올린 설정 · 보유 · 하루 기록을 한 번 올려 본다(account.signOut(true)). 서버 문서를 아직 못 본 탭은 설정을 올리지 않는다(tick 과 같은 규칙). */
export async function flushEdits(): Promise<void> {
  if (!getKeyHash()) return
  if (prev && fp() !== sent) await pushPrefs()
  await syncHoldings()
  await syncSnaps()
}
/** 옛 형식 판을 예전 암호(예전 평단가 암호 · 바꾸기 전 앱키)로 풀어 맞추고 지금 앱키로 다시 잠근다(내 자산 한 줄 칸). */
export async function unlockHoldings(old: string): Promise<HoldResult> {
  // 하루 기록도 바꾸기 전 앱키로 잠겨 있으면 함께 옮긴다. 보유가 열리면 이 칸이 없어지므로, 서버가 늦게 답해도(20초까지) 먼저 다 읽어 둔다.
  await holdKeyOf(old).then(snaps.adopt).catch(() => {})
  const r = await runHold({ old })
  void syncSnaps()
  return r
}
/** 예전 암호를 모를 때: 못 여는 서버 판 대신 이 기기 보유를 지금 앱키로 잠가 둔다(서버 판은 이 기기 portfolioV1:prev 에 그대로). */
export const replaceHoldings = () => runHold({ drop: true })

// ── 스냅샷 — snapSync.ts(합치기 · 서버 주고받기, 규칙은 snapRules.ts). 보유 맞춤 바로 뒤에 같은 길로 이어 돈다(따로 도는 감시 없음) ──
// 돌리는 때: 들어올 때 · 앱을 열 때 · 탭으로 돌아올 때(보유 맞춤과 같이) · 오늘 스냅샷을 남긴 직후. 예비 앱키 세션과 보유 재료 없는 기기는 받지도 올리지도 않는다.
const snaps = makeSnapSync({
  hash: getKeyHash, mat: holdKey, backup: () => currentPerson()?.viaBackup === true,
  get: h => { lastReq = Date.now(); return snapsGet(h) },
  put: (h, e) => { lastReq = Date.now(); return snapsPut(h, e) },
  read: readSnaps, write: writeSnaps,
  readRec: () => { const r = read<unknown>(storeKey('econSnapSync_v1'), {}); return r && typeof r === 'object' && !Array.isArray(r) ? (r as SnapRec) : {} },
  writeRec: r => { write(storeKey('econSnapSync_v1'), r) },
  lost,
})
let snapTail: Promise<unknown> = Promise.resolve(), snapQueued: Promise<boolean> | null = null
/** 스냅샷 맞춤 한 번(차례대로 — 겹치지 않게, 기다리는 것이 있으면 그것 하나로 합친다). 이 기기 스냅샷이 바뀌었으면 true(화면이 다시 읽는다). */
export function syncSnaps(): Promise<boolean> {
  if (!getKeyHash()) return Promise.resolve(false)
  if (snapQueued) return snapQueued
  const p = snapTail.then(() => { snapQueued = null; return snaps.run() }).then(r => {
    if (r.pulled) window.dispatchEvent(new StorageEvent('storage', { key: storeKey('pfSnapshotsV1') }))
    if (r.pulled || r.pushed) set({ at: Date.now() })
    return r.pulled
  }, () => false)
  snapQueued = p
  snapTail = p
  return p
}
/** 보유 맞춤 → 스냅샷 맞춤(들어올 때 · 앱을 열 때 · 돌아올 때). */
let lastAll: Promise<unknown> = Promise.resolve()
const syncAll = () => (lastAll = syncHoldings().then(() => syncSnaps()))
/** 가장 최근에 시작한 「보유 → 스냅샷」 맞춤이 끝나면 풀리는 약속(snapDaily.ts 가 오늘 스냅샷을 남기기 전에 기다린다). */
export const openSyncDone = (): Promise<unknown> => lastAll.catch(() => {})

/** 보유 저장 뒤 2초 조용하면 맞춘다. 받았으면 onPulled. */
export function queueHoldSync(onPulled?: () => void) {
  clearTimeout(holdTimer)
  holdTimer = window.setTimeout(() => { void syncHoldings().then(p => { if (p) onPulled?.() }) }, QUIET_MS)
}
/** 이 기기에서 보유를 바꿨다(내 자산 저장 · 파일 올리기) — 바꾼 때를 남기고 2초 뒤 맞춘다. */
export function holdEdited(onPulled?: () => void) { noteHoldEdit(); queueHoldSync(onPulled) }
/** 이름만 고쳤다 — 다음 맞춤에서 한 번 올려 이름이 다른 기기로 간다. */
export function holdNamesFixed() { noteHoldNames(); queueHoldSync() }
