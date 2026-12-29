// 시장 › 국내 — 범위(m) 코스피·전체·코스닥·ETF × 보기 12. 순위 8 은 한 패널의 세그먼트, 나머지는 목차(누르면 그 패널로 내려간다). 둘 다 주소 v 에 남는다.
// 패널 차례는 고정 — 큰 차트 옆 첫 자리는 순위. 격자 끝에 배당·실적 일정.
import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import type { Flows, Stock, StripItem } from '../../lib/bundle'
import { fmtNumber, fmtPct, fmtShares, mdHm, shortDate } from '../../lib/format'
import { useIsPc } from '../../lib/useIsPc'
import { useViewParam } from '../../lib/useViewParam'
import { AsOfBadge, CELL, CELL_AVATAR, CELL_LINE, CELL_NAME, CELL_SUB, initialOf, SegBar } from '../ui'
import { Switch } from '../personal/bits'
import { useHideLev } from '../../lib/hideLev'
import { isLevInv } from '../../lib/signals'
import { DivergingBars, Heatmap } from '../charts'
import { More, Panel, RankTable, type Col } from '../panels'
import { BigChart, ChangeText, counted, Empty, MarketGrid, poolOf, Toc, type Block, type BodyProps } from './parts'
import { atIn, derivedSeries, type At } from './calc'

export type Mover = Stock & { volume?: number | null; isEtf?: boolean }
type Breadth = { up?: number; down?: number; flat?: number; limitUp?: number; limitDown?: number; as_of?: string; preserved?: boolean }
type Halt = { id: string; type: string; market?: string; stage?: number; direction?: string; reason?: string; triggeredAt?: string; resumeAt?: string | null; endOfDay?: boolean; resolvedAt?: string | null }
/** byMarket = 시장별 기준(코스피와 코스닥이 다른 때 받은 목록일 수 있다). 없는 시장은 보기 asOf · state. */
type ByMarket = At & { byMarket?: { kospi?: At; kosdaq?: At } }
type Movers = ByMarket & { kospi?: Mover[]; kosdaq?: Mover[] }
/** KRX 순위 한 목록(시가총액·거래량 상위 · 52주 신고가·신저가): 시장별 20행. 52주 둘은 count = 해당 종목 총수(축적이 끝난 시장만). */
type KrxRow = Stock & { volume?: number | null; marketCap?: number | null; high?: number | null; low?: number | null }
type KrxRank = ByMarket & { kospi?: KrxRow[]; kosdaq?: KrxRow[]; count?: { kospi?: number; kosdaq?: number } }
/** 배당·실적 공시 한 줄(OpenDART). date = 공시 접수일·결산기준일, rcpNo = 접수번호(원문 주소). */
type CorpEvent = { date: string; code?: string; name?: string; kind?: string; title?: string; detail?: string; rcpNo?: string | null }
export type DomesticBundle = {
  strip: StripItem[]
  views?: {
    amount?: At & { items: (Stock & { isEtf?: boolean })[] }
    /** 토스 체결 거래대금 상위 20(두 시장이 한 목록에 섞여 온다) */
    tossAmount?: At & { items: (Stock & { isEtf?: boolean })[] }
    gainers?: Movers
    losers?: Movers
    etf?: At & { gainers?: Mover[]; losers?: Mover[] }
    sectors?: { asOf?: string; state?: string; items: { name: string; chgPct: number | null }[] }
    flows?: Flows
    breadth?: { kospi?: Breadth; kosdaq?: Breadth; state?: string }
    halts?: { active?: Halt[]; recent?: Halt[]; asOf?: string; state?: string }
    marketCap?: KrxRank
    volume?: KrxRank
    high52?: KrxRank
    low52?: KrxRank
    corpEvents?: { asOf?: string | null; from?: string | null; state?: string; items: CorpEvent[] }
  }
}

