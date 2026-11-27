import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense, useState } from 'react'
import { BrowserRouter, Outlet, Route, Routes, useMatch } from 'react-router'
import { AuthProvider, clearAuthSession } from '../application/auth'
import type { MechanicApi } from '../application/ports'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { createBrowserSpeechInput } from '../infrastructure/speech/browserSpeechInput'
import { AppHeader } from '../presentation/components/AppHeader'
import { AuthGuard } from '../presentation/components/AuthGuard'
import { UserMenu } from '../presentation/components/UserMenu'
import { AdminAccessPage } from '../presentation/pages/admin/AdminAccessPage'
import { AdminLayout } from '../presentation/pages/admin/AdminLayout'
import { AdminRequestPage } from '../presentation/pages/admin/AdminRequestPage'
import { AdminRequestsPage } from '../presentation/pages/admin/AdminRequestsPage'
import { AdminSignalsPage } from '../presentation/pages/admin/AdminSignalsPage'
import { AdminSummaryPage } from '../presentation/pages/admin/AdminSummaryPage'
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
      <AppHeader>
        <UserMenu />
      </AppHeader>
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
            <Route element={<AuthGuard access="admin" recordPageview={api.recordPageview} />}>
              <Route path="/admin" element={<AdminLayout />}>
                <Route index element={<AdminSignalsPage api={api} />} />
                <Route path="requests" element={<AdminRequestsPage api={api} />} />
                <Route path="requests/:id" element={<AdminRequestPage api={api} />} />
                <Route path="summary" element={<AdminSummaryPage api={api} />} />
                <Route path="access" element={<AdminAccessPage api={api} />} />
              </Route>
            </Route>
            <Route element={<AppFrame />}>
              <Route element={<AuthGuard access="login" />}>
                <Route path="/login" element={<LoginPage />} />
              </Route>
              <Route element={<AuthGuard access="consent" recordPageview={api.recordPageview} />}>
                <Route path="/consent" element={<ConsentPage />} />
              </Route>
              <Route element={<AuthGuard access="mechanic" recordPageview={api.recordPageview} />}>
                <Route path="/mechanic" element={<VehicleSelectPage api={api} />} />
              </Route>
              <Route element={<AuthGuard access="workshop" recordPageview={api.recordPageview} />}>
                <Route path="/mechanic/:vehicleId" element={<VehiclePage api={api} speechInput={speechInput} />} />
              </Route>
              <Route element={<AuthGuard access="chief" recordPageview={api.recordPageview} />}>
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
