import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense, useState } from 'react'
import { BrowserRouter, Outlet, Route, Routes, useMatch } from 'react-router'
import { AuthProvider, clearAuthSession } from '../application/auth'
import type { MechanicApi } from '../application/ports'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { createBrowserSpeechInput } from '../infrastructure/speech/browserSpeechInput'
import { AuthGuard } from '../presentation/components/AuthGuard'
import { UserMenu } from '../presentation/components/UserMenu'
import { ConsentPage } from '../presentation/pages/common/ConsentPage'
import { LoginPage } from '../presentation/pages/common/LoginPage'
import { AuditLogPage } from '../presentation/pages/fleet/AuditLogPage'
import { CostsPage } from '../presentation/pages/fleet/CostsPage'
import { FleetLayout } from '../presentation/pages/fleet/FleetLayout'
import { FleetOverviewPage } from '../presentation/pages/fleet/FleetOverviewPage'
import { VehiclePage } from '../presentation/pages/mechanic/VehiclePage'
import { VehicleSelectPage } from '../presentation/pages/mechanic/VehicleSelectPage'

const speechInput = createBrowserSpeechInput()
const FleetVehiclePage = lazy(() => import('../presentation/pages/fleet/FleetVehiclePage'))

function AppFrame() {
  const fleet = useMatch('/fleet/*')
  const vehicle = useMatch('/mechanic/:vehicleId')
  const width = fleet ? 'max-w-7xl' : vehicle ? 'max-w-3xl' : 'max-w-lg'
  return (
    <div className={`mx-auto grid min-w-0 gap-4 px-4 py-5 sm:px-6 sm:py-8 ${width}`}>
      <header className={fleet || vehicle ? 'grid gap-4 sm:flex sm:items-center sm:justify-between' : 'grid gap-4'}>
        <div className="flex items-center gap-3 font-semibold">
          <img src="/icon-192.png" alt="" className="size-9 rounded-lg" />
          Цифровой механик
        </div>
        <UserMenu />
      </header>
      <Outlet />
    </div>
  )
}

export function App({ api: providedApi }: { api?: MechanicApi }) {
  const [queryClient] = useState(() => new QueryClient())
  const [mechanicApi] = useState(() => createMechanicApi(fetch, () => clearAuthSession(queryClient)))
  const api = providedApi ?? mechanicApi
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider api={api}>
        <BrowserRouter>
          <Routes>
            <Route element={<AppFrame />}>
              <Route element={<AuthGuard access="login" />}>
                <Route path="/login" element={<LoginPage />} />
              </Route>
              <Route element={<AuthGuard access="consent" />}>
                <Route path="/consent" element={<ConsentPage />} />
              </Route>
              <Route element={<AuthGuard access="mechanic" />}>
                <Route path="/mechanic" element={<VehicleSelectPage api={api} />} />
              </Route>
              <Route element={<AuthGuard access="workshop" />}>
                <Route path="/mechanic/:vehicleId" element={<VehiclePage api={api} speechInput={speechInput} />} />
              </Route>
              <Route element={<AuthGuard access="chief" />}>
                <Route path="/fleet" element={<FleetLayout />}>
                  <Route index element={<FleetOverviewPage api={api} />} />
                  <Route path="costs" element={<CostsPage api={api} />} />
                  <Route path="audit" element={<AuditLogPage api={api} />} />
                  <Route path=":vehicleId" element={(
                    <Suspense fallback={<p role="status">Загружаем карточку машины…</p>}>
                      <FleetVehiclePage api={api} />
                    </Suspense>
                  )} />
                </Route>
              </Route>
              <Route path="*" element={<AuthGuard access="start" />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
}
