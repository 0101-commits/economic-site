// 자가검사: npm test --prefix app — 보유 → Yahoo 심볼 · 일봉 응답 해석(전일 종가 규칙) · 묶음 우선 · 동시 4개 · 실패는 비워 둠 · 10분 저장본
// · /quotes 묶음 응답(C5) 처리 · 30개씩 · 실패 · 404 면 하나씩 받는 길로
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { batchQuotes, chartBasis, chartUrl, holdingQuotes, indexSymbol, isNoSuch, parseBatch, parseChart, parseSeries, quoteItem, rowItem, stockSeries, yahooSymbols } from './quotes.ts'
import type { Holding, Quote } from './calc.ts'
import { asOfLabel, marketCtx, staleHours, STALE_TITLE, type Market } from '../format.ts'

const H = (symbol: string, market: 'KR' | 'US', extra: Partial<Holding> = {}): Holding => ({ id: symbol, symbol, market, qty: 1, avg: 1, ...extra })

test('yahooSymbols: 국내 .KS 다음 .KQ · 미국은 yahoo 칸 또는 티커', () => {
  assert.deepEqual(yahooSymbols(H('005930', 'KR')), ['005930.KS', '005930.KQ'])
  assert.deepEqual(yahooSymbols(H('0035S0', 'KR')), ['0035S0.KS', '0035S0.KQ'])
  assert.deepEqual(yahooSymbols(H('삼성', 'KR')), [])
  assert.deepEqual(yahooSymbols(H('AAPL', 'US')), ['AAPL'])
  assert.deepEqual(yahooSymbols(H('BRKB', 'US', { yahoo: 'BRK-B' })), ['BRK-B'])
  assert.deepEqual(yahooSymbols(H('AAPL', 'US', { yahoo: null })), ['AAPL'])
  assert.deepEqual(yahooSymbols(H('BRK.B', 'US', { yahoo: 'BRK.B' })), ['BRK-B'])   // 새 화면이 yahoo 칸에 티커를 그대로 적는다
  assert.deepEqual(yahooSymbols({ symbol: 'BF.B', market: 'US' }), ['BF-B'])
})

test('chartUrl: Worker 프록시 + range=5d interval=1d', () => {
  const u = new URL(chartUrl('005930.KS'))
  assert.equal(u.origin, 'https://ecom-dashboard-proxy.e-hcg.workers.dev')
  assert.equal(u.searchParams.get('url'), 'https://query1.finance.yahoo.com/v8/finance/chart/005930.KS?range=5d&interval=1d')
})

const chart = (meta: Record<string, unknown>, close: (number | null)[]) => ({ chart: { result: [{ meta, indicators: { quote: [{ close }] } }] } })

test('parseChart: 전일 = 마지막 일봉 바로 앞의 확정 종가', () => {
  // 2026-10-02 실측 모양: 005930.KS — chartPreviousClose(285,500)는 5일 창 앞의 값이라 쓰면 안 된다
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 274000, chartPreviousClose: 285500 }, [270000, 272500, 268500, 276000, 274000])), { price: 274000, prev: 276000 })
  // AAPL — 마지막 일봉 종가가 null. 빈칸을 먼저 빼면 329.40 을 전일로 잡는다(틀림)
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 330.32, chartPreviousClose: 335.92 }, [341.07, 338.4, 329.4, 333.02, null])), { price: 330.32, prev: 333.02 })
  // 앞 일봉이 비었거나 없으면 전일을 모른다 — 더 앞 봉이나 5일 조회의 chartPreviousClose 를 쓰지 않는다
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 10 }, [8, null, 11])), { price: 10, prev: null })
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 10, chartPreviousClose: 9 }, [10])), { price: 10, prev: null })
  // 현재가가 없으면 마지막 일봉 종가
  assert.deepEqual(parseChart(chart({}, [9, 10])), { price: 10, prev: 9 })
})

