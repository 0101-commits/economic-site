// 홈(판 2 과제 2 — 짧은 홈, 기획서 XX2jjMrMJLggiJ9zgGUGCn). 구역 넷: 내 자산 한 줄 → 관심 5줄 → 오늘 시장(한 줄 · AI 요약 · 지표 띠 8) → 일정(오늘 바뀐 것 · 다가오는 일정).
// 옛 홈의 큰 차트 · 업종 · 거래대금 · 투자자 매매는 시장 「국내」에 이미 있어 뺐고, 분위기 · 뉴스는 시장으로, 렌즈 오늘 · 거래대금 이유는 발견으로 옮겼다.
// 금액(내 자산)은 여기서 절대 읽지 않는다 — PIN 뒤(/my)로 가는 줄만. 관심은 이 기기의 id 목록뿐(lib/watch.ts).
// 첫 화면: 이 기기에 둔 마지막 홈 묶음(24시간 안, lib/bundle.ts readHomeCache)을 먼저 그리고 새 묶음이 오면 바꿔 낀다.
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Wallet } from 'lucide-react'
import { loadHome, readHomeCache, useBundleRev, type HomeBundle } from '../lib/bundle'
import { dayLabel } from '../lib/format'
import { useWatch } from '../lib/watch'
import { useIsPc } from '../lib/useIsPc'
import { AsOfBadge, Card, DataTime, MarketLine } from '../components/ui'
import { StripCard } from '../components/panels'
import { BTN, INPUT } from '../components/personal/bits'
import Brief, { emphasize } from '../components/home/Brief'
import { ChangedList, EmptyNote, MoreLink, SchedList, ValueRows } from '../components/home/parts'
import { useItems } from '../components/Rail'
import { publicLedger, todayRows } from '../lib/alerts/v2'
import { useMe } from '../lib/personal/account'
import { kstDay } from '../lib/personal/calc'
import { loadRootJson } from '../lib/personal/data'
import { aiAsk, aiErrText } from '../lib/personal/remote'
import { getKeyHash, lastReqAt, noteReq, useSyncStatus } from '../lib/personal/sync'

const HOME_WATCH = 5   // 폰 홈 관심 줄 상한 — 나머지는 관심 탭(/watch)
const HOME_WATCH_PC = 30   // PC 는 오른쪽 칸이 왼쪽 두 구역 높이를 채우도록 더 보인다

/** 구역 제목 줄: 이름(+ 셈) · 오른쪽 「더 보기」 링크. */
function Head({ title, count, to, more, asOf }: { title: string; count?: number; to: string; more: string; asOf?: string }) {
  return (
    <span className="flex items-center gap-2">
      {title}{!!count && <span className="num text-15 font-normal text-ink-3">{count}</span>}{asOf && <AsOfBadge asOf={asOf} />}
      <MoreLink to={to} className="ml-auto font-normal">{more}</MoreLink>
    </span>
  )
}

