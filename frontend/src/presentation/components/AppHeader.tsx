import type { ReactNode } from 'react'
import { BrandMark } from './BrandMark'

interface AppHeaderProps {
  children?: ReactNode
  className?: string
}

export function AppHeader({ children, className = '' }: AppHeaderProps) {
  return (
    <header className={`flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-3 border-b border-line-soft pb-3 ${className}`}>
      <div className="flex min-w-0 items-center gap-2.5">
        <BrandMark />
        <span className="display-heading min-w-0 text-[15px] leading-tight font-bold sm:text-lg">Цифровой механик</span>
      </div>
      {children}
    </header>
  )
}
