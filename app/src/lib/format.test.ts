// 자가검사: npm test --prefix app  (node --test, 추가 도구 없음)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fmtShares, fmtNumber, fmtChange, changeDir, changeFromPct, scaled, asOfKind, asOfLabel, cellLabel, kindFromState, liveSrcLabel, staleHours, fmtPct, dayLabel, mdHm, marketCtx, marketLines, shortDate, heatStep, slicePeriods, monthsBack, range52, safeHref, oldestAsOf, type Market, type Pt , signText } from './format.ts'

// 계약 C1 의 장 상태 — 10/14(수) 국내 정규장 · 미국은 그날 밤 22:30 개장(서머타임: 마감 05:00)
const MK: Market = {
  state: 'open', label: '정규장', today: '2026-10-14', session: '2026-10-14', nextOpen: '2026-10-15T09:00:00+09:00',
  openAt: '2026-10-14T09:00:00+09:00', closeAt: '2026-10-14T15:30:00+09:00',
  us: { state: 'closed', label: '마감', session: '2026-10-13', openAt: '2026-10-14T22:30:00+09:00', closeAt: '2026-10-15T05:00:00+09:00', nextOpen: '2026-10-14T22:30:00+09:00' },
}
const lines = (m: Market | null, s: string) => marketLines(m, new Date(s)).map(l => `${l.on ? '●' : '○'} ${l.text}`)

test('marketLines: 장 상태 줄 — 묶음 개장 · 마감 칸을 지금 시각에 댄다', () => {
  assert.deepEqual(lines(MK, '2026-10-14T14:35:20+09:00'), ['● 국내 정규장 · 15:30 마감까지 55분', '○ 미국 장 닫힘 · 오늘 22:30 개장'])
  assert.deepEqual(lines(MK, '2026-10-14T10:00:00+09:00')[0], '● 국내 정규장 · 15:30 마감까지 5시간 30분')
  assert.deepEqual(lines(MK, '2026-10-14T13:30:00+09:00')[0], '● 국내 정규장 · 15:30 마감까지 2시간')
  assert.deepEqual(lines(MK, '2026-10-14T08:30:00+09:00')[0], '○ 국내 장 전 · 오늘 09:00 개장')
  // 묶음은 장중에 만들어졌지만 마감을 넘겼다 — 다음 묶음을 기다리지 않고 줄이 바뀐다
  assert.deepEqual(lines(MK, '2026-10-14T16:00:00+09:00')[0], '○ 국내 마감 · 내일 09:00')
  assert.deepEqual(lines(MK, '2026-10-14T23:00:00+09:00'), ['○ 국내 마감 · 내일 09:00', '● 미국 정규장 · 05:00 마감까지 6시간'])
  // 미국 장 전 · 장 뒤
  assert.deepEqual(lines({ ...MK, us: { ...MK.us, state: 'pre' } }, '2026-10-14T18:00:00+09:00')[1], '○ 미국 장 전 · 오늘 22:30 개장')
  assert.deepEqual(lines({ ...MK, us: { ...MK.us, state: 'after' } }, '2026-10-14T06:30:00+09:00')[1], '○ 미국 장 뒤 · 오늘 22:30 개장')
})

test('marketLines: 휴장 · 옛 묶음 · 묶음 없음', () => {
  const sat: Market = {
    state: 'holiday', label: '휴장', nextOpen: '2026-10-19T09:00:00+09:00', openAt: null, closeAt: null,
    us: { state: 'holiday', openAt: '2026-10-19T22:30:00+09:00', closeAt: '2026-10-20T05:00:00+09:00', nextOpen: '2026-10-19T22:30:00+09:00' },
  }
  assert.deepEqual(lines(sat, '2026-10-17T12:00:00+09:00'), ['○ 국내 휴장 · 다음 개장 10/19 09:00', '○ 미국 휴장 · 다음 개장 10/19 22:30'])
  assert.deepEqual(lines(sat, '2026-10-18T12:00:00+09:00')[0], '○ 국내 휴장 · 다음 개장 내일 09:00')
  // 시각 칸 · 미국 칸이 없는 옛 묶음 — 묶음 label + 다음 개장(종전 알약과 같은 정보), 국내만
  assert.deepEqual(lines({ state: 'closed', label: '장마감', nextOpen: '2026-10-15T09:00:00+09:00' }, '2026-10-14T17:00:00+09:00'), ['○ 국내 장마감 · 다음 개장 내일 09:00'])
  assert.deepEqual(lines({ state: 'open', label: '정규장' }, '2026-10-14T10:00:00+09:00'), ['● 국내 정규장'])
  assert.deepEqual(lines(null, '2026-10-14T10:00:00+09:00'), [])
})

