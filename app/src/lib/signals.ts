// 시장 · 발견 탭 신호(판 2 과제 6 · 7) — 「오늘 시황 한 장」 요점, RSI 70 이상 · 30 이하, 거래량이 평소보다 많은 종목,
// 외국인 · 기관이 함께 산 종목, 최근 실적 · 배당 공시, 레버리지 · 인버스 거르기. 모두 이미 받은 자료로만 계산한다(새 수집 없음).
// 판단하는 말(과열 · 좋다 · 싸다 …)은 쓰지 않고 값과 기준만 적는다.
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다(node --test — signals.test.ts).
import { rsi, type Candle } from './ta.ts'
import { fmtNumber, fmtPct } from './format.ts'

/** RSI 신호 경계(기획 과제 6 — 70 이상 · 30 이하만 보인다). */
export const RSI_HI = 70
export const RSI_LO = 30

/** 봉의 마지막 RSI(14) — 봉이 모자라면 null. */
export function rsiLast(cs: Candle[] | null | undefined, n = 14): number | null {
  if (!cs || cs.length <= n) return null
  const r = rsi(cs.map(c => c.c), n)
  const v = r[r.length - 1]
  return v == null ? null : v
}
/** 'hi' = 70 이상 · 'lo' = 30 이하 · null = 그 사이(또는 값 없음). */
export const rsiSide = (v: number | null): 'hi' | 'lo' | null => (v == null ? null : v >= RSI_HI ? 'hi' : v <= RSI_LO ? 'lo' : null)

/** 마지막 봉 거래량 ÷ 그 앞 n 봉 평균 거래량(거래량이 빈 봉은 빼고 센다). 앞 봉이 n/2 개 밑이거나 평균 0 이면 null. */
export function volRatio(cs: Candle[] | null | undefined, n = 20): number | null {
  if (!cs || cs.length < 2) return null
  const last = cs[cs.length - 1].v
  if (last == null) return null
  const prev = cs.slice(Math.max(0, cs.length - 1 - n), cs.length - 1).map(c => c.v).filter((v): v is number => v != null)
  if (prev.length < n / 2) return null
  const avg = prev.reduce((a, b) => a + b, 0) / prev.length
  return avg > 0 ? last / avg : null
}

/** 레버리지 · 인버스 상품 이름(기획 과제 7 「레버리지, 인버스 숨김」). 「2X」 · 「곱버스」도 같은 것으로 본다. */
export const isLevInv = (name: string | null | undefined) => !!name && /레버리지|인버스|곱버스|[23]X/i.test(name)

/** 억 단위 금액 한 마디 — 1조 넘으면 조(소수 한 자리), 아니면 억. 부호는 떼고 쓴다(뜻은 「순매수 · 순매도」가 말한다). */
export function eokText(v: number): string {
  const a = Math.abs(v)
  return a >= 10_000 ? `${fmtNumber(a / 10_000, 1)}조` : `${fmtNumber(a)}억`
}
const flowWord = (v: number) => (v > 0 ? '순매수' : v < 0 ? '순매도' : '0')

type Today = { foreign: number | null; inst: number | null } | null | undefined
type Top = { name: string; short?: string; amount?: number | null; chgPct: number | null } | null | undefined
type Mood = { id: string; value: number | null } | null | undefined

/** 공포 · 탐욕 구간 이름(CNN 구간 그대로) — 값만 말하고 판단은 하지 않는다. */
export function fearBand(v: number): string {
  return v < 25 ? '극단적 공포' : v < 45 ? '공포' : v <= 55 ? '중립' : v <= 75 ? '탐욕' : '극단적 탐욕'
}

/**
 * 「오늘 시황 한 장」 요점 세 줄(기획 과제 6 — 카톡 브리핑을 웹 한 장으로). 차례 = 투자자 매매 · 거래대금 1위 · 공포 · 탐욕.
 * 값이 없는 줄은 빼고, 새 숫자는 만들지 않는다(묶음 값 그대로).
 */
export function briefFacts(today: Today, top: Top, fg: Mood): string[] {
  const out: string[] = []
  const f = today?.foreign, i = today?.inst
  if (f != null && i != null) out.push(`외국인 ${eokText(f)} ${flowWord(f)}, 기관 ${eokText(i)} ${flowWord(i)}`)
  else if (f != null) out.push(`외국인 ${eokText(f)} ${flowWord(f)}`)
  if (top && top.amount != null && top.amount > 0) {
    out.push(`거래대금 1위 ${top.short || top.name} ${fmtNumber(top.amount / 1e12, 2)}조${top.chgPct != null ? ` (${fmtPct(top.chgPct)})` : ''}`)
  }
  if (fg && fg.value != null) out.push(`공포·탐욕 지수 ${fmtNumber(fg.value, 0)}, ${fearBand(fg.value)} 구간`)
  return out
}

/** 종목별 투자자 매매(묶음 market-flows views.stocks) 한 종목. investor 행 = columns 순서(날짜 · 외국인 · 기관 · 개인 · 보유율), 단위 주. */
export type FlowStock = { name: string; short?: string; market?: string; secType?: string; investor?: (string | number | null)[][] }
export type Both = { code: string; name: string; date: string; foreign: number; inst: number }

/** 마지막 거래일에 외국인과 기관이 둘 다 순매수한 종목 — 둘을 더한 수량이 큰 순. */
export function bothBought(items: Record<string, FlowStock> | null | undefined, columns: string[] | null | undefined): Both[] {
  const cols = columns ?? ['date', 'foreign', 'inst', 'retail']
  const di = cols.indexOf('date'), fi = cols.indexOf('foreign'), ii = cols.indexOf('inst')
  if (di < 0 || fi < 0 || ii < 0) return []
  const out: Both[] = []
  for (const [code, it] of Object.entries(items ?? {})) {
    const rows = it?.investor ?? []
    const last = rows[rows.length - 1]
    if (!last) continue
    const f = last[fi], i = last[ii], d = last[di]
    if (typeof f === 'number' && typeof i === 'number' && typeof d === 'string' && f > 0 && i > 0) {
      out.push({ code, name: it.short || it.name, date: d, foreign: f, inst: i })
    }
  }
  return out.sort((a, b) => b.foreign + b.inst - (a.foreign + a.inst))
}

export type CorpEv = { date: string; code?: string; name?: string; kind?: string; title?: string; rcpNo?: string | null }
/** 고른 종목들의 최근 days 일(오늘 포함) 실적 · 배당 공시 — 새것부터. */
export function recentCorp(events: CorpEv[] | null | undefined, codes: ReadonlySet<string>, today: string, days = 7): CorpEv[] {
  const from = new Date(Date.parse(today + 'T00:00:00Z') - (days - 1) * 86_400_000).toISOString().slice(0, 10)
  return (events ?? []).filter(e => !!e.code && codes.has(e.code) && e.date >= from && e.date <= today)
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0))
}

/** 거르기 전 자리(1부터)를 단 채로 거른다 — 「N위」는 원래 순위를 말한다(레버리지 · 인버스를 숨겨도 2위가 1위가 되지 않게). */
export function keepRank<R>(rows: readonly R[], keep: (r: R) => boolean): { r: R; rank: number }[] {
  return rows.flatMap((r, i) => (keep(r) ? [{ r, rank: i + 1 }] : []))
}
