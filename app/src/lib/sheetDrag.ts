// 바텀 시트 끌기의 셈: 손짓을 시트가 가져갈지, 놓으면 닫을지. 화면을 모르고 움직인 거리만 받는다.
// 붙이는 곳은 components/ui.tsx BottomSheet. 규칙의 본보기는 menu 저장소 ListPanel.tsx.

/** 이만큼(px) 움직이기 전에는 누르는 것인지 끄는 것인지 정하지 않는다 */
export const SLOP = 4
/** 버튼과 링크는 손끝이 흔들려도 눌려야 한다 */
export const TAP_SLOP = 10
/** 브라우저가 손짓을 먼저 가져갔어도, 본문 맨 위에서 이만큼(px) 당겼으면 뗄 때 닫는다 */
export const PULL = 48
/** 손을 뗄 때 이보다 빠르면(px/ms) 튕긴 것이다 */
export const FLICK = 0.3

/** wait = 아직 모름, take = 시트가 따라간다, leave = 놓아준다(스크롤 · 옆으로 밀기). 본문(inBody)은 맨 위에서 아래로 당길 때만. */
export function sheetTakes(dx: number, dy: number, slop: number, inBody: boolean, atTop: boolean): 'wait' | 'take' | 'leave' {
  if (Math.hypot(dx, dy) < slop) return 'wait'
  return dy > 0 && Math.abs(dy) >= Math.abs(dx) && (!inBody || atTop) ? 'take' : 'leave'
}

/** 시트는 아래로만 따라간다 */
export const dragOffset = (dy: number) => Math.max(0, dy)

/** offset = 내린 폭, speed = 아래로 가는 빠르기(px/ms). 튕기면 그 방향대로, 아니면 높이의 3분의 1 넘게 내렸을 때 닫는다. */
export function shouldClose(offset: number, height: number, speed: number): boolean {
  if (offset <= 0 || speed < -FLICK) return false
  return speed > FLICK || offset > height / 3
}

/** 마지막 0.1초의 자리(trail)에서 지금(y, t)까지의 빠르기. 멈췄다 떼면 0. */
export function speedOf(trail: readonly { y: number; t: number }[], y: number, t: number): number {
  const from = trail.find(s => t - s.t < 100)
  return from ? (y - from.y) / Math.max(1, t - from.t) : 0
}
