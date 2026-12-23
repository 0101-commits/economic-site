// 시장 안 탭 6: 국내 · 해외 · 지표 · 뉴스 · 일정 · 렌즈. 어느 주소가 어느 탭을 켜는지는 lib/nav.ts 한 곳.
// 폰 = 앱 바 아래 40(18/700, 사이 18, 넘치면 가로로 밀어 봄 — 켜진 탭을 보이는 자리로 민다).
// PC = 메뉴 줄에서 주 메뉴 오른쪽(15/500, 사이 18). 링크라 새 탭 · 주소 복사가 된다. 켜진 탭 = aria-current="page".
import { useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { TOP_TABS, rememberMarketTab, topTabOf } from '../../lib/nav'

export function TopTabBar({ pc }: { pc?: boolean }) {
  const { pathname, search } = useLocation()
  const cur = topTabOf(pathname, search)
  const ref = useRef<HTMLElement>(null)
  useEffect(() => rememberMarketTab(pathname, search), [pathname, search])
  // 켜진 탭이 가려져 있으면 줄의 가로 위치만 옮긴다(scrollIntoView 는 페이지까지 세로로 움직일 수 있다)
  useEffect(() => {
    const el = ref.current, a = el?.querySelector<HTMLElement>('[aria-current=page]')
    if (pc || !el || !a) return
    if (a.offsetLeft < el.scrollLeft || a.offsetLeft + a.offsetWidth > el.scrollLeft + el.clientWidth) el.scrollTo({ left: a.offsetLeft - 20 })
  }, [cur, pc])
  return (
    <nav ref={ref} aria-label={'시장 메뉴'}
      className={pc ? 'h-full flex gap-[18px] pl-6 border-l border-line' : 'h-(--h-toptab) flex gap-[18px] px-(--pad-x) border-b border-line scroll-x'}>
      {TOP_TABS.map(t => {
        const on = t.key === cur
        return (
          <Link key={t.key} to={t.to} aria-current={on ? 'page' : undefined}
            className={`relative shrink-0 inline-flex items-center no-underline whitespace-nowrap tracking-[-0.5px] ${pc ? 'text-15' : 'text-18'} ${pc
              ? (on ? 'font-semibold text-ink-1' : 'font-medium text-ink-2 hover:text-ink-1')
              : (on ? 'font-bold text-ink-1' : 'font-bold text-off')}`}>
            {t.label}
            {on && <span aria-hidden className="absolute inset-x-0 bottom-0 h-0.5 bg-ink-1" />}
          </Link>
        )
      })}
    </nav>
  )
}
