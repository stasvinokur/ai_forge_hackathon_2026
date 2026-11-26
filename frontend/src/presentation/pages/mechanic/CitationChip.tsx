import { citationPageKey, formatCitation } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'
import { IconDoc } from '../../components/icons'

interface CitationChipProps {
  target: CitationTarget
  open: (target: CitationTarget) => void
  tone?: 'default' | 'paper'
}

export function CitationChip({ target, open, tone = 'default' }: CitationChipProps) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      className={`inline-flex min-h-11 min-w-11 max-w-full cursor-pointer items-center gap-1.5 rounded-lg border border-line bg-line-soft px-2.5 py-2 text-left font-mono text-xs font-bold text-accent-hover hover:border-accent wrap-anywhere ${tone === 'paper' ? 'focus-visible:outline-paper-ink' : ''}`}
      onClick={() => open(target)}
    >
      <IconDoc size={16} className="shrink-0" />
      <span>{formatCitation(target.citation)}</span>
    </button>
  )
}

export function SourceChips({ targets, open, tone, label = 'Источники ответа' }: Pick<CitationChipProps, 'open' | 'tone'> & {
  targets: CitationTarget[]
  label?: string
}) {
  return (
    <ul className="flex min-w-0 flex-wrap gap-2" aria-label={label}>
      {targets.map((target) => (
        <li key={citationPageKey(target.citation)} className="max-w-full">
          <CitationChip target={target} open={open} tone={tone} />
        </li>
      ))}
    </ul>
  )
}
