import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bothBought, briefFacts, eokText, fearBand, isLevInv, keepRank, recentCorp, rsiLast, rsiSide, volRatio } from './signals.ts'
import type { Candle } from './ta.ts'

const day = (i: number) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10)
const mk = (closes: number[], vols?: (number | null)[]): Candle[] =>
  closes.map((c, i) => ({ d: day(i), o: c, h: c, l: c, c, v: vols ? vols[i] : 100 }))

test('rsiLast · rsiSide: 오르기만 하면 100(70 이상), 내리기만 하면 0(30 이하), 봉이 모자라면 null', () => {
  assert.equal(rsiLast(mk(Array.from({ length: 20 }, (_, i) => 100 + i))), 100)
  assert.equal(rsiSide(rsiLast(mk(Array.from({ length: 20 }, (_, i) => 100 + i)))), 'hi')
  assert.equal(rsiLast(mk(Array.from({ length: 20 }, (_, i) => 100 - i))), 0)
  assert.equal(rsiSide(0), 'lo')
  assert.equal(rsiSide(50), null)
  assert.equal(rsiSide(70), 'hi')
  assert.equal(rsiSide(30), 'lo')
  assert.equal(rsiLast(mk([1, 2, 3])), null)
  assert.equal(rsiLast(null), null)
})

test('volRatio: 마지막 거래량 ÷ 앞 20봉 평균, 빈 거래량은 빼고 센다', () => {
  const vols = [...Array(20).fill(100), 300]
  assert.equal(volRatio(mk(Array(21).fill(10), vols)), 3)
  // 앞 봉 가운데 하나가 비어도 남은 것으로 평균(19개 = 100)
  const v2 = [...Array(19).fill(100), null, 250]
  assert.equal(volRatio(mk(Array(21).fill(10), v2)), 2.5)
  // 마지막 거래량이 없으면 null, 앞 봉이 n/2 밑이면 null
  assert.equal(volRatio(mk(Array(21).fill(10), [...Array(20).fill(100), null])), null)
  assert.equal(volRatio(mk(Array(6).fill(10), [100, 100, 100, 100, 100, 200])), null)
  assert.equal(volRatio(mk(Array(21).fill(10), [...Array(20).fill(0), 5])), null)
})

test('isLevInv: 레버리지 · 인버스 · 2X · 곱버스만', () => {
  for (const n of ['KODEX 레버리지', 'KODEX 200선물인버스2X', 'TIGER 미국나스닥100인버스', 'KODEX 방산TOP10레버리지', '곱버스 ETN']) assert.equal(isLevInv(n), true, n)
  for (const n of ['KODEX 200', 'TIGER 미국S&P500', '삼성전자', 'SK하이닉스', null, '']) assert.equal(isLevInv(n), false, String(n))
})

test('eokText · fearBand', () => {
  assert.equal(eokText(7412), '7,412억')
  assert.equal(eokText(-24032), '2.4조')
  assert.equal(fearBand(10), '극단적 공포')
  assert.equal(fearBand(36.6), '공포')
  assert.equal(fearBand(50), '중립')
  assert.equal(fearBand(60), '탐욕')
  assert.equal(fearBand(90), '극단적 탐욕')
})

test('briefFacts: 투자자 · 거래대금 1위 · 공포탐욕 차례, 없는 줄은 뺀다', () => {
  const lines = briefFacts({ foreign: 7412, inst: -1200 }, { name: 'SK하이닉스', amount: 6.469e12, chgPct: 3.4 }, { id: 'fear_greed', value: 36.6 })
  assert.deepEqual(lines, ['외국인 7,412억 순매수, 기관 1,200억 순매도', '거래대금 1위 SK하이닉스 6.47조 (▲ 3.40%)', '공포 · 탐욕 37, 공포 구간'])
  assert.deepEqual(briefFacts(null, null, null), [])
  assert.deepEqual(briefFacts({ foreign: -100, inst: null }, { name: 'A', amount: null, chgPct: 1 }, { id: 'fear_greed', value: null }), ['외국인 100억 순매도'])
})

test('bothBought: 마지막 날 외국인 · 기관 둘 다 순매수만, 합이 큰 순', () => {
  const cols = ['date', 'foreign', 'inst', 'retail', 'fholdRate']
  const items = {
    '000660': { name: 'SK하이닉스', investor: [['2026-12-02', -5, 3, 2, 0.5], ['2026-12-03', 100, 50, -150, 0.5]] },
    '005930': { name: '삼성전자', investor: [['2026-12-03', 500, 10, -510, 0.5]] },
    '035420': { name: 'NAVER', investor: [['2026-12-03', 100, -1, -99, 0.5]] },
    '000000': { name: '빈 종목', investor: [] },
  }
  assert.deepEqual(bothBought(items, cols).map(x => [x.code, x.foreign + x.inst]), [['005930', 510], ['000660', 150]])
  assert.deepEqual(bothBought(null, cols), [])
  assert.deepEqual(bothBought(items, ['date', 'retail']), [])
})

test('recentCorp: 고른 종목의 최근 7일(오늘 포함) 공시만, 새것부터', () => {
  const ev = [
    { date: '2026-11-26', code: 'A' }, { date: '2026-11-27', code: 'A', title: '7일 전 경계 안' },
    { date: '2026-12-03', code: 'B' }, { date: '2026-12-01', code: 'A' }, { date: '2026-12-02', code: 'C' }, { date: '2026-12-04', code: 'A' },
  ]
  assert.deepEqual(recentCorp(ev, new Set(['A', 'B']), '2026-12-03').map(e => e.date + e.code), ['2026-12-03B', '2026-12-01A', '2026-11-27A'])
  assert.deepEqual(recentCorp(null, new Set(['A']), '2026-12-03'), [])
})

test('keepRank: 숨긴 줄이 있어도 순위는 원래 자리', () => {
  const rows = [{ name: 'KODEX 레버리지' }, { name: 'SK하이닉스' }, { name: 'KODEX 200선물인버스2X' }, { name: '삼성전자' }]
  assert.deepEqual(keepRank(rows, r => !isLevInv(r.name)).map(x => [x.r.name, x.rank]), [['SK하이닉스', 2], ['삼성전자', 4]])
  assert.deepEqual(keepRank(rows, () => true).map(x => x.rank), [1, 2, 3, 4])
})
