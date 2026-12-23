// 상세 화면(/i/:id) 읽기 도우미 — 종목 판정 · 묶음의 종목 행 모으기 · 메르 글 언급 · 겹침(첫 날 = 100).
// 묶음 · 파일을 직접 받지 않는다(받는 쪽은 Detail · 검색). 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다 — node --test 로 바로 돌린다(detail.test.ts).
import { changeDir, fmtNumber, fmtPct, mdHm, safeHref, type PeriodKey, type Pt } from './format.ts'
import { watchKind } from './personal/remote.ts'
import { KRX_PREV, kstDay } from './personal/calc.ts'

/** 국내 종목 코드인가(숫자로 시작하는 6자리). */
export const isKrStock = (id: string) => /^\d[0-9A-Z]{5}$/.test(id)
/** 종목 id 인가: 국내 코드 또는 미국 티커 — 관심 목록과 같은 판정(remote.ts watchKind). 지표 사전 id 는 모두 소문자로 시작한다. */
export const isStockId = (id: string) => watchKind(id) === 'stock'

/** 기준 시각 한 벌(묶음 칸의 asOf · state · liveUntil). */
export type StockAt = { asOf?: string | null; state?: string; liveUntil?: string }
/**
 * 묶음의 종목 한 줄. asOf · state · liveUntil 은 그 행이 든 위쪽 칸의 것(없으면 없음).
 * amountAt · volumeAt = 거래대금 · 거래량을 다른 기준(같은 날 다른 시각 · 날짜만)의 목록에서 붙였을 때 그 목록의 기준 — 화면이 따로 배지를 단다.
 */
export type StockRow = { code: string; name: string; short?: string; market?: string | null; price: number | null; chgPct: number | null; prev?: number; amount?: number | null; volume?: number | null; amountAt?: StockAt; volumeAt?: StockAt
  /** KRX 순위 4목록(정규장 확정 종가)에서 본 값 — 머리 후보는 아니고, 장 마감 뒤 정규장 종가와 시간외 값을 가를 때만 쓴다(regularClose). */
  krx?: { price: number; chgPct: number | null; asOf?: string | null } } & StockAt

/**
 * 묶음 아무 깊이의 종목 행(code · name 이 글자인 칸)을 코드별로 모은다. 위쪽 칸의 asOf · state 를 물려받는다.
 * 먼저 본 행이 이기고, 값(price)이 없는 행만 뒤에 온 값 있는 행에 자리를 내준다 — roots 차례가 곧 우선순위다.
 * KRX 순위 4목록(calc.ts KRX_PREV — 전일 확정값)은 이름 · 시장만 쓰고 값 · 등락은 머리 후보에서 뺀다(장중에 전일 값이 되므로).
 * 거래대금은 거래대금 상위 목록(길에 'amount' 칸이 있는 행 — 토스 체결 tossAmount 은 토스 한 곳 몫이라 뺀다)에서만,
 * 거래대금 · 거래량 모두 머리 값과 기준일(asOf 앞 10자)이 같은 행 것만 붙인다 — 다른 날 목록의 거래량을 오늘 값 옆에 적지 않게.
 * 시각까지 맞추지 않는다: 장중 거래대금 목록은 수집 시각(ISO), 상승 · 하락은 날짜만이라 같은 날인데도 빠졌다.
 * 대신 기준이 머리와 글자 그대로 같지 않으면 그 목록의 기준을 amountAt · volumeAt 에 남긴다(머리 배지 아래 시각이 숨지 않게).
 * 시장별 기준이 다른 목록(상승 · 하락의 byMarket: { kospi: { asOf, state, liveUntil } })은 kospi · kosdaq 칸 아래 행에 그 시장의 기준을 물린다.
 */
