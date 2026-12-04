// 홈 = 마켓(네이버 판 m01 · m02). 맨 위 한 구역(작은 지수 카드 띠 · AI 상자 · 묻기 알약) → 내 종목(칩 + 목록 셀) → 오늘의 일정 → 거래대금 상위(칩 + 순위 목록 셀).
// 「홈」 머리 · 장 상태 알약 · 내 자산 줄 카드 · 「오늘 시장」 카드는 없앴다 — 장 상태는 지수 카드 아래 시각 · 「실시간」 점이 말한다. 내 자산은 칩으로 /my 로(PIN 그대로).
// 금액(내 자산)은 여기서 절대 읽지 않는다 — PIN 뒤(/my)로 가는 칩만. 관심은 이 기기의 id 목록뿐(lib/watch.ts).
// 첫 화면: 이 기기에 둔 마지막 홈 묶음(24시간 안, lib/bundle.ts readHomeCache)을 먼저 그리고 새 묶음이 오면 바꿔 낀다.
// PC: 왼쪽 8칸(지수 · AI · 일정 · 순위) + 오른쪽 4칸 내 종목(S3 가 PC 짜임을 다시 짠다).
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Wallet } from 'lucide-react'
import { loadHome, readHomeCache, useBundleRev, type HomeBundle } from '../lib/bundle'
import { mdHm } from '../lib/format'
import { useWatch } from '../lib/watch'
import { useIsPc } from '../lib/useIsPc'
import { Card, CHIP, CHIP_OFF, CHIP_ON, DataTime } from '../components/ui'
import { StripCard } from '../components/panels'
import Brief from '../components/home/Brief'
import { AskBar, ChangedList, EmptyNote, MoreLink, ValueRows } from '../components/home/parts'
import RankList from '../components/market/Rank'
import { SchedCells, WideLink } from '../components/market/SchedTab'
import { useItems } from '../components/Rail'
import { publicLedger, todayRows } from '../lib/alerts/v2'
import { useMe } from '../lib/personal/account'
import { kstDay } from '../lib/personal/calc'
import { loadRootJson } from '../lib/personal/data'
import { readRecent } from '../lib/personal/store'
import { aiAsk, aiErrText } from '../lib/personal/remote'
import { getKeyHash, lastReqAt, noteReq, useSyncStatus } from '../lib/personal/sync'

const HOME_WATCH = 5   // 폰 홈 내 종목 줄 상한 — 나머지는 관심 탭(/watch)
const HOME_WATCH_PC = 30   // PC 는 오른쪽 칸이 왼쪽 구역 높이를 채우도록 더 보인다
const HOME_SCHED = 3   // 오늘의 일정 줄 — 나머지는 「일정 전체 보기」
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
  // 알림 원장(events/latest.json) — 일정 구역의 「오늘 바뀐 것」. 아직 없으면(배포 전) 일정만.
  const [ledger, setLedger] = useState<unknown>(null)
  useEffect(() => { loadRootJson<unknown>('events/latest.json').then(setLedger, () => {}) }, [])
  // 멤버에겐 공개 원장의 사용자 조건 · 묶음 행(마스터 것)을 빼고 시장 사건만(lib/alerts/v2.ts publicLedger)
  const member = useMe()?.role === 'member'
  const changed = useMemo(() => todayRows(member ? publicLedger(ledger) : ledger, kstDay()), [ledger, member])
  const watch = useWatch()
  const { linked } = useSyncStatus()
  // 내 종목: 관심 · 최근 본 중 하나(칩). 값은 지표 = 지표 사전 · 묶음, 종목 = 묶음 행 → /quotes(오른쪽 패널 · 검색 · 관심 탭과 같은 길)
  const [mine, setMine] = useState<Mine>('watch')
  const pc = useIsPc()
  const recent = useMemo(() => (mine === 'recent' ? readRecent().map(r => decodeURIComponent(r.to.replace(/^\/i\//, ''))) : []), [mine])
  const mineIds = (mine === 'watch' ? watch.ids : recent).slice(0, pc ? HOME_WATCH_PC : HOME_WATCH)
  const items = useItems(mineIds, undefined, true)

  if (err) return <p className="m-0 text-15 text-ink-2">자료를 불러오지 못했습니다.</p>
  if (!home) return <p className="m-0 text-15 text-ink-3">불러오는 중</p>
  const brief = home.brief
  const topAt = home.topAmount?.asOf ? mdHm(home.topAmount.asOf).split(' ')[1] : ''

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
            <Brief brief={brief}>{linked && <AskBox home={home} />}</Brief>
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
          {mineIds.length ? <ValueRows ids={mineIds} items={items} />
            : mine === 'watch'
              ? <EmptyNote title="아직 담은 종목이 없어요" action={<MoreLink to="/discover">발견에서 찾아보기</MoreLink>}>지표, 종목의 별을 누르면 여기에 모여요</EmptyNote>
              : <EmptyNote title="최근 본 종목이 없어요">종목이나 지표를 열면 여기에 남아요</EmptyNote>}
        </Card>

        {/* 오늘의 일정 — 오늘 바뀐 것(알림 원장) · 다가오는 일정 */}
        <Card className="pc:col-span-8 pc:col-start-1" title="오늘의 일정">
          {changed.rows.length > 0 && (
            <section aria-label="오늘 바뀐 것" className="mb-3">
              <h3 className="m-0 mb-1 text-14 font-bold text-ink-2">오늘 바뀐 것 <span className="num font-normal text-ink-3">{changed.total}</span></h3>
              <ChangedList rows={changed.rows} />
            </section>
          )}
          {home.schedule?.length ? <SchedCells rows={home.schedule.slice(0, HOME_SCHED)} /> : <p className="m-0 text-13 text-ink-3">다가오는 일정이 없습니다.</p>}
          <WideLink to="/market?t=cal">일정 전체 보기</WideLink>
        </Card>

        {/* 거래대금 상위 — 칩 + 순위 목록 셀 + 더보기 */}
        <Card className="pc:col-span-8 pc:col-start-1" title="거래대금 상위" more={{ to: '/market', label: topAt ? `${topAt} 기준` : '시장 보기' }}>
          <RankList amount={home.topAmount?.items} />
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

/** 질문칸 — 묻기 알약(AskBar) + 답은 그 자리에 하나(대화 기록은 남기지 않는다). 서버가 붙이는 고지는 떼고 화면 꼬리표 하나로. 실패 · 기다림 글은 답을 지우지 않는다. */
function AskBox({ home }: { home: HomeBundle }) {
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState('')
  const [note, setNote] = useState('')
  const ask = async (text: string) => {
    const question = text.trim(), hash = getKeyHash()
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
