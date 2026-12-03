// 근실시간 값 받기(기획 단계 3) — Worker GET /live 를 묻고 화면에 건넨다. 얹는 규칙 · 배지 · 실패 계획은 live.ts(순수).
// • 묻는 때 = useLive 를 쓰는 화면이 하나라도 있고 탭이 보일 때만, 10초마다(pollPlan). 숨으면 멈추고, 다시 보이면 곧바로 한 번.
// • 묻는 코드 = 화면들이 useLive(codes) 로 낸 국내 종목 코드의 합(관심 · 최근 본 · 보유, 60개까지). 띠 칸(지수 · 환율 · 원자재 …)은 늘 온다.
//   코드는 요청 주소에만 실린다 — 여기도 Worker 도 저장하지 않는다(Worker 는 메모리에만 10분).
// • 3번 내리 실패 = 얹기를 조용히 멈추고(칸 비움 → 묶음 값 그대로) 60초마다 다시 본다. 한 번 성공(304 포함)하면 다시 켠다.
// • ETag 를 들고 If-None-Match 로 묻는다 — 304 면 칸은 그대로, 시각(at)만 새로 해 배지(「N분 지연」)가 나이를 따라간다.
import { useEffect, useSyncExternalStore } from 'react'
import { WORKER } from './personal/remote.ts'
import { LIVE_FRESH_MS, liveCodesOf, parseLive, pollPlan, type LiveItem } from './live.ts'

/** items = 칸 이름 → 값 · at = 마지막으로 받은(또는 304 로 확인한) 시각(ms, 배지 나이 기준). */
export type LiveSnap = { items: Map<string, LiveItem>; at: number }
const EMPTY: LiveSnap = { items: new Map(), at: 0 }
let snap: LiveSnap = EMPTY
const subs = new Set<() => void>()
const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f) } }
const emit = () => subs.forEach(f => f())

const want = new Map<string, number>()   // 코드 → 그 코드를 바라는 화면 수
let users = 0
let fails = 0, etag = '', sent = ''
let timer: ReturnType<typeof setTimeout> | undefined
let busy = false
let lastTry = 0

const keyNow = () => liveCodesOf(want.keys()).join(',')
const awake = () => users > 0 && document.visibilityState === 'visible'

function schedule(ms?: number) {
  clearTimeout(timer)
  timer = undefined
  if (!awake()) return
  const plan = pollPlan(fails)
  // 바라는 코드가 바뀌었으면(켜져 있을 때만) 곧 다시 묻는다 — 새 관심 종목 값이 10초 늦지 않게
  timer = setTimeout(poll, ms ?? (plan.on && keyNow() !== sent ? 300 : plan.every))
}

async function poll() {
  timer = undefined
  if (busy || !awake()) return
  busy = true
  lastTry = Date.now()
  const k = keyNow()
  if (k !== sent) { sent = k; etag = '' }   // 다른 코드 묶음의 ETag 로 묻지 않는다
  try {
    // 8초 안에 답이 없으면 실패로 센다 — 멈춘 요청이 busy 를 붙잡아 받기가 통째로 서지 않게
    const r = await fetch(`${WORKER}/live${k ? `?k=${k}` : ''}`, { cache: 'no-store', headers: etag ? { 'If-None-Match': etag } : undefined, signal: AbortSignal.timeout(8000) })
    if (r.status === 304) {
      fails = 0
      if (snap.items.size) { snap = { items: snap.items, at: Date.now() }; emit() }
    } else if (r.ok) {
      const j: unknown = await r.json()
      etag = r.headers.get('ETag') || ''
      fails = 0
      snap = { items: parseLive(j), at: Date.now() }
      emit()
    } else {
      throw new Error(`live ${r.status}`)
    }
  } catch {
    fails++
    etag = ''
    if (!pollPlan(fails).on && snap !== EMPTY) { snap = EMPTY; emit() }
  } finally {
    busy = false
    schedule()
  }
}

/**
 * 다시 깨어날 때(탭이 보임 · 첫 화면 · 코드 바뀜): 마지막으로 물은 지 한 주기가 지났으면 곧바로, 아니면 남은 만큼 뒤.
 * 오래 숨어 있다(잠자기 포함) 돌아왔거나 한동안 아무 화면도 안 썼으면 받은 지 90초 넘은 칸은 먼저 내린다 —
 * 새로 받기 전까지 묵은 값에 「실시간」이 남지 않게.
 */
function resume() {
  if (snap !== EMPTY && Date.now() - snap.at > LIVE_FRESH_MS) { snap = EMPTY; etag = ''; emit() }
  if (busy) return
  const plan = pollPlan(fails)
  const due = Math.max(0, lastTry + plan.every - Date.now())
  schedule(plan.on && keyNow() !== sent ? Math.min(due, 300) : due)
}

const onVis = () => {
  if (document.visibilityState === 'visible') resume()
  else { clearTimeout(timer); timer = undefined }
}

/**
 * 근실시간 값을 쓰는 화면이 부른다. codes = 이 화면이 바라는 종목 코드(국내 꼴만 남긴다 — 미국 종목 · 지표 id 는 버린다).
 * on = false 면 묻지 않는다(근실시간 칸이 없는 화면 — 훅은 늘 불러야 해서 켬 · 끔으로 받는다).
 * 돌려준 snap 으로 live.ts overlayItem · overlayMap · overlayQuotes 를 부른다(now = snap.at).
 */
export function useLive(codes: Iterable<string> = [], on = true): LiveSnap {
  const k = liveCodesOf(codes).join(',')
  useEffect(() => {
    if (!on) return
    const list = k ? k.split(',') : []
    for (const c of list) want.set(c, (want.get(c) ?? 0) + 1)
    if (users++ === 0) document.addEventListener('visibilitychange', onVis)
    resume()
    return () => {
      for (const c of list) { const n = (want.get(c) ?? 1) - 1; if (n > 0) want.set(c, n); else want.delete(c) }
      if (--users === 0) { document.removeEventListener('visibilitychange', onVis); clearTimeout(timer); timer = undefined }
    }
  }, [k, on])
  return useSyncExternalStore(subscribe, () => snap, () => EMPTY)
}
