// 아래 탭 5(주 메뉴)와 시장 안 탭 6 의 켜짐(전체 개편 2단계). 주소는 바꾸지 않는다 — 어느 주소가 어느 탭을 켜는지만 여기 한 곳이 정한다.
// 주 메뉴 = 폰은 아래 탭(components/shell/BottomNav), PC 는 머리 메뉴 줄. 시장 탭 = 시장 안에서만(components/shell/TopTabBar).
// 순수 함수 — 시험(nav.test.ts)이 표를 그대로 고정한다.
import { isKrStock, isStockId } from './detail.ts'

export type TopKey = 'kr' | 'global' | 'ind' | 'news' | 'cal' | 'lens'
export const TOP_TABS: readonly { key: TopKey; label: string; to: string }[] = [
  { key: 'kr', label: '국내', to: '/market' },
  { key: 'global', label: '해외', to: '/market?a=global' },
  { key: 'ind', label: '지표', to: '/market?a=fxrate' },
  { key: 'news', label: '뉴스', to: '/market?t=news' },
  { key: 'cal', label: '일정', to: '/market?t=cal' },
  { key: 'lens', label: '렌즈', to: '/lens' },
]

// 지표 탭이 켜지는 자산군(시장 화면 a=)
const IND_ASSETS = new Set(['fxrate', 'commod', 'macro', 'realestate'])

/**
 * 지금 주소가 켜는 시장 탭. 시장 밖이면 null.
 * 시장(/market): t=news → 뉴스, t=cal → 일정, 그다음 a — 없음 · kr · flow → 국내, global → 해외, fxrate · commod · macro · realestate → 지표.
 * 종목 찾기(/discover)는 국내의 하위 보기. 상세(/i/:id): 국내 종목 → 국내, 미국 종목 → 해외, 종목이 아니면(지표) → 지표.
 */
export function topTabOf(path: string, query: string): TopKey | null {
  if (path === '/discover') return 'kr'
  if (path === '/lens') return 'lens'
  if (path === '/market') {
    const q = new URLSearchParams(query)
    const t = q.get('t'), a = q.get('a')
    if (t === 'news' || t === 'cal') return t
    if (t && t !== 'all') return null   // t=all(한눈에)은 기본값이라 없는 것과 같다
    if (!a || a === 'kr' || a === 'flow') return 'kr'
    if (a === 'global') return 'global'
    return IND_ASSETS.has(a) ? 'ind' : null
  }
  const m = /^\/i\/([^/]+)$/.exec(path)
  if (m) {
    let id = m[1]
    try { id = decodeURIComponent(id) } catch { /* 깨진 주소는 글자 그대로 */ }
    if (!isStockId(id)) return 'ind'
    return isKrStock(id) ? 'kr' : 'global'
  }
  return null
}

/** 국내 하위 보기 3 — PC 왼쪽 메뉴와 폰 하위 탭이 같이 쓴다. */
export const KR_MENU: { key: string; label: string; to: string }[] = [
  { key: 'quote', label: '시세', to: '/market' }, { key: 'flow', label: '수급', to: '/market?a=flow' }, { key: 'find', label: '종목 찾기', to: '/discover' },
]

export type BottomKey = 'home' | 'watch' | 'market' | 'alerts' | 'my'
export const BOTTOM_TABS: readonly { key: BottomKey; label: string; to: string }[] = [
  { key: 'home', label: '홈', to: '/' },
  { key: 'watch', label: '관심', to: '/watch' },
  { key: 'market', label: '시장', to: '/market' },
  { key: 'alerts', label: '알림', to: '/alerts' },
  { key: 'my', label: '내 자산', to: '/my' },
]

/** 지금 주소가 켜는 주 메뉴. 시장 = 시장 탭 6 의 모든 주소 + 종목 찾기 + 상세(/i/:id). 설정 · 멤버 관리와 모르는 주소는 null(메뉴 시트 · 오른쪽 레일로 들어간다). */
export function bottomTabOf(path: string): BottomKey | null {
  if (path === '/') return 'home'
  if (path === '/watch') return 'watch'
  if (path === '/alerts') return 'alerts'
  if (path === '/my') return 'my'
  if (path === '/market' || path === '/discover' || path === '/lens' || path.startsWith('/i/')) return 'market'
  return null
}

/** 시장 탭 줄을 그리는가: 주 메뉴가 시장인 화면만. */
export const showTopTabs = (path: string) => bottomTabOf(path) === 'market'

// 「시장」을 누르면 마지막에 본 시장 탭으로(이 기기). 상세(/i/)에서 켜진 탭은 적지 않는다 — 종목 하나를 봤다고 시장이 바뀌지 않게.
const LAST = 'econMarketTab_v1'
export function rememberMarketTab(path: string, query: string): void {
  const k = path.startsWith('/i/') ? null : topTabOf(path, query)
  if (k) try { localStorage.setItem(LAST, k) } catch { /* 저장소가 막히면 늘 국내로 */ }
}
/** path · query = 지금 주소. 시장 탭 위에 있으면 그 탭(저장은 그린 뒤라 한 박자 늦다), 아니면 이 기기에 적힌 마지막 탭. */
export function marketHref(path: string, query: string): string {
  const here = path.startsWith('/i/') ? null : topTabOf(path, query)
  if (here) return TOP_TABS.find(t => t.key === here)!.to
  let k: string | null = null
  try { k = localStorage.getItem(LAST) } catch { /* 위와 같다 */ }
  return (TOP_TABS.find(t => t.key === k) ?? TOP_TABS[0]).to
}
