// 종목 차트 계산(판 2 과제 8 · 9) — 일봉 → 주봉 · 월봉, 이동평균 · 볼린저밴드 · RSI · MACD, 기간 수익률, 최고 · 최저.
// 지표는 늘 받은 봉 전체(1년이면 1년, 5년이면 5년)로 계산한 뒤 보이는 기간만 자른다 — 3달 칩에서도 120일 평균이 첫 봉부터 선다.
// 계산 방식(시험으로 고정): 이동평균 = 단순 평균 · 볼린저 = 20일 평균 ± 2 × 모표준편차 · RSI = 와일더 평활(첫 평균은 단순 평균) ·
// MACD = 12일 EMA − 26일 EMA, 신호선 = MACD 의 9일 EMA(EMA 첫 값은 앞 n 개 단순 평균).
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다(node --test 로 바로 돌린다 — ta.test.ts).
import { monthsBack } from './format.ts'

/** 일봉 한 개 — 거래소 날짜 · 시가 · 고가 · 저가 · 종가 · 거래량(없으면 null). */
export type Candle = { d: string; o: number; h: number; l: number; c: number; v: number | null }
export type Num = number | null
export type Cycle = 'D' | 'W' | 'M'
export type Span = '1w' | '3m' | '1y' | '5y'

export const SPANS: readonly { key: Span; label: string }[] = [
  { key: '1w', label: '1주' }, { key: '3m', label: '3개월' }, { key: '1y', label: '1년' }, { key: '5y', label: '5년' },
]
export const CYCLES: readonly { key: Cycle; label: string }[] = [{ key: 'D', label: '일' }, { key: 'W', label: '주' }, { key: 'M', label: '월' }]
/** 이동평균 4선(기획 판 2 과제 8 — 5 · 20 · 60 · 120). 색은 tokens.css --c-ma5 … --c-ma120. */
export const MA_DAYS = [5, 20, 60, 120] as const

/** 단순 이동평균 — 앞 n−1 칸은 null. */
export function sma(xs: number[], n: number): Num[] {
  const out: Num[] = []
  let sum = 0
  xs.forEach((x, i) => {
    sum += x
    if (i >= n) sum -= xs[i - n]
    out.push(i >= n - 1 ? sum / n : null)
  })
  return out
}

/** 지수 이동평균 — 앞의 빈 값(null)은 건너뛰고, 첫 값은 앞 n 개 단순 평균. */
export function ema(xs: Num[], n: number): Num[] {
  const out: Num[] = xs.map(() => null)
  const f = xs.findIndex(x => x != null)
  if (f < 0 || xs.length - f < n) return out
  const k = 2 / (n + 1)
  let e = 0
  for (let i = f; i < f + n; i++) e += xs[i] as number
  e /= n
  out[f + n - 1] = e
  for (let i = f + n; i < xs.length; i++) {
    const x = xs[i]
    if (x == null) continue
    e = x * k + e * (1 - k)
    out[i] = e
  }
  return out
}

/** 볼린저밴드 — 가운데 = n일 평균, 위 · 아래 = 평균 ± k × 표준편차(모표준편차). */
export function bollinger(xs: number[], n = 20, k = 2): { mid: Num; up: Num; lo: Num }[] {
  const mid = sma(xs, n)
  return xs.map((_, i) => {
    const m = mid[i]
    if (m == null) return { mid: null, up: null, lo: null }
    let v = 0
    for (let j = i - n + 1; j <= i; j++) v += (xs[j] - m) ** 2
    const sd = Math.sqrt(v / n)
    return { mid: m, up: m + k * sd, lo: m - k * sd }
  })
}

/** RSI(0~100) — 와일더 평활. 오른 폭 · 내린 폭이 모두 0 이면 50, 내린 폭만 0 이면 100. */
export function rsi(xs: number[], n = 14): Num[] {
  const out: Num[] = xs.map(() => null)
  if (xs.length <= n) return out
  let ag = 0, al = 0
  for (let i = 1; i <= n; i++) {
    const d = xs[i] - xs[i - 1]
    if (d > 0) ag += d; else al -= d
  }
  ag /= n; al /= n
  const val = () => (al === 0 ? (ag === 0 ? 50 : 100) : 100 - 100 / (1 + ag / al))
  out[n] = val()
  for (let i = n + 1; i < xs.length; i++) {
    const d = xs[i] - xs[i - 1]
    ag = (ag * (n - 1) + Math.max(d, 0)) / n
    al = (al * (n - 1) + Math.max(-d, 0)) / n
    out[i] = val()
  }
  return out
}

/** MACD — 빠른 EMA − 느린 EMA, 신호선 = MACD 의 EMA, 막대 = MACD − 신호선. */
export function macd(xs: number[], fast = 12, slow = 26, sig = 9): { macd: Num; signal: Num; hist: Num }[] {
  const f = ema(xs, fast), s = ema(xs, slow)
  const m: Num[] = xs.map((_, i) => (f[i] != null && s[i] != null ? (f[i] as number) - (s[i] as number) : null))
  const g = ema(m, sig)
  return m.map((v, i) => ({ macd: v, signal: g[i], hist: v != null && g[i] != null ? v - (g[i] as number) : null }))
}

