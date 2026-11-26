import { useState } from 'react'
import { useAuth } from '../../application/auth'
import type { Role } from '../../domain/auth'

const roleLabel: Record<Role, string> = { mechanic: 'Механик', chief: 'Главный механик' }

export function UserMenu() {
  const { user, logout, pendingAction } = useAuth()
  const [error, setError] = useState(false)
  if (!user) return null

  function signOut() {
    setError(false)
    logout().catch(() => setError(true))
  }

  return (
    <div className="min-w-0 rounded-xl border border-slate-700 px-3 py-2">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0 break-words">
          <p className="font-medium">{user.login}</p>
          <p className="text-sm text-slate-300">{roleLabel[user.role]}</p>
        </div>
        <button className="secondary-button shrink-0" onClick={signOut} disabled={pendingAction !== null}>
          {pendingAction === 'logout' ? 'Выходим…' : 'Выйти'}
        </button>
      </div>
      {error && <p className="mt-2 text-red-300" role="alert">Не удалось выйти. Попробуйте ещё раз.</p>}
    </div>
  )
}
