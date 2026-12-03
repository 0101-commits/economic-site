// 알림 자동 정리 — 순수 함수만(node --test, housekeeping.test.ts). 저장·호출은 store.ts tidyAlerts(앱이 뜰 때 한 번).
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다.
//
// 규칙(기획서 7장 「동기화 · 자동 정리」). 지우지는 않는다.
//   180일 조용 「한 번」 조건이 180일 동안 울리지 않으면 꺼짐으로 내리고, 행에 「180일 조용 · 꺼짐」.
//               마지막 = 만든 때(id 'p'+시각) · 다시 켠 때(armedAt) · 원장에서 본 마지막 울림 · 이 기록을 처음 쓴 때 중 가장 늦은 것.
//               원장 최신판은 7일치뿐이라 본 울림을 ring 에 쌓아 둔다.
//   90일 안 씀 이 사람이 90일 동안 어느 기기에서도 앱을 열지 않았으면(돌아와 처음 열 때) 꾸러미를 「조용히」로 내리고 demoted 를 찍는다 —
//               알림 화면이 다음에 열릴 때 한 줄로 알리고 지운다. 설정 › 고급에서 끌 수 있다(settings.autoQuiet = false — 이 기기만).
//               판단 범위 = 사람(공간) 하나. 꾸러미는 /prefs 로 모든 기기에 퍼지는 값이라, 근거도 모든 기기의 사용이어야 한다
//               (2026-12-03 데이터 신선도 점검: 옛 규칙은 「이 기기에서 알림 화면을 안 연 날」만 봐서, 오래 안 쓴 보조 기기 하나가 열리는 순간
//               매일 쓰는 폰의 꾸러미까지 내렸고, 앱은 매일 쓰되 알림 화면만 안 여는 사람도 내렸다).
//               근거 lastUse = max(이 기기에서 이번 전에 앱을 연 때 hk.last, Worker 가 아는 이 사람의 마지막 접속일 — 앱키로 들어온 기기만).
//               모르면(0) 내리지 않는다. 앱키로 들어온 기기는 Worker 답을 받은 뒤에만 판단한다(store.ts quietIfAway — sync.ts 가 부른다).
import type { Prefs } from './store'
import { setPackage } from './prefsV2.ts'

/**
 * 이 기기 기록. since = 처음 정리한 때(ms) · ring = 조건 id → 마지막으로 본 울림(ms) · off = 자동으로 끈 조건 id · demoted = 꾸러미를 내린 때(ms, 알린 뒤 지움)
 * · last = 이 기기에서 앱을 마지막으로 연 때(ms — store.ts priorOpen 이 열 때마다 적는다).
 */
export type Hk = { since?: number; ring?: Record<string, number>; off?: string[]; demoted?: number; last?: number }

export const DAY = 86_400_000
const ms = (iso: unknown) => { const t = Date.parse(String(iso ?? '')); return Number.isNaN(t) ? 0 : t }
/** condId 가 만든 id('p' + 만든 시각 36진 + 임의 6자)의 만든 시각. 모양이 다르면 0. */
export const createdAt = (id: string) => (/^p[0-9a-z]+$/.test(id) && id.length > 7 ? parseInt(id.slice(1, -6), 36) || 0 : 0)

/** 180일 조용 「한 번」 조건 정리. 꾸러미(90일 규칙)는 autoQuiet 가 따로 본다 — 근거가 이 기기가 아니라 사람 단위라서. */
export function housekeep(p: Prefs, hk: Hk, now: number, rows: { cond?: unknown; ts?: unknown }[]) {
  const since = hk.since ?? now
  const ring: Record<string, number> = { ...hk.ring }
  for (const r of rows) if (typeof r?.cond === 'string') ring[r.cond] = Math.max(ring[r.cond] ?? 0, ms(r.ts))
  const off = new Set(hk.off ?? [])
  let changed = false
  const alerts = p.alerts.map(a => {
    if (a.repeat !== 'once' || !a.enabled) return a
    const last = Math.max(createdAt(a.id), ms(a.armedAt), ring[a.id] ?? 0, since)
    if (now - last < 180 * DAY) return a
    changed = true
    off.add(a.id)
    return { ...a, enabled: false }
  })
  const ids = new Set(alerts.map(a => a.id))
  const keep = Object.fromEntries(Object.entries(ring).filter(([id]) => ids.has(id)))
  return {
    prefs: changed ? { ...p, alerts } : p,
    hk: { since, ring: keep, off: [...off].filter(id => ids.has(id)), ...(hk.demoted ? { demoted: hk.demoted } : {}), ...(hk.last ? { last: hk.last } : {}) } as Hk,
    changed,
  }
}

/**
 * 90일 안 씀 → 꾸러미 「조용히」. lastUse = 이 사람이 어느 기기에서든 이번 열기 전에 앱을 쓴 마지막 때(ms). 0 = 모름 → 내리지 않는다.
 * 이미 조용히거나 설정 › 고급에서 껐으면(autoQuiet false) 그대로.
 */
export function autoQuiet(p: Prefs, hk: Hk, now: number, lastUse: number) {
  const s = p.settings
  if (s.autoQuiet === false || s.package === 'quiet' || !lastUse || now - lastUse < 90 * DAY) return { prefs: p, hk, changed: false }
  return { prefs: { ...p, settings: setPackage(s, 'quiet') }, hk: { ...hk, demoted: now } as Hk, changed: true }
}

/**
 * 앱키로 들어온 기기의 lastUse — lastActiveDay(Worker 가 아는, 이번 요청 전 이 사람의 마지막 사용 한국 날짜)가 끝난 때와
 * prior(이 기기에서 이번 전에 연 때, ms) 가운데 늦은 것. 하루 단위라 일찍 내리지 않게 날의 끝으로 센다. 날짜가 없거나 깨졌으면 0(모름).
 */
export function lastUseOf(lastActiveDay: string | null | undefined, prior: number): number {
  const day = lastActiveDay && /^\d{4}-\d{2}-\d{2}$/.test(lastActiveDay) ? Date.parse(lastActiveDay + 'T00:00:00+09:00') : NaN
  return Number.isNaN(day) ? 0 : Math.max(day + DAY, prior)
}
