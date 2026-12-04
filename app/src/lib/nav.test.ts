import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bottomTabOf, showTopTabs, topTabOf, TOP_TABS, BOTTOM_TABS } from './nav.ts'

test('topTabOf: 기획 판 1 2-5 위 탭 켜짐 표', () => {
  assert.equal(topTabOf('/', ''), 'market')
  assert.equal(topTabOf('/watch', '?g=recent'), 'watch')
  assert.equal(topTabOf('/discover', ''), 'discover')
  // 국내 = /market + (a 없음 · kr · flow) + t 없음
  assert.equal(topTabOf('/market', ''), 'kr')
  assert.equal(topTabOf('/market', '?a=kr&v=halts&m=all'), 'kr')
  assert.equal(topTabOf('/market', '?a=flow'), 'kr')
  assert.equal(topTabOf('/market', '?t=all'), 'kr')
  // 해외 · 지표
  assert.equal(topTabOf('/market', '?a=global'), 'global')
  for (const a of ['fxrate', 'commod', 'macro', 'realestate']) assert.equal(topTabOf('/market', `?a=${a}&v=x`), 'ind', a)
  // 뉴스 = t=news(자산군과 상관없이), 일정은 위 탭 없음
  assert.equal(topTabOf('/market', '?t=news'), 'news')
  assert.equal(topTabOf('/market', '?a=global&t=news&n=x'), 'news')
  assert.equal(topTabOf('/market', '?t=cal'), null)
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
  for (const p of ['/lens', '/alerts', '/my', '/settings', '/members', '/welcome', '/nope']) assert.equal(topTabOf(p, ''), null, p)
})

test('bottomTabOf · showTopTabs: 아래 탭 5 켜짐과 폰 위 탭 바', () => {
  for (const p of ['/', '/watch', '/discover', '/market', '/i/005930', '/i/usdkrw']) assert.equal(bottomTabOf(p), 'market', p)
  assert.equal(bottomTabOf('/lens'), 'lens')
  assert.equal(bottomTabOf('/alerts'), 'alerts')
  assert.equal(bottomTabOf('/my'), 'my')
  assert.equal(bottomTabOf('/settings'), 'settings')
  assert.equal(bottomTabOf('/members'), 'settings')
  assert.equal(bottomTabOf('/nope'), null)
  assert.equal(showTopTabs('/market'), true)
  assert.equal(showTopTabs('/nope'), true)
  for (const p of ['/lens', '/alerts', '/my', '/settings', '/members']) assert.equal(showTopTabs(p), false, p)
})

test('탭 이름 · 주소: 위 7 · 아래 5, 가는 주소는 켜는 주소와 맞는다', () => {
  assert.deepEqual(TOP_TABS.map(t => t.label), ['마켓', '관심', '국내', '해외', '지표', '뉴스', '발견'])
  assert.deepEqual(BOTTOM_TABS.map(t => t.label), ['시장', '렌즈', '알림', '내 자산', '설정'])
  for (const t of TOP_TABS) {
    const [p, q = ''] = t.to.split('?')
    assert.equal(topTabOf(p, q ? `?${q}` : ''), t.key, t.label)
  }
  for (const t of BOTTOM_TABS) assert.equal(bottomTabOf(t.to), t.key, t.label)
})
