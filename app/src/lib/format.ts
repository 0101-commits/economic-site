// 숫자·등락·기준 시각 · 장 상태 줄 · 바깥 링크 주소 표기 — 모든 화면이 이 한 벌만 쓴다.
// 이 파일은 node --test 로 바로 돌릴 수 있게 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다.

const nfCache = new Map<number, Intl.NumberFormat>()

/** 천 단위 쉼표 + 고정 소수 자릿수. 값이 없거나 숫자가 아니면 '—'(현행 사이트 표 빈칸 규칙과 같다). */
export function fmtNumber(value: number | null | undefined, decimals = 0): string {
  if (value == null || !Number.isFinite(value)) return '—'
  let nf = nfCache.get(decimals)
  if (!nf) {
    nf = new Intl.NumberFormat('ko-KR', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
    nfCache.set(decimals, nf)
  }
  const s = nf.format(value)
  return s === '-0' || /^-0[.,]?0*$/.test(s) ? s.slice(1) : s   // -0.00 은 0.00 으로
}

export type Dir = 'up' | 'down' | 'flat'

/** 방향. decimals 를 주면 그 자릿수로 반올림한 값으로 판정한다(글자는 0.00 인데 빨강인 일을 막는다). */
export function changeDir(chg: number | null | undefined, decimals?: number): Dir {
  if (chg == null || !Number.isFinite(chg)) return 'flat'
  const v = decimals == null ? chg : Number(chg.toFixed(decimals))
  return v > 0 ? 'up' : v < 0 ? 'down' : 'flat'
}

/** 등락 한 벌(네이버식): +44.6 (0.65%) / -44.6 (0.65%) / 0.0 (0.00%). 부호는 등락폭 앞에만, 괄호 안 등락률은 크기만. */
export function fmtChange(chg: number | null | undefined, pct: number | null | undefined, decimals = 2): string {
  if (chg == null || !Number.isFinite(chg)) return '—'
  // 표시 자릿수로 반올림해 0 이 되면 보합으로 본다(+0.00 같은 표기를 막는다)
  const dir = changeDir(chg, decimals)
  const sign = dir === 'up' ? '+' : dir === 'down' ? '-' : ''
  const p = pct == null || !Number.isFinite(pct) ? '' : ` (${fmtNumber(Math.abs(pct), 2)}%)`
  return `${sign}${fmtNumber(Math.abs(chg), decimals)}${p}`
}

/** 묶음의 scale 적용: 화면 값 = 원본 ÷ scale (예: 수출 scale 1e8 → 억달러, 엔/원 scale 0.01 → 100엔당 원). change 도 같은 수로 나눈다. */
export function scaled(v: number | null | undefined, scale?: number | null): number | null {
  if (v == null || !Number.isFinite(v)) return null
  return scale ? v / scale : v
}

/** 시계열에 scale 적용(값만 ÷ scale). 차트도 카드와 같은 단위로 그린다. */
export function scaledPts<T extends [string, number]>(pts: T[], scale?: number | null): T[] {
  return scale ? pts.map(([d, v]) => [d, v / scale] as T) : pts
}

/** 등락률(%)과 현재값에서 전일 대비 변화량을 거꾸로 구한다. 자료에 등락률만 있을 때 쓴다. */
export function changeFromPct(value: number, pct: number): number {
  return (value * pct) / (100 + pct)
}

export type AsOfKind = 'live' | 'prev' | 'delayed' | 'filled'

const KST_DAY = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' })
const KST_HM = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false })
const KST_MD = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric' })
const KST_WD = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Seoul', weekday: 'short' })

/** 오늘(KST) 바로 앞 평일 — 「전일」이라 부를 수 있는 날. 토 · 일만 건너뛴다(휴장일 달력은 모른다 — 모르면 날짜만 적힌다). */
function lastWeekday(now: Date): string {
  const t = new Date(now.getTime() - 86_400_000)
  while (KST_WD.format(t) === 'Sat' || KST_WD.format(t) === 'Sun') t.setTime(t.getTime() - 86_400_000)
  return KST_DAY.format(t)
}

