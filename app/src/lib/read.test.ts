// 읽는 값 표기(lib/read.ts) — 부호 · 단위 · 범위 · 기준 기간 말 · 컨센서스 대비 말 · 칸 바꾸기.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { asRead, consText, fmtRead, kindTag, pendingRelease, readRow, refDate, refLabel, releasedLabel, type Read } from './read.ts'
import type { StripItem } from './bundle.ts'

const cell = (o: Partial<Read['main']>): Read['main'] => ({ b: 'mom', word: '전월 대비', short: '전월비', value: 0.4, unit: '%', dec: 1, sign: true, src: 'official', ...o })

test('fmtRead: 변화율은 부호, 수준은 부호 없음, 범위는 하단~상단, 단위는 붙여 쓴다', () => {
  assert.equal(fmtRead(cell({})), '+0.4%')
  assert.equal(fmtRead(cell({ value: -0.1 })), '-0.1%')
  assert.equal(fmtRead(cell({ value: 0 })), '0.0%')
  assert.equal(fmtRead(cell({ b: 'level', sign: false, value: 4.1 })), '4.1%')
  assert.equal(fmtRead(cell({ b: 'dmom', unit: '만 명', value: 16.5 })), '+16.5만 명')
  assert.equal(fmtRead(cell({ b: 'range', sign: false, value: 4, lo: 3.75, dec: 2 })), '3.75~4.00%')
  assert.equal(fmtRead(cell({ b: 'level', sign: false, unit: '억 달러', value: 1210.5 })), '1,210.5억 달러')
  assert.equal(fmtRead(cell({ value: null })), '—')
})

test('refLabel · releasedLabel · refDate', () => {
  assert.equal(refLabel('2026-10'), '10월분')
  assert.equal(refLabel('2026-Q3'), '3분기')
  assert.equal(refLabel('2026-11-14'), '11/14')
  assert.equal(releasedLabel('2026-11-10'), '11/10 발표')
  assert.equal(refDate('2026-Q3'), '2026-07-01')
  assert.equal(refDate('2026-10'), '2026-10-01')
})

test('consText: 같음 · %p 높음/낮음 · 인원은 많음/적음 · 컨센서스 없으면 null', () => {
  const r = (o: Partial<Read>): Read => ({ ref: '2026-10', freq: 'M', main: cell({}), subs: [], ...o })
  assert.equal(consText(r({ cons: 0.3, diff: 0 })), '같음')
  assert.equal(consText(r({ cons: 0.3, diff: 0.1 })), '0.1%p 높음')
  assert.equal(consText(r({ cons: 2.9, diff: -0.1 })), '0.1%p 낮음')
  assert.equal(consText(r({ main: cell({ b: 'dmom', unit: '만 명' }), cons: 6.5, diff: 10 })), '10.0만 명 많음')
  assert.equal(consText(r({})), null)
})

test('asRead: 큰 숫자 = 읽는 값, 이름 = 나라 + 읽는 이름, 시계열 = 읽는 값(지수 아님)', () => {
  const it: StripItem = {
    id: 'cpi_us', label: '소비자물가지수 (CPI)', short: '미국 소비자물가지수', decimals: 1, value: 337.476, change: 1.18, changePct: 0.35,
    unit: '지수 (1982-84=100)', asOf: '2026-10', country: 'us',
    read: { name: '소비자물가', ref: '2026-10', freq: 'M', main: cell({}), subs: [], prev: 0.6, series: [['2026-09', 0.6], ['2026-10', 0.4]] },
  }
  const r = asRead(it)
  assert.equal(r.value, 0.4)
  assert.equal(r.label, '미국 소비자물가')
  assert.equal(r.unit, '%')
  assert.equal(r.change, -0.2)
  assert.equal(r.changePct, null)
  assert.deepEqual(r.series, [['2026-09-01', 0.6], ['2026-10-01', 0.4]])
  const plain = { ...it, read: undefined }
  assert.equal(asRead(plain), plain)      // read 없으면 그대로
})

