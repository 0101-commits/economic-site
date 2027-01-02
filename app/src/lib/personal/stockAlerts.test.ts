// 자가검사: npm test --prefix app — 조건 만들기(벨 시트와 같은 모양) · '*' 앞 끼우기 · 종목 알림 시트 켬 · 끔 · 한도
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { applyStockForm, CAP_MSG, chipLevels, makeCond, putCond, readStockForm, sameStockForm, type StockForm } from './stockAlerts.ts'
import { fromServer, toServer, type Local } from './remote.ts'
import { defaultSettings } from './prefsV2.ts'
import { syncedOf } from './remote.ts'
import { ALERT_CAP } from '../alerts/v2.ts'
import type { AlertCond } from './store'

const ids = () => { let n = 0; return () => `pt${++n}` }
const NOW = Date.parse('2026-12-03T10:00:00+09:00')

test('makeCond: 벨 시트가 만들던 모양 그대로(값 · 등급 · 세기)', () => {
  assert.deepEqual(makeCond({ event: 'U1', target: '005930', value: '205279', dir: 'up', repeat: 'each', ring: true }, 'x1'),
    { id: 'x1', event: 'U1', target: '005930', repeat: 'each', ring: true, enabled: true, value: 205279, dir: 'up' })
  assert.deepEqual(makeCond({ event: 'U2', target: '005930', value: -3, repeat: 'each', ring: true }, 'x2'),
    { id: 'x2', event: 'U2', target: '005930', repeat: 'each', ring: true, enabled: true, value: 3 })
  // 국내 종목 공시: 사전 등급(안내)과 다른 등급만 싣는다
  assert.deepEqual(makeCond({ event: 'F1', target: '005930', repeat: 'each', ring: true, level: 'alert', base: 'notice' }, 'x3'),
    { id: 'x3', event: 'F1', target: '005930', repeat: 'each', ring: true, enabled: true, level: 'alert' })
  assert.equal(makeCond({ event: 'F1', target: '005930', repeat: 'each', ring: true, level: 'notice', base: 'notice' }, 'x4').hasOwnProperty('level'), false)
  assert.equal((makeCond({ event: 'A1', target: 'kospi', repeat: 'each', ring: true, swing: true, strength: 'huge' }, 'x5') as AlertCond).strength, 'huge')
  assert.equal(makeCond({ event: 'U1', target: '005930', value: ' ', repeat: 'each', ring: true }), '값을 넣으세요.')
  assert.match(String(makeCond({ event: 'U2', target: '005930', value: 0, repeat: 'each', ring: true })), /하루 등락률/)
})

test('시트가 만든 조건은 동기화 왕복(toServer → fromServer)에도 그대로', () => {
  const f = applyStockForm([], '005930', { pct: { on: true, value: 3 }, levels: [{ dir: 'up', value: 205279 }], kinds: { F1: true, F4: false, D5: false, F2: false } },
    199300, ['F1', 'D5', 'F2'], ids(), NOW) as AlertCond[]
  const local: Local = { watch: ['005930'], alerts: f, settings: syncedOf(defaultSettings()), scenarios: [] }
  const back = fromServer(toServer(local, null, '2026-12-03T00:00:00.000Z') as never)
  assert.deepEqual(back.alerts, f)
})

test("putCond · 시트: 새 사전 사건 조건은 같은 사건의 '*' 앞에(서버 _override 는 먼저 만난 것을 쓴다)", () => {
  const star: AlertCond = { id: 's1', event: 'F1', target: '*', level: 'notice', repeat: 'each', enabled: true }
  const other: AlertCond = { id: 'o1', event: 'A1', target: 'kospi', repeat: 'each', enabled: true }
  const a = makeCond({ event: 'F1', target: '005930', repeat: 'each', ring: true, level: 'alert', base: 'notice' }, 'n1') as AlertCond
  assert.deepEqual((putCond([other, star], a) as AlertCond[]).map(x => x.id), ['o1', 'n1', 's1'])
  const viaSheet = applyStockForm([other, star], '005930', { ...readStockForm([], '005930'), kinds: { F1: true, F4: false, D5: false, F2: false } }, null, ['F1'], ids(), NOW) as AlertCond[]
  assert.deepEqual(viaSheet.map(x => x.id), ['o1', 'pt1', 's1'])
  // 같은 사건 · 대상이 있으면 그 자리에서 바꾼다(id 유지)
  const had: AlertCond = { id: 'h1', event: 'F1', target: '005930', repeat: 'each', ring: false, enabled: true }
  assert.deepEqual(putCond([had], a), [{ ...a, id: 'h1' }])
})

