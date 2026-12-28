// 근실시간 값(기획 단계 3) — Worker GET /live 가 주는 칸(원천 시각 t 가 붙은 마지막 값)을 화면 칸에 얹는 규칙.
// 순수 함수만(화면 · 저장소 · fetch 없음 — node --test 로 바로 돈다). 받기 · 훅은 liveStore.ts.
// 규칙:
//   • 얹는 때 = 원천 시각이 묶음 칸 시각보다 새로울 때만(liveWins). 아니면 묶음 값 그대로.
//     장이 닫힌 칸(closed)이 묶음과 같은 값이면 얹지 않는다 — 묶음 표기(「12/2 종가」)가 더 많은 것을 말한다.
//   • 배지 = 원천 시각과 지금의 차이: 90초 안 「실시간 HH:MM:SS」, 그 밖 「N분 지연」(WTI 「10분 지연」).
//     장이 닫힌 칸은 배지 없이 묶음 규칙(ui.tsx AsOfBadge)대로.
//   • 얹지 않는 칸: 읽는 값(read) · 단위를 바꾼 칸(scale) · 상승/하락 수 칸(breadth).
//   • /live 가 3번 내리 실패하면 얹기를 멈추고(묶음 값으로) 60초마다 다시 본다(pollPlan).
// 칸 이름 = 묶음 id(kospi · sp500 · usdkrw · wti · gold · vix · btc(달러) …) + 국내 종목 코드. 자가검사: npm test --prefix app (live.test.ts)
import type { StripItem } from './bundle'
import type { Quote } from './personal/calc'
import { parseAsOf, SRC_DELAY_MS } from './format.ts'

/** /live 한 칸. p 값 · c 전일 대비 · cp 등락률(%, 금리는 null) · t 원천 시각(ISO) · closed = 원천이 장 닫힘이라 한 값. */
export type LiveItem = { p: number; c: number | null; cp: number | null; t: string; src: string; delayMin?: number; closed?: boolean }

/** 국내 종목 코드 꼴 — personal/remote.ts watchKind 의 국내 꼴과 같다(Worker live.js LIVE_CODE 도 같다). */
export const LIVE_KR = /^\d[0-9A-Z]{5}$/
/** Worker 가 늘 주는 띠 칸(묶음 id) — cloudflare-worker/live.js NAVER_KR · NAVER_US · YAHOO_MACRO · 업비트와 같은 이름. */
export const LIVE_MARKET_KEYS: ReadonlySet<string> = new Set(['kospi', 'kosdaq', 'kospi200f', 'sp500', 'nasdaq', 'dji', 'sox', 'usdkrw', 'wti', 'gold', 'vix', 'dxy_idx', 'us10y', 'btc', 'btc_krw',
  'nikkei', 'hsi', 'shanghai', 'silver', 'copper', 'natgas', 'brent', 'platinum', 'palladium', 'gasoline', 'heatingoil', 'coffee'])
/** 10년 시장 금리 칸(Worker live.js CNBC_10Y) — 공식 곡선 값과 기준이 달라 묶음 칸에 얹지 않고 따로 보인다. */
export const MARKET_10Y: readonly (readonly [string, string])[] = [['m10y_us', '미국'], ['m10y_kr', '한국'], ['m10y_jp', '일본'], ['m10y_de', '독일'], ['m10y_uk', '영국']]
/** 근실시간 값이 올 수 있는 칸인가(띠 칸 · 국내 종목 코드). 아니면 그 화면은 /live 를 묻지 않는다. */
export const isLiveKey = (id: string): boolean => LIVE_MARKET_KEYS.has(id) || LIVE_KR.test(id)
export const LIVE_MAX_CODES = 60
export const LIVE_FRESH_MS = 90_000
export const LIVE_POLL_MS = 10_000
export const LIVE_RETRY_MS = 60_000
export const LIVE_FAIL_MAX = 3

