import { citationPageKey, formatCitation } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'

export function CitationChip({ target, open }: { target: CitationTarget; open: (target: CitationTarget) => void }) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      className="secondary-button max-w-full px-3 text-left text-sm text-sky-200 wrap-anywhere"
      onClick={() => open(target)}
    >
      {formatCitation(target.citation)}
    </button>
  )
}

export function SourceChips({ targets, open, label = 'Источники ответа' }: {
  targets: CitationTarget[]
  open: (target: CitationTarget) => void
  label?: string
}) {
  return (
    <ul className="flex min-w-0 flex-wrap gap-2" aria-label={label}>
      {targets.map((target) => (
        <li key={citationPageKey(target.citation)} className="max-w-full">
          <CitationChip target={target} open={open} />
        </li>
      ))}
    </ul>
  )
}
