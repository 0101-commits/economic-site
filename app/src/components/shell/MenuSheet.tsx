// 폰 메뉴 시트(앱 바 ≡): 화면 모드(기기 설정, 밝게, 어둡게) + 계정(이름 · 내 계정 · 멤버 관리는 주인만 · 이 기기에서 나가기).
// 화면 모드는 PIN 없이 바꾼다(설정은 PIN 뒤라서). 계정 항목은 PC 머리 계정 메뉴와 한 벌(personal/AccountMenu AccountItems).
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { BottomSheet, SegBar } from '../ui'
import { AccountItems } from '../personal/AccountMenu'
import { applyTheme, useTheme, type Theme } from '../../lib/theme'
import { useMe } from '../../lib/personal/account'

const THEMES: readonly { key: Theme; label: string }[] = [
  { key: 'system', label: '기기 설정' }, { key: 'light', label: '밝게' }, { key: 'dark', label: '어둡게' },
]

export function MenuSheet({ open, onClose, dot }: { open: boolean; onClose: () => void; dot?: string }) {
  const theme = useTheme()
  const me = useMe()
  return (
    <BottomSheet open={open} onClose={onClose} title="메뉴">
      <section aria-labelledby="menu-theme" className="pb-5">
        <h3 id="menu-theme" className="m-0 mb-2.5 text-15 font-bold text-ink-1">화면 모드</h3>
        <SegBar kind="seg" label="화면 모드" options={THEMES} value={theme} onChange={applyTheme} />
      </section>
      <Link to="/settings" onClick={onClose} aria-label={dot ? `설정, ${dot}` : undefined} className="flex items-center gap-2 min-h-[52px] border-t border-line text-16 font-medium text-ink-1 no-underline">
        설정{dot && <span className="text-13 font-normal text-warn">{dot}</span>}
        <ChevronRight size={18} aria-hidden className="ml-auto shrink-0 text-ink-3" />
      </Link>
      {me && (
        <section aria-labelledby="menu-account" className="pt-5 border-t border-line">
          <h3 id="menu-account" className="m-0 mb-1 text-15 font-bold text-ink-1">계정</h3>
          <AccountItems onDone={onClose} />
        </section>
      )}
    </BottomSheet>
  )
}
