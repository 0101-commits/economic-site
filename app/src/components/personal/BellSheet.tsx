// 지표 상세의 벨 — 알림 화면으로 가지 않고 그 자리에서 조건을 만드는 바닥 시트.
// 사건은 그 지표가 가질 수 있는 것만(lib/alerts/v2.ts sheetEvents) → 세기 3단(「지난 1년 N회」) → 등급 → 반복 → 울림 → 저장.
// 저장하면 이 기기 설정(econPrefsV1)에 넣고, 서버에 올라갔는지(동기화) 바로 한 줄로 말한다. 모양 = 계약서 AlertCond.
// 같은 지표 · 같은 사건의 조건이 이미 있으면 새로 만들지 않고 그것을 바꾼다(U1 · U2 는 값마다 따로).
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { loadBundle } from '../../lib/bundle'
import { BottomSheet, SegBar, useSheetGuard } from '../ui'
import { Field, INPUT, LV, Row, Switch } from './bits'
import { levelChoices, savedNote, sheetEvents, tierCounts, tiersFor, yearCounts, type Dict } from '../../lib/alerts/v2'
import { loadDaily } from '../../lib/alerts/daily'
import { repeatNote } from '../../lib/personal/alertStatus'
import { makeCond, putCond } from '../../lib/personal/stockAlerts'
import { watchKind } from '../../lib/personal/remote'
import { storeKey, readPrefs, writePrefs, type Level, type Strength } from '../../lib/personal/store'
import { useSyncStatus } from '../../lib/personal/sync'
import dictJson from '../../lib/alerts/dict.json'

const dict = dictJson as unknown as Dict
const STRENGTH_OPTS = dict.strengths.filter(s => s.sigma != null).map(s => ({ key: s.id as Strength, label: s.name }))
const REPEAT_OPTS = [{ key: 'each', label: '매번' }, { key: 'once', label: '한 번' }] as const
/** 조건 한도 문구 — 알림 화면 「새 조건」도 같은 글을 쓴다(lib/personal/stockAlerts). */
export { CAP_MSG } from '../../lib/personal/stockAlerts'

/** cur = 그 지표의 지금 값(화면 단위 — 사용자가 넣는 조건 값과 같은 잣대) — U1 조건의 그 순간 쪽(armSide)을 잰다. 모르면 비운다. unit = 그 화면 단위 말(bundle.ts unitWord) — 값 칸 꼬리. */
export function BellSheet({ open, onClose, id, label, cur, unit, basis }: { open: boolean; onClose: () => void; id: string; label: string; cur?: number | null; unit?: string; basis?: 'read' }) {
  return (
    <BottomSheet open={open} onClose={onClose} title={`${label} 알림 조건`}>
      {open && <BellForm id={id} cur={cur} unit={unit} basis={basis} />}
    </BottomSheet>
  )
}

