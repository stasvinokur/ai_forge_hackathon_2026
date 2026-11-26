export function VoiceInputButton({ status, disabled, start, stop, cancel }: {
  status: 'idle' | 'recording' | 'pending'
  disabled: boolean
  start: () => void
  stop: () => void
  cancel: () => void
}) {
  const classes = 'shrink-0'

  if (status === 'recording') {
    return <Button variant="outline" className={classes} onClick={stop}>Остановить</Button>
  }
  if (status === 'pending') {
    return <Button variant="outline" className={classes} onClick={cancel}>Отмена</Button>
  }
  return (
    <Button
      className="size-14 shrink-0 rounded-[18px] p-0"
      aria-label="Голосовой ввод"
      title="Голосовой ввод"
      disabled={disabled}
      onClick={start}
    >
      <IconMic size={24} />
    </Button>
  )
}
import { Button } from '../../components/Button'
import { IconMic } from '../../components/icons'
