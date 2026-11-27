import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { QueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { SessionUser } from '../domain/auth'
import { ApiError } from './ports'
import type { LoginCredentials, MechanicApi } from './ports'

type AuthAction = 'login' | 'consent' | 'logout'

interface AuthSession {
  status: 'loading' | 'unavailable' | 'ready'
  user: SessionUser | null
  adminAccessDenied: boolean
  pendingAction: AuthAction | null
  denyAdminAccess(): void
  retry(): void
  login(credentials: LoginCredentials): Promise<void>
  acceptConsent(): Promise<void>
  logout(): Promise<void>
}

const AuthContext = createContext<AuthSession | null>(null)
const sessionKey = ['auth', 'session'] as const
const sessionQuery = { queryKey: sessionKey, exact: true }
const sessionChangeKey = 'mechanic:auth-session'
export const adminQueryKey = ['admin'] as const

function clearAdminCache(queryClient: QueryClient) {
  queryClient.removeQueries({ queryKey: adminQueryKey })
  const mutations = queryClient.getMutationCache()
  for (const mutation of mutations.findAll({ mutationKey: adminQueryKey })) {
    mutations.remove(mutation)
  }
}

function setAuthSession(queryClient: QueryClient, user: SessionUser | null) {
  void queryClient.cancelQueries(sessionQuery)
  clearAdminCache(queryClient)
  queryClient.setQueryData(sessionKey, user)
}

export function clearAuthSession(queryClient: QueryClient) {
  setAuthSession(queryClient, null)
}

function recheckSession(queryClient: QueryClient) {
  clearAdminCache(queryClient)
  void queryClient.resetQueries(sessionQuery)
}

function announceSessionChange() {
  try {
    window.localStorage.setItem(sessionChangeKey, `${Date.now()}-${Math.random()}`)
  } catch {
    // При недоступном localStorage сессия перепроверится при возврате на вкладку.
  }
}

export function AuthProvider({ api, children }: { api: MechanicApi; children: ReactNode }) {
  const queryClient = useQueryClient()
  const [pendingAction, setPendingAction] = useState<AuthAction | null>(null)
  const [deniedAdmin, setDeniedAdmin] = useState<string | null>(null)
  const changingSession = useRef(false)
  const session = useQuery({
    queryKey: sessionKey,
    queryFn: async ({ signal }) => {
      const user = await api.getSession(signal)
      if (!signal.aborted) {
        const previous = queryClient.getQueryData<SessionUser | null>(sessionKey)
        const keepsAdminAccess = user?.role === 'admin' && user.consentGranted
        if (previous?.role === 'admin' && (!keepsAdminAccess || user.login !== previous.login)) {
          clearAdminCache(queryClient)
        }
        setDeniedAdmin((login) => keepsAdminAccess && user.login === login ? login : null)
      }
      return user
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    retry: false,
    networkMode: 'always',
  })

  useEffect(() => {
    function sessionChanged(event: StorageEvent) {
      if (event.key !== sessionChangeKey) return
      setDeniedAdmin(null)
      recheckSession(queryClient)
    }
    window.addEventListener('storage', sessionChanged)
    return () => window.removeEventListener('storage', sessionChanged)
  }, [queryClient])

  async function changeSession(action: AuthAction, request: () => Promise<SessionUser | null>) {
    if (changingSession.current) return
    changingSession.current = true
    setPendingAction(action)
    try {
      const user = await request()
      setDeniedAdmin(null)
      setAuthSession(queryClient, user)
      announceSessionChange()
    } finally {
      changingSession.current = false
      setPendingAction(null)
    }
  }

  const auth: AuthSession = {
    status: session.isPending ? 'loading' : session.isError ? 'unavailable' : 'ready',
    user: session.data ?? null,
    adminAccessDenied: session.data?.role === 'admin' && session.data.consentGranted && session.data.login === deniedAdmin,
    pendingAction,
    denyAdminAccess() {
      const user = session.data
      // Запоздалый ответ по старой сессии не должен менять текущую.
      if (user?.role !== 'admin' || queryClient.getQueryData(sessionKey) !== user) return
      setDeniedAdmin(user.login)
      recheckSession(queryClient)
    },
    retry() {
      setDeniedAdmin(null)
      recheckSession(queryClient)
    },
    login(credentials) {
      return changeSession('login', () => api.login(credentials))
    },
    acceptConsent() {
      return changeSession('consent', async () => {
        try {
          return await api.acceptConsent()
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) return null
          throw error
        }
      })
    },
    logout() {
      return changeSession('logout', async () => {
        await api.logout()
        return null
      })
    },
  }

  return <AuthContext.Provider value={auth}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthSession {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('Компонент должен быть внутри AuthProvider.')
  return auth
}
