// 알림 — 기획서 v2 7장 · 알림 개편 P5(2026-11-06 목업 ⑦). 탭 둘: 알림 기록(원장) · 설정(알림 양 → 받는 곳 · 하루 최대 · 조용한 시간 ·
// 브리핑 → 알림 종류: 갈래 → 사건 낱개 → 내 조건 → 새 조건). 옛 주소 v=chan 은 설정으로 넘긴다.
// 폰 알림 · 앱키 · 받는 기기는 설정 「내 계정」, 카톡은 설정 「고급」(명세 S5 · S7). 범위 문구는 sync.ts scopeText.
// 받은 알림 = events/latest.json(원장 최근 7일). 원장이 아직 없으면(배포 전) 현행 발송 이력 alerts_state.json · 홈 묶음 렌즈 돌파 ·
// 국내 시장 매매중단으로 그린다. 금액 · 보유 종목명은 싣지 않는다. 이 화면은 PinGate 밖이라 portfolioV1 을 읽지 않는다 —
// 사용자 조건 줄의 이름은 이 기기 econPrefsV1.alerts 와 지표 사전에서만 찾는다(원장에는 조건 id 만 있다).
// 사건 이름 · 등급 · 갈래 · 꾸러미 · 세기 이름은 사전 lib/alerts/dict.json(scripts/alerts_v2/export_dict.py 산출)에서만 읽는다.
// 조건 행의 상태 7과 다시 켜기 규칙은 lib/personal/alertStatus.ts, 자동 정리는 lib/personal/housekeeping.ts.
import { Fragment, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Trash2 } from 'lucide-react'
import { Card, KeyValueGrid, SegBar } from '../components/ui'
import { Panel } from '../components/panels'
import { BTN, BTN2, Field, INPUT, LevelPill, LV, Row, Switch } from '../components/personal/bits'
import { loadBundle, loadRegistry, ROOT, unitWord, type RegRow } from '../lib/bundle'
import { fmtNumber, fmtPct, mdHm, scaled, shortDate } from '../lib/format'
import { useViewParam } from '../lib/useViewParam'
import { useIsPc } from '../lib/useIsPc'
import { kstDay } from '../lib/personal/calc'
import { loadMarketData, loadRootJson, type MarketData } from '../lib/personal/data'
import { readHk, storeKey, readPrefs, writeHk, writePrefs, type AlertCond, type Level, type Pkg, type Prefs, type Settings, type Strength } from '../lib/personal/store'
import { PACKAGE_PRESET, setPackage } from '../lib/personal/prefsV2'
import { armU1, condId, condName, condStatus, prefillTarget, rearm, repeatNote, TARGET_RE, type FiredRec, type LedgerRow } from '../lib/personal/alertStatus'
import type { Hk } from '../lib/personal/housekeeping'
import { firedGet, portfolioGet, watchKind } from '../lib/personal/remote'
import { getKeyHash, scopeText, useSyncStatus, type SyncStatus } from '../lib/personal/sync'
import { useMe } from '../lib/personal/account'
import { pushSubscribed } from '../lib/push'
import { CAP_MSG } from '../components/personal/BellSheet'
import { adjustOf, ALERT_CAP, eventsFor, familyCount, FILTERS, fromLedger, groupDays, hhmm, levelChoices, listEvents, memberView, kakaoOnly, onPhone, passes, savedNote, statsLine, storyCards, yearCounts, type Dict, type DictEvent, type FeedRow, type Filter, type CalAct, type StoryCard } from '../lib/alerts/v2'
import { loadDaily } from '../lib/alerts/daily'
import { convertLegacy, type Imported } from '../lib/alerts/legacy'
import dictJson from '../lib/alerts/dict.json'

const dict = dictJson as unknown as Dict
const EV = new Map(dict.events.map(e => [e.id, e]))
const TABS = [{ key: 'inbox', label: '알림 기록' }, { key: 'cond', label: '설정' }] as const
type Tab = typeof TABS[number]['key'] | 'chan'
const FILTER_LABEL: Record<Filter, string> = { all: '전체', alarm: LV.alarm, alert: LV.alert, notice: LV.notice, brief: '브리핑', mine: '내 조건' }
const FILTER_OPTS = FILTERS.map(k => ({ key: k, label: FILTER_LABEL[k] }))
const PKG_OPTS = dict.packages.map(p => ({ key: p.id as Pkg, label: p.name }))
// 알림 양 = 어느 등급까지 폰 알림으로 받나 + 하루 최대(경보 · 아침 브리핑 제외). 받는 곳 나누기(2026-11-06) 뒤 안내는
// 알림 기록 · 카톡 브리핑에만 남는다(「많이」만 폰 알림). 숫자는 prefsV2.PACKAGE_PRESET 한 곳.
const PKG_NOTE: Record<Pkg, string> = {
  quiet: `${LV.alarm}, 내 조건을 폰 알림으로 받습니다.`,
  normal: `${LV.alarm}, ${LV.alert}, 내 조건을 폰 알림으로 받습니다.`,
  many: `${LV.alarm}, ${LV.alert}, ${LV.notice}, 내 조건을 폰 알림으로 받습니다.`,
}
const STRENGTH_OPTS = dict.strengths.filter(s => s.sigma != null).map(s => ({ key: s.id as Strength, label: s.name }))
const REPEAT_OPTS = [{ key: 'each', label: '매번' }, { key: 'once', label: '한 번' }] as const
const SAVE_FAIL = '이 기기에 저장하지 못했습니다. 시크릿 창이거나 저장 공간이 찼습니다.'
const WD = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', weekday: 'short' })
const dayHead = (day: string) => `${shortDate(day)}(${WD.format(Date.parse(`${day}T12:00:00+09:00`))})`
const hm = hhmm

