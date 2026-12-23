import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bollinger, ema, extremes, firstAfter, macd, range52Ohlc, resample, returnSince, rsi, sma, spanCut, upTo, type Candle } from './ta.ts'

const near = (a: (number | null)[], b: (number | null)[]) =>
  assert.deepEqual(a.map(x => (x == null ? x : Math.round(x * 1e4) / 1e4)), b)

test('이동평균 · EMA: 앞 칸은 비우고, EMA 첫 값은 앞 n 개 단순 평균', () => {
  near(sma([1, 2, 3, 4, 5], 3), [null, null, 2, 3, 4])
  near(ema([1, 2, 3, 4, 5], 3), [null, null, 2, 3, 4])
  near(ema([null, null, 2, 4, 8], 2), [null, null, null, 3, 6.3333])   // 빈 값 뒤부터 · k = 2/3
  near(ema([1, 2], 3), [null, null])
})

test('볼린저밴드: 평균 ± 2 × 모표준편차', () => {
  const b = bollinger([1, 2, 3, 4], 3, 2)
  assert.equal(b[1].mid, null)
  near([b[2].mid, b[2].up, b[2].lo], [2, 3.633, 0.367])
})

test('RSI: 와일더 평활(첫 평균은 단순 평균) · 내린 폭 0 이면 100 · 둘 다 0 이면 50', () => {
  near(rsi([1, 2, 3, 2, 3], 2), [null, null, 100, 50, 75])
  near(rsi([5, 5, 5], 2), [null, null, 50])
  near(rsi([1, 2], 2), [null, null])
})

test('MACD: 빠른 EMA − 느린 EMA, 신호선 = MACD 의 EMA', () => {
  const m = macd([1, 2, 4, 8, 16, 32], 2, 3, 2)
  // EMA2 = [_, 1.5, 3.1667, 6.3889, 12.7963, 25.5988] · EMA3 = [_, _, 2.3333, 5.1667, 10.5833, 21.2917]
  near(m.map(x => x.macd), [null, null, 0.8333, 1.2222, 2.213, 4.3071])
  near(m.map(x => x.signal), [null, null, null, 1.0278, 1.8179, 3.4774])
  near(m.map(x => x.hist), [null, null, null, 0.1944, 0.3951, 0.8297])
})

const c = (d: string, o: number, h: number, l: number, cl: number, v: number | null = 10): Candle => ({ d, o, h, l, c: cl, v })

test('주봉 · 월봉: 월요일 시작 주 · 첫 시가 · 끝 종가 · 최고 · 최저 · 거래량 합', () => {
  const day = [
    c('2026-11-27', 10, 12, 9, 11),                     // 금
    c('2026-11-30', 11, 15, 10, 14), c('2026-12-02', 14, 16, 13, 13, null), c('2026-12-04', 13, 14, 8, 9, 5),   // 월 · 수 · 금
    c('2026-12-07', 9, 10, 9, 10),                      // 다음 주 월
  ]
  assert.deepEqual(resample(day, 'W'), [
    c('2026-11-27', 10, 12, 9, 11), c('2026-11-30', 11, 16, 8, 9, 15), c('2026-12-07', 9, 10, 9, 10),
  ])
  assert.deepEqual(resample(day, 'M').map(x => [x.d, x.o, x.h, x.l, x.c, x.v]), [['2026-11-27', 10, 15, 9, 14, 20], ['2026-12-02', 14, 16, 8, 10, 15]])
  assert.equal(resample(day, 'D'), day)
  assert.deepEqual(resample([c('2026-12-02', 1, 1, 1, 1, null)], 'W')[0].v, null)
})

test('기간 칩: 끝 날짜에서 거꾸로 자르고, 수익률 기준은 자르는 날 또는 그 앞 마지막 값', () => {
  assert.equal(spanCut('2026-12-03', '1w'), '2026-11-26')
  assert.equal(spanCut('2026-12-03', '3m'), '2026-09-03')
  assert.equal(spanCut('2026-12-03', '1y'), '2025-12-03')
  assert.equal(spanCut('2026-12-03', '5y'), '2021-12-03')
  // 말일: 달을 뺀 뒤 그 달에 같은 날이 없으면 그 달 말일 — 다음 달로 넘어가 봉 2~3개를 잃지 않는다(05-31 → 02-31 → 03-03 이던 것)
  assert.equal(spanCut('2026-05-31', '3m'), '2026-02-28')
  assert.equal(spanCut('2028-05-31', '3m'), '2028-02-29')   // 윤년 2월
  assert.equal(spanCut('2026-07-31', '3m'), '2026-04-30')
  assert.equal(spanCut('2026-12-31', '3m'), '2026-09-30')
  assert.equal(spanCut('2026-03-31', '3m'), '2025-12-31')   // 같은 날이 있으면 그대로
  assert.equal(spanCut('2028-02-29', '1y'), '2027-02-28')
  assert.equal(spanCut('2028-02-29', '5y'), '2023-02-28')
  assert.equal(spanCut('2026-03-03', '1w'), '2026-02-24')   // 1주는 날짜 빼기 그대로
  const pts: [string, number][] = [['2026-11-25', 100], ['2026-11-26', 80], ['2026-11-27', 90], ['2026-12-03', 120]]
  assert.equal(Math.round(returnSince(pts, '2026-11-26')! * 1e6) / 1e6, 50)                     // 기준 80(자르는 날 값)
  assert.equal(Math.round(returnSince(pts, '2026-11-24')! * 1e6) / 1e6, 20)                     // 자료가 하루 늦게 시작 — 첫 값 100 을 기준으로
  assert.equal(returnSince(pts, '2026-10-01'), null)                     // 한 달 넘게 모자라면 기준을 지어내지 않는다
  assert.equal(firstAfter(pts.map(([d]) => ({ d })), '2026-11-26'), 2)
  assert.equal(firstAfter([{ d: '2026-01-01' }], '2026-12-01'), 1)
})

test('최고 · 최저: 보이는 봉 안에서 고가 최대 · 저가 최소', () => {
  const cs = [c('a', 1, 50, 1, 1), c('b', 1, 9, 3, 1), c('c', 1, 12, 2, 1), c('d', 1, 11, 4, 1)]
  assert.deepEqual(extremes(cs, 1), { hi: { i: 2, v: 12 }, lo: { i: 2, v: 2 } })
  assert.equal(extremes(cs, 4), null)
})

test('52주 최저 · 최고: 365일 안 봉의 저가 · 고가, 350일보다 짧으면 null', () => {
  const cs = [c('2025-12-01', 5, 500, 1, 5), c('2025-12-04', 5, 30, 4, 5), c('2026-06-01', 5, 40, 3, 5), c('2026-12-03', 5, 20, 10, 5)]
  assert.deepEqual(range52Ohlc(cs), { low: 3, high: 40 })        // 2025-12-01 봉은 365일 밖 · 12-04 는 안(저가 4 > 3)
  assert.equal(range52Ohlc(cs.slice(2)), null)
  assert.equal(range52Ohlc(null), null)
})

test('upTo: 거래가 멈춘 종목은 지수도 그날까지만 견준다', () => {
  const idx: [string, number][] = [['2026-01-02', 100], ['2026-04-02', 110], ['2026-12-01', 220]]
  assert.deepEqual(upTo(idx, '2026-04-02'), idx.slice(0, 2))
  assert.equal(Math.round(returnSince(upTo(idx, '2026-04-02'), '2026-01-02')!), 10)
})
