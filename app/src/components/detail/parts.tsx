// 상세(/i/:id) 공통 부품 — 지표 상세(screens/Detail.tsx)와 종목 상세(detail/Stock.tsx)가 같이 쓴다.
// 흐름 패널(기간 차트 + 52주 범위 + 겹침) · 알림 패널(벨 시트) · 함께 볼 지표(카드 + 「겹쳐 보기」).
import { useEffect, useState, type ReactNode } from 'react'
import { BellPlus } from 'lucide-react'
import { loadIndicator, type RegRow, type StripItem } from '../../lib/bundle'
import { isKrStock, overlay } from '../../lib/detail'
import { range52, slicePeriods, PERIODS, type PeriodKey, type Pt } from '../../lib/format'
import { useViewParam } from '../../lib/useViewParam'
import { openSearch } from '../../lib/search'
import { useWatch } from '../../lib/watch'
import { BTN2 } from '../personal/bits'
import { LineChart, Range52 } from '../charts'
import { Panel, StripCard } from '../panels'
import { BellSheet } from '../personal/BellSheet'
import { StockAlertSheet } from '../personal/StockAlertSheet'
import { watchKind } from '../../lib/personal/remote'

type Ref = { value: number; label: string } | null
/** 겹칠 선: 이름(범례 · 선 끝) + 시계열(아직 못 받았으면 없음 — 그동안은 겹치지 않은 차트). */
export type Cmp = { name: string; short?: string; pts?: Pt[] }

/** 주소 cmp(겹칠 지표 id — 허용 목록 없이 받는다, 공유 · 새로고침에도 남는다)와 그 시계열. 자기 자신 · 시계열이 없는 id 는 겹치지 않는다. */
export function useCmp(id: string): [string, (next: string) => void, Cmp | null] {
  const [cmp, setCmp] = useViewParam<string>('cmp', '')
  const [got, setGot] = useState<Cmp | null>(null)
  useEffect(() => {
    setGot(null)
    if (!cmp || cmp === id) return
    let live = true
    loadIndicator(cmp).then(x => { if (live && x.series) setGot({ name: x.reg?.label ?? x.item?.label ?? cmp, short: x.reg?.short ?? x.item?.short, pts: x.series }) }, () => {})
    return () => { live = false }
  }, [cmp, id])
  return [cmp, setCmp, got]
}

/**
 * 흐름 패널: 기간 차트(주소 p) + 52주 범위. cmp 가 오면 두 선을 그 기간 첫날 = 100 으로 바꿔 겹치고(전일선 · 기준선은 빼고),
 * 머리에 두 선 이름 범례와 「겹침 끄기」. fail = 시계열을 못 받았을 때 차트 대신 한 줄.
 */
export function FlowPanel({ name, short, pts, decimals, value, base, limit, cmp, onCmpOff, fail, className, title = '흐름', noRange, unit, tailDash, tall }: {
  name: string; short?: string; pts?: Pt[]; decimals: number; value: number | null; base?: Ref; limit?: Ref
  cmp?: Cmp | null; onCmpOff: () => void; fail?: string; className?: string; title?: string; noRange?: boolean; unit?: string; tailDash?: boolean
  /** PC 큰 차트(LineChart tall — 지표 상세 오른쪽 칸) */
  tall?: boolean
}) {
  const [p, setP] = useViewParam<PeriodKey>('p', '3m', PERIODS.map(o => o.key))
  const periods = slicePeriods(pts)
  const ov = cmp?.pts?.length ? overlay(periods, cmp.pts) : null
  const r52 = noRange ? null : range52(pts)
  return (
    <Panel className={className} title={title} unit={unit}>
      {fail ? <p className="m-0 text-13 text-ink-3">{fail}</p> : ov ? (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mb-2 text-13">
            <span className="inline-flex items-center gap-1.5 text-ink-1"><span aria-hidden className="w-4 h-0.5 bg-ink-1" />{name}</span>
            <span className="inline-flex items-center gap-1.5 text-ink-2"><span aria-hidden className="w-4 h-0.5 bg-ink-3" />{cmp!.name}</span>
            <span className="text-12 text-ink-3">첫날 = 100</span>
            <button type="button" onClick={onCmpOff} className="ml-auto h-8 px-2 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer whitespace-nowrap">겹침 끄기</button>
          </div>
          <LineChart tall={tall} label={`${name} · ${cmp!.name} 겹침`} name={short ?? name} periods={ov.main} compare={[{ name: cmp!.short ?? cmp!.name, periods: ov.other }]}
            period={p} onPeriod={setP} decimals={1} />
        </>
      ) : (
        <LineChart tall={tall} label={name} periods={periods} period={p} onPeriod={setP} decimals={decimals} base={base} limit={limit} tailDash={tailDash} empty={pts ? undefined : '불러오는 중'} />
      )}
      {r52 && <div className="mt-4"><Range52 low={r52.low} high={r52.high} value={value} decimals={decimals} unit={unit} /></div>}
    </Panel>
  )
}

