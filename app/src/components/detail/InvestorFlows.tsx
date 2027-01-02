// 투자자별 순매수 상세(/i/flow_*) 전용 화면 — 네이버 증권 「투자자별 매매동향」 짜임:
// 머리(부호 · 단위 · 뜻 한 줄 · 기준) + 일별 막대 차트(억원 축 · 0 선 · 기간 칩 · 투자자 고르기) + 날짜별 표(개인 · 외국인 · 기관, 5일 · 20일 합계).
// 자료 = 묶음 market-flows views.investorDaily(코스닥은 수집돼 있을 때만), 없으면 옛 views.investors 표(코스피만).
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { loadBundle, useBundleRev } from '../../lib/bundle'
import { FLOW_PERIODS, WHO_LABEL, WHO_ORDER, flowId, flowRange, marketRows, md, niceTicks, periodRows, plain, signClass, signed, sumLast, type FlowPeriod, type FlowRow, type Who } from '../../lib/flows'
import { useViewParam } from '../../lib/useViewParam'
import { AsOfBadge, SegBar } from '../ui'
import { Panel } from '../panels'
import { Range52 } from '../charts'

type FlowsBundle = { views?: { investorDaily?: { unit?: string; asOf?: string | null; state?: string; liveUntil?: string | null; markets?: Record<string, FlowRow[]> }
  investors?: { unit?: string; asOf?: string | null; state?: string; liveUntil?: string | null; columns?: string[]; rows?: (string | number | null)[][] } } }
export type FlowsView = {
  five: boolean; who: Who; setWho: (w: Who) => void; market: string; setMarket: (m: string) => void; markets: string[]
  period: FlowPeriod; setPeriod: (p: FlowPeriod) => void; rows: FlowRow[]; unit: string; asOf?: string | null; state?: string; liveUntil?: string | null
}
const MARKET_NAME: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' }
const PERIOD_KEYS = FLOW_PERIODS.map(o => o.key)

/** 수급 지표 id 면 묶음을 받아 화면 상태를 낸다. 아니면 null(묶음도 받지 않는다). 훅 순서를 지키려고 화면 맨 위에서 부른다. */
export function useFlowsView(id: string): FlowsView | null {
  const f = flowId(id)
  const rev = useBundleRev()
  const [b, setB] = useState<FlowsBundle | null>(null)
  const [who, setWho] = useViewParam<Who>('s', f?.who ?? 'foreign', WHO_ORDER)
  const [market, setMarket] = useViewParam<string>('m', 'KOSPI')
  const [period, setPeriod] = useViewParam<FlowPeriod>('p', '3m', PERIOD_KEYS)
  useEffect(() => {
    if (!f) return
    let live = true
    loadBundle<FlowsBundle>('market-flows').then(x => { if (live) setB(x) }, () => { if (live) setB({}) })
    return () => { live = false }
  }, [f?.who, rev])   // eslint-disable-line react-hooks/exhaustive-deps
  if (!f) return null
  const all = marketRows(b?.views)
  const markets = Object.keys(all)
  const m = all[market] ? market : markets[0] ?? 'KOSPI'
  const d = b?.views?.investorDaily ?? b?.views?.investors   // 새 칸이 없는 옛 묶음이면 옛 표의 기준 시각
  return { five: f.five, who, setWho, market: m, setMarket, markets, period, setPeriod, rows: all[m] ?? [], unit: d?.unit ?? '억원', asOf: d?.asOf, state: d?.state, liveUntil: d?.liveUntil }
}

