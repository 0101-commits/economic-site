// 종목 차트(판 2 과제 8 · 9) — 캔들 또는 종가 선, 이동평균 4선 · 볼린저밴드(가격 위), 거래량 · RSI · MACD(아래 칸), 최고 · 최저 표시, 눌러서 값 읽기.
// 지표는 받은 봉 전체(lib/ta.ts)로 계산하고 보이는 봉(from 부터)만 그린다. 가격 칸 위아래 폭은 보이는 봉의 고가 · 저가(볼린저를 켜면 띠까지)로 잡고,
// 그 밖으로 나가는 이동평균선은 칸 안에서 자른다(1주 칩에서 120일선 때문에 캔들이 납작해지지 않게).
// 봉이 너무 촘촘하면(봉 하나 폭 1.5px 미만) 몸통 없이 고가~저가 막대만 그린다.
import { useId, useMemo, useState, type PointerEvent, type ReactNode } from 'react'
import { bollinger, extremes, MA_DAYS, macd, rsi, sma, type Candle, type Num } from '../../lib/ta'
import { fmtNumber, fmtShares } from '../../lib/format'
import { useBox } from '../charts'

export type Lower = 'vol' | 'rsi' | 'macd'
export type ChartOpts = { mode: 'candle' | 'line'; ma: boolean; bb: boolean; low: Lower[] }
const MA_CLS = ['stroke-ma5', 'stroke-ma20', 'stroke-ma60', 'stroke-ma120'] as const
export const MA_BG = ['bg-ma5', 'bg-ma20', 'bg-ma60', 'bg-ma120'] as const
const LOW_NAME: Record<Lower, string> = { vol: '거래량', rsi: 'RSI 14', macd: 'MACD 12 · 26 · 9' }

/** 보이는 봉의 지표 끝값(설명 시트 「지금 값」 · 읽기 줄). */
export type Calc = { ma: Num[][]; bb: { mid: Num; up: Num; lo: Num }[]; rsi: Num[]; macd: { macd: Num; signal: Num; hist: Num }[] }
export function useCalc(cs: Candle[]): Calc {
  return useMemo(() => {
    const cl = cs.map(c => c.c)
    return { ma: MA_DAYS.map(n => sma(cl, n)), bb: bollinger(cl), rsi: rsi(cl), macd: macd(cl) }
  }, [cs])
}

const pathOf = (xs: Num[], from: number, X: (i: number) => number, Y: (v: number) => number) => {
  let d = '', pen = false
  for (let i = from; i < xs.length; i++) {
    const v = xs[i]
    if (v == null) { pen = false; continue }
    d += `${pen ? 'L' : 'M'}${X(i - from).toFixed(1)},${Y(v).toFixed(1)}`
    pen = true
  }
  return d
}

