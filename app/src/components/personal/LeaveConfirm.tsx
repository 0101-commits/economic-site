// 로그아웃 확인 한 벌 — 내 계정(MyAccount)과 계정 메뉴(AccountMenu)가 같이 쓴다. 로그아웃은 account.signOut, 그 뒤 로그인 화면으로.
// 「이 기기 자료도 지우기」를 켜면 설정의 「이 기기 자료 지우기」와 같은 목록을 지우고 화면을 새로 연다(메모리에 남은 것까지 버리게).
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { BTN, BTN2, Switch } from './bits'
import { signOut } from '../../lib/personal/account'

/** 로그아웃하고 로그인 화면으로. wipe = 이 기기 자료도 지우고 화면을 새로 연다. 설정의 「이 기기 자료 지우기」도 이 길이다. */
export function useLeave() {
  const nav = useNavigate()
  return async (wipe: boolean) => {
    const ok = await signOut(wipe)
    nav(ok ? '/welcome' : '/welcome?why=wipe', { replace: true })
    if (wipe) location.reload()
  }
}

export function LeaveConfirm({ onCancel, onLeft }: { onCancel: () => void; onLeft?: () => void }) {
  const go = useLeave()
  const [wipe, setWipe] = useState(false)
  const [busy, setBusy] = useState(false)
  const leave = async () => {
    setBusy(true)
    try { await go(wipe) } finally { setBusy(false); onLeft?.() }
  }
  return (
    <div className="flex flex-col gap-2">
      <p role="alert" className="m-0 text-13 text-ink-1">로그아웃하면 앱키를 다시 넣어야 합니다.{wipe ? '' : ' 기기 안 기록은 남습니다. 같이 쓰는 기기라면 아래를 켜 주세요.'}</p>
      <Switch on={wipe} onChange={setWipe} disabled={busy} label="이 기기 자료도 지우기" />
      {wipe && <p role="status" className="m-0 text-13 text-warn">이 기기의 보유, 하루 평가 기록, 입출금·배당 기록, 관심, 알림 조건, 표시 설정을 지웁니다. ecom에 저장된 것은 남지만, 입출금·배당 기록은 이 기기에만 있어 되돌릴 수 없습니다. 인터넷이 끊겨 있으면 방금 고친 것도 저장되지 않고 지워집니다.</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} className={BTN} onClick={() => void leave()}>{busy ? '로그아웃 중' : '로그아웃'}</button>
        <button type="button" disabled={busy} className={BTN2} onClick={onCancel}>취소</button>
      </div>
    </div>
  )
}