/** 'YYYY-MM-DD' 만 있으면 한국 시각 자정으로 읽는다. */
export function parseAsOf(asOf: string | number | Date): Date {
  if (asOf instanceof Date) return asOf
  if (typeof asOf === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(asOf)) return new Date(asOf + 'T00:00:00+09:00')
  return new Date(asOf)
}

/**
 * 기준 시각 판정.
 * - filled(보강): 원래 출처가 아닌 대체 자료로 채웠다고 자료가 밝힌 경우
 * - prev(전일): 한국 날짜로 오늘보다 앞선 값
 * - live: 오늘 값이고 liveMin 분(기본 15) 이내
 * - delayed(지연): 오늘 값이지만 liveMin 분보다 오래됨
 */
export function asOfKind(asOf: string | number | Date, now: Date = new Date(), opts: { filled?: boolean; liveMin?: number } = {}): AsOfKind {
  if (opts.filled) return 'filled'
  const t = parseAsOf(asOf)
  if (Number.isNaN(t.getTime())) return 'filled'
  if (KST_DAY.format(t) < KST_DAY.format(now)) return 'prev'
  // 15분 = 묶음 meta.json freshnessRules.liveMin 과 같은 값
  return now.getTime() - t.getTime() <= (opts.liveMin ?? 15) * 60_000 ? 'live' : 'delayed'
}

/**
 * 소스 시각(srcAt — 수집기가 네이버 · Yahoo · 토스에서 받은 값의 시각)이 있는 live 칸: 90초 안이면 「실시간」, 아니면 「N분 지연」.
 * 묶음은 2~3분마다 새로 나오므로 값을 받은 직후에도 소스 시각은 이미 1분쯤 지났다 — 90초를 넘기면 지연이라 부른다(1분 미만은 1분).
 */
export const LIVE_SRC_MS = 90_000
// 5분 안은 묶음 길(수집 2분 30초 간격 + 전달)의 나이라 원천 지연이 아니다 — 「HH:MM 값」으로 시각만 보인다.
// 5분을 넘으면 원천 자체가 늦은 값(선물 10분, VIX 15분 등)이라 「N분 지연」.
export const SRC_DELAY_MS = 5 * 60_000
export function liveSrcLabel(srcAt: string | null | undefined, now: Date = new Date()): { text: string; late: boolean } | null {
  const t = srcAt ? parseAsOf(srcAt).getTime() : NaN
  if (Number.isNaN(t)) return null
  const age = now.getTime() - t
  if (age < LIVE_SRC_MS) return { text: '실시간', late: false }
  if (age < SRC_DELAY_MS) return { text: '실시간', late: false }   // 묶음 길 나이 — 원천 지연이 아니다
  return { text: `${Math.max(1, Math.round(age / 60_000))}분 지연`, late: true }
}

/**
 * 멈춘 시세(결정 1): 장이 열려 있는데(state live · stale) 원천 시각(srcAt, 없으면 시각 있는 asOf)이 2시간 넘게 그대로면
 * 「n시간 전 값」 — 값은 회색, 등락 색은 끈다. 닫힌 장(prev)은 해당 없음(「M/D 마감」). 아니면 null.
 * 닫힌 장의 값을 prev 로 내리는 일은 값을 만드는 쪽이 한다(묶음 build_bundles · 종목 시세 quoteItem).
 */
export const STALE_SRC_MS = 2 * 3_600_000
/** 「n시간 전 값」 배지의 설명 — stale 은 휴장 · 마감 뒤(수집이 멈춘 때)에도 뜨므로 장이 열려 있다고 말하지 않는다. */
export const STALE_TITLE = '자료 시각이 2시간 넘게 그대로예요'
export function staleHours(it: { state?: string; srcAt?: string | null; asOf?: string | null } | null | undefined, now: Date = new Date()): number | null {
  if (!it || (it.state !== 'live' && it.state !== 'stale')) return null
  const at = it.srcAt || (it.asOf && /T\d{2}:/.test(it.asOf) ? it.asOf : null)   // 날짜 · 달(2026-10) · 분기만 있으면 몇 시간 전인지 잴 수 없다
  const t = at ? parseAsOf(at).getTime() : NaN
  if (Number.isNaN(t)) return null
  const age = now.getTime() - t
  return age >= STALE_SRC_MS ? Math.floor(age / 3_600_000) : null
}