type StateRec = { met?: boolean; date?: string; ts?: number; hist?: string[]; type?: string }
// 급변 감시(scripts/check_swings.py SWING_RULES)의 기호 → 지표 id·이름·기준 — 원장이 없을 때의 현행 이력용
const SWING: Record<string, [string, string, string]> = {
  '^KS11': ['kospi', '코스피', '±2%'], '^GSPC': ['sp500', 'S&P 500', '±2%'], 'KRW=X': ['usdkrw', '원·달러', '±1%'],
}
const ymd = (s: string) => (/^\d{8}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}` : s.slice(0, 10))
const noonKst = (day: string) => Date.parse(`${day}T12:00:00+09:00`)

/** 지금 값(종목 시세 · 홈 띠) — 화면 단위(묶음 scale 적용, 조건 값과 같은 잣대). U1 조건의 그 순간 쪽(armSide)도 이것으로 잰다. */
const curOf = (md: MarketData | null, id: string) => {
  const s = md?.home?.strip.find(x => x.id === id)
  return md?.quotes.get(id)?.price ?? (s ? scaled(s.value, s.scale) : null)
}

/** 원장이 없을 때: 현행 발송 이력 · 렌즈 돌파 · 매매중단 → 같은 줄 모양(최근 7일). */
function legacyFeed(state: Record<string, unknown> | null, md: MarketData | null, mine: Map<string, AlertCond>, names: Map<string, string>, toOf: (id: string) => string, from: string): FeedRow[] {
  const out: FeedRow[] = []
  const pr = (state?._prefs ?? {}) as Record<string, unknown>
  for (const [id, raw] of [...Object.entries(state || {}), ...Object.entries(pr)]) {
    if (id.startsWith('_') || !raw || typeof raw !== 'object') continue
    const r = raw as StateRec
    const a = mine.get(id)
    const lastDay = r.ts ? kstDay(r.ts * 1000) : null
    for (const day of new Set([...(r.hist || []), ...(r.date ? [r.date] : [])].map(ymd))) {
      if (day < from) continue
      const cur = a?.event === 'U1' ? curOf(md, a.target) : null
      const timed = day === lastDay
      out.push({
        key: `${id}-${day}`, level: 'alert', mine: true, day, timed, at: timed ? r.ts! * 1000 : noonKst(day),
        title: names.get(id) ?? (Object.hasOwn(pr, id) ? '다른 기기의 조건' : `옛 화면 조건 ${id}`),
        why: cur != null && a?.value ? `지금 ${fmtNumber(cur, cur % 1 ? 2 : 0)} · 기준까지 ${fmtPct((a.value / cur - 1) * 100)}` : undefined,
        to: a ? toOf(a.target) : undefined,
      })
    }
  }
  for (const [k, iso] of Object.entries((state?._swings || {}) as Record<string, string>)) {
    const [sym, dir] = k.split(':')
    const t = Date.parse(iso)
    if (Number.isNaN(t) || kstDay(t) < from) continue
    const [ind, name, rule] = SWING[sym] ?? [undefined, sym, '']
    const cur = ind ? md?.home?.strip.find(x => x.id === ind) : undefined
    out.push({
      key: k, level: 'alert', mine: false, day: kstDay(t), timed: true, at: t, title: `${name} 급${dir === 'up' ? '등' : '락'}`,
      why: rule ? `하루 ${rule} 이상` : undefined, next: cur?.value != null ? `지금 ${fmtNumber(cur.value, cur.decimals)}` : undefined, to: ind ? `/i/${ind}` : undefined,
    })
  }
  for (const t of md?.home?.lens?.breach || []) {
    const day = (t.asOf || md?.home?.lens?.asOf || '').slice(0, 10)
    if (!day || day < from) continue
    const u = t.unit === '%' || t.unit === '엔' ? t.unit : ''
    out.push({
      key: `lens-${t.id}`, level: 'alert', mine: false, day, timed: false, at: noonKst(day), title: `렌즈 ${t.stateLabel ?? '돌파'} · ${t.label}`,
      why: `${fmtNumber(t.value, 2)}${u}`, next: `기준 ${fmtNumber(t.level, 2)}${u}${t.distancePct != null ? ` · ${fmtPct(t.distancePct)}` : ''}`, to: `/lens?s=${encodeURIComponent(t.id)}`,
    })
  }
  for (const h of md?.halts || []) {
    const t = h.triggeredAt ? Date.parse(h.triggeredAt) : NaN
    if (Number.isNaN(t) || kstDay(t) < from) continue
    const kind = h.type === 'circuit' ? '서킷브레이커' : h.type === 'sidecar' ? '사이드카' : h.type
    out.push({ key: h.id, level: 'alarm', mine: false, day: kstDay(t), timed: true, at: t, title: `${h.market ?? ''} ${kind}${h.stage ? ` ${h.stage}단계` : ''}`.trim(), why: h.reason, to: '/market?a=kr&v=halts&m=all' })
  }
  return out.sort((a, b) => b.at - a.at)
}

export default function Alerts() {
  const [tab, setTab] = useViewParam<Tab>('v', 'inbox', [...TABS.map(o => o.key), 'chan'])
  useEffect(() => { if (tab === 'chan') setTab('cond') }, [tab, setTab])   // 옛 「받는 곳」 탭 주소
  // 상세의 「알림 조건 추가」는 ?v=cond&id=지표 로 온다. id 만 있어도 사건 탭을 연다 — 폼의 대상 채우기·주소 지우기는 NewCondition 이 한다.
  const [wantId] = useViewParam<string>('id', '')
  useEffect(() => { if (wantId && tab !== 'cond') setTab('cond') }, [wantId, tab, setTab])
  const [ledger, setLedger] = useState<LedgerRow[] | null | undefined>(undefined)   // undefined 불러오는 중 · null 아직 없음
  const [state, setState] = useState<Record<string, unknown> | null | undefined>(undefined)
  const [md, setMd] = useState<MarketData | null>(null)
  const [prefs, setPrefs] = useState<Prefs>(readPrefs)
  const [hk, setHk] = useState<Hk>(readHk)
  const [demoted, setDemoted] = useState(0)
  const pc = useIsPc()
  const sync = useSyncStatus()
  const [push, setPushOn] = useState<boolean | null>(null)   // null = 아직 모름(꺼짐 안내를 먼저 띄우지 않는다)
  const pushOn = !!push
  const [msg, setMsg] = useState('')
  const [reg, setReg] = useState<RegRow[]>([])
  const [cal, setCal] = useState<CalAct[]>([])   // 발표 일정의 지금 값 — 고쳐진 발표 알림에 정정 표시
  const [stats, setStats] = useState<unknown>(null)   // events/stats.json — 지난 4주에 지금 규칙을 대 본 하루 통수(stats.py)
  // 멤버: 공개 원장 · 공개 기록의 사용자 조건은 마스터 것이다 — 내 울림은 내 칸(GET /fired)에서 읽는다(lib/alerts/v2.ts memberView)
  const member = useMe()?.role === 'member'
  const [firedItems, setFiredItems] = useState<unknown>(undefined)   // undefined 아직 · null 못 읽음 · 배열
  useEffect(() => {
    loadRootJson<unknown>('events/latest.json').then(r => setLedger(Array.isArray(r) ? (r as LedgerRow[]) : null), () => setLedger(null))
    loadRootJson<unknown>('events/stats.json').then(setStats, () => setStats(null))
    loadRootJson<Record<string, unknown>>('alerts_state.json').then(setState, () => setState(null))
    loadMarketData().then(setMd, () => {})
    loadRegistry().then(setReg, () => {})
    loadBundle<{ views?: { calendar?: CalAct[] } }>('market-macro').then(b => setCal(b.views?.calendar ?? []), () => {})
    pushSubscribed().then(setPushOn, () => {})
  }, [])
  useEffect(() => {
    const h = getKeyHash()
    if (!member || !h) return
    firedGet(h).then(r => setFiredItems(r.status === 200 && Array.isArray(r.doc?.items) ? r.doc.items : null), () => setFiredItems(null))
  }, [member])
  // 동기화(sync.ts)·자동 정리(store.tidyAlerts)·다른 탭이 바꾸면 다시 읽는다 — 낡은 사본으로 저장해 다른 기기의 조건을 지우지 않게.
  useEffect(() => {
    const f = (e: StorageEvent) => { if (e.key === storeKey('econPrefsV1')) { setPrefs(readPrefs()); setHk(readHk()) } }
    window.addEventListener('storage', f)
    return () => window.removeEventListener('storage', f)
  }, [])
  // 90일 안 씀(어느 기기에서도 앱을 안 엶 — housekeeping.ts)으로 꾸러미를 내렸으면 한 번 알리고 기록에서 지운다
  useEffect(() => {
    if (!hk.demoted) return
    setDemoted(hk.demoted)
    const { demoted: _d, ...rest } = hk
    writeHk(rest); setHk(rest)
  }, [hk])

  const regName = useMemo(() => new Map(reg.map(r => [r.id, r.short || r.label])), [reg])
  const labelOf = (id: string) => regName.get(id) ?? md?.quotes.get(id)?.name ?? id
  const toOf = (id: string) => (regName.has(id) || watchKind(id) === 'stock' ? `/i/${id}` : '/market?a=kr&m=all')
  const names = useMemo(() => new Map(prefs.alerts.map(a => [a.id, condName(a, regName.get(a.target) ?? md?.quotes.get(a.target)?.name ?? a.target, EV.get(a.event)?.name)])), [prefs.alerts, regName, md])
  const today = kstDay()
  const yesterday = kstDay(Date.now() - 86_400_000)
  const from = kstDay(Date.now() - 6 * 86_400_000)
  const mv = useMemo(() => (member ? memberView(ledger, firedItems, from) : null), [member, ledger, firedItems, from])
  const feed = useMemo(() => {
    if (ledger) return mv ? fromLedger(mv.rows, names, cal).map(x => ({ ...x, kakao: false })) : fromLedger(ledger, names, cal)   // 카톡은 마스터만 받는다
    // 원장이 없을 때(배포 전) 현행 이력 — 멤버에겐 사용자 조건 기록(마스터 것)을 빼고 급변 · 렌즈 · 매매중단만, 내 울림은 /fired 에서
    const legacy = legacyFeed(mv ? { _swings: state?._swings } : state ?? null, md, new Map(prefs.alerts.map(a => [a.id, a])), names, toOf, from)
    return mv ? [...fromLedger(mv.rows, names, cal), ...legacy].sort((a, b) => b.at - a.at) : legacy
  }, [ledger, mv, state, md, prefs.alerts, names, from, cal])   // toOf 는 regName 을 따르고 regName 이 바뀌면 names 도 바뀐다
  // 조건 상태(울림 · 멈춤 · 다시 켜기)의 재료 — 마스터 = 공개 원장 + 공개 기록 _prefs, 멤버 = 내 울림(/fired)
  const statusRows = mv ? mv.mine : ledger ?? []
  const fired = (mv ? mv.fired : state?._prefs ?? {}) as Record<string, FiredRec>
  const todays = feed.filter(x => x.day === today)
  const save = (p: Prefs) => { setPrefs(p); setMsg(writePrefs(p) ? '' : SAVE_FAIL) }
  const setS = (k: Partial<Settings>) => save({ ...prefs, settings: { ...prefs.settings, ...k } })

  // 머리: 「알림」 22/700 + 오른쪽 「알림 기록 | 설정」 세그먼트, 아래 한 줄 요약(폰은 흰 구역 맨 위, 위 탭은 없다)
  const header = (
    <>
      <div className="flex items-center gap-3">
        <h1 className="m-0 min-w-0 flex-1 text-22 leading-7 tracking-[-0.5px] font-bold text-ink-1">알림</h1>
        {!pc && <SegBar label="알림 보기" kind="seg" options={TABS} value={tab === 'chan' ? 'cond' : tab} onChange={setTab} />}
      </div>
      <p className="m-0 mt-1 text-14 text-ink-3">
        오늘 폰 알림 <span className="num">{todays.filter(onPhone).length}</span>, 기록만 <span className="num">{todays.filter(x => !onPhone(x) && !kakaoOnly(x)).length}</span>
      </p>
    </>
  )

  const inbox = <Inbox feed={feed} ledger={ledger} state={state} today={today} yesterday={yesterday} duo={pc} pushOn={push !== false} member={member} />
  const events = (
    <EventsTab prefs={prefs} save={save} sync={sync} pushOn={pushOn} ledger={statusRows} known={mv ? Array.isArray(firedItems) : Array.isArray(ledger) || !!state} fired={fired} hk={hk} setHk={setHk}
      names={names} rows={reg} labelOf={labelOf} cur={id => curOf(md, id)} stats={stats} duo={pc}
      channels={<Channels prefs={prefs} setS={setS} member={member} duo={pc} />} />
  )
  return (
    <div className="flex flex-col max-pc:gap-0 pc:gap-4">
      {pc ? <header>{header}</header> : <Card top className="max-pc:pb-5">{header}</Card>}
      {demoted > 0 && <p role="status" className="m-0 text-13 text-ink-1">90일 동안 어느 기기에서도 앱을 열지 않아 알림 양을 「{PKG_OPTS[0].label}」로 내렸습니다({mdHm(new Date(demoted))}). 설정 탭에서 바꿀 수 있고, 저절로 내리지 않게 하려면 설정 › 고급에서 끕니다.</p>}

      {msg && <p role="alert" className="m-0 text-13 text-warn">{msg}</p>}

      {/* PC = 기록 | 설정 두 칸을 함께(세그먼트 없음 — 주소 v · id · chan 은 그대로 받는다), 폰 = 세그먼트로 하나씩 */}
      {pc ? (
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-4 items-start">
          <div className="min-w-0 flex flex-col gap-4">{inbox}</div>
          <div className="min-w-0 flex flex-col gap-4">{events}</div>
        </div>
      ) : <>
        {tab === 'inbox' && inbox}
        {(tab === 'cond' || tab === 'chan') && events}
      </>}
    </div>
  )
}

// ── 받은 알림 ─────────────────────────────────────────

/** duo = PC 두 칸(왼쪽 칸 하나에 요약 → 기록을 세로로) */
function Inbox({ feed, ledger, state, today, yesterday, duo, pushOn, member }: { feed: FeedRow[]; ledger: unknown; state: unknown; today: string; yesterday: string; duo?: boolean; pushOn: boolean; member: boolean }) {
  const [f, setF] = useState<Filter>('all')
  const g = groupDays(feed, today, yesterday)
  const any = feed.some(x => passes(x, f))
  const td = feed.filter(x => x.day === today), yd = feed.filter(x => x.day === yesterday)
  const rang = (xs: FeedRow[]) => xs.filter(onPhone).length
  const sum: [string, number][] = [['오늘 폰 알림', rang(td)], ['오늘 기록만', td.filter(x => !onPhone(x) && !kakaoOnly(x)).length], ['어제 폰 알림', rang(yd)], ['지난 7일 전체', feed.length]]
  // PC: 목록 8칸 + 오른쪽 4칸 요약(같은 높이) — 한 칸 목록이 1300px 폭으로 늘어져 오른쪽이 비지 않게. 폰은 목록만.
  // duo(PC 두 칸): 설정이 옆 칸에 함께 보이므로 요약을 기록 위에 두고 「설정 탭에서」 안내는 뺀다.
  const sumList = (
    <dl className="m-0 grid grid-cols-[1fr_auto] gap-x-3 gap-y-2 text-15">
      {sum.map(([k, v]) => <Fragment key={k}><dt className="text-ink-2">{k}</dt><dd className="m-0 num font-bold text-ink-1 text-right">{v}</dd></Fragment>)}
    </dl>
  )
  const summary = <Card title="알림 요약">{sumList}</Card>
  return (
    <div className={duo ? 'flex flex-col gap-4' : 'grid grid-cols-1 pc:grid-cols-12 max-pc:gap-0 pc:gap-4 items-stretch'}>
    {duo && summary}
    <Panel className={duo ? '' : 'pc:col-span-8'} title="지난 7일" source={ledger ? '알림 기록 · 생길 때마다 갱신' : '옛 발송 기록'}>
      {ledger === null && <p className="m-0 mb-2 text-13 text-ink-3">알림 기록이 아직 없습니다. 옛 발송 기록을 대신 보여 줍니다.</p>}
      {ledger === null && state === null && <p className="m-0 mb-2 text-13 text-warn">알림 기록도 불러오지 못했습니다.</p>}
      {!pushOn && <p className="m-0 mb-3 text-14 text-ink-2">이 기기는 폰 알림이 꺼져 있습니다. <Link to="/settings" className="text-ink-1">설정 › 내 계정</Link>에서 켭니다.</p>}
      {member && <p className="m-0 mb-3 text-13 text-ink-3">「기록만」 표시는 공용 기록 기준이라 내 설정과 다를 수 있습니다.</p>}
      <div className="mb-3"><SegBar label="알림 거르기" options={FILTER_OPTS} value={f} onChange={setF} /></div>
      {ledger === undefined ? <p className="m-0 text-13 text-ink-3">불러오는 중</p> : !any ? (f === 'all' ? (
        // 빈 상태(판 2 과제 10) — 무엇을 하면 알림이 오는지 한 걸음: 관심 종목 → 종목 화면 「알림 설정」
        <div className="flex flex-col items-start gap-2 py-2">
          <p className="m-0 text-15 font-bold text-ink-1">아직 알림 기록이 없습니다</p>
          <p className="m-0 text-13 text-ink-3">종목 화면의 「알림 설정」에서 가격 변동, 공시 알림을 켤 수 있습니다.</p>
          <Link to="/watch" className="inline-flex items-center h-9 px-3 rounded-btn bg-ink-1/6 text-13 font-bold text-ink-1 no-underline hover:bg-ink-1/10">관심 종목에서 켜기</Link>
        </div>
      ) : <p className="m-0 text-13 text-ink-3">{`이 기간에 받은 ${FILTER_LABEL[f]} 알림이 없습니다.`}</p>) : (
        <div className="flex flex-col gap-4">
          <DayGroup head={`오늘 ${dayHead(today)}`} items={g.today} f={f} />
          <DayGroup head={`어제 ${dayHead(yesterday)}`} items={g.yesterday} f={f} />
          <DayGroup head="그 전" items={g.older} f={f} showDay />
        </div>
      )}
      <p className="mt-3 mb-0 text-13 text-ink-3">내 조건 이름은 이 기기에 있는 조건에서 찾습니다. 다른 기기에서 만든 조건은 ecom이 붙인 제목으로 보입니다.</p>
    </Panel>
    {!duo && (
    <Card className="max-pc:hidden pc:col-span-4 pc:self-start pc:sticky pc:top-[calc(var(--sticky-top)+16px)]" title="알림 요약">
      {sumList}
      <p className="mt-3 mb-0 text-13 text-ink-3">보낼 알림의 양, 받는 곳, 내 조건은 위 「설정」 탭에서 바꿉니다.</p>
    </Card>
    )}
    </div>
  )
}

/** 하루 묶음: 머리(날짜 · 폰 알림 N · 기록만 M) + 줄. 폰으로 온 것만 먼저, 나머지는 「기록만 N건 더」 뒤로 접는다(「전체」일 때만). 이어진 알림은 한 단계라도 폰으로 왔으면 통째로 보인다. */
function DayGroup({ head, items, f, showDay }: { head: string; items: FeedRow[]; f: Filter; showDay?: boolean }) {
  const [open, setOpen] = useState(false)
  const shown = items.filter(x => passes(x, f))
  if (!shown.length) return null
  const told = new Set(shown.filter(x => onPhone(x) && x.story).map(x => x.story))
  const fold = f === 'all'
  const first = (x: FeedRow) => onPhone(x) || kakaoOnly(x) || (!!x.story && told.has(x.story))
  const main = fold ? shown.filter(first) : shown
  const notes = fold ? shown.filter(x => !first(x)) : []
  const rang = items.filter(onPhone).length
  return (
    <section>
      <h3 className="m-0 mb-1 text-14 font-bold text-ink-2">
        {head}{!showDay && <span className="font-normal text-ink-3"> · 폰 알림 <span className="num">{rang}</span> · 기록만 <span className="num">{items.filter(x => !onPhone(x) && !kakaoOnly(x)).length}</span></span>}
      </h3>
      <FeedList items={open ? [...main, ...notes].sort((a, b) => b.at - a.at) : main} showDay={showDay} />
      {notes.length > 0 && (
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="mt-1 h-8 px-0 bg-transparent border-0 text-13 text-ink-2 hover:text-ink-1 cursor-pointer">
          {open ? '기록만 접기' : `기록만 ${notes.length}건 더`}
        </button>
      )}
    </section>
  )
}

/** 알림 줄: 시각 · 제목(두 줄까지, 390 폭에서 30자가 두 줄에 들게 등급은 아랫줄 앞에) · 등급 + 왜 · 다음 · 화면 링크. */
function FeedList({ items, showDay }: { items: FeedRow[]; showDay?: boolean }) {
  if (!items.length) return null
  return (
    <ul className="m-0 p-0 list-none">
      {storyCards(items).map(x => {
        if ('kind' in x) return <StoryItem key={x.key} card={x} />
        // 시각: 현행 발송 이력은 마지막 발동 시각만 남긴다 — 그 앞 날짜들은 날짜만 안다(「—」)
        const when = x.timed ? (showDay ? mdHm(new Date(x.at)) : hm(x.at)) : showDay ? shortDate(x.day) : '—'
        const sub = [x.why, x.next].filter(Boolean).join(' · ')
        const body = (
          <>
            <span className={`${showDay ? 'w-[4.5rem]' : 'w-11'} shrink-0 pt-0.5 num text-13 text-ink-3`}>{when}</span>
            <span className="flex-1 min-w-0">
              <span className="block text-16 font-medium leading-[22px] text-ink-1 line-clamp-2 [overflow-wrap:anywhere]">{x.title}</span>
              <span className="mt-0.5 flex items-start gap-2">
                <LevelPill level={x.level} />
                {x.fixed && <span className="shrink-0 text-13 text-ink-3">정정 <span className="num">{x.fixed}</span></span>}
                {!onPhone(x) && <span className="shrink-0 text-13 text-ink-3">{kakaoOnly(x) ? '카톡' : '기록만'}</span>}
                {sub && <span className="min-w-0 flex-1 text-13 text-ink-3 line-clamp-2 [overflow-wrap:anywhere]">{sub}</span>}
              </span>
            </span>
            {x.to && <ChevronRight size={14} aria-hidden className="shrink-0 mt-0.5 text-ink-3" />}
          </>
        )
        const row = 'flex items-start gap-3 py-3'
        return (
          <li key={x.key} className="border-b border-line last:border-b-0">
            {x.to ? <Link to={x.to} className={`${row} no-underline`} aria-label={`${x.title} 화면으로`}>{body}</Link> : <div className={row}>{body}</div>}
          </li>
        )
      })}
    </ul>
  )
}

/** 이어진 알림 카드: 머리(시장 · 시각 범위 · 건수) + 단계 점(채운 점 = 폰 알림으로 보냄, 빈 점 = 알림 기록에만). */
function StoryItem({ card }: { card: StoryCard }) {
  const first = card.rows[0], last = card.rows[card.rows.length - 1]
  const body = (
    <span className="flex-1 min-w-0">
      <span className="flex items-baseline justify-between gap-2">
        <span className="text-13 font-bold text-ink-1">{card.label}</span>
        <span className="num text-13 text-ink-3">{hm(first.at)}~{hm(last.at)} · {card.rows.length}건</span>
      </span>
      <ol tabIndex={0} className="m-0 mt-2 p-0 list-none flex gap-0 overflow-x-auto" aria-label={`${card.label} 이어진 알림 ${card.rows.length}건`}>
        {card.rows.map(r => (
          <li key={r.key} className="relative flex-1 min-w-[4.5rem] text-center">
            <span aria-hidden className="absolute top-[5px] left-0 right-0 h-px bg-line" />
            <span aria-hidden className={`relative mx-auto block size-3 rounded-full border ${r.rung ? 'bg-accent border-accent' : 'bg-card border-ink-3'}`} />
            <span className="block mt-1 num text-12 text-ink-3">{hm(r.at)}</span>
            <span className="block text-12 text-ink-2 line-clamp-2 [overflow-wrap:anywhere]">{r.title}</span>
            <span className="sr-only">{r.rung ? '폰 알림으로 보냄' : '알림 기록에만'}</span>
          </li>
        ))}
      </ol>
      <span className="mt-1 flex items-center gap-2"><LevelPill level={card.level} /><span className="text-12 text-ink-3">채운 점 = 폰 알림으로 보낸 때</span></span>
    </span>
  )
  const row = 'flex items-start gap-3 py-3'
  return (
    <li className="border-b border-line last:border-b-0">
      {card.to ? <Link to={card.to} className={`${row} no-underline`}>{body}</Link> : <div className={row}>{body}</div>}
    </li>
  )
}

// ── 사건 ───────────────────────────────────────────

type EventsProps = {
  prefs: Prefs; save: (p: Prefs) => void; sync: SyncStatus; pushOn: boolean; ledger: LedgerRow[]; known: boolean; fired: Record<string, FiredRec>
  hk: Hk; setHk: (h: Hk) => void; names: Map<string, string>; rows: RegRow[]; labelOf: (id: string) => string; cur: (id: string) => number | null
  stats: unknown; channels: ReactNode
  /** PC 두 칸(기록 옆 반 칸) — 안쪽 2열을 1열로 */
  duo?: boolean
}

// known = 울림 기록(원장 · 현행 이력 · 멤버는 /fired)을 하나라도 읽었나 — 못 읽었으면 「대기」라고 말하지 않는다
// ledger · fired = 조건 상태 재료(마스터 = 공개 원장 · 공개 기록 _prefs, 멤버 = 내 울림 /fired — Alerts 가 고른다)
function EventsTab({ prefs, save, sync, pushOn, ledger, known, fired, hk, setHk, names, rows, labelOf, cur, stats, channels, duo }: EventsProps) {
  const mine = prefs.alerts.filter(a => a.target !== '*')
  const off = new Set(hk.off ?? [])
  const put = (alerts: AlertCond[]) => save({ ...prefs, alerts })
  const setAlert = (id: string, f: (a: AlertCond) => AlertCond) => put(prefs.alerts.map(a => (a.id === id ? f(a) : a)))
  /** 사건 전체 조정(대상 '*') — 세기 · 등급이 사전 기본과 같으면 줄을 지운다. */
  const adjust = (e: DictEvent, patch: Partial<AlertCond>) => {
    const cur = adjustOf(prefs.alerts, e.id)
    const next: AlertCond = { id: cur?.id ?? condId(), event: e.id, target: '*', repeat: 'each', enabled: true, ...cur, ...patch }
    if (next.strength === 'big') delete next.strength
    if (next.level === e.level) delete next.level
    const keep = next.strength || next.level || next.enabled === false
    put([...prefs.alerts.filter(a => a !== cur), ...(keep ? [next] : [])])
  }
  const toggle = (a: AlertCond, on: boolean) => {
    if (on && off.has(a.id)) { const h = { ...hk, off: [...off].filter(x => x !== a.id) }; writeHk(h); setHk(h) }
    setAlert(a.id, x => (on ? armU1({ ...x, enabled: on }, cur(x.target), ledger, fired[x.id]) : { ...x, enabled: on }))
  }
  const pkg = prefs.settings.package
  // 꾸러미는 하루 상한 · 브리핑을 같이 바꾸므로(명세 S10) 고르면 바뀔 값을 한 줄로 보이고 「바꾸기」를 눌러야 저장한다
  const [want, setWant] = useState<Pkg | null>(null)
  const briefN = (b: Settings['briefings']) => Object.values(b).filter(Boolean).length
  const next = want ? PACKAGE_PRESET[want] : null
  return (
    <>
      <Panel title="알림 양" source={scopeText(sync.on, pushOn)}>
        <SegBar label="알림 양" options={PKG_OPTS} value={want ?? pkg} onChange={k => setWant(k === pkg ? null : k)} />
        <p className="mt-2 mb-0 text-13 text-ink-2">{PKG_NOTE[want ?? pkg]}{' '}{statsLine(stats, want ?? pkg, next ? next.cap : prefs.settings.dailyCap, !!prefs.settings.quiet)}</p>
        {want && next ? (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className="text-13 text-ink-1">하루 최대 <span className="num">{prefs.settings.dailyCap}→{next.cap}</span>통 · 브리핑 <span className="num">{briefN(prefs.settings.briefings)}→{briefN(next.briefings)}</span>개로 바뀝니다</span>
            <button type="button" className={BTN} onClick={() => { save({ ...prefs, settings: setPackage(prefs.settings, want) }); setWant(null) }}>바꾸기</button>
            <button type="button" className={BTN2} onClick={() => setWant(null)}>취소</button>
          </div>
        ) : <p className="mt-1 mb-0 text-13 text-ink-3">바꾸면 하루 최대와 브리핑 시각이 따라 바뀝니다. 아래 알림마다 고친 세기와 등급은 그대로 둡니다.</p>}
      </Panel>

      {channels}

      <h2 className="m-0 mt-5 mb-3 text-18 font-bold text-ink-1 pc:mt-2 pc:mb-0">알림 종류</h2>
      <div className={duo ? 'flex flex-col gap-4' : 'grid grid-cols-1 pc:grid-cols-2 max-pc:gap-0 pc:gap-4 items-stretch'}>
      <Panel title="알림 종류" source="종류를 누르면 알림마다 세기, 등급">
        <ul className="m-0 p-0 list-none">
          {dict.families.map(f => <FamilyRow key={f.id} fam={f} prefs={prefs} save={save} adjust={adjust} />)}
        </ul>
      </Panel>

      <Panel title="내 조건" source={`${mine.length}개 · ${scopeText(sync.on, pushOn)}`}>
        {mine.length ? (
          <ul className="m-0 p-0 list-none">
            {mine.map(a => {
              const st = condStatus(a, ledger, fired[a.id], sync.on, off.has(a.id))
              const name = names.get(a.id) ?? a.id
              const show = known || st.kind === 'off' || st.kind === 'local'
              return (
                <li key={a.id} className="flex items-center gap-x-3 gap-y-1 py-2 border-b border-line last:border-b-0">
                  <Switch on={a.enabled} label={<span className="sr-only">{name} 켜고 끄기</span>} onChange={on => toggle(a, on)} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-13 text-ink-1 line-clamp-2 [overflow-wrap:anywhere]">{name}</span>
                    <span className="block text-13 text-ink-3 [overflow-wrap:anywhere]">
                      {EV.get(a.event)?.name ?? a.event} · {a.repeat === 'once' ? '한 번' : '매번'}{a.ring === false ? ' · 폰 알림 끔' : ''}
                      {show && <> · <span className={`num ${st.kind === 'rang' || st.kind === 'stopped' ? 'text-ink-1' : ''}`}>{st.text}</span></>}
                    </span>
                    {/* 다시 켠 것은 /prefs 로 올라가야 서버가 본다 — 들어와 있지 않으면 눌러도 소용없다 */}
                    {st.kind === 'stopped' && (sync.on ? (
                      <button type="button" className={`${BTN2} mt-1`} aria-label={`${name} 다시 켜기`} onClick={() => setAlert(a.id, x => rearm(x, ledger, fired[a.id], Date.now(), cur(x.target)))}>다시 켜기</button>
                    ) : <span className="block text-13 text-ink-3">앱키로 다시 들어오면 다시 켤 수 있습니다</span>)}
                  </span>
                  <button type="button" onClick={() => put(prefs.alerts.filter(x => x.id !== a.id))} aria-label={`${name} 지우기`} title="지우기"
                    className="size-8 shrink-0 inline-flex items-center justify-center rounded-btn border-0 bg-transparent text-ink-3 hover:text-ink-1 cursor-pointer">
                    <Trash2 size={14} aria-hidden />
                  </button>
                </li>
              )
            })}
          </ul>
        ) : <p className="m-0 text-13 text-ink-3">아직 만든 조건이 없습니다. 지표나 종목 상세의 벨이나 아래 「새 조건」에서 만듭니다.</p>}
        <p className="mt-2 mb-0 text-13 text-ink-3">같은 앱키로 들어온 기기끼리 조건이 저절로 같아지고, 조건에 맞으면 알림을 보냅니다. 「한 번」 조건은 보내면 멈추고, 「다시 켜기」를 누르면 새 값이 들어온 뒤 다시 보냅니다. 180일 동안 보내지 않은 「한 번」 조건은 저절로 꺼집니다(지우지는 않음).</p>
        <LegacyImport alerts={prefs.alerts} sync={sync} onAdd={add => put([...prefs.alerts, ...add.map(a => armU1(a, cur(a.target)))])} />
      </Panel>

      </div>

      <NewCondition rows={rows} labelOf={labelOf} sync={sync} full={prefs.alerts.length >= ALERT_CAP} onAdd={a => put([...prefs.alerts, armU1(a, cur(a.target))])} />
      <p className="m-0 text-13 text-ink-3">
        옛 화면(<a href={new URL('legacy.html?p=portfolio', ROOT).href} className="text-ink-2">보기</a>)에서 만든 조건은 알림 방식이 바뀐 뒤(2026-10) 더 이상 폰 알림이 가지 않습니다. 위 「옛 화면 조건 가져오기」로 옮기면 여기서 보냅니다.
      </p>
    </>
  )
}

/** 현행 화면(공개 저장소 alerts_config.json)의 조건을 읽는다. 운영 사이트에는 그 파일이 올라가지 않으므로 앱키 해시가 있으면 Worker /portfolio 로 읽고,
 *  키가 없으면 같은 출처의 파일을 시도한다(로컬 개발 서버에서만 읽힌다). */
async function readLegacy(): Promise<{ rows: unknown[] } | { error: string }> {
  const h = getKeyHash()
  let why = ''
  if (h) {
    const g = await portfolioGet(h)
    if (g.ok) return { rows: g.alerts ?? [] }
    why = g.status === 401 ? '앱키가 맞지 않습니다.' : 'ecom에 연결하지 못했습니다.'
  }
  try { return { rows: (await loadRootJson<{ alerts?: unknown[] }>('alerts_config.json')).alerts ?? [] } } catch { /* 운영 사이트에는 없다 */ }
  return { error: why || '옛 화면 조건을 읽으려면 앱키로 들어와야 합니다.' }
}

/** 「현행 조건 가져오기」: 읽기 → 미리보기(가져올 N · 건너뛸 M) → 확인하면 이 기기 조건에 더한다. 현행 화면의 조건은 그대로 둔다. */
function LegacyImport({ alerts, sync, onAdd }: { alerts: AlertCond[]; sync: SyncStatus; onAdd: (a: AlertCond[]) => void }) {
  const [rows, setRows] = useState<unknown[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState<{ n: number; at: number } | null>(null)
  const pre: Imported | null = useMemo(() => (rows ? convertLegacy(rows, alerts, id => EV.get(id)?.name) : null), [rows, alerts])
  const read = async () => {
    setBusy(true); setErr(''); setDone(null)
    const r = await readLegacy()
    setBusy(false)
    if ('error' in r) setErr(r.error); else setRows(r.rows)
  }
  const confirm = () => {
    if (!pre) return
    onAdd(pre.add)
    setDone({ n: pre.add.length, at: Date.now() }); setRows(null)
  }
  const skipped = pre ? pre.total - pre.add.length : 0
  return (
    <div className="mt-3 pt-3 border-t border-line">
      {!pre && <button type="button" className={BTN2} disabled={busy} onClick={() => void read()}>{busy ? '읽는 중' : '옛 화면 조건 가져오기'}</button>}
      {pre && (
        <div className="flex flex-col gap-2" role="group" aria-label="옛 화면 조건 가져오기 미리보기">
          <p className="m-0 text-13 text-ink-1">가져올 조건 <span className="num">{pre.add.length}</span>건 · 건너뜀 <span className="num">{skipped}</span>건 <span className="text-ink-3">(읽은 <span className="num">{pre.total}</span>건)</span></p>
          <ul className="m-0 pl-4 text-13 text-ink-2">
            {pre.dup > 0 && <li>이미 있거나 겹치는 조건 {pre.dup}건은 건너뜀(52주 신고가 · 신저가는 한 알림이라 대상당 한 건)</li>}
            {pre.cross > 0 && <li>골든/데드크로스 {pre.cross}건은 사전에 없어 가져오지 않음</li>}
            {pre.other > 0 && <li>그 밖의 종류 {pre.other}건은 가져오지 않음</li>}
            {pre.over > 0 && <li>조건은 100건까지라 {pre.over}건을 못 담음</li>}
            {pre.add.some(a => a.event === 'U2') && <li>등락률 조건은 오름과 내림 모두 봅니다(옛 화면의 내림 전용은 ± 로 바뀜)</li>}
            <li>옛 화면의 조건은 그대로 남습니다</li>
          </ul>
          <div className="flex flex-wrap gap-2">
            {pre.add.length > 0 && <button type="button" className={BTN} onClick={confirm}>{pre.add.length}건 가져오기</button>}
            <button type="button" className={BTN2} onClick={() => setRows(null)}>{pre.add.length > 0 ? '취소' : '닫기'}</button>
          </div>
        </div>
      )}
      {err && <p role="alert" className="m-0 mt-2 text-13 text-warn">{err}</p>}
      {done && <p role="status" className="m-0 mt-2 text-13 text-ink-2">{savedNote(sync, done.at, `${done.n}건 가져왔습니다`)}</p>}
    </div>
  )
}

/** 갈래 한 줄: 이름 · 켜짐/관심 셈 · 켜고 끄기. 누르면 사건 낱개(이름 · 등급 · 기본 켜짐/관심 · 세기 · 등급 조정). */
function FamilyRow({ fam, prefs, save, adjust }: { fam: { id: string; name: string }; prefs: Prefs; save: (p: Prefs) => void; adjust: (e: DictEvent, p: Partial<AlertCond>) => void }) {
  const [open, setOpen] = useState(false)
  const on = prefs.settings.families[fam.id as keyof Settings['families']] !== false
  const c = familyCount(dict, fam.id, prefs.alerts)
  const evs = listEvents(dict, fam.id)
  return (
    <li className="border-b border-line last:border-b-0">
      <div className="flex items-center gap-2 py-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
          className="min-w-0 flex-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 p-0 bg-transparent border-0 text-left cursor-pointer">
          <ChevronRight size={14} aria-hidden className={`shrink-0 text-ink-3 ${open ? 'rotate-90' : ''}`} />
          <span className="text-13 font-bold text-ink-1">{fam.name}</span>
          <span className="text-13 text-ink-3">켜짐 <span className="num">{c.on}</span> · 관심 <span className="num">{c.watch}</span></span>
        </button>
        <Switch on={on} label={<span className="sr-only">{fam.name} 켜고 끄기</span>}
          onChange={v => save({ ...prefs, settings: { ...prefs.settings, families: { ...prefs.settings.families, [fam.id]: v } } })} />
      </div>
      {open && (
        <ul className={`m-0 mb-2 p-0 pl-5 list-none ${on ? '' : 'opacity-60'}`} aria-label={`${fam.name} 알림`}>
          {evs.map(e => {
            const adj = adjustOf(prefs.alerts, e.id)
            const level = adj?.level ?? e.level
            return (
              <li key={e.id} className="flex flex-col gap-2 py-2 border-t border-line">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="min-w-0 flex-1 text-13 text-ink-1 [overflow-wrap:anywhere]">{e.name}</span>
                  <LevelPill level={level} />
                  <span className="text-13 text-ink-3">{e.defaultOn.length ? '기본 켜짐' : '관심 대상만'}</span>
                </div>
                {e.strength && <SegBar label={`${e.name} 세기`} options={STRENGTH_OPTS} value={adj?.strength ?? 'big'} onChange={s => adjust(e, { strength: s })} />}
                {e.level !== 'record' && (
                  <SegBar label={`${e.name} 등급`} options={levelChoices(e.level).map(l => ({ key: l, label: LV[l] }))} value={level} onChange={l => adjust(e, { level: l })} />
                )}
              </li>
            )
          })}
        </ul>
      )}
    </li>
  )
}

/** 새 조건: 대상 → 그 대상이 가진 사건(사전) → 세기 3단(「지난 1년 N회」) 또는 값 → 등급 · 반복 · 울림 · 이름. 저장 모양 = 계약서 AlertCond. */
function NewCondition({ rows, labelOf, sync, full, onAdd }: { rows: RegRow[]; labelOf: (id: string) => string; sync: SyncStatus; full: boolean; onAdd: (a: AlertCond) => void }) {
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<{ id: string; label: string } | null>(null)
  // 상세가 주소(?id=)로 넘긴 지표: 한 번 읽고 주소에서 지운다. 사전이 늦게 와도 이름이 따라오도록 id 로 들고 있다가, 대상 칸을 고르거나 지우면 놓는다.
  const [urlId, setUrlId] = useViewParam<string>('id', '')
  const [pre, setPre] = useState(urlId)
  useEffect(() => { if (urlId) setUrlId('') }, [urlId, setUrlId])
  const target = picked ?? prefillTarget(pre, rows)
  const setTarget = (t: { id: string; label: string } | null) => { setPicked(t); setPre('') }
  const [event, setEvent] = useState('U1')
  const [dir, setDir] = useState<'up' | 'down'>('up')
  const [value, setValue] = useState('')
  const [strength, setStrength] = useState<Strength>('big')
  const [level, setLevel] = useState<Level | ''>('')
  const [repeat, setRepeat] = useState<'each' | 'once'>('each')
  const [ring, setRing] = useState(true)
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const [savedAt, setSavedAt] = useState(0)
  const [counts, setCounts] = useState<Record<string, number> | null>(null)

  const s = q.trim().toLowerCase()
  const hits = s ? rows.filter(r => [r.id, r.label, r.short, r.shortM].some(x => x?.toLowerCase().includes(s))).slice(0, 6) : []
  const raw = q.trim()
  const t = target ?? (TARGET_RE.test(raw) ? { id: raw, label: labelOf(raw) } : null)
  const stock = !!t && watchKind(t.id) === 'stock'
  const unit = t ? unitWord(t.id, rows.find(r => r.id === t.id)?.unit) : undefined     // 사전 단위 = 화면 단위(축척 지표는 scale 적용 뒤, 말은 bundle.ts unitWord) — 조건 값도 이 단위
  const evs = t ? eventsFor(dict, t.id, stock) : dict.events.filter(e => e.userValue)
  const ev = evs.find(e => e.id === event) ?? evs[0]
  const base = ev?.level ?? 'alert'
  useEffect(() => {
    setCounts(null)
    if (!t || !ev?.strength) return
    let live = true
    loadDaily(t.id).then(sr => { if (live && sr) setCounts(yearCounts(sr, dict.strengths)) }, () => {})
    return () => { live = false }
  }, [t?.id, ev?.id, ev?.strength])   // t 는 렌더마다 새 객체라 id 로만 본다

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (full) { setErr(CAP_MSG); return }
    if (!t) { setErr('대상을 고르세요. 목록에 없으면 종목 코드(예: 005930)를 그대로 넣습니다.'); return }
    if (!ev) return
    const v = Number(value)
    const a: AlertCond = { id: condId(), event: ev.id, target: t.id, repeat, ring, enabled: true }
    if (ev.id === 'U1') { if (value.trim() === '' || !Number.isFinite(v)) { setErr('값을 넣으세요.'); return } a.value = v; a.dir = dir }
    else if (ev.id === 'U2') { if (!(Math.abs(v) > 0)) { setErr('하루 등락률(%)을 넣으세요. 오름과 내림 모두 봅니다.'); return } a.value = Math.abs(v) }
    if (ev.strength && strength !== 'big') a.strength = strength
    if (level && level !== base) a.level = level
    if (name.trim()) a.name = name.trim().slice(0, 40)
    onAdd(a)
    setErr(''); setQ(''); setTarget(null); setValue(''); setName(''); setSavedAt(Date.now())
  }
  const note = savedNote(sync, savedAt)

  return (
    <Panel title="새 조건">
      <form onSubmit={submit} className="flex flex-col gap-3" aria-label="새 알림 조건">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <Field label="대상">
            <input className={INPUT} value={target ? target.label : q} placeholder="지표 이름 · 종목 코드"
              onChange={e => { setTarget(null); setQ(e.target.value) }} autoComplete="off" />
          </Field>
          <Field label="알림">
            <select className={INPUT} value={ev?.id ?? ''} onChange={e => { setEvent(e.target.value); setLevel('') }}>
              {evs.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
          </Field>
        </div>
        {!target && hits.length > 0 && (
          <ul className="m-0 p-0 list-none flex flex-wrap gap-1" aria-label="찾은 지표">
            {hits.map(r => (
              <li key={r.id} className="min-w-0"><button type="button" className={`${BTN2} max-w-full truncate`} onClick={() => setTarget({ id: r.id, label: r.short || r.label })}>{r.short || r.label}</button></li>
            ))}
          </ul>
        )}
        {ev?.id === 'U1' && (
          <div className="grid grid-cols-2 gap-2">
            <Field label="방향"><select className={INPUT} value={dir} onChange={e => setDir(e.target.value as 'up' | 'down')}><option value="up">위로 넘으면</option><option value="down">아래로 내려가면</option></select></Field>
            <Field label={unit ? `값(${unit})` : '값'}><input className={INPUT} value={value} onChange={e => setValue(e.target.value)} inputMode="decimal" /></Field>
          </div>
        )}
        {ev?.id === 'U2' && <Field label="하루 등락률(%), 오름과 내림 모두" className="sm:max-w-60"><input className={INPUT} value={value} onChange={e => setValue(e.target.value)} inputMode="decimal" placeholder="3" /></Field>}
        {ev?.strength && (
          <Row label="세기">
            <SegBar label="세기" value={strength} onChange={setStrength}
              options={STRENGTH_OPTS.map(o => ({ ...o, label: counts?.[o.key] != null ? `${o.label} · 1년 ${counts[o.key]}회` : o.label }))} />
            {counts && <p className="m-0 mt-1 text-13 text-ink-3">지난 1년 하루 등락이 그 세기를 넘은 날 수입니다.</p>}
          </Row>
        )}
        <Row label="등급"><SegBar label="등급" options={levelChoices(base).map(l => ({ key: l, label: LV[l] }))} value={(level || base) as Level} onChange={setLevel} /></Row>
        <Row label="반복">
          <SegBar label="반복" options={REPEAT_OPTS} value={repeat} onChange={setRepeat} />
          <p className="m-0 mt-1 text-13 text-ink-3">{repeatNote(ev?.id ?? '', repeat)}{repeat === 'once' ? ' 「다시 켜기」로 다시 켭니다.' : ''}</p>
        </Row>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 items-end">
          <Field label="이름(비우면 「대상 조건」)"><input className={INPUT} value={name} maxLength={40} onChange={e => setName(e.target.value)} autoComplete="off" /></Field>
          <Switch on={ring} onChange={setRing} label="폰 알림으로 받기(끄면 알림 기록에만 남음)" />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" className={BTN}>조건 저장</button>
          <span role="alert" className="text-13 text-warn">{err}</span>
          {!err && note && <span role="status" className="text-13 text-ink-2">{note}</span>}
        </div>
      </form>
    </Panel>
  )
}

// ── 채널 ───────────────────────────────────────────

const BRIEFS: { key: keyof Settings['briefings']; label: string }[] = [
  { key: 'morning', label: '아침 07:30' }, { key: 'noon', label: '점심 12:00' }, { key: 'close', label: '마감 16:30' },
  { key: 'evening', label: '저녁 확정 18:30' }, { key: 'us', label: '미국 개장 22:40' }, { key: 'weekly', label: '주간 토 09:00' },
]
const CAP_OPTS = [{ key: '5', label: '5' }, { key: '10', label: '10' }, { key: '15', label: '15' }] as const

/** 받는 곳: 받는 곳 표 · 하루 최대 · 조용한 시간 · 브리핑. 받는 곳 나누기(2026-11-06): 폰 알림 = 경보 · 주의 · 브리핑(아침 · 점심 · 마감, 판 4),
 *  알림 기록 = 전부, 카톡 = 브리핑만(마스터만 — 멤버 화면엔 카톡 칸 · 낱말이 없다). 앱키 · 받는 기기는 설정 「내 계정」. */
function Channels({ prefs, setS, member, duo }: { prefs: Prefs; setS: (k: Partial<Settings>) => void; member: boolean; duo?: boolean }) {
  const s = prefs.settings
  const quiet = s.quiet
  const setQuiet = (q: Settings['quiet']) => setS({ quiet: q })
  const routes: [string, string][] = [
    ['폰 알림', [LV.alarm, ...(s.package === 'quiet' ? [] : [LV.alert]), ...(s.package === 'many' ? [LV.notice] : []), '내 조건', '브리핑'].join(', ')],
    ['알림 기록', '모든 알림'],
    ...(member ? [] : [['카톡', '브리핑만'] as [string, string]]),
  ]
  return (
    <>
      <p className="m-0 mt-3 mb-3 text-13 text-ink-2">앱키와 받는 기기는 <Link to="/settings" className="text-ink-1">설정 › 내 계정</Link>에서 바꿉니다</p>
      <div className={duo ? 'flex flex-col gap-4' : 'grid grid-cols-1 pc:grid-cols-2 max-pc:gap-0 pc:gap-4 items-start'}>
        <Panel title="받는 곳">
          <KeyValueGrid label="받는 곳" cols={1} rows={routes.map(([k, v]) => ({ key: k, label: k, value: v }))} />
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
            <span className="text-14 text-ink-3">하루 최대</span>
            <SegBar label="하루 최대 폰 알림" options={CAP_OPTS} value={String(s.dailyCap) as '10'} onChange={v => setS({ dailyCap: Number(v) })} />
            <Field label="직접" className="w-20"><input type="number" min={1} max={50} className={INPUT} value={s.dailyCap}
              onChange={e => { const n = Math.round(Number(e.target.value)); if (n >= 1 && n <= 50) setS({ dailyCap: n }) }} /></Field>
          </div>
          <p className="mt-2 mb-0 text-13 text-ink-3">{LV.alarm}와 브리핑은 세지 않습니다. 넘으면 남은 알림을 한 통으로 묶습니다.</p>
        </Panel>
        <Panel title="조용한 시간">
          <Switch wide on={!!quiet} onChange={on => setQuiet(on ? { from: '23:00', to: '07:00' } : null)}
            label={<span className="num text-17 font-medium text-ink-1">{quiet ? `${quiet.from} ~ ${quiet.to}` : '조용한 시간 쓰기'}</span>} />
          {quiet && (
            <div className="mt-3 grid grid-cols-2 gap-2">
              <Field label="부터"><input type="time" className={INPUT} value={quiet.from} onChange={e => e.target.value && setQuiet({ ...quiet, from: e.target.value })} /></Field>
              <Field label="까지"><input type="time" className={INPUT} value={quiet.to} onChange={e => e.target.value && setQuiet({ ...quiet, to: e.target.value })} /></Field>
            </div>
          )}
          <div className="mt-3"><Switch wide on={s.quietAlarm} onChange={v => setS({ quietAlarm: v })} label={<span className="text-14 text-ink-1">{LV.alarm}는 조용한 시간에도 받기</span>} /></div>
          <p className="mt-2 mb-0 text-13 text-ink-3">한국 시각 기준입니다. 이 시간에 생긴 알림은 아침 07:30 브리핑에 넣습니다.</p>
        </Panel>
        <Panel title="브리핑">
          <table className="w-full border-collapse text-15">
            <thead><tr className="text-13 text-ink-3">
              <th scope="col" className="pb-2 text-left font-normal">시각</th>
              {!member && <th scope="col" className="pb-2 w-16 text-center font-normal">카톡</th>}
              <th scope="col" className="pb-2 w-16 text-center font-normal">폰 알림</th>
            </tr></thead>
            <tbody>
              {BRIEFS.filter(b => !member || b.key in s.briefPush).map(({ key, label }) => {
                const pk = key in s.briefPush ? (key as keyof Settings['briefPush']) : null
                const on = s.briefings[key]
                // 멤버는 카톡이 없어 폰 칸 하나가 두 값을 함께 켠다. 마스터는 카톡을 끄면 그 브리핑이 통째로 꺼진다(서버 briefing.push_on 과 같다).
                const setPush = (v: boolean) => pk && setS({ briefPush: { ...s.briefPush, [pk]: v }, ...(member && v ? { briefings: { ...s.briefings, [key]: true } } : {}) })
                return (
                  <tr key={key} className="border-t border-line">
                    <th scope="row" className="py-2 text-left font-medium text-ink-1">{label}</th>
                    {!member && <td className="py-2 text-center"><Switch on={on} onChange={v => setS({ briefings: { ...s.briefings, [key]: v } })} label={<span className="sr-only">{label} 카톡</span>} /></td>}
                    <td className="py-2 text-center">{pk
                      ? <Switch on={on && s.briefPush[pk]} disabled={!member && !on} onChange={setPush} label={<span className="sr-only">{label} 폰 알림</span>} />
                      : <span className="text-13 text-ink-3">없음</span>}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {!member && <p className="mt-2 mb-0 text-13 text-ink-3">카톡을 끄면 그 시각의 폰 알림도 오지 않습니다.</p>}
        </Panel>
      </div>
    </>
  )
}
