import { plateParts } from '../../domain/vehicle'

interface PlateProps {
  vehicleId: string
  size?: 'lg' | 'sm'
}

export function Plate({ vehicleId, size = 'sm' }: PlateProps) {
  const { letters1, digits, letters2, region, label } = plateParts(vehicleId)
  const large = size === 'lg'
  const frame = 'inline-flex w-fit max-w-full items-stretch border-2 border-[#111] bg-[#f4f4f2] align-middle font-mono font-bold text-[#111]'
  const dimensions = large ? 'min-h-10 rounded-md' : 'min-h-8 rounded-[5px]'

  return (
    <span role="img" aria-label={`Госномер ${label}`} className={`${frame} ${dimensions}`}>
      <span className={large
        ? 'inline-flex min-w-0 items-center gap-1 px-2.5 text-[22px] leading-none tracking-[.02em]'
        : 'inline-flex min-w-0 items-center gap-[3px] px-2 text-[17px] leading-none'}>
        {region ? (
          <>
            {letters1}<span className={large ? 'text-[26px]' : 'text-xl leading-none'}>{digits}</span>{letters2}
          </>
        ) : <span className="wrap-anywhere whitespace-pre-wrap">{label}</span>}
      </span>
      {region && (
        <span className={`flex shrink-0 flex-col items-center justify-center border-l-2 border-current leading-none ${large ? 'px-[7px] text-[17px]' : 'px-[5px] text-xs'}`}>
          {region}
          <span className={`flex items-center gap-0.5 tracking-[.08em] ${large ? 'text-[7px]' : 'text-[6px]'}`}>
            RUS
            <svg aria-hidden="true" width="9" height="6" viewBox="0 0 9 6">
              <path fill="#fff" d="M0 0h9v2H0z" />
              <path fill="#1e4fd8" d="M0 2h9v2H0z" />
              <path fill="#e0262c" d="M0 4h9v2H0z" />
              <rect x=".25" y=".25" width="8.5" height="5.5" fill="none" stroke="currentColor" strokeWidth=".5" />
            </svg>
          </span>
        </span>
      )}
    </span>
  )
}
