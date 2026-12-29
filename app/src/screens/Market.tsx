// 시장 — 폰 = MarketPhone(components/market/Phone.tsx, 네이버 판 m03 · m04), PC = MarketPc(네이버 판 p03: 왼쪽 메뉴 + 제목 · 작은 지표 카드 · 한 줄 상자 · 표 카드 · 자산군 본문).
// 위 탭(t=) 뉴스 · 일정은 PC 에서 메뉴 없이 넓은 한 칸. 국내는 「순위」 + 「오늘 시황 한 장」(components/market/Today) 두 칸.
// 자산군마다 묶음 하나(bundles/market-<이름>.json)만 받는다. 한 번 받은 묶음은 bundle.ts 가 기억해 다시 고르면 그 자리에서 바뀐다.
import { useEffect, useMemo, useState, type ComponentType } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { loadBundle, loadHome, shownUnit, useBundleRev, type HomeBundle, type StripItem } from '../lib/bundle'
import { fmtNumber, scaled } from '../lib/format'
import { overlayBundle } from '../lib/live'
import { useLive } from '../lib/liveStore'
import { useViewParam } from '../lib/useViewParam'
import { KR_MENU } from '../lib/nav'
import { useIsPc } from '../lib/useIsPc'
import MarketPhone from '../components/market/Phone'
import { useWatch } from '../lib/watch'
import { AiBox, AsOfBadge, Card, CARD_LINE, DataTime } from '../components/ui'
import { Panel, RankTable, StripCard, type Col } from '../components/panels'
import { MoodGrid } from '../components/home/parts'
import { TodayCard } from '../components/market/Today'
import type { DomesticBundle } from '../components/market/Domestic'
import type { FxRatesBundle } from '../components/market/FxRates'
import { ChangeText, type BodyProps, type MarketBundle } from '../components/market/parts'
import Domestic from '../components/market/Domestic'
import Global from '../components/market/Global'
import FxRates from '../components/market/FxRates'
import Commodities from '../components/market/Commodities'
import Macro from '../components/market/Macro'
import Flows from '../components/market/Flows'
import RealEstate from '../components/market/RealEstate'
import NewsTab from '../components/market/NewsTab'
import SchedTab from '../components/market/SchedTab'
import PcSideMenu, { type SideItem } from '../components/shell/PcSideMenu'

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

/** 폰은 MarketPhone(components/market/Phone.tsx), PC 는 MarketPc(아래). */
export default function Market() {
  return useIsPc() ? <MarketPc /> : <MarketPhone />
}


// PC 왼쪽 메뉴(p03) — 위 탭 하나(국내 · 해외 · 지표)의 하위 보기. 주소는 명세 2-5 표 그대로.
const GLOBAL_MENU: SideItem[] = [{ key: 'global', label: '해외', to: '/market?a=global' }]
const IND_MENU: SideItem[] = [
  { key: 'main', label: '지표 홈', to: '/market?a=fxrate&v=main' }, { key: 'fx', label: '환율', to: '/market?a=fxrate&v=fx' },
  { key: 'rates', label: '금리', to: '/market?a=fxrate&v=rates' }, { key: 'commod', label: '원자재', to: '/market?a=commod' },
  { key: 'macro', label: '거시', to: '/market?a=macro' }, { key: 'realestate', label: '부동산', to: '/market?a=realestate' },
]
const MAIN_IDS = ['usdkrw', 'eurkrw', 'wti', 'gold', 'us10y', 'kr10y']   // 「지표 홈」 6칸(폰 「주요」와 같다 — 홈 묶음 + 환율 묶음의 띠)
const COMMOD_IDS = ['wti', 'brent', 'gold', 'silver']   // 「지표 홈」 원자재 표 — 홈 묶음 띠에 있는 것만(원자재 묶음은 새로 받지 않는다)

