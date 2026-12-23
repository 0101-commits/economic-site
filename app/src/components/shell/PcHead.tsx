// PC 머리(기획 판 1 2-4 · 목업 p01): 위 65 = 로고(28) + 검색 칸 260×40(`/` 단축키 안내) + 오른쪽 화면 모드 · 계정,
// 아래 메뉴 줄 52 = 주 메뉴 5 + 시장이면 시장 탭 6(TopTabBar pc) + 오른쪽 장 상태(MarketLine 글만). 화면 위에 붙어 있다(sticky).
import { Link, useLocation } from 'react-router-dom'
import { Moon, Search, Sun, SunMoon, type LucideIcon } from 'lucide-react'
import { BrandLockup } from '../Brand'
import { MarketLine } from '../ui'
import { AccountMenu } from '../personal/AccountMenu'
import { TopTabBar } from './TopTabBar'
import { BOTTOM_TABS, bottomTabOf, marketHref, showTopTabs } from '../../lib/nav'
import { openSearch } from '../../lib/search'
import { applyTheme, useTheme, type Theme } from '../../lib/theme'
import type { MarketState } from '../../lib/bundle'

// 화면 모드는 PIN 없이 바꾼다(설정은 PIN 뒤라서) — 누를 때마다 기기 설정 → 밝게 → 어둡게.
const THEME_STEP: Record<Theme, { next: Theme; name: string; icon: LucideIcon }> = {
  system: { next: 'light', name: '기기 설정', icon: SunMoon },
  light: { next: 'dark', name: '밝게', icon: Sun },
  dark: { next: 'system', name: '어둡게', icon: Moon },
}
function ThemeButton() {
  const t = useTheme()
  const { next, name, icon: Icon } = THEME_STEP[t]
  const label = `화면 모드 ${name}, 누르면 ${THEME_STEP[next].name}`
  return (
    <button type="button" onClick={() => applyTheme(next)} aria-label={label} title={label}
      className="size-9 inline-flex items-center justify-center rounded-btn border-0 bg-transparent text-ink-2 hover:text-ink-1 cursor-pointer">
      <Icon size={20} aria-hidden />
    </button>
  )
}

/** 주 메뉴 5(폰 아래 탭과 같은 표). */
function MainMenu() {
  const { pathname, search } = useLocation()
  const cur = bottomTabOf(pathname)
  return (
    <nav aria-label="주 메뉴" className="h-full shrink-0 flex gap-[26px]">
      {BOTTOM_TABS.map(t => (
        <Link key={t.key} to={t.key === 'market' ? marketHref(pathname, search) : t.to} aria-current={t.key === cur ? 'page' : undefined}
          className={`relative shrink-0 inline-flex items-center no-underline whitespace-nowrap text-18 tracking-[-0.5px] ${t.key === cur ? 'font-semibold text-ink-1' : 'font-medium text-ink-2 hover:text-ink-1'}`}>
          {t.label}
          {t.key === cur && <span aria-hidden className="absolute inset-x-0 bottom-0 h-0.5 bg-ink-1" />}
        </Link>
      ))}
    </nav>
  )
}

export function PcHead({ market }: { market?: MarketState | null }) {
  const { pathname } = useLocation()
  return (
    <header className="max-pc:hidden sticky top-0 z-20 bg-card">
      <div className="h-(--h-pc-head) flex items-center gap-[22px] px-6 border-b border-ink-1/4">
        <Link to="/" aria-label="ECOM 홈" className="shrink-0 inline-flex items-center text-brand-logo no-underline"><BrandLockup className="h-7 w-auto" /></Link>
        <button type="button" onClick={openSearch} aria-keyshortcuts="/"
          className="w-[260px] h-10 px-3.5 inline-flex items-center gap-1.5 rounded-chip border-0 bg-fill text-15 font-medium text-ink-3 text-left cursor-pointer">
          <Search size={18} aria-hidden className="shrink-0" />종목, 지표, 화면 이름 입력<span className="ml-auto text-12 font-normal">(단축키 /)</span>
        </button>
        <div className="ml-auto flex items-center gap-1">
          <ThemeButton />
          <AccountMenu />
        </div>
      </div>
      <div className="h-(--h-pc-gnb) flex items-stretch gap-6 px-6 border-b border-ink-1/20">
        <MainMenu />
        {showTopTabs(pathname) && <TopTabBar pc />}
        <div className="ml-auto self-center min-w-0 flex items-center gap-4 overflow-hidden"><MarketLine market={market} plain /></div>
      </div>
    </header>
  )
}