export default function CandleChart({ cs, calc, from, opts, decimals, label, years, height, maN = MA_DAYS.length }: {
  cs: Candle[]; calc: Calc; from: number; opts: ChartOpts; decimals: number; label: string
  /** 보이는 기간이 1년을 넘으면 날짜를 「26.12」 꼴로. */
  years?: boolean
  /** 가격 칸 높이(px). 없으면 폰 200 · PC 280. 아래 칸은 하나에 64(전체 화면 = 가격 칸의 30%). */
  height?: number
  /** 그릴 이동평균 수(MA_DAYS 앞에서부터). 없으면 넷 다 — PC 차트 칸은 5 · 20 둘(목업 p02). */
  maN?: number
}) {
  const [ref, { w }] = useBox<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const clip = `cc${useId().replace(/:/g, '')}`
  const vis = cs.slice(from)
  const n = vis.length
  const pcH = typeof window !== 'undefined' && window.matchMedia?.('(min-width: 61.25rem)').matches ? 280 : 200
  const H1 = height ?? pcH
  const H2 = height ? Math.max(64, Math.round(height * 0.3)) : 64
  const padT = 14, gap = 8, axisH = 18, padR = 56
  const iw = Math.max(1, w - padR)
  const lows = opts.low
  const totalH = padT + H1 + lows.length * (H2 + gap) + axisH

  // 봉이 모자라도 같은 상자(ref)를 둔다 — 상자가 바뀌면 크기 재기(useBox)가 옛 상자를 보고 있어 봉이 늘어도 그림이 안 생긴다
  if (n < 2) return <div className="min-w-0"><p className="m-0 mb-1 min-h-5" /><div ref={ref} className="h-[200px] flex items-center justify-center text-13 text-ink-3">봉이 모자라 차트를 그리지 못했어요</div></div>

  // 가격 칸 위아래 폭
  let lo = Infinity, hi = -Infinity
  for (let i = from; i < cs.length; i++) {
    const c = cs[i]
    const a = opts.mode === 'line' ? c.c : c.l, b = opts.mode === 'line' ? c.c : c.h
    if (a < lo) lo = a
    if (b > hi) hi = b
    if (opts.bb) { const k = calc.bb[i]; if (k.lo != null && k.lo < lo) lo = k.lo; if (k.up != null && k.up > hi) hi = k.up }
  }
  if (!(hi > lo)) { hi = lo + 1; lo -= 1 }
  const room = (hi - lo) * 0.08
  lo -= room; hi += room
  const sw = iw / n
  const X = (i: number) => (i + 0.5) * sw
  const Y = (v: number) => padT + (1 - (v - lo) / (hi - lo)) * H1
  const dense = sw < 1.5
  const bodyW = Math.max(1, Math.min(12, sw * 0.7))
  const up = (c: Candle) => c.c >= c.o
  const ext = extremes(cs, from)
  const last = vis[n - 1]
  const lineDir = last.c >= vis[0].c ? 'stroke-up' : 'stroke-down'

  const paneTop = (k: number) => padT + H1 + gap + k * (H2 + gap)
  const fmtD = (d: string) => (years ? d.slice(2, 7).replace('-', '.') : `${+d.slice(5, 7)}.${d.slice(8, 10)}`)

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const x = e.clientX - e.currentTarget.getBoundingClientRect().left
    setHover(Math.max(0, Math.min(n - 1, Math.floor(x / sw))))
  }
  const hi_ = hover ?? n - 1
  const hc = vis[hi_]

  return (
    <div className="min-w-0">
      {/* 읽기 줄 — 누른 봉(없으면 마지막 봉)의 날짜 · 시가 · 고가 · 저가 · 종가 · 거래량. 높이를 늘 잡아 두어 눌러도 차트가 뛰지 않는다 */}
      <p className="m-0 mb-1 min-h-5 flex flex-wrap gap-x-2 text-12 text-ink-3 num" aria-live="polite">
        <span className="text-ink-2">{hc.d.slice(0, 10).replace(/-/g, '.')}</span>
        {opts.mode === 'candle' && <>
          <span>시 <span className="text-ink-1">{fmtNumber(hc.o, decimals)}</span></span>
          <span>고 <span className="text-ink-1">{fmtNumber(hc.h, decimals)}</span></span>
          <span>저 <span className="text-ink-1">{fmtNumber(hc.l, decimals)}</span></span>
        </>}
        <span>종 <span className="text-ink-1">{fmtNumber(hc.c, decimals)}</span></span>
        {hc.v != null && <span>거래량 <span className="text-ink-1">{fmtShares(hc.v)}</span></span>}
      </p>
      <div ref={ref} style={{ height: totalH }}>
        {w > 0 && (
          <svg width={w} height={totalH} role="img" aria-label={`${label} 차트 — 최고 ${fmtNumber(ext?.hi.v, decimals)}, 최저 ${fmtNumber(ext?.lo.v, decimals)}, 마지막 종가 ${fmtNumber(last.c, decimals)}`}
            className="block touch-pan-y select-none"
            onPointerMove={onMove} onPointerDown={onMove} onPointerLeave={e => { if (e.pointerType === 'mouse') setHover(null) }}>
            <defs><clipPath id={clip}><rect x={0} y={padT} width={iw} height={H1} /></clipPath></defs>
            {/* 가로 눈금 3 + 오른쪽 가격 */}
            {[hi - room, (hi + lo) / 2, lo + room].map((v, i) => (
              <g key={i}>
                <line x1={0} x2={iw} y1={Y(v)} y2={Y(v)} className="stroke-line" />
                <text x={iw + 6} y={Y(v) + 4} className="fill-ink-3 text-12 num">{fmtNumber(v, decimals)}</text>
              </g>
            ))}
            <g clipPath={`url(#${clip})`}>
              {opts.bb && <>
                <path d={pathOf(calc.bb.map(b => b.up), from, X, Y)} fill="none" className="stroke-ink-3" strokeDasharray="3 3" />
                <path d={pathOf(calc.bb.map(b => b.lo), from, X, Y)} fill="none" className="stroke-ink-3" strokeDasharray="3 3" />
              </>}
              {opts.mode === 'line'
                ? <path d={pathOf(cs.map(c => c.c), from, X, Y)} fill="none" className={lineDir} strokeWidth={2} strokeLinejoin="round" />
                : vis.map((c, i) => {
                  const cls = up(c) ? 'stroke-up-fill fill-up-fill' : 'stroke-down-fill fill-down-fill'
                  const x = X(i)
                  if (dense) return <line key={i} x1={x} x2={x} y1={Y(c.h)} y2={Y(c.l)} className={cls} />
                  const yo = Y(c.o), yc = Y(c.c)
                  return (
                    <g key={i} className={cls}>
                      <line x1={x} x2={x} y1={Y(c.h)} y2={Y(c.l)} />
                      <rect x={x - bodyW / 2} y={Math.min(yo, yc)} width={bodyW} height={Math.max(1, Math.abs(yc - yo))} />
                    </g>
                  )
                })}
              {opts.ma && calc.ma.slice(0, maN).map((xs, k) => <path key={k} d={pathOf(xs, from, X, Y)} fill="none" className={MA_CLS[k]} strokeWidth={1.25} strokeLinejoin="round" />)}
            </g>
            {/* 최고 · 최저 — 그 봉 위 · 아래에 값. 오른쪽 절반이면 글자를 왼쪽으로 */}
            {ext && ([['최고', ext.hi, true], ['최저', ext.lo, false]] as const).map(([t, p, top]) => {
              const x = X(p.i - from), y = top ? Y(p.v) - 4 : Y(p.v) + 12
              return <text key={t} x={x} y={Math.max(11, Math.min(padT + H1 + 4, y))} textAnchor={x > iw / 2 ? 'end' : 'start'} className="fill-ink-2 stroke-card text-12 num" {...HALO}>{t} {fmtNumber(p.v, decimals)}</text>
            })}

            {lows.map((k, j) => <LowPane key={k} kind={k} top={paneTop(j)} h={H2} iw={iw} from={from} vis={vis} calc={calc} X={X} sw={sw} decimals={decimals} />)}

            <text x={0} y={totalH - 4} className="fill-ink-3 text-12 num">{fmtD(vis[0].d)}</text>
            {n > 8 && <text x={iw / 2} y={totalH - 4} textAnchor="middle" className="fill-ink-3 text-12 num">{fmtD(vis[Math.floor(n / 2)].d)}</text>}
            <text x={iw} y={totalH - 4} textAnchor="end" className="fill-ink-3 text-12 num">{fmtD(last.d)}</text>
            {hover != null && <line x1={X(hover)} x2={X(hover)} y1={padT} y2={totalH - axisH} className="stroke-ink-3" />}
          </svg>
        )}
      </div>
    </div>
  )
}

