// 시장 화면 공용 조각 — 큰 차트 · 등락 글자 · 수익률 곡선 · 일정 목록 · 격자 칸 · 뉴스.
// 공유 부품(components/ui·charts·panels)은 고치지 않고 그 위에 얹는다.
import { asRead, refLabel } from '../../lib/read'
import { ReadBig, ReadLines } from './read'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { loadBundle, loadIndicator, loadNews, shownUnit, useBundleRev, type MarketState, type NewsBundle, type Sched, type StripItem } from '../../lib/bundle'
import { changeDir, fmtChange, fmtNumber, fmtPct, mdHm, range52, safeHref, scaled, scaledPts, shortDate, slicePeriods, PERIODS, type PeriodKey, type Pt } from '../../lib/format'
import { useViewParam } from '../../lib/useViewParam'
import { useIsPc } from '../../lib/useIsPc'
import { foldId } from '../../lib/fold'
import { countUse } from '../../lib/usage'
import { currentToc, inPageOrder, TOC_LINE } from '../../lib/toc'
import { tuckHead } from '../shell/useHeadHide'
import { CELL, CELL_LINE, CELL_NAME, CELL_SUB, CHIP, CHIP_OFF, CHIP_ON, NumBlock } from '../ui'
import { LineChart, Range52 } from '../charts'
import { More, MORE_BTN, Panel } from '../panels'
import { noFore, spans } from './calc'

/** 자산군 본문이 받는 것: 묶음 하나 + 고른 띠 지표(s). */
export type BodyProps<B> = { b: B; selId: string; setS: (id: string) => void }
/** 시장 묶음 공통 겉모양. views 는 자산군마다 다르다. */
export type MarketBundle = { market?: MarketState; strip: StripItem[]; views?: unknown }

export const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/** 등락 한 칸: 등락률이 있으면 %, 없으면(금리 등) 변화량. */
export function ChangeText({ chg, pct, decimals = 2, suffix = '' }: { chg?: number | null; pct?: number | null; decimals?: number; suffix?: string }) {
  const dir = changeDir(pct ?? chg, pct != null ? 2 : decimals)
  const text = pct != null ? fmtPct(pct) : chg == null ? '—' : `${fmtChange(chg, null, decimals)}${suffix}`
  return <span className={`num text-13 ${DIR_TEXT[dir]}`}>{text}</span>
}

export const Empty = ({ children }: { children: ReactNode }) => <p className="m-0 text-13 text-ink-3">{children}</p>

export function MoreLink({ to, children }: { to: string; children: ReactNode }) {
  return <Link to={to} className="inline-flex items-center text-13 text-ink-2 no-underline hover:text-ink-1">{children}<ChevronRight size={14} aria-hidden /></Link>
}

/** 띠 + 보기 칸을 id 로 합친다. 같은 id 면 뒤 목록 칸(시계열 있음)을 앞 칸(작은 차트·이유) 위에 덮는다. */
export function poolOf(...lists: (StripItem[] | undefined)[]): Map<string, StripItem> {
  const m = new Map<string, StripItem>()
  for (const l of lists) for (const it of l || []) m.set(it.id, { ...m.get(it.id), ...it })
  return m
}

// 칸에 시계열이 없을 때 지표 사전으로 한 번 찾는다(국내 띠의 코스피처럼 다른 묶음에 시계열이 있는 칸). 화면을 옮겨도 다시 받지 않는다.
const borrowed = new Map<string, Promise<Pt[]>>()
function borrow(id: string): Promise<Pt[]> {
  let p = borrowed.get(id)
  if (!p) { p = loadIndicator(id).then(r => r.series ?? [], () => []); borrowed.set(id, p) }
  return p
}

/** 칸의 시계열(원본 단위). 칸에 있으면 그것, 없으면 빌려 온다 — 받는 동안 null. */
function useSeries(item?: StripItem): Pt[] | null {
  const own = item?.series?.length ? item.series : undefined
  const [got, setGot] = useState<Record<string, Pt[]>>({})
  useEffect(() => {
    if (!item || own || item.id in got) return
    const id = item.id
    borrow(id).then(s => setGot(m => ({ ...m, [id]: s })))
  }, [item?.id, own])
  if (!item) return []
  return own ?? got[item.id] ?? null
}

