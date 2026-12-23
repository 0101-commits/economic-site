// 옛 주소에서 넘어온 사람에게 한 번 보이는 띠. 옛 주소에서 자동으로 옮기는 일은 public/moved.js 가 한다(머리에서 가장 먼저 돈다).
// moved.js 를 못 받은 기기에는 새 주소로 가는 링크만 보인다.
import { useState } from 'react'
import { cameFromOld, movedInfo } from '../lib/moved'

export function MovedBanner() {
  const [open, setOpen] = useState(() => cameFromOld(document.referrer))
  const { show, newUrl } = movedInfo(location.hostname, location.hash)
  if (!show && !open) return null
  const btn = 'h-8 px-3 inline-flex items-center rounded-btn text-13 font-bold bg-accent text-on-accent border border-accent no-underline'
  return (
    <div className="bg-card border-b border-line">
      <div role="status" className="mx-auto max-w-[1200px] px-4 py-2 flex flex-wrap items-center gap-2 text-13 text-ink-1">
        <span className="min-w-0 flex-1">
          {show ? '주소가 ecom-terminal.pages.dev로 바뀌었습니다.' : '새 주소로 옮겼습니다. 홈 화면 아이콘과 폰 알림은 이 주소에서 다시 만들어 주세요.'}
        </span>
        {show ? <a href={newUrl} className={btn}>새 주소로 이동</a> : <button type="button" onClick={() => setOpen(false)} className={btn}>확인</button>}
      </div>
    </div>
  )
}