export default function Home() {
  // 첫 화면(과제 11): 보관 값으로 먼저 그리는 동안 wait = 'get'(새 값 받는 중) · 'fail'(첫 받기 실패 — 보관 값을 그대로 둔다), 새 묶음이 오면 ''
  const [cache] = useState(readHomeCache)
  const [home, setHome] = useState<HomeBundle | null>(() => cache?.home ?? null)
  const [wait, setWait] = useState<'' | 'get' | 'fail'>(cache ? 'get' : '')
  const [err, setErr] = useState(false)
  // 묶음을 새로 받으면(lib/bundle.ts 다시 읽기) 그 자리에서 바꿔 그린다 — 질문칸의 답 · 입력을 지우지 않게 홈은 다시 만들지 않는다
  // 다시 읽기(이미 그린 홈이 있을 때)는 data.json 폴백을 타지 않고, 실패하면 옛 화면을 그대로 둔다
  const rev = useBundleRev()
  const had = useRef(false)
  useEffect(() => {
    const again = had.current
    loadHome(!again).then(h => { had.current = true; setHome(h); setErr(false); setWait('') }, () => { if (!again) { if (cache) setWait('fail'); else setErr(true) } })
  }, [rev])
  // 알림 원장(events/latest.json) — 일정 구역의 「오늘 바뀐 것」. 아직 없으면(배포 전) 일정만.
  const [ledger, setLedger] = useState<unknown>(null)
  useEffect(() => { loadRootJson<unknown>('events/latest.json').then(setLedger, () => {}) }, [])
  // 멤버에겐 공개 원장의 사용자 조건 · 묶음 행(마스터 것)을 빼고 시장 사건만(lib/alerts/v2.ts publicLedger)
  const member = useMe()?.role === 'member'
  const changed = useMemo(() => todayRows(member ? publicLedger(ledger) : ledger, kstDay()), [ledger, member])
  const watch = useWatch()
  const { linked } = useSyncStatus()
  // 관심 줄 값: 지표 = 지표 사전 · 묶음, 종목 = 묶음 행 → /quotes(오른쪽 패널 · 검색 · 관심 탭과 같은 길)
  const watchIds = watch.ids.slice(0, useIsPc() ? HOME_WATCH_PC : HOME_WATCH)
  const items = useItems(watchIds, undefined, true)

  if (err) return <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
  if (!home) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  const mk = home.market
  const brief = home.brief

  return (
    <div className="flex flex-col gap-4">
      {/* 머리: 날짜 · 장 상태 · 값 시각 */}
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="m-0 text-22 font-bold text-ink-1">홈</h1>
        {mk?.today && <span className="text-13 text-ink-2">{dayLabel(mk.today)}</span>}
        <MarketLine market={mk} />
        {wait ? <DataTime cachedAt={cache?.dataUpdated ?? cache?.home.asOf} failed={wait === 'fail'} /> : <DataTime />}
      </header>

      {/* 내 자산 — 금액은 PIN 뒤라 여기선 한 줄 길잡이만 */}
      <Card className="max-pc:pt-4 max-pc:pb-4">
        <Link to="/my" className="flex items-center gap-3 no-underline">
          <span className="size-10 shrink-0 inline-flex items-center justify-center rounded-full bg-accent-soft text-accent"><Wallet size={20} aria-hidden /></span>
          <span className="min-w-0 flex-1">
            <span className="block text-15 font-bold text-ink-1">내 자산</span>
            <span className="block text-13 text-ink-3">PIN을 넣으면 보여요</span>
          </span>
          <ChevronRight size={18} aria-hidden className="shrink-0 text-ink-3" />
        </Link>
      </Card>

      {/* PC: 왼쪽 8칸(오늘 시장 · 일정) + 오른쪽 4칸 관심(두 줄 걸침, 같은 높이로 채우고 길면 안에서 내려감). 폰은 쓴 차례대로 한 줄 */}
      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-stretch">
        {/* 관심 — 담은 순서대로 폰 5줄 · PC 12줄, 나머지는 관심 탭 */}
        <Card fill scroll className="pc:col-span-4 pc:col-start-9 pc:row-start-1 pc:row-span-2 pc:min-h-0" title={<Head title="관심" count={watch.ids.length} to="/watch" more="전체 보기" />}>
          {watchIds.length ? <ValueRows ids={watchIds} items={items} watched={watch.has} onWatch={watch.toggle} />
            : <EmptyNote title="아직 담은 종목이 없어요" action={<MoreLink to="/discover">발견에서 찾아보기</MoreLink>}>지표 · 종목의 별을 누르면 여기에 모여요</EmptyNote>}
        </Card>

        {/* 오늘 시장 — 한 줄 · AI 요약(+질문칸) · 지표 띠 8 */}
        <Card className="pc:col-span-8 pc:col-start-1" title={<Head title="오늘 시장" to="/market" more="시장 보기" />}>
          <div className="flex flex-col gap-4">
            <p className="m-0 text-15 text-ink-1">
              {!home.todayLine ? '오늘 한 줄이 아직 없습니다.' : (
                <>
                  <span className="hidden pc:inline">{emphasize(home.todayLine.pc)}</span>
                  <span className="pc:hidden">{emphasize(home.todayLine.mobile)}</span>
                </>
              )}
            </p>
            {/* AI 요약 — 질문칸은 앱키로 들어온 기기에만(Worker /ai 가 앱키 해시를 본다) */}
            {(!!brief?.lines.length || linked) && <Brief brief={brief}>{linked && <AskBox home={home} />}</Brief>}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {home.strip.map(it => (
                <StripCard key={it.id} item={it} to={`/i/${it.id}`} watched={watch.has(it.id)} onWatch={() => watch.toggle(it.id)} />
              ))}
            </div>
          </div>
        </Card>

        {/* 일정 — 오늘 바뀐 것(알림 원장) · 다가오는 일정 */}
        <Card className="pc:col-span-8 pc:col-start-1" title={<Head title="일정" to="/alerts" more="알림 기록" asOf={home.asOf} />}>
          {changed.rows.length > 0 && (
            <section aria-label="오늘 바뀐 것" className="mb-4">
              <h3 className="m-0 mb-1 text-13 font-bold text-ink-2">오늘 바뀐 것 <span className="num font-normal text-ink-3">{changed.total}</span></h3>
              <ChangedList rows={changed.rows} />
            </section>
          )}
          {changed.rows.length > 0 && <h3 className="m-0 mb-1 text-13 font-bold text-ink-2">다가오는 일정</h3>}
          {home.schedule?.length ? <SchedList rows={home.schedule} today={mk?.today} /> : <p className="m-0 text-13 text-ink-3">다가오는 일정이 없습니다.</p>}
        </Card>
      </div>
    </div>
  )
}

