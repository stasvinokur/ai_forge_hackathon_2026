import { useId } from 'react'
import {
  delayCostShares, formatCompactRubles, formatFailureEvidence, formatLaborRate, formatPlannedParts,
  formatPlannedRepair, formatRubles,
} from '../../../domain/costs'
import type { CostTicket } from '../../../domain/costs'
import { externalHttpLink } from '../../../domain/externalLink'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { fleetLink } from './fleetStyles'

const nodeGenitive = new Map([
  ['двигатель', 'двигателя'],
  ['генератор', 'генератора'],
  ['турбокомпрессор', 'турбокомпрессора'],
  ['компрессор пневмотормозов', 'компрессора пневмотормозов'],
  ['насос ГУР', 'насоса ГУР'],
])

function CostBar({ share, hero, failure = false }: { share: number | null; hero: boolean; failure?: boolean }) {
  return (
    <div aria-hidden="true" className={`min-w-0 overflow-hidden rounded-md bg-inset/70 ${hero ? 'h-5 sm:h-6' : 'h-3'}`}>
      {share !== null && share > 0 && (
        <div
          className={`h-full min-w-3 rounded-md motion-safe:animate-grow ${failure ? 'bg-linear-to-r from-danger to-stamp' : 'bg-ok'}`}
          style={{ width: `${share * 100}%` }}
        />
      )}
    </div>
  )
}

export function DelayCostComparison({ ticket, hero = false }: { ticket: CostTicket; hero?: boolean }) {
  const titleId = useId()
  const estimate = ticket.delay_cost
  if (!estimate?.failure) return null

  const { basis, failed_node, failure, labor_rate, note, planned_parts_rub } = estimate
  const planned = ticket.priced_count > 0 ? planned_parts_rub : null
  const shares = delayCostShares(planned, failure.median)
  const contracts = failure.contracts.flatMap(({ contract_no, eis_url }) => {
    const href = externalHttpLink(eis_url)
    return href ? [{ number: contract_no, href }] : []
  }).slice(0, hero ? 1 : 3)
  const rowClass = 'grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 sm:grid-cols-[minmax(10rem,14rem)_minmax(0,1fr)_9rem]'

  return (
    <Panel as="section" tone="danger" aria-labelledby={titleId} className={`grid wrap-anywhere ${hero ? 'gap-5' : 'gap-3'}`}>
      <header className="grid min-w-0 gap-2">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          {hero ? (
            <SectionLabel as="h2" id={titleId}><span className="text-danger-text">Цена промедления</span></SectionLabel>
          ) : <h4 id={titleId} className="font-bold text-danger-text">Цена промедления</h4>}
          {hero && (
            <p className="font-mono text-xs font-bold text-text-2">{ticket.vehicle_id} · {ticket.anomaly_type}</p>
          )}
        </div>
        {hero && (
          <p className="display-heading grid gap-1 text-[clamp(1rem,4.6vw,1.125rem)] leading-snug font-semibold sm:text-2xl">
            <span>Ремонт сейчас — {formatPlannedParts(planned_parts_rub, ticket)}</span>
            <span>Отказ {nodeGenitive.get(failed_node) ?? `узла «${failed_node}»`} — около <span className="text-danger-text">{formatCompactRubles(failure.median)}</span></span>
          </p>
        )}
      </header>
      <dl className={`grid min-w-0 ${hero ? 'gap-4' : 'gap-2.5 text-sm'}`}>
        <div className={rowClass}>
          <dt className="min-w-0 font-bold">Плановый ремонт сейчас</dt>
          <dd className={`col-start-2 row-start-1 min-w-0 max-w-32 text-right font-mono font-bold sm:col-start-3 sm:max-w-none ${planned === null ? 'text-muted' : 'text-ok-text'}`}>
            {planned === null ? '—' : formatRubles(planned)}
          </dd>
          <dd className="col-span-2 row-start-2 min-w-0 sm:col-span-1 sm:col-start-2 sm:row-start-1">
            <CostBar share={shares.planned} hero={hero} />
          </dd>
          <dd className="col-span-full text-sm text-muted">
            {hero ? `Работа по нормам (${formatLaborRate(labor_rate)})` : formatPlannedRepair(estimate, ticket)}
          </dd>
        </div>
        <div className={rowClass}>
          <dt className="min-w-0 font-bold">При отказе узла ({failed_node})</dt>
          <dd className="col-start-2 row-start-1 min-w-0 max-w-32 text-right font-mono font-bold text-danger-text sm:col-start-3 sm:max-w-none">
            ≈ {formatRubles(failure.median)}
          </dd>
          <dd className="col-span-2 row-start-2 min-w-0 sm:col-span-1 sm:col-start-2 sm:row-start-1">
            <CostBar share={shares.failure} hero={hero} failure />
          </dd>
          <dd className="col-span-full flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm text-text-2">
            <span>{formatFailureEvidence(failure)}</span>
            {failure.n < 3 && <span className="rounded-lg bg-warn-bg px-2 py-0.5 text-xs font-bold text-warn-text">мало данных</span>}
          </dd>
        </div>
      </dl>
      <footer className="grid min-w-0 gap-1 border-t border-danger-line pt-3 text-sm">
        <p className="text-text-2">{basis}</p>
        {contracts.length > 0 && (
          <ul className="flex flex-wrap gap-x-3">
            {contracts.map(({ number, href }) => (
              <li key={number} className="min-w-0">
                <a className={`inline-flex min-h-11 min-w-11 items-center font-mono text-xs ${fleetLink}`} href={href} target="_blank" rel="noopener noreferrer">
                  {hero ? 'Карточка ЕИС' : `Контракт ЕИС № ${number}`}
                </a>
              </li>
            ))}
          </ul>
        )}
        <p className="text-muted">{note}</p>
      </footer>
    </Panel>
  )
}
