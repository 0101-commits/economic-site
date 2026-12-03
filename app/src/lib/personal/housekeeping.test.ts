// 자가검사: npm test --prefix app — 알림 자동 정리(180일 조용 「한 번」 → 꺼짐 · 90일 안 씀(사람 단위) → 조용히)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { autoQuiet, createdAt, DAY, housekeep, lastUseOf } from './housekeeping.ts'
import { defaultSettings } from './prefsV2.ts'
import { condId } from './alertStatus.ts'
import type { AlertCond, Prefs } from './store'

const T0 = Date.parse('2026-01-01T00:00:00Z')
const P = (alerts: AlertCond[], pkg: Prefs['settings']['package'] = 'normal'): Prefs =>
  ({ v: 2, alerts, settings: { ...defaultSettings(), package: pkg }, scenarios: [] })
const C = (o: Partial<AlertCond>): AlertCond => ({ id: condId(T0), event: 'U1', target: 'usdkrw', value: 1400, dir: 'up', repeat: 'once', ring: true, enabled: true, ...o })

test('180일 동안 안 울린 「한 번」 조건은 꺼짐 + off 표시, 매번 · 최근 울림 · 다시 켠 것은 그대로', () => {
  const quiet = C({ id: condId(T0, 0.1) })
  const each = C({ id: condId(T0, 0.2), repeat: 'each' })
  const rang = C({ id: condId(T0, 0.3) })
  const armed = C({ id: condId(T0, 0.4), armedAt: new Date(T0 + 100 * DAY).toISOString() })
  assert.equal(createdAt(quiet.id), T0)
  const hk0 = { since: T0 }
  // 원장에서 rang 이 울린 것을 본다(7일치) → ring 에 쌓인다
  const r1 = housekeep(P([quiet, each, rang, armed]), hk0, T0 + 10 * DAY, [{ cond: rang.id, ts: new Date(T0 + 9 * DAY).toISOString() }])
  assert.equal(r1.changed, false)
  assert.equal(r1.hk.ring![rang.id], T0 + 9 * DAY)
  const r2 = housekeep(r1.prefs, r1.hk, T0 + 181 * DAY, [])
  assert.equal(r2.changed, true)
  assert.deepEqual(r2.prefs.alerts.map(a => a.enabled), [false, true, true, true])
  assert.deepEqual(r2.hk.off, [quiet.id])
  assert.equal(r2.prefs.settings.package, 'normal')
  // 처음 정리하는 기기(since 없음)는 그날부터 센다 — 옛 조건이 첫날 한꺼번에 꺼지지 않는다
  assert.equal(housekeep(P([quiet]), {}, T0 + 400 * DAY, []).changed, false)
})

test('90일 안 씀(사람 단위 lastUse)이면 꾸러미를 조용히로(상한 · 브리핑 같이) + demoted, 이미 조용히면 그대로', () => {
  const p = P([])
  assert.equal(autoQuiet(p, { since: T0 }, T0 + 89 * DAY, T0).changed, false)
  const r = autoQuiet(p, { since: T0, last: T0 }, T0 + 91 * DAY, T0)
  assert.equal(r.changed, true)
  assert.equal(r.prefs.settings.package, 'quiet')
  assert.equal(r.prefs.settings.dailyCap, 5)
  assert.equal(r.hk.demoted, T0 + 91 * DAY)
  assert.equal(r.hk.last, T0)
  assert.equal(autoQuiet(r.prefs, r.hk, T0 + 200 * DAY, T0).changed, false)
  assert.equal(autoQuiet(p, { since: T0 }, T0 + 91 * DAY, T0 + 30 * DAY).changed, false)   // 30일째에 (어느 기기에서든) 썼다
  // 설정 › 고급에서 끄면(autoQuiet false) 내리지 않는다
  const off = { ...p, settings: { ...p.settings, autoQuiet: false } }
  assert.equal(autoQuiet(off, { since: T0 }, T0 + 91 * DAY, T0).changed, false)
})

test('90일 규칙은 이 기기 기록(since · 알림 화면)으로 판단하지 않는다 — 모르면(lastUse 0) 내리지 않는다', () => {
  const p = P([])
  // 옛 규칙: 오래 안 쓴 보조 기기(since 오래됨)가 열리면 바로 내렸다 → 이제는 사람 단위 근거가 없으면 그대로
  assert.equal(autoQuiet(p, { since: T0 }, T0 + 400 * DAY, 0).changed, false)
  // 180일 정리(housekeep)는 꾸러미를 건드리지 않는다 — 이 기기에서 오래 안 열었어도
  const h = housekeep(p, { since: T0 }, T0 + 400 * DAY, [])
  assert.equal(h.prefs.settings.package, 'normal')
  // demoted · last 기록은 180일 정리를 거쳐도 남는다(알림 화면이 한 줄로 알린 뒤 지운다)
  const k = housekeep(p, { since: T0, demoted: T0 + DAY, last: T0 + 2 * DAY }, T0 + 3 * DAY, []).hk
  assert.deepEqual([k.demoted, k.last], [T0 + DAY, T0 + 2 * DAY])
})

test('lastUseOf: Worker 의 마지막 사용일(한국 날짜)은 그날 끝까지 쓴 것으로 · 이 기기에서 연 때와 늦은 쪽 · 모르면 0', () => {
  const endKst = Date.parse('2026-09-02T00:00:00+09:00')   // 2026-09-01(한국) 이 끝난 때
  assert.equal(lastUseOf('2026-09-01', 0), endKst)
  assert.equal(lastUseOf('2026-09-01', endKst + 5 * DAY), endKst + 5 * DAY)   // 이 기기에서 더 늦게 열었다
  assert.equal(lastUseOf(null, T0), 0)                                         // 옛 Worker · 기록 없는 공간 = 모름(이 기기 기록이 있어도)
  assert.equal(lastUseOf('2026-9-1', T0), 0)
  assert.equal(lastUseOf('', T0), 0)
  // 경계: 마지막 사용일 끝 + 90일 직전은 그대로, 90일 되는 순간 내림
  const p = P([])
  assert.equal(autoQuiet(p, {}, endKst + 90 * DAY - 1, lastUseOf('2026-09-01', 0)).changed, false)
  assert.equal(autoQuiet(p, {}, endKst + 90 * DAY, lastUseOf('2026-09-01', 0)).changed, true)
  // 매일 쓰는 사람: 어제가 마지막 사용일이면 내리지 않는다(이 기기는 100일 전에 마지막으로 열었어도)
  const now = endKst + 200 * DAY
  assert.equal(autoQuiet(p, {}, now, lastUseOf(new Date(now - DAY + 9 * 3600e3).toISOString().slice(0, 10), now - 100 * DAY)).changed, false)
  assert.equal(lastUseOf(null, 0), 0)
})