test('cellLabel: 칸 시각 — 장 상태와 같으면 숨김, 다르면 「10/13 마감」 「10/9 기준」', () => {
  const ctx = marketCtx(MK)!
  assert.deepEqual(ctx, { sessions: ['2026-10-14', '2026-10-13'], closes: ['2026-10-14T15:30:00+09:00', '2026-10-15T05:00:00+09:00'] })
  assert.equal(marketCtx({ state: 'open', label: '정규장' }), null)   // 미국 칸이 없는 옛 묶음 → 종전 배지
  const now = new Date('2026-10-14T14:35:00+09:00')
  const c = (kind: Parameters<typeof cellLabel>[0], asOf: string, t = now) => { const r = cellLabel(kind, asOf, t, ctx); return r.late ? `!${r.text}` : r.text }
  assert.equal(c('live', '2026-10-14T14:35:00+09:00'), '')                    // 장중 실시간
  assert.equal(c('prev', '2026-10-13'), '10/13 마감')                         // 미국 마지막 세션(S&P 500)
  assert.equal(c('prev', '2026-10-09'), '!10/9 기준')                           // 그보다 앞선 값(FRED 10년 금리) — 주의색
  assert.equal(c('prev', '2026-10-14'), '')                                   // 오늘 날짜만 있는 값
  assert.equal(c('prev', '2026-10-14T11:00:03+09:00'), '!11:00 기준')            // 실시간 기한이 지난 장중 값
  assert.equal(c('prev', '2026-10-14T05:00:00+09:00'), '')                    // 오늘 새벽 미국 마감
  const evening = new Date('2026-10-14T17:10:00+09:00')
  assert.equal(c('prev', '2026-10-14T17:00:03+09:00', evening), '')           // 국내 마감 뒤 값(오늘 종가)
  assert.equal(c('prev', '2026-10-14T15:20:00+09:00', evening), '!15:20 기준')   // 마감 앞 값은 종가가 아니다
  assert.equal(c('delayed', '2026-10-14T14:00:00+09:00'), '!14:00 기준')
  assert.equal(c('filled', '2026-10-14T14:00:00+09:00'), '보강')
  assert.equal(c('prev', '2026-09'), '9월')
})

test('asOfLabel: 묶음 장 기준이 있으면 전일 = 마지막 세션, 종가 시각 = 묶음 마감', () => {
  const tue = new Date('2026-10-13T10:20:00+09:00')
  const ctx = { sessions: ['2026-10-13', '2026-10-12'], closes: ['2026-10-13T16:30:00+09:00', '2026-10-14T05:00:00+09:00'] }
  assert.equal(asOfLabel('prev', '2026-10-12', tue, null, ctx), '10/12 마감')
  assert.equal(asOfLabel('prev', '2026-10-08', tue, null, ctx), '10/8 기준')
  const late = new Date('2026-10-13T17:00:00+09:00')
  assert.equal(asOfLabel('prev', '2026-10-13T16:30:00+09:00', late, null, ctx), '10/13 마감')   // 마감이 늦춰진 날(묶음 closeAt)
  assert.equal(asOfLabel('prev', '2026-10-13T16:30:00+09:00', late, null), '16:30 기준')         // 묶음이 없으면 고정 표(15:30)
})

test('fmtNumber: 천 단위·자릿수·빈 값·음의 0', () => {
  assert.equal(fmtNumber(6961.32, 2), '6,961.32')
  assert.equal(fmtNumber(1359.6, 1), '1,359.6')
  assert.equal(fmtNumber(182940), '182,940')
  assert.equal(fmtNumber(5.264, 2), '5.26')
  assert.equal(fmtNumber(-0.001, 2), '0.00')
  assert.equal(fmtNumber(-12.5, 1), '-12.5')
  assert.equal(fmtNumber(null), '—')
  assert.equal(fmtNumber(NaN, 2), '—')
})

