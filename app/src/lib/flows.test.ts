// 자가검사: node --test src/lib/flows.test.ts (app 폴더에서)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { flowId, signed, plain, marketRows, periodRows, sumLast, flowRange, niceTicks, md, type FlowRow } from './flows.ts'

const row = (d: string, r: number, f: number, i: number): FlowRow => ({ d, retail: r, foreign: f, inst: i })

test('flowId: 수급 지표 id 만 잡는다', () => {
  assert.deepEqual(flowId('flow_foreign'), { who: 'foreign', five: false })
  assert.deepEqual(flowId('flow_inst_5d'), { who: 'inst', five: true })
  assert.equal(flowId('flow_x'), null)
  assert.equal(flowId('kospi'), null)
})

test('signed · plain: 부호와 마이너스 기호', () => {
  assert.equal(signed(6572), '+6,572')
  assert.equal(signed(-77332), '−77,332')
  assert.equal(signed(0.2), '0')
  assert.equal(signed(null), '—')
  assert.equal(plain(-20000), '−20,000')
})

test('marketRows: investorDaily 우선, 없으면 옛 표(코스피만)', () => {
  const a = marketRows({ investorDaily: { markets: { KOSPI: [row('2026-12-03', 1, 2, 3)], KOSDAQ: [row('2026-12-03', 4, 5, 6)] } } })
  assert.deepEqual(Object.keys(a), ['KOSPI', 'KOSDAQ'])
  const b = marketRows({ investors: { columns: ['date', 'foreign', 'inst', 'retail'], rows: [['2026-12-03', 2, 3, 1]] } })
  assert.deepEqual(b.KOSPI, [row('2026-12-03', 1, 2, 3)])
  assert.deepEqual(marketRows(null), {})
})

test('periodRows · sumLast · flowRange', () => {
  const rows = Array.from({ length: 30 }, (_, i) => row(`2026-11-${String(i + 1).padStart(2, '0')}`, i, -i - 1, 10))
  assert.equal(periodRows(rows, '1w').length, 5)
  assert.equal(sumLast(rows, 'inst', 5), 50)
  assert.equal(sumLast(rows.slice(0, 3), 'inst', 5), null)
  assert.equal(sumLast([...rows.slice(0, 4), { ...row('x', 0, 0, 0), inst: null }], 'inst', 5), null)
  assert.deepEqual(flowRange(rows, 'foreign'), { low: -30, high: -1 })
  assert.equal(flowRange([], 'foreign'), null)
})

test('niceTicks: 0 을 지나고 값을 덮는다', () => {
  const t = niceTicks(-77332, 72410)
  assert.ok(t.includes(0) && t[0] <= -77332 && t[t.length - 1] >= 72410)
  assert.deepEqual(niceTicks(0, 10, 5), [0, 2, 4, 6, 8, 10])
})

test('md', () => assert.equal(md('2026-12-03'), '12/3'))