const ms = (d: string) => Date.parse(d.slice(0, 10) + 'T00:00:00Z')
const iso = (t: number) => new Date(t).toISOString().slice(0, 10)
/** 그 날이 든 주의 월요일(거래소 날짜 기준). */
function weekKey(d: string): string {
  const t = ms(d), wd = (new Date(t).getUTCDay() + 6) % 7   // 월 = 0
  return iso(t - wd * 86_400_000)
}

/** 일봉 → 주봉(월요일 시작 주) · 월봉. 날짜 = 묶음 첫 봉 날짜, 시가 = 첫 봉, 종가 = 끝 봉, 고가 · 저가 = 최대 · 최소, 거래량 = 합(모두 없으면 null). */
export function resample(cs: Candle[], cyc: Cycle): Candle[] {
  if (cyc === 'D') return cs
  const key = cyc === 'W' ? weekKey : (d: string) => d.slice(0, 7)
  const out: Candle[] = []
  let k = ''
  for (const c of cs) {
    const kk = key(c.d)
    const last = out[out.length - 1]
    if (last && kk === k) {
      last.h = Math.max(last.h, c.h); last.l = Math.min(last.l, c.l); last.c = c.c
      if (c.v != null) last.v = (last.v ?? 0) + c.v
    } else {
      out.push({ ...c })
      k = kk
    }
  }
  return out
}

/**
 * 기간 칩의 자르는 날 — 끝 날짜에서 7일 · 3달 · 1년 · 5년 거꾸로. 이 날보다 뒤의 봉이 보인다(format.ts slicePeriods 와 같은 규칙).
 * 달 빼기는 monthsBack — 그 달에 같은 날이 없으면 말일(05-31 의 3달 전 = 02-28).
 */
export function spanCut(last: string, span: Span): string {
  const t = ms(last)
  if (span === '1w') return iso(t - 7 * 86_400_000)
  return iso(monthsBack(t, span === '3m' ? 3 : span === '1y' ? 12 : 60))
}

/** 보이는 첫 봉 자리(자르는 날보다 뒤의 첫 봉). 없으면 봉 개수. */
export const firstAfter = (cs: { d: string }[], cut: string) => {
  const i = cs.findIndex(c => c.d.slice(0, 10) > cut)
  return i < 0 ? cs.length : i
}

/**
 * 자르는 날 이후 수익률(%) — 기준 = 자르는 날 또는 그 앞의 마지막 값(카카오페이처럼 「그 전 종가 기준」).
 * 자료가 자르는 날보다 늦게 시작하면 첫 값이 7일 안일 때만 그것을 기준으로 쓴다(Yahoo 5년 응답은 하루 이틀 늦게 시작한다). 그 밖에는 null.
 */
export function returnSince(pts: readonly (readonly [string, number])[], cut: string): number | null {
  if (pts.length < 2) return null
  let base: number | null = null
  for (const [d, v] of pts) { if (d.slice(0, 10) <= cut) base = v; else break }
  if (base == null && ms(pts[0][0]) - ms(cut) <= 7 * 86_400_000) base = pts[0][1]
  const last = pts[pts.length - 1][1]
  return base != null && base > 0 ? (last / base - 1) * 100 : null
}

/** 흐름을 day(YYYY-MM-DD)까지만 — 거래정지 등으로 종목 마지막 날이 지수보다 앞이면 둘을 같은 기간으로 견준다. */
export const upTo = <T extends readonly [string, number]>(pts: readonly T[], day: string): T[] => pts.filter(([d]) => d.slice(0, 10) <= day)

/** 보이는 봉 가운데 최고가(고가) · 최저가(저가)의 자리와 값. */
export function extremes(cs: Candle[], from = 0): { hi: { i: number; v: number }; lo: { i: number; v: number } } | null {
  if (from >= cs.length) return null
  let hi = { i: from, v: cs[from].h }, lo = { i: from, v: cs[from].l }
  for (let i = from + 1; i < cs.length; i++) {
    if (cs[i].h > hi.v) hi = { i, v: cs[i].h }
    if (cs[i].l < lo.v) lo = { i, v: cs[i].l }
  }
  return { hi, lo }
}

/**
 * 52주 최저 · 최고 — 마지막 봉에서 365일 안 봉의 저가 최소 · 고가 최대(장중 값 — 차트 「최고 · 최저」와 같은 잣대).
 * 봉이 350일보다 짧게 걸치면 null(52주라고 부를 수 없다 — format.ts range52 와 같은 규칙).
 */
export function range52Ohlc(cs: Candle[] | null | undefined): { low: number; high: number } | null {
  if (!cs || cs.length < 2) return null
  const end = ms(cs[cs.length - 1].d)
  if (!(end - ms(cs[0].d) >= 350 * 86_400_000)) return null
  const cut = iso(end - 365 * 86_400_000)
  let low = Infinity, high = -Infinity
  for (const c of cs) if (c.d.slice(0, 10) > cut) { if (c.l < low) low = c.l; if (c.h > high) high = c.h }
  return high > low ? { low, high } : null
}
