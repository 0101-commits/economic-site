// 시장 › 부동산 — 범위(v) 전국·수도권·시도 17·시군구·미국. 전국에서만 지표 묶음(m) 매매·전세·공급·거래량으로 카드를 거른다.
// 수도권·시도 17 에서는 같은 m 이 매매/전세 전환이 된다(수도권 겹침 차트 · 고른 시도 차트).
// 지역 값: 시군구 = 「아파트 매매가격지수 전월 대비」뿐, 시도 17 = 그것 + 아파트 매매·전세 지수 월별 시계열(series.apt·jns, 없으면 안 온다).
import { useState, type ReactNode } from 'react'
import type { StripItem } from '../../lib/bundle'
import { fmtChange, fmtNumber, scaled, shortDate, slicePeriods, type PeriodKey, type Pt } from '../../lib/format'
import { useViewParam } from '../../lib/useViewParam'
import { AsOfBadge, NumBlock, SegBar, TopTabs, CELL, CELL_LINE, CELL_NAME, CELL_SUB, CELL_VALUE } from '../ui'
import { DivergingBars, Heatmap, LineChart } from '../charts'
import { Panel, RankTable, StripCard, type Col } from '../panels'
import { BigChart, ChangeText, counted, Empty, MarketGrid, poolOf, type Block, type BodyProps } from './parts'
import { alignDates, rebase } from './calc'

type Sub = { name: string; chgPct: number | null }
/** 시도 아파트 지수 월별 시계열: apt = 매매, jns = 전세(같은 R-ONE 아파트 표라 기준이 같다). */
type IdxSeries = { apt?: Pt[]; jns?: Pt[] }
type Area = { name?: string; period?: string; subs: Sub[] }
export type RealEstateBundle = {
  strip: StripItem[]
  views?: {
    kr?: StripItem[]
    regions?: { state?: string; seriesState?: string; items: { code: string; name?: string; chgPct: number | null; period?: string; series?: IdxSeries }[] }
    regionSub?: { state?: string; items: Record<string, Area> }
    capital?: Record<string, Area & { series?: IdxSeries }>
    us?: StripItem[]
    usStates?: { state?: string; items: Record<string, { value: number | null; chgPct: number | null; period?: string }> }
  }
}

const SCOPES = [{ key: 'national', label: '전국' }, { key: 'capital', label: '수도권' }, { key: 'sido', label: '시도 17' }, { key: 'sigungu', label: '시군구' }, { key: 'us', label: '미국' }] as const
const METRICS = [{ key: 'all', label: '전체' }, { key: 'sale', label: '매매' }, { key: 'jeonse', label: '전세' }, { key: 'supply', label: '공급' }, { key: 'volume', label: '거래량' }] as const
type Scope = typeof SCOPES[number]['key']
type Metric = typeof METRICS[number]['key']
// 지표 묶음 → 묶음 kr 칸 id(묶음에 분류 칸이 없어 id 로 가른다)
const METRIC_IDS: Record<Exclude<Metric, 'all'>, string[]> = {
  sale: ['apt_price_idx_kr'],
  jeonse: ['jns_price_idx_kr', 'avg_jeonse_price_kr', 'semi_jeonse_idx_kr'],
  supply: ['housing_start_kr', 'housing_permit_kr', 'housing_complete_kr', 'unsold_total_kr'],
  volume: ['trade_count_kr'],
}
const CAPITAL = [{ key: '11', label: '서울' }, { key: '41', label: '경기' }, { key: '28', label: '인천' }] as const
type CapKey = typeof CAPITAL[number]['key']
const REGION_NOTE = '아파트 매매가격지수 전월 대비(%)'
// 수도권·시도 차트의 매매/전세 — m 과 같은 주소 칸을 쓴다(전국의 「매매」「전세」와 이어진다)
const KINDS = [{ key: 'sale', label: '매매' }, { key: 'jeonse', label: '전세' }] as const
const SERIES_WAIT = '시도 흐름 자료를 모으는 중'

/** 기간마다 첫 점 = 100 으로 다시 맞춘 기간별 시계열(비교 차트용). 날짜를 먼저 맞춘 시계열끼리라 기간 칩이 같다. */
const rebasedPeriods = (pts: Pt[]) => Object.fromEntries(Object.entries(slicePeriods(pts)).map(([k, v]) => [k, rebase(v ?? [])])) as Partial<Record<PeriodKey, Pt[]>>