const SCOPES = [{ key: 'kospi', label: '코스피' }, { key: 'all', label: '전체' }, { key: 'kosdaq', label: '코스닥' }, { key: 'etf', label: 'ETF' }] as const
const VIEWS = [
  { key: 'amount', label: '거래대금' }, { key: 'toss', label: '체결 상위 20' }, { key: 'marketCap', label: '시가총액' }, { key: 'volume', label: '거래량' },
  { key: 'gainers', label: '상승' }, { key: 'losers', label: '하락' }, { key: 'high52', label: '52주 신고가' }, { key: 'low52', label: '52주 신저가' },
  { key: 'sectors', label: '업종' }, { key: 'flows', label: '수급' }, { key: 'breadth', label: '등락 종목 수' }, { key: 'halts', label: '매매 중단' },
  { key: 'big', label: '지수' }, { key: 'corp', label: '일정' },
] as const
/** 한 패널에서 세그먼트로 바꿔 보는 순위. 주소 v 는 그대로라 옛 주소도 그 순위를 편다. */
const RANKS: readonly View[] = ['amount', 'gainers', 'losers', 'volume', 'marketCap', 'high52', 'low52', 'toss']
type Scope = typeof SCOPES[number]['key']
type View = typeof VIEWS[number]['key']
const MARKET: Partial<Record<Scope, string>> = { kospi: 'KOSPI', kosdaq: 'KOSDAQ' }
const HALT_TYPE: Record<string, string> = { circuit: '서킷브레이커', sidecar: '사이드카' }
const CORP_KIND: Record<string, string> = { dividend: '배당', earnings: '실적' }
const dartUrl = (rcpNo: string) => `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${encodeURIComponent(rcpNo)}`

/** 상승·하락 목록. 묶음의 kospi·kosdaq 목록에 두 시장이 섞여 오므로 합친 뒤 종목의 market 으로 다시 거른다. */
export function movers(v: DomesticBundle['views'], kind: 'gainers' | 'losers', scope: Scope): Mover[] {
  if (scope === 'etf') return v?.etf?.[kind] ?? []
  const seen = new Set<string>()
  const all = [...(v?.[kind]?.kospi ?? []), ...(v?.[kind]?.kosdaq ?? [])].filter(x => !seen.has(x.code) && !!seen.add(x.code))
  const sign = kind === 'gainers' ? -1 : 1
  return all.filter(x => !MARKET[scope] || x.market === MARKET[scope]).sort((a, b) => sign * ((a.chgPct ?? 0) - (b.chgPct ?? 0)))
}

const nameCol: Col<Stock> = { key: 'name', label: '종목', get: r => r.short || r.name, role: 'name' }
// 범위가 전체일 때: 종목 이름 아래 작은 글씨로 시장(코스피·코스닥)을 단다 — 열을 늘리지 않는다
const MARKET_KO: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' }
const nameMarketCol: Col<Mover> = { ...nameCol, render: r => <>{r.short || r.name}{r.market && <span className="block text-12 font-normal text-ink-3">{MARKET_KO[r.market] ?? r.market}</span>}</> }
const priceCol: Col<Stock> = { key: 'price', label: '현재가', get: r => r.price, num: true, role: 'value' }
const pctCol: Col<Stock> = { key: 'pct', label: '등락률', get: r => r.chgPct, num: true, role: 'change', render: r => <ChangeText pct={r.chgPct} /> }
const amountCols: Col<Stock>[] = [nameCol, priceCol, pctCol,
  { key: 'amount', label: '거래대금', get: r => (r.amount == null ? null : r.amount / 1e12), num: true, role: 'sub', render: r => (r.amount == null ? null : `${fmtNumber(r.amount / 1e12, 2)}조`) }]
// 토스 체결액은 억 단위(상위 20 이 수백억~수천억이다)
const tossCols: Col<Stock>[] = [nameCol, priceCol, pctCol,
  { key: 'amount', label: '체결액', get: r => r.amount, num: true, role: 'sub', render: r => (r.amount == null ? null : `${fmtNumber(r.amount / 1e8)}억`) }]
// 상승·하락: 종목 · 현재가 · 등락률 · 거래량(만주) 넷 — PC 둘째 줄 4칸(약 350px)에 맞춘다. 범위가 전체면 시장은 종목 이름 아래에 단다.
const moverCols = (all: boolean): Col<Mover>[] => [all ? nameMarketCol : nameCol, priceCol, pctCol, volCol]