test('종목 알림 시트: 읽기 → 켬 · 끔 → 다시 읽기', () => {
  const code = '005930'
  const u1: AlertCond = { id: 'u1', event: 'U1', target: code, value: 210000, dir: 'up', repeat: 'each', ring: true, enabled: true, name: '내가 붙인 이름' }
  const d5: AlertCond = { id: 'd5', event: 'D5', target: code, level: 'alert', repeat: 'each', ring: true, enabled: true }
  const start = [u1, d5]
  const f0 = readStockForm(start, code)
  assert.deepEqual(f0, { pct: { on: false, value: 3 }, levels: [{ dir: 'up', value: 210000 }], kinds: { F1: false, F4: false, D5: true, F2: false } })

  const want: StockForm = { pct: { on: true, value: 5 }, levels: [{ dir: 'down', value: 193321 }], kinds: { F1: true, F4: false, D5: false, F2: false } }
  const next = applyStockForm(start, code, want, 199300, ['F1', 'D5', 'F2'], ids(), NOW) as AlertCond[]
  assert.deepEqual(readStockForm(next, code), want)
  assert.ok(!next.some(a => a.id === 'u1' || a.id === 'd5'))                       // 뺀 칩 · 끈 줄 = 지움(enabled:false 로 남기지 않음)
  const nu1 = next.find(a => a.event === 'U1')!
  assert.equal(nu1.armSide, 'u')                                                     // 193,321 아래로 — 지금(199,300)은 위쪽
  assert.ok(nu1.armedAt)

  // 바꾼 것이 없으면 배열도 그대로
  assert.deepEqual(applyStockForm(next, code, readStockForm(next, code), 199300, ['F1', 'D5', 'F2'], ids(), NOW), next)
  // 꾸러미 등 다른 종목 · 보이지 않은 줄은 건드리지 않는다
  const f2other: AlertCond = { id: 'z', event: 'F2', target: '000660', level: 'alert', ring: true, repeat: 'each', enabled: true }
  const kept = applyStockForm([f2other], code, { ...readStockForm([], code), kinds: { F1: false, F4: false, D5: false, F2: true } }, null, ['F1'], ids(), NOW) as AlertCond[]
  assert.deepEqual(kept, [f2other])
  // 경보로 올려 둔 줄을 다시 켜도 경보 그대로
  const alarm: AlertCond = { id: 'al', event: 'F1', target: code, level: 'alarm', ring: false, repeat: 'each', enabled: true }
  const re = applyStockForm([alarm], code, { ...readStockForm([alarm], code), kinds: { F1: true, F4: false, D5: false, F2: false } }, null, ['F1'], ids(), NOW) as AlertCond[]
  assert.deepEqual(re, [{ ...alarm, ring: true }])
})

test('종목 알림 시트: 늘어서 한도를 넘으면 아무것도 바꾸지 않는다', () => {
  const full = Array.from({ length: ALERT_CAP }, (_, i): AlertCond => ({ id: `f${i}`, event: 'U2', target: `kospi${i}`, value: 2, repeat: 'each', ring: true, enabled: true }))
  const r = applyStockForm(full, '005930', { pct: { on: true, value: 3 }, levels: [], kinds: { F1: true, F4: false, D5: false, F2: false } }, null, ['F1'], ids(), NOW)
  assert.equal(r, CAP_MSG)
  // 줄기만 하면 한도가 차 있어도 된다
  const one = [...full.slice(1), { id: 'u2', event: 'U2', target: '005930', value: 3, repeat: 'each', ring: true, enabled: true } as AlertCond]
  assert.equal((applyStockForm(one, '005930', { pct: { on: false, value: 3 }, levels: [], kinds: { F1: false, F4: false, D5: false, F2: false } }, null, ['F1'], ids(), NOW) as AlertCond[]).length, ALERT_CAP - 1)
})

test('뉴스(F4) 켬 = 사전 등급(기록)과 다른 alert + ring', () => {
  const r = applyStockForm([], '005930', { ...readStockForm([], '005930'), kinds: { F1: false, F4: true, D5: false, F2: false } }, null, ['F1', 'F4'], ids(), NOW) as AlertCond[]
  assert.deepEqual(r, [{ id: 'pt1', event: 'F4', target: '005930', repeat: 'each', ring: true, enabled: true, level: 'alert' }])
  assert.equal(readStockForm(r, '005930').kinds.F4, true)
})

test('chipLevels: 현재가 ± n% — 원 단위 · 센트 버림', () => {
  assert.deepEqual(chipLevels(199300, 3, true), [{ dir: 'up', value: 205279 }, { dir: 'down', value: 193321 }])
  assert.deepEqual(chipLevels(187.37, 5, false), [{ dir: 'up', value: 196.73 }, { dir: 'down', value: 178 }])
  assert.deepEqual(chipLevels(null, 3, true), [])
})

test('sameStockForm: 닫기 전에 물을지 — 칩 차례, 끈 가격 변동의 단계 값은 바뀐 것이 아니다', () => {
  const a: StockForm = { pct: { on: false, value: 3 }, levels: [{ dir: 'up', value: 2 }, { dir: 'down', value: 1 }], kinds: { F1: false, F4: false, D5: false, F2: false } }
  assert.equal(sameStockForm(a, { ...a, levels: [a.levels[1], a.levels[0]] }), true)
  assert.equal(sameStockForm(a, { ...a, pct: { on: false, value: 5 } }), true)
  assert.equal(sameStockForm(a, { ...a, pct: { on: true, value: 3 } }), false)
  assert.equal(sameStockForm({ ...a, pct: { on: true, value: 3 } }, { ...a, pct: { on: true, value: 5 } }), false)
  assert.equal(sameStockForm(a, { ...a, levels: [a.levels[0]] }), false)
  assert.equal(sameStockForm(a, { ...a, kinds: { ...a.kinds, F4: true } }), false)
})