/** 머리 값 줄: 부호 붙은 값 + 단위, 뜻 한 줄, 기준. */
export function FlowsHeader({ fv }: { fv: FlowsView }) {
  const { rows, who, five, unit, market } = fv
  const last = rows[rows.length - 1]
  const v = five ? sumLast(rows, who, 5) : last?.[who] ?? null
  const live = fv.state === 'live'
  const basis = !last ? '' : `${MARKET_NAME[market] ?? market}, ${md(last.d)} ${live ? '장중 잠정' : '장 마감 기준'}${five ? ', 최근 5거래일 합계' : ''}`
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-end gap-x-3 gap-y-1">
        <div className="min-w-0">
          <div className="num text-26 font-bold leading-tight text-ink-1">{signed(v)}<span className="ml-0.5 text-13 font-normal text-ink-3">{unit}</span></div>
        </div>
        {last && <AsOfBadge asOf={fv.asOf ?? last.d} state={fv.state} liveUntil={fv.liveUntil} />}
      </div>
      <p className="m-0 text-13 text-ink-2">순매수는 산 금액에서 판 금액을 뺀 것입니다. 플러스면 더 많이 샀다는 뜻입니다.</p>
      {basis && <p className="m-0 text-13 text-ink-3">{basis}</p>}
    </div>
  )
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [w, setW] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const set = () => setW(Math.round(el.clientWidth))
    set()
    const ro = new ResizeObserver(set)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w] as const
}

/** 일별 막대: 위 +(빨강) · 아래 −(파랑), 왼쪽 눈금(기본 억원 정수 · 종목 수급은 tick 으로 주 수를 줄여 적는다), 0 선. 누르거나 가져가면 그날 값을 위 줄에 보인다. */
export function Bars({ rows, who, unit, tick = plain }: { rows: FlowRow[]; who: Who; unit: string; tick?: (v: number) => string }) {
  const [ref, w] = useWidth<HTMLDivElement>()
  const [hot, setHot] = useState<number | null>(null)
  const H = 232, L = 56, R = 8, T = 20, B = 22
  const vals = rows.map(r => r[who])
  const nums = vals.filter((x): x is number => x != null)
  const ticks = niceTicks(Math.min(0, ...nums), Math.max(0, ...nums))
  const lo = ticks[0], hi = ticks[ticks.length - 1]
  const pw = Math.max(0, w - L - R), ph = H - T - B
  const y = (v: number) => T + (hi - v) / (hi - lo || 1) * ph
  const slot = rows.length ? pw / rows.length : 0
  const bw = Math.max(1, slot * 0.7)
  const idx = hot ?? rows.length - 1
  const cur = rows[idx]
  const labelAt = rows.length ? [0, Math.floor((rows.length - 1) / 3), Math.floor((rows.length - 1) * 2 / 3), rows.length - 1] : []
  const pick = (clientX: number, el: Element) => {
    const x = clientX - el.getBoundingClientRect().left - L
    setHot(Math.max(0, Math.min(rows.length - 1, Math.floor(x / (slot || 1)))))
  }
  return (
    <div>
      <p className="m-0 mb-2 min-h-5 text-13 text-ink-2">
        {cur && <>{md(cur.d)} {WHO_LABEL[who]} <span className={`num font-bold ${signClass(cur[who])}`}>{signed(cur[who])}</span>{unit}</>}
      </p>
      <div ref={ref} className="w-full">
        {w > 0 && (
          <svg width={w} height={H} role="img" aria-label={`${WHO_LABEL[who]} 일별 순매수(${unit}) 막대 차트`}
            onPointerMove={e => pick(e.clientX, e.currentTarget)} onPointerDown={e => pick(e.clientX, e.currentTarget)} onPointerLeave={() => setHot(null)}
            style={{ touchAction: 'pan-y' }}>
            <text x={0} y={10} className="text-12" fill="var(--c-ink-3)">{unit}</text>
            {ticks.map(t => (
              <g key={t}>
                <line x1={L} x2={w - R} y1={y(t)} y2={y(t)} stroke={t === 0 ? 'var(--c-ink-3)' : 'var(--c-line)'} strokeWidth={t === 0 ? 1.5 : 1} />
                <text x={L - 6} y={y(t) + 4} textAnchor="end" className="text-12 num" fill="var(--c-ink-3)">{tick(t)}</text>
              </g>
            ))}
            {rows.map((r, i) => {
              const v = r[who]
              if (v == null) return null
              const y0 = y(0), y1 = y(v)
              return <rect key={r.d} x={L + i * slot + (slot - bw) / 2} y={Math.min(y0, y1)} width={bw} height={Math.max(1, Math.abs(y1 - y0))}
                fill={v >= 0 ? 'var(--c-up-fill)' : 'var(--c-down-fill)'} opacity={hot == null || hot === i ? 1 : 0.45} />
            })}
            {labelAt.map((i, k) => (
              <text key={i} x={L + i * slot + slot / 2} y={H - 6} textAnchor={k === 0 ? 'start' : k === labelAt.length - 1 ? 'end' : 'middle'} className="text-12 num" fill="var(--c-ink-3)">{md(rows[i].d)}</text>
            ))}
          </svg>
        )}
      </div>
    </div>
  )
}

