// 공통 부품 — 화면은 이 부품과 토큰 클래스만 쓴다. 카드 테두리 · 그림자 · 그라데이션 금지(판 2 과제 1 — tokens.css 머리 주석).
// 구역 = Card(폰은 화면 끝까지 차고 위 띠 8px 로 갈림, PC 는 띠 색 바탕 위 흰 상자) · 구역 안 묶음 = fill-box(app.css) · 고르기 = 칩(SegBar).
// 장 상태 줄(MarketLine) · 값 시각 줄(DataTime) · 칸막이(Boundary)도 여기 — 홈 · 시장 머리와 패널 · 화면 단위가 같이 쓴다.
import { Component, Fragment, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type KeyboardEvent } from 'react'
import { RotateCw, TriangleAlert } from 'lucide-react'
import { fmtNumber, fmtChange, changeDir, asOfKind, asOfLabel, cellLabel, kindFromState, liveSrcLabel, staleHours, marketLines, mdHm, type Market } from '../lib/format'
import { krOpenDay, marketNow, useMeta } from '../lib/bundle'
import { countUse } from '../lib/usage'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/**
 * 구역 상자(토스 짜임). 폰(<980): 화면 끝까지 차고(main 여백 24 를 되돌림) 위에 8px 띠 — 구역 사이 띠는 이것 하나로 생긴다.
 * PC: 띠 색 바탕 위 흰 상자, 둥글기 16, 테두리 없음.
 * box = 홀로 선 상자(입장 · PIN · 다른 상자 안) — 끝까지 차지 않고 띠도 없다. dense = 구역 안 작은 값 칸(채움 상자).
 */
export const SECTION = 'ecom-card bg-card max-pc:-mx-6 max-pc:px-6 max-pc:pt-6 max-pc:pb-2 max-pc:border-t-8 max-pc:border-band pc:rounded-card pc:p-5'
export function Card({ title, children, dense, box, fill, scroll, className = '' }: {
  title?: ReactNode; children: ReactNode; dense?: boolean; box?: boolean; fill?: boolean; scroll?: boolean; className?: string
}) {
  // PC 전용: fill = 옆 칸과 같은 높이로 채움(부모 격자가 items-stretch), scroll = 높이는 옆 칸이 정하고 긴 목록은 안에서 내려감(옆 칸이 비어 보이지 않게 — 격자 안에서만 쓴다)
  const cls = `${dense ? 'fill-box p-3' : box ? 'ecom-card bg-card rounded-card p-5' : SECTION}${fill || scroll ? ' pc:h-full pc:flex pc:flex-col' : ''}`
  return (
    <section className={`${cls} ${className}`}>
      {title != null && <h3 className="m-0 mb-3 text-17 font-bold text-ink-1">{title}</h3>}
      {scroll ? <div className="pc:relative pc:flex-1 pc:min-h-64"><div className="pc:absolute pc:inset-0 pc:overflow-y-auto">{children}</div></div> : children}
    </section>
  )
}

