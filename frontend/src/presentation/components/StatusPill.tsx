import type { ReactNode } from 'react'
import { statusTone } from './statusTone'
import type { StatusTone } from './statusTone'

interface StatusPillProps {
  tone: StatusTone
  pulse?: boolean
  children: ReactNode
}

export function StatusPill({ tone, pulse = false, children }: StatusPillProps) {
  const { color, pill } = statusTone[tone]

  return (
    <span className={`inline-flex w-fit max-w-full items-center gap-1.5 rounded-full px-2.5 py-1.25 text-xs font-extrabold ${pill}`}>
      <span aria-hidden="true" className={`size-2 shrink-0 rounded-full bg-current ${pulse ? 'animate-pulse' : ''}`} style={{ color }} />
      <span className="min-w-0 wrap-break-word">{children}</span>
    </span>
  )
}
