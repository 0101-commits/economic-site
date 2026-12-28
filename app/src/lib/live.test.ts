// 근실시간 값 얹기(lib/live.ts) — 응답 읽기 · 얹는 규칙(원천 시각이 더 새로울 때만) · 배지 글 · 보유 시세 · 묻는 코드 · 실패 계획.
// 시각 쌍은 실제 묶음 · Worker 모양 그대로다(미국 지수 묶음 asOf = 날짜만, 국내 지수 묶음 asOf = 수집 시각, 네이버 장 마감 값 = 마감 시각).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isLiveKey, liveBadge, liveCodesOf, liveWins, overlayItem, overlayMap, overlayQuotes, parseLive, pollPlan, type LiveItem, overlayBundle } from './live.ts'
import type { StripItem } from './bundle.ts'
import type { Quote } from './personal/calc.ts'

const at = (s: string) => Date.parse(s)
const lv = (o: Partial<LiveItem>): LiveItem => ({ p: 100, c: 1, cp: 1, t: '2026-12-03T01:06:30.000Z', src: 'naver', ...o })
const strip = (o: Partial<StripItem>): StripItem => ({ id: 'kospi', label: '코스피', decimals: 2, value: 2500, change: 10, changePct: 0.4, asOf: '2026-12-03T10:05:00+09:00', state: 'live', ...o })

test('parseLive: 값 · 시각을 못 읽는 칸은 버리고, closed · delayMin 은 있을 때만 싣는다', () => {
  const m = parseLive({ at: 'x', stale: false, items: {
    kospi: { p: 2512.3, c: 12.3, cp: 0.49, t: '2026-12-03T01:06:30.000Z', src: 'naver' },
    wti: { p: 68.1, c: -0.4, cp: -0.58, t: '2026-12-03T00:56:00.000Z', src: 'yahoo', delayMin: 10 },
    sp500: { p: 6850.12, c: 20, cp: 0.29, t: '2026-12-02T21:00:00.000Z', src: 'naver', closed: true },
    us10y: { p: 4.12, c: -0.03, cp: null, t: '2026-12-03T01:00:00.000Z', src: 'yahoo' },
    zero: { p: 0, c: 0, cp: 0, t: '2026-12-03T01:00:00.000Z', src: 'naver' },
    badT: { p: 10, c: 0, cp: 0, t: 'nope', src: 'naver' },
    noT: { p: 10, c: 0, cp: 0, src: 'naver' },
    nil: null,
  } })
  assert.deepEqual([...m.keys()], ['kospi', 'wti', 'sp500', 'us10y'])
  assert.equal(m.get('wti')!.delayMin, 10)
  assert.equal(m.get('sp500')!.closed, true)
  assert.equal('closed' in m.get('kospi')!, false)
  assert.equal(m.get('us10y')!.cp, null)
  assert.equal(parseLive(null).size, 0)
  assert.equal(parseLive({ items: 'x' }).size, 0)
})

test('liveWins: 원천 시각이 묶음 시각보다 새로울 때만 — 실제 시각 쌍', () => {
  // 국내 장중: 묶음 10:05 수집 vs 네이버 10:06:30 → 얹는다
  assert.equal(liveWins(lv({}), '2026-12-03T10:05:00+09:00', 2500), true)
  // 국내 장 마감 뒤: 묶음 20:00:03 수집 vs 네이버 15:30(마감 시각에 묶음) → 묶음 그대로
  assert.equal(liveWins(lv({ t: '2026-12-03T06:30:00.000Z', closed: true, p: 2512.3 }), '2026-12-03T20:00:03+09:00', 2512.3), false)
  // 미국 지수: 묶음 asOf 날짜만(12/2 = 한국 0시) vs 네이버 장 마감 06:00 KST — 같은 값이면 묶음 표기(「12/2 종가」)를 둔다
  const usClose = lv({ p: 6850.12, t: '2026-12-02T21:00:00.000Z', closed: true })
  assert.equal(liveWins(usClose, '2026-12-02', 6850.12), false)
  // 같은 마감인데 묶음 값이 낡았으면(다른 값) 얹는다
  assert.equal(liveWins(usClose, '2026-12-02', 6801.5), true)
  // 같은 시각은 얹지 않는다(이미 얹은 칸에 다시 얹어도 그대로)
  assert.equal(liveWins(lv({}), '2026-12-03T01:06:30.000Z', 2500), false)
  // 묶음 시각이 없으면 얹는다 · 원천 시각을 못 읽으면 얹지 않는다
  assert.equal(liveWins(lv({}), null, 2500), true)
  assert.equal(liveWins(lv({ t: 'x' }), null, 2500), false)
})

