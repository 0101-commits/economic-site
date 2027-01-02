// 공통 부품 — 화면은 이 부품과 토큰 클래스만 쓴다. 그림자 · 그라데이션 금지(tokens.css 머리 주석). 규격은 기획 판 1(네이버식) 2-4 표.
// 구역 = Card(폰은 화면 끝까지 차고 위 띠 8px 로 갈림, PC 는 띠 색 바탕 위 흰 상자) · 구역 안 묶음 = fill-box(app.css)
// 고르기 = SegBar(칩 · 세그먼트 · 기간 알약) · 밑줄 하위 탭 = TopTabs · 바텀 시트 = BottomSheet · 큰 값 = NumBlock
// 등락 상자 = ChangeBox · 지표 목록 줄 = IndicatorRow · 3열 그리드 = GridCells · 2열 정보 칸 = KeyValueGrid · AI 상자 = AiBox.
// 장 상태 줄(MarketLine) · 값 시각 줄(DataTime) · 칸막이(Boundary)도 여기 — 홈 · 시장 머리와 패널 · 화면 단위가 같이 쓴다.
import { Component, createContext, Fragment, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type KeyboardEvent, type MouseEvent } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, RotateCw, TriangleAlert, X } from 'lucide-react'
import { fmtNumber, fmtChange, fmtPct, changeDir, asOfKind, asOfLabel, cellLabel, kindFromState, liveSrcLabel, scaled, staleHours, marketLines, mdHm, STALE_TITLE, type Market } from '../lib/format'
import { krOpenDay, marketNow, shownUnit, useMeta, type StripItem } from '../lib/bundle'
import { countUse } from '../lib/usage'
import { reportScreenError } from '../lib/screenError'
import { dragOffset, sheetTakes, PULL, shouldClose, SLOP, speedOf, TAP_SLOP } from '../lib/sheetDrag'
import { useIsPc } from '../lib/useIsPc'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/**
 * 구역 상자. 폰(<980): 흰 바탕이 화면 끝까지 차고(main 좌우 여백 20 을 되돌림) 위에 8px 띠 — 구역 사이 띠는 이것 하나로 생긴다.
 *   제목 줄 58(위 20 · 20/700 · 아래 12) + 오른쪽 「더보기 ›」(13/500 ink-3), 아래 여백 16.
 * PC: 띠 색 바탕 위 흰 상자, 둥글기 16, 제목 18/700. 홈 카드처럼 테두리가 필요하면 className 에 CARD_LINE.
 * box = 홀로 선 상자(입장 · PIN · 다른 상자 안) — 끝까지 차지 않고 띠도 없다. dense = 구역 안 작은 값 칸(채움 상자).
 * top = 화면 맨 위 구역(폰): 위 띠 없이 머리 바로 아래 붙는다(main 위 여백 16 을 되돌림).
 * more = 제목 줄 오른쪽 링크(to · 글, 기본 「더보기」).
 */
export const SECTION = 'ecom-card bg-card max-pc:-mx-5 max-pc:px-(--pad-x) max-pc:pt-5 max-pc:pb-4 max-pc:border-t-8 max-pc:border-band pc:rounded-card pc:p-5'
/** PC 카드 옅은 테두리(홈 카드 1px rgba(3,14,27,.08) — 글 색 8%) */
export const CARD_LINE = 'pc:border pc:border-ink-1/8'
export function Card({ id, title, children, dense, box, fill, scroll, top, flush, more, className = '' }: {
  id?: string; title?: ReactNode; children: ReactNode; dense?: boolean; box?: boolean; fill?: boolean; scroll?: boolean; top?: boolean; flush?: boolean
  more?: { to: string; label?: string }; className?: string
}) {
  // top = 화면 첫 구역(폰: 위 띠 없음 + 본문 위 여백 당김), flush = 위 띠만 없음(하위 탭 바로 아래 구역)
  // PC 전용: fill = 옆 칸과 같은 높이로 채움(부모 격자가 items-stretch), scroll = 높이는 옆 칸이 정하고 긴 목록은 안에서 내려감(옆 칸이 비어 보이지 않게 — 격자 안에서만 쓴다)
  const cls = `${dense ? 'fill-box p-3' : box ? 'ecom-card bg-card rounded-card p-5' : `${SECTION}${top ? ' max-pc:-mt-4 max-pc:border-t-0' : flush ? ' max-pc:border-t-0' : ''}`}${fill || scroll ? ' pc:h-full pc:flex pc:flex-col' : ''}`
  return (
    <section id={id} className={`${cls} ${className}`}>
      {(title != null || more) && (
        <div className="flex items-center gap-1.5 mb-3">
          {title != null && <h3 className="m-0 min-w-0 text-20 leading-[26px] tracking-[-0.5px] pc:text-18 pc:leading-6 font-bold text-ink-1">{title}</h3>}
          {more && <SeeMore to={more.to}>{more.label ?? '더 보기'}</SeeMore>}
        </div>
      )}
      {scroll ? <div className="pc:relative pc:flex-1 pc:min-h-64"><div className="pc:absolute pc:inset-0 pc:overflow-y-auto">{children}</div></div> : children}
    </section>
  )
}

/** 구역 제목 줄 오른쪽 「더보기 ›」(13/500 ink-3). */
export function SeeMore({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="ml-auto shrink-0 inline-flex items-center text-13 font-medium text-ink-3 no-underline hover:text-ink-1">
      {children}<ChevronRight size={16} aria-hidden />
    </Link>
  )
}

/** 「실시간」 · 「정규장」 앞 작은 초록 점(초록은 「정상」 상태 표시에만). 뜻은 옆 글이 말한다. */
export function LiveDot({ on = true }: { on?: boolean }) {
  return <span aria-hidden className={`inline-block size-[5px] shrink-0 rounded-full align-middle ${on ? 'bg-ok' : 'bg-faint'}`} />
}

/**
 * 큰 값 묶음: L = 가격 26/700 + 단위 20/400, 등락 16/500, 시각 줄 12 ink-3(time — 「12. 4. 14:30 기준 · 정규장」 + LiveDot 은 부르는 쪽이 만든다).
 * M 17 · S 15 는 단위 13 ink-3, 등락 13.
 */
