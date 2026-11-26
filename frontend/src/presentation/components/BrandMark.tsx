import { IconWave } from './icons'

interface BrandMarkProps {
  size?: 'sm' | 'md' | 'lg'
}

const sizes = {
  sm: { frame: 'size-[30px] rounded-[9px]', icon: 18 },
  md: { frame: 'size-9 rounded-[11px]', icon: 22 },
  lg: { frame: 'size-10 rounded-xl', icon: 24 },
}

export function BrandMark({ size = 'md' }: BrandMarkProps) {
  const { frame, icon } = sizes[size]

  return (
    <span aria-hidden="true" className={`inline-grid shrink-0 place-items-center bg-accent text-accent-ink ${frame}`}>
      <IconWave size={icon} />
    </span>
  )
}