/** 지표 표 열(p03): 이름 · 현재 · 전일 대비 · 등락률 · 기준. 금리(단위 %)는 등락률을 비운다. */
const IND_COLS: Col<StripItem>[] = [
  { key: 'name', label: '이름', get: r => r.short || r.label, role: 'name' },
  { key: 'value', label: '현재', get: r => scaled(r.value, r.scale), num: true, role: 'value',
    render: r => `${fmtNumber(scaled(r.value, r.scale), r.decimals)}${shownUnit(r) === '%' ? '%' : ''}` },
  { key: 'chg', label: '전일 대비', get: r => r.change, num: true, render: r => <ChangeText chg={scaled(r.change, r.scale)} decimals={r.decimals} /> },
  { key: 'pct', label: '등락률', get: r => r.changePct, num: true, role: 'change', render: r => (shownUnit(r) === '%' || r.changePct == null ? null : <ChangeText pct={r.changePct} />) },
  { key: 'asOf', label: '기준', get: r => r.asOf, role: 'sub', render: r => <AsOfBadge asOf={r.asOf} state={r.state} /> },
]

/** 지표 표 카드(p03) — 흰 상자 + 제목 줄 「더보기 ›」 + 표(머리 28 · 줄 37). 줄을 누르면 지표 상세. */
function IndTable({ title, rows, more }: { title: string; rows: StripItem[]; more: string }) {
  const nav = useNavigate()
  if (!rows.length) return null
  return (
    <Card className={CARD_LINE} title={title} more={{ to: more }}>
      <RankTable label={title} cols={IND_COLS} rows={rows} rowKey={r => r.id} onPick={r => nav(`/i/${r.id}`)} />
    </Card>
  )
}

/**
 * PC 시장 · 지표(네이버 판 p03): 왼쪽 메뉴 172 + 오른쪽(화면 제목 → 작은 지표 카드 → 한 줄 상자 → 표 카드 두 칸 격자 → 자산군 본문).
 * 뉴스(t=news) · 일정(t=cal)은 왼쪽 메뉴 없이 넓은 한 칸. 위 탭(마켓 · 국내 · 해외 · 지표 · 뉴스)은 PC 머리 메뉴 줄이 맡는다.
 */