const fin = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** /live 응답 → 칸 지도. 값이 0 이하 · 시각을 못 읽는 칸은 버린다(지어내지 않는다). */
export function parseLive(j: unknown): Map<string, LiveItem> {
  const out = new Map<string, LiveItem>()
  const items = (j as { items?: unknown } | null)?.items
  if (!items || typeof items !== 'object') return out
  for (const [k, v] of Object.entries(items as Record<string, Record<string, unknown> | null>)) {
    const p = fin(v?.p), t = typeof v?.t === 'string' ? v.t : null
    if (p == null || p <= 0 || !t || Number.isNaN(Date.parse(t))) continue
    const d = fin(v?.delayMin)
    out.set(k, { p, c: fin(v?.c), cp: fin(v?.cp), t, src: typeof v?.src === 'string' ? v.src : '', ...(d ? { delayMin: d } : {}), ...(v?.closed === true ? { closed: true } : {}) })
  }
  return out
}

/**
 * 근실시간 값을 쓸까: 원천 시각이 묶음 칸 시각(asOf — 날짜만이면 한국 0시)보다 새로울 때만. 묶음 시각이 없으면 쓴다.
 * 장이 닫힌 값이 묶음 값과 같으면(decimals 자리까지) 쓰지 않는다.
 */
export function liveWins(lv: LiveItem, asOf: string | null | undefined, value: number | null | undefined, decimals = 6): boolean {
  const t = Date.parse(lv.t)
  if (Number.isNaN(t)) return false
  if (asOf) {
    const b = parseAsOf(asOf).getTime()
    if (!Number.isNaN(b) && t <= b) return false
  }
  if (lv.closed && value != null && Math.abs(lv.p - value) < 0.5 * 10 ** -decimals) return false
  return true
}

const KST_HMS = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
/** 배지 글: 장 닫힌 칸은 null(묶음 배지 규칙), 원천 시각이 90초 안이면 「실시간 HH:MM:SS」(한국 시각), 아니면 「N분 지연」. */
export function liveBadge(lv: LiveItem, now: number): string | null {
  if (lv.closed) return null
  const t = Date.parse(lv.t)
  if (Number.isNaN(t)) return null
  const age = now - t
  // 묶음 길 배지(format.ts liveSrcLabel)와 같은 세 단: 90초 안 실시간 · 5분 안 시각만(값 서버 주기 안의 나이) · 그 뒤 원천 지연
  if (age < SRC_DELAY_MS) return `실시간 ${KST_HMS.format(t)}`   // 90초~5분은 값 서버 주기 안의 나이라 원천 지연이 아니다
  return `${Math.max(1, Math.round(age / 60_000))}분 지연`
}

/** 띠 칸 하나에 얹는다. 얹지 않으면 같은 객체를 돌려준다(화면이 다시 그릴 일을 만들지 않게). */
export function overlayItem(it: StripItem, lv: LiveItem | undefined, now: number): StripItem {
  if (!lv || it.read || it.scale || it.up != null) return it
  if (!liveWins(lv, it.asOf, it.value, it.decimals)) return it
  if (lv.c == null && lv.cp == null && it.changePct != null) return it   // 기준가를 못 정한 값이 묶음의 등락을 지우지 않게
  const badge = liveBadge(lv, now)
  return {
    ...it, value: lv.p, change: lv.c, changePct: lv.cp, asOf: lv.t, srcAt: lv.t,
    state: lv.closed ? 'prev' : 'live', liveUntil: lv.closed ? null : new Date(Date.parse(lv.t) + 15 * 60_000).toISOString(),
    liveBadge: badge ?? undefined,
    ...(it.flag === '검증 필요' || it.flag === '기준일 없음' ? { flag: null } : {}),   // 묶음 값의 표시 — 허브 값은 기준가를 따로 확인했다
  }
}

