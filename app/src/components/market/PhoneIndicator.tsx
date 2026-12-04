// 지표 상세 폰 화면(네이버 판 m11). 머리 = 분류 12 · 이름 22/700 · 값 38/700 + 단위 · 차이 14 · 시각과 지연, 오른쪽 위에 종+ 와 별.
// 선 차트는 머리 바로 아래(기간 알약 + 52주 막대), 그 아래 하위 탭 「종합, 뉴스, 렌즈, 함께 볼 지표」(주소 v). 알림 조건 추가는 머리의 종+ 가 BellSheet 를 연다(주소 bell=1 도 그대로).
// 「흐름」 구역 제목 카드는 없다. PC · 읽는 값(거시) · 수급 상세는 screens/Detail.tsx 의 옛 짜임 그대로.
import { useState, type ReactNode } from 'react'
import { BellPlus } from 'lucide-react'
import type { RegRow, StripItem } from '../../lib/bundle'
import { overlay } from '../../lib/detail'
import { changeDir, fmtChange, fmtNumber, PERIODS, range52, slicePeriods, type PeriodKey, type Pt } from '../../lib/format'
import { useViewParam } from '../../lib/useViewParam'
import { AsOfBadge, Card, TopTabs } from '../ui'
import { LineChart, Range52 } from '../charts'
import { WatchStar } from '../panels'
import { BellSheet } from '../personal/BellSheet'
import type { Cmp } from '../detail/parts'

const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const
const ASSET_KO: Record<string, string> = { index: '지수', sentiment: '심리', fx: '환율', rate: '금리', commodity: '원자재', macro: '거시', realestate: '부동산' }
const TABS = [{ key: 'all', label: '종합' }, { key: 'news', label: '뉴스' }, { key: 'lens', label: '렌즈' }, { key: 'rel', label: '함께 볼 지표' }] as const
export type DetailTab = typeof TABS[number]['key']

type Ref = { value: number; label: string } | null

export default function PhoneIndicator({ id, name, reg, item, v, c, decimals, unit, bellUnit, pts, base, limit, cmp, onCmpOff, watched, onWatch, tags, tabs, panels }: {
  id: string; name: string; reg?: RegRow; item?: StripItem; v: number | null; c: number | null; decimals: number; unit?: string; bellUnit?: string
  pts?: Pt[]; base?: Ref; limit?: Ref; cmp: Cmp | null; onCmpOff: () => void
  watched: boolean; onWatch: () => void; tags: ReactNode
  /** 있는 하위 탭(없는 것은 숨긴다) */
  tabs: Record<DetailTab, boolean>
  /** 탭마다 그릴 내용 */
  panels: Record<DetailTab, ReactNode>
}) {
  const [p, setP] = useViewParam<PeriodKey>('p', '3m', PERIODS.map(o => o.key))
  const [bell] = useViewParam<string>('bell', '')
  const [bellOpen, setBellOpen] = useState(bell === '1')
  const options = TABS.filter(o => tabs[o.key])
  const [tab, setTab] = useViewParam<DetailTab>('v', 'all', TABS.map(o => o.key))
  const cur: DetailTab = tabs[tab] ? tab : 'all'
  const periods = slicePeriods(pts)
  const ov = cmp?.pts?.length ? overlay(periods, cmp.pts) : null
  const r52 = range52(pts)
  const dir = changeDir(c, decimals)
  return (
    <>
      <Card top>
        <div className="flex items-start gap-1">
          <div className="min-w-0 flex-1">
            {reg && <p className="m-0 text-12 leading-[18px] text-ink-2">{ASSET_KO[reg.asset] ?? ''}</p>}
            <h1 className="m-0 text-22 font-bold leading-7 text-ink-1">{name}</h1>
          </div>
          <button type="button" onClick={() => setBellOpen(true)} aria-label={`${name} 알림 조건 추가`}
            className="size-10 shrink-0 inline-flex items-center justify-center rounded-full border-0 bg-transparent text-ink-1 cursor-pointer"><BellPlus size={24} aria-hidden /></button>
          <WatchStar on={watched} onToggle={onWatch} label={name} size={24} />
        </div>
        <div className="num mt-1 text-38 font-bold leading-10 text-ink-1">{fmtNumber(v, decimals)}{unit && <span className="ml-1 text-20 font-normal">{unit}</span>}</div>
        {item?.change !== undefined && <div className={`num mt-1 text-14 font-medium ${DIR_TEXT[dir]}`}>{fmtChange(c, item?.changePct, decimals)}</div>}
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-12 text-ink-3">
          <AsOfBadge asOf={item?.asOf} state={item?.state} liveUntil={item?.liveUntil} srcAt={item?.srcAt} live={item?.liveBadge} />
          {tags}
        </div>

        <div className="mt-4">
          {ov ? (
            <>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mb-2 text-13">
                <span className="inline-flex items-center gap-1.5 text-ink-1"><span aria-hidden className="w-4 h-0.5 bg-ink-1" />{name}</span>
                <span className="inline-flex items-center gap-1.5 text-ink-2"><span aria-hidden className="w-4 h-0.5 bg-ink-3" />{cmp!.name}</span>
                <span className="text-12 text-ink-3">첫 날 = 100</span>
                <button type="button" onClick={onCmpOff} className="ml-auto h-8 px-2 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer whitespace-nowrap">겹침 끄기</button>
              </div>
              <LineChart label={`${name} · ${cmp!.name} 겹침`} name={reg?.short ?? name} periods={ov.main} compare={[{ name: cmp!.short ?? cmp!.name, periods: ov.other }]} period={p} onPeriod={setP} decimals={1} />
            </>
          ) : (
            <LineChart label={name} periods={periods} period={p} onPeriod={setP} decimals={decimals} base={base} limit={limit} empty={pts ? undefined : '불러오는 중'} />
          )}
          {r52 && <div className="mt-4"><Range52 low={r52.low} high={r52.high} value={v} decimals={decimals} unit={unit} stack /></div>}
        </div>
      </Card>

      {options.length > 1 && <div className="-mx-5 px-5 bg-card border-t-8 border-band"><TopTabs label="지표 보기" options={options} value={cur} onChange={setTab} /></div>}
      {panels[cur]}
      <BellSheet open={bellOpen} onClose={() => setBellOpen(false)} id={id} label={name} cur={v} unit={bellUnit} />
    </>
  )
}
