import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { QueryClient } from '@tanstack/react-query'
import { createContext, useContext, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { SessionUser } from '../domain/auth'
import { ApiError } from './ports'
import type { LoginCredentials, MechanicApi } from './ports'

type AuthAction = 'login' | 'consent' | 'logout'

interface AuthSession {
  status: 'loading' | 'unavailable' | 'ready'
  user: SessionUser | null
  pendingAction: AuthAction | null
  retry(): void
  login(credentials: LoginCredentials): Promise<void>
  acceptConsent(): Promise<void>
  logout(): Promise<void>
}

const AuthContext = createContext<AuthSession | null>(null)
const sessionKey = ['auth', 'session'] as const

export function clearAuthSession(queryClient: QueryClient) {
  queryClient.setQueryData(sessionKey, null)
}

export function AuthProvider({ api, children }: { api: MechanicApi; children: ReactNode }) {
  const queryClient = useQueryClient()
  const [pendingAction, setPendingAction] = useState<AuthAction | null>(null)
  const changingSession = useRef(false)
  const session = useQuery({
    queryKey: sessionKey,
    queryFn: ({ signal }) => api.getSession(signal),
    staleTime: Infinity,
    retry: false,
    networkMode: 'always',
  })

  async function changeSession(action: AuthAction, request: () => Promise<SessionUser | null>) {
    if (changingSession.current) return
    changingSession.current = true
    setPendingAction(action)
    try {
      queryClient.setQueryData(sessionKey, await request())
    } finally {
      changingSession.current = false
      setPendingAction(null)
    }
  }

  const auth: AuthSession = {
    status: session.isPending || session.isFetching ? 'loading' : session.isError ? 'unavailable' : 'ready',
    user: session.data ?? null,
    pendingAction,
    retry() {
      // При throwOnError: false TanStack Query передаёт ошибку через состояние запроса.
      void session.refetch({ throwOnError: false })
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