test('parseChart: 국내는 거래소 표식이 맞는 응답만(접미사가 틀린 물음의 엉뚱한 값 거르기)', () => {
  const bad = chart({ regularMarketPrice: 194000, exchangeName: 'KOE', instrumentType: 'MUTUALFUND' }, [111300, 106100, 109100, 114700, null])
  assert.equal(parseChart(bad, 'KSC'), null)                                   // 247540.KS 실측
  assert.equal(parseChart(chart({ regularMarketPrice: 84400, exchangeName: 'KOE', instrumentType: 'MUTUALFUND' }, [276000, null]), 'KOE'), null)   // 005930.KQ 실측
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 115700, exchangeName: 'KOE', instrumentType: 'EQUITY' }, [114700, 115700]), 'KOE'), { price: 115700, prev: 114700 })
  assert.deepEqual(parseChart(chart({ regularMarketPrice: 111615, exchangeName: 'KSC', instrumentType: 'ETF' }, [111520, 111615]), 'KSC'), { price: 111615, prev: 111520 })
})

test('parseChart: 종목 없음(result null) · 값 없음 → null', () => {
  assert.equal(parseChart({ chart: { result: null } }), null)
  assert.equal(parseChart(chart({ regularMarketPrice: 0 }, [null])), null)
  assert.equal(parseChart(null), null)
})

/** sessionStorage · fetch 모의. 응답은 심볼별 [현재가, 전일]. 동시 요청 수의 최댓값을 잰다. */
function stubs(table: Record<string, [number, number] | 'fail' | 'bogus'>) {
  const store = new Map<string, string>()
  const calls: string[] = []
  let live = 0, peak = 0
  const g = globalThis as Record<string, unknown>
  const saved = { fetch: g.fetch, sessionStorage: g.sessionStorage }
  g.sessionStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v) } }
  g.fetch = async (url: string) => {
    const sym = decodeURIComponent(new URL(new URL(url).searchParams.get('url')!).pathname.split('/').pop()!)
    calls.push(sym)
    live++; peak = Math.max(peak, live)
    await new Promise(r => setTimeout(r, 5))
    live--
    const v = table[sym]
    if (v === 'fail') throw new TypeError('Failed to fetch')
    const exchangeName = sym.endsWith('.KS') ? 'KSC' : sym.endsWith('.KQ') ? 'KOE' : 'NMS'
    const body = v === 'bogus' ? chart({ regularMarketPrice: 194000, exchangeName: 'KOE', instrumentType: 'MUTUALFUND' }, [1, null])
      : v ? chart({ regularMarketPrice: v[0], exchangeName, instrumentType: 'EQUITY' }, [v[1], v[0]]) : { chart: { result: null } }
    return new Response(JSON.stringify(body), { status: 200 })
  }
  return { calls, store, peak: () => peak, restore: () => Object.assign(g, saved) }
}

test('parseSeries: 거래소 현지 날짜 · 빈 종가 빼기 · 1년 주소 · 거래소 검사', () => {
  // 2026-10-09 실측 모양: AAPL 미국 동부(gmtoffset -14400) — 장 시작 13:30Z 는 그날 날짜
  const j = { chart: { result: [{ meta: { regularMarketPrice: 340.42, gmtoffset: -14400, longName: 'Apple Inc.', regularMarketTime: 1791489600 }, timestamp: [1791293400, 1791379800, 1791466200], indicators: { quote: [{ close: [333.63, null, 340.42] }] } }] } }
  assert.deepEqual(parseSeries(j), { pts: [['2026-10-06', 333.63], ['2026-10-08', 340.42]], price: 340.42, prev: null, name: 'Apple Inc.', asOf: '2026-10-08T20:00:00.000Z' })   // 직전 거래일(10-07) 봉이 비어 전일을 모른다
  assert.equal(parseSeries(j, 'KSC'), null)                                        // 거래소 표식이 다르면 버린다
  assert.equal(parseSeries({ chart: { result: [{ meta: { regularMarketPrice: 1 }, timestamp: [1], indicators: { quote: [{ close: [1] }] } }] } }), null)   // 점 1개
  assert.equal(new URL(chartUrl('AAPL', '1y')).searchParams.get('url'), 'https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=1y&interval=1d')
})

