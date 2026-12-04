// 지표 상세 /i/:id — 지표 사전(registry)으로 이름·단위·자릿수, 홈·시장 묶음에서 값·시계열을 찾는다.
// 사전에 없는 낱말(검색창에서 온 것)이면 이름이 비슷한 지표를 늘어놓는다. 렌즈 지표 48개(렌즈 묶음 triggers)에 들면 「렌즈」 패널을 붙인다.
// 사전 행에 뉴스 주제(news)가 있으면 「관련 뉴스」 3줄(없으면 패널 없음).
// id 가 종목(국내 6자리 코드 · 미국 티커, lib/detail.ts isStockId)이면 종목 상세(components/detail/Stock.tsx)를 그린다.
// 「함께 볼 지표」 카드의 「겹쳐 보기」는 흐름 차트에 그 선을 첫 날 = 100 으로 겹친다(주소 cmp).
// 지표 상세는 묶음 다시 읽기(lib/bundle.ts rev) 뒤 그 자리에서 값만 바꿔 낀다 — 알림 시트 · 겹쳐 보기가 남는다.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { loadBundle, loadIndicator, loadRegistry, shownUnit, unitWord, useBundleRev, type RegRow, type StripItem, type Trigger } from '../lib/bundle'
import { isStockId } from '../lib/detail'
import { scaled, scaledPts, staleHours, type Pt } from '../lib/format'
import { useWatch } from '../lib/watch'
import { AsOfBadge, Card, NumBlock } from '../components/ui'
import { useIsPc } from '../lib/useIsPc'
import PhoneIndicator, { type DetailTab } from '../components/market/PhoneIndicator'
import PcSplit from '../components/shell/PcSplit'
import { useViewParam } from '../lib/useViewParam'
import { Panel, WatchStar } from '../components/panels'
import { TrigPill, asOfText, btn, trigValue } from '../components/lens/parts'
import type { LensBundle, LensChain } from '../components/lens/model'
import { NewsPanel } from '../components/market/parts'
import { itemTags, monthAvgRef } from '../lib/tags'
import { BellPanel, FlowPanel, Related, useCmp } from '../components/detail/parts'
import { FlowsHeader, FlowsPanels, useFlowsView } from '../components/detail/InvestorFlows'
import StockDetail from '../components/detail/Stock'
import { ReadBig, ReadLines, ReleasesChart } from '../components/market/read'
import { readName, readPts, kindTag, refLabel, releasedLabel } from '../lib/read'
import { noteRecent } from '../lib/personal/store'
import { glossOf, INDEX_GUIDE } from '../lib/glossary'
import { isLiveKey, overlayItem } from '../lib/live'
import { useLive } from '../lib/liveStore'

// 사전 자산군 → 시장 화면 자산군 탭(Market.tsx ASSETS 키)
const MARKET_TAB: Record<string, string> = { index: 'global', sentiment: 'global', fx: 'fxrate', rate: 'fxrate', commodity: 'commod', macro: 'macro', realestate: 'realestate' }

/** 렌즈 한 줄: 트리거 + 이 지표가 단계로 든 사슬 + 이 지표를 다룬 글 수(사슬 · 관계 글의 원문 번호를 겹치지 않게 센다). */
type LensFact = { t: Trigger; chains: LensChain[]; posts: number }
type Got = { reg?: RegRow; item?: StripItem; series?: Pt[]; related: { reg: RegRow; item?: StripItem }[]; matches: RegRow[]; lens?: LensFact }

function lensFact(b: LensBundle | null, id: string): LensFact | undefined {
  // 묶음 모양이 어긋나도(칸이 빠짐) 렌즈 패널만 빠지게 — 여기서 던지면 상세 전체가 「못 찾음」이 된다
  const t = b?.triggers?.find(x => x.id === id)
  if (!b || !t) return undefined
  const chains = (b.chains ?? []).filter(c => c.steps?.some(st => st.id === id))
  const nos = new Set([...chains.flatMap(c => c.logNos ?? []), ...(b.edges ?? []).flatMap(e => (e.from === id || e.to === id ? e.logNos ?? [] : []))])
  return { t, chains, posts: nos.size }
}