test('liveBadge: 90초 안 「실시간 HH:MM:SS」(한국 시각) · 5분 안도 「실시간 HH:MM:SS」 · 그 밖 「N분 지연」 · 장 닫힌 값은 배지 없음', () => {
  const t = '2026-12-03T01:06:30.000Z'   // 한국 10:06:30
  assert.equal(liveBadge(lv({ t }), at('2026-12-03T01:06:50.000Z')), '실시간 10:06:30')
  assert.equal(liveBadge(lv({ t }), at('2026-12-03T01:07:59.000Z')), '실시간 10:06:30')
  assert.equal(liveBadge(lv({ t }), at('2026-12-03T01:08:00.000Z')), '실시간 10:06:30')
  assert.equal(liveBadge(lv({ t }), at('2026-12-03T01:11:30.000Z')), '5분 지연')
  assert.equal(liveBadge(lv({ t: '2026-12-03T00:56:00.000Z', delayMin: 10 }), at('2026-12-03T01:06:10.000Z')), '10분 지연')
  assert.equal(liveBadge(lv({ t: '2026-12-02T15:00:00.000Z' }), at('2026-12-02T15:00:01.000Z')), '실시간 00:00:00')
  assert.equal(liveBadge(lv({ t, closed: true }), at('2026-12-03T01:06:50.000Z')), null)
})

test('overlayItem: 값 · 등락 · 시각 · 상태 · 배지를 바꾸고, 안 얹으면 같은 객체', () => {
  const now = at('2026-12-03T01:06:50.000Z')
  const it = strip({})
  const o = overlayItem(it, lv({ p: 2512.3, c: 12.3, cp: 0.49 }), now)
  assert.notEqual(o, it)
  assert.equal(o.value, 2512.3)
  assert.equal(o.change, 12.3)
  assert.equal(o.changePct, 0.49)
  assert.equal(o.asOf, '2026-12-03T01:06:30.000Z')
  assert.equal(o.state, 'live')
  assert.equal(o.liveUntil, '2026-12-03T01:21:30.000Z')
  assert.equal(o.liveBadge, '실시간 10:06:30')
  assert.equal(o.label, '코스피')
  // 다시 얹어도 그대로(같은 시각)
  assert.equal(overlayItem(o, lv({ p: 2512.3, c: 12.3, cp: 0.49 }), now), o)
  // 장 닫힌 값이 묶음 값과 달라 얹을 때: 상태 prev · 배지 없음(묶음 배지 규칙대로)
  const c = overlayItem(strip({ asOf: '2026-12-03T14:50:00+09:00', value: 2500 }), lv({ p: 2512.3, t: '2026-12-03T06:30:00.000Z', closed: true }), now)
  assert.equal(c.state, 'prev')
  assert.equal(c.liveUntil, null)
  assert.equal(c.liveBadge, undefined)
  // 얹지 않는 칸: 값 없음 · 읽는 값 · 단위를 바꾼 칸 · 상승/하락 수 · 묶음이 더 새 값
  assert.equal(overlayItem(it, undefined, now), it)
  const rd = strip({ read: { main: { b: 'yoy', word: '', short: '', value: 2, unit: '%', dec: 1, sign: true, src: 'official' } } as unknown as StripItem['read'] })
  assert.equal(overlayItem(rd, lv({}), now), rd)
  const sc = strip({ scale: 1e-3 })
  assert.equal(overlayItem(sc, lv({}), now), sc)
  const br = strip({ id: 'breadth_kospi', up: 500, down: 300 })
  assert.equal(overlayItem(br, lv({}), now), br)
  const newer = strip({ asOf: '2026-12-03T10:07:00+09:00' })
  assert.equal(overlayItem(newer, lv({}), now), newer)
})