test('parseSeries: 같은 날짜 일봉이 둘이면 뒤 것만 · 전일은 그 앞 날짜의 종가', () => {
  // 장중 국내(gmtoffset 32400): 10/8 종가 뒤에 10/9 일봉이 두 번(09:00 · 지금) 온다
  const t = (d: string, hm: string) => Date.parse(`${d}T${hm}:00+09:00`) / 1000
  const j = { chart: { result: [{ meta: { regularMarketPrice: 272000, gmtoffset: 32400, exchangeName: 'KSC', instrumentType: 'EQUITY' },
    timestamp: [t('2026-10-07', '09:00'), t('2026-10-08', '09:00'), t('2026-10-09', '09:00'), t('2026-10-09', '11:20')],
    indicators: { quote: [{ close: [268000, 270000, 271000, 272000] }] } }] } }
  const s = parseSeries(j, 'KSC')!
  assert.deepEqual(s.pts, [['2026-10-07', 268000], ['2026-10-08', 270000], ['2026-10-09', 272000]])
  assert.equal(s.prev, 270000)                                                       // 10/9 앞 일봉(271,000)은 전일이 아니다
  assert.equal(s.vol, undefined)                                                     // 거래량 칸이 없으면 지어내지 않는다
})

test('chartBasis: 정규장 중이면 체결 시각, 아니면 마지막 봉 날짜(거래소 날짜) + prev', () => {
  // AAPL 10/9 마감(한국 10/10 05:00) — 정규장 10/9 13:30Z~20:00Z
  const j = { chart: { result: [{ meta: { regularMarketPrice: 340.42, gmtoffset: -14400, regularMarketTime: Date.parse('2026-10-09T20:00:00Z') / 1000,
    currentTradingPeriod: { regular: { start: Date.parse('2026-10-09T13:30:00Z') / 1000, end: Date.parse('2026-10-09T20:00:00Z') / 1000 } } },
    timestamp: [Date.parse('2026-10-08T13:30:00Z') / 1000, Date.parse('2026-10-09T13:30:00Z') / 1000], indicators: { quote: [{ close: [333.63, 340.42] }] } }] } }
  const c = parseSeries(j)!
  assert.deepEqual(c.session, { start: Date.parse('2026-10-09T13:30:00Z'), end: Date.parse('2026-10-09T20:00:00Z') })
  assert.deepEqual(chartBasis(c, Date.parse('2026-10-12T01:00:00Z')), { asOf: '2026-10-09', state: 'prev' })   // 한국 월요일 오전: 「전일 10/9」(종전 「지연 05:00」 · 「전일 10/10」)
  assert.deepEqual(chartBasis(c, Date.parse('2026-10-09T18:00:00Z')),                                        // 장 중: 체결 시각 + 15분 실시간 기한(지나면 「HH:MM 기준」)
    { asOf: '2026-10-09T20:00:00.000Z', state: 'live', liveUntil: '2026-10-09T20:15:00.000Z' })
  assert.deepEqual(chartBasis({ ...c, asOf: undefined }, Date.parse('2026-10-09T18:00:00Z')), { asOf: undefined })   // 체결 시각 없음 = 배지 없음
  assert.deepEqual(chartBasis({ ...c, session: undefined, sym: 'NVDA', asOf: '2026-10-12T20:00:00Z' }), { asOf: '2026-10-12', state: 'prev' })   // 마지막 일봉이 빈칸: 체결일을 쓴다
  // 목록(quoteItem)과 상세(chartBasis)는 같은 체결에 같은 기준일을 적는다 — 일봉이 비어도
  const shut = { us: { state: 'closed' } } as never, at = '2026-12-22T21:00:00.000Z'
  assert.equal(quoteItem('NVDA', '엔비디아', { price: 134.93, prev: 141.44, pct: -4.6, at } as never, shut).asOf,
    chartBasis({ ...c, session: undefined, sym: 'NVDA', asOf: at }).asOf)
  assert.deepEqual(chartBasis({ ...c, session: undefined }), { asOf: '2026-10-09', state: 'prev' })            // 장 시간을 모르면 장 밖
})

