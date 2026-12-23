import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { bigMoney, fundaBasis, fundaEmpty, fundaRow, invMetrics } from './fundamentals.ts'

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

test('투자 지표가 없을 때 한 줄: 미국 종목은 「아직 모으지 않아요」, 국내는 상위 종목부터 모은다고 적는다', () => {
  assert.equal(fundaEmpty(true, true), '투자 지표를 불러오는 중이에요')
  assert.equal(fundaEmpty(true, false), '투자 지표를 불러오는 중이에요')
  assert.equal(fundaEmpty(false, true), '아직 투자 지표를 모으지 않은 종목이에요. 시가총액, 거래대금 상위 종목부터 모아요.')
  // 수집기는 미국 종목을 시가총액 · 거래대금 순으로 모으지 않는다 — 곧 채워질 것처럼 말하지 않는다
  assert.equal(fundaEmpty(false, false), '미국 종목은 아직 투자 지표를 모으지 않아요.')
  assert.ok(!fundaEmpty(false, false).includes('상위 종목부터'))
})

test('종목 화면은 빈 투자 지표 줄을 fundaEmpty 하나로 적는다(시장과 무관한 글을 다시 박지 않는다)', () => {
  const src = readFileSync(fileURLToPath(new URL('../components/detail/Stock.tsx', import.meta.url)), 'utf8')
  assert.ok(!src.includes('상위 종목부터 모아요'), 'Stock.tsx 에 안내 글이 직접 적혀 있다')
  assert.ok((src.match(/fundaEmpty\(/g) ?? []).length >= 2, '폰 · PC 두 자리 모두 fundaEmpty 를 써야 한다')
})