/**
 * 칸 하나를 기간 칩 시계열로(화면 단위). 월별처럼 성긴 시계열의 칩 고르기는 format.ts slicePeriods 가 한다(1년 · 2년 · 전체).
 * 시계열이 없으면 띠의 최근 7거래일(날짜 없음)이라도 1주로.
 */
export function periodsOf(item: StripItem, series: Pt[] | null): Partial<Record<PeriodKey, Pt[]>> {
  if (series?.length) return slicePeriods(scaledPts(series, item.scale))
  if (series && item.spark && item.spark.length >= 2) return { '1w': scaledPts(item.spark.map((x): Pt => ['', x]), item.scale) }
  return {}
}

/**
 * 큰 차트: 고른 칸의 값·등락 + 52주 위치 + 기간 칩 선 차트(기간은 주소 p). 홈 큰 차트와 같은 모양이다.
 * 기간 칩은 일별이면 1주·3달·1년, 월별(거시·부동산)이면 1년·2년(24개월)이다.
 */
export function BigChart({ item: raw, className = '' }: { item?: StripItem; className?: string }) {
  const [p, setP] = useViewParam<PeriodKey>('p', '3m', PERIODS.map(o => o.key))
  // 읽는 값이면 그 시계열(전년비 · 전월비 %)을 그린다 — 지수 선 · 52주 최저 · 최고는 늘 오르는 물가지수엔 뜻이 없다
  const rd = raw?.read && raw.read.main.value != null ? raw.read : undefined
  const item = raw && rd ? asRead(raw) : raw
  const series = useSeries(item)
  const periods = useMemo(() => (item ? periodsOf(item, series) : {}), [item, series])
  if (!item) return <Panel className={className} title="차트"><Empty>고를 지표가 없습니다.</Empty></Panel>
  const v = scaled(item.value, item.scale), c = scaled(item.change, item.scale)
  const r52 = series?.length && !rd ? range52(scaledPts(series, item.scale)) : null
  return (
    <Panel className={className} title={item.short || item.label} asOf={item.asOf} state={item.state} liveUntil={item.liveUntil} srcAt={item.srcAt}
      tools={<MoreLink to={`/i/${item.id}`}>자세히</MoreLink>}>
      <div className="mb-2 flex flex-wrap items-end gap-x-6 gap-y-2">
        {rd ? <span className="flex flex-col gap-1"><ReadBig r={rd} size="L" /><ReadLines r={rd} /></span>
          : <NumBlock value={v} decimals={item.decimals} chg={c} pct={item.changePct} size="L" unit={shownUnit(item)} />}
        {r52 && <div className="w-64 max-w-full"><Range52 low={r52.low} high={r52.high} value={v} decimals={item.decimals} /></div>}
      </div>
      <LineChart key={item.id} label={item.label} periods={periods} period={p} onPeriod={setP} decimals={item.decimals}
        base={!rd && v != null && c != null ? { value: v - c, label: '전일' } : null}
        empty={series === null ? '불러오는 중' : '흐름 자료를 준비하고 있어요'} />
    </Panel>
  )
}

/** 칸 키 → 자연 높이(px, PC 폭 348 기준 2026-12-03 실측). 줄 짝짓기용 어림값이라 틀려도 칸이 깨지지 않고 줄 높이만 덜 맞는다. */
const NAT_H: Record<string, number> = {
  toss: 582, marketCap: 526, volume: 511, gainers: 526, losers: 431, high52: 191, low52: 526, sectors: 294, flows: 278, breadth: 113, halts: 572, corp: 648,
  fear: 387, curve: 566, calendar: 442, rates: 351, curves: 610, banks: 382, freight: 510, premium: 235, enso: 97, stocks: 671, nps: 207, fx: 521,
}
function sortByHeight(bl: [string, Block][], per: number): [string, Block][] {
  const rest = bl.slice(2), full = Math.floor(rest.length / per) * per
  if (!rest.slice(0, full).every(([k]) => k in NAT_H)) return bl
  return [...bl.slice(0, 2), ...[...rest.slice(0, full)].sort((a, b) => NAT_H[b[0]] - NAT_H[a[0]]), ...rest.slice(full)]
}

/** 격자 칸 클래스(Tailwind 가 찾을 수 있게 통째로 적는다). */
const SPAN: Record<number, string> = { 4: 'pc:col-span-4', 6: 'pc:col-span-6', 12: 'pc:col-span-12' }

/** 격자 칸 하나: (패널에 덧붙일 클래스, 큰 차트 옆 넓은 둘째 칸인지) → 패널. 칸 폭은 MarketGrid 가 감싼 칸이 정한다. */
export type Block = (cls: string, primary: boolean) => ReactNode