const NUM_SIZE = { L: 'text-26 leading-[30px]', M: 'text-17 leading-tight', S: 'text-15 leading-tight' } as const
export function NumBlock({ value, decimals = 0, chg, pct, size = 'M', unit, muted, time }: {
  value: number | null | undefined; decimals?: number; chg?: number | null; pct?: number | null; size?: keyof typeof NUM_SIZE; unit?: string
  /** 멈춘 시세(format.ts staleHours): 값 회색 · 등락 색 끔 */
  muted?: boolean
  time?: ReactNode
}) {
  const big = size === 'L'
  return (
    <div className="min-w-0">
      <div className={`num font-bold ${muted ? 'text-ink-3' : 'text-ink-1'} ${NUM_SIZE[size]}`}>
        {fmtNumber(value, decimals)}{unit && <span className={big ? 'ml-0.5 text-20 font-normal' : 'ml-0.5 text-13 font-normal text-ink-3'}>{unit}</span>}
      </div>
      {chg !== undefined && (
        <div className={`num ${big ? 'text-16 font-medium mt-0.5' : 'text-13 mt-1'} ${muted ? 'text-ink-3' : DIR_TEXT[changeDir(chg, decimals)]}`}>{fmtChange(chg, pct, decimals)}</div>
      )}
      {time != null && <div className="mt-2 flex flex-wrap items-center gap-1 text-12 text-ink-3">{time}</div>}
    </div>
  )
}

/**
 * 기준 시각 배지: LIVE(시각만) · 전일/종가 · 지연(주황) · 보강(회색).
 * state·liveUntil = 묶음이 판정한 값(있으면 그것을 따른다). 없으면 asOf 시각으로 직접 판정한다.
 * asOf 는 null 일 수 있다(묶음의 kept·missing) — kept 는 「보강」만, missing 은 배지 없이 값 자리 '—' 가 말한다.
 * 장이 열린 날(묶음 market)의 그날 값은 「종가」가 아니라 「오늘 10/12」 · 「11:00 기준」으로 적는다(format.ts asOfLabel openDay).
 * cell = 칸 시각(띠 카드, 과제 4): 장 상태 줄과 같은 말을 하는 값(장중 실시간 · 오늘 마감 값)은 숨기고, 다르면 「10/13 종가」 「10/9 값」
 * (format.ts cellLabel). 묶음에 장 기준(미국 칸)이 없으면 종전 배지 그대로.
 */
/** 배지 글자만(칸 모드 아님) — 같은 줄에 같은 시각을 두 번 적지 않으려고 비교할 때 쓴다. 배지가 안 뜨면 null. */
export function asOfText({ asOf, state, liveUntil, srcAt, filled, now = new Date() }: { asOf: string | null | undefined; state?: string; liveUntil?: string | null; srcAt?: string | null; filled?: boolean; now?: Date }): string | null {
  const fromState = kindFromState(state, liveUntil, now)
  if (fromState === null) return null
  const kind = fromState ?? (asOf ? asOfKind(asOf, now, { filled }) : filled ? 'filled' : null)
  if (!kind || (kind !== 'filled' && !asOf)) return null
  const sh = staleHours({ state, srcAt, asOf }, now)
  if (sh != null) return `${sh}시간 전 값`
  if (kind === 'live' && srcAt) { const l = liveSrcLabel(srcAt, now); if (l) return l.text }
  return asOfLabel(kind, asOf || '', now, krOpenDay(), marketNow())
}

export function AsOfBadge({ asOf, state, liveUntil, srcAt, filled, now = new Date(), cell, live, size = 12 }: {
  asOf: string | null | undefined; state?: string; liveUntil?: string | null; srcAt?: string | null; filled?: boolean; now?: Date; cell?: boolean
  /** 글자 크기: 12 기본 · 10 작은 지수 카드 · 그리드 칸 시각 · 13 목록 셀 둘째 줄 */
  size?: 10 | 12 | 13
  /** 근실시간 값을 얹은 칸(lib/live.ts liveBadge): 「실시간 14:03:21」 · 「3분 지연」 — 있으면 그 글이 배지다.
   *  칸 시각(cell, 띠 카드 — 작은 차트와 한 줄을 나눠 쓴다)에선 「실시간」 말을 빼고 시각만(장 상태 줄이 이미 말한다, 온 글은 title). */
  live?: string
}) {
  const sz = size === 10 ? 'text-10' : size === 13 ? 'text-13' : 'text-12'
  if (live) {
    const shown = cell && live.startsWith('실시간 ') ? live.slice(4) : live
    return <span className={`num ${sz} ${live.endsWith('지연') ? 'text-warn' : 'text-ink-3'}`} title={shown !== live ? live : undefined}>{shown}</span>
  }
  const fromState = kindFromState(state, liveUntil, now)
  if (fromState === null) return null
  const kind = fromState ?? (asOf ? asOfKind(asOf, now, { filled }) : filled ? 'filled' : null)
  if (!kind || (kind !== 'filled' && !asOf)) return null
  const sh = staleHours({ state, srcAt, asOf }, now)
  if (sh != null) return <span className={`num ${sz} text-ink-3`} title={STALE_TITLE}>{sh}시간 전 값</span>
  // 소스 시각을 아는 live 칸: 90초 안 = 「실시간」(칸 모드에선 장 상태 줄이 같은 말을 하니 숨김), 넘으면 「N분 지연」(주의색)
  const src = kind === 'live' && srcAt ? liveSrcLabel(srcAt, now) : null
  if (src) return src.late || !cell ? <span className={`num ${sz} ${src.late ? 'text-warn' : 'text-ink-3'}`}>{src.text}</span> : null
  const ctx = marketNow()
  const c = cell && ctx ? cellLabel(kind, asOf || '', now, ctx) : null
  if (c && !c.text) return null
  const tone = kind === 'delayed' || c?.late ? 'text-warn' : 'text-ink-3'
  return <span className={`num ${sz} ${tone}`} title={kind === 'filled' ? '이번에 못 받아 이전 값을 이어 쓴 값' : undefined}>{c ? c.text : asOfLabel(kind, asOf || '', now, krOpenDay(), ctx)}</span>
}

