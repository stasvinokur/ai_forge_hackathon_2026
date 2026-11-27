import { useState } from 'react'
import type { FormEvent } from 'react'
import { useAuth } from '../../../application/auth'
import { Button } from '../../components/Button'
import { IconShield } from '../../components/icons'
import { Panel } from '../../components/Panel'

export function ConsentPage() {
  const { acceptConsent, pendingAction } = useAuth()
  const [accepted, setAccepted] = useState(false)
  const [error, setError] = useState(false)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!accepted || pendingAction) return
    setError(false)
    acceptConsent().catch(() => setError(true))
  }

  return (
    <Panel as="main" className="grid gap-4">
      <span className="grid size-12 place-items-center rounded-[14px] border border-warn-line bg-warn-bg text-accent">
        <IconShield size={24} />
      </span>
      <h1 className="display-heading text-xl leading-tight font-semibold sm:text-2xl">Согласие на обработку персональных данных</h1>
      <p className="leading-relaxed text-text-2">
        Система обрабатывает ваш логин и роль для входа и учёта действий.
        Вопросы к помощнику сохраняются в журнале и в истории машины.
        Журнал доступен главному механику и администратору, а история чата по машине — всей бригаде.
        {' '}Администратор видит подробности работы помощника по запросу.
        {' '}IP-адрес, браузер и открытые экраны записываются в журнал посещений, его видит только администратор.
        Для работы в системе подтвердите согласие на обработку этих данных
        в соответствии с Федеральным законом № 152-ФЗ «О персональных данных».
      </p>
      <form className="mt-2 grid gap-4" onSubmit={submit}>
        <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-[14px] border border-line bg-inset p-3 font-semibold">
          <input
            className="size-5 shrink-0 accent-accent"
            type="checkbox"
            checked={accepted}
            onChange={(event) => setAccepted(event.currentTarget.checked)}
            required
          />
          Согласен на обработку персональных данных
        </label>
        {error && <p role="alert" className="rounded-xl border border-danger-line bg-danger-bg px-3 py-2 text-sm text-danger-text">Не удалось сохранить согласие. Попробуйте ещё раз.</p>}
        <Button size="lg" type="submit" disabled={!accepted || pendingAction !== null}>
          {pendingAction === 'consent' ? 'Сохраняем…' : 'Подтвердить согласие'}
        </Button>
      </form>
    </Panel>
  )
}
