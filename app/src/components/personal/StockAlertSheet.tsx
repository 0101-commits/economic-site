// 종목 알림 시트(판 2 과제 10 — 받고 싶은 알림 켬 · 끔, 「어제보다 ± n%」 단계, 현재가 대비 칩. 네이버식 시트: 줄마다 이름 17/700 · 설명 14 · 스위치, 아래 폭 꽉 찬 초록 저장 단추).
// 저장은 지금 「내 조건」 그대로(lib/personal/stockAlerts — 벨 시트와 같은 함수). 세부 조건은 「직접 입력」 = 지금 벨 시트.
// 줄은 판정이 실제로 도는 것만 낸다: 가격 변동(U2 · U1 — 모든 종목), 국내 종목 실적 · 배당 공시(F1) · 뉴스(F4 — 그날 첫 기사),
// 수급(D5) · 거래소 지정(F2)은 수급을 모으는 종목(market-flows views.stocks)일 때만.
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Minus, Plus } from 'lucide-react'
import { loadBundle } from '../../lib/bundle'
import { fmtNumber } from '../../lib/format'
import { savedNote, type Dict } from '../../lib/alerts/v2'
import { applyStockForm, chipLevels, readStockForm, sameStockForm, type Kind, type Level1, type StockForm } from '../../lib/personal/stockAlerts'
import { readPrefs, storeKey, writePrefs } from '../../lib/personal/store'
import { useSyncStatus } from '../../lib/personal/sync'
import { BottomSheet, CHIP, CHIP_OFF, CHIP_ON, useSheetGuard } from '../ui'
import { Switch } from './bits'
import dictJson from '../../lib/alerts/dict.json'

const dict = dictJson as unknown as Dict
const PCT_MIN = 1, PCT_MAX = 30
const KIND_TEXT: Record<Kind, { title: string; desc: string }> = {
  F1: { title: '실적 · 배당 공시', desc: '실적이나 배당 공시가 나오면' },
  F4: { title: '뉴스', desc: '제목에 종목 이름이 든 기사가 나오면(하루 한 번)' },
  D5: { title: '수급', desc: '외국인이 사다가 팔거나, 팔다가 사면' },
  F2: { title: '거래소 지정', desc: '투자주의, 투자경고 같은 지정이 바뀌면' },
}
type Flows = { views?: { stocks?: { items?: Record<string, { secType?: string }> } } }
type Dom = { views?: Record<string, { items?: { code: string; isEtf?: boolean }[] } | undefined> }

export function StockAlertSheet({ open, onClose, onRaw, id, name, cur, kr }: {
  open: boolean; onClose: () => void; onRaw: () => void; id: string; name: string; cur?: number | null; kr: boolean
}) {
  return (
    <BottomSheet open={open} onClose={onClose} title={`${name} 알림`}>
      {open && <StockAlertForm id={id} cur={cur} kr={kr} onRaw={onRaw} />}
    </BottomSheet>
  )
}

