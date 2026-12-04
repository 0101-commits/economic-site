// 순위 목록(네이버 판 m02 「거래대금 상위」, m03 「순위」) — 칩(거래대금 · 상승 · 하락 · 거래량) + 목록 셀(순위 · 첫 글자 원 · 이름 · 값 · 등락률) + 더보기.
// 홈과 시장 「국내」가 같이 쓴다. 칩은 이 칸만 바꾸는 순간 고르기라 주소에 싣지 않는다. 「레버리지, 인버스 숨김」을 따른다.
// PC 는 같은 칩 + 표(RankTable 머리 28 · 줄 37, 네이버 판 p01) — 줄을 누르면 종목 상세.
// 거래대금은 홈 묶음의 목록을 먼저 쓰고, 상승 · 하락 · 거래량은 국내 묶음(이미 받는 시장 묶음)에서 — 칩을 누를 때 처음 받는다.
import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { loadBundle, useBundleRev, type Stock, type StripItem } from '../../lib/bundle'
import { fmtNumber, fmtShares } from '../../lib/format'
import { useHideLev } from '../../lib/hideLev'
import { isLevInv, keepRank } from '../../lib/signals'
import { useIsPc } from '../../lib/useIsPc'
import { SegBar } from '../ui'
import { More, RankTable, type Col } from '../panels'
import { ChangeText } from './parts'
import { ValueRows } from '../home/parts'
import { movers, type DomesticBundle, type Mover } from './Domestic'

const KINDS = [{ key: 'amount', label: '거래대금' }, { key: 'up', label: '상승' }, { key: 'down', label: '하락' }, { key: 'volume', label: '거래량' }] as const
type Kind = typeof KINDS[number]['key']
const MARKET_KO: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' }

type Row = Mover & { volume?: number | null }
const both = (r?: { kospi?: Row[]; kosdaq?: Row[] }): Row[] => [...(r?.kospi ?? []), ...(r?.kosdaq ?? [])]

export default function RankList({ amount, domestic }: { amount?: Stock[]; domestic?: DomesticBundle | null }) {
  const [k, setK] = useState<Kind>('amount')
  const [hideLev] = useHideLev()
  const rev = useBundleRev()
  // 국내 묶음: 부르는 쪽이 주면 그것, 아니면 거래대금이 아닌 칩을 처음 누를 때 받는다
  const [got, setGot] = useState<DomesticBundle | null>(null)
  const need = !domestic && k !== 'amount'
  useEffect(() => { if (need || got) loadBundle<DomesticBundle>('market-domestic').then(setGot, () => {}) }, [need, rev])
  const b = domestic ?? got
  const vw = b?.views

  const all: Row[] = k === 'amount' ? (amount?.length ? (amount as Row[]) : vw?.amount?.items ?? [])
    : k === 'volume' ? both(vw?.volume).sort((a, c) => (c.volume ?? 0) - (a.volume ?? 0)).slice(0, 20)
      : movers(vw, k === 'up' ? 'gainers' : 'losers', 'all')
  const rows = useMemo(() => keepRank(all, x => !hideLev || !isLevInv(x.name)).map(x => x.r), [all, hideLev])
  const items = useMemo(() => new Map<string, StripItem>(rows.map(r => [r.code, {
    id: r.code, label: r.name, short: r.short || r.name, decimals: 0, value: r.price, change: null, changePct: r.chgPct, asOf: null,
  }])), [rows])
  const byCode = new Map(rows.map(r => [r.code, r]))
  const pc = useIsPc()
  const nav = useNavigate()
  const rankOf = new Map(rows.map((r, i) => [r.code, i + 1]))
  const cols: Col<Row>[] = [
    { key: 'name', label: '순위 종목', get: r => r.short || r.name, role: 'name',
      render: r => <span className="inline-flex items-baseline gap-2.5 min-w-0"><span className="num w-5 shrink-0 text-ink-1">{rankOf.get(r.code)}</span><span className="truncate">{r.short || r.name}</span></span> },
    { key: 'price', label: '현재가', get: r => r.price, num: true, role: 'value' },
    { key: 'pct', label: '등락률', get: r => r.chgPct, num: true, role: 'change', render: r => <ChangeText pct={r.chgPct} /> },
    k === 'volume'
      ? { key: 'volume', label: '거래량', get: r => r.volume, num: true, render: r => (r.volume == null ? null : fmtShares(r.volume)) }
      : { key: 'amount', label: '거래대금', get: r => r.amount, num: true, render: r => (r.amount == null ? null : `${fmtNumber(r.amount / 1e12, 2)}조`) },
  ]
  const sub = (id: string) => {
    const r = byCode.get(id)
    if (!r) return null
    return k === 'amount' && r.amount != null ? <span>거래대금 <span className="num">{fmtNumber(r.amount / 1e12, 2)}</span>조</span>
      : k === 'volume' && r.volume != null ? <span>거래량 <span className="num">{fmtShares(r.volume)}</span></span>
        : <span><span className="num">{r.code}</span> {MARKET_KO[r.market ?? ''] ?? ''}</span>
  }

  return (
    <div className="flex flex-col gap-1.5">
      <SegBar scroll label="순위" options={KINDS} value={k} onChange={setK} />
      {rows.length && pc ? <RankTable label="순위" cols={cols} rows={rows} rowKey={r => r.code} onPick={r => nav(`/i/${r.code}`)} />
        : rows.length ? <More rows={rows.map(r => r.code)} name="순위">{shown => <ValueRows ids={shown} items={items} rank sub={sub} />}</More>
        : <p className="m-0 py-4 text-13 text-ink-3">{need && !got ? '불러오는 중' : '순위 자료가 없습니다.'}</p>}
    </div>
  )
}