test('fmtChange: 부호 한 벌(+ · -), 반올림 0 은 보합', () => {
  assert.equal(fmtChange(44.6, 0.65, 1), '+44.6 (0.65%)')
  assert.equal(fmtChange(-44.6, -0.65, 1), '-44.6 (0.65%)')
  assert.equal(fmtChange(0.004, 0.01, 2), '0.00 (0.01%)')
  assert.equal(fmtChange(1234.5, null, 1), '+1,234.5')
  assert.equal(fmtChange(undefined, 1), '—')
  assert.equal(changeDir(0.004, 2), 'flat')   // 글자 0.00 이면 색도 보합
  assert.equal(changeDir(-0.006, 2), 'down')
})

test('fmtShares: 1만주 미만은 주 · 10만주 미만은 소수 한 자리 · 빈 값', () => {
  assert.equal(fmtShares(427), '427주')                 // 「0.0만주」였다(2026-10-12 화면 리뷰)
  assert.equal(fmtShares(8_343), '8,343주')
  assert.equal(fmtShares(12_345), '1.2만주')
  assert.equal(fmtShares(19_037_056), '1,904만주')
  assert.equal(fmtShares(null), '—')
})

test('changeFromPct: 등락률에서 변화량 복원', () => {
  // 전일 100 → 오늘 110 이면 등락률 10%, 변화량 10
  assert.ok(Math.abs(changeFromPct(110, 10) - 10) < 1e-9)
  assert.ok(Math.abs(changeFromPct(90, -10) + 10) < 1e-9)
})

test('asOfKind / asOfLabel: 네 갈래 판정', () => {
  const now = new Date('2026-10-01T15:50:00+09:00')
  assert.equal(asOfKind('2026-10-01T15:41:45+09:00', now), 'live')
  assert.equal(asOfLabel('live', '2026-10-01T15:41:45+09:00'), '15:41')
  assert.equal(asOfKind('2026-10-01T15:34:00+09:00', now), 'delayed')   // 16분 지남 — 기준 15분(묶음 liveMin)
  assert.equal(asOfKind('2026-10-01T14:00:00+09:00', now), 'delayed')
  assert.equal(asOfLabel('delayed', '2026-10-01T14:00:00+09:00'), '14:00 기준')
  assert.equal(asOfLabel('delayed', '2026-10-01', now), '10/1 기준')   // 묶음 stale + 날짜만 → 「지연 00:00」 이 아니다
  assert.equal(asOfKind('2026-09-30', now), 'prev')
  assert.equal(asOfLabel('prev', '2026-09-30', now), '9/30 마감')
  assert.equal(asOfLabel('prev', '2026-10-01T15:30:03+09:00', now), '10/1 마감')   // 오늘 장 마감 값
  assert.equal(asOfLabel('prev', '2026-10-01', now), '10/1 마감')                    // 오늘 날짜만 있는 값은 「전일」이 아니다
  // 장이 열린 날(묶음 market.state = open)의 그날 값은 아직 종가가 아니다 — 2026-10-12 장중 「종가 10/12」 실측
  assert.equal(asOfLabel('prev', '2026-10-01', now, '2026-10-01'), '오늘 10/1')
  assert.equal(asOfLabel('prev', '2026-10-01T11:00:03+09:00', now, '2026-10-01'), '11:00 기준')   // 실시간 기한이 지난 장중 목록(묶음 prev + 수집 시각)
  assert.equal(asOfLabel('prev', '2026-10-01T15:30:03+09:00', now, null), '10/1 마감')           // 국내 주식 마감 시각만 종가
  assert.equal(asOfLabel('prev', '2026-10-01T16:10:00+09:00', now, null), '16:10 기준')           // 24시간 자산(환율 · 금 · BTC)의 기한 지난 값은 종가가 아니다
  assert.equal(asOfLabel('prev', '2026-10-01T05:00:00+09:00', now, null), '10/1 마감')           // 미국 주식 마감(서머타임)
  assert.equal(asOfLabel('prev', '2026-09-30', now, '2026-10-01'), '9/30 마감')                   // 앞선 날은 그대로
  assert.equal(asOfLabel('prev', '2026-10-01', now, null), '10/1 마감')                           // 장이 닫힌 날은 종가
  // 「전일」은 바로 앞 평일만 — 10/13(화)에 FRED 10/8 금리가 「전일 10/8」로 나왔다
  const tue = new Date('2026-10-13T10:20:00+09:00')
  assert.equal(asOfLabel('prev', '2026-10-12', tue), '10/12 마감')
  assert.equal(asOfLabel('prev', '2026-10-08', tue), '10/8 기준')
  assert.equal(asOfLabel('prev', '2026-10-09', new Date('2026-10-12T10:00:00+09:00')), '10/9 마감')   // 월요일의 금요일 값은 전일
  assert.equal(asOfLabel('prev', '2026-10-11', new Date('2026-10-12T10:00:00+09:00')), '10/11 기준')  // 24시간 자산의 일요일 값
  assert.equal(asOfLabel('prev', '2026-10-12', new Date('2026-10-12T15:00:30Z')), '10/12 마감')       // 한국 자정 직후(UTC 는 아직 전날)
  assert.equal(asOfLabel('prev', '2026-Q2', now), '2분기')                            // 분기(GDP) — 「전일 4/1」이 아니다
  assert.equal(asOfLabel('prev', '2025-Q4', now), '25.4분기')
  assert.equal(asOfLabel('prev', '2025', now), '2025년')                              // 연간(중국 GDP)
  // 미국 날짜 9/30 23:00(UTC) = 한국 10/1 08:00 → 오늘 값이지만 오래됨
  assert.equal(asOfKind('2026-09-30T23:00:00Z', now), 'delayed')
  assert.equal(asOfKind('2026-10-01T15:41:45+09:00', now, { filled: true }), 'filled')
  assert.equal(asOfLabel('filled', 'x'), '보강')
  assert.equal(asOfLabel('prev', '2026-09', now), '9월')        // 월간 지표: 「전일 9/1」 이 아니다
  assert.equal(asOfLabel('prev', '2025-12', now), '25.12')
  assert.equal(asOfLabel('prev', 'JJA 2026', now), 'JJA 2026')  // 날짜가 아닌 기간 표기는 그대로
  assert.equal(asOfKind('엉터리', now), 'filled')
})