/** 질문에 실어 보내는 시장 값 — 홈 묶음에 있는 것만(서버는 이것만 근거로 답한다). 금액(내 자산)은 싣지 않는다. */
function snapshotOf(h: HomeBundle) {
  return {
    기준: h.asOf,
    장: h.market?.label,
    오늘한줄: h.todayLine?.pc,
    지표: h.strip.map(x => ({ 이름: x.label, 값: x.value, 변화: x.change, 등락률: x.changePct, 기준: x.asOf })),
    분위기_1주변화: h.mood?.map(x => ({ 이름: x.label, 값: x.value, 변화: x.change, 기준: x.asOf })),
    AI요약: h.brief?.lines,
    일정: h.schedule?.slice(0, 8).map(e => ({ 날짜: e.date, 이름: e.name })),
    뉴스: h.news?.slice(0, 8).map(n => n.title),
  }
}

const ASK_GAP_MS = 6_000   // /ai 는 /prefs · /portfolio 와 IP 당 분당 10회를 나눠 쓴다(lib/personal/sync.ts GAP_MS 와 같은 값)
const NOT_ADVICE = /\n?\s*※?\s*(AI 답변은 참고용이며 )?투자\s*조언이?\s*아닙니다\.?\s*$/

/** 질문칸 — 답은 그 자리에 하나(대화 기록은 남기지 않는다). 서버가 붙이는 고지는 떼고 화면 꼬리표 하나로. 실패 · 기다림 글은 답을 지우지 않는다. */
function AskBox({ home }: { home: HomeBundle }) {
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState('')
  const [note, setNote] = useState('')
  const ask = async (e: FormEvent) => {
    e.preventDefault()
    const question = q.trim(), hash = getKeyHash()
    if (!question || busy) return
    if (!hash) { setNote('이 기기에서 나간 상태입니다. 앱키로 다시 들어와 주세요.'); return }
    // 간격은 맞춤(sync.ts)의 마지막 요청 시각과 같이 센다 — 화면을 다시 열어도 남는다
    const wait = lastReqAt() + ASK_GAP_MS - Date.now()
    if (wait > 0) { setNote(`${Math.ceil(wait / 1000)}초 뒤에 다시 물어보세요.`); return }
    noteReq()
    setBusy(true)
    setNote('')
    const r = await aiAsk(hash, question, snapshotOf(home))
    setBusy(false)
    if (r.text) setAnswer(r.text.replace(NOT_ADVICE, '').trim())
    else setNote(aiErrText(r))
  }
  return (
    <form onSubmit={ask} className="mt-2 flex flex-col gap-2">
      <div className="flex gap-2">
        <input className={INPUT} value={q} onChange={e => setQ(e.target.value)} maxLength={300} enterKeyHint="send"
          placeholder="오늘 시장에 대해 묻기" aria-label="AI 에게 묻기" />
        <button type="submit" disabled={busy || !q.trim()} className={BTN}>{busy ? '묻는 중' : '묻기'}</button>
      </div>
      <div aria-live="polite" className="flex flex-col gap-1 text-13">
        {note && <p className="m-0 text-ink-2">{note}</p>}
        {answer && (
          <div>
            <p className="m-0 whitespace-pre-line text-ink-1">{answer}</p>
            <p className="m-0 mt-1 text-12 text-ink-3">참고용 · 투자 조언 아님</p>
          </div>
        )}
      </div>
    </form>
  )
}