/**
 * 뉴스 패널: 주제(news 묶음 topics 키)의 앞 n 건 — 제목 링크(새 탭) · 출처 · 시각. more 면 나머지를 「N건 더 보기」로 편다.
 * 주제가 없거나 기사가 없으면(받는 중 · 실패 포함) 패널을 그리지 않는다 — 빈 문장을 두지 않는다.
 */
export function NewsPanel({ topic, n, more, title, className = '' }: { topic?: string | null; n: number; more?: boolean; title: string; className?: string }) {
  const [b, setB] = useState<NewsBundle | null>(null)
  const [all, setAll] = useState(false)
  const { pathname } = useLocation()
  const rev = useBundleRev()   // 묶음 다시 읽기(lib/bundle.ts) 뒤 그 자리에서 다시 읽는다 — 패널을 다시 만들지 않아 「더 보기」가 남는다
  useEffect(() => { if (topic) loadNews().then(setB, () => {}) }, [topic, rev])
  const items = (topic && b?.topics?.[topic]) || []
  if (!items.length) return null
  const shown = all ? items : items.slice(0, n)
  return (
    <Panel className={className} title={title} asOf={b?.asOf} state={b?.state}>
      {/* 뉴스 목록 값(news/NewsFeed): 제목 16/700 두 줄 · 출처와 시각 13 ink-3 · 줄 사이 1px 선, 더 보기는 More 단추 값 */}
      <ul className="m-0 p-0 list-none">
        {shown.map(x => {
          const href = safeHref(x.url)
          return (
            <li key={x.url} className={`py-3.5 ${CELL_LINE}`}>
              {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-16 font-bold leading-[22px] text-ink-1 no-underline hover:underline line-clamp-2 [overflow-wrap:anywhere]">{x.title}</a>
                : <span className="text-16 font-bold leading-[22px] text-ink-1 line-clamp-2 [overflow-wrap:anywhere]">{x.title}</span>}
              <span className="block mt-1 text-13 text-ink-3">{x.source}{x.source && x.at ? ' · ' : ''}{x.at && <span className="num">{mdHm(x.at)}</span>}</span>
            </li>
          )
        })}
      </ul>
      {more && !all && items.length > n && (
        <button type="button" onClick={() => { setAll(true); countUse('more', foldId(pathname, title)) }} className={`${MORE_BTN} mt-2`}>
          <span className="num">{items.length - n}</span>건 더 보기<ChevronDown size={18} aria-hidden className="text-ink-3" />
        </button>
      )}
    </Panel>
  )
}

// 시장 자산군(주소 a, 없으면 국내) → 묶음 이름. 격자 끝 뉴스의 주제(묶음 newsTopic)를 찾는 데만 쓴다.
// ponytail: screens/Market.tsx ASSETS 와 겹치는 표(calc.test.ts 가 둘이 같은지 본다) — 자산군 본문이 묶음을 MarketGrid 에 넘기게 되면 지운다.
const ASSET_BUNDLE: Record<string, string> = {
  kr: 'market-domestic', global: 'market-global', fxrate: 'market-fxrates', commod: 'market-commodities',
  macro: 'market-macro', flow: 'market-flows', realestate: 'market-realestate',
}
/** 지금 자산군 묶음의 뉴스 주제(받는 동안 · 없으면 null). 묶음은 시장 화면이 이미 받아 둔 것을 bundle.ts 가 다시 내준다. */
function useNewsTopic(): string | null {
  const [params] = useSearchParams()
  const name = ASSET_BUNDLE[params.get('a') ?? 'kr'] ?? ASSET_BUNDLE.kr
  const [topic, setTopic] = useState<string | null>(null)
  const rev = useBundleRev()
  useEffect(() => { loadBundle<{ newsTopic?: string | null }>(name).then(b => setTopic(b.newsTopic ?? null), () => setTopic(null)) }, [name, rev])
  return topic
}

/** 뉴스 주제 열쇠(data.json.news 16주제) → 패널 제목에 쓰는 이름. 열쇠는 수집 분류라 화면 글로 쓰지 않는다(calc.test.ts 가 16주제를 다 덮는지 본다). */
const NEWS_NAME: Record<string, string> = {
  채권: '채권', 외환: '환율', 주식: '증시', 원자재: '원자재', 원유: '유가', 귀금속: '금 · 은', 비철금속: '비철금속', 한국GDP: '한국 경기',
  미국CPI: '미국 물가', 중국경기: '중국 경기', 일본경기: '일본 경기', 독일경기: '독일 경기', 영국경기: '영국 경기', 유로존: '유로존 경기',
  한국수출: '한국 수출', 한국은행: '한국은행',
}