/**
 * 묶음(scripts/build_bundles.py)이 이미 판정한 상태 → 배지 갈래. 묶음에 state 가 있으면 그것이 단일 원천이고
 * asOfKind 는 data.json 폴백에서만 쓴다. missing(자료 없음)은 배지 대신 값 자리의 '—' 가 말한다.
 */
export type BundleState = 'live' | 'prev' | 'stale' | 'kept' | 'missing'
const STATE_KIND: Record<BundleState, AsOfKind | null> = { live: 'live', prev: 'prev', stale: 'delayed', kept: 'filled', missing: null }
/**
 * state 는 묶음을 만든 순간의 판정이다. live 칸에는 liveUntil 이 붙고, 지금이 그 시각을 지났으면
 * 실시간이 아니므로 prev(직전 종가)로 내린다 — 묶음이 늦게 갱신돼도 「실시간」이 남지 않게.
 */
export function kindFromState(state: string | undefined, liveUntil?: string | null, now: Date = new Date()): AsOfKind | null | undefined {
  if (!state || !(state in STATE_KIND)) return undefined
  if (state === 'live' && liveUntil) {
    const until = parseAsOf(liveUntil).getTime()
    if (!Number.isNaN(until) && now.getTime() > until) return 'prev'
  }
  return STATE_KIND[state as BundleState]
}

// 「종가」라 부르는 시각(한국 시각): 국내 주식 마감 15:30 · 미국 주식 마감 16:00 ET(서머타임 05:00 · 아니면 06:00).
// 묶음 market 이 있으면 그 마감 시각(MarketCtx.closes)이 대신한다 — 이 표는 옛 묶음 · data.json 폴백용.
const CLOSE_HM = new Set(['15:30', '05:00', '06:00'])

/**
 * 장 상태 시각 — 묶음 market(국내) · market.us(미국)의 칸(계약 C1, bundle.ts MarketState 와 같은 모양).
 * openAt · closeAt = 오늘(미국은 다음 또는 지금) 정규장 개장 · 마감(KST ISO). 칸이 있고 null 이면 그날은 장이 서지 않는다.
 * session = 마지막(또는 지금) 정규 세션 날짜. 미국 state = pre · open · after · closed · holiday.
 */
export type Session = { state?: string; label?: string; session?: string | null; openAt?: string | null; closeAt?: string | null; nextOpen?: string | null }
export type Market = Session & { today?: string; us?: Session | null }

/** 장 기준 — 국내 · 미국 마지막(또는 지금) 세션 날짜와 정규장 마감 시각. 화면 안 판정(lastWeekday · CLOSE_HM) 대신 쓴다. */
export type MarketCtx = { sessions: string[]; closes: string[] }
/** 묶음 market → 장 기준. 미국 칸(us)이 없는 옛 묶음이면 null — 부르는 쪽이 화면 안 판정으로 물러선다. */
export function marketCtx(m: Market | null | undefined): MarketCtx | null {
  if (!m?.us) return null
  const has = (x: string | null | undefined): x is string => !!x
  return { sessions: [m.session, m.us.session].filter(has), closes: [m.closeAt, m.us.closeAt].filter(has) }
}
const closeHms = (ctx: MarketCtx) => new Set(ctx.closes.map(c => KST_HM.format(new Date(c))))

