// 기사 목록(판 2 과제 5, 네이버 짜임) — 제목 16/700 두 줄 · 출처와 시각 13 ink-3, 줄 사이 1px 선. 그 아래 제목에 든 종목 · 지표 칩(누르면 상세, 오늘 등락률).
// 칩은 수집기(scripts/news_tags.py)가 단 tags 그대로다. 값은 useItems 한 번(지표 = 묶음, 종목 = 묶음 행 → 없으면 시세 묶음 조회).
// 이름을 아직 모르는 칩은 그리지 않는다 — 코드 숫자를 이름 자리에 두지 않게.
import { Link } from 'react-router-dom'
import type { NewsItem } from '../../lib/bundle'
import { changeDir, fmtPct, mdHm, safeHref } from '../../lib/format'
import { useItems } from '../Rail'
import { More } from '../panels'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

export function NewsFeed({ items, names, name, more = true }: {
  items: NewsItem[]; names?: Record<string, string>; name: string; more?: boolean
}) {
  const vals = useItems([...new Set(items.flatMap(x => x.tags ?? []))], names)
  const nameOf = (id: string) => names?.[id] ?? vals.get(id)?.short ?? vals.get(id)?.label ?? null
  const list = (shown: NewsItem[]) => (
    <ul className="m-0 p-0 list-none">
      {shown.map(x => {
        const href = safeHref(x.url)
        const chips = (x.tags ?? []).map(id => ({ id, nm: nameOf(id), it: vals.get(id) })).filter(c => c.nm)
        return (
          <li key={x.url} className="py-3.5 border-b border-line last:border-b-0">
            {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-16 font-bold leading-[22px] text-ink-1 no-underline hover:underline line-clamp-2 [overflow-wrap:anywhere]">{x.title}</a>
              : <span className="text-16 font-bold leading-[22px] text-ink-1 line-clamp-2 [overflow-wrap:anywhere]">{x.title}</span>}
            {(x.source || x.at) && <span className="block mt-1 text-13 text-ink-3">{[x.source, x.at ? mdHm(x.at) : ''].filter(Boolean).join(', ')}</span>}
            {chips.length > 0 && (
              <span className="mt-1.5 flex flex-wrap gap-1">
                {chips.map(c => (
                  <Link key={c.id} to={`/i/${encodeURIComponent(c.id)}`}
                    className="inline-flex items-center gap-1 h-6 px-2 rounded-full bg-accent-soft text-12 text-accent no-underline hover:underline">
                    {c.nm}
                    {c.it?.changePct != null && <span className={`num ${DIR_TEXT[changeDir(c.it.changePct, 2)]}`}>{fmtPct(c.it.changePct)}</span>}
                  </Link>
                ))}
              </span>
            )}
          </li>
        )
      })}
    </ul>
  )
  return more ? <More rows={items} name={name} unit="건">{list}</More> : list(items)
}
