// 홈. 폰 = 작은 지수 카드 띠 → 내 종목(움직임 큰 순 · 이유 한 줄) → AI 요약(누르면 질문 칸) → 다음 일정(24시간) → 거래대금 상위로 가는 줄.
// 「홈」 머리 · 장 상태 알약 · 내 자산 줄 카드 · 「오늘 시장」 카드는 없앴다 — 장 상태는 지수 카드 아래 시각 · 「실시간」 점이 말한다. 내 자산은 칩으로 /my 로(PIN 그대로).
// 금액(내 자산)은 여기서 절대 읽지 않는다 — PIN 뒤(/my)로 가는 칩만. 관심은 이 기기의 id 목록뿐(lib/watch.ts).
// 첫 화면: 이 기기에 둔 마지막 홈 묶음(24시간 안, lib/bundle.ts readHomeCache)을 먼저 그리고 새 묶음이 오면 바꿔 낀다.
// PC(네이버 판 p01): 왼쪽 큰 칸(지수 카드 5 · 고른 지수 선 차트 · 투자자 매매 → AI 요약 · 묻기 → 거래대금 상위 표) + 오른쪽 칸(관심 · 다음 일정 · 내 자산 들어가기).
// PC 큰 차트는 홈 묶음만 쓴다: 코스피 = kospiChart(1주 · 3달 · 1년), 나머지 지수 = 띠의 최근 7거래일(1주). 고른 지수 · 기간은 순간 고르기라 주소에 싣지 않는다.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Wallet } from 'lucide-react'
import { loadHome, readHomeCache, useBundleRev, type HomeBundle } from '../lib/bundle'
import { changeDir, fmtNumber, mdHm, PERIODS, type PeriodKey } from '../lib/format'
import { useWatch } from '../lib/watch'
import { useIsPc } from '../lib/useIsPc'
import { Card, CARD_LINE, CHIP, CHIP_OFF, CHIP_ON, DataTime } from '../components/ui'
import { StripCard } from '../components/panels'
import { LineChart } from '../components/charts'
import { DIR_TEXT, periodsOf } from '../components/market/parts'
import Brief from '../components/home/Brief'
import { AskBar, EmptyNote, MoreLink, ValueRows } from '../components/home/parts'
import RankList from '../components/market/Rank'
import { SchedCells, WideLink } from '../components/market/SchedTab'
import { useItemSet } from '../components/Rail'
import { byMove, nextSched, ownClause } from '../components/home/model'
import { isStockId, reasonOf } from '../lib/detail'
import { NewsFeed } from '../components/news/NewsFeed'
import { kstDay } from '../lib/personal/calc'
import { readRecent } from '../lib/personal/store'
import { aiAsk, aiErrText } from '../lib/personal/remote'
import { getKeyHash, lastReqAt, noteReq, useSyncStatus } from '../lib/personal/sync'

