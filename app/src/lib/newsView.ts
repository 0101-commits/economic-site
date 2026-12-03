// 뉴스 목록 고르기(판 2 과제 5) — 시장 「뉴스」 탭 · 관심 「관심 종목 뉴스」가 같은 규칙을 쓴다.
// 묶기(종목 · 지표 칩, 키워드)는 수집기(scripts/news_tags.py)가 끝냈다 — 여기선 묶음 칸을 거르고 줄 세우기만 한다.
import type { NewsBundle, NewsItem } from './bundle.ts'

const time = (x: NewsItem) => (x.at ? Date.parse(x.at) || 0 : 0)
/** 최신순(시각 없는 기사는 뒤), 같은 주소는 한 번 — 앞에 온 것의 칩에 뒤 것의 칩을 더한다. */
function merge(lists: NewsItem[][]): NewsItem[] {
  const by = new Map<string, NewsItem>()
  for (const list of lists) {
    for (const x of list) {
      const had = by.get(x.url)
      if (!had) { by.set(x.url, { ...x, tags: x.tags ? [...x.tags] : undefined }); continue }
      for (const t of x.tags ?? []) if (!(had.tags ??= []).includes(t)) had.tags.push(t)
    }
  }
  return [...by.values()].sort((a, b) => time(b) - time(a))
}

/** 주제 전체 기사(주제끼리 겹친 기사는 한 번), 최신순. */
export function allArticles(b: NewsBundle | null | undefined): NewsItem[] {
  return merge(Object.values(b?.topics ?? {}))
}

/**
 * 관심 종목 기사: 종목별 오늘 기사(byCode — 그 종목 칩을 붙인다) + 주제 기사 중 칩이 관심 id 와 겹치는 것.
 * 칩은 관심 id 를 앞으로 — 목록에서 「왜 이 기사가 여기 있는지」가 첫 칩에 보이게.
 */
export function watchArticles(b: NewsBundle | null | undefined, ids: readonly string[]): NewsItem[] {
  if (!b || !ids.length) return []
  const want = new Set(ids)
  const own = ids.flatMap(id => (b.byCode?.[id] ?? []).map(x => ({ ...x, tags: [id, ...(x.tags ?? []).filter(t => t !== id)] })))
  const tagged = allArticles(b).filter(x => x.tags?.some(t => want.has(t)))
  return merge([own, tagged]).map(x => ({ ...x, tags: x.tags && [...x.tags].sort((p, q) => Number(want.has(q)) - Number(want.has(p))) }))
}

/** 키워드 기사 — 수집기가 단 kw 로만 거른다(화면에서 낱말을 다시 쪼개지 않는다). */
export function keywordArticles(b: NewsBundle | null | undefined, w: string): NewsItem[] {
  return allArticles(b).filter(x => x.kw?.includes(w))
}