/** KRX 순위 목록을 범위대로. 전체 = 두 시장을 합쳐 by 큰 순, ETF = 없음(KRX 주식 일별표라 ETF 가 들어 있지 않다 — ETF 범위엔 칸째 뺀다). */
function krxRows(r: KrxRank | undefined, scope: Scope, by: (x: KrxRow) => number | null | undefined): KrxRow[] {
  if (scope === 'etf') return []
  if (scope !== 'all') return r?.[scope] ?? []
  return [...(r?.kospi ?? []), ...(r?.kosdaq ?? [])].sort((a, b) => (by(b) ?? -Infinity) - (by(a) ?? -Infinity))
}
/** 52주 해당 종목 수. 전체는 두 시장 다 축적이 끝났을 때만 합친다(한쪽만 더하면 적게 센다). */
function krxCount(c: KrxRank['count'], scope: Scope): number | undefined {
  if (scope === 'etf') return undefined
  if (scope !== 'all') return c?.[scope]
  return c?.kospi != null && c?.kosdaq != null ? c.kospi + c.kosdaq : undefined
}

const capCol: Col<KrxRow> = { key: 'cap', label: '시가총액', get: r => (r.marketCap == null ? null : r.marketCap / 1e12), num: true, role: 'sub', render: r => (r.marketCap == null ? null : `${fmtNumber(r.marketCap / 1e12, 1)}조`) }
// 거래량은 만주 4자리 안(format.ts fmtShares — 1만주 밑은 「427주」, 10만주 밑은 소수 한 자리)
const volCol: Col<KrxRow> = { key: 'vol', label: '거래량', get: r => r.volume, num: true, role: 'sub', render: r => (r.volume == null ? null : fmtShares(r.volume)) }
const KRX_VIEWS: Record<'marketCap' | 'volume' | 'high52' | 'low52', { title: string; cols: Col<KrxRow>[]; by: (r: KrxRow) => number | null | undefined }> = {
  marketCap: { title: '시가총액 상위', cols: [nameCol, priceCol, pctCol, capCol], by: r => r.marketCap },
  volume: { title: '거래량 상위', cols: [nameCol, priceCol, pctCol, volCol], by: r => r.volume },
  high52: { title: '52주 신고가', cols: [nameCol, priceCol, pctCol, { key: 'high', label: '52주 최고', get: r => r.high, num: true }], by: r => r.marketCap },
  low52: { title: '52주 신저가', cols: [nameCol, priceCol, pctCol, { key: 'low', label: '52주 최저', get: r => r.low, num: true }], by: r => r.marketCap },
}
type KrxView = keyof typeof KRX_VIEWS

/** 상승/하락/보합 종목 수 막대 한 줄 + 상·하한. */
function BreadthRow({ name, b }: { name: string; b?: Breadth }) {
  if (!b || b.up == null || b.down == null) return <li className={`${CELL} text-13 text-ink-3`}>{name} 자료 없음</li>
  const total = b.up + b.down + (b.flat ?? 0) || 1
  const w = (x = 0) => `${(x / total) * 100}%`
  // 목록 셀 값(ui.tsx CELL): 시장 이름 17/500 + 상승 · 하락 · 보합 13 오른쪽, 아래 막대와 상 · 하한 13
  return (
    <li className="flex flex-col gap-2 py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className={CELL_NAME}>{name}</span>
        <span className="flex flex-wrap gap-x-2 text-13 leading-[18px]">
          <span className="num text-up">상승 {fmtNumber(b.up)}</span>
          <span className="num text-down">하락 {fmtNumber(b.down)}</span>
          <span className="num text-ink-3">보합 {fmtNumber(b.flat)}</span>
        </span>
      </div>
      <div role="img" aria-label={`${name} 상승 ${b.up}, 보합 ${b.flat ?? 0}, 하락 ${b.down}`} className="flex h-3 rounded-chip overflow-hidden bg-line">
        <span className="bg-up-fill" style={{ width: w(b.up) }} />
        <span style={{ width: w(b.flat) }} />
        <span className="bg-down-fill" style={{ width: w(b.down) }} />
      </div>
      {(b.limitUp != null || b.limitDown != null) && <span className="num text-13 leading-[18px] text-ink-3">상한가 {b.limitUp ?? '—'} · 하한가 {b.limitDown ?? '—'}</span>}
    </li>
  )
}

