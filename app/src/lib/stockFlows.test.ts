import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bundleRows, fetchStockFlows, flowLabel, mergeFlows, parseFlowsReply, parseNaverTrend, sharesShort, sharesTick } from './stockFlows.ts'

// 네이버 trend 모양(2026-12-04 실측) — 최신이 앞
const nrow = (code: string, bizdate: string, f: string, o: string, p: string, hold = '46.06%') => ({
  itemCode: code, bizdate, foreignerPureBuyQuant: f, foreignerHoldRatio: hold, organPureBuyQuant: o, individualPureBuyQuant: p, closePrice: '200,000',
})

test('parseNaverTrend: 부호 · 쉼표 · % 를 숫자로, 다른 코드 · 날짜 꼴 · 빈 행은 버리고 오름차순', () => {
  const rows = parseNaverTrend([
    nrow('005930', '20261203', '+1,468,553', '+1,366,556', '-2,703,671'),
    nrow('000660', '20261203', '+1', '+1', '-2'),
    nrow('005930', '2026-12-02', '+1', '+1', '-2'),
    nrow('005930', '20261201', '-', '-', '-'),
    nrow('005930', '20261130', '0', '+5', '-5', '120%'),
  ], '005930')!
  assert.deepEqual(rows.map(r => r.d), ['2026-11-30', '2026-12-03'])
  assert.deepEqual(rows[1], { d: '2026-12-03', retail: -2703671, foreign: 1468553, inst: 1366556, fhold: 46.06, src: 'naver' })
  assert.equal(rows[0].fhold, null)   // 보유율 0~100 밖
  assert.equal(parseNaverTrend({ error: 1 }, '005930'), null)
  assert.deepEqual(parseNaverTrend([], '999999'), [])
})

test('parseFlowsReply: 코드가 다르거나 모양이 아니면 null, 행은 오름차순', () => {
  const j = { code: '005930', rows: [{ d: '2026-12-03', retail: -3, foreign: 1, inst: 2, fhold: 46.06 }, { d: '2026-12-02', retail: 1, foreign: null, inst: null, fhold: null }, { d: 'x', retail: 1 }] }
  assert.deepEqual(parseFlowsReply(j, '005930')!.map(r => r.d), ['2026-12-02', '2026-12-03'])
  assert.equal(parseFlowsReply(j, '000660'), null)
  assert.equal(parseFlowsReply({ code: '005930' }, '005930'), null)
})

test('bundleRows: 묶음 칸(주) → 행, fholdRate 비율은 % 로', () => {
  const rows = bundleRows([['2026-12-04', -112, -2655, 6406, 0.0008], ['2026-12-03', 5, 6, 7, null], ['bad', 1, 1, 1, 0]], ['date', 'foreign', 'inst', 'retail', 'fholdRate'])
  assert.deepEqual(rows.map(r => r.d), ['2026-12-03', '2026-12-04'])
  assert.equal(rows[1].foreign, -112)
  assert.equal(rows[1].retail, 6406)
  assert.ok(Math.abs((rows[1].fhold ?? 0) - 0.08) < 1e-9)
  assert.equal(rows[1].src, 'bundle')
  assert.deepEqual(bundleRows(undefined), [])
})

test('mergeFlows: 같은 날짜는 묶음 행, 없는 날짜는 네이버로 채움', () => {
  const b = bundleRows([['2026-12-04', 1, 1, 1, 0.5], ['2026-12-03', 9, 9, 9, 0.5]])
  const n = parseNaverTrend([nrow('005930', '20261203', '+5', '+5', '-10'), nrow('005930', '20261202', '+5', '+5', '-10')], '005930')!
  const m = mergeFlows(b, n)
  assert.deepEqual(m.map(r => [r.d, r.src]), [['2026-12-02', 'naver'], ['2026-12-03', 'bundle'], ['2026-12-04', 'bundle']])
  assert.equal(m[1].foreign, 9)
})

test('flowLabel: 묶음의 오늘 행은 15:30 전이거나 live 면 장중 잠정, 그 밖은 마감', () => {
  const at = (s: string) => Date.parse(s + '+09:00')
  assert.equal(flowLabel({ d: '2026-12-04', src: 'bundle' }, 'ok', at('2026-12-04T13:45:00')), '12/4 장중 잠정')
  assert.equal(flowLabel({ d: '2026-12-04', src: 'bundle' }, 'live', at('2026-12-04T16:00:00')), '12/4 장중 잠정')
  assert.equal(flowLabel({ d: '2026-12-04', src: 'bundle' }, 'ok', at('2026-12-04T19:00:00')), '12/4 마감')
  assert.equal(flowLabel({ d: '2026-12-03', src: 'bundle' }, 'live', at('2026-12-04T10:00:00')), '12/3 마감')
  assert.equal(flowLabel({ d: '2026-12-03', src: 'naver' }, undefined, at('2026-12-04T10:00:00')), '12/3 마감')
})

test('sharesShort · sharesTick: 1만 미만 그대로, 100만 미만 소수 한 자리 만, 그 위 만', () => {
  assert.equal(sharesShort(null), '—')
  assert.equal(sharesShort(0), '0')
  assert.equal(sharesShort(1234), '+1,234')
  assert.equal(sharesShort(-9999), '−9,999')
  assert.equal(sharesShort(146855), '+14.7만')
  assert.equal(sharesShort(-2703671), '−270만')
  assert.equal(sharesShort(1468553), '+147만')
  assert.equal(sharesTick(-3000000), '−300만')
  assert.equal(sharesTick(2000), '2,000')
})

test('fetchStockFlows: /flows 가 없으면(옛 Worker 상태 응답) 일반 프록시로 같은 원천을 읽고, 보관 끝까지 다시 묻지 않는다', async () => {
  const seen: string[] = []
  const orig = globalThis.fetch
  globalThis.fetch = (async (u: string) => {
    seen.push(String(u))
    if (String(u).includes('/flows?')) return new Response(JSON.stringify({ ok: true, service: 'ecom-dashboard-proxy' }), { status: 200 })   // 옛 Worker = 상태 응답
    return new Response(JSON.stringify([nrow('123450', '20261203', '+1', '+2', '-3')]), { status: 200 })
  }) as typeof fetch
  try {
    const rows = await fetchStockFlows('123450', 1_000)
    assert.equal(rows.length, 1)
    assert.ok(seen[1].includes('?url=') && decodeURIComponent(seen[1]).includes('/api/stock/123450/trend?pageSize=60'))
    await fetchStockFlows('123450', 2_000)
    assert.equal(seen.length, 2)
  } finally { globalThis.fetch = orig }
})