/**
 * 배지 문구: LIVE 는 시각만 · 바로 앞 평일(또는 달력상 어제)은 「전일 9/30」, 그 앞은 「9/30」 · 지연은 시각 · 보강은 낱말만.
 * 오늘 시각이 있는 값은 「HH:MM 기준」 — 그 시각이 주식 장 마감(CLOSE_HM)일 때만 「종가 15:30」.
 * 실시간 기한이 지난 장중 목록(11:00)이나 24시간 자산(환율 · 금 · BTC · WTI 16:10)은 종가가 아니다.
 * 오늘 날짜만 있는 값은 「종가 10/1」, 단 openDay(한국 장이 열려 있는 날 = 묶음 market.state open 의 그날)면 「오늘 10/12」.
 * ctx(묶음 market)가 있으면 「바로 앞 평일」은 국내 · 미국 마지막 세션 날짜, 마감 시각은 묶음 closeAt 이다(휴장일 · 서머타임을 묶음이 안다).
 */
export function asOfLabel(kind: AsOfKind, asOf: string | number | Date, now: Date = new Date(), openDay?: string | null, ctx?: MarketCtx | null): string {
  if (kind === 'filled') return '보강'
  const period = periodLabel(asOf, now)
  if (period != null) return period
  const t = parseAsOf(asOf)
  if (Number.isNaN(t.getTime())) return String(asOf)
  const hm = KST_HM.format(t)
  const md = KST_MD.format(t).replace(/\.\s?/g, '/').replace(/\/$/, '')
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(String(asOf))   // 시각이 없는 값에 「00:00」을 적지 않는다
  if (kind === 'prev') {
    const day = KST_DAY.format(t)
    // 「전일」은 바로 앞 평일 값만 — 10/13 에 FRED 10/8 금리가 「전일 10/8」로 나왔다(2026-10-13 장중 점검). 더 앞선 값은 날짜만.
    // 달력상 어제도 전일 — 24시간 자산(BTC)의 주말 값이 월요일에 「전일 10/11」.
    const prevDay = ctx ? ctx.sessions.includes(day) : day === lastWeekday(now)
    if (day !== KST_DAY.format(now)) return prevDay ? `${md} 마감` : `${md} 기준`
    if (!dateOnly) return (ctx ? closeHms(ctx) : CLOSE_HM).has(hm) ? `${md} 마감` : `${hm} 기준`
    return openDay === day ? `오늘 ${md}` : `${md} 마감`
  }
  return kind === 'delayed' ? `${dateOnly ? md : hm} 기준` : hm
}

/** 날짜가 아닌 기간 표기(월간 · 분기 · 연간 · 그 밖)의 꼬리표. 날짜(YYYY-MM-DD…)면 null. */
function periodLabel(asOf: string | number | Date, now: Date): string | null {
  // 월간(YYYY-MM)은 날짜가 아니라 그 달이다 — 「전일 9/1」이 아니라 「9월」(올해가 아니면 「25.12」)
  const mon = /^(\d{4})-(\d{2})$/.exec(String(asOf))
  if (mon) return mon[1] === KST_DAY.format(now).slice(0, 4) ? `${+mon[2]}월` : `${mon[1].slice(2)}.${mon[2]}`
  // 분기(YYYY-Qn)는 「2분기」(올해가 아니면 「25.4분기」)
  const qtr = /^(\d{4})-Q([1-4])$/.exec(String(asOf))
  if (qtr) return qtr[1] === KST_DAY.format(now).slice(0, 4) ? `${qtr[2]}분기` : `${qtr[1].slice(2)}.${qtr[2]}분기`
  if (/^\d{4}$/.test(String(asOf))) return `${asOf}년`   // 연간(YYYY)
  // 「JJA 2026」 같은 그 밖의 기간 표기는 그대로(V8 은 「JJA 2026」 도 1월 1일로 읽어 버린다)
  if (typeof asOf === 'string' && !/^\d{4}-\d{2}-\d{2}/.test(asOf)) return asOf
  return null
}

