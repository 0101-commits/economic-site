// 시장 「일정」 탭(판 2 과제 5) — 홈 묶음의 다가오는 일정(경제 지표 · 관심 종목 배당 · 실적) + 거시 달력으로 가는 길.
// 네이버 판: 일정 한 줄은 목록 셀(SchedCells — 나라 글자 원 + 이름 17/500 + 날짜 · 예상 13 ink-3 + 오른쪽 중요도). 홈 「오늘의 일정」도 같은 부품을 쓴다.
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import type { HomeBundle, Sched } from '../../lib/bundle'
import { Card } from '../ui'
import { More } from '../panels'
import { schedNote } from './calc'

const WEEK = ['일', '월', '화', '수', '목', '금', '토']
/** 나라 글자(원 안). 모르는 나라 · 종목 공시는 이름 첫 글자. */
const CC: Record<string, string> = { US: '美', KR: '韓', JP: '日', CN: '中', EU: '歐', UK: '英', DE: '獨' }
const CORP_KIND: Record<string, string> = { dividend: '배당', earnings: '실적' }
type SchedRow = Sched & { kind?: string | null }

/** 「12. 4.(금) 22:30」 — 날짜 글자(YYYY-MM-DD)로 요일을 센다(시간대와 상관없이). */
function dayText(date: string, time?: string | null): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(date)
  if (!m) return [date, time].filter(Boolean).join(' ')
  const wd = WEEK[new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).getUTCDay()]
  return `${+m[2]}. ${+m[3]}.(${wd})${time ? ` ${time}` : ''}`
}

/** 일정 목록 셀(m02): 높이 58. 둘째 줄 = 날짜 · 시각, 컨센서스(없으면 직전, 둘 다 없으면 「컨센서스 없음」 — schedNote). */
export function SchedCells({ rows }: { rows: Sched[] }) {
  return (
    <ul className="m-0 p-0 list-none">
      {(rows as SchedRow[]).map((e, i) => {
        const ref = schedNote(e)
        const circle = (e.kind && CORP_KIND[e.kind]?.charAt(0)) || (e.cc && CC[e.cc]) || e.name.trim().charAt(0)
        return (
          <li key={`${e.date}-${e.name}-${i}`} className="flex items-center gap-3 min-h-(--h-row) py-2">
            <span aria-hidden className="size-8 shrink-0 inline-flex items-center justify-center rounded-full bg-band text-12 font-bold text-ink-2">{circle}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-17 font-medium leading-[22px] text-ink-1 [overflow-wrap:anywhere]">{e.name}{e.approx ? <span className="text-ink-3"> (추정)</span> : null}</span>
              <span className="block num whitespace-normal! text-13 leading-[18px] text-ink-3">{[dayText(e.date, e.time), ref].filter(Boolean).join(', ')}</span>
            </span>
            {!!e.stars && <span className="shrink-0 text-13 text-ink-3" aria-label={`중요도 ${e.stars}`}>{'★'.repeat(e.stars)}</span>}
          </li>
        )
      })}
    </ul>
  )
}

/** 「일정 전체 보기 ›」 · 「경제 일정 달력 ›」 — 더보기 단추 모양(폭 꽉 참 52, band) 링크. */
export function WideLink({ to, children }: { to: string; children: string }) {
  return (
    <Link to={to} className="w-full inline-flex items-center justify-center gap-1 h-(--h-more) mt-2 px-4 rounded-btn bg-band text-17 font-medium text-ink-1 no-underline hover:bg-line pc:h-11 pc:text-15">
      {children}<ChevronRight size={18} aria-hidden className="text-ink-3" />
    </Link>
  )
}

export default function SchedTab({ home }: { home: HomeBundle | null }) {
  return (
    <Card top title="다가오는 일정">
      {!home ? <p className="m-0 text-15 text-ink-3">불러오는 중</p>
        : home.schedule?.length ? <More rows={home.schedule} name="일정">{shown => <SchedCells rows={shown} />}</More>
          : <p className="m-0 py-4 text-13 text-ink-3">다가오는 일정이 없습니다</p>}
      <WideLink to="/market?a=macro&v=calendar">경제 일정 달력</WideLink>
    </Card>
  )
}
