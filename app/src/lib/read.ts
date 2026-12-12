// 읽는 값(read) — 거시 지표의 지수 · 금액 원값 대신 사람이 읽는 값(전년비 · 전월비 · 증감)을 화면에 쓴다.
// 값은 수집 단계(scripts/read_values.py)가 한 번 만들고 묶음 칸 read 로 온다 — 화면은 다시 계산하지 않는다(일정 · 카드 · 상세가 같은 숫자).
// 공식 발표값이 있으면 src = official, 지수로 계산했으면 calc(「계산」 꼬리표), 값이 없으면 why(「1년 전 값 미발표」).
import type { Pt } from './format'
import type { StripItem } from './bundle'

export type ReadCell = {
  b: string; word: string; short: string; value: number | null; unit: string; dec: number; sign: boolean
  src: 'official' | 'calc' | 'none'; lo?: number; ref?: string; why?: string
}
export type Read = {
  name?: string; ref: string; freq: 'M' | 'Q' | 'D'; released?: string; main: ReadCell; subs: ReadCell[]
  prev?: number | null; cons?: number | null; diff?: number | null; size?: string | null
  /** 자료 종류(속보 · 잠정 · 수정 …) — kindTag 로 꼬리표 글을 얻는다 */
  kind?: string
  series?: [string, number | null][]; rel?: [string, number | null, number | null][]; calc?: number
}

export const COUNTRY: Record<string, string> = { kr: '한국', us: '미국', eu: '유로', uk: '영국', de: '독일', jp: '일본', cn: '중국' }

/** 읽는 값 글: 부호(변화율 · 증감) · 자리수 · 단위. 범위면 「3.75~4.00%」. */
export function fmtRead(c: Pick<ReadCell, 'value' | 'dec' | 'sign' | 'unit' | 'b' | 'lo'>, withUnit = true): string {
  if (c.value == null || !Number.isFinite(c.value)) return '—'
  const n = (x: number) => x.toLocaleString('ko-KR', { minimumFractionDigits: c.dec, maximumFractionDigits: c.dec })
  const body = c.b === 'range' && c.lo != null ? `${n(c.lo)}~${n(c.value)}` : `${c.sign && c.value > 0 ? '+' : ''}${n(c.value)}`
  return withUnit && c.unit ? body + c.unit : body
}

/** 같은 기준 · 단위로 다른 값(지난 값 · 컨센서스)을 적을 칸 — 범위면 하단도 그 값에 맞춰 옮긴다(상단 4.25 → 4.00~4.25). */
export function cellAt(c: ReadCell, value: number | null | undefined): ReadCell {
  const v = value ?? null
  return { ...c, value: v, lo: c.b === 'range' && v != null && c.value != null && c.lo != null ? v - (c.value - c.lo) : c.lo }
}

/** 기준 기간 말: 2026-10 → 「10월분」 · 2026-Q3 → 「3분기」 · 2026-11-14 → 「11/14」. */
export function refLabel(ref?: string | null): string {
  if (!ref) return ''
  const q = /^(\d{4})-Q([1-4])$/.exec(ref)
  if (q) return `${q[2]}분기`
  const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ref)
  if (d) return `${+d[2]}/${+d[3]}`
  const m = /^(\d{4})-(\d{2})$/.exec(ref)
  return m ? `${+m[2]}월분` : ref
}

/**
 * 자료 종류 꼬리표 — 기간 옆에 붙는다(「11월분 속보」). 공식 속보 · 잠정치 · 수정치 · 월평균은 확정값과 다른 종류라 큰 숫자 옆에 밝힌다.
 * 영어 열쇠(flash · prelim · prelim20 · revised · monthavg)와 우리말 그대로 모두 받는다. 확정값 · 모르는 종류는 null.
 */
const KIND_TAG: Record<string, string> = {
  flash: '속보', 속보: '속보', prelim: '잠정', 잠정: '잠정', prelim20: '1~20일 잠정', '1~20일 잠정': '1~20일 잠정',
  revised: '수정', 수정: '수정', monthavg: '월평균', 월평균: '월평균',
}
export const kindTag = (kind?: string | null): string | null => (kind ? KIND_TAG[kind] ?? (/^1~\d+일 잠정$/.test(kind) ? kind : null) : null)

/** 발표일 말: 2026-11-10 → 「11/10 발표」. */
export const releasedLabel = (iso?: string) => (iso ? `${+iso.slice(5, 7)}/${+iso.slice(8, 10)} 발표` : '')

/** 지난 값 이름: 월 = 지난달 · 분기 = 지난 분기 · 일 = 직전. */
export const prevWord = (freq: Read['freq']) => (freq === 'Q' ? '지난 분기' : freq === 'D' ? '직전' : '지난달')

/** 컨센서스 대비 말: 「같음」 · 「0.1%p 높음」 · 「10.0만 명 많음」(+ 평소보다 크게 어긋나면 크기). 컨센서스가 없으면 null. */
export function consText(r: Read): string | null {
  if (r.cons == null || r.diff == null) return null
  if (Math.abs(r.diff) < 1e-9) return '같음'
  const pct = r.main.unit === '%'
  const amt = Math.abs(r.diff).toLocaleString('ko-KR', { minimumFractionDigits: r.main.dec, maximumFractionDigits: r.main.dec })
  const word = r.diff > 0 ? (pct ? '높음' : '많음') : (pct ? '낮음' : '적음')
  return `${amt}${pct ? '%p' : r.main.unit} ${word}`
}

