// 시장 › 한눈에 › 국내 「오늘 시황 한 장」(판 2 과제 6 — 카톡 브리핑 아침 · 점심 · 마감을 웹 한 장으로, 카카오페이 시황 요약 차례).
// 요점 세 줄(투자자 매매 · 거래대금 1위 · 공포탐욕, lib/signals briefFacts) → 주목 종목(거래대금 상위 3 + 왜 움직였나 한 줄)
// → RSI 70 이상 · 30 이하(거래대금 상위 10 · 관심 종목, 1년 일봉 RSI 14). 판단하는 말은 쓰지 않는다.
import { useIsPc } from '../../lib/useIsPc'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Info } from 'lucide-react'
import type { HomeBundle, Stock } from '../../lib/bundle'
import { changeDir, fmtNumber, fmtPct } from '../../lib/format'
import { isKrStock, isStockId, reasonOf } from '../../lib/detail'
import { kstDay } from '../../lib/personal/calc'
import { useSeriesMany } from '../../lib/personal/seriesMany'
import { briefFacts, isLevInv, keepRank, rsiLast, rsiSide, RSI_HI, RSI_LO } from '../../lib/signals'
import { useHideLev } from '../../lib/hideLev'
import { useWatch } from '../../lib/watch'
import { Panel } from '../panels'
import { SegBar } from '../ui'
import { movers, type DomesticBundle, type Mover } from './Domestic'
import { GlossSheet } from '../detail/Gloss'
import { DIR_TEXT } from './parts'

const H3 = 'm-0 text-13 font-bold text-ink-2'