const HOME_WATCH = 5   // 폰 홈 내 종목 줄 상한 — 나머지는 관심 탭(/watch)
const HOME_WATCH_PC = 8   // PC 왼쪽 칸 내 종목 줄 상한 — 나머지는 「전체」(/watch)
const HOME_NEWS_PC = 6   // PC 오른쪽 칸 뉴스 줄
const PC_STRIP = ['kospi', 'kosdaq', 'usdkrw', 'sp500', 'nasdaq']   // PC 지수 카드 5(p01)
const MINE = [{ key: 'watch', label: '관심' }, { key: 'recent', label: '최근 본' }] as const
type Mine = typeof MINE[number]['key']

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
  const watch = useWatch()
  const { linked } = useSyncStatus()
  // 내 종목: 관심 · 최근 본 중 하나(칩). 값은 지표 = 지표 사전 · 묶음, 종목 = 묶음 행 → /quotes(오른쪽 패널 · 검색 · 관심 탭과 같은 길)
  const [mine, setMine] = useState<Mine>('watch')
  const pc = useIsPc()
  const recent = useMemo(() => (mine === 'recent' ? readRecent().map(r => decodeURIComponent(r.to.replace(/^\/i\//, ''))) : []), [mine])
  // 관심은 움직임 큰 순(전체 개편 결정 3)이라 담은 것 모두의 값을 받는다. 최근 본은 본 순서 그대로라 보일 만큼만.
  // 순서는 값을 새로 받았을 때만 매긴다 — 실시간 값마다 줄이 자리를 바꾸면 누르려던 종목이 달라진다. 다른 목록의 값으로는 매기지 않는다.
  const rowMax = pc ? HOME_WATCH_PC : HOME_WATCH
  const askIds = [...new Set(mine === 'watch' ? watch.ids : recent.slice(0, rowMax))]
  const askKey = askIds.join(',')
  const { items, got, gotKey } = useItemSet(askIds, undefined, true)
  const order = useMemo(() => (mine === 'watch' && gotKey === askKey ? byMove(askIds, id => items.get(id)?.changePct) : askIds), [mine, askKey, got, gotKey])
  const mineIds = order.slice(0, rowMax)
  // PC 큰 차트: 고른 지수 · 기간(순간 고르기)
  const [pick, setPick] = useState('kospi')
  const [per, setPer] = useState<PeriodKey>('3m')

  if (err) return <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
  if (!home) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  const brief = home.brief
  // 오늘 모은 이유가 있는 종목만 둘째 줄에 이유 한 줄(없으면 코드 · 기준 시각 그대로)
  const today = kstDay(), reasons = (home as { reasons?: unknown }).reasons
  const whySub = (id: string) => {
    const why = isStockId(id) ? ownClause(reasonOf(reasons, id, today)?.line, items.get(id)?.label) : null
    return why ? <span className="min-w-0 line-clamp-1 pc:line-clamp-2 [overflow-wrap:anywhere]">{why}</span> : null
  }
  const sched = nextSched(home.schedule, Date.now())
  const schedTitle = <>다음 일정{sched.soon && <span className="ml-1.5 text-13 font-normal text-ink-3">24시간</span>}</>
  const topAt = home.topAmount?.asOf ? mdHm(home.topAmount.asOf).split(' ')[1] : ''

  if (pc) {
    const cards = PC_STRIP.map(id => home.strip.find(x => x.id === id)).filter((x): x is HomeBundle['strip'][number] => !!x)
    const strip5 = cards.length ? cards : home.strip.slice(0, 5)
    const sel = strip5.find(x => x.id === pick) ?? strip5[0]
    const periods = sel?.id === 'kospi' && home.kospiChart ? home.kospiChart : sel ? periodsOf(sel, []) : {}
    const avail = PERIODS.filter(o => (periods[o.key]?.length ?? 0) >= 2)
    const shown = avail.find(o => o.key === per) ?? avail.find(o => o.key === '3m') ?? avail[avail.length - 1]
    // 투자자 매매(홈 묶음에 있는 값만): 코스피 외국인 · 기관 · 개인 + V-KOSPI(분위기) + 거래대금 상위 20 합
    const inv = home.investors
    const word = inv?.unit === '억원' ? '억' : inv?.unit ?? ''
    const flow = (x: number | null | undefined) => (x == null ? '—' : `${x > 0 ? '+' : ''}${fmtNumber(x, 0)}${word}`)
    const vk = home.mood?.find(x => x.id === 'vkospi')
    const top = home.topAmount?.items?.slice(0, 20) ?? []
    const topSum = top.reduce((a, x) => a + (x.amount ?? 0), 0)
    const facts: [string, string, string][] = [
      ...(inv?.today ? ([['외국인', inv.today.foreign], ['기관', inv.today.inst], ['개인', inv.today.retail]] as const).map(([k, x]): [string, string, string] => [k, flow(x), DIR_TEXT[changeDir(x)]]) : []),
      ...(vk?.value != null ? [['V-KOSPI', fmtNumber(vk.value, vk.decimals), 'text-ink-1'] as [string, string, string]] : []),
      ...(topSum > 0 ? [[`거래대금 상위 ${top.length}`, `${fmtNumber(topSum / 1e12, 1)}조`, 'text-ink-1'] as [string, string, string]] : []),
    ]
    return (
      <div className="grid grid-cols-[minmax(0,1fr)_280px] grid-rows-[auto_1fr] gap-4 min-[1360px]:grid-cols-[288px_minmax(0,1fr)_288px] min-[1360px]:grid-rows-1 items-start">
        {/* 왼쪽 칸(좁은 PC 는 오른쪽 위): 내 종목 · 내 자산 들어가기(PIN 은 /my 가 묻는다) */}
        <aside aria-label="내 종목" className="min-w-0 col-start-2 row-start-1 min-[1360px]:col-start-1 flex flex-col gap-4">
          <Card className={CARD_LINE} title={<>내 종목{!!watch.ids.length && <span className="ml-1.5 num text-15 font-normal text-ink-3">{watch.ids.length}</span>}</>} more={{ to: '/watch', label: '전체' }}>
            {mineIds.length ? <ValueRows ids={mineIds} items={items} sub={whySub} />
              : <EmptyNote title="아직 담은 종목이 없습니다" action={<MoreLink to="/discover">종목 찾기</MoreLink>}>지표와 종목의 별을 누르면 여기에 모입니다</EmptyNote>}
          </Card>
          <Link to="/my" className="flex items-center gap-3 p-4 rounded-inner bg-card border border-ink-1/8 no-underline text-ink-1 hover:bg-fill">
            <Wallet size={20} aria-hidden className="shrink-0" />
            <span className="min-w-0 flex-1">
              <span className="block text-15 font-bold">내 자산</span>
              <span className="block text-12 text-ink-3">PIN을 넣으면 보입니다</span>
            </span>
            <ChevronRight size={18} aria-hidden className="shrink-0 text-ink-3" />
          </Link>
          {!!home.mood?.length && (
            <Card className={CARD_LINE} title={<>시장 심리<span className="ml-1.5 text-13 font-normal text-ink-3">1주 전 대비</span></>}>
              <ul className="m-0 p-0 list-none">
                {home.mood.map(x => (
                  <li key={x.id} className="border-b border-line last:border-b-0">
                    <Link to={`/i/${x.id}`} className="flex items-center justify-between gap-3 h-[34px] no-underline text-14 text-ink-2 hover:text-ink-1">
                      <span className="min-w-0 truncate">{x.short || x.label}</span>
                      <span className="shrink-0 num text-ink-1">{fmtNumber(x.value, x.decimals)} <span className={`text-13 ${DIR_TEXT[changeDir(x.change)]}`}>{x.change == null ? '' : `${x.change > 0 ? '+' : ''}${fmtNumber(x.change, x.decimals)}`}</span></span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </aside>

        {/* 가운데 칸: 시장 흐름 */}
        <div className="min-w-0 col-start-1 row-start-1 row-span-2 min-[1360px]:col-start-2 min-[1360px]:row-span-1 flex flex-col gap-4">
          {/* 큰 카드: 지수 카드 5(고르면 아래 차트가 그 지수로) + 선 차트 · 투자자 매매 두 칸 */}
          <Card className={CARD_LINE}>
            {wait && <div className="mb-3"><DataTime cachedAt={cache?.dataUpdated ?? cache?.home.asOf} failed={wait === 'fail'} /></div>}
            <div className="grid grid-cols-3 min-[1100px]:grid-cols-5 gap-2">
              {strip5.map(it => <div key={it.id} className="min-w-0"><StripCard item={{ ...it, reason: undefined, reasonShort: undefined }} selected={it.id === sel?.id} onSelect={() => setPick(it.id)} /></div>)}
            </div>
            <div className="mt-5 flex flex-col gap-4">
              <section aria-label={`${sel?.short || sel?.label || ''} 흐름`} className="min-w-0">
                <h2 className="m-0 mb-2 flex items-baseline gap-1.5 text-22 font-bold text-ink-1">{sel?.short || sel?.label}{shown && <span className="text-13 font-normal text-ink-3">{shown.label}</span>}</h2>
                {sel && <LineChart key={sel.id} label={sel.label} periods={periods} period={per} onPeriod={setPer} decimals={sel.decimals} />}
              </section>
              {facts.length > 0 && (
                <section aria-label="투자자별 순매수" className="min-w-0">
                  <h2 className="m-0 mb-1 text-13 font-bold text-ink-1">투자자별 매매동향<span className="ml-1.5 num font-normal text-ink-3">{inv?.market === 'KOSDAQ' ? '코스닥' : '코스피'}{inv?.asOf ? ` ${mdHm(inv.asOf)} 기준` : ''}</span></h2>
                  <dl className="m-0 grid grid-cols-3 gap-x-5">
                    {facts.map(([k, val, cls]) => (
                      <div key={k} className="flex items-center justify-between gap-3 h-[34px] border-b border-line">
                        <dt className="text-14 text-ink-2">{k}</dt>
                        <dd className={`m-0 num text-14 font-medium ${cls}`}>{val}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}
            </div>
          </Card>

          {/* AI 요약 한 줄 + 묻기 알약 */}
          <Brief brief={brief}>{linked && <AskBox home={home} />}</Brief>

          {/* 거래대금 상위 — 칩 + 표 */}
          <Card className={CARD_LINE} title={<>거래대금 상위{topAt && <span className="ml-1.5 num text-13 font-normal text-ink-3">{topAt} 기준</span>}</>} more={{ to: '/market', label: '전체 보기' }}>
            <RankList amount={home.topAmount?.items} />
          </Card>
        </div>

          {/* 오른쪽 칸: 다음 일정 · 뉴스 */}
        <aside aria-label="일정과 뉴스" className="min-w-0 col-start-2 row-start-2 min-[1360px]:col-start-3 min-[1360px]:row-start-1 flex flex-col gap-4">
          <Card className={CARD_LINE} title={schedTitle} more={{ to: '/market?t=cal', label: '달력' }}>
            {sched.rows.length ? <SchedCells rows={sched.rows} /> : <p className="m-0 text-13 text-ink-3">다가오는 일정이 없습니다.</p>}
          </Card>
          {!!home.news?.length && (
            <Card className={CARD_LINE} title="뉴스" more={{ to: '/market?t=news', label: '전체' }}>
              <NewsFeed items={home.news.slice(0, HOME_NEWS_PC)} name="홈 뉴스" more={false} />
            </Card>
          )}
        </aside>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4 max-pc:gap-0">
      <div className="grid grid-cols-1 pc:grid-cols-12 gap-4 items-start max-pc:gap-0">
        {/* 맨 위 구역: 작은 지수 카드 띠 · AI 상자 · 묻기 알약 */}
        <Card top className="pc:col-span-8 pc:col-start-1">
          <div className="flex flex-col gap-4">
            {wait && <DataTime cachedAt={cache?.dataUpdated ?? cache?.home.asOf} failed={wait === 'fail'} />}
            <div className="flex gap-2 scroll-x max-pc:-mx-5 max-pc:pl-2 max-pc:pr-5 pc:grid pc:grid-cols-4">
              {home.strip.map(it => (
                <div key={it.id} className="max-pc:w-[136px] max-pc:shrink-0 min-w-0">
                  <StripCard item={pc ? it : { ...it, reason: undefined, reasonShort: undefined }} to={`/i/${it.id}`} />
                </div>
              ))}
            </div>
          </div>
        </Card>

        {/* 내 종목 — 칩(관심 n · 최근 본 · 내 자산) + 목록 셀. PC 는 오른쪽 칸 */}
        <Card className="pc:col-span-4 pc:col-start-9 pc:row-start-1 pc:row-span-3" title="내 종목" more={{ to: '/watch', label: '전체' }}>
          <div role="group" aria-label="내 종목 보기" className="flex flex-wrap gap-1.5 mb-1.5">
            {MINE.map(o => (
              <button key={o.key} type="button" aria-pressed={mine === o.key} onClick={() => setMine(o.key)} className={`${CHIP} ${mine === o.key ? CHIP_ON : CHIP_OFF}`}>
                {o.label}{o.key === 'watch' && !!watch.ids.length && <span className="num ml-1">{watch.ids.length}</span>}
              </button>
            ))}
            <Link to="/my" className={`${CHIP} ${CHIP_OFF} inline-flex items-center gap-1 no-underline`}><Wallet size={16} aria-hidden />내 자산</Link>
          </div>
          {mineIds.length ? <ValueRows ids={mineIds} items={items} sub={whySub} />
            : mine === 'watch'
              ? <EmptyNote title="아직 담은 종목이 없습니다" action={<MoreLink to="/discover">종목 찾기</MoreLink>}>지표와 종목의 별을 누르면 여기에 모입니다</EmptyNote>
              : <EmptyNote title="최근 본 종목이 없습니다">종목이나 지표를 열면 여기에 남습니다</EmptyNote>}
        </Card>

        {/* AI 요약 — 누르면 나머지 문장 · 근거 · 질문 칸 */}
        <Card className="pc:col-span-8 pc:col-start-1"><Brief brief={brief} foldAsk>{linked && <AskBox home={home} />}</Brief></Card>

        {/* 다음 일정 — 앞으로 24시간. 지난 알림은 알림 화면이 맡는다 */}
        <Card className="pc:col-span-8 pc:col-start-1" title={schedTitle}>
          {sched.rows.length ? <SchedCells rows={sched.rows} /> : <p className="m-0 text-13 text-ink-3">다가오는 일정이 없습니다.</p>}
          <WideLink to="/market?t=cal">일정 전체 보기</WideLink>
        </Card>
        <Card className="pc:col-span-8 pc:col-start-1"><WideLink to="/market">거래대금 상위 보기</WideLink></Card>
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

/** 질문칸 — 묻기 알약(AskBar) + 답은 그 자리에 하나(대화 기록은 남기지 않는다). 서버가 붙이는 고지는 떼고 화면 꼬리표 하나로. 실패 · 기다림 글은 답을 지우지 않는다. */
function AskBox({ home }: { home: HomeBundle }) {
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState('')
  const [note, setNote] = useState('')
  const ask = async (text: string) => {
    const question = text.trim(), hash = getKeyHash()
    if (!question || busy) return
    if (!hash) { setNote('로그아웃된 상태입니다. 앱키로 다시 로그인해 주세요.'); return }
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
    <div className="flex flex-col gap-2">
      <AskBar value={q} onChange={setQ} onSubmit={ask} busy={busy} />
      <div aria-live="polite" className="flex flex-col gap-1 text-14">
        {note && <p className="m-0 text-ink-2">{note}</p>}
        {answer && (
          <div>
            <p className="m-0 whitespace-pre-line text-ink-1">{answer}</p>
            <p className="m-0 mt-1 text-12 text-ink-3">참고용, 투자 조언 아님</p>
          </div>
        )}
      </div>
    </div>
  )
}
