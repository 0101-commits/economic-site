// 여러 종목 1년 일봉을 한꺼번에(판 2 과제 6 RSI 신호 · 과제 7 「거래량이 평소 2배」) — quotes.ts stockSeries 를 3개씩 나눠 부른다.
// 받은 것은 stockSeries 가 sessionStorage 에 10분 두므로 종목 화면 · 다른 탭과 다시 받지 않는다. 다 받기 전에도 받은 만큼 돌려준다.
import { useEffect, useState } from 'react'
import { stockSeries, type StockChart } from './quotes'

export type SeriesPick = { code: string; kr: boolean }
export type SeriesMany = { got: Map<string, StockChart | null>; done: number; total: number }

const CONC = 3

/** list 가 null 이면 아무것도 받지 않는다(카드를 열기 전 등). 같은 목록이면 다시 받지 않는다(목록 글자로 비교). */
export function useSeriesMany(list: SeriesPick[] | null): SeriesMany {
  const sig = list ? list.map(x => `${x.code}:${x.kr ? 1 : 0}`).join(',') : ''
  const [st, setSt] = useState<{ sig: string; got: Map<string, StockChart | null> }>({ sig: '', got: new Map() })
  useEffect(() => {
    if (!list || !list.length) return
    let live = true
    const got = new Map<string, StockChart | null>()
    setSt({ sig, got: new Map() })
    let next = 0
    const run = async () => {
      while (live && next < list.length) {
        const it = list[next++]
        const s = await stockSeries(it.code, it.kr).catch(() => null)
        if (!live) return
        got.set(it.code, s)
        setSt({ sig, got: new Map(got) })
      }
    }
    for (let i = 0; i < Math.min(CONC, list.length); i++) void run()
    return () => { live = false }
  }, [sig])
  const got = st.sig === sig ? st.got : new Map<string, StockChart | null>()
  return { got, done: got.size, total: list?.length ?? 0 }
}
