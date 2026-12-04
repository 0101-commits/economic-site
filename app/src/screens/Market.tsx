// 시장 — 기획안 v4 4장. 머리(장 상태 줄 · 값 시각) → 자산군 버튼 7(a=) → 지표 띠(s=) → 자산군별 보기 바(v=, 범위·나라 m=) → 격자(PC 12열 / 모바일 1열).
// 판 2: 위 탭 셋(t=) — 한눈에(자산군 본문 + 맨 아래 분위기 5칸, 홈 묶음) · 뉴스(과제 5, components/market/NewsTab) · 일정(홈 묶음 일정 + 거시 달력 길).
// 판 2 과제 6: 띠 아래 자산군 한 줄(묶음 line — 규칙 문장), 국내는 「오늘 시황 한 장」(components/market/Today) — PC 는 왼쪽 띠 · 오른쪽 한 장 두 단.
// 자산군마다 묶음 하나(bundles/market-<이름>.json)만 받는다. 한 번 받은 묶음은 bundle.ts 가 기억해 다시 고르면 그 자리에서 바뀐다.
import { useEffect, useState, type ComponentType } from 'react'
import { useSearchParams } from 'react-router-dom'
import { loadBundle, loadHome, useBundleRev, type HomeBundle } from '../lib/bundle'
import { useViewParam } from '../lib/useViewParam'
import { useIsPc } from '../lib/useIsPc'
import MarketPhone from '../components/market/Phone'
import { useWatch } from '../lib/watch'
import { DataTime, MarketLine, SegBar, TopTabs } from '../components/ui'
import { Panel, StripCard } from '../components/panels'
import { MoodGrid } from '../components/home/parts'
import { RankMini, TodayCard } from '../components/market/Today'
import type { DomesticBundle } from '../components/market/Domestic'
import type { BodyProps, MarketBundle } from '../components/market/parts'
import Domestic from '../components/market/Domestic'
import Global from '../components/market/Global'
import FxRates from '../components/market/FxRates'
import Commodities from '../components/market/Commodities'
import Macro from '../components/market/Macro'
import Flows from '../components/market/Flows'
import RealEstate from '../components/market/RealEstate'
import NewsTab from '../components/market/NewsTab'
import SchedTab from '../components/market/SchedTab'

const ASSETS = [
  { key: 'kr', label: '국내', bundle: 'market-domestic', Body: Domestic },
  { key: 'global', label: '해외', bundle: 'market-global', Body: Global },
  { key: 'fxrate', label: '환율 · 금리', bundle: 'market-fxrates', Body: FxRates },
  { key: 'commod', label: '원자재', bundle: 'market-commodities', Body: Commodities },
  { key: 'macro', label: '거시', bundle: 'market-macro', Body: Macro },
  { key: 'flow', label: '수급', bundle: 'market-flows', Body: Flows },
  { key: 'realestate', label: '부동산', bundle: 'market-realestate', Body: RealEstate },
] as const
type Asset = typeof ASSETS[number]['key']
const TABS = [{ key: 'all', label: '한눈에' }, { key: 'news', label: '뉴스' }, { key: 'cal', label: '일정' }] as const
type Tab = typeof TABS[number]['key']
// 띠 칸 수(묶음이 정한다: 대부분 6, 원자재 7) → PC 한 줄 열 수
const STRIP_COLS: Record<number, string> = { 6: 'pc:grid-cols-6', 7: 'pc:grid-cols-7' }

/** 폰은 MarketPhone(components/market/Phone.tsx, 네이버 판), PC 는 MarketPc(S3 가 다시 짠다). */
export default function Market() {
  return useIsPc() ? <MarketPc /> : <MarketPhone />
}

