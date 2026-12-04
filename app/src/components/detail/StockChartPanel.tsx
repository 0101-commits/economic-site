// 종목 차트 칸(판 2 과제 8 · 9) — 기간 칩(1주 · 3달 · 1년 · 5년, 주소 p) + 선/막대 단추 하나 + 보조지표 + 전체 화면(주소 fs=1, 주기 일 · 주 · 월),
// 아래 「기간 수익률」 상자(종목 vs 같은 시장 지수 — 국내 코스피 · 코스닥, 미국 S&P 500, 앞 기간 마지막 종가 기준).
// 1년 일봉은 머리 값과 같은 것(Stock.tsx 가 받은 chart). 5년은 「5년」 칩을 누를 때만 받는다(quotes.ts stockSeries 5y).
// 시가가 없는 응답(캔들이 없는 종목)은 선으로만 그리고 선/막대 단추를 감춘다.
// 고른 모양(선 · 막대, 이동평균 · 볼린저, 아래 칸, 주기)은 이 기기에 둔다(econChartPrefs_v1 — 개인 자료 아님).
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { CYCLES, firstAfter, MA_DAYS, resample, returnSince, SPANS, spanCut, type Candle, type Cycle, type Span } from '../../lib/ta'
import { changeDir, fmtNumber, fmtPct, fmtShares } from '../../lib/format'
import { INDEX_NAME, indexSymbol, stockSeries, type StockChart } from '../../lib/personal/quotes'
import { useViewParam } from '../../lib/useViewParam'
import { Maximize2 } from 'lucide-react'
import { SegBar } from '../ui'
import { useBox } from '../charts'
import { Panel } from '../panels'
import CandleChart, { MA_BG, useCalc, type ChartOpts, type Lower } from './CandleChart'
import { IndicatorSheet } from './Gloss'

const PREFS = 'econChartPrefs_v1'
type Prefs = ChartOpts & { cyc: Cycle }
const DEF: Prefs = { mode: 'candle', ma: true, bb: false, low: ['vol'], cyc: 'D' }
const LOWS: Lower[] = ['vol', 'rsi', 'macd']
function readPrefs(): Prefs {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS) || '{}') || {}
    return {
      mode: p.mode === 'line' ? 'line' : 'candle', ma: p.ma !== false, bb: p.bb === true,
      low: Array.isArray(p.low) ? LOWS.filter(k => p.low.includes(k)) : DEF.low,
      cyc: CYCLES.some(c => c.key === p.cyc) ? p.cyc : 'D',
    }
  } catch { return DEF }
}
const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const
const TOOL = 'h-8 px-3 rounded-chip border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer whitespace-nowrap'
/** 종가만 있는 응답 → 선 그리기용 봉(시가 = 고가 = 저가 = 종가). */
const fromPts = (c: StockChart | null | undefined): Candle[] => (c?.pts ?? []).map(([d, v]) => ({ d, o: v, h: v, l: v, c: v, v: null }))

/** 기간 알약 글: 라이브러리 이름 「3달」을 네이버 글 「3개월」로 */
const PERIODS = SPANS.map(s => ({ ...s, label: s.label.replace('3달', '3개월') }))

/** bare = 폰 종목 머리 아래에 상자 없이 붙인다(제목 · 칸 없음, 기간 알약 + 전체 화면 아이콘 한 줄). 선 · 막대 바꾸기, 보조지표는 전체 화면에 있다.
 *  pc = PC 종목 카드 안(목업 p02): 상자 없이 한 줄(세그먼트 기간 + 이동평균 5 20 + 오른쪽 도구) 아래 큰 차트(가격 칸 360). */
