// 시장 「일정」 탭(판 2 과제 5) — 홈 묶음의 다가오는 일정(경제 지표 · 관심 종목 배당 · 실적) + 거시 달력으로 가는 길.
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import type { HomeBundle } from '../../lib/bundle'
import { AsOfBadge, Card } from '../ui'
import { SchedList } from '../home/parts'

export default function SchedTab({ home }: { home: HomeBundle | null }) {
  return (
    <Card title={<span className="inline-flex items-center gap-2">다가오는 일정 {home && <AsOfBadge asOf={home.asOf} />}</span>}>
      {!home ? <p className="m-0 text-15 text-ink-3">불러오는 중</p>
        : home.schedule?.length ? <SchedList rows={home.schedule} today={home.market?.today} />
          : <p className="m-0 py-4 text-13 text-ink-3">다가오는 일정이 없어요</p>}
      <Link to="/market?a=macro&v=calendar" className="inline-flex items-center gap-0.5 h-8 mt-2 text-13 text-ink-2 no-underline hover:text-ink-1">
        경제 일정 달력<ChevronRight size={14} aria-hidden />
      </Link>
    </Card>
  )
}