/** 시장 묶음의 띠와 시세 표(원자재 items · 해외 indices · 환율 fx)에 얹는다. 금리 표(rates)는 공식 값이라 그대로 둔다. 바뀐 칸이 없으면 같은 묶음. */
export function overlayBundle<B extends { strip: StripItem[]; views?: unknown }>(b: B, live: Map<string, LiveItem>, now: number): B {
  if (!live.size) return b
  const list = (xs: StripItem[]): StripItem[] => {
    const ys = xs.map(x => overlayItem(x, live.get(x.id), now))
    return ys.some((y, i) => y !== xs[i]) ? ys : xs
  }
  const strip = list(b.strip)
  let views = b.views as Record<string, unknown> | undefined
  for (const k of ['items', 'indices', 'fx']) {
    const xs = views?.[k]
    if (!Array.isArray(xs)) continue
    const ys = list(xs as StripItem[])
    if (ys !== xs) views = { ...views, [k]: ys }
  }
  return strip === b.strip && views === b.views ? b : { ...b, strip, views }
}

/** id → 칸 지도 전체에 얹는다(관심 · 최근 본 · 검색 행). 바뀐 칸이 없으면 같은 지도. */
export function overlayMap(m: Map<string, StripItem>, live: Map<string, LiveItem>, now: number): Map<string, StripItem> {
  if (!live.size) return m
  let out: Map<string, StripItem> | null = null
  for (const [id, it] of m) {
    const o = overlayItem(it, live.get(id), now)
    if (o !== it) (out ??= new Map(m)).set(id, o)
  }
  return out ?? m
}

/**
 * 보유 시세(키 = symbol — calc.ts evaluate 가 읽는 모양)에 국내 종목 근실시간 값을 얹는다.
 * 묶음에서 온 시세(bundled 에 있는 symbol)는 묶음 시각(bundleAsOf)보다 새로울 때만. 묶음에 없던 시세(외부 일봉 — 약 20분 늦음)는
 * 시각이 없어 근실시간 값이 있으면 그것. n = 얹은 종목 수, newest = 얹은 값 중 원천 시각이 가장 새 칸(머리 배지), live = 얹은 symbol.
 */
export function overlayQuotes(qs: Map<string, Quote>, holds: { symbol: string; market: string }[], live: Map<string, LiveItem>,
  bundled: { has(k: string): boolean }, bundleAsOf: string | null | undefined): { quotes: Map<string, Quote>; n: number; newest: LiveItem | null; live: Set<string> } {
  const done = new Set<string>()
  if (!live.size) return { quotes: qs, n: 0, newest: null, live: done }
  let out: Map<string, Quote> | null = null
  let newest: LiveItem | null = null
  for (const h of holds) {
    if (h.market !== 'KR' || done.has(h.symbol) || !LIVE_KR.test(h.symbol)) continue
    const lv = live.get(h.symbol)
    const q = qs.get(h.symbol)
    if (!lv || !liveWins(lv, bundled.has(h.symbol) ? bundleAsOf : null, q?.price, 0)) continue
    ;(out ??= new Map(qs)).set(h.symbol, { ...q, price: lv.p, pct: lv.cp })
    done.add(h.symbol)
    if (!newest || Date.parse(lv.t) > Date.parse(newest.t)) newest = lv
  }
  return { quotes: out ?? qs, n: done.size, newest, live: done }
}

/** 물을 코드 — 국내 종목 꼴만, 중복 없이 정렬, 60개까지(Worker 와 같은 상한). */
export const liveCodesOf = (ids: Iterable<string>): string[] => [...new Set([...ids].filter(id => LIVE_KR.test(id)))].sort().slice(0, LIVE_MAX_CODES)

/** 내리 실패 수 → 얹기 켬 · 다음 받기까지(ms). 3번 내리 실패하면 끄고 60초마다 다시 본다. */
export const pollPlan = (fails: number): { on: boolean; every: number } =>
  fails >= LIVE_FAIL_MAX ? { on: false, every: LIVE_RETRY_MS } : { on: true, every: LIVE_POLL_MS }
