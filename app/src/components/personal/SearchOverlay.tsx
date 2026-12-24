// 검색 오버레이 — 기획안 v4 7장 · 판 2 과제 4(XX2jjMrMJLggiJ9zgGUGCn). 머리 돋보기(PC 검색창 · `/` 단축키 · 모바일 아이콘)가 연다.
// 결과: 지표(지표 사전 label·short·id 부분 일치) · 종목(묶음 종목 행 → 미국 대형주 한글 이름 lib/detail.ts US_KO → 상장 종목 전체
// bundles/stocks-kr.json, 차례는 lib/detail.ts stockHits) · 화면·보기(고정 목록) · 도구 + 따로 묶은 「메르 글」
// 6자리 코드나 영문 티커를 그대로 넣으면 「종목 <코드> 열기」 한 줄(목록에 없는 종목도 상세로 간다).
// (merblog.json 제목 전체 · 최신 20편 전문 — 전문에서 찾으면 일치한 곳 앞뒤 40자를 보인다).
// 입력이 비었으면(과제 4 첫 화면) 「최근 검색」 칩(검색에서 고른 것 10개, ✕ 로 지움) → 「지금 이슈」 3줄(lib/search.ts nowIssues) →
// 「거래대금 많은 종목」 밑줄 탭(국내 = 거래대금 순위 + 별, 지표 = 홈 묶음의 주요 지표) → 찾는 범위 한 줄.
// 네이버식: 덮개가 아니라 전체 화면(dialog — 아래 탭도 가린다). 뒤로 화살표 + 입력 칸 한 줄(높이 60). 줄마다 묶음의 기준 시각을 붙인다. 금액은 싣지 않는다(내 자산 자료를 읽지 않는다).
// 값 · 등락은 묶음에 값이 있는 지표 · 종목만(components/Rail.tsx useItems) — 목록에서만 찾은 종목은 시장 이름만 적는다(치는 글자마다 /quotes 를 부르지 않게).
// ↑↓ 로 행을 옮기고 Enter 로 연다. 메르 글(merblog.json, 1MB 넘음)은 두 글자 이상 칠 때 처음 받는다.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, ChevronRight, X } from 'lucide-react'
import { AsOfBadge, Pill, TopTabs } from '../ui'
import { WatchStar } from '../panels'
import { useWatch } from '../../lib/watch'
import { loadBundle, loadHome, loadNews, loadRegistry, loadStocks, type HomeBundle, type NewsBundle, type RegRow, type StripItem } from '../../lib/bundle'
import { isStockId, listedRows, searchRows, stockHits, type ListedBundle, type StockRow } from '../../lib/detail'
import { changeDir, fmtNumber, fmtPct, safeHref, shortDate } from '../../lib/format'
import { loadRootJson } from '../../lib/personal/data'
import { kstDay } from '../../lib/personal/calc'
import { dropSearchHist, pushRecent, pushSearchHist, readSearchHist, type Recent } from '../../lib/personal/store'
import { nowIssues } from '../../lib/search'
import { useItems, ValueCell } from '../Rail'
import { useIsPc } from '../../lib/useIsPc'

type Kind = '지표' | '종목' | '화면' | '글' | '도구'
/** snip = 전문에서 찾은 곳 [앞 40자, 일치, 뒤 40자] · n = 첫 화면 순위 번호(갈래 꼬리표 자리) · aside = 오른쪽 글(값 칸 자리, tone = 등락 색) */
type Hit = { kind: Kind; label: string; sub?: string; to?: string; href?: string; snip?: [string, string, string]; n?: number; aside?: string; tone?: 'up' | 'down' | 'flat'; star?: string }
type Fixed = Hit & { keys: string }