export function stockRows(roots: unknown[]): Map<string, StockRow> {
  const out = new Map<string, StockRow>()
  const extra: { code: string; at: StockAt; amount: number | null; volume: number | null }[] = []
  const krxSeen = new Map<string, NonNullable<StockRow['krx']>>()
  const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
  type At = StockAt
  const atOf = (r: Record<string, unknown> | undefined, up: At): At =>
    r && typeof r.asOf === 'string'
      ? { asOf: r.asOf, state: typeof r.state === 'string' ? r.state : up.state, liveUntil: typeof r.liveUntil === 'string' ? r.liveUntil : undefined }
      : up
  const walk = (o: unknown, up: At, krx: boolean, amt: boolean): void => {
    if (!o || typeof o !== 'object') return
    if (Array.isArray(o)) { o.forEach(x => walk(x, up, krx, amt)); return }
    const r = o as Record<string, unknown>
    const at = atOf(r, up)
    const { asOf, state, liveUntil } = at
    if (typeof r.code === 'string' && typeof r.name === 'string' && r.name) {
      const price = krx ? null : num(r.price), old = out.get(r.code)
      const prev = krx ? null : num(r.prev)   // 전일 종가 — 묶음 행에 있을 때만(등락률로 거꾸로 구하지 않는다)
      if (!old || (old.price == null && price != null)) {
        out.set(r.code, { code: r.code, name: r.name, short: typeof r.short === 'string' ? r.short : undefined, market: typeof r.market === 'string' ? r.market : null, price, chgPct: krx ? null : num(r.chgPct), ...(prev != null && prev > 0 ? { prev } : {}), asOf, state, ...(liveUntil ? { liveUntil } : {}) })
      }
      extra.push({ code: r.code, at, amount: amt ? num(r.amount) : null, volume: num(r.volume) })
      const kp = krx ? num(r.price) : null
      if (kp != null && kp > 0 && !krxSeen.has(r.code)) krxSeen.set(r.code, { price: kp, chgPct: num(r.chgPct), asOf: asOf ?? null })
    }
    const bm = r.byMarket && typeof r.byMarket === 'object' ? r.byMarket as Record<string, Record<string, unknown>> : undefined
    Object.entries(r).forEach(([k, x]) => walk(x, atOf(bm?.[k], at), krx || KRX_PREV.has(k), amt || k === 'amount'))
  }
  roots.forEach(x => walk(x, {}, false, false))
  for (const [code, k] of krxSeen) out.get(code)!.krx = k
  for (const e of extra) {
    const row = out.get(e.code)!
    if ((e.at.asOf ?? '').slice(0, 10) !== (row.asOf ?? '').slice(0, 10)) continue
    const at = e.at.asOf !== row.asOf ? e.at : undefined
    if (row.amount == null && e.amount != null) { row.amount = e.amount; if (at) row.amountAt = at }
    if (row.volume == null && e.volume != null) { row.volume = e.volume; if (at) row.volumeAt = at }
  }
  return out
}

/**
 * 종목 머리의 거래량: 머리 값이 묶음 행이면 그 행의 거래량, 없으면 일봉 마지막 봉(vol)의 것 — 머리 값과 같은 날일 때만
 * (머리 값이 일봉이면 늘 같은 날). fromChart = 일봉에서 왔다(배지를 일봉 기준 시각으로 단다). at = 묶음 행의 거래량이 머리와 기준이
 * 다른 목록에서 왔을 때 그 기준(stockRows volumeAt — 거래량 옆에 따로 배지). 어느 쪽도 아니면 null.
 */
export function headVolume(row: StockRow | undefined, fromRow: boolean, vol?: { day: string; value: number }): { value: number; fromChart: boolean; at?: StockAt } | null {
  if (fromRow && row?.volume != null) return { value: row.volume, fromChart: false, ...(row.volumeAt ? { at: row.volumeAt } : {}) }
  if (!vol || (fromRow && row?.asOf?.slice(0, 10) !== vol.day)) return null
  return { value: vol.value, fromChart: true }
}

/**
 * 머리 등락폭의 전일 종가. 머리 값이 일봉이면 일봉 prev. 묶음 행이면 그 행의 prev(있을 때), 없으면 일봉 끝 날짜가 행과 같은 날일 때만 일봉 prev
 * (일봉이 하루 늦으면 그 prev 는 그저께 종가다). 값 ÷ (1 + 등락률) 로 거꾸로 구하지 않는다 — 반올림된 등락률로는 원 단위가 어긋난다. 모르면 null.
 */
export function headPrev(row: StockRow | undefined, fromRow: boolean, chart?: { prev: number | null; pts: Pt[] } | null): number | null {
  if (!fromRow) return chart?.prev ?? null
  if (row?.prev != null) return row.prev
  const last = chart?.pts[chart.pts.length - 1]?.[0]
  return chart?.prev != null && last != null && row?.asOf?.slice(0, 10) === last ? chart.prev : null
}