/**
 * 칸 시각(띠 카드 — 과제 4): 장 상태 줄과 같은 말을 하는 값은 시각을 숨기고(text ''), 다를 때만 날짜를 적는다.
 * - 실시간(live) · 오늘 날짜만 있는 값 · 오늘 마감 뒤(또는 마감 시각)의 값 → 숨김
 * - 마지막 세션 날짜(국내 · 미국 market.session)의 값 → 「10/13 종가」
 * - 그보다 앞선 날의 값 → 「10/9 값」(late — 원천이 늦게 내준다, 주의색)
 * - 오늘 장중 시각인데 실시간 기한이 지난 값 → 「11:00 값」(late)
 * - 지연 · 보강 · 월간 · 분기 · 연간은 asOfLabel 그대로(지연만 late)
 */
export function cellLabel(kind: AsOfKind, asOf: string, now: Date, ctx: MarketCtx): { text: string; late: boolean } {
  if (kind === 'filled' || kind === 'delayed') return { text: asOfLabel(kind, asOf, now, null, ctx), late: kind === 'delayed' }
  const period = periodLabel(asOf, now)
  if (period != null) return { text: period, late: false }
  if (kind === 'live') return { text: '', late: false }
  const t = parseAsOf(asOf)
  if (Number.isNaN(t.getTime())) return { text: String(asOf), late: false }
  const day = KST_DAY.format(t), md = KST_MD.format(t).replace(/\.\s?/g, '/').replace(/\/$/, '')
  if (day !== KST_DAY.format(now)) return ctx.sessions.includes(day) ? { text: `${md} 마감`, late: false } : { text: `${md} 기준`, late: true }
  if (/^\d{4}-\d{2}-\d{2}$/.test(asOf)) return { text: '', late: false }
  const closed = ctx.closes.some(c => { const x = Date.parse(c); return KST_DAY.format(x) === day && t.getTime() >= x && now.getTime() >= x })
  return closed || closeHms(ctx).has(KST_HM.format(t)) ? { text: '', late: false } : { text: `${KST_HM.format(t)} 기준`, late: true }
}

/** 「오늘 09:00」 · 「내일 22:30」 · 그 밖은 「10/19 09:00」(한국 시각). */
function whenText(ms: number, now: Date): string {
  const d = KST_DAY.format(ms), hm = KST_HM.format(ms)
  if (d === KST_DAY.format(now)) return `오늘 ${hm}`
  if (d === KST_DAY.format(now.getTime() + 86_400_000)) return `내일 ${hm}`
  return `${KST_MD.format(ms).replace(/\.\s?/g, '/').replace(/\/$/, '')} ${hm}`
}
/** 남은 시간: 「55분」 · 「5시간 30분」 · 「2시간」. 분은 올림(14:35:20 → 15:30 = 55분). */
function leftText(ms: number): string {
  const m = Math.ceil(ms / 60_000)
  return m < 60 ? `${m}분` : `${Math.floor(m / 60)}시간${m % 60 ? ` ${m % 60}분` : ''}`
}
const msOf = (iso: string | null | undefined) => (iso ? Date.parse(iso) : NaN)
const US_WORD: Record<string, string> = { pre: '장 전', after: '장 뒤', closed: '장 닫힘', open: '장 닫힘' }   // open 인데 마감을 넘겼으면(묶음이 늦음) 닫힘

/**
 * 장 상태 줄(ui.tsx MarketLine): 국내 한 줄 + 미국 한 줄(묶음에 market.us 가 없으면 국내만). on = 지금 정규장.
 * 판정은 묶음 칸(openAt · closeAt · nextOpen)을 지금 시각에 댄다 — 묶음을 만든 뒤 개장 · 마감을 넘겨도 줄이 맞게.
 *   국내: 「국내 정규장 · 15:30 마감까지 55분」 「국내 장 전 · 오늘 09:00 개장」 「국내 마감 · 내일 09:00」 「국내 휴장 · 다음 개장 10/19 09:00」
 *   미국: 「미국 정규장 · 05:00 마감까지 3시간」 「미국 장 닫힘 · 오늘 22:30 개장」(장 전 · 장 뒤도 같은 꼴) 「미국 휴장 · 다음 개장 …」
 * 국내 시각 칸(closeAt)이 없는 옛 묶음은 묶음 label + 다음 개장만(종전 알약과 같은 정보).
 */