/**
 * 알림 패널 + 벨 시트. 주소에 bell=1 이 있으면 시트가 열린 채로 온다(넘침 게이트 · 공유용). what = 문장의 주어(「이 지표가」「이 종목이」).
 * cur = 지금 값(화면 단위 — 조건 값과 같은 잣대, U1 armSide 용). unit = 그 화면 단위 말(값 칸 꼬리).
 * 종목은 먼저 종목 알림 시트(켬 · 끔 · 가격 칩 — 판 2 과제 10)를 열고, 그 안 「직접 입력」이 지금 벨 시트다.
 */
export function BellPanel({ id, name, what, cur, unit, basis }: { id: string; name: string; what: string; cur?: number | null; unit?: string; basis?: 'read' }) {
  const [bell] = useViewParam<string>('bell', '')
  const stock = watchKind(id) === 'stock'
  // 시트를 바꿔 열 때(종목 시트 → 직접 입력) 앞 시트의 close 이벤트가 뒤 시트를 닫지 않게 — 닫기는 제 시트일 때만
  const [open, setOpen] = useState<'' | 'stock' | 'raw'>(bell === '1' ? (stock ? 'stock' : 'raw') : '')
  return (
    <Panel title="알림">
      <p className="m-0 mb-3 text-15 text-ink-2">{stock ? `${what} 크게 움직이거나 공시가 나오면 알려 드립니다.` : `${what} 정한 값을 ${basis === 'read' ? '넘으면' : '넘거나 크게 움직이면'} 알려 드립니다.`}</p>
      <button type="button" onClick={() => setOpen(stock ? 'stock' : 'raw')}
        className="w-full inline-flex items-center justify-center gap-1.5 h-(--h-more) px-4 rounded-btn bg-accent text-on-accent text-16 font-bold border-0 cursor-pointer pc:h-11 pc:text-15">
        <BellPlus size={18} aria-hidden />{stock ? '알림 설정' : '알림 조건 추가'}
      </button>
      {stock && <StockAlertSheet open={open === 'stock'} onClose={() => setOpen(o => (o === 'stock' ? '' : o))} onRaw={() => setOpen('raw')} id={id} name={name} cur={cur} kr={isKrStock(id)} />}
      <BellSheet open={open === 'raw'} onClose={() => setOpen(o => (o === 'raw' ? '' : o))} id={id} label={name} cur={cur} unit={unit} basis={basis} />
    </Panel>
  )
}

/**
 * 함께 볼 지표: 카드(누르면 그 지표 · 종목 상세) + 카드 아래 「겹쳐 보기」(누르면 흐름 차트에 그 선을 겹친다 · 다시 누르면 끈다).
 * 겹칠 수 없는 화면(시계열이 0 이하로 시작 — 지수로 못 바꾼다)이나 시계열이 없는 카드(종목)면 단추를 두지 않는다.
 * title = 칸 이름(종목 상세는 「함께 볼 것」 — 지수 1 + 거래대금 이웃 종목 2).
 */
export function Related({ items, cmp, onCmp, canOverlay, title = '함께 볼 지표' }: {
  items: { reg: RegRow; item?: StripItem }[]; cmp: string; onCmp: (id: string) => void; canOverlay: boolean; title?: string
}) {
  const watch = useWatch()
  if (!items.length) return null
  return (
    <section className="pc:col-span-12 flex flex-col gap-2" aria-label={title}>
      <h2 className="m-0 text-15 font-bold text-ink-1">{title}</h2>
      <div className="grid grid-cols-2 pc:grid-cols-4 gap-2">
        {items.map(({ reg: r, item: it }) => {
          const on = cmp === r.id
          return (
            <div key={r.id} className="flex flex-col gap-1 min-w-0">
              <div className="flex-1">
                <StripCard to={`/i/${r.id}`} watched={watch.has(r.id)} onWatch={() => watch.toggle(r.id)}
                  item={{ ...(it ?? { value: null, change: null, changePct: null, asOf: null }), id: r.id, label: r.label, short: r.short, shortM: r.shortM, decimals: r.decimals, unit: it?.unit ?? r.unit, scale: it?.scale ?? r.scale }} />
              </div>
              {canOverlay && !!it?.series?.length && (
                <button type="button" onClick={() => onCmp(on ? '' : r.id)} aria-pressed={on}
                  className={`h-8 rounded-btn border-0 text-13 cursor-pointer whitespace-nowrap ${on ? 'bg-ink-1 text-card font-bold' : 'bg-ink-1/6 text-ink-2 hover:text-ink-1'}`}>
                  {on ? '겹치는 중' : '겹쳐 보기'}
                </button>
              )}
            </div>
          )
        })}
      </div>
    </section>
  )
}

/** 없는 종목 · 지표 주소: 알리고 검색을 바로 연다(닫아도 단추로 다시 연다). children = 비슷한 이름 목록. */
export function NotFound({ id, what, children }: { id: string; what: '종목' | '지표'; children?: ReactNode }) {
  useEffect(() => { if (!children) openSearch() }, [id])
  return (
    <div className="flex flex-col items-start gap-3">
      <h1 className="m-0 text-17 font-bold text-ink-1">「{id}」 {what}{what === '종목' ? '을' : '를'} 찾지 못했습니다</h1>
      {children ?? <p className="m-0 text-15 text-ink-2">이름이나 코드로 다시 찾아 주세요.</p>}
      <button type="button" onClick={openSearch} className={BTN2}>검색</button>
    </div>
  )
}
