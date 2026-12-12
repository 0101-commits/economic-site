// 홈에서 나눈 조각(판 2 과제 2 — 홈 줄이기). 홈 · 관심 · 발견 · 시장이 같은 것을 쓴다.
// 값 줄(ValueRows) · 묻기 알약(AskBar) · 분위기 5칸(MoodGrid) · 렌즈 오늘(LensToday) · 오늘 바뀐 것(ChangedList) · 다가오는 일정(SchedList).
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Info } from 'lucide-react'
import type { HomeLens, MoodItem, Sched, StripItem, Trigger } from '../../lib/bundle'
import { changeDir, fmtChange, fmtNumber, fmtPct, scaled, shortDate, staleHours } from '../../lib/format'
import { isStockId } from '../../lib/detail'
import { readRow } from '../../lib/read'
import { CalcTag } from '../market/read'
import { hhmm, type FeedRow } from '../../lib/alerts/v2'
import { AsOfBadge, initialOf, Pill } from '../ui'
import { More, WatchStar } from '../panels'
import { LevelPill } from '../personal/bits'
import { GlossSheet } from '../detail/Gloss'
import { glossOf } from '../../lib/glossary'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/** 「더 보기」 줄 링크(회색 글 13/500 + 꺾쇠 — 구역 머리 「더보기 ›」와 같은 모양, ui.tsx SeeMore). */
export const MoreLink = ({ to, children, className = '' }: { to: string; children: ReactNode; className?: string }) => (
  <Link to={to} className={`inline-flex items-center gap-0.5 text-13 font-medium text-ink-3 no-underline hover:text-ink-1 ${className}`}>{children}<ChevronRight size={16} aria-hidden /></Link>
)


