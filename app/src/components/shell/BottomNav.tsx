// 폰 아래 탭 5 = 주 메뉴: 홈 · 관심 · 시장 · 알림 · 내 자산(설정은 앱 바 메뉴 시트). 높이 68, 위 모서리 16, 1px 옅은 테두리 + 위로 그림자.
// 아이콘 24(선 1.7, 켜진 칸 2) + 이름 11. 높이 68 은 위 테두리 1px 를 넣은 값. 켜진 칸 = ink-1 700, 나머지 ink-2 500. 어느 주소가 어느 칸을 켜는지는 lib/nav.ts bottomTabOf.
// dots = 점의 뜻(알림 = 안 읽은 알림) — 점을 찍고 읽기 도구 이름 뒤에 쉼표로 붙인다.
import { Link, useLocation } from 'react-router-dom'
import { Bell, ChartLine, House, Star, Wallet, type LucideIcon } from 'lucide-react'
import { BOTTOM_TABS, bottomTabOf, marketHref, type BottomKey } from '../../lib/nav'

const ICON: Record<BottomKey, LucideIcon> = { home: House, watch: Star, market: ChartLine, alerts: Bell, my: Wallet }

export function BottomNav({ dots = {} }: { dots?: Partial<Record<BottomKey, string>> }) {
  const { pathname, search } = useLocation()
  const cur = bottomTabOf(pathname)
  return (
    <nav aria-label="아래 메뉴"
      className="pc:hidden fixed bottom-0 inset-x-0 z-20 bg-card rounded-t-card border border-b-0 border-ink-1/15 shadow-(--shadow-nav) pb-[env(safe-area-inset-bottom)]">
      <ul className="m-0 p-0 list-none h-[calc(var(--h-bnav)-1px)] grid grid-cols-5">
        {BOTTOM_TABS.map(t => {
          const on = t.key === cur
          const Icon = ICON[t.key]
          const dot = dots[t.key]
          return (
            <li key={t.key} className="min-w-0">
              <Link to={t.key === 'market' ? marketHref(pathname, search) : t.to} aria-current={on ? 'page' : undefined} aria-label={dot ? `${t.label}, ${dot}` : undefined}
                className={`relative h-full flex flex-col items-center justify-center gap-[3px] no-underline ${on ? 'text-ink-1 font-bold' : 'text-ink-2 font-medium'}`}>
                <Icon size={24} strokeWidth={on ? 2 : 1.7} aria-hidden />
                <span className="text-11 leading-none">{t.label}</span>
                {dot && <span aria-hidden className="absolute top-3 left-[calc(50%+9px)] size-1.5 rounded-full bg-warn" />}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
