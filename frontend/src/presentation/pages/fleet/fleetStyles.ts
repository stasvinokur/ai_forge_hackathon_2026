import type { Triage } from '../../../domain/vehicle'
import type { StatusTone } from '../../components/statusTone'

export const fleetTitle = 'display-heading min-w-0 text-2xl leading-tight font-semibold sm:text-[34px]'
export const fleetSectionTitle = 'display-heading text-base leading-snug font-semibold sm:text-xl'
export const fleetLink = 'text-accent-hover underline decoration-accent-hover/55 underline-offset-4 hover:decoration-current'

export const triageTone = {
  normal: 'ok',
  attention: 'warn',
  quarantine: 'danger',
  in_repair: 'info',
} satisfies Record<Triage, StatusTone>