test('kindFromState: 묶음 상태 5종 → 배지 4갈래', () => {
  assert.equal(kindFromState('live'), 'live')
  assert.equal(kindFromState('prev'), 'prev')
  assert.equal(kindFromState('stale'), 'delayed')
  assert.equal(kindFromState('kept'), 'filled')
  assert.equal(kindFromState('missing'), null)
  assert.equal(kindFromState(undefined), undefined)   // 상태 없음 → 시각으로 직접 판정
  assert.equal(kindFromState('엉뚱'), undefined)
  // live 는 liveUntil 을 지나면 prev 로 내려간다
  const now = new Date('2026-10-01T10:20:00+09:00')
  assert.equal(kindFromState('live', '2026-10-01T10:30:00+09:00', now), 'live')
  assert.equal(kindFromState('live', '2026-10-01T10:15:00+09:00', now), 'prev')
  assert.equal(kindFromState('live', null, now), 'live')
  assert.equal(kindFromState('stale', '2026-10-01T10:15:00+09:00', now), 'delayed')   // liveUntil 은 live 에만
})

test('scaled: 화면 값 = 원본 ÷ scale', () => {
  assert.equal(scaled(65_400_000_000, 1e8), 654)          // 수출 → 억달러
  assert.equal(fmtNumber(scaled(9.1055, 0.01), 2), '910.55')  // 엔/원 → 100엔당 원
  assert.equal(scaled(5.26, undefined), 5.26)
  assert.equal(scaled(null, 1e8), null)
})

test('fmtPct · dayLabel · mdHm · shortDate: 표기 한 벌', () => {
  assert.equal(fmtPct(3.04), '+3.04%')
  assert.equal(fmtPct(-0.254), '-0.25%')
  assert.equal(fmtPct(-0.001), '0.00%')
  assert.equal(fmtPct(null), '—')
  assert.equal(dayLabel('2026-10-01'), '10월 1일 (목)')
  assert.equal(mdHm('2026-10-02T09:00:00+09:00'), '10/2 09:00')
  assert.equal(mdHm('2026-10-02'), '10/2')
  assert.equal(shortDate('2026-09-30'), '9/30')
  assert.equal(shortDate('2026-07'), '26.07')
  assert.equal(shortDate('JJA 2026'), 'JJA 2026')
})

test('heatStep: 경계 ±2.5 · ±1 · 0', () => {
  const cases: [number | null, number][] = [
    [3.27, 3], [2.5, 3], [2.49, 2], [1, 2], [0.99, 1], [0.004, 0], [0, 0], [-0.004, 0],
    [-0.06, -1], [-1, -2], [-2.49, -2], [-2.5, -3], [-3.27, -3], [null, 0], [NaN, 0],
  ]
  for (const [v, s] of cases) assert.equal(heatStep(v), s, `heatStep(${v})`)
})

