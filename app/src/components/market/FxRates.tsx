// 시장 › 환율금리 — 목차 환율·금리·수익률 곡선·중앙은행(주소 v). 큰 차트 = 띠에서 고른 칸(기본 달러/원).
import { useMemo, useState, type ReactNode } from 'react'
import { shownUnit, type Sched, type StripItem } from '../../lib/bundle'
import { fmtNumber, mdHm, range52, scaled, scaledPts } from '../../lib/format'
import { MARKET_10Y } from '../../lib/live'
import { useLive } from '../../lib/liveStore'
import { useViewParam } from '../../lib/useViewParam'
import { AsOfBadge, SegBar, CELL_LINE, CELL_NAME, CELL_VALUE } from '../ui'
import { Range52 } from '../charts'
import { Panel, RankTable, type Col } from '../panels'
import { BigChart, ChangeText, CurveChart, CurveTable, Empty, MarketGrid, poolOf, Toc, type Block, type BodyProps, type Curve } from './parts'

type Bank = StripItem & { country?: string; nextMeeting?: Sched | null }
export type FxRatesBundle = {
  strip: StripItem[]
  views?: { fx?: StripItem[]; rates?: StripItem[]; curves?: Record<string, Curve>; centralBanks?: Bank[] }
}

const VIEWS = [{ key: 'fx', label: '환율' }, { key: 'rates', label: '금리' }, { key: 'curves', label: '수익률 곡선' }, { key: 'banks', label: '중앙은행' }] as const
type View = typeof VIEWS[number]['key']
const COUNTRY: Record<string, string> = { us: '미국', kr: '한국', eu: '유로', uk: '영국', jp: '일본' }

type FxRow = StripItem & { r52: ReturnType<typeof range52> }
const fxCols: Col<FxRow>[] = [
  { key: 'name', label: '통화', get: r => r.short || r.label, role: 'name' },
  { key: 'value', label: '현재', get: r => scaled(r.value, r.scale), num: true, role: 'value',
    // 단위 말이 숫자로 시작하면(엔/원 「100엔당 원」) 값과 붙어 한 숫자로 읽히지 않게 띄운다
    render: r => { const u = shownUnit(r) ?? ''; return `${fmtNumber(scaled(r.value, r.scale), r.decimals)}${/^\d/.test(u) ? ' ' : ''}${u}` } },
  { key: 'pct', label: '등락률', get: r => r.changePct, num: true, role: 'change', render: r => <ChangeText chg={r.change} pct={r.changePct} /> },
  { key: 'r52', label: '52주', get: r => r.r52?.high,
    render: r => (r.r52 ? <div className="w-44"><Range52 low={r.r52.low} high={r.r52.high} value={scaled(r.value, r.scale)} decimals={r.decimals} /></div> : null) },
]
const rateCols: Col<StripItem>[] = [
  { key: 'name', label: '금리', get: r => r.short || r.label, role: 'name' },
  { key: 'value', label: '현재', get: r => r.value, num: true, role: 'value', render: r => `${fmtNumber(r.value, r.decimals)}%` },
  { key: 'chg', label: '전일 대비', get: r => r.change, num: true, role: 'change', render: r => <ChangeText chg={r.change} decimals={2} suffix="%p" /> },
  { key: 'asOf', label: '기준', get: r => r.asOf, role: 'sub', render: r => <AsOfBadge asOf={r.asOf} state={r.state} /> },
]