/**
 * 시장 격자: 첫 칸 = 큰 차트(또는 그 자리 부품), 그다음은 blocks 순서 그대로(보기를 골라도 차례가 바뀌지 않는다 — 목차가 그 칸으로 데려간다).
 * blocks 는 [패널 고유 키, 칸 → 패널]. 키는 목차가 찾는 표식(data-toc)이다. PC 12열, 모바일 1열 같은 순서.
 * 맨 끝은 그 자산군의 뉴스 5건(묶음 newsTopic, 없으면 칸 없음).
 */
export function MarketGrid({ blocks: given, per: want }: { blocks: [string, Block][]; per?: 2 | 3 }) {
  // PC(네이버 판 p03)는 왼쪽 메뉴 옆 좁아진 칸이라 표 카드 두 칸 격자. 폰은 칸 순서만 쓰므로 3 그대로(순서가 바뀌지 않게).
  const pc = useIsPc()
  const per = want ?? (pc ? 2 : 3)
  // PC: 한 줄에 높이가 비슷한 칸끼리 오도록 꽉 찬 줄(큰 차트 · 보기 둘 뒤)만 높은 칸부터 늘어놓는다. 칸 키가 NAT_H 에 없으면 순서를 그대로 둔다. 폰은 한 칸씩이라 순서가 같다(목차가 키로 찾아간다).
  const blocks = sortByHeight(given, per)
  // PC 두 칸에서 칸 수가 홀수면 마지막 칸 옆에 뉴스를 나란히 둔다
  const topic = useNewsTopic()
  const half = pc && per === 2 && blocks.length % 2 === 1 && !!topic
  const sp = spans(blocks.length, per)
  if (half) sp[sp.length - 1] = 6
  return (
    <div className="grid grid-cols-1 pc:grid-cols-12 gap-0 pc:gap-4 items-stretch">
      {/* PC: 옆 칸과 같은 높이로 채우고(h-full), 긴 패널은 28rem 에서 멈춰 안에서 내려간다 — 한 칸이 길어도 옆 칸 아래가 휑하지 않게 */}
      {blocks.map(([k, f], i) => <div key={k} data-toc={k} className={`${SPAN[sp[i]]} scroll-mt-24 pc:[&>section]:h-full pc:[&>section]:max-h-[28rem] pc:[&>section]:overflow-y-auto`}>{f('', i === 1)}</div>)}
      <NewsPanel key={topic} className={half ? 'pc:col-span-6' : 'pc:col-span-12'} topic={topic} n={half ? 4 : 5} more title={`뉴스 · ${(topic && NEWS_NAME[topic]) ?? topic}`} />
    </div>
  )
}

/** 고르기 줄(범위 · 주제 따위) 누르기를 사용 기록에 센다 — 줄 이름과 칸 이름만(lib/usage.ts). */
export const counted = <K extends string>(where: string, opts: readonly { key: K; label: string }[], set: (k: K) => void) =>
  (k: K) => { countUse('views', `${where} · ${opts.find(o => o.key === k)?.label ?? k}`); set(k) }

const smooth = (): ScrollBehavior => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth')
/** 그 칸으로 간다. 접어 둔 패널이면 먼저 편다 — details 를 열면 Panel 의 onToggle 이 상태 · 접기 기억을 같이 바꾼다. */
const goTo = (to: string, behavior = smooth()) => {
  const el = document.querySelector(`[data-toc="${to}"]`)
  el?.querySelectorAll<HTMLDetailsElement>('details[data-panel-fold]:not([open])').forEach(d => { d.open = true })
  el?.scrollIntoView({ behavior, block: 'start' })
}