/** 정규장 마감 시각(KST) — 동시호가가 끝나 그날 종가가 정해지는 때. */
const KR_CLOSE_HM = '15:30'

/**
 * 장 마감 뒤 국내 종목 머리를 정규장 종가와 시간외 값으로 가른다(결정 1). 묶음 행(토스 목록)은 정규장 뒤 넥스트레이드 시간외 거래까지
 * 이어진 값이라 마감 뒤엔 정규장 종가가 아니다(2026-12-11 삼성전자: 행 179,500 · −3.95% ↔ 정규장 종가 175,900 · −5.89%).
 * 행 기준일 D 의 정규장이 끝났을 때(D 가 오늘(KST) 전이거나 지금이 D 15:30 뒤)만 본다 — 장중 값은 가르지 않는다.
 * 종가 = ① 같은 날(D) KRX 확정 목록 값 → ② 일봉 마지막 봉이 D 이고 그 값 시각이 D 15:30 뒤(마감 뒤 받은 봉)면 그 봉 종가.
 * 등락폭의 전일 종가는 일봉 마지막 봉이 D 일 때 그 앞 봉 종가(chart.prev)만 — 모르면 null(등락률만).
 * 종가를 모르거나 행 값과 같으면 null — 화면은 종전대로 행 값을 쓴다. after = 시간외 값(행 값), vsClose = 종가 대비 %.
 */