// 화면·보기 고정 목록 — 시장 자산군 7(screens/Market.tsx ASSETS) · 렌즈 모드 3(screens/Lens.tsx MODES) · 내 자산 · 알림
const SCREENS: Fixed[] = [
  ...([['kr', '국내', 'kospi 코스피 코스닥 주식'], ['global', '해외', '미국 나스닥 s&p 지수'], ['fxrate', '환율 · 금리', '환율 금리 달러 국채'],
    ['commod', '원자재', '유가 금 구리 wti'], ['macro', '거시', 'cpi 물가 gdp 고용'], ['flow', '수급', '외국인 기관 개인 순매수'], ['realestate', '부동산', '아파트 주택 전세']] as const)
    .map(([k, l, keys]): Fixed => ({ kind: '화면', label: `시장 · ${l}`, to: `/market?a=${k}`, keys: `시장 ${l} ${keys}` })),
  ...([['whatif', '만약에', '시나리오 whatif what-if'], ['chain', '사슬', '연결 고리'], ['flow', '흐름', '흐름']] as const)
    .map(([k, l, keys]): Fixed => ({ kind: '화면', label: `렌즈 · ${l}`, to: `/lens?m=${k}`, keys: `렌즈 메르 위험 ${l} ${keys}` })),
  { kind: '화면', label: '종목 찾기', to: '/discover', keys: '종목 찾기 발견 조건 신고가 거래량 순위' },
  { kind: '화면', label: '내 자산', to: '/my', keys: '내 자산 보유 포트폴리오 평가액 손익' },
  { kind: '화면', label: '알림', to: '/alerts', keys: '알림 조건 알림 기록 푸시' },
]
const TOOLS: Fixed[] = [
  { kind: '도구', label: '환율 만약에', sub:'내 자산 · 원·달러가 움직이면 총평가액은', to: '/my', keys: '환율 원·달러 달러원 whatif 만약 시나리오 fx' },
]

type Post = { title: string; url: string; date?: string; fullText?: string }
const SNIP = 40
const MARKET_KO: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥', US: '미국' }
const DIR_TEXT = { up: 'text-up', down: 'text-down', flat: 'text-ink-2' } as const

