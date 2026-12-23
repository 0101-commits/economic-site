// 관심 표 보기(판 2 과제 3 표식 3) — 현재가 · 등락률 · 거래대금 · 52주 위치 · 시가총액. 열 머리를 누르면 그 열로 정렬(다시 누르면 반대), 종목 열은 가로 스크롤에도 붙어 있다.
// 값은 묶음에 있는 종목 · 지표만 — 없으면 칸을 비운다(기획 규칙). 52주 위치 · 시가총액은 국내 시장 보기(시가총액 · 52주 신고가 · 신저가 목록)에 든 종목만 있다.
// 거시 지표는 지표 카드와 같은 읽는 값(readRow)을 현재가 칸에 쓰고 등락률은 비운다 — 원지수 · 원 등락률은 카드와 다른 숫자다(2026-12 감사).
import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { StripItem } from '../../lib/bundle'
import { changeDir, fmtNumber, fmtPct, scaled } from '../../lib/format'
import { readRow } from '../../lib/read'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const
/** 종목별 덧값(국내 시장 보기에서) — 거래대금 · 시가총액 · 52주 고가 · 저가. */
export type Extra = { amount?: number | null; cap?: number | null; high?: number | null; low?: number | null }
type Col = 'name' | 'price' | 'pct' | 'amount' | 'pos' | 'cap'
const COLS: { key: Col; label: string }[] = [
  { key: 'name', label: '종목' }, { key: 'price', label: '현재가' }, { key: 'pct', label: '등락률' },
  { key: 'amount', label: '거래대금' }, { key: 'pos', label: '52주 위치' }, { key: 'cap', label: '시가총액' },
]
/** 큰 원 금액 → 「3.40조」 · 「850억」. */
export const won = (a: number | null | undefined) => (a == null ? null : a >= 1e12 ? `${fmtNumber(a / 1e12, 2)}조` : `${fmtNumber(a / 1e8, 0)}억`)
/** 52주 범위 안 위치(0~100). 고가 · 저가 · 값 중 하나라도 없거나 범위가 0 이면 null. */
export function pos52(price: number | null | undefined, high?: number | null, low?: number | null): number | null {
  if (price == null || high == null || low == null || !(high > low)) return null
  return Math.max(0, Math.min(100, ((price - low) / (high - low)) * 100))
}

export function WatchTable({ ids, items, extra }: { ids: string[]; items: Map<string, StripItem>; extra: Map<string, Extra> }) {
  const [sort, setSort] = useState<{ col: Col; desc: boolean } | null>(null)
  const row = (id: string) => {
    const rr = readRow(items.get(id)), x = extra.get(id)
    const it = rr ? rr.item : items.get(id)
    const price = it ? scaled(it.value, it.scale) : null
    return { id, it, rr, name: it?.short || it?.label || id, price, pct: rr ? null : it?.changePct ?? null, amount: x?.amount ?? null, pos: rr ? null : pos52(price, x?.high, x?.low), cap: x?.cap ?? null }
  }
  type R = ReturnType<typeof row>
  let rows = ids.map(row)
  if (sort) {
    const k = sort.col
    // 값이 없는 줄은 늘 아래로
    rows = [...rows].sort((a: R, b: R) => {
      const va = a[k], vb = b[k]
      if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1
      const c = typeof va === 'string' ? va.localeCompare(String(vb), 'ko') : (va as number) - (vb as number)
      return sort.desc ? -c : c
    })
  }
  const click = (col: Col) => setSort(s => (s?.col === col ? { col, desc: !s.desc } : { col, desc: col !== 'name' }))
  return (
    <div className="overflow-x-auto -mx-1">
      <table className="w-full min-w-[560px] border-collapse text-13">
        <thead>
          <tr>
            {COLS.map(c => (
              <th key={c.key} scope="col" aria-sort={sort?.col === c.key ? (sort.desc ? 'descending' : 'ascending') : undefined}
                className={`h-10 pc:h-(--h-tbl-head) pc:border-b pc:border-ink-1/8 px-1 font-normal text-ink-3 whitespace-nowrap ${c.key === 'name' ? 'sticky left-0 z-[1] bg-card text-left' : 'text-right'}`}>
                <button type="button" onClick={() => click(c.key)} className="border-0 bg-transparent p-0 text-13 pc:text-12 text-inherit cursor-pointer whitespace-nowrap hover:text-ink-1">
                  {c.label}{sort?.col === c.key ? (sort.desc ? ' ▼' : ' ▲') : ''}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.id} className="h-10 pc:h-(--h-tbl-row) pc:border-b pc:border-ink-1/10">
              <th scope="row" className="sticky left-0 z-[1] bg-card px-1 text-left font-bold text-15 text-ink-1 max-w-[9rem] truncate">
                <Link to={`/i/${encodeURIComponent(r.id)}`} className="no-underline text-inherit">{r.name}</Link>
              </th>
              <td className="px-1 text-right num text-ink-1 whitespace-nowrap" title={r.rr?.line}>
                {r.rr ? <>{r.rr.value}<span className="ml-1 text-ink-3">{r.rr.read.main.short}</span></> : r.price != null ? fmtNumber(r.price, r.it!.decimals) : ''}
              </td>
              <td className={`px-1 text-right num whitespace-nowrap ${r.pct != null ? DIR_TEXT[changeDir(r.pct, 2)] : ''}`}>{r.pct != null ? fmtPct(r.pct) : ''}</td>
              <td className="px-1 text-right num text-ink-2 whitespace-nowrap">{won(r.amount) ?? ''}</td>
              <td className="px-1 text-right whitespace-nowrap">
                {r.pos != null && (
                  <span className="inline-flex items-center gap-1.5" title={`52주 최저에서 최고까지 중 ${Math.round(r.pos)}% 위치`}>
                    <span aria-hidden className="relative inline-block w-12 h-1 rounded-full bg-ink-1/10">
                      <span className="absolute top-1/2 -translate-y-1/2 size-2 rounded-full bg-ink-1" style={{ left: `calc(${r.pos}% - 4px)` }} />
                    </span>
                    <span className="num text-ink-2">{Math.round(r.pos)}%</span>
                  </span>
                )}
              </td>
              <td className="px-1 text-right num text-ink-2 whitespace-nowrap">{won(r.cap) ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