export function regularClose(row: StockRow | undefined, chart: { pts: Pt[]; prev: number | null; asOf?: string } | null | undefined, now = Date.now()):
  { price: number; prev: number | null; pct: number | null; day: string; after: number; vsClose: number } | null {
  const day = row?.asOf?.slice(0, 10)
  if (row?.price == null || !day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null
  const closeAt = Date.parse(`${day}T${KR_CLOSE_HM}:00+09:00`)
  if (!(day < kstDay(now) || now >= closeAt)) return null
  const last = chart?.pts[chart.pts.length - 1]
  const chartPrev = last && last[0] === day ? chart?.prev ?? null : null
  let price: number | null = null, pct: number | null = null
  if (row.krx && row.krx.asOf?.slice(0, 10) === day) {
    price = row.krx.price; pct = row.krx.chgPct
  } else if (last && last[0] === day && chart?.asOf && Date.parse(chart.asOf) >= closeAt) {
    price = last[1]
  }
  if (price == null || price <= 0 || price === row.price) return null
  return { price, prev: chartPrev, pct, day, after: row.price, vsClose: (row.price / price - 1) * 100 }
}

/**
 * 머리 등락: 등락률 + 원 단위 등락폭(값 − 전일 종가). 등락률이 없으면 전일 종가로 구한다.
 * 전일 종가로 구한 등락률이 주어진 등락률과 0.05%p 넘게 다르면 두 값의 기준이 다른 것(기준가 조정 · 다른 시각)이라 등락폭은 비운다.
 */
export function headChange(price: number | null, prev: number | null, pct: number | null): { chg: number | null; pct: number | null } {
  if (price == null || !prev) return { chg: null, pct }
  const own = (price / prev - 1) * 100
  if (pct != null && Math.abs(own - pct) > 0.05) return { chg: null, pct }
  return { chg: price - prev, pct: pct ?? own }
}

/** 등락 한 줄 「+4,000원 (1.72%)」 — 등락폭이 없으면 「+1.72%」(fmtPct), 둘 다 없으면 '—'. unit = 등락폭 뒤 말(국내 원 · 미국 달러). */
export function changeLine(chg: number | null, pct: number | null, decimals: number, unit: string): string {
  if (chg == null) return fmtPct(pct)
  const dir = changeDir(chg, decimals)
  const p = pct == null ? '' : ` (${fmtNumber(Math.abs(pct), 2)}%)`
  return `${dir === 'up' ? '+' : dir === 'down' ? '-' : ''}${fmtNumber(Math.abs(chg), decimals)}${unit}${p}`
}

/** 거래대금 순위 이웃 2 — 그 종목 앞뒤 하나씩, 맨 앞이면 뒤 둘 · 맨 끝이면 앞 둘. 목록에 없으면 없음. */
export function rankNeighbors<T extends { code: string }>(list: T[], code: string): T[] {
  const i = list.findIndex(x => x.code === code)
  if (i < 0) return []
  const lo = Math.max(0, Math.min(i - 1, list.length - 3))
  return list.slice(lo, lo + 3).filter(x => x.code !== code)
}

/** 「왜 움직였나」 근거 한 칸 — url 은 http(s) 만(아니면 null, 칩은 글자만). */
export type ReasonRef = { kind: string; label: string; url: string | null }
/** hm = 작성 시각 HH:MM(모르면 null). */
export type Reason = { line: string; hm: string | null; refs: ReasonRef[] }
/**
 * 묶음 home.reasons(계약 C4)의 그 종목. 줄이 비었거나 근거가 0 이면 null — 근거 없는 이유 줄은 그리지 않는다.
 * at 이 날짜로 읽히면 오늘(KST) 것만(첫 화면에 어제 묶음이 먼저 그려져도 어제 이유를 오늘 값 옆에 두지 않게). at 이 「HH:MM」 뿐이면 그대로.
 */
export function reasonOf(reasons: unknown, code: string, today: string): Reason | null {
  const it = ((reasons as { items?: Record<string, unknown> } | null)?.items?.[code] ?? null) as Record<string, unknown> | null
  if (!it || typeof it.line !== 'string' || !it.line.trim()) return null
  const refs = (Array.isArray(it.refs) ? it.refs : []).flatMap((r): ReasonRef[] =>
    r && typeof r.label === 'string' && r.label ? [{ kind: typeof r.kind === 'string' ? r.kind : '', label: r.label, url: safeHref(r.url) }] : [])
  if (!refs.length) return null
  const at = typeof it.at === 'string' ? it.at : ''
  if (/^\d{2}:\d{2}$/.test(at)) return { line: it.line.trim(), hm: at, refs }
  if (/^\d{4}-\d{2}-\d{2}$/.test(at)) return at === today ? { line: it.line.trim(), hm: null, refs } : null
  const t = Date.parse(at)
  if (at && (Number.isNaN(t) || kstDay(t) !== today)) return null
  return { line: it.line.trim(), hm: at ? mdHm(new Date(t)).split(' ')[1] ?? null : null, refs }
}

/**
 * 미국 종목 한글 이름 짝 — 검색창이 「엔비디아」로 NVDA 를 찾게 한다(이름이지 값이 아니다).
 * 묶음 · 지표 사전 · 토스 스냅샷 어디에도 미국 종목 한글 이름이 없어(2026-10-12 확인) 국내에서 많이 찾는 대형주만 여기 둔다.
 * 표에 없는 티커는 그대로 치면 「종목 <티커> 열기」로 연다.
 */
export const US_KO: Record<string, string> = {
  NVDA: '엔비디아', AAPL: '애플', MSFT: '마이크로소프트', AMZN: '아마존', GOOGL: '알파벳(구글)', META: '메타', TSLA: '테슬라',
  AVGO: '브로드컴', 'BRK.B': '버크셔 해서웨이', TSM: 'TSMC', PLTR: '팔란티어', NFLX: '넷플릭스', AMD: 'AMD', MU: '마이크론', INTC: '인텔',
  QCOM: '퀄컴', ARM: 'ARM', ASML: 'ASML', AMAT: '어플라이드 머티어리얼즈', LRCX: '램리서치', MRVL: '마벨 테크놀로지', TXN: '텍사스 인스트루먼트',
  ORCL: '오라클', CRM: '세일즈포스', ADBE: '어도비', IBM: 'IBM', CSCO: '시스코', NOW: '서비스나우', SNOW: '스노우플레이크', CRWD: '크라우드스트라이크',
  UBER: '우버', ABNB: '에어비앤비', SHOP: '쇼피파이', COIN: '코인베이스', MSTR: '스트래티지', HOOD: '로빈후드', PYPL: '페이팔', RBLX: '로블록스',
  JPM: 'JP모건', BAC: '뱅크오브아메리카', GS: '골드만삭스', MS: '모건스탠리', V: '비자', MA: '마스터카드', WMT: '월마트', COST: '코스트코',
  KO: '코카콜라', PEP: '펩시코', MCD: '맥도날드', SBUX: '스타벅스', NKE: '나이키', DIS: '디즈니', PG: 'P&G', JNJ: '존슨앤드존슨',
  LLY: '일라이 릴리', NVO: '노보 노디스크', PFE: '화이자', MRNA: '모더나', UNH: '유나이티드헬스', XOM: '엑손모빌', CVX: '셰브론',
  BA: '보잉', CAT: '캐터필러', GE: 'GE 에어로스페이스', LMT: '록히드마틴', F: '포드', GM: 'GM', RIVN: '리비안', CPNG: '쿠팡', BABA: '알리바바', IONQ: '아이온큐',
}
/** 미국 종목 한글 이름(없으면 undefined). 주소는 BRK-B, 표는 BRK.B 라 이음표를 점으로도 찾는다. */
export const usName = (id: string): string | undefined => US_KO[id] ?? US_KO[id.replace('-', '.')]
/** 상장 종목 목록 묶음(bundles/stocks-kr.json — scripts/fetch_stock_list.py, 일일 런). rows = [코드, 이름, 시장 번호, 업종 번호]. ETF · ETN 은 없다. */
export type ListedBundle = { asOf?: string; markets?: string[]; sectors?: string[]; rows?: unknown[] }
const LISTED_MKT: Record<string, string> = { 코스피: 'KOSPI', 코스닥: 'KOSDAQ' }   // 묶음 종목 행과 같은 시장 이름으로
/** 목록 → 검색용 종목 행(값 없음). 깨진 행은 뺀다. */
export function listedRows(b: ListedBundle | null | undefined): StockRow[] {
  const mk = b?.markets ?? [], out: StockRow[] = []
  for (const r of b?.rows ?? []) {
    if (!Array.isArray(r) || typeof r[0] !== 'string' || typeof r[1] !== 'string' || !r[1]) continue
    const m = typeof r[2] === 'number' ? mk[r[2]] : undefined
    out.push({ code: r[0], name: r[1], market: m ? LISTED_MKT[m] ?? m : null, price: null, chgPct: null })
  }
  return out
}
/**
 * 검색용 종목 행: 묶음 행 → 미국 종목 한글 이름 짝(값 없음 · market 'US') → 상장 종목 목록(값 없음). 같은 코드는 앞의 것만 —
 * 묶음 행에 줄임말이 없으면 한글 이름을 채워 한글로도 찾게.
 */
export function searchRows(bundle: Map<string, StockRow>, listed: StockRow[] = []): StockRow[] {
  const base = [
    ...[...bundle.values()].map(r => (!r.short && usName(r.code) ? { ...r, short: usName(r.code) } : r)),
    ...Object.entries(US_KO).filter(([code]) => !bundle.has(code)).map(([code, name]): StockRow => ({ code, name, market: 'US', price: null, chgPct: null })),
  ]
  const seen = new Set(base.map(r => r.code))
  return [...base, ...listed.filter(r => !seen.has(r.code))]
}
const norm = (v: string | null | undefined) => (v ?? '').toLowerCase().replace(/\s+/g, '')
/**
 * 검색: 이름 · 줄임말 · 코드에 s 가 든 종목 n 개(대소문자 · 띄어쓰기 무시 — 「sk 하이닉스」도 찾는다).
 * 차례 = 똑같음 → 앞부분 일치 → 가운데 일치, 같은 단계에선 묶음에 값이 있는 종목 먼저, 그다음 rows 차례.
 * 상장 종목 전체(2,600여)에서 「삼성」이 코드 순으로 아무 종목이나 먼저 나오지 않게 한다.
 */
export function stockHits(rows: StockRow[], s: string, n = 8): StockRow[] {
  const q = norm(s)
  if (!q) return []
  const got: [number, number, StockRow][] = []
  rows.forEach((x, i) => {
    let best = 9
    for (const v of [x.name, x.short, x.code]) {
      const t = norm(v)
      const k = !t ? 9 : t === q ? 0 : t.startsWith(q) ? 1 : t.includes(q) ? 2 : 9
      if (k < best) best = k
    }
    if (best < 9) got.push([best * 2 + (x.price == null ? 1 : 0), i, x])
  })
  return got.sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, n).map(g => g[2])
}

