// 관심 탭(판 2 과제 3, 기획서 XX2jjMrMJLggiJ9zgGUGCn). 「왜 움직였나」 AI 상자(1/2 넘김) → 그룹 칩 → 정렬 · 목록|표 · 편집 연필 → 목록 셀 → 관심 종목 뉴스.
// 화면 이름 「관심」은 위 탭이 대신한다(h1 없음, 네이버식).
// 그룹 칩 = 최근 본 · 기본(관심 전부) · 내 그룹(최대 10, lib/watch.ts useWatchGroups — /prefs 로 기기 사이 맞춤) · 자동 그룹(거래대금 상위 · 상승률 상위,
// 편집에서 보이기 · 숨기기) · 「+」. 고른 그룹 · 보기는 주소(?g= · ?v=table), 정렬 · 숨긴 자동 그룹은 이 기기(econWatchView_v1).
// 이유 한 줄 · 표 칸은 묶음에 값이 있는 종목만 — 없으면 비운다. 별을 끈 줄은 이 화면을 떠날 때까지 「기본」 자리에 남는다(잘못 눌러도 다시 켜면 된다).
import { useEffect, useMemo, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { ChevronDown, Pencil, Plus } from 'lucide-react'
import { useWatch, useWatchGroups } from '../lib/watch'
import { nameProblem, GROUP_MAX } from '../lib/watchGroups'
import { loadBundle, loadHome, loadNews, loadStocks, useBundleRev, type HomeBundle, type NewsBundle, type Stock } from '../lib/bundle'
import { isKrStock, isStockId, reasonOf, type StockRow } from '../lib/detail'
import { byMove, ownClause } from '../components/home/model'
import { KEYS, readRecent, type Recent } from '../lib/personal/store'
import { kstDay } from '../lib/personal/calc'
import { openSearch } from '../lib/search'
import { AiBox, BottomSheet, Card, CARD_LINE, CHIP, CHIP_OFF, CHIP_ON, SegBar, useSheetHold } from '../components/ui'
import { useItemSet } from '../components/Rail'
import { useIsPc } from '../lib/useIsPc'
import { EmptyNote, ValueRows } from '../components/home/parts'
import { WatchTable, type Extra } from '../components/watch/WatchTable'
import { WatchNews } from '../components/watch/WatchNews'

const RECENT_MAX = 10
const idOf = (r: Recent) => (r.to.startsWith('/i/') ? decodeURIComponent(r.to.slice(3)) : '')

type Sys = 'top' | 'up'
const SYS: { key: Sys; label: string; note: string }[] = [
  { key: 'top', label: '거래대금 상위', note: '오늘 거래대금이 많은 국내 종목 10' },
  { key: 'up', label: '상승률 상위', note: '오늘 많이 오른 국내 종목 10(ETF 빼고)' },
]
type SortKey = 'added' | 'move' | 'chgDesc' | 'chgAsc' | 'name'
const SORTS: { key: SortKey; label: string }[] = [
  { key: 'added', label: '담은 순' }, { key: 'move', label: '움직임 큰 순' }, { key: 'chgDesc', label: '등락률 높은 순' }, { key: 'chgAsc', label: '등락률 낮은 순' }, { key: 'name', label: '이름 순' },
]
// 자동 묶음: 담은 것을 종류로 나눈 칩. 두 종류 이상 담았을 때만 보인다
const AUTO = [
  { key: 'kr', label: '국내', has: (id: string) => isStockId(id) && isKrStock(id) },
  { key: 'us', label: '해외', has: (id: string) => isStockId(id) && !isKrStock(id) },
  { key: 'ind', label: '지표', has: (id: string) => !isStockId(id) },
] as const
type ViewPref = { sort: SortKey; hide: Sys[] }
function readView(): ViewPref {
  try {
    const v = JSON.parse(localStorage.getItem(KEYS.watchView) || 'null')
    return { sort: SORTS.some(s => s.key === v?.sort) ? v.sort : 'added', hide: Array.isArray(v?.hide) ? v.hide.filter((x: unknown) => x === 'top' || x === 'up') : [] }
  } catch { return { sort: 'added', hide: [] } }
}

type DomViews = {
  gainers?: { kospi?: Stock[]; kosdaq?: Stock[] }
  marketCap?: { kospi?: (Stock & { marketCap?: number })[]; kosdaq?: (Stock & { marketCap?: number })[] }
  high52?: { kospi?: Row52[]; kosdaq?: Row52[] }
  low52?: { kospi?: Row52[]; kosdaq?: Row52[] }
}
type Row52 = Stock & { marketCap?: number; high?: number; low?: number }
const both = <T,>(v?: { kospi?: T[]; kosdaq?: T[] }) => [...(v?.kospi ?? []), ...(v?.kosdaq ?? [])]

export default function Watch() {
  const watch = useWatch()
  const wg = useWatchGroups()
  const rev = useBundleRev()
  const [sp, setSp] = useSearchParams()
  const [view, setView] = useState<ViewPref>(readView)
  const saveView = (v: ViewPref) => { setView(v); try { localStorage.setItem(KEYS.watchView, JSON.stringify(v)) } catch { /* 이번 화면만 */ } }

  // 이 화면에서 본 id: 끈 것도 남기고 새로 켠 것은 뒤에 붙인다
  const [seen, setSeen] = useState(watch.ids)
  useEffect(() => { setSeen(prev => [...prev, ...watch.ids.filter(id => !prev.includes(id))]) }, [watch.ids])
  const { pathname } = useLocation()
  const [recent, setRecent] = useState<Recent[]>(readRecent)
  useEffect(() => { setRecent(readRecent()) }, [pathname])
  const recentIds = recent.map(idOf).filter(Boolean).slice(0, RECENT_MAX)

  const [home, setHome] = useState<HomeBundle | null>(null)
  const [dom, setDom] = useState<DomViews | null>(null)
  const [rows, setRows] = useState<Map<string, StockRow>>(() => new Map())
  const [news, setNews] = useState<NewsBundle | null>(null)
  useEffect(() => {
    let live = true
    loadHome(false).then(h => { if (live) setHome(h) }, () => {})
    loadBundle<{ views?: DomViews }>('market-domestic').then(b => { if (live) setDom(b.views ?? null) }, () => {})
    loadStocks().then(m => { if (live) setRows(m) }, () => {})
    loadNews().then(n => { if (live) setNews(n) }, () => {})
    return () => { live = false }
  }, [rev])

  const sysIds: Record<Sys, string[]> = {
    top: (home?.topAmount?.items ?? []).slice(0, 10).map(x => x.code),
    up: both(dom?.gainers).filter(x => !(x as Stock & { isEtf?: boolean }).isEtf && x.chgPct != null)
      .sort((a, b) => (b.chgPct ?? 0) - (a.chgPct ?? 0)).slice(0, 10).map(x => x.code),
  }
  const shownSys = SYS.filter(s => !view.hide.includes(s.key) && sysIds[s.key].length)

  const autos = AUTO.map(x => ({ ...x, ids: seen.filter(x.has), n: watch.ids.filter(x.has).length })).filter(x => x.ids.length)
  const shownAuto = autos.length > 1 ? autos : []

  // 고른 그룹(주소 ?g=): recent · all · auto:kr · auto:us · auto:ind · u:<이름> · sys:top · sys:up — 없는 그룹이면 기본
  const gRaw = sp.get('g') || 'all'
  const g = gRaw === 'recent' || gRaw === 'all' ? gRaw
    : gRaw.startsWith('u:') && wg.groups.some(x => x.name === gRaw.slice(2)) ? gRaw
      : shownAuto.some(x => `auto:${x.key}` === gRaw) ? gRaw
      : gRaw.startsWith('sys:') && shownSys.some(s => `sys:${s.key}` === gRaw) ? gRaw : 'all'
  const group = g.startsWith('u:') ? wg.groups.find(x => x.name === g.slice(2)) ?? null : null
  const table = sp.get('v') === 'table'
  const setParam = (k: string, v: string | null) => setSp(p => { const n = new URLSearchParams(p); if (v == null) n.delete(k); else n.set(k, v); return n }, { replace: true })

  const baseIds = g === 'recent' ? recentIds : g === 'all' ? seen : group ? group.ids : g.startsWith('auto:') ? shownAuto.find(x => `auto:${x.key}` === g)!.ids : g.startsWith('sys:') ? sysIds[g.slice(4) as Sys] : []
  const sugg = (home?.topAmount?.items ?? []).filter(x => !watch.has(x.code)).slice(0, 3).map(x => x.code)
  const { items, got } = useItemSet([...seen, ...recentIds, ...baseIds, ...sugg], undefined, true)

  const today = kstDay()
  const reasons = (home as (HomeBundle & { reasons?: unknown }) | null)?.reasons
  const why = (id: string) => (isStockId(id) ? ownClause(reasonOf(reasons, id, today)?.line, items.get(id)?.label) : null)

  // 순서는 값을 새로 받았을 때만 매긴다 — 실시간 값마다 줄이 자리를 바꾸지 않게(홈 내 종목과 같다)
  const baseKey = baseIds.join(',')
  const shown = useMemo(() => {
    if (view.sort === 'added' || g.startsWith('sys:')) return baseIds
    const val = (id: string) => items.get(id)?.changePct
    if (view.sort === 'move') return byMove(baseIds, val)
    const name = (id: string) => items.get(id)?.short || items.get(id)?.label || id
    return [...baseIds].sort((a, b) => {
      if (view.sort === 'name') return name(a).localeCompare(name(b), 'ko')
      const va = val(a), vb = val(b)
      if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1
      return view.sort === 'chgDesc' ? vb - va : va - vb
    })
  }, [baseKey, got, view.sort, g])

  // 「왜 움직였나」 돌림 띠 = 관심 종목 가운데 오늘 이유 줄이 있는 것
  const ticks = watch.ids.flatMap(id => { const line = why(id); return line ? [{ id, name: items.get(id)?.short || items.get(id)?.label || id, line }] : [] })

  // 표 덧값: 거래대금(묶음 종목 행) · 시가총액 · 52주 고저(국내 시장 보기 목록)
  const extra = useMemo(() => {
    const m = new Map<string, Extra>()
    for (const [code, r] of rows) if (r.amount != null) m.set(code, { amount: r.amount })
    for (const r of [...both(dom?.marketCap), ...both(dom?.high52), ...both(dom?.low52)] as Row52[]) {
      const x = m.get(r.code) ?? {}
      m.set(r.code, { ...x, cap: r.marketCap ?? x.cap, high: r.high ?? x.high, low: r.low ?? x.low })
    }
    return m
  }, [rows, dom])

  const pc = useIsPc()
  const [sheet, setSheet] = useState<'' | 'sort' | 'edit' | 'new' | 'pick'>('')
  const close = () => setSheet('')

  const whyBox = ticks.length > 0 && <WhyTicker rows={ticks} />
  return (
    <div className="flex flex-col max-pc:gap-0 pc:gap-4">
      <div className="grid grid-cols-1 pc:grid-cols-[minmax(0,1fr)_240px] min-[1100px]:grid-cols-[minmax(0,1fr)_312px] max-pc:gap-0 pc:gap-4 items-stretch">
        {whyBox && <Card top className={`pc:col-span-2 pc:p-4 ${CARD_LINE}`}>{whyBox}</Card>}
        <Card top={!whyBox} className={CARD_LINE}>
          {/* 그룹 칩 — 가로로 밀리는 한 줄 */}
          <div role="group" aria-label="관심 그룹" className="flex gap-1.5 overflow-x-auto pb-3 -mx-1 px-1 [scrollbar-width:none]">
            <Chip on={g === 'recent'} onClick={() => setParam('g', 'recent')}>최근 본</Chip>
            <Chip on={g === 'all'} onClick={() => setParam('g', null)}>기본 <span className="num">{watch.ids.length}</span></Chip>
            {shownAuto.map(x => <Chip key={x.key} on={g === `auto:${x.key}`} onClick={() => setParam('g', `auto:${x.key}`)}>{x.label} <span className="num">{x.n}</span></Chip>)}
            {wg.groups.map(x => (
              <Chip key={x.name} on={g === `u:${x.name}`} onClick={() => setParam('g', `u:${x.name}`)}>{x.name} <span className="num">{x.ids.length}</span></Chip>
            ))}
            {shownSys.map(s => <Chip key={s.key} on={g === `sys:${s.key}`} onClick={() => setParam('g', `sys:${s.key}`)}>{s.label}</Chip>)}
            {wg.groups.length < GROUP_MAX && (
              <button type="button" onClick={() => setSheet('new')} aria-label="그룹 만들기" title="그룹 만들기"
                className={`shrink-0 size-(--h-chip) pc:size-8 inline-flex items-center justify-center rounded-chip cursor-pointer ${CHIP_OFF}`}><Plus size={16} aria-hidden /></button>
            )}
          </div>

          {/* 정렬 · 보기 · 편집 */}
          <div className="flex items-center gap-2 pb-1">
            {!g.startsWith('sys:') && (
              <button type="button" onClick={() => setSheet('sort')} aria-haspopup="dialog"
                className="h-9 px-0 inline-flex items-center gap-0.5 border-0 bg-transparent text-14 text-ink-3 hover:text-ink-1 cursor-pointer">
                {SORTS.find(s => s.key === view.sort)?.label}<ChevronDown size={16} aria-hidden />
              </button>
            )}
            {group && <button type="button" onClick={() => setSheet('pick')} className="h-9 px-1 border-0 bg-transparent text-14 text-ink-3 hover:text-ink-1 cursor-pointer">종목 고르기</button>}
            <div className="ml-auto flex items-center gap-1">
              <SegBar label="보기" kind="seg" value={table ? 'table' : 'list'} onChange={k => setParam('v', k === 'table' ? 'table' : null)}
                options={[{ key: 'list', label: '목록' }, { key: 'table', label: '표' }] as const} />
              <button type="button" onClick={() => setSheet('edit')} aria-label="그룹 편집" title="그룹 편집"
                className="size-10 -mr-2 inline-flex items-center justify-center border-0 bg-transparent text-ink-1 cursor-pointer"><Pencil size={22} aria-hidden /></button>
            </div>
          </div>

          {shown.length ? (
            table ? <WatchTable ids={shown} items={items} extra={extra} />
              : <ValueRows ids={shown} items={items} watched={watch.has} onWatch={watch.toggle} />
          ) : g === 'recent' ? (
            <p className="m-0 py-6 text-13 text-ink-3 text-center">상세를 연 지표 · 종목이 여기에 남아요(이 기기에만).</p>
          ) : (
            <>
              <EmptyNote title="아직 담은 종목이 없습니다"
                action={<button type="button" onClick={() => (group ? setSheet('pick') : openSearch())}
                  className="h-11 px-5 rounded-btn border-0 bg-accent text-on-accent text-15 font-bold cursor-pointer">종목 추가</button>}>
                {group ? `관심 종목 가운데 「${group.name}」에 넣을 것을 고르거나 새로 찾아 담아요` : '지표와 종목 옆 별을 누르면 여기에 모여요'}
              </EmptyNote>
              {sugg.length > 0 && (
                <div className="pb-2">
                  <p className="m-0 text-13 font-bold text-ink-2">거래대금이 많은 종목</p>
                  <ValueRows ids={sugg} items={items} watched={id => (group ? group.ids.includes(id) : watch.has(id))}
                    onWatch={id => (group ? wg.setMember(group.name, id, true) : watch.toggle(id))} />
                </div>
              )}
            </>
          )}
        </Card>

        <Card fill scroll className={CARD_LINE} title="관심 종목 뉴스">
          <WatchNews news={news} ids={watch.ids} rows={rows} n={pc ? 12 : 3} />
        </Card>
      </div>

      <BottomSheet open={sheet === 'sort'} onClose={close} title="정렬">
        <ul className="m-0 p-0 list-none">
          {SORTS.map(s => (
            <li key={s.key}>
              <button type="button" aria-pressed={view.sort === s.key} onClick={() => { saveView({ ...view, sort: s.key }); close() }}
                className={`w-full h-12 px-1 flex items-center border-0 bg-transparent text-15 cursor-pointer text-left ${view.sort === s.key ? 'font-bold text-ink-1' : 'text-ink-2'}`}>
                {s.label}{view.sort === s.key && <span className="ml-auto text-13 text-accent">선택됨</span>}
              </button>
            </li>
          ))}
        </ul>
      </BottomSheet>

      <BottomSheet open={sheet === 'new'} onClose={close} title="그룹 만들기">
        <NameForm groups={wg.groups.map(x => x.name)} submit="만들기" onSubmit={name => { wg.add(name); setParam('g', `u:${name.trim()}`); close() }} />
      </BottomSheet>

      <BottomSheet open={sheet === 'pick'} onClose={close} title={group ? `「${group.name}」에 넣을 종목` : '종목 고르기'}>
        {group && (watch.ids.length ? (
          <ul className="m-0 p-0 list-none max-h-[50dvh] overflow-y-auto">
            {watch.ids.map(id => {
              const on = group.ids.includes(id), name = items.get(id)?.short || items.get(id)?.label || id
              return (
                <li key={id}>
                  <button type="button" aria-pressed={on} onClick={() => wg.setMember(group.name, id)}
                    className="w-full h-12 px-1 flex items-center gap-3 border-0 bg-transparent text-left cursor-pointer">
                    <span aria-hidden className={`size-5 shrink-0 rounded-full inline-flex items-center justify-center text-12 ${on ? 'bg-accent text-on-accent' : 'bg-ink-1/10'}`}>{on ? '✓' : ''}</span>
                    <span className="flex-1 min-w-0 truncate text-15 text-ink-1">{name}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        ) : <p className="m-0 text-13 text-ink-3">관심 종목이 아직 없습니다.</p>)}
        <button type="button" onClick={() => { close(); openSearch() }} className="mt-3 h-10 w-full rounded-btn border-0 bg-ink-1/6 text-13 text-ink-1 cursor-pointer">새 종목 찾아 담기</button>
      </BottomSheet>

      <BottomSheet open={sheet === 'edit'} onClose={close} title="그룹 편집">
        <EditGroups names={wg.groups.map(x => x.name)} onRename={(a, b) => { wg.rename(a, b); if (g === `u:${a}`) setParam('g', `u:${b.trim()}`) }}
          onRemove={name => { wg.remove(name); if (g === `u:${name}`) setParam('g', null) }} />
        <h3 className="m-0 mt-5 mb-1 text-15 font-bold text-ink-1">자동 그룹</h3>
        <p className="m-0 mb-2 text-13 text-ink-3">기준에 따라 자동으로 채워지는 그룹이에요. 보이거나 숨길 수 있어요.</p>
        <ul className="m-0 p-0 list-none">
          {SYS.map(s => {
            const on = !view.hide.includes(s.key)
            return (
              <li key={s.key} className="flex items-center gap-3 py-2">
                <span className="flex-1 min-w-0"><span className="block text-15 text-ink-1">{s.label}</span><span className="block text-13 text-ink-3">{s.note}</span></span>
                <button type="button" role="switch" aria-checked={on} aria-label={`${s.label} 보이기`}
                  onClick={() => saveView({ ...view, hide: on ? [...view.hide, s.key] : view.hide.filter(x => x !== s.key) })}
                  className={`h-8 px-3 rounded-chip border-0 text-13 cursor-pointer ${on ? CHIP_ON : CHIP_OFF}`}>{on ? '보임' : '숨김'}</button>
              </li>
            )
          })}
        </ul>
      </BottomSheet>
    </div>
  )
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={`shrink-0 ${CHIP} ${on ? CHIP_ON : CHIP_OFF}`}>{children}</button>
  )
}

/** 「왜 움직였나」 돌림 띠 — 5초마다 다음 종목(움직임 줄이기 설정이면 멈춤, 숨은 탭에선 안 넘김). 누르면 그 종목. */
function WhyTicker({ rows }: { rows: { id: string; name: string; line: string }[] }) {
  const [i, setI] = useState(0)
  useEffect(() => {
    if (rows.length < 2 || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
    const t = setInterval(() => { if (!document.hidden) setI(x => x + 1) }, 5000)
    return () => clearInterval(t)
  }, [rows.length])
  const r = rows[i % rows.length]
  return (
    <AiBox label="왜 움직였나" time={rows.length > 1 ? `${(i % rows.length) + 1}/${rows.length}` : undefined} to={`/i/${encodeURIComponent(r.id)}`}>
      {r.name} {r.line}
    </AiBox>
  )
}

/** 그룹 이름 입력 한 칸 — 안 되는 이름이면 까닭을 아래에(lib/watchGroups.ts nameProblem). */
function NameForm({ groups, submit, onSubmit, init = '', old }: { groups: string[]; submit: string; onSubmit: (name: string) => void; init?: string; old?: string }) {
  const [name, setName] = useState(init)
  const [tried, setTried] = useState(false)
  const why = nameProblem(groups.map(n => ({ name: n, ids: [] })), name, old)
  useSheetHold(name.trim() !== '' && name !== init)
  return (
    <form onSubmit={e => { e.preventDefault(); setTried(true); if (!why) onSubmit(name) }} className="flex flex-col gap-2">
      <div className="flex gap-2">
        <input value={name} onChange={e => setName(e.target.value)} maxLength={20} placeholder="그룹 이름(20자까지)" aria-label="그룹 이름" autoFocus
          className="flex-1 min-w-0 h-11 px-3 rounded-btn border-0 bg-ink-1/6 text-[16px] text-ink-1 placeholder:text-ink-3" />
        <button type="submit" className="h-11 px-4 rounded-btn border-0 bg-accent text-on-accent text-13 font-bold cursor-pointer">{submit}</button>
      </div>
      {tried && why && <p role="alert" className="m-0 text-13 text-warn">{why}</p>}
    </form>
  )
}

function EditGroups({ names, onRename, onRemove }: { names: string[]; onRename: (old: string, name: string) => void; onRemove: (name: string) => void }) {
  const [editing, setEditing] = useState<string | null>(null)
  if (!names.length) return <p className="m-0 text-13 text-ink-3">내 그룹이 아직 없습니다. 그룹 줄 끝의 「+」로 만들어요(최대 {GROUP_MAX}개).</p>
  return (
    <>
      <h3 className="m-0 mb-1 text-15 font-bold text-ink-1">내 그룹 <span className="num text-ink-3">{names.length}/{GROUP_MAX}</span></h3>
      <ul className="m-0 p-0 list-none">
        {names.map(n => (
          <li key={n} className="py-2">
            {editing === n
              ? <NameForm groups={names} old={n} init={n} submit="바꾸기" onSubmit={v => { onRename(n, v); setEditing(null) }} />
              : (
                <div className="flex items-center gap-2">
                  <span className="flex-1 min-w-0 truncate text-15 text-ink-1">{n}</span>
                  <button type="button" onClick={() => setEditing(n)} className="h-8 px-3 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 cursor-pointer">이름 바꾸기</button>
                  <button type="button" onClick={() => onRemove(n)} className="h-8 px-3 rounded-btn border-0 bg-ink-1/6 text-13 text-ink-2 cursor-pointer">지우기</button>
                </div>
              )}
          </li>
        ))}
      </ul>
      <p className="m-0 mt-1 text-13 text-ink-3">그룹을 지워도 관심 종목은 그대로예요.</p>
    </>
  )
}
