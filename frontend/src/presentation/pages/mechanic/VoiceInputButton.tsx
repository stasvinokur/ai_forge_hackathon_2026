export function VoiceInputButton({ status, disabled, start, stop, cancel }: {
  status: 'idle' | 'recording' | 'pending'
  disabled: boolean
  start: () => void
  stop: () => void
  cancel: () => void
}) {
  const classes = 'secondary-button shrink-0 px-3 text-sm'

  if (status === 'recording') {
    return <button type="button" className={classes} onClick={stop}>Остановить</button>
  }
  if (status === 'pending') {
    return <button type="button" className={classes} onClick={cancel}>Отмена</button>
  }
  return (
    <button
      type="button"
      className={classes}
      aria-label="Голосовой ввод"
      title="Голосовой ввод"
      disabled={disabled}
      onClick={start}
    >
      <span aria-hidden="true" className="text-lg leading-none">🎙</span>
    </button>
  )
}
