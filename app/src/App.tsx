// 화면 골격(판 2, 토스 짜임): PC(≥980px) 상단 네비 4(홈 · 관심 · 발견 · 시장) + 검색 · 내 자산 · 종 · 톱니 / 모바일 하단 탭 4 + 머리 검색 · 종.
// 렌즈 · 내 자산 · 알림은 탭에서 빠졌지만 주소(/lens · /my · /alerts)는 그대로다 — 북마크 · 폰 알림 링크가 깨지지 않게(기획 판 2 과제 2).
// 주소는 해시 방식(#/market?a=kr) — GitHub Pages 는 없는 경로를 index.html 로 돌려주지 않아서,
// 경로 방식이면 /next/market 을 새로 고칠 때 404 가 난다.
// 머리 아래 띠 둘(매매중단 · 새 화면 판) · 화면 단위 칸막이(오류가 나도 머리 · 탭은 남는다)도 여기.
import { useEffect, useState } from 'react'
import { HashRouter, Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { Bell, ChartCandlestick, ChevronRight, Compass, Heart, House, Moon, RotateCw, Search, Settings as Gear, Sun, SunMoon, Wallet, type LucideIcon } from 'lucide-react'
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
import { BrandLockup } from './components/Brand'
import { PinGate } from './components/PinGate'
import { MovedBanner } from './components/MovedBanner'
import { Boundary, Pill } from './components/ui'
import { AccountMenu } from './components/personal/AccountMenu'
import { SearchOverlay } from './components/personal/SearchOverlay'
import { SEARCH_EVENT } from './lib/search'
import Rail, { useRail } from './components/Rail'
import { applyUpdown, readPrefs, tidyAlerts } from './lib/personal/store'
import { loadRootJson } from './lib/personal/data'
import { hasUnseen, markSeen, readSeen } from './lib/alertsSeen'
import { legacyToHash } from './lib/legacyUrl'
import { applyTheme, useTheme, type Theme } from './lib/theme'
import { countUse, screenKey } from './lib/usage'
import { loadBundle, useBundleRev, useNewBuild, watchBundles, type Meta } from './lib/bundle'
import { haltLine, type Halt } from './lib/refresh'
import { clearNote, getKeyHash, useHasKey, useSyncStatus } from './lib/personal/sync'
import { ensureTodaySnap } from './lib/personal/snapDaily'
import { keyWasLost, useMe } from './lib/personal/account'
import { gateRedirect } from './lib/welcome'
import { publicLedger } from './lib/alerts/v2'

// 등락 색(한국식·서양식)은 테마처럼 첫 그림 전에 정한다
applyUpdown(readPrefs().settings.updown)
// 현행 화면 주소(/next/?p=market&t=commodity)로 들어오면 첫 그림 전에 해시 주소로 바꾼다 — 북마크·알림 버튼 호환
{
  const to = legacyToHash(location.search)
  if (to) history.replaceState(null, '', location.pathname + '#' + to)
}

// 탭 4(토스 · 카카오페이증권과 같은 짜임). on = 그 탭이 켜지는 다른 주소(렌즈는 발견 안에서 들어간다).
const TABS: { to: string; label: string; icon: LucideIcon; on?: string[] }[] = [
  { to: '/', label: '홈', icon: House },
  { to: '/watch', label: '관심', icon: Heart },
  { to: '/discover', label: '발견', icon: Compass, on: ['/lens'] },
  { to: '/market', label: '시장', icon: ChartCandlestick },
]

/** 검색 여는 단추. PC = 검색창 모양(`/` 단축키 안내), 모바일 = 돋보기 아이콘. 결과는 오버레이(components/personal/SearchOverlay). */
function SearchButton({ onOpen, compact }: { onOpen: () => void; compact?: boolean }) {
  if (compact) {
    return (
      <button type="button" onClick={onOpen} aria-label="검색" title="검색"
        className="size-9 inline-flex items-center justify-center rounded-btn border-0 bg-transparent text-ink-2 hover:text-ink-1 cursor-pointer">
        <Search size={20} aria-hidden />
      </button>
    )
  }
  return (
    <button type="button" onClick={onOpen} aria-label="검색 (단축키 /)"
      className="relative w-60 mr-1 h-9 pl-8 pr-3 rounded-btn border-0 bg-ink-1/6 text-15 text-ink-3 text-left cursor-pointer inline-flex items-center justify-between">
      <Search size={16} aria-hidden className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
      종목·지표 검색<kbd className="num text-12 text-ink-3 border border-line rounded-inner px-1.5">/</kbd>
    </button>
  )
}

/** 안 읽은 알림이 있다는 작은 점(아이콘 오른쪽 위). 뜻은 링크의 aria-label 이 말한다. */
function Dot({ at }: { at: string }) {
  return <span aria-hidden className={`absolute ${at} size-2 rounded-full bg-warn`} />
}

/** dot = 점의 뜻(있으면 점을 찍고 이름 뒤에 붙인다). */
function IconLink({ to, label, icon: Icon, dot }: { to: string; label: string; icon: LucideIcon; dot?: string }) {
  const name = dot ? `${label} · ${dot}` : label
  return (
    <Link to={to} aria-label={name} title={name} className="relative size-9 inline-flex items-center justify-center rounded-btn text-ink-2 hover:text-ink-1">
      <Icon size={20} aria-hidden />{dot && <Dot at="top-1.5 right-1.5" />}
    </Link>
  )
}

// 화면 모드는 PIN 없이 바꾼다(설정은 PIN 뒤라서) — 누를 때마다 기기 설정 → 밝게 → 어둡게.
const THEME_STEP: Record<Theme, { next: Theme; name: string; icon: LucideIcon }> = {
  system: { next: 'light', name: '기기 설정', icon: SunMoon },
  light: { next: 'dark', name: '밝게', icon: Sun },
  dark: { next: 'system', name: '어둡게', icon: Moon },
}
function ThemeButton() {
  const t = useTheme()
  const { next, name, icon: Icon } = THEME_STEP[t]
  const label = `화면 모드 ${name} · 누르면 ${THEME_STEP[next].name}`
  return (
    <button type="button" onClick={() => applyTheme(next)} aria-label={label} title={label}
      className="size-9 inline-flex items-center justify-center rounded-btn border-0 bg-transparent text-ink-2 hover:text-ink-1 cursor-pointer">
      <Icon size={20} aria-hidden />
    </button>
  )
}

function Shell() {
  const [search, setSearch] = useState(false)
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
  const gearDot = failed ? '일부 자료를 받지 못했어요' : undefined
  // 오른쪽 패널(components/Rail.tsx): 980 이상 아이콘 줄 48px, 1440 이상 펼치면 300px — 본문은 그만큼 오른쪽을 비운다(가로 넘침 0)
  const rail = useRail()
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
  // 입장 화면엔 머리줄 · 하단 탭 · 오른쪽 패널이 없다.
  const hasKey = useHasKey()
  // 오늘 스냅샷(한국 날짜)을 앱을 열 때 하루 한 번 — 어느 화면이든. 새 기기는 보유를 받은 뒤(holdRev)에 다시 본다. 하루에 한 번 남기면 더는 하지 않는다(snapDaily.ts).
  // note = 다른 기기에서 바꾼 내용을 받아 이 기기를 덮었을 때 화면 위 한 줄(sync.ts — 8초 뒤 저절로 닫힘)
  const { holdRev, note } = useSyncStatus()
  useEffect(() => { if (hasKey) void ensureTodaySnap() }, [hasKey, holdRev])
  const welcome = pathname === '/welcome'
  const gate = gateRedirect({ path: pathname, query, hash: hasKey, paused: me?.status === 'paused', lost: keyWasLost() })
  if (gate) return <Navigate to={gate} replace />
  return (
    <div className={`min-h-dvh ${welcome ? '' : 'pc:pr-12'} ${rail.open && !welcome ? 'min-[90rem]:pr-75' : ''}`}>
      {/* PC 상단 */}
      {!welcome && <header className="hidden pc:block bg-card">
        <div className="mx-auto max-w-[1366px] px-6 h-14 flex items-stretch gap-6">
          <Link to="/" aria-label="ECOM 홈" className="self-center inline-flex shrink-0 items-center text-brand-logo no-underline"><BrandLockup className="h-[26px] w-auto" /></Link>
          <nav aria-label="주 메뉴" className="flex gap-5">
            {TABS.map(({ to, label, icon: Icon, on }) => (
              <NavLink key={to} to={to} end={to === '/'}
                className={({ isActive }) => `inline-flex items-center gap-1.5 text-15 no-underline border-b-2 ${isActive || on?.includes(pathname) ? 'border-ink-1 text-ink-1 font-bold' : 'border-transparent text-ink-2 hover:text-ink-1'}`}>
                <Icon size={18} aria-hidden /> {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto self-center flex items-center gap-1">
            <SearchButton onOpen={() => setSearch(true)} />
            <IconLink to="/my" label="내 자산" icon={Wallet} />
            <IconLink to="/alerts" label="알림" icon={Bell} dot={unseen ? '안 읽은 알림 있음' : undefined} />
            <IconLink to="/settings" label="설정" icon={Gear} dot={gearDot} />
            <ThemeButton />
            <AccountMenu />
          </div>
        </div>
      </header>}

      {/* 모바일 상단: 이름 + 검색 · 내 자산 · 종(알림 — 안 읽음 점) · 톱니 · 화면 모드 · 계정. 테두리 없이 흰 띠(토스). 368px 아래는 화면 모드를 빼 한 줄에 둔다(설정에도 있다) */}
      {!welcome && <header className="pc:hidden bg-card px-4 h-12 flex items-center gap-1">
        <Link to="/" aria-label="ECOM 홈" className="mr-auto pl-2 inline-flex shrink-0 items-center text-brand-logo no-underline"><BrandLockup className="h-[26px] w-auto" /></Link>
        <SearchButton compact onOpen={() => setSearch(true)} />
        <IconLink to="/my" label="내 자산" icon={Wallet} />
        <IconLink to="/alerts" label="알림" icon={Bell} dot={unseen ? '안 읽은 알림 있음' : undefined} />
        <IconLink to="/settings" label="설정" icon={Gear} dot={gearDot} />
        <span className="inline-flex max-[23rem]:hidden"><ThemeButton /></span>
        <AccountMenu />
      </header>}

      <MovedBanner />

      {/* 매매중단 배너 —지금 발동 중인 서킷브레이커 · 사이드카(알림의 같은 사건). 누르면 국내 매매중단 패널 */}
      {halt && !welcome && (
        <Link to="/market?a=kr&v=halts&m=all" className="block bg-card border-b border-line no-underline">
          <span className="mx-auto max-w-[1366px] pc:px-6 px-4 py-2 flex items-center gap-2 text-13 text-ink-1">
            <Pill tone="x">매매중단</Pill><span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{halt}</span><ChevronRight size={16} aria-hidden className="shrink-0 text-ink-3" />
          </span>
        </Link>
      )}

      {note && !welcome && (
        <div className="bg-card border-b border-line">
          <div role="status" className="mx-auto max-w-[1366px] pc:px-6 px-4 py-2 flex flex-wrap items-center gap-2 text-13 text-ink-1">
            <RotateCw size={16} aria-hidden className="shrink-0 text-ink-3" />
            <span className="min-w-0 flex-1">{note}</span>
            <button type="button" onClick={clearNote} className="h-8 px-3 rounded-btn text-13 border-0 bg-ink-1/6 text-ink-2 hover:text-ink-1 cursor-pointer">닫기</button>
          </div>
        </div>
      )}

      {newBuild && newBuild !== shut && (
        <div className="bg-card border-b border-line">
          <div role="status" className="mx-auto max-w-[1366px] pc:px-6 px-4 py-2 flex flex-wrap items-center gap-2 text-13 text-ink-1">
            <RotateCw size={16} aria-hidden className="shrink-0 text-ink-3" />
            <span className="min-w-0 flex-1">새 화면이 나왔습니다</span>
            <button type="button" onClick={() => location.reload()} className="h-8 px-3 rounded-btn text-13 font-bold bg-accent text-on-accent border border-accent cursor-pointer">새로고침</button>
            <button type="button" onClick={() => setShut(newBuild)} className="h-8 px-3 rounded-btn text-13 border-0 bg-ink-1/6 text-ink-2 hover:text-ink-1 cursor-pointer">닫기</button>
          </div>
        </div>
      )}

      <main className={welcome ? undefined : 'mx-auto max-w-[1366px] px-6 py-4 pb-24 pc:pb-8'}>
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

      {!welcome && <SearchOverlay open={search} onClose={() => setSearch(false)} />}
      {!welcome && <Rail />}

      {/* 모바일 하단 탭 4 — 고른 칸만 진한 글 · 굵게 · 아이콘 선 굵게(채우면 나침반이 검은 원이 된다) */}
      {!welcome && <nav aria-label="주 메뉴" className="pc:hidden fixed bottom-0 inset-x-0 z-20 bg-card border-t border-line grid grid-cols-4 pb-[env(safe-area-inset-bottom)]">
        {TABS.map(({ to, label, icon: Icon, on }) => (
          <NavLink key={to} to={to} end={to === '/'}
            className={({ isActive }) => `h-14 flex flex-col items-center justify-center gap-1 no-underline ${isActive || on?.includes(pathname) ? 'text-ink-1 font-bold [&_svg]:stroke-[2.6]' : 'text-ink-3'}`}>
            <Icon size={21} aria-hidden />
            <span className="text-10 leading-none">{label}</span>
          </NavLink>
        ))}
      </nav>}
    </div>
  )
}

export default function App() {
  return <HashRouter><Shell /></HashRouter>
}