export type Post = { title: string; url: string; date?: string; fullText?: string }
export type Mention = { title: string; href: string | null; date?: string; snip?: [string, string, string] }
const SNIP = 40

/**
 * 메르 글 중 제목 · 전문에 names 가운데 하나가 든 글 n 편(글 차례 = 최신순). 전문에서 찾으면 일치한 곳 앞뒤 40자. 두 글자 미만 이름은 보지 않는다.
 * 영문 · 숫자로만 된 이름(미국 티커 등)은 낱말로만 찾는다 — 앞뒤가 영문 · 숫자면 다른 낱말의 일부다(「MU」가 「MUSIC」에 걸리지 않게).
 * 한글로 시작하는 이름은 앞 글자가 한글이면 다른 낱말의 일부로 본다(「시스코」가 「샌프란시스코」, 「비자」가 「소비자」에 걸리지 않게). 뒤에는 조사가 붙으므로 보지 않는다.
 */
export function merMentions(posts: Post[], names: (string | undefined)[], n = 3): Mention[] {
  const keys = [...new Set(names.filter((x): x is string => !!x && x.length >= 2))].map(k => {
    const esc = k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return { k, re: /^[ -~]+$/.test(k) ? new RegExp(`(?<![A-Za-z0-9])${esc}(?![A-Za-z0-9])`) : /^[가-힣]/.test(k) ? new RegExp(`(?<![가-힣])${esc}`) : null }
  })
  const find = (s: string, x: (typeof keys)[number]) => (x.re ? x.re.exec(s)?.index ?? -1 : s.indexOf(x.k))
  const out: Mention[] = []
  for (const p of posts) {
    if (out.length >= n || !keys.length) break
    const ft = p.fullText ?? ''
    const k = keys.find(x => find(ft, x) >= 0)
    if (!k && !keys.some(x => find(p.title, x) >= 0)) continue
    const i = k ? find(ft, k) : -1, e = i + (k?.k.length ?? 0)
    out.push({
      title: p.title, href: safeHref(p.url), date: p.date,
      snip: i < 0 ? undefined : [`${i > SNIP ? '…' : ''}${ft.slice(Math.max(0, i - SNIP), i)}`, ft.slice(i, e), `${ft.slice(e, e + SNIP)}${e + SNIP < ft.length ? '…' : ''}`],
    })
  }
  return out
}

