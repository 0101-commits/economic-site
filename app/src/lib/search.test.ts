import { test } from 'node:test'
import assert from 'node:assert/strict'
import { nowIssues } from './search.ts'
import type { StockRow } from './detail.ts'
import type { RegRow, StripItem } from './bundle.ts'

const T = '2026-12-03'
const row = (code: string, name: string, chgPct: number | null): StockRow => ({ code, name, price: 1, chgPct })
const ref = [{ kind: '기사', label: 'x', url: 'https://a.kr/1', at: `${T}T10:00:00+09:00` }]
const strip = (id: string, short: string, changePct: number | null, reason?: string): StripItem =>
  ({ id, label: short, short, decimals: 2, value: 1, change: 0, changePct, asOf: `${T}T15:00:00+09:00`, reason } as StripItem)
const reg: RegRow[] = [{ id: 'gold', label: '금', short: '금', decimals: 2, asset: 'commodity', news: '귀금속' },
  { id: 'kospi', label: 'KOSPI', short: '코스피', decimals: 2, asset: 'equity', news: '주식' },
  { id: 'kosdaq', label: 'KOSDAQ', short: '코스닥', decimals: 2, asset: 'equity', news: '주식' }]

test('nowIssues: 이유 있는 종목 · 이유나 오늘 기사가 있는 지표를 등락 큰 순 3줄, 같은 문장은 한 번', () => {
  const reasons = { items: {
    '009150': { line: '거래대금 3위로 올랐어요', at: `${T}T10:45:00+09:00`, refs: ref },
    '000660': { line: '외국인이 샀어요', at: `${T}T10:45:00+09:00`, refs: ref },
    '005930': { line: '어제 이유', at: '2026-12-02T15:00:00+09:00', refs: ref },   // 어제 것은 안 쓴다
    '035720': { line: '값 없는 종목', at: `${T}T10:45:00+09:00`, refs: ref },
  } }
  const stocks = new Map([['009150', row('009150', '삼성전기', 7.75)], ['000660', row('000660', 'SK하이닉스', 4.6)],
    ['005930', row('005930', '삼성전자', 9.9)], ['035720', row('035720', '카카오', null)]])
  const news = { topics: { 귀금속: [{ title: '금값 하루 새 1만원 하락', url: 'https://b.kr', at: `${T}T09:00:00+09:00` }],
    주식: [{ title: '코스피 5500 돌파', url: 'https://c.kr', at: `${T}T14:00:00+09:00` }] } }
  const got = nowIssues({ reasons, stocks, reg, news, today: T,
    strip: [strip('gold', '금', -1.68), strip('kospi', '코스피', 3.17), strip('kosdaq', '코스닥', -5.2), strip('usdkrw', '달러원', 9, undefined)] }, 5)
  assert.deepEqual(got.map(x => [x.id, x.line]), [
    ['009150', '거래대금 3위로 올랐어요'], ['000660', '외국인이 샀어요'], ['kospi', '코스피 5500 돌파'], ['gold', '금값 하루 새 1만원 하락'],
  ])   // 코스닥은 코스피와 같은 기사라 빠진다 · 달러원은 이유도 기사도 없다
  assert.equal(nowIssues({ reasons, stocks, reg, news, today: T, strip: [] }).length, 2)
  // 띠 칸의 이유가 기사보다 먼저
  assert.equal(nowIssues({ reasons: null, stocks, reg, news, today: T, strip: [strip('kospi', '코스피', 3, '외국인 순매수')] })[0].line, '외국인 순매수')
  // 어제 기사는 안 쓴다
  assert.deepEqual(nowIssues({ reasons: null, stocks, reg, news, today: '2026-12-04', strip: [strip('gold', '금', -1)] }), [])
})