type SubRow = Sub & { gap: number | null }
const subCols: Col<SubRow>[] = [
  { key: 'name', label: '지역', get: r => r.name, role: 'name' },
  { key: 'pct', label: '전월 대비', get: r => r.chgPct, num: true, role: 'value', render: r => <ChangeText pct={r.chgPct} /> },
  { key: 'gap', label: '전국 대비', get: r => r.gap, num: true, role: 'change', render: r => (r.gap == null ? null : `${fmtChange(r.gap, null, 2)}%p`) },
]
type StateRow = { st: string; value: number | null; chgPct: number | null; period?: string }
const stateCols: Col<StateRow>[] = [
  { key: 'st', label: '주', get: r => r.st, role: 'name' },
  { key: 'value', label: '지수', get: r => r.value, num: true, decimals: 1, role: 'value' },
  { key: 'pct', label: '전기 대비', get: r => r.chgPct, num: true, role: 'change', render: r => <ChangeText pct={r.chgPct} /> },
  { key: 'period', label: '기준', get: r => r.period, role: 'sub', render: r => (r.period ? shortDate(r.period) : null) },
]

export default function RealEstate({ b, selId, setS }: BodyProps<RealEstateBundle>) {
  const [v, setV] = useViewParam<Scope>('v', 'national', SCOPES.map(o => o.key))
  const [m, setM] = useViewParam<Metric>('m', 'all', METRICS.map(o => o.key))
  const [cap, setCap] = useState<CapKey>('11')
  const vw = b.views
  const subKeys = Object.keys(vw?.regionSub?.items ?? {})
  const [sido, setSido] = useState(subKeys[0] ?? '11')
  const regions = vw?.regions?.items ?? []
  const [pick, setPick] = useState(() => (regions.some(x => x.code === '11') ? '11' : regions[0]?.code ?? '11'))
  const kind = m === 'jeonse' ? 'jns' : 'apt'
  const kindLabel = kind === 'jns' ? '전세' : '매매'
  const pool = poolOf(b.strip, vw?.kr, vw?.us)
  const sel = pool.get(selId) ?? b.strip[0]
  const kr = (id: string) => pool.get(id)
  const nat = kr('apt_price_idx_kr')?.changePct ?? null
  // 수도권 겹침: 서울·경기·인천(시도 시계열) + 전국. 전국 전세 지수(jns_price_idx_kr)는 주택종합이라 아파트 시도와 겹치지 않는다 — 매매만 넣는다.
  // 시도 선이 하나도 없으면 비운다 — 전국 선 하나만으로 「수도권」 차트를 그리면 시도 시계열이 온 것처럼 보인다.
  const capLines = (() => {
    const sido = CAPITAL.map(c => ({ name: c.label, pts: vw?.capital?.[c.key]?.series?.[kind] ?? [] })).filter(l => l.pts.length >= 2)
    const natPts = pool.get('apt_price_idx_kr')?.series ?? []
    const raw = sido.length && kind === 'apt' && natPts.length >= 2 ? [...sido, { name: '전국', pts: natPts }] : sido
    const al = alignDates(raw.map(l => l.pts))
    return raw.map((l, i) => ({ name: l.name, periods: rebasedPeriods(al[i]) })).filter(l => Object.keys(l.periods).length)
  })()
  const gapRows = (subs: Sub[]): SubRow[] => subs.map(x => ({ ...x, gap: x.chgPct != null && nat != null ? x.chgPct - nat : null }))
  const cards = (items: StripItem[] | undefined) => (
    <ul className="m-0 p-0 list-none grid grid-cols-2 gap-2">
      {(items ?? []).map(it => <li key={it.id}><StripCard item={it} selected={sel?.id === it.id} onSelect={() => setS(it.id)} /></li>)}
    </ul>
  )

  const blocks: Record<Scope, ((cls: string, primary: boolean) => ReactNode)[]> = {
    national: [
      cls => (
        <Panel className={cls} title={`전국 ${m === 'all' ? '지표' : METRICS.find(o => o.key === m)!.label}`}>
          {cards(m === 'all' ? vw?.kr : vw?.kr?.filter(x => METRIC_IDS[m].includes(x.id)))}
        </Panel>
      ),
      cls => (
        <Panel className={cls} title="공급 4종">
          <ul className="m-0 p-0 list-none">
            {METRIC_IDS.supply.map(id => kr(id)).filter((x): x is StripItem => !!x).map(it => (
              // 목록 셀 값(ui.tsx CELL): 이름 17/500 → 기준 13, 값 17/700 → 등락 13 오른쪽
              <li key={it.id} className={`${CELL} justify-between ${CELL_LINE}`}>
                <span className="min-w-0">
                  <span className={CELL_NAME}>{it.short || it.label}</span>
                  <span className={CELL_SUB}><AsOfBadge asOf={it.asOf} state={it.state} size={13} /></span>
                </span>
                <span className="shrink-0 text-right">
                  <span className={CELL_VALUE}>{fmtNumber(scaled(it.value, it.scale), 0)}</span>
                  <span className="block leading-[18px]"><ChangeText chg={it.change} pct={it.changePct} /></span>
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      ),
    ],
    capital: [
      cls => (
        <Panel className={cls} title={`수도권 아파트 ${kindLabel}가격지수`} source="첫날 = 100" state={vw?.regions?.seriesState}>
          {capLines.length ? (
            <>
              <LineChart key={kind} label={`${capLines.map(l => l.name).join('·')} 아파트 ${kindLabel}가격지수(첫날 = 100)`}
                name={capLines[0].name} periods={capLines[0].periods} compare={capLines.slice(1)} decimals={1} />
              {kind === 'jns' && <p className="m-0 mt-2 text-12 text-ink-3">전국 전세지수는 주택종합이라 아파트 시도와 겹치지 않았어요.</p>}
            </>
          ) : <Empty>{SERIES_WAIT}</Empty>}
        </Panel>
      ),
      cls => {
        const area = vw?.capital?.[cap]
        return (
          <Panel className={cls} title={`${CAPITAL.find(o => o.key === cap)!.label} 구별`} source={REGION_NOTE} asOf={area?.period} state={vw?.regionSub?.state}>
            <div className="mb-3"><SegBar label="수도권 시도" options={CAPITAL} value={cap} onChange={setCap} /></div>
            {area?.subs.length ? <RankTable label={`${area.name ?? ''} 구별 매매가격지수 전월 대비`} cols={subCols} rows={gapRows(area.subs)} rowKey={r => r.name} /> : <Empty>구별 자료가 없습니다.</Empty>}
          </Panel>
        )
      },
      cls => {
        const reg = new Map((vw?.regions?.items ?? []).map(x => [x.code, x.chgPct]))
        return (
          <Panel className={cls} title="전국 대비" source={REGION_NOTE} state={vw?.regions?.state}>
            <DivergingBars decimals={2} label="전국과 수도권 시도 매매가격지수 전월 대비(%)" bars={[
              { key: 'nat', label: '전국', value: nat },
              ...CAPITAL.map(c => ({ key: c.key, label: c.label, value: reg.get(c.key) ?? null })),
            ]} />
            <p className="m-0 mt-2 text-12 text-ink-3">전국 = 아파트 매매지수 전월 대비, 시도 = 지역별 표</p>
          </Panel>
        )
      },
    ],
    sido: [
      cls => {
        const name = regions.find(x => x.code === pick)?.name ?? pick
        return (
          <Panel className={cls} title="시도 17" source={REGION_NOTE} asOf={regions[0]?.period} state={vw?.regions?.state}>
            {regions.length ? (
              <>
                <Heatmap label="시도별 매매가격지수 전월 대비" minCell={72} cells={regions.map(x => ({ key: x.code, name: x.name ?? x.code, value: x.chgPct }))}
                  onPick={c => setPick(c.key)} />
                <p className="m-0 mt-2 text-12 text-ink-3">시도를 누르면 그 지역의 지수 흐름이 차트에 나옵니다.</p>
                {vw?.regionSub?.items[pick] && (
                  <button type="button" onClick={() => { setSido(pick); setV('sigungu') }}
                    className="mt-2 h-8 px-3 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer">{name} 시군구 표 보기</button>
                )}
              </>
            ) : <Empty>시도 자료가 없습니다.</Empty>}
          </Panel>
        )
      },
      cls => {
        const r = regions.find(x => x.code === pick)
        const pts = r?.series?.[kind] ?? []
        const last = pts[pts.length - 1], prev = pts[pts.length - 2]
        return (
          <Panel className={cls} title={`${r?.name ?? pick} 아파트 ${kindLabel}가격지수`} asOf={last?.[0]} state={vw?.regions?.seriesState}>
            {last && prev ? (
              <>
                <div className="mb-2"><NumBlock value={last[1]} decimals={1} chg={last[1] - prev[1]} pct={prev[1] ? (last[1] / prev[1] - 1) * 100 : null} size="L" /></div>
                <LineChart key={`${pick}-${kind}`} label={`${r?.name ?? pick} 아파트 ${kindLabel}가격지수`} periods={slicePeriods(pts)} decimals={1} />
              </>
            ) : <Empty>{SERIES_WAIT}</Empty>}
          </Panel>
        )
      },
    ],
    sigungu: [
      cls => {
        const area = vw?.regionSub?.items[sido]
        return (
          <Panel className={cls} title={`${area?.name ?? ''} 시군구`} source={REGION_NOTE} asOf={area?.period} state={vw?.regionSub?.state}>
            <label className="flex items-center gap-2 mb-3 text-13 text-ink-2">시도
              <select value={sido} onChange={e => setSido(e.target.value)} className="h-8 px-2 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-1">
                {subKeys.map(k => <option key={k} value={k}>{vw!.regionSub!.items[k].name ?? k}</option>)}
              </select>
            </label>
            {area?.subs.length ? <RankTable label={`${area.name ?? ''} 시군구 매매가격지수 전월 대비`} cols={subCols} rows={gapRows(area.subs)} rowKey={r => r.name} /> : <Empty>시군구 자료가 없습니다.</Empty>}
          </Panel>
        )
      },
    ],
    us: [
      cls => <Panel className={cls} title="미국 주택">{cards(vw?.us)}</Panel>,
      cls => {
        const us = (id: string) => pool.get(id)
        const pair = (k: string, label: string, krV: number | null | undefined, usV: number | null | undefined) => (
          <div key={k}>
            <p className="m-0 mb-1 text-13 text-ink-2">{label}</p>
            <DivergingBars decimals={2} label={`한·미 ${label}`} bars={[{ key: 'kr', label: '한국', value: krV ?? null }, { key: 'us', label: '미국', value: usV ?? null }]} />
          </div>
        )
        return (
          <Panel className={cls} title="한·미 나란히" source="최신 달">
            <div className="flex flex-col gap-4">
              {pair('price', '집값 전월 대비(%)', nat, us('case_shiller_national_us')?.changePct)}
              {/* 한국 주택담보대출 금리는 부동산 묶음에 없다(거시 묶음 mortgage_rate_kr) — 빈칸 「—」 */}
              {pair('rate', '주택담보대출 금리(%)', kr('mortgage_rate_kr')?.value, us('mortgage_30y_us')?.value)}
              {pair('start', '착공 전월 대비(%)', kr('housing_start_kr')?.changePct, us('housing_starts_us')?.changePct)}
            </div>
          </Panel>
        )
      },
      cls => {
        const rows = Object.entries(vw?.usStates?.items ?? {}).map(([st, x]): StateRow => ({ st, ...x }))
        return (
          <Panel className={cls} title={`주별 집값 ${rows.length}`} source="케이스실러 주별" state={vw?.usStates?.state} fold>
            {rows.length ? <RankTable label="미국 주별 집값" cols={stateCols} rows={rows} rowKey={r => r.st} /> : <Empty>주별 자료가 없습니다.</Empty>}
          </Panel>
        )
      },
    ],
  }

  return (
    <>
      <TopTabs label="범위" options={SCOPES} value={v} onChange={counted('부동산 범위', SCOPES, setV)} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 empty:hidden">
        {v === 'national' && <SegBar label="지표" options={METRICS} value={m} onChange={counted('부동산 지표', METRICS, setM)} />}
        {(v === 'capital' || v === 'sido') && <SegBar kind="seg" label="지수" options={KINDS} value={m === 'jeonse' ? 'jeonse' : 'sale'} onChange={counted('부동산 지수', KINDS, setM)} />}
      </div>
      <MarketGrid blocks={[['big', cls => <BigChart className={cls} item={sel} />], ...blocks[v].map((f, i): [string, Block] => [`${v}${i}`, f])]} />
    </>
  )
}
