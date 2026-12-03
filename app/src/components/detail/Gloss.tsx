// 용어 설명 시트 · 보조지표 고르기 시트(판 2 과제 9). 글은 lib/glossary.ts 한 파일에서만 온다.
// 설명 시트: 뜻 한 줄 · 쉬운 풀이 · 지금 값(줄 때만) · 읽는 법 · 함께 볼 지표(누르면 그 지표 설명으로 바뀐다).
// 보조지표 시트: 「가격 위에 겹치는 지표」(이동평균선 · 볼린저밴드) / 「아래 칸 지표」(거래량 · RSI · MACD), 이름을 누르면 설명 시트, 「적용」으로 차트에 반영.
import { useEffect, useState } from 'react'
import { glossGroup, glossOf } from '../../lib/glossary'
import { BottomSheet } from '../ui'
import { BTN } from '../personal/bits'
import type { ChartOpts, Lower } from './CandleChart'

/** 설명 시트 — id 가 null 이면 닫힘. now = 지표 id → 지금 값 글. */
export function GlossSheet({ id, onClose, now }: { id: string | null; onClose: () => void; now?: Record<string, string | undefined> }) {
  const [cur, setCur] = useState(id)
  useEffect(() => setCur(id), [id])
  const g = cur ? glossOf(cur) : undefined
  return (
    <BottomSheet open={!!id && !!g} onClose={onClose} title={g?.name ?? '용어'}>
      {g && (
        <div className="flex flex-col gap-3 overflow-y-auto">
          <p className="m-0 text-15 font-bold text-ink-1">{g.short}</p>
          <p className="m-0 text-15 text-ink-2">{g.easy}</p>
          {now?.[g.id] && (
            <div className="fill-box p-3 flex items-baseline justify-between gap-3">
              <span className="text-13 text-ink-3">지금 값</span>
              <span className="num text-15 font-bold text-ink-1 text-right [overflow-wrap:anywhere]">{now[g.id]}</span>
            </div>
          )}
          <div>
            <h3 className="m-0 mb-1 text-13 font-bold text-ink-2">읽는 법</h3>
            <p className="m-0 text-15 text-ink-2">{g.read}</p>
          </div>
          {!!g.see?.length && (
            <div>
              <h3 className="m-0 mb-1.5 text-13 font-bold text-ink-2">함께 볼 지표</h3>
              <ul className="m-0 p-0 list-none flex flex-wrap gap-1.5">
                {g.see.map(s => glossOf(s) && (
                  <li key={s}><button type="button" onClick={() => setCur(s)} className="h-8 px-3 rounded-chip border-0 bg-ink-1/6 text-13 text-ink-2 hover:text-ink-1 cursor-pointer">{glossOf(s)!.name}</button></li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </BottomSheet>
  )
}

const LOW_ORDER: Lower[] = ['vol', 'rsi', 'macd']

/** 보조지표 고르기 — 고른 것은 「적용」을 눌러야 차트에 들어간다(닫으면 버린다). */
export function IndicatorSheet({ open, opts, onApply, onClose, now }: {
  open: boolean; opts: ChartOpts; onApply: (o: ChartOpts) => void; onClose: () => void; now?: Record<string, string | undefined>
}) {
  const [draft, setDraft] = useState(opts)
  const [info, setInfo] = useState<string | null>(null)
  useEffect(() => { if (open) setDraft(opts) }, [open, opts])
  const on = (id: string) => (id === 'ma' ? draft.ma : id === 'bb' ? draft.bb : draft.low.includes(id as Lower))
  const flip = (id: string) => setDraft(d => (id === 'ma' ? { ...d, ma: !d.ma } : id === 'bb' ? { ...d, bb: !d.bb }
    : { ...d, low: LOW_ORDER.filter(k => (k === id ? !d.low.includes(k) : d.low.includes(k))) }))
  const sec = (title: string, ids: string[]) => (
    <section>
      <h3 className="m-0 mb-1 text-13 font-bold text-ink-2">{title}</h3>
      <ul className="m-0 p-0 list-none">
        {ids.map(id => {
          const g = glossOf(id)!
          return (
            <li key={id} className="flex items-center gap-3 py-2 border-b border-line last:border-b-0">
              <button type="button" onClick={() => setInfo(id)} className="flex-1 min-w-0 text-left p-0 border-0 bg-transparent cursor-pointer">
                <span className="block text-15 font-bold text-ink-1 underline decoration-faint underline-offset-4">{g.name}</span>
                <span className="block text-13 text-ink-3">{g.short}</span>
              </button>
              <label className="shrink-0 inline-flex items-center gap-1.5 text-13 text-ink-2 cursor-pointer">
                <input type="checkbox" checked={on(id)} onChange={() => flip(id)} className="size-5 accent-[var(--c-accent)]" aria-label={`${g.name} 켜기`} />
                {on(id) ? '켬' : '끔'}
              </label>
            </li>
          )
        })}
      </ul>
    </section>
  )
  return (
    <>
      <BottomSheet open={open} onClose={onClose} title="보조지표">
        <div className="flex flex-col gap-4 overflow-y-auto">
          <p className="m-0 text-13 text-ink-3">차트에 켤 지표를 골라요. 이름을 누르면 뜻을 볼 수 있어요.</p>
          {sec('가격 위에 겹치는 지표', glossGroup('top').map(g => g.id))}
          {sec('아래 칸 지표', glossGroup('low').map(g => g.id))}
          <button type="button" className={`${BTN} w-full`} onClick={() => { onApply(draft); onClose() }}>적용</button>
        </div>
      </BottomSheet>
      <GlossSheet id={info} onClose={() => setInfo(null)} now={now} />
    </>
  )
}
