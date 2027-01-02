// 조건 만들기 · 넣기(상세 벨 시트 BellForm 과 종목 알림 시트가 같이 쓴다) + 종목 알림 시트(판 2 과제 10)의 켬 · 끔 계산.
// 저장 모양은 지금 「내 조건」(AlertCond) 그대로다 — 새 저장 방식이 없다. 서버 짝 = scripts/alerts_v2/subscribe.py
//   · U1 · U2(user_hits): 조건이 켜져 있으면 늘 울린다(꾸러미와 무관). 종목 시세는 런마다 직접 조회 — 모든 종목에 된다.
//   · D5 · F1 · F2(_match → _override): 같은 사건 · 대상 조건이 그 사건의 기본을 바꾼다. 사전 등급이 「안내」라 보통 꾸러미에선
//     울리지 않는다 — 시트의 「켬」은 등급 「알림」 + ring 을 싣는다. _override 는 배열에서 먼저 만난 것(대상 = 종목 또는 '*')을
//     쓰므로 새 조건은 같은 사건의 '*'(사건 전체 조정) 앞에 끼운다. 「끔」은 조건을 지운다(enabled:false 는 관심 종목 기본보다 더 막는다).
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다(node --test — stockAlerts.test.ts).
import type { AlertCond, Level, Strength } from './store'
import { armU1, condId } from './alertStatus.ts'
import { ALERT_CAP } from '../alerts/v2.ts'

export const CAP_MSG = `조건은 ${ALERT_CAP}건까지 만들 수 있습니다. 알림 화면에서 안 쓰는 조건을 지우세요.`

export type CondInput = {
  event: string; target: string; repeat: 'each' | 'once'; ring: boolean
  value?: string | number; dir?: 'up' | 'down'; basis?: 'read'
  strength?: Strength; swing?: boolean; level?: Level | ''; base?: Level
}

/** 폼 값 → 조건 하나. 값이 빠졌으면 오류 글(string)을 돌려준다. 모양 = 벨 시트가 만들어 온 것(BellForm). */
export function makeCond(f: CondInput, id = condId()): AlertCond | string {
  const v = Number(f.value)
  const a: AlertCond = { id, event: f.event, target: f.target, repeat: f.repeat, ring: f.ring, enabled: true }
  if (f.event === 'U1') {
    if (f.value == null || String(f.value).trim() === '' || !Number.isFinite(v)) return '값을 넣으세요.'
    a.value = v; a.dir = f.dir ?? 'up'
    if (f.basis) a.basis = f.basis
  } else if (f.event === 'U2') {
    if (!(Math.abs(v) > 0)) return '하루 등락률(%)을 넣으세요. 상승과 하락 모두 봅니다.'
    a.value = Math.abs(v)
  }
  if (f.swing && f.strength && f.strength !== 'big') a.strength = f.strength
  if (f.level && f.level !== f.base) a.level = f.level
  return a
}

const userEvent = (e: string) => e === 'U1' || e === 'U2'

/** 새 조건을 넣을 자리 — 같은 사건의 '*'(사건 전체 조정)가 있으면 그 앞(서버 _override 는 먼저 만난 것을 쓴다), 없으면 끝. */
function insertAt(alerts: AlertCond[], a: AlertCond): AlertCond[] {
  const i = alerts.findIndex(x => x.event === a.event && x.target === '*')
  return i < 0 ? [...alerts, a] : [...alerts.slice(0, i), a, ...alerts.slice(i)]
}

/**
 * 조건 하나를 넣는다(BellForm 저장). U1 · U2 는 값마다 따로 쌓고, 그 밖은 같은 사건 · 대상 조건을 그 자리에서 바꾼다(id · armedAt 유지).
 * 새로 늘어 한도(ALERT_CAP)를 넘으면 CAP_MSG.
 */
export function putCond(alerts: AlertCond[], a: AlertCond, cur?: number | null): AlertCond[] | string {
  const old = userEvent(a.event) ? undefined : alerts.find(x => x.event === a.event && x.target === a.target)
  if (old) return alerts.map(x => (x === old ? { ...a, id: old.id, ...(old.armedAt ? { armedAt: old.armedAt } : {}) } : x))
  if (alerts.length >= ALERT_CAP) return CAP_MSG
  return insertAt(alerts, armU1(a, cur))
}

// ── 종목 알림 시트 ─────────────────────────────────────
/** 시트의 켬 · 끔 줄(사전 사건). 국내 종목만 — 미국 종목은 가격 변동만(eventsFor). */
export type Kind = 'F1' | 'F4' | 'D5' | 'F2'
export const KINDS: Kind[] = ['F1', 'F4', 'D5', 'F2']
export type Level1 = { dir: 'up' | 'down'; value: number }
export type StockForm = { pct: { on: boolean; value: number }; levels: Level1[]; kinds: Record<Kind, boolean> }
export const PCT_DEFAULT = 3
const levelKey = (l: Level1) => `${l.dir}:${l.value}`
const ringing = (a: AlertCond | undefined) => !!a && a.enabled !== false && a.ring !== false && (a.level === 'alert' || a.level === 'alarm')

