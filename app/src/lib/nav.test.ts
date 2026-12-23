import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bottomTabOf, marketHref, rememberMarketTab, showTopTabs, topTabOf, TOP_TABS, BOTTOM_TABS } from './nav.ts'

test('topTabOf: 시장 탭 켜짐 표', () => {
  assert.equal(topTabOf('/discover', ''), 'kr')
  assert.equal(topTabOf('/lens', '?m=chain'), 'lens')
  // 국내 = /market + (a 없음 · kr · flow) + t 없음
  assert.equal(topTabOf('/market', ''), 'kr')
  assert.equal(topTabOf('/market', '?a=kr&v=halts&m=all'), 'kr')
  assert.equal(topTabOf('/market', '?a=flow'), 'kr')
  assert.equal(topTabOf('/market', '?t=all'), 'kr')
  // 해외 · 지표
  assert.equal(topTabOf('/market', '?a=global'), 'global')
  for (const a of ['fxrate', 'commod', 'macro', 'realestate']) assert.equal(topTabOf('/market', `?a=${a}&v=x`), 'ind', a)
  // 뉴스 = t=news(자산군과 상관없이), 일정 = t=cal
  assert.equal(topTabOf('/market', '?t=news'), 'news')
  assert.equal(topTabOf('/market', '?a=global&t=news&n=x'), 'news')
  assert.equal(topTabOf('/market', '?t=cal'), 'cal')
  assert.equal(topTabOf('/market', '?a=nope'), null)
})

test('topTabOf: 상세는 국내 종목 → 국내, 미국 종목 → 해외, 지표 → 지표', () => {
  assert.equal(topTabOf('/i/005930', '?t=info'), 'kr')
  assert.equal(topTabOf('/i/0126Z0', ''), 'kr')
  assert.equal(topTabOf('/i/AAPL', ''), 'global')
  assert.equal(topTabOf('/i/BRK-B', ''), 'global')
  assert.equal(topTabOf('/i/usdkrw', '?cmp=dxy&p=1y&bell=1'), 'ind')
  assert.equal(topTabOf('/i/kospi', ''), 'ind')
  assert.equal(topTabOf('/i/%E0%A4%A', ''), 'ind')   // 깨진 주소도 던지지 않는다
})

test('topTabOf: 시장 밖 화면은 위 탭이 없다', () => {
  for (const p of ['/', '/watch', '/alerts', '/my', '/settings', '/members', '/welcome', '/nope']) assert.equal(topTabOf(p, ''), null, p)
})

test('bottomTabOf · showTopTabs: 주 메뉴 5 켜짐과 시장 탭 줄', () => {
  for (const p of ['/discover', '/market', '/lens', '/i/005930', '/i/usdkrw']) { assert.equal(bottomTabOf(p), 'market', p); assert.equal(showTopTabs(p), true, p) }
  assert.equal(bottomTabOf('/'), 'home')
  assert.equal(bottomTabOf('/watch'), 'watch')
  assert.equal(bottomTabOf('/alerts'), 'alerts')
  assert.equal(bottomTabOf('/my'), 'my')
  for (const p of ['/settings', '/members', '/nope']) assert.equal(bottomTabOf(p), null, p)
  for (const p of ['/', '/watch', '/alerts', '/my', '/settings', '/members', '/nope']) assert.equal(showTopTabs(p), false, p)
})

test('탭 이름 · 주소: 주 메뉴 5 · 시장 탭 6, 가는 주소는 켜는 주소와 맞는다', () => {
  assert.deepEqual(BOTTOM_TABS.map(t => t.label), ['홈', '관심', '시장', '알림', '내 자산'])
  assert.deepEqual(TOP_TABS.map(t => t.label), ['국내', '해외', '지표', '뉴스', '일정', '렌즈'])
  for (const t of TOP_TABS) {
    const [p, q = ''] = t.to.split('?')
    assert.equal(topTabOf(p, q ? `?${q}` : ''), t.key, t.label)
  }
  for (const t of BOTTOM_TABS) assert.equal(bottomTabOf(t.to), t.key, t.label)
})

test('marketHref: 마지막에 본 시장 탭으로, 상세는 적지 않고 저장소가 없으면 국내', () => {
  const g = globalThis as { localStorage?: unknown }, old = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const m = new Map<string, string>()
  Object.defineProperty(g, 'localStorage', { configurable: true, value: { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v) } } })
  try {
    assert.equal(marketHref('/', ''), '/market')
    rememberMarketTab('/market', '?a=commod')
    assert.equal(marketHref('/', ''), '/market?a=fxrate')
    assert.equal(marketHref('/market', '?a=global'), '/market?a=global')   // 저장보다 지금 탭이 먼저
    assert.equal(marketHref('/i/AAPL', ''), '/market?a=fxrate')
    rememberMarketTab('/i/AAPL', ''); rememberMarketTab('/my', '')
    assert.equal(marketHref('/', ''), '/market?a=fxrate')
    Object.defineProperty(g, 'localStorage', { configurable: true, get() { throw new Error('막힘') } })
    rememberMarketTab('/lens', '')
    assert.equal(marketHref('/', ''), '/market')
  } finally { if (old) Object.defineProperty(globalThis, 'localStorage', old); else delete g.localStorage }
})