function MarketPc() {
  const [params] = useSearchParams()
  const [t] = useViewParam<Tab>('t', 'all', TABS.map(o => o.key))
  const [a] = useViewParam<Asset>('a', 'kr', ASSETS.map(o => o.key))
  const [s, setS] = useViewParam<string>('s', '')
  // v · m 은 자산군 본문(FxRates · Domestic …)이 허용 목록과 함께 읽는다 — 여기선 하위 보기를 가르는 값만 본다
  const v = params.get('v') ?? ''
  const m = params.get('m') ?? ''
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
  // 훅은 모두 여기까지 — 아래 뉴스 · 일정이 먼저 끝나므로 그 뒤에 훅을 두면 메뉴를 옮길 때 개수가 달라져 화면이 비어 버린다(2026-12-28).
  // 순서는 npm run lint, 옮기기는 tests/move.mjs 가 본다.
  const b = got[a]
  const lv = useLive()
  const ok = useMemo(() => (b && b !== 'err' && Array.isArray(b.strip) ? overlayBundle(b, lv.items, lv.at) : null), [b, lv])

  if (t === 'news' || t === 'cal') {
    return (
      <div className="flex flex-col gap-4">
        <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="m-0 text-22 font-bold text-ink-1">{t === 'news' ? '뉴스' : '일정'}</h1>
          <DataTime />
        </header>
        {t === 'news' ? <NewsTab /> : <SchedTab home={home} />}
      </div>
    )
  }

  // 하위 보기(폰 Phone.tsx 와 같은 판정): 국내 = 시세 · 수급, 해외 하나, 지표 = 지표 홈 · 환율 · 금리 · 원자재 · 거시 · 부동산
  const group: 'kr' | 'global' | 'ind' = a === 'kr' || a === 'flow' ? 'kr' : a === 'global' ? 'global' : 'ind'
  const cur = group === 'kr' ? (a === 'flow' ? 'flow' : 'quote')
    : group === 'global' ? 'global'
      : a === 'fxrate' ? (v === 'fx' ? 'fx' : v === 'rates' || v === 'curves' || v === 'banks' ? 'rates' : 'main') : a
  const menu = group === 'kr' ? KR_MENU : group === 'global' ? GLOBAL_MENU : IND_MENU
  const title = group === 'kr' ? (cur === 'flow' ? '수급' : '국내') : group === 'global' ? '해외' : cur === 'main' ? '지표' : menu.find(o => o.key === cur)!.label

  const selId = s || ok?.strip[0]?.id || ''
  const Body = def.Body as ComponentType<BodyProps<never>>
  const line = (ok as (MarketBundle & { line?: { pc?: string; mobile?: string } }) | null)?.line
  const lineText = line?.pc || line?.mobile
  // 옛 딥링크(고른 지표 s · 범위 m 이 붙은 주소)는 지표 홈에서도 자산군 본문을 그려 그 칸을 보인다
  const deep = !!(m || s)
  const isMain = cur === 'main'

  // 지표 홈: 홈 묶음 + 환율 묶음 띠(새 자료 없음). 표 = 환율 · 원자재 · 금리 각 4줄
  const fxb = isMain ? (ok as unknown as FxRatesBundle | null) : null
  const pool = new Map<string, StripItem>()
  for (const it of [...(home?.strip ?? []), ...(fxb?.strip ?? [])]) pool.set(it.id, it)
  const pick = (ids: string[]) => ids.map(id => pool.get(id)).filter((x): x is StripItem => !!x)
  const fxRows = fxb?.views?.fx?.length ? fxb.views.fx : fxb?.strip.filter(x => ['usdkrw', 'usdjpy', 'jpykrw', 'eurkrw'].includes(x.id)) ?? []
  const rateRows = fxb?.views?.rates?.length ? fxb.views.rates : fxb?.strip.filter(x => ['us10y', 'kr10y'].includes(x.id)) ?? []

  const strip = isMain ? pick(MAIN_IDS) : ok?.strip ?? []
  const wait = b === 'err' ? <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p> : !ok ? <p className="m-0 text-15 text-ink-3">불러오는 중</p> : null

  return (
    <div className="grid grid-cols-[minmax(112px,172px)_minmax(0,1fr)] gap-6 items-start">
      <PcSideMenu label={`${group === 'kr' ? '국내' : group === 'global' ? '해외' : '지표'} 보기`} items={menu} value={cur} />
      <div className="min-w-0 flex flex-col gap-4">
        <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="m-0 text-22 font-bold text-ink-1">{title}</h1>
          <DataTime />
        </header>

        {wait ?? (
          <>
            {/* 작은 지표 카드 — 1366 에서 한 줄 6칸, 좁으면 줄을 바꾼다 */}
            <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-2">
              {strip.map(it => isMain
                ? <StripCard key={it.id} item={{ ...it, reason: undefined, reasonShort: undefined }} to={`/i/${it.id}`} />
                : <StripCard key={it.id} item={it} selected={it.id === selId} onSelect={() => setS(it.id)} watched={watch.has(it.id)} onWatch={() => watch.toggle(it.id)} />)}
            </div>
            {/* 자산군 한 줄(수집기 규칙 문장 — 값 · 방향 · 수급만, 새 숫자 없음) */}
            {lineText && <AiBox label="오늘 한 줄">{lineText}</AiBox>}

            {/* 표 카드 두 칸 격자 */}
            {isMain && (
              <div className="grid grid-cols-1 min-[1100px]:grid-cols-2 gap-4 items-start">
                <IndTable title="환율" rows={fxRows.slice(0, 4)} more="/market?a=fxrate&v=fx" />
                <IndTable title="원자재" rows={pick(COMMOD_IDS)} more="/market?a=commod" />
                <IndTable title="금리" rows={rateRows.slice(0, 4)} more="/market?a=fxrate&v=rates" />
              </div>
            )}
            {cur === 'quote'
              ? <Domestic key={a} b={ok as unknown as DomesticBundle} selId={selId} setS={setS} today={home ? cls => <TodayCard home={home} className={cls} /> : undefined} />
              : (!isMain || deep) && <Body key={a} b={ok as never} selId={selId} setS={setS} />}
          </>
        )}

        {/* 분위기(홈 묶음 — 자산군과 상관없이 같다) */}
        {!!home?.mood?.length && (
          <Panel title="시장 심리" source="1주 전 대비">
            <MoodGrid mood={home.mood} />
          </Panel>
        )}
      </div>
    </div>
  )
}