export function TodayCard({ home, className = '' }: { home: HomeBundle; className?: string }) {
  const watch = useWatch()
  const [hideLev] = useHideLev()
  const [gloss, setGloss] = useState<string | null>(null)
  const reasons = (home as HomeBundle & { reasons?: unknown }).reasons
  const today = kstDay()
  const all: Stock[] = home.topAmount?.items ?? []
  // 레버리지 · 인버스를 숨겨도 「N위」 · 「거래대금 1위」는 원래 순위(거르기 전 자리)로 말한다
  const top = keepRank(all, s => !hideLev || !isLevInv(s.name))
  const facts = briefFacts(home.investors?.today, all[0], home.mood?.find(m => m.id === 'fear_greed'))

  // RSI 대상: 거래대금 상위 10 + 관심 종목(앞 10) — 종목 화면 · 다른 칸과 같은 1년 일봉 저장본을 쓴다
  const pick = useMemo(() => {
    const seen = new Set<string>()
    const out: { code: string; kr: boolean; name?: string }[] = []
    for (const { r: s } of top.slice(0, 10)) if (!seen.has(s.code)) { seen.add(s.code); out.push({ code: s.code, kr: true, name: s.short || s.name }) }
    for (const id of watch.ids.filter(isStockId).slice(0, 10)) if (!seen.has(id)) { seen.add(id); out.push({ code: id, kr: isKrStock(id) }) }
    return out
  }, [top.map(x => x.r.code).join(), watch.ids.join()])   // 목록 글자로 비교(같은 종목이면 다시 받지 않는다)
  const many = useSeriesMany(pick)
  const hits = pick.flatMap(p => {
    const s = many.got.get(p.code)
    const v = rsiLast(s?.ohlc)
    const side = rsiSide(v)
    return side && v != null ? [{ code: p.code, name: p.name || s?.name || p.code, v, side }] : []
  }).sort((a, b) => b.v - a.v)

  return (
    <Panel className={className} title="오늘 시황 한 장" asOf={home.investors?.asOf ?? home.topAmount?.asOf} state={home.investors?.state}>
      <div className="flex flex-col gap-4">
        {facts.length > 0 && (
          <ol className="m-0 p-0 list-none flex flex-col gap-2">
            {facts.map((f, i) => (
              <li key={f} className="flex gap-2 text-15 text-ink-1">
                <span className="num shrink-0 w-5 text-ink-3">{i + 1}.</span><span className="min-w-0">{f}</span>
              </li>
            ))}
          </ol>
        )}

        {top.length > 0 && (
          <section className="flex flex-col gap-2" aria-label="주목 종목">
            <h3 className={H3}>주목 종목 <span className="font-normal text-ink-3">거래대금 상위</span></h3>
            <ul className="m-0 p-0 list-none flex flex-col gap-2">
              {top.slice(0, 3).map(({ r: s, rank }) => {
                const why = reasonOf(reasons, s.code, today)?.line
                return (
                  <li key={s.code} className="min-w-0">
                    <Link to={`/i/${s.code}`} className="flex items-baseline gap-2 no-underline">
                      <span className="text-15 font-bold text-ink-1 truncate">{s.short || s.name}</span>
                      <span className={`num text-13 ${DIR_TEXT[changeDir(s.chgPct, 2)]}`}>{fmtPct(s.chgPct)}</span>
                    </Link>
                    <p className="m-0 text-13 text-ink-3">{why || `거래대금 ${rank}위${s.amount != null ? ` ${fmtNumber(s.amount / 1e12, 2)}조` : ''}`}</p>
                  </li>
                )
              })}
            </ul>
          </section>
        )}

        <section className="flex flex-col gap-2" aria-label="RSI 70 이상 · 30 이하">
          <h3 className={`${H3} flex items-center gap-1`}>
            RSI {RSI_HI} 이상 · {RSI_LO} 이하
            <button type="button" onClick={() => setGloss('rsi')} aria-label="RSI 뜻 보기"
              className="size-6 inline-flex items-center justify-center rounded-full border-0 bg-transparent text-ink-3 hover:text-ink-1 cursor-pointer">
              <Info size={14} aria-hidden />
            </button>
          </h3>
          {many.done < many.total && !hits.length
            ? <p className="m-0 text-13 text-ink-3">계산 중 {many.done}/{many.total}</p>
            : hits.length
              ? (
                <ul className="m-0 p-0 list-none flex flex-col gap-1">
                  {hits.map(h => (
                    <li key={h.code}>
                      <Link to={`/i/${h.code}`} className="flex items-baseline justify-between gap-2 no-underline">
                        <span className="text-15 text-ink-1 truncate">{h.name}</span>
                        <span className="num text-13 text-ink-2 shrink-0">RSI {fmtNumber(h.v, 0)} · {h.side === 'hi' ? `${RSI_HI} 이상` : `${RSI_LO} 이하`}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )
              : <p className="m-0 text-13 text-ink-3">{RSI_HI} 이상 · {RSI_LO} 이하인 종목이 없습니다.</p>}
          <p className="m-0 text-12 text-ink-3">거래대금 상위 {Math.min(10, top.length)} · 관심 종목 {Math.max(0, pick.length - Math.min(10, top.length))}개, 1년 일봉 RSI(14)</p>
        </section>
      </div>
      <GlossSheet id={gloss} onClose={() => setGloss(null)} />
    </Panel>
  )
}

const MINI = [{ key: 'amount', label: '거래대금' }, { key: 'up', label: '상승' }, { key: 'down', label: '하락' }] as const
type Mini = typeof MINI[number]['key']

/**
 * 한눈에 › 국내 「순위」 다섯 줄(판 2 과제 6 — 네이버페이 순위 칩 자리). 거래대금 · 상승 · 하락(코스피 · 코스닥 합침),
 * 「레버리지, 인버스 숨김」을 따른다. 칩은 이 칸만 바꾸는 순간 고르기라 주소에 싣지 않는다(아래 보기 줄 v= 와 겹치지 않게).
 */
export function RankMini({ b, className = '' }: { b: DomesticBundle; className?: string }) {
  const [k, setK] = useState<Mini>('amount')
  const [hideLev] = useHideLev()
  const pc = useIsPc()
  const vw = b.views
  const all: Mover[] = k === 'amount' ? vw?.amount?.items ?? [] : movers(vw, k === 'up' ? 'gainers' : 'losers', 'all')
  const rows = keepRank(all, x => !hideLev || !isLevInv(x.name)).slice(0, pc ? 8 : 5)   // 번호 = 원래 순위 — PC 는 옆 「오늘 시황 한 장」 높이에 맞춰 8줄
  const at = k === 'amount' ? vw?.amount : vw?.[k === 'up' ? 'gainers' : 'losers']
  return (
    <Panel className={className} title="순위" asOf={at?.asOf} state={at?.state}>
      <div className="flex flex-col gap-3">
        <SegBar label="순위" options={MINI} value={k} onChange={setK} />
        {rows.length ? (
          // 줄 = 순위 표(panels RankTable PC 표)와 같은 값: 37 · 14/500 · 선 ink-1 10%
          <ol className="m-0 p-0 list-none divide-y divide-ink-1/10">
            {rows.map(({ r, rank }) => (
              <li key={r.code}>
                <Link to={`/i/${r.code}`} className="flex items-center gap-3 min-h-(--h-tbl-row) py-1 no-underline text-14 font-medium">
                  <span className="num w-5 shrink-0 text-ink-3">{rank}</span>
                  <span className="min-w-0 flex-1 text-ink-1 truncate">{r.short || r.name}</span>
                  <span className="num shrink-0 text-ink-1">{fmtNumber(r.price)}</span>
                  <span className={`num shrink-0 w-16 text-right text-13 ${DIR_TEXT[changeDir(r.chgPct, 2)]}`}>{fmtPct(r.chgPct)}</span>
                  {k === 'amount' && r.amount != null && <span className="num shrink-0 w-14 text-right text-13 text-ink-3">{fmtNumber(r.amount / 1e12, 2)}조</span>}
                </Link>
              </li>
            ))}
          </ol>
        ) : <p className="m-0 text-13 text-ink-3">순위 자료가 없습니다.</p>}
      </div>
    </Panel>
  )
}