export function marketLines(m: Market | null | undefined, now: Date): { key: string; text: string; on: boolean }[] {
  if (!m?.state) return []
  const t = now.getTime()
  const out: { key: string; text: string; on: boolean }[] = []
  const open = msOf(m.openAt), close = msOf(m.closeAt), next = msOf(m.nextOpen)
  const nextText = next > t ? whenText(next, now) : ''
  if (!('closeAt' in m)) out.push({ key: 'kr', text: `국내 ${m.label ?? ''}${m.state !== 'open' && nextText ? ` · 다음 개장 ${nextText}` : ''}`, on: m.state === 'open' })
  else if (open <= t && t < close) out.push({ key: 'kr', text: `국내 정규장 · ${KST_HM.format(close)} 마감까지 ${leftText(close - t)}`, on: true })
  else if (m.state === 'holiday' || !(close > 0)) out.push({ key: 'kr', text: `국내 휴장${nextText ? ` · 다음 개장 ${nextText}` : ''}`, on: false })
  else if (t < open) out.push({ key: 'kr', text: `국내 장 전 · ${whenText(open, now)} 개장`, on: false })
  else out.push({ key: 'kr', text: `국내 마감${nextText ? ` · ${nextText}` : ''}`, on: false })
  const u = m.us
  if (u?.state) {
    const uo = msOf(u.openAt), uc = msOf(u.closeAt)
    const un = [uo, msOf(u.nextOpen)].find(x => x > t)
    if (uo <= t && t < uc) out.push({ key: 'us', text: `미국 정규장 · ${KST_HM.format(uc)} 마감까지 ${leftText(uc - t)}`, on: true })
    else if (u.state === 'open' && !(uc > 0)) out.push({ key: 'us', text: '미국 정규장', on: true })   // 시각 칸이 없는 묶음
    else if (u.state === 'holiday') out.push({ key: 'us', text: `미국 휴장${un ? ` · 다음 개장 ${whenText(un, now)}` : ''}`, on: false })
    else out.push({ key: 'us', text: `미국 ${US_WORD[u.state] ?? '장 닫힘'}${un ? ` · ${whenText(un, now)} 개장` : ''}`, on: false })
  }
  return out
}

/** 주식 수: 1만주 미만은 「427주」, 10만주 미만은 소수 한 자리(「8.3만주」 — 8,343주가 「1만주」로 반올림되지 않게), 그 위는 「1,904만주」. 없으면 '—'. */
export function fmtShares(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const a = Math.abs(v)
  return a < 1e4 ? `${fmtNumber(v)}주` : `${fmtNumber(v / 1e4, a < 1e5 ? 1 : 0)}만주`
}

/** 등락률 한 벌: +3.04% / -0.25% / 0.00%. 값이 없으면 '—'. */
export function fmtPct(pct: number | null | undefined, decimals = 2): string {
  if (pct == null || !Number.isFinite(pct)) return '—'
  return `${fmtChange(pct, null, decimals)}%`
}

const KST_DAYNAME = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'short' })

/** 요약 글의 등락 기호를 화면 표기로: 「▲0.97%」 → 「+0.97%」, 「▼ 1.2%」 → 「-1.2%」. 카톡 · 디스코드 글은 기호를 그대로 쓴다. */
export const signText = (s: string): string => s.replace(/([▲▼])\s?(?=\d)/g, (_, a) => (a === '▲' ? '+' : '-'))

/** 머리 날짜: 「10월 1일 (목)」. */
export function dayLabel(asOf: string | number | Date): string {
  const t = parseAsOf(asOf)
  return Number.isNaN(t.getTime()) ? '' : KST_DAYNAME.format(t)
}

