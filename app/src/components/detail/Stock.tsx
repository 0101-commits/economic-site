// 종목 상세 /i/<코드> (C9 · 구조 개편 과제 2 · 3 · 판 2 과제 8 · 9) — 국내 6자리 · 미국 티커.
// 머리: 「005930 · 코스피 · 거래대금 2위」 / 이름 · 별 / 지금 값 / 「▲4,000원 (1.72%)」 / 「어제보다 · 기준 시각 · 장 상태」(기준 시각은 여기 한 곳) / 52주 막대.
// 폰: 위 탭 「차트 | 종목정보」(주소 t=info). 차트 = 캔들 · 이동평균 · 거래량 · 기간 수익률(StockChartPanel) + 알림.
//     종목정보 = 왜 움직였나 · 투자 지표 · 공시 · 수급 · 메르 언급 · 뉴스 3 · 함께 볼 것.
// PC(네이버페이 짜임): 왼쪽 머리 카드 고정(머리 · 왜 움직였나 · 투자 지표 · 알림) / 가운데 큰 차트 + 아래 탭(공시 · 수급 · 메르 · 뉴스) + 함께 볼 것.
// 이름 · 값은 묶음 행(lib/bundle.ts loadStocks)이 먼저, 없거나 일봉보다 오래면 일봉 끝값. 등락폭은 전일 종가(묶음 행 → 같은 날 일봉, lib/detail.ts headPrev)로만.
// 묶음을 다시 읽으면(rev) 묶음 쪽 값만 다시 찾는다(일봉은 그대로).
// 투자 지표 = 수집기 fundamentals.json(lib/fundamentals.ts — PER · PBR · 배당수익률 · 시가총액은 지금 값으로 계산). 이름을 누르면 용어 설명 시트(lib/glossary.ts).
// (옛 D14 「캔들 · 보조지표 · 펀더멘털은 두지 않는다」는 판 2 사용자 결정으로 바뀌었다 — 2026-12-03)
import { Fragment, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'
import { loadBundle, loadHome, loadIndicator, loadRegistry, loadStocks, useBundleRev, type MarketState, type NewsBundle, type RegRow, type StripItem } from '../../lib/bundle'
import { changeLine, headChange, headPrev, headVolume, isKrStock, merMentions, merNames, rankNeighbors, reasonOf, type Post, type Reason, type StockRow } from '../../lib/detail'
import { changeDir, fmtNumber, fmtShares, range52, shortDate } from '../../lib/format'
import { kstDay } from '../../lib/personal/calc'
import { loadRootJson } from '../../lib/personal/data'
import { chartBasis, stockSeries, type StockChart } from '../../lib/personal/quotes'
import { useWatch } from '../../lib/watch'
import { fundaBasis, fundaRow, invMetrics, type Funda } from '../../lib/fundamentals'
import { watchArticles } from '../../lib/newsView'
import { useViewParam } from '../../lib/useViewParam'
import { range52Ohlc } from '../../lib/ta'
import { AsOfBadge, NumBlock, Pill, TopTabs, asOfText } from '../ui'
import { DivergingBars, Range52 } from '../charts'
import { Panel, WatchStar } from '../panels'
import { BellPanel, Related } from './parts'
import { BTN2 } from '../personal/bits'
import { NewsFeed } from '../news/NewsFeed'
import StockChartPanel from './StockChartPanel'
import { GlossSheet } from './Gloss'

/** 수급 묶음의 종목 한 칸(시장 › 수급 「종목별」과 같은 원천). 단위는 주. flowDates = 공매도 · 대차 · 프로그램 값의 마지막 날. */
type StockFlow = {
  investor: (string | number | null)[][]
  shortVol?: number | null; lending?: number | null; program?: number | null
  flowDates?: Partial<Record<Extra, string | null>>
}
type FlowsBundle = { views?: { stocks?: { state?: string; columns?: string[]; items?: Record<string, StockFlow> } } }
type Extra = 'shortVol' | 'lending' | 'program'
const EXTRA: { key: Extra; label: string }[] = [{ key: 'shortVol', label: '공매도' }, { key: 'lending', label: '대차' }, { key: 'program', label: '프로그램' }]
const MARKET_KO: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' }
const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const
/** 공시(market-domestic views.corpEvents — 시장 › 국내 「배당·실적 일정」과 같은 원천). rcpNo = OpenDART 접수번호. */
type CorpEvent = { date: string; code: string; kind?: string; title?: string; detail?: string; rcpNo?: string }
type DomBundle = { views?: { corpEvents?: { asOf?: string | null; state?: string; items?: CorpEvent[] } } }
const CORP_KIND: Record<string, string> = { dividend: '배당', earnings: '실적' }
const dartUrl = (rcpNo: string) => `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${encodeURIComponent(rcpNo)}`
const CHIP = 'inline-flex items-center gap-1 min-h-7 px-2.5 py-0.5 rounded-chip bg-ink-1/6 text-13 text-ink-2 [overflow-wrap:anywhere]'

type Info = {
  row?: StockRow; flow?: StockFlow; flowState?: string; columns?: string[]; related: { reg: RegRow; item?: StripItem }[]
  rank?: number; reason: Reason | null; events: CorpEvent[]; eventsAt?: { asOf?: string | null; state?: string }; mkLabel?: string
}

export default function StockDetail({ id }: { id: string }) {
  const kr = isKrStock(id)
  const watch = useWatch()
  const rev = useBundleRev()
  const [info, setInfo] = useState<Info | null>(null)
  const [chart, setChart] = useState<StockChart | null | undefined>(undefined)   // undefined = 받는 중 · null = 못 받음
  const [posts, setPosts] = useState<Post[] | null>(null)
  // merblog.json(1.5MB)은 단추를 눌렀을 때만 받는다 — 칸이 보일 때 받기는 PC · 모바일 모두 첫 그림에 칸이 들어와(일봉이 오기 전) 첫 열기마다 받았다
  const [mer, setMer] = useState<'idle' | 'want' | 'fail'>('idle')
  const [funda, setFunda] = useState<Funda | null>(null)
  const [news, setNews] = useState<NewsBundle | null>(null)
  const [tab, setTab] = useViewParam<'chart' | 'info'>('t', 'chart', ['chart', 'info'])
  const [lower, setLower] = useState<Lower | ''>('')
  const [gloss, setGloss] = useState<string | null>(null)
  const pc = useIsPc()

  useEffect(() => {
    let live = true
    ;(async () => {
      const [rows, flows, regs, home, dom] = await Promise.all([
        loadStocks().catch(() => new Map<string, StockRow>()),
        loadBundle<FlowsBundle>('market-flows').catch(() => null),
        loadRegistry().catch(() => [] as RegRow[]),
        loadHome(false).catch(() => null),
        loadBundle<DomBundle>('market-domestic').catch(() => null),
      ])
      const row = rows.get(id)
      // 함께 볼 것: 같은 시장 지수 1(국내 = 코스피 · 코스닥, 미국 = S&P 500) + 거래대금 순위 이웃 2(값은 그 목록 것 — 겹쳐 볼 시계열은 없다)
      const idx = regs.find(r => r.id === (kr ? (row?.market === 'KOSDAQ' ? 'kosdaq' : 'kospi') : 'sp500'))
      const index = idx ? [await loadIndicator(idx.id).then(x => ({ reg: idx, item: x.item }), () => ({ reg: idx }))] : []
      const ta = home?.topAmount
      const amount = ta?.items ?? []
      const near = rankNeighbors(amount, id).map(s => ({
        reg: { id: s.code, label: s.name, short: s.short, shortM: s.shortM, decimals: 0, asset: 'stock' } as RegRow,
        item: { id: s.code, label: s.name, decimals: 0, value: s.price, change: null, changePct: s.chgPct, asOf: ta?.asOf ?? null, state: ta?.state, liveUntil: ta?.liveUntil },
      }))
      const rank = amount.findIndex(x => x.code === id)
      const ce = dom?.views?.corpEvents
      const events = (ce?.items ?? []).filter(e => e.code === id).sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0)).slice(0, 5)
      // 장 상태: 국내 = 묶음 market.label, 미국 = market.us.label(묶음에 있을 때만 — C1)
      const mk = home?.market as (MarketState & { us?: { label?: string } }) | undefined
      const st = flows?.views?.stocks
      if (live) setInfo({
        row, flow: st?.items?.[id], flowState: st?.state, columns: st?.columns, related: [...index, ...near],
        rank: rank >= 0 ? rank + 1 : undefined, reason: reasonOf((home as { reasons?: unknown } | null)?.reasons, id, kstDay()),
        events, eventsAt: ce ? { asOf: ce.asOf, state: ce.state } : undefined, mkLabel: kr ? mk?.label : mk?.us?.label,
      })
    })().catch(() => { if (live) setInfo(i => i ?? { related: [], reason: null, events: [] }) })   // 다시 읽기 실패는 그린 것을 그대로 둔다
    return () => { live = false }
  }, [id, kr, rev])
  useEffect(() => {
    let live = true
    stockSeries(id, kr).then(s => { if (live) setChart(s) }, () => { if (live) setChart(null) })
    return () => { live = false }
  }, [id, kr])
  useEffect(() => {
    let live = true
    loadRootJson<Funda>('fundamentals.json').then(f => { if (live) setFunda(f) }, () => { if (live) setFunda({}) })
    loadBundle<NewsBundle>('news').then(b => { if (live) setNews(b) }, () => { /* 뉴스 칸이 빈 줄로 */ })
    return () => { live = false }
  }, [rev])
  useEffect(() => {
    if (mer !== 'want' || posts) return
    let live = true
    loadRootJson<{ posts?: Post[] }>('merblog.json').then(m => { if (live) setPosts(m.posts ?? []) }, () => { if (live) setMer('fail') })
    return () => { live = false }
  }, [mer, posts])

  const row = info?.row
  const name = row?.name ?? (kr ? id : chart?.name ?? id)
  const mentions = useMemo(() => (posts ? merMentions(posts, merNames(kr, id, kr ? row?.name : row?.name ?? chart?.name, row?.short)) : []), [posts, kr, row, chart?.name, id])
  if (!info) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>

  // 지금 값: 묶음 행이 있으면 그것(화면 다른 곳과 같은 값), 없으면 일봉 끝값.
  // 일봉이 있는데 행에 기준 시각이 없거나 행 날짜가 일봉 마지막 체결 날짜보다 앞이면(이어 쓴 지난 목록) 일봉 쪽. 행 기준 시각은 묶음 보기의 asOf(상승 · 하락 · ETF 포함).
  // 등락: 묶음 행은 등락률, 원 단위 등락폭은 전일 종가가 있을 때만(headPrev — 등락률로 거꾸로 구하지 않는다).
  const decimals = kr ? 0 : 2
  const chartDay = chart?.asOf ? kstDay(new Date(chart.asOf)) : null
  const fromRow = row?.price != null && !(chart && (!row.asOf || (chartDay != null && row.asOf.slice(0, 10) < chartDay)))
  const price = fromRow ? row!.price : chart?.price ?? null
  const { chg, pct } = headChange(price, headPrev(row, fromRow, chart), fromRow ? row!.chgPct : null)
  const dir = chg != null ? changeDir(chg, decimals) : changeDir(pct, 2)
  const basis = fromRow ? { asOf: row!.asOf, state: row!.state, liveUntil: row!.liveUntil } : chart ? chartBasis(chart) : null
  const market = row?.market ? MARKET_KO[row.market] ?? row.market : kr ? '국내' : '미국'
  const vol = headVolume(row, fromRow, chart?.vol)   // 묶음 행에 없으면 머리 값과 같은 날의 일봉 거래량
  const headText = basis?.asOf ? asOfText(basis) : null
  const sameAsHead = (at: { asOf?: string | null; state?: string; liveUntil?: string | null }) => headText != null && asOfText({ asOf: at.asOf, state: at.state, liveUntil: at.liveUntil }) === headText
  const amt = fromRow && row?.amount != null ? row.amount : null
  const why = info.reason

  const f = info.flow
  const col = (k: string) => (info.columns ?? ['date', 'foreign', 'inst', 'retail', 'fholdRate']).indexOf(k)
  const sum = (k: string) => (f?.investor ?? []).reduce((a, r) => a + ((r[col(k)] as number | null) ?? 0), 0)
  const flowLast = f?.investor[f.investor.length - 1]?.[col('date')] as string | undefined

  const r52 = range52Ohlc(chart?.ohlc) ?? range52(chart?.pts)   // 캔들이 있으면 장중 고가 · 저가(차트 「최고 · 최저」와 같은 잣대)
  const fRow = fundaRow(funda, id, kr)
  const fi = col('fholdRate')
  const fhold = f?.investor.length && fi >= 0 ? (f.investor[f.investor.length - 1][fi] as number | null) : null
  const metrics = invMetrics(fRow, price, kr, fhold)
  const fNow = Object.fromEntries(metrics.map(m => [m.id, m.value]))
  const arts = watchArticles(news, [id]).slice(0, 3)

  const head = (
    <header className="flex flex-col gap-1">
      <p className="m-0 text-13 text-ink-3">
        <span className="num">{id}</span> · {market}{info.rank != null && <> · 거래대금 <span className="num">{info.rank}</span>위</>}
      </p>
      <div className="flex items-center gap-2">
        <h1 className="m-0 text-22 font-bold text-ink-1 [overflow-wrap:anywhere]">{name}</h1>
        <WatchStar on={watch.has(id)} onToggle={() => watch.toggle(id)} label={name} />
      </div>
      <NumBlock value={price} decimals={decimals} size="L" />
      {price != null && <p className={`m-0 num text-15 ${DIR_TEXT[dir]}`}>{changeLine(chg, pct, decimals, kr ? '원' : '달러')}</p>}
      <p className="m-0 text-13 text-ink-3">
        어제보다{basis?.asOf && <> · <AsOfBadge {...basis} /></>}{info.mkLabel && <> · {info.mkLabel}</>}
      </p>
      {/* 기준 시각은 머리 한 곳 — 거래대금 · 거래량 시각이 머리 배지와 같은 글자면 다시 적지 않는다 */}
      {(amt != null || vol) && (
        <p className="m-0 text-13 text-ink-3">
          {amt != null && <>거래대금 <span className="num">{amt >= 1e12 ? `${fmtNumber(amt / 1e12, 2)}조` : `${fmtNumber(amt / 1e8, 0)}억`}</span>{row!.amountAt && !sameAsHead(row!.amountAt) && <> <AsOfBadge asOf={row!.amountAt.asOf} state={row!.amountAt.state} liveUntil={row!.amountAt.liveUntil} /></>}</>}
          {amt != null && vol && ' · '}
          {vol && <>거래량 <span className="num">{fmtShares(vol.value)}</span>
            {vol.at ? !sameAsHead(vol.at) && <> <AsOfBadge asOf={vol.at.asOf} state={vol.at.state} liveUntil={vol.at.liveUntil} /></> : vol.fromChart && fromRow && chart && !sameAsHead(chartBasis(chart)) && <> <AsOfBadge {...chartBasis(chart)} /></>}</>}
        </p>
      )}
      {r52 && <div className="mt-2"><Range52 low={r52.low} high={r52.high} value={price} decimals={decimals} /></div>}
    </header>
  )

  /* 왜 움직였나 — 규칙이 고른 재료(지수 · 공시 · 기사 · 52주)로 쓴 추정 한 줄. 근거 칩은 원문으로(주소가 없으면 글자만). 근거 0 이면 칸이 없다 */
  const whyPanel = why && (
    <Panel title="왜 움직였나" source={<>추정{why.hm && <> · <span className="num">{why.hm}</span> 작성</>}</>}>
      <p className="m-0 text-13 text-ink-1">{why.line}</p>
      <ul aria-label="근거" className="m-0 mt-2 p-0 list-none flex flex-wrap gap-1.5">
        {why.refs.map((r, i) => {
          const body = <>{r.kind && <span className="shrink-0 whitespace-nowrap text-ink-3">{r.kind}</span>}{r.label}</>
          return <li key={i}>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer" className={`${CHIP} no-underline hover:text-ink-1`}>{body}</a> : <span className={CHIP}>{body}</span>}</li>
        })}
      </ul>
    </Panel>
  )
  /* D7: 수급 · 왜 움직였나 자료가 둘 다 이 종목에 없으면 한 줄로 알린다(칸을 말없이 숨기지 않는다) */
  const noData = !why && !(f && f.investor.length > 0) && (
    <p className="m-0 text-13 text-ink-3">수집 대상이 아닌 종목입니다 — 시세 · 차트 · 알림은 그대로 됩니다</p>
  )

  /* 투자 지표 — 이름을 누르면 뜻 · 쉬운 풀이 · 지금 값 시트. 행이 없으면 「아직 모으지 않은 종목」 한 줄 */
  const fundPanel = (
    <Panel title="투자 지표" source={fundaBasis(fRow, kr) ?? undefined}>
      {metrics.length ? (
        <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-2">
          {metrics.map(m => (
            <div key={m.id} className="min-w-0 flex items-baseline justify-between gap-2">
              <dt><button type="button" onClick={() => setGloss(m.id)} className="p-0 border-0 bg-transparent cursor-pointer text-13 text-ink-3 underline decoration-faint underline-offset-4 hover:text-ink-1">{m.label}</button></dt>
              <dd className="m-0 num text-15 text-ink-1 text-right">{m.value}</dd>
            </div>
          ))}
        </dl>
      ) : <p className="m-0 text-13 text-ink-3">{funda === null ? '투자 지표를 불러오는 중이에요' : '아직 투자 지표를 모으지 않은 종목이에요. 시가총액 · 거래대금 상위 종목부터 모아요.'}</p>}
    </Panel>
  )

  const bell = <BellPanel id={id} name={name} what="이 종목이" cur={price} unit={kr ? '원' : '달러'} />

  const eventsPanel = info.events.length > 0 && (
    <Panel title="이 종목 공시" source="OpenDART" asOf={info.eventsAt?.asOf} state={info.eventsAt?.state}>
      <ul className="m-0 p-0 list-none">
        {info.events.map((e, i) => (
          <li key={`${e.rcpNo ?? e.date}-${i}`} className="py-1.5 border-b border-line last:border-b-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-13">
              <Pill tone="o">{CORP_KIND[e.kind ?? ''] ?? '공시'}</Pill>
              <span className="num text-13 text-ink-3">{shortDate(e.date)}</span>
              {e.title && <span className="text-ink-1">{e.title}</span>}
            </div>
            {(e.detail || e.rcpNo) && (
              <p className="m-0 mt-0.5 text-13 text-ink-3 [overflow-wrap:anywhere]">
                {e.detail}{e.detail && e.rcpNo ? ' · ' : ''}
                {e.rcpNo && <a href={dartUrl(e.rcpNo)} target="_blank" rel="noopener noreferrer" className="text-ink-2 hover:text-ink-1">원문</a>}
              </p>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  )

  const flowPanel = f && f.investor.length > 0 && (
    <Panel title="수급" unit={`주 · 최근 ${f.investor.length}거래일 합`} asOf={flowLast} state={info.flowState}>
      <DivergingBars label={`${name} 투자자 순매수`} bars={[{ key: 'f', label: '외국인', value: sum('foreign') }, { key: 'i', label: '기관', value: sum('inst') }, { key: 'r', label: '개인', value: sum('retail') }]} />
      <dl className="m-0 mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-13">
        {EXTRA.map(({ key, label }) => {
          const d = f.flowDates?.[key]
          return (
            <Fragment key={key}>
              <dt className="text-ink-3">{label}</dt>
              <dd className="m-0 text-right num text-ink-1">
                {f[key] == null ? '—' : `${key === 'program' && f[key]! > 0 ? '+' : ''}${fmtNumber(f[key])}주`}
                {d && <span className="ml-1 text-12 text-ink-3">{shortDate(d)}</span>}
              </dd>
            </Fragment>
          )
        })}
      </dl>
    </Panel>
  )

  const merPanel = (
    <Panel title="메르 언급" source="메르 블로그 최근 글">
      {!posts ? (
        mer === 'fail' ? <p className="m-0 text-13 text-ink-3">메르 글을 받지 못했습니다.</p>
          : mer === 'want' ? <p className="m-0 text-13 text-ink-3">메르 글 찾는 중</p>
            : <button type="button" className={BTN2} onClick={() => setMer('want')}>메르 글 찾기</button>
      ) : !mentions.length ? <p className="m-0 text-13 text-ink-3">최근 메르 글에 이 종목 이야기가 없습니다.</p> : (
      <ul className="m-0 p-0 list-none">
        {mentions.map(m => (
          <li key={`${m.title}-${m.date}`} className="py-1.5 border-b border-line last:border-b-0">
            {m.href ? <a href={m.href} target="_blank" rel="noopener noreferrer" className="block text-13 text-ink-1 no-underline hover:underline [overflow-wrap:anywhere]">{m.title}</a>
              : <span className="block text-13 text-ink-1 [overflow-wrap:anywhere]">{m.title}</span>}
            {m.date && <span className="num text-12 text-ink-3">{shortDate(m.date)}</span>}
            {m.snip && <p className="m-0 mt-0.5 text-13 text-ink-2 [overflow-wrap:anywhere]">{m.snip[0]}<b className="text-ink-1">{m.snip[1]}</b>{m.snip[2]}</p>}
          </li>
        ))}
      </ul>
      )}
    </Panel>
  )

  /* 뉴스 3 — 수집기가 이 종목 이름을 단 기사(종목별 기사 + 칩이 이 종목인 주제 기사) */
  const newsPanel = (
    <Panel title="뉴스">
      {arts.length ? <NewsFeed items={arts} names={news?.names} name={`${name} 뉴스`} more={false} />
        : <p className="m-0 text-13 text-ink-3">{news ? '오늘은 이 종목 이름이 든 기사가 없어요' : '뉴스를 불러오는 중이에요'}</p>}
    </Panel>
  )

  const related = <Related title="함께 볼 것" items={info.related} cmp="" onCmp={() => {}} canOverlay={false} />
  const chartPanel = <StockChartPanel id={id} name={name} kr={kr} decimals={decimals} chart={chart} />
  const glossSheet = <GlossSheet id={gloss} onClose={() => setGloss(null)} now={fNow} />

  if (!pc) {
    return (
      <div className="flex flex-col gap-4">
        {head}
        <TopTabs label="종목 화면" options={TABS} value={tab} onChange={setTab} />
        {tab === 'chart' ? <>{chartPanel}{bell}</> : <>{whyPanel}{noData}{fundPanel}{eventsPanel}{flowPanel}{merPanel}{newsPanel}{related}</>}
        {glossSheet}
      </div>
    )
  }

  // PC 아래 탭 — 자료가 있는 칸만(공시 · 수급은 없을 수 있다)
  const lows: { key: Lower; label: string; el: ReactNode }[] = [
    ...(eventsPanel ? [{ key: 'events' as const, label: '공시', el: eventsPanel }] : []),
    ...(flowPanel ? [{ key: 'flows' as const, label: '수급', el: flowPanel }] : []),
    { key: 'mer', label: '메르 언급', el: merPanel },
    { key: 'news', label: '뉴스', el: newsPanel },
  ]
  const lowCur = lows.find(l => l.key === lower) ?? lows[0]
  return (
    <div className="grid grid-cols-12 gap-4 items-start">
      <div className="col-span-4 sticky top-4 max-h-[calc(100dvh-2rem)] overflow-y-auto flex flex-col gap-4">
        <div className="ecom-card bg-card rounded-card p-5">{head}</div>
        {whyPanel}{noData}{fundPanel}{bell}
      </div>
      <div className="col-span-8 min-w-0 flex flex-col gap-4">
        {chartPanel}
        <div className="flex flex-col gap-2">
          <TopTabs label="종목 정보" options={lows.map(({ key, label }) => ({ key, label }))} value={lowCur.key} onChange={setLower} />
          {lowCur.el}
        </div>
        {related}
      </div>
      {glossSheet}
    </div>
  )
}

const TABS = [{ key: 'chart', label: '차트' }, { key: 'info', label: '종목정보' }] as const
type Lower = 'events' | 'flows' | 'mer' | 'news'
const PC_Q = '(min-width: 61.25rem)'   // app.css --breakpoint-pc 와 같은 값
const pcSub = (f: () => void) => { const m = matchMedia(PC_Q); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }
/** PC 배치인지(폭 980 이상) — 폰은 위 탭 2, PC 는 왼쪽 머리 카드 + 가운데 차트로 칸 차례가 달라 CSS 만으로 못 나눈다. */
function useIsPc() {
  return useSyncExternalStore(pcSub, () => matchMedia(PC_Q).matches, () => false)
}