/**
 * 목차: 칩을 누르면 그 격자 칸으로 부드럽게 내려간다(주소 v 에 남겨 공유 · 새로 고침이 같은 자리로 온다).
 * 켜진 칩은 늘 하나다 — 붙은 줄 바로 아래 선에 걸린 칸(lib/toc.ts). 누른 칩은 손으로 다시 움직일 때까지 켜 둔다.
 * 칩 차례는 화면에 놓인 칸 차례를 따른다(격자가 칸을 높이순으로 놓아 폰과 PC 가 다르다).
 * 화면 위에 붙는다 — 부모가 화면 세로 줄이어야 끝까지 붙는다.
 * items[].to = 칩이 가리키는 칸 키(MarketGrid blocks 의 키, 없으면 칩 키). 여러 칩이 한 칸을 가리키면(수급 일별·주별·월별)
 * onPick 이 그 칸의 내용을 바꾸고 on 이 지금 내용인 칩만 고른다. 주소에 v 가 있으면 첫 진입 때 한 번 그 칸으로 간다.
 * alias = 칩은 없앴지만 옛 주소로 들어올 수 있는 v → 칸 키.
 */
export function Toc<K extends string>({ where, items, onPick, on, alias }: {
  where: string
  items: readonly { key: K; label: string; to?: string }[]
  onPick: (k: K) => void
  on?: (k: K) => boolean
  alias?: Readonly<Record<string, string>>
}) {
  const [params] = useSearchParams()
  const bar = useRef<HTMLElement>(null)
  // cells = 화면에 놓인 칸 차례, now = 지금 칸
  const [spy, setSpy] = useState<{ cells: string; now: string | null }>({ cells: '', now: null })
  // 칩을 눌러 옮겨 가는 칸. y = 다 옮겨 간 자리(가는 동안 null) — 거기서 24 넘게 움직이면 놓는다. hand = 그 뒤 손을 댔다(자리를 더 맞추지 않는다)
  const held = useRef<{ to: string; y: number | null; hand?: boolean; wait?: ReturnType<typeof setTimeout> } | null>(null)
  const target = (o: { key: string; to?: string }) => o.to ?? o.key
  const targets = items.map(target).join(',')
  // 손을 대기 전까지는 칸 머리를 제자리에 둔다 — 자료가 늦게 와 위 칸이 자라거나, 뛸 때 아래가 짧아 끝까지 못 간 경우
  const align = () => {
    const h = held.current
    if (!h || h.hand) return
    tuckHead()
    goTo(h.to, 'auto')
    h.y = scrollY
  }
  const settle = () => {
    const h = held.current
    if (!h) return
    clearTimeout(h.wait)
    h.wait = setTimeout(align, 150)
  }
  const jump = (to: string, behavior?: ScrollBehavior) => {
    clearTimeout(held.current?.wait)
    held.current = { to, y: null }
    setSpy(p => ({ ...p, now: to }))
    settle()
    tuckHead()
    goTo(to, behavior)
  }
  // 그리기 전에 한 번 재서 칩 차례와 켜진 칩이 처음부터 맞게 나온다
  useLayoutEffect(() => {
    const el = bar.current
    if (!el) return
    const chips = new Set(targets.split(','))
    let raf = 0
    const read = () => {
      raf = 0
      const spots = [...document.querySelectorAll<HTMLElement>('[data-toc]')].map(c => ({ key: c.dataset.toc ?? '', top: c.getBoundingClientRect().top }))
      const atEnd = scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 2
      const to = held.current?.to
      const now = to && chips.has(to) ? to : currentToc(spots, chips, el.getBoundingClientRect().bottom + TOC_LINE, atEnd)
      const cells = spots.map(s => s.key).join(',')
      setSpy(p => (p.cells === cells && p.now === now ? p : { cells, now }))
    }
    const later = () => { raf ||= requestAnimationFrame(read) }
    const onScroll = () => {
      const h = held.current
      if (h?.y == null) settle()
      else if (Math.abs(scrollY - h.y) > 24) held.current = null
      later()
    }
    // 옮겨 가는 도중에 손으로 멈춰 세우면 거기서부터 센다
    const byHand = () => { const h = held.current; if (!h) return; clearTimeout(h.wait); h.hand = true; h.y ??= scrollY }
    const ro = new ResizeObserver(() => { if (held.current?.y != null) align(); later() })     // 자료가 늦게 와 칸이 자라거나 차례가 바뀔 때
    read()
    ro.observe(document.body)
    addEventListener('scroll', onScroll, { passive: true })
    el.addEventListener('transitionend', later)
    const hands = ['wheel', 'pointerdown', 'keydown'] as const
    hands.forEach(t => addEventListener(t, byHand, { passive: true }))
    return () => {
      cancelAnimationFrame(raf)
      ro.disconnect()
      removeEventListener('scroll', onScroll)
      el.removeEventListener('transitionend', later)
      hands.forEach(t => removeEventListener(t, byHand))
    }
  }, [targets])
  useEffect(() => {
    const v = params.get('v') ?? ''
    const o = items.find(x => x.key === v)
    const to = o ? target(o) : alias?.[v]
    // 단번에 간다 — 그 뒤 칸이 자라면 align 이 다시 맞춘다
    if (to) jump(to, 'auto')
    return () => clearTimeout(held.current?.wait)
  }, [])   // 첫 진입 때 한 번만 — 그 뒤 v 는 칩을 누를 때 바뀐다
  const shown = inPageOrder(items, target, spy.cells.split(','))
  const cur = shown.find(o => target(o) === spy.now && (on?.(o.key) ?? true))?.key
  // 좁은 화면: 켜진 칩이 목차 줄 안에 보이게 줄만 가로로 민다
  useEffect(() => {
    const el = bar.current, b = el?.querySelector<HTMLElement>('[aria-current=true]')
    if (el && b && el.scrollWidth > el.clientWidth) el.scrollTo({ left: b.offsetLeft - 8 })
  }, [cur])
  return (
    // 칩 = 순위 · 범위 칩과 같은 값(ui.tsx CHIP — 34 · 알약 · 15/500, 사이 6). 폰은 줄이 화면 끝까지 차서 붙어 있을 때 아래 구역이 옆으로 비치지 않는다.
    <nav ref={bar} aria-label="목차" className="sticky top-(--sticky-top) motion-safe:transition-[top] motion-safe:duration-200 z-10 py-2 -my-2 max-pc:-mx-5 max-pc:px-(--pad-x) bg-bg flex flex-nowrap gap-1.5 overflow-x-auto [scrollbar-width:thin]">
      {shown.map(o => {
        const m = o.key === cur
        return (
          <button key={o.key} type="button" aria-current={m || undefined}
            onClick={() => { countUse('views', `${where} 목차 · ${o.label}`); onPick(o.key); jump(target(o)) }}
            className={`shrink-0 ${CHIP} ${m ? CHIP_ON : CHIP_OFF}`}>
            {o.label}
          </button>
        )
      })}
    </nav>
  )
}