/** 큰 숫자 한 덩어리: L 28(토스 큰 가격) · M 17 · S 15, 등락은 그 아래 한 줄. */
const NUM_SIZE = { L: 'text-28', M: 'text-17', S: 'text-15' } as const
export function NumBlock({ value, decimals = 0, chg, pct, size = 'M', unit, muted }: {
  value: number | null | undefined; decimals?: number; chg?: number | null; pct?: number | null; size?: keyof typeof NUM_SIZE; unit?: string
  /** 멈춘 시세(format.ts staleHours): 값 회색 · 등락 색 끔 */
  muted?: boolean
}) {
  return (
    <div className="min-w-0">
      <div className={`num font-bold leading-tight ${muted ? 'text-ink-3' : 'text-ink-1'} ${NUM_SIZE[size]}`}>
        {fmtNumber(value, decimals)}{unit && <span className="ml-0.5 text-13 font-normal text-ink-3">{unit}</span>}
      </div>
      {chg !== undefined && (
        <div className={`num text-13 mt-1 ${muted ? 'text-ink-3' : DIR_TEXT[changeDir(chg, decimals)]}`}>{fmtChange(chg, pct, decimals)}</div>
      )}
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

export function AsOfBadge({ asOf, state, liveUntil, srcAt, filled, now = new Date(), cell, live }: {
  asOf: string | null | undefined; state?: string; liveUntil?: string | null; srcAt?: string | null; filled?: boolean; now?: Date; cell?: boolean
  /** 근실시간 값을 얹은 칸(lib/live.ts liveBadge): 「실시간 14:03:21」 · 「3분 지연」 — 있으면 그 글이 배지다.
   *  칸 시각(cell, 띠 카드 — 작은 차트와 한 줄을 나눠 쓴다)에선 「실시간」 말을 빼고 시각만(장 상태 줄이 이미 말한다, 온 글은 title). */
  live?: string
}) {
  if (live) {
    const shown = cell && live.startsWith('실시간 ') ? live.slice(4) : live
    return <span className={`num text-12 ${live.endsWith('지연') ? 'text-warn' : 'text-ink-3'}`} title={shown !== live ? live : undefined}>{shown}</span>
  }
  const fromState = kindFromState(state, liveUntil, now)
  if (fromState === null) return null
  const kind = fromState ?? (asOf ? asOfKind(asOf, now, { filled }) : filled ? 'filled' : null)
  if (!kind || (kind !== 'filled' && !asOf)) return null
  const sh = staleHours({ state, srcAt, asOf }, now)
  if (sh != null) return <span className="num text-12 text-ink-3" title="장이 열려 있는데 원천 시각이 오래 그대로예요">{sh}시간 전 값</span>
  // 소스 시각을 아는 live 칸: 90초 안 = 「실시간」(칸 모드에선 장 상태 줄이 같은 말을 하니 숨김), 넘으면 「N분 지연」(주의색)
  const src = kind === 'live' && srcAt ? liveSrcLabel(srcAt, now) : null
  if (src) return src.late || !cell ? <span className={`num text-12 ${src.late ? 'text-warn' : 'text-ink-3'}`}>{src.text}</span> : null
  const ctx = marketNow()
  const c = cell && ctx ? cellLabel(kind, asOf || '', now, ctx) : null
  if (c && !c.text) return null
  const tone = kind === 'delayed' || c?.late ? 'text-warn' : 'text-ink-3'
  return <span className={`num text-12 ${tone}`} title={kind === 'filled' ? '이번에 못 받아 직전 값을 이어 쓴 값' : undefined}>{c ? c.text : asOfLabel(kind, asOf || '', now, krOpenDay(), ctx)}</span>
}

/**
 * 장 상태 줄(과제 4): 「국내 정규장 · 15:30 마감까지 55분」 「미국 장 닫힘 · 오늘 22:30 개장」 — 문구는 format.ts marketLines.
 * 남은 시간이 분 단위라 분이 바뀔 때마다 다시 판정하되, 글이 그대로면 상태를 바꾸지 않는다(가만히 있어야 하는 화면 — 다시 그리지 않게).
 * 점은 정규장일 때만 「정상」 초록(토큰 규칙: 초록은 상태 표시에만). 묶음에 market 이 없으면(data.json 폴백) 아무것도 그리지 않는다.
 */
export function MarketLine({ market }: { market: Market | null | undefined }) {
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
        <span key={l.key} className="inline-flex items-center gap-1.5 min-h-6 px-2.5 py-0.5 rounded-chip bg-ink-1/6 text-13 text-ink-2 tabular-nums">
          <span aria-hidden className={`size-2 shrink-0 rounded-full ${l.on ? 'bg-ok' : 'bg-ink-3'}`} />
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
 * 다시 시도 = 안쪽만 새로 만든다. resetKey 가 바뀌면(화면 주소) 오류를 풀고 다시 그린다. 사용 기록엔 자리(where)별 횟수만(lib/usage.ts errors).
 */
export class Boundary extends Component<{ where: string; screen?: boolean; resetKey?: string; children: ReactNode }, { err: boolean; n: number }> {
  state = { err: false, n: 0 }
  static getDerivedStateFromError() { return { err: true } }
  componentDidCatch() { countUse('errors', this.props.where) }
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
 * 고르기 버튼 줄. 한 줄에 7개까지만 둔다(넘치면 줄이 바뀐다 — 8개 이상이면 묶음을 나눌 것).
 * scroll = 줄을 바꾸지 않고 한 줄 가로 스크롤(좁은 화면의 자산군 줄). 가려진 쪽 끝을 흐리게 하고, 고른 버튼을 줄 가운데로 민다.
 * 칩(토스 짜임): 꺼짐 = 옅은 회색 채움(글 색 6% — 흰 구역 · 띠 바탕 어디서나 보인다) · 고름 = 글 색 채움 + 흰 글자 · 700. 테두리 없음.
 * 왼쪽·오른쪽 화살표로 옮긴다(라디오 묶음과 같은 키보드 규칙).
 */
export const CHIP_ON = 'bg-ink-1 text-card font-bold'
export const CHIP_OFF = 'bg-ink-1/6 text-ink-2 hover:text-ink-1'
export function SegBar<T extends string>({ options, value, onChange, label, scroll }: {
  options: readonly { key: T; label: string }[]; value: T; onChange: (key: T) => void; label: string; scroll?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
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
      className={scroll ? 'relative -my-1 p-1 flex flex-nowrap gap-1 overflow-x-auto [scrollbar-width:thin]' : 'flex flex-wrap gap-1'}>
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(o.key)}
            className={`h-8 px-3 rounded-chip text-13 whitespace-nowrap border-0 cursor-pointer ${on ? CHIP_ON : CHIP_OFF}`}>
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

/**
 * 화면 위 탭(판 2 — 시장 한눈에 · 뉴스 · 일정): 화면 내용을 통째로 바꾸는 탭이라 tablist · tab · aria-selected.
 * 고른 탭 = 굵은 글 + 아래 막대(글 색), 나머지 = 옅은 글. 좌우 화살표로 옮긴다.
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
    <div ref={ref} role="tablist" aria-label={label} onKeyDown={onKey} className="flex gap-5">
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1} onClick={() => onChange(o.key)}
            className={`relative h-10 px-0 border-0 bg-transparent cursor-pointer text-17 whitespace-nowrap ${on ? 'font-bold text-ink-1' : 'text-ink-3 hover:text-ink-2'}`}>
            {o.label}
            {on && <span aria-hidden className="absolute left-0 right-0 bottom-0 h-0.5 rounded-full bg-ink-1" />}
          </button>
        )
      })}
    </div>
  )
}

/** 상태 표시 알약: x 돌파(빨강) · n 주시(주황) · o 해당 없음(회색) · g 정상(초록). 테두리만 칠한다. */
const PILL = { x: 'text-up', n: 'text-warn', o: 'text-ink-3', g: 'text-ok' } as const
export function Pill({ tone, children }: { tone: keyof typeof PILL; children: ReactNode }) {
  return <span className={`inline-flex items-center h-5 px-2 rounded-chip border border-current text-12 whitespace-nowrap ${PILL[tone]}`}>{children}</span>
}

/** 아래에서 올라오는 시트 자리. 브라우저 기본 dialog 를 써서 Esc·초점 가두기를 그대로 얻는다. */
export function BottomSheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}
      className="m-0 mt-auto w-full max-w-none max-h-[80dvh] bg-card text-ink-1 border-0 rounded-t-[22px] px-6 pt-2.5 pb-6 backdrop:bg-ink-1/45 pc:mx-auto pc:max-w-[560px] pc:mb-auto pc:rounded-card">
      <div aria-hidden className="mx-auto mb-3 h-1 w-9 rounded-full bg-faint pc:hidden" />
      <div className="flex items-center justify-between mb-3">
        <h2 className="m-0 text-17 font-bold">{title}</h2>
        <button type="button" onClick={onClose} className="h-8 px-3 rounded-chip text-13 border-0 bg-ink-1/6 text-ink-2 cursor-pointer">닫기</button>
      </div>
      {children}
    </dialog>
  )
}