function MarketPc() {
  const [, setParams] = useSearchParams()
  const [t, setT] = useViewParam<Tab>('t', 'all', TABS.map(o => o.key))
  const [a] = useViewParam<Asset>('a', 'kr', ASSETS.map(o => o.key))
  const [s, setS] = useViewParam<string>('s', '')
  const watch = useWatch()
  const def = ASSETS.find(o => o.key === a)!
  const [got, setGot] = useState<Partial<Record<Asset, MarketBundle | 'err'>>>({})
  // 묶음 다시 읽기(lib/bundle.ts rev) 뒤엔 그 자리에서 바꿔 끼운다 — 본문을 다시 만들지 않아 표 정렬 · 열린 시트 · 고른 칸이 남는다.
  // 다시 읽기에서 못 받으면 보던 묶음을 둔다.
  const rev = useBundleRev()
  useEffect(() => {
    loadBundle<MarketBundle>(def.bundle).then(b => setGot(m => ({ ...m, [a]: b })), () => setGot(m => ({ ...m, [a]: m[a] && m[a] !== 'err' ? m[a] : 'err' })))
  }, [a, rev])
  const [home, setHome] = useState<HomeBundle | null>(null)
  useEffect(() => { loadHome(false).then(setHome, () => {}) }, [rev])

  // 자산군을 바꾸면 그 자산군의 보기·범위·고른 지표는 처음으로(앞 자산군 값이 뒤 자산군에서 엉뚱한 칸을 고르지 않게). 기간 p 는 둔다.
  const pickAsset = (k: Asset) => setParams(prev => {
    const p = new URLSearchParams(prev)
    if (k === 'kr') p.delete('a'); else p.set('a', k)
    for (const x of ['v', 's', 'm']) p.delete(x)
    return p
  }, { replace: true })

  const b = got[a]
  const ok = b && b !== 'err' && Array.isArray(b.strip) ? b : null
  const mk = ok?.market
  const selId = s || ok?.strip[0]?.id || ''
  const Body = def.Body as ComponentType<BodyProps<never>>
  const line = (ok as (MarketBundle & { line?: { pc?: string; mobile?: string } }) | null)?.line?.pc
  // 국내만 두 단(왼쪽 띠 · 한 줄, 오른쪽 「오늘 시황 한 장」) — 홈 묶음이 와야 한 장을 그린다
  const two = a === 'kr' && !!home

  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="m-0 text-22 font-bold text-ink-1">시장</h1>
        {t === 'all' && <span className="text-15 font-bold text-ink-2">{def.label}</span>}
        <MarketLine market={mk} />
        <DataTime />
      </header>

      <TopTabs label="시장 보기" options={TABS} value={t} onChange={k => setParams(prev => {
        const p = new URLSearchParams(prev)
        if (k === 'all') p.delete('t'); else p.set('t', k)
        p.delete('n')
        return p
      }, { replace: true })} />

      {t === 'news' ? <NewsTab /> : t === 'cal' ? <SchedTab home={home} /> : <>
      {/* 자산군 7 — 좁은 화면은 한 줄 가로 스크롤 */}
      <SegBar scroll label="자산군" options={ASSETS} value={a} onChange={pickAsset} />

      {b === 'err' ? <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
        : !ok ? <p className="m-0 text-15 text-ink-3">불러오는 중</p> : (
          <>
            {/* 국내: 폰 = 띠 · 한 줄 → 시황 한 장 → 순위, PC = 전체 폭 띠 · 한 줄 → 순위(8) + 시황 한 장(4) 같은 높이 */}
            <div className={two ? 'grid grid-cols-1 pc:grid-cols-12 gap-4 items-stretch' : 'contents'}>
              <div className={two ? 'pc:col-span-12 flex flex-col gap-3' : 'flex flex-col gap-3'}>
                <div className={`grid grid-cols-2 sm:grid-cols-3 ${STRIP_COLS[ok.strip.length] ?? 'pc:grid-cols-6'} gap-2`}>
                  {ok.strip.map(it => (
                    <StripCard key={it.id} item={it} selected={it.id === selId} onSelect={() => setS(it.id)}
                      watched={watch.has(it.id)} onWatch={() => watch.toggle(it.id)} />
                  ))}
                </div>
                {/* 자산군 한 줄(수집기 규칙 문장 — 값 · 방향 · 수급만, 새 숫자 없음) */}
                {line && <p className="m-0 text-15 font-bold text-ink-1">{line}</p>}
              </div>
              {two && home && <TodayCard home={home} className="pc:col-span-4 pc:col-start-9 pc:row-start-2" />}
              {two && <RankMini b={ok as DomesticBundle} className="pc:col-span-8 pc:col-start-1 pc:row-start-2" />}
            </div>
            <Body key={a} b={ok as never} selId={selId} setS={setS} />
          </>
        )}

      {/* 분위기(홈 묶음 — 자산군과 상관없이 같다). 뉴스는 위 「뉴스」 탭으로 옮겼다 */}
      {!!home?.mood?.length && (
        <Panel title="분위기" source="1주 전 대비">
          <MoodGrid mood={home.mood} />
        </Panel>
      )}
      </>}
    </div>
  )
}