type Ev = Sched & { prev?: unknown; fore?: unknown; act?: unknown }
/** 경제 일정 목록(홈 일정과 같은 모양). 이전·예측·실제가 있으면 오른쪽에 붙이고, 컨센서스를 못 받았으면 「없음」으로 적는다. 길면 「더 보기」. tag = 이름 앞 꼬리표(거시의 나라). */
export function EventList({ events, today, tag }: { events: Ev[]; today?: string; tag?: (e: Ev) => ReactNode }) {
  if (!events.length) return <Empty>다가오는 일정이 없습니다.</Empty>
  const s = (x: unknown) => (x == null || x === '' ? null : String(x))
  return <More rows={events} name="일정">{shown => (
    <ul className="m-0 p-0 list-none">
      {shown.map((e, i) => {
        const nums = [['직전', s(e.prev)], ['컨센서스', s(e.fore) ?? (noFore(e) ? '없음' : null)], ['발표값', s(e.act)]].filter(([, x]) => x)
        return (
          // 목록 셀 값(ui.tsx CELL): 이름 17/500 → 날짜 · 시각 13 ink-3 → 지난 값 · 컨센서스 · 발표 13, 중요도 별은 오른쪽
          <li key={`${e.date}-${e.name}-${i}`} className={`${CELL} ${CELL_LINE}`}>
            <span className="min-w-0 flex-1">
              <span className={`${CELL_NAME} [overflow-wrap:anywhere]`}>{tag && <span className="mr-1.5 inline-flex align-middle">{tag(e)}</span>}{e.name}{e.ref ? <span className="ml-1 num text-13 font-normal text-ink-3">{refLabel(e.ref)}</span> : null}{e.approx ? <span className="text-ink-3"> (추정)</span> : null}</span>
              <span className={`${CELL_SUB} num`}>{`${e.date === today ? '오늘' : shortDate(e.date)}${e.time ? ` ${e.time}` : ''}`}</span>
              {nums.length > 0 && (
                <span className={CELL_SUB}>
                  {nums.map(([k, x]) => <span key={k} className="mr-3">{k} <span className="num text-ink-2">{x}</span></span>)}
                </span>
              )}
            </span>
            {!!e.stars && <span className="shrink-0 self-start text-13 leading-[22px] pc:leading-5 text-ink-3" aria-label={`중요도 ${e.stars}`}>{'★'.repeat(e.stars)}</span>}
          </li>
        )
      })}
    </ul>
  )}</More>
}

