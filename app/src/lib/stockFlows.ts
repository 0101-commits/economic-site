// 종목별 투자자 매매동향(종목 상세 「수급」 탭) — 볼 때 조회. node --test 로 바로 돈다.
// 원천 둘: ① 묶음 market-flows views.stocks(토스 수집기가 모으는 종목만, 최근 20거래일) ② Worker GET /flows?code=(네이버 증권
// 모바일 JSON, 무키 · 비공식, 최근 60거래일 — cloudflare-worker/worker.js handleFlows). 같은 날짜는 ①이 이긴다(공식 Open API).
// /flows 가 없으면(Worker 배포 전 — 옛 Worker 는 모르는 경로에 404 가 아니라 200 상태 응답 {ok, service} 를 준다) Worker 일반 프록시로 같은 원천을 받아 같은 규칙(parseNaverTrend = worker flowsParse)으로 읽는다.
// 단위는 둘 다 주. 외국인 보유율은 % 로 맞춘다(토스 fholdRate 는 비율 0.0008 = 0.08%, 네이버는 "46.06%").
import { WORKER } from './personal/remote.ts'

export type StockFlowRow = { d: string; retail: number | null; foreign: number | null; inst: number | null; fhold: number | null; src: 'bundle' | 'naver' }

const num = (s: unknown): number | null => {
  if (typeof s === 'number') return Number.isFinite(s) ? s : null
  const t = String(s ?? '').replace(/[,\s%+]/g, '')
  return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : null
}
const hold = (v: number | null): number | null => (v != null && v >= 0 && v <= 100 ? v : null)
const byDate = (a: { d: string }, b: { d: string }) => (a.d < b.d ? -1 : a.d > b.d ? 1 : 0)
const empty = (r: StockFlowRow) => r.retail == null && r.foreign == null && r.inst == null

/** 네이버 trend 응답 → 날짜 오름차순 행. 배열이 아니면 null. 다른 코드 · 날짜 꼴이 다른 행 · 세 값이 다 빈 행은 버린다. */
export function parseNaverTrend(j: unknown, code: string): StockFlowRow[] | null {
  if (!Array.isArray(j)) return null
  const by = new Map<string, StockFlowRow>()
  for (const r of j as Record<string, unknown>[]) {
    const b = String(r?.bizdate ?? '')
    if (!r || r.itemCode !== code || !/^\d{8}$/.test(b)) continue
    const row: StockFlowRow = { d: `${b.slice(0, 4)}-${b.slice(4, 6)}-${b.slice(6)}`, retail: num(r.individualPureBuyQuant),
      foreign: num(r.foreignerPureBuyQuant), inst: num(r.organPureBuyQuant), fhold: hold(num(r.foreignerHoldRatio)), src: 'naver' }
    if (!empty(row)) by.set(row.d, row)
  }
  return [...by.values()].sort(byDate)
}

/** Worker /flows 응답 → 행. 코드가 다르거나 모양이 아니면 null. */
export function parseFlowsReply(j: unknown, code: string): StockFlowRow[] | null {
  const o = j as { code?: string; rows?: Record<string, unknown>[] } | null
  if (!o || o.code !== code || !Array.isArray(o.rows)) return null
  return o.rows
    .filter(r => typeof r?.d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(r.d as string))
    .map(r => ({ d: r.d as string, retail: num(r.retail), foreign: num(r.foreign), inst: num(r.inst), fhold: hold(num(r.fhold)), src: 'naver' as const }))
    .filter(r => !empty(r))
    .sort(byDate)
}

/** 묶음 종목 칸(investor 행 + columns) → 행. fholdRate 는 비율이라 100 을 곱한다. */
export function bundleRows(investor: (string | number | null)[][] | undefined, columns?: string[]): StockFlowRow[] {
  const cols = columns ?? ['date', 'foreign', 'inst', 'retail', 'fholdRate']
  const at = (r: (string | number | null)[], k: string) => (cols.indexOf(k) >= 0 ? r[cols.indexOf(k)] : null)
  const out: StockFlowRow[] = []
  for (const r of investor ?? []) {
    const d = String(at(r, 'date') ?? '')
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) continue
    const fr = num(at(r, 'fholdRate'))
    const row: StockFlowRow = { d, retail: num(at(r, 'retail')), foreign: num(at(r, 'foreign')), inst: num(at(r, 'inst')), fhold: hold(fr == null ? null : fr * 100), src: 'bundle' }
    if (!empty(row)) out.push(row)
  }
  return out.sort(byDate)
}