test('parseSeries: 거래량 = 마지막 일봉(끝 날짜)의 것 · 그 봉에 없으면 없음', () => {
  const t = (d: string) => Date.parse(`${d}T09:00:00+09:00`) / 1000
  const mk = (volume: (number | null)[]) => ({ chart: { result: [{ meta: { regularMarketPrice: 272000, gmtoffset: 32400 },
    timestamp: [t('2026-10-08'), t('2026-10-09'), t('2026-10-09')], indicators: { quote: [{ close: [270000, 271000, 272000], volume }] } }] } })
  assert.deepEqual(parseSeries(mk([100, 200, 300]))!.vol, { day: '2026-10-09', value: 300 })   // 같은 날 두 봉이면 뒤 것
  assert.equal(parseSeries(mk([100, 200, null]))!.vol, undefined)                               // 끝 봉에 없으면 앞 날 것을 끌어오지 않는다
})

test('parseBatch: C5 응답 → 코드별 값 · 0 이하 · 숫자 아님은 버림 · 등락률 없으면 전일로', () => {
  const m = parseBatch({ asOf: '2026-10-14T05:22:00Z', items: {
    '466920': { price: 23380, prev: 23035, pct: 1.4977, exchange: 'KSC', at: '2026-10-14T05:22:32Z' },
    AAPL: { price: 110, prev: 100 },
    BAD: { price: 0, prev: 1 },
    NOPE: null,
    '005930': { price: 'x' },
  } })
  assert.deepEqual([...m.keys()], ['466920', 'AAPL'])
  assert.deepEqual(m.get('466920'), { price: 23380, prev: 23035, pct: 1.4977, at: '2026-10-14T05:22:32Z' })
  assert.ok(Math.abs(m.get('AAPL')!.pct! - 10) < 1e-9)
  assert.equal(m.get('AAPL')!.at, undefined)
  assert.equal(parseBatch(null).size, 0)
  assert.equal(parseBatch({ items: [] }).size, 0)
})

/** /quotes · Yahoo 둘 다 받는 모의. quotes = /quotes 응답 표(없으면 그 상태 번호), table = Yahoo 심볼별 [현재가, 전일]. */
function stubBatch(quotes: Record<string, { price: number; prev: number | null; pct?: number; at?: string }> | number | 'throw', table: Record<string, [number, number]> = {}) {
  const batch: string[][] = [], yahoo: string[] = []
  const g = globalThis as Record<string, unknown>
  const saved = g.fetch
  g.fetch = async (url: string) => {
    const u = new URL(url)
    if (u.pathname === '/quotes') {
      const codes = u.searchParams.get('codes')!.split(',')
      batch.push(codes)
      if (quotes === 'throw') throw new TypeError('Failed to fetch')
      if (typeof quotes === 'number') return new Response('{}', { status: quotes })
      return new Response(JSON.stringify({ asOf: 'x', items: Object.fromEntries(codes.filter(c => quotes[c]).map(c => [c, quotes[c]])) }), { status: 200 })
    }
    const sym = decodeURIComponent(new URL(u.searchParams.get('url')!).pathname.split('/').pop()!)
    yahoo.push(sym)
    const v = table[sym]
    const exchangeName = sym.endsWith('.KS') ? 'KSC' : sym.endsWith('.KQ') ? 'KOE' : 'NMS'
    return new Response(JSON.stringify(v ? chart({ regularMarketPrice: v[0], exchangeName, instrumentType: 'EQUITY', regularMarketTime: 1791950400 }, [v[1], v[0]]) : { chart: { result: null } }), { status: 200 })
  }
  return { batch, yahoo, restore: () => { g.fetch = saved } }
}

