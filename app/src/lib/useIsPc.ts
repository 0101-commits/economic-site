// PC 배치인지(폭 980 이상, app.css --breakpoint-pc 와 같은 값). CSS 만으로 못 나누는 것(줄 수 · 칸 차례)에만 쓴다.
import { useSyncExternalStore } from 'react'

const PC_Q = '(min-width: 61.25rem)'
const sub = (f: () => void) => { const m = matchMedia(PC_Q); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }
export function useIsPc() {
  return useSyncExternalStore(sub, () => matchMedia(PC_Q).matches, () => false)
}
