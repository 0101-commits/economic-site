// 종목 상세 「수급」 탭 — 투자자별 매매동향(네이버 증권 짜임): 머리(「M/D 마감」 또는 「M/D 장중 잠정」 · 비공식 · 출처) → 투자자 고르기 → 일별 막대(최근 20거래일) →
// 날짜별 표(개인 · 외국인 · 기관 · 외국인 보유율, 5일 · 20일 합계, 긴 목록은 More) → 공매도 · 대차 · 프로그램(묶음에 있을 때만).
// 자료 = 묶음 종목 칸(토스 수집기 종목만) + 탭을 열 때 Worker /flows(네이버, 볼 때 조회) — 합치는 규칙은 lib/stockFlows.ts.
// 국내 종목만 조회한다. 네이버 행은 마감 값만, 토스 묶음의 오늘 행은 장중 잠정일 수 있다(flowLabel). 표시 전용 — 알림(D5) · 발견 「외국인, 기관 함께 산」은 묶음 종목만 본다.
import { Fragment, useEffect, useMemo, useState } from 'react'
import { WHO_LABEL, WHO_ORDER, md, signClass, sumLast, type Who } from '../../lib/flows'
import { bundleRows, fetchStockFlows, flowLabel, mergeFlows, sharesShort, sharesTick, type StockFlowRow } from '../../lib/stockFlows'
import { fmtNumber, shortDate } from '../../lib/format'
import { SegBar } from '../ui'
import { More, Panel } from '../panels'
import { Bars } from './InvestorFlows'

type Extra = 'shortVol' | 'lending' | 'program'
const EXTRA: { key: Extra; label: string }[] = [{ key: 'shortVol', label: '공매도' }, { key: 'lending', label: '대차잔고' }, { key: 'program', label: '프로그램' }]
/** 묶음 종목 칸(Stock.tsx 의 StockFlow 와 같은 모양). */
export type BundleFlow = {
  investor: (string | number | null)[][]
  shortVol?: number | null; lending?: number | null; program?: number | null
  flowDates?: Partial<Record<Extra, string | null>>
}
const TAG = 'inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12'

export default function StockFlows({ code, kr, flow, columns, state, flush }: { code: string; kr: boolean; flow?: BundleFlow; columns?: string[]; state?: string; flush?: boolean }) {
  const base = useMemo(() => bundleRows(flow?.investor, columns), [flow, columns])
  const [got, setGot] = useState<StockFlowRow[] | 'fail' | null>(null)   // null = 받는 중
  const [who, setWho] = useState<Who>('foreign')
  useEffect(() => {
    if (!kr) return
    let live = true
    setGot(null)
    fetchStockFlows(code).then(r => { if (live) setGot(r) }, () => { if (live) setGot('fail') })
    return () => { live = false }
  }, [code, kr])

  const rows = useMemo(() => mergeFlows(base, Array.isArray(got) ? got : []), [base, got])
  if (!kr || !rows.length) {
    const text = !kr ? '해외 종목은 투자자별 매매 자료가 없습니다'
      : got === null ? '투자자별 매매 자료를 불러오는 중이에요'
        : got === 'fail' ? '투자자별 매매 자료를 지금 받지 못했어요. 잠시 뒤 다시 열어 주세요.'
          : '이 종목은 투자자별 매매 자료가 없습니다'
    return <Panel title="안내" flush={flush}><p className="m-0 text-13 text-ink-3">{text}</p></Panel>
  }

  const last = rows[rows.length - 1]
  const naver = rows.some(r => r.src === 'naver'), toss = rows.some(r => r.src === 'bundle')
  const source = [toss && '토스증권', naver && '네이버 증권'].filter(Boolean).join(', ')
  const hasHold = rows.some(r => r.fhold != null)
  const desc = [...rows].reverse()
  const sums = [5, 20].map(k => ({ label: `${k}일 합`, vals: WHO_ORDER.map(w => sumLast(rows, w, k)) }))
  const Cell = ({ v, bold }: { v: number | null; bold?: boolean }) => <td className={`px-1.5 text-right num whitespace-nowrap ${bold ? 'font-bold' : ''} ${signClass(v)}`}>{sharesShort(v)}</td>
  const extras = flow ? EXTRA.filter(({ key }) => flow[key] != null) : []

  return (
    <Panel flush={flush} title="투자자별 매매동향" unit="주">
      <p className="m-0 -mt-1 mb-3 flex flex-wrap items-center gap-1.5 text-13 text-ink-3">
        <span className="num text-ink-2">{flowLabel(last, state)}</span>
        {naver && <span className={`${TAG} text-warn`}>비공식</span>}
        <span>{source}</span>
      </p>
      <SegBar kind="seg" label="투자자" options={WHO_ORDER.map(k => ({ key: k, label: WHO_LABEL[k] }))} value={who} onChange={setWho} />
      <div className="mt-3"><Bars rows={rows.slice(-20)} who={who} unit="주" tick={sharesTick} /></div>
      <div className="mt-4">
        <More rows={desc} name="투자자별 매매동향" unit="일">
          {shown => (
            <table className="w-full border-collapse text-13">
              <caption className="sr-only">투자자별 날짜별 순매수(주), 최근 날부터</caption>
              <thead><tr className="h-8 border-b border-line text-ink-3">
                <th scope="col" className="px-1.5 font-normal text-left">날짜</th>
                {WHO_ORDER.map(w => <th key={w} scope="col" className="px-1.5 font-normal text-right">{WHO_LABEL[w]}</th>)}
                {hasHold && <th scope="col" className="px-1.5 font-normal text-right"><abbr title="외국인 보유율" className="no-underline">보유율</abbr></th>}
              </tr></thead>
              <tbody>
                {sums.map(s => (
                  <tr key={s.label} className="h-9 bg-fill">
                    <th scope="row" className="px-1.5 text-left font-bold text-ink-1 whitespace-nowrap">{s.label}</th>
                    {s.vals.map((v, i) => <Cell key={i} v={v} bold />)}
                    {hasHold && <td />}
                  </tr>
                ))}
                {shown.map(r => (
                  <tr key={r.d} className="h-9 border-b border-line">
                    <th scope="row" className="px-1.5 text-left font-normal text-ink-2 num">{md(r.d)}</th>
                    {WHO_ORDER.map(w => <Cell key={w} v={r[w]} />)}
                    {hasHold && <td className="px-1.5 text-right num text-ink-2">{r.fhold != null ? `${fmtNumber(r.fhold, 2)}%` : '—'}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </More>
      </div>
      <p className="m-0 mt-2 text-12 text-ink-3">단위 주, 1만 주부터는 만 단위예요. 플러스는 순매수, 마이너스는 순매도예요.{hasHold ? ' 보유율은 외국인 보유율이에요.' : ''}</p>
      {extras.length > 0 && (
        <dl className="m-0 mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-13">
          {extras.map(({ key, label }) => {
            const d = flow!.flowDates?.[key]
            return (
              <Fragment key={key}>
                <dt className="text-ink-3">{label}</dt>
                <dd className="m-0 text-right num text-ink-1">
                  {`${key === 'program' && flow![key]! > 0 ? '+' : ''}${fmtNumber(flow![key])}주`}
                  {d && <span className="ml-1 text-12 text-ink-3">{shortDate(d)}</span>}
                </dd>
              </Fragment>
            )
          })}
        </dl>
      )}
    </Panel>
  )
}
