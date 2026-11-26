export const statusTone = {
  danger: { color: 'var(--color-danger)', pill: 'bg-danger-bg text-danger-text' },
  warn: { color: 'var(--color-accent)', pill: 'bg-warn-bg text-warn-text' },
  ok: { color: 'var(--color-ok)', pill: 'bg-ok-bg text-ok-text' },
  info: { color: 'var(--color-info)', pill: 'bg-info-bg text-info-text' },
  neutral: { color: 'var(--color-neutral)', pill: 'bg-neutral/14 text-text-2' },
}

export type StatusTone = keyof typeof statusTone
