// PC 아래 지수 띠(기획 판 1 2-4 · 목업 p01): 높이 34, 홈 묶음 strip 값 한 줄(12px) — 이름(굵게) · 값 · 등락(방향 색). 누르면 그 상세.
// 화면 아래에 붙어 있다(sticky). 넘치는 칸은 잘린다(띠는 훑어보기용, 다 보려면 마켓 화면).
import { Link } from 'react-router-dom'
import { changeDir, fmtChange, fmtNumber, scaled, staleHours } from '../../lib/format'
import type { StripItem } from '../../lib/bundle'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

export function PcTicker({ items }: { items: StripItem[] }) {
  const rows = items.filter(it => it.value != null && it.up == null)
  if (!rows.length) return null
  return (
    <div role="region" aria-label="주요 지수"
      className="max-pc:hidden sticky bottom-0 z-10 h-(--h-ticker) flex items-center gap-[26px] px-6 bg-card border-t border-ink-1/10 text-12 whitespace-nowrap overflow-hidden">
      {rows.map(it => {
        const v = scaled(it.value, it.scale), chg = scaled(it.change, it.scale)
        const dir = staleHours(it) != null ? 'flat' : it.changePct != null ? changeDir(it.changePct, 2) : changeDir(chg, it.decimals)
        return (
          <Link key={it.id} to={`/i/${encodeURIComponent(it.id)}`} className="shrink-0 no-underline text-ink-1 hover:underline">
            <b className="mr-1 font-semibold">{it.short || it.label}</b>
            <span className="num">{fmtNumber(v, it.decimals)}</span>{' '}
            <span className={`num ${DIR_TEXT[dir]}`}>{fmtChange(chg, it.changePct, it.decimals)}</span>
          </Link>
        )
      })}
    </div>
  )
}