test('batchQuotes: /quotes 한 번 · 지표 id 는 묻지 않음 · 겹침 하나로 · 못 받은 코드는 없음(하나씩 다시 묻지 않음) · 60초 안엔 다시 묻지 않음', async () => {
  const s = stubBatch({ '466920': { price: 23380, prev: 23035, pct: 1.4977, at: '2026-10-14T05:22:32Z' }, NVDA: { price: 30, prev: 30, pct: 0 } })
  try {
    const t0 = Date.parse('2026-10-14T05:23:00Z')
    const q = await batchQuotes(['466920', 'kospi', 'NVDA', '466920', '999990'], t0)
    assert.deepEqual(s.batch, [['466920', 'NVDA', '999990']])
    assert.deepEqual(s.yahoo, [])
    assert.equal(q.get('466920')!.price, 23380)
    assert.equal(q.get('NVDA')!.pct, 0)
    assert.equal(q.has('999990'), false)
    await batchQuotes(['466920', '999990'], t0 + 30_000)                       // 60초 안: 받은 것 · 못 받은 것 모두 다시 묻지 않는다
    assert.equal(s.batch.length, 1)
    await batchQuotes(['466920'], t0 + 61_000)
    assert.deepEqual(s.batch[1], ['466920'])
  } finally { s.restore() }
})

test('batchQuotes: 30개씩 나눠 묻는다', async () => {
  const codes = Array.from({ length: 31 }, (_, i) => `1${String(i).padStart(5, '0')}`)
  const s = stubBatch(Object.fromEntries(codes.map(c => [c, { price: 100, prev: 99 }])))
  try {
    const q = await batchQuotes(codes, Date.parse('2026-10-14T06:00:00Z'))
    assert.deepEqual(s.batch.map(b => b.length), [30, 1])
    assert.equal(q.size, 31)
  } finally { s.restore() }
})

test('batchQuotes: 실패(연결 · 429 · 5xx)면 하나씩 받지 않는다 — 같은 제한기에 쏟지 않게(PR #170 검토) · 다음엔 다시 /quotes 부터', async () => {
  for (const fail of ['throw', 429, 503] as const) {
    const s = stubBatch(fail, { '200660.KQ': [200, 190], ORCL: [50, 40] })
    try {
      const t0 = Date.parse('2026-10-14T07:00:00Z') + (typeof fail === 'number' ? fail : 0) * 1000
      const code = `2${String(typeof fail === 'number' ? fail : 0).padStart(5, '0')}`
      const q = await batchQuotes([code, 'ORCL'], t0)
      assert.deepEqual(s.yahoo, [])                                                // 프록시로 하나씩 다시 묻지 않는다
      assert.equal(q.size, 0)
      await batchQuotes([{ throw: 'AMZA', 429: 'AMZB', 503: 'AMZC' }[String(fail)] as string], t0)
      assert.equal(s.batch.length, 2)                                              // 404 가 아니므로 다음에도 /quotes 부터
    } finally { s.restore() }
  }
})

test('batchQuotes: 같은 순간 여러 곳이 부르면 받는 중인 코드는 한 번만 묻는다', async () => {
  const s = stubBatch({ '300001': { price: 10, prev: 9 }, '300002': { price: 20, prev: 21 } })
  try {
    const t0 = Date.parse('2026-10-14T08:00:00Z')
    const [a, b] = await Promise.all([batchQuotes(['300001', '300002'], t0), batchQuotes(['300002', '300001'], t0)])
    assert.equal(s.batch.length, 1)
    assert.equal(a.get('300001')!.price, 10)
    assert.equal(b.get('300002')!.price, 20)
  } finally { s.restore() }
})

