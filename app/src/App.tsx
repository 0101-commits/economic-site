// 화면 골격(네이버 짜임, 기획 판 1 2-3 · 2-5 — components/shell/*):
//   폰 = 앱 바 56(로고 · 종목 검색 · 메뉴) + 시장 탭 40(국내 · 해외 · 지표 · 뉴스 · 일정 · 렌즈 — 시장 화면에서만) / 아래 탭 68(홈 · 관심 · 시장 · 알림 · 내 자산) + 메뉴 시트(설정).
//   PC(≥980px) = 머리 65(로고 · 검색 칸 · 화면 모드 · 계정) + 메뉴 줄 52(주 메뉴 5 · 시장 탭 6 · 장 상태) + 오른쪽 레일 56 + 아래 지수 띠 34.
// 주소는 바꾸지 않았다 — 어느 주소가 어느 탭을 켜는지는 lib/nav.ts 한 곳(북마크 · 폰 알림 링크가 깨지지 않게).
// 주소는 해시 방식(#/market?a=kr) — GitHub Pages 는 없는 경로를 index.html 로 돌려주지 않아서,
// 경로 방식이면 /next/market 을 새로 고칠 때 404 가 난다.
// 머리 아래 띠 둘(매매중단 · 새 화면 판) · 화면 단위 칸막이(오류가 나도 머리 · 탭은 남는다)도 여기.
import { useEffect, useRef, useState } from 'react'
import { HashRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { ChevronRight, RotateCw } from 'lucide-react'
import Home from './screens/Home'
import Watch from './screens/Watch'
import Discover from './screens/Discover'
import Market from './screens/Market'
import Lens from './screens/Lens'
import My from './screens/My'
import Alerts from './screens/Alerts'
import Detail from './screens/Detail'
import Settings from './screens/Settings'
import Welcome from './screens/Welcome'
import Members from './screens/Members'
import { PinGate } from './components/PinGate'
import { MovedBanner } from './components/MovedBanner'
import { Boundary, Pill } from './components/ui'
import { SearchOverlay } from './components/personal/SearchOverlay'
import { SEARCH_EVENT } from './lib/search'
import Rail, { railPinned, useRail } from './components/Rail'
import { applyUpdown, readPrefs, tidyAlerts } from './lib/personal/store'
import { loadRootJson } from './lib/personal/data'
import { hasUnseen, markSeen, readSeen } from './lib/alertsSeen'
import { legacyToHash } from './lib/legacyUrl'
import { countUse, screenKey } from './lib/usage'
import { loadBundle, loadHome, useBundleRev, useNewBuild, watchBundles, type HomeBundle, type Meta } from './lib/bundle'
import { haltLine, type Halt } from './lib/refresh'
import { clearNote, getKeyHash, useHasKey, useSyncStatus } from './lib/personal/sync'
import { ensureTodaySnap } from './lib/personal/snapDaily'
import { keyWasLost, useMe } from './lib/personal/account'
import { gateRedirect } from './lib/welcome'
import { publicLedger } from './lib/alerts/v2'
import { showTopTabs } from './lib/nav'
import { useIsPc } from './lib/useIsPc'
import { AppBar } from './components/shell/AppBar'
import { useHeadHide } from './components/shell/useHeadHide'
import { TopTabBar } from './components/shell/TopTabBar'
import { BottomNav } from './components/shell/BottomNav'
import { MenuSheet } from './components/shell/MenuSheet'
import { PcHead } from './components/shell/PcHead'
import { PcTicker } from './components/shell/PcTicker'

// 등락 색(한국식·서양식)은 테마처럼 첫 그림 전에 정한다
applyUpdown(readPrefs().settings.updown)
// 현행 화면 주소(/next/?p=market&t=commodity)로 들어오면 첫 그림 전에 해시 주소로 바꾼다 — 북마크·알림 버튼 호환
{
  const to = legacyToHash(location.search)
  if (to) history.replaceState(null, '', location.pathname + '#' + to)
}

function Shell() {
  const [search, setSearch] = useState(false)
  const [menu, setMenu] = useState(false)
  // 안 읽음 점: 원장 최신판(events/latest.json)을 열 때 한 번 받아 마지막으로 알림 화면을 연 때와 견준다.
  // 아직 배포 전이거나 못 받으면 점 없이 조용히 넘어간다. 알림 화면에 들어가면 그때를 「본 때」로 적는다.
  const { pathname, search: query } = useLocation()
  // 사용 기록(이 기기 · 횟수만): 화면을 열 때마다 한 번 — 시장은 자산군을 바꿀 때도(lib/usage.ts screenKey)
  const screen = screenKey(pathname, query)
  useEffect(() => { countUse('screens', screen) }, [screen])
  const [rows, setRows] = useState<unknown>(null)
  const [seen, setSeen] = useState(readSeen)
  // 알림 자동 정리(housekeeping.ts)도 여기서 한 번 — 90일 자동 강등은 앱키 없는 기기만 여기서, 앱키로 들어온 기기는 sync.ts 가 Worker 답을 받은 뒤 본다
  useEffect(() => {
    const linked = getKeyHash() != null
    loadRootJson<unknown>('events/latest.json').then(r => { setRows(r); tidyAlerts(r, linked) }, () => tidyAlerts([], linked))
  }, [])
  useEffect(() => { if (pathname === '/alerts') setSeen(markSeen()) }, [pathname])
  useEffect(() => { setMenu(false) }, [pathname])
  const me = useMe()
  // 멤버의 안 읽음 점은 시장 사건만으로(공개 원장의 사용자 조건 · 묶음 행은 마스터 것 — lib/alerts/v2.ts publicLedger)
  const unseen = hasUnseen(me?.role === 'member' ? publicLedger(rows) : rows, seen)
  // 묶음 다시 읽기(lib/bundle.ts — meta nextAt = 칸 + 90초, 보이는 동안 국내 장중 1분 · 그 밖 5분). 새 묶음이 오면 rev 가 오르고, 홈 · 시장 · 지표 상세 · 내 자산은
  // 묶음을 읽는 곳이 rev 를 보고 그 자리에서 다시 읽는다(화면을 다시 만들지 않아 입력 · 열린 시트가 남는다). 렌즈 · 알림 · 설정은 그대로다.
  useEffect(() => watchBundles(), [])
  const rev = useBundleRev()
  // 머리 아래 매매중단 배너 · 톱니의 자료 실패 점 — 묶음이 바뀔 때마다 다시 본다
  const [halts, setHalts] = useState<Halt[]>([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    loadBundle<Meta>('meta').then(m => { setHalts(m.haltsActive ?? []); setFailed(!!m.health?.summary?.failed) }, () => {})
  }, [rev])
  // PC 메뉴 줄 장 상태 · 아래 지수 띠 = 홈 묶음(화면들이 같은 묶음을 읽으므로 받기는 한 번 — lib/bundle.ts 보관)
  const [home, setHome] = useState<HomeBundle | null>(null)
  useEffect(() => { loadHome(false).then(setHome, () => {}) }, [rev])
  // 배너는 그릴 때 시각으로 판정한다 — 다음 재개 시각에 한 번 다시 그려 풀린 중단을 내린다(재개가 여럿이면 차례로)
  const [haltTick, setHaltTick] = useState(0)
  useEffect(() => {
    const now = Date.now()
    const next = Math.min(...halts.map(h => (h.resumeAt ? Date.parse(h.resumeAt) : NaN)).filter(t => t > now))
    if (!Number.isFinite(next)) return
    const id = setTimeout(() => setHaltTick(n => n + 1), next - now + 1000)
    return () => clearTimeout(id)
  }, [halts, haltTick])
  const halt = haltLine(halts, Date.now())
  // 새 화면 판(과제 9): 사이트에 다른 판이 올라 있으면 띠. 누를 때만 새로고침하고, 닫으면 그 판 동안은 다시 띄우지 않는다.
  const newBuild = useNewBuild()
  const [shut, setShut] = useState('')
  const gearDot = failed ? '일부 자료를 받지 못했습니다' : undefined
  const alertDot = unseen ? '안 읽은 알림 있음' : undefined
  // 오른쪽 레일(components/Rail.tsx): 980 이상 56px 줄, 1440 이상 펼치면 패널 300px 더 — 본문은 그만큼 오른쪽을 비운다(가로 넘침 0)
  const rail = useRail()
  // 폰에서 머리가 두 줄인 화면은 아래로 내리는 동안 로고 줄을 숨긴다(위로 조금 올리면 다시 보인다)
  useHeadHide(!useIsPc() && showTopTabs(pathname), pathname)
  // `/` = 검색 열기(입력 칸에서 치는 / 는 그대로 둔다)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || t?.closest('input, textarea, select, [contenteditable="true"]')) return
      e.preventDefault()
      setSearch(true)
    }
    const onOpen = () => setSearch(true)
    window.addEventListener('keydown', onKey)
    window.addEventListener(SEARCH_EVENT, onOpen)
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener(SEARCH_EVENT, onOpen) }
  }, [])
  // 입장 관문(lib/welcome.ts gateRedirect): 키 없는 기기는 입장 화면부터(주소를 그대로 next 로 넘겨 들어간 뒤 돌아온다).
  // 401 로 끊겼으면 why=lost, 멈춘 사람이면 why=paused — 키 해시 · me 가 바뀌는 순간 다시 그려 바로 보낸다(다음 이동을 기다리지 않는다).
  // 이 화면에서 로그아웃했으면(had) 보던 곳을 이어 주지 않는다. 입장 화면엔 머리줄 · 하단 탭 · 오른쪽 패널이 없다.
  const hasKey = useHasKey()
  // 오늘 스냅샷(한국 날짜)을 앱을 열 때 하루 한 번 — 어느 화면이든. 새 기기는 보유를 받은 뒤(holdRev)에 다시 본다. 하루에 한 번 남기면 더는 하지 않는다(snapDaily.ts).
  // note = 다른 기기에서 바꾼 내용을 받아 이 기기를 덮었을 때 화면 위 한 줄(sync.ts — 8초 뒤 저절로 닫힘)
  const { holdRev, note } = useSyncStatus()
  useEffect(() => { if (hasKey) void ensureTodaySnap() }, [hasKey, holdRev])
  const welcome = pathname === '/welcome'
  const had = useRef(false)
  had.current ||= hasKey
  const gate = gateRedirect({ path: pathname, query, hash: hasKey, paused: me?.status === 'paused', lost: keyWasLost(), had: had.current })
  if (gate) return <Navigate to={gate} replace />
  return (
    <div className={`min-h-dvh ${welcome ? '' : 'pc:pr-(--w-rail)'} ${rail.open && railPinned(pathname) ? 'min-[90rem]:pr-[calc(var(--w-rail)+300px)]' : ''}`}>
      {/* 폰 머리: 앱 바 + (시장 화면이면) 위 탭 바. 화면 위에 붙어 있다 */}
      {!welcome && (
        <header className="pc:hidden sticky top-[calc(var(--sticky-top)-var(--h-appbar)-var(--h-toptab))] z-20 bg-card motion-safe:transition-[top] motion-safe:duration-200">
          <AppBar menuOpen={menu} onMenu={() => setMenu(true)} dot={gearDot} />
          {showTopTabs(pathname) && <TopTabBar />}
        </header>
      )}
      {!welcome && <PcHead market={home?.market} />}

      <MovedBanner />

      {/* 매매중단 배너 —지금 발동 중인 서킷브레이커 · 사이드카(알림의 같은 사건). 누르면 국내 매매중단 패널 */}
      {halt && !welcome && (
        <Link to="/market?a=kr&v=halts&m=all" className="block bg-accent-soft border-b border-line no-underline pc:bg-warn/10">
          <span className="mx-auto max-w-[1366px] px-(--pad-x) pc:px-6 py-2 flex items-center gap-2 text-13 text-ink-1 pc:text-warn">
            <Pill tone="x">매매 중단</Pill><span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{halt}</span><ChevronRight size={16} aria-hidden className="shrink-0 text-ink-3" />
          </span>
        </Link>
      )}

      {note && !welcome && (
        <div className="bg-card border-b border-line">
          <div role="status" className="mx-auto max-w-[1366px] px-(--pad-x) pc:px-6 py-2 flex flex-wrap items-center gap-2 text-13 text-ink-1">
            <RotateCw size={16} aria-hidden className="shrink-0 text-ink-3" />
            <span className="min-w-0 flex-1">{note}</span>
            <button type="button" onClick={clearNote} className="h-8 px-3 rounded-btn text-13 border-0 bg-ink-1/6 text-ink-2 hover:text-ink-1 cursor-pointer">닫기</button>
          </div>
        </div>
      )}

      {newBuild && newBuild !== shut && (
        <div className="bg-card border-b border-line">
          <div role="status" className="mx-auto max-w-[1366px] px-(--pad-x) pc:px-6 py-2 flex flex-wrap items-center gap-2 text-13 text-ink-1">
            <RotateCw size={16} aria-hidden className="shrink-0 text-ink-3" />
            <span className="min-w-0 flex-1">새 버전이 나왔습니다</span>
            <button type="button" onClick={() => location.reload()} className="h-8 px-3 rounded-btn text-13 font-bold bg-accent text-on-accent border border-accent cursor-pointer">새로고침</button>
            <button type="button" onClick={() => setShut(newBuild)} className="h-8 px-3 rounded-btn text-13 border-0 bg-ink-1/6 text-ink-2 hover:text-ink-1 cursor-pointer">닫기</button>
          </div>
        </div>
      )}

      <main className={welcome ? undefined : 'mx-auto max-w-[1366px] px-(--pad-x) pt-4 pb-24 pc:px-6 pc:pb-8 pc:min-h-[calc(100dvh-var(--sticky-top)-var(--h-ticker))]'}>
        {/* 화면 단위 칸막이 — 한 화면이 그리다 오류를 내도 머리 · 탭은 남는다. 다른 화면으로 가면 풀린다 */}
        <Boundary screen where={screen} resetKey={`${pathname}:${rev}`}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/watch" element={<Watch />} />
            <Route path="/discover" element={<Discover />} />
            <Route path="/market" element={<Market />} />
            <Route path="/lens" element={<Lens />} />
            <Route path="/my" element={<My />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/i/:id" element={<Detail />} />
            <Route path="/welcome" element={<Welcome />} />
            <Route path="/settings" element={<PinGate><Settings /></PinGate>} />
            <Route path="/members" element={<PinGate><Members /></PinGate>} />
            <Route path="*" element={<p className="text-15 text-ink-2">없는 화면입니다. <Link to="/">홈으로</Link></p>} />
          </Routes>
        </Boundary>
      </main>

      {!welcome && home && <PcTicker items={home.strip} />}
      {!welcome && <SearchOverlay open={search} onClose={() => setSearch(false)} />}
      {!welcome && <Rail dots={{ alerts: alertDot, settings: gearDot }} />}
      {!welcome && <BottomNav dots={{ alerts: alertDot }} />}
      {!welcome && <MenuSheet open={menu} onClose={() => setMenu(false)} dot={gearDot} />}
    </div>
  )
}

export default function App() {
  return <HashRouter><Shell /></HashRouter>
}
