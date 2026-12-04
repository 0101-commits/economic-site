// 위 탭 7 · 아래 탭 5 의 켜짐(기획 판 1 2-5). 주소는 바꾸지 않는다 — 어느 주소가 어느 탭을 켜는지만 여기 한 곳이 정한다.
// 위 탭 = 폰은 앱 바 아래, PC 는 메뉴 줄(components/shell/TopTabBar). 아래 탭 = 폰만(components/shell/BottomNav).
// 순수 함수 — 시험(nav.test.ts)이 표를 그대로 고정한다.
import { isKrStock, isStockId } from './detail.ts'

export type TopKey = 'market' | 'watch' | 'kr' | 'global' | 'ind' | 'news' | 'discover'
export const TOP_TABS: readonly { key: TopKey; label: string; to: string }[] = [
  { key: 'market', label: '마켓', to: '/' },
  { key: 'watch', label: '관심', to: '/watch' },
  { key: 'kr', label: '국내', to: '/market' },
  { key: 'global', label: '해외', to: '/market?a=global' },
  { key: 'ind', label: '지표', to: '/market?a=fxrate' },
  { key: 'news', label: '뉴스', to: '/market?t=news' },
  { key: 'discover', label: '발견', to: '/discover' },
]

// 지표 탭이 켜지는 자산군(시장 화면 a=)
const IND_ASSETS = new Set(['fxrate', 'commod', 'macro', 'realestate'])

/**
 * 지금 주소가 켜는 위 탭. 없으면 null(일정 t=cal · 렌즈 · 알림 · 내 자산 · 설정).
 * 시장(/market): t=news → 뉴스, 다른 t(일정) → 없음, 그다음 a — 없음 · kr · flow → 국내, global → 해외, fxrate · commod · macro · realestate → 지표.
 * 상세(/i/:id): 국내 종목 → 국내, 미국 종목 → 해외, 종목이 아니면(지표) → 지표.
 */
export function topTabOf(path: string, query: string): TopKey | null {
  if (path === '/') return 'market'
  if (path === '/watch') return 'watch'
  if (path === '/discover') return 'discover'
  if (path === '/market') {
    const q = new URLSearchParams(query)
    const t = q.get('t'), a = q.get('a')
    if (t === 'news') return 'news'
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

export type BottomKey = 'market' | 'lens' | 'alerts' | 'my' | 'settings'
export const BOTTOM_TABS: readonly { key: BottomKey; label: string; to: string }[] = [
  { key: 'market', label: '시장', to: '/' },
  { key: 'lens', label: '렌즈', to: '/lens' },
  { key: 'alerts', label: '알림', to: '/alerts' },
  { key: 'my', label: '내 자산', to: '/my' },
  { key: 'settings', label: '설정', to: '/settings' },
]

/** 지금 주소가 켜는 아래 탭. 시장 = 위 탭 7 의 모든 주소 + 일정 + 상세(/i/:id), 설정 = /settings · /members. 모르는 주소는 null. */
export function bottomTabOf(path: string): BottomKey | null {
  if (path === '/lens') return 'lens'
  if (path === '/alerts') return 'alerts'
  if (path === '/my') return 'my'
  if (path === '/settings' || path === '/members') return 'settings'
  if (path === '/' || path === '/watch' || path === '/discover' || path === '/market' || path.startsWith('/i/')) return 'market'
  return null
}

/** 폰 위 탭 바를 그리는가: 아래 탭이 시장인 화면(과 모르는 주소)만. 렌즈 · 알림 · 내 자산 · 설정은 앱 바만(목업 m10). */
export const showTopTabs = (path: string) => { const b = bottomTabOf(path); return b === 'market' || b === null }