/** 지금 조건 → 시트 처음 값. 가격 변동 = 그 종목 첫 U2, 칩 = 켜진 U1, 줄 = 폰 알림이 울리는 조건(등급 알림 이상 · ring)이 있는지. */
export function readStockForm(alerts: AlertCond[], code: string): StockForm {
  const u2 = alerts.find(a => a.event === 'U2' && a.target === code)
  const seen = new Set<string>()
  const levels: Level1[] = []
  for (const a of alerts) {
    if (a.event !== 'U1' || a.target !== code || a.enabled === false || a.value == null || a.basis) continue
    const l: Level1 = { dir: a.dir === 'down' ? 'down' : 'up', value: a.value }
    if (!seen.has(levelKey(l))) { seen.add(levelKey(l)); levels.push(l) }
  }
  const kinds = Object.fromEntries(KINDS.map(k => [k, ringing(alerts.find(a => a.event === k && a.target === code))])) as Record<Kind, boolean>
  return { pct: { on: !!u2 && u2.enabled !== false, value: u2?.value ?? PCT_DEFAULT }, levels, kinds }
}

/** 닫기 전에 물을지 — 저장하면 달라질 것이 없는 두 값인지. 칩 차례와 끈 가격 변동의 단계 값은 보지 않는다. */
export function sameStockForm(a: StockForm, b: StockForm): boolean {
  const levels = (f: StockForm) => f.levels.map(levelKey).sort().join()
  return a.pct.on === b.pct.on && (!a.pct.on || a.pct.value === b.pct.value) && levels(a) === levels(b) && KINDS.every(k => a.kinds[k] === b.kinds[k])
}

/** 현재가 ± n% 칩 값(원 단위 버림 · 달러는 센트 버림). 현재가를 모르면 []. */
export function chipLevels(cur: number | null | undefined, pct: number, kr: boolean): Level1[] {
  if (cur == null || !(cur > 0) || !(pct > 0)) return []
  const f = kr ? 1 : 100
  const at = (x: number) => Math.floor(x * f + 1e-9) / f
  return [{ dir: 'up', value: at(cur * (1 + pct / 100)) }, { dir: 'down', value: at(cur * (1 - pct / 100)) }]
}

/**
 * 시트 저장 — 처음 값(readStockForm)과 달라진 것만 고친다. kinds = 이 종목에 보인 줄(그 밖 사건은 건드리지 않는다).
 * 가격 변동: 켬 = 첫 U2 를 그 자리에서 고치거나(값 · 켬) 새로 만든다, 끔 = 그 U2 를 지운다.
 * 칩: 새로 고른 값 = U1(넘는 순간 — armU1 로 지금 쪽을 잰다), 뺀 값 = 같은 값의 U1 을 지운다.
 * 줄: 켬 = 등급 「알림」(경보면 그대로) + ring 으로 넣거나 바꾼다, 끔 = 그 조건을 지운다(관심 종목 기본으로 돌아간다).
 * 늘어난 결과가 한도를 넘으면 아무것도 바꾸지 않고 CAP_MSG.
 */
export function applyStockForm(alerts: AlertCond[], code: string, form: StockForm, cur: number | null | undefined,
  shown: Kind[], mkId: () => string = condId, now = Date.now()): AlertCond[] | string {
  const was = readStockForm(alerts, code)
  let next = alerts.slice()
  const add = (a: AlertCond) => { next = insertAt(next, a) }

  // 가격 변동(U2)
  const u2 = next.find(a => a.event === 'U2' && a.target === code)
  const v = Math.abs(form.pct.value)
  if (form.pct.on && v > 0) {
    if (u2) { if (!was.pct.on || u2.value !== v) next = next.map(a => (a === u2 ? { ...a, value: v, enabled: true } : a)) }
    else {
      const a = makeCond({ event: 'U2', target: code, value: v, repeat: 'each', ring: true }, mkId())
      if (typeof a !== 'string') add(a)
    }
  } else if (!form.pct.on && was.pct.on && u2) next = next.filter(a => a !== u2)

  // 가격 칩(U1)
  const want = new Set(form.levels.map(levelKey)), had = new Set(was.levels.map(levelKey))
  const keyOf = (a: AlertCond) => (a.event === 'U1' && a.target === code && !a.basis && a.value != null
    ? levelKey({ dir: a.dir === 'down' ? 'down' : 'up', value: a.value }) : null)
  next = next.filter(a => { const k = keyOf(a); return !(k && had.has(k) && !want.has(k)) })
  for (const l of form.levels) {
    if (had.has(levelKey(l))) continue
    // 꺼 둔 같은 값 조건은 지우고 새로(다시 켜면 넘는 쪽을 새로 잰다)
    next = next.filter(a => keyOf(a) !== levelKey(l))
    const a = makeCond({ event: 'U1', target: code, value: l.value, dir: l.dir, repeat: 'each', ring: true }, mkId())
    if (typeof a !== 'string') add(armU1(a, cur, [], undefined, now))
  }

  // 사전 사건 줄(D5 · F1 · F2 · F4)
  for (const k of shown) {
    if (form.kinds[k] === was.kinds[k]) continue
    const old = next.find(a => a.event === k && a.target === code)
    if (form.kinds[k]) {
      const level: Level = old?.level === 'alarm' ? 'alarm' : 'alert'
      const base: Level = k === 'F4' ? 'record' : 'notice'           // 사전 등급(F4 뉴스 = 기록, 나머지 = 안내)
      if (old) next = next.map(a => (a === old ? { ...old, level, ring: true, enabled: true } : a))
      else {
        const a = makeCond({ event: k, target: code, repeat: 'each', ring: true, level, base }, mkId())
        if (typeof a !== 'string') add(a)
      }
    } else next = next.filter(a => !(a.event === k && a.target === code))
  }

  if (next.length > ALERT_CAP && next.length > alerts.length) return CAP_MSG
  return next
}