/** today = PC 「오늘 시황 한 장」 칸(Market.tsx 가 넘긴다) */
export default function Domestic({ b, selId, setS, today }: BodyProps<DomesticBundle> & { today?: Block }) {
  const pc = useIsPc()
  const [m, setM] = useViewParam<Scope>('m', 'kospi', SCOPES.map(o => o.key))
  const [v, setV] = useViewParam<View>('v', 'amount', VIEWS.map(o => o.key))
  const [sector, setSector] = useState<{ name: string; value: number | null } | null>(null)
  const toStock = useToStock()
  const [hideLev, setHideLev] = useHideLev()
  // 레버리지 · 인버스 숨김(발견 순위와 같은 설정) — 거래대금 · 체결 · 상승 · 하락 목록에 건다
  const lev = <R extends { name: string }>(rows: R[]) => (hideLev ? rows.filter(x => !isLevInv(x.name)) : rows)
  const vw = b.views
  const inv = vw?.flows
  const invCol = (k: string) => (inv?.columns ?? ['date', 'foreign', 'inst', 'retail']).indexOf(k)
  // 띠의 외국인 칸은 시계열이 없으니 투자자 매매 20거래일로 채운다
  const ff = b.strip.find(x => x.id === 'flow_foreign')
  const pool = poolOf(b.strip, ff && [{ ...ff, series: derivedSeries(ff, { investors: inv }) }])
  const sel = pool.get(selId) ?? b.strip[0]
  const scopeName = SCOPES.find(o => o.key === m)!.label
  // ETF 범위엔 KRX 순위 넷이 빈 상자로만 남는다(주식 일별표라 ETF 가 없다) — 칸과 목차에서 빼고 한 줄로 말한다
  const views = m === 'etf' ? VIEWS.filter(o => !(o.key in KRX_VIEWS)) : VIEWS
  const ranks = RANKS.map(k => views.find(o => o.key === k)).filter((o): o is typeof VIEWS[number] => !!o)
  // 목차에서 업종 따위로 옮겨 가도 고른 순위는 그대로 둔다
  const [lastRank, setLastRank] = useState<View>('amount')
  if (RANKS.includes(v) && v !== lastRank) setLastRank(v)      // 옛 주소(v=gainers 등)로 바로 들어온 순위도 기억한다
  const want = RANKS.includes(v) ? v : lastRank
  const rank: View = ranks.some(o => o.key === want) ? want : 'amount'
  // 시장 폭은 업종과 한 칸에 위아래로 둔다(둘 다 낮은 패널이라 한 줄씩 차지하면 빈 자리가 남는다) — 그래서 칩도 「업종」 하나다. 옛 주소 v=breadth 는 그 칸으로 간다(Toc alias)
  const rest = views.filter(o => !RANKS.includes(o.key) && o.key !== 'breadth')
  const seg = <div className="mb-2"><SegBar scroll label="순위" options={ranks} value={rank} onChange={counted('국내 순위', ranks, setV)} /></div>
  const flow20 = (inv?.rows || []).slice(-20)
  // KRX 순위가 하나라도 들어왔는지 — 52주가 비었을 때 「축적 중」인지 「KRX 자체가 아직」인지 가른다
  const krxOn = (['marketCap', 'volume'] as const).some(k => vw?.[k]?.kospi?.length || vw?.[k]?.kosdaq?.length)
  const krxPanel = (k: KrxView) => (cls: string, primary: boolean) => {
    const { title, cols, by } = KRX_VIEWS[k]
    const r = vw?.[k]
    const rows = krxRows(r, m, by)
    const is52 = k === 'high52' || k === 'low52'
    const cnt = is52 ? krxCount(r?.count, m) : undefined
    const empty = !is52 ? `${title} 자료가 없습니다.`
        : cnt != null ? `오늘 ${title} 종목이 없습니다.`
          : krxOn ? '52주 최고·최저를 모으는 중(약 3일 뒤 표시)' : '거래소 자료 수집 대기 · 들어온 뒤 약 3일이면 52주 목록이 실립니다.'
    return (
      <Panel className={cls} title={`${title} · ${scopeName}`} {...headAt(m === 'etf' ? {} : atIn(marketAt(r), m), cnt != null ? `해당 ${fmtNumber(cnt)}종목` : undefined)} fold={!primary}>
        {seg}
        {rows.length ? <RankTable label={`${title} 종목`} cols={cols} rows={rows.slice(0, primary ? 20 : 10)} rowKey={x => x.code} onPick={toStock} rank={!is52} />
          : <Empty>{empty}</Empty>}
      </Panel>
    )
  }
  const ce = vw?.corpEvents, corpN = pc ? 6 : 10
  const corpPanel = (cls: string) => (
    <Panel className={cls} title="배당·실적 일정" source={ce?.from ? `${shortDate(ce.from)}부터` : undefined} asOf={ce?.asOf} state={ce?.state} fold>
      {ce?.items.length ? <More rows={ce.items.slice(0, corpN)} name="배당·실적 일정">{shown => (
        // 목록 셀 값(ui.tsx CELL): 첫 글자 원 + 종목 이름 17/500 → 종류 · 날짜 · 제목 · 공시 이름 13 한 줄, 원문은 오른쪽(13/500 ink-3)
        <ul className="m-0 p-0 list-none">
          {shown.map((e, i) => {
            const name = e.name ?? e.code ?? ''
            return (
              <li key={`${e.code}-${e.date}-${e.kind}-${i}`} className={`${CELL} ${CELL_LINE}`}>
                <span aria-hidden className={CELL_AVATAR}>{initialOf(name)}</span>
                <span className="min-w-0 flex-1">
                  <span className={`${CELL_NAME} [overflow-wrap:anywhere]`}>{name}</span>
                  <span className={`${CELL_SUB} truncate`} title={e.detail}>
                    <span className="font-bold text-ink-2">{CORP_KIND[e.kind ?? ''] ?? '공시'}</span> <span className="num">{shortDate(e.date)}</span>
                    {e.title && <span className="text-ink-2"> {e.title}</span>}{e.detail && <> · {e.detail}</>}
                  </span>
                </span>
                {e.rcpNo && <a href={dartUrl(e.rcpNo)} target="_blank" rel="noopener noreferrer" className="shrink-0 inline-flex items-center text-13 font-medium text-ink-3 no-underline hover:text-ink-1">원문<ChevronRight size={16} aria-hidden /></a>}
              </li>
            )
          })}
        </ul>
      )}</More> : <Empty>관심 종목 공시 없음</Empty>}
      {ce && ce.items.length > corpN && <p className="m-0 mt-2 text-13 text-ink-3">최근 {corpN}건 · 전체 {ce.items.length}건</p>}
    </Panel>
  )

  const panels: Record<View, (cls: string, primary: boolean) => ReactNode> = {
    big: cls => <BigChart className={cls} item={sel} />,
    corp: corpPanel,
    amount: (cls, primary) => {
      const items = vw?.amount?.items ?? []
      const rows = lev(items.filter(x => (m === 'etf' ? x.isEtf : !MARKET[m] || x.market === MARKET[m])))
      return (
        <Panel className={cls} title={`거래대금 상위 · ${scopeName}`} asOf={vw?.amount?.asOf} state={vw?.amount?.state} liveUntil={vw?.amount?.liveUntil} fold={!primary}>
          {seg}
          {rows.length ? <RankTable label="거래대금 상위 종목" cols={amountCols} rows={rows.slice(0, primary ? 20 : 10)} rowKey={r => r.code} onPick={toStock} rank />
            : <Empty>{items.length ? '이 범위의 종목이 거래대금 상위 20에 없습니다.' : '거래대금 자료가 없습니다.'}</Empty>}
        </Panel>
      )
    },
    toss: (cls, primary) => {
      const t = vw?.tossAmount
      const rows = lev((t?.items ?? []).filter(x => (m === 'etf' ? x.isEtf : !MARKET[m] || x.market === MARKET[m])))
      return (
        <Panel className={cls} title={`체결 상위 20 · ${scopeName}`} source="토스증권 체결 기준" sourceBelow asOf={t?.asOf} state={t?.state} liveUntil={t?.liveUntil} fold={!primary}>
          {seg}
          {rows.length ? <RankTable label="토스증권 체결 상위 종목" cols={tossCols} rows={rows} rowKey={r => r.code} onPick={toStock} rank />
            : <Empty>{t?.items.length ? '이 범위의 종목이 체결 상위 20에 없습니다.' : '체결 상위 자료가 없습니다.'}</Empty>}
        </Panel>
      )
    },
    marketCap: krxPanel('marketCap'),
    volume: krxPanel('volume'),
    high52: krxPanel('high52'),
    low52: krxPanel('low52'),
    gainers: (cls, primary) => moverPanel({ head: seg, cls, primary, all: m === 'all', title: `상승 · ${scopeName}`, rows: lev(movers(vw, 'gainers', m)), at: m === 'etf' ? vw?.etf ?? {} : atIn(marketAt(vw?.gainers), m), toStock }),
    losers: (cls, primary) => moverPanel({ head: seg, cls, primary, all: m === 'all', title: `하락 · ${scopeName}`, rows: lev(movers(vw, 'losers', m)), at: m === 'etf' ? vw?.etf ?? {} : atIn(marketAt(vw?.losers), m), toStock }),
    sectors: (cls, primary) => (
      <Panel className={cls} title={`업종 ${vw?.sectors?.items.length ?? ''}`} asOf={vw?.sectors?.asOf} state={vw?.sectors?.state} fold={!primary}>
        {vw?.sectors?.items.length ? (
          <>
            <Heatmap label="업종 등락률" minCell={primary ? 72 : 56} cells={vw.sectors.items.map(x => ({ key: x.name, name: x.name, value: x.chgPct }))}
              onPick={c => setSector(s => (s?.name === c.name ? null : { name: c.name, value: c.value }))} />
            {sector && (
              <p className="m-0 mt-2 text-13 text-ink-2">
                <b className="text-ink-1">{sector.name}</b> <span className="num">{fmtPct(sector.value)}</span> · 업종별 종목 목록은 아직 없습니다.
              </p>
            )}
          </>
        ) : <Empty>업종 자료가 없습니다.</Empty>}
      </Panel>
    ),
    flows: (cls, primary) => (
      <Panel className={cls} title="투자자별 순매수" unit={inv?.unit} source={inv?.market} asOf={inv?.asOf} state={inv?.state} liveUntil={inv?.liveUntil} fold={!primary}>
        {inv?.today ? (
          <div className="flex flex-col gap-4">
            <DivergingBars label={`오늘 ${inv.market ?? ''} 투자자별 순매수(${inv.unit ?? ''})`} bars={[
              { key: 'foreign', label: '외국인', value: inv.today.foreign },
              { key: 'inst', label: '기관', value: inv.today.inst },
              { key: 'retail', label: '개인', value: inv.today.retail },
            ]} />
            {flow20.length > 1 && (
              <div>
                <p className="m-0 mb-1 text-13 text-ink-2">외국인 {flow20.length}거래일</p>
                <DivergingBars vertical label={`외국인 ${flow20.length}거래일 순매수`}
                  bars={flow20.map(r => ({ key: String(r[0]), label: shortDate(String(r[0])), value: r[invCol('foreign')] as number | null }))} />
                <div className="flex justify-between mt-1 text-12 text-ink-3 num">
                  <span>{shortDate(String(flow20[0][0]))}</span><span>{shortDate(String(flow20[flow20.length - 1][0]))}</span>
                </div>
              </div>
            )}
          </div>
        ) : <Empty>수급 자료가 없습니다.</Empty>}
      </Panel>
    ),
    breadth: (cls, primary) => {
      const br = vw?.breadth
      // 시장마다 제 날짜로 — 코스피 날짜 하나로 덮으면 한 시장이 늦은 날 옛 값에 새 날짜가 붙는다
      const at = atIn(k => ({ asOf: br?.[k]?.as_of, state: br?.state === 'kept' ? 'prev' : br?.state, late: br?.[k]?.preserved }), m === 'etf' ? 'all' : m)
      return (
        <Panel className={cls} title="등락 종목 수" {...headAt(at)} fold={!primary}>
          <ul className="m-0 p-0 list-none flex flex-col">
            {m !== 'kosdaq' && <BreadthRow name="코스피" b={br?.kospi} />}
            {m !== 'kospi' && <BreadthRow name="코스닥" b={br?.kosdaq} />}
          </ul>
        </Panel>
      )
    },
    halts: (cls, primary) => {
      const h = vw?.halts
      const list = [...(h?.active ?? []), ...(h?.recent ?? []).slice(0, pc ? 4 : undefined)]   // 지금 발동 중인 것은 모두
      return (
        <Panel className={cls} title="매매 중단" asOf={h?.asOf} state={h?.state} fold={!primary}>
          <p className="m-0 mb-1 text-15 font-medium text-ink-1 pc:text-14">{h?.active?.length ? `지금 발동 ${h.active.length}건` : '지금 발동 중인 매매 중단은 없습니다.'}</p>
          {/* 목록 셀 값(ui.tsx CELL): 시장 · 종류 17/500 → 사유 13 ink-3, 발동 시각은 오른쪽 13 */}
          {list.length ? (
            <ul className="m-0 p-0 list-none">
              {list.map((x, i) => (
                <li key={`${x.id}-${i}`} className={`${CELL} ${CELL_LINE}`}>
                  <span className="min-w-0 flex-1">
                    <span className={CELL_NAME}>{x.market} {HALT_TYPE[x.type] ?? x.type}{x.stage ? ` ${x.stage}단계` : ''}</span>
                    {x.reason && <span className={`${CELL_SUB} [overflow-wrap:anywhere]`}>{x.reason}</span>}
                  </span>
                  <span className="shrink-0 self-start num text-13 leading-[22px] pc:leading-5 text-ink-3">{x.triggeredAt ? mdHm(x.triggeredAt) : '—'}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </Panel>
      )
    },
  }

  const both: Block = (cls, primary) => <div className="flex flex-col pc:gap-4">{panels.sectors(cls, primary)}{panels.breadth(cls, primary)}</div>

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SegBar label="범위" options={SCOPES} value={m} onChange={counted('국내 범위', SCOPES, setM)} />
        <Switch on={hideLev} onChange={setHideLev} label="레버리지 · 인버스 숨김" />
      </div>
      <Toc where="국내" items={[{ key: rank, label: '순위', to: 'rank' }, ...rest]} onPick={setV} alias={{ breadth: 'sectors' }} />
      {m === 'etf' && <p className="m-0 text-13 text-ink-3">ETF는 시가총액, 거래량, 52주 신고가·신저가 순위가 없습니다(거래소 주식 기준).</p>}
      <MarketGrid blocks={[['big', panels.big], ['rank', panels[rank]], ...(today ? [['today', today] as [string, Block]] : []),
        ...rest.flatMap((o): [string, Block][] => (o.key === 'big' || o.key === 'corp' ? [] : [[o.key, o.key === 'sectors' ? both : panels[o.key]]])), ['corp', panels.corp]]} />
    </>
  )
}

/** 순위 표 행 → 종목 상세(#/i/<코드>). 모바일 시트 대신 상세로 간다. */
function useToStock() {
  const nav = useNavigate()
  return (r: { code: string }) => nav(`/i/${r.code}`)
}

/**
 * 보기에서 시장 하나의 기준 = byMarket 의 그 시장, 없으면 보기 asOf · state. 범위(전체 · 한 시장)는 calc.ts atIn 이 고른다.
 */
const marketAt = (v: ByMarket | undefined) => (k: 'kospi' | 'kosdaq'): At => v?.byMarket?.[k] ?? { asOf: v?.asOf, state: v?.state, liveUntil: v?.liveUntil }

/** 기준 시각 → 패널 머리 칸. 시장마다 다르면 이름을 달아 둘 다 적고, 늦은 시장은 날짜 뒤에 사유를 적는다. note = 그 앞에 둘 글(해당 종목 수). */
function headAt(at: At | [string, At][], note?: string) {
  if (!Array.isArray(at) && !at.late) return { asOf: at.asOf, state: at.state, liveUntil: at.liveUntil, source: note, sourceBelow: true }
  const each = (Array.isArray(at) ? at : [['', at] as [string, At]]).filter(([, x]) => x.asOf)
  return { source: <span className="inline-flex flex-wrap items-center justify-end gap-x-3">{note && <span>{note}</span>}{each.map(([name, x]) => (
    <span key={name} className="inline-flex items-center gap-1">{name} <AsOfBadge asOf={x.asOf} state={x.state} liveUntil={x.liveUntil} size={13} />{x.late && ' 거래소 응답 늦음'}</span>
  ))}</span> }
}

// 부품이 아니라 함수로 부른다 — 부품이면 순위를 바꿀 때 세그먼트가 새로 만들어져 키보드 초점이 사라진다
function moverPanel({ head, cls, primary, all, title, rows, at, toStock }: { toStock: ReturnType<typeof useToStock>; head: ReactNode; cls: string; primary: boolean; all: boolean; title: string; rows: Mover[]; at: At | [string, At][] }) {
  return (
    <Panel className={cls} title={title} {...headAt(at)} fold={!primary}>
      {head}
      {rows.length ? <RankTable label={title} cols={moverCols(all)} rows={rows.slice(0, primary ? 20 : 10)} rowKey={r => r.code} onPick={toStock} rank />
        : <Empty>이 범위의 종목이 목록에 없습니다.</Empty>}
    </Panel>
  )
}
