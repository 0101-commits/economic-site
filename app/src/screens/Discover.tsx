// 발견 탭(판 2 과제 7). 「왜 많이 움직였을까요」(상승 · 하락 · 거래대금 칩 + 「레버리지, 인버스 숨김」 + 종목마다 이유 한 줄)
// → 「조건으로 찾기」 카드 넷(누르면 맞는 종목 목록 시트, 별로 바로 관심) → 렌즈 오늘 · 렌즈 세 보기(렌즈는 탭에서 빠졌고 여기서 들어간다).
// 자료는 이미 있는 묶음만: 홈(거래대금 상위 · 왜 움직였나 · 렌즈) · 시장 국내(상승 · 하락 · 52주 신고가 · 배당 실적 공시) · 시장 수급(종목별 투자자).
// 이유 한 줄 = 「왜 움직였나」 문장(home.reasons), 없으면 숫자 사실(거래대금 순위 · 거래량)만 — 문장을 지어내지 않는다.
// 「거래량이 평소 2배」는 카드를 열 때만 거래대금 상위 20 의 1년 일봉을 받아 계산한다(lib/personal/seriesMany).
import { useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ChevronRight, GitBranch, Route as RouteIcon, Waves, type LucideIcon } from 'lucide-react'
import { loadBundle, loadHome, useBundleRev, type HomeBundle } from '../lib/bundle'
import { changeDir, fmtNumber, fmtPct, fmtShares, shortDate } from '../lib/format'
import { isKrStock, reasonOf } from '../lib/detail'
import { useWatch } from '../lib/watch'
import { useViewParam } from '../lib/useViewParam'
import { useHideLev } from '../lib/hideLev'
import { kstDay } from '../lib/personal/calc'
import { useSeriesMany } from '../lib/personal/seriesMany'
import { bothBought, isLevInv, recentCorp, volRatio, type CorpEv } from '../lib/signals'
import { BottomSheet, Card, SegBar } from '../components/ui'
import { Switch } from '../components/personal/bits'
import { Panel, RankTable, WatchStar, type Col } from '../components/panels'
import { LensToday, MoreLink } from '../components/home/parts'
import { movers, type DomesticBundle, type Mover } from '../components/market/Domestic'
import type { FlowsBundle } from '../components/market/Flows'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

const LENS_WAYS: { to: string; label: string; note: string; icon: LucideIcon }[] = [
  { to: '/lens', label: '만약에', note: '한 지표가 움직이면 어디로 번지나', icon: GitBranch },
  { to: '/lens?m=chain', label: '사슬', note: '글이 짚은 전이 경로 10개', icon: RouteIcon },
  { to: '/lens?m=flow', label: '흐름', note: '달마다 시장을 이끈 요인', icon: Waves },
]
const RANKS = [{ key: 'up', label: '상승' }, { key: 'down', label: '하락' }, { key: 'amount', label: '거래대금' }] as const
type Rank = typeof RANKS[number]['key']
type Cond = 'both' | 'high' | 'vol' | 'corp'
const VOL_X = 2   // 「평소 2배」 — 오늘 거래량 ÷ 앞 20 거래일 평균

const pctCell = (v: number | null) => <span className={`num text-13 ${DIR_TEXT[changeDir(v, 2)]}`}>{fmtPct(v)}</span>
const fmtJo = (v: number | null | undefined) => (v == null ? null : `${fmtNumber(v / 1e12, 2)}조`)