export default function FxRates({ b, selId, setS }: BodyProps<FxRatesBundle>) {
  const [, setV] = useViewParam<View>('v', 'fx', VIEWS.map(o => o.key))
  const vw = b.views
  const pool = poolOf(b.strip, vw?.fx, vw?.rates)
  const sel = pool.get(selId) ?? b.strip[0]
  const fx = useMemo(() => (vw?.fx ?? []).map(x => ({ ...x, r52: range52(scaledPts(x.series ?? [], x.scale)) })), [vw?.fx])
  const curveKeys = Object.keys(vw?.curves ?? {}).filter(k => vw!.curves![k].current.some(x => x != null))
  const [cc, setCc] = useState(curveKeys[0] ?? 'us')
  const curve = vw?.curves?.[cc]
  const curveOpts = curveKeys.map(k => ({ key: k, label: COUNTRY[k] ?? vw!.curves![k].label ?? k }))

  const lv = useLive()
  const m10 = MARKET_10Y.flatMap(([id, name]) => { const x = lv.items.get(id); return x ? [{ id, name, x }] : [] })

  const panels: Record<View, (cls: string, primary: boolean) => ReactNode> = {
    fx: (cls, primary) => (
      <Panel className={cls} title={`환율 ${fx.length}`} fold={!primary}>
        {fx.length ? <RankTable label="환율" cols={fxCols} rows={fx} rowKey={r => r.id} onPick={r => setS(r.id)} selectedKey={sel?.id} /> : <Empty>환율 자료가 없습니다.</Empty>}
      </Panel>
    ),
    rates: (cls, primary) => (
      <Panel className={cls} title={`금리 ${vw?.rates?.length ?? ''}`} fold={!primary}>
        {vw?.rates?.length ? <RankTable label="국채 금리" cols={rateCols} rows={vw.rates} rowKey={r => r.id} onPick={r => setS(r.id)} selectedKey={sel?.id} /> : <Empty>금리 자료가 없습니다.</Empty>}
        {m10.length > 0 && (
          <section className="mt-4" aria-label="10년 시장 금리">
            <h3 className="m-0 text-15 font-bold text-ink-1">10년 시장 금리</h3>
            <p className="m-0 text-13 text-ink-3">CNBC 시세, 공식 금리와 계산 기준이 다름</p>
            <ul className="m-0 p-0 list-none">
              {m10.map(({ id, name, x }) => (
                <li key={id} className={`flex flex-wrap items-center gap-x-3 min-h-(--h-row) py-2 pc:min-h-(--h-tbl-row) pc:py-1.5 ${CELL_LINE}`}>
                  <span className={`${CELL_NAME} flex-1`}>{name}</span>
                  <span className={CELL_VALUE}>{fmtNumber(x.p, 2)}%</span>
                  <ChangeText chg={x.c} decimals={2} suffix="%p" />
                  <AsOfBadge asOf={x.t} state="prev" size={13} />
                </li>
              ))}
            </ul>
          </section>
        )}
      </Panel>
    ),
    curves: (cls, primary) => (
      <Panel className={cls} title="수익률 곡선" source={curve?.label ?? undefined} asOf={curve?.asOf} state={curve?.state} fold={!primary}>
        {curve ? (
          <div className="flex flex-col gap-3">
            {curveOpts.length > 1 && <SegBar label="나라" options={curveOpts} value={cc} onChange={setCc} />}
            <CurveChart curve={curve} label={`${COUNTRY[cc] ?? cc} 수익률 곡선`} />
            <CurveTable curve={curve} />
          </div>
        ) : <Empty>수익률 곡선 자료가 없습니다.</Empty>}
      </Panel>
    ),
    banks: (cls, primary) => (
      <Panel className={cls} title="중앙은행" fold={!primary}>
        {vw?.centralBanks?.length ? (
          <ul className="m-0 p-0 list-none">
            {vw.centralBanks.map(x => (
              // 목록 셀 값(ui.tsx CELL): 이름 17/500 · 값 17/700 → 변경 · 기준 · 다음 회의 13 ink-3
              <li key={x.id} className={`flex flex-wrap items-center justify-between gap-x-3 min-h-(--h-row) py-2 pc:min-h-(--h-tbl-row) pc:py-1.5 ${CELL_LINE}`}>
                <span className={CELL_NAME}>{x.short || x.label}</span>
                <span className={CELL_VALUE}>{fmtNumber(x.value, 2)}%</span>
                <span className="basis-full flex flex-wrap gap-x-3 text-13 leading-[18px] text-ink-3">
                  <span>변경 <ChangeText chg={x.change} decimals={2} suffix="%p" /></span>
                  <AsOfBadge asOf={x.asOf} state={x.state} size={13} />
                  <span>다음 회의 {x.nextMeeting?.date ? <span className="num text-ink-2">{mdHm(x.nextMeeting.date)}{x.nextMeeting.time ? ` ${x.nextMeeting.time}` : ''}{x.nextMeeting.approx ? ' (추정)' : ''}</span> : '—'}</span>
                </span>
              </li>
            ))}
          </ul>
        ) : <Empty>중앙은행 자료가 없습니다.</Empty>}
      </Panel>
    ),
  }

  return (
    <>
      <Toc where="환율 · 금리" items={VIEWS} onPick={setV} />
      <MarketGrid blocks={[['big', cls => <BigChart className={cls} item={sel} />], ...VIEWS.map((o): [string, Block] => [o.key, panels[o.key]])]} />
    </>
  )
}
