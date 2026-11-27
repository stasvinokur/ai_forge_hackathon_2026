import { Navigate, Outlet } from 'react-router'
import { useAuth } from '../../application/auth'
import type { Role } from '../../domain/auth'

type Access = Role | 'login' | 'consent' | 'start' | 'workshop'

const roleStart: Record<Role, string> = { mechanic: '/mechanic', chief: '/fleet', admin: '/admin' }

export function AuthGuard({ access }: { access: Access }) {
  const { status, user, retry } = useAuth()

  if (status === 'loading') return <main className="panel" role="status">Проверяем вход…</main>
  if (status === 'unavailable') {
    return (
      <main className="panel">
        <p role="alert">Не удалось проверить вход. Попробуйте ещё раз.</p>
        <button className="primary-button mt-4" onClick={retry}>Повторить</button>
      </main>
    )
  }

  if (!user) return access === 'login' ? <Outlet /> : <Navigate to="/login" replace />
  if (!user.consentGranted) {
    return access === 'consent' ? <Outlet /> : <Navigate to="/consent" replace />
  }

  return access === user.role || (access === 'workshop' && user.role !== 'admin')
    ? <Outlet />
    : <Navigate to={roleStart[user.role]} replace />
}