test('slicePeriods · range52: 기간 칩과 52주 범위', () => {
  // 2025-10-01 ~ 2026-10-01 하루 한 점
  const daily: Pt[] = []
  for (let t = Date.UTC(2025, 9, 1); t <= Date.UTC(2026, 9, 1); t += 86_400_000) daily.push([new Date(t).toISOString().slice(0, 10), daily.length])
  const p = slicePeriods(daily)
  assert.deepEqual(Object.keys(p), ['1w', '3m', '1y'])
  assert.equal(p['1w']!.length, 7)                 // 9/25 ~ 10/1
  assert.equal(p['1w']![0][0], '2026-09-25')
  assert.equal(p['3m']![0][0], '2026-07-02')
  assert.equal(p['1y']![0][0], '2025-10-02')
  assert.deepEqual(range52(daily), { low: 1, high: 365 })
  // 3달짜리(원자재 65점)는 1년 칩이 3달과 같아 빠지고, 52주 범위도 없다
  const short = daily.slice(-65)
  assert.deepEqual(Object.keys(slicePeriods(short)), ['1w', '3m'])
  assert.equal(range52(short), null)
  // 월별 24점(성긴 시계열): 1주·3달은 만들지 않고 1년 12점 · 2년 24점. 전체는 2년과 같아 빠진다
  const monthly: Pt[] = []
  for (let i = 0; i < 24; i++) monthly.push([`${2024 + Math.floor((i + 9) / 12)}-${String((i + 9) % 12 + 1).padStart(2, '0')}`, i])
  assert.equal(monthly[monthly.length - 1][0], '2026-09')
  const mp = slicePeriods(monthly)
  assert.deepEqual(Object.keys(mp), ['1y', '2y'])
  assert.equal(mp['1y']!.length, 12)
  assert.equal(mp['2y']!.length, 24)
  // 월별 36점이면 「전체」가 2년 뒤에 선다
  const m36: Pt[] = []
  for (let i = 0; i < 36; i++) m36.push([`${2023 + Math.floor((i + 9) / 12)}-${String((i + 9) % 12 + 1).padStart(2, '0')}`, i])
  assert.deepEqual(Object.keys(slicePeriods(m36)), ['1y', '2y', 'all'])
  // 주별은 성긴 시계열이 아니다 — 3달 칩이 남는다
  assert.deepEqual(Object.keys(slicePeriods([['2026-09-01', 1], ['2026-09-08', 1], ['2026-09-15', 1], ['2026-09-22', 1]])), ['3m'])
  assert.deepEqual(slicePeriods([['2026-10-01', 1]]), {})
  assert.deepEqual(Object.keys(slicePeriods([['가', 1], ['나', 2]])), ['all'])   // 날짜를 못 읽으면 전체 하나
})

test('monthsBack: 그 달에 같은 날이 없으면 그 달 말일', () => {
  const f = (d: string, n: number) => new Date(monthsBack(Date.parse(d + 'T00:00:00Z'), n)).toISOString().slice(0, 10)
  assert.equal(f('2026-05-31', 3), '2026-02-28')
  assert.equal(f('2028-05-31', 3), '2028-02-29')
  assert.equal(f('2026-03-31', 1), '2026-02-28')
  assert.equal(f('2026-10-31', 1), '2026-09-30')
  assert.equal(f('2028-02-29', 12), '2027-02-28')
  assert.equal(f('2028-02-29', 48), '2024-02-29')   // 4년 전은 윤일이 있다
  assert.equal(f('2026-12-03', 3), '2026-09-03')
  assert.equal(f('2026-01-15', 2), '2025-11-15')     // 해를 넘어도 같은 날
  assert.equal(f('2026-05-31', 0), '2026-05-31')
})