test('quoteItem: 그 종목의 장이 닫혀 있으면(묶음 market · market.us) 마지막 종가 — 「N시간 전 값」을 붙이지 않는다', () => {
  // 2026-12-12(토) 15:00 KST — 국내 휴장 · 미국 마감. 관심 화면에서 AAPL · NVDA 가 「9시간 전 값」 회색이던 것(2026-12-12 점검)
  const sat: Market = { state: 'holiday', session: '2026-12-11', closeAt: null, us: { state: 'closed', session: '2026-12-11', closeAt: '2026-12-15T06:00:00+09:00' } }
  const now = new Date('2026-12-12T15:00:00+09:00')
  const us = quoteItem('AAPL', '애플', { price: 278.5, prev: 280.1, pct: -0.57, at: '2026-12-11T21:00:00Z' }, sat)   // 금 16:00 ET
  assert.equal(us.state, 'prev')
  assert.equal(us.asOf, '2026-12-11')                                   // 미국 거래일 — 종목 상세 「12/11 마감」과 같은 날
  assert.equal(us.liveUntil, undefined)
  assert.equal(staleHours(us, now), null)
  assert.equal(asOfLabel('prev', us.asOf!, now, null, marketCtx(sat)), '12/11 마감')
  const kr = quoteItem('005930', '삼성전자', { price: 175900, prev: 178000, pct: -1.18, at: '2026-12-11T06:30:00Z' }, sat)   // 금 15:30 KST
  assert.equal(kr.state, 'prev')
  assert.equal(kr.asOf, '2026-12-11')
  assert.equal(staleHours(kr, now), null)
  // 평일 밤 — 국내는 마감, 미국은 정규장: 국내 종목만 종가, 미국 종목은 그대로 실시간
  const eve: Market = { state: 'closed', session: '2026-12-11', us: { state: 'open', session: '2026-12-11' } }
  assert.equal(quoteItem('005930', '삼성전자', { price: 175900, prev: 178000, pct: -1.18, at: '2026-12-11T06:30:00Z' }, eve).state, 'prev')
  const live = quoteItem('NVDA', '엔비디아', { price: 180, prev: 178, pct: 1.12, at: '2026-12-11T15:00:00Z' }, eve)
  assert.equal(live.state, 'live')
  assert.equal(live.liveUntil, '2026-12-11T15:15:00.000Z')
  // 묶음 장 상태를 모르면 종전대로(체결 시각 15분 실시간)
  assert.equal(quoteItem('AAPL', '애플', { price: 1, prev: 1, pct: 0, at: '2026-12-11T21:00:00Z' }).state, 'live')
})

test('멈춘 시세 설명은 장이 열려 있다고 말하지 않는다 — stale 은 휴장 · 마감 뒤에도 뜬다', () => {
  assert.ok(!STALE_TITLE.includes('장이 열려'), STALE_TITLE)
  assert.ok(STALE_TITLE.length > 0)
})

test('quoteItem · rowItem: 띠 칸 모양 — 체결 시각이 있으면 15분 실시간, 묶음 행은 등락률만', () => {
  assert.deepEqual(quoteItem('466920', 'SOL 조선TOP3', { price: 23380, prev: 23035, pct: 1.5, at: '2026-10-14T05:22:00Z' }), {
    id: '466920', label: 'SOL 조선TOP3', decimals: 0, value: 23380, change: 345, changePct: 1.5, asOf: '2026-10-14T05:22:00Z',
    state: 'live', liveUntil: '2026-10-14T05:37:00.000Z',
  })
  assert.deepEqual(quoteItem('AAPL', undefined, undefined), { id: 'AAPL', label: '애플', decimals: 2, value: null, change: null, changePct: null, asOf: null })
  assert.equal(quoteItem('MSFT', 'MSFT', { price: 50, prev: null, pct: null }).change, null)
  assert.deepEqual(rowItem({ code: '005930', name: '삼성전자', short: '삼성', price: 234000, chgPct: 0.86, asOf: '2026-10-14', state: 'prev' }), {
    id: '005930', label: '삼성', decimals: 0, value: 234000, change: null, changePct: 0.86, asOf: '2026-10-14', state: 'prev', liveUntil: undefined,
  })
})