function BellForm({ id, cur, unit, basis }: { id: string; cur?: number | null; unit?: string; basis?: 'read' }) {
  const sync = useSyncStatus()
  const stock = watchKind(id) === 'stock'
  // 렌즈 묶음에 든 지표인지: 렌즈 사건(C1 · C2)은 그때만 낸다. 묶음을 못 받으면 없는 것으로 본다.
  const [lens, setLens] = useState<ReadonlySet<string>>(new Set())
  useEffect(() => { loadBundle<{ triggers?: { id: string }[] }>('lens').then(b => setLens(new Set((b.triggers ?? []).map(t => t.id))), () => {}) }, [])
  // 읽는 값 지표(basis read): 하루 등락률(U2)은 뜻이 없다(전월비의 하루 변화) — 값 넘기(U1) · 사건만 낸다
  const evs = useMemo(() => sheetEvents(dict, id, stock, lens).filter(e => !(basis === 'read' && e.id === 'U2')), [id, stock, lens, basis])
  const [event, setEvent] = useState('')
  const ev = evs.find(e => e.id === event) ?? evs[0]
  const [dir, setDir] = useState<'up' | 'down'>('up')
  const [value, setValue] = useState('')
  const [strength, setStrength] = useState<Strength>('big')
  const [level, setLevel] = useState<Level | ''>('')
  const [repeat, setRepeat] = useState<'each' | 'once'>('each')
  const [ring, setRing] = useState(true)
  // 열 때와 마지막으로 저장한 때의 고른 것. 닫기 전에 이것과 견준다(값 칸은 저장하면 비우므로 비었는지만 본다)
  const [kept, setKept] = useState({ event: '', dir, strength, level, repeat, ring })
  const [err, setErr] = useState('')
  const errRef = useRef<HTMLSpanElement>(null)
  /** 저장이 안 되는 까닭 — 「저장할까요?」에서 눌렀으면 글이 화면 아래에 있을 수 있다 */
  const fail = (why: string) => { setErr(why); requestAnimationFrame(() => errRef.current?.scrollIntoView({ block: 'nearest' })); return false }
  const [savedAt, setSavedAt] = useState(0)
  const [counts, setCounts] = useState<Record<string, number> | null>(null)
  const swing = !!ev?.strength
  const tiers = tiersFor(ev, id)                                  // 지수 급변 = 고정 단계(±3% · ±5% …), 그 밖 급변 = 세기
  const [tierN, setTierN] = useState<number[] | null>(null)
  useEffect(() => {
    setCounts(null); setTierN(null)
    if (!swing) return
    let live = true
    loadDaily(id).then(sr => { if (live && sr) { setCounts(yearCounts(sr, dict.strengths)); if (tiers) setTierN(tierCounts(sr, tiers)) } }, () => {})
    return () => { live = false }
  }, [id, swing, tiers?.join(',')])
  const base = ev.level
  const had = useMemo(() => (ev.userValue ? undefined : readPrefs().alerts.find(x => x.event === ev.id && x.target === id)), [ev, id, savedAt])

  const save = (): boolean => {
    // 조건 만들기 · 넣기 = 종목 알림 시트와 같은 함수(lib/personal/stockAlerts — 같은 사건의 '*' 앞에 끼운다)
    const a = makeCond({ event: ev.id, target: id, repeat, ring, value, dir, basis, strength, swing, level, base })
    if (typeof a === 'string') return fail(a)
    const p = readPrefs()
    const next = putCond(p.alerts, a, cur)
    if (typeof next === 'string') return fail(next)
    if (!writePrefs({ ...p, alerts: next })) return fail('이 기기에 저장하지 못했습니다. 일반 창에서 열거나 저장 공간을 비운 뒤 다시 시도하세요.')
    window.dispatchEvent(new StorageEvent('storage', { key: storeKey('econPrefsV1') }))
    setErr(''); setValue(''); setKept({ event, dir, strength, level, repeat, ring }); setSavedAt(Date.now())
    return true
  }
  const submit = (e: FormEvent) => { e.preventDefault(); save() }
  // 알림 종류만 눌러 본 것은 바꾼 것이 아니다 — 값, 등급, 반복처럼 손댄 것만 본다
  const keptLevel = (event || evs[0].id) === (kept.event || evs[0].id) && kept.level
  const dirty = (level !== '' && level !== (keptLevel || base))
    || repeat !== kept.repeat || ring !== kept.ring || (swing && strength !== kept.strength)
    || (ev.id === 'U1' && dir !== kept.dir) || ((ev.id === 'U1' || ev.id === 'U2') && value.trim() !== '')
  const leave = useSheetGuard(dirty, save)
  const nav = useNavigate()
  const page = `/alerts?v=cond&id=${encodeURIComponent(id)}`
  const note = savedNote(sync, savedAt)

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label="알림 조건 만들기">
      <Row label="알림"><SegBar label="알림" options={evs.map(e => ({ key: e.id, label: e.name }))} value={ev.id} onChange={k => { setEvent(k); setLevel(''); setErr('') }} /></Row>
      {ev.id === 'U1' && (
        <div className="grid grid-cols-2 gap-2">
          <Field label="방향"><select className={INPUT} value={dir} onChange={e => setDir(e.target.value as 'up' | 'down')}><option value="up">위로 넘으면</option><option value="down">아래로 내려가면</option></select></Field>
          <Field label="값">
            <span className="flex items-center gap-1.5 min-w-0">
              <input className={INPUT} value={value} onChange={e => setValue(e.target.value)} inputMode="decimal" />
              {unit && <span className="shrink-0 text-13 text-ink-3">{unit}</span>}
            </span>
          </Field>
        </div>
      )}
      {ev.id === 'U2' && <Field label="하루 등락률(%), 상승과 하락 모두" className="sm:max-w-60"><input className={INPUT} value={value} onChange={e => setValue(e.target.value)} inputMode="decimal" placeholder="3" /></Field>}
      {swing && tiers && (
        <Row label="움직임 크기">
          <SegBar label="움직임 크기" value={strength === 'huge' ? 'huge' : 'big'} onChange={setStrength}
            options={[{ key: 'big' as Strength, label: `±${tiers[0]}%부터${tierN ? ` · 1년 ${tierN[0]}회` : ''}` },
              ...(tiers.length > 1 ? [{ key: 'huge' as Strength, label: `±${tiers[1]}%부터${tierN ? ` · 1년 ${tierN[1]}회` : ''}` }] : [])]} />
          <p className="m-0 mt-1 text-13 text-ink-3">단계({tiers.map(t => `±${t}%`).join(' · ')})를 넘을 때마다 한 번. 맨 위 단계는 {LV.alarm}입니다.</p>
        </Row>
      )}
      {swing && !tiers && (
        <Row label="세기">
          <SegBar label="세기" value={strength} onChange={setStrength}
            options={STRENGTH_OPTS.map(o => ({ ...o, label: counts?.[o.key] != null ? `${o.label} · 1년 ${counts[o.key]}회` : o.label }))} />
          {counts && <p className="m-0 mt-1 text-13 text-ink-3">{new Set(Object.values(counts)).size === 1
            ? '지난 1년 하루 등락이 그 세기를 넘은 날 수입니다. 이 지표는 변동이 커서 세 세기 모두 상한 5%에서 걸립니다 — 세기를 바꿔도 횟수가 같습니다.'
            : '지난 1년 하루 등락이 그 세기를 넘은 날 수입니다.'}</p>}
        </Row>
      )}
      <Row label="등급"><SegBar label="등급" options={levelChoices(base).map(l => ({ key: l, label: LV[l] }))} value={(level || base) as Level} onChange={setLevel} /></Row>
      <Row label="반복">
        <SegBar label="반복" options={REPEAT_OPTS} value={repeat} onChange={setRepeat} />
        <p className="m-0 mt-1 text-13 text-ink-3">{repeatNote(ev.id, repeat)}{repeat === 'once' ? ' 알림 화면에서 「다시 켜기」로 다시 켭니다.' : ''}</p>
      </Row>
      <Switch on={ring} onChange={setRing} label="폰 알림으로 받기(끄면 알림 기록에만 남음)" />
      {had && <p className="m-0 text-13 text-ink-3">이 알림의 조건이 이미 있어 저장하면 그것을 바꿉니다.</p>}
      <div className="flex flex-col gap-2">
        <button type="submit" className="w-full h-(--h-more) rounded-btn border-0 bg-accent text-on-accent text-17 font-bold cursor-pointer">조건 저장</button>
        <span ref={errRef} role="alert" className="text-13 text-warn">{err}</span>
        {!err && note && <span role="status" className="text-13 text-ink-2">{note}</span>}
      </div>
      <Link to={page} onClick={e => { e.preventDefault(); leave(() => nav(page)) }} className="self-start text-13 text-ink-2 no-underline hover:text-ink-1">알림 화면에서 이름 붙여 만들기</Link>
    </form>
  )
}