export function SearchOverlay({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [reg, setReg] = useState<RegRow[]>([])
  const [stocks, setStocks] = useState<StockRow[]>([])
  const [stockMap, setStockMap] = useState<Map<string, StockRow>>(() => new Map())
  const [home, setHome] = useState<HomeBundle | null>(null)
  const [news, setNews] = useState<NewsBundle | null>(null)
  const [posts, setPosts] = useState<Post[] | null>(null)
  const [hist, setHist] = useState<Recent[]>([])
  const [topTab, setTopTab] = useState<'kr' | 'ind'>('kr')
  const watch = useWatch()

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) { d.showModal(); setQ(''); setHist(readSearchHist()) }
    if (!open && d.open) d.close()
  }, [open])
  // PC: 전체 화면이 아니라 머리 검색 칸(PcHead 의 「/」 단추) 자리에서 아래로 내려오는 판(폭 560). 열 때 그 칸의 자리를 잰다 — 없으면 화면 위 가운데.
  const pc = useIsPc()
  const [at, setAt] = useState<{ left: number; top: number } | null>(null)
  useLayoutEffect(() => {
    if (!open || !pc) return
    const b = document.querySelector<HTMLElement>('button[aria-keyshortcuts="/"]')?.getBoundingClientRect()
    const w = Math.min(560, window.innerWidth - 32)
    setAt(b && b.width ? { left: Math.max(16, Math.min(b.left - 8, window.innerWidth - w - 16)), top: Math.max(8, b.top - 8) } : { left: (window.innerWidth - w) / 2, top: 8 })
  }, [open, pc])

  // 열 때마다: 지표 사전 · 종목(묶음 행 + 상장 종목 목록) · 첫 화면 자료(홈 묶음 · 뉴스). 묶음은 lib/bundle.ts 가 기억해 다시 받지 않는다(장중 갱신 땐 새로).
  useEffect(() => {
    if (!open) return
    let live = true
    loadRegistry().then(r => { if (live) setReg(r) }, () => {})
    Promise.all([loadStocks().catch(() => new Map<string, StockRow>()), loadBundle<ListedBundle>('stocks-kr').catch(() => null)]).then(([m, l]) => {
      if (live) { setStockMap(m); setStocks(searchRows(m, listedRows(l))) }
    })
    loadHome(false).then(h => { if (live) setHome(h) }, () => {})
    loadNews().then(n => { if (live) setNews(n) }, () => {})
    return () => { live = false }
  }, [open])

  // 메르 글(1MB 넘는 파일)은 두 글자 이상 칠 때 한 번 받는다 — 검색을 열기만 하고 닫는 일이 많다
  const s = q.trim().toLowerCase()
  const wantPosts = s.length >= 2
  useEffect(() => {
    if (!open || posts || !wantPosts) return
    loadRootJson<{ posts?: Post[] }>('merblog.json').then(m => setPosts((m.posts || []).map(p => ({ title: p.title, url: p.url, date: p.date, fullText: p.fullText }))), () => setPosts([]))
  }, [open, posts, wantPosts])

  const hits = useMemo((): Hit[] => {
    if (!s) return []
    const has = (...xs: (string | undefined)[]) => xs.some(x => x?.toLowerCase().includes(s))
    const st = stockHits(stocks, s)
    // 코드 · 티커를 그대로 넣었으면 목록에 없어도 상세로 — 영문은 같은 이름의 지표(kospi · gold)가 있으면 내지 않는다
    const code = s.toUpperCase()
    const direct = isStockId(code) && !st.some(x => x.code === code) && (/^\d/.test(code) || !reg.some(r => r.id === s || r.short?.toLowerCase() === s))
    return [
      ...reg.filter(r => has(r.label, r.short, r.shortM, r.id)).slice(0, 8).map((r): Hit => ({ kind: '지표', label: r.short || r.label, sub: r.short && r.short !== r.label ? r.label : r.id, to: `/i/${r.id}` })),
      ...st.map((x): Hit => ({ kind: '종목', label: x.short || x.name, sub: `${x.code}${x.market ? ` · ${MARKET_KO[x.market] ?? x.market}` : ''}`, to: `/i/${x.code}` })),
      ...SCREENS.filter(x => has(x.label, x.keys)),
      ...TOOLS.filter(x => has(x.label, x.keys)),
      ...(direct ? [{ kind: '종목', label: `종목 ${code} 열기`, to: `/i/${code}` } as Hit] : []),
    ]
  }, [s, reg, stocks])

  // 메르 글: 제목이나 전문에 든 글 8편까지(묶음 차례 = 최신순)
  const postHits = useMemo((): Hit[] => {
    if (!s || !posts) return []
    const out: Hit[] = []
    const raw = q.trim()
    for (const p of posts) {
      const ft = p.fullText ?? '', low = ft.toLowerCase(), at = low.indexOf(s)
      if (at < 0 && !p.title.toLowerCase().includes(s)) continue
      // 소문자로 바꾸며 길이가 달라지는 글자(İ 따위)가 있으면 그 자리는 원문 자리가 아니다 — 원문에서 다시 찾고, 없으면 강조 없이 앞 80자
      const same = low.length === ft.length, i = at < 0 || same ? at : ft.indexOf(raw), e = i + (same ? s.length : raw.length)
      out.push({
        kind: '글', label: p.title, sub: p.date ? `메르 블로그 · ${shortDate(p.date)}` : '메르 블로그', href: safeHref(p.url) ?? undefined,
        snip: at < 0 ? undefined
          : i < 0 ? [`${ft.slice(0, SNIP * 2)}${ft.length > SNIP * 2 ? '…' : ''}`, '', '']
          : [`${i > SNIP ? '…' : ''}${ft.slice(Math.max(0, i - SNIP), i)}`, ft.slice(i, e), `${ft.slice(e, e + SNIP)}${e + SNIP < ft.length ? '…' : ''}`],
      })
      if (out.length >= 8) break
    }
    return out
  }, [s, q, posts])

  // 고른 것은 「최근 본 것」(관심 탭 · 오른쪽 패널)과 「최근 검색」 칩 둘 다에 남는다
  const pick = (h: Hit) => {
    const r = { label: h.label, to: h.to ?? h.href ?? '', kind: h.kind }
    pushRecent(r); pushSearchHist(r)
    onClose()
    if (h.to) nav(h.to)
  }

  // 첫 화면(입력 전): 지금 이슈 3줄 · 거래대금 많은 종목 3줄
  const issues = useMemo(() => (!home ? [] : nowIssues({ reasons: (home as HomeBundle & { reasons?: unknown }).reasons, stocks: stockMap, strip: home.strip ?? [], reg, news, today: kstDay() })), [home, stockMap, reg, news])
  const issueHits = issues.map((x, i): Hit => ({ kind: isStockId(x.id) ? '종목' : '지표', label: x.label, sub: x.line, to: `/i/${x.id}`, n: i + 1, aside: fmtPct(x.chgPct), tone: changeDir(x.chgPct, 2) }))
  const top = home?.topAmount
  const topHits = (top?.items ?? []).filter(x => x.amount != null).slice(0, 5)
    .map((x, i): Hit => ({ kind: '종목', label: x.short || x.name, sub: x.code, to: `/i/${x.code}`, n: i + 1, aside: `${fmtNumber(x.amount! / 1e12, 2)}조`, star: x.code }))
  // 지표 탭: 홈 묶음에 이미 있는 주요 지표(새 요청 없음)
  const indHits = (home?.strip ?? []).filter(x => x.value != null).slice(0, 5)
    .map((x, i): Hit => ({ kind: '지표', label: x.short || x.label, to: `/i/${x.id}`, n: i + 1, aside: x.changePct != null ? fmtPct(x.changePct) : fmtNumber(x.value, x.decimals), tone: x.changePct != null ? changeDir(x.changePct, 2) : undefined, star: x.id }))
  const shownTop = topTab === 'kr' ? topHits : indHits
  // 방향키로 옮기는 행 = 보이는 목록 차례(검색 결과 → 메르 글, 입력이 비었으면 지금 이슈 → 거래대금). 결과가 바뀌면 첫 행(빈 입력은 고른 행 없음)
  const rows = s ? [...hits, ...postHits] : [...issueHits, ...shownTop]
  const [act, setAct] = useState(-1)
  useEffect(() => { setAct(s ? 0 : -1) }, [s])
  useEffect(() => { if (act >= 0) document.getElementById(`search-row-${act}`)?.scrollIntoView({ block: 'nearest' }) }, [act])
  // 값은 묶음에 값이 있는 지표 · 종목만 — 목록에서만 찾은 종목까지 넘기면 치는 글자마다 /quotes 를 부른다
  const priced = (id: string) => !isStockId(id) || stockMap.get(id)?.price != null
  const vals = useItems(open && s ? hits.map(h => idOf(h.to)).filter(id => id && priced(id)) : [])
  const go = (h: Hit | undefined) => { if (!h) return; if (h.href) window.open(h.href, '_blank', 'noopener'); pick(h) }

  return (
    <dialog ref={ref} onClose={onClose} aria-label="검색"
      onClick={pc ? e => { if (e.target === e.currentTarget) onClose() } : undefined}   // PC: 판 바깥(덮개)을 누르면 닫는다
      style={pc && at ? { left: at.left, top: at.top, maxHeight: `calc(100dvh - ${at.top}px - var(--h-ticker) - 16px)` } : undefined}
      className={pc
        ? 'fixed inset-auto m-0 p-0 w-[560px] max-w-[calc(100vw-32px)] h-auto overflow-y-auto rounded-card border border-ink-1/8 bg-card text-ink-1 shadow-lg backdrop:bg-ink-1/10'
        : 'm-0 p-0 border-0 w-full h-full max-w-none max-h-none bg-bg text-ink-1 backdrop:bg-ink-1/40'}>
      <div className="mx-auto max-w-[720px] px-(--pad-x) pb-6 flex flex-col gap-5 pc:px-4 pc:pb-4 pc:gap-4">
        <form role="search" onSubmit={e => { e.preventDefault(); go(rows[act]) }}
          className="h-[60px] flex items-center gap-3 pc:h-14 pc:gap-2">
          <button type="button" onClick={onClose} aria-label="검색 닫기(뒤로)" title="뒤로 (Esc)"
            className="pc:hidden size-10 -ml-2 shrink-0 inline-flex items-center justify-center border-0 bg-transparent text-ink-1 cursor-pointer"><ArrowLeft size={24} aria-hidden /></button>
          {/* 글자가 든 search 칸의 Esc 는 브라우저가 칸 비우기에 써서 창이 안 닫힌다 — 여기서 바로 닫는다 */}
          <input type="search" autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="종목, 지표, 화면 이름으로 찾기" aria-label="검색어"
            aria-activedescendant={rows[act] ? `search-row-${act}` : undefined}
            onKeyDown={e => {
              if (e.key === 'Escape') { e.preventDefault(); onClose() }
              else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && rows.length) {
                e.preventDefault()
                setAct(a => Math.max(0, Math.min(rows.length - 1, a + (e.key === 'ArrowDown' ? 1 : -1))))
              }
            }}
            className="flex-1 min-w-0 h-11 px-3 rounded-btn border-0 bg-fill text-15 text-ink-1 placeholder:text-ink-3 pc:h-10 pc:px-3.5 pc:rounded-chip" />
        </form>

        {s ? (
          hits.length || postHits.length ? (
            <>
              {hits.length > 0 && <HitList hits={hits} onPick={pick} label="검색 결과" vals={vals} act={act} />}
              {postHits.length > 0 && (
                <section>
                  <h2 className="m-0 mb-1 text-14 font-bold text-ink-3">메르 글 <span className="num text-ink-3">{postHits.length}</span></h2>
                  <HitList hits={postHits} onPick={pick} label="메르 글" vals={vals} act={act} start={hits.length} />
                </section>
              )}
            </>
          ) : (
            <p className="m-0 text-13 text-ink-3">{posts || !wantPosts ? '찾은 것이 없습니다. 종목 · 지표 이름이나 코드(예: 삼성전자, 005930, 금, 달러)로 찾아보세요.' : '찾는 중'}</p>
          )
        ) : (
          <>
            {hist.length > 0 && (
              <section>
                <h2 className="m-0 mb-2 text-14 font-bold text-ink-3">최근 검색</h2>
                <ul className="m-0 p-0 list-none flex flex-wrap gap-2">
                  {hist.map(r => (
                    <li key={r.to} className="inline-flex items-center h-(--h-chip) rounded-chip bg-band">
                      <button type="button" onClick={() => go({ kind: (r.kind as Kind) || '화면', label: r.label, ...(r.to.startsWith('/') ? { to: r.to } : { href: safeHref(r.to) ?? undefined }) })}
                        className="h-(--h-chip) pl-3.5 pr-1 border-0 bg-transparent text-15 font-medium text-ink-1 cursor-pointer whitespace-nowrap">{r.label}</button>
                      <button type="button" aria-label={`최근 검색에서 ${r.label} 지우기`} onClick={() => { dropSearchHist(r.to); setHist(readSearchHist()) }}
                        className="size-8 mr-1 inline-flex items-center justify-center border-0 bg-transparent text-ink-3 hover:text-ink-1 cursor-pointer"><X size={14} aria-hidden /></button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {issueHits.length > 0 && (
              <section>
                <h2 className="m-0 mb-1 flex items-baseline gap-2 text-14 font-bold text-ink-3">지금 이슈 <AsOfBadge asOf={home?.asOf} /></h2>
                <HitList hits={issueHits} onPick={pick} label="지금 이슈" vals={vals} act={act} />
              </section>
            )}
            {(topHits.length > 0 || indHits.length > 0) && (
              <section>
                <h2 className="m-0 mb-1 flex items-baseline gap-2 text-14 font-bold text-ink-3">거래대금 상위 종목 <AsOfBadge asOf={top?.asOf} state={top?.state} liveUntil={top?.liveUntil} /></h2>
                <TopTabs label="거래대금 상위 종목 보기" options={[{ key: 'kr', label: '국내' }, { key: 'ind', label: '지표' }] as const} value={topTab} onChange={setTopTab} />
                <HitList hits={shownTop} onPick={pick} label="거래대금 상위 종목" vals={vals} act={act} start={issueHits.length} watch={watch} />
              </section>
            )}
            <p className="m-0 text-13 text-ink-3">입력하면 상장 종목 전체와 지표에서 찾아요</p>
          </>
        )}
      </div>
    </dialog>
  )
}

/** 지표 · 종목 행의 id(/i/<id>) — 아니면 ''. */
const idOf = (to?: string) => (to?.startsWith('/i/') ? decodeURIComponent(to.slice(3)) : '')

/** 결과 한 묶음. start = 이 묶음 첫 행의 전체 차례(방향키 · aria-activedescendant 의 search-row-N), act = 지금 고른 행. */
function HitList({ hits, onPick, label, vals, act, start = 0, watch }: { hits: Hit[]; onPick: (h: Hit) => void; label: string; vals: Map<string, StripItem>; act: number; start?: number; watch?: ReturnType<typeof useWatch> }) {
  return (
    <ul aria-label={label} className="m-0 p-0 list-none">
      {hits.map((h, i) => {
        const body = (
          <>
            {h.n != null ? <span className="shrink-0 w-5 text-center num text-16 font-bold text-ink-1">{h.n}</span> : <Pill tone="o">{h.kind}</Pill>}
            <span className="flex-1 min-w-0">
              <span className="block text-17 font-medium leading-[22px] text-ink-1">{h.label}</span>
              {h.sub && <span className={`block text-13 text-ink-3 ${h.n != null ? 'truncate' : ''}`}>{h.sub}</span>}
              {h.snip && <span className="block mt-0.5 text-13 text-ink-2 [overflow-wrap:anywhere]">{h.snip[0]}<b className="text-ink-1">{h.snip[1]}</b>{h.snip[2]}</span>}
            </span>
            {h.aside ? <span className={`shrink-0 num text-17 font-medium ${h.tone ? DIR_TEXT[h.tone] : 'text-ink-2'}`}>{h.aside}</span> : <ValueCell item={vals.get(idOf(h.to))} />}
            {!(watch && h.star) && <ChevronRight size={14} aria-hidden className="shrink-0 text-ink-3" />}
          </>
        )
        const cls = 'w-full min-h-(--h-row) flex items-center gap-3 px-0 py-2 text-left no-underline bg-transparent border-0 cursor-pointer'
        return (
          <li key={`${h.kind}-${h.to ?? h.href}-${i}`} id={`search-row-${start + i}`} className={`flex items-center rounded-btn hover:bg-ink-1/4 ${start + i === act ? 'bg-ink-1/6' : ''}`}>
            {h.href
              ? <a href={h.href} target="_blank" rel="noopener noreferrer" className={cls} onClick={() => onPick(h)}>{body}</a>
              : h.to ? <button type="button" className={cls} onClick={() => onPick(h)}>{body}</button>
                : <div className="w-full flex items-center gap-3 px-0 py-2.5">{body}</div>}
            {watch && h.star && <WatchStar on={watch.has(h.star)} onToggle={() => watch.toggle(h.star!)} label={h.label} size={24} className="-mr-2" />}
          </li>
        )
      })}
    </ul>
  )
}