export default function Discover() {
  const rev = useBundleRev()
  const [home, setHome] = useState<HomeBundle | null | 'err'>(null)
  const [dom, setDom] = useState<DomesticBundle | null>(null)
  const [flows, setFlows] = useState<FlowsBundle | null>(null)
  useEffect(() => { loadHome(false).then(setHome, () => setHome(h => (h && h !== 'err' ? h : 'err'))) }, [rev])
  useEffect(() => { loadBundle<DomesticBundle>('market-domestic').then(setDom, () => {}) }, [rev])
  useEffect(() => { loadBundle<FlowsBundle>('market-flows').then(setFlows, () => {}) }, [rev])
  const watch = useWatch()
  const nav = useNavigate()
  const [rank, setRank] = useViewParam<Rank>('v', 'up', RANKS.map(o => o.key))
  const [hideLev, setHideLev] = useHideLev()
  const [cond, setCond] = useState<Cond | null>(null)
  const [volOn, setVolOn] = useState(false)   // 한 번 열면 계속 센다(닫아도 카드에 종목 수가 남게)

  // 「거래량이 평소 2배」 — 시트를 열 때만 받는다(거래대금 상위 20)
  const topAll = home && home !== 'err' ? home.topAmount?.items ?? [] : []
  const volPick = volOn ? topAll.slice(0, 20).map(s => ({ code: s.code, kr: isKrStock(s.code) })) : null
  const many = useSeriesMany(volPick)

  if (home === 'err') return <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
  if (!home) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  const reasons = (home as HomeBundle & { reasons?: unknown }).reasons
  const today = kstDay()
  const lens = home.lens
  const lev = <R extends { name: string }>(rows: R[]) => (hideLev ? rows.filter(x => !isLevInv(x.name)) : rows)

  // 순위 목록 — 상승 · 하락은 코스피 · 코스닥을 합친 등락률 순(시장 › 국내 「전체」와 같은 목록)
  const amountRank = new Map(topAll.map((s, i) => [s.code, i + 1]))
  const vw = dom?.views
  const rows: Mover[] = lev(rank === 'amount' ? topAll : movers(vw, rank === 'up' ? 'gainers' : 'losers', 'all')).slice(0, 10)
  const at = rank === 'amount' ? home.topAmount : vw?.[rank === 'up' ? 'gainers' : 'losers']
  const fact = (r: Mover) => {
    const n = amountRank.get(r.code)
    const amt = n ? r.amount ?? topAll[n - 1]?.amount : null
    if (n) return `거래대금 ${n}위${amt != null ? ` (${fmtJo(amt)})` : ''}`
    return r.volume != null ? `거래량 ${fmtShares(r.volume)}` : undefined
  }
  const cols: Col<Mover>[] = [
    { key: 'name', label: '종목', get: r => r.short || r.name, role: 'name' },
    { key: 'price', label: '현재가', get: r => r.price, num: true, role: 'value' },
    { key: 'pct', label: '등락률', get: r => r.chgPct, num: true, role: 'change', render: r => pctCell(r.chgPct) },
  ]

  // 조건 카드 넷 — 이미 받은 묶음으로 바로 세는 셋 + 열 때 계산하는 하나
  const fs = flows?.views?.stocks
  const both = lev(bothBought(fs?.items, fs?.columns))
  const highs = lev([...(vw?.high52?.kospi ?? []), ...(vw?.high52?.kosdaq ?? [])].sort((a, b) => (b.marketCap ?? 0) - (a.marketCap ?? 0)))
  const krWatch = new Set(watch.ids.filter(isKrStock))
  const corp = recentCorp(vw?.corpEvents?.items as CorpEv[] | undefined, krWatch, today)
  const volHits = topAll.slice(0, 20).flatMap(s => {
    const x = volRatio(many.got.get(s.code)?.ohlc)
    return x != null && x >= VOL_X && (!hideLev || !isLevInv(s.name)) ? [{ s, x }] : []
  }).sort((a, b) => b.x - a.x)
  const CONDS: { key: Cond; title: string; note: string; n: number | null }[] = [
    { key: 'both', title: '외국인과 기관이 함께 산 종목', note: `수급을 모으는 ${Object.keys(fs?.items ?? {}).length}종목 가운데${fs?.asOf ? ` · ${shortDate(fs.asOf)}` : ''}`, n: fs ? both.length : null },
    { key: 'high', title: '52주 신고가를 낸 종목', note: `시가총액 큰 순${vw?.high52?.asOf ? ` · ${shortDate(vw.high52.asOf)}` : ''}`, n: vw?.high52 ? highs.length : null },
    { key: 'vol', title: `거래량이 평소 ${VOL_X}배 넘는 종목`, note: '거래대금 상위 20 가운데 · 앞 20일 평균 대비', n: volOn && many.total > 0 && many.done === many.total ? volHits.length : null },
    { key: 'corp', title: '실적 · 배당 공시가 난 관심 종목', note: '최근 7일 · OpenDART', n: vw?.corpEvents ? corp.length : null },
  ]
  const star = (code: string, name: string) => <WatchStar on={watch.has(code)} onToggle={() => watch.toggle(code)} label={name} />
  const close = () => setCond(null)

  return (
    <div className="flex flex-col gap-4">
      <header><h1 className="m-0 text-22 font-bold text-ink-1">발견</h1></header>

      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-stretch">
        {/* 왜 많이 움직였을까요 — 순위마다 이유 한 줄 */}
        <Panel className="pc:col-span-7 pc:h-full" title="왜 많이 움직였을까요" asOf={at?.asOf} state={at?.state}
          tools={<Switch on={hideLev} onChange={setHideLev} label="레버리지 · 인버스 숨김" />}>
          <div className="flex flex-col gap-3">
            <SegBar label="순위" options={RANKS} value={rank} onChange={setRank} />
            {rows.length
              ? <RankTable label={`${RANKS.find(o => o.key === rank)!.label} 순위`} cols={cols} rows={rows} rowKey={r => r.code} onPick={r => nav(`/i/${r.code}`)}
                  lead={r => star(r.code, r.name)}
                  note={r => reasonOf(reasons, r.code, today)?.line ?? fact(r)} />
              : <p className="m-0 text-13 text-ink-3">{dom || rank === 'amount' ? '순위 자료가 없습니다.' : '불러오는 중'}</p>}
          </div>
        </Panel>

        <div className="pc:col-span-5 flex flex-col gap-4">
          {/* 조건으로 찾기 */}
          <Card title="조건으로 찾기">
            <ul className="m-0 p-0 list-none grid grid-cols-1 sm:grid-cols-2 pc:grid-cols-1 gap-2 max-pc:pb-4">
              {CONDS.map(c => (
                <li key={c.key}>
                  <button type="button" onClick={() => { setCond(c.key); if (c.key === 'vol') setVolOn(true) }} className="fill-box w-full flex items-center gap-3 p-3 text-left border-0 cursor-pointer">
                    <span className="min-w-0 flex-1">
                      <span className="block text-15 font-bold text-ink-1">{c.title}</span>
                      <span className="block text-13 text-ink-3">{c.note}</span>
                    </span>
                    {c.n != null && <span className="num shrink-0 text-15 font-bold text-ink-1">{c.n}<span className="text-13 font-normal text-ink-3">종목</span></span>}
                    <ChevronRight size={18} aria-hidden className="shrink-0 text-ink-3" />
                  </button>
                </li>
              ))}
            </ul>
          </Card>

          {/* 렌즈 오늘 */}
          <Panel className="pc:flex-1" title="렌즈 오늘" source={lens?.asOf ? `${shortDate(lens.asOf)} 기준` : undefined} tools={<MoreLink to="/lens">렌즈로</MoreLink>}>
            {lens ? <LensToday lens={lens} /> : <p className="m-0 text-13 text-ink-3">렌즈 자료가 없습니다.</p>}
          </Panel>
        </div>

        {/* 렌즈 세 보기 — PC 는 전체 폭 한 줄에 셋 */}
        <Card className="pc:col-span-12" title="렌즈로 더 보기">
          <ul className="m-0 p-0 list-none grid grid-cols-1 pc:grid-cols-3 gap-2 max-pc:pb-4">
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

      {/* 조건 카드 시트 — 관심 탭과 같은 줄(별 · 이름 · 값), 이름을 누르면 종목 화면 */}
      <BottomSheet open={cond != null} onClose={close} title={CONDS.find(c => c.key === cond)?.title ?? '조건으로 찾기'}>
        <p className="m-0 mb-3 text-13 text-ink-3">{CONDS.find(c => c.key === cond)?.note}</p>
        <div className="overflow-y-auto max-h-[60dvh]">
          {cond === 'both' && <Rows empty="오늘 외국인과 기관이 함께 산 종목이 없어요." items={both.map(x => ({
            code: x.code, name: x.name, star: star(x.code, x.name),
            right: <span className="num text-13 text-ink-2">외국인 +{fmtShares(x.foreign)} · 기관 +{fmtShares(x.inst)}</span>,
          }))} onPick={close} />}
          {cond === 'high' && <Rows empty="52주 신고가 종목이 없어요." items={highs.map(x => ({
            code: x.code, name: x.short || x.name, star: star(x.code, x.name),
            right: <span className="flex flex-col items-end"><span className="num text-15 text-ink-1">{fmtNumber(x.price)}</span>{pctCell(x.chgPct)}</span>,
          }))} onPick={close} />}
          {cond === 'vol' && (many.done < many.total
            ? <p className="m-0 text-13 text-ink-3">계산 중 {many.done}/{many.total}</p>
            : <Rows empty={`거래량이 평소 ${VOL_X}배 넘는 종목이 없어요.`} items={volHits.map(({ s, x }) => ({
              code: s.code, name: s.short || s.name, star: star(s.code, s.name),
              right: <span className="flex flex-col items-end"><span className="num text-15 text-ink-1">평소의 {fmtNumber(x, 1)}배</span>{pctCell(s.chgPct)}</span>,
            }))} onPick={close} />)}
          {cond === 'corp' && (krWatch.size
            ? <Rows empty="최근 7일 공시가 난 관심 종목이 없어요." items={corp.map(e => ({
              code: e.code!, name: e.name || e.code!, key: `${e.code}-${e.date}-${e.rcpNo ?? e.title}`, star: star(e.code!, e.name || e.code!),
              right: <span className="flex flex-col items-end"><span className="text-13 text-ink-1">{e.title}</span><span className="num text-12 text-ink-3">{shortDate(e.date)}</span></span>,
            }))} onPick={close} />
            : <p className="m-0 text-13 text-ink-3">관심 종목이 없어요. 국내 종목을 관심에 담으면 실적 · 배당 공시를 여기서 모아 봐요.</p>)}
        </div>
      </BottomSheet>
    </div>
  )
}

/** 시트 목록 한 줄 = 별 · 이름(종목 화면으로) · 오른쪽 값. */
function Rows({ items, empty, onPick }: { items: { code: string; name: string; key?: string; star: ReactNode; right: ReactNode }[]; empty: string; onPick: () => void }) {
  if (!items.length) return <p className="m-0 text-13 text-ink-3">{empty}</p>
  return (
    <ul className="m-0 p-0 list-none divide-y divide-line">
      {items.map(it => (
        <li key={it.key ?? it.code} className="flex items-center gap-2 py-2.5">
          {it.star}
          <Link to={`/i/${it.code}`} onClick={onPick} className="min-w-0 flex-1 text-15 font-bold text-ink-1 no-underline truncate">{it.name}</Link>
          <span className="shrink-0 text-right">{it.right}</span>
        </li>
      ))}
    </ul>
  )
}