test('overlayMap: 바뀐 칸만 새 지도, 하나도 없으면 같은 지도', () => {
  const now = at('2026-12-03T01:06:50.000Z')
  const m = new Map<string, StripItem>([['kospi', strip({})], ['005930', strip({ id: '005930', label: '삼성전자', decimals: 0, value: 70000, asOf: '2026-12-03T10:00:00+09:00' })], ['cpi_us', strip({ id: 'cpi_us' })]])
  assert.equal(overlayMap(m, new Map(), now), m)
  assert.equal(overlayMap(m, new Map([['nasdaq', lv({})]]), now), m)
  const o = overlayMap(m, new Map([['005930', lv({ p: 70400, c: 400, cp: 0.57 })]]), now)
  assert.notEqual(o, m)
  assert.equal(o.get('005930')!.value, 70400)
  assert.equal(o.get('kospi'), m.get('kospi'))
  assert.equal(m.get('005930')!.value, 70000)   // 원래 지도는 그대로
})

test('overlayQuotes: 국내 보유만 · 묶음 시세는 묶음 시각보다 새로울 때만 · 외부 일봉은 근실시간 값이 있으면 그것', () => {
  const qs = new Map<string, Quote>([['005930', { price: 70000, pct: 0.1, name: '삼성전자' }], ['000660', { price: 120000, pct: 1 }], ['AAPL', { price: 230, pct: 0.5 }], ['035720', { price: 40000, pct: 0 }]])
  const holds = [{ symbol: '005930', market: 'KR' }, { symbol: '000660', market: 'KR' }, { symbol: 'AAPL', market: 'US' }, { symbol: '035720', market: 'KR' }, { symbol: '005930', market: 'KR' }]
  const live = new Map<string, LiveItem>([
    ['005930', lv({ p: 70400, cp: 0.57, t: '2026-12-03T01:06:30.000Z' })],
    ['000660', lv({ p: 121000, cp: 1.8, t: '2026-12-03T01:06:40.000Z' })],
    ['035720', lv({ p: 40000, cp: 0, t: '2026-12-03T06:30:00.000Z', closed: true })],
    ['AAPL', lv({ p: 999 })],
  ])
  const bundled = new Set(['005930', '035720'])
  const r = overlayQuotes(qs, holds, live, bundled, '2026-12-03T10:00:00+09:00')
  assert.equal(r.quotes.get('005930')!.price, 70400)
  assert.equal(r.quotes.get('005930')!.pct, 0.57)
  assert.equal(r.quotes.get('005930')!.name, '삼성전자')
  assert.equal(r.quotes.get('000660')!.price, 121000)   // 묶음 밖(외부 일봉) — 시각이 없어 근실시간 값
  assert.equal(r.quotes.get('AAPL')!.price, 230)        // 미국 종목은 얹지 않는다
  assert.equal(r.quotes.get('035720')!.price, 40000)    // 장 닫힌 같은 값 — 묶음 그대로
  assert.equal(r.n, 2)
  assert.deepEqual([...r.live].sort(), ['000660', '005930'])
  assert.equal(r.newest!.t, '2026-12-03T01:06:40.000Z')
  assert.equal(qs.get('005930')!.price, 70000)          // 원래 지도는 그대로
  // 묶음이 더 새 값(장 마감 뒤 20:00 수집)이면 묶음 시세 그대로
  const late = overlayQuotes(qs, holds, live, bundled, '2026-12-03T20:00:03+09:00')
  assert.equal(late.quotes.get('005930')!.price, 70000)
  // 근실시간 값이 없으면 같은 지도
  const none = overlayQuotes(qs, holds, new Map(), bundled, null)
  assert.equal(none.quotes, qs)
  assert.equal(none.n, 0)
  assert.equal(none.newest, null)
})