test('pendingRelease: 일정에 더 새 기간의 실제 값이 있으면 칩 글, 아니면 null', () => {
  const it = { country: 'us', read: { name: '소비자물가', ref: '2026-10', freq: 'M', main: cell({}), subs: [] } as Read }
  const ev = (o: object) => ({ cc: 'US', name: '미국 CPI (전월비)', act: '+0.3%', ref: '2026-11', ...o })
  assert.deepEqual(pendingRelease(it, [ev({})]), { ref: '2026-11', label: '11월 발표됐지만 아직 자료에 들어오지 않음' })
  assert.equal(pendingRelease(it, [ev({ act: null })]), null)               // 아직 발표 전
  assert.equal(pendingRelease(it, [ev({ ref: '2026-10' })]), null)          // 같은 기간
  assert.equal(pendingRelease(it, [ev({ cc: 'KR' })]), null)                // 다른 나라
  assert.equal(pendingRelease(it, [ev({ name: '미국 PPI' })]), null)        // 다른 지표
  assert.equal(pendingRelease(it, [ev({ ref: '2026-Q4' })]), null)          // 주기가 다름
  assert.equal(pendingRelease({ country: 'us' }, [ev({})]), null)           // 읽는 값 없음
  const q = { country: 'us', read: { name: 'GDP 성장률', ref: '2026-Q2', freq: 'Q', main: cell({}), subs: [] } as Read }
  assert.equal(pendingRelease(q, [ev({ name: 'GDP', ref: '2026-Q3' })])?.label, '3분기 발표됐지만 아직 자료에 들어오지 않음')
})

test('kindTag: 자료 종류 꼬리표 — 영어 열쇠와 우리말 모두, 확정값 · 모르는 종류는 null', () => {
  assert.equal(kindTag('flash'), '속보')
  assert.equal(kindTag('prelim20'), '1~20일 잠정')
  assert.equal(kindTag('월평균'), '월평균')
  assert.equal(kindTag('revised'), '수정')
  assert.equal(kindTag('1~10일 잠정'), '1~10일 잠정')
  assert.equal(kindTag('final'), null)
  assert.equal(kindTag(undefined), null)
})

test('readRow: 관심 목록 · 관심 표도 지표 카드와 같은 읽는 값(원지수 · 원 등락률이 아니라)', () => {
  // 감사 2026-12: 관심 목록이 「미국 소비자물가지수 337.2 −0.08%」, 같은 지표 카드는 「+0.4% 전월비」였다
  const it: StripItem = {
    id: 'cpi_us', label: '소비자물가지수 (CPI)', short: '미국 소비자물가지수', decimals: 1, value: 337.476, change: -0.27, changePct: -0.08,
    unit: '지수 (1982-84=100)', asOf: '2026-10', country: 'us',
    read: { name: '소비자물가', ref: '2026-10', freq: 'M', kind: '속보', main: cell({}), subs: [], prev: 0.6, series: [['2026-10', 0.4]] },
  }
  const r = readRow(it)!
  assert.equal(r.value, '+0.4%')
  assert.equal(r.line, '속보 · 전월비 · 지난달 +0.6%')
  assert.equal(r.item.label, '미국 소비자물가')
  assert.equal(r.item.changePct, null)                     // 원지수 등락률은 쓰지 않는다
  assert.equal(r.read, it.read)
  assert.equal(readRow({ ...it, read: undefined }), null)  // 종목 · 읽는 값 없는 지표는 원값 그대로
  assert.equal(readRow({ ...it, read: { ...it.read!, main: cell({ value: null }) } }), null)
  assert.equal(readRow(undefined), null)
})

test('관심 값 줄 · 관심 표 · 지표 카드 · 오른쪽 패널(관심 · 최근 본 · 검색)이 같은 도우미(readRow)를 쓴다', () => {
  // 오른쪽 패널 관심 탭(PC 의 관심 목록)은 ValueCell 로 그린다 — 이것만 원지수 「337.2 −0.08%」로 남아 있었다(검토 2026-12-12)
  for (const f of ['../components/home/parts.tsx', '../components/watch/WatchTable.tsx', '../components/panels.tsx', '../components/Rail.tsx']) {
    const src = readFileSync(new URL(f, import.meta.url), 'utf8')
    assert.match(src, /readRow\(/, `${f} 가 readRow 를 쓰지 않는다`)
  }
})
