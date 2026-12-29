// 종목 상세 /i/<코드> (C9 · 구조 개편 과제 2 · 3 · 판 2 과제 8 · 9) — 국내 6자리 · 미국 티커.
// 머리: 「005930 · 코스피 · 거래대금 2위」 / 이름 · 별 / 지금 값 / 「▲4,000원 (1.72%)」 / 「어제보다 · 기준 시각 · 장 상태」(기준 시각은 여기 한 곳) / 52주 막대.
// 폰(네이버 짜임): 머리(코드 · 시장 / 이름 / 가격 / 등락 / 시각 · 장 상태, 오른쪽 위에 알림 종 + 별) → 차트(캔들 · 기간 알약 · 전체 화면) →
//     밑줄 하위 탭 종합 · 뉴스 · 공시 · 수급 · 메르(주소 t = news · disc · flow · mer, 옛 t=chart · t=info 는 종합 — info 는 투자 지표로 내려간다).
//     종합 = 왜 움직였나(AI 상자) · 시세 · 투자 지표 · 알림 · 공시 3 · 뉴스 3 · 함께 볼 것. 아래 고정 줄은 없다.
// PC(목업 p02, components/shell/PcSplit): 왼쪽 고정 칸 340(머리 · 왜 움직였나 · 시세 정보 · 투자 지표 · 알림) / 오른쪽 폴더 탭(차트 시세 · 수급 · 뉴스 · 공시 · 메르 = 주소 t) + 흰 카드.
// 이름 · 값은 묶음 행(lib/bundle.ts loadStocks)이 먼저, 없거나 일봉보다 오래면 일봉 끝값. 등락폭은 전일 종가(묶음 행 → 같은 날 일봉, lib/detail.ts headPrev)로만.
// 묶음을 다시 읽으면(rev) 묶음 쪽 값만 다시 찾는다(일봉은 그대로).
// 투자 지표 = 수집기 fundamentals.json(lib/fundamentals.ts — PER · PBR · 배당수익률 · 시가총액은 지금 값으로 계산). 이름을 누르면 용어 설명 시트(lib/glossary.ts).
// (옛 D14 「캔들 · 보조지표 · 펀더멘털은 두지 않는다」는 판 2 사용자 결정으로 바뀌었다 — 2026-12-03)
import { useEffect, useMemo, useState } from 'react'
import { BellPlus, ChevronRight } from 'lucide-react'
import { useIsPc } from '../../lib/useIsPc'
import { loadBundle, loadHome, loadIndicator, loadRegistry, loadStocks, useBundleRev, type MarketState, type NewsBundle, type RegRow, type StripItem } from '../../lib/bundle'
import { changeLine, headChange, headPrev, headVolume, isKrStock, listedRows, merMentions, merNames, rankNeighbors, reasonOf, regularClose, usName, type Post, type ListedBundle, type Reason, type StockRow } from '../../lib/detail'
import { changeDir, fmtNumber, fmtPct, fmtShares, range52, shortDate } from '../../lib/format'
import { kstDay } from '../../lib/personal/calc'
import { loadRootJson } from '../../lib/personal/data'
import { chartBasis, INDEX_NAME, indexSymbol, isNoSuch, stockSeries, type StockChart } from '../../lib/personal/quotes'
import { useWatch } from '../../lib/watch'
import { fundaBasis, fundaRow, invMetrics, type Funda } from '../../lib/fundamentals'
import { watchArticles } from '../../lib/newsView'
import { useViewParam } from '../../lib/useViewParam'
import { range52Ohlc, returnSince, spanCut, upTo } from '../../lib/ta'
import { AiBox, AsOfBadge, Card, KeyValueGrid, LiveDot, NumBlock, TopTabs } from '../ui'
import { Range52 } from '../charts'
import { Panel, WatchStar } from '../panels'
import { BellPanel, NotFound, Related } from './parts'
import { BTN2 } from '../personal/bits'
import { BellSheet } from '../personal/BellSheet'
import { StockAlertSheet } from '../personal/StockAlertSheet'
import { NewsFeed } from '../news/NewsFeed'
import StockChartPanel from './StockChartPanel'
import StockFlows from './StockFlows'
import PcSplit from '../shell/PcSplit'
import { GlossSheet } from './Gloss'

