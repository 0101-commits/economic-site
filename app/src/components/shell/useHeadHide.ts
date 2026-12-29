// 폰 로고 줄 숨김을 화면에 붙인다. html 에 data-appbar-off 를 달면 styles/app.css 가 붙는 자리(--sticky-top)에서 로고 줄(56)을 빼고,
// 머리 · 목차 줄 · 종목 탭 줄이 함께 그만큼 위로 움직인다. 머리를 접지 않고 밀기만 해서 본문은 출렁이지 않는다.
import { useEffect } from 'react'
import { headAt, type Head } from '../../lib/headHide'

let head: Head = { off: false, mark: 0 }
/** 목차로 뛰는 동안 도는 시계 — 그동안은 위로 움직여도 로고 줄을 꺼내지 않는다(꺼내면 칸 제목을 덮는다) */
let jumping: ReturnType<typeof setTimeout> | undefined

const put = (next: Head) => {
  if (next.off !== head.off) document.documentElement.toggleAttribute('data-appbar-off', next.off)
  head = next
}
const read = () => {
  const root = document.documentElement
  put(headAt(head, scrollY, parseFloat(getComputedStyle(root).getPropertyValue('--h-appbar')), root.scrollHeight - innerHeight))
}
/** 뛰기가 150ms 멈추면 그 자리부터 손 움직임을 다시 센다 */
const land = () => {
  clearTimeout(jumping)
  jumping = setTimeout(() => { jumping = undefined; head = { ...head, mark: scrollY }; read() }, 150)
}

/** 뛰는 도중에 손을 대면 거기서부터 바로 손 움직임을 센다 */
const byHand = () => {
  if (!jumping) return
  clearTimeout(jumping)
  jumping = undefined
  head = { ...head, mark: scrollY }
}
const HANDS = ['wheel', 'pointerdown', 'keydown'] as const

/** 목차로 뛰기 직전에 부른다: 로고 줄이 먼저 숨어야 칸 제목이 설 자리(scroll-padding)가 맞는다. PC 에서는 표시만 달리고 자리는 그대로다. */
export function tuckHead() {
  put({ off: true, mark: scrollY })
  land()
}

/** on = 폰이고 머리가 두 줄인 화면(시장 · 종목). 화면(path)이 바뀌면 보이는 채로 시작한다. */
export function useHeadHide(on: boolean, path: string) {
  useEffect(() => {
    if (!on) return put({ off: false, mark: 0 })     // PC 에서 달린 표시가 다른 화면, 좁은 폭으로 따라가지 않게
    let raf = 0
    const onScroll = () => { if (jumping) land(); else raf ||= requestAnimationFrame(() => { raf = 0; read() }) }
    if (!jumping) put({ off: false, mark: scrollY })
    addEventListener('scroll', onScroll, { passive: true })
    HANDS.forEach(t => addEventListener(t, byHand, { passive: true }))
    return () => {
      cancelAnimationFrame(raf)
      clearTimeout(jumping)
      jumping = undefined
      removeEventListener('scroll', onScroll)
      HANDS.forEach(t => removeEventListener(t, byHand))
      put({ off: false, mark: 0 })
    }
  }, [on, path])
}