export default function StockChartPanel({ id, name, kr, decimals, chart, className, bare, pc }: {
  id: string; name: string; kr: boolean; decimals: number; chart: StockChart | null | undefined; className?: string; bare?: boolean; pc?: boolean
}) {
  const [span, setSpan] = useViewParam<Span>('p', '1y', SPANS.map(s => s.key))
  const [fs, setFs] = useViewParam<'' | '1'>('fs', '', ['', '1'])
  const [prefs, setPrefsState] = useState(readPrefs)
  const setPrefs = (p: Prefs) => { setPrefsState(p); try { localStorage.setItem(PREFS, JSON.stringify(p)) } catch { /* 이번 화면만 */ } }
  const [sheet, setSheet] = useState(false)
  const [c5, setC5] = useState<StockChart | null | undefined>(undefined)
  const [idx, setIdx] = useState<{ y1?: StockChart | null; y5?: StockChart | null }>({})
  const idxSym = indexSymbol(kr, chart?.sym)

  useEffect(() => {
    if (span !== '5y' || c5 !== undefined || chart === undefined) return   // 1년을 다 받은 뒤 — 맞힌 심볼(.KS · .KQ)을 넘긴다
    let live = true
    stockSeries(id, kr, Date.now(), '5y', chart?.sym).then(s => { if (live) setC5(s) }, () => { if (live) setC5(null) })
    return () => { live = false }
  }, [span, id, kr, c5, chart])
  useEffect(() => {
    if (!chart) return
    const k = span === '5y' ? 'y5' : 'y1'
    if (idx[k] !== undefined) return
    let live = true
    stockSeries(idxSym, false, Date.now(), span === '5y' ? '5y' : '1y').then(s => { if (live) setIdx(x => ({ ...x, [k]: s })) }, () => { if (live) setIdx(x => ({ ...x, [k]: null })) })
    return () => { live = false }
  }, [chart, span, idxSym, idx])

  const src5 = span === '5y' && c5 ? c5 : null
  const base = src5 ?? chart
  const hasOhlc = !!base?.ohlc?.length
  const raw = useMemo(() => (base?.ohlc?.length ? base.ohlc : fromPts(base)), [base])
  const cyc: Cycle = span === '1w' ? 'D' : prefs.cyc
  const cs = useMemo(() => resample(raw, cyc), [raw, cyc])
  const calc = useCalc(cs)
  const lastDay = raw.length ? raw[raw.length - 1].d : ''
  const cut = lastDay ? spanCut(lastDay, span) : ''
  const from = cut ? firstAfter(cs, cut) : 0
  const opts: ChartOpts = useMemo(() => ({ ...prefs, mode: hasOhlc ? prefs.mode : 'line' }), [prefs, hasOhlc])   // 같은 값이면 같은 객체 — 보조지표 시트가 고르던 것을 덮지 않게
  const spanLabel = SPANS.find(s => s.key === span)!.label

  const ret = base && cut ? returnSince(base.pts, cut) : null
  const ip = span === '5y' ? idx.y5 : idx.y1
  const iret = ip && cut ? returnSince(ip.pts, cut) : null

  // 설명 시트 「지금 값」 — 마지막 봉 기준
  const L = cs.length - 1
  const now = L < 0 ? {} : {
    ma: MA_DAYS.map((d, k) => (calc.ma[k][L] != null ? `${d} ${fmtNumber(calc.ma[k][L], decimals)}` : null)).filter(Boolean).join(' · ') || undefined,
    bb: calc.bb[L].up != null ? `위 ${fmtNumber(calc.bb[L].up, decimals)} · 아래 ${fmtNumber(calc.bb[L].lo, decimals)}` : undefined,
    vol: cs[L].v != null ? fmtShares(cs[L].v) : undefined,
    rsi: calc.rsi[L] != null ? fmtNumber(calc.rsi[L], 1) : undefined,
    macd: calc.macd[L].macd != null ? `${fmtNumber(calc.macd[L].macd, decimals ? 2 : 0)} (신호선 ${fmtNumber(calc.macd[L].signal, decimals ? 2 : 0)})` : undefined,
  }

  const tools = (full: boolean) => (
    <div className="flex flex-wrap items-center gap-1.5">
      {hasOhlc && (
        <button type="button" className={TOOL} onClick={() => setPrefs({ ...prefs, mode: prefs.mode === 'candle' ? 'line' : 'candle' })}>
          {prefs.mode === 'candle' ? '선으로 보기' : '막대로 보기'}
        </button>
      )}
      <button type="button" className={TOOL} onClick={() => setSheet(true)}>보조지표</button>
      {!full && <button type="button" className={TOOL} onClick={() => setFs('1')}>전체 화면</button>}
    </div>
  )
  const legend = cs.length >= 2 && (opts.ma || opts.bb) && (
    <p className="m-0 mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-12 text-ink-3">
      {opts.ma && MA_DAYS.map((d, k) => <span key={d} className="inline-flex items-center gap-1"><span aria-hidden className={`w-3 h-0.5 ${MA_BG[k]}`} />{d}{cyc === 'D' ? '일' : cyc === 'W' ? '주' : '달'}</span>)}
      {opts.bb && <span className="inline-flex items-center gap-1"><span aria-hidden className="w-3 h-0 border-t border-dashed border-ink-3" />볼린저밴드</span>}
    </p>
  )
  const note = span === '5y' && c5 === undefined ? '5년 자료 받는 중' : span === '5y' && c5 === null ? '5년 자료를 받지 못해 1년만 보여요' : null
  const chartEl = (height?: number, maN?: number) => cs.length >= 2
    ? <CandleChart cs={cs} calc={calc} from={from} opts={opts} decimals={decimals} label={`${name} ${spanLabel}`} years={span === '5y'} height={height} maN={maN} />
    : <p className="m-0 h-[200px] flex items-center justify-center text-13 text-ink-3" style={height ? { height } : undefined}>{chart === undefined ? '불러오는 중' : '시세 흐름을 받지 못했어요'}</p>

  const pcBar = pc && (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 mb-2">
      <SegBar label="기간" options={PERIODS} value={span} onChange={setSpan} kind="seg" />
      {cs.length >= 2 && (opts.ma || opts.bb) && (
        <span className="text-12 text-ink-3">
          {opts.ma && <>이동평균 <b className="num font-bold text-ma5">{MA_DAYS[0]}</b> <b className="num font-bold text-ma20">{MA_DAYS[1]}</b></>}
          {opts.bb && <span className={opts.ma ? 'ml-3' : ''}>볼린저밴드</span>}
        </span>
      )}
      {cs.length >= 2 && <div className="ml-auto">{tools(false)}</div>}
    </div>
  )
  const inner = (
    <>
      {pcBar}
      {note && <p className="m-0 mb-1 text-12 text-ink-3">{note}</p>}
      {pc && chartEl(PC_H, 2)}
      {bare && chartEl()}
      {bare && legend}
      {!pc && <div className={`flex flex-wrap items-center justify-between gap-2 ${bare ? 'mt-3' : 'mb-2'}`}>
        <SegBar label="기간" options={PERIODS} value={span} onChange={setSpan} kind="period" />
        {cs.length >= 2 && (bare
          ? <button type="button" onClick={() => setFs('1')} aria-label={`${name} 차트 전체 화면`} title="전체 화면"
            className="size-10 -mr-2 inline-flex items-center justify-center border-0 bg-transparent text-ink-1 cursor-pointer"><Maximize2 size={22} aria-hidden /></button>
          : tools(false))}
      </div>}
      {!bare && !pc && chartEl()}
      {!bare && !pc && legend}

      {/* 기간 수익률 — 종목 vs 같은 시장 지수(카카오페이). 앞 기간 마지막 종가 기준, 한쪽이라도 없으면 그 줄은 「—」 */}
      {cs.length >= 2 && (
        <div className="fill-box mt-4 p-4">
          <p className="m-0 mb-1.5 text-13 font-bold text-ink-2">{spanLabel} 수익률</p>
          <dl className="m-0 grid grid-cols-2 gap-2">
            {([[name, ret], [INDEX_NAME[idxSym] ?? '지수', iret]] as const).map(([n, r]) => (
              <div key={n} className="min-w-0">
                <dt className="text-13 text-ink-3 [overflow-wrap:anywhere]">{n}</dt>
                <dd className={`m-0 num text-17 font-bold ${r == null ? 'text-ink-3' : DIR_TEXT[changeDir(r, 2)]}`}>{fmtPct(r)}</dd>
              </div>
            ))}
          </dl>
          <p className="m-0 mt-1.5 text-12 text-ink-3">{spanLabel} 전 마지막 종가 기준</p>
        </div>
      )}

      <FullChart open={fs === '1'} onClose={() => setFs('')} title={`${name} 차트`} foot={legend}
        head={<>
          <div className="flex flex-col gap-2 mb-2">
            <SegBar label="기간" options={PERIODS} value={span} onChange={setSpan} kind="period" />
            <div className="flex flex-wrap items-center justify-between gap-2">
              {span !== '1w' && <SegBar label="주기" options={CYCLES} value={cyc} onChange={k => setPrefs({ ...prefs, cyc: k })} />}
              {tools(true)}
            </div>
          </div>
          {note && <p className="m-0 mb-1 text-12 text-ink-3">{note}</p>}
        </>}>
        {h => chartEl(fullH(h, opts.low.length))}
      </FullChart>
      <IndicatorSheet open={sheet} opts={opts} now={now} onClose={() => setSheet(false)} onApply={o => setPrefs({ ...prefs, ma: o.ma, bb: o.bb, low: o.low })} />
    </>
  )
  return bare || pc ? <div className={className}>{inner}</div> : <Panel className={className} title="차트">{inner}</Panel>
}