/**
 * 장 상태 줄(과제 4): 「국내 정규장 · 15:30 마감까지 55분」 「미국 장 닫힘 · 오늘 22:30 개장」 — 문구는 format.ts marketLines.
 * 남은 시간이 분 단위라 분이 바뀔 때마다 다시 판정하되, 글이 그대로면 상태를 바꾸지 않는다(가만히 있어야 하는 화면 — 다시 그리지 않게).
 * 점은 정규장일 때만 「정상」 초록(토큰 규칙: 초록은 상태 표시에만). 묶음에 market 이 없으면(data.json 폴백) 아무것도 그리지 않는다.
 */
export function MarketLine({ market, plain }: { market: Market | null | undefined; /** 알약 바탕 없이 글만(PC 메뉴 줄 오른쪽) */ plain?: boolean }) {
  const [lines, setLines] = useState(() => marketLines(market, new Date()))
  useEffect(() => {
    const put = () => {
      const next = marketLines(market, new Date())
      setLines(p => (p.length === next.length && p.every((x, i) => x.text === next[i].text && x.on === next[i].on) ? p : next))
    }
    put()
    let every: ReturnType<typeof setInterval> | undefined
    const first = setTimeout(() => { put(); every = setInterval(put, 60_000) }, 60_000 - (Date.now() % 60_000) + 50)   // 분이 바뀐 직후에 맞춘다
    return () => { clearTimeout(first); clearInterval(every) }
  }, [market])
  if (!lines.length) return null
  return (
    <>
      {lines.map(l => (
        <span key={l.key} className={`inline-flex items-center gap-1.5 text-13 text-ink-2 tabular-nums whitespace-nowrap ${plain ? '' : 'min-h-6 px-2.5 py-0.5 rounded-chip bg-band'}`}>
          <span aria-hidden className={`${plain ? 'size-1.5' : 'size-2'} shrink-0 rounded-full ${l.on ? 'bg-ok' : 'bg-ink-3'}`} />
          {l.text}
        </span>
      ))}
    </>
  )
}

/**
 * 값 시각 줄(머리 끝): 「14:35 값 · 다음 14:41」 — meta.dataUpdated · nextAt(없거나 지났으면 앞만). 오늘이 아니면 날짜까지.
 * cachedAt 을 주면(첫 화면 보관 값을 그리는 동안, 과제 11) 「14:15 값 · 새 값 받는 중」(failed 면 「새 값을 받지 못했습니다」), 주의색.
 */
export function DataTime({ cachedAt, failed }: { cachedAt?: string | null; failed?: boolean }) {
  const meta = useMeta()
  const at = (iso: string) => { const [d, hm] = mdHm(iso).split(' '); return hm && d === mdHm(new Date()).split(' ')[0] ? hm : `${d}${hm ? ` ${hm}` : ''}` }
  if (cachedAt !== undefined) {
    return <span className="ml-auto text-13 text-warn">{cachedAt ? <span className="num">{at(cachedAt)} 값 · </span> : null}{failed ? '새 값을 받지 못했습니다' : '새 값 받는 중'}</span>
  }
  if (!meta?.dataUpdated) return null
  const next = meta.nextAt && Date.parse(meta.nextAt) > Date.now() ? at(meta.nextAt) : ''
  return <span className="ml-auto num text-13 text-ink-3">{at(meta.dataUpdated)} 값{next && ` · 다음 ${next}`}</span>
}

/**
 * 칸막이(과제 10): 안쪽이 그리다 오류를 내면 그 자리만 「이 칸을 그리지 못했습니다 · 다시 시도」(화면 단위는 「이 화면을…」).
 * 다시 시도 = 안쪽만 새로 만든다. resetKey 가 바뀌면(화면 주소) 오류를 풀고 다시 그린다. 사용 기록엔 자리(where)별 횟수만(lib/usage.ts errors), 서버엔 화면 이름만(lib/screenError.ts).
 */
export class Boundary extends Component<{ where: string; screen?: boolean; resetKey?: string; children: ReactNode }, { err: boolean; n: number }> {
  state = { err: false, n: 0 }
  static getDerivedStateFromError() { return { err: true } }
  componentDidCatch() { countUse('errors', this.props.where); reportScreenError() }
  componentDidUpdate(prev: { resetKey?: string }) {
    if (this.state.err && prev.resetKey !== this.props.resetKey) this.setState(s => ({ err: false, n: s.n + 1 }))
  }
  render() {
    if (!this.state.err) return <Fragment key={this.state.n}>{this.props.children}</Fragment>
    return (
      <div role="alert" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-13 text-ink-2">
        <TriangleAlert size={16} aria-hidden className="shrink-0 text-warn" />
        {this.props.screen ? '이 화면' : '이 부분'}을 그리지 못했습니다
        <button type="button" onClick={() => this.setState(s => ({ err: false, n: s.n + 1 }))}
          className="inline-flex items-center gap-1 h-8 px-3 rounded-chip text-13 border-0 bg-ink-1/6 text-ink-1 cursor-pointer">
          <RotateCw size={14} aria-hidden />다시 시도
        </button>
      </div>
    )
  }
}

/**
 * 고르기 버튼 줄(라디오 묶음 — 왼쪽 · 오른쪽 화살표로 옮긴다). kind 가 모양을 정한다.
 * - chip(기본) = 칩: 폰 34 알약 15/500 · 바탕 band, 고른 것 chip-on + 흰 글 700. PC 32 · 13 · 1px 테두리. 사이 6, 넘치면 줄이 바뀐다.
 * - seg = 세그먼트(「코스피 | 코스닥」「목록 | 표」「알림 기록 | 설정」): 폰 = band 바탕 안 흰 고른 칸 14, PC = seg 바탕 r6 · 12.
 * - period = 기간 알약(차트 1일 · 1주 · 3개월 …): 27 · 13/500, 고른 것 period-on + 흰 글.
 * 한 줄에 7개까지만 둔다(8개 이상이면 묶음을 나눌 것).
 * scroll = 줄을 바꾸지 않고 한 줄 가로 스크롤(좁은 화면의 칩 줄). 가려진 쪽 끝을 흐리게 하고, 고른 버튼을 줄 가운데로 민다.
 */
