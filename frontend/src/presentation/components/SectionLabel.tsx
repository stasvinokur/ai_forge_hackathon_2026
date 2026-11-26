import type { HTMLAttributes } from 'react'

interface SectionLabelProps extends HTMLAttributes<HTMLElement> {
  as?: 'span' | 'p' | 'h2' | 'h3'
  tone?: 'default' | 'paper'
}

export function SectionLabel({ as: Tag = 'span', tone = 'default', className = '', ...props }: SectionLabelProps) {
  return (
    <Tag {...props} className={`text-[11px] font-extrabold tracking-[.12em] uppercase ${tone === 'paper' ? 'text-paper-muted' : 'text-muted'} ${className}`} />
  )
}