function StockAlertForm({ id, cur, kr, onRaw }: { id: string; cur?: number | null; kr: boolean; onRaw: () => void }) {
  const sync = useSyncStatus()
  const [form, setForm] = useState<StockForm>(() => readStockForm(readPrefs().alerts, id))
  const [kept, setKept] = useState(form)   // 열 때와 마지막으로 저장한 때의 값. 닫기 전에 이것과 견준다
  const [err, setErr] = useState('')
  const [savedAt, setSavedAt] = useState(0)
  // 수급 · 거래소 지정 판정이 도는 종목(국내만). 묶음을 못 받으면 그 두 줄을 내지 않는다.
  // ETF 는 실적 · 배당 공시가 없다(DART 기업코드 없음) — 수급 묶음 · 국내 순위 묶음에서 ETF 로 알려진 종목은 공시 줄을 뺀다.
  const [tracked, setTracked] = useState<number | null>(null)
  const [mine, setMine] = useState(false)
  const [etf, setEtf] = useState(false)
  useEffect(() => {
    if (!kr) return
    loadBundle<Flows>('market-flows').then(b => {
      const items = b.views?.stocks?.items ?? {}
      setTracked(Object.keys(items).length); setMine(id in items)
      if (/etf/i.test(items[id]?.secType ?? '')) setEtf(true)
    }, () => {})
    loadBundle<Dom>('market-domestic').then(b => {
      if (Object.values(b.views ?? {}).some(v => v?.items?.some?.(x => x.code === id && x.isEtf))) setEtf(true)
    }, () => {})
  }, [id, kr])
  const kinds: Kind[] = kr ? [...(etf ? [] : (['F1', 'F4'] as Kind[])), ...(mine ? (['D5', 'F2'] as Kind[]) : [])] : []
  const s = readPrefs().settings
  const quiet = s.package === 'quiet'
  const offFam = kinds.some(k => s.families[k === 'D5' ? 'D' : 'F'] === false)

  const n = form.pct.value
  const step = (d: number) => setForm(f => ({ ...f, pct: { ...f.pct, value: Math.min(PCT_MAX, Math.max(PCT_MIN, f.pct.value + d)) } }))
  const key = (l: Level1) => `${l.dir}:${l.value}`
  const picked = new Set(form.levels.map(key))
  const sugg = chipLevels(cur, n, kr)
  const chips = [...sugg.map(l => ({ l, label: `${l.dir === 'up' ? '+' : '-'}${n}% ${fmtNumber(l.value, kr ? 0 : 2)}` })),
    ...form.levels.filter(l => !sugg.some(x => key(x) === key(l))).map(l => ({ l, label: `${fmtNumber(l.value, kr ? 0 : 2)} ${l.dir === 'up' ? '위로' : '아래로'}` }))]
  const toggle = (l: Level1) => setForm(f => ({ ...f, levels: picked.has(key(l)) ? f.levels.filter(x => key(x) !== key(l)) : [...f.levels, l] }))

  const save = (): boolean => {
    const p = readPrefs()
    const next = applyStockForm(p.alerts, id, form, cur, kinds)
    if (typeof next === 'string') { setErr(next); return false }
    if (!writePrefs({ ...p, alerts: next })) { setErr('이 기기에 저장하지 못했습니다. 일반 창에서 열거나 저장 공간을 비운 뒤 다시 시도하세요.'); return false }
    window.dispatchEvent(new StorageEvent('storage', { key: storeKey('econPrefsV1') }))
    const now = readStockForm(next, id)
    setErr(''); setForm(now); setKept(now); setSavedAt(Date.now())
    return true
  }
  const leave = useSheetGuard(!sameStockForm(kept, form), save)
  const nav = useNavigate()
  const note = savedNote(sync, savedAt)
  const pkgName = dict.packages.find(p => p.id === 'quiet')?.name ?? ''

  return (
    <div className="flex flex-col" aria-label="종목 알림">
      <section className="flex flex-col gap-3 pb-4 border-b border-line">
        <Switch wide on={form.pct.on} onChange={on => setForm(f => ({ ...f, pct: { ...f.pct, on } }))}
          label={<Label title="가격 변동" desc={`하루에 ${n}% 넘게 오르거나 내리면`} />} />
        <div className="flex items-center gap-2 h-14 px-4 rounded-inner bg-fill text-14 text-ink-1">
          <span className="flex-1">어제보다 ±</span>
          <button type="button" onClick={() => step(-1)} disabled={n <= PCT_MIN} aria-label="1%p 줄이기" className={STEP}><Minus size={18} aria-hidden /></button>
          <span className="num w-14 text-center text-20 font-bold text-ink-1" aria-live="polite">{n}%</span>
          <button type="button" onClick={() => step(1)} disabled={n >= PCT_MAX} aria-label="1%p 늘리기" className={STEP}><Plus size={18} aria-hidden /></button>
        </div>
        {chips.length > 0 && (
          <div className="flex flex-col gap-1.5">
            {cur != null && <p className="m-0 text-13 text-ink-3">이 가격을 넘으면, 지금 <span className="num">{fmtNumber(cur, kr ? 0 : 2)}</span></p>}
            <div className="flex flex-wrap items-center gap-1.5">
              {chips.map(({ l, label }) => {
                const on = picked.has(key(l))
                return (
                  <button key={key(l)} type="button" aria-pressed={on} onClick={() => toggle(l)}
                    className={`num ${CHIP} ${on ? CHIP_ON : CHIP_OFF}`}>
                    {label}
                  </button>
                )
              })}
              <button type="button" onClick={() => leave(onRaw)} className="h-(--h-chip) px-2 border-0 bg-transparent text-15 font-bold text-accent cursor-pointer">+ 직접 입력</button>
            </div>
          </div>
        )}
        {chips.length === 0 && (
          <button type="button" onClick={() => leave(onRaw)} className="self-start h-(--h-chip) px-0 border-0 bg-transparent text-15 font-bold text-accent cursor-pointer">+ 직접 입력</button>
        )}
      </section>

      {kinds.map(k => (
        <div key={k} className="py-4 border-b border-line">
          <Switch wide on={form.kinds[k]} onChange={on => setForm(f => ({ ...f, kinds: { ...f.kinds, [k]: on } }))}
            label={<Label title={KIND_TEXT[k].title} desc={KIND_TEXT[k].desc} />} />
        </div>
      ))}
      {kr && (
        <div className="flex flex-col gap-1 mt-3 text-12 text-ink-3">
          {!etf && <p className="m-0">공시, 뉴스는 거래대금 상위 등 30개 종목만 봐요(ETF 제외).</p>}
          {tracked != null && !mine && <p className="m-0">수급, 거래소 지정 알림은 수급을 모으는 {tracked}개 종목만 돼요.</p>}
        </div>
      )}
      {(quiet || offFam) && kinds.length > 0 && (
        <p className="m-0 mt-3 text-13 text-warn">
          {quiet ? `알림 양이 「${pkgName}」이라 공시, 뉴스, 수급, 거래소 지정은 기록에만 남아요. ` : '꺼 둔 알림 종류가 있어 일부 항목은 기록에만 남아요. '}
          <Link to="/alerts?v=cond" onClick={e => { e.preventDefault(); leave(() => nav('/alerts?v=cond')) }} className="text-ink-2 hover:text-ink-1">알림 설정</Link>
        </p>
      )}

      <div className="mt-4 flex flex-col gap-2">
        <button type="button" onClick={save} className="w-full h-(--h-more) rounded-btn border-0 bg-accent text-on-accent text-17 font-bold cursor-pointer">저장</button>
        <span role="alert" className="text-13 text-warn">{err}</span>
        {!err && note && <span role="status" className="text-13 text-ink-2">{note}</span>}
      </div>
    </div>
  )
}

const STEP = 'size-7 inline-flex items-center justify-center rounded-full border-0 bg-card text-ink-1 cursor-pointer disabled:opacity-40 disabled:cursor-default'

function Label({ title, desc }: { title: string; desc: string }) {
  return (
    <span className="min-w-0 flex flex-col">
      <span className="text-17 font-bold leading-[23px] text-ink-1">{title}</span>
      <span className="text-14 leading-5 text-ink-3">{desc}</span>
    </span>
  )
}