// PC 테두리는 CHIP_ON · CHIP_OFF 가 갖는다 — 크기를 따로 주고 이 둘만 붙이는 화면(관심 그룹 칩)도 PC 흰 바탕에서 칩 모양이 남게.
export const CHIP = 'h-(--h-chip) px-3.5 rounded-chip text-15 font-medium whitespace-nowrap border-0 cursor-pointer pc:h-8 pc:px-3 pc:text-13'
export const CHIP_ON = 'bg-chip-on text-on-chip font-bold pc:border pc:border-chip-on'
export const CHIP_OFF = 'bg-band text-ink-1 hover:bg-line pc:bg-card pc:text-ink-2 pc:hover:text-ink-1 pc:border pc:border-ink-1/15'
const KIND = {
  chip: { box: 'flex flex-wrap gap-1.5', btn: CHIP, on: CHIP_ON, off: CHIP_OFF },
  seg: {
    box: 'inline-flex w-fit max-w-full self-start p-0.5 rounded-tab bg-band pc:bg-seg',
    btn: 'h-7 px-2.5 rounded-badge border-0 cursor-pointer whitespace-nowrap text-14 pc:h-6 pc:text-12',
    on: 'bg-card text-ink-1 font-bold', off: 'bg-transparent text-ink-3 hover:text-ink-1',
  },
  period: {
    box: 'flex flex-wrap gap-1.5',
    btn: 'h-(--h-period) px-3.5 rounded-chip border-0 cursor-pointer whitespace-nowrap text-13 font-medium',
    on: 'bg-period-on text-on-chip font-bold', off: 'bg-band text-ink-2 hover:text-ink-1',
  },
} as const
export function SegBar<T extends string>({ options, value, onChange, label, scroll, kind = 'chip' }: {
  options: readonly { key: T; label: string }[]; value: T; onChange: (key: T) => void; label: string; scroll?: boolean; kind?: keyof typeof KIND
}) {
  const ref = useRef<HTMLDivElement>(null)
  const k = KIND[kind]
  // 스크롤 줄: 왼쪽·오른쪽에 가려진 버튼이 있는지(그쪽 끝만 흐린다)
  const [edge, setEdge] = useState({ l: false, r: false })
  useLayoutEffect(() => {
    const el = ref.current
    if (!scroll || !el) return
    const check = () => {
      const l = el.scrollLeft > 1, r = el.scrollLeft + el.clientWidth < el.scrollWidth - 1
      setEdge(e => (e.l === l && e.r === r ? e : { l, r }))
    }
    check()
    el.addEventListener('scroll', check, { passive: true })
    const ro = new ResizeObserver(check)
    ro.observe(el)
    return () => { el.removeEventListener('scroll', check); ro.disconnect() }
  }, [scroll])
  // 고른 버튼을 줄 가운데로. scrollIntoView 는 페이지까지 세로로 움직일 수 있어 줄의 가로 위치만 바꾼다.
  useEffect(() => {
    const el = ref.current, b = el?.querySelector<HTMLElement>('[aria-checked=true]')
    if (scroll && el && b) el.scrollTo({ left: b.offsetLeft - (el.clientWidth - b.offsetWidth) / 2 })
  }, [scroll, value])
  const fade = (on: boolean) => (on ? '1.5rem' : '0px')
  const mask = scroll && (edge.l || edge.r)
    ? { maskImage: `linear-gradient(to right, transparent, black ${fade(edge.l)}, black calc(100% - ${fade(edge.r)}), transparent)` }
    : undefined
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const i = Math.max(0, options.findIndex(o => o.key === value))
    const next = (i + step + options.length) % options.length
    onChange(options[next].key)
    ref.current?.querySelectorAll<HTMLButtonElement>('[role=radio]')[next]?.focus()
  }
  return (
    <div ref={ref} role="radiogroup" aria-label={label} onKeyDown={onKey} style={mask}
      className={scroll ? `relative -my-1 py-1 ${k.box.replace('flex-wrap', 'flex-nowrap')} scroll-x` : k.box}>
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(o.key)}
            className={`shrink-0 ${k.btn} ${on ? k.on : k.off}`}>
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

/**
 * 밑줄 하위 탭(Underline tabs — 지표 「주요 · 환율 …」, 종목 「종합 · 뉴스 …」): 화면 내용을 통째로 바꾸는 탭이라 tablist · tab · aria-selected.
 * 16/700, 꺼짐 ink-3 500, 고른 것 2px 글 색 밑줄, 사이 20, 줄 아래 1px 선. 넘치면 가로로 민다. 좌우 화살표로 옮긴다.
 */
export function TopTabs<T extends string>({ options, value, onChange, label }: {
  options: readonly { key: T; label: string }[]; value: T; onChange: (key: T) => void; label: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = (Math.max(0, options.findIndex(o => o.key === value)) + step + options.length) % options.length
    onChange(options[next].key)
    ref.current?.querySelectorAll<HTMLButtonElement>('[role=tab]')[next]?.focus()
  }
  return (
    <div ref={ref} role="tablist" aria-label={label} onKeyDown={onKey} className="flex gap-5 border-b border-line scroll-x">
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1} onClick={() => onChange(o.key)}
            className={`relative shrink-0 h-[46px] px-0 border-0 bg-transparent cursor-pointer text-16 whitespace-nowrap ${on ? 'font-bold text-ink-1' : 'font-medium text-ink-3 hover:text-ink-2'}`}>
            {o.label}
            {on && <span aria-hidden className="absolute left-0 right-0 bottom-0 h-0.5 bg-ink-1" />}
          </button>
        )
      })}
    </div>
  )
}

/** 상태 표시 알약: x 돌파(빨강) · n 주시(주황) · o 해당 없음(회색) · g 정상(초록). 테두리만 칠한다. (기간 알약은 SegBar kind="period") */
const PILL = { x: 'text-up', n: 'text-warn', o: 'text-ink-3', g: 'text-ok' } as const
export function Pill({ tone, children }: { tone: keyof typeof PILL; children: ReactNode }) {
  return <span className={`inline-flex items-center h-5 px-2 rounded-chip border border-current text-12 whitespace-nowrap ${PILL[tone]}`}>{children}</span>
}

