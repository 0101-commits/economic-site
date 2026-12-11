// 투자자별 순매수(수급) 상세 계산 — 지표 상세 /i/flow_* 의 전용 화면이 쓴다. node --test 로 바로 돈다(타입 표기 외 TS 전용 문법 없음).
// 단위는 억원, 행은 날짜 오름차순 {d, retail, foreign, inst}. 묶음 market-flows views.investorDaily(없으면 옛 views.investors 표).

export type Who = 'retail' | 'foreign' | 'inst'
export type FlowRow = { d: string; retail: number | null; foreign: number | null; inst: number | null }
export type FlowPeriod = '1w' | '1m' | '3m' | '1y'

export const WHO_LABEL: Record<Who, string> = { retail: '개인', foreign: '외국인', inst: '기관' }
export const WHO_ORDER: Who[] = ['retail', 'foreign', 'inst']
export const FLOW_PERIODS: readonly { key: FlowPeriod; label: string }[] = [
  { key: '1w', label: '1주' }, { key: '1m', label: '1개월' }, { key: '3m', label: '3개월' }, { key: '1y', label: '1년' },
]
const DAYS: Record<FlowPeriod, number> = { '1w': 5, '1m': 21, '3m': 63, '1y': 250 }

/** 지표 id → 투자자 · 5일 누적 여부. 수급 상세가 아닌 id 는 null. */
export function flowId(id: string): { who: Who; five: boolean } | null {
  const m = /^flow_(foreign|inst|retail)(_5d)?$/.exec(id)
  return m ? { who: m[1] as Who, five: !!m[2] } : null
}

const nf = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 })
/** 부호 붙은 정수: +6,572 · −77,332 · 0. 값이 없으면 —. 마이너스는 − (U+2212). */
export function signed(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const r = Math.round(v)
  return r > 0 ? `+${nf.format(r)}` : r < 0 ? `−${nf.format(-r)}` : '0'
}
/** 부호 없는 정수 + 마이너스만(눈금 · 52주). */
export function plain(v: number): string {
  const r = Math.round(v)
  return r < 0 ? `−${nf.format(-r)}` : nf.format(r)
}
/** 방향 글자색 클래스(상승 = 빨강, 하락 = 파랑). */
export const signClass = (v: number | null | undefined): string => (v == null || Math.round(v) === 0 ? 'text-ink-2' : v > 0 ? 'text-up' : 'text-down')

/** 묶음 → 시장별 행. investorDaily 가 있으면 그것, 없으면 옛 investors 표(코스피만). */
export function marketRows(views: { investorDaily?: { markets?: Record<string, FlowRow[]> }; investors?: { columns?: string[]; rows?: (string | number | null)[][] } } | null | undefined): Record<string, FlowRow[]> {
  const md = views?.investorDaily?.markets
  if (md && Object.values(md).some(r => r?.length)) {
    const out: Record<string, FlowRow[]> = {}
    for (const [k, v] of Object.entries(md)) if (v?.length) out[k] = v
    return out
  }
  const t = views?.investors
  if (!t?.rows?.length) return {}
  const cols = t.columns ?? ['date', 'foreign', 'inst', 'retail']
  const at = (k: string) => cols.indexOf(k)
  const n = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
  return { KOSPI: t.rows.slice(-260).map(r => ({ d: String(r[at('date')]), retail: n(r[at('retail')]), foreign: n(r[at('foreign')]), inst: n(r[at('inst')]) })) }
}

/** 기간에 드는 끝 행들(오름차순). */
export const periodRows = (rows: FlowRow[], p: FlowPeriod): FlowRow[] => rows.slice(-DAYS[p])

/** 끝 n 일 합. n 일이 안 되거나 빈 값이 끼면 null(모자란 합계를 내놓지 않는다). */
export function sumLast(rows: FlowRow[], who: Who, n: number): number | null {
  const s = rows.slice(-n)
  if (s.length < n || s.some(r => r[who] == null)) return null
  return s.reduce((a, r) => a + (r[who] as number), 0)
}

/** 52주(약 250거래일) 최저 · 최고. 값이 없으면 null. */
export function flowRange(rows: FlowRow[], who: Who): { low: number; high: number } | null {
  const v = rows.slice(-250).map(r => r[who]).filter((x): x is number => x != null)
  return v.length ? { low: Math.min(...v), high: Math.max(...v) } : null
}

/** 막대 차트 세로 눈금: 0 을 지나는 보기 좋은 간격으로 [min, max] 를 덮는다. */
export function niceTicks(lo: number, hi: number, want = 4): number[] {
  const min = Math.min(lo, 0), max = Math.max(hi, 0)
  const span = max - min || 1
  const raw = span / want, pow = 10 ** Math.floor(Math.log10(raw)), f = raw / pow
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * pow
  const out: number[] = []
  for (let t = Math.floor(min / step) * step; t <= Math.ceil(max / step) * step + step / 2; t += step) out.push(Math.round(t * 1e6) / 1e6)
  return out
}

/** 2026-12-03 → 12/3 */
export const md = (d: string): string => { const m = /^\d{4}-(\d{2})-(\d{2})/.exec(d); return m ? `${+m[1]}/${+m[2]}` : d }
