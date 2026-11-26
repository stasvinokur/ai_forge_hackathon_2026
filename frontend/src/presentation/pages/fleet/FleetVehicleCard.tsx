import { Link } from 'react-router'
import { formatDelayCostChip, formatRubles } from '../../../domain/costs'
import type { VehiclePartsCost } from '../../../domain/costs'
import type { FleetVehicle } from '../../../domain/fleet'
import { ticketReconciliationLabel } from '../../../domain/ticket'
import { triagePresentation } from '../../../domain/vehicle'
import { Plate } from '../../components/Plate'
import { Sparkline } from '../../components/Sparkline'
import { StatusPill } from '../../components/StatusPill'
import { triageTone } from './fleetStyles'

const decimal = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 4 })
const chip = 'max-w-full rounded-lg px-2.5 py-1 text-xs font-bold wrap-anywhere'
const cardBorder = {
  normal: 'border-line',
  attention: 'border-warn-line/65',
  quarantine: 'border-danger-line',
  in_repair: 'border-info-line',
}

export function FleetVehicleCard({ vehicle, partsCost }: {
  vehicle: FleetVehicle
  partsCost?: VehiclePartsCost
}) {
  const { last_anomaly_type: code, last_anomaly_score: signal, ticket_ids, needs_toir_check, repeat_codes } = vehicle
  const scores = vehicle.recent_scores.map(({ anomaly_score }) => anomaly_score)
  const reading = [code, signal === null ? null : decimal.format(signal)].filter(Boolean).join(' · ')
  const tone = triageTone[vehicle.triage]

  return (
    <li className={`relative grid min-w-0 content-start gap-3 rounded-[20px] border bg-panel p-4 wrap-anywhere hover:border-muted focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent ${cardBorder[vehicle.triage]}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <Link
          aria-label={vehicle.vehicle_id}
          className="inline-flex min-h-11 min-w-11 max-w-full items-center after:absolute after:inset-0 focus-visible:outline-none"
          to={`/fleet/${encodeURIComponent(vehicle.vehicle_id)}`}
        >
          <Plate vehicleId={vehicle.vehicle_id} size="sm" />
        </Link>
        <StatusPill tone={tone}>{triagePresentation[vehicle.triage].label}</StatusPill>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
        <div className="min-w-0 flex-[1_1_8.5rem]">
          <p className="leading-snug font-extrabold hyphens-auto wrap-break-word">{vehicle.reason}</p>
          <p className="mt-1 text-xs text-muted">{vehicle.model ?? vehicle.make} · Двигатель {vehicle.engine_model}</p>
        </div>
        {(reading || scores.length > 0) && (
          <div className="ml-auto grid justify-items-end gap-0.5">
            {reading && <p className="font-mono text-xs text-text-2">{reading}</p>}
            {scores.length > 0 && <Sparkline scores={scores} threshold={0.5} tone={tone} />}
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
        {ticket_ids.length > 0 && (
          <span className={`${chip} bg-info-bg font-mono text-info-text`}>Заявки · {ticket_ids.join(', ')}</span>
        )}
        {needs_toir_check && <StatusPill tone="warn">{ticketReconciliationLabel}</StatusPill>}
        {!ticket_ids.length && !needs_toir_check && <p className="text-xs text-muted">Заявок нет</p>}
        <p className={repeat_codes.length ? `${chip} bg-line-soft font-mono text-text-2` : 'text-xs text-muted'}>
          Повторы кодов · {repeat_codes.join(', ') || 'нет'}
        </p>
        {partsCost && (
          <p className={`${chip} flex flex-wrap items-baseline gap-x-1.5 bg-warn-bg text-warn-text`}>
            <span>≈ {formatRubles(partsCost.rubles)} детали</span>
            {partsCost.hasReference && (
              <>
                <span aria-hidden="true">· ~ ориентир</span>
                <span className="sr-only">Сумма включает ориентиры ЕИС</span>
              </>
            )}
          </p>
        )}
        {vehicle.delay_cost && (
          <p className={`${chip} bg-danger-deep text-danger-text`}>{formatDelayCostChip(vehicle.delay_cost)}</p>
        )}
      </div>
    </li>
  )
}