/**
 * 바텀 시트(Bottom sheet). 브라우저 기본 dialog 를 써서 Esc · 초점 가두기를 그대로 얻는다.
 * 위 모서리 16, 머리 = 가운데 제목 17/700 + 오른쪽 닫기 ×(24). 바깥은 어둡게(scrim). 본문 좌우 여백 20. PC 는 가운데 상자(560).
 * 폰: 머리 위 손잡이, 머리는 붙어 있다. 손잡이 · 머리를 아래로 끌거나(본문은 맨 위에서 당길 때만) 바깥을 누르면 닫히고,
 * 열려 있는 동안 뒤 화면은 밀리지 않는다. PC 는 이 셋 모두 없다.
 * 값을 적는 시트는 안에서 useSheetGuard 를 부른다 — 바꾼 것이 있으면 어느 길로 닫아도 「저장할까요?」를 묻는다.
 * 글을 적는 칸은 useSheetHold — 적은 글이 있으면 끌기, 바깥 누르기로는 닫히지 않는다(닫기 버튼, Esc 는 닫힘).
 */
export function BottomSheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const pc = useIsPc()
  const guard = useRef<SheetGuard | null>(null)
  const held = useRef(0)
  // n 이 바뀌면 묻는 창을 새로 연다(맨 위로 다시 올린다)
  const [ask, setAsk] = useState<{ then: () => void; n: number } | null>(null)
  const leave = useRef((then: () => void) => { if (guard.current?.dirty) setAsk({ then, n: 0 }); else then() }).current
  const close = () => leave(onClose)
  /** 스치듯 닫는 길(끌기, 바깥 누르기). 적던 글이 있으면 아무것도 하지 않는다 */
  const stray = () => { if (!held.current) close() }
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
    if (!open) setAsk(null)
  }, [open])
  useScrollLock(open && !pc)
  const shut = useRef(stray)
  shut.current = stray
  const dropped = useSheetDrag(ref, !pc, shut)
  /** 누른 자리가 시트 밖(어두운 바깥)인지. 시트 안 여백을 누른 것도 target 은 dialog 라 좌표로 본다. */
  const outside = (e: MouseEvent) => {
    if (e.target !== e.currentTarget) return false
    const r = e.currentTarget.getBoundingClientRect()
    return e.clientY < r.top || e.clientY > r.bottom || e.clientX < r.left || e.clientX > r.right
  }
  const downOutside = useRef(false)
  return (
    <dialog ref={ref} aria-label={title}
      // 초점이 시트 밖(body)이면 크롬이 거듭 누른 Esc, 뒤로 가기를 막지 못하게 닫아 버린다 — 적던 것이 있으면 다시 열고 묻는다
      onClose={e => {
        if (e.target !== e.currentTarget) return
        // 이미 묻던 중이면 다시 연 시트가 그 창을 덮으므로, 묻는 창도 새로 열어 위로 올린다
        if (open && guard.current?.dirty) { e.currentTarget.showModal(); setAsk(a => ({ then: a?.then ?? onClose, n: (a?.n ?? 0) + 1 })) } else onClose()
      }}
      onCancel={e => { if (e.target === e.currentTarget) { e.preventDefault(); close() } }}
      // Esc 는 누르는 순간 막는다: cancel 만 막으면 크롬이 거듭 누른 Esc 를 막을 수 없게 닫아 버린다
      onKeyDown={e => { if (e.key !== 'Escape' || e.nativeEvent.isComposing) return; e.preventDefault(); if (ask) setAsk(null); else close() }}
      onPointerDown={e => { downOutside.current = outside(e) }}
      onClick={e => { if (!pc && downOutside.current && outside(e)) stray() }}
      onClickCapture={e => { if (e.timeStamp - dropped.current < 400) { e.preventDefault(); e.stopPropagation() } }}
      className="m-0 mt-auto w-full max-w-none max-h-[85dvh] overscroll-contain p-0 pb-[calc(24px+env(safe-area-inset-bottom))] bg-card text-ink-1 border-0 rounded-t-card backdrop:bg-scrim pc:mx-auto pc:max-w-[560px] pc:mb-auto pc:pb-6 pc:rounded-card">
      <div data-sheet-head className="sticky top-0 z-10 bg-card touch-none pc:static">
        <div data-sheet-handle aria-hidden className="h-4 pt-2 flex justify-center pc:hidden"><span className="block w-9 h-1 rounded-full bg-ink-1/20" /></div>
        <div className="relative h-16 flex items-center justify-center px-14">
          <h2 className="m-0 text-17 font-bold text-center [overflow-wrap:anywhere]">{title}</h2>
          <button type="button" onClick={close} aria-label="닫기"
            className="absolute right-3 top-1/2 -translate-y-1/2 size-10 inline-flex items-center justify-center rounded-full border-0 bg-transparent text-ink-1 cursor-pointer hover:bg-band">
            <X size={24} aria-hidden />
          </button>
        </div>
      </div>
      <SheetContext.Provider value={{ guard, held, leave }}>
        <div className="px-(--pad-x)">{children}</div>
      </SheetContext.Provider>
      {ask && <AskSave key={ask.n} onKeep={() => setAsk(null)} onDrop={() => { setAsk(null); ask.then() }}
        onSave={() => { setAsk(null); if (guard.current?.save()) ask.then() }} />}
    </dialog>
  )
}

type SheetGuard = { dirty: boolean; save: () => boolean }
const SheetContext = createContext<{ guard: { current: SheetGuard | null }; held: { current: number }; leave: (then: () => void) => void } | null>(null)

/** 값을 적는 시트의 안쪽에서 부른다. save 는 저장에 성공하면 true. 돌려주는 leave(갈 곳) = 닫기처럼 값을 버리는 길은 이것으로 감싼다. */
export function useSheetGuard(dirty: boolean, save: () => boolean) {
  const sheet = useContext(SheetContext)!
  useLayoutEffect(() => {
    sheet.guard.current = { dirty, save }
    return () => { sheet.guard.current = null }
  })
  return sheet.leave
}

