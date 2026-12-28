// 10년 시장 금리 — 허브(/live)의 CNBC 값. 공식 금리와 계산 기준이 달라 금리 표에 섞지 않고 따로 보인다. PC 금리 패널과 폰 금리 탭이 같이 쓴다.
import { fmtNumber } from '../../lib/format'
import { MARKET_10Y } from '../../lib/live'
import { useLive } from '../../lib/liveStore'
import { AsOfBadge, CELL_LINE, CELL_NAME, CELL_VALUE } from '../ui'
import { ChangeText } from './parts'

export function Market10y({ className = '' }: { className?: string }) {
  const lv = useLive()
  const rows = MARKET_10Y.flatMap(([id, name]) => { const x = lv.items.get(id); return x ? [{ id, name, x }] : [] })
  if (!rows.length) return null
  return (
    <section className={className} aria-label="10년 시장 금리">
      <h3 className="m-0 text-15 font-bold text-ink-1">10년 시장 금리</h3>
      <p className="m-0 text-13 text-ink-3">CNBC 시세, 공식 금리와 계산 기준이 다름</p>
      <ul className="m-0 p-0 list-none">
        {rows.map(({ id, name, x }) => (
          <li key={id} className={`flex flex-wrap items-center gap-x-3 min-h-(--h-row) py-2 pc:min-h-(--h-tbl-row) pc:py-1.5 ${CELL_LINE}`}>
            <span className={`${CELL_NAME} flex-1`}>{name}</span>
            <span className={CELL_VALUE}>{fmtNumber(x.p, 2)}%</span>
            <span className="w-16 text-right"><ChangeText chg={x.c} decimals={2} suffix="%p" /></span>
            <span className="w-20 text-right"><AsOfBadge asOf={x.t} state="prev" size={13} /></span>
          </li>
        ))}
      </ul>
    </section>
  )
}