/** 짧은 시각: 「10/2 09:00」. 날짜만 있으면 「10/2」. */
export function mdHm(asOf: string | number | Date): string {
  const t = parseAsOf(asOf)
  if (Number.isNaN(t.getTime())) return ''
  const md = KST_MD.format(t).replace(/\.\s?/g, '/').replace(/\/$/, '')
  return /^\d{4}-\d{2}-\d{2}$/.test(String(asOf)) ? md : `${md} ${KST_HM.format(t)}`
}

/** 차트 축 날짜: 일별 「9/30」 · 월별 「26.07」 · 그 밖은 그대로. */
export function shortDate(d: string): string {
  let m = /^(\d{4})-(\d{2})-(\d{2})/.exec(d)
  if (m) return `${+m[2]}/${+m[3]}`
  m = /^\d{2}(\d{2})-(\d{2})$/.exec(d)
  return m ? `${m[1]}.${m[2]}` : d
}

/**
 * 히트맵 색 단계: 경계 ±2.5 · ±1 · 0. 부호 × (|v|<1 → 1 · <2.5 → 2 · 이상 → 3), 소수 둘째 자리로 반올림해 0 이면 0(보합).
 * 값이 없어도 0 이다(칸은 회색, 글자는 '—').
 */
export function heatStep(pct: number | null | undefined): number {
  if (pct == null || !Number.isFinite(pct)) return 0
  const v = Number(pct.toFixed(2))
  if (v === 0) return 0
  const a = Math.abs(v)
  const s = a >= 2.5 ? 3 : a >= 1 ? 2 : 1
  return v > 0 ? s : -s
}

/** 시계열 한 점: [날짜, 값]. 날짜는 'YYYY-MM-DD' · 'YYYY-MM' 등 묶음 그대로. */
export type Pt = [string, number]
export type PeriodKey = '1d' | '1w' | '3m' | '1y' | '2y' | 'all'
export const PERIODS: readonly { key: PeriodKey; label: string }[] = [
  { key: '1d', label: '1일' }, { key: '1w', label: '1주' }, { key: '3m', label: '3개월' }, { key: '1y', label: '1년' },
  { key: '2y', label: '2년' }, { key: 'all', label: '전체' },
]

// 'YYYY-MM' · 'YYYY' · 분기('2026Q2' · '2026-Q2' = 그 분기 첫 달)도 문자열 비교가 되게 'YYYY-MM-DD' 로 늘린다
const dayKey = (d: string) => {
  const q = /^(\d{4})-?Q([1-4])$/.exec(d)
  if (q) return `${q[1]}-${String(+q[2] * 3 - 2).padStart(2, '0')}-01`
  const s = d.slice(0, 10)
  return s.length === 7 ? s + '-01' : s.length === 4 ? s + '-01-01' : s
}
const dayMs = (d: string) => new Date(dayKey(d) + 'T00:00:00Z').getTime()

/**
 * n 달 앞 같은 날(UTC). 그 달에 같은 날이 없으면 그 달 말일 — 05-31 의 3달 전 = 02-28(윤년 02-29), 02-29 의 1년 전 = 02-28.
 * setUTCMonth 만 쓰면 02-31 이 03-03 으로 넘어가 기간 칩이 봉 2~3개를 잃었다. 기간 칩(slicePeriods · ta.ts spanCut)이 함께 쓴다.
 */
export function monthsBack(t: number, n: number): number {
  const d = new Date(t)
  const day = d.getUTCDate()
  d.setUTCMonth(d.getUTCMonth() - n)
  if (d.getUTCDate() !== day) d.setUTCDate(0)   // 다음 달로 넘어갔다 = 그 달에 그 날이 없다 → 앞 달(= 목표 달) 말일
  return d.getTime()
}