/** 수급 묶음의 종목 한 칸(시장 › 수급 「종목별」과 같은 원천). 단위는 주. flowDates = 공매도 · 대차 · 프로그램 값의 마지막 날. */
type StockFlow = {
  investor: (string | number | null)[][]
  shortVol?: number | null; lending?: number | null; program?: number | null
  flowDates?: Partial<Record<Extra, string | null>>
}
type FlowsBundle = { views?: { stocks?: { state?: string; columns?: string[]; items?: Record<string, StockFlow> } } }
type Extra = 'shortVol' | 'lending' | 'program'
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
  rank?: number; reason: Reason | null; events: CorpEvent[]; /** 받지 못한 묶음(없는 것과 나눈다) */ homeFail?: boolean; domFail?: boolean; eventsAt?: { asOf?: string | null; state?: string }; mkLabel?: string
}

export default function StockDetail({ id }: { id: string }) {
  const kr = isKrStock(id)
  const watch = useWatch()
  const rev = useBundleRev()
  const [info, setInfo] = useState<Info | null>(null)
  const [chart, setChart] = useState<StockChart | null | undefined>(undefined)   // undefined = 받는 중 · null = 못 받음
  const [idx1, setIdx1] = useState<StockChart | null | undefined>(undefined)   // 같은 시장 지수 1년(지수 대비)
  const [posts, setPosts] = useState<Post[] | null>(null)
  // merblog.json(1.5MB)은 단추를 눌렀을 때만 받는다 — 칸이 보일 때 받기는 PC · 모바일 모두 첫 그림에 칸이 들어와(일봉이 오기 전) 첫 열기마다 받았다
  const [mer, setMer] = useState<'idle' | 'want' | 'fail'>('idle')
  const [funda, setFunda] = useState<Funda | null>(null)
  const [news, setNews] = useState<NewsBundle | null>(null)
  const [fail, setFail] = useState<{ funda?: boolean; news?: boolean }>({})
  const [tries, setTries] = useState(0)   // 「다시 시도」를 누른 수
  const [listed, setListed] = useState<string | null | undefined>(undefined)   // 상장 종목 목록의 이름(묶음 행이 없는 국내 종목만 찾는다) · null = 목록에 없음
  const [tab, setTab] = useViewParam<Tab>('t', 'chart', ['chart', 'info', 'news', 'disc', 'flow', 'mer'])
  const [sheet, setSheet] = useState<'' | 'stock' | 'raw'>('')
  const [gloss, setGloss] = useState<string | null>(null)
  const pc = useIsPc()
  const [held] = useState(() => watch.has(id))   // 담아 둔 채 연 종목은 별을 꺼도 화면을 바꾸지 않는다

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
        events, homeFail: !home, domFail: !ce, eventsAt: ce ? { asOf: ce.asOf, state: ce.state } : undefined, mkLabel: kr ? mk?.label : mk?.us?.label,
      })
    })().catch(() => { if (live) setInfo(i => i ?? { related: [], reason: null, events: [], homeFail: true, domFail: true }) })   // 다시 읽기 실패는 그린 것을 그대로 둔다
    return () => { live = false }
  }, [id, kr, rev, tries])
  useEffect(() => {
    let live = true
    stockSeries(id, kr).then(s => { if (live) setChart(s) }, () => { if (live) setChart(null) })
    return () => { live = false }
  }, [id, kr, tries])
  const noRow = kr && !!info && !info.row
  useEffect(() => {
    if (!noRow) return
    let live = true
    loadBundle<ListedBundle>('stocks-kr').then(b => { if (live) setListed(listedRows(b).find(r => r.code === id)?.name ?? null) }, () => { if (live) setListed(null) })
    return () => { live = false }
  }, [noRow, id, tries])
  const idxSym = indexSymbol(kr, chart?.sym)
  const hasChart = !!chart
  useEffect(() => {
    if (!hasChart) return
    let live = true
    stockSeries(idxSym, false).then(s => { if (live) setIdx1(s) }, () => { if (live) setIdx1(null) })
    return () => { live = false }
  }, [hasChart, idxSym])
  useEffect(() => {
    let live = true
    loadRootJson<Funda>('fundamentals.json').then(f => { if (live) { setFunda(f); setFail(x => ({ ...x, funda: false })) } }, () => { if (live) setFail(x => ({ ...x, funda: true })) })
    loadBundle<NewsBundle>('news').then(b => { if (live) { setNews(b); setFail(x => ({ ...x, news: false })) } }, () => { if (live) setFail(x => ({ ...x, news: true })) })
    return () => { live = false }
  }, [rev, tries])
  useEffect(() => {
    if (mer !== 'want' || posts) return
    let live = true
    loadRootJson<{ posts?: Post[] }>('merblog.json').then(m => { if (live) setPosts(m.posts ?? []) }, () => { if (live) setMer('fail') })
    return () => { live = false }
  }, [mer, posts])

  // 옛 주소 t=info: 종합을 켠 채 투자 지표 구역으로 내린다(머리 밑으로 숨지 않게 scroll-mt)
  const ready = !!info && (!!funda || !!fail.funda) && chart !== undefined && (!chart || idx1 !== undefined)   // 투자 지표와 그 위 칸이 다 그려진 뒤에 내린다(늦게 온 칸이 밀지 않게)
  useEffect(() => {
    if (tab === 'info' && ready && !pc) requestAnimationFrame(() => document.getElementById('stock-invest')?.scrollIntoView({ block: 'start' }))
  }, [tab, ready, pc])

  const row = info?.row
  const name = (kr ? undefined : usName(id)) ?? row?.name ?? (kr ? listed ?? id : chart?.name ?? id)
  const mentions = useMemo(() => (posts ? merMentions(posts, merNames(kr, id, kr ? row?.name : row?.name ?? chart?.name, row?.short)) : []), [posts, kr, row, chart?.name, id])
  if (!info) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  // 어디에도 없는 코드 — 빈 칸만 늘어놓지 않고 검색을 연다. 시세를 잠깐 못 받은 것, 상장 목록이나 한글 이름표에 있는 것, 담아 둔 종목은 그대로 그린다
  const unknown = !row && chart === null && isNoSuch(id) && !usName(id) && !held && !watch.has(id)
  if (unknown && kr && listed === undefined) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  if (unknown && !listed) return <NotFound id={id} what="종목" />

  // 지금 값: 묶음 행이 있으면 그것(화면 다른 곳과 같은 값), 없으면 일봉 끝값.
  // 일봉이 있는데 행에 기준 시각이 없거나 행 날짜가 일봉 마지막 체결 날짜보다 앞이면(이어 쓴 지난 목록) 일봉 쪽. 행 기준 시각은 묶음 보기의 asOf(상승 · 하락 · ETF 포함).
  // 등락: 묶음 행은 등락률, 원 단위 등락폭은 전일 종가가 있을 때만(headPrev — 등락률로 거꾸로 구하지 않는다).
  const decimals = kr ? 0 : 2
  const chartDay = chart?.asOf ? kstDay(new Date(chart.asOf)) : null
  const fromRow = row?.price != null && !(chart && (!row.asOf || (chartDay != null && row.asOf.slice(0, 10) < chartDay)))
  // 장 마감 뒤: 큰 숫자 = 정규장 종가, 묶음 행의 시간외(넥스트레이드) 값은 한 줄 아래 「시간외」(결정 1, lib/detail.ts regularClose)
  const rc = kr && fromRow ? regularClose(row, chart) : null
  const price = rc ? rc.price : fromRow ? row!.price : chart?.price ?? null
  const prevClose = rc ? rc.prev : headPrev(row, fromRow, chart)
  const { chg, pct } = headChange(price, prevClose, rc ? rc.pct : fromRow ? row!.chgPct : null)
  const dir = chg != null ? changeDir(chg, decimals) : changeDir(pct, 2)
  const basis = rc ? { asOf: rc.day, state: 'prev' } : fromRow ? { asOf: row!.asOf, state: row!.state, liveUntil: row!.liveUntil } : chart ? chartBasis(chart) : null
  const afterLine = rc && (
    <p className="m-0 mt-1 flex flex-wrap items-center gap-x-1.5 text-13 leading-[18px]">
      <span className="inline-flex items-center h-5 px-1.5 rounded-badge bg-fill text-12 font-bold text-ink-2">시간외</span>
      <span className="num text-ink-1">{fmtNumber(rc.after, decimals)}원</span>
      <span className={`num ${changeDir(rc.vsClose, 2) === 'up' ? 'text-up' : changeDir(rc.vsClose, 2) === 'down' ? 'text-down' : 'text-ink-2'}`}>종가보다 {fmtPct(rc.vsClose)}</span>
    </p>
  )
  const market = row?.market ? MARKET_KO[row.market] ?? row.market : kr ? '국내' : '미국'
  const vol = headVolume(row, fromRow, chart?.vol)   // 묶음 행에 없으면 머리 값과 같은 날의 일봉 거래량
  const amt = fromRow && row?.amount != null ? row.amount : null
  const why = info.reason

  const f = info.flow
  const col = (k: string) => (info.columns ?? ['date', 'foreign', 'inst', 'retail', 'fholdRate']).indexOf(k)

  const r52 = range52Ohlc(chart?.ohlc) ?? range52(chart?.pts)   // 캔들이 있으면 장중 고가 · 저가(차트 「최고 · 최저」와 같은 잣대)
  const fRow = fundaRow(funda, id, kr)
  const fi = col('fholdRate')
  const fhold = f?.investor.length && fi >= 0 ? (f.investor[f.investor.length - 1][fi] as number | null) : null
  const metrics = invMetrics(fRow, price, kr, fhold)
  const fNow = Object.fromEntries(metrics.map(m => [m.id, m.value]))

  /* 폰: 왜 움직였나 = AI 상자(근거 칩은 아래에 그대로) */
  const whyBox = why && (
    <div className="max-pc:-mx-5 max-pc:px-(--pad-x) pt-4 pb-4 bg-card">
      <AiBox label="왜 움직였나" time={<>추정{why.hm && <> <span className="num">{why.hm}</span></>}</>}>{why.line}</AiBox>
      {why.refs.length > 0 && (
        <ul aria-label="근거" className="m-0 mt-2 p-0 list-none flex flex-wrap gap-1.5">
          {why.refs.map((r, i) => {
            const body = <>{r.kind && <span className="shrink-0 whitespace-nowrap text-ink-3">{r.kind}</span>}{r.label}</>
            return <li key={i}>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer" className={`${CHIP} no-underline hover:text-ink-1`}>{body}</a> : <span className={CHIP}>{body}</span>}</li>
          })}
        </ul>
      )}
    </div>
  )
  /* 머리 요약(차트 위): 52주 자리 + 같은 시장 지수와의 수익률 차이. 자료가 없는 칸은 그리지 않는다 */
  const gaps = !chart?.pts.length || !idx1?.pts.length ? [] : ([['3m', '3개월'], ['1y', '1년']] as const).flatMap(([k, label]) => {
    const last = chart.pts[chart.pts.length - 1][0].slice(0, 10), cut = spanCut(last, k)
    const a = returnSince(chart.pts, cut), b = returnSince(upTo(idx1.pts, last), cut)
    return a == null || b == null ? [] : [{ k, label, gap: a - b }]
  })
  const facts = (r52 || gaps.length > 0) && (
    <div className="flex flex-col gap-2.5">
      {r52 && <Range52 low={r52.low} high={r52.high} value={price} decimals={decimals} />}
      {gaps.length > 0 && (
        <p className="m-0 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-13 text-ink-3">
          <span>{INDEX_NAME[idxSym]} 대비</span>
          {gaps.map(x => <span key={x.k}>{x.label} <span className={`num font-bold ${changeDir(x.gap, 1) === 'up' ? 'text-up' : changeDir(x.gap, 1) === 'down' ? 'text-down' : 'text-ink-2'}`}>{x.gap > 0 ? '+' : ''}{fmtNumber(x.gap, 1)}%p</span></span>)}
        </p>
      )}
    </div>
  )

  const newsAll = watchArticles(news, [id])
  const eventsAll = info.events.length > 0
  /* 이 종목에 없는 자료는 구역과 탭을 숨기고 맨 아래 한 줄로 알린다. 받는 중이거나 받지 못한 것은 없다고 하지 않는다 */
  // 수급: 국내 종목은 묶음에 없어도 탭을 열 때 받아 온다(StockFlows). 수급 · 공시는 국내 종목만 모은다
  const has = { why: !!why, invest: metrics.length > 0, disc: eventsAll, news: newsAll.length > 0 }
  const none = { why: !has.why && !info.homeFail, invest: !has.invest && !!funda, disc: !has.disc && !info.domFail, news: !has.news && !!news }
  const missing = [none.why && '왜 움직였나', none.invest && '투자 지표', kr && none.disc && '공시', none.news && '뉴스'].filter(Boolean)
  const failed = [chart === null && !isNoSuch(id) && '시세 흐름', info.homeFail && '왜 움직였나', !funda && fail.funda && '투자 지표', kr && info.domFail && !has.disc && '공시', !news && fail.news && '뉴스'].filter(Boolean)
  const retry = () => { if (chart === null) setChart(undefined); setFail({}); setTries(n => n + 1) }
  const missLine = (missing.length > 0 || !kr || failed.length > 0) && (
    <div className="flex flex-col items-start gap-1.5 text-13 text-ink-3">
      {missing.length > 0 && <p className="m-0">이 종목은 자료가 없습니다: {missing.join(', ')}</p>}
      {!kr && <p className="m-0">수급과 공시는 국내 종목만 볼 수 있습니다.</p>}
      {failed.length > 0 && <>
        <p className="m-0">불러오지 못했습니다: {failed.join(', ')}</p>
        <button type="button" onClick={retry} className={BTN2}>다시 시도</button>
      </>}
    </div>
  )
  const discNone = !kr ? '공시는 국내 종목만 볼 수 있습니다' : info.domFail ? '공시를 불러오지 못했습니다' : '이 종목은 모아 둔 공시가 없습니다'
  /** 자료가 없다고 확인된 탭만 숨긴다. 주소로 바로 연 탭은 자료가 없어도 남긴다(안내 한 줄을 그린다). */
  const tabsOf = (all: typeof SUBTABS, cur: Tab) => all.filter(o => o.key === cur || (o.key === 'news' ? !none.news : o.key === 'disc' ? kr && !none.disc : o.key === 'flow' ? kr : true))

  /* 투자 지표 — 이름을 누르면 뜻 · 쉬운 풀이 · 지금 값 시트. 행이 없으면 구역을 숨긴다 */
  const fundPanel = has.invest && (
    <Panel id="stock-invest" title="투자 지표" source={fundaBasis(fRow, kr) ?? undefined} className="scroll-mt-[calc(var(--sticky-top)+46px)]">
        <KeyValueGrid label="투자 지표" rows={metrics.map(m => ({
          key: m.id,
          label: <button type="button" onClick={() => setGloss(m.id)} className="p-0 border-0 bg-transparent cursor-pointer text-14 text-ink-3 underline decoration-faint underline-offset-4 hover:text-ink-1">{m.label}</button>,
          value: m.value,
        }))} />
    </Panel>
  )

  /* 시세 — 머리 줄 꾸밈(거래대금 순위 · 거래대금 · 거래량)을 2열 정보 칸으로 */
  const priceRows = [
    ...(info.rank != null ? [{ key: 'rank', label: '거래대금 순위', value: <><span className="num">{info.rank}</span>위</> }] : []),
    ...(amt != null ? [{ key: 'amt', label: '거래대금', value: amt >= 1e12 ? `${fmtNumber(amt / 1e12, 2)}조` : `${fmtNumber(amt / 1e8, 0)}억` }] : []),
    ...(vol ? [{ key: 'vol', label: '거래량', value: fmtShares(vol.value) }] : []),
  ]
  const priceInfo = priceRows.length > 0 && (
    <Panel title="시세">
      <KeyValueGrid label="시세" rows={priceRows} />
    </Panel>
  )

  const bell = <BellPanel id={id} name={name} what="이 종목이" cur={price} unit={kr ? '원' : '달러'} />

  const eventsListOf = (limit?: number) => (
      <ul className="m-0 p-0 list-none">
        {info.events.slice(0, limit).map((e, i) => (
          <li key={`${e.rcpNo ?? e.date}-${i}`} className="flex items-start gap-3 py-3 border-b border-line last:border-b-0">
            <span className="shrink-0 mt-0.5 inline-flex items-center h-6 px-2 rounded-badge bg-band text-12 font-semibold text-ink-2">{CORP_KIND[e.kind ?? ''] ?? '공시'}</span>
            <div className="min-w-0 flex-1">
              <p className="m-0 text-16 font-medium leading-[22px] text-ink-1 [overflow-wrap:anywhere]">{e.title ?? e.detail ?? '공시'}</p>
              <p className="m-0 mt-0.5 text-13 text-ink-3 [overflow-wrap:anywhere]">
                <span className="num">{shortDate(e.date)}</span>{e.title && e.detail ? `, ${e.detail}` : ''}
                {e.rcpNo && <>{', '}<a href={dartUrl(e.rcpNo)} target="_blank" rel="noopener noreferrer" className="text-ink-2 hover:text-ink-1">원문</a></>}
              </p>
            </div>
          </li>
        ))}
      </ul>
  )
  const eventsEl = (limit?: number, flush?: boolean) => (
    <Panel flush={flush} title="이 종목 공시" source="OpenDART" asOf={info.eventsAt?.asOf} state={info.eventsAt?.state}>
      {eventsListOf(limit)}
    </Panel>
  )

  const merEl = (flush?: boolean) => (
    <Panel flush={flush} title="메르 언급" source="메르 블로그 최근 글">
      {!posts ? (
        mer === 'fail' ? <p className="m-0 text-13 text-ink-3">메르 글을 받지 못했어요.</p>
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

  /* 뉴스 — 수집기가 이 종목 이름을 단 기사(종목별 기사 + 칩이 이 종목인 주제 기사). 종합은 3건, 뉴스 탭은 전부 */
  const newsEl = (limit: number, flush?: boolean) => (
    <Panel flush={flush} title="뉴스">
      {newsAll.length ? <NewsFeed items={newsAll.slice(0, limit)} names={news?.names} name={`${name} 뉴스`} more={false} />
        : <p className="m-0 text-13 text-ink-3">{news ? '오늘은 이 종목 이름이 든 기사가 없습니다' : fail.news ? '뉴스를 불러오지 못했습니다' : '뉴스를 불러오는 중이에요'}</p>}
    </Panel>
  )

  const related = <Related title="함께 볼 것" items={info.related} cmp="" onCmp={() => {}} canOverlay={false} />
  const chartBare = <StockChartPanel id={id} name={name} kr={kr} decimals={decimals} chart={chart} idx1={idx1} bare />
  const glossSheet = <GlossSheet id={gloss} onClose={() => setGloss(null)} now={fNow} />

  if (!pc) {
    const more = (to: Tab, label: string) => (
      <button type="button" onClick={() => setTab(to)}
        className="w-full inline-flex items-center justify-center gap-1 h-(--h-more) mt-2 px-4 border-0 rounded-btn bg-band cursor-pointer text-17 font-medium text-ink-1 hover:bg-line">
        {label}<ChevronRight size={18} aria-hidden className="text-ink-3" />
      </button>
    )
    const nothing = (text: string) => <Panel title="안내" flush><p className="m-0 text-13 text-ink-3">{text}</p></Panel>
    const sub: Tab = tab === 'info' ? 'chart' : tab
    const body = sub === 'chart' ? (
      <>
        {whyBox}{priceInfo}
        {fundPanel}
        {bell}
        {eventsAll && <Panel title="이 종목 공시" source="OpenDART" asOf={info.eventsAt?.asOf} state={info.eventsAt?.state}>
          {eventsListOf(3)}{more('disc', '공시 더 보기')}
        </Panel>}
        {has.news && <Panel title="뉴스">
          <NewsFeed items={newsAll.slice(0, 3)} names={news?.names} name={`${name} 뉴스`} more={false} />
          {newsAll.length > 3 && more('news', '뉴스 더 보기')}
        </Panel>}
        {related}
        {missLine && <div className="py-4">{missLine}</div>}
      </>
    ) : sub === 'news' ? newsEl(30, true)
      : sub === 'disc' ? (eventsAll ? eventsEl(undefined, true) : nothing(discNone))
        : sub === 'flow' ? <StockFlows code={id} kr={kr} flow={info.flow} columns={info.columns} state={info.flowState} flush />
          : merEl(true)
    const up = dir === 'up' ? 'text-up' : dir === 'down' ? 'text-down' : 'text-ink-2'
    return (
      <div className="flex flex-col max-pc:overflow-x-clip max-pc:[overflow-clip-margin:20px]">
        <Card top className="max-pc:pt-4">
          <header>
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="m-0 text-12 leading-[18px] text-ink-2"><span className="num">{id}</span> {market}</p>
                <h1 className="m-0 mt-0.5 text-20 leading-[26px] tracking-[-0.5px] font-bold text-ink-1 [overflow-wrap:anywhere]">{name}</h1>
              </div>
              <button type="button" onClick={() => setSheet('stock')} aria-label={`${name} 알림 설정`} title="알림 설정"
                className="size-10 -mt-1 shrink-0 inline-flex items-center justify-center border-0 bg-transparent text-ink-1 cursor-pointer"><BellPlus size={24} aria-hidden /></button>
              <WatchStar on={watch.has(id)} onToggle={() => watch.toggle(id)} label={name} size={24} className="-mt-1 w-8! justify-end" />
            </div>
            <div className="mt-1"><NumBlock value={price} decimals={decimals} size="L" unit={kr ? '원' : undefined} /></div>
            {price != null && <p className={`m-0 mt-0.5 num text-16 font-medium leading-[22px] ${up}`}>{changeLine(chg, pct, decimals, kr ? '원' : '달러')}</p>}
            {afterLine}
            <p className="m-0 mt-2 flex flex-wrap items-center gap-x-1.5 text-12 leading-[18px] text-ink-3">
              {basis?.asOf && <AsOfBadge {...basis} size={12} />}
              {info.mkLabel && <span className="inline-flex items-center gap-1"><LiveDot on={info.mkLabel.includes('중') || info.mkLabel.includes('정규')} />{info.mkLabel}</span>}
            </p>
          </header>
          {facts && <div className="mt-3">{facts}</div>}
          <div className="mt-4">{chartBare}</div>
        </Card>
        <div className="sticky top-(--sticky-top) z-10 bg-card max-pc:-mx-5 max-pc:px-(--pad-x) motion-safe:transition-[top] motion-safe:duration-200">
          <TopTabs label="종목 화면" options={tabsOf(SUBTABS, sub)} value={sub} onChange={setTab} />
        </div>
        {body}
        {glossSheet}
        <StockAlertSheet open={sheet === 'stock'} onClose={() => setSheet(o => (o === 'stock' ? '' : o))} onRaw={() => setSheet('raw')} id={id} name={name} cur={price} kr={kr} />
        <BellSheet open={sheet === 'raw'} onClose={() => setSheet(o => (o === 'raw' ? '' : o))} id={id} label={name} cur={price} unit={kr ? '원' : '달러'} />
      </div>
    )
  }

  // PC(목업 p02): 바탕 seg, 왼쪽 고정 칸 340(국내 종목 줄 · 시장 배지 · 종+ · 별 / 코드와 시장 / 이름 / 가격 / 등락 / 시각 · 장 상태 /
  //   왜 움직였나 / 시세 정보 / 투자 지표 / 알림) + 오른쪽 폴더 탭(차트 시세 · 수급 · 뉴스 · 공시 · 메르 = 주소 t, 옛 t=info 는 차트 시세) + 흰 카드.
  //   자료 없는 탭도 주소로 열 수 있게 두고 안내 한 줄을 그린다(폰 「안내」와 같은 글).
  const pcSub: Tab = tab === 'info' ? 'chart' : tab
  const pcNothing = (text: string) => <Panel title="안내" flush><p className="m-0 text-13 text-ink-3">{text}</p></Panel>
  const pcBody = pcSub === 'chart' ? <StockChartPanel id={id} name={name} kr={kr} decimals={decimals} chart={chart} idx1={idx1} pc />
    : pcSub === 'news' ? newsEl(30, true)
      : pcSub === 'disc' ? (eventsAll ? eventsEl(undefined, true) : pcNothing(discNone))
        : pcSub === 'flow' ? <StockFlows code={id} kr={kr} flow={info.flow} columns={info.columns} state={info.flowState} flush />
          : merEl(true)
  const pcUp = dir === 'up' ? 'text-up' : dir === 'down' ? 'text-down' : 'text-ink-2'
  const prev = prevClose
  const pcLeft = (
    <>
      <header>
        <p className="m-0 text-13 text-ink-3">{kr ? '국내 종목' : '해외 종목'} / 주식</p>
        <div className="mt-2 flex items-center gap-2">
          <span className="inline-flex items-center h-5 px-1.5 rounded-badge bg-fill text-12 font-bold text-ink-2">{row?.market ?? (kr ? '국내' : '미국')}</span>
          <button type="button" onClick={() => setSheet('stock')} aria-label={`${name} 알림 설정`} title="알림 설정"
            className="ml-auto size-8 inline-flex items-center justify-center border-0 bg-transparent text-ink-1 cursor-pointer"><BellPlus size={22} aria-hidden /></button>
          <WatchStar on={watch.has(id)} onToggle={() => watch.toggle(id)} label={name} size={24} className="-mr-1.5" />
        </div>
        <p className="m-0 mt-1.5 text-12 text-ink-2"><span className="num">{id}</span> {market}</p>
        <h1 className="m-0 text-20 leading-[26px] tracking-[-0.5px] font-bold text-ink-1 [overflow-wrap:anywhere]">{name}</h1>
        <div className="mt-0.5"><NumBlock value={price} decimals={decimals} size="L" unit={kr ? '원' : undefined} /></div>
        {price != null && <p className={`m-0 mt-0.5 num text-16 font-medium leading-[22px] ${pcUp}`}>{changeLine(chg, pct, decimals, kr ? '원' : '달러')}</p>}
        {afterLine}
        <p className="m-0 mt-1 flex flex-wrap items-center gap-x-1.5 text-12 leading-[18px] text-ink-3">
          {basis?.asOf && <AsOfBadge {...basis} size={12} />}
          {info.mkLabel && <span className="inline-flex items-center gap-1"><LiveDot on={info.mkLabel.includes('중') || info.mkLabel.includes('정규')} />{info.mkLabel}</span>}
        </p>
      </header>
      {facts && <div className="mt-3.5">{facts}</div>}
      {why && (
        <div className="mt-3.5">
          <AiBox label="왜 움직였나" time={<>추정{why.hm && <> <span className="num">{why.hm}</span></>}</>}>{why.line}</AiBox>
          {why.refs.length > 0 && (
            <ul aria-label="근거" className="m-0 mt-2 p-0 list-none flex flex-wrap gap-1.5">
              {why.refs.map((r, i) => {
                const body = <>{r.kind && <span className="shrink-0 whitespace-nowrap text-ink-3">{r.kind}</span>}{r.label}</>
                return <li key={i}>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer" className={`${CHIP} no-underline hover:text-ink-1`}>{body}</a> : <span className={CHIP}>{body}</span>}</li>
              })}
            </ul>
          )}
        </div>
      )}
      <h2 className="m-0 mt-4 mb-1 text-15 font-bold text-ink-1">시세</h2>
      <KeyValueGrid label="시세" rows={[{ key: 'prev', label: '전일', value: prev != null ? fmtNumber(prev, decimals) : '—' }, ...priceRows]} />
      {has.invest && <>
      <h2 id="stock-invest" className="m-0 mt-4 mb-1 text-15 font-bold text-ink-1">투자 지표{fundaBasis(fRow, kr) && <span className="ml-1.5 text-12 font-normal text-ink-3">{fundaBasis(fRow, kr)}</span>}</h2>
        <KeyValueGrid label="투자 지표" rows={metrics.map(m => ({
          key: m.id,
          label: <button type="button" onClick={() => setGloss(m.id)} className="p-0 border-0 bg-transparent cursor-pointer text-14 text-ink-3 underline decoration-faint underline-offset-4 hover:text-ink-1">{m.label}</button>,
          value: m.value,
        }))} />
      </>}
      {/* 알림 구역 — 주소 bell=1 로 오면 시트를 연다(BellPanel). 카드 안 여백을 왼쪽 칸 여백에 맞춘다 */}
      <div className="mt-2 -mx-5">{bell}</div>
      {missLine && <div className="mt-3">{missLine}</div>}
    </>
  )
  return (
    <>
      <PcSplit left={pcLeft} flush={pcSub !== 'chart'} after={pcSub === 'chart' ? related : undefined}
        tabs={{ label: '종목 화면', options: tabsOf(PC_TABS, pcSub), value: pcSub, onChange: setTab }}>
        {pcBody}
      </PcSplit>
      {glossSheet}
      <StockAlertSheet open={sheet === 'stock'} onClose={() => setSheet(o => (o === 'stock' ? '' : o))} onRaw={() => setSheet('raw')} id={id} name={name} cur={price} kr={kr} />
      <BellSheet open={sheet === 'raw'} onClose={() => setSheet(o => (o === 'raw' ? '' : o))} id={id} label={name} cur={price} unit={kr ? '원' : '달러'} />
    </>
  )
}

type Tab = 'chart' | 'info' | 'news' | 'disc' | 'flow' | 'mer'
const SUBTABS: readonly { key: Tab; label: string }[] = [{ key: 'chart', label: '종합' }, { key: 'news', label: '뉴스' }, { key: 'disc', label: '공시' }, { key: 'flow', label: '수급' }, { key: 'mer', label: '메르' }]
const PC_TABS: readonly { key: Tab; label: string }[] = [{ key: 'chart', label: '차트 시세' }, { key: 'flow', label: '수급' }, { key: 'news', label: '뉴스' }, { key: 'disc', label: '공시' }, { key: 'mer', label: '메르' }]
