// PC 상세 짜임(목업 p02 — 종목 상세 · 지표 상세 공용). 폭 980 이상에서만 부른다(폰은 각 화면의 폰 짜임).
// 화면 바탕 = seg: main 의 여백(px-6 · pt-4 · pb-8)을 같은 값의 음수 여백으로 덮고, main 이 max-w 로 좁아 양옆에 남는 band 는
//   장식 층(그림자 펼침 + 위아래 자름)이 칠한다 — 그림자는 문서 폭을 늘리지 않아 가로 넘침이 없다.
// 왼쪽 고정 칸(흰 바탕) = 1100 이상 340, 그 아래 300. 머리 밑에 붙고(sticky) 길면 칸 안에서 내려간다(아래 지수 띠 34 를 뺀 높이).
// 오른쪽 = 폴더 탭 줄(52, 고른 탭 흰 바탕 · 위 모서리 8) + 흰 카드(r16, 탭이 있으면 왼쪽 위만 각짐). flush = 카드 안 여백 없음(안에 Panel 을 둘 때).
import { useRef, type KeyboardEvent, type ReactNode } from 'react'

export type PcTabs<T extends string> = { options: readonly { key: T; label: string }[]; value: T; onChange: (key: T) => void; label: string }

export default function PcSplit<T extends string>({ left, tabs, flush, after, children }: {
  left: ReactNode; tabs?: PcTabs<T>; flush?: boolean
  /** 카드 아래 따로 서는 카드(함께 볼 것 등) */
  after?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="relative isolate -mx-6 -mt-4 -mb-8 min-h-[calc(100dvh-var(--sticky-top)-var(--h-ticker))] grid grid-cols-[300px_minmax(0,1fr)] min-[1100px]:grid-cols-[340px_minmax(0,1fr)]">
      <div aria-hidden className="absolute inset-0 -z-10 bg-seg shadow-[0_0_0_100vmax_var(--c-seg)] [clip-path:inset(0_-100vmax)]" />
      <aside className="min-w-0 bg-card">
        <div className="sticky top-(--sticky-top) max-h-[calc(100dvh-var(--sticky-top)-var(--h-ticker))] overflow-y-auto px-6 pt-3.5 pb-6">{left}</div>
      </aside>
      <div className="min-w-0 pl-2 pr-6 pt-2 pb-8 flex flex-col gap-4">
        <div className="flex flex-col">
          {tabs && <FolderTabs {...tabs} />}
          <div className={`ecom-card min-w-0 bg-card rounded-card ${tabs ? 'rounded-tl-none' : ''} ${flush ? '' : 'px-[18px] py-3.5'} flex flex-col`}>{children}</div>
        </div>
        {after}
      </div>
    </div>
  )
}

/** 폴더 탭(화면 내용을 통째로 바꾸는 탭 — tablist · tab · aria-selected). 좌우 화살표로 옮긴다. */
function FolderTabs<T extends string>({ options, value, onChange, label }: PcTabs<T>) {
  const ref = useRef<HTMLDivElement>(null)
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = (Math.max(0, options.findIndex(o => o.key === value)) + step + options.length) % options.length
    onChange(options[next].key)
    ref.current?.querySelectorAll<HTMLButtonElement>('[role=tab]')[next]?.focus()
  }
  return (
    <div ref={ref} role="tablist" aria-label={label} onKeyDown={onKey} className="flex gap-0.5 scroll-x">
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1} onClick={() => onChange(o.key)}
            className={`shrink-0 h-[52px] px-[18px] border-0 rounded-t-lg cursor-pointer text-16 whitespace-nowrap ${on ? 'bg-card font-bold text-ink-1' : 'bg-transparent font-medium text-ink-2 hover:text-ink-1'}`}>
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