/**
 * 일별·월별·분기 시계열을 기간 칩으로 자른다 — 끝 날짜에서 7일 · 3달 · 1년 · 2년 거꾸로, 그리고 전체.
 * 점이 2개 미만이거나 바로 앞 칩보다 점이 20% 넘게 많지 않으면 그 칩은 뺀다(칩은 있는데 그림이 거의 같은 일을 막는다 —
 * 1년치 일별 366점에 「2년」 366점 · 「1년」 365점이 따로 서지 않게).
 * 점 간격이 평균 24일 이상인 성긴 시계열(월별·분기)은 1주·3달을 만들지 않는다 — 3달 칩이 점 3개다.
 * 1일(분봉)은 묶음이 따로 줄 때만 있다 — 여기서는 만들지 않는다. 날짜를 못 읽으면 「전체」 하나.
 */
export function slicePeriods(series: Pt[] | null | undefined): Partial<Record<PeriodKey, Pt[]>> {
  const out: Partial<Record<PeriodKey, Pt[]>> = {}
  if (!series || series.length < 2) return out
  const endMs = dayMs(series[series.length - 1][0])
  if (Number.isNaN(endMs)) { out.all = series; return out }
  const coarse = (endMs - dayMs(series[0][0])) / (series.length - 1) >= 24 * 86_400_000
  const cut = (days: number, months: number) => new Date(monthsBack(endMs - days * 86_400_000, months)).toISOString().slice(0, 10)
  const plan: [PeriodKey, string | null][] = [['1w', cut(7, 0)], ['3m', cut(0, 3)], ['1y', cut(0, 12)], ['2y', cut(0, 24)], ['all', null]]
  let prev = 0
  for (const [k, c] of plan) {
    if (coarse && (k === '1w' || k === '3m')) continue
    const pts = c ? series.filter(p => dayKey(p[0]) > c) : series
    if (pts.length >= 2 && pts.length > prev * 1.2) { out[k] = pts; prev = pts.length }
  }
  return out
}

/**
 * 52주 최저·최고 — 마지막 날짜에서 365일 안의 점만 본다(월간 'YYYY-MM' 은 그 달 1일로 읽어 정확히 12개월).
 * 점 개수나 기간 칩(slicePeriods '1y')에 기대지 않는다 — 1년 칩은 3달 칩보다 점이 20% 넘게 많아야 서서,
 * 최근만 촘촘한 계열에선 빠지고 그때 시계열 전체(몇 년)가 52주로 쓰였다.
 * 시계열이 350일보다 짧으면 null — 52주라고 부를 수 없다.
 */
export function range52(series: Pt[] | null | undefined): { low: number; high: number } | null {
  if (!series || series.length < 2) return null
  const endMs = dayMs(series[series.length - 1][0])
  if (!(endMs - dayMs(series[0][0]) >= 350 * 86_400_000)) return null
  const cut = new Date(endMs - 365 * 86_400_000).toISOString().slice(0, 10)
  let low = Infinity, high = -Infinity
  for (const [d, v] of series) if (dayKey(d) > cut) { if (v < low) low = v; if (v > high) high = v }
  return high > low ? { low, high } : null
}

/**
 * 바깥 링크 주소(뉴스 · 글): http/https 만 링크로 쓴다. 나머지(javascript: · data: · 상대 주소 · 빈 값)는 null —
 * 화면은 링크 없이 글자만 그린다. 묶음(build_bundles.py _web_url)이 먼저 거르고, 여기서 한 번 더 막는다.
 */
export function safeHref(url: unknown): string | null {
  if (typeof url !== 'string') return null
  try {
    const u = new URL(url)
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null
  } catch { return null }
}

/** 여러 칸 중 가장 오래된 기준 시각(없으면 undefined) — 한 묶음을 한 시각으로 말할 때 늦은 칸 쪽을 말한다(새 칸 하나가 묶음을 새것처럼 보이게 하지 않는다). */
export function oldestAsOf(items: readonly { asOf?: string | null }[] | undefined): string | undefined {
  let best: string | undefined, bt = Infinity
  for (const it of items ?? []) {
    if (!it.asOf) continue
    const t = parseAsOf(it.asOf).getTime()
    if (Number.isFinite(t) && t < bt) { bt = t; best = it.asOf }
  }
  return best
}