/** 글을 적는 칸(시트 안)에서 부른다. on = 적은 글이 있음 → 끌기, 바깥 누르기가 닫지 않는다. */
export function useSheetHold(on: boolean) {
  const sheet = useContext(SheetContext)
  useLayoutEffect(() => {
    if (!on || !sheet) return
    const held = sheet.held
    held.current++
    return () => { held.current-- }
  })
}

/** 「저장할까요?」 — 시트 위에 겹쳐 여는 dialog. Esc = 계속 쓰기(시트의 onKeyDown 이 받는다). */
function AskSave({ onSave, onDrop, onKeep }: { onSave: () => void; onDrop: () => void; onKeep: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  // 닫고 나서 없어져야 초점이 시트 안으로 돌아간다
  useLayoutEffect(() => { const d = ref.current!; d.showModal(); return () => d.close() }, [])
  const btn = 'w-full h-(--h-more) rounded-btn border-0 text-17 font-bold cursor-pointer'
  return (
    <dialog ref={ref} role="alertdialog" aria-label="저장할까요?" onCancel={e => { e.preventDefault(); e.stopPropagation(); onKeep() }}
      // 브라우저가 이 창만 바로 닫아 버린 때(뒤로 가기 연타) = 계속 쓰기. 안 그러면 닫힌 채 남아 다시 못 묻는다
      onClose={e => { e.stopPropagation(); if (!e.currentTarget.open) onKeep() }}
      className="m-auto w-[min(320px,calc(100vw-48px))] p-5 bg-card text-ink-1 border-0 rounded-card backdrop:bg-scrim">
      <h2 className="m-0 mb-4 text-17 font-bold text-center">저장할까요?</h2>
      <div className="flex flex-col gap-2">
        <button type="button" onClick={onSave} className={`${btn} bg-accent text-on-accent`}>저장</button>
        <button type="button" onClick={onDrop} className={`${btn} bg-band text-ink-1`}>저장 안 함</button>
        <button type="button" onClick={onKeep} className={`${btn} bg-transparent text-ink-2`}>계속 쓰기</button>
      </div>
    </dialog>
  )
}

/** 겹친 시트(보조지표 위 용어)가 어느 차례로 닫혀도 잠금이 남지 않게 개수를 센다. 자리는 styles/app.css html[data-sheet-open]. */
let openSheets = 0
function useScrollLock(on: boolean) {
  useEffect(() => {
    if (!on) return
    openSheets++
    document.documentElement.setAttribute('data-sheet-open', '')
    return () => { if (--openSheets === 0) document.documentElement.removeAttribute('data-sheet-open') }
  }, [on])
}

/** 손가락으로 끌어 닫기(폰). 돌려주는 값 = 끌던 손을 뗀 때(곧바로 따라오는 click 은 누르기가 아니다). */
function useSheetDrag(ref: { current: HTMLDialogElement | null }, on: boolean, close: { current: () => void }) {
  const dropped = useRef(-Infinity)
  useEffect(() => {
    const d = ref.current
    if (!on || !d) return
    let press: { x: number; y: number; slop: number; inBody: boolean; atTop: boolean; taken: boolean; trail: { y: number; t: number }[] } | null = null
    let backdrop = false
    // 본문 맨 위에서 시작한 당김의 첫 자리. 사파리는 첫 움직임 한 번으로 스크롤할지 정해 버려서, 그 뒤로는 막을 수 없다
    let pull: { x: number; y: number; el: Element } | null = null
    const atTopOf = (el: Element) => { for (let n: Element | null = el; n; n = n === d ? null : n.parentElement) if (n.scrollTop > 1) return false; return true }
    const move = (px: number) => { d.style.transform = px ? `translateY(${px}px)` : '' }
    const drop = () => { press = null; d.style.transition = 'transform .2s'; move(0) }
    const start = (e: TouchEvent) => {
      const t = e.touches[0], el = e.target as Element
      dropped.current = -Infinity
      backdrop = el === d && t.clientY < d.getBoundingClientRect().top
      if (press?.taken) drop()
      press = null
      pull = null
      // 겹친 물음 창, 글자 칸 · 고르기 칸의 손짓은 시트 것이 아니다
      if (e.touches.length > 1 || backdrop || el.closest('dialog') !== d || el.closest('input, select, textarea, [data-nodrag]')) return
      const atTop = atTopOf(el), inBody = !el.closest('[data-sheet-head]')
      if (inBody && atTop) pull = { x: t.clientX, y: t.clientY, el }
      press = { x: t.clientX, y: t.clientY, slop: el.closest('button, a') ? TAP_SLOP : SLOP, inBody, atTop, taken: false, trail: [] }
    }
    const drag = (e: TouchEvent) => {
      if (backdrop && e.cancelable) e.preventDefault()
      const p = press, t = e.touches[0]
      if (e.touches.length > 1 || (pull && !atTopOf(pull.el))) pull = null   // 손가락이 둘이거나 이미 넘겨 봤다
      if (!p) return
      if (e.touches.length > 1) return drop()
      if (!p.taken) {
        const r = sheetTakes(t.clientX - p.x, t.clientY - p.y, p.slop, p.inBody, p.atTop)
        if (r === 'wait') return
        if (r === 'leave' || !e.cancelable) { press = null; return }
        p.taken = true
        p.y = t.clientY   // 여기서부터 따라간다. 망설인 거리만큼 튀지 않게
        d.style.transition = 'none'
      }
      if (e.cancelable) e.preventDefault()
      p.trail = [...p.trail.filter(s => e.timeStamp - s.t < 100), { y: t.clientY, t: e.timeStamp }]
      move(dragOffset(t.clientY - p.y))
    }
    const end = (e: TouchEvent) => {
      const p = press, s = pull
      pull = null
      const { clientX: x, clientY: y } = e.changedTouches[0]
      if (!p?.taken) {
        press = null
        if (!s || e.type !== 'touchend' || !atTopOf(s.el) || window.getSelection()?.isCollapsed === false) return
        if (y - s.y < PULL || y - s.y <= Math.abs(x - s.x)) return
        dropped.current = e.timeStamp
        close.current()
        return
      }
      const shut = e.type === 'touchend' && shouldClose(dragOffset(y - p.y), d.offsetHeight, speedOf(p.trail, y, e.timeStamp))
      dropped.current = e.timeStamp
      drop()
      if (!shut) return
      d.style.transition = ''
      close.current()
    }
    d.addEventListener('touchstart', start, { passive: true })
    d.addEventListener('touchmove', drag, { passive: false })
    d.addEventListener('touchend', end)
    d.addEventListener('touchcancel', end)
    return () => {
      d.removeEventListener('touchstart', start)
      d.removeEventListener('touchmove', drag)
      d.removeEventListener('touchend', end)
      d.removeEventListener('touchcancel', end)
      d.style.transition = d.style.transform = ''
    }
  }, [ref, on, close])
  return dropped
}

// ── 네이버식 새 부품(기획 판 1 2-4) — S2 · S3 화면이 가져다 쓴다 ──────────────────

const BOX_FILL = { up: 'bg-up-fill', down: 'bg-down-fill', flat: 'bg-band text-ink-1' } as const
/**
 * 등락 상자(Badge): 60×32, r4, 상승 · 하락 채움(0 · 값 없음 = 보합 회색), 흰 글 12/600.
 * pct 가 있으면 등락률, 없으면 차이(diff) + unit — 금리는 %p 차이를 적는다(diff · decimals · unit='%p').
 */
export function ChangeBox({ pct, diff, decimals = 2, unit = '%p' }: { pct?: number | null; diff?: number | null; decimals?: number; unit?: string }) {
  const byPct = pct != null && Number.isFinite(pct)
  const v = byPct ? pct : diff
  const dir = changeDir(v, byPct ? 2 : decimals)
  const text = v == null || !Number.isFinite(v) ? '—' : byPct ? fmtPct(v) : `${fmtChange(v, null, decimals)}${unit}`
  return (
    <span className={`num shrink-0 inline-flex items-center justify-center min-w-[60px] h-8 px-1 rounded-badge text-12 font-semibold ${dir === 'flat' ? '' : 'text-on-fill'} ${BOX_FILL[dir]}`}>{text}</span>
  )
}

/** 칸 하나의 화면 값 · 등락 · 방향(멈춘 시세면 회색). StripItem 을 그리는 새 부품이 같이 쓴다. */
function cellOf(it: StripItem) {
  const v = scaled(it.value, it.scale), chg = scaled(it.change, it.scale)
  const stale = staleHours(it) != null
  const dir = stale ? 'flat' : it.changePct != null ? changeDir(it.changePct, 2) : changeDir(chg, it.decimals)
  return { v, chg, stale, dir }
}

/**
 * 지표 목록 줄(m04): 높이 65. 이름 18/500 + 시각 12 ink-3 / 값 17/700 + 차이 13 / 등락 상자.
 * to = 누르면 갈 곳(보통 `/i/${id}`). 줄 아래 1px 선(마지막 줄은 없음 — 부모 ul 에서 last).
 */
export function IndicatorRow({ item, to }: { item: StripItem; to?: string }) {
  const { v, chg, stale, dir } = cellOf(item)
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block text-18 font-medium leading-[22px] text-ink-1 [overflow-wrap:anywhere]">{item.short || item.label}</span>
        <span className="block mt-0.5 leading-4"><AsOfBadge asOf={item.asOf} state={item.state} liveUntil={item.liveUntil} srcAt={item.srcAt} live={item.liveBadge} /></span>
      </span>
      <span className="shrink-0 text-right">
        <span className={`block num text-17 font-bold leading-[22px] ${stale ? 'text-ink-3' : 'text-ink-1'}`}>{fmtNumber(v, item.decimals)}</span>
        <span className={`block num text-13 leading-4 ${DIR_TEXT[dir]}`}>{fmtChange(chg, null, item.decimals)}</span>
      </span>
      <ChangeBox pct={stale ? null : item.changePct} diff={stale ? null : chg} decimals={item.decimals} />
    </>
  )
  const cls = 'flex items-center gap-2.5 min-h-(--h-mi) py-2 no-underline'
  return (
    <li className="border-b border-line last:border-b-0">
      {to ? <Link to={to} className={cls}>{body}</Link> : <div className={cls}>{body}</div>}
    </li>
  )
}

