import { useState } from 'react'
import type { FormEvent } from 'react'
import { useAuth } from '../../../application/auth'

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
    <main className="panel">
      <h1 className="page-title">Согласие на обработку персональных данных</h1>
      <p className="mt-3 text-slate-300">
        Система обрабатывает ваш логин и роль для входа и учёта действий.
        Вопросы к помощнику сохраняются в журнале и в истории машины.
        Журнал доступен главному механику, а история чата по машине — всей бригаде.
        Для работы в системе подтвердите согласие на обработку этих данных
        в соответствии с Федеральным законом № 152-ФЗ «О персональных данных».
      </p>
      <form className="mt-5 grid gap-4" onSubmit={submit}>
        <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-slate-600 p-3">
          <input
            className="size-5 shrink-0 accent-amber-400"
            type="checkbox"
            checked={accepted}
            onChange={(event) => setAccepted(event.currentTarget.checked)}
            required
          />
          Согласен на обработку персональных данных
        </label>
        {error && <p role="alert" className="text-red-300">Не удалось сохранить согласие. Попробуйте ещё раз.</p>}
        <button className="primary-button" type="submit" disabled={!accepted || pendingAction !== null}>
          {pendingAction === 'consent' ? 'Сохраняем…' : 'Подтвердить согласие'}
        </button>
      </form>
    </main>
  )
}