/** 글자 둘레 흰 테두리 — 캔들 · 막대 위에 얹힌 글자(최고 · 최저, 보조지표 이름)가 겹쳐 안 읽히지 않게 */
const HALO = { paintOrder: 'stroke', strokeWidth: 3, strokeLinejoin: 'round' } as const

function LowPane({ kind, top, h, iw, from, vis, calc, X, sw, decimals }: {
  kind: Lower; top: number; h: number; iw: number; from: number; vis: Candle[]; calc: Calc; X: (i: number) => number; sw: number; decimals: number
}) {
  const bw = Math.max(1, Math.min(10, sw * 0.7))
  let body: ReactNode = null, now = ''
  if (kind === 'vol') {
    const mx = Math.max(1, ...vis.map(c => c.v ?? 0))
    body = <>{vis.map((c, i) => c.v != null && (
      <rect key={i} x={X(i) - bw / 2} width={bw} y={top + h - (c.v / mx) * h} height={Math.max(0.5, (c.v / mx) * h)} className={c.c >= c.o ? 'fill-up-fill' : 'fill-down-fill'} opacity={0.55} />
    ))}</>
    const v = vis[vis.length - 1].v
    now = v != null ? fmtShares(v) : ''
  } else if (kind === 'rsi') {
    const Y = (v: number) => top + (1 - v / 100) * h
    body = <>
      {[30, 70].map(v => <line key={v} x1={0} x2={iw} y1={Y(v)} y2={Y(v)} className="stroke-line" strokeDasharray="3 3" />)}
      <path d={pathOf(calc.rsi, from, X, Y)} fill="none" className="stroke-ma60" strokeWidth={1.25} />
      {[30, 70].map(v => <text key={v} x={iw + 6} y={Y(v) + 4} className="fill-ink-3 text-12 num">{v}</text>)}
    </>
    const r = calc.rsi[calc.rsi.length - 1]
    now = r != null ? fmtNumber(r, 1) : ''
  } else {
    const m = calc.macd.slice(from)
    let a = 0
    for (const x of m) for (const v of [x.macd, x.signal, x.hist]) if (v != null) a = Math.max(a, Math.abs(v))
    if (!a) a = 1
    const Y = (v: number) => top + h / 2 - (v / a) * (h / 2)
    body = <>
      <line x1={0} x2={iw} y1={Y(0)} y2={Y(0)} className="stroke-line" />
      {m.map((x, i) => x.hist != null && (
        <rect key={i} x={X(i) - bw / 2} width={bw} y={Math.min(Y(0), Y(x.hist))} height={Math.max(0.5, Math.abs(Y(x.hist) - Y(0)))} className={x.hist >= 0 ? 'fill-up-fill' : 'fill-down-fill'} opacity={0.55} />
      ))}
      <path d={pathOf(calc.macd.map(x => x.macd), from, X, Y)} fill="none" className="stroke-ink-1" strokeWidth={1.25} />
      <path d={pathOf(calc.macd.map(x => x.signal), from, X, Y)} fill="none" className="stroke-ma5" strokeWidth={1.25} />
    </>
    const l = calc.macd[calc.macd.length - 1]
    now = l?.macd != null ? fmtNumber(l.macd, decimals ? 2 : 0) : ''
  }
  return (
    <g>
      <line x1={0} x2={iw} y1={top - 4} y2={top - 4} className="stroke-line" />
      <text x={2} y={top + 9} className="fill-ink-3 stroke-card text-12" {...HALO}>{LOW_NAME[kind]}{now && <tspan className="num fill-ink-2"> {now}</tspan>}</text>
      {body}
    </g>
  )
}
