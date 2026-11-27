import { useEffect, useRef } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'
import { useAuth } from '../../application/auth'
import type { MechanicApi } from '../../application/ports'
import type { Role } from '../../domain/auth'
import { UserMenu } from './UserMenu'

type Access = Role | 'login' | 'consent' | 'start' | 'workshop'

const roleStart: Record<Role, string> = { mechanic: '/mechanic', chief: '/fleet', admin: '/admin' }

type RecordPageview = MechanicApi['recordPageview']

function TrackedOutlet({ recordPageview }: { recordPageview?: RecordPageview }) {
  const { pathname } = useLocation()
  const lastPath = useRef<string | null>(null)
  useEffect(() => {
    if (!recordPageview || lastPath.current === pathname) return
    lastPath.current = pathname
    void recordPageview(pathname).catch(() => undefined)
  }, [pathname, recordPageview])
  return <Outlet />
}

export function AuthGuard({ access, recordPageview }: { access: Access; recordPageview?: RecordPageview }) {
  const { status, user, adminAccessDenied, retry } = useAuth()
  const accessDenied = access === 'admin' && adminAccessDenied

  if (status === 'loading') return <main className="panel" role="status">Проверяем вход…</main>
  if (status === 'unavailable' || accessDenied) {
    return (
      <main className="panel">
        {accessDenied && <UserMenu />}
        <p role="alert">{accessDenied ? 'Нет доступа к администрированию.' : 'Не удалось проверить вход. Попробуйте ещё раз.'}</p>
        <button className="primary-button mt-4" onClick={retry}>Повторить</button>
      </main>
    )
  }

  if (!user) return access === 'login' ? <Outlet /> : <Navigate to="/login" replace />
  if (!user.consentGranted) {
    return access === 'consent' ? <TrackedOutlet recordPageview={recordPageview} /> : <Navigate to="/consent" replace />
  }

  return access === user.role || (access === 'workshop' && user.role !== 'admin')
    ? <TrackedOutlet recordPageview={recordPageview} />
    : <Navigate to={roleStart[user.role]} replace />
}