/** 빈 칸 안내: 굵은 한 줄 + 회색 설명 + 길잡이 링크(토스 빈 화면). */
export function EmptyNote({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="py-6 flex flex-col items-center gap-1 text-center">
      <p className="m-0 text-15 font-bold text-ink-1">{title}</p>
      {children && <p className="m-0 text-13 text-ink-3">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

/**
 * 값 줄 목록 = 네이버 목록 셀(List cell, 관심 · 최근 본 · 순위): 줄 58. 순위(있을 때 16/700) + 첫 글자 원(32) + 이름 17/500,
 * 그 아래 둘째 줄 13 ink-3(종목 = 코드 + 기준 시각, 지표 = 기준 시각 — sub 로 바꿀 수 있다) | 값 17/700 · 등락률 13 | 별(있을 때).
 * 줄을 누르면 상세. 값을 못 찾은 id 는 이름 자리에 id 를 둔다(지운 종목 · 아직 못 받은 값).
 * 거시 지표는 지표 카드와 같은 읽는 값(readRow — 「+0.4%」 · 「전월비 · 지난달 +0.6%」)을 쓴다. 원지수 · 원 등락률을 쓰면
 * 같은 지표가 카드와 다른 숫자로 보인다(2026-12 감사: 관심 「337.2 −0.08%」 · 카드 「+0.4% 전월비」).
 */
export function ValueRows({ ids, items, watched, onWatch, note, rank, sub }: {
  ids: string[]
  items: Map<string, StripItem>
  watched?: (id: string) => boolean
  onWatch?: (id: string) => void
  /** 둘째 줄 아래 회색 한 줄(관심 탭의 「왜 움직였나」) */
  note?: (id: string) => string | null | undefined
  /** 줄 앞 순위 숫자(1부터) */
  rank?: boolean
  /** 둘째 줄을 바꾼다(없으면 종목 코드 + 기준 시각) */
  sub?: (id: string) => ReactNode
}) {
  return (
    <ul className="m-0 p-0 list-none">
      {ids.map((id, i) => {
        const rr = readRow(items.get(id))
        const it = rr ? rr.item : items.get(id)
        const name = it?.short || it?.label || id
        const v = it ? scaled(it.value, it.scale) : null, chg = it ? scaled(it.change, it.scale) : null
        const stale = staleHours(it) != null   // 멈춘 시세 — 값 회색 · 등락 색 끔(결정 1)
        const dir = stale ? 'flat' : it?.changePct != null ? changeDir(it.changePct, 2) : changeDir(chg, it?.decimals ?? 2)
        const nt = note?.(id)
        const second = sub ? sub(id) : (
          <>
            {isStockId(id) && <span className="num">{id}</span>}
            {it?.asOf && <AsOfBadge asOf={it.asOf} state={it.state} liveUntil={it.liveUntil} srcAt={it.srcAt} live={it.liveBadge} size={13} />}
          </>
        )
        return (
          <li key={id} className="flex items-center gap-1">
            <Link to={`/i/${encodeURIComponent(id)}`} className="min-w-0 flex-1 flex items-center gap-3 min-h-(--h-row) py-2 no-underline">
              {rank && <span className="w-5 shrink-0 num text-16 font-bold text-ink-1 text-center">{i + 1}</span>}
              <span aria-hidden className="size-8 shrink-0 inline-flex items-center justify-center rounded-full bg-band text-12 font-bold text-ink-2">{initialOf(name)}</span>
              <span className="min-w-0 flex-1">
                <span className="block text-17 font-medium leading-[22px] text-ink-1 ellipsis-ok">{name}</span>
                <span className="flex flex-wrap items-center gap-x-1.5 text-13 leading-[18px] text-ink-3">{second}</span>
                {nt && <span className="block mt-0.5 text-13 text-ink-3 line-clamp-1">{nt}</span>}
              </span>
              {rr ? (
                <span className="shrink-0 text-right">
                  <span className={`block num text-17 font-bold leading-[22px] ${stale ? 'text-ink-3' : 'text-ink-1'}`}>{rr.value}</span>
                  <span className="flex items-center justify-end gap-1 num text-13 leading-[18px] text-ink-3">{rr.line}{rr.read.main.src === 'calc' && <CalcTag />}</span>
                </span>
              ) : v != null && (
                <span className="shrink-0 text-right">
                  <span className={`block num text-17 font-bold leading-[22px] ${stale ? 'text-ink-3' : 'text-ink-1'}`}>{fmtNumber(v, it!.decimals)}</span>
                  <span className={`block num text-13 leading-[18px] ${DIR_TEXT[dir]}`}>{it!.changePct != null ? fmtPct(it!.changePct) : fmtChange(chg, null, it!.decimals)}</span>
                </span>
              )}
            </Link>
            {onWatch && <WatchStar on={watched?.(id) ?? true} onToggle={() => onWatch(id)} label={name} size={24} className="-mr-2" />}
          </li>
        )
      })}
    </ul>
  )
}

/**
 * 묻기 알약(m01 「오늘 시장에 대해 묻기」): 높이 46 · r23 · 1px 옅은 테두리, 오른쪽 초록 「묻기」 알약.
 * 보내기는 부르는 쪽(onSubmit — 빈 글이면 부르지 않는다). busy 면 단추를 막는다.
 */
export function AskBar({ value, onChange, onSubmit, busy, placeholder = '오늘 시장에 대해 묻기', label = '묻기' }: {
  value: string; onChange: (v: string) => void; onSubmit: (v: string) => void; busy?: boolean; placeholder?: string; label?: string
}) {
  const send = (e: FormEvent) => { e.preventDefault(); const q = value.trim(); if (q && !busy) onSubmit(q) }
  return (
    <form onSubmit={send} className="flex items-center gap-2 h-[46px] pl-4 pr-1.5 rounded-[23px] border border-ink-1/15 bg-card focus-within:border-accent">
      <input value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className="min-w-0 flex-1 h-full p-0 border-0 bg-transparent text-16 text-ink-1 placeholder:text-ink-3 outline-none focus-visible:outline-none" />
      <button type="submit" disabled={busy || !value.trim()}
        className="shrink-0 h-[34px] px-4 rounded-chip border-0 bg-accent text-on-accent text-13 font-bold cursor-pointer disabled:opacity-50 disabled:cursor-default">{label}</button>
    </form>
  )
}

/** 분위기 5칸(공포·탐욕 · VIX · V-KOSPI · MOVE · HY) — 등락은 1주 전 대비. 폰 3열 두 줄 · PC 5열.
 *  칸 오른쪽 위 (i) 단추 = 용어 설명 시트(판 2 과제 9 — 뜻 · 쉬운 풀이 · 지금 값 · 함께 볼 지표). 칸을 누르면 지표 상세. */
export function MoodGrid({ mood }: { mood: MoodItem[] }) {
  const [info, setInfo] = useState<string | null>(null)
  const now = Object.fromEntries(mood.map(m => [m.id, m.value != null ? `${fmtNumber(m.value, m.decimals)}${m.unit?.startsWith('%') ? m.unit.split(' ')[0] : ''}` : undefined]))
  return (
    <>
      <ul className="m-0 p-0 list-none grid grid-cols-3 pc:grid-cols-5 gap-2">
        {mood.map(m => <MoodCell key={m.id} m={m} onInfo={glossOf(m.id) ? () => setInfo(m.id) : undefined} />)}
      </ul>
      <GlossSheet id={info} onClose={() => setInfo(null)} now={now} />
    </>
  )
}

/** 분위기 한 칸: 이름 + 기준 꼬리표 / 값 · 단위 · 1주 전 대비. 누르면 지표 상세. 단위는 %·%p 만 적는다(「지수 (S&P500 …)」 같은 설명은 title 로). */
function MoodCell({ m, onInfo }: { m: MoodItem; onInfo?: () => void }) {
  const u = m.unit?.startsWith('%') ? m.unit.split(' ')[0] : ''
  const d = Math.max(m.decimals, 2)   // 1주 변화는 값보다 작아 값 자릿수로는 0 이 되기 쉽다(묶음도 둘째 자리까지 준다)
  return (
    <li className="min-w-0 relative">
      {/* 설명 단추는 링크 밖(링크 안 단추는 HTML 이 막는다) — 칸 오른쪽 위에 겹쳐 놓고, 이름 줄은 그만큼 비운다 */}
      {onInfo && (
        <button type="button" onClick={onInfo} aria-label={`${m.short || m.label} 뜻 보기`}
          className="absolute top-1.5 right-1.5 z-10 size-7 inline-flex items-center justify-center rounded-full border-0 bg-transparent text-ink-3 hover:text-ink-1 cursor-pointer">
          <Info size={15} aria-hidden />
        </button>
      )}
      <Link to={`/i/${m.id}`} title={m.unit ? `${m.label} · ${m.unit}` : m.label} className="fill-box block h-full p-3 no-underline">
        <span className={`flex flex-wrap items-baseline gap-x-1.5 text-13 text-ink-2 [overflow-wrap:anywhere] ${onInfo ? 'pr-6' : ''}`}>
          <span className="hidden pc:inline">{m.short || m.label}</span>
          <span className="pc:hidden">{m.shortM || m.short || m.label}</span>
          <AsOfBadge asOf={m.asOf} state={m.state} />
        </span>
        <span className="flex flex-wrap items-baseline gap-x-1.5">
          <span className="num text-15 font-bold text-ink-1">{fmtNumber(m.value, m.decimals)}{u && <span className="ml-0.5 text-12 font-normal text-ink-3">{u}</span>}</span>
          <span className={`num text-13 ${DIR_TEXT[changeDir(m.change, d)]}`}>{fmtChange(m.change, null, d)}</span>
        </span>
      </Link>
    </li>
  )
}

/** 렌즈 오늘: 위험 점수 · 30일 변화 · 움직이는 사슬 수 → 돌파 · 주시 줄 → 지금 사슬. */
export function LensToday({ lens }: { lens: HomeLens }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-13 text-ink-2">위험 점수</span>
        <span className="num text-22 font-bold text-ink-1">{fmtNumber(lens.score)}</span>
        {lens.delta30d != null && <span className={`num text-13 ${DIR_TEXT[changeDir(lens.delta30d, 1)]}`}>30일 {fmtChange(lens.delta30d, null, 1)}</span>}
        {lens.hotChains != null && <span className="text-13 text-ink-3">움직이는 사슬 {lens.hotChains}개</span>}
      </div>
      <ul className="m-0 p-0 list-none flex flex-col gap-2">
        {[...lens.breach.map(t => ['x', t] as const), ...lens.watch.map(t => ['n', t] as const)].map(([tone, t]) => <TriggerRow key={`${tone}-${t.id}`} tone={tone} t={t} />)}
        {lens.chain && (
          <li className="flex flex-wrap items-center gap-x-2 gap-y-1 text-13">
            <Pill tone="o">사슬</Pill>
            <span className="font-bold text-ink-1">{lens.chain.label}</span>
            <span className="inline-flex flex-wrap items-center gap-x-1 text-13 text-ink-2">
              {lens.chain.steps.map((st, i) => (
                <span key={i} className="inline-flex items-center gap-x-1">
                  {i > 0 && <ChevronRight size={12} aria-hidden className="text-ink-3" />}
                  <span className={st.id === lens.chain!.hotStep ? 'font-bold text-ink-1' : undefined}>{st.label}</span>
                </span>
              ))}
            </span>
            {lens.chain.n != null && <span className="text-12 text-ink-3">글 {lens.chain.n}편{lens.chain.lastDate ? ` · 최근 ${shortDate(lens.chain.lastDate)}` : ''}</span>}
          </li>
        )}
      </ul>
    </div>
  )
}

/** 렌즈 트리거 한 줄: 알약(돌파 x · 주시 n) + 이름 + 지금 값 + 기준과 거리. */
function TriggerRow({ tone, t }: { tone: 'x' | 'n'; t: Trigger }) {
  const u = t.unit === '%' || t.unit === '엔' ? t.unit : ''
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-1 text-13">
      <Pill tone={tone}>{t.stateLabel ?? (tone === 'x' ? '돌파' : '주시')}</Pill>
      <span className="text-ink-1">{t.label}</span>
      <span className="num font-bold text-ink-1">{`${fmtNumber(t.value, 2)}${u}`}</span>
      <span className="text-13 text-ink-3">기준 <span className="num">{`${fmtNumber(t.level, 2)}${u}`}</span>{t.distancePct != null && <> · <span className="num">{fmtPct(t.distancePct)}</span></>}</span>
    </li>
  )
}

/** 오늘 바뀐 것(알림 원장 오늘 행): 시각 | 제목 | 단계. */
export function ChangedList({ rows }: { rows: FeedRow[] }) {
  return (
    <ul className="m-0 p-0 list-none">
      {rows.map(x => (
        <li key={x.key} className="border-b border-line last:border-b-0">
          <Link to={x.to ?? '/alerts'} className="flex items-start gap-3 py-2 no-underline">
            <span className="w-10 shrink-0 num text-13 text-ink-3">{hhmm(x.at)}</span>
            <span className="min-w-0 flex-1 text-15 text-ink-1 line-clamp-2 [overflow-wrap:anywhere]">{x.title}</span>
            <LevelPill level={x.level} />
          </Link>
        </li>
      ))}
    </ul>
  )
}

// 일정에 섞여 오는 종목 공시(kind) → 알약 글자. 이름은 묶음이 「종목 제목」으로 붙여 준다. 순서(날짜·시각)도 묶음이 정한다.
const CORP_KIND: Record<string, string> = { dividend: '배당', earnings: '실적' }
type SchedRow = Sched & { kind?: string | null; code?: string | null }

/** 다가오는 일정: 날짜(오늘은 「오늘」) · 시각 | 이름(+ 공시 알약) | 중요도 별. 길면 더 보기. */
export function SchedList({ rows, today }: { rows: Sched[]; today?: string }) {
  return (
    <More rows={rows as SchedRow[]}>{shown => (
      <ul className="m-0 p-0 list-none">
        {shown.map((e, i) => (
          <li key={`${e.date}-${e.name}-${i}`} className="flex items-baseline gap-3 py-2 border-b border-line last:border-b-0">
            <span className="w-[5.5rem] shrink-0 num text-13 text-ink-3">{`${e.date === today ? '오늘' : shortDate(e.date)}${e.time ? ` ${e.time}` : ''}`}</span>
            <span className="flex-1 min-w-0 text-15 text-ink-1">
              {e.kind && CORP_KIND[e.kind] && <span className="mr-1.5"><Pill tone="o">{CORP_KIND[e.kind]}</Pill></span>}
              {e.name}{e.approx ? <span className="text-ink-3"> (추정)</span> : null}
            </span>
            {!!e.stars && <span className="shrink-0 text-12 text-ink-3" aria-label={`중요도 ${e.stars}`}>{'★'.repeat(e.stars)}</span>}
          </li>
        ))}
      </ul>
    )}</More>
  )
}
