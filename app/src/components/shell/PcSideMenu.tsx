// PC 왼쪽 메뉴(네이버 판 p03): 화면 안 하위 보기를 세로 링크로. 고른 칸 = 옅은 강조 바탕 + 초록 글 700, 모서리 6.
// 링크 주소는 명세 2-5 표 그대로 — 보기 값을 새로 만들지 않는다. 폭은 부모 격자가 정한다(1366 = 172).
import { Link } from 'react-router-dom'

export type SideItem = { key: string; label: string; to: string }

export default function PcSideMenu({ label, items, value }: { label: string; items: readonly SideItem[]; value: string }) {
  return (
    <nav aria-label={label} className="sticky top-[calc(var(--sticky-top)+16px)] self-start min-w-0">
      <ul className="m-0 p-0 list-none flex flex-col gap-3">
        {items.map(it => {
          const on = it.key === value
          return (
            <li key={it.key}>
              <Link to={it.to} aria-current={on ? 'page' : undefined}
                className={`flex items-center h-[34px] px-2 rounded-tab no-underline text-15 truncate ${on ? 'bg-accent-soft text-accent font-bold' : 'text-ink-1 font-medium hover:bg-fill'}`}>
                {it.label}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
