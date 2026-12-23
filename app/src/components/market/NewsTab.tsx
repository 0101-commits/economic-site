// 시장 「뉴스」 탭(판 2 과제 5) — 묶음 칩 주요 · 관심 종목 · #키워드(그날 여러 기사에 되풀이된 낱말, 수집기가 고른다).
// 고른 묶음은 주소 n(주요는 기본이라 안 남긴다). 그날 키워드가 바뀌어 주소의 키워드가 없으면 주요로 읽는다.
import { useEffect, useState } from 'react'
import { loadNews, useBundleRev, type NewsBundle } from '../../lib/bundle'
import { allArticles, keywordArticles, watchArticles } from '../../lib/newsView'
import { useViewParam } from '../../lib/useViewParam'
import { useWatch } from '../../lib/watch'
import { AsOfBadge, Card, SegBar } from '../ui'
import { NewsFeed } from '../news/NewsFeed'

export default function NewsTab() {
  const watch = useWatch()
  const rev = useBundleRev()
  const [b, setB] = useState<NewsBundle | null | 'err'>(null)
  useEffect(() => { loadNews().then(setB, () => setB(m => (m && m !== 'err' ? m : 'err'))) }, [rev])
  const ok = b && b !== 'err' ? b : null
  const groups = [
    { key: 'top', label: '주요' }, { key: 'watch', label: '관심 종목' },
    ...(ok?.keywords ?? []).map(k => ({ key: `k:${k.w}`, label: `#${k.w} ${k.n}` })),
  ]
  const [n, setN] = useViewParam<string>('n', 'top', ok ? groups.map(g => g.key) : undefined)
  const items = !ok ? [] : n === 'watch' ? watchArticles(ok, watch.ids) : n.startsWith('k:') ? keywordArticles(ok, n.slice(2)) : allArticles(ok)
  const empty = n === 'watch'
    ? (watch.ids.length ? '오늘은 관심 종목 이름이 든 기사가 없습니다' : '관심에 담은 종목이 없습니다')
    : '오늘 모은 기사가 없습니다'
  const head = <span className="inline-flex items-center gap-2">뉴스 {ok && <AsOfBadge asOf={ok.asOf} />}</span>
  // PC: 목록 8칸 + 오른쪽 4칸 묶음 고르기(세로 목록, 같은 높이). 폰은 위 칩 한 줄.
  return (
    <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-stretch">
      <Card top className="pc:col-span-8" title={head}>
        {b === 'err' ? <p className="m-0 text-15 text-ink-2">뉴스를 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.</p>
          : !ok ? <p className="m-0 text-15 text-ink-3">불러오는 중</p> : (
            <div className="flex flex-col gap-2">
              <div className="pc:hidden"><SegBar scroll label="뉴스 묶음" options={groups} value={n} onChange={setN} /></div>
              {items.length ? <NewsFeed key={n} items={items} names={ok.names} name="뉴스" />
                : <p className="m-0 py-4 text-13 text-ink-3">{empty}</p>}
            </div>
          )}
      </Card>
      <Card className="max-pc:hidden pc:col-span-4 pc:self-start pc:sticky pc:top-[calc(var(--sticky-top)+16px)]" title="묶음 고르기">
        <ul className="m-0 p-0 list-none flex flex-col gap-1">
          {groups.map(g => (
            <li key={g.key}>
              <button type="button" aria-pressed={n === g.key} onClick={() => setN(g.key)}
                className={`w-full h-10 px-3 flex items-center rounded-chip border-0 cursor-pointer text-15 text-left ${n === g.key ? 'bg-fill font-bold text-ink-1' : 'bg-transparent text-ink-2 hover:text-ink-1'}`}>
                {g.label}
              </button>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
