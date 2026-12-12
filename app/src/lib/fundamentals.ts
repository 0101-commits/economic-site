// 종목 투자 지표(판 2 과제 8) — 수집기 fundamentals.json(국내 OpenDART 사업보고서 · 미국 요약 값)을 읽어 화면 줄로 바꾼다.
// PER · PBR · 배당수익률 · 시가총액은 지금 가격으로 화면에서 계산한다(수집기는 1년에 한 번 바뀌는 값만 둔다).
// 순이익 · 순자산이 0 이하면 PER · PBR 을 계산하지 않는다(음수 배수를 적지 않는다). 값이 없으면 「—」.
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다(node --test — fundamentals.test.ts).
import { fmtNumber } from './format.ts'

type N = number | null | undefined
export type FundaRow = {
  name?: string; year?: number; reprt?: string; fetchedAt?: string
  revenue?: N; opIncome?: N; netIncome?: N; equity?: N; debt?: N; shares?: N; dps?: N
  eps?: N; bps?: N; roe?: N; opMargin?: N; debtRatio?: N
  per?: N; pbr?: N; divYield?: N; marketCap?: N   // 미국(요약 값) — 국내는 화면에서 계산
}
export type Funda = { asOf?: string; kr?: Record<string, FundaRow>; us?: Record<string, FundaRow> }
/** 투자 지표 한 줄 — id 는 용어 사전(glossary.ts) 키. */
export type Metric = { id: string; label: string; value: string }

const ok = (v: N): v is number => typeof v === 'number' && Number.isFinite(v)
const times = (v: number) => `${fmtNumber(v, 2)}배`
const pct = (v: number, d = 1) => `${fmtNumber(v, d)}%`
/** 큰 돈 — 1조 넘으면 「1,141.8조」, 아니면 「8,250억」. */
export function bigMoney(v: number, unit: string): string {
  return Math.abs(v) >= 1e12 ? `${fmtNumber(v / 1e12, 1)}조${unit}` : `${fmtNumber(v / 1e8, 0)}억${unit}`
}

/** 종목 한 줄 찾기 — 국내 6자리는 kr, 그 밖은 us(대문자). */
export function fundaRow(f: Funda | null | undefined, id: string, kr: boolean): FundaRow | undefined {
  return kr ? f?.kr?.[id] : f?.us?.[id.toUpperCase()]
}

/**
 * 투자 지표 줄(PER · PBR · 시가총액 · 배당수익률 · ROE · 영업이익률 · 부채비율 · 외국인 소진율).
 * price = 지금 가격(머리 값), fhold = 외국인 소진율(수급 묶음 마지막 날, %). 행이 없으면 외국인 소진율만(있을 때).
 */
export function invMetrics(row: FundaRow | undefined, price: number | null, kr: boolean, fhold?: number | null): Metric[] {
  const out: Metric[] = []
  const add = (id: string, label: string, v: string | null) => out.push({ id, label, value: v ?? '—' })
  if (row) {
    const p = ok(price) && price > 0 ? price : null
    if (kr) {
      add('per', 'PER', p && ok(row.eps) && row.eps > 0 ? times(p / row.eps) : null)
      add('pbr', 'PBR', p && ok(row.bps) && row.bps > 0 ? times(p / row.bps) : null)
      add('mktcap', '시가총액', p && ok(row.shares) && row.shares > 0 ? bigMoney(p * row.shares, '원') : null)
      add('divYield', '배당수익률', p && ok(row.dps) && row.dps >= 0 ? pct((row.dps / p) * 100, 2) : null)
    } else {
      add('per', 'PER', ok(row.per) && row.per > 0 ? times(row.per) : p && ok(row.eps) && row.eps > 0 ? times(p / row.eps) : null)
      add('pbr', 'PBR', ok(row.pbr) && row.pbr > 0 ? times(row.pbr) : null)
      add('mktcap', '시가총액', ok(row.marketCap) && row.marketCap > 0 ? bigMoney(row.marketCap, ' 달러') : null)
      add('divYield', '배당수익률', ok(row.divYield) && row.divYield >= 0 ? pct(row.divYield, 2) : null)
    }
    add('roe', 'ROE', ok(row.roe) ? pct(row.roe) : null)
    add('opMargin', '영업이익률', ok(row.opMargin) ? pct(row.opMargin) : null)
    add('debtRatio', '부채비율', ok(row.debtRatio) ? pct(row.debtRatio) : null)
  }
  if (kr && ok(fhold)) add('fhold', '외국인 소진율', pct(fhold, 2))
  return out
}

/**
 * 투자 지표 줄이 없을 때 한 줄. 국내는 수집기가 시가총액 · 거래대금 상위 종목부터 모은다.
 * 미국은 그렇게 모으지 않는다(수집 대상 목록이 비어 있다) — 곧 채워질 것처럼 말하지 않는다.
 */
export function fundaEmpty(loading: boolean, kr: boolean): string {
  if (loading) return '투자 지표를 불러오는 중이에요'
  return kr ? '아직 투자 지표를 모으지 않은 종목이에요. 시가총액, 거래대금 상위 종목부터 모아요.' : '미국 종목은 아직 투자 지표를 모으지 않아요.'
}

/** 기준 글 — 국내 「2025년 사업보고서 · OpenDART」, 미국 「미국 종목 요약 값」. PER · PBR · 배당수익률은 지금 가격으로 계산한다는 꼬리. */
export function fundaBasis(row: FundaRow | undefined, kr: boolean): string | null {
  if (!row) return null
  return kr ? `${row.year ? `${row.year}년 ` : ''}사업보고서 · OpenDART, PER · PBR · 배당수익률은 지금 가격으로 계산` : '미국 종목 요약 값'
}
