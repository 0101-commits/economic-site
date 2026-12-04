// 공통 패널 — 패널 머리 · 지표 띠 카드 · 순위 표 · 더 보기. ui.tsx 의 Card·AsOfBadge·BottomSheet·Boundary 위에 얹는다.
import { asRead, cellAt, fmtRead, kindTag, prevWord } from '../lib/read'
import { CalcTag } from './market/read'
import { Fragment, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ChevronDown, Star, type LucideIcon } from 'lucide-react'
import { AsOfBadge, BottomSheet, Boundary, Card, CELL, CELL_AVATAR, CELL_CHG, CELL_NAME, CELL_RANK, CELL_SUB, CELL_VALUE, initialOf } from './ui'
import { Sparkline } from './charts'
import { changeDir, fmtChange, fmtNumber, fmtPct, scaled, staleHours } from '../lib/format'
import { shownUnit, useBundleRev, type StripItem } from '../lib/bundle'
import { foldId, hiddenRows, isFolded, setFolded } from '../lib/fold'
import { isLiveKey, overlayItem } from '../lib/live'
import { useLive } from '../lib/liveStore'
import { countFold, countUse } from '../lib/usage'

const PC_MQ = '(min-width: 61.25rem)'   // app.css --breakpoint-pc 와 같은 값
const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/**
 * 패널: 머리(아이콘·제목 | 단위·출처·기준 시각 | 도구) + 본문.
 * fold = 접을 수 있음(머리 끝 화살표). 늘 펼친 채 시작하고, 사용자가 접은 것만 이 기기에 기억한다(lib/fold.ts).
 * 접기는 브라우저 기본 details 다(data-panel-fold = 첫 그림 접힘 0 게이트 tests/ui/foldzero.mjs 의 표식).
 * 본문은 칸막이(ui.tsx Boundary) 안에 있다 — 본문이 그리다 오류를 내도 머리와 다른 패널은 남는다(과제 10).
 */
