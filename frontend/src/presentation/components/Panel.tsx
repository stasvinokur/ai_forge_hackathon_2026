import type { HTMLAttributes } from 'react'

interface PanelProps extends HTMLAttributes<HTMLElement> {
  as?: 'div' | 'main' | 'section' | 'article'
  tone?: 'default' | 'danger' | 'paper'
}

const tones = {
  default: 'border-line bg-panel',
  danger: 'border-danger-line bg-linear-[160deg,var(--color-danger-deep),#160c0b_55%,var(--color-panel)]',
  paper: 'border-paper-line bg-paper text-paper-ink shadow-xl shadow-black/45',
}

export function Panel({ as: Tag = 'div', tone = 'default', className = '', ...props }: PanelProps) {
  return <Tag {...props} className={`min-w-0 rounded-[22px] border p-4 sm:p-6 ${tones[tone]} ${className}`} />
}
