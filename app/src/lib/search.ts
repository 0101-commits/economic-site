// 검색 첫 화면(판 2 과제 4)의 「지금 이슈」 — 순수 함수만. 화면은 components/personal/SearchOverlay.tsx.
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다. node --test 로 바로 돌린다(search.test.ts).
import type { NewsBundle, RegRow, StripItem } from './bundle.ts'
import { reasonOf, type StockRow } from './detail.ts'

/** 다른 화면(관심 탭 「종목 추가」)이 검색을 연다 — App.tsx 가 이 이벤트를 듣는다. */
export const SEARCH_EVENT = 'ecom:search'
export const openSearch = () => window.dispatchEvent(new Event(SEARCH_EVENT))

/** 한 줄: 종목 · 지표 id, 이름, 등락률, 왜 한 줄(이유 문장 · 띠 이유 · 그 주제의 오늘 기사 제목). */
export type Issue = { id: string; label: string; chgPct: number; line: string }

/**
 * 지금 이슈 n 줄 — 「왜 움직였나」 문장이나 오늘 기사가 있는 종목 · 지표를 등락 큰 순으로.
 * 종목 = 묶음 이유(home.reasons, 오늘 것만 — reasonOf) + 묶음 행 등락률. 지표 = 홈 띠 칸의 이유(reason) → 없으면 지표 사전 news 주제의 오늘 기사 제목.
 * 같은 문장은 한 번만(코스피 · 코스닥이 같은 주식 기사를 달지 않게). 값(등락률)이 없는 것은 줄을 세울 수 없어 뺀다.
 */
export function nowIssues({ reasons, stocks, strip, reg, news, today }: {
  reasons: unknown; stocks: Map<string, StockRow>; strip: StripItem[]; reg: RegRow[]; news: NewsBundle | null; today: string
}, n = 3): Issue[] {
  const out: Issue[] = []
  const seen = new Set<string>()
  const add = (i: Issue) => { if (!seen.has(i.line)) { seen.add(i.line); out.push(i) } }
  const items = (reasons as { items?: Record<string, unknown> } | null)?.items
  for (const code of Object.keys(items && typeof items === 'object' ? items : {})) {
    const r = reasonOf(reasons, code, today), row = stocks.get(code)
    if (r && row?.chgPct != null) add({ id: code, label: row.short || row.name, chgPct: row.chgPct, line: r.line })
  }
  for (const it of strip) {
    if (it.changePct == null) continue
    const topic = reg.find(x => x.id === it.id)?.news
    const art = topic ? news?.topics?.[topic]?.find(a => a.at?.slice(0, 10) === today) : undefined
    const line = it.reason?.trim() || art?.title
    if (line) add({ id: it.id, label: it.short || it.label, chgPct: it.changePct, line })
  }
  return out.sort((a, b) => Math.abs(b.chgPct) - Math.abs(a.chgPct)).slice(0, n)
}
