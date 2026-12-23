// 관심 「관심 종목 뉴스」(판 2 과제 5) — 관심 종목 · 지표 이름이 든 오늘 기사 앞 n 건. 나머지는 시장 「뉴스」 탭의 「관심 종목」 묶음으로.
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import type { NewsBundle } from '../../lib/bundle'
import type { StockRow } from '../../lib/detail'
import { watchArticles } from '../../lib/newsView'
import { NewsFeed } from '../news/NewsFeed'

export function WatchNews({ news, ids, rows, n }: { news: NewsBundle | null; ids: string[]; rows: Map<string, StockRow>; n: number }) {
  if (!news) return <p className="m-0 text-13 text-ink-3">불러오는 중</p>
  const items = watchArticles(news, ids)
  if (!items.length) return <p className="m-0 py-2 text-13 text-ink-3">오늘은 관심 종목 이름이 든 기사가 없습니다</p>
  const names: Record<string, string> = {}
  for (const id of items.flatMap(x => x.tags ?? [])) {
    const r = rows.get(id)
    if (r) names[id] = r.short || r.name
  }
  return (
    <>
      <NewsFeed items={items.slice(0, n)} names={{ ...names, ...news.names }} name="관심 종목 뉴스" more={false} />
      {items.length > n && (
        <Link to="/market?t=news&n=watch" className="inline-flex items-center gap-0.5 h-8 mt-1 text-13 text-ink-2 no-underline hover:text-ink-1">
          <span className="num">{items.length}</span>건 모두 보기<ChevronRight size={14} aria-hidden />
        </Link>
      )}
    </>
  )
}