// 404 는 이 탭의 남은 시간 동안 /quotes 를 끈다 — 모듈 상태라 이 파일 맨 끝에 둔다
test('batchQuotes: 404(Worker 배포 전)면 하나씩 받고, 그 뒤로는 /quotes 를 묻지 않는다', async () => {
  const s = stubBatch(404, { AMD: [10, 8], '300660.KS': [70, 70] })
  try {
    const t0 = Date.parse('2026-10-14T08:00:00Z')
    const q = await batchQuotes(['AMD', '300660'], t0)
    assert.equal(s.batch.length, 1)
    assert.deepEqual([...s.yahoo].sort(), ['300660.KS', 'AMD'])
    assert.equal(q.get('AMD')!.price, 10)
    await batchQuotes(['INTC'], t0)
    assert.equal(s.batch.length, 1)
    assert.deepEqual(s.yahoo.slice(2), ['INTC'])
  } finally { s.restore() }
})

// 보유 시세는 /quotes 가 404 로 꺼진 뒤(위 검사)에 돈다 — 하나씩 받는 길(.KS → .KQ · 동시 4개 · 10분 저장본)을 본다
test('holdingQuotes: 묶음 우선 · .KQ 로 넘어가기 · 실패는 비워 둠 · 동시 4개까지 · 10분 저장본', async () => {
  const s = stubs({ '000660.KS': 'bogus', '000660.KQ': [200, 190], 'AAPL': [110, 100], 'MSFT': [50, 40], 'NVDA': [30, 30], 'TSLA': [21, 20], 'META': 'fail' })
  try {
    const items = [H('005930', 'KR'), H('000660', 'KR'), H('AAPL', 'US'), H('MSFT', 'US'), H('NVDA', 'US'), H('TSLA', 'US'), H('META', 'US'), H('AAPL', 'US', { id: 'dup' })]
    const have = new Map<string, Quote>([['005930', { price: 70000, pct: 1.5, name: '삼성전자' }]])
    const t0 = Date.parse('2026-10-02T01:00:00Z')
    const q = await holdingQuotes(items, have, t0)
    assert.deepEqual(q.get('005930'), { price: 70000, pct: 1.5, name: '삼성전자' })   // 묶음 그대로, 요청 없음
    assert.ok(!s.calls.some(c => c.startsWith('005930')))
    assert.ok(Math.abs(q.get('000660')!.pct! - (200 / 190 - 1) * 100) < 1e-9)
    assert.deepEqual(s.calls.filter(c => c.startsWith('000660')), ['000660.KS', '000660.KQ'])
    assert.equal(q.get('AAPL')!.price, 110)
    assert.equal(q.get('NVDA')!.pct, 0)
    assert.equal(q.has('META'), false)                                              // 지어내지 않는다
    assert.equal(s.calls.filter(c => c === 'AAPL').length, 1)                        // 같은 종목 두 줄은 한 번만
    assert.ok(s.peak() <= 4, `동시 요청 ${s.peak()}개`)

    const before = s.calls.length
    const again = await holdingQuotes(items, have, t0 + 9 * 60_000)                  // 10분 안: 저장본(실패한 META 만 다시)
    assert.deepEqual(s.calls.slice(before), ['META'])
    assert.equal(again.get('MSFT')!.price, 50)
    await holdingQuotes(items, have, t0 + 11 * 60_000)                               // 10분 뒤: 다시 받는다
    assert.ok(s.calls.slice(before + 1).includes('MSFT'))
  } finally { s.restore() }
})