test('slicePeriods: 말일에 끝나면 달을 뺀 날도 그 달 말일(다음 달로 넘어가 앞 점을 잃지 않는다)', () => {
  const days = (from: number, to: number): Pt[] => {
    const out: Pt[] = []
    for (let t = from; t <= to; t += 86_400_000) out.push([new Date(t).toISOString().slice(0, 10), out.length])
    return out
  }
  // 2025-01-01 ~ 2026-05-31: 3달 = 02-28 뒤(03-01부터). 종전엔 02-31 → 03-03 이 되어 03-01 · 03-02 가 빠졌다
  const may = slicePeriods(days(Date.UTC(2025, 0, 1), Date.UTC(2026, 4, 31)))
  assert.equal(may['3m']![0][0], '2026-03-01')
  assert.equal(may['1y']![0][0], '2025-06-01')
  // 2026-01-01 ~ 2028-02-29(윤일): 1년 = 2027-02-28 뒤, 2년 = 2026-02-28 뒤. 종전엔 03-01 뒤라 03-01 이 빠졌다
  const leap = slicePeriods(days(Date.UTC(2026, 0, 1), Date.UTC(2028, 1, 29)))
  assert.equal(leap['1y']![0][0], '2027-03-01')
  assert.equal(leap['2y']![0][0], '2026-03-01')
  assert.equal(leap['3m']![0][0], '2027-11-30')   // 11-29 는 그대로 있는 날 — 바뀌지 않는다
  assert.equal(leap['1w']![0][0], '2028-02-23')
})

test('slicePeriods: 분기 라벨(2026Q2 · 2026-Q2)도 날짜로 읽는다', () => {
  const q: Pt[] = ['2025Q1', '2025Q2', '2025Q3', '2025Q4', '2026Q1', '2026Q2'].map((d, i): Pt => [d, i])
  const p = slicePeriods(q)
  assert.deepEqual(Object.keys(p), ['1y', '2y'])
  assert.deepEqual(p['1y']!.map(x => x[0]), ['2025Q3', '2025Q4', '2026Q1', '2026Q2'])   // 끝 분기 첫 달 4/1 에서 1년 거꾸로
  assert.equal(p['2y']!.length, 6)
  assert.deepEqual(slicePeriods([['2025-Q4', 1], ['2026-Q1', 2], ['2026-Q2', 3]])['1y']!.length, 3)
})

test('range52: 점 개수가 아니라 마지막 날짜에서 365일(월간 12개월)', () => {
  // 최근 3달만 촘촘하고 그 앞은 성긴 계열 — 1년 칩이 3달 칩보다 20% 많지 않아 빠지던 경우.
  // 종전엔 시계열 전체로 넘어가 3년 전 값(1000)이 52주 최고가 됐다.
  const pts: Pt[] = [['2023-01-02', 1000], ['2023-06-01', -500]]
  for (let m = 11; m <= 17; m++) pts.push([`${2025 + Math.floor((m - 1) / 12)}-${String((m - 1) % 12 + 1).padStart(2, '0')}-15`, 50])
  for (let t = Date.UTC(2026, 6, 1); t <= Date.UTC(2026, 9, 1); t += 86_400_000) pts.push([new Date(t).toISOString().slice(0, 10), pts.length])
  assert.equal(slicePeriods(pts)['1y'], undefined)
  const r = range52(pts)!
  assert.ok(r.high < 1000 && r.low > -500, JSON.stringify(r))
  // 월간 24점 → 끝 12개월(2025-10 ~ 2026-09)
  const monthly: Pt[] = []
  for (let i = 0; i < 24; i++) monthly.push([`${2024 + Math.floor((i + 9) / 12)}-${String((i + 9) % 12 + 1).padStart(2, '0')}`, i])
  assert.deepEqual(range52(monthly), { low: 12, high: 23 })
  // 결측이 많은 월간(두 달에 한 점) — 끝 12점은 2년이다. 12개월 안의 6점만 본다
  const gappy = monthly.filter((_, i) => i % 2 === 1)
  assert.equal(gappy.length, 12)
  assert.deepEqual(range52(gappy), { low: 13, high: 23 })
  // 윤년 끼인 일별: 끝 2024-03-01 에서 365일 전(2023-03-02)까지는 빼고 그다음 날부터
  const leap: Pt[] = [['2023-03-01', 99], ['2023-03-02', 98], ['2023-03-03', 5], ['2024-03-01', 7]]
  assert.deepEqual(range52(leap), { low: 5, high: 7 })
  // 윤년 끼인 월간: 2023-03 ~ 2024-03 13점이면 2023-03 은 빠지고 12개월
  const lm: Pt[] = Array.from({ length: 13 }, (_, i): Pt => [`${2023 + Math.floor((i + 2) / 12)}-${String((i + 2) % 12 + 1).padStart(2, '0')}`, i === 0 ? 99 : i])
  assert.equal(lm[12][0], '2024-03')
  assert.deepEqual(range52(lm), { low: 1, high: 12 })
})

