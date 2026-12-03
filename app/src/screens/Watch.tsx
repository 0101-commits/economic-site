// 관심 탭(판 2 과제 2 — 아래 탭 「관심」). 별을 누른 지표 · 종목 전부(담은 순서) + 최근 본.
// 2단계(과제 3)에서 그룹 칩 · 「왜 움직였나」 한 줄 · 표 보기가 여기에 붙는다. 관심은 이 기기의 id 목록뿐(lib/watch.ts).
// 별을 끈 줄은 이 화면을 떠날 때까지 자리에 남는다(빈 별) — 잘못 눌러도 다시 켜면 된다.
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useWatch } from '../lib/watch'
import { readRecent, type Recent } from '../lib/personal/store'
import { Card } from '../components/ui'
import { useItems } from '../components/Rail'
import { EmptyNote, MoreLink, ValueRows } from '../components/home/parts'

const RECENT_MAX = 10
const idOf = (r: Recent) => (r.to.startsWith('/i/') ? decodeURIComponent(r.to.slice(3)) : '')

export default function Watch() {
  const watch = useWatch()
  // 이 화면에서 본 id: 끈 것도 남기고 새로 켠 것은 뒤에 붙인다
  const [ids, setIds] = useState(watch.ids)
  useEffect(() => { setIds(prev => [...prev, ...watch.ids.filter(id => !prev.includes(id))]) }, [watch.ids])
  const { pathname } = useLocation()
  const [recent, setRecent] = useState<Recent[]>(readRecent)
  useEffect(() => { setRecent(readRecent()) }, [pathname])
  const recentIds = recent.map(idOf).filter(Boolean).slice(0, RECENT_MAX)
  const items = useItems([...ids, ...recentIds])

  return (
    <div className="flex flex-col gap-4">
      <header className="flex items-baseline gap-2">
        <h1 className="m-0 text-22 font-bold text-ink-1">관심</h1>
        {watch.ids.length > 0 && <span className="num text-15 text-ink-3">{watch.ids.length}</span>}
      </header>

      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-start">
        <Card className="pc:col-span-7" title="담은 것">
          {ids.length ? <ValueRows ids={ids} items={items} watched={watch.has} onWatch={watch.toggle} />
            : <EmptyNote title="아직 담은 종목이 없어요" action={<MoreLink to="/discover">발견에서 찾아보기</MoreLink>}>지표 · 종목 옆 별을 누르면 여기에 모여요</EmptyNote>}
        </Card>
        <Card className="pc:col-span-5" title="최근 본">
          {recentIds.length ? <ValueRows ids={recentIds} items={items} watched={watch.has} onWatch={watch.toggle} />
            : <p className="m-0 pb-4 text-13 text-ink-3">상세를 연 지표 · 종목이 여기에 남아요(이 기기에만).</p>}
        </Card>
      </div>
    </div>
  )
}
