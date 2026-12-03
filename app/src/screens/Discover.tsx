// 발견 탭(판 2 과제 2 — 아래 탭 「발견」). 많이 거래된 종목(+ 왜 움직였나 한 줄) → 렌즈 오늘 → 렌즈 세 보기로 가는 길.
// 4단계(과제 7)에서 순위 칩 · 조건 카드 · 「레버리지, 인버스 숨김」이 붙는다. 렌즈(/lens)는 탭에서 빠졌지만 주소는 그대로이고 여기 맨 아래에서 들어간다.
// 자료는 홈 묶음 하나(topAmount · reasons · lens) — 홈 · 오른쪽 패널과 같은 것을 다시 받지 않는다(lib/bundle.ts 가 기억).
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ChevronRight, GitBranch, Route as RouteIcon, Waves, type LucideIcon } from 'lucide-react'
import { loadHome, useBundleRev, type HomeBundle, type Stock } from '../lib/bundle'
import { changeDir, fmtNumber, fmtPct, shortDate } from '../lib/format'
import { reasonOf } from '../lib/detail'
import { useWatch } from '../lib/watch'
import { kstDay } from '../lib/personal/calc'
import { Card } from '../components/ui'
import { Panel, RankTable, WatchStar, type Col } from '../components/panels'
import { LensToday, MoreLink } from '../components/home/parts'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

const LENS_WAYS: { to: string; label: string; note: string; icon: LucideIcon }[] = [
  { to: '/lens', label: '만약에', note: '한 지표가 움직이면 어디로 번지나', icon: GitBranch },
  { to: '/lens?m=chain', label: '사슬', note: '글이 짚은 전이 경로 10개', icon: RouteIcon },
  { to: '/lens?m=flow', label: '흐름', note: '달마다 시장을 이끈 요인', icon: Waves },
]

export default function Discover() {
  const rev = useBundleRev()
  const [home, setHome] = useState<HomeBundle | null | 'err'>(null)
  useEffect(() => { loadHome(false).then(setHome, () => setHome(h => (h && h !== 'err' ? h : 'err'))) }, [rev])
  const watch = useWatch()
  const nav = useNavigate()

  if (home === 'err') return <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
  if (!home) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  // 종목 「왜 움직였나」(묶음 home.reasons — 계약 C4): 행 이름 아래 회색 한 줄. 없는 행은 줄 없음.
  const reasons = (home as HomeBundle & { reasons?: unknown }).reasons
  const today = kstDay()
  const lens = home.lens
  const cols: Col<Stock>[] = [
    { key: 'name', label: '종목', get: r => r.short || r.name, role: 'name' },
    { key: 'price', label: '현재가', get: r => r.price, num: true, role: 'value' },
    { key: 'pct', label: '등락률', get: r => r.chgPct, num: true, role: 'change',
      render: r => <span className={`num text-13 ${DIR_TEXT[changeDir(r.chgPct, 2)]}`}>{fmtPct(r.chgPct)}</span> },
    { key: 'amount', label: '거래대금', get: r => (r.amount == null ? null : r.amount / 1e12), num: true, role: 'sub',
      render: r => (r.amount == null ? null : `${fmtNumber(r.amount / 1e12, 2)}조`) },
  ]

  return (
    <div className="flex flex-col gap-4">
      <header><h1 className="m-0 text-22 font-bold text-ink-1">발견</h1></header>

      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-start">
        {/* 많이 거래된 종목 + 왜 움직였나 */}
        <Panel className="pc:col-span-7" title="많이 거래된 종목" source={reasons ? '거래대금 상위 · 왜 움직였는지 한 줄씩' : '거래대금 상위'} asOf={home.topAmount?.asOf} state={home.topAmount?.state} liveUntil={home.topAmount?.liveUntil}>
          {home.topAmount?.items.length
            ? <RankTable label="거래대금 상위 종목" cols={cols} rows={home.topAmount.items.slice(0, 10)} rowKey={r => r.code} onPick={r => nav(`/i/${r.code}`)}
                lead={r => <WatchStar on={watch.has(r.code)} onToggle={() => watch.toggle(r.code)} label={r.name} />}
                note={r => reasonOf(reasons, r.code, today)?.line} />
            : <p className="m-0 text-13 text-ink-3">거래대금 자료가 없습니다.</p>}
        </Panel>

        <div className="pc:col-span-5 flex flex-col gap-4">
          {/* 렌즈 오늘 */}
          <Panel title="렌즈 오늘" source={lens?.asOf ? `${shortDate(lens.asOf)} 기준` : undefined} tools={<MoreLink to="/lens">렌즈로</MoreLink>}>
            {lens ? <LensToday lens={lens} /> : <p className="m-0 text-13 text-ink-3">렌즈 자료가 없습니다.</p>}
          </Panel>

          {/* 렌즈 세 보기 */}
          <Card title="렌즈로 더 보기">
            <ul className="m-0 p-0 list-none flex flex-col gap-2 max-pc:pb-4">
              {LENS_WAYS.map(({ to, label, note, icon: Icon }) => (
                <li key={to}>
                  <Link to={to} className="fill-box flex items-center gap-3 p-3 no-underline">
                    <span className="size-9 shrink-0 inline-flex items-center justify-center rounded-full bg-card text-ink-2"><Icon size={18} aria-hidden /></span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-15 font-bold text-ink-1">{label}</span>
                      <span className="block text-13 text-ink-3">{note}</span>
                    </span>
                    <ChevronRight size={18} aria-hidden className="shrink-0 text-ink-3" />
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  )
}