test('safeHref: http/https 만 링크, 나머지는 null(글자만)', () => {
  assert.equal(safeHref('https://www.x.co.kr/a?b=1'), 'https://www.x.co.kr/a?b=1')
  assert.equal(safeHref(' HTTP://X.CO.KR/a '), 'http://x.co.kr/a')
  for (const bad of ['javascript:alert(1)', ' JavaScript:alert(1)', 'java	script:alert(1)', 'data:text/html,x', 'vbscript:x', '//x.co.kr/a', '/a', 'ftp://x/a', '', null, undefined, 3])
    assert.equal(safeHref(bad), null, String(bad))
})

test('liveSrcLabel: 90초 안 실시간, 5분 안 「실시간」(묶음 길 나이), 5분부터 N분 지연(원천 지연), 시각이 없거나 깨졌으면 null', () => {
  const now = new Date('2026-10-14T11:00:00+09:00')
  assert.deepEqual(liveSrcLabel('2026-10-14T10:59:31+09:00', now), { text: '실시간', late: false })     // 29초
  assert.deepEqual(liveSrcLabel('2026-10-14T10:58:31+09:00', now), { text: '실시간', late: false })     // 89초
  assert.deepEqual(liveSrcLabel('2026-10-14T10:58:30+09:00', now), { text: '실시간', late: false })     // 90초~5분 = 묶음 길 나이
  assert.deepEqual(liveSrcLabel('2026-10-14T10:55:01+09:00', now), { text: '실시간', late: false })     // 4분 59초
  assert.deepEqual(liveSrcLabel('2026-10-14T10:55:00+09:00', now), { text: '5분 지연', late: true })
  assert.deepEqual(liveSrcLabel('2026-10-14T10:50:00+09:00', now), { text: '10분 지연', late: true })   // 선물
  assert.deepEqual(liveSrcLabel('2026-10-14T11:00:20+09:00', now), { text: '실시간', late: false })     // 시계가 조금 앞서도
  assert.equal(liveSrcLabel(null, now), null)
  assert.equal(liveSrcLabel('garbage', now), null)
})

test('oldestAsOf: 가장 오래된 칸의 시각, 빈 칸 · 값 없음은 건너뛴다', () => {
  assert.equal(oldestAsOf([{ asOf: '2026-12-03T20:30:03+09:00' }, { asOf: '2026-12-02' }, { asOf: null }, {}]), '2026-12-02')
  assert.equal(oldestAsOf([{ asOf: null }]), undefined)
  assert.equal(oldestAsOf(undefined), undefined)
})

test('staleHours: 장 열림(live · stale)인데 원천 시각이 2시간 넘게 그대로면 n시간, 아니면 null', () => {
  const now = new Date('2026-12-04T15:00:00+09:00')
  assert.equal(staleHours({ state: 'live', srcAt: '2026-12-04T10:30:00+09:00' }, now), 4)
  assert.equal(staleHours({ state: 'stale', srcAt: '2026-12-04T12:59:00+09:00' }, now), 2)
  assert.equal(staleHours({ state: 'live', srcAt: '2026-12-04T13:01:00+09:00' }, now), null)   // 2시간 안
  assert.equal(staleHours({ state: 'prev', srcAt: '2026-12-03T10:30:00+09:00' }, now), null)   // 닫힌 장은 「M/D 마감」
  assert.equal(staleHours({ state: 'live', asOf: '2026-12-04' }, now), null)                   // 날짜만 있으면 못 잰다
  assert.equal(staleHours({ state: 'live', asOf: '2026-12-04T09:00:00+09:00' }, now), 6)       // srcAt 이 없으면 시각 있는 asOf
  assert.equal(staleHours({ state: 'stale', asOf: '2026-10' }, now), null)                     // 월간 지표 — 「1998시간 전 값」이 나가던 것
  assert.equal(staleHours(undefined, now), null)
})

test('signText: 요약 글의 ▲▼ 를 화면 부호로', () => {
  assert.equal(signText('코스피 5,223 ▲0.97% 상승, 코스닥 ▼ 0.5%'), '코스피 5,223 +0.97% 상승, 코스닥 -0.5%')
  assert.equal(signText('▲ 오른 종목'), '▲ 오른 종목')
})
