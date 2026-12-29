// 폰 로고 줄(앱 바 56) 숨김의 셈: 아래로 내리면 숨기고, 위로 조금 올리면 다시 보인다. 화면을 모르고 스크롤 자리만 받는다.
// 붙이는 곳은 components/shell/useHeadHide.ts, 자리 값은 styles/app.css 의 html[data-appbar-off].

/** off = 숨음. mark = 보이는 동안은 가장 위였던 자리, 숨은 동안은 가장 아래였던 자리(여기서부터 움직인 폭을 센다) */
export type Head = { off: boolean; mark: number }

/** 이만큼 넘게 내리면 숨긴다 */
export const HEAD_DOWN = 8
/** 이만큼 넘게 올리면 보인다 — 손끝이 흔들리는 것보다 커야 줄이 깜빡이지 않는다 */
export const HEAD_UP = 24

/** y = 지금 자리, top = 로고 줄 높이(맨 위에서 이만큼은 늘 보인다), max = 끝까지 내린 자리. 아이폰 튕김(음수 · 끝 넘김)은 끝 자리로 본다. */
export function headAt(h: Head, y: number, top: number, max: number): Head {
  const end = Math.max(max, 0), at = Math.min(Math.max(y, 0), end)
  const mark = Math.min(h.mark, end)     // 끝 자리가 줄면(아이폰 주소 줄이 접힐 때) 잰 자리도 함께 줄인다
  if (at <= top) return { off: false, mark: at }
  if (h.off) return mark - at > HEAD_UP ? { off: false, mark: at } : { off: true, mark: Math.max(mark, at) }
  return at - mark > HEAD_DOWN ? { off: true, mark: at } : { off: false, mark: Math.min(mark, at) }
}
