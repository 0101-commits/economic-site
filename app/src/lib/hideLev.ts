// 「레버리지, 인버스 숨김」 한 설정(판 2 과제 7 — 발견 순위와 시장 순위가 같은 값을 쓴다). 기본은 켬(숨김).
// 이 기기에만 둔다(localStorage econHideLev_v1 = '0' 이면 보임). 바꾸면 열린 화면 모두 그 자리에서 따라 바뀐다.
import { useSyncExternalStore } from 'react'

const KEY = 'econHideLev_v1'
const subs = new Set<() => void>()
const read = () => { try { return localStorage.getItem(KEY) !== '0' } catch { return true } }
const subscribe = (f: () => void) => {
  subs.add(f)
  const onStorage = (e: StorageEvent) => { if (e.key === KEY) f() }
  window.addEventListener('storage', onStorage)
  return () => { subs.delete(f); window.removeEventListener('storage', onStorage) }
}

export function useHideLev(): [boolean, (on: boolean) => void] {
  const on = useSyncExternalStore(subscribe, read, () => true)
  const set = (v: boolean) => {
    try { localStorage.setItem(KEY, v ? '1' : '0') } catch { /* 이번 화면만 */ }
    subs.forEach(f => f())
  }
  return [on, set]
}