test('liveCodesOf · isLiveKey: 국내 종목 꼴만, 중복 없이 정렬, 60개까지 · 띠 칸 이름', () => {
  assert.deepEqual(liveCodesOf(['005930', 'AAPL', 'kospi', '005930', '0001A0', '12345', '000660']), ['0001A0', '000660', '005930'])
  const many = Array.from({ length: 70 }, (_, i) => String(100000 + i))
  assert.equal(liveCodesOf(many).length, 60)
  assert.equal(liveCodesOf(many)[0], '100000')
  for (const k of ['kospi', 'kosdaq', 'sp500', 'nasdaq', 'sox', 'usdkrw', 'wti', 'gold', 'vix', 'btc', 'us10y', 'dxy_idx', 'nikkei', 'hsi', 'shanghai', 'brent', '005930']) assert.equal(isLiveKey(k), true, k)
  for (const k of ['cpi_us', 'dxy', 'AAPL', 'breadth_kospi', '']) assert.equal(isLiveKey(k), false, k)
})

test('overlayBundle: 띠와 시세 표에만 얹고 공식 금리 표는 그대로, 바뀐 것이 없으면 같은 묶음', () => {
  const cell = (id: string, value: number) => ({ id, label: id, value, change: 0, changePct: 0, decimals: 2, asOf: '2026-12-28T10:00:00+09:00', state: 'live' }) as never
  const b = { strip: [cell('gold', 1)], views: { items: [cell('platinum', 2), cell('wheat', 3)], rates: [cell('us10y', 5)], freight: { items: [] } } }
  const lv = (p: number) => ({ p, c: 1, cp: 1, t: '2026-12-28T10:05:00+09:00', src: 'cnbc' })
  const at = Date.parse('2026-12-28T10:06:00+09:00')
  const o = overlayBundle(b, new Map([['platinum', lv(20)], ['us10y', lv(50)]]), at) as unknown as typeof b
  const vals = (xs: unknown[]) => xs.map(x => (x as { value: number }).value)
  assert.deepEqual([vals(o.views.items), vals(o.views.rates), o.strip === b.strip], [[20, 3], [5], true])
  assert.equal(overlayBundle(b, new Map([['btc', lv(9)]]), at), b)
  assert.equal(overlayBundle(b, new Map(), at), b)
})

test('pollPlan: 2번 실패까지는 10초마다 얹기 켬, 3번 내리 실패하면 끄고 60초마다', () => {
  assert.deepEqual(pollPlan(0), { on: true, every: 10_000 })
  assert.deepEqual(pollPlan(2), { on: true, every: 10_000 })
  assert.deepEqual(pollPlan(3), { on: false, every: 60_000 })
  assert.deepEqual(pollPlan(9), { on: false, every: 60_000 })
})

test('overlayItem: 기준가를 못 정한 실시간 값은 묶음의 등락을 지우지 않는다', () => {
  const it = { id: 'nikkei', label: '닛케이', value: 60000, change: -300, changePct: -0.5, asOf: '2026-12-23T09:30:00+09:00', state: 'live', decimals: 2 } as unknown as Parameters<typeof overlayItem>[0]
  const lv = { p: 60700, c: null, cp: null, t: '2026-12-23T01:20:00.000Z', src: 'yahoo' }
  assert.equal(overlayItem(it, lv, Date.parse('2026-12-23T01:36:00Z')), it)
  assert.equal(overlayItem(it, { ...lv, c: -291.9, cp: -0.48 }, Date.parse('2026-12-23T01:36:00Z')).liveBadge, '16분 지연')
})