/** 메르 글에서 찾을 이름 — 국내 = 이름 + 줄임말(세 글자 이상만 — 「LG」는 LG전자 · LG화학 글을 다 잡는다), 미국 = 이름 + 티커. */
export const merNames = (kr: boolean, id: string, name?: string, short?: string): (string | undefined)[] =>
  kr ? [name, short && short.length > 2 ? short : undefined] : [name, id, usName(id)?.replace(/\(.*\)$/, '')]

type Periods = Partial<Record<PeriodKey, Pt[]>>
/**
 * 겹침(C10): 기간마다 주 선과 비교 선을 그 기간 첫 점 = 100 으로 바꾼다. 비교 선은 주 선의 그 기간 날짜 범위 안 점만 쓴다.
 * 첫 값이 0 이하인 선은 지수로 못 바꾸므로 비운다(차트가 그 선을 그리지 않는다).
 * ponytail: 날짜는 앞 10자 글자 비교 — 월간('YYYY-MM') 주 선에 일간 비교 선이면 마지막 달 안의 날은 빠진다. 섞어 쓸 일이 생기면 달 끝으로 맞춘다.
 */
export function overlay(main: Periods, other: Pt[]): { main: Periods; other: Periods } {
  const idx = (l: Pt[]): Pt[] => (l.length && l[0][1] > 0 ? l.map(([d, v]): Pt => [d, (v / l[0][1]) * 100]) : [])
  const a: Periods = {}, b: Periods = {}
  for (const k of Object.keys(main) as PeriodKey[]) {
    const l = main[k]
    if (!l?.length) continue
    const lo = l[0][0].slice(0, 10), hi = l[l.length - 1][0].slice(0, 10)
    a[k] = idx(l)
    b[k] = idx(other.filter(([d]) => d.slice(0, 10) >= lo && d.slice(0, 10) <= hi))
  }
  return { main: a, other: b }
}