const STEP = 20
/** 날짜별 표: 합계 두 줄 + 최근 날부터 20줄(더 보기로 20줄씩). */
function Table({ rows, unit }: { rows: FlowRow[]; unit: string }) {
  const [n, setN] = useState(STEP)
  const desc = [...rows].reverse()
  const Cell = ({ v, bold }: { v: number | null; bold?: boolean }) => <td className={`px-2 text-right num ${bold ? 'font-bold' : ''} ${signClass(v)}`}>{signed(v)}</td>
  const sums = [5, 20].map(k => ({ label: `${k}일 합계`, vals: WHO_ORDER.map(w => sumLast(rows, w, k)) }))
  return (
    <div>
      <table className="w-full border-collapse text-13">
        <caption className="sr-only">투자자별 일별 순매수({unit})</caption>
        <thead><tr className="h-8 border-b border-line text-ink-3">
          <th scope="col" className="px-2 font-normal text-left">날짜</th>
          {WHO_ORDER.map(w => <th key={w} scope="col" className="px-2 font-normal text-right">{WHO_LABEL[w]}</th>)}
        </tr></thead>
        <tbody>
          {sums.map(s => (
            <tr key={s.label} className="h-9 bg-fill font-bold">
              <th scope="row" className="px-2 text-left text-ink-1">{s.label}</th>
              {s.vals.map((v, i) => <Cell key={i} v={v} bold />)}
            </tr>
          ))}
          {desc.slice(0, n).map(r => (
            <tr key={r.d} className="h-9 border-b border-line">
              <th scope="row" className="px-2 text-left font-normal text-ink-2 num">{md(r.d)}</th>
              {WHO_ORDER.map(w => <Cell key={w} v={r[w]} />)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="m-0 mt-2 text-12 text-ink-3">단위 {unit}. 플러스는 순매수, 마이너스는 순매도입니다.</p>
      {n < desc.length && (
        <button type="button" onClick={() => setN(n + STEP)} className="mt-2 h-9 w-full rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer">더 보기</button>
      )}
    </div>
  )
}

/** 차트 + 표 두 구역. 자료를 못 받았으면 한 줄만. */
export function FlowsPanels({ fv, className = '' }: { fv: FlowsView; className?: string }) {
  const { rows, who, unit } = fv
  const shown = periodRows(rows, fv.period)
  const r52 = flowRange(rows, who)
  const last = rows[rows.length - 1]
  const name = MARKET_NAME[fv.market] ?? fv.market
  return (
    <div className={`flex flex-col gap-4 ${className}`}>
      <Panel title={`${name} 투자자별 순매수`} unit={unit}>
        {!rows.length ? <p className="m-0 text-13 text-ink-3">불러오는 중이거나 아직 받은 자료가 없습니다.</p> : (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              {fv.markets.length > 1 && <SegBar kind="seg" label="시장" options={fv.markets.map(k => ({ key: k, label: MARKET_NAME[k] ?? k }))} value={fv.market} onChange={fv.setMarket} />}
              <SegBar kind="seg" label="투자자" options={WHO_ORDER.map(k => ({ key: k, label: WHO_LABEL[k] }))} value={who} onChange={fv.setWho} />
              <div className="pc:ml-auto"><SegBar kind="seg" label="기간" options={FLOW_PERIODS} value={fv.period} onChange={fv.setPeriod} /></div>
            </div>
            <Bars rows={shown} who={who} unit={unit} />
            {r52 && last?.[who] != null && (
              <div>
                <Range52 low={r52.low} high={r52.high} value={last[who]} decimals={0} unit={unit} fmt={plain} />
              </div>
            )}
          </div>
        )}
      </Panel>
      {rows.length > 0 && (
        <Panel title="날짜별 순매수" unit={unit}><Table rows={rows} unit={unit} /></Panel>
      )}
    </div>
  )
}