/** PC 카드 안 차트 가격 칸 높이(목업 p02 — 카드 높이 약 450 중 가격 칸) */
const PC_H = 360

/** 전체 화면 차트 가격 칸 높이 — 차트 자리 높이 h 를 가격 칸 1 : 아래 칸 0.3 씩으로 나눈다(읽기 줄 두 줄 44 · 위 여백 14 · 날짜 줄 18 · 칸 사이 8 을 빼고). */
const fullH = (h: number, lows: number) => Math.max(160, Math.floor((h - 44 - 14 - 18 - lows * 8 - 4) / (1 + 0.3 * lows)))

/** 전체 화면 — 브라우저 기본 dialog(Esc · 초점 가두기). 머리(head) · 범례(foot)를 뺀 남은 높이를 재어 차트에 넘긴다. */
function FullChart({ open, onClose, title, head, foot, children }: {
  open: boolean; onClose: () => void; title: string; head: ReactNode; foot?: ReactNode; children: (h: number) => ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const [area, box] = useBox<HTMLDivElement>()
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
    if (!open) return
    // 뒤 화면이 휠 · 손가락으로 같이 밀리지 않게(모달 dialog 는 뒤 화면 스크롤을 막지 않는다)
    const el = document.documentElement, was = el.style.overflow
    el.style.overflow = 'hidden'
    return () => { el.style.overflow = was }
  }, [open])
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}
      className="m-0 p-0 w-full h-full max-w-none max-h-none bg-bg text-ink-1 border-0 backdrop:bg-ink-1/45">
      <div className="h-full flex flex-col px-4 pt-3 pb-4 pc:px-8">
        <div className="flex items-center justify-between mb-2">
          <h2 className="m-0 text-17 font-bold">{title}</h2>
          <button type="button" onClick={onClose} className="h-8 px-3 rounded-chip text-13 border-0 bg-ink-1/6 text-ink-2 cursor-pointer">닫기</button>
        </div>
        {open && head}
        <div ref={area} className="flex-1 min-h-0 overflow-hidden">{open && box.h > 0 && children(box.h)}</div>
        {open && foot}
      </div>
    </dialog>
  )
}