/** 두 원천 합치기: 날짜마다 한 행, 같은 날짜는 묶음(토스) 행. 날짜 오름차순. */
export function mergeFlows(bundle: StockFlowRow[], fetched: StockFlowRow[]): StockFlowRow[] {
  const by = new Map<string, StockFlowRow>()
  for (const r of fetched) by.set(r.d, r)
  for (const r of bundle) by.set(r.d, r)
  return [...by.values()].sort(byDate)
}

/** 머리 꼬리표 「12/3 마감」 · 「12/4 장중 잠정」. 토스 수집기는 장중에도 그날 행을 싣는다(12-04 13:45 스냅샷 실측) —
 *  마지막 행이 묶음의 오늘(KST) 행이고 묶음이 live 이거나 15:30 전이면 잠정. 네이버 행은 마감 뒤 값만 있다. */
export function flowLabel(last: Pick<StockFlowRow, 'd' | 'src'>, state?: string, now = Date.now()): string {
  const k = new Date(now + 9 * 3600e3)
  const prelim = last.src === 'bundle' && last.d === k.toISOString().slice(0, 10) && (state === 'live' || k.getUTCHours() * 60 + k.getUTCMinutes() < 930)
  const m = /^\d{4}-(\d{2})-(\d{2})$/.exec(last.d)
  return `${m ? `${+m[1]}/${+m[2]}` : last.d} ${prelim ? '장중 잠정' : '마감'}`
}

const nf = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 })
/** 표 칸 주 수(부호 붙음): 1만 미만은 그대로(+1,234), 그 위는 만 단위(+146.9만 · −270만). 값이 없으면 —. 마이너스는 − (U+2212). */
export function sharesShort(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const r = Math.round(v), a = Math.abs(r), s = r > 0 ? '+' : r < 0 ? '−' : ''
  if (!a) return '0'
  return a < 1e4 ? `${s}${nf.format(a)}` : `${s}${nf.format(a < 1e6 ? Math.round(a / 1e3) / 10 : Math.round(a / 1e4))}만`
}
/** 막대 눈금(부호는 마이너스만): 1만 미만 그대로, 그 위 만 단위. */
export const sharesTick = (v: number): string => (v < 0 ? '−' : '') + sharesShort(Math.abs(v)).replace(/^\+/, '')

// ── 받기 ─────────────────────────────────────────────
const naverUrl = (code: string) => `https://m.stock.naver.com/api/stock/${encodeURIComponent(code)}/trend?pageSize=60`
const keep = new Map<string, { until: number; rows: StockFlowRow[] }>()
let noRoute = false   // 이 탭에서 /flows 가 404 이거나 /flows 모양이 아니었다(Worker 배포 전) — 다시 묻지 않고 일반 프록시로 받는다

/** 국내 종목 코드 → 네이버 행(볼 때 조회). 서버가 준 보관 끝(until)까지 이 탭에서도 다시 묻지 않는다. 못 받으면 예외. */
export async function fetchStockFlows(code: string, now = Date.now()): Promise<StockFlowRow[]> {
  const hit = keep.get(code)
  if (hit && now < hit.until) return hit.rows
  let rows: StockFlowRow[] | null = null, until = now + 10 * 60e3
  if (!noRoute) {
    const r = await fetch(`${WORKER}/flows?code=${encodeURIComponent(code)}`, { signal: AbortSignal.timeout(10_000) })
    if (r.status === 404) noRoute = true
    else if (!r.ok) throw new Error(`flows ${r.status}`)
    else {
      const j = await r.json() as { until?: string }
      rows = parseFlowsReply(j, code)
      if (!rows) noRoute = true
      const u = Date.parse(j.until ?? '')
      if (rows && Number.isFinite(u) && u > now) until = u
    }
  }
  if (noRoute) {
    const r = await fetch(`${WORKER}/?url=${encodeURIComponent(naverUrl(code))}`, { signal: AbortSignal.timeout(10_000) })
    if (!r.ok) throw new Error(`proxy ${r.status}`)
    rows = parseNaverTrend(await r.json(), code)
  }
  if (!rows) throw new Error('flows shape')
  keep.set(code, { until, rows })
  return rows
}
