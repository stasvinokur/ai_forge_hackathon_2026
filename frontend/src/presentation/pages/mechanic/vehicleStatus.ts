import type { MechanicVehicleStatus } from '../../../domain/mechanicVehicle'
import { checkStatusLabel, triagePresentation } from '../../../domain/vehicle'
import type { StatusTone } from '../../components/statusTone'

export const vehicleStatusView = {
  quarantine: { label: triagePresentation.quarantine.label, tone: 'danger' },
  attention: { label: triagePresentation.attention.label, tone: 'warn' },
  normal: { label: triagePresentation.normal.label, tone: 'ok' },
  in_repair: { label: triagePresentation.in_repair.label, tone: 'info' },
  check_failed: { label: checkStatusLabel.check_failed, tone: 'neutral' },
  unchecked: { label: 'Нет проверок', tone: 'neutral' },
} satisfies Record<MechanicVehicleStatus, { label: string; tone: StatusTone }>