/**
 * 그리드 카드(m03 · m04): 3열, 칸마다 이름 13 · 값 17/700(+ 단위) · 등락 13 · 시각 10. 테두리 없음.
 * 「상승/하락」 종목 수 칸(up · down 이 있는 칸 — 값 = 「상승/하락」, 등락 줄 = 「보합 n」)도 그린다.
 * to = 칸을 누르면 갈 곳, onSelect = 칸이 고르기 버튼(selected 칸 옅은 채움). 값이 없는 칸은 부르는 쪽이 뺀다.
 */
export function GridCells({ items, to, onSelect, selected, label }: {
  items: StripItem[]; to?: (it: StripItem) => string | undefined; onSelect?: (it: StripItem) => void; selected?: string | null; label?: string
}) {
  return (
    <ul aria-label={label} className="m-0 p-0 list-none grid grid-cols-3 gap-x-2 gap-y-3.5">
      {items.map(it => {
        const { v, chg, stale, dir } = cellOf(it)
        const breadth = it.up != null && it.down != null
        const unit = shownUnit(it)
        const on = selected != null && selected === it.id
        const body = (
          <>
            <span className="block text-13 font-medium text-ink-1 [overflow-wrap:anywhere]">{it.shortM || it.short || it.label}</span>
            <span className={`block num text-17 font-bold leading-[23px] ${stale ? 'text-ink-3' : 'text-ink-1'}`}>
              {breadth ? `${it.up}/${it.down}` : fmtNumber(v, it.decimals)}{unit && !breadth && <span className="ml-0.5 text-13 font-normal text-ink-3">{unit}</span>}
            </span>
            <span className={`block num text-13 font-medium ${breadth ? 'text-ink-2' : DIR_TEXT[dir]}`}>
              {breadth ? `보합 ${it.flat ?? '—'}` : chg != null ? fmtChange(chg, it.changePct, it.decimals) : it.changePct != null ? fmtPct(it.changePct) : ''}
            </span>
            <span className="block leading-4"><AsOfBadge asOf={it.asOf} state={it.state} liveUntil={it.liveUntil} srcAt={it.srcAt} live={it.liveBadge} size={10} /></span>
          </>
        )
        const href = to?.(it)
        const cls = `block w-full p-0 text-left no-underline rounded-btn ${on ? 'bg-fill' : ''}`
        return (
          <li key={it.id} className="min-w-0">
            {onSelect ? <button type="button" onClick={() => onSelect(it)} aria-pressed={on} className={`${cls} border-0 cursor-pointer text-ink-1 ${on ? '' : 'bg-transparent'}`}>{body}</button>
              : href ? <Link to={href} className={cls}>{body}</Link> : <div className={cls}>{body}</div>}
          </li>
        )
      })}
    </ul>
  )
}

