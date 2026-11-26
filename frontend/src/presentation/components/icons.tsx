import type { ReactNode } from 'react'

export interface IconProps {
  size?: number
  className?: string
}

function Icon({ size = 20, className, children }: IconProps & { children: ReactNode }) {
  return (
    <svg
      aria-hidden="true" className={className} width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
    >
      {children}
    </svg>
  )
}

export function IconDoc(props: IconProps) {
  return <Icon {...props}><path d="M7 3h7l4 4v14H7z M14 3v5h4 M10 12h5 M10 16h5" /></Icon>
}

export function IconMic(props: IconProps) {
  return <Icon {...props}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0 M12 18v3" /></Icon>
}

export function IconCheck(props: IconProps) {
  return <Icon {...props}><path d="m5 12 5 5 9-10" /></Icon>
}

export function IconShield(props: IconProps) {
  return <Icon {...props}><path d="m12 3 9 4v5c0 5-3.5 8.5-9 9-5.5-.5-9-4-9-9V7z M8.5 12l2.5 2.5 4.5-4.5" /></Icon>
}

export function IconBack(props: IconProps) {
  return <Icon {...props}><path d="m15 18-6-6 6-6" /></Icon>
}

export function IconSearch(props: IconProps) {
  return <Icon {...props}><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></Icon>
}

export function IconClose(props: IconProps) {
  return <Icon {...props}><path d="m6 6 12 12 M18 6 6 18" /></Icon>
}

export function IconLock(props: IconProps) {
  return <Icon {...props}><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3 M12 14v3" /></Icon>
}

export function IconWave(props: IconProps) {
  return <Icon {...props}><path d="M2 12h4l2-5 4 10 2-5h8" strokeWidth="2.4" /></Icon>
}
