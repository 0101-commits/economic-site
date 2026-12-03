// 홈에서 나눈 조각(판 2 과제 2 — 홈 줄이기). 홈 · 관심 · 발견 · 시장이 같은 것을 쓴다.
// 값 줄(ValueRows) · 분위기 5칸(MoodGrid) · 뉴스 목록(NewsList) · 렌즈 오늘(LensToday) · 오늘 바뀐 것(ChangedList) · 다가오는 일정(SchedList).
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import type { HomeLens, MoodItem, News, Sched, StripItem, Trigger } from '../../lib/bundle'
import { changeDir, fmtChange, fmtNumber, fmtPct, safeHref, scaled, shortDate } from '../../lib/format'
import { hhmm, type FeedRow } from '../../lib/alerts/v2'
import { AsOfBadge, Pill } from '../ui'
import { More, WatchStar } from '../panels'
import { LevelPill } from '../personal/bits'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const
const host = (u: string) => { try { return new URL(u).hostname.replace(/^www\./, '') } catch { return '' } }

/** 「더 보기」 줄 링크(회색 글 + 꺾쇠). */
export const MoreLink = ({ to, children, className = '' }: { to: string; children: ReactNode; className?: string }) => (
  <Link to={to} className={`inline-flex items-center text-13 text-ink-2 no-underline hover:text-ink-1 ${className}`}>{children}<ChevronRight size={14} aria-hidden /></Link>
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
 * 값 줄 목록(관심 · 최근 본): 별 | 이름(+ 기준 시각) | 값 · 등락. 줄을 누르면 상세. 토스 관심 목록처럼 이름 15 · 값 15 · 등락 13.
 * 값을 못 찾은 id 는 이름 자리에 id 를 둔다(지운 종목 · 아직 못 받은 값).
 */
export function ValueRows({ ids, items, watched, onWatch }: {
  ids: string[]
  items: Map<string, StripItem>
  watched?: (id: string) => boolean
  onWatch?: (id: string) => void
}) {
  return (
    <ul className="m-0 p-0 list-none">
      {ids.map(id => {
        const it = items.get(id)
        const name = it?.short || it?.label || id
        const v = it ? scaled(it.value, it.scale) : null, chg = it ? scaled(it.change, it.scale) : null
        const dir = it?.changePct != null ? changeDir(it.changePct, 2) : changeDir(chg, it?.decimals ?? 2)
        return (
          <li key={id} className="flex items-center gap-1">
            {onWatch && <WatchStar on={watched?.(id) ?? true} onToggle={() => onWatch(id)} label={name} className="shrink-0" />}
            <Link to={`/i/${encodeURIComponent(id)}`} className="min-w-0 flex-1 flex items-center gap-3 py-3 no-underline">
              <span className="min-w-0 flex-1">
                <span className="block text-15 font-bold text-ink-1 truncate">{name}</span>
                {it?.asOf && <span className="block leading-tight"><AsOfBadge asOf={it.asOf} state={it.state} liveUntil={it.liveUntil} /></span>}
              </span>
              {v != null && (
                <span className="shrink-0 text-right">
                  <span className="block num text-15 font-bold text-ink-1">{fmtNumber(v, it!.decimals)}</span>
                  <span className={`block num text-13 ${DIR_TEXT[dir]}`}>{it!.changePct != null ? fmtPct(it!.changePct) : fmtChange(chg, null, it!.decimals)}</span>
                </span>
              )}
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

/** 분위기 5칸(공포·탐욕 · VIX · V-KOSPI · MOVE · HY) — 등락은 1주 전 대비. 폰 3열 두 줄 · PC 5열. */
export function MoodGrid({ mood }: { mood: MoodItem[] }) {
  return (
    <ul className="m-0 p-0 list-none grid grid-cols-3 pc:grid-cols-5 gap-2">
      {mood.map(m => <MoodCell key={m.id} m={m} />)}
    </ul>
  )
}

/** 분위기 한 칸: 이름 + 기준 꼬리표 / 값 · 단위 · 1주 전 대비. 누르면 지표 상세. 단위는 %·%p 만 적는다(「지수 (S&P500 …)」 같은 설명은 title 로). */
function MoodCell({ m }: { m: MoodItem }) {
  const u = m.unit?.startsWith('%') ? m.unit.split(' ')[0] : ''
  const d = Math.max(m.decimals, 2)   // 1주 변화는 값보다 작아 값 자릿수로는 0 이 되기 쉽다(묶음도 둘째 자리까지 준다)
  return (
    <li className="min-w-0">
      <Link to={`/i/${m.id}`} title={m.unit ? `${m.label} · ${m.unit}` : m.label} className="fill-box block h-full p-3 no-underline">
        <span className="flex flex-wrap items-baseline gap-x-1.5 text-13 text-ink-2 [overflow-wrap:anywhere]">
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

/** 뉴스 목록: 제목(바깥 글은 새 탭) + 출처 · 날짜. */
export function NewsList({ news }: { news: News[] }) {
  return (
    <ul className="m-0 p-0 list-none">
      {news.map(n => {
        const href = safeHref(n.url)
        return (
          <li key={n.url} className="py-2.5 border-b border-line last:border-b-0">
            {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-15 text-ink-1 no-underline hover:underline">{n.title}</a>
              : <span className="text-15 text-ink-1">{n.title}</span>}
            <span className="block mt-0.5 text-12 text-ink-3">{host(n.url)}{n.date ? <> · <span className="num">{shortDate(n.date)}</span></> : null}</span>
          </li>
        )
      })}
    </ul>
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
