// 계정 항목 한 벌 — 이름 · 역할 / 내 계정 / 멤버 관리(마스터만) / 이 기기에서 나가기(확인 한 단계).
// 두 곳이 같은 항목을 쓴다: PC 머리 오른쪽 끝 이름 단추의 작은 메뉴(AccountMenu, menu) · 폰 메뉴 시트의 「계정」 묶음(AccountItems, 목록).
// 나가기는 signOut(기기 연결 잊기 · me 지움) 뒤 입장 화면으로.
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { signOut, useMe } from '../../lib/personal/account'
import { BTN, BTN2 } from './bits'

/** 계정 항목들. menu = 작은 메뉴(role=menuitem · 13px), 아니면 시트 목록(줄 52 · 16px). onDone = 항목을 고른 뒤(메뉴 · 시트 닫기). */
export function AccountItems({ onDone, menu }: { onDone: () => void; menu?: boolean }) {
  const me = useMe()
  const nav = useNavigate()
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  if (!me) return null
  const item = menu
    ? 'block w-full px-3 py-2 text-left text-13 text-ink-1 no-underline bg-transparent border-0 hover:bg-bg cursor-pointer'
    : 'flex items-center w-full min-h-[52px] px-0 text-left text-16 font-medium text-ink-1 no-underline bg-transparent border-0 border-b border-line cursor-pointer'
  const role = menu ? 'menuitem' : undefined
  const done = () => { setSure(false); onDone() }
  const leave = async () => {
    setBusy(true)
    try { await signOut() } finally { setBusy(false); done() }
    nav('/welcome', { replace: true })
  }
  return (
    <>
      <p className={`m-0 text-ink-1 border-b border-line [overflow-wrap:anywhere] ${menu ? 'px-3 py-2 text-13' : 'py-3 text-16'}`}>
        <b>{me.name}</b> <span className="text-13 text-ink-3">{me.role === 'owner' ? '마스터' : '멤버'}</span>
      </p>
      <Link to="/settings" role={role} onClick={done} className={item}>내 계정</Link>
      {me.role === 'owner' && <Link to="/members" role={role} onClick={done} className={item}>멤버 관리</Link>}
      {!sure ? (
        <button type="button" role={role} onClick={() => setSure(true)} className={`${item} ${menu ? 'border-t border-line' : ''}`}>이 기기에서 나가기</button>
      ) : (
        <div className={`flex flex-col gap-2 ${menu ? 'px-3 py-2 border-t border-line' : 'py-3'}`}>
          <p role="alert" className="m-0 text-13 text-ink-2">이 기기에서 나가면 앱키를 다시 넣어야 합니다. 기기 안 기록은 남습니다.</p>
          <div className="flex gap-2">
            <button type="button" disabled={busy} onClick={() => void leave()} className={BTN}>{busy ? '나가는 중' : '나가기'}</button>
            <button type="button" disabled={busy} onClick={() => setSure(false)} className={BTN2}>그만두기</button>
          </div>
        </div>
      )}
    </>
  )
}

/** PC 머리 오른쪽 끝 이름 단추 — 이름 첫 글자 동그라미를 누르면 작은 메뉴. 바깥을 누르거나 Esc 로 닫는다. */
export function AccountMenu() {
  const me = useMe()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const close = () => setOpen(false)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent | TouchEvent) => { if (box.current && !box.current.contains(e.target as Node)) close() }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('touchstart', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('touchstart', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  if (!me) return null
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(o => !o)} aria-haspopup="menu" aria-expanded={open} aria-label={`${me.name} 메뉴`} title={me.name}
        className="size-8 ml-1 inline-flex items-center justify-center rounded-full border border-line bg-bg text-13 font-bold text-ink-1 cursor-pointer">
        {[...me.name][0] ?? '?'}
      </button>
      {open && (
        <div role="menu" aria-label="내 메뉴" className="absolute right-0 top-full mt-2 z-50 w-64 max-w-[calc(100vw-2rem)] py-1 rounded-card border border-line bg-card">
          <AccountItems menu onDone={close} />
        </div>
      )}
    </div>
  )
}
