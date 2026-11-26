import { useState } from 'react'
import type { FormEvent } from 'react'
import { useAuth } from '../../../application/auth'
import { ApiError } from '../../../application/ports'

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
    <main className="panel">
      <h1 className="page-title">Вход в систему</h1>
      <form className="mt-6 grid gap-4" onSubmit={submit}>
        <label className="grid gap-2">
          Логин
          <input className="field" name="login" autoComplete="username" autoCapitalize="none" spellCheck={false} required />
        </label>
        <label className="grid gap-2">
          Пароль
          <input className="field" name="password" type="password" autoComplete="current-password" required />
        </label>
        {error && <p role="alert" className="text-red-300">{error}</p>}
        <button className="primary-button" type="submit" disabled={pendingAction !== null}>
          {pendingAction === 'login' ? 'Входим…' : 'Войти'}
        </button>
      </form>
    </main>
  )
}
