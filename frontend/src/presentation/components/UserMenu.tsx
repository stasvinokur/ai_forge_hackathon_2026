import { useState } from 'react'
import { useAuth } from '../../application/auth'
import type { Role } from '../../domain/auth'
import { Button } from './Button'

const roleLabel: Record<Role, string> = { mechanic: 'Механик', chief: 'Главный механик', admin: 'Администратор' }

export function UserMenu() {
  const { user, logout, pendingAction } = useAuth()
  const [error, setError] = useState(false)
  if (!user) return null

  function signOut() {
    setError(false)
    logout().catch(() => setError(true))
  }

  return (
    <div className="w-full min-w-0 sm:w-auto sm:max-w-full">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0 wrap-anywhere sm:text-right">
          <p className="text-sm font-bold">{user.login}</p>
          <p className="text-xs text-muted">{roleLabel[user.role]}</p>
        </div>
        <Button variant="outline" className="shrink-0" onClick={signOut} disabled={pendingAction !== null}>
          {pendingAction === 'logout' ? 'Выходим…' : 'Выйти'}
        </Button>
      </div>
      {error && <p className="mt-2 text-sm text-danger-text" role="alert">Не удалось выйти. Попробуйте ещё раз.</p>}
    </div>
  )
}
