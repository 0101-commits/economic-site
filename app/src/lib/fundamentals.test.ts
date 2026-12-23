import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bigMoney, fundaBasis, fundaRow, invMetrics } from './fundamentals.ts'

const ss = { name: '삼성전자', year: 2025, eps: 9041.36, bps: 87264.07, shares: 5e9, dps: 1446, roe: 10.4, opMargin: 13.1, debtRatio: 29.9 }

test('투자 지표: PER · PBR · 시가총액 · 배당수익률은 지금 가격으로 계산, 나머지는 사업보고서 값', () => {
  const m = invMetrics(ss, 100_000, true, 50.123)
  assert.deepEqual(m.map(x => [x.id, x.value]), [
    ['per', '11.06배'], ['pbr', '1.15배'], ['mktcap', '500.0조원'], ['divYield', '1.45%'],
    ['roe', '10.4%'], ['opMargin', '13.1%'], ['debtRatio', '29.9%'], ['fhold', '50.12%'],
  ])
})

test('투자 지표: 순이익 · 순자산이 0 이하거나 값이 없으면 「—」(음수 배수를 적지 않는다)', () => {
  const m = invMetrics({ eps: -10, bps: 0, shares: null, dps: 0 }, 5_000, true)
  assert.deepEqual(m.map(x => x.value), ['—', '—', '—', '0.00%', '—', '—', '—'])
  assert.deepEqual(invMetrics(ss, null, true).slice(0, 4).map(x => x.value), ['—', '—', '—', '—'])   // 가격 없음
  assert.deepEqual(invMetrics(undefined, 1, true, 3).map(x => x.id), ['fhold'])                     // 행이 없으면 소진율만
  assert.deepEqual(invMetrics(undefined, 1, true), [])
})

test('투자 지표: 미국은 요약 값 그대로(PER 없으면 가격 ÷ EPS)', () => {
  const m = invMetrics({ eps: 6.5, pbr: 40.2, marketCap: 3.9e12, divYield: 0.42, roe: 150.1 }, 260, false, 9)
  assert.deepEqual(m.map(x => [x.id, x.value]), [
    ['per', '40.00배'], ['pbr', '40.20배'], ['mktcap', '3.9조 달러'], ['divYield', '0.42%'],
    ['roe', '150.1%'], ['opMargin', '—'], ['debtRatio', '—'],
  ])
})

test('찾기 · 기준 글 · 큰 돈', () => {
  const f = { kr: { '005930': ss }, us: { AAPL: { per: 30 } } }
  assert.equal(fundaRow(f, '005930', true), ss)
  assert.deepEqual(fundaRow(f, 'aapl', false), { per: 30 })
  assert.equal(fundaRow(null, '005930', true), undefined)
  assert.equal(fundaBasis(ss, true), '2025년 사업보고서 · OpenDART, PER · PBR · 배당수익률은 지금 가격으로 계산')
  assert.equal(fundaBasis(undefined, true), null)
  assert.equal(bigMoney(8.25e11, '원'), '8,250억원')
})