/** 기간 열쇠 → 차트 날짜: 2026-10 → 2026-10-01 · 2026-Q3 → 2026-07-01. */
export function refDate(ref: string): string {
  const q = /^(\d{4})-Q([1-4])$/.exec(ref)
  if (q) return `${q[1]}-${String((+q[2] - 1) * 3 + 1).padStart(2, '0')}-01`
  return /^\d{4}-\d{2}$/.test(ref) ? `${ref}-01` : ref
}

export const readPts = (r?: Read): Pt[] => (r?.series ?? []).filter((p): p is [string, number] => p[1] != null).map(([k, v]): Pt => [refDate(k), v])

/** 나라 + 읽는 이름(「미국 소비자물가」). 나라를 모르면 이름만. */
export function readName(it: Pick<StripItem, 'label' | 'short'> & { country?: string; read?: Read }): string {
  const cn = COUNTRY[it.country ?? '']
  const nm = it.read?.name ?? it.short ?? it.label
  return cn && !nm.startsWith(cn) ? `${cn} ${nm}` : nm
}

/**
 * 읽는 값이 있는 칸을 화면 칸 모양으로(값 = 읽는 값 · 단위 · 자리수 · 시계열 = 읽는 값 시계열 · 등락 = 지난 값과의 차).
 * 띠 카드 · 큰 차트 · 부동산 카드가 이것을 그대로 그린다. read 가 없으면 그대로 돌려준다.
 */
export function asRead(it: StripItem): StripItem {
  const r = it.read
  if (!r || r.main.value == null) return it
  const pts = readPts(r)
  const name = readName(it)
  const d = r.main.dec
  return {
    ...it, label: name, short: name, shortM: name, value: r.main.value, scale: null, unit: r.main.unit || undefined, decimals: d,
    change: r.prev != null ? Math.round((r.main.value - r.prev) * 10 ** d) / 10 ** d : null, changePct: null,
    asOf: r.ref, series: pts.length ? pts : null, spark: pts.length ? pts.slice(-12).map(p => p[1]) : null,
  }
}

/** 읽는 값 칸의 둘째 줄: 「속보 · 전월비 · 지난달 +0.6%」. */
export const readLine = (r: Read): string =>
  [kindTag(r.kind), r.main.short, r.prev != null ? `${prevWord(r.freq)} ${fmtRead(cellAt(r.main, r.prev))}` : ''].filter(Boolean).join(' · ')

/**
 * 한 칸(지표 카드 · 관심 값 줄 · 관심 표)의 읽는 값 보기 — 큰 숫자 글 · 둘째 줄 · asRead 한 칸. 읽는 값이 없으면 null(원값 그대로 쓴다).
 * 세 곳이 이것 하나를 써야 같은 지표가 같은 숫자로 보인다 — 관심 목록만 원지수 · 원 등락률(「337.2 −0.08%」)을 보였다(2026-12 감사).
 */
export function readRow(it: StripItem | null | undefined): { item: StripItem; read: Read; value: string; line: string } | null {
  const r = it?.read
  if (!it || !r || r.main.value == null) return null
  return { item: asRead(it), read: r, value: fmtRead(r.main), line: readLine(r) }
}

// ── 「속보」 칩 — 일정에는 실제 값이 있는데 지표 카드의 기준 기간이 아직 그 전일 때(원천 반영 전) ─────────────────────
/** 같은 지표인지 가르는 묶음 이름 — 일정 이름(「CPI (전월비)」)과 읽는 이름(「소비자물가」)이 달라서 둘 다 같은 열쇠로 보낸다. */
const TOPICS: [string, RegExp][] = [['cpi', /CPI|소비자물가/], ['ppi', /PPI|생산자물가/], ['gdp', /GDP/], ['jobs', /실업률/], ['trade', /수출/], ['retail', /소매판매/], ['ip', /산업생산|산업활동/]]
const topicOf = (name: string) => TOPICS.find(([, re]) => re.test(name))?.[0] ?? name.replace(/\s+/g, '')
const refKind = (ref: string) => (/^\d{4}-Q[1-4]$/.test(ref) ? 'Q' : /^\d{4}-\d{2}$/.test(ref) ? 'M' : '')

export type PendingRelease = { ref: string; label: string }
/**
 * 이 지표의 기준 기간(read.ref)보다 새 기간의 실제 값이 일정에 이미 올라와 있으면 그 기간을 돌려준다(없으면 null).
 * 같은 나라 · 같은 지표 · 같은 주기(월 · 분기)의 일정만 본다 — 이름을 못 가리면 아무것도 말하지 않는다(안전).
 */
export function pendingRelease(it: { country?: string; read?: Read }, events: readonly { cc?: string; name: string; act?: string | null; ref?: string | null }[]): PendingRelease | null {
  const r = it.read
  const kind = r ? refKind(r.ref) : ''
  if (!r || !kind || !it.country) return null
  const key = topicOf(r.name ?? '')
  let best: string | null = null
  for (const e of events) {
    if (e.act == null || !e.ref || (e.cc ?? '').toLowerCase() !== it.country || refKind(e.ref) !== kind) continue
    const nm = COUNTRY[it.country] && e.name.startsWith(`${COUNTRY[it.country]} `) ? e.name.slice(COUNTRY[it.country].length + 1) : e.name
    if (topicOf(nm) !== key || e.ref <= r.ref || (best && e.ref <= best)) continue
    best = e.ref
  }
  if (!best) return null
  const q = /-Q([1-4])$/.exec(best)
  return { ref: best, label: `${q ? `${q[1]}분기` : `${+best.slice(5, 7)}월`} 발표됐지만 아직 자료에 들어오지 않음` }
}