/** 목록 셀 첫 글자 원에 쓸 글자: 로마자 이름은 앞 두 글자(대문자), 그 밖은 첫 글자. */
export const initialOf = (name: string) => (/^[A-Za-z]/.test(name) ? name.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() : name.trim().charAt(0))

/**
 * 목록 셀(List cell, 58) 값 한 벌 — home/parts ValueRows 와 같은 값. 펼친 구역의 목록(순위 표 폰 목록 · 매매중단 · 배당·실적 · 일정 …)도 이것을 쓴다.
 * CELL = 줄(높이 58 · 위아래 8 · 사이 12), CELL_AVATAR = 첫 글자 원 32, CELL_RANK = 순위 숫자 16/700,
 * CELL_NAME = 첫 줄 17/500, CELL_SUB = 둘째 줄 13 ink-3, CELL_VALUE = 오른쪽 값 17/700, CELL_CHG = 오른쪽 둘째 줄 13.
 * CELL_LINE = 글 목록(일정 · 공시처럼 이름 → 설명이 이어지는 줄)의 줄 사이 1px 선(지표 목록 줄 IndicatorRow · 뉴스 목록과 같은 선).
 */
// PC(980 이상)는 같은 칸의 표 줄 값(RankTable PC 표 · 순위 — 줄 37 · 14/500, 둘째 줄 12, 첫 글자 원 없음)으로 줄인다 — 표 카드 옆에서 17px 목록이 커 보이지 않게.
export const CELL = 'flex items-center gap-3 min-h-(--h-row) py-2 pc:min-h-(--h-tbl-row) pc:py-1.5'
export const CELL_AVATAR = 'size-8 shrink-0 inline-flex items-center justify-center rounded-full bg-band text-12 font-bold text-ink-2 pc:hidden'
export const CELL_RANK = 'w-5 shrink-0 num text-16 font-bold text-ink-1 text-center pc:text-14'
export const CELL_NAME = 'block text-17 font-medium leading-[22px] text-ink-1 pc:text-14 pc:leading-5'
export const CELL_SUB = 'block text-13 leading-[18px] text-ink-3 pc:text-12 pc:leading-[17px]'
export const CELL_VALUE = 'block num text-17 font-bold leading-[22px] text-ink-1 pc:text-14 pc:font-medium pc:leading-5'
export const CELL_CHG = 'block num text-13 leading-[18px]'
export const CELL_LINE = 'border-b border-line last:border-b-0'

/**
 * 2열 정보 칸(Key value grid — 종목 시세 · 투자 지표, m05 · p02): 폰 2열(칸 높이 42, 이름 14 ink-3 왼쪽 · 값 14/500 오른쪽),
 * PC 1열(줄 34 + 아래 선). cols={1} = 폰도 1열(알림 받는 곳). 값이 없으면 「—」를 넘긴다.
 */
export function KeyValueGrid({ rows, label, cols = 2 }: { rows: { key?: string; label: ReactNode; value: ReactNode }[]; label?: string; cols?: 1 | 2 }) {
  return (
    <dl aria-label={label} className={`m-0 grid ${cols === 1 ? 'grid-cols-1' : 'grid-cols-2'} gap-x-4 pc:grid-cols-1`}>
      {rows.map((r, i) => (
        <div key={r.key ?? i} className="flex items-center justify-between gap-2 min-h-[42px] text-14 pc:min-h-[34px] pc:border-b pc:border-ink-1/6 pc:last:border-b-0">
          <dt className="min-w-0 text-ink-3">{r.label}</dt>
          <dd className="m-0 num font-medium text-ink-1 text-right">{r.value}</dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * AI 상자(m01 「AI 요약」, m05 「왜 움직였나」, m03 「오늘 시황 한 장」): 채움 바탕 r12 · 안 여백 16.
 * 이름 13/700 + 시각 12 ink-3, 본문 15/700, 누를 곳(to · onClick)이 있으면 오른쪽 ›.
 */
export function AiBox({ label, time, children, to, onClick, expanded }: { /** 누르면 아래가 펴지는 단추일 때 펴짐 상태 */ expanded?: boolean; label: ReactNode; time?: ReactNode; children: ReactNode; to?: string; onClick?: () => void }) {
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block text-13 font-bold text-ink-1">{label}{time != null && <span className="ml-1.5 num text-12 font-normal text-ink-3">{time}</span>}</span>
        <span className="block mt-1 text-15 font-bold leading-[21px] text-ink-1 [overflow-wrap:anywhere]">{children}</span>
      </span>
      {(to || onClick) && <ChevronRight size={18} aria-hidden className="shrink-0 text-ink-3" />}
    </>
  )
  const cls = 'w-full flex items-center gap-2.5 p-4 rounded-inner bg-fill text-left no-underline'
  if (to) return <Link to={to} className={cls}>{body}</Link>
  if (onClick) return <button type="button" onClick={onClick} aria-expanded={expanded} className={`${cls} border-0 cursor-pointer`}>{body}</button>
  return <div className={cls}>{body}</div>
}