test('holdingQuotes: 시세를 기다리는 사이 다른 사람이 들어오면 저장본을 남기지 않는다 — 보유 종목 목록이 그 사람 칸에 적힌다', async () => {
  const s = stubs({ 'MSFT': [50, 40] }), g = globalThis as { localStorage?: unknown }
  let uid = 'uA'
  g.localStorage = { getItem: () => JSON.stringify({ uid, name: 'x', role: 'member', viaBackup: false }) }   // econMe_v1 만 읽는다
  try {
    const p = holdingQuotes([H('MSFT', 'US')], new Map(), Date.parse('2026-10-03T01:00:00Z'))
    uid = 'uB'
    assert.equal((await p).get('MSFT')!.price, 50)
    assert.deepEqual(['uA', 'uB'].map(u => sessionStorage.getItem(`econHoldQuotes_v1:${u}`)), [null, null])
  } finally { s.restore(); delete g.localStorage }
})

test('parseSeries: 캔들 = 시가 · 고가 · 저가 · 종가가 모두 있는 봉만, 같은 날이면 뒤 것 · 고가 · 저가는 시가 · 종가를 감싼다', () => {
  const t = (d: string, hm = '09:00') => Date.parse(`${d}T${hm}:00+09:00`) / 1000
  const j = { chart: { result: [{ meta: { regularMarketPrice: 105, gmtoffset: 32400 },
    timestamp: [t('2026-10-07'), t('2026-10-08'), t('2026-10-09'), t('2026-10-12'), t('2026-10-12', '11:20')],
    indicators: { quote: [{ open: [100, null, 101, 103, 103], high: [102, 104, 103, 104, 106], low: [99, 100, 100, 102, 102],
      close: [101, 103, 104, 103, 105], volume: [10, 20, null, 30, 40] }] } }] } }
  const s = parseSeries(j)!
  assert.equal(s.pts.length, 4)                                                       // 종가 선은 시가가 빈 날(10/8)도 그대로
  assert.deepEqual(s.ohlc, [
    { d: '2026-10-07', o: 100, h: 102, l: 99, c: 101, v: 10 },
    { d: '2026-10-09', o: 101, h: 104, l: 100, c: 104, v: null },                    // 고가 103 < 종가 104 → 104(봉이 몸통을 감싼다)
    { d: '2026-10-12', o: 103, h: 106, l: 102, c: 105, v: 40 },                     // 같은 날 두 봉 = 뒤 것
  ])
  const noOhlc = parseSeries({ chart: { result: [{ meta: { regularMarketPrice: 2 }, timestamp: [t('2026-10-07'), t('2026-10-08')], indicators: { quote: [{ close: [1, 2] }] } }] } })!
  assert.equal(noOhlc.ohlc, undefined)                                                // 시가 칸이 없으면 캔들도 없다(선으로만)
  assert.equal(new URL(chartUrl('005930.KS', '5y')).searchParams.get('url'), 'https://query1.finance.yahoo.com/v8/finance/chart/005930.KS?range=5y&interval=1d')
})

test('indexSymbol: 코스닥 종목 = 코스닥, 그 밖 국내 = 코스피, 미국 = S&P 500', () => {
  assert.equal(indexSymbol(true, '247540.KQ'), '^KQ11')
  assert.equal(indexSymbol(true, '005930.KS'), '^KS11')
  assert.equal(indexSymbol(true), '^KS11')
  assert.equal(indexSymbol(false, 'AAPL'), '^GSPC')
})

test('isNoSuch: 후보 모두 없다고 답할 때만 없는 종목 · 통신 오류는 아니다', async () => {
  const old = globalThis.fetch
  const gone = () => Promise.resolve(new Response(JSON.stringify({ chart: { result: null, error: { code: 'Not Found' } } })))
  try {
    globalThis.fetch = gone as typeof fetch
    assert.equal(await stockSeries('999999', true), null)
    assert.equal(isNoSuch('999999'), true)
    let n = 0
    globalThis.fetch = (() => (n++ ? gone() : Promise.reject(new Error('timeout')))) as typeof fetch
    assert.equal(await stockSeries('999999', true), null)
    assert.equal(isNoSuch('999999'), false)
  } finally { globalThis.fetch = old }
})
