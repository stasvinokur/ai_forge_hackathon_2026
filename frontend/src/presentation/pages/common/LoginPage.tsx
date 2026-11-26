import { useState } from 'react'
import type { FormEvent } from 'react'
import { useAuth } from '../../../application/auth'
import { ApiError } from '../../../application/ports'
import { Button } from '../../components/Button'
import { IconLock } from '../../components/icons'
import { Panel } from '../../components/Panel'

function loginError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Неверный логин или пароль.'
    if (error.status === 429) return 'Слишком много попыток входа. Попробуйте позже.'
  }
  return 'Не удалось войти. Попробуйте ещё раз.'
}

export function LoginPage() {
  const { login, pendingAction } = useAuth()
  const [error, setError] = useState<string | null>(null)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pendingAction) return
    const form = new FormData(event.currentTarget)
    setError(null)
    login({ login: String(form.get('login')).trim(), password: String(form.get('password')) })
      .catch((error: unknown) => setError(loginError(error)))
  }

  return (
    <Panel as="main" className="grid gap-6">
      <div className="grid gap-4">
        <span className="grid size-12 place-items-center rounded-[14px] border border-warn-line bg-warn-bg text-accent">
          <IconLock size={24} />
        </span>
        <h1 className="display-heading text-2xl leading-tight font-semibold">Вход в систему</h1>
      </div>
      <form className="grid gap-4" onSubmit={submit}>
        <label className="grid gap-2 text-sm font-bold text-text-2">
          Логин
          <input className="field min-h-[52px] font-medium text-text" name="login" autoComplete="username" autoCapitalize="none" spellCheck={false} required />
        </label>
        <label className="grid gap-2 text-sm font-bold text-text-2">
          Пароль
          <input className="field min-h-[52px] font-medium text-text" name="password" type="password" autoComplete="current-password" required />
        </label>
        {error && <p role="alert" className="rounded-xl border border-danger-line bg-danger-bg px-3 py-2 text-sm text-danger-text">{error}</p>}
        <Button size="lg" className="mt-1" type="submit" disabled={pendingAction !== null}>
          {pendingAction === 'login' ? 'Входим…' : 'Войти'}
        </Button>
      </form>
    </Panel>
  )
}