export default function Detail() {
  const { id = '' } = useParams()
  useEffect(() => noteRecent(id), [id])   // 최근 본 것(검색 · 오른쪽 패널) — 지표 · 종목 모두
  return isStockId(id) ? <StockDetail key={id} id={id} /> : <IndicatorDetail key={id} id={id} />
}

function IndicatorDetail({ id }: { id: string }) {
  const watch = useWatch()
  const pc = useIsPc()
  const [got, setGot] = useState<Got | null>(null)
  const [cmp, setCmp, cmpGot] = useCmp(id)
  const rev = useBundleRev()
  const fv = useFlowsView(id)   // 투자자별 순매수(flow_*)만 값 — 전용 머리 · 막대 차트 · 날짜별 표
  const [pcTab, setPcTab] = useViewParam<DetailTab>('v', 'all', PC_TABS.map(o => o.key))   // PC 오른쪽 탭(폰 하위 탭과 같은 주소 v)
  useEffect(() => setGot(null), [id])   // 다른 지표로 가면 「불러오는 중」부터, 다시 읽기(rev)는 보던 화면 위에 바꿔 낀다
  useEffect(() => {
    let live = true
    ;(async () => {
      const [one, rows, lb] = await Promise.all([loadIndicator(id), loadRegistry().catch(() => [] as RegRow[]), loadBundle<LensBundle>('lens').catch(() => null)])
      const reg = one.reg
      // 함께 볼 지표: 같은 자산군에서 4개(사전 순서 = tier 순)
      const peers = reg ? rows.filter(r => r.asset === reg.asset && r.id !== reg.id).sort((a, b) => (a.tier ?? 9) - (b.tier ?? 9)).slice(0, 4) : []
      const related = await Promise.all(peers.map(r => loadIndicator(r.id).then(x => ({ reg: r, item: x.item }), () => ({ reg: r }))))
      const q = id.toLowerCase()
      const matches = reg || one.item ? [] : rows.filter(r => [r.id, r.label, r.short].some(t => t?.toLowerCase().includes(q))).slice(0, 12)
      if (live) setGot({ ...one, related, matches, lens: lensFact(lb, id) })
    })().catch(() => { if (live) setGot(g => g ?? { related: [], matches: [] }) })   // 다시 읽기에서 못 받으면 보던 값을 둔다
    return () => { live = false }
  }, [id, rev])
  const lv = useLive([], isLiveKey(id))   // 지수 · 환율 · 원자재 · 비트코인 머리 값에 근실시간 값(lib/live.ts)

  if (!got) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  const { reg, series } = got
  const item = got.item && overlayItem(got.item, lv.items.get(id), lv.at)
  if (!reg && !item) {
    return (
      <div className="flex flex-col gap-3">
        <h1 className="m-0 text-17 font-bold text-ink-1">「{id}」 지표를 찾지 못했습니다</h1>
        {got.matches.length ? (
          <ul className="m-0 p-0 list-none flex flex-col gap-1">
            {got.matches.map(r => <li key={r.id}><Link to={`/i/${r.id}`} className="text-15">{r.label}</Link></li>)}
          </ul>
        ) : <p className="m-0 text-15 text-ink-2">비슷한 이름도 없습니다. <Link to="/">홈으로</Link></p>}
      </div>
    )
  }

  // 읽는 값(lib/read.ts) — 지수 대신 전년비 · 전월비 · 증감이 머리 · 흐름의 주인공, 지수는 아래 「원자료」
  const rd = item?.read && item.read.main.value != null ? item.read : undefined
  const name = rd ? readName({ label: reg?.label ?? item!.label, short: reg?.short, country: item?.country, read: rd }) : reg?.short || reg?.label || item!.label
  const decimals = reg?.decimals ?? item?.decimals ?? 2
  const scale = item?.scale ?? reg?.scale
  const unitRaw = item?.unit ?? reg?.unit
  // 값 옆 단위: scale · % 지표는 종전대로(shownUnit), 나머지는 묶음 · 사전 단위를 붙인다. $ · 원 · 엔 같은 통화 기호와 긴 설명(「지수 (2020=100)」)은 이름 · 아래 「단위」 줄이 말한다.
  const unitShown = shownUnit({ id, scale, unit: unitRaw }) ?? (unitRaw && unitRaw.length <= 4 && !['$', '원', '엔', '€', '위안'].includes(unitRaw) ? unitRaw : undefined)
  const v = scaled(item?.value, scale), c = scaled(item?.change, scale)
  const pts = series ? scaledPts(series, scale) : undefined
  const lens = got.lens, t = lens?.t
  // 흐름 차트 기준선: 트리거 값이 화면 값과 같은 잣대일 때만(물가는 트리거 = 전년비 %, 화면 = 지수라 그리지 않는다)
  // ponytail: 5% 근접으로 잣대를 가늠한다 — 트리거에 화면 단위가 실리면 그것으로 바꾼다
  const cmpV = rd ? rd.main.value : v      // 렌즈 트리거(물가 = 전년비 %)와 견줄 화면 값
  const known = t?.value != null && cmpV != null, same = known && Math.abs(t!.value! - cmpV!) <= Math.abs(cmpV!) * 0.05
  const limit = t?.level != null && same ? { value: t.level, label: '기준' } : null
  // 잣대가 다르면(기준선을 안 그리는 같은 판정) 렌즈 줄 앞에 잣대 이름 — 트리거 이름 괄호(「한국 CPI(전년비)」 → 전년비), 없으면 트리거 이름.
  // 묶음 트리거엔 변환 칸이 없고 단위는 '%' 뿐이라 이름이 유일한 원천이다(2026-10-09 실측: 잣대가 다른 것 = cpi_kr · pce_us, 둘 다 괄호 있음).
  const scaleName = t && known && !same ? /\(([^)]+)\)\s*$/.exec(t.label)?.[1] ?? t.label : null

  const lensPanel = lens && t ? (
          <Panel title="렌즈" source="메르 글 기준">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-13">
              <TrigPill t={t} />
              {scaleName && <span className="text-ink-2">{scaleName}</span>}
              <span className="text-ink-3">기준 <span className="num text-ink-1">{trigValue({ ...t, value: t.level }) ?? '—'}</span></span>
              <span className="text-ink-3">지금 <span className="num text-ink-1">{trigValue(t) ?? '—'}</span></span>
              {t.asOf && <span className="num text-12 text-ink-3">{asOfText(t.asOf)}</span>}
            </div>
            <p className="m-0 mt-2 text-13 text-ink-2">
              {lens.chains.length ? <>사슬 {lens.chains.map(c => c.label).join(' · ')}</> : '걸린 사슬 없음'}
              {lens.posts > 0 && <> · 글 <span className="num">{lens.posts}</span>편</>}
            </p>
            <Link to={lens.chains.length ? `/lens?m=chain&s=${lens.chains[0].id}` : '/lens'} className={`${btn()} mt-3`}>
              렌즈에서 보기<ChevronRight size={14} aria-hidden />
            </Link>
          </Panel>
  ) : null
  // 판 2 과제 9 — 지수는 「코스피는 언제 보나요?」 한 단락, 사전에 있는 지표(분위기 지표)는 뜻 · 읽는 법
  const glossPanel = INDEX_GUIDE[id] ? (
    <Panel title={INDEX_GUIDE[id].q}><p className="m-0 text-15 text-ink-2">{INDEX_GUIDE[id].body}</p></Panel>
  ) : glossOf(id) ? (
    <Panel title={`${glossOf(id)!.name}란?`}>
      <p className="m-0 text-15 font-bold text-ink-1">{glossOf(id)!.short}</p>
      <p className="m-0 mt-1 text-15 text-ink-2">{glossOf(id)!.easy}</p>
      <p className="m-0 mt-2 text-13 text-ink-3">{glossOf(id)!.read}</p>
    </Panel>
  ) : null

  // 폰: 네이버 판 m11 짜임(머리 + 차트 + 하위 탭). 읽는 값(거시) · 수급 상세는 아래 옛 짜임 그대로
  if (!pc && !fv && !rd) {
    const base = v != null && c != null ? { value: v - c, label: '전일' } : null
    const more = reg && MARKET_TAB[reg.asset] ? <Link to={`/market?a=${MARKET_TAB[reg.asset]}`} className="inline-flex items-center text-13 text-ink-2 no-underline hover:text-ink-1">시장 화면에서 보기<ChevronRight size={14} aria-hidden /></Link> : null
    const unitBig = unitShown ?? (unitRaw && unitRaw.length <= 4 ? unitRaw : undefined)
    return (
      <div className="flex flex-col">
        <PhoneIndicator id={id} name={name} reg={reg} item={item} v={v} c={c} decimals={decimals} unit={unitBig} bellUnit={unitWord(id, item?.unit ?? reg?.unit)}
          pts={pts} base={base} limit={monthAvgRef(item) ?? limit} cmp={cmpGot} onCmpOff={() => setCmp('')}
          watched={watch.has(id)} onWatch={() => watch.toggle(id)}
          tags={itemTags(item).map(tg => <span key={tg.text} className={`inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12 ${tg.warn ? 'text-warn' : 'text-ink-2'}`}>{tg.text}</span>)}
          tabs={{ all: true, news: !!reg?.news, lens: !!lensPanel, rel: got.related.length > 0 }}
          panels={{
            all: <>{lensPanel}{glossPanel}{more && <Card>{more}</Card>}</>,
            news: <NewsPanel topic={reg?.news} n={5} more title="관련 뉴스" />,
            lens: <>{lensPanel}</>,
            rel: <Card><Related items={got.related} cmp={cmp} onCmp={setCmp} canOverlay={!!pts?.length && pts.every(q => q[1] > 0)} /></Card>,
          }} />
      </div>
    )
  }

  // PC(목업 p02 짜임, 종목 상세와 같은 PcSplit): 왼쪽 340 = 이름 · 별 / 머리 값 / 알림, 오른쪽 폴더 탭(종합 · 뉴스 · 렌즈 · 함께 볼 지표 = 주소 v) + 흰 카드.
  //   종합 = 큰 흐름 차트(거시 = 읽는 값 흐름 · 발표값 · 원자료, 수급 = 막대 · 표) + 렌즈 + 뜻 + 시장 화면 링크. 자료 없는 탭은 감춘다(폰과 같음).
  if (pc) {
    const on: Record<DetailTab, boolean> = { all: true, news: !!reg?.news, lens: !!lensPanel, rel: got.related.length > 0 }
    const cur: DetailTab = on[pcTab] ? pcTab : 'all'
    const chip = (t: { text: string; warn?: boolean }) => <span key={t.text} className={`ml-1.5 inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12 ${t.warn ? 'text-warn' : 'text-ink-2'}`}>{t.text}</span>
    const left = (
      <>
        <header>
          <div className="flex items-start gap-2">
            <h1 className="m-0 min-w-0 flex-1 text-20 leading-[26px] tracking-[-0.5px] font-bold text-ink-1 [overflow-wrap:anywhere]">{name}</h1>
            <WatchStar on={watch.has(id)} onToggle={() => watch.toggle(id)} label={name} size={24} className="-mt-0.5 -mr-1.5" />
          </div>
          <div className="mt-1.5">
            {fv ? <FlowsHeader fv={fv} /> : rd ? (
              <div className="flex flex-col gap-1">
                <span className="text-13 text-ink-2"><b className="num text-ink-1">{refLabel(rd.ref)}</b>{kindTag(rd.kind) && chip({ text: kindTag(rd.kind)! })}{rd.released && <span className="ml-2 num text-ink-3">{releasedLabel(rd.released)}</span>}{itemTags({ ...item, kind: null, revisedFrom: null }).map(chip)}</span>
                <ReadBig r={rd} size="L" />
                <ReadLines r={rd} />
              </div>
            ) : (
              <>
                <NumBlock value={v} decimals={decimals} chg={item?.change !== undefined ? c : undefined} pct={item?.changePct} size="L" unit={unitShown} muted={staleHours(item) != null}
                  time={<><AsOfBadge asOf={item?.asOf} state={item?.state} liveUntil={item?.liveUntil} srcAt={item?.srcAt} live={item?.liveBadge} />{itemTags(item).map(chip)}</>} />
                {reg?.unit && !unitShown && <p className="m-0 mt-1 text-13 text-ink-3">단위 {reg.unit}</p>}
              </>
            )}
          </div>
        </header>
        {/* 알림 구역 — 주소 bell=1 로 오면 시트를 연다(BellPanel). 카드 안 여백을 왼쪽 칸 여백에 맞춘다 */}
        <div className="mt-2 -mx-5">
          {rd ? <BellPanel id={id} name={name} what={rd.main.short ? `이 지표(${rd.main.short})가` : '이 지표가'} cur={rd.main.value} unit={`${rd.main.unit}${rd.main.short ? ` (${rd.main.short})` : ''}`} basis="read" />
            : <BellPanel id={id} name={name} what="이 지표가" cur={v} unit={unitWord(id, item?.unit ?? reg?.unit)} />}
        </div>
      </>
    )
    const canOverlay = !!pts?.length && pts.every(q => q[1] > 0)
    const body = cur === 'news' ? <NewsPanel topic={reg?.news} n={5} more title="관련 뉴스" />
      : cur === 'lens' ? lensPanel
        : cur === 'rel' ? <div className="px-[18px] py-3.5"><Related items={got.related} cmp={cmp} onCmp={setCmp} canOverlay={canOverlay} /></div>
          : (
            <>
              {fv ? <FlowsPanels fv={fv} /> : rd ? (
                <>
                  <FlowPanel tall name={name} short={name} pts={readPts(rd)} tailDash={!!rd.series?.length && rd.series[rd.series.length - 1][0] !== rd.ref} decimals={rd.main.dec} value={rd.main.value}
                    title={`흐름 · ${rd.main.short || name}`} noRange limit={limit} cmp={null} onCmpOff={() => setCmp('')} />
                  {(rd.rel ?? []).some(x => x[2] != null) && <Panel title="발표값과 컨센서스"><ReleasesChart r={rd} /></Panel>}
                  <FlowPanel name={`${name} 원자료`} short={reg?.short} pts={pts ?? []} decimals={decimals} value={v} noRange
                    title={`원자료${reg?.unit ? ` · ${reg.unit}` : ''}`} cmp={cmpGot} onCmpOff={() => setCmp('')} />
                </>
              ) : (
                <FlowPanel tall name={name} short={reg?.short} pts={pts ?? []} decimals={decimals} value={v} unit={unitShown}
                  base={v != null && c != null ? { value: v - c, label: '전일' } : null} limit={monthAvgRef(item) ?? limit} cmp={cmpGot} onCmpOff={() => setCmp('')} />
              )}
              {lensPanel}
              {glossPanel}
              {reg && MARKET_TAB[reg.asset] && (
                <Link to={`/market?a=${MARKET_TAB[reg.asset]}`} className="mx-5 mb-5 inline-flex items-center self-start text-13 text-ink-2 no-underline hover:text-ink-1">시장 화면에서 보기<ChevronRight size={14} aria-hidden /></Link>
              )}
            </>
          )
    return (
      <PcSplit left={left} flush tabs={{ label: '지표 화면', options: PC_TABS.filter(o => on[o.key]), value: cur, onChange: setPcTab }}>
        {body}
      </PcSplit>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <h1 className="m-0 text-22 font-bold text-ink-1">{name}</h1>
          <WatchStar on={watch.has(id)} onToggle={() => watch.toggle(id)} label={name} />
        </div>
        {fv ? <FlowsHeader fv={fv} /> : rd ? (
          <div className="flex flex-col gap-1">
            <span className="text-13 text-ink-2"><b className="num text-ink-1">{refLabel(rd.ref)}</b>{kindTag(rd.kind) && <span className="ml-1.5 inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12 text-ink-2">{kindTag(rd.kind)}</span>}{rd.released && <span className="ml-2 num text-ink-3">{releasedLabel(rd.released)}</span>}{itemTags({ ...item, kind: null, revisedFrom: null }).map(t => <span key={t.text} className={`ml-1.5 inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12 ${t.warn ? 'text-warn' : 'text-ink-2'}`}>{t.text}</span>)}</span>
            <ReadBig r={rd} size="L" />
            <ReadLines r={rd} />
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-x-3 gap-y-1">
              <NumBlock value={v} decimals={decimals} chg={item?.change !== undefined ? c : undefined} pct={item?.changePct} size="L" unit={unitShown} muted={staleHours(item) != null} />
              <AsOfBadge asOf={item?.asOf} state={item?.state} liveUntil={item?.liveUntil} srcAt={item?.srcAt} live={item?.liveBadge} />
              {itemTags(item).map(t => <span key={t.text} className={`inline-flex items-center h-5 px-1.5 rounded-chip bg-ink-1/6 text-12 ${t.warn ? 'text-warn' : 'text-ink-2'}`}>{t.text}</span>)}
            </div>
            {reg?.unit && !unitShown && <p className="m-0 text-13 text-ink-3">단위 {reg.unit}</p>}
          </>
        )}
      </header>

      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-start">
        {fv ? <FlowsPanels fv={fv} className="pc:col-span-8" /> : rd ? (
          <div className="pc:col-span-8 flex flex-col gap-4">
            <FlowPanel name={name} short={name} pts={readPts(rd)} tailDash={!!rd.series?.length && rd.series[rd.series.length - 1][0] !== rd.ref} decimals={rd.main.dec} value={rd.main.value}
              title={`흐름 · ${rd.main.short || name}`} noRange limit={limit} cmp={null} onCmpOff={() => setCmp('')} />
            {(rd.rel ?? []).some(x => x[2] != null) && <Panel title="발표값과 컨센서스"><ReleasesChart r={rd} /></Panel>}
            <FlowPanel name={`${name} 원자료`} short={reg?.short} pts={pts ?? []} decimals={decimals} value={v} noRange
              title={`원자료${reg?.unit ? ` · ${reg.unit}` : ''}`} cmp={cmpGot} onCmpOff={() => setCmp('')} />
          </div>
        ) : (
          <FlowPanel className="pc:col-span-8" name={name} short={reg?.short} pts={pts ?? []} decimals={decimals} value={v} unit={unitShown}
            base={v != null && c != null ? { value: v - c, label: '전일' } : null} limit={monthAvgRef(item) ?? limit} cmp={cmpGot} onCmpOff={() => setCmp('')} />
        )}

        <div className="pc:col-span-4 pc:sticky pc:top-[calc(var(--sticky-top)+16px)] pc:max-h-[calc(100dvh-var(--sticky-top)-var(--h-ticker)-2rem)] pc:overflow-y-auto flex flex-col gap-4">
          {rd ? <BellPanel id={id} name={name} what={rd.main.short ? `이 지표(${rd.main.short})가` : '이 지표가'} cur={rd.main.value} unit={`${rd.main.unit}${rd.main.short ? ` (${rd.main.short})` : ''}`} basis="read" />
            : <BellPanel id={id} name={name} what="이 지표가" cur={v} unit={unitWord(id, item?.unit ?? reg?.unit)} />}

          {lensPanel}

          <NewsPanel topic={reg?.news} n={3} title="관련 뉴스" />

          {glossPanel}
        </div>

        <Related items={got.related} cmp={cmp} onCmp={setCmp} canOverlay={!!pts?.length && pts.every(q => q[1] > 0)} />
      </div>

      {reg && MARKET_TAB[reg.asset] && (
        <Link to={`/market?a=${MARKET_TAB[reg.asset]}`} className="inline-flex items-center self-start text-13 text-ink-2 no-underline hover:text-ink-1">시장 화면에서 보기<ChevronRight size={14} aria-hidden /></Link>
      )}
    </div>
  )
}

const PC_TABS: readonly { key: DetailTab; label: string }[] = [{ key: 'all', label: '종합' }, { key: 'news', label: '뉴스' }, { key: 'lens', label: '렌즈' }, { key: 'rel', label: '함께 볼 지표' }]