export type Curve = { label?: string | null; tenors: string[]; asOf?: string; state?: string; current: (number | null)[]; prev_month?: (number | null)[]; prev_3m?: (number | null)[]; prev_6m?: (number | null)[]; prev_1y?: (number | null)[] }

/**
 * 수익률 곡선: 만기를 가로(같은 간격)로, 현재(검정) · 1년 전(회색 점선). 빈 만기는 건너뛰고 잇는다.
 * 선은 늘어나도 굵기가 같게(non-scaling-stroke), 글자는 SVG 밖 HTML 로 둔다.
 */
export function CurveChart({ curve, label }: { curve: Curve; label: string }) {
  const lines = [
    { name: '현재', vals: curve.current, cls: 'stroke-ink-1', dash: undefined },
    { name: '1년 전', vals: curve.prev_1y ?? [], cls: 'stroke-ink-3', dash: '4 3' },
  ]
  const all = lines.flatMap(l => l.vals.filter((x): x is number => x != null))
  if (all.length < 2) return null
  let lo = Math.min(...all), hi = Math.max(...all)
  if (!(hi > lo)) { hi = lo + 1; lo -= 1 }
  const n = curve.tenors.length, W = 100, H = 40
  const path = (vals: (number | null)[]) => vals.map((v, i) => (v == null ? '' : `${i / (n - 1) * W},${H - ((v - lo) / (hi - lo)) * H}`)).filter(Boolean).join(' ')
  return (
    <figure className="m-0" aria-label={label}>
      <div className="flex gap-2">
        <div className="flex flex-col justify-between text-12 text-ink-3 num"><span>{fmtNumber(hi, 2)}</span><span>{fmtNumber(lo, 2)}</span></div>
        <svg viewBox={`0 -2 ${W} ${H + 4}`} preserveAspectRatio="none" className="block flex-1 min-w-0 h-20" aria-hidden>
          {lines.map(l => l.vals.some(x => x != null) && (
            <polyline key={l.name} points={path(l.vals)} fill="none" className={l.cls} strokeWidth={1.5} strokeDasharray={l.dash} vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
      </div>
      <div className="flex justify-between pl-9 mt-1 text-12 text-ink-3 num">{curve.tenors.map(t => <span key={t}>{t}</span>)}</div>
      <figcaption className="mt-1 flex gap-3 text-12 text-ink-3">
        <span><span aria-hidden className="inline-block w-4 h-px align-middle bg-ink-1 mr-1" />현재</span>
        <span><span aria-hidden className="inline-block w-4 align-middle border-t border-dashed border-ink-3 mr-1" />1년 전</span>
      </figcaption>
    </figure>
  )
}

/** 만기별 표: 만기 | 현재 | 전월 | 1년 전. 세 값이 다 빈 만기는 뺀다. */
export function CurveTable({ curve }: { curve: Curve }) {
  const rows = curve.tenors.map((t, i) => [t, curve.current[i], curve.prev_month?.[i], curve.prev_1y?.[i]] as const)
    .filter(([, ...v]) => v.some(x => x != null))
  return (
    <div className="table-box">
      {/* 표 값 = panels RankTable(머리 28 · 12/400 ink-3, 줄 37 · 14/500, 선 ink-1 10%) */}
      <table className="w-full border-collapse text-14 font-medium">
        <thead><tr className="h-(--h-tbl-head) border-b border-ink-1/10 text-12 text-ink-3">
          <th scope="col" className="px-2 font-normal text-left">만기</th>
          {['현재', '전월', '1년 전'].map(h => <th key={h} scope="col" className="px-2 font-normal text-right">{h}</th>)}
        </tr></thead>
        <tbody>
          {rows.map(([t, ...v]) => (
            <tr key={t} className="h-(--h-tbl-row) border-b border-ink-1/10 last:border-b-0">
              <th scope="row" className="px-2 font-normal text-left text-ink-2">{t}</th>
              {v.map((x, i) => <td key={i} className={`px-2 text-right num ${i ? 'text-ink-2' : 'text-ink-1 font-bold'}`}>{x == null ? '—' : `${fmtNumber(x, 2)}%`}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