/** id = 앵커(scrollIntoView 대상), top · flush = Card 와 같다(첫 구역 · 위 띠 없음). */
export function Panel({ id: anchor, top, flush, title, icon: Icon, unit, source, sourceBelow, asOf, state, liveUntil, srcAt, tools, fold, className = '', children }: {
  id?: string
  top?: boolean
  flush?: boolean
  title: ReactNode
  icon?: LucideIcon
  unit?: string
  source?: ReactNode
  /** 폰에서 출처를 제목 줄 대신 구역 아래에 */
  sourceBelow?: boolean
  asOf?: string | null
  state?: string
  liveUntil?: string | null
  srcAt?: string | null
  tools?: ReactNode
  fold?: boolean
  className?: string
  children: ReactNode
}) {
  const id = foldId(useLocation().pathname, typeof title === 'string' ? title : '')
  const [open, setOpen] = useState(() => !fold || !isFolded(id))
  const rev = useBundleRev()   // 새 묶음이 오면 오류 칸도 다시 그려 본다

  // 머리 = Card 제목 줄과 같은 값: 제목 20/700(PC 18/700) 왼쪽, 단위 · 출처 · 기준 시각은 오른쪽 끝 13/500 ink-3(Card 「더보기 ›」 자리), 접기 화살표는 그 뒤
  // sourceBelow = 폰에서 출처를 구역 아래 13 ink-3 한 줄로(긴 제목 + 긴 출처가 제목 줄을 두 줄로 넘기는 칸만 — 체결 상위 20 · 52주)
  const meta = !!(unit || source || asOf || state)
  const foot = source && sourceBelow ? <p className="pc:hidden m-0 mt-3 text-13 text-ink-3">{source}</p> : null
  const body = <Boundary where={id} resetKey={String(rev)}>{children}{foot}</Boundary>
  const head = (
    <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 ${open ? 'mb-3' : ''}`}>
      <h2 className="m-0 min-w-0 inline-flex items-center gap-1.5 text-20 leading-[26px] tracking-[-0.5px] font-bold text-ink-1 pc:text-18 pc:leading-6">{Icon && <Icon size={18} aria-hidden />}{title}</h2>
      {meta && (
        <span className="ml-auto flex flex-wrap items-center justify-end gap-x-2 text-13 font-medium leading-[19px] text-ink-3">
          {unit && <span>{unit}</span>}
          {source && <span className={sourceBelow ? 'max-pc:hidden' : undefined}>{source}</span>}
          <AsOfBadge asOf={asOf} state={state} liveUntil={liveUntil} srcAt={srcAt} size={13} />
        </span>
      )}
      {tools && <div className={`${meta ? '' : 'ml-auto'} flex items-center gap-1`}>{tools}</div>}
      {fold && <ChevronDown size={16} aria-hidden className={`${tools || meta ? '' : 'ml-auto'} shrink-0 text-ink-3 ${open ? 'rotate-180' : ''}`} />}
    </div>
  )
  if (!fold) return <Card id={anchor} top={top} flush={flush} className={className}>{head}{body}</Card>
  return (
    <Card id={anchor} top={top} flush={flush} className={className}>
      <details data-panel-fold open={open} onToggle={e => { const o = e.currentTarget.open; if (o !== open) { setOpen(o); setFolded(id, !o); countFold(id, o) } }}>
        <summary className="list-none cursor-pointer [&::-webkit-details-marker]:hidden">{head}</summary>
        {body}
      </details>
    </Card>
  )
}

const onPcChange = (f: () => void) => { const m = matchMedia(PC_MQ); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }
const isPc = () => matchMedia(PC_MQ).matches

/**
 * 더 보기: 긴 표 · 목록은 모바일(<980) 5행 · PC 10행까지, 끝에 「N행 더 보기」 — 누르면 그 자리에서 전부. children 이 보일 행으로 그린다.
 * 단추 = 폭 꽉 참 52 · r8 · band 바탕 · 17/500(네이버 「더보기」). 그 자리에서 펼치므로 화살표는 아래(›가 아니라 ∨).
 * name = 사용 기록(lib/usage.ts)에 남는 목록 이름, unit = 단추의 셈 단위(카드 격자는 「개」).
 */
/** 더 보기 단추 값(폭 꽉 참 52 · r8 · band · 17/500, PC 44 · 15) — 시장 폰 「더 보기」(옛 본문 펼치기)도 이 값. */
export const MORE_BTN = 'w-full inline-flex items-center justify-center gap-1 h-(--h-more) px-4 border-0 rounded-btn bg-band cursor-pointer text-17 font-medium text-ink-1 hover:bg-line pc:h-11 pc:text-15'
export function More<R>({ rows, children, name = '목록', unit = '행' }: { rows: R[]; children: (shown: R[]) => ReactNode; name?: string; unit?: string }) {
  const pc = useSyncExternalStore(onPcChange, isPc)
  const [all, setAll] = useState(false)
  const { pathname } = useLocation()
  const rest = all ? 0 : hiddenRows(rows.length, pc)
  return (
    <>
      {children(rest ? rows.slice(0, rows.length - rest) : rows)}
      {rest > 0 && (
        <button type="button" onClick={() => { setAll(true); countUse('more', foldId(pathname, name)) }} className={`${MORE_BTN} mt-2`}>
          <span className="num">{rest}</span>{unit} 더 보기<ChevronDown size={18} aria-hidden className="text-ink-3" />
        </button>
      )}
    </>
  )
}

/**
 * 지표 띠 카드: 이름·기준 시각 → 값 → 등락 → 이유 한 줄 + 작은 차트. 이름은 PC short · 모바일 shortM(8자 상한, 줄바꿈 없음).
 * onSelect 를 주면 카드가 고르기 버튼(selected = 검정 테두리), to 를 주면 링크. onWatch 를 주면 오른쪽 위에 별.
 * tag = 이름 옆 알약(홈 띠의 「관심」 칸). 알약이 붙은 이름은 PC 에서도 줄을 바꾼다(카드 폭을 넘지 않게).
 * 파생 칸: up·down 이 있으면 값 자리에 「상승/하락」 종목 수를 적는다.
 * 기준 시각은 칸 시각(AsOfBadge cell) — 장 상태 줄과 같은 말을 하는 값은 숨긴다(과제 4).
 * 모양(네이버): 폰 = 테두리 · 바탕 없음, 이름 13 → 값 17/700 → 등락 13 → 작은 선 110×34(옅은 채움 + 기준 점선) → 시각 10, 고른 것 = 옅은 채움.
 * PC = 흰 칸 + 1px 옅은 테두리 r8, 고른 것 = 검정 테두리. 폭은 부모(가로 띠 · 격자)가 정한다.
 */
export function StripCard({ item: given, selected, onSelect, to, watched, onWatch, tag }: {
  item: StripItem; selected?: boolean; onSelect?: () => void; to?: string; watched?: boolean; onWatch?: () => void; tag?: ReactNode
}) {
  // 근실시간 값(lib/live.ts): 지수 · 환율 · 원자재 · 비트코인 · 국내 종목 칸만, 원천 시각이 묶음보다 새로울 때만 얹는다
  const lv = useLive([given.id], !given.read && isLiveKey(given.id))
  const raw = overlayItem(given, lv.items.get(given.id), lv.at)
  // 읽는 값(거시 · 부동산): 지수 대신 전년비 · 전월비 · 증감을 큰 숫자로(lib/read.ts). 공식 발표값이 아니면 「계산」.
  const rd = raw.read && raw.read.main.value != null ? raw.read : undefined
  const item = rd ? asRead(raw) : raw
  const v = scaled(item.value, item.scale), chg = scaled(item.change, item.scale)
  const unit = rd ? undefined : shownUnit(item)
  const breadth = item.up != null && item.down != null
  const pctOnly = chg == null && !breadth && item.changePct != null   // 등락률만 있는 칸(홈 띠의 관심 종목)
  const stale = staleHours(item) != null   // 멈춘 시세 — 값 회색 · 등락 색 끔(결정 1)
  const dir = stale ? 'flat' : pctOnly ? changeDir(item.changePct, 2) : changeDir(chg, item.decimals)
  const name = item.short || item.label
  // 바뀐 값 1초 옅은 바탕(과제 5): 다시 읽기(rev)로 값이 바뀐 칸만 — 처음 그릴 때와 첫 화면 보관 값이 새 값으로 바뀔 때(rev 그대로)는 칠하지 않는다.
  // 칠은 app.css flash-up · flash-down(움직임 줄이기 설정이면 없음). key 를 바꿔 값 줄을 새로 만들어 애니메이션을 다시 건다.
  const rev = useBundleRev()
  const seen = useRef({ value: item.value, rev })
  const [flash, setFlash] = useState<{ dir: 'up' | 'down'; n: number } | null>(null)
  useEffect(() => {
    const was = seen.current
    if (item.value === was.value) return
    if (item.value != null && was.value != null && rev > was.rev) { const up = item.value > was.value; setFlash(f => ({ dir: up ? 'up' : 'down', n: (f?.n ?? 0) + 1 })) }
    seen.current = { value: item.value, rev }
  }, [item.value, rev])
  // 카드마다 같은 줄 구성: 이름 / 값 / 등락 / (폰) 작은 차트 / 기준 시각(+ PC 작은 차트) / 이유. 좁은 PC 8열에서도 줄이 섞이지 않게 고정한다.
  const body = (
    <>
      {/* PC 는 줄 고정(8열 정렬), 모바일 2열 격자(약 150px)에선 긴 이름을 자르지 않고 줄을 바꾼다(최장 데이터 게이트 360) */}
      <span className={`block text-13 font-medium text-ink-1 pc:text-ink-2 ${tag ? '' : 'pc:whitespace-nowrap'} [overflow-wrap:anywhere] ${onWatch ? 'pr-7' : ''}`}>
        <span className="hidden pc:inline">{name}</span>
        <span className="pc:hidden">{item.shortM || name}</span>
        {tag && <span className="ml-1 inline-flex align-middle">{tag}</span>}
      </span>
      <span key={flash?.n ?? 0} className={`block num mt-0.5 text-17 font-bold leading-[23px] ${stale ? 'text-ink-3' : 'text-ink-1'} rounded-inner ${flash ? `flash-${flash.dir}` : ''}`}>
        {breadth ? `${item.up}/${item.down}` : rd ? fmtRead(rd.main) : fmtNumber(v, item.decimals)}
        {unit && <span className="ml-0.5 text-13 font-normal text-ink-3">{unit}</span>}
      </span>
      {rd ? (
        <span className="block num text-13 text-ink-3">
          {[kindTag(rd.kind), rd.main.short, rd.prev != null ? `${prevWord(rd.freq)} ${fmtRead(cellAt(rd.main, rd.prev))}` : ''].filter(Boolean).join(' · ') || ' '}
          {rd.main.src === 'calc' && <span className="ml-1 align-middle"><CalcTag /></span>}
        </span>
      ) : (
        <span className={`block num text-13 font-medium ${DIR_TEXT[dir]}`}>
          {chg != null ? fmtChange(chg, item.changePct, item.decimals) : pctOnly ? fmtPct(item.changePct) : breadth ? `보합 ${item.flat ?? '—'}` : ' '}
        </span>
      )}
      {item.spark && item.spark.length >= 2 && (
        <span className="block mt-1.5 pc:hidden"><Sparkline values={item.spark} dir={dir} w={110} h={34} area fluid /></span>
      )}
      {/* 시각이 숨으면(칸 시각) PC 작은 차트는 오른쪽 자리에 그대로 */}
      <span className="flex items-center justify-between gap-2 min-h-4 mt-1">
        <AsOfBadge asOf={item.asOf} state={item.state} liveUntil={item.liveUntil} srcAt={item.srcAt} live={item.liveBadge} cell size={10} />
        <span className="hidden pc:block ml-auto"><Sparkline values={item.spark} dir={dir} /></span>
      </span>
      {/* 이유는 한 줄이 목표지만 PC 8열 카드(약 115px)엔 안 들어간다 — 자르지 않고 줄을 바꾼다 */}
      {(item.reason || item.reasonShort) && (
        <span className="block mt-1 text-12 leading-snug text-ink-3">
          <span className="hidden pc:inline">{item.reason || item.reasonShort}</span>
          <span className="pc:hidden">{item.reasonShort || item.reason}</span>
        </span>
      )}
    </>
  )
  const pad = 'flex flex-col justify-start w-full h-full p-3 text-left'   // 버튼은 내용을 세로 가운데에 두므로 위로 붙인다
  return (
    <div className={`relative h-full min-w-0 rounded-inner pc:rounded-btn pc:bg-card pc:border ${selected ? 'max-pc:bg-fill pc:border-ink-1' : 'pc:border-ink-1/8'}`}>
      {onSelect
        ? <button type="button" onClick={onSelect} aria-pressed={!!selected} className={`${pad} bg-transparent border-0 rounded-inner text-ink-1 cursor-pointer`}>{body}</button>
        : to ? <Link to={to} className={`${pad} no-underline text-ink-1 rounded-inner`}>{body}</Link>
          : <div className={pad}>{body}</div>}
      {onWatch && <WatchStar on={!!watched} onToggle={onWatch} label={name} className="absolute top-1.5 right-1.5" />}
    </div>
  )
}

/** 관심 별(토글). 담김 = 검정 채움. 띠 카드·표 행이 같이 쓴다. */
/** size = 별 크기(기본 15). 24 = 종목 · 지표 머리와 검색 · 목록 셀 오른쪽(m05 · m08 — 선 1.7, 꺼져도 ink-1). */
export function WatchStar({ on, onToggle, label, size = 15, className = '' }: { on: boolean; onToggle: () => void; label: string; size?: 15 | 24; className?: string }) {
  return (
    <button type="button" onClick={e => { e.stopPropagation(); onToggle() }} aria-pressed={on} aria-label={`${label} 관심 ${on ? '빼기' : '담기'}`}
      title={on ? '관심에서 빼기' : '관심에 담기'}
      className={`${size === 24 ? 'size-10' : 'size-8'} shrink-0 inline-flex items-center justify-center rounded-btn border-0 bg-transparent cursor-pointer ${on || size === 24 ? 'text-ink-1' : 'text-ink-3 hover:text-ink-1'} ${className}`}>
      <Star size={size} strokeWidth={size === 24 ? 1.7 : 2} aria-hidden fill={on ? 'currentColor' : 'none'} />
    </button>
  )
}

/**
 * 순위 표 열 정의. get = 정렬·기본 표시 값(숫자면 fmtNumber(decimals)), render = 칸 모양(없으면 get).
 * role = 모바일(<768) 2열 자리: name·sub 는 왼쪽 두 줄, value·change 는 오른쪽 두 줄. role 없는 열은 행을 누르면 시트에 나온다.
 */
export type Col<R> = {
  key: string
  label: string
  get: (r: R) => number | string | null | undefined
  render?: (r: R) => ReactNode
  num?: boolean
  decimals?: number
  role?: 'name' | 'sub' | 'value' | 'change'
}

// 빈 값은 뒤로(정렬 방향과 무관)
function cmp(a: unknown, b: unknown): number | null {
  const na = a == null || a === '', nb = b == null || b === ''
  if (na || nb) return na && nb ? 0 : null
  return typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), 'ko')
}

/**
 * 순위 표: 머리 28px(12/400 ink-3) · 줄 37(14/500) · 선 ink-1 10%, 숫자 열 오른쪽 정렬·고정폭, 빈칸 「—」, 머리 누르면 정렬(⇅ → ▼ → ▲ → 원래 순서).
 * lead = 행 앞 칸(관심 별 등 버튼 자리). 모바일은 2열로 접고 행을 누르면 BottomSheet 에 나머지 열.
 * onPick 을 주면 행 누르기 = 그 행 고르기(selectedKey 와 rowKey 가 같은 행이 옅은 바탕). 모바일도 시트 대신 onPick 이다.
 * 행이 많으면 More(모바일 5 · PC 10행 + 「N행 더 보기」) — 정렬은 전체 행에 먼저 건다.
 * 행 전체가 마우스 자리이고, 키보드·읽기 도구용으로 이름 칸 내용을 버튼으로 감싼다(핸들러 없이 행으로 버블링).
 * note = 행 아래 회색 한 줄(발견 거래대금의 「왜 움직였나」). 표(768 이상)는 표 폭 전체를 쓰는 둘째 줄로 — 이름 칸 폭을 늘리지 않는다. 폰 목록은 이름 아래 두 줄까지.
 */
export function RankTable<R>({ cols, rows, rowKey, lead, label, onPick, selectedKey, note, rank }: {
  cols: Col<R>[]; rows: R[]; rowKey: (r: R) => string; lead?: (r: R) => ReactNode; label: string
  onPick?: (r: R) => void; selectedKey?: string | null; note?: (r: R) => ReactNode
  /** 폰 목록 줄 앞 순위 숫자(1부터 — 순위 목록만) */
  rank?: boolean
}) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null)
  const [sheet, setSheet] = useState<R | null>(null)
  const shown = useMemo(() => {
    const c = sort && cols.find(x => x.key === sort.key)
    if (!sort || !c) return rows
    return [...rows].sort((a, b) => {
      const va = c.get(a), vb = c.get(b), r = cmp(va, vb)
      return r == null ? (va == null || va === '' ? 1 : -1) : r * sort.dir
    })
  }, [rows, cols, sort])
  const cycle = (k: string) => setSort(s => (!s || s.key !== k ? { key: k, dir: -1 } : s.dir === -1 ? { key: k, dir: 1 } : null))
  const cell = (c: Col<R>, r: R): ReactNode => {
    if (c.render) return c.render(r) ?? '—'
    const v = c.get(r)
    return v == null || v === '' ? '—' : typeof v === 'number' ? fmtNumber(v, c.decimals ?? 0) : v
  }
  const text = (c: Col<R> | undefined, r: R) => { const v = c?.get(r); return v == null || v === '' ? '—' : typeof v === 'number' ? fmtNumber(v, c!.decimals ?? 0) : v }
  const by = (role: Col<R>['role']) => cols.find(c => c.role === role)
  const [nameC, subC, valueC, changeC] = [by('name'), by('sub'), by('value'), by('change')]
  const rest = cols.filter(c => !c.role)
  const pickC = nameC ?? cols[0]
  const isOn = (r: R) => selectedKey != null && rowKey(r) === selectedKey

  return <More rows={shown} name={label}>{vis => (
    <div className="min-w-0">
      <div className="table-box hidden md:block">
        <table className="w-full border-collapse text-14 font-medium">
          <caption className="sr-only">{label}</caption>
          <thead>
            <tr className="h-(--h-tbl-head) border-b border-ink-1/10">
              {lead && <th scope="col" className="w-8 p-0"><span className="sr-only">관심</span></th>}
              {cols.map(c => {
                const on = sort?.key === c.key
                return (
                  <th key={c.key} scope="col" aria-sort={on ? (sort!.dir === 1 ? 'ascending' : 'descending') : 'none'}
                    className={`px-2 py-0 font-normal text-12 text-ink-3 whitespace-nowrap ${c.num ? 'text-right' : 'text-left'}`}>
                    <button type="button" onClick={() => cycle(c.key)}
                      className={`h-(--h-tbl-head) inline-flex items-center gap-1 p-0 border-0 bg-transparent cursor-pointer text-12 ${on ? 'text-ink-1 font-bold' : 'font-normal text-ink-3 hover:text-ink-1'}`}>
                      {c.label}<span aria-hidden className="text-10">{on ? (sort!.dir === 1 ? '▲' : '▼') : '⇅'}</span>
                    </button>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {vis.map(r => {
              const on = isOn(r)
              const nt = note?.(r)
              const pick = `${onPick ? 'cursor-pointer hover:bg-ink-3/5' : ''} ${on ? 'bg-ink-3/10' : ''}`
              return (
                <Fragment key={rowKey(r)}>
                  <tr onClick={onPick && (() => onPick(r))}
                    className={`h-(--h-tbl-row) border-b border-ink-1/10 ${nt ? 'md:border-b-0' : 'last:border-b-0'} ${pick}`}>
                    {lead && <td className="w-8 p-0">{lead(r)}</td>}
                    {cols.map(c => (
                      <td key={c.key} className={`px-2 py-1 ${c.num ? 'text-right num' : ''}`}>
                        {onPick && c === pickC
                          ? <button type="button" aria-pressed={on} className={`p-0 border-0 bg-transparent text-left cursor-pointer ${on ? 'font-bold' : ''}`}>{cell(c, r)}</button>
                          : cell(c, r)}
                      </td>
                    ))}
                  </tr>
                  {nt && (
                    <tr onClick={onPick && (() => onPick(r))} className={`hidden md:table-row border-b border-ink-1/10 last:border-b-0 ${pick}`}>
                      {lead && <td className="p-0" />}
                      <td colSpan={cols.length} className="px-2 pt-0 pb-2 text-12 leading-snug text-ink-3 [overflow-wrap:anywhere]">{nt}</td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* 폰 목록 = 목록 셀(ui.tsx CELL — 홈 · 순위 ValueRows 와 같은 값): 순위 숫자(rank) + 첫 글자 원 32 + 이름 17/500 · 둘째 줄 13 + 오른쪽 값 17/700 · 등락 13, 줄 선 없음 */}
      <ul className="md:hidden m-0 p-0 list-none" aria-label={label}>
        {vis.map((r, i) => {
          const nt = note?.(r)
          const name = String(text(nameC, r))
          const inner = (
            <>
              {rank && <span className={CELL_RANK}>{i + 1}</span>}
              <span aria-hidden className={CELL_AVATAR}>{initialOf(name)}</span>
              <span className="min-w-0 flex-1">
                <span className={`${CELL_NAME} [overflow-wrap:anywhere]`}>{text(nameC, r)}</span>
                {subC && <span className={`${CELL_SUB} num`}>{cell(subC, r)}</span>}
                {nt && <span className="block mt-0.5 text-13 leading-[18px] text-ink-3 line-clamp-2 [overflow-wrap:anywhere]">{nt}</span>}
              </span>
              <span className="shrink-0 self-center text-right">
                {valueC && <span className={CELL_VALUE}>{cell(valueC, r)}</span>}
                {changeC && <span className={CELL_CHG}>{cell(changeC, r)}</span>}
              </span>
            </>
          )
          const row = `flex-1 min-w-0 ${CELL} text-left`
          const on = isOn(r)
          return (
            <li key={rowKey(r)} className={`flex items-center gap-1 ${on ? 'bg-ink-3/10' : ''}`}>
              {lead?.(r)}
              {onPick || rest.length
                ? <button type="button" onClick={() => (onPick ? onPick(r) : setSheet(r))} aria-pressed={onPick ? on : undefined}
                  className={`${row} bg-transparent border-0 cursor-pointer`}>{inner}</button>
                : <div className={row}>{inner}</div>}
            </li>
          )
        })}
      </ul>
      <BottomSheet open={sheet != null} onClose={() => setSheet(null)} title={sheet != null ? String(text(nameC, sheet)) : label}>
        {sheet != null && (
          <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-3 text-15">
            {rest.map(c => (
              <Fragment key={c.key}>
                <dt className="text-ink-3">{c.label}</dt>
                <dd className={`m-0 ${c.num ? 'text-right num' : ''}`}>{cell(c, sheet)}</dd>
              </Fragment>
            ))}
          </dl>
        )}
      </BottomSheet>
    </div>
  )}</More>
}
