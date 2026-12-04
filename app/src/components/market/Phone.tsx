// 시장 폰 화면(네이버 판 m03 · m04). 「시장」 h1 · 「한눈에, 뉴스, 일정」 위 탭 · 자산군 칩 7칸은 없다 — 앱 위 탭 7(shell/TopTabBar)과 아래 하위 탭이 대신한다.
//   국내 = 하위 탭 「시세, 수급」, 지표 = 「주요, 환율, 금리, 원자재, 거시, 부동산」, 해외 = 하위 탭 없음, 뉴스(t=news) · 일정(t=cal)은 위 탭이 없다.
// 주소는 그대로다: a(자산군) · v(보기) · s(고른 지표) · m(범위) · t(뉴스, 일정). 새 보기 값은 v=main(지표 「주요」) 하나.
// 이 파일은 폰(<980) 전용 — PC 는 Market.tsx 의 MarketPc(S3 가 다시 짠다). 옛 자산군 본문(Domestic · Global · …)은 그대로 재사용하고,
// 폰에서 새 목록 셀로 옮기지 못한 칸(업종, 시장 폭, 수익률 곡선 …)은 「더 보기」 상자 안에 그대로 둔다.
import { useEffect, useState, type ComponentType, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { loadBundle, loadHome, shownUnit, useBundleRev, type HomeBundle, type StripItem } from '../../lib/bundle'
import { changeDir, fmtChange, fmtNumber, fmtPct, scaled, staleHours } from '../../lib/format'
import { briefFacts } from '../../lib/signals'
import { useViewParam } from '../../lib/useViewParam'
import { AiBox, AsOfBadge, Card, IndicatorRow, TopTabs } from '../ui'
import { More, StripCard } from '../panels'
import type { BodyProps, MarketBundle } from './parts'
import Domestic, { type DomesticBundle } from './Domestic'
import Global from './Global'
import FxRates, { type FxRatesBundle } from './FxRates'
import Commodities, { type CommoditiesBundle } from './Commodities'
import Macro from './Macro'
import Flows from './Flows'
import RealEstate from './RealEstate'
import NewsTab from './NewsTab'
import SchedTab from './SchedTab'
import RankList from './Rank'
import { TodayCard } from './Today'

type Asset = 'kr' | 'global' | 'fxrate' | 'commod' | 'macro' | 'flow' | 'realestate'
const ASSETS: readonly Asset[] = ['kr', 'global', 'fxrate', 'commod', 'macro', 'flow', 'realestate']
const BUNDLE: Record<Asset, string> = {
  kr: 'market-domestic', global: 'market-global', fxrate: 'market-fxrates', commod: 'market-commodities',
  macro: 'market-macro', flow: 'market-flows', realestate: 'market-realestate',
}
const BODY: Record<Asset, ComponentType<BodyProps<never>>> = {
  kr: Domestic as never, global: Global as never, fxrate: FxRates as never, commod: Commodities as never,
  macro: Macro as never, flow: Flows as never, realestate: RealEstate as never,
}

// 하위 탭
const KR_TABS = [{ key: 'quote', label: '시세' }, { key: 'flow', label: '수급' }] as const
const IND_TABS = [
  { key: 'main', label: '주요' }, { key: 'fx', label: '환율' }, { key: 'rates', label: '금리' },
  { key: 'commod', label: '원자재' }, { key: 'macro', label: '거시' }, { key: 'realestate', label: '부동산' },
] as const
type KrTab = typeof KR_TABS[number]['key']
type IndTab = typeof IND_TABS[number]['key']
const MAIN_IDS = ['usdkrw', 'eurkrw', 'wti', 'gold', 'us10y', 'kr10y']   // 「주요」 6칸(홈 묶음 + 환율 묶음의 띠 — 새 자료 없음)

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

/** 3열 그리드 카드(m03). ui.tsx GridCells 와 같은 모양에 「상승/하락」 종목 수 칸(breadth)을 더했다. onSelect = 고르기, to = 링크. */
function Cells({ items, selected, onSelect, label }: { items: StripItem[]; selected?: string; onSelect?: (id: string) => void; label: string }) {
  return (
    <ul aria-label={label} className="m-0 p-0 list-none grid grid-cols-3 gap-x-2 gap-y-3.5">
      {items.map(it => {
        const breadth = it.up != null && it.down != null
        const v = scaled(it.value, it.scale), chg = scaled(it.change, it.scale)
        const stale = staleHours(it) != null
        const dir = stale ? 'flat' : it.changePct != null ? changeDir(it.changePct, 2) : changeDir(chg, it.decimals)
        const unit = shownUnit(it)
        const on = selected === it.id
        const body = (
          <>
            <span className="block text-13 font-medium text-ink-1 [overflow-wrap:anywhere]">{it.shortM || it.short || it.label}</span>
            <span className={`block num text-17 font-bold leading-[23px] ${stale ? 'text-ink-3' : 'text-ink-1'}`}>
              {breadth ? `${it.up}/${it.down}` : fmtNumber(v, it.decimals)}{unit && <span className="ml-0.5 text-13 font-normal text-ink-3">{unit}</span>}
            </span>
            <span className={`block num text-13 font-medium ${DIR_TEXT[dir]} ${breadth ? '!text-ink-2' : ''}`}>
              {breadth ? `보합 ${it.flat ?? '—'}` : chg != null ? fmtChange(chg, it.changePct, it.decimals) : it.changePct != null ? fmtPct(it.changePct) : ' '}
            </span>
            <span className="block leading-4"><AsOfBadge asOf={it.asOf} state={it.state} liveUntil={it.liveUntil} srcAt={it.srcAt} live={it.liveBadge} size={10} /></span>
          </>
        )
        return (
          <li key={it.id} className="min-w-0">
            {onSelect
              ? <button type="button" onClick={() => onSelect(it.id)} aria-pressed={on} className={`block w-full p-0 text-left rounded-btn border-0 cursor-pointer text-ink-1 ${on ? 'bg-fill' : 'bg-transparent'}`}>{body}</button>
              : <div>{body}</div>}
          </li>
        )
      })}
    </ul>
  )
}

/** 투자자 동향 막대(m03): 외국인 · 기관 · 개인 세 기둥. 길이 = 크기, 색 = 순매수(상승색) · 순매도(하락색), 값은 기둥 위에. */
function InvestorBars({ today, unit }: { today: { foreign: number | null; inst: number | null; retail: number | null }; unit: string }) {
  const bars = [{ k: 'foreign', label: '외국인', v: today.foreign }, { k: 'inst', label: '기관', v: today.inst }, { k: 'retail', label: '개인', v: today.retail }]
  const max = Math.max(1, ...bars.map(b => Math.abs(b.v ?? 0)))
  const word = unit === '억원' ? '억' : unit
  return (
    <ul aria-label="오늘 투자자별 순매수" className="m-0 p-0 list-none flex items-end justify-center gap-10 pt-2">
      {bars.map(b => {
        const dir = changeDir(b.v)
        return (
          <li key={b.k} className="flex flex-col items-center gap-1">
            <span className={`num text-14 font-bold ${DIR_TEXT[dir]}`}>{b.v == null ? '—' : `${b.v > 0 ? '+' : ''}${fmtNumber(b.v, 0)}${word}`}</span>
            <span aria-hidden className={`block w-14 rounded-t-badge ${dir === 'up' ? 'bg-up-fill' : dir === 'down' ? 'bg-down-fill' : 'bg-flat'}`} style={{ height: `${Math.max(2, (Math.abs(b.v ?? 0) / max) * 88)}px` }} />
            <span className="text-14 text-ink-2">{b.label}</span>
          </li>
        )
      })}
    </ul>
  )
}

/** 「더 보기」 상자: 옛 자산군 본문(목차 · 격자 패널)을 접어 둔다. open 이면(주소에 v · m 이 있는 옛 딥링크) 처음부터 펼친다. */
function OldBody({ title, hint, open: init, children }: { title: string; hint: string; open?: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(!!init)
  return (
    <Card title={title}>
      {!open && <button type="button" onClick={() => setOpen(true)} className="w-full inline-flex items-center justify-center h-(--h-more) px-4 border-0 rounded-btn bg-band cursor-pointer text-17 font-medium text-ink-1 hover:bg-line">{hint}</button>}
      {open && <div className="flex flex-col gap-4 -mx-5 px-0">{children}</div>}
    </Card>
  )
}

function IndicatorList({ rows, name }: { rows: StripItem[]; name: string }) {
  return rows.length
    ? <More rows={rows} name={name} unit="개">{shown => <ul className="m-0 p-0 list-none">{shown.map(it => <IndicatorRow key={it.id} item={it} to={`/i/${it.id}`} />)}</ul>}</More>
    : <p className="m-0 py-4 text-13 text-ink-3">자료가 없어요</p>
}

export default function MarketPhone() {
  const [params, setParams] = useSearchParams()
  const [t] = useViewParam<'all' | 'news' | 'cal'>('t', 'all', ['all', 'news', 'cal'])
  const [a] = useViewParam<Asset>('a', 'kr', ASSETS)
  // v · m 은 옛 본문(FxRates · Domestic …)이 허용 목록과 함께 읽는다 — 여기선 값만 본다(주소 게이트 test_v2_urls 가 자산군별 허용 값을 그 본문에서 읽게)
  const v = params.get('v') ?? ''
  const [s, setS] = useViewParam<string>('s', '')
  const m = params.get('m') ?? ''
  const rev = useBundleRev()
  const [got, setGot] = useState<Partial<Record<Asset, MarketBundle | 'err'>>>({})
  useEffect(() => {
    loadBundle<MarketBundle>(BUNDLE[a]).then(b => setGot(g => ({ ...g, [a]: b })), () => setGot(g => ({ ...g, [a]: g[a] && g[a] !== 'err' ? g[a] : 'err' })))
  }, [a, rev])
  // 지표 「주요」 6칸에 쓰는 환율 묶음(지표 어느 탭에서든 쓴다 — 이미 받는 묶음)
  const [fx, setFx] = useState<FxRatesBundle | null>(null)
  const needFx = a === 'fxrate'
  useEffect(() => { if (needFx) loadBundle<FxRatesBundle>('market-fxrates').then(setFx, () => {}) }, [needFx, rev])
  const [home, setHome] = useState<HomeBundle | null>(null)
  useEffect(() => { loadHome(false).then(setHome, () => {}) }, [rev])

  // 하위 탭 계산
  const group: 'kr' | 'global' | 'ind' = a === 'kr' || a === 'flow' ? 'kr' : a === 'global' ? 'global' : 'ind'
  const krTab: KrTab = a === 'flow' ? 'flow' : 'quote'
  const indTab: IndTab = a === 'fxrate' ? (v === 'fx' ? 'fx' : v === 'rates' || v === 'curves' || v === 'banks' ? 'rates' : 'main') : (a as IndTab)
  const go = (set: (p: URLSearchParams) => void) => setParams(prev => {
    const p = new URLSearchParams(prev)
    for (const x of ['v', 's', 'm', 'n', 't']) p.delete(x)
    set(p)
    return p
  }, { replace: true })
  const pickKr = (k: KrTab) => go(p => { if (k === 'flow') p.set('a', 'flow'); else p.delete('a') })
  const pickInd = (k: IndTab) => go(p => {
    if (k === 'main' || k === 'fx' || k === 'rates') { p.set('a', 'fxrate'); p.set('v', k) } else p.set('a', k)
  })

  const b = got[a]
  const ok = b && b !== 'err' && Array.isArray(b.strip) ? b : null
  const selId = s || ok?.strip[0]?.id || ''
  const line = (ok as (MarketBundle & { line?: { pc?: string; mobile?: string } }) | null)?.line
  const lineText = line?.mobile || line?.pc
  const Body = BODY[a]
  const body = ok ? <Body key={a} b={ok as never} selId={selId} setS={setS} /> : null
  const [openToday, setOpenToday] = useState(false)

  const wait = b === 'err' ? <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p> : !ok ? <p className="m-0 text-15 text-ink-3">불러오는 중</p> : null
  const lineBox = lineText ? <AiBox label="오늘 한 줄">{lineText}</AiBox> : null
  // 옛 딥링크(보기 v · 범위 m · 고른 지표 s 가 붙은 주소)는 옛 본문을 처음부터 펼쳐 그 칸으로 간다
  const deep = !!(m || s || (v && !['main', 'fx', 'rates', 'quote', 'flow'].includes(v)) || (a === 'fxrate' && (v === 'curves' || v === 'banks')))

  if (t === 'news') return <NewsTab />
  if (t === 'cal') return <SchedTab home={home} />

  // 국내 시세 — 3열 그리드 6칸 + 「오늘 시황 한 장」 AI 상자 + 투자자 동향 + 순위(칩) + 더 보기(옛 본문)
  if (a === 'kr') {
    const dom = ok as unknown as DomesticBundle | null
    const inv = dom?.views?.flows
    const facts = home ? briefFacts(home.investors?.today, home.topAmount?.items?.[0], home.mood?.find(x => x.id === 'fear_greed')) : []
    return (
      <>
        <SubTabs label="국내 보기" options={KR_TABS} value={krTab} onChange={pickKr} />
        {wait ?? (
          <>
            <Card top>
              <div className="flex flex-col gap-4">
                <Cells label="국내 시세" items={ok!.strip} />
                {home && facts.length > 0 && <AiBox label="오늘 시황 한 장" onClick={() => setOpenToday(o => !o)}>{facts.slice(0, 2).join(', ')}</AiBox>}
              </div>
              {home && openToday && <div className="mt-3 -mx-5"><TodayCard home={home} /></div>}
            </Card>
            {inv?.today && (
              <Card title="투자자 동향" more={{ to: '/market?a=flow', label: inv.asOf ? `${inv.market === 'KOSPI' ? '코스피' : inv.market ?? ''} ${inv.asOf.slice(5).replace('-', '. ')} 기준` : '수급' }}>
                <InvestorBars today={inv.today} unit={inv.unit ?? '억원'} />
              </Card>
            )}
            <Card title="순위"><RankList amount={home?.topAmount?.items} domestic={dom} /></Card>
            <OldBody title="업종, 시장 폭, 매매중단, 배당과 실적" hint="더 보기" open={deep}>{body}</OldBody>
          </>
        )}
      </>
    )
  }

  // 국내 수급 — 하위 탭 + 띠(고르기) + 한 줄 + 옛 수급 본문
  if (a === 'flow') {
    return (
      <>
        <SubTabs label="국내 보기" options={KR_TABS} value={krTab} onChange={pickKr} />
        {wait ?? (
          <Card top>
            <div className="flex flex-col gap-4">
              <Cells label="수급" items={ok!.strip} selected={selId} onSelect={setS} />
              {lineBox}
              {body}
            </div>
          </Card>
        )}
      </>
    )
  }

  // 해외 — m03 과 같은 원칙(그리드 · AI 상자 · 본문)
  if (group === 'global') {
    return wait ?? (
      <Card top>
        <div className="flex flex-col gap-4">
          <Cells label="해외 지수" items={ok!.strip} selected={selId} onSelect={setS} />
          {lineBox}
          {body}
        </div>
      </Card>
    )
  }

  // 지표 — 밑줄 하위 탭 6
  const fxb = fx ?? (a === 'fxrate' ? (ok as unknown as FxRatesBundle | null) : null)
  const pool = new Map<string, StripItem>()
  for (const it of [...(home?.strip ?? []), ...(fxb?.strip ?? [])]) pool.set(it.id, it)
  const main = MAIN_IDS.map(id => pool.get(id)).filter((x): x is StripItem => !!x)
  const fxRows = fxb?.views?.fx?.length ? fxb.views.fx : fxb?.strip.filter(x => ['usdkrw', 'usdjpy', 'jpykrw', 'eurkrw'].includes(x.id)) ?? []
  const rateRows = fxb?.views?.rates?.length ? fxb.views.rates : fxb?.strip.filter(x => ['us10y', 'kr10y'].includes(x.id)) ?? []
  const fxLine = (fxb as unknown as { line?: { pc?: string; mobile?: string } } | null)?.line
  return (
    <>
      <SubTabs label="지표 보기" options={IND_TABS} value={indTab} onChange={pickInd} />
      {indTab === 'main' && (
        !main.length && !fxb ? <p className="m-0 text-15 text-ink-3">불러오는 중</p> : (
          <>
            <Card top>
              <div className="flex flex-col gap-4">
                <Cells label="주요 지표" items={main} />
                {(fxLine?.mobile || fxLine?.pc) && <AiBox label="오늘 한 줄">{fxLine?.mobile || fxLine?.pc}</AiBox>}
              </div>
            </Card>
            <Card title="환율" more={{ to: '/market?a=fxrate&v=fx' }}><IndicatorList rows={fxRows.slice(0, 4)} name="주요 환율" /></Card>
            <Card title="금리" more={{ to: '/market?a=fxrate&v=rates' }}><IndicatorList rows={rateRows.slice(0, 4)} name="주요 금리" /></Card>
          </>
        )
      )}
      {indTab === 'fx' && (a !== 'fxrate' || !ok ? wait : (
        <>
          <Card top title="환율"><IndicatorList rows={fxRows} name="환율" /></Card>
          <OldBody title="큰 차트와 52주 범위" hint="더 보기" open={deep}>{body}</OldBody>
        </>
      ))}
      {indTab === 'rates' && (a !== 'fxrate' || !ok ? wait : (
        <>
          <Card top title="금리"><IndicatorList rows={rateRows} name="금리" /></Card>
          <OldBody title="수익률 곡선, 중앙은행" hint="더 보기" open={deep}>{body}</OldBody>
        </>
      ))}
      {indTab === 'commod' && (wait ?? (
        <>
          <Card top title="원자재">
            <IndicatorList rows={(ok as unknown as CommoditiesBundle).views?.items?.length ? (ok as unknown as CommoditiesBundle).views!.items! : ok!.strip} name="원자재" />
          </Card>
          <OldBody title="등락 한눈에, 운임, 재고" hint="더 보기" open={deep}>{body}</OldBody>
        </>
      ))}
      {(indTab === 'macro' || indTab === 'realestate') && (wait ?? (
        <Card top>
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-2">
              {ok!.strip.map(it => <StripCard key={it.id} item={it} selected={it.id === selId} onSelect={() => setS(it.id)} />)}
            </div>
            {lineBox}
            {body}
          </div>
        </Card>
      ))}
    </>
  )
}

/** 밑줄 하위 탭 줄 — 구역 위 흰 바탕(좌우 여백 20 = main 이 주는 것). 첫 구역과 한 덩이처럼 보이게 아래 여백을 줄인다. */
function SubTabs<K extends string>({ options, value, onChange, label }: { options: readonly { key: K; label: string }[]; value: K; onChange: (k: K) => void; label: string }) {
  return <div className="-mt-4 mb-4 bg-bg"><TopTabs label={label} options={options} value={value} onChange={onChange} /></div>
}

